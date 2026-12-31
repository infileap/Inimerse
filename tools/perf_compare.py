#!/usr/bin/env python3
"""Performance comparison across the three v0.5 execution channels
(roadmap §2.3 acceptance: performance data, not theoretical claims).

Measures a numeric workload under:
  - interpreter      (`inimerse run`)
  - wasm MVP         (`node tools/wasm_run.js`, includes node startup)
  - aot package      (engine copy + embedded bytecode, same interpreter)

Each channel is calibrated against its own empty-script baseline so the
reported delta is workload compute time.  Honest expectation: the AOT
*package* channel reuses the C interpreter (parity, not speedup); the wasm
MVP backend is a straightforward translation without optimization — the
>=2x target belongs to the optimizing AOT backend (v0.5 -> v0.6 follow-up).

--write-docs updates the Python and C++ -O1/-O2 comparison sections in
docs/archive/SELFHOST_BENCHMARK.md in place, so repeated runs do not duplicate
the legacy channel table or the comparison sections.
"""
import argparse
import datetime
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
WORKLOAD = ('func sum(n) {\n'
            '    s = 0\n'
            '    i = 0\n'
            '    while i < n {\n'
            '        s = s + i\n'
            '        i = i + 1\n'
            '    }\n'
            '    return s\n'
            '}\n'
            'say sum(N_ITERS)\n').replace('N_ITERS', '{n}')
EMPTY = 'say 1\n'
PY_WORKLOAD = (
    "n = {n}\n"
    "s = 0\n"
    "i = 0\n"
    "while i < n:\n"
    "    s += i\n"
    "    i += 1\n"
    "print(s)\n"
)
PY_EMPTY = "print(1)\n"
CPP_WORKLOAD = """#include <cstdio>
#include <cstdlib>
#include <chrono>
#include <vector>
#include <algorithm>
int main(int argc, char** argv) {
    long long n = argc > 1 ? std::atoll(argv[1]) : 0;
    int reps = argc > 2 ? std::atoi(argv[2]) : 1;
    std::vector<double> times;
    long long out = 0;
    for (int r = 0; r < reps; ++r) {
        volatile long long s = 0;
        auto t0 = std::chrono::steady_clock::now();
        for (long long i = 0; i < n; ++i) s = s + i;
        auto t1 = std::chrono::steady_clock::now();
        out = (long long)s;
        times.push_back(std::chrono::duration<double>(t1 - t0).count());
    }
    std::sort(times.begin(), times.end());
    std::printf("%lld\\n%.9f\\n%.9f\\n%.9f\\n", out, times[times.size() / 2],
                times.front(), times.back());
    return 0;
}
"""


def find_engine():
    import os
    env = os.environ.get("INIMERSE_BIN")
    cands = [Path(env)] if env else []
    for _dir in ("build", "build-local", "build-windows-gcc", "build-py"):
        for _name in ("inimerse", "inimerse.exe"):
            cands.append(REPO / _dir / _name)
    for c in cands:
        if c.is_file() and os.access(c, os.X_OK):
            return c.resolve()
    raise SystemExit("inimerse engine not found; set INIMERSE_BIN")


def timeit(cmd, runs, cwd):
    samples = []
    for _ in range(runs):
        t0 = time.perf_counter()
        rc = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=300)
        dt = time.perf_counter() - t0
        if rc.returncode != 0:
            raise SystemExit(f"{cmd} failed: {rc.stderr.decode(errors='replace')}")
        samples.append(dt)
    return samples


def upsert_section(doc, heading, lines):
    """Replace `heading` up to the next `## ` heading, or append it once."""
    block = "\n".join(lines).rstrip() + "\n"
    text = doc.read_text(encoding="utf-8")
    start = text.find(heading)
    if start == -1:
        with open(doc, "a", encoding="utf-8") as f:
            f.write("\n" + block)
        return
    end = text.find("\n## ", start + len(heading))
    tail = text[end:] if end != -1 else ""
    doc.write_text(text[:start] + block + tail, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--n", type=int, default=2000000, help="loop iterations")
    ap.add_argument("--cpp-reps", type=int, default=100,
                    help="in-process C++ repetitions for its median timer")
    ap.add_argument("--write-docs", action="store_true",
                    help="update the Python and C++ -O1/-O2 comparison sections in SELFHOST_BENCHMARK.md")
    args = ap.parse_args()
    import shutil
    engine = find_engine()
    node = shutil.which("node")
    if not (node): raise AssertionError("node required")

    with tempfile.TemporaryDirectory(prefix="inimerse-perf-") as td:
        root = Path(td)
        (root / "work.im").write_text(WORKLOAD.replace('{n}', str(args.n)), encoding="utf-8")
        (root / "empty.im").write_text(EMPTY, encoding="utf-8")

        # interpreter
        base = statistics.median(timeit([str(engine), "run", "empty.im"], args.runs, root))
        full = statistics.median(timeit([str(engine), "run", "work.im"], args.runs, root))
        interp = full - base

        # wasm MVP
        rc = subprocess.run([str(engine), "compile", "--abi-target", "wasm", "work.im", "work.wasm"],
                            cwd=root, capture_output=True)
        if not (rc.returncode == 0): raise AssertionError(rc.stderr.decode())
        wbase = statistics.median(timeit([node, str(HERE / "wasm_run.js"), "empty.wasm"], args.runs, root)
                                  ) if (root / "empty.wasm").exists() else 0
        if wbase == 0:
            subprocess.run([str(engine), "compile", "--abi-target", "wasm", "empty.im", "empty.wasm"],
                           cwd=root, capture_output=True)
            wbase = statistics.median(timeit([node, str(HERE / "wasm_run.js"), "empty.wasm"], args.runs, root))
        wfull = statistics.median(timeit([node, str(HERE / "wasm_run.js"), "work.wasm"], args.runs, root))
        wasm = wfull - wbase

        # aot package
        rc = subprocess.run([str(engine), "compile", "--aot", "work.im", "work_aot.exe"], cwd=root, capture_output=True)
        if not (rc.returncode == 0): raise AssertionError(rc.stderr.decode())
        subprocess.run([str(engine), "compile", "--aot", "empty.im", "empty_aot.exe"], cwd=root, capture_output=True)
        abase = statistics.median(timeit([str(root / "empty_aot.exe")], args.runs, root))
        afull = statistics.median(timeit([str(root / "work_aot.exe")], args.runs, root))
        aot = afull - abase

        # Python comparison (same algorithm, same calibration)
        (root / "work.py").write_text(PY_WORKLOAD.replace('{n}', str(args.n)), encoding="utf-8")
        (root / "empty.py").write_text(PY_EMPTY, encoding="utf-8")
        en = subprocess.run([str(engine), "run", "work.im"], cwd=root, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        pn = subprocess.run([sys.executable, "work.py"], cwd=root, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        if en.returncode != 0 or pn.returncode != 0:
            raise SystemExit("Python comparison workload failed: "
                             f"inimerse rc={en.returncode} {en.stderr}; "
                             f"python rc={pn.returncode} {pn.stderr}")
        if en.stdout.strip() != pn.stdout.strip():
            raise SystemExit("Python comparison output mismatch: "
                             f"{en.stdout.strip()!r} != {pn.stdout.strip()!r}")
        pbase = statistics.median(timeit([sys.executable, "empty.py"], args.runs, root))
        pfull = statistics.median(timeit([sys.executable, "work.py"], args.runs, root))
        python = pfull - pbase

        # C++ -O1/-O2 reference (same algorithm; timer inside the process)
        compiler = shutil.which("g++") or shutil.which("c++")
        cpp = {}
        cpp_version = ""
        cpp_error = ""
        if compiler:
            (root / "sumref.cpp").write_text(CPP_WORKLOAD, encoding="utf-8")
            cpp_version = subprocess.run([compiler, "--version"], capture_output=True,
                                         text=True, encoding="utf-8", errors="replace").stdout.splitlines()[0]
            for opt in ("O1", "O2"):
                exe = root / f"sumref_{opt}"
                subprocess.run([compiler, f"-{opt}", "-std=c++17", "sumref.cpp", "-o", str(exe)],
                               cwd=root, check=True, capture_output=True)
                cr = subprocess.run([str(exe), str(args.n), str(args.cpp_reps)], cwd=root, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace")
                cout = cr.stdout.split()
                if cr.returncode != 0 or len(cout) != 4 or cout[0] != en.stdout.strip():
                    raise SystemExit(f"C++ -{opt} reference mismatch: rc={cr.returncode} "
                                     f"{cr.stdout.strip()!r} != {en.stdout.strip()!r}")
                cpp[opt] = (float(cout[1]), float(cout[2]), float(cout[3]))
        else:
            cpp_error = "未找到 g++/c++，跳过 C++ -O1/-O2 参考"

    def ms(v): return f"{v * 1000:.0f} ms"
    lines = [
        "## 通道性能对比（roadmap §2.3 验收：以测量数据为依据）",
        "",
        f"- 引擎：`{subprocess.run([str(engine), '--version'], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()}`，"
        f"主机 `{platform.system()} {platform.machine()}`，工作负载 `sum(1..{args.n})`，每通道 {args.runs} 次取中位数",
        f"- 校准：各通道用自己的空脚本基线扣除启动开销（Node 启动约数百 ms）",
        "",
        "| 通道 | 计算耗时（中位） | 相对解释器 |",
        "|---|---|---|",
        f"| 解释器 | {ms(interp)} | 1.00x |",
        f"| Wasm MVP（Node 宿主） | {ms(wasm)} | {interp / wasm if wasm > 0 else float('nan'):.2f}x |",
        f"| AOT 打包通道 | {ms(aot)} | {interp / aot if aot > 0 else float('nan'):.2f}x |",
        "",
        "解读（诚实记录）：",
        "- AOT 打包通道复用同一个 C 解释器，性能与解释器等同（打包是分发手段，不是优化）；",
        "- Wasm MVP 是无优化的直接翻译，且宿主为 JS（Node 启动开销已扣除）——不满足 ≥2x 目标；",
        "- ≥2x 目标属于优化型 AOT 后端（原生代码生成），为 v0.5→v0.6 后续迭代。",
        "",
    ]
    python_lines = [
        "## 解释器 vs Python（roadmap P2：可重复基准）",
        "",
        f"- 同机同工作负载：`sum(1..{args.n})`，Python {platform.python_version()}（`sys.executable`），"
        f"每次 {args.runs} 个样本取中位数，各自扣除空脚本启动开销；两通道输出已断言一致。",
        "",
        "| 引擎 | 计算耗时（中位） | 相对 Python |",
        "|---|---|---|",
        f"| Inimerse 解释器 | {ms(interp)} | {python / interp if interp > 0 else float('nan'):.2f}x |",
        f"| CPython {platform.python_version()} | {ms(python)} | 1.00x |",
        "",
    ]
    if cpp:
        cpp_lines = [
            "## C++ -O1/-O2 参考（roadmap P2）",
            "",
            f"- 同机同工作负载：`sum(1..{args.n})`，`{cpp_version}`，C++17，`-O1`/`-O2`，"
            f"程序内 `steady_clock` 计时 {args.cpp_reps} 次，输出中位数与实测最小/最大值（不含进程启动），"
            f"输出与 Inimerse 解释器一致；解释器一侧为进程墙钟减空脚本基线，口径差异见上。",
            "",
            f"- 口径说明：C++ 用程序内中位数避开进程启动抖动（这些亚毫秒样本若用启动差值会被抖动淹没）；"
            f"表中给出程序实测的最小–最大范围，O1/O2 差异在观测范围内波动、不据此判定优劣，"
            f"相对解释器的比值按数量级理解。",
            "",
            "| 编译方式 | 计算耗时（中位） | 单次观测范围 | 相对 Inimerse 解释器 |",
            "|---|---|---|---|",
        ]
        for opt in ("O1", "O2"):
            v, lo, hi = cpp[opt]
            cpp_lines.append(
                f"| C++17 -{opt} | {v * 1000:.2f} ms | {lo * 1000:.2f}–{hi * 1000:.2f} ms | "
                f"{interp / v if v > 0 else float('nan'):.2f}x |")
        cpp_lines.append("")
    else:
        cpp_lines = ["## C++ -O1/-O2 参考（roadmap P2）", "", f"- {cpp_error}。", ""]
    report = "\n".join(lines + python_lines + cpp_lines)
    print(report)
    if args.write_docs:
        doc = REPO / "docs" / "archive" / "SELFHOST_BENCHMARK.md"
        upsert_section(doc, "## 解释器 vs Python（roadmap P2：可重复基准）", python_lines)
        upsert_section(doc, "## C++ -O1/-O2 参考（roadmap P2）", cpp_lines)
        print(f"updated: {doc}")


if __name__ == "__main__":
    main()
