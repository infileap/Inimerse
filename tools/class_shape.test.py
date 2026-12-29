#!/usr/bin/env python3
"""Prototype regression tests for the class/shape front end.

The class feature is a front end only: declarations validate and the shape
algebra is observable through INIMERSE_CLASS_DUMP=1.  No runtime lowering is
implemented yet, so these tests pin parsing, precedence, conflicts, rejected
inheritance/mixins, and class annotations on class members.
"""

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
VTEST = ROOT / "vtest"


def visit(binary, fixture, dump=False):
    env = os.environ.copy()
    env.pop("INIMERSE_CLASS_DUMP", None)
    if dump:
        env["INIMERSE_CLASS_DUMP"] = "1"
    return subprocess.run(
        [binary, "--no-mods", str(VTEST / fixture)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def combined(result):
    return result.stdout + result.stderr


def expect_ok(binary, fixture, dump=False):
    result = visit(binary, fixture, dump=dump)
    if result.returncode != 0:
        raise AssertionError(f"{fixture} failed:\n{combined(result)}")
    return combined(result)


def expect_error(binary, fixture, needle):
    result = visit(binary, fixture)
    output = combined(result)
    if result.returncode == 0:
        raise AssertionError(f"{fixture} unexpectedly succeeded:\n{output}")
    if needle not in output:
        raise AssertionError(f"{fixture} missing {needle!r}:\n{output}")
    return output


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: class_shape.test.py INIMERSE")
    binary = sys.argv[1]

    out = expect_ok(binary, "class_shape_precedence_v07.imt", dump=True)
    for line in (
        "class P1 constructible=1 expr=((class A & class B) - class C)",
        "class P2 constructible=1 expr=(class A - (class B & class C))",
        "class P3 constructible=0 expr=(class A | (class B & class C))",
        "class P4 constructible=0 expr=((class A & class B) | (class C - class A))",
    ):
        if line not in out:
            raise AssertionError(f"missing precedence line {line!r}:\n{out}")

    expect_error(
        binary,
        "class_shape_conflict_v07.imt",
        "member 'x' has conflicting descriptors in class 'C'; restate it in the class body",
    )
    expect_error(
        binary,
        "class_shape_kind_clash_v07.imt",
        "member 'x' is a field in one shape and a method in another; "
        "a class body cannot repair a field/method clash in class 'C'",
    )
    expect_error(
        binary,
        "class_shape_restate_kind_v07.imt",
        "restating member 'x' cannot change its field/method kind in class 'C'",
    )
    out = expect_ok(binary, "class_shape_restate_v07.imt", dump=True)
    if "class C constructible=1" not in out or "{x field:F|type=?|default=-}" not in out:
        raise AssertionError(f"restated member missing:\n{out}")

    expect_error(
        binary,
        "class_inheritance_rejected_v07.imt",
        "inheritance `:` is not supported",
    )
    expect_error(
        binary,
        "class_mixin_rejected_v07.imt",
        "mixin `+` is not supported",
    )
    expect_error(
        binary,
        "class_shape_union_body_v07.imt",
        "class body is not allowed on a non-constructible shape",
    )

    out = expect_ok(binary, "class_shape_annotations_v07.imt", dump=True)
    for fragment in (
        "f field:F|type=class U|default=-",
        "m method:M|params=p:(class A - class B)|ret=class U",
        "init method:M|params=|ret=?|init",
    ):
        if fragment not in out:
            raise AssertionError(f"annotation fragment {fragment!r} missing:\n{out}")

    out = expect_ok(binary, "class_shape_algebra_v07.imt", dump=True)
    for line in (
        "class U constructible=0 expr=(class A | class B) {common field:F|type=?|default=-}",
        "class D constructible=1 expr=(class A - class B) {only_a field:F|type=?|default=-}",
        "class I constructible=1 expr=(class A & class B) {common field:F|type=?|default=-;only_a field:F|type=?|default=-;only_b field:F|type=?|default=-}",
        "class Alias constructible=1 expr=class A {common field:F|type=?|default=-;only_a field:F|type=?|default=-}",
    ):
        if line not in out:
            raise AssertionError(f"missing algebra line {line!r}:\n{out}")

    out = expect_ok(binary, "class_shape_difference_conflict_v07.imt", dump=True)
    if ("class Removed constructible=1 expr=((class A & class B) - class B) "
            "{only_a field:F|type=?|default=-}") not in out:
        raise AssertionError(f"difference-over-conflict default missing:\n{out}")

    print("class shape tests: ok")


if __name__ == "__main__":
    main()
