# 去C化：一页纸的进度读数

**这份文档回答一个问题：这个仓里，去C化（把引擎实现从 C 搬到脚本语言一侧）进行到哪一步了。**

**答案是：测不出来。下面是我怎么得出这句话的，以及什么会让它变。**

（2026-10-25 补记：第三条「可执行的等价判据」已经落地成一件量具，见下文的第四把尺子 —— 它没有把这句话变成「测得出来」，但它把「同名」那一格换成了「C 的调用还在不在路径上」，这一格是可机械判的。）

## 怎么读这份文档

引擎有两套源码：一套是 C，一套是仓里自己的脚本语言（后缀 `.im`）。「去C化」指的是把前者的实现搬到后者。

**我用了四把尺子。它们量的是四件不同的事，所以它们给出的百分比不能相加、也不能平均 —— 四个都印出来。**

- **体量尺子**：C 源与脚本源各占多少。同一件事有三种口径（文件数 / 字节 / 行数），**三种分开印**。
- **能力尺子**：引擎对外提供的每一个能力（一个具名函数），有多少是**只有 C 实现**、脚本一侧没有对应物。
- **调用链尺子**：从脚本一侧的入口出发，被调用到的名字里有多少在脚本一侧有实现。

## 两棵树

- **树 A** = 发布线停住的那一点（版本 v0.5.2 指向的提交）＝ `322c085da2f83b93d22da436ebf322fa5f52b081`。**它是记录，不跟着主干动。**
- **树 B** = 我量的那一刻的主干 ＝ `f49a9a5919a57fff8637ceb3510bbfc8a5b60035`。

**下面每一个数都标出它是在哪棵树上量的。**

## 第一把尺子：体量（口径 = C 家族取 `.c` / `.h` / `.cpp` 三种后缀）

| 口径 | 树 A | 树 B | 差 |
|---|---|---|---|
| 文件数：C 占 C＋脚本 的比例 | 31.91% | 31.85% | −0.07 个百分点 |
| 字节：同上 | 91.90% | 91.60% | −0.30 个百分点 |
| 行数：同上 | 83.19% | 83.02% | −0.17 个百分点 |

（同时量的绝对数：C 源从 180 个文件 / 3 432 746 字节 / 57 372 行，变成 186 个文件 / 3 479 286 字节 / 58 225 行；脚本源从 384 个文件 / 302 495 字节 / 11 471 行，变成 398 个文件 / 319 009 字节 / 11 790 行。）

## 第二把尺子：能力

| 项 | 树 A | 树 B | 差 |
|---|---|---|---|
| C 一侧注册的能力名 | 451 | 458 | **+7** |
| 脚本一侧的顶层定义 | 256 | 256 | **0** |
| **只有 C 实现的能力名** | 448 | 455 | **+7** |
| 比例（只有 C 实现 ÷ C 注册） | 99.33% | 99.34% | +0.01 个百分点 |

**这一栏是整份文档里最硬的一行：两棵树之间，C 一侧多注册了 7 个能力，脚本一侧一个新定义都没有。差距在扩大，不是在收窄。**

## 第三把尺子：调用链（入口定义 = 只看 `selfhost/` 目录下的脚本）

| 项 | 树 A | 树 B | 差 |
|---|---|---|---|
| 入口个数 | 48 | 48 | 0 |
| 比例（被调用的名字里，脚本一侧有实现的） | 70.16% | 70.16% | +0.00 个百分点 |

## 第四把尺子：C 的调用还在不在脚本那一侧的路径上（可执行判据）

前三个尺子都在数**名字**。名字数不出「搬了」还是「只是提到了」。这一把不数名字，它问一件更窄、但可机械判的事：

> **脚本一侧对某个 C 能力的处理，是不是仍然把 C 那个函数调在自己的路径上？**

量具：`python3 tools/dec_equivalence.py <ref>`（默认 `HEAD`；全部从对象库读，不检出）。同一棵树上的四个读数：

| 读数 | 含义 |
|---|---|
| `recognised` | 这个 C 能力名在 `.im` 源码里作为字符串字面出现过（脚本一侧**认识这个名字**） |
| `dispatched` | `selfhost/eval.im` 的 `call_builtin` 里有一条 `if name == "..."` 分支 |
| `forwarded` | 那条分支的体里**调用了同名 builtin** —— C 还在干活，分支只负责拆参数 |
| `reimplemented` | 那条分支**没有**调用同名 builtin（结果由别的 builtin 与脚本值算出来） |

| 读数 | 树 A `322c085` | 树 B `f49a9a5` | 主干 `3b64a2c` |
|---|---|---|---|
| C 注册名（分母） | 463 | 470 | 470 |
| `recognised` | 58（12.53%） | 58（12.34%） | 58（12.34%） |
| `dispatched` | 33 | 33 | 33 |
| **`forwarded`** | **31** | **31** | **31** |
| **`reimplemented`** | **2**（`str`、`bool`） | **2** | **2** |
| 同名 `.im` 定义 | 3 | 3 | 3 |
| 其中在 `selfhost/` | **0** | **0** | **0** |
| 其中在顶层模块 | 2（`entity.im`、`verse_kernel.im`） | 2 | 2 |
| 其中在测试/脚手架 | 2 | 3 | 3 |
| **独立脚本实现（`independent`）** | **4（0.86%）** | **4（0.85%）** | **4（0.85%）** |

**这张表读完只有一句话：脚本一侧的解释器，把 33 个 C 能力名抄进了自己的分派表，其中 31 个原样转发回 C。**

⇒ 第二把尺子那行「只有 C 实现 455 / 458」在这一把下面有一个影子数：**466 / 470**（470 减 4 个独立实现）。**注意这 4 个是候选，不是结论** —— 下一节的配对测试把它们逐个验了一遍，0 个通过。两个百分比几乎一样（99.34% 与 99.15%），但它们不是同一件事：
- 第二把把 3 个**同名定义**当成「脚本有实现」，而那 3 个里 **0 个在 `selfhost/`**、2 个在顶层模块、其余在测试与脚手架；
- 这一把把那 3 个拆开，并额外抓出 31 个**看起来像实现、实际是转发**的分派分支 —— 那是三把尺子都看不见的形状。

复跑（两行，同一棵树两个数必须相等）：

```
cd /home/sakiko/inimerse && python3 tools/dec_equivalence.py 3b64a2c
cd /home/sakiko/inimerse && python3 tools/dec_equivalence.py 322c085
```

## 第五把尺子：把同一组输入同时喂给两边（这一把才能判「搬完没搬完」）

第四把尺子把「同名」换成「C 还在不在路径上」，但它仍然只是把候选挑出来 —— `independent` 那 4 个**一个都没被验证过**。这一把把最后那一格做完：同一组输入，两边都跑一遍。

量具：`python3 tools/dec_paired_probe.py`（默认读 `HEAD` 的对象库、跑 `build/inimerse`；`--ref` / `--interp` 可换）。它对每对同名定义给出四种判定之一：

| 判定 | 含义 |
|---|---|
| `differs-today` | 脚本那一份**今天根本加载不了**，所以「等价」还不是一个可以问的问题 |
| `differs` | 做**最小**语法修复后，两边在矩阵上仍有格子不一致 |
| `agrees` | 做同样修复后，矩阵上逐格一致（是证据，不是证明） |
| `collision` | 两边只是**同名**：arity 与定义域都不同，算成「同一能力的两种实现」是错的 |

实测（`04d3141`，18 格：`nil`／`true`／`false`／0／1／−1／0.0／1.5／空串／`"a"`／空数组／`[1,2]`／`["a","b"]`／`[[1],2]`／空字典／`{"a":1}`／`{"a":[1,"b"]}`／`{"k":{"n":nil}}`）：

| 同名对 | 判定 | 实测 |
|---|---|---|
| `str` ↔ `to_str`（`selfhost/eval.im`） | `differs-today` → `differs` | 原样：`Error: expected 'expression', but got 'type'`（`eval.im` 里仍写着 `type(v)`，今天的语法是 `v.type`）；最小修复后 **16/18 相同、2 格不同**：`nil` → C 给 `nil`、脚本给 `?`；`{"k":{"n":nil}}` → C 给 `{k: {n: nil}}`、脚本给 `{k: {n: ?}}`（同一个根因：`nil.type` 取不到 `"nil"`，整个 `if tp == ...` 链一条也不中） |
| `bool` ↔ `truthy`（`selfhost/eval.im`） | `differs-today` → `agrees` | 原样同样加载不了；修复后 **18/18 相同**（`nil`/`false`/0/0.0/空串/空数组/空字典 皆 `false`） |
| `entity_get`（C ↔ `entity.im`） | `collision` | 同一份输入 `<dict>,"a"`：C 返回 **`nil`**（它要的是实体句柄 + `x/y/vx/vy/hp/kind` 六个字段名），脚本返回 **`1`**（它在字典上走 `__base__` 原型链） |
| `entity_set`（C ↔ `entity.im`） | `collision` | 同一份输入：C 返回 **`0`** 且不碰字典；脚本返回 **`5`** 并把 `d["a"]` 改成 5 |

⇒ **第四把尺子的 `independent = 4` 在配对测试下一个都不剩**：2 个是同名异义（不是同一操作，不能当实现），另外 2 个在今天的引擎里连加载都不成立，其中一个修好语法后仍在 `nil` 上不一致。把这一格写清楚之后，那句话只能这样报：

> **今天能算作「脚本侧独立实现」的 C 能力：0 个确认；1 个在 18 格矩阵上与 C 一致（`bool`）；1 个差一格（`str`）；2 个只是同名（`entity_get`／`entity_set`）。**

复跑（两行）：

```
cd /home/sakiko/inimerse && python3 tools/dec_paired_probe.py
```

## 这三个百分比是被「定义」支配的，不是被「代码」支配的（第四把尺子的四个数同理：换树只动分母 463→470，四个分子一个都没动）

同一把尺子，换一个**成员集合的定义**（不换单位），读数会移动很多；而换一棵**树**，读数几乎不动。我把两件事的跨度都量了出来：

| 尺子（单位固定） | 换定义移动了 | 换树移动了 | 比值 |
|---|---|---|---|
| 体量（文件数） | 8.41 个百分点 | 0.25 个百分点 | 33.8 |
| **体量（字节）** | 0.75 个百分点 | 0.31 个百分点 | **2.4** ← 最低 |
| 体量（行数） | 1.07 个百分点 | 0.17 个百分点 | 6.2 |
| 能力 | 82.31 个百分点 | 0.60 个百分点 | 137.6 |
| 调用链 | 29.51 个百分点 | 2.08 个百分点 | 14.2 |

**五格全部大于 1。最不敏感的那一格（体量 · 字节）也仍然被定义支配 2.4 倍。**

## 结论

**这个仓里今天没有一把尺子能证明去C化在推进** —— 最不敏感的那把（体量 · 字节）也仍被定义支配 2.4 倍，而它量的那个东西（字节）在最近这一步里只动了 0.31 个百分点。

**注意强度**：上一轮的算法把三种不同的单位当成了三个定义，给出的最低比值是 14.2 倍；只允许「同一单位、只换成员集合」之后，最低是 2.4 倍。**同一个结论，两个强度 —— 引用它的时候要连着强度一起引用。**

## 什么会让这个答案变

**下面三条都是可测量的。满足任意一条，上面那句结论就被推翻。**

1. **脚本一侧开始出现与 C 注册名同名、且语义等价的顶层定义。** 今天 451 个 C 注册名里只有 3 个在脚本一侧有同名定义（0.66%），而且两棵树之间这个数是 3 对 3 —— **一个都没动**。如果它涨到三十个量级，能力那把尺子的读数会掉到 93% 以下，**而它的「换树移动量」会第一次变成一个正数**（今天只有 0.01 个百分点）。

2. **C 一侧停止增加能力。** 今天两棵树之间 C 多注册了 7 个、脚本侧新定义 0 个。**如果某两个相邻的主干之间这个差 ≤ 0**，那么「差距在扩大」这句话当场被推翻 —— 这一条不需要任何新工具，只要再量一次那两行。

3. **出现一条「同名」之外的、可执行的等价判据。（已发生两半：第四把尺子判「C 还在不在路径上」（33 个分派里 31 个仍在转发），第五把尺子把同一组输入喂给两边（4 个候选里 0 个确认、1 个矩阵内一致、1 个差一格、2 个只是同名）。这一条现在不是缺口，是一个已经跑过的判据 —— 它的答案对「差距在缩小」不利。）** 原文如下： 今天「搬没搬」只能靠名字相同，而两个命名空间用的是两套命名习惯，所以那个判据几乎恒假 —— 这把尺子的分母因此是命名习惯给的，不是实现给的。**如果仓里出现一条能判定「脚本一侧那一段与 C 一侧那个能力等价」的检查**（例如同一组用例在两个实现上都跑通），那么比值会第一次有机会掉到 1 以下。**这是三条里唯一一条需要新东西的。**

## 这份文档的边界

- 它量的是**名字与体量**，不是**语义**。「脚本一侧有一行同名定义」不等于「那件事真的搬过去了」。
- 体量那把尺子按**文件后缀**分类。**把一批 C 文件原样改名成脚本后缀，就能让它移动** —— 我做过这个对照，它确实被骗了。
- 「能力」那把尺子的分母是**注册表里的名字**。用别的注册方式登记的能力它看不见；同名但语义不同的能力它看不出来。
- 调用链那把尺子**只跟一层**，不跟传递闭包；而且它的入口集合是「在构建脚本与测试目录的文本里被提到过」的脚本文件 —— **这是一个由文本搜索定的集合，它的漏项是静默的。**
- 第四把尺子判的是「**C 那个函数还在不在脚本那条路径上**」，**不是「两边算出来的东西一样」**。一条不调用同名 builtin 的分支，可能只是调了另一个名字的 builtin —— 那仍然要 C。「搬到脚本一侧」的最后一格（同一组用例在两个实现上都跑通）它**给不了**，所以 `independent` 只能当**上界**读，不能当「搬完了几个」读。

## 自举阶梯：把「尺子」换成「台阶」

上面五把尺子回答「搬了多少」。这一节回答另一个问题，而且它是可执行的：**脚本一侧今天到底能不能跑这门语言**。「能跑」不是一个是非题，是四级台阶，每一级都有当场能跑的命令与读数。

| 级 | 说法 | 命令 | 今天的读数 |
|---|---|---|---|
| 0 | 16 个 `selfhost/*.im` 都能被引擎加载 | `for f in selfhost/*.im; do ./build/inimerse "$f" >/dev/null 2>&1 || echo "FAIL $f"; done` | 16/16 无一 FAIL（`selfhost/eval.im` 的两处 `type(v)` 已改成 `v.type`） |
| 1 | 自举解释器能真正跑一个程序 | `./build/inimerse selfhost/twofib15.im` | `fib15=610`，退出码 0 |
| 2 | 自举编译器编译出来的程序与 C 前端跑同一个文件同结果 | `python3 tools/dec_corpus_probe.py` | `dec-corpus: files=30 same=30 differ=0 skipped=3` |
| 3 | 编译器编译**它自己**并得到同一份字节码 | `python3 tools/dec_selfcompile_probe.py --bin "$PWD/build/inimerse"` | `dec-selfcompile: fixed point OK`：stage1、stage1-rerun、stage2（C 产物）、`--emit-inimbc` 自举镜像的文本全都逐字节相同（`0ee910de…` / 13864 行 / 240465 B）；INIMBC 镜像 `4ab69d31…` / 5873 行 / 209197 B，`image1 == image2`；C 前端生成的 INIMBC 镜像 206813 B（最新；历史轮次读数保留在各轮正文与 [dec-formal-bounds-t3.md](dec-formal-bounds-t3.md)） |

第 1 级先撞上的是一个 VM 缺陷，不是脚本缺陷：`vm_array_new()` 用 `realloc` 扩张 `arrays_big` 时把 `ArrayObj` 结构体按字节搬走，而小数组的元素就存在结构体自己的 `inline_buf` 里（`a->items = a->inline_buf`），于是被搬动的每个小数组都指向已释放的旧块。release 分配器不马上回收页，所以它不表现为启动即崩，而表现为**崩点随调用次数漂移**（实测 1260 次调用正常、1280 次崩；RSS 全程恒定 71 MB）。

第 2 级的原始读数是 **26/33 同、7 异**，而这 7 个里有 5 个是同一个原因：**被编译程序的相对路径按 `compiler.im` 所在目录解析，而不是按目标文件所在目录解析**。同一条 `read_file("tests/prog1num.im")`，C 前端印 `len=0`（它的基准是脚本所在的 `selfhost/tests/`），编译后执行印 `len=15`（基准是 `selfhost/`）。修法在编译期：`compiler.im` 记住 `dir_of(tgt)`，对 `read_file`/`write_file`/`list_dir`/`mkdir`/`run_file` 的**常量**路径参数按目标目录重基。修完 26→31；剩下 3 个按名字显式跳过，三条理由都不是编译器的：`broadcast_test.im`、`cat_game.im` 开头是 `stage 600, 400`，属于 C 前端走 GUI 管线的那套 stage DSL —— 它没有字节码形态，比较的不是回归而是一个还没实现的特性；`hw_test.im` 里有一句真 `http_get("http://example.com")`，**同一个二进制连跑两次内容就不同**（字节数相同、内容不同），拿两次运行比它量的是网络。

边界：第 2 级比的是**同一份源码在两个前端下的运行结果**，不是「两个前端在语义上等价」。它只覆盖 `selfhost/tests/` 这 30 个程序，超出这个语料库的语法今天没有读数。第 3 级（自编译定点）比第 2 级强得多：它要求编译器把自己编译一遍、且编译出来的编译器还能编译同一个程序；现在 `tools/dec_selfcompile_probe.py` 已把 C 产物、`--emit` 文本与 `--emit-inimbc` 镜像三条路都跑到同一份字节（见上表）。

### 第 3 级的第一道门：自举词法器读不进编译器自己的源码（已修，`a1a1a9c` 之后）

第 3 级一开始并不是「产物对不对」的问题，而是**连自己的输入都读不进去**。实测（修前）：

```
./build/inimerse selfhost/compiler.im --dump selfhost/compiler.im
→ lexer error: 无法识别的字符 [�] 第 275 行
→ parse error: 无法解析表达式 [/] pos=1288/1299 第275行      (退出码仍是 0)
```

原因是两套词法面不一致：`selfhost/lexer.im` 只认 `#` 行注释与 `#[...]#` 块注释（见该文件第 6 行的自述与 `:43`/`:45`/`:59` 的实现），而 `selfhost/compiler.im` 里有 6 行 `//` 注释（第 275、276、277、288、289、297 行，其中 275 行含 `§`）。C 前端的词法器接受 `//`——否则 `compiler.im` 根本加载不了——所以缺口在自举侧。对照实测：`# 中文注释`、`#[ block ]#`、`x = 3 # 行尾` 三种都干净通过，`// § …` 与 `// 中文…` 都报 `lexer error`；字符串里的中文没问题。

修法选的是保真路线（不是把那 6 行改成 `#`）：在 `selfhost/lexer.im` 的注释分支里加 `//` 行注释，语义与 C 前端一致（到行尾，非 ASCII 字节一并跳过）。修后读数（同一棵树）：

```
./build/inimerse selfhost/compiler.im --dump "$PWD/selfhost/compiler.im"
→ 6261 行，func: 54 条，lexer error / parse error 0 条，退出码 0
```

顺带修掉一个**静默空**：`--dump` 的相对路径基准是本编译器所在目录（引擎在运行前切到脚本目录），所以 `--dump selfhost/compiler.im` 会去找 `selfhost/selfhost/compiler.im`，落空后 `parse_file` 返回空列表、编译出 `main:` + `HALT` 一个字的「空程序」，而退出码仍是 0 —— **空产物与成功一模一样**。现在 `--dump` 分支先检查可读性，读不到就印 `无法读取文件: <path>`。要读仓库根相对路径时用绝对路径（`--dump "$PWD/selfhost/compiler.im"`）。

边界：这一条只说明「自举词法器能读进自己的源码」，不说明它能读出与 C 前端相同的 AST；后者要等第 3 级的定点对拍给出读数。

### 第 3 级的第二道门：`--dump` 不是产物（已加 `--emit`）

`--dump` 只印指令行（`main:` / `3,1,0,0` / …），**没有 `strings`/`floats` 池**，而 `OP_LOADK_STRING` 与 `OP_LOADK_FLOAT` 的参数是池索引 —— 少了池，两份产物无法逐字节比较，定点也就无从谈起。现在加了另一种只读子命令：

```
./build/inimerse selfhost/compiler.im --emit "$PWD/selfhost/compiler.im" /tmp/artA.txt
→ emitted /tmp/artA.txt
```

产物是一份确定的文本（`dec-artifact v1`）：`main` 段给 `code=/strings=/floats=` 三个长度，之后是池条目（`main s <i> "<escaped>"`、`main f <i> <repr>`）与指令（`main m <op,r1,r2,r3>`）；`func`/`thread` 各段同构，段序 = 产物里的顺序（不排序）。同一棵树、同一次编译，**两次运行逐字节相同**。

读数（`selfhost/compiler.im` 编译它自己）：10548 行 / 180979 B / `main code=594 strings=105 floats=0`；产物里的 8929 条指令在 `--dump` 输出里按多重集逐条匹配、缺 0 条（`artifact_instr=8929 dump_instr=8929`，`missing=0 extra=0`）；带浮点字面量的 `prog1.im` 印出 `main f 0 1.5`。

两条语言事实（都是这一节撞出来的，写下来省下一次调试）：①这门语言的字符串字面量**不认反斜杠转义**，池条目里的引号必须用 `chr(34)` 拼，写成字面反斜杠加引号会让整份源码的解析错位（实测报「无法识别的字符 [\]」并连带吃坏后续语句）；②`tag` 是保留字，不能当参数名（`expected 'parameter name', but got 'tag'`）。

边界：`--emit` 打印的 dec-artifact v1 文本仍不是引擎可加载的格式；能重新执行的产物是 `--emit-inimbc` 写的 INIMBC 镜像与 C 前端产物。`dec_selfcompile_probe.py` 比较的是上述三条路线的产物字节，详见上表第 3 级。

### 第 3 级的第三道门：语言面有多少是真的（`not`、`.type` 都曾读成「对」）

第 3 级要编译的东西比语料更大：编译器自己、词法器、解释器。所以先量一遍**语言面**——每个构造写成一份最小程序，同一份源码走两条路（C 前端解释执行 vs 自举前端编译后执行），比 `(rc, stdout)`：

```
python3 tools/dec_construct_matrix.py --bin "$PWD/build/inimerse"
→ dec-constructs: probes=68 same=65 differ=0 c-fails=0 sh-fails=0 expected-differ=3
```

`expected-differ` 的 3 个：`member-meta-container-int`、`const-function-undeclared`、`global-decl-undeclared`。`same` 的 46 个：`int-arithmetic`、`string-concat`、`array-literal`、`dict-literal`、`if-elif-else`、`while-loop`、`for-loop`、`func-call`、`recursion`、`global`、`import`、`include-statement`、`stop-all`、`elif-chain`、`nested-dict-array`、`float-literal`、`bool-and-or`、`range-call`、`push-pop`、`thread`、`when-await`、`not-standalone`、`unary-minus`、`nil-compare`、`string-index`、`dict-iterate`、`break-loop`、`return-void`、`member-type`、`repeat-count`、`do-until`、`continue-loops`、`unless-else`、`type-decls`、`for-range-sugar`、`range-single-arg`、`throw-uncaught`、`yield-statement`、`yield-in-loop`、`restart-thread`、`member-meta`、`compound-assign`、`const-decl`、`const-function`、`record-basic`、`declare-basic`、`block-basic`。

这一轮修好两个差异，两个都值得记，因为**它们在修好之前都印出一个「合法读数」**：

| 构造 | 修前自举侧 | 根因 | 修法 |
|---|---|---|---|
| `a and not b` | `MARK=true` **加两行 parse error** | `src/lexer/lexer.c:22` 有 `{"not", TOK_NOT}`，`selfhost/parser.im` 的 `parse_unary` 只认 `!`/`-` | `parse_unary` 加一支：`t["k"] == "id" and t["v"] == "not"` ⇒ `{"t":"un","op":"!","e":…}` |
| `v.type` | `MARK=false`（rc 0，无错误） | `selfhost/compiler.im` 的 `member` 分支只认 `thread.running/paused/stopped/finished`，其余一律 `OP_LOADK_BOOL 0` | `member` 里 `m == "type"` 时把接收者压栈并 `OP_CALL_BUILTIN add_str(ctx,"type") 1`（C 前端在 `src/compiler/compiler.c:1114/1129/1172` 就是这么做的） |

`v.type` 那条是这一节最重要的读数：**`false` 是一个合法类型名位上的合法值**，程序跑完、退出码 0、没有一行错误，只有和 C 前端并排看才发现读错了对象。`not` 那条反过来——错误印在 stdout 上、结论却仍然「对」，所以只读最后一行的读者会以为它对。

原先剩下 2 个 `differ` 都是循环语句形态，**自举解析器没有这两个语句**；现在 `selfhost/parser.im` 已补 `repeat`/`do…until` 解析，`selfhost/compiler.im` 已补字节码生成：

```
repeat 3 { i = i + 1 }        # 计数循环:自举侧把 { 当字典字面量,报「期望 : 但得到 =」
do { i = i + 1 } until i < 3  # 至少一次:同上
```

两者曾是缺口；修好后 `dec_construct_matrix.py` 的探针全部 `same`，并在同一轮补上 `continue` 与 `unless` 的探针（`continue` 在 while/for/repeat/do-until/range 五条循环路上都要跳过增量段的正确位置，`unless` 解析为条件取反的 `if`）。随后补上 `type-decls` 探针：`int/float/str/bool/array` 声明按 C 前端解析为赋值节点，无初值时局部写 0、顶层写空数组，与 C 前端一致。再补 `for-range-sugar`：该方言支持 `for x in 1..5` / `for x in 5..1..-2` 区间糖，解析为 `forrange` 节点，词法器数字扫描不吞掉 `..`；随后补 `range-single-arg`，让 `for x in range(5)` 缺失的起点按 0 补齐；再补 `throw-uncaught`，自举编译器现在能解析并发射 `OP_THROW`，未捕获异常与 C 路径同一读数；再补 `yield-statement`，自举编译器现在能解析并发射 `OP_YIELD`（C 侧 `src/compiler/bytecode.h` 的 `OpCode` 中 `OP_YIELD` 为 63，与 `selfhost/compiler.im` 的 `OP_YIELD = 63` 对齐，编译实测 `OP_SAY=30 OP_THROW=59 OP_YIELD=63`），顶层 `yield` 与 C 路径同一读数；再补 `yield-in-loop`（循环内含 `yield` 与 `break`，覆盖 `g_breaks` 守卫）与 `restart-thread`（`restart` 线程控制发 `THREAD_OP_RESTART=4`）；再补 `member-meta`，让 `.range/.int/.float/.str/.bool` 与 `.type` 同走内建调用（`.int` 发射 C 侧同款 `warning: x.int is deprecated, use int(x)`；容器 `.int` 仍是随前端漂移的池槽读数，探针只用标量验证该降级）；最新一轮把 `.declared` 也接到内建 `declared(value,gidx)`：裸标识符传 `global_idx`、其余传 -1，自举前端尚未生成声明边界元数据，探针里无边界声明的 `a.declared` 两侧同为 `nil`。`compound-assign` 把 `+= -= *= /=` 与后置 `++/--` 按 C 前端脱糖（`x++`/`x--` 只接受简单变量，`arr[i] += v` 走 `assignidx`）；矩阵另加 `member-meta-container-int` 为 expected-differ：`a.int` 走 `int(array)` 的 route-local 池槽（同一轮实测 C=1、自举=80，随宿主 VM 已分配数组数漂移），不是降级缺陷；并打印 `stream-diff member-meta-int: C=stderr SH=stdout status=pinned` 钉住警告流差异。`const-decl` 同时验证 `const` 与 `final` 声明能作为全局只读绑定编译并读取；对只读绑定的再赋值由 `const_assign_allowed` 在顶层抛出 `Error: cannot assign to const/final 'x'`（C 前端同样报错退出 1）；函数体内的 `const` 也走全局存储（`const-function` 验证先有全局 `k = 0`、函数内 `const k = 5` 后主程序读到 5），与 C 的 `STMT_CONST` 无视 `in_function` 始终 `register_global` 一致。但未预先在全局声明的名字上两侧有一个共同的解析顺序差异：C 先编译主段再编译函数，主段读到未解析的全局名时发射 `OP_LOAD_GLOBAL -1`（nil），而 selfhost 在查找时即记录全局名，函数里的 `const`/`global` 存储对主段可见（`MARK=nil` vs `MARK=5`）。该差异已用 `const-function-undeclared` 与不含 `const` 的 `global-decl-undeclared` 两个 expected-differ 探针钉住，WHY 明确归为全局名解析时机差异，不是 `const` 降级缺陷。最新补上 `record` 语句：解析 `record name = expr` 与 `record default store = "local|server|both"`，编译为字符串池登记 + `OP_RECORD` + `OP_STORE_GLOBAL`；`record-basic` 与 `recorded-basic` 探针两侧均输出 `MARK=10`（`recorded` 别名与 C 的 TOK_RECORD 一致）。`selfhost/compiler.im` 的 `OP_RECORD = 49` 已与 `src/compiler/bytecode.h` 枚举核对（同处 `OP_DECLARE=48`、`OP_TRY_START=57`、`OP_TRY_END=58`、`OP_THROW=59`、`OP_YIELD=63`）。`record default store` 的解析/发射仍保留，但 VM 只在 `record_default_store` 字段存放该值、全仓没有读取者，因此不把 default store 当作已验证行为，探针不覆盖它。record 的持久化产物 C/selfhost 差异已修复（原先是 `im_builtin_vm_exec` 只保存/恢复 `globals` 而不隔离 `record_meta`/`record_names`，嵌套目标的 record 元数据残留到外层并在外层退出保存时取外层 `globals[i]`，故自举宿主曾写成 `{"hp":null}`）；现在嵌套 `vm_exec` 对 record 元数据采用与外层同样的隔离/恢复，临时目录隔离自举编译器副本与 `save.dat` 的矩阵探针实测 `record-persistence: C={"hp":10} SH={"hp":10} status=matched`，并新增 `tools/vm_record_persist.test.py` 回归（嵌套目标 record 元数据不污染外层快照与退出保存，外层无 record 时不覆盖嵌套目标的 `save.dat`）。当前实现无 tag/value 的 `record name = expr` 形式；`record` 的 tag、`with` 作用域与合并策略元数据在该轮仍未实现（后续已由本条末尾“最新读数”的 record/with 标签轮补齐，以下保留为该轮边界）。`declare` 语句现在也在自举前端落地：解析 C 前端的无冒号语法 `declare { mem 1MB; threads 2; time 10ms; inst 1M; vram 2MB }`（`memv` 归一为 `vram`），按 `OP_DECLARE` 的 kind 0..4 与 float 池发射；`declare-basic` 通过 `usage()` 的 `mem_limit/threads_limit/time_limit/inst_limit` 两侧输出同一读数 `1048576,2,0.01,1000000`。当时自举镜像 writer 尚不支持 double 池，`selfhost/parser.im` 的 declare 换算只用 `float(text)` 与整数常量（本轮 INIMBC 浮点池补齐后该限制不再成立，镜像浮点池可非空，换算逻辑未改）；无效 key/unit 在自举侧静默忽略而 C 前端有 stderr 警告，`vram` 已发射但 `usage()` 不暴露，探针未覆盖这些边界。`include` 也接到 `import` 的解析/展开（自举侧不加命名空间），`include-statement` 探针两侧同为 `MARK=41`。`block-basic` 探针让自举前端能解析 `block` 语句的基本形态（`block Foo { a = 1 }`，属性赋值按 C 前端的无 tag 形态消费，编译为 no-op），两侧同为 `MARK=ok`；嵌套 init 仍未实现。`with-scope` 探针让自举前端解析 `with scope: "entity" { ... }` 并执行其 body（复用 `main` 语句节点，不新增编译器行），两侧输出 `MARK=ok`；这只覆盖解析与 body 执行，`with` 的标签值（scope/store/merge）语义在该轮仍被丢弃（后续已由本条末尾“最新读数”的 record/with 标签轮补齐，以下保留为该轮边界）。 `case-basic` 探针让自举前端解析 `case expr { 1: ... 2: ... else: ... }` 的基本分支形态（字面量/表达式模式、逗号分隔、单语句或块体、`else` 兜底），编译为 subject 暂存本地后逐个 `OP_EQ` + `OP_JUMP_IF_TRUE`；`case-compare` 再覆盖比较型分支（`< > <= >= == !=`，C 要求 action 后接比较分支时用 `{ }` 包裹）；`case-in` 验证 `in s` 成员分支、`case-match` 验证 `match "regex"` 分支（发射 `match(subject, pattern)` 内置调用）、`case-wildcard` 验证 `_` 通配（等同于 `else` 兜底并忽略 subject）；`case-guard` 验证 `as` 别名（把 subject 存入全局）和 `|` 守卫条件（匹配后求值，失败跳到下一分支）；`case-guard-bind` 验证单标识符模式在守卫下自动绑定 subject 并参与守卫求值；`case-guard-comma` 验证逗号组合守卫（`| g1, g2` 按 AND 组合）并求值；`case-else-guard` 让带 `|` 守卫的 `else` 分支（含 `else | cond`）在匹配兜底时先求值守卫；`case-else-guard-fallthrough` 钉住守卫为假时的实际落点（`else | n > 10` 假 → 后续 `else` 输出 `MARK=other`，以及 `else | n > 10` 假 → 后续 `else | n > 5` 真输出 `MARK=big`），探针对这两个探针硬编码期望输出并与 C/selfhost 两侧逐字比对；`case-try` 已实现（`4725cf16`，探针 `case-try-result`/`case-try-edges`）；结构化 payload 模式（`ok([x,y])` / `err({"kind":k})`）已实现（`6a0a5bbc`，探针 `case-try-structured`/`case-dict-structured`/`case-list-structured`），见文末最新读数。`tag-basic` 让自举前端解析 `tag grp item1, item2` 并像 C 前端一样发射 `CALL_BUILTIN tag_register`（字符串池登记 name 与各 item 后压栈，结果写回 name 寄存器）；探针通过 `tag_count("grp")` 与 `tagged("grp")` 观察注册结果，两侧同为 `MARK=2,[item1, item2]`（C 侧 `src/compiler/compiler.c:1529-1539` 的 `STMT_TAG` 同序发射）。`type-basic` 让自举前端解析 `type nums = [1, 2, 3]` 并以赋值节点写入全局，与 C 前端 `STMT_TYPE` 的 `OP_STORE_GLOBAL` 行为一致，两侧输出同为 `MARK=[1, 2, 3]`；这只覆盖表达式赋值形态，`single-body` 让自举前端支持 if/elif/else/while/for/repeat/do 的单语句体（不以 `{` 开头时只解析一条语句，与 C 前端 `parse_body` 一致）；随后 `in` 成员运算符已实现并由 `membership-in` 与 `in-precedence` 覆盖（后者验证 `1 + 2 in [3]` 与 `not 1 in [true, 2]` 的相对优先级，两侧输出 `MARK=true,false`），逗号集合字面量已覆盖。`tools/z3bounds/extract_probe_table.py` 的 pinned baseline 随之更新为 `total=68 same=65 differ=3`，`differ=3` 由 `WHY` 明确标为三个 expected-differ 边界。这与第 3 级自举定点的独立结论一致：自举编译器能编译它自己，且镜像再次自编译得到同一份 INIMBC。

最新一轮补上 `try/catch/finally`：`selfhost/parser.im` 解析 `try { } [catch [(var)] { }] [final|finally { }]`（C 词法器把 `final` 与 `finally` 归一为同一个 token，自举侧两词都接受），`selfhost/compiler.im` 按 C 的 `STMT_TRY` 发射 `OP_TRY_START(57)` / `OP_TRY_END(58)` + `OP_JUMP` 跳过 catch、handler 与 finally，并登记 `[start,end,catch,var,ignore]` 异常表；`return` 前调用 `compile_active_finally` 按从内到外内联活动 finally（返回值的寄存器已由 `protect_reg` 抬高 `local_peak`）；`--emit` 文本与 `--emit-inimbc` 都写出 try 表（文本格式 `<seg> t start,end,catch,var`，INIMBC 每段 4 个 int32，`ignore` 是运行期字段、与 C writer 一样不落盘）；宿主 `src/runtime/vm_exec_builtin.c` 的 `bc_from_data` 读取自举产物字典的 `tries` 并调用 `bytecode_add_try`，否则自举编译出的 try 表会在 `vm_exec` 边界丢失。新增 `try-catch-trigger`、`try-catch-not-triggered`、`try-finally-return`、`try-rethrow-order`、`try-bare-swallow` 五个探针，覆盖触发/未触发异常、catch 捕获、finally 顺序、return 前 finally、嵌套 finally 与重抛/throw 覆盖，矩阵读数为 `probes=73 same=70 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；`tools/z3bounds/extract_probe_table.py` 的 pinned baseline 更新为 `total=73 same=70 differ=3`。自举定点 `stage1=stage1-again=stage2=image-text=3e8b0e20…`（12616 行 / 218824 B），INIMBC 镜像 `ff87b907…`（5303 行 / 190452 B），C 前端生成的 INIMBC 镜像 188746 B。边界：`catch` 为空块时 C 按 `handlerCount==0` 记 `ignore=1`，`finally` 为空块时 C 不生成重抛尾，二者实现均按同样的「语句数」而非「子句有无」判断；`try` 体里 `break`/`continue` 仍按 C 的既有路径跳过 finally 与 `OP_TRY_END`（矩阵未钉住该悬挂异常栈边界）；C 在 finally 内联路径对 `break`/`continue` 的编译期错误诊断未在自举侧复制。

顺带两个方言事实（省下次调试）：`repeat` 是**计数**循环（`repeat 3 { … }`），`do { … } until cond` 才是「至少一次」；`repeat { … } until cond` 两种写法都不存在（C 前端报 `expected ':'`）。我第一版探针就是这么写错的，被 `c-fails` 档抓出来——那一档存在的意义就是「探针自己错」和「实现错」不要混成一个数。

量具纪律一条：被引文件里插行会顶走别处的指针——本次 `selfhost/parser.im` 在 149 行后插 9 行、`selfhost/compiler.im` 在 360 行后插 11 行，`docs/BOARD.md` 两行旧账的 5 个指针因此落空，已改指到现行行并各带一句被引原文。

边界：51 个探针是手写的**这个工具链用到的**构造，不是语言的构造全集；`same` 只说明这一份程序在两个前端下 `(rc, stdout)` 相同，不说明该构造被完整实现（例如声明边界元数据尚未生成，`.declared` 目前只在无边界声明上对齐；成员元属性的完整语义仍需后续轮次）。

## 最新读数（2026-12-27，合并 case-try、str parity、trim/upper/lower 与 structured-case 后，并补上自举 `~` 区间字面量与 `record` tag / `with` 标签）

以下各分支条目中的定点 hash/行数是该轮历史读数，仅用于追溯；当前定点与基线以本节的“自举定点”行及 `docs/STATUS.md` 为准。

- 构造矩阵：`dec-constructs: probes=91 same=88 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；pinned baseline `total=91 same=88 differ=3`，已用 `python3 tools/z3bounds/extract_probe_table.py --bin ./build/inimerse --root .` 实测：`CASES|total=91|same=88|differ=3`、`EXPECT|total=91|same=88|differ=3|status=match|source=pinned-baseline`。本轮新增 `record-tags-meta`（`record hp = 10, store: "local", scope: "entity", merge: "sum"` → `MARK=1,1,1,10`）、`with-tags-meta`（`with scope: "entity", store: "both", merge: "sum" { hp = 10 }` → `MARK=3,1,1,10`）、`assign-paren-tags`（`x = 5 (store: "both", scope: "entity", merge: "sum")` → `MARK=3,1,1,5`）、`with-tags-nested`（内层 `store: "local"` 覆盖、外层变量继承 → `MARK=1,0,0` / `MARK=3,1,1`）、`with-tags-implicit-decl`（with 内 `int z` 无初值声明后赋值 → `MARK=3,1,1,7` / `MARK=3,1,1,3`）、`record-tags-already`（显式 record 后再带标签赋值不重发元数据 → `MARK=1,0,0,2`）、`record-tags-invalid`（未知标签/表达式标签/重复标签 → `MARK=0,0,0` / `MARK=3,0,0` / `MARK=0,0,1`）、`record-default-store`（`record default store` 语法 + 分配标签 → `MARK=3,1|2,0`）、`with-tags-in-function`（函数内 with 不产生全局 record → `MARK=5`）、`assign-tags-index`（数组下标赋值带标签解析但不改变值 → `MARK=5,2`）；这些探针均通过 `EXPECTED_OUTPUT` 与 C/selfhost 两侧输出逐字比对。此外新增失败探针 `const-nodef-assign`（`const k = 1; int k`），通过 `EXPECT_FAIL` 钉住两侧 rc=1 且都含 `Error: cannot assign to const/final 'k'`。此前新增的 `interval-literals`、`case-collection-patterns`、`case-try-result` 等仍在；`expected-differ` 仍为 `member-meta-container-int`、`const-function-undeclared`、`global-decl-undeclared`。
- 自举定点：stage1 / stage1-rerun / stage2 / image-text 文本 `5aaadebbbce968a3f57fe714ffb942e536f6eafcab28ec7f55cfe009ba1b6d6d`（15,541 行 / 269,152 B）；INIMBC 镜像 `4da167d797b87cd7d143605df68e813f22fef3fa531696dfd2330b8503508200`（6,576 行 / 234,207 B）；C 前端生成的 INIMBC 镜像在 probe 的输出目录下实测 232,230 B（C 前端 INIMBC 记录相对输出产物目录的模块路径，字节数随输出目录深度和源码 checkout 路径变化，因此不把字节数作为固定基线）；`image1 == image2`；outlet 复现 `gen1-vs-gen2 same` 同 hash。 另修复自举顶层无初值赋值绕过 const/final 检查的缺口：`nodef` 分支现在先调 `const_assign_allowed`，`const k = 1; int k` 与带标签赋值均与 C 一样 rc=1 报 `Error: cannot assign to const/final 'k'`。
- 第②步 builtin 迁移（`8482e468`，在 `15637779` 上复测）：`selfhost/eval.im` 新增 `trim`/`upper`/`lower` 实现；paired probe 的 `helper-vs-C TRIM` / `UPPER` / `LOWER` 各 37/37 agrees，C 前端 vs selfhost route 11/11 agrees（当轮的 11 条读法；本轮工具已把 route 扩到 38 条）。在 `15637779` 上用现行 `dec_equivalence.py`（新增 `indirect` 类）复测：`registry=471 recognised=67 dispatched=36 forwarded=31 indirect=1 reimplemented=4 same_name=3 same_name_selfhost=0 same_name_modules=2 same_name_fixtures=3 independent=6`，独立名单 `['bool','entity_get','entity_set','lower','trim','upper']`。旧工具的 `independent=8` 把 `str`、`type` 也算进去，属于口径变更而非新增迁移：`str` 现归 `indirect`（`to_str` 对 int/float 仍调 C `str`），`type` 归 `forwarded`（`.type` 元属性由 C 前端降成 `type` builtin，自举编译器同样降级）。`entity_get`/`entity_set` 仍是 collision，C 实现保留，尚未完成迁移。
- 第②步 builtin 迁移（分支 `builtin-next`，已合并为 `26485f53`，基于 `15637779`）：`selfhost/eval.im` 新增 `startswith`/`endswith`/`index`/`replace` 的脚本实现（`dec_startswith_impl` / `dec_endswith_impl` / `dec_index_impl` / `dec_replace_impl`；非字符串实参按空串，起止/索引/替换按字节，与 C 的 POSIX 运行时一致），`bool` 分支改为取栈顶实参（`truthy(dec_last_arg(args))`）；helper 定义放在文件末尾，既有行号引用不漂移。paired probe（`--ref HEAD`，`--interp ./build/inimerse`）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`helper-vs-C TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`；selfhost route `cases=38 agrees`；collision GET C=nil/S=1、SET C=0/S=5 不变。`dec_equivalence` 在同一树：`registry=471 recognised=67 dispatched=40 forwarded=31 indirect=1 reimplemented=8 same_name=3 same_name_selfhost=0 same_name_modules=2 same_name_fixtures=3 independent=10`，独立名单 `['bool','endswith','entity_get','entity_set','index','lower','replace','startswith','trim','upper']`；`entity_get`/`entity_set` 仍是 collision。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点不受 `eval.im` 影响，仍为 `b5031db5…`（14923 行 / 258511 B）。边界：paired probe 的 20/20/20/14 是手挑案例不是证明；`bool` 仅 23 例；非字符串实参、空 pattern、重叠替换、UTF-8 字节偏移已包含；`str`/`type` 不是独立实现；`entity_get`/`entity_set` 语义不同。
- `dec_equivalence.py` 口径修订（本分支）：新增 `indirect` 类（分支经 `eval.im` helper 闭包或元属性 lowering 才到达同名 C builtin）；`forwarded` 只算直接调用；`reimplemented` 须在分支及可达 helper 中都不出现同名 C 调用。该修订使 `str` 从 independent 移到 indirect、`type` 从 independent 移到 forwarded，并在读数行加入 `indirect=`；历史读数按各轮口径保留。
- 第①步 str parity（`a942d348`）：`str(nil)`、嵌套 nil 与深度边界对齐，paired `STR 23/23`、`BOOL 23/23` agree。
- 第②步 builtin 迁移（分支 `entity-builtins`，基于 `ab2d0d73`，代码提交 `13972c045ca55503c7a0782bcc61f0773b8ef7a7`）：`entity_get`/`entity_set` 的字典路径迁到 selfhost `call_builtin`（`dec_entity_get_impl` / `dec_entity_set_impl`，按 `__base__` 链查找；原生实体句柄仍转发 C builtin）；C 运行时 `src/runtime/runtime_posix.c` / `src/runtime/runtime.c` 同步接受字典，并改为用 `vm->cur_argc` 与相对 `sp` 只弹本 builtin 的 `n` 个实参，修复 selfhost 嵌套求值时清理宿主栈的问题；`entity.im`/`entity_test.im` 删除同名脚本函数，`verse_kernel.im` 的全局表版改名为 `verse_entity_get`/`verse_entity_set`。paired probe（`--ref HEAD`，`--interp ./build/inimerse`）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`、route `cases=38 agrees`、`EGET 8/8`、`ESET 6/6`、`entity route 14 agrees`、`entity native direct vs call_builtin 6 agrees`。`dec_equivalence.py HEAD`：`registry=471 recognised=69 dispatched=42 forwarded=31 split=2 indirect=1 reimplemented=8 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=8`，`split` = `['entity_get','entity_set']`，独立名单仍为 `['bool','endswith','index','lower','replace','startswith','trim','upper']`。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点仍为 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11 通过（`src/` 66,778 行 / `.c` 63,511 行、`selfhost/` 3,939 行已重取）；targeted CTest 8/8（`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_selfcompile_fixedpoint`、`selfhost_corpus_equivalent`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`selfhost_toolchain_parses`、`selfhost_codegen_parity`）。边界：`split` 表示原生句柄走 C 转发、字典值走脚本 helper，不是独立实现；字典矩阵是手挑 8/6 例且不含 `entity_new`（现有树中其嵌套 `json_serialize`/`json_parse` 仍得到 0）；selfhost target route 不能 `entity_spawn`，原生实体语义是在宿主程序内用 `entity_spawn` 与 `call_builtin` 对照；实参少于最小值的调用属 C 栈穿透未定义行为，未纳入矩阵；Windows `runtime.c` 仅按同构逻辑修改，Linux 未编译验证。
- 第②步 builtin 迁移（分支 `builtin-next-2`，基于 `af0819b3`）：把 `substr`/`chars`/`split`/`pop` 四个纯逻辑内建迁到 `selfhost/eval.im`：新增 `dec_substr_impl` / `dec_chars_impl` / `dec_split_impl` / `dec_pop_impl`，以及文件末尾的 `dec_substr_args` / `dec_chars_args` / `dec_split_args` / `dec_pop_args`（包装只取栈顶实参加少参保护，原四个单行分支原地改调包装，未移动上方行号；`substr` 用字符串索引拼接，`split` 用 `dec_index_impl`，`pop` 用宿主 `remove`，都不回调同名 C builtin）。paired probe（`--interp ./build/inimerse`，工作树快照）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`、helper-vs-C `SUBSTR 14/14`、`CHARS 9/9`、`SPLIT 18/18`、`POP 11/11`、route `cases=77 agrees`、`EGET 8/8`、`ESET 6/6`、`entity route 14 agrees`、`entity native 6 agrees`。`dec_equivalence.py` 同一快照：`registry=471 recognised=69 dispatched=42 forwarded=27 split=2 indirect=1 reimplemented=12 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=12`；`reimplemented` 为 `['substr','split','chars','pop','bool','trim','upper','lower','startswith','endswith','index','replace']`。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点仍为 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11（`selfhost/` 4,027 行，`docs/STATUS.md` 基线表已重取）；targeted CTest 9/9 通过（`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_selfcheck_regression`、`line_refs_report_regression`、`selfhost_toolchain_parses`、`selfhost_codegen_parity`）。边界：helper 的相等行只覆盖手挑输入；`substr` 的负索引/超界和 UTF-8 字节偏移按 C 语义钉住；少于所需实参的调用在 C 侧只读遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 `nil`；`chars`/`split` 的数组结果按长度或 `str()` 比较；实现依赖宿主 `len`/`substr`/`push`/`remove` 等基础操作；未改 C 运行时。
- 第②步 builtin 迁移（分支 `builtin-next-3`，基于 `78d75bde`）：把 `ord`/`keys`/`has` 三个纯逻辑内建迁到 `selfhost/eval.im`：新增 `dec_ord_impl` / `dec_keys_impl` / `dec_has_impl`，以及文件末尾的 `dec_ord_args` / `dec_keys_args` / `dec_has_args`（包装取栈顶实参；三个原单行分支原地改调包装，未移动上方行号；`ord` 用字符串首字节与 `chr(1..255)` 比较，空串/非字符串为 0；`keys` 用 `for k in v` 收集字典键，非字典为 `[]`；`has` 用 `==` 比较键，非字典为 `false`；都不回调同名 C builtin，未改 C 运行时）。paired probe（`--interp ./build/inimerse`，工作树快照 `521d46c7…`）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`、helper-vs-C `SUBSTR 14/14`、`CHARS 9/9`、`SPLIT 18/18`、`POP 11/11`、`ORD 18/18`、`KEYS 14/14`、`HAS 14/14`、route `cases=96 agrees`、`EGET 8/8`、`ESET 6/6`、`entity route 14 agrees`、`entity native 6 agrees`。`dec_equivalence.py` 同一快照：`registry=471 recognised=69 dispatched=42 forwarded=24 split=2 indirect=1 reimplemented=15 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=15`；`reimplemented` 为 `['has','ord','substr','split','chars','pop','keys','bool','trim','upper','lower','startswith','endswith','index','replace']`。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点仍为 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11（`selfhost/` 4,078 行，`docs/STATUS.md` 基线表已重取）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）；`check_line_refs.py --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）。边界：helper 的相等行只覆盖手挑输入；`ord` 只取首字节（UTF-8 多字节按字节，非字符串为 0）；`keys`/`has` 仅接受字典，键迭代顺序按字典插入顺序，`has` 用 `==`（与 `val_eq` 一致，`1 == 1.0`）；少于所需实参的调用在 C 侧只读遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 `nil`；实现依赖宿主 `chr`/`len`/`str`/字典 `for-in` 与 `==`；未改 C 运行时。
- 第②步 builtin 迁移（分支 `builtin-next-4`，基于 `f5e27bc3`）：把 `len`/`count`/`size` 三个纯逻辑内建迁到 `selfhost/eval.im`：新增 `dec_len_impl` / `dec_count_impl` / `dec_size_impl` / `dec_collection_len_impl`，以及文件末尾的 `dec_len_args` / `dec_count_args` / `dec_size_args`（包装按实参个数取栈顶一个，原三个单行分支原地改调包装，未移动上方行号；`len` 对 set 用宿主 `list` 计数，非可枚举 set 为 0；`count`/`size` 对非可枚举 set 为 nil；`size` 对负 int/float 为 nil；都不回调同名 C builtin，未改 C 运行时）。`join` 本轮不迁：C 的 `join` 把 set 渲染为 `set(4)`，长数组每个元素按 255 字节截断且输出上限 128 字节，而 selfhost `to_str` 没有 set 分支、嵌套值也不同，属于 `str` 分层问题，记录证据跳过。paired probe（`--interp ./build/inimerse`，工作树快照 `888d819c…`）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`、helper-vs-C `SUBSTR 14/14`、`CHARS 9/9`、`SPLIT 18/18`、`POP 11/11`、`ORD 18/18`、`KEYS 14/14`、`HAS 14/14`、`LEN 23/23`、`COUNT 23/23`、`SIZE 23/23`、route `cases=122 agrees`、`EGET 8/8`、`ESET 6/6`、`entity route 14 agrees`、`entity native 6 agrees`。`dec_equivalence.py` 同一快照：`registry=471 recognised=70 dispatched=44 forwarded=23 split=2 indirect=1 reimplemented=18 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=18`；`reimplemented` 为 `['len','count','size','has','ord','substr','split','chars','pop','keys','bool','trim','upper','lower','startswith','endswith','index','replace']`。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点仍为 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11（`selfhost/` 4,152 行，`docs/STATUS.md` 基线表已重取）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）；`check_line_refs.py --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）。边界：helper 相等行只覆盖手挑输入；set 只能在宿主程序内做 helper-vs-C 对照（selfhost target route 上纯 `Z[...]` 字面量求值为 nil；混合 set 字面量如 `s = 1, 2, Z[7~9]` 或 `len(1, 2, Z[7~9])` 会报 `parse error: 无法解析表达式 [,]`，属未定义路径且 len/size 读数随树变化——f5e27bc3 上 s 的 size=nil，builtin-next-4 上 size=1，inline len 由 1 变 0——不计入 route 覆盖），`len` 的 set 路径依赖宿主 `list`，`count`/`size` 对不可枚举集合为 nil；少于所需实参的调用在 C 侧只读遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 `nil`；`join` 与 `len` 的类型强转/分层边界留待后续；未改 C 运行时。
- 第②步 builtin 迁移（分支 `builtin-next-5`，基于 `9c3ae1dd`）：把 `bit_and`/`bit_or`/`bit_xor`/`bit_not`/`shl`/`shr` 六个 64 位整数内建迁到 `selfhost/eval.im`：新增 `dec_bit32` / `dec_bit_split` / `dec_bit_combine` / `dec_bit_binary_impl` / `dec_bit_and_impl` / `dec_bit_or_impl` / `dec_bit_xor_impl` / `dec_bit_not_impl` / `dec_shl_impl` / `dec_shr_impl`，以及文件末尾的 `dec_bit_and_args` 等包装；包装按实参个数取栈顶所需实参并设少参保护，六个 dispatch 分支追加在 `call_builtin` 末尾（新增行只移动其后的 helper 行；现有文档中的 `selfhost/eval.im` 行号引用均在 313 行内，未受影响），helper 全部追加在文件末尾，未改 C 运行时。bit 运算按 64 位有符号整数实现：`bit_and`/`bit_or`/`bit_xor` 用两个 32 位无符号分片计算，`shl` 在 `n>=64` 或溢出时抛 `numeric_overflow`，`shr` 在 `n>=64` 时按符号饱和（负数为 -1），`bit_not` 对最小值做特判。paired probe（`--ref` 工作树快照 `b9583258…`，`--interp ./build/inimerse`）：`loadable=yes`；`STR 23/23`、`BOOL 23/23`、`TRIM/UPPER/LOWER` 各 37/37、`STS/ETS/IDX` 各 20/20、`REP 14/14`、helper-vs-C `SUBSTR 14/14`、`CHARS 9/9`、`SPLIT 18/18`、`POP 11/11`、`ORD 18/18`、`KEYS 14/14`、`HAS 14/14`、`LEN 23/23`、`COUNT 23/23`、`SIZE 23/23`、`BITAND 19/19`、`BITOR 18/18`、`BITXOR 18/18`、`BITNOT 10/10`、`SHL 21/21`、`SHR 19/19`、route `cases=145 agrees`、`EGET 8/8`、`ESET 6/6`、`entity route 14 agrees`、`entity native 6 agrees`。`dec_equivalence.py` 同一快照：`registry=471 recognised=76 dispatched=50 forwarded=23 split=2 indirect=1 reimplemented=24 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=24`；`reimplemented` 为 `['len','count','size','has','ord','substr','split','chars','pop','keys','bool','trim','upper','lower','startswith','endswith','index','replace','bit_and','bit_or','bit_xor','bit_not','shl','shr']`。构造矩阵仍为 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点仍为 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11（`selfhost/` 4,289 行，`docs/STATUS.md` 基线表已重取）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）；`check_line_refs.py --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）。边界：helper 相等行只覆盖手挑输入；`err-*` 行在 C 路由内用 try/catch 钉住错误字符串，selfhost target route 不支持 try/catch，故 route 只覆盖不抛错的成功结果；少于所需实参的调用在 C 侧读取遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 `nil`；未改 C 运行时。
- 第②步 builtin 迁移（分支 `builtin-next-6`，基于 `45b1310e`，代码提交 `8502df81`）：把 `sum`/`ok`/`err`/`is_ok`/`result_value` 五个纯逻辑内建迁到 `selfhost/eval.im`：新增 `dec_sum_impl` / `dec_ok_impl` / `dec_err_impl` / `dec_is_ok_impl` / `dec_result_value_impl` 及 `dec_*_args` 包装追加在文件末尾；五个 dispatch 分支追加在 `call_builtin` 末尾（`selfhost/eval.im:455-459`；工作树根 `git grep -nE 'eval\.im:[0-9]+'` 对跟踪文件命中 19 条且均在 `docs/` 下，最长 `:311-313`；`check_line_refs --report` 实测断言 0，但不证明锚点正确），未改 C 运行时。`sum` 逐元素检查 int/float（非数值元素抛 `sum: non-numeric element`），有 float 则按 float 累加，否则整数累加溢出走引擎的 `numeric_overflow`；set 路径调用宿主 `list(v)`（C 的 `for x in set` 由 `len`+`index` 降级，对 set 取索引为 nil，不可用）。`ok`/`err` 构造含布尔 `ok` 的 dict；`is_ok` 仅在 dict 的 `"ok"` 为 bool true 时为 true；`result_value` 仅在 `ok` 为 bool true 时返回 `"value"` 字段，否则 nil。`list` 本轮跳过：set 枚举依赖同名 C `list`，helper 内调用会让 `dec_equivalence` 把 `list` 归为 indirect，且 `for x in set` 不可用；`join`/`str` 仍因 set 渲染/字符串分层跳过；`round`/`sqrt`/`range` 因 IEEE/-0/位精确或 set 构造依赖跳过。paired probe（`--ref HEAD`，`--interp ./build/inimerse`）：`loadable=yes`；既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise 矩阵全部 agrees；`SUM 19/19`、`OK 6/6`、`ERR 5/5`、`ISOK 9/9`、`RV 8/8`，route `cases=166 agrees`，`EGET 8/8`、`ESET 6/6`、entity route 14、entity native 6 agrees。`dec_equivalence.py HEAD`：`registry=471 recognised=76 dispatched=55 forwarded=23 split=2 indirect=1 reimplemented=29 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=29`；`reimplemented` 新增 `sum`/`ok`/`err`/`is_ok`/`result_value`。构造矩阵 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点 `b5031db5…`（14923 行 / 258511 B）、INIMBC `bc5bf0f4…`（6273 行 / 224983 B）；`check_baseline_counts.py --report` 11/11（`selfhost/` 4,380 行，`docs/STATUS.md` 基线表已重取）；targeted CTest 12/12；`check_line_refs.py --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）。边界：helper 相等行只覆盖手挑输入；`sum` 的 set 路径仍调用宿主 `list`，selfhost target route 上 set/range 字面量不可用（纯 `Z[...]` 为 nil、混合 set 字面量 parse error），因此 set 覆盖只在 helper-vs-C 矩阵内；`sum` 错误字符串（非数值元素/overflow）只在 C 路由 try/catch 内验证；`result_value` 的 zero-arg 调用在 C 侧读遗留栈/寄存器、未纳入矩阵（route 用非零实参，selfhost wrapper 返回 nil）；少于所需实参的调用同前。
- 第②步 builtin 迁移（分支 `builtin-next-7`，基于 `fdadd2e3`）：把 `join` 迁到 `selfhost/eval.im`：分支 `selfhost/eval.im:390` 原地改为调 `dec_join_impl(args)`（保持 6 行，既有锚点不动）；文件末尾新增 `dec_join_float_impl` / `dec_join_vts_impl` / `dec_join_array_impl` / `dec_join_impl`（`selfhost/eval.im:1032-1140`），按栈顶实参选 `(arr, sep)`（末实参为字符串且实参≥2 时末实参是分隔符、前一个是数组，否则末实参是数组、分隔符空串），复刻 C `value_to_string` 的数组 256 字节元素缓冲/字符串 255 字节截断/数组和 dict 的严格 fit 规则及 `vts_double`（整值、±0、1e15 阈值 `%.17g`、6 位小数四舍五入、尾零去除）；set/function/unknown 叶子走不同名宿主 `str`，dict 用 `keys`+`entity_get`，无同名 `join` 调用，未改 C 运行时。注意 selfhost 语法不接受行内 `;`：helper 内分号已拆行，使 `selfhost/tests/*.im`（import `../eval.im`）可被自举 parser 解析。paired probe（`--ref` 工作树快照 `c73d4ee1…`，`--interp ./build/inimerse`）：`loadable=yes`；`JOIN 38/38`、route `cases=180 agrees`，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/EGET/ESET 各矩阵全部 agrees（entity route 14、native 6 agrees）。`dec_equivalence.py` 同一快照：`registry=471 recognised=76 dispatched=55 forwarded=22 split=2 indirect=1 reimplemented=30 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=30`；`join` 现属 `reimplemented`（`forwarded` 23→22、`reimplemented` 29→30）。构造矩阵 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点 `b5031db5…`（14923 行/258511 B）、INIMBC `bc5bf0f4…`（6273 行/224983 B），C 前端 INIMBC 222891 B（输出目录相关，不作固定基线）；`check_baseline_counts --report` 11/11（`selfhost/` 4,496 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）。`list`/`str` 本轮仍跳过。`list`：C 的 `list(array)` 返回原数组，`list(set)` 经 `vm_set_to_array` 枚举（kind0/kind2；命名集/无限集返回 nil），其余 nil；selfhost 无不同名的 set 枚举原语，`for x in set` 被 C 编译器降成 `len`+索引而 set 索引总是 nil；helper 若调用宿主 `list(v)` 会被 `dec_equivalence` 归为 `indirect`（同名调用），故不伪造。`str`：C 顶层 `str` 对 int 用 `%lld`、float 用 `%.17g`（`0.1`→`0.10000000000000001`）、字符串不截断、容器走 `value_to_string` 1024 缓冲；selfhost `to_str` 顶层 int/float 虽走宿主 `str`，但容器内浮点按 17 位而非 `value_to_string` 的 6 位（实测 `str([0.1])` C=`[0.1]`、selfhost=`[0.10000000000000001]`），无 set 分支，且不取栈顶实参（`str(1,2,3)` C=`3`、selfhost=`1`）；语言无 `%.17g`/嵌套格式化原语，需先补底层格式化层；本轮未改 C 运行时。纠正 `builtin-next-4` 行中 join 跳过说明的两点：现行 C `value_to_string` 的 set 叶子按 kind 渲染为 `set(n)`/`set(name)`/`set(name interval)`/`set(?)`（并非固定 `set(4)`），`join` 源实现没有 128 字节总上限（每个元素 256 字节缓冲、动态 cap）；当时 `str` 分层未解决属实，本轮用脚本内复刻 `vts_double`/缓冲规则在 join 层解决。边界：`join` 的矩阵是手挑 38 例，route 180 例中 J1-J14 为 join；set/range 案例只做 helper-vs-C（selfhost target route 不能构造 set/range）；C `join` 在 `value_to_string` 枚举有限 set 前已弹出数组，内联数组字面量中的 set 可能被 GC 回收导致 C 返回 nil（矩阵改用命名数组变量避开）；零实参与少于所需实参的调用在 C 侧只读遗留栈/寄存器，未纳入矩阵，helper 返回 nil；`join` 的 set/function/unknown 叶子依赖宿主 `str`（不同名），不是独立字符串实现。
- 第②步 builtin 迁移（分支 `builtin-next-8`，基于 `fcf9e1da`，代码提交 `39bb0a8c`）：为解除 `list`/`str` 的底层缺口，在共享 `src/vm/vm.c` 追加六个低位宿主内建 `set_items`/`set_repr`/`fmt_int`/`fmt_float17`/`fmt_float6`/`value_kind`（`vm_register_extra_builtins`；`src/runtime/runtime.h` 声明，`src/main.c:1074`/`:1103` 原有调用行内加注册，未改 `runtime_posix.c`/`runtime.c` 行号；内建注册数 614→620，`dec_equivalence` registry 471→477）：`set_items` 复用 `vm_set_to_array` 语义（有限 set 得数组，无限/不可枚举得 nil）；`set_repr` 复刻 `value_to_string` 的 set 叶子 `set(n)`/`set(name)`/`set(name interval)`/`set(?)`；`fmt_int`/`fmt_float17`/`fmt_float6` 分别给出顶层 `%lld`、顶层 `%.17g` 与容器 6 位小数 `vts_double`；`value_kind` 给出 `str`/`value_to_string` 的类型分派名。`selfhost/eval.im` 用这些原语实现 `dec_list_impl`/`dec_list_args` 与 `dec_str_impl`/`dec_vts_impl`/`dec_str_args`：`list` 分支新增在 `selfhost/eval.im:378`（数组返回原对象、set 经 `set_items`、其余 nil），`str` 分支 `selfhost/eval.im:377` 原地改为 `dec_str_args`，既有锚点（join `:390`、sum/result `:455-459`、旧 helper `:1032-1140`）未移动，新 helper 追加在 `:1142-1241`；helper 内无同名 `str`/`list` 调用（依赖 `value_kind`/`fmt_*`/`set_repr`/`set_items`/`keys`/`entity_get`/`substr`/`len`）。paired probe（工作树快照 `954b8b7c…`，`--interp ./build/inimerse`）：`loadable=yes`；`STRFMT 57/57`、`LIST 23/23`、set-value route C-only 9 agrees、selfhost route `cases=210 agrees`，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/join/EGET/ESET 全 agrees（entity route 14、native 6 agrees）。`dec_equivalence.py` 同一快照：`registry=477 recognised=76 dispatched=56 forwarded=22 split=2 indirect=0 reimplemented=32 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=32`；`str` 由 `indirect` 转为 `reimplemented`，`list` 新入 `reimplemented`（“无同名调用”仍是上界口径，不等于完整证明）。构造矩阵 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点 `b5031db5…`（14923 行/258511 B）、INIMBC `bc5bf0f4…`（6273 行/224983 B），C 前端 INIMBC 222891 B（输出目录相关，不作固定基线）；`check_baseline_counts --report` 11/11（`src/` 66,871 行 / `.c` 63,603 行、内建注册 620、`selfhost/` 4,597 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过（名单同前批 12 项）。边界：set/range/function 在 selfhost target route 不可构造，`STRFMT`/`LIST` 的 set/function 与 set_repr 案例只在 helper-vs-C 矩阵，`SET_ROUTE_PROGRAM` 9 例只在 C 路由；paired route 的 `str` 用 `0.0`（selfhost parser 丢失 `-0.0` 字面量符号，`STRFMT` 在 C 前端仍钉 `-0.0`）；`STRFMT` 的 `arr-many`（200 元素）因 `say` 行 1 KiB 截断改为只比长度+相等；C 侧 `str([set_interval])` 探针曾挂起，故嵌套 set 案例改用内联 set；零实参 `str`/`list` 与少于所需实参的调用在 C 侧读遗留栈/寄存器，未纳入矩阵（selfhost 包装返回 nil）；`sum` 的 set 路径调用脚本侧 `list(v)`，而 `list` 现已由 `dec_list_args`/`set_items` 实现，不再是宿主同名依赖（分类器也不计为 indirect）。新增的六个低位原语注册为公开宿主 builtin（脚本可见），这是为解除 `list`/`str` 缺口新增的能力面。

- 第②步 builtin 迁移（分支 `builtin-next-9`，基于 `13ab6852`，代码提交 `60cb8942`）：把 `push`/`type`/`result_error`/`round` 迁到 `selfhost/eval.im`：`push` 分支（`:379-382`）改为调 `dec_push_args`，`type` 分支（`:383`）原地改为调 `dec_type_args`，文件末尾追加 `dec_push_impl`/`dec_push_args`、`dec_type_impl`/`dec_type_args`、`dec_result_error_impl`/`dec_result_error_args`、`dec_round_y_impl`/`dec_round_impl`/`dec_round_args`（`:1244-1337`），并在 import helper 区删两行空行抵销 `call_builtin` 末尾新增的 `result_error`/`round` 两行（`:460-461`），既有锚点（`str:377`、`list:378`、`join:390`、`sum/result:455-459`、旧 helper `:1032-1241`）未移动，未改 C 运行时。`push` 对数组在 `len(arr)` 处写入并返回 1，非数组不改值也返回 1；`type` 用 `value_kind` 映射（nil→nil，function→`unknown`，其余同名）；`result_error` 对非 dict 返回 nil，dict 且 `ok` 为 bool true 返回 nil，否则返回 `error` 字段；`round` 复刻 C 的两位栈参数、digits 取 int32 环绕/float 越界按 -12/夹到 ±12、int 与 float 的 `%.17g` 负零检测、NaN 返回自身、半远离零舍入与 10^digits 缩放（helper 内不调同名 `round`；`type` helper 不调同名 `type`）。paired probe（工作树快照 `7f78c03c…`，`--interp ./build/inimerse`）：`loadable=yes`；`PUSH 10/10`、`ROUND 23/23`、`RESERR 10/10`、`TYPE 11/11`、selfhost-only `type` route `cases=8 agrees`、共享 route `cases=228 agrees`，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/join/strfmt/list/set_route/EGET/ESET 全 agrees（entity route 14、native 6 agrees）。`dec_equivalence.py` 同一快照：`registry=477 recognised=76 dispatched=58 forwarded=20 split=2 indirect=0 reimplemented=36 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=36`；`reimplemented` 新增 `push`/`type`/`result_error`/`round`（名单其余不变）。构造矩阵 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点 `b5031db5…`（14923 行/258511 B）、INIMBC `bc5bf0f4…`（6273 行/224983 B），C 前端 INIMBC 222891 B（输出目录相关，不作固定基线）；`check_baseline_counts --report` 11/11（`selfhost/` 4,693 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过。边界：helper 相等行只覆盖手挑输入；C 前端把 `type` 当关键字拒绝 `type(...)`，故 `TYPE_CASES` 用 C `.type` 对齐脚本 helper（含 set/range/function），公开 `type(...)` 只在 selfhost target route 覆盖 8 例；`round` 的 NaN/inf、`type` 的 set/function 只在 helper-vs-C 矩阵，`round` 的 int digits 环绕/float 越界 clamp 依据本地探针与 23 例矩阵（另有 3190 例本地压力探针 bad=0）；`push` 的数组/非数组与 top-N 修改路由均有覆盖；少于所需实参的调用在 C 侧读遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 nil；`round` 在 `|y|>=2^52` 直接返回，C libm 与脚本半远离零在矩阵外不保证逐位一致。 非数字实参未纳入 ROUND 矩阵：这是既有跨平台分歧（POSIX `posix_core_round` 返回 nil，Windows `builtin_round` 抛 `round: expected number`；`docs/AUDIT.md` §1.47 与 `vtest/round_nonnumber_contract_v06.im` 按平台分别钉住），selfhost helper 当前按 POSIX 返回 nil，因此在 Windows 上与 Windows C 不同；该分歧沿用既有平台契约，未在本轮统一。
- 第①步自举 INIMBC 浮点池（分支 `selfhost-inimbc-float`，基于 `452ebdf8`）：C 写侧 `src/compiler/bytecode.c` 的 `bytecode_write`/`bytecode_read` 布局为 `magic/version`（`bytecode_write_file`/`bytecode_read_file` 的 8 字节 `INIMBC`+版本）后先写指令数 `count`，再字符串池（int32 计数 + 每条 len 含 NUL、字节、NUL）、浮点池（int32 计数 + 每条 `fwrite` 8 字节 double）、代码（`count` 条、每条 4 个 int32）、函数段（递归后跟 argc 与名字）、线程段、try 表、全局名表；本机小端下浮点池为每条 8 字节 IEEE-754 LE。自举 `selfhost/compiler.im` 的 `push_segment` 原写 `push_le32(out, 0)`，现写 `len(d["floats"])` 并用新增宿主低位内建 `float_bits`（`src/vm/vm.c` `extra_builtin_float_bits`，注册于 `vm_register_extra_builtins`；内建注册数 620→621）取 double 位模式，再用 `bit_and`/`shr` 按小端逐字节写出 8 字节；读侧 `src/runtime/vm_exec_builtin.c`/`bytecode.c` 无需改动。删 `any_floats` 与 `--emit-inimbc` 的浮点拒绝分支。`tools/dec_mirror_behavior_probe.py` 新增 `float-constants`、`interval-default-bounds`，CLI `float-pool` 由预期失败改为三路成功；实测 `mirror: cases=11 red=0 green=11`，`float-pool` 三路 92 B、镜像 224575 B；`check_inimbc_writer_half.py` 仍 `written=318 consumed=318 file=418`。自举定点 stage1 / rerun / stage2 / image-text 文本 `9d7cdf25…`（14903 行 / 258094 B），INIMBC `d7200c41…`（6269 行 / 224575 B）；outlet gen1==gen2 同 hash；C 前端 INIMBC 222442 B（输出目录相关）。构造矩阵 `probes=80 same=77 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；`check_baseline_counts --report` 11/11（`src/` 66,887 行 / `.c` 63,619 行、内建注册 621、`selfhost/` 4,693 行）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 13/13。边界：`float_bits` 是新增公开宿主 builtin；C writer 用 native-endian `fwrite(double)`，自举 writer 写 LE，故仅在小端主机上一致（既有整数池同样如此）；selfhost parser 仍丢 `-0.0` 字面量符号，NaN/inf 无字面量覆盖；本次只证明手挑 float/open-interval 程序三路一致与 Bootstrap 定点。
- 第②步 builtin 迁移（分支 `builtin-next-10`，基于 `7545b179`，代码提交 `036ff6b0`）：把 `unwrap_or`/`dict_has` 迁到 `selfhost/eval.im`：两个 dispatch 分支追加在 `call_builtin` 末尾（`selfhost/eval.im:462-463`），文件末尾追加 `dec_unwrap_or_impl`/`dec_unwrap_or_args` 与 `dec_dict_int_hash_impl`/`dec_dict_mul32_impl`/`dec_dict_hash_impl`/`dec_dict_key_match_impl`/`dec_dict_has_impl`/`dec_dict_has_args`（`:1340-1428`）；helper 无同名 `unwrap_or`/`dict_has` 调用，未改 C 运行时。`unwrap_or` 在 dict 的 `"ok"` 为 bool true 时返回 `"value"`，否则返回末实参（缺第二个实参为 nil）；`dict_has` 对 dict 按 `val_eq` 语义比较键（bool/int 不交叉、int/float 在 int32 范围内交叉相等、字符串按同一哈希、数组/dict 仅同一句柄、set 与 function 键不匹配），非 dict 为 false。paired probe（工作树快照 `5252b57d…`，`--interp ./build/inimerse`）：`loadable=yes`；`UNWRAP 17/17`、`DICTHAS 27/27`、set-value route C-only 9 agrees、selfhost route `cases=255 agrees`、selfhost-only type route 8 agrees、entity route 14 agrees、entity native 6 agrees，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/join/strfmt/list/set_route/push/round/result_error/type 矩阵全部 agrees。`dec_equivalence.py HEAD`（`036ff6b0`）：`registry=478 recognised=77 dispatched=60 forwarded=20 split=2 indirect=0 reimplemented=38 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=38`；`unwrap_or`/`dict_has` 进入 `reimplemented`/`independent`。构造矩阵 `probes=91 same=88 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点文本 `5aaadebb…`（15,541 行/269,152 B）、INIMBC `4da167…`（6,576 行/234,207 B），C 前端 INIMBC 约 232 KB（输出目录相关，不作固定基线）；`check_baseline_counts --report` 11/11（`selfhost/` 4,926 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）。边界：helper 相等行只覆盖手挑输入；set 键与函数键的 `dict_has` 只在 helper 矩阵覆盖，selfhost target route 不能构造 set/range/函数字面量；少于所需实参的调用在 C 侧读取遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 nil；实现依赖既有 `bit_and`/`bit_xor`/`shr`/`float_bits`/`keys`/`chars`/`ord` 等宿主操作。
- 第②步 builtin 迁移（分支 `builtin-next-11`，基于 `a7e06616`，代码提交 `173973b4`）：把 `remove` 迁到 `selfhost/eval.im`，并新增低位 C 原语 `dict_delete`（`src/vm/vm.c` 的 `extra_builtin_dict_delete`，注册于 `vm_register_extra_builtins`；只做 dict 删除并复用 `vm_dict_remove` 的哈希/相等，数组移位留在脚本；未改 `runtime_posix.c`/`runtime.c`/`main.c`）。`remove` 分支 `selfhost/eval.im:400-403` 原地改为调 `dec_remove_args`，文件末尾追加 `dec_remove_impl`/`dec_remove_args`（`:1431-1450`）：dict 走 `dict_delete`，非数组返回 false，数组只接受 `value_kind(key)=="int"`，负索引/越界返回 false，否则左移并 `pop`；helper 无同名 `remove` 调用。paired probe（`--ref HEAD`，`--interp ./build/inimerse`）：`loadable=yes`；`REMOVE 31/31`、set-value route C-only 9 agrees、selfhost route `cases=269 agrees`、selfhost-only type route 8 agrees、entity route 14 agrees、entity native 6 agrees，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/join/strfmt/list/set_route/push/round/result_error/type/unwrap_or/dict_has 矩阵全部 agrees。`dec_equivalence.py HEAD`：`registry=479 recognised=77 dispatched=60 forwarded=19 split=2 indirect=0 reimplemented=39 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=39`；`remove` 进入 `reimplemented`/`independent`，`forwarded` 20→19。构造矩阵 `probes=91 same=88 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点文本 `5aaadebb…`（15,541 行/269,152 B）、INIMBC `4da167…`（6,576 行/234,207 B），C 前端 INIMBC 约 232 KB（输出目录相关，不作固定基线）；`check_baseline_counts --report` 11/11（`src/` 66,929 行 / `.c` 63,661 行、内建注册 622、`selfhost/` 4,947 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过（名单同前批 12 项）。边界：helper 相等行只覆盖手挑输入；`dict_delete` 是新增公开宿主 builtin（只删 dict 键，数组/其余类型不动）；`remove` 的 dict 路径依赖它，数组路径为脚本左移；少于所需实参的调用在 C 侧读遗留栈/寄存器，未纳入矩阵，selfhost 包装返回 false；selfhost target route 不能构造 set/range/函数字面量，故这些值的 `remove` 只在 helper-vs-C 矩阵覆盖。
- 第②步 builtin 迁移（分支 `builtin-next-12`，基于 `d537874f`，代码提交 `412cebbf`）：把 `fmt_int` 与 `tag_register`/`tagged`/`tag_count` 迁到 `selfhost/eval.im`，并让自举求值器在 `selfhost/eval.im:357` 原位支持 `tag` 语句（`} elif t == "tag" { dec_tag_stmt_register(s) }`）。四个 dispatch 分支追加在 `selfhost/eval.im:464-467`，文件末尾追加 `dec_fmt_int_impl`/`dec_fmt_int_args`、`dec_tag_arg_str`/`dec_tag_trunc_impl`/`dec_tag_find_impl`/`dec_tag_register_impl`/`dec_tagged_impl`/`dec_tag_count_impl`/`dec_tag_stmt_register`（`selfhost/eval.im:1455-1547`，脚本状态 `_tag_state = []` 在 `:1452`）；为保持既有 helper 锚点，import helper 区删 4 个空行（`dec_join_float_impl` 仍在 `:1032`，旧 helper 块 `:1032-1140` 未动），未改 C 运行时。`fmt_int` 对 int 输出十进制 int64（含 min 特判），非 int 返回 nil；`tag_register` 以首实参为标签名（非字符串按空串）、其余实参为标签项（非字符串按空串，逐项 63 字节截断，最多 64 个标签/每标签 256 项），即使到上限也返回 1，零实参返回 0；`tagged` 取栈顶实参查首个匹配标签并返回项数组副本或 `[]`，`tag_count` 返回首个匹配计数或 0；所有 helper 无同名 C builtin 调用。paired probe（`--ref HEAD`，`--interp ./build/inimerse`）：`loadable=yes`；`FMTINT 25/25`、`TAG 98/98`、route `cases=293 agrees`，既有 STR/BOOL/TRIM/UPPER/LOWER/startswith/endswith/index/replace/substr/chars/split/pop/ord/keys/has/len/count/size/bitwise/sum/ok/err/is_ok/result_value/join/strfmt/list/set_route/push/round/result_error/type/unwrap_or/dict_has/remove 矩阵全部 agrees（entity route 14、native 6 agrees）。`dec_equivalence.py HEAD`：`registry=479 recognised=80 dispatched=64 forwarded=19 split=2 indirect=0 reimplemented=43 same_name=1 same_name_selfhost=0 same_name_modules=0 same_name_fixtures=1 independent=43`；`reimplemented` 新增 `fmt_int`/`tag_register`/`tagged`/`tag_count`（`independent` 仍只是上界口径）。构造矩阵 `probes=91 same=88 differ=0 c-fails=0 sh-fails=0 expected-differ=3`；自举定点文本 `5aaadebbbce968a3f57fe714ffb942e536f6eafcab28ec7f55cfe009ba1b6d6d`（15,541 行 / 269,152 B）、INIMBC `4da167d797b87cd7d143605df68e813f22fef3fa531696dfd2330b8503508200`（6,576 行 / 234,207 B），C 前端 INIMBC 232,284 B（输出目录相关，不作固定基线）；`check_baseline_counts.py --report` 11/11（`selfhost/` 5,044 行，`docs/STATUS.md` 基线表已重取）；`check_line_refs.py --report` 断言 0（`assertions=0 causes=0 consequential=0 measured_cells=21`）；targeted CTest 12/12 通过（`selfhost_toolchain_parses`、`selfhost_codegen_parity`、`posix_runtime_parity`、`selfhost_interpreter_runs`、`selfhost_corpus_equivalent`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`、`selfhost_mirror_behavior`、`line_refs_selfcheck_regression`、`baseline_counts_regression`、`baseline_counts_selfcheck_regression`、`line_refs_report_regression`）。边界：helper 相等行只覆盖手挑输入；`tag_*` 的状态是脚本模块全局 `_tag_state`（不是 C VM 的 tag 表），C/自举只在各自独立运行同一程序时对照；`tag_register()` 零实参在矩阵中对照为 0（与 C 一致）；`tagged()`/`tag_count()` 的零实参在 C 侧会读遗留栈或寄存器，未纳入矩阵/route，脚本侧分别返回 `[]`/0，不是等价承诺；`fmt_int` 的额外实参取栈顶、非 int 返回 nil 与 C 一致。本轮其余候选跳过：`str2int` 仅 Windows `src/mod/io_mod.c` 实现、POSIX 构建为 stub；`match` 在 POSIX 走 `regcomp`/`regexec`（Windows 另有实现），无脚本正则原语；`declared` 依赖编译器声明边界元数据（自举前端尚未生成），按 lead 更正不计为迁移候选，降级探测成功不等于等价迁移；`record_*` 依赖 VM `record_meta`/全局表与 I/O，脚本无法访问；`value_kind`/set 低位内建是宿主原语，不是用户语义迁移。

- 已知边界：`case try` 结构化 payload（dict / 带绑定 list）已在 `6a0a5bbc` 实现，普通 `case` 的单个 dict/带绑定或嵌套 list 也走结构模式；但 C 对普通非 try 顶层 dict 的第二层 ident 按表达式比较，自举统一递归绑定（语义超集，新探针只断言 C 支持行为），`case try` 多 pattern / 非 ok(err) 单 pattern 分支未扩展。`~` 区间字面量现已由自举词法/语法/编译器支持，`case_collection_patterns_v04.im` 在两个前端下跑出同一输出；残留差异是自举编译器对超出 int32 的整数字面量仍只发 `OP_LOADK_INT`（C 改发 `OP_LOADK_I64`），因此超大整数字面量在开区间比较中与 C 不同（区间降级本身与 C 一致）；自举 INIMBC 浮点池现已支持（见上），含默认开边界（±1e308）的程序可经自举 `--emit-inimbc` 落盘；但 C writer 的 double 为 native-endian 而自举 writer 固定写 LE，仅小端主机一致。`line_refs` 门禁已绿（`check_line_refs --report` 在 `af0819b3` 实测 0 断言：unanchored 558、coincidental 240、ambiguous 172、explicit 188）；`record` 的 tag/merge/scope 与 `with` 标签已由本轮补齐（元数据经 `record_get` 观察），record 持久化的 C/自举不对称已修复（嵌套 `vm_exec` 隔离 `record_meta`/`record_names`，矩阵打印 `record-persistence: C={"hp":10} SH={"hp":10} status=matched`，回归 `tools/vm_record_persist.test.py`），`record default store` 仍没有读取者（探针只验语法与后续显式标签均被解析）。
