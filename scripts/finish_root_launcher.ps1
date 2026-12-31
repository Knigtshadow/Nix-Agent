$ErrorActionPreference = "Continue"
$Root = "D:\AI projects\Orion"
$ArchiveDir = Join-Path $Root "archive"
New-Item -ItemType Directory -Force $ArchiveDir | Out-Null

# 1. Move old backup_python_ui_20261126_221331 into archive/
$OldBak = Join-Path $Root "backup_python_ui_20261126_221331"
$MovedBak = $false
if (Test-Path $OldBak) {
    Move-Item -Path $OldBak -Destination (Join-Path $ArchiveDir "backup_python_ui_20261126_221331") -Force
    $MovedBak = $true
}

# 2. Place windowless 1-click launcher ("Launch Orion.vbs") right in main folder (zero CMD flash)
$VbsLauncher = Join-Path $Root "Launch Orion.vbs"
$PsLauncher = Join-Path $Root "scripts\launch_orion_frontend.ps1"
$VbsBody = "Set WshShell = CreateObject(`"WScript.Shell`")`r`nWshShell.CurrentDirectory = `"$Root`"`r`nWshShell.Run `"powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"`"$PsLauncher`"`"`", 0, False`r`n"
Set-Content -Path $VbsLauncher -Value $VbsBody -Encoding ASCII

# 3. Also create a native Windows Shortcut ("Orion.lnk") in main folder pointing to the silent launcher
$LnkPath = Join-Path $Root "Orion.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Sc = $Wsh.CreateShortcut($LnkPath)
$Sc.TargetPath = "wscript.exe"
$Sc.Arguments = "`"$VbsLauncher`""
$Sc.WorkingDirectory = $Root
$Sc.Description = "Launch Orion Desktop App (Zero CMD)"
$IcoPath = Join-Path $Root "assets\orion-logo.ico"
if (Test-Path $IcoPath) { $Sc.IconLocation = "$IcoPath,0" }
$Sc.Save()

$Out = [ordered]@{
    ok = $true
    moved_old_backup = $MovedBak
    launcher_vbs = (Test-Path $VbsLauncher)
    launcher_shortcut = (Test-Path $LnkPath)
    icon_applied = (Test-Path $IcoPath)
}
$Out | ConvertTo-Json -Depth 3
exit 0
