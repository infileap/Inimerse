# PROGRAMMING_EXPERIENCE — 编程体验评估与优化建议

对在 Inimerse 上做 Windows 端开发与检验的**编程体验**做一份评估，并给出按优先级的
优化建议。评估基于当前树（`CMakeLists.txt`、根目录构建脚本、`tools/` 门禁与检查器、
`.github/workflows/windows-build.yml`）的实际内容，不臆测未读代码。

## 总评

工程底子扎实：单一 `build.ps1` 能把 CMake + Ninja + MinGW-w64 的构建收敛成一条命令，
CTest 覆盖 286 条（Windows），跳过守卫把「禁用/跳过」与「通过」在判定里分开，门禁有
二十多个**自检**（每个检查器带回归 + `--self-check`），文档与树的一致性有大量仪器兜底。

体验上的主要摩擦集中在三处：**构建脚本的可移植性与接口不一致**、**Windows 端跑不到
Linux 的文档/树不变量检查**、以及**构建/日志的副作用与目录卫生**。这些都是可优化的，
且多数改动小、收益直接。

## 现状盘点

### 构建脚本（根目录）

| 脚本 | 现状 |
| --- | --- |
| `build.ps1` | 无参数；构建到固定的 `build-windows-gcc`（先删后建）；产出 `inimerse.exe`/`inimerse.lib` 并**部署到 `%USERPROFILE%\Infiverse`**；gcc 不在 PATH 时回退 `C:\msys64\...` |
| `ai_build.ps1` | **硬编码 `D:\inimerse_stable`**，构建失败时调本地 Qwen 解释错误 |
| `build_asan.ps1` | **硬编码 `D:\inimerse_stable`** 的源文件清单与输出路径，直接调 gcc |
| `build_installer.ps1` | 从脚本自身位置取根，查找 Inno Setup，接口相对干净 |
| `ports.bat` | 调 `%~dp0ports.ps1`，**但 `ports.ps1` 不存在**（悬空引用） |

### 测试与门禁

- 构建 + CTest + 跳过守卫 + 协议回归的链路与 CI 一致，可一条命令复现。
- **Windows 端不跑 `gate.sh`**：`gate.sh` 是 Linux 的，含 build/fuzz/economy/node 等需要
  构建产物与网络的阶段。其中约 25 个**纯 Python、不依赖构建**的不变量检查器（`doc-paths`、
  `links`、`obs-markers`、`line-refs`、`fences`、`word-refs`、`recon`、`stage-count` 等）
  在 Windows 端从未运行，文档/树漂移在 Windows 侧不可见。
- `check_line_refs.py` 当前退出 1：`docs/AUDIT.md` 有 5 处歧义引用超过 `+0` 顶格
  （`ambiguous-over-ceiling`），是既有漂移，非近期引入。

### 目录卫生

- 仓库根散落 **55 个 dot-log**（`.gate-*.log`、`.ctest-*.log`、`.cmake-*.log` 等）。
  `*.log` 已被 `.gitignore` 覆盖，不进版本库，但开发时刷屏、易与源码混淆。

## 可优化项（按优先级）

### P0 — 修复断裂与不可移植（小改动、高收益）

1. **`ports.bat` 的悬空引用**
   - 现状：`ports.bat` 调 `%~dp0ports.ps1`，该文件不存在，一键脚本直接失败。
   - 影响：一个承诺的「一键状态检查」实际不可用，且失败信息会误导使用者去找不存在的脚本。
   - 建议：要么补上 `ports.ps1`（实现 `/ping`、`/hub` 等状态检查），要么让 `ports.bat`
     指向真实存在的脚本；补一个 `--self-check` 或 CI 步骤，防止此类悬空引用再次发生。

2. **`ai_build.ps1` / `build_asan.ps1` 硬编码 `D:\inimerse_stable`**
   - 现状：两脚本把仓库路径写死，换机器/换目录即失效。
   - 影响：新环境无法直接复用，且与 `build.ps1`（用 `$PSScriptRoot`）的约定不一致，
     使用者需要先理解每个脚本的路径假设。
   - 建议：统一从 `$PSScriptRoot`（或 `$PSScriptRoot\..`）推导仓库根，并加 `-Repo`
     参数；`build_asan.ps1` 的源文件清单改为相对 `$Repo` 的 `file(GLOB ...)` 或由
     CMake 目标驱动，避免与 `CMakeLists.txt` 的源列表漂移。

### P1 — 接口一致与跨平台可见性

3. **统一构建脚本接口**
   - 现状：四个构建脚本参数、路径、副作用各不相同（`build.ps1` 部署、`ai_build.ps1`
     调 AI、`build_asan.ps1` 直调 gcc、`build_installer.ps1` 找安装器）。
   - 影响：记忆成本高，新人需要读四个脚本才能判断该用哪个；`build.ps1` 的部署副作用
     （写 `%USERPROFILE%\Infiverse`）对只想编译的人是意外行为。
   - 建议：抽一个公共 `build-common.ps1`，统一 `-Repo`/`-BuildDir`/`-Config`/`-Deploy`
     参数；`build.ps1` 默认只构建，部署改为显式开关（或单独的 `deploy.ps1`），并把
     `-BuildDir` 默认值集中，避免三处各自硬编码 `build-windows-gcc`。

4. **让 Windows 端能跑文档/树不变量检查**
   - 现状：约 25 个纯 Python 不变量检查器只在 Linux 的 `gate.sh` 里运行，Windows 端
     不可见；文档路径、相对链接、观测指针、标题计数等漂移在 Windows 侧无仪器兜底。
   - 影响：跨平台改动（如本次新增 `windows-verify/`）若引入文档漂移，Windows 侧不会
     立刻发现，只能靠 Linux 端事后暴露。
   - 建议：把 `gate.sh` 拆出一个**不依赖构建、只跑纯 Python 检查器**的子集（本副本的
     `-InvariantChecks` 已是一个可用的起点），在 Windows CI 加一步跑它。这样
     「Windows 少跑的 hub 测试」与「Windows 完全不跑的文档检查」被明确区分开。

5. **日志目录集中**
   - 现状：根目录 55 个 dot-log 散落。
   - 影响：开发时刷屏、易误提交（虽已 gitignore）、与源码目录混淆。
   - 建议：统一写到 `build/` 或新增的 `logs/`（均已 gitignore），脚本内用
     `-LogDir` 参数或固定 `logs/` 前缀；可加一个清理脚本。

### P2 — 覆盖与体验

6. **Windows 端 hub 协议面的验证缺口**
   - 现状：9 个 hub 回归因 reduced hub（`src/mod/verse_dist_mod.c`，只答 `/ping`、
     `/v/<id>`、`/hub`、`/api/forge`）在 Windows 端被 `DISABLED`。
   - 影响：Windows 端对 hub 协议的覆盖是空白的，而这是部分用户实际运行的平台。
   - 建议：加一个**跨平台 hub 契约测试**（只测 reduced hub 承诺的四个路由，两端都跑），
     让「Windows 少跑的 9 条」有一个正面的、两端共享的替代覆盖，而不是纯豁免。

7. **三种运行时（bash / python / node）的入口收敛**
   - 现状：跳过守卫是 bash，检查器是 Python，协议回归是 Node，构建是 PowerShell。
   - 影响：新环境要装齐四类工具，onboarding 成本高。
   - 建议：提供一个 `tools/verify-all`（或 Makefile 式）入口，内部按平台分派；文档里
     用一张表说清每个阶段依赖哪个运行时，降低理解成本。

8. **`check_line_refs` 的既有漂移应有归属**
   - 现状：`check_line_refs.py` 退出 1，`docs/AUDIT.md` 5 处歧义引用超 `+0` 顶格。
   - 影响：一个长期的红，容易让人习惯性忽略，掩盖真正新增的引用漂移。
   - 建议：要么修掉这 5 处歧义引用，要么把它写进一处明确的「已知漂移 + 责任人 + 期限」，
     让红恢复信号意义。

## 结论

构建与测试链路**可用且口径清晰**，跳过守卫与自检体系是亮点。要优化的优先级很明确：
**先修 P0 的断裂与硬编码**（`ports.bat`、`ai_build.ps1`、`build_asan.ps1`），**再统一
构建接口并把文档不变量检查带到 Windows**，**最后补 hub 契约覆盖与目录卫生**。这些改动
相互独立、可分批提交，且都不改变现有判定口径。
