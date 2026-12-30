#!/usr/bin/env python3
"""Construct matrix for stage 3: does the self-hosted compiler handle the
language surface this tool chain actually uses?

For every construct we write one tiny program that exercises it and prints a
marker, then run the *same* source through two paths:

  C front end      : <bin> <abs>/probe.im                 (parse + interpret)
  self-hosted front: <bin> selfhost/compiler.im <abs>/probe.im  (parse + compile + vm_exec)

and compare (rc, stdout).  Absolute paths are used on purpose: the compiled
program's relative-path base is not the subject here (see
docs/streams/dec-progress.md, "第 3 级的第二道门").

Usage:
  python3 tools/dec_construct_matrix.py [--bin build/inimerse] [--timeout 20]

Output: one line per construct
  construct <name>: same | differ | c-fails | sh-fails | skip|<reason>
followed by a summary line
  dec-constructs: probes=N same=N differ=N c-fails=N sh-fails=N
Exit code 0 when every probe is `same` or a probe listed in `EXPECTED_DIFFER`
(and the pinned `.int` stream difference is confirmed).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile

BANNER_PREFIXES = ("[mod", "[infiverse", "[verse_dist")

# (name, source, note).  Every probe must exit 0 and print MARK on the C path,
# except names in EXPECT_FAIL, which must fail on both fronts with that text.
PROBES = [
    ("int-arithmetic", 'say "MARK=" + str(2 + 3 * 4 - 1)\n', None),
    ("modulo-arithmetic", 'say "MARK=" + str(5 % 2) + "," + str(-7 % 3) + "," + str(7 % -3) + "," + str(42 % 5)\n', None),
    ("large-int-literal", 'x = 5000000000\ny = 9007199254740993\nz = -5000000000\nsay "MARK=" + str(x) + "," + str(y) + "," + str(z) + "," + str(x > 2147483647) + "," + str(y % 3)\n', None),
    ("string-concat", 'a = "x"\nb = "y"\nsay "MARK=" + a + b + str(len(a + b))\n', None),
    ("string-equality", 'a = "ab"\nsay "MARK=" + str("ab" == "ab") + "," + str("ab" != "abc") + "," + str(a == "ab") + "," + str("a" == 1)\n', None),
    ("string-literal-say", 'say "MARK=hello"\n', None),
    ("array-literal", 'xs = [1, 2, 3]\nsay "MARK=" + str(xs[1]) + "," + str(len(xs))\n', None),
    ("dict-literal", 'd = {"k": 7}\nsay "MARK=" + str(d["k"])\n', None),
    ("if-elif-else", 'n = 2\nif n == 1 {\n    say "MARK=one"\n} elif n == 2 {\n    say "MARK=two"\n} else {\n    say "MARK=many"\n}\n', None),
    ("while-loop", 'i = 0\ns = 0\nwhile i < 4 {\n    s = s + i\n    i = i + 1\n}\nsay "MARK=" + str(s)\n', None),
    ("for-loop", 's = 0\nfor x in [1, 2, 3] {\n    s = s + x\n}\nsay "MARK=" + str(s)\n', None),
    ("func-call", 'func twice(v) {\n    return v * 2\n}\nsay "MARK=" + str(twice(21))\n', None),
    ("recursion", 'func fib(n) {\n    if n < 2 {\n        return n\n    }\n    return fib(n - 1) + fib(n - 2)\n}\nsay "MARK=" + str(fib(10))\n', None),
    ("global", 'global g_n\ng_n = 5\nfunc bump() {\n    g_n = g_n + 1\n}\nbump()\nsay "MARK=" + str(g_n)\n', None),
    ("import", 'import "libx.im"\nsay "MARK=" + str(libx_value())\n', None),
    ("include-statement", 'include "libx.im"\nsay "MARK=" + str(libx_value())\n', None),
    ("stop-all", 'say "MARK=before"\nstop all\n', None),
    ("top-level-return", 'say "MARK=before"\nif true {\n    say "MARK=inside"\n    return 5\n}\nsay "MARK=after"\n', None),
    ("elif-chain", 'x = 3\nif x == 1 {\n    say "MARK=a"\n} elif x == 2 {\n    say "MARK=b"\n} elif x == 3 {\n    say "MARK=c"\n} else {\n    say "MARK=d"\n}\n', None),
    ("nested-dict-array", 'd = {"a": [1, {"b": 2}]}\nsay "MARK=" + str(d["a"][1]["b"])\n', None),
    ("float-literal", 'f = 1.5 + 2.25\nsay "MARK=" + str(f)\n', None),
    ("bool-and-or", 'a = true\nb = false\nsay "MARK=" + str(a and not b)\n', None),
    ("range-call", 's = 0\nfor i in range(0, 4) {\n    s = s + i\n}\nsay "MARK=" + str(s)\n', None),
    ("push-pop", 'xs = []\npush(xs, 1)\npush(xs, 2)\nlast = pop(xs)\nsay "MARK=" + str(last) + "," + str(len(xs))\n', None),
    ("thread", 'thread worker:() {\n    say "MARK=thread"\n}\nstart worker\n', None),
    ("not-standalone", 'a = false\nsay "MARK=" + str(not a)\n', None),
    ("unary-minus", 'x = 5\nsay "MARK=" + str(-x + 1)\n', None),
    ("nil-compare", 'v = nil\nif v == nil {\n    say "MARK=nil"\n} else {\n    say "MARK=x"\n}\n', None),
    ("string-index", 's = "abc"\nsay "MARK=" + substr(s, 1, 1) + str(len(s))\n', None),
    ("string-index-get", 'say "MARK=" + "abc"[1]\n', None),
    ("dict-iterate", 'd = {"a": 1, "b": 2}\ns = 0\nfor k in keys(d) {\n    s = s + d[k]\n}\nsay "MARK=" + str(s)\n', None),
    ("break-loop", 's = 0\nfor i in [1, 2, 3, 4] {\n    if i == 3 {\n        break\n    }\n    s = s + i\n}\nsay "MARK=" + str(s)\n', None),
    ("return-void", 'func noop() {\n    return\n}\nnoop()\nsay "MARK=void"\n', None),
    ("member-type", 'v = [1]\nsay "MARK=" + v.type\n', None),
    # 这个方言里 repeat 是「计数循环」、do/until 才是「至少一次」——
    # `repeat { } until cond` 两种写法都不存在(C 前端报 expected '':'')。
    ("repeat-count", 'i = 0\nrepeat 3 {\n    i = i + 1\n}\nsay "MARK=" + str(i)\n', None),
    ("do-until", 'i = 0\ndo {\n    i = i + 1\n} until i == 3\nsay "MARK=" + str(i)\n', None),
    ("continue-loops", 's = 0\ni = 0\nwhile i < 4 {\n    i = i + 1\n    if i == 2 { continue }\n    s = s + i\n}\nfor x in [1, 2, 3, 4] {\n    if x == 2 { continue }\n    s = s + x\n}\ni = 0\nrepeat 4 {\n    i = i + 1\n    if i == 2 { continue }\n    s = s + i\n}\ni = 0\ndo {\n    i = i + 1\n    if i == 2 { continue }\n    s = s + i\n} until i == 4\nfor x in range(1, 5) {\n    if x == 2 { continue }\n    s = s + x\n}\nsay "MARK=" + str(s)\n', None),
    ("for-range-sugar", 's = 0\nfor x in 1..5 {\n    s = s + x\n}\nfor y in 5..1..-2 {\n    s = s + y\n}\nfor z in -2..2 {\n    s = s + z\n}\nsay "MARK=" + str(s)\n', None),
    ("range-single-arg", 's = 0\nfor x in range(5) {\n    s = s + x\n}\nsay "MARK=" + str(s)\n', None),
    ("throw-uncaught", 'say "MARK=before"\nthrow "boom"\nsay "after"\n', None),
    ("yield-statement", 'say "MARK=before"\nyield\nsay "MARK=after"\n', None),
    ("yield-in-loop", 'i = 0\nwhile i < 3 {\n    i = i + 1\n    yield\n    if i == 2 { break }\n    say "MARK=" + str(i)\n}\nsay "MARK=end"\n', None),
    ("restart-thread", 'thread worker_r:() {\n    say "MARK=worker"\n}\nrestart worker_r\nstop all\n', None),
    ("member-meta", 'a = [1, 2]\nb = 3\nsay a.type\nsay a.range\nsay a.float\nsay a.str\nsay a.bool\nsay a.declared\nsay b.int\nsay b.range\nsay b.type\nsay "MARK=end"\n', None),
    ("unless-else", 'unless false {\n    say "MARK=unless"\n}\nunless true {\n    say "MARK=bad"\n} else {\n    say "MARK=else"\n}\n', None),
    ("const-decl", 'const answer = 40 + 2\nfinal label = "ok"\nsay "MARK=" + str(answer) + "," + label\n', None),
    ("const-nodef-assign", 'const k = 1\nint k\nsay "MARK=bad"\n', None),
    ("const-function", 'k = 0\nfunc make_const() {\n    const k = 5\n}\nmake_const()\nsay "MARK=" + str(k)\n', None),
    ("const-function-undeclared", 'func make_const() {\n    const k = 5\n}\nmake_const()\nsay "MARK=" + str(k)\n', None),
    ("global-decl-undeclared", 'func set_global() {\n    global k\n    k = 5\n}\nset_global()\nsay "MARK=" + str(k)\n', None),
    ("type-decls", 'int a = 1\nfloat b = 2.5\nstr s = "x"\nbool t = true\narray arr = [3, 4]\nint z\nsay "MARK=" + str(a) + "," + str(b) + "," + s + "," + str(t) + "," + str(arr[1]) + "," + str(z)\n', None),
    ("when-await", 'thread worker2:() {\n    say "MARK=w"\n}\nstart worker2\nstop all\n', None),
    ("compound-assign", 'a = 2\na += 3\na *= 2\na -= 1\na /= 3\na++\na--\nsay "MARK=" + str(a)\narr = [1, 2]\narr[0] += 4\nsay "MARK=" + str(arr[0]) + "," + str(arr[1])\n', None),
    ("member-meta-container-int", 'a = [1, 2]\nsay "MARK=" + str(a.int)\n', None),
    ("membership-in", 't = [1, 2, 3]\nsay "MARK=" + str(2 in t)\n', None),
    ("in-precedence", 'say "MARK=" + str(1 + 2 in [3]) + "," + str(not 1 in [true, 2])\n', None),
    ("interval-literals", 'a = [1~5]\nb = (1~5]\nc = [1~5)\nd = (1~5)\ne = [~5]\nf = [5~]\ng = [~]\nh = [1~]\nsay "MARK=" + str(a) + "|" + str(b) + "|" + str(c) + "|" + str(d)\nsay "MARK=" + str(e) + "|" + str(f) + "|" + str(g) + "|" + str(h)\nsay "MARK=" + str(0 in e) + "," + str(5 in f) + "," + str(4 in b) + "," + str(4 in c) + "," + str(5 in c)\nsay "MARK=" + str(5 in [1~5]) + "," + str(4 in (1~5]) + "," + str(5.0 in (1~5)) + "," + str(5.5 in [5~])\nneg = -2 in Z-(~5)\nsay "MARK=" + str(neg)\nsay "MARK=" + str(2 in Z+[1~]) + "," + str(3 in Float2(3~10)) + "," + str(2.5 in (Float1(2.5~5)))\ntype Positive = [1~100]\nsay "MARK=" + str(42 in Positive) + "," + str(0 in Positive)\n', None),
    ("type-set-literal", 'type small = 1, 2, 3\nsay "MARK=" + str(small)\n', None),
    ("with-scope", 'with scope: "entity" {\n    say "MARK=ok"\n}\n', None),
    ("type-basic", 'type nums = [1, 2, 3]\nsay "MARK=" + str(nums)\n', None),
    ("case-basic", 'n = 2\ncase n {\n    1: say "MARK=no"\n    2: say "MARK=two"\n    else: say "MARK=other"\n}\n', None),
    ("case-compare", 'n = 3\ncase n {\n    1, 2: { say "MARK=small" }\n    < 5: { say "MARK=lt5" }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-in", 's = [1, 2, 3]\ncase 2 {\n    1, 9: { say "MARK=no" }\n    in s: { say "MARK=in" }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-collection-patterns", 'type Positive = [1~100]\ncase 42 {\n    in Positive: say "MARK=positive=" + str(42)\n    _: say "MARK=other=" + str(0)\n}\ncase 7 {\n    in [0~10]: say "MARK=range=" + str(7)\n    _: say "MARK=range-other=" + str(0)\n}\ncase 999 {\n    in Positive: say "MARK=bad=" + str(999)\n    _: say "MARK=wildcard=" + str(999)\n}\n', None),
    ("case-match", 'case "abc123" {\n    match "^[a-z]+[0-9]+$": { say "MARK=match" }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-wildcard", 'n = 7\ncase n {\n    1: { say "MARK=one" }\n    _: { say "MARK=any" }\n}\n', None),
    ("case-guard", 'n = 1\ncase n {\n    1 as v | v > 0: { say "MARK=" + str(v) }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-guard-bind", 'n = 5\ncase n {\n    x | x > 3: { say "MARK=" + str(x) }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-guard-comma", 'n = 5\ncase n {\n    1 as v | v > 0: { say "MARK=one" }\n    x | x > 3, x < 10: { say "MARK=" + str(x) }\n    else: { say "MARK=other" }\n}\n', None),
    ("recorded-basic", 'recorded hp = 10\nsay "MARK=" + str(hp)\n', None),
    ("record-basic", 'record hp = 10\nsay "MARK=" + str(hp)\n', None),
    ("record-tags-meta", 'record hp = 10, store: "local", scope: "entity", merge: "sum"\nm = record_get("hp")\nsay "MARK=" + str(m["store"]) + "," + str(m["scope"]) + "," + str(m["merge"]) + "," + str(hp)\n', None),
    ("with-tags-meta", 'with scope: "entity", store: "both", merge: "sum" {\n    hp = 10\n}\nm = record_get("hp")\nsay "MARK=" + str(m["store"]) + "," + str(m["scope"]) + "," + str(m["merge"]) + "," + str(hp)\n', None),
    ("assign-paren-tags", 'x = 5 (store: "both", scope: "entity", merge: "sum")\nm = record_get("x")\nsay "MARK=" + str(m["store"]) + "," + str(m["scope"]) + "," + str(m["merge"]) + "," + str(x)\n', None),
    ("with-tags-nested", 'with scope: "entity", store: "both", merge: "sum" {\n    with store: "local" {\n        w = 4\n    }\n    v = 5\n}\nmw = record_get("w")\nmv = record_get("v")\nsay "MARK=" + str(mw["store"]) + "," + str(mw["scope"]) + "," + str(mw["merge"])\nsay "MARK=" + str(mv["store"]) + "," + str(mv["scope"]) + "," + str(mv["merge"])\n', None),
    ("with-tags-implicit-decl", 'with scope: "entity", store: "both", merge: "sum" {\n    int z\n    z = 7\n    int y\n    y = 3\n}\nmz = record_get("z")\nmy = record_get("y")\nsay "MARK=" + str(mz["store"]) + "," + str(mz["scope"]) + "," + str(mz["merge"]) + "," + str(z)\nsay "MARK=" + str(my["store"]) + "," + str(my["scope"]) + "," + str(my["merge"]) + "," + str(y)\n', None),
    ("record-tags-already", 'record x = 1, store: "local"\nx = 5 (store: "both")\nrecord x = 2, store: "both"\nm = record_get("x")\nsay "MARK=" + str(m["store"]) + "," + str(m["scope"]) + "," + str(m["merge"]) + "," + str(x)\n', None),
    ("record-tags-invalid", 'record a = 1, store: "garbage", scope: "planet", merge: "max"\nb = 2 (store: "local", store: "both")\nwith scope: "ent" + "ity", merge: "sum" {\n    c = 3\n}\nma = record_get("a")\nmb = record_get("b")\nmc = record_get("c")\nsay "MARK=" + str(ma["store"]) + "," + str(ma["scope"]) + "," + str(ma["merge"])\nsay "MARK=" + str(mb["store"]) + "," + str(mb["scope"]) + "," + str(mb["merge"])\nsay "MARK=" + str(mc["store"]) + "," + str(mc["scope"]) + "," + str(mc["merge"])\n', None),
    ("record-default-store", 'record default store = "both"\nx = 1 (store: "both", merge: "sum")\ny = 2 (store: "server", merge: "other")\nm = record_get("x")\nn = record_get("y")\nsay "MARK=" + str(m["store"]) + "," + str(m["merge"]) + "|" + str(n["store"]) + "," + str(n["merge"])\n', None),
    ("with-tags-in-function", 'func f() {\n    with scope: "entity", store: "both" {\n        x = 5\n    }\n    return x\n}\nsay "MARK=" + str(f())\n', None),
    ("assign-tags-index", 'arr = [1, 2]\narr[0] = 5 (store: "both", scope: "entity", merge: "sum")\nsay "MARK=" + str(arr[0]) + "," + str(arr[1])\n', None),
    ("declare-basic", 'declare { mem 1MB; threads 2; time 10ms; inst 1M; vram 2MB }\nu = usage()\nsay "MARK=" + str(u["mem_limit"]) + "," + str(u["threads_limit"]) + "," + str(u["time_limit"]) + "," + str(u["inst_limit"])\n', None),
    ("block-basic", 'func f() {\n    block Foo {\n        a = 1\n    }\n}\nsay "MARK=ok"\n', None),
    ("tag-basic", 'tag grp item1, item2\nsay "MARK=" + str(tag_count("grp")) + "," + str(tagged("grp"))\n', None),
    ("case-else-guard", 'n = 7\ncase n {\n    1: { say "MARK=one" }\n    else | n > 5: { say "MARK=big" }\n    else: { say "MARK=other" }\n}\n', None),
    ("case-else-guard-fallthrough", 'n = 7\ncase n {\n    else | n > 10: { say "MARK=one" }\n    else: { say "MARK=other" }\n}\ncase n {\n    else | n > 10: { say "MARK=two" }\n    else | n > 5: { say "MARK=big" }\n    else: { say "MARK=last" }\n}\n', None),
    ("single-body", 'n = 0\nif true n = 1 else n = 2\nwhile n < 3 n = n + 1\nfor i in 0..2 n = n + i\nrepeat 2 n = n + 1\ndo n = n + 1 until n >= 6\nsay "MARK=" + str(n)\n', None),
    ("try-catch-trigger", 'say "MARK=begin"\ntry {\n    say "body"\n    throw "boom"\n    say "never"\n} catch (e) {\n    say "catch=" + e\n} finally {\n    say "finally"\n}\nsay "MARK=end"\n', None),
    ("try-catch-not-triggered", 'try {\n    say "body"\n} catch (e) {\n    say "bad"\n} finally {\n    say "finally"\n}\nsay "MARK=done"\n', None),
    ("try-finally-return", 'func f() {\n    try {\n        say "try"\n        return 7\n    } finally {\n        say "finally"\n    }\n}\nsay "MARK=" + str(f())\n', None),
    ("try-rethrow-order", 'try {\n    try {\n        throw "inner"\n    } finally {\n        say "inner-finally"\n    }\n} catch (e) {\n    say "caught=" + e\n} finally {\n    say "outer-finally"\n}\ntry {\n    try {\n        throw "a"\n    } catch (e) {\n        say "catch-a"\n        throw "b"\n    } finally {\n        say "not-run"\n    }\n} catch (e) {\n    say "outer2=" + e\n}\nsay "MARK=done"\n', None),
    ("try-bare-swallow", 'try {\n    say "body"\n    throw "x"\n}\nsay "after"\ntry {\n    throw "y"\n} catch {\n    say "caught-no-var"\n}\nsay "MARK=done"\n', None),
    ("case-try-result", 'r = ok(5)\ne = err("boom")\ncase try r {\n    err(x): say "MARK=bad"\n    ok(v): say "MARK=ok=" + str(v)\n}\ncase try e {\n    ok(v): say "MARK=bad"\n    err("nope"): say "MARK=bad2"\n    err("boom"): say "MARK=err"\n}\ncase try e {\n    err: say "MARK=bare-err"\n}\ncase try r {\n    ok(): say "MARK=empty-ok"\n}\ncase try r {\n    ok(v) | v > 10: say "MARK=bad"\n    else: say "MARK=guard=" + str(v)\n}\ncase try r {\n    ok(_): say "MARK=wild"\n}\n', None),
    ("case-try-edges", 'r = ok(5)\ncase try r {\n    else: say "MARK=else"\n    ok(v): say "MARK=bad-ok"\n}\ncase try r {\n    _: say "MARK=bad-wild"\n    ok(v): say "MARK=after-underscore"\n}\ncase try r {\n    err("x"): say "MARK=bad-err"\n    ok(v): say "MARK=payload"\n}\ntry {\n    case try r {\n        ok(v): throw "inner"\n    }\n} catch (x) {\n    say "MARK=caught=" + x\n} finally {\n    say "MARK=finally"\n}\nn = 0\nfunc nextres() {\n    global n\n    n = n + 1\n    return ok(n)\n}\ncase try nextres() {\n    ok(v): say "MARK=once=" + str(v) + "," + str(n)\n}\n', None),
    ("case-try-structured", 'r = ok([3, 4])\ne = err({"kind": "boom", "code": 7})\ncase try r {\n    err(d): say "MARK=bad-err"\n    ok([x, y]): say "MARK=list=" + str(x) + "," + str(y)\n}\ncase try e {\n    ok(d): say "MARK=bad-ok"\n    err({"kind": k}): say "MARK=dict=" + k\n}\ncase try r {\n    ok([a, b, c]): say "MARK=bad-len"\n    ok([p, q]): say "MARK=len-fallback=" + str(p + q)\n}\ncase try e {\n    err({"missing": m}): say "MARK=bad-key"\n    else: say "MARK=dict-fallback"\n}\nnested = err({"who": {"name": "ann"}, "ids": [7, 8]})\ncase try nested {\n    err({"who": {"name": who}, "ids": [i, j]}): say "MARK=nested=" + who + ":" + str(i + j)\n    else: say "MARK=bad-nested"\n}\nlit = ok([1, 2])\ncase try lit {\n    ok([1, 9]): say "MARK=bad-lit"\n    ok([a, 2]): say "MARK=lit=" + str(a)\n    else: say "MARK=lit-fallback"\n}\n', None),
    ("case-dict-structured", 'd = {"kind": "user", "meta": {"id": 7, "inner": {"tag": "x"}}}\ncase d {\n    {"kind": "nope", "meta": {"id": 7, "inner": {"tag": "x"}}}: { say "MARK=bad-kind" }\n    {"kind": "user", "meta": {"id": 7, "inner": {"tag": t}}}: { say "MARK=dict=" + t }\n    else: { say "MARK=other1" }\n}\ncase d {\n    {"missing": x}: { say "MARK=bad-missing" }\n    else: { say "MARK=missing-fallback" }\n}\ncase d {\n    {"kind": k, "meta": {"id": 7, "inner": {"nope": 1}}}: { say "MARK=bad-deep" }\n    {"kind": k, "meta": {"id": 7, "inner": {"tag": "y"}}}: { say "MARK=bad-lit" }\n    else: { say "MARK=deep-fallback" }\n}\ncase d {\n    {"kind": k, "meta": {"id": 7, "inner": {"tag": "x"}}}: { say "MARK=top=" + k }\n    else: { say "MARK=other2" }\n}\n', None),
    ("case-list-structured", 'xs = [1, 2, 3]\ncase xs {\n    [a, b]: { say "MARK=bad-len" }\n    [x, y, 3]: { say "MARK=list=" + str(x + y) }\n    else: { say "MARK=other1" }\n}\ncase xs {\n    [a, 2, 9]: { say "MARK=bad-lit" }\n    [a, 2, b]: { say "MARK=lit=" + str(a + b) }\n    else: { say "MARK=lit-fallback" }\n}\ncase xs {\n    [p, q]: { say "MARK=bad-len2" }\n    [p, 9, q]: { say "MARK=bad-lit2" }\n    else: { say "MARK=fallback" }\n}\npair = [[4, 5], 6]\ncase pair {\n    [[a, b], c]: { say "MARK=nlist=" + str(a + b + c) }\n    else: { say "MARK=bad-nlist" }\n}\nmixed = [{"a": [7, 8]}]\ncase mixed {\n    [{"a": [p, q]}]: { say "MARK=nested=" + str(p + q) }\n    else: { say "MARK=bad-nested" }\n}\n', None),
    ("concat-all-string", 'say "MARK=" + "a\\\\n" + "b" + "c"\n', None),
    ("global-int-roundtrip", 'int x = 7\nx = 9\nsay "MARK=" + str(x)\n', None),
    ("minmax-scalar", 'say "MARK=" + str(min(42)) + "," + str(max(1.5)) + "," + str(min(true)) + "," + str(max("x"))\n', None),
    ("empty-containers", 'say "MARK=" + str([]) + "," + str({})\n', None),
]

LIBX = 'func libx_value() {\n    return 41\n}\n'

EXPECTED_OUTPUT = {
    "record-tags-meta": "MARK=1,1,1,10",
    "with-tags-meta": "MARK=3,1,1,10",
    "assign-paren-tags": "MARK=3,1,1,5",
    "with-tags-nested": "MARK=1,0,0\nMARK=3,1,1",
    "with-tags-implicit-decl": "MARK=3,1,1,7\nMARK=3,1,1,3",
    "record-tags-already": "MARK=1,0,0,2",
    "record-tags-invalid": "MARK=0,0,0\nMARK=3,0,0\nMARK=0,0,1",
    "record-default-store": "MARK=3,1|2,0",
    "with-tags-in-function": "MARK=5",
    "assign-tags-index": "MARK=5,2",
    "interval-literals": "MARK=set(R interval)|set(R interval)|set(R interval)|set(R interval)\nMARK=set(R interval)|set(R interval)|set(R interval)|set(R interval)\nMARK=true,true,true,true,false\nMARK=true,true,false,true\nMARK=true\nMARK=true,false,false\nMARK=true,false",
    "case-collection-patterns": "MARK=positive=42\nMARK=range=7\nMARK=wildcard=999",
    "case-else-guard": "MARK=big",
    "case-else-guard-fallthrough": "MARK=other\nMARK=big",
    "case-try-result": "MARK=ok=5\nMARK=err\nMARK=bare-err\nMARK=empty-ok\nMARK=guard=5\nMARK=wild",
    "case-try-edges": "MARK=else\nMARK=after-underscore\nMARK=payload\nMARK=caught=inner\nMARK=finally\nMARK=once=1,1",
    "case-try-structured": "MARK=list=3,4\nMARK=dict=boom\nMARK=len-fallback=7\nMARK=dict-fallback\nMARK=nested=ann:15\nMARK=lit=1",
    "case-dict-structured": "MARK=dict=x\nMARK=missing-fallback\nMARK=deep-fallback\nMARK=top=user",
    "case-list-structured": "MARK=list=3\nMARK=lit=4\nMARK=fallback\nMARK=nlist=15\nMARK=nested=15",
    "concat-all-string": "MARK=a\\nbc",
    "string-index-get": "MARK=b",
    "global-int-roundtrip": "MARK=9",
    "minmax-scalar": "MARK=nil,nil,nil,nil",
    "empty-containers": "MARK=[],{}",
}

EXPECT_FAIL = {
    "const-nodef-assign": {"rc": 1, "needle": "Error: cannot assign to const/final 'k'"},
}

EXPECTED_DIFFER = {
    "member-meta-container-int": "int(array) is a route-local pool slot that depends on prior VM allocations (fresh VM 1 vs compiler-hosted run (observed 80/81/157)); not a lowering defect",
    "const-function-undeclared": "C compiles main before functions; a read of an unresolved global name compiles to LOAD_GLOBAL -1 (nil), while selfhost interns globals on lookup, so the function-level const store is visible. Same global-resolution ordering gap as global-decl-undeclared, not a const lowering defect",
    "global-decl-undeclared": "C compiles main before functions; a read of an unresolved global name compiles to LOAD_GLOBAL -1 (nil), while selfhost interns globals on lookup, so the global statement's store is visible. Pre-existing global-resolution ordering gap, not caused by const or globals",
}


def run(cmd: list[str], cwd: str, timeout: float) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="backslashreplace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, "<timeout>"
    out = "\n".join(
        line for line in p.stdout.splitlines() if not line.startswith(BANNER_PREFIXES)
    )
    return p.returncode, out


def run_streams(cmd: list[str], cwd: str, timeout: float) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, errors="backslashreplace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", ""
    return p.returncode, p.stdout, p.stderr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", default="build/inimerse")
    ap.add_argument("--timeout", type=float, default=20.0)
    args = ap.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    binary = args.bin if os.path.isabs(args.bin) else os.path.join(repo, args.bin)
    compiler = os.path.join(repo, "selfhost", "compiler.im")

    counts = {"same": 0, "differ": 0, "c-fails": 0, "sh-fails": 0, "skip": 0, "expected-differ": 0}
    expected_output_ok = True
    import shutil
    with tempfile.TemporaryDirectory(prefix="dec-constructs-") as tmp:
        # The self-hosted compiler chdirs to its own script directory; run a
        # copy so record persistence (save.dat) stays inside the temp dir and
        # never dirties the work tree.
        sh_dir = os.path.join(tmp, "selfhost")
        os.makedirs(sh_dir)
        for _name in ("compiler.im", "lexer.im", "parser.im"):
            shutil.copy2(os.path.join(repo, "selfhost", _name), os.path.join(sh_dir, _name))
        compiler = os.path.join(sh_dir, "compiler.im")
        with open(os.path.join(tmp, "libx.im"), "w", encoding="utf-8") as fh:
            fh.write(LIBX)
        for name, src, _note in PROBES:
            path = os.path.join(tmp, name.replace(" ", "_") + ".im")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(src)
            rc_c, out_c = run([binary, path], tmp, args.timeout)
            rc_s, out_s = run([binary, compiler, path], tmp, args.timeout)
            if name == "record-basic":
                def _read(p):
                    return open(p, encoding="utf-8").read().strip() if os.path.exists(p) else "missing"
                persist_c, persist_s = _read(os.path.join(tmp, "save.dat")), _read(os.path.join(sh_dir, "save.dat"))
                for _p in (os.path.join(tmp, "save.dat"), os.path.join(sh_dir, "save.dat")):
                    if os.path.exists(_p):
                        os.remove(_p)
            if name in EXPECT_FAIL:
                spec = EXPECT_FAIL[name]
                ok_c = rc_c == spec["rc"] and spec["needle"] in out_c
                ok_s = rc_s == spec["rc"] and spec["needle"] in out_s
                verdict = "same" if ok_c and ok_s else ("c-fails" if not ok_c else "sh-fails")
                print(f"failure-probe {name}: C_rc={rc_c} SH_rc={rc_s} needle={'ok' if ok_c and ok_s else 'MISSING'} status={'pinned' if ok_c and ok_s else 'UNEXPECTED'}")
            elif "MARK=" not in out_c:
                verdict = "c-fails"
            elif rc_s == 124:
                verdict = "sh-fails"
            elif rc_c == rc_s and out_c == out_s:
                verdict = "same"
            elif rc_c != rc_s or "MARK=" not in out_s:
                verdict = "sh-fails"
            else:
                verdict = "differ"
            if verdict == "differ" and name in EXPECTED_DIFFER:
                verdict = "expected-differ"
            counts[verdict] += 1
            print(f"construct {name}: {verdict}")
            if name in EXPECTED_OUTPUT:
                exp = EXPECTED_OUTPUT[name]
                ok = out_c == exp and out_s == exp
                expected_output_ok = expected_output_ok and ok
                print(f"expected-output {name}: C={out_c!r} SH={out_s!r} expected={exp!r} status={'ok' if ok else 'UNEXPECTED'}")
            if verdict != "same":
                print(f"  C  rc={rc_c} out={out_c!r}")
                print(f"  SH rc={rc_s} out={out_s!r}")
                if verdict == "expected-differ":
                    print(f"  why: {EXPECTED_DIFFER[name]}")
            if name == "member-meta":
                meta_path = path
        # Pin the warning's stream difference: C emits .int's deprecation on
        # stderr, while the self-hosted compiler reaches only `say` (stdout).
        rc_c, out_c, err_c = run_streams([binary, meta_path], tmp, args.timeout)
        rc_s, out_s, err_s = run_streams([binary, compiler, meta_path], tmp, args.timeout)
        warn = "warning: x.int is deprecated, use int(x)"
        c_ok = rc_c == 0 and warn in err_c and warn not in out_c
        s_ok = rc_s == 0 and warn in out_s and warn not in err_s
        print("stream-diff member-meta-int: C=stderr SH=stdout status={}".format("pinned" if c_ok and s_ok else "UNEXPECTED"))
        if not (c_ok and s_ok):
            print(f"  C  rc={rc_c} stdout_has={warn in out_c} stderr_has={warn in err_c}")
            print(f"  SH rc={rc_s} stdout_has={warn in out_s} stderr_has={warn in err_s}")
        rec_ok = persist_c == '{"hp":10}' and persist_s == '{"hp":10}'
        print("record-persistence: C={} SH={} status={}".format(
            persist_c, persist_s, "matched" if rec_ok else "UNEXPECTED"))
        if not rec_ok:
            print("  expected C=SH={\"hp\":10} (nested vm_exec must isolate record_meta/record_names)")
        del tmp
    print(
        "dec-constructs: probes={} same={} differ={} c-fails={} sh-fails={} expected-differ={}".format(
            len(PROBES), counts["same"], counts["differ"], counts["c-fails"], counts["sh-fails"], counts["expected-differ"]
        )
    )
    return 0 if counts["same"] + counts["expected-differ"] == len(PROBES) and c_ok and s_ok and rec_ok and expected_output_ok else 1


if __name__ == "__main__":
    sys.exit(main())
