#!/usr/bin/env python3
"""One answer to "which .im programs are the MIR censuses about?".

WHY THIS EXISTS

    Three tools sweep the same files:
      tools/mir_roundtrip.test.py   does the round trip preserve the program?
      tools/mir_wired.test.py       does the wired path produce the same bytes?
      tools/wasm_mir_cover.test.py  how much of the opcode set does it reach?

    Each had its own idea of the population, and the two that carry an
    explicit list carried it twice, word for word:

        IM_PATTERNS = ["vtest/*.im", "examples/**/*.im"]
        EXPECTED_UNCOMPILABLE = { ...eight names... }   x2

    Two identical copies are not yet a disagreement -- they are a
    disagreement waiting for the next edit.  Measured 2026-12-16 (§10.358):
    a ninth name was added to one copy and the other did not move, and the
    third tool (wasm_mir_cover) classifies rejections by MESSAGE instead, so
    it needed a third kind of amendment.  One fixture cost three edits in
    three idioms, and the middle one could not be satisfied at all --
    mir_wired compiles with a pinned BASELINE binary and calls a declaration
    stale when that older binary succeeds, which for a fixture about a NEW
    refusal is the opposite answer by construction.

WHAT THIS PROVIDES

    The two lists every one of those tools was open-coding, in one place.
    Importing them is the whole interface -- there is no logic here beyond
    that, because the moment this module starts deciding things it becomes a
    fourth opinion rather than the shared one.

    `report()` exists so a reader can see the population WITHOUT running a
    census: python3 tools/mir_corpus.py --report.

WHAT IT DOES NOT FIX

    * mir_wired's staleness check still cannot be satisfied by a fixture that
      must fail only on the NEW binary.  Sharing the list does not make that
      check true; it only makes all three tools agree about which names are
      declared.  STATUS 10.358 records why such a fixture belongs outside the
      population (an extension no glob matches) rather than on a list.
    * wasm_mir_cover still classifies by message.  That is a different
      question -- "why was this rejected" versus "which names did we expect to
      be rejected" -- and it is the RIGHT one for a census that must notice a
      rejection it did not anticipate.  Sharing the file list does not, and
      should not, replace it.

Usage:
    python3 tools/mir_corpus.py [--report]
"""
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# The programs the MIR censuses sweep.  A file matching one of these is in the
# population whether or not it compiles; what "it did not compile" MEANS is the
# business of each tool.
IM_PATTERNS = ["vtest/*.im", "examples/**/*.im"]
INIM_PATTERNS = ["*.inim", "projects/*.inim", "vtest/*.inim", "examples/**/*.inim"]

# Programs that are SUPPOSED not to compile: negative frontend tests, where the
# language is meant to reject them.  A compile failure outside this set is a
# corpus gap, and each tool names it as such.
#
# A file must NOT be added here to describe "fails only on the current binary".
# mir_wired compiles the corpus with a pinned baseline first and reports a
# declaration as stale when that binary succeeds -- measured 2026-12-16 on
# vtest/nil_not_assignable_v07, whose whole purpose was a refusal the baseline
# predates.  Such a fixture belongs outside the population (it now ships as
# .imt), not on this list.
EXPECTED_UNCOMPILABLE = {
    "vtest/be_removed_assign_v04.im",
    "vtest/be_removed_bare_v04.im",
    "vtest/be_removed_decl_v04.im",
    "vtest/finally_continue_control_flow_probe_v04.im",
    "vtest/finally_control_flow_probe_v04.im",
    "vtest/finally_goto_control_flow_probe_v04.im",
    "vtest/member_on_nonname_v06.im",
    "vtest/range_metadata_probe_v06.im",
}


def tracked(patterns):
    """The tracked paths matching `patterns`, sorted, from the repository.

    Same shape the three tools already used, kept here so the file list comes
    from `git ls-files` rather than from a glob over the working directory --
    an untracked scratch copy beside a fixture would otherwise join the
    population.
    """
    proc = subprocess.run(
        ["git", "ls-files", "--"] + list(patterns),
        cwd=str(REPO_ROOT), capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return []
    return sorted(set(x for x in proc.stdout.splitlines() if x))


def population():
    """(im files, inim files) the censuses are about."""
    return tracked(IM_PATTERNS), tracked(INIM_PATTERNS)


def disagreements():
    """Tools that still carry their own copy of a list this module owns.

    The defect this file exists for is a list written down twice; sharing it
    once is not the same as keeping it shared.  A tool that re-introduces a
    literal `EXPECTED_UNCOMPILABLE` (or its own `IM_PATTERNS`) has forked the
    answer again, and nothing else in the tree would notice -- the two copies
    would simply drift, which is exactly the state 10.358 measured.

    Returns [(tool, list-name)] for every forked copy.  A tool that imports
    from here assigns nothing, so it does not appear.
    """
    import re
    out = []
    here = Path(__file__).resolve()
    for path in sorted((REPO_ROOT / "tools").glob("*.py")):
        if path.resolve() == here:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Only the three tools that sweep this population are the subject.
        if "mir_corpus" not in text and not re.search(r"mir_(roundtrip|wired)", path.name) \
                and "wasm_mir_cover" not in path.name:
            continue
        for name in ("IM_PATTERNS", "INIM_PATTERNS", "EXPECTED_UNCOMPILABLE"):
            if re.search(r"^" + name + r"\s*=\s*[\[{]", text, re.M):
                out.append((path.name, name))
    return out


def main(argv):
    if "--check" in argv:
        forked = disagreements()
        print("MIR-CORPUS-CHECK|forked=%d" % len(forked))
        for tool, name in forked:
            print("MIR-CORPUS-FORKED|%s|%s|should-import-from-mir_corpus" % (tool, name))
        return 1 if forked else 0
    if "--report" in argv:
        ims, inims = population()
        print("MIR-CORPUS|im=%d|inim=%d|expected-uncompilable=%d"
              % (len(ims), len(inims), len(EXPECTED_UNCOMPILABLE)))
        for name in sorted(EXPECTED_UNCOMPILABLE):
            print("MIR-CORPUS-UNCOMPILABLE|%s|in-population=%s"
                  % (name, "yes" if name in ims else "NO"))
        return 0
    print(__doc__.strip().splitlines()[0])
    print("usage: python3 tools/mir_corpus.py --report")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))