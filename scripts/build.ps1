#requires -Version 5.1
<#
Builds a single local-only Windows executable: dist\LocalKit.exe

    powershell -ExecutionPolicy Bypass -File scripts\build.ps1

Uses the project virtual environment (.venv) by default.
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Python) {
    $candidate = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path $candidate) { $Python = $candidate } else { $Python = "python" }
}
if (-not (Test-Path $Python)) {
    throw "Python not found. Create .venv and install requirements-dev.txt first."
}

if (-not $SkipTests) {
    Write-Host "Running test suite..."
    $env:QT_QPA_PLATFORM = "offscreen"
    & $Python -m unittest discover -s tests -t .
    if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building." }
    Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
}

# Excludes and Qt trimming live in LocalKit.spec so the exact packaged file set is reviewable.
$distPath = Join-Path $root "dist"
$buildPath = Join-Path $root "build"

Write-Host "Building dist\LocalKit.exe ..."
& $Python -m PyInstaller --noconfirm --clean (Join-Path $root "LocalKit.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$exe = Join-Path $root "dist\LocalKit.exe"
if (-not (Test-Path $exe)) { throw "Build finished but dist\LocalKit.exe is missing." }

function Invoke-Packaged([string]$ArgumentList, [int]$TimeoutMs = 60000) {
    $proc = Start-Process -FilePath $exe -ArgumentList $ArgumentList -PassThru -WindowStyle Hidden
    if (-not $proc.WaitForExit($TimeoutMs)) {
        & taskkill.exe /PID $proc.Id /T /F *> $null
        throw "Packaged run ($ArgumentList) did not finish within $TimeoutMs ms."
    }
    return $proc.ExitCode
}

Write-Host "Running packaged self-check..."
$selfCheckLog = Join-Path $buildPath "selfcheck.log"
if (Test-Path $selfCheckLog) { Remove-Item $selfCheckLog -Force }
$env:PROJECT_HUB_SELFCHECK_LOG = $selfCheckLog
try {
    $selfCheckCode = Invoke-Packaged "--self-check"
} finally {
    Remove-Item Env:PROJECT_HUB_SELFCHECK_LOG -ErrorAction SilentlyContinue
}
if ($selfCheckCode -ne 0) {
    $detail = if (Test-Path $selfCheckLog) { Get-Content $selfCheckLog -Raw } else { "(no diagnostic log was written)" }
    throw "Packaged self-check failed with exit code $($selfCheckCode):`n$detail"
}

Write-Host "Running packaged smoke test..."
$smokeCode = Invoke-Packaged "--smoke-test"
if ($smokeCode -ne 0) { throw "Packaged smoke test failed with exit code $smokeCode." }

$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "Built $exe ($size MB). Packaged self-check and smoke test passed."
