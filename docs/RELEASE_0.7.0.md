# Inimerse 0.7.0

0.7.0 是自 `v0.6.0` 以来的累积发布，重点是把 v0.6 之后合入的语言前端修补、优化器增量、可选 Linux SDL3 GUI 后端、legacy 测试迁移和 CI 修复固化到一个可验证的发布点。本版**不新增设计态功能**：`class` 仍只有前端解析与形状校验，没有运行时对象系统；宏、类型元格式、位操作/iasm/安全指针、class 组合语义等仍保持设计草稿，排期见 [future/language-extension-roadmap.md](../future/language-extension-roadmap.md)。

> 0.7.1 / 0.7.2 / 0.8 的设计排期只是计划，不是本版能力声称；本版冻结的是实际合入并通过门禁的内容。

## 基线

| 项 | 值 |
|---|---|
| 版本 | `0.7.0` |
| 发布点 | `git tag v0.7.0`（本文件与四个版本生产点都在该 tag 指向的提交中） |
| 全量测试 | Linux：`ctest --test-dir build -j$(nproc) --output-on-failure` → **310 / 310 通过**（`100% tests passed, 0 tests failed out of 310`） |
| 引擎代码 | `src/` **127** 个 `.c` + **58** 个 `.h`，合计 **74,416** 行（`.c` 单独 **70,855** 行） |
| 自举编译器 | `selfhost/` **61** 个 `.im`，**6,240** 行 |
| 脚本规模 | 仓库 **415** 个 `.im`（根目录 **133** 个）；`tools/` **248** 个条目 |
| 内建函数注册 | **624** 处 `vm_register_builtin*` 调用（`src/` + `mods/` 去重名 **483** 个） |
| 自举对照 | `python3 tools/selfhost_compare.py --check` → **23 target(s) byte-identical, 23 skipped** |

版本生产点本版统一为四处（`CMakeLists.txt`、`installer.iss` 两处与安装脚本）；相对 `v0.6.0` 的提交数可用 `git rev-list --count 'v0.6.0^{commit}'..'v0.7.0^{commit}'` 复现。

## 语言、前端与自举

- **自举语句与修饰符对齐**：`selfhost/parser.im` 与 `selfhost/compiler.im` 把 `forever { body }` 降级为 `while true`；`thread`/`task`/`main` 修饰符与 C 前端一样接受任意顺序和重复（共用 `skip_modifiers` 逻辑）。新增 `selfhost/tests/forever.im`、线程修饰符 fixture，并重新启用原先被 GUI 启发式跳过的 `forever` 对照。
- **class 前端形状校验**：C 与自举前端按同一规则拒绝继承/mixin、非法 shape 组合、重复字段/方法、可构造性错误等；`selfhost` 新增 class 形状测试与 fixtures。仍不产生运行时对象布局、字段访问或方法派发。
- **自举 class 形状证据与 let 语料**：`selfhost_compare` 与自举定点哈希继续覆盖 `let`、class shape、`forever`、线程修饰符等 fixture；相关实现细节见 [docs/streams/dec-progress.md](streams/dec-progress.md)。
- **CLI**：`--help` 补全文档化的 `run`/`compile` 选项并列出 `bytecode` 子命令；行为与选项表见 [docs/API.md](API.md)。

## 优化器

`-O1` 在既有整数/布尔/有限浮点/字符串操作折叠之外，新增可判定的**负数字面量字符串索引**折叠（`"abcd"[-1]`；越界仍保留 `OP_INDEX_GET`）。`-O2` 继续保留跳转穿透/死代码删除；只改 VM 字节码，不改语言语义，wasm 目标仍拒绝 `-O1/-O2`。规则与测试见 [docs/API.md](API.md) 与 `tools/compile_opt.test.py`。

## Linux SDL3 可选 GUI 后端

- 新增 `INIMERSE_GUI_SDL3`（默认 `OFF`）CMake 选项；开启且引擎开启、平台非 Windows 时，使用 SDL3 + SDL3_ttf + SDL3_image 编译可选 GUI 模块。默认构建、Win32 GDI 实现、CTest 注册数均不变。
- 该模块提供 **72 个内建**：窗口/事件/退出/等待、2D 图元、CJK 文本、图像、画布/VRAM、精灵/stage、`im2d_*`、`noise2d`、输入、`gui_broadcast`/`gui_wait_broadcast`/`gui_bind`；并支持无头运行时（`SDL_VIDEODRIVER=dummy`/`offscreen`、`INIMERSE_GUI_AUTOCLOSE_MS`）。
- 这是垂直切片，不是 Win32 `gui_mod` 全量移植：音频/播放声音、全部编辑器控件/菜单等未迁移，也未接 Vulkan。验证方式：`SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse`。详见 [docs/streams/gui-sdl3.md](streams/gui-sdl3.md)。

## 工具、测试与 CI

- 15 个早期 Infiverse 0.2.0 的根目录测试迁移到 [examples/legacy/](../examples/legacy/README.md)（`git mv`），不加入 CTest；迁移时修复已不存在的内建/语法，并把真实边界写进 README：POSIX `server_mod_posix.c` 的 `server_join`/`server_status` 检查 `room+1` 而子进程 bridge 监听 `room+10`、`server_stop` 只杀 `/bin/sh` 包装壳；`restart` 在 `stop` 后立即重建会间歇性段错误；带超时的 `recv` 不会被 `send` 提前唤醒。`test_room.im` 在 POSIX 显式 SKIP（Windows 分支保留但本机未执行）。
- `dsh-inimerse` 插件升级到 v0.2.0（`inim_compile`、`inim_frontend_probe`、真实 `inim_verse` 协议、196/196 实际检查）；源码在 [tools/dsh-inimerse/](../tools/dsh-inimerse/)；当前 DSH profile 仍指向原路径，需手动切换并重启后才生效。
- CI：构建作业获取完整历史以支持 `check_obs_ledger`；Linux 构建使用 ubuntu-26.04 安装 xlang 工具链依赖；Java bridge 回归接受任何 OpenJDK 17.x。Windows CI 的 UTF-8 输出、frontend span 临时文件、Git Bash/Python 解析修复仍在 PR #6（尚未合入本版）；Windows 上仍有与本版无关的既存测试失败，不能据此声称 Windows 全量通过。

## 文档与设计排期

- 新增宏机制设计草案 [future/macro-design.md](../future/macro-design.md)（已按当前词法核对候选语法边界）与类型元格式/集合类型设计 [future/type-metaformat-design.md](../future/type-metaformat-design.md)；两者均**未实现**。
- [future/language-extension-roadmap.md](../future/language-extension-roadmap.md) 与 [docs/STATUS.md](STATUS.md) 新增版本排期：设计态功能按 v0.7.1 / v0.7.2 / v0.8 分层（不进入本版实现）；`docs/PLAN_V07.md` 同步该排期。
- 教程 [website/tutorial-full/index.html](../website/tutorial-full/index.html) 更新为 0.7.0：新增 §1.10 0.7 变更、Linux SDL3 可选 GUI 说明、负索引优化更新、内建名清单 474→483；本地发布同时替换桌面旧版副本。
- 发布门禁与基线计数继续由文档门禁维护；本版发布点更新版本号、发布说明、README 与教程。

## 诚实边界

- **`class` 仍无运行时**：只有解析/形状校验，没有对象布局、组合、字段访问或方法派发；`class` 声明不产生字节码。
- **宏与类型元格式是设计**：`future/` 文档不含可执行宏/元格式实现；位操作任意精度、iasm、安全指针、Infiverse 2D/Inim OS 等仍在设计/排期。
- **Linux SDL3 GUI 是可选垂直切片**：默认 OFF；不含音频/全部控件/菜单，不替代 Win32 GUI，也不构成跨平台 GUI 完整性。
- **Windows 验证有限**：本机无 Windows 构建/安装工具链；Windows 二进制与安装包仍需 Windows 主机生成并验证；CI 失败不代表已修复全部 Windows 兼容问题。
- **legacy 测试不伪装通过**：POSIX `test_room` 跳过、`restart`/`recv` 超时缺陷已记录，不计入 CTest 通过数。
- **性能目标未达成**：本版不把解释器/AOT/Wasm 基准表述为已达到 Python 或 C++ `-O1/-O2` 对标目标。

## 资产

| 平台 | 资产 |
|---|---|
| Linux x86_64 | `inimerse-0.7.0-Linux-x86_64.tar.gz`、`inimerse-0.7.0-Linux-x86_64.zip`、`inimerse-0.7.0-Linux-x86_64.deb`、`SHA256SUMS` |
| Windows | 待 Windows 主机构建的 `inimerse-0.7.0-Windows-x86_64.zip` 与 `InfiverseSetup-0.7.0.exe`（本机未生成，不列入已验证发布资产） |

`SHA256SUMS` 中为裸文件名，下载目录中可直接用 `sha256sum -c` 校验。
