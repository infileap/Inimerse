#!/usr/bin/env python3
"""Regression probe for the bytecode optimization options (-O0/-O1/-O2, --opt).

Covers: default level 0, option spellings/orders, invalid flags, wasm-target
rejection, semantics across functions/threads/try/labels, optimized compiled
artifacts, --debug-info sidecars, --aot packaging, idempotent re-optimization,
and measurable instruction changes (dump counts and constant-branch pairs).
"""
import os
import re
import subprocess
import sys
import tempfile

SOURCE = '''if 1 { say "const-true" } else { say "wrong-true" }
if 0 { say "wrong-false" } else { say "const-false" }

i = 0
total = 0
while i < 5 {
    i = i + 1
    if i == 2 { continue }
    if i == 5 { break }
    total = total + i
}
say "sum=" + str(total)

func classify(n) {
    try {
        if n < 0 { throw "neg" }
        return "ok:" + str(n)
    } catch (e) {
        say "caught " + str(e)
        return "err"
    } finally {
        say "finally"
    }
}
say classify(3)
say classify(-1)

func countdown() {
    n = 0
    again: {
        n = n + 1
        if n < 3 { to again }
    }
    return n
}
say "func-label=" + str(countdown())

thread worker {
    y = 0
    loop: {
        y = y + 1
        if y < 3 { to loop }
    }
    return y
}
start worker
join worker
say "thread-local=" + str(result_value(thread_result("worker")))

thread jumper {
    a = 1
    target: {
        a = 2
    }
    say "jumper a=" + str(a)
}
# `jumper to target` alone starts the thread at the label.  Do not race a
# preceding `start jumper` against the asynchronous jump request: otherwise
# the request can land after the thread already printed once and rewind it
# to target, yielding `jumper a=2` twice (seen under CTest parallel load).
jumper to target
join jumper

say "done"
'''

EXPECTED = """const-true
const-false
sum=8
finally
ok:3
caught neg
finally
err
func-label=3
thread-local=3
jumper a=2
done
"""

INSN = re.compile(r"^-?\d+,\d+,\d+,\d+$")


def run(exe, args, cwd):
    proc = subprocess.run([exe] + args, cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def dump(exe, level, src, cwd):
    rc, out, err = run(exe, ["--no-mods", f"-O{level}", "bytecode", src], cwd)
    expect(rc == 0, f"-O{level} bytecode dump: rc={rc} err={err!r} out={out!r}")
    ins = []
    for line in out.splitlines():
        if INSN.match(line):
            ins.append(tuple(int(x) for x in line.split(",")))
    expect(ins, f"-O{level} dump had no instructions: {out!r}")
    return ins


def main():
    exe = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="compile-opt-") as tmp:
        src = os.path.join(tmp, "probe.im")
        with open(src, "w", encoding="utf-8") as f:
            f.write(SOURCE)

        # 1. Every level and both spellings behave identically on the source.
        outputs = []
        for args in (["-O0", src], ["-O1", src], ["-O2", src],
                     ["--opt=0", src], ["--opt=1", src], ["--opt=2", src],
                     ["--opt", "2", src], ["run", "-O2", src],
                     ["-O2", "run", src]):
            rc, out, err = run(exe, ["--no-mods"] + args, tmp)
            expect(rc == 0, f"run {args}: rc={rc} err={err!r}")
            outputs.append(out)
        for out in outputs:
            expect(out == EXPECTED, f"optimized output changed: {out!r}")
        default_rc, default_out, default_err = run(exe, ["--no-mods", src], tmp)
        expect(default_rc == 0 and default_out == EXPECTED,
               f"default -O0 changed: rc={default_rc} out={default_out!r} err={default_err!r}")

        # 2. Compiled artifacts run identically; bytes differ by level.
        sizes = []
        paths = []
        for level in (0, 1, 2):
            out_inim = os.path.join(tmp, f"probe_o{level}.inim")
            rc, out, err = run(
                exe, ["--no-mods", f"-O{level}", "compile", src, out_inim], tmp)
            expect(rc == 0, f"compile -O{level}: rc={rc} err={err!r} out={out!r}")
            expect(os.path.getsize(out_inim) > 0, f"-O{level} produced empty artifact")
            rc, run_out, run_err = run(exe, ["--no-mods", out_inim], tmp)
            expect(rc == 0 and run_out == EXPECTED,
                   f"run compiled -O{level}: rc={rc} out={run_out!r} err={run_err!r}")
            sizes.append(os.path.getsize(out_inim))
            paths.append(out_inim)
        expect(sizes[0] > sizes[1] > sizes[2],
               f"artifact sizes did not shrink: {sizes}")

        # Optimization at load time is idempotent on an already optimized artifact.
        for level in (0, 1, 2):
            rc, out, err = run(exe, ["--no-mods", "-O2", paths[level]], tmp)
            expect(rc == 0 and out == EXPECTED,
                   f"re-optimize -O{level} artifact: rc={rc} out={out!r} err={err!r}")

        # 3. Dumps show real instruction changes, not just a flag.
        counts = [len(dump(exe, level, src, tmp)) for level in (0, 1, 2)]
        expect(counts[0] > counts[1] > counts[2],
               f"instruction counts did not shrink: {counts}")
        for level, ins in ((0, dump(exe, 0, src, tmp)),):
            folds = sum(1 for a, b in zip(ins, ins[1:])
                        if a[0] == 1 and b[0] in (25, 26) and a[1] == b[1])
            expect(folds >= 2, f"-O0 should expose constant branches, folds={folds}")
        for level in (1, 2):
            ins = dump(exe, level, src, tmp)
            folds = sum(1 for a, b in zip(ins, ins[1:])
                        if a[0] == 1 and b[0] in (25, 26) and a[1] == b[1])
            expect(folds == 0, f"-O{level} left constant branches, folds={folds}")

        # 4. Debug sidecars are still emitted for optimized bytecode.
        dbg_out = os.path.join(tmp, "probe_dbg.inim")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", "--debug-info", src, dbg_out], tmp)
        expect(rc == 0, f"compile --debug-info -O2: rc={rc} err={err!r}")
        dbg = open(dbg_out + ".dbg", encoding="utf-8", errors="replace").read()
        expect("# block: main" in dbg and "# symbols" in dbg,
               f"debug sidecar missing blocks: {dbg[:200]!r}")
        dl = open(dbg_out + ".debug_line", "rb").read()
        expect(dl[4:6] == bytes([5, 0]) and len(dl) > 20,
               f"debug_line header invalid: {dl[:8]!r}")
        rc, run_out, run_err = run(exe, ["--no-mods", dbg_out], tmp)
        expect(rc == 0 and run_out == EXPECTED,
               f"run debug artifact: rc={rc} out={run_out!r} err={run_err!r}")

        # 5. AOT packaging embeds optimized bytecode and still executes.
        aot_out = os.path.join(tmp, "probe_o2.aot")
        rc, out, err = run(
            exe, ["--no-mods", "-O2", "compile", "--aot", src, aot_out], tmp)
        expect(rc == 0, f"AOT compile -O2: rc={rc} err={err!r} out={out!r}")
        rc, run_out, run_err = run(aot_out, [], tmp)
        expect(rc == 0 and run_out == EXPECTED,
               f"run AOT artifact: rc={rc} out={run_out!r} err={run_err!r}")

        # 6. Invalid arguments fail loudly; wasm rejects non-default optimization.
        for args in (["-O3", src], ["-O9", src], ["--opt=3", src],
                     ["--opt=abc", src], ["-O", src], ["--opt"]):
            rc, out, err = run(exe, ["--no-mods"] + args, tmp)
            expect(rc == 2, f"invalid {args}: rc={rc} out={out!r} err={err!r}")
            expect("optimization level" in err or "--opt expects 0, 1 or 2" in err,
                   f"invalid {args}: unclear error {err!r}")
        rc, out, err = run(
            exe, ["--no-mods", "-O1", "compile", "--abi-target", "wasm",
                  src, os.path.join(tmp, "w.wasm")], tmp)
        expect(rc == 2 and "wasm target" in err,
               f"-O1 wasm target: rc={rc} out={out!r} err={err!r}")

        # 7. Help advertises the optimization option.
        rc, out, err = run(exe, ["--help"], tmp)
        expect(rc == 0, f"--help: rc={rc} err={err!r}")
        expect("-O0|-O1|-O2|--opt=0|1|2" in out, f"help lacks -O: {out!r}")

    print("compile opt: ok")


if __name__ == "__main__":
    main()
