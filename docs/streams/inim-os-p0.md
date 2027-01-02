# 流简报：`inim-os-p0`（Inim OS P0 Scratch 风格桌面原型）

- **阶段**：设计态目标的首个可运行 GUI 原型及其 P1/P1.5 增量；不是原生窗口管理器，也不实现完整 VFS/能力 broker。
- **用户目标**：Inim OS 最初阶段能运行像 Scratch 自制伪操作系统一样的 UI；先让现有 GUI 全通路模拟 Scratch，再逐步原生化。
- **交付**：`examples/inim_os/desktop.im`（P0→P1.5），以及 `tools/gui_sdl3_smoke.py` 的 `inim_os_p1` 无头冒烟。
- **运行环境**：Windows Win32 GUI 或 Linux 可选 SDL3 GUI（`INIMERSE_GUI_SDL3=ON`），默认 OFF 构建不受影响。

## 原型内容

- 800×520 桌面：10 条渐变色带、顶部状态栏、任务栏、Start 菜单。
- 三个桌面图标：`Files`（对脚本所在目录做只读 `list_dir(".")` 视图）、`Notes`（接入 `examples/scripts/textbox.im` 的键盘输入，Enter 经 `write_file` 落盘）、`About`（真实边界说明）。
- 窗口：标题栏、关闭按钮、内容面板；可打开/关闭，拖动标题栏移动窗口（带边界钳制）。
- 输入：`clicked()`/`click_x()`/`click_y()` 路由图标、Start 菜单、任务栏与关闭按钮；`mouse_down()`/`mouse_x()`/`mouse_y()` 拖拽；`wait 0.016` 约 60 FPS 并泵送 GUI 事件。
- P1：Files 窗口每帧调用 `list_dir(".")` 并显示条目数与最多 5 个名字（读取真实目录，不写盘）；Notes 窗口通过 `CHAR_KEYS`/`key()` 喂给 textbox，保存于脚本内存 `note_text`。P1.5：Notes 在 Enter 时通过 `write_file` 保存（`INIMERSE_OS_NOTES` 可覆盖路径，默认 `inim_os_notes.txt`），启动时用 `read_file` 加载；组件仍内联在单个 `.im` 中（尚未抽成库）。
- 平台边界：POSIX 的 `env` 注册在 `src/runtime/runtime_posix.c`；Windows 的 `src/runtime/runtime.c` 现已注册同名 `env` 内建（与 `posix_env` 同语义），以修复旧 Windows 清单 P0-1 的 `unknown builtin function 'env'`。Windows 的 `src/runtime/runtime.c` 现已注册同名 `list_dir` 内建（与 `src/runtime/runtime_posix.c` 的 `posix_list_dir` 同为 `builtin_list_dir` 语义，复用可移植 `src/platform/dir.c`）：换行分隔、无结尾换行，打开失败返回空串，跳过 `.`/`..`，不滤隐藏项，不排序（顺序由 `readdir` 或 `FindFirstFileA` 决定），名字按字节拷贝（Windows 为 `FindFirstFileA` 的 ANSI 代码页），输出缓冲 4096 字节截断。本机没有 Windows 运行证据，Windows 上仍需复跑本脚本确认。设置 `INIMERSE_OS_P1_SELFTEST=1` 会让脚本实际执行 `list_dir(".")`、`textbox_update` 的 `a` / `shift+b` / `backspace` / `enter` 分支，以及 `os_handle_click` 路由的 Files 图标、关闭按钮、Start 菜单和菜单项点击，并打印 `INIM_OS_P1_SELFTEST_VFS`、`INIM_OS_P1_SELFTEST_PERSIST`、`INIM_OS_P1_SELFTEST_NOTES_A/SHIFT/BACKSPACE/ENTER` 与 `INIM_OS_P1_SELFTEST_CLICK`。
- Windows 可见窗口修复（P0-1c）：`src/mod/gui_mod.c` 的 `builtin_window` 改为按 VM 栈逆序读取 `window(w,h,title)`，保存标题并传给 CreateWindow/SetWindowText；本机 Linux 不编译 Win32 分支，未做可见窗口实测，需 Windows 复验标题与 800×520 画面。
- 退出：关闭窗口、ESC（GUI 后端的正常退出路径，`wait` 会停止线程）；无头冒烟用 `INIMERSE_OS_P0_SECONDS` 定时退出。

- Windows 输入/崩溃修复（P0-1d 项）：将 Win32 GUI 内建的参数计数改为 `vm->cur_argc` 后统一出栈，补注册 `click_x`/`click_y`，并将 `clicked` 接到事件坐标；栈溢出错误串修正为 UTF-8。Windows 实测：Files/Notes 图标、Start 菜单、菜单项、关闭按钮均可真实点击；打开 Files 后再点 Notes 图标会切换应用（P1 selftest 输出 `switch=2`）；运行时点击不再崩溃。
- 涉及文件：`src/mod/gui_mod.c`、`src/vm/vm.c`。
- 视口/缩放：当前 Win32 窗口重设尺寸走 `WM_SIZE`；按 Scratch 的 stage 思路还需固定的逻辑坐标、输入映射与 letterbox，现有 P1 原型尚未实现完整自适应（待下一轮处理）。

## 验证（2027-01-01）

```bash
cmake -S . -B build-gui -DCMAKE_BUILD_TYPE=Release \
  -DINIMERSE_GUI_SDL3=ON -DCMAKE_PREFIX_PATH=$HOME/.local/gui-toolchain/usr
cmake --build build-gui --target inimerse -j
SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse
```

- `build-gui` 构建 rc=0；直接运行需把 SDL3 工具链库目录加入库搜索路径（smoke 脚本会自动设置同样的路径，否则动态链接器找不到 `libSDL3.so.0`，退出码 127）：`LD_LIBRARY_PATH=$HOME/.local/gui-toolchain/usr/lib/x86_64-linux-gnu SDL_VIDEODRIVER=dummy INIMERSE_OS_P0_SECONDS=1 ./build-gui/inimerse run examples/inim_os/desktop.im` 输出 `INIM_OS_P1_READY` / `INIM_OS_P1_FEATURES` / `INIM_OS_P1_EXIT` 并 rc=0。
- `tools/gui_sdl3_smoke.py` 输出 `PASS basic (offscreen)`、`PASS canvas_demo (dummy)`、`PASS canvas_demo (offscreen)`、`PASS inim_os_p1 (dummy)`、`SDL3 GUI smoke test passed.` rc=0；P1 用例设置 `INIMERSE_OS_P1_SELFTEST=1` 并断言实际调用得到的 `SELFTEST_VFS ... desktop=1`、`SELFTEST_NOTES_A: text=a`、`SELFTEST_NOTES_SHIFT: text=aB`、`SELFTEST_NOTES_BACKSPACE: text=a` 与 `SELFTEST_NOTES_ENTER: confirm=true text=`，不再只匹配静态特性文案；P1.5 同时把 `INIMERSE_OS_NOTES` 指向 smoke 临时目录并断言 `SELFTEST_PERSIST: write=1 text=persist-aB` 与 `SELFTEST_PERSIST_ENTER: confirm=true saved=ab`，并读回 Enter 路径最终文件内容 `ab`。
- 默认 GUI OFF 的 CTest 注册数不变（310）；本原型不新增 CTest，保持工具层 smoke。
- 本机（Linux）在合入 Windows `list_dir` 修复后复测（2027-01-01）：`build-gui` 目标 `inimerse` 构建 rc=0；`SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse` 输出 `PASS basic (offscreen)`、`PASS inim_os_p1 (dummy)`、`PASS canvas_demo (dummy)`、`PASS canvas_demo (offscreen)`、`SDL3 GUI smoke test passed.`，rc=0；`LD_LIBRARY_PATH=$HOME/.local/gui-toolchain/usr/lib/x86_64-linux-gnu ctest --test-dir build-gui -j4 -R 'posix_(core_api|runtime_parity)|env|builtin'` 输出 `100% tests passed, 0 tests failed out of 10`，rc=0。临时 Linux harness 直接 `gcc -I src` 编译 `runtime.c` 中提取的 `builtin_list_dir` + `src/platform/dir.c`，对含 `.dot`/`.hidden` 的目录输出 `.dot`/`a.txt`/`.hidden`/`sub`（未排序、含隐藏项），对不存在目录输出空串。Linux 证据只覆盖 POSIX 与可移植函数体；Windows 分支本机无 mingw 未编译，Windows 上需实测 P1 selftest。
- 2027-01-02 P1.5 Notes 落盘：`SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse` 输出 `PASS basic (offscreen)`、`PASS inim_os_p1 (dummy)`、`PASS canvas_demo (dummy)`、`PASS canvas_demo (offscreen)`、`SDL3 GUI smoke test passed.`，rc=0；smoke 断言临时文件经 read/write 与 Enter 路径最终为 `ab`。

## 未覆盖 / 下一步

- P0/P1 只是 Scratch 风格 GUI 层的**自包含演示**：窗口、图标、菜单、点击/拖拽都由 `.im` 脚本每个 `forever` 帧自己绘制和路由；没有原生桌面壳、应用进程管理、输入法/剪贴板、窗口层级或崩溃恢复。P1 的 VFS 只是真实目录只读列表，不是完整 VFS 抽象；P1.5 的 Notes 仅有单文件持久化，尚未做多文件/VFS 写入。
- 没有新增 GUI 后端内建；仍使用 `docs/streams/gui-sdl3.md` 的 72 个 SDL3 内建（Windows 为既有 Win32 `gui_mod.c`）。
- P2 建议：把图标/窗口/菜单/Notes 抽成可复用 `.im` 组件与事件循环库；接引擎完整 VFS 与 `inim` 的 `files`/`open`；再评估窗口管理器/进程隔离与 V0 能力分级，避免把演示壳误称为原生 OS。
- 点击路由已抽成 `os_handle_click(cx, cy)`，拖拽约束抽成 `os_handle_drag(mx, my, down)`；P1 selftest 用合成坐标驱动 Files 图标、关闭按钮、Start 菜单、菜单项与标题栏拖拽（含边界 clamp 和释放），smoke 断言 `INIM_OS_P1_SELFTEST_DRAG: x=250 y=90 clampx=555 clampy=410 released=0`。仍未向 SDL3/Win32 输入层注入真实鼠标事件，因此不声称做过端到端鼠标自动化（合成坐标只覆盖路由与约束逻辑）。
- 2027-01-02 P2 窗口管理切片：标题栏新增最小化与最大化/还原按钮，任务栏与 Start 菜单的 Files/Notes/About 可恢复窗口，最小化隐藏窗口时关闭/拖拽路由不再生效，最大化态禁用标题栏拖动；右下角 resize grip 可调整窗口尺寸，最小 320×220、最大受 1280×800 工作区约束；最大化几何为 1280×800 逻辑画布下的 `(140,56,1000,680)`，还原恢复普通窗口几何。自测 `INIM_OS_P2_SELFTEST_WM: minimized=1 restored=0 maximized=1 maxw=1000 restore_max=0 w=520`、`INIM_OS_P2_SELFTEST_MENU_RESTORE: minimized=0` 与 `INIM_OS_P2_SELFTEST_RESIZE: w=688 h=516` 由 `tools/gui_sdl3_smoke.py` 的 `inim_os_p1 (dummy)` 用例断言；SDL3 dummy smoke 4 项 PASS，rc=0。该切片仍是 `.im` 层单窗口管理，不是原生窗口管理器/进程级多窗口。
