#ifndef INIMERSE_TYPESET_EVAL_H
#define INIMERSE_TYPESET_EVAL_H

#include "typeset.h"

/* Forward-declared so this header does not drag the whole AST into callers. */
struct Expr;

/* Evaluate a set expression whose value is known at compile time, or NULL when
   it is not.  NULL is a normal answer: most set expressions today depend on
   values that only exist at run time, and this function must not guess.

   This is the first consumer of src/types/typeset.c -- see typeset_eval.c for
   why that matters (DECFY_DESIGN 3.7: the algebra was 248 lines with zero
   callers while the VM ran a second copy of the same semantics). */
ImTypeSet *im_compile_time_set(const struct Expr *e);

/* The cardinality the compile-time set reports, formatted, for a diagnostic
   line: "infinite", "0", "3", or "unknown" when the expression is not static.
   Points at a static buffer -- copy it if you need to keep it. */
const char *im_compile_time_set_says(const struct Expr *e);

/* Compile-time named types.  A `type Byte = [0~255]` declaration resolves to a
   set; a later `x: Byte = 42` names it.  The compiler installs each name here
   once, before compiling the binds that use it, and clears the table at the
   start of a compile: the table is state of ONE compile, not a registry. */
void im_typeset_named_types_set(const char *name, ImTypeSet *set);
void im_typeset_named_types_clear(void);

#endif
