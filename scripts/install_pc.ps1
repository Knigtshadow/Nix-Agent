# Orion — Windows PC Desktop App + Shared LAN Backend Installer
# Run from your Google Drive synced Orion folder:
#   powershell -ExecutionPolicy Bypass -File scripts\install_pc.ps1
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

Write-Host "`n=== Orion PC Desktop & Shared Backend Setup ===" -ForegroundColor Cyan
Write-Host "Project folder: $Root"

# 1. Verify Python
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ is required. Install Python from https://python.org and re-run."
}
$pyVer = python --version
Write-Host "[OK] $pyVer" -ForegroundColor Green

# 2. Verify syntax & run Tasks Agent E2E tests
python -m py_compile tools\server.py agent\adk_engine\gemini_tasks_gateway.py agent\adk_engine\ag_ui_adapter.py agent\adk_engine\__init__.py
Write-Host "[OK] Backend Python compile verified" -ForegroundColor Green
if (Test-Path "tools\test_gemini_tasks_e2e.py") {
    python tools\test_gemini_tasks_e2e.py
}

# 3. Open Windows Firewall TCP 8082 (Private network) so your Android tablet can connect
try {
    $rule = Get-NetFirewallRule -DisplayName "Orion LAN (8082)" -ErrorAction SilentlyContinue
    if (-not $rule) {
        New-NetFirewallRule -DisplayName "Orion LAN (8082)" -Direction Inbound -Protocol TCP -LocalPort 8082 -Action Allow -Profile Private | Out-Null
        Write-Host "[OK] Opened TCP port 8082 for Private LAN" -ForegroundColor Green
    } else {
        Write-Host "[OK] Firewall rule for port 8082 already exists" -ForegroundColor Green
    }
} catch {
    Write-Host "[!] Run PowerShell as Administrator once if your tablet cannot reach port 8082." -ForegroundColor Yellow
}

# 4. Create Desktop Shortcut for Orion Electron Desktop App
$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $Desktop "Orion.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Sc = $Wsh.CreateShortcut($ShortcutPath)
$Sc.TargetPath = Join-Path $Root "scripts\start_orion2_electron.cmd"
$Sc.WorkingDirectory = $Root
$Sc.Description = "Orion Desktop App (ADK + Local Tasks Agent)"
$Sc.Save()
Write-Host "[OK] Desktop shortcut created: $ShortcutPath" -ForegroundColor Green

# 5. Show LAN IP for Android Tablet APK
$LanIP = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.PrefixOrigin -ne "WellKnown" } | Select-Object -First 1 -ExpandProperty IPAddress)
Write-Host "`n=== Ready to Launch ===" -ForegroundColor Cyan
Write-Host "PC Desktop App : Double-click 'Orion' on your Desktop (or run scripts\start_orion2_electron.cmd)"
Write-Host "Background LAN : Run scripts\start_orion2.cmd (keeps backend alive for tablet even if Desktop window closes)"
if ($LanIP) {
    Write-Host "Tablet URL     : http://$LanIP:8082/" -ForegroundColor Green
    Write-Host "Tablet APK     : http://$LanIP:8082/Orion.apk" -ForegroundColor Green
}
