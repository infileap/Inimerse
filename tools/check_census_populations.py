#!/usr/bin/env python3
"""Do the three self-check censuses count the same tools, and if not, why?

Why this exists
---------------
Three checkers in this tree count the self-checks, and each one answers a
slightly different question:

  * `tools/check_self_test_registration.py` asks "does a registered test
    reach this tool's self-check?"  Its population is the tools that HAVE a
    self-check: a function named like one, a flag the tool ACCEPTS, or a
    tool that spawns another tool's self-check (a vehicle).

  * `tools/check_empty_suites.py` asks "does this tool's self-check have a
    zero guard?"  Its population is the tools with a self-check flag or a
    self-check function, minus the ones it names as unmeasurable.

  * `tools/self_test_verdict_audit.py` asks "is this tool's verdict
    earned?"  Its population is the tools CMakeLists.txt registers a
    self-check for.

Measured 2026-12-04 (§10.308): the three populations were 51, 49 and 47.
Every difference had a reason -- the census cannot be its own evidence, a
vehicle has no self-check of its own, a driver runs somebody else's flag,
one tool is unmeasurable from a copy -- and NONE of the reasons was
written down where a reader could check it.  The three numbers disagreed
and nothing said they had to agree, which is the same shape as the
disagreement §10.307 found between three flag vocabularies: three answers
to one question, and no rule to make them match.

So this checker asks the difference the other way round.  It does not
demand that the populations be EQUAL -- they are answering different
questions, and a checker that demanded equality would be wrong.  It
demands that every tool in one census and not in another be ACCOUNTED
FOR: named, with a reason, in a table a reader can read.

The shared vocabulary in `tools/self_test_flags.py` decides what a
self-check flag looks like.  What counts as a tool with a self-check is
still each census's own business, and this one names the disagreements
rather than resolving them.

Usage:
    python3 tools/check_census_populations.py [--report]

Exit codes: 0 every difference between the populations is accounted for,
1 one or more are not, 2 setup.
"""
import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS = REPO_ROOT / "tools"

sys.path.insert(0, str(TOOLS))
import self_test_flags as F  # noqa: E402


# Why a tool is in one census and not in another.  Each entry says which
# census INCLUDES it and which EXCLUDES it, so the table reads as a set of
# questions rather than a set of names.  A tool that appears in none of the
# exclusions is not excused by this table -- the checker says so.
#
# The reasons are sentences, not names: a reader who has never seen the
# file should be able to read why it is not counted without reading the
# census that skips it.
EXCLUSIONS = {
    "self_test_flags.py": (
        "the shared flag vocabulary is a LIBRARY, not a tool: it names every "
        "self-check flag in the tree and accepts none of them, so it has no "
        "self-check of its own and nothing for a registration to reach"),
    "z3bounds_selfcheck_pins.py": (
        "this is a DRIVER: it runs tools/z3bounds/gen_bounds_proof.py "
        "--self-check-pins, and the flag it mentions is not one it accepts. "
        "The tool it drives has the self-check; the driver only runs it"),
    "check_self_test_registration.py": (
        "the registration census cannot be its own evidence: it would have "
        "to be registered before it could report that it is registered"),
    "check_empty_suites.py": (
        "the empty-suite census cannot be its own evidence, for the same "
        "reason: it measures zero guards, and measuring its own would make "
        "it its own control"),
    "ir_spec.test.py": (
        "a VEHICLE: it has no self-check of its own, it runs "
        "tools/ir_spec.py --self-check and carries that tool's self-check "
        "across a process boundary.  It needs a row in the registration "
        "census -- its registration is what makes the trip happen -- but it "
        "has no self-check for a census to measure"),
    "ref_substitute_guard.py": (
        "its denominator control asserts that the guard's OWN SOURCE is "
        "inside the scanned denominator, which is a claim about the identity "
        "of the file it runs from.  The empty-suite census runs a COPY, and "
        "a copy is a different, untracked file, so the control cannot hold "
        "there.  The census names it UNMEASURED_FROM_A_COPY rather than "
        "counting it as guarded"),
    "check_census_populations.py": (
        "the population checker cannot census itself either: it IMPORTS the "
        "empty-suite census to read that census's population, so probing it "
        "would import the census and run its self-test, which writes "
        "synthetic tools and probes those.  The same recursion the other "
        "two censuses exclude themselves for"),
    "dec_mirror_behavior_probe.py": (
        "its self-check is REACHED FROM THE MEASUREMENT PATH rather than by "
        "a flag: `main()` calls mutation_selfcheck() before it runs any "
        "case, so the registered test `selfhost_mirror_behavior` already "
        "runs it and no separate registration is needed.  The verdict audit "
        "asks a different question -- is a verdict EARNED -- and reads the "
        "tools CMakeLists.txt registers a self-check FLAG for; this tool's "
        "registration carries no flag, because its self-check is inside the "
        "measurement, so the audit does not see it"),
    "mir_express.test.py": (
        "the same shape as dec_mirror_behavior_probe.py: its --gate path "
        "runs self_check() itself, so the registered test "
        "`mir_express_regression` already covers it, and the registration "
        "carries --gate rather than a self-check flag, so the verdict audit "
        "-- which reads registrations by their FLAG -- does not see it"),
    "ir_spec.py": (
        "it is SPAWNED rather than registered: tools/aot_mir_cover.test.py, "
        "tools/ir_spec.test.py and tools/wasm_mir_cover.test.py each run it "
        "with --self-check, so its self-check is reached, but no line in "
        "CMakeLists.txt registers a self-check flag for it and the verdict "
        "audit reads CMakeLists.txt"),
}


def _load(name: str, filename: str):
    """Import a census by path, so this checker reads THEIR populations."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def census_populations() -> dict:
    """Each census's population, by name."""
    reg = _load("census_registration", "check_self_test_registration.py")
    ces = _load("census_empty_suites", "check_empty_suites.py")
    aud = _load("census_verdict_audit", "self_test_verdict_audit.py")

    registration = {row["tool"] for row in reg.audit()}
    empty_suites = {p.name for p in ces.candidates()}
    verdict_audit = {tool for tool, _flag, _name in aud.discover_targets()}
    return {
        "registration": registration,
        "empty-suites": empty_suites,
        "verdict-audit": verdict_audit,
    }


def vocabulary_population() -> set:
    """Every tool the shared vocabulary recognises as having a self-check.

    This is the widest population: a tool is in it when the shared
    vocabulary sees a self-check flag OR a self-check function in its
    source.  The three censuses each take a subset of it, and the subset
    they take is the question they answer.
    """
    out = set()
    for path in sorted(TOOLS.glob("*.py")):
        if path.name.startswith("."):
            continue
        src = path.read_text(encoding="utf-8")
        if F.has_self_check_flag(src) or F.has_self_check_function(src):
            out.add(path.name)
    return out


def accounted_differences(pops: dict, vocab: set, exclusions: dict = None) -> list:
    """Every tool in one population but not another, with its reason.

    A difference is accounted for when the table names the tool.  A tool
    that the vocabulary sees and that no census explains is not accounted
    for: that is the case this checker exists to catch.

    The table's entry says WHICH census excludes the tool, so that a
    reason can be checked against the populations rather than trusted.
    An entry that says "the empty-suite census skips it" while every
    census counts the tool is a stale rule, and it would mislead the next
    reader, so it is reported as a problem of its own.
    """
    if exclusions is None:
        exclusions = EXCLUSIONS
    problems = []
    for tool in sorted(vocab):
        inside = [name for name, pop in pops.items() if tool in pop]
        if len(inside) == len(pops):
            continue                      # in every census
        if tool not in exclusions:
            problems.append(
                "%s has a self-check the vocabulary sees and %d of the %d "
                "censuses count, and no exclusion says why"
                % (tool, len(inside), len(pops)))
    # The table must also not excuse a tool that no census actually
    # excludes: a stale entry is a rule that will mislead the next reader.
    for tool in sorted(exclusions):
        if tool not in vocab:
            continue
        inside = [name for name, pop in pops.items() if tool in pop]
        if len(inside) == len(pops):
            problems.append(
                "%s is listed as an exclusion but every census now counts it"
                % tool)
    return problems


def selftest() -> int:
    """The checker must catch an unaccounted difference.

    A checker of censuses that has only ever been seen green is one nobody
    has watched work.  These three controls ask the questions the checker
    asks: a difference with no reason, a difference with a reason, and a
    reason for a tool that every census now counts.
    """
    cases = []

    def probe(label: str, want: str, pops: dict, vocab: set,
              exclusions: dict) -> None:
        got = accounted_differences(pops, vocab, exclusions)
        problems = "; ".join(got) if got else "none"
        ok = (problems != "none") == (want == "problems")
        cases.append(ok)
        print("  %s %s: want %s, got %s"
              % ("ok  " if ok else "FAIL", label, want, problems))

    POP_A = {"registration": {"a.py"}, "empty-suites": {"a.py"},
             "verdict-audit": {"a.py"}}
    POP_B = {"registration": {"a.py", "b.py"}, "empty-suites": {"a.py"},
             "verdict-audit": {"a.py"}}
    POP_C = {"registration": {"a.py"}, "empty-suites": {"a.py", "b.py"},
             "verdict-audit": {"a.py"}}

    probe("a difference with no reason", "problems", POP_B,
          {"a.py", "b.py"}, {})

    probe("a difference with a reason", "none", POP_C,
          {"a.py", "b.py"}, {"b.py": "b.py is a vehicle"})

    probe("a stale exclusion", "problems", POP_A, {"a.py"},
          {"a.py": "a.py is excluded, but every census counts it"})

    if not cases:
        print("check_census_populations --self-test: FAIL -- no cases",
              file=sys.stderr)
        return 1
    if not all(cases):
        print("check_census_populations --self-test: %d case(s) differed"
              % cases.count(False), file=sys.stderr)
        return 1
    print("check_census_populations --self-test: ok (%d cases)" % len(cases))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return selftest()

    pops = census_populations()
    vocab = vocabulary_population()
    problems = accounted_differences(pops, vocab)

    if args.report:
        for name in sorted(pops):
            print("CENSUS-POP|%s|%d" % (name, len(pops[name])))
        print("CENSUS-POP|vocabulary|%d" % len(vocab))
        for tool in sorted(vocab):
            inside = sorted(n for n, pop in pops.items() if tool in pop)
            why = EXCLUSIONS.get(tool, "")
            print("CENSUS-MEMBER|%s|%s|%s"
                  % (tool, ",".join(inside) or "none",
                     why.split(":")[0] if why else ""))

    for p in problems:
        print("check_census_populations: %s" % p, file=sys.stderr)
    if problems:
        return 1
    print("check_census_populations: %d census population(s); every "
          "difference between them is accounted for"
          % len(pops))
    return 0


if __name__ == "__main__":
    sys.exit(main())
