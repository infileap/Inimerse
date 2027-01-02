#ifndef INIMERSE_METAFORMAT_H
#define INIMERSE_METAFORMAT_H

#include "typeset.h"

#include <stdbool.h>
#include <stddef.h>

/* The first slice of D1 from future/type-metaformat-design.md: fixed-width
   layouts built from bit fields whose domain is a set.  It validates the
   claim a format makes (covered bits, no overlap, total width, every member of
   each field's set representable in its field width) without inventing a
   second set algebra.  Surface syntax is deliberately not part of this slice
   yet; callers build the descriptor directly. */
#define IM_METAFORMAT_MAX_BITS 4096u
#define IM_METAFORMAT_MAX_FIELDS 128u

typedef enum {
    IM_META_OK = 0,
    IM_META_ERR_ARG,
    IM_META_ERR_SIZE,
    IM_META_ERR_FIELD,
    IM_META_ERR_OVERLAP,
    IM_META_ERR_UNCOVERED,
    IM_META_ERR_DOMAIN_KIND,
    IM_META_ERR_DOMAIN_WIDTH,
    IM_META_ERR_BIT_CAPABILITY
} ImMetaError;

typedef enum {
    IM_META_CAP_NONE = 0,
    IM_META_CAP_BIT_OPS = 1u << 0
} ImMetaCapability;

typedef struct {
    const char *name;
    unsigned bit_offset;
    unsigned bit_width;
    bool is_signed;
    bool is_padding;
    const ImTypeSet *domain; /* ignored when is_padding is true */
} ImMetaField;

typedef struct {
    const char *name;
    unsigned total_bits;
    const ImMetaField *fields;
    size_t field_count;
    unsigned capabilities;
} ImMetaFormat;

ImMetaError im_metaformat_validate(const ImMetaFormat *format,
                                   char *errbuf, size_t errcap);
const char *im_metaformat_error_name(ImMetaError error);
const ImMetaField *im_metaformat_find_field(const ImMetaFormat *format,
                                            const char *name);

#endif
