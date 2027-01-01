# 流简报：`inim-os-p0`（Inim OS P0 Scratch 风格桌面原型）

- **阶段**：设计态目标的首个可运行 GUI 原型；不是原生窗口管理器，也不实现 VFS/能力 broker。
- **用户目标**：Inim OS 最初阶段能运行像 Scratch 自制伪操作系统一样的 UI；先让现有 GUI 全通路模拟 Scratch，再逐步原生化。
- **交付**：`examples/inim_os/desktop.im`，以及 `tools/gui_sdl3_smoke.py` 的 `inim_os_p0` 无头冒烟。
- **运行环境**：Windows Win32 GUI 或 Linux 可选 SDL3 GUI（`INIMERSE_GUI_SDL3=ON`），默认 OFF 构建不受影响。

## 原型内容

- 800×520 桌面：10 条渐变色带、顶部状态栏、任务栏、Start 菜单。
- 三个桌面图标：`Files`（只读文件视图示意）、`Notes`（P0 里程碑）、`About`（真实边界说明）。
- 窗口：标题栏、关闭按钮、内容面板；可打开/关闭，拖动标题栏移动窗口（带边界钳制）。
- 输入：`clicked()`/`click_x()`/`click_y()` 路由图标、Start 菜单、任务栏与关闭按钮；`mouse_down()`/`mouse_x()`/`mouse_y()` 拖拽；`wait 0.016` 约 60 FPS 并泵送 GUI 事件。
- 退出：关闭窗口、ESC（GUI 后端的正常退出路径，`wait` 会停止线程）；无头冒烟用 `INIMERSE_OS_P0_SECONDS` 定时退出。

## 验证（2027-01-01）

```bash
cmake -S . -B build-gui -DCMAKE_BUILD_TYPE=Release \
  -DINIMERSE_GUI_SDL3=ON -DCMAKE_PREFIX_PATH=$HOME/.local/gui-toolchain/usr
cmake --build build-gui --target inimerse -j
SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse
```

- `build-gui` 构建 rc=0；`SDL_VIDEODRIVER=dummy INIMERSE_OS_P0_SECONDS=1 ./build-gui/inimerse run examples/inim_os/desktop.im` 输出 `INIM_OS_P0_READY` / `INIM_OS_P0_FEATURES` / `INIM_OS_P0_EXIT` 并 rc=0。
- `tools/gui_sdl3_smoke.py` 输出 `PASS basic (offscreen)`、`PASS canvas_demo (dummy)`、`PASS canvas_demo (offscreen)`、`PASS inim_os_p0 (dummy)`、`SDL3 GUI smoke test passed.` rc=0。
- 默认 GUI OFF 的 CTest 注册数不变（310）；本原型不新增 CTest，保持工具层 smoke。

## 未覆盖 / 下一步

- P0 只是 Scratch 风格 GUI 层的**自包含演示**：窗口、图标、菜单、点击/拖拽都由 `.im` 脚本每个 `forever` 帧自己绘制和路由；没有原生桌面壳、真实文件树、应用进程管理、输入法/剪贴板、窗口层级或崩溃恢复。
- 没有新增 GUI 后端内建；仍使用 `docs/streams/gui-sdl3.md` 的 72 个 SDL3 内建（Windows 为既有 Win32 `gui_mod.c`）。
- P1 建议：把图标/窗口/菜单抽成可复用 `.im` 组件与事件循环库；接 VFS 只读视图和 `inim` 的 `files`/`open`；P2 再评估窗口管理器/进程隔离与 V0 能力分级，避免把演示壳误称为原生 OS。
- 桌面图标点击与 Start 菜单路由在代码中有分支，但本轮无头 smoke 只验证渲染/事件循环与退出，不声称已做鼠标自动化点击测试。
