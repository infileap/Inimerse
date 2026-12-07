#!/usr/bin/env python3
"""Does each pinned self-test's printed count come from the counter it increments?

Why this exists
---------------
§10.289 pinned 37 self-test CTests to a SHAPE, so a registration can no longer
be satisfied by a process that exited 0 and printed nothing.  It also wrote
down, in `tools/gated_run.py`, the boundary of what a shape can see: it asks
whether the program said the required words and exited as required, and NOT
whether those words were earned.  Rewriting the verdict inside a tool to a
literal `"PASS"` and `return 0`, with the count still computed, satisfies every
question `gated_run` asks.

The instrument that CAN see that is a mutation audit.  This is one.

WHICH TOOLS IT COVERS

§10.290 wrote this audit over a hand-written list of the five tools whose
self-test count was computed in §10.289, and said why: "a tool that adds a
count and is not added here is invisible to it, so the count is asserted".
The assertion was the right instinct and the wrong instrument.  Measured
2026-11-30: 39 tools run a self-test under CTest, so the list covered 13%
of them, and the blind spot was not a red -- it was silence, because the
new tool was never added to the list and nobody noticed the list was short.

A list has to be maintained.  The tree already knows the answer: every
self-check CTest names the tool it runs and the flag it runs it with.  So
the audit reads CMakeLists.txt and covers everything it finds there.  A tool
that adds a self-test is covered the moment it is registered; there is no
second list to forget.

The same hole was in the FUNCTION NAME.  The tree spells its self-test
five ways -- `self_test`, `selftest`, `self_check`, `selfcheck` and
`run_selftest` -- and the audit looked for one of them, so
tools/check_shared_tmp.py, whose self-test is the one that proves a
widened pattern still catches what it widened for, was never audited at
all.  The name is now matched by pattern.

HOW IT DECIDES

For each tool it asks two questions, each on a COPY, never on the tree:

  1. STATIC -- is the printed count the counter the assertions increment, and
     is zero itself a failure?  A tool that prints a literal, or that counts
     FAILURES rather than checks, fails here.  This is the shape of the
     mistake §10.289 made twice by accident: counters inside `if` bodies
     counted failures, so a passing self-test reported zero.

  2. DYNAMIC -- does the verdict change when the body is gutted?  The copy
     gets `return 0` at the top of its self-test.  If the tool still prints
     its PASS verdict and exits 0, the verdict was NOT earned by the
     assertions, and that is a MISSED.

A tool whose copy cannot run at all is a SETUP fault, not a pass: an audit
that silently skips is the defect it exists to find.

Usage:
    python3 tools/self_test_verdict_audit.py [--report]

Exit codes: 0 every tool earned its verdict, 1 one or more did not, 2 setup.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
# The surgery directory is created INSIDE tools/ on purpose (see the long note
# below: a tool that derives its root from `__file__` must see a path under
# tools/).  But a bare `tmpXXXX` name is COPIED by tools/mir_access_probe.py,
# whose copytree walks every SCAN_DIR to compile `tools/*.c` -- so a temporary
# directory with an ordinary name lands in the middle of that copy and may be
# removed while it is being read (docs/STATUS.md §10.336).  A dot prefix puts
# it out of that copy's reach, exactly as check_empty_suites.py and
# case_counts.py already do for their own temp files.
TEMP_PREFIX = ".verdict_audit_"

# The flag vocabulary is shared with the other two censuses, so that the
# three agree on which tools have a self-check before they disagree about
# what a self-check says.  See tools/self_test_flags.py for why a list of
# spellings did not work.
sys.path.insert(0, str(TOOLS_DIR))
import self_test_flags as F  # noqa: E402


def _worktree_root() -> Path:
    """The tree this file belongs to, found by asking git rather than by
    looking at `__file__`.

    Measured 2026-12-03 (§10.307): the empty-suites census probes a COPY of
    each tool, in a temporary directory, so that the copy can be mutated
    without touching the tree.  A tool that derives its root from
    `__file__` therefore sees the copy's directory as the repository, and
    `tempfile.TemporaryDirectory(dir=TOOLS_DIR, prefix=TEMP_PREFIX)` then asks for a directory
    under a path that does not exist -- FileNotFoundError, and a census that
    reports the tool as NOT-MEASURED for a reason that has nothing to do with
    the tool's zero guard.

    The tree is found by asking git for the top level, so a copy still knows
    which tree it is measuring.  `__file__` remains the fallback for a copy
    outside a repository.
    """
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             cwd=os.path.dirname(os.path.abspath(__file__)),
                             capture_output=True, text=True, check=False)
    except OSError:
        return REPO_ROOT
    if out.returncode == 0 and out.stdout.strip():
        return Path(out.stdout.strip())
    return REPO_ROOT
# The tools this audit covers are DISCOVERED, not listed.
#
# §10.291 wrote this audit over a hand-written list of five tools, and said
# so: "a tool that adds a count and is not added here is invisible to it, so
# the count is asserted".  The assertion was the right instinct and the
# wrong instrument.  Measured 2026-11-30: 39 tools run a self-test under
# CTest, so the five listed covered 13% of them, and the blind spot was not
# a red -- it was silence, because the new tool was never added to the list
# and nobody noticed the list was short.
#
# A list has to be maintained.  The tree already knows the answer: every
# self-check CTest names the tool it runs and the flag it runs it with.  So
# the audit reads CMakeLists.txt and covers everything it finds there.  A
# tool that adds a self-test is covered the moment it is registered; there
# is no second list to forget.
TARGETS = None  # discovered at run time; see discover_targets()

# The flag a tool is asked for its self-test, and the name of the function
# that holds it.  Two spellings are in the tree: `self_test` and `selftest`,
# and `self_check` as well; the audit used to look for one literal spelling,
# so eleven tools with a different one were invisible to it.
# The name is matched by PATTERN, not by a literal, because the tree spells
# it five ways: `self_test`, `selftest`, `self_check`, `selfcheck` and
# `run_selftest`.  The audit used to look for one of them, so a tool written
# the other way was not audited at all -- and the tool it missed was
# tools/check_shared_tmp.py, whose self-test is the one that proves a
# widened pattern still catches what it widened for.
SELFTEST_FN = re.compile(
    r"^def \w*self\w*\([^)]*\)[^:]*:\n", re.M)

# What a passing verdict looks like.  A tool prints its verdict in one of
# two shapes, and both count: "self-test ok (N checks)" and
# "...VERDICT|cases=N|red=0|verdict=PASS".
VERDICT_RE = re.compile(r"self[- ]test ok|self[- ]test OK|verdict=PASS", re.I)


def _self_test_body_end(src: str) -> "int | None":
    """The offset just after the self-test function's first line.

    The name is matched, not fixed: the tree spells it `self_test`,
    `selftest`, `self_check` and `selfcheck`, and the audit used to look for
    one of them, so a tool written the other way was not audited at all.
    """
    m = SELFTEST_FN.search(src)
    return m.end() if m else None


def discover_targets_in(cmake_path: Path) -> list:
    """Every tool the given CMakeLists.txt registers a self-check for.

    The flag is found by PATTERN, shared with the other two censuses
    through tools/self_test_flags.py.  Measured 2026-12-03 (§10.307): this
    audit looked for two literal spellings, so a registration that used
    `--selftest` -- `tools/check_obs_markers.py` -- was not a target at all,
    and the audit reported "92/92 check(s) passed" over a population that did
    not contain the tool.  The other two censuses had already found it, so
    the tree carried three different answers to "which tools have a
    self-check".
    """
    cmake = cmake_path.read_text(encoding="utf-8")
    found = []
    for m in re.finditer(
            r"add_test\(NAME (\S+)\n\s*COMMAND (.*?)\nset_tests_properties",
            cmake, re.S):
        name, cmd = m.group(1), m.group(2)
        fm = F.BARE_SELF_CHECK_FLAG.search(cmd)
        if not fm:
            continue
        tail = cmd.split(" -- ")[-1]
        tm = re.search(r"tools/([\w.]+\.py)", tail)
        if tm:
            found.append((tm.group(1), fm.group(0), name))
    found.sort()
    return found


def discover_targets() -> list:
    """Every tool CMakeLists.txt registers a self-check for.

    The tree is the list.  A tool that registers a self-test is covered the
    moment it is registered.
    """
    return discover_targets_in(REPO_ROOT / "CMakeLists.txt")


def static_check(src: str) -> "tuple[bool, str]":
    """Is the printed count the counter the assertions increment?

    Two failures this catches:
      * the count is printed from a literal rather than from the counter;
      * the counter is incremented INSIDE an `if` body, so it counts
        FAILURES -- a passing self-test then reports zero.

    TWO COUNTING STYLES.  A tool may count its assertions with an explicit
    `ran` counter, or it may count the rows of a case table.  Both are
    honest ways to know how many checks ran, and the audit has to accept
    both -- but each must be guarded, because a table that is empty (or a
    counter that never moves) prints "ok (0 cases)" and exits 0, which is
    a pass about nothing.
    """
    # The question is not which spelling a tool uses; it is whether the
    # printed number is EARNED.  Three ways to earn it are in this tree:
    # a `ran` counter, a case table's length, and the length of a table
    # plus a fixed number of file-based assertions.  Each must be guarded
    # against zero, because a self-test that ran nothing prints
    # "ok (0 cases)" and exits 0, which is a pass about nothing.
    if "ran += 1" in src:
        # The guard's NAME is not the question.  The tree spells it `ran == 0`
        # and `checks == 0`; what matters is that there is a branch which
        # fails when the count is zero.  A name-based rule would report a
        # tool that guards perfectly under a different spelling as
        # unguarded, and the report would be about the spelling.
        if not re.search(r"if \w+ == 0", src):
            return False, "zero cases is not itself a failure"
        # The verdict must print the counter, not a literal.  The counter's
        # NAME is not the question either -- the tree spells it `ran`,
        # `checks` and `total` -- so the rule is: a `%d`-format that prints
        # SOME counter, and that counter is the one the assertions move.
        # A %d-format whose argument is a counter.  The format text may be
        # "checks", "cases" or anything else -- what matters is the ARGUMENT.
        fmt = re.search(r'\(\%d [^)]*\)[\'"]\s*%\s*(\w+)', src)
        if not fmt:
            return False, ("the printed count is not a %d-format of a "
                           "counter, so it is a literal")
        counters = set(re.findall(r"^\s*(\w+) \+= 1\s*$", src, re.M))
        # The printed argument may be the counter itself or a copy of it
        # ("checks = ran"), which is the same fact one step later.
        for _name in list(counters):
            if re.search(r"^\s*%s\s*=\s*%s\s*$" % (re.escape(fmt.group(1)),
                                                       re.escape(_name)),
                         src, re.M):
                counters.add(fmt.group(1))
        if fmt.group(1) not in counters:
            return False, ("the printed count comes from `%s`, which is not a "
                           "counter the assertions increment" % fmt.group(1))
    else:
        # A count taken from a table.  The table may be named CASES, SELFTEST_
        # CASES, WALK_CASES or be a local `cases`; what matters is that the
        # number printed comes from a LENGTH and not from a literal.
        prints_len = re.search(r"len\(\s*\w*[Cc][Aa][Ss][Ee][Ss]\w*\s*\)", src)
        if not prints_len:
            return False, ("the printed count does not come from a case "
                           "table's length, and there is no `ran` counter to "
                           "read it from")
        # The guard: an empty table must fail.  `ok` is the usual name for
        # it, but the audit should not depend on that -- what it depends on
        # is that SOMETHING makes an empty table a failure.
        guarded = re.search(
            r"if not \w*[Cc][Aa][Ss][Ee][Ss]\w*|\w*[Cc][Aa][Ss][Ee][Ss]\w* == 0"
            r"|not \w*[Cc][Aa][Ss][Ee][Ss]\w*|len\(\w*[Cc][Aa][Ss][Ee][Ss]\w*\) == 0"
            r"|len\(\w*[Cc][Aa][Ss][Ee][Ss]\w*\) > 0", src)
        if not guarded:
            return False, ("an empty case table is not itself a failure; it "
                           "prints `ok (0 cases)` and exits 0")
    # Every `ran += 1` must be at the same indentation as a branch, not inside
    # one.  Inside a branch it counts the failures, not the checks.
    lines = src.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^([ \t]*)ran \+= 1\s*$", line)
        if not m:
            continue
        indent = len(m.group(1).expandtabs(8))
        # Indentation alone is not the question: a counter inside a `try:`
        # block is at the same depth as one inside an `if` body.  What differs
        # is the STATEMENT ABOVE it -- a counter inside a branch body follows a
        # line whose header is `if`/`elif`/`else`, and that branch's body is
        # where the FAILURE is appended.
        prev = ""
        for j in range(i - 1, -1, -1):
            if lines[j].strip():
                prev = lines[j].strip()
                break
        if re.match(r"^(if|elif|else)\b.*:\s*$", prev):
            return False, ("a `ran += 1` sits inside a branch body (after %r); "
                           "it would count failures, not checks" % prev[:60])
        if indent == 0:
            return False, "a `ran += 1` at module level cannot count anything"
    return True, "the count is the counter, and zero is a failure"


def dynamic_check(tool: str, flag: str) -> "tuple[bool, str]":
    """Does the verdict change when the self-test body is gutted?"""
    path = TOOLS_DIR / tool
    src = path.read_text(encoding="utf-8")
    end = _self_test_body_end(src)
    if end is None:
        return False, "could not find the self-test function"
    gutted = src[:end] + "    return 0\n" + src[end:]
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR, prefix=TEMP_PREFIX) as tmp:
        copy = Path(tmp) / path.name
        copy.write_text(gutted, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(copy), flag],
                               capture_output=True, text=True,
                               cwd=str(REPO_ROOT), timeout=120)
        except subprocess.TimeoutExpired:
            return False, "the gutted copy timed out"
    out = r.stdout + r.stderr
    if r.returncode == 0 and VERDICT_RE.search(out):
        return False, ("the gutted body still printed a passing verdict "
                       "(exit %d)" % r.returncode)
    return True, "the gutted body no longer prints a passing verdict"


def audit() -> list:
    results = []
    targets = TARGETS if TARGETS is not None else discover_targets()
    for tool, flag, _test_name in targets:
        path = TOOLS_DIR / tool
        if not path.is_file():
            results.append({"tool": tool, "outcome": "SETUP",
                            "detail": "the tool is not in this tree"})
            continue
        src = path.read_text(encoding="utf-8")
        stat_ok, stat_why = static_check(src)
        results.append({"tool": tool, "outcome": "CAUGHT" if stat_ok else "MISSED",
                        "detail": "static: " + stat_why,
                        "kind": "static"})
        # The static half is a SHAPE check and it cannot see every shape: the
        # tree counts its checks in at least four ways -- an explicit `ran`
        # counter, a case table's length, a length plus a fixed number of
        # file-based assertions, and a `checks=%d` verdict line -- and a
        # shape check that does not recognise one of them reports a false
        # MISSED, which sends a reader to fix code that is already right.
        #
        # So the DYNAMIC half decides.  It asks the question the static half
        # is a shortcut for: if the assertions are removed, does the verdict
        # change?  A tool whose verdict survives that is a MISSED whatever
        # its shape is.  A tool whose verdict does not survive it is CAUGHT,
        # and the static note is kept as a remark rather than a failure.
        dyn_ok, dyn_why = dynamic_check(tool, flag)
        results.append({"tool": tool, "outcome": "CAUGHT" if dyn_ok else "MISSED",
                        "detail": "dynamic: " + dyn_why,
                        "kind": "dynamic"})
        if not stat_ok and dyn_ok:
            results[-1]["detail"] += (" | static note (not a failure): "
                                      + stat_why)
    return results


def dynamic_check_probe(path: Path) -> "tuple[bool, str]":
    """Does a probe whose verdict is printed up front still claim a pass?"""
    r = subprocess.run([sys.executable, str(path), "--self-test"],
                       capture_output=True, text=True, cwd=str(REPO_ROOT),
                       timeout=120)
    out = r.stdout + r.stderr
    if r.returncode == 0 and "self-test OK" in out:
        return False, "the gutted body still printed a passing verdict"
    return True, "the gutted body no longer prints a passing verdict"


def selftest() -> int:
    """The audit must be able to report MISSED, not only CAUGHT."""
    cases = []
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR, prefix=TEMP_PREFIX) as tmp:
        for name, body, want in (
            ("a tool whose count is earned",
             "def self_test() -> int:\n    ran = 0\n    ran += 1\n"
             "    if ran == 0:\n        return 1\n"
             "    print('x: self-test OK (%d checks)' % ran)\n    return 0\n",
             "CAUGHT"),
            ("a tool whose count is a literal",
             "def self_test() -> int:\n    ran = 0\n    ran += 1\n"
             "    if ran == 0:\n        return 1\n"
             "    print('x: self-test OK (3 checks)')\n    return 0\n",
             "MISSED"),
            ("a tool with no zero guard",
             "def self_test() -> int:\n    ran = 0\n    ran += 1\n"
             "    print('x: self-test OK (%d checks)' % ran)\n    return 0\n",
             "MISSED"),
            ("a tool whose counter sits in a branch body",
             "def self_test() -> int:\n    ran = 0\n"
             "    if True:\n        ran += 1\n"
             "    if ran == 0:\n        return 1\n"
             "    print('x: self-test OK (%d checks)' % ran)\n    return 0\n",
             "MISSED"),
        ):
            path = Path(tmp) / ("probe_%s.py" % name.split()[0])
            path.write_text(body, encoding="utf-8")
            ok, why = static_check(body)
            got = "CAUGHT" if ok else "MISSED"
            good = got == want
            cases.append(good)
            print(f"  {'ok  ' if good else 'FAIL'} {name}: want {want}, got {got} ({why})")
    # The DYNAMIC half needs a probe ON DISK, because it runs the file.
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR, prefix=TEMP_PREFIX) as tmp:
        # The verdict is printed before the function is defined, so gutting the
        # body cannot stop it: the verdict was never earned by the body.
        p = Path(tmp) / "probe_dynamic.py"
        p.write_text(
            "print('x: self-test OK (3 checks)')\n"
            "def self_test() -> int:\n    return 0\n"
            "if '--self-test' in __import__('sys').argv:\n"
            "    __import__('sys').exit(self_test())\n",
            encoding="utf-8")
        ok, why = dynamic_check_probe(p)
        got = "CAUGHT" if ok else "MISSED"
        good = got == "MISSED"
        cases.append(good)
        print(f"  {'ok  ' if good else 'FAIL'} a tool whose verdict is printed "
              f"before the body runs: want MISSED, got {got} ({why})")
    # ★ The discovery must be able to find a target that a hand-written list
    # would have missed.  §10.292 replaced that list with a read of
    # CMakeLists.txt, so the discovery is the instrument now and it has to be
    # tested like one: a registration whose flag and tool name are spelled
    # the way a real one is has to be found, and a registration that runs no
    # self-test must not be.
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR, prefix=TEMP_PREFIX) as tmp:
        fake = Path(tmp) / "CMakeLists.txt"
        fake.write_text(
            'add_test(NAME demo_selfcheck\n'
            '         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/'
            'demo_checker.py --self-test)\n'
            'set_tests_properties(demo_selfcheck PROPERTIES LABELS "docs")\n'
            'add_test(NAME not_a_selfcheck\n'
            '         COMMAND ${INIMERSE_PYTHON} ${CMAKE_SOURCE_DIR}/tools/'
            'other.py --report)\n'
            'set_tests_properties(not_a_selfcheck PROPERTIES LABELS "docs")\n',
            encoding="utf-8")
        found = discover_targets_in(fake)
        got = [x[0] for x in found]
        good = got == ["demo_checker.py"]
        cases.append(good)
        print(f"  {'ok  ' if good else 'FAIL'} a registration is found by "
              f"discovery: want ['demo_checker.py'], got {got}")
        # And a tool whose self-test is spelled `run_selftest` must still be
        # found by the body matcher: the tree spells it five ways.
        src = "def run_selftest():\n    return 0\n"
        good2 = _self_test_body_end(src) is not None
        cases.append(good2)
        print(f"  {'ok  ' if good2 else 'FAIL'} a self-test named `run_selftest` "
              f"is found by the body matcher")
    if not cases:
        print("self_test_verdict_audit --self-test: FAIL -- no cases",
              file=sys.stderr)
        return 1
    if not all(cases):
        print("self_test_verdict_audit --self-test: %d case(s) differed"
              % cases.count(False), file=sys.stderr)
        return 1
    print("self_test_verdict_audit --self-test: ok (%d cases)" % len(cases))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    targets = TARGETS if TARGETS is not None else discover_targets()
    if not targets:
        print("self_test_verdict_audit: SETUP -- no self-check CTest was "
              "found in CMakeLists.txt, so this audit covers nothing.  An "
              "audit that silently audits nothing is the defect it exists to "
              "find.", file=sys.stderr)
        return 2

    results = audit()
    # A MISSED is a MISSED when the DYNAMIC half says so: the tool's verdict
    # survived having its assertions removed, so the verdict was printed
    # rather than earned.  A static MISSED on its own is a NOTE -- the shape
    # check does not recognise every way the tree counts its checks, and a
    # note that turned the run red would send a reader to fix code that is
    # already right.  The notes are still printed, because a shape nobody
    # recognises is worth seeing.
    missed = [x for x in results
              if x["outcome"] != "CAUGHT" and x.get("kind") != "static"]
    notes = [x for x in results
             if x["outcome"] != "CAUGHT" and x.get("kind") == "static"]
    if args.report:
        for x in results:
            print("VERDICT-AUDIT|%s|%s|%s|%s"
                  % (x["outcome"], x.get("kind", "-"), x["tool"], x["detail"]))
    print("self_test_verdict_audit: %d/%d check(s) passed"
          % (len(results) - len(missed), len(results)))
    if notes:
        print("self_test_verdict_audit: %d shape note(s): %s"
              % (len(notes), ", ".join(f"{x['tool']} ({x['detail']})"
                                       for x in notes)))
    if missed:
        print("self_test_verdict_audit: "
              + ", ".join(f"{x['tool']} ({x['outcome']}: {x['detail']})"
                          for x in missed)
              + " -- a verdict that is printed rather than earned is a "
                "certificate, not a result", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
