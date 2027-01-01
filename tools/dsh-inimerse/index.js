// dsh-inimerse: a Host-only bundle that exposes the Inimerse engine to DSH.
//
// The plugin deliberately imports only Node built-ins.  It is loaded by the
// harness from a profile and therefore cannot rely on a workspace install of
// @deepseek-ai/dsh-tools; the tool definitions below follow that package's
// published contract (parameters schema, output.schema, output.render,
// isConcurrencySafe and presentCall).
import { spawn } from 'node:child_process';
import {
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import { availableParallelism } from 'node:os';
import { isAbsolute, join, parse, resolve, sep } from 'node:path';

const PLUGIN_NAME = 'dsh-inimerse';
const DEFAULT_REPO_ROOT = '/home/sakiko/inimerse';
const DEFAULT_TIMEOUT_MS = 120000;
const BUILD_TIMEOUT_MS = 900000;
const TEST_TIMEOUT_MS = 600000;
const MAX_LINES = 400;
const MAX_SPANS = 1000;

let tempSequence = 0;

// ---------------------------------------------------------------- utilities

function isNonEmptyString(value) {
  return typeof value === 'string' && value.trim() !== '';
}

function positiveInteger(value, fallback) {
  const number =
    typeof value === 'number'
      ? value
      : typeof value === 'string' && value.trim() !== ''
        ? Number(value)
        : Number.NaN;
  return Number.isInteger(number) && number > 0 ? number : fallback;
}

function resolvePath(value, base) {
  return isAbsolute(value) ? value : resolve(base, value);
}

function resolveConfig(config = {}) {
  const raw = config && typeof config === 'object' && !Array.isArray(config) ? config : {};
  const repoRoot = isNonEmptyString(raw.repoRoot)
    ? resolve(raw.repoRoot.trim())
    : DEFAULT_REPO_ROOT;
  const buildDir = isNonEmptyString(raw.buildDir)
    ? resolvePath(raw.buildDir.trim(), repoRoot)
    : join(repoRoot, 'build');
  const binary = (value, fallback) =>
    isNonEmptyString(value) ? resolvePath(value.trim(), repoRoot) : fallback;
  const env =
    raw.env && typeof raw.env === 'object' && !Array.isArray(raw.env)
      ? Object.fromEntries(
          Object.entries(raw.env).filter(([, value]) => typeof value === 'string'),
        )
      : {};
  return {
    repoRoot,
    buildDir,
    engineBin: binary(raw.engineBin, join(buildDir, 'inimerse')),
    serverBin: binary(raw.serverBin, join(buildDir, 'inim-server')),
    clientBin: binary(raw.clientBin, join(buildDir, 'inim-client')),
    frontendProbeBin: binary(raw.frontendProbeBin, join(buildDir, 'frontend_probe')),
    jobs: positiveInteger(raw.jobs, 0),
    timeoutMs: positiveInteger(raw.timeoutMs, DEFAULT_TIMEOUT_MS),
    env,
  };
}

// Resolve the checkout/build paths a call actually addresses.  An explicit
// repo_root or build_dir override must not silently keep using binaries from
// the configured build directory of a different checkout.
function pathsFor(cfg, options = {}) {
  const repoGiven = isNonEmptyString(options.repo_root);
  const buildGiven = isNonEmptyString(options.build_dir);
  const repoRoot = repoGiven ? resolve(options.repo_root.trim()) : cfg.repoRoot;
  const buildDir = buildGiven
    ? resolvePath(options.build_dir.trim(), repoRoot)
    : repoGiven
      ? join(repoRoot, 'build')
      : cfg.buildDir;
  const useConfigBins = !repoGiven && !buildGiven;
  return {
    repoRoot,
    buildDir,
    engineBin: useConfigBins ? cfg.engineBin : join(buildDir, 'inimerse'),
    serverBin: useConfigBins ? cfg.serverBin : join(buildDir, 'inim-server'),
    clientBin: useConfigBins ? cfg.clientBin : join(buildDir, 'inim-client'),
    frontendProbeBin: useConfigBins
      ? cfg.frontendProbeBin
      : join(buildDir, 'frontend_probe'),
  };
}

function resolveJobs(cfg, requested) {
  return positiveInteger(requested, 0) || cfg.jobs || Math.max(1, availableParallelism());
}

function isSameOrAncestor(candidate, target) {
  const parent = resolve(candidate);
  const child = resolve(target);
  return child === parent || child.startsWith(parent.endsWith(sep) ? parent : parent + sep);
}

function uniqueTempPath(dir, kind, extension) {
  tempSequence += 1;
  return join(
    dir,
    `dsh-inimerse-${kind}-${process.pid}-${Date.now()}-${tempSequence}${extension}`,
  );
}

function tailLines(text, maxLines) {
  if (!text) return { text: '', dropped: 0 };
  const lines = text.split(/\r?\n/);
  if (lines.length <= maxLines) return { text, dropped: 0 };
  return {
    text: lines.slice(lines.length - maxLines).join('\n'),
    dropped: lines.length - maxLines,
  };
}

function countDiagnostics(text) {
  return {
    warnings: (text.match(/\bwarning:/gi) ?? []).length,
    errors: (text.match(/\berror:/gi) ?? []).length,
  };
}

function failureMessage(result, label) {
  if (result.timedOut) return `${label} timed out after ${result.durationMs}ms`;
  if (result.aborted) return `${label} was aborted`;
  if (result.spawnError) return `${label} could not start: ${result.spawnError}`;
  if (typeof result.exitCode === 'number') {
    return `${label} exited with code ${result.exitCode}`;
  }
  return `${label} failed`;
}

// Run a child process, capturing stdout/stderr and turning spawn failures,
// timeouts and aborts into data instead of rejected promises.  `input`, when
// present, is written to the child's stdin (used for the Verse line protocol).
function runCommand(command, args, options = {}) {
  const {
    cwd,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    signal,
    env,
    input,
  } = options;
  const argv = [command, ...args];
  const startedAt = Date.now();
  return new Promise((resolvePromise) => {
    let stdout = '';
    let stderr = '';
    let settled = false;
    let timer = null;
    let timedOut = false;
    let aborted = false;
    let spawnError = null;
    let child = null;

    const finish = (exitCode, exitSignal) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (signal) signal.removeEventListener('abort', onAbort);
      if (spawnError) {
        const note = `spawn error: ${spawnError}`;
        stderr += `${stderr && !stderr.endsWith('\n') ? '\n' : ''}${note}`;
      }
      resolvePromise({
        argv,
        exitCode: typeof exitCode === 'number' ? exitCode : null,
        signal: exitSignal ?? null,
        stdout,
        stderr,
        durationMs: Date.now() - startedAt,
        timedOut,
        aborted,
        spawnError,
      });
    };

    function onAbort() {
      aborted = true;
      try {
        child?.kill('SIGKILL');
      } catch {
        // The process may already have exited.
      }
    }

    if (signal?.aborted) {
      aborted = true;
      stderr = 'aborted before start';
      finish(null, null);
      return;
    }

    try {
      child = spawn(command, args, {
        cwd,
        env: { ...process.env, ...(env ?? {}) },
        stdio: ['pipe', 'pipe', 'pipe'],
      });
    } catch (error) {
      spawnError = error instanceof Error ? error.message : String(error);
      finish(null, null);
      return;
    }

    if (signal) signal.addEventListener('abort', onAbort, { once: true });

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    child.on('error', (error) => {
      spawnError = error instanceof Error ? error.message : String(error);
      finish(null, null);
    });
    child.on('close', (code, exitSignal) => {
      finish(code, exitSignal);
    });

    // A child that exits before consuming all of stdin (for example a Verse
    // server terminating on an explicit bye) must not crash the host with an
    // unhandled EPIPE on our write end.
    child.stdin.on('error', () => {});
    if (input !== undefined) child.stdin.end(input);
    else child.stdin.end();

    if (positiveInteger(timeoutMs, 0) > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        try {
          child?.kill('SIGKILL');
        } catch {
          // Already gone.
        }
      }, timeoutMs);
    }
  });
}

function runResult(result, maxLines = MAX_LINES) {
  const stdout = tailLines(result.stdout, maxLines);
  const stderr = tailLines(result.stderr, maxLines);
  const notes = [];
  if (stdout.dropped > 0) notes.push(`stdout truncated: ${stdout.dropped} leading lines dropped`);
  if (stderr.dropped > 0) notes.push(`stderr truncated: ${stderr.dropped} leading lines dropped`);
  if (result.timedOut) notes.push(`timed out after ${result.durationMs}ms`);
  if (result.aborted) notes.push('aborted by caller');
  if (result.spawnError) notes.push(`spawn error: ${result.spawnError}`);
  return {
    argv: result.argv.join(' '),
    ok: result.exitCode === 0 && !result.timedOut && !result.aborted && !result.spawnError,
    exitCode: result.exitCode,
    signal: result.signal,
    timedOut: result.timedOut,
    aborted: result.aborted,
    durationMs: result.durationMs,
    stdout: stdout.text,
    stderr: stderr.text,
    stdoutLinesDropped: stdout.dropped,
    stderrLinesDropped: stderr.dropped,
    notes,
    spawnError: result.spawnError,
  };
}

function renderValue(_args, value) {
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

function terminalCall(title, cwd) {
  return { card: 'terminal', title, cwd };
}

function genericCall(title, kind) {
  return { card: 'generic', title, kind };
}

function tool(spec) {
  const definition = {
    name: spec.name,
    description: spec.description,
    parameters: spec.parameters,
    output: {
      schema: spec.output,
      render: renderValue,
    },
    execute: spec.execute,
  };
  if (spec.isConcurrencySafe) definition.isConcurrencySafe = spec.isConcurrencySafe;
  if (spec.presentCall) definition.presentCall = spec.presentCall;
  return definition;
}

const nullableString = () => ({ oneOf: [{ type: 'string' }, { type: 'null' }] });
const nullableInteger = () => ({ oneOf: [{ type: 'integer' }, { type: 'null' }] });

const RUN_RESULT_SCHEMA = {
  type: 'object',
  properties: {
    argv: { type: 'string' },
    ok: { type: 'boolean' },
    exitCode: nullableInteger(),
    signal: nullableString(),
    timedOut: { type: 'boolean' },
    aborted: { type: 'boolean' },
    durationMs: { type: 'integer' },
    stdout: { type: 'string' },
    stderr: { type: 'string' },
    stdoutLinesDropped: { type: 'integer' },
    stderrLinesDropped: { type: 'integer' },
    notes: { type: 'array', items: { type: 'string' } },
    spawnError: nullableString(),
  },
  required: ['ok'],
  additionalProperties: false,
};

function parseFailingTests(output) {
  const names = new Set();
  for (const match of output.matchAll(
    /^\s*\d+\/\d+\s+Test\s+#\d+:\s+(.+?)\s+\.+\s*\*{3}Failed[^\n]*$/gm,
  )) {
    names.add(match[1].trim());
  }
  const section = output.split(/The following tests FAILED:\s*/)[1]?.split(/\n\s*\n/)[0] ?? '';
  for (const match of section.matchAll(/^\s*\d+\s+-\s+(.+?)\s+\([^)]*\)\s*$/gm)) {
    names.add(match[1].trim());
  }
  return [...names].sort();
}

function defaultCompileOutput(inputPath, options) {
  if (options.aot) return `${inputPath}.exe`;
  const parsed = parse(inputPath);
  return join(parsed.dir, `${parsed.name}${options.wasm ? '.wasm' : '.inim'}`);
}

// --------------------------------------------------------------- tools

function createStatusTool(cfg) {
  return tool({
    name: 'inim_status',
    description:
      'Inspect an Inimerse checkout and its CMake build. Reports repository state, ' +
      'declared source version, built binaries (engine, server, client, frontend_probe), ' +
      'engine --version output, engine capabilities, CTest declaration count and docs. ' +
      'Read-only; safe to run concurrently.',
    parameters: {
      type: 'object',
      properties: {
        repo_root: {
          type: 'string',
          description:
            'Checkout to inspect instead of the configured repoRoot. When set, the default ' +
            'build directory becomes <repo_root>/build unless build_dir is given.',
        },
        build_dir: {
          type: 'string',
          description: 'CMake build directory to inspect, absolute or relative to repo_root.',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        repoRoot: { type: 'string' },
        buildDir: { type: 'string' },
        sourceVersion: nullableString(),
        engineVersion: nullableString(),
        enginePath: nullableString(),
        binaries: {
          type: 'object',
          properties: {
            engine: { type: 'boolean' },
            server: { type: 'boolean' },
            client: { type: 'boolean' },
            frontendProbe: { type: 'boolean' },
          },
          required: ['engine', 'server', 'client', 'frontendProbe'],
          additionalProperties: false,
        },
        capabilities: { type: 'array', items: { type: 'string' } },
        git: {
          type: 'object',
          properties: {
            branch: { type: 'string' },
            lastCommit: { type: 'string' },
            dirty: { type: 'array', items: { type: 'string' } },
            aheadBehind: { type: 'string' },
          },
          required: ['branch', 'lastCommit', 'dirty', 'aheadBehind'],
          additionalProperties: false,
        },
        ctestDeclared: nullableInteger(),
        currentDocuments: { type: 'array', items: { type: 'string' } },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const paths = pathsFor(cfg, args ?? {});
      if (!existsSync(paths.repoRoot)) {
        return {
          ok: false,
          code: 'repo_missing',
          error: `repository not found: ${paths.repoRoot}`,
          repoRoot: paths.repoRoot,
          buildDir: paths.buildDir,
        };
      }

      const signal = exec?.signal;
      const status = await runCommand('git', ['status', '--short', '--branch'], {
        cwd: paths.repoRoot,
        timeoutMs: Math.min(cfg.timeoutMs, 30000),
        signal,
        env: cfg.env,
      });
      const log = await runCommand('git', ['log', '-1', '--format=%H %s'], {
        cwd: paths.repoRoot,
        timeoutMs: Math.min(cfg.timeoutMs, 30000),
        signal,
        env: cfg.env,
      });
      const statusLines = status.stdout
        .split(/\r?\n/)
        .map((line) => line.trimEnd())
        .filter((line) => line !== '');
      const header = statusLines[0]?.startsWith('## ') ? statusLines[0] : '';
      const git = {
        branch: header ? header.replace(/^##\s+/, '').split('...')[0].trim() : '',
        lastCommit: log.exitCode === 0 ? log.stdout.trim() : '',
        dirty: header ? statusLines.slice(1) : statusLines,
        aheadBehind: /\[([^\]]+)\]/.exec(header)?.[1] ?? '',
      };

      let sourceVersion = null;
      let ctestDeclared = null;
      const cmakePath = join(paths.repoRoot, 'CMakeLists.txt');
      if (existsSync(cmakePath)) {
        try {
          const cmake = readFileSync(cmakePath, 'utf8');
          sourceVersion =
            /set\(\s*INIMERSE_PACKAGE_VERSION\s+"([^"]+)"\s*\)/.exec(cmake)?.[1] ?? null;
          ctestDeclared = (cmake.match(/\badd_test\s*\(/g) ?? []).length;
        } catch {
          // Leave the fields null when the file cannot be read.
        }
      }

      let currentDocuments = [];
      const docsDir = join(paths.repoRoot, 'docs');
      if (existsSync(docsDir)) {
        try {
          currentDocuments = readdirSync(docsDir)
            .filter((name) => name.endsWith('.md'))
            .sort();
        } catch {
          currentDocuments = [];
        }
      }

      const engineExists = existsSync(paths.engineBin);
      let engineVersion = null;
      let capabilities = [];
      if (engineExists) {
        const version = await runCommand(paths.engineBin, ['--version'], {
          cwd: paths.repoRoot,
          timeoutMs: Math.min(cfg.timeoutMs, 30000),
          signal,
          env: cfg.env,
        });
        if (version.exitCode === 0) {
          const lines = version.stdout
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean);
          engineVersion = lines.at(-1) ?? null;
        }
        const probe = await runCommand(paths.engineBin, ['capabilities'], {
          cwd: paths.repoRoot,
          timeoutMs: Math.min(cfg.timeoutMs, 30000),
          signal,
          env: cfg.env,
        });
        if (probe.exitCode === 0) {
          capabilities = probe.stdout
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean);
        }
      }

      return {
        ok: true,
        repoRoot: paths.repoRoot,
        buildDir: paths.buildDir,
        sourceVersion,
        engineVersion,
        enginePath: engineExists ? paths.engineBin : null,
        binaries: {
          engine: engineExists,
          server: existsSync(paths.serverBin),
          client: existsSync(paths.clientBin),
          frontendProbe: existsSync(paths.frontendProbeBin),
        },
        capabilities,
        git,
        ctestDeclared,
        currentDocuments,
      };
    },
    isConcurrencySafe: () => true,
    presentCall: (args) =>
      genericCall(`Inimerse status${args?.repo_root ? `: ${args.repo_root}` : ''}`, 'read'),
  });
}

function createBuildTool(cfg) {
  return tool({
    name: 'inim_build',
    description:
      'Configure and build the Inimerse checkout with CMake. By default uses the configured ' +
      'build directory, Release mode, and all available cores. clean removes the build ' +
      'directory first; build_dir overrides it. Refuses a build_dir that is the checkout ' +
      'itself or one of its parents.',
    parameters: {
      type: 'object',
      properties: {
        clean: {
          type: 'boolean',
          description: 'Delete the build directory before configuring (default false).',
        },
        skip_configure: {
          type: 'boolean',
          description: 'Skip cmake configure and run only the build step (default false).',
        },
        build_dir: {
          type: 'string',
          description: 'Build directory, absolute or relative to repoRoot (default <repoRoot>/build).',
        },
        jobs: {
          type: 'integer',
          description: 'Parallel jobs; 0 or omitted uses config jobs, then all cores.',
        },
        target: {
          type: 'string',
          description: 'Optional single CMake target to build (for example inimerse or frontend_probe).',
        },
        build_type: {
          type: 'string',
          description: 'CMAKE_BUILD_TYPE for configure and --config for build (default Release).',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        buildDir: { type: 'string' },
        configure: { oneOf: [RUN_RESULT_SCHEMA, { type: 'null' }] },
        build: { oneOf: [RUN_RESULT_SCHEMA, { type: 'null' }] },
        warnings: { type: 'integer' },
        errors: { type: 'integer' },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const paths = pathsFor(cfg, { build_dir: args?.build_dir });
      const { repoRoot, buildDir } = paths;
      if (!existsSync(repoRoot)) {
        return {
          ok: false,
          code: 'repo_missing',
          error: `repository not found: ${repoRoot}`,
          buildDir,
        };
      }
      if (isSameOrAncestor(buildDir, repoRoot)) {
        return {
          ok: false,
          code: 'unsafe_build_dir',
          error: `refusing build_dir ${buildDir}: it is the repository or one of its parents`,
          buildDir,
        };
      }
      if (args?.clean === true) {
        try {
          rmSync(buildDir, { recursive: true, force: true });
        } catch (error) {
          return {
            ok: false,
            code: 'clean_failed',
            error: error instanceof Error ? error.message : String(error),
            buildDir,
          };
        }
      }
      try {
        mkdirSync(buildDir, { recursive: true });
      } catch (error) {
        return {
          ok: false,
          code: 'build_dir_failed',
          error: error instanceof Error ? error.message : String(error),
          buildDir,
        };
      }

      const signal = exec?.signal;
      const buildType = isNonEmptyString(args?.build_type)
        ? args.build_type.trim()
        : 'Release';
      let configureRaw = null;
      let configureOut = null;
      if (args?.skip_configure !== true) {
        configureRaw = await runCommand(
          'cmake',
          ['-S', repoRoot, '-B', buildDir, `-DCMAKE_BUILD_TYPE=${buildType}`],
          {
            cwd: repoRoot,
            timeoutMs: cfg.timeoutMs,
            signal,
            env: cfg.env,
          },
        );
        configureOut = runResult(configureRaw);
        if (!configureOut.ok) {
          const diagnostics = countDiagnostics(`${configureRaw.stdout}\n${configureRaw.stderr}`);
          const code = configureRaw.timedOut
            ? 'configure_timeout'
            : configureRaw.aborted
              ? 'aborted'
              : configureRaw.spawnError
                ? 'spawn_failed'
                : 'configure_failed';
          return {
            ok: false,
            code,
            error: failureMessage(configureRaw, 'cmake configure'),
            buildDir,
            configure: configureOut,
            build: null,
            warnings: diagnostics.warnings,
            errors: diagnostics.errors,
          };
        }
      }

      if (signal?.aborted) {
        return {
          ok: false,
          code: 'aborted',
          error: 'build aborted before the build step',
          buildDir,
          configure: configureOut,
          build: null,
          warnings: 0,
          errors: 0,
        };
      }

      const jobs = resolveJobs(cfg, args?.jobs);
      const buildArgs = ['--build', buildDir, '--config', buildType, '-j', String(jobs)];
      if (isNonEmptyString(args?.target)) buildArgs.push('--target', args.target.trim());
      const buildRaw = await runCommand('cmake', buildArgs, {
        cwd: repoRoot,
        timeoutMs: BUILD_TIMEOUT_MS,
        signal,
        env: cfg.env,
      });
      const buildOut = runResult(buildRaw);
      const diagnostics = countDiagnostics(`${buildRaw.stdout}\n${buildRaw.stderr}`);
      if (!buildOut.ok) {
        const code = buildRaw.timedOut
          ? 'build_timeout'
          : buildRaw.aborted
            ? 'aborted'
            : buildRaw.spawnError
              ? 'spawn_failed'
              : 'build_failed';
        return {
          ok: false,
          code,
          error: failureMessage(buildRaw, 'cmake build'),
          buildDir,
          configure: configureOut,
          build: buildOut,
          warnings: diagnostics.warnings,
          errors: diagnostics.errors,
        };
      }
      return {
        ok: true,
        buildDir,
        configure: configureOut,
        build: buildOut,
        warnings: diagnostics.warnings,
        errors: diagnostics.errors,
      };
    },
    isConcurrencySafe: () => false,
    presentCall: (args) =>
      terminalCall(
        `Inimerse build${args?.target ? ` (${args.target})` : ''}${args?.clean ? ' [clean]' : ''}`,
        args?.build_dir ? resolve(isAbsolute(args.build_dir) ? args.build_dir : join(cfg.repoRoot, args.build_dir)) : cfg.buildDir,
      ),
  });
}

function createTestTool(cfg) {
  return tool({
    name: 'inim_test',
    description:
      'Run CTest in the built Inimerse tree, optionally filtering by test-name regex or label ' +
      'regex. Parses the CTest summary and failing test names. Returns a structured no_tests ' +
      'result when the filter matches nothing.',
    parameters: {
      type: 'object',
      properties: {
        filter: {
          type: 'string',
          description: 'CTest --tests-regex value.',
        },
        label: {
          type: 'string',
          description: 'CTest --label-regex value.',
        },
        jobs: {
          type: 'integer',
          description: 'Parallel jobs; 0 or omitted uses config jobs, then all cores.',
        },
        build_dir: {
          type: 'string',
          description: 'Build directory, absolute or relative to repoRoot (default <repoRoot>/build).',
        },
        output_on_failure: {
          type: 'boolean',
          description: 'Pass --output-on-failure to CTest (default true).',
        },
        timeout_ms: {
          type: 'integer',
          description: 'Wall-clock limit for ctest in milliseconds (default 600000).',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        buildDir: { type: 'string' },
        jobs: { type: 'integer' },
        total: nullableInteger(),
        failed: nullableInteger(),
        passed: nullableInteger(),
        failingTests: { type: 'array', items: { type: 'string' } },
        run: { oneOf: [RUN_RESULT_SCHEMA, { type: 'null' }] },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const paths = pathsFor(cfg, { build_dir: args?.build_dir });
      const { repoRoot, buildDir } = paths;
      const jobs = resolveJobs(cfg, args?.jobs);
      const ctestFile = join(buildDir, 'CTestTestfile.cmake');
      if (!existsSync(buildDir) || !existsSync(ctestFile)) {
        return {
          ok: false,
          code: 'not_configured',
          error: `no CTest configuration in ${buildDir}; run inim_build first`,
          buildDir,
          jobs,
          total: null,
          failed: null,
          passed: null,
          failingTests: [],
          run: null,
        };
      }

      const ctestArgs = ['--test-dir', buildDir, '-j', String(jobs)];
      if (args?.output_on_failure !== false) ctestArgs.push('--output-on-failure');
      if (isNonEmptyString(args?.filter)) ctestArgs.push('--tests-regex', args.filter.trim());
      if (isNonEmptyString(args?.label)) ctestArgs.push('--label-regex', args.label.trim());
      const timeoutMs = positiveInteger(args?.timeout_ms, TEST_TIMEOUT_MS);
      const raw = await runCommand('ctest', ctestArgs, {
        cwd: repoRoot,
        timeoutMs,
        signal: exec?.signal,
        env: cfg.env,
      });
      const run = runResult(raw);
      const output = `${raw.stdout}\n${raw.stderr}`;
      const summary = /(\d+)% tests passed,\s*(\d+) tests? failed out of\s*(\d+)/.exec(output);
      const failingTests = parseFailingTests(output);

      if (!summary) {
        const noTests = /No tests were found|No tests to run/i.test(output);
        const code = raw.timedOut
          ? 'test_timeout'
          : raw.aborted
            ? 'aborted'
            : raw.spawnError
              ? 'spawn_failed'
              : noTests
                ? 'no_tests'
                : 'test_run_failed';
        return {
          ok: false,
          code,
          error: noTests
            ? 'no CTest tests matched the requested filter or label'
            : failureMessage(raw, 'ctest'),
          buildDir,
          jobs,
          total: null,
          failed: null,
          passed: null,
          failingTests,
          run,
        };
      }

      const total = Number(summary[3]);
      const failed = Number(summary[2]);
      const passed = Math.max(0, total - failed);
      let code;
      let error;
      if (raw.timedOut) {
        code = 'test_timeout';
        error = failureMessage(raw, 'ctest');
      } else if (raw.aborted) {
        code = 'aborted';
        error = failureMessage(raw, 'ctest');
      } else if (failed > 0) {
        code = 'tests_failed';
        error = `${failed} of ${total} tests failed`;
      } else if (!run.ok) {
        code = raw.spawnError ? 'spawn_failed' : 'test_run_failed';
        error = failureMessage(raw, 'ctest');
      }
      return {
        ok: failed === 0 && run.ok,
        ...(code ? { code } : {}),
        ...(error ? { error } : {}),
        buildDir,
        jobs,
        total,
        failed,
        passed,
        failingTests,
        run,
      };
    },
    isConcurrencySafe: () => false,
    presentCall: (args) =>
      terminalCall(
        `Inimerse ctest${args?.filter ? ` --tests-regex ${args.filter}` : ''}${
          args?.label ? ` --label-regex ${args.label}` : ''
        }`,
        args?.build_dir ? resolve(isAbsolute(args.build_dir) ? args.build_dir : join(cfg.repoRoot, args.build_dir)) : cfg.buildDir,
      ),
  });
}

function createRunTool(cfg) {
  return tool({
    name: 'inim_run',
    description:
      'Run a .im script or inline source through the built Inimerse engine. Flags in ' +
      'extra_flags are placed before the script path (for example --lang en or --lint). ' +
      'Inline source is written to a temporary .im file in the build directory and removed ' +
      'after the run.',
    parameters: {
      type: 'object',
      properties: {
        script: {
          type: 'string',
          description: 'Script path, absolute or relative to the checkout. Takes precedence over source.',
        },
        source: {
          type: 'string',
          description: 'Inline Inimerse source, used when script is absent.',
        },
        args: {
          type: 'array',
          items: { type: 'string' },
          description: 'Arguments passed to the script after the script path.',
        },
        timeout_ms: {
          type: 'integer',
          description: 'Wall-clock limit in milliseconds (default configured timeoutMs).',
        },
        extra_flags: {
          type: 'array',
          items: { type: 'string' },
          description: 'Engine flags placed before the script path.',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ...RUN_RESULT_SCHEMA.properties,
        script: { type: 'string' },
        inline: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const scriptArg = isNonEmptyString(args?.script) ? args.script : null;
      const hasSource = typeof args?.source === 'string';
      if (!scriptArg && !hasSource) {
        return {
          ok: false,
          code: 'bad_request',
          error: 'provide either script or source',
          inline: false,
        };
      }
      const paths = pathsFor(cfg);
      if (!existsSync(paths.engineBin)) {
        return {
          ok: false,
          code: 'engine_missing',
          error: `engine binary not found: ${paths.engineBin}`,
          inline: false,
        };
      }

      let scriptPath;
      let inline = false;
      if (scriptArg) {
        scriptPath = resolvePath(scriptArg, paths.repoRoot);
        if (!existsSync(scriptPath)) {
          return {
            ok: false,
            code: 'script_missing',
            error: `no such script: ${scriptPath}`,
            script: scriptPath,
            inline: false,
          };
        }
      } else {
        inline = true;
        try {
          mkdirSync(paths.buildDir, { recursive: true });
          scriptPath = uniqueTempPath(paths.buildDir, 'inline', '.im');
          writeFileSync(scriptPath, args.source, 'utf8');
        } catch (error) {
          return {
            ok: false,
            code: 'scratch_failed',
            error: error instanceof Error ? error.message : String(error),
            inline: true,
          };
        }
      }

      const extraFlags = Array.isArray(args?.extra_flags)
        ? args.extra_flags.filter((flag) => typeof flag === 'string')
        : [];
      const scriptArgs = Array.isArray(args?.args)
        ? args.args.filter((value) => typeof value === 'string')
        : [];
      const timeoutMs = positiveInteger(args?.timeout_ms, cfg.timeoutMs);
      try {
        const raw = await runCommand(paths.engineBin, [...extraFlags, scriptPath, ...scriptArgs], {
          cwd: paths.repoRoot,
          timeoutMs,
          signal: exec?.signal,
          env: cfg.env,
        });
        const result = runResult(raw);
        let code;
        let error;
        if (!result.ok) {
          code = raw.timedOut
            ? 'timeout'
            : raw.aborted
              ? 'aborted'
              : raw.spawnError
                ? 'spawn_failed'
                : 'nonzero_exit';
          error = failureMessage(raw, 'inimerse run');
        }
        return {
          ...result,
          ...(code ? { code } : {}),
          ...(error ? { error } : {}),
          script: scriptPath,
          inline,
        };
      } finally {
        if (inline) {
          try {
            unlinkSync(scriptPath);
          } catch {
            // Best effort cleanup.
          }
        }
      }
    },
    isConcurrencySafe: () => false,
    presentCall: (args) =>
      terminalCall(
        `Inimerse run${args?.script ? `: ${args.script}` : ' inline source'}`,
        cfg.repoRoot,
      ),
  });
}

function createCompileTool(cfg) {
  return tool({
    name: 'inim_compile',
    description:
      'Compile an Inimerse source file with `inimerse compile` (bytecode .inim, wasm, or ' +
      'AOT .exe via aot: true). Flags are emitted before the input path, matching the real ' +
      'CLI parser. Supports --desugar, --opt 0|1|2, --incremental, --force, --symbols, ' +
      '--abi-version, --abi-target host|wasm|wasm32, --reproducible, --debug-info, ' +
      '--show-markers and --lang en|zh. Returns produced artifact paths that actually exist.',
    parameters: {
      type: 'object',
      properties: {
        script: {
          type: 'string',
          description: 'Source .im path, absolute or relative to the checkout. Takes precedence over source.',
        },
        source: {
          type: 'string',
          description: 'Inline Inimerse source compiled from a temporary file in the build directory.',
        },
        output: {
          type: 'string',
          description:
            'Output path, absolute or relative to the checkout. Omitted: the engine default ' +
            'next to the input (.inim, .wasm for wasm targets, or <input>.exe for aot).',
        },
        desugar: {
          type: 'boolean',
          description: 'Pass --desugar before compilation (default false).',
        },
        opt: {
          type: 'integer',
          enum: [0, 1, 2],
          description: 'Optimization level passed as --opt 0|1|2 (omit for engine default).',
        },
        incremental: {
          type: 'boolean',
          description: 'Pass --incremental (skip recompilation when dependency hashes match).',
        },
        force: {
          type: 'boolean',
          description: 'Pass --force (rebuild even with --incremental).',
        },
        symbols: {
          type: 'boolean',
          description: 'Pass --symbols and write <output>.symbols.',
        },
        aot: {
          type: 'boolean',
          description: 'Pass --aot; output defaults to <input>.exe.',
        },
        abi_version: {
          type: 'integer',
          description: 'Pass --abi-version N.',
        },
        abi_target: {
          type: 'string',
          enum: ['host', 'wasm', 'wasm32'],
          description: 'Pass --abi-target host|wasm|wasm32 (default host, omitted on the CLI unless set).',
        },
        reproducible: {
          type: 'boolean',
          description: 'Pass --reproducible and write <output>.build.json.',
        },
        debug_info: {
          type: 'boolean',
          description: 'Pass --debug-info and write <output>.dbg and <output>.debug_line.',
        },
        show_markers: {
          type: 'boolean',
          description: 'Pass --show-markers.',
        },
        lang: {
          type: 'string',
          enum: ['en', 'zh'],
          description: 'Pass --lang en|zh for markers.',
        },
        extra_flags: {
          type: 'array',
          items: { type: 'string' },
          description: 'Additional CLI flags placed before the input path.',
        },
        timeout_ms: {
          type: 'integer',
          description: 'Wall-clock limit in milliseconds (default configured timeoutMs).',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        script: { type: 'string' },
        inline: { type: 'boolean' },
        output: nullableString(),
        outputExists: { type: 'boolean' },
        artifacts: { type: 'array', items: { type: 'string' } },
        abiTarget: { type: 'string' },
        aot: { type: 'boolean' },
        run: { oneOf: [RUN_RESULT_SCHEMA, { type: 'null' }] },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const scriptArg = isNonEmptyString(args?.script) ? args.script : null;
      const hasSource = typeof args?.source === 'string';
      if (!scriptArg && !hasSource) {
        return {
          ok: false,
          code: 'bad_request',
          error: 'provide either script or source',
          inline: false,
        };
      }
      const paths = pathsFor(cfg);
      if (!existsSync(paths.engineBin)) {
        return {
          ok: false,
          code: 'engine_missing',
          error: `engine binary not found: ${paths.engineBin}`,
          inline: false,
        };
      }

      let inputPath;
      let inline = false;
      if (scriptArg) {
        inputPath = resolvePath(scriptArg, paths.repoRoot);
        if (!existsSync(inputPath)) {
          return {
            ok: false,
            code: 'script_missing',
            error: `no such script: ${inputPath}`,
            script: inputPath,
            inline: false,
          };
        }
      } else {
        inline = true;
        try {
          mkdirSync(paths.buildDir, { recursive: true });
          inputPath = uniqueTempPath(paths.buildDir, 'compile', '.im');
          writeFileSync(inputPath, args.source, 'utf8');
        } catch (error) {
          return {
            ok: false,
            code: 'scratch_failed',
            error: error instanceof Error ? error.message : String(error),
            inline: true,
          };
        }
      }

      const abiTarget = isNonEmptyString(args?.abi_target) ? args.abi_target.trim() : 'host';
      const aot = args?.aot === true;
      let outputPath = isNonEmptyString(args?.output)
        ? resolvePath(args.output.trim(), paths.repoRoot)
        : null;
      if (outputPath && resolve(outputPath) === resolve(inputPath)) {
        if (inline) {
          try {
            unlinkSync(inputPath);
          } catch {
            // Best effort cleanup.
          }
        }
        return {
          ok: false,
          code: 'bad_request',
          error: 'output must not overwrite the input script',
          script: inputPath,
          inline,
          output: outputPath,
        };
      }
      const effectiveOutput =
        outputPath ??
        defaultCompileOutput(inputPath, {
          aot,
          wasm: abiTarget === 'wasm' || abiTarget === 'wasm32',
        });

      const flags = [];
      if (args?.desugar === true) flags.push('--desugar');
      if (args?.opt !== undefined && args?.opt !== null) flags.push('--opt', String(args.opt));
      if (args?.incremental === true) flags.push('--incremental');
      if (args?.force === true) flags.push('--force');
      if (args?.symbols === true) flags.push('--symbols');
      if (aot) flags.push('--aot');
      if (args?.abi_version !== undefined && args?.abi_version !== null) {
        flags.push('--abi-version', String(args.abi_version));
      }
      if (isNonEmptyString(args?.abi_target)) flags.push('--abi-target', abiTarget);
      if (args?.reproducible === true) flags.push('--reproducible');
      if (args?.debug_info === true) flags.push('--debug-info');
      if (args?.show_markers === true) flags.push('--show-markers');
      if (isNonEmptyString(args?.lang)) flags.push('--lang', args.lang.trim());
      if (Array.isArray(args?.extra_flags)) {
        flags.push(...args.extra_flags.filter((flag) => typeof flag === 'string'));
      }
      const engineArgs = [
        'compile',
        ...flags,
        inputPath,
        ...(outputPath ? [outputPath] : []),
      ];
      const timeoutMs = positiveInteger(args?.timeout_ms, cfg.timeoutMs);
      try {
        const raw = await runCommand(paths.engineBin, engineArgs, {
          cwd: paths.repoRoot,
          timeoutMs,
          signal: exec?.signal,
          env: cfg.env,
        });
        const result = runResult(raw);
        const expectedArtifacts = [effectiveOutput];
        if (args?.symbols === true) expectedArtifacts.push(`${effectiveOutput}.symbols`);
        if (args?.debug_info === true) {
          expectedArtifacts.push(`${effectiveOutput}.dbg`, `${effectiveOutput}.debug_line`);
        }
        if (args?.reproducible === true) expectedArtifacts.push(`${effectiveOutput}.build.json`);
        const artifacts = expectedArtifacts.filter((path) => existsSync(path));
        const outputExists = existsSync(effectiveOutput);
        let code;
        let error;
        if (!result.ok) {
          code = raw.timedOut
            ? 'compile_timeout'
            : raw.aborted
              ? 'aborted'
              : raw.spawnError
                ? 'spawn_failed'
                : 'compile_failed';
          error = failureMessage(raw, 'inimerse compile');
        } else if (!outputExists) {
          code = 'output_missing';
          error = `engine exited successfully but produced no file at ${effectiveOutput}`;
        }
        return {
          ok: result.ok && outputExists,
          ...(code ? { code } : {}),
          ...(error ? { error } : {}),
          script: inputPath,
          inline,
          output: effectiveOutput,
          outputExists,
          artifacts,
          abiTarget,
          aot,
          run: result,
        };
      } finally {
        if (inline) {
          try {
            unlinkSync(inputPath);
          } catch {
            // Best effort cleanup.
          }
        }
      }
    },
    isConcurrencySafe: () => false,
    presentCall: (args) =>
      terminalCall(
        `Inimerse compile${args?.script ? `: ${args.script}` : ' inline source'}${
          args?.output ? ` -> ${args.output}` : ''
        }`,
        cfg.repoRoot,
      ),
  });
}

function parseSpans(text) {
  const spans = [];
  let count = 0;
  for (const match of text.matchAll(
    /^([SE])\s+(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$/gm,
  )) {
    count += 1;
    if (spans.length >= MAX_SPANS) continue;
    spans.push({
      kind: match[1],
      name: match[2],
      start: Number(match[3]),
      end: Number(match[4]),
      line: Number(match[5]),
      col: Number(match[6]),
      endLine: Number(match[7]),
      endCol: Number(match[8]),
    });
  }
  return { spans, count };
}

function createFrontendProbeTool(cfg) {
  return tool({
    name: 'inim_frontend_probe',
    description:
      'Run the Inimerse frontend_probe on a source file. mode "ast" prints statement/expression ' +
      'spans (S|E name start end line col endLine endCol); mode "desugar" prints the same spans ' +
      'for the desugared AST (--desugar); mode "stage" prints the desugared source text (--stage).',
    parameters: {
      type: 'object',
      properties: {
        script: {
          type: 'string',
          description: 'Source .im path, absolute or relative to the checkout. Takes precedence over source.',
        },
        source: {
          type: 'string',
          description: 'Inline source written to a temporary .im file in the build directory.',
        },
        mode: {
          type: 'string',
          enum: ['ast', 'desugar', 'stage'],
          description: 'Probe mode (default ast).',
        },
        timeout_ms: {
          type: 'integer',
          description: 'Wall-clock limit in milliseconds (default configured timeoutMs).',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        script: { type: 'string' },
        inline: { type: 'boolean' },
        mode: { type: 'string' },
        run: { oneOf: [RUN_RESULT_SCHEMA, { type: 'null' }] },
        spans: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              kind: { type: 'string', enum: ['S', 'E'] },
              name: { type: 'string' },
              start: { type: 'integer' },
              end: { type: 'integer' },
              line: { type: 'integer' },
              col: { type: 'integer' },
              endLine: { type: 'integer' },
              endCol: { type: 'integer' },
            },
            required: ['kind', 'name', 'start', 'end', 'line', 'col', 'endLine', 'endCol'],
            additionalProperties: false,
          },
        },
        spanCount: { type: 'integer' },
        spansTruncated: { type: 'boolean' },
        transformed: { type: 'string' },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const scriptArg = isNonEmptyString(args?.script) ? args.script : null;
      const hasSource = typeof args?.source === 'string';
      if (!scriptArg && !hasSource) {
        return {
          ok: false,
          code: 'bad_request',
          error: 'provide either script or source',
          inline: false,
        };
      }
      const mode = ['ast', 'desugar', 'stage'].includes(args?.mode) ? args.mode : 'ast';
      const paths = pathsFor(cfg);
      if (!existsSync(paths.frontendProbeBin)) {
        return {
          ok: false,
          code: 'probe_missing',
          error: `frontend_probe binary not found: ${paths.frontendProbeBin}`,
          inline: false,
          mode,
        };
      }

      let scriptPath;
      let inline = false;
      if (scriptArg) {
        scriptPath = resolvePath(scriptArg, paths.repoRoot);
        if (!existsSync(scriptPath)) {
          return {
            ok: false,
            code: 'script_missing',
            error: `no such script: ${scriptPath}`,
            script: scriptPath,
            inline: false,
            mode,
          };
        }
      } else {
        inline = true;
        try {
          mkdirSync(paths.buildDir, { recursive: true });
          scriptPath = uniqueTempPath(paths.buildDir, 'probe', '.im');
          writeFileSync(scriptPath, args.source, 'utf8');
        } catch (error) {
          return {
            ok: false,
            code: 'scratch_failed',
            error: error instanceof Error ? error.message : String(error),
            inline: true,
            mode,
          };
        }
      }

      const probeArgs = [];
      if (mode === 'desugar') probeArgs.push('--desugar');
      else if (mode === 'stage') probeArgs.push('--stage');
      probeArgs.push(scriptPath);
      const timeoutMs = positiveInteger(args?.timeout_ms, cfg.timeoutMs);
      try {
        const raw = await runCommand(paths.frontendProbeBin, probeArgs, {
          cwd: paths.repoRoot,
          timeoutMs,
          signal: exec?.signal,
          env: cfg.env,
        });
        const result = runResult(raw);
        const parsed = mode === 'stage' ? { spans: [], count: 0 } : parseSpans(raw.stdout);
        let code;
        let error;
        if (!result.ok) {
          code = raw.timedOut
            ? 'probe_timeout'
            : raw.aborted
              ? 'aborted'
              : raw.spawnError
                ? 'spawn_failed'
                : 'probe_failed';
          error = failureMessage(raw, 'frontend_probe');
        }
        return {
          ok: result.ok,
          ...(code ? { code } : {}),
          ...(error ? { error } : {}),
          script: scriptPath,
          inline,
          mode,
          run: result,
          spans: parsed.spans,
          spanCount: parsed.count,
          spansTruncated: parsed.count > parsed.spans.length,
          transformed: mode === 'stage' ? result.stdout : '',
        };
      } finally {
        if (inline) {
          try {
            unlinkSync(scriptPath);
          } catch {
            // Best effort cleanup.
          }
        }
      }
    },
    isConcurrencySafe: () => true,
    presentCall: (args) =>
      terminalCall(
        `frontend_probe ${args?.mode ?? 'ast'}${args?.script ? `: ${args.script}` : ' inline source'}`,
        cfg.repoRoot,
      ),
  });
}

function createVerseTool(cfg) {
  return tool({
    name: 'inim_verse',
    description:
      'Drive a Verse layer through the real inim-server line protocol: send hello, the ' +
      'requested ops (default status), then bye, and return the parsed responses. The server ' +
      'creates the verse layer on demand; the optional create flag is accepted for backward ' +
      'compatibility and ensures the root directory exists. Operation fields other than the ' +
      'documented ones are forwarded verbatim so protocol refusals (for example a client- ' +
      'supplied seq) remain observable.',
    parameters: {
      type: 'object',
      properties: {
        verse_id: {
          type: 'string',
          description: 'Verse id (default "default").',
        },
        root: {
          type: 'string',
          description:
            'Layer root directory, absolute or relative to the checkout ' +
            '(default <buildDir>/dsh-verse).',
        },
        create: {
          type: 'boolean',
          description:
            'Backward-compatible flag; inim-server creates the layer on demand. The root ' +
            'directory is always created if needed.',
        },
        ops: {
          type: 'array',
          description:
            'Requests sent after hello and before bye. Defaults to one status request. ' +
            'Each item is an object; op is put, undo, status, drain or bye. put uses ' +
            'key/cell/value, undo uses target. Extra fields are forwarded.',
          items: {
            type: 'object',
            properties: {
              op: { type: 'string', enum: ['put', 'undo', 'status', 'drain', 'bye'] },
              key: { type: 'string' },
              cell: { type: 'string' },
              value: { type: 'integer' },
              target: { type: 'integer' },
            },
            required: ['op'],
            additionalProperties: true,
          },
        },
        timeout_ms: {
          type: 'integer',
          description: 'Wall-clock limit in milliseconds (default configured timeoutMs).',
        },
      },
      additionalProperties: false,
    },
    output: {
      type: 'object',
      properties: {
        ok: { type: 'boolean' },
        code: { type: 'string' },
        error: { type: 'string' },
        root: { type: 'string' },
        verseId: { type: 'string' },
        timedOut: { type: 'boolean' },
        aborted: { type: 'boolean' },
        anchorMismatch: { type: 'boolean' },
        exitCode: nullableInteger(),
        stderr: { type: 'string' },
        hello: { oneOf: [{ type: 'object', additionalProperties: true }, { type: 'null' }] },
        ops: { type: 'array', items: { type: 'object', additionalProperties: true } },
        responses: { type: 'array', items: { type: 'object', additionalProperties: true } },
        parseErrors: { type: 'array', items: { type: 'string' } },
      },
      required: ['ok'],
      additionalProperties: false,
    },
    async execute(args, exec) {
      const verseId =
        args?.verse_id === undefined
          ? 'default'
          : typeof args.verse_id === 'string'
            ? args.verse_id.trim()
            : '';
      if (verseId === '') {
        return {
          ok: false,
          code: 'bad_request',
          error: 'verse_id must not be empty',
          verseId,
          ops: [],
          responses: [],
          parseErrors: [],
        };
      }
      const paths = pathsFor(cfg);
      if (!existsSync(paths.serverBin)) {
        return {
          ok: false,
          code: 'server_binary_missing',
          error: `inim-server binary not found: ${paths.serverBin}`,
          verseId,
          ops: [],
          responses: [],
          parseErrors: [],
        };
      }

      const root = isNonEmptyString(args?.root)
        ? resolvePath(args.root.trim(), paths.repoRoot)
        : join(paths.buildDir, 'dsh-verse');
      try {
        mkdirSync(root, { recursive: true });
      } catch (error) {
        return {
          ok: false,
          code: 'root_failed',
          error: error instanceof Error ? error.message : String(error),
          root,
          verseId,
          ops: [],
          responses: [],
          parseErrors: [],
        };
      }

      const ops =
        Array.isArray(args?.ops) && args.ops.length > 0 ? args.ops : [{ op: 'status' }];
      const requests = [
        {
          op: 'hello',
          protocol: 1,
          client: PLUGIN_NAME,
          caps: ['put', 'undo', 'drain', 'status'],
        },
        ...ops,
        { op: 'bye' },
      ];
      const input = requests.map((request) => `${JSON.stringify(request)}\n`).join('');
      const timeoutMs = positiveInteger(args?.timeout_ms, cfg.timeoutMs);
      const raw = await runCommand(paths.serverBin, [root, verseId], {
        cwd: paths.repoRoot,
        timeoutMs,
        signal: exec?.signal,
        env: cfg.env,
        input,
      });
      const stderr = tailLines(raw.stderr, MAX_LINES).text;
      const responses = [];
      const parseErrors = [];
      for (const line of raw.stdout.split(/\r?\n/)) {
        if (line.trim() === '') continue;
        try {
          const parsed = JSON.parse(line);
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            responses.push(parsed);
          } else {
            parseErrors.push(line);
          }
        } catch {
          parseErrors.push(line);
        }
      }
      const hello = responses[0] ?? null;
      const helloOk = hello?.ok === true;
      const timedOut = raw.timedOut;
      const aborted = raw.aborted;
      let code;
      let error;
      if (raw.spawnError) {
        code = 'server_spawn_failed';
        error = `inim-server could not start: ${raw.spawnError}`;
      } else if (timedOut) {
        code = 'verse_timeout';
        error = `verse exchange timed out after ${raw.durationMs}ms`;
      } else if (aborted) {
        code = 'aborted';
        error = 'verse exchange was aborted';
      } else if (!helloOk) {
        code = hello?.code ?? 'hello_failed';
        error =
          hello?.error ??
          (stderr.trim() !== ''
            ? stderr.trim()
            : 'the server did not answer hello');
      }
      return {
        ok: helloOk && !timedOut && !aborted && !raw.spawnError,
        ...(code ? { code } : {}),
        ...(error ? { error } : {}),
        root,
        verseId,
        timedOut,
        aborted,
        anchorMismatch: raw.exitCode === 2,
        exitCode: raw.exitCode,
        stderr,
        hello,
        ops,
        responses,
        parseErrors,
      };
    },
    isConcurrencySafe: () => false,
    presentCall: (args) =>
      genericCall(
        `Inimerse verse ${args?.verse_id ?? 'default'}${args?.ops?.[0]?.op ? ` (${args.ops[0].op}...)` : ''}`,
        'other',
      ),
  });
}

// ----------------------------------------------------------------- exports

export const name = PLUGIN_NAME;
export const inject = ['tools'];

export function apply(ctx, config = {}) {
  const cfg = resolveConfig(config);
  const definitions = [
    createStatusTool(cfg),
    createBuildTool(cfg),
    createTestTool(cfg),
    createRunTool(cfg),
    createCompileTool(cfg),
    createFrontendProbeTool(cfg),
    createVerseTool(cfg),
  ];
  for (const definition of definitions) {
    ctx.effect(() => ctx.tools.register(definition));
  }
}
