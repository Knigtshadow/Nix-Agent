param(
    [switch]$InstallStartup
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BridgePy = Join-Path $Root "scripts\pc_drive_bridge.py"

$Old = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match "pc_drive_bridge\.py" }
foreach ($p in $Old) {
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } catch {}
}

$PyW = if (Get-Command pythonw -ErrorAction SilentlyContinue) { "pythonw" } else { "python" }
Start-Process -FilePath $PyW -ArgumentList "`"$BridgePy`"" -WorkingDirectory $Root -WindowStyle Hidden
Start-Sleep -Seconds 2

if ($InstallStartup) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $BatPath = Join-Path $StartupDir "OrionAgent2-DriveBridge.bat"
    $BatContent = "@echo off`r`nstart `"`" /min pythonw `"$BridgePy`"`r`n"
    Set-Content -Path $BatPath -Value $BatContent -Encoding ASCII
}
Write-Host "PC Drive Bridge running silently via $PyW (zero CMD windows)." -ForegroundColor Green
