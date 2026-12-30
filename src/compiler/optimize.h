#ifndef INIMERSE_OPTIMIZE_H
#define INIMERSE_OPTIMIZE_H

#include "bytecode.h"

/* Optimization levels accepted by -O0/-O1/-O2 and --opt=0|1|2. */
#define INIM_OPT_LEVEL_DEFAULT 0
#define INIM_OPT_LEVEL_MAX     2

typedef struct BytecodeOptimizeStats {
    int instructions_before;
    int instructions_after;
    int const_branches_folded;
    int const_ops_folded;
    int branches_removed;
    int jumps_removed;
    int jumps_threaded;
    int unreachable_removed;
} BytecodeOptimizeStats;

/* Optimize a compiled module in place.  Returns 0 on success, -1 on an
   invalid level or allocation failure (the module is left untouched when an
   allocation fails before compaction).  Level 0 is a no-op. */
int bytecode_optimize(Bytecode *bc, int level);

/* Same, also filling *stats (if non-NULL) with per-module totals. */
int bytecode_optimize_with_stats(Bytecode *bc, int level, BytecodeOptimizeStats *stats);

#endif
