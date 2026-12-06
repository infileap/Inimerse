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

# The number a count word carries: `cases=5`, `ok (26 checks)`, `cases=7`.
# Listing every digit in a clause made the report read "names 0, 0, 0, 5"
# for a clause that pins five cases -- the zeros belong to another field
# entirely.  A clause that names a count but not ITS number is a different
# failure, and this pattern is what tells the two apart.
COUNTED_NUMBER = re.compile(
    r"\b(?:checks?|cases?|opcodes?|failures?|passed|accepted|runs|freed|"
    r"items|dropped)\b\s*[=:]\s*(\d+)"
    r"|\(\s*(\d+)\s+(?:checks?|cases?)\b",
    re.I)


def shape_clauses(text: "str | None" = None) -> list:
    """Every pin clause in CMakeLists.txt, with its test name.

    There are TWO ways to pin a test's output, and until 2026-12-05 this
    checker read only one of them.  `--shape` (through `gated_run.py`) and
    `PASS_REGULAR_EXPRESSION` (through CTest's own property) are both pins;
    a census that reads one of them is blind to the other.  Measured
    2026-12-05: `op_hot_regression` pins with `PASS_REGULAR_EXPRESSION
    "op_hot: cases=([0-9]+) red=0"`, which accepts ANY number of cases --
    deleting one of `op_hot.test.py`'s ten cases left the test green, and
    this checker reported 60/60 while it happened.

    So both spellings are read, and a clause is returned with the name of the
    property that carries it, because the report has to say which one it
    found blind.

    The text is a parameter so that the self-test can read a KNOWN tree.
    Until 2026-12-05 the self-test handed the judge hand-built clauses and
    never ran this reader at all, so blinding the reader left the self-test
    green: the checker tested its judgement, not its eyes.  A reader that
    cannot be exercised is a reader that can silently stop reading.
    """
    if text is None:
        text = CMAKE.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"add_test\(NAME (\S+)\n\s*COMMAND (.*?)\nset_tests_properties",
                         text, re.S):
        name, cmd = m.group(1), m.group(2)
        for sm in re.finditer(r'--shape "([^"]*)"', cmd):
            out.append((name, sm.group(1), "shape"))
    # A `PASS_REGULAR_EXPRESSION` lives on the `set_tests_properties` line of
    # the test it belongs to, so the property block is read with its test
    # name.  A property may be set on a line of its own, so the name is
    # carried forward from the last `add_test(NAME ...)` seen.
    last = ""
    for line in text.splitlines():
        nm = re.search(r"add_test\(NAME (\S+)", line)
        if nm:
            last = nm.group(1)
        pm = re.search(r'PASS_REGULAR_EXPRESSION\s+"([^"]*)"', line)
        if pm and last:
            out.append((last, pm.group(1), "pass_regular_expression"))
    return out


def is_count_clause(clause: str) -> bool:
    """Does this clause pin a count?

    Two ways to pin one: it says how MANY (a count word), or it says a
    value that VARIES (a range).  The old test looked only for the count
    word, so a clause like

        NEGCTL|case=[a-z-]+|expected=[0-9]/[0-9]/[0-9]|got=...

    was invisible to this checker -- it has ranges and no count word.  It
    happened to be covered by a second shape in the same test that pinned
    the case count, but that was luck: the checker was not looking, so it
    could not have said so.

    The second way is spelled PER_CASE_RANGE, not by the general RANGE:
    a general range is what the count word is for, and widening RANGE
    would sweep in every shape that merely mentions a digit class.
    """
    return (any(w in clause for w in COUNT_WORDS)
            or bool(PER_CASE_RANGE.search(clause)))


# A range that VARIES PER CASE: the expected triple of one fixture, the
# counts one control produces.  There is no single number such a clause
# could name -- but the number of cases it ranges over must be pinned by
# another clause of the same test.
PER_CASE_RANGE = re.compile(r"\[0-9\]/\[0-9\]|\[0-9\]\]\\\\")


def per_case_pinned(test: str, clauses: list) -> bool:
    """Does another clause of this test pin how many cases there are?

    The clause that pins the count must name a COUNT -- `cases=5`, `ok
    (26 checks)` -- and it must name a NUMBER, not a range.  A range in the
    other clause does not pin the population.
    """
    for _name, clause, _kind in clauses:
        if _name != test:
            continue
        if not any(w in clause for w in COUNT_WORDS):
            continue
        if RANGE.search(clause) or PER_CASE_RANGE.search(clause):
            continue
        if re.search(r"=\d+", clause) or re.search(r"\(\d+ ", clause):
            return True
    return False


def machine_reason(clause: str) -> "str | None":
    """Why this clause's count is a reading of a run, if it is one."""
    for key, why in MACHINE_SHAPES.items():
        if key in clause:
            return why
    return None


def audit() -> list:
    results = []
    clauses = shape_clauses()
    for name, clause, kind in clauses:
        if is_alternation(clause):
            results.append({"test": name, "outcome": "MISSED",
                            "detail": "the clause has an UNESCAPED '|', so it "
                                      "is an alternation: it matches if any "
                                      "one word appears and pins none of them "
                                      "(escape it as \\\\|, or split it)"})
            continue
        if not is_count_clause(clause):
            continue
        if RANGE.search(clause) or PER_CASE_RANGE.search(clause):
            why = machine_reason(clause)
            if why:
                results.append({"test": name, "outcome": "CAUGHT",
                                "detail": "MACHINE: " + why})
                continue
            if PER_CASE_RANGE.search(clause):
                # A range whose value VARIES PER CASE is not a count of
                # cases.  It is a count of something else, one value per
                # case: the expected triple of each fixture, the reds each
                # control produces.  Such a clause cannot name one number,
                # because there is no one number -- but the NUMBER OF
                # CASES it describes must be pinned by another clause of
                # the same test, or the range floats over an unknown
                # population.
                if per_case_pinned(name, clauses):
                    results.append({"test": name, "outcome": "CAUGHT",
                                    "detail": "PER-CASE: the clause ranges "
                                              "over per-case values, and "
                                              "another clause of the same "
                                              "test pins how many cases "
                                              "there are"})
                else:
                    results.append({"test": name, "outcome": "MISSED",
                                    "detail": "the clause ranges over "
                                              "per-case values and no other "
                                              "clause of the same test pins "
                                              "the number of cases it "
                                              "ranges over: %r" % clause[:80]})
                continue
            results.append({"test": name, "outcome": "MISSED",
                            "detail": "the clause pins a RANGE and says "
                                      "nothing about why: %r" % clause[:80]})
            continue
        nums = [g for m in COUNTED_NUMBER.finditer(clause)
                for g in m.groups() if g]
        if not nums:
            nums = NUMBER.findall(clause)
        if not nums:
            results.append({"test": name, "outcome": "MISSED",
                            "detail": "the clause mentions a count but names "
                                      "no number: %r" % clause[:80]})
            continue
        results.append({"test": name, "outcome": "CAUGHT",
                        "detail": "names %s" % ", ".join(nums)})
    return results


# An UNESCAPED `|` makes the clause an ALTERNATION: it matches if any one of
# its words appears, so it pins none of them.  Measured 2026-12-06 (§10.324):
# a pin reading `VERDICT|cases=7|red=0|verdict=PASS` matched an output printing
# `cases=8`, because `red=0` alone satisfied it, and gated_run reported
# "1 of 1 matched".  The tree's other pins escape it (`\\|`) because CMake eats
# one backslash before the regex sees it.
#
# This is the same defect as a range that accepts any number, one layer down:
# there the pin let the DIGITS float, here the pin let the WHOLE CLAUSE float.
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def is_alternation(clause: str) -> bool:
    """Is this clause an alternation rather than a sentence?"""
    return bool(UNESCAPED_PIPE.search(clause))

def judge(clause: str, clauses: list, test: str = "probe") -> str:
    """The verdict for ONE clause, by the same path audit() takes.

    The self-test used to re-implement the judgement in three lines.  That
    is a shadow of the checker, not the checker: when the judgement grew a
    branch -- PER-CASE -- the self-test kept testing the old one and would
    have passed against a checker that no longer existed.  So the self-test
    calls the same functions the checker calls, and `audit()` is what
    really runs the whole thing.
    """
    if is_alternation(clause):
        return "MISSED"
    if not is_count_clause(clause):
        return "MISSED"
    if RANGE.search(clause) or PER_CASE_RANGE.search(clause):
        if machine_reason(clause):
            return "CAUGHT"
        if PER_CASE_RANGE.search(clause):
            return "CAUGHT" if per_case_pinned(test, clauses) else "MISSED"
        return "MISSED"
    if not NUMBER.findall(clause):
        return "MISSED"
    return "CAUGHT"


def selftest() -> int:
    """The checker must be able to report MISSED, not only CAUGHT."""
    cases = []
    # A test whose clauses pin a case count, so the PER-CASE direction has
    # something to be right about.
    pinned = [("probe", "cases=5", "shape"),
              ("probe", 'NEGCTL\\|case=[a-z-]+\\|expected=[0-9]/[0-9]/[0-9]',
               "shape")]
    unpinned = [("probe", 'NEGCTL\\|case=[a-z-]+\\|expected=[0-9]/[0-9]/[0-9]',
                 "shape")]
    probes = (
        ("a clause that names the number",
         'OK \\(5 cases\\)', "CAUGHT", pinned),
        ("a clause that pins a range without saying why",
         'OK \\([1-9][0-9]* cases\\)', "MISSED", pinned),
        ("a clause that mentions a count and names none",
         'cases: several', "MISSED", pinned),
        ("a clause that names two counts",
         'checks=4 over cases=3', "CAUGHT", pinned),
        ("a machine reading that says why",
         'gc-ran\\n[{]runs: [0-9]+, freed: [0-9]+, enabled: 1,', "CAUGHT", pinned),
        ("a range that the checker does not know about",
         'widgets: [0-9]+ things', "MISSED", pinned),
        ("a count word the list had missed",
         'gc-ran\\n[{]runs: [0-9]+, freed: [0-9]+, enabled: 1,', "CAUGHT", pinned),
        ("a per-case range whose population another clause pins",
         'NEGCTL\\|case=[a-z-]+\\|expected=[0-9]/[0-9]/[0-9]', "CAUGHT", pinned),
        ("a per-case range with nothing pinning its population",
         'NEGCTL\\|case=[a-z-]+\\|expected=[0-9]/[0-9]/[0-9]', "MISSED", unpinned),
        # The two pin worlds.  A clause that reaches the checker through
        # `PASS_REGULAR_EXPRESSION` is judged by the SAME rules as one that
        # reaches it through `--shape`: the property that carries it does not
        # change what the pin claims.  Measured 2026-12-05: the census read
        # only `--shape`, so `op_hot_regression`'s
        # `PASS_REGULAR_EXPRESSION "op_hot: cases=([0-9]+) red=0"` -- which
        # accepts ANY number of cases -- was invisible, and deleting one of
        # `op_hot.test.py`'s ten cases left the test green.
        ("a range in the other pin world, judged the same way",
         'op_hot: cases=([0-9]+) red=0', "MISSED", pinned),
        ("a number in the other pin world, judged the same way",
         'op_hot: cases=10 red=0', "CAUGHT", pinned),
    )
    for label, clause, want, siblings in probes:
        got = judge(clause, siblings)
        good = got == want
        cases.append(good)
        print(f"  {'ok  ' if good else 'FAIL'} {label}: want {want}, got {got}")

    # The READER, on a known tree.  Everything above hands the judge a
    # hand-built clause; nothing above ran `shape_clauses()`.  So a reader
    # that stops reading one of the two pin worlds leaves every case above
    # green -- measured 2026-12-05: blinding the `PASS_REGULAR_EXPRESSION`
    # half of the reader left this self-test at "ok (11 cases)" while the
    # census read 60/60 instead of 67/67.  The self-test tested the
    # judgement, not the eyes.
    #
    # So the reader is exercised on a KNOWN tree, and the reader's own
    # findings are judged by the same `judge()`.
    known = (
        'add_test(NAME probe_shape\n'
        '         COMMAND ${INIMERSE_PYTHON} tools/gated_run.py '
        '--shape "probe: cases=5" --exit 0 -- python3 tools/probe.py)\n'
        'set_tests_properties(probe_shape PROPERTIES WORKING_DIRECTORY '
        '${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "docs;regression")\n'
        'add_test(NAME probe_pre\n'
        '         COMMAND ${INIMERSE_PYTHON} tools/probe.py)\n'
        'set_tests_properties(probe_pre PROPERTIES WORKING_DIRECTORY '
        '${CMAKE_SOURCE_DIR} TIMEOUT 30 LABELS "docs;regression" '
        'PASS_REGULAR_EXPRESSION "probe: cases=([0-9]+) red=0")\n'
    )
    read = shape_clauses(known)
    read_names = sorted((n, k) for n, _c, k in read)
    want_read = [("probe_pre", "pass_regular_expression"),
                 ("probe_shape", "shape")]
    good = read_names == want_read
    cases.append(good)
    print(f"  {'ok  ' if good else 'FAIL'} the reader sees both pin worlds: "
          f"want {want_read}, got {read_names}")
    # And the clause the reader found in the OTHER world is judged MISSED,
    # because it ranges over any number.
    pre = [c for n, c, k in read if k == "pass_regular_expression"]
    got = judge(pre[0], read, "probe_pre") if pre else "no clause"
    good = got == "MISSED"
    cases.append(good)
    print(f"  {'ok  ' if good else 'FAIL'} the clause the reader found in the "
          f"other world is judged: want MISSED, got {got}")

    # An UNESCAPED pipe makes the clause an alternation, and the two directions
    # are different facts: the clause that fooled §10.324 must be MISSED, and
    # the escaped form the tree actually uses must still be CAUGHT.  Without
    # the second, a checker that called every pipe an alternation would pass.
    fooled = "TRACKED-DOTFILE-SELFTEST-VERDICT|cases=7|red=0|verdict=PASS"
    got = judge(fooled, [])
    good = got == "MISSED"
    cases.append(good)
    print(f"  {'ok  ' if good else 'FAIL'} a clause with unescaped pipes is "
          f"judged MISSED: want MISSED, got {got}")
    escaped = "VERDICT\\|cases=8\\|red=0\\|verdict=PASS"
    got = judge(escaped, [])
    good = got == "CAUGHT"
    cases.append(good)
    print(f"  {'ok  ' if good else 'FAIL'} the escaped form the tree uses is "
          f"still CAUGHT: want CAUGHT, got {got}")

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
