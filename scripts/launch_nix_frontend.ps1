<#
.SYNOPSIS
    Launches the real Nix Agent 2 Frontend Desktop Window (http://127.0.0.1:8081/)
    instead of Antigravity (Nix.exe -> dist/main.js).
#>
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Url = "http://127.0.0.1:8082/"

# 1. Verify backend is serving the real Nix Agent frontend on 127.0.0.1:8081
$resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
$titleMatch = if ($resp.Content -match "<title>(.*?)</title>") { $Matches[1] } else { "unknown" }
Write-Host "Verified Frontend HTTP $($resp.StatusCode) | Title: $titleMatch"

# 2. Launch standalone native desktop app window (Chrome or Edge --app mode, zero browser tabs/chrome)
$AppBrowsers = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LocalAppData\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
)
$Browser = $AppBrowsers | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($Browser) {
    Start-Process -FilePath $Browser -ArgumentList "--app=$Url", "--window-size=1380,860", "--new-window"
    Write-Host "Opened Nix Agent 2 Frontend standalone window via: $Browser"
} else {
    Start-Process $Url
    Write-Host "Opened Nix Agent 2 Frontend via default browser: $Url"
}

# 3. Create a permanent 1-click desktop launcher bat in project root so you don't hit Nix.exe (Antigravity)
$BatPath = Join-Path $Root "Open_Nix_Agent_2_Frontend.bat"
$Bat = "@echo off`r`npowershell -ExecutionPolicy Bypass -File `"%~dp0scripts\launch_nix_frontend.ps1`"`r`n"
Set-Content -Path $BatPath -Value $Bat -Encoding ASCII
Write-Host "Created 1-click launcher: $BatPath"
