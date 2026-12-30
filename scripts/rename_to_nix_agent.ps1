# Run as Administrator to cleanly rename Nix-Agent-2 -> Nix Agent with zero breakage
# (Stops GeminiAgentService briefly, renames folder, creates Nix-Agent-2 junction, updates mcp_config.json, restarts service)
$ErrorActionPreference = "Stop"

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Requesting Administrator elevation..."
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit 0
}

$old = "D:\AI projects\Nix-Agent-2"
$new = "D:\AI projects\Nix Agent"

Write-Host "1. Stopping GeminiAgentService & nix_mcp..."
Stop-Service -Name "GeminiAgentService" -Force -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'nix_mcp' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 1

Write-Host "2. Renaming folder & creating zero-breakage junction..."
attrib -r -s "$old" 2>$null
Rename-Item -LiteralPath $old -NewName "Nix Agent"
cmd /c "mklink /J `"$old`" `"$new`""

Write-Host "3. Updating desktop.ini icon & display name..."
$ini = Join-Path $new "desktop.ini"
attrib -s -h "$ini" 2>$null
@"
[.ShellClassInfo]
LocalizedResourceName=Nix Agent
IconResource=D:\AI projects\Nix Agent\assets\nix-logo.ico,0
IconFile=D:\AI projects\Nix Agent\assets\nix-logo.ico
IconIndex=0
"@ | Set-Content -LiteralPath $ini -Encoding ASCII
attrib +s +h "$ini"
attrib +r "$new"

Write-Host "4. Updating global mcp_config.json..."
$mcp = "C:\Users\amr22\.gemini\config\mcp_config.json"
if (Test-Path -LiteralPath $mcp) {
    $raw = Get-Content -LiteralPath $mcp -Raw
    $updated = $raw -replace 'Nix-Agent-2', 'Nix Agent'
    $null = $updated | ConvertFrom-Json
    Set-Content -LiteralPath $mcp -Value $updated -Encoding UTF8
}

Write-Host "5. Restarting GeminiAgentService..."
Start-Service -Name "GeminiAgentService" -ErrorAction SilentlyContinue
Write-Host "DONE! Nix-Agent-2 is now renamed to 'Nix Agent' with a safety junction at Nix-Agent-2."
Pause
