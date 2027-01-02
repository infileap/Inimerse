#include "typeset.h"
#include "metaformat.h"

#include <assert.h>
#include <string.h>

int main(void) {
    ImTypeValue values[] = {
        {.kind = IM_TYPE_INT, .integer = 0},
        {.kind = IM_TYPE_INT, .integer = 1},
        {.kind = IM_TYPE_INT, .integer = 2}
    };
    ImTypeValue one = {.kind = IM_TYPE_INT, .integer = 1};
    ImTypeValue four = {.kind = IM_TYPE_INT, .integer = 4};
    ImTypeValue text = {.kind = IM_TYPE_STRING, .string = "1"};

    ImTypeSet *enum_set = im_typeset_enum(IM_TYPE_INT, values, 3);
    ImTypeSet *byte = im_typeset_int_interval(0, 255, true, true);
    ImTypeSet *positive = im_typeset_int_interval(0, INT64_MAX, false, true);
    ImTypeSet *safe_positive = im_typeset_intersection(byte, positive);
    ImTypeSet *combined = im_typeset_union(enum_set, byte);
    ImTypeSet *zero_set = im_typeset_enum(IM_TYPE_INT, values, 1);
    ImTypeSet *without_zero = im_typeset_difference(byte, zero_set);
    ImTypeSet *not_enum = im_typeset_complement(enum_set);
    ImTypeSet *far = im_typeset_int_interval(10, 20, true, true);

    assert(im_typeset_contains(enum_set, &one));
    assert(!im_typeset_contains(enum_set, &four));
    assert(im_typeset_contains(byte, &four));
    assert(im_typeset_contains(safe_positive, &one));
    assert(!im_typeset_contains(safe_positive, &(ImTypeValue){.kind = IM_TYPE_INT, .integer = 0}));
    assert(!im_typeset_contains(byte, &text));
    assert(im_typeset_contains(combined, &four));
    assert(im_typeset_contains(without_zero, &four));
    assert(!im_typeset_contains(without_zero, &(ImTypeValue){.kind = IM_TYPE_INT, .integer = 0}));
    assert(!im_typeset_contains(not_enum, &one));
    assert(im_typeset_contains(not_enum, &four));
    assert(im_typeset_subset(enum_set, byte));
    assert(im_typeset_intersects(enum_set, byte));
    assert(!im_typeset_intersects(enum_set, far));
    assert(im_typeset_cardinality(enum_set) == 3);
    assert(im_typeset_cardinality(byte) == 256);
    ImTypeSet *open_interval = im_typeset_int_interval(0, 10, false, false);
    ImTypeSet *left_open = im_typeset_int_interval(0, 10, false, true);
    ImTypeSet *right_open = im_typeset_int_interval(0, 10, true, false);
    assert(im_typeset_cardinality(open_interval) == 9);
    assert(im_typeset_cardinality(left_open) == 10);
    assert(im_typeset_cardinality(right_open) == 10);
    im_typeset_free(open_interval); im_typeset_free(left_open); im_typeset_free(right_open);
    ImTypeValue extra = {.kind = IM_TYPE_INT, .integer = 9};
    ImTypeSet *extra_set = im_typeset_enum(IM_TYPE_INT, &extra, 1);
    ImTypeSet *finite_union = im_typeset_union(enum_set, extra_set);
    assert(im_typeset_cardinality(finite_union) == 4);
    im_typeset_free(finite_union);
    im_typeset_free(extra_set);
    ImTypeSet *any_set = im_typeset_any();
    assert(im_typeset_cardinality(any_set) == SIZE_MAX);
    im_typeset_free(any_set);

    /* A BOUNDED interval is a finite set, so `materialize_enum` must be able to
       enumerate it -- the header promises NULL only for sets that are not
       finite.  It returned NULL for every interval until the compile-time
       evaluator started composing them, which made a union of two intervals
       report an `infinite` cardinality (STATUS 10.369).  Probed here, not only
       through the engine, so the algebra's own contract has a witness. */
    {
        ImTypeSet *lo = im_typeset_int_interval(0, 9, true, true);
        ImTypeSet *hi = im_typeset_int_interval(10, 19, true, true);
        ImTypeSet *joined = im_typeset_union(lo, hi);
        assert(im_typeset_cardinality(joined) == 20);
        ImTypeSet *mat = im_typeset_materialize_enum(joined);
        assert(mat && im_typeset_enum_count(mat) == 20);
        assert(im_typeset_contains(mat, &(ImTypeValue){.kind = IM_TYPE_INT, .integer = 19}));
        assert(!im_typeset_contains(mat, &(ImTypeValue){.kind = IM_TYPE_INT, .integer = 20}));
        im_typeset_free(mat);

        ImTypeSet *wide = im_typeset_int_interval(0, 99, true, true);
        ImTypeSet *band = im_typeset_int_interval(10, 89, true, true);
        assert(im_typeset_cardinality(im_typeset_intersection(wide, band)) == 80);
        assert(im_typeset_cardinality(im_typeset_difference(wide, band)) == 20);

        /* An UNBOUNDED interval stays refused: `Z` is not an enumeration, and a
           cap that failed toward a number instead of toward NULL would answer a
           cardinality nobody counted. */
        ImTypeSet *unbounded = im_typeset_int_interval(0, INT64_MAX, true, true);
        assert(im_typeset_materialize_enum(unbounded) == NULL);

        /* The OWNING composers release their operands with the result: a
           three-level tree is built out of temporaries and freed ONCE at the
           root.  A leak here would be invisible without a checker, which is why
           the shape is exercised rather than described. */
        ImTypeSet *a2 = im_typeset_int_interval(0, 9, true, true);
        ImTypeSet *b2 = im_typeset_int_interval(10, 19, true, true);
        ImTypeSet *u2 = im_typeset_union_owned(a2, b2);
        ImTypeSet *c2 = im_typeset_int_interval(5, 15, true, true);
        ImTypeSet *i2 = im_typeset_intersection_owned(u2, c2);
        ImTypeSet *d2 = im_typeset_int_interval(7, 8, true, true);
        ImTypeSet *diff2 = im_typeset_difference_owned(i2, d2);
        assert(im_typeset_cardinality(diff2) == 9);
        im_typeset_free(diff2);          /* releases the whole tree */

        im_typeset_free(unbounded);
        im_typeset_free(band);
        im_typeset_free(wide);
        im_typeset_free(joined);
        im_typeset_free(hi);
        im_typeset_free(lo);
    }

    im_typeset_free(combined);
    im_typeset_free(without_zero);
    im_typeset_free(zero_set);
    im_typeset_free(not_enum);
    im_typeset_free(far);
    im_typeset_free(safe_positive);
    im_typeset_free(positive);
    im_typeset_free(byte);
    im_typeset_free(enum_set);

    /* D1 prototype: a fixed-width format validates bit coverage and that each
       field's member set fits the bits that hold it. */
    {
        ImTypeSet *u4 = im_typeset_int_interval(0, 15, true, true);
        ImTypeSet *s4 = im_typeset_int_interval(-8, 7, true, true);
        ImTypeSet *too_wide = im_typeset_int_interval(0, 16, true, true);
        ImTypeSet *empty = im_typeset_empty();
        ImMetaField fields[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 4, .is_signed = false,
             .domain = u4},
            {.name = "b", .bit_offset = 4, .bit_width = 4, .is_signed = true,
             .domain = s4},
        };
        ImMetaFormat ok = {.name = "Pair8", .total_bits = 8,
                           .fields = fields, .field_count = 2};
        char err[128];
        assert(im_metaformat_validate(&ok, err, sizeof(err)) == IM_META_OK);
        assert(im_metaformat_find_field(&ok, "b") == &fields[1]);
        assert(im_metaformat_find_field(&ok, "nope") == NULL);

        ImMetaField overlap[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 5, .domain = u4},
            {.name = "b", .bit_offset = 4, .bit_width = 4, .is_signed = true,
             .domain = s4},
        };
        ImMetaFormat bad = ok;
        bad.fields = overlap;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_OVERLAP);

        ImMetaField uncover[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 4, .domain = u4},
        };
        bad = ok;
        bad.fields = uncover;
        bad.field_count = 1;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_UNCOVERED);

        ImMetaField width[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 4, .domain = too_wide},
            {.name = "pad", .bit_offset = 4, .bit_width = 4, .is_padding = true},
        };
        bad = ok;
        bad.fields = width;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_DOMAIN_WIDTH);

        ImMetaField padded[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 4, .domain = u4},
            {.name = "pad", .bit_offset = 4, .bit_width = 4, .is_padding = true},
        };
        bad = ok;
        bad.fields = padded;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_OK);

        ImMetaField empties[] = {
            {.name = "a", .bit_offset = 0, .bit_width = 4, .domain = empty},
            {.name = "b", .bit_offset = 4, .bit_width = 4, .is_signed = true,
             .domain = s4},
        };
        bad = ok;
        bad.fields = empties;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_OK);

        bad = ok;
        bad.capabilities = IM_META_CAP_BIT_OPS;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_OK);

        /* Unbounded named integer domains are encoded as intervals with an
           INT64_MIN/INT64_MAX sentinel; none of them may certify a fixed-width
           field, even a 64-bit one. */
        ImTypeSet *n_like = im_typeset_int_interval(0, INT64_MAX, true, true);
        ImTypeSet *z_like = im_typeset_int_interval(INT64_MIN, INT64_MAX, true, true);
        ImTypeSet *zp_like = im_typeset_int_interval(1, INT64_MAX, true, true);
        ImTypeSet *zm_like = im_typeset_int_interval(INT64_MIN, -1, true, true);
        ImMetaField unbounded_n[] = {
            {.name = "n", .bit_offset = 0, .bit_width = 64,
             .is_signed = false, .domain = n_like},
        };
        bad = ok;
        bad.total_bits = 64;
        bad.fields = unbounded_n;
        bad.field_count = 1;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_DOMAIN_WIDTH);
        for (int case_no = 0; case_no < 4; case_no++) {
            ImTypeSet *domain = case_no == 0 ? z_like :
                                case_no == 1 ? n_like :
                                case_no == 2 ? zp_like : zm_like;
            ImMetaField f = {.name = "x", .bit_offset = 0, .bit_width = 64,
                             .is_signed = (case_no == 0 || case_no == 3),
                             .domain = domain};
            bad = ok;
            bad.total_bits = 64;
            bad.fields = &f;
            bad.field_count = 1;
            assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_DOMAIN_WIDTH);
        }

        /* A field that asks for bit operations while its domain is not an
           integer/bit-sized domain is refused by the capability check, and the
           same field without that capability falls to the domain-kind check. */
        ImTypeValue float_value = {.kind = IM_TYPE_FLOAT, .real = 1.5};
        ImTypeSet *float_domain = im_typeset_enum(IM_TYPE_FLOAT, &float_value, 1);
        ImMetaField float_field = {.name = "f", .bit_offset = 0,
                                    .bit_width = 1, .domain = float_domain};
        bad = ok;
        bad.total_bits = 1;
        bad.fields = &float_field;
        bad.field_count = 1;
        bad.capabilities = IM_META_CAP_BIT_OPS;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_BIT_CAPABILITY);
        bad.capabilities = IM_META_CAP_NONE;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_DOMAIN_KIND);

        ImTypeValue bool_values[2];
        memset(bool_values, 0, sizeof(bool_values));
        bool_values[0].kind = IM_TYPE_BOOL;
        bool_values[1].kind = IM_TYPE_BOOL;
        bool_values[1].boolean = 1;
        ImTypeSet *bool_domain = im_typeset_enum(
            IM_TYPE_BOOL, bool_values,
            sizeof(bool_values) / sizeof(bool_values[0]));
        ImMetaField wide_bool = {.name = "b", .bit_offset = 0,
                                 .bit_width = 2, .domain = bool_domain};
        bad = ok;
        bad.total_bits = 2;
        bad.fields = &wide_bool;
        bad.field_count = 1;
        bad.capabilities = IM_META_CAP_NONE;
        assert(im_metaformat_validate(&bad, err, sizeof(err)) == IM_META_ERR_FIELD);

        im_typeset_free(n_like);
        im_typeset_free(z_like);
        im_typeset_free(zp_like);
        im_typeset_free(zm_like);
        im_typeset_free(float_domain);
        im_typeset_free(bool_domain);

        im_typeset_free(u4);
        im_typeset_free(s4);
        im_typeset_free(too_wide);
        im_typeset_free(empty);
    }

    /* The D1 textual declaration form parses into the same checked layout the
       descriptor API consumes.  It is a deliberately fixed-width subset: no
       requires clauses, floats, vectors, or variable-length fields. */
    {
        ImMetaParsedFormat parsed;
        char err[256];
#define PARSE_OK(src) (im_metaformat_parse((src), &parsed, err, sizeof(err)) == IM_META_OK)
        assert(PARSE_OK(
            "format IPv4 @size(32) @align(4) @endian(big) @version(1) {\n"
            "  # a field and an explicit padding run\n"
            "  version: u4 @bits(0..3)\n"
            "  ihl:     u4 @bits(4..7)\n"
            "  dscp:    u6 @bits(8..13)\n"
            "  ecn:     u2 @bits(14..15)\n"
            "  total:   u16 @bits(16..31)\n"
            "}"));
        assert(parsed.format.name && strcmp(parsed.format.name, "IPv4") == 0);
        assert(parsed.format.total_bits == 32);
        assert(parsed.format.align_bits == 4);
        assert(parsed.format.endian == IM_META_ENDIAN_BIG);
        assert(parsed.format.version == 1);
        assert(im_metaformat_storage_class(&parsed.format) == IM_META_STORAGE_NIBBLE);
        assert(strcmp(im_metaformat_storage_class_name(
                          im_metaformat_storage_class(&parsed.format)),
                      "nibble") == 0);
        assert(parsed.format.field_count == 5);
        assert(parsed.format.fields[0].bit_offset == 0 &&
               parsed.format.fields[0].bit_width == 4);
        assert(parsed.format.fields[2].is_signed == false);
        assert(parsed.format.fields[4].bit_width == 16);
        assert(im_metaformat_find_field(&parsed.format, "total") ==
               &parsed.fields[4]);
        assert(im_metaformat_find_field(&parsed.format, "missing") == NULL);
        im_metaformat_parse_free(&parsed);
        assert(parsed.fields == NULL && parsed.name == NULL);

        assert(PARSE_OK(
            "format Wire @size(8) {\n"
            "  value: i8 @bits(0..7)\n"
            "  bits: bit_and, bit_or, bit_xor\n"
            "}"));
        assert(parsed.format.field_count == 1);
        assert(parsed.format.fields[0].is_signed);
        assert(parsed.format.capabilities == IM_META_CAP_BIT_OPS);
        assert(parsed.format.align_bits == 1);
        assert(parsed.format.endian == IM_META_ENDIAN_NATIVE);
        assert(parsed.format.version == 0);
        assert(im_metaformat_storage_class(&parsed.format) == IM_META_STORAGE_BIT);
        im_metaformat_parse_free(&parsed);

        assert(PARSE_OK(
            "format Word32 @size(32) @align(32) {\n"
            "  v: u32 @bits(0..31)\n"
            "}"));
        assert(im_metaformat_storage_class(&parsed.format) == IM_META_STORAGE_NATIVE);
        im_metaformat_parse_free(&parsed);

        assert(PARSE_OK(
            "format Packed64 @size(64) @align(8) {\n"
            "  v: u32 @bits(0..31)\n"
            "  w: u32 @bits(32..63)\n"
            "}"));
        assert(im_metaformat_storage_class(&parsed.format) == IM_META_STORAGE_BYTE);
        im_metaformat_parse_free(&parsed);

        assert(PARSE_OK(
            "format Padded @size(8) {\n"
            "  a: u4 @bits(0..3)\n"
            "  pad: reserved @bits(4..7)\n"
            "}"));
        assert(parsed.format.field_count == 2);
        assert(parsed.format.fields[1].is_padding);
        assert(im_metaformat_find_field(&parsed.format, "pad")->bit_width == 4);
        im_metaformat_parse_free(&parsed);

        assert(im_metaformat_parse(
                   "format Bad @size(8) { a: u4 @bits(0..5) b: u4 @bits(4..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_OVERLAP);
        assert(parsed.fields == NULL && parsed.name == NULL);
        assert(im_metaformat_parse(
                   "format Bad @size(8) { a: u4 @bits(0..3) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_UNCOVERED);
        assert(im_metaformat_parse(
                   "format Bad @size(32) { f: f32 @bits(0..31) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_DOMAIN_KIND);
        assert(im_metaformat_parse(
                   "format Bad @size(64) { x: u64 @bits(0..63) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_DOMAIN_WIDTH);
        assert(im_metaformat_parse(
                   "format Bad @size(2) { b: bool @bits(0..1) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_FIELD);
        assert(im_metaformat_parse(
                   "format Bad @size(8) { a: u4 }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG);
        assert(im_metaformat_parse(
                   "format Bad @size(8) { a: u4 @bits(0..3) p: reserved @bits(4..7) } trailing",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG);
        assert(parsed.fields == NULL && parsed.name == NULL);

        /* B semantics: @size need not be byte-sized, @align is in bits and
           must divide the total width. */
        assert(PARSE_OK(
            "format Odd12 @size(12) @align(4) {\n"
            "  lo: u4 @bits(0..3)\n"
            "  hi: u8 @bits(4..11)\n"
            "}"));
        assert(parsed.format.total_bits == 12);
        assert(parsed.format.align_bits == 4);
        assert(parsed.format.field_count == 2);
        im_metaformat_parse_free(&parsed);
        assert(im_metaformat_parse(
                   "format Bad @size(12) @align(8) { x: u12 @bits(0..11) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ALIGN);
        assert(im_metaformat_parse(
                   "format Bad @size(8) @align(3) { x: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ALIGN);
        assert(im_metaformat_parse(
                   "format Bad @size(8) @size(16) { x: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG &&
               strstr(err, "duplicate annotation '@size'"));
        assert(im_metaformat_parse(
                   "format Bad @size(8) @align(8) @align(8) { x: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG &&
               strstr(err, "duplicate annotation '@align'"));
        assert(im_metaformat_parse(
                   "format Bad @size(8) @endian(big) @endian(little) { x: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG &&
               strstr(err, "duplicate annotation '@endian'"));
        assert(im_metaformat_parse(
                   "format Bad @size(8) @version(1) @version(2) { x: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG &&
               strstr(err, "duplicate annotation '@version'"));
        assert(im_metaformat_parse(
                   "format Bad @size(8) { aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa: u8 @bits(0..7) }",
                   &parsed, err, sizeof(err)) == IM_META_ERR_ARG &&
               strstr(err, "identifier is too long"));
        assert(parsed.fields == NULL && parsed.name == NULL);
        im_metaformat_parse_free(&parsed);
#undef PARSE_OK
    }
    return 0;
}
