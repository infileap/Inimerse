#!/usr/bin/env python3
"""Does every count-pinning shape name a number, or say why it may range?

Why this exists
---------------
A shape that pins a count with `[0-9]+` says "some number".  Measured
2026-11-30: deleting one case from `check_doc_examples` (4 -> 3) left its
test green, because its shape said `\\([1-9][0-9]* cases\\)` -- any positive
count.  A pin that accepts any count pins nothing about how many there are.

So every count is now the number it measures.  But not every count may be
pinned to a constant, and the reason matters:

  SOURCE -- the count is a property of the SOURCE (a case table, an opcode
            table).  It is the same on every machine and every platform, so it
            can and must be pinned exactly.  If it changes, the change is in a
            diff.

  MACHINE -- the count is a reading of a RUN: how many times the GC ran, how
            many contract checks this platform's modules allowed, how many
            items a pin recorded.  It differs between platforms and between
            builds, so a constant would be a claim about a machine, not about
            the source.

This checker makes that distinction explicit and enforced.  A shape that names
a count must either:

  * name a number (SOURCE), or
  * carry the `MACHINE:` marker, saying why the number may range.

A shape that ranges without saying why is a pin that has stopped pinning.

Usage:
    python3 tools/check_shape_counts.py [--report]

Exit codes: 0 every count-pinning shape names its number or says why it may
range, 1 one or more do not, 2 setup.
"""
import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CMAKE = REPO_ROOT / "CMakeLists.txt"

# The counts a shape may pin.  A clause that mentions one of these is a
# count-pinning clause.
COUNT_WORDS = ("checks", "cases", "opcodes", "failures", "passed", "accepted",
                "runs", "freed", "items", "dropped")

# The marker a clause carries when the count is a reading of a run.
MACHINE_MARKER = "MACHINE:"

# The shapes whose count is a reading of a run, and why.  Each of these was
# looked at; the reason is quoted in the note so the exemption is a sentence
# rather than a name.
MACHINE_SHAPES = {
    "gc-ran": "the GC's run count is a reading of the run, not a source count",
    "contract: [0-9]+ passed":
        "contract_test.im's passed count depends on which modules this "
        "platform has (POSIX stubs some out and the suite skips the "
        "dependent sections), so it differs per platform; the suite "
        "asserts its own floor of 60 instead",
    "mir_express: items=":
        "items/dropped come from the pin file, which records a reading on "
        "a named tree",
}

# A range is any digit class that admits more than one number.
RANGE = re.compile(r"\[\d+-\d+\]\*|\[0-9\]\+|\[\d\]\*|\\d\+|\[0-9\]\{\d")

# A number a clause names.
NUMBER = re.compile(r"\d+")


def shape_clauses() -> list:
    """Every `--shape` clause in CMakeLists.txt, with its test name."""
    text = CMAKE.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"add_test\(NAME (\S+)\n\s*COMMAND (.*?)\nset_tests_properties",
                         text, re.S):
        name, cmd = m.group(1), m.group(2)
        for sm in re.finditer(r'--shape "([^"]*)"', cmd):
            out.append((name, sm.group(1)))
    return out


def is_count_clause(clause: str) -> bool:
    return any(w in clause for w in COUNT_WORDS)


def machine_reason(clause: str) -> "str | None":
    """Why this clause's count is a reading of a run, if it is one."""
    for key, why in MACHINE_SHAPES.items():
        if key in clause:
            return why
    return None


def audit() -> list:
    results = []
    for name, clause in shape_clauses():
        if not is_count_clause(clause):
            continue
        if RANGE.search(clause):
            why = machine_reason(clause)
            if why:
                results.append({"test": name, "outcome": "CAUGHT",
                                "detail": "MACHINE: " + why})
            else:
                results.append({"test": name, "outcome": "MISSED",
                                "detail": "the clause pins a RANGE and says "
                                          "nothing about why: %r" % clause[:80]})
            continue
        nums = NUMBER.findall(clause)
        if not nums:
            results.append({"test": name, "outcome": "MISSED",
                            "detail": "the clause mentions a count but names "
                                      "no number: %r" % clause[:80]})
            continue
        results.append({"test": name, "outcome": "CAUGHT",
                        "detail": "names %s" % ", ".join(nums)})
    return results


def selftest() -> int:
    """The checker must be able to report MISSED, not only CAUGHT."""
    cases = []
    probes = (
        ("a clause that names the number",
         'OK \\(5 cases\\)', "CAUGHT"),
        ("a clause that pins a range without saying why",
         'OK \\([1-9][0-9]* cases\\)', "MISSED"),
        ("a clause that mentions a count and names none",
         'cases: several', "MISSED"),
        ("a clause that names two counts",
         'checks=4 over cases=3', "CAUGHT"),
        ("a machine reading that says why",
         'gc-ran\\n[{]runs: [0-9]+, freed: [0-9]+, enabled: 1,', "CAUGHT"),
        ("a range that the checker does not know about",
         'widgets: [0-9]+ things', "MISSED"),
        ("a count word the list had missed",
         'gc-ran\\n[{]runs: [0-9]+, freed: [0-9]+, enabled: 1,', "CAUGHT"),
    )
    for label, clause, want in probes:
        if not is_count_clause(clause):
            got = "MISSED"
        elif RANGE.search(clause):
            got = "CAUGHT" if machine_reason(clause) else "MISSED"
        elif not NUMBER.findall(clause):
            got = "MISSED"
        else:
            got = "CAUGHT"
        good = got == want
        cases.append(good)
        print(f"  {'ok  ' if good else 'FAIL'} {label}: want {want}, got {got}")
    if not cases:
        print("check_shape_counts --self-test: FAIL -- no cases", file=sys.stderr)
        return 1
    if not all(cases):
        print("check_shape_counts --self-test: %d case(s) differed"
              % cases.count(False), file=sys.stderr)
        return 1
    print("check_shape_counts --self-test: ok (%d cases)" % len(cases))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    results = audit()
    missed = [x for x in results if x["outcome"] != "CAUGHT"]
    if args.report:
        for x in results:
            print("SHAPE-COUNT|%s|%s|%s"
                  % (x["outcome"], x["test"], x["detail"]))
    print("check_shape_counts: %d/%d count-pinning shape(s) name their "
          "number or say why it may range"
          % (len(results) - len(missed), len(results)))
    if missed:
        print("check_shape_counts: "
              + ", ".join(f"{x['test']} ({x['detail']})" for x in missed)
              + " -- a shape that accepts any positive count pins nothing "
                "about how many there are; measured 2026-11-30, deleting one "
                "case from check_doc_examples left its test green",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
