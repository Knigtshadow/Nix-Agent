<#
.SYNOPSIS
    Bulletproof installer for "Gemini Agent Service" (Service Name: GeminiAgentService).
    Fixes PowerShell 5.1 quote-escaping so NSSM stays Status=Running (never Paused),
    uses relative AppParameters ("-u scripts\pc_drive_bridge.py" — zero spaces/quotes),
    starts automatically on Windows boot, and runs with zero CMD windows.
#>
$ErrorActionPreference = "Continue"

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process powershell -Verb RunAs -ArgumentList "-ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit 0
}

$Root = "D:\AI projects\Nix-Agent-2"
$BridgePy = Join-Path $Root "scripts\pc_drive_bridge.py"
$LogDir = Join-Path $Root "logs"
$DriveId = "1q2hczmoS6X6pP8F39yHborrO44XGIUdK"
$SvcName = "GeminiAgentService"
$DisplayName = "Gemini Agent Service"
$Desc = "Nix-Agent-2 Always-On Silent Google Drive Bridge & Autonomous PC Agent Service"

New-Item -ItemType Directory -Force $LogDir | Out-Null

# 1. Locate user's rclone.conf so LocalSystem Windows Service has full Drive OAuth
$RcloneConf = ""
$cand = Get-ChildItem "C:\Users\*\AppData\Roaming\rclone\rclone.conf" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($cand) { $RcloneConf = $cand.FullName }

# 2. Pull latest fixed pc_drive_bridge.py
if ($RcloneConf) {
    cmd /c "rclone copyto gdrive:scripts/pc_drive_bridge.py `"$BridgePy`" --config `"$RcloneConf`" --drive-root-folder-id $DriveId >nul 2>&1"
}

# 3. Locate NSSM
$Nssm = (Get-Command nssm -ErrorAction SilentlyContinue).Source
if (-not $Nssm) {
    $Nssm = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\NSSM*\**\nssm.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
}
if (-not $Nssm) {
    winget install --id NSSM.NSSM -e --accept-source-agreements --accept-package-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    $Nssm = (Get-Command nssm -ErrorAction SilentlyContinue).Source
    if (-not $Nssm) {
        $Nssm = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\NSSM*\**\nssm.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
    }
}
if (-not $Nssm) { Write-Error "nssm.exe not found."; pause; exit 1 }

# 4. Resolve real python.exe (avoid WindowsApps stub!)
$PyExe = (Get-Command python -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch "WindowsApps" } | Select-Object -First 1).Source
if (-not $PyExe) {
    $PyExe = (Get-ChildItem "C:\Users\*\AppData\Local\Programs\Python\Python3*\python.exe", "C:\Python3*\python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
}
if (-not $PyExe) { $PyExe = (Get-Command python -ErrorAction SilentlyContinue).Source }
Write-Host "Using Python: $PyExe" -ForegroundColor Cyan

# 5. Stop & remove existing paused/broken service cleanly
& $Nssm stop $SvcName 2>$null | Out-Null
Start-Sleep -Seconds 1
& $Nssm remove $SvcName confirm 2>$null | Out-Null
Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match "pc_drive_bridge\.py" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# 6. Install fresh service using space-free relative path (AppDirectory = $Root)
& $Nssm install $SvcName $PyExe "-u" "scripts\pc_drive_bridge.py"
& $Nssm set $SvcName DisplayName $DisplayName
& $Nssm set $SvcName Description $Desc
& $Nssm set $SvcName AppDirectory $Root
& $Nssm set $SvcName AppParameters "-u scripts\pc_drive_bridge.py"
& $Nssm set $SvcName Start SERVICE_AUTO_START
& $Nssm set $SvcName AppExit Default Restart
& $Nssm set $SvcName AppRestartDelay 3000
& $Nssm set $SvcName AppStdout (Join-Path $LogDir "gemini_agent_service.log")
& $Nssm set $SvcName AppStderr (Join-Path $LogDir "gemini_agent_service_err.log")
& $Nssm set $SvcName AppRotateFiles 1

# Pass full Machine+User PATH + RCLONE_CONFIG so LocalSystem finds rclone, node, python, nvidia-smi
$FullPath = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
$EnvPairs = @(
    "NIX_WORKSPACE=$Root",
    "NIX_PORT=8081",
    "PYTHONUNBUFFERED=1",
    "PATH=$FullPath"
)
if ($RcloneConf) { $EnvPairs += "RCLONE_CONFIG=$RcloneConf" }
& $Nssm set $SvcName AppEnvironmentExtra $EnvPairs

# 7. Start service and verify it stays RUNNING for 5 full seconds
& $Nssm start $SvcName
Start-Sleep -Seconds 5
$svc = Get-Service -Name $SvcName
$svc | Format-Table Name, DisplayName, Status, StartType -AutoSize
if ($svc.Status -ne "Running") {
    Write-Host "Service did not stay Running. Last error log:" -ForegroundColor Red
    Get-Content (Join-Path $LogDir "gemini_agent_service_err.log") -Tail 25 -ErrorAction SilentlyContinue
    pause
} else {
    Write-Host "SUCCESS: GeminiAgentService is RUNNING cleanly with zero CMD windows!" -ForegroundColor Green
    Start-Sleep -Seconds 2
}
