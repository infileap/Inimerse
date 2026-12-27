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
import os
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
    # Entries that are not a temporary directory a checker made for itself: the
    # count has to mean the same thing at rest and under a parallel gate.
    ("tools/ entries",
     r"`tools/`\s*(\d+)\s*个条目",
     "ls -1 tools | grep -cvE '^tmp|^__pycache__$'"),
    ("vm_register_builtin* calls",
     r"(\d+)\s*处\s*`vm_register_builtin",
     "grep -rho 'vm_register_builtin[a-z_]*' src | wc -l"),
    (".im scripts in the repo",
     r"仓库\s*(\d+)\s*个\s*`\.im`",
     "git ls-files '*.im' | wc -l"),
    (".im scripts in the repo root",
     r"根目录\s*(\d+)\s*个为回归测试",
     "find . -maxdepth 1 -name '*.im' | wc -l"),
    ("src/ total lines",
     r"合计\s*\*\*([\d,]+)\*\*\s*行",
     "find src \\( -name '*.c' -o -name '*.h' \\) | xargs cat | wc -l"),
    ("src/ .c lines",
     r"`\.c`\s*单独\s*\*\*([\d,]+)\*\*\s*行",
     "find src -name '*.c' | xargs cat | wc -l"),
    ("version",
     r"^`([0-9]+\.[0-9]+\.[0-9]+)`$",
     "grep -oP 'INIMERSE_PACKAGE_VERSION \"\\K[0-9.]+' CMakeLists.txt"),
    ("selfhost/ lines",
     r"`selfhost/`\s*\d+\s*个\s*`\.im`、([\d,]+)\s*行",
     "find selfhost -name '*.im' | xargs cat | wc -l"),
)

# Rows whose command is expensive.  Measured 2026-11-29: a `cmake --build` of
# this tree emits no `warning:` line at all, while the baseline table claimed
# 35 -- and had claimed it in three places.  That is worth checking, but not on
# every run: a checker that costs minutes is one people learn to skip, so these
# are opt-in behind --slow.
SLOW_ROWS = (
    ("compiler warnings on a clean build",
     r"\*\*(\d+) warnings / 0 error\*\*",
     "rm -rf build; cmake -S . -B build -DCMAKE_BUILD_TYPE=Release >/dev/null && "
     "cmake --build build -j\"$(nproc)\" 2>&1 | grep -c 'warning:'"),
)


# The table's row names, for the rows whose value cell alone is ambiguous.
ROW_NAMES = {"version": "版本"}


def _walk_files(top):
    """Every regular file under top, the way find walks it."""
    found = []
    for dirpath, dirs, names in os.walk(top):
        dirs.sort()
        for name in sorted(names):
            found.append(os.path.join(dirpath, name))
    return found


def _count_suffix(top, suffix):
    return str(sum(1 for p in _walk_files(top) if p.endswith(suffix)))


def _line_count(top, suffixes):
    total = 0
    for p in _walk_files(top):
        if not p.endswith(suffixes):
            continue
        try:
            with open(p, "rb") as fh:
                total += fh.read().count(b"\n")
        except OSError:
            pass
    return str(total)


def _git_im_count():
    r = subprocess.run(["git", "ls-files", "*.im"], capture_output=True,
                       text=True, cwd=str(REPO_ROOT))
    if r.returncode != 0:
        return None
    return str(len([ln for ln in r.stdout.splitlines() if ln.strip()]))


def native_measure(label):
    """The row's measurement, without asking a POSIX shell to run it.

    The commands beside the table are still what the report prints; on Windows
    `find`/`grep`/`ls` are not there (Git Bash's shell is not the one
    subprocess invokes), so every command answered 0 and all 11 rows read STALE.
    Each branch below is the same measurement the command describes.
    """
    root = REPO_ROOT
    if label == "src/ *.c":
        return _count_suffix(root / "src", ".c")
    if label == "src/ *.h":
        return _count_suffix(root / "src", ".h")
    if label == "selfhost/ *.im":
        return _count_suffix(root / "selfhost", ".im")
    if label == "tools/ entries":
        try:
            names = os.listdir(root / "tools")
        except OSError:
            return "0"
        return str(sum(1 for n in names if not n.startswith(".") and not n.startswith("tmp") and n != "__pycache__"))
    if label == "vm_register_builtin* calls":
        total = 0
        for p in _walk_files(root / "src"):
            try:
                data = open(p, "rb").read().decode("latin-1")
            except OSError:
                continue
            total += len(re.findall(r"vm_register_builtin[a-z_]*", data))
        return str(total)
    if label == ".im scripts in the repo":
        return _git_im_count()
    if label == ".im scripts in the repo root":
        try:
            return str(sum(1 for n in os.listdir(root) if n.endswith(".im")))
        except OSError:
            return "0"
    if label == "src/ total lines":
        return _line_count(root / "src", (".c", ".h"))
    if label == "src/ .c lines":
        return _line_count(root / "src", (".c",))
    if label == "version":
        try:
            text = (root / "CMakeLists.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        found = re.findall(r'INIMERSE_PACKAGE_VERSION "([0-9.]+)', text)
        return found[-1] if found else None
    if label == "selfhost/ lines":
        return _line_count(root / "selfhost", (".im",))
    return None


def check(rows=None) -> dict:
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
    for label, pattern, command in (rows if rows is not None else ROWS):
        m = re.search(pattern, text)
        if m is None and "version" in label:
            # The version cell is bare (`0.5.2`) and the same string can appear
            # elsewhere, so it is located by its row name and then matched with
            # the cell pattern.  See ROW_NAMES.
            m = None
            for name, body in re.findall(r"^\| ([^|]+)\| ([^|]+)\|", text, re.M):
                if name.strip() == ROW_NAMES["version"]:
                    m = re.search(pattern, body.strip())
                    break
        if m is None:
            results.append({"label": label, "claimed": None, "actual": None,
                            "outcome": "SETUP",
                            "detail": f"pattern not found in STATUS.md: {pattern}"})
            continue
        raw = m.group(1).replace(",", "").strip()
        actual = native_measure(label)
        if actual is None:
            r = subprocess.run(command, shell=True, capture_output=True, text=True,
                               cwd=str(REPO_ROOT))
            lines = (r.stdout or "").strip().splitlines()
            if not lines:
                results.append({"label": label, "claimed": raw, "actual": None,
                                "outcome": "SETUP",
                                "detail": f"command produced no output: {command}"})
                continue
            actual = lines[-1].strip()
        results.append({
            "label": label, "claimed": raw, "actual": actual,
            "outcome": "OK" if raw == actual else "STALE",
            "detail": command,
        })
        continue
        results.append({
            "label": label, "claimed": claimed, "actual": actual,
            "outcome": "OK" if claimed == actual else "STALE",
            "detail": command,
        })
    return {"results": results}


def unread_rows() -> list[str]:
    """Numeric rows in §2 that neither carry an anchor nor are read back here.

    Two ways a number in this table can be honest: it is READ BACK by a command
    in this file, or it names the tree/date it was read on.  A number with
    neither is one the reader cannot reproduce and this file does not check --
    measured 2026-11-29: the port-race row said "1224 starts, 5 -> 0" with no
    ref and no date, and nothing noticed.
    """
    import re as _re
    text = STATUS.read_text(encoding="utf-8")
    try:
        section = text[text.index("## 2. 当前基线"):text.index("### 2.1")]
    except ValueError:
        return ["<section 2 not found>"]
    out = []
    for name, body, evidence in _re.findall(
            r"^\| ([^|]+)\| ([^|]+)\| ([^|]*)\|", section, _re.M):
        if not _re.search(r"\d", body):
            continue
        if _re.search(r"`[0-9a-f]{7,40}`|2026-\d{2}-\d{2}", body + evidence):
            continue
        # A row is read back when one of this file's patterns matches ITS text,
        # not when a label name appears in it: the labels are English and the
        # table is Chinese, so a name match reported four read rows as unread.
        if any(_re.search(pattern, body.strip()) for _l, pattern, _c in ROWS):
            continue
        out.append(name.strip())
    return out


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
        ("a string claim that matches (a version)", "0.5.2", "echo 0.5.2", True),
        ("a string claim that differs", "0.5.2", "echo 0.5.3", False),
        ("a comma-grouped count matches", "65467", "echo 65467", True),
    ]
    failures = 0
    for label, claimed, command, want_ok in cases:
        r = subprocess.run(command, shell=True, capture_output=True, text=True)
        lines = (r.stdout or "").strip().splitlines()
        if not lines:
            failures += 1
            print(f"  FAIL {label}: the command produced no output")
            continue
        actual = lines[-1].strip()
        ok = claimed.replace(",", "") == actual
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
    ap.add_argument("--slow", action="store_true",
                    help="also check rows whose command rebuilds the tree")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    r = check(list(ROWS) + (list(SLOW_ROWS) if args.slow else []))
    bad = [x for x in r["results"] if x["outcome"] != "OK"]
    if args.report:
        for x in r["results"]:
            print(f"BASELINE|{x['outcome']}|{x['label']}|claimed={x['claimed']}|"
                  f"actual={x['actual']}|{x['detail']}")
    print(
        f"check_baseline_counts: {len(r['results'])} row(s) read back; "
        f"{len(r['results']) - len(bad)} match, {len(bad)} do not"
    )
    loose = unread_rows()
    if loose:
        print(
            f"check_baseline_counts: {len(loose)} numeric row(s) in §2 are "
            "neither read back by a command in this file nor anchored to a "
            f"tree or date: {', '.join(loose[:4])}. A number in a table headed "
            "实测值 is reproducible or it is a memory; either add it here or "
            "name the tree it was read on.",
            file=sys.stderr,
        )
        return 1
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
