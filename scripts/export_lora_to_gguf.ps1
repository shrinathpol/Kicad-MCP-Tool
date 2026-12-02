<#
.SYNOPSIS
Export a trained PEFT LoRA adapter (models\kicad-adapter) to GGUF and attach it
to Ollama's kicad-offline model (Path A: dynamic ADAPTER, or Path B: CPU FP16 merge + Q4_K_M).
#>
[CmdletBinding()]
param(
    [ValidateSet("lora_adapter", "full_merge")]
    [string]$Mode = "lora_adapter",
    [string]$AdapterDir = "models\kicad-adapter",
    [string]$LlamaCppDir = "",
    [string]$BaseModel = "qwen3.5:2b",
    [string]$TargetModel = "kicad-offline"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$AdapterPath = Join-Path $RepoRoot $AdapterDir

if (-not (Test-Path $AdapterPath)) {
    throw "PEFT adapter directory not found: $AdapterPath"
}

if (-not $LlamaCppDir) {
    Write-Host "Pass -LlamaCppDir <path-to-llama.cpp> containing convert_lora_to_gguf.py." -ForegroundColor Yellow
    Write-Host "Example (Path A - fastest):" -ForegroundColor Cyan
    Write-Host "  python <llama.cpp>\convert_lora_to_gguf.py `"$AdapterPath`" --outfile `"$RepoRoot\models\kicad-lora-f16.gguf`" --outtype f16"
    Write-Host "  # Then add 'ADAPTER ./kicad-lora-f16.gguf' to models\Modelfile.kicad-offline and run:"
    Write-Host "  ollama create $TargetModel -f `"$RepoRoot\models\Modelfile.kicad-offline`""
    exit 0
}

$ConvertLora = Join-Path $LlamaCppDir "convert_lora_to_gguf.py"
if (-not (Test-Path $ConvertLora)) {
    throw "convert_lora_to_gguf.py not found in $LlamaCppDir"
}

$OutGguf = Join-Path $RepoRoot "models\kicad-lora-f16.gguf"
Write-Host "[1/2] Converting PEFT adapter to GGUF ($OutGguf)..." -ForegroundColor Cyan
& "$RepoRoot\.venv\Scripts\python.exe" $ConvertLora $AdapterPath --outfile $OutGguf --outtype f16

Write-Host "[2/2] Done! Add 'ADAPTER ./kicad-lora-f16.gguf' under 'FROM $BaseModel' in models\Modelfile.kicad-offline and run:" -ForegroundColor Green
Write-Host "  ollama create $TargetModel -f `"$RepoRoot\models\Modelfile.kicad-offline`"" -ForegroundColor Green
