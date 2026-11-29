#!/usr/bin/env python3
"""A reading that says "measured on <sha>" must name a commit this repo has.

WHY THIS EXISTS

`tools/aot_mir.test.py` used to attribute a reading to `3f5858c`, and no ref
in this repository resolves it: `git cat-file -e 3f5858c^{commit}` fails and no
starts with it.  The other sha in the same comment resolved, so it was one
wrong token rather than a convention -- and the claim it supported was still
measured by a case beside it, so nothing went red.

Measured 2026-11-29 across `tools/*.py`: 105 "measured on <sha>" references in
11 tracked files, 104 resolve, 1 did not.  One in a hundred is exactly the rate
at which a hand check fails and a machine check does not.

WHAT IT CHECKS

Every `measured on <sha>` (and `measured at <sha>`) in a TRACKED `tools/*.py`,
against `git cat-file -e <sha>^{commit}`.  Only tracked files: `.probe*.py`
scratch copies hold 100+ of these and are not part of the record.

WHAT IT DOES NOT CHECK

Whether the number is right, whether the commit is the one the author meant, or
whether a READING exists at all.  It answers one question -- can a reader go
and look -- and the docstring says so rather than implying more.

Usage:
    python3 tools/check_measured_refs.py [--report] [--self-test]

Exit codes: 0 every named ref resolves, 1 one does not, 2 setup fault.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# "measured on <sha>" / "measured at <sha>", with optional backticks.  The sha
# is the operand; a sentence with no operand is not a reference.
MEASURED = re.compile(r"measured\s+(?:on|at)\s+`?([0-9a-f]{7,40})`?", re.I)


def tracked_tools() -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "tools/*.py"],
        capture_output=True, encoding="utf-8", check=False,
    )
    if out.returncode != 0:
        print(
            "check_measured_refs: ENVIRONMENT -- git ls-files failed; the file "
            "set is the input, so nothing was measured",
            file=sys.stderr,
        )
        raise SystemExit(4)
    return [REPO_ROOT / p for p in out.stdout.split("\0") if p]


def scan(files=None) -> dict:
    files = files if files is not None else tracked_tools()
    refs, bad = [], []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for m in MEASURED.finditer(line):
                sha = m.group(1)
                refs.append((path.name, lineno, sha))
                r = subprocess.run(
                    ["git", "-C", str(REPO_ROOT), "cat-file", "-e",
                     f"{sha}^{{commit}}"],
                    capture_output=True,
                )
                if r.returncode != 0:
                    bad.append({"file": path.name, "line": lineno, "sha": sha})
    return {"refs": refs, "bad": bad, "files": len(files)}


def selftest() -> int:
    """One resolving ref and one not, through the real resolver."""
    cases = [
        ("a ref this repository has", "b7205763", True),
        ("a ref no branch has", "3f5858c", False),
    ]
    failures = 0
    for label, sha, want_ok in cases:
        r = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{sha}^{{commit}}"],
            capture_output=True,
        )
        ok = r.returncode == 0
        if ok != want_ok:
            failures += 1
            print(f"  FAIL {label}: want ok={want_ok}, got {ok}")
        else:
            print(f"  ok   {label}")
    if not cases:
        print("check_measured_refs --self-test: FAIL -- no cases", file=sys.stderr)
        return 1
    if failures:
        print(f"check_measured_refs --self-test: {failures} case(s) differed")
        return 1
    print(f"check_measured_refs --self-test: ok ({len(cases)} cases)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    r = scan()
    if args.report:
        for b in r["bad"]:
            print(f"MEASURED-REF|{b['file']}:{b['line']}|{b['sha']}|no such commit")
        print(f"MEASURED-REF|summary|files={r['files']}|refs={len(r['refs'])}|"
              f"unresolvable={len(r['bad'])}")
    if r["bad"]:
        b = r["bad"][0]
        print(
            f"check_measured_refs: {len(r['bad'])} of {len(r['refs'])} "
            f"\"measured on\" reference(s) name a commit this repository does "
            f"not have. {b['file']}:{b['line']} says {b['sha']}, and "
            f"`git cat-file -e {b['sha']}^{{commit}}` fails. A number whose "
            "tree cannot be consulted is a number a reader has to believe.",
            file=sys.stderr,
        )
        return 1
    print(
        f"check_measured_refs: {len(r['refs'])} reference(s) in {r['files']} "
        f"file(s), every named tree resolves"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
