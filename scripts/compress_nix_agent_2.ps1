<#
.SYNOPSIS
  Creates a maximum-compression .tar.xz (LZMA2) archive of Nix-Agent-2 on Katana271.
.DESCRIPTION
  Runs locally against D:\AI projects\Nix-Agent-2 (or a custom -SourceDir),
  using multi-threaded LZMA2 (-9e) via 7-Zip if installed or Windows built-in tar.exe.
  Verifies archive integrity and prints before/after size and compression ratio.
.EXAMPLE
  .\scripts\compress_nix_agent_2.ps1
  .\scripts\compress_nix_agent_2.ps1 -SourceOnly
#>
[CmdletBinding()]
param(
    [string]$SourceDir = "D:\AI projects\Nix-Agent-2",
    [string]$OutputDir = "D:\AI projects",
    [switch]$SourceOnly
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $SourceDir)) {
    throw "Source directory not found: $SourceDir"
}

$resolvedSrc = (Resolve-Path -LiteralPath $SourceDir).Path
$parentDir   = Split-Path -Parent $resolvedSrc
$folderName  = Split-Path -Leaf $resolvedSrc
$stamp       = Get-Date -Format "yyyyMMdd-HHmmss"
$modeTag     = if ($SourceOnly) { "source" } else { "full" }
$outFile     = Join-Path $OutputDir "$folderName-$modeTag-$stamp.tar.xz"

Write-Host "Scanning $resolvedSrc ..." -ForegroundColor Cyan
$excludes = if ($SourceOnly) {
    @("node_modules", "electron-runtime", "dist", "__pycache__", ".pytest_cache", "archive", "*.apk", "*.log")
} else {
    @("__pycache__", ".pytest_cache")
}

$srcBytes = (Get-ChildItem -LiteralPath $resolvedSrc -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
$srcMB = [math]::Round($srcBytes / 1MB, 2)
Write-Host "Source size: $srcMB MB | Output: $outFile" -ForegroundColor Cyan

$sevenZip = Get-Command "7z.exe" -ErrorAction SilentlyContinue
if (-not $sevenZip -and (Test-Path "C:\Program Files\7-Zip\7z.exe")) {
    $sevenZip = Get-Item "C:\Program Files\7-Zip\7z.exe"
}

$tarArgs = @("-cf")
$excludeArgs = @()
foreach ($ex in $excludes) {
    $excludeArgs += "--exclude=$ex"
}

if ($sevenZip) {
    $tmpTar = Join-Path $env:TEMP "$folderName-$modeTag-$stamp.tar"
    try {
        Write-Host "Packing tar stream..." -ForegroundColor Yellow
        & tar.exe @excludeArgs -cf $tmpTar -C $parentDir $folderName
        if ($LASTEXITCODE -ne 0) { throw "tar.exe failed with exit code $LASTEXITCODE" }

        Write-Host "Compressing with 7-Zip LZMA2 Ultra (-mx=9, multi-threaded)..." -ForegroundColor Yellow
        & $sevenZip.FullName a -txz -mx=9 -mmt=on $outFile $tmpTar | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "7z.exe failed with exit code $LASTEXITCODE" }
    } finally {
        if (Test-Path -LiteralPath $tmpTar) { Remove-Item -LiteralPath $tmpTar -Force }
    }
} else {
    Write-Host "Compressing with built-in tar.exe (LZMA2 level 9)..." -ForegroundColor Yellow
    $env:XZ_OPT = "-9 -T0"
    & tar.exe @excludeArgs -cJf $outFile -C $parentDir $folderName
    if ($LASTEXITCODE -ne 0) { throw "tar.exe failed with exit code $LASTEXITCODE" }
}

Write-Host "Verifying archive integrity..." -ForegroundColor Cyan
& tar.exe -tJf $outFile | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Archive verification failed!" }

$outBytes = (Get-Item -LiteralPath $outFile).Length
$outMB    = [math]::Round($outBytes / 1MB, 2)
$ratio    = if ($srcBytes -gt 0) { [math]::Round((1 - ($outBytes / $srcBytes)) * 100, 1) } else { 0 }

Write-Host ""
Write-Host "Done! Archive verified:" -ForegroundColor Green
Write-Host "  File  : $outFile"
Write-Host "  Before: $srcMB MB"
Write-Host "  After : $outMB MB ($ratio% reduction)"
