# 流简报：`opt-float-fold`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`future/language-extension-roadmap.md`
- **优化名**：`-O1` 有限浮点字面量常量折叠（finite float-literal constant folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在原有局部优化之前运行本折叠，结果继续被常量分支折叠与 `-O2` 的跳转穿透消费。

二元运算要求操作数是紧邻的两条 `OP_LOADK_FLOAT` 装载，两条装载写到不同寄存器且恰为运算的 `r2`/`r3`，运算本身与第二条装载不能是任何控制流入口。支持 `ADD`、`SUB`、`MUL`、`EQ`、`NEQ`、`LT`、`GT`、`LE`、`GE`。一元 `NEG` 要求紧邻一条浮点字面量装载进 `r2`，且运算本身不是入口。算术结果写浮点池常量而不删除指令；比较与结果写 `OP_LOADK_BOOL`。循环按地址递增，折叠出的常量装载可继续参与后续折叠。

## 安全边界

- 操作数必须是有限值（`isfinite`）；NaN、正负无穷不折叠，因为 VM 的 `val_cmp` 对 NaN 返回 0，与主机浮点比较语义不同。
- 算术结果必须有限且非零；`bytecode_add_float` 用 `==` 去重，可能把 `+0.0` 与 `-0.0` 混同，零结果保留原指令。
- 本分支当时不改写 `DIV`/`MOD`，除零错误与原语义保持原位置；后续 O1 除模/浮点除法折叠见 `docs/streams/opt-divmod.md`。混合类型（如 `1.5 + 2`）与控制流入口模式全部保留。
- 只折有限浮点与整数字面量，不做寄存器复制消除、常量传播、代数化简、强度削减或循环优化；不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `FLOAT_FOLD_SOURCE` / `FLOAT_FOLD_EXPECTED` 与模式计数断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字等于 `FLOAT_FOLD_EXPECTED`，覆盖有限浮点算术、比较、一元 `NEG`、混合类型 `1.5 + 2` 保留，以及 `-O2` 编译产物再运行结果一致。
- `-O0` 转储中暴露 7 个可折叠浮点二元模式与 1 个一元 `NEG` 模式；`-O1`/`-O2` 全部清零，混合类型保留；既有整型折叠用例（8 个二元 + 2 个一元模式，指令数 73/72/69）继续通过。
- 非有限操作数 `1e309 + 1.0`、零结果 `1.5 - 1.5` 与 `0.0 * 2.5` 在 `-O0`/`-O1`/`-O2` 都输出 `inf`/`0`/`0`，且转储中仍保留 3 个浮点二元模式（保护 `isfinite` 与零结果分支）。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 完整 CTest：`ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（其中 `compile_opt_regression` 与 `build_orphans_regression` 通过；注册数保持 306）。
- 门禁 `check_baseline_counts`（11/11）、`check_line_refs`、`check_obs_markers` 与文档检查在最终工作树通过；`src/` 行数基线按本次工作树重取为 71,401 行（`.c` 67,917 行）。

## 合并注意

仅改宿主 VM 字节码优化器与回归测试；文档的引擎行数按当前工作树重取，合并时以主线统一重取为准。
