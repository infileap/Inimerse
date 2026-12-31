#!/usr/bin/env python3
"""Regression probe for the comment-marker options (--show-markers / --lang).

Covers: default off (unchanged output and exit code), comments vs strings/code,
all five markers, en and zh labels, direct / run / compile subcommands, options
after the subcommand and after the file, invalid language, missing input, and
that marker output never enters compiled .inim bytes.
"""
import hashlib
import os
import subprocess
import sys
import tempfile

EN = [
    "To Do: alpha",
    "To Improve: beta",
    "Author: gamma",
    "Version: 0.1",
    "Profile: fast",
    "To Do: hidden",
]
ZH = [
    "\u5f85\u5b9e\u73b0\uff1aalpha",
    "\u5f85\u6539\u8fdb\uff1abeta",
    "\u4f5c\u8005\uff1agamma",
    "\u7248\u672c\uff1a0.1",
    "\u6027\u80fd\u5206\u6790\uff1afast",
    "\u5f85\u5b9e\u73b0\uff1ahidden",
]
BAD = ["string only", "string hash"]

SOURCE = """# @to do alpha
// @to improve beta
#[ @author gamma
@version 0.1
@profile fast ]
say "ok"
s = "@to do string only"
h = '# @author string hash'
// @to do hidden
"""


def run(exe, args, cwd):
    proc = subprocess.run([exe] + args, cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


def marker_lines(stdout, labels):
    return [line for line in stdout.splitlines() if line.startswith(labels)]


def main():
    exe = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="markers-options-") as tmp:
        src = os.path.join(tmp, "probe.im")
        with open(src, "w", encoding="utf-8") as f:
            f.write(SOURCE)
        before = hashlib.sha256(open(src, "rb").read()).hexdigest()

        # 1. Default off: no marker output anywhere, exit code unchanged.
        for args in ([src], ["run", src], ["--lang", "zh", src]):
            rc, out, err = run(exe, args, tmp)
            expect(rc == 0, f"default-off {args}: rc={rc} err={err!r}")
            expect("ok" in out, f"default-off {args}: script did not run: {out!r}")
            expect("To Do" not in out and "\u5f85\u5b9e\u73b0" not in out,
                   f"default-off {args}: marker leaked: {out!r}")

        # 2. English labels, only comments; strings are ignored.
        rc, out, err = run(exe, ["--show-markers", src], tmp)
        expect(rc == 0, f"en --show-markers: rc={rc} err={err!r}")
        expect(marker_lines(out, tuple(EN)) == EN,
               f"en labels wrong: {out!r}")
        for bad in BAD:
            expect(bad not in out, f"string/code marker leaked: {bad!r} in {out!r}")

        # 3. Chinese labels, both option orders and after the file/subcommand.
        for args in (
            ["--show-markers", "--lang", "zh", src],
            ["--lang", "zh", "--show-markers", src],
            [src, "--show-markers", "--lang", "zh"],
            ["run", "--show-markers", "--lang", "zh", src],
            ["run", src, "--show-markers", "--lang", "zh"],
        ):
            rc, out, err = run(exe, args, tmp)
            expect(rc == 0, f"zh {args}: rc={rc} err={err!r}")
            expect(marker_lines(out, tuple(ZH)) == ZH,
                   f"zh labels wrong for {args}: {out!r}")
            expect("To Do:" not in out, f"en label in zh run {args}: {out!r}")

        # 4. Compile subcommand option loop: markers on stdout, never in .inim.
        out_inim = os.path.join(tmp, "probe.inim")
        for args in (
            ["compile", "--show-markers", "--lang", "zh", src, out_inim],
            ["compile", src, out_inim, "--show-markers", "--lang", "zh"],
        ):
            if os.path.exists(out_inim):
                os.unlink(out_inim)
            rc, out, err = run(exe, args, tmp)
            expect(rc == 0, f"compile {args}: rc={rc} err={err!r}")
            expect(marker_lines(out, tuple(ZH)) == ZH,
                   f"compile markers wrong {args}: {out!r}")
            data = open(out_inim, "rb").read()
            expect(len(data) > 0, f"compile produced empty output for {args}")
            for needle in (b"To Do:", "待实现".encode("utf-8"), b"@to do alpha"):
                expect(needle not in data,
                       f"marker text polluted bytecode for {args}: {needle!r}")

        # 4b. AOT packaging path: markers print while packaging, and the
        # packaged executable still runs the script.
        aot_out = os.path.join(tmp, "probe.aot")
        rc, out, err = run(exe, ["compile", "--aot", "--show-markers",
                                 "--lang", "zh", src, aot_out], tmp)
        expect(rc == 0, f"AOT compile: rc={rc} err={err!r}")
        expect(marker_lines(out, tuple(ZH)) == ZH,
               f"AOT markers wrong: {out!r}")
        expect(os.path.getsize(aot_out) > 0, "AOT compile produced empty output")
        rc2, out2, err2 = run(aot_out, [], tmp)
        expect(rc2 == 0 and "ok" in out2,
               f"AOT executable failed: rc={rc2} out={out2!r} err={err2!r}")

        # 5. Missing input and invalid language.
        rc, out, err = run(exe, ["--show-markers"], tmp)
        expect(rc == 2 and "markers: no input file" in err,
               f"missing input: rc={rc} err={err!r}")
        rc, out, err = run(exe, ["--show-markers", "--lang", "fr", src], tmp)
        expect(rc == 2 and "--lang expects en|zh" in err,
               f"invalid lang: rc={rc} err={err!r}")

        # 6. Help text lists the documented run/compile controls.
        rc, out, err = run(exe, ["--help"], tmp)
        expect(rc == 0 and "Usage:" in out, f"--help: rc={rc} out={out!r}")
        for opt in ("--desugar", "--show-markers", "--lang", "--safe",
                    "--limit-mem", "--abi-version", "--aot", "--reproducible"):
            expect(opt in out, f"--help missing {opt}: {out!r}")
        expect("bytecode <input.im>" in out, f"--help missing bytecode: {out!r}")

        after = hashlib.sha256(open(src, "rb").read()).hexdigest()
        expect(before == after, "the source file was modified")

    print("markers options: ok")


if __name__ == "__main__":
    main()
