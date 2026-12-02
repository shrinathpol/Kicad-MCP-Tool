<#
.SYNOPSIS
Build standalone KiCad-AI-Assistant.exe (PyInstaller) and compile the
Windows Setup Wizard installer (KiCad-AI-Assistant-Setup-0.2.0.exe via Inno Setup 6).
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Spec = Join-Path $RepoRoot "installer\kicad_ai_assistant.spec"
$Iss = Join-Path $RepoRoot "installer\kicad_ai_setup.iss"

Write-Host "[1/2] Building standalone KiCad-AI-Assistant.exe with PyInstaller..." -ForegroundColor Cyan
& $VenvPy -m PyInstaller --noconfirm --clean $Spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed with exit code $LASTEXITCODE." }

$IsccCandidates = @(
    (Get-Command ISCC -ErrorAction SilentlyContinue).Source,
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

$Iscc = $IsccCandidates | Select-Object -First 1
if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install via: winget install JRSoftware.InnoSetup"
}

Write-Host "[2/2] Compiling Windows Setup Installer with $Iscc ..." -ForegroundColor Cyan
& $Iscc $Iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed with exit code $LASTEXITCODE." }

$SetupExe = Get-ChildItem (Join-Path $RepoRoot "dist\installer") -Filter "KiCad-AI-Assistant-Setup-*.exe" | Select-Object -First 1
Write-Host "`nBuilt Windows Installer:" -ForegroundColor Green
Write-Host "  $($SetupExe.FullName) ($([math]::Round($SetupExe.Length / 1MB, 2)) MB)" -ForegroundColor Green
