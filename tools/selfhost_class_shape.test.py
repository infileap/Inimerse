#!/usr/bin/env python3
"""Parity regression for class shape validation in the self-host front end.

Both compilers must accept every positive class fixture and reject every
negative one with the same diagnostic (kind, line, message).  C reports
`line:col`; the self-host lexer records only lines, and its uncaught exception
prefix is host noise, so the comparison strips those two differences.
"""

import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
VTEST = ROOT / "vtest"
SELFHOST = ROOT / "selfhost"

VTEST_NEGATIVE = {
    "class_inheritance_rejected_v07.imt",
    "class_mixin_rejected_v07.imt",
    "class_shape_conflict_v07.imt",
    "class_shape_kind_clash_v07.imt",
    "class_shape_restate_kind_v07.imt",
    "class_shape_union_body_v07.imt",
}

DIAGNOSTIC = re.compile(r"^(class error|Error) at line (\d+)(?::\d+)?: (.*)$")
EXCEPTION_PREFIX = "[exception] uncaught: "


def run_c(engine, fixture):
    return subprocess.run(
        [str(engine), "--no-mods", "-O0", "bytecode", str(fixture)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def run_compiler_im(engine, fixture):
    return subprocess.run(
        [str(engine), "selfhost/compiler.im", str(fixture), "--dump"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def diagnostic(result, selfhost):
    for line in (result.stdout + result.stderr).splitlines():
        if selfhost and line.startswith(EXCEPTION_PREFIX):
            line = line[len(EXCEPTION_PREFIX):]
        match = DIAGNOSTIC.match(line)
        if match:
            return match.group(1), int(match.group(2)), match.group(3)
    return None


def output(result):
    return result.stdout + result.stderr


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: selfhost_class_shape.test.py INIMERSE")
    engine = sys.argv[1]

    positives = [
        fixture
        for fixture in sorted(VTEST.glob("class_*_v07.imt"))
        if fixture.name not in VTEST_NEGATIVE
    ]
    positives += [
        SELFHOST / "tests" / "class_shape.im",
        SELFHOST / "tests" / "class_parse.im",
    ]
    negatives = [VTEST / name for name in sorted(VTEST_NEGATIVE)]
    negatives += sorted((SELFHOST / "tests" / "negative").glob("class*.imt"))

    failures = []
    for fixture in positives:
        c = run_c(engine, fixture)
        sh = run_compiler_im(engine, fixture)
        if c.returncode != 0:
            failures.append(f"{fixture}: C rejected positive fixture:\n{output(c)}")
        if sh.returncode != 0:
            failures.append(f"{fixture}: selfhost rejected positive fixture:\n{output(sh)}")
        if c.returncode == 0 and sh.returncode == 0:
            print(f"ok   positive {fixture.relative_to(ROOT)}")

    for fixture in negatives:
        c = run_c(engine, fixture)
        sh = run_compiler_im(engine, fixture)
        rel = fixture.relative_to(ROOT)
        if c.returncode == 0:
            failures.append(f"{rel}: C accepted negative fixture")
        if sh.returncode == 0:
            failures.append(f"{rel}: selfhost accepted negative fixture")
        c_diag = diagnostic(c, False)
        sh_diag = diagnostic(sh, True)
        if c_diag is None:
            failures.append(f"{rel}: C produced no class diagnostic:\n{output(c)}")
        elif sh_diag is None:
            failures.append(f"{rel}: selfhost produced no class diagnostic:\n{output(sh)}")
        elif c_diag != sh_diag:
            failures.append(f"{rel}: diagnostic mismatch\n  C: {c_diag}\n  SH: {sh_diag}")
        elif c.returncode != 0 and sh.returncode != 0:
            print(f"ok   negative {rel}: {sh_diag[0]} line {sh_diag[1]}: {sh_diag[2]}")

    if failures:
        print("\nselfhost class shape parity FAILED:", file=sys.stderr)
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1

    print(f"\nselfhost class shape parity OK: {len(positives)} positive, {len(negatives)} negative")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
