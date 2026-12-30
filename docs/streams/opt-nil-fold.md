# 流简报：`opt-nil-fold`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`
- **优化名**：`-O1` 非 nil 字面量后的 `OP_IS_NIL` 折叠（literal nil-check folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在原有常量折叠 pass 中运行本规则。

`OP_IS_NIL` 由 `??` 等表达式产生。若紧随其前的指令是 `OP_LOADK_INT`、`OP_LOADK_FLOAT`、`OP_LOADK_STRING`、`OP_LOADK_BOOL` 或 `OP_LOADK_I64`，该装载写入 `OP_IS_NIL` 的源寄存器 `r2`，且 `OP_IS_NIL` 本身不是控制流入口，则原地改写为 `OP_LOADK_BOOL` 常量 `false`。字面量（整数、浮点、字符串、布尔、int64）都不是 `nil`；`nosuchglobal ?? 2` 这类动态来源不符合相邻字面量模式，保留原指令。

## 安全边界

- 只改宿主 VM 字节码，不删除或移动指令，不改变 try 表、标签或调试行偏移；折叠出的布尔常量可继续参与后续常量分支折叠。
- 只折相邻字面量装载；不做常量传播、寄存器复制消除、代数化简、强度削减或循环优化；不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。
- 非字面量（全局、函数调用、容器访问等）与带控制流入口的模式全部保留。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `ISNIL_FOLD_SOURCE` / `ISNIL_FOLD_EXPECTED` 与 `foldable_isnil_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出一致，覆盖整数 `0`/`1`、布尔、浮点、字符串字面量的 `??`，以及动态 `nosuchglobal ?? 2`。
- `-O0` 转储暴露 5 个相邻字面量 `IS_NIL` 模式；`-O1`/`-O2` 清零，且转储中断言仍各保留 1 条动态 `OP_IS_NIL`（`-O0` 共 6 条）；该脚本指令数 37 → 37 → 27（O2 的常量分支/跳转删除继续生效）。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 构建：`cmake --build build --target inimerse -j4` 成功。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers` 与全部文档检查在当前工作树通过；`src/` 行数重取为 71,454 行（`.c` 67,970 行）。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取，合并时以主线统一重取为准。
