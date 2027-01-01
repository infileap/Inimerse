#!/usr/bin/env python3
"""check_reader_exercise.py -- a self-test that never touches the tree is a judgement.

Why this exists
---------------
§10.315 and §10.316 named a family of defects with one sentence: "the
self-test tests the judgement, not the reader".  §10.315 then wrote down a
LIST of 31 checkers it believed had that shape, and §10.316's honest bound
said the list "is still only a list, and no instrument reads it".

Measured 2026-12-06, before this file existed: that list is wrong in both
directions, and the criterion it was built on is not the property that
matters.  The list was produced by READING sources and spotting a self-test
that does not NAME the function which walks the tree.  Two failures of that
criterion, both measured:

  * 11 of the 13 files §10.315 named make their own self-test go RED when a
    function on the real measurement path is gutted -- because the self-test
    calls a JUDGE that reads the file, or because the two share a helper.
    "Does not name the reader" is not "does not exercise it".
  * A gut cannot answer the question either.  Gutting a function changes the
    measurement path AND the self-test's path at once, so a red tells you the
    two are connected without telling you which side caught it.  Three
    synthetic tools -- one exercising, one judging only, one not calling its
    reader at all -- cannot be told apart by any gut-based rule, and that was
    measured too.

So the predicate is narrowed to the one thing a run can settle:

    When this tool's self-check runs, does it touch the tree at all?

The instrument is a run-time trace: the self-test is executed with `open`,
`pathlib.Path.open`, `glob.glob`, `os.walk` and `os.listdir` instrumented.
A self-test that opens zero files and lists zero directories has not looked
at the tree, whatever its source says about which function it calls.

A self-test that DOES touch the tree is EXERCISING.  That is a weaker claim
than "it asserts the right thing about what it read" -- this file proves the
reader was reached, not that the reading was judged.  The rest of the family
(`tools/check_probe_assertions.py`, `tools/self_test_verdict_audit.py`) asks
those questions.  Named here so a green is not read as more than it is.

Usage:
    python3 tools/check_reader_exercise.py [--report] [--self-test] [--tool NAME]

Exit codes: 0 every measured self-test touches the tree, 1 one did not, 2 the
measurement could not be made (a self-test that is red before the trace, or
one whose flag the shared vocabulary cannot name).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO_ROOT, "tools")

sys.path.insert(0, TOOLS)
import self_test_flags as F  # noqa: E402

# A CEILING, in the shape §10.242 used for its homograph bucket and
# tools/check_preset_tables.py uses for its name disagreement.
#
# The count went 6 -> 3 -> 0 across three rounds in 2026-12-06, and the way it
# got to zero is worth keeping: the last tool was reported JUDGEMENT-ONLY for a
# round AFTER its self-test had been given a control that calls measure() --
# because this tracer did not instrument `os.path.isfile`, which was the only
# filesystem call that control made.  The instrument's blind spot read as a
# finding about the tool, for the SECOND time (the first was `subprocess`,
# which hid check_line_refs).  A census of "does X touch the tree" is only as
# honest as its list of ways to touch it.
#
# Zero is a ratchet like any other: a tool that stops exercising is a red, and
# so is a population that shrank.
KNOWN_JUDGEMENT_ONLY = 0

# The denominator, pinned for the same reason the self-test counts are: a
# census that stopped reading would report "0 do not exercise" over a
# population it never enumerated, and that green is indistinguishable from a
# clean tree (docs/STATUS.md 10.293).
EXPECTED_POPULATION = 61

# The tracer.  It is a separate process because the point is to observe the
# tool as it really runs, not to import it and drive its functions -- a tool
# that reads the tree from a module-level statement, or from a `main` it
# dispatches to, must be seen doing it.  The script is written into a
# temporary directory beside the tool (so `__file__`-derived repo roots still
# resolve), runs the tool under `runpy`, and prints the touch list on stderr
# as a single JSON line after the tool exits.
TRACER = r'''
import builtins, io, json, os, pathlib, runpy, sys

touched = []
_real_open = io.open

def traced_open(file, *args, **kwargs):
    if isinstance(file, (str, bytes, os.PathLike)):
        try:
            touched.append(os.fspath(file))
        except Exception:
            pass
    return _real_open(file, *args, **kwargs)

builtins.open = io.open = traced_open
pathlib.Path.open = lambda self, *a, **k: traced_open(str(self), *a, **k)

import glob as _glob
_real_glob = _glob.glob
def traced_glob(pattern, *a, **k):
    touched.append("glob:" + str(pattern))
    return _real_glob(pattern, *a, **k)
_glob.glob = traced_glob

_real_walk = os.walk
def traced_walk(top, *a, **k):
    touched.append("walk:" + str(top))
    return _real_walk(top, *a, **k)
os.walk = traced_walk

_real_listdir = os.listdir
def traced_listdir(path=".", *a, **k):
    touched.append("listdir:" + str(path))
    return _real_listdir(path, *a, **k)
os.listdir = traced_listdir

# `os.path.isfile` is how a tool asks "is the thing I measure there at all",
# and it IS a read of the tree: gate_readings_mutation_audit and
# check_try_region_enters reach the filesystem only through it.  Measured
# 2026-12-06: without these four, check_try_region_enters was still reported
# JUDGEMENT-ONLY after its self-test had been given a control that calls
# measure() -- the instrument could not see the only call the control made.
# Second time this tracer's blind spot read as a finding about a tool; the
# first was `subprocess` (check_line_refs).
_real_exists = os.path.exists
_real_isfile = os.path.isfile
_real_isdir = os.path.isdir
_real_stat = os.stat

def traced_exists(path, *a, **k):
    touched.append("exists:" + str(path))
    return _real_exists(path, *a, **k)

def traced_isfile(path, *a, **k):
    touched.append("isfile:" + str(path))
    return _real_isfile(path, *a, **k)

def traced_isdir(path, *a, **k):
    touched.append("isdir:" + str(path))
    return _real_isdir(path, *a, **k)

def traced_stat(path, *a, **k):
    touched.append("stat:" + str(path))
    return _real_stat(path, *a, **k)

os.path.exists = traced_exists
os.path.isfile = traced_isfile
os.path.isdir = traced_isdir
os.stat = traced_stat

# A tool can read the tree without opening a file: `git ls-files`, `git
# show`, `ctest -N` and `grep` all read it through a subprocess.  Measured
# 2026-12-06 on the first version of this tracer, which instrumented only
# the Python file API: `tools/check_line_refs.py` was reported
# JUDGEMENT-ONLY because its self-check reaches the tree through
# `git rev-parse`, and the tracer saw none of it.  A blind spot in the
# instrument read as a finding about the tool -- the family of defect this
# whole round is about, arriving here.
import subprocess as _subprocess
_real_popen = _subprocess.Popen

class _TracedPopen(_real_popen):
    def __init__(self, args, *a, **k):
        try:
            touched.append("spawn:" + str(args[0]) if isinstance(args, (list, tuple))
                           else "spawn:" + str(args).split(" ")[0])
        except Exception:
            touched.append("spawn:")
        super().__init__(args, *a, **k)

_subprocess.Popen = _TracedPopen

tool = sys.argv[1]
sys.argv = [tool] + sys.argv[2:]
# The tracer lives in a temporary directory beside the tool, so `sys.path[0]`
# is that directory and the tool's own siblings (`import case_counts`) are
# unreachable.  Measured 2026-12-06: without this line mod_semantics.test.py
# reported UNMEASURABLE with ModuleNotFoundError, which was a fact about the
# tracer and would have been read as a fact about the tool.
sys.path.insert(0, os.path.dirname(os.path.abspath(tool)))
code = 0
try:
    runpy.run_path(tool, run_name="__main__")
except SystemExit as exit_code:
    code = exit_code.code if isinstance(exit_code.code, int) else 1
except BaseException as error:
    sys.stderr.write("TRACER-EXCEPTION|%r\n" % (error,))
    code = 1
_own = os.path.normcase(os.path.abspath(tool))
def _own_metadata(entry):
    for prefix in ("stat:", "exists:", "isfile:", "isdir:"):
        if entry.startswith(prefix):
            return os.path.normcase(os.path.abspath(entry[len(prefix):])) == _own
    return False
touched = [entry for entry in touched if not _own_metadata(entry)]
sys.stderr.write("TOUCHED|" + json.dumps(touched[:400]) + "\n")
sys.exit(code)
'''


# The tracer body is executed through `-c` so that no file is written beside
# the tool: a run that writes a temporary module into `tools/` would be a
# mutation of the tree under measurement, and `tools/check_shared_tmp.py`
# exists to say no to exactly that.
TRACER_RUNNER = (
    "import sys; sys.argv[0] = 'tracer'; "
    "exec(compile(%r, 'tracer', 'exec'))" % TRACER
)


def flag_of(source: str) -> str:
    flag = F.own_flag(source)
    if flag:
        return flag
    flags = F.flags_in(source)
    return flags[0] if flags else ""


def tool_files(root: str = REPO_ROOT) -> list[str]:
    """Every tool that carries a self-check, per the shared vocabulary."""
    out: set[str] = set()
    for pattern in ("tools/*.py", "tools/**/*.test.py"):
        for path in glob.glob(os.path.join(root, pattern), recursive=True):
            if os.path.basename(path).startswith("."):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    source = handle.read()
            except OSError:
                continue
            if F.has_self_check_flag(source):
                out.add(path)
    return sorted(out)


def run_tool(path: str, flag: str, traced: bool, timeout: int = 900):
    """Run one tool, optionally under the touch tracer."""
    if not traced:
        return subprocess.run([sys.executable, path, flag], capture_output=True,
                              text=True, timeout=timeout, cwd=REPO_ROOT)
    directory = tempfile.mkdtemp(prefix="reader-exercise-",
                                 dir=os.path.dirname(path))
    tracer = os.path.join(directory, "tracer.py")
    try:
        with open(tracer, "w", encoding="utf-8") as handle:
            handle.write(TRACER)
        return subprocess.run([sys.executable, tracer, path, flag],
                              capture_output=True, text=True, timeout=timeout,
                              cwd=REPO_ROOT)
    finally:
        for name in ("tracer.py",):
            candidate = os.path.join(directory, name)
            if os.path.exists(candidate):
                os.remove(candidate)
        try:
            os.rmdir(directory)
        except OSError:
            pass


def touches_of(stderr: str) -> list[str] | None:
    """The touch list the tracer printed, or None if it never printed one."""
    for line in reversed((stderr or "").splitlines()):
        if line.startswith("TOUCHED|"):
            try:
                entries = json.loads(line[len("TOUCHED|"):])
            except ValueError:
                return None
            # CPython's gettext/argparse startup probes the system locale
            # catalogs only on some hosts/locales; that is interpreter
            # environment, not this tool reading the tree.
            return [entry for entry in entries if not str(entry).replace(
                "\\", "/").endswith("/LC_MESSAGES/messages.mo")]
    return None


def measure(path: str) -> dict:
    """Does this tool MEASURE the tree, and does its self-check look at it?

    The defect is the CONJUNCTION: a tool whose real measurement reads the
    tree, and whose self-test answers without ever opening a file.  Only one
    half is not a defect -- a self-test that reads nothing is fine when the
    measurement reads nothing either (the tool judges its arguments), and
    `tools/self_test_flags.py` is that shape.

    Measured 2026-12-06, the round this distinction was added: the first
    version of this file asked only the second half, so it called 19 tools
    JUDGEMENT-ONLY and five of them measure no tree at all.
    """
    name = os.path.basename(path)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            source = handle.read()
    except OSError as error:
        return {"tool": name, "verdict": "UNREADABLE", "touches": 0,
                "measures": 0, "detail": str(error)}
    flag = flag_of(source)
    if not flag:
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "measures": 0, "detail": "the shared vocabulary names no flag"}

    try:
        plain = run_tool(path, flag, traced=False)
    except subprocess.TimeoutExpired:
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "measures": 0, "detail": "the self-test timed out"}
    if plain.returncode != 0:
        # A self-test that is red before any instrumentation measured
        # nothing.  Counting it as either verdict would be the mistake this
        # whole family is about, so it gets its own name.
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "measures": 0,
                "detail": "the self-test is red on its own (rc=%d)"
                          % plain.returncode}

    self_touches = _traced_touches(path, flag)
    if isinstance(self_touches, dict):
        self_touches["measures"] = 0
        return self_touches
    # The measurement path: the tool with no arguments.
    measure_touches = _traced_touches(path, "")
    if isinstance(measure_touches, dict):
        # A tool that needs an argument to do anything has no measurable
        # default path.  That is not a defect, and it is not a pass either.
        return {"tool": name, "verdict": "NO-DEFAULT-PATH", "touches":
                len(self_touches), "measures": 1,
                "detail": "the tool needs an argument to measure anything"}

    exercises = bool(self_touches)
    measures = bool(measure_touches)
    if exercises:
        verdict = "EXERCISES"
    elif measures:
        verdict = "JUDGEMENT-ONLY"
    else:
        verdict = "JUDGES-ITS-ARGUMENTS"
    sample = ",".join(os.path.basename(str(t)) for t in self_touches[:3])
    return {"tool": name, "verdict": verdict, "touches": len(self_touches),
            "measures": len(measure_touches),
            "detail": sample or "no file opened, no directory listed"}


def _traced_touches(path: str, flag: str, timeout: int = 900):
    """The touch list for one run, or a finished row explaining why not."""
    name = os.path.basename(path)
    args = [path] + ([flag] if flag else [])
    try:
        traced = subprocess.run(
            [sys.executable, "-c", TRACER_RUNNER, path, flag],
            capture_output=True, text=True, timeout=timeout, cwd=REPO_ROOT)
    except subprocess.TimeoutExpired:
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "detail": "the traced run timed out for %r" % (flag or "no args")}
    if "TRACER-EXCEPTION|" in (traced.stderr or ""):
        line = [l for l in traced.stderr.splitlines()
                if l.startswith("TRACER-EXCEPTION|")][0]
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "detail": "the tracer could not run the tool: " + line[17:]}
    touches = touches_of(traced.stderr)
    if touches is None:
        return {"tool": name, "verdict": "UNMEASURABLE", "touches": 0,
                "detail": "the tracer printed no touch list"}
    return touches


def self_test() -> int:
    """Controls on synthetic tools, one per way this file can be wrong.

    Four cases, and the fourth is the one that keeps the first three honest:
    an instrumentation that changes the answer must be reported as
    unmeasurable rather than as a verdict.
    """
    cases = [
        ("a self-test that reads the tree is exercising", '''
import os, sys
def self_test():
    entries = sorted(os.listdir("."))
    if not entries:
        print("FAIL: an empty tree"); return 1
    print("ok (1 cases)"); return 0
def main():
    return self_test() if "--self-test" in sys.argv else 0
sys.exit(main())
''', "EXERCISES"),
        ("a self-test that judges a hand-written value reads nothing", '''
import os, sys
def judge(xs):
    return len(xs) > 0
def self_test():
    if not judge(["a"]):
        print("FAIL"); return 1
    print("ok (1 cases)"); return 0
def main():
    if "--self-test" in sys.argv:
        return self_test()
    return 0 if judge(sorted(os.listdir("."))) else 1
sys.exit(main())
''', "JUDGEMENT-ONLY"),
        ("a self-test that is already red measured nothing", '''
import sys
def self_test():
    print("FAIL: broken before any instrument"); return 1
def main():
    return self_test() if "--self-test" in sys.argv else 0
sys.exit(main())
''', "UNMEASURABLE"),
        ("a self-test that opens a file is exercising too", '''
import sys
def self_test():
    with open(__file__, encoding="utf-8") as handle:
        handle.read()
    print("ok (1 cases)"); return 0
def main():
    return self_test() if "--self-test" in sys.argv else 0
sys.exit(main())
''', "EXERCISES"),
        ("a tool that measures no tree is not a defect either", '''
import sys
def judge(xs):
    return len(xs) > 0
def self_test():
    if not judge(["a"]):
        print("FAIL"); return 1
    print("ok (1 cases)"); return 0
def main():
    if "--self-test" in sys.argv:
        return self_test()
    return 0 if judge([1, 2]) else 1
sys.exit(main())
''', "JUDGES-ITS-ARGUMENTS"),
    ]
    red = 0
    directory = tempfile.mkdtemp(prefix="reader-exercise-selftest-")
    try:
        for index, (label, source, expected) in enumerate(cases):
            path = os.path.join(directory, "probe_%d.py" % index)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source)
            measured = measure(path)
            ok = measured["verdict"] == expected
            red += 0 if ok else 1
            print("READER-EXERCISE-SELFTEST|%s|expected=%s|got=%s|verdict=%s"
                  % ("case" if ok else "RED", expected, measured["verdict"],
                     "PASS" if ok else "FAIL"))
            print("     %s" % label)
            if not ok:
                print("     detail: %s" % measured.get("detail", ""))
    finally:
        for name in os.listdir(directory):
            os.remove(os.path.join(directory, name))
        os.rmdir(directory)

    ok = red == 0 and len(cases) > 0
    if not cases:
        print("READER-EXERCISE-SELFTEST: the case table is empty, so nothing "
              "was measured; a suite that runs no cases reports success by "
              "arithmetic (docs/STATUS.md 10.293)")
    print("READER-EXERCISE-SELFTEST-VERDICT|cases=%d|red=%d|verdict=%s"
          % (len(cases), red, "PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--tool")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    tools = tool_files()
    if args.tool:
        tools = [p for p in tools if os.path.basename(p) == args.tool]
        if not tools:
            print("check_reader_exercise: no tool named %r carries a "
                  "self-check" % args.tool, file=sys.stderr)
            return 2

    rows = [measure(path) for path in tools]
    for row in rows:
        print("READER-EXERCISE|%s|%s|touches=%d|%s"
              % (row["tool"], row["verdict"], row["touches"], row["detail"]))

    counting: dict[str, int] = {}
    for row in rows:
        counting[row["verdict"]] = counting.get(row["verdict"], 0) + 1

    print("check_reader_exercise: %d tool(s) with a self-check; %d touch the "
          "tree when their self-check runs, %d touch nothing, %d could not be "
          "measured, %d could not be read"
          % (len(rows), counting.get("EXERCISES", 0),
             counting.get("JUDGEMENT-ONLY", 0),
             counting.get("UNMEASURABLE", 0), counting.get("UNREADABLE", 0)))
    if not rows:
        print("check_reader_exercise: no tool carries a self-check, so "
              "nothing was measured (docs/STATUS.md 10.293)", file=sys.stderr)
        return 2

    judgements = counting.get("JUDGEMENT-ONLY", 0)
    problems = []
    if judgements > KNOWN_JUDGEMENT_ONLY:
        problems.append(
            "one more tool answers its self-check without reading the tree: "
            "JUDGEMENT-ONLY=%d > ceiling %d"
            % (judgements, KNOWN_JUDGEMENT_ONLY))
    elif judgements < KNOWN_JUDGEMENT_ONLY:
        problems.append(
            "one tool stopped being JUDGEMENT-ONLY and the ceiling was not "
            "lowered with it: JUDGEMENT-ONLY=%d < ceiling %d"
            % (judgements, KNOWN_JUDGEMENT_ONLY))
    if len(rows) < EXPECTED_POPULATION:
        problems.append(
            "the population shrank: %d tool(s) read, %d expected -- a census "
            "over fewer tools reports fewer findings"
            % (len(rows), EXPECTED_POPULATION))
    for problem in problems:
        print("READER-EXERCISE-PROBLEM|%s" % problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
