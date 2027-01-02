# Inim OS 架构与 UI 交接简报

> 状态：2027-01-02。本文面向 UI 设计方，说明 **Inim OS 现在是什么、能做什么、界面如何被驱动、哪些只是设计态**。实现基线是 `examples/inim_os/desktop.im` 的 P1/P1.5 原型；能力分层与 V0–V3 规则见 `future/inim-os-capability-tiers.md`；原型细节与验证记录见 `docs/streams/inim-os-p0.md`。
>
> 一句话：**Inim OS 是运行在 Inimerse 之上的桌面壳与应用模型；当前 P1 是一个纯 `.im` 的 Scratch 风格可运行原型，不是原生窗口管理器，也不是完整 VFS/进程 OS。**

## 1. 分层与边界

```
┌──────────────────────────────────────────────────────────┐
│ Inim OS 桌面壳 / 应用（.im）                              │
│ desktop.im：桌面、图标、窗口、Start 菜单、任务栏           │
│ Files / Notes / About                                     │
└───────────────┬──────────────────────────────────────────┘
                │ 只用 Inim 语言 + GUI 内建
┌───────────────▼──────────────────────────────────────────┐
│ Inimerse 运行时（VM + 平台内建）                           │
│ window / gui_rect / gui_text / clicked / click_x / key    │
│ list_dir / read_file / write_file / env / timer / wait    │
└───────────────┬──────────────────────────────────────────┘
                │ 后端适配
┌───────────────▼──────────────────────────────────────────┐
│ GUI 后端：Windows Win32 (gui_mod.c)                       │
│          Linux SDL3 (gui_sdl_mod.c，可选构建)              │
└───────────────┬──────────────────────────────────────────┘
                │
        宿主操作系统（Windows / Linux）
```

三个轴必须分开描述（详见能力分层文档）：

1. **容器轴**：`VerseGroup / Layer / Block / Cell`——世界法则、内容、资源与生命周期。
2. **能力轴**：`V0–V3`——一个实例能获得多少功能、向谁借力（V0 原生 Inim OS，V1 宿主内嵌，V2 子实例，V3 叶子 Verse/VM/应用）。
3. **执行/隔离轴**：同进程 VM、独立进程、WASM、原生后端——描述隔离强度。

**当前 P1 的定位**：是 V0 宿主上的桌面壳原型，但只实现了“桌面壳的脚本层”，尚未实现 V0 所需的进程/设备/完整 VFS/窗口管理/能力 broker。

## 2. 当前可运行功能（P1.5）

| 模块 | 现在能做什么 | 真实性 |
| --- | --- | --- |
| 桌面 | 10 条渐变壁纸色带、顶部状态栏、任务栏、Start 菜单 | 纯 `.im` 绘制 |
| 桌面图标 | Files / Notes / About，三个图标可点击；窗口打开时点击另一图标可切换应用 | 真实点击路由 |
| 窗口 | 单个应用窗口；标题栏、关闭按钮；拖动标题栏移动，带边界钳制 | 脚本自绘，不是原生 WM |
| Files | 每帧对脚本目录调用 `list_dir(".")`，显示条目数和最多 5 个名字 | 真实只读目录访问，不是完整 VFS |
| Notes | `textbox.im` 键盘输入；Enter 通过 `write_file` 保存，启动时 `read_file` 加载 | 真实单文件持久化 |
| About | 说明当前原型边界 | 静态说明（其中 “no writes” 文案相对 P1.5 已过时，设计改造时应修正） |
| 输入 | 点击：每帧消费一个 click；拖拽：鼠标按下/移动/释放；Notes：键盘状态 | 真实输入内建驱动 |
| 退出 | 关闭窗口、ESC、或 `INIMERSE_OS_P0_SECONDS` 定时退出 | 真实 GUI 生命周期 |

**不是现在的能力**：原生桌面壳、应用进程管理、多窗口 z-order、输入法/剪贴板、完整 VFS 写入、崩溃恢复、窗口 resize/DPI 自适应、能力 broker 与 V0–V3 运行时、资产管线。

## 3. 运行方式与绘制模型

- 启动：`inimerse run examples/inim_os/desktop.im`。
- 画布：`window(800, 520, "Inim OS P1 - Scratch-style Desktop")`，坐标 **800×520 逻辑像素**，左上角为原点；当前无 DPI/缩放/letterbox 适配，窗口就是该尺寸。
- 帧循环：`forever { 读输入 → 改状态 → gui_clear_shapes()/gui_clear_text() → 全量重画 → wait 0.016 }`。
- 输入模型：
  - `clicked() != 0` 时取 `click_x()/click_y()`，**每帧只消费一次点击**。
  - `mouse_down()/mouse_x()/mouse_y()` 驱动标题栏拖动。
  - Notes 打开时用 `key("shift") / key("backspace") / key(c)` 组装 `CHAR_KEYS`，喂给 `textbox_update(keys)`；Enter 触发保存。
- 窗口显示逻辑：窗口始终只有一个可见（`open_app` 是 0/1/2/3 的单选状态），没有多窗口堆叠；窗口坐标 `wx, wy` 由拖动改变。

## 4. 当前界面几何与点击热区

以下坐标是 **P1 原型的真实命中区域**；改版必须同步更新 `desktop.im` 的 hit-test 和 `tools/gui_sdl3_smoke.py` 的 selftest 坐标。

| 区域 | 矩形/坐标（px） | 说明 |
| --- | --- | --- |
| 顶部状态栏 | `(0, 0, 800, 34)` | 左侧 `Inim OS P1`，打开应用时显示应用名 |
| 桌面图标（整块点击区） | `x 30..98`；Files `y 94..158`，Notes `y 196..260`，About `y 298..362` | 图标本体 66×64，在 `x=30`；标签在下方 |
| 窗口默认位置 | `wx=230, wy=76, ww=530, wh=356` | 窗口标题栏 32px；内容区到 `wy+wh-32` |
| 窗口关闭按钮 | `x wx+ww-32 .. wx+ww-8`；`y wy+7 .. wy+29`（绘制为 22×20） | 命中区比绘制区略宽 |
| 标题栏拖动 | 整条 `wx..wx+ww`，`y wy..wy+32` | 拖动时记录 `drag_dx/drag_dy` |
| 窗口钳制 | `wx 170..555`，`wy 40..410` | 防出屏；这些值需随画布/窗口尺寸调整 |
| 任务栏 | `(0, 470, 800, 50)` | 背景；Start 按钮 `(8, 476, 90, 36)`；任务项在 `x=110/204/298, 476, 90×36`；右侧 uptime 文本 `x=680, y=483` |
| Start 菜单 | `(8, 342, 190, 124)` | 标题 `Applications`；菜单项命中：Files `y 358..392`，Notes `y 396..430`，About `y 434..460`，`x 8..198` |
| Files 窗口内容 | `wx+16` 起点；条目行 `wy+82 + i*24`，最多 5 行 | 顶部计数文本 `y=wy+46`；底部说明 `y=wy+232` |
| Notes 窗口内容 | `wx+16` 起点；输入行 `y=wy+96`；文件路径 `y=wy+140`；已保存标记 `y=wy+164` | 显示 `> ` + `note_text`；Enter 后写文件 |
| About 窗口内容 | `wx+16` 起点；标题 `y=wy+48`，正文 `y=wy+88/120/152/184`，底部提示 `y=wy+222` | 当前为静态说明 |

**事件路由顺序**（`os_handle_click` 中）：Start 菜单（若打开）→ 窗口关闭/标题栏拖动（若窗口打开）→ 桌面图标（菜单关闭时）→ 任务栏 Start。UI 设计中若增加浮层（菜单、弹窗、通知），要明确它们与窗口/图标的 z-order 与命中优先级。

## 5. 状态模型

| 状态 | 含义 | 来源/去向 |
| --- | --- | --- |
| `open_app` | 0 桌面，1 Files，2 Notes，3 About | 图标/菜单/任务栏点击；关闭按钮清零 |
| `wx, wy, ww, wh` | 窗口位置和尺寸 | 默认 230/76/530/356；拖动改 wx/wy；边界钳制 |
| `menu_open` | Start 菜单是否展开 | Start 按钮或菜单项点击 |
| `dragging, drag_dx, drag_dy` | 拖拽状态与抓取偏移 | 标题栏按下开始，释放结束 |
| `note_text` | Notes 当前文本 | `textbox_update` 结果；初始 `read_file(notes_path)` |
| `note_saved` | 最近一次 Enter 保存结果 | `write_file` 返回值 |
| `notes_path` | Notes 文件路径 | 默认 `inim_os_notes.txt`，可由 `INIMERSE_OS_NOTES` 覆盖 |
| `stop_after` | 自动退出秒数 | `INIMERSE_OS_P0_SECONDS`，用于无头 smoke |

**状态到界面的映射**：顶部栏/任务栏高亮/Start 菜单/窗口内容都直接由上述变量决定，**没有独立的数据模型或组件树**；每帧全量重画。

## 6. 数据流

- **Files**：`list_dir(".")` → `split(..., "\n")` → 显示 `len` 和前 5 个名字。目录是进程当前目录（脚本运行目录），只读，无排序/过滤，错误时为空串。
- **Notes**：键盘状态 → `textbox_update(keys)`（来自 `examples/scripts/textbox.im`）→ `note_text`；Enter 时把**上一次文本** `prev_note` 写入磁盘（因此 UI 上“saved”标记表示本次 Enter 前的文本已落盘）。
- **环境变量**：`INIMERSE_OS_NOTES` 覆盖笔记文件；`INIMERSE_OS_P0_SECONDS` 自动退出；`INIMERSE_OS_P1_SELFTEST=1` 打开自测输出。
- **文件 API**：`read_file(path)` / `write_file(path, text)` 是运行时内建；不是事务型 VFS，没有目录创建/权限抽象。

## 7. 视觉现状与目标

**当前视觉**（P1）是功能优先的 GDI 平涂：

- 800×520；10 条深蓝色带；顶部栏 `0x111827`；任务栏 `0x0F172A`；窗口标题栏 `0x2563EB`；窗口内容 `0xF8FAFC`；红色关闭按钮 `0xDC2626`。
- 字体大小：标题 42/18/30/24/20/18/16 等；颜色为蓝/白/灰系；无圆角、无阴影层次、无渐变卡片、无逐层透明。
- 桌面图标是 66×64 纯色块 + 字母，不是矢量图标。

**目标视觉基准**（用户提供，见 `D:\Inimerse Overview\plugin-test\os-ui.html` / WSL `/mnt/d/Inimerse Overview/plugin-test/os-ui.html`）：

- 深空蓝径向+线性渐变背景；36px 玻璃顶栏 + blur；左侧 46×46 圆角 12px 渐变图标；中央品牌标题 52px/字重 300；520×330 圆角 14px 窗口带柔和阴影和渐变标题栏；底部 52px 任务栏、渐变 Start、标签与时钟；700px 响应式；内容文案 “INIM OS · P1 / WORKSPACE 01 / 1280 × 800 / LOCAL”。
- **设计承诺边界**：目标稿里的模糊、渐变、阴影、圆角、字重、字距等，在当前引擎中并非全部可用。当前正在为 GUI 增加跨后端扩展图元（ARGB 圆角填充/描边、渐变、柔化阴影、圆形、带字号/字重/对齐的文本）；在它落地并通过 Windows + Linux SDL3 smoke 之前，设计稿应区分“**可用平面/色块/文本**”与“**拟新增效果**”。不要把目标稿当成已经可运行的 UI。

## 8. P2 演进与 UI 设计需要配合的接口

当前实现是单文件、内联组件、脚本自行画所有东西。后续方向：

1. **抽组件与事件循环库**：图标、窗口、菜单、按钮、文本框、桌面壳从 `desktop.im` 抽成可复用 `.im`；统一事件分发与焦点/模态规则。
2. **VFS 与文件管理**：接入引擎完整 VFS 与 `inim` 的 files/open，替代当前只读 `list_dir(".")`；Notes 持久化升级为 VFS 路径。
3. **原生窗口管理/桌面壳/启动器**：多窗口、z-order、焦点、最小化/最大化、窗口 resize、DPI、输入法/剪贴板；这些是 P2+，不是当前 P1。
4. **能力分层落地**：V0–V3、能力声明/默认拒绝/撤销/配额/审计由引擎和 OS 实现；UI 需要能显示“能力不可用/被拒绝/降级”的状态，而不是静默隐藏。
5. **应用模型**：从 `open_app` 单选状态走向应用包、进程/隔离、启动器；UI 的窗口/任务栏/通知要能对应应用身份与生命周期。
6. **性能/交互基线**：当前 `wait 0.016` 约 60 FPS；需要把点击→状态→重画→下一帧输入延迟、拖动帧率、列表大目录等纳入 UI/引擎验收。

## 9. 测试与设计验收约定

- 无头 smoke：`SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse`；`inim_os_p1 (dummy)` 用例设置 `INIMERSE_OS_P1_SELFTEST=1`，检查 `READY/FEATURES/VFS/PERSIST/NOTES_A/SHIFT/BACKSPACE/ENTER/CLICK/DRAG/EXIT`。
- 当前 `CLICK` 期望：`files=1 switch=2 close=0 menu=1 menufile=1 notes=2`；`DRAG` 期望：`x=250 y=90 clampx=555 clampy=410 released=0`。
- 自测用**合成坐标**直接调用 `os_handle_click/os_handle_drag`，不注入真实鼠标事件；Windows 实机 UI 还需截图/人工点击验收。
- 布局一旦改变（例如改到 1280×800 或换窗口位置），必须同步更新 `desktop.im` 的 hit-test、自测输出与 `tools/gui_sdl3_smoke.py` 的期望值；否则会出现“测试仍绿但界面点不到”的假通过。

## 10. 给 UI 设计方的交付建议

请按以下产物交付，我们可逐一映射到可运行的 `desktop.im`：

1. **屏幕/状态清单**：桌面（无窗口/Files/Notes/About）、Start 菜单展开、Notes 编辑/已保存、空目录/大目录、窄屏或最小窗口状态。
2. **每个组件的规格**：尺寸、圆角、填充/描边/渐变/阴影 token、字体（字号/字重/行高/对齐）、间距、图标资产与 1x/2x 规格。
3. **交互说明**：悬停/按下/焦点/禁用、点击热区、拖动阈值与边界、关闭按钮行为、菜单 z-order、键盘焦点与 Enter 保存反馈。
4. **1280×800 设计稿**：以 `os-ui.html` 为目标，但把当前可用/拟新增图元分开标注；默认逻辑画布、窗口默认位置、任务栏高度等给出明确数值。
5. **验收截图**：Windows Win32 与 Linux SDL3 各一组，与设计稿对照；无头 smoke 若坐标变化需给出新期望值。

## 11. 关键文件

- 原型与交互：`examples/inim_os/desktop.im`
- 原型说明与验证：`docs/streams/inim-os-p0.md`
- 视觉基准：`/mnt/d/Inimerse Overview/plugin-test/os-ui.html`
- 能力分层：`future/inim-os-capability-tiers.md`
- GUI smoke：`tools/gui_sdl3_smoke.py`
- GUI 内建（Windows）：`src/mod/gui_mod.c`
- GUI 内建（SDL3）：`src/gui/gui_sdl_mod.c`、`src/gui/gui_sdl.c`
- 文本框组件：`examples/scripts/textbox.im`
