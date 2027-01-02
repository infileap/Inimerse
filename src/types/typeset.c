#include "typeset.h"

#include <stdlib.h>
#include <string.h>

struct ImTypeSet {
    ImTypeSetKind kind;
    ImTypeValueKind value_kind;
    ImTypeValue *values;
    size_t value_count;
    int64_t lo, hi;
    bool lo_inclusive, hi_inclusive;
    struct ImTypeSet *left;
    struct ImTypeSet *right;
    /* Set only by the *_owned composers: this node's operands are its own, and
       freeing it must free them too.  A borrowed-operand node leaves it 0, so
       the two ownership rules can coexist in one tree -- which they must, since
       a clone of an owned node borrows (see im_typeset_clone). */
    bool owns_operands;
};

/* How wide an interval may be before im_typeset_materialize_enum declines to
   enumerate it.  This is a limit on a DIAGNOSTIC path, not on the semantics:
   nothing here is the language's definition of a set, only a bound on how much
   memory one enumeration may take.  It fails toward "not a finite
   enumeration", which callers already handle, so widening or narrowing it
   cannot make a program answer wrongly -- it can only make a check report
   `unknown` where it previously reported a number. */
#define IM_TYPESET_ENUM_CAP ((__int128)10000000)

static ImTypeSet *alloc_set(ImTypeSetKind kind) {
    ImTypeSet *set = (ImTypeSet *)calloc(1, sizeof(*set));
    if (set) set->kind = kind;
    return set;
}

ImTypeSet *im_typeset_empty(void) { return alloc_set(IM_TYPESET_EMPTY); }
ImTypeSet *im_typeset_any(void) { return alloc_set(IM_TYPESET_ANY); }

ImTypeSet *im_typeset_enum(ImTypeValueKind kind, const ImTypeValue *values, size_t count) {
    ImTypeSet *set = alloc_set(IM_TYPESET_ENUM);
    if (!set) return NULL;
    set->value_kind = kind;
    if (count != 0) {
        set->values = (ImTypeValue *)malloc(count * sizeof(*set->values));
        if (!set->values) { free(set); return NULL; }
        memcpy(set->values, values, count * sizeof(*set->values));
        set->value_count = count;
    }
    return set;
}

ImTypeSet *im_typeset_int_interval(int64_t lo, int64_t hi, bool lo_inclusive, bool hi_inclusive) {
    ImTypeSet *set = alloc_set(IM_TYPESET_INT_INTERVAL);
    if (!set) return NULL;
    set->value_kind = IM_TYPE_INT;
    set->lo = lo; set->hi = hi;
    set->lo_inclusive = lo_inclusive; set->hi_inclusive = hi_inclusive;
    return set;
}

static ImTypeSet *combine(ImTypeSetKind kind, const ImTypeSet *left, const ImTypeSet *right) {
    ImTypeSet *set = alloc_set(kind);
    if (!set) return NULL;
    set->left = (ImTypeSet *)left;
    set->right = (ImTypeSet *)right;
    return set;
}

ImTypeSet *im_typeset_union(const ImTypeSet *left, const ImTypeSet *right) {
    if (!left || !right) return NULL;
    if (left->kind == IM_TYPESET_ANY || right->kind == IM_TYPESET_ANY) return im_typeset_any();
    if (left->kind == IM_TYPESET_EMPTY) return (ImTypeSet *)right;
    if (right->kind == IM_TYPESET_EMPTY) return (ImTypeSet *)left;
    return combine(IM_TYPESET_UNION, left, right);
}

ImTypeSet *im_typeset_intersection(const ImTypeSet *left, const ImTypeSet *right) {
    if (!left || !right) return NULL;
    if (left->kind == IM_TYPESET_EMPTY || right->kind == IM_TYPESET_EMPTY) return im_typeset_empty();
    if (left->kind == IM_TYPESET_ANY) return (ImTypeSet *)right;
    if (right->kind == IM_TYPESET_ANY) return (ImTypeSet *)left;
    return combine(IM_TYPESET_INTERSECTION, left, right);
}

ImTypeSet *im_typeset_difference(const ImTypeSet *left, const ImTypeSet *right) {
    if (!left || !right) return NULL;
    if (left->kind == IM_TYPESET_EMPTY || right->kind == IM_TYPESET_ANY) return im_typeset_empty();
    if (right->kind == IM_TYPESET_EMPTY) return (ImTypeSet *)left;
    return combine(IM_TYPESET_DIFFERENCE, left, right);
}

ImTypeSet *im_typeset_complement(const ImTypeSet *set) {
    if (!set) return NULL;
    if (set->kind == IM_TYPESET_ANY) return im_typeset_empty();
    if (set->kind == IM_TYPESET_EMPTY) return im_typeset_any();
    return combine(IM_TYPESET_COMPLEMENT, set, NULL);
}

void im_typeset_free(ImTypeSet *set) {
    if (!set) return;
    /* Union/intersection operands are BORROWED unless the composer said
       otherwise, so callers retain their ownership.  A node built by one of the
       *_owned forms owns its operands and frees them here -- depth-first, which
       is what makes a whole expression release with one call at the root. */
    if (set->owns_operands) {
        im_typeset_free(set->left);
        im_typeset_free(set->right);
    }
    free(set->values);
    free(set);
}

/* ---- owning composition -------------------------------------------------
 *
 * `im_typeset_union` and friends BORROW their operands, so a caller that builds
 * a set out of temporaries has no way to release them: it cannot free them
 * (the result points at them) and it cannot keep them (it has no list).  Both
 * wrong choices are silent -- a leak if it drops them, a use-after-free if the
 * result is read afterwards.
 *
 * These forms answer that question instead of leaving it to the caller: the
 * result owns both operands and frees them, depth-first, when it is freed.
 * `owned` on the node is the whole mechanism; `im_typeset_free` reads it.
 */
ImTypeSet *im_typeset_union_owned(ImTypeSet *left, ImTypeSet *right) {
    if (!left || !right) return NULL;
    ImTypeSet *out = im_typeset_union(left, right);
    if (!out) return NULL;
    /* The borrowed forms collapse identity cases by RETURNING an operand
       (`union(empty, X)` is X).  Those results are one of our operands, not a
       node that could own anything -- so the other operand is now unreferenced
       and must go, and the survivor keeps its own ownership unchanged. */
    if (out == left) { im_typeset_free(right); return out; }
    if (out == right) { im_typeset_free(left); return out; }
    out->owns_operands = 1;
    return out;
}

ImTypeSet *im_typeset_intersection_owned(ImTypeSet *left, ImTypeSet *right) {
    if (!left || !right) return NULL;
    ImTypeSet *out = im_typeset_intersection(left, right);
    if (!out) return NULL;
    if (out == left) { im_typeset_free(right); return out; }
    if (out == right) { im_typeset_free(left); return out; }
    out->owns_operands = 1;
    return out;
}

ImTypeSet *im_typeset_difference_owned(ImTypeSet *left, ImTypeSet *right) {
    if (!left || !right) return NULL;
    ImTypeSet *out = im_typeset_difference(left, right);
    if (!out) return NULL;
    if (out == left) { im_typeset_free(right); return out; }
    if (out == right) { im_typeset_free(left); return out; }
    out->owns_operands = 1;
    return out;
}

static bool value_equal(const ImTypeValue *a, const ImTypeValue *b) {
    if (!a || !b || a->kind != b->kind) return false;
    switch (a->kind) {
    case IM_TYPE_NIL: return true;
    case IM_TYPE_BOOL: return a->boolean == b->boolean;
    case IM_TYPE_INT: return a->integer == b->integer;
    case IM_TYPE_FLOAT: return a->real == b->real;
    case IM_TYPE_STRING: return a->string && b->string && strcmp(a->string, b->string) == 0;
    }
    return false;
}

bool im_typeset_contains(const ImTypeSet *set, const ImTypeValue *value) {
    if (!set || !value) return false;
    switch (set->kind) {
    case IM_TYPESET_EMPTY: return false;
    case IM_TYPESET_ANY: return true;
    case IM_TYPESET_ENUM:
        for (size_t i = 0; i < set->value_count; ++i)
            if (value_equal(&set->values[i], value)) return true;
        return false;
    case IM_TYPESET_INT_INTERVAL: {
        if (value->kind != IM_TYPE_INT) return false;
        bool lower = set->lo_inclusive ? value->integer >= set->lo : value->integer > set->lo;
        bool upper = set->hi_inclusive ? value->integer <= set->hi : value->integer < set->hi;
        return lower && upper;
    }
    case IM_TYPESET_UNION:
        return im_typeset_contains(set->left, value) || im_typeset_contains(set->right, value);
    case IM_TYPESET_INTERSECTION:
        return im_typeset_contains(set->left, value) && im_typeset_contains(set->right, value);
    case IM_TYPESET_DIFFERENCE:
        return im_typeset_contains(set->left, value) && !im_typeset_contains(set->right, value);
    case IM_TYPESET_COMPLEMENT:
        return !im_typeset_contains(set->left, value);
    }
    return false;
}

bool im_typeset_subset(const ImTypeSet *left, const ImTypeSet *right) {
    if (!left || !right) return false;
    if (left->kind == IM_TYPESET_EMPTY || right->kind == IM_TYPESET_ANY) return true;
    if (right->kind == IM_TYPESET_EMPTY) return left->kind == IM_TYPESET_EMPTY;
    if (left->kind == IM_TYPESET_ENUM) {
        for (size_t i = 0; i < left->value_count; ++i)
            if (!im_typeset_contains(right, &left->values[i])) return false;
        return true;
    }
    if (left->kind == IM_TYPESET_UNION)
        return im_typeset_subset(left->left, right) && im_typeset_subset(left->right, right);
    if (left->kind == IM_TYPESET_INTERSECTION)
        return im_typeset_subset(left->left, right) || im_typeset_subset(left->right, right);
    return false;
}

bool im_typeset_intersects(const ImTypeSet *left, const ImTypeSet *right) {
    if (!left || !right || left->kind == IM_TYPESET_EMPTY || right->kind == IM_TYPESET_EMPTY) return false;
    if (left->kind == IM_TYPESET_ANY || right->kind == IM_TYPESET_ANY) return true;
    if (left->kind == IM_TYPESET_ENUM) {
        for (size_t i = 0; i < left->value_count; ++i)
            if (im_typeset_contains(right, &left->values[i])) return true;
        return false;
    }
    if (right->kind == IM_TYPESET_ENUM) return im_typeset_intersects(right, left);
    if (left->kind == IM_TYPESET_UNION || left->kind == IM_TYPESET_DIFFERENCE)
        return im_typeset_intersects(left->left, right) ||
               (left->kind == IM_TYPESET_UNION && im_typeset_intersects(left->right, right));
    if (right->kind == IM_TYPESET_UNION || right->kind == IM_TYPESET_DIFFERENCE)
        return im_typeset_intersects(right, left);
    if (left->kind == IM_TYPESET_INTERSECTION)
        return im_typeset_intersects(left->left, right) && im_typeset_intersects(left->right, right);
    if (right->kind == IM_TYPESET_INTERSECTION)
        return im_typeset_intersects(right, left);
    if (left->kind == IM_TYPESET_COMPLEMENT) return !im_typeset_subset(right, left->left);
    if (right->kind == IM_TYPESET_COMPLEMENT) return !im_typeset_subset(left, right->left);
    if (left->kind == IM_TYPESET_INT_INTERVAL && right->kind == IM_TYPESET_INT_INTERVAL) {
        if (left->hi < right->lo || right->hi < left->lo) return false;
        return true;
    }
    return false;
}

ImTypeSetKind im_typeset_kind(const ImTypeSet *set) {
    return set ? set->kind : IM_TYPESET_EMPTY;
}

ImTypeValueKind im_typeset_value_kind(const ImTypeSet *set) {
    return set ? set->value_kind : IM_TYPE_NIL;
}

/* Forward declaration: used by exact-cardinality queries on finite expressions. */
ImTypeSet *im_typeset_materialize_enum(const ImTypeSet *set);

size_t im_typeset_cardinality(const ImTypeSet *set) {
    if (!set) return 0;
    switch (set->kind) {
        case IM_TYPESET_EMPTY: return 0;
        case IM_TYPESET_ENUM: return set->value_count;
        case IM_TYPESET_ANY: return SIZE_MAX;
        case IM_TYPESET_INT_INTERVAL:
            {
                __int128 lo = (__int128)set->lo + (set->lo_inclusive ? 0 : 1);
                __int128 hi = (__int128)set->hi - (set->hi_inclusive ? 0 : 1);
                if (hi < lo || hi - lo + 1 > (__int128)SIZE_MAX) return (hi < lo) ? 0 : SIZE_MAX;
                return (size_t)(hi - lo + 1);
            }
        case IM_TYPESET_UNION: {
            ImTypeSet *m = im_typeset_materialize_enum(set);
            if (!m) return SIZE_MAX;
            size_t n = m->value_count;
            im_typeset_free(m);
            return n;
        }
        case IM_TYPESET_INTERSECTION:
        case IM_TYPESET_DIFFERENCE: {
            ImTypeSet *m = im_typeset_materialize_enum(set);
            if (!m) return SIZE_MAX;
            size_t n = m->value_count;
            im_typeset_free(m);
            return n;
        }
        case IM_TYPESET_COMPLEMENT: return SIZE_MAX;
    }
    return SIZE_MAX;
}

size_t im_typeset_enum_count(const ImTypeSet *set) {
    return set && set->kind == IM_TYPESET_ENUM ? set->value_count : 0;
}

const ImTypeValue *im_typeset_enum_value(const ImTypeSet *set, size_t index) {
    return set && set->kind == IM_TYPESET_ENUM && index < set->value_count ? &set->values[index] : NULL;
}

ImTypeSet *im_typeset_materialize_enum(const ImTypeSet *set) {
    if (!set) return NULL;
    if (set->kind == IM_TYPESET_ENUM) return im_typeset_enum(set->value_kind, set->values, set->value_count);
    /* An integer interval is a FINITE set, and the header promises this function
       answers NULL only for a set that is not finite -- so a bounded interval has
       always been a case it declined for the wrong reason.  That mattered the
       moment the compile-time evaluator started composing intervals (a union of
       two intervals is finite and bounded, and its cardinality was reported as
       `infinite` because this call came back NULL).  An UNBOUNDED interval is
       still refused: `Z` is not an enumeration, and answering one would claim a
       knowledge nobody has. */
    if (set->kind == IM_TYPESET_INT_INTERVAL) {
        __int128 lo = (__int128)set->lo + (set->lo_inclusive ? 0 : 1);
        __int128 hi = (__int128)set->hi - (set->hi_inclusive ? 0 : 1);
        __int128 width = hi - lo + 1;
        if (hi < lo) width = 0;
        /* A cap, and it fails toward UNKNOWN rather than toward a guess: past it
           this returns NULL, which every caller already reads as "not a finite
           enumeration".  The VM took the same position for the same reason --
           `vm.c` refuses a wider interval instead of truncating it. */
        if (width > IM_TYPESET_ENUM_CAP) return NULL;
        size_t n = (size_t)width;
        ImTypeValue *vals = n ? (ImTypeValue *)calloc(n, sizeof(*vals)) : NULL;
        if (n && !vals) return NULL;
        for (size_t i = 0; i < n; ++i) {
            vals[i].kind = IM_TYPE_INT;
            vals[i].integer = (int64_t)(lo + (__int128)i);
        }
        ImTypeSet *out = im_typeset_enum(IM_TYPE_INT, vals, n);
        free(vals);
        return out;
    }
    if (set->kind != IM_TYPESET_UNION && set->kind != IM_TYPESET_INTERSECTION && set->kind != IM_TYPESET_DIFFERENCE) return NULL;
    ImTypeSet *left = im_typeset_materialize_enum(set->left);
    ImTypeSet *right = im_typeset_materialize_enum(set->right);
    if (!left || !right) { im_typeset_free(left); im_typeset_free(right); return NULL; }
    size_t cap = left->value_count + right->value_count;
    ImTypeValue *vals = cap ? (ImTypeValue *)calloc(cap, sizeof(*vals)) : NULL;
    if (cap && !vals) { im_typeset_free(left); im_typeset_free(right); return NULL; }
    size_t n = 0;
    for (size_t i = 0; i < left->value_count; ++i) {
        bool keep = set->kind != IM_TYPESET_INTERSECTION || im_typeset_contains(right, &left->values[i]);
        if (set->kind == IM_TYPESET_DIFFERENCE) keep = !im_typeset_contains(right, &left->values[i]);
        if (keep) vals[n++] = left->values[i];
    }
    if (set->kind == IM_TYPESET_UNION) {
        for (size_t i = 0; i < right->value_count; ++i) {
            if (!im_typeset_contains(left, &right->values[i])) vals[n++] = right->values[i];
        }
    }
    /* A union may contain heterogeneous scalar values; retain each value's kind. */
    ImTypeSet *out = im_typeset_enum(left->value_kind, vals, n);
    free(vals); im_typeset_free(left); im_typeset_free(right);
    return out;
}

ImTypeSet *im_typeset_clone(const ImTypeSet *set) {
    if (!set) return NULL;
    ImTypeSet *out = calloc(1, sizeof(*out));
    if (!out) return NULL;
    out->kind = set->kind;
    out->value_kind = set->value_kind;
    out->lo = set->lo;
    out->hi = set->hi;
    out->lo_inclusive = set->lo_inclusive;
    out->hi_inclusive = set->hi_inclusive;
    out->value_count = set->value_count;
    if (set->values && set->value_count > 0) {
        size_t n = set->value_count;
        out->values = malloc(n * sizeof(*out->values));
        if (!out->values) { free(out); return NULL; }
        memcpy(out->values, set->values, n * sizeof(*out->values));
    }
    /* Compound operands are borrowed (im_typeset_free does not free them), so
       the copy shares them with its source and never double-frees. */
    out->left = set->left;
    out->right = set->right;
    return out;
}

bool im_typeset_interval_bounds(const ImTypeSet *set,
                                int64_t *lo, int64_t *hi,
                                bool *lo_inclusive, bool *hi_inclusive) {
    if (!set || set->kind != IM_TYPESET_INT_INTERVAL) return false;
    if (lo) *lo = set->lo;
    if (hi) *hi = set->hi;
    if (lo_inclusive) *lo_inclusive = set->lo_inclusive;
    if (hi_inclusive) *hi_inclusive = set->hi_inclusive;
    return true;
}
