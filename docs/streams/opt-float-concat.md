# 流简报：`opt-float-concat`

- **目标**：`-O1`/`-O2` 折叠全浮点字面量的 `OP_CONCAT` 链。
- **范围**：`src/compiler/optimize.c`、`tools/compile_opt.test.py`、`docs/API.md`、`docs/STATUS.md`、`docs/streams/opt-peephole.md`、`docs/streams/opt-float-concat.md`。
- **优化名**：`-O1` 全浮点字面量 `OP_CONCAT` 链折叠。

## 语义

编译器把 3 项以上的左结合 `+` 链压成一条 `OP_CONCAT`。当链中每个操作数寄存器都由紧邻的 `OP_LOADK_FLOAT`（允许经一条逐槽 `OP_MOV`）提供，且除首个操作数外的装载/搬运不是控制流入口时，按 VM 的左结合 double 加法计算整条链，并在结果有限且每一中间结果都非零时，把 `OP_CONCAT` 原地改写为浮点池常量装载。

## 安全边界

- 只折 3–69 个操作数且全为浮点字面量的链；其他类型、动态寄存器的链保持原指令。
- 任何中间结果或最终结果为零（含 `-0.0`）或非有限（NaN/Inf）时不折叠，保留原链让 VM 产生原有结果。
- 外层控制流入口守卫跳过 `OP_CONCAT` 自身；链中部或 `OP_MOV` 为跳转入口时不折叠。
- 只改写 `OP_CONCAT`，不删除前置装载/搬运，不改 try 表、标签、调试行偏移，不触碰 wasm 后端、MIR 或 AOT。

## 证据

`tools/compile_opt.test.py` 的 `FLOAT_CONCAT_FOLD_SOURCE` 验证：

- `1.5 + 2.5 + 3.5` 在 `-O0`/`-O1`/`-O2` 输出 `7.5`。
- `0.0 + 0.0 + 0.0` 输出 `0`；`-O0` 暴露 2 条 `OP_CONCAT`，`-O1`/`-O2` 保留 1 条零结果链。
- 代码与测试提交 `b58acf89`；文档提交见 `docs/STATUS.md` 的对应记录。
- 文档提交后重建 bridge 并复跑全量 CTest：`100% tests passed, 0 tests failed out of 307`（`/tmp/ctest_floatconcat2.log`）。
