# 流简报：`opt-peephole`

- **分支**：`feature/opt-peephole`（基线 `357dfb36`）
- **工作树**：`/home/sakiko/inimerse-wt-opt-peephole`
- **范围**：`src/compiler/optimize.c`、`src/compiler/optimize.h`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`
- **优化名**：`-O1` 整型字面量常量折叠（int-literal constant folding peephole）

## 规则

`-O0` 不做任何变换；`-O1`/`-O2` 在原有局部优化之前运行本折叠，结果继续被原有的常量分支折叠消费。

二元运算要求操作数是**紧邻的两条**整数字面量装载（`OP_LOADK_INT` 或 `OP_LOADK_I64`），两条装载写到不同寄存器，且恰为运算的 `r2`/`r3`；运算本身与第二条装载不能是任何控制流入口（跳转目标、标签、try 边界等）。支持：

- 算术：`ADD`、`SUB`、`MUL`
- 比较：`EQ`、`NEQ`、`LT`、`GT`、`LE`、`GE`
- 逻辑：`AND`、`OR`

一元运算要求紧邻一条整数字面量装载进 `r2`，且运算本身不是控制流入口。支持 `NEG`、`NOT`。

改写只是把运算指令原地换成常量装载，不删除指令、不移动偏移，因此 try 表、标签和调试行表无需重映射。整数结果超出 int32 时写 `OP_LOADK_I64`，否则写 `OP_LOADK_INT`；比较/逻辑与 `NOT` 写 `OP_LOADK_BOOL`。循环按地址递增，折叠出的常量装载可继续参与后续相邻运算的折叠。

## 安全边界

- 算术使用带溢出检查的内建函数；溢出时保留原指令，让 VM 在原来位置抛出 `numeric_overflow`。本分支当时不折叠 `DIV`/`MOD`（除零错误与浮点除法语义不变）；后续 O1 除模/浮点除法折叠见 `docs/streams/opt-divmod.md`，非 nil 字面量后的 `IS_NIL` 折叠见 `docs/streams/opt-nil-fold.md`，`NOT` 的全字面量 truthiness 折叠见 `docs/streams/opt-not-fold.md`，布尔字面量 `NEG` 折叠见 `docs/streams/opt-bool-neg.md`，布尔字面量 `EQ`/`NEQ` 折叠见 `docs/streams/opt-bool-cmp.md`，字符串字面量 `EQK`/`NEQK` 折叠见 `docs/streams/opt-str-cmp.md`，字符串字面量 `ADD` 拼接折叠见 `docs/streams/opt-str-add.md`，字符串字面量 `INDEX_GET` 常量索引折叠见 `docs/streams/opt-str-index.md`，全整数字面量 `OP_CONCAT` 链折叠见 `docs/streams/opt-int-concat.md`，全浮点字面量 `OP_CONCAT` 链折叠见 `docs/streams/opt-float-concat.md`，布尔字面量按 intlike 参与常量折叠见 `docs/streams/opt-intlike.md`，字符串字面量关系比较折叠见 `docs/streams/opt-string-rel.md`。
- 只接受整数字面量装载。`bool`、`float`、字符串操作数，以及混合类型/动态类型路径不满足模式，全部保留；不会把 `true + 1`、`1 + 2.5` 按整数常量处理。
- 只折立即字面量，不做寄存器复制消除、常量传播、代数化简、强度削减或循环优化。
- 每个受控入口检查都在：跳入运算会跳过操作数装载，跳入第二条装载会破坏相邻性，因此这两种模式均不折叠。
- 不改变 `-O2` 原有的跳转穿透与不可达代码删除规则；不修改 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `FOLD_SOURCE` / `FOLD_EXPECTED` 与模式计数断言：

- `-O0`、`-O1`、`-O2` 运行同一脚本，输出逐字等于 `FOLD_EXPECTED`，其中覆盖负数字面量、`true + 1`、`1 + 2.5`、`try`/`catch` 捕获 int64 溢出以及折叠后触发常量分支折叠的条件。
- `-O0` 转储中暴露 8 个可折叠二元模式与 2 个一元模式；`-O1`/`-O2` 只保留那条会溢出的 `ADD`，`NEG`/`NOT` 模式清零。
- 同一脚本的指令数：`-O0` 73、`-O1` 72、`-O2` 69。
- `-O2` 编译出的 `.inim` 产物再运行，输出与解释路径一致。
- 转储解析正则现在接受所有字段为负数（此前会漏掉带负操作数的指令行）。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 完整 CTest：`ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 306`（其中 `compile_opt_regression` 通过）。
- 门禁 `check_baseline_counts`、`check_line_refs`、`check_obs_markers` 与文档检查（`check_doc_paths`、`check_docs_headings`、`check_links`、`check_md_fences`、`check_measured_refs`、`check_reading_provenance`、`check_obs_ledger`、`check_section_refs`、`check_word_refs`）均在当前工作树通过。

## 合并注意

`docs/STATUS.md` 的引擎行数基线与 `check_line_refs` 的全局引文增量是唯一全局量；本分支按当前工作树重取过，合并后以主线统一重取为准。
