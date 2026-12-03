#!/usr/bin/env python3
"""One rule for what a self-check's flag is spelled like.

Three censuses in this tree ask questions about self-checks, and each of
them had its own idea of what a self-check flag looks like:

  * `tools/check_empty_suites.py` measures whether a self-test catches its
    own zero;
  * `tools/check_self_test_registration.py` measures whether a self-check is
    registered so that something runs it;
  * `tools/self_test_verdict_audit.py` measures whether a self-test's
    verdict was earned.

They disagreed, and the disagreement was not academic.  Measured 2026-12-03
(§10.307): the registration census's vocabulary held three literal flag
strings, so `tools/z3bounds_selfcheck_pins.py` -- whose flag is
`--self-check-pins` -- was invisible to it, and the census reported "51
self-check(s); 51 reached, 0 not run" over a population that did not
contain the tool.  The other two censuses had already found that file by a
different rule, so the tree carried two different answers to "how many
self-checks are there" and neither noticed.

The rule here is a PATTERN, not a list.  The tree spells the flag six ways
by 2026-12-03: `--self-test`, `--selftest`, `--self-check`, `--selfcheck`,
`--self-check-refusals`, `--self-check-pins`, and a tool may add a suffix of
its own later.  A list has to be edited every time the tree grows one, and
the census that owns the newest spelling is the one that gets to decide
what the others see -- which is how the three drifted apart in the first
place.

What the pattern does NOT do: it does not claim a flag reaches a self-check.
That is a different question, and each census already answers it its own
way -- by dispatch shape, by registration, by the argument parser.  This
module only answers "is this string a self-check flag at all", so that the
three agree on the population before they disagree about the verdict.
"""
import re

# A flag that names a self-check: `--self-test`, `--selftest`,
# `--self-check`, `--selfcheck`, and any longer flag built on one of those
# (`--self-check-refusals`, `--self-check-pins`).  The negative lookbehind
# keeps `--self-checker` out only when it is a different word; a suffix made
# of word characters and dashes is the tree's own way of naming a variant,
# and it belongs to the flag.
SELF_CHECK_FLAG = re.compile(
    r"(?<![\w-])--self[-_]?check(?:-\w+)*"
    r"|(?<![\w-])--self[-_]?test(?:-\w+)*"
)

# The same, but only where the flag is QUOTED -- the source side, where the
# tool asks its own argument parser for the flag it accepts.  The command
# side is bare (`... --self-test`), so a quoted-only pattern misses it.
QUOTED_SELF_CHECK_FLAG = re.compile(
    r"['\"](" + SELF_CHECK_FLAG.pattern + r")['\"]")

# The command side: a bare flag on a command line.
BARE_SELF_CHECK_FLAG = re.compile(SELF_CHECK_FLAG.pattern)


def flags_in(src: str) -> list:
    """Every self-check flag the source mentions, longest first.

    Longest first matters: `--self-check-refusals` contains `--self-check`,
    and a caller that picks the first match would hand the tool a flag it
    does not define.
    """
    found = set()
    for m in SELF_CHECK_FLAG.finditer(src):
        found.add(m.group(0))
    return sorted(found, key=lambda f: (-len(f), f))


def has_self_check_flag(src: str) -> bool:
    """Does the source mention a self-check flag at all?"""
    return bool(SELF_CHECK_FLAG.search(src))


def own_flag(src: str) -> str:
    """The self-check flag THIS tool accepts, or "" if it accepts none.

    Two shapes count, because the tree has both: an `add_argument` that
    declares the flag, and a dispatch that tests the argument vector for it.

    This is the question that matters when a flag has to be PASSED to a
    tool.  Measured 2026-12-03 (§10.307): the tree's flags are also spelled
    in comments, in lists of other tools' flags, and in the patterns of
    other checkers -- `tools/check_self_test_registration.py` mentions
    `--self-check-refusals` because it used to carry a list of them, and
    `tools/self_test_verdict_audit.py` mentions `--self-check` because it
    looks for either.  Neither accepts the other one: asked with a flag it
    does not define, a tool refuses the argument and exits non-zero, and a
    probe would have measured its argument parser instead of its zero guard.
    """
    for m in re.finditer(
            r"add_argument\(\s*['\"](" + SELF_CHECK_FLAG.pattern + r")['\"]", src):
        return m.group(1)
    for m in re.finditer(
            r"['\"](" + SELF_CHECK_FLAG.pattern + r")['\"]\s+in\s+"
            r"(?:sys\.argv|argv|args)\b", src):
        return m.group(1)
    return ""


def has_self_check_function(src: str) -> bool:
    """Does the source define a function that names itself a self-check?

    The name is a PATTERN, because the tree spells it five ways: `self_test`,
    `selftest`, `self_check`, `selfcheck` and `run_selftest`, plus
    `mutation_selfcheck` for the tools that mutate a comparator and check
    the mutation is caught.

    A tool can have such a function and accept no flag at all: measured
    2026-12-03 (§10.307), `tools/dec_mirror_behavior_probe.py` defines
    `mutation_selfcheck()` and calls it from `main()` on every run, so its
    self-check needs no flag and no registration of its own.
    """
    return bool(SELF_CHECK_FUNCTION.search(src))


SELF_CHECK_FUNCTION = re.compile(
    r"^def\s+\w*(?:self|mutation)\w*\s*\(", re.M)


def primary_flag(src: str) -> str:
    """The flag to hand a tool so that it runs its own self-check.

    The tool's OWN flag comes first, because that is the one it accepts.
    Only when the source does not say which flag it accepts does the
    longest mention win, since a longer flag is the more specific one:
    `--self-check-refusals` contains `--self-check`, and a tool that
    defines only the longer one refuses the short spelling.  Where two
    flags are the same length, the alphabetical order keeps the choice
    deterministic rather than dependent on file order.

    A source that mentions flags but accepts none -- this library, which
    NAMES the flags rather than taking one -- has no flag to hand it, and
    the answer is "" rather than one of the names it happens to mention.
    """
    own = own_flag(src)
    if own:
        return own
    return ""
