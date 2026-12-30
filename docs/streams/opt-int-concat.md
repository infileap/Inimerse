# 流简报：`opt-int-concat`

- **分支**：`stream/fix-197`（主线工作树）
- **工作树**：`/home/sakiko/inimerse`
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-int-concat.md`
- **优化名**：`-O1` 全整数字面量 `OP_CONCAT` 链折叠

## 规则

`-O0` 不做变换；`-O1`/`-O2` 在现有常量折叠 pass 中运行本规则。编译器把 3 项以上左结合 `+` 链压成一条 `OP_CONCAT`；当该链的每个操作数寄存器都由紧邻的 `OP_LOADK_INT`/`OP_LOADK_I64`（经零条或一条逐槽 `OP_MOV`）提供，且不存在从链中部或 `OP_MOV` 进入的跳转目标时，按 VM 的左结合整数加法把整条链折叠为单个整数常量装载。

## 安全边界

- 只折全整数字面量链；浮点、布尔、字符串、容器及动态寄存器的 `OP_CONCAT` 保留原指令。
- 仅处理操作数个数 `r3` 在 3–69 的链（实现使用固定 70 项数组）；70 个及以上操作数的链保持不折叠。
- 任意中间加法发生 int64 溢出时不折叠，保留原 `OP_CONCAT` 让 VM 在原来的位置抛出 `numeric_overflow`。
- 外层循环入口守卫跳过 `OP_CONCAT` 本身的控制流入口；除首个操作数外，各 `OP_MOV` 与后续装载若为跳转入口则不折叠，避免跳转进入链中部改变语义。
- 只改写 `OP_CONCAT` 本身，不删除前面的装载/搬运指令；不改变 try 表、标签、调试行偏移，不触碰 wasm 后端、MIR 或 AOT 原生代码。
- 只声称语义等价与字节码折叠，不声称运行速度提升。

## 测试与实测证据

`tools/compile_opt.test.py` 新增 `CONCAT_FOLD_SOURCE` / `CONCAT_FOLD_EXPECTED`：

- 三个非溢出整型链在 `-O0`/`-O1`/`-O2` 下输出逐字为 `6`、`10`、`2147483649`；`-O0` 暴露 4 条 `OP_CONCAT`，`-O1`/`-O2` 只剩 1 条溢出链。
- 溢出守卫用例 `try { say 9223372036854775807 + 1 + 1 } catch (e) { say "overflow:" + str(e) }` 在三级输出均为 `overflow:numeric_overflow`。
- `python3 tools/compile_opt.test.py build/inimerse` → `compile opt: ok`。
- 全量 `ctest --test-dir build -j$(nproc)` → 307/307（见 `/tmp/ctest_intconcat2.log`）；`check_baseline_counts` 重取为 `src/` 71,635 行（`.c` 68,151 行）；文档门禁全部 rc=0。

## 合并注意

仅改宿主 VM 字节码优化器、回归测试和文档；合并时以主线统一重取的 `src/` 行数为准。
