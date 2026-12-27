# Windows 检验副本（windows-verify）

给 Windows 那一端 agent 的一份**可直接照做**的检验副本。把 Inimerse 在 Windows 上的
「构建 → 跳过守卫 → CTest → 协议回归」收敛成一条命令，并把预期结果与已知边界写死，
避免检验者把「跳过」误读成「通过」，或把「Windows 少跑的 hub 测试」误读成「缺陷」。

判定口径与仓库自带的 `.github/workflows/windows-build.yml` 完全一致；差异只在本副本额外
提供一份可复用的 `verify.ps1` 与逐项预期。

## 交付内容

| 文件 | 用途 |
| --- | --- |
| `README.md` | 本文件：运行手册、前置条件、回报要求 |
| `verify.ps1` | 一键入口：前置检查 + 构建 + 跳过守卫 + CTest + 回归 + 可选不变量检查 |
| `EXPECTED.md` | 精确预期结果：分母、禁用、跳过、与 Linux 的差额、reduced-hub 说明 |
| `PROGRAMMING_EXPERIENCE.md` | 编程体验评估与可优化项（按优先级） |

## 前置条件（Windows 侧）

1. **MinGW-w64（UCRT64）**，提供 `gcc`。不在 PATH 时 `build.ps1` 会回退找
   `C:\msys64\ucrt64\bin\gcc.exe`，也可设 `MSYS2_LOCATION` 指向 MSYS2 安装目录。
2. **CMake**、**Ninja**（构建系统）。
3. **Node.js 20+**（跑协议回归）。
4. **Python 3 + `cryptography`**（`pip install -r tools/requirements.txt`）。
5. **Git Bash 或 MSYS2 的 bash**（跑跳过守卫；没有 bash 时守卫与不变量检查会被跳过，
   需手动补跑，命令见下文）。

> 这与 CI 的 `msys2/setup-msys2`（UCRT64，装 gcc + ninja）+ setup-node 20 + pip
> `tools/requirements.txt` 的依赖集合一致。

## 快速开始

在仓库根目录（`windows-verify` 的上一级）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\windows-verify\verify.ps1
```

只复检、不重新编译：

```powershell
.\windows-verify\verify.ps1 -SkipBuild
```

顺带跑门禁的纯 Python 不变量检查（需要 bash）：

```powershell
.\windows-verify\verify.ps1 -InvariantChecks
```

## 分步手动检验（不用一键脚本时）

按顺序执行，任一步非零即失败：

```powershell
# 1) 构建（本地快速构建默认只编引擎；跑 CTest 需要 -All 构建全部测试目标）
./build.ps1 -All

# 2) 跳过守卫（运行前）：确认禁用/跳过声明与注册表一致
$env:INIMERSE_KNOWN_SKIPS = "$PWD\tools\known-skips-windows.txt"
bash tools/ctest_skip_guard.sh --check-allowlist build-windows-gcc
bash tools/ctest_skip_guard.sh --check-disabled build-windows-gcc

# 3) CTest，写 JUnit
$report = "$PWD\build-windows-gcc\ctest-results.xml"
ctest --test-dir build-windows-gcc --output-on-failure --output-junit $report

# 4) 跳过守卫（运行后）：抓出未声明的跳过
$env:INIMERSE_KNOWN_SKIPS = "$PWD\tools\known-skips-windows.txt"
bash tools/ctest_skip_guard.sh --check-junit "build-windows-gcc/ctest-results.xml"

# 5) 协议回归
node tools/regression.js
```

## 预期结果

**精确口径见 [EXPECTED.md](EXPECTED.md)。** 一句话版本：

- CTest 应报 **`100% tests passed, 0 tests failed out of 277`**（Windows 注册 286 条，
  其中 9 条 hub 回归被 `DISABLED`，故分母 277）。
- 分母里另有 **2 条 xlang 桥 `***Skipped`**（`xlang_python_bridge` 需 Python、
  `xlang_java_bridge` 需 JDK）；单次 ctest 汇总把它们算作通过，由 `--check-junit` 抓出。
- `node tools/regression.js` 应退出 0。

## 需要回报的内容

检验完成后，回报以下各项，方便与 Linux 基线逐项对照：

1. `verify.ps1`（或分步命令）的**完整退出码**与 FAIL 行。
2. CTest 的**汇总行**（含 `out of N` 的分母）与 JUnit 里的 `tests/failures/skipped` 计数。
3. 若开启 `-InvariantChecks`，各不变量阶段的通过/失败清单（红是树漂移信号，不判本副本失败）。
4. 与 [EXPECTED.md](EXPECTED.md) 不符的任何偏差（分母、跳过数、禁用清单）。

## 已知边界（务必读，避免误判）

- **Windows 端跑的是 reduced hub**：引擎链接 `src/mod/verse_dist_mod.c`，只答
  `/ping`、`/v/<id>`、`/hub`、`/api/forge`，其余返回 436 字节的 "Wrong port!"；
  POSIX 端用的是完整 hub `src/platform/http_posix.c`。因此 **9 个 hub 协议回归在
  Windows 端被 `DISABLED`**，这不是缺陷，是平台能力差异，已在
  `tools/known-skips-windows.txt` 声明并由守卫核验。
- **Windows 端不跑 `gate.sh` 全量**：`gate.sh` 是 Linux 的（含 build/fuzz/economy/node
  等需要构建产物与网络的阶段）。本副本的 `-InvariantChecks` 只复用其中**纯 Python、
  不依赖构建**的阶段，用于抓文档/树漂移。
- 构建会**部署到 `%USERPROFILE%\Infiverse`**（`build.ps1` 的既定行为），这是仓库外写入，
  属预期副作用。
- **脚本编码与路径**：`verify.ps1` 是 **UTF-8 带 BOM** —— Windows PowerShell 5.1 对无 BOM 的
  非 ASCII 脚本会解析失败，带 BOM 后 PS 5.1 与 pwsh 7 都能跑。仓库根与 `known-skips` 路径用
  `Resolve-Path … .ProviderPath` 取值，UNC / WSL 挂载下 `.Path` 会带
  `Microsoft.PowerShell.Core\FileSystem::` 前缀、让 `cmake configure` 失败，`.ProviderPath` 去掉该前缀。
