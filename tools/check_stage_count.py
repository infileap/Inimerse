#!/usr/bin/env python3
"""check_stage_count.py -- every location that writes the gate's stage count down
must equal the count derived from tools/gate.sh's STAGE_SPECS array.

WHY THIS EXISTS
---------------
`tools/gate.sh:1077` prints

    gate: OK — every stage passed (${#STAGE_NAMES[@]}/${#STAGE_WANTED[@]} stages ran).

and `tools/gate.sh:622-624` says in so many words that this count "is written
down nowhere" -- `all` is resolved from the STAGE_SPECS array and the summary
counts its entries, so adding a stage is that array and nothing else.

It is written down nowhere *in the gate*.  Elsewhere in this tree it is written
down in the places the DECLARED list below names -- and that list, not a number
in this sentence, is the count.  This sentence used to say "eighteen times": it
was true when it was typed and false by the time two declarations were removed.
A sentence that states a count as of today is one more place the count is
written down, and nothing read this one.
A count that has been copied into a constant stops having
a reader, because "has a reader" and "has no reader" look the same in source --
both are an assignment.  This check is that reader.

It is the second side of a comparison.  A rule of the form "the number you say
must equal the number that is derived" is only a comparison when the derived
side is produced by something other than the number itself; comparing a constant
with itself only ever says "the constant is still there".

TWO KINDS OF LOCATION
---------------------
  must-equal  spells the gate's stage count as it is today, as a statement about
              this tree.  The spelled number must equal the derived number.
              Adding a stage to STAGE_SPECS reddens these.

  record      an append-only ledger's line, saying what the count WAS when the
              line was written.  A ledger's numbers do not expire, so these are
              exempt -- and each exemption prints the reason it claims, so that
              an exemption which stops matching its location is a number and not
              a silence.

LOCATIONS ARE MATCHED BY PATTERN, NEVER BY LINE NUMBER
-----------------------------------------------------
A check that a written-down number must equal a derived number must not itself
be located by a written-down line number: it would go stale the same way its
subjects go stale, and look the same when it did.  Each declaration carries a
`locate` pattern that must match exactly one line of its file -- a declaration
whose location is gone is a red, not a silent pass -- and a `number` pattern
that reads the spelled number off that line.  The two are separate on purpose:
an edit that changes the number must redden as MISMATCH (the location is still
there, the number is not), not as GONE (the location is gone).

WHAT THIS IS NOT
----------------
It does not find new locations.  It judges the ones declared below, and prints
how many locations in the tree spell a number next to a stage word without being
declared, so the hole is a number rather than a silence.  Closing that hole is a
separate piece of work with its own denominator.

EXIT CODES
----------
  0  every declared location agrees with the derived count, and no candidate is
     git's `required: N stage(s)`
  1  a `must-equal` location disagrees, or a declared location is gone, or a
     candidate is git's `required: N stage(s)`
  2  the derived count could not be read -- this is the check failing to
     measure, NOT a verdict about any file

WHY rc=1 HAS A THIRD WAY TO BE RED
-----------------------------------
A candidate whose own carrier is `required: N stage(s)` is not a claim about the
gate at all, so it must not be a candidate.  Before this, those candidates fell
into the "not declared here" count and were never judged: the check printed
`0 red(s)`, and that zero was real, but it was not "there is no homograph" -- it
was "the homograph is in the bucket that is not judged".  A green produced by
where something sits is the same failure as a constant that has no reader.
"""

import atexit
import shutil
import os
import re
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE_REL = "tools/gate.sh"
DERIVED_ENV = "INIMERSE_STAGE_COUNT_DERIVED"

# A number written in Chinese, in Arabic, or in English.  The Chinese class must
# be general and not just `十六`: a location that spells the count as `十七` or
# `三十` would otherwise be invisible to a check whose whole subject is numbers
# written down, and the check would report "no disagreement" about a number it
# never read.  That is the same failure a constant has -- it answers only the
# question it was built for.
CN_NUM = r"[〇零一二三四五六七八九十百]+"
# `[Ss]ixteen(?:th)?` and not `[Ss]ixteenth?` -- the latter is "Sixteen" plus a
# required `t`, so it matched "Sixteenth" and missed "Sixteen".  Three real
# locations spell the count as the plain word and were reported UNSPELLED for it.
#
# The English side used to be that one word -- hardcoded in the alternation and
# hardcoded again in `spell`.  That made the count unreadable in English the day
# it stopped being sixteen: `Twenty-five stages` is not the word "sixteen", so a
# location spelling it that way was not a candidate at all, and "not a candidate"
# and "agrees" are the same output.  A reader that can only read the number it
# was written for is the shape this whole file is about, one level up.
#
# So the words come from one table, and both the alternation and the parser read
# it.  Only the ones a stage count can plausibly be: the teens through the
# twenties, plus the round tens, because a count of twenty-five has to be
# spellable in the documents that state it.  `spell` rejects anything else
# rather than guessing.
EN_UNITS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40,
}
EN_NUM_WORDS = "|".join(
    sorted((w for w in EN_UNITS), key=len, reverse=True)
)
# `twenty-five`, `twenty five`, `sixteen`, `Sixteenth`.
EN_NUM = r"(?:%s)(?:[-\s](?:%s))?(?:th)?" % (EN_NUM_WORDS, "|".join(
    w for w in EN_UNITS if EN_UNITS[w] < 10
))
NUM_ANY = r"(?:%s|[0-9]+|%s)" % (CN_NUM, EN_NUM)

# The number and the word that can only mean "gate stage", adjacent.  The
# lookbehind drops the ordinal and the demonstrative -- `第一阶段`, `每一阶段`,
# `这一阶段` name a position in a list, not how many stages there are -- and it
# is why `每一阶段都通过（十六` read the `一` and reported the count as 1.
N_NEAR_STAGE = re.compile(
    r"(?<![第每这那])(?P<n>%s)\s*(?:个)?\s*(?:阶段|stages?)" % NUM_ANY,
    re.IGNORECASE,
)

# A number next to a stage word is a claim about the gate's stages -- except
# when the word is git's.  `required: N stage(s)` is the gate counting the paths
# a change touches (`git diff --cached --name-only`), and to a predicate that
# only looks at adjacency it reads as a stage count.  It is the same word in the
# same slot meaning a different thing, so no amount of widening the alternation
# finds it.
#
# The signature carries `N` and `$n` as well as digits on purpose.  Digits cover
# the ten places that PRINT the number; `N` and `$n` cover the five that print
# the CODE that prints it.  A signature written for the output misses the
# definition, and the definition lands in the residual -- which is where this
# shape was, at 12 of 15, until a control run before the work started caught it.
GIT_INDEX_STAGE = re.compile(r"required:\s*(?:[0-9]+|\$n|N)\s+stage\(s\)")

# The number of places this tree writes git's `required: N stage(s)` phrase in
# prose.  A ceiling, in the shape check_word_refs.py uses for its own debt, and
# for the same reason: the rule below is right (a candidate whose carrier is
# git's phrase is not a claim about the gate), but on this tree every carrier is
# a document TALKING about that phrase -- `tools/gate.sh` explains the line that
# emits it, `docs/AUDIT.md` quotes its output -- and none of them prints it.  The
# rule reddens on presence, and presence includes the explanation.
#
# Measured at 11 with this file on the commit that added the ceiling.  It may
# only fall, in the commit that removes one; a twelfth is a new carrier and is
# a red, which is the half of the rule that was ever worth having.
#
# What this is not: a judgement that those 11 are fine.  Two of them are in the
# file that emits the phrase, four lines apart in one comment, and a reader who
# wanted to know which occurrence is the emitter cannot learn it here.
GIT_INDEX_CEILING = 11

# The one shape of "a number next to a stage word" that is a claim about how many
# stages the gate HAS, rather than about how many ran or how they were numbered.
#
# Why this is narrow on purpose.  The tree spells a number next to a stage word at
# 437 lines and 422 of them are undeclared; a rule that judged all of them would
# be wrong about almost all of them, and the measurement says so:
#
#   * 222 are inside docs/AUDIT.md, which opens by saying its numbers are "the
#     reading at the observation point, not today's value";
#   * 34 are pasted gate output (`20/20 stages ran`), where the number is the
#     denominator of a run, so rewriting it would falsify a transcript;
#   * the rest are mostly `七阶段 PASS` in a lane's acceptance record (a past
#     event) or `--only links # 只跑一个阶段` (the count of THIS run).  Five
#     comment-in-fence lines were tried as a bucket: four of the five were
#     `--only` or `第 6 阶段`, i.e. correct uses of the word that the rule
#     would have reddened.
#
# So the bucket is the possessive form -- "gate.sh's N stages", "the gate has N
# stages" -- because that is the grammar of a claim about the TOTAL.  It matches
# one line in this tree, and that line was wrong (15, while the array said 25).
# Precision over recall: a rule that fires on 437 lines to catch one real defect
# teaches its reader to skip the output, which is how ceilings get raised.
# What makes a statement of the total a RECORD rather than a claim: the sentence
# around it names the tree it was read on.
#
# The first version of this got the rule from check_obs_markers and then failed
# to copy the part that makes it a rule.  It matched the SHAPE of a revision
# token -- seven to forty hex characters -- and a date, and the words 测得 /
# 当时.  All three are wording, and wording is not a fact:
#
#     `tools/gate.sh` 的 20 个阶段全过（在 commit abc1234 上测得）
#
# passed, because `abc1234` has the shape.  It does not resolve in this
# repository; nothing was measured on it.  A shape that can be typed by hand is
# not evidence that anything was read.
#
# So the token has to resolve: every hex-shaped candidate in the window is put
# through `git rev-parse --verify <tok>^{commit}`, which is the discriminator
# check_obs_markers states and one it actually applies.  The date and the
# Chinese words are gone.  A date bounds a reading but names no tree, and a
# reader who wants the exemption has to name the commit -- which is the answer
# to "which tree was this read on", not a synonym for it.
HEX_TOKEN = re.compile(r"\b[0-9a-f]{7,40}\b")
_RESOLVE_CACHE: dict[tuple[str, str], bool] = {}
_COMMIT_CACHE: dict[str, set[str] | None] = {}


def _commit_hashes(repo_root: str) -> set[str] | None:
    """Every commit reachable from any ref, in one git call.

    Spawning `git rev-parse` per hex token made the checker take minutes on
    Windows; the token vocabulary is closed, so read the commit table once.
    """
    if repo_root in _COMMIT_CACHE:
        return _COMMIT_CACHE[repo_root]
    try:
        proc = subprocess.run(
            ["git", "-C", repo_root, "rev-list", "--all"],
            capture_output=True,
            text=True,
        )
    except OSError:
        _COMMIT_CACHE[repo_root] = None
        return None
    if proc.returncode != 0:
        _COMMIT_CACHE[repo_root] = None
        return None
    commits = {line.strip().lower() for line in proc.stdout.splitlines() if line.strip()}
    _COMMIT_CACHE[repo_root] = commits
    return commits


def _resolves_in(token: str, repo_root: str) -> bool:
    """Does this token name a commit in the repository at repo_root?"""
    key = (token, repo_root)
    cached = _RESOLVE_CACHE.get(key)
    if cached is not None:
        return cached
    commits = _commit_hashes(repo_root)
    if commits is not None:
        if token == "HEAD":
            answer = bool(commits)
        elif HEX_TOKEN.fullmatch(token):
            answer = any(sha.startswith(token) for sha in commits)
        else:
            answer = None
        if answer is not None:
            _RESOLVE_CACHE[key] = answer
            return answer
    try:
        proc = subprocess.run(
            ["git", "-C", repo_root, "rev-parse", "--verify", token + "^{commit}"],
            capture_output=True,
            text=True,
        )
    except OSError:
        _RESOLVE_CACHE[key] = False
        return False
    answer = proc.returncode == 0
    _RESOLVE_CACHE[key] = answer
    return answer


def record_token(window: str, repo_root: str, resolve=None):
    """The token in this window that names a tree, or None.

    `resolve` is injectable so the self-test can measure the decision procedure
    without depending on this repository's object database -- and the resolver
    itself is measured separately, against commits that do and do not exist.
    """
    resolve = resolve or (lambda tok: _resolves_in(tok, repo_root))
    for candidate in HEX_TOKEN.findall(window):
        if resolve(candidate):
            return candidate
    return None

GATE_TOTAL = re.compile(
    r"(?:`?tools/gate\.sh`?\s*的|`?gate\.sh`?\s*的|门禁共(?:有)?|`?gate\.sh`?\s*共)"
    r"\s*(?P<n>%s)\s*个?\s*阶段" % NUM_ANY
)

# The same word as a verb: git asking what it would stage.
GIT_VERB_STAGE = re.compile(r"would\s+(?:[a-z]+\s+)?stage\b")

# Every `stage`/`stages` token, for the census below.
STAGE_TOKEN = re.compile(r"\bstage(?:s)?\b")

# The phrases that can only be the gate's stages.  Keyed on the PHRASE the token
# sits in -- never on the line and never on the file.  A file-level attribute was
# tried and is false: of the 106 tokens in tools/gate.sh only 11 are the gate's,
# and of the 10 in tools/check_line_refs.py none are.
GATE_STAGE_PHRASES = (
    ("stages ran", re.compile(r"stages ran")),
    ("N/M stages", re.compile(r"[0-9]+/[0-9]+ stages")),
    ("STAGE_*", re.compile(r"\bSTAGE_(?:SPECS|NAMES|WANTED)\b")),
    ("--only", re.compile(r"--only")),
    ("stage(s)", re.compile(r"stage\(s\)")),
)

# kind, path, locate pattern, number pattern (None => N_NEAR_STAGE), why
DECLARED = [
    # --- must-equal: statements about this tree, today -------------------
    ("must-equal", "docs/README.md", r"#.+个阶段：build \+ ctest", None, None),
    ("must-equal", "tools/README.md", r"stages; exit 0 only if all pass\.", None, None),
    ("must-equal", "tools/README.md", r"# all .+ stages", None, None),
    ("must-equal", "docs/BOARD.md", r"个阶段，任一失败即整体失败", None, None),
    ("must-equal", "tools/ref_substitute_guard.py", r"the .+ stages answer", None, None),
    (
        "must-equal",
        "docs/AUDIT.md",
        r"不在任何 scope 里的文件强制全部",
        r"强制全部 (?P<n>%s) 个" % NUM_ANY,
        None,
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"排在第 .+ 阶段之后",
        None,
        "an append-only ledger entry: it records where a stage was placed in the "
        "list on the day the decision was taken, not how many stages the gate "
        "has now -- the placement is a fact about that decision and re-reading "
        "it as a count of today would be reading history as a claim",
    ),
    # --- record: a ledger line naming what the count was when written -----
    # Removed, not moved.  docs/AUDIT.md:10824 and :10832 spell the phrase
    # "sixteen BRANCHES all green", and the character they use is this tree's
    # branch word (see "one branch green", "that branch", "three branches read
    # branch by branch").  It is not a stage word.  Both declarations were
    # manufactured by it sitting in the stage-word alternation, which also
    # manufactured 107 of 288 candidates.  Both keep their `16`: it was never
    # the gate's stage count.
    (
        "record",
        "docs/AUDIT.md",
        r"带环境变量的那一次，.+支全绿",
        r"(?P<n>16)/16 stages ran",
        "an append-only ledger entry: it carries the run's own verbatim output as its evidence",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"全量门禁.+阶段绿 ⇒ \*\*内容接受",
        None,
        "an append-only ledger entry: it records a verdict passed on one commit",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"我派件的验收是「全量门禁.+阶段绿」",
        None,
        "an append-only ledger entry: it quotes the acceptance as it was stated to a lane",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"比那个.+阶段值钱",
        None,
        "an append-only ledger entry: it counts a price paid at the time it was written",
    ),
    (
        "record",
        "docs/AUDIT.md",
        # Anchored on the ledger's own marker.  `每一阶段都通过（` alone matched
        # three lines: the entry that quotes the run, and two later paragraphs
        # that discuss that entry -- a location pattern that matches the prose
        # about a record is not locating the record, and `expected exactly 1` is
        # what said so.
        r"记录：\*\* 两笔.+逐字末行是「每一阶段都通过（",
        r"每一阶段都通过（(?P<n>%s)分之" % CN_NUM,
        "an append-only ledger entry: it quotes a run's last line as it was then",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"11\. 验证：`BUILD_DIR=\$\(mktemp -d\)` 跑全量门禁",
        None,
        "an append-only ledger entry: it records what one verification run printed",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"甲组的 .+ 秒",
        None,
        "an append-only ledger entry: it distinguishes numbers it re-measured from numbers it did not",
    ),
    (
        "record",
        "docs/AUDIT.md",
        r"13\. 合并后的读数（主干上，合并且.+个阶段全部通过之后）",
        None,
        "an append-only ledger entry: it is dated by the merge it follows",
    ),
    (
        "record",
        "tools/static_counts_census.py",
        r"`obs-markers` was added to the gate as a .+ stage",
        None,
        "a comment recording the letter that added the stage, not a claim about today",
    ),
]

SCAN_SUFFIXES = (".md", ".py", ".sh", ".js", ".ps1", ".mjs", ".cjs", ".yml", ".yaml")
SELF_REL = "tools/check_stage_count.py"
SCAN_ROOTS = ("docs", "tools", ".github")


def cn_to_int(text: str):
    """Read a Chinese numeral written with 〇一二三四五六七八九十百."""
    if not text:
        return None
    digits = {"〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
    total, section, number = 0, 0, 0
    units = {"十": 10, "百": 100}
    for ch in text:
        if ch in digits:
            number = digits[ch]
        elif ch in units:
            unit = units[ch]
            if number == 0:
                number = 1
            section += number * unit
            number = 0
        else:
            return None
    return total + section + number


def spell(pattern, line: str):
    """Return (number, raw) read off this line by this pattern."""
    m = re.search(pattern, line)
    if not m:
        return None, None
    raw = m.group("n")
    if re.fullmatch(CN_NUM, raw):
        return cn_to_int(raw), raw
    low = raw.lower()
    # The English table, not the literal word: `Twenty-five` has to read as 25
    # or a document that spells the count that way is a location this checker
    # cannot read, and an unreadable location looks exactly like an agreeing one.
    if re.fullmatch(EN_NUM, raw, re.IGNORECASE):
        body = re.sub(r"th$", "", low)
        parts = [p for p in re.split(r"[-\s]+", body) if p]
        if parts and parts[0] in EN_UNITS:
            value = EN_UNITS[parts[0]]
            if len(parts) == 1:
                return value, raw
            if len(parts) == 2 and parts[1] in EN_UNITS and EN_UNITS[parts[1]] < 10:
                return value + EN_UNITS[parts[1]], raw
        return None, raw
    try:
        return int(raw), raw
    except ValueError:
        return None, raw


def derive(repo_root: str):
    """Return (count, stderr_text) using the gate's own expression.

    The derived number must come from the same expression the gate uses --
    `${#STAGE_SPECS[@]}` -- and not from a second parser written here.  A second
    parser would be one more place the number is written down, and if it agreed
    with the array because it was copied from it, the comparison would be a
    constant against itself.
    """
    gate = os.path.join(repo_root, GATE_REL)
    try:
        with open(gate, "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError as exc:
        raise RuntimeError("cannot read %s: %s" % (GATE_REL, exc))

    start = next((i for i, l in enumerate(lines) if l.startswith("STAGE_SPECS=(")), None)
    if start is None:
        raise RuntimeError("no `STAGE_SPECS=(` line in %s" % GATE_REL)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].rstrip() == ")"), None)
    if end is None:
        raise RuntimeError("the STAGE_SPECS array in %s is not closed" % GATE_REL)

    script = "\n".join(lines[start : end + 1]) + '\necho "${#STAGE_SPECS[@]}"\n'
    proc = subprocess.run(
        [_bash(), "-c", script], cwd=repo_root, capture_output=True, text=True
    )
    if proc.returncode != 0 or not proc.stdout.strip().isdigit():
        raise RuntimeError(
            "could not derive the stage count from %s: rc=%d stdout=%r stderr=%r"
            % (GATE_REL, proc.returncode, proc.stdout[:200], proc.stderr[:200])
        )
    return int(proc.stdout.strip()), proc.stderr.strip()


def _bash():
    """Locate bash, including Git for Windows when it is not on PATH."""
    found = shutil.which("bash")
    if found:
        return found
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles"),
                     os.environ.get("ProgramFiles(x86)")):
            if not base:
                continue
            candidate = os.path.join(base, "Git", "bin", "bash.exe")
            if os.path.isfile(candidate):
                return candidate
    return "bash"


def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def scan(root, derived, declared=None, resolve=None):
    """Return (rc, lines, ledger)."""
    declared = DECLARED if declared is None else declared
    out, reds = [], 0
    n_must = sum(1 for d in declared if d[0] == "must-equal")
    n_rec = sum(1 for d in declared if d[0] == "record")
    n_ok = 0
    located = set()  # (rel, line index) that a declaration owns

    for kind, rel, locate, npat, why in declared:
        path = os.path.join(root, rel)
        try:
            text = _read(path)
        except OSError as exc:
            out.append("  MISSING   %s: %s" % (rel, exc))
            reds += 1
            continue
        rows = text.splitlines()
        hits = [i for i, ln in enumerate(rows) if re.search(locate, ln)]
        if len(hits) != 1:
            out.append(
                "  GONE      %s: locate pattern matches %d line(s), expected exactly 1: %s"
                % (rel, len(hits), locate)
            )
            reds += 1
            continue
        idx = hits[0]
        line = rows[idx]
        located.add((rel, idx))
        found, raw = spell(npat or N_NEAR_STAGE, line)
        if found is None:
            out.append(
                "  UNSPELLED %s:%d  matched but no number was read off it  locate=%s"
                % (rel, idx + 1, locate)
            )
            reds += 1
            continue
        if kind == "record":
            out.append(
                "  record    %s:%d  spells %-3d  exempt: %s" % (rel, idx + 1, found, why)
            )
            continue
        if found == derived:
            n_ok += 1
            out.append("  ok        %s:%d  spells %-3d == %d" % (rel, idx + 1, found, derived))
        else:
            out.append(
                "  MISMATCH  %s:%d  spells %-3d but %s derives %d"
                % (rel, idx + 1, found, GATE_REL, derived)
            )
            reds += 1

    # --- the size of what was not read -----------------------------------
    undeclared, considered, homographs = [], 0, []
    for sub in SCAN_ROOTS:
        base = os.path.join(root, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [
                d for d in dirnames if d not in (".git", "__pycache__", "node_modules")
            ]
            for name in filenames:
                if not name.endswith(SCAN_SUFFIXES):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                try:
                    rows = _read(full).splitlines()
                except OSError:
                    continue
                if rel == SELF_REL:
                    # Excluded from the COUNT as well as from the LIST.  The
                    # count used to be taken before this skip, so the printed
                    # denominator and the printed list were computed under two
                    # different rules and differed by this file's own lines.
                    continue
                for i, ln in enumerate(rows):
                    if not N_NEAR_STAGE.search(ln):
                        continue
                    considered += 1
                    if (rel, i) not in located:
                        undeclared.append("%s:%d" % (rel, i + 1))
                    # A candidate is a claim about the gate's stages, so one
                    # whose own carrier is git's `required: N stage(s)` is a
                    # red.  Tested by SPAN CONTAINMENT, not by "the line holds
                    # required:".  A line can hold two of them -- the ledger
                    # line that reads `required: 15 stage(s)` and then
                    # `required: 1 stage(s)` -- and a line-level test sees only
                    # the first, which makes the second look like an unrelated
                    # match.  That is how "should redden 5" was predicted for a
                    # rule that reddens 8.
                    #
                    # But the phrase being PRESENT is not the phrase being
                    # PRINTED.  `tools/gate.sh` has exactly one place that emits
                    # it -- `echo "required: $n stage(s)  [$label]"` -- and the
                    # gate explains that line in two long comments, while
                    # docs/AUDIT.md quotes its output nine times.  A rule that
                    # reddens on presence therefore reddens on the documentation
                    # of the thing it is looking for, which is a check that can
                    # never go green and so was never wired in.
                    #
                    # The separator is measured, not stylistic: the emitter
                    # interpolates `$n`, so its text spells `$n`; every prose
                    # occurrence spells a literal number, because prose is talking
                    # about a run.  A homograph is a literal number, and one that
                    # interpolates is the real emitter.
                    git_spans = [g.span() for g in GIT_INDEX_STAGE.finditer(ln)]
                    for m in N_NEAR_STAGE.finditer(ln):
                        if any(s <= m.start() and m.end() <= e for s, e in git_spans):
                            homographs.append(
                                "%s:%d  col=%d  %r"
                                % (rel, i + 1, m.start(), m.group(0))
                            )
    # The ceiling applies only to the homograph bucket: those are the tree's
    # prose about git's phrase, and the rule cannot tell them from the emitter.
    # A must-equal disagreement and a GONE location stay absolute.
    if len(homographs) > GIT_INDEX_CEILING:
        reds += len(homographs) - GIT_INDEX_CEILING

    # The possessive bucket: a statement of the total, judged absolutely.  This
    # is the only part of the 437-line surface this checker judges, so it is the
    # one place the "N undeclared" number above is not the whole story.
    totals = []
    for sub in SCAN_ROOTS:
        base = os.path.join(root, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [
                d for d in dirnames if d not in (".git", "__pycache__", "node_modules")
            ]
            for name in filenames:
                if not name.endswith(SCAN_SUFFIXES):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if rel == SELF_REL:
                    continue
                try:
                    rows = _read(full).splitlines()
                except OSError:
                    continue
                for i, ln in enumerate(rows):
                    m = GATE_TOTAL.search(ln)
                    if not m:
                        continue
                    found, raw = spell(r"(?P<n>%s)" % NUM_ANY, m.group("n"))
                    # A statement of the total is judged against today only when
                    # nothing around it names a tree it was read on.  The window
                    # looks BACK one non-empty line and FORWARD the paragraph,
                    # because a heading is where the tree gets named:
                    # `**重记 pin 与门禁**（下一笔提交 85bebc4 上测得）` is the
                    # line above the paste, and without this the checker reddens
                    # a transcript for being a transcript.
                    window = "\n".join(
                        [rows[j].strip() for j in range(max(0, i - 2), i)]
                        + [ln]
                        + [r.strip() for r in rows[i + 1 : i + 3]]
                    )
                    token = record_token(window, root, resolve)
                    if token:
                        totals.append(
                            (rel, i + 1, found, raw, ln.strip()[:110], "record", token)
                        )
                        continue
                    totals.append((rel, i + 1, found, raw, ln.strip()[:110], "claim", None))
                    if found != derived:
                        reds += 1

    ledger = {
        "derived": derived,
        "declared": len(declared),
        "must_equal": n_must,
        "records": n_rec,
        "ok": n_ok,
        "reds": reds,
        "near_stage": considered,
        "undeclared": len(undeclared),
        "homographs": len(homographs),
        "totals": len(totals),
        "total_reds": sum(1 for t in totals if t[5] == "claim" and t[2] != derived),
    }
    out.append("")
    if homographs:
        out.append(
            "check_stage_count: %d candidate(s) are git's `required: N stage(s)` -- "
            "the paths a change touches, not the gate's stages.  A candidate is a "
            "claim about the gate, so each one is a red." % len(homographs)
        )
        for h in homographs:
            out.append("  HOMOGRAPH %s" % h)
    else:
        out.append(
            "check_stage_count: no candidate is git's `required: N stage(s)`."
        )
    if totals:
        out.append("")
        n_claims = sum(1 for t in totals if t[5] == "claim")
        n_recs = len(totals) - n_claims
        out.append(
            "check_stage_count: %d line(s) say how many stages the gate HAS "
            "(the possessive form); %d judged as claims, %d exempt as records "
            "of the tree they name. %d claim(s) disagree with %d."
            % (len(totals), n_claims, n_recs, ledger["total_reds"], derived)
        )
        for rel, line, found, raw, text, kind, token in totals:
            mark = "ok      "
            if kind == "claim" and found != derived:
                mark = "MISMATCH"
            elif kind == "record":
                mark = "record  "
            out.append(
                "  %s  %s:%d  spells %s  %s-- %s"
                % (
                    mark,
                    rel,
                    line,
                    raw,
                    ("[tree %s] " % token) if token else "",
                    text,
                )
            )
    out.append(
        "check_stage_count: %s derives %d stage(s); %d location(s) declared "
        "(%d must-equal, %d record); %d agree, %d red(s)."
        % (GATE_REL, derived, len(declared), n_must, n_rec, n_ok, reds)
    )
    out.append(
        "check_stage_count: the tree spells a number next to a stage word at %d "
        "location(s); %d of them are not declared here.  This check does not judge "
        "those -- it counts them, so the hole is a number and not a silence."
        % (considered, len(undeclared))
    )
    if undeclared:
        out.append(
            "check_stage_count:   first undeclared: %s" % ", ".join(undeclared[:8])
        )
    return (1 if reds else 0), out, ledger


def token_census(root):
    """Split every `stage`/`stages` token by the phrase it sits in.

    Context, not a verdict: these tokens are not "a number written down", so
    this section does not move the exit code.

    It exists because "the gate's stages" was the RESIDUAL of the earlier
    census -- everything that did not match a non-gate signature was counted as
    the gate's, which is the same as saying "I found no other meaning", which is
    the disease this file was written to treat.  A signature can be stated and
    falsified; a residual cannot.

    Known boundary, stated rather than hidden: the narrower a signature, the
    more it misses, and the wider, the more it mislabels.  Two real gate-stage
    tokens fall outside the signatures below -- the comment in tools/gate.sh
    reading "print the stages that change forces", and the line in
    tools/check_line_refs.py reading "The gate stage asserts DENOMINATORS".  A
    sentence saying what a gate stage asserts landed in the bucket for tokens
    with no denominator to assert anything about.
    """
    git_index, gate_stage, rest = [], [], []
    sig_lines = {n: 0 for n, _ in GATE_STAGE_PHRASES}
    sig_tokens = {n: 0 for n, _ in GATE_STAGE_PHRASES}
    for sub in SCAN_ROOTS:
        base = os.path.join(root, sub)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [
                d for d in dirnames if d not in (".git", "__pycache__", "node_modules")
            ]
            for name in filenames:
                if not name.endswith(SCAN_SUFFIXES):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if rel == SELF_REL:
                    continue
                try:
                    rows = _read(full).splitlines()
                except OSError:
                    continue
                for i, ln in enumerate(rows):
                    git_spans = [g.span() for g in GIT_INDEX_STAGE.finditer(ln)]
                    git_spans += [g.span() for g in GIT_VERB_STAGE.finditer(ln)]
                    gate_spans = [
                        m.span() for _, p in GATE_STAGE_PHRASES for m in p.finditer(ln)
                    ]
                    tokens = list(STAGE_TOKEN.finditer(ln))
                    # A signature can match a line and contain NONE of the
                    # tokens it claims.  `--only` is a flag and never holds the
                    # word; `STAGE_SPECS` is upper case and the token pattern is
                    # not.  Counting matched LINES would give 69 and 42 for
                    # those two, which is a number about lines wearing the label
                    # of a number about words.
                    for n, p in GATE_STAGE_PHRASES:
                        if p.search(ln):
                            sig_lines[n] += 1
                            sp = [q.span() for q in p.finditer(ln)]
                            sig_tokens[n] += sum(
                                1
                                for t in tokens
                                if any(s <= t.start() and t.end() <= e for s, e in sp)
                            )
                    for m in tokens:
                        where = "%s:%d col=%d" % (rel, i + 1, m.start())
                        if any(s <= m.start() and m.end() <= e for s, e in git_spans):
                            git_index.append(where)
                        elif any(s <= m.start() and m.end() <= e for s, e in gate_spans):
                            gate_stage.append(where)
                        else:
                            rest.append(where)
    per_sig = [(n, sig_lines[n], sig_tokens[n]) for n, _ in GATE_STAGE_PHRASES]
    return git_index, gate_stage, rest, per_sig


def self_test():
    """Move the derived side and watch which declared kind reddens.

    Both halves are read here, because either half alone cannot tell "it is
    comparing" from "it reports everything":

      * a `must-equal` location that still spells the old number must REDDEN;
      * a `record` location that still spells the old number must stay GREEN.
    """
    root = tempfile.mkdtemp(prefix="stage-count-selftest-")
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    os.makedirs(os.path.join(root, "tools"), exist_ok=True)
    os.makedirs(os.path.join(root, "docs"), exist_ok=True)
    with open(os.path.join(root, GATE_REL), "w", encoding="utf-8") as fh:
        fh.write(
            'STAGE_SPECS=(\n  "a|first|stage_a"\n  "b|second|stage_b"\n'
            '  "c|third|stage_c"\n)\n'
        )
    with open(os.path.join(root, "docs", "say.md"), "w", encoding="utf-8") as fh:
        fh.write(
            "三个阶段，任一失败即整体失败\n"
            "记录：当时三个阶段全绿，出处是那一次调用的逐字输出\n"
        )

    synthetic = [
        ("must-equal", "docs/say.md", r"个阶段，任一失败即整体失败", None, None),
        (
            "record",
            "docs/say.md",
            r"记录：当时.+个阶段全绿",
            None,
            "a synthetic ledger line: it says what the count was, not what it is",
        ),
    ]

    failures, led0, led1, lines1 = [], None, None, []

    # A homograph control.  This tree uses one character for "branch"; it was in
    # the stage-word alternation, and that single unvalidated alternate
    # manufactured 107 of 288 candidates and two declarations.  Undoing the
    # removal must not be quiet, so a word carrying it is asserted NOT to be a
    # candidate here.
    if N_NEAR_STAGE.search("\u6211\u4eec\u652f\u6301\u4e09\u79cd\u5e73\u53f0"):
        failures.append(
            "the branch character is not a stage word: that word must not be a candidate"
        )
    try:
        derived, _ = derive(root)
        rc0, lines0, led0 = scan(root, derived, synthetic)
        if rc0 != 0:
            failures.append(
                "with derived=%d nothing should be red, got rc=%d:\n%s"
                % (derived, rc0, "\n".join(lines0))
            )
        if led0["must_equal"] != 1 or led0["records"] != 1 or led0["ok"] != 1:
            failures.append("the synthetic declarations did not land: %r" % (led0,))

        rc1, lines1, led1 = scan(root, derived + 1, synthetic)
        if rc1 != 1:
            failures.append(
                "moving the derived side to %d must redden the must-equal location, "
                "got rc=%d:\n%s" % (derived + 1, rc1, "\n".join(lines1))
            )
        if not any("MISMATCH" in ln for ln in lines1):
            failures.append("expected a MISMATCH line:\n%s" % "\n".join(lines1))
        if any("MISMATCH" in ln for ln in lines1 if "record" in ln):
            failures.append(
                "a record must never be counted as a mismatch:\n%s" % "\n".join(lines1)
            )
        if led1["records"] != 1 or led1["reds"] != 1:
            failures.append(
                "exactly the must-equal location must redden, and the record must "
                "survive the move: %r" % (led1,)
            )
    except Exception as exc:  # noqa: BLE001
        failures.append("the self-test could not measure: %s: %s" % (type(exc).__name__, exc))

    # The ceiling, in three states.  A ceiling that only ever reads the number
    # it was pinned at is a constant with extra steps: what makes it a ceiling
    # is that `above` reddens and `at` does not, and both have to be measured or
    # the first branch that gets deleted looks like both of them.
    ceiling_root = tempfile.mkdtemp(prefix="stage-count-ceiling-")
    atexit.register(shutil.rmtree, ceiling_root, ignore_errors=True)
    ceiling_cases = []
    for count in (GIT_INDEX_CEILING, GIT_INDEX_CEILING + 1):
        # One root per case: two files under one root add up, and a case whose
        # neighbours contribute to its count is a case about the sum.
        case_root = os.path.join(ceiling_root, "case%d" % count)
        os.makedirs(os.path.join(case_root, "tools"), exist_ok=True)
        os.makedirs(os.path.join(case_root, "docs"), exist_ok=True)
        with open(os.path.join(case_root, GATE_REL), "w", encoding="utf-8") as fh:
            fh.write('STAGE_SPECS=(\n  "a|first|stage_a"\n)\n')
        rel = "docs/stg%d.md" % count
        with open(os.path.join(case_root, rel), "w", encoding="utf-8") as fh:
            fh.write("".join("run said required: %d stage(s)\n" % n for n in range(count)))
        ceiling_cases.append((count, case_root))
    try:
        for count, case_root in ceiling_cases:
            cderived, _ = derive(case_root)
            rc, lines, led = scan(case_root, cderived, [])
            ok = (rc == 0) if count <= GIT_INDEX_CEILING else (rc == 1)
            if not ok:
                failures.append(
                    "%d homograph(s) against a ceiling of %d must be rc=%d, got rc=%d"
                    % (count, GIT_INDEX_CEILING, 0 if count <= GIT_INDEX_CEILING else 1, rc)
                )
            if led["homographs"] != count:
                failures.append(
                    "the ledger must count %d homograph(s), it counted %d"
                    % (count, led["homographs"])
                )
    except Exception as exc:  # noqa: BLE001
        failures.append(
            "the ceiling self-test could not measure: %s: %s" % (type(exc).__name__, exc)
        )

    # The possessive bucket, in the two directions that make it a rule rather
    # than a grep: a bare wrong total reddens, and the SAME wrong total with a
    # tree named beside it does not.  Without the second case the rule would
    # redden every transcript in the tree, which is what the 422 undeclared
    # locations mostly are.
    total_root = tempfile.mkdtemp(prefix="stage-count-total-")
    atexit.register(shutil.rmtree, total_root, ignore_errors=True)
    os.makedirs(os.path.join(total_root, "tools"), exist_ok=True)
    os.makedirs(os.path.join(total_root, "docs"), exist_ok=True)
    with open(os.path.join(total_root, GATE_REL), "w", encoding="utf-8") as fh:
        fh.write('STAGE_SPECS=(\n  "a|first|stage_a"\n  "b|second|stage_b"\n)\n')
    # The resolver is injected here on purpose.  These cases are about the
    # DECISION -- does this window name a tree? -- and making them depend on
    # this repository's object database would mean a case that stops measuring
    # when a commit is garbage-collected or when the test runs on a shallow
    # clone.  What the resolver itself does is measured separately, below, on
    # tokens that exist and tokens that do not.
    REAL_TOKEN = "a1b2c3d"
    FAKE_TOKEN = "deadbee"

    def resolve(tok):
        return tok == REAL_TOKEN

    total_cases = [
        ("a wrong total is a claim", "docs/claim.md", "`tools/gate.sh` 的 7 个阶段全过\n", True),
        (
            "the same total with a RESOLVING tree beside it is a record",
            "docs/record.md",
            "**重记门禁**（下一笔提交 %s 上测得）：`tools/gate.sh` 的 7 个阶段全过\n" % REAL_TOKEN,
            False,
        ),
        (
            # The defect this rule was written to fix, kept as a case: a token
            # with the SHAPE of a revision is not a tree.  `abc1234` is not a
            # commit here, and before the resolver this line was exempt.
            "a token that does NOT resolve does not excuse the total",
            "docs/forged.md",
            "**重记门禁**（下一笔提交 %s 上测得）：`tools/gate.sh` 的 7 个阶段全过\n" % FAKE_TOKEN,
            True,
        ),
        ("a correct total is neither", "docs/right.md", "`tools/gate.sh` 的 2 个阶段\n", False),
    ]
    try:
        tderived, _ = derive(total_root)
        for name, rel, text, want_red in total_cases:
            with open(os.path.join(total_root, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
            rc, lines, led = scan(total_root, tderived, [], resolve=resolve)
            got_red = rc != 0
            if got_red != want_red:
                failures.append(
                    "%s: expected rc=%s, got rc=%d (ledger totals=%r)"
                    % (name, "1" if want_red else "0", rc, led.get("total_reds"))
                )
            os.remove(os.path.join(total_root, rel))
    except Exception as exc:  # noqa: BLE001
        failures.append(
            "the total self-test could not measure: %s: %s" % (type(exc).__name__, exc)
        )

    # The resolver, measured against the real repository rather than a stub.
    # A checker that exempts on a shape was the defect; a self-test that only
    # ever says yes to its own stub would be the same defect wearing a test.
    # `HEAD` exists everywhere this runs; a 40-character run of `d` does not.
    try:
        head_ok = _resolves_in("HEAD", REPO_ROOT)
        fake_ok = _resolves_in("d" * 40, REPO_ROOT)
        if not head_ok:
            failures.append("the resolver says HEAD does not resolve; it cannot measure")
        if fake_ok:
            failures.append(
                "the resolver says a nonexistent 40-char token resolves; it is a shape test"
            )
        picked = record_token("（在 commit %s 上测得）" % ("d" * 40), REPO_ROOT)
        if picked is not None:
            failures.append(
                "record_token accepted a shape that does not resolve: %r" % picked
            )
    except Exception as exc:  # noqa: BLE001
        failures.append(
            "the resolver self-test could not measure: %s: %s" % (type(exc).__name__, exc)
        )

    print("check_stage_count --self-test")
    if failures:
        for ln in failures:
            print("  FAILED  %s" % ln)
        print("check_stage_count: self-test FAILED (%d)" % len(failures))
        return 1
    print(
        "  ok   derived=%d: %d must-equal location agrees, %d record exempt, 0 red"
        % (led0["derived"], led0["ok"], led0["records"])
    )
    print(
        "  ok   derived=%d: %d must-equal location reddens, %d record does not"
        % (led1["derived"], led1["reds"], led1["records"])
    )
    if not total_cases:
        print("check_stage_count: self-test FAILED -- no cases", file=sys.stderr)
        return 1
    print("check_stage_count: self-test OK (%d cases)" % len(total_cases))
    return 0


def main(argv):
    if "--self-test" in argv:
        return self_test()

    forced = os.environ.get(DERIVED_ENV)
    if forced is not None:
        if not forced.isdigit():
            print("check_stage_count: %s=%r is not a number" % (DERIVED_ENV, forced))
            return 2
        derived = int(forced)
        stderr = ""
        print(
            "check_stage_count: ★ the derived side was FORCED to %d by %s -- this run "
            "did not read %s, so its verdict is about nothing in this tree."
            % (derived, DERIVED_ENV, GATE_REL)
        )
    else:
        try:
            derived, stderr = derive(REPO_ROOT)
        except RuntimeError as exc:
            print("check_stage_count: could not measure: %s" % exc)
            print("check_stage_count: rc=2 -- this is the check failing, NOT a verdict")
            return 2

    try:
        rc, out, _ = scan(REPO_ROOT, derived)
    except Exception as exc:  # noqa: BLE001 -- a crash must not look like a verdict
        print("check_stage_count: could not measure: %s: %s" % (type(exc).__name__, exc))
        print("check_stage_count: rc=2 -- this is the check failing, NOT a verdict")
        return 2

    print(
        "check_stage_count: question = does the number you wrote down still equal "
        "the number there is?"
    )
    if stderr:
        print(
            "check_stage_count: the array's own expansions wrote %d line(s) to stderr "
            "(expected: $FAST is unset outside the gate); the count was still read."
            % len(stderr.splitlines())
        )
    for ln in out:
        print(ln)

    # Context, not a verdict: see token_census.  This section never moves rc.
    try:
        git_index, gate_stage, rest, per_sig = token_census(REPO_ROOT)
    except Exception as exc:  # noqa: BLE001
        print(
            "check_stage_count: the token census could not measure: %s: %s"
            % (type(exc).__name__, exc)
        )
    else:
        total = len(git_index) + len(gate_stage) + len(rest)
        print(
            "check_stage_count: the word itself, split by the phrase it sits in "
            "(context, not a verdict): %d token(s) -- git's index %d, the gate's "
            "stages %d, neither %d."
            % (total, len(git_index), len(gate_stage), len(rest))
        )
        print(
            "check_stage_count:   this counts the ASCII word only.  The candidate "
            "predicate above also matches the Chinese word for stage, so these "
            "tokens and those locations are two different word sets: a line can "
            "hold a candidate and no token here.  Printing the two side by side "
            "without saying so reads as two faces of one object."
        )
        for name, nlines, ntokens in per_sig:
            print(
                "check_stage_count:   %-12s matches %3d line(s) and holds %3d of the "
                "tokens it claims" % (name, nlines, ntokens)
            )
        print(
            "check_stage_count:   a signature that matches many lines and holds no "
            "token is a number about lines wearing the label of a number about words."
        )
        print(
            "check_stage_count:   the per-signature counts overlap -- one token can "
            "sit in two signatures' phrases -- while the split above is "
            "first-match-wins, so they do not sum to the gate's-stages count."
        )
        print(
            "check_stage_count:   boundary: two real gate-stage tokens sit outside "
            "every signature above -- the comment in tools/gate.sh about the stages "
            "a change forces, and the line in tools/check_line_refs.py about what a "
            "gate stage asserts.  Narrower misses more, wider mislabels more, and "
            "the corpus does not say how wide."
        )
    if rc:
        print("check_stage_count: FAILED")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
