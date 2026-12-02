$ErrorActionPreference = "Continue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DriveId = "1q2hczmoS6X6pP8F39yHborrO44XGIUdK"
cmd /c "rclone copyto gdrive:scripts/reorganize_pc_project.py `"$Root\scripts\reorganize_pc_project.py`" --drive-root-folder-id $DriveId >nul 2>&1"
python "$Root\scripts\reorganize_pc_project.py"
exit 0
