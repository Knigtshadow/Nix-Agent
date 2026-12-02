<#
.SYNOPSIS
    Nix-Agent-2 Windows PC Backend v2.0 Wiring, Verification & Auto-Start Script
.DESCRIPTION
    Verifies all 42+ ADK 2.0 backend modules mirrored via Google Drive for Desktop,
    rebuilds the local updater manifest, restarts tools/server.py on port 8081
    (Electron desktop port), and runs live HTTP + ADK 2.0 statistical health checks.
    Leaves frontend/ 100% untouched.
#>
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
Write-Host "=== Nix-Agent-2 PC Backend v2.0 Wiring ===" -ForegroundColor Cyan
Write-Host "Project Root: $Root"

# 1. Verify Python 3 availability
$PyCmd = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py -3" } else { throw "Python 3 not found in PATH." }

# 2. Syntax-check all backend Python modules (tools/ + agent/adk_engine/)
Write-Host "`n[1/5] Compiling & verifying all ADK 2.0 backend modules..." -ForegroundColor Yellow
$CompileCode = @"
import py_compile, sys
from pathlib import Path
root = Path(r'$Root')
targets = [root / 'tools' / 'server.py', root / 'tools' / 'updater.py']
adk = root / 'agent' / 'adk_engine'
if adk.is_dir():
    targets.extend(p for p in sorted(adk.rglob('*.py')) if '__pycache__' not in p.parts)
checked = 0
for t in targets:
    if t.is_file():
        py_compile.compile(str(t), doraise=True)
        checked += 1
print(f'py_compile PASS: {checked} backend Python files verified.')
"@
Invoke-Expression "$PyCmd -c `"$($CompileCode -replace '"', '\"')`""

# 3. Run ADK 2.0 AgentEvaluator statistical self-check (Termux/PC safe)
Write-Host "`n[2/5] Running ADK 2.0 Statistical Benchmark & Provider Parity Check..." -ForegroundColor Yellow
$EvalCode = @"
import sys, json
sys.path.insert(0, r'$Root\agent')
from adk_engine import AgentEvaluator, adk_brain_status
rep = AgentEvaluator(r'$Root').run_builtin_statistical_benchmark()
print('IPI Security F1:', rep['ipi_security']['f1'], '| Parallel Fan-Out:', str(rep['parallel_tool_fanout']['speedup_x']) + 'x', '| Eval Pass Rate:', str(int(rep['adk_trajectory_eval']['pass_rate']*100)) + '%')
st = adk_brain_status()
print('Google Persistent Models:', len(st['google_persistent_agent']['models']), '| Nous Portal Models:', len(st['nous_portal']['models']), '| Active Backend:', st['active_backend'])
"@
Invoke-Expression "$PyCmd -c `"$($EvalCode -replace '"', '\"')`""

# 4. Refresh local updater manifest so updater.py tracks all 42+ ADK modules & frontend
Write-Host "`n[3/5] Updating local package manifest (tools/updater.py)..." -ForegroundColor Yellow
try {
    Invoke-Expression "$PyCmd `"$Root\tools\updater.py`" manifest | Out-Null"
    Write-Host "Updater manifest refreshed cleanly." -ForegroundColor Green
} catch {
    Write-Host "Updater manifest note: $_" -ForegroundColor DarkYellow
}

# 5. Restart tools/server.py on port 8081 (Electron desktop app port)
Write-Host "`n[4/5] Starting Nix-Agent-2 Backend Server on http://127.0.0.1:8081 ..." -ForegroundColor Yellow
$Existing = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match "tools[\\/]+server\.py" }
foreach ($p in $Existing) {
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue } catch {}
}
$env:NIX_HOST = "0.0.0.0"
$env:NIX_PORT = "8081"
$env:NIX_WORKSPACE = $Root
$env:NIX_AUTO_PULL_UPDATES = "1"
Start-Process -FilePath "python" -ArgumentList "-u", "`"$Root\tools\server.py`"" -WorkingDirectory $Root -WindowStyle Hidden

# Wait for /api/health
$Ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 400
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:8081/api/health" -TimeoutSec 2
        if ($h.server -eq "ok") { $Ready = $true; break }
    } catch {}
}
if (-not $Ready) {
    throw "Backend server did not respond on http://127.0.0.1:8081/api/health within 12s. Check server.log."
}

# 6. Live HTTP Integration Probe across all new ADK 2.0 endpoints
Write-Host "`n[5/5] Verifying live Desktop API endpoints..." -ForegroundColor Yellow
foreach ($ep in @("/api/health", "/api/adk/status", "/api/adk/brain/status", "/api/adk/telemetry/stats", "/api/adk/eval/run")) {
    $resp = Invoke-RestMethod -Uri ("http://127.0.0.1:8081" + $ep) -TimeoutSec 10
    Write-Host ("  OK  {0}" -f $ep) -ForegroundColor Green
}

Write-Host "`n=== Nix-Agent-2 PC Backend v2.0 is LIVE & WIRED on http://127.0.0.1:8081 ===" -ForegroundColor Cyan
Write-Host "You can now launch your Electron desktop app; it will attach automatically and auto-reload on future backend updates."
