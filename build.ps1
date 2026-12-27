# build.ps1 - build Inimerse from the repository directory and deploy to %USERPROFILE%\Infiverse
# Default: incremental build of the engine target only (fast local loop).
# -All builds every target (needed for ctest / CI); -Target builds named CMake targets.
# -Clean wipes the build directory; -Reconfigure forces cmake configure; -NoDeploy skips copying.
param(
    [switch]$Clean,
    [switch]$Reconfigure,
    [switch]$All,
    [string[]]$Target = @(),
    [int]$Jobs = 0,
    [switch]$NoDeploy,
    [string]$BuildDir = ""
)
$ErrorActionPreference = "Stop"
if (-not (Get-Command gcc -ErrorAction SilentlyContinue)) {
    $gccCandidates = @()
    if ($env:MSYS2_LOCATION) {
        $gccCandidates += Join-Path $env:MSYS2_LOCATION "ucrt64\bin\gcc.exe"
        $gccCandidates += Join-Path $env:MSYS2_LOCATION "mingw64\bin\gcc.exe"
    }
    $gccCandidates += "C:\msys64\ucrt64\bin\gcc.exe"
    $gccCandidates += "C:\msys64\mingw64\bin\gcc.exe"

    $gccPath = $gccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $gccPath) {
        throw "gcc not found. Install MinGW-w64, set MSYS2_LOCATION, or add gcc to PATH."
    }
    $env:PATH = "$(Split-Path $gccPath);$env:PATH"
}
$gccCommand = Get-Command gcc
Write-Host "Using GCC: $($gccCommand.Source)"
& gcc --version | Select-Object -First 1
$repo = (Resolve-Path $PSScriptRoot).Path

if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    throw "cmake not found. Install CMake or add it to PATH."
}
if (-not (Get-Command ninja -ErrorAction SilentlyContinue)) {
    throw "ninja not found. Install Ninja or add it to PATH."
}

if ($All -and $Target.Count -gt 0) {
    throw "-All and -Target cannot be used together."
}
if (-not $BuildDir) {
    $BuildDir = "build-windows-gcc"
}
if (-not [System.IO.Path]::IsPathRooted($BuildDir)) {
    $BuildDir = Join-Path $repo $BuildDir
}

if ($Clean -and (Test-Path $BuildDir)) {
    Remove-Item -Recurse -Force $BuildDir
}
$cache = Join-Path $BuildDir "CMakeCache.txt"
$needConfigure = $Clean -or $Reconfigure -or -not (Test-Path $cache)
if (-not $needConfigure) {
    $engineOn = Select-String -LiteralPath $cache -Pattern '^INIMERSE_BUILD_ENGINE:BOOL=ON\s*$' -Quiet
    if (-not $engineOn) {
        $needConfigure = $true
    }
}
if ($needConfigure) {
    & cmake -S $repo -B $BuildDir -G Ninja `
        "-DCMAKE_BUILD_TYPE=Release" `
        "-DCMAKE_C_COMPILER=$($gccCommand.Source)" `
        "-DINIMERSE_BUILD_ENGINE=ON"
    if ($LASTEXITCODE -ne 0) {
        throw "CMake configure failed with exit code $LASTEXITCODE."
    }
} else {
    Write-Host "Reusing configure in $BuildDir (pass -Clean or -Reconfigure to refresh)"
}

$targets = @()
if ($All) {
    $targets = @()
} elseif ($Target.Count -gt 0) {
    $targets = $Target
} else {
    $targets = @("inimerse")
}
$parallel = if ($Jobs -gt 0) { $Jobs } else { [Environment]::ProcessorCount }
$buildArgs = @("--build", $BuildDir)
foreach ($t in $targets) {
    $buildArgs += @("--target", $t)
}
$buildArgs += @("--parallel", "$parallel")
$sw = [System.Diagnostics.Stopwatch]::StartNew()
& cmake @buildArgs
if ($LASTEXITCODE -ne 0) {
    throw "CMake build failed with exit code $LASTEXITCODE."
}
$sw.Stop()
$targetLabel = if ($targets.Count -gt 0) { $targets -join ", " } else { "all" }
Write-Host ("BUILD OK in {0:n1}s ({1} parallel; targets: {2})" -f $sw.Elapsed.TotalSeconds, $parallel, $targetLabel)

$builtExe = Join-Path $BuildDir "inimerse.exe"
$expectsExe = $All -or ($targets.Count -eq 0) -or ($targets -contains "inimerse")
if ($expectsExe -and -not (Test-Path $builtExe)) {
    throw "CMake build succeeded but $builtExe was not created."
}
if (-not $expectsExe) {
    Write-Host "Target does not include inimerse; skipping deploy."
    exit 0
}
if ($NoDeploy) {
    Write-Host "NoDeploy set; skipping copy to repository and Infiverse."
    exit 0
}

$exePath = Join-Path $repo "inimerse.exe"
Copy-Item $builtExe $exePath -Force
$importLib = Join-Path $BuildDir "libinimerse.dll.a"
if (Test-Path $importLib) {
    Copy-Item $importLib (Join-Path $repo "inimerse.lib") -Force
}

$deployDir = Join-Path $env:USERPROFILE "Infiverse"
New-Item -ItemType Directory -Path $deployDir -Force | Out-Null
$deployPath = Join-Path $deployDir "inimerse.exe"
Copy-Item $exePath $deployPath -Force
Write-Host "deployed to $deployPath"
