#!/usr/bin/env python3
"""Regenerate derived Inimerse icon exports from the SVG master.

Source of truth: assets/icons/*.svg (the application master is inimerse.svg).
Derived files:   assets/icons/png/inimerse-{16,24,32,48,64,128,256,512}.png
                 assets/icons/inimerse.ico (16/24/32/48/64/128/256 entries)

Requires a Chromium/Chrome binary to rasterize the SVG master. Set CHROME to
override discovery. The 512px render is box-resampled (premultiplied alpha) in
pure Python so no image library is needed.

Usage:
  python3 assets/icons/export_icons.py          # regenerate
  python3 assets/icons/export_icons.py --check  # validate existing exports
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
MASTER = HERE / "inimerse.svg"
PNG_DIR = HERE / "png"
ICO = HERE / "inimerse.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
TYPES = sorted(HERE.glob("file-*.svg"))


def find_chrome() -> str | None:
    for name in (os.environ.get("CHROME"), "google-chrome", "chromium", "chromium-browser", "chrome"):
        if not name:
            continue
        found = shutil.which(name)
        if found:
            return found
    return None


def decode_png(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    pos, idat = 8, bytearray()
    w = h = 0
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", chunk)
            if (bd, ct, il) != (8, 6, 0):
                raise ValueError(f"{path}: expected 8-bit RGBA non-interlaced PNG")
        elif typ == b"IDAT":
            idat += chunk
    raw = zlib.decompress(bytes(idat))
    bpp, stride = 4, w * 4
    out, prev, i = bytearray(), bytearray(stride), 0
    for _ in range(h):
        f = raw[i]
        i += 1
        cur = bytearray(raw[i:i + stride])
        i += stride
        for x in range(stride):
            a = cur[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                cur[x] = (cur[x] + a) & 255
            elif f == 2:
                cur[x] = (cur[x] + b) & 255
            elif f == 3:
                cur[x] = (cur[x] + ((a + b) // 2)) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                cur[x] = (cur[x] + pr) & 255
            elif f != 0:
                raise ValueError(f"{path}: unsupported PNG filter {f}")
        out += cur
        prev = cur
    return w, h, bytes(out)


def encode_png(w: int, h: int, px: bytes) -> bytes:
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw.extend(px[y * w * 4:(y + 1) * w * 4])

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return structure_chunk(tag, payload)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def structure_chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def resample(src: tuple[int, int, bytes], tw: int, th: int) -> bytes:
    sw, sh, px = src
    out = bytearray(tw * th * 4)
    for ty in range(th):
        y0, y1 = ty * sh / th, (ty + 1) * sh / th
        for tx in range(tw):
            x0, x1 = tx * sw / tw, (tx + 1) * sw / tw
            r = g = b = alpha = weight_sum = 0.0
            for sy in range(int(y0), min(int(y1) + 1, sh)):
                wy = max(0.0, min(y1, sy + 1) - max(y0, sy))
                if wy == 0:
                    continue
                for sx in range(int(x0), min(int(x1) + 1, sw)):
                    wx = max(0.0, min(x1, sx + 1) - max(x0, sx))
                    if wx == 0:
                        continue
                    idx = (sy * sw + sx) * 4
                    a = px[idx + 3] / 255.0
                    wt = wx * wy
                    r += px[idx] * a * wt
                    g += px[idx + 1] * a * wt
                    b += px[idx + 2] * a * wt
                    alpha += a * wt
                    weight_sum += wt
            idx = (ty * tw + tx) * 4
            if alpha > 0:
                out[idx] = round(r / alpha)
                out[idx + 1] = round(g / alpha)
                out[idx + 2] = round(b / alpha)
                out[idx + 3] = round(255 * alpha / weight_sum)
    return bytes(out)


def render_svg(svg_path: Path) -> bytes:
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("export_icons: no Chromium/Chrome found (set CHROME=/path/to/chrome)")
    svg = svg_path.read_text(encoding="utf-8")
    svg = svg.replace("<svg xmlns=\"http://www.w3.org/2000/svg\"",
                      "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"512\" height=\"512\"", 1)
    with tempfile.TemporaryDirectory(prefix="inimerse-icon-") as td:
        tmp = Path(td)
        src = tmp / "master.svg"
        out = tmp / "master.png"
        profile = tmp / "profile"
        src.write_text(svg, encoding="utf-8")
        profile.mkdir()
        cmd = [chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
               "--disable-dev-shm-usage", "--no-zygote", "--hide-scrollbars",
               "--default-background-color=00000000",
               f"--user-data-dir={profile}", "--window-size=512,512",
               f"--screenshot={out}", src.as_uri()]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        return out.read_bytes()


def build_ico(stem: str, sizes: tuple[int, ...]) -> bytes:
    payloads = [(size, (PNG_DIR / f"{stem}-{size}.png").read_bytes()) for size in sizes]
    offset = 6 + 16 * len(payloads)
    entries, data = bytearray(), bytearray()
    for size, payload in payloads:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset)
        data += payload
        offset += len(payload)
    return struct.pack("<HHH", 0, 1, len(payloads)) + bytes(entries) + bytes(data)


def check() -> int:
    ok = True
    def check_one(stem: str, sizes: tuple[int, ...], ico_sizes: tuple[int, ...]) -> bool:
        entry_ok = True
        for size in sizes:
            path = PNG_DIR / f"{stem}-{size}.png"
            try:
                w, h, px = decode_png(path)
            except Exception as exc:
                print(f"FAIL {path}: {exc}")
                entry_ok = False
                continue
            corners = [px[(y * w + x) * 4 + 3] for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
            center = px[((h // 2) * w + w // 2) * 4 + 3]
            good = (w, h) == (size, size) and all(a <= 2 for a in corners) and center > 200
            print(f"{'OK  ' if good else 'FAIL'} {path.name}: {w}x{h} corners={corners} center={center}")
            entry_ok &= good
        ico = HERE / f"{stem}.ico"
        try:
            data = ico.read_bytes()
            reserved, kind, count = struct.unpack_from("<HHH", data, 0)
            entries = [struct.unpack_from("<BBBBHHII", data, 6 + 16 * i) for i in range(count)]
            dims = [(w or 256) for w, _, _, _, _, _, _, _ in entries]
            good = reserved == 0 and kind == 1 and dims == list(ico_sizes) and all(
                data[off:off + 8] == b"\x89PNG\r\n\x1a\n" for *_, off in entries
            )
            print(f"{'OK  ' if good else 'FAIL'} {ico.name}: entries={dims}")
            entry_ok &= good
        except Exception as exc:
            print(f"FAIL {ico.name}: {exc}")
            entry_ok = False
        return entry_ok

    ok &= check_one("inimerse", SIZES, ICO_SIZES)
    for svg in TYPES:
        ok &= check_one(svg.stem, ICO_SIZES, ICO_SIZES)
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate existing derived exports")
    args = parser.parse_args()
    if args.check:
        return check()
    master_png = render_svg(MASTER)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(master_png)
        tmp_path = Path(tmp.name)
    try:
        src = decode_png(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    if src[:2] != (512, 512):
        raise SystemExit(f"export_icons: master render is {src[0]}x{src[1]}, expected 512x512")
    PNG_DIR.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        px = src[2] if size == 512 else resample(src, size, size)
        (PNG_DIR / f"inimerse-{size}.png").write_bytes(encode_png(size, size, px))
    ICO.write_bytes(build_ico("inimerse", ICO_SIZES))
    for svg in TYPES:
        rendered = render_svg(svg)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(rendered)
            tmp_path = Path(tmp.name)
        try:
            tsrc = decode_png(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)
        if tsrc[:2] != (512, 512):
            raise SystemExit(f"export_icons: {svg.name} render is {tsrc[0]}x{tsrc[1]}, expected 512x512")
        for size in ICO_SIZES:
            px = resample(tsrc, size, size)
            (PNG_DIR / f"{svg.stem}-{size}.png").write_bytes(encode_png(size, size, px))
        (HERE / f"{svg.stem}.ico").write_bytes(build_ico(svg.stem, ICO_SIZES))
    print(f"wrote PNGs and ICOs for {MASTER.name} and {len(TYPES)} file types")
    return check()


if __name__ == "__main__":
    sys.exit(main())
