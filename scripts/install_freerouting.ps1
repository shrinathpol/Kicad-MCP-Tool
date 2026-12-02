<#
.SYNOPSIS
Download the latest official Freerouting JAR into .\tools\ for 100% offline
local PCB autorouting via run_local_autorouter.
#>
[CmdletBinding()]
param(
    [string]$OutDir = "tools"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$TargetDir = Join-Path $RepoRoot $OutDir
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

Write-Host "Fetching latest Freerouting release metadata from GitHub..." -ForegroundColor Cyan
$Release = Invoke-RestMethod -Uri "https://api.github.com/repos/freerouting/freerouting/releases/latest" -Headers @{ "User-Agent" = "kicad-mcp" }
$JarAsset = $Release.assets | Where-Object { $_.name -like "freerouting-*.jar" } | Select-Object -First 1
if (-not $JarAsset) {
    throw "No freerouting-*.jar asset found in release $($Release.tag_name)."
}

$OutFile = Join-Path $TargetDir $JarAsset.name
Write-Host "Downloading $($JarAsset.name) -> $OutFile ..." -ForegroundColor Cyan
Invoke-WebRequest -Uri $JarAsset.browser_download_url -OutFile $OutFile
Write-Host "Downloaded $OutFile ($([math]::Round((Get-Item $OutFile).Length / 1MB, 2)) MB)." -ForegroundColor Green
Write-Host "Note: Freerouting 2.x requires Java 21 JRE (winget install EclipseAdoptium.Temurin.21.JRE)." -ForegroundColor Yellow
