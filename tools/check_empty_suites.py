#!/usr/bin/env python3
"""A self-test that runs no cases must not report success.

`tools/` holds the checkers that report on the tree, and most of them carry a
`--self-test` that drives the checker against inputs whose answer is known.
The shape this guards against was measured 2026-11-28 (§10.293, §10.294):
empty the case table and the self-test still printed `OK` and exited 0 --

    check_probe_failure_paths: PROBE-FAILPATH-SELFTEST-VERDICT|cases=0|red=0|verdict=PASS

-- because `red == 0` was the whole verdict.  A suite that runs nothing reports
success by arithmetic alone, and it cannot be told apart from a working one.

The deeper one: **printing a case count is not a guard.**  Two of the four
tools already printed one and still passed, one because the count was
`len(cases) + 2` and could never be zero, the other because zero was not a
failure.  So this checks the EXIT CODE, not the output.

HOW IT DECIDES

For every tool in `tools/` that accepts a self-test flag (`--self-test` or
`--selftest`), it writes a dot-prefixed copy BESIDE the original -- in the
tool's own directory, so a tool that resolves its repo root from `__file__`
still resolves it to this tree -- runs the copy's self-test **unfrozen** first
and requires it to pass, then empties the first list literal assigned to a name
matching `cases` (or, when there is no table, freezes the assertion counter),
runs the copy again, and requires a non-zero exit.  A tool whose self-test has
neither is SKIPPED and counted as such, because "no case table" and "a case
table that cannot be emptied" are different facts and neither is a pass.

The unfrozen run is what makes the verdict earned.  Measured 2026-12-02
(§10.300): a copy that ran in a subdirectory of `tools/` made a tool resolve
its repo root to `tools/`, so it exited non-zero for a reason the freeze had
nothing to do with, and this census called that GUARDED.  So a tool whose
self-test does not pass unfrozen is reported NOT-MEASURED and fails the run
rather than being counted as guarded.

The population is **every tool in `tools/`, not only the `check_*.py`**:
measured 2026-12-02 (§10.303) the tree holds 35 tools that carry a self-test
flag, of which 27 match `check_*.py` -- and this census probes the 26 that are
not itself.  The other eight -- the audits, the mutation audits, the ref
guard, the pin tool -- are checkers too, and their zero guards were never
asked.  Reporting "0 unguarded" over the 26 would be a green over a population
the tree does not have.

Usage:
    python3 tools/check_empty_suites.py [--report]

Exit codes: 0 every suite with a case table fails on an empty one, 1 one did
not or could not be measured, 2 a setup fault, 4 an environment refusal.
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
TOOLS = REPO_ROOT / "tools"

# The flag vocabulary is shared with the other two censuses, so that the
# three agree on which tools have a self-check before they disagree about
# what a self-check says.  See tools/self_test_flags.py for why a list of
# spellings did not work.
sys.path.insert(0, str(TOOLS))
import self_test_flags as F  # noqa: E402

CASE_LIST = re.compile(
    r"^(\s*)(\w*(?:[Cc][Aa][Ss][Ee][Ss]|[Tt][Ee][Ss][Tt][Ss]|"
    r"[Ss][Uu][Ii][Tt][Ee]|[Cc][Hh][Ee][Cc][Kk][Ss]|"
    r"[Cc][Ee][Ll][Ll][Ss]|"
    # `SELFTEST_*` is a fourth spelling of the same thing, and a type
    # annotation between the name and the `=` is a fifth shape of the same
    # assignment.  Without either, a suite whose tables are named
    # `SELFTEST_SHAPES` / `SELFTEST_UNTOUCHED` / `SELFTEST_FAILS_UNDER_O` and
    # declared `SELFTEST_SHAPES: list[tuple[str, str]] = [` -- measured
    # 2026-12-02, `rewrite_asserts.py` -- is not recognised as having a table
    # at all, so the census asks it the counter question instead of the table
    # question, freezes a counter its count never reads, and reports a detail
    # (`cases=10`) that does not describe the run it measured.
    # `cells` is a sixth: measured 2026-12-03, `aot_mir_surface.py` names its
    # table `cells` and grows it with `+=`; without it the census reports
    # NO-TABLE about a tool that has one.
    r"[Ss][Ee][Ll][Ff][Tt][Ee][Ss][Tt])\w*)((?:\s*:\s*[^=\n]*?)?)\s*=\s*\["
    # The `[` must END its line, and the table must close on a line of its own
    # indent followed by `]`.  Without the first half the two shapes are
    # conflated, and the conflation DELETES CODE rather than emptying a table:
    # measured 2026-12-05, `aot_cover.test.py` declares its counter as
    # `checks = [0]`, whose literal closes on its own line, so the regex kept
    # scanning to the next line that was `    ]` -- the closing bracket of the
    # `samples` table 30 lines later -- and "emptying the table" replaced
    # everything from `checks = [0]` through that bracket with `checks = []`.
    # The `check()` helper went with it, and the run died on
    # `NameError: name 'samples' is not defined`: the probe edited the file into
    # something that could not run, then read the non-zero exit as GUARDED.
    # A same-line literal is not a table this census knows how to empty; it
    # must say so, not guess.
    r"[ \t]*(?:#[^\n]*)?(\n.*?)^\1\]",
    re.S | re.M,
)


SELF = Path(__file__).resolve()

# A tool whose self-test asserts a property of the file it is running from
# cannot be measured from a copy: the copy is a different file, and the
# assertion is about the running file's identity.  Named rather than
# detected -- measured 2026-12-02 (§10.303), `ref_substitute_guard.py`'s
# denominator control asserts that the guard's own source is inside the
# scanned denominator, and `self_identity()` resolves that from `__file__`;
# from the census's copy that is the copy, which `git ls-files` does not
# list, so the assertion fails for a reason that is not the zero guard.
# Excluding it with the reason named is honest; counting it as GUARDED, which
# a non-zero exit from the copy would produce, would not be.
UNMEASURED_FROM_A_COPY = {
    "ref_substitute_guard.py": (
        "its denominator control asserts that the guard's own source is "
        "inside the scanned denominator, and that is a claim about the "
        "identity of the file it runs from; the census's copy is a "
        "different, untracked file"
    ),
}


SELF_TEST_FLAG_TOKEN = F.SELF_CHECK_FLAG


def self_test_flag(src: str) -> str:
    """The flag this tool's self-check is reached by, or "" if it has none.

    The tree spells it several ways -- `--self-test`, `--selftest`,
    `--self-check`, `--selfcheck`, and the longer `--self-check-refusals`
    and `--self-check-pins` -- and the census has to pass the one the tool
    actually accepts.  A tool asked with the other spelling refuses it as an
    unknown argument, exits non-zero, and would look NOT-MEASURED for the
    wrong reason: the probe would have measured its argument parser instead
    of its zero guard.  Measured 2026-12-02: 17 tools (the `.test.py` suites
    and the compiler-side checks) carry only `--self-check`, and the census's
    two-spelling rule never asked any of them the question it answers -- so
    their "0 unguarded" was a green over a population it did not measure.

    The match is a **complete token**, not a prefix.  Two flags in this tree
    are longer than the spelling they contain -- `--self-check-refusals`
    (`check_inimbc_writer_half.py`) and `--self-check-pins`
    (`z3bounds_selfcheck_pins.py`) -- and a prefix match read both as
    `--self-check`, so the probe passed a flag the tool never defines.  A tool
    whose only flag is a longer one is still measured, through the token
    pattern.

    The vocabulary is shared with the other two censuses (see
    tools/self_test_flags.py): the three had drifted into three answers to
    "which tools have a self-check", and the census that owns the newest
    spelling was deciding what the others saw.

    The flag handed to the probe is the one the tool ACCEPTS, and a tool
    that accepts none is handed nothing: a tool whose self-check needs no
    flag -- it defines the function and calls it on every run -- would have
    its argument parser refuse a flag it does not define, and the probe
    would have measured that refusal instead of the zero guard.
    """
    return F.primary_flag(src)


def tracked_names() -> set[str]:
    """The `tools/` paths git tracks, as repo-relative names.

    The census measures the tree, not the working directory.  Measured
    2026-12-02: three untracked dotfiles left behind by another session
    (`.new283.py`, `.old283.py`, `.probe283scan.py`) matched `tools/*.py` and
    were reported UNGUARDED -- a verdict about files the repository does not
    contain, and a green that the committed tree never had to earn.

    The filter still earns its place, and its reason has changed: measured
    2026-12-06 (§10.322), 33 such files had been COMMITTED in `e2d3539d` --
    a tracked filter alone would not have excluded them -- and those are now
    deleted.  This function stays because the shape recurs (a census writes a
    dot-prefixed copy beside each tool), and because `git ls-files` is still
    what makes the population the committed tree rather than the directory.
    """
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--", "tools/"],
        cwd=str(REPO_ROOT), capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return set()
    return {name for name in proc.stdout.split("\0") if name}


def candidates() -> list[Path]:
    """Every other tool in `tools/` with a --self-test.

    Not just the `check_*.py`: measured 2026-12-02 (§10.303) the tree has
    eight self-test-carrying tools outside that pattern (the audits, the
    mutation audits, the ref guard, the pin tool), and a census that sweeps
    only the checkers would report "0 unguarded" over a population the tree
    does not have.

    Excluded: this file, the shared flag vocabulary, and the tools in
    `UNMEASURED_FROM_A_COPY`.  This file is a checker with a --self-test, so
    a census that included it would probe it, which runs its self-test,
    which writes synthetic tools and probes those -- measured: that produced
    `tools/tools/check_probe_a.py` and a FileNotFoundError.  A checker cannot
    census itself, and that is a property of the shape rather than a name.
    The others cannot be measured from a copy at all, for the reason their
    entry states.

    The shared vocabulary is a LIBRARY, not a tool: it names the flags
    rather than accepting one, and it has no self-check to be guarded.
    Measured 2026-12-03 (§10.307): it mentions every self-check flag in the
    tree, so a census that swept it would have probed a library as though
    it were a suite, and asked it to run a flag it does not accept.

    And `tools/check_census_populations.py` cannot census itself either:
    it imports THIS module to read this population, so probing it would
    import the census and run its self-test, which writes synthetic tools
    and probes those -- the same recursion this file's own exclusion
    avoids.  Measured 2026-12-04 (§10.308): the population checker found
    the difference and named it, which is the same property stated in
    `tools/check_census_populations.py`'s exclusion table.
    """
    tracked = tracked_names()
    return sorted(
        p for p in TOOLS.glob("*.py")
        if p.resolve() != SELF
        and not p.name.startswith(".")
        and p.name not in UNMEASURED_FROM_A_COPY
        and p.name != "self_test_flags.py"
        and p.name != "check_census_populations.py"
        and f"tools/{p.name}" in tracked
        and has_a_self_check(p.read_text(encoding="utf-8", errors="replace"))
    )


def has_a_self_check(src: str) -> bool:
    """Does this source have a self-check at all -- by flag or by function?

    Two shapes, and the tree has both.  A tool that ACCEPTS a self-check
    flag is asked with it.  A tool that instead defines a function whose
    name says it is a self-check and calls it on every run needs no flag at
    all -- measured 2026-12-03 (§10.307):
    `tools/dec_mirror_behavior_probe.py` defines `mutation_selfcheck()` and
    calls it from `main()`, so asking it for a flag it does not define would
    have measured its argument parser instead of its zero guard.
    """
    return bool(F.own_flag(src) or F.has_self_check_function(src))


def run_copy(text: str, path: Path, flag: str, env: dict,
             timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run `text` as a copy of `path`, placed BESIDE it, then remove it.

    The copy goes into the tool's own directory, not into a temporary
    subdirectory of it.  A tool that resolves its repo root from `__file__` --
    as `check_shape_assertions.py` does to find the binary it audits -- takes
    the parent of its parent; a copy in a subdirectory of tools/ resolves that
    to tools/, finds no build, and exits non-zero for a reason that is not its
    zero guard.  The census read that as GUARDED, a verdict the tool never
    earned.  The copy is dot-prefixed so no `tools/*.py` glob and no
    `check_*.py` pattern picks it up while it exists.
    """
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".empty_suites_",
                                suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        cmd = [sys.executable, name]
        if flag:
            cmd.append(flag)
        return subprocess.run(
            cmd,
            capture_output=True, text=True, cwd=str(REPO_ROOT), env=env,
            timeout=timeout,
        )
    finally:
        os.unlink(name)


def _ran(out: str) -> int | None:
    """The count the tool's own line reports, or None when it prints none.

    The tree spells it three ways -- `cases=N`, `checks=N` and `N checks` --
    and the census reads all three.  A count it cannot parse is a report it
    did not measure, and the census must say that rather than read zero.
    """
    m = re.search(r"(?:cases|checks)=(\d+)|(\d+) checks", out)
    return int(m.group(1) or m.group(2)) if m else None


# A run that ends on a Python error did not reach the tool's own verdict.  The
# three shapes the tree actually produces: a runtime traceback ends on
# `NameError: ...`; a file that no longer compiles ends on `IndentationError:
# ...` / `SyntaxError: ...` with no `Traceback` line at all; and anything caught
# and re-raised ends on `SomeError: ...` too.  All three start the final line at
# column 0 with a name ending in `Error` or `Exception` followed by `: `.
_CRASH = re.compile(
    r"^(?:[A-Za-z_][\w.]*(?:Error|Exception): |Traceback \(most recent call last\):)",
    re.M,
)


def _verdict(r: subprocess.CompletedProcess, out: str) -> str:
    """GUARDED / NOT-REACHABLE / UNGUARDED / BROKEN for a run of an emptied suite.

    The exit code is not the whole question: a tool may keep a case outside
    the table it was emptied of, or count from somewhere the probe did not
    touch, so exit 0 can be correct while the suite still ran cases.  Its own
    count line is the only evidence of whether it ran anything, and the tree
    spells it more than one way: `cases=N`, `checks=N` and `N checks`.
    Measured 2026-12-02: a regex that read only `cases=` classified
    `aot_mir_cover.test.py` (`aot_mir_cover self-check: ok (38 checks)`) as
    UNGUARDED when it had run 38 checks with its table emptied -- the verdict
    said the opposite of what the tool printed.
    """
    if r.returncode != 0:
        # A non-zero exit is the tool refusing zero only if the tool reached its
        # own verdict.  A traceback is not a verdict: it says the probe broke
        # the file, so the run carries no information about the guard.  Measured
        # 2026-12-05: `aot_cover.test.py` and `check_inimbc_writer_half.py` both
        # died -- `NameError` and `IndentationError` -- and the census counted
        # both as GUARDED.  A guard that is really a crash is the same lie as
        # reading zero cases as a pass, and it is counted separately.
        if _CRASH.search(out):
            return "BROKEN"
        return "GUARDED"
    ran = _ran(out)
    if ran is not None and ran > 0:
        return "NOT-REACHABLE"
    return "UNGUARDED"


def _function_body(lines: list[str], name: str) -> str | None:
    """The indented body of `def name(...)`, or None when there is no such def.

    A `def` line's body is every following line deeper than it, up to the next
    line at the same indent -- the standard Python rule, and enough here,
    because the census only needs to know which code belongs to which function.
    """
    for i, line in enumerate(lines):
        if re.match(r"^def\s+%s\s*\(" % re.escape(name), line):
            indent = len(line) - len(line.lstrip())
            body = []
            for j in range(i + 1, len(lines)):
                l = lines[j]
                if l.strip() and len(l) - len(l.lstrip()) <= indent:
                    break
                body.append(l)
            return "\n".join(body)
    return None


def _module_assignments(lines: list[str], names: set[str]) -> str:
    """The top-level assignments whose target names appear in `names`.

    A self-test reads a module-level table (`SELF_TESTS` in
    `check_md_fences.py`, measured 2026-12-03) as readily as a local one, so
    the region is the self-test's own body plus the module-level statements it
    names.  A table the self-test never names -- `cells` in `main()` of
    `check_line_refs.py` -- stays out, and is not the self-test's table.
    """
    out: list[str] = []
    i = 0
    while i < len(lines):
        m = re.match(r"^([A-Za-z_]\w*)\s*(:[^=]*)?=", lines[i])
        if m and m.group(1) in names:
            depth = (lines[i].count("[") + lines[i].count("(") + lines[i].count("{")
                     - lines[i].count("]") - lines[i].count(")") - lines[i].count("}"))
            j = i + 1
            while depth > 0 and j < len(lines):
                depth += (lines[j].count("[") + lines[j].count("(") + lines[j].count("{")
                          - lines[j].count("]") - lines[j].count(")") - lines[j].count("}"))
                j += 1
            out.append("\n".join(lines[i:j]))
            i = j
            continue
        i += 1
    return "\n".join(out)


def self_check_region(src: str, flag: str) -> str | None:
    """The self-test's own code: the function the flag dispatches to, plus the
    module-level statements it names, or None when it cannot be located.

    The census asks whether a tool's *self-test* catches its own zero, and a
    table in the file is the self-test's case table only if it belongs to the
    self-test.  Measured 2026-12-03: `check_line_refs.py` has a
    `cells: list[dict] = []` table in `main()`'s reporting path -- not in
    `self_check()`, and never named by it -- and once `cells` became a table
    root the census emptied that reporting table, the self-test ran its six
    checks regardless, and the census reported NOT-REACHABLE: a verdict about
    a run the self-test never made, and one that replaced the GUARDED the
    counter branch would have produced.

    Two shapes are handled.  A direct dispatch (`if "<flag>" in ...: <call>()`)
    names the function to look at.  An `add_argument("<flag>")` parses it into
    an argument, and the self-test is then `self_check`/`self_test` if the file
    has one, else `main`.  None means the region could not be located, and the
    probe falls back to the whole file.  The COUNTERS stay whole-file
    regardless: they are frozen, not emptied, and a counter the self-test does
    not count from is a no-op the frozen-count check already reports.
    """
    lines = src.splitlines()
    body: str | None = None
    # An EMPTY flag means the tool's self-check is not reached by a flag, so
    # the flag-shaped branches below must not run at all.  Measured
    # 2026-12-03 (§10.307): `"" in line` is true for every line, so the
    # `add_argument` branch matched `tools/dec_mirror_behavior_probe.py`'s
    # FIRST argument -- `--bin`, which has nothing to do with the self-check
    # -- and fell through to `main`, making the region the measurement path
    # and the census emptied the corpus table `CASES` instead of asking the
    # self-check anything.
    if flag:
        for i, line in enumerate(lines):
            if flag in line and (
                    "in args" in line or "in argv" in line or "in sys.argv" in line):
                # Every call in the few lines after the dispatch is a
                # candidate; the first one that names a function in this file
                # is the one the flag reaches.  Measured 2026-12-03:
                # `sys.exit(self_check())` matches `exit` first, and
                # `_function_body` returns None for it, so a single-candidate
                # scan would conclude the region cannot be located and fall
                # back to the whole file.
                for j in range(i, min(len(lines), i + 5)):
                    for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", lines[j]):
                        if m.group(1) in ("sys", "os", "subprocess", "argparse"):
                            continue
                        candidate = _function_body(lines, m.group(1))
                        if candidate:
                            body = candidate
                            break
                    if body:
                        break
                break
    if body is None and flag:
        for i, line in enumerate(lines):
            if "add_argument" in line and flag in line:
                # Match by SUBSTRING, not equality: the tree dispatches
                # `--self-check-refusals` to `self_check_refusals` (measured
                # 2026-12-03), and an exact-name scan would miss it and fall
                # through to `main`, whose body is not the self-test.  But
                # exact names come FIRST: `self_test_verdict_audit.py` has
                # both `selftest()` and a helper `_self_test_body_end()`, and
                # a purely substring scan picks the helper, whose body is not
                # the self-test, and reports NO-TABLE about a tool that has
                # a table.  Measured 2026-12-03.
                defs = re.findall(r"^def\s+([A-Za-z_]\w*)\s*\(", src, re.M)
                ranked = [d for d in defs if d in ("self_check", "self_test",
                                                   "selftest")]
                ranked += [d for d in defs
                           if d not in ranked
                           and any(k in d for k in ("self_check", "self_test",
                                                    "selftest"))]
                for defn in ranked:
                    body = _function_body(lines, defn)
                    if body:
                        break
                if body is None:
                    body = _function_body(lines, "main")
                break
    if body is None:
        # A tool whose self-check needs NO flag: it defines a function whose
        # name says it is a self-check and calls it from `main()`.  Measured
        # 2026-12-03 (§10.307): `tools/dec_mirror_behavior_probe.py` defines
        # `mutation_selfcheck()` and calls it from `main()`.  Falling through
        # to `main` would have made the region the MEASUREMENT path -- the
        # corpus table `CASES`, which the self-check never reads -- and the
        # census would have emptied the wrong table and reported the tool
        # UNGUARDED for a run it never made.  So the self-check function
        # itself is the region.
        for m in re.finditer(r"^def\s+(\w*(?:self|mutation)\w*)\s*\(", src, re.M):
            candidate = _function_body(lines, m.group(1))
            if candidate:
                body = candidate
                break
    if body is None:
        return None
    names = set(re.findall(r"[A-Za-z_]\w*", body))
    return body + "\n" + _module_assignments(lines, names)


def probe(path: Path, frozen_timeout: int = 120) -> dict:
    # The frozen-counter copy gets its own timeout.  One of the self-test's
    # controls deliberately freezes a counter that sits inside a loop, so that
    # copy never finishes; the self-test passes a short timeout there rather
    # than waiting the production default.
    src = path.read_text(encoding="utf-8")
    # The flag the tool's self-check is reached by.  A tool whose self-check
    # needs no flag -- it defines the function and calls it on every run --
    # is asked with no flag at all: handing it one it does not define would
    # have its argument parser refuse, and the census would have measured
    # that refusal instead of the zero guard.  The synthetic tools the
    # self-test below writes carry no flag either, and they ignore their
    # arguments anyway.
    flag = self_test_flag(src)
    # A copy that imports a sibling needs the tools directory importable.  With
    # the copy beside the original, the script's own directory is sys.path[0]
    # and this is already true; putting it on PYTHONPATH as well keeps it true
    # independently of where the copy is placed, so the probe measures the zero
    # guard rather than an import that failed -- a non-zero exit from a
    # ModuleNotFoundError would read as GUARDED, a verdict it did not earn.
    env = dict(os.environ)
    env["PYTHONPATH"] = str(TOOLS) + os.pathsep + env.get("PYTHONPATH", "")

    # The verdict is earned only if the tool's self-test PASSES when run
    # normally.  A frozen counter that exits non-zero could be failing for a
    # reason that has nothing to do with the freeze -- measured 2026-12-02:
    # the copy used to sit in a subdirectory of tools/, so a tool resolving its
    # repo root from `__file__` found no build and exited non-zero, and this
    # census called that GUARDED.  So run the copy unfrozen first, and refuse to
    # verdict a tool that does not pass its own self-test.
    try:
        healthy = run_copy(src, path, flag, env, timeout=600 if os.name == "nt" else 180)
    except subprocess.TimeoutExpired:
        return {"tool": path.name, "outcome": "NOT-MEASURED",
                "detail": "the unfrozen copy did not finish; the probe hung"}
    if healthy.returncode != 0:
        return {
            "tool": path.name,
            "outcome": "NOT-MEASURED",
            "detail": (healthy.stdout + healthy.stderr).strip().splitlines()[-1][:110]
                      if (healthy.stdout or healthy.stderr) else "",
        }
    # The table the census empties is the *self-test's* table, so look for it
    # where the flag reaches rather than anywhere in the file -- see
    # self_check_region for the defect this corrects.  The COUNTERS stay
    # whole-file: they are frozen, not emptied, and a counter the self-test
    # does not count from is a no-op the frozen-count check already reports as
    # NO-TABLE.  Measured 2026-12-03: scoping the counters to the dispatched
    # function dropped four genuinely GUARDED tools to NO-TABLE, because their
    # assertion counter sits outside that function.
    located_region = self_check_region(src, flag)
    located = located_region is not None
    region = located_region if located else src
    # The table that matters is the one the self-test ITERATES over.  Collect
    # every `for ... in X:` target, and prefer a table whose name it is.
    iterated = set(re.findall(r"^\s*for\s+[\w, ]+\s+in\s+(\w+)\s*:", region, re.M))
    found = [f for f in CASE_LIST.findall(region) if f[1] in iterated]
    if not found:
        found = CASE_LIST.findall(region)
    # The name is not pinned to `cases`: the tree names its list `checks`
    # (`check_reconciliation.py`, measured 2026-12-03), and the appends branch
    # used to recognise only `cases.append`, so a suite that builds its list
    # by appending under a different name was reported NO-TABLE -- the same
    # verdict, about a tool that has a table.
    appends = re.findall(
        r"^\s*(?:cases|tests|suites|checks|selftest\w*)\.append\(.*?\)\s*$",
        region, re.M)
    if found or appends:
        # A table the census can empty.  Empty it.  EVERY table, not just the
        # first: a suite with two tables and one emptied still runs checks, and
        # the guard is on "no cases ran", not on "one table is empty".
        empty = src
        for indent, name, annotation, body in reversed(found):
            empty = empty.replace(
                f"{indent}{name}{annotation} = [{body}{indent}]",
                f"{indent}{name}{annotation} = []", 1
            )
        # A table may be grown after it is declared (`cells += dormant_cells`,
        # measured 2026-12-03 in `aot_mir_surface.py`).  Emptying the literal
        # alone leaves the growth to refill it, so a line that extends an
        # emptied table is removed too -- otherwise the probe empties the
        # table and the table fills itself back up, and the verdict describes
        # a run it did not make.
        for _indent, name, _annotation, _body in found:
            empty = re.sub(r"^[ \t]*" + re.escape(name) + r" \+= .*$", "",
                           empty, flags=re.M)
        # The list is built by appending, so emptying it means removing the
        # appends; the list literal is already empty.
        for line in appends:
            # Removing the append can leave a block with no statement in it
            # (`if os.path.isfile(good):` whose only body was the append) and
            # the syntax error that follows is the probe's edit, not the tool's
            # verdict -- measured 2026-12-05, `check_inimbc_writer_half.py`,
            # whose emptied run died on `IndentationError: expected an indented
            # block after 'else' statement`, and the census called that GUARDED.
            # A `pass` at the append's own indent keeps the file runnable, so
            # the question stays "does this suite refuse zero" instead of
            # becoming "does this file still parse".
            indent = line[: len(line) - len(line.lstrip())]
            empty = empty.replace(line + "\n", indent + "pass\n", 1)
        r = run_copy(empty, path, flag, env)
        out = (r.stdout or "") + (r.stderr or "")
        # The emptied table has to be the one the self-test counts from.  If
        # the emptied run reports the same count the healthy run did, the table
        # the census emptied is not the self-test's: the probe changed nothing,
        # and a NOT-REACHABLE verdict would assert "a case sits outside the
        # table" about a run the self-test never made.  Measured 2026-12-03:
        # `check_line_refs.py` has a `cells` table in `main()`'s reporting
        # path that the census emptied, and the self-test ran its six checks
        # regardless.  Fall through to the counter branch: the self-test may
        # still count from an explicit counter, and that is the zero it must
        # catch.
        healthy_out = (healthy.stdout or "") + (healthy.stderr or "")
        emptied_ran, healthy_ran = _ran(out), _ran(healthy_out)
        if not (emptied_ran is not None and emptied_ran == healthy_ran
                and emptied_ran > 0):
            # A tool may keep a case outside its table.  Then emptying the
            # table still runs that case, and exit 0 is correct -- so the
            # question is not only the exit code: it is whether the tool RAN
            # anything.  Its own verdict line says, and a run count above zero
            # with a green verdict is a suite whose zero cannot be reached,
            # which is a different (weaker) guarantee and is named as such
            # rather than counted as unguarded.
            return {
                "tool": path.name,
                "outcome": _verdict(r, out),
                "detail": out.strip().splitlines()[-1][:110] if out else "",
            }
        # The emptied table did not change the count.  If the region was
        # located, every table the census found is the self-test's, so the
        # count simply does not come from it: NOT-REACHABLE, the honest
        # name for "the self-test's zero cannot be reached through its table".
        # If the region was NOT located, the census fell back to the whole
        # file and may have emptied a table belonging to the main flow --
        # touching nothing the self-test reads.  Then no verdict about the
        # self-test is earned, and the probe falls through to the counter
        # branch, which is the whole-file search for the self-test's counting.
        if not located:
            # fall through
            pass
        else:
            return {
                "tool": path.name,
                "outcome": "NOT-REACHABLE",
                "detail": "the emptied table did not change the count "
                          "(%d -> %d); the count does not come from it"
                          % (healthy_ran, emptied_ran),
            }
    # A self-test that counts with an explicit counter has no table to empty
    # -- the zero it must catch is "no assertion ran", not "an empty table".
    # So the probe empties the OTHER way: it stops the counter from moving.
    # `ran += 1` becomes `ran += 0`, which is exactly what a self-test whose
    # assertions were all skipped looks like from the outside.
    # Only the ASSERTION counter, not every `+= 1` in the file: a loop index
    # is also a `+= 1`, and freezing one makes the loop run forever.
    # Measured: tools/check_preset_tables.py has both, and freezing its
    # `index` hangs the probe rather than testing it.  The left-hand side may
    # be an index expression (`checks[0] += 1`, measured 2026-12-03 in
    # `aot_mir_cover.test.py`), and the name is read from it so the freeze
    # rewrites the same expression the regex matched -- otherwise the counter
    # is found and the rewrite misses it, and the tool is reported NO-TABLE
    # for a counter the census did find.
    counters = [(i, n) for i, n in re.findall(
        r"^(\s*)(\w+(?:\[[^\]]*\])*) \+= 1\s*$", src, re.M)
        if n.lower().split("[")[0] not in ("index", "i", "j", "k", "n",
                                           "idx", "count", "depth", "pos")]
    if located:
        # Freeze only the counters the SELF-CHECK NAMES.  A counter in the
        # file that the self-check never mentions belongs to the main flow,
        # and freezing it measures the main flow rather than the self-check.
        # Measured 2026-12-03 (§10.307): `dec_mirror_behavior_probe.py`
        # counts the ROUTES it ran in `total`/`red` and its self-check
        # `mutation_selfcheck()` names neither, so the census froze the route
        # counters, the run reported `cases=0 red=0 green=0`, and the tool was
        # called UNGUARDED -- a verdict about a run of the measurement path,
        # asked of a self-check that had run its four assertions.
        #
        # The freeze still rewrites the increment wherever it is: a counter
        # named by the self-check may still be incremented outside it.
        # Measured 2026-12-03 (§10.306): `check_md_fences.py` names
        # `swallowed` inside its self-check and increments it outside, so
        # scoping the SEARCH to the region dropped four genuinely GUARDED
        # tools to NO-TABLE.  The name comes from the region; the location
        # comes from the file.
        named = []
        for indent, name in counters:
            base = re.escape(name.lower().split("[")[0])
            if re.search(r"\b%s\b" % base, region, re.I):
                named.append((indent, name))
        counters = named
    if not counters:
        # Two different reasons reach this verdict, and they are different
        # facts: a self-check with no table and no counter at all, and a
        # self-check whose counters belong to the main flow rather than to
        # it.  Measured 2026-12-03 (§10.307):
        # `dec_mirror_behavior_probe.py` counts the ROUTES it ran in
        # `total`/`red`, and its self-check `mutation_selfcheck()` names
        # neither, so the census froze the route counters, the run reported
        # `cases=0 red=0 green=0`, and the tool was called UNGUARDED -- a
        # verdict about a run of the measurement path, asked of a self-check
        # that had run its four assertions.
        detail = ("the self-check names no counter the census could freeze, "
                  "and has no case table to empty" if located else
                  "--self-test has no case table to empty")
        return {"tool": path.name, "outcome": "NO-TABLE", "detail": detail}
    frozen = src
    for indent, name in counters:
        frozen = frozen.replace(f"{indent}{name} += 1",
                                f"{indent}{name} += 0", 1)
    try:
        r = run_copy(frozen, path, flag, env, timeout=frozen_timeout)
    except subprocess.TimeoutExpired:
        return {"tool": path.name, "outcome": "TIMEOUT",
                "detail": "the frozen-counter copy did not finish; "
                          "the probe hung, not the tool"}
    out = (r.stdout or "") + (r.stderr or "")
    # The freeze has to be the thing that made the count drop.  If the
    # frozen run reports the same count the healthy run did, the counters
    # the census froze are not the source of that count: the probe changed
    # nothing, and NOT-REACHABLE would assert "a case sits outside the
    # table" about a tool that has no table at all.  Measured 2026-12-03:
    # `aot_mir_cover.test.py` and `mir_express.test.py` count from a
    # subprocess's output and from declared ops, so freezing every
    # counter left their counts untouched and the census reported a
    # verdict about a run it did not make.
    healthy_out = (healthy.stdout or "") + (healthy.stderr or "")
    frozen_ran, healthy_ran = _ran(out), _ran(healthy_out)
    if frozen_ran is not None and frozen_ran == healthy_ran and frozen_ran > 0:
        return {
            "tool": path.name,
            "outcome": "NO-TABLE",
            "detail": "freezing every counter changed nothing; the count "
                      "is not a counter the probe froze",
        }
    return {
        "tool": path.name,
        "outcome": _verdict(r, out),
        "detail": out.strip().splitlines()[-1][:110] if out else "",
    }


def selftest() -> int:
    """A tool that passes on an empty table must be reported, and one that
    fails must not be.

    The whole checker rests on "run the tool's --self-test with its table
    emptied and look at the exit code".  A checker of checkers that has only
    ever been seen green is one nobody has watched work, so these synthetic
    tools are the controls: every verdict `probe` can return has a case --
    one ignores its empty table, one refuses it, and the rest name the
    verdicts a tool can reach by not having a table, by still reporting cases
    after its table is emptied, by hanging, or by failing unfrozen.
    """
    import textwrap
    cases = []
    # The synthetic tools are written to a private directory, NOT to TOOLS.
    # Measured 2026-12-02: writing them beside the real tools meant that, while
    # the self-test ran, every other checker that enumerates `tools/*.py` could
    # list `check_probe_a.py` and then fail to read it once the `finally` below
    # removed it -- the gate's ctest stage runs the suites in parallel, and two
    # of them (the self-test registration census and the python-asserts checker)
    # died on exactly that FileNotFoundError.  These tools are self-contained
    # and resolve no path from `__file__`, so they do not need to sit in TOOLS;
    # `probe` is called on each directly rather than through `candidates()`,
    # which would pick up the real tool set.
    tmpdir = Path(tempfile.mkdtemp(prefix="empty-suites-selftest-"))
    for name, body, want, kwargs in (
        ("check_probe_a.py", textwrap.dedent(
            """\
            cases = [
                (1, 2),
                (3, 4),
            ]
            if __name__ == '__main__':
                import sys
                fails = 0
                for a, b in cases:
                    if a >= b:
                        fails += 1
                sys.exit(0 if fails == 0 else 1)
            """), "UNGUARDED", {}),
        ("check_probe_b.py", textwrap.dedent(
            """\
            cases = [
                (1, 2),
                (3, 4),
            ]
            if __name__ == '__main__':
                import sys
                fails = 0
                for a, b in cases:
                    if a >= b:
                        fails += 1
                if not cases:
                    sys.exit(1)
                sys.exit(0 if fails == 0 else 1)
            """), "GUARDED", {}),
        # A self-test that counts with an explicit counter has NO table to
        # empty, so the old probe called it "NO-TABLE" and never measured it.
        # Six tools in this tree are shaped that way, and their zero guard
        # went untested until §10.293 froze the counter instead.
        ("check_probe_c.py", textwrap.dedent(
            """\
            def selftest():
                ran = 0
                ran += 1
                if ran == 0:
                    sys.exit(1)
                print('ok (%d checks)' % ran)
                sys.exit(0)
            if __name__ == '__main__':
                import sys
                selftest()
            """), "GUARDED", {}),
        ("check_probe_d.py", textwrap.dedent(
            """\
            def selftest():
                ran = 0
                ran += 1
                print('ok (%d checks)' % ran)
                sys.exit(0)
            if __name__ == '__main__':
                import sys
                selftest()
            """), "UNGUARDED", {}),
        # The unfrozen health check (§10.300) is a verdict too, so it needs a
        # case: a tool whose self-test fails for reasons that have nothing to
        # do with the freeze must be NOT-MEASURED, not GUARDED.  This one
        # carries a table and a zero guard, so without the health check it
        # would read GUARDED -- the check is what changes the verdict.
        ("check_probe_e.py", textwrap.dedent(
            """\
            cases = [
                (1, 2),
                (3, 4),
            ]
            if __name__ == '__main__':
                import sys
                fails = 1
                for a, b in cases:
                    if a >= b:
                        fails += 1
                if not cases:
                    sys.exit(1)
                sys.exit(0 if fails == 0 else 1)
            """), "NOT-MEASURED", {}),
        # The remaining verdicts of this probe had no control: the census can
        # report NO-TABLE, NOT-REACHABLE and TIMEOUT, and none of the cases
        # above reaches them.  A tool with no table and no counter is
        # NO-TABLE.  A tool whose table can be emptied but which still reports
        # cases ran is NOT-REACHABLE.  And a tool whose frozen counter stops a
        # loop is TIMEOUT -- "the probe hung, not the tool", the case the
        # counter-name filter above exists to prevent.
        ("check_probe_f.py", textwrap.dedent(
            """\
            if __name__ == '__main__':
                import sys
                sys.exit(0)
            """), "NO-TABLE", {}),
        ("check_probe_g.py", textwrap.dedent(
            """\
            def self_check():
                cases = [
                    (1, 2),
                    (3, 4),
                ]
                fails = 0
                for a, b in cases:
                    if a >= b:
                        fails += 1
                print('cases=9')
                return 0 if fails == 0 else 1

            if __name__ == '__main__':
                import sys
                if "--self-test" in sys.argv:
                    sys.exit(self_check())
            """), "NOT-REACHABLE", {}),
        ("check_probe_h.py", textwrap.dedent(
            """\
            def selftest():
                ran = 0
                while ran < 3:
                    ran += 1
                print('ok (%d checks)' % ran)
                sys.exit(0)
            if __name__ == '__main__':
                import sys
                selftest()
            """), "TIMEOUT", {"frozen_timeout": 3}),
        # One more, for the verdict the counter-freeze branch can reach when
        # the freeze does not reach the count: a tool that HAS a counter but
        # whose printed count does not come from it.  Freezing every counter
        # leaves the count where it was, and the census must report NO-TABLE
        # rather than NOT-REACHABLE -- the latter asserts "a case sits outside
        # the table", and this tool has no table at all.  Measured 2026-12-03:
        # `aot_mir_cover.test.py` and `mir_express.test.py` count from a
        # subprocess's output and from declared ops, so the census's freeze
        # changed nothing and it reported a verdict about a run it did not
        # make.
        ("check_probe_i.py", textwrap.dedent(
            """\
            def selftest():
                ran = 0
                ran += 1
                print('PROBE-I-SELFTEST|checks=7|verdict=PASS')
                sys.exit(0)
            if __name__ == '__main__':
                import sys
                selftest()
            """), "NO-TABLE", {}),
        # The two shapes the table regex conflated until 2026-12-05.  A counter
        # declared as a one-element list closes on its own line, so the pattern
        # that closes a table at `^\1]` kept scanning to the next such line --
        # the closing bracket of a table thirty lines later -- and "emptying the
        # table" replaced everything in between.  The file no longer ran, and
        # the census read the non-zero exit as GUARDED.
        #
        # J puts the same-line `checks = [0]` ABOVE the table it must not
        # swallow, and gives the tool a real guard.  GUARDED is only reachable
        # if the emptied file still runs; the conflated regex yields BROKEN.
        ("check_probe_j.py", textwrap.dedent(
            """\
            import sys

            def self_check():
                checks = [0]
                cases = [
                    (1, 2),
                    (3, 4),
                ]
                for a, b in cases:
                    checks[0] += 1
                if checks[0] == 0:
                    print('probe-j self-check: FAIL -- no check ran', file=sys.stderr)
                    return 1
                print('probe-j self-check: ok (%d checks)' % checks[0])
                return 0

            if __name__ == '__main__':
                if '--self-test' in sys.argv[1:]:
                    sys.exit(self_check())
            """), "GUARDED", {}),
        # K ends on a Python error when emptied: it divides by the number of
        # cases, so zero cases is a ZeroDivisionError, not a refusal.  A crash
        # is not evidence of a zero guard, and the census has to say so instead
        # of counting the non-zero exit.
        ("check_probe_k.py", textwrap.dedent(
            """\
            import sys

            def self_check():
                cases = [
                    ('a', 1),
                    ('b', 2),
                ]
                mean = sum(v for _, v in cases) / len(cases)
                print('probe-k self-check: ok (%d checks, mean %s)'
                      % (len(cases), mean))
                return 0

            if __name__ == '__main__':
                if '--self-test' in sys.argv[1:]:
                    sys.exit(self_check())
            """), "BROKEN", {}),
    ):
        path = tmpdir / name
        try:
            path.write_text(body, encoding="utf-8")
            got = probe(path, **kwargs)["outcome"]
        finally:
            path.unlink(missing_ok=True)
        ok = got == want
        cases.append(ok)
        print(f"  {'ok  ' if ok else 'FAIL'} {name}: want {want}, got {got}")
    shutil.rmtree(tmpdir, ignore_errors=True)
    if not all(cases):
        print(f"check_empty_suites --self-test: {cases.count(False)} case(s) "
              "differed")
        return 1
    print(f"check_empty_suites --self-test: ok ({len(cases)} cases)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    if not TOOLS.is_dir():
        print(
            f"check_empty_suites: ENVIRONMENT -- {TOOLS} is not a directory; "
            "the tool set is the input, so nothing was measured",
            file=sys.stderr,
        )
        return 4

    results = [probe(p) for p in candidates()]
    if args.report:
        for x in results:
            print(f"EMPTY-SUITE|{x['outcome']}|{x['tool']}|{x['detail']}")
    unguarded = [x for x in results if x["outcome"] == "UNGUARDED"]
    unreachable = [x for x in results if x["outcome"] == "NOT-REACHABLE"]
    no_table = [x for x in results if x["outcome"] == "NO-TABLE"]
    unmeasured = [x for x in results if x["outcome"] == "NOT-MEASURED"]
    broken = [x for x in results if x["outcome"] == "BROKEN"]
    print(
        f"check_empty_suites: {len(results)} suite(s) with a self-test flag; "
        f"{len(results) - len(unguarded) - len(no_table) - len(unreachable) - len(unmeasured) - len(broken)} "
        f"guarded, {len(unreachable)} with a case outside its table (zero not "
        f"reachable), {len(no_table)} without a case table, "
        f"{len(unmeasured)} not measured, {len(broken)} whose emptied run "
        f"crashed so the guard was never exercised, {len(unguarded)} unguarded"
    )
    for name, why in sorted(UNMEASURED_FROM_A_COPY.items()):
        print(f"check_empty_suites: {name} not measured from a copy -- {why}")
    if broken:
        print(
            "check_empty_suites: "
            + ", ".join(x["tool"] for x in broken)
            + " ended on a Python error with the case table emptied, so the run "
            "says nothing about their zero guard: that is the probe's edit, not "
            "the tool's verdict.  Counting them as guarded is the same lie as "
            "reading zero cases as a pass, so they are named here instead and "
            "their guard stays unproven until the emptied run reaches the "
            "tool's own verdict line",
            file=sys.stderr,
        )
        return 1
    if unmeasured:
        print(
            "check_empty_suites: "
            + ", ".join(x["tool"] for x in unmeasured)
            + " did not pass their own self-test, so their frozen run's exit "
            "code cannot be attributed to the zero guard",
            file=sys.stderr,
        )
        return 1
    if unguarded:
        print(
            "check_empty_suites: "
            + ", ".join(x["tool"] for x in unguarded)
            + " exited 0 with an empty case table -- a suite that runs no "
            "cases reports success by arithmetic alone",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
