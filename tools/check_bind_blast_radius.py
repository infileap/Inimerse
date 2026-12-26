#!/usr/bin/env python3
"""How much of the corpus actually reaches the runtime bound check?

WHY THIS EXISTS

    DECFY_DESIGN 9 item 17 obligation 1 asks whether a compile-time veto
    ("cannot prove => compile error") would be affordable.  3.9 answered it
    for `be` and measured 10 occurrences in 346 tracked .im files -- but `be`
    was removed in 2026-10, and the construct that carries the same obligation
    today is `name: set [= init]`, which compiles to OP_BIND.

    Nobody re-ran the census against the current spelling.  This file does,
    and it asks a sharper question than "how many declarations are there":
    how many of them emit OP_BIND at all?  A declaration that parses as
    something else -- an annotation, a case pattern, a plain assignment -- is
    not reachable by the veto, so counting it would inflate the blast radius
    and make the veto look more expensive than it is.

    Measured 2026-12-17: 19 tracked files contain the shape, and THREE emit
    OP_BIND: contract_test.im, inf_set_test.im, set_test.im.  The gap between
    19 and 3 is the point -- it is the difference between "the source looks
    like it declares a set" and "the compiler emitted a bound check".

WHAT IT MEASURES

    For every tracked .im (excluding svprobe/, which is scratch):

      shape-files   files containing `name: <expr> = ...` at statement start
      bind-files    files whose bytecode contains OP_BIND (opcode read from the enum)
      bind-sites    total OP_BIND instructions emitted across the corpus

    `bind-sites` counts INSTRUCTIONS, not statements: set_test.im has one
    `gamemode:` declaration and emits five OP_BIND instructions, because the
    declaration sits inside a function or loop body that the compiler emits
    more than once.  A site is what the veto would have to reason about.

WHAT IT DOES NOT MEASURE

    * Whether each OP_BIND is CORRECT.  This counts reachability.
    * Programs that would be REJECTED by a veto.  3.9 already established the
      upper bound is 0 for `be` -- every constraint was decidable from
      literals.  Whether that still holds for `bind`'s 3 files is a different
      question and this file does not ask it.
    * Anything outside the tracked tree.

Usage:
    python3 tools/check_bind_blast_radius.py [--report]

Exit codes: 0 measured, 2 setup fault (no engine binary).
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from im_bin import resolve_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
BINARY = resolve_engine(REPO_ROOT)

# `name: <something> = ...` at the start of a statement.  Deliberately loose:
# the point is to find CANDIDATES and then let the bytecode decide, because the
# source shape cannot tell a bound declaration from an annotation or a case
# pattern -- that distinction is the compiler's, and asking it twice is how two
# answers get created.
SHAPE = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s*[^\n=]+=\s*")

# OP_BIND is 55, not 54: 54 is OP_MAX.  The two counts happen to be EQUAL on
# today's three files (5/1/1, OP_MAX is emitted right before every OP_BIND),
# which is exactly why the wrong constant went unnoticed -- the number read
# right and the reason was wrong.  The number below is read out of the enum at
# run time instead of typed in, so an enum that grows before OP_BIND cannot
# silently move it again: this is the brittle point 10.362 recorded, and this
# is the assertion it asked for.
def _op_bind_number():
    import re as _re
    path = REPO_ROOT / "src" / "compiler" / "bytecode.h"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    m = _re.search(r"typedef enum \{(.*?)\}\s*OpCode;", text, _re.S)
    if not m:
        return None
    body = _re.sub(r"/\*.*?\*/", "", m.group(1), flags=_re.S)
    names = [x.strip().split("=")[0].strip()
             for x in body.replace("\n", " ").split(",") if x.strip()]
    return names.index("OP_BIND") if "OP_BIND" in names else None


OP_BIND = _op_bind_number()  # src/compiler/bytecode.h -- read, not typed


def tracked_im():
    out = subprocess.run(
        ["git", "ls-files", "*.im"], cwd=str(REPO_ROOT),
        capture_output=True, text=True, check=False)
    if out.returncode != 0:
        return None
    return [p for p in out.stdout.splitlines()
            if p and not p.startswith("svprobe/")]


def measure():
    if not BINARY.exists():
        return None
    if OP_BIND is None:
        # The enum no longer names OP_BIND, or the file could not be read.  A
        # census that counts 0 here would report "no file emits OP_BIND", which
        # is a different sentence from "I could not tell which opcode it is".
        return None
    files = tracked_im()
    if files is None:
        return None

    shape, bind_files, sites = [], [], 0
    for rel in files:
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits = [line.strip() for line in text.splitlines()
                if SHAPE.match(line) and not line.lstrip().startswith("#")]
        if not hits:
            continue
        shape.append((rel, len(hits)))
        bc = subprocess.run([str(BINARY), "bytecode", rel],
                            cwd=str(REPO_ROOT), capture_output=True,
                            text=True, timeout=120)
        n = 0
        for line in bc.stdout.splitlines():
            parts = line.split(",")
            if len(parts) == 4 and parts[0].strip() == str(OP_BIND):
                n += 1
        if n:
            bind_files.append((rel, n))
            sites += n
    return {"files": files, "shape": shape, "bind": bind_files, "sites": sites}


def main(argv):
    ap = argparse.ArgumentParser(description="how much reaches the bound check?")
    ap.parse_args(argv)

    r = measure()
    if r is None:
        print("check_bind_blast_radius: ENVIRONMENT -- no engine binary at "
              "%s, or git ls-files failed; nothing was measured" % BINARY,
              file=sys.stderr)
        return 2

    for rel, n in r["shape"]:
        emitted = dict(r["bind"]).get(rel, 0)
        print("BIND-RADIUS|%s|declarations=%d|op-bind=%d" % (rel, n, emitted))
    print("BIND-RADIUS|summary|tracked=%d|shape-files=%d|bind-files=%d|bind-sites=%d"
          "|note=shape-counts-are-candidates-the-bytecode-decides"
          % (len(r["files"]), len(r["shape"]), len(r["bind"]), r["sites"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
