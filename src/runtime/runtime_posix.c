#include "runtime.h"
#include <stdlib.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <stdio.h>
#include <regex.h>
#include "../platform/platform.h"
#include "../platform/thread.h"

static int posix_core_len(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    long long n = 0;
    if (v->type == VAL_ARRAY) n = vm_array_len(vm, v->ival - 1);
    else if (v->type == VAL_SET && v->ival >= 0 && v->ival < vm->setCount) {
        SetObj *s = &vm->sets[v->ival];
        if (s->kind == 0 && s->compCount == 0) n = s->iCount + s->count;
        else { int a = vm_set_to_array(vm, v->ival); if (a >= 0) n = vm_array_len(vm, a); }
    }
    else if (v->type == VAL_DICT && v->ival > 0 && v->ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v->ival - 1); n = a ? a->count / 2 : 0;
    }
    else if (v->type == VAL_STRING) n = (int)strlen(v->sval ? v->sval : "");
    else if (v->type == VAL_INT) n = v->ival;
    else if (v->type == VAL_FLOAT) n = (long long)v->fval;
    pop(vm); push_int(vm, n); return 1;
}

static int posix_core_size(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    long long n = -1;
    if (v->type == VAL_SET && v->ival >= 0 && v->ival < vm->setCount) {
        SetObj *s = &vm->sets[v->ival];
        if (s->kind == 0 && s->compCount == 0) n = s->iCount + s->count;
        else {
            /* Go through the same enumerator len()/list() use, so that a set
               whose elements live in interval components (`1, 2, Z[7~9]`) is
               counted rather than reported as nil. */
            int a = vm_set_to_array(vm, v->ival);
            if (a >= 0) n = vm_array_len(vm, a);
        }
    } else if (v->type == VAL_ARRAY && v->ival > 0 && v->ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v->ival - 1); n = a ? a->count : 0;
    } else if (v->type == VAL_DICT && v->ival > 0 && v->ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v->ival - 1); n = a ? a->count / 2 : 0;
    } else if (v->type == VAL_STRING) n = (int)strlen(v->sval ? v->sval : "");
    else if (v->type == VAL_INT) n = v->ival;
    else if (v->type == VAL_FLOAT) n = (long long)v->fval;
    pop(vm); if (n < 0) push_nil(vm); else push_int(vm, n); return 1;
}

/* count(A) is the canonical name for a collection's cardinality (see
 * docs/TYPESET_V06.md 7.8).  On a collection it reports exactly what size()
 * reports -- the same closed form for a set with no components, the same
 * enumerator for one whose elements live in interval components -- and it
 * shares that code rather than recomputing it, so the two names cannot drift.
 * What count() drops is size()'s coercion tail: an integer or a float is *not*
 * a collection, so count(42) and count(3.7) are nil where size(42) is 42 and
 * size(3.7) is 3.  `n` stays -1 for every non-collection, and the tail below
 * turns that into nil. */
static int posix_core_count(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    long long n = -1;
    if (v->type == VAL_SET && v->ival >= 0 && v->ival < vm->setCount) {
        SetObj *s = &vm->sets[v->ival];
        if (s->kind == 0 && s->compCount == 0) n = s->iCount + s->count;
        else {
            /* Go through the same enumerator len()/list() use, so that a set
               whose elements live in interval components (`1, 2, Z[7~9]`) is
               counted rather than reported as nil. */
            int a = vm_set_to_array(vm, v->ival);
            if (a >= 0) n = vm_array_len(vm, a);
        }
    } else if (v->type == VAL_ARRAY && v->ival > 0 && v->ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v->ival - 1); n = a ? a->count : 0;
    } else if (v->type == VAL_DICT && v->ival > 0 && v->ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v->ival - 1); n = a ? a->count / 2 : 0;
    } else if (v->type == VAL_STRING) n = (int)strlen(v->sval ? v->sval : "");
    pop(vm); if (n < 0) push_nil(vm); else push_int(vm, n); return 1;
}

static int posix_core_str(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    char buf[1024];
    if (v->type == VAL_INT) snprintf(buf, sizeof buf, "%lld", (long long)v->ival);
    else if (v->type == VAL_FLOAT) snprintf(buf, sizeof buf, "%.17g", v->fval);
    else if (v->type == VAL_BOOL) snprintf(buf, sizeof buf, "%s", v->ival ? "true" : "false");
    else if (v->type == VAL_STRING) { char *s = strdup(v->sval ? v->sval : ""); pop(vm); push_string(vm, s); free(s); return 1; }
    else vm_value_to_string(vm, v, buf, sizeof buf);
    pop(vm); push_string(vm, buf); return 1;
}

static int posix_core_bool(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    int truth = vm_truthy(v);  /* the empty string is truthy; see docs/AUDIT.md 1.18 */
    pop(vm); push_bool(vm, truth); return 1;
}

static int posix_core_int(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)]; int64_t n = 0;
    /* A "0x" prefix means base 16, matching src/runtime/runtime.c:40.  The two
     * copies used to disagree here -- 0 on POSIX, 16 on WIN32 -- and that was
     * REGISTERED, NOT RESOLVED for one round: neither copy is the baseline, so
     * porting the branch looked like crowning a side by fiat (docs/AUDIT.md
     * 1.45, docs/DECFY_DESIGN.md:8-12).  A human has since ruled: the answer is
     * 16 on both platforms.  That makes this a resolved contract rather than a
     * ported capability -- and if the ruling is ever reversed, both copies move
     * together. */
    if (v->type == VAL_STRING) {
        const char *s = v->sval ? v->sval : "0";
        int hx = (s[0] == '0' && (s[1] == 'x' || s[1] == 'X'));
        n = strtoll(s, NULL, hx ? 16 : 10);
    }
    else if (v->type == VAL_FLOAT) n = (int64_t)v->fval;
    else n = v->ival;
    pop(vm); push_int(vm, n); return 1;
}

static int posix_core_float(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    /* Do not read a union member by assumption.  The old fallback was
       `else n = v->fval`, which read the DOUBLE member of a bool: float(true)
       answered 4.9406564584124654e-324, the bit pattern of the integer 1, while
       float(false) and float(nil) answered 0 by accident.  val_as_double_coerce()
       is tag-checked and gives a bool 1.0/0.0, exactly as the WIN32 copy does.
       See docs/AUDIT.md 1.20.
       This is the coercing accessor on purpose, and the reason is pinned:
       CMakeLists.txt registers union_member_tag_runtime with the shape clause
       `float-nil=0`, so float(nil) == 0 is a contract, not an accident that
       survived.  The strict val_as_double() would refuse a nil here and turn
       that clause red.  The tag check is what fixed the bool case; "should a
       nil be refused" is not this site's question.  See docs/AUDIT.md 1.85. */
    double n = v->type == VAL_STRING ? strtod(v->sval ? v->sval : "0", NULL) : val_as_double_coerce(v);
    pop(vm); push_float(vm, n); return 1;
}

static int posix_core_round(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value nv = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value xv = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv.type != VAL_INT && xv.type != VAL_FLOAT) {
        pop(vm); pop(vm); push_nil(vm); return 1;
    }
    int digits = nv.type == VAL_INT ? (int)nv.ival : (nv.type == VAL_FLOAT ? (int)nv.fval : 0);
    if (digits > 12) digits = 12;
    if (digits < -12) digits = -12;
    double x = xv.type == VAL_INT ? (double)xv.ival : xv.fval;
    double scale = 1.0;
    int count = digits < 0 ? -digits : digits;
    for (int i = 0; i < count; i++) scale *= 10.0;
    double out = digits >= 0 ? round(x * scale) / scale : round(x / scale) * scale;
    pop(vm); pop(vm); push_float(vm, out); return 1;
}

static int posix_core_match(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value pv = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value sv = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    const char *pattern = pv.type == VAL_STRING && pv.sval ? pv.sval : "";
    const char *subject = sv.type == VAL_STRING && sv.sval ? sv.sval : "";
    /* Size the translation buffer from the pattern itself.  Every repair the
     * loop below substitutes is at most 13 bytes ("\\w" -> "[[:alnum:]_]"), so
     * 16 bytes of headroom per input byte is an upper bound, and the +1 is the
     * terminator.
     *
     * This used to be a fixed `char translated[2048]` whose copy loop stopped
     * at `j + 16 < sizeof translated`.  The pattern was then silently cut off
     * at 2031 bytes and *the cut pattern is what ran*: the tail carried the
     * whole constraint, so `match` answered true for a pattern that cannot
     * match -- an answer with the same shape as the right one and no
     * diagnostic.  On allocation failure we answer false with a diagnostic
     * rather than truncating: false is wrong for patterns that do match, but it
     * is never *silently* wrong, and we are assuming we cannot hold even 16x the
     * pattern.  See docs/AUDIT.md 1.64. */
    size_t tcap = 16 * strlen(pattern) + 1;
    char *translated = (char *)malloc(tcap);
    if (!translated) { pop(vm); pop(vm); push_bool(vm, 0); return 1; }
    size_t j = 0; int in_class = 0;
    for (size_t i = 0; pattern[i] && j + 16 < tcap; i++) {
        if (pattern[i] == '[') in_class = 1;
        if (pattern[i] == ']' && in_class) in_class = 0;
        if (pattern[i] == '\\' && pattern[i + 1]) {
            const char *rep = NULL;
            if (in_class) {
                switch (pattern[i + 1]) {
                    case 'd': rep = "[:digit:]"; break;
                    case 'w': rep = "[:alnum:]_"; break;
                    case 's': rep = "[:space:]"; break;
                    default: break;
                }
            } else switch (pattern[i + 1]) {
                case 'd': rep = "[[:digit:]]"; break;
                case 'D': rep = "[^[:digit:]]"; break;
                case 'w': rep = "[[:alnum:]_]"; break;
                case 'W': rep = "[^[:alnum:]_]"; break;
                case 's': rep = "[[:space:]]"; break;
                case 'S': rep = "[^[:space:]]"; break;
                default: break;
            }
            if (rep) { size_t n = strlen(rep); memcpy(translated + j, rep, n); j += n; i++; continue; }
        }
        translated[j++] = pattern[i];
    }
    translated[j] = '\0';
    regex_t re; int ok = 0;
    if (regcomp(&re, translated, REG_EXTENDED) == 0) {
        ok = regexec(&re, subject, 0, NULL, 0) == 0;
        regfree(&re);
    }
    free(translated);
    pop(vm); pop(vm); push_bool(vm, ok != 0); return 1;
}

static int posix_core_args(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    for (int i = 0; i < vm->argc; i++) {
        Value item = { .type = VAL_STRING, .ival = 0, .sval = vm->argv && vm->argv[i] ? vm->argv[i] : "" };
        vm_array_push(vm, aidx, &item);
    }
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL };
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
    return 1;
}

static int posix_core_type(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *name = NULL;
    switch (v->type) {
        case VAL_INT: name = "int"; break;
        case VAL_FLOAT: name = "float"; break;
        case VAL_STRING: name = "string"; break;
        case VAL_BOOL: name = "bool"; break;
        case VAL_ARRAY: name = "array"; break;
        case VAL_DICT: name = "dict"; break;
        case VAL_SET: name = "set"; break;
        case VAL_NIL: pop(vm); push_nil(vm); return 1;
        default: name = "unknown"; break;
    }
    pop(vm);
    push_string(vm, name);
    return 1;
}

/* Keep the POSIX runtime's .range behavior aligned with the host runtime.
 * The compiler passes both the value and the global index so a bound global
 * can expose its declared set instead of a broad inferred numeric range. */
/* .range answers about the VALUE, never about how the object was spelled (T2).
   It used to take a second argument -- the global slot of a bare identifier --
   and prefer that variable's declared bound set, which made `x.range` and
   `arr[0].range` two answers about one value.  That question now lives in
   posix_core_declared below, and this call takes only the value, so there is no
   longer any way for two spellings of one value to get two answers.
   This is the POSIX half; src/runtime/runtime.c carries the Windows half and
   the two must keep answering identically -- that is what the fixture
   vtest/xrange_t2_v06.im pins, and a difference between the halves is a defect
   even when each half is self-consistent. */
static int posix_core_range(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    pop(vm);

    if (v.type == VAL_SET && v.ival >= 0 && v.ival < vm->setCount) {
        vm_cur_set_sp(vm, vm_cur_sp(vm) + 1);
        vm_cur_stack(vm)[vm_cur_sp(vm)] = v;
        return 1;
    }

    /* Fallback ranges match the host runtime's broad numeric domains. */
    if (v.type == VAL_INT || v.type == VAL_FLOAT) {
        int sidx = vm_set_new(vm);
        if (sidx < 0) { push_nil(vm); return 1; }
        SetObj *s = &vm->sets[sidx];
        s->kind = 2;
        s->nameIdx = v.type == VAL_INT ? 1 : 24;
        s->lo = v.type == VAL_INT ? -2147483648.0 : -1e308;
        s->hi = v.type == VAL_INT ? 2147483647.0 : 1e308;
        s->loInc = v.type == VAL_INT ? 1 : 0;
        s->hiInc = v.type == VAL_INT ? 1 : 0;
        Value out = { .type = VAL_SET, .ival = sidx, .sval = NULL };
        vm_cur_set_sp(vm, vm_cur_sp(vm) + 1);
        vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
        return 1;
    }
    push_nil(vm);
    return 1;
}

/* declared(value, gidx) -- the set the object was DECLARED with, or nil.
   This is the question .range used to answer for a bare identifier, split out
   so that .range could stop depending on syntax.  It stays syntax-dependent on
   purpose: a declaration is a property of a NAME, not of a value, so the
   compiler passes the global slot only when the object is written as a bare
   identifier and -1 otherwise -- which is how "there is no declaration to
   report" reaches here, and why `arr[0].declared` is nil rather than an error.
   POSIX half of src/runtime/runtime.c's builtin_declared; see that function for
   why the slot indexes vm->global_bound and why this only ever reads it. */
static int posix_core_declared(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value gi = vm_cur_stack(vm)[vm_cur_sp(vm)];
    int gidx = gi.type == VAL_INT ? (int)gi.ival : -1;
    pop(vm);
    pop(vm);

    if (gidx >= 0 && gidx < vm->global_bound_cap && vm->global_bound[gidx] > 0) {
        int bidx = vm->global_bound[gidx] - 1;
        if (bidx >= 0 && bidx < vm->setCount) {
            Value out = { .type = VAL_SET, .ival = bidx, .sval = NULL };
            vm_cur_set_sp(vm, vm_cur_sp(vm) + 1);
            vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
            return 1;
        }
    }
    push_nil(vm);
    return 1;
}

static int posix_core_list(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    if (v.type == VAL_ARRAY) { pop(vm); vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = v; return 1; }
    int idx = (v.type == VAL_SET) ? vm_set_to_array(vm, v.ival) : -1;
    pop(vm);
    if (idx < 0) { push_nil(vm); return 1; }
    Value out = { .type = VAL_ARRAY, .ival = idx + 1, .sval = NULL };
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
    return 1;
}

static int posix_core_sum(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    /* Two things this used to get wrong, both silent:
     *
     *  1. A set was read straight out of its storage -- `s->i64` and `s->items`,
     *     the literal parts -- and only when `s->kind == 0 && s->compCount == 0`.
     *     A set whose elements live in interval COMPONENTS (`1, 2, Z[7~9]`,
     *     `Z[1~2], Z[5~6]`) failed that gate, so both loops were skipped while
     *     `ok` stayed 1 and `total` stayed at its initial 0: `sum` answered 0 for
     *     a five-element set whose `len` was 5 and whose `list` was [1,2,7,8,9].
     *     Enumerate through `vm_set_to_array`, the same path len()/size()/list()
     *     use, and let a set that cannot be enumerated (an unbounded one) fall
     *     through to nil.
     *
     *  2. Integers were accumulated in a `double`, so anything above 2^53 was
     *     rounded away before it ever reached `push_int`.  Keep a 64-bit
     *     accumulator and let it raise `numeric_overflow`, the same rule the
     *     arithmetic operators now follow (docs/AUDIT.md §1.14); a `double` is
     *     still kept in parallel so the moment a float joins, the result is the
     *     float total of everything seen so far.
     *
     *  3. A non-numeric element was answered with nil, while the WIN32 copy of
     *     this function raised `sum: non-numeric element` -- so the same program
     *     meant two different things depending on the platform.  POSIX's nil was
     *     also unobservable AS a failure: `sum([1, "a"]) + 1` was 1, because
     *     arithmetic absorbs nil (`nil + 1` == 1), so a caller could not tell
     *     "the sum is 1" from "the sum failed".  Both copies now raise, and both
     *     use the same element rule -- VAL_INT and VAL_FLOAT only, so a NIL
     *     element is no longer silently summed as 0 on Windows either.  Three
     *     causes now have three signals: a malformed element raises, an
     *     unenumerable set is nil (as list() does, docs/AUDIT.md §1.10), and a
     *     non-container argument is nil.  See docs/AUDIT.md §1.25. */
    const Value *items = NULL; int n = 0, enumerated = 0, bad_element = 0, all_int = 1;
    if (v.type == VAL_SET && v.ival >= 0 && v.ival < vm->setCount) {
        int a = vm_set_to_array(vm, v.ival);
        if (a >= 0) { ArrayObj *arr = vm_pool_slot(vm, a); items = arr->items; n = arr->count; enumerated = 1; }
    } else if (v.type == VAL_ARRAY && v.ival > 0 && v.ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, v.ival - 1);
        items = a->items; n = a->count; enumerated = 1;
    }
    long long isum = 0; double fsum = 0; int oflow = 0;
    if (enumerated) for (int i = 0; i < n; i++) {
        int t = items[i].type;
        if (t != VAL_INT && t != VAL_FLOAT) { bad_element = 1; break; }
        if (t == VAL_FLOAT) { all_int = 0; fsum += items[i].fval; }
        else {
            fsum += (double)items[i].ival;
            long long tmp;
            if (__builtin_add_overflow(isum, (long long)items[i].ival, &tmp)) oflow = 1;
            else isum = tmp;
        }
    }
    pop(vm);
    if (bad_element) { vm_throw_msg(vm, "sum: non-numeric element"); return 1; }
    if (!enumerated) { push_nil(vm); return 1; }
    if (!all_int) { push_float(vm, fsum); return 1; }
    if (oflow) { vm_throw_kind(vm, "numeric_overflow"); return 1; }
    push_int(vm, isum); return 1;
}

static int posix_core_push(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value item = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value arr = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (arr.type == VAL_ARRAY && arr.ival > 0 && arr.ival - 1 < vm->arrayCount)
        vm_array_push(vm, arr.ival - 1, &item);
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2); push_int(vm, 1); return 1;
}

static int posix_core_pop(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value arr = vm_cur_stack(vm)[vm_cur_sp(vm)];
    if (arr.type != VAL_ARRAY || arr.ival <= 0 || arr.ival - 1 >= vm->arrayCount) { pop(vm); push_nil(vm); return 1; }
    Value out = vm_array_pop(vm, arr.ival - 1); pop(vm);
    if (!vm_push_value(vm, &out)) value_free(&out);
    return 1;
}

static int posix_core_join(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value last = vm_cur_stack(vm)[vm_cur_sp(vm)], arr;
    const char *sep = "";
    if (last.type == VAL_STRING && vm_cur_sp(vm) >= 1) { sep = last.sval ? last.sval : ""; arr = vm_cur_stack(vm)[vm_cur_sp(vm) - 1]; vm_cur_set_sp(vm, vm_cur_sp(vm) - 2); }
    else { arr = last; pop(vm); }
    if (arr.type != VAL_ARRAY || arr.ival <= 0 || arr.ival - 1 >= vm->arrayCount) { push_string(vm, ""); return 1; }
    ArrayObj *a = vm_pool_slot(vm, arr.ival - 1); size_t cap = 1;
    for (int i = 0; i < a->count; i++) cap += 256 + strlen(sep);
    char *buf = (char *)calloc(cap, 1); if (!buf) { push_string(vm, ""); return 1; }
    for (int i = 0; i < a->count; i++) { char part[256]; if (i) strcat(buf, sep); vm_value_to_string(vm, &a->items[i], part, sizeof part); strcat(buf, part); }
    push_string(vm, buf); free(buf); return 1;
}

static int posix_core_split(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value sv = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value dv = vm_cur_stack(vm)[vm_cur_sp(vm)];
    char *src = strdup(sv.type == VAL_STRING && sv.sval ? sv.sval : "");
    char *sep = strdup(dv.type == VAL_STRING && dv.sval ? dv.sval : "");
    pop(vm); pop(vm);
    int aidx = vm_array_new(vm);
    if (aidx < 0) { free(src); free(sep); push_nil(vm); return 1; }
    if (!sep[0]) {
        char *space = strdup(" ");
        free(sep);
        sep = space;
    }
    if (!sep) { free(src); push_nil(vm); return 1; }
    size_t sl = strlen(sep);
    const char *p = src;
    while (*p) {
        const char *q = strstr(p, sep);
        size_t n = q ? (size_t)(q - p) : strlen(p);
        char *part = malloc(n + 1);
        if (!part) break;
        memcpy(part, p, n); part[n] = '\0';
        Value item = { .type = VAL_STRING, .ival = 0, .sval = part };
        vm_array_push(vm, aidx, &item);
        free(part);
        if (!q) break;
        p = q + sl;
    }
    free(src); free(sep);
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL };
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
    return 1;
}

static int posix_core_chars(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    char *s = strdup(v.type == VAL_STRING && v.sval ? v.sval : "");
    pop(vm);
    int aidx = vm_array_new(vm);
    if (aidx < 0) { free(s); push_nil(vm); return 1; }
    for (size_t i = 0; s[i]; i++) {
        char ch[2] = { s[i], '\0' };
        Value item = { .type = VAL_STRING, .ival = 0, .sval = ch };
        vm_array_push(vm, aidx, &item);
    }
    free(s);
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL };
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
    return 1;
}

static int posix_core_ord(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    int n = v.type == VAL_STRING && v.sval && v.sval[0] ? (unsigned char)v.sval[0] : 0;
    pop(vm); push_int(vm, n); return 1;
}

static int posix_core_chr(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    char s[2] = { (char)(v.type == VAL_INT ? v.ival & 0xff : 0), '\0' };
    pop(vm); push_string(vm, s); return 1;
}

static int posix_core_keys(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    int didx = v.type == VAL_DICT ? v.ival - 1 : -1;
    pop(vm);
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    if (didx >= 0 && didx < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, didx);
        for (int i = 0; a && i + 1 < a->count; i += 2) vm_array_push(vm, aidx, &a->items[i]);
    }
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL };
    vm_cur_set_sp(vm, vm_cur_sp(vm) + 1); vm_cur_stack(vm)[vm_cur_sp(vm)] = out;
    return 1;
}

static int posix_core_has(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value key = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value dict = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    int found = 0;
    if (dict.type == VAL_DICT && dict.ival > 0 && dict.ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, dict.ival - 1);
        for (int i = 0; a && i + 1 < a->count; i += 2)
            if (val_eq(&a->items[i], &key)) { found = 1; break; }
    }
    pop(vm); pop(vm); push_bool(vm, found != 0); return 1;
}

static int posix_core_remove(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value key = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value obj = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    int removed = 0;
    if (obj.type == VAL_DICT && obj.ival > 0 && obj.ival - 1 < vm->arrayCount) {
        removed = vm_dict_remove(vm, obj.ival - 1, &key) ? 1 : 0;
    } else if (obj.type == VAL_ARRAY && key.type == VAL_INT && obj.ival > 0 && obj.ival - 1 < vm->arrayCount) {
        ArrayObj *a = vm_pool_slot(vm, obj.ival - 1);
        int idx = (int)key.ival;
        if (a && idx >= 0 && idx < a->count) {
            value_free(&a->items[idx]);
            for (int i = idx; i + 1 < a->count; i++) a->items[i] = a->items[i + 1];
            a->count--;
            a->items[a->count] = (Value){ .type = VAL_NIL, .ival = 0, .sval = NULL };
            removed = 1;
        }
    }
    pop(vm); pop(vm); push_bool(vm, removed != 0); return 1;
}

static int posix_core_substr(VM *vm) {
    if (vm_cur_sp(vm) < 2) return 0;
    Value sv = vm_cur_stack(vm)[vm_cur_sp(vm) - 2];
    int start = (int)vm_cur_stack(vm)[vm_cur_sp(vm) - 1].ival;
    int len = (int)vm_cur_stack(vm)[vm_cur_sp(vm)].ival;
    char *s = strdup(sv.type == VAL_STRING && sv.sval ? sv.sval : "");
    pop(vm); pop(vm); pop(vm);
    int sl = (int)strlen(s);
    if (start < 0) start = sl + start;
    if (start < 0) start = 0; if (start > sl) start = sl;
    /* `start` is already clamped into [0, sl] by the lines above, so `sl - start`
       lies in [0, sl] and cannot overflow.  `start + len` could: with len near
       INT_MAX the sum overflowed to a negative, the guard read false, and `len`
       stayed at ~2^31 -- so the malloc below asked for ~2 GB and the memcpy read
       that far past a string of length sl.  Measured: substr("abcdefghij", 5,
       2147483643) segfaulted on both runtimes.  Compare against the remaining
       length instead.  The WIN32 copy in src/runtime/runtime.c carries the same
       clamp and must stay the same rule.  See docs/AUDIT.md §1.62. */
    if (len < 0) len = 0; if (len > sl - start) len = sl - start;
    char *out = malloc((size_t)len + 1);
    if (!out) { free(s); push_string(vm, ""); return 1; }
    memcpy(out, s + start, (size_t)len); out[len] = '\0';
    push_string(vm, out); free(out); free(s); return 1;
}

static int posix_core_replace(VM *vm) {
    if (vm_cur_sp(vm) < 2) return 0;
    Value nv = vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value ov = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value sv = vm_cur_stack(vm)[vm_cur_sp(vm) - 2];
    char *s = strdup(sv.type == VAL_STRING && sv.sval ? sv.sval : "");
    char *old = strdup(ov.type == VAL_STRING && ov.sval ? ov.sval : "");
    char *newv = strdup(nv.type == VAL_STRING && nv.sval ? nv.sval : "");
    pop(vm); pop(vm); pop(vm);
    size_t sl = strlen(s), ol = strlen(old), nl = strlen(newv), cap = sl + 1;
    if (!ol) { push_string(vm, s); free(s); free(old); free(newv); return 1; }
    char *out = malloc(cap + 1); size_t used = 0;
    for (size_t i = 0; i < sl;) {
        const char *piece = (i + ol <= sl && memcmp(s + i, old, ol) == 0) ? newv : NULL;
        size_t pn = piece ? nl : 1;
        if (used + pn + 1 > cap) { while (used + pn + 1 > cap) cap *= 2; out = realloc(out, cap + 1); }
        if (piece) { memcpy(out + used, piece, pn); i += ol; } else out[used++] = s[i++];
        if (piece) used += pn;
    }
    out[used] = '\0'; push_string(vm, out);
    free(out); free(s); free(old); free(newv); return 1;
}

static int posix_core_startswith(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value p = vm_cur_stack(vm)[vm_cur_sp(vm)], s = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    const char *ss = s.type == VAL_STRING && s.sval ? s.sval : "";
    const char *pp = p.type == VAL_STRING && p.sval ? p.sval : "";
    int ok = strncmp(ss, pp, strlen(pp)) == 0; pop(vm); pop(vm); push_bool(vm, ok); return 1;
}

static int posix_core_endswith(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value p = vm_cur_stack(vm)[vm_cur_sp(vm)], s = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    const char *ss = s.type == VAL_STRING && s.sval ? s.sval : "";
    const char *pp = p.type == VAL_STRING && p.sval ? p.sval : "";
    size_t sl = strlen(ss), pl = strlen(pp); int ok = pl <= sl && memcmp(ss + sl - pl, pp, pl) == 0;
    pop(vm); pop(vm); push_bool(vm, ok); return 1;
}

static int posix_core_trim(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *s = v.type == VAL_STRING && v.sval ? v.sval : "";
    while (*s && strchr(" \t\r\n", *s)) s++;
    size_t n = strlen(s); while (n && strchr(" \t\r\n", s[n - 1])) n--;
    char *out = malloc(n + 1); if (!out) { pop(vm); push_string(vm, ""); return 1; }
    memcpy(out, s, n); out[n] = '\0'; pop(vm); push_string(vm, out); free(out); return 1;
}

static int posix_core_case(VM *vm, int upper) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    char *s = strdup(v.type == VAL_STRING && v.sval ? v.sval : "");
    for (char *p = s; *p; p++) if (upper && *p >= 'a' && *p <= 'z') *p -= 'a' - 'A'; else if (!upper && *p >= 'A' && *p <= 'Z') *p += 'a' - 'A';
    pop(vm); push_string(vm, s); free(s); return 1;
}
static int posix_core_upper(VM *vm) { return posix_core_case(vm, 1); }
static int posix_core_lower(VM *vm) { return posix_core_case(vm, 0); }

static int posix_core_index(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value sub = vm_cur_stack(vm)[vm_cur_sp(vm)], str = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    const char *s = str.type == VAL_STRING && str.sval ? str.sval : "";
    const char *p = sub.type == VAL_STRING && sub.sval ? sub.sval : "";
    const char *hit = strstr(s, p); int idx = hit ? (int)(hit - s) : -1;
    pop(vm); pop(vm); push_int(vm, idx); return 1;
}

static int posix_gc_auto(VM *vm) {
    if (vm_cur_sp(vm) >= 0) {
        Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
        /* The coercing accessor, on purpose: 'is this value truthy' is a
           question every tag has an answer to, so there is nothing here to
           refuse.  (int)v->fval was wrong for a different reason -- it read
           a bool's bits -- and val_as_double_coerce() is what fixed that.
           The strict val_as_double() would refuse a nil, and `if nil` is
           defined to be false.  See docs/AUDIT.md 1.85. */
        int on = val_as_double_coerce(v) != 0.0;
        vm->gc_enabled = on ? 1 : 0;
        if (on && vm->gc_threshold <= 0) vm->gc_threshold = 2.0 * 1024.0 * 1024.0;
        pop(vm);
    }
    push_int(vm, vm->gc_enabled);
    return 1;
}

static int posix_gc_now(VM *vm) {
    int running = 0;
    VmThread *me = vm_get_cur_thread();
    for (int i = 0; i < VM_MAX_THREADS; i++) {
        VmThread *tt = vm->threads[i];
        if (tt && tt != me && tt->running) running++;
    }
    if (vm->gc_enabled && running == 0) gc_collect(vm);
    else vm->gc_pending = 1;
    push_int(vm, 1);
    return 1;
}

static int posix_gc_stats(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) {
        push_nil(vm);
        return 1;
    }
    static const char *keys[] = { "runs", "freed", "enabled", "threshold", "used" };
    int64_t values[] = {
        vm->gc_runs, vm->gc_freed, vm->gc_enabled,
        (int64_t)vm->gc_threshold, (int64_t)vm->used_mem
    };
    for (int i = 0; i < 5; i++) {
        Value k = { .type = VAL_STRING, .ival = 1, .sval = (char *)keys[i], .ptr = NULL };
        Value v = { .type = VAL_INT, .ival = values[i], .sval = NULL, .ptr = NULL };
        vm_dict_set(vm, aidx, &k, &v);
    }
    Value dict = { .type = VAL_DICT, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &dict);
    return 1;
}
#include "../platform/dir.h"
#include "../platform/http_client.h"
#include "../platform/serial.h"
#include "../platform/im_process.h"

/* The contract is `random(n)`.  Called with no argument, this function used to
 * answer a value anyway -- and the value was not computed from anything the
 * caller passed.
 *
 * What actually happens, measured, not inferred.  The compiler emits
 * OP_CALL_BUILTIN with argc = 0, the VM sets vm->cur_argc = 0 and calls in
 * here, and this function's OWN first line declines:
 *
 *     if (vm_cur_sp(vm) < 0) return 0;       -- and 0 means "not handled"
 *
 * The stack really is empty, so it returns 0.  The dispatch then falls through
 * to
 *
 *     if (t->sp >= 0) { value_move(&R[ins.r1], &t->stack[t->sp]); t->sp--; }
 *
 * and with t->sp == -1 that does not run either -- so R[ins.r1] KEEPS ITS OLD
 * VALUE and the call's answer is whatever register happened to hold.  That is
 * a stale REGISTER, not a stale stack slot: in contract_test.im's own context
 * `str(random())` answered "true" and `r1 = random()` answered "k" (the string
 * json_parse had left in that register), and in a fresh program the same call
 * answers 0, because there the register was fresh.  Both are one defect.
 *
 * Because the decline is this function's own first line, an argument check
 * placed AFTER it never runs -- the sp guard swallows the call first.  The
 * argument-count test therefore goes BEFORE it, and the value test after, and
 * both use the same error path the strict accessors use.
 *
 * Two measured boundaries, so the next reader does not have to re-derive them:
 *   - vm->cur_argc is the argument count the instruction carries; the dispatch
 *     sets it immediately before calling a builtin (and src/mod/* consult it,
 *     while the builtins in this file consulted it zero times before this).
 *   - the language has no arity checking anywhere: a user function called with
 *     no arguments answers nil, and one called with too many answers its first
 *     argument.  So this is one site of a language-wide property, and this
 *     change does not claim to fix the property.
 * See docs/AUDIT.md 1.86. */
static int posix_random(VM *vm) {
    if (vm->cur_argc < 1) {
        vm_throw_kind(vm, "type_mismatch");
        push_int(vm, 0);
        return 1;
    }
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    pop(vm);
    if (v.type != VAL_INT && v.type != VAL_FLOAT && v.type != VAL_BOOL) {
        vm_throw_kind(vm, "type_mismatch");
        push_int(vm, 0);
        return 1;
    }
    int n = (v.type == VAL_INT || v.type == VAL_BOOL) ? v.ival : (int)v.fval;
    push_int(vm, n > 0 ? rand() % n : 0);
    return 1;
}
static int posix_sqrt(VM *vm) { if (vm_cur_sp(vm) < 0) return 0; Value v = vm_cur_stack(vm)[vm_cur_sp(vm)]; pop(vm); push_float(vm, sqrt(val_as_double(vm, &v))); return 1; }
static int posix_time_ms(VM *vm) { push_int(vm, (int)(im_platform_now_ms() & 0x7fffffff)); return 1; }
static int posix_sleep(VM *vm) { if (vm_cur_sp(vm) < 0) return 0; int ms=vm_cur_stack(vm)[vm_cur_sp(vm)].ival; pop(vm); if(ms>0) im_platform_sleep_ms((unsigned)ms); push_int(vm, 1); return 1; }
static int posix_read_file(VM *vm) { if(vm_cur_sp(vm)<0)return 0; Value v=vm_cur_stack(vm)[vm_cur_sp(vm)]; const char *p=v.sval?v.sval:""; FILE *f=fopen(p,"rb"); pop(vm); if(!f){push_string(vm,"");return 1;} fseek(f,0,SEEK_END); long n=ftell(f); fseek(f,0,SEEK_SET); char *b=(char*)malloc((size_t)n+1); if(!b){fclose(f);push_string(vm,"");return 1;} size_t got=(size_t)fread(b,1,(size_t)n,f); fclose(f); b[got]=0; push_string(vm,b); free(b); return 1; }
static int posix_write_file(VM *vm) { if(vm_cur_sp(vm)<1)return 0; Value data=vm_cur_stack(vm)[vm_cur_sp(vm)], path=vm_cur_stack(vm)[vm_cur_sp(vm)-1]; FILE *f=fopen(path.sval?path.sval:"","wb"); int ok=0; if(f){fputs(data.sval?data.sval:"",f); fclose(f); ok=1;} vm_cur_set_sp(vm,vm_cur_sp(vm)-2); push_int(vm,ok); return 1; }
static int posix_input(VM *vm) { if(vm_cur_sp(vm)>=0) pop(vm); char b[1024]; if(fgets(b,sizeof b,stdin)){size_t n=strlen(b); if(n&&b[n-1]=='\n')b[n-1]=0; push_string(vm,b);} else push_string(vm,""); return 1; }
static int posix_env(VM *vm) { if(vm_cur_sp(vm)<0)return 0; Value v=vm_cur_stack(vm)[vm_cur_sp(vm)]; char b[4096]; int r=im_platform_getenv(v.sval?v.sval:"",b,sizeof b); pop(vm); push_string(vm,r==0?b:""); return 1; }
static int posix_capability(VM *vm) { if(vm_cur_sp(vm)<0)return 0; Value v=vm_cur_stack(vm)[vm_cur_sp(vm)]; int ok=im_platform_has_capability(v.sval?v.sval:""); pop(vm); push_bool(vm,ok); return 1; }
static int posix_mkdir(VM *vm) { if(vm_cur_sp(vm)<0)return 0; Value v=vm_cur_stack(vm)[vm_cur_sp(vm)]; int ok=im_platform_mkdirs(v.sval?v.sval:"")==0; pop(vm); push_bool(vm,ok); return 1; }
static int posix_list_dir(VM *vm) { if(vm_cur_sp(vm)<0)return 0; Value v=vm_cur_stack(vm)[vm_cur_sp(vm)]; ImDir *d=im_dir_open(v.sval?v.sval:""); pop(vm); if(!d){push_string(vm,"");return 1;} char n[512], all[4096]; all[0]=0; int first=1, isdir=0; while(im_dir_next_ex(d,n,sizeof n,&isdir)>0){ if(!first) strncat(all,"\n",sizeof all-strlen(all)-1); strncat(all,n,sizeof all-strlen(all)-1); first=0; } im_dir_close(d); push_string(vm,all); return 1; }

static int posix_http_req(VM *vm, int post) {
    int need = post ? 1 : 0; if (vm_cur_sp(vm) < need) return 0;
    Value uv = vm_cur_stack(vm)[vm_cur_sp(vm) - need]; Value dv = post ? vm_cur_stack(vm)[vm_cur_sp(vm)] : uv;
    char out[65536] = {0}; int status = 0;
    int ok = im_http_request(post ? "POST" : "GET", uv.sval ? uv.sval : "", post ? (dv.sval ? dv.sval : "") : NULL, out, sizeof out, &status) == 0 && status >= 200 && status < 400;
    vm_cur_set_sp(vm, vm_cur_sp(vm) - (post ? 2 : 1)); push_string(vm, ok ? out : ""); return 1;
}
static int posix_http_get(VM *vm) { return posix_http_req(vm, 0); }
static int posix_http_post(VM *vm) { return posix_http_req(vm, 1); }
static int posix_exec(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *cmd = v.type == VAL_STRING && v.sval ? v.sval : "";
    char out[65536] = {0};
    (void)im_process_capture(cmd, out, sizeof out, 15000);
    pop(vm); push_string(vm, out); return 1;
}
/* Hardware/UI operations keep the same names on POSIX.  Until a host grants
 * the corresponding PAL capability they fail deterministically instead of
 * becoming unknown builtins (which makes portable scripts diagnosable). */
static int posix_unsupported(VM *vm) {
    int n = vm_cur_sp(vm) + 1; if (n > 0) vm_cur_set_sp(vm, -1); push_int(vm, -1); return 1;
}
static int posix_serial_open(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value bv = vm_cur_stack(vm)[vm_cur_sp(vm)], pv = vm_cur_stack(vm)[vm_cur_sp(vm)-1];
    const char *path = pv.sval ? pv.sval : ""; int baud = bv.type == VAL_INT ? bv.ival : 9600;
    int fd = im_serial_open(path, baud);
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    if (fd < 0) { push_int(vm, -1); return 1; }
    push_int(vm, fd); return 1;
}
static int posix_serial_write(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value hv=vm_cur_stack(vm)[vm_cur_sp(vm)-1], dv=vm_cur_stack(vm)[vm_cur_sp(vm)];
    int n = (hv.type == VAL_INT && dv.type == VAL_STRING && dv.sval) ? im_serial_write(hv.ival, dv.sval, strlen(dv.sval)) : -1;
    vm_cur_set_sp(vm, vm_cur_sp(vm)-2); push_int(vm, n < 0 ? -1 : n); return 1;
}
static int posix_serial_read(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value hv=vm_cur_stack(vm)[vm_cur_sp(vm)-1], nv=vm_cur_stack(vm)[vm_cur_sp(vm)];
    int cap = nv.type == VAL_INT ? nv.ival : 256; if (cap < 1) cap = 1; if (cap > 65536) cap = 65536;
    char *buf = (char*)malloc((size_t)cap + 1); int n = (hv.type == VAL_INT) ? im_serial_read(hv.ival, buf, (size_t)cap) : -1;
    if (n < 0) n = 0;
    buf[n] = 0; vm_cur_set_sp(vm, vm_cur_sp(vm)-2); push_string(vm, buf); free(buf); return 1;
}
static int posix_serial_close(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value hv=vm_cur_stack(vm)[vm_cur_sp(vm)]; int ok = hv.type == VAL_INT && im_serial_close(hv.ival) == 0; pop(vm); push_int(vm, ok ? 1 : 0); return 1;
}

static int posix_usage(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    const char *keys[] = { "mem", "mem_limit", "threads", "threads_limit",
                           "time", "time_limit", "inst_limit" };
    double vals[] = { vm->used_mem, vm->limit_mem, (double)vm->active_threads,
                      (double)vm->limit_threads,
                      vm->t_start ? (double)(im_platform_now_ms() - vm->t_start) / 1000.0 : 0.0,
                      vm->limit_time, vm->limit_inst };
    for (int i = 0; i < 7; i++) {
        Value k = { .type = VAL_STRING, .ival = 1, .sval = (char *)keys[i], .ptr = NULL };
        Value v = { .type = VAL_FLOAT, .fval = vals[i], .sval = NULL, .ptr = NULL };
        vm_dict_set(vm, aidx, &k, &v);
    }
    Value out = { .type = VAL_DICT, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &out);
    return 1;
}

static int posix_mod_limit(VM *vm) {
    int argc = vm_cur_sp(vm) + 1;
    double mem = 0, vram = 0, time = 0;
    if (argc > 0) {
        Value v = vm_cur_stack(vm)[argc - 1];
        time = v.type == VAL_INT ? (double)v.ival : v.type == VAL_FLOAT ? v.fval : 0;
    }
    if (argc > 1) {
        Value v = vm_cur_stack(vm)[argc - 2];
        vram = v.type == VAL_INT ? (double)v.ival : v.type == VAL_FLOAT ? v.fval : 0;
    }
    if (argc > 2) {
        Value v = vm_cur_stack(vm)[argc - 3];
        mem = v.type == VAL_INT ? (double)v.ival : v.type == VAL_FLOAT ? v.fval : 0;
    }
    vm_cur_set_sp(vm, -1);
    vm->limit_mem = mem > 0 ? mem * 1048576.0 : 0;
    vm->limit_vram = vram > 0 ? vram * 1048576.0 : 0;
    vm->limit_time = time;
    push_int(vm, 1);
    return 1;
}

static int posix_mod_usage(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    Value k = { .type = VAL_STRING, .ival = 1, .sval = "mem", .ptr = NULL };
    Value v = { .type = VAL_FLOAT, .fval = vm->used_mem, .sval = NULL, .ptr = NULL };
    vm_dict_set(vm, aidx, &k, &v);
    k.sval = "time";
    v.fval = vm->t_start ? (double)(im_platform_now_ms() - vm->t_start) / 1000.0 : 0.0;
    vm_dict_set(vm, aidx, &k, &v);
    Value out = { .type = VAL_DICT, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &out);
    return 1;
}

static int posix_list_params(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    for (int i = 0; i < vm->globalCount; i++) {
        const char *name = vm->globals[i].name;
        if (!name || strncmp(name, "u.", 2) == 0 || !strchr(name, '.')) continue;
        Value v = { .type = VAL_STRING, .ival = 0, .sval = (char *)name, .ptr = NULL };
        vm_array_push(vm, aidx, &v);
    }
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &out);
    return 1;
}

static int posix_atomic_find(VM *vm, const char *name, int create) {
    if (!name) return -1;
    for (int i = 0; i < vm->globalCount; i++)
        if (vm->globals[i].name && strcmp(vm->globals[i].name, name) == 0) return i;
    if (!create) return -1;
    VM_LOCK(vm);
    for (int i = 0; i < vm->globalCount; i++)
        if (vm->globals[i].name && strcmp(vm->globals[i].name, name) == 0) {
            VM_UNLOCK(vm); return i;
        }
    if (vm->globalCount >= vm->globalCap) vm_global_grow(vm, vm->globalCount);
    int idx = vm->globalCount++;
    vm->globals[idx].name = strdup(name);
    vm->globals[idx].val = (Value){ .type = VAL_INT, .ival = 0, .sval = NULL, .ptr = NULL };
    VM_UNLOCK(vm);
    return idx;
}

static int posix_atomic_add(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value name = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value delta = vm_cur_stack(vm)[vm_cur_sp(vm)];
    long long d = val_as_int(vm, &delta);
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    /* A name that is not a string is a caller error, not an empty counter:
       raising is the one answer that cannot be mistaken for success.  The
       check must come BEFORE the lookup, because posix_atomic_find folds
       "this is not a string" and "there is no such name" into the same -1 --
       one return value carrying two different decisions, which is the defect
       this whole family keeps producing.  A slot that holds no integer is a
       different question (runtime state) and still answers 0 without being
       touched.  See docs/SYNTAX.md 7.1 D14. */
    if (name.type != VAL_STRING) { vm_throw_kind(vm, "type_mismatch"); return 1; }
    int idx = posix_atomic_find(vm, name.sval, 1);
    if (idx < 0) { push_int(vm, 0); return 1; }
    /* Same rule as posix_atomic_get: a slot that is not VAL_INT holds no
       integer, so there is no counter to add to.  Without this, the CAS loop
       below read and wrote `val.ival` on a slot whose live member was `fval`
       or `sval` -- atomic_add("h", 0) on `h = 2.5` answered 4612811918334230528
       and destroyed the 2.5.  Answering 0 and leaving the slot alone is the
       same answer the family already gives when the name does not resolve. */
    if (vm->globals[idx].val.type != VAL_INT) { push_int(vm, 0); return 1; }
    /* int64, like the language: a 32-bit `int old` here turned
       atomic_add("k", 3000000000) into -1294967296 -- silently, exit code 0.
       The CAS loop is what makes the sum checkable at all: a bare
       __sync_fetch_and_add cannot see its own overflow, and `+` raises
       numeric_overflow for exactly this case, so this must too. */
    long long old = __sync_fetch_and_add(&vm->globals[idx].val.ival, 0);
    for (;;) {
        long long next;
        if (__builtin_add_overflow(old, d, &next)) {
            vm->globals[idx].val.type = VAL_INT;
            vm_throw_kind(vm, "numeric_overflow");
            return 1;
        }
        long long seen = __sync_val_compare_and_swap(&vm->globals[idx].val.ival, old, next);
        if (seen == old) { old = next; break; }
        old = seen;
    }
    vm->globals[idx].val.type = VAL_INT;
    push_int(vm, old);
    return 1;
}

static int posix_atomic_get(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value name = vm_cur_stack(vm)[vm_cur_sp(vm)];
    pop(vm);
    /* A name that is not a string is a caller error, not an empty counter:
       raising is the one answer that cannot be mistaken for success.  The
       check must come BEFORE the lookup, because posix_atomic_find folds
       "this is not a string" and "there is no such name" into the same -1 --
       one return value carrying two different decisions, which is the defect
       this whole family keeps producing.  A slot that holds no integer is a
       different question (runtime state) and still answers 0 without being
       touched.  See docs/SYNTAX.md 7.1 D14. */
    if (name.type != VAL_STRING) { vm_throw_kind(vm, "type_mismatch"); return 1; }
    int idx = posix_atomic_find(vm, name.sval, 0);
    /* Read the union member that matches `type`, and only that one.  This used
       to answer `__sync_add_and_fetch(&...ival, 0)` whatever the slot held, so
       atomic_get("y") on `y = 1.5` answered 4609434218613702656 -- the IEEE754
       bits of 1.5 -- silently, exit code 0.  A slot that holds no integer is
       not an integer counter, and the answer for "no such counter" is already
       0 on both platforms (see the `idx < 0` case above and below). */
    push_int(vm, (idx < 0 || vm->globals[idx].val.type != VAL_INT)
                     ? 0
                     : __sync_add_and_fetch(&vm->globals[idx].val.ival, 0));
    return 1;
}

static int posix_atomic_set(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value name = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value value = vm_cur_stack(vm)[vm_cur_sp(vm)];
    long long val = val_as_int(vm, &value);
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    /* A name that is not a string is a caller error, not an empty counter:
       raising is the one answer that cannot be mistaken for success.  The
       check must come BEFORE the lookup, because posix_atomic_find folds
       "this is not a string" and "there is no such name" into the same -1 --
       one return value carrying two different decisions, which is the defect
       this whole family keeps producing.  A slot that holds no integer is a
       different question (runtime state) and still answers 0 without being
       touched.  See docs/SYNTAX.md 7.1 D14. */
    if (name.type != VAL_STRING) { vm_throw_kind(vm, "type_mismatch"); return 1; }
    int idx = posix_atomic_find(vm, name.sval, 1);
    if (idx < 0) { push_int(vm, 0); return 1; }
    __sync_lock_test_and_set(&vm->globals[idx].val.ival, val);
    vm->globals[idx].val.type = VAL_INT;
    push_int(vm, val);
    return 1;
}

static double posix_entity_arg(VM *vm, int index) {
    Value v = vm_cur_stack(vm)[index];
    return v.type == VAL_INT ? (double)v.ival : v.type == VAL_FLOAT ? v.fval : 0;
}

/* Script-side entity_get also reads dict templates through the __base__ chain.
 * Native handles keep the six SoA fields; dict values are the same property
 * operation entity.im used to define in script. */
static Value posix_entity_dict_get(VM *vm, Value obj, Value key) {
    Value nil = { .type = VAL_NIL, .ival = 0, .sval = NULL, .ptr = NULL };
    Value cur = obj;
    while (cur.type == VAL_DICT && cur.ival > 0 && cur.ival - 1 < vm->arrayCount) {
        int aidx = cur.ival - 1;
        if (vm_dict_has(vm, aidx, &key)) {
            Value found = vm_dict_get(vm, aidx, &key);
            value_free(&cur);
            return found;
        }
        Value base_key = { .type = VAL_STRING, .ival = 0, .sval = (char*)"__base__", .ptr = NULL };
        if (!vm_dict_has(vm, aidx, &base_key)) break;
        Value next = vm_dict_get(vm, aidx, &base_key);
        value_free(&cur);
        cur = next;
    }
    value_free(&cur);
    return nil;
}

static int posix_entity_spawn(VM *vm) {
    int argc = vm_cur_sp(vm) + 1;
    if (argc < 3) return 0;
    double x = posix_entity_arg(vm, argc - 3), y = posix_entity_arg(vm, argc - 2);
    int kind = (int)posix_entity_arg(vm, argc - 1);
    vm_cur_set_sp(vm, -1);
    int id;
    if (vm->ent_free_head >= 0) {
        id = vm->ent_free_head;
        vm->ent_free_head = vm->ent_free[id];
    } else {
        if (vm->ent_count >= vm->ent_cap) {
            int nc = vm->ent_cap ? vm->ent_cap * 2 : 1024;
            vm->ent_x = realloc(vm->ent_x, (size_t)nc * sizeof(float));
            vm->ent_y = realloc(vm->ent_y, (size_t)nc * sizeof(float));
            vm->ent_vx = realloc(vm->ent_vx, (size_t)nc * sizeof(float));
            vm->ent_vy = realloc(vm->ent_vy, (size_t)nc * sizeof(float));
            vm->ent_hp = realloc(vm->ent_hp, (size_t)nc * sizeof(int));
            vm->ent_kind = realloc(vm->ent_kind, (size_t)nc * sizeof(int));
            vm->ent_free = realloc(vm->ent_free, (size_t)nc * sizeof(int));
            vm->ent_cap = nc;
        }
        id = vm->ent_count++;
    }
    vm->ent_x[id] = (float)x; vm->ent_y[id] = (float)y;
    vm->ent_vx[id] = vm->ent_vy[id] = 0;
    vm->ent_hp[id] = 1; vm->ent_kind[id] = kind;
    vm->ent_grid_dirty = 1;
    push_int(vm, id);
    return 1;
}

static int posix_entity_kill(VM *vm) {
    int argc = vm_cur_sp(vm) + 1;
    if (argc < 1) return 0;
    int id = (int)posix_entity_arg(vm, argc - 1);
    vm_cur_set_sp(vm, -1);
    if (id < 0 || id >= vm->ent_count || vm->ent_hp[id] < 0) { push_int(vm, 0); return 1; }
    vm->ent_hp[id] = -1; vm->ent_free[id] = vm->ent_free_head;
    vm->ent_free_head = id; vm->ent_grid_dirty = 1;
    push_int(vm, 1);
    return 1;
}

static int posix_entity_count(VM *vm) {
    vm_cur_set_sp(vm, -1);
    push_int(vm, vm->ent_count);
    return 1;
}

static int posix_entity_clear(VM *vm) {
    vm_cur_set_sp(vm, -1);
    vm->ent_count = 0; vm->ent_free_head = -1; vm->ent_grid_dirty = 1;
    push_int(vm, 1);
    return 1;
}

static int posix_entity_set(VM *vm) {
    int n = vm->cur_argc;
    if (n < 3) return 0;
    int sp = vm_cur_sp(vm);
    Value obj = vm_cur_stack(vm)[sp - 2];
    Value key = vm_cur_stack(vm)[sp - 1];
    Value val = vm_cur_stack(vm)[sp];
    if (obj.type == VAL_DICT && obj.ival > 0 && obj.ival - 1 < vm->arrayCount) {
        vm_dict_set(vm, obj.ival - 1, &key, &val);
        Value out = { .type = VAL_NIL, .ival = 0, .sval = NULL, .ptr = NULL };
        vm_value_assign(&out, &val);
        vm_cur_set_sp(vm, sp - n);
        if (!vm_push_value(vm, &out)) value_free(&out);
        return 1;
    }
    double value = posix_entity_arg(vm, sp);
    int id = (int)posix_entity_arg(vm, sp - 2);
    int ok = 0;
    if (id >= 0 && id < vm->ent_count && vm->ent_hp[id] >= 0 && key.type == VAL_STRING) {
        if (!strcmp(key.sval, "x")) { vm->ent_x[id] = (float)value; vm->ent_grid_dirty = 1; ok = 1; }
        else if (!strcmp(key.sval, "y")) { vm->ent_y[id] = (float)value; vm->ent_grid_dirty = 1; ok = 1; }
        else if (!strcmp(key.sval, "vx")) { vm->ent_vx[id] = (float)value; ok = 1; }
        else if (!strcmp(key.sval, "vy")) { vm->ent_vy[id] = (float)value; ok = 1; }
        else if (!strcmp(key.sval, "hp")) { vm->ent_hp[id] = (int)value; ok = 1; }
        else if (!strcmp(key.sval, "kind")) { vm->ent_kind[id] = (int)value; ok = 1; }
    }
    vm_cur_set_sp(vm, sp - n);
    push_int(vm, ok);
    return 1;
}

static int posix_entity_get(VM *vm) {
    int n = vm->cur_argc;
    if (n < 2) return 0;
    int sp = vm_cur_sp(vm);
    Value obj = vm_cur_stack(vm)[sp - 1];
    Value key = vm_cur_stack(vm)[sp];
    if (obj.type == VAL_DICT) {
        Value out = posix_entity_dict_get(vm, obj, key);
        vm_cur_set_sp(vm, sp - n);
        if (!vm_push_value(vm, &out)) value_free(&out);
        return 1;
    }
    int id = (int)posix_entity_arg(vm, sp - 1);
    Value out = { .type = VAL_NIL, .ival = 0, .sval = NULL, .ptr = NULL };
    if (id >= 0 && id < vm->ent_count && vm->ent_hp[id] >= 0 && key.type == VAL_STRING) {
        if (!strcmp(key.sval, "x")) { out.type = VAL_FLOAT; out.fval = vm->ent_x[id]; }
        else if (!strcmp(key.sval, "y")) { out.type = VAL_FLOAT; out.fval = vm->ent_y[id]; }
        else if (!strcmp(key.sval, "vx")) { out.type = VAL_FLOAT; out.fval = vm->ent_vx[id]; }
        else if (!strcmp(key.sval, "vy")) { out.type = VAL_FLOAT; out.fval = vm->ent_vy[id]; }
        else if (!strcmp(key.sval, "hp")) { out.type = VAL_INT; out.ival = vm->ent_hp[id]; }
        else if (!strcmp(key.sval, "kind")) { out.type = VAL_INT; out.ival = vm->ent_kind[id]; }
    }
    vm_cur_set_sp(vm, sp - n);
    vm_push_value(vm, &out);
    return 1;
}

static int posix_entity_neighbors(VM *vm) {
    int argc = vm_cur_sp(vm) + 1;
    if (argc < 3) return 0;
    double x = posix_entity_arg(vm, argc - 3), y = posix_entity_arg(vm, argc - 2);
    double r = posix_entity_arg(vm, argc - 1);
    vm_cur_set_sp(vm, -1);
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    double rr = r * r;
    for (int i = 0; i < vm->ent_count; i++) {
        if (vm->ent_hp[i] < 0) continue;
        double dx = vm->ent_x[i] - x, dy = vm->ent_y[i] - y;
        if (dx * dx + dy * dy <= rr) {
            Value id = { .type = VAL_INT, .ival = i, .sval = NULL, .ptr = NULL };
            vm_array_push(vm, aidx, &id);
        }
    }
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &out);
    return 1;
}

static int posix_entity_at(VM *vm) {
    int argc = vm_cur_sp(vm) + 1;
    if (argc < 2) return 0;
    double x = posix_entity_arg(vm, argc - 2), y = posix_entity_arg(vm, argc - 1);
    vm_cur_set_sp(vm, -1);
    for (int i = 0; i < vm->ent_count; i++) {
        if (vm->ent_hp[i] >= 0 && vm->ent_x[i] == (float)x && vm->ent_y[i] == (float)y) {
            push_int(vm, i); return 1;
        }
    }
    push_int(vm, -1);
    return 1;
}

static int posix_spi_meta(VM *vm) {
    if (vm_cur_sp(vm) < 2) return 0;
    Value id = vm_cur_stack(vm)[vm_cur_sp(vm) - 2];
    Value version = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value caps = vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *name = id.type == VAL_STRING ? id.sval : "anon";
    int mask = caps.type == VAL_INT ? caps.ival : 0;
    if (caps.type == VAL_STRING && caps.sval) {
        /* One production point, shared with the Windows runtime: vm_parse_caps
           matches a whole comma-separated token.  This used to be six strstr
           calls over the whole string, so "audio" granted CAP_IO and "ionet"
           granted CAP_IO|CAP_NET.  See docs/AUDIT.md 1.50. */
        mask |= vm_parse_caps(caps.sval);
    }
    vm->mod_caps = mask;
    int found = -1;
    for (int i = 0; i < vm->modCount; i++) if (!strcmp(vm->mods[i].id, name)) found = i;
    if (found < 0 && vm->modCount < 32) found = vm->modCount++;
    if (found >= 0) {
        snprintf(vm->mods[found].id, sizeof vm->mods[found].id, "%s", name);
        vm->mods[found].version = (int)val_as_int(vm, &version);
        vm->mods[found].caps = mask;
    }
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 3);
    return 1;
}

static int posix_spi_on(VM *vm) {
    if (vm_cur_sp(vm) < 1) { push_int(vm, 0); return 1; }
    Value event = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value function = vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *event_name = event.type == VAL_STRING ? event.sval : "";
    const char *function_name = function.type == VAL_STRING ? function.sval : "";
    int tidx = -1;
    if (vm->code) {
        for (int i = 0; i < vm->code->thread_count; i++) {
            if (vm->code->thread_names[i] && !strcmp(vm->code->thread_names[i], function_name)) {
                tidx = i;
                break;
            }
        }
    }
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    if (tidx < 0) { push_int(vm, 0); return 1; }
    VM_LOCK(vm);
    if (vm->spi_sub_count >= vm->spi_sub_cap) {
        int cap = vm->spi_sub_cap ? vm->spi_sub_cap * 2 : 8;
        SpiSub *subs = realloc(vm->spi_subs, (size_t)cap * sizeof(*subs));
        if (subs) { vm->spi_subs = subs; vm->spi_sub_cap = cap; }
    }
    int ok = 0;
    if (vm->spi_sub_count < vm->spi_sub_cap) {
        vm->spi_subs[vm->spi_sub_count].event = strdup(event_name ? event_name : "");
        vm->spi_subs[vm->spi_sub_count].tidx = tidx;
        vm->spi_sub_count++;
        ok = 1;
    }
    VM_UNLOCK(vm);
    push_int(vm, ok);
    return 1;
}

static int posix_spi_emit(VM *vm) {
    if (vm_cur_sp(vm) < 1) { push_int(vm, 0); return 1; }
    Value event = vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    Value data = vm_cur_stack(vm)[vm_cur_sp(vm)];
    const char *event_name = event.type == VAL_STRING ? event.sval : "";
    Value published = data;
    if (data.type == VAL_STRING) {
        published.type = VAL_STRING;
        published.ival = 1;
        published.sval = (char *)vm_intern(vm, data.sval ? data.sval : "");
    }
    for (int i = 0; i < vm->globalCount; i++) {
        if (vm->globals[i].name && !strcmp(vm->globals[i].name, "__spi_data")) {
            vm_value_assign(&vm->globals[i].val, &published);
            break;
        }
    }
    VmThread *current = vm_get_cur_thread();
    int fired = 0;
    for (int i = 0; i < vm->spi_sub_count; i++) {
        if (strcmp(vm->spi_subs[i].event, event_name ? event_name : "")) continue;
        VmThread *thread = vm_os_thread_start(vm, vm->code, vm->spi_subs[i].tidx, current, 0);
        if (!thread) continue;
        if (thread->os_handle) {
            if (im_thread_join(thread->os_handle, 3000) == 0) {
                im_thread_close(thread->os_handle);
                thread->os_handle = NULL;
            }
        }
        fired++;
    }
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    push_int(vm, fired);
    return 1;
}

static int posix_spi_caps(VM *vm) { push_int(vm, vm->mod_caps); return 1; }

static int posix_spi_has(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value v = vm_cur_stack(vm)[vm_cur_sp(vm)];
    int bi = v.type == VAL_STRING ? builtin_lookup(vm, v.sval ? v.sval : "") : -1;
    int ok = 0;
    if (bi >= 0 && !(vm->safe_mode && (vm->builtins[bi].flags & 1)) &&
        (vm->mod_caps < 0 || !(vm->builtins[bi].flags & CAP_MASK) ||
         (vm->mod_caps & vm->builtins[bi].flags))) ok = 1;
    pop(vm); push_int(vm, ok); return 1;
}

static int posix_spi_mods(VM *vm) {
    int aidx = vm_array_new(vm);
    if (aidx < 0) { push_nil(vm); return 1; }
    for (int i = 0; i < vm->modCount; i++) {
        int didx = vm_array_new(vm);
        if (didx < 0) continue;
        Value k = { .type = VAL_STRING, .ival = 1, .sval = "id", .ptr = NULL };
        Value v = { .type = VAL_STRING, .ival = 1, .sval = vm->mods[i].id, .ptr = NULL };
        vm_dict_set(vm, didx, &k, &v);
        k.sval = "version"; v.type = VAL_INT; v.ival = vm->mods[i].version; v.sval = NULL;
        vm_dict_set(vm, didx, &k, &v);
        k.sval = "caps"; v.ival = vm->mods[i].caps;
        vm_dict_set(vm, didx, &k, &v);
        Value d = { .type = VAL_DICT, .ival = didx + 1, .sval = NULL, .ptr = NULL };
        vm_array_push(vm, aidx, &d);
    }
    Value out = { .type = VAL_ARRAY, .ival = aidx + 1, .sval = NULL, .ptr = NULL };
    vm_push_value(vm, &out);
    return 1;
}

/* POSIX baseline keeps the portable runtime surface available. APIs that
 * require the host compiler or a platform-specific persistence format fail
 * explicitly until their backend is shared with this runtime. */
/* Defined at the end of this file; the six names below must be visible
 * here, and runtime.c / runtime_posix.c are compiled one at a time. */
static int posix_bit_and(VM *vm);
static int posix_bit_or(VM *vm);
static int posix_bit_xor(VM *vm);
static int posix_bit_not(VM *vm);
static int posix_shl(VM *vm);
static int posix_shr(VM *vm); static int posix_write_bytes(VM *vm); /* binary-safe write_file sibling, defined at the end of this file */
void runtime_register_builtins(VM *vm) {
    vm_register_builtin(vm, "random", posix_random);
    vm_register_builtin(vm, "sqrt", posix_sqrt);
    vm_register_builtin(vm, "time_ms", posix_time_ms);
    vm_register_builtin(vm, "sleep_ms", posix_sleep);
    vm_register_builtin(vm, "read_file", posix_read_file);
    vm_register_builtin(vm, "write_file", posix_write_file); vm_register_builtin(vm, "write_bytes", posix_write_bytes);
    vm_register_builtin(vm, "input", posix_input);
    vm_register_builtin(vm, "env", posix_env);
    vm_register_builtin(vm, "mkdir", posix_mkdir);
    vm_register_builtin(vm, "list_dir", posix_list_dir);
    vm_register_builtin(vm, "http_get", posix_http_get);
    vm_register_builtin(vm, "http_post", posix_http_post);
    vm_register_builtin_full(vm, "exec", posix_exec, 1 | CAP_PROC, 0);
    vm_register_builtin(vm, "serial_open", posix_serial_open);
    vm_register_builtin(vm, "serial_write", posix_serial_write);
    vm_register_builtin(vm, "serial_read", posix_serial_read);
    vm_register_builtin(vm, "serial_close", posix_serial_close);
    vm_register_builtin(vm, "key_press", posix_unsupported);
    vm_register_builtin(vm, "mouse_move", posix_unsupported);
    vm_register_builtin(vm, "mouse_click", posix_unsupported);
    vm_register_builtin(vm, "has_capability", posix_capability);
    vm_register_builtin(vm, "len", posix_core_len);
    vm_register_builtin(vm, "size", posix_core_size);
    vm_register_builtin(vm, "count", posix_core_count);
    vm_register_builtin(vm, "str", posix_core_str);
    vm_register_builtin(vm, "bool", posix_core_bool);
    vm_register_builtin(vm, "int", posix_core_int);
    vm_register_builtin(vm, "float", posix_core_float);
    vm_register_builtin(vm, "round", posix_core_round);
    vm_register_builtin(vm, "match", posix_core_match);
    vm_register_builtin(vm, "args", posix_core_args);
    vm_register_builtin(vm, "type", posix_core_type);
    vm_register_builtin(vm, "range", posix_core_range);
    /* T2: the declaration question, split off .range so .range could stop
       reading syntax.  Registered next to range because they are a pair and a
       reader looking for one should find the other. */
    vm_register_builtin(vm, "declared", posix_core_declared);
    vm_register_builtin(vm, "list", posix_core_list);
    vm_register_builtin(vm, "sum", posix_core_sum);
    vm_register_builtin(vm, "push", posix_core_push);
    vm_register_builtin(vm, "pop", posix_core_pop);
    vm_register_builtin(vm, "join", posix_core_join);
    vm_register_builtin(vm, "split", posix_core_split);
    vm_register_builtin(vm, "chars", posix_core_chars);
    vm_register_builtin(vm, "ord", posix_core_ord);
    vm_register_builtin(vm, "chr", posix_core_chr);
    vm_register_builtin(vm, "keys", posix_core_keys);
    vm_register_builtin(vm, "has", posix_core_has);
    vm_register_builtin(vm, "remove", posix_core_remove);
    vm_register_builtin(vm, "substr", posix_core_substr);
    vm_register_builtin(vm, "replace", posix_core_replace);
    vm_register_builtin(vm, "startswith", posix_core_startswith);
    vm_register_builtin(vm, "endswith", posix_core_endswith);
    vm_register_builtin(vm, "trim", posix_core_trim);
    vm_register_builtin(vm, "upper", posix_core_upper);
    vm_register_builtin(vm, "lower", posix_core_lower);
    vm_register_builtin(vm, "index", posix_core_index);
    vm_register_builtin(vm, "gc_auto", posix_gc_auto);
    vm_register_builtin(vm, "gc_now", posix_gc_now);
    vm_register_builtin(vm, "gc_stats", posix_gc_stats);
    vm_register_builtin_full(vm, "vm_exec", im_builtin_vm_exec, 1 | CAP_DBG | CAP_PROC, 0);
    vm_register_builtin(vm, "usage", posix_usage);
    vm_register_builtin_full(vm, "load_params", posix_unsupported, 1 | CAP_IO, 0);
    vm_register_builtin_full(vm, "save_params", posix_unsupported, 1 | CAP_IO, 0);
    vm_register_builtin(vm, "list_params", posix_list_params);
    vm_register_builtin(vm, "spi_meta", posix_spi_meta);
    vm_register_builtin(vm, "spi_on", posix_spi_on);
    vm_register_builtin(vm, "spi_emit", posix_spi_emit);
    vm_register_builtin(vm, "spi_caps", posix_spi_caps);
    vm_register_builtin(vm, "spi_has", posix_spi_has);
    vm_register_builtin(vm, "spi_mods", posix_spi_mods);
    vm_register_builtin(vm, "mod_limit", posix_mod_limit);
    vm_register_builtin(vm, "mod_usage", posix_mod_usage);
    vm_register_builtin(vm, "atomic_add", posix_atomic_add);
    vm_register_builtin(vm, "atomic_get", posix_atomic_get);
    vm_register_builtin(vm, "atomic_set", posix_atomic_set);
    vm_register_builtin(vm, "entity_spawn", posix_entity_spawn);
    vm_register_builtin(vm, "entity_kill", posix_entity_kill);
    vm_register_builtin(vm, "entity_set", posix_entity_set);
    vm_register_builtin(vm, "entity_get", posix_entity_get);
    vm_register_builtin(vm, "entity_count", posix_entity_count);
    vm_register_builtin(vm, "entity_clear", posix_entity_clear);
    vm_register_builtin(vm, "entity_neighbors", posix_entity_neighbors);
    vm_register_builtin(vm, "entity_at", posix_entity_at);
    vm_register_builtin(vm, "bit_and", posix_bit_and);
    vm_register_builtin(vm, "bit_or", posix_bit_or);
    vm_register_builtin(vm, "bit_xor", posix_bit_xor);
    vm_register_builtin(vm, "bit_not", posix_bit_not);
    vm_register_builtin(vm, "shl", posix_shl);
    vm_register_builtin(vm, "shr", posix_shr);
}

/* record_load_from_file / record_save_to_file are provided by
   src/mod/record_mod.c (now built on POSIX as well) */

/* ---------- bitwise builtins (v0.7 A1) ----------
 * `Z` today is `long long ival` -- tag `VAL_INT` (src/vm/vm.h:22), payload the
 * anonymous union at src/vm/vm.h:42.  It is 64-bit signed, and arithmetic that
 * does not fit is REFUSED (`numeric_overflow`), not wrapped.  So bit_and /
 * bit_or / bit_xor / bit_not are exact at this width, while shl / shr are exact
 * only while the result still fits -- and shl refuses rather than wrapping.
 * Arbitrary precision is NOT implemented: the human ruling is "immediate plus a
 * heap object on overflow" (docs/HANDOFF_INFIVERSE.md section 2.8), not a
 * second tag, and docs/API.md:411 records the current state as "int64 +
 * double".  Until that lands `1 << 1000` must be a refusal, which is why
 * acceptance A3 cannot be written today (docs/PLAN_V07.md section 1.6).
 * runtime.c and runtime_posix.c are compiled one at a time (CMakeLists.txt),
 * so these six exist in both and the two copies must agree.
 */
static int posix_bit_and(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value *nv = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value *xv = &vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv->type != VAL_INT || nv->type != VAL_INT) { vm_throw_msg(vm, "bit_and: expected two integers"); return 1; }
    long long r = (long long)xv->ival & (long long)nv->ival;
    pop(vm); pop(vm); push_int(vm, r); return 1;
}
static int posix_bit_or(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value *nv = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value *xv = &vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv->type != VAL_INT || nv->type != VAL_INT) { vm_throw_msg(vm, "bit_or: expected two integers"); return 1; }
    long long r = (long long)xv->ival | (long long)nv->ival;
    pop(vm); pop(vm); push_int(vm, r); return 1;
}
static int posix_bit_xor(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value *nv = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value *xv = &vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv->type != VAL_INT || nv->type != VAL_INT) { vm_throw_msg(vm, "bit_xor: expected two integers"); return 1; }
    long long r = (long long)xv->ival ^ (long long)nv->ival;
    pop(vm); pop(vm); push_int(vm, r); return 1;
}
/* ~x == -x-1, and that identity holds at ANY width -- so A2 is exact here. */
static int posix_bit_not(VM *vm) {
    if (vm_cur_sp(vm) < 0) return 0;
    Value *v = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    if (v->type != VAL_INT) { vm_throw_msg(vm, "bit_not: expected an integer"); return 1; }
    long long r = ~((long long)v->ival);
    pop(vm); push_int(vm, r); return 1;
}
/* x << n grows; at 64 bits it stops fitting, and then this REFUSES (A3's
 * subject).  `0 << n` stays 0 at any n -- nothing grows. */
static int posix_shl(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value *nv = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value *xv = &vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv->type != VAL_INT || nv->type != VAL_INT) { vm_throw_msg(vm, "shl: expected two integers"); return 1; }
    long long a = (long long)xv->ival, n = (long long)nv->ival, r;
    if (n < 0) { vm_throw_kind(vm, "numeric_overflow"); return 1; }
    if (a == 0) { r = 0; }
    else if (n >= 64) { vm_throw_kind(vm, "numeric_overflow"); return 1; }
    else {
        r = (long long)((unsigned long long)a << n);
        if ((r >> n) != a) { vm_throw_kind(vm, "numeric_overflow"); return 1; }
    }
    pop(vm); pop(vm); push_int(vm, r); return 1;
}
/* Arithmetic right shift: the sign extends to infinity, so -8 >> 1 is -4 and
 * never 2147483644.  Past the width it saturates to the sign, which is the
 * same rule read from further away. */
static int posix_shr(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value *nv = &vm_cur_stack(vm)[vm_cur_sp(vm)];
    Value *xv = &vm_cur_stack(vm)[vm_cur_sp(vm) - 1];
    if (xv->type != VAL_INT || nv->type != VAL_INT) { vm_throw_msg(vm, "shr: expected two integers"); return 1; }
    long long a = (long long)xv->ival, n = (long long)nv->ival, r;
    if (n < 0) { vm_throw_kind(vm, "numeric_overflow"); return 1; }
    r = (n >= 64) ? (a < 0 ? -1 : 0) : (a >> n);
    pop(vm); pop(vm); push_int(vm, r); return 1;
}

/* Binary-safe write: write_bytes(path, bytes).  The second argument is either
 * an array of integers (each written as one byte, low 8 bits) or a string
 * (written as its bytes, up to the first NUL -- the same limit write_file has
 * today).  Returns the number of bytes written, or -1 when the file cannot be
 * opened or the buffer cannot be allocated.  write_file cannot express a NUL
 * byte at all (fputs + a NUL-terminated Value.sval), which is why an INIMBC
 * image -- every int32 count carries NULs -- has no producer on this side yet. */
static int posix_write_bytes(VM *vm) {
    if (vm_cur_sp(vm) < 1) return 0;
    Value data = vm_cur_stack(vm)[vm_cur_sp(vm)], path = vm_cur_stack(vm)[vm_cur_sp(vm)-1];
    int n = 0, total = -1, ok = 1;
    unsigned char *buf = NULL;
    if (data.type == VAL_ARRAY) {
        n = vm_array_len(vm, data.ival - 1);
        if (n > 0) { buf = (unsigned char*)malloc((size_t)n); if (!buf) ok = 0; }
        for (int i = 0; ok && i < n; i++) { Value e = vm_array_get(vm, data.ival - 1, i); buf[i] = (unsigned char)(e.type == VAL_INT ? e.ival : 0); }
    } else if (data.type == VAL_STRING || data.type == VAL_NIL) {
        n = data.sval ? (int)strlen(data.sval) : 0;
        if (n > 0) { buf = (unsigned char*)malloc((size_t)n); if (!buf) ok = 0; else memcpy(buf, data.sval, (size_t)n); }
    } else ok = 0;
    FILE *f = ok ? fopen(path.sval ? path.sval : "", "wb") : NULL;
    if (f) { if (fwrite(buf ? buf : (const unsigned char*)"", 1, (size_t)n, f) == (size_t)n) total = n; fclose(f); }
    free(buf);
    vm_cur_set_sp(vm, vm_cur_sp(vm) - 2);
    push_int(vm, total);
    return 1;
}

