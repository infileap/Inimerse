/* Bytecode optimizer for the register VM.
 *
 * The passes are deliberately local and conservative:
 *   O1: fold an int/i64/bool-literal arithmetic/comparison/negation/not/and/or whose
 *       operands were just loaded as integer constants, fold a finite
 *       float-literal arithmetic/comparison/negation whose operands were just
 *       loaded, fold an exact int division and int modulo, fold adjacent
 *       string-literal concatenation, comparisons and constant in-range
 *       indexing, fold fully literal integer/float OP_CONCAT chains (up to 69
 *       operands), fold a
 *       conditional whose condition was just loaded as a
 *       constant, drop the unreachable branch, and drop jumps that land on
 *       the next instruction.
 *   O2: additionally thread jumps through unconditional jumps and delete
 *       straight-line code after an unconditional jump until the next
 *       control-flow entry point.
 *
 * Every rewrite remaps absolute targets (JUMP*, TRY entries, labels used by
 * the debugger, debug line entries) and protects every entry point from
 * deletion.  THREAD_GOTO targets live in another bytecode block; the root
 * driver protects those offsets and rewrites the operands after the thread
 * bodies have been compacted.  Functions, threads and nested blocks are all
 * traversed recursively.
 */
#include "optimize.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

static int is_conditional(OpCode op) {
    return op == OP_JUMP_IF_FALSE || op == OP_JUMP_IF_TRUE;
}

static int is_branch(OpCode op) {
    return op == OP_JUMP || is_conditional(op);
}

static int is_known_opcode(OpCode op) {
    /* 29 is the retired OP_POP_REG hole in the opcode ABI. */
    return (int)op >= 0 && (int)op <= (int)OP_FLOOR_DIV && (int)op != 29;
}

static int make_identity_map(const Bytecode *bc, int **out_map) {
    int n = bc->count;
    if (n < 0) n = 0;
    int *m = (int *)malloc((size_t)(n + 1) * sizeof(int));
    if (!m) return -1;
    for (int i = 0; i <= n; i++) m[i] = i;
    if (out_map) *out_map = m; else free(m);
    return 0;
}

/* Truthiness of a LOADK immediately dominating a conditional.  Returns 1
   (and sets *truth) only when the loaded value is known from the opcode and
   the pool index is valid.  Strings are always truthy in the VM
   (vm_truthy: default branch). */
static int loadk_truthiness(const Bytecode *bc, const RegInstruction *ins, int *truth) {
    switch (ins->op) {
        case OP_LOADK_BOOL:
            *truth = ins->r2 != 0;
            return 1;
        case OP_LOADK_INT:
            *truth = ins->r2 != 0;
            return 1;
        case OP_LOADK_I64:
            *truth = (ins->r2 != 0 || ins->r3 != 0);
            return 1;
        case OP_LOADK_FLOAT:
            if (ins->r2 < 0 || ins->r2 >= bc->float_count) return 0;
            *truth = bc->float_pool[ins->r2] != 0.0;
            return 1;
        case OP_LOADK_STRING:
            *truth = 1;
            return 1;
        default:
            return 0;
    }
}

static void add_stats(BytecodeOptimizeStats *dst, const BytecodeOptimizeStats *src) {
    if (!dst || !src) return;
    dst->instructions_before += src->instructions_before;
    dst->instructions_after += src->instructions_after;
    dst->const_branches_folded += src->const_branches_folded;
    dst->const_ops_folded += src->const_ops_folded;
    dst->branches_removed += src->branches_removed;
    dst->jumps_removed += src->jumps_removed;
    dst->jumps_threaded += src->jumps_threaded;
    dst->unreachable_removed += src->unreachable_removed;
}

/* Value of an integer literal instruction.  OP_LOADK_INT sign-extends its
   int32 operand; OP_LOADK_I64 keeps two unsigned halves.  Only integer
   literals are accepted: bool/float/string operands have different VM
   coercion paths and are deliberately left alone. */
/* Integer value of an exact int/i64/bool literal.  The VM treats bool as an
   intlike 0/1 for arithmetic, equality and ordering, so folding those pairs
   through this helper preserves its result and overflow behavior. */
static int loadk_int_value(const RegInstruction *ins, long long *out) {
    if (ins->op == OP_LOADK_BOOL) {
        *out = ins->r2 != 0 ? 1 : 0;
        return 1;
    }
    if (ins->op == OP_LOADK_INT) {
        *out = (long long)ins->r2;
        return 1;
    }
    if (ins->op == OP_LOADK_I64) {
        *out = (long long)((unsigned long long)(unsigned int)ins->r2 |
                           ((unsigned long long)(unsigned int)ins->r3 << 32));
        return 1;
    }
    return 0;
}

/* Value of a float literal instruction.  The pool index is checked like
   loadk_truthiness does; malformed bytecode is left for the VM to reject. */
static int loadk_float_value(const Bytecode *bc, const RegInstruction *ins,
                             double *out) {
    if (ins->op != OP_LOADK_FLOAT) return 0;
    if (ins->r2 < 0 || ins->r2 >= bc->float_count) return 0;
    *out = bc->float_pool[ins->r2];
    return 1;
}

/* String literal value, with the same NULL-pool treatment as the VM. */
static int loadk_string_value(const Bytecode *bc, const RegInstruction *ins,
                              const char **out) {
    if (ins->op != OP_LOADK_STRING) return 0;
    if (ins->r2 < 0 || ins->r2 >= bc->string_count) return 0;
    *out = bc->string_pool[ins->r2] ? bc->string_pool[ins->r2] : "";
    return 1;
}

/* Write an integer or bool constant into the register the folded operation
   would have written.  Integer results outside int32 use OP_LOADK_I64 so the
   exact 64-bit value survives. */
static void set_int_const(RegInstruction *ins, long long value) {
    if (value < -2147483647LL - 1LL || value > 2147483647LL) {
        ins->op = OP_LOADK_I64;
        ins->r2 = (int)(unsigned int)(unsigned long long)value;
        ins->r3 = (int)(unsigned int)((unsigned long long)value >> 32);
    } else {
        ins->op = OP_LOADK_INT;
        ins->r2 = (int)value;
        ins->r3 = 0;
    }
}

static void set_bool_const(RegInstruction *ins, int value) {
    ins->op = OP_LOADK_BOOL;
    ins->r2 = value ? 1 : 0;
    ins->r3 = 0;
}

/* Write a float constant through the existing pool.  Callers only pass a
   finite, non-zero result: bytecode_add_float compares with ==, so folding to
   a zero could alias +0.0 with -0.0, and NaN/Inf would add pool entries the
   interpreter's own arithmetic never needs to serialize as a literal. */
static void set_float_const(Bytecode *bc, RegInstruction *ins, double value) {
    ins->op = OP_LOADK_FLOAT;
    ins->r2 = bytecode_add_float(bc, value);
    ins->r3 = 0;
}

/* Write a string constant through the existing pool.  The caller owns the
   temporary combined buffer; bytecode_add_string copies it. */
static void set_string_const(Bytecode *bc, RegInstruction *ins, const char *value) {
    ins->op = OP_LOADK_STRING;
    ins->r2 = bytecode_add_string(bc, value);
    ins->r3 = 0;
}

/* Optimize exactly one bytecode block's instruction stream, including its
   TRY table, labels and debug line table.  extra_incoming, when non-NULL,
   is an array of old_count flags marking offsets reachable from outside
   this block (THREAD_GOTO targets in a root thread). */
static int optimize_code(Bytecode *bc, int level,
                         const unsigned char *extra_incoming,
                         BytecodeOptimizeStats *stats, int **out_map) {
    int old_count = bc->count;
    if (old_count < 0) old_count = 0;
    if (old_count == 0) return make_identity_map(bc, out_map);

    int *incoming = (int *)calloc((size_t)old_count, sizeof(int));
    int *remove = (int *)calloc((size_t)old_count, sizeof(int));
    unsigned char *keep = (unsigned char *)calloc((size_t)old_count, sizeof(unsigned char));
    int *map = NULL;
    if (!incoming || !remove || !keep) {
        free(incoming); free(remove); free(keep);
        return -1;
    }

    incoming[0] = 1; /* block entry (main, function or thread start) */
    if (extra_incoming)
        for (int i = 0; i < old_count; i++)
            if (extra_incoming[i]) incoming[i] = 1;

    /* Every jump target, label, TRY boundary and dwarf/unknown instruction is
       an entry point that must survive compaction unchanged. */
    for (int i = 0; i < old_count; i++) {
        RegInstruction *ins = &bc->code[i];
        if (!is_known_opcode(ins->op)) incoming[i] = 1;
        if (ins->op == OP_TRY_START || ins->op == OP_TRY_END) incoming[i] = 1;
        if (is_branch(ins->op)) {
            int t = ins->r2;
            if (t >= 0 && t < old_count) incoming[t] = 1;
        }
    }
    for (int i = 0; i < bc->label_count; i++) {
        int off = bc->labels[i].off;
        if (off >= 0 && off < old_count) incoming[off] = 1;
    }
    for (int i = 0; i < bc->try_count; i++) {
        int offs[3] = { bc->try_entries[i].start_off, bc->try_entries[i].end_off,
                        bc->try_entries[i].catch_off };
        for (int k = 0; k < 3; k++)
            if (offs[k] >= 0 && offs[k] < old_count) incoming[offs[k]] = 1;
    }

    BytecodeOptimizeStats local;
    memset(&local, 0, sizeof(local));
    local.instructions_before = old_count;

    /* O1: fold an integer-literal operation into a constant load.  The
       operands must be the two immediately preceding literal loads (with no
       control-flow entry into the operation or the second load), so their
       runtime values are known on every path.  Only operations whose int
       semantics are exact and side-effect-free are folded: overflow, division
       by zero and mixed int/bool/float/string coercions keep the original
       instruction, and therefore the original throw or result type. */
    if (level >= 1) {
        for (int i = 0; i < old_count; i++) {
            RegInstruction *ins = &bc->code[i];
            if (remove[i] || incoming[i]) continue;
            if (ins->op == OP_NEG || ins->op == OP_NOT || ins->op == OP_IS_NIL) {
                if (i < 1) continue;
                RegInstruction *load = &bc->code[i - 1];
                if (ins->op == OP_IS_NIL) {
                    int non_nil_literal = load->op == OP_LOADK_INT ||
                        load->op == OP_LOADK_FLOAT ||
                        load->op == OP_LOADK_STRING ||
                        load->op == OP_LOADK_BOOL ||
                        load->op == OP_LOADK_I64;
                    if (non_nil_literal && load->r1 == ins->r2) {
                        set_bool_const(ins, 0);
                        local.const_ops_folded++;
                    }
                    continue;
                }
                if (ins->op == OP_NOT) {
                    int truth;
                    if (load->r1 == ins->r2 &&
                        loadk_truthiness(bc, load, &truth)) {
                        set_bool_const(ins, truth ? 0 : 1);
                        local.const_ops_folded++;
                    }
                    continue;
                }
                if (ins->op == OP_NEG && load->r1 == ins->r2) {
                    double fa;
                    if (loadk_float_value(bc, load, &fa)) {
                        double r = -fa;
                        if (isfinite(fa) && isfinite(r) && r != 0.0) {
                            set_float_const(bc, ins, r);
                            local.const_ops_folded++;
                        }
                        continue; /* a float load cannot take the int path */
                    }
                }
                if (ins->op == OP_NEG && load->r1 == ins->r2 &&
                    load->op == OP_LOADK_BOOL) {
                    int truth = 0;
                    if (loadk_truthiness(bc, load, &truth)) {
                        set_int_const(ins, truth ? -1 : 0);
                        local.const_ops_folded++;
                        continue;
                    }
                }
                long long a;
                if (load->r1 != ins->r2 || !loadk_int_value(load, &a)) continue;
                if (ins->op == OP_NEG) {
                    long long r;
                    if (__builtin_sub_overflow(0LL, a, &r)) continue;
                    set_int_const(ins, r);
                } else {
                    set_bool_const(ins, a == 0 ? 1 : 0);
                }
                local.const_ops_folded++;
                continue;
            }
            if (ins->op == OP_EQK || ins->op == OP_NEQK) {
                if (i < 1) continue;
                RegInstruction *load = &bc->code[i - 1];
                const char *left = NULL, *right = NULL;
                if (load->r1 != ins->r2 ||
                    !loadk_string_value(bc, load, &left)) continue;
                if (ins->r3 < 0 || ins->r3 >= bc->string_count) continue;
                right = bc->string_pool[ins->r3] ? bc->string_pool[ins->r3] : "";
                int eq = strcmp(left, right) == 0;
                set_bool_const(ins, ins->op == OP_EQK ? eq : !eq);
                local.const_ops_folded++;
                continue;
            }
            if ((ins->op == OP_LT || ins->op == OP_GT ||
                 ins->op == OP_LE || ins->op == OP_GE) &&
                i >= 2 && !incoming[i - 1]) {
                RegInstruction *la = &bc->code[i - 2];
                RegInstruction *lb = &bc->code[i - 1];
                const char *sa = NULL, *sb = NULL;
                if (la->r1 != lb->r1 && la->r1 == ins->r2 &&
                    lb->r1 == ins->r3 &&
                    loadk_string_value(bc, la, &sa) &&
                    loadk_string_value(bc, lb, &sb)) {
                    int cmp = strcmp(sa, sb);
                    int truth = 0;
                    if (ins->op == OP_LT) truth = cmp < 0;
                    else if (ins->op == OP_GT) truth = cmp > 0;
                    else if (ins->op == OP_LE) truth = cmp <= 0;
                    else truth = cmp >= 0;
                    set_bool_const(ins, truth);
                    local.const_ops_folded++;
                    continue;
                }
            }
            if (ins->op == OP_INDEX_GET && i >= 1 && !incoming[i - 1]) {
                RegInstruction *lb = &bc->code[i - 1];
                long long idx64 = 0;
                const char *s = NULL;
                if (lb->r1 == ins->r3 && loadk_int_value(lb, &idx64) &&
                    i >= 2) {
                    RegInstruction *la = &bc->code[i - 2];
                    if (la->r1 != lb->r1 && la->r1 == ins->r2 &&
                        loadk_string_value(bc, la, &s)) {
                        /* positive / zero literal: directly adjacent form */
                    }
                    if (s == NULL && idx64 < 0 && i >= 3 &&
                        !incoming[i - 2]) {
                        /* negative literal: LOADK_STRING, dead LOADK_INT(abs),
                           then the folded NEG result overwriting the same
                           register; fold only when that dead load is not a
                           control-flow entry. */
                        RegInstruction *ls = &bc->code[i - 3];
                        RegInstruction *dead = &bc->code[i - 2];
                        if (ls->r1 != lb->r1 && ls->r1 == ins->r2 &&
                            dead->r1 == lb->r1 &&
                            (dead->op == OP_LOADK_INT ||
                             dead->op == OP_LOADK_I64) &&
                            loadk_string_value(bc, ls, &s)) {
                            /* s is the literal, idx64 is the folded -n */
                        }
                    }
                }
                if (s != NULL) {
                    int len = (int)strlen(s);
                    if (idx64 >= -len && idx64 < len) {
                        int idx = idx64 < 0 ? len + (int)idx64 : (int)idx64;
                        char buf[2] = { s[idx], '\0' };
                        set_string_const(bc, ins, buf);
                        local.const_ops_folded++;
                        continue;
                    }
                }
            }
            if (ins->op == OP_ADD && i >= 2 && !incoming[i - 1]) {
                RegInstruction *la = &bc->code[i - 2];
                RegInstruction *lb = &bc->code[i - 1];
                const char *sa = NULL, *sb = NULL;
                if (la->r1 != lb->r1 && la->r1 == ins->r2 &&
                    lb->r1 == ins->r3 &&
                    loadk_string_value(bc, la, &sa) &&
                    loadk_string_value(bc, lb, &sb)) {
                    size_t la_len = strlen(sa), lb_len = strlen(sb);
                    char *joined = (char *)malloc(la_len + lb_len + 1);
                    if (joined) {
                        memcpy(joined, sa, la_len);
                        memcpy(joined + la_len, sb, lb_len + 1);
                        set_string_const(bc, ins, joined);
                        free(joined);
                        local.const_ops_folded++;
                        continue;
                    }
                }
            }
            if (ins->op == OP_CONCAT && ins->r3 >= 3 && ins->r3 < 70 &&
                ins->r2 >= 0) {
                int first = ins->r2, n = ins->r3;
                long long vals[70];
                int pos = i - 1, foldable = 1;
                for (int k = n - 1; k >= 0; k--) {
                    if (pos < 0) { foldable = 0; break; }
                    int slot = first + k;
                    RegInstruction *e = &bc->code[pos];
                    long long v = 0;
                    if ((e->op == OP_LOADK_INT || e->op == OP_LOADK_I64) &&
                        e->r1 == slot && loadk_int_value(e, &v)) {
                        if (remove[pos] || (k > 0 && incoming[pos])) {
                            foldable = 0;
                            break;
                        }
                        pos--;
                    } else if (e->op == OP_MOV && e->r1 == slot && pos > 0) {
                        RegInstruction *load = &bc->code[pos - 1];
                        if (remove[pos] || incoming[pos] || remove[pos - 1] ||
                            (k > 0 && incoming[pos - 1]) ||
                            (load->op != OP_LOADK_INT &&
                             load->op != OP_LOADK_I64) ||
                            load->r1 != e->r2 ||
                            !loadk_int_value(load, &v)) {
                            foldable = 0;
                            break;
                        }
                        pos -= 2;
                    } else {
                        foldable = 0;
                        break;
                    }
                    vals[k] = v;
                }
                if (foldable) {
                    long long acc = vals[0];
                    for (int k = 1; k < n; k++) {
                        if (__builtin_add_overflow(acc, vals[k], &acc)) {
                            foldable = 0;
                            break;
                        }
                    }
                    if (foldable) {
                        set_int_const(ins, acc);
                        local.const_ops_folded++;
                        continue;
                    }
                }
            }
            if (ins->op == OP_CONCAT && ins->r3 >= 3 && ins->r3 < 70 &&
                ins->r2 >= 0) {
                int first = ins->r2, n = ins->r3;
                double vals[70];
                int pos = i - 1, foldable = 1;
                for (int k = n - 1; k >= 0; k--) {
                    if (pos < 0) { foldable = 0; break; }
                    int slot = first + k;
                    RegInstruction *e = &bc->code[pos];
                    double v = 0.0;
                    if (e->op == OP_LOADK_FLOAT && e->r1 == slot &&
                        loadk_float_value(bc, e, &v)) {
                        if (remove[pos] || (k > 0 && incoming[pos])) {
                            foldable = 0;
                            break;
                        }
                        pos--;
                    } else if (e->op == OP_MOV && e->r1 == slot && pos > 0) {
                        RegInstruction *load = &bc->code[pos - 1];
                        if (remove[pos] || incoming[pos] || remove[pos - 1] ||
                            (k > 0 && incoming[pos - 1]) ||
                            load->op != OP_LOADK_FLOAT ||
                            load->r1 != e->r2 ||
                            !loadk_float_value(bc, load, &v)) {
                            foldable = 0;
                            break;
                        }
                        pos -= 2;
                    } else {
                        foldable = 0;
                        break;
                    }
                    vals[k] = v;
                }
                if (foldable) {
                    double acc = vals[0];
                    for (int k = 1; k < n; k++) {
                        double r = acc + vals[k];
                        if (!isfinite(acc) || !isfinite(vals[k]) ||
                            !isfinite(r) || r == 0.0) {
                            foldable = 0;
                            break;
                        }
                        acc = r;
                    }
                    if (foldable) {
                        set_float_const(bc, ins, acc);
                        local.const_ops_folded++;
                        continue;
                    }
                }
            }
            if (ins->op != OP_ADD && ins->op != OP_SUB && ins->op != OP_MUL &&
                ins->op != OP_DIV && ins->op != OP_FLOOR_DIV && ins->op != OP_MOD &&
                ins->op != OP_EQ && ins->op != OP_NEQ && ins->op != OP_LT &&
                ins->op != OP_GT && ins->op != OP_LE && ins->op != OP_GE &&
                ins->op != OP_AND && ins->op != OP_OR)
                continue;
            if (i < 2 || incoming[i - 1]) continue;
            RegInstruction *la = &bc->code[i - 2];
            RegInstruction *lb = &bc->code[i - 1];
            long long a, b;
            if (la->r1 == lb->r1) continue; /* the second load overwrote the first */
            if (la->r1 != ins->r2 || lb->r1 != ins->r3) continue;
            if (ins->op == OP_FLOOR_DIV) {
                int int_a = loadk_int_value(la, &a);
                int int_b = loadk_int_value(lb, &b);
                if (int_a && int_b) {
                    if (b == 0) continue; /* keep the VM's division_by_zero */
                    if (a == (-9223372036854775807LL - 1) && b == -1) {
                        set_float_const(bc, ins, (double)a / (double)b);
                        local.const_ops_folded++;
                        continue;
                    }
                    long long q = a / b;
                    if (a % b != 0 && ((a < 0) != (b < 0))) q--;
                    set_int_const(ins, q);
                    local.const_ops_folded++;
                    continue;
                }
                double fa = 0.0, fb = 0.0;
                int have_fa = int_a || loadk_float_value(bc, la, &fa);
                int have_fb = int_b || loadk_float_value(bc, lb, &fb);
                if (have_fa && have_fb) {
                    if (int_a) fa = (double)a;
                    if (int_b) fb = (double)b;
                    if (isfinite(fa) && isfinite(fb) && fb != 0.0) {
                        double r = floor(fa / fb);
                        if (isfinite(r) && r != 0.0) {
                            set_float_const(bc, ins, r);
                            local.const_ops_folded++;
                        }
                    }
                }
                continue;
            }
            if (ins->op == OP_DIV || ins->op == OP_MOD) {
                int int_a = loadk_int_value(la, &a);
                int int_b = loadk_int_value(lb, &b);
                if (int_a && int_b) {
                    if (b == 0) continue; /* keep the VM's division_by_zero */
                    if (ins->op == OP_MOD) {
                        set_int_const(ins, b == -1 ? 0 : a % b);
                        local.const_ops_folded++;
                        continue;
                    }
                    if (b != -1 && a % b == 0) {
                        set_int_const(ins, a / b);
                        local.const_ops_folded++;
                        continue;
                    }
                    double r = (double)a / (double)b;
                    if (isfinite(r) && r != 0.0) {
                        set_float_const(bc, ins, r);
                        local.const_ops_folded++;
                    }
                    continue;
                }
                if (ins->op == OP_DIV) {
                    double fa = 0.0, fb = 0.0;
                    int have_fa = int_a || loadk_float_value(bc, la, &fa);
                    int have_fb = int_b || loadk_float_value(bc, lb, &fb);
                    if (have_fa && have_fb) {
                        if (int_a) fa = (double)a;
                        if (int_b) fb = (double)b;
                        if (isfinite(fa) && isfinite(fb) && fb != 0.0) {
                            double r = fa / fb;
                            if (isfinite(r) && r != 0.0) {
                                set_float_const(bc, ins, r);
                                local.const_ops_folded++;
                            }
                        }
                    }
                }
                continue;
            }
            if (ins->op == OP_ADD || ins->op == OP_SUB || ins->op == OP_MUL ||
                ins->op == OP_EQ || ins->op == OP_NEQ || ins->op == OP_LT ||
                ins->op == OP_GT || ins->op == OP_LE || ins->op == OP_GE) {
                double fa, fb;
                if (loadk_float_value(bc, la, &fa) &&
                    loadk_float_value(bc, lb, &fb) &&
                    isfinite(fa) && isfinite(fb)) {
                    double r = 0.0;
                    int folded = 0, br = 0;
                    switch (ins->op) {
                        case OP_ADD: r = fa + fb; folded = isfinite(r) && r != 0.0; break;
                        case OP_SUB: r = fa - fb; folded = isfinite(r) && r != 0.0; break;
                        case OP_MUL: r = fa * fb; folded = isfinite(r) && r != 0.0; break;
                        case OP_EQ:  br = (fa == fb); folded = 1; break;
                        case OP_NEQ: br = (fa != fb); folded = 1; break;
                        case OP_LT:  br = (fa < fb); folded = 1; break;
                        case OP_GT:  br = (fa > fb); folded = 1; break;
                        case OP_LE:  br = (fa <= fb); folded = 1; break;
                        case OP_GE:  br = (fa >= fb); folded = 1; break;
                        default: break;
                    }
                    if (folded) {
                        if (ins->op == OP_ADD || ins->op == OP_SUB || ins->op == OP_MUL)
                            set_float_const(bc, ins, r);
                        else
                            set_bool_const(ins, br);
                        local.const_ops_folded++;
                        continue;
                    }
                }
            }
            if ((ins->op == OP_EQ || ins->op == OP_NEQ) &&
                la->op == OP_LOADK_BOOL && lb->op == OP_LOADK_BOOL) {
                int eq = (la->r2 != 0) == (lb->r2 != 0);
                set_bool_const(ins, ins->op == OP_EQ ? eq : !eq);
                local.const_ops_folded++;
                continue;
            }
            if (!loadk_int_value(la, &a) || !loadk_int_value(lb, &b)) continue;
            int have_int = 0, have_bool = 0;
            long long r = 0;
            int br = 0;
            switch (ins->op) {
                case OP_ADD:
                    if (!__builtin_add_overflow(a, b, &r)) have_int = 1;
                    break;
                case OP_SUB:
                    if (!__builtin_sub_overflow(a, b, &r)) have_int = 1;
                    break;
                case OP_MUL:
                    if (!__builtin_mul_overflow(a, b, &r)) have_int = 1;
                    break;
                case OP_EQ:  have_bool = 1; br = (a == b); break;
                case OP_NEQ: have_bool = 1; br = (a != b); break;
                case OP_LT:  have_bool = 1; br = (a < b); break;
                case OP_GT:  have_bool = 1; br = (a > b); break;
                case OP_LE:  have_bool = 1; br = (a <= b); break;
                case OP_GE:  have_bool = 1; br = (a >= b); break;
                case OP_AND: have_bool = 1; br = (a != 0 && b != 0); break;
                case OP_OR:  have_bool = 1; br = (a != 0 || b != 0); break;
                default: break;
            }
            if (have_int) set_int_const(ins, r);
            else if (have_bool) set_bool_const(ins, br);
            else continue; /* overflow: leave the throw to the VM */
            local.const_ops_folded++;
        }
    }

    /* O1: fold a constant-condition branch that is only reachable by
       fallthrough from its immediate LOADK producer. */
    if (level >= 1) {
        for (int i = 1; i < old_count; i++) {
            RegInstruction *ins = &bc->code[i];
            if (!is_conditional(ins->op)) continue;
            if (incoming[i]) continue; /* another path may enter without the LOADK */
            RegInstruction *prev = &bc->code[i - 1];
            if (prev->r1 != ins->r1) continue;
            int truth = 0;
            if (!loadk_truthiness(bc, prev, &truth)) continue;
            /* OP_JUMP_IF_TRUE branches when truthy; OP_JUMP_IF_FALSE branches
               when falsy.  A taken branch becomes OP_JUMP; an untaken branch
               is pure and disappears. */
            int taken = (ins->op == OP_JUMP_IF_TRUE) ? truth : !truth;
            if (taken) {
                ins->op = OP_JUMP; /* always taken */
                local.const_branches_folded++;
            } else {
                remove[i] = 1;      /* never taken: fallthrough is the only edge */
                local.branches_removed++;
            }
        }
    }

    /* O1: short-circuit codegen separates the two literal loads of `and`/
       `or` with a conditional jump.  Branch folding above can turn that jump
       into a removed (untaken) instruction, exposing a new adjacent pair;
       fold those literal truthinesses in this second sweep too. */
    if (level >= 1) {
        for (int i = 0; i < old_count; i++) {
            RegInstruction *ins = &bc->code[i];
            if (remove[i] || incoming[i]) continue;
            if (ins->op != OP_AND && ins->op != OP_OR) continue;
            int ib = i - 1;
            while (ib >= 0 && remove[ib]) ib--;
            if (ib < 0 || incoming[ib]) continue;
            int ia = ib - 1;
            while (ia >= 0 && remove[ia]) ia--;
            if (ia < 0) continue;
            RegInstruction *la = &bc->code[ia];
            RegInstruction *lb = &bc->code[ib];
            if (la->r1 == lb->r1) continue;
            if (la->r1 != ins->r2 || lb->r1 != ins->r3) continue;
            int ta, tb;
            if (!loadk_truthiness(bc, la, &ta) ||
                !loadk_truthiness(bc, lb, &tb)) continue;
            set_bool_const(ins, ins->op == OP_AND ? (ta && tb) : (ta || tb));
            local.const_ops_folded++;
        }
    }

    /* O2: thread jumps through unconditional jumps.  Targets are followed
       without ever crossing a jump that was itself folded away. */
    if (level >= 2) {
        for (int i = 0; i < old_count; i++) {
            RegInstruction *ins = &bc->code[i];
            if (remove[i] || !is_branch(ins->op)) continue;
            int t = ins->r2;
            int changed = 0;
            int steps = 0;
            while (t >= 0 && t < old_count && !remove[t] &&
                   bc->code[t].op == OP_JUMP && steps < old_count) {
                int nt = bc->code[t].r2;
                if (nt == t || nt < 0 || nt >= old_count) break;
                if (nt == i) break; /* closing a cycle onto this branch is not a gain */
                t = nt;
                changed = 1;
                steps++;
            }
            if (changed && t != ins->r2) {
                ins->r2 = t;
                local.jumps_threaded++;
            }
        }
    }

    /* O1: a jump to the very next instruction is a no-op.  Conditional
       jumps there are also pure: truthiness has no side effects.  Only
       remove an instruction no other edge enters. */
    if (level >= 1) {
        for (int i = 0; i + 1 < old_count; i++) {
            RegInstruction *ins = &bc->code[i];
            if (remove[i] || incoming[i]) continue;
            if (!is_branch(ins->op)) continue;
            if (ins->r2 == i + 1) {
                remove[i] = 1;
                local.jumps_removed++;
            }
        }
    }

    /* O2: straight-line code after an unconditional jump is unreachable
       until the next entry point (a target, label or TRY boundary). */
    if (level >= 2) {
        for (int i = 0; i < old_count; i++) {
            if (remove[i]) continue;
            if (bc->code[i].op != OP_JUMP) continue;
            for (int j = i + 1; j < old_count && !incoming[j]; j++) {
                if (!remove[j]) {
                    remove[j] = 1;
                    local.unreachable_removed++;
                }
            }
        }
    }

    map = (int *)malloc((size_t)(old_count + 1) * sizeof(int));
    if (!map) {
        free(incoming); free(remove); free(keep);
        return -1;
    }
    int new_count = 0;
    for (int i = 0; i < old_count; i++) {
        if (remove[i]) {
            map[i] = new_count;
        } else {
            keep[i] = 1;
            map[i] = new_count++;
            if (new_count - 1 != i) bc->code[new_count - 1] = bc->code[i];
        }
    }
    map[old_count] = new_count;
    bc->count = new_count;
    local.instructions_after = new_count;

    /* Remap absolute instruction targets in the compacted stream. */
    for (int i = 0; i < new_count; i++) {
        RegInstruction *ins = &bc->code[i];
        if (!is_branch(ins->op)) continue;
        int old = ins->r2;
        if (old >= 0 && old <= old_count) ins->r2 = map[old];
    }
    for (int i = 0; i < bc->try_count; i++) {
        TryEntry *te = &bc->try_entries[i];
        int *vals[3] = { &te->start_off, &te->end_off, &te->catch_off };
        for (int k = 0; k < 3; k++) {
            int old = *vals[k];
            if (old >= 0 && old <= old_count) *vals[k] = map[old];
        }
    }
    for (int i = 0; i < bc->label_count; i++) {
        int old = bc->labels[i].off;
        if (old >= 0 && old <= old_count) bc->labels[i].off = map[old];
    }
    if (bc->dbg_lines) {
        int out = 0;
        for (int i = 0; i < bc->dbg_count; i++) {
            int old = bc->dbg_lines[i].off;
            int line = bc->dbg_lines[i].line;
            if (old >= 0 && old < old_count) {
                if (keep[old]) bc->dbg_lines[out++] = (struct DbgLineEntry){ map[old], line };
            } else if (old == old_count) {
                bc->dbg_lines[out++] = (struct DbgLineEntry){ new_count, line };
            } else {
                bc->dbg_lines[out++] = (struct DbgLineEntry){ old, line };
            }
        }
        bc->dbg_count = out;
    }

    free(incoming);
    free(remove);
    free(keep);
    add_stats(stats, &local);
    if (out_map) *out_map = map; else free(map);
    return 0;
}

static int optimize_tree(Bytecode *bc, int level, const unsigned char *extra_incoming,
                         BytecodeOptimizeStats *stats, int depth, int **out_map);

static int optimize_children(Bytecode *bc, int level, BytecodeOptimizeStats *stats, int depth) {
    for (int i = 0; i < bc->func_count && i < 1024; i++) {
        if (!bc->funcs[i]) continue;
        if (optimize_tree(bc->funcs[i], level, NULL, stats, depth + 1, NULL) != 0)
            return -1;
    }
    for (int i = 0; i < bc->thread_count && i < 32; i++) {
        if (!bc->threads[i]) continue;
        if (optimize_tree(bc->threads[i], level, NULL, stats, depth + 1, NULL) != 0)
            return -1;
    }
    return 0;
}

static int optimize_tree(Bytecode *bc, int level, const unsigned char *extra_incoming,
                         BytecodeOptimizeStats *stats, int depth, int **out_map) {
    if (!bc) return 0;
    if (depth > 64) { /* degenerate/cyclic structures: leave the block intact */
        return out_map ? make_identity_map(bc, out_map) : 0;
    }
    if (optimize_children(bc, level, stats, depth) != 0) return -1;
    return optimize_code(bc, level, extra_incoming, stats, out_map);
}

/* Mark every root-thread offset named by a THREAD_GOTO anywhere in the
   module (root, functions, threads, nested blocks). */
static void mark_thread_gotos(Bytecode *bc, Bytecode *root,
                              unsigned char **protect, int nthreads, int depth) {
    if (!bc || depth > 64) return;
    for (int i = 0; i < bc->count; i++) {
        RegInstruction *ins = &bc->code[i];
        if (ins->op != OP_THREAD_GOTO) continue;
        int t = ins->r1, off = ins->r2;
        if (t < 0 || t >= nthreads || !protect[t] || !root->threads[t]) continue;
        if (off >= 0 && off < root->threads[t]->count) protect[t][off] = 1;
    }
    for (int i = 0; i < bc->func_count && i < 1024; i++)
        if (bc->funcs[i]) mark_thread_gotos(bc->funcs[i], root, protect, nthreads, depth + 1);
    for (int i = 0; i < bc->thread_count && i < 32; i++)
        if (bc->threads[i]) mark_thread_gotos(bc->threads[i], root, protect, nthreads, depth + 1);
}

/* Rewrite THREAD_GOTO operands after the root threads were compacted. */
static void remap_thread_gotos(Bytecode *bc, int nthreads, int **maps,
                               const int *old_counts, int depth) {
    if (!bc || depth > 64) return;
    for (int i = 0; i < bc->count; i++) {
        RegInstruction *ins = &bc->code[i];
        if (ins->op != OP_THREAD_GOTO) continue;
        int t = ins->r1, off = ins->r2;
        if (t < 0 || t >= nthreads || !maps[t]) continue;
        if (off >= 0 && off <= old_counts[t]) ins->r2 = maps[t][off];
    }
    for (int i = 0; i < bc->func_count && i < 1024; i++)
        if (bc->funcs[i]) remap_thread_gotos(bc->funcs[i], nthreads, maps, old_counts, depth + 1);
    for (int i = 0; i < bc->thread_count && i < 32; i++)
        if (bc->threads[i]) remap_thread_gotos(bc->threads[i], nthreads, maps, old_counts, depth + 1);
}

static int optimize_root(Bytecode *root, int level, BytecodeOptimizeStats *stats) {
    int nthreads = root->thread_count;
    if (nthreads < 0) nthreads = 0;
    if (nthreads > 32) nthreads = 32;
    unsigned char **protect = (unsigned char **)calloc((size_t)nthreads, sizeof(*protect));
    int **maps = (int **)calloc((size_t)nthreads, sizeof(*maps));
    int *old_counts = (int *)calloc((size_t)nthreads, sizeof(int));
    if ((!protect || !maps || !old_counts) && nthreads > 0) {
        free(protect); free(maps); free(old_counts);
        return -1;
    }
    for (int t = 0; t < nthreads; t++) {
        if (!root->threads[t]) continue;
        int n = root->threads[t]->count;
        if (n < 0) n = 0;
        protect[t] = (unsigned char *)calloc((size_t)(n > 0 ? n : 1), 1);
        if (!protect[t]) {
            for (int k = 0; k < t; k++) free(protect[k]);
            free(protect); free(maps); free(old_counts);
            return -1;
        }
        old_counts[t] = n;
    }
    mark_thread_gotos(root, root, protect, nthreads, 0);

    int rc = 0;
    for (int t = 0; t < nthreads && rc == 0; t++) {
        if (!root->threads[t]) continue;
        rc = optimize_tree(root->threads[t], level, protect[t], stats, 1, &maps[t]);
    }
    for (int i = 0; i < root->func_count && i < 1024 && rc == 0; i++) {
        if (!root->funcs[i]) continue;
        rc = optimize_tree(root->funcs[i], level, NULL, stats, 1, NULL);
    }
    if (rc == 0) rc = optimize_code(root, level, NULL, stats, NULL);
    if (rc == 0) remap_thread_gotos(root, nthreads, maps, old_counts, 0);

    for (int t = 0; t < nthreads; t++) {
        free(protect[t]);
        free(maps[t]);
    }
    free(protect); free(maps); free(old_counts);
    return rc;
}

static void count_tree(const Bytecode *bc, BytecodeOptimizeStats *stats, int depth) {
    if (!bc || depth > 64) return;
    stats->instructions_before += bc->count > 0 ? bc->count : 0;
    stats->instructions_after += bc->count > 0 ? bc->count : 0;
    for (int i = 0; i < bc->func_count && i < 1024; i++)
        if (bc->funcs[i]) count_tree(bc->funcs[i], stats, depth + 1);
    for (int i = 0; i < bc->thread_count && i < 32; i++)
        if (bc->threads[i]) count_tree(bc->threads[i], stats, depth + 1);
}

int bytecode_optimize_with_stats(Bytecode *bc, int level, BytecodeOptimizeStats *stats) {
    BytecodeOptimizeStats local;
    memset(&local, 0, sizeof(local));
    if (!bc || level < 0 || level > INIM_OPT_LEVEL_MAX) return -1;
    if (level == 0) {
        count_tree(bc, &local, 0);
        if (stats) *stats = local;
        return 0;
    }
    if (optimize_root(bc, level, &local) != 0) return -1;
    if (stats) *stats = local;
    return 0;
}

int bytecode_optimize(Bytecode *bc, int level) {
    return bytecode_optimize_with_stats(bc, level, NULL);
}
