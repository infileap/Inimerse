#ifndef INIMERSE_METAFORMAT_H
#define INIMERSE_METAFORMAT_H

#include "typeset.h"

#include <stdbool.h>
#include <stddef.h>

/* The first slice of D1 from future/type-metaformat-design.md: fixed-width
   layouts built from bit fields whose domain is a set.  It validates the
   claim a format makes (covered bits, no overlap, total width, every member of
   each field's set representable in its field width) without inventing a
   second set algebra.  The standalone parser below reads the D1 textual
   declaration form; wiring that form into the language frontend and Inim OS is
   a later slice. */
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
    IM_META_ERR_BIT_CAPABILITY,
    IM_META_ERR_ALIGN
} ImMetaError;

typedef enum {
    IM_META_ENDIAN_NATIVE = 0,
    IM_META_ENDIAN_BIG,
    IM_META_ENDIAN_LITTLE
} ImMetaEndian;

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
    unsigned align_bits;
    ImMetaEndian endian;
    unsigned version;
    const ImMetaField *fields;
    size_t field_count;
    unsigned capabilities;
} ImMetaFormat;

/* Owned result of parsing the textual declaration form from
   future/type-metaformat-design.md.  `format` borrows `name`, `fields`, and
   each field's `domain`; im_metaformat_parse_free() releases all of them. */
typedef struct {
    ImMetaFormat format;
    ImMetaField *fields;
    char *name;
} ImMetaParsedFormat;

ImMetaError im_metaformat_validate(const ImMetaFormat *format,
                                   char *errbuf, size_t errcap);
const char *im_metaformat_error_name(ImMetaError error);
const ImMetaField *im_metaformat_find_field(const ImMetaFormat *format,
                                            const char *name);

/* Parse one fixed-layout `format` declaration:
   format Name @size(N) [@align(A)] [@endian(big|little|native)] [@version(V)] {
         field: uW|iW|bool @bits(lo..hi)
         pad: reserved @bits(lo..hi)
         bits: bit_and, bit_or, ...
     }
   and validate it with im_metaformat_validate().  @align(A) is in bits and is
   recorded together with @endian and @version for the layout stage.  This slice is intentionally
   fixed-width only: no `requires`, variable-length fields, floats, or vectors.
   On failure *out is zeroed and can still be passed to
   im_metaformat_parse_free(). */
ImMetaError im_metaformat_parse(const char *text, ImMetaParsedFormat *out,
                                char *errbuf, size_t errcap);
void im_metaformat_parse_free(ImMetaParsedFormat *parsed);

/* Runtime registry used by the language front end.  Registering parses and
   validates the declaration text; a successful registration owns the parsed
   layout for the process lifetime.  Re-registering a name replaces it. */
bool im_metaformat_register_source(const char *text);
const ImMetaFormat *im_metaformat_lookup(const char *name);

/* B-layout specialisation class for compiler codegen.  The declared bit width
   and bit alignment decide which storage tier a format can use: a native
   8/16/32/64-bit word when the element is fully aligned, otherwise a byte
   tier when every element starts on a byte boundary, a nibble tier when it
   starts on a 4-bit boundary, or the generic bit-stream tier.  This is a
   classification, not a new layout rule; fields stay bit-addressed. */
typedef enum {
    IM_META_STORAGE_BIT = 0,
    IM_META_STORAGE_NIBBLE,
    IM_META_STORAGE_BYTE,
    IM_META_STORAGE_NATIVE
} ImMetaStorageClass;

ImMetaStorageClass im_metaformat_storage_class(const ImMetaFormat *format);
const char *im_metaformat_storage_class_name(ImMetaStorageClass cls);

/* Resolve named set field types and return a canonical source string whose
   field types are uW/iW (caller frees).  Returns NULL with errbuf on failure. */
char *im_metaformat_compile_source(const char *text,
        const ImTypeSet *(*resolver)(const char *name),
        char *errbuf, size_t errcap);

#endif
