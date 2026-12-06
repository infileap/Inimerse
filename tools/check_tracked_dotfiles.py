#!/usr/bin/env python3
"""check_tracked_dotfiles.py -- a dotfile the repository tracks is not a tool.

Why this exists (docs/STATUS.md §10.322)
----------------------------------------
On 2026-11-28 a commit swept 33 debug copies into the repository:

    tools/.new283.py  tools/.old283.py  tools/.probe283.py ... .probe284d.py
    33 files, 488,916 bytes, every one TRACKED

They sat there for eight days.  They were not discovered by reading the tree --
they were discovered when a census of "which self-tests write the tree" was
finally pointed at the right path.

What makes them a defect rather than clutter is that this repository already
has the rule: a dot-prefixed name under `tools/` is NOT a tool.
`tools/check_empty_suites.py` excludes dotfiles from its population on purpose,
and `run_copy` DEPENDS on them being invisible to a `*.py` glob.  So a rule said
"these are not tools" while the tree tracked them, and every reader of `tools/`
-- human or script -- had to step around a set of files that had no business
existing.

The guard that was missing
--------------------------
Nothing in this repository asks "is this tracked file something the tree's own
conventions say should not be tracked".  `check_orphan_fixtures.py` asks the
opposite direction (a fixture nothing runs) and a dotfile is invisible to it by
design -- it globs `*.py`.  `check_shared_tmp.py` asks about artifacts a test
BUILDS, not about what git tracks.

So this checker asks one question, and only one:

    Is there a tracked path whose final component starts with a dot,
    in a directory where the tree's conventions say dotfiles are not content?

What it does NOT claim
----------------------
A dotted name is not automatically wrong.  `.github/workflows`, `.gitignore`,
`.gitkeep` and `.gitattributes` are dotfiles the repository needs, and they are
EXEMPT below by name.  The exemption list is the whole of the judgement: this
file does not try to decide whether some new dotfile is legitimate, it refuses
to guess and reports an unlisted one so a human adds a line here with a reason.
A checker that guessed would be the thing this family keeps catching.

Measured 2026-12-06, the tree this was added to: 0 offenders.  The guard is
here BEFORE the next one, which is the only time it can be.

Usage:
    python3 tools/check_tracked_dotfiles.py [--report] [--self-test]
                                            [--rev REV]

Exit codes: 0 no unlisted tracked dotfile, 1 at least one, 2 the tree could not
be read.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Dotfiles the repository needs.  Each entry is a NAME (a final path component)
# or a DIRECTORY prefix ending in "/".  The reason is quoted so an exemption is
# a sentence rather than a name -- the shape §10.310 used for its exclusion
# table, and the reason it gives: a name with no reason is a name nobody can
# re-check.
EXEMPT_NAMES = {
    ".gitignore": "the repository's own ignore rules; tracked by definition",
    ".gitkeep": "an empty file that keeps a directory in the tree; git has no "
                "other way to track a directory",
    ".gitattributes": "line-ending and diff rules; tracked by definition",
    ".editorconfig": "editor settings shared by the tree",
    ".gitmodules": "submodule registry",
}
EXEMPT_PREFIXES = {
    ".github/": "CI and issue templates live under a dotted directory by "
                "convention, and GitHub requires that exact name",
    ".dshm-pr/": "the plugin marketplace's pull-request scratch, tracked "
                 "deliberately (see docs/STATUS.md)",
}

# Where a dotfile is a finding.  The first version scoped this to `tools/`
# with the reasoning that widening it "would report docs/.foo for reasons this
# file has no argument for".  That reasoning was wrong in one direction and
# right in the other, and the measurement settled it (2026-12-06, §10.324):
#
#   measured -- the whole tree, with the exemptions below, held ZERO dotted
#   paths outside `tools/`.  So widening the scope adds no finding today, and
#   the claim "the convention is only written down for tools/" was describing
#   MY reasoning, not the tree's contents.
#
# The argument that survives is the weaker, true one: a dotted name anywhere is
# not content by the same reasoning, and the exemptions are the whole of the
# judgement either way.  So the scope is the repository, and every directory
# gets the same rule.  A new `docs/.scratch/` is now a finding rather than
# invisible, which is the behaviour I wanted and had talked myself out of.
SCOPE_PREFIXES = ("",)


def tracked(rev: str | None = None) -> list[str]:
    """Every path git tracks, optionally at `rev`."""
    if rev:
        args = ["git", "-C", REPO_ROOT, "ls-tree", "-r", "--name-only", "-z", rev]
    else:
        args = ["git", "-C", REPO_ROOT, "ls-files", "-z"]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [path for path in proc.stdout.split("\0") if path]


def exempt(path: str) -> str | None:
    """The reason this path is allowed to be dotted, or None."""
    name = path.rsplit("/", 1)[-1]
    for prefix, reason in EXEMPT_PREFIXES.items():
        if path.startswith(prefix):
            return reason
    return EXEMPT_NAMES.get(name)


def offenders(paths: list[str]) -> list[dict]:
    """Tracked paths in scope whose final component starts with a dot."""
    found = []
    for path in paths:
        if not path.startswith(SCOPE_PREFIXES):
            continue
        # EVERY component below the scope root, not only the last one.  A
        # directory named `tools/.cache/` is the same defect as a file named
        # `tools/.probe.py`: both are dotted entries the tree's convention says
        # are not content.  The first version of this function looked only at
        # the final component, so `tools/.cache/lot.py` passed.
        prefix = next(p for p in SCOPE_PREFIXES if p == "" or path.startswith(p))
        rest = path[len(prefix):]
        components = [c for c in rest.split("/") if c]
        dotted = [c for c in components if c.startswith(".")]
        if not dotted:
            continue
        if exempt(path):
            continue
        found.append({"path": path, "dotted": dotted[0]})
    return found


def scan(rev: str | None = None):
    """(offenders, population size) for one revision of the tree."""
    paths = tracked(rev)
    if not paths:
        return None, 0
    in_scope = [p for p in paths if p.startswith(SCOPE_PREFIXES)]
    return offenders(paths), len(in_scope)


def _git(*args: str) -> int:
    return subprocess.run(["-C", REPO_ROOT, *args],
                          capture_output=True, text=True).returncode


def self_test() -> int:
    """The classifier on known paths, and the reader on a known revision.

    Three controls, one per way this file can be wrong:

      * a dotted tracked path in scope with no exemption -> a finding;
      * a dotted tracked path WITH an exemption          -> not a finding;
      * a dotted name OUTSIDE the scope                  -> not a finding.

    And the reader is exercised on a real revision whose answer is known: the
    commit that carried the 33 files (`e2d3539d`), where the check MUST find
    them.  A self-test that only tested the classifier could not tell a reader
    that stopped reading from a tree with nothing in it (§10.315).
    """
    cases = [
        ("a dotted file in tools/ with no exemption is a finding",
         ["tools/.probe.py"], 1),
        ("an exempted dotted name is not a finding",
         ["tools/.gitignore"], 0),
        # This case FLIPPED when the scope widened (§10.324).  It used to
        # assert that docs/.probe.md was not a finding, which was a claim about
        # the old scope in the shape of a claim about the rule.  The rule now
        # covers the repository, so a dotted name under docs/ IS a finding --
        # and the case is kept, flipped, rather than deleted: a deleted case
        # would leave the widening untested.
        ("a dotted name under docs/ is a finding now that the scope is the tree",
         ["docs/.probe.md"], 1),
        ("an exempted dotted name under docs/ is still not a finding",
         ["docs/.gitignore"], 0),
        ("an ordinary file is not a finding",
         ["tools/check_foo.py"], 0),
        ("an exempted dotted PREFIX is not a finding",
         [".github/workflows/x.yml"], 0),
        ("a dotted DIRECTORY in tools/ is a finding too",
         ["tools/.cache/lot.py"], 1),
    ]
    red = 0
    for label, paths, want in cases:
        got = len(offenders(paths))
        ok = got == want
        red += 0 if ok else 1
        print("TRACKED-DOTFILE-SELFTEST|%s|expected=%d|got=%d|verdict=%s"
              % ("case" if ok else "RED", want, got, "PASS" if ok else "FAIL"))
        print("     %s" % label)

    # The reader, on the revision that carried the 33 files.
    THE_COMMIT = "e2d3539d"
    found, population = scan(THE_COMMIT)
    if found is None:
        print("TRACKED-DOTFILE-SELFTEST|RED|case=the-reader-reads-a-known-revision"
              "|expected=a list|got=None|verdict=FAIL")
        print("     the revision %s could not be read" % THE_COMMIT)
        red += 1
    else:
        ok = len(found) == 33
        red += 0 if ok else 1
        print("TRACKED-DOTFILE-SELFTEST|%s|case=the-reader-reads-a-known-revision"
              "|expected=33|got=%d|verdict=%s"
              % ("case" if ok else "RED", len(found), "PASS" if ok else "FAIL"))
        print("     %s carried 33 dotted tools/ paths and the reader finds them"
              % THE_COMMIT)

    total = len(cases) + 1
    # A suite that runs no cases reports success by arithmetic alone
    # (docs/STATUS.md 10.293).  This guard is what makes an EMPTIED table red
    # rather than green: the population census probes it by emptying `cases`
    # and requires a non-zero exit, and before this line existed the tool
    # printed `cases=1` with the table gone (measured 2026-12-06).
    if not cases:
        print("TRACKED-DOTFILE-SELFTEST|RED|case=no-classifier-cases|"
              "expected=at-least-one|got=0|verdict=FAIL")
        print("     the case table is empty, so nothing was measured")
        red += 1
    verdict = "PASS" if red == 0 else "FAIL"
    print("TRACKED-DOTFILE-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (total, red, verdict))
    return 0 if red == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--rev", default=None)
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    found, population = scan(args.rev)
    if found is None:
        print("check_tracked_dotfiles: git could not list the tree%s"
              % (" at %s" % args.rev if args.rev else ""), file=sys.stderr)
        return 2
    for row in found:
        print("TRACKED-DOTFILE|%s|no exemption in this file names it" % row["path"])
    print("check_tracked_dotfiles: %d tracked path(s) in the tree; %d dotted "
          "without an exemption" % (population, len(found)))
    if not population:
        # A denominator of zero is not a pass: it means the reader found no
        # tools/ paths at all, which is a fact about the reader.
        print("check_tracked_dotfiles: no tracked paths were read, so nothing "
              "was measured (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
