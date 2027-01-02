# dsh-inimerse — Inimerse / Infiverse harness bridge

**Version 0.2.0.** A DSH (Cordis) **Host-only bundle** that turns the Inimerse
engine from "something a session shells out to with ad-hoc `bash`" into a
first-class harness capability. Requires DSH **0.3.0-rc.4 or newer**; this
version was verified against 0.3.0-rc.4, 0.4.0-rc.2 and Inimerse 0.7.0.

Instead of every session re-deriving the same pipelines — locate the checkout,
configure CMake, parse `ctest` output, remember the `inimerse compile` option
order, decode `frontend_probe` span lines, or speak the `inim-server` line
protocol — the seven tools below are declared once and return **structured
JSON**. A session learns the engine's real state (warnings, failing test names,
server-assigned sequence numbers, protocol refusals, produced artifacts) as
data, not as scraped text.

## The harness model

| Layer | What it is | Where it lives |
| --- | --- | --- |
| Engine | The Inimerse interpreter, compiler and P1 Verse runtime | `src/`, built into `build/` |
| Boundary | `inim-server` / `inim-client`: newline-delimited canonical JSON over stdin/stdout | `src/verse/{server,client,protocol}.c` |
| Harness | DSH driving the engine as a declared capability | this bundle |

The bundle is the top layer only. It owns **no** engine logic: every mutation it
performs goes through the real binaries, so the boundary rules the engine
enforces — the server assigns `seq`/`rev`, a client may not assert final state,
an unanchored log refuses a session — apply unchanged. Several tools exist
precisely to make those refusals *visible* rather than to paper over them.

## Tools

### `inim_status` — read-only project snapshot

Reports the checkout and build directory in use, the `INIMERSE_PACKAGE_VERSION`
declared in `CMakeLists.txt`, the `inimerse --version` output, which binaries
exist (`inimerse`, `inim-server`, `inim-client`, `frontend_probe`), the engine's
`capabilities` output, git branch + last commit + dirty files + ahead/behind,
the CTest `add_test(` count declared in `CMakeLists.txt`, and the current
`docs/*.md` files.

Concurrency-safe. Call it before building or testing to avoid acting on a stale
tree.

### `inim_build` — configure and build

`cmake -S <repo> -B <build> -DCMAKE_BUILD_TYPE=Release` followed by
`cmake --build <build> -j`. Returns both steps' exit codes and durations,
**warning and error counts**, the actual command lines, and the tail of the log.

Options: `clean` (wipe the build directory first — the release-gate path),
`skip_configure`, `target`, `jobs`, `build_type`, `build_dir`. A build directory
that is the checkout itself (or an ancestor of it) is refused as
`unsafe_build_dir`.

Not concurrency-safe: two builds in one directory fight over the same files.

### `inim_test` — run the CTest suite

Returns `total` / `passed` / `failed` and the **names of the failing tests**,
parsed from CTest's own output. Options: `filter` (`--tests-regex`), `label`
(`--label-regex`), `jobs`, `output_on_failure` (default on), `timeout_ms`.
An unconfigured build directory is reported as `not_configured`; CTest's
"No tests were found!!!" result becomes `no_tests`.

The plugin reports CTest's verdict and does not re-judge it. In particular a test
registered `WILL_FAIL TRUE` is *expected* to fail and CTest counts it as passing;
silently inverting that here would hide the distinction the registration encodes.

### `inim_run` — execute a script

Either `script` (a `.im` file in the checkout, absolute or relative) or `source`
(an inline snippet written to a scratch file under the build directory).
Returns stdout, stderr, exit code, duration and timeout status.

`extra_flags` are placed **before** the script path, where the engine parser
accepts them: `--safe`, `--no-mods`, `--lint`, `--limit-mem`, `--limit-vram`,
`--limit-time`, `--desugar`, `--show-markers`, `--lang en|zh`. Arguments meant
for the script go in `args`, after the script path.

The engine prints module-load notices on stdout before the program's own
output; the tool passes the stream through unmodified rather than filtering it,
because a filter that guesses which lines are noise would eventually eat a
program's real output. Temporary inline sources are removed on every exit path,
including timeout and abort.

### `inim_compile` — compile `.im` to bytecode, wasm or AOT

Wraps `inimerse compile`, with the flags emitted before the input path (the
engine parser stops scanning options at the first positional argument).

Options: `script` / `source`, `output`, `desugar`, `opt` (`0|1|2`),
`incremental`, `force`, `symbols`, `aot`, `abi_version`, `abi_target`
(`host|wasm|wasm32`), `reproducible`, `debug_info`, `show_markers`, `lang`
(`en|zh`), `extra_flags`, `timeout_ms`.

The result reports `output`, `outputExists`, and only the artifacts that
actually exist: `<output>.symbols` with `symbols`, `<output>.dbg` and
`<output>.debug_line` with `debug_info`, `<output>.build.json` with
`reproducible`. Without `output`, the engine's defaults apply (`.inim`,
`.wasm` for wasm targets, `<input>.exe` for `aot`). A successful engine exit
that produced no file is reported as `output_missing`; non-zero engine exits
become `compile_failed` with the engine's stderr preserved.

### `inim_frontend_probe` — inspect the real frontend

Runs the built `frontend_probe` binary. Modes:

- `ast` (default): prints statement/expression spans as JSON objects
  `{kind, name, start, end, line, col, endLine, endCol}` parsed from the
  `S|E name start end line col endLine endCol` lines. `spanCount` is the full
  count and `spansTruncated` is true if the 1000-span safety cap was reached.
- `desugar`: the same spans for the desugared AST (`--desugar`).
- `stage`: the desugared source text (`--stage`) in `transformed`.

Source can be a `script` or inline `source` (temporary file removed after the
call). A parse error is returned as `probe_failed` with the probe's stderr and
exit code, not thrown.

### `inim_verse` — drive a Verse layer across the real process boundary

Starts `inim-server <root> <verse_id>`, performs the `hello` handshake, applies
the requested `ops` in order, and closes with `bye`. Returns the **verbatim
protocol transcript**.

```jsonc
// op = put
{ "op": "put", "key": "idem-key", "cell": "alpha", "value": 7 }
// op = undo — target is the sequence number to revert
{ "op": "undo", "key": "idem-key", "target": 1 }
// also: { "op": "status" }, { "op": "drain" }, { "op": "bye" }
```

`inim-server` creates the verse layer on demand; there is no separate
"create" protocol message. `create` remains accepted for backward compatibility
and the root directory is always created if needed. The old implementation's
attempt to invoke `inim-client ... create` treated `create` as a scenario-file
path; that call is gone.

The tool never sends `seq`, `rev`, `head`, `balance`, `state_hash` or
`committed`: those are the server's to assign, and a request carrying one is
refused with `client_authority` by design. To keep that refusal observable,
extra fields on an op are forwarded verbatim rather than stripped. Round-tripping
that refusal is part of verification.

Two session rules are load-bearing and reflected in the output:

- `put` / `undo` require a successful `hello`, otherwise `no_session`.
- `drain` / `status` are deliberately reachable **without** a session. When an
  anchor mismatch blocks `hello`, an operator still needs to inspect and advance
  recovery — and `status` carries its own anchor gate, so it refuses rather than
  presenting tampered values as committed.

`anchorMismatch: true` means the server exited **2**, its own signal that the
durable commit pointer no longer matches the log. `parseErrors` lists stdout
lines that were not JSON objects.

## Configuration

The bundle declares no `Config` schema on purpose: a Host-only bundle that
imports nothing cannot validate one, and a half-checked schema would be worse
than reading defensively. Every key is optional and falls back to a default.
Explicit `repo_root` / `build_dir` tool arguments re-derive the sibling binary
paths, so a call cannot silently use binaries from a different build directory.

| Key | Default | Meaning |
| --- | --- | --- |
| `repoRoot` | `/home/sakiko/inimerse` | checkout the tools operate on |
| `buildDir` | `<repoRoot>/build` | CMake build directory |
| `engineBin` | `<buildDir>/inimerse` | `inimerse` binary |
| `serverBin` | `<buildDir>/inim-server` | `inim-server` binary |
| `clientBin` | `<buildDir>/inim-client` | `inim-client` binary (reported by status) |
| `frontendProbeBin` | `<buildDir>/frontend_probe` | `frontend_probe` binary |
| `jobs` | `0` (all cores) | parallel job count |
| `timeoutMs` | `120000` | default wall-clock limit per call |
| `env` | `{}` | extra environment for child processes |

## Real CLI reference

The plugin tracks these actual `inimerse` 0.7.0 commands; older notes that named
`--language`, `--markers` or `--bytecode` as options were wrong. The real
spellings are `--lang en|zh`, `--show-markers`, and the `bytecode` **subcommand**
(`inimerse bytecode <input.im>`).

- `inimerse run <script.im|script.inim> [args...]` with `--safe`, `--no-mods`,
  `--lint`, `--limit-mem MB`, `--limit-vram MB`, `--limit-time SEC`,
  `--desugar`, `--show-markers`, `--lang en|zh`, plus `-O0|-O1|-O2|--opt=0|1|2`.
- `inimerse compile <input.im> [output]` with `--incremental|--force|--symbols`,
  `--abi-version N`, `--abi-target host|wasm|wasm32`, `--aot`, `--reproducible`,
  `--debug-info`, `--desugar`, `--show-markers`, `--lang en|zh`, `--opt`.
  (`--opt` is not supported for wasm output.)
- `inimerse --desugar <input> [output]`, `--lint`, `--run-desugar`,
  `--show-markers`, `--lang`, `--opt=0|1|2`, `capabilities`, `bytecode`,
  `symbols`, `profile`, `debug`, `build`, `errors [--json]`, `--version`, `--help`.

## Install

Installed into a DSH profile from this package directory:

```
dsh plugin --profile web add /path/to/Inimerse/tools/dsh-inimerse
```

The profile's `package.json` will then point at this directory (a `file:`
dependency). Do not hand-edit the profile to install the bundle. Restart the
profile host after installing or updating a Host-only bundle so the new module
is loaded.

## Verify

```
node tools/dsh-inimerse/verify.mjs                # registration, schemas, status, compile, probe, errors
node tools/dsh-inimerse/verify.mjs --live         # + real run, Verse round trip, filtered CTest
node tools/dsh-inimerse/verify.mjs --build        # + real CMake configure/build through inim_build
node tools/dsh-inimerse/verify.mjs --all          # both
```

`verify.mjs` loads the plugin outside DSH, captures the registrations, and
asserts each parameter and output schema against the running DSH validator's
own `assertSupportedJsonSchema` — the exact check `ctx.tools.register` runs,
which aborts activation when it fails. It then calls every tool and validates
each returned value against the tool's own output schema, because a value the
schema rejects turns a *successful* call into `INVALID_TOOL_OUTPUT`. Every
assertion is against real tool output from the binaries in the checkout under
test; nothing is mocked.

The verifier discovers `@deepseek-ai/dsh-tools` from `$DSH_TOOLS_MODULE`, or
from `$DSH_HOME/profiles/<name>/node_modules` (`web`, `tui`, `headless`). It
always drives **the checkout it lives in** (unless `INIMERSE_BUILD_DIR` is set),
not the `repoRoot` in `cordis.patch.yml`: that key is an absolute path for the
*installed* plugin, so honouring it here would make a worktree or a fresh clone
verify some other tree. The config is still read, and a mismatch is printed as
a `note:` line.

Live checks are idempotent: Verse roots live under a fresh `mkdtemp` scratch
directory which is removed in a `finally` block, so sequence numbers start at 1
on every run. Inline-source cleanup is asserted by counting the tool-named
temporary files in the build directory before and after a call.

## Design notes

- **No dependencies, no build step.** The module imports only Node builtins, so
  the loaded file is the authored file. This is why the config is read
  defensively and the tool schemas are plain JSON Schema rather than
  `defineTool` spec objects.
- **Expected failures are values, not throws.** A missing binary, a failing
  build, a timed-out suite, a parse error and a refused protocol op all return
  `ok: false` with a machine-readable `code` and the engine's own diagnostics.
  Throwing would replace the engine's error text with a stack trace.
- **Nothing is inferred.** `inim_verse` reports the JSON lines the server
  produced, in order. `inim_compile` lists artifacts only after observing them
  on disk. It does not synthesise a summary of a mutation it did not see
  acknowledged.
- **A cancelled call kills its child.** A build that outlived its tool call
  would keep writing to the build directory while a later call reads it.
- **Real CLI order matters.** `inim_compile` places flags before the input path
  because the engine stops parsing options at the first positional argument;
  `inim_run` places script arguments after the script path.
