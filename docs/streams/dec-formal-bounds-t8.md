# 第二条不变量：字节码跳转目标边界（P8）

T8 在 T1 的 17 个变体之后，给证明线加入第二条不变量：**跳转指令的目标
`ins.r2` 必须落在当前 `Bytecode.code[0..count)` 内**。这不是新语义，而是
执行器在取指前必须成立的下一个索引前提；它与 P6（寄存器操作数 `ins.r1`）
属于同一类"操作数字段由字节码提供、执行器没有守卫"的缺口。

## 读数

一条命令仍是：

    ./tools/z3bounds/run_bounds_proof.sh

输出末行（measured，2026-12-27）：

    SUMMARY|variants=20|pass=20|fail=0

P8 的三格：

    RESULT|P8|asis|sat|0.003
    MODEL|P8|asis|{"VM_FRAME_REGS": "1024", "ins_r2": "-1", "root_func_count": "0", "t_code_count": "0", "t_frame_cap": "2048", "t_reg_cap": "2097152", "t_sp": "0"}
    RESULT|P8|candidate_guard|unsat|0.002
    RESULT|P8|off_by_one|sat|0.002
    MODEL|P8|off_by_one|{"VM_FRAME_REGS": "1024", "ins_r2": "0", "root_func_count": "0", "t_code_count": "0", "t_frame_cap": "2048", "t_reg_cap": "2097152", "t_sp": "0"}

读法：

- `asis=sat`：无守卫时反例 `ins.r2=-1`、`code->count=0`；`t->ip` 被写成
  负数，下一次取指会读 `code[-1]`。
- `candidate_guard=unsat`：候选拒绝条件
  `ins.r2 < 0 || ins.r2 >= t->code->count` 下，越界目标不可满足。它只是
  模型里的候选补丁，**尚未改到 `src/vm/vm.c`**。
- `off_by_one=sat`：把上界写成 `>` 会放过 `r2 == count`，下一次取指读到
  最后一条指令之后一格，作为边界对照。

## 源码 pin 与自检

P8 锚在 `src/vm/vm.c:3799` 的 `t->ip = ins.r2;`；同一形状还出现在
`src/vm/vm.c:3803`（`JUMP_IF_FALSE`）和 `src/vm/vm.c:3808`
（`JUMP_IF_TRUE`），执行器在这些分支上都不检查目标。pin 表因此从
33 条增到 34 条（5 个文件），生成器自检常量随之更新：

- 生成脚本 `build/dverify/bounds_proof.py`：`bytes=43233`、
  `sha256=86374ba0c9b120fc`（前 16 位即 `SELF_CHECK_EXPECT_SHA256`）；
- `PINS|role=declared|files=5|pins=34|expect=34|declared=20|missing_from_table=0`；
- `--self-check-pins` 5/5、`--self-check-pin-table` 4/4、
  `--self-check-flag-modes` 5/5 全 PASS。

## 边界与下一步

T8 仍只证明**守卫算术**：它不证明编译器不会生成越界目标，也不证明 C
语义或运行时状态可达。P8 的 `asis=sat` 是缺陷读数，不是崩溃复现；
`vm_exec` 能从 `.im` 侧构造任意字节码字段（见 T1 §5 关于 P5/P6 的入口
讨论），因此它和 P6 一样属于"字节码操作数必须有校验"的输入前提。候选
守卫若要落地，应同时在 `bytecode_read`/`vm_exec` 的共同入口校验，并在
`src/vm/vm.c` 的三个跳转分支前拦截负值与越界目标。
