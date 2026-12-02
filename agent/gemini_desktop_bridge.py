"""Google Gemini Desktop App Bridge for Nix-Agent-2 (Windows, stdlib + PowerShell UIA).

Connects Nix-Agent-2 directly to the installed Google Gemini Desktop App
(%LOCALAPPDATA%\\Google\\Gemini\\app-*\\Gemini.exe) so NA2 can generate responses
using the user's Gemini Desktop App session and quota without paid API keys.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

_WIN_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find_gemini_desktop_exe() -> str:
    if os.name != "nt":
        return ""
    local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    base = local_app / "Google" / "Gemini"
    if not base.is_dir():
        return ""
    candidates = sorted(base.glob("app-*/Gemini.exe"), reverse=True)
    direct = base / "Gemini.exe"
    if direct.is_file():
        candidates.append(direct)
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return ""


def _running_gemini_pids() -> list[int]:
    if os.name != "nt":
        return []
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Gemini.exe", "/FO", "CSV", "/NH"],
            text=True, errors="ignore", timeout=5, creationflags=_WIN_NO_WINDOW,
        )
        pids: list[int] = []
        for line in out.splitlines():
            parts = [p.strip().strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[0].lower() == "gemini.exe" and parts[1].isdigit():
                pids.append(int(parts[1]))
        return pids
    except Exception:
        return []


def gemini_desktop_status() -> dict[str, Any]:
    exe = find_gemini_desktop_exe()
    pids = _running_gemini_pids()
    return {
        "ok": True,
        "installed": bool(exe),
        "running": bool(pids),
        "pids": pids,
        "executable": exe,
        "ready": bool(exe and pids),
        "provider": "gemini_desktop",
        "model_id": "gemini-desktop/gemini-app",
    }


def launch_gemini_desktop() -> dict[str, Any]:
    st = gemini_desktop_status()
    if st["running"]:
        return {**st, "launched": False, "message": "Gemini Desktop App is already running."}
    exe = st.get("executable") or ""
    if not exe:
        return {**st, "ok": False, "launched": False, "error": "Gemini Desktop App (Gemini.exe) not found."}
    try:
        subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(15):
            time.sleep(0.4)
            if _running_gemini_pids():
                break
        return {**gemini_desktop_status(), "launched": True, "message": "Launched Gemini Desktop App."}
    except Exception as exc:
        return {**st, "ok": False, "launched": False, "error": str(exc)}


_UIA_SEND_SCRIPT = r'''
param([string]$PromptB64, [int]$TimeoutSec = 90)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WinFocus {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
}
"@
$promptText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($PromptB64))
$procs = Get-Process -Name "Gemini" -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne [IntPtr]::Zero }
if (-not $procs) {
    Write-Output (@{ ok = $false; error = "Gemini Desktop window not found. Open Gemini Desktop App first." } | ConvertTo-Json -Compress)
    exit 0
}
$proc = $procs | Select-Object -First 1
$hwnd = $proc.MainWindowHandle
[WinFocus]::ShowWindow($hwnd, 9) | Out-Null
[WinFocus]::SetForegroundWindow($hwnd) | Out-Null
Start-Sleep -Milliseconds 350
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
$editCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
$edits = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $editCond)
$targetEdit = if ($edits.Count -gt 0) { $edits[$edits.Count - 1] } else { $null }
function Get-TextSnapshot($el) {
    $txtCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)
    $nodes = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $txtCond)
    $sb = New-Object System.Text.StringBuilder
    foreach ($n in $nodes) { $nm = $n.Current.Name; if ($nm -and $nm.Length -gt 0) { [void]$sb.AppendLine($nm) } }
    return $sb.ToString().Trim()
}
$beforeText = Get-TextSnapshot $root
if ($null -ne $targetEdit) { try { $targetEdit.SetFocus() } catch {}; Start-Sleep -Milliseconds 150 }
[System.Windows.Forms.Clipboard]::SetText($promptText)
Start-Sleep -Milliseconds 100
[System.Windows.Forms.SendKeys]::SendWait("^v")
Start-Sleep -Milliseconds 180
[System.Windows.Forms.SendKeys]::SendWait("{ENTER}")
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$lastText = $beforeText
$stableCount = 0
$started = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 700
    $cur = Get-TextSnapshot $root
    if ($cur -ne $beforeText -and $cur.Length -gt $beforeText.Length) { $started = $true }
    if ($started) {
        if ($cur -eq $lastText) { $stableCount++; if ($stableCount -ge 3) { break } } else { $stableCount = 0; $lastText = $cur }
    }
}
$reply = $lastText
if ($lastText.StartsWith($beforeText)) { $reply = $lastText.Substring($beforeText.Length).Trim() }
if ($reply.StartsWith($promptText)) { $reply = $reply.Substring($promptText.Length).Trim() }
if (-not $reply) {
    Write-Output (@{ ok = $false; error = "Timed out waiting for Gemini Desktop App response." } | ConvertTo-Json -Compress)
} else {
    Write-Output (@{ ok = $true; text = $reply } | ConvertTo-Json -Compress)
}
'''


def complete_with_gemini_desktop(prompt: str, *, timeout: float = 90.0) -> tuple[bool, str, str, dict[str, Any]]:
    if os.name != "nt":
        return False, "", "Gemini Desktop App bridge is only supported on Windows.", {}
    st = gemini_desktop_status()
    if not st["running"]:
        if st["installed"]:
            launch_gemini_desktop()
            time.sleep(2.5)
        else:
            return False, "", "Google Gemini Desktop App (Gemini.exe) is not installed.", {}
    b64 = base64.b64encode((prompt or "").encode("utf-8")).decode("ascii")
    t0 = time.perf_counter()
    tmp_ps1 = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8", delete=False) as tf:
            tmp_ps1 = tf.name
            tf.write(_UIA_SEND_SCRIPT)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", tmp_ps1, "-PromptB64", b64, "-TimeoutSec", str(max(15, int(timeout)))],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout + 15,
            stdin=subprocess.DEVNULL, creationflags=_WIN_NO_WINDOW,
        )
        raw = (proc.stdout or "").strip()
        data = json.loads(raw) if raw.startswith("{") else {}
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if data.get("ok") and data.get("text"):
            reply = str(data["text"]).strip()
            return True, reply, "", {
                "provider": "gemini_desktop",
                "model": "gemini-desktop/gemini-app",
                "input_tokens": max(1, len(prompt or "") // 4),
                "output_tokens": max(1, len(reply) // 4),
                "cached_tokens": 0,
                "latency_ms": latency_ms,
                "estimated_tokens": True,
            }
        return False, "", str(data.get("error") or proc.stderr or "Gemini Desktop bridge failed").strip(), {}
    except Exception as exc:
        return False, "", f"Gemini Desktop bridge error: {exc}", {}
    finally:
        if tmp_ps1:
            try: os.unlink(tmp_ps1)
            except OSError: pass
