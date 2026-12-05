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

Re-measured 2026-12-05 (§10.311): the three populations are 52, 49 and
49, and the reading above is kept as the measurement it was made on
rather than rewritten to the number it has since become.  The checker
measures the populations on every run; it does not measure its own
docstring, which is why this number is a date and a section, and not a
rule.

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
import re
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
#
# The reason for an exclusion is a CLAIM, and a claim that names a census
# can be checked against the measurement.  Measured 2026-12-04 (§10.310):
# the reasons were free prose, so nothing held them to the populations.
# Rewriting one of them to name the wrong census -- saying the verdict
# audit skips a tool that the verdict audit COUNTS -- left the checker
# green, and the table went on being the record of a disagreement nobody
# could audit.  A reason that is checkable and not checked is a sentence
# that looks like a rule.
#
# So the table says which census it means, in a form the checker can
# read, and the checker reads it.  `CENSUS-NAMES` are the words a reason
# uses to name a census; `EXCLUDES_BY` is what the reason says about that
# census -- the word `skips`, then the censuses that do not count the
# tool.  A claim is read by FORM and refused when it is not in that form
# (Measured 2026-12-05, §10.311: the table's docstring once named a
# second verb, "counts", that the reader did not implement, and a claim
# in that form would have been read as the claim it looked like and
# reported as saying "skips").
EXCLUDES_BY = {
    "self_test_flags.py": "skips all",
    "z3bounds_selfcheck_pins.py": "skips all",
    "check_self_test_registration.py": "skips registration",
    "check_empty_suites.py": "skips empty-suites",
    "check_census_populations.py": "skips empty-suites",
    "ir_spec.test.py": "skips empty-suites and verdict-audit",
    "ref_substitute_guard.py": "skips empty-suites",
    "dec_mirror_behavior_probe.py": "skips verdict-audit",
    "mir_express.test.py": "skips verdict-audit",
    "ir_spec.py": "skips verdict-audit",
    "check_reader_exercise.py": "skips empty-suites",
}

# The names a reason uses for each census, so the prose and the claim can
# be compared without reading the prose's grammar.
CENSUS_NAMES = {
    "registration": ("registration census", "registration"),
    "empty-suites": ("empty-suite census", "empty-suite"),
    "verdict-audit": ("verdict audit", "verdict-audit"),
}

EXCLUSIONS = {
    "self_test_flags.py": (
        "the shared flag vocabulary is a LIBRARY, not a tool: it names every "
        "self-check flag in the tree and accepts none of them, so it has no "
        "self-check of its own and nothing for a registration to reach.  "
        "The registration census, the empty-suite census and the verdict "
        "audit all skip it"),
    "z3bounds_selfcheck_pins.py": (
        "this is a DRIVER: it runs tools/z3bounds/gen_bounds_proof.py "
        "--self-check-pins, and the flag it mentions is not one it accepts. "
        "The tool it drives has the self-check; the driver only runs it.  "
        "The registration census, the empty-suite census and the verdict "
        "audit all skip it"),
    "check_self_test_registration.py": (
        "the registration census cannot be its own evidence: it would have "
        "to be registered before it could report that it is registered.  "
        "The registration census skips it"),
    "check_empty_suites.py": (
        "the empty-suite census cannot be its own evidence, for the same "
        "reason: it measures zero guards, and measuring its own would make "
        "it its own control.  The empty-suite census skips it"),
    "ir_spec.test.py": (
        "a VEHICLE: it has no self-check of its own, it runs "
        "tools/ir_spec.py --self-check and carries that tool's self-check "
        "across a process boundary.  It needs a row in the registration "
        "census -- its registration is what makes the trip happen -- but it "
        "has no self-check for a census to measure.  The empty-suite census "
        "and the verdict audit skip it"),
    "ref_substitute_guard.py": (
        "its denominator control asserts that the guard's OWN SOURCE is "
        "inside the scanned denominator, which is a claim about the identity "
        "of the file it runs from.  The empty-suite census runs a COPY, and "
        "a copy is a different, untracked file, so the control cannot hold "
        "there.  The census names it UNMEASURED_FROM_A_COPY rather than "
        "counting it as guarded.  The empty-suite census skips it"),
    "check_census_populations.py": (
        "the population checker cannot census itself either: it IMPORTS the "
        "empty-suite census to read that census's population, so probing it "
        "would import the census and run its self-test, which writes "
        "synthetic tools and probes those.  The same recursion the other "
        "two censuses exclude themselves for.  The empty-suite census skips it"),
    "dec_mirror_behavior_probe.py": (
        "its self-check is REACHED FROM THE MEASUREMENT PATH rather than by "
        "a flag: `main()` calls mutation_selfcheck() before it runs any "
        "case, so the registered test `selfhost_mirror_behavior` already "
        "runs it and no separate registration is needed.  The verdict audit "
        "asks a different question -- is a verdict EARNED -- and reads the "
        "tools CMakeLists.txt registers a self-check FLAG for; this tool's "
        "registration carries no flag, because its self-check is inside the "
        "measurement, so the audit does not see it.  The verdict audit skips it"),
    "mir_express.test.py": (
        "the same shape as dec_mirror_behavior_probe.py: its --gate path "
        "runs self_check() itself, so the registered test "
        "`mir_express_regression` already covers it, and the registration "
        "carries --gate rather than a self-check flag, so the verdict audit "
        "-- which reads registrations by their FLAG -- does not see it.  "
        "The verdict audit skips it"),
    "ir_spec.py": (
        "it is SPAWNED rather than registered: tools/aot_mir_cover.test.py, "
        "tools/ir_spec.test.py and tools/wasm_mir_cover.test.py each run it "
        "with --self-check, so its self-check is reached, but no line in "
        "CMakeLists.txt registers a self-check flag for it and the verdict "
        "audit reads CMakeLists.txt.  The verdict audit skips it"),
    "check_reader_exercise.py": (
        "it is the MARKER TYPE the empty-suite census measures, so the census "
        "cannot measure it: this tool's whole subject is a self-test that runs "
        "its cases successfully while reading nothing, and a copy whose cut "
        "corpus yields no finding is indistinguishable from a tool that found "
        "none.  The empty-suite census skips it"),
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


def reason_claims(pops: dict, vocab: set, exclusions: dict = None) -> list:
    """The exclusions whose REASON does not match the measurement.

    Every reason says which census skips the tool, and that is a claim
    about the populations -- so it can be checked.  Measured 2026-12-04
    (§10.310): the reasons were free prose, and a reason that named the
    wrong census left the checker green.  Two entries already failed the
    check: the vehicle `ir_spec.test.py` and the driver
    `z3bounds_selfcheck_pins.py`, whose reasons described what they are
    without saying which census skips them.

    The rule is the opposite of trusting the prose: a reason that names a
    census must name it CORRECTLY, and it must name the census the
    MEASUREMENT says skips the tool.  The claim is read from
    `EXCLUDES_BY`, which is the same table in a form a machine can read;
    the prose beside it must name the same censuses, so the sentence a
    reader reads and the sentence the checker checks cannot drift apart.

    A tool that every census counts is not excluded by anybody, and one
    that no census counts is excluded by all of them -- those are facts
    about the populations, and the table has to agree with them.

    Two more facts the table has to agree with, added 2026-12-05 (§10.311):
    the claim must be in a form the reader can parse (it is read by form,
    and a claim in an unreadable form is refused rather than guessed at),
    and the tool it is about must have a self-check for the exclusion to
    excuse -- so a tool the shared vocabulary does not see is reported.
    The `vocab` parameter was declared before this and never read, which
    is how the second case went unreported; on this tree every entry is
    in the vocabulary, so the gap was empty by luck, not by rule.
    """
    if exclusions is None:
        exclusions = EXCLUSIONS
    problems = []
    for tool in sorted(exclusions):
        claim = EXCLUDES_BY.get(tool)
        if claim is None:
            problems.append(
                "%s is excluded but no census is named as the one skipping "
                "it, so the claim cannot be checked" % tool)
            continue
        # The vocabulary is what decides that a tool HAS a self-check at
        # all, so an exclusion for a tool it does not see is an entry
        # about a self-check nobody can find, and it excuses nothing.
        # The parameter was declared and never read, so this case went
        # unreported; on this tree every entry is in the vocabulary, so
        # the gap was empty by luck, not by rule.
        if tool not in vocab:
            problems.append(
                "%s is listed as an exclusion but the shared vocabulary "
                "does not see a self-check in it, so there is nothing to "
                "excuse" % tool)
            continue
        wanted = _claimed_censuses(claim)
        if wanted is None:
            problems.append(
                "%s is excluded by a claim (%r) that is not in a form the "
                "reader can parse, so the claim cannot be checked"
                % (tool, claim))
            continue
        if not wanted:
            problems.append(
                "%s is excluded but its claim names no census" % tool)
            continue
        # The claim is a statement about the populations, so it is checked
        # against them: the censuses that skip the tool are exactly the
        # ones that do not count it.
        measured = [name for name in ("registration", "empty-suites",
                                      "verdict-audit")
                    if tool not in pops.get(name, set())]
        if measured != wanted:
            problems.append(
                "%s is excluded because %s skips it, but the measurement "
                "says %s"
                % (tool, ", ".join(wanted), ", ".join(measured) or "none"))
        # The sentence a reader reads must mention every census the
        # claim names, so the prose and the claim cannot drift apart.
        # The sentence a reader reads must MENTION every census the
        # claim names, so the prose and the claim cannot drift apart.
        # Mentioning is the right bar here and naming-the-role is not:
        # a reason may name a census in any role ("it needs a row in the
        # registration census"), and reading the role out of prose is
        # the fragile thing this table exists to avoid.
        prose = exclusions[tool].lower()
        missing = [name for name in wanted if not _prose_skips(prose, name)]
        if missing:
            problems.append(
                "%s: the claim says %s skips it, but the reason never says "
                "that %s skips it"
                % (tool, ", ".join(wanted),
                   " or ".join(CENSUS_NAMES[missing[0]][:2])))
    return problems


def _prose_skips(text: str, name: str) -> bool:
    """Does this reason say that the GIVEN census skips the tool?

    The name has to be in the SENTENCE that says the skipping, not
    anywhere in the reason.  Measured 2026-12-04 (§10.310): a check that
    only asked whether the reason mentioned the census somewhere let a
    reason that said "It is skipped" through, because the census was
    named elsewhere in the paragraph -- in a different role, saying
    something else.

    The sentence is the unit because that is where a claim lives: split
    the reason on sentence ends, and look for the one that says the
    census skips.
    """
    for sentence in re.split(r"[.!?]\s+", text):
        low = sentence.lower()
        if "skip" not in low:
            continue
        if any(w in low for w in CENSUS_NAMES[name]):
            return True
    return False


def _claimed_censuses(claim: str):
    """The censuses a claim says skip the tool, or None if unreadable.

    A claim is read by FORM, not by the names it contains.  The first
    version asked "does this claim contain a census name?" and answered
    with the names it found -- so a claim it could not parse was read as
    the claim it looked like.  The table's own docstring names a second
    verb ("counts": the census counts the tool and it is excluded for
    another reason), and a claim in that form would have been reported
    as saying "skips", with a message that said the claim says skips
    when it says the opposite.  A reader that guesses is not a reader.

    So the claim is parsed: the word `skips`, then a list of census
    names joined by `and`, or `all`.  Anything else is refused, and the
    caller reports that the claim is not in a form it can read.

    Returns None when the claim is not readable at all, and [] when it
    is readable but names no census.
    """
    NAMES = ("registration", "empty-suites", "verdict-audit")
    claim = claim.strip().lower()
    if claim == "skips all":
        return list(NAMES)
    parts = claim.split()
    if not parts or parts[0] != "skips":
        return None
    names = []
    for part in parts[1:]:
        if part == "and":
            continue
        if part not in NAMES or part in names:
            return None
        names.append(part)
    return names


def unmeasured_by_the_vocabulary(pops: dict, vocab: set) -> list:
    """Tools a census counts that the shared vocabulary does not see.

    The comparison runs one way by default: a tool the vocabulary sees
    and that no census explains is unexplained.  This is the other way,
    and it was not checked at all.  Measured 2026-12-04 (§10.310): it
    was empty -- every tool the three censuses counted was one the
    vocabulary saw -- but it was empty by luck, not by rule.  A census
    that grows a rule of its own would count a tool the vocabulary cannot
    name, and the population comparison would have nothing to say about
    it, because the comparison starts from the vocabulary.
    """
    problems = []
    for name, pop in sorted(pops.items()):
        for tool in sorted(pop - vocab):
            problems.append(
                "%s counts %s, but the shared vocabulary does not see it, "
                "so no exclusion can account for it" % (name, tool))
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

    # The reasons are claims, and a claim can be checked.  These three
    # controls ask the questions the claim-checker asks: a reason that
    # names no census, a reason that names the wrong one, and a reason
    # that names the right one.
    POP_ONE = {"registration": {"a.py"}, "empty-suites": {"a.py"},
               "verdict-audit": {"a.py"}}
    POP_SKIP = {"registration": {"a.py", "b.py"}, "empty-suites": {"a.py"},
                "verdict-audit": {"a.py", "b.py"}}

    def probe_claim(label: str, want: str, pops: dict, tool: str,
                    reason: str, claim: str, vocab: set = None) -> None:
        saved = EXCLUDES_BY.get(tool)
        EXCLUDES_BY[tool] = claim
        try:
            got = reason_claims(pops, vocab if vocab is not None else {tool},
                                {tool: reason})
        finally:
            if saved is None:
                EXCLUDES_BY.pop(tool, None)
            else:
                EXCLUDES_BY[tool] = saved
        problems = "; ".join(got) if got else "none"
        ok = (problems != "none") == (want == "problems")
        cases.append(ok)
        print("  %s %s: want %s, got %s"
              % ("ok  " if ok else "FAIL", label, want, problems))

    probe_claim("a reason that names no census", "problems", POP_SKIP,
                "b.py", "b.py is a driver that runs somebody else's flag",
                "skips empty-suites")
    probe_claim("a reason that names the wrong census", "problems", POP_SKIP,
                "b.py", "the verdict audit skips b.py", "skips empty-suites")
    probe_claim("a reason that names the right census", "none", POP_SKIP,
                "b.py", "the empty-suite census skips b.py",
                "skips empty-suites")
    # The reader parses a claim by form, so a claim in a form it does not
    # implement must be REFUSED, not read as the claim it looks like.
    # The reason names the censuses the measurement says skip the tool,
    # so the prose check passes and the ONLY thing this control can catch
    # is the parse: a reason that also failed would mask it, which is how
    # this control first read green under a reader that guessed.
    probe_claim("a claim the reader cannot parse", "problems", POP_SKIP,
                "b.py", "the empty-suite census skips b.py",
                "counts empty-suites")
    # And an exclusion is an entry about a tool's self-check: a tool the
    # vocabulary does not see has no self-check for the entry to excuse.
    # Same discipline: the claim and the reason both match the
    # measurement, so this control can only be caught by the vocabulary.
    probe_claim("an exclusion whose tool the vocabulary does not see",
                "problems", POP_SKIP, "b.py", "the empty-suite census skips b.py",
                "skips empty-suites", vocab=set())

    # The second check is the reverse direction, and it was empty on
    # this tree.  A check that has only ever been seen green is one nobody
    # has watched work, so it is asked here: a census that counts a tool
    # the vocabulary does not name must be reported.
    def probe_vocab(label: str, want: str, pops: dict, vocab: set) -> None:
        got = unmeasured_by_the_vocabulary(pops, vocab)
        problems = "; ".join(got) if got else "none"
        ok = (problems != "none") == (want == "problems")
        cases.append(ok)
        print("  %s %s: want %s, got %s"
              % ("ok  " if ok else "FAIL", label, want, problems))

    probe_vocab("a census counts what the vocabulary cannot name",
                "problems",
                {"registration": {"a.py", "c.py"}, "empty-suites": {"a.py"},
                 "verdict-audit": {"a.py"}}, {"a.py"})
    probe_vocab("a census counts only what the vocabulary names", "none",
                {"registration": {"a.py"}, "empty-suites": {"a.py"},
                 "verdict-audit": {"a.py"}}, {"a.py"})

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
    problems += reason_claims(pops, vocab)
    problems += unmeasured_by_the_vocabulary(pops, vocab)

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
