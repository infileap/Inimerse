# 流简报：`gui-sdl3`

- **分支**：`stream/gui-sdl3`（独立工作树 `/home/sakiko/inimerse-gui`，基于 `4d8f4d56`）
- **实现提交**：`3e7749ac`
- **范围**：`CMakeLists.txt`、`src/platform/posix_stubs.c`、`src/gui/gui_sdl.h`、`src/gui/gui_sdl.c`、`src/gui/gui_sdl_mod.c`、`tools/gui_sdl3_smoke.py`
- **目标**：Linux 上打通可选的全 GUI 通路（SDL3 + SDL3_ttf + SDL3_image，C ABI）；不改 Win32 GDI 实现、不改默认 OFF 构建与 310 项 CTest 注册。

## 交付

- `INIMERSE_GUI_SDL3` 默认 `OFF`；开启且引擎开启、平台非 Windows 时查找 SDL3 / SDL3_ttf / SDL3_image（CMake config，回退 pkg-config），将 `src/gui/gui_sdl.c`、`src/gui/gui_sdl_mod.c` 编入 `inimerse_engine` 并链接 `SDL3::SDL3`、`SDL3_ttf::SDL3_ttf`、`SDL3_image::SDL3_image`。追加块位于 `CMakeLists.txt` 末尾，不移动文档引用的既有行号。
- `src/platform/posix_stubs.c` 末尾追加 `#pragma weak gui_mod_register`（GCC/Clang）；默认 OFF 仍是空桩，ON 时由 SDL3 模块强符号覆盖。
- 新模块实现 72 个内建：窗口/事件/退出/等待，2D 图元，CJK 文本，图像，画布/VRAM，精灵/stage，`im2d_*`，`noise2d`，输入，`gui_broadcast`/`gui_wait_broadcast`/`gui_bind`。编译器 `forever`/`when`/`on` 降级所需的等待与绑定钩子已提供。
- 无头运行时支持 `SDL_VIDEODRIVER=dummy` 与 `offscreen`，`INIMERSE_GUI_AUTOCLOSE_MS` 可让 `gui_wait` 到期退出，便于无窗口 smoke。

## 验证（[obs: 3e7749ac]）

```text
cmake -S . -B build-gui -DINIMERSE_BUILD_ENGINE=ON -DINIMERSE_GUI_SDL3=ON -DCMAKE_PREFIX_PATH=/home/sakiko/.local/gui-toolchain/usr
cmake --build build-gui -j$(nproc)
SDL_VIDEODRIVER=dummy python3 tools/gui_sdl3_smoke.py --inimerse build-gui/inimerse
```

- ON 构建 rc=0；smoke 输出 `PASS basic (offscreen)`、`PASS canvas_demo (dummy)`、`PASS canvas_demo (offscreen)`、`SDL3 GUI smoke test passed.`，`canvas_demo.im` 输出 `canvas-demo-ok vram=1`。
- 默认 OFF 的 `build/` 重新构建 rc=0；完整 CTest（310 注册）输出 `100% tests passed, 0 tests failed out of 310`（316.77 s）[obs: 3e7749ac]。
- `scripts/gui_app.im` 在 X11 下 rc=0 并输出 `HELLO GUI WORLD`、`THIS TEXT IS ON THE WINDOW`、`IMAGE DRAWN`；缺失 `star.png` 仅警告不崩溃。
- `python3 tools/check_line_refs.py` 与 `python3 tools/check_baseline_counts.py` 通过。
- `.github/workflows/linux-build.yml` 新增 `linux-gui-sdl3` job：安装 SDL3 开发包，以 `INIMERSE_GUI_SDL3=ON` 构建并运行 `tools/gui_sdl3_smoke.py`，让 CI 实际编译 GUI 源；默认 OFF 构建与 CTest 注册数不变。

- `bash tools/gate.sh --required-for worktree`：rc=0，输出 `required: 7 stage(s) [worktree: the worktree and index against HEAD, plus untracked files]`，阶段为 `links`、`doc-paths`、`text-integrity`、`line-refs`、`release-tags`、`obs-markers`、`fences`；这 7 个阶段逐个用 `tools/gate.sh --only <stage>` 运行均 rc=0。

## 未覆盖 / 边界

- 只移植垂直切片（72 个内建），不是 Win32 `gui_mod.c` 全量；音频/播放声音、全部控件/菜单等未移植。
- `when`/`on`/`forever` 依赖编译器现有降级与最小 `gui_wait_broadcast`/`gui_bind`，未逐一 smoke 所有组合。
- 图像格式由 SDL3_image 决定；缺失文件只警告不崩溃。
- 字体按路径和 fc-match 查找 CJK 字体，找不到时回退可用字体或报错；不随仓库打包字体。
- 未接 Vulkan；本原型用 SDL_Renderer 与软件画布。
- SDL3 来自本地解包 prefix，不安装系统包、不改 `/home/sakiko/inimerse`。
