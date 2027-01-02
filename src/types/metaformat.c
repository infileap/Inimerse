#include "metaformat.h"

#include <stdio.h>
#include <string.h>

const char *im_metaformat_error_name(ImMetaError error) {
    switch (error) {
        case IM_META_OK: return "ok";
        case IM_META_ERR_ARG: return "bad-argument";
        case IM_META_ERR_SIZE: return "bad-total-width";
        case IM_META_ERR_FIELD: return "bad-field";
        case IM_META_ERR_OVERLAP: return "overlap";
        case IM_META_ERR_UNCOVERED: return "uncovered-bits";
        case IM_META_ERR_DOMAIN_KIND: return "unsupported-domain-kind";
        case IM_META_ERR_DOMAIN_WIDTH: return "domain-width";
        case IM_META_ERR_BIT_CAPABILITY: return "bit-capability";
    }
    return "unknown";
}

const ImMetaField *im_metaformat_find_field(const ImMetaFormat *format,
                                            const char *name) {
    if (!format || !name || !format->fields) return NULL;
    for (size_t i = 0; i < format->field_count; i++) {
        const ImMetaField *f = &format->fields[i];
        if (f->name && strcmp(f->name, name) == 0) return f;
    }
    return NULL;
}

static ImMetaError fail(ImMetaError error, char *errbuf, size_t errcap,
                        const char *detail) {
    if (errbuf && errcap > 0) {
        if (detail && detail[0])
            snprintf(errbuf, errcap, "%s: %s", im_metaformat_error_name(error), detail);
        else
            snprintf(errbuf, errcap, "%s", im_metaformat_error_name(error));
    }
    return error;
}

static bool field_bit(const unsigned char *bits, unsigned bit) {
    return (bits[bit / 8] & (1u << (bit % 8))) != 0;
}

static void set_bit(unsigned char *bits, unsigned bit) {
    bits[bit / 8] |= (unsigned char)(1u << (bit % 8));
}

/* Check every member of an integer field's set against the representable range
   of its bit pattern.  Intervals are checked by their endpoints; a finite
   compound set is materialized.  An unbounded integer domain is refused even
   when its int64 sentinel endpoints would fit a 64-bit field: a sentinel is a
   statement about the runtime, not a proof that every member fits this layout.
   An unprovable domain is refused, never guessed. */
static ImMetaError check_int_domain(const ImMetaField *field,
                                    char *errbuf, size_t errcap) {
    unsigned width = field->bit_width;
    if (width > 64)
        return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap,
                    "integer field wider than 64 bits is not provable");
    __int128 min_value, max_value;
    if (field->is_signed) {
        if (width == 0) return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap, NULL);
        min_value = -((__int128)1 << (width - 1));
        max_value = ((__int128)1 << (width - 1)) - 1;
    } else {
        min_value = 0;
        max_value = ((__int128)1 << width) - 1;
    }

    size_t count = im_typeset_cardinality(field->domain);
    if (count == SIZE_MAX)
        return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap,
                    "domain is not provably finite");

    int64_t lo = 0, hi = 0;
    bool lo_inc = false, hi_inc = false;
    if (im_typeset_interval_bounds(field->domain, &lo, &hi, &lo_inc, &hi_inc)) {
        /* `Z`, `N`, `Z+` and `Z-` are represented in the runtime as intervals
           touching INT64_MIN or INT64_MAX.  Those endpoints are sentinels for
           an unbounded integer domain, not a promise that every runtime value
           fits a 64-bit field; refuse them instead of guessing from the
           sentinel's numeric value. */
        if (lo == INT64_MIN || hi == INT64_MAX)
            return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap,
                        "unbounded integer domain has no fixed width");
        __int128 first = (__int128)lo + (lo_inc ? 0 : 1);
        __int128 last = (__int128)hi - (hi_inc ? 0 : 1);
        if (first > last) return IM_META_OK; /* empty interval */
        if (first < min_value || last > max_value)
            return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap,
                        "interval contains values outside the field width");
        return IM_META_OK;
    }

    ImTypeSet *mat = im_typeset_materialize_enum(field->domain);
    if (!mat) return fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap, NULL);
    ImMetaError result = IM_META_OK;
    for (size_t i = 0; i < im_typeset_enum_count(mat); i++) {
        const ImTypeValue *v = im_typeset_enum_value(mat, i);
        if (!v || v->kind != IM_TYPE_INT) {
            result = fail(IM_META_ERR_DOMAIN_KIND, errbuf, errcap, NULL);
            break;
        }
        __int128 value = v->integer;
        if (value < min_value || value > max_value) {
            result = fail(IM_META_ERR_DOMAIN_WIDTH, errbuf, errcap,
                          "enum member outside the field width");
            break;
        }
    }
    im_typeset_free(mat);
    return result;
}

ImMetaError im_metaformat_validate(const ImMetaFormat *format,
                                   char *errbuf, size_t errcap) {
    if (!format || !format->name || !format->name[0] || !format->fields)
        return fail(IM_META_ERR_ARG, errbuf, errcap, "format/name/fields missing");
    if (format->total_bits == 0 ||
        format->total_bits > IM_METAFORMAT_MAX_BITS)
        return fail(IM_META_ERR_SIZE, errbuf, errcap, "total bits out of range");
    if (format->field_count == 0 ||
        format->field_count > IM_METAFORMAT_MAX_FIELDS)
        return fail(IM_META_ERR_SIZE, errbuf, errcap, "field count out of range");

    unsigned char bits[(IM_METAFORMAT_MAX_BITS + 7) / 8];
    memset(bits, 0, (format->total_bits + 7) / 8);
    for (size_t i = 0; i < format->field_count; i++) {
        const ImMetaField *f = &format->fields[i];
        char detail[160];
        if (!f->name || !f->name[0]) {
            snprintf(detail, sizeof(detail), "field #%zu has no name", i);
            return fail(IM_META_ERR_FIELD, errbuf, errcap, detail);
        }
        for (size_t j = 0; j < i; j++) {
            const ImMetaField *prev = &format->fields[j];
            if (prev->name && strcmp(prev->name, f->name) == 0) {
                snprintf(detail, sizeof(detail), "duplicate field '%s'", f->name);
                return fail(IM_META_ERR_FIELD, errbuf, errcap, detail);
            }
        }
        if (f->bit_width == 0 || f->bit_offset >= format->total_bits ||
            f->bit_width > format->total_bits - f->bit_offset) {
            snprintf(detail, sizeof(detail), "field '%s' exceeds total width", f->name);
            return fail(IM_META_ERR_FIELD, errbuf, errcap, detail);
        }
        for (unsigned b = f->bit_offset; b < f->bit_offset + f->bit_width; b++) {
            if (field_bit(bits, b)) {
                snprintf(detail, sizeof(detail), "field '%s' overlaps bit %u",
                         f->name, b);
                return fail(IM_META_ERR_OVERLAP, errbuf, errcap, detail);
            }
            set_bit(bits, b);
        }
        if (f->is_padding) continue;
        if (!f->domain)
            return fail(IM_META_ERR_DOMAIN_KIND, errbuf, errcap, "field has no domain");
        if ((format->capabilities & IM_META_CAP_BIT_OPS) &&
            (f->bit_width > 64 || im_typeset_value_kind(f->domain) == IM_TYPE_FLOAT ||
             im_typeset_value_kind(f->domain) == IM_TYPE_STRING)) {
            snprintf(detail, sizeof(detail),
                     "field '%s' cannot offer bit operations", f->name);
            return fail(IM_META_ERR_BIT_CAPABILITY, errbuf, errcap, detail);
        }
        if (im_typeset_kind(f->domain) == IM_TYPESET_EMPTY) continue;
        switch (im_typeset_value_kind(f->domain)) {
            case IM_TYPE_BOOL:
                /* false/true fit any non-empty bit pattern; width > 0 was
                   checked above. */
                continue;
            case IM_TYPE_INT: {
                ImMetaError e = check_int_domain(f, errbuf, errcap);
                if (e != IM_META_OK) return e;
                continue;
            }
            default:
                snprintf(detail, sizeof(detail),
                         "field '%s' has a domain this slice cannot size", f->name);
                return fail(IM_META_ERR_DOMAIN_KIND, errbuf, errcap, detail);
        }
    }

    for (unsigned b = 0; b < format->total_bits; b++) {
        if (!field_bit(bits, b)) {
            char detail[64];
            snprintf(detail, sizeof(detail), "bit %u is neither field nor padding", b);
            return fail(IM_META_ERR_UNCOVERED, errbuf, errcap, detail);
        }
    }
    return IM_META_OK;
}
