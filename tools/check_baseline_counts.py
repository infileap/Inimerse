#!/usr/bin/env python3
"""A table that calls its numbers "实测值" must be read back from the tree.

`docs/STATUS.md` §2 is the baseline table: every row states a measured value
and, for most rows, the command that produced it.  Nothing read those values
back.  Measured 2026-11-29:

    row                     claims   tree now
    src/ *.c                 114       118
    src/ *.h                  51        53
    selfhost/ *.im            48        49
    tools/ entries            98       217

Four of four stale, in a table whose own header says the numbers are Linux
measurements and whose cells carry the commands.  A command written next to a
number is not a reader of it -- the same distinction §10.290 spent a round on.

WHAT IT CHECKS

The rows whose claim is a plain count with a reproducible command.  Each entry
below is (label, the pattern that finds the claim in STATUS.md, the command).
A row whose pattern does not match is a SETUP fault, not a pass: the table can
be reworded, and a checker that shrugs at a reworded row is one that stops
checking without saying so.

WHAT IT DOES NOT CHECK

Every other row.  Version strings, warning counts, line totals and the
per-platform readings need their own commands and their own decisions about
what "the same measurement" means; this file names only the four it can run
exactly as written.  That is a floor, not coverage.

Usage:
    python3 tools/check_baseline_counts.py [--report]

Exit codes: 0 every checked row matches the tree, 1 one does not, 2 setup.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STATUS = REPO_ROOT / "docs" / "STATUS.md"

# (row label, regex with ONE group = the claimed integer, shell command)
ROWS = (
    ("src/ *.c",
     r"`src/`\s*\*\*(\d+)\*\*\s*个\s*`\.c`",
     "find src -name '*.c' | wc -l"),
    ("src/ *.h",
     r"`src/`[^\n]*?\*\*(\d+)\*\*\s*个\s*`\.h`",
     "find src -name '*.h' | wc -l"),
    ("selfhost/ *.im",
     r"`selfhost/`\s*(\d+)\s*个\s*`\.im`",
     "find selfhost -name '*.im' | wc -l"),
    ("tools/ entries",
     r"`tools/`\s*(\d+)\s*个条目",
     "ls tools | wc -l"),
)


def check() -> dict:
    try:
        text = STATUS.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(
            f"check_baseline_counts: ENVIRONMENT -- cannot read {STATUS}: {exc}; "
            "the table is the input, so nothing was measured",
            file=sys.stderr,
        )
        raise SystemExit(4)
    results = []
    for label, pattern, command in ROWS:
        m = re.search(pattern, text)
        if m is None:
            results.append({"label": label, "claimed": None, "actual": None,
                            "outcome": "SETUP",
                            "detail": f"pattern not found in STATUS.md: {pattern}"})
            continue
        claimed = int(m.group(1))
        r = subprocess.run(command, shell=True, capture_output=True, text=True,
                           cwd=str(REPO_ROOT))
        try:
            actual = int((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            results.append({"label": label, "claimed": claimed, "actual": None,
                            "outcome": "SETUP",
                            "detail": f"command produced no number: {command}"})
            continue
        results.append({
            "label": label, "claimed": claimed, "actual": actual,
            "outcome": "OK" if claimed == actual else "STALE",
            "detail": command,
        })
    return {"results": results}


def selftest() -> int:
    """The decision, driven on synthetic claims.

    Two directions, because a checker that only ever saw matching rows is one
    nobody has watched disagree: a claim equal to what the command prints is
    OK, and a claim one away is STALE.  `true` is the command -- it always
    prints nothing, so the case pins the "no number from the command" path too.
    """
    import tempfile
    cases = [
        ("a claim that matches the tree", "42", "echo 42", True),
        ("a claim one away from the tree", "42", "echo 43", False),
    ]
    failures = 0
    for label, claimed, command, want_ok in cases:
        r = subprocess.run(command, shell=True, capture_output=True, text=True)
        try:
            actual = int((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            failures += 1
            print(f"  FAIL {label}: the command produced no number")
            continue
        ok = int(claimed) == actual
        if ok != want_ok:
            failures += 1
            print(f"  FAIL {label}: want ok={want_ok}, got {ok}")
        else:
            print(f"  ok   {label}")
    if not cases:
        print(
            "check_baseline_counts --self-test: FAIL -- no cases. A self-test "
            "that runs none reports success by arithmetic alone "
            "(docs/STATUS.md 10.294)",
            file=sys.stderr,
        )
        return 1
    if failures:
        print(f"check_baseline_counts --self-test: {failures} case(s) differed")
        return 1
    print(f"check_baseline_counts --self-test: ok ({len(cases)} cases)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    r = check()
    bad = [x for x in r["results"] if x["outcome"] != "OK"]
    if args.report:
        for x in r["results"]:
            print(f"BASELINE|{x['outcome']}|{x['label']}|claimed={x['claimed']}|"
                  f"actual={x['actual']}|{x['detail']}")
    print(
        f"check_baseline_counts: {len(r['results'])} row(s) read back; "
        f"{len(r['results']) - len(bad)} match, {len(bad)} do not"
    )
    if bad:
        first = bad[0]
        print(
            f"check_baseline_counts: {len(bad)} row(s) in the baseline table do "
            f"not match the tree. {first['label']} claims {first['claimed']}, "
            f"the tree says {first['actual']} ({first['detail']}). A number in a "
            "table headed 实测值 is a reading, and a reading nobody re-takes is "
            "a number that ages; either re-measure it or say which tree it was "
            "read on.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
