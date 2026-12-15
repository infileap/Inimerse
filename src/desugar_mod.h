#ifndef DESUGAR_MOD_H
#define DESUGAR_MOD_H

#include "vm.h"

/* CLI: inimerse --desugar in.im out.im (out optional: stdout) */
int desugar_file(const char *in, const char *out);

/* The same rewrite, applied to a whole source buffer in memory.
   Added for `run --desugar`: the sugar rules the CLI already had were
   reachable only through that one flag, so a program containing `say@chat`
   parsed as a syntax error under `run` while the identical file desugared
   and ran fine two commands later.  Returns a newly allocated string the
   caller owns, or NULL on allocation failure. */
char *desugar_source(const char *src);
void desugar_mod_register(VM *vm);

#endif
