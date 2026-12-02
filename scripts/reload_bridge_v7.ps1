$ErrorActionPreference = "Continue"
$Root = "D:\AI projects\Nix-Agent-2"
$BridgePy = Join-Path $Root "scripts\pc_drive_bridge.py"
$PolicyFile = Join-Path $Root "data\drive_bridge\bridge_policy.json"

# 1. Verify syntax of newly synced pc_drive_bridge.py v7
$pyCheck = & python -m py_compile $BridgePy 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Output (@{ ok = $false; error = "py_compile failed: $pyCheck" } | ConvertTo-Json -Compress)
    exit 1
}

# 2. Ensure bridge_policy.json has v7 + E:\
$policyObj = @{
    version = 7
    allowed_roots = @(
        "D:\AI projects",
        "C:\Users\amr22\Desktop",
        "C:\Users\amr22\Documents",
        "C:\Users\amr22\Downloads",
        "E:\"
    )
    max_read_bytes = 65536
    max_exec_timeout_sec = 120
}
New-Item -ItemType Directory -Force (Split-Path $PolicyFile) | Out-Null
$policyObj | ConvertTo-Json -Depth 4 | Set-Content -Path $PolicyFile -Encoding UTF8

# 3. Spawn silent detached restarter (2s delay so current command finishes cleanly)
$restartScript = @'
Start-Sleep -Seconds 2
Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match "pc_drive_bridge\.py" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
try {
    Restart-Service -Name "GeminiAgentService" -Force -ErrorAction Stop
} catch {
    $nssm = (Get-Command nssm -ErrorAction SilentlyContinue).Source
    if (-not $nssm) {
        $nssm = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\NSSM*\**\nssm.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
    }
    if ($nssm) {
        & $nssm restart GeminiAgentService | Out-Null
    }
}
'@
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($restartScript))
Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand $encoded" -WindowStyle Hidden

Write-Output (@{ ok = $true; version = 7; policy_updated = $true; restart_scheduled = $true } | ConvertTo-Json -Compress)
