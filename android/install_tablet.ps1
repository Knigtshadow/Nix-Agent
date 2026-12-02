# Install/reinstall the Nix Agent 2 APK on the Android tablet over ADB.
# The tablet is discovered automatically through ADB mDNS (wireless debugging)
# or can be addressed explicitly with -Serial.
param(
  [string]$ApkPath = (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) '..\Nix-Agent.apk'),
  [string]$Serial = 'adb-R5GYB13J4YE-npEL7O._adb-tls-connect._tcp'
)

$ErrorActionPreference = 'Stop'
$adb = (Get-Command adb -ErrorAction SilentlyContinue).Source
if (-not $adb) { throw 'adb not found in PATH (Android platform-tools).' }

& $adb start-server | Out-Null
$devices = (& $adb devices -l) -join "`n"

if (-not $Serial) {
  $match = [regex]::Match($devices, '(?m)^(\S+)\s+device[^\r\n]*product:gts10fe')
  if (-not $match.Success) { throw "No wireless tablet found. `n$devices" }
  $Serial = $match.Groups[1].Value
}

if ($devices -notmatch [regex]::Escape($Serial)) {
  Write-Host "Device not attached yet; waiting for mDNS discovery: $Serial"
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    $devices = (& $adb devices -l) -join "`n"
    if ($devices -match [regex]::Escape($Serial)) { break }
  }
}
if ($devices -notmatch [regex]::Escape($Serial)) { throw "Tablet $Serial not reachable.`n$devices" }

if (-not (Test-Path $ApkPath)) { throw "APK not found: $ApkPath" }

Write-Host "Installing $ApkPath -> $Serial"
& $adb -s $Serial install -r $ApkPath
if ($LASTEXITCODE -ne 0) {
  # Signature change (e.g. fresh keystore) requires removing the old package.
  Write-Host 'Signature mismatch - removing previous package and retrying.'
  & $adb -s $Serial uninstall com.nixagent.app | Out-Null
  & $adb -s $Serial install $ApkPath
}
if ($LASTEXITCODE -ne 0) { throw 'APK install failed.' }

Write-Host 'Launching Nix Agent…'
& $adb -s $Serial shell monkey -p com.nixagent.app -c android.intent.category.LAUNCHER 1 | Out-Null
Write-Host 'Done. The app loads the UI from the workbench server at http://192.168.100.114:8081/'
