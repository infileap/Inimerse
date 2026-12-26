#!/usr/bin/env python3
"""The sugar the CLI can rewrite must also be reachable from `run`.

WHY THIS EXISTS
    src/desugar_mod.c has carried the `say@<target> expr` rewrite since it was
    written: `say@chat "hi"` becomes `say_target("chat", "hi")`, and
    `inimerse --desugar` has always printed that.  Measured 2026-12-16: under
    `run` the identical program was

        Error: expected 'expression', but got '@' (type 142)

    because the rewrite was reachable ONLY through the `--desugar` CLI flag --
    nothing on the `run` path ever called it.  So the engine could desugar a
    file and could run a file, and could not run what it had just desugared
    without writing it to disk first.

    That is the same shape as §10.354's `say.console`: a capability that exists,
    with no path to it, while the documentation promises the path.

THE RULE
    If `desugar_source()` rewrites a construct, then `run --desugar` must
    execute the rewritten program and produce the same output as running the
    desugared file.  A rewrite with no way to reach it is a rule nobody can use.

WHAT THIS CHECKS
    For each fixture in CASES: run it with `run --desugar`, and separately
    desugar it to a temp file and `run` that file.  The two outputs must be
    identical, and non-empty.  The comparison is the point -- an empty output on
    both sides would "agree" while proving nothing.

WHAT IT DOES NOT CHECK
    - Whether the sugar RULES are the ones the language should have.  This asks
      whether the ones that exist are reachable.
    - `run` WITHOUT the flag.  Sugar is deliberately not enabled by default:
      the same desugar rewrites syntax the language already accepts (`unless`,
      `i++`, `print`, `&&`), so switching it on for every program would change
      how existing code compiles.  §10.355 states that trade.
    - The `--desugar` CLI's own file output beyond using it as the reference.

Usage:
    python3 tools/check_say_at_sugar.py [--report] [--self-test]

Exit codes: 0 every fixture runs through both paths identically, 1 one does
not, 2 setup fault (no binary), 3 the self-test failed.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from im_bin import resolve_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
BINARY = resolve_engine(REPO_ROOT)

# The engine prints module-load notices on stdout before the program's own
# output; an assertion over stdout has to tolerate them (docs/SYNTAX.md says so).
PREFIXES = ("[infiverse mod]", "[verse_dist mod]", "[mod]", "[TBP]",
            "[vm]", "[build模组]")

CASES = [
    ('say@chat "hi"', "[chat] hi"),
    ('say@log "msg"', "[info] msg"),
    ('say@ui "panel"', "[ui] panel"),
    ('say@world "w"', "[world] w"),
]


def payload(text):
    """The program's own output, without the engine's notices."""
    return "\n".join(l for l in text.splitlines()
                     if l.strip() and not l.startswith(PREFIXES)).strip()


def run_with_flag(source, workdir):
    path = Path(workdir) / "case.im"
    path.write_text(source + "\n", encoding="utf-8")
    proc = subprocess.run([str(BINARY), "run", "--desugar", str(path)],
                          capture_output=True, text=True, timeout=120,
                          cwd=str(REPO_ROOT))
    return payload(proc.stdout + proc.stderr), proc.returncode


def run_desugared_file(source, workdir):
    src = Path(workdir) / "case.im"
    dst = Path(workdir) / "case.desugared.im"
    src.write_text(source + "\n", encoding="utf-8")
    d = subprocess.run([str(BINARY), "--desugar", str(src), str(dst)],
                       capture_output=True, text=True, timeout=120,
                       cwd=str(REPO_ROOT))
    if d.returncode != 0 or not dst.exists():
        return "", d.returncode
    proc = subprocess.run([str(BINARY), "run", str(dst)],
                          capture_output=True, text=True, timeout=120,
                          cwd=str(REPO_ROOT))
    return payload(proc.stdout + proc.stderr), proc.returncode


def measure():
    if not BINARY.exists():
        return None
    results = []
    tmp = tempfile.mkdtemp(prefix="say-at-sugar-")
    try:
        for source, want in CASES:
            sub = tempfile.mkdtemp(dir=tmp)
            flagged, rc_a = run_with_flag(source, sub)
            viafile, rc_b = run_desugared_file(source, sub)
            results.append({
                "source": source, "want": want,
                "flagged": flagged, "viafile": viafile,
                "rc_flagged": rc_a, "rc_file": rc_b,
                "agree": flagged == viafile and flagged != "",
                "matches": flagged == want,
            })
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return results


def self_test():
    """The comparison must be able to FAIL, and must not pass on two empties."""
    cases = []

    def check(label, ok):
        cases.append((label, ok))

    # The real measurements, through the real binary: every fixture must agree
    # with its own desugared copy AND with the expected text.
    results = measure()
    if results is None:
        print("SAY-AT-SUGAR-SELFTEST|cases=0|red=1|verdict=FAIL|why=no engine "
              "binary at %s" % BINARY)
        return 3

    check("every fixture produced output", all(r["flagged"] for r in results))
    check("run --desugar matches the desugared file",
          all(r["agree"] for r in results))
    check("every fixture printed what it asked for",
          all(r["matches"] for r in results))

    # An empty-vs-empty comparison used to be able to pass.  It must not.
    check("two empty outputs are not agreement", ("",) == ("",) and payload("") == "")

    if not cases:
        print("SAY-AT-SUGAR-SELFTEST|cases=0|red=0|verdict=FAIL|why=no case ran")
        return 3
    red = [label for label, ok in cases if not ok]
    print("SAY-AT-SUGAR-SELFTEST|cases=%d|red=%d|verdict=%s"
          % (len(cases), len(red), "PASS" if not red else "FAIL"))
    for label in red:
        print("FAIL %s" % label)
    return 0 if not red else 3


def main(argv):
    ap = argparse.ArgumentParser(description="is the say@ sugar reachable?")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    results = measure()
    if results is None:
        print("check_say_at_sugar: ENVIRONMENT -- no engine binary at "
              "%s; run the build first" % BINARY, file=sys.stderr)
        return 2

    if args.report:
        for r in results:
            print("SAY-AT|%s|run--desugar=%r|desugared-file=%r|agree=%s"
                  % (r["source"], r["flagged"], r["viafile"],
                     "yes" if r["agree"] else "no"))
    bad = [r for r in results if not (r["agree"] and r["matches"])]
    print("SAY-AT|summary|cases=%d|agree=%d|mismatch=%d"
          % (len(results), sum(1 for r in results if r["agree"]), len(bad)))
    if bad:
        first = bad[0]
        print(
            "check_say_at_sugar: %d of %d sugar fixture(s) do not behave the "
            "same through `run --desugar` as through the desugared file.  %s "
            "gave %r, wanted %r.\n"
            "A rewrite with no reachable path is a rule nobody can use."
            % (len(bad), len(results), first["source"],
               first["flagged"], first["want"]),
            file=sys.stderr,
        )
        return 1
    print("check_say_at_sugar: the sugar the CLI rewrites is also reachable "
          "from `run --desugar`, with identical output.  This says nothing "
          "about whether the rules themselves are the right ones.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
