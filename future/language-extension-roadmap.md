# 语言与编译器扩展路线图（设计草案）

> **设计草案，design only（E1），不代表引擎已实现。**
> 本文汇总 2026-12-29 提出的语言与编译器改进需求、当前已核实的事实、分阶段落点与未决决策。
> 实现状态以 [`docs/STATUS.md`](../docs/STATUS.md) 为准；语言事实以 [`docs/SYNTAX.md`](../docs/SYNTAX.md) 与 [`docs/API.md`](../docs/API.md) 为准。

## 1. 需求范围

1. **标记/标签**：汇总已有与 roadmap 中的标记，区分已实现、仅设计、未实现；统一新标记的语法与诊断。
2. **脱糖/展开进入编译器**：脱糖与展开会**修改源码**，必须作为编译器中的显式阶段，保留源码位置映射（span/source map），默认英文诊断，自动脱糖，并按编译标记决定行为。
3. **编译选项**：优化开关、诊断/输出语言切换、注释标记内容输出开关（默认不输出；英文 `@to do` → `To Do:`，中文 → `待实现：`；`author` 类似）、编译产物平台选择；不得与现有选项冲突。
4. **class 改进**：把 `eidos` 改名为 `class`；取消传统继承；改为交集、并集、差集的复杂组合，并对组合结果给出可检查的语义。
5. **宏机制**：调研主流语言与实验性/前沿语言的宏实现，再决定 Inimerse 的宏模型。
6. **性能目标**：解释运行对标 Python，编译器调优对标 C++ `-O1`/`-O2`；先固化可重复基准，再谈优化承诺。
7. **`let` 与显式遮蔽**：用 `let` 表示变量遮蔽；只有 `let` 能建立新的遮蔽绑定，普通赋值改为写最近可见绑定，不隐式创建新绑定。
8. **安全优先**：研究或开放 `@unsafe` 之前，先保证所有 safe 操作的集合、边界、类型、初始化、空值、生命周期与借用检查确实成立；不安全机制不能用来绕过缺失的 safe 检查。

## 2. 已核实事实与来源（截至本草案）

标记/标签盘点条目来自 `marker-inventory` 子智能体报告；2026-12-29 已在本地做最小抽查复核：运行时探针 `say@console 42`（未启用 `--desugar`）报 `expected 'expression', but got '@'`，证明 `@` 不是当前可用的标记入口；`at` 映射 `TOK_AT`（关键字，不是 `@` 符号）；`record` 标签只识别 `store`/`scope`/`merge` 的字面量键值；AOT 的 `OP_RECORD` 明写 “no record store on this route”；`src/` 中无 `eidos` 字样。其余“仅设计/仅路线图”的条目仍以对应文档的原文为准；本草案不把它们升格为实现承诺。

- **源码位置**：`span-frontend` 已合入，token/expr/stmt/ident 已带 span，并注册 `parser_span_probe` 回归；后续脱糖、宏展开、class 组合等合成节点必须显式设置 span，否则会破坏诊断、行号与源映射。
- **标记现状**：现有实现以关键字形式为主（如 `const`/`final`、`tag`、`record` 标签、`type`、标签跳转等）；通用 `@` 前缀标记机制尚未实现。宏/标记设计文档中的 `@use`、`@ban`、`@allow`、`@bits`、`@bytes`、`@frozen`、`@owned`、`@unfold`、`@mixin`、`@inline` 等均不得视为已实现。
- **脱糖现状**：编译器内的显式脱糖阶段已经接入：`--desugar` 走 `compiler_desugar_stage_apply`（`src/compiler/frontend.c`），改写前保留 `DesugarMap`，再由 `parse_program_mapped` 把 AST 行列映回原源码；字节输出与诊断位置由 `tools/desugar.test.py` 断言（见 `docs/API.md`）。默认仍关闭，不是用户要求的默认自动脱糖语义；普通 `@` 前缀标记仍不经过该阶段。
- **class 现状**：C 侧已有 class 形状前端 P0（`src/parser/parser.c` 的 `parse_class_decl`、`src/compiler/class_shape.c`、`docs/CLASS_PROTOTYPE.md`），支持 `class C = A & B - C | D { ... }` 形状表达式和成员 `class <shape>` 注解；自举 parser 也解析 class 声明。仍没有运行时构造器、实例、分派或动态 class 组合语义；`eidos` 仍只作为旧工具/设计文档名称存在。规则歧义见 §6 与 `docs/CLASS_PROTOTYPE.md`。
- **宏现状**：候选设计见 `future/macro-design.md`，仍无实现；不存在可以宣称为“已定案”的宏语法或展开器。
- **`let`/遮蔽现状**：C 前端与自举 parser/compiler 已实现 `let` 绑定与遮蔽，以及重复、遮蔽、参数重复的负例；`let` 的类型注解仍不支持。细节以 `docs/SYNTAX.md`、`docs/STATUS.md` 与 `vtest/let_*.im` 为准。
- **已有目标/后端选项**（设计新选项前必须复用/兼容，范围以 `src/main.c` 与 `--help` 为准）：
  - `--abi-version`、`--abi-target`（例如 `wasm|wasm32`）、`--aot`、`--incremental`；
  - compile 子命令已有 `--incremental`、`--force`、`--symbols`、`--reproducible`、`--debug-info`；
  - 另有 `--desugar`、`--run-desugar`、`--lint`、`--no-mods`、`--params`、`--time-limit`。
  - 结论：现有 `--abi-target` 是 ABI/后端选择器，**不能**把它当成“Windows/Linux 产物平台”选项，也不应新增与它重叠的同义选项。
- **编译选项现状（本轮）**：诊断语言 `--lang en|zh`、注释标记输出 `--show-markers`（默认关闭）、产物/后端平台 `--abi-target` 已存在；优化级别 `-O0|-O1|-O2`/`--opt=0|1|2`（默认 `0`）已落地为 VM 字节码的局部优化（含整型、有限浮点字面量折叠），仅宿主/解释器字节码路径生效，`--abi-target wasm|wasm32` 在级别大于 0 时明确报错拒绝。它不是原生优化后端，也不改变语言语义；行为与证据见 `docs/API.md` §10.3 与 CTest `compile_opt_regression`。

### 2.1 标记/标签盘点（按当前实现口径）

下表只区分“已实现的关键字机制”和“设计/路线图条目”；**`@` 前缀目前不是词法入口**（`@` 会落到未知 token，`at` 是关键字 `TOK_AT`），只有外层 `--desugar` 的 `say@target` 与外部 `tools/eidos_desugar.py` 能在源码文本里“看到 `@`”。

| 类别 | 名称 | 当前状态 |
| --- | --- | --- |
| 关键字式常量/修饰 | `const`、`final` | 已实现解析/编译（关键字，不是 `@`）；约束覆盖不完整，不能视为静态类型标签 |
| 元数据标签 | `record`/`with` 标签（`store`/`scope`/`merge` 等） | 已实现为解释器元数据；只认部分字符串键值，其他键静默忽略；AOT 路径不保留 record store |
| 运行期标签 | `tag NAME item...`、`tagged`/`tag_count` | 已实现；进程级静态注册表，与类型系统和 `record` 标签是两回事 |
| 类型声明 | `type NAME = <集合>` | 部分实现：运行期全局 + 编译期集合登记，不是通用静态类型系统 |
| 语句标签/跳转 | `Label: {}`、`Label: <语句>`、`to Label` | 已实现；只是控制流标签。`Label: x = 1` 会被解析为声明，块需花括号 |
| 线程修饰 | `endless`/`daemon`/`restart`/`single` | 前三个已实现；`single` 目前只是抑制重复启动 stderr 的存根。线程**命名标签**（U307/U308）仅有需求记录，无实现 |
| 注释类标记 | `@to do`、`@to improve`、`@author`、`@version`、`@profile` | 本切片已实现：`--show-markers`（默认关闭）扫描注释并逐行输出到 stdout；`--lang en\|zh` 只切换标签；标记不进入 AST 或文档元数据 |
| 编译控制标记 | `@inline`、`@noinline`、`@expand` | 零实现；仅有 `@hot`、`@unsafe`、`@asm`、`@mixin`、`@unfold`、`@reflect`、`@runtime_check` 等分散的路由图/设计提案 |
| 类型/形状标签 | `@bits(n)`、`@bytes(n)`、`@frozen`、`@owned` | 仅 v0.6 设计；`@bits` 标签位置在文档内自相矛盾，尚未裁定 |
| 高级设计标记 | `@mixin`、`@unfold`、`@unsafe`、`@asm`/`@asm.phys`、`@reflect`、`@runtime_check`、`@hot`、`@goal` | 设计/路线图条目，`src/` 零实现；宏系统在 v0.6 明确延期；`@unsafe` 按 §9.2 在 safe 操作安全基线完成前不研究/不实现 |
| 未来契约标记 | `@use`、`@ban`、`@allow`、`@requires`、`@ensures`、`@cost`、`@evidence`、`@api`、`@secret` | 仅 future 文档/契约愿景，无词法入口、无实现；`secret` 当前只是 GUI 动词关键字 |

据此的整理建议（待裁定，不作为当前语法）：

- 先保留已实现的 `const`/`final`/`tag`/`record`/`with`/`type` 等关键字，避免在未迁移前制造第二套写法；把真正的注解收口为带注册表的 `@` 标记。
- 清理候选中优先处理：`single` 的空存根、不可达的后置 `with` 写法、文档互相矛盾的位置/拼写；是否删除需另行批准。
- 标签（`Label:`/`to`）与 `tag` 是两个同名不同义的设施，roadmap 中必须分开命名和测试，不能统称为“标签”。
- `@use`/`@ban`/`@allow` 的语义（尤其 `@use` 是“声明后未使用”还是“使用未声明”）仍是未决需求，不能作为已定语法发布；与权限/资源声明结合前应保持设计态。

## 3. 编译器流水线落点

建议的语义顺序（不是当前已实现的承诺）：

1. lex（记录原始 span）
2. parse（构造带 span 的 AST）
3. **expand/desugar**（宏与脱糖；输入 AST/源码，输出 AST，所有合成节点带 `OriginSpan`，必要时保留原节点关系）
4. **class 组合解析与检查**（交集/并集/差集的形状代数、可构造性、冲突诊断）
5. 其余静态检查、IR 生成、后端

约束：

- 展开/脱糖是**改写源码的变换**：必须能输出“变换后的源码”和“原始位置映射”，并保证诊断位置回指原始文件。
- 默认自动脱糖、默认英文诊断、按标记执行；同时保留显式开关以复现原始源码语义（具体开关命名待裁定，见 §6）。
- 任何新的选项、标记或失败诊断都要有最小探针/测试，并在 `docs/SYNTAX.md`、`docs/API.md` 与 `docs/STATUS.md` 留有对应证据。
- 不引入第二套互相竞争的“宏/脱糖/class”实现；本路线图以现有 span 基础设施与独立脱糖工具为起点收敛。

## 4. 分阶段计划（建议）

### P0：定规则与最小可验证骨架

- 冻结标记语法（`@` 前缀的 lexer 规则、未知标记诊断、保留字）与标记注册表位置。
- 冻结 class 组合的运算符优先级、结合性、冲突规则与 12 项歧义（§6）。
- 冻结“源码改写”契约：变换后源码输出、span/位置映射格式、默认与显式开关。
- 冻结 `let` 遮蔽规则（§9.1）与 safe 操作安全基线清单（§9.2）；在安全基线验证前不设计 `@unsafe` 逃逸。
- 只做最小探针与文档更新；不把设计当成实现。

### P1：接入编译器并保持位置

- 建立 expand/desugar 阶段的接口与测试（默认自动脱糖、可关闭、英文诊断）。
- 接入 `--desugar`/`--run-desugar` 的现有能力到统一阶段，补齐源码改写与位置映射输出。
- 落地编译选项骨架：优化、诊断语言、标记内容输出、产物平台；复用已有 `--abi-target`/`--abi-version`，新增选项需与现有选项清单做冲突测试。
- 落地 `class` 关键字解析与组合形状检查的最小版本；不实现继承。

### P2：宏与性能

- 基于 §5 的决策实现最小宏（优先选择带卫生、带 span 的 AST/token-tree 方案，禁止无约束文本替换）。
- 解释运行对标 Python 的可重复基准已落地：`python3 tools/perf_compare.py --runs 5 --write-docs` 在同机同工作负载 `sum(1..2000000)`、同空脚本校准口径下原地更新 Python 与 C++17 `-O1`/`-O2` 对照章节，断言各通道输出一致，并把输入、平台、Python/编译器版本、采样次数、耗时与比值写入 `docs/archive/SELFHOST_BENCHMARK.md`；C++ 参考使用 `volatile` 累加避免闭合式优化，程序内 `steady_clock` 计时 100 次并输出中位数与实测最小/最大值，避开进程启动抖动；表内不据 O1/O2 差异判定优劣，比值按数量级理解。
- 优化开关只改变后端/IR 策略，不改变语言语义；每个优化阶段都要有等价性测试。

## 4.1 版本排期（2027-01-01 更新，人类裁定）

> 本表把**仍处于设计态**的语言/编译器条目排入后续版本；它不把设计条目升格为已实现，具体规则仍以各设计文档的未决决策为准。标准库仍按 `V15` 归 v0.6；宏、元格式与位运算的排期按本表覆盖原 `V15` 的“v0.7 不碰”口径（见 `docs/PLAN_V07.md` §3.1）。

| 版本 | 主题 | 设计态/待实现范围 | 前置条件 |
| --- | --- | --- | --- |
| v0.7（当前开发线） | 收口已开工项 | PR #4 legacy 测试迁移、PR #5 SDL3 Linux GUI、PR #6 Windows UTF-8 CI、dsh-inimerse 插件重写（独立仓库）；不新增设计态功能 | 完成现有工作并在发布点统一升级版本号 |
| v0.7.1 | 语义与运行期最小实现 | class 运行时（构造器/实例/分派）与 §6 的 12 项 class 歧义；`@` 标记注册表与 `@use`/`@ban`/`@allow` 语义；默认自动脱糖、位置映射与选项命名收口；`let` 与安全基线收紧；PLAN_V07 的位运算 V1 函数形式与 V2 Z 任意精度（BigInt） | 先冻结规则并写负向验收；安全基线未完成前不开放 `@unsafe` |
| v0.7.2 | 元编程与汇编 | 宏模型决策 + 最小卫生宏；Inim 汇编 `@asm`/`@asm.phys`、独立 `.iasm` 产物、往返验收与指令选择（V3/V4/V7/V8/V9/V13/V14）；`@unsafe` 命名保证；解释器对标 Python、编译器对标 C++ O1/O2 的验收 | 先裁定宏语法/卫生规则；安全基线通过后才研究 `@unsafe` |
| v0.8 | 类型元格式与集合类型 | 类型=集合的元格式（存储长度/位归属/运算重载）；Z/Q/R 与 int/dec/float 的收窄；定宽 `@bits`/`@bytes`；向量、复数、正则/邮箱等字符串类型；指针核心与安全边界；位运算在定宽类型上的语义 | 依赖 v0.7.1 的规则/安全基线与 v0.7.2 的宏/汇编基础设施；Infiverse/Inim OS 长期条目另循其路线图（Inim OS P0 Scratch 风格桌面原型见 [`docs/streams/inim-os-p0.md`](../docs/streams/inim-os-p0.md)） |

排期原则：

- **先裁定、后实现**：每个版本的前置条件是上一阶段的规则与负向测试，不用“有裁定”冒充“有实现”。
- **语义优先于优化**：宏、class 运行时、类型元格式先定型，再让编译器调优与 iasm 基于稳定语义做优化。
- **不提前改版本号**：v0.7 仍在开发；本表只登记后续版本的拟定范围，发布点仍以 `docs/STATUS.md` 和版本生产点为准。

## 5. 宏机制：调研结论与待选方案

`macro-research` 的调研覆盖了 C/C++ 预处理器与模板、（Rust `macro_rules!`/过程宏）、Racket/Scheme 语法对象、Elixir/Julia/Nim/D 等实现；它们的差异主要在五个轴：

1. **表示**：文本替换 / token tree / 非类型化 AST / 类型化 AST / 独立编译期程序求值；
2. **卫生（hygiene）**：捕获避免、词法作用域、模板变量与绑定；
3. **阶段**：同阶段展开、独立阶段、编译期求值；
4. **语法扩展**：能否引入新语法、能否局部开启；
5. **来源映射**：宏展开节点是否保留调用点与定义点来源。

当前判断（不是已定案）：

- 不把“文本宏”作为默认机制，避免破坏语法树、span 与错误定位；
- 最小实现应从 token-tree/非类型化 AST + 卫生规则 + 显式展开上限起步，最终是否走向类型化 AST/编译期求值需要单独决策；
- 宏与“标记/脱糖”共享 span 与来源映射基础设施，但不应该假设同一个实现；
- 需要先由用户/设计裁决宏的 P0 目标（教学型、元编程型还是高性能代码生成型）。

可讨论的候选提案见 [macro-design.md](macro-design.md)（design only，尚未实现，也未冻结语法）。

## 6. 未决决策（必须先拍板或明确延后）

- `@` 标记的语法、允许字符、未知标记是错误还是警告、是否允许用户自定义标记。
- 注释标记 `@to do`/`@author` 的识别规则、输出到 stdout 还是 stderr、退出码/日志格式、默认关闭的精确选项名：本切片定为 `--show-markers`（默认关闭）与 `--lang en|zh`，输出到 stdout、每个标记一行、不改变退出码、不写入编译产物。
- 脱糖/展开默认开关（“自动”是否可关闭）、变换后源码是否落盘、位置映射格式、错误回溯策略。
- 语言默认英文与 `--lang`（或等价选项）的命名、覆盖范围（诊断/帮助/编译器输出）。
- 产物平台选项命名（不要与 `--abi-target` 混淆）与默认值。
- class 组合：`-` 与 `&`/`|` 的优先级与结合性、`&`/`|` 的字段/方法冲突规则、交集的构造性、`|` 结果字段顺序、默认值与协变、类型别名可构造性等 12 项歧义；以及 A1/A2/A3 形式化假设的裁定。
- class 关键字兼容策略：`eidos` 是否完全移除、同步更新 `tools/eidos_desugar.py` 与文档的时机。
- 宏模型：表示、卫生级别、stage、是否允许语法扩展、与脱糖的分工。
- 性能验收：基线工作负载、机器/平台记录、Python/C++ 对比边界与通过阈值。

## 7. 验收与证据

每个进入交付的阶段都必须：

- 有可重复命令（至少是现有 CTest 或独立探针），失败/通过状态可独立核对；
- 在 `docs/STATUS.md` 写清楚“已实现/仅设计/阻塞”及证据入口；
- 改动源码位置相关逻辑时，运行对应 span 探针、`check_line_refs`、`check_baseline_counts` 与相关 CTest；
- 不用子智能体的文字报告代替构建/测试结果。

## 8. 与其他文档的关系

- [`inim-os-capability-tiers.md`](inim-os-capability-tiers.md)：能力分级与“向上一级借力”，不是语言扩展实现；
- [`infiverse-inim-os-summary.md`](infiverse-inim-os-summary.md)：远景白皮书；其中主机/标记/宏/旧语法糖内容仅作研究输入；
- [`docs/STATUS.md`](../docs/STATUS.md)：唯一实现状态权威；
- [`docs/SYNTAX.md`](../docs/SYNTAX.md)、[`docs/API.md`](../docs/API.md)：当前语法与选项事实；
- [`docs/BOARD.md`](../docs/BOARD.md)：实施时登记可执行卡片，并把设计结论转成验收命令。

## 9. 显式遮蔽（`let`）与安全优先（新增需求）

### 9.1 `let` 变量遮蔽

新增保留字 `let`，专门表示“有意遮蔽外层变量”。旧摘要 `future/infiverse-inim-os-summary.md` §49.1 曾建议 `shadow let`；这里不采用 `shadow` 前缀，`let` 本身即显式遮蔽标记。

- 语法：`let name = expr` 或 `let name: <集合> = expr`；初始化器必填；类型标注可选，给出时按集合检查。
- 语义：在当前词法块创建**新绑定**，遮蔽任何外层同名变量/参数；离开该块后外层绑定恢复。普通 `x = expr` 仍只写入最近可见绑定，**绝不**创建新遮蔽或新绑定。`let` 本身不隐含不可变；不可变仍由 `const`/`final` 或后续规则表达。
- 同一块内同名再次 `let` 报错；确需再次遮蔽时使用嵌套块或新名字。闭包按声明点捕获具体绑定；循环体每轮执行 `let` 时创建新的逐轮绑定。
- 只有 `let` 可以有意遮蔽；参数、模式绑定、循环变量、闭包捕获等隐式同名不得静默遮蔽外层，其诊断/错误口径另行裁定。
- 兼容性与实现：`let` 现已实现为 C 与 selfhost 前端的关键字，并按块做显式遮蔽（C 侧词法/解析/编译器改在 `src/lexer/lexer.c`、`src/parser/parser.c`、`src/compiler/compiler.c` 的 `lower_lets`，自举侧在 `selfhost/parser.im`/`selfhost/compiler.im`）；同块重复、参数同名与类型标注拒绝，`for` 体每轮新作用域、右侧读取外层、`while` 条件读取外层、普通赋值不创建新绑定。回归：`vtest/let_scope_v07.imt`、`vtest/let_duplicate_v07.imt` 与 `selfhost/tests/let_shadow.im`/`selfhost/tests/negative/let_shadow_*.imt`；证据见 `docs/streams/dec-progress.md` 的 let 两条记录。
- 待裁：是否允许遮蔽内建函数/全局绑定、`let` 是否默认要求类型标注、模式绑定是否也允许显式 `let`、以及现有未声明变量求值 `nil`（`docs/SYNTAX.md` §7 D5）是否随安全基线收紧。

### 9.2 安全优先原则

在研究或开放 `@unsafe` 之前，必须先把 safe 操作本身做成“确实安全”：

- 安全基线至少覆盖集合/谓词与收窄、数组/切片边界、空值与可能为 nil 的解引用、类型与成员/运算符解析、初始化、所有权/生命周期/借用，以及溢出/移位/舍入/转换的显式错误策略。
- safe 操作不得以静默错误、静默截断、未声明变量求值 `nil` 或缺失检查作为“正常路径”；这些必须被修复或在安全基线中显式报错。`docs/SYNTAX.md` §7 的 D 系列危险行为是安全基线欠账，不能用 `@unsafe` 绕过。
- 任何安全基线项目都要有负向测试（非法输入必须失败关闭）和可重复命令；没有证据前不宣称“safe 已安全”。
- `@unsafe` 的 V10 命名保证机制（必须点名放弃的保证）只作为未来契约记录；在安全基线验收完成前，不研究、不实现、不开放任何 `@unsafe` 逃逸，也不把 unsafe 作为调试或性能捷径。
- 待裁：安全基线的具体范围、兼容迁移顺序，以及未来允许开放哪些命名保证（borrow/bounds/sets/overflow/init 等）。
