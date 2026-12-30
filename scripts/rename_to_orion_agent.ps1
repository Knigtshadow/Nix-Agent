# Run as Administrator to cleanly rename Orion -> Orion with zero breakage
# (Stops GeminiAgentService briefly, renames folder, creates Orion junction, updates mcp_config.json, restarts service)
$ErrorActionPreference = "Stop"

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting Administrator elevation..."
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit 0
}

$old = "D:\AI projects\Orion"
$new = "D:\AI projects\Orion"

Write-Host "1. Stopping GeminiAgentService & orion_mcp..."
Stop-Service -Name "GeminiAgentService" -Force -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'orion_mcp' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 1

Write-Host "2. Renaming folder & creating zero-breakage junction..."
attrib -r -s "$old" 2>$null
Rename-Item -LiteralPath $old -NewName "Orion"
cmd /c "mklink /J `"$old`" `"$new`""

Write-Host "3. Updating desktop.ini icon & display name..."
$ini = Join-Path $new "desktop.ini"
attrib -s -h "$ini" 2>$null
@"
[.ShellClassInfo]
LocalizedResourceName=Orion
IconResource=D:\AI projects\Orion\assets\orion-logo.ico,0
IconFile=D:\AI projects\Orion\assets\orion-logo.ico
IconIndex=0
"@ | Set-Content -LiteralPath $ini -Encoding ASCII
attrib +s +h "$ini"
attrib +r "$new"

Write-Host "4. Updating global mcp_config.json..."
$mcp = "C:\Users\amr22\.gemini\config\mcp_config.json"
if (Test-Path -LiteralPath $mcp) {
    $raw = Get-Content -LiteralPath $mcp -Raw
    $updated = $raw -replace 'Orion', 'Orion'
    $null = $updated | ConvertFrom-Json
    Set-Content -LiteralPath $mcp -Value $updated -Encoding UTF8
}

Write-Host "5. Restarting GeminiAgentService..."
Start-Service -Name "GeminiAgentService" -ErrorAction SilentlyContinue
Write-Host "DONE! Orion is now renamed to 'Orion' with a safety junction at Orion."
Pause
