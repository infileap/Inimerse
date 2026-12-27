# 第二条不变量：字节码跳转目标边界（P8）

T8 在 T1 的 17 个变体之后，给证明线加入第二条不变量：**跳转指令的目标
`ins.r2` 必须落在当前 `Bytecode.code[0..count)` 内**。这不是新语义，而是
执行器在取指前必须成立的下一个索引前提；它与 P6（寄存器操作数 `ins.r1`）
属于同一类"操作数字段由字节码提供"的输入前提。T8 最初把它记为缺陷读数，
随后把候选守卫真正落到了 `src/vm/vm.c` 的三个跳转分支；模型从
`asis=finding` 改为 `asis=proof`。

## 读数

一条命令仍是：

    ./tools/z3bounds/run_bounds_proof.sh

输出末行（measured，2026-12-27）：

    SUMMARY|variants=20|pass=20|fail=0

P8 的三格：

    RESULT|P8|asis|unsat|0.002
    RESULT|P8|drop_guard|sat|0.002
    MODEL|P8|drop_guard|{"VM_FRAME_REGS": "1024", "ins_r2": "-1", "root_func_count": "0", "t_code_count": "0", "t_frame_cap": "2048", "t_reg_cap": "2097152", "t_sp": "0"}
    RESULT|P8|off_by_one|sat|0.002
    MODEL|P8|off_by_one|{"VM_FRAME_REGS": "1024", "ins_r2": "0", "root_func_count": "0", "t_code_count": "0", "t_frame_cap": "2048", "t_reg_cap": "2097152", "t_sp": "0"}

读法：

- `asis=unsat`：源码里已有拒绝条件
  `ins.r2 < 0 || ins.r2 >= t->code->count`，越界目标不可满足。
- `drop_guard=sat`：删掉守卫后反例 `ins.r2=-1`、`code->count=0`；`t->ip`
  会被写成负数，下一次取指会读 `code[-1]`。这是守卫是必要条件的负控。
- `off_by_one=sat`：把上界写成 `>` 会放过 `r2 == count`，下一次取指读到
  最后一条指令之后一格，作为边界对照。

## 源码 pin 与自检

P8 守卫锚在 `src/vm/vm.c:3799` 的
`if (ins.r2 < 0 || ins.r2 >= t->code->count) {`；存储点 `t->ip = ins.r2;`
在 `:3805`，另外两个条件跳转在 `:3810` 和 `:3823` 应用同一守卫。pin 表
因此从 33 条增到 35 条（5 个文件，守卫行和存储行都 pin），生成器自检
常量随之更新：

- 生成脚本 `build/dverify/bounds_proof.py`：`bytes=43143`、
  `sha256=7053c83c153255af`（前 16 位即 `SELF_CHECK_EXPECT_SHA256`）；
- `PINS|role=declared|files=5|pins=35|expect=35|declared=20|missing_from_table=0`；
- `--self-check-pins` 5/5、`--self-check-pin-table` 4/4、
  `--self-check-flag-modes` 5/5 全 PASS。

## 边界与下一步

T8 仍只证明**守卫算术**：它不证明编译器不会生成越界目标，也不证明 C
语义或运行时状态可达。守卫已在实际执行器三个跳转分支落地，直接拦截
负值与越界目标并置 `vm->last_error`；读取器/编译器共同入口的校验仍是
另一层纵深防御。`vm_exec` 能从 `.im` 侧构造任意字节码字段（见 T1 §5
关于 P5/P6 的入口讨论），因此它和 P6 一样属于"字节码操作数必须有
校验"的输入前提。
