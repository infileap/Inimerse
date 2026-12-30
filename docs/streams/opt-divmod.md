# 流简报：`opt-divmod`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`
- **优化名**：`-O1` 精确整除/取模与有限浮点除法折叠（int div/mod and float div constant folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在原有常量折叠 pass 中运行本规则。

取模要求两个操作数是紧邻的整数字面量装载（`OP_LOADK_INT` 或 `OP_LOADK_I64`），两条装载写不同寄存器且恰为运算的 `r2`/`r3`，运算与第二条装载都不是控制流入口。`MOD` 按 VM 的 int 语义折叠：非零除数写 `OP_LOADK_INT`，`b=-1` 得 0；零除数保留原指令，让 VM 在原来位置抛错。

除法要求同一相邻字面量模式。整数除以整数时，若 `b != 0`、`b != -1` 且精确整除，写 `OP_LOADK_INT`；否则按 VM 的 double 商 `(double)a / (double)b` 计算并写浮点池常量，仅当结果有限且非零。也支持一个有限整数字面量与一个有限浮点字面量的混合形态，结果有限且非零时折为浮点常量。零除数与非有限结果保留原指令。折叠结果继续参与后续常量分支折叠。

## 安全边界

- 只改宿主 VM 字节码，不触碰 wasm 后端、MIR 或 AOT 原生代码；不删除或移动指令，不改变 try/标签/调试行偏移。
- 只接受相邻字面量装载，不做常量传播、寄存器复制消除、代数化简、强度削减或循环优化；不声称运行速度提升。
- 浮点除法沿用 VM 的双精度语义；NaN、无穷与非有限结果不折叠；零结果（如 `0.0 / 2.0`）不折叠，以保持 `bytecode_add_float` 的去重语义不变。
- `bool`、字符串、动态类型、控制流入口及混合非字面量模式全部保留。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `DIVMOD_FOLD_SOURCE` / `DIVMOD_FOLD_EXPECTED`，并在转储计数中加入 `OP_DIV=8`、`OP_MOD=50`：

- O0/O1/O2 运行同一脚本，输出一致，覆盖精确整除 `4/2`、非精确整除 `7/2`、`1.5/2.5`、混合 `4/2.0`、取模、`b=-1`、`1.0/0.0`、`4/0` 与 `4%0` 的 `try`/`catch` 抛错保留，以及 int64 大数结果。
- O0 暴露 12 个 `DIV`/`MOD` 模式；O1/O2 降至 4 个（保留零除数与非字面量形态）。
- O2 编译产物再运行，结果与解释路径一致。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 构建：`cmake --build build -j4 --target inimerse` 成功。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（327.12 秒；首次运行时 `build_orphans_regression` 仅因既有 `build/bridge/libinimerse_bridge.so` 比 `src/compiler/optimize.c` 旧而报 STALE，重建 `inimerse_bridge` 目标后重跑通过）。
- 文档门禁：`check_baseline_counts` 11/11（`src/` 行数重取为 71,442 行，`.c` 67,958 行）、`check_line_refs`、`check_obs_markers`、`check_obs_ledger`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_section_refs`、`check_word_refs` 均通过。

## 合并注意

仅改宿主 VM 字节码优化器与回归测试；文档引擎行数按当前工作树重取，合并时以主线统一重取为准。
