"""Engine-side desugaring: `inimerse --desugar` rewrites `say@target expr`.

`say@target` is the one documented rewrite (docs/API.md §3.2) that is
*unreachable* without the desugarer, because `@` has no case in the lexer at all
(docs/API.md §3.2.1): the engine rejects the sugar and only `--desugar` turns it
into `say_target("target", expr)`.  That makes it worth an executable pin rather
than a hand-run.

This replaces tools/desugar_probe.sh, which was the only executable evidence for
the whole `--desugar` channel and was referenced by nothing -- so it never ran in
any suite.  Same three assertions, plus the negative control that the engine does
*not* accept the sugar on its own; ported to Python so it also runs on Windows,
where the shell probe could not.
"""
import os
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = 'say@chat "hello"\nsay@ai "trace";\nprint "plain"\n'
REWRITES = ('say_target("chat", "hello")', 'say_target("ai", "trace")', 'say "plain"')

# (label, source, expected original line/column of the `@` parse error).
# Every rewrite shifts the `@` column in the desugared text, so an unmapped
# parser would report a different column (or a different line).
ERROR_CASES = (
    ("print", 'print "x" @\n', 1, 11),
    ("increment", 'x++ @\n', 1, 5),
    ("and", 'x = a && @\n', 1, 10),
    ("or", 'x = a || @\n', 1, 10),
    ("unless", 'unless x @ {\n', 1, 10),
    ("say_at", 'say@chat @\n', 1, 10),
    ("fn", 'fn @\n', 1, 4),
    ("eof", 'fn', 1, 3),
    ("after_line", 'print "ok"\nprint "x" @\n', 2, 11),
    ("cr_after_line", 'print "ok"\rprint "x" @', 2, 11),
    ("crlf_after_line", 'print "ok"\r\nprint "x" @', 2, 11),
)


def find_engine():
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).resolve()
    candidates = []
    env = os.environ.get("INIMERSE_BIN")
    if env:
        candidates.append(Path(env))
    for _dir in ("build", "build-local", "build-windows-gcc", "build-py"):
        for _name in ("inimerse", "inimerse.exe"):
            candidates.append(Path(_dir) / _name)
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand.resolve()
    return None


def find_probe(engine):
    if len(sys.argv) > 2:
        return Path(sys.argv[2]).resolve()
    env = os.environ.get("INIMERSE_FRONTEND_PROBE")
    if env:
        return Path(env).resolve()
    for name in ("frontend_probe", "frontend_probe.exe"):
        cand = engine.parent / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand.resolve()
    return None


def run_probe(probe, args):
    proc = subprocess.run([str(probe)] + args, capture_output=True, text=False,
                          timeout=60)
    return proc


def probe_rows(probe, path, desugar):
    argv = ["--desugar", str(path)] if desugar else [str(path)]
    proc = run_probe(probe, argv)
    if proc.returncode != 0:
        raise AssertionError(f"frontend_probe {' '.join(argv)} exited {proc.returncode}: "
                             f"{proc.stderr.decode('utf-8', 'replace')}")
    rows = []
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) != 8:
            raise AssertionError(f"bad probe line: {line!r}")
        kind, name, start, end, ln, col, endln, endcol = parts
        rows.append((kind, name, int(start), int(end), int(ln), int(col),
                     int(endln), int(endcol)))
    return rows


def same_positions(a, b):
    """Rows that describe the same node on the same original line/column."""
    return [(r[0], r[1], r[4], r[5], r[6], r[7]) for r in a] == \
           [(r[0], r[1], r[4], r[5], r[6], r[7]) for r in b]


def check_stage(engine, probe, td):
    """The rewrite is a compiler front-end stage, not a CLI side path.

    compiler_desugar_stage_apply() must produce exactly the bytes the external
    `--desugar` writer emits, and parse_program_mapped() must put AST spans
    back on the original source's line/column when the stage ran.
    """
    # Stage bytes equal the CLI writer bytes, including CRLF/no-final-newline
    # inputs that shift line/column state.
    byte_cases = {
        "plain": SOURCE,
        "crlf": 'say@chat "hello"\r\nx = 1\r\n',
        "no_eol": 'say@ai "trace"',
        "blank": '\n\nsay@chat "hello"\n\n',
        "mixed": 'a = 1\rsay@chat "hi"\nstate = 2',
    }
    for label, source in byte_cases.items():
        src = Path(td) / f"stage_{label}.im"
        out = Path(td) / f"stage_{label}.out.im"
        src.write_bytes(source.encode("utf-8"))
        st = run_probe(probe, ["--stage", str(src)])
        if st.returncode != 0:
            raise AssertionError(f"stage {label}: probe exited {st.returncode}: "
                                 f"{st.stderr.decode('utf-8', 'replace')}")
        rc = subprocess.run([str(engine), "--desugar", str(src), str(out)],
                            capture_output=True, timeout=60)
        if rc.returncode != 0:
            raise AssertionError(f"stage {label}: --desugar exited {rc.returncode}")
        if st.stdout != out.read_bytes():
            raise AssertionError(
                f"stage {label}: compiler stage bytes differ from --desugar writer\n"
                f"stage={st.stdout!r}\ncli={out.read_bytes()!r}")

    # AST spans after the stage must name the ORIGINAL source positions.
    # Line 1 is the rewritten sugar; line 2 is untouched and must match the
    # same parse with the stage off, which is the compile-time guarantee.
    sugared = Path(td) / "stage_span.im"
    sugared.write_bytes(b'say@chat "hello"\nx = 1\n')
    plain = Path(td) / "stage_span_plain.im"
    # Same line 2 with no sugar, so only the stage's presence differs.
    plain.write_bytes(b'\nx = 1\n')
    mapped = probe_rows(probe, sugared, True)
    unmapped_plain = probe_rows(probe, plain, False)
    line2 = [r for r in mapped if r[4] == 2]
    if not line2:
        raise AssertionError(f"no mapped AST spans on original line 2: {mapped!r}")
    if not same_positions(line2, unmapped_plain):
        raise AssertionError(
            "mapped spans for line 2 differ from the stage-off parse:\n"
            f"mapped={line2!r}\nstage-off={unmapped_plain!r}")
    first = [r for r in mapped if r[4] == 1]
    if not first:
        raise AssertionError(f"the sugared statement has no span at original line 1: {mapped!r}")
    for r in first:
        if r[5] < 1:
            raise AssertionError(f"bad mapped column on original line 1: {r!r}")
    # The stage-off path still refuses the sugar (default is unchanged).
    off = run_probe(probe, [str(sugared)])
    if off.returncode == 0:
        raise AssertionError("frontend_probe without --desugar accepted say@chat; "
                             "the stage must stay default-off")

    # Malformed input AFTER a rewrite maps its diagnostic to the original
    # position through the compiler front-end (run --desugar), and matches
    # the position reported by the explicit preprocess+run path.
    bad = Path(td) / "stage_bad.im"
    bad.write_bytes(b'say@chat "hi"\nx = 1 @\n')
    good_out = Path(td) / "stage_bad.out.im"
    rc = subprocess.run([str(engine), "--desugar", str(bad), str(good_out)],
                        capture_output=True, timeout=60)
    if rc.returncode != 0:
        raise AssertionError("--desugar failed on stage_bad.im")
    r_internal = subprocess.run([str(engine), "--err-json", "--no-mods", "run",
                                 "--desugar", str(bad)],
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=60)
    r_external = subprocess.run([str(engine), "--err-json", "--no-mods", "run",
                                 str(good_out)],
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=60)
    e_internal = json_error(r_internal.stderr, "stage_bad internal")
    e_external = json_error(r_external.stderr, "stage_bad external")
    if (e_internal.get("line"), e_internal.get("col")) != (2, 7):
        raise AssertionError(f"internal stage mapped the error to "
                             f"{e_internal.get('line')}:{e_internal.get('col')}, want 2:7")
    if (e_external.get("line"), e_external.get("col")) != (2, 7):
        raise AssertionError(f"external preprocessed path reported "
                             f"{e_external.get('line')}:{e_external.get('col')}, want 2:7")


def json_error(stderr, label):
    for line in reversed(stderr.splitlines()):
        line = line.strip()
        if line.startswith("{") and '"error"' in line:
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                pass
    raise AssertionError(f"{label}: no JSON diagnostic in stderr:\n{stderr}")


def main():
    engine = find_engine()
    if not (engine): raise AssertionError("inimerse engine binary not found (set INIMERSE_BIN to override, or pass it as argv[1])")
    probe = find_probe(engine)
    if not (probe): raise AssertionError("frontend_probe binary not found (pass it as argv[2], or set INIMERSE_FRONTEND_PROBE; it lives beside the engine in the build dir)")
    with tempfile.TemporaryDirectory(prefix="inimerse-desugar-") as td:
        src = Path(td) / "in.im"
        out = Path(td) / "out.im"
        src.write_text(SOURCE, encoding="utf-8")

        rc = subprocess.run([str(engine), "--desugar", str(src), str(out)],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=60)
        if not (rc.returncode == 0): raise AssertionError(f"inimerse --desugar exited {rc.returncode}\n{rc.stdout}\n{rc.stderr}")
        if not (out.is_file()): raise AssertionError(f"inimerse --desugar wrote no output file\n{rc.stderr}")
        text = out.read_text(encoding="utf-8")
        for needle in REWRITES:
            if not (needle in text): raise AssertionError(f"the desugared output is missing {needle!r}:\n{text}")

        # Negative control: the same source without --desugar must be refused.
        # If this ever starts passing, `say@target` has become core syntax and
        # docs/API.md §3.2.1 ("仅经脱糖") is stale.
        rc2 = subprocess.run([str(engine), "--no-mods", str(src)],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60)
        if not (rc2.returncode != 0): raise AssertionError("the engine ran `say@chat` without --desugar; the rewrite is no longer "
            f"the only path\n{rc2.stdout}\n{rc2.stderr}")

        # `compile --desugar` is the post-subcommand spelling of the same
        # explicit front-end stage; it must match the long-standing
        # `--run-desugar compile` path byte for byte.
        compile_desugar = Path(td) / "compile_desugar.inim"
        rc3 = subprocess.run(
            [str(engine), "--no-mods", "compile", "--desugar", str(src), str(compile_desugar)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc3.returncode == 0):
            raise AssertionError(f"compile --desugar exited {rc3.returncode}\n{rc3.stdout}\n{rc3.stderr}")
        if not (compile_desugar.is_file()):
            raise AssertionError(f"compile --desugar wrote no output file\n{rc3.stderr}")
        compile_ref = Path(td) / "compile_desugar_ref.inim"
        rc4 = subprocess.run(
            [str(engine), "--no-mods", "--run-desugar", "compile", str(src), str(compile_ref)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc4.returncode == 0):
            raise AssertionError(f"--run-desugar compile exited {rc4.returncode}\n{rc4.stdout}\n{rc4.stderr}")
        if (compile_desugar.read_bytes() != compile_ref.read_bytes()):
            raise AssertionError("compile --desugar output differs from --run-desugar compile output")

        # The successful run spelling must also execute the rewrite, not just
        # parse the source.
        rc_run = subprocess.run(
            [str(engine), "--no-mods", "run", "--desugar", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_run.returncode == 0 and "[chat] hello" in rc_run.stdout and "plain" in rc_run.stdout):
            raise AssertionError(f"run --desugar failed: rc={rc_run.returncode}\n{rc_run.stdout}\n{rc_run.stderr}")
        rc_run_no = subprocess.run(
            [str(engine), "--no-mods", "run", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if (rc_run_no.returncode == 0):
            raise AssertionError("run without --desugar accepted `say@chat`")

        # The explicit post-subcommand spelling is accepted by every command
        # whose front end calls parse_script_or_desugared: buildc, bytecode,
        # symbols and profile as well as compile/run.
        buildc_src = Path(td) / "buildc_src.im"
        buildc_src.write_text(SOURCE, encoding="utf-8")
        rc_bc = subprocess.run(
            [str(engine), "--no-mods", "buildc", "--desugar", str(buildc_src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_bc.returncode == 0):
            raise AssertionError(f"buildc --desugar exited {rc_bc.returncode}\n{rc_bc.stdout}\n{rc_bc.stderr}")
        buildc_out = buildc_src.with_suffix(".inim")
        if not (buildc_out.is_file()):
            raise AssertionError(f"buildc --desugar wrote no output file\n{rc_bc.stderr}")
        buildc_ref = Path(td) / "buildc_ref.inim"
        rc_bc_ref = subprocess.run(
            [str(engine), "--no-mods", "--run-desugar", "compile", str(buildc_src), str(buildc_ref)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_bc_ref.returncode == 0):
            raise AssertionError(f"compile reference failed: rc={rc_bc_ref.returncode}\n{rc_bc_ref.stdout}\n{rc_bc_ref.stderr}")
        if (buildc_out.read_bytes() != buildc_ref.read_bytes()):
            raise AssertionError("buildc --desugar output differs from compile --desugar output")

        rc_bytecode = subprocess.run(
            [str(engine), "--no-mods", "bytecode", "--desugar", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_bytecode.returncode == 0 and rc_bytecode.stdout.strip()):
            raise AssertionError(f"bytecode --desugar failed: rc={rc_bytecode.returncode}\n{rc_bytecode.stdout}\n{rc_bytecode.stderr}")
        rc_bytecode_no = subprocess.run(
            [str(engine), "--no-mods", "bytecode", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if (rc_bytecode_no.returncode == 0):
            raise AssertionError("bytecode without --desugar accepted `say@chat`")

        symbols_out = Path(td) / "desugar.symbols"
        rc_symbols = subprocess.run(
            [str(engine), "--no-mods", "symbols", "--desugar", str(src), str(symbols_out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_symbols.returncode == 0 and symbols_out.is_file()):
            raise AssertionError(f"symbols --desugar failed: rc={rc_symbols.returncode}\n{rc_symbols.stdout}\n{rc_symbols.stderr}")
        rc_symbols_no = subprocess.run(
            [str(engine), "--no-mods", "symbols", str(src), str(Path(td) / "desugar_negative.symbols")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if (rc_symbols_no.returncode == 0):
            raise AssertionError("symbols without --desugar accepted `say@chat`")

        prof_out = Path(td) / "desugar.prof"
        rc_profile = subprocess.run(
            [str(engine), "--no-mods", "profile", "--desugar", str(src), str(prof_out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if not (rc_profile.returncode == 0 and prof_out.is_file()):
            raise AssertionError(f"profile --desugar failed: rc={rc_profile.returncode}\n{rc_profile.stdout}\n{rc_profile.stderr}")
        rc_profile_no = subprocess.run(
            [str(engine), "--no-mods", "profile", str(src), str(Path(td) / "desugar_negative.prof")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if (rc_profile_no.returncode == 0):
            raise AssertionError("profile without --desugar accepted `say@chat`")

        # Parse errors must report the ORIGINAL source position even though
        # desugaring shifted columns on the same line.
        for label, source, want_line, want_col in ERROR_CASES:
            case_src = Path(td) / f"error_{label}.im"
            # write_bytes avoids text-mode newline translation (\n -> \r\n on
            # Windows), which would turn the CRLF fixture into a lone CR + CRLF
            # and shift the expected line number.
            case_src.write_bytes(source.encode("utf-8"))
            for mode, argv in (
                ("run", [str(engine), "--err-json", "--no-mods", "run", "--desugar", str(case_src)]),
                ("compile", [str(engine), "--err-json", "--no-mods", "--run-desugar", "compile",
                             str(case_src), str(Path(td) / f"error_{label}.inim")]),
            ):
                r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=60)
                if not (r.returncode != 0):
                    raise AssertionError(f"{label} ({mode}): expected a parse error, got rc=0\n{r.stdout}\n{r.stderr}")
                err = json_error(r.stderr, f"{label} ({mode})")
                if err.get("error") != "parse":
                    raise AssertionError(f"{label} ({mode}): expected a parse error, got {err!r}\n{r.stderr}")
                if (err.get("line"), err.get("col")) != (want_line, want_col):
                    raise AssertionError(
                        f"{label} ({mode}): want original position {want_line}:{want_col}, "
                        f"got {err.get('line')}:{err.get('col')} ({err!r})\n{r.stderr}")

        check_stage(engine, probe, td)

    print("desugar tests: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
