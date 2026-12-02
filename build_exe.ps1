<#
.SYNOPSIS
Build the standalone PySide6 KiCadAI.exe (--onedir) and optional Inno Setup Windows installer.
#>
[CmdletBinding()]
param(
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Spec = Join-Path $RepoRoot "KiCadAI.spec"

Write-Host "[1/2] Building standalone KiCadAI.exe (PySide6 + Copper Trace & Spark Core icon)..." -ForegroundColor Cyan
& $VenvPy -m PyInstaller --noconfirm --clean $Spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed with exit code $LASTEXITCODE." }

$ExePath = Join-Path $RepoRoot "dist\KiCadAI\KiCadAI.exe"
if (-not (Test-Path $ExePath)) { throw "Expected EXE not found: $ExePath" }
Write-Host "Built standalone EXE: $ExePath" -ForegroundColor Green

if (-not $SkipInstaller) {
    $Iscc = @(
        (Get-Command ISCC -ErrorAction SilentlyContinue).Source,
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

    if ($Iscc) {
        Write-Host "[2/2] Compiling Windows Setup Installer via $Iscc ..." -ForegroundColor Cyan
        & $Iscc (Join-Path $RepoRoot "installer\kicad_ai_setup.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed with exit code $LASTEXITCODE." }
    } else {
        Write-Host "[2/2] Inno Setup 6 not found; skipping Setup.exe." -ForegroundColor Yellow
    }
}
