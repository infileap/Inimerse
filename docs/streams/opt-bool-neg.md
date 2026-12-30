# 流简报：`opt-bool-neg`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-not-fold.md`
- **优化名**：`-O1` 布尔字面量 `NEG` 折叠（bool literal NEG folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_NEG` 的紧邻前一条是指向 `r2` 的 `OP_LOADK_BOOL` 装载，且 `OP_NEG` 本身不是控制流入口，则折叠为整数常量：`-true` 得到 `-1`，`-false` 得到 `0`。

## 安全边界

- 只折布尔字面量；整数字面量仍走原有溢出检查路径，有限浮点仍走浮点路径，字符串/非字面量保持原指令。
- 结果写 `OP_LOADK_INT`（`-1`/`0`），与 VM 的 `L_NEG` 对 intlike 布尔值的结果类型一致；不删除或移动指令，不改变 try 表、标签、调试行偏移。
- 不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `BOOL_NEG_FOLD_SOURCE` / `BOOL_NEG_FOLD_EXPECTED` 与 `foldable_bool_neg_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字为 `-1`、`0`。
- `-O0` 转储暴露 2 个相邻布尔字面量 `NEG` 模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（282.66 秒）。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs` 均 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,472/67,988`），合并时以主线统一重取为准。
