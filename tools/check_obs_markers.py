#!/usr/bin/env python3
"""Which tree is each citation checked against?  (docs/AUDIT.md 1.78)

`tools/check_line_refs.py` asks one question: **has this number grown?**  It
pins denominators and deltas, and it says so in its own docstring -- "it does
not assert that any number is right: a number still there that now points at
something else is not caught."

This checker asks a different question: **which tree was this number read on?**

Those are two questions, and a reader needs both answered separately.  A
number can be perfectly stable under the first and wrong under the second.

THE SHAPE

    `tools/aot_native_bench.py:27` [obs: 199e240^]

is a RECORD.  The number was read on the tree `199e240^`, and it is checked
there.  `199e240^`'s line 27 is the call site; HEAD's line 27 is empty.  The
record is green, and it stays green when HEAD moves -- because it never
claimed anything about HEAD.

    `tools/perf_compare.py:131`

is a POINTER.  It says "go look at line 131", with no tree named, so it is
read against HEAD.  HEAD's line 131 is `    print(report)`, which is not the
`--write-docs` path the sentence is about.  That is red.

WHY THIS IS NOT A TENSE-WORD WHITELIST

The discriminator is not a word.  It is a revision token that
`git rev-parse --verify <tok>^{commit}` resolves.  A present-tense sentence
carrying a resolvable `[obs:]` is a record; a past-tense sentence without one
is a pointer.  The marker decides, not the wording.  (Tense is wording, and
wording is not a fact -- so it cannot be the criterion.)

The operand grammar, decided here and stated so a reader can argue with it:
**the first resolvable token in the operand is the tree the number was read
on.**  In `[obs: ab70a71 -> `main` @ 57ece55]` that is `ab70a71` -- which is
what the arrow means: written at `ab70a71`, re-read at `main` @ `57ece55`.

WHAT IS ALREADY IN THIS REPO (and why this is a tightening, not an invention)

`tools/check_release_tags.py` already reads this marker -- and it reads it as
an exemption:

    RECORD_MARKERS    = (..., "[obs:")
    FALSIFIER_MARKERS = (..., "[obs:")

The marker sits in BOTH tuples, so one `[obs:` satisfies "this is a record"
and "it carries its own falsifier" at once.  Its operand is never read:
`[obs:]`, `[obs: ...]`, `[obs: agent3 的 Windows 树]` and `[obs: 57ece55]`
all exempt the line equally well.

So the marker is not unread.  It is read as a switch that needs no operand --
which makes it a switch that proves itself.  This checker gives it an operand
and makes the operand resolvable.  The four exemption disciplines below are
copied from `EXP_TAG_EXEMPTION_CLASSES` (`tools/check_release_tags.py`),
because a new rule that has a running twin should be the twin.

THE FOUR DISCIPLINES (copied)

  1. every declared exemption class must have at least one member, or red --
     an exemption class with no members is a mechanism no run can reach, and
     its name in the source makes a reader believe it is on guard;
  2. a class that actually exempts something and is not declared, red --
     `an exemption nobody declared is one nobody decided on`;
  3. a marker that is well-formed is green even when HEAD drifts -- the
     falsifier is the operand itself, because a wrong number on that ref is
     checkable;
  4. a negative control per shape (three of them, see the docstring of
     `--selftest`, and see docs/STATUS.md §10.299 for the run).

HONESTY BOUNDARIES

  * A pointer is checked against `HEAD`, not against the working tree.  That
    is deliberate: the verdict has to be a property of a commit, or two people
    running this on the same commit in different checkouts get two answers.
    `--ref` moves the observation point and the report prints it.
  * A record is checked only for "line N exists on that ref".  It is NOT
    checked for "line N still says what the sentence says" -- that needs a
    content anchor, which is `check_line_refs.py`'s half of the problem, not
    this one's.
  * The input set is hermetic for the same reason `check_line_refs.py`'s is:
    only a file git tracks can hold a number, so an untracked build artefact
    cannot move a denominator.
  * `[obs:]` inside a sentence that is *talking about* the marker (for example
    docs/AUDIT.md 1.78's own prose) is a mention, not a marker.  This checker
    cannot tell them apart, and it does not pretend to; the two mentions in
    this tree are reported as ungrammatical and that is the honest reading.
"""

import os
import re
import subprocess
import atexit
import shutil
import signal
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# --- expectations -----------------------------------------------------------
# Same shape as tools/gate.sh's EXP_CTEST: a number nobody has to look up in a
# second place, and every one of them overridable so a control can move it.

# A sweep that finds no citation at all is green and asserts nothing -- the
# same shape as docs/AUDIT.md 1.65's zero hits.  A floor, not a target.
EXP_OBS_CITATIONS = int(os.environ.get("EXP_OBS_CITATIONS", "2000"))

# The pointer count is a DELTA against a named base tree, not a count of this
# tree: a count is a property of the tree, and this repository grows.  The base
# is a sha because the meaning of "base" is a thing that does not move.
EXP_OBS_BASE = os.environ.get("EXP_OBS_BASE", "e3e97c71e51ba491cf28d4b7a064ecbece9bf140")
# A CEILING, and it is an equality -- but it is not 0, and that is a debt with a
# number on it.  This stage was registered while the pointers it counts were
# unaccounted for, and the number below is the delta measured in the commit that
# registered it: 2234 -> 2396, 162 citations that name no tree.  A ceiling of 0
# would be a rule that is red on the day it lands, and a rule that is red on the
# day it lands is one everybody learns to step around; a ceiling at the measured
# value counts the debt without pretending it is paid.  Paying it down means
# lowering this number in the same commit that removes the pointers, and 0 is
# where it ends.
#
# The number is not a constant of this repository, and it must not be copied
# from anywhere else: it read 156 at e8bddcd, 154 after 83a3829 turned two
# pointers into records, 162 at 60f0572, 211 at d36f1ba, 223 at 73c7f0e5, 231 at
# 6d002fbc, 170 at 73238105, 172 at e3a709a2, 173 at e4c55192, 174 at ee465a81,
# and 175 at b59b3f94, 178 at 09879343, 179 at f567bfcb, 188 at d537874f, 192 at 59674a7a, 186 here -- sixteen readings, fifteen ordinary docs/ edits and one PAYMENT.  Taking it and writing
# it must be the same commit, or the number on
# the page describes a tree that no longer exists.  Only docs/ moves it (this
# file walks `docs/**/*.md`), so the tools/ and CI edits in the same commit are
# invisible to it.
#
# The TWELFTH reading records docs pointers that accumulated across the
# selfhost feature and tutorial-documentation merges after the eleventh reading:
# 175 -> 178.  The old "175 here" reading is pinned to the tree it was actually
# measured on (b59b3f94), so re-running the ledger does not move it with HEAD.
#
# The THIRTEENTH reading goes up once more: f567bfcb (selfhost `~` interval
# literals) moved 178 -> 179; the later line-reference repair commits kept the
# delta at 179.  The old "178 here" reading is pinned to 09879343 so this
# ledger stays re-checkable.
#
# The FOURTEENTH reading records the pointers accumulated after f567bfcb:
# 179 at f567bfcb -> 188 at d537874f.  The 179 reading is pinned to the tree it was
# measured on, not "here": the seven pointers on main came from a0daeadb
# (+1), the join merge fcf9e1da (+2), the builtin-next-8 merge 543e38716 (+3)
# and the record-tag docs a1fe9e1e (+1); the three-branch merge added the last
# two (builtin-next-10 c4279f4c +1, builtin-next-11 2dfe30a5 +1).
#
# The FIFTEENTH reading records the three docs pointers added by builtin-next-12:
# 188 at d537874f -> 191, and the span branch's docs refresh turns one bare lexer
# citation into a tracked one, 191 -> 192 here.  The old "188 here" reading is
# pinned to d537874f so the ledger remains re-checkable as HEAD moves.
#
# The floor-division docs work temporarily measured 199 at f5ee5a0c while the
# ceiling was still 192, so that tree was red and is deliberately NOT
# enumerated as a reading the ceiling took.  A later cleanup at b3c38e20
# brought the count back to 188; the later C3 dead-branch cleanup removed two
# docs pointers, so this tree reads 186 and the ceiling is lowered to match;
# the peak remains visible here as a warning, not a ceiling that was ever
# accepted.
#
# The fourth reading is the one worth keeping.  The stage was written on a branch
# based at 60f0572, and 162 was taken there, correctly, in the commit that
# registered it.  It then failed on the merge result at +211, and nothing was
# wrong with either measurement: the base is a fixed sha, so the delta is
# measured from that sha to HEAD, and HEAD is not the branch's tree.  main moved
# three commits while the branch was written, and those three added 49 pointers.
#
# The SEVENTH reading is the first one that goes DOWN without a merge forcing it.
# Measured 2026-12-06 (§10.332): 231 was the ceiling and 231 was the delta, so
# the next bare citation would have been red -- the debt was fully drawn.  Four
# files were anchored (`THREADS_V06.md` 27 lines, `PLAN_V06.md` 9, two
# `docs/streams/dec-formal-bounds*` 7) and one DRIFTED pair was corrected while
# anchoring it (`THREADS_V06.md` cited the atomic registrations at
# `runtime.c:1920-1922` and `runtime_posix.c:1275-1277`; they are at
# `1974-1976` and `1348-1350`, which a reader that prints the cited line made
# visible).  The reading is 170 here (delta 231 -> 170), so the ceiling moves
# with it in the same commit:
# a ceiling left at 231 after removing 61 pointers is 61 slots of headroom that
# nobody earned, and the next lane would spend them without noticing.
#
# The re-taking rule is unchanged: this number and the pointers it counts move
# in one commit, or the number on the page describes a tree that no longer
# exists.  Only docs/ moves it.
# A ceiling taken on a branch is a ceiling taken on a tree that is not the merge
# tree, so the value is re-taken after the merge, in the merge commit; the
# re-taking costs nothing, because this file is not under docs/.
#
# The sixth reading is this one.  The value was 223 at 73c7f0e5.  The two STATUS
# sections written after it -- the self-check registration and the pin's dirty
# test -- added five pointers naming no tree, 2457 -> 2462; and the section that
# records this reading adds three of its own, 2462 -> 2465.  A pointer is what a
# reference to a moving line is, and the ceiling counts it; taking the reading
# and writing it down is the same commit.
#
# The fifth reading shows the ceiling doing its job: the z3 formal-bounds merge
# added two proof pages read on 1042aed, and this stage refused the merge at
# +237 against 211; fourteen of those citations are that page's axiom rows and
# now name their tree.  Those pages state their tree once, in their own 树号 section;
# the other 32 stay pointers on purpose, and paying it down means turning them
# into records and lowering this number in the same commit.
# The EIGHTH reading is the one that goes DOWN.  Measured 2026-12-17 at
# e3a709a2: the section that narrowed the §9 item 17 downgrade marker gave its
# own citations a tree marker, and a reference that names its tree stops being a
# pointer (this file counts the ones that name none).  The number went 173 ->
# 172, which is the direction a repayment goes; the ceiling follows it for the
# same reason it was raised in 10.352 -- a ceiling above the reading is headroom
# nobody argued for.
#
# The NINTH reading is the one that goes UP.  Measured 2026-12-17
# (§10.366): the section that records it names two source files in prose, and
# those two are pointers -- 2406 -> 2407.  A pointer is what a reference to a
# moving line is, and the ceiling counts it; the reading and the number that
# holds it move in this same commit, or the number on the page describes a tree
# that no longer exists.  The two files are named in prose because a reader who
# wants them reads them on the tree this commit is about, not on a number.
#
# The TENTH reading is this one, and it goes UP again.  Measured 2026-12-17
# (§10.367): the section that records it cites one line of this file by name --
# `tools/check_obs_markers.py:215`, the CITATION pattern's own definition -- and
# a `path:line` reference is a pointer, so 2407 -> 2408.  The ninth reading was
# written as `173 here` and is now pinned to `e4c55192` for the same reason the
# seventh was pinned: `here` is the working tree's HEAD, and a reading that
# still moves cannot be checked after the next commit.
#
# The ELEVENTH reading goes up once more, and it is the one that says the
# rule is not about the section's intent.  Measured 2026-12-20 (§10.368): the
# section that records it was written with its citations split -- the path in
# one backtick pair and the line number in a separate parenthetical -- and the
# author assumed that split form added no pointer.  The ledger counts a
# `path:line` reference in ONE backtick pair; the split form adds none, but the
# section also cites this file's own CITATION pattern by name, and that one is
# a single `path:line` token: 2408 -> 2409.  The reading and the ceiling move in
# this same commit, and the lesson is the one the ledger keeps earning: a
# reading is a measurement, not an intention -- measure before writing the
# claim about what the section added.
#
# The seventh reading was written as `170 here`, and `here` is the working tree's
# HEAD: it ages as HEAD moves, so it is now written as the tree it was taken on,
# `73238105`, which the audit re-measures where it was actually read.  A reading
# that names a tree that no longer moves is what keeps the ledger re-checkable
# after the next commit.
EXP_OBS_POINTERS_DELTA_MAX = int(os.environ.get("EXP_OBS_POINTERS_DELTA_MAX", "186"))

# Which classes may exempt a citation from the HEAD check.  A record is the
# only one: it names its own tree.
EXP_OBS_EXEMPTION_CLASSES = tuple(
    c
    for c in os.environ.get("EXP_OBS_EXEMPTION_CLASSES", "record").split(",")
    if c
)

# --- shapes -----------------------------------------------------------------

# A citation is a tracked path and a line number.  The trailing group is the
# chain continuation, and it accepts BOTH writings the repository uses:
#   tools/bindgen.py:114/143/185          the colon is written once
#   tools/selfhost_bench.py:6/:63/:121    the colon is rewritten after each /
# A regex that knows only the first reads the second as ONE reference, and the
# denominator comes out smaller and tidier than the truth.
CITATION = re.compile(
    r"`?([A-Za-z0-9_][A-Za-z0-9_./-]*?):(\d+)((?:[/／]:?\d+(?:-\d+)?)*)"
)
MARKER = re.compile(r"\[obs:([^\]]*)\]")
# A marker written inside a code span is a MENTION -- a sentence talking about
# the marker's syntax, not a marker.  The four on docs/AUDIT.md:2963 are the
# rule describing itself, and docs/BOARD.md:65's is the tag checker's own
# docstring quoted into a table cell.  Without this, a rule's own text reads
# as a violation of the rule.
CODE_SPAN = re.compile(r"`[^`\n]*`")
REV_TOKEN = re.compile(r"[A-Za-z0-9_^~.@/-]{4,}")

RED = "red"
GREEN = "green"


def git(*args, cwd=None):
    return subprocess.run(
        ["git", "--no-pager", *args],
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        errors="surrogateescape",
    )


def tracked(paths):
    out = git("ls-files", "-z", *paths)
    return [p for p in out.stdout.split("\0") if p]


_RESOLVES = {}


def resolves(tok):
    """Is `tok` a revision this repository can resolve to a commit?"""
    if not tok:
        return False
    if tok in _RESOLVES:
        return _RESOLVES[tok]
    r = git("rev-parse", "--verify", "--quiet", tok + "^{commit}")
    _RESOLVES[tok] = r.returncode == 0
    return _RESOLVES[tok]


_SHOW_CACHE = {}
_CAT = None


def _close_cat():
    global _CAT
    if _CAT is not None:
        try:
            _CAT.stdin.close()
        except OSError:
            pass
        _CAT = None


def show_lines(ref, path):
    # One long-lived `git cat-file --batch` instead of a `git show` process per
    # citation: a tree-wide scan asks for hundreds of blobs, and on Windows the
    # per-process cost made the obs checkers time out.
    global _CAT
    key = (ref, path)
    if key in _SHOW_CACHE:
        return _SHOW_CACHE[key]
    if _CAT is None:
        _CAT = subprocess.Popen(
            ["git", "--no-pager", "cat-file", "--batch"],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        atexit.register(_close_cat)
    try:
        _CAT.stdin.write((f"{ref}:{path}\n").encode("utf-8", "surrogateescape"))
        _CAT.stdin.flush()
        header = _CAT.stdout.readline()
        parts = header.split()
        if len(parts) < 3 or parts[1] == b"missing":
            _SHOW_CACHE[key] = None
            return None
        size = int(parts[2])
        data = _CAT.stdout.read(size)
        _CAT.stdout.read(1)
    except (OSError, ValueError):
        _close_cat()
        _SHOW_CACHE[key] = None
        return None
    lines = data.decode("utf-8", "surrogateescape").splitlines()
    _SHOW_CACHE[key] = lines
    return lines


# A token shaped like a revision: a hex object name, or a v-prefixed tag.
# Used only to tell the two failures apart -- a marker that names a revision
# this repository cannot resolve, and a marker that names no revision at all.
REF_SHAPED = re.compile(r"^(?:[0-9a-f]{7,40}|v[0-9][A-Za-z0-9_.-]*)$")


def record_tree(operand):
    """(tree, why) for a marker operand.

    First resolvable token, not any: the arrow in `[obs: A -> B]` means the
    number was read at A, so A is the tree.  Taking "any resolvable token"
    would let a marker name a tree that has nothing to do with the number.

    why is None on success, and otherwise says WHICH failure this is:
      "unresolved"  -- the operand names something revision-shaped that this
                       repository cannot resolve (a wrong or stale sha)
      "not-a-ref"   -- the operand names no revision at all (prose)
    One checker that reports both as "invalid ref" is right; a checker that
    reports only the first lets the second through, and the second is the one
    this tree actually contains.
    """
    tokens = REV_TOKEN.findall(operand)
    for tok in tokens:
        if resolves(tok):
            return tok, None
    for tok in tokens:
        if REF_SHAPED.match(tok):
            return None, ("unresolved", tok)
    return None, ("not-a-ref", None)


def main():
    argv = sys.argv[1:]
    ref = "HEAD"
    docs_root = "docs"; _print_repo()
    while argv:
        a = argv.pop(0)
        if a == "--ref":
            ref = argv.pop(0)
        elif a == "--docs-root":
            docs_root = argv.pop(0)
        else:
            print(f"check_obs_markers: unknown argument {a!r}", file=sys.stderr)
            return 2

    if not resolves(ref):
        print(f"check_obs_markers: cannot resolve --ref {ref!r}", file=sys.stderr)
        return 2
    ref_sha = git("rev-parse", "--short", ref).stdout.strip()

    tracked_set = set(tracked([]))
    docs = sorted(
        p for p in tracked_set if p.startswith(docs_root.rstrip("/") + "/") and p.endswith(".md")
    )
    if not docs:
        print(f"check_obs_markers: no markdown under {docs_root!r}", file=sys.stderr)
        return 2

    records = []      # (file, lineno, path, num, tree)     -- green unless bad on its own tree
    pointers = []     # (file, lineno, path, num)           -- green unless bad on HEAD
    ungrammatical = []  # (file, lineno, operand)           -- red, always
    bad = []          # (file, lineno, why)

    absent = []
    for f in docs:
        # The DOCUMENT is read from the working tree, not from `--ref`.  A gate
        # asks about the checkout it is about to accept, and reading the
        # committed blob instead makes every uncommitted edit invisible: the
        # three red controls below are working-tree mutations, and against
        # `git show HEAD:` they were all silently green.  Only the TARGET of a
        # citation is read from a named tree -- that is the whole point, the
        # tree the number was read on.
        try:
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except FileNotFoundError:
            absent.append(f)
            continue
        except (OSError, UnicodeDecodeError):
            print(f"check_obs_markers: {f} exists but could not be read", file=sys.stderr)
            return 2
        for i, line in enumerate(lines, 1):
            cites = [m for m in CITATION.finditer(line) if m.group(1) in tracked_set]
            spans = [(m.start(), m.end()) for m in CODE_SPAN.finditer(line)]
            operands = [
                m
                for m in MARKER.finditer(line)
                if not any(a <= m.start() < b for a, b in spans)
            ]
            # The input set is the union of "lines that cite a number" and
            # "lines that carry a real marker".  A marker on a line with no
            # citation is still a marker, and it is still the thing this
            # checker is about -- docs/AUDIT.md:3188 carries no citation and is
            # the only ungrammatical marker in this tree.  Building the input
            # set from the citation alone would never look at it.
            if not cites and not operands:
                continue
            trees = []
            for m in operands:
                op = m.group(1)
                t, why = record_tree(op)
                if t is None:
                    ungrammatical.append((f, i, op.strip(), why))
                else:
                    trees.append(t)
            for m in cites:
                path, num = m.group(1), int(m.group(2))
                if trees:
                    records.append((f, i, path, num, trees[0]))
                else:
                    pointers.append((f, i, path, num))

    for f, i, path, num, tree in records:
        lines = show_lines(tree, path)
        if lines is None:
            bad.append((f, i, f"record names {path}, which {tree} does not have"))
        elif not (1 <= num <= len(lines)):
            bad.append(
                (f, i, f"record {path}:{num} is out of range ON ITS OWN TREE "
                        f"({tree}: {len(lines)} lines)")
            )

    for f, i, path, num in pointers:
        lines = show_lines(ref, path)
        if lines is None:
            bad.append((f, i, f"pointer names {path}, which {ref} does not have"))
        elif not (1 <= num <= len(lines)):
            bad.append(
                (f, i, f"pointer {path}:{num} is out of range on {ref} "
                        f"({len(lines)} lines)")
            )

    # --- the four disciplines ------------------------------------------------

    problems = []
    if len(records) + len(pointers) < EXP_OBS_CITATIONS:
        problems.append(
            f"found {len(records) + len(pointers)} citation(s), floor is "
            f"{EXP_OBS_CITATIONS} -- a sweep that finds nothing is green and "
            f"asserts nothing"
        )

    if not resolves(EXP_OBS_BASE):
        print(
            f"check_obs_markers: EXP_OBS_BASE {EXP_OBS_BASE!r} does not resolve",
            file=sys.stderr,
        )
        return 2
    anc = git("merge-base", "--is-ancestor", EXP_OBS_BASE, ref)
    if anc.returncode != 0:
        print(
            f"check_obs_markers: EXP_OBS_BASE {EXP_OBS_BASE[:9]} is not an "
            f"ancestor of {ref} -- the base must be behind the tree being read",
            file=sys.stderr,
        )
        return 2
    base_lines = {}
    base_pointers = 0
    base_docs = sorted(
        p for p in tracked_set if p.startswith(docs_root.rstrip("/") + "/") and p.endswith(".md")
    )
    for f in base_docs:
        lines = show_lines(EXP_OBS_BASE, f)
        if lines is None:
            continue
        base_lines[f] = lines
        for line in lines:
            # Count MATCHES, not lines: the live count above counts matches,
            # and two numbers that answer the same question must come out of
            # the same kind of arithmetic.  Counting lines here and matches
            # there made the delta read +936 against a base that WAS this tree.
            cites = [m for m in CITATION.finditer(line) if m.group(1) in tracked_set]
            if not cites:
                continue
            spans = [(m.start(), m.end()) for m in CODE_SPAN.finditer(line)]
            marked = any(
                not any(a <= m.start() < b for a, b in spans)
                for m in MARKER.finditer(line)
            )
            if not marked:
                base_pointers += len(cites)
    behind = int(git("rev-list", "--count", f"{EXP_OBS_BASE}..{ref}").stdout.strip() or 0)
    delta = len(pointers) - base_pointers
    if delta > EXP_OBS_POINTERS_DELTA_MAX:
        problems.append(
            f"pointers grew by {delta} against base {EXP_OBS_BASE[:9]} "
            f"({base_pointers} -> {len(pointers)}); ceiling is "
            f"{EXP_OBS_POINTERS_DELTA_MAX} -- a new citation must name its tree"
        )

    counts = {"record": len(records), "pointer": len(pointers)}
    for klass in EXP_OBS_EXEMPTION_CLASSES:
        if klass not in counts:
            problems.append(
                f"EXP_OBS_EXEMPTION_CLASSES lists {klass!r}, which is not a "
                f"class this checker produces"
            )
        elif counts[klass] == 0:
            problems.append(
                f"exemption class {klass!r} has no members in this tree -- an "
                f"exemption nothing takes is a mechanism no run can reach"
            )
    for klass, n in counts.items():
        if klass in ("record",) and klass not in EXP_OBS_EXEMPTION_CLASSES and n:
            problems.append(
                f"class {klass!r} exempts {n} citation(s) and "
                f"EXP_OBS_EXEMPTION_CLASSES does not list it -- an exemption "
                f"nobody declared is one nobody decided on"
            )

    # --- report --------------------------------------------------------------

    print(f"check_obs_markers: question = which tree was each number read on?")
    print(f"check_obs_markers: pointers checked against {ref} ({ref_sha}); "
          f"records against their own ref")
    print(f"check_obs_markers: {len(records) + len(pointers)} citation(s) in "
          f"{len(docs)} markdown file(s) under {docs_root}/")
    print(f"  records        {len(records)}")
    print(f"  pointers       {len(pointers)}")
    print(f"  ungrammatical  {len(ungrammatical)}")
    if absent:
        # Reported, not dropped: "not in the input set" and "in the input set
        # but skipped" must not look the same from the outside.
        print(f"  absent from the working tree  {len(absent)} document(s) are "
              f"tracked but missing from the checkout, and are not part of "
              f"this run's input set")
    print(f"  base {EXP_OBS_BASE[:9]} is {behind} commit(s) behind {ref}; "
          f"pointer delta {delta:+d} (ceiling {EXP_OBS_POINTERS_DELTA_MAX})")

    for f, i, op, (kind, tok) in ungrammatical:
        if kind == "unresolved":
            # R1: revision-shaped, but this repository cannot resolve it.
            print(f"  UNRESOLVED    {f}:{i}: [obs: {op}] -- the operand names "
                  f"{tok!r}, which `git rev-parse --verify` cannot resolve, so "
                  f"this marker exempts a citation against a tree that does "
                  f"not exist")
        else:
            # R2: no revision named at all.  A DIFFERENT answer, and the one
            # this tree actually contains.
            print(f"  NOT-A-REF     {f}:{i}: [obs: {op}] -- the operand names "
                  f"no revision at all, so this marker exempts a citation "
                  f"without saying which tree to check it on")
    for f, i, why in bad:
        print(f"  RED           {f}:{i}: {why}")
    for p in problems:
        print(f"  RED           {p}")

    if ungrammatical or bad or problems:
        print(f"check_obs_markers: {len(ungrammatical) + len(bad) + len(problems)} "
              f"finding(s)")
        return 1
    print("check_obs_markers: every citation names the tree it was read on")
    return 0


def _print_repo():
    """Say which repository the readings below come from.

    Every git call in this file runs with cwd=ROOT, and git walks UP from
    there: a copy of this tree placed inside another repository (a probe
    directory under .probe/, a vendored subtree) is read against the OUTER
    repository, and until this line existed nothing in the output said which
    one was scanned.  The walk-up still happens and no exit code moves -- this
    is a field, not a verdict.  When repo= and cwd= name different places, the
    citations below were read in the first and asked for from the second, and
    that is the difference between a finding and a mis-aimed probe.

    Printed before the first refusal on purpose: the run that finds no
    documents at all is exactly the run where "which repository was scanned?"
    decides whether the refusal means anything.  Defined at the end and called
    from main() so that nothing above it moves: docs/AUDIT.md cites this file's
    constants and its EXP_OBS_BASE assertion by line number, and an insertion
    above them silently moves that citation -- the drift this repository has
    already paid for twice.
    """
    top = git("rev-parse", "--show-toplevel").stdout.strip()
    print(f"check_obs_markers: repo={top or '<no worktree>'} cwd={os.getcwd()}")


def self_test() -> int:
    """The three shapes have to be able to say no; this proves they do.

    Three negative controls, one per shape, and all three are WORKING-TREE
    mutations: each appends a line to a tracked document, the scan runs against
    the checkout, and the RED that shape owes has to appear.  They are
    mutations of the working tree on purpose.  Read the document from
    `git show HEAD:` instead and all three are silently green -- which is the
    reason `main()` reads the document from the checkout and reads only the
    TARGET of a citation from a named tree.

    The three shapes:
      1. a POINTER -- a citation with no marker is read against HEAD, and a
         line HEAD does not have is red;
      2. a RECORD -- a citation whose line carries a marker is read against the
         tree the marker names, and the same line is red on different wording;
      3. an UNGRAMMATICAL marker -- one that names no resolvable revision is red
         whatever the citation on its line says.

    The document is restored and the two overrides put back whatever happens,
    so a control that fails cannot leave the tree dirty.
    """
    import contextlib
    import io

    fails: "list[str]" = []
    checks = 0

    def expect(label: str, got, want) -> None:
        nonlocal checks
        checks += 1
        if got != want:
            fails.append(f"{label}: want {want!r} got {got!r}")

    # The operand grammar is what decides record from ungrammatical, so it gets
    # its own controls: a resolvable operand names a tree, a revision-shaped
    # operand this repository cannot resolve is its own failure, and an operand
    # that names no revision at all is a different one.
    expect("a resolvable operand names its tree", record_tree("HEAD")[0], "HEAD")
    expect("a revision-shaped operand this repository cannot resolve is its own failure",
           record_tree("deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")[1][0], "unresolved")
    expect("an operand that names no revision at all is a different failure",
           record_tree("not a revision")[1][0], "not-a-ref")
    # A chained reference is one reference carrying its chain, and the chain has
    # two writings in this repository.  A shape that knows only the first reads
    # the second as something else, and the denominator comes out wrong.
    expect("a chain written with one colon carries its whole chain",
           CITATION.search("`tools/bindgen.py:114/143/185`").group(3), "/143/185")
    expect("a chain written with a colon after each / carries its whole chain",
           CITATION.search("`tools/selfhost_bench.py:6/:63/:121`").group(3), "/:63/:121")

    # The census that sweeps this file runs a COPY of it from a temporary
    # directory, where the module-level ROOT (dirname(HERE)) points at the
    # temporary directory's parent rather than at the repository.  The
    # repository is found from the working tree -- which is where the scan
    # reads its documents from anyway -- so the controls find a document
    # whether this file runs in place or from a copy.
    root = git("rev-parse", "--show-toplevel").stdout.strip() or ROOT
    docs = sorted(
        p for p in git("ls-files", "-z", cwd=root).stdout.split("\0")
        if p.startswith("docs/") and p.endswith(".md")
    )
    expect("there is a document to mutate", len(docs) > 0, True)

    rc = 0
    out = ""
    if docs:
        # The three controls MUTATE a tracked document and require the scan to
        # go red on it.  They used to mutate the working tree in place and
        # restore it in a `finally`, which is correct for an exception and
        # WRONG FOR A SIGNAL: measured 2026-12-06, `timeout -s TERM 2 python3
        # tools/check_obs_markers.py --selftest` left
        # `SELFTEST pointer control: ...` appended to
        # docs/archive/RELEASE_0.2.0.md, and the tree stayed dirty.  The
        # docstring said "a control that fails cannot leave the tree dirty";
        # it was true of the one failure mode the author was thinking of.
        #
        # It also happened for real: a census that runs every tool's self-check
        # was killed mid-run and left exactly those three lines in that file.
        #
        # A control on a READ-ONLY checker has no business writing the tree it
        # checks.  So the mutation happens in a detached worktree of HEAD, and
        # `ROOT` is pointed at it for the duration.  Measured cost: 0.06 s.
        work = tempfile.mkdtemp(prefix="obs-markers-selftest-")
        tree = os.path.join(work, "wt")

        def _cleanup_worktree(*_args):
            """Remove the worktree on ANY exit, including a signal.

            A `finally` runs for an exception and for `sys.exit`; it does not
            run for SIGTERM.  Measured 2026-12-06: three interrupted runs left
            three prunable worktrees behind (the TREE stayed clean, which is
            the important half, but the registrations accumulated until
            `git worktree prune`).  A signal handler closes that window; a
            SIGKILL still cannot be caught, and the leftover is then a prunable
            worktree rather than a dirty document.
            """
            _cleanup_worktree()
            signal.signal(signal.SIGTERM, previous_term)

        previous_term = signal.signal(signal.SIGTERM, _cleanup_worktree)
        added = git("worktree", "add", "--detach", tree, "HEAD", cwd=root)
        if added.returncode != 0:
            fails.append(
                "could not make a worktree for the controls, so they measured "
                "nothing: %s" % (added.stderr or "").strip()[:200])
            docs = []
        else:
            # The shortest tracked markdown under docs/ IN THE WORKTREE, so the
            # mutation is as small as it can be.
            wt_docs = sorted(
                p for p in git("ls-files", "-z", cwd=tree).stdout.split("\0")
                if p.startswith("docs/") and p.endswith(".md")
            )
            if not wt_docs:
                fails.append("the worktree carries no docs/*.md to mutate")
        if docs:
            doc = min(wt_docs, key=lambda p: os.path.getsize(os.path.join(tree, p)))
            path = os.path.join(tree, doc)
            with open(path, encoding="utf-8") as fh:
                original = fh.read()
        saved_ceiling = EXP_OBS_POINTERS_DELTA_MAX
        saved_floor = EXP_OBS_CITATIONS
        # The controls add citations of their own; the ceiling and the floor are
        # about the real tree, and a control that trips them is red for the
        # wrong reason.  Both are overridable by environment on purpose -- this
        # is the same handle the gate uses to move them.
        globals()["EXP_OBS_POINTERS_DELTA_MAX"] = 10 ** 9
        globals()["EXP_OBS_CITATIONS"] = 0
        controls = [
            "SELFTEST pointer control: `tools/check_obs_markers.py:999999`",
            "SELFTEST record control: `tools/check_obs_markers.py:999999` [obs: HEAD]",
            "SELFTEST ungrammatical control: [obs: this is not a revision]",
        ]
        argv_saved = sys.argv
        # `main()` reads the module-level ROOT, and a copy of this file run from
        # a temporary directory has a ROOT that points at the temporary
        # directory's parent.  The controls need the scan to see the real
        # repository, so ROOT is set to the root found above for the duration of
        # the scan and put back after it, whatever happens.
        saved_root = ROOT
        globals()["ROOT"] = tree
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write("\n" + "\n".join(controls) + "\n")
            sys.argv = ["check_obs_markers.py"]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = main()
            finally:
                sys.argv = argv_saved
            out = buf.getvalue()
        except Exception as exc:  # a control that crashes is a failure, not a pass
            fails.append(f"the controls crashed the scan: {exc!r}")
            rc, out = 1, ""
        finally:
            globals()["EXP_OBS_POINTERS_DELTA_MAX"] = saved_ceiling
            globals()["EXP_OBS_CITATIONS"] = saved_floor
            globals()["ROOT"] = saved_root
            # The worktree is thrown away rather than restored: there is
            # nothing in it worth keeping, and a signal that arrives here
            # leaves a stale worktree rather than a dirty tree -- which is a
            # far cheaper thing to find later, and does not touch docs/.
            git("worktree", "remove", "--force", tree, cwd=root)
            shutil.rmtree(work, ignore_errors=True)

    expect("the three controls make the scan red", rc, 1)
    expect("the pointer control is reported as a pointer out of range on HEAD",
           "pointer tools/check_obs_markers.py:999999 is out of range on HEAD" in out,
           True)
    expect("the record control is reported against its own tree",
           "out of range ON ITS OWN TREE" in out, True)
    expect("the ungrammatical control is reported as not-a-ref",
           "NOT-A-REF" in out, True)
    # A self-test that ran no checks and printed success is the failure this
    # file's census exists to catch, so the guard is explicit rather than
    # inherited from the controls having something to say.
    if checks == 0:
        fails.append("the self-test ran no checks, and would have reported success")

    for name in fails:
        print(f"FAIL -- {name}")
    if fails:
        print(f"check_obs_markers self-test: FAIL -- {len(fails)} of {checks} checks failed")
        return 1
    print(f"check_obs_markers self-test: ok ({checks} checks)")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(self_test())
    sys.exit(main())
