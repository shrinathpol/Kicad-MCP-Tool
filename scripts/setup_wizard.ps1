<#
.SYNOPSIS
One-click Windows setup wizard for KiCad MCP AI Assistant.
Creates .venv, installs dependencies, configures Ollama (4 GB VRAM),
installs KiCad 10 plugin + Desktop/Start Menu launcher (starts ONLY with KiCad),
and runs a full health check.
#>
[CmdletBinding()]
param(
    [switch]$SkipModelPull,
    [switch]$InstallFreerouting
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Write-Step([string]$Step, [string]$Msg) {
    Write-Host "`n[$Step] $Msg" -ForegroundColor Cyan
}

Write-Step "1/6" "Checking Python & virtual environment (.venv)..."
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    $SysPython = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $SysPython) {
        throw "Python 3.10+ was not found on PATH. Install Python from https://www.python.org/downloads/ and re-run install.bat."
    }
    Write-Host "Creating .venv with $SysPython ..."
    & $SysPython -m venv .venv
}
& $VenvPython --version

Write-Step "2/6" "Installing KiCad MCP package & dependencies..."
& $VenvPython -m pip install --upgrade pip --quiet
& $VenvPython -m pip install -e . pypdfium2 pillow --quiet
Write-Host "Dependencies installed cleanly." -ForegroundColor Green

Write-Step "3/6" "Installing KiCad 10 ActionPlugin & Desktop/Start Menu launcher..."
& $VenvPython -c "import json; from kicad_mcp.setup_check import install_kicad_plugin_and_shortcuts; print(json.dumps(install_kicad_plugin_and_shortcuts(), indent=2))"

Write-Step "4/6" "Configuring local Ollama (4 GB VRAM tuning + kicad-offline)..."
$OllamaExe = (Get-Command ollama -ErrorAction SilentlyContinue).Source
if ($OllamaExe) {
    setx OLLAMA_FLASH_ATTENTION "1" | Out-Null
    setx OLLAMA_KV_CACHE_TYPE "q8_0" | Out-Null
    setx OLLAMA_MAX_LOADED_MODELS "1" | Out-Null
    setx OLLAMA_KEEP_ALIVE "5m" | Out-Null
    if (-not $SkipModelPull) {
        Write-Host "Pulling qwen3.5:2b (skipped automatically if already downloaded)..."
        ollama pull qwen3.5:2b
    }
    $Modelfile = Join-Path $RepoRoot "models\Modelfile.kicad-offline"
    if (Test-Path $Modelfile) {
        ollama create kicad-offline -f $Modelfile
    }
} else {
    Write-Host "Ollama not detected on PATH. You can install Ollama (https://ollama.com) for offline AI, or configure OpenAI/Gemini/Claude in Settings." -ForegroundColor Yellow
}

if ($InstallFreerouting) {
    Write-Step "5/6" "Downloading offline Freerouting JAR..."
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $RepoRoot "scripts\install_freerouting.ps1")
} else {
    Write-Step "5/6" "Skipping optional Freerouting download (run with -InstallFreerouting to add)."
}

Write-Step "6/6" "Running final system health check..."
& $VenvPython -m kicad_mcp.setup_check

Write-Host "`nSetup complete!" -ForegroundColor Green
Write-Host "Double-click 'KiCad 10 + AI Assistant' on your Desktop to launch KiCad with the floating AI bubble." -ForegroundColor Green
Write-Host "Tip: Inside KiCad 10, enable 'Preferences -> Plugins -> Enable KiCad API' for live in-memory IPC editing." -ForegroundColor Yellow
