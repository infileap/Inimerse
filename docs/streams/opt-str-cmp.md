# 流简报：`opt-str-cmp`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-str-cmp.md`
- **优化名**：`-O1` 字符串字面量比较折叠（string literal EQK/NEQK folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_EQK`/`OP_NEQK` 紧邻的前一条指令是写入其 `r2` 的 `OP_LOADK_STRING`，且比较指令本身不是控制流入口，则比较左侧字面量与右侧字符串池常量（`string_pool[r3]`），折叠为布尔常量。

## 安全边界

- 外层循环的入口点守卫 `src/compiler/optimize.c:216`（`if (remove[i] || incoming[i]) continue;`）会在进入比较块前跳过所有跳转目标、TRY 边界和标签入口；因此跳到 `OP_EQK`/`OP_NEQK` 上时不会进入本折叠。 [obs: 61882831]
- 只折字符串字面量比较；动态字符串与 `OP_EQ`/`OP_NEQ` 的类型比较保持原指令，不改变 VM 的 `val_eq` 语义。
- 不做字符串池新增；结果写 `OP_LOADK_BOOL`，不删除或移动指令，不改变 try 表、标签、调试行偏移。
- 不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `STR_CMP_FOLD_SOURCE` / `STR_CMP_FOLD_EXPECTED` 与 `foldable_str_cmp_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字为 `true`、`false`、`false`、`true`。
- `-O0` 转储暴露 4 个相邻字符串字面量比较模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（285.60 秒；第一次并行运行时 `build_orphans_regression` 与并发 verse 探针目录发生瞬时竞态，单独复跑通过，第二次全量通过）。
- 文档门禁：`check_baseline_counts`、`check_line_refs`、`check_obs_markers`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs` 均 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,501/68,017`），合并时以主线统一重取为准。
