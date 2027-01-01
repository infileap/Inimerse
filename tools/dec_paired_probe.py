#!/usr/bin/env python3
"""Paired probe: feed one set of inputs to the C builtin and to the script-side
copy that `tools/dec_equivalence.py` counts as an independent implementation.

Why this exists
---------------
`dec_equivalence.py` reports a count of script-side definitions that do *not*
name the C builtin they are filed under.  That count is an upper bound, because
"does not call the same name" is not "computes the same thing".  Closing that
last gap needs the only evidence that settles it: the same inputs, both sides,
compared.

The answer here is deliberately five-way, because the names fall into
different states and collapsing them would lose the finding:

  differs-today   the script copy cannot even be loaded by this engine
                  (`selfhost/eval.im` still uses `type(v)`; the parser wants
                  `v.type`), so "equivalent" is not a question one can ask yet
  differs         after the smallest possible syntax repair, the two sides
                  disagree on some inputs
  agrees          after the same repair they agree on this matrix -- evidence,
                  not proof: a matrix can agree and the functions still differ
                  outside it
  split           the public name is handled by script for one value kind and
                  forwarded to the C builtin for another -- `entity_get` and
                  `entity_set` now walk dict `__base__` chains in script and
                  leave native entity handles to C.  Each side is probed
                  separately: a helper-vs-C matrix on dicts and a route check
                  on both fronts; the selfhost target route cannot create
                  native handles, so native forwarding is checked through
                  `call_builtin` in a host program.

Usage
-----
    python3 tools/dec_paired_probe.py [--ref REF] [--interp build/inimerse]

Everything is read from the object store with `git show`, so the readings are
comparable across trees, and the only thing that runs is the interpreter.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

CASES = [
    ("nil", "nil"),
    ("true", "true"),
    ("false", "false"),
    ("zero", "0"),
    ("one", "1"),
    ("minus-one", "-1"),
    ("zero-f", "0.0"),
    ("one-five", "1.5"),
    ("empty-str", '""'),
    ("str-a", '"a"'),
    ("empty-arr", "[]"),
    ("arr-12", "[1, 2]"),
    ("arr-ab", '["a", "b"]'),
    ("arr-nest", "[[1], 2]"),
    ("empty-dict", "{}"),
    ("dict-a1", '{"a": 1}'),
    ("dict-nested", '{"a": [1, "b"]}'),
    ("dict-deep", '{"k": {"n": nil}}'),
    ("nil-in-arr", "[nil, 1]"),
    ("nil-in-dict", '{"a": nil, "b": 1}'),
    ("arr-deep", "[[[1]]]"),
    ("dict-deep2", '{"a": {"b": {"c": 1}}}'),
    ("mixed-nest", '{"a": [1, {"b": "x"}]}'),
]

# Extra inputs for trim/upper/lower.  They deliberately include bytes at the
# edges of the C implementation: only space/\t/\r/\n are trimmed, and only
# ASCII a-z / A-Z are case-folded.  chr(11)/chr(12) build vertical-tab and
# form-feed bytes (the lexer does not accept \v/\f escapes).
STRING_CASES = [
    ("empty", '""'),
    ("space", '" "'),
    ("spaces", '"   "'),
    ("trim-a", '"  a  "'),
    ("trim-ws", r'"\t\r\n a b \n\r\t"'),
    ("ctl-edge", '" " + chr(11) + " a " + chr(12) + " "'),
    ("inner-nl", r'"a\nb"'),
    ("inner-ws", r'"a \t b"'),
    ("ascii-case", '"abcXYZ123"'),
    ("utf8-case", '"aZéAzÉ"'),
    ("non-str-int", "17"),
    ("non-str-nil", "nil"),
    ("non-str-arr", "[1, 2]"),
    ("non-str-dict", '{"a": 1}'),
]

# String-search/replace inputs.  The binary list is read by startswith,
# endswith and index; the ternary list by replace.  Non-string arguments are
# part of the matrix because the C builtins read `.sval` and therefore treat
# them as the empty string -- the script helpers must agree, not "improve" it.
BINARY_OP_CASES = [
    ("empty-empty", '""', '""'),
    ("a-empty", '"a"', '""'),
    ("empty-a", '""', '"a"'),
    ("abc-a", '"abc"', '"a"'),
    ("abc-ab", '"abc"', '"ab"'),
    ("abc-bc", '"abc"', '"bc"'),
    ("abc-abc", '"abc"', '"abc"'),
    ("abc-abcd", '"abc"', '"abcd"'),
    ("abcd-abc", '"abcd"', '"abc"'),
    ("abab-aba", '"abab"', '"aba"'),
    ("utf8-tail", '"aé"', '"é"'),
    ("utf8-head", '"éa"', '"é"'),
    ("space-prefix", '" a"', '" "'),
    ("int-empty", "17", '""'),
    ("int-one", "17", '"1"'),
    ("nil-empty", "nil", '""'),
    ("arr-empty", "[1, 2]", '""'),
    ("str-int", '"17"', "17"),
    ("str-arr", '"a"', "[1]"),
    ("nil-nil", "nil", "nil"),
]

REPLACE_OP_CASES = [
    ("abc-a-X", '"abc"', '"a"', '"X"'),
    ("abc-abc-X", '"abc"', '"abc"', '"X"'),
    ("aaaa-aa-b", '"aaaa"', '"aa"', '"b"'),
    ("abababa-aba-X", '"abababa"', '"aba"', '"X"'),
    ("abc-empty-X", '"abc"', '""', '"X"'),
    ("abc-b-empty", '"abc"', '"b"', '""'),
    ("abc-x-y", '"abc"', '"x"', '"y"'),
    ("empty-a-b", '""', '"a"', '"b"'),
    ("utf8", '"aéa"', '"é"', '"X"'),
    ("tail", '"aab"', '"ab"', '"Z"'),
    ("int-a-y", "17", '"a"', '"y"'),
    ("str-int-y", '"a1a"', "1", '"y"'),
    ("str-a-int", '"aba"', '"a"', "7"),
    ("nil-nil-nil", "nil", "nil", "nil"),
]

# substr inputs.  start/len must be ints; the C builtin reads `.ival` without
# a type check, so floats are outside the pinned contract.  Non-string source
# is read as empty, as in the other string builtins.
SUBSTR_CASES = [
    ("basic", '"abcdef"', "2", "3"),
    ("start-zero", '"abcdef"', "0", "4"),
    ("zero-len", '"abcdef"', "2", "0"),
    ("negative-len", '"abcdef"', "2", "-1"),
    ("past-end", '"abcdef"', "2", "99"),
    ("start-at-end", '"abc"', "3", "2"),
    ("start-past-end", '"abc"', "99", "2"),
    ("negative-start", '"abcdef"', "-2", "5"),
    ("negative-short", '"abcdef"', "-2", "2"),
    ("negative-clamp", '"abcdef"', "-99", "2"),
    ("empty-src", '""', "0", "1"),
    ("utf8", '"aé"', "1", "2"),
    ("large-len", '"abcdefghij"', "5", "2147483643"),
    ("non-str-src", "17", "1", "1"),
]

# chars inputs.  UTF-8 is byte-wise in C, so the array comparison below only
# prints lengths (the byte strings are not necessarily valid UTF-8).
CHARS_CASES = [
    ("empty", '""'),
    ("single", '"a"'),
    ("abc", '"abc"'),
    ("space", '"a b"'),
    ("utf8", '"aé"'),
    ("digits", '"123"'),
    ("non-str-int", "17"),
    ("non-str-nil", "nil"),
    ("non-str-arr", "[1, 2]"),
]

# split inputs.  Non-string source/separator become empty strings in C; an
# empty separator then becomes a single space.
SPLIT_CASES = [
    ("empty-comma", '""', '","'),
    ("one", '"a"', '","'),
    ("two", '"a,b"', '","'),
    ("empty-part", '"a,,b"', '","'),
    ("leading", '",a"', '","'),
    ("trailing", '"a,"', '","'),
    ("only-sep", '","', '","'),
    ("two-sep", '",,"', '","'),
    ("sep-empty-space", '"a b"', '""'),
    ("space-edges", '" a "', '""'),
    ("space-consecutive", '"a  b"', '""'),
    ("sep-missing", '"abc"', '"z"'),
    ("sep-longer", '"ab"', '"abc"'),
    ("overlap", '"aaa"', '"aa"'),
    ("utf8", '"aéa"', '"é"'),
    ("non-str-src", "17", '","'),
    ("non-str-sep", '"a b"', "17"),
    ("both-non-str", "17", "17"),
]

# pop inputs.  Each row builds two fresh arrays, one for each side, because
# the builtin mutates its argument.
POP_CASES = [
    ("empty", "[]"),
    ("single", "[1]"),
    ("multi", "[1, 2, 3]"),
    ("last-nil", "[1, nil]"),
    ("mixed", '["a", 2, true]'),
    ("nested", "[[1], 2]"),
    ("dict-item", '[{"a": 1}, 2]'),
    ("non-arr-int", "17"),
    ("non-arr-nil", "nil"),
    ("non-arr-str", '"ab"'),
    ("non-arr-dict", '{"a": 1}'),
]

# ord inputs.  C reads the first byte as unsigned char; empty/non-string
# values are 0.  chr() builds raw bytes at the top of the byte range.
ORD_CASES = [
    ("empty", '""'),
    ("a", '"a"'),
    ("A", '"A"'),
    ("zero-char", '"0"'),
    ("space", '" "'),
    ("inner", '"abc"'),
    ("utf8-e-acute", '"é"'),
    ("utf8-tail", '"aé"'),
    ("byte-1", "chr(1)"),
    ("byte-127", "chr(127)"),
    ("byte-128", "chr(128)"),
    ("byte-200", "chr(200)"),
    ("byte-255", "chr(255)"),
    ("non-str-int", "17"),
    ("non-str-nil", "nil"),
    ("non-str-bool", "true"),
    ("non-str-arr", "[1, 2]"),
    ("non-str-dict", '{"a": 1}'),
]

# chr inputs.  C takes the low byte of an int (0 yields the empty string)
# and yields the empty string for every non-int type.
CHR_CASES = [
    ("zero", "0"),
    ("ascii", "65"),
    ("neg", "-1"),
    ("byte-128", "128"),
    ("byte-200", "200"),
    ("byte-255", "255"),
    ("wrap-256", "256"),
    ("wrap-257", "257"),
    ("str", '"A"'),
    ("nil", "nil"),
    ("bool", "true"),
    ("float", "1.5"),
    ("arr", "[1]"),
]

# keys inputs.  Non-dict values return []; dict key order must match C.
KEYS_CASES = [
    ("empty", "{}"),
    ("a", '{"a": 1}'),
    ("two", '{"a": 1, "b": 2}'),
    ("order", '{"b": 2, "a": 1}'),
    ("num-keys", '{1: "x", 2: "y"}'),
    ("bool-int-keys", '{1: "x", true: "y"}'),
    ("nil-key", "{nil: 1}"),
    ("nil-value", '{"a": nil}'),
    ("nested", '{"outer": {"inner": 1}}'),
    ("non-dict-int", "17"),
    ("non-dict-str", '"ab"'),
    ("non-dict-arr", "[1, 2]"),
    ("non-dict-nil", "nil"),
    ("non-dict-bool", "true"),
]

# has inputs.  C only accepts dicts and compares keys with val_eq; extra
# non-dict and cross-type key cases pin that behavior.
HAS_CASES = [
    ("present", '{"a": 1}', '"a"'),
    ("missing", '{"a": 1}', '"b"'),
    ("empty", "{}", '"a"'),
    ("nil-value", '{"a": nil}', '"a"'),
    ("num-int", '{1: "x"}', "1"),
    ("num-float", '{1: "x"}', "1.0"),
    ("bool-int", '{true: "x"}', "1"),
    ("string-num", '{"1": "x"}', "1"),
    ("nil-key", "{nil: 1}", "nil"),
    ("nested", '{"a": {"b": 2}}', '"a"'),
    ("non-dict-int", "17", '"a"'),
    ("non-dict-str", '"ab"', '"a"'),
    ("non-dict-arr", "[1, 2]", "0"),
    ("non-dict-nil", "nil", "nil"),
]

# len/count/size inputs.  C len coerces scalars (int identity, float truncation,
# other scalars 0); count/size accept collections only, and size returns nil for
# negative int/float.  Set cases use variables initialized in collection_fn_matrix.
COLLECTION_CASES = [
    ("nil", "nil"),
    ("true", "true"),
    ("false", "false"),
    ("zero", "0"),
    ("one", "1"),
    ("minus-one", "-1"),
    ("zero-f", "0.0"),
    ("one-five", "1.5"),
    ("neg-f", "-2.9"),
    ("empty-str", '""'),
    ("str-a", '"a"'),
    ("str-utf8", '"aé"'),
    ("empty-arr", "[]"),
    ("arr-12", "[1, 2, 3]"),
    ("empty-dict", "{}"),
    ("dict-a1", '{"a": 1}'),
    ("dict-ab", '{"a": 1, "b": 2}'),
    ("set-small", "set_small"),
    ("set-empty", "set_empty"),
    ("set-interval", "set_interval"),
    ("set-infinite", "set_inf"),
    ("set-big", "set_big"),
    ("dict-removed", "dict_removed"),
]

# sum inputs.  C sum accepts arrays and sets only; a non-numeric element
# throws "sum: non-numeric element", integer overflow throws numeric_overflow,
# and any float switches the whole result to float.  C set enumeration is not
# reachable through `for x in set` (compiler lowers for-in to len + index, and
# indexing a set yields nil), so the helper converts sets with `list(v)`.
# Set variables are initialized in sum_result_matrix.
SUM_CASES = [
    ("arr-empty", "[]"),
    ("arr-int", "[1, 2, 3]"),
    ("arr-float", "[1, 2.5]"),
    ("arr-float-first", "[2.5, 3]"),
    ("arr-neg", "[-5, 2]"),
    ("arr-one-float", "[1.0]"),
    ("arr-nonnum-str", '[1, "a"]'),
    ("arr-nonnum-nil", "[1, nil]"),
    ("arr-overflow", "[9223372036854775807, 1]"),
    ("arr-overflow-float", "[9223372036854775807, 1, 0.5]"),
    ("non-int", "5"),
    ("non-str", '"x"'),
    ("non-nil", "nil"),
    ("non-bool", "true"),
    ("set-small", "set_small"),
    ("set-empty", "set_empty"),
    ("set-interval", "set_interval"),
    ("set-float", "set_float"),
    ("set-inf", "set_inf"),
]

# Result constructors/check.  C uses top-N arity for supplied arguments; zero
# argument calls read leftover stack/register state and are left unpinned.
OK_CASES = [
    ("nil", "nil"),
    ("int", "7"),
    ("str", '"x"'),
    ("arr", "[1, 2]"),
    ("dict", '{"a": 1}'),
    ("bool", "true"),
]

ERR_CASES = [
    ("nil", "nil"),
    ("str", '"bad"'),
    ("int", "7"),
    ("arr", "[1, 2]"),
    ("dict", '{"a": 1}'),
]

IS_OK_CASES = [
    ("ok-int", "ok(7)"),
    ("err-str", 'err("x")'),
    ("dict-true", '{"ok": true, "value": 1}'),
    ("dict-false", '{"ok": false}'),
    ("dict-ok-int", '{"ok": 1}'),
    ("dict-missing", '{"value": 1}'),
    ("str", '"x"'),
    ("nil", "nil"),
    ("bool", "true"),
]

RESULT_VALUE_CASES = [
    ("nil", "nil"),
    ("int", "5"),
    ("str", '"x"'),
    ("dict-ok", '{"ok": true, "value": 7}'),
    ("dict-fail", '{"ok": false, "value": 7}'),
    ("dict-ok-missing", '{"ok": true}'),
    ("dict-ok-int", '{"ok": 1, "value": 9}'),
    ("dict-ok-nil", '{"ok": true, "value": nil}'),
]

RESULT_ERROR_CASES = [
    ("nil", "nil"),
    ("int", "5"),
    ("str", '"x"'),
    ("bool", "true"),
    ("dict-ok", '{"ok": true, "value": 7}'),
    ("dict-fail", '{"ok": false, "error": "bad"}'),
    ("dict-fail-missing", '{"ok": false}'),
    ("dict-ok-int", '{"ok": 1, "error": "e"}'),
    ("dict-missing-ok", '{"error": "e"}'),
    ("dict-ok-false-value", '{"ok": false, "value": 7}'),
]

UNWRAP_OR_CASES = [
    ("dict-ok", '{"ok": true, "value": 7}, 9'),
    ("dict-ok-str", '{"ok": true, "value": "x"}, 9'),
    ("dict-ok-nil", '{"ok": true, "value": nil}, 9'),
    ("dict-ok-missing", '{"ok": true}, 9'),
    ("dict-false", '{"ok": false}, 9'),
    ("dict-false-value", '{"ok": false, "value": 8}, 9'),
    ("dict-ok-int1", '{"ok": 1, "value": 8}, 9'),
    ("dict-ok-strtrue", '{"ok": "true", "value": 8}, 9'),
    ("dict-missing-ok", '{"value": 8}, 9'),
    ("nil", "nil, 9"),
    ("int", "5, 9"),
    ("str", '"x", 9'),
    ("bool", "true, 9"),
    ("array", "[1], 9"),
    ("err-str", 'err("bad"), 9'),
    ("ok-int", "ok(7), 9"),
    ("nested-ok", 'ok({"ok": true, "value": 3}), 9'),
]

DICT_HAS_CASES = [
    ("dict-a1", 'd = {"a": 1}', 'd, "a"'),
    ("dict-b", 'd = {"a": 1}', 'd, "b"'),
    ("non-dict", "d = 5", 'd, "a"'),
    ("nil-dict", "d = nil", 'd, "a"'),
    ("array-dict", "d = [1, 2]", 'd, "0"'),
    ("missing-nil-key", 'd = {"a": 1}', "d, nil"),
    ("nil-key", "d = {nil: 5}", "d, nil"),
    ("int-key", 'd = {5: "v"}', "d, 5"),
    ("int-key-float", 'd = {5: "v"}', "d, 5.0"),
    ("float-key-int", 'd = {5.0: "v"}', "d, 5"),
    ("large-int-key", 'd = {5000000000: "v"}', "d, 5000000000"),
    ("large-int-float", 'd = {5000000000: "v"}', "d, 5000000000.0"),
    ("large-float-int", 'd = {5000000000.0: "v"}', "d, 5000000000"),
    ("intmax-float", 'd = {2147483647: "v"}', "d, 2147483647.0"),
    ("intmin-float", 'd = {-2147483648: "v"}', "d, -2147483648.0"),
    ("int-over-float", 'd = {2147483648: "v"}', "d, 2147483648.0"),
    ("bool-true-int", 'd = {true: "v"}', "d, 1"),
    ("bool-false-int0", 'd = {false: "v"}', "d, 0"),
    ("bool-true", 'd = {true: "v"}', "d, true"),
    ("array-same", 'a = [1]\nd = {a: "v"}', "d, a"),
    ("array-diff", 'a = [1]\nb = [1]\nd = {a: "v"}', "d, b"),
    ("dict-same", 'a = {"x": 1}\nd = {a: "v"}', "d, a"),
    ("dict-diff", 'a = {"x": 1}\nb = {"x": 1}\nd = {a: "v"}', "d, b"),
    ("func-same", 'a = () -> 1\nd = {a: "v"}', "d, a"),
    ("func-diff", 'a = () -> 1\nb = () -> 1\nd = {a: "v"}', "d, b"),
    ("set-same", 'a = 1, 2, 3\nd = {a: "v"}', "d, a"),
    ("set-diff", 'a = 1, 2, 3\nb = 1, 2, 3\nd = {a: "v"}', "d, b"),
]

PUSH_CASES = [
    ("array-extend", "[1, 2]", "ca, 3", "sa, 3"),
    ("empty", "[]", "ca, 7", "sa, 7"),
    ("nil-elem", "[1]", "ca, nil", "sa, nil"),
    ("nested-elem", "[]", "ca, [4]", "sa, [4]"),
    ("extra-left", "[4]", "9, ca, 7", "sa, 7"),
    ("extra-right", "[4]", "ca, 7, 9", "7, 9"),
    ("dict", '{"a": 1}', "ca, 5", "sa, 5"),
    ("string", '"x"', "ca, 5", "sa, 5"),
    ("nil", "nil", "ca, 5", "sa, 5"),
    ("int", "7", "ca, 5", "sa, 5"),
]

ROUND_CASES = [
    ("int", "5, 0"),
    ("int-negdigits", "5, -2"),
    ("float-two", "1.2345, 2"),
    ("half-pos", "2.5, 0"),
    ("half-neg", "-2.5, 0"),
    ("negzero", "-0.4, 0"),
    ("negzero-two", "-0.0004, 2"),
    ("digits-12", "1.5, 12"),
    ("digits-neg12", "1.5, -12"),
    ("digits-big-int", "1.5, 5000000000"),
    ("digits-big-negint", "1.5, -5000000000"),
    ("digits-intmax", "1.5, 2147483647"),
    ("digits-intmin", "1.5, -2147483648"),
    ("digits-float-max", "1.5, 2147483647.0"),
    ("digits-float-over", "1.5, 2147483648.0"),
    ("digits-float-neg", "1.5, -2147483649.0"),
    ("digits-bool", "1.55, true"),
    ("digits-nil", "1.5, nil"),
    ("digits-str", '1.5, "x"'),
    ("bad-x", '"x", 2'),
    ("nil-x", "nil, 2"),
    ("nan", "sqrt(-1), 2"),
    ("inf", "1.0 / 0.0, 2"),
]

TYPE_CASES = [
    ("nil", "v = nil"),
    ("bool-true", "v = true"),
    ("bool-false", "v = false"),
    ("int", "v = 7"),
    ("float", "v = 1.5"),
    ("string", 'v = "x"'),
    ("array", "v = [1, 2]"),
    ("dict", 'v = {"a": 1}'),
    ("set-small", "v = 1, 2, 3"),
    ("set-range", "v = Z[1~4]"),
    ("function", "v = () -> 42"),
]

REMOVE_CASES = [
    ("array-mid", "ca = [1, 2, 3]\nsa = [1, 2, 3]", "ca, 1", "sa, 1"),
    ("array-first", "ca = [1, 2, 3]\nsa = [1, 2, 3]", "ca, 0", "sa, 0"),
    ("array-last", "ca = [1, 2, 3]\nsa = [1, 2, 3]", "ca, 2", "sa, 2"),
    ("array-only", "ca = [7]\nsa = [7]", "ca, 0", "sa, 0"),
    ("array-empty", "ca = []\nsa = []", "ca, 0", "sa, 0"),
    ("array-oob", "ca = [1, 2]\nsa = [1, 2]", "ca, 2", "sa, 2"),
    ("array-neg", "ca = [1, 2]\nsa = [1, 2]", "ca, -1", "sa, -1"),
    ("array-float-key", "ca = [1, 2]\nsa = [1, 2]", "ca, 1.0", "sa, 1.0"),
    ("array-bool-key", "ca = [1, 2]\nsa = [1, 2]", "ca, true", "sa, true"),
    ("array-str-key", 'ca = [1, 2]\nsa = [1, 2]', 'ca, "1"', 'sa, "1"'),
    ("array-nil-key", "ca = [1, 2]\nsa = [1, 2]", "ca, nil", "sa, nil"),
    ("array-strings", 'ca = ["a", "b", "c"]\nsa = ["a", "b", "c"]', "ca, 0", "sa, 0"),
    ("array-nested", "ca = [[1], [2], [3]]\nsa = [[1], [2], [3]]", "ca, 1", "sa, 1"),
    ("array-nil", "ca = [1, nil, 2]\nsa = [1, nil, 2]", "ca, 1", "sa, 1"),
    ("dict-existing", 'ca = {"a": 1, "b": 2}\nsa = {"a": 1, "b": 2}', 'ca, "a"', 'sa, "a"'),
    ("dict-missing", 'ca = {"a": 1, "b": 2}\nsa = {"a": 1, "b": 2}', 'ca, "z"', 'sa, "z"'),
    ("dict-empty", "ca = {}\nsa = {}", 'ca, "a"', 'sa, "a"'),
    ("dict-int-key", 'ca = {5: "v"}\nsa = {5: "v"}', "ca, 5", "sa, 5"),
    ("dict-int-float-key", 'ca = {5: "v"}\nsa = {5: "v"}', "ca, 5.0", "sa, 5.0"),
    ("dict-float-int-key", 'ca = {5.0: "v"}\nsa = {5.0: "v"}', "ca, 5", "sa, 5"),
    ("dict-bool-int-key", 'ca = {true: "v"}\nsa = {true: "v"}', "ca, 1", "sa, 1"),
    ("dict-bool-key", 'ca = {true: "v"}\nsa = {true: "v"}', "ca, true", "sa, true"),
    ("dict-nil-key", "ca = {nil: 5}\nsa = {nil: 5}", "ca, nil", "sa, nil"),
    ("dict-array-key", 'ka = [1]\nca = {ka: "v"}\nsa = {ka: "v"}', "ca, ka", "sa, ka"),
    ("dict-array-other", 'ka = [1]\nkb = [1]\nca = {ka: "v"}\nsa = {ka: "v"}', "ca, kb", "sa, kb"),
    ("dict-dict-key", 'ka = {"x": 1}\nca = {ka: "v"}\nsa = {ka: "v"}', "ca, ka", "sa, ka"),
    ("string", 'ca = "xx"\nsa = "xx"', "ca, 0", "sa, 0"),
    ("nil", "ca = nil\nsa = nil", "ca, 0", "sa, 0"),
    ("int", "ca = 5\nsa = 5", "ca, 0", "sa, 0"),
    ("array-extra-left", "ca = [1, 2]\nsa = [1, 2]", "9, ca, 0", "9, sa, 0"),
    ("array-extra-right", "ca = [1, 2]\nsa = [1, 2]", "ca, 0, 9", "sa, 0, 9"),
]

# fmt_int inputs.  C fmt_int only accepts int (returns nil otherwise) and
# formats it as a signed 64-bit decimal string.
FMT_INT_CASES = [
    ("zero", "0"),
    ("one", "1"),
    ("neg-one", "-1"),
    ("nine", "9"),
    ("ten", "10"),
    ("neg-ten", "-10"),
    ("42", "42"),
    ("neg42", "-42"),
    ("intmax", "9223372036854775807"),
    ("intmin", "-9223372036854775807 - 1"),
    ("p2p31m1", "2147483647"),
    ("neg2p31", "-2147483648"),
    ("p2p32", "4294967296"),
    ("p2p53p1", "9007199254740993"),
    ("big", "123456789012345678"),
    ("neg-big", "-123456789012345678"),
    ("1e18", "1000000000000000000"),
    ("str", '"42"'),
    ("float", "1.0"),
    ("bool", "true"),
    ("nil", "nil"),
    ("array", "[1, 2]"),
    ("dict", "{}"),
    ("extra", "1, 2"),
    ("extra-neg", "-1, -2"),
]

# str-format inputs.  Top-level str uses %lld for ints and %.17g for floats;
# str-format inputs.  Top-level str uses %lld for ints and %.17g for floats;
# containers go through value_to_string (6-digit float format, depth-limited
# expansion, 255-byte nested strings, 127-byte dict keys, 1024-byte output).
# Set/function values are helper-vs-C only: the selfhost target route cannot
# construct sets/ranges or function values.  Set variables are initialized in
# str_fn_matrix.
STR_CASES = [
    ("nil", "nil"),
    ("true", "true"),
    ("false", "false"),
    ("int-zero", "0"),
    ("int-neg", "-42"),
    ("int-max", "9223372036854775807"),
    ("int-min", "-9223372036854775807 - 1"),
    ("float-one", "1.0"),
    ("float-01", "0.1"),
    ("float-third", "0.3333333333333333"),
    ("float-neg", "-2.5"),
    ("float-negzero", "-0.0"),
    ("float-1e15", "1e15"),
    ("float-1e16", "1e16"),
    ("float-1e-7", "1e-7"),
    ("float-small", "999999.9999999"),
    ("float-1e300", "1e300"),
    ("str", '"abc"'),
    ("str-utf8", '"aé"'),
    ("str-empty", '""'),
    ("arr-empty", "[]"),
    ("arr-12", "[1, 2]"),
    ("arr-float", "[0.1, 0.3333333333333333]"),
    ("arr-bigfloat", "[1e300, 1e16, 1e15, 1e-7]"),
    ("arr-mixed", "[nil, true, false]"),
    ("arr-nest", "[[1], 2]"),
    ("arr-deep", "[[[1]]]"),
    ("arr-deep4", "[[[[1]]]]"),
    ("dict-empty", "{}"),
    ("dict-1", '{"a": 1}'),
    ("dict-float", '{"a": 0.1, "b": [0.3333333333333333]}'),
    ("dict-nil", '{"a": nil}'),
    ("dict-intkeys", '{1: "a", 2: "b"}'),
    ("dict-boolkeys", '{true: "t", false: "f"}'),
    ("dict-nested", '{"k": {"n": [1.5, "z"]}}'),
    ("dict-deep", '{"a": {"b": {"c": 1}}}'),
    ("set-small", "set_small"),
    ("set-empty", "set_empty"),
    ("set-interval", "set_interval"),
    ("set-float", "set_float"),
    ("set-inf", "set_inf"),
    ("set-N", "N"),
    ("set-Z", "Z"),
    ("set-Zplus", "Z+"),
    ("set-Zminus", "Z-"),
    ("set-float1", "float1"),
    ("arr-set", "[Z[1~4]]"),
    ("dict-set", '{"s": Z[1~4]}'),
    ("arr-sets", "[[N], [Z[1~4]]]"),
    ("function", "f"),
    ("arr-function", "[f]"),
    ("str-300", '"' + "x" * 300 + '"'),
    ("arr-long-str", '["' + "x" * 300 + '"]'),
    ("dict-long-val", '{"k": "' + "x" * 300 + '"}'),
    ("dict-long-key", '{"' + "k" * 300 + '": 1}'),
    ("arr-long-inner", '[["' + "x" * 300 + '"]]'),
    ("arr-many", "[" + ", ".join(str(i) for i in range(1, 201)) + "]"),
]

# list inputs.  C list returns the same array object for an array argument,
# enumerates a finite set with vm_set_to_array, and returns nil for everything
# else; top-N arity is left to the wrapper/route cases.
LIST_CASES = [
    ("nil", "nil"),
    ("true", "true"),
    ("false", "false"),
    ("int", "42"),
    ("int-neg", "-7"),
    ("float", "3.9"),
    ("str-empty", '""'),
    ("str", '"ab"'),
    ("dict-empty", "{}"),
    ("dict", '{"a": 1}'),
    ("arr-empty", "[]"),
    ("arr-12", "[1, 2]"),
    ("arr-nest", "[[1], 2]"),
    ("arr-mixed", '[nil, true, "x"]'),
    ("arr-long", '["' + "x" * 300 + '"]'),
    ("arr-set", "[set_small]"),
    ("set-small", "set_small"),
    ("set-empty", "set_empty"),
    ("set-interval", "set_interval"),
    ("set-float", "set_float"),
    ("set-inf", "set_inf"),
    ("set-N", "N"),
    ("set-Z", "Z"),
]

# join inputs.  C reads top-N stack arguments: if the last is a string and
# there is a previous argument, the last is the separator and the previous
# is the array; otherwise the last is the array and the separator is empty.
# Each element is formatted by value_to_string into a 256-byte buffer
# (strings truncate to 255 bytes) and then concatenated; the current runtime
# has no total output cap.  Set-bearing arrays are named variables because C
# join pops its array before value_to_string enumerates a finite set, which
# can trigger GC and make an inline literal disappear.  Zero-argument join
# returns without pushing in C and is left unpinned.
JOIN_CASES = [
    ("empty", "[]"),
    ("empty-sep", '[], "-"'),
    ("arr-str-sep", '["a", "b"], "-"'),
    ("arr-int-sep", '[1, 2, 3], ", "'),
    ("arr-float-sep", '[1.5, 0.1, 1 / 3], ","'),
    ("arr-mixed-sep", '[nil, true, false], "; "'),
    ("arr-nested-sep", '[[1, 2], [3]], ","'),
    ("arr-dict-sep", '[{"a": 1, "b": "x"}], ";"'),
    ("dict-strkeys", '[{"1": "a", "2": "b"}], ","'),
    ("dict-intkeys", '[{1: "a", 2: "b"}], ","'),
    ("set-interval", 'arr_set_interval, ","'),
    ("set-mixed", 'arr_set_mixed, ","'),
    ("set-name", 'arr_set_name, ","'),
    ("set-empty", 'arr_set_empty, ","'),
    ("set-inf", 'arr_set_inf, ","'),
    ("set-float", 'arr_set_float, ","'),
    ("long-str", '["' + "x" * 300 + '"]'),
    ("long-str-two", '["' + "x" * 300 + '", "b"]'),
    ("array-many", '[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], ", "'),
    ("nested-long", '[["' + "x" * 300 + '"], "z"], ","'),
    ("depth-three", '[[[[1]]]], ","'),
    ("floats-huge", '[1e16, 1e15 + 0.5, 1e20, -1e20], ","'),
    ("floats-small", '[1e-7, 0.0000005, 0.9999999, -0.9999999, 999999.9999999], ","'),
    ("floats-17g", '[0.1, 0.3333333333333333], ","'),
    ("extra-args", '[1, 2], "-", ["x", "y"], "--"'),
    ("extra-nonstring", '[1], "-", "extra"'),
    ("nonstring-sep", '[1, 2], "-", 7'),
    ("nonarray", '"abc", ","'),
    ("empty-str", '[""], ","'),
    ("empty-join-sep", '["a"], ""'),
    ("neg-floats", '[-1, -2.5, -0.4, 0.0], ","'),
    ("dict-longvals", '[{"key": "' + "y" * 200 + '", "b": "' + "z" * 200 + '"}], ";"'),
    ("dict-longkey", '[{"' + "k" * 150 + '": 1}], ";"'),
    ("bool-keys", '[{true: "t", false: "f"}], ","'),
    ("dict-multi", '[{"a": 1}, {"b": 2}], "--"'),
    ("sep-multi", '["a", "b", "c"], "--"'),
    ("nil-sep", '["a"], nil'),
    ("nil-extra", '[1], "-", nil'),
]

# Bitwise inputs.  C integers are 64-bit signed; shifts are exact only while
# the result fits, shl refuses negative/overflowing shifts, shr saturates at
# width 64, and bit_not is ~x (with -1-... ranges).  Case labels are repeated
# inside each matrix row, so they stay unique per row.
BIT_BINARY_CASES = [
    ("zero-zero", "0", "0"),
    ("zero-one", "0", "1"),
    ("one-neg1", "1", "-1"),
    ("12-10", "12", "10"),
    ("neg5-3", "-5", "3"),
    ("max-neg1", "9223372036854775807", "-1"),
    ("min-max", "-9223372036854775807 - 1", "9223372036854775807"),
    ("min-neg1", "-9223372036854775807 - 1", "-1"),
    ("min-min", "-9223372036854775807 - 1", "-9223372036854775807 - 1"),
    ("2p31m1-neg2p31", "2147483647", "-2147483648"),
    ("2p32m1-neg2p32", "4294967295", "-4294967296"),
    ("2p32-2p32", "4294967296", "4294967296"),
    ("2p62-2p62", "4611686018427387904", "4611686018427387904"),
    ("mix-big", "-1234567890123456789", "987654321098765432"),
    ("neg-large", "-9007199254740993", "9007199254740993"),
    ("small-mix", "5", "-2"),
]

BIT_NOT_CASES = [
    ("zero", "0"),
    ("one", "1"),
    ("neg1", "-1"),
    ("five", "5"),
    ("negfive", "-5"),
    ("min", "-9223372036854775807 - 1"),
    ("max", "9223372036854775807"),
    ("big", "1234567890123456789"),
]

BIT_SHIFT_CASES = [
    ("zero-0", "0", "0"),
    ("one-0", "1", "0"),
    ("one-1", "1", "1"),
    ("one-62", "1", "62"),
    ("one-63", "1", "63"),
    ("neg1-63", "-1", "63"),
    ("neg8-1", "-8", "1"),
    ("neg7-1", "-7", "1"),
    ("neg1-64", "-1", "64"),
    ("neg1-100", "-1", "100"),
    ("pos1-64", "1", "64"),
    ("pos1-100", "1", "100"),
    ("min-63", "-9223372036854775807 - 1", "63"),
    ("max-1", "9223372036854775807", "1"),
    ("neg1-0", "-1", "0"),
    ("zero-1000", "0", "1000"),
]

# Entity property pairs.  The C builtin and the script helper must agree on
# dicts (the script side walks `__base__`; C now also accepts dict templates),
# while native entity handles are forwarded to C.  Each case is a
# (label, dict literal, key) tuple for get and (label, dict literal, key,
# value) for set.
ENTITY_GET_CASES = [
    ("self", '{"a": 1}', '"a"'),
    ("missing", "{}", '"a"'),
    ("proto", '{"a": 1, "__base__": {"b": 2}}', '"b"'),
    ("shadow", '{"a": 1, "__base__": {"a": 2}}', '"a"'),
    ("proto-miss", '{"__base__": {"b": 2}}', '"c"'),
    ("deep", '{"__base__": {"__base__": {"c": 3}}}', '"c"'),
    ("base-nil", '{"__base__": nil}', '"a"'),
    ("int-key", '{"a": 1}', "1"),
]

ENTITY_SET_CASES = [
    ("new-int", '{"a": 1}', '"b"', "2"),
    ("replace", '{"a": 1}', '"a"', "5"),
    ("nil-value", '{"a": 1}', '"a"', "nil"),
    ("string-value", '{"a": 1}', '"a"', '"x"'),
    ("child-proto", '{"a": 1, "__base__": {"b": 2}}', '"b"', "9"),
    ("new-on-proto", '{"__base__": {"b": 2}}', '"c"', "3"),
]

# Entity behavior through the C frontend and the selfhost interpreter.  Only
# dicts and invalid non-dict values can be constructed in the target language
# on both routes; valid native handles need the host (see the native probe).
ENTITY_ROUTE_PROGRAM = r'''
d = {"a": 1, "__base__": {"b": 2}}
say "ED1|" + str(entity_get(d, "a") == 1)
say "ED2|" + str(entity_get(d, "b") == 2)
say "ED3|" + str(entity_get(d, "z") == nil)
d2 = {"a": 1, "__base__": {"a": 2}}
say "ED4|" + str(entity_get(d2, "a") == 1)
say "ED5|" + str(entity_get({"__base__": {"__base__": {"c": 3}}}, "c") == 3)
say "ED6|" + str(entity_set(d, "a", 5) == 5)
say "ED7|" + str(entity_get(d, "a") == 5)
say "ED8|" + str(entity_get(d["__base__"], "a") == nil)
say "ED9|" + str(entity_set(d, "x", "q") == "q")
say "ED10|" + str(entity_get(d, "x") == "q")
say "ED11|" + str(entity_get(0, "x") == nil)
say "ED12|" + str(entity_set(0, "x", 1) == 0)
say "ED13|" + str(entity_get(nil, "x") == nil)
say "ED14|" + str(entity_set(nil, "x", 1) == 0)
'''

ENTITY_ROUTE_EXPECTED = ["ED%d|true" % i for i in range(1, 15)]

# Native handles cannot be created by the selfhost target route (entity_spawn
# is not dispatched there).  This host program imports the staged eval.im and
# compares direct C calls against the selfhost `call_builtin` dispatch.
ENTITY_NATIVE_PROGRAM = r'''
import "selfhost/eval.im"
entity_clear()
h = entity_spawn(10, 20, 3)
say "EN1|" + str(entity_get(h, "kind") == 3)
say "EN2|" + str(call_builtin("entity_get", [h, "kind"]) == 3)
say "EN3|" + str(entity_set(h, "x", 12) == 1)
say "EN4|" + str(call_builtin("entity_set", [h, "x", 7]) == 1)
say "EN5|" + str(call_builtin("entity_get", [h, "x"]) == 7)
say "EN6|" + str(entity_get(h, "x") == 7)
'''

ENTITY_NATIVE_EXPECTED = ["EN%d|true" % i for i in range(1, 7)]

# C front vs selfhost eval.im route, using the real builtin names
# (`trim`/`upper`/`lower`/`bool`/`startswith`/`endswith`/`index`/`replace`).
# Each line asserts the public builtin's result, so a dispatch that returns nil
# (or uses the wrong argument position) fails even when the helper functions
# themselves agree in the C VM.
ROUTE_PROGRAM = r'''
say "T1|" + str(trim("  a  ") == "a")
say "T2|" + str(trim("\t\r\n a b \n") == "a b")
say "T3|" + str(trim(" " + chr(11) + " a " + chr(12) + " ") == chr(11) + " a " + chr(12))
say "T4|" + str(trim(5) == "")
say "T5|" + str(trim(" a ", "XX") == "XX")
say "U1|" + str(upper("aZé") == "AZé")
say "U2|" + str(upper(nil) == "")
say "U3|" + str(upper("ab", "cd") == "CD")
say "L1|" + str(lower("AzÉ") == "azÉ")
say "L2|" + str(lower(12) == "")
say "L3|" + str(lower("AB", "CD") == "cd")
say "S1|" + str(startswith("abc", "ab") == true)
say "S2|" + str(startswith("abc", "abcd") == false)
say "S3|" + str(startswith(17, "") == true)
say "S4|" + str(startswith("abc", 17) == true)
say "S5|" + str(startswith("abc", "a", "bc") == false)
say "E1|" + str(endswith("abc", "bc") == true)
say "E2|" + str(endswith("abc", "abcd") == false)
say "E3|" + str(endswith(17, "") == true)
say "E4|" + str(endswith("abc", "b", "bc") == false)
say "I1|" + str(index("abcabc", "bc") == 1)
say "I2|" + str(index("abc", "z") == -1)
say "I3|" + str(index("abc", "") == 0)
say "I4|" + str(index("abc", 17) == 0)
say "I5|" + str(index("abc", "b", "c") == -1)
say "R1|" + str(replace("aaaa", "aa", "b") == "bb")
say "R2|" + str(replace("abc", "", "X") == "abc")
say "R3|" + str(replace("abc", "b", "") == "ac")
say "R4|" + str(replace("aba", "a", 7) == "b")
say "R5|" + str(replace("abc", "a", "X", "b") == "a")
say "B1|" + str(bool(nil) == false)
say "B2|" + str(bool(0) == false)
say "B3|" + str(bool(0.0) == false)
say "B4|" + str(bool("") == true)
say "B5|" + str(bool([]) == true)
say "B6|" + str(bool({}) == true)
say "B7|" + str(bool("false") == true)
say "B8|" + str(bool(1, 0) == false)
say "SS1|" + str(substr("abcdef", 2, 3) == "cde")
say "SS2|" + str(substr("abcdef", -2, 5) == "ef")
say "SS3|" + str(substr("abcdef", -99, 2) == "ab")
say "SS4|" + str(substr("abc", 99, 2) == "")
say "SS5|" + str(substr("abcdef", 2, 99) == "cdef")
say "SS6|" + str(substr("abcdef", 2, -1) == "")
say "SS7|" + str(substr(17, 1, 1) == "")
say "SS8|" + str(substr("XX", "abcdef", 1, 2) == "bc")
say "SS9|" + str(substr("aé", 1, 2) == "é")
say "SS10|" + str(substr("abcdefghij", 5, 2147483643) == "fghij")
say "CC1|" + str(chars("abc")[0] == "a")
say "CC2|" + str(chars("abc")[2] == "c")
say "CC3|" + str(len(chars("aé")) == 3)
say "CC4|" + str(len(chars(17)) == 0)
say "CC5|" + str(chars("a", "bc")[1] == "c")
say "CC6|" + str(len(chars("")) == 0)
say "SP1|" + str(len(split("a,b", ",")) == 2)
say "SP2|" + str(split("a,b", ",")[0] == "a")
say "SP3|" + str(split("a,b", ",")[1] == "b")
say "SP4|" + str(len(split("a,,b", ",")) == 3)
say "SP5|" + str(split("a,,b", ",")[1] == "")
say "SP6|" + str(len(split(",a", ",")) == 2)
say "SP7|" + str(len(split("a,", ",")) == 1)
say "SP8|" + str(len(split("", ",")) == 0)
say "SP9|" + str(split(" a ", "")[1] == "a")
say "SP10|" + str(len(split("a b", 17)) == 2)
say "SP11|" + str(len(split("XX", "a b", " ")) == 2)
say "SP12|" + str(len(split("aaa", "aa")) == 2)
say "SP13|" + str(split("aéa", "é")[1] == "a")
say "SP14|" + str(len(split(17, ",")) == 0)
a = [1, 2, 3]
say "PO1|" + str(pop(a) == 3)
say "PO2|" + str(len(a) == 2)
say "PO3|" + str(a[0] == 1)
say "PO4|" + str(pop([]) == nil)
say "PO5|" + str(pop(17) == nil)
b = [1, nil]
say "PO6|" + str(pop(b) == nil)
say "PO7|" + str(len(b) == 1)
c = [1, 2]
say "PO8|" + str(pop(c, [9, 8]) == 8)
say "PO9|" + str(len(c) == 2)
say "O1|" + str(ord("A") == 65)
say "O2|" + str(ord("") == 0)
say "O3|" + str(ord(17) == 0)
say "O4|" + str(ord("é") == 195)
say "O5|" + str(ord(17, "A") == 65)
say "O6|" + str(ord(chr(255)) == 255)
say "K1|" + str(keys({"a": 1, "b": 2})[0] == "a")
say "K2|" + str(len(keys({"a": 1, "b": 2})) == 2)
say "K3|" + str(len(keys({})) == 0)
say "K4|" + str(len(keys(17)) == 0)
say "K5|" + str(len(keys("ab")) == 0)
say "K6|" + str(keys(17, {"a": 1})[0] == "a")
say "H1|" + str(has({"a": 1}, "a") == true)
say "H2|" + str(has({"a": 1}, "b") == false)
say "H3|" + str(has({"a": nil}, "a") == true)
say "H4|" + str(has(17, "a") == false)
say "H5|" + str(has({"a": 1}, "b", "a") == false)
say "H6|" + str(has(17, {"a": 1}, "a") == true)
say "H7|" + str(has({1: "x"}, 1.0) == true)
say "L1|" + str(len(42) == 42)
say "L2|" + str(len(-7) == -7)
say "L3|" + str(len(3.9) == 3)
say "L4|" + str(len("aé") == 3)
say "L5|" + str(len([1, 2, 3]) == 3)
say "L6|" + str(len({"a": 1, "b": 2}) == 2)
say "L7|" + str(len(nil) == 0)
say "L8|" + str(len(true) == 0)
say "L9|" + str(len(1, 2, [3, 4]) == 2)
say "C1|" + str(count(42) == nil)
say "C2|" + str(count(3.9) == nil)
say "C3|" + str(count("aé") == 3)
say "C4|" + str(count([1, 2, 3]) == 3)
say "C5|" + str(count({"a": 1, "b": 2}) == 2)
say "C6|" + str(count(nil) == nil)
say "C7|" + str(count(1, [2, 3]) == 2)
say "S1|" + str(size(42) == 42)
say "S2|" + str(size(-7) == nil)
say "S3|" + str(size(3.9) == 3)
say "S4|" + str(size(-2.9) == nil)
say "S5|" + str(size("aé") == 3)
say "S6|" + str(size([1, 2, 3]) == 3)
say "S7|" + str(size({"a": 1, "b": 2}) == 2)
say "S8|" + str(size(nil) == nil)
say "S9|" + str(size(true) == nil)
say "S10|" + str(size(1, [2, 3]) == 2)
say "BA1|" + str(bit_and(12, 10) == 8)
say "BA2|" + str(bit_and(-1, 1234567890123456789) == 1234567890123456789)
say "BA3|" + str(bit_and(-9223372036854775807 - 1, 9223372036854775807) == 0)
say "BA4|" + str(bit_and(1, 5, 3) == 1)
say "BO1|" + str(bit_or(12, 10) == 14)
say "BO2|" + str(bit_or(-5, 3) == -5)
say "BO3|" + str(bit_or(1, 5, 3) == 7)
say "BX1|" + str(bit_xor(12, 10) == 6)
say "BX2|" + str(bit_xor(-1234567890123456789, 987654321098765432) == -2060056716230341997)
say "BX3|" + str(bit_xor(1, 5, 3) == 6)
say "BN1|" + str(bit_not(5) == -6)
say "BN2|" + str(bit_not(-5) == 4)
say "BN3|" + str(bit_not(-9223372036854775807 - 1) == 9223372036854775807)
say "BN4|" + str(bit_not(5, 3) == -4)
say "SL1|" + str(shl(1, 62) == 4611686018427387904)
say "SL2|" + str(shl(0, 1000) == 0)
say "SL3|" + str(shl(-1, 63) == (-9223372036854775807 - 1))
say "SL4|" + str(shl(1, 1, 2) == 4)
say "SR1|" + str(shr(-8, 1) == -4)
say "SR2|" + str(shr(-1, 100) == -1)
say "SR3|" + str(shr(1, 64) == 0)
say "SR4|" + str(shr(-1, 64) == -1)
say "SR5|" + str(shr(8, 1, 2) == 0)
say "SM1|" + str(sum([1, 2, 3]) == 6)
say "SM2|" + str(sum([]) == 0)
say "SM3|" + str(sum([1, 2.5]) == 3.5)
say "SM4|" + str(sum(5) == nil)
say "SM5|" + str(str(sum([1, 2, 3])) == "6")
say "SM6|" + str(str(sum([1, 2.5])) == "3.5")
r = ok(7)
say "OK1|" + str(r["ok"] == true) + "|" + str(r["value"] == 7) + "|" + str(is_ok(r))
say "OK2|" + str(ok(1, 2)["value"] == 2)
e = err("bad")
say "ER1|" + str(e["ok"] == false) + "|" + str(e["error"] == "bad") + "|" + str(is_ok(e))
say "ER2|" + str(err(1, 2)["error"] == 2)
say "IO1|" + str(is_ok(5) == false) + "|" + str(is_ok({"ok": false}) == false)
say "IO2|" + str(is_ok({"ok": true, "value": 1}) == true) + "|" + str(is_ok({"ok": 1}) == false) + "|" + str(is_ok({"value": 1}) == false)
say "IO3|" + str(is_ok(ok(7)) == true) + "|" + str(is_ok(ok(1), 2) == false) + "|" + str(is_ok(err("bad")) == false)
say "RV1|" + str(result_value(ok(7)) == 7)
say "RV2|" + str(result_value(err("bad")) == nil)
say "RV3|" + str(result_value(5) == nil)
say "RV4|" + str(result_value({"ok": true, "value": 9}) == 9)
say "RV5|" + str(result_value({"ok": 1, "value": 9}) == nil)
say "RV6|" + str(result_value({"value": 9}) == nil)
say "RV7|" + str(result_value({"ok": true}) == nil)
say "RV8|" + str(result_value(ok(1), ok(9)) == 9)
say "J1|" + str(join(["a", "b"]) == "ab")
say "J2|" + str(join(["a", "b"], "-") == "a-b")
say "J3|" + str(join([], "-") == "")
say "J4|" + str(join("abc", ",") == "")
say "J5|" + str(join([1, 2, 3], ",") == "1,2,3")
say "J6|" + str(join([nil, true, false], ";") == "nil;true;false")
say "J7|" + str(join([1.5, 0.1], ",") == "1.5,0.1")
say "J8|" + str(join([[1, 2], [3]], "/") == "[1, 2]/[3]")
say "J9|" + str(join([{"a": 1, "b": "x"}], ";") == "{a: 1, b: x}")
say "J10|" + str(join([0.0000005, 0.9999999], ",") == "0.000001,1")
say "J11|" + str(join([1, 2], 5) == "")
say "J12|" + str(join([1], "-", ["x", "y"], "--") == "x--y")
say "J13|" + str(len(join(["''' + "x" * 300 + '''"])) == 255)
say "J14|" + str(len(join(["''' + "x" * 300 + '''", "b"], ",")) == 257)
say "ST1|" + str(str(nil) == "nil")
say "ST2|" + str(str(true) == "true")
say "ST3|" + str(str(false) == "false")
say "ST4|" + str(str(0) == "0")
say "ST5|" + str(str(-42) == "-42")
say "ST6|" + str(str(0.1) == "0.10000000000000001")
say "ST7|" + str(str([0.1]) == "[0.1]")
say "ST8|" + str(str([0.3333333333333333]) == "[0.333333]")
say "ST9|" + str(str([1, 2]) == "[1, 2]")
say "ST10|" + str(str([[1], 2]) == "[[1], 2]")
say "ST11|" + str(str([[[1]]]) == "[[[]]]")
say "ST12|" + str(str({"a": [0.1, nil]}) == "{a: [0.1, nil]}")
say "ST13|" + str(str("abc") == "abc")
say "ST14|" + str(str(1, 2) == "2")
say "ST15|" + str(str([1, 2], 9) == "9")
say "ST16|" + str(len(str("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")) == 300)
say "ST17|" + str(len(str(["xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"])) == 257)
say "ST18|" + str(str(1.0) == "1")
say "ST19|" + str(str(0.0) == "0")
say "ST20|" + str(str({1: "a", 2: "b"}) == "{1: a, 2: b}")
say "LT1|" + str(len(list([1, 2])) == 2)
say "LT2|" + str(list([1, 2])[1] == 2)
say "LT3|" + str(len(list([])) == 0)
a = [1, 2]
b = list(a)
b[0] = 9
say "LT4|" + str(a[0] == 9)
say "LT5|" + str(list(5) == nil)
say "LT6|" + str(list("ab") == nil)
say "LT7|" + str(list({"a": 1}) == nil)
say "LT8|" + str(list(nil) == nil)
say "LT9|" + str(list([1, 2], 7) == nil)
say "LT10|" + str(list(7, [3, 4])[1] == 4)
pa = [1, 2]
pr = push(pa, 3)
say "P1|" + str(pr == 1 and pa[2] == 3)
pb = [4]
pr = push(9, pb, 7)
say "P2|" + str(pr == 1 and pb[1] == 7)
say "P3|" + str(push(5, 6) == 1)
say "P4|" + str(push("x", 1) == 1)
pnc = {"a": 1}
pnr = push(pnc, 5)
say "P5|" + str(pnr == 1 and pnc["a"] == 1)
say "RE1|" + str(result_error({"ok": false, "error": "bad"}) == "bad")
say "RE2|" + str(result_error({"ok": true, "value": 7}) == nil)
say "RE3|" + str(result_error(1, {"ok": false, "error": "top"}) == "top")
say "RE4|" + str(result_error(5) == nil)
say "RE5|" + str(result_error({"ok": 1, "error": "e"}) == "e")
say "RND1|" + str(round(1.2345, 2) == 1.23)
say "RND2|" + str(round(2.5, 0) == 3)
say "RND3|" + str(round(-2.5, 0) == -3)
say "RND4|" + str(str(round(-0.4, 0)) == "-0")
say "RND5|" + str(round(12345.0, -2) == 12300)
say "RND6|" + str(round(1.5, 2147483648.0) == 0)
say "RND7|" + str(round(9, 2.5, 0) == 3)
say "RND8|" + str(round("x", 2) == nil)
say "UO1|" + str(unwrap_or(ok(7), 9) == 7)
say "UO2|" + str(unwrap_or(err("bad"), 9) == 9)
say "UO3|" + str(unwrap_or(5, 9) == 9)
say "UO4|" + str(unwrap_or({"ok": true, "value": 8}, 9) == 8)
say "UO5|" + str(unwrap_or({"ok": false, "value": 8}, 9) == 9)
say "UO6|" + str(unwrap_or({"ok": 1, "value": 8}, 9) == 9)
say "UO7|" + str(unwrap_or({"ok": true}, 9) == nil)
say "UO8|" + str(unwrap_or({"ok": true, "value": nil}, 9) == nil)
say "UO9|" + str(unwrap_or(err("x"), nil) == nil)
say "UO10|" + str(unwrap_or(ok(1), 9, 11) == 11)
say "UO11|" + str(unwrap_or(99, ok(7), 9) == 7)
say "HA1|" + str(dict_has({"a": 1}, "a") == true)
say "HA2|" + str(dict_has({"a": 1}, "b") == false)
say "HA3|" + str(dict_has(5, "a") == false)
say "HA4|" + str(dict_has(nil, "a") == false)
say "HA5|" + str(dict_has({5: "v"}, 5.0) == true)
say "HA6|" + str(dict_has({5000000000: "v"}, 5000000000.0) == false)
say "HA7|" + str(dict_has({true: "v"}, 1) == false)
say "HA8|" + str(dict_has({true: "v"}, true) == true)
say "HA9|" + str(dict_has(5, {"a": 1}, "a") == true)
say "HA10|" + str(dict_has({"a": 1}, 5, "a") == false)
say "HA11|" + str(dict_has({"a": 1}, nil) == false)
say "HA12|" + str(dict_has({nil: 5}, nil) == true)
ka = [1]
kb = [1]
kd = {ka: "v"}
say "HA13|" + str(dict_has(kd, ka) == true)
say "HA14|" + str(dict_has(kd, kb) == false)
kx = {"k": 1}
ky = {"k": 1}
kdx = {kx: "v"}
say "HA15|" + str(dict_has(kdx, kx) == true)
say "HA16|" + str(dict_has(kdx, ky) == false)
ra = [1, 2, 3]
rr = remove(ra, 1)
say "RM1|" + str(rr == true and len(ra) == 2 and ra[0] == 1 and ra[1] == 3)
rs = ["a", "b", "c"]
rr = remove(rs, 0)
say "RM2|" + str(rr == true and str(rs) == "[b, c]")
rr = remove(rs, 2)
say "RM3|" + str(rr == false and len(rs) == 2)
rr = remove(rs, 1.0)
say "RM4|" + str(rr == false and len(rs) == 2)
rd = {"a": 1, "b": 2}
rr = remove(rd, "a")
say "RM5|" + str(rr == true and len(rd) == 1 and dict_has(rd, "a") == false and rd["b"] == 2)
rd = {5: "v"}
rr = remove(rd, 5.0)
say "RM6|" + str(rr == true and len(rd) == 0)
rd = {true: "v"}
rr = remove(rd, 1)
say "RM7|" + str(rr == false and len(rd) == 1)
rr = remove(rd, false)
say "RM8|" + str(rr == false and len(rd) == 1)
rd = {"a": 1}
rr = remove(rd, "x")
say "RM9|" + str(rr == false and len(rd) == 1)
say "RM10|" + str(remove(5, "a") == false)
ra = [1, 2, 3]
rr = remove(9, ra, 1)
say "RM11|" + str(rr == true and len(ra) == 2 and ra[1] == 3)
rd = {"a": 1}
rr = remove(rd, "a", 7)
say "RM12|" + str(rr == false and len(rd) == 1)
ka = [1]
kb = [1]
rd = {ka: "v"}
rr = remove(rd, kb)
say "RM13|" + str(rr == false and len(rd) == 1)
rr = remove(rd, ka)
say "RM14|" + str(rr == true and len(rd) == 0)
say "FMT1|" + str(fmt_int(0) == "0")
say "FMT2|" + str(fmt_int(42) == "42")
say "FMT3|" + str(fmt_int(-42) == "-42")
say "FMT4|" + str(fmt_int(9223372036854775807) == "9223372036854775807")
say "FMT5|" + str(fmt_int(-9223372036854775807 - 1) == "-9223372036854775808")
say "FMT6|" + str(fmt_int(1, 2) == "2")
say "FMT7|" + str(fmt_int("42") == nil)
say "FMT8|" + str(fmt_int(1.0) == nil)
tag grp a, b
say "TG1|" + str(tag_count("grp") == 2)
say "TG2|" + str(str(tagged("grp")) == "[a, b]")
say "TG3|" + str(tag_register("x", "m", "n") == 1)
say "TG4|" + str(tag_count("x") == 2)
say "TG5|" + str(str(tagged("x")) == "[m, n]")
say "TG6|" + str(tag_register("x", "z") == 1)
say "TG7|" + str(tag_count("x") == 2)
say "TG8|" + str(str(tagged("x")) == "[m, n]")
say "TG9|" + str(tag_count(5, "x") == 2)
say "TG10|" + str(tag_count("x", 5) == 0)
say "TG11|" + str(str(tagged("x", 5)) == "[]")
say "TG12|" + str(tag_register(5, "q") == 1)
say "TG13|" + str(tag_count("") == 1)
say "TG14|" + str(str(tagged("")) == "[q]")
say "TG15|" + str(tag_count("missing") == 0)
say "TG16|" + str(str(tagged("missing")) == "[]")
say "NZ|" + str(-0.0)
'''

ROUTE_EXPECTED = [
    "T1|true", "T2|true", "T3|true", "T4|true", "T5|true",
    "U1|true", "U2|true", "U3|true",
    "L1|true", "L2|true", "L3|true",
    "S1|true", "S2|true", "S3|true", "S4|true", "S5|true",
    "E1|true", "E2|true", "E3|true", "E4|true",
    "I1|true", "I2|true", "I3|true", "I4|true", "I5|true",
    "R1|true", "R2|true", "R3|true", "R4|true", "R5|true",
    "B1|true", "B2|true", "B3|true", "B4|true", "B5|true",
    "B6|true", "B7|true", "B8|true",
    "SS1|true", "SS2|true", "SS3|true", "SS4|true", "SS5|true",
    "SS6|true", "SS7|true", "SS8|true", "SS9|true", "SS10|true",
    "CC1|true", "CC2|true", "CC3|true", "CC4|true", "CC5|true", "CC6|true",
    "SP1|true", "SP2|true", "SP3|true", "SP4|true", "SP5|true",
    "SP6|true", "SP7|true", "SP8|true", "SP9|true", "SP10|true",
    "SP11|true", "SP12|true", "SP13|true", "SP14|true",
    "PO1|true", "PO2|true", "PO3|true", "PO4|true", "PO5|true",
    "PO6|true", "PO7|true", "PO8|true", "PO9|true",
    "O1|true", "O2|true", "O3|true", "O4|true", "O5|true", "O6|true",
    "K1|true", "K2|true", "K3|true", "K4|true", "K5|true", "K6|true",
    "H1|true", "H2|true", "H3|true", "H4|true", "H5|true", "H6|true",
    "H7|true",
    "L1|true", "L2|true", "L3|true", "L4|true", "L5|true", "L6|true",
    "L7|true", "L8|true", "L9|true",
    "C1|true", "C2|true", "C3|true", "C4|true", "C5|true", "C6|true", "C7|true",
    "S1|true", "S2|true", "S3|true", "S4|true", "S5|true", "S6|true", "S7|true",
    "S8|true", "S9|true", "S10|true",
    "BA1|true", "BA2|true", "BA3|true", "BA4|true",
    "BO1|true", "BO2|true", "BO3|true",
    "BX1|true", "BX2|true", "BX3|true",
    "BN1|true", "BN2|true", "BN3|true", "BN4|true",
    "SL1|true", "SL2|true", "SL3|true", "SL4|true",
    "SR1|true", "SR2|true", "SR3|true", "SR4|true", "SR5|true",
    "SM1|true", "SM2|true", "SM3|true", "SM4|true", "SM5|true", "SM6|true",
    "OK1|true|true|true", "OK2|true",
    "ER1|true|true|false", "ER2|true",
    "IO1|true|true", "IO2|true|true|true", "IO3|true|true|true",
    "RV1|true", "RV2|true", "RV3|true", "RV4|true",
    "RV5|true", "RV6|true", "RV7|true", "RV8|true",
    "J1|true", "J2|true", "J3|true", "J4|true", "J5|true",
    "J6|true", "J7|true", "J8|true", "J9|true", "J10|true",
    "J11|true", "J12|true", "J13|true", "J14|true",
    "ST1|true", "ST2|true", "ST3|true", "ST4|true", "ST5|true",
    "ST6|true", "ST7|true", "ST8|true", "ST9|true", "ST10|true",
    "ST11|true", "ST12|true", "ST13|true", "ST14|true", "ST15|true",
    "ST16|true", "ST17|true", "ST18|true", "ST19|true", "ST20|true",
    "LT1|true", "LT2|true", "LT3|true", "LT4|true", "LT5|true",
    "LT6|true", "LT7|true", "LT8|true", "LT9|true", "LT10|true",
    "P1|true", "P2|true", "P3|true", "P4|true", "P5|true",
    "RE1|true", "RE2|true", "RE3|true", "RE4|true", "RE5|true",
    "RND1|true", "RND2|true", "RND3|true", "RND4|true",
    "RND5|true", "RND6|true", "RND7|true", "RND8|true",
    "UO1|true", "UO2|true", "UO3|true", "UO4|true",
    "UO5|true", "UO6|true", "UO7|true", "UO8|true",
    "UO9|true", "UO10|true", "UO11|true",
    "HA1|true", "HA2|true", "HA3|true", "HA4|true",
    "HA5|true", "HA6|true", "HA7|true", "HA8|true",
    "HA9|true", "HA10|true", "HA11|true", "HA12|true",
    "HA13|true", "HA14|true", "HA15|true", "HA16|true",
    "RM1|true", "RM2|true", "RM3|true", "RM4|true",
    "RM5|true", "RM6|true", "RM7|true", "RM8|true",
    "RM9|true", "RM10|true", "RM11|true", "RM12|true",
    "RM13|true", "RM14|true",
    "FMT1|true", "FMT2|true", "FMT3|true", "FMT4|true",
    "FMT5|true", "FMT6|true", "FMT7|true", "FMT8|true",
    "TG1|true", "TG2|true", "TG3|true", "TG4|true",
    "TG5|true", "TG6|true", "TG7|true", "TG8|true",
    "TG9|true", "TG10|true", "TG11|true", "TG12|true",
    "TG13|true", "TG14|true", "TG15|true", "TG16|true",
    "NZ|-0",
]

# Minimal registered regression for the selfhost evaluator's float unary minus
# and for the to_str/say float formatting that must match C's vts_double.
NEGZERO_PROGRAM = r"""
say "NZ|" + str(-0.0)
say -0.0
say "S0|" + str(0.0)
say "F1|"
say 1.23456789
say "F2|"
say 1.5
"""
NEGZERO_EXPECTED = ["NZ|-0", "0", "S0|0", "F1|", "1.234568", "F2|", "1.5"]

# C-only public str/list coverage for values the selfhost target route cannot
# construct (set/range literals and functions).  Not a paired route: only the C
# front runs it, against the new script implementation of the same public names.
SET_ROUTE_PROGRAM = r"""
s = 1, 2, 3
say "SR1|" + str(str(s) == "set(3)")
say "SR2|" + str(str(N) == "set(N)")
say "SR3|" + str(str([Z[1~4]]) == "[set(Z interval)]")
say "SR4|" + str(str({"s": Z[1~4]}) == "{s: set(Z interval)}")
say "SR5|" + str(len(list(Z[1~4])) == 4)
say "SR6|" + str(list(Z[1~4])[3] == 4)
say "SR7|" + str(len(list(Z[5~4])) == 0)
say "SR8|" + str(list(Z) == nil)
say "SR9|" + str(str(Z[1~4]) == "set(Z interval)")
"""

SET_ROUTE_EXPECTED = [
    "SR1|true", "SR2|true", "SR3|true", "SR4|true", "SR5|true",
    "SR6|true", "SR7|true", "SR8|true", "SR9|true",
]

# The C frontend lexes `type` as a keyword and rejects `type(...)`, so the
# public call form can only be routed through the selfhost target.  The C side
# of the contract is pinned by TYPE_CASES against `.type`.
TYPE_ROUTE_PROGRAM = r"""
say "TY1|" + str(type(1) == "int")
say "TY2|" + str(type(nil) == nil)
say "TY3|" + str(type([1]) == "array")
say "TY4|" + str(type(1.5) == "float")
say "TY5|" + str(type("x") == "string")
say "TY6|" + str(type({"a": 1}) == "dict")
say "TY7|" + str(type(1, "x") == "string")
say "TY8|" + str(type(1, nil) == nil)
"""

TYPE_ROUTE_EXPECTED = [
    "TY1|true", "TY2|true", "TY3|true", "TY4|true",
    "TY5|true", "TY6|true", "TY7|true", "TY8|true",
]

# Module-load diagnostics printed by the engine before the program's own output.
# Windows prints two extra startup lines to stdout; keep the filter exact so a
# program's own output is never silently dropped.
BANNER = re.compile(
    r"^\[(mod|infiverse|verse_dist)"
    r"|^\[vm\] builtin '[^']*' is already registered; the first one stays$"
    r"|^\[build模组\] 已加载$"
)


def git_show(ref, path):
    out = subprocess.run(["git", "show", "%s:%s" % (ref, path)],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit("git show %s:%s failed: %s" % (ref, path, out.stderr.strip()))
    return out.stdout


def slice_func(src, name):
    """Return the whole `func name(...) { ... }` block, braces balanced."""
    m = re.search(r"^func %s\(.*?$" % re.escape(name), src, re.M)
    if not m:
        raise SystemExit("no `func %s(` in the source" % name)
    depth, j = 0, m.start()
    while j < len(src):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
        j += 1
    raise SystemExit("unbalanced braces in `func %s`" % name)


def rename(body, old, new):
    """Rename calls and the definition, but never inside a longer identifier."""
    return re.sub(r"(?<![A-Za-z0-9_])%s\(" % re.escape(old), new + "(", body)


def min_repair(body):
    """The smallest edit that makes the old script parse today: type(v) -> v.type."""
    return body.replace("type(v)", "v.type").replace("type(args[0])", "args[0].type")


def run_program(interp, text, workdir, entry=None, filename="probe.im"):
    path = os.path.join(workdir, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    cmd = [interp] + ([entry] if entry else []) + [path]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    blob = (out.stdout or "") + (out.stderr or "")
    lines = [l for l in blob.splitlines()
             if l.strip() and not BANNER.match(l) and not l.startswith("[stderr]")]
    return lines, out.returncode


def parse_errors(lines):
    return [l for l in lines if "Error:" in l or "[exception]" in l]


def stage_host_scripts(ref, dest):
    """Write the selfhost interpreter at `ref` under `dest` and return main.im."""
    for rel in ("selfhost/main.im", "selfhost/lexer.im", "selfhost/parser.im",
                "selfhost/eval.im"):
        target = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write(git_show(ref, rel))
    return os.path.join(dest, "selfhost", "main.im")


def string_matrix(trim_body, case_body, workdir, interp):
    """Compare the trim/upper/lower helpers with their C builtins."""
    cases = CASES + STRING_CASES
    vals = ", ".join(lit for _, lit in cases)
    labels = ", ".join('"%s"' % label for label, _ in cases)
    prog = trim_body + "\n" + case_body + """
vals = [{vals}]
labels = [{labels}]
i = 0
while i < len(vals) {{
    v = vals[i]
    c = trim(v)
    s = script_trim_impl(v)
    same = "NE"
    if c == s {{ same = "EQ" }}
    say "TRIM|" + labels[i] + "|" + str(len(c)) + "|" + str(len(s)) + "|" + same
    c2 = upper(v)
    s2 = script_case_impl(v, true)
    same2 = "NE"
    if c2 == s2 {{ same2 = "EQ" }}
    say "UPPER|" + labels[i] + "|" + str(len(c2)) + "|" + str(len(s2)) + "|" + same2
    c3 = lower(v)
    s3 = script_case_impl(v, false)
    same3 = "NE"
    if c3 == s3 {{ same3 = "EQ" }}
    say "LOWER|" + labels[i] + "|" + str(len(c3)) + "|" + str(len(s3)) + "|" + same3
    i = i + 1
}}
""".format(vals=vals, labels=labels)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"TRIM": {}, "UPPER": {}, "LOWER": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def string_op_matrix(startswith_body, endswith_body, index_body, replace_body,
                     workdir, interp):
    """Compare the string search/replace helpers with their C builtins."""
    s_vals = ", ".join(s for _, s, _ in BINARY_OP_CASES)
    p_vals = ", ".join(p for _, _, p in BINARY_OP_CASES)
    labels = ", ".join('"%s"' % label for label, _, _ in BINARY_OP_CASES)
    rs = ", ".join(s for _, s, _, _ in REPLACE_OP_CASES)
    ro = ", ".join(o for _, _, o, _ in REPLACE_OP_CASES)
    rn = ", ".join(n for _, _, _, n in REPLACE_OP_CASES)
    rlabels = ", ".join('"%s"' % label for label, _, _, _ in REPLACE_OP_CASES)
    prog = "\n".join((startswith_body, endswith_body, index_body, replace_body)) + """
ss = [{s_vals}]
ps = [{p_vals}]
labels = [{labels}]
i = 0
while i < len(labels) {{
    s = ss[i]
    p = ps[i]
    c = startswith(s, p)
    z = script_startswith_impl(s, p)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "STS|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    c = endswith(s, p)
    z = script_endswith_impl(s, p)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "ETS|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    c = index(s, p)
    z = script_index_impl(s, p)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "IDX|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
rs = [{rs}]
ro = [{ro}]
rn = [{rn}]
rlabels = [{rlabels}]
i = 0
while i < len(rlabels) {{
    c = replace(rs[i], ro[i], rn[i])
    z = script_replace_impl(rs[i], ro[i], rn[i])
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "REP|" + rlabels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
""".format(s_vals=s_vals, p_vals=p_vals, labels=labels,
           rs=rs, ro=ro, rn=rn, rlabels=rlabels)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"STS": {}, "ETS": {}, "IDX": {}, "REP": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def array_fn_matrix(substr_body, chars_body, index_body, split_body, pop_body,
                    workdir, interp):
    """Compare substr/chars/split/pop helpers with their C builtins."""
    sub_s = ", ".join(s for _, s, _, _ in SUBSTR_CASES)
    sub_st = ", ".join(st for _, _, st, _ in SUBSTR_CASES)
    sub_ln = ", ".join(ln for _, _, _, ln in SUBSTR_CASES)
    sub_labels = ", ".join('"%s"' % label for label, _, _, _ in SUBSTR_CASES)
    char_vals = ", ".join(v for _, v in CHARS_CASES)
    char_labels = ", ".join('"%s"' % label for label, _ in CHARS_CASES)
    split_s = ", ".join(s for _, s, _ in SPLIT_CASES)
    split_sep = ", ".join(sep for _, _, sep in SPLIT_CASES)
    split_labels = ", ".join('"%s"' % label for label, _, _ in SPLIT_CASES)
    prog = "\n".join((substr_body, chars_body, index_body, split_body, pop_body)) + """
ss = [{sub_s}]
starts = [{sub_st}]
lens = [{sub_ln}]
sub_labels = [{sub_labels}]
i = 0
while i < len(sub_labels) {{
    c = substr(ss[i], starts[i], lens[i])
    z = script_substr_impl(ss[i], starts[i], lens[i])
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "SUBSTR|" + sub_labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
cv = [{char_vals}]
clabels = [{char_labels}]
i = 0
while i < len(clabels) {{
    c = chars(cv[i])
    z = script_chars_impl(cv[i])
    same = "NE"
    if str(c) == str(z) {{ same = "EQ" }}
    say "CHARS|" + clabels[i] + "|" + str(len(c)) + "|" + str(len(z)) + "|" + same
    i = i + 1
}}
sv = [{split_s}]
seps = [{split_sep}]
slabels = [{split_labels}]
i = 0
while i < len(slabels) {{
    c = split(sv[i], seps[i])
    z = script_split_impl(sv[i], seps[i])
    same = "NE"
    if str(c) == str(z) {{ same = "EQ" }}
    say "SPLIT|" + slabels[i] + "|" + str(len(c)) + "|" + str(len(z)) + "|" + same
    i = i + 1
}}
""".format(sub_s=sub_s, sub_st=sub_st, sub_ln=sub_ln,
           sub_labels=sub_labels, char_vals=char_vals, char_labels=char_labels,
           split_s=split_s, split_sep=split_sep, split_labels=split_labels)
    for label, lit in POP_CASES:
        prog += """
a0 = {lit}
a1 = {lit}
c = pop(a0)
z = script_pop_impl(a1)
same = "NE"
if c.type == z.type and str(c) == str(z) and str(a0) == str(a1) {{ same = "EQ" }}
say "POP|{label}|" + str(c) + "|" + str(z) + "|" + same
""".format(lit=lit, label=label)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"SUBSTR": {}, "CHARS": {}, "SPLIT": {}, "POP": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def entity_matrix(get_body, set_body, workdir, interp):
    """Compare the script dict helpers with the C entity_get/entity_set builtins."""
    parts = [get_body, set_body]
    for label, d, key in ENTITY_GET_CASES:
        parts.append("""
d0 = {d}
c = entity_get(d0, {key})
s = script_entity_get_impl(d0, {key})
same = "NE"
if c == s {{ same = "EQ" }}
say "EGET|{label}|" + str(c) + "|" + str(s) + "|" + same
""".format(d=d, key=key, label=label))
    for label, d, key, value in ENTITY_SET_CASES:
        parts.append("""
d0 = {d}
d1 = {d}
c = entity_set(d0, {key}, {value})
s = script_entity_set_impl(d1, {key}, {value})
same = "NE"
if c == s and entity_get(d0, {key}) == entity_get(d1, {key}) {{ same = "EQ" }}
say "ESET|{label}|" + str(c) + "|" + str(s) + "|" + same
""".format(d=d, key=key, value=value, label=label))
    lines, rc = run_program(interp, "\n".join(parts), workdir)
    rows = {"EGET": {}, "ESET": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def collection_fn_matrix(len_body, count_body, size_body, collection_body, workdir, interp):
    """Compare len/count/size helpers with their C builtins."""
    cases = COLLECTION_CASES
    vals = ", ".join(expr for _, expr in cases)
    labels = ", ".join('"%s"' % label for label, _ in cases)
    prog = "\n".join((collection_body, len_body, count_body, size_body)) + """
set_small = 1, 2, 3
set_empty = Z[5~4]
set_interval = Z[1~4]
set_inf = Z
set_big = Z[1~10000001]
dict_removed = {{"a": 1, "b": 2}}
remove(dict_removed, "a")
vals = [{vals}]
labels = [{labels}]
i = 0
while i < len(labels) {{
    v = vals[i]
    c = len(v)
    z = script_len_impl(v)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "LEN|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    c = count(v)
    z = script_count_impl(v)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "COUNT|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    c = size(v)
    z = script_size_impl(v)
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "SIZE|" + labels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
""".format(vals=vals, labels=labels)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"LEN": {}, "COUNT": {}, "SIZE": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def sum_result_matrix(sum_body, ok_body, err_body, is_ok_body,
                      result_value_body, workdir, interp):
    """Compare sum/result helpers with their C builtins, including errors."""
    lines = []

    def emit(row, label, cfn, sfn, arg):
        lines.extend([
            "try {",
            "    c = %s(%s)" % (cfn, arg),
            '    cs = str(c) + ":" + c.type',
            "} catch (e) {",
            '    cs = "E:" + str(e)',
            "}",
            "try {",
            "    s = %s(%s)" % (sfn, arg),
            '    ss = str(s) + ":" + s.type',
            "} catch (e) {",
            '    ss = "E:" + str(e)',
            "}",
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "%s|%s|" + cs + "|" + ss + "|" + same' % (row, label),
        ])

    for label, expr in SUM_CASES:
        emit("SUM", label, "sum", "script_sum_impl", expr)
    for label, expr in OK_CASES:
        emit("OK", label, "ok", "script_ok_impl", expr)
    for label, expr in ERR_CASES:
        emit("ERR", label, "err", "script_err_impl", expr)
    for label, expr in IS_OK_CASES:
        emit("ISOK", label, "is_ok", "script_is_ok_impl", expr)
    for label, expr in RESULT_VALUE_CASES:
        emit("RV", label, "result_value", "script_result_value_impl", expr)

    prog = "\n".join(
        (sum_body, ok_body, err_body, is_ok_body, result_value_body)) + """
set_small = 1, 2, 3
set_empty = Z[5~4]
set_interval = Z[1~4]
set_float = 1.5, 2.5
set_inf = Z
""" + "\n".join(lines)
    got, rc = run_program(interp, prog, workdir)
    rows = {"SUM": {}, "OK": {}, "ERR": {}, "ISOK": {}, "RV": {}}
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def candidate_fn_matrix(push_body, round_body, result_error_body, type_body,
                        workdir, interp):
    """Compare push/round/result_error/type helpers with C builtins."""
    rows = {"PUSH": {}, "ROUND": {}, "RESERR": {}, "TYPE": {}}
    lines = []
    for label, init, cargs, sargs in PUSH_CASES:
        lines.extend([
            "ca = " + init,
            "sa = " + init,
            "try {",
            "    cr = push(%s)" % cargs,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_push_impl(%s)" % sargs,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type + "@" + str(ca) + ":" + ca.type',
            'ss = str(sr) + ":" + sr.type + "@" + str(sa) + ":" + sa.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "PUSH|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    for label, args in ROUND_CASES:
        lines.extend([
            "try {",
            "    cr = round(%s)" % args,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_round_impl(%s)" % args,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "ROUND|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    for label, expr in RESULT_ERROR_CASES:
        lines.extend([
            "try {",
            "    cr = result_error(%s)" % expr,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_result_error_impl(%s)" % expr,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "RESERR|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    for label, init in TYPE_CASES:
        lines.extend([
            init,
            "try {",
            "    cr = v.type",
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_type_impl(v)",
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "TYPE|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    prog = "\n".join((push_body, round_body, result_error_body, type_body)) + \
        "\n" + "\n".join(lines) + "\n"
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def unwrap_dict_matrix(unwrap_body, dict_body, workdir, interp):
    """Compare unwrap_or/dict_has helpers with the C builtins."""
    rows = {"UNWRAP": {}, "DICTHAS": {}}
    lines = []
    for label, args in UNWRAP_OR_CASES:
        lines.extend([
            "try {",
            "    cr = unwrap_or(%s)" % args,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_unwrap_or_args([%s])" % args,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "UNWRAP|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    for label, init, args in DICT_HAS_CASES:
        lines.extend(init.splitlines())
        lines.extend([
            "try {",
            "    cr = dict_has(%s)" % args,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_dict_has_args([%s])" % args,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "DICTHAS|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    prog = unwrap_body + "\n" + dict_body + "\n" + "\n".join(lines) + "\n"
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def join_fn_matrix(join_body, workdir, interp):
    """Compare the script join helper with C join on the same arguments."""
    rows = {}
    lines = []
    for label, args in JOIN_CASES:
        lines.extend([
            "c = join(%s)" % args,
            "s = script_join_impl([%s])" % args,
            'cs = str(c) + ":" + c.type',
            'ss = str(s) + ":" + s.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "JOIN|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    prog = join_body + """
set_small = 1, 2, 3
set_empty = Z[5~4]
set_interval = Z[1~4]
set_float = 1.5, 2.5
set_inf = Z
arr_set_interval = [Z[1~4]]
arr_set_mixed = [1, 2, Z[7~9]]
arr_set_name = [set_small]
arr_set_empty = [Z[5~4]]
arr_set_inf = [Z]
arr_set_float = [set_float]
""" + "\n".join(lines)
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] == "JOIN":
            rows[parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


_SET_TEST_INIT = """
f = () -> 42
set_small = 1, 2, 3
set_empty = Z[5~4]
set_interval = Z[1~4]
set_float = 1.5, 2.5
set_inf = Z
"""


def str_fn_matrix(str_impl_body, vts_body, workdir, interp):
    """Compare the script str helper with C str, including sets/functions."""
    rows = {}
    lines = []
    for label, expr in STR_CASES:
        lines.extend([
            "try {",
            "    c = str(%s)" % expr,
            "} catch (e) {",
            '    c = "E:" + str(e)',
            "}",
            "try {",
            "    s = script_str_impl(%s)" % expr,
            "} catch (e) {",
            '    s = "E:" + str(e)',
            "}",
            "cs = str(c)",
            "ss = str(s)",
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
        ])
        if label == "arr-many":
            # The expanded value is wider than the interpreter's 1 KiB say
            # line, so compare full strings first and print only their lengths.
            lines.append('say "STRFMT|%s|" + str(len(cs)) + "|" + str(len(ss)) + "|" + same' % label)
        else:
            lines.append('say "STRFMT|%s|" + cs + "|" + ss + "|" + same' % label)
    prog = str_impl_body + "\n" + vts_body + "\n" + _SET_TEST_INIT + "\n".join(lines)
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] == "STRFMT":
            rows[parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def list_fn_matrix(list_body, workdir, interp):
    """Compare the script list helper with C list, including finite sets."""
    rows = {}
    lines = []
    for label, expr in LIST_CASES:
        lines.extend([
            "try {",
            "    c = list(%s)" % expr,
            "} catch (e) {",
            '    c = "E:" + str(e)',
            "}",
            "try {",
            "    s = script_list_impl(%s)" % expr,
            "} catch (e) {",
            '    s = "E:" + str(e)',
            "}",
            "cs = str(c)",
            "ss = str(s)",
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "LIST|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    prog = list_body + "\n" + _SET_TEST_INIT + "\n".join(lines)
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] == "LIST":
            rows[parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def remove_matrix(remove_body, workdir, interp):
    """Compare the script remove helper with C remove, including mutation."""
    rows = {}
    lines = []
    for label, setup, cargs, sargs in REMOVE_CASES:
        lines.extend([
            setup,
            "try {",
            "    cr = remove(%s)" % cargs,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_remove_args([%s])" % sargs,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type + "@" + str(ca)',
            'ss = str(sr) + ":" + sr.type + "@" + str(sa)',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "REMOVE|%s|" + cs + "|" + ss + "|" + same' % label,
        ])
    prog = remove_body + "\n" + "\n".join(lines) + "\n"
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] == "REMOVE":
            rows[parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def fmt_tag_matrix(fmt_body, tag_body, workdir, interp):
    """Compare fmt_int/tag_* helpers with their C builtins.

    The tag tables are process-global in C and `_tag_state` is global in the
    script, so every registration/query is mirrored in the same order.  The
    sequence covers duplicates, non-string arguments, 63-byte truncation,
    64-tag/256-item caps and first-match lookup.
    """
    rows = {"FMTINT": {}, "TAG": {}}
    lines = []
    for label, expr in FMT_INT_CASES:
        lines.extend([
            "try {",
            "    cr = fmt_int(%s)" % expr,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = script_fmt_int_args([%s])" % expr,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "FMTINT|%s|" + cs + "|" + ss + "|" + same' % label,
        ])

    def emit_tag(label, cexpr, sexpr):
        lines.extend([
            "try {",
            "    cr = %s" % cexpr,
            "} catch (e) {",
            '    cr = "E:" + str(e)',
            "}",
            "try {",
            "    sr = %s" % sexpr,
            "} catch (e) {",
            '    sr = "E:" + str(e)',
            "}",
            'cs = str(cr) + ":" + cr.type',
            'ss = str(sr) + ":" + sr.type',
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "TAG|%s|" + cs + "|" + ss + "|" + same' % label,
        ])

    def q(fn, args):
        return ('%s(%s)' % (fn, args), 'script_%s_impl([%s])' % (fn, args))

    steps = [
        ("count-missing",) + q("tag_count", '"missing"'),
        ("tagged-missing",) + q("tagged", '"missing"'),
        ("register-0", 'tag_register()', 'script_tag_register_impl([])'),
        ("register-1",) + q("tag_register", '"g", "a", "b"'),
        ("count-1",) + q("tag_count", '"g"'),
        ("tagged-1",) + q("tagged", '"g"'),
        ("register-2",) + q("tag_register", '"g", "c"'),
        ("count-2",) + q("tag_count", '"g"'),
        ("tagged-2",) + q("tagged", '"g"'),
        ("register-empty",) + q("tag_register", '"e"'),
        ("count-empty",) + q("tag_count", '"e"'),
        ("tagged-empty",) + q("tagged", '"e"'),
        ("register-nonstring",) + q(
            "tag_register", '"ns", 5, "x", nil, true, ["a"]'),
        ("count-nonstring",) + q("tag_count", '"ns"'),
        ("tagged-nonstring",) + q("tagged", '"ns"'),
        ("register-empty-name",) + q("tag_register", '5, "q"'),
        ("count-empty-name",) + q("tag_count", '""'),
        ("tagged-empty-name",) + q("tagged", '""'),
        ("extra-count-left",) + q("tag_count", '5, "g"'),
        ("extra-count-right",) + q("tag_count", '"g", 5'),
        ("extra-tagged-left",) + q("tagged", '5, "g"'),
        ("extra-tagged-right",) + q("tagged", '"g", 5'),
    ]
    longname = "L" * 80
    longitem = "I" * 80
    truncname = longname[:63]
    truncitem = longitem[:63]
    steps.extend([
        ("register-long",) + q(
            "tag_register", '"%s", "%s"' % (longname, longitem)),
        ("tagged-long-full",) + q("tagged", '"%s"' % longname),
        ("tagged-long-trunc",) + q("tagged", '"%s"' % truncname),
        ("count-long-trunc",) + q("tag_count", '"%s"' % truncname),
    ])
    for i in range(60):
        steps.append(("register-cap-%d" % i,) + q(
            "tag_register", '"c%d", "v%d"' % (i, i)))
    for name in ("c0", "c57", "c58", "c59"):
        steps.append(("count-%s" % name,) + q("tag_count", '"%s"' % name))
        steps.append(("tagged-%s" % name,) + q("tagged", '"%s"' % name))
    bigitems = ", ".join('"i%d"' % i for i in range(257))
    steps.extend([
        ("register-big",) + q("tag_register", '"big", ' + bigitems),
        ("count-big",) + q("tag_count", '"big"'),
        ("len-big", 'len(tagged("big"))', 'len(script_tagged_impl(["big"]))'),
        ("last-big", 'tagged("big")[255]', 'script_tagged_impl(["big"])[255]'),
    ])
    for label, cexpr, sexpr in steps:
        emit_tag(label, cexpr, sexpr)

    prog = "\n".join([
        "_tag_state = []",
        fmt_body,
        tag_body,
        "\n".join(lines),
    ]) + "\n"
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def bitwise_fn_matrix(shared_body, and_body, or_body, xor_body, not_body,
                      shl_body, shr_body, workdir, interp):
    """Compare the bitwise script helpers with their C builtins, including
    error-message and overflow boundaries."""
    rows = {"BITAND": {}, "BITOR": {}, "BITXOR": {}, "BITNOT": {}, "SHL": {}, "SHR": {}}
    lines = []
    def out(row, label, cfn, sfn, args):
        lines.extend([
            "try {",
            "    c = %s(%s)" % (cfn, args),
            "    cs = str(c)",
            "} catch (e) {",
            '    cs = "E:" + str(e)',
            "}",
            "try {",
            "    s = %s(%s)" % (sfn, args),
            "    ss = str(s)",
            "} catch (e) {",
            '    ss = "E:" + str(e)',
            "}",
            'same = "NE"',
            'if cs == ss { same = "EQ" }',
            'say "%s|%s|" + cs + "|" + ss + "|" + same' % (row, label),
        ])
    for label, a, b in BIT_BINARY_CASES:
        args = "%s, %s" % (a, b)
        out("BITAND", label, "bit_and", "script_bit_and_impl", args)
        out("BITOR", label, "bit_or", "script_bit_or_impl", args)
        out("BITXOR", label, "bit_xor", "script_bit_xor_impl", args)
    for row, label, cfn, sfn, a, b in [
        ("BITAND", "err-and-float", "bit_and", "script_bit_and_impl", "1.5", "2"),
        ("BITAND", "err-and-str", "bit_and", "script_bit_and_impl", '"x"', "2"),
        ("BITAND", "err-and-nil", "bit_and", "script_bit_and_impl", "1", "nil"),
        ("BITOR", "err-or-float", "bit_or", "script_bit_or_impl", "1.5", "2"),
        ("BITOR", "err-or-str", "bit_or", "script_bit_or_impl", '"x"', "2"),
        ("BITXOR", "err-xor-float", "bit_xor", "script_bit_xor_impl", "1.5", "2"),
        ("BITXOR", "err-xor-nil", "bit_xor", "script_bit_xor_impl", "1", "nil"),
    ]:
        out(row, label, cfn, sfn, "%s, %s" % (a, b))
    for label, a in BIT_NOT_CASES:
        out("BITNOT", label, "bit_not", "script_bit_not_impl", a)
    out("BITNOT", "err-not-str", "bit_not", "script_bit_not_impl", '"x"')
    out("BITNOT", "err-not-nil", "bit_not", "script_bit_not_impl", "nil")
    for label, a, n in BIT_SHIFT_CASES:
        args = "%s, %s" % (a, n)
        out("SHL", label, "shl", "script_shl_impl", args)
        out("SHR", label, "shr", "script_shr_impl", args)
    for row, label, cfn, sfn, a, n in [
        ("SHL", "err-shl-neg", "shl", "script_shl_impl", "1", "-1"),
        ("SHL", "err-shl-float-a", "shl", "script_shl_impl", "1.5", "2"),
        ("SHL", "err-shl-float-n", "shl", "script_shl_impl", "1", "2.0"),
        ("SHL", "err-shl-str", "shl", "script_shl_impl", '"x"', "2"),
        ("SHL", "err-shl-over64", "shl", "script_shl_impl", "1", "65"),
        ("SHR", "err-shr-neg", "shr", "script_shr_impl", "1", "-1"),
        ("SHR", "err-shr-float-a", "shr", "script_shr_impl", "1.5", "2"),
        ("SHR", "err-shr-nil", "shr", "script_shr_impl", "1", "nil"),
    ]:
        out(row, label, cfn, sfn, "%s, %s" % (a, n))
    prog = "\n".join([shared_body, and_body, or_body, xor_body, not_body,
                      shl_body, shr_body] + lines)
    got, rc = run_program(interp, prog, workdir)
    for line in got:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(got)


def misc_fn_matrix(ord_body, keys_body, has_body, chr_body, workdir, interp):
    """Compare ord/keys/has/chr helpers with their C builtins."""
    ord_vals = ", ".join(v for _, v in ORD_CASES)
    ord_labels = ", ".join('"%s"' % label for label, _ in ORD_CASES)
    key_vals = ", ".join(v for _, v in KEYS_CASES)
    key_labels = ", ".join('"%s"' % label for label, _ in KEYS_CASES)
    has_dicts = ", ".join(d for _, d, _ in HAS_CASES)
    has_keys = ", ".join(k for _, _, k in HAS_CASES)
    has_labels = ", ".join('"%s"' % label for label, _, _ in HAS_CASES)
    chr_vals = ", ".join(v for _, v in CHR_CASES)
    chr_labels = ", ".join('"%s"' % label for label, _ in CHR_CASES)
    prog = "\n".join((ord_body, keys_body, has_body, chr_body)) + """
ov = [{ord_vals}]
olabels = [{ord_labels}]
i = 0
while i < len(olabels) {{
    c = ord(ov[i])
    z = script_ord_impl(ov[i])
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "ORD|" + olabels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
kv = [{key_vals}]
klabels = [{key_labels}]
i = 0
while i < len(klabels) {{
    c = keys(kv[i])
    z = script_keys_impl(kv[i])
    same = "NE"
    if str(c) == str(z) {{ same = "EQ" }}
    say "KEYS|" + klabels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
hd = [{has_dicts}]
hk = [{has_keys}]
hlabels = [{has_labels}]
i = 0
while i < len(hlabels) {{
    c = has(hd[i], hk[i])
    z = script_has_impl(hd[i], hk[i])
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "HAS|" + hlabels[i] + "|" + str(c) + "|" + str(z) + "|" + same
    i = i + 1
}}
cv = [{chr_vals}]
clabels = [{chr_labels}]
i = 0
while i < len(clabels) {{
    c = chr(cv[i])
    z = script_chr_impl(cv[i])
    same = "NE"
    if c == z {{ same = "EQ" }}
    say "CHR|" + clabels[i] + "|" + str(len(c)) + "|" + str(ord(c)) + "|" + same
    i = i + 1
}}
""".format(ord_vals=ord_vals, ord_labels=ord_labels,
           key_vals=key_vals, key_labels=key_labels,
           has_dicts=has_dicts, has_keys=has_keys, has_labels=has_labels,
           chr_vals=chr_vals, chr_labels=chr_labels)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"ORD": {}, "KEYS": {}, "HAS": {}, "CHR": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def matrix(fns_text, workdir, interp):
    """Run the value matrix; return per-name dict of label -> (c_side, s_side, eq)."""
    vals = ", ".join(lit for _, lit in CASES)
    labels = ", ".join('"%s"' % label for label, _ in CASES)
    prog = fns_text + """
vals = [{vals}]
labels = [{labels}]
i = 0
while i < len(vals) {{
    v = vals[i]
    c = str(v)
    s = script_to_str(v)
    same = "EQ"
    if c != s {{ same = "NE" }}
    say "STR|" + labels[i] + "|" + c + "|" + s + "|" + same
    c2 = bool(v)
    s2 = script_truthy(v)
    same2 = "EQ"
    if c2 != s2 {{ same2 = "NE" }}
    say "BOOL|" + labels[i] + "|" + str(c2) + "|" + str(s2) + "|" + same2
    i = i + 1
}}
""".format(vals=vals, labels=labels)
    lines, rc = run_program(interp, prog, workdir)
    rows = {"STR": {}, "BOOL": {}}
    for line in lines:
        parts = line.split("|")
        if len(parts) == 5 and parts[0] in rows:
            rows[parts[0]][parts[1]] = (parts[2], parts[3], parts[4])
    return rows, rc, parse_errors(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", default="HEAD", help="tree to read the scripts from (default HEAD)")
    ap.add_argument("--interp", default=os.path.join("build", "inimerse"),
                    help="interpreter binary (default build/inimerse)")
    ap.add_argument("--negzero-selftest", action="store_true",
                    help="run the tiny C-vs-selfhost negative-zero route and exit")
    args = ap.parse_args()

    if not os.path.exists(args.interp):
        raise SystemExit("no interpreter at %s -- build it first (tools/gate.sh does)" % args.interp)

    if args.negzero_selftest:
        main_path = os.path.abspath(os.path.join("selfhost", "main.im"))
        with tempfile.TemporaryDirectory(prefix="negzero_") as tmp:
            c_lines, c_rc = run_program(
                args.interp, NEGZERO_PROGRAM, tmp, filename="negzero_c.im")
            s_lines, s_rc = run_program(
                args.interp, NEGZERO_PROGRAM, tmp, entry=main_path,
                filename="negzero_s.im")
        c_ok = c_rc == 0 and c_lines == NEGZERO_EXPECTED
        s_ok = s_rc == 0 and s_lines == NEGZERO_EXPECTED
        print("NEGZERO|C=%s|SH=%s|verdict=%s"
              % ("ok" if c_ok else "FAIL", "ok" if s_ok else "FAIL",
                 "PASS" if c_ok and s_ok else "FAIL"))
        if not (c_ok and s_ok):
            print("  C  rc=%s lines=%r expected=%r" % (c_rc, c_lines, NEGZERO_EXPECTED))
            print("  SH rc=%s lines=%r expected=%r" % (s_rc, s_lines, NEGZERO_EXPECTED))
        raise SystemExit(0 if c_ok and s_ok else 1)

    eval_src = git_show(args.ref, "selfhost/eval.im")

    truthy = slice_func(eval_src, "truthy")
    to_str = slice_func(eval_src, "to_str")
    trim_body = rename(slice_func(eval_src, "dec_trim_impl"),
                       "dec_trim_impl", "script_trim_impl")
    case_body = rename(slice_func(eval_src, "dec_case_impl"),
                       "dec_case_impl", "script_case_impl")
    startswith_body = rename(slice_func(eval_src, "dec_startswith_impl"),
                             "dec_startswith_impl", "script_startswith_impl")
    endswith_body = rename(slice_func(eval_src, "dec_endswith_impl"),
                           "dec_endswith_impl", "script_endswith_impl")
    index_body = rename(slice_func(eval_src, "dec_index_impl"),
                        "dec_index_impl", "script_index_impl")
    replace_body = rename(slice_func(eval_src, "dec_replace_impl"),
                          "dec_replace_impl", "script_replace_impl")
    entity_get_body = rename(slice_func(eval_src, "dec_entity_get_impl"),
                             "dec_entity_get_impl", "script_entity_get_impl")
    entity_set_body = rename(slice_func(eval_src, "dec_entity_set_impl"),
                             "dec_entity_set_impl", "script_entity_set_impl")
    substr_body = rename(slice_func(eval_src, "dec_substr_impl"),
                         "dec_substr_impl", "script_substr_impl")
    chars_body = rename(slice_func(eval_src, "dec_chars_impl"),
                        "dec_chars_impl", "script_chars_impl")
    split_body = rename(
        rename(slice_func(eval_src, "dec_split_impl"),
               "dec_split_impl", "script_split_impl"),
        "dec_index_impl", "script_index_impl")
    pop_body = rename(slice_func(eval_src, "dec_pop_impl"),
                      "dec_pop_impl", "script_pop_impl")
    ord_body = rename(slice_func(eval_src, "dec_ord_impl"),
                      "dec_ord_impl", "script_ord_impl")
    chr_body = rename(slice_func(eval_src, "dec_chr_impl"),
                      "dec_chr_impl", "script_chr_impl")
    keys_body = rename(slice_func(eval_src, "dec_keys_impl"),
                       "dec_keys_impl", "script_keys_impl")
    has_body = rename(slice_func(eval_src, "dec_has_impl"),
                      "dec_has_impl", "script_has_impl")
    collection_body = rename(slice_func(eval_src, "dec_collection_len_impl"),
                             "dec_collection_len_impl", "script_collection_len_impl")
    bit_shared = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_bit32", "dec_bit_split", "dec_bit_combine", "dec_bit_binary_impl"))
    bit_and_body = rename(slice_func(eval_src, "dec_bit_and_impl"),
                          "dec_bit_and_impl", "script_bit_and_impl")
    bit_or_body = rename(slice_func(eval_src, "dec_bit_or_impl"),
                         "dec_bit_or_impl", "script_bit_or_impl")
    bit_xor_body = rename(slice_func(eval_src, "dec_bit_xor_impl"),
                          "dec_bit_xor_impl", "script_bit_xor_impl")
    bit_not_body = rename(slice_func(eval_src, "dec_bit_not_impl"),
                          "dec_bit_not_impl", "script_bit_not_impl")
    shl_body = rename(slice_func(eval_src, "dec_shl_impl"),
                      "dec_shl_impl", "script_shl_impl")
    shr_body = rename(slice_func(eval_src, "dec_shr_impl"),
                      "dec_shr_impl", "script_shr_impl")
    len_body = rename(slice_func(eval_src, "dec_len_impl"),
                      "dec_len_impl", "script_len_impl")
    len_body = rename(len_body, "dec_collection_len_impl", "script_collection_len_impl")
    count_body = rename(slice_func(eval_src, "dec_count_impl"),
                        "dec_count_impl", "script_count_impl")
    count_body = rename(count_body, "dec_collection_len_impl", "script_collection_len_impl")
    size_body = rename(slice_func(eval_src, "dec_size_impl"),
                       "dec_size_impl", "script_size_impl")
    size_body = rename(size_body, "dec_collection_len_impl", "script_collection_len_impl")
    sum_body = rename(slice_func(eval_src, "dec_sum_impl"),
                      "dec_sum_impl", "script_sum_impl")
    ok_body = rename(slice_func(eval_src, "dec_ok_impl"),
                     "dec_ok_impl", "script_ok_impl")
    err_body = rename(slice_func(eval_src, "dec_err_impl"),
                      "dec_err_impl", "script_err_impl")
    is_ok_body = rename(slice_func(eval_src, "dec_is_ok_impl"),
                        "dec_is_ok_impl", "script_is_ok_impl")
    result_value_body = rename(slice_func(eval_src, "dec_result_value_impl"),
                               "dec_result_value_impl", "script_result_value_impl")
    result_error_body = rename(slice_func(eval_src, "dec_result_error_impl"),
                               "dec_result_error_impl", "script_result_error_impl")
    push_body = rename(slice_func(eval_src, "dec_push_impl"),
                       "dec_push_impl", "script_push_impl")
    round_body = "\n".join(
        slice_func(eval_src, n) for n in ("dec_round_y_impl", "dec_round_impl"))
    round_body = rename(round_body, "dec_round_impl", "script_round_impl")
    round_body = rename(round_body, "dec_round_y_impl", "script_round_y_impl")
    type_body = rename(slice_func(eval_src, "dec_type_impl"),
                       "dec_type_impl", "script_type_impl")
    join_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_join_float_impl", "dec_join_vts_impl",
         "dec_join_array_impl", "dec_join_impl"))
    for old in ("dec_join_float_impl", "dec_join_vts_impl",
                "dec_join_array_impl", "dec_join_impl"):
        join_body = rename(join_body, old, "script_" + old[4:])
    str_vts_body = rename(slice_func(eval_src, "dec_vts_impl"),
                          "dec_vts_impl", "script_vts_impl")
    str_impl_body = rename(slice_func(eval_src, "dec_str_impl"),
                           "dec_str_impl", "script_str_impl")
    str_impl_body = rename(str_impl_body, "dec_vts_impl", "script_vts_impl")
    list_body = rename(slice_func(eval_src, "dec_list_impl"),
                       "dec_list_impl", "script_list_impl")
    unwrap_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_unwrap_or_impl", "dec_unwrap_or_args"))
    unwrap_body = unwrap_body.replace("dec_", "script_")
    dict_has_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_dict_has_impl", "dec_dict_has_args",
         "dec_dict_key_match_impl", "dec_dict_hash_impl",
         "dec_dict_int_hash_impl", "dec_dict_mul32_impl",
         "dec_keys_impl", "dec_bit_and_impl", "dec_bit_xor_impl",
         "dec_shr_impl", "dec_ord_impl", "dec_chars_impl",
         "dec_bit32", "dec_bit_split", "dec_bit_combine",
         "dec_bit_binary_impl"))
    dict_has_body = dict_has_body.replace("dec_", "script_")
    remove_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_remove_impl", "dec_remove_args"))
    remove_body = remove_body.replace("dec_remove_impl", "script_remove_impl")
    remove_body = remove_body.replace("dec_remove_args", "script_remove_args")
    fmt_int_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_fmt_int_impl", "dec_fmt_int_args"))
    fmt_int_body = fmt_int_body.replace("dec_", "script_")
    tag_body = "\n".join(
        slice_func(eval_src, n) for n in
        ("dec_tag_arg_str", "dec_tag_trunc_impl", "dec_tag_find_impl",
         "dec_tag_register_impl", "dec_tagged_impl", "dec_tag_count_impl"))
    tag_body = tag_body.replace("dec_", "script_")

    with tempfile.TemporaryDirectory() as tmp:
        # 1) as written -- does the engine load it at all?
        as_written = rename(rename(truthy, "truthy", "script_truthy"), "to_str", "script_to_str") \
            + "\n" + rename(rename(to_str, "to_str", "script_to_str"), "truthy", "script_truthy") \
            + '\nsay "loaded" + str(script_to_str(1))\n'
        w_lines, w_rc = run_program(args.interp, as_written, tmp)
        loadable = not parse_errors(w_lines)

        # 2) after the smallest syntax repair
        repaired = rename(rename(min_repair(truthy), "truthy", "script_truthy"), "to_str", "script_to_str") \
            + "\n" + rename(rename(min_repair(to_str), "to_str", "script_to_str"), "truthy", "script_truthy")
        rows, rc, err = matrix(repaired + "\n", tmp, args.interp)

        # 3) trim/upper/lower: script helper vs the C builtin, same VM
        srows, src, serr = string_matrix(trim_body, case_body, tmp, args.interp)

        # 3b) startswith/endswith/index/replace: helper vs C builtin, same VM
        orows, orc, oerr = string_op_matrix(
            startswith_body, endswith_body, index_body, replace_body,
            tmp, args.interp)

        # 3b2) substr/chars/split/pop: helper vs C builtin, same VM
        arows, arc, aerr = array_fn_matrix(
            substr_body, chars_body, index_body, split_body, pop_body,
            tmp, args.interp)

        # 3b3) ord/keys/has: helper vs C builtin, same VM
        mrows, mrc, merr = misc_fn_matrix(
            ord_body, keys_body, has_body, chr_body, tmp, args.interp)

        # 3b4) len/count/size: helper vs C builtin, same VM
        crows, crc, cerr = collection_fn_matrix(
            len_body, count_body, size_body, collection_body, tmp, args.interp)

        # 3b5) bitwise: helper vs C builtin, same VM, including error text
        brows, brc, berr = bitwise_fn_matrix(
            bit_shared, bit_and_body, bit_or_body, bit_xor_body,
            bit_not_body, shl_body, shr_body, tmp, args.interp)

        # 3b6) sum/result constructors: helper vs C builtin, same VM
        slrows, slrc, slerr = sum_result_matrix(
            sum_body, ok_body, err_body, is_ok_body, result_value_body,
            tmp, args.interp)

        # 3b6b) push/round/result_error/type: helper vs C builtin, same VM
        candrows, candrc, canderr = candidate_fn_matrix(
            push_body, round_body, result_error_body, type_body,
            tmp, args.interp)

        # 3b6c) unwrap_or/dict_has: helper vs C builtin, same VM
        uwrows, uwrc, uwerr = unwrap_dict_matrix(
            unwrap_body, dict_has_body, tmp, args.interp)

        # 3b6d) remove: helper vs C builtin, same VM, including mutation
        rmrow, rmrc, rmerr = remove_matrix(remove_body, tmp, args.interp)

        # 3b6e) fmt_int and tag_*: helper vs C builtin, same VM
        ftrows, ftrc, fterr = fmt_tag_matrix(
            fmt_int_body, tag_body, tmp, args.interp)

        # 3b7) join: helper vs C builtin, same VM
        jrows, jrc, jerr = join_fn_matrix(join_body, tmp, args.interp)

        # 3b8) str/list: helper vs C builtin, same VM (sets/functions included)
        strrows, strrc, strerr = str_fn_matrix(
            str_impl_body, str_vts_body, tmp, args.interp)
        listrows, listrc, listerr = list_fn_matrix(
            list_body, tmp, args.interp)

        # 3b9) C-only public str/list on set/range values: the selfhost target
        # route cannot construct these values, so this pins the C-front route.
        set_route, set_route_rc = run_program(
            args.interp, SET_ROUTE_PROGRAM, tmp, filename="set_route_probe.im")
        set_route_ok = (set_route_rc == 0
                        and set_route == SET_ROUTE_EXPECTED)

        # 3c) entity_get/entity_set dict path: helper vs C builtin, same VM
        erows, erc, eerr = entity_matrix(
            entity_get_body, entity_set_body, tmp, args.interp)

        # 4) the same public names through both fronts: C vs selfhost eval
        main_path = stage_host_scripts(args.ref, tmp)
        c_route, c_route_rc = run_program(
            args.interp, ROUTE_PROGRAM, tmp, filename="route_probe.im")
        s_route, s_route_rc = run_program(
            args.interp, ROUTE_PROGRAM, tmp, entry=main_path,
            filename="route_probe.im")
        route_ok = (c_route_rc == 0 and s_route_rc == 0
                    and c_route == ROUTE_EXPECTED and s_route == ROUTE_EXPECTED)

        # 4a) type uses a keyword on the C front, so only the selfhost target
        # can route the public call form `type(...)`.
        type_route, type_route_rc = run_program(
            args.interp, TYPE_ROUTE_PROGRAM, tmp, entry=main_path,
            filename="type_route_probe.im")
        type_route_ok = (type_route_rc == 0
                         and type_route == TYPE_ROUTE_EXPECTED)

        # 4b) entity_get/entity_set through both fronts on dicts and invalid
        # values, using the real builtin names
        ent_route_c, ent_route_c_rc = run_program(
            args.interp, ENTITY_ROUTE_PROGRAM, tmp, filename="entity_route_probe.im")
        ent_route_s, ent_route_s_rc = run_program(
            args.interp, ENTITY_ROUTE_PROGRAM, tmp, entry=main_path,
            filename="entity_route_probe.im")
        ent_route_ok = (ent_route_c_rc == 0 and ent_route_s_rc == 0
                        and ent_route_c == ENTITY_ROUTE_EXPECTED
                        and ent_route_s == ENTITY_ROUTE_EXPECTED)

        # 5) native handles: direct C builtin vs selfhost call_builtin dispatch
        ent_native, ent_native_rc = run_program(
            args.interp, ENTITY_NATIVE_PROGRAM, tmp, filename="entity_native_probe.im")
        ent_native_ok = ent_native_rc == 0 and ent_native == ENTITY_NATIVE_EXPECTED

    print("dec-paired: ref=%s interp=%s" % (args.ref, args.interp))
    print("")
    print("as written (selfhost/eval.im)          : %s"
          % ("loads" if loadable else "NOT LOADABLE -- " + (parse_errors(w_lines) or ["?"])[0]))
    if not loadable:
        print("  repro that does not need this script: say type(1)")

    verdicts = {}
    for kind in ("STR", "BOOL"):
        cells = rows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] == "NE"]
        eq = len(cells) - len(differ)
        verdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("after the smallest repair  %-4s       : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), verdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))

    sverdicts = {}
    for kind in ("TRIM", "UPPER", "LOWER"):
        cells = srows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        sverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), sverdicts[kind]))
        for k in differ:
            print("    %-12s C_len=%s S_len=%s" % (k, cells[k][0], cells[k][1]))
    if serr:
        print("    helper probe errors: %s" % serr[0])
    overdicts = {}
    for kind in ("STS", "ETS", "IDX", "REP"):
        cells = orows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        overdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), overdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if oerr:
        print("    string-op probe errors: %s" % oerr[0])
    aoverdicts = {}
    for kind in ("SUBSTR", "CHARS", "SPLIT", "POP"):
        cells = arows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        aoverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), aoverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if aerr:
        print("    array-fn probe errors: %s" % aerr[0])
    mverdicts = {}
    for kind in ("ORD", "KEYS", "HAS", "CHR"):
        cells = mrows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        mverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), mverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if merr:
        print("    misc-fn probe errors: %s" % merr[0])
    cverdicts = {}
    for kind in ("LEN", "COUNT", "SIZE"):
        cells = crows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        cverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), cverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if cerr:
        print("    collection probe errors: %s" % cerr[0])
    bverdicts = {}
    for kind in ("BITAND", "BITOR", "BITXOR", "BITNOT", "SHL", "SHR"):
        cells = brows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        bverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), bverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if berr:
        print("    bitwise probe errors: %s" % berr[0])
    slverdicts = {}
    for kind in ("SUM", "OK", "ERR", "ISOK", "RV"):
        cells = slrows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        slverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-5s                 : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), slverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if slerr:
        print("    sum/result probe errors: %s" % slerr[0])
    candverdicts = {}
    for kind in ("PUSH", "ROUND", "RESERR", "TYPE"):
        cells = candrows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        candverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-5s                 : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), candverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if canderr:
        print("    candidate probe errors: %s" % canderr[0])
    udverdicts = {}
    for kind in ("UNWRAP", "DICTHAS"):
        cells = uwrows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        udverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-7s             : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), udverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if uwerr:
        print("    unwrap_or/dict_has probe errors: %s" % uwerr[0])
    rmverdict = "differs" if any(v[2] != "EQ" for v in rmrow.values()) else (
        "agrees" if rmrow else "no-cells")
    eq = sum(1 for v in rmrow.values() if v[2] == "EQ")
    print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
          % ("REMOVE", len(rmrow), eq, len(rmrow) - eq, rmverdict))
    for k, v in sorted(rmrow.items()):
        if v[2] != "EQ":
            print("    %-18s C=%r S=%r" % (k, v[0], v[1]))
    if rmerr:
        print("    remove probe errors: %s" % rmerr[0])
    ftverdicts = {}
    for kind in ("FMTINT", "TAG"):
        cells = ftrows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        ftverdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-6s                : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), ftverdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if fterr:
        print("    fmt_int/tag probe errors: %s" % fterr[0])
    jverdicts = {}
    cells = jrows or {}
    differ = [k for k, v in cells.items() if v[2] != "EQ"]
    eq = len(cells) - len(differ)
    jverdicts["JOIN"] = "differs" if differ else ("agrees" if cells else "no-cells")
    print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
          % ("JOIN", len(cells), eq, len(differ), jverdicts["JOIN"]))
    for k in differ:
        print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if jerr:
        print("    join probe errors: %s" % jerr[0])
    strverdicts = {}
    cells = strrows or {}
    differ = [k for k, v in cells.items() if v[2] != "EQ"]
    eq = len(cells) - len(differ)
    strverdicts["STRFMT"] = "differs" if differ else ("agrees" if cells else "no-cells")
    print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
          % ("STRFMT", len(cells), eq, len(differ), strverdicts["STRFMT"]))
    for k in differ:
        print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if strerr:
        print("    str-format probe errors: %s" % strerr[0])
    listverdicts = {}
    cells = listrows or {}
    differ = [k for k, v in cells.items() if v[2] != "EQ"]
    eq = len(cells) - len(differ)
    listverdicts["LIST"] = "differs" if differ else ("agrees" if cells else "no-cells")
    print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
          % ("LIST", len(cells), eq, len(differ), listverdicts["LIST"]))
    for k in differ:
        print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if listerr:
        print("    list probe errors: %s" % listerr[0])
    print("set-value route C-only                 : cases=%d  %s"
          % (len(SET_ROUTE_EXPECTED), "agrees" if set_route_ok else "differs"))
    if not set_route_ok:
        print("    set rc=%s lines=%r" % (set_route_rc, set_route))
    print("selfhost route C vs eval.im            : cases=%d  %s"
          % (len(ROUTE_EXPECTED), "agrees" if route_ok else "differs"))
    if not route_ok:
        print("    C  rc=%s lines=%r" % (c_route_rc, c_route))
        print("    SH rc=%s lines=%r" % (s_route_rc, s_route))
    print("selfhost-only type route               : cases=%d  %s"
          % (len(TYPE_ROUTE_EXPECTED), "agrees" if type_route_ok else "differs"))
    if not type_route_ok:
        print("    type route rc=%s lines=%r" % (type_route_rc, type_route))

    everdicts = {}
    for kind in ("EGET", "ESET"):
        cells = erows.get(kind) or {}
        differ = [k for k, v in cells.items() if v[2] != "EQ"]
        eq = len(cells) - len(differ)
        everdicts[kind] = "differs" if differ else ("agrees" if cells else "no-cells")
        print("helper-vs-C %-4s                  : cases=%d equal=%d differ=%d  %s"
              % (kind, len(cells), eq, len(differ), everdicts[kind]))
        for k in differ:
            print("    %-12s C=%r S=%r" % (k, cells[k][0], cells[k][1]))
    if eerr:
        print("    entity dict probe errors: %s" % eerr[0])
    print("entity route C vs eval.im              : cases=%d  %s"
          % (len(ENTITY_ROUTE_EXPECTED), "agrees" if ent_route_ok else "differs"))
    if not ent_route_ok:
        print("    C  rc=%s lines=%r" % (ent_route_c_rc, ent_route_c))
        print("    SH rc=%s lines=%r" % (ent_route_s_rc, ent_route_s))
    print("entity native direct vs call_builtin   : cases=%d  %s"
          % (len(ENTITY_NATIVE_EXPECTED), "agrees" if ent_native_ok else "differs"))
    if not ent_native_ok:
        print("    native rc=%s lines=%r" % (ent_native_rc, ent_native))

    print("")
    print("readings (verbatim):")
    print("  dec-paired: ref=%s loadable=%s str=%s bool=%s trim=%s upper=%s lower=%s "
          "startswith=%s endswith=%s index=%s replace=%s "
          "substr=%s chars=%s split=%s pop=%s route=%s "
          "ord=%s keys=%s has=%s chr=%s len=%s count=%s size=%s "
          "bit_and=%s bit_or=%s bit_xor=%s bit_not=%s shl=%s shr=%s "
          "sum=%s ok=%s err=%s is_ok=%s result_value=%s "
          "join=%s strfmt=%s list=%s set_route=%s "
          "push=%s round=%s result_error=%s type=%s type_route=%s "
          "unwrap_or=%s dict_has=%s "
          "remove=%s fmt_int=%s tag=%s "
          "entity_dict_get=%s entity_dict_set=%s entity_route=%s entity_native=%s"
          % (args.ref, "yes" if loadable else "no", verdicts.get("STR"), verdicts.get("BOOL"),
             sverdicts.get("TRIM"), sverdicts.get("UPPER"), sverdicts.get("LOWER"),
             overdicts.get("STS"), overdicts.get("ETS"), overdicts.get("IDX"),
             overdicts.get("REP"),
             aoverdicts.get("SUBSTR"), aoverdicts.get("CHARS"),
             aoverdicts.get("SPLIT"), aoverdicts.get("POP"),
             "agrees" if route_ok else "differs",
             mverdicts.get("ORD"), mverdicts.get("KEYS"), mverdicts.get("HAS"),
             mverdicts.get("CHR"),
             cverdicts.get("LEN"), cverdicts.get("COUNT"), cverdicts.get("SIZE"),
             bverdicts.get("BITAND"), bverdicts.get("BITOR"),
             bverdicts.get("BITXOR"), bverdicts.get("BITNOT"),
             bverdicts.get("SHL"), bverdicts.get("SHR"),
             slverdicts.get("SUM"), slverdicts.get("OK"),
             slverdicts.get("ERR"), slverdicts.get("ISOK"), slverdicts.get("RV"),
             jverdicts.get("JOIN"),
             strverdicts.get("STRFMT"), listverdicts.get("LIST"),
             "agrees" if set_route_ok else "differs",
             candverdicts.get("PUSH"), candverdicts.get("ROUND"),
             candverdicts.get("RESERR"), candverdicts.get("TYPE"),
             "agrees" if type_route_ok else "differs",
             udverdicts.get("UNWRAP"), udverdicts.get("DICTHAS"),
             rmverdict,
             ftverdicts.get("FMTINT"), ftverdicts.get("TAG"),
             everdicts.get("EGET"), everdicts.get("ESET"),
             "agrees" if ent_route_ok else "differs",
             "agrees" if ent_native_ok else "differs"))
    print("  boundary: `agrees` on a matrix is evidence, not proof -- the functions can still")
    print("  differ outside it.  The entity dict rows compare the script helper with C")
    print("  only on hand-picked dicts; the native rows show forwarding to C, not an")
    print("  independent implementation, and the selfhost target route cannot spawn")
    print("  native handles (native coverage uses call_builtin in a host program).")
    print("  substr/chars/split/pop/ord/keys/has/chr/len/count/size/bitwise helper rows exclude calls")
    print("  with fewer arguments than the C builtin requires: C then returns without pushing and")
    print("  reads leftover stack/register state, so those calls have no pinned contract.")
    print("  Bitwise row labels 'err-*' pin error-message equality; the selfhost target route")
    print("  cannot catch/throw, so route coverage only checks non-throwing results.")
    print("  len/count/size set cases are helper-vs-C only: on the selfhost target route")
    print("  pure Z[...] literals are nil; mixed set literals parse-error and are tree-dependent.")
    print("  sum set cases are likewise helper-vs-C only; sum error-message cases")
    print("  (non-numeric element, numeric_overflow) are not on the target route because")
    print("  the selfhost target has no try/catch, and result route cases pin top-N arity")
    print("  on arrays/dicts/scalars rather than testing unconstructible sets/ranges.")
    print("  sum's set path calls script-side list(v), which is now implemented via set_items;")
    print("  this is not a host builtin dependency (the classifier sees no same-name C call).")
    print("  join set cases are helper-vs-C only (the selfhost target cannot construct sets).")
    print("  C join pops its array before value_to_string enumerates a finite set and can")
    print("  therefore lose an inline array literal under GC; matrix cases with sets use")
    print("  named arrays.  Zero-argument join returns without pushing in C and is unpinned.")
    print("  list/str are now backed by new low-level C primitives (set_items, set_repr,")
    print("  fmt_int, fmt_float17, fmt_float6, value_kind); their helpers never call the")
    print("  same-name C builtin.  The STRFMT/LIST matrices compare helper vs C on set and")
    print("  function values, which the selfhost target route cannot construct (set/range")
    print("  literals and lambdas do not materialize there); set_route is C-front only and")
    print("  pins the public str/list results on sets.  Zero-argument str/list is unpinned.")
    print("  STRFMT covers -0.0 under the C front; the paired route pins the selfhost")
    print("  evaluator through NZ| str(-0.0) == -0.")
    print("  push/round/result_error matrix rows pin helper top-N calls vs the C builtin;")
    print("  route rows pin the public wrapper (extra arguments and array mutation).")
    print("  Calls with fewer arguments than the C builtin requires are unpinned.")
    print("  The C frontend lexes `type` as a keyword and rejects `type(...)`, so TYPE_CASES")
    print("  compares the script helper with C `.type` (set/function included) and")
    print("  TYPE_ROUTE pins the public call form on the selfhost target only.")
    print("  round NaN/inf and type set/function cases are matrix-only.")
    print("  unwrap_or/dict_has matrix rows pin helper top-N calls vs C; route rows cover")
    print("  public wrappers on constructible scalars/arrays/dicts.  Set-key and")
    print("  function-key dict_has are matrix-only because the selfhost target cannot")
    print("  construct sets or functions;")
    print("  C dict_has never matches function keys in these probes, so the helper returns false.")
    print("  Zero/one-argument unwrap_or/dict_has calls are unpinned.")
    print("  remove matrix rows compare helper vs C on arrays/dicts including mutation;")
    print("  route rows cover the public wrapper.  Dict deletion uses the new low-level")
    print("  `dict_delete` primitive (same hash/equality as C remove's dict path); array")
    print("  shifting is script-side.  Zero/one-argument remove calls are unpinned.")
    print("  fmt_int is pinned on ints and non-int values; it is helper-vs-C and routed")
    print("  through both fronts.  tag_* uses a script module global `_tag_state`; the")
    print("  matrix mirrors every C tag_register/tagged/tag_count call in the same order")
    print("  and covers non-strings, 63-byte truncation, duplicate names, 64-tag/256-item")
    print("  caps and extra arguments; the route covers the public calls plus a `tag`")
    print("  statement on both fronts.  Zero-argument tagged/tag_count are unpinned:")
    print("  C reads leftover stack state, while the helper returns []/0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
