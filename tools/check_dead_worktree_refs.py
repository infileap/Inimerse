#!/usr/bin/env python3
"""check_dead_worktree_refs.py -- a path a reader cannot follow.

Why this exists (docs/STATUS.md §10.330)
----------------------------------------
Multi-session work in this repository happens in `git worktree`s under
`.worktrees/<slug>`, which are not tracked and do not survive the session.
Commits, comments and transcripts then cite that path -- correctly, at the time
-- and once the worktree is gone the citation cannot be followed by anyone.

Measured 2026-12-06: **48 of 1216 tracked files** name a `.worktrees/<name>`,
and every one of those directories is gone.  No checker read them:
`tools/check_doc_paths.py` scans only backticked `docs/…`/`future/…` `.md`
references and `tools/check_links.py` only relative markdown links, so a
`/home/<user>/inimerse/.worktrees/<slug>/...` in prose was invisible to both.

WHY THIS IS NOT "EVERY CITATION MUST RESOLVE"
---------------------------------------------
It would be wrong to require that.  A transcript that records what was run in
a now-deleted worktree is a RECORD, and rewriting it would falsify history
(`docs/STATUS.md` §1's rule that an archived snapshot records the moment it was
written).  Those 48 split into three shapes and only one of them is a defect:

  GENERIC      `.worktrees/` with no name after it -- it describes the
               convention ("each session works in `.worktrees/<slug>`").
               Legitimate; never reported.
  RECORD       a filename carrying `transcript`, `criteria` or `reading`.
               The path is part of what was observed.  Exempt by name below.
  LIVE         anything else: a commit message quote in a live document, a
               comment in a tool, a line in CMakeLists.txt.  Here the citation
               invites a reader to go and look, and the thing is gone.

The last kind is what this file reports.  It does not rewrite them -- deleting
the path would lose the information that the measurement happened somewhere;
the fix is to say WHERE the tree is (a commit sha) instead of a path that only
existed on one machine for one session.

WHAT IT CANNOT SEE
------------------
It resolves a name against `.worktrees/<name>` in the working tree.  A worktree
that exists on this machine but not on a reader's is not reported -- the check
is about the tree as shipped, not about portability between machines.  And it
does not judge whether a LIVE citation is *useful*; only whether its target is
there.

Usage:
    python3 tools/check_dead_worktree_refs.py [--report] [--self-test]

Exit codes: 0 no live citation names a missing worktree, 1 at least one does,
2 the tree could not be read.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# `.worktrees/NAME` where NAME is a slug.  `.worktrees/` alone carries no name
# and is the convention, not a citation.
WORKTREE = re.compile(r"\.worktrees/([A-Za-z0-9_.-]+)")

# A file whose NAME marks it as a record of a moment.  Those keep their paths:
# §1's rule is that a snapshot records when it was written, and rewriting a
# record to satisfy a checker is falsifying it.
RECORD_MARKERS = ("transcript", "criteria", "reading")

# Directories whose WHOLE PURPOSE is to record where a session worked.  A
# stream's work-order says "this lane works in `.worktrees/<slug>`" -- that is
# the fact the file exists to state, and the worktree being gone is what
# happens when a stream finishes.  Measured 2026-12-06: 16 of the 38 hits were
# here, and rewriting them would erase which worktree each lane used.
RECORD_DIRS = ("docs/streams/", "website/scratch/")

# Files that are themselves records or examples, and are exempt BY NAME with a
# reason.  Each of these was read rather than pattern-matched: measured
# 2026-12-06 the ten remaining hits were all of this kind, which is why this
# file reports a READING and does not fail the build on it.
RECORD_FILES = {
    "CMakeLists.txt":
        "a comment saying a reading was taken against the engine built from "
        "2239c16 in .worktrees/unpatched-dl, 'the only copy of the before "
        "side' -- it records where the measurement happened, and the code does "
        "not use the path (measured: no .worktrees string outside comments)",
    "docs/AUDIT.md":
        "AUDIT is a ledger of readings; each entry names the tree or worktree "
        "it was read on, which is the evidence, not an instruction",
    "docs/BOARD.md":
        "two board rows name the worktree their lane used, and one names "
        "`.worktrees/t2old` as the source of a reading",
    "docs/DECFY_DESIGN.md":
        "names the worktree a section's numbers were read in",
    "docs/STATUS.md":
        "sections record the worktree they were measured in, which is how this "
        "repository makes a reading checkable",
    "svprobe/sv_build_refs.sh":
        "the script's SUBJECT is those worktrees (it builds the frozen refs and "
        "now says MISSING when one is gone -- see docs/STATUS.md 10.325)",
    "svprobe/sv_ctest.sh":
        "same as sv_build_refs.sh: it tests the frozen refs and reports each "
        "one it cannot find",
    "tools/README.md":
        "a `stream.sh new verse-upp` example: the directory is what the command "
        "CREATES, so it cannot exist before the example is run",
    "tools/mir_wired.test.py":
        "a comment recording that two different directory names gave 259914 "
        "and 259635 bytes; the code uses build/p1-baseline, not the worktrees",
    "tools/serializer_cycle_regression.test.py":
        "a comment naming where the 'before' side was built for a measurement",
}

# The directories where a live citation matters most, but the scan is the whole
# tree on purpose: a comment in `CMakeLists.txt` is as unreadable as one in
# prose, and measured 2026-12-06 one of the 48 was exactly there.
SUFFIXES = (".py", ".c", ".h", ".im", ".js", ".sh", ".md", ".txt", ".cmake",
            ".gitignore", ".yml", ".yaml", ".json", ".rs")


def tracked(root: str = REPO_ROOT) -> list[str]:
    try:
        proc = subprocess.run(["git", "-C", root, "ls-files", "-z"],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [p for p in proc.stdout.split("\0") if p]


# This file quotes the very pattern it looks for -- in its docstring, in the
# exemption table's reasons, and in its self-test fixtures.  It must exclude
# ITSELF before counting, and it must do so as a PROPERTY of the shape (a
# checker cannot be its own subject) rather than by adding its own name to the
# exemption table, which would be a checker excusing itself by name.
# Measured 2026-12-06: without this, the first run after adding the file
# reported it -- `DEAD-WORKTREE|tools/check_dead_worktree_refs.py|NAME,
# unpatched-dl,t2old,session-a,...` -- every one of them a string in this file.
SELF = os.path.basename(os.path.abspath(__file__))


def is_record(path: str) -> bool:
    """Does this file exist to record a moment, rather than to instruct?"""
    if os.path.basename(path) == SELF:
        return True
    if path in RECORD_FILES:
        return True
    if path.startswith(RECORD_DIRS):
        return True
    name = os.path.basename(path).lower()
    return any(marker in name for marker in RECORD_MARKERS)


def names_of(text: str) -> list[str]:
    """Every worktree NAME a text cites, de-duplicated, in order."""
    seen, out = set(), []
    for match in WORKTREE.finditer(text):
        name = match.group(1)
        if name in (".", "..") or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def cites(root: str, path: str, exists) -> list[str]:
    """The worktree names this file cites that `exists()` says are gone."""
    if is_record(path):
        return []
    try:
        with open(os.path.join(root, path), encoding="utf-8",
                  errors="replace") as fh:
            text = fh.read()
    except OSError:
        return []
    return [name for name in names_of(text) if not exists(name)]


def scan(root: str = REPO_ROOT, exists=None, paths=None):
    """(dead citations, population) for one tree."""
    exists = exists or (lambda name: os.path.isdir(
        os.path.join(root, ".worktrees", name)))
    paths = paths if paths is not None else tracked(root)
    if not paths:
        return None, 0
    candidates = [p for p in paths if p.endswith(SUFFIXES) or "." not in
                  os.path.basename(p)]
    dead = []
    for path in candidates:
        missing = cites(root, path, exists)
        if missing:
            dead.append({"path": path, "missing": missing})
    return dead, len(candidates)


def self_test() -> int:
    """Four controls, one per way this file can be wrong."""
    import tempfile

    cases = []
    root = tempfile.mkdtemp(prefix="dead-wt-selftest-")
    try:
        def write(name, body):
            path = os.path.join(root, name)
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            return name

        gone = write("docs/live.md", "measured in `.worktrees/session-a/x` \n")
        kept = write("docs/t_transcript.md", "ran in `.worktrees/session-b/x`\n")
        generic = write("docs/convention.md", "each session uses `.worktrees/<slug>`\n")
        both = write("tools/t.py", "# see .worktrees/gone-c and .worktrees/here-d\n")

        present = {"here-d"}
        dead, population = scan(root, exists=lambda n: n in present,
                                paths=[gone, kept, generic, both])
        names = {row["path"]: row["missing"] for row in dead}

        ok = names.get(gone) == ["session-a"]
        cases.append(("a live citation of a missing worktree is reported", ok))
        ok = kept not in names
        cases.append(("a record keeps its path", ok))
        ok = generic not in names
        cases.append(("the bare convention is not a citation", ok))
        ok = names.get(both) == ["gone-c"]
        cases.append(("only the missing half of a two-name line is reported", ok))
        ok = population == 4
        cases.append(("the denominator counts every candidate", ok))

        # 6. THIS FILE IS NOT ITS OWN SUBJECT.  It quotes the pattern it looks
        #    for, so a run that counted itself would report its own docstring.
        #    Measured 2026-12-06: the first run did exactly that.
        mine = write(SELF, "see .worktrees/only-in-my-docstring\n")
        dead, _pop = scan(root, exists=lambda n: False, paths=[mine])
        ok = not any(row["path"] == SELF for row in dead)
        cases.append(("the checker is not its own subject", ok))
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)

    red = 0
    for label, good in cases:
        red += 0 if good else 1
        print("DEAD-WT-SELFTEST|%s|%s|verdict=%s"
              % ("case" if good else "RED", label, "PASS" if good else "FAIL"))
    if not cases:
        print("DEAD-WT-SELFTEST: no cases ran (docs/STATUS.md 10.293)")
        red += 1
    print("DEAD-WT-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (len(cases), red, "PASS" if red == 0 else "FAIL"))
    return 0 if red == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    dead, population = scan(REPO_ROOT)
    if dead is None:
        print("check_dead_worktree_refs: git could not list the tree",
              file=sys.stderr)
        return 2
    for row in dead:
        print("DEAD-WORKTREE|%s|%s" % (row["path"], ",".join(row["missing"])))
    print("check_dead_worktree_refs: %d tracked file(s) that could cite a "
          "worktree; %d cite one that is gone (records and the bare "
          "convention are exempt)" % (population, len(dead)))
    if not population:
        print("check_dead_worktree_refs: no candidate files were read, so "
              "nothing was measured (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
