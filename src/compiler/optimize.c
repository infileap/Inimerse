/* Bytecode optimizer for the register VM.
 *
 * The passes are deliberately local and conservative:
 *   O1: fold a conditional whose condition was just loaded as a constant,
 *       drop the unreachable branch, and drop jumps that land on the next
 *       instruction.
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
    return (int)op >= 0 && (int)op <= (int)OP_LOADK_I64 && (int)op != 29;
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
    dst->branches_removed += src->branches_removed;
    dst->jumps_removed += src->jumps_removed;
    dst->jumps_threaded += src->jumps_threaded;
    dst->unreachable_removed += src->unreachable_removed;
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
