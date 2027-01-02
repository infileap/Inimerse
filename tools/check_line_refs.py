#!/usr/bin/env python3
"""Why this exists (docs/AUDIT.md 1.72, star 11).

`docs/` cites line numbers in two files whose numbers nothing checks:

    CMakeLists.txt   -- moved eight times in one merge series, by eight
                        different offsets (+43 +34 +15 +34 +23 +14 +11 +11)
                        and again by +67.  There is no uniform offset, so
                        "add N" is not a repair; only re-taking by content is.
    tools/gate.sh    -- same shape, and the file itself grew by 195 lines
                        (850 -> 1045) while the 14th and 15th gate stages and
                        the --required-for closure were written, invalidating
                        29 references to it at once.

`tools/gate.sh`'s own numbers are held by the push-stage table and by
`--required-for`.  `CMakeLists.txt`'s numbers were held by nothing.

This checker does not *fix* a number.  It asks whether a number has anything
holding it: a **content anchor** -- some quoted string on the same line that
actually sits at the cited line.  A number with no anchor is reported, not
blocked, because a missing anchor and a wrong number are not distinguishable
without one.

Input set (docs/AUDIT.md 1.72 star 11): a line in docs/**/*.md that names a
target and then carries an inline number.  The writings are counted
separately on every run, and the gate stage asserts that each of them is
still present:

    CMakeLists.txt:426-436          the prefix form, and the range form
    [../CMakeLists.txt](../CMakeLists.txt) ... `:421`
                                    the markdown-link form -- a prefix-only
                                    rule never sees this one, and
                                    docs/AUDIT.md:1569 is exactly this shape
    `CMakeLists.txt` ... `:935`     the name, then a bare number later on the
                                    same line

The denominators are measured and printed on every run, because a sweep that
picks its own input by shape reports "nothing missed" while missing the shape
it was built to find.  Asserting that each writing is still present is what
stops this from quietly degenerating into a prefix scan.

The test: for a number `:N`, the quoted text on the line is looked for at line
N in EVERY file the line names.  That is what decides who owns the number --
not proximity, and not the name nearest the number.  Then:

    held              the target is among the files whose line N carries the
                      quoted text.  The number has something holding it.  This
                      one word covers three different pieces of evidence, and
                      only the first is what a reader assumes it means: `own`
                      (the holding span is the target's own name), `borrowed`
                      (the holding span is another target named on the same
                      line -- what the other references there anchor with), and
                      `picked up` (the holding span is neither: free text on
                      the line that happens to read as a path).  Measured on
                      `89ec77a` with the rule below: of 559 held references, 51
                      are `own`, 58 `borrowed` and 450 `picked up`.  A separate
                      probe over the same commit read 4 of 585 as "held by its
                      own name" -- a stricter reading of `own` (it asks whether
                      the span IS the target's name rather than whether that
                      name appears on the holding line).  Both numbers are on
                      the record and they answer different questions; neither is
                      a correction of the other.  The report prints all three
                      grades, because a number that lives only in a probe is a
                      number the next reader will not see.
    held elsewhere    another file named on the same line carries it.  This
                      says the line really does name a whole file, and nothing
                      more.  It does NOT say the number is right: the span that
                      holds a number is taken once per LINE (see the spans/
                      NUMBER ordering below), so it can belong to a different
                      reference on the same line, and a number past the end of
                      its own file can be held this way.  Measured on
                      `cd29feb`: docs/BOARD.md:64's `:1569` (CMakeLists.txt is
                      1498 lines) is held by a CMakeLists.txt span written in
                      docs/AUDIT.md, and docs/BOARD.md:141's `:1176`
                      (future/README.md is 29 lines) is held by a two-character
                      `src/` span written in docs/STATUS.md.  Both are out of
                      range and both are held.
    out of range      the number is past the end of the file it names.  This is
                      NOT held, and it used to be: the lookup below can only
                      collect a file whose line N exists, and the named file's
                      line N does not, so every out-of-range number landed in
                      the `held elsewhere` bucket BY CONSTRUCTION -- never by
                      evidence, and no reading of this file could tell the
                      difference.  Measured on `89ec77a`: 47 of them under this
                      rule -- 26 that another file happens to hold, 21 that
                      nothing holds.  The bucket used to ask for a HOLDER too,
                      so it printed only the half another file held.  A probe
                      counted 55 there: it also counted the rows naming no file.
                      The rule below now asks about the owner alone.
    no anchor         nothing named on the line carries it.  A number can be out
                      of range as well; the two buckets overlap on purpose.

The gate stage asserts DENOMINATORS, not anchor rates:

  - the input set is not empty and every writing above is present at least
    once;
  - the explicit-form reference count has a DELTA pin (EXP_LINE_REFS_DELTA,
    against EXP_LINE_REFS_BASE), so it cannot shrink or grow while nobody is
    looking;
  - the unanchored count has a DELTA ceiling
    (EXP_LINE_REFS_UNANCHORED_DELTA_MAX, against the same base), so it cannot
    grow while nobody is looking.  This is the tooth: one more than the base
    reading is an unannounced regression.  Neither reading is repeated here --
    a value written into the sentence that explains the value rots in place,
    and a reading is not a pin.
  - the base is a sha and must be an ancestor of HEAD; if it is not, this
    checker exits 2 rather than report a delta between two trees that are not
    on one line.  It also prints how far behind HEAD the base is, because the
    delta grows as the base ages: that line is how a reader tells "the
    references got worse" from "the base is old".
  - the MIS-LABELLED count (EXP_LINE_REFS_OFF_TARGET_MAX, a ceiling of zero) is
    the one pin that is not about how many references there are.  A reference
    counted in the explicit form whose owner is not a file this checker reads
    means the two halves of this file -- the writing, and the label the report
    prints -- disagree.  That is a different question from the delta pin, and
    the reversed-slice defect needed it: 788 explicit and 416 of them with an
    owner outside TARGETS left every count in this file self-consistent.  A
    pin on the count would have watched it happen.

What those pins do NOT say -- written here rather than in a letter, so that
the claim and the artifact travel together:

  - a delta proves no shrinkage and no growth.  It proves no anchor is right.
  - the delta measures a set that contains the paragraph describing it.
    docs/BOARD.md's line-refs row names CMakeLists.txt and tools/gate.sh and
    carries about a dozen inline numbers, so it is itself in the input set:
    writing that row moves the counts it records.  EXP_LINE_REFS was measured
    at 686 before the row existed, and the row's own tree already read 690 --
    the pin shipped stale by its own subject matter.  This is a fixed point,
    not a slip: the numbers and their description move together or not at all,
    so a change to that row and a re-take are one action.  A merge of main
    moves the readings without anyone touching the row -- 694 -> 720 in one
    merge -- so a reading is not a constant.  "Nobody touched this line" is
    not a reason for "this number did not move": the number is derived from
    the content of the whole tree.  A delta against a base that merge did not
    move says so out loud, and the "N commit(s) behind HEAD" line says how
    much of it is the base ageing rather than this batch.
  - the prefix form is an EQUALITY -- a target name ENDING exactly where the
    number begins -- and it used to be an empty-slice test.  `line[end:
    m.start()]` is silently '' when end > m.start(), so a name to the RIGHT of
    a number satisfied a test written to mean "glued to the left": on 1c6b338
    that was 603 of the 788 prefix-form references, and 416 of those 603 were
    numbers whose owner is some other file.  The count had not merely risen --
    the input set was 46% about the two files it names, and 100% after the fix
    (185 of 185).  An empty slice AND not-reversed is exactly equality, so the
    equality is the whole rule: `end <= m.start()` is a different rule, and it
    would have taken in 301 more -- names strictly to the left, where the old
    test read a non-empty slice and said no.
  - only a file git tracks can hold a number.  The working tree also holds
    build output, and a verdict that changes depending on whether someone has
    run a build is not a verdict about the repository: on one commit this read
    520 held / 515 unanchored with build/ present and 514 / 521 in a checkout
    of the same commit, so six numbers were held by an artifact the clone does
    not have.  check_links.py was fixed for the same defect when it walked the
    directory instead of asking git (docs/AUDIT.md 1.66).  tracked() closed it
    here: a clean checkout of 8bfe8a2 reads the same 523 held / 530 unanchored
    as the tree it was cloned from, because a number can only be held by a path
    git lists.
  - "has an anchor" is not "the number is right".  The rule is "some quoted
    text on the citing line sits at line N of a file that line names", so a
    match proves the number is HELD by content, not that it points at the
    right object.  A number that is still there and now points at something
    else -- the :673 shape agent4 found this round -- is not caught here.
  - splitting a block longer than MAX_PARA lines into single lines is a
    heuristic.  docs/BOARD.md's 93-line table with no blank line in it is why
    the heuristic exists, and is also its boundary.
  - the anchor is *found*, not *declared*: a non-match is not evidence that a
    number is wrong, only that nothing on that line can test it.
  - the input set is a lower bound.  A reference whose file name sits on an
    earlier line, or a bare number whose line names no file, is out of scope
    even when it is a true reference.
  - document-to-document citations (docs/AUDIT.md:<N>, and tools/ citing
    docs/) are a third kind and are NOT in scope here.
  - the reporting unit is the PARAGRAPH, not the reference, because the same
    stale value is usually cited more than once a few lines apart -- three
    such pairs are already measured (docs/AUDIT.md:713 fixed :383 while :453
    kept it; :3330 dropped an ordinal while :3326 kept it; :1659 fixed :935
    while :1657, two lines above, kept :915).
  - `target` in --report is a LABEL, and it uses the same position rule the
    owner does: the last tracked name ENDING at or before the number.  So it
    names the file the number belongs to, whether or not that file is one of
    TARGETS.  It used to fall back to the first target file mentioned anywhere
    on the line, which printed a name sitting to the RIGHT of the number as its
    owner: on 1c6b338 that was 302 no-anchor rows whose label's name sits to
    the right of the number, and 429 whose label is not the owner at all.  No
    count moved for that one, which is why it survived -- it reads like a
    reading.
    docs/BOARD.md's `src/parser/parser.c:1286`/`:1287` was reported as
    `target=tools/gate.sh`, whose 1045 lines made the report read "out of
    range" -- while the file those numbers name has 1832 lines and holds them.
    This misled a reader of the report once (the report's author), who passed
    the number on as out of range.  The label is now the file the numbers name,
    so that reading cannot happen again.
  - two rules that look reasonable were tried on this repository and rejected:
    "the file named nearest before the number owns it" (240 references
    unresolved) and "the quoted text nearest the number anchors it" (held fell
    to 50).  Both die the same way -- a documentation line interleaves several
    file names, several numbers and several quoted spans, and neither
    proximity rule can tell which belongs to which.

The pin was taken at 56bf4c5 (720 / 521) and this branch's own six commits
after it -- acdaf5f, 754d5ff, b92e7d1, e43c1cb, 34499bf, 6de3d9a -- moved
NEITHER number: 6de3d9a reads 720 / 521, exactly what 56bf4c5 read.  A pin does
not expire because its author kept working.  It expired in the MERGE, and the
account of that merge is what makes re-taking it different from resetting it
to today's reading:

    commit    what it is                    explicit  held  unanchored
    56bf4c5   where the pin was taken       720       514   521
    6de3d9a   this branch's tip, pre-merge  720       514   521
    9969e5b   main at the merge             730       543   506
    8bfe8a2   the first merge               734       523   530
    cfcb19e   tip before the T2 merge       734       541   530
    807e0e4   the T2 merge                  750       543   548
    c3ea2b6   where the pin was re-taken    750       543   548
    3f3e5b9   merge origin/main (fb18bd7)  762       552   551
    (rewrite) nine DECFY_DESIGN.md:<N>     758       550   549
              rewritten as section numbers
    f401f82   merge origin/main (2d0ecd8)  758       551   551
    c3f7857   merge origin/main (68248e4)  758       551   551
    (account) the account written          761       553   552

  - the delta 720 -> 734 is +14, and it is not this branch's work: +4 are this
    branch's own four spelling examples on docs/BOARD.md's line-refs row (main
    does not have that row, so relative to main they are new; relative to this
    branch they are as old as the pin), and +10 are main's later documentation
    commits, which this branch had never seen (docs/BOARD.md +9,
    docs/DECFY_DESIGN.md +1).  No number was re-taken to reach 734.
  - the delta 521 -> 530 is +9, and those are the same main-side references
    read against this branch's tools/gate.sh: 9 of main's 10 new references
    were written for main's 850-line file and have nothing holding them in
    this branch's 1045-line one.
  - per file, unanchored (main / this branch / merged): docs/AUDIT.md 119 /
    139 / 139, docs/BOARD.md 197 / 193 / 198, docs/DECFY_DESIGN.md 71 / 68 /
    72, docs/STATUS.md 93 / 95 / 95.  docs/AUDIT.md's +20 is the whole point:
    this branch never edited that file -- it edited the file that file cites.
  - the same merge seen from main's side instead of this branch's: base
  - The T2 merge (`cfcb19e` -> `807e0e4`, main = `fa8247e`) is a second and
    independent shift, and it moved the *other* file: `CMakeLists.txt` grew by 17
    lines (an insert near line 1357, `add_test(NAME xrange_t2_runtime ...)`) while
    `tools/gate.sh` changed one line and **kept its line count**.  explicit
    734 -> 749 and unanchored 530 -> 550 when that merge landed (750 / 548 once this
    branch's own account of it was written); +15 explicit arrive
    with T2 (13 in `docs/BOARD.md`, 2 in the new `docs/streams/win-source-attribution.md`),
    and +20 unanchored split by target into 18 into `CMakeLists.txt` and 2 into
    `tools/gate.sh`.  Those 2 are the instructive ones: they were held before T2 not
    by the file the report labels as their target -- those two numbers name
    `src/parser/parser.c`, which is 1832 lines and holds them; the label says
    `tools/gate.sh`, and a label is not an identity -- but by
    `src/compiler/compiler.c`, named on the same line, which T2 edited.  So "does this
    reference have an anchor" and "did the file it names move" are two different
    questions, and the three causes (gate.sh shift / CMakeLists shift / anchor living
    elsewhere) are told apart by reading `hits`, not by diffing.  Writing this
    paragraph then moved the count again by itself: explicit +1, because a file name
    immediately followed by a number (`docs/TYPESET_V06.md` +1) is read as a citation,
    and unanchored -2, because the fragments it quotes hold two numbers on that row
    that nothing held before -- which is why the pins below were taken after the
    prose, not before it.
  - the third shift is the merge of `origin/main` = `fb18bd7`, which was
    announced as pin-neutral and is not: explicit 750 -> 762 and unanchored
    548 -> 551.  All twelve explicit sit on ONE appended row of `docs/BOARD.md`
    (the rewritten `xrange-t2` row, commit 3e0a9bd, which arrived from the
    other side), while `docs/AUDIT.md` grew 39 lines in the same merge and
    added not one reference.  The addendum that says it is pin-neutral is
    pin-neutral; a row that names both target files is not.
  - the fourth shift is this branch's own work on the citations it was given:
    nine `docs/DECFY_DESIGN.md:<N>` references became section numbers (the
    §2(a) "value representation + collection runtime" row, §3.3 item 2, §1.1
    table row 3), taking explicit 762 -> 758 and unanchored 551 -> 549.  Only
    four of the nine sat on a line that names a target file -- the writings
    count counts only those -- and two of the four had no anchor.  Line counts
    did not move: 3/3, 4/4, 2/2 and 2/2 substituted lines.
  - the fifth shift is the merge of `origin/main` = `2d0ecd8`, which brought a
    new file instead of moving an old one: `docs/streams/builtin-platform-
    census.md` (104 lines) carries 3 references and 2 of them have no anchor
    (`:2205` and `:2927` on its line 55; the third, `:241`, is held), while one
    anchor was gained in `docs/AUDIT.md` and one lost in
    `docs/TYPESET_V06.md`.  explicit stayed 758, unanchored 549 -> 551.
  - the sixth shift is the merge of `origin/main` = `68248e4`, and it is
    neutral: 1102 references, 758 / 551 / 551 before and after.
  - the pins above were taken AFTER the account was written, and writing the
    account moved them: 758 / 551 before it, 761 / 552 after.  The account is a
    paragraph inside the measured set, so "write the account" and "take the
    pin" are one action, and the second of those numbers holds only until the
    next person quotes either target file.
    9969e5b 1049 references / 506 unanchored -> merged 1053 / 530.  30
    references that had an anchor lost it, 10 gained one by coincidence, and 4
    are new.  Of the 30, 29 point into tools/gate.sh and 1 into docs/BOARD.md.
  - the 10 that gained an anchor are coincidence, not repair: 6 are held by
    text that happens to sit at that number now (tools/gate.sh and
    docs/BOARD.md both moved), and 4 are held by the note added at
    CMakeLists.txt:1044-1047, which quotes the very lines two of them cite.
    A gained anchor is not evidence that the number is right.
  - the 30 are listed, not silently re-taken.  Which stage inserted the lines:
    tools/gate.sh grew 850 -> 1045 across c19709b (+34/-3, the 14th stage),
    29d9459 (+40/-3, the 15th stage) and 50134e1 (+21/-7, the --required-for
    closure); e3e84fe and 56bf4c5 did not move it.  docs/BOARD.md grew by 2
    from its 61st line (two stage rows).  The list, as (file:line  :number
    owner):

    docs/AUDIT.md (24):  :3359 :54 gate.sh, :3375 :92 gate.sh x2,
      :2476 :148 gate.sh, :3373 :148 gate.sh, :3375 :148 gate.sh,
      :2476 :168 gate.sh, :3373 :168 gate.sh, :3375 :168 gate.sh,
      :3337 :356 gate.sh, :3373 :364 check_async_commands.py,
      :3375 :364 gate.sh, :3359 :375 gate.sh, :3359 :424 gate.sh,
      :3373 :424 check_async_commands.py, :3375 :463 gate.sh,
      :3026 :474 check_orphan_fixtures.py, :3375 :474 gate.sh,
      :3359 :625 gate.sh, :3509 :675 gate.sh, :3376 :676 CMakeLists.txt,
      :3559 :766 gate.sh, :3368 :768 gate.sh x2
    docs/BOARD.md (3):  :116 :16 gate.sh, :126 :210 src/compilation/aot_native.c,
      :277 :560 src/runtime/runtime.c
    docs/STATUS.md (2):  :2574 :69 docs/BOARD.md, :1096 :159 gate.sh
    docs/DECFY_DESIGN.md (1):  :320 :513 gate.sh

  - why accepted rather than repaired here: two of those files are not this
    branch's to edit (docs/AUDIT.md is the coordinator's, docs/DECFY_DESIGN.md
    is agent4's), and substituting a fresh number is the repair
    docs/SYNTAX.md H4 forbids.  So the pin is re-taken WITH this account, and
    the list is handed to the files' owners.  Re-taking it silently is what
    this note exists to make impossible.

Negative control -- redo it, and note that the first version was worthless:

    sed -i '426s|.*|# NEGATIVE CONTROL line|' CMakeLists.txt
    python3 tools/check_line_refs.py
        held 553 -> 547, unanchored 552 -> 558 -- six references move, and the
        stage goes red on the ceiling, not on a rate
    git checkout -- CMakeLists.txt

The first version of this control replaced the line with

    # NEGATIVE CONTROL: this line used to be if(WIN32)

and moved NOTHING, even though `git diff` showed the edit had landed: the
replacement text still contained the string being tested, so the mutation
landed in the file and not in the thing under test.  Confirming that an edit
landed is necessary, not sufficient -- confirm it landed in the measured
object.

The control this pin exists for is on the MERGE, not on a line: a
tools/gate.sh:<N> reference goes from green to red when that file's content
moves underneath it, and nothing on the citing side changes.

    cp tools/gate.sh .scratch/gate.sh.bak
    python3 tools/check_line_refs.py --report | grep -c ':54 (tools/gate.sh)'
        12 -- and all twelve show THIS tree's gate.sh:54, which is
        '#                              asked, and the bracket is where t',
        a line none of them quotes                          -- red
    git show 9969e5b:tools/gate.sh > tools/gate.sh        # the pre-merge file
    git diff --numstat -- tools/gate.sh                   # 33 228: it landed
    python3 tools/check_line_refs.py --report | grep -c ':54 (tools/gate.sh)'
        11 -- one of the twelve quotes the line now there    -- green
    python3 tools/check_line_refs.py
        held 553 -> 575, unanchored 552 -> 530            -- under the ceiling
    cp .scratch/gate.sh.bak tools/gate.sh

The aggregate, not the single count, is what moves: 22 references are held by
the pre-merge file and not by this tree's.  The one `:54` case this control was
first written around (docs/AUDIT.md:3359, which quotes
`BUILD_DIR="${BUILD_DIR:-$REPO_ROOT/build}"` and records the commit it measured
on, "全部在 `4ca013d` 上量") is not in the report any more -- that file grew,
and the citation with it.  Recording an observation basis does not hold a
number; only an anchor does.  That is this file's whole argument in one line.

Usage:
    python3 tools/check_line_refs.py             assert the pins; exit 1 if a
                                                 pin moved
    python3 tools/check_line_refs.py --report    also list every unit with
                                                 unanchored references
    python3 tools/check_line_refs.py --strict    exit 1 if ANY reference has
                                                 no anchor (a diagnostic, not
                                                 the gate's mode: today that
                                                 is every one of them)
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parent.parent

# Files whose line numbers docs/ cites.  Each is here for a stated reason, not
# because of its name.
TARGETS = {
    "CMakeLists.txt": "moved eight times by eight offsets; cited throughout docs/",
    "tools/gate.sh": "grew by 195 lines in one merge, invalidating 29 citations",
}

# Pins in the sense of tools/gate.sh's EXP_CTEST: neither may move without
# someone saying so in a commit message.
#
# Both pins are DELTAS against a named base tree, not counts of this tree.  A
# count is a property of the tree, and swapping the file every one of those
# numbers points into resets it wholesale: the merge of stream/pin-shift into
# main moved the readings 764/539 -> 768/561 in one action, +4 explicit / +22
# unanchored of it from that branch's rewrite of tools/gate.sh (227 ins / 32
# del), so every `tools/gate.sh:<N>` in docs/ lost its anchor at once and
# nothing on the citing side changed.  A ceiling a merge can raise by 22
# measures that merge, not the batch of references it was meant to hold down.
#
# A delta needs a tree that does not move, and a named ref moves -- "base" would
# then mean a different tree every day.  So the base is a sha, this checker
# asserts it is an ancestor of HEAD, and it prints how far behind HEAD the base
# is: the delta grows as the base ages, and that line is how a reader tells "the
# references got worse" from "the base is old".  Re-taking the pins is moving
# the base, in a commit that says so; nothing else may move it.
# The base is main's 1c6b338, not this branch's 8c75f31.  The branch was cut
# before main grew the 1.74 增补三 references and before main merged the
# delta-form pin itself, so measuring it against its own base would have
# reported main's growth as this branch's delta -- a delta against a base
# the branch never contained is a delta about the base's age, which is
# exactly what the "is N commit(s) behind HEAD" line exists to distinguish.
EXP_LINE_REFS_BASE = os.environ.get("EXP_LINE_REFS_BASE", "26489efab812a85d091e16039e4b4dbc2776a096")
# +14, and the reason is two readings rather than a mood.  This branch first
# REMOVED one explicit-form reference -- docs/STATUS.md 51 carried
# `tools/gate.sh:54`, a line number that had stopped pointing at the constant
# it named -- and a removal is a change the pin has to be told about in the
# same commit that makes it: -1.  It then ADDED a file,
# docs/streams/v06-decision-points.md, whose 15 explicit-form citations of
# CMakeLists.txt lines each carry the test name that sits on the cited line:
# +15.  Net +14.  A reference removed is not a reference gained, and a
# reference added is not one either.
# Raised 3 -> 12 with the P0 renderer / floor-division docs repair, which
# made nine previously bare references explicit.  Re-take this reading after
# changing the explicit-form count; it is a pin, not a ceiling.
EXP_LINE_REFS_DELTA = int(os.environ.get("EXP_LINE_REFS_DELTA", "12"))
# Re-taken 12 -> 14 by the commit that registers the five self-checks nothing
# ran, and it is its OWN commit because the ratchet below says raising the
# ceiling needs one.  The two are new references, not moved ones: `git show
# 7a660d7c -- docs/STATUS.md | grep '^+' | grep -oE
# '(tools/gate\.sh|CMakeLists\.txt):[0-9]+'` prints exactly two matches,
# `CMakeLists.txt:1673` (the one-line add_test whose missing newline the
# census regex had to learn) and `tools/gate.sh:155` (`EXP_CTEST`).  Both are
# written in prefix form on purpose: the bare numbers are held by more than one
# file, so the prefix is what decides the owner by construction instead of by
# whichever coincidental span happens to match.  The growth is the price of
# making two ambiguous numbers unambiguous, which is the trade this pin exists
# to allow -- and the ceiling is still a ceiling: 14 is the reading, not 13.
# +1, not 0, and the reason is a reading rather than a mood.  docs/BOARD.md's
# line-refs row carries `:241 (CMakeLists.txt)`, and what held that number was
# the fragment `docs/` -- which sat on line 241 of tools/check_line_refs.py,
# a file that row merely names, because that line read "... edit
# (docs/AUDIT.md is the coordinator's, docs/DECFY_DESIGN.md ...".  A hit is a
# coincidence of text, and rewriting the docstring above moved the coincidence
# off line 241, so this reference lost an anchor it never really had.  The
# ceiling says so instead of hiding it: one more number now has nothing
# holding it, and nothing else may join it.
#
# Re-taken 14 -> 15 by the commit that lets the configure write its own
# CMakeLists hash (§10.348), and again this is its OWN commit because the
# ratchet below says raising the ceiling needs one.  The one new reference is
# the configure call in tools/gate.sh, written in prefix form: it pins the
# exact line of the `cmake -S ... -B ...` call that §10.348's prose asserts
# about -- the line the whole §10.348 argument turns on, because configure ran
# and nothing after it recorded the hash.  `git show 05338343 --
# docs/STATUS.md` plus that grep prints exactly this one match, so the growth
# is one new reference and not a moved one.  The ceiling still bounds growth:
# the next new explicit reference must come with its own commit and its own
# reading.
#
# One caution this re-taking learned: an earlier draft of this paragraph wrote
# the reference out in full, inside THIS file's own comment, and the checker
# counted it -- the same way it counts references in docs/.  A comment that
# names a line number is a citation whether it intends to be one or not, so
# the rationale above spells the location out instead of citing it.
#
# Re-taken 1 -> 2 by the census wiring (`a121aa1`), and the reason is a
# mechanism worth naming: that commit kept `CMakeLists.txt` at 1483 lines
# exactly so that `docs/**` references would not move -- and the preservation
# is what killed the anchors.  It rewrote the TEXT of 66 lines, and docs quote
# those lines.  Five references quote the first word of a command the wrapper
# was inserted in front of (`CMakeLists.txt:676`, `:756`, `:1113` quoted
# `COMMAND inimerse ...`; `:1355` twice quoted `COMMAND inimerse --no-mods ...`),
# and four quote `CMakeLists.txt:1358`, a line whose only content was
# `PASS_REGULAR_EXPRESSION "count-ok ..."` -- the property came out in place, the
# line stayed to keep the count, and the anchor is now the empty string.  So the
# number did not move and the reference still points at `:1358`; the line is
# still there and it now says nothing.
#
# And then the ceiling did not have to move after all: the row of
# `docs/BOARD.md` that RECORDS the wiring re-anchored the very references it
# describes, taking the reading back to base +0 -- which is the fixed point of
# the paragraph above, happening to the sentence that explains it.  The ceiling
# stays at 1: a value that only holds because a description sits on the thing
# it describes is not a value to widen a pin around.
# ---------------------------------------------------------------------------
# 1 -> 12.  Re-taken in the same commit as the change that moved it, and taken
# on the MERGE RESULT rather than on the branch tip.
#
# Why the merge result: EXP_LINE_REFS_BASE is a fixed sha, so the delta runs
# from that sha to HEAD -- and HEAD on a branch is not the tree the merge will
# produce.  A ceiling read on a branch is a reading of a tree that will not
# exist; when it then fails after the merge it looks like the person who took
# it was wrong.  (Measured, on docs/AUDIT.md's own ceiling: 156 on one branch
# tip, 154 two edits later, 162 two edits after that, 211 on the merge result.
# Four readings, four ordinary docs/ edits, and the last one was taken in the
# merge commit for exactly this reason.)
#
# What moved it: the strict/coercing split of val_as_double()/val_as_int(),
# the arity check in posix_random(), and the comments that go with them.
# src/vm/vm.c and src/runtime/runtime_posix.c both grew, so docs/ references to
# their lines stopped landing on the text they quote.  Reading at the merge
# result: unanchored 574 (base 562), explicit 185 (base 173) -- so the explicit
# delta pin is unmoved at +12 and this one carries the whole cost.
#
# The number is +12 and NOT the +8 predicted on the branch tip, because the
# explanation for the two set_contains() reads was written after that
# prediction.  Where it was written was chosen by measurement: docs/ cites 168
# distinct lines of src/vm/vm.c and 101 of them sit at or above those two reads
# (the highest is :5316), so the block went after the last line of the file,
# where it costs nothing.  Verified: stripping the block and re-reading gives
# the same number.  (It read 575 before the last two comment edits and 574
# after, which is why the value written here is the one measured after them.)
#
# A ceiling, not an equality: it says "this much unanchored growth is a debt
# somebody wrote down", and the debt is paid by fixing the references, not by
# lowering the number to whatever today happens to be.
#
# A RATCHET, on top of that: the ceiling only ever moves DOWN, and only in the
# commit that pays a reference.  A ceiling that stays where it was after a
# repayment is not a ceiling, it is headroom -- measured on this very branch:
# five references paid took the delta from +9 to +4 (the +9 reading is
# `4edee278`'s, three commits back -- a8f257f prints `+4 (ceiling +4)`), and
# +12 said nothing about it, so putting all five back would also have said
# nothing (`rc=0` with `unanchored delta +9 (ceiling +12)`).  Raising this
# number again needs its own commit and the same kind of argument that raised
# it the first time; lowering it needs none, because the tree just proved it.
#
# 12 -> 4 -> 2 -> 1 -> 0.  The last step is this commit, and it is the step the
# whole ratchet was for: at +1 there was still headroom to spend, and headroom
# that nobody has to argue for is the thing this constant exists to refuse.
#
# THE ARITHMETIC, because the first version of this comment got it wrong and the
# error is instructive.  The reading on the commit that lowered it is
# `unanchored delta -4 (ceiling +0)`.  That -4 is FOUR BELOW ZERO, not "four
# below the old ceiling": against the old ceiling of +1 the same tree sat FIVE
# under.  The "four" in the first draft was the reading of a DIFFERENT tree
# (`d820953`, `unanchored delta -3 (ceiling +1)`, where 1 - (-3) = 4), carried
# over onto a tree that never produced it -- a number moved from the tree that
# measured it, which is the failure this whole file exists to catch.  The review
# that found it is why the correction is written down here instead of being
# quietly overwritten.
#
# And 0 does NOT mean the budget is empty: `delta - ceiling` is 4 here, so four
# more unanchored references could still be added and stay green.  A ratchet at
# 0 means "no new headroom", not "no room left"; the four that remain are to be
# given up in the next repayment, not spent.
#
# Raising this number again -- even by one -- needs its own commit and the same
# kind of argument that raised it from +9 the first time.
# 0 -> 3, and this is the one raise the ratchet's own rule allows: the base
# moved, so the reading is a different reading, not a payment reversed.
#
# The base moved from main's 1c6b338 (2744 commits behind) to origin/main's
# 26489efa (465 behind), because 1c6b338 had aged past the point where the
# delta described this branch.  Measured before the move: unanchored 566
# against a base of 564 (+2).  Measured after: 566 against 563 (+3).  Same
# reading, different base -- and the +2 was never this branch's work.
#
# The proof that it is the base and not the references: with the working tree
# stashed (pure HEAD, none of this round's edits) the number against
# 26489efa is ALSO +3.  The +3 is therefore 465 commits of accumulated debt
# that the branch inherited from main, not something this round added.  And
# with the round's edits restored the number is +3 again, so this round added
# ZERO -- which is the reading that mattered and the one I first got wrong:
# docstring 10.360 records a +2 attributed to adding typeset_eval.c to
# CMakeLists.txt:417.  That attribution was measured against the OLD base;
# against the new one, adding and removing that filename both read +3.
#
# Why +3 and not 0: paying it down means finding three references that name a
# line no file holds and giving each one an anchor or a tree.  Nothing in this
# round identified which three they are -- the checker reports the count, and
# the count is honest.  A ceiling at the measured value is a debt with a number
# on it; a ceiling left at 0 while the reading is +3 is a gate that is red on
# the day it lands, which the comment above this constant already refused once.
#
# Raising this again -- even by one -- needs its own commit and the same kind
# of argument.  Lowering it needs none, because the tree just proved it.
EXP_LINE_REFS_UNANCHORED_DELTA_MAX = int(
    os.environ.get("EXP_LINE_REFS_UNANCHORED_DELTA_MAX", "3")
)

# The one pin here that is not about how many references there are, but about
# what the report says each one is.  A reference counted in the explicit form
# (so: a target file name ends where the number starts) whose OWNER -- the last
# tracked name ending at or before the number -- is not a target at all is a
# reference the two halves of this file disagree about.  It must be zero.
#
# This is the assertion the reversed-slice defect needed and did not have.  On
# 1c6b338, with `line[end:m.start()] == ""` standing in for `end == m.start()`,
# 788 references were counted explicit and 416 of them had an owner outside
# TARGETS -- and every other count in this file was consistent with that, which
# is why the shape survived: it reads like a reading.  The `explicit` delta pin
# asks whether the cited form grew; this one asks whether the report is still
# naming the right file, and a change can fail either one alone.
EXP_LINE_REFS_OFF_TARGET_MAX = int(
    os.environ.get("EXP_LINE_REFS_OFF_TARGET_MAX", "0")
)

# ---------------------------------------------------------------------------
# The pin that asks whether a HOLD means anything.
#
# Every other pin in this file counts references: how many there are, how many
# are in the explicit form, how many have no anchor at all.  None of them asks
# whether the anchor that was found is about the line that was cited.  A hold
# is a quoted string that occurs on line N of some file the citing line names
# -- and the citing line of a citation usually names SEVERAL files at once
# (a table row that names a source file, a script and a document), so the
# quoted string can be found on line N of one of the others and be called a
# hold.  That is a coincidence of line numbers, and it says nothing about the
# cited line.
#
# The coincidence is easy to make on purpose.  Write the owner's name on line
# N of any document, and the citation of the owner's line N is held.  The
# checker already counted these -- `held_elsewhere` has been in the report
# since the report existed -- and a number in a report is not a rule.
#
# Measured on 88b898fd: 236 of the 629 held references (37%) are held this
# way.  Across the last 340 commits of this branch the count sits in a
# 232-239 band, so it is a STANDING debt rather than a growing one, and it is
# repayable: 234 of the 236 name a line the owner file actually has, so a
# correction on either side of the citation turns the coincidence into a real
# anchor.
#
# THE RULE WAS REWRITTEN IN §10.279, and this pin reads the NEW rule.  The
# old rule asked whether the owner was among ALL the holders, while the
# report named ONE -- two different facts, and 47 of the 618 held rows on
# 034b5115 contradicted themselves because of it.  The rule now asks whether
# the file the report NAMES is the owner, and the report prefers the owner
# when the owner holds the span (the owner's own line N is the only line that
# can say anything about the number).
#
# The new rule reads 235 on this tree and 235 on the base below, so the delta
# is still +0 and the ceiling is still +0 -- the pin did not have to be
# re-based, because the base tree is read with the same rule as the working
# tree.  That is the whole reason a delta is measured against a tree and not
# against a number: both sides are re-read whenever the rule changes, so a
# rule change shows up as a delta only if it moved the tree, and a rule
# change that moved NOTHING is invisible to the pin, which is what a pin
# should be.

# WHY THIS PIN HAS ITS OWN BASE.  The other two deltas are measured against
# EXP_LINE_REFS_BASE, which is 2430 commits back.  Against that base this
# reading is 354, and this tree reads 236 -- a delta of -118, and a ceiling
# of zero would leave 118 coincidences of headroom.  Headroom that nobody
# has to argue for is the thing a ratchet exists to refuse, so this pin
# measures against a base of its own: fca60a25, the commit that pinned the
# headings after §10.272, which reads 236 as well.  The delta there is +0, the
# ceiling is +0, and the first coincidence added from here on is a red.
#
# A separate base is the same choice the other pins made for a different
# reason (a base that is not behind HEAD makes the delta a comparison between
# two trees that are not on one line), and it costs one more tree read.
EXP_LINE_REFS_COINCIDENT_BASE = os.environ.get(
    "EXP_LINE_REFS_COINCIDENT_BASE",
    "fca60a25f60cad572be1b2181f2c56a933c3abb8",
)
# A ratchet, like the unanchored one: the ceiling only ever moves DOWN, and
# only in the commit that pays a reference.  Raising it again needs its own
# commit and the same kind of argument that raised the others.
EXP_LINE_REFS_COINCIDENT_DELTA_MAX = int(
    os.environ.get("EXP_LINE_REFS_COINCIDENT_DELTA_MAX", "0")
)

# ---------------------------------------------------------------------------
# The pin that asks whether the CITED FILE can be told apart at all.
#
# The coincidence pin above measures a reference held by a file that is not
# the owner.  This one measures the thing that makes that possible: a citing
# line that names SEVERAL files can have the same line N in more than one of
# them carry the quoted text, and then the content evidence does not say which
# file the number belongs to.  Such a reference is AMBIGUOUS: two of the files
# the line names could be the one it cites, and the text cannot tell them
# apart.
#
# This is the upstream of the coincidences.  docs/BOARD.md's table rows name
# thirty files between them, so a row that cites one of them is ambiguous
# whenever two of the thirty happen to share the quoted text on the same line
# number.  Measured on 9095b2ce: 197 references are ambiguous, and 162 of them
# are in docs/BOARD.md alone.
#
# WHY THE OWNER RULE IS NOT PART OF THIS COUNT.  The obvious way to say "the
# cited file cannot be told apart" is to compare the content holder with the
# owner, and that would have been a pin that cannot fail.  The owner rule is
# "the last tracked name ending at or before the number", and a rule of that
# shape can be REWRITTEN to be "the file that holds it" -- and then the
# comparison is true by definition and the count is zero for ever, which is a
# number that measures the rule rather than the repository.  This count says
# only that two of the files the citing line names both carry the text on
# line N.  It does not name an owner at all, so no rewriting of the owner
# rule can move it, and it is zero only when the documents stop naming two
# files at once for the same number.
#
# WHY IT HAS THE SAME BASE AS THE COINCIDENCE PIN.  Both are ratchets against
# the same standing debt, and both were measured from the same commit, so one
# base read serves both.  The base reads 197 here as well, so the delta is +0
# and the ceiling is +0: the first ambiguous reference added from here on is a
# red.
EXP_LINE_REFS_AMBIGUOUS_BASE = os.environ.get(
    "EXP_LINE_REFS_AMBIGUOUS_BASE",
    "fca60a25f60cad572be1b2181f2c56a933c3abb8",
)
EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX = int(
    os.environ.get("EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX", "0")
)

# Every writing that must still be in the input set.  A prefix scan satisfies
# the first two and none of the others, which is exactly the failure this list
# exists to catch.
WRITINGS = ("prefix", "prefix-range", "link+bare", "bare")

# Every grade a held reference can have, in the order the receipt prints them.
# ONE list read by two places -- the line that counts them and the --report
# loop that shows a row for each.  It used to be two lists: the receipt named
# `symbol`, the loop did not, so --report printed 9+65+476 = 550 rows of
# categories under a header saying 618, and the 68 were a grade added to the
# count and never to the report (docs/STATUS.md 10.283 and 10.282 both saw it
# and both declined it).  Two lists that must agree, in one file, is the same
# shape as the defect above: the question is not whether they agree today.
GRADES = ("own", "borrowed", "symbol", "picked up")

# Counts that MOVE WHEN THIS FILE'S CITING TEXT IS EDITED, measured rather than
# assumed: append one line quoting `:1790919002` to docs/STATUS.md and re-scan,
# and exactly these two change.  `impossible_numbers` and `walked_numbers`
# count every number in docs/, so the prose that describes them is part of
# their own input -- which is why neither may be written into a document as
# "the" value (docs/STATUS.md 10.289).  The other nine counts are properties of
# the citations, and a citation is a citation whether the sentence around it is
# new or old.
SELF_REFERENTIAL = ("impossible_numbers", "walked_numbers")

# A count of the citations themselves, and the one thing it forbids is a
# DECREASE.  The two pins above bound growth (an explicit delta, a ceiling on
# the unanchored delta) and hold one equality; a reference that simply
# disappears moves neither.  Measured on 97bc96a: rewriting docs/BOARD.md's
# citation of tools/aot_native.test.py:132 as prose reads unanchored
# 571 -> 570 and exits 0 -- one fewer address is cited, and every pin still
# holds.  A shrinking citation count is not a shrinking debt, it is shrinking
# coverage, and shrinking coverage always needs more explanation than
# shrinking debt.
#
# The baseline is a pin on a COMMITTED tree (tools/citations.pin.json, written
# by whoever lands a docs change), not a delta against the ancient
# EXP_LINE_REFS_BASE: a delta against a base 1100 commits back is dominated by
# history nobody in this branch wrote, while "this tree cites N addresses and
# the last pinned tree cited more" is a statement about one action.  A removal
# may still be accepted, but only as a RECEIPT: a file that names each removed
# citation, says why, and whose allowed count equals the number actually
# removed (tools/citations.exempt.json).  A receipt for a removal that did not
# happen is a red as well, because a receipt nobody cancels becomes a standing
# licence.
CITATIONS_PIN = REPO_ROOT / "tools" / "citations.pin.json"
CITATIONS_EXEMPT = REPO_ROOT / "tools" / "citations.exempt.json"
CITATIONS_SCOPE = "docs/**/*.md (tracked) + targets"

# Kinds that may appear on a HOLD row whose matched line is not the cited
# line.  Nothing produces them today: the hold rule is strictly same-line, so
# distance is an IDENTITY field (it says which rule ran) rather than a reading
# (it does not measure anything that varies).  A widened rule has to give up
# the shape word for the reach word on the rows it widened, which is why one
# field can carry both and why the check below needs no new field.
WIDENED_HOLD_KINDS = ("neighbour", "window")

# A held reference is only evidence when the report can say WHAT held it.  The
# hold rule is "a quoted span on the citing line also appears on the cited
# line", so the holder is a (file, span) pair and the matched line IS the cited
# line: distance in a HOLD line is 0 by construction, printed anyway so that a
# widened rule (a span within N lines) would have to report the distance it
# accepted -- a report that cannot say 0 could not say 3 either.  Measured on
# 8cc6d1f: 602 held, 602 attributed, 0 without a named holder.  kind is the
# shape of the holding line (comment/example/prose), because a hold that came
# from a comment nobody maintains is a different promise from one that came
# from the code the number points into.

PATHISH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]{1,6}")
NUMBER = re.compile(r":(\d+)(?:-(\d+))?")
# The code spans on a line, read the way Markdown reads them.  The naive
# pattern -- one backtick, then anything that is not a backtick, then one
# backtick -- pairs the backticks left to right and therefore reads a
# DOUBLE-backtick span (`` `:NNN` ``) as two empty spans plus a span that
# starts inside the text and ends outside it.  Everything after such a run
# is paired one position off, and two things happen at once: the real spans
# on the rest of the line are swallowed (measured on this tree: 32 doc lines
# lose 254 real spans, among them the line numbers `:1569`, `:421`, `:1659`
# themselves), and 171 spans are spliced out of the prose between two
# backticks that never met (measured: 28 lines gain a span such as
# `**（` -- a string no human wrote, which then holds a citation because it
# happens to sit on the same line NUMBER of another file).
#
# Markdown's rule is one sentence: a run of N backticks opens a code span
# that is closed by a run of exactly N backticks.  A run with no matching
# closer is literal text, and the rest of the line is literal text too.
#
# The reading does not move the pins: the base tree measures 562 unanchored
# under the naive rule and 555 under this one, and the working tree measures
# 559 and 552 -- a delta of -3 either way, against a ceiling of +0.
def code_spans(line: str) -> list[str]:
    """The code spans on one line, under Markdown's rule."""
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] != "`":
            i += 1
            continue
        j = i
        while j < n and line[j] == "`":
            j += 1
        run = j - i
        k = j
        closed = False
        while k < n:
            if line[k] != "`":
                k += 1
                continue
            m = k
            while m < n and line[m] == "`":
                m += 1
            if m - k == run:
                out.append(line[j:k])
                i = m
                closed = True
                break
            k = m
        if not closed:
            # No run of the same length: this run and the rest of the line
            # are literal text.
            break
    return out


class _CodeSpans:
    """The old SPAN.findall() shape, over Markdown's rule.

    The name is kept because the code reads better with one extractor, and
    the rule behind it is written down where the extractor is.
    """

    @staticmethod
    def findall(line: str) -> list[str]:
        return code_spans(line)


SPAN = _CodeSpans()
PURE_NUMBER = re.compile(r"^:?\d+(?:-\d+)?$")
LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
MAX_PARA = 20

class Tree:
    """One tree's files: the working tree, or the objects of a commit.

    The pins are deltas against a named base, so this checker takes the same
    reading twice.  Everything the scan reads goes through here for that reason:
    a second code path for the base would be a second definition of the
    measurement, and the two would drift apart exactly when the delta mattered.
    """

    def __init__(self, rev: str | None = None):
        self.rev = rev
        self._listing: set[str] | None = None
        self._cache: dict[str, list[str] | None] = {}
        self._batch = None

    def _git(self, *args: str) -> str:
        # `encoding="utf-8"` is not decoration: without it `text=True` decodes
        # with the locale's preferred encoding, so under `LC_ALL=C
        # PYTHONUTF8=0` this checker died with `UnicodeDecodeError: 'ascii'
        # codec can't decode byte 0xe5` while reading the very tree it was
        # asked about -- a crash that says nothing about the tree.  Every read
        # in this file pins its encoding (see `TREE.text`); this was the one
        # path that let the caller's shell decide, and it decided wrongly.
        return subprocess.run(
            ["git", "-C", str(REPO_ROOT), *args],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout

    def _tracked(self) -> set[str]:
        if self._listing is None:
            out = (
                self._git("ls-files", "-z")
                if self.rev is None
                else self._git("ls-tree", "-r", "--name-only", "-z", self.rev)
            )
            self._listing = set(out.split("\0"))
        return self._listing

    def tracked(self, rel: str) -> bool:
        return rel in self._tracked()

    def text(self, rel: str) -> str:
        """Content, decoded the way the working-tree read decodes it."""
        if self.rev is None:
            try:
                return (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
            except UnicodeError as exc:
                # Ten tracked paths here are non-ASCII (`docs/archive/
                # 工作台使用教程.md` and nine more), so a shell whose filesystem
                # encoding is ASCII -- `LC_ALL=C PYTHONUTF8=0
                # PYTHONCOERCECLOCALE=0` -- cannot even *encode the name* to
                # open it: `open()` raises UnicodeEncodeError before a byte of
                # content is read.  Left unhandled that is a traceback and exit
                # 1, which this checker already uses for "references lost their
                # holder" -- a setup failure must not wear a finding's exit
                # code.  Exit 4 says "the environment cannot address this tree",
                # names the path, and points at the one setting that fixes it.
                _verdict_unmeasured()
                print(
                    f"check_line_refs: ENVIRONMENT -- cannot read {rel!r}: "
                    f"{exc.__class__.__name__}: {exc}\n"
                    "check_line_refs: ENVIRONMENT -- this is the shell, not the "
                    "tree: the path cannot be encoded under the current "
                    "filesystem encoding.  Re-run with PYTHONUTF8=1 or "
                    "LC_ALL=C.UTF-8.  Exit 4 is not a reference finding.",
                    file=sys.stderr,
                )
                sys.exit(4)
            except OSError as exc:
                # A path a document names is not in the tree any more: deleted,
                # renamed, or never there.  That is a fact about the tree and
                # nothing about the shell, so it must not print the encoding
                # prescription -- until now one sentence covered both cases, and
                # a reader whose file had simply been deleted was told to set
                # PYTHONUTF8.  Exit stays 4: a setup fact, not a finding.
                _verdict_unmeasured()
                print(
                    f"check_line_refs: ENVIRONMENT -- cannot read {rel!r}: "
                    f"{exc.__class__.__name__}: {exc}\n"
                    f"check_line_refs: ENVIRONMENT -- the file is not in the "
                    f"tree -- check `git status -- {rel}` for whether it moved "
                    "or was removed.  Exit 4 is not a reference finding.",
                    file=sys.stderr,
                )
                sys.exit(4)
        return self._blob(rel).decode("utf-8", "replace")

    def docs(self) -> list[str]:
        return [p for p in self._tracked() if p.startswith("docs/") and p.endswith(".md")]

    def lines(self, rel: str) -> list[str] | None:
        if rel not in self._cache:
            self._cache[rel] = self.text(rel).splitlines() if self.tracked(rel) else None
        return self._cache[rel]

    def _blob(self, rel: str) -> bytes:
        """One object from the base tree, over a single `git cat-file --batch`."""
        if self._batch is None:
            self._batch = subprocess.Popen(
                ["git", "-C", str(REPO_ROOT), "cat-file", "--batch"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
        spec = f"{self.rev}:{rel}".encode()
        self._batch.stdin.write(spec + b"\n")
        self._batch.stdin.flush()
        header = self._batch.stdout.readline().decode("utf-8", "replace").split()
        if len(header) < 3 or header[1] != "blob":
            sys.exit(
                f"check_line_refs: {spec.decode()} is not a blob in {self.rev}; "
                "refusing to guess what the base tree holds."
            )
        size = int(header[2])
        data = self._batch.stdout.read(size)
        self._batch.stdout.read(1)
        return data


# The tree the scan reads.  main() swaps this to take the base reading.
TREE = Tree()


def tracked(rel: str) -> bool:
    return TREE.tracked(rel)


def lines_of(rel: str) -> list[str] | None:
    return TREE.lines(rel)


def docs_markdown() -> list[str]:
    return TREE.docs()


def citation_id(rel: str, number: int, owner: "str | None") -> str:
    """The name a receipt uses for one citation: where, which number, whom."""
    return f"{rel}|{number}|{owner or '<none>'}"


def citation_address(rel: str, number: int) -> str:
    """The name the CITATION COUNT compares: where, which number.

    An address is where a number is cited and which number it is; the owner is
    who the position rule says the number belongs to.  The two are different
    facts, and the count this file protects is about the first one: it asks
    whether the tree still cites at least as many ADDRESSES as the pinned tree
    did.  Counting the owner inside the identity made a change of ownership
    read as a removal -- measured on 8aafbf4, resolving a document-relative
    link moved four citations to a more specific owner and the count called
    all four removed, while the addresses were all still cited and three of
    them had had NO owner at all before.
    """
    return f"{rel}|{number}"


def citation_diff(rows_now, pin_rows):
    """Compare this tree's citations with the pin: (gone, appeared, moved).

    Both ends of the count are ADDRESSES.  An owner who changed is neither a
    removal nor an addition: the address is still cited, and this block is about
    coverage, not attribution.  `moved` is the same comparison read as a report
    row -- the address, the owner the pinned tree attributed it to and the owner
    this tree does -- so that a reader can see an attribution change without
    having to guess whether the count above dropped it.

    A stale `<none>` was the shape that hid this: an owner written as the literal
    string `<none>` and one written as the empty string were the same address
    and two different owners, so a row that gained an owner looked like a row
    that appeared.
    """
    addr_now = Counter(citation_address(rel, num) for rel, num, _o in rows_now)
    addr_base = Counter(citation_address(*row.rsplit("|", 2)[:2]) for row in pin_rows)
    # The identity a receipt must name for an address that is gone: the FULL
    # identity as the PINNED tree recorded it -- document, number and the
    # owner that tree attributed it to -- because that is the citation the
    # receipt is talking about, and a receipt names one citation, not a
    # document.
    identity_of_address = {
        citation_address(*row.rsplit("|", 2)[:2]): row for row in pin_rows
    }
    gone = sorted(identity_of_address.get(addr, addr) for addr in (addr_base - addr_now))
    appeared = sorted((addr_now - addr_base).elements())
    owner_now = {
        citation_address(rel, num): (owner or "<none>") for rel, num, owner in rows_now
    }
    owner_pinned = {
        citation_address(*row.rsplit("|", 2)[:2]): (row.rsplit("|", 2)[2] or "<none>")
        for row in pin_rows
    }
    moved = sorted(
        (addr, owner_pinned.get(addr, "<none>"), owner_now[addr])
        for addr in sorted(set(addr_now) & set(addr_base))
        if owner_pinned.get(addr, "<none>") != owner_now[addr]
    )
    return gone, appeared, moved, (sum(addr_now.values()), sum(addr_base.values()))


def read_json_or(path: Path, what: str) -> "dict | None":
    """The file's JSON, or None when there is no such file.

    A JSON file that exists and cannot be read is not "absent": the baseline
    or the receipt is the only thing standing between a removal and a green
    run, so a parse error is an environment refusal (exit 4), not a missing
    file to shrug at.
    """
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        print(
            f"check_line_refs: cannot read {what} at {path}: {exc}; nothing "
            "was measured",
            file=sys.stderr,
        )
        raise SystemExit(4)


def file_mentions(line: str) -> list[tuple[int, int, str]]:
    """(start, end, path) for every tracked repo file named on this line."""
    found = []
    for m in PATHISH.finditer(line):
        token = m.group(0).rstrip(".")
        if token in TARGETS or TREE.tracked(token):
            found.append((m.start(), m.end(), token))
    found += dotted_path_mentions(line, found)
    found += adjacent_basename_mentions(line, found)
    return sorted(found)


# A markdown link's target, in a document, is written relative to the
# document's own directory.  `docs/BOARD.md` says `[AUDIT.md](AUDIT.md)` and
# means `docs/AUDIT.md`.  The path-shaped scan above reads the repo path, so
# the relative name was never a mention -- and a mention is what the owner
# rule reads, so the line's owner was decided without it.
LINK_TARGET = re.compile(r"\]\(([^)\s]+)\)")


def link_mentions(line: str, doc: str) -> list[tuple[int, int, str]]:
    """(start, end, path) for tracked files a markdown link on this line names.

    The link target is resolved against the DIRECTORY of the citing document,
    which is what a reader does when they click it.  A target with a scheme
    (`https:`), an anchor-only target (`#section`), or one that does not
    resolve to a tracked file is not a mention -- it names nothing the tree
    holds.
    """
    found = []
    base = PurePosixPath(doc).parent
    for m in LINK_TARGET.finditer(line):
        target = m.group(1).split("#")[0]
        if not target or "://" in target or target.startswith("#"):
            continue
        if target.startswith("/"):
            resolved = PurePosixPath(target.lstrip("/"))
        else:
            resolved = base / target
        parts = []
        for part in resolved.parts:
            if part == ".":
                continue
            if part == "..":
                if parts:
                    parts.pop()
                continue
            parts.append(part)
        rel = "/".join(parts)
        if not rel:
            continue
        if rel not in TARGETS and not TREE.tracked(rel):
            continue
        found.append((m.start(1), m.end(1), rel))
    return found


def anchors(line: str) -> list[str]:
    """Quoted strings on the line that could anchor a number."""
    out = []
    for span in SPAN.findall(line):
        span = span.strip()
        if not span or len(span) <= 2 or PURE_NUMBER.match(span):
            continue
        if any(t + ":" in span for t in TARGETS):
            continue
        out.append(span)
    return out


def classify(line: str, mentions: list[tuple[int, int, str]], m: re.Match) -> str:
    """Which writing this reference uses, judged by where a TARGET name sits.

    A target glued to the number is the prefix form; a target inside a
    markdown link with the number later on the line is the link form; a target
    named anywhere else on the line with the number later is the bare form.
    Which of them OWNS the number is not decided here -- the content anchor
    decides that, because the nearest name is the rule that was tried and
    rejected.
    """
    for _start, end, token in mentions:
        # `end == m.start()`, not `line[end:m.start()] == ""`.  A reversed slice
        # is silently empty in Python, so the empty-string test was true for a
        # TARGET name sitting to the RIGHT of the number as well -- the test
        # said "glued to the left" and answered "somewhere on the line".
        # Measured on 1c6b338: 603 of the 788 prefix-form references were held
        # up ONLY by a name to their right, and 416 of those 603 were numbers
        # whose real owner is some other file.  An empty slice AND not-reversed
        # is exactly equality, so the equality is the whole rule.
        if token in TARGETS and end == m.start():
            return "prefix-range" if m.group(2) else "prefix"
    links = [(x.start(), x.end()) for x in LINK.finditer(line)]
    for start, _end, token in mentions:
        if token in TARGETS and any(a <= start < b for a, b in links):
            return "link+bare"
    return "bare"


def hold_matched(target_lines: list[str], number: int, spans) -> tuple | None:
    """(span, matched line) for the first span that holds this number, or None.

    The rule is deliberately strictly same-line: the evidence for "this number
    exists" is a quoted string that appears on the cited line itself.  The
    matched line is returned rather than assumed, so that a widened rule has to
    report how far it reached instead of re-deriving it as the cited line --
    with the old shape, distance would have been 0 no matter what rule ran,
    which is how a field can be printed for years and measure nothing.
    """
    for s in spans:
        if span_appears(s, target_lines[number - 1]):
            return (s, number)
    return None


def hold_line(rel: str, lineno: int, number: int, owner, grade: str,
              holder: tuple) -> str:
    """One reference's evidence, in a line a reader can check field by field."""
    holder_file, holder_span, matched, kind = holder
    return (
        f"HOLD|ref={rel}:{lineno}|target={owner or '<none>'}:{number}"
        f"|by={holder_span or '<none>'}@{rel}:{lineno}"
        f"|matched={holder_file or '<none>'}:{matched}"
        f"|distance={abs(number - matched)}|kind={kind}|grade={grade}"
    )


def holding_kind(text: str) -> str:
    """What sort of line the holding text sits on, in the file that holds it.

    comment is a line a compiler ignores, example is a line that quotes
    something (a backtick or a string literal), and prose is everything else.
    This is the shape of the EVIDENCE, not a grade: a hold that came from a
    comment nobody maintains is a different promise from a hold that came from
    the code the number points into, and a reader checking the claim needs to
    know which one they were handed.
    """
    body = text.strip()
    if body.startswith(("#", "//", "/*", "*", "--", ";", "<!--")):
        return "comment"
    if chr(96) in text or '"' in text or "'" in text:
        return "example"
    return "prose"


# The files whose lines carry COMPILED code.  For these the span mechanism
# cannot reach: a line of C has no backticks, so `hold_matched` never finds
# anything to anchor a number to, and the only evidence a C owner can give
# is a SYMBOL.
#
# Only the compiled languages count, and that is the whole point of the
# limit.  In a compiled language an identifier IS a symbol -- there is no
# line of C whose `against` is a word rather than a name.  In a shell
# script, in Python, or in a CMake file, the same token can be ordinary
# English: the line `echo "gate: another gate is running against $BUILD_DIR"`
# shares `against`, `another`, `gate` and `running` with any English
# sentence, and a rule that cannot tell those from `builtin_lookup` is a
# rule that reports evidence it has not found.  Measured on fca60a25: with
# every suffix allowed, the symbol channel produced 234 rows, and the
# controls in tools/holds.test.py -- whose fixture cites a shell line --
# could not tell a coincidence from a citation.  Restricted to the compiled
# languages the channel produces 89 rows, every one of them carrying a
# shared identifier that is a name in both files.
CODE_OWNER_SUFFIXES = (
    ".c", ".h",
)

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")

# Words that carry no evidence: they are the vocabulary of every language at
# once, so sharing one says the two lines are both written in the same
# language, not that the citing line is talking about the cited line.  The
# list was built from the counterexamples, not from taste: `name`, `set`,
# `value`, `data`, `type`, `one` and the rest all appear on both sides of
# hundreds of real citations.
GENERIC_WORDS = frozenset({
    "src", "include", "docs", "tools", "int", "void", "bool", "char", "size_t",
    "return", "if", "for", "while", "else", "const", "static", "struct",
    "unsigned", "signed", "long", "short", "float", "double", "string",
    "number", "true", "false", "null", "none", "all", "new", "old", "name",
    "set", "get", "put", "add", "remove", "delete", "create", "make", "use",
    "run", "call", "type", "value", "data", "file", "path", "line", "row",
    "this", "that", "the", "and", "not", "you", "are", "was", "has", "had",
    "let", "end", "then", "than", "with", "out", "one", "two", "any", "own",
    "same", "when", "what", "which", "where", "there", "here", "does", "can",
    "will", "must", "may", "its", "his", "her", "our", "their", "more",
    "most", "some", "each", "both", "only", "also", "just", "very", "much",
    "should", "would", "could", "about", "into", "from", "over", "under",
    "before", "after", "between", "through", "during", "without", "within",
})


def is_code_owner(path: str | None) -> bool:
    """Is this owner a file whose lines carry COMPILED code?"""
    if not path:
        return False
    return path.endswith(CODE_OWNER_SUFFIXES)


# --- the code of a C line, apart from its comments and its strings ---------
#
# A line of C carries three different kinds of text and the difference
# matters, because a citation is a claim about CODE.  A comment is prose
# ABOUT the code; a string literal is a name the code passes around; the rest
# is the code.
#
# So the symbol channel has to be able to tell them apart, and it cannot do it
# with a regex on one line: a `/* ... */` block CONTINUES across lines, and
# the continuation line begins with ` * `.  A line that starts with ` * ` is
# not a line of code that happens to begin with a multiplication -- it is the
# second line of a comment.  A per-line strip that treats `*` as code reads
# the comment's words as names, and the symbol channel then reports a
# citation as evidence-bearing when the cited line never mentioned the
# symbol in anything but a comment about it.
#
# The splitter below walks the file once, carrying the comment state and the
# string state from line to line, and says for every line what is code, what
# is a string literal, and what is a comment.
#
# Measured on ced9059b: the `symbol` grade reported 87 rows, and 19 of them
# named an identifier the cited line carries only in a comment (16) or only
# as a fragment of a longer string (3).  Neither is a name in the cited
# line.  A grade that says "these two lines talk about the same symbol" was
# reporting evidence it had not found.  The other 68 rows name an identifier
# in the line's code (62) or as a whole string literal (6), which is a name
# in C, and all 68 keep the same symbol under the rule below.

C_BLOCK_START = "/*"
C_BLOCK_END = "*/"
C_LINE_COMMENT = "//"


def split_c_line(
    line: str, in_block: bool, in_string: str | None
) -> tuple[list[str], list[str], list[str], bool, str | None]:
    """Split one C line into (code, strings, comments).

    `in_block` and `in_string` are the state carried IN from the previous
    line, and the two returned booleans/values are the state carried OUT.
    A string literal does not continue across a newline in C, so the string
    state never leaves the line; a block comment does, so the block state
    does.

    The strings returned are the COMPLETE literals, without their quotes: a
    name in C is written as a whole literal, and a fragment of a longer
    literal is a fragment, not a name.
    """
    code: list[str] = []
    strings: list[str] = []
    comments: list[str] = []
    literal: list[str] = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_block:
            if ch == "*" and i + 1 < n and line[i + 1] == "/":
                comments.append("*/")
                in_block = False
                i += 2
                continue
            comments.append(ch)
            i += 1
            continue
        if in_string:
            if ch == "\\" and i + 1 < n:
                literal.append(line[i + 1])
                i += 2
                continue
            if ch == in_string:
                in_string = None
                strings.append("".join(literal))
                literal = []
                i += 1
                continue
            literal.append(ch)
            i += 1
            continue
        if ch == '"' or ch == "'":
            in_string = ch
            literal = []
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "*":
            comments.append("/*")
            in_block = True
            i += 2
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            comments.append(line[i:])
            break
        code.append(ch)
        i += 1
    return code, strings, comments, in_block, in_string


def c_line_parts(text: str) -> list[tuple[set[str], set[str], set[str]]]:
    """For each line of a C file: (identifiers, string literals, comments).

    The identifiers are the ones in the CODE of the line, the string
    literals are the WHOLE literals (a builtin name in C is written as the
    whole literal, and the whole literal is the name), and the comment
    identifiers are the ones in the comment text.
    """
    out: list[tuple[set[str], set[str], set[str]]] = []
    in_block = False
    in_string: str | None = None
    for line in text.splitlines():
        code, strings, comments, in_block, in_string = split_c_line(
            line, in_block, in_string
        )
        code_ids = {m.group(0) for m in IDENTIFIER.finditer("".join(code))}
        literals = set()
        for lit in strings:
            if IDENTIFIER.fullmatch(lit):
                literals.add(lit)
        comment_ids = {
            m.group(0) for m in IDENTIFIER.finditer("".join(comments))
        }
        out.append((code_ids, literals, comment_ids))
    return out


def symbol_evidence(
    citing_line: str, owner_parts: tuple[set[str], set[str], set[str]]
) -> list[str]:
    """Identifiers the two lines share, minus the ones that prove nothing.

    This is the evidence channel for a code owner.  A span cannot reach a
    line of C -- there are no backticks in it -- so the `own` grade was
    unreachable for every C citation, and the report said so by grading them
    `picked up` even when the cited line named the very symbol the citing
    line was about.  A shared identifier is that evidence: the citing line
    says `builtin_lookup` and the cited line says `builtin_lookup`, which is
    the claim a reader is checking.

    The generic words are excluded because they are the vocabulary of every
    language at once.  Sharing `name` says nothing; sharing
    `builtin_lookup` says something.

    AND THE IDENTIFIER HAS TO BE A NAME IN THE CITED LINE.  `owner_parts` is
    the cited line already split into its code, its string literals and its
    comments, because a comment is prose ABOUT the code and a string
    literal is a name the code carries -- and neither is the code.  A
    citation whose cited line mentions the symbol only inside a comment is
    not evidence that the two lines talk about the same symbol; it is
    evidence that the comment mentions it.

    The rule that was here before took the identifiers of the cited line
    wherever they were, so a comment counted.  Measured on ced9059b: 19 of
    the 87 `symbol` rows named an identifier the cited line carries only in
    a comment (16) or only as a fragment of a longer string (3) -- and three
    of those are not identifiers of the owner's file at all: a header name
    out of `#include "wb_embed.h"`, one out of `#include "compiler.h"`, and
    one out of a string literal that holds a whole C function signature.
    """
    mine = {m.group(0) for m in IDENTIFIER.finditer(citing_line)}
    code_ids, literals, _comment_ids = owner_parts
    shared = mine & (code_ids | literals)
    return sorted(
        s for s in shared if s.lower() not in GENERIC_WORDS
    )



def paragraphs(text: str) -> list[tuple[int, int, list[str]]]:
    """(first line, last line, lines) per run of non-blank lines, 1-based.

    A run longer than MAX_PARA lines is yielded line by line: docs/BOARD.md
    holds a 93-line table with no blank line in it, and reading that as one
    paragraph carries 406 references in a single unit.
    """
    out, buf, start = [], [], None
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip():
            if start is None:
                start = n
            buf.append(line)
        elif buf:
            out.append((start, n - 1, buf))
            buf, start = [], None
    if buf:
        out.append((start, start + len(buf) - 1, buf))
    flat = []
    for first, last, lines in out:
        if len(lines) <= MAX_PARA:
            flat.append((first, last, lines))
        else:
            for offset, line in enumerate(lines):
                flat.append((first + offset, first + offset, [line]))
    return flat


def scan() -> dict:
    """Collect every reference and its verdict."""
    writings = {w: 0 for w in WRITINGS}
    explicit = 0
    held = 0
    held_elsewhere = 0
    held_own = 0
    held_borrowed = 0
    held_symbol = 0
    held_picked = 0
    held_rows: list[tuple] = []
    coincident: list[tuple] = []
    ambiguous: list[tuple] = []
    held_attributed = 0
    held_no_holder = 0
    no_anchor: list[tuple] = []
    off_target: list[tuple] = []
    out_of_range: list[tuple] = []
    # How the out-of-range bucket splits: the ones another file happens to
    # hold by line number, and the ones nothing holds at all.  The second
    # group is ALSO in `no_anchor` -- it is not displaced, it is counted
    # twice, because "the owner has no line N" and "nothing carries it" are
    # two different facts about the same reference.
    oor_held = 0
    oor_bare = 0
    mention_lines = 0
    inline_lines = 0
    # THE CENSUS.  Four numbers, all read on every line of docs/ that names a
    # tracked file:
    #   named_lines        lines in docs/ that name a tracked file at all
    #   target_lines       of those, the ones that name a TARGET
    #   target_numbers     the numbers on those lines
    #   unguarded_numbers  the numbers on the lines that name no TARGET --
    #                      the references this checker does NOT grade
    # The last one is a coverage statement, not a count of findings: those
    # references are outside the input set this checker declared, and a reader
    # who does not know that is reading a report about a larger tree than the
    # one the report is about.
    named_lines = 0
    census_target_lines = 0
    target_numbers = 0
    unguarded_numbers = 0
    # The third group: numbers on lines that name NO tracked file at all.
    # These are not references to this tree -- they are ratios, version
    # numbers, counts, line numbers of some other document -- and the
    # checker cannot tell them apart from references without reading them.
    # They are counted so that the coverage sentence accounts for EVERY
    # `:N` in docs/ and not only the ones this checker can act on.
    unnamed_numbers = walked_numbers = 0   # walked = every number; see the cell
    # A number larger than the longest file in the tree cannot be a line number
    # in it.  Measured 2026-11-28 on e58c949: docs/STATUS.md:1011 quotes a JSON
    # body, "expires":1790919002, and the position rule gave that number to a
    # `tools/gate.sh` named 407 characters earlier on the line -- so it entered
    # `out_of_range` as "a line that does not exist in the file it names", true
    # and beside the point: it is not a reference.  The bound is a property of
    # the tree, not a constant: the longest file grew 21503 -> 26140 between
    # 1c6b338 and today.
    _max_lines = 0
    for _rel in sorted(TREE._tracked()):
        if not _rel:
            continue
        try:
            _ls = TREE.lines(_rel)
        except SystemExit:
            # A base tree can list a path the ref does not carry, and `lines`
            # refuses rather than guessing.  The bound must not turn "this ref
            # has one fewer file" into "no number is possible".
            continue
        if _ls and len(_ls) > _max_lines:
            _max_lines = len(_ls)
    impossible_numbers = 0
    impossible_rows: list[tuple] = []
    files: set[str] = set()
    # One identity per reference, in the form a receipt can name: the citing
    # document, the number, and the file the number is attributed to.  Line
    # numbers are deliberately NOT part of it -- a citation that moves down a
    # page is the same address, and a total that fell because a paragraph was
    # rewritten above it would be a false red.
    citations: list[tuple] = []
    # Every file whose lines the scan OPENED, not just the docs it cites from.
    # lines_of() is the only read that can turn a number into "out of range",
    # and that read happens for the citing doc's TARGET file -- which may be a
    # source file no docs/ digest would ever cover.  Collected at the call site
    # rather than inferred from the results: a number that is in range is a
    # read too, and the digest has to cover reads, not findings.
    owners: set[str] = set()

    def _lines(rel: str) -> list[str] | None:
        owners.add(rel)
        return lines_of(rel)

    # The split of a code owner's file into code, strings and comments, one
    # entry per line.  Cached per file: the split walks the whole file, and a
    # document can cite the same source file many times.
    _code_parts_cache: dict[str, list] = {}

    def _code_parts(rel: str) -> list | None:
        if rel not in _code_parts_cache:
            text = TREE.text(rel)
            if text is None or not TREE.tracked(rel):
                _code_parts_cache[rel] = None
            else:
                _code_parts_cache[rel] = c_line_parts(text)
        return _code_parts_cache[rel]

    for rel in docs_markdown():
        text = TREE.text(rel)
        for first, last, lines in paragraphs(text):
            for offset, line in enumerate(lines):
                lineno = first + offset
                mentions = file_mentions(line)
                for _s, _e, token in link_mentions(line, rel):
                    if token not in {t for _a, _b, t in mentions}:
                        mentions = mentions + [(_s, _e, token)]
                # The owner rule takes the LAST mention that ends at or before
                # the number, so the order of this list is the rule.  A link
                # target is a mention like any other and has to be in the
                # order the line puts it in: appended at the end, a link that
                # sits at column 140 would outrank a name at column 219 and
                # would own every number after it.
                mentions.sort()
                _nums_here = [int(_m.group(1)) for _m in NUMBER.finditer(line)
                              if int(_m.group(1)) >= 1]
                # A number larger than the longest file in the tree cannot be a
                # line number in it, so it belongs to this group and to no
                # other -- counted on EVERY line, including the ones that name
                # no file, or the group would mean something different here
                # than the sentence says (measured: 4 on named lines vs 13 in
                # the whole tree, 2026-11-28).
                _big_here = [n for n in _nums_here if n > _max_lines]
                walked_numbers += len(_nums_here)
                impossible_numbers += len(_big_here)
                # Built where the exclusion is APPLIED, not recomputed from the
                # bound afterwards: a cell that re-derives the group would only
                # be checking arithmetic, and would move with the counter.
                for _n in _big_here:
                    impossible_rows.append((rel, lineno, _n))
                if not mentions:
                    # THE THIRD GROUP, counted nowhere else: the lines that
                    # name no tracked file.  It used to be counted in the
                    # `else` below -- the group that DOES name one -- so the
                    # number this report printed third was its second again.
                    unnamed_numbers += len(_nums_here) - len(_big_here)
                    continue
                names_a_target = any(tok in TARGETS for _s, _e, tok in mentions)
                # THE CENSUS.  Every line in docs/ that names a tracked file
                # is counted here, whether or not this checker looks at it,
                # and every number on such a line is counted whether or not
                # it is a reference THIS checker grades.  The counts are what
                # the report's coverage sentence is built from; without them
                # the report can only say how much it looked at, and a checker
                # that measured only its own slice would report "nothing
                # missed" while missing everything outside it.
                named_lines += 1
                if names_a_target:
                    census_target_lines += 1
                    mention_lines += 1
                spans = anchors(line)
                refs_here = 0
                line_refs = []
                for m in NUMBER.finditer(line):
                    number = int(m.group(1))
                    if number < 1:
                        continue
                    if number > _max_lines:
                        # Counted in `impossible_numbers` above; a number that
                        # cannot be a line number is graded by nothing.
                        continue
                    if names_a_target:
                        target_numbers += 1
                    else:
                        unguarded_numbers += 1
                    if not names_a_target:
                        continue
                    owner = None
                    for _start, end, token in mentions:
                        if end <= m.start() + 1:
                            owner = token
                    line_refs.append((m, number, owner))
                # Which files' line N carries a span, for every reference on this
                # line, computed before anything is counted.  Grading a held
                # reference needs to know whether the span that held it also
                # holds a DIFFERENT reference on the same line, and that is not
                # knowable one number at a time.
                holders = {}
                for m, number, _owner in line_refs:
                    # (token, span) pairs, not tokens: "held" is a claim about
                    # a NUMBER, and the evidence for it is a quoted string that
                    # appears on the cited line.  Keeping only the token threw
                    # away the half of the evidence a reader needs to check the
                    # claim, so a hold that came from free text on the line
                    # looked exactly like a hold that came from the file's own
                    # name -- which is the false green this carries away.
                    h = []
                    for _s, _e, token in mentions:
                        target_lines = _lines(token)
                        if target_lines and 1 <= number <= len(target_lines):
                            found = hold_matched(target_lines, number, spans)
                            if found:
                                h.append((token, found[0], found[1]))
                    holders[m.start()] = h
                for m, number, owner in line_refs:
                    refs_here += 1
                    files.add(rel)
                    citations.append((rel, number, owner))
                    writing = classify(line, mentions, m)
                    writings[writing] += 1
                    if writing.startswith("prefix"):
                        explicit += 1
                        # The count and the label are two different pieces of
                        # code -- `classify` decides the writing, the loop above
                        # decides the owner -- and this is the number that says
                        # they still agree.  It is the one that would have caught
                        # the reversed-slice shape: while `line[end:m.start()]`
                        # stood in for "the name ends where the number starts",
                        # every number with a target name to its RIGHT was
                        # counted here, and 416 of the 788 had an owner that is
                        # not a target at all.  No other count moved for that.
                        if owner not in TARGETS:
                            off_target.append((rel, lineno, number, owner))
                    hits = holders[m.start()]
                    # The number does not exist in the file it names.  It must
                    # not be counted as held: the lookup that fills `hits` can
                    # only collect a file whose line N exists, and the owner's
                    # line N does not, so an out-of-range number lands in the
                    # "held elsewhere" bucket BY CONSTRUCTION, never by
                    # evidence, and no reading of this file could tell the
                    # difference.  Measured on 89ec77a: 26 of them, all in that
                    # bucket.  docs/BOARD.md:64's `:1569` against CMakeLists.txt
                    # (1533 lines) is one.
                    #
                    # It displaces `held` ONLY: a number whose owner's file
                    # has no line N must not be counted as held, because the
                    # lookup that fills `hits` can only collect a file whose
                    # line N exists, so any hold of it is a coincidence of line
                    # numbers and never evidence about the cited line.  It DOES
                    # stay in `no_anchor` when nothing holds it -- "nothing named
                    # on the line carries it" is a second, independent fact, and
                    # the unanchored ratchet must keep seeing it.
                    #
                    # THE QUESTION IS ABOUT THE OWNER, NOT ABOUT THE HOLDERS.
                    # The rule used to be `if hits and owner_lines and number >
                    # len(owner_lines)`, so the bucket recorded a reference only
                    # when some OTHER file's line N happened to carry a span.
                    # The half that nothing holds was never counted here; the
                    # report printed the literal "<out of range>" in its `cited`
                    # column instead, so the number and the report disagreed
                    # about the same fact and the number was the smaller one.
                    # Measured on 395d1a60: the bucket reported 18, and 40
                    # references name a line their owner does not have (18 held
                    # by another file, 22 held by nothing).  On 1c6b338: 27
                    # reported, 53 true, because it has 26 past-end rows with no
                    # holder.  The gap is not new; it is what the rule always
                    # did.  A reference with no owner at all is NOT out of
                    # range: there is no file to be past the end of.
                    owner_lines = _lines(owner) if owner else None
                    _past_end = bool(owner_lines and number > len(owner_lines))
                    # The cited FILE cannot be told apart: two of the files
                    # this line names carry the same quoted text on line N.
                    #
                    # The owner is not part of this count, and that is the
                    # point.  A count of "the holder is not the owner" would
                    # go to zero the moment the owner rule were rewritten to
                    # be "the file that holds it", and a pin that cannot fail
                    # measures the rule rather than the tree.  This one says
                    # only that the content does not choose between the
                    # files, so no rewriting of the owner rule can silence
                    # it.
                    #
                    # It is counted for every reference with a hold, including
                    # the ones the owner rule sends to `out_of_range`: an
                    # out-of-range reference is ambiguous exactly as much as
                    # a held one, and the reason it is out of range is often
                    # that the owner rule named the wrong file.  Measured on
                    # 9095b2ce: docs/BOARD.md line 64 cites :241, the owner
                    # rule names a 160-line document, and two of the files
                    # the line names carry the text on line 241.
                    _holders_here = sorted(
                        {token for token, _s, _m in hits}
                    )
                    if len(_holders_here) >= 2:
                        ambiguous.append(
                            (rel, lineno, number, _holders_here)
                        )
                    if _past_end:
                        # EVERY reference whose owner's file has no line N,
                        # whether or not something else holds it.  A row that
                        # is also held by another file is still out of range:
                        # the owner's line N does not exist, and the holder is
                        # a coincidence of line numbers.
                        out_of_range.append(
                            (rel, lineno, number, owner, len(owner_lines))
                        )
                        if hits:
                            oor_held += 1
                        else:
                            oor_bare += 1
                    if hits and not _past_end:
                        held += 1
                        # `held_elsewhere` is the same fact the coincidence
                        # count measures, and it is counted AFTER the holder
                        # is chosen (below), so the two agree by
                        # construction.  It used to ask whether the owner was
                        # among `hits` -- every file whose line N carries a
                        # span -- which is a different question from the one
                        # the report answers (see the note at the coincidence
                        # rule).
                        # Three grades of "held", because they are not the same
                        # evidence, and only the first one is what a reader
                        # assumes when the report says a number is held:
                        #   own       the holding span is the owner's own name
                        #   borrowed  the holding span is a TARGET name written
                        #             on this line -- what the other references
                        #             on the line anchor with
                        #   picked    the holding span is neither: free text on
                        #             the line that happens to read as a path
                        # The proxy for "borrowed" is "is a TARGET mention on
                        # this line".  The exact question -- is this span
                        # another reference's anchor -- needs the span-to-
                        # reference pairing this checker deliberately does not
                        # do, and a lexical stand-in for it would be a new kind
                        # of false green.  Measured on 89ec77a: 4 of 585 are
                        # `own`.
                        holder_spans = [s for _token, s, _m in hits]
                        owner_text = None
                        for start, _e, token in mentions:
                            if token == owner:
                                owner_text = line[start:_e].rstrip(".").strip()

                        def _grade(spans: list[str]) -> str:
                            if owner_text and owner_text in spans:
                                return "own"
                            if any(
                                token in TARGETS
                                and line[start:_e].rstrip(".").strip() in spans
                                for start, _e, token in mentions
                            ):
                                return "borrowed"
                            return "picked up"

                        grade = _grade(holder_spans)
                        # The grade and the holder are reported side by side, so
                        # they have to be the same piece of evidence.  The grade
                        # used to be computed over EVERY holder's span while the
                        # report named the FIRST one, and those two can
                        # disagree: a reference reported as `own` whose named
                        # holder carries `FAIL_` -- the owner's own name is not
                        # in `FAIL_`, so that holder does not support `own`.
                        # Measured on 9048cbb9: 27 of 640 held references had a
                        # grade their own reported holder did not support, and
                        # every one of the 27 had a holder that did support it.
                        # So the holder is chosen to support the grade, and when
                        # no single holder can, the grade follows the holder
                        # that is reported -- a report that cannot name its
                        # evidence is worse than one that names weaker evidence.
                        _supporting = [
                            h for h in hits if _grade([h[1]]) == grade
                        ]
                        if _supporting:
                            holder_pair = _supporting[0]
                        else:
                            holder_pair = hits[0]
                            grade = _grade([holder_pair[1]])
                        # THE OWNER FIRST.  The holder is chosen from the
                        # files whose line N carries a matching span, and the
                        # first of them is whatever the citing line mentions
                        # first -- which is often not the file the number
                        # points at.  The owner's own line N is the ONE line
                        # that can say something about the number, so when the
                        # owner holds it, the report names the owner.
                        #
                        # It used to name the owner only by luck of the order,
                        # and the luck was not the report's: the coincidence
                        # count asked whether the owner was among the holders
                        # (ALL of them) while the report named ONE, so the two
                        # could disagree, and 47 of the 618 held rows did.
                        # Eleven were `symbol` rows -- the symbol channel
                        # names the owner as the holder by construction, so
                        # each of them was reported as "held by the owner" and
                        # counted as a coincidence at the same time.
                        #
                        # Measured on 034b5115: 20 rows name the owner after
                        # this change, and the count of rows the report says
                        # are held by another file falls from 229 to 209 --
                        # no row is newly coincidental, because in those 20
                        # rows the owner's line N was carrying the evidence
                        # all along and the report was pointing at a
                        # bystander.
                        #
                        # The owner is preferred only when its span supports
                        # the grade that is being reported.  Preferring it
                        # unconditionally would move 11 rows between grades
                        # (borrowed down to picked up, and two up to symbol),
                        # and a grade is a claim about the evidence, so it
                        # must not change because the report started looking
                        # somewhere else.
                        _own_hits = [h for h in hits if h[0] == owner]
                        if _own_hits:
                            _own_supporting = [
                                h for h in _own_hits
                                if _grade([h[1]]) == grade
                            ]
                            if _own_supporting:
                                holder_pair = _own_supporting[0]
                        # `own` says the owner's OWN name is the evidence.  The
                        # name is on the cited line of the file the number
                        # points into -- not on the same-numbered line of some
                        # other file that happens to mention it.  Those two are
                        # the same kind of accident that `picked up` is, and
                        # the grade did not say so.  Measured on fca60a25: 48 of
                        # the 57 `own` references were held by a file that is
                        # not the owner at all -- docs/BOARD.md holding a
                        # citation of tools/gate.sh, because line 54 of that
                        # table mentions `tools/gate.sh`; and 42 of those 48
                        # had NO holder in the owner file at all, so nothing
                        # about the cited line was being checked.  A citation
                        # whose owner is a source file can be forged this way:
                        # write the owner's name on line N of any document.
                        if grade == "own" and holder_pair[0] != owner:
                            grade = "picked up"
                            _supporting = [
                                h for h in hits if _grade([h[1]]) == grade
                            ]
                            holder_pair = (
                                _supporting[0] if _supporting else hits[0]
                            )
                        # A code owner has no backticks, so no span can reach
                        # its line and the `own` grade is unreachable there --
                        # which left every citation of a C file graded as free
                        # text, even when the cited line named the very symbol
                        # the citing line was about.  A shared identifier is
                        # that evidence, and it is a fourth grade rather than
                        # a redefinition of `own`: it says the two lines talk
                        # about the same symbol, which `own` does not say.
                        #
                        # The identifier has to be a NAME in the cited line --
                        # in its code, or a whole string literal, which is how
                        # C spells a builtin name.  A comment is prose about
                        # the code, and a fragment of a longer string is a
                        # fragment.  The rule that was here before took the
                        # identifiers of the cited line wherever they were,
                        # so 19 of the 87 rows it produced on ced9059b were
                        # evidence the cited line never gave: 16 named a word
                        # that is only in a comment, 3 named a fragment of a
                        # longer string (two header names out of `#include`,
                        # one out of a literal holding a C signature).
                        if grade == "picked up" and is_code_owner(owner):
                            _owner_parts = _code_parts(owner)
                            if (
                                _owner_parts
                                and 1 <= number <= len(_owner_parts)
                            ):
                                _syms = symbol_evidence(
                                    line, _owner_parts[number - 1]
                                )
                                if _syms:
                                    grade = "symbol"
                                    holder_pair = (
                                        owner,
                                        _syms[0],
                                        number,
                                    )
                        if grade == "own":
                            held_own += 1
                        elif grade == "borrowed":
                            held_borrowed += 1
                        elif grade == "symbol":
                            held_symbol += 1
                        else:
                            held_picked += 1
                        holder_file, holder_span, matched = holder_pair
                        # A hold by a file that is NOT the owner is a
                        # coincidence: the cited line was never checked.
                        # `owner` is the file the number points at, and the
                        # only file whose line N can say anything about that
                        # number is that one.  A quoted string that occurs on
                        # line N of some OTHER file the citing line happens to
                        # name -- and the coincidence is easy to make, because
                        # the citing line of a citation usually names several
                        # files at once -- proves that the string is on that
                        # line, and nothing about the cited one.
                        #
                        # This is the same fact `held_elsewhere` counts, and
                        # it is worth saying that the checker already knew it
                        # and reported it -- in a sentence nobody had to act
                        # on.  A number in a report is not a rule.
                        #
                        # WHICH HOLDER.  The rule used to ask whether the
                        # owner is among `hits` -- every file whose line N
                        # carries a matching span -- while the report names
                        # exactly ONE holder.  Those are two different facts,
                        # and the checker could contradict itself: a row the
                        # report says is held by the owner was still counted
                        # as a coincidence, and a row the report says is held
                        # by another file was not.  Measured on 034b5115: 47 of
                        # the 618 held rows disagreed with themselves.  Eleven
                        # were `symbol` rows -- the symbol channel names the
                        # OWNER as the holder by construction, so every one of
                        # them was reported as "held by the owner" and counted
                        # as a coincidence at the same time.  Thirty-six were
                        # the other way: the owner held the span but the
                        # REPORT named a different holder, because the holder
                        # is chosen to support the grade and several files
                        # support it.
                        #
                        # The rule now asks the question the report
                        # answers: is the file the report NAMES as the holder
                        # the owner?  The two can no longer disagree, because
                        # they are the same fact read twice.
                        #
                        # And the holder is chosen to make that question
                        # worth asking: the owner's own line N is the ONE
                        # line that can say anything about the number, so
                        # when the owner holds the span, the report names the
                        # owner (see the holder choice above).
                        #
                        # Measured on 034b5115: 235 of the 618 held
                        # references are coincidental this way, and 209 of them
                        # are reported as being held by another file -- the
                        # two numbers are the same set, read once as a count
                        # and once as a report.  Before this change they were
                        # 233 and 229, and they did not agree: 198 rows were
                        # reported as held by another file and counted as
                        # coincidences, and 11 rows were reported as held by
                        # the owner and counted as coincidences too.
                        #
                        # The count has been flat in a 232-239 band across the
                        # last 340 commits of this branch, so it is a standing
                        # debt rather than a growing one, and it is repayable:
                        # 231 of the 235 name a line the owner file actually
                        # has, so a correction on either side can turn the
                        # coincidence into a real anchor.
                        if holder_file != owner:
                            coincident.append((rel, lineno, number, owner))
                            held_elsewhere += 1
                        _holding_lines = _lines(holder_file)
                        _holding_kind = (
                            holding_kind(_holding_lines[matched - 1])
                            if _holding_lines and matched <= len(_holding_lines)
                            else "unknown"
                        )
                        if holder_span:
                            held_attributed += 1
                        else:
                            held_no_holder += 1
                        held_rows.append(
                            (rel, lineno, number, owner, grade,
                             (holder_file, holder_span, matched, _holding_kind))
                        )
                    elif not hits:
                        # The report says which file the number points at, so it
                        # has to use the position rule the owner already uses:
                        # the last tracked name ENDING at or before the number.
                        # The old fallback took the first TARGET mention in the
                        # list no matter where it sat, so a name to the RIGHT of
                        # the number was printed as its owner.  Measured on
                        # 1c6b338: 302 no-anchor rows printed a label whose name
                        # sits to the right of the number, and 429 printed a
                        # label that is not the number's owner at all.  No count
                        # moved for that one, which is why it survived -- it
                        # reads like a reading.
                        target = owner if owner else "<no tracked file named before this number>"
                        if not owner:
                            cited = "<no tracked file named before this number>"
                        else:
                            target_lines = _lines(owner)
                            cited = (
                                target_lines[number - 1].strip()
                                if target_lines and 1 <= number <= len(target_lines)
                                else "<out of range>"
                            )
                        no_anchor.append(
                            (rel, lineno, first, last, number, target, cited[:64])
                        )
                if refs_here:
                    inline_lines += 1

    # The input set's fingerprint: every file whose text this reading came
    # from, in name order, each as (name, sha256 of its lines).  A reading line
    # names its tree and its worktree state, and those say WHERE it was taken;
    # they do not say WHAT was read.  Two trees can carry the same docs/ while
    # the files being cited changed, and then the two readings differ with no
    # visible cause -- this is the half of the identity the tree sha cannot hold.
    #
    # It covers files AND owners, and the owners half is not optional: the scan
    # grades a number by opening the file it names, and that read is what turns
    # a citation into 'out of range' and takes it out of the held/unanchored
    # counts entirely.  Measured on 71b3d61: truncating src/vm/vm.h 450 -> 100
    # lines left explicit 185 and unanchored 571 untouched while out of range
    # moved 23 -> 27 -- four citations re-graded, and a docs-only digest could
    # not have said so.  Both halves are read through TREE.lines so that the
    # digest and the grading read the same text.
    _fingerprint = hashlib.sha256()
    for _name in sorted(files | owners):
        _body = TREE.lines(_name)
        _fingerprint.update(_name.encode())
        _fingerprint.update(
            hashlib.sha256(
                "\n".join(_body).encode() if _body is not None else b"<absent>"
            ).digest()
        )
    # ... and the files those lines cite, because a reading moves when either
    # side moves: the citing text can stay byte-identical while the cited file
    # grows, and that is how the counts changed on this very branch.
    for _name in sorted(TARGETS):
        _fingerprint.update(_name.encode())
        _fingerprint.update(hashlib.sha256(TREE.text(_name).encode()).digest())
    return {
        "writings": writings, "explicit": explicit, "held": held,
        "input_set_sha": _fingerprint.hexdigest(),
        "input_set_n": len(files | owners),
        "input_set_citing": len(files),
        "input_set_owners": len(owners),
        "input_set_docs": len(TREE.docs()),
        "held_elsewhere": held_elsewhere, "no_anchor": no_anchor,
        "off_target": off_target, "out_of_range": out_of_range,
        "oor_held": oor_held, "oor_bare": oor_bare,
        "held_own": held_own, "held_borrowed": held_borrowed,
        "held_symbol": held_symbol,
        "held_attributed": held_attributed, "held_no_holder": held_no_holder,
        "held_picked": held_picked, "held_rows": held_rows,
        "coincident": coincident,
        "ambiguous": ambiguous,
        "mention_lines": mention_lines, "inline_lines": inline_lines,
        "named_lines": named_lines, "target_lines": census_target_lines,
        "target_numbers": target_numbers,
        "unguarded_numbers": unguarded_numbers,
        "unnamed_numbers": unnamed_numbers, "walked_numbers": walked_numbers,
        "impossible_numbers": impossible_numbers, "max_lines": _max_lines,
        "impossible_rows": impossible_rows,
        "files": files, "citations": citations,
    }


def base_scan(base: str | None = None) -> tuple[dict, int]:
    """The same reading on the base tree, and how far behind HEAD it is.

    The base must be an ancestor of HEAD, or the delta compares two trees that
    are not on one line -- and a delta that can be taken against anything is a
    number with no subject.  A base that cannot be resolved is refused, not
    guessed: exit 2, the same answer gate.sh gives for a stage no rule reaches,
    because both are "this question cannot be answered as posed".

    `base` names the tree to read.  It defaults to EXP_LINE_REFS_BASE; the
    coincidence pin measures against a base of its own, because a base 2430
    commits back measures a debt that this branch has already paid and would
    leave 118 coincidences of headroom.
    """
    global TREE
    base = base or EXP_LINE_REFS_BASE
    # Two different refusals were one sentence until now.  "There is no
    # repository here" and "the base is not behind HEAD" are not the same fact,
    # and the second one was also the text for a worktree registration pruned
    # out from under the checkout (tools/stream.sh:135) -- three causes, one
    # paragraph, and the reader had to guess which.  Split, so each refusal
    # names its own cause.
    if subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--git-dir"],
        capture_output=True,
    ).returncode != 0:
        _verdict_unmeasured()
        print(
            f"check_line_refs: not a git repository at {REPO_ROOT}; there is no "
            "history to take a base from.\n"
            "check_line_refs: refusing to report a delta with no base.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if subprocess.run(
        ["git", "-C", str(REPO_ROOT), "merge-base", "--is-ancestor",
         base, "HEAD"],
        capture_output=True,
    ).returncode != 0:
        _verdict_unmeasured()
        print(
            f"check_line_refs: base {base} is not an ancestor of "
            "HEAD.\n"
            "check_line_refs: the pins are deltas against that tree; a base that "
            "is not behind this one makes the delta a comparison between two "
            "trees that are not on one line.\n"
            "check_line_refs: refusing to report a delta with no base.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    saved = TREE
    TREE = Tree(base)
    try:
        r = scan()
    finally:
        TREE = saved
    behind = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-list", "--count",
         f"{base}..HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return r, int(behind)


def write_citations_pin() -> int:
    """Pin the citation count of the COMMITTED tree, and refuse to pin a dirty one.

    The pin's subject is a tree, so a pin taken over uncommitted edits would
    name a tree that does not exist and a count that no other reader can
    reproduce -- the same mistake as a pin newer than HEAD.
    """
    head = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8",
    )
    if head.returncode != 0:
        print(
            "check_line_refs: REFUSED|--write-citations-pin needs a git HEAD; "
            "the pin names a tree, and there is none here",
            file=sys.stderr,
        )
        return 2
    # TRACKED changes only (-uno).  The number this pin records is read from
    # `git ls-files` (TREE._tracked), so an untracked path is not an input and
    # cannot move the count; refusing on one refuses on a file the number never
    # read.  Measured 2026-12-01: with one untracked directory at the root and
    # every tracked file matching HEAD, this refused, and the count it would
    # have written (1201) was the count the committed tree has.
    dirty = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "-uno", "-z"],
        capture_output=True,
    ).stdout
    if dirty:
        print(
            "check_line_refs: REFUSED|a tracked file differs from HEAD; a pin "
            "taken here would name a tree that no commit contains. Commit first.",
            file=sys.stderr,
        )
        return 2
    r = scan()
    rows = sorted(citation_id(*row) for row in r["citations"])
    body = {
        "tree": head.stdout.strip(),
        "citations": len(rows),
        "scope": CITATIONS_SCOPE,
        "writing": list(WRITINGS),
        "rows": rows,
    }
    CITATIONS_PIN.write_text(
        json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        f"CITATIONS|pin|tree={head.stdout.strip()[:7]}|citations={len(rows)}"
        f"|docs={len(r['files'])}|scope={CITATIONS_SCOPE}"
    )
    return 0


def git_out(*argv: str) -> "tuple[int, str]":
    """Run git in this repository and give back (returncode, stdout stripped)."""
    _p = subprocess.run(
        ["git", "-C", str(REPO_ROOT), *argv],
        capture_output=True, text=True, encoding="utf-8",
    )
    return _p.returncode, (_p.stdout or "").strip()


def committed_pin_tree() -> str:
    """The tree the pin names in HEAD, so a red line can say what was replaced.

    A failure sentence about a pin must stand on its own: a reader looking at
    one line has no copy of the pin it used to be, so the number that was
    replaced has to be printed next to the number that replaced it.
    """
    _rc, body = git_out("show", "HEAD:" + str(CITATIONS_PIN.relative_to(REPO_ROOT)))
    try:
        return str((json.loads(body) or {}).get("tree") or "")
    except (ValueError, AttributeError):
        return ""


def pin_tree_problem(value) -> "tuple[str, str]":
    """(cause, sentence) for a pin's tree field; ("", "") when it resolves.

    `rev-parse <sha>^{tree}` and `cat-file -e <sha>^{tree}` answer rc=1 for
    both a sha this repository never had and an object that exists and is not
    a tree, so neither of them can tell the two failures apart.  Asking for
    the object's type first (`cat-file -t`) separates them: empty output and
    rc=1 means no such object; `blob` means the object is real and the pin
    points at something that carries no docs tree.  Only the first form is
    "the pin is a number about nothing"; the second is a pin about a leaf.
    """
    want = str(value or "").strip()
    if not want:
        return (
            "citations-pin-tree-absent",
            "the pin names no tree at all, so the count it holds is a number "
            "about no tree and no reading here can be compared to it. Run "
            "--write-citations-pin on a committed tree.",
        )
    _rc, kind = git_out("cat-file", "-t", want)
    if _rc != 0 or not kind:
        return (
            "citations-pin-tree-unreachable",
            f"tree-unresolved={want[:7]}: the pin names {want!r} and this "
            "repository has no such object, so the count it holds is a number "
            "about no tree. Run --write-citations-pin on a committed tree.",
        )
    if kind in ("commit", "tree"):
        return "", ""
    return (
        "citations-pin-object-not-a-tree",
        f"tree-unresolved={want[:7]}: the pin names {want!r} and that object "
        f"exists but is a {kind}, which carries no docs tree, so the count it "
        "holds is a number about no tree rather than a number about an older "
        "one. Run --write-citations-pin on a committed tree.",
    )


def self_check() -> int:
    """The pin-tree verdicts have to be able to say no; this proves they do."""
    fails: "list[str]" = []
    checks = 0

    def expect(label: str, got, want) -> None:
        nonlocal checks
        checks += 1
        ok = got == want if not callable(want) else bool(want(got))
        if not ok:
            fails.append(f"{label}: want {want} got {got!r}")

    _rc, head = git_out("rev-parse", "HEAD")
    expect("a commit this repository has is no problem",
           pin_tree_problem(head)[1], "")
    expect("a sha this repository never had is a problem",
           pin_tree_problem("deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")[1],
           lambda s: s.startswith("tree-unresolved=deadbee") and "no such object" in s)
    # HEAD's own blob, not `git hash-object` of the working file: the latter
    # answers with an object the repository may not hold yet (dirty tree), so the
    # cell would have asserted "no such object" instead of "is a blob" -- a
    # reading that depends on whether someone had edited CMakeLists.txt.
    _rc, blob = git_out("rev-parse", "HEAD:CMakeLists.txt")
    expect("an object that exists but is not a tree is its own problem",
           pin_tree_problem(blob)[1],
           lambda s: s.startswith("tree-unresolved=") and "is a blob" in s)
    expect("a pin with no tree field is a problem of its own",
           pin_tree_problem("")[0], "citations-pin-tree-absent")
    # The ceiling, asserted here so that raising it SILENTLY fails before the
    # pin does.  The sequence was 12 -> 4 -> 2 -> 1 -> 0, a series of
    # repayments, and it read 0 until the base moved.
    #
    # 0 -> 3 in the commit that moved EXP_LINE_REFS_BASE from main's 1c6b338
    # (2744 commits behind) to origin/main's 26489efa (465 behind).  The
    # reading went 564 -> 563 under the base while this tree's count stayed
    # 566, so the delta became +3 with nothing on the citing side changing --
    # and a stashed tree (pure HEAD) reads +3 against the new base too, which
    # is the proof that the three are inherited debt, not this branch's work.
    #
    # A ceiling of 0 with a reading of +3 is a gate that is red the day it
    # lands.  So the number moved WITH the base, in one commit, with this
    # argument next to it -- which is what the case below is for, and it fired
    # exactly as designed when the raise landed without it.
    expect("the unanchored ceiling is the value the base move recorded, 3",
           EXP_LINE_REFS_UNANCHORED_DELTA_MAX, 3)
    # Re-taken to 14 here, in the same commit that raised the ceiling above
    # and for the same reason: the commit registering the five self-checks
    # nothing ran wrote two true prefix-form references (CMakeLists.txt:1673,
    # tools/gate.sh:155) and left the reading at +14, and the ceiling now
    # carries that debt instead of hiding it.  This case exists so that raising
    # the number SILENTLY -- without an argument written next to it -- fails
    # the self-test first; the number below is that argument, not a memory of it.
    #
    # Re-taken to 15 here, in the same commit that raised the ceiling above:
    # the commit that lets the configure write its own CMakeLists hash wrote
    # ONE true prefix-form reference (the configure call in the gate script)
    # and left the reading at +15.  The number below is that argument, not a
    # memory of it -- the same rule as the re-taking above it: the ceiling may
    # move, but only in a commit that says why, and the reason is written HERE
    # as well as beside the constant, so that the self-test is the place where
    # a silent move would have to survive.
    # 15 -> 3 in the same base move.  The explicit COUNT did not change at all
    # (188 before and after); the base's own count did (173 -> 185), so the
    # delta is what shrank.  A delta pin that moves when the count does not is
    # reporting the base's age -- which is the reading this pin is for, and the
    # reason its docstring prints "is N commit(s) behind HEAD" beside it.
    expect("the explicit delta is the equation the base move recorded, +3",
           EXP_LINE_REFS_DELTA, 3)
    for name in fails:
        print(f"FAIL -- {name}")
    if fails:
        print(f"check_line_refs self-check: FAIL -- {len(fails)} of {checks} checks failed")
        return 1
    if checks == 0:
        # A suite that ran no controls has not earned PASS by arithmetic: the
        # count is what a frozen or emptied copy would still print, so the
        # verdict is refused here rather than printed as green.
        print("check_line_refs self-check: FAIL -- 0 of 0 checks ran, "
              "and the verdict would still have been printed")
        return 1
    print(f"check_line_refs self-check: ok ({checks} checks)")
    return 0


def main() -> int:
    args = sys.argv[1:]
    report = "--report" in args
    strict = "--strict" in args
    holds_trace = "--holds" in args
    why = "--why" in args
    if "--write-citations-pin" in args:
        return write_citations_pin()
    if "--self-check" in args:
        return self_check()
    base, behind = base_scan()
    r = scan()
    if why:
        # A pin that reds on a count without naming the row tells the reader
        # that something moved and nothing about what.  Printed before the
        # verdicts on purpose: on a red run the verdict line comes early and
        # the rows are what the reader came for.
        #
        # Only the references that are NOT already unanchored on the base tree
        # are printed: 566 rows of "nothing holds this" is the whole corpus,
        # and a reader who is here because the delta moved needs the rows the
        # delta is made of, not every row the pin has ever seen.
        _base_rows = {(b[0], b[4], b[5]) for b in base["no_anchor"]}
        _new = [x for x in r["no_anchor"] if (x[0], x[4], x[5]) not in _base_rows]
        for rel, lineno, _first, _last, number, target, cited in _new:
            print(f"UNANCHORED|{rel}:{lineno} -> {target}:{number} | {cited}")
        print(f"WHY|printed={len(_new)}|unanchored-total={len(r['no_anchor'])}"
              f"|basis=not-on-base-tree|base={EXP_LINE_REFS_BASE}")
    r["holds_trace"] = holds_trace

    print(
        f"check_line_refs: {r['mention_lines']} line(s) in docs/ name a target; "
        f"{r['inline_lines']} of them carry an inline number -- that is the "
        f"input set ({len(r['files'])} file(s))."
    )
    # THE COVERAGE SENTENCE.  The line above says what the input set IS.  It
    # does not say what is outside it, and the number of references outside it
    # is the number a reader needs in order to weigh every other number in
    # this report.  A report that prints its own denominator and calls it the
    # input set is a report about a smaller tree than the tree it names.
    print(
        f"check_line_refs: coverage -- {r['named_lines']} line(s) in docs/ name "
        f"a tracked file; {r['target_lines']} name a target and carry "
        f"{r['target_numbers']} number(s), which is the set this checker "
        f"grades.  {r['unguarded_numbers']} number(s) sit on the other lines "
        f"and are NOT graded here: this checker reads the references to its "
        f"targets, not every reference in docs/.  {r['unnamed_numbers']} more "
        f"number(s) sit on lines that name no tracked file at all, and are "
        f"not references to this tree.  {r['impossible_numbers']} number(s) "
        f"exceed the longest file in the tree ({r['max_lines']} line(s)), so "
        f"no file in it could have that line: they are counted and never "
        f"graded, because a JSON value or an epoch is not an address."
    )
    print(
        "check_line_refs: writings -- "
        + ", ".join(f"{w} {r['writings'][w]}" for w in WRITINGS)
        + f"; explicit form {r['explicit']}."
    )
    print(
        f"check_line_refs: {r['held']} reference(s) held by the quoted text on "
        f"their own line ({r['held_elsewhere']} of those hold it in another "
        f"file the line names), {len(r['no_anchor'])} with no anchor in any "
        f"file their line names."
    )

    # Every cell this run measured, failing or not.  A red carries the
    # assertion's identity (cause=) and the preconditions it needed
    # (requires=): an independent cause is a failing cell whose every
    # precondition held, and a failing cell whose precondition did not hold is
    # consequential -- it is that earlier cause seen a second time.  Counting
    # distinct cause= labels instead prints six where the answer is one
    # (docs/AUDIT.md 1.387): one violated precondition makes six assertions red,
    # and five of those are consequences rather than causes.
    cells: list[dict] = []

    def cell(cause: str, requires: list, failed: str | None) -> None:
        cells.append({"cause": cause, "requires": requires, "failed": failed})

    inputs_ok = bool(r["files"])
    needs_inputs = [("input set non-empty", inputs_ok)]
    cell(
        "input-set-empty",
        [],
        None
        if inputs_ok
        else "the input set is empty -- the sweep found nothing to check, which "
        "is a failure and not a pass",
    )
    for w in WRITINGS:
        cell(
            f"writing-missing:{w}",
            needs_inputs,
            None
            if r["writings"][w]
            else f"no reference is written in the {w} form any more; a checker "
            f"that has quietly become a prefix scan reports that nothing "
            f"was missed while missing the shape it exists to find",
        )
    # A held reference whose holder the checker cannot name is a number nobody
    # is keeping, reported as kept.  The count it lives in is the one readers
    # quote, so this is checked before any delta: a hold that cannot answer
    # "who holds it" is not evidence, it is a coincidence that has not expired
    # yet.
    # distance is 0 today because the hold rule is "the span appears on the
    # cited line"; the matched line IS the cited line.  It is an identity
    # field, not a reading: it names which rule ran.  A rule widened to "a
    # span within N lines" would hold references that today are reported as
    # unreachable -- the false green this checker exists to refuse -- and the
    # only row that would look different is a field nobody reads.  So a
    # widened rule must say so in the row itself, and a distance with a shape
    # word instead of a reach word is red.
    _reaching = [
        row
        for row in r["held_rows"]
        if row[5][2] is not None
        and abs(row[2] - row[5][2]) != 0
        and row[5][3] not in WIDENED_HOLD_KINDS
    ]
    cell(
        "distance-without-a-widened-kind",
        needs_inputs,
        None
        if not _reaching
        else f"{len(_reaching)} reference(s) are held at a distance from the "
        f"line they point at while their kind is {_reaching[0][5][3]!r}, not "
        f"one of {WIDENED_HOLD_KINDS}: {_reaching[0][0]}:{_reaching[0][1]} -> "
        f"{_reaching[0][3] or '<none>'}:{_reaching[0][2]} reads as "
        f"{_reaching[0][5][3]!r} at {abs(_reaching[0][2] - _reaching[0][5][2])} "
        "line(s). A rule that reached past the cited line must say it reached.",
    )
    # An identity needs no base and no pin; a pinned delta would be re-taken on
    # every docs/ edit and describe only the tree it was re-taken on.
    _census_sum = sum(r[k] for k in ("target_numbers", "unguarded_numbers",
                                     "unnamed_numbers", "impossible_numbers"))
    # The out-of-range bucket printed and never asserted for four rounds.
    # What it must satisfy does not need a pin, because the rule is checkable
    # against the rows themselves: a row says the owner's file has `size`
    # lines and the cited number is `number`, so every row must have
    # `number > size`.  A pinned count would have to be re-taken on every
    # docs/ edit (the same argument the census cell makes); the rule holds on
    # every tree.  Measured 2026-11-28: changing `>` to `>=` in the rule moved
    # this bucket 40 -> 48 and left VERDICT|assertions=0 -- the pins and every
    # cell stayed green while the bucket was wrong, which is the exact
    # mutation 10.282 named as unfixed.
    _oor_bad = [x for x in r["out_of_range"] if not x[2] > x[4]]
    # The four grade counters are printed on every run and were compared by
    # nothing: their sum is `held`, which other cells cover, so a grade moving
    # between two of them is invisible.  Measured 2026-11-28: deleting the
    # `symbol` branch took that grade 68 -> 0 and moved `picked up` 476 -> 544
    # with VERDICT|assertions=0 and no cell red.  Two identities, neither
    # needing a pin: the four must sum to `held`, and each must equal the rows
    # it counts.  The second is the one that matters -- it binds the counter to
    # the evidence the report prints, so a counter can be wrong only if the
    # rows are wrong the same way.
    _grade_rows = {
        g: len([x for x in r["held_rows"] if x[4] == g]) for g in GRADES
    }
    _grade_counts = {
        "own": r["held_own"], "borrowed": r["held_borrowed"],
        "symbol": r["held_symbol"], "picked up": r["held_picked"],
    }
    _grade_sum = sum(_grade_counts.values())
    # The bound the impossible-number group rests on is a property of the tree,
    # so it is measured rather than assumed: a scan that read no file at all
    # would compute 0 and file every number as impossible.
    cell(
        "impossible-bound-unmeasured",
        needs_inputs,
        None if r["max_lines"] > 0 else
        "the longest-file bound is 0, so every number was filed as impossible "
        "to be a line number; the bound was not measured",
    )
    # The impossible-number group is a RULE, not a count. The count cannot be
    # pinned -- measured 2026-11-28, the section describing it adds rows to it
    # (13 on 4b5065fc, 22 with the section, 24 with its correction table) -- so
    # the cell re-derives the group from the rows the scan published and
    # compares.  A counter that drifted from its own input would red here, and
    # a future edit that stopped excluding such a number would move both sides
    # at once; that is why `impossible_rows` is built where the exclusion is
    # applied, not recomputed from the bound afterwards.
    _recount = len(r["impossible_rows"])
    cell(
        "impossible-group-contradicts-its-rule",
        needs_inputs,
        None if r["impossible_numbers"] == _recount else
        f"{r['impossible_numbers']} number(s) were filed as too large to be a "
        f"line number, but the rows that were set aside number {_recount}; the "
        "counter and the evidence disagree",
    )
    _oor_over = [x for x in r["out_of_range"] if x[2] > r["max_lines"]]
    cell(
        "out-of-range-holds-a-number-no-file-could-have",
        needs_inputs,
        None if not _oor_over else
        f"{len(_oor_over)} row(s) in the out-of-range bucket cite a number "
        f"larger than the longest file in the tree ({r['max_lines']}): "
        f"{_oor_over[0][0]} cites :{_oor_over[0][2]} of {_oor_over[0][3]}. "
        "Such a number is not an address; it is a JSON value or an epoch, and "
        "the position rule attributed it to a filename earlier on the line",
    )
    cell(
        "grade-sum-broken",
        needs_inputs,
        None if _grade_sum == r["held"] else
        f"the four grade counters sum to {_grade_sum} ({_grade_counts}) but "
        f"`held` says {r['held']}; a grade moved between two buckets or a "
        "reference is held and ungraded",
    )
    _grade_drift = sorted(
        g for g in GRADES if _grade_counts.get(g, 0) != _grade_rows[g]
    )
    cell(
        "grade-counter-drift",
        needs_inputs,
        None if not _grade_drift else
        f"the grade counter and the rows it counts disagree for "
        + ", ".join(
            f"{g!r} ({_grade_counts.get(g, 0)} counted vs {_grade_rows[g]} rows)"
            for g in _grade_drift
        )
        + "; the report prints both, so one of them is not the evidence it "
        "claims to be",
    )
    cell(
        "out-of-range-rule-broken",
        needs_inputs,
        None if not _oor_bad else
        f"{len(_oor_bad)} row(s) in the out-of-range bucket do not satisfy the "
        f"rule that put them there: {_oor_bad[0][0]}:{_oor_bad[0][1]} cites "
        f":{_oor_bad[0][2]} of {_oor_bad[0][3]}, which the row says has "
        f"{_oor_bad[0][4]} line(s). A row in this bucket whose number fits "
        "inside its own file is a reference counted as impossible when it "
        "was only unanchored",
    )
    cell(
        "out-of-range-split-broken",
        needs_inputs,
        None if r["oor_held"] + r["oor_bare"] == len(r["out_of_range"]) else
        f"the out-of-range split does not add up: {r['oor_held']} held by "
        f"another file + {r['oor_bare']} held by nothing = "
        f"{r['oor_held'] + r['oor_bare']}, but the bucket holds "
        f"{len(r['out_of_range'])} row(s)",
    )
    cell(
        "census-partition-broken",
        needs_inputs,
        None if _census_sum == r["walked_numbers"] else
        f"the census groups sum to {_census_sum} ({r['target_numbers']} + "
        f"{r['unguarded_numbers']} + {r['unnamed_numbers']} + "
        f"{r['impossible_numbers']}) but the scan walked past "
        f"{r['walked_numbers']} number(s); the groups partition every line, "
        "so one counter is counting a population it does not name",
    )
    cell(
        "hold-without-attribution",
        needs_inputs,
        None
        if not r["held_no_holder"]
        else f"{r['held_no_holder']} reference(s) are counted as held and the "
        "checker cannot name what holds them. Run with --holds to print one "
        "line per reference; a HOLD line with by=<none> is the row.",
    )
    explicit_delta = r["explicit"] - base["explicit"]
    unanchored_delta = len(r["no_anchor"]) - len(base["no_anchor"])
    if explicit_delta == EXP_LINE_REFS_DELTA:
        cell("explicit-delta", needs_inputs, None)
    else:
        moved = "shrank" if explicit_delta < EXP_LINE_REFS_DELTA else "grew"
        cell(
            f"explicit-delta-{moved}",
            needs_inputs,
            f"explicit-form references: {explicit_delta:+d} since base "
            f"{EXP_LINE_REFS_BASE} ({base['explicit']} -> {r['explicit']}), but "
            f"EXP_LINE_REFS_DELTA is {EXP_LINE_REFS_DELTA:+d} -- the cited form "
            f"{moved} without anyone saying so",
        )
    cell(
        "unanchored-over-ceiling",
        needs_inputs,
        (
            f"unanchored references: {unanchored_delta:+d} since base "
            f"{EXP_LINE_REFS_BASE} ({len(base['no_anchor'])} -> "
            f"{len(r['no_anchor'])}), over the ceiling "
            f"EXP_LINE_REFS_UNANCHORED_DELTA_MAX="
            f"{EXP_LINE_REFS_UNANCHORED_DELTA_MAX:+d} -- "
            f"{unanchored_delta - EXP_LINE_REFS_UNANCHORED_DELTA_MAX} more "
            f"number(s) now have nothing holding them"
        )
        if unanchored_delta > EXP_LINE_REFS_UNANCHORED_DELTA_MAX
        else None,
    )

    if len(r["off_target"]) > EXP_LINE_REFS_OFF_TARGET_MAX:
        shown = ", ".join(
            f"{rel}:{lineno} :{number} owner={owner or '<none>'}"
            for rel, lineno, number, owner in r["off_target"][:5]
        )
        mis_labelled = (
            f"mis-labelled references: {len(r['off_target'])} reference(s) are "
            f"counted in the explicit form but their owner is not a file this "
            f"checker reads (ceiling EXP_LINE_REFS_OFF_TARGET_MAX="
            f"{EXP_LINE_REFS_OFF_TARGET_MAX}) -- the count and the label are two "
            f"different pieces of code, and they no longer agree.  First: {shown}"
        )
    else:
        mis_labelled = None
    cell("mis-labelled-over-ceiling", needs_inputs, mis_labelled)

    # The coincidence pin.  It has a base of its own, and the refusal says
    # which base it measured against: a delta without its base is a number
    # with no subject, and this file has been bitten by exactly that.
    coinc_base, coinc_behind = base_scan(EXP_LINE_REFS_COINCIDENT_BASE)
    coinc_delta = len(r["coincident"]) - len(coinc_base["coincident"])
    if coinc_delta > EXP_LINE_REFS_COINCIDENT_DELTA_MAX:
        shown = ", ".join(
            f"{rel}:{lineno} -> {owner or '<none>'}:{number}"
            for rel, lineno, number, owner in r["coincident"][:5]
        )
        coincidence = (
            f"coincidental holds: {coinc_delta:+d} since base "
            f"{EXP_LINE_REFS_COINCIDENT_BASE} "
            f"({len(coinc_base['coincident'])} -> {len(r['coincident'])}), over "
            f"the ceiling EXP_LINE_REFS_COINCIDENT_DELTA_MAX="
            f"{EXP_LINE_REFS_COINCIDENT_DELTA_MAX:+d} -- "
            f"{coinc_delta - EXP_LINE_REFS_COINCIDENT_DELTA_MAX} more "
            f"reference(s) are held by a file that is NOT the owner, so the "
            f"line they cite was never checked.  First: {shown}"
        )
    else:
        coincidence = None
    cell("coincidental-over-ceiling", needs_inputs, coincidence)

    # The ambiguity pin.  Same base as the coincidence pin, same kind of
    # ratchet, and the refusal names the base it measured against for the same
    # reason: a delta without its base is a number with no subject.
    amb_base, amb_behind = base_scan(EXP_LINE_REFS_AMBIGUOUS_BASE)
    amb_delta = len(r["ambiguous"]) - len(amb_base["ambiguous"])
    if amb_delta > EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX:
        shown = ", ".join(
            f"{rel}:{lineno} -> :{number} (held by {', '.join(holders)})"
            for rel, lineno, number, holders in r["ambiguous"][:5]
        )
        ambiguity = (
            f"ambiguous references: {amb_delta:+d} since base "
            f"{EXP_LINE_REFS_AMBIGUOUS_BASE} "
            f"({len(amb_base['ambiguous'])} -> {len(r['ambiguous'])}), over "
            f"the ceiling EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX="
            f"{EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX:+d} -- "
            f"{amb_delta - EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX} more "
            f"reference(s) are held by two or more of the files their line "
            f"names, so the text cannot say which file the number belongs "
            f"to.  First: {shown}"
        )
    else:
        ambiguity = None
    cell("ambiguous-over-ceiling", needs_inputs, ambiguity)

    print(
        f"check_line_refs: pins -- explicit delta {explicit_delta:+d} (expect "
        f"{EXP_LINE_REFS_DELTA:+d}), unanchored delta {unanchored_delta:+d} "
        f"(ceiling {EXP_LINE_REFS_UNANCHORED_DELTA_MAX:+d}), coincidental "
        f"delta {coinc_delta:+d} (ceiling "
        f"{EXP_LINE_REFS_COINCIDENT_DELTA_MAX:+d}, "
        f"{len(r['coincident'])} of {r['held']} reference(s) held), ambiguous "
        f"delta {amb_delta:+d} (ceiling "
        f"{EXP_LINE_REFS_AMBIGUOUS_DELTA_MAX:+d}, "
        f"{len(r['ambiguous'])} reference(s) held by two or more of the files "
        f"their line names)."
    )
    # worktree= counts entries and now names their contents by digest:
    # "dirty(3)" in one checkout and "dirty(2)" in another were the same logical
    # change, so a count without its constructor is not reproducible -- two
    # readers measured 3 and 2 for one edit.  The unit is spelled out, and
    # dirty-digest is sha256 of `git status --porcelain -z` exactly as git prints
    # it (NUL-separated, unquoted): the same edit of docs/BOARD.md reads
    # 00d2bb56051a in any checkout, and of docs/STATUS.md 31ae31885612.  A clean
    # tree prints no digest; there is nothing to identify.
    _wt = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "-z"],
        capture_output=True,
    ).stdout
    _wt_field = (
        f"dirty({_wt.count(bytes([0]))} entries) "
        f"dirty-digest={hashlib.sha256(_wt).hexdigest()[:12]}"
        if _wt else "clean"
    )
    # repo= is the repository git answers with, which is not the same fact as
    # the directory this checker scanned: REPO_ROOT comes from the script's own
    # path, so a copy of tools/ dropped into another checkout silently measures
    # THAT checkout while reading the copied docs.  Measured: a copy under
    # <worktree>/.probe/notgit reports the enclosing worktree here, and the
    # citing docs it read are the copy's -- which is the whole reason the field
    # exists.  tree= says when, repo= says where, inputs= says what.
    _repo_field = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip() or "<git named no toplevel>"
    _in_scope = ",".join(w for w in WRITINGS if r["writings"][w])
    print(
        f"check_line_refs: readings -- explicit {r['explicit']} (base "
        f"{base['explicit']}), unanchored {len(r['no_anchor'])} (base "
        f"{len(base['no_anchor'])}), mis-labelled {len(r['off_target'])} "
        f"(base {len(base['off_target'])}). tree={subprocess.run(['git','-C',str(REPO_ROOT),'rev-parse','--short=7','HEAD'],capture_output=True,text=True,encoding='utf-8').stdout.strip()} repo={_repo_field} worktree={_wt_field} swept={r['input_set_docs']} file(s) under docs/**/*.md targets={len(TARGETS)} writings={_in_scope}."
    )
    # The reading's other half: which files it read.  tree= says when, this
    # says what; a reader holding only the number has neither.
    #
    # Two readings on 71b3d61 shaped these lines.  (a) The digest first covered
    # only the docs, and a docs-only digest misses the owners -- see the note at
    # the end of scan().  (b) The count was 21 and said 'files', which reads as
    # '21 files were read'; 79 docs are read and 21 of them contribute a
    # citation, so the second line says which 21 it means.  A reader who sees
    # the digest unchanged must not conclude 'docs did not move': the honest
    # sentence is 'no file that contributes to a reading moved'.
    print(
        f"check_line_refs: inputs={r['input_set_n']} files, "
        f"digest={r['input_set_sha'][:8]}."
    )
    print(
        f"check_line_refs: inputs -- {r['input_set_citing']} citing docs of "
        f"{r['input_set_docs']} docs read, plus {r['input_set_owners']} other "
        "files the scan opened to grade their numbers; a doc that cites "
        "nothing is not an input."
    )
    # "held" is one word over three different pieces of evidence, and the
    # sentence a reader takes from it ("that number is held") is only true of
    # the first grade.  Measured on 89ec77a: of 559 held references, 51 are
    # held by their own name and 508 by text that belongs to some other
    # reference on the line, or to nothing at all.  Printed because a number
    # that lives only in a probe is a number the next reader will not see.
    print(
        f"check_line_refs: held -- {r['held']} total: own {r['held_own']}, "
        f"borrowed {r['held_borrowed']}, symbol {r['held_symbol']}, "
        f"picked up {r['held_picked']}; "
        f"of those, held by another file {r['held_elsewhere']}."
    )
    print(
        f"HELD|total={r['held']}|own={r['held_own']}"
        f"|borrowed={r['held_borrowed']}|symbol={r['held_symbol']}"
        f"|picked={r['held_picked']}"
        f"|attributed={r['held_attributed']}|by-none={r['held_no_holder']}"
    )
    for rel, lineno, number, owner, grade, holder in r["held_rows"]:
        if r.get("holds_trace") or not holder[1]:
            print(hold_line(rel, lineno, number, owner, grade, holder))
    if r["out_of_range"]:
        print(
            f"check_line_refs: out of range -- {len(r['out_of_range'])} "
            f"reference(s) name a line that does not exist in the file they "
            f"name.  These are NOT counted as held: the file whose line N "
            f"carries them is some other file, and it always would be.  "
            f"{r['oor_held']} of them are held by another file that way and "
            f"{r['oor_bare']} are held by nothing at all, so "
            f"{r['oor_bare']} appear in the unanchored count as well -- the "
            f"two buckets answer two questions and overlap on purpose."
        )
    print(
        f"check_line_refs: base {EXP_LINE_REFS_BASE} is {behind} commit(s) "
        f"behind HEAD."
    )

    # ---- the monotonic count --------------------------------------------
    # Everything above bounds growth or holds one equality; none of them can
    # see a reference that simply vanished, because a removal of one citation
    # does not move an explicit DELTA (the base shrinks by the same 1) and does
    # not raise a ceiling.  This one answers a different question -- "does
    # this tree still cite at least as many addresses as the last pinned
    # one?" -- and answers it with a receipt for any exception.
    ids_base_of_pin = list((read_json_or(CITATIONS_PIN, "the citation pin") or {}).get("rows") or [])
    citations_now = Counter(citation_id(*row) for row in r["citations"])
    ids_base = Counter(ids_base_of_pin)
    # What the count compares is the ADDRESS of a citation -- the document and
    # the number -- and not the owner the position rule attributes it to.  A
    # removal is an address that the pinned tree cited and this tree does not.
    # An owner that changed is not a removal: the address is still cited, and
    # the count this block protects is about coverage, not attribution.
    # Measured on 8aafbf4: resolving a document-relative link moved four
    # citations to a more specific owner, three of which had had NO owner at
    # all before, and the address comparison says removed=0.
    # Measured on b76cced4: the two sides of this comparison once used two
    # different identities -- the removal side by address and the addition side
    # by full identity -- and this same tree reported removed=0 and added=16,
    # which reads as sixteen new citations when no citation was added.  Both
    # sides are addresses now; the receipts still name the full identity,
    # because a receipt names one citation, not a document.
    gone, appeared, moved, (now_total, base_total) = citation_diff(
        r["citations"], ids_base_of_pin
    )
    removed, added = len(gone), len(appeared)
    _tree_short = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--short=7", "HEAD"],
        capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip() or "<no tree>"
    print(
        f"CITATIONS|base={base_total}|now={now_total}|removed={removed}"
        f"|added={added}|tree={_tree_short}|scope={CITATIONS_SCOPE}"
        f"|writing={','.join(WRITINGS)}"
    )
    for _addr, _was, _now_owner in moved[:20]:
        print(f"CITATIONS|moved|{_addr}|{_was}|{_now_owner}")
    _pin = read_json_or(CITATIONS_PIN, "the citation pin")
    if _pin:
        print(
            f"CITATIONS|pin|tree={str(_pin.get('tree', '<unpinned>'))[:7]}"
            f"|citations={_pin.get('citations', '<absent>')}|rows={base_total}"
        )
    # The pin records two things: rows (which this checker compares against) and
    # the tree those rows were read on.  Until now only the rows were used,
    # so a pin could name a commit this repository cannot resolve and still
    # print "every pin held" -- a baseline nobody can reproduce is a number
    # about no tree.  Two falsifiable outcomes are asserted below: a pin
    # naming an unresolvable sha, and a pin naming an object that resolves but
    # is not a commit (a blob carries no docs tree to have counted).
    # The pin records two things: rows (which this checker compares against) and
    # the tree those rows were read on.  Until now only the rows were used, so a
    # pin could name a commit this repository cannot resolve and still print
    # "every pin held" -- a baseline nobody can reproduce is a number about no
    # tree.  Three failures are now told apart rather than merged: the file is
    # missing (this tree never had a baseline), the field is missing (the pin
    # was written badly), the object is missing or is not a tree (the baseline
    # points at something that cannot hold the rows it claims).  A file that
    # is absent and a field that is absent are different repairs.
    if _pin:
        _cause, _problem = pin_tree_problem(_pin.get("tree"))
    else:
        _cause, _problem = (
            "citations-pin-file-absent",
            f"{CITATIONS_PIN.relative_to(REPO_ROOT)} is not in this tree at all, "
            "so no count in this repository can be compared to the baseline it "
            "would have held. Run --write-citations-pin on a committed tree.",
        )
    if _problem:
        _want = str((_pin or {}).get("tree") or "")
        _committed = committed_pin_tree()
        if _committed and _committed != _want:
            _problem += (
                f" The committed pin named {_committed[:7]}, this one names "
                f"{_want[:7] if _want else '<absent>'}."
            )
    cell(_cause, [], _problem)

    for _name in gone[:20]:
        print(f"CITATIONS|removed|{_name}")
    # The receipt is judged before the removal it applies to: a receipt is a
    # claim about a number, and the first thing to check is that the claim
    # adds up.  Absence is not neutral here -- an absent receipt is a claim of
    # zero, which is exactly the reading a silent removal wants.
    _receipt = read_json_or(CITATIONS_EXEMPT, "the citation exemption receipt")
    allowed = int((_receipt or {}).get("allowed") or 0)
    items = list((_receipt or {}).get("items") or [])
    receipt_problems: list[str] = []
    if allowed != removed:
        receipt_problems.append(
            f"allowed={allowed} but {removed} citation(s) were removed"
        )
    if _receipt is not None:
        if len(items) != allowed:
            receipt_problems.append(
                f"allowed={allowed} but {len(items)} item(s) are named"
            )
        for _item in items:
            _name = str(_item.get("identity", "<unnamed>"))
            if not _item.get("why"):
                receipt_problems.append(f"item {_name} gives no reason")
            if _name in citations_now:
                receipt_problems.append(
                    f"item {_name} is still cited; a receipt may only exempt a "
                    "citation that is gone"
                )
            if _name not in ids_base:
                receipt_problems.append(
                    f"item {_name} was never in the pinned count"
                )
    if not _pin:
        cell(
            "citations-pin-missing",
            needs_inputs,
            f"no citation baseline at {CITATIONS_PIN}: the monotonic count has "
            "nothing to be monotonic against, so a removal here would read only "
            "as a smaller total. Run --write-citations-pin on a committed tree.",
        )
    elif removed and receipt_problems:
        cell(
            "citations-shrunk",
            needs_inputs,
            f"citations: {base_total} -> {now_total}, {removed} removed and "
            f"{added} added; first removed: {gone[0]}. A shrinking citation "
            "count is shrinking coverage, not shrinking debt. "
            + "; ".join(receipt_problems),
        )
    elif removed:
        print(
            f"CITATIONS|exempted|removed={removed}|allowed={allowed}"
            f"|receipt={CITATIONS_EXEMPT}"
        )
    elif receipt_problems:
        cell("citations-stale-receipt", needs_inputs, "; ".join(receipt_problems))

    if report:
        by_unit: dict[tuple, list] = {}
        for rel, lineno, first, last, number, owner, cited in r["no_anchor"]:
            by_unit.setdefault((rel, first, last), []).append(
                (lineno, number, owner, cited)
            )
        for (rel, first, last), refs in sorted(by_unit.items()):
            print(
                f"  {rel}:{first}-{last}  {len(refs)} reference(s) with no "
                f"anchor in this unit:"
            )
            for lineno, number, owner, cited in sorted(refs):
                print(f"      :{number} ({owner}) cited at line {lineno}: {cited!r}")
        for rel, lineno, number, owner, size in sorted(r["out_of_range"]):
            print(
                f"  {rel}:{lineno}  :{number} ({owner}) is past the end of that "
                f"file ({size} line(s)) -- not held, and it never could be"
            )
        # The three grades are counters above; these are the rows behind them,
        # so that "own" is a claim a reader can check rather than a number this
        # report asks to be believed.  Two rows each, and two is enough: the
        # question is what a grade looks like, not how many there are.
        for grade in GRADES:
            rows = sorted(x for x in r["held_rows"] if x[4] == grade)
            print(f"  held, {grade}: {len(rows)} row(s); first two:")
            for rel, lineno, number, owner, _g, _h in rows[:2]:
                print(f"      {rel}:{lineno}  :{number} ({owner})")

    if strict and r["no_anchor"]:
        print(
            f"check_line_refs: --strict: {len(r['no_anchor'])} reference(s) "
            f"have no content anchor.  A number nothing holds will move."
        )
        return 1

    # The aggregate.  measured_cells is the denominator the other numbers are
    # fractions of, so it is a reading and not a constant: a run that measured
    # six cells and a run that measured seven cannot be compared by assertions
    # alone.  environment_cells counts the cells the environment refused to
    # measure; they are not causes, and they are still counted.
    assertions = [c for c in cells if c["failed"]]
    causes = [c for c in assertions if all(ok for _n, ok in c["requires"])]
    consequential = [
        c for c in assertions if not all(ok for _n, ok in c["requires"])
    ]
    if len(causes) + len(consequential) != len(assertions):
        print(
            "check_line_refs: VERDICT arithmetic is broken -- causes + "
            "consequential must equal assertions, and they do not, so no "
            "aggregate is printed"
        )
        return 1
    print(
        f"VERDICT|assertions={len(assertions)}|causes={len(causes)}|"
        f"consequential={len(consequential)}|measured_cells={len(cells)}|"
        f"environment_cells=0|cause={causes[0]['cause'] if causes else 'none'}"
    )
    if assertions:
        for c in assertions:
            needs = "; ".join(
                f"{name}={'true' if ok else 'false'}" for name, ok in c["requires"]
            ) or "none"
            print(
                f"check_line_refs: {c['failed']} "
                f"[cause={c['cause']} requires={needs}]"
            )
        print(f"check_line_refs: FAILED ({len(assertions)} assertion(s)).")
        return 1

    print(
        "check_line_refs: every pin held.  A delta proves this batch did not "
        "grow or shrink without a commit saying so; it does not prove any "
        "anchor is right, and a number that is still there and points at "
        "something else is not caught here."
    )
    return 0


def _verdict_unmeasured() -> None:
    """The aggregate for a run the environment refused to take.

    Exit 4 and exit 2 are not reference findings: nothing was classified, so
    there are no assertions and no causes.  The one cell this run attempted --
    the reading itself -- is counted as an environment cell instead, so the
    number a reader compares across runs is present in every output, including
    the ones with no measurement in them.  A refusal that prints nothing but a
    sentence cannot be aggregated with the runs that did measure something.
    """
    print(
        "VERDICT|assertions=0|causes=0|consequential=0|measured_cells=1|"
        "environment_cells=1|cause=environment"
    )


# ---------------------------------------------------------------------------
# Everything below this line is placed HERE, at the end of the file, on
# purpose.  docs/ cites this file by line number -- docs/AUDIT.md line 6543
# cites lines 12, 16 and 296, and docs/BOARD.md line 64 cites line 1569 -- so
# inserting a line anywhere above those numbers moves the text those
# citations point at, and a citation that has been moved is a citation that
# now says something else.
#
# That is not hypothetical.  Adding one line of code here once added the
# word `off_target` to line 1569, and a quote on docs/BOARD.md line 64 reads
# `target`, so the reference to line 1569 acquired a second holder and the
# ambiguity count moved by one: the checker changed its own measurement by
# being edited.  A tool that cannot be edited without moving its readings is
# a tool whose readings are a property of its source rather than of the
# repository.
#
# So new code goes below, and the functions above call down into this
# section.  The rule below is the one `hold_matched` uses; it is written out
# here rather than inline so that the line numbers docs/ cites stay put.
# ---------------------------------------------------------------------------

WORD = re.compile(r"\w", re.UNICODE)


def span_appears(span: str, text: str) -> bool:
    """Does `span` appear in `text` as a word, rather than inside one?

    A span is a piece of quoted text the citing line offers as the content
    of the cited line.  "Contains the span" has to mean "contains those
    characters", and it has to mean it in a way a reader can check by looking
    at the cited line and seeing the quoted text there -- not "contains those
    characters somewhere inside a longer word".

    The word rule is the one a reader applies without being told: `target`
    is in `off_target` but the line does not say `target`.  Both ends of the
    span are checked, because only one of them being clean is not enough:
    `and` is a word inside `candy`, and `str` is a word inside `strlen`.

    The word class is Unicode-aware, which is the right default for a
    repository whose documents are not all English.  Measured on this tree
    the two agree exactly (every span here is ASCII), so the choice is made
    for the trees that are not this one.
    """
    if not span:
        return False
    i = text.find(span)
    while i >= 0:
        left_ok = (
            i == 0
            or not WORD.match(span[0])
            or not WORD.match(text[i - 1])
        )
        j = i + len(span)
        right_ok = (
            j >= len(text)
            or not WORD.match(span[-1])
            or not WORD.match(text[j])
        )
        if left_ok and right_ok:
            return True
        i = text.find(span, i + 1)
    return False


# Two shapes of file name the path scan above cannot read.  Both are decided by
# the tree, not by a guess: a name either resolves to a tracked file or it does
# not, and "does not" means the name was never a candidate for the owner rule.
#
# (1) A path that begins with a dot.  `PATHISH` starts at `[A-Za-z0-9_]`, so
# `.github/workflows/release.yml` matches as `github/workflows/release.yml`, the
# leading dot is dropped, and no tracked file is called that -- the real path
# was never a mention.  Six tracked files begin with a dot; 82 document lines
# name one and 25 of those carry a number.  Measured on the tree this was
# written on: five citations change owner, two of them from a name that holds
# nothing to `.github/workflows/release.yml`, which holds the quoted text, and
# none from holding to not holding.
DOTTED_PATH = re.compile(r"(?<![A-Za-z0-9_./-])\.[A-Za-z0-9_][A-Za-z0-9_./-]*")


def dotted_path_mentions(line, found):
    """(start, end, path) for tracked files named by a dot-prefixed path."""
    taken = {(s, e) for s, e, _t in found}
    out = []
    for m in DOTTED_PATH.finditer(line):
        token = m.group(0).rstrip(".")
        if token in TARGETS or TREE.tracked(token):
            if (m.start(), m.end()) not in taken:
                out.append((m.start(), m.end(), token))
    return out


# (2) A bare basename written against the number: `compiler.c:2210` is a
# citation of `src/compiler/compiler.c` and the path scan drops it, because
# `compiler.c` is not a repo path.  The name has to be resolved, and it may only
# be resolved when the tree can answer uniquely -- a basename shared by two
# files names neither of them, and guessing would put a name on a line that
# never wrote it.  34 basenames are shared; 148 of them sit against a number and
# every one of those is left unread.  For the names that ARE unique, the tail is
# taken WHOLE: an earlier version also tried shorter suffixes of it, and
# `src/mod/io_mod.c:315` then ended with `mod.c` as well as with `io_mod.c`, so
# `src/mod/mod.c` was put on a citation of io_mod.c -- 315 citations changed
# owner and 75 of them changed to a file that holds nothing.  Ordering the
# suffixes longest-first hid that and did not remove it: the shorter match could
# still fire whenever the longer name was not unique.  Measured with the whole
# tail: 30 citations change owner, 10 of them to a file that holds the quoted
# text, and none away from one that did.  Measured again with a suffix loop that
# refuses to start mid-name: the tree is identical, so the loop was removed
# instead of being constrained.
TAIL_NAME = re.compile(r"([A-Za-z0-9_.+-]+\.[A-Za-z0-9]{1,6})$")


def unique_basenames():
    """basename -> path, for the basenames exactly one tracked file has."""
    index = getattr(TREE, "_uniq_base", None)
    if index is None:
        seen = {}
        for rel in TREE._tracked():
            if not rel:
                continue
            base = rel.rsplit("/", 1)[-1]
            if base:
                seen.setdefault(base, []).append(rel)
        index = {b: v[0] for b, v in seen.items() if len(v) == 1}
        TREE._uniq_base = index
    return index


def adjacent_basename_mentions(line, found):
    """(start, end, path) for a unique basename written against the number.

    Only the name that ends exactly where the number starts counts.  A basename
    anywhere else on the line is a word the prose used, and the prose uses file
    names for two different things -- the file it is citing, and a file it is
    merely talking about.  Measured by admitting every basename on the line: 124
    citations change owner and 13 of them change away from a name that holds the
    quoted text, more than the 11 that change towards one.  The line
    `TEXT_NAMES = frozenset({"CMakeLists.txt", "LICENSE", "Makefile"})` is the
    shape of the cost: `Makefile` is named there as a member of a set, and the
    rule would put it on the number that follows.
    """
    index = unique_basenames()
    if not index:
        return []
    taken = {(s, e) for s, e, _t in found}
    already = {t for _s, _e, t in found}
    out = []
    for m in NUMBER.finditer(line):
        tail = TAIL_NAME.search(line[: m.start()])
        if not tail:
            continue
        name = tail.group(1)
        if name not in index:
            continue
        start = m.start() - len(name)
        if (start, m.start()) not in taken and index[name] not in already:
            out.append((start, m.start(), index[name]))
    return out


if __name__ == "__main__":
    # "git is not on PATH" is an environment fact, and until now it wore the
    # exit code of a finding: subprocess raises FileNotFoundError, the traceback
    # ends in the interpreter's own words, and the shell sees 1 -- the number
    # this checker uses for "references lost their holder".  Measured with
    # `env -i PATH=/nonexistent /usr/bin/python3 tools/check_line_refs.py`:
    # 0 lines of stdout, 34 lines of traceback, exit 1.  One sentence and exit 4
    # instead, because the classification layer was never reached at all: there
    # was nothing to classify.
    try:
        sys.exit(main())
    except FileNotFoundError as exc:
        if (exc.filename or "") == "git":
            _verdict_unmeasured()
            print(
                "check_line_refs: ENVIRONMENT -- git is not on PATH; nothing "
                "was measured",
                file=sys.stderr,
            )
            sys.exit(4)
        raise
