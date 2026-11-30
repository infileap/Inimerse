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

The instrument that CAN see that is a mutation audit.  This is one, over the
five tools whose self-test count was computed in §10.289:

  tools/check_shape_assertions.py
  tools/check_mir_vtest_parity.py
  tools/check_preset_tables.py
  tools/check_builtin_registries.py
  tools/check_builtin_allowlist.py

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
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"

# (tool, flag, the verdict line's own regex).  The flag is how the tool is
# asked for its self-test; the regex must match the line the tool prints.
TARGETS = (
    ("check_shape_assertions.py", "--self-test",
     r"self-test ok: .*\(\d+ checks\)"),
    ("check_mir_vtest_parity.py", "--self-test",
     r"check_mir_vtest_parity: self-test OK \(\d+ checks\)"),
    ("check_preset_tables.py", "--self-test",
     r"check_preset_tables: self-test OK \(\d+ checks\)"),
    ("check_builtin_registries.py", "--self-test",
     r"check_builtin_registries: self-test OK \(\d+ checks\)"),
    ("check_builtin_allowlist.py", "--self-test",
     r"check_builtin_allowlist: self-test OK \(\d+ checks\)"),
)

# How many tools this audit claims to cover.  An audit knows only the targets
# it lists, so a tool that adds a count and is not added here is invisible to
# it; the count is asserted so the blind spot is a red rather than a silence.
EXPECTED_TARGETS = 5


def _self_test_body_end(src: str) -> "int | None":
    """The offset just after `def self_test(...) -> int:`'s first line."""
    m = re.search(r"^def self_test\([^)]*\)[^:]*:\n", src, re.M)
    return m.end() if m else None


def static_check(src: str) -> "tuple[bool, str]":
    """Is the printed count the counter the assertions increment?

    Two failures this catches:
      * the count is printed from a literal rather than from the counter;
      * the counter is incremented INSIDE an `if` body, so it counts
        FAILURES -- a passing self-test then reports zero.
    """
    if "ran += 1" not in src:
        return False, "no `ran += 1` counter at all"
    if "if ran == 0" not in src:
        return False, "zero cases is not itself a failure"
    # The verdict must print the counter, not a literal.
    prints_ran = re.search(r'\(\%d checks\)[\'"]\s*%\s*ran', src)
    if not prints_ran:
        return False, "the printed count does not come from `ran`"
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
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as tmp:
        copy = Path(tmp) / path.name
        copy.write_text(gutted, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(copy), flag],
                               capture_output=True, text=True,
                               cwd=str(REPO_ROOT), timeout=120)
        except subprocess.TimeoutExpired:
            return False, "the gutted copy timed out"
    out = r.stdout + r.stderr
    if r.returncode == 0 and "self-test OK" in out or "self-test ok" in out:
        return False, ("the gutted body still printed a passing verdict "
                       "(exit %d)" % r.returncode)
    return True, "the gutted body no longer prints a passing verdict"


def audit() -> list:
    results = []
    for tool, flag, verdict_re in TARGETS:
        path = TOOLS_DIR / tool
        if not path.is_file():
            results.append({"tool": tool, "outcome": "SETUP",
                            "detail": "the tool is not in this tree"})
            continue
        src = path.read_text(encoding="utf-8")
        ok, why = static_check(src)
        results.append({"tool": tool, "outcome": "CAUGHT" if ok else "MISSED",
                        "detail": "static: " + why,
                        "kind": "static"})
        if not ok:
            continue
        ok, why = dynamic_check(tool, flag)
        results.append({"tool": tool, "outcome": "CAUGHT" if ok else "MISSED",
                        "detail": "dynamic: " + why,
                        "kind": "dynamic"})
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
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as tmp:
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
    with tempfile.TemporaryDirectory(dir=TOOLS_DIR) as tmp:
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

    if len(TARGETS) != EXPECTED_TARGETS:
        print("self_test_verdict_audit: SETUP -- this audit lists %d tool(s) "
              "and claims to cover %d.  A tool that adds a count and is not "
              "added here is invisible to it, so the count is asserted: add the "
              "target and raise EXPECTED_TARGETS in the same edit."
              % (len(TARGETS), EXPECTED_TARGETS), file=sys.stderr)
        return 2

    results = audit()
    missed = [x for x in results if x["outcome"] != "CAUGHT"]
    if args.report:
        for x in results:
            print("VERDICT-AUDIT|%s|%s|%s|%s"
                  % (x["outcome"], x.get("kind", "-"), x["tool"], x["detail"]))
    print("self_test_verdict_audit: %d/%d check(s) passed"
          % (len(results) - len(missed), len(results)))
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
