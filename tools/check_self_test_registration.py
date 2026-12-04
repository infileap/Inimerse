#!/usr/bin/env python3
"""Every tool that has a self-check must have it RUN.

A self-check is the part of a checker that proves the checker can say no:
it feeds the tool a broken input and requires a red.  A tool with a
self-check that nothing executes is a control that has never controlled
anything, and it looks exactly like a tool that works.

The census compares three sets:

  HAS      the tools that HAVE a self-check (a function whose name says so,
           or a flag that says so)
  RUN      the tools whose self-check is REACHED by some registered CTest

A tool in HAS but not in RUN is a self-check nobody runs.  §10.295 found
six of them, and one of the six was RED the whole time.

The hard part is RUN.  A registered test reaches the self-check in three
ways, and a census that only knows the first one reports false gaps:

  1. it passes the flag directly      (--self-test / --self-check / ...)
  2. the tool's OWN measurement path runs the self-check as a control
     (tools/mir_express.test.py --gate runs its self-check first)
  3. the tool calls its self-check function from the measurement path

So the census reads the tool's source for the call, not only for the
definition, and it reads CMakeLists.txt for the registrations.

Usage:
    python3 tools/check_self_test_registration.py [--report] [--self-test]

Exit codes: 0 every self-check is reached by a registered test, 1 one or
more are not, 2 setup.
"""
import argparse
import ast
import re
import sys
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS = REPO_ROOT / "tools"
CMAKE = REPO_ROOT / "CMakeLists.txt"

# The flag vocabulary is shared with the other two censuses, so that the
# three agree on which tools have a self-check before they disagree about
# what a self-check says.  See tools/self_test_flags.py for why a list of
# spellings did not work.
sys.path.insert(0, str(TOOLS))
import self_test_flags as F  # noqa: E402

# The census cannot be its own evidence: it would have to be registered
# before it could report that it is registered.  The shared flag vocabulary
# is a library, not a tool: it names the flags rather than accepting one.
NOT_A_TOOL = {Path(__file__).name, "self_test_flags.py"}


# A function whose name says it is the self-check.  The tree spells this
# in several ways -- self_test / selftest / self_check / selfcheck /
# run_selftest, and mutation_selfcheck, whose name says what it checks
# rather than that it IS the self-check -- so the pattern is loose on
# purpose: a census that misses a tool because it named its function
# differently is a census that reports a false green.
SELFTEST_FN = re.compile(r"^def (\w*(?:self|mutation)\w*)\s*\(", re.M)

# A flag that reaches the self-check directly.  On the SOURCE side the flag
# is quoted (`if '--self-test' in sys.argv:`); on the COMMAND side it is
# bare (`... --self-test`).  One pattern for both would miss the command
# side, and a census that cannot see the registration reports a false gap.
#
# The spelling is not a list but a PATTERN, shared with the other two
# censuses through tools/self_test_flags.py.  Measured 2026-12-03 (§10.307):
# this vocabulary held three literal flag strings, so
# tools/z3bounds_selfcheck_pins.py -- whose flag is `--self-check-pins` --
# was invisible to this census, and the census reported "51 self-check(s);
# 51 reached, 0 not run" over a population that did not contain the tool.
# The other two censuses had already found that file by a different rule,
# so the tree carried two different answers to "how many self-checks are
# there" and neither noticed.
SELFTEST_FLAG = F.QUOTED_SELF_CHECK_FLAG
CMD_SELFTEST_FLAG = F.BARE_SELF_CHECK_FLAG

# A flag that makes the MEASUREMENT path run the self-check as a control.
# tools/mir_express.test.py --gate is the one in this tree.
CONTROL_FLAG = re.compile(r"['\"](--gate)['\"]")
CMD_CONTROL_FLAG = re.compile(r"(--gate)")


def cmake_tests() -> list:
    """Every add_test, with its name and the command line.

    The command may be on the same line as the name (the tree has both
    forms), so the pattern does not insist on a newline between them.
    """
    text = CMAKE.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"add_test\(NAME (\S+)\s+(.*?)\nset_tests_properties",
                         text, re.S):
        out.append((m.group(1), m.group(2)))
    return out


def gate_tests() -> list:
    """The tools tools/gate.sh runs, as (name, command line).

    The gate is a second registry.  tools/gate_attr_readings.py is run by
    the gate and by nothing in CMakeLists.txt, so a census that reads only
    CMakeLists.txt calls it a self-check nobody runs -- which is a false
    gap, and a census that cries wolf is a census people stop reading.

    Two shapes count: a stage function, and a TOP-LEVEL call.  The gate
    runs some tools in its main body rather than in a stage of their own
    (tools/gate_attr_readings.py is one), and a stage-shaped reader misses
    the top level entirely.
    """
    path = REPO_ROOT / "tools" / "gate.sh"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"^(\w+)\(\)\s*\{([^}]*)\}", text, re.M):
        out.append((m.group(1), m.group(2)))
    # The top level: a python3 line that is not inside a stage function.
    inside = set()
    for m in re.finditer(r"^\w+\(\)\s*\{", text, re.M):
        start = m.end()
        end = text.find("\n}", start)
        if end == -1:
            continue
        for line in text[start:end].splitlines():
            inside.add(line)
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s.startswith("python3 ") and not s.startswith("python3 -"):
            continue
        if line in inside:
            continue
        if "tools/" in s:
            out.append(("gate.sh:%d" % i, s))
    return out


def tool_names_in(cmd: str) -> list:
    """The tools a command line runs, in order.

    The LAST one is the tool under test: a registration usually wraps it in
    tools/gated_run.py, and the wrapper is not the tool whose self-check
    matters.
    """
    return re.findall(r"tools/([\w.\-]+\.py)", cmd)


def has_self_test(src: str) -> bool:
    """Does this source have a self-check -- a function, a flag, or a spawn?

    A flag counts only when it is this tool's OWN: a tool that mentions
    another tool's flag is a driver, not a tool with a self-check.
    Measured 2026-12-03 (§10.307): `tools/z3bounds_selfcheck_pins.py` runs
    `tools/z3bounds/gen_bounds_proof.py --self-check-pins`, and the shared
    vocabulary found that flag in its source.  The wrapper has no self-check
    of its own -- it is the registered test that RUNS the generator's -- so
    counting it as a tool with a self-check would have asked the census to
    find a registration for a flag the wrapper does not accept.  The census
    already answers "does this registration reach a self-check" separately,
    and a driver is reached by its own registration; what this function
    answers is "does this tool HAVE one".

    So the flag has to be one this file accepts: an `add_argument` for it,
    or a dispatch that tests the argument vector for it.

    A tool that RUNS another tool with a self-check flag is a vehicle.  It
    has no self-check of its own, but it is the thing that carries one
    across a process boundary, so the census has to have a row for it --
    otherwise the vehicle's registration is never asked about, and the
    spawned tool's self-check looks unreachable.
    """
    if SELFTEST_FN.search(src):
        return True
    if own_self_check_flag(src):
        return True
    return bool(spawns_self_check(src))


def own_self_check_flag(src: str) -> str:
    """The self-check flag THIS tool accepts, or "" if it accepts none.

    Two shapes count, because the tree has both: an `add_argument` that
    declares the flag, and a dispatch that tests `sys.argv` for it.
    """
    for m in re.finditer(
            r"add_argument\(\s*['\"](" + F.SELF_CHECK_FLAG.pattern + r")['\"]", src):
        return m.group(1)
    for m in re.finditer(
            r"['\"](" + F.SELF_CHECK_FLAG.pattern + r")['\"]\s+in\s+"
            r"(?:sys\.argv|argv|args)\b", src):
        return m.group(1)
    return ""


def self_test_fn_names(src: str) -> list:
    return SELFTEST_FN.findall(src)


def dispatch_calls(tree, fn_names: list) -> set:
    """The ids of the calls that ONLY the dispatch makes.

    A tool reaches its self-check through
        if '--self-check' in sys.argv:
            self_check()
    and that call is NOT the measurement path running it -- it is the
    dispatch.  Counting it as a measurement-path call would make the
    census say REACHED for a tool whose self-check nobody runs, which is
    the false green this census exists to avoid.  So the dispatch is
    found in the SYNTAX TREE and its calls are set aside.

    The dispatch has TWO shapes, and missing the second one is a false
    REACHED.  Measured 2026-12-04 (§10.308):
    `tools/gate_attr_readings.py` dispatches with argparse --
    `ap.add_argument("--selftest", action="store_true")` and then
    `if args.selftest: return selftest()`.  The old reader looked for
    `sys.argv` in the test and for a FLAG LITERAL in it, so it found
    neither: the call was not set aside, `called_in_measurement` answered
    yes, and the census reported the tool REACHED with the detail
    "gate.sh:1400 reaches the self-check from the measurement path".
    But gate.sh runs that tool WITHOUT `--selftest` --
    `python3 "$REPO_ROOT/tools/gate_attr_readings.py" --test-dir
    "$BUILD_DIR"` -- so nothing in the tree ever ran its self-check.  The
    census reported a reach that did not happen.

    So the dispatch is recognised by WHAT IT TESTS, not by how the flag
    arrives: a test that reads an argparse namespace attribute is a
    dispatch just as much as one that reads `sys.argv`.
    """
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        if not _is_dispatch_test(node.test):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                f = sub.func
                name = getattr(f, "id", None) or getattr(f, "attr", None)
                if name in fn_names:
                    out.add(id(sub))
    return out


def _is_dispatch_test(test: ast.AST) -> bool:
    """Is this `if` the dispatch that hands the flag to the self-check?

    Two shapes, and the second one is the one that was missed:

    * `if '--self-check' in sys.argv:` -- the flag is read from the
      command line directly.

    * `if args.selftest:` -- the flag was read by argparse into a
      namespace, and the branch tests the namespace attribute.  A bare
      `args` attribute read is not enough on its own: `if args.timeout:`
      is a measurement branch, not a dispatch, so the attribute NAME has
      to look like a self-check flag.

    Measured 2026-12-04 (§10.308): `tools/gate_attr_readings.py`
    dispatches with argparse, and the old reader -- which looked for
    `sys.argv` in the DUMPED test and a flag LITERAL in it -- found
    neither.  The call was not set aside, `called_in_measurement` answered
    yes, and the census reported the tool REACHED with the detail
    "gate.sh:1400 reaches the self-check from the measurement path".  But
    gate.sh runs that tool WITHOUT `--selftest`, so nothing in the tree
    ever ran its self-check: the census reported a reach that did not
    happen.
    """
    if isinstance(test, ast.Compare):
        names = [n for n in ast.walk(test) if isinstance(n, ast.Attribute)]
        if not any(getattr(n, "attr", "") == "argv"
                   and isinstance(n.value, ast.Name)
                   and n.value.id == "sys" for n in names):
            return False
        for n in ast.walk(test):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                if n.value.startswith("--self"):
                    return True
        return False
    if isinstance(test, ast.Attribute):
        if not isinstance(test.value, ast.Name) or test.value.id != "args":
            return False
        return bool(re.search(r"self[-_]?(?:test|check)", test.attr))
    return False


def parse_tree(src: str):
    """ast.parse, without the other tools' warnings.

    Parsing a file can raise a SyntaxWarning about its own escapes.  That
    warning is about THAT file, not about this census, and letting it
    reach stdout puts text between the reader and the reading.  The
    census reports its own rows; the parse warnings belong to whoever
    owns the file.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(src)


def called_in_measurement(src: str, fn_names: list) -> bool:
    """Does the measurement path call the self-check function?

    The call must be outside the argv dispatch: the dispatch is how the
    FLAG reaches the self-check, and the flag is what the registration
    has to carry.  A call anywhere else is the tool running its own
    control as part of the measurement.
    """
    tree = parse_tree(src)
    dispatch = dispatch_calls(tree, fn_names)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = getattr(f, "id", None) or getattr(f, "attr", None)
        if name not in fn_names:
            continue
        if id(node) in dispatch:
            continue
        return True
    return False


def spawns_self_check(src: str) -> list:
    """The tools this one RUNS with a self-check flag.

    tools/ir_spec.test.py is the case in this tree: it is registered, and
    it runs tools/ir_spec.py --self-check as its own first step.  The
    self-check is reached, but across a process boundary, so the census
    has to follow the spawn to see it.

    A spawn is a CALL TO A RUNNER -- a function this file defines, whose
    body starts a process -- with the self-check flag as an argument.
    Measured 2026-12-04 (§10.308): the old reader asked only "is there a
    string in this call that CONTAINS a self-check flag?".  That is true
    of an `add_argument("--self-check", ...)` DECLARATION, of a
    `print("... --self-test: FAIL -- no cases")` MESSAGE, and of a
    `textwrap.dedent` STRING THAT QUOTES a tool that takes the flag --
    none of which runs anything.  The reader answered "yes" for
    `tools/check_census_populations.py`, and the census reported its
    self-check "runs the self-check flag from inside itself".  It does
    not: the registered test runs the tool WITHOUT the flag, and the
    tool's `--self-test` branch is never taken by anything in the tree.
    The census reported a reach that did not happen -- the same shape as
    the false REACHED §10.308 found for `tools/gate_attr_readings.py`.

    So the reader asks what the call is: the callee must be a NAME that
    this file DEFINES, and the flag must be an ARGUMENT to it.  A
    definition is what separates a spawn from a mention.
    """
    out = []
    tree = parse_tree(src)
    runners = _local_runners(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Name):
            continue
        if func.id not in runners:
            continue
        for arg in list(node.args) + [k.value for k in node.keywords]:
            if not isinstance(arg, ast.Constant):
                continue
            if not isinstance(arg.value, str):
                continue
            if not any(f in arg.value for f in ("--self-test", "--self-check",
                                                "--self-check-refusals")):
                continue
            out.append(arg.value)
    return out


def _local_runners(tree) -> set:
    """The names this file defines that start a process.

    A runner is a function whose body calls `subprocess.run`,
    `subprocess.Popen`, `subprocess.call`, `os.system` or `os.exec*`.
    Anything else -- a helper that only formats a string, an
    `add_argument` declaration, a `print` -- is not a way to run
    anything, and a flag mentioned inside it does not run the flag.
    """
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            func = inner.func
            if isinstance(func, ast.Attribute):
                base = func.value
                name = func.attr
                if (isinstance(base, ast.Name) and base.id == "subprocess"
                        and name in ("run", "Popen", "call", "check_output")):
                    out.add(node.name)
                elif (isinstance(base, ast.Name) and base.id == "os"
                      and name.startswith(("system", "exec"))):
                    out.add(node.name)
            elif isinstance(func, ast.Name) and func.id == "system":
                out.add(node.name)
    return out


def spawned_tool(src: str) -> list:
    """The tool this one spawns with a self-check flag.

    The flag may be its own argument (tools/ir_spec.test.py calls
    run("--self-check") and the TOOL it runs is named by a module-level
    constant), so the tool is found from the module the flag runs
    against -- not from the flag's own text.
    """
    out = []
    tree = parse_tree(src)
    # The tool this file runs: a module-level constant ending in .py, or
    # a Path built from one.
    targets = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.endswith(".py") and node.value.startswith("tools/"):
                targets.add(Path(node.value).name)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            parts = []
            for side in (node.left, node.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, str):
                    parts.append(side.value)
            if parts and parts[-1].endswith(".py"):
                targets.add(Path(parts[-1]).name)
    if not targets:
        return out
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for arg in list(node.args) + [k.value for k in node.keywords]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if any(f == arg.value for f in ("--self-test", "--self-check",
                                                "--self-check-refusals")):
                    out.extend(targets)
    return out


def control_flag_reaches(src: str) -> bool:
    """Does a flag exist whose name promises the controls are run?

    A tool that has --gate (or any flag the census cannot reason about)
    may run its self-check from the measurement path.  This is a weaker
    claim than the call, so the census only uses it when the source shows
    no direct call -- and it says so in the report.
    """
    return bool(CONTROL_FLAG.search(src))


def census() -> list:
    """(tool, why_it_has_a_self_test, how_it_is_reached)."""
    tests = cmake_tests() + gate_tests()
    # For each tool: which registered tests mention it, and with what flags.
    reach = {}
    for name, cmd in tests:
        for tool in tool_names_in(cmd):
            reach.setdefault(tool, []).append((name, cmd))

    rows = []
    for path in sorted(TOOLS.glob("*.py")):
        if path.name.startswith("."):
            continue
        if path.name in NOT_A_TOOL:
            # The census cannot be its own evidence: it would have to be
            # registered before it could report that it is registered.  The
            # shared flag vocabulary is a library, not a tool: it has no
            # self-check of its own, and it is asked about flags rather than
            # running them, so there is nothing for a registration to reach.
            # Measured 2026-12-03 (§10.307): the vocabulary names every
            # self-check flag in the tree, so a library that mentions them
            # would have been counted as a tool with fifty self-checks.
            continue
        src = path.read_text(encoding="utf-8")
        if not has_self_test(src):
            continue
        fns = self_test_fn_names(src)
        how = []
        for test_name, cmd in reach.get(path.name, []):
            if CMD_SELFTEST_FLAG.search(cmd):
                how.append("%s runs the self-check flag" % test_name)
            elif CMD_CONTROL_FLAG.search(cmd) and control_flag_reaches(src):
                how.append("%s runs the tool's control path" % test_name)
            elif called_in_measurement(src, fns):
                how.append("%s reaches the self-check from the "
                           "measurement path" % test_name)
            elif spawns_self_check(src):
                # The tool RUNS ITSELF with the self-check flag as its
                # first step (tools/ir_spec.test.py does this: thirteen
                # mutations must be caught before the real measurement
                # starts).  That is the self-check being reached -- by the
                # tool itself, from inside.
                how.append("%s runs the self-check flag from inside itself"
                           % test_name)
        # Across a process boundary: this tool spawns ANOTHER tool with a
        # self-check flag.  The spawned tool is reached; this one is the
        # vehicle, and the vehicle has to be registered for the trip to
        # happen at all.
        rows.append({"tool": path.name, "functions": fns, "how": how,
                     "spawns": sorted(set(spawns_self_check(src))
                                      | set(spawned_tool(src)))})

    # Across a process boundary: the finding PROPAGATES.  If A is
    # registered and A runs B with a self-check flag, then B's self-check
    # IS reached -- by A.  Judging B on its own registrations alone would
    # call it a self-check nobody runs, which is the false gap this census
    # exists to avoid.
    spawned_by = {}
    for row in rows:
        for target in row.get("spawns", []):
            spawned_by.setdefault(target, []).append(row["tool"])
    for row in rows:
        for vehicle in spawned_by.get(row["tool"], []):
            if row["tool"] != vehicle:
                row["how"].append("%s spawns %s with a self-check flag"
                                  % (vehicle, row["tool"]))
    return rows


def audit() -> list:
    """The rows whose self-check nothing reaches."""
    out = []
    for row in census():
        if row["how"]:
            out.append({"tool": row["tool"], "outcome": "REACHED",
                        "detail": "; ".join(row["how"])})
        else:
            out.append({"tool": row["tool"], "outcome": "NOT-RUN",
                        "detail": "the tool has a self-check (%s) and no "
                                  "registered test reaches it"
                                  % (", ".join(row["functions"]) or "a flag")})
    return out


def selftest() -> int:
    """The census must be able to say NOT-RUN, not only REACHED."""
    import textwrap
    import tempfile

    cases = []

    def probe(label, want, tool_src, cmake_src):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tools").mkdir()
            (root / "tools" / "probe.py").write_text(tool_src, encoding="utf-8")
            (root / "CMakeLists.txt").write_text(cmake_src, encoding="utf-8")
            got = probe_outcome(root)
        good = got == want
        cases.append(good)
        print("  %s %s: want %s, got %s"
              % ("ok  " if good else "FAIL", label, want, got))

    SRC_DIRECT = textwrap.dedent(
        """\
        def self_test():
            print('ok')
        if '--self-test' in sys.argv:
            self_test()
            return
        """)
    SRC_CONTROL = textwrap.dedent(
        """\
        def self_check():
            print('ok')
        if '--gate' in sys.argv:
            self_check()
        """)
    SRC_FLAG_ONLY = textwrap.dedent(
        """\
        def check_things():
            print('ok')
        if '--self-check' in sys.argv:
            check_things()
            return
        """)

    CMAKE_DIRECT = (
        'add_test(NAME probe_selfcheck\n'
        '         COMMAND python3 tools/probe.py --self-check)\n'
        'set_tests_properties(probe_selfcheck PROPERTIES LABELS "x")\n')
    CMAKE_CONTROL = (
        'add_test(NAME probe_regression\n'
        '         COMMAND python3 tools/probe.py --gate)\n'
        'set_tests_properties(probe_regression PROPERTIES LABELS "x")\n')
    CMAKE_NONE = (
        'add_test(NAME other\n'
        '         COMMAND python3 tools/other.py)\n'
        'set_tests_properties(other PROPERTIES LABELS "x")\n')
    # The tool is registered, but the registration passes NO flag -- the
    # shape of tools/check_census_populations.py, whose registered test
    # runs it bare.
    CMAKE_NO_FLAG = (
        'add_test(NAME probe_regression\n'
        '         COMMAND python3 tools/probe.py)\n'
        'set_tests_properties(probe_regression PROPERTIES LABELS "x")\n')

    probe("a self-check reached by the flag", "REACHED",
          SRC_DIRECT, CMAKE_DIRECT)
    probe("a self-check reached from the measurement path", "REACHED",
          SRC_CONTROL, CMAKE_CONTROL)
    probe("a self-check nobody reaches", "NOT-RUN",
          SRC_DIRECT, CMAKE_NONE)
    probe("a flag with no self-check function", "REACHED",
          SRC_FLAG_ONLY, CMAKE_DIRECT)
    # The vehicle: a tool that runs ANOTHER tool with the self-check flag.
    # The spawned tool is reached; the vehicle is what has to be registered.
    SRC_VEHICLE = textwrap.dedent(
        """\
        import subprocess, sys
        TOOL = ROOT / "tools" / "probe.py"
        def run(*args):
            return subprocess.run([sys.executable, str(TOOL), *args])
        def main():
            run("--self-check")
        """)
    probe("a tool that runs itself with the self-check flag", "REACHED",
          SRC_VEHICLE, CMAKE_DIRECT)
    # A tool that runs a DIFFERENT tool with the self-check flag: the
    # spawned one is reached even though it is registered nowhere.
    SRC_SPAWNER = textwrap.dedent(
        """\
        import subprocess, sys
        OTHER = ROOT / "tools" / "other.py"
        def main():
            subprocess.run([sys.executable, str(OTHER), "--self-check"])
        """)
    probe("a vehicle that is not registered reaches nothing", "NOT-RUN",
          SRC_SPAWNER, CMAKE_NONE)
    # A tool that NAMES the flag without RUNNING it: it declares the flag
    # and prints a message about it, and the census used to read both as
    # a spawn.  Measured 2026-12-04 (§10.308): that is how
    # tools/check_census_populations.py was reported as running its own
    # self-check, when its registered test passes no flag at all.  A
    # declaration is not a call, and a message is not a call.
    SRC_NAMES_ONLY = textwrap.dedent(
        """\
        import argparse
        def main():
            ap = argparse.ArgumentParser()
            ap.add_argument("--self-test", action="store_true")
            print("probe --self-test: FAIL -- no cases")
        """)
    probe("a tool that only NAMES the flag runs nothing", "NOT-RUN",
          SRC_NAMES_ONLY, CMAKE_NO_FLAG)

    if not cases:
        print("check_self_test_registration --self-test: FAIL -- no cases",
              file=sys.stderr)
        return 1
    if not all(cases):
        print("check_self_test_registration --self-test: %d case(s) differed"
              % cases.count(False), file=sys.stderr)
        return 1
    print("check_self_test_registration --self-test: ok (%d cases)"
          % len(cases))
    return 0


def probe_outcome(root: Path) -> str:
    """The census run against a synthetic root.

    The row read is the one for the PROBE, named by the file the probe
    wrote -- not rows[0].  The census skips itself, and a synthetic root
    may hold more than one tool, so "the first row" is a reading of
    nothing in particular.
    """
    global TOOLS, CMAKE
    old_tools, old_cmake = TOOLS, CMAKE
    try:
        TOOLS = root / "tools"
        CMAKE = root / "CMakeLists.txt"
        rows = audit()
    finally:
        TOOLS, CMAKE = old_tools, old_cmake
    for row in rows:
        if row["tool"] == "probe.py":
            return row["outcome"]
    return "NOT-RUN"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    rows = audit()
    if args.report:
        for row in rows:
            print("SELF-TEST-REG|%s|%s|%s"
                  % (row["outcome"], row["tool"], row["detail"]))
    missed = [r for r in rows if r["outcome"] == "NOT-RUN"]
    print("check_self_test_registration: %d self-check(s); %d reached, "
          "%d not run"
          % (len(rows), len(rows) - len(missed), len(missed)))
    for row in missed:
        print("SELF-TEST-REG|MISSED|%s|%s"
              % (row["tool"], row["detail"]))
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
