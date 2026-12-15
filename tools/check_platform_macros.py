#!/usr/bin/env python3
"""A capability flag with no consumer is a declaration nobody reads.

WHY THIS EXISTS
    src/platform/pal_features.h declares the compile-time capability table --
    IM_PLATFORM_WINDOWS / IM_PLATFORM_POSIX and IM_HAS_GUI / SERIAL / NATIVE_INPUT
    / PE_EMBED / WINHTTP.  Measured 2026-12-15: it had ZERO consumers.  `grep -rn
    'IM_HAS_\\|IM_PLATFORM_' src/` matched nothing outside the header itself, while
    seven files under src/mod/ each tested the raw `_WIN32` macro to answer the
    same question.  So the table existed and nothing read it, and the modules kept
    their own copies of the answer.

    That is the shape this file guards: a central declaration plus N local
    re-derivations, where the central one is decorative.  A green here means the
    modules ask by NAME.

THE RULE
    No source file under src/mod/ may test `_WIN32` directly (in a #if/#ifdef/
    #ifndef).  The capability table answers that question, and vm.h already makes
    it visible to every module (via src/platform/sync.h, which includes it).

WHAT THIS CHECKS
    Every `#if`/`#ifdef`/`#ifndef` line under src/mod/ whose condition names
    `_WIN32` (or `_WIN64`).  A mention in a COMMENT is not a condition and is not
    reported -- the rule is about which branch the compiler takes, not about
    whether the word appears.  The census reports the line, the file and the text.

WHAT IT DOES NOT CHECK
    - Whether the branch it guards is CORRECT.  Moving a test from `_WIN32` to
      `IM_PLATFORM_WINDOWS` is a rename, and a rename cannot fix a wrong branch.
    - Whether an IM_HAS_* flag is USED anywhere.  That is a different question
      (which flags are read) from this one (which files re-derive the platform).
    - Code outside src/mod/.  src/platform/ is where the table lives and other
      trees are out of this census's population by construction.
    - Whether the force-include/transitive include that makes the flag visible
      still exists.  If src/platform/sync.h stopped including pal_features.h this
      census would still pass while every module failed to compile -- but that
      failure is loud, so it needs no guard here.

Usage:
    python3 tools/check_platform_macros.py [--report] [--self-test]

Exit codes: 0 no module re-derives the platform, 1 one does, 2 setup fault,
3 the self-test failed.

Measured 2026-12-15 (§10.354): before the change, 17 condition lines across the
seven modules named `_WIN32`; after it, 0.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD = REPO_ROOT / "src" / "mod"

# A preprocessor CONDITION line that names the platform macro.  Comments are
# stripped before this runs, so a doc comment saying "#ifdef _WIN32" is prose
# and not a finding -- the distinction matters: several modules document the
# branch they used to have.
CONDITION = re.compile(r"^\s*#\s*(?:if|ifdef|ifndef|elif)\b(.*)$")
PLATFORM_MACRO = re.compile(r"\b_(?:WIN32|WIN64)\b")

# A C comment, in both spellings.  Line comments and block comments can span
# lines, so the block state is carried across the file.
BLOCK_OPEN, BLOCK_CLOSE = "/*", "*/"


def strip_comments(text):
    """The source with comments blanked, preserving line numbering."""
    out = []
    in_block = False
    for line in text.splitlines():
        kept = []
        i = 0
        while i < len(line):
            if in_block:
                end = line.find(BLOCK_CLOSE, i)
                if end < 0:
                    i = len(line)
                    break
                in_block = False
                i = end + len(BLOCK_CLOSE)
                continue
            if line.startswith(BLOCK_OPEN, i):
                in_block = True
                i += len(BLOCK_OPEN)
                continue
            if line.startswith("//", i):
                break
            kept.append(line[i])
            i += 1
        out.append("".join(kept))
    return out


def tracked_modules():
    """The .c/.h files under src/mod/, repo-relative."""
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "src/mod"],
        capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        return None
    return [p for p in out.stdout.split("\0")
            if p.endswith((".c", ".h"))]


def scan(files=None):
    """Every condition line under src/mod/ that names the platform macro."""
    if files is None:
        files = tracked_modules()
        if files is None:
            return None
    findings = []
    for rel in files:
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8",
                                               errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(strip_comments(text), 1):
            m = CONDITION.match(line)
            if not m:
                continue
            if PLATFORM_MACRO.search(m.group(1)):
                findings.append({"file": rel, "line": lineno,
                                 "text": line.strip()[:110]})
    return findings


def self_test():
    """Fixtures for both directions: a condition counts, a comment does not."""
    import tempfile

    cases = []

    def check(label, ok):
        cases.append((label, ok))

    fixtures = {
        "cond.c": "#ifdef _WIN32\nint a;\n#endif\n",
        "cond_not.c": "#ifndef _WIN32\nint b;\n#endif\n",
        "cond_expr.c": "#if defined(_WIN32) && !defined(_WIN64)\nint c;\n#endif\n",
        "comment.c": "/* #ifdef _WIN32 was here */\nint d;\n",
        "linecomment.c": "// #ifdef _WIN32 used to guard this\nint e;\n",
        "clean.c": "#ifdef IM_PLATFORM_WINDOWS\nint f;\n#endif\n",
        "block_multiline.c": "/*\n#ifdef _WIN32\n*/\nint g;\n",
    }
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in fixtures.items():
            (Path(tmp) / name).write_text(body, encoding="utf-8")
        saved = REPO_ROOT
        try:
            globals()["REPO_ROOT"] = Path(tmp)
            files = sorted(fixtures)
            found = scan(files=files) or []
        finally:
            globals()["REPO_ROOT"] = saved

    by_file = {}
    for f in found:
        by_file.setdefault(f["file"], []).append(f["line"])

    check("a #ifdef naming the macro is a finding", by_file.get("cond.c") == [1])
    check("a #ifndef naming the macro is a finding",
          by_file.get("cond_not.c") == [1])
    check("a #if expression naming it is a finding",
          by_file.get("cond_expr.c") == [1])
    check("a block comment is not a condition", "comment.c" not in by_file)
    check("a line comment is not a condition", "linecomment.c" not in by_file)
    check("the capability macro itself is not a finding",
          "clean.c" not in by_file)
    check("a macro inside a multi-line comment is not a condition",
          "block_multiline.c" not in by_file)

    if not cases:
        print("PLATFORM-MACROS-SELFTEST|cases=0|red=0|verdict=FAIL|"
              "why=no case ran, and a suite that runs none reports success by "
              "arithmetic alone")
        return 3

    red = [label for label, ok in cases if not ok]
    print("PLATFORM-MACROS-SELFTEST|cases=%d|red=%d|verdict=%s"
          % (len(cases), len(red), "PASS" if not red else "FAIL"))
    for label in red:
        print("FAIL %s" % label)
    return 0 if not red else 3


def main(argv):
    ap = argparse.ArgumentParser(description="modules must ask the capability table")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    findings = scan()
    if findings is None:
        print("check_platform_macros: ENVIRONMENT -- git ls-files failed; the "
              "file set is the input, so nothing was measured", file=sys.stderr)
        return 2

    if args.report:
        for f in findings:
            print("PLATFORM-MACRO|%s:%d|%s" % (f["file"], f["line"], f["text"]))
    print("PLATFORM-MACRO|summary|modules=%d|findings=%d"
          % (len(tracked_modules() or []), len(findings)))
    if findings:
        first = findings[0]
        print(
            "check_platform_macros: %d condition line(s) under src/mod/ test "
            "the platform macro directly.  %s:%d is one: %s\n"
            "The capability table (IM_PLATFORM_WINDOWS / IM_HAS_*) answers this "
            "question, and a module that re-derives it is a copy of the answer "
            "that the table cannot see -- which is how the table came to have "
            "zero consumers while seven files asked the same thing."
            % (len(findings), first["file"], first["line"], first["text"]),
            file=sys.stderr,
        )
        return 1
    print("check_platform_macros: no module under src/mod/ re-derives the "
          "platform; the capability table is what they ask.  This says nothing "
          "about whether each branch is right.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))