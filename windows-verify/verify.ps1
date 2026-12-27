# verify.ps1 - Inimerse Windows 检验一键入口（MinGW-w64 / MSYS2 / Git Bash）
#
# 用途：把仓库在 Windows 端的「构建 + 跳过守卫 + CTest + 协议回归」跑成一条命令，
#       并顺带复用 Linux 门禁里的纯 Python 不变量检查，给那一端 agent 一个可照抄的
#       检验路径。判定口径与 .github/workflows/windows-build.yml 一致，预期结果见
#       EXPECTED.md。
#
# 运行：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\windows-verify\verify.ps1
# 常用开关：
#   -SkipBuild          跳过编译（构建已存在、只想复检时）
#   -InvariantChecks    额外跑门禁的纯 Python 不变量检查（需要 bash）
#   -NoBash            不要求 bash（会跳过跳过守卫与不变量检查）
#   -Repo <path>       指定仓库根（默认取本脚本的上一级目录）
param(
    [string]$Repo = "",
    [string]$BuildDir = "build-windows-gcc",
    [switch]$SkipBuild,
    [switch]$InvariantChecks,
    [switch]$NoBash
)

$ErrorActionPreference = "Stop"

function Write-Step($m) { Write-Host "[verify] $m" -ForegroundColor Cyan }
function Write-Ok($m)  { Write-Host "[verify] OK   $m" -ForegroundColor Green }
function Write-Warn($m){ Write-Host "[verify] WARN $m" -ForegroundColor Yellow }
function Write-Fail($m){ Write-Host "[verify] FAIL $m" -ForegroundColor Red }

function Find-Tool([string[]]$names) {
    foreach ($n in $names) {
        if (Get-Command $n -ErrorAction SilentlyContinue) { return $n }
    }
    return $null
}

# ── 仓库根 ────────────────────────────────────────────────────────────────
# ProviderPath，不是 Path：UNC / WSL 挂载下 Resolve-Path 的 .Path 带
# `Microsoft.PowerShell.Core\FileSystem::` 前缀，cmake configure 会因此失败；
# .ProviderPath 给出去掉前缀的文件系统路径，本机路径两者相同。
if (-not $Repo) { $Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).ProviderPath }
else            { $Repo = (Resolve-Path $Repo).ProviderPath }
Set-Location $Repo
$BuildPath = Join-Path $Repo $BuildDir
$skips     = Join-Path $Repo "tools/known-skips-windows.txt"

Write-Step "repo  = $Repo"
Write-Step "build = $BuildPath"

# ── 1. 前置条件 ──────────────────────────────────────────────────────────
$gcc   = Find-Tool @("gcc","cc","clang")
$cmake = Find-Tool @("cmake")
$ninja = Find-Tool @("ninja","ninja-build")
$node  = Find-Tool @("node")
$py    = Find-Tool @("python","py","python3")
$bash  = $null
if (-not $NoBash) { $bash = Find-Tool @("bash") }

$miss = @()
if (-not $cmake) { $miss += "cmake" }
if (-not $ninja) { $miss += "ninja" }
if (-not $gcc)   { $miss += "gcc" }
if (-not $node)  { $miss += "node" }
if (-not $py)    { $miss += "python" }
if ($miss.Count -gt 0) {
    Write-Fail "缺少前置依赖: $($miss -join ", ")"
    Write-Host "  需要: MinGW-w64 (UCRT64 的 gcc), CMake, Ninja, Node.js 20+, Python 3 + cryptography。"
    Write-Host "  gcc 不在 PATH 时, build.ps1 会找 C:\msys64\ucrt64\bin\gcc.exe 或 MSYS2_LOCATION。"
    exit 2
}
Write-Ok "前置依赖齐全 (cmake=$cmake ninja=$ninja gcc=$gcc node=$node python=$py)"
if (-not $bash) {
    Write-Warn "未找到 bash —— 跳过守卫与不变量检查将被跳过（Git Bash / MSYS2 提供 bash）"
}

# ── 2. 构建 ──────────────────────────────────────────────────────────────
if (-not $SkipBuild) {
    Write-Step "构建 (build.ps1)"
    & .\build.ps1 -All
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "build.ps1 退出码 $LASTEXITCODE"
        exit 3
    }
    Write-Ok "构建成功"
} else {
    Write-Step "跳过构建 (-SkipBuild)"
}
if (-not (Test-Path $BuildPath)) {
    Write-Fail "构建目录不存在: $BuildPath（先跑一次构建，或去掉 -SkipBuild）"
    exit 3
}

# ── 3. 跳过守卫（运行前）─────────────────────────────────────────────────
# 9 个 hub 回归在 Windows 端 DISABLED，2 个 xlang 桥 ***Skipped；这一对守卫让
# 「没跑」和「跑了」在判定里分开，避免把跳过当成通过。
$fail = 0
if ($bash) {
    Write-Step "跳过守卫（运行前）：允许清单 / 已禁用清单"
    $env:INIMERSE_KNOWN_SKIPS = (Resolve-Path $skips).ProviderPath
    & bash tools/ctest_skip_guard.sh --check-allowlist $BuildPath
    if ($LASTEXITCODE -ne 0) { Write-Fail "--check-allowlist 退出码 $LASTEXITCODE"; $fail = 1 }
    & bash tools/ctest_skip_guard.sh --check-disabled $BuildPath
    if ($LASTEXITCODE -ne 0) { Write-Fail "--check-disabled 退出码 $LASTEXITCODE"; $fail = 1 }
    if ($fail -eq 0) { Write-Ok "跳过守卫（运行前）通过" }
} else {
    Write-Warn "无 bash，跳过守卫未运行；手动: bash tools/ctest_skip_guard.sh --check-allowlist $BuildPath"
}

# ── 4. CTest ─────────────────────────────────────────────────────────────
$junit = Join-Path $BuildPath "ctest-windows.xml"
Write-Step "CTest（JUnit -> $junit）"
& ctest --test-dir $BuildPath --output-on-failure --output-junit $junit
$ctestExit = $LASTEXITCODE
Write-Host "[verify] ctest exit = $ctestExit"
if ($ctestExit -ne 0) { Write-Fail "CTest 存在失败"; $fail = 1 } else { Write-Ok "CTest 全部通过" }

# 打印分母 / 失败 / 跳过，供回报时引用
if (Test-Path $junit) {
    try {
        $x = [xml](Get-Content -LiteralPath $junit -Raw)
        $t = 0; $f = 0; $e = 0; $s = 0
        # ctest's --output-junit writes a single <testsuite> root, while some
        # producers wrap one in <testsuites>.  Accept both shapes instead of
        # silently reporting tests=0 for the single-root form.
        $suites = @($x.SelectNodes("//testsuite"))
        if ($suites.Count -eq 0 -and $x.DocumentElement -and $x.DocumentElement.Name -eq "testsuite") {
            $suites = @($x.DocumentElement)
        }
        foreach ($ts in $suites) {
            $t += [int]$ts.tests; $f += [int]$ts.failures; $e += [int]$ts.errors; $s += [int]$ts.skipped
        }
        Write-Host "[verify] JUnit: tests=$t failures=$f errors=$e skipped=$s"
        if (($f + $e) -gt 0) {
            foreach ($tc in $x.SelectNodes("//testcase[failure or error]")) {
                $d = ($tc.InnerText -replace "[\r\n]+", " | ").Trim()
                if ($d.Length -gt 900) { $d = $d.Substring($d.Length - 900) }
                Write-Fail "失败: $($tc.name): $d"
            }
        }
    } catch {
        Write-Warn "JUnit 解析失败: $($_.Exception.Message)"
    }
}

# ── 5. 跳过守卫（运行后，JUnit）───────────────────────────────────────────
# 单次 ctest 汇总会把 ***Skipped 算进分母并计为通过，这一步读 JUnit 抓出未声明
# 的跳过。CI 用 `if: always()` 保证即使 ctest 红了它也跑。
if ($bash) {
    Write-Step "跳过守卫（JUnit）：未运行且未声明的测试"
    $env:INIMERSE_KNOWN_SKIPS = (Resolve-Path $skips).ProviderPath
    & bash tools/ctest_skip_guard.sh --check-junit $junit
    if ($LASTEXITCODE -ne 0) { Write-Fail "--check-junit 退出码 $LASTEXITCODE"; $fail = 1 }
    else { Write-Ok "跳过守卫（JUnit）通过" }
}

# ── 6. 协议回归 ──────────────────────────────────────────────────────────
Write-Step "协议回归（node tools/regression.js）"
& node tools/regression.js
if ($LASTEXITCODE -ne 0) { Write-Fail "regression.js 退出码 $LASTEXITCODE"; $fail = 1 }
else { Write-Ok "协议回归通过" }

# ── 7. 可选：门禁不变量检查 ──────────────────────────────────────────────
# 这些阶段只跑纯 Python 检查器，不依赖构建产物，跨平台可跑。红在这里是「树漂移
# 信号」，不改变本副本的判定（判定由构建 + 守卫 + CTest + 回归决定）。
if ($InvariantChecks -and $bash) {
    Write-Step "门禁不变量检查（gate.sh --only <纯 Python 阶段>）"
    $stages = @(
        "links","doc-paths","text-integrity","orphan-fixtures","orphan-targets",
        "shape-assertions","probe-assertions","probe-failure-paths","release-tags",
        "obs-markers","fences","shared-tmp","word-refs","recon","python-asserts",
        "stage-count","required-for","mir-vtest-parity","builtin-allowlist",
        "preset-tables","builtin-registries","encoding-damage","doc-examples",
        "scope-claims","ignored-credentials"
    )
    $bad = 0
    foreach ($st in $stages) {
        & bash tools/gate.sh --only $st
        if ($LASTEXITCODE -eq 0) { Write-Ok "  $st" }
        else { Write-Warn "  $st 退出码 $LASTEXITCODE（树漂移信号，不计入本副本判定）"; $bad++ }
    }
    Write-Host "[verify] 不变量检查: $($stages.Count - $bad)/$($stages.Count) 通过"
}

# ── 8. 判定 ──────────────────────────────────────────────────────────────
if ($fail -eq 0) {
    Write-Ok "检验通过：构建 + 跳过守卫 + CTest + 协议回归 全部绿"
    exit 0
}
Write-Fail "检验未通过：见上方 FAIL 行"
exit 1
