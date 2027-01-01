# Legacy root tests

These 15 `.im` scripts used to sit in the repository root. They were added in
commit `8248e08e` ("Release Infiverse 0.2.0", 2026-08-27) and were migrated
here with `git mv`; their content was also updated to the current Inimerse
syntax and API. They are therefore **not** byte-identical moves like the
batch-2 files listed in [docs/HYGIENE.md](../../docs/HYGIENE.md) §10.

## What each file checks

| File | Purpose | Result on Linux (`--no-mods`) |
| --- | --- | --- |
| `task8.im` | task `start`/`join`, cooperative `yield`, return value | PASS (`TASK8_DONE`) |
| `task9.im` | semicolon-separated statements on one line | PASS (`TASK9_DONE`) |
| `task_spec_test.im` | task start/join, duplicate start, stop, release+start restart, `send` wakeup | PASS (`TASK_SPEC_DONE`) |
| `taskgc.im` | task allocation loop with periodic `gc_auto`/`gc_now` | PASS (`TASK_GC_DONE`) |
| `test_cmd.im` | mock chat command dispatch: permissions, `/play`, `/back`, `/who`, `/tp`, `/give`, `/clear`, chat lines | PASS (`TEST_CMD_DONE`) |
| `test_mech.im` | debugger stop-point mechanism: `dbg_wait_boundary`, `dbg_resume`, pause | PASS (`ALL_DONE`), requires debugger builtins |
| `test_mech2.im` | same mechanism while the main thread keeps running; records `dbg_ip()` values | PASS (`ALL_DONE`), requires debugger builtins |
| `test_room.im` | room server start/join/wrong-password/status/rooms/stop lifecycle | SKIP on POSIX (explicit, exit 0); Windows-only full branch |
| `test_safe.im` | capability gating in normal mode and `--safe` (`exec`, `read_file`, `write_file`) | PASS both modes (normal: exec/read/write allowed; `--safe`: exec blocked, read/write allowed on POSIX) |
| `test_server.im` | `server_ports`, `port_check`, `port_pid`, `lan_ip`, `server_rooms` shape/sanity | PASS (`TEST_SERVER_DONE`) |
| `timeout_test.im` | control script for an external watchdog; should run forever | expected to be killed: GNU `timeout 2` returns 124 |
| `try_bare_test.im` | bare `try` (without `catch`) swallows the exception, including nested cases | PASS (`done`) |
| `try_dbg_test.im` | bare `try` while the debugger is active; checks control flow after the swallowed throw | PASS (`TRY_DBG_DONE`), requires debugger builtins |
| `try_dbgvar_test.im` | `dbg_var` after a bare `try`; variable listing is printed for inspection | PASS (`after`), requires debugger builtins |
| `try_edge_test.im` | bare `try` in a function, inside a catch handler, in a loop, and propagation outside its scope | PASS (`edge-ok`) |

## Running

Run from the repository root. The engine changes the process working directory
to the script's directory, so `test_safe.im` can read itself with the relative
path `test_safe.im`.

```bash
for t in task8 task9 task_spec_test taskgc test_cmd test_mech test_mech2 \
         test_room test_server try_bare_test try_dbg_test try_dbgvar_test \
         try_edge_test; do
  build/inimerse --no-mods run "examples/legacy/$t.im" || break
done

export LEGACY_TMP="$(mktemp -d)"
LEGACY_TMP="$LEGACY_TMP" build/inimerse --no-mods run examples/legacy/test_safe.im
LEGACY_TMP="$LEGACY_TMP" build/inimerse --no-mods --safe run examples/legacy/test_safe.im
INIMERSE_ROOMS_DIR="$LEGACY_TMP/rooms" build/inimerse --no-mods run examples/legacy/test_server.im

# Control script: expect GNU timeout's 124 after two seconds.
timeout 2 build/inimerse --no-mods run examples/legacy/timeout_test.im
echo "timeout_test rc=$?"

rm -rf "$LEGACY_TMP"
```

`test_safe.im` requires `LEGACY_TMP` and writes only
`$LEGACY_TMP/safetest.txt`. `test_server.im` does not require
`INIMERSE_ROOMS_DIR`; setting it isolates the room listing from any real rooms
on the host. `test_room.im` creates its fixture project and report under
`LEGACY_TMP`, `INIMERSE_PROJECTS_DIR` and `INIMERSE_ROOMS_DIR` and does **not**
write to a drive-letter path.

## Platform boundaries and known engine gaps

These are real current limits, not test conveniences:

1. **`test_room.im` is a POSIX platform skip.** `src/mod/server_mod_posix.c`
   does not implement the lifecycle the legacy test expects:
   `server_join`/`server_status` probe the room port at `room+1`, while the
   child's HTTP bridge listens at `room+10`, so `server_join` returns
   `ROOM_NOT_FOUND` for a running room; `server_stop` kills only the `/bin/sh`
   wrapper and leaves the engine child alive. On POSIX the test prints
   `test_room SKIP: ...` and exits 0. The full Windows branch in the script
   exercises `server_start`/`server_join`/`server_status`/`server_rooms`/
   `server_stop` plus a fixture project; it has **not** been executed on this
   Linux host. On Windows it also needs `hl_bridge.exe` beside the engine (or
   `INIMERSE_BRIDGE`), `INIMERSE_PROJECTS_DIR`, `INIMERSE_ROOMS_DIR` and
   `LEGACY_TMP`.
2. **`restart` after `stop` is not safe to assert.** The legacy
   `restart tw3` statement can segfault the engine (observed rc 139). The
   stable sequence is `thread_release("tw3")` followed by `start tw3`, which
   `task_spec_test.im` now uses; the test still covers restarting a task.
3. **A timed `recv m, 5` is not woken early by `send`.** It waits the full
   timeout (measured 5001 ms). `task_spec_test.im` uses an untimed `recv` to
   verify the wakeup path and asserts the join completes in under 2 s; the
   timed-recv limitation is recorded here instead of being hidden by a 5 s
   sleep.
4. **Debug tests require the debugger builtins** (`dbg_set_active`,
   `dbg_pause_now`, `dbg_wait_boundary`, `dbg_resume`, `dbg_ip`, `dbg_var`).
   They pass on this Linux build; Windows execution was not verified here.
5. **`test_safe.im` is platform-adaptive.** On POSIX `--safe` blocks `exec`
   but `read_file`/`write_file` are unguarded; on Windows `io_mod` guards all
   three. The test compares each operation with `spi_has(...)` so it asserts
   the actual contract on either platform. Only the Linux runs above were
   executed.
6. **`test_server.im` is platform-adaptive.** POSIX exposes 19 candidate room
   ports; Windows exposes 6 fixed ports. The test checks the platform's shape
   and the query invariants; only the POSIX run was executed.

7. **Platform marker.** Legacy scripts use `spi_has("time_ms")` (POSIX-only
   runtime builtin) to select their POSIX branch; `list_dir` is no longer a
   platform marker after Windows gained `list_dir` in P0-1b.

## CTest

These files are intentionally **not** registered in CTest and were not added to
`CMakeLists.txt`. Some require environment variables, safe-mode toggling, a
Windows-only server/bridge, or an external watchdog, and the legacy suite is
kept as manual coverage rather than expanding the managed test surface. No
`EXP_CTEST` or BOARD §3/§14 counts change.

## Migration changes

Besides moving the files, the updates were:

- `test_safe.im`: removed `block_test.im` (no longer exists) and `D:/_server_test.txt`; reads its own file and uses `$LEGACY_TMP`.
- `test_server.im`: removed `D:/_server_test.txt` writes; asserts output shape directly.
- `test_room.im`: replaced `D:/_room*.txt` writes with a temp report and assertion; POSIX skip / Windows branch.
- `test_cmd.im`: removed the no-longer-existing `rand_int` builtin (deterministic guest count) and added assertions.
- `task_spec_test.im`: replaced the removed `thread_state` builtin with `thread_result`/`result_value`; replaced unsafe `restart` with `thread_release`+`start`; untimed `recv` for wakeup; added assertions.
- `test_mech2.im`: collected `dbg_ip()` values with `push` instead of `ips + [ip]`; added assertions.
- `task8`, `task9`, `taskgc`, `try_*`, `test_mech`, `timeout_test`: added explicit assertions or clarifying comments while preserving their original intent. `timeout_test` remains an unbounded control script.
