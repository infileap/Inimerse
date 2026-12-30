# 流简报：`opt-not-fold`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`
- **优化名**：`-O1` 字面量 `NOT` 折叠（literal truthiness NOT folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在原有常量折叠 pass 中运行本规则。

若 `OP_NOT` 的紧邻前一条是指向 `r2` 的字面量装载（`OP_LOADK_INT`、`OP_LOADK_I64`、`OP_LOADK_FLOAT`、`OP_LOADK_STRING` 或 `OP_LOADK_BOOL`），且 `OP_NOT` 本身不是控制流入口，则按 VM 的 `vm_truthy` 语义折叠成 `OP_LOADK_BOOL` 常量：`0`/`0.0`/`false` 为假，字符串、有限/非有限非零浮点、布尔真与 int64 非零为真。`NOT` 的结果始终是布尔值，因此改写不改变结果类型。

## 安全边界

- 只改宿主 VM 字节码，不删除或移动指令，不改变 try 表、标签或调试行偏移；折叠结果可继续参与常量分支折叠。
- 字符串在 VM 中恒为真（`vm_truthy` 默认分支），所以 `!""` 折叠为 `false`；浮点 `0.0`/`-0.0` 为假，NaN 与无穷按 `!= 0.0` 为真，均与 VM 一致。
- 只折相邻字面量装载；非字面量与带控制流入口的模式全部保留（入口守卫在 `src/compiler/optimize.c:207`：`if (remove[i] || incoming[i]) continue;`，跳转目标、标签与 try 边界都会置 `incoming`）；不做常量传播、寄存器复制消除、代数化简、强度削减或循环优化；不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。 [obs: a57c2edf]

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `NOT_FOLD_SOURCE` / `NOT_FOLD_EXPECTED` 与 `foldable_not_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出一致，覆盖 `!0`、`!1`、`!0.0`、`!1.5`、`!true`、`!false`、`!""`、`!"x"` 与 `!1e309`。
- `-O0` 转储暴露 9 个相邻字面量 `NOT` 模式；`-O1`/`-O2` 清零；该脚本指令数 28 → 28 → 28（只原地替换，不删除指令）。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 构建：`cmake --build build --target inimerse -j4` 成功。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers` 与全部文档检查在当前工作树通过；`src/` 行数重取为 71,463 行（`.c` 67,979 行）。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取，合并时以主线统一重取为准。
