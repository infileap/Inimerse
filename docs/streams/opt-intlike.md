# 流简报：`opt-intlike`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-intlike.md`
- **优化名**：`-O1` / `-O2` 布尔字面量按 intlike 参与常量折叠

## 规则与语义

VM 的 `val_is_intlike` 把 `VAL_BOOL` 当作整数 0/1：算术、比较和逻辑运算都走整数语义。优化器此前只把 `OP_LOADK_INT`/`OP_LOADK_I64` 识别为整数字面量；本改动让 `OP_LOADK_BOOL` 也走 `loadk_int_value`，从而把 `true + 1`、`false * 5`、`true < 2`、`false == 0`、`true / 2`、`5 % true` 与整数操作数一起在 `-O1`/`-O2` 折叠为常量，`-O0` 保持原指令。

## 安全边界

- 仅字面量装载折叠；动态布尔/整数变量、带控制流入口的模式保持原指令。
- 溢出（`ADD`/`SUB`/`MUL`）仍保留原指令，由 VM 抛 `numeric_overflow`；`DIV`/`MOD` 的零除数保留原指令；非零有限结果才写 float 池。
- 不改 VM 语义、不触碰 wasm 后端/MIR/AOT 原生代码，也不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `INTLIKE_FOLD_SOURCE` / `INTLIKE_FOLD_EXPECTED` 与 `foldable_intlike_patterns`：

- `-O0`、`-O1`、`-O2` 运行输出逐字为 `2`、`0`、`true`、`true`、`0.5`、`0`。
- `-O0` 转储暴露 6 个 intlike 模式；`-O1`/`-O2` 清零。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 CTest：`100% tests passed, 0 tests failed out of 306`（274.65 sec 秒）；此前一次并发全量运行仅 `build_orphans_regression` 因 verse 探针目录瞬态失败，单独复跑通过。
- 基线重取：`71,537/68,053`；12 项文档/基线门禁与 6 个文档 CTest 通过。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；合并时由主线统一重取行数与测试证据。
