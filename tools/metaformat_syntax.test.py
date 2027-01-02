#!/usr/bin/env python3
"""D1a metaformat surface syntax: positive C -> selfhost parity and rejects."""
import subprocess, sys, tempfile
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

def c_run(text):
    with tempfile.NamedTemporaryFile("w", suffix=".im", dir="/tmp", delete=False) as f:
        f.write(text)
        p = f.name
    try:
        return run(["run", p])
    finally:
        Path(p).unlink(missing_ok=True)

def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)

positive = c_run(VALID)
check(positive.returncode == 0 and "format-ok" in positive.stdout,
      f"C positive failed: {positive.returncode} {positive.stderr[-300:]}")

with tempfile.NamedTemporaryFile("w", suffix=".im", dir="/tmp", delete=False) as f:
    f.write(VALID); valid_path = f.name
try:
    sh_positive = run(["selfhost/main.im", valid_path])
finally:
    Path(valid_path).unlink(missing_ok=True)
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
    with tempfile.NamedTemporaryFile("w", suffix=".im", dir="/tmp", delete=False) as f:
        f.write(src); p = f.name
    try:
        sh = run(["selfhost/main.im", p])
    finally:
        Path(p).unlink(missing_ok=True)
    check(sh.returncode != 0 and marker.lower() in (sh.stdout + sh.stderr).lower(), f"selfhost reject missing {marker}: {sh.returncode} {sh.stdout[-200:]} {sh.stderr[-200:]}")
print("metaformat syntax tests: ok")
