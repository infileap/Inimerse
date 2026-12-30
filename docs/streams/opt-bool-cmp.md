# 流简报：`opt-bool-cmp`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-bool-cmp.md`
- **优化名**：`-O1` 布尔字面量比较折叠（bool literal EQ/NEQ folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_EQ`/`OP_NEQ` 紧邻的前两条指令是分别写入 `r2`/`r3` 的 `OP_LOADK_BOOL` 装载，且第二条装载与比较指令本身都不是控制流入口，则按两个布尔字面量的真值折叠为布尔常量（`true == false` → `false`，`true != true` → `false`）。

## 安全边界

- 只折两个布尔字面量；整数/浮点/字符串/混合类型比较保持原指令，不改变 VM 的 `val_eq` 语义。
- 结果写 `OP_LOADK_BOOL`；不删除或移动指令，不改变 try 表、标签、调试行偏移。
- 不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `BOOL_CMP_FOLD_SOURCE` / `BOOL_CMP_FOLD_EXPECTED` 与 `foldable_bool_cmp_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字为 `false`、`true`、`true`、`false`。
- `-O0` 转储暴露 4 个相邻布尔字面量比较模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（276.37 秒）。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs` 均 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,479/67,995`），合并时以主线统一重取为准。
