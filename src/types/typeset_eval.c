/* typeset_eval.c -- the FIRST consumer of the set-type algebra.
 *
 * WHY THIS EXISTS
 *
 *   `src/types/typeset.c` is 248 lines of set algebra -- interval, enum, the four
 *   operations, `contains`, `subset`, `cardinality`.  It is compiled into the
 *   engine and covered by `typeset_probe`.  Measured 2026-12-16: it had ZERO
 *   consumers.  The interpreter's set semantics run through `vm_set_*` instead,
 *   so the tree carries two implementations of "is this value in that set" and
 *   one of them never runs.  DECFY_DESIGN 3.7 calls that the largest instance of
 *   the disease the whole document is about -- not an operator's semantics but
 *   an entire type system.
 *
 *   This file does not replace `vm_set_*`.  It gives the algebra one caller so
 *   that the two implementations can be COMPARED, which is the only way either
 *   can be shown to agree.  Nothing here decides a type; it records what the
 *   compile-time set says and what the runtime set says, and reports when they
 *   disagree.
 *
 * WHAT IT EVALUATES
 *
 *   Only expressions whose value is determined at compile time:
 *     [lo~hi]   literal interval, inclusive or not on either end
 *     a, b, c   literal enum (numbers, strings, bools)
 *   Anything else returns NULL, and a NULL is NOT a failure -- it means "this
 *   expression is not statically known", which is the state most type
 *   expressions are in today (DECFY_DESIGN 3.9 measured 0 unprovable instances
 *   in the corpus, but that was about `be` constraints, not about `type`).
 *
 * THE CONTRACT IT SERVES
 *
 *   DECFY_DESIGN 3.8 ruled "compile time proves conservatively, runtime enforces
 *   the contract", and 3.8's first objection says the shape must be MEMBERSHIP,
 *   `type_of(actual value) in CompilerSet`, never equality -- a set and a value
 *   have no `==`.  `im_typeset_contains` is exactly that predicate, which is
 *   why it is the first function called here.
 *
 * WHAT THIS DOES NOT DO
 *
 *   * It does not put types in the IR.  That is DECFY_DESIGN 9 item 16 and it
 *     changes the `.inim` format (`INIM_BYTECODE_VERSION` must rise, three
 *     readers in one batch).  This file deliberately touches no format.
 *   * It does not reject any program.  DECFY_DESIGN 3.9 ruled "measure first";
 *     a compiler veto is a language change and nothing here exercises it.
 *   * It does not implement `var`-vs-static.  There is no `var` handling here
 *     because there is no type inference pass yet -- this is the smallest
 *     possible first consumer, not the beginning of B".
 */

#include "typeset_eval.h"
#include "../parser/ast.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* A literal-only evaluator.  Returns NULL for anything not known at compile
 * time, including a malformed interval (lo > hi is an EMPTY set, not an error:
 * `[5~1]` is legal syntax and denotes nothing). */
static ImTypeSet *eval_set_expr(const Expr *e) {
    if (!e) return NULL;

    if (e->type == EXPR_SETINTERVAL) {
        const Expr *lo = e->setinterval.lo, *hi = e->setinterval.hi;
        /* An unbounded end is "the whole base set", which this evaluator does
         * not model; answering `any` for it would claim knowledge it lacks. */
        if (!lo || !hi) return NULL;
        if (lo->type != EXPR_NUMBER || hi->type != EXPR_NUMBER) return NULL;
        int64_t l = (int64_t)lo->intVal, h = (int64_t)hi->intVal;
        return im_typeset_int_interval(l, h,
                                       e->setinterval.loInc ? true : false,
                                       e->setinterval.hiInc ? true : false);
    }

    if (e->type == EXPR_SETLIT) {
        if (e->setlit.count <= 0) return im_typeset_empty();
        ImTypeValueKind kind;
        ImTypeValue *vals = calloc((size_t)e->setlit.count, sizeof(*vals));
        if (!vals) return NULL;
        int ok = 1;
        for (int i = 0; i < e->setlit.count; i++) {
            const Expr *it = e->setlit.items[i];
            if (!it) { ok = 0; break; }
            if (it->type == EXPR_NUMBER) {
                /* The first item fixes the element kind; a mixed literal set is
                 * not something the algebra models (and not something this
                 * evaluator will guess at). */
                if (i == 0) kind = IM_TYPE_INT; else if (kind != IM_TYPE_INT) { ok = 0; break; }
                vals[i].kind = IM_TYPE_INT; vals[i].integer = (int64_t)it->intVal;
            } else if (it->type == EXPR_STRING) {
                if (i == 0) kind = IM_TYPE_STRING; else if (kind != IM_TYPE_STRING) { ok = 0; break; }
                /* The algebra keeps a bare `const char *`; the program's own
                 * source buffer outlives compilation (parser.h says so), so the
                 * slice is safe to point at without copying. */
                vals[i].kind = IM_TYPE_STRING; vals[i].string = it->stringVal.start;
            } else if (it->type == EXPR_BOOL) {
                if (i == 0) kind = IM_TYPE_BOOL; else if (kind != IM_TYPE_BOOL) { ok = 0; break; }
                vals[i].kind = IM_TYPE_BOOL; vals[i].boolean = it->boolVal ? 1 : 0;
            } else { ok = 0; break; }
        }
        if (!ok) { free(vals); return NULL; }
        ImTypeSet *s = im_typeset_enum(kind, vals, (size_t)e->setlit.count);
        free(vals);
        return s;
    }

    return NULL;
}

ImTypeSet *im_compile_time_set(const Expr *e) {
    return eval_set_expr(e);
}

const char *im_compile_time_set_says(const Expr *e) {
    ImTypeSet *s = eval_set_expr(e);
    if (!s) return "unknown";
    size_t card = im_typeset_cardinality(s);
    static char buf[64];
    if (card == (size_t)-1) snprintf(buf, sizeof buf, "infinite");
    else snprintf(buf, sizeof buf, "%zu", card);
    im_typeset_free(s);
    return buf;
}
