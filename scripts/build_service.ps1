<#
.SYNOPSIS
Build the WNDownloader Python sidecar with PyInstaller and stage it for Tauri.

.DESCRIPTION
Cleans previous output, builds the onedir bundle from service/pyinstaller.spec,
verifies the handshake, /api/health, authentication, and graceful shutdown with
scripts/smoke_service.py (failing when startup exceeds -StartupLimitSeconds),
and stages the result under desktop/src-tauri/resources/service/.

Requires the project virtual environment with the build extra installed:
    uv sync --extra dev --extra build
#>
[CmdletBinding()]
param(
    [double]$StartupLimitSeconds = 10.0,
    [switch]$SkipStage
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python virtual environment not found at $Python. Run 'uv sync --extra dev --extra build' first."
}

$BuildRoot = Join-Path $Root "build\service"
$DistDir = Join-Path $BuildRoot "dist"
$WorkDir = Join-Path $BuildRoot "pyinstaller"
$SpecPath = Join-Path $Root "service\pyinstaller.spec"
$SmokeScript = Join-Path $PSScriptRoot "smoke_service.py"
$StageDir = Join-Path $Root "desktop\src-tauri\resources\service"
$ReportPath = Join-Path $BuildRoot "artifact.json"

& $Python -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is not installed in the project venv. Run 'uv sync --extra build' (or pip install -e '.[build]')."
}

Write-Host "Cleaning previous service build output..."
foreach ($Target in @($BuildRoot, $StageDir)) {
    if (Test-Path -LiteralPath $Target) {
        Remove-Item -LiteralPath $Target -Recurse -Force
    }
}
New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null

Write-Host "Building the service sidecar with PyInstaller..."
Push-Location $Root
try {
    & $Python -m PyInstaller --noconfirm --clean --distpath $DistDir --workpath $WorkDir $SpecPath
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}

$BuiltDir = Join-Path $DistDir "wndownloader-service"
$BuiltExe = Join-Path $BuiltDir "wndownloader-service.exe"
if (-not (Test-Path -LiteralPath $BuiltExe)) {
    throw "PyInstaller did not produce $BuiltExe."
}

Write-Host "Verifying the built service handshake and /api/health..."
& $Python $SmokeScript --exe $BuiltExe --startup-limit $StartupLimitSeconds --report $ReportPath
if ($LASTEXITCODE -ne 0) {
    throw "Service smoke test failed for $BuiltExe."
}

if (-not $SkipStage) {
    Write-Host "Staging the service sidecar into desktop/src-tauri/resources/service..."
    New-Item -ItemType Directory -Force -Path $StageDir | Out-Null
    Copy-Item -Path (Join-Path $BuiltDir "*") -Destination $StageDir -Recurse -Force
    $StagedExe = Join-Path $StageDir "wndownloader-service.exe"
    if (-not (Test-Path -LiteralPath $StagedExe)) {
        throw "Staging did not produce $StagedExe."
    }
    Write-Host "Verifying the staged service handshake and /api/health..."
    & $Python $SmokeScript --exe $StagedExe --startup-limit $StartupLimitSeconds --report $ReportPath
    if ($LASTEXITCODE -ne 0) {
        throw "Service smoke test failed for the staged executable $StagedExe."
    }
}

$Report = Get-Content -LiteralPath $ReportPath -Raw | ConvertFrom-Json
$SizeMiB = [math]::Round($Report.artifact_bytes / 1MB, 1)
Write-Host ("Service sidecar ready: {0} ({1} MiB in {2} files), startup {3}s, version {4}" -f $Report.exe, $SizeMiB, $Report.artifact_files, $Report.startup_seconds, $Report.version)
if (-not $SkipStage) {
    Write-Host "Staged at $StageDir"
}
