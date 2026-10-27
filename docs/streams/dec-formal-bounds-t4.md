# 有界形式化（T4 分之一）：INIMBC 往返的字节账

本文是 \`dec-formal-bounds.md\`（T1）与 \`dec-formal-bounds-t2.md\`、\`dec-formal-bounds-t3.md\` 的下一节。
**它不证明任何东西**：它先把"往返"变成一个可复量的字节账，再回答"哪个格子真的危险"。

## 0. 边界与标签

四种标签，互不替代：

| 标签 | 含义 |
|---|---|
| \`proved\` | 有界模型里 unsat，且公理全部 measured |
| \`proved-conditional\` | unsat，但依赖至少一条 asserted 公理，公理点名 |
| \`measured\` | 跑出来的读数，可复量 |
| \`asserted\` | 没有读数也没有证明，只是声明 |

两个**互相独立的轴**，任何结论都要两个都写：

- 强度轴：\`proved\` / \`proved-conditional\`
- 可达性轴：\`writer-reachable\`（编译器写出来的镜像能走到）/ \`hand-built\`（只可能由手工拼字节走到）

可达性轴与强度轴无关：一个 \`hand-built\` 的格子可以是 \`proved\`，一个 \`writer-reachable\` 的格子也可能只是 \`measured\`。

## 1. 一条命令

\`\`\`
python3 tools/z3bounds/check_inimbc_roundtrip.py <image.inim>
\`\`\`

退出码：0 = 自证一致；1 = 自证不一致（镜像与内嵌基线打架）；2 = 输入缺失或读侧拒绝（\`Refused\`）。

读数所用的镜像由引擎自己写出，工具不生成：

\`\`\`
/tmp/z3build/inimerse buildc hello.im hello.inim
\`\`\`

**在世条件**：树外构建 \`/tmp/z3build\`，二进制 sha256 短 \`ee513b79\`；镜像 \`hello.im\` 内容为一行 \`say "hello"\`，跑起来打印 \`hello\`。

## 2. 一个计数器，两处使用

\`written\` 与 \`consumed\` **是同一个字节计数器的两次应用**：写侧镜像从 0 走到 N 得到 \`written\`，读侧镜像从 0 走到 M 得到 \`consumed\`。两侧用同一个函数数的，所以 \`delta = written - consumed\` 才是一句话；用两个不同计数器量的两张表不可比。

**格式排除（不是缺陷）**：依赖 trailer 不在"header + 流"域内。

- trailer 由 \`src/compilation/deps.c\` 的 \`deps_write_trailer\` 追加，布局是每条 \`[u32 plen][路径][64 字节 sha]\`，再接 16 字节页脚 \`[magic][abi][count][trailer_len]\`；
- 页脚 magic 是 \`0x53504449\`（\`"IDPS"\`，见 \`src/compilation/deps.h\`）；
- **\`trailer_len\` 含那 16 字节页脚**（\`src/compilation/deps.c:12\` 的注释与 \`:51\` 的 \`start = fsize_end - trailer_len\`），所以流的长度是 \`filesize - trailer_len\`，不是 \`filesize - 16 - trailer_len\`。

这两个数值我自己先猜错过两次，读数当场抓住：

1. magic 猜成 \`0x1BC0DEFF\` ⇒ 每个 trailer 都被判成 absent（\`trailer_bytes=0\`）；
2. 长度语义猜成"不含页脚" ⇒ 真镜像读到 \`delta=-16\`。

改对之后真镜像是 \`written=317 | consumed=317 | delta=0 | trailer=92\`（92 = 1 条依赖 \`hello.im\`：\`4+8+64+16\`）。**"猜一个常量"与"读一行源码"的差别，就是 +0 与 -16 的差别。**

## 3. 读数

真镜像（引擎写出，工具解码）：

\`\`\`
TRAILER|case=real:hello.inim|trailer_bytes=92|deps=1|verified=yes
BYTES|case=real:hello.inim|written=317|consumed=317|delta=0|trailer=92|file=417
ROUNDTRIP|case=real|fields_differing=0|-|reencoded_bytes=317
CLASS|case=real:hello.inim|form=accepted
\`\`\`

合成结构（手工构造，只为触发读侧的分支）：

\`\`\`
BYTES|case=synthetic:funcs=1024|written=37916|consumed=37916|delta=0|form=accepted
BYTES|case=synthetic:funcs=1025|written=37953|consumed=37916|delta=37|form=truncate-without-drain
BYTES|case=synthetic:threads=33|written=1249|consumed=1212|delta=37|form=truncate-without-drain
CLASS|case=synthetic:glen=4100|form=refuse|verdict=reader_returned_null
BYTES|case=synthetic:glen=4095|written=4126|consumed=4126|delta=0|form=accepted
CAPS|funcs=1024|threads=32|glen=4096|source=src/compiler/bytecode.c:274,289,319
\`\`\`

\`form=accepted\` 的定义：读侧**不返回 NULL**，且字段级比较无差异。\`delta=0\` 单独不足以叫往返，见 §6。

## 4. 三种形态并排（同一种失败的不同外衣）

| 形态 | 判据 | 本读侧的实例 |
|---|---|---|
| \`truncate-without-drain\` | 读侧返回非 NULL，但读到的计数与文件里的计数字段不同 ⇒ **成功本身就是损坏的证据** | \`func_count>1024\` 读到 1024；\`thread_count>32\` 读到 32 |
| \`refuse\` | 走 \`goto fail\`，返回 NULL | \`glen<=0\`、\`glen>4096\`、短读、负计数 |
| \`skip\` | 留下空洞但报告了 | **本读侧不存在** |

\`skip\` 的"不存在"是读数不是省略：读侧的每一次 \`fread\` 要么填满字段、要么 \`goto fail\`，函数体内没有一处 \`continue\` 跳过。所以三种形态在这里只能观察到两种——把不存在的形态写成"未观察到"，比凭空造一个例子诚实。

\`truncate-without-drain\` 的危险在于它的**返回值是成功的**：调用方拿到一个非 NULL 的 \`Bytecode*\`，其中的 \`func_count\` 已经被静默改小，而被截掉的那些函数的字节留在流里（\`delta=37\` 就是那 37 个没人认领的字节）。"读侧返回 NULL 的错误好查，返回成功的错误没人查"。

## 5. 可达性：先问"谁走得到"，再问"有多危险"

这是本节最重要的一条，也是**我不同意本次交付说明的地方**。

交付说明给的 T4 主例是：写侧 \`src/compiler/bytecode.c:231\` 附近对 \`glen\` 没有上界，读侧 \`:319\` 却有 \`glen > 4096\` 拒绝，所以"超过 4095 字节的全局标识符会写出一个读不回来的镜像"，并称这条 **writer-reachable（不需要 asserted 公理）**。

按写侧输入往上走一层，这条不成立：

1. 写侧的输入是 \`bc->global_names[i]\`；
2. \`global_names\` 在 \`src/\` 里只有一处写点：\`src/compiler/compiler.c:3149\` 的 \`comp->mainBC->global_names[i] = … strdup(comp->globals[i].name) …\`；
3. \`comp->globals[i].name\` 在 \`src/compiler/compiler.c:198\` 处由 \`strdup(full)\` 赋值，而 \`full\` 是 \`register_global\` 里的 \`char full[512]\`，经 \`ns_full(comp, name, full, sizeof(full))\` 填入 ⇒ **写侧能产生的 \`glen\` 上界是 512**，远低于 4096。

实测曲线（同一个编译器，标识符长度递增，量出来的 \`glen\`）：

\`\`\`
CURVE|ident_len=100|max_glen=101
CURVE|ident_len=200|max_glen=201
CURVE|ident_len=255|max_glen=256
CURVE|ident_len=256|max_glen=257
CURVE|ident_len=511|max_glen=257
CURVE|ident_len=4200|max_glen=257
\`\`\`

标识符到 256 字节就被截住，之后无论写多长，\`glen\` 都停在 257。于是：

- \`glen > 4096\` 的格子是 **\`hand-built\`**，不是 writer-reachable；
- 它仍然是缺陷（读侧有拒绝分支、写侧没有对偶约束），但它的强度标签只能是 \`measured\`（合成镜像触发），不能借"写侧走得到"升格。

截断本身还带一个**静默错答案**，实测：

\`\`\`
COLLIDE|globals=24|max_glen=257|two_names_declared=2
\`\`\`

两个只在第 257 个字符之后不同的全局名（300 字符前缀相同），编译成功、退出码 0、全局表只多出 **1** 项 ⇒ 两个不同的名字被折叠成同一个全局变量，赋值互相覆盖。这不是本车道要修的缺陷，按纪律记录最小反例即可：\`g…gA = 1\` 与 \`g…gB = 2\`（前缀 300 个 \`g\`）编译后只有一个全局。

**由此得到的判断规则**：一条"可达"主张，必须能给出从**语法输入**到**该字段**的每一跳；给出不出的，写成 \`hand-built\`。可达性不是说服力，它是链条。

## 6. \`decode(encode(x)) == x\` 的定义

不是字节相等（\`bytecode_write\` 的填充不假设），是**字段逐个相等**，字段表：

\`\`\`
count / code / string_pool / float_pool / func_count / funcs / func_argc / func_names
thread_count / threads / thread_argc / thread_names / try_entries / global_names
\`\`\`

工具对每个字段单独比较，打印 \`fields_differing=<n>\` 并在非零时点名差异字段。真镜像那一行是 \`fields_differing=0\`，且**重编码得到 317 字节，等于原流长度**——两个方向都对上了，才叫往返。

## 7. 这一节到底是什么强度

- **没有任何 \`proved\`**。这里的镜像是 \`src/compiler/bytecode.c\` 的 python 复述，读数只能证明"这份复述与引擎写出的字节自洽"。
- 真镜像那一行：\`measured\`（引擎写、镜像读）。
- \`funcs/threads\` 截断与 \`glen\` 拒绝：\`measured\` + \`hand-built\`（§4、§5）。
- 自证行的 \`DEF\`、\`CAPS\` 是**从源码抽出的常量**，不是从符号表里抄的：\`CAPS\` 同时给出 \`src/compiler/bytecode.c\` 的三个行号，改源码不改工具就会自证失败。
- 自证失败时退出码 1，不是 0：这条工具不许"总是绿"。

## 8. 未做（明确列出，不假装）

1. **没有 C 侧解码测试**：本文的读侧是我的 python 复述。要让它成为引擎的事实，需要一条真的把镜像喂给 \`bytecode_read\` 的测试——那属于可注册的常规 CTest，本车道不注册（门禁里没有 z3 的那条理由不适用，但注册权在 runner）。
2. **selfhost 侧只有写方**：\`selfhost/compiler.im\` 的 INIMBC 渲染没有对应的读者，所以那一半只能写 \`proved(writer-half)\`，且目前连 writer-half 也没有证明，只有 C 侧这一对。
3. **trailer 与 try 表的 \`ignore\` 位**是格式排除：前者不进字节账（§2），后者读侧一律填 0，属于格式本身的不对称，不列为缺陷。
4. 字节序、对齐、填充一律按读侧 \`fread\` 的语义处理，没有单独建模。

## 9. 树号与改动

读数与本文所引的每一行都取自树 \`319fd35\`（\`origin/main\`，本分支的基）。本文不写自身提交号（页面自指会漂移），用 \`git log -1 -- docs/streams/dec-formal-bounds-t4.md\` 取。

本分支新增：\`tools/z3bounds/check_inimbc_roundtrip.py\`（仪表）、本文。未碰 \`src/\`、\`selfhost/\`、门禁脚本、CTest 计数。

