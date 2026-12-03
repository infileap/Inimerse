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
    r"[Ss][Ee][Ll][Ff][Tt][Ee][Ss][Tt])\w*)((?:\s*:\s*[^=\n]*?)?)\s*=\s*\[(.*?)^\1\]",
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


SELF_TEST_FLAG_TOKEN = re.compile(
    r"(?<![\w-])--self(?:[-_]test|[-_]check)(?:-\w+)?")


def self_test_flag(src: str) -> str:
    """The flag this tool's self-check is reached by, or "" if it has none.

    The tree spells it three ways -- `--self-test`, `--selftest` and
    `--self-check` -- and the census has to pass the one the tool actually
    accepts.  A tool asked with the other spelling refuses it as an unknown
    argument, exits non-zero, and would look NOT-MEASURED for the wrong reason:
    the probe would have measured its argument parser instead of its zero
    guard.  Prefer the majority spelling, so a docstring that merely mentions
    another one does not mis-aim the probe at a tool whose dispatch uses the
    first.  Measured 2026-12-02: 17 tools (the `.test.py` suites and the
    compiler-side checks) carry only `--self-check`, and the census's
    two-spelling rule never asked any of them the question it answers -- so
    their "0 unguarded" was a green over a population it did not measure.

    The match is a **complete token**, not a prefix.  Two flags in this tree
    are longer than the spelling they contain -- `--self-check-refusals`
    (`check_inimbc_writer_half.py`) and `--self-check-pins`
    (`z3bounds_selfcheck_pins.py`) -- and a prefix match read both as
    `--self-check`, so the probe passed a flag the tool never defines.  A tool
    whose only flag is a longer one is still measured, through the token
    pattern.
    """
    for flag in ("--self-test", "--selftest", "--self-check"):
        if re.search(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])", src):
            return flag
    match = SELF_TEST_FLAG_TOKEN.search(src)
    return match.group(0) if match else ""


def tracked_names() -> set[str]:
    """The `tools/` paths git tracks, as repo-relative names.

    The census measures the tree, not the working directory.  Measured
    2026-12-02: three untracked dotfiles left behind by another session
    (`.new283.py`, `.old283.py`, `.probe283scan.py`) matched `tools/*.py` and
    were reported UNGUARDED -- a verdict about files the repository does not
    contain, and a green that the committed tree never had to earn.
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

    Excluded: this file, and the tools in `UNMEASURED_FROM_A_COPY`.  This file
    is a checker with a --self-test, so a census that included it would probe
    it, which runs its self-test, which writes synthetic tools and probes
    those -- measured: that produced `tools/tools/check_probe_a.py` and a
    FileNotFoundError.  A checker cannot census itself, and that is a property
    of the shape rather than a name.  The others cannot be measured from a
    copy at all, for the reason their entry states.
    """
    tracked = tracked_names()
    return sorted(
        p for p in TOOLS.glob("*.py")
        if p.resolve() != SELF
        and not p.name.startswith(".")
        and p.name not in UNMEASURED_FROM_A_COPY
        and f"tools/{p.name}" in tracked
        and self_test_flag(p.read_text(encoding="utf-8", errors="replace"))
    )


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
        return subprocess.run(
            [sys.executable, name, flag],
            capture_output=True, text=True, cwd=str(REPO_ROOT), env=env,
            timeout=timeout,
        )
    finally:
        os.unlink(name)


def _verdict(r: subprocess.CompletedProcess, out: str) -> str:
    """GUARDED / NOT-REACHABLE / UNGUARDED for a run of an emptied suite.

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
        return "GUARDED"
    m = re.search(r"(?:cases|checks)=(\d+)|(\d+) checks", out)
    ran = int(m.group(1) or m.group(2)) if m else None
    if ran is not None and ran > 0:
        return "NOT-REACHABLE"
    return "UNGUARDED"


def probe(path: Path, frozen_timeout: int = 120) -> dict:
    # The frozen-counter copy gets its own timeout.  One of the self-test's
    # controls deliberately freezes a counter that sits inside a loop, so that
    # copy never finishes; the self-test passes a short timeout there rather
    # than waiting the production default.
    src = path.read_text(encoding="utf-8")
    # The flag the tool's self-check is reached by.  The synthetic tools the
    # self-test below writes carry no flag at all, so the default is the
    # majority spelling; they ignore their arguments either way.
    flag = self_test_flag(src) or "--self-test"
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
        healthy = run_copy(src, path, flag, env, timeout=180)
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
    # The table that matters is the one the self-test ITERATES over.  Collect
    # every `for ... in X:` target, and prefer a table whose name it is.
    iterated = set(re.findall(r"^\s*for\s+[\w, ]+\s+in\s+(\w+)\s*:", src, re.M))
    found = [f for f in CASE_LIST.findall(src) if f[1] in iterated]
    if not found:
        found = CASE_LIST.findall(src)
    # The name is not pinned to `cases`: the tree names its list `checks`
    # (`check_reconciliation.py`, measured 2026-12-03), and the appends branch
    # used to recognise only `cases.append`, so a suite that builds its list
    # by appending under a different name was reported NO-TABLE -- the same
    # verdict, about a tool that has a table.
    appends = re.findall(
        r"^\s*(?:cases|tests|suites|checks|selftest\w*)\.append\(.*?\)\s*$",
        src, re.M)
    if not found and not appends:
        # A self-test that counts with an explicit counter has no table to
        # empty -- the zero it must catch is "no assertion ran", not "an
        # empty table".  So the probe empties the OTHER way: it stops the
        # counter from moving.  `ran += 1` becomes `ran += 0`, which is
        # exactly what a self-test whose assertions were all skipped looks
        # like from the outside.
        # Only the ASSERTION counter, not every `+= 1` in the file: a loop
        # index is also a `+= 1`, and freezing one makes the loop run
        # forever.  Measured: tools/check_preset_tables.py has both, and
        # freezing its `index` hangs the probe rather than testing it.
        counters = [(i, n) for i, n in re.findall(r"^(\s*)(\w+) \+= 1\s*$",
                                                 src, re.M)
                    if n.lower() not in ("index", "i", "j", "k", "n",
                                         "idx", "count", "depth", "pos")]
        if not counters:
            return {"tool": path.name, "outcome": "NO-TABLE",
                    "detail": "--self-test has no case table to empty"}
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
        return {
            "tool": path.name,
            "outcome": _verdict(r, (r.stdout or "") + (r.stderr or "")),
            "detail": (r.stdout + r.stderr).strip().splitlines()[-1][:110]
                      if (r.stdout or r.stderr) else "",
        }
    if not found and appends:
        # The list is built by appending, so emptying it means removing the
        # appends; the list literal is already empty.
        empty = src
        for line in appends:
            empty = empty.replace(line + "\n", "", 1)
        r = run_copy(empty, path, flag, env)
        return {
            "tool": path.name,
            "outcome": _verdict(r, (r.stdout or "") + (r.stderr or "")),
            "detail": (r.stdout + r.stderr).strip().splitlines()[-1][:110]
                      if (r.stdout or r.stderr) else "",
        }
    # EVERY table, not just the first: a suite with two tables and one emptied
    # still runs checks, and the guard is on "no cases ran", not on "one table
    # is empty".
    empty = src
    for indent, name, annotation, body in reversed(found):
        empty = empty.replace(
            f"{indent}{name}{annotation} = [{body}{indent}]",
            f"{indent}{name}{annotation} = []", 1
        )
    # A table may be grown after it is declared (`cells += dormant_cells`,
    # measured 2026-12-03 in `aot_mir_surface.py`).  Emptying the literal alone
    # leaves the growth to refill it, so a line that extends an emptied table
    # is removed too -- otherwise the probe empties the table and the table
    # fills itself back up, and the verdict describes a run it did not make.
    for _indent, name, _annotation, _body in found:
        empty = re.sub(r"^[ \t]*" + re.escape(name) + r" \+= .*$", "",
                       empty, flags=re.M)
    r = run_copy(empty, path, flag, env)
    # A tool may keep a case outside its table.  Then emptying the table still
    # runs that case, and exit 0 is correct -- so the question is not only the
    # exit code: it is whether the tool RAN anything.  Its own verdict line
    # says, and a run count above zero with a green verdict is a suite whose
    # zero cannot be reached, which is a different (weaker) guarantee and is
    # named as such rather than counted as unguarded.
    out = (r.stdout or "") + (r.stderr or "")
    outcome = _verdict(r, out)
    return {
        "tool": path.name,
        "outcome": outcome,
        "detail": (r.stdout + r.stderr).strip().splitlines()[-1][:110]
                  if (r.stdout or r.stderr) else "",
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
                print('cases=9')
                sys.exit(0 if fails == 0 else 1)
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
    print(
        f"check_empty_suites: {len(results)} suite(s) with a self-test flag; "
        f"{len(results) - len(unguarded) - len(no_table) - len(unreachable) - len(unmeasured)} "
        f"guarded, {len(unreachable)} with a case outside its table (zero not "
        f"reachable), {len(no_table)} without a case table, "
        f"{len(unmeasured)} not measured, {len(unguarded)} unguarded"
    )
    for name, why in sorted(UNMEASURED_FROM_A_COPY.items()):
        print(f"check_empty_suites: {name} not measured from a copy -- {why}")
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
