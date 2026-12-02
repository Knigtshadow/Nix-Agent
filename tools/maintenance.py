"""Deep system maintenance check for Nix-Agent-2.

Research basis (Nov 2026): Microsoft's recommended order is DISM component-store
health before SFC file verification, then disk/SMART health, then event-log and
service/driver audits. Read-only checks are the default; explicit `fix=True`
applies only safe, reversible, project-local cleanups plus `ipconfig /flushdns`.
SFC/DISM *repairs* are never auto-applied â€” the report prints the exact admin
commands instead.

Stdlib only; calls PowerShell/cmd through subprocess on Windows.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PS = "powershell.exe" if os.name == "nt" else "pwsh"


def _run(cmd: list[str] | str, shell: bool = False, timeout: int = 60) -> tuple[int, str]:
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        p = subprocess.run(
            cmd, shell=shell, capture_output=True, text=True,
            timeout=timeout, creationflags=flags,
            encoding="utf-8", errors="replace",
        )
        return p.returncode, (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except Exception as e:
        return 1, str(e)


def _ps(script: str, timeout: int = 60) -> tuple[int, str]:
    return _run([PS, "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout)


def _item(name: str, ok: bool, detail: str, *, severity: str = "info",
          fix: str = "", slow: bool = False, ok_override: bool | None = None) -> dict:
    return {
        "name": name, "ok": bool(ok_override if ok_override is not None else ok), "detail": detail.strip()[:1400],
        "severity": severity, "fix": fix, "slow": slow,
    }


# --------------------------------------------------------------------------- #
# individual checks
# --------------------------------------------------------------------------- #
def _system() -> list[dict]:
    if os.name != "nt":
        return [_item("system", True, f"non-Windows host: {sys.platform}")]
    code, out = _ps(
        "$o=Get-CimInstance Win32_OperatingSystem;"
        "$c=Get-CimInstance Win32_ComputerSystem;"
        "Write-Output ('OS='+$o.Caption+' Build='+$o.BuildNumber);"
        "Write-Output ('UptimeHours='+[math]::Round(((Get-Date)-$o.LastBootUpTime).TotalHours,1));"
        "Write-Output ('RAMFreeGB='+[math]::Round($o.FreePhysicalMemory/1MB,2)+'/'+[math]::Round($c.TotalPhysicalMemory/1GB,2))"
    )
    return [_item("system", code == 0, out or "unavailable")]


def _disk() -> list[dict]:
    if os.name != "nt":
        return []
    code, out = _ps(
        "Get-PSDrive -PSProvider FileSystem | Where-Object {$_.Used -ne $null} | "
        "ForEach-Object { '{0}: free={1:N1}GB used={2:N1}GB' -f $_.Name,($_.Free/1GB),($_.Used/1GB) }"
    )
    disks = [_item("disk_space", code == 0, out or "unavailable",
                   severity="warn" if "free=0" in out else "info")]
    code2, out2 = _ps(
        "Get-PhysicalDisk | ForEach-Object { $_.FriendlyName+' :: '+$_.HealthStatus+' :: '+$_.MediaType }"
    )
    bad = [l for l in out2.splitlines() if l.strip() and "Unhealthy" not in l and "Healthy" not in l]
    disks.append(_item("disk_smart", code2 == 0, out2 or "unavailable",
                       ok_override=(code2 == 0 and not bad), severity="critical" if bad else "info"))
    return disks


def _windows_integrity(deep: bool) -> list[dict]:
    if os.name != "nt" or not deep:
        return []
    results = []
    code, out = _run(["dism.exe", "/Online", "/Cleanup-Image", "/CheckHealth"], timeout=300)
    results.append(_item(
        "dism_component_store", code in (0, 1), out, slow=True,
        ok_override=("No component store corruption detected" in out or "health" in out.lower() and "corrupt" not in out.lower()),
        severity="warn" if code not in (0, 1) else "info",
        fix="DISM /Online /Cleanup-Image /RestoreHealth  (run as Administrator)",
    ))
    code, out = _run(["sfc.exe", "/VERIFYONLY"], timeout=600)
    results.append(_item(
        "sfc_file_integrity", code == 0, out, slow=True,
        ok_override=("did not find any integrity violations" in out.lower() or code == 0),
        fix="sfc /scannow  (run as Administrator)",
    ))
    return results


def _event_logs() -> list[dict]:
    if os.name != "nt":
        return []
    code, out = _ps(
        "$e=Get-WinEvent -FilterHashtable "
        "@{LogName=@('System','Application');Level=@(1,2);StartTime=(Get-Date).AddHours(-24)} "
        "-MaxEvents 40 -ErrorAction SilentlyContinue; "
        "if($e){$e | Group-Object ProviderName,Id | Sort-Object Count -Descending | "
        "Select-Object -First 8 | ForEach-Object { \"$($_.Count)x $($_.Name)\" }}else{'no errors in last 24h'}"
    )
    return [_item("event_log_errors_24h", code == 0, out or "unavailable",
                  ok_override=(code == 0 and "no errors" in out.lower()),
                  severity="warn" if "x " in out else "info")]


def _services_drivers() -> list[dict]:
    if os.name != "nt":
        return []
    code, out = _ps(
        "Get-Service | Where-Object {$_.Status -eq 'Stopped' -and $_.StartType -eq 'Automatic'} | "
        "Select-Object -First 12 -ExpandProperty Name"
    )
    svc = _item("stopped_auto_services", code == 0, out or "none",
                ok_override=(code == 0 and not out.strip()), severity="warn")
    code2, out2 = _ps(
        "Get-CimInstance Win32_PnPEntity | Where-Object {$_.ConfigManagerErrorCode -ne 0} | "
        "Select-Object -First 12 -ExpandProperty Name"
    )
    drv = _item("device_errors", code2 == 0, out2 or "none",
                ok_override=(code2 == 0 and not out2.strip()), severity="warn")
    return [svc, drv]


def _network() -> list[dict]:
    if os.name != "nt":
        return []
    code, out = _ps(
        "$g=(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select-Object -First 1).NextHop;"
        "\"gateway=$g\"; "
        "if($g){$r=Test-Connection -TargetAddress $g -Count 1 -Quiet -ErrorAction SilentlyContinue;"
        "\"gateway_reachable=$r\"}; "
        "try{$d=Resolve-DnsName -Name portal.nousresearch.com -ErrorAction Stop | Select-Object -First 1;"
        "\"dns=ok\"}catch{\"dns=fail\"}"
    )
    return [_item("network", code == 0, out or "unavailable",
                  ok_override=("gateway_reachable=True" in out and "dns=ok" in out), severity="warn")]


def _temp() -> list[dict]:
    if os.name != "nt":
        return []
    code, out = _ps(
        "$p=@($env:TEMP,'C:\\Windows\\Temp');"
        "foreach($x in $p){if(Test-Path $x){"
        "$n=(Get-ChildItem $x -File -Recurse -ErrorAction SilentlyContinue | Measure-Object Length -Sum);"
        "\"$x :: $($n.Count) files :: $([math]::Round($n.Sum/1MB,1)) MB\"}}"
    )
    return [_item("temp_usage", code == 0, out or "unavailable", severity="info",
                  fix="safe-fix removes project __pycache__ and flushes DNS only")]


def _project() -> list[dict]:
    out = []
    import py_compile
    bad = []
    for py in list((ROOT / "agent").rglob("*.py")) + list((ROOT / "tools").glob("*.py")) + list((ROOT / "nix_mcp").glob("*.py")):
        try:
            py_compile.compile(str(py), doraise=True)
        except Exception as e:
            bad.append(f"{py.name}: {e}")
    out.append(_item("project_compile", not bad, "\n".join(bad) or "all modules compile",
                     ok_override=not bad, severity="critical" if bad else "info"))
    for port, label in ((8080, "Meta Agent"), (8081, "Nix-Agent-2")):
        import urllib.request
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            out.append(_item(f"service_{port}", data.get("server") == "ok",
                             f"{label}: {data.get('server')}"))
        except Exception as e:
            out.append(_item(f"service_{port}", False, f"{label}: {e}", severity="warn"))
    return out


# --------------------------------------------------------------------------- #
# safe fixes + orchestration
# --------------------------------------------------------------------------- #
def apply_safe_fixes() -> list[dict]:
    applied = []
    removed = 0
    for base in (ROOT / "agent", ROOT / "tools", ROOT / "nix_mcp"):
        if not base.exists():
            continue
        for d in base.rglob("__pycache__"):
            try:
                shutil.rmtree(d)
                removed += 1
            except OSError:
                pass
    applied.append(_item("project_pycache", True, f"removed {removed} __pycache__ folders"))
    if os.name == "nt":
        code, out = _run(["ipconfig", "/flushdns"], timeout=30)
        applied.append(_item("dns_cache", code == 0, out or "flushed"))
    return applied


def run_check(deep: bool = False, fix: bool = False) -> dict:
    started = time.time()
    results: list[dict] = []
    results += _system()
    results += _disk()
    results += _event_logs()
    results += _services_drivers()
    results += _network()
    results += _temp()
    results += _project()
    if deep:
        results += _windows_integrity(True)
    fixes = apply_safe_fixes() if fix else []
    passed = sum(1 for r in results if r["ok"])
    return {
        "ok": True,
        "at": int(time.time()),
        "elapsed_sec": round(time.time() - started, 1),
        "mode": "deep" if deep else "quick",
        "summary": {
            "checks": len(results), "passed": passed,
            "issues": len(results) - passed,
            "critical": [r["name"] for r in results if not r["ok"] and r["severity"] == "critical"],
        },
        "checks": results,
        "fixes": fixes,
    }
