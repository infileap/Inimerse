#include "metaformat.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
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
        case IM_META_ERR_ALIGN: return "bad-align";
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
    unsigned align_bits = format->align_bits ? format->align_bits : 1u;
    if (align_bits > IM_METAFORMAT_MAX_BITS ||
        (align_bits & (align_bits - 1)) != 0)
        return fail(IM_META_ERR_ALIGN, errbuf, errcap,
                    "@align must be a power of two no larger than the size limit");
    if (format->total_bits % align_bits != 0)
        return fail(IM_META_ERR_ALIGN, errbuf, errcap,
                    "total width is not a multiple of @align");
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
                if (f->bit_width != 1)
                    return fail(IM_META_ERR_FIELD, errbuf, errcap,
                                "a bool field must be exactly one bit");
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

/* --- textual declaration parser (D1, fixed-width subset) ---------------- */

typedef struct {
    const char *src;
    size_t pos;
    char *errbuf;
    size_t errcap;
    bool ident_overflow;
} MetaParse;

static ImMetaError mf_fail(MetaParse *p, ImMetaError error,
                           const char *fmt, ...) {
    char detail[200];
    va_list ap;
    if (p->ident_overflow) {
        snprintf(detail, sizeof(detail), "identifier is too long");
    } else {
        va_start(ap, fmt);
        vsnprintf(detail, sizeof(detail), fmt, ap);
        va_end(ap);
    }
    return fail(error, p->errbuf, p->errcap, detail);
}

static void mf_skip(MetaParse *p) {
    for (;;) {
        while (p->src[p->pos] &&
               (p->src[p->pos] == ' ' || p->src[p->pos] == '\t' ||
                p->src[p->pos] == '\r' || p->src[p->pos] == '\n'))
            p->pos++;
        if (p->src[p->pos] == '#') {
            if (p->src[p->pos + 1] == '[') {
                int depth = 1;
                p->pos += 2;
                while (p->src[p->pos] && depth > 0) {
                    if (p->src[p->pos] == '[') depth++;
                    else if (p->src[p->pos] == ']') depth--;
                    p->pos++;
                }
            } else {
                while (p->src[p->pos] && p->src[p->pos] != '\n') p->pos++;
            }
            continue;
        }
        if (p->src[p->pos] == '/' && p->src[p->pos + 1] == '/') {
            while (p->src[p->pos] && p->src[p->pos] != '\n') p->pos++;
            continue;
        }
        break;
    }
}

static bool mf_take(MetaParse *p, char c) {
    mf_skip(p);
    if (p->src[p->pos] != c) return false;
    p->pos++;
    return true;
}

static bool mf_ident(MetaParse *p, char *out, size_t cap) {
    mf_skip(p);
    unsigned char c = (unsigned char)p->src[p->pos];
    if (!(isalpha(c) || c == '_')) return false;
    size_t n = 0;
    size_t len = 0;
    while (isalnum((unsigned char)p->src[p->pos]) || p->src[p->pos] == '_') {
        if (n + 1 < cap) out[n++] = p->src[p->pos];
        len++;
        p->pos++;
    }
    if (len + 1 > cap) {
        p->ident_overflow = true;
        return false;
    }
    out[n] = 0;
    return true;
}

static ImMetaError mf_number(MetaParse *p, unsigned *out) {
    mf_skip(p);
    if (!isdigit((unsigned char)p->src[p->pos]))
        return mf_fail(p, IM_META_ERR_ARG, "expected a non-negative integer");
    unsigned long value = 0;
    while (isdigit((unsigned char)p->src[p->pos])) {
        value = value * 10 + (unsigned long)(p->src[p->pos] - '0');
        if (value > 1000000ul)
            return mf_fail(p, IM_META_ERR_SIZE, "integer is too large");
        p->pos++;
    }
    *out = (unsigned)value;
    return IM_META_OK;
}

static bool mf_capability(const char *word) {
    static const char *const names[] = {
        "bit_and", "bit_or", "bit_xor", "bit_not",
        "shl", "shr", "bit_extract", "bit_insert"
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++)
        if (strcmp(word, names[i]) == 0) return true;
    return false;
}

static ImMetaError mf_domain(MetaParse *p, const char *type,
                             bool *is_signed, ImTypeSet **out) {
    *out = NULL;
    *is_signed = false;
    if (strcmp(type, "bool") == 0) {
        ImTypeValue vals[2];
        memset(vals, 0, sizeof(vals));
        vals[0].kind = IM_TYPE_BOOL;
        vals[0].boolean = 0;
        vals[1].kind = IM_TYPE_BOOL;
        vals[1].boolean = 1;
        *out = im_typeset_enum(IM_TYPE_BOOL, vals, 2);
        return *out ? IM_META_OK
                    : mf_fail(p, IM_META_ERR_ARG, "cannot allocate bool domain");
    }
    if ((type[0] != 'u' && type[0] != 'i') || type[1] == 0)
        return mf_fail(p, IM_META_ERR_DOMAIN_KIND,
                       "unsupported field type '%s' (only uW, iW, bool)", type);
    unsigned long width = 0;
    for (const char *q = type + 1; *q; q++) {
        if (!isdigit((unsigned char)*q))
            return mf_fail(p, IM_META_ERR_DOMAIN_KIND,
                           "unsupported field type '%s'", type);
        width = width * 10 + (unsigned long)(*q - '0');
        if (width > 1000)
            return mf_fail(p, IM_META_ERR_DOMAIN_WIDTH, "field width is too large");
    }
    if (width == 0)
        return mf_fail(p, IM_META_ERR_DOMAIN_WIDTH, "field width must be positive");
    *is_signed = type[0] == 'i';
    if (*is_signed) {
        /* The int64 set encoding reserves INT64_MIN/INT64_MAX as unbounded
           sentinels, so the largest certifiable signed width is 63 bits. */
        if (width > 63)
            return mf_fail(p, IM_META_ERR_DOMAIN_WIDTH,
                           "signed width %lu is not provable as a fixed int64 set",
                           width);
        int64_t lo = -((int64_t)1 << (width - 1));
        int64_t hi = ((int64_t)1 << (width - 1)) - 1;
        *out = im_typeset_int_interval(lo, hi, true, true);
    } else {
        if (width > 62)
            return mf_fail(p, IM_META_ERR_DOMAIN_WIDTH,
                           "unsigned width %lu is not provable as a fixed int64 set",
                           width);
        int64_t hi = ((int64_t)1 << width) - 1;
        *out = im_typeset_int_interval(0, hi, true, true);
    }
    return *out ? IM_META_OK
                : mf_fail(p, IM_META_ERR_ARG, "cannot allocate integer domain");
}

void im_metaformat_parse_free(ImMetaParsedFormat *parsed) {
    if (!parsed) return;
    if (parsed->fields) {
        for (size_t i = 0; i < parsed->format.field_count; i++) {
            ImMetaField *f = &parsed->fields[i];
            if (f->domain) im_typeset_free((ImTypeSet *)f->domain);
            free((void *)f->name);
        }
        free(parsed->fields);
    }
    free(parsed->name);
    memset(parsed, 0, sizeof(*parsed));
}

ImMetaError im_metaformat_parse(const char *text, ImMetaParsedFormat *out,
                                char *errbuf, size_t errcap) {
    if (!out) return fail(IM_META_ERR_ARG, errbuf, errcap, "output is missing");
    memset(out, 0, sizeof(*out));
    if (!text) return fail(IM_META_ERR_ARG, errbuf, errcap, "source is missing");

    MetaParse p;
    p.src = text;
    p.pos = 0;
    p.errbuf = errbuf;
    p.errcap = errcap;
    p.ident_overflow = false;
    char word[128], name[128], type[128];

    if (!mf_ident(&p, word, sizeof(word)) || strcmp(word, "format") != 0)
        return mf_fail(&p, IM_META_ERR_ARG, "expected 'format Name'");
    if (!mf_ident(&p, name, sizeof(name)))
        return mf_fail(&p, IM_META_ERR_ARG, "expected a format name");
    out->name = strdup(name);
    if (!out->name)
        return mf_fail(&p, IM_META_ERR_ARG, "cannot allocate format name");
    out->format.name = out->name;

    unsigned total_bits = 0;
    unsigned capabilities = 0;
    unsigned align_bits = 1;
    unsigned version = 0;
    ImMetaEndian endian = IM_META_ENDIAN_NATIVE;
    bool has_size = false, has_align = false, has_endian = false;
    bool has_version = false;
    while (mf_take(&p, '@')) {
        if (!mf_ident(&p, word, sizeof(word)))
            return (im_metaformat_parse_free(out),
                    mf_fail(&p, IM_META_ERR_ARG, "expected an annotation name"));
        if (strcmp(word, "size") == 0) {
            if (has_size) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ARG,
                               "duplicate annotation '@size'");
            }
            has_size = true;
            unsigned n = 0;
            if (!mf_take(&p, '(')) goto need_paren;
            ImMetaError e = mf_number(&p, &n);
            if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
            if (!mf_take(&p, ')')) goto need_paren;
            total_bits = n;
        } else if (strcmp(word, "align") == 0) {
            if (has_align) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ARG,
                               "duplicate annotation '@align'");
            }
            has_align = true;
            unsigned n = 0;
            if (!mf_take(&p, '(')) goto need_paren;
            ImMetaError e = mf_number(&p, &n);
            if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
            if (!mf_take(&p, ')')) goto need_paren;
            if (n == 0 || n > IM_METAFORMAT_MAX_BITS ||
                (n & (n - 1)) != 0) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ALIGN,
                               "@align must be a power of two no larger than the size limit");
            }
            align_bits = n;
        } else if (strcmp(word, "endian") == 0) {
            if (has_endian) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ARG,
                               "duplicate annotation '@endian'");
            }
            has_endian = true;
            if (!mf_take(&p, '(')) goto need_paren;
            if (!mf_ident(&p, word, sizeof(word)) ||
                (strcmp(word, "big") != 0 && strcmp(word, "little") != 0 &&
                 strcmp(word, "native") != 0)) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ARG,
                               "@endian must be big, little, or native");
            }
            if (!mf_take(&p, ')')) goto need_paren;
            endian = strcmp(word, "big") == 0 ? IM_META_ENDIAN_BIG
                     : strcmp(word, "little") == 0 ? IM_META_ENDIAN_LITTLE
                     : IM_META_ENDIAN_NATIVE;
        } else if (strcmp(word, "version") == 0) {
            if (has_version) {
                im_metaformat_parse_free(out);
                return mf_fail(&p, IM_META_ERR_ARG,
                               "duplicate annotation '@version'");
            }
            has_version = true;
            unsigned n = 0;
            if (!mf_take(&p, '(')) goto need_paren;
            ImMetaError e = mf_number(&p, &n);
            if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
            if (!mf_take(&p, ')')) goto need_paren;
            version = n;
        } else {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG,
                           "unknown annotation '@%s'", word);
        }
    }
    out->format.total_bits = total_bits;
    out->format.align_bits = align_bits;
    out->format.endian = endian;
    out->format.version = version;
    if (!mf_take(&p, '{')) {
        im_metaformat_parse_free(out);
        return mf_fail(&p, IM_META_ERR_ARG, "expected '{' after format header");
    }

    for (;;) {
        if (mf_take(&p, '}')) break;
        if (!mf_ident(&p, name, sizeof(name))) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "expected a field name or '}'");
        }
        if (!mf_take(&p, ':')) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG,
                           "expected ':' after field '%s'", name);
        }
        if (!mf_ident(&p, type, sizeof(type))) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG,
                           "expected a field type after '%s:'", name);
        }
        if (strcmp(name, "bits") == 0 && mf_capability(type)) {
            capabilities |= IM_META_CAP_BIT_OPS;
            while (mf_take(&p, ',')) {
                if (!mf_ident(&p, type, sizeof(type)) || !mf_capability(type)) {
                    im_metaformat_parse_free(out);
                    return mf_fail(&p, IM_META_ERR_ARG,
                                   "unknown bit capability in 'bits:'");
                }
            }
            continue;
        }
        if (out->format.field_count >= IM_METAFORMAT_MAX_FIELDS) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_SIZE, "too many fields");
        }
        if (!mf_take(&p, '@')) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG,
                           "field '%s' needs @bits(lo..hi)", name);
        }
        if (!mf_ident(&p, word, sizeof(word)) || strcmp(word, "bits") != 0) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG,
                           "field '%s' needs @bits(lo..hi)", name);
        }
        unsigned lo = 0, hi = 0;
        ImMetaError e;
        if (!mf_take(&p, '(')) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "expected '(' after @bits");
        }
        e = mf_number(&p, &lo);
        if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
        if (!mf_take(&p, '.') || !mf_take(&p, '.')) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "expected '..' in @bits(lo..hi)");
        }
        e = mf_number(&p, &hi);
        if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
        if (!mf_take(&p, ')')) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "expected ')' after @bits");
        }
        if (lo > hi) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_FIELD, "'%s' has lo > hi", name);
        }
        if (strcmp(type, "bool") == 0 && hi - lo + 1 != 1) {
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_FIELD,
                           "bool field '%s' must be exactly one bit", name);
        }

        bool is_padding = strcmp(type, "reserved") == 0;
        bool is_signed = false;
        ImTypeSet *domain = NULL;
        if (!is_padding) {
            e = mf_domain(&p, type, &is_signed, &domain);
            if (e != IM_META_OK) { im_metaformat_parse_free(out); return e; }
        }

        size_t old_count = out->format.field_count;
        ImMetaField *grown = (ImMetaField *)realloc(
            out->fields, (old_count + 1) * sizeof(*grown));
        if (!grown) {
            if (domain) im_typeset_free(domain);
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "cannot allocate field array");
        }
        out->fields = grown;
        memset(&out->fields[old_count], 0, sizeof(out->fields[old_count]));
        char *fname = strdup(name);
        if (!fname) {
            if (domain) im_typeset_free(domain);
            im_metaformat_parse_free(out);
            return mf_fail(&p, IM_META_ERR_ARG, "cannot allocate field name");
        }
        ImMetaField *f = &out->fields[old_count];
        f->name = fname;
        f->bit_offset = lo;
        f->bit_width = hi - lo + 1;
        f->is_signed = is_signed;
        f->is_padding = is_padding;
        f->domain = domain;
        out->format.field_count = old_count + 1;
    }
    out->format.capabilities = capabilities;

    mf_skip(&p);
    if (p.src[p.pos] != 0) {
        im_metaformat_parse_free(out);
        return mf_fail(&p, IM_META_ERR_ARG, "trailing input after format body");
    }
    out->format.fields = out->fields;
    ImMetaError e = im_metaformat_validate(&out->format, errbuf, errcap);
    if (e != IM_META_OK) {
        im_metaformat_parse_free(out);
        return e;
    }
    return IM_META_OK;

need_paren:
    im_metaformat_parse_free(out);
    return mf_fail(&p, IM_META_ERR_ARG, "expected '(' ... ')' after annotation");
}


/* ---- runtime registry -------------------------------------------------- */

#define IM_METAFORMAT_REGISTRY_MAX 256

static ImMetaParsedFormat *g_meta_formats[IM_METAFORMAT_REGISTRY_MAX];
static size_t g_meta_format_count = 0;

bool im_metaformat_register_source(const char *text) {
    if (!text) return false;
    ImMetaParsedFormat parsed;
    char err[256];
    ImMetaError e = im_metaformat_parse(text, &parsed, err, sizeof(err));
    if (e != IM_META_OK) {
        im_metaformat_parse_free(&parsed);
        return false;
    }
    const char *name = parsed.format.name;
    for (size_t i = 0; i < g_meta_format_count; i++) {
        if (g_meta_formats[i] && g_meta_formats[i]->format.name &&
            strcmp(g_meta_formats[i]->format.name, name) == 0) {
            im_metaformat_parse_free(g_meta_formats[i]);
            g_meta_formats[i] = NULL;
            ImMetaParsedFormat *copy = malloc(sizeof(*copy));
            if (!copy) {
                im_metaformat_parse_free(&parsed);
                return false;
            }
            *copy = parsed;
            g_meta_formats[i] = copy;
            return true;
        }
    }
    if (g_meta_format_count >= IM_METAFORMAT_REGISTRY_MAX) {
        im_metaformat_parse_free(&parsed);
        return false;
    }
    ImMetaParsedFormat *copy = malloc(sizeof(*copy));
    if (!copy) {
        im_metaformat_parse_free(&parsed);
        return false;
    }
    *copy = parsed;
    g_meta_formats[g_meta_format_count++] = copy;
    return true;
}

const ImMetaFormat *im_metaformat_lookup(const char *name) {
    if (!name) return NULL;
    for (size_t i = 0; i < g_meta_format_count; i++) {
        if (g_meta_formats[i] && g_meta_formats[i]->format.name &&
            strcmp(g_meta_formats[i]->format.name, name) == 0)
            return &g_meta_formats[i]->format;
    }
    return NULL;
}

ImMetaStorageClass im_metaformat_storage_class(const ImMetaFormat *format) {
    if (!format || format->total_bits == 0) return IM_META_STORAGE_BIT;
    unsigned align = format->align_bits ? format->align_bits : 1u;
    unsigned bits = format->total_bits;
    if (align == bits && (bits == 8 || bits == 16 || bits == 32 || bits == 64))
        return IM_META_STORAGE_NATIVE;
    if (bits % 8 == 0 && align >= 8) return IM_META_STORAGE_BYTE;
    if (bits % 4 == 0 && align >= 4) return IM_META_STORAGE_NIBBLE;
    return IM_META_STORAGE_BIT;
}

const char *im_metaformat_storage_class_name(ImMetaStorageClass cls) {
    switch (cls) {
        case IM_META_STORAGE_NATIVE: return "native";
        case IM_META_STORAGE_BYTE: return "byte";
        case IM_META_STORAGE_NIBBLE: return "nibble";
        case IM_META_STORAGE_BIT:
        default: return "bit";
    }
}


/* ---- D1b: named-set field resolution for the compiler frontend ---- */
static bool mf_compile_builtin_type(const char *t) {
    if (strcmp(t, "bool") == 0 || strcmp(t, "reserved") == 0) return true;
    if ((t[0] == 'u' || t[0] == 'i') && t[1]) {
        for (const char *q = t + 1; *q; q++) if (!isdigit((unsigned char)*q)) return false;
        return true;
    }
    return false;
}

static bool mf_compile_capability(const char *t) {
    static const char *const names[] = {
        "bit_and", "bit_or", "bit_xor", "bit_not",
        "shl", "shr", "bit_extract", "bit_insert"
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++)
        if (strcmp(t, names[i]) == 0) return true;
    return false;
}

static const char *mf_skip_space_comments(const char *p, const char *end) {
    while (p < end) {
        if (*p == '#') { while (p < end && *p != '\n') p++; continue; }
        if (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') { p++; continue; }
        break;
    }
    return p;
}

static bool mf_set_minmax(const ImTypeSet *set, int64_t *lo_out, int64_t *hi_out) {
    int64_t lo, hi;
    bool li, hi_i;
    if (im_typeset_interval_bounds(set, &lo, &hi, &li, &hi_i)) {
        if (!li) { if (lo == INT64_MAX) return false; lo++; }
        if (!hi_i) { if (hi == INT64_MIN) return false; hi--; }
        *lo_out = lo; *hi_out = hi;
        return true;
    }
    ImTypeSet *mat = im_typeset_materialize_enum(set);
    if (!mat) return false;
    size_t count = im_typeset_enum_count(mat);
    bool found = false;
    int64_t mn = 0, mx = 0;
    for (size_t i = 0; i < count; i++) {
        const ImTypeValue *v = im_typeset_enum_value(mat, i);
        if (!v || v->kind != IM_TYPE_INT) { im_typeset_free(mat); return false; }
        if (!found || v->integer < mn) mn = v->integer;
        if (!found || v->integer > mx) mx = v->integer;
        found = true;
    }
    im_typeset_free(mat);
    *lo_out = found ? mn : 0;
    *hi_out = found ? mx : 0;
    return true;
}

static unsigned mf_min_width(int64_t lo, int64_t hi, bool *is_signed) {
    bool sign = lo < 0;
    *is_signed = sign;
    if (!sign) {
        if (hi < 0) return 0;
        for (unsigned w = 1; w <= 62; w++) {
            uint64_t max = ((uint64_t)1 << w) - 1;
            if ((uint64_t)hi <= max) return w;
        }
        return 0;
    }
    for (unsigned w = 1; w <= 63; w++) {
        int64_t low = -((int64_t)1 << (w - 1));
        int64_t high = ((int64_t)1 << (w - 1)) - 1;
        if (lo >= low && hi <= high) return w;
    }
    return 0;
}

static bool mf_append(char **buf, size_t *len, size_t *cap,
                      const char *data, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t next = (*cap) * 2 + n + 256;
        char *grown = realloc(*buf, next);
        if (!grown) return false;
        *buf = grown; *cap = next;
    }
    memcpy(*buf + *len, data, n);
    *len += n;
    (*buf)[*len] = '\0';
    return true;
}

char *im_metaformat_compile_source(const char *text,
        const ImTypeSet *(*resolver)(const char *name),
        char *errbuf, size_t errcap) {
    if (errbuf && errcap) errbuf[0] = '\0';
    if (!text) {
        if (errbuf && errcap) snprintf(errbuf, errcap, "bad-argument: missing format text");
        return NULL;
    }
    ImMetaParsedFormat parsed;
    ImMetaError e = im_metaformat_parse(text, &parsed, errbuf, errcap);
    if (e == IM_META_OK) { im_metaformat_parse_free(&parsed); return strdup(text); }
    im_metaformat_parse_free(&parsed);

    const char *open = strchr(text, '{');
    const char *close = strrchr(text, '}');
    if (!open || !close || close < open) {
        char tmp[256]; tmp[0] = '\0';
        (void)im_metaformat_parse(text, &parsed, tmp, sizeof tmp);
        im_metaformat_parse_free(&parsed);
        if (errbuf && errcap) snprintf(errbuf, errcap, "%s", tmp[0] ? tmp : "bad-field");
        return NULL;
    }
    const char *body_end = close;
    const char *copy = text;
    char *out = NULL; size_t olen = 0, ocap = 0;
    if (!mf_append(&out, &olen, &ocap, "", 0)) return NULL;
    const char *p = open + 1;
    while (p < body_end) {
        if (*p == '#') { while (p < body_end && *p != '\n') p++; continue; }
        if (!(isalpha((unsigned char)*p) || *p == '_')) { p++; continue; }
        const char *ws = p;
        while (p < body_end && (isalnum((unsigned char)*p) || *p == '_')) p++;
        const char *we = p;
        const char *q = mf_skip_space_comments(p, body_end);
        if (q >= body_end || *q != ':') continue;
        q++;
        q = mf_skip_space_comments(q, body_end);
        if (q >= body_end || !(isalpha((unsigned char)*q) || *q == '_')) continue;
        const char *ts = q;
        while (q < body_end && (isalnum((unsigned char)*q) || *q == '_')) q++;
        const char *te = q;
        char fname[128], tname[128];
        size_t fn = (size_t)(we - ws), tn = (size_t)(te - ts);
        if (fn >= sizeof fname) fn = sizeof fname - 1;
        if (tn >= sizeof tname) tn = sizeof tname - 1;
        memcpy(fname, ws, fn); fname[fn] = '\0';
        memcpy(tname, ts, tn); tname[tn] = '\0';
        if (strcmp(fname, "bits") == 0 && mf_compile_capability(tname)) { p = q; continue; }
        if (!mf_compile_builtin_type(tname)) {
            const ImTypeSet *set = resolver ? resolver(tname) : NULL;
            if (!set) {
                if (errbuf && errcap) snprintf(errbuf, errcap, "unsupported-domain-kind: unknown field type '%s'", tname);
                free(out); return NULL;
            }
            if (im_typeset_value_kind(set) != IM_TYPE_INT) {
                if (errbuf && errcap) snprintf(errbuf, errcap, "unsupported-domain-kind: named type '%s' is not an integer set", tname);
                free(out); return NULL;
            }
            int64_t lo, hi;
            if (!mf_set_minmax(set, &lo, &hi)) {
                if (errbuf && errcap) snprintf(errbuf, errcap, "domain-width: named type '%s' is not a finite int64 set", tname);
                free(out); return NULL;
            }
            bool sign = false;
            unsigned width = mf_min_width(lo, hi, &sign);
            if (width == 0) {
                if (errbuf && errcap) snprintf(errbuf, errcap, "domain-width: named type '%s' is not a fixed-width integer set", tname);
                free(out); return NULL;
            }
            char repl[16];
            snprintf(repl, sizeof repl, "%c%u", sign ? 'i' : 'u', width);
            if (!mf_append(&out, &olen, &ocap, copy, (size_t)(ts - copy)) ||
                !mf_append(&out, &olen, &ocap, repl, strlen(repl))) { free(out); return NULL; }
            copy = te;
        }
        p = q;
    }
    if (!mf_append(&out, &olen, &ocap, copy, (size_t)(text + strlen(text) - copy))) {
        free(out); return NULL;
    }
    e = im_metaformat_parse(out, &parsed, errbuf, errcap);
    if (e != IM_META_OK) { im_metaformat_parse_free(&parsed); free(out); return NULL; }
    im_metaformat_parse_free(&parsed);
    return out;
}
