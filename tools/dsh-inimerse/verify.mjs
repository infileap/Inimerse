#!/usr/bin/env node
/**
 * Standalone verification for the dsh-inimerse bundle.
 *
 * Default checks: plugin exports, tool registration, both declared schemas
 * against the running DSH validator, argument rejection, real inim_status,
 * real compile + frontend_probe calls, and error paths.  The checks below
 * never mock a tool result: every assertion is made against the value the
 * tool returned from the real binaries in the checkout's build directory.
 *
 * Opt-in checks:
 *   --live   real script/inline run, Verse protocol round trip (including a
 *            client_authority refusal), and filtered CTest runs.
 *   --build  real CMake configure/build through inim_build.
 *   --all    both of the above.
 *
 * Usage:
 *   node tools/dsh-inimerse/verify.mjs [--live] [--build] [--all]
 *
 * The DSH validator module is taken from $DSH_TOOLS_MODULE when set, otherwise
 * from the running profile under $DSH_HOME/profiles/<name>/node_modules.
 */

import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CHECKOUT = resolve(HERE, '..', '..');
const BUILD_DIR = process.env.INIMERSE_BUILD_DIR
  ? resolve(process.env.INIMERSE_BUILD_DIR)
  : join(CHECKOUT, 'build');
const argv = process.argv.slice(2);
const ALL = argv.includes('--all');
const LIVE = argv.includes('--live') || ALL;
const BUILD = argv.includes('--build') || ALL;
const USAGE = `Usage: node tools/dsh-inimerse/verify.mjs [--live] [--build] [--all]
  (no flags)  schema, registration, status, compile, probe and error paths
  --live      also real run, Verse and CTest checks
  --build     also real CMake configure/build through inim_build
  --all       both --live and --build`;

if (argv.includes('--help')) {
  console.log(USAGE);
  process.exit(0);
}
const unknown = argv.filter((arg) => !['--live', '--build', '--all', '--help'].includes(arg));
if (unknown.length > 0) {
  console.error(`verify: unknown argument(s): ${unknown.join(' ')}\n${USAGE}`);
  process.exit(2);
}

/* ------------------------------------------------------------ DSH module */

function toolsModuleCandidates() {
  const explicit = process.env.DSH_TOOLS_MODULE;
  if (explicit) {
    if (!existsSync(explicit)) {
      console.error(`verify: DSH_TOOLS_MODULE does not exist: ${explicit}`);
      process.exit(2);
    }
    return [explicit];
  }
  const dshHome = process.env.DSH_HOME ?? join(homedir(), '.dsh');
  const profiles = [process.env.DSH_PROFILE, 'web', 'tui', 'headless'].filter(Boolean);
  const candidates = new Set();
  for (const profile of profiles) {
    candidates.add(
      join(dshHome, 'profiles', profile, 'node_modules', '@deepseek-ai', 'dsh-tools', 'lib', 'index.js'),
    );
  }
  candidates.add(
    join(process.cwd(), 'node_modules', '@deepseek-ai', 'dsh-tools', 'lib', 'index.js'),
  );
  return [...candidates];
}

const TOOLS_MODULE = toolsModuleCandidates().find((candidate) => existsSync(candidate));
if (!TOOLS_MODULE) {
  console.error(
    'verify: cannot locate @deepseek-ai/dsh-tools; set DSH_TOOLS_MODULE to its lib/index.js\n' +
      `Tried:\n  ${toolsModuleCandidates().join('\n  ')}`,
  );
  process.exit(2);
}

let assertSupportedJsonSchema;
let validateJsonSchemaValue;
try {
  ({ assertSupportedJsonSchema, validateJsonSchemaValue } = await import(
    pathToFileURL(TOOLS_MODULE).href
  ));
} catch (error) {
  console.error(`verify: failed to import ${TOOLS_MODULE}: ${error?.message ?? error}`);
  process.exit(2);
}

// The running profile also carries dsh-app-boot, the package that decides
// whether a bundle's engines.dsh range is compatible with this host. Use its
// own evaluator when present instead of restating semver rules here.
let compatibilityApi = null;
try {
  const appBootModule = join(
    dirname(TOOLS_MODULE),
    '..',
    '..',
    'dsh-app-boot',
    'lib',
    'index.js',
  );
  if (existsSync(appBootModule)) {
    compatibilityApi = await import(pathToFileURL(appBootModule).href);
  }
} catch {
  compatibilityApi = null;
}

/* ------------------------------------------------------------ check state */

const checks = [];
const failures = [];

function check(name, condition, detail) {
  const ok = Boolean(condition);
  const text =
    detail === undefined
      ? ''
      : typeof detail === 'string'
        ? detail
        : JSON.stringify(detail);
  checks.push({ name, ok, detail: text });
  if (!ok) failures.push(`${name}${text === '' ? '' : `: ${text}`}`);
}

function show(label, value) {
  console.log(`\n[${label}]`);
  console.log(typeof value === 'string' ? value : JSON.stringify(value, null, 2));
}

function countPrefix(dir, prefix) {
  try {
    return readdirSync(dir).filter((name) => name.startsWith(prefix)).length;
  } catch {
    return -1;
  }
}

function clip(lines, max = 12) {
  return lines.length <= max ? lines.join('\n') : lines.slice(-max).join('\n');
}

/* ------------------------------------------------ load and register plugin */

const mod = await import(pathToFileURL(join(HERE, 'index.js')).href);
const registered = [];
const ctx = {
  logger: { info() {}, warn() {}, error() {} },
  effect(fn) {
    const disposer = fn();
    return () => {
      if (typeof disposer === 'function') disposer();
    };
  },
  tools: {
    register(definition) {
      registered.push(definition);
      return () => {};
    },
  },
};
const configuredRoot =
  /repoRoot:\s*(\S+)/.exec(readFileSync(join(HERE, 'cordis.patch.yml'), 'utf8'))?.[1] ?? null;

mod.apply(ctx, { repoRoot: CHECKOUT, buildDir: BUILD_DIR });
if (configuredRoot !== null && resolve(configuredRoot) !== CHECKOUT) {
  console.log(
    `note: cordis.patch.yml names ${configuredRoot}, but this verifier lives in ${CHECKOUT}; ` +
      `verifying the checkout under test.`,
  );
}

const byName = new Map(registered.map((definition) => [definition.name, definition]));
const expectedNames = [
  'inim_status',
  'inim_build',
  'inim_test',
  'inim_run',
  'inim_compile',
  'inim_frontend_probe',
  'inim_verse',
];

check('plugin exports apply()', typeof mod.apply === 'function');
check('plugin declares name', mod.name === 'dsh-inimerse', String(mod.name));
check(
  'plugin injects the tools service',
  Array.isArray(mod.inject) && mod.inject.includes('tools'),
  JSON.stringify(mod.inject),
);
check('plugin registers seven tools', registered.length === 7, `got ${registered.length}`);
check(
  'plugin registers the expected names',
  expectedNames.every((name) => byName.has(name)) && byName.size === expectedNames.length,
  [...byName.keys()].join(', '),
);
check(
  'plugin registers no duplicate names',
  new Set(registered.map((definition) => definition.name)).size === registered.length,
  registered.map((definition) => definition.name).join(', '),
);

let manifest = null;
try {
  manifest = JSON.parse(readFileSync(join(HERE, 'package.json'), 'utf8'));
} catch (error) {
  check('package.json parses', false, String(error?.message ?? error));
}
if (manifest) {
  check(
    'package.json declares a version and the bundle patch',
    typeof manifest.version === 'string' &&
      manifest.version.length > 0 &&
      manifest.dsh?.bundle?.patch === './cordis.patch.yml',
    JSON.stringify({ version: manifest.version, dsh: manifest.dsh }),
  );
  if (compatibilityApi) {
    const runtime = compatibilityApi.getDshRuntimeVersion();
    const issue = compatibilityApi.evaluatePluginCompatibility(manifest);
    check(
      `manifest engines.dsh accepts running DSH ${runtime}`,
      issue === undefined,
      JSON.stringify(issue ?? null),
    );
    let entry = null;
    try {
      entry = JSON.parse(readFileSync(join(HERE, 'marketplace', 'entry.json'), 'utf8'));
    } catch (error) {
      check('marketplace/entry.json parses', false, String(error?.message ?? error));
    }
    if (entry) {
      check(
        'marketplace entry verified list names the running DSH runtime',
        Array.isArray(entry.verified) && entry.verified.includes(runtime),
        JSON.stringify({ verified: entry.verified, runtime }),
      );
    }
  }
}

for (const definition of registered) {
  check(`${definition.name}: declares execute()`, typeof definition.execute === 'function');
  check(`${definition.name}: declares output.render()`, typeof definition.output?.render === 'function');
  check(
    `${definition.name}: parameters are an object root`,
    definition.parameters !== null &&
      typeof definition.parameters === 'object' &&
      definition.parameters.type === 'object',
    JSON.stringify(definition.parameters?.type),
  );
  try {
    assertSupportedJsonSchema(definition.parameters);
    check(`${definition.name}: parameter schema accepted`, true);
  } catch (error) {
    check(`${definition.name}: parameter schema accepted`, false, String(error?.message ?? error));
  }
  try {
    assertSupportedJsonSchema(definition.output.schema);
    check(`${definition.name}: output schema accepted`, true);
  } catch (error) {
    check(`${definition.name}: output schema accepted`, false, String(error?.message ?? error));
  }
  check(
    `${definition.name}: declares isConcurrencySafe()`,
    typeof definition.isConcurrencySafe === 'function',
  );
  check(
    `${definition.name}: declares presentCall()`,
    typeof definition.presentCall === 'function',
  );
  let view = null;
  try {
    view = definition.presentCall({});
  } catch (error) {
    check(`${definition.name}: presentCall({}) resolves`, false, String(error?.message ?? error));
  }
  if (view !== null) {
    const kinds = ['read', 'edit', 'delete', 'move', 'search', 'execute', 'fetch', 'other'];
    check(
      `${definition.name}: presentCall({}) returns a valid call view`,
      ['generic', 'terminal', 'diff'].includes(view.card) &&
        typeof view.title === 'string' &&
        (view.card !== 'generic' || view.kind === undefined || kinds.includes(view.kind)),
      JSON.stringify(view),
    );
  }
}

/* ------------------------------------------- schema and argument rejection */

for (const definition of registered) {
  const violations = validateJsonSchemaValue(definition.parameters, {}, 'args');
  check(
    `${definition.name}: accepts an empty argument object`,
    violations.length === 0,
    violations.join('; '),
  );
}

const invalidArgs = [
  ['inim_status', { repo_root: 42 }],
  ['inim_status', { unknown: true }],
  ['inim_build', { clean: 'yes' }],
  ['inim_build', { jobs: 'all' }],
  ['inim_test', { filter: 7 }],
  ['inim_run', { args: 'not-an-array' }],
  ['inim_run', { extra_flags: [1] }],
  ['inim_compile', { opt: 3 }],
  ['inim_compile', { abi_target: 'win32' }],
  ['inim_compile', { output: 42 }],
  ['inim_frontend_probe', { mode: 'bogus' }],
  ['inim_verse', { ops: 'status' }],
  ['inim_verse', { ops: [{ op: 'bogus' }] }],
  ['inim_verse', { ops: [{ op: 'put', value: 'seven' }] }],
];
for (const [name, args] of invalidArgs) {
  const definition = byName.get(name);
  const violations = validateJsonSchemaValue(definition.parameters, args, 'args');
  check(
    `${name}: rejects invalid arguments ${JSON.stringify(args)}`,
    violations.length > 0,
    'schema accepted the invalid value',
  );
}

/** Validate arguments, call the real tool, validate the returned value. */
async function callTool(name, args = {}, options = {}) {
  const definition = byName.get(name);
  if (!definition) {
    check(`${name}: registered`, false);
    return null;
  }
  const argViolations = validateJsonSchemaValue(definition.parameters, args, 'args');
  check(
    `${name}: call arguments ${JSON.stringify(args)} match the schema`,
    argViolations.length === 0,
    argViolations.join('; '),
  );
  if (argViolations.length > 0) return null;
  const exec = options.exec ?? { signal: new AbortController().signal };
  let value;
  try {
    value = await definition.execute(args, exec);
  } catch (error) {
    check(`${name}: execute() resolves`, false, error?.stack ?? String(error));
    return null;
  }
  const outputViolations = validateJsonSchemaValue(definition.output.schema, value, 'value');
  check(`${name}: value matches its output schema`, outputViolations.length === 0, outputViolations.join('; '));
  return value;
}

/* ------------------------------------------------------------- main checks */

let scratch;
let fatal = null;

try {
  scratch = mkdtempSync(join(tmpdir(), 'dsh-inimerse-verify-'));
  console.log(`checkout: ${CHECKOUT}`);
  console.log(`build:    ${BUILD_DIR}`);
  console.log(`dsh tools validator: ${TOOLS_MODULE}`);
  console.log(`scratch:  ${scratch}`);

  const sourcePath = join(scratch, 'verify-source.im');
  writeFileSync(sourcePath, 'say "dsh-inimerse verify"\n', 'utf8');
  const missingScript = join(scratch, `definitely-missing-${process.pid}.im`);

  /* status --------------------------------------------------------------- */
  const status = await callTool('inim_status', {});
  if (status) {
    show('inim_status', {
      ok: status.ok,
      repoRoot: status.repoRoot,
      sourceVersion: status.sourceVersion,
      engineVersion: status.engineVersion,
      binaries: status.binaries,
      capabilities: status.capabilities,
      ctestDeclared: status.ctestDeclared,
      branch: status.git?.branch,
      dirty: status.git?.dirty,
    });
    check('inim_status: reports ok', status.ok === true, JSON.stringify(status).slice(0, 400));
    check('inim_status: inspected the checkout under test', status.repoRoot === CHECKOUT, status.repoRoot);
    check('inim_status: inspected the requested build dir', status.buildDir === BUILD_DIR, status.buildDir);
    check(
      'inim_status: parsed a source version',
      typeof status.sourceVersion === 'string' && status.sourceVersion.length > 0,
      String(status.sourceVersion),
    );
    check(
      'inim_status: parsed the engine --version line',
      typeof status.engineVersion === 'string' && status.engineVersion.includes('inimerse'),
      String(status.engineVersion),
    );
    check('inim_status: detected the engine binary', status.binaries?.engine === true);
    check('inim_status: detected the server binary', status.binaries?.server === true);
    check('inim_status: detected the frontend_probe binary', status.binaries?.frontendProbe === true);
    check(
      'inim_status: reports real engine capabilities',
      Array.isArray(status.capabilities) && status.capabilities.includes('threads'),
      JSON.stringify(status.capabilities),
    );
    check(
      'inim_status: parsed a positive CTest count',
      Number.isInteger(status.ctestDeclared) && status.ctestDeclared > 0,
      String(status.ctestDeclared),
    );
  }

  /* early error paths ---------------------------------------------------- */
  const badRun = await callTool('inim_run', {});
  check(
    'inim_run: rejects neither script nor source with bad_request',
    badRun?.ok === false && badRun?.code === 'bad_request',
    JSON.stringify(badRun),
  );

  const missingRun = await callTool('inim_run', { script: missingScript });
  check(
    'inim_run: reports a missing script as script_missing',
    missingRun?.ok === false && missingRun?.code === 'script_missing',
    JSON.stringify(missingRun),
  );

  const badCompile = await callTool('inim_compile', {});
  check(
    'inim_compile: rejects neither script nor source with bad_request',
    badCompile?.ok === false && badCompile?.code === 'bad_request',
    JSON.stringify(badCompile),
  );

  const missingCompile = await callTool('inim_compile', { script: missingScript });
  check(
    'inim_compile: reports a missing script as script_missing',
    missingCompile?.ok === false && missingCompile?.code === 'script_missing',
    JSON.stringify(missingCompile),
  );

  const badProbe = await callTool('inim_frontend_probe', {});
  check(
    'inim_frontend_probe: rejects neither script nor source with bad_request',
    badProbe?.ok === false && badProbe?.code === 'bad_request',
    JSON.stringify(badProbe),
  );

  const missingProbe = await callTool('inim_frontend_probe', { script: missingScript });
  check(
    'inim_frontend_probe: reports a missing script as script_missing',
    missingProbe?.ok === false && missingProbe?.code === 'script_missing',
    JSON.stringify(missingProbe),
  );

  const unconfigured = await callTool('inim_test', { build_dir: join(scratch, 'no-build') });
  check(
    'inim_test: reports an unconfigured build dir as not_configured',
    unconfigured?.ok === false && unconfigured?.code === 'not_configured',
    JSON.stringify(unconfigured),
  );

  const unsafe = await callTool('inim_build', { build_dir: CHECKOUT });
  check(
    'inim_build: refuses the checkout itself as build_dir',
    unsafe?.ok === false && unsafe?.code === 'unsafe_build_dir',
    JSON.stringify(unsafe),
  );

  const badVerse = await callTool('inim_verse', { verse_id: '' });
  check(
    'inim_verse: rejects an explicitly empty verse_id',
    badVerse?.ok === false && badVerse?.code === 'bad_request',
    JSON.stringify(badVerse),
  );

  const abortedController = new AbortController();
  abortedController.abort();
  const abortedRun = await callTool(
    'inim_run',
    { source: 'say 1\n' },
    { exec: { signal: abortedController.signal } },
  );
  check(
    'inim_run: honors a pre-aborted signal',
    abortedRun?.ok === false && abortedRun?.code === 'aborted' && abortedRun?.aborted === true,
    JSON.stringify(abortedRun),
  );

  const timeoutRun = await callTool('inim_run', { source: 'say 1\n', timeout_ms: 5 });
  check(
    'inim_run: reports a real timeout',
    timeoutRun?.ok === false && timeoutRun?.code === 'timeout' && timeoutRun?.timedOut === true,
    JSON.stringify(timeoutRun),
  );

  /* compile -------------------------------------------------------------- */
  const compileOutput = join(scratch, 'verify.inim');
  const compiled = await callTool('inim_compile', {
    script: sourcePath,
    output: compileOutput,
    desugar: true,
    symbols: true,
    force: true,
  });
  if (compiled) {
    show('inim_compile', {
      ok: compiled.ok,
      output: compiled.output,
      outputExists: compiled.outputExists,
      artifacts: compiled.artifacts,
      argv: compiled.run?.argv,
      stdout: clip((compiled.run?.stdout ?? '').trim().split('\n')),
    });
    check('inim_compile: compiled a real script', compiled.ok === true, JSON.stringify(compiled).slice(0, 500));
    check('inim_compile: output file exists', existsSync(compileOutput));
    check('inim_compile: outputExists reflects the file', compiled.outputExists === true);
    check(
      'inim_compile: lists the .symbols sidecar as a real artifact',
      compiled.artifacts.includes(`${compileOutput}.symbols`) &&
        existsSync(`${compileOutput}.symbols`),
      JSON.stringify(compiled.artifacts),
    );
    check(
      'inim_compile: emits flags before the input path',
      typeof compiled.run?.argv === 'string' &&
        compiled.run.argv.indexOf('compile --desugar --force --symbols') !== -1 &&
        compiled.run.argv.indexOf(sourcePath) > compiled.run.argv.indexOf('--symbols'),
      compiled.run?.argv,
    );
  }

  const incremental = await callTool('inim_compile', {
    script: sourcePath,
    output: compileOutput,
    incremental: true,
  });
  check(
    'inim_compile: incremental run reports up to date',
    incremental?.ok === true &&
      incremental?.outputExists === true &&
      (incremental?.run?.stdout ?? '').includes('up to date'),
    JSON.stringify({
      ok: incremental?.ok,
      code: incremental?.code,
      stdout: incremental?.run?.stdout,
    }),
  );

  const compileTempBefore = countPrefix(BUILD_DIR, 'dsh-inimerse-compile-');
  const inlineOutput = join(scratch, 'inline.inim');
  const inlineCompiled = await callTool('inim_compile', {
    source: 'say 40 + 2\n',
    output: inlineOutput,
    opt: 2,
  });
  check(
    'inim_compile: compiled inline source with --opt 2',
    inlineCompiled?.ok === true &&
      inlineCompiled?.inline === true &&
      existsSync(inlineOutput) &&
      (inlineCompiled?.run?.argv ?? '').includes('--opt 2'),
    JSON.stringify({
      ok: inlineCompiled?.ok,
      code: inlineCompiled?.code,
      argv: inlineCompiled?.run?.argv,
    }),
  );
  const compileTempAfter = countPrefix(BUILD_DIR, 'dsh-inimerse-compile-');
  check(
    'inim_compile: removes the temporary inline source',
    compileTempBefore === compileTempAfter,
    `before=${compileTempBefore} after=${compileTempAfter}`,
  );

  const abiOutput = join(scratch, 'abi-fail.inim');
  const abiFailed = await callTool('inim_compile', {
    script: sourcePath,
    output: abiOutput,
    abi_version: 999,
  });
  check(
    'inim_compile: surfaces a real engine failure (ABI mismatch)',
    abiFailed?.ok === false &&
      abiFailed?.code === 'compile_failed' &&
      abiFailed?.run?.exitCode === 2 &&
      abiFailed?.outputExists === false &&
      (abiFailed?.run?.stderr ?? '').includes('ABI version mismatch') &&
      !existsSync(abiOutput),
    JSON.stringify({
      ok: abiFailed?.ok,
      code: abiFailed?.code,
      exitCode: abiFailed?.run?.exitCode,
      stderr: abiFailed?.run?.stderr,
      outputExists: abiFailed?.outputExists,
    }),
  );

  /* frontend_probe ------------------------------------------------------- */
  const ast = await callTool('inim_frontend_probe', { script: sourcePath, mode: 'ast' });
  if (ast) {
    show('inim_frontend_probe ast', {
      ok: ast.ok,
      mode: ast.mode,
      spanCount: ast.spanCount,
      firstSpans: ast.spans.slice(0, 3),
      argv: ast.run?.argv,
    });
    check('inim_frontend_probe ast: succeeds', ast.ok === true, JSON.stringify(ast).slice(0, 400));
    check(
      'inim_frontend_probe ast: parsed real statement/expression spans',
      ast.spanCount > 0 &&
        ast.spans.length > 0 &&
        ast.spans[0].kind === 'S' &&
        typeof ast.spans[0].name === 'string',
      JSON.stringify(ast.spans.slice(0, 2)),
    );
    check(
      'inim_frontend_probe ast: span count is not truncated for this file',
      ast.spansTruncated === false && ast.spanCount === ast.spans.length,
      `count=${ast.spanCount} returned=${ast.spans.length}`,
    );
  }

  const desugared = await callTool('inim_frontend_probe', { script: sourcePath, mode: 'desugar' });
  check(
    'inim_frontend_probe desugar: succeeds with real spans',
    desugared?.ok === true &&
      desugared?.mode === 'desugar' &&
      desugared?.spanCount > 0 &&
      (desugared?.run?.argv ?? '').includes('--desugar'),
    JSON.stringify({
      ok: desugared?.ok,
      code: desugared?.code,
      spanCount: desugared?.spanCount,
      argv: desugared?.run?.argv,
    }),
  );

  const staged = await callTool('inim_frontend_probe', { script: sourcePath, mode: 'stage' });
  check(
    'inim_frontend_probe stage: returns the desugared source text',
    staged?.ok === true &&
      staged?.mode === 'stage' &&
      typeof staged?.transformed === 'string' &&
      staged.transformed.includes('dsh-inimerse verify') &&
      staged.spans.length === 0,
    JSON.stringify({ ok: staged?.ok, code: staged?.code, transformed: staged?.transformed }),
  );

  const probeTempBefore = countPrefix(BUILD_DIR, 'dsh-inimerse-probe-');
  const inlineProbe = await callTool('inim_frontend_probe', {
    source: 'say 1\n',
    mode: 'ast',
  });
  check(
    'inim_frontend_probe: probes inline source and cleans up the temp file',
    inlineProbe?.ok === true &&
      inlineProbe?.inline === true &&
      inlineProbe?.spanCount > 0 &&
      probeTempBefore === countPrefix(BUILD_DIR, 'dsh-inimerse-probe-'),
    JSON.stringify({
      ok: inlineProbe?.ok,
      code: inlineProbe?.code,
      spanCount: inlineProbe?.spanCount,
      before: probeTempBefore,
      after: countPrefix(BUILD_DIR, 'dsh-inimerse-probe-'),
    }),
  );

  const probeFailed = await callTool('inim_frontend_probe', {
    source: 'say (\n',
    mode: 'ast',
  });
  check(
    'inim_frontend_probe: surfaces a real parse failure',
    probeFailed?.ok === false &&
      probeFailed?.code === 'probe_failed' &&
      probeFailed?.run?.exitCode !== 0,
    JSON.stringify({
      ok: probeFailed?.ok,
      code: probeFailed?.code,
      exitCode: probeFailed?.run?.exitCode,
      stderr: probeFailed?.run?.stderr,
    }),
  );

  /* live ---------------------------------------------------------------- */
  if (LIVE) {
    const inlineBefore = countPrefix(BUILD_DIR, 'dsh-inimerse-inline-');
    const run = await callTool('inim_run', { source: 'say 6 * 42\n' });
    if (run) {
      show('inim_run inline', {
        ok: run.ok,
        exitCode: run.exitCode,
        stdout: clip((run.stdout ?? '').trim().split('\n')),
        argv: run.argv,
      });
    }
    check(
      'inim_run: executed inline source and captured real output',
      run?.ok === true &&
        run?.inline === true &&
        run?.exitCode === 0 &&
        (run?.stdout ?? '').includes('252'),
      JSON.stringify({ ok: run?.ok, code: run?.code, stdout: run?.stdout }),
    );
    const inlineAfter = countPrefix(BUILD_DIR, 'dsh-inimerse-inline-');
    check(
      'inim_run: removes the temporary inline script',
      inlineBefore === inlineAfter,
      `before=${inlineBefore} after=${inlineAfter}`,
    );

    const scriptRun = await callTool('inim_run', {
      script: sourcePath,
      extra_flags: ['--lang', 'en'],
    });
    check(
      'inim_run: runs a script with extra flags before the script path',
      scriptRun?.ok === true &&
        scriptRun?.inline === false &&
        (scriptRun?.argv ?? '').indexOf('--lang en') !== -1 &&
        (scriptRun?.argv ?? '').indexOf('--lang en') < (scriptRun?.argv ?? '').indexOf(sourcePath),
      JSON.stringify({
        ok: scriptRun?.ok,
        code: scriptRun?.code,
        argv: scriptRun?.argv,
        stdout: scriptRun?.stdout,
      }),
    );

    const verseRoot = join(scratch, 'verse-root');
    const roundTrip = await callTool('inim_verse', {
      verse_id: 'loop',
      root: verseRoot,
      create: true,
      ops: [
        { op: 'put', key: 'k1', cell: 'alpha', value: 7 },
        { op: 'undo', key: 'k2', target: 1 },
        { op: 'status' },
      ],
    });
    const putResponse = roundTrip?.responses?.[1];
    const undoResponse = roundTrip?.responses?.[2];
    const statusResponse = roundTrip?.responses?.[3];
    if (roundTrip) {
      show('inim_verse round trip', {
        ok: roundTrip.ok,
        hello: roundTrip.hello,
        ops: roundTrip.ops,
        responses: roundTrip.responses,
        stderr: roundTrip.stderr,
      });
    }
    check('inim_verse: starts a fresh layer and answers hello', roundTrip?.ok === true, JSON.stringify(roundTrip?.hello));
    check('inim_verse: hello negotiates protocol 1 and caps', roundTrip?.hello?.protocol === 1 && Array.isArray(roundTrip?.hello?.caps) && roundTrip.hello.caps.includes('put'), JSON.stringify(roundTrip?.hello));
    check('inim_verse: put acknowledged with server sequence 1', putResponse?.ok === true && putResponse?.seq === 1, JSON.stringify(putResponse));
    check('inim_verse: undo acknowledged at sequence 2', undoResponse?.ok === true && undoResponse?.seq === 2, JSON.stringify(undoResponse));
    check('inim_verse: status shows alpha reverted to 0', statusResponse?.cells?.some((cell) => cell.cell === 'alpha' && cell.value === 0), JSON.stringify(statusResponse?.cells));
    check('inim_verse: created the root directory', existsSync(verseRoot));

    const refused = await callTool('inim_verse', {
      verse_id: 'loop',
      root: verseRoot,
      ops: [{ op: 'put', key: 'k3', cell: 'beta', value: 1, seq: 99 }],
    });
    check(
      'inim_verse: client-supplied authority is refused by the server',
      refused?.ok === true &&
        refused?.responses?.[1]?.ok === false &&
        refused?.responses?.[1]?.code === 'client_authority',
      JSON.stringify(refused?.responses),
    );

    const filtered = await callTool('inim_test', { filter: 'ed25519_probe' });
    check(
      'inim_test: real filtered CTest run passed',
      filtered?.ok === true &&
        filtered?.total === 1 &&
        filtered?.failed === 0 &&
        filtered?.passed === 1 &&
        filtered?.run?.exitCode === 0,
      JSON.stringify({
        ok: filtered?.ok,
        code: filtered?.code,
        total: filtered?.total,
        failed: filtered?.failed,
        argv: filtered?.run?.argv,
        stdoutTail: clip((filtered?.run?.stdout ?? '').trim().split('\n')),
      }),
    );

    const noTests = await callTool('inim_test', {
      filter: `no-such-test-${process.pid}`,
    });
    check(
      'inim_test: reports a filter with no matches as no_tests',
      noTests?.ok === false && noTests?.code === 'no_tests',
      JSON.stringify({
        ok: noTests?.ok,
        code: noTests?.code,
        stdout: noTests?.run?.stdout,
        stderr: noTests?.run?.stderr,
      }),
    );
  }

  /* build --------------------------------------------------------------- */
  if (BUILD) {
    const built = await callTool('inim_build', { target: 'inimerse', jobs: 2 });
    if (built) {
      show('inim_build configure+build', {
        ok: built.ok,
        configure: built.configure && { ok: built.configure.ok, argv: built.configure.argv },
        build: built.build && {
          ok: built.build.ok,
          argv: built.build.argv,
          stdoutTail: clip((built.build.stdout ?? '').trim().split('\n'), 5),
        },
        warnings: built.warnings,
        errors: built.errors,
      });
    }
    check(
      'inim_build: real configure and build of inimerse succeeded',
      built?.ok === true &&
        built?.configure?.ok === true &&
        built?.build?.ok === true &&
        (built?.build?.argv ?? '').includes('--target inimerse'),
      JSON.stringify({
        ok: built?.ok,
        code: built?.code,
        configureOk: built?.configure?.ok,
        buildOk: built?.build?.ok,
        argv: built?.build?.argv,
      }),
    );
    check(
      'inim_build: reports integer diagnostic counts',
      Number.isInteger(built?.warnings) && Number.isInteger(built?.errors),
      JSON.stringify({ warnings: built?.warnings, errors: built?.errors }),
    );

    const skipConfigure = await callTool('inim_build', {
      skip_configure: true,
      target: 'inimerse',
      jobs: 2,
    });
    check(
      'inim_build: skip_configure builds without a configure step',
      skipConfigure?.ok === true &&
        skipConfigure?.configure === null &&
        skipConfigure?.build?.ok === true,
      JSON.stringify({
        ok: skipConfigure?.ok,
        code: skipConfigure?.code,
        configure: skipConfigure?.configure,
        argv: skipConfigure?.build?.argv,
      }),
    );
  }
} catch (error) {
  fatal = error;
  check('verification completes without an unexpected exception', false, error?.stack ?? String(error));
} finally {
  if (scratch) {
    try {
      rmSync(scratch, { recursive: true, force: true });
    } catch (error) {
      check('verify removes its scratch directory', false, String(error?.message ?? error));
    }
  }
}

/* ------------------------------------------------------------ final report */

const passed = checks.filter((entry) => entry.ok).length;
for (const entry of checks) {
  if (!entry.ok) console.log(`FAIL  ${entry.name}${entry.detail === '' ? '' : ` — ${entry.detail}`}`);
}
const modes = [
  LIVE ? 'live' : null,
  BUILD ? 'build' : null,
].filter(Boolean);
console.log(
  `\ndsh-inimerse verify: ${passed}/${checks.length} checks passed` +
    `${modes.length > 0 ? ` (${modes.join('+')})` : ''}`,
);
if (fatal) console.error(fatal?.stack ?? String(fatal));
process.exit(failures.length === 0 ? 0 : 1);
