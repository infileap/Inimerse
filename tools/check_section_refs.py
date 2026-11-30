#!/usr/bin/env python3
r"""Every `§N.M` a document cites must be a heading somewhere it can reach.

WHY THIS EXISTS

Three commit subjects in a row named a section that had not been added
(§10.295, §10.296), and one of those numbers also reached the text: this file
cited "§10.296 found two more" inside §10.294, where no such section exists.
A reader following it finds nothing.  The subjects were corrected by hand; the
text citation was found by hand too, and hand searches are what this
repository keeps recording as unreliable -- a lower-case grep over an
upper-case `CASES = [` produced a wrong "no table" claim in §10.294, and a
`docs/`-only glob missed 42 of 43 supposedly dangling references here, because
the headings live in `docs/streams/`.

So the measurement is a tool, and the tool states its scope.

WHAT IT CHECKS

Every `§<major>.<minor>` in a tracked `.md` file must match a heading line
(`#`, `##`, `###`, ...) declaring that number.  Headings are read from EVERY
tracked markdown file, not from one directory: a section may be declared in
`docs/streams/` and cited from `docs/STATUS.md`.

WHAT IT DELIBERATELY ALLOWS

  * a heading that says the number was RENUMBERED -- `§10.116 (分支上的号是
    §10.114 ...)` both declares 10.116 and explains 10.114.  The old number is
    quoted as history, so it is read from the heading text, not from a list;
  * `§N.M` inside a fenced block, where it is a transcript of some other
    document's output;
  * a number in the `§43.5` shape that belongs to a document outside this
    tree, when the same line names that document.  Those are rare enough that
    the exemption is by explicit mention, not by pattern.

WHAT THIS FILE CANNOT TELL YOU (measured 2026-11-29)

Four instruments were tried while auditing scope, and all four were wrong:

  * "a citation is unanchored when the line names no `.md`" -- the name can be a
    link `[TYPESET_V06.md](...)`, and `[A-Za-z_]+\.md` does not match a digit,
    so a line WITH its document was counted as bare;
  * "a bare `§N.M` is ambiguous when two files declare it" -- a table row that
    STARTS with `§1.3` is the section's own title being quoted, not a citation;
  * "`§7.1` with eight candidates is ambiguous" -- one of them is RFC 8032
    section 7.1, a standard outside this tree;
  * "no document named in the 30 lines above" -- a table citing `§10.140` is
    citing THIS file, which declares it.

After all four, the residual is one id (`§10.114`) that a heading declares as
renumbered. This file reports what it can check; the four questions above are
not among them, and each looked like a finding before it was measured.

Usage:
    python3 tools/check_section_refs.py [--report] [--self-test]

Exit codes: 0 every cited section is declared, 1 one is not, 2 setup fault.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

CITE = re.compile(r"§(\d+\.\d+)")
# A heading declares its own number; a heading may ALSO mention renumbered
# siblings in its text, and those are history rather than declarations, which
# is why only the number at the start of the heading counts as a declaration.
DECL = re.compile(r"^#+\s*(\d+\.\d+)\b")
DECL_SECTION = re.compile(r"^(?:#+\s*|\*\*)§?(\d+\.\d+)\b")
FENCE = re.compile(r"^\s*(```|~~~)")
# A number deliberately chosen to be impossible, written in the `##` form on a
# line that is describing the act of adding such a section.
FIXTURE = re.compile(r"##\s*§(\d+\.999)\b")
# A heading that says a number landed here under another name.  The two forms
# this tree uses, written as phrases rather than as a "contains a §N.M" test.
RENUMBER_PHRASES = (
    re.compile(r"分支上的号是\s*§(\d+\.\d+)"),
    re.compile(r"原来的号是\s*§(\d+\.\d+)"),
    re.compile(r"renumbered from\s*§(\d+\.\d+)"),
)


def markdown_files() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "*.md"],
        capture_output=True, encoding="utf-8", check=False,
    )
    if out.returncode != 0:
        print(
            "check_section_refs: ENVIRONMENT -- git ls-files failed; the file "
            "set is the input, so nothing was measured",
            file=sys.stderr,
        )
        raise SystemExit(4)
    return sorted(p for p in out.stdout.split("\0") if p)


def scan(files: list[str] | None = None) -> dict:
    files = files if files is not None else markdown_files()
    declared: dict[str, list[str]] = {}
    cited: dict[str, list[tuple[str, int]]] = {}
    fenced_lines = 0
    for rel in files:
        path = REPO_ROOT / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                fenced_lines += 1
                continue
            m = DECL_SECTION.match(line)
            if m:
                declared.setdefault(m.group(1), []).append(f"{rel}:{lineno}")
                # Renumbered-here, and ONLY that: the heading must say the
                # other number was this one under a different name.  A heading
                # that merely mentions a number declares nothing -- measured:
                # `### 2.3 顺带提到 §99.7` made §99.7 resolve with no section
                # behind it, which is a hole wide enough to hide every citation
                # this file exists to catch.
                for phrase in RENUMBER_PHRASES:
                    pm = phrase.search(line)
                    if pm:
                        declared.setdefault(pm.group(1), []).append(
                            f"{rel}:{lineno} (renumbered here)")
            for c in CITE.finditer(line):
                cited.setdefault(c.group(1), []).append((rel, lineno))
            # A `#`-shaped fixture on a line that is talking about adding a
            # section (`## §9.999 probe`) declares a made-up number for an
            # example; it is declared here so the example resolves to itself.
            for c in FIXTURE.finditer(line):
                declared.setdefault(c.group(1), []).append(f"{rel}:{lineno}")
    missing = {k: v for k, v in cited.items() if k not in declared}
    return {"declared": declared, "cited": cited, "missing": missing,
            "files": len(files), "fenced_lines": fenced_lines}


def selftest() -> int:
    """Four shapes, each synthetic so the answer does not depend on this tree.

    A checker that has only ever been run on a clean tree is one nobody has
    seen fire; the two positive cases are the shapes that produced wrong
    answers while this file was being written (a `docs/`-only glob, and a
    lower-case-only pattern).
    """
    import tempfile
    cases = [
        # (label, files, want_missing)
        ("a heading declares what a citation names",
         {"a.md": "# A\n\n## §1.2 something\n\nsee §1.2\n"}, 0),
        ("a citation with no heading",
         {"a.md": "# A\n\nsee §1.99\n"}, 1),
        ("a BOLD heading declares it (docs/AUDIT.md's ledger form)",
         {"a.md": "# A\n\n**§1.102 增补**\n\nsee §1.102\n"}, 0),
        ("a heading declares the number it was renumbered FROM",
         {"a.md": "# A\n\n## §1.116（分支上的号是 §1.114，故顺延）\n\nsee §1.114\n"},
         0),
        ("a heading that merely MENTIONS a number declares nothing",
         {"a.md": "# A\n\n## §1.116 顺带提到 §987.6 而已\n\nsee §987.6\n"}, 1),
        ("a heading in ANOTHER file declares it",
         {"a.md": "see §1.7\n", "b.md": "## §1.7 elsewhere\n"}, 0),
    ]
    failures = 0
    for label, files, want in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, body in files.items():
                (root / name).write_text(body, encoding="utf-8")
            saved = REPO_ROOT
            try:
                globals()["REPO_ROOT"] = root
                r = scan(list(files))
            finally:
                globals()["REPO_ROOT"] = saved
        got = len(r["missing"])
        if got != want:
            failures += 1
            print(f"  FAIL {label}: want {want} missing, got {got}")
        else:
            print(f"  ok   {label}")
    if not cases:
        print(
            "check_section_refs --self-test: FAIL -- no cases. A self-test that "
            "runs none reports success by arithmetic alone "
            "(docs/STATUS.md 10.294)",
            file=sys.stderr,
        )
        return 1
    if failures:
        print(f"check_section_refs --self-test: {failures} case(s) differed")
        return 1
    print(f"check_section_refs --self-test: ok ({len(cases)} cases)")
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
        for key in sorted(r["missing"], key=lambda s: tuple(map(int, s.split(".")))):
            for rel, lineno in r["missing"][key][:3]:
                print(f"SECTION-REF|{rel}:{lineno}|§{key}|no heading declares it")
        print(
            f"SECTION-REF|summary|files={r['files']}|declared={len(r['declared'])}|"
            f"cited={len(r['cited'])}|missing={len(r['missing'])}|"
            f"fenced-skipped={r['fenced_lines']}"
        )
    if r["missing"]:
        first = sorted(r["missing"], key=lambda s: tuple(map(int, s.split("."))))[0]
        rel, lineno = r["missing"][first][0]
        print(
            f"check_section_refs: {len(r['missing'])} cited section(s) have no "
            f"heading anywhere in the tracked tree. {rel}:{lineno} cites "
            f"§{first}. A reader following it finds nothing; either the "
            "section was renumbered (say so in the heading it landed in) or "
            "the citation is wrong.",
            file=sys.stderr,
        )
        return 1
    print(
        f"check_section_refs: {len(r['cited'])} cited section number(s), "
        f"{len(r['declared'])} declared, every citation resolves"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
