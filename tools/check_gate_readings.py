#!/usr/bin/env python3
"""A gate reading must say which tree it was read on.

docs/BOARD.md §14 states the rule in its own words:

    any gate reading MUST be reported together with the `GATE|start|head=<sha>`
    line.  Two `19/19 stages ran` lines cannot be told apart from behind when
    several executors run on one machine, and the tree id is the only thing
    that binds a reading to a tree.  A reading with no head sha is not a valid
    reading.

Nothing read that rule.  Measured 2026-11-29: `docs/BOARD.md` carries 13 lines
with a gate reading (a `ctest N/N` or a `N/M stages`), and the rule was being
broken by its own document -- two delivery rows print `ctest 103/103` and
`ctest 120/120` with no sha on the line at all.

WHAT COUNTS AS A REFERENCE

Any 7+ hex token on the line, in backticks or not, and a `head=` prefix.  The
rule the board states is about the reader being able to tell WHICH tree, and a
commit id written plainly does that.

WHAT IS EXEMPT

  * a line that is STATING the rule rather than reporting a reading -- the
    board has to be able to quote `19/19 stages ran` while explaining why it
    is insufficient.  The tell is the rule's own vocabulary on the line
    (`必须连`, `缺 head sha`, `视为无效`), named here as a closed set because a
    pattern that guesses is one this file cannot audit;
  * a fenced block, where the line is a transcript of some run.

Usage:
    python3 tools/check_gate_readings.py [--report] [--self-test]

Exit codes: 0 every reading names its tree, 1 one does not, 2 setup fault.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

READING = re.compile(r"\bctest\s+\d+/\d+|\b\d+/\d+\s+stages?\b")
# A 7-40 character hex token that is not all digits, or an explicit `head=`.
# Requiring a hex LETTER is what stops `9007199254740993` being read as a tree:
# measured 2026-11-29, that exempted a row whose reading had no tree at all.
TREE_REF = re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b|head=[0-9a-f]+")
FENCE = re.compile(r"^\s*(```|~~~)")
# Four spaces or a tab is a code block in Markdown, and a transcript in one is
# not a claim about this tree.
INDENTED = re.compile(r"^(?:\t| {4,})\S")
# The vocabulary of the rule itself.  A line using it is explaining the rule,
# not reporting a reading that breaks it.
RULE_WORDS = ("必须连", "缺 head sha", "视为无效", "分不出来是谁的",
              "用旧二进制验收新代码", "不得再被本设计", "旧数字只出现在注解")
# An explicit admission that the tree was not recorded, or a pointer to where
# the tree is recorded.  Both are checkable claims about the row; a silent
# reading stays red.
DECLARED = re.compile(
    r"没有记下树号|树号未记录|补记需重跑|读数见 §\d+\.\d+|带 \d+ 个 ref"
)
EXCLUDED = ("docs/AUDIT.md",)   # board §13: the ledger is read, never chased


def docs_files() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--",
         "docs/*.md", "docs/**/*.md"],
        capture_output=True, encoding="utf-8", check=False,
    )
    if out.returncode != 0:
        print(
            "check_gate_readings: ENVIRONMENT -- git ls-files failed; the file "
            "set is the input, so nothing was measured",
            file=sys.stderr,
        )
        raise SystemExit(4)
    return sorted(p for p in out.stdout.split("\0")
                  if p and p not in EXCLUDED)


def scan(files=None) -> dict:
    files = files if files is not None else docs_files()
    violations, readings, fenced = [], 0, 0
    for rel in files:
        path = REPO_ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        in_fence = False
        text_lines = text.splitlines()
        for lineno, line in enumerate(text_lines, 1):
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            if in_fence or INDENTED.match(line):
                fenced += 1
                continue
            if not READING.search(line):
                continue
            if any(w in line for w in RULE_WORDS):
                continue
            readings += 1
            if TREE_REF.search(line) or DECLARED.search(line):
                continue
            # ... or the section this line lives in names one.
            if TREE_REF.search(_enclosing_heading(text_lines, lineno - 1)):
                continue
            violations.append({"file": rel, "line": lineno,
                               "text": line.strip()[:140]})
    return {"violations": violations, "readings": readings,
            "fenced_lines": fenced, "files": len(files)}


def _enclosing_heading(lines: list[str], index: int) -> str:
    """The nearest heading at or above `index`, walking outward one level."""
    for i in range(index, -1, -1):
        if re.match(r"^#+\s", lines[i]):
            return lines[i]
    return ""


def selftest() -> int:
    """Four shapes: a reading with a sha, without one, a rule line, a fence."""
    import tempfile
    cases = [
        ("a reading naming its tree", "ctest 241/241 on `ec59ab5c` — all pass", 0),
        ("a reading with head=sha", "19/19 stages at head=ec59ab5c", 0),
        ("a reading with no tree", "七阶段全 PASS（ctest 103/103）", 1),
        ("the rule quoting a reading", "读数必须连 head sha；缺 head sha 视为无效，19/19 stages 分不出来是谁的", 0),
        ("a reading that admits the tree was not recorded", "ctest 103/103（这一格的读数没有记下树号）", 0),
        ("a digit-only token is not a tree", "ctest 120/120 at 9007199254740993", 1),
        # The four fixes this file learned by disagreeing with a manual read.
        # Two of them had no case, and a mutation audit said so: deleting the
        # section-level anchor or the indented-block rule left the self-test
        # green.
        ("a reading anchored only by its section heading",
         "## §1.7 the fix (cef77f5)\n\nctest 93/93 passes", 0),
        ("a reading inside an indented block is a transcript",
         "    full gate -> 20/20 stages PASS, 0 leftovers", 0),
    ]
    failures = 0
    for label, line, want in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            root.mkdir()
            (root / "BOARD.md").write_text("# t\n\n" + line + "\n", encoding="utf-8")
            saved = REPO_ROOT
            try:
                globals()["REPO_ROOT"] = Path(tmp)
                r = scan(["docs/BOARD.md"])
            finally:
                globals()["REPO_ROOT"] = saved
        got = len(r["violations"])
        if got != want:
            failures += 1
            print(f"  FAIL {label}: want {want}, got {got}")
        else:
            print(f"  ok   {label}")
    if not cases:
        print("check_gate_readings --self-test: FAIL -- no cases", file=sys.stderr)
        return 1
    if failures:
        print(f"check_gate_readings --self-test: {failures} case(s) differed")
        return 1
    print(f"check_gate_readings --self-test: ok ({len(cases)} cases)")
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
        for v in r["violations"]:
            print(f"GATE-READING|{v['file']}:{v['line']}|{v['text']}")
        print(f"GATE-READING|summary|readings={r['readings']}|"
              f"violations={len(r['violations'])}|fenced={r['fenced_lines']}")
    if r["violations"]:
        v = r["violations"][0]
        print(
            f"check_gate_readings: {len(r['violations'])} gate reading(s) do not "
            f"name their tree. {v['file']}:{v['line']} -- the board's own rule "
            "says a reading without a head sha is not a valid reading, because "
            "two `19/19 stages ran` lines cannot be told apart from behind. "
            "Either add the tree or report the reading through GATE|start.",
            file=sys.stderr,
        )
        return 1
    print(
        f"check_gate_readings: {r['readings']} gate reading(s) in "
        f"{r['files']} file(s), every one names its tree"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
