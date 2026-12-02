<#
.SYNOPSIS
Configure Ollama for 4 GB VRAM GPUs (e.g., GTX 1650) and rebuild the local
kicad-offline model on qwen3.5:2b.
#>
[CmdletBinding()]
param(
    [string]$BaseModel = "qwen3.5:2b",
    [string]$TargetModel = "kicad-offline",
    [string]$KvCacheType = "q8_0",
    [switch]$SkipPull
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Modelfile = Join-Path $RepoRoot "models\Modelfile.kicad-offline"

Write-Host "[1/4] Setting 4 GB VRAM Ollama user environment variables..." -ForegroundColor Cyan
setx OLLAMA_FLASH_ATTENTION "1" | Out-Null
setx OLLAMA_KV_CACHE_TYPE $KvCacheType | Out-Null
setx OLLAMA_MAX_LOADED_MODELS "1" | Out-Null
setx OLLAMA_KEEP_ALIVE "5m" | Out-Null

$env:OLLAMA_FLASH_ATTENTION = "1"
$env:OLLAMA_KV_CACHE_TYPE = $KvCacheType
$env:OLLAMA_MAX_LOADED_MODELS = "1"
$env:OLLAMA_KEEP_ALIVE = "5m"

if (-not $SkipPull) {
    Write-Host "[2/4] Pulling $BaseModel from Ollama..." -ForegroundColor Cyan
    ollama pull $BaseModel
} else {
    Write-Host "[2/4] Skipping pull (-SkipPull)." -ForegroundColor Yellow
}

if (-not (Test-Path $Modelfile)) {
    throw "Modelfile not found at $Modelfile"
}

Write-Host "[3/4] Rebuilding $TargetModel from $Modelfile..." -ForegroundColor Cyan
ollama create $TargetModel -f $Modelfile

Write-Host "[4/4] Installed Ollama models:" -ForegroundColor Cyan
ollama list
Write-Host "Note: Restart the Ollama tray/service once so the new user env vars take effect." -ForegroundColor Green
