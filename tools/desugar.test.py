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

    print("desugar tests: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
