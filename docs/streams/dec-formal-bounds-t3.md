# 有界证明 T3：三前端等价的探针表——从源码重生成，不是手抄

本页接 T1（VM 索引守卫的 SMT 有界证明，`docs/streams/dec-formal-bounds.md`）与 T2（栈平衡的可抽性，`docs/streams/dec-formal-bounds-t2.md`）。
T3 的问题是：同一段源码过三个前端（C 前端、自举前端、将来的字节码镜像），读数是否一致。
本页**不证等价**，只交它的前置：那张探针表本身必须能**从源码重生成**。
手抄的「30 个构造、28 same、2 differ」在本页视同无效——这正是 T2 页 §3 记的病：形状没印出来的读数，读者无法复核。

## 0. 边界与标签

- `measured` = 本页命令在页面标明的树上跑出来的；`asserted` = 写下来但没跑；`proved` = 求解器 unsat（本页没有求解器参与）。
- 三种读数状态分开，不混：`same`（两端同 rc、同 MARK）、`differ`（同 rc、MARK 不同）、`unexplained`（不是 same 又写不出 why）。
  最后一种一律计数；把它压成 0 的通行做法是不给它开口——本页不给这个口。

## 1. 一条命令

    python3 tools/z3bounds/extract_probe_table.py --bin /tmp/z3build/inimerse

退出码：0 = 读数与自证一致；1 = 自证不符（pinned baseline 或 `unexplained`）；2 = 这棵树不像工具描述的那棵（源码表或二进制缺失）。
二进制必须**树外构建**，否则 `build/` 会进 worktree 的未跟踪清单：`cmake -S /tmp/wt-z3c -B /tmp/z3build -DCMAKE_BUILD_TYPE=Release && cmake --build /tmp/z3build -j`。

## 2. 表从源码来，不从名字来

表取自 `tools/dec_construct_matrix.py:37`（`PROBES` 那行）[obs: 13e14f9]：用 `ast` 解析该文件的语法树，再 `ast.literal_eval` 那个列表，**不 import 该模块**。
理由不是洁癖：模块一旦被 import，它交出来的表与它文件里的表可以是两个东西；而「同一个构造」在不同树上必须是同一段程序。
同名的 `LIBX` 一并取出，它的 sha 印在 `SOURCE` 行——探针 `import` 依赖它，漏了它就是拿两个不同的夹具比读数。

每个构造的源码正文另落盘一份（当前 90 份）并写 `manifest.json`，每行还带 `script_sha256`（正文 sha 前 8 位）：
没有这个 sha，「同一个构造」只是同一个名字。

## 3. 读数（本页所有粘贴块产生于树 `13e14f9`，`src/`、`selfhost/` 与读数一致）

    SOURCE|tools/dec_construct_matrix.py:36|table=PROBES|libx_sha256=e64ba670
    BIN|path=/tmp/z3build/inimerse|sha256=f656c142|size=899136
    SELFHOST|selfhost/compiler.im|sha256=7f4ebff5
    VERDICTS|same=28|differ=2|c-fails=0|sh-fails=0|skip=0
    CASES|total=30|same=28|differ=2|from_source=tools/dec_construct_matrix.py:36
    UNEXPLAINED|n=0|
    SCRIPTS|dir=/tmp/z3work/probe_scripts|n=30|manifest=/tmp/z3work/probe_scripts/manifest.json
    EXPECT|total=30|same=28|differ=2|status=match|source=pinned-baseline

逐行形态是 `case=<名>|script_sha256=<8>|c=<rc>:<MARK>|sh=<rc>:<MARK>|verdict=<判定>|why=<理由>`，
例如 `case=recursion|script_sha256=7c5a3244|c=0:MARK=55|sh=0:MARK=55|verdict=same|why=-`。
`c=` 与 `sh=` 是**读数**，不是通过标记：`c-fails` 表示 C 前端自己就没印 MARK（探针坏了），`sh-fails` 表示自举端超时或 rc 不同——三类失败各有名字，不合并成「differ」。

## 4. 两个 differ：名字、why、逐字证据

    WHY|repeat-count|<why>|sh_first_error=parse error: 期望 : 但得到 [=] 第3行
    WHY|do-until|<why>|sh_first_error=parse error: 期望 : 但得到 [=] 第3行

- `repeat-count`：`repeat 3 { i = i + 1 }`，C 端 `MARK=3`，自举端 `MARK=0`，**两端 rc 都是 0**。
  自举端把块体解析失败（`parse error: 期望 : 但得到 [=]`），却照跑照退 0——**静默错答案，不是拒绝**。
- `do-until`：`do { i = i + 1 } until i == 3`，同上，`MARK=3` vs `MARK=0`，rc 都 0，首条 stderr 逐字相同。

这两条差异比报错更危险：报错会被人看见，`rc=0` 不会。也正因为如此，本页把它们标 `differ` 并写 why，而不是塞进「sh-fails」这个更省事的桶。
（这是读数，不是修：本页不动 `src/`、`selfhost/`。）

## 5. 自证的边界：`EXPECT` 是 pinned baseline，不是重算

`EXPECT` 那一行写死的 30/28/2 是**旧读数**，作用是挡住「数变了没人发现」；它不是再从源码推出来的数。
差一个数退出 1 并打印 `EXPECT-FAIL|... != pinned ...`；`unexplained` 非 0 同样退出 1。
派生数（`CASES|...`、`VERDICTS|...`）全部由本轮测量得出；两者对不上时，**先信派生数**，再改 baseline——反过来就是把工具调到符合记忆。

但"先信派生数"不等于"立刻改 baseline"：baseline 红了要先鉴定病因。三种红（pin 漂了 / 模型变了 /
工具或环境坏了）各有一条鉴别命令，写在 T5 页 §12；那里的判据是通用的，不限于 z3 模型，本页的
`EXPECT-FAIL` 也适用同一次序：先看有没有被点名的行，再看派生数是否自洽，最后才在两棵树上对照。

## 6. 这张表不能代替 T3

30 个构造覆盖的是语言表面的一角，且每个探针只印一个 MARK：表说明「这些探针上两端一致」，不说明「两端等价」。
要走到等价命题还差三样：三个前端各自的语义定义（哪一层是规范）、有界输入域（探针空间之外怎么抽）、以及那 2 条 differ 的**判定**——「镜像缺语句形态」还是「语义不同」是镜像车道的判断，本页只交读数与 why。

## 7. 树号、改动清单、没做的事

- 树号：`13e14f9`，分支 `z3bounds-t1`，基 `origin/main` = `9a3e53a`；worktree `/tmp/wt-z3c`（已 `git worktree lock`）。本页所在提交号不写死，用 `git log -1 -- docs/streams/dec-formal-bounds-t3.md` 取——页内自指会随提交漂移。
- 新增：`tools/z3bounds/extract_probe_table.py`、本页。**未改** `src/`、`selfhost/`、`tools/dec_construct_matrix.py`、门禁脚本与 CTest 计数——表一开始就能抽，不需要改它。
- 没做：CTest 注册（门禁处没有 z3，而且本表不是证明，注册即 SKIP，而 skip 不是 pass）；三前端等价命题本身；镜像侧的 op 覆盖对账（T2 §8 的 `MIRROR` 只给了读数）。
- 二进制 provenance：`BIN` 行给了 sha 与大小，但**构建来源不写在二进制里**——它是从 `13e14f9` 的树外构建来的，这一点只能靠本页这句散文与上面的构建命令对上，不能靠 `strings` 验。

## 8. 后续读数：repeat/do/continue/unless/类型声明已修（2026-12-27）

`selfhost/parser.im` 现在解析 `repeat`、`do { } until`、`continue`、`unless` 与 `int/float/str/bool/array` 类型声明，`selfhost/compiler.im` 为循环生成计数循环/条件回跳并把 `continue` 补到各循环的增量起点，`unless` 解析为条件取反的 `if`，无初值类型声明按 C 前端对局部写 0、对顶层写空数组；`docs/streams/dec-progress.md` 第 3 级的自举定点探针同批给出读数。

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=68 same=65 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --dump /tmp/z3work/probe_scripts
→ VERDICTS|same=41|differ=1|c-fails=0|sh-fails=0|skip=0
→ CASES|total=68|same=65|differ=3|from_source=tools/dec_construct_matrix.py:38
→ EXPECT|total=68|same=65|differ=3|status=match|source=pinned-baseline|note=the baseline is a pinned reading,derived numbers above are measured
```

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 已从 `30/28/2` 更新到 `30/30/0`，再随 `continue-loops`/`unless-else` 两个新探针更新为 `32/32/0`，再随 `type-decls` 更新为 `33/33/0`，再随 `for-range-sugar` 更新为 `34/34/0`，再随 `range-single-arg` 更新为 `35/35/0`，再随 `throw-uncaught` 更新为 `36/36/0`，再随 `yield-statement` 更新为 `37/37/0`，再随 `yield-in-loop`/`restart-thread` 更新为 `39/39/0`，再随 `member-meta` 更新为 `40/40/0`，再随 `compound-assign` 与 `member-meta-container-int` 更新为 `42/41/1`，再随 `const-decl` 更新为 `43/42/1`，再随 `const-function` 更新为 `44/43/1`，再随 `const-function-undeclared` 与 `global-decl-undeclared` 更新为 `46/43/3`，再随 `record-basic` 更新为 `47/44/3`，再随 `declare-basic` 更新为 `48/45/3`，再随 `include-statement` 更新为 `49/46/3`，再随 `block-basic` 更新为 `50/47/3`，再随 `tag-basic` 更新为 `51/48/3`，再随 `type-basic` 更新为 `52/49/3`，再随 `membership-in` 更新为 `53/49/4`（随后修复 `in` 运算符，现为 `53/50/3`），再随 `in-precedence` 更新为 `56/53/3`，再随 `recorded-basic` 更新为 `57/54/3`，再随 `case-basic` 更新为 `58/55/3`，再随 `case-compare` 更新为 `59/56/3`，再随 `case-in`、`case-match` 更新为 `61/58/3`，再随 `case-wildcard` 更新为 `62/59/3`，再随 `case-guard` 更新为 `63/60/3`，再随 `case-guard-bind` 更新为 `64/61/3`，再随 `case-guard-comma` 更新为 `65/62/3`，再随 `single-body` 更新为 `66/63/3`，再随 `case-else-guard` 更新为 `67/64/3`，再随 `case-else-guard-fallthrough` 更新为 `68/65/3`（`differ=3` 是三个 pinned expected-differ，`WHY` 记录 route-local 池槽边界与全局名解析时机差异，不是 unexplained）；同形差异再次出现成为 unexplained 的判据不变。§4 的两个 `differ` 及其逐字证据保留为树 `13e14f9` 上的历史读数；§5 描述的 pinned baseline 是本次更新前的值。§6 末尾所说「那 2 条 differ 的判定」已随两条语句形态落地，不再是待判项。

## 9. 后续读数：try/catch/finally 已修（2026-12-27）

`selfhost/parser.im` 现在解析 `try { } [catch [(var)] { }] [final|finally { }]`，`selfhost/compiler.im` 按 C 的 `STMT_TRY` 发射 `OP_TRY_START`/`OP_TRY_END` + handler/finally 与 `[start,end,catch,var,ignore]` 异常表，`return` 前按从内到外内联活动 finally；`--emit` 文本与 `--emit-inimbc` 都写出 try 表；`src/runtime/vm_exec_builtin.c` 的 `bc_from_data` 读取自举产物字典的 `tries` 并重建异常表（否则 `vm_exec` 路径会丢掉 try 表）。新增五个探针 `try-catch-trigger`、`try-catch-not-triggered`、`try-finally-return`、`try-rethrow-order`、`try-bare-swallow`。

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=73 same=70 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --dump /tmp/z3work/probe_scripts
→ VERDICTS|same=70|differ=3|c-fails=0|sh-fails=0|skip=0
→ CASES|total=73|same=70|differ=3|from_source=tools/dec_construct_matrix.py:38
→ EXPECT|total=73|same=70|differ=3|status=match|source=pinned-baseline|note=the baseline is a pinned reading,derived numbers above are measured
```

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `68/65/3` 更新为 `73/70/3`；五个新探针均为 `same`，三个 expected-differ 不变（`WHY` 未改）。自举定点同轮读数为 `stage1=stage1-again=stage2=image-text=3e8b0e20…`（12616 行 / 218824 B），INIMBC 镜像 `ff87b907…`（5303 行 / 190452 B），C 前端生成的 INIMBC 镜像 188746 B。

边界：`ignore` 不进入 INIMBC（与 C writer 的 4 字段格式一致，读侧按 0 补；C 端 `bytecode.h` 已注明它是 runtime-only 字段）；`catch`/`finally` 的空块按 C 的语句数（而非子句有无）决定 `ignore` 与重抛尾；`try` 体内 `break`/`continue` 跳过 finally 与 `OP_TRY_END` 是 C 的既有行为，矩阵未覆盖悬挂异常栈；C 在 finally 内联路径对 `break`/`continue` 的编译期错误诊断未在自举侧复制。

## 10. 后续读数：case-try、str parity、trim/upper/lower 与 structured-case（2026-12-27）

在 §9 的 try/catch/finally 之后，主线又合入四批 selfhost 工作：`a942d348`（`str` 与 C 对齐）、`4725cf16`（`case try` Result 模式）、`8482e468`（`trim`/`upper`/`lower` 的 .im 实现）和 `6a0a5bbc`（结构化 `case` 模式）。最新读数为：构造矩阵 `probes=78 same=75 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；pinned baseline `total=78 same=75 differ=3`，已用 `extract_probe_table.py --bin ./build/inimerse --root .` 实测 `CASES|total=78|same=75|differ=3` 与 `EXPECT|total=78|same=75|differ=3|status=match|source=pinned-baseline`；自举定点 stage1/again/stage2/image-text `0ee910de…`（13864 行 / 240465 B），INIMBC 镜像 `4ab69d31…`（5873 行 / 209197 B），C 前端生成的 INIMBC 镜像 206813 B。paired probe：`STR 23/23`、`BOOL 23/23`、`helper-vs-C TRIM/UPPER/LOWER 37/37`、route 11/11 agrees；`dec_equivalence`：`registry=471 recognised=66 dispatched=36 forwarded=30 reimplemented=6 independent=8`。边界：结构化 `case` 已实现（普通 `case` 非 try 顶层 dict 的深层 ident/list 自举递归绑定是相对 C 的语义超集）；`case try` 多 pattern / 非 ok(err) 单 pattern 分支未扩展，`case_collection_patterns` 因 selfhost `~` range 词法缺口无法解析；`line_refs` 门禁已绿（`check_line_refs --report` 在 `af0819b3` 实测 0 断言），红灯已清。§9 及之前的数字保留为各轮历史读数。

## 11. 后续读数：自举 `~` 区间字面量（2026-12-27）

`selfhost/lexer.im` 词法化 `~`，`selfhost/parser.im` 解析与 C 相同的区间字面量形态（`[a~b]`、`(a~b)`、`[a~b)`、`(a~b]`、`[~b]`、`[a~]`、`[~]`、`[1~]`），`selfhost/compiler.im` 发射 `OP_SET_INTERVAL`（52）并按 C 的 `EXPR_SETINTERVAL` 默认 ±1e308 边界与 flag 位编码；`Z+`/`Z-` 命名集合、`Float1`/`Float2` 区间集合、`type` 集合与 `in` 成员/case 模式均与 C 同读数。新增矩阵探针 `interval-literals` 与 `case-collection-patterns`；`vtest/case_collection_patterns_v04.im` 在两个前端下输出同为 `coll positive-type=42` / `coll range-hit=7` / `coll wildcard-hit=999`（rc=0）。

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=77|differ=3|c-fails=0|sh-fails=0|skip=0
→ CASES|total=80|same=77|differ=3|from_source=tools/dec_construct_matrix.py:38
→ EXPECT|total=80|same=77|differ=3|status=match|source=pinned-baseline
```

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `78/75/3` 更新为 `80/77/3`。`selfhost-inimbc-float` 补上浮点池后重新实测自举定点：stage1 / stage1-rerun / stage2 / image-text `9d7cdf2595bee777ddf38372b1a82dacba8a8d7bd433192af7f6dee7de2ee822`（14903 行 / 258094 B），INIMBC 镜像 `d7200c415164eef3d9714a60c871393e3a28b3da392a9df17e5bbb536a723893`（6269 行 / 224575 B），C 前端生成的 INIMBC 镜像在 probe 的输出目录下实测 222394 B（合并后主树；隔离 worktree 同探针为 222442 B）；`image1 == image2`。C 前端 INIMBC 为每个被编译模块记录一条相对输出产物目录的路径，字节数因此随输出目录深度和源码 checkout 路径变化；本节此前版本测得的 222840/222831/222858/222867 B 属同一机制的不同树/目录读数，仅作历史记录，因此不把该字节数作为固定基线。

边界：C 前端 `looks_like_interval` 在首个参数后只要前瞻中出现（含嵌套括号内）`~` 就按区间解析、`Z(...)` 内建集合名后紧跟 `(` 一律按区间解析，自举侧照抄该行为；`Z+[~2]` 这类 C 本身不接受的形态在两侧都不接受。自举编译器对超出 int32 的整数字面量仍只发 `OP_LOADK_INT`（C 在此范围改发 `OP_LOADK_I64`），因此超大整数字面量在开区间比较中与 C 不同，这是既有数字字面量缺口而非区间降级差异。自举 INIMBC writer 现已支持浮点池（经新增公开宿主内建 `float_bits`），含默认 ±1e308 开边界的程序可经自举 `--emit-inimbc` 落盘；残留边界是 C writer 用 native-endian `fwrite(double)` 而自举 writer 固定写 LE（仅小端主机一致，既有整数池同样如此），selfhost parser 仍丢 `-0.0` 字面量符号，NaN/inf 无字面量覆盖。§10 及之前的数字保留为各轮历史读数。

## 12. 后续读数：record tag / with 标签（2026-12-27）

`selfhost/parser.im` 现在解析 `record`/`recorded` 的 tag 列表（`store`/`scope`/`merge` 及 `record default store`）与 `with scope: ..., store: ..., merge: ... { ... }` 的标签列表，并在赋值语句的 `(store: ..., scope: ..., merge: ...)` 位置标签上保留同样的标签数组；`selfhost/compiler.im` 按 C 的 `comp_tag_value` 合法值表把标签编码成 `store | scope<<2 | merge<<4`，`OP_RECORD` 的 `(meta << 16) | sidx` 打包与 `src/compiler/compiler.c` 的 `comp_record_meta` 一致；`with` 标签维护按 C `tag_stack` 行为的栈，赋值隐式 record（含 `with` 内无初值类型声明后的赋值）继承当前栈顶标签，函数内赋值不产生隐式 record；显式 `record` 后再次赋值只发 `STORE_GLOBAL`，不重发 `OP_RECORD`。新增 10 个矩阵探针：`record-tags-meta`、`with-tags-meta`、`assign-paren-tags`、`with-tags-nested`、`with-tags-implicit-decl`、`record-tags-already`、`record-tags-invalid`、`record-default-store`、`with-tags-in-function`、`assign-tags-index`，全部通过 `EXPECTED_OUTPUT` 与 C/selfhost 输出逐字比对（元数据经 `record_get` 读取 `store`/`scope`/`merge`）。

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=91 same=88 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=88|differ=3|c-fails=0|sh-fails=0|skip=0
→ CASES|total=91|same=88|differ=3|from_source=tools/dec_construct_matrix.py:38
→ EXPECT|total=91|same=88|differ=3|status=match|source=pinned-baseline
```

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `80/77/3` 更新为 `91/88/3`；三个 expected-differ 不变（`WHY` 未改）。自举定点：stage1 / stage1-rerun / stage2 / image-text 文本 `5aaadebbbce968a3f57fe714ffb942e536f6eafcab28ec7f55cfe009ba1b6d6d`（15,541 行 / 269,152 B），INIMBC 镜像 `4da167d797b87cd7d143605df68e813f22fef3fa531696dfd2330b8503508200`（6,576 行 / 234,207 B）；C 前端生成的 INIMBC 镜像在 probe 输出目录下实测 232,230 B（输出目录相关，不作固定基线）；outlet `gen1-vs-gen2 same` 同 hash。

边界：record 持久化的 C/selfhost 不对称已修复（嵌套 `vm_exec` 同时隔离/恢复 `record_meta`、`record_names`；矩阵打印 `record-persistence: C={"hp":10} SH={"hp":10} status=matched`，并有 `tools/vm_record_persist.test.py` 回归）；`record default store` 在 VM 中无读取者，探针只验其语法与后续显式标签；标签值按 C 的字符串表编码（未知/非字面量值编码为 0）。

## 13. 后续读数：自举 `%` 降级（2026-12-28）

自举编译器 `selfhost/compiler.im` 的二元运算降级此前没有 `%` 分支：`%` 是自举解析器接受的乘性运算符（`selfhost/parser.im:132`），C 前端在此处发 `OP_MOD`（`src/compiler/compiler.c:927`），自举则直接返回未写入的寄存器。分支 `ir/selfhost-modulo`（基于 `38260786`）在 `selfhost/compiler.im:413` 的 `/` 分支同一行补发 `OP_MOD`（`src/compiler/bytecode.h` 中值为 50）；补丁写在同一行是为了不移动既有文档行号引用。 [obs: 38260786]

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=92 same=89 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=89|differ=3|c-fails=0|sh-fails=0|skip=0
→ EXPECT|total=92|same=89|differ=3|status=match|source=pinned-baseline
```

其中 `CASES` 行原文：`→ CASES|total=92|same=89|differ=3|from_source=tools/dec_construct_matrix.py:38` [obs: 38260786]

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `91/88/3` 更新为 `92/89/3`；新增探针 `modulo-arithmetic` 断言 `5 % 2`、`-7 % 3`、`7 % -3`、`42 % 5` 在 C 与自举路由下逐字一致（`MARK=1,-1,1,2`）；三个 expected-differ 不变（`WHY` 未改）。自举定点（`tools/dec_selfcompile_probe.py --bin ./build/inimerse`）：stage1 / stage1-rerun / stage2 / image-text 文本 `0c2fad1ae3446aa767c22f49c7487627c9262b2df4e33850b7bdff2c05843dec`（15,552 行 / 269,341 B），INIMBC 镜像 `5034c9234d6eb74df2ef55cc3390c0552c93616c06748a5b5c733b68762d87c0`（6,579 行 / 234,373 B）；C 前端生成的 INIMBC 镜像最近一次本工作树读数 232,396 B（2026-12-28 在 `79b739e6` 上 `dec_selfcompile_probe` 的 `artifact-format` 输出；同次输出自举产物 234,373 B，差距 1,977 B、约 0.84%；输出目录相关，不作固定基线）；`image1 == image2`。
## 14. 后续读数：自举大整数字面量降级（2026-12-28）

已知边界：自举编译器对整数常量此前只发 `OP_LOADK_INT`（32 位），超出 int32 的值被截断；C 前端对超出 int32 的整数字面量发 `OP_LOADK_I64`（`src/compiler/compiler.c:603`），低/高 32 位分放 r2/r3，VM 在 `src/vm/vm.c:3248` 合成有符号 64 位。分支 `ir/selfhost-large-int`（基于 `11ce42c6`）在 `selfhost/compiler.im:309` 的整数常量分支按同一阈值改发 `OP_LOADK_I64`（枚举值 67），r2/r3 用既有 `bit_and`/`shr` 内建拆半；补丁保持原行数，未移动既有行号引用。 [obs: 11ce42c6]

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=93 same=90 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=90|differ=3|c-fails=0|sh-fails=0|skip=0
→ EXPECT|total=93|same=90|differ=3|status=match|source=pinned-baseline
```

其中 `CASES` 行原文：`→ CASES|total=93|same=90|differ=3|from_source=tools/dec_construct_matrix.py:38` [obs: 11ce42c6]

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `92/89/3` 更新为 `93/90/3`；新增探针 `large-int-literal` 断言 `5000000000`、`9007199254740993`、`-5000000000` 及比较/取模在 C 与自举路由下逐字一致（`MARK=5000000000,9007199254740993,-5000000000,true,0`）；三个 expected-differ 不变（`WHY` 未改）。自举定点（`tools/dec_selfcompile_probe.py --bin ./build/inimerse`）：stage1 / stage1-rerun / stage2 / image-text 文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B），INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；C 前端生成的 INIMBC 镜像字节数随输出目录变化，不作固定基线；`image1 == image2`。
## 15. 后续读数：wasm MIR 根返回（2026-12-29）

分支 `ir/wasm-mir-return`（基于 `57a41275`）给 wasm MIR 路径补根函数的 `OP_RETURN`：VM 的 `L_RETURN`（`src/vm/vm.c:4145`）在 `frame_count == 0` 时把返回值写进 `t->result` 后停止运行，CLI 不打印该值也不改退出码；非根返回需要把值交给调用者，但本路径不支持 `OP_CALL_FUNC`。解析器只在 `}` 或 EOF 前接受无值 `return`（`src/parser/parser.c:1618`），编译器为它发 `OP_RETURN`（`src/compiler/compiler.c:2979`）。实现上根函数返回发 `W_RETURN`，函数体返回按名拒绝；`OP_RETURN` 之后的代码仍为其他分支路径发射。 [obs: 57a41275]

构造矩阵与 probe table 的读数：

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=94 same=91 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=91|differ=3|c-fails=0|sh-fails=0|skip=0
→ EXPECT|total=94|same=91|differ=3|status=match|source=pinned-baseline
```

其中 `CASES` 行原文：`→ CASES|total=94|same=91|differ=3|from_source=tools/dec_construct_matrix.py:38` [obs: 57a41275]

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `93/90/3` 更新为 `94/91/3`；新增探针 `top-level-return` 断言顶层 `if true { say "MARK=inside"; return 5 }` 后的 `say "MARK=after"` 不执行，C 与自举路由逐字一致（`MARK=before`/`MARK=inside`）；三个 expected-differ 不变（`WHY` 未改）。自举定点（`tools/dec_selfcompile_probe.py --bin ./build/inimerse`）：stage1 / stage1-rerun / stage2 / image-text 文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B），INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；C 前端生成的 INIMBC 镜像本工作树读数 233,229 B，不作固定基线（输出目录相关）；`image1 == image2`；outlet `gen1-vs-gen2` 同镜像。

wasm MIR 读数：`kMirCases` 28→29；`IR-WASM-MIR-TABLE|impl=mir|cases=29|enum=67`、`IR-WASM-MIR-CLAIMS|claimed=29|driven=29|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=6|walks=yes|moved=29|driven=29|enum=67|agree-program=no|incomplete=38|gate=reported`、`IR-WASM-MIR-KIND-CONFLICT|rows=134|writes=543|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2`、`WALK|rows=134|agrees=134|problems=0`、`OP_RETURN rows=3 rows-agree=3`；still-on-ast 38 个。`check_baseline_counts` 的 `src/` 68,061 行 / `.c` 64,770 行（11/11 match）与 `check_line_refs` assertions=0 均通过；相关 CTest 25/25 passed。 [obs: 57a41275]

## 16. 后续读数：wasm MIR 字符串值模型（2026-12-29）

分支 `ir/wasm-mir-string`（基于 `3f49e740`）给 wasm MIR 路径补 `OP_LOADK_STRING` 与最小字符串值模型：VM 的 `L_LOADK_STRING`（`src/vm/vm.c:3260`）从 `string_pool[r2]` 取字符串并按需 intern 成 `VAL_STRING`；本路径新增第 6 个宿主导入 `env.im_print_string(i32,i32)` 与数据段（AST 路径仍固定 5 个导入），把字符串字面量打包为低 32 位数据偏移、高 32 位字节长度的 i64 local，`OP_SAY` 拆出 ptr/len 调导入；`OP_MOV` 传播字符串 kind，目标原为 float 时用预留额外 i64 local 重标签；`OP_NOT`/`OP_AND`/`OP_OR` 与数值/比较 opcode 收到字符串源时按名拒绝。 [obs: 3f49e740]

构造矩阵与 probe table 的读数：

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=95 same=92 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

```
python3 tools/z3bounds/extract_probe_table.py --bin "$PWD/build/inimerse" --root .
→ VERDICTS|same=92|differ=3|c-fails=0|sh-fails=0|skip=0
→ EXPECT|total=95|same=92|differ=3|status=match|source=pinned-baseline
```

其中 `CASES` 行原文：`→ CASES|total=95|same=92|differ=3|from_source=tools/dec_construct_matrix.py:38` [obs: 3f49e740]

`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `94/91/3` 更新为 `95/92/3`；新增探针 `string-literal-say` 断言 `say "MARK=hello"` 在 C 与自举路由下逐字一致；三个 expected-differ 不变（`WHY` 未改）。自举定点（`tools/dec_selfcompile_probe.py --bin ./build/inimerse`）：stage1 / stage1-rerun / stage2 / image-text 文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B），INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；C 前端生成的 INIMBC 镜像本工作树读数 233,229 B，不作固定基线（输出目录相关）；`image1 == image2`；outlet `gen1-vs-gen2` 同镜像；paired `loadable=yes`、`selfhost route cases=293 agrees`。

wasm MIR 读数：`kMirCases` 29→30；`IR-WASM-MIR-TABLE|impl=mir|cases=30|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=137|writes=553|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2`、`IR-WASM-MIR-CLAIMS|claimed=30|driven=30|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=6|walks=yes|moved=30|driven=30|enum=67|agree-program=no|incomplete=37|gate=reported`，still-on-ast 37 个；`OP_LOADK_STRING rows=2 rows-agree=2`、`OP_NOT rows=9 rows-agree=9`。`check_baseline_counts` 的 `src/` 68,786 行 / `.c` 65,417 行（11/11 match）与 `check_line_refs` assertions=0 均通过；`check_obs_markers` 2984 citations / records 558 / pointers 2426 / delta +192（ceiling 192）；`check_obs_ledger` 15/15 PASS；aot_mir_cover PASS（`accepted=405|of=29|covered=29|same-as-interpreter=405`）；相关 CTest 12/12 passed（含 `wasm_mir_cover_regression`、`wasm_mir_cover_selfcheck_regression`、`aot_mir_cover_regression`、`aot_mir_cover_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_selfcheck_regression`、`line_refs_report_regression`、`obs_ledger_regression`、`obs_ledger_selfcheck`、`obs_markers_selftest`、`wasm_backend_regression`）。 [obs: 3f49e740]

本轮 IR 收敛增量（`ir/wasm-mir-eqk`，基于 `3c3db5b4`）给 wasm MIR 路径补 `OP_EQK`/`OP_NEQK`：字符串池常量比较按字符串打包 local 的长度与数据段字节逐项比较，非字符串操作数结果为常量 false/true；`kMirCases` 30→32、`WALK_CASES` 新增 14 行，`IR-WASM-MIR-VERDICT|PASS|...|moved=32|driven=32|enum=67|incomplete=35`。新增构造矩阵探针 `string-equality`，`tools/z3bounds/extract_probe_table.py` 的 `BASELINE` 从 `95/92/3` 更新为 `96/93/3`；三个 expected-differ 不变（`WHY` 未改），probe table 读数 `CASES|total=96|same=93|differ=3|from_source=tools/dec_construct_matrix.py:38`、`EXPECT|total=96|same=93|differ=3|status=match|source=pinned-baseline`；`check_baseline_counts` 的 `src/` 由 69,287/65,890 更新为 69,363/65,966（11/11）；`check_line_refs` assertions=0；自举定点、outlet 与 paired 读数不变（文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`、镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`、paired route 293 agrees）；dump 确认非折叠：`say "a" == "a"` 为 `OP_LOADK_STRING`、`OP_EQK`、`OP_SAY`、`OP_HALT` 4 条，`say "a" == 1.5` 以 `OP_EQK` 目标 float 重标签；check_obs_markers 2985 citations / records 559 / pointers 2426 / delta +192（ceiling 192）；check_obs_ledger 15/15 PASS（last=192）；相关 CTest 17/17 passed。 [obs: 3c3db5b4]

## 17. 后续读数：wasm MIR 全字符串拼接（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-concat`，基于 `e479ec53`）给 wasm MIR 路径补 `OP_CONCAT` 的全字符串拼接模型。VM `L_CONCAT`（`src/vm/vm.c:3327`）按 r2 起的 r3 个寄存器左折叠；本路径只支持全字符串操作数，count<=0、越界寄存器或非字符串均按名拒绝，结果恒为 STRING。实现用 6 个额外 i64 local 计算总长度，从新增可变模块全局 bump 分配结果缓冲，跨 64KiB 页时 `memory.grow`，逐字节复制打包操作数后写回 `(总长度<<32)|偏移`；float 目标经预扫描预留的额外 i64 local 重标签。`kMirCases` 32→33，`WALK_CASES` 新增 3 行（转义字符串链、float 目标重标签字符串链、数字链按名拒绝）；dump 确认 `say "a\\n" + "b" + "c"` 不是常量折叠，而是 3× `OP_LOADK_STRING` + `OP_MOV` 后 `OP_CONCAT r1=1 r2=1 r3=3`、`SAY`、`HALT`。 [obs: e479ec53]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=33|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=154|writes=602|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-CLAIMS|claimed=33|driven=33|undriven=(none)`、`OP_CONCAT rows=3 rows-agree=3`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=6|walks=yes|moved=33|driven=33|enum=67|agree-program=no|incomplete=34|gate=reported`；still-on-ast 34/67。

构造矩阵 `probes=97 same=94 differ=0 c-fails=0 sh-fails=0 expected-differ=3`（新增 `concat-all-string` 探针一致）；`extract_probe_table.py` 的 `BASELINE` 从 `96/93/3` 更新为 `97/94/3`，`EXPECT|total=97|same=94|differ=3|status=match`。`check_baseline_counts` 重取 `src/` 70,336 行 / `.c` 66,886 行（11/11 match）；`check_line_refs` assertions=0；自举定点仍为文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B）与 INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；paired `loadable=yes`、`selfhost route cases=293 agrees`；outlet `gen1-vs-gen2` 同镜像；`check_obs_markers：2987 citations / records 561 / pointers 2426 / delta +192（ceiling 192）；check_obs_ledger 15/15 PASS（last=192）`；相关 CTest `17/17 passed（wasm_backend_regression、wasm_probe、wasm_host、mir_roundtrip_regression、mir_wired_regression、aot_mir_regression、aot_mir_cover_regression、aot_mir_cover_selfcheck_regression、wasm_mir_cover_regression、wasm_mir_cover_selfcheck_regression、line_refs_report_regression、line_refs_selfcheck_regression、baseline_counts_regression、baseline_counts_selfcheck_regression、obs_ledger_regression、obs_ledger_selfcheck、obs_markers_selftest）`。 [obs: e479ec53]

边界：只支持本路径打包的字符串 local 的全字符串拼接；空操作数、越界寄存器、非字符串（int/float/bool/nil）明确拒绝；数字/集合拼接仍走 AST 路径；仍无通用逐指令 kind 表；still-on-ast 34/67 未迁移。

边界补充（OP_CONCAT）：bump 分配器没有归还/回收路径；循环内反复 `OP_CONCAT` 会单调增长内存，直到 `memory.grow` 返回 -1；`src/compilation/wasm_backend.c` 的 OP_CONCAT 发射分支先用 `W_MEMORY_GROW`，与 `-1` 比较后进入 `W_IF`，该失败分支体立即发射 `W_UNREACHABLE` trap（尚未用内存耗尽探针实测）。当前 `WALK_CASES` 只覆盖直线拼接，不覆盖循环拼接的内存耗尽路径。

## 18. 后续读数：wasm MIR 静态字符串索引（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-index`，基于 `9a09cc64`）给 wasm MIR 路径补 `OP_INDEX_GET` 的最小静态子集：只支持直线函数、对象为 `OP_LOADK_STRING` 字面量、索引为常量整数（含 `OP_NEG` 包住的 `OP_LOADK_INT`），负索引按字符串长度归一化并检查范围，结果恒为 STRING；实现把 `(1<<32)|(字符串表偏移+索引)` 打包成 i64 写入 local（高 32 位长度 1），不分配、不复制；float 目标预留额外 i64 local 重标签。VM `L_INDEX_GET`（`src/vm/vm.c:3675`）对字符串在范围内返回单字节字符串、越界返回 nil，因此越界/动态索引/嵌套索引/非字符串对象/带控制流函数按名拒绝。`kMirCases` 33→34，`WALK_CASES` 新增 8 行；dump 确认 `say "abc"[1]` 为 `OP_LOADK_STRING`、`OP_LOADK_INT`、`OP_INDEX_GET`、`OP_SAY`、`OP_HALT`。 [obs: 9a09cc64]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=34|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=162|writes=626|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-CLAIMS|claimed=34|driven=34|undriven=(none)`、`OP_INDEX_GET rows=8 rows-agree=8`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=6|walks=yes|moved=34|driven=34|enum=67|agree-program=no|incomplete=33|gate=reported`；still-on-ast 33/67。

构造矩阵 `probes=98 same=95 differ=0 c-fails=0 sh-fails=0 expected-differ=3`（新增 `string-index-get` 探针一致）；`extract_probe_table.py` 的 `BASELINE` 从 `97/94/3` 更新为 `98/95/3`，`EXPECT|total=98|same=95|differ=3|status=match`。`check_baseline_counts` 重取 `src/` 70,472 行 / `.c` 67,022 行（11/11 match）；`check_line_refs` assertions=0；自举定点仍为文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B）与 INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；paired `loadable=yes`、`selfhost route cases=293 agrees`；outlet `gen1-vs-gen2` 同镜像；`check_obs_markers` 2989 citations / records 563 / pointers 2426 / delta +192（ceiling 192）；`check_obs_ledger` 15/15 PASS（last=192）；相关 CTest 17/17 passed（含 `wasm_mir_cover_regression`、`wasm_mir_cover_selfcheck_regression`、`aot_mir_cover_regression`、`aot_mir_cover_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`、`line_refs_selfcheck_regression`、`obs_ledger_regression`、`obs_ledger_selfcheck`、`obs_markers_selftest`、`wasm_backend_regression` 等）。

边界：只支持直线函数中的字符串字面量对象与常量整数索引；负索引仅识别 `OP_NEG` 包住的 `OP_LOADK_INT`；动态/嵌套索引、越界（VM 返回 nil）、非字符串对象与带控制流函数按名拒绝；不分配、不复制，结果是指向静态数据段的切片；仍无通用逐指令 kind 表；still-on-ast 33/67 未迁移。
## 19. 后续读数：wasm MIR 整型全局读写（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-global`，基于 `590afb19`）给 wasm MIR 路径补 `OP_STORE_GLOBAL` 的最小整型全局模型：`kMirCases` 34→35，`WALK_CASES` 新增 12 行。只支持单函数、无跳转目标模块；预扫描全局索引并映射为函数内 i64 local，只接受整型源寄存器，load 必须先有 store，非整型存储、多函数/带控制流模块与未先 store 的 load 按名拒绝；`OP_LOAD_GLOBAL -1` 的 NIL 语义不变。VM 全局写入语义见 `src/vm/vm.c:3755`。 [obs: 590afb19]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=35|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=174|writes=652|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-CLAIMS|claimed=35|driven=35|undriven=(none)`、`OP_STORE_GLOBAL rows=11 rows-agree=11`、`OP_LOAD_GLOBAL rows=3 rows-agree=3`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=35|driven=35|enum=67|agree-program=no|incomplete=32|gate=reported`；still-on-ast 32/67。

构造矩阵 `probes=99 same=96 differ=0 c-fails=0 sh-fails=0 expected-differ=3`（新增 `global-int-roundtrip` 探针一致）；`extract_probe_table.py` 的 `BASELINE` 从 `98/95/3` 更新为 `99/96/3`，`EXPECT|total=99|same=96|differ=3|status=match`。`check_baseline_counts` 重取 `src/` 70,575 行 / `.c` 67,125 行（11/11 match）；`check_line_refs` assertions=0；paired `loadable=yes`、`selfhost route cases=293 agrees`；自举定点实测文本 `f0a205448d7c00d705694bf8f9f70dca1568679d2b5cb2dc9ff0c0d2acfe6275`（15,609 行 / 270,375 B）、INIMBC 镜像 `74bfba07193705669da5831ad5ad9cf2f1060a26bad0f5abee776528e9fcd7fa`（6,611 行 / 235,197 B）；outlet `gen1-vs-gen2` 同镜像；`check_obs_markers` 2992 citations / records 566 / pointers 2426 / delta +192（ceiling 192）；`check_obs_ledger` 15/15 PASS（last=192）；相关 CTest 19/19 passed（含 `wasm_mir_cover_regression`、`wasm_mir_cover_selfcheck_regression`、`aot_mir_cover_regression`、`aot_mir_cover_selfcheck_regression`、`baseline_counts_regression`、`line_refs_report_regression`、`obs_ledger_regression`、`obs_markers_selftest`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint` 等）。

边界：只支持单函数、无跳转、先 store 后 load 的整数全局；不支持跨函数全局、非整型 store、未先 store 的 load、动态/控制流路径；仍无通用逐指令 kind 表；still-on-ast 32/67 未迁移。 [obs: 590afb19]

## 20. 后续读数：wasm MIR 静态 min/max（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-minmax`，基于 `61ce0cac`）给 wasm MIR 路径补 `OP_MIN`/`OP_MAX` 的静态 NIL 子集：VM 的 `L_MIN`/`L_MAX`（`src/vm/vm.c:4379`、`src/vm/vm.c:4384`）调用 `set_minmax`，本路径没有 set 值模型，因此所有可表示实参都落到非 set 分支，结果恒为 NIL；字符串/bool 结果目标通过既有 `claim_slot` 重标签拒绝，float 目标使用预扫描额外 i64 local。自举前端原先没有 `min`/`max` 关键字，构造矩阵探针报 `unknown builtin function 'min'`；本轮在 `selfhost/parser.im` 的 `parse_unary` 与 `selfhost/compiler.im` 补上 `min`/`max` 一元语法和 `OP_MIN`/`OP_MAX` 发射。`kMirCases` 35→37，`WALK_CASES` 新增 11 行。 [obs: 61ce0cac]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=37|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=185|writes=680|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-CLAIMS|claimed=37|driven=37|undriven=(none)`、`OP_MIN rows=7 rows-agree=7`、`OP_MAX rows=4 rows-agree=4`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=37|driven=37|enum=67|agree-program=no|incomplete=30|gate=reported`；still-on-ast 30/67。

构造矩阵 `probes=100 same=97 differ=0 c-fails=0 sh-fails=0 expected-differ=3`（新增 `minmax-scalar` 探针一致，输出 `MARK=nil,nil,nil,nil`）；`extract_probe_table.py` 的 `BASELINE` 从 `99/96/3` 更新为 `100/97/3`，`EXPECT|total=100|same=97|differ=3|status=match`。`check_baseline_counts` 重取 `src/` 70,612 行 / `.c` 67,162 行 / `selfhost/` 5,060 行（11/11 match）；`check_line_refs` assertions=0；paired `loadable=yes`、`selfhost route cases=293 agrees`；自举定点实测文本 `c2302542f6db6e09ce8ed3067bd8859adb3ca75682789649e6da9c669a80587b`（15,692 行 / 271,773 B）、INIMBC 镜像 `6c8d5d3ca91f1f593da5133744ace89e032b5f40c01e2d0b1e450575c8e77325`（6,647 行 / 236,388 B）；outlet `gen1-vs-gen2` 同镜像；artifact-format c=INIMBC 234,387 bytes。`check_obs_markers` 2997 citations / records 571 / pointers 2426 / delta +192（ceiling 192），`check_obs_ledger` 15/15 PASS；相关 CTest 26/26 passed。

边界：只支持非 set 实参的静态 NIL `OP_MIN`/`OP_MAX`；本路径没有 set 值模型，合集 set 的 min/max 无法覆盖；字符串目标与 bool 结果目标按名拒绝；仍无通用逐指令 kind 表；still-on-ast 30/67 未迁移。 [obs: 61ce0cac]

## 21. 后续读数：wasm MIR 空数组/空字典字面量（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-containers`，基于 `b5125a2f`）给 wasm MIR 路径补 `OP_NEW_ARRAY`/`OP_NEW_DICT` 的空字面量最小静态子集：VM 的 `OP_NEW_ARRAY`/`OP_NEW_DICT`（`src/vm/vm.c:3620`、`src/vm/vm.c:3648`）创建空堆对象，本路径用 `MIR_K_ARRAY`/`MIR_K_DICT` 与静态 `[]`/`{}` 字节共享字符串打包形状，`OP_SAY` 经既有字符串打印导入输出；非空字面量与数值/比较/重标签路径按名拒绝，模块在字符串池后追加 6 字节并重算内存页。`kMirCases` 37→39，`WALK_CASES` 新增 4 行。 [obs: b5125a2f]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=39|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=189|writes=686|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-CLAIMS|claimed=39|driven=39|undriven=(none)`、`OP_NEW_ARRAY rows=2 rows-agree=2`、`OP_NEW_DICT rows=2 rows-agree=2`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=39|driven=39|enum=67|agree-program=no|incomplete=28|gate=enforced`；still-on-ast 28/67。

构造矩阵 `probes=101 same=98 differ=0 c-fails=0 sh-fails=0 expected-differ=3`（新增 `empty-containers` 探针，输出 `MARK=[],{}` 一致）；`extract_probe_table.py` 的 `BASELINE` 从 `100/97/3` 更新为 `101/98/3`，`EXPECT|total=101|same=98|differ=3|status=match`。`check_baseline_counts` 重取 `src/` 70,718 行 / `.c` 67,268 行 / `selfhost/` 5,060 行（11/11 match）；`check_line_refs` assertions=0；paired `loadable=yes`、`selfhost route cases=293 agrees`；`check_obs_markers` 3002 citations / records 576 / pointers 2426 / delta +192（ceiling 192），`check_obs_ledger` 15/15 PASS；相关 CTest 23/23 passed。

边界：只支持空数组/空字典字面量的直线打印与传播；非空字面量、数值/比较/算术使用、容器间重标签与全局模型交互均按名拒绝；`OP_NEW_SET`/`OP_BIND`/`OP_CALL_BUILTIN` 仍不在子集；仍无通用逐指令 kind 表；still-on-ast 28/67 未迁移。 [obs: b5125a2f]

## 22. 后续读数：wasm MIR 的 OP_DECLARE 惰性声明（2026-12-30）

本轮 IR 收敛增量（`stream/fix-197`，基于 `b55edc0e`）给 wasm MIR 路径补 `OP_DECLARE` 的惰性声明子集：VM 的 `OP_DECLARE` 对应声明块 kind（mem 0/threads 1/time 2/inst 3/vram 4），本路径不写 VM 的 limit；非正值声明直接 no-op，所有正值 ceiling（mem/threads/time/inst/vram）按名拒绝，因为 VM 在执行检查点、线程启动与 gui_mod 分别强制这些限制，而本路径不提供相应线程/GUI 语义；错误文本为 `wasm mir: OP_DECLARE kind ... sets a ceiling this path cannot reproduce`。`kMirCases` 39→40，`WALK_CASES` 新增 6 行（1 个非正值 no-op 覆盖 mem0，5 个拒绝值覆盖 mem/threads/time/inst/vram）。 [obs: b55edc0e]

wasm MIR 读数：`IR-WASM-MIR-TABLE|impl=mir|cases=40|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=195|writes=687|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-WALK-SCOPE|rows=195|executed=195|ops=40`、`IR-WASM-MIR-CLAIMS|claimed=40|driven=40|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=40|driven=40|enum=67|agree-program=no|incomplete=27|gate=reported`、`OP_DECLARE rows=6 rows-agree=6`。self-check 86 checks 通过；`wasm_mir_cover_regression`/`wasm_mir_cover_selfcheck_regression` 2/2 通过；全量 CTest 306/306 通过。 [obs: b55edc0e]

边界：`OP_DECLARE` 只覆盖惰性声明；所有正值 ceiling 写入 VM limit 的语义未实现，已按名拒绝；仍无通用逐指令 kind 表；still-on-ast 27/67 未迁移。 [obs: b55edc0e]

## 23. 后续读数：wasm MIR 的 OP_IN 成员测试（2026-12-30）

本轮 IR 收敛增量（`stream/fix-197`，基于 `f5c83988`）给 wasm MIR 路径补 `OP_IN` 的静态子集。VM 的 `OP_IN` 调用 `set_contains_or_subset`（`src/vm/vm.c:2381`）：右侧非容器返回 false，右侧为空数组时仅左侧亦为空数组为 true，右侧为空字典时恒 false。`op_writes_bool`/`mir_op_writes_result`/Pass A 布尔分类与 `kMirCases` 加入 `OP_IN`（40→41）；发射器对结果覆盖 ARRAY/DICT/STRING/NIL 寄存器的情况复用原 i64 local 重标签为 bool，float 目标从预扫描的 `next_extra` 取新 bool local，其余目标走 `claim_slot(BOOL)`；没有预留 local 时按 `wasm mir: OP_IN needs a new bool local for register ... but none was reserved` 拒绝。`WALK_CASES` 新增 8 行（`[] in []` true；`1 in []`、`true in []`、`{} in []`、`[] in {}`、`"x" in "abc"`、`nil in []`、`1.5 in []` false）。读数：`IR-WASM-MIR-TABLE|impl=mir|cases=41|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=203|writes=711|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a|agree=n/a`、`IR-WASM-MIR-WALK-SCOPE|rows=203|executed=203|ops=41|unclaimed=0`、`IR-WASM-MIR-CLAIMS|claimed=41|driven=41|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=41|driven=41|enum=67|agree-program=no|incomplete=26|gate=reported`、`OP_IN rows=8 rows-agree=8`。self-check 86 checks 通过；`wasm_mir_cover_regression`/`wasm_mir_cover_selfcheck_regression` 2/2 通过；全量 CTest 306/306 通过；`check_baseline_counts` 重取 `src/` 70,790 行 / `.c` 67,340 行 / `selfhost/` 5,060 行（11/11 match）。边界：仅覆盖上述静态子集；非空容器、集合与字符串右侧的成员语义不在可达值域内；`OP_NEW_SET`/`OP_PUSH_REG` 仍不迁移；still-on-ast 26/67。 [obs: f5c83988]

## 24. 后续读数：wasm MIR 的 OP_YIELD 根线程 no-op（2026-12-30）

本轮 IR 收敛增量（`stream/fix-197`，基于 `161991e2`）给 wasm MIR 路径补 `OP_YIELD`。VM 的 `L_YIELD`（`src/vm/vm.c:4050`）只在 `t->is_task && t->fiber_sched` 时让出；根线程执行 `OP_YIELD` 是 no-op。源码依据：`src/vm/vm.c:4050` 的 `L_YIELD` 分支含 `if (t->is_task && t->fiber_sched) SwitchToFiber(t->fiber_sched);`，非 task 直接 `continue`。本路径不迁移任何线程启动/控制操作，能到达 `OP_YIELD` 的模块不可能启动 task，因此按根线程 no-op 降级。Pass A 把 `OP_YIELD` 当作不写寄存器，`mir_emit_one` 直接 `return 0`，`kMirCases` 41→42；`WALK_CASES` 新增 1 行 `yield` 后接 `say "after-yield"`。读数：`IR-WASM-MIR-TABLE|impl=mir|cases=42|enum=67`、`IR-WASM-MIR-KIND-CONFLICT|rows=204|writes=712|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a|agree=n/a`、`IR-WASM-MIR-WALK-SCOPE|rows=204|executed=204|ops=42|unclaimed=0`、`IR-WASM-MIR-CLAIMS|claimed=42|driven=42|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=42|driven=42|enum=67|agree-program=no|incomplete=25|gate=reported`、`OP_YIELD rows=1 rows-agree=1`。self-check 86 checks 通过；全量 CTest 306/306 通过；`wasm_mir_cover_regression`/`wasm_mir_cover_selfcheck_regression` 2/2 通过；`check_baseline_counts` 重取 `src/` 70,799 行 / `.c` 67,349 行 / `selfhost/` 5,060 行（11/11 match）。边界：仅覆盖本路径无线程启动前提下的根线程 no-op；不声称实现 task 让出语义，线程族 opcode 仍按名拒绝；still-on-ast 25/67。 [obs: 161991e2]

## 25. 后续读数：wasm MIR 的 OP_WAIT 常量零时长 no-op（2026-12-30）

本轮 IR 收敛增量（`ir/wasm-mir-next`，基于 `357dfb36`）给 wasm MIR 路径补 `OP_WAIT` 的常量零时长 no-op 子集。VM 的 `L_WAIT`（`src/vm/vm.c:3955`）把 r1 的整数值换算为 `ms = (int)(seconds * 1000)`，只在 `ms > 0` 或 task 调度时睡眠/让出；`ms == 0` 只落到 `sleep_ms(0)`，无等待、无调度效果。Pass A 把 `OP_WAIT` 视作不写寄存器（与 `OP_DECLARE`/`OP_YIELD` 同列），`mir_emit_one` 校验 r1 已在映射 local 中且由 `mir_int_constant` 证明为整数常量 0 后直接 `return 0`；非整数/非零时长分别按 `wasm mir: OP_WAIT duration register ... is written by ..., not a constant integer` 和 `wasm mir: OP_WAIT duration ... ms is not a no-op` 拒绝，不近似执行等待，也不把负时长交给平台的 unsigned 睡眠。`kMirCases` 42→43（加入 `OP_WAIT`），`WALK_CASES` 新增 4 行：`wait 0` 后接 `say "after-wait"` 为成功驱动行，`wait 1`、`wait -1`、`wait 0.5` 为按名拒绝行（`OP_WAIT rows=4 rows-agree=4`）。读数：`IR-WASM-MIR-TABLE|impl=mir|cases=43|enum=67`、`IR-WASM-MIR-IMPORTS|declared=6|actual=6|basis=source-scan|agree=yes`、`IR-WASM-MIR-KIND-CONFLICT|rows=208|writes=718|conflicts=2|type-checks=0|type-conflicts=0|clash-rows=2|kind-agree=yes|type-agree=n/a`、`IR-WASM-MIR-WALK-SCOPE|rows=208|executed=208|ops=43|unclaimed=0`、`IR-WASM-MIR-CLAIMS|claimed=43|driven=43|undriven=(none)`、`IR-WASM-MIR-VERDICT|PASS|shell-mentions=7|walks=yes|moved=43|driven=43|enum=67|agree-program=no|incomplete=24|gate=reported`。self-check 86 checks 通过；`wasm_mir_cover_regression`/`wasm_mir_cover_selfcheck_regression` 2/2 通过；`check_baseline_counts` 重取 `src/` 70,834 行 / `.c` 67,384 行 / `selfhost/` 5,060 行（11/11 match）。边界：只覆盖常量整数 0 的 `OP_WAIT`；正/负/浮点/运行时变量时长按名拒绝，不实现休眠、task 调度、GUI 泵，也不模拟 wait 之后的 record autosave 主机副作用；`OP_THREAD_WAIT` 仍不在子集；still-on-ast 24/67。 [obs: 357dfb36]
