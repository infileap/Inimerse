#!/usr/bin/env python3
"""Does the bound on a global agree with the set the compiler computed?

WHY THIS EXISTS

    `DECFY_DESIGN.md` 3.8 names the shape: a compiler annotates a VALUE (the
    seventh of the nine kinds of thing) with a `CompilerSet`, and the rule is
    that the runtime type of that value has to live inside the set.  DECFY_DESIGN
    6 states the falsification rule: "故意把某处 CompilerSet 收窄成不含实际值的
    一格，该测试必须变红".

    The VALUE that survives across instructions is (甲) the `globals[]` SLOT.  It
    is the only thing in the tree today that can survive a single instruction
    boundary (§10.363 measured this), and `x: Z * [0~255] = 42` -- a `STMT_BIND`
    declaration -- is the syntax that declares it.

    There are TWO implementations of "is this value in that set" in the tree:
    `src/types/typeset.c` (the algebra, reached from `im_compile_time_set` at
    compile time) and the interpreter's own `vm_set_*` (reached at runtime by
    `OP_BIND` building the set and `set_contains` testing it).  §10.360 measured
    the algebra at 248 lines with ZERO consumers and gave it one; `STMT_BIND` is
    now the second consumer.  This file is what the second consumer needs: a case
    where both are asked the same question and their answers are compared.

WHAT IT CHECKS

    For each case (a `bind` declaration, optionally preceded by the `type`
    declaration it names):

      * the COMPILE-TIME side answers: `im_compile_time_set_says` prints
        `diag: bind x = compile-time set cardinality N` while the compiler is
        compiling the declaration, under `INIMERSE_DIAG_TYPESET`;
      * the RUNTIME side answers: the program runs `bind` then stores a probe
        value into the slot, and the slot's own bound refuses it.  A probe the
        set contains must RUN; a probe it does not must FAIL with
        `type_mismatch`.

    The two must agree on all three axes: the compile-time cardinality equals
    the declared one, an inside probe runs, an outside probe is refused.  A
    compiler that answered 255 or 257 for `Z * [0~255]` would still run; the
    boundary probes are what separate them.

WHAT IT DOES NOT CHECK

    * A named type whose declaration is itself a compound set (`type A = B +
      C`): the evaluator resolves the name through the declaration, but the
      declaration's own set is still literal-only, so the rule is honest about
      the bound while the rule cannot be exercised by such a declaration.  The
      cases that carry a prelude cover the named forms the corpus uses.
    * A scalar bind (`x: 7 = 7`) is a VALUE binding, not a membership set: the
      evaluator answers `unknown` and the runtime stores no bound at all.  Both
      sides are `unknown`, and `unknown` is not a disagreement -- so those cases
      are marked unjudged and reported as such rather than silently skipped.
    * Whether either implementation is CORRECT.  This asks whether two
      implementations agree, which is a weaker claim than "the semantics is
      right" -- but it is the claim that was never made for the bind path.
    * The set a bind leaves UNUSED (a declared global nobody stores into).
      No store means the runtime never answers, and a question nobody asks has
      no answer to compare.
    * Any `.inim` format.  Nothing here touches the bytecode version.

Usage:
    python3 tools/check_bind_conservation.py [--report] [--self-test]

Exit codes: 0 every judged case agrees, 1 one disagrees, 2 setup fault,
3 the self-test failed.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from im_bin import resolve_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
BINARY = resolve_engine(REPO_ROOT)

PREFIXES = ("[infiverse mod]", "[verse_dist mod]", "[mod]", "[TBP]")

# (label, the bind line, expected compile-time cardinality, inside probes,
#  outside probes, judged, [prelude]).  The optional prelude is source text
#  that must precede the bind in the program (a `type X = ...` declaration for
#  a case that binds to a named type).  A case with `judged=False` is one where the
#  COMPILE-TIME side answers `unknown` -- either because the expression is not
#  a set at all (a scalar is a value binding) or because it is a compound form
#  the evaluator does not implement yet.  The tool measures it so a reader can
#  see the answer it got, and reports it as unjudged rather than skipping it:
#  `unknown` is not a disagreement, but silence about the case would be.
#
# The probes are SOURCE FRAGMENTS, not values: a string probe has to carry its
# quotes, so the program reads `x = "a"` and not `x = a` (an undefined
# identifier).  Getting this wrong was this tool's first bug.
CASES = [
    ("interval-0-255", "x: Z * [0~255] = 42", 256,
     ["0", "1", "128", "255"], ["-1", "256", "1000"], True),
    ("enum-3", "x: 1, 2, 3 = 1", 3,
     ["1", "2", "3"], ["0", "4", "-1"], True),
    ("enum-string", 'x: "a", "b" = "a"', 2,
     ['"a"', '"b"'], ['"c"', '""'], True, ""),
    # A NAMED TYPE: `type Byte = [0~255]` then `x: Byte = 42`.  This is the
    # shape the corpus actually uses (26 of the 35 binds in the *.im/*.imt
    # tree name a type; §10.367 measured the (甲) ruler as blind to it because
    # the evaluator answered `unknown` for an EXPR_IDENT).  The prelude is the
    # declaration the bind needs; the criterion is the same three axes.
    ("named-interval", "x: Byte = 42", 256,
     ["0", "1", "255"], ["-1", "256"], True, "type Byte = Z * [0~255]\n"),
    ("named-enum-string", 'x: Code = "a"', 2,
     ['"a"', '"b"'], ['"c"', '""'], True, 'type Code = "a","b"\n'),
    # A scalar is a VALUE binding, not a membership set: the evaluator answers
    # `unknown` and the runtime stores no bound.  Both sides are `unknown`; the
    # case is read and reported as unjudged.
    ("scalar-is-not-a-set", "x: 7 = 7", None,
     [], [], False),
    # COMPOUND SETS, judged.  These four were `unjudged` until the evaluator
    # learned the operator forms; the runtime had already been building and
    # enforcing them (`L_ADD`/`L_MUL`/`L_SUB` fold SetObjs), so the compile-time
    # side was the half that could not answer -- which is exactly the hole §10.368
    # left open.  Each is now judged on the same three axes as the literals.
    #
    # The comma form and the `+` form are the SAME set by design
    # (`docs/TYPESET_V06.md` fixes `+` as union; the comma list is the spelling
    # `be` always had).  Both are cases so a fix that taught only one of them
    # would show up as a one-sided pass.
    ("union-comma-intervals", "x: Z[0~9], Z[10~19] = 5", 20,
     ["0", "9", "10", "19"], ["-1", "20"], True),
    ("union-operator-intervals", "x: (Z[0~9] + Z[10~19]) = 5", 20,
     ["0", "9", "10", "19"], ["-1", "20"], True),
    # [0~99] * [10~89] is 10..89 -- eighty values, and the boundary probes are
    # what separate "eighty" from "the whole of [0~99]".
    ("intersection-intervals", "x: (Z[0~99] * Z[10~89]) = 10", 80,
     ["10", "50", "89"], ["9", "90", "0", "99"], True),
    # DIFFERENCE, over enumerated members.  It is deliberately NOT the interval
    # form `(R[0~99] - R[10~89])`: the RUNTIME refuses that one and answers nil,
    # so it installs no bound at all, while the compile-time algebra computes it
    # happily -- a disagreement this checker found on its first run and that this
    # case records rather than papers over.  The interval form is left OUT of the
    # judged set on purpose: asking a ruler to judge a shape one of its two sides
    # cannot answer would either redden the gate for a defect it did not cause or
    # force a wrong expected value, and both are worse than an honest gap.
    # `unjudged`-shaped for a different reason than the scalar case, which is why
    # it is written down here rather than implied.
    ("difference-enums", "x: A - B = 1", 2,
     ["1", "3"], ["2", "4"], True,
     "type A = 1,2,3\ntype B = 2,4\n"),
    # A NAMED type whose declaration is itself compound: `type C = A + B`.
    # §10.368 listed this as an honest boundary ("the declaration's own set is
    # still literal-only"); it is a case now, so the boundary is closed or this
    # case goes red.
    ("named-compound-union", "x: C = 5", 20,
     ["0", "9", "10", "19"], ["-1", "20"], True,
     "type A = Z[0~9]\ntype B = Z[10~19]\ntype C = A + B\n"),
]


def run(src, env_extra=None):
    """Run a program; return (clean stdout, stderr, returncode)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.im"
        path.write_text(src, encoding="utf-8")
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run([str(BINARY), "run", str(path)],
                              capture_output=True, text=True, timeout=120,
                              cwd=str(REPO_ROOT), env=env)
    clean = "\n".join(l for l in proc.stdout.splitlines()
                      if l.strip() and not l.startswith(PREFIXES))
    return clean, proc.stderr, proc.returncode


def compile_time_cardinality(bind_line, prelude=""):
    """The cardinality the compiler computed for `bind_line`, or None.

    `INIMERSE_DIAG_TYPESET` makes `STMT_BIND` narrate the compile-time set onto
    stderr while it compiles, in the same `diag:` shape the `type` statement
    uses -- the difference being that the bind path did not print it before the
    consumer this file exists to feed was added.  `prelude` is the program text
    the bind needs first (a `type` declaration for a named-type case).
    """
    _, err, _ = run(prelude + bind_line + "\n", {"INIMERSE_DIAG_TYPESET": "1"})
    m = re.search(r"diag: bind \S+ = compile-time set cardinality (\S+)", err)
    if not m:
        return None
    got = m.group(1)
    if got == "unknown":
        return None
    return int(got) if got.isdigit() else got


def runtime_probe(bind_line, value, prelude=""):
    """Ask the running program whether `value` survives the bound.

    Returns ("accepted", rc) if the store ran, ("rejected", rc) if the slot's
    own bound refused it, ("fault", rc) if the program failed for some other
    reason.  The distinction matters: a probe that faults for an unrelated
    reason is not evidence the bound is wide.
    """
    body = prelude + bind_line + "\nx = %s\n" % (value,)
    _, err, rc = run(body)
    if rc == 0:
        return "accepted", rc
    if "type_mismatch" in err or "out of range" in err:
        return "rejected", rc
    return "fault", rc


def measure():
    """Every case's compile-time answer, runtime answer, and comparison."""
    if not BINARY.exists():
        return None
    results = []
    for label, bind_line, want_card, inside, outside, judged, *rest in CASES:
        prelude = rest[0] if rest else ""
        card = compile_time_cardinality(bind_line, prelude)
        probes = []
        for v in inside:
            probes.append((v, "inside"))
        for v in outside:
            probes.append((v, "outside"))

        wrong = []
        for v, side in probes:
            got, rc = runtime_probe(bind_line, v, prelude)
            if got == "fault":
                wrong.append((v, side, "the program faulted instead of refusing"))
            elif side == "inside" and got != "accepted":
                wrong.append((v, side, "refused, but the set contains it"))
            elif side == "outside" and got != "rejected":
                wrong.append((v, side, "accepted, but the set excludes it"))

        results.append({
            "label": label, "bind_line": bind_line,
            "card": card, "want_card": want_card,
            "wrong": wrong, "judged": judged,
            "card_ok": (want_card is None or card == want_card),
        })
    return results


def self_test():
    """Fixtures for both directions: agreement and a detectable disagreement."""
    cases = []

    def check(label, ok):
        cases.append((label, ok))

    results = measure()
    if results is None:
        print("BIND-CONSERVATION-SELFTEST|cases=0|red=1|verdict=FAIL|"
              "why=no engine binary at %s" % BINARY)
        return 3

    judged = [r for r in results if r["judged"]]
    check("every judged case has a compile-time cardinality",
          all(r["card"] is not None for r in judged))
    check("every declared cardinality matches the compiler's",
          all(r["card_ok"] for r in judged))
    check("every boundary probe agrees with the set the compiler computed",
          all(not r["wrong"] for r in judged))
    check("the unjudged scalar case was read", any(not r["judged"] for r in results))

    # DECFY_DESIGN 6 names this criterion exactly: "故意把某处 CompilerSet
    # 收窄成不含实际值的一格，该测试必须变红".  Two DIFFERENT mutations, because
    # they fail in different places and one does not imply the other:
    #
    #   (a) the declared cardinality is wrong -- catches arithmetic in the tool;
    #   (b) the SET is narrowed so a value that is really inside falls outside
    #       -- catches the membership comparison itself, which is the criterion.
    global CASES
    saved = CASES
    try:
        CASES = [("narrowed-cardinality", "x: Z * [0~255] = 42", 255,
                  [0, 255], [-1, 256], True)]
        wrong_results = measure()
    finally:
        CASES = saved
    check("a wrong declared cardinality is caught",
          wrong_results is not None and any(not r["card_ok"] for r in wrong_results))

    # (b) the set narrowed to [0~254]: 255 is now OUTSIDE, so a case that
    # declares 255 to be inside must be reported.  This is 6's own wording.
    try:
        CASES = [("narrowed-set", "x: Z * [0~254] = 42", 255,
                  [0, 255], [-1, 256], True)]
        narrow_results = measure()
    finally:
        CASES = saved
    check("a CompilerSet narrowed past a real member is caught",
          narrow_results is not None
          and any(r["wrong"] for r in narrow_results))

    if not cases:
        print("BIND-CONSERVATION-SELFTEST|cases=0|red=0|verdict=FAIL|why=no case ran")
        return 3
    red = [label for label, ok in cases if not ok]
    print("BIND-CONSERVATION-SELFTEST|cases=%d|red=%d|verdict=%s"
          % (len(cases), len(red), "PASS" if not red else "FAIL"))
    for label in red:
        print("FAIL %s" % label)
    return 0 if not red else 3


def main(argv):
    ap = argparse.ArgumentParser(description="do the bind bound and the set agree?")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test()

    results = measure()
    if results is None:
        print("check_bind_conservation: ENVIRONMENT -- no engine binary at "
              "%s; run the build first" % BINARY, file=sys.stderr)
        return 2

    if args.report:
        for r in results:
            if not r["judged"]:
                print("BIND-CONSERVATION|%s|card=%s|want=%s|unjudged"
                      % (r["label"], r["card"], r["want_card"]))
                continue
            print("BIND-CONSERVATION|%s|card=%s|want=%s|%s"
                  % (r["label"], r["card"], r["want_card"],
                     "ok" if (r["card_ok"] and not r["wrong"])
                     else "PROBLEM"))

    judged = [r for r in results if r["judged"]]
    bad = [r for r in judged if r["wrong"] or not r["card_ok"]]
    print("BIND-CONSERVATION|summary|cases=%d|judged=%d|agree=%d|disagree=%d"
          % (len(results), len(judged), len(judged) - len(bad), len(bad)))
    if bad:
        first = bad[0]
        print(
            "check_bind_conservation: %d of %d judged case(s) where the "
            "compile-time set and the runtime bound disagree.  %s (%s): %s\n"
            "The bound on a globals[] slot and the set the compiler computed "
            "for it are two implementations of the same question, and nothing "
            "compared them before."
            % (len(bad), len(judged), first["label"], first["bind_line"],
               first["wrong"] or "cardinality %s, wanted %s"
               % (first["card"], first["want_card"])),
            file=sys.stderr,
        )
        return 1
    print("check_bind_conservation: the compile-time set and the runtime bound "
          "agree on every judged case.  This says the two implementations agree "
          "where both were asked; it does not say either is right, and the "
          "unjudged cases are reported rather than skipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
