# 流简报：`opt-str-add`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-str-add.md`
- **优化名**：`-O1` 字符串字面量拼接折叠（string literal ADD folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_ADD` 紧邻的两条指令均为写入其 `r2`/`r3` 的 `OP_LOADK_STRING`，且两条装载写入不同寄存器，则把两段字符串池内容拼接、写入字符串池，并把 `OP_ADD` 原地替换为 `OP_LOADK_STRING`。

## 安全边界

- 外层循环入口守卫 `src/compiler/optimize.c:216`（`if (remove[i] || incoming[i]) continue;`）跳过跳转目标、TRY 边界与标签入口；第二条装载若为入口则不做折叠（`incoming[i - 1]` 守卫）。 [obs: 2e25033f]
- 只折两个字符串字面量；动态字符串、数字/布尔与混合类型拼接保持原指令，不改变 VM 的 `L_ADD` 强制转换语义。
- 新增字符串池项通过 `bytecode_add_string` 去重并复制；仅改写这一条指令，不删除或移动其他指令，不改变 try 表、标签、调试行偏移。
- 不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `STR_ADD_FOLD_SOURCE` / `STR_ADD_FOLD_EXPECTED` 与 `foldable_str_add_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字为 `ab`、`x`、`a`、`abcd`。
- `-O0` 转储暴露 4 个相邻字符串字面量拼接模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（290.77 秒）。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs` 均 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,530/68,046`），合并时以主线统一重取为准。
