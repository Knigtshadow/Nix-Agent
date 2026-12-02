$ErrorActionPreference = "Continue"
$Root = "D:\AI projects\Nix-Agent-2"
$BridgePy = Join-Path $Root "scripts\pc_drive_bridge.py"
$DriveId = "1q2hczmoS6X6pP8F39yHborrO44XGIUdK"
$RcloneConf = (Get-ChildItem "C:\Users\*\AppData\Roaming\rclone\rclone.conf" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName

if ($RcloneConf) {
    cmd /c "rclone copyto gdrive:scripts/pc_drive_bridge.py `"$BridgePy`" --config `"$RcloneConf`" --drive-root-folder-id $DriveId >nul 2>&1"
}

# Cleanly restart ONLY the single NSSM GeminiAgentService (stops any stray duplicate bridge processes too)
Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile", "-Command", "Start-Sleep -Seconds 2; Stop-Service GeminiAgentService -Force -ErrorAction SilentlyContinue; Get-CimInstance Win32_Process -Filter `"Name LIKE 'python%'`" | Where-Object { `$_.CommandLine -match 'pc_drive_bridge\.py' } | ForEach-Object { Stop-Process -Id `$_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep -Seconds 1; Start-Service GeminiAgentService"
Write-Host "Scheduled clean single-instance v6 restart of GeminiAgentService."
exit 0
