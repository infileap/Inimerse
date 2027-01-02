#ifndef INIMERSE_TYPESET_H
#define INIMERSE_TYPESET_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    IM_TYPE_NIL = 0,
    IM_TYPE_BOOL,
    IM_TYPE_INT,
    IM_TYPE_FLOAT,
    IM_TYPE_STRING
} ImTypeValueKind;

typedef struct {
    ImTypeValueKind kind;
    int boolean;
    int64_t integer;
    double real;
    const char *string;
} ImTypeValue;

typedef enum {
    IM_TYPESET_EMPTY = 0,
    IM_TYPESET_ANY,
    IM_TYPESET_ENUM,
    IM_TYPESET_INT_INTERVAL,
    IM_TYPESET_UNION,
    IM_TYPESET_INTERSECTION,
    IM_TYPESET_DIFFERENCE,
    IM_TYPESET_COMPLEMENT
} ImTypeSetKind;

typedef struct ImTypeSet ImTypeSet;

ImTypeSet *im_typeset_empty(void);
ImTypeSet *im_typeset_any(void);
ImTypeSet *im_typeset_enum(ImTypeValueKind kind, const ImTypeValue *values, size_t count);
ImTypeSet *im_typeset_int_interval(int64_t lo, int64_t hi, bool lo_inclusive, bool hi_inclusive);
ImTypeSet *im_typeset_union(const ImTypeSet *left, const ImTypeSet *right);
ImTypeSet *im_typeset_intersection(const ImTypeSet *left, const ImTypeSet *right);
ImTypeSet *im_typeset_difference(const ImTypeSet *left, const ImTypeSet *right);
ImTypeSet *im_typeset_complement(const ImTypeSet *set);
void im_typeset_free(ImTypeSet *set);

bool im_typeset_contains(const ImTypeSet *set, const ImTypeValue *value);
bool im_typeset_subset(const ImTypeSet *left, const ImTypeSet *right);
bool im_typeset_intersects(const ImTypeSet *left, const ImTypeSet *right);
ImTypeSetKind im_typeset_kind(const ImTypeSet *set);
ImTypeValueKind im_typeset_value_kind(const ImTypeSet *set);
/* Exact cardinality for provably finite sets; SIZE_MAX means infinite/unknown. */
size_t im_typeset_cardinality(const ImTypeSet *set);
size_t im_typeset_enum_count(const ImTypeSet *set);
const ImTypeValue *im_typeset_enum_value(const ImTypeSet *set, size_t index);
/* Materialize a finite set expression as an enum; returns NULL for non-finite sets. */
ImTypeSet *im_typeset_materialize_enum(const ImTypeSet *set);
/* Deep-free-safe copy of a set: a fresh set with the same kind and, for a
   literal, a copied element array.  Compound operands are borrowed, matching
   im_typeset_free's ownership rule.  Returns NULL on allocation failure. */
ImTypeSet *im_typeset_clone(const ImTypeSet *set);

/* The raw bounds of a plain integer interval.  Compound sets (union,
   intersection, difference, complement) have no single interval to report and
   return false; callers that need every member validate a materialized finite
   set or refuse the domain.  The inclusive flags say whether the endpoint
   itself belongs to the set. */
bool im_typeset_interval_bounds(const ImTypeSet *set,
                                int64_t *lo, int64_t *hi,
                                bool *lo_inclusive, bool *hi_inclusive);

/* Compose two sets and OWN both operands: the result frees them, recursively,
   when it is itself freed.  Use these instead of the borrowed-operand forms
   above whenever the result outlives the expression that built it -- a
   recursive evaluator cannot otherwise say which of its intermediate values are
   still reachable from the set it returns, and the two failure modes
   (double-free, leak) are both silent.

   The borrowed forms are unchanged and still correct for a caller that keeps
   its operands alive; that is why these are separate functions rather than a
   flag on the old ones.  Both answer NULL on allocation failure, and then the
   caller still owns both operands. */
ImTypeSet *im_typeset_union_owned(ImTypeSet *left, ImTypeSet *right);
ImTypeSet *im_typeset_intersection_owned(ImTypeSet *left, ImTypeSet *right);
ImTypeSet *im_typeset_difference_owned(ImTypeSet *left, ImTypeSet *right);

const ImTypeSet *im_typeset_lookup_named(const char *name);

#endif
