# 流简报：`opt-str-index`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-str-index.md`
- **优化名**：`-O1` 字符串字面量常量索引折叠（string literal INDEX_GET folding peephole）

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。若 `OP_INDEX_GET` 紧邻的两条指令分别为写入其 `r2` 的 `OP_LOADK_STRING` 与写入其 `r3` 的 `OP_LOADK_INT`，两条装载写入不同寄存器，且整数字面量索引落在该字符串的 `[0, strlen)` 内，则把 `OP_INDEX_GET` 原地替换为只含该单字节字符的 `OP_LOADK_STRING`。负数字面量经一元折叠后也形成相邻的 `OP_LOADK_INT`（其前一条 `LOADK_INT(abs)` 已因同一寄存器覆盖而死），只要该死装载不是控制流入口，同样按 `len + idx` 解析后折叠。

## 安全边界

- 外层循环入口守卫 `src/compiler/optimize.c:233`（`if (remove[i] || incoming[i]) continue;`）跳过跳转目标、TRY 边界与标签入口；第二条装载若为入口则不做折叠（`incoming[i - 1]` 守卫，`src/compiler/optimize.c:303`）。 [obs: 21bd54f4]
- 折叠直接相邻的“字符串字面量 + 整数字面量”模式，以及负数字面量折叠后形成的“字符串装载 + 死整数字面量装载 + 负索引装载”模式；两种模式都要求索引落在串内，越界保留原指令让 VM 返回 `nil`。负字面量模式的死装载 `i-2` 与索引装载 `i-1` 都不得是控制流入口，且死装载必须写索引寄存器，保证被覆盖前无可观察使用。 [obs: 1845a99a]
- 语义对齐 `src/vm/vm.c:3700` 的字符串索引分支：按字节取字符，越界为 `nil`；本规则不处理动态索引、数组/字典对象或越界折叠。 [obs: 21bd54f4]
- 新增字符串池项通过 `bytecode_add_string` 去重并复制；仅改写目标指令，不删除或移动其他指令，不改变 try 表、标签、调试行偏移。
- 不触碰 wasm 后端、MIR 或 AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `STR_INDEX_FOLD_SOURCE` / `STR_INDEX_FOLD_EXPECTED` 与 `foldable_str_index_patterns` 断言：

- `-O0`、`-O1`、`-O2` 运行 `"abc"[0]`、`"abc"[1]`、`"abc"[-1]`、`"abc"[9]`，输出逐字为 `a`、`b`、`c`、`nil`。
- `-O0` 暴露 3 个直接相邻可折叠索引模式；`-O1`/`-O2` 仅剩 1 个越界模式，且只保留 1 条 `OP_INDEX_GET`（越界）；`"abc"[-1]` 的负字面量双装载形态在串内折叠为 `c`。 [obs: 1845a99a]
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → `100% tests passed, 0 tests failed out of 307`（`/tmp/ctest_stridx2.log`）。
- `check_baseline_counts` 重取为 `src/` 71,584 行（`.c` 68,100 行）；`check_line_refs` 断言 0、`check_obs_markers`、`check_obs_ledger` 与其余文档门禁均 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；引擎行数按当前工作树重取（`check_baseline_counts` 报 STALE 后重取为 `71,584/68,100`），合并时以主线统一重取为准。
