#ifndef DESUGAR_MOD_H
#define DESUGAR_MOD_H

#include "vm.h"
#include "lexer/lexer.h"

/* CLI: inimerse --desugar in.im out.im (out optional: stdout) */
int desugar_file(const char *in, const char *out);

/* The same rewrite, applied to a whole source buffer in memory.
   Added for `run --desugar`: the sugar rules the CLI already had were
   reachable only through that one flag, so a program containing `say@chat`
   parsed as a syntax error under `run` while the identical file desugared
   and ran fine two commands later.  Returns a newly allocated string the
   caller owns, or NULL on allocation failure. */
char *desugar_source(const char *src);

/* Same rewrite as desugar_source(), but also returns a position map from
   every output byte back to the original source line/column (and the original
   source EOF position).  `*out_map` is set to a newly allocated map owned by
   the caller and released with desugar_map_free(); on failure it is NULL. */
char *desugar_source_mapped(const char *src, DesugarMap **out_map);
void desugar_map_free(DesugarMap *map);
void desugar_mod_register(VM *vm);

#endif
