#!/usr/bin/env python3
"""D1a metaformat surface syntax: positive C -> selfhost parity and rejects."""
import shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "build" / "inimerse"
VALID = """format Wire @size(32) @align(32) @endian(big) @version(1) {
  a: u8 @bits(0..7)
  b: u16 @bits(8..23)
  c: u8 @bits(24..31)
}
format Odd12 @size(12) @align(4) {
  lo: u4 @bits(0..3)
  hi: u8 @bits(4..11)
}
say "format-ok"
"""

def run(args):
    return subprocess.run([str(ENGINE)] + args, cwd=ROOT,
                          capture_output=True, text=True, timeout=120)

TMP = Path(tempfile.mkdtemp(prefix="metaformat-syntax-"))

def c_run(text):
    p = TMP / "case.im"
    p.write_text(text)
    return run(["run", str(p)])

def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)

positive = c_run(VALID)
check(positive.returncode == 0 and "format-ok" in positive.stdout,
      f"C positive failed: {positive.returncode} {positive.stderr[-300:]}")

RUNTIME = VALID + """
format Pad @size(16) @align(8) @version(2) {
  a: u4 @bits(0..3)
  p: reserved @bits(4..15)
}
if format_has("Wire") and format_bits("Wire") == 32 and format_align("Wire") == 32 and format_endian("Wire") == "big" and format_version("Wire") == 1 and format_field_count("Wire") == 3 and format_field_offset("Wire", "b") == 8 and format_field_width("Wire", "c") == 8 and format_field_padding("Pad", "p") == true and format_field_width("Pad", "p") == 12 and format_field_signed("Wire", "a") == false and format_storage_class("Wire") == "native" and format_storage_class("Odd12") == "nibble" and format_storage_class("Pad") == "byte" {
  say "runtime-ok"
} else {
  say "runtime-bad"
}
"""
runtime = c_run(RUNTIME)
check(runtime.returncode == 0 and "runtime-ok" in runtime.stdout,
      f"C runtime layout failed: {runtime.returncode} {runtime.stdout[-200:]} {runtime.stderr[-300:]}")

valid_path = TMP / "valid.im"
valid_path.write_text(VALID)
sh_positive = run(["selfhost/main.im", str(valid_path)])
check(sh_positive.returncode == 0 and "format-ok" in sh_positive.stdout,
      f"selfhost positive failed: {sh_positive.returncode} {sh_positive.stderr[-300:]}")

cases = [
    ("format Bad @size(12) @align(8) {\n a: u8 @bits(0..11)\n}\nsay \"no\"\n", "bad-align"),
    ("format Bad @size(8) @align(1) {\n a: u16 @bits(0..7)\n}\nsay \"no\"\n", "domain-width"),
    ("format Bad @size(8) @align(1) {\n a: bool @bits(0..1)\n}\nsay \"no\"\n", "one bit"),
    ("format Bad @size(8) @align(1) {\n a: u8 @bits(0..3)\n}\nsay \"no\"\n", "domain-width"),
    ("format Bad @size(8) @align(1) {\n a: u8 @bits(0..7)\n a: u8 @bits(0..7)\n}\nsay \"no\"\n", "duplicate field"),
    ("format Bad @size(8) @align(1) {\n a: u8 @bits(0..7)\n b: u8 @bits(8..15)\n}\nsay \"no\"\n", "exceeds total width"),
]
for src, marker in cases:
    r = c_run(src)
    check(r.returncode != 0 and marker in (r.stdout + r.stderr), f"C reject missing {marker}: {r.returncode} {r.stdout[-200:]} {r.stderr[-200:]}")
    p = TMP / "negative.im"
    p.write_text(src)
    sh = run(["selfhost/main.im", str(p)])
    check(sh.returncode != 0 and marker.lower() in (sh.stdout + sh.stderr).lower(), f"selfhost reject missing {marker}: {sh.returncode} {sh.stdout[-200:]} {sh.stderr[-200:]}")
shutil.rmtree(TMP, ignore_errors=True)
print("metaformat syntax tests: ok")
