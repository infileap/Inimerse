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
 *   NAMED TYPES.  `type Byte = [0~255]` installs the name Byte at compile time;
 *   a bind `x: Byte = 42` then names Byte.  Measured 2026-12-17 the evaluator
 *   answered `unknown` for every such bind -- the 26 named-type binds in the
 *   corpus, the shape the compiler actually emits -- so the (甲) criterion could
 *   not judge them.  The compiler resolves each type declaration once, in
 *   declaration order, through `im_typeset_named_types_set`, and the evaluator
 *   looks a bare identifier up in that table while evaluating a later set.
 *   The table holds the SAME `ImTypeSet` value the declaration evaluated to, so
 *   a named bind and its literal form answer the same cardinality and the same
 *   membership probes.
 *
 *   The table is compile-time state: the compiler owns it for the length of
 *   one compile and clears it before compiling a program, so a resolution from
 *   an earlier compile cannot leak into this one.  A name that is not declared
 *   still answers NULL, never a guess.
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

/* Compile-time named-type table.  A `type Byte = [0~255]` declaration records
   Byte -> the set its literal evaluated to; a later `x: Byte = 42` resolves
   Byte through this table instead of answering `unknown`.  The compiler owns
   the lifetime of every set stored here (see im_typeset_named_types_set). */
typedef struct {
    char *name;
    ImTypeSet *set;
} NamedTypeEntry;

static NamedTypeEntry *g_named_types = NULL;
static size_t g_named_type_count = 0;
static size_t g_named_type_cap = 0;

void im_typeset_named_types_set(const char *name, ImTypeSet *set) {
    if (!name || !*name) return;
    for (size_t i = 0; i < g_named_type_count; i++) {
        if (strcmp(g_named_types[i].name, name) == 0) {
            g_named_types[i].set = set;
            return;
        }
    }
    if (g_named_type_count == g_named_type_cap) {
        size_t next = g_named_type_cap ? g_named_type_cap * 2 : 8;
        NamedTypeEntry *grown = realloc(g_named_types, next * sizeof(*grown));
        if (!grown) return;
        g_named_types = grown;
        g_named_type_cap = next;
    }
    g_named_types[g_named_type_count].name = strdup(name);
    if (!g_named_types[g_named_type_count].name) return;
    g_named_types[g_named_type_count].set = set;
    g_named_type_count++;
}

void im_typeset_named_types_clear(void) {
    for (size_t i = 0; i < g_named_type_count; i++) {
        im_typeset_free(g_named_types[i].set);
        free(g_named_types[i].name);
        g_named_types[i].name = NULL;
        g_named_types[i].set = NULL;
    }
    g_named_type_count = 0;
}

/* The compiler calls this for a `type Name = <set>` declaration: evaluate the
   set now (while the evaluator has the names declared before it) and install
   it under Name.  The compiler never needs an ImTypeSet handle of its own. */
int im_typeset_declare(const char *name, const Expr *e) {
    ImTypeSet *set = im_compile_time_set(e);
    if (!set) return 0;
    im_typeset_named_types_set(name, set);
    return 1;
}

static const ImTypeSet *named_type_lookup(const StringView *name) {
    if (!name || !name->start || name->length <= 0) return NULL;
    for (size_t i = 0; i < g_named_type_count; i++) {
        const char *n = g_named_types[i].name;
        if ((int)strlen(n) == name->length &&
            memcmp(n, name->start, (size_t)name->length) == 0)
            return g_named_types[i].set;
    }
    return NULL;
}

/* A caller owns what im_compile_time_set hands back (it gets freed).  A named
   type is a borrowed entry in the compiler's table, so the lookup answers
   with an equivalent copy: the caller's im_typeset_free must not reach back
   into the table entry. */
static ImTypeSet *named_type_clone(const ImTypeSet *s) {
    if (!s) return NULL;
    return im_typeset_clone(s);
}

static ImTypeSet *eval_set_expr(const Expr *e);

static int sv_is(const StringView *sv, const char *lit) {
    size_t n = strlen(lit);
    return sv && sv->start && (size_t)sv->length == n &&
           memcmp(sv->start, lit, n) == 0;
}

/* Bounds of a builtin integer base.  `Z`/`int` are the whole int64 domain the
   runtime stores; `N`, `Z+` and `Z-` are its half-lines.  R (and every float
   base) has no finite integer representation here, so NULL means unknown. */
static int int_base_bounds(const StringView *base, int64_t *out_lo, int64_t *out_hi) {
    if (sv_is(base, "Z")) {
        *out_lo = INT64_MIN; *out_hi = INT64_MAX; return 1;
    }
    if (sv_is(base, "N")) { *out_lo = 0; *out_hi = INT64_MAX; return 1; }
    if (sv_is(base, "Z+")) { *out_lo = 1; *out_hi = INT64_MAX; return 1; }
    if (sv_is(base, "Z-")) { *out_lo = INT64_MIN; *out_hi = -1; return 1; }
    return 0;
}

/* The runtime folds `Z * [0~255]` to an integer interval even though the bare
   interval is R-based: intersecting with Z drops every non-integer.  The
   type-layer algebra has no real interval kind, so an R interval alone stays
   unknown; but a literal R interval with integer endpoints intersected with an
   integer base is exactly that integer interval. */
static ImTypeSet *filter_interval_with_base(const Expr *base_expr, const Expr *interval_expr) {
    if (!base_expr || base_expr->type != EXPR_IDENT) return NULL;
    if (!interval_expr || interval_expr->type != EXPR_SETINTERVAL) return NULL;
    int64_t blo, bhi;
    if (!int_base_bounds(&base_expr->identName, &blo, &bhi)) return NULL;
    const Expr *lo = interval_expr->setinterval.lo, *hi = interval_expr->setinterval.hi;
    if (!lo || !hi || lo->type != EXPR_NUMBER || hi->type != EXPR_NUMBER) return NULL;
    int64_t l = (int64_t)lo->intVal, h = (int64_t)hi->intVal;
    if (l < blo) l = blo;
    if (h > bhi) h = bhi;
    return im_typeset_int_interval(l, h,
                                   interval_expr->setinterval.loInc ? true : false,
                                   interval_expr->setinterval.hiInc ? true : false);
}

/* Is this comma-list item a SET rather than a scalar member?
 *
 * Both spellings reach EXPR_SETLIT: `1, 2, 3` lists scalars, while
 * `R[0~9], R[10~19]` lists two intervals.  The runtime folds either into one
 * SetObj, so treating the second as two members would answer a cardinality of
 * 2 for a twenty-element set -- a wrong NUMBER, which is worse than a refusal
 * because the (甲) comparison cannot tell it from a right one. */
static int item_is_member_set(const Expr *it) {
    if (!it) return 0;
    switch (it->type) {
        case EXPR_SETINTERVAL:
        case EXPR_IDENT:
        case EXPR_BINARY:
        case EXPR_UNARY:
        case EXPR_SETLIT:
            return 1;
        default:
            return 0;
    }
}

/* A comma list.  Every item is either a scalar member or a nested member set,
 * and the two are folded by the same owning composers the operators use, so
 * `R[0~9], R[10~19]` and `R[0~9] + R[10~19]` cannot answer differently.
 *
 * An item that is not statically known poisons the whole expression to NULL:
 * a union of the known part with an invented part would be the same lie one
 * level down, and `unknown` is what every caller already handles. */
static ImTypeSet *eval_set_literal(const Expr *e) {
    int n = e->setlit.count;
    if (n <= 0) return im_typeset_empty();

    ImTypeSet *acc = NULL;          /* owning accumulator, NULL until first set */
    ImTypeValueKind kind = IM_TYPE_INT;
    ImTypeValue *vals = calloc((size_t)n, sizeof(*vals));
    if (!vals) return NULL;
    size_t nscalars = 0;
    int ok = 1;

    for (int i = 0; i < n; i++) {
        const Expr *it = e->setlit.items[i];
        if (!it) { ok = 0; break; }

        if (item_is_member_set(it)) {
            ImTypeSet *part = eval_set_expr(it);
            if (!part) { ok = 0; break; }
            if (!acc) { acc = part; continue; }         /* own it directly */
            ImTypeSet *merged = im_typeset_union_owned(acc, part);
            /* A failed compose releases nothing and hands both back, so this is
               the one place the accumulator must be released by hand: the `ok`
               path below frees it, but `part` is not reachable from there. */
            if (!merged) { im_typeset_free(part); ok = 0; break; }
            acc = merged;
            continue;
        }

        if (it->type == EXPR_NUMBER) {
            if (nscalars > 0 && kind != IM_TYPE_INT) { ok = 0; break; }
            kind = IM_TYPE_INT;
            vals[nscalars].kind = IM_TYPE_INT;
            vals[nscalars].integer = (int64_t)it->intVal;
        } else if (it->type == EXPR_STRING) {
            if (nscalars > 0 && kind != IM_TYPE_STRING) { ok = 0; break; }
            kind = IM_TYPE_STRING;
            /* The algebra keeps a bare `const char *`; the program's own source
             * buffer outlives compilation (parser.h says so), so the slice is
             * safe to point at without copying. */
            vals[nscalars].kind = IM_TYPE_STRING;
            vals[nscalars].string = it->stringVal.start;
        } else if (it->type == EXPR_BOOL) {
            if (nscalars > 0 && kind != IM_TYPE_BOOL) { ok = 0; break; }
            kind = IM_TYPE_BOOL;
            vals[nscalars].kind = IM_TYPE_BOOL;
            vals[nscalars].boolean = it->boolVal ? 1 : 0;
        } else { ok = 0; break; }
        nscalars++;
    }

    if (!ok) { free(vals); im_typeset_free(acc); return NULL; }

    if (nscalars > 0) {
        ImTypeSet *scalars = im_typeset_enum(kind, vals, nscalars);
        free(vals);
        if (!scalars) { im_typeset_free(acc); return NULL; }
        if (!acc) return scalars;
        ImTypeSet *merged = im_typeset_union_owned(acc, scalars);
        if (!merged) { im_typeset_free(acc); im_typeset_free(scalars); }
        return merged;
    }
    free(vals);
    return acc;
}

/* The evaluator.  Returns NULL for anything not known at compile time,
 * including a malformed interval (lo > hi is an EMPTY set, not an error:
 * `[5~1]` is legal syntax and denotes nothing).
 *
 * Every set it returns is owned by the caller and may be freed with
 * im_typeset_free; the whole subtree goes with it. */
static ImTypeSet *eval_set_expr(const Expr *e) {
    if (!e) return NULL;

    if (e->type == EXPR_IDENT) {
        /* A bare name can be a builtin integer base (`Z`, `N`, `Z+`, `Z-`) or
           a NAMED TYPE declared earlier.  A real-typed name and every
           undeclared/float name stay unknown. */
        const ImTypeSet *named = named_type_lookup(&e->identName);
        if (named) return named_type_clone(named);
        int64_t blo, bhi;
        if (int_base_bounds(&e->identName, &blo, &bhi))
            return im_typeset_int_interval(blo, bhi, true, true);
        return NULL;
    }

    if (e->type == EXPR_SETINTERVAL) {
        const Expr *lo = e->setinterval.lo, *hi = e->setinterval.hi;
        int64_t blo, bhi;
        /* The base decides the domain.  A bare interval is R-based and real;
           it has no integer cardinality, so it must stay unknown rather than
           be counted as a finite integer set.  Only integer bases are modeled. */
        if (!int_base_bounds(&e->setinterval.base, &blo, &bhi)) return NULL;
        if (!lo || !hi) {
            /* Unbounded ends are the whole half-line of this base. */
            if (!lo && !hi) return im_typeset_int_interval(blo, bhi, true, true);
            return NULL;
        }
        if (lo->type != EXPR_NUMBER || hi->type != EXPR_NUMBER) return NULL;
        int64_t l = (int64_t)lo->intVal, h = (int64_t)hi->intVal;
        if (l < blo) l = blo;
        if (h > bhi) h = bhi;
        return im_typeset_int_interval(l, h,
                                       e->setinterval.loInc ? true : false,
                                       e->setinterval.hiInc ? true : false);
    }

    if (e->type == EXPR_SETLIT) return eval_set_literal(e);

    /* The three set operators.  `+` is union, `*` is intersection and `-` is
       difference -- the spellings docs/TYPESET_V06.md fixes, and the ones the
       RUNTIME already evaluates in `L_ADD`/`L_MUL`/`L_SUB`.  Without these the
       compile-time side answered `unknown` for every compound set the corpus
       writes (`type C = A + B`, `x: R[0~9], R[10~19]`), so the (甲) ruler was
       blind exactly where the language is most expressive.

       Only these three operators are read.  Everything else falls through to
       NULL on purpose: a compound expression this evaluator cannot justify is
       `unknown`, never a guess. */
    if (e->type == EXPR_BINARY) {
        ImTypeSetKind want;
        switch (e->binary.op) {
            case TOK_PLUS:  want = IM_TYPESET_UNION; break;
            case TOK_STAR:  want = IM_TYPESET_INTERSECTION; break;
            case TOK_MINUS: want = IM_TYPESET_DIFFERENCE; break;
            default: return NULL;
        }
        /* `Z * [0~255]` is the canonical integer set: the runtime folds the
           real interval against Z.  The evaluator cannot represent an R
           interval, so the filtered form is recognized before the generic
           both-sides rules. */
        if (want == IM_TYPESET_INTERSECTION) {
            ImTypeSet *filtered = filter_interval_with_base(e->binary.left, e->binary.right);
            if (!filtered) filtered = filter_interval_with_base(e->binary.right, e->binary.left);
            if (filtered) return filtered;
        }
        /* Both sides must be statically known; a half-known compound would be a
           total answer built on a partial one. */
        ImTypeSet *l = eval_set_expr(e->binary.left);
        if (!l) return NULL;
        ImTypeSet *r = eval_set_expr(e->binary.right);
        if (!r) { im_typeset_free(l); return NULL; }
        /* The owning forms: the result releases both operands on success, so
           this recursive evaluator never has to reason about which of its
           intermediate sets are still reachable.  On FAILURE they release
           nothing and hand both back -- the header says so -- so the caller
           must free them here or leak them. */
        ImTypeSet *out;
        switch (want) {
            case IM_TYPESET_UNION:        out = im_typeset_union_owned(l, r); break;
            case IM_TYPESET_INTERSECTION: out = im_typeset_intersection_owned(l, r); break;
            default:                      out = im_typeset_difference_owned(l, r); break;
        }
        if (!out) { im_typeset_free(l); im_typeset_free(r); }
        return out;
    }

    /* A parenthesised set is the same set: the parser keeps no grouping node,
       so nothing to do here -- listed for the reader who wonders where it went. */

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


/* Public lookup for compile-time consumers that resolve a field type name to
   its set.  The table is populated by im_typeset_declare() in collect_decls()
   and lives until the next compiler_compile() clears it. */
const ImTypeSet *im_typeset_lookup_named(const char *name) {
    if (!name || !*name) return NULL;
    for (size_t i = 0; i < g_named_type_count; i++) {
        if (g_named_types[i].name && strcmp(g_named_types[i].name, name) == 0)
            return g_named_types[i].set;
    }
    return NULL;
}
