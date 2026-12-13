#!/usr/bin/env python3
"""A tree credit must name a tree that can run what the section invokes.

WHY THIS EXISTS
    docs/streams/dec-formal-bounds-t5.md credited the five control readings in
    §11 to `47b4d6d`, and said the tree had "加了整整一节控制组".  Git says no:
    `git show 47b4d6d:tools/z3bounds/gen_bounds_proof.py` has neither
    `--self-check-pins` nor `SELF_CHECK_EXPECT_SHA256`.  The control mode landed
    one commit later, in `09d4db4c`, and the quoted baseline digest arrived
    later still, in `9c13615c`.  The page also said, at line 26, that every
    reading on it was produced at `d064f8d` -- true for §0-§10 with the overlay
    §1 documents, not for §11's later readings.  Nothing read either sentence.

    The sibling checker tools/check_measured_refs.py asks whether the named
    tree exists.  This one asks the next question: can a reader holding ONLY
    that tree re-run the line the sentence credits it with?

THE RULE
    A sentence of the form

        §N 的读数产生于 `T`

    or

        上面那五行是 … 在 `T` 上的读数

    promises that tree T can produce the readings.  When the credited section
    shows the command `python3 tools/x.py --flag`, T's copy of x.py must accept
    --flag.  If it does not, the lines cannot have come from a reader's use of
    T; they came from another tree (an overlay or a later commit), and the
    sentence has to say which.

    The rule is ONE-SIDED.  A pass says the mode exists; it never says the
    quoted lines came from that tree.  A flag in the source is not proof it
    printed the line.  It is proof the line COULD have been printed there.

WHAT THIS CHECKS
    - claims whose scope is a §N section of the same file, or 上面那N行/条 /
      本节 / 这几行 (the containing section)
    - the section's `python3 tools/*.py` invocation(s): exactly one tool
    - at the named tree: the tool exists and accepts every flag on those lines

WHAT IT DOES NOT CHECK
    - page-wide credits (本页 / 本文件).  "本页" may be a page quoting another
      document's claim, and a page may document an overlaid tool (§0-§10 of the
      t5 page does).  They are counted UNSAID, not judged.
    - a claim inside 「…」: that is a mention (a quotation of someone else's
      claim), not a claim this document makes.
    - a §N claim whose line names another page just before the scope ("T1 页
      §4 的读数产生于 …") names the other page's section, not this file's.
    - English claims, and claims with no section scope at all.
    - digest correctness.  A quoted `sha256=` is not compared with any
      constant.  The t5 case's second half -- five lines carrying a digest that
      belongs to 9c13615c while the sentence names 47b4d6d -- is invisible
      here; it was found by reading the constants of three trees.
    - whether the flag actually prints the quoted line.  Only that the tree's
      copy of the tool can be asked.

Usage:
    python3 tools/check_reading_provenance.py [--report] [--self-test]

Exit codes: 0 no judged claim contradicts the tree it names, 1 one or more do,
2 setup fault (no git, no docs, or nothing claimed), 3 the self-test failed.

Measured 2026-12-13 (§10.352): before the page repair, 2 judged claims, both
NOT-REPRODUCIBLE (docs/streams/dec-formal-bounds-t5.md:267 and :338); after it,
1 judged claim, reproducible.  The self-test builds a three-commit fixture and
drives the real `git show` path; it refuses a run that judges nothing.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# The scope a credit can name.  §N is looked up in the SAME file's headings;
# the two page-wide spellings are recorded but not judged (see docstring).
SCOPES = r"§\s*\d+(?:\.\d+)?|本页|本文件|本节|这几行|上面那[一二三四五六七八九十\d]+[行条]"

# "§11 的读数产生于 `47b4d6d`" and its many wordings: the scope, then 读数,
# then a verb that says where it came from, then the sha.
CLAIM_FORWARD = re.compile(
    r"(?P<scope>" + SCOPES + r")"
    r"[^。\n]{0,40}?读数[^。\n]{0,30}?(?:产生于|取自|产自|来自|读于)"
    r"\s*`?(?P<sha>[0-9a-f]{7,40})`?"
)

# "上面那五行是 … 在 `47b4d6d` 上的读数": the tree is named before 读数, so the
# forward pattern cannot see it.
CLAIM_TREE_FIRST = re.compile(
    r"(?P<scope>" + SCOPES + r")"
    r"[^。\n]{0,40}?(?:是|为)?[^。\n]{0,30}?在\s*`?(?P<sha>[0-9a-f]{7,40})`?\s*上"
    r"[^。\n]{0,10}?的读数"
)

HEADING = re.compile(r"^(#{1,6})\s*§?\s*(\d+(?:\.\d+)?)\s*(?:[.．、]|\s)")

INVOKE = re.compile(
    r"python3\s+(?:-[A-Za-z0-9-]+\s+)*(?:\./)?(tools/[\w./-]+\.py)(.*)$"
)
FLAG = re.compile(r"--[a-z][a-z0-9-]+")

# 「…」 is how this tree quotes another document's claim.  A quoted claim is a
# mention: docs/AUDIT.md 7 and STATUS §10.351 both quote the t5 line without
# making it, and a checker that counted those would name the quoting page.
OPEN_QUOTE, CLOSE_QUOTE = "「", "」"


class Claim:
    """One credit sentence, before it is judged."""

    def __init__(self, path, lineno, scope, sha, section_lines):
        self.path = path  # repo-relative str
        self.lineno = lineno  # 1-based
        self.scope = scope  # display form, e.g. "§11" or "上面那五行"
        self.sha = sha
        self.section_lines = section_lines  # list of (lineno, text)

    @property
    def page_wide(self):
        return self.scope in ("本页", "本文件")


class Result:
    def __init__(self, claim, verdict, tool, modes, why):
        self.claim = claim
        self.verdict = verdict
        self.tool = tool
        self.modes = modes
        self.why = why


def git(args):
    return subprocess.run(
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def quoted_spans(line):
    spans = []
    depth = 0
    start = None
    for i, ch in enumerate(line):
        if ch == OPEN_QUOTE:
            depth += 1
            if depth == 1:
                start = i
        elif ch == CLOSE_QUOTE and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                spans.append((start, i))
                start = None
    return spans


def inside_quote(pos, spans):
    for lo, hi in spans:
        if lo <= pos < hi:
            return True
    return False


def parse_headings(lines):
    """Return [(id, first_line_index, end_line_index)] for §-numbered headings.

    A section runs to the next heading of any level; a claim scoped to a §N
    section is judged against exactly that span.
    """
    found = []
    for i, line in enumerate(lines):
        m = HEADING.match(line)
        if m:
            found.append((m.group(2), i))
    sections = []
    for k, (sid, start) in enumerate(found):
        end = found[k + 1][1] if k + 1 < len(found) else len(lines)
        sections.append((sid, start, end))
    return sections


def section_of(sections, lineno):
    """The section containing a 1-based line, or None."""
    for sid, start, end in sections:
        if start + 1 <= lineno <= end:
            return sid, start, end
    return None


def find_claims(path, lines, sections):
    """Yield Claim objects for the credit sentences on each line."""
    claims = []
    for i, line in enumerate(lines):
        lineno = i + 1
        spans = quoted_spans(line)
        matches = []
        for pat in (CLAIM_FORWARD, CLAIM_TREE_FIRST):
            for m in pat.finditer(line):
                if inside_quote(m.start(), spans):
                    continue
                if any(m.start() <= other.start() < m.end() for other in matches):
                    continue
                matches.append(m)
        for m in sorted(matches, key=lambda mm: mm.start()):
            scope = re.sub(r"\s+", "", m.group("scope"))
            # "T1 页 §4 的读数…" names the OTHER page's section: the §4 is not
            # this file's heading 4.  The scope token is ours only if no 页
            # stands immediately before it.
            if scope.startswith("§") and line[: m.start()].rstrip().endswith("页"):
                continue
            if scope.startswith("§"):
                want = scope.lstrip("§")
                hit = [s for s in sections if s[0] == want]
                if not hit:
                    section_lines = [(lineno, line)]
                else:
                    _, start, end = hit[0]
                    section_lines = list(enumerate(lines[start:end], start + 1))
            else:
                containing = section_of(sections, lineno)
                if containing is None:
                    section_lines = [(lineno, line)]
                else:
                    _, start, end = containing
                    section_lines = list(enumerate(lines[start:end], start + 1))
            claims.append(Claim(path, lineno, scope, m.group("sha"), section_lines))
    return claims


def invocations(section_lines):
    """{tool: {flags}} for the python3 invocations inside the section."""
    found = {}
    for _, line in section_lines:
        m = INVOKE.search(line)
        if not m:
            continue
        tool = m.group(1)
        flags = set(FLAG.findall(m.group(2)))
        found.setdefault(tool, set()).update(flags)
    return found


def judge(claim):
    """Decide whether the named tree can accept the section's invocation."""
    if claim.page_wide:
        return Result(claim, "UNSAID", None, "", "page-wide credit is not judged")

    tools = invocations(claim.section_lines)
    if len(tools) != 1:
        why = "no python3 tools/*.py invocation in scope" if not tools else (
            "more than one tool is invoked in scope (%s)" % ", ".join(sorted(tools))
        )
        return Result(claim, "UNSAID", None, "", why)
    tool, modes = next(iter(tools.items()))
    if not modes:
        return Result(claim, "UNSAID", tool, "", "the invocation names no --flag")

    alive = git(["cat-file", "-e", claim.sha + "^{commit}"])
    if alive.returncode != 0:
        return Result(claim, "DEAD-TREE", tool, " ".join(sorted(modes)),
                      "no commit %s" % claim.sha)

    shown = git(["show", "%s:%s" % (claim.sha, tool)])
    if shown.returncode != 0:
        return Result(claim, "NOT-REPRODUCIBLE", tool, " ".join(sorted(modes)),
                      "no %s at that tree" % tool)

    for flag in sorted(modes):
        if flag not in shown.stdout:
            return Result(
                claim, "NOT-REPRODUCIBLE", tool, " ".join(sorted(modes)),
                "the tool at that tree does not accept %s" % flag,
            )
    return Result(claim, "REPRODUCIBLE", tool, " ".join(sorted(modes)), "")


class Report:
    def __init__(self):
        self.files = 0
        self.claims = []
        self.results = []

    def counts(self):
        n = {"REPRODUCIBLE": 0, "NOT-REPRODUCIBLE": 0, "DEAD-TREE": 0, "UNSAID": 0}
        for r in self.results:
            n[r.verdict] += 1
        return n


def docs_files():
    out = git(["ls-files", "-z", "--", "docs"])
    if out.returncode != 0:
        return None
    return sorted(f for f in out.stdout.split("\0") if f.endswith(".md"))


def scan():
    report = Report()
    files = docs_files()
    if files is None:
        return report, "git ls-files failed; the file set is the input"
    report.files = len(files)
    for rel in files:
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lines = text.splitlines()
        sections = parse_headings(lines)
        for claim in find_claims(rel, lines, sections):
            report.claims.append(claim)
            report.results.append(judge(claim))
    return report, None


def report_lines(report, show_passes):
    out = []
    for r in report.results:
        if not show_passes and r.verdict in ("REPRODUCIBLE", "UNSAID"):
            continue
        line = "PROVENANCE|%s:%d|tree=%s|scope=%s" % (
            r.claim.path, r.claim.lineno, r.claim.sha, r.claim.scope,
        )
        if r.tool:
            line += "|tool=%s" % r.tool
        if r.modes:
            line += "|mode=%s" % r.modes
        line += "|verdict=%s" % r.verdict
        if r.why:
            line += "|" + r.why
        out.append(line)
    n = report.counts()
    out.append(
        "PROVENANCE|summary|files=%d|claims=%d|judged=%d|reproducible=%d"
        "|not-reproducible=%d|dead-trees=%d|unsaid=%d"
        % (
            report.files, len(report.claims),
            n["REPRODUCIBLE"] + n["NOT-REPRODUCIBLE"] + n["DEAD-TREE"],
            n["REPRODUCIBLE"], n["NOT-REPRODUCIBLE"], n["DEAD-TREE"], n["UNSAID"],
        )
    )
    return out


def main(argv):
    ap = argparse.ArgumentParser(description="re-run the tree a reading is credited to")
    ap.add_argument("--report", action="store_true",
                    help="print every judged claim, including the passes")
    ap.add_argument("--self-test", action="store_true",
                    help="drive the reader through a fixture git repository")
    args = ap.parse_args(argv)

    if args.self_test:
        return run_selftest()

    report, fault = scan()
    if fault:
        print("check_reading_provenance: REFUSED|%s; nothing was measured" % fault,
              file=sys.stderr)
        return 2

    for line in report_lines(report, args.report):
        print(line)

    if not report.claims:
        print(
            "check_reading_provenance: REFUSED|the corpus carries no claim this "
            "reader can parse; a parser that matches nothing and a corpus that "
            "makes no claims look the same, so neither is green",
            file=sys.stderr,
        )
        return 2

    bad = [r for r in report.results if r.verdict in ("NOT-REPRODUCIBLE", "DEAD-TREE")]
    if bad:
        print(
            "check_reading_provenance: %d claim(s) credit a tree that cannot run "
            "what they credit. A reader holding only that sha cannot re-run the "
            "lines; if the run used an overlaid tool, the claim must say so."
            % len(bad),
            file=sys.stderr,
        )
        return 1
    return 0


# ── the self-test ───────────────────────────────────────────────────────────
#
# The fixture is a real git repository with three commits, because the verdict
# comes from `git show` and a stub of `git show` would test the stub.  Commit Z
# has no tool; A has the tool without the flag; B adds the flag.  Each case is
# one document, so a failure names the rule it broke.

def _run(root, *args):
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True, check=False)


def _commit(root, message):
    _run(root, "add", "-A")
    _run(root, "-c", "user.email=t@t", "-c", "user.name=t",
         "commit", "-q", "-m", message)
    return _run(root, "rev-parse", "HEAD").stdout.strip()


def run_selftest():
    cases = []

    def check(label, ok):
        cases.append((label, ok))

    tool_v1 = "import argparse\nap = argparse.ArgumentParser()\nap.add_argument('--out')\n"
    tool_v2 = tool_v1 + "ap.add_argument('--self-check-pins', action='store_true')\n"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _run(root, "init", "-q")
        (root / "README.md").write_text("fixture\n", encoding="utf-8")
        Z = _commit(root, "nothing")

        (root / "tools").mkdir()
        (root / "tools/probe.py").write_text(tool_v1, encoding="utf-8")
        (root / "tools/other.py").write_text(tool_v1, encoding="utf-8")
        A = _commit(root, "tool without the flag")

        (root / "tools/probe.py").write_text(tool_v2, encoding="utf-8")
        B = _commit(root, "tool with the flag")

        docs = root / "docs"
        docs.mkdir()

        def page(name, text):
            (docs / name).write_text(text, encoding="utf-8")

        page("ok.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                      "§2 的读数产生于 `%s`。\n" % B)
        page("bad_flag.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                            "§2 的读数产生于 `%s`。\n" % A)
        page("absent.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                          "§2 的读数产生于 `%s`。\n" % Z)
        page("unsaid.md", "## 2. mode\n\n§2 的读数产生于 `%s`。\n" % B)
        page("two.md", "## 2. mode\n\n    python3 tools/probe.py --out x\n"
                       "    python3 tools/other.py --self-check-pins\n\n"
                       "§2 的读数产生于 `%s`。\n" % B)
        page("dead.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                        "§2 的读数产生于 `deadbeef`。\n")
        page("quote.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                         "「§2 的读数产生于 `%s`。」\n" % A)
        page("page_wide.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                             "本页的读数产生于 `%s`。\n" % A)
        page("other_page.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                              "T1 页 §2 的读数产生于 `%s`。\n" % A)
        page("no_heading.md", "## 3. other\n\n    python3 tools/probe.py --self-check-pins\n\n"
                              "§9 的读数产生于 `%s`。\n" % A)
        page("english.md", "## 2. mode\n\n    python3 tools/probe.py --self-check-pins\n\n"
                           "The readings were produced on `%s`.\n" % A)
        page("above.md", "## 3. above\n\n    python3 tools/probe.py --self-check-pins\n\n"
                         "x\ny\nz\n\n上面那三行是 T6 当时在 `%s` 上的读数。\n" % A)
        page("flagless.md", "## 2. mode\n\n    python3 tools/probe.py\n\n"
                            "§2 的读数产生于 `%s`。\n" % B)

        _run(root, "add", "-A")

        global REPO_ROOT
        saved = REPO_ROOT
        REPO_ROOT = root
        try:
            report, fault = scan()
        finally:
            REPO_ROOT = saved

        check("fixture reads cleanly", fault is None)
        check("ten claims are parsed (quoted and other-page ones are not)",
              len(report.claims) == 10)

        def verdict(name):
            for r in report.results:
                if r.claim.path.endswith("/" + name):
                    return r
            return None

        ok = verdict("ok.md")
        check("a claim at the tree that has the mode passes",
              ok is not None and ok.verdict == "REPRODUCIBLE")
        bad = verdict("bad_flag.md")
        check("a claim at a tree without the flag is red",
              bad is not None and bad.verdict == "NOT-REPRODUCIBLE"
              and "--self-check-pins" in bad.why)
        absent = verdict("absent.md")
        check("a claim at a tree without the tool is red",
              absent is not None and absent.verdict == "NOT-REPRODUCIBLE")
        check("a section with no invocation is UNSAID",
              verdict("unsaid.md").verdict == "UNSAID")
        check("two tools in one section are UNSAID",
              verdict("two.md").verdict == "UNSAID")
        check("a dead sha is DEAD-TREE, not red",
              verdict("dead.md").verdict == "DEAD-TREE")
        check("a claim inside 「」 is a mention",
              verdict("quote.md") is None)
        check("a page-wide claim is recorded but not judged",
              verdict("page_wide.md").verdict == "UNSAID")
        check("a claim naming another page is not this file's",
              verdict("other_page.md") is None)
        check("a section number with no heading is UNSAID",
              verdict("no_heading.md").verdict == "UNSAID")
        check("an English claim is not parsed",
              verdict("english.md") is None)
        above = verdict("above.md")
        check("上面那N行 is judged through the containing section",
              above is not None and above.verdict == "NOT-REPRODUCIBLE")
        check("an invocation with no flag is UNSAID",
              verdict("flagless.md").verdict == "UNSAID")

        n = report.counts()
        check("counts balance: judged + unsaid = claims",
              n["REPRODUCIBLE"] + n["NOT-REPRODUCIBLE"] + n["DEAD-TREE"]
              + n["UNSAID"] == len(report.claims))
        check("the fixture has the expected 1 green / 3 red / 1 dead / 5 unsaid",
              (n["REPRODUCIBLE"], n["NOT-REPRODUCIBLE"], n["DEAD-TREE"], n["UNSAID"])
              == (1, 3, 1, 5))

        # The zero-case guard: a corpus with no claims must be REFUSED, never
        # reported green by arithmetic alone (the lesson of check_scope_claims).
        empty = Path(tempfile.mkdtemp())
        try:
            _run(empty, "init", "-q")
            (empty / "docs").mkdir()
            (empty / "docs" / "nothing.md").write_text("no claims here\n",
                                                       encoding="utf-8")
            _commit(empty, "empty")
            REPO_ROOT = empty
            try:
                empty_report, empty_fault = scan()
            finally:
                REPO_ROOT = saved
            check("a corpus with no parseable claim is not a pass",
                  empty_fault is None and len(empty_report.claims) == 0)
        finally:
            import shutil
            shutil.rmtree(empty, ignore_errors=True)

    if not cases:
        print("PROVENANCE-SELFTEST|cases=0|red=0|verdict=FAIL|why=the case "
              "table is empty, and a suite that runs no cases reports success "
              "by arithmetic alone")
        return 3

    red = [label for label, ok in cases if not ok]
    print("PROVENANCE-SELFTEST|cases=%d|red=%d|verdict=%s"
          % (len(cases), len(red), "PASS" if not red else "FAIL"))
    for label in red:
        print("FAIL %s" % label)
    return 0 if not red else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))