#!/usr/bin/env python3
"""Regression probe for the bytecode optimization options (-O0/-O1/-O2, --opt).

Covers: default level 0, option spellings/orders, invalid flags, wasm-target
rejection, semantics across functions/threads/try/labels, optimized compiled
artifacts, --debug-info sidecars, --aot packaging, idempotent re-optimization,
measurable instruction changes (dump counts and constant-branch pairs), and
integer- and finite-float-literal constant folding of arithmetic/comparison/
unary ops at -O1/-O2 with overflow, mixed-type coercion and try/catch
semantics preserved.
"""
import os
import re
import subprocess
import sys
import tempfile

SOURCE = '''if 1 { say "const-true" } else { say "wrong-true" }
if 0 { say "wrong-false" } else { say "const-false" }

i = 0
total = 0
while i < 5 {
    i = i + 1
    if i == 2 { continue }
    if i == 5 { break }
    total = total + i
}
say "sum=" + str(total)

func classify(n) {
    try {
        if n < 0 { throw "neg" }
        return "ok:" + str(n)
    } catch (e) {
        say "caught " + str(e)
        return "err"
    } finally {
        say "finally"
    }
}
say classify(3)
say classify(-1)

func countdown() {
    n = 0
    again: {
        n = n + 1
        if n < 3 { to again }
    }
    return n
}
say "func-label=" + str(countdown())

thread worker {
    y = 0
    loop: {
        y = y + 1
        if y < 3 { to loop }
    }
    return y
}
start worker
join worker
say "thread-local=" + str(result_value(thread_result("worker")))

thread jumper {
    a = 1
    target: {
        a = 2
    }
    say "jumper a=" + str(a)
}
# `jumper to target` alone starts the thread at the label.  Do not race a
# preceding `start jumper` against the asynchronous jump request: otherwise
# the request can land after the thread already printed once and rewind it
# to target, yielding `jumper a=2` twice (seen under CTest parallel load).
jumper to target
join jumper

say "done"
'''

EXPECTED = """const-true
const-false
sum=8
finally
ok:3
caught neg
finally
err
func-label=3
thread-local=3
jumper a=2
done
"""

FOLD_SOURCE = '''say 1 + 2
say 7 * 6
say 10 - 3
say 3 < 4
say 1 == 2
say !0
say -7
if 2 * 3 == 6 { say "fold-true" } else { say "fold-bad" }
if 1 + 2 == 4 { say "fold-bad2" } else { say "fold-false" }
say 1 + 2.5
say true + 1
try { say 9223372036854775807 + 1 } catch (e) { say "overflow:" + str(e) }
say "fold-done"
'''

FOLD_EXPECTED = """3
42
7
true
false
true
-7
fold-true
fold-false
3.5
2
overflow:numeric_overflow
fold-done
"""

FLOAT_FOLD_SOURCE = '''say 1.5 + 2.25
say 4.0 * 2.5
say 10.5 - 3.25
say -2.5
say 1.5 < 2.5
say 2.5 == 2.5
say 2.5 != 2.5
say 1.5 + 2
say 1.5 + 2.5
'''

FLOAT_FOLD_EXPECTED = """3.75
10
7.25
-2.5
true
true
false
3.5
4
"""

# Operands that are non-finite, and arithmetic results that are non-finite or
# zero, must stay unfolded: val_cmp(NaN) differs from host comparisons and the
# float pool de-duplicates with ==, which would merge +0.0 and -0.0.
FLOAT_GUARD_SOURCE = '''say 1e309 + 1.0
say 1.5 - 1.5
say 0.0 * 2.5
'''

FLOAT_GUARD_EXPECTED = """inf
0
0
"""

DIVMOD_FOLD_SOURCE = '''say 7 / 2
say 4 / 2
say 1.5 / 2.5
say 4 / 2.0
say 7 % 3
say -7 % 3
say 7 % -1
say 1.0 / 0.0
try { say 4 / 0 } catch (e) { say "divzero:" + str(e) }
try { say 4 % 0 } catch (e) { say "modzero:" + str(e) }
say 9223372036854775807 / 2
say 9223372036854775807 % 2
'''

DIVMOD_FOLD_EXPECTED = """3.5
2
0.6
2
1
-1
0
inf
divzero:division_by_zero
modzero:division_by_zero
4611686018427387904
1
"""

ISNIL_FOLD_SOURCE = '''say 1 ?? 2
say 0 ?? 2
say true ?? 2
say 1.5 ?? 2
say "x" ?? 2
say nosuchglobal ?? 2
'''

ISNIL_FOLD_EXPECTED = """1
0
true
1.5
x
2
"""

NOT_FOLD_SOURCE = '''say !0
say !1
say !0.0
say !1.5
say !true
say !false
say !""
say !"x"
say !1e309
'''

NOT_FOLD_EXPECTED = """true
false
true
false
false
true
false
false
false
"""

BOOL_NEG_FOLD_SOURCE = '''say -true
say -false
'''

BOOL_NEG_FOLD_EXPECTED = """-1
0
"""

INTLIKE_FOLD_SOURCE = '''say true + 1
say false * 5
say true < 2
say false == 0
say true / 2
say 5 % true
'''

INTLIKE_FOLD_EXPECTED = """2
0
true
true
0.5
0
"""

LOGIC_FOLD_SOURCE = '''say true and false
say false or true
'''

LOGIC_FOLD_EXPECTED = """false
true
"""

BOOL_CMP_FOLD_SOURCE = '''say true == false
say true == true
say false != true
say true != true
'''

BOOL_CMP_FOLD_EXPECTED = """false
true
true
false
"""

STR_CMP_FOLD_SOURCE = '''say "a" == "a"
say "a" == "b"
say "ab" != "ab"
say "ab" != "abc"
'''

STR_CMP_FOLD_EXPECTED = """true
false
false
true
"""

STR_REL_FOLD_SOURCE = '''say "a" < "b"
say "b" <= "a"
say "a" > "b"
say "ab" >= "abc"
say "abc" >= "abc"
'''

STR_REL_FOLD_EXPECTED = """true
false
false
false
true
"""

STR_ADD_FOLD_SOURCE = '''say "a" + "b"
say "" + "x"
say "a" + ""
say "ab" + "cd"
'''

STR_ADD_FOLD_EXPECTED = """ab
x
a
abcd
"""

# Constant in-range string indexing folds to a one-byte string literal; the
# out-of-range case must stay un-folded and return nil at run time.
STR_INDEX_FOLD_SOURCE = '''say "abc"[0]
say "abc"[1]
say "abc"[-1]
say "abc"[9]
'''

STR_INDEX_FOLD_EXPECTED = """a
b
c
nil
"""

# A 3+-term integer plus-chain is emitted as OP_CONCAT; all-int literal
# operands have exact int semantics until a 64-bit add overflows.
CONCAT_FOLD_SOURCE = '''say 1 + 2 + 3
say 1 + 2 + 3 + 4
say 2147483647 + 1 + 1
try { say 9223372036854775807 + 1 + 1 } catch (e) { say "overflow:" + str(e) }
'''

CONCAT_FOLD_EXPECTED = """6
10
2147483649
overflow:numeric_overflow
"""

# A 3+-term float + chain uses OP_CONCAT; finite non-zero results can fold.
FLOAT_CONCAT_FOLD_SOURCE = '''say 1.5 + 2.5 + 3.5
say 0.0 + 0.0 + 0.0
'''

FLOAT_CONCAT_FOLD_EXPECTED = """7.5
0
"""

# Numeric opcode fields (src/compiler/bytecode.h): every field of a dumped
# instruction can be negative (e.g. LOADK_INT r, -7 or LOADK_I64 high half).
INSN = re.compile(r"^-?\d+,-?\d+,-?\d+,-?\d+$")

OP_LOADK_INT = 1
OP_LOADK_FLOAT = 2
OP_LOADK_STRING = 3
OP_LOADK_BOOL = 4
OP_LOADK_I64 = 67
OP_IS_NIL = 36
OP_ADD, OP_SUB, OP_MUL = 5, 6, 7
OP_DIV = 8
OP_MOD = 50
OP_NEG = 9
OP_EQ, OP_NEQ, OP_LT, OP_GT, OP_LE, OP_GE = 10, 11, 12, 13, 14, 15
OP_AND, OP_OR = 16, 17
OP_NOT = 18
OP_EQK, OP_NEQK = 46, 47
OP_INDEX_GET = 20
OP_CONCAT = 62
INT_LITERALS = (OP_LOADK_INT, OP_LOADK_I64)
NON_NIL_LITERALS = (OP_LOADK_INT, OP_LOADK_FLOAT, OP_LOADK_STRING,
                    OP_LOADK_BOOL, OP_LOADK_I64)
FOLDABLE_BINARY = {OP_ADD, OP_SUB, OP_MUL, OP_EQ, OP_NEQ, OP_LT, OP_GT,
                   OP_LE, OP_GE, OP_AND, OP_OR}
FLOAT_FOLDABLE_BINARY = {OP_ADD, OP_SUB, OP_MUL, OP_EQ, OP_NEQ, OP_LT, OP_GT,
                         OP_LE, OP_GE}


def foldable_int_patterns(ins):
    """Return the opcodes of literal-int operations that still match the
    foldable peephole: two adjacent integer-literal loads feeding an
    operation whose sources are exactly those two registers."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] in INT_LITERALS and b[0] in INT_LITERALS and
                c[0] in FOLDABLE_BINARY and a[1] != b[1] and
                a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_unary_patterns(ins):
    """Return opcodes of literal-int NEG/NOT operations left un-folded."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] in INT_LITERALS and cur[0] in (OP_NEG, OP_NOT) and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def foldable_isnil_patterns(ins):
    """Literal loads feeding OP_IS_NIL with the same source register."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] in NON_NIL_LITERALS and cur[0] == OP_IS_NIL and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def foldable_not_patterns(ins):
    """Literal loads feeding the foldable NOT peephole."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] in NON_NIL_LITERALS and cur[0] == OP_NOT and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def foldable_bool_neg_patterns(ins):
    """Boolean literal loads feeding the foldable NEG peephole."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] == OP_LOADK_BOOL and cur[0] == OP_NEG and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def foldable_intlike_patterns(ins):
    """Bool/int literal loads feeding an intlike arithmetic/compare op."""
    intlike = (OP_LOADK_INT, OP_LOADK_I64, OP_LOADK_BOOL)
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] in intlike and b[0] in intlike and
                c[0] in (FOLDABLE_BINARY | {OP_DIV, OP_MOD}) and
                a[1] != b[1] and a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_bool_cmp_patterns(ins):
    """Boolean literal loads feeding a foldable EQ/NEQ."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] == OP_LOADK_BOOL and b[0] == OP_LOADK_BOOL and
                c[0] in (OP_EQ, OP_NEQ) and a[1] != b[1] and
                a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_str_cmp_patterns(ins):
    """String literal loads feeding a foldable EQK/NEQK."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] == OP_LOADK_STRING and cur[0] in (OP_EQK, OP_NEQK) and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def foldable_str_rel_patterns(ins):
    """Two string literal loads feeding a foldable relational comparison."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] == OP_LOADK_STRING and b[0] == OP_LOADK_STRING and
                c[0] in (OP_LT, OP_GT, OP_LE, OP_GE) and
                a[1] != b[1] and a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_str_add_patterns(ins):
    """Adjacent string literal loads feeding a foldable ADD."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] == OP_LOADK_STRING and b[0] == OP_LOADK_STRING and
                c[0] == OP_ADD and a[1] != b[1] and
                a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found

def foldable_str_index_patterns(ins):
    """String and int literal loads feeding a foldable INDEX_GET."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] == OP_LOADK_STRING and b[0] == OP_LOADK_INT and
                c[0] == OP_INDEX_GET and a[1] != b[1] and
                a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_float_binary_patterns(ins):
    """Float literal loads feeding a foldable arithmetic/comparison op."""
    found = []
    for i in range(2, len(ins)):
        a, b, c = ins[i - 2], ins[i - 1], ins[i]
        if (a[0] == OP_LOADK_FLOAT and b[0] == OP_LOADK_FLOAT and
                c[0] in FLOAT_FOLDABLE_BINARY and a[1] != b[1] and
                a[1] == c[2] and b[1] == c[3]):
            found.append(c[0])
    return found


def foldable_float_unary_patterns(ins):
    """Float literal load feeding a foldable NEG."""
    found = []
    for i in range(1, len(ins)):
        prev, cur = ins[i - 1], ins[i]
        if (prev[0] == OP_LOADK_FLOAT and cur[0] == OP_NEG and
                prev[1] == cur[2]):
            found.append(cur[0])
    return found


def run(exe, args, cwd):
    proc = subprocess.run([exe] + args, cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def dump(exe, level, src, cwd):
    rc, out, err = run(exe, ["--no-mods", f"-O{level}", "bytecode", src], cwd)
    expect(rc == 0, f"-O{level} bytecode dump: rc={rc} err={err!r} out={out!r}")
    ins = []
    for line in out.splitlines():
        if INSN.match(line):
            ins.append(tuple(int(x) for x in line.split(",")))
    expect(ins, f"-O{level} dump had no instructions: {out!r}")
    return ins


def main():
    exe = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="compile-opt-") as tmp:
        src = os.path.join(tmp, "probe.im")
        with open(src, "w", encoding="utf-8") as f:
            f.write(SOURCE)

        # 1. Every level and both spellings behave identically on the source.
        outputs = []
        for args in (["-O0", src], ["-O1", src], ["-O2", src],
                     ["--opt=0", src], ["--opt=1", src], ["--opt=2", src],
                     ["--opt", "2", src], ["run", "-O2", src],
                     ["-O2", "run", src]):
            rc, out, err = run(exe, ["--no-mods"] + args, tmp)
            expect(rc == 0, f"run {args}: rc={rc} err={err!r}")
            outputs.append(out)
        for out in outputs:
            expect(out == EXPECTED, f"optimized output changed: {out!r}")
        default_rc, default_out, default_err = run(exe, ["--no-mods", src], tmp)
        expect(default_rc == 0 and default_out == EXPECTED,
               f"default -O0 changed: rc={default_rc} out={default_out!r} err={default_err!r}")

        # 2. Compiled artifacts run identically; bytes differ by level.
        sizes = []
        paths = []
        for level in (0, 1, 2):
            out_inim = os.path.join(tmp, f"probe_o{level}.inim")
            rc, out, err = run(
                exe, ["--no-mods", f"-O{level}", "compile", src, out_inim], tmp)
            expect(rc == 0, f"compile -O{level}: rc={rc} err={err!r} out={out!r}")
            expect(os.path.getsize(out_inim) > 0, f"-O{level} produced empty artifact")
            rc, run_out, run_err = run(exe, ["--no-mods", out_inim], tmp)
            expect(rc == 0 and run_out == EXPECTED,
                   f"run compiled -O{level}: rc={rc} out={run_out!r} err={run_err!r}")
            sizes.append(os.path.getsize(out_inim))
            paths.append(out_inim)
        expect(sizes[0] > sizes[1] > sizes[2],
               f"artifact sizes did not shrink: {sizes}")

        # Optimization at load time is idempotent on an already optimized artifact.
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", "-O2", paths[level]], tmp)
            expect(rc == 0 and out == EXPECTED,
                   f"re-optimize -O{level} artifact: rc={rc} out={out!r} err={err!r}")

        # 3. Dumps show real instruction changes, not just a flag.
        counts = [len(dump(exe, level, src, tmp)) for level in (0, 1, 2)]
        expect(counts[0] > counts[1] > counts[2],
               f"instruction counts did not shrink: {counts}")
        for level, ins in ((0, dump(exe, 0, src, tmp)),):
            folds = sum(1 for a, b in zip(ins, ins[1:])
                        if a[0] == 1 and b[0] in (25, 26) and a[1] == b[1])
            expect(folds >= 2, f"-O0 should expose constant branches, folds={folds}")
        for level in (1, 2):
            ins = dump(exe, level, src, tmp)
            folds = sum(1 for a, b in zip(ins, ins[1:])
                        if a[0] == 1 and b[0] in (25, 26) and a[1] == b[1])
            expect(folds == 0, f"-O{level} left constant branches, folds={folds}")

        # 3b. Integer-literal constant folding at -O1/-O2.
        fold_src = os.path.join(tmp, "fold.im")
        with open(fold_src, "w", encoding="utf-8") as f:
            f.write(FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", fold_src], tmp)
            expect(rc == 0 and out == FOLD_EXPECTED,
                   f"fold -O{level}: rc={rc} out={out!r} err={err!r}")
        fold_ins = {level: dump(exe, level, fold_src, tmp) for level in (0, 1, 2)}
        o0_bin = foldable_int_patterns(fold_ins[0])
        o0_un = foldable_unary_patterns(fold_ins[0])
        expect(len(o0_bin) >= 8 and len(o0_un) >= 2,
               f"-O0 should expose literal arithmetic, bin={o0_bin} un={o0_un}")
        for level in (1, 2):
            bin_left = foldable_int_patterns(fold_ins[level])
            un_left = foldable_unary_patterns(fold_ins[level])
            # The only survivor is the overflowing int64 add, which must keep
            # its runtime numeric_overflow throw at the original site.
            expect(bin_left == [OP_ADD],
                   f"-O{level} should fold int literals except overflow: {bin_left}")
            expect(un_left == [],
                   f"-O{level} left constant NEG/NOT: {un_left}")
        fold_counts = [len(fold_ins[level]) for level in (0, 1, 2)]
        expect(fold_counts[0] > fold_counts[1] > fold_counts[2],
               f"fold instruction counts did not shrink: {fold_counts}")

        # 3c. Finite float-literal arithmetic/comparison folding at -O1/-O2.
        # Mixed float+int intentionally stays unfolded.
        float_src = os.path.join(tmp, "fold_float.im")
        with open(float_src, "w", encoding="utf-8") as f:
            f.write(FLOAT_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", float_src], tmp)
            expect(rc == 0 and out == FLOAT_FOLD_EXPECTED,
                   f"float fold -O{level}: rc={rc} out={out!r} err={err!r}")
        float_ins = {level: dump(exe, level, float_src, tmp)
                     for level in (0, 1, 2)}
        expect(len(foldable_float_binary_patterns(float_ins[0])) >= 7 and
               len(foldable_float_unary_patterns(float_ins[0])) >= 1,
               f"-O0 float fold patterns missing: {float_ins[0]}")
        for level in (1, 2):
            expect(foldable_float_binary_patterns(float_ins[level]) == [] and
                   foldable_float_unary_patterns(float_ins[level]) == [],
                   f"-O{level} left float constant ops unfolded")
        float_out = os.path.join(tmp, "float_o2.inim")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", float_src, float_out], tmp)
        expect(rc == 0, f"compile float -O2: rc={rc} err={err!r} out={out!r}")
        rc, out, err = run(exe, ["--no-mods", float_out], tmp)
        expect(rc == 0 and out == FLOAT_FOLD_EXPECTED,
               f"run float -O2: rc={rc} out={out!r} err={err!r}")

        # 3d. Exact int division, int modulo, and finite float/mixed division
        # folding at -O1/-O2.  Zero divisors and the resulting throws stay.
        divmod_src = os.path.join(tmp, "fold_divmod.im")
        with open(divmod_src, "w", encoding="utf-8") as f:
            f.write(DIVMOD_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", divmod_src], tmp)
            expect(rc == 0 and out == DIVMOD_FOLD_EXPECTED,
                   f"divmod fold -O{level}: rc={rc} out={out!r} err={err!r}")
        divmod_ins = {level: dump(exe, level, divmod_src, tmp)
                      for level in (0, 1, 2)}
        divmod_counts = {
            level: sum(1 for ins in divmod_ins[level]
                       if ins[0] in (OP_DIV, OP_MOD))
            for level in (0, 1, 2)}
        expect(divmod_counts[0] > divmod_counts[1] == divmod_counts[2] and
               divmod_counts[1] >= 3,
               f"divmod folding counts unexpected: {divmod_counts}")
        isnil_src = os.path.join(tmp, "fold_isnil.im")
        with open(isnil_src, "w", encoding="utf-8") as f:
            f.write(ISNIL_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", isnil_src], tmp)
            expect(rc == 0 and out == ISNIL_FOLD_EXPECTED,
                   f"isnil fold -O{level}: rc={rc} out={out!r} err={err!r}")
        isnil_ins = {level: dump(exe, level, isnil_src, tmp)
                     for level in (0, 1, 2)}
        expect(len(foldable_isnil_patterns(isnil_ins[0])) >= 5,
               f"-O0 should expose literal ?? patterns: {isnil_ins[0]}")
        expect(sum(1 for ins in isnil_ins[0] if ins[0] == OP_IS_NIL) == 6,
               f"-O0 should keep all six IS_NIL instructions: {isnil_ins[0]}")
        for level in (1, 2):
            expect(foldable_isnil_patterns(isnil_ins[level]) == [],
                   f"-O{level} left literal ?? patterns unfolded")
            expect(sum(1 for ins in isnil_ins[level] if ins[0] == OP_IS_NIL) == 1,
                   f"-O{level} must retain the dynamic nosuchglobal IS_NIL")
        not_src = os.path.join(tmp, "fold_not.im")
        with open(not_src, "w", encoding="utf-8") as f:
            f.write(NOT_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", not_src], tmp)
            expect(rc == 0 and out == NOT_FOLD_EXPECTED,
                   f"not fold -O{level}: rc={rc} out={out!r} err={err!r}")
        not_ins = {level: dump(exe, level, not_src, tmp)
                   for level in (0, 1, 2)}
        expect(len(foldable_not_patterns(not_ins[0])) >= 9,
               f"-O0 should expose literal NOT patterns: {not_ins[0]}")
        for level in (1, 2):
            expect(foldable_not_patterns(not_ins[level]) == [],
                   f"-O{level} left literal NOT patterns unfolded")
        bneg_src = os.path.join(tmp, "fold_bool_neg.im")
        with open(bneg_src, "w", encoding="utf-8") as f:
            f.write(BOOL_NEG_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", bneg_src], tmp)
            expect(rc == 0 and out == BOOL_NEG_FOLD_EXPECTED,
                   f"bool neg fold -O{level}: rc={rc} out={out!r} err={err!r}")
        bneg_ins = {level: dump(exe, level, bneg_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_bool_neg_patterns(bneg_ins[0])) == 2,
               f"-O0 should expose two bool NEG patterns: {bneg_ins[0]}")
        for level in (1, 2):
            expect(foldable_bool_neg_patterns(bneg_ins[level]) == [],
                   f"-O{level} left bool NEG patterns unfolded")
        il_src = os.path.join(tmp, "fold_intlike.im")
        with open(il_src, "w", encoding="utf-8") as f:
            f.write(INTLIKE_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", il_src], tmp)
            expect(rc == 0 and out == INTLIKE_FOLD_EXPECTED,
                   f"intlike fold -O{level}: rc={rc} out={out!r} err={err!r}")
        il_ins = {level: dump(exe, level, il_src, tmp)
                  for level in (0, 1, 2)}
        expect(len(foldable_intlike_patterns(il_ins[0])) == 6,
               f"-O0 should expose six intlike patterns: {il_ins[0]}")
        for level in (1, 2):
            expect(foldable_intlike_patterns(il_ins[level]) == [],
                   f"-O{level} left intlike patterns unfolded")
        logic_src = os.path.join(tmp, "fold_logic.im")
        with open(logic_src, "w", encoding="utf-8") as f:
            f.write(LOGIC_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", logic_src], tmp)
            expect(rc == 0 and out == LOGIC_FOLD_EXPECTED,
                   f"logic fold -O{level}: rc={rc} out={out!r} err={err!r}")
        logic_ins = {level: dump(exe, level, logic_src, tmp)
                     for level in (0, 1, 2)}
        expect(sum(1 for ins in logic_ins[0] if ins[0] in (OP_AND, OP_OR)) == 2,
               f"-O0 should keep both literal logic ops: {logic_ins[0]}")
        for level in (1, 2):
            expect(sum(1 for ins in logic_ins[level]
                       if ins[0] in (OP_AND, OP_OR)) == 0,
                   f"-O{level} left literal logic ops unfolded")
        bcmp_src = os.path.join(tmp, "fold_bool_cmp.im")
        with open(bcmp_src, "w", encoding="utf-8") as f:
            f.write(BOOL_CMP_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", bcmp_src], tmp)
            expect(rc == 0 and out == BOOL_CMP_FOLD_EXPECTED,
                   f"bool cmp fold -O{level}: rc={rc} out={out!r} err={err!r}")
        bcmp_ins = {level: dump(exe, level, bcmp_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_bool_cmp_patterns(bcmp_ins[0])) == 4,
               f"-O0 should expose four bool comparison patterns: {bcmp_ins[0]}")
        for level in (1, 2):
            expect(foldable_bool_cmp_patterns(bcmp_ins[level]) == [],
                   f"-O{level} left bool comparison patterns unfolded")
        scmp_src = os.path.join(tmp, "fold_str_cmp.im")
        with open(scmp_src, "w", encoding="utf-8") as f:
            f.write(STR_CMP_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", scmp_src], tmp)
            expect(rc == 0 and out == STR_CMP_FOLD_EXPECTED,
                   f"str cmp fold -O{level}: rc={rc} out={out!r} err={err!r}")
        scmp_ins = {level: dump(exe, level, scmp_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_str_cmp_patterns(scmp_ins[0])) == 4,
               f"-O0 should expose four string comparison patterns: {scmp_ins[0]}")
        for level in (1, 2):
            expect(foldable_str_cmp_patterns(scmp_ins[level]) == [],
                   f"-O{level} left string comparison patterns unfolded")
        srel_src = os.path.join(tmp, "fold_str_rel.im")
        with open(srel_src, "w", encoding="utf-8") as f:
            f.write(STR_REL_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", srel_src], tmp)
            expect(rc == 0 and out == STR_REL_FOLD_EXPECTED,
                   f"str rel fold -O{level}: rc={rc} out={out!r} err={err!r}")
        srel_ins = {level: dump(exe, level, srel_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_str_rel_patterns(srel_ins[0])) == 5,
               f"-O0 should expose five string relational patterns: {srel_ins[0]}")
        for level in (1, 2):
            expect(foldable_str_rel_patterns(srel_ins[level]) == [],
                   f"-O{level} left string relational patterns unfolded")
        sadd_src = os.path.join(tmp, "fold_str_add.im")
        with open(sadd_src, "w", encoding="utf-8") as f:
            f.write(STR_ADD_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", sadd_src], tmp)
            expect(rc == 0 and out == STR_ADD_FOLD_EXPECTED,
                   f"str add fold -O{level}: rc={rc} out={out!r} err={err!r}")
        sadd_ins = {level: dump(exe, level, sadd_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_str_add_patterns(sadd_ins[0])) == 4,
               f"-O0 should expose four string add patterns: {sadd_ins[0]}")
        for level in (1, 2):
            expect(foldable_str_add_patterns(sadd_ins[level]) == [],
                   f"-O{level} left string add patterns unfolded")
        sidx_src = os.path.join(tmp, "fold_str_index.im")
        with open(sidx_src, "w", encoding="utf-8") as f:
            f.write(STR_INDEX_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", sidx_src], tmp)
            expect(rc == 0 and out == STR_INDEX_FOLD_EXPECTED,
                   f"str index fold -O{level}: rc={rc} out={out!r} err={err!r}")
        sidx_ins = {level: dump(exe, level, sidx_src, tmp)
                    for level in (0, 1, 2)}
        expect(len(foldable_str_index_patterns(sidx_ins[0])) == 3,
               f"-O0 should expose three directly adjacent string index patterns: {sidx_ins[0]}")
        for level in (1, 2):
            expect(len(foldable_str_index_patterns(sidx_ins[level])) == 1 and
                   sum(1 for ins in sidx_ins[level]
                       if ins[0] == OP_INDEX_GET) == 1,
                   f"-O{level} should fold adjacent and folded-negative in-range string indexing")
        cat_src = os.path.join(tmp, "fold_int_concat.im")
        with open(cat_src, "w", encoding="utf-8") as f:
            f.write(CONCAT_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", cat_src], tmp)
            expect(rc == 0 and out == CONCAT_FOLD_EXPECTED,
                   f"int concat fold -O{level}: rc={rc} out={out!r} err={err!r}")
        cat_ins = {level: dump(exe, level, cat_src, tmp)
                   for level in (0, 1, 2)}
        expect(sum(1 for ins in cat_ins[0] if ins[0] == OP_CONCAT) == 4,
               f"-O0 should expose four int concat chains: {cat_ins[0]}")
        for level in (1, 2):
            expect(sum(1 for ins in cat_ins[level]
                       if ins[0] == OP_CONCAT) == 1,
                   f"-O{level} must fold only non-overflowing integer concat chains")
        fcat_src = os.path.join(tmp, "fold_float_concat.im")
        with open(fcat_src, "w", encoding="utf-8") as f:
            f.write(FLOAT_CONCAT_FOLD_SOURCE)
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", fcat_src], tmp)
            expect(rc == 0 and out == FLOAT_CONCAT_FOLD_EXPECTED,
                   f"float concat fold -O{level}: rc={rc} out={out!r} err={err!r}")
        fcat_ins = {level: dump(exe, level, fcat_src, tmp)
                    for level in (0, 1, 2)}
        expect(sum(1 for ins in fcat_ins[0] if ins[0] == OP_CONCAT) == 2,
               f"-O0 should expose two float concat chains: {fcat_ins[0]}")
        for level in (1, 2):
            expect(sum(1 for ins in fcat_ins[level]
                       if ins[0] == OP_CONCAT) == 1,
                   f"-O{level} must keep the zero-result float concat chain")
        divmod_out = os.path.join(tmp, "divmod_o2.inim")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", divmod_src, divmod_out], tmp)
        expect(rc == 0, f"compile divmod -O2: rc={rc} err={err!r} out={out!r}")
        rc, out, err = run(exe, ["--no-mods", divmod_out], tmp)
        expect(rc == 0 and out == DIVMOD_FOLD_EXPECTED,
               f"run divmod -O2: rc={rc} out={out!r} err={err!r}")

        guard_src = os.path.join(tmp, "fold_float_guard.im")
        with open(guard_src, "w", encoding="utf-8") as f:
            f.write(FLOAT_GUARD_SOURCE)
        guard_ins = {}
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", f"-O{level}", guard_src], tmp)
            expect(rc == 0 and out == FLOAT_GUARD_EXPECTED,
                   f"float guard -O{level}: rc={rc} out={out!r} err={err!r}")
            guard_ins[level] = dump(exe, level, guard_src, tmp)
            expect(len(foldable_float_binary_patterns(guard_ins[level])) == 3 and
                   foldable_float_unary_patterns(guard_ins[level]) == [],
                   f"-O{level} folded a non-finite/zero float result")

        # A folded constant condition also drives the O1 branch fold and the
        # O2 unreachable-code removal, so the artifact still runs identically.
        fold_out = os.path.join(tmp, "fold_o2.inim")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", fold_src, fold_out], tmp)
        expect(rc == 0, f"compile fold -O2: rc={rc} err={err!r} out={out!r}")
        rc, out, err = run(exe, ["--no-mods", fold_out], tmp)
        expect(rc == 0 and out == FOLD_EXPECTED,
               f"run compiled fold -O2: rc={rc} out={out!r} err={err!r}")

        # 4. Debug sidecars are still emitted for optimized bytecode.
        dbg_out = os.path.join(tmp, "probe_dbg.inim")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", "--debug-info", src, dbg_out], tmp)
        expect(rc == 0, f"compile --debug-info -O2: rc={rc} err={err!r}")
        dbg = open(dbg_out + ".dbg", encoding="utf-8", errors="replace").read()
        expect("# block: main" in dbg and "# symbols" in dbg,
               f"debug sidecar missing blocks: {dbg[:200]!r}")
        dl = open(dbg_out + ".debug_line", "rb").read()
        expect(dl[4:6] == bytes([5, 0]) and len(dl) > 20,
               f"debug_line header invalid: {dl[:8]!r}")
        rc, run_out, run_err = run(exe, ["--no-mods", dbg_out], tmp)
        expect(rc == 0 and run_out == EXPECTED,
               f"run debug artifact: rc={rc} out={run_out!r} err={run_err!r}")

        # 5. AOT packaging embeds optimized bytecode and still executes.
        aot_out = os.path.join(tmp, "probe_o2.aot")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", "--aot", src, aot_out], tmp)
        expect(rc == 0, f"AOT compile -O2: rc={rc} err={err!r} out={out!r}")
        rc, run_out, run_err = run(aot_out, [], tmp)
        expect(rc == 0 and run_out == EXPECTED,
               f"run AOT artifact: rc={rc} out={run_out!r} err={run_err!r}")

        # 6. Invalid arguments fail loudly; wasm rejects non-default optimization.
        for args in (["-O3", src], ["-O9", src], ["--opt=3", src],
                     ["--opt=abc", src], ["-O", src], ["--opt"]):
            rc, out, err = run(exe, ["--no-mods"] + args, tmp)
            expect(rc == 2, f"invalid {args}: rc={rc} out={out!r} err={err!r}")
            expect("optimization level" in err or "--opt expects 0, 1 or 2" in err,
                   f"invalid {args}: unclear error {err!r}")
        rc, out, err = run(
            exe, ["--no-mods", "-O1", "compile", "--abi-target", "wasm",
                  src, os.path.join(tmp, "w.wasm")], tmp)
        expect(rc == 2 and "wasm target" in err,
               f"-O1 wasm target: rc={rc} out={out!r} err={err!r}")

        # 7. Help advertises the optimization option.
        rc, out, err = run(exe, ["--help"], tmp)
        expect(rc == 0, f"--help: rc={rc} err={err!r}")
        expect("-O0|-O1|-O2|--opt=0|1|2" in out, f"help lacks -O: {out!r}")

    print("compile opt: ok")


if __name__ == "__main__":
    main()
