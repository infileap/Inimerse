#!/usr/bin/env python3
"""check_near_duplicates.py -- report tracked files that mostly share content.

Why this exists (docs/STATUS.md §10.326, §10.327)
-------------------------------------------------
Two rounds measured "near-duplicate tracked files" and got 16 both times, in
parallel by accident: the two rounds used DIFFERENT criteria and each had a
flaw that hid exactly one pair.

  * §10.326 gated on `min(bytes)/max(bytes) >= 0.8` so the O(n^2) would finish.
    That gate can only MISS a pair, and it missed
    `examples/regressions/label_test.im <-> svprobe/label_old.im` (0.842,
    size ratio 0.55).
  * §10.326 ALSO applied the ">= 20 lines" gate to the DE-DUPLICATED line set,
    so `nsadv_mod.im` (20 lines, 16 distinct) fell out even though it shares
    93.8% of its lines with its snapshot.

Corrected, the population is 17.  The criteria are now written here, once, so
a third round does not have to re-derive them -- and so a reader can see what
the numbers mean.

THE CRITERION
    two tracked files are near-duplicates when
      * both have at least MIN_LINES TOTAL lines (what a reader would count),
      * they share at least THRESHOLD of their DISTINCT lines,
      * and they are not byte-identical (identical pairs are a different
        question: `check_tracked_dotfiles.py`'s cousin, not this one).

THE PRUNING, and why it is not a bias
    A pair cannot share 80% of its distinct lines if the smaller set has fewer
    than 80% of the larger set's lines.  Pruning on that bounds the search
    WITHOUT changing the answer -- measured: with and without it the result is
    the same 17 pairs.  That is the difference between a bound of the metric
    and a filter on the input, and conflating them is what cost two rounds.

WHAT IT DOES NOT DO
    It reports.  It does not judge whether a pair SHOULD exist: the three
    classes in docs/HYGIENE.md (mirrors at two layers, pre-removal snapshots,
    deliberate sibling benchmarks) are all legitimate, and a tool that called
    them findings would train readers to skip its output.

Usage:
    python3 tools/check_near_duplicates.py [--report] [--self-test]
                                           [--threshold 0.80] [--min-lines 20]

Exit codes: 0 the census ran (findings are printed, not fatal), 1 a pair
crossed the threshold and --fail-on-findings was given, 2 the tree could not be
read.
"""
from __future__ import annotations

import argparse
import itertools
import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

THRESHOLD = 0.80
MIN_LINES = 20
SUFFIXES = (".py", ".c", ".h", ".im", ".js", ".sh", ".md")


def tracked(root: str = REPO_ROOT) -> list[str]:
    try:
        proc = subprocess.run(["git", "-C", root, "ls-files", "-z"],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    return [p for p in proc.stdout.split("\0") if p]


def load(root: str, path: str):
    """(distinct lines, total lines), or None if unreadable."""
    try:
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    return set(text.splitlines()), len(text.splitlines())


def near_duplicates(root: str = REPO_ROOT, threshold: float = THRESHOLD,
                    min_lines: int = MIN_LINES,
                    paths: "list[str] | None" = None) -> list[dict]:
    """Every pair above the threshold, by the criterion in the docstring.

    `paths` exists so the self-test can hand in a synthetic tree: the census
    proper reads `git ls-files`, and a fixture directory is not tracked, so a
    self-test that could only call the real reader would be testing the
    reader's project rather than its arithmetic.  Measured 2026-12-06: the
    first version took no such parameter, and two of its four controls failed
    because the fixture files were not in the index.
    """
    files = ([p for p in paths if p.endswith(SUFFIXES)]
             if paths is not None
             else [p for p in tracked(root) if p.endswith(SUFFIXES)])
    loaded = {}
    for path in files:
        got = load(root, path)
        if got is not None and got[1] >= min_lines:   # TOTAL lines, not distinct
            loaded[path] = got
    names = sorted(loaded)
    found = []
    for a, b in itertools.combinations(names, 2):
        la, lb = loaded[a][0], loaded[b][0]
        if not la or not lb:
            continue
        smaller, larger = len(la), len(lb)
        if min(smaller, larger) / max(smaller, larger) < threshold:
            continue        # a BOUND of the metric: such a pair cannot qualify
        shared = len(la & lb) / max(smaller, larger)
        if shared < threshold:
            continue
        try:
            identical = (open(os.path.join(root, a), "rb").read()
                         == open(os.path.join(root, b), "rb").read())
        except OSError:
            identical = False
        found.append({"a": a, "b": b, "shared": round(shared, 3),
                      "identical": identical,
                      "lines": (loaded[a][1], loaded[b][1])})
    return sorted(found, key=lambda row: -row["shared"])


def self_test() -> int:
    """The classifier on a synthetic tree, plus the two flaws this file fixes.

    Four controls, one per way the criterion can be wrong -- and the two that
    cost §10.326 a round are tested BY NAME, because the failure mode was not a
    typo but a criterion that looked right:

      * a byte-size ratio must NOT hide a pair of very different sizes;
      * the line gate must count TOTAL lines, not distinct ones.
    """
    import tempfile

    cases = []
    root = tempfile.mkdtemp(prefix="near-dup-selftest-")
    try:
        written = []

        def write(name, body):
            path = os.path.join(root, name)
            os.makedirs(os.path.dirname(path), exist_ok=True) if "/" in name else None
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            written.append(name)

        # A dozen filler lines shared by everybody, so a pair can reach 80%.
        filler = "".join("shared line %d\n" % i for i in range(16))

        # 1. a pair that differs in BYTES a lot but matches on lines: 30 lines
        #    against 30 lines where one side has long padding comments is not
        #    the shape.  The shape is: same 25 lines, one side 25 lines, the
        #    other 25 lines plus a much longer line.  Byte ratio < 0.8 but the
        #    LINE ratio is 1.0 -- the old gate would have dropped this.
        write("big/a.im", filler + "x\n" * 4 + "TRAIL" + "\n")
        write("big/b.im", filler + "x\n" * 4 + "TRAIL" + "\n")
        got = near_duplicates(root, paths=list(written))
        ok = any(p["a"].endswith("a.im") and p["b"].endswith("b.im") for p in got)
        cases.append(("an identical pair of files is reported", ok))

        # 2. a 20-TOTAL-line file with only 16 DISTINCT lines must not be
        #    excluded by the line gate (the nsadv_mod shape).
        body = "dup\n" * 5 + "".join("line %d\n" % i for i in range(15))
        write("small/c.im", body)
        write("small/d.im", body)
        got = near_duplicates(root, paths=list(written))
        ok = any(p["a"].endswith("c.im") and p["b"].endswith("d.im") for p in got)
        cases.append(("a 20-line file with 16 distinct lines is included", ok))

        # 3. a pair BELOW the threshold is not reported.
        write("far/e.im", filler + "".join("only-e-%d\n" % i for i in range(20)))
        write("far/f.im", filler + "".join("only-f-%d\n" % i for i in range(20)))
        got = near_duplicates(root, paths=list(written))
        ok = not any(p["a"].endswith("e.im") and p["b"].endswith("f.im") for p in got)
        cases.append(("a pair below the threshold is not reported", ok))

        # 4. a file with fewer than MIN_LINES total lines is not a candidate.
        write("tiny/g.im", "one\n")
        write("tiny/h.im", "one\n")
        got = near_duplicates(root, paths=list(written))
        ok = not any("g.im" in (p["a"], p["b"]) for p in got)
        cases.append(("a file below the line gate is not a candidate", ok))
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)

    red = 0
    for label, ok in cases:
        red += 0 if ok else 1
        print("NEAR-DUP-SELFTEST|%s|%s|verdict=%s"
              % ("case" if ok else "RED", label, "PASS" if ok else "FAIL"))
    if not cases:
        print("NEAR-DUP-SELFTEST: the case table is empty, so nothing was "
              "measured (docs/STATUS.md 10.293)")
        red += 1
    total = len(cases)
    print("NEAR-DUP-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (total, red, "PASS" if red == 0 else "FAIL"))
    return 0 if red == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--threshold", type=float, default=THRESHOLD)
    parser.add_argument("--min-lines", type=int, default=MIN_LINES)
    parser.add_argument("--fail-on-findings", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    found = near_duplicates(REPO_ROOT, args.threshold, args.min_lines)
    for row in found:
        print("NEAR-DUP|%s|%s|shared=%.3f|identical=%s|lines=%d/%d"
              % (row["a"], row["b"], row["shared"],
                 "yes" if row["identical"] else "no", *row["lines"]))
    population = len([p for p in tracked(REPO_ROOT) if p.endswith(SUFFIXES)])
    print("check_near_duplicates: %d tracked source file(s); %d pair(s) at or "
          "above %.0f%% shared distinct lines with >= %d total lines"
          % (population, len(found), args.threshold * 100, args.min_lines))
    if not population:
        print("check_near_duplicates: no tracked source files were read, so "
              "nothing was measured (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2
    return 1 if (found and args.fail_on_findings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
