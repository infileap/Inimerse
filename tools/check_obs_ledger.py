#!/usr/bin/env python3
"""Re-measure the readings `check_obs_markers.py` wrote down, instead of trusting them.

`tools/check_obs_markers.py` carries a ledger above its ceiling constant: a
running list of the readings the ceiling has taken, each one a number and the
tree it was measured on.  The ledger is prose.  Nothing in this repository read
it, so a ledger entry with a wrong number, or a tree the entry never measured
on, left every check green -- and the ledger exists precisely to make the
ceiling's history auditable.

This checker is that reader.  It imports `check_obs_markers` and reuses its
shapes (`CITATION`, `MARKER`, `CODE_SPAN`, `record_tree`, `git`, `show_lines`,
`resolves`, `EXP_OBS_BASE`) instead of copying them, then counts pointers at
each ledger tree with the SAME arithmetic the checker itself uses: a pointer is
a citation on a line that carries no `[obs: ...]` marker, counted over the
markdown files that tree tracks under docs/.

Two things it holds the ledger to beyond the number:

  * every tree an entry names must resolve, so the reading can be reproduced
    at all.  It does NOT require the tree to be an ancestor of HEAD: the
    ledger's own fourth reading is a reading taken on a branch, and the lesson
    written beside it is that such a reading is correct for the tree it was
    taken on.  A reader that demanded ancestry would reject the reading the
    ledger exists to explain.
  * the ledger's LAST reading must equal the ceiling constant, so raising the
    ceiling without writing the reading down (or writing the reading down
    without raising the ceiling) fails here first.  That is the same rule the
    checker's own self-test applies to its delta: taking the number and writing
    it down are one commit.

Only the ledger's ENUMERATION paragraph is read: the first run of comment lines
that contains a reading, ending at the blank comment line after it.  The
paragraphs before it are prose about what a ceiling is, and the ones below it
are prose about individual readings -- one of them names a reading again, and a
reader that took every match would count that sentence as an extra entry and
read the ledger as asserting something it never said.

Exit 0 when every entry re-measures, 1 when any does not, 2 on a usage or
environment error.  `--self-test` runs the parser and the comparison against
injected measurements, so it needs no git tree.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

sys.path.insert(0, HERE)
import check_obs_markers as C  # noqa: E402

# The shapes and the tools are the checker's own; this file adds no arithmetic
# of its own, so the two can never drift into disagreeing about what a pointer
# is.
CITATION = C.CITATION
MARKER = C.MARKER
CODE_SPAN = C.CODE_SPAN
git = C.git
show_lines = C.show_lines
resolves = C.resolves
record_tree = C.record_tree
EXP_OBS_BASE = C.EXP_OBS_BASE

# The ledger lives in the module this checker imports, so the file is read from
# the imported module's own path rather than from a sibling of this file: a
# copy of this checker run from a temporary directory would otherwise look for
# the ledger beside the copy and find nothing.
LEDGER_FILE = C.__file__
CEILING_NAME = "EXP_OBS_POINTERS_DELTA_MAX"
CEILING_RE = re.compile(
    r"^\s*" + CEILING_NAME + r"\s*=\s*int\(os\.environ\.get\([^,]*,\s*\"(\d+)\"\)",
    re.M,
)

# A reading: "156 at e8bddcd", "154 after 83a3829".  The ledger's own words are
# "it read N at <sha>"; "after" is the same shape with the tree the change
# landed in.  "here" is the working tree's HEAD, written as a reading too.
AT_RE = re.compile(r"(\d+)\s+(?:at|after)\s+([0-9a-f]{7,40})\b")
HERE_RE = re.compile(r"(\d+)\s+here\b")


def tracked_at(ref):
    """The paths `ref` tracks, or None if the tree cannot be read."""
    r = git("ls-tree", "-r", "--name-only", ref)
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.split("\n") if p]


def count_pointers(ref, docs_root="docs"):
    """The checker's own pointer count at `ref`.

    Same arithmetic as `check_obs_markers.main`: a pointer is a citation on a
    line that carries no marker operand, counted over the markdown the tree
    tracks under docs/.  Returns (count, doc_count), or (None, None) if the
    tree cannot be read.
    """
    tracked_set = set(tracked_at(ref) or [])
    if not tracked_set:
        return None, None
    docs = sorted(
        p
        for p in tracked_set
        if p.startswith(docs_root.rstrip("/") + "/") and p.endswith(".md")
    )
    pointers = 0
    for f in docs:
        lines = show_lines(ref, f)
        if lines is None:
            continue
        for line in lines:
            cites = [
                m for m in CITATION.finditer(line) if m.group(1) in tracked_set
            ]
            spans = [(m.start(), m.end()) for m in CODE_SPAN.finditer(line)]
            operands = [
                m
                for m in MARKER.finditer(line)
                if not any(a <= m.start() < b for a, b in spans)
            ]
            if not cites and not operands:
                continue
            trees = []
            for m in operands:
                t, _why = record_tree(m.group(1))
                if t is not None:
                    trees.append(t)
            if trees:
                continue
            pointers += len(cites)
    return pointers, len(docs)


def parse_ledger(text):
    """The ledger's enumerated readings, in the order they were written.

    Returns a list of (number, tree, kind) with kind "at" or "here".  The
    enumeration is the first paragraph of comment lines that contains a
    reading; it ends at the first blank comment line after it starts.

    The paragraph is read JOINED, not line by line.  The ledger's own prose
    wraps at eighty columns, and a reading can straddle the break: the 231
    reading ends one line with "231 at" and starts the next with the tree
    "6d002fbc".  A line-at-a-line reader matches neither half and silently
    drops the reading, so the audit never re-measures it -- the exact
    failure this checker exists to catch, made by its own parser.  A reading
    wrapped across a break is still one reading.
    """
    def readings_in(joined):
        found = [
            (int(m.group(1)), m.group(2), "at") for m in AT_RE.finditer(joined)
        ]
        m = HERE_RE.search(joined)
        if m:
            found.append((int(m.group(1)), "HEAD", "here"))
        return found

    entries = []
    paragraph = []
    started = False
    for raw in text.splitlines():
        s = raw.strip()
        if not s.startswith("#"):
            continue
        body = s[1:].strip()
        if not body:
            if not paragraph:
                continue
            joined = " ".join(paragraph)
            paragraph = []
            found = readings_in(joined)
            if not found:
                continue
            # `started` flips on the first READING, not on the first comment
            # line: the ledger's enumeration is not the first paragraph of the
            # block, and stopping at the first blank comment line after any
            # prose would stop before it ever started.
            started = True
            entries.extend(found)
            break
        paragraph.append(body)
    if not started and paragraph:
        entries.extend(readings_in(" ".join(paragraph)))
    return entries


def measure(sha):
    """The pointer count at `sha`, or None if the tree cannot be read."""
    if not resolves(sha):
        return None
    n, _docs = count_pointers(sha)
    return n


def audit(entries, ceiling, measure):
    """Re-measure every reading.  Returns (problems, readings, base)."""
    problems = []
    readings = []
    if not entries:
        problems.append("the ledger names no reading to re-measure")
        return problems, readings, None
    base = measure(EXP_OBS_BASE)
    if base is None:
        problems.append(f"EXP_OBS_BASE {EXP_OBS_BASE} does not resolve")
        return problems, readings, None
    for num, tok, _kind in entries:
        got = measure(tok)
        if got is None:
            problems.append(
                f"ledger reading {num} names {tok}, which does not resolve"
            )
            continue
        delta = got - base
        readings.append((num, tok, delta))
        if delta != num:
            problems.append(
                f"ledger reading {num} at {tok} measures {delta}, not {num}"
            )
    if entries[-1][0] != ceiling:
        problems.append(
            f"the ledger's last reading is {entries[-1][0]} but "
            f"{CEILING_NAME} is {ceiling}"
        )
    return problems, readings, base


def self_test():
    checks = 0
    fails = []

    def expect(name, got, want):
        nonlocal checks
        checks += 1
        if got != want:
            fails.append(f"{name}: want {want!r}, got {got!r}")

    with open(LEDGER_FILE, encoding="utf-8") as fh:
        real = fh.read()

    # 1. The real ledger enumerates six readings, in the order they were
    #    written, and the first paragraph is the enumeration.
    entries = parse_ledger(real)
    # These three asserted the LEDGER'S CONTENT, and the content is a thing that
    # legitimately changes: measured 2026-12-06 (§10.332) the ceiling was paid
    # down from 231 to 170 and the reading was written in the same commit, and
    # this self-test — which is supposed to test the PARSER — went red because
    # it had `231` hardcoded.  A self-test that pins the data it reads is a
    # self-test that reddens on every legitimate edit to that data.
    #
    # So these now assert the SHAPE the parser owes: at least the six original
    # readings, the first one at its tree, a well-formed last entry (it may be
    # pinned to a tree rather than "here" when a reading is recorded on an
    # older tree), and every entry well-formed.  The VALUES are checked by
    # `check_obs_ledger.py` against the tree (that is `audit`), which is where
    # a wrong number belongs.
    expect("the real ledger parses to at least six readings", len(entries) >= 6, True)
    expect("the first reading is at a tree, not at HEAD",
           entries[0][2] == "at" and len(entries[0][1]) >= 7, True)
    expect("the last reading names a tree or HEAD",
           entries[-1][2] in ("at", "here") and (entries[-1][1] == "HEAD" or len(entries[-1][1]) >= 7),
           True)
    expect("every entry is a positive count with a tree named",
           all(n > 0 and (t == "HEAD" or len(t) >= 7) for n, t, _k in entries), True)

    # 1b. A reading wrapped across a line break is still one reading.  The
    #     ledger's own eighty-column prose put "231 at" at the end of one line
    #     and the tree at the start of the next, and the line-at-a-line parser
    #     matched neither half and dropped the reading entirely -- the audit
    #     never re-measured it.  A paragraph reader sees it, and sees which tree.
    text = "\n".join(
        [
            "#",
            "# it read 100 at aaaaaa1, 200 at",
            "# bbbbbbb2, and 300 here.",
            "#",
        ]
    )
    expect("a reading wrapped across the break is still read",
           len(parse_ledger(text)), 3)
    expect("the wrapped reading keeps the tree on the next line",
           parse_ledger(text)[1], (200, "bbbbbbb2", "at"))

    # 2. A sentence in a later paragraph that names a reading again is prose,
    #    not a seventh entry.
    text = "\n".join(
        [
            "#",
            "# it read 10 at aaaaaaaa, 20 at bbbbbbbb, and",
            "# 30 here -- three readings.",
            "#",
            "# The paragraph below says the value was 10 at aaaaaaaa again.",
            "#",
        ]
    )
    expect("only the first paragraph is read", len(parse_ledger(text)), 3)

    # 3. A ledger with no enumeration is not a ledger.
    expect("an empty ledger has no readings", parse_ledger("#\n# nothing here\n"), [])

    # 4. audit against injected measurements.
    def mk(table):
        def m(tok):
            return table.get(tok)

        return m

    problems, readings, base = audit(
        [(10, "aaaaaaaa", "at"), (20, "bbbbbbbb", "at"), (30, "HEAD", "here")],
        30,
        mk({EXP_OBS_BASE: 5, "aaaaaaaa": 15, "bbbbbbbb": 25, "HEAD": 35}),
    )
    expect("a true ledger has no problems", problems, [])
    expect("the base is measured", base, 5)
    expect("three readings were re-measured", len(readings), 3)

    # 5. A wrong number is caught, and the problem names the tree.
    problems, _r, _b = audit(
        [(10, "aaaaaaaa", "at")], 10, mk({EXP_OBS_BASE: 5, "aaaaaaaa": 99})
    )
    expect("a wrong reading is caught", len(problems), 1)
    expect("the problem names the tree", "aaaaaaaa" in problems[0], True)

    # 6. A tree that does not resolve is caught, and the problem names it.
    problems, _r, _b = audit(
        [(10, "deadbeef", "at")], 10, mk({EXP_OBS_BASE: 5})
    )
    expect("an unresolvable tree is caught", len(problems), 1)
    expect("the problem names the tree", "deadbeef" in problems[0], True)

    # 7. The ceiling and the last reading must agree.
    problems, _r, _b = audit(
        [(10, "aaaaaaaa", "at")], 99, mk({EXP_OBS_BASE: 5, "aaaaaaaa": 15})
    )
    expect("a ceiling that disagrees with the ledger is caught", len(problems), 1)
    expect("the problem names the constant", CEILING_NAME in problems[0], True)

    # 8. A ledger with no entries is caught.
    problems, _r, _b = audit([], 0, mk({}))
    expect("an empty ledger is caught", len(problems), 1)

    if checks == 0:
        fails.append("the self-test ran no checks, and would have reported success")

    for name in fails:
        print(f"check_obs_ledger self-test: FAIL -- {name}")
    # The summary line carries the verdict, not a bare "ok": a self-test whose
    # counter was frozen to zero reports 0 checks, and a last line that says
    # "ok" there is the same report-success-while-failing shape the zero-guard
    # exists to catch.  The passing case keeps the shape the CTest pins.
    verdict = "FAIL" if fails else "ok"
    print(f"check_obs_ledger self-test: {verdict} ({checks} checks)")
    return 1 if fails else 0


def main():
    argv = sys.argv[1:]
    if "--self-test" in argv:
        return self_test()
    if argv:
        print(f"check_obs_ledger: unknown argument {argv[0]!r}", file=sys.stderr)
        return 2

    with open(LEDGER_FILE, encoding="utf-8") as fh:
        text = fh.read()

    ceiling_m = CEILING_RE.search(text)
    if not ceiling_m:
        print(f"check_obs_ledger: {CEILING_NAME} is not in {LEDGER_FILE}", file=sys.stderr)
        return 2
    ceiling = int(ceiling_m.group(1))

    entries = parse_ledger(text)
    problems, readings, base = audit(entries, ceiling, measure)

    checked = len(readings)
    mismatched = len(problems)
    if problems:
        for p in problems:
            print(f"check_obs_ledger: {p}")
        print(
            f"check_obs_ledger: {len(entries)} ledger reading(s); "
            f"{checked} re-measured, {mismatched} mismatched"
        )
        print(
            "LEDGER|entries=%d|checked=%d|mismatched=%d|ceiling=%d|last=%d|base=%s"
            "|verdict=FAIL"
            % (
                len(entries),
                checked,
                mismatched,
                ceiling,
                entries[-1][0] if entries else -1,
                base if base is not None else "n/a",
            )
        )
        return 1

    print(
        f"check_obs_ledger: {len(entries)} ledger reading(s); "
        f"{checked} re-measured, 0 mismatched"
    )
    print(
        "LEDGER|entries=%d|checked=%d|mismatched=%d|ceiling=%d|last=%d|base=%d"
        "|verdict=PASS"
        % (
            len(entries),
            checked,
            mismatched,
            ceiling,
            entries[-1][0] if entries else -1,
            base if base is not None else -1,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
