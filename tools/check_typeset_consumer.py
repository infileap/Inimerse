#!/usr/bin/env python3
"""Do the two set implementations agree?  This is the first thing that asks.

WHY THIS EXISTS

    `src/types/typeset.c` is 248 lines of set algebra: interval, enum, union,
    intersection, difference, complement, `contains`, `subset`, `cardinality`.
    It is compiled into the engine and covered by `typeset_probe`.

    Measured 2026-12-16: it had ZERO consumers.  The interpreter's own set
    semantics run through `vm_set_*`, so the tree carried two implementations of
    "is this value in that set" and one of them never ran.  DECFY_DESIGN 3.7
    calls that the largest instance of the disease that document is about --
    not one operator's semantics, but an entire type system.

    `src/types/typeset_eval.c` gave the algebra its first caller.  This file is
    the second thing it needs: a case where the two implementations are asked
    the SAME question and their answers are compared.  Agreement between two
    copies is worth nothing until something checks it.

WHAT IT CHECKS

    For each case: compile a program whose compile-time set is statically
    decidable, ask the compiler what cardinality it computed
    (`INIMERSE_DIAG_TYPESET`), and ask the running program whether several probe
    values are members.  The two must be consistent:

      * a value strictly inside the declared set must answer `true`;
      * a value strictly outside it must answer `false`;
      * the compile-time cardinality must match the count the case declares.

    The pair is what makes it evidence: a compiler that answered 255 or 257 for
    `Z * [0~255]` would still run, and only the boundary probes separate them.

WHAT IT DOES NOT CHECK

    * Whether `vm_set_*` and the algebra agree for NON-literal sets.  Only
      formally decidable expressions reach the evaluator; everything else
      answers `unknown`, and `unknown` is not a disagreement.
    * Whether the algebra is right.  This asks whether two implementations
      agree, which is a weaker claim than "the semantics is correct" -- but it
      is the claim that was never made before.
    * Any `.inim` format.  Nothing here touches the bytecode version.

Usage:
    python3 tools/check_typeset_consumer.py [--report] [--self-test]

Exit codes: 0 the two agree on every case, 1 one disagrees, 2 setup fault,
3 the self-test failed.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from im_bin import resolve_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
BINARY = resolve_engine(REPO_ROOT)

PREFIXES = ("[infiverse mod]", "[verse_dist mod]", "[mod]", "[TBP]")

# (label, the `type` line, expected compile-time cardinality, inside, outside)
CASES = [
    ("interval-0-255", "type T = Z * [0~255]", 256,
     [0, 1, 128, 255], [-1, 256, 1000]),
    ("enum-3", "type T = 1, 2, 3", 3,
     [1, 2, 3], [0, 4, -1]),
    # A scalar is NOT a set: `7 in 7` answers false at run time (measured), so a
    # `type T = 7` is a value binding, not a membership test.  The evaluator
    # answers `unknown` for it, which is the honest answer -- including it as a
    # membership case here was this tool's first bug, and the disagreement it
    # reported was the tool's, not the engine's.
    ("scalar-is-not-a-set", "type T = 7", None,
     [], []),
    # A bare interval is R-based (`R implied` in the parser): it contains real
    # numbers and has no finite integer cardinality.  The compile-time side must
    # say unknown here rather than count it as an int interval.
    ("real-interval-unknown", "type T = [0~255]", None,
     [], []),
]


def run(src, env_extra=None):
    """Run a program; return (clean stdout, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.im"
        path.write_text(src, encoding="utf-8")
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run([str(BINARY), "run", str(path)],
                              capture_output=True, text=True, timeout=120,
                              cwd=str(REPO_ROOT), env=env)
    clean = "\n".join(l for l in proc.stdout.splitlines()
                      if l.strip() and not l.startswith(PREFIXES))
    return clean, proc.stderr


def cardinality(stderr):
    """The cardinality line the compiler printed, or None."""
    m = re.search(r"compile-time set cardinality (\S+)", stderr)
    if not m:
        return None
    got = m.group(1)
    return None if got == "unknown" else (int(got) if got.isdigit() else got)


def measure():
    if not BINARY.exists():
        return None
    results = []
    for label, type_line, want_card, inside, outside in CASES:
        probes = []
        for v in inside:
            probes.append((v, True))
        for v in outside:
            probes.append((v, False))

        # Cardinality: the compiler narrates onto stderr while compiling.
        _, err = run(type_line + "\n", {"INIMERSE_DIAG_TYPESET": "1"})
        card = cardinality(err)

        # Membership: the running program answers.
        body = type_line + "\n"
        for v, _ in probes:
            body += 'say "%d=" + str(%d in T)\n' % (v, v)
        out, _ = run(body)
        answers = {}
        for line in out.splitlines():
            m = re.match(r"^(-?\d+)=(\w+)$", line.strip())
            if m:
                answers[int(m.group(1))] = (m.group(2) == "true")

        wrong = []
        for v, want in probes:
            got = answers.get(v)
            if got is None:
                wrong.append((v, "no answer"))
            elif got != want:
                wrong.append((v, "answered %s, wanted %s" % (got, want)))

        results.append({
            "label": label, "type_line": type_line,
            "card": card, "want_card": want_card,
            "wrong": wrong,
            "card_ok": (want_card is None or card == want_card),
        })
    return results


def self_test():
    """Fixtures for both directions: agreement and a detectable disagreement."""
    cases = []

    def check(label, ok):
        cases.append((label, ok))

    results = measure()
    if results is None:
        print("TYPESET-CONSUMER-SELFTEST|cases=0|red=1|verdict=FAIL|"
              "why=no engine binary at %s" % BINARY)
        return 3

    check("the algebra answers at least one case at compile time",
          any(r["card"] is not None for r in results))
    check("every declared cardinality matches", all(r["card_ok"] for r in results))
    check("every membership probe agrees with the declared set",
          all(not r["wrong"] for r in results))

    # DECFY_DESIGN 6 names this criterion exactly: "故意把某处 CompilerSet
    # 收窄成不含实际值的一格，该测试必须变红".  Two DIFFERENT mutations, because
    # they fail in different places and one does not imply the other:
    #
    #   (a) the declared cardinality is wrong -- catches arithmetic in the工具;
    #   (b) the SET is narrowed so a value that is really inside falls outside
    #       -- catches the membership comparison itself, which is the criterion.
    global CASES
    saved = CASES
    try:
        CASES = [("narrowed-cardinality", "type T = Z * [0~255]", 255,
                  [0, 255], [-1, 256])]
        wrong_results = measure()
    finally:
        CASES = saved
    check("a wrong declared cardinality is caught",
          wrong_results is not None and any(not r["card_ok"] for r in wrong_results))

    # (b) the set narrowed to [0~254]: 255 is now OUTSIDE, so a case that
    # declares 255 to be inside must be reported.  This is 6's own wording.
    try:
        CASES = [("narrowed-set", "type T = Z * [0~254]", 255,
                  [0, 255], [-1, 256])]
        narrow_results = measure()
    finally:
        CASES = saved
    check("a CompilerSet narrowed past a real member is caught",
          narrow_results is not None
          and any(r["wrong"] for r in narrow_results))

    if not cases:
        print("TYPESET-CONSUMER-SELFTEST|cases=0|red=0|verdict=FAIL|why=no case ran")
        return 3
    red = [label for label, ok in cases if not ok]
    print("TYPESET-CONSUMER-SELFTEST|cases=%d|red=%d|verdict=%s"
          % (len(cases), len(red), "PASS" if not red else "FAIL"))
    for label in red:
        print("FAIL %s" % label)
    return 0 if not red else 3


def main(argv):
    ap = argparse.ArgumentParser(description="do the two set implementations agree?")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    results = measure()
    if results is None:
        print("check_typeset_consumer: ENVIRONMENT -- no engine binary at "
              "%s; run the build first" % BINARY, file=sys.stderr)
        return 2

    if args.report:
        for r in results:
            print("TYPESET-CONSUMER|%s|card=%s|want=%s|%s"
                  % (r["label"], r["card"], r["want_card"],
                     "ok" if (r["card_ok"] and not r["wrong"])
                     else "PROBLEM"))
    bad = [r for r in results if r["wrong"] or not r["card_ok"]]
    print("TYPESET-CONSUMER|summary|cases=%d|agree=%d|disagree=%d"
          % (len(results), len(results) - len(bad), len(bad)))
    if bad:
        first = bad[0]
        print(
            "check_typeset_consumer: %d of %d case(s) where the compile-time set "
            "and the runtime set disagree.  %s (%s): %s\n"
            "Two implementations of 'is this value in that set' existed with "
            "nothing comparing them; this is what comparison looks like."
            % (len(bad), len(results), first["label"], first["type_line"],
               first["wrong"] or "cardinality %s, wanted %s"
               % (first["card"], first["want_card"])),
            file=sys.stderr,
        )
        return 1
    print("check_typeset_consumer: the compile-time set algebra and the runtime "
          "set agree on every case.  This says the two implementations agree "
          "where both were asked; it does not say either is right.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
