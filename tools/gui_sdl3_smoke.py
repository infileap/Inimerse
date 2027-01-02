#!/usr/bin/env python3
"""Smoke test for the optional SDL3 GUI backend (INIMERSE_GUI_SDL3=ON).

This is a tool-layer check, not a CTest, so the default CTest count and the
repository governance baseline stay untouched when the option is OFF.

It runs:
  1. examples/scripts/canvas_demo.im with SDL_VIDEODRIVER=dummy and requires
     the script to print "canvas-demo-ok".  The same demo is also run with
     the offscreen driver so the real Renderer path (canvas sprite, shapes)
     is exercised, including a clean exit.
  2. A generated basic script (window, rect/frame/circle, CJK text, missing
     image tolerated, software canvas, screenshot, gui_wait auto-close)
     under SDL_VIDEODRIVER=offscreen (falling back to X11 when DISPLAY is
     available).  It asserts the expected output, a valid BMP snapshot and
     that several distinct colours were actually rendered.

Usage:
    python3 tools/gui_sdl3_smoke.py [--inimerse build-gui/inimerse]
        [--lib-dir /path/to/gui-toolchain/usr/lib/x86_64-linux-gnu]
        [--keep-temp] [--verbose]

LD_LIBRARY_PATH is extended with --lib-dir (or INIMERSE_SDL_LIBDIR, or the
default $HOME/.local/gui-toolchain/usr/lib/x86_64-linux-gnu when it exists)
so the engine finds the unpacked SDL3 shared libraries.
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_LIB_DIR = (
    Path.home() / ".local/gui-toolchain/usr/lib/x86_64-linux-gnu"
)


def toolchain_lib_dir(arg: str | None) -> str | None:
    if arg:
        return arg
    env = os.environ.get("INIMERSE_SDL_LIBDIR")
    if env:
        return env
    if DEFAULT_LIB_DIR.is_dir():
        return str(DEFAULT_LIB_DIR)
    return None


def base_env(lib_dir: str | None) -> dict[str, str]:
    env = dict(os.environ)
    if lib_dir:
        old = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = lib_dir + (":" + old if old else "")
    # Keep the test independent of any inherited GUI auto-close/snapshot
    # settings; each case sets what it needs explicitly.
    env.pop("INIMERSE_GUI_AUTOCLOSE_MS", None)
    env.pop("INIMERSE_GUI_SNAPSHOT", None)
    env.pop("INIMERSE_GUI_FONT", None)
    return env


def run_case(
    inimerse: Path,
    script: Path,
    env: dict[str, str],
    timeout: int,
    label: str,
    verbose: bool,
) -> tuple[int, str]:
    cmd = [str(inimerse), str(script)]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        print(f"FAIL {label}: timed out after {timeout}s")
        if out:
            print(textwrap.indent(out[-2000:], "    "))
        return 124, out
    if verbose:
        print(f"--- {label} (exit {proc.returncode}) ---")
        print(proc.stdout)
    return proc.returncode, proc.stdout


def check_bmp(path: Path) -> str | None:
    if not path.is_file():
        return f"snapshot not created at {path}"
    data = path.read_bytes()
    if len(data) < 54 or data[:2] != b"BM":
        return "snapshot is not a BMP file"
    off = struct.unpack_from("<I", data, 10)[0]
    width, height = struct.unpack_from("<ii", data, 18)
    bpp = struct.unpack_from("<H", data, 28)[0] // 8
    if width != 320 or abs(height) != 200:
        return f"unexpected snapshot size {width}x{height}"
    if bpp not in (3, 4):
        return f"unexpected BMP depth {bpp * 8}"
    row = ((width * bpp + 3) // 4) * 4
    colors: set[bytes] = set()
    for y in range(0, abs(height), 3):
        base = off + y * row
        for x in range(0, width, 3):
            px = data[base + x * bpp : base + x * bpp + 3]
            if len(px) == 3:
                colors.add(px)
    if len(colors) < 8:
        return f"only {len(colors)} distinct colours rendered; expected shapes/text"
    return None


BASIC_SCRIPT = r'''
window(320, 200, "Inimerse SDL3 smoke")
gui_background(gui_color_rgb(20, 30, 40))
gui_rect(10, 10, 100, 60, gui_color_rgb(200, 80, 60))
gui_frame(10, 10, 100, 60, gui_color_rgb(255, 255, 255))
gui_circle(160, 100, 30, gui_color_rgb(60, 160, 220))
gui_text(20, 80, "你好 GUI smoke", 18, gui_color_rgb(240, 240, 240))
show_image("star.png", 100, 100)
c = gui_canvas(8, 8)
if c >= 0 {
    gui_canvas_clear(c, 0x112233)
    gui_canvas_sprite(c, "dot")
    gui_rect(200, 120, 30, 30, 0xCC8800)
}
screenshot("__SNAPSHOT__")
say "basic-drawn"
gui_wait()
say "gui-smoke-ok"
'''


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--inimerse",
        default=str(REPO / "build-gui/inimerse"),
        help="path to the engine built with INIMERSE_GUI_SDL3=ON",
    )
    ap.add_argument("--lib-dir", default=None, help="directory with libSDL3*.so")
    ap.add_argument("--timeout", type=int, default=20, help="per-case timeout")
    ap.add_argument("--keep-temp", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    inimerse = Path(args.inimerse)
    if not inimerse.is_absolute():
        inimerse = (REPO / inimerse).resolve()
    if not inimerse.is_file():
        print(f"FAIL: engine binary not found: {inimerse}")
        print("Build it with: cmake -S . -B build-gui -DINIMERSE_GUI_SDL3=ON "
              "-DCMAKE_PREFIX_PATH=<prefix> && cmake --build build-gui "
              "--target inimerse -j")
        return 2

    lib_dir = toolchain_lib_dir(args.lib_dir)
    failures: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="inimerse-gui-sdl3-smoke-"))
    try:
        # 1) canvas_demo.im, headless dummy driver.
        env = base_env(lib_dir)
        env["SDL_VIDEODRIVER"] = "dummy"
        rc, out = run_case(
            inimerse,
            REPO / "examples/scripts/canvas_demo.im",
            env,
            args.timeout,
            "canvas_demo (dummy)",
            args.verbose,
        )
        if rc != 0 or "canvas-demo-ok" not in out:
            failures.append(
                f"canvas_demo under dummy failed (exit {rc}, "
                "missing canvas-demo-ok)"
            )

        # 2) canvas_demo.im again with the offscreen driver: the renderer is
        #    active, so the canvas sprite is uploaded and frames presented.
        env = base_env(lib_dir)
        env["SDL_VIDEODRIVER"] = "offscreen"
        rc, out = run_case(
            inimerse,
            REPO / "examples/scripts/canvas_demo.im",
            env,
            args.timeout,
            "canvas_demo (offscreen)",
            args.verbose,
        )
        if rc != 0 or "canvas-demo-ok" not in out:
            failures.append(
                f"canvas_demo under offscreen failed (exit {rc}, "
                "missing canvas-demo-ok)"
            )

        # 3) Basic window / draw / text / missing image / canvas / screenshot
        #    / gui_wait auto-close.
        snap = tmp / "basic.bmp"
        basic = tmp / "basic.im"
        basic.write_text(
            BASIC_SCRIPT.replace("__SNAPSHOT__", str(snap)), encoding="utf-8"
        )
        env = base_env(lib_dir)
        env["INIMERSE_GUI_AUTOCLOSE_MS"] = "300"
        drivers: list[tuple[str, dict[str, str]]] = []
        off = dict(env)
        off["SDL_VIDEODRIVER"] = "offscreen"
        drivers.append(("offscreen", off))
        if os.environ.get("DISPLAY"):
            x11 = dict(env)
            x11.pop("SDL_VIDEODRIVER", None)
            drivers.append((f"x11:{os.environ['DISPLAY']}", x11))

        basic_ok = False
        errors: list[str] = []
        for name, drv_env in drivers:
            if snap.exists():
                snap.unlink()
            rc, out = run_case(
                inimerse,
                basic,
                drv_env,
                args.timeout,
                f"basic ({name})",
                args.verbose,
            )
            errs = []
            if rc != 0:
                errs.append(f"exit {rc}")
            if "basic-drawn" not in out or "gui-smoke-ok" not in out:
                errs.append("missing basic-drawn / gui-smoke-ok")
            bmp_err = check_bmp(snap)
            if bmp_err:
                errs.append(bmp_err)
            if not errs:
                print(f"PASS basic ({name})")
                basic_ok = True
                break
            errors.append(f"{name}: {', '.join(errs)}")
        if not basic_ok:
            failures.append("basic window test failed: " + "; ".join(errors))

        # 4) Inim OS P1 desktop prototype: pure .im Scratch-style shell on the
        #    same GUI full path (icons, windows, taskbar, click routing, drag,
        #    read-only VFS listing, in-memory Notes via textbox).
        env = base_env(lib_dir)
        env["SDL_VIDEODRIVER"] = "dummy"
        env["INIMERSE_OS_P0_SECONDS"] = "1"
        env["INIMERSE_OS_P1_SELFTEST"] = "1"
        notes_path = tmp / "inim_os_notes.txt"
        env["INIMERSE_OS_NOTES"] = str(notes_path)
        rc, out = run_case(
            inimerse,
            REPO / "examples/inim_os/desktop.im",
            env,
            args.timeout,
            "inim_os_p1 (dummy)",
            args.verbose,
        )
        if (
            rc != 0
            or "INIM_OS_P1_READY" not in out
            or "INIM_OS_P1_FEATURES" not in out
            or "INIM_OS_P1_SELFTEST_VFS: entries=" not in out
            or "desktop=1" not in out
            or "INIM_OS_P1_SELFTEST_FLOOR: ok" not in out
            or "INIM_OS_P1_SELFTEST_FORMAT: ok" not in out
            or "INIM_OS_P1_SELFTEST_LAYOUT: ok" not in out
            or "INIM_OS_P1_SELFTEST_NAMED: ok" not in out
            or "INIM_OS_P1_SELFTEST_PERSIST: write=1 text=persist-aB" not in out
            or "INIM_OS_P1_SELFTEST_PERSIST_ENTER: confirm=true saved=ab" not in out
            or "INIM_OS_P1_SELFTEST_NOTES_A: text=a" not in out
            or "INIM_OS_P1_SELFTEST_NOTES_SHIFT: text=aB" not in out
            or "INIM_OS_P1_SELFTEST_NOTES_BACKSPACE: text=a" not in out
            or "INIM_OS_P1_SELFTEST_NOTES_ENTER: confirm=true text=" not in out
            or "INIM_OS_P1_SELFTEST_CLICK: files=1 switch=2 close=0 menu=1 menufile=1 notes=2" not in out
            or "INIM_OS_P1_SELFTEST_DRAG: x=270 y=105 clampx=740 clampy=410 released=0" not in out or "INIM_OS_P2_SELFTEST_WM: minimized=1 restored=0 maximized=1 maxw=1000 restore_max=0 w=520" not in out or "INIM_OS_P2_SELFTEST_MENU_RESTORE: minimized=0" not in out or "INIM_OS_P2_SELFTEST_RESIZE: w=688 h=516" not in out or "INIM_OS_P2_SELFTEST_MIN: ok=1" not in out
            or "INIM_OS_P1_EXIT" not in out
        ):
            failures.append(
                "inim_os_p1 desktop prototype failed (exit %s, missing "
                "READY/FEATURES/VFS-selftest/Notes-selftest/EXIT markers)" % rc
            )
        else:
            print("PASS inim_os_p1 (dummy)")
        if (
            not notes_path.is_file()
            or notes_path.read_text(encoding="utf-8", errors="replace") != "ab"
        ):
            failures.append("inim_os_p1 Notes persistence file was not written")

        if failures:
            print("\nSmoke test FAILED:")
            for f in failures:
                print("  - " + f)
            return 1
        print("PASS canvas_demo (dummy)")
        print("PASS canvas_demo (offscreen)")
        print("SDL3 GUI smoke test passed.")
        return 0
    finally:
        if args.keep_temp:
            print(f"kept temp dir: {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
