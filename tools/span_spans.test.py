#!/usr/bin/env python3
"""Regression test for lexer token spans and parser AST spans.

The probe binary (src/parser/parser_span_probe.c) prints spans as numbers.  This
test turns every span back into its source slice and checks the source ranges
the lexer and parser claim for identifiers, binary expressions, calls, and
record/const statements.  Columns are 1-based BYTE columns.
"""
import subprocess
import sys
import tempfile


def run_probe(probe, source, tokens=False):
    # Pass the source through a UTF-8 file.  Windows delivers argv text in the
    # ANSI code page, so a non-ASCII argument such as '"hé"' is already
    # damaged before the probe's main() sees it.
    with tempfile.NamedTemporaryFile(suffix=".im", delete=False) as handle:
        handle.write(source.encode("utf-8"))
        path = handle.name
    args = [probe] + (["--tokens"] if tokens else []) + ["--file", path]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    finally:
        import os
        os.unlink(path)
    if proc.returncode != 0:
        raise AssertionError(f"probe failed rc={proc.returncode}: {proc.stderr}")
    rows = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) != 8:
            raise AssertionError(f"bad probe line: {line!r}")
        kind, name, start, end, ln, col, endln, endcol = parts
        rows.append((kind, name, int(start), int(end), int(ln), int(col), int(endln), int(endcol)))
    return rows


def slice_of(source, row):
    raw = source.encode("utf-8")
    return raw[row[2]:row[3]].decode("utf-8")


def find(rows, kind, name, source, text):
    found = [r for r in rows if r[0] == kind and r[1] == name and slice_of(source, r) == text]
    if not found:
        raise AssertionError(f"no {kind} {name} node spanning {text!r}; have " +
                             repr([(r[0], r[1], slice_of(source, r)) for r in rows]))
    return found[0]


def check_tokens(probe):
    source = 'a + "hé" # note\n#[block\ncomment]\nb'
    rows = run_probe(probe, source, tokens=True)
    raw = source.encode("utf-8")
    tok_a = find(rows, "T", "-", source, "a")
    if tok_a[4:6] != (1, 1):
        raise AssertionError(tok_a)
    plus = find(rows, "T", "-", source, "+")
    if plus[4:6] != (1, 3):
        raise AssertionError(plus)
    string = find(rows, "T", "-", source, '"hé"')
    if string[4:6] != (1, 5):
        raise AssertionError(string)
    # "hé" is 4 bytes: the following space is at byte 9.
    if string[2] != raw.index(b'"h'):
        raise AssertionError(string)
    # The block comment spans lines 2-3; `b` starts line 4, byte column 1.
    b_tok = find(rows, "T", "-", source, "b")
    if b_tok[4:6] != (4, 1):
        raise AssertionError(b_tok)
    if b_tok[2] != raw.rindex(b"b"):
        raise AssertionError(b_tok)
    eof = rows[-1]
    if eof[2] != len(raw) or eof[3] != len(raw):
        raise AssertionError(eof)


def check_ast(probe):
    source = "const limit = 10 + 2"
    rows = run_probe(probe, source)
    stmt = find(rows, "S", "CONST", source, source)
    if (stmt[4], stmt[5]) != (1, 1):
        raise AssertionError(stmt)
    if stmt[3] != len(source.encode("utf-8")):
        raise AssertionError(stmt)
    find(rows, "E", "BINARY", source, "10 + 2")
    find(rows, "E", "NUMBER", source, "10")
    find(rows, "E", "NUMBER", source, "2")

    source = "record score = value * 2"
    rows = run_probe(probe, source)
    find(rows, "S", "RECORD", source, source)
    find(rows, "E", "BINARY", source, "value * 2")
    find(rows, "E", "IDENT", source, "value")
    find(rows, "E", "NUMBER", source, "2")

    source = "x = foo(1, 2)"
    rows = run_probe(probe, source)
    find(rows, "S", "ASSIGN", source, source)
    find(rows, "E", "CALL", source, "foo(1, 2)")
    find(rows, "E", "IDENT", source, "foo")
    find(rows, "E", "NUMBER", source, "1")
    find(rows, "E", "NUMBER", source, "2")

    source = "a + b * c"
    rows = run_probe(probe, source)
    find(rows, "E", "BINARY", source, "a + b * c")
    find(rows, "E", "BINARY", source, "b * c")
    find(rows, "E", "IDENT", source, "a")
    find(rows, "E", "IDENT", source, "b")
    find(rows, "E", "IDENT", source, "c")

    # Multi-line span: end line/column past the closing paren.
    source = "record data = compute(\n  1,\n  2\n)"
    rows = run_probe(probe, source)
    call = find(rows, "E", "CALL", source, "compute(\n  1,\n  2\n)")
    if call[4:6] != (1, 15):
        raise AssertionError(call)
    if call[6:8] != (4, 2):
        raise AssertionError(call)
    find(rows, "S", "RECORD", source, source)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: span_spans.test.py <parser_span_probe>")
    probe = sys.argv[1]
    check_tokens(probe)
    check_ast(probe)
    print("span tests: ok")


if __name__ == "__main__":
    main()
