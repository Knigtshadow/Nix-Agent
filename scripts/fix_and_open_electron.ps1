$ErrorActionPreference = "Continue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DriveId = "1q2hczmoS6X6pP8F39yHborrO44XGIUdK"
Set-Location $Root

# 1. Pull updated package.json & electron/main.js from Drive (ignore rclone NOTICE on stderr)
cmd /c "rclone copyto gdrive:package.json `"$Root\package.json`" --drive-root-folder-id $DriveId >nul 2>&1"
cmd /c "rclone copyto gdrive:electron/main.js `"$Root\electron\main.js`" --drive-root-folder-id $DriveId >nul 2>&1"

# 2. Verify backend is serving Orion frontend on 127.0.0.1:8082
$resp = Invoke-WebRequest -Uri "http://127.0.0.1:8082/" -UseBasicParsing -TimeoutSec 5
$title = if ($resp.Content -match "<title>(.*?)</title>") { $Matches[1] } else { "Orion" }
Write-Host "Backend Frontend HTTP $($resp.StatusCode) | Title: $title"

# 3. Locate the Electron executable inside Orion (passing electron\main.js explicitly)
$MainJs = Join-Path $Root "electron\main.js"
$Candidates = @(
    (Join-Path $Root "electron-runtime\electron.exe"),
    (Join-Path $Root "electron-runtime\Orion.exe"),
    (Join-Path $Root "node_modules\electron\dist\electron.exe"),
    (Join-Path $Root "Orion.exe")
)
$ElecBin = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

if ($ElecBin) {
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "start", "`"Orion`"", "`"$ElecBin`"", "`"$MainJs`"" -WorkingDirectory $Root -WindowStyle Hidden
    Write-Host "Launched Electron cleanly: $ElecBin `"$MainJs`""
} else {
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "start", "`"Orion`"", "npx", "--no-install", "electron", "`"$MainJs`"" -WorkingDirectory $Root -WindowStyle Hidden
    Write-Host "Launched Electron via npx: electron `"$MainJs`""
}
exit 0
