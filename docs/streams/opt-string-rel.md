# 流简报：`opt-string-rel`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-string-rel.md`
- **优化名**：`-O1` 字符串字面量关系比较折叠（string literal relational folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_LT`/`OP_GT`/`OP_LE`/`OP_GE` 紧邻的前两条指令是写入其 `r2`/`r3` 的两条 `OP_LOADK_STRING`（寄存器不同），且第二条装载与比较指令本身不是控制流入口，则按 `strcmp` 的顺序比较两个字符串字面量，把比较指令原地改写为 `OP_LOADK_BOOL`。

## 安全边界

- 外层循环的入口点守卫 `src/compiler/optimize.c:307`（`i >= 2 && !incoming[i - 1]`）与比较块入口守卫 `incoming[i]` 会跳过跳转目标、TRY 边界和标签进入的比较；因此跳到第二条字面量装载或比较指令上时不会折叠。 [obs: 3fc3de62]
- 比较结果由 `strcmp(sa, sb)` 得到（`src/compiler/optimize.c:315`），与 VM `val_cmp` 对两个字符串使用 `strcmp` 的语义一致。 [obs: 3fc3de62]
- 只折两个字符串字面量操作数；浮点、整数、动态字符串与混合类型路径保留原指令，不改变 VM 的类型规则或错误语义。
- 不新增字符串池条目，不删除或移动指令，不改变 try 表、标签、调试行偏移；不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `STR_REL_FOLD_SOURCE` / `STR_REL_FOLD_EXPECTED` 与 `foldable_str_rel_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，五行输出逐字为 `true`、`false`、`false`、`false`、`true`。
- `-O0` 转储暴露 5 个相邻字符串字面量关系比较模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 307`（380.97 秒；第一次并行运行时 `build_orphans_regression` 因并发 `verse_protocol_probe_root` 瞬时目录报 orphan，单独复跑通过，第二次全量通过）。
- 文档门禁 `check_baseline_counts`、`check_line_refs`、`check_obs_markers`、`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs` 均 rc=0。
- 最终文档修改后的 `ctest --test-dir build -L docs` → `100% tests passed, 0 tests failed out of 60`。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,709/68,225`），合并时以主线统一重取为准。
