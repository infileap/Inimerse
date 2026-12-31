# Inimerse 0.6.0

0.6.0 是自 `v0.5.2` 以来的累积发布：语言前端、编译器优化与脱糖阶段、自举工具链和 Wasm/MIR 子集都完成了多轮增量；发布冻结时不再追加新功能（`let`、`class` 解析、脱糖选项、优化器级别等均已在发布前合入并由门禁验证）。

> 本版冻结的是已合入的 0.6 功能集，不把设计草案算作实现。尚未实现的 `class` 运行时组合语义、宏、类型元格式、iasm 与隐式指针等仍保持设计状态。

## 基线

| 项 | 值 |
|---|---|
| 版本 | `0.6.0`（`CMakeLists.txt`） |
| 发布点 | `git tag v0.6.0`（本文件与四个版本生产点都在该 tag 指向的提交中；见下） |
| 全量测试 | Linux：`ctest --test-dir build -j$(nproc) --output-on-failure` → **309 / 309 通过**（`100% tests passed, 0 tests failed out of 309`；运行时长以发布验证日志为准） |
| 引擎代码 | `src/` **125** 个 `.c` + **57** 个 `.h`，合计 **72,144** 行（`.c` 单独 **68,660** 行） |
| 自举编译器 | `selfhost/` **58** 个 `.im`，**5,868** 行 |
| 脚本规模 | 仓库 **412** 个 `.im`（根目录 **148** 个）；`tools/` **246** 个条目 |
| 内建函数注册 | **623** 处 `vm_register_builtin*` 调用 |
| 自举对照 | `python3 tools/selfhost_compare.py --check` → **20 target(s) byte-identical, 23 skipped** |

相对 `v0.5.2` 的提交数与引擎规模均可在本发布点用 `git rev-list --count 'v0.5.2^{commit}'..'v0.6.0^{commit}'` 与 `git diff --stat 'v0.5.2^{commit}'..'v0.6.0^{commit}'` 复现；本文件不把会随提交变动的计数写成基线字面量。版本生产点本版已统一为 `0.6.0`：`CMakeLists.txt`、`installer.iss`、`installer.iss`、`build_installer.ps1`。

## 语言与编译器

- **`let` 词法绑定与块级遮蔽**：C 前端与自举前端均支持块级词法作用域；同一块重复声明或与参数同名报错；普通赋值仍写入最近的词法绑定。实现不新增值表示或 VM 指令，在前端做名字解析与 alpha-renaming；`let name: T = expr` 类型标注暂不支持。详见 [docs/streams/let-shadowing.md](streams/let-shadowing.md)。
- **`class` 声明解析（P0 前端）**：C 与自举前端都能解析 `class` 的 shape 表达式（`&`/`-`/`|`）、字段/方法/参数/返回类型与零参数 `init`，并拒绝继承/mixin；`class` 目前只被解析并作为声明保留，**没有运行时对象布局、组合语义或继承实现**，12 项语义裁定仍未完成（见 [docs/CLASS_PROTOTYPE.md](CLASS_PROTOTYPE.md)）。
- **脱糖进入编译器前端**：`compiler_frontend_load` 在启用时先执行文本级脱糖，再通过 `parse_program_mapped` 将 AST 的 `line/col` 映射回原源码；新增子命令显式选项 `compile --desugar`、`buildc --desugar` 与既有 `--run-desugar`/`--desugar` 路径一致。支持 6 类改写；`--desugar` 默认关闭，`@` 并未成为核心 `@` 语法，`eidos` 仍由外部工具处理。详见 [docs/API.md](API.md) §3.2。
- **标记/注释输出选项**：`--show-markers` 扫描注释标记并输出，`--lang` 标记语言标签；二者是诊断输出，不是宏或代码执行。
- **字节码优化级别**：`compile`/`buildc` 支持 `-O0`、`-O1`、`-O2`（及 `--opt=0|1|2`）。`-O1` 折叠紧邻字面量运算（整数、布尔、有限浮点、字符串比较/拼接/索引、空值检查、分支暴露后的逻辑对等），`-O2` 另有跳转穿透与死代码删除；只改 VM 字节码，不改语言语义，`--abi-target wasm|wasm32` 时 `-O1/-O2` 以退出码 2 拒绝。规则与边界以 [docs/API.md](API.md) 和 `tools/compile_opt.test.py` 为准。
- **源码跨度**：词法 token 与 AST 节点携带 SourceSpan，为脱糖位置映射与诊断定位提供基础。

## 自举工具链与去 C 化

- 自举 lexer/parser/compiler 补齐了近期发现的 C/自举差异：科学计数法、十六进制整数、前导点浮点、单引号字符串、`\xNN` 转义、f-string 插值、非 ASCII 标识符、预置全局槽位、`let` 遮蔽、`class` 声明解析，以及负零/`say` 浮点格式和大整数装载。
- 纯逻辑内建持续迁入自举求值器（如 `chr` 经新增宿主原语 `byte_char` 迁移；此前多批 `push`/`type`/`remove`/`fmt_int`/标签等），并用 `tools/dec_paired_probe.py` 与自举等价性/differential 探针对拍。
- 自举固定点与对照回归在发布前复跑（`tools/dec_selfcompile_probe.py`、`selfhost_selfcompile_fixedpoint`、`selfhost_inimbc_outlet_fixedpoint`）；`selfhost_compare.py` 20 个目标逐字节一致。自举在 `let` 重复绑定等诊断上沿用解析器“报错后继续”的约定，C 前端以非零退出；这是已知边界，详见 `docs/streams/let-shadowing.md`。
- 去 C 化仍未完成：部分平台/IO/数值原语、GUI/事件等仍由 C 侧提供，`selfhost/eval.im` 仍通过宿主内建调用这些能力。

## Wasm / MIR

`src/compilation/wasm_backend.c` 的 MIR 路径继续扩展可下降指令，当前已覆盖空 `[]`/`{}`、`OP_IN`、根线程 `OP_YIELD`、仅常量 0 的 `OP_WAIT`、`OP_DECLARE`（非零上限拒绝）、`OP_MIN`/`OP_MAX`，以及此前合入的算术/比较/逻辑、字符串比较与拼接、静态字符串索引、`OP_LOADK_STRING`、`OP_RETURN`、全局读写等子集。**不是完整语言**：可变容器操作、线程操作、函数值/闭包、lock/record/try/throw 等仍未覆盖；动态栈/容器与内存模型受限。Wasm 目标的优化级别大于 0 被拒绝。

## 运行时与修复

- 修复了记录表在嵌套 `vm_exec` 间的隔离、记录标签/`with` 标签传播等自举与 C 路径不一致；扩充了自举 INIMBC 的浮点池读写。
- 自举求值器修正了负零、`say` 浮点六位格式、`to_str` 与 C `value_to_string` 的对齐；C 编译器在 `let` 降级、`class` 跳过、脱糖映射上保持字节码/诊断位置一致。
- 修复自动化覆盖中的长尾回归（包括 MIR/自举对照 census 对新 `let` 负例的分类）。

## 工具、基准与文档

- `tools/selfhost_bench.py` 与基准页现在同时记录解释器/AOT/Wasm 与 Python、C++ `-O1/-O2` 参考通道；基准只作为参考，不宣称 `≥2x` 性能目标已达成（见 [docs/archive/SELFHOST_BENCHMARK.md](archive/SELFHOST_BENCHMARK.md)）。
- 文档门禁继续扩展并对齐：基线计数、引用/观察标记、发布 tag、文档路径/链接/标题/引用读取等；本轮发布同时更新了版本与基线读数。
- 完整教程 [website/tutorial-full/index.html](../website/tutorial-full/index.html) 已更新为 0.6.0：补充 `let` 块级遮蔽、`class` 前端、脱糖/优化/标记选项，并刷新版本与 CLI 说明；本地发布同时替换桌面旧版副本。
- 设计文档（**未实现，不代表发布能力**）：类型集合/元格式（[future/type-metaformat-design.md](../future/type-metaformat-design.md)）、位操作与安全指针、iasm、class 组合语义、宏调研、Infiverse 2D/L2.5 与 Inim OS 能力分级等，见 `future/` 与 `docs/streams/`。

## 平台与资产

- **Linux x86_64**：完整引擎与验证构建；本机生成 `inimerse-0.6.0-Linux-x86_64.tar.gz`、`.zip`、`.deb` 与 `SHA256SUMS`，并用 `tools/release_verify.py` 检查归档布局、WASM 探针、Debian `python3` 依赖与校验和。
- **Windows**：0.6.0 的 Windows 二进制、Windows zip 与 Inno Setup 安装包需要在 Windows 主机上使用对应工具链构建；本 Linux 发布主机只完成版本生产点同步（`installer.iss` 与 `build_installer.ps1`），不把未在 Windows 上编译/验证的产物列为已验证资产。

## 诚实边界

- **`class` 是解析能力，不是对象系统**：没有运行时布局、组合、字段访问或方法派发；`class` 声明目前不产生字节码。
- **`let` 不新增运行时作用域**：名字经 alpha-renaming 后用全局槽隔离；自举重复绑定诊断的退出行为与 C 不完全相同；类型标注被明确拒绝而非忽略。
- **脱糖是可选前端阶段**：默认关闭；只覆盖现有 6 类改写；外部 `eidos` 不在编译器内阶段；`say@target` 等仍需显式开启。
- **`-O0/-O1/-O2` 不是 JIT 或原生优化**：只做 VM 字节码 peephole/常量折叠与简单控制流整理；wasm 目标拒绝优化级别。
- **Wasm/MIR 仍是不完整子集**：未覆盖的指令会拒绝或走原路径，不能视为完整 Wasm 后端。
- **设计与已实现分离**：类型元格式/集合类型、位操作语言级语义、安全指针/iasm、宏、class 组合语义、Infiverse 2D 等仍是设计稿；详见 `future/`。
- **Windows 资产**：本机无 Windows 构建/安装工具链，未在 Windows 上验证 0.6.0 二进制与安装包。
- **性能**：当前基准不满足 2x 解释性能目标；不因发布而改变该结论。

## 资产

| 平台 | 资产 |
|---|---|
| Linux x86_64 | `inimerse-0.6.0-Linux-x86_64.tar.gz`、`inimerse-0.6.0-Linux-x86_64.zip`、`inimerse-0.6.0-Linux-x86_64.deb`、`SHA256SUMS` |
| Windows | 待 Windows 主机构建的 `inimerse-0.6.0-Windows-x86_64.zip` 与 `InfiverseSetup-0.6.0.exe`（本机未生成，不列入已验证发布资产） |

`SHA256SUMS` 中为裸文件名，下载目录中可直接用 `sha256sum -c` 校验。
