"""
apply_na2_upgrades.py — Applies all requested NA2 upgrades cleanly on Katana271:
1. Installs tools/silent_subprocess.py and hooks it into tools/server.py + agent/__init__.py (zero cmd popups).
2. Installs unified agent package under agent/unified/ (MasterAgent + Orchestrator + 6 subagents + RealVideoProducer).
3. Refines Frontend/components.js mode switcher into a small circular glowing orb with Apple-UI glass scroll-wheel popup (keeping the exact chat box design intact!).
4. Writes docs/AGENT_COMMUNICATION_AND_EXECUTION_DEEP_DIVE.md.
5. Discards Antigravity files (electron-runtime/Antigravity.exe, scripts/start_antigravity_build.ps1) and updates electron/main.js.
6. Disables duplicate legacy Scheduled Task '\\Gemini Agent Service' so no stray rclone/cmd popups fire.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(r"D:\AI projects\Nix-Agent-2")
STAGE = Path(__file__).resolve().parent


APPLE_ORB_CSS = r"""
/* === Nix Agent 2: Apple-UI Circular Glowing Mode Orb & Wheel-Scroll Picker === */
.nix-apple-orb-host {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.nix-apple-mode-orb {
  width: 32px;
  height: 32px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.24);
  background: radial-gradient(circle at 30% 30%, rgba(56, 189, 248, 0.92), rgba(79, 70, 229, 0.88));
  color: #fff;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  box-shadow: 0 0 14px rgba(56, 189, 248, 0.55), inset 0 1px 2px rgba(255, 255, 255, 0.45);
  transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.25s ease, background 0.25s ease;
  outline: none;
  padding: 0;
  animation: nixOrbPulse 3.2s ease-in-out infinite;
}
.nix-apple-mode-orb[data-active-mode="tasks"] {
  background: radial-gradient(circle at 30% 30%, rgba(52, 211, 153, 0.95), rgba(124, 58, 237, 0.9));
  box-shadow: 0 0 16px rgba(52, 211, 153, 0.58), inset 0 1px 2px rgba(255, 255, 255, 0.45);
}
.nix-apple-mode-orb:hover {
  transform: scale(1.1);
}
.nix-apple-mode-orb:active {
  transform: scale(0.95);
}
@keyframes nixOrbPulse {
  0%, 100% { filter: brightness(1); }
  50% { filter: brightness(1.14); }
}
.nix-apple-wheel-pop {
  position: absolute;
  bottom: 42px;
  left: 0;
  width: 148px;
  height: 118px;
  border-radius: 22px;
  background: rgba(22, 26, 36, 0.78);
  backdrop-filter: blur(28px) saturate(190%);
  -webkit-backdrop-filter: blur(28px) saturate(190%);
  border: 1px solid rgba(255, 255, 255, 0.18);
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(255, 255, 255, 0.16);
  display: none;
  overflow: hidden;
  z-index: 9999;
  transform-origin: bottom left;
  animation: nixApplePopIn 0.22s cubic-bezier(0.22, 1, 0.36, 1);
}
.nix-apple-wheel-pop.open {
  display: block;
}
@keyframes nixApplePopIn {
  from { opacity: 0; transform: translateY(8px) scale(0.92); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}
.nix-apple-wheel-lens {
  position: absolute;
  left: 10px;
  right: 10px;
  top: 50%;
  height: 36px;
  transform: translateY(-50%);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.11);
  border: 1px solid rgba(255, 255, 255, 0.15);
  pointer-events: none;
  z-index: 1;
}
.nix-apple-wheel-track {
  position: relative;
  z-index: 2;
  height: 100%;
  overflow-y: auto;
  scroll-snap-type: y mandatory;
  scrollbar-width: none;
  padding: 41px 0;
  box-sizing: border-box;
}
.nix-apple-wheel-track::-webkit-scrollbar { display: none; }
.nix-apple-wheel-item {
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  font-size: 13px;
  font-weight: 500;
  letter-spacing: -0.01em;
  color: rgba(255, 255, 255, 0.5);
  scroll-snap-align: center;
  cursor: pointer;
  user-select: none;
  transition: color 0.18s ease, transform 0.18s ease;
  background: transparent;
  border: 0;
  width: 100%;
}
.nix-apple-wheel-item.active {
  color: #ffffff;
  font-weight: 600;
  transform: scale(1.05);
}
"""


APPLE_ORB_JS = r"""
/* === Nix Agent 2: Apple-UI Circular Glowing Mode Orb & Wheel Picker === */
(function initNixAppleModeOrb() {
  if (window.__nixAppleOrbInit) return;
  window.__nixAppleOrbInit = true;

  if (!document.getElementById('nixAppleOrbStyles')) {
    const st = document.createElement('style');
    st.id = 'nixAppleOrbStyles';
    st.textContent = __APPLE_ORB_CSS_JSON__;
    document.head.appendChild(st);
  }

  function iconSvg(mode) {
    if (mode === 'tasks') {
      return '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>';
    }
    return '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>';
  }

  function upgradeRow(row) {
    if (!row || row.dataset.appleOrbUpgraded === '1') return;
    const chatBtn = row.querySelector('[data-mode="chat"]');
    const taskBtn = row.querySelector('[data-mode="tasks"]');
    if (!chatBtn || !taskBtn) return;

    row.dataset.appleOrbUpgraded = '1';
    chatBtn.style.display = 'none';
    taskBtn.style.display = 'none';

    const currentMode = () => (localStorage.getItem('nix.composerMode') === 'tasks' ? 'tasks' : 'chat');

    const host = document.createElement('div');
    host.className = 'nix-apple-orb-host';
    host.innerHTML = `
      <button type="button" class="nix-apple-mode-orb" data-active-mode="${currentMode()}" title="Switch Mode (Chat / Task)" aria-label="Switch Mode (Chat or Task)">
        ${iconSvg(currentMode())}
      </button>
      <div class="nix-apple-wheel-pop" role="listbox" aria-label="Select Chat or Task">
        <div class="nix-apple-wheel-lens"></div>
        <div class="nix-apple-wheel-track">
          <button type="button" class="nix-apple-wheel-item ${currentMode() === 'chat' ? 'active' : ''}" data-pick="chat">Chat</button>
          <button type="button" class="nix-apple-wheel-item ${currentMode() === 'tasks' ? 'active' : ''}" data-pick="tasks">Task</button>
        </div>
      </div>
    `;
    row.appendChild(host);

    const orb = host.querySelector('.nix-apple-mode-orb');
    const pop = host.querySelector('.nix-apple-wheel-pop');
    const track = host.querySelector('.nix-apple-wheel-track');
    const items = Array.from(host.querySelectorAll('.nix-apple-wheel-item'));

    function syncVisual(mode) {
      document.querySelectorAll('.nix-apple-mode-orb').forEach((o) => {
        o.setAttribute('data-active-mode', mode);
        o.innerHTML = iconSvg(mode);
        o.title = mode === 'tasks' ? 'Mode: Task (click to switch)' : 'Mode: Chat (click to switch)';
      });
      document.querySelectorAll('.nix-apple-wheel-item').forEach((it) => {
        it.classList.toggle('active', it.dataset.pick === mode);
      });
    }

    function selectMode(mode, closeAfter) {
      if (mode === 'tasks') taskBtn.click();
      else chatBtn.click();
      syncVisual(mode);
      if (closeAfter) pop.classList.remove('open');
    }

    orb.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = !pop.classList.contains('open');
      document.querySelectorAll('.nix-apple-wheel-pop.open').forEach((p) => p.classList.remove('open'));
      if (willOpen) {
        pop.classList.add('open');
        const idx = currentMode() === 'tasks' ? 1 : 0;
        track.scrollTo({ top: idx * 36, behavior: 'instant' });
      }
    });

    items.forEach((it, idx) => {
      it.addEventListener('click', (e) => {
        e.stopPropagation();
        track.scrollTo({ top: idx * 36, behavior: 'smooth' });
        selectMode(it.dataset.pick, true);
      });
    });

    let snapTimer = null;
    track.addEventListener('scroll', () => {
      clearTimeout(snapTimer);
      snapTimer = setTimeout(() => {
        const idx = Math.round(track.scrollTop / 36);
        const picked = idx >= 1 ? 'tasks' : 'chat';
        if (picked !== currentMode()) selectMode(picked, false);
        else syncVisual(picked);
      }, 95);
    }, { passive: true });

    document.addEventListener('click', (e) => {
      if (!host.contains(e.target)) pop.classList.remove('open');
    });
  }

  function scan() {
    document.querySelectorAll('.nw-mode-row').forEach(upgradeRow);
  }

  scan();
  const obs = new MutationObserver(scan);
  obs.observe(document.documentElement, { childList: true, subtree: true });
})();
"""


def main() -> None:
    report = {"actions": []}

    # 1. Install tools/silent_subprocess.py & hook into tools/server.py and agent/__init__.py
    shutil.copy2(STAGE / "silent_subprocess.py", ROOT / "tools" / "silent_subprocess.py")
    report["actions"].append("installed tools/silent_subprocess.py")

    server_py = ROOT / "tools" / "server.py"
    if server_py.is_file():
        txt = server_py.read_text(encoding="utf-8", errors="ignore")
        if "silent_subprocess" not in txt:
            hook = "import sys as _sys, pathlib as _pl\n_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[1]))\ntry:\n    import tools.silent_subprocess  # noqa: F401\nexcept Exception:\n    pass\n"
            lines = txt.splitlines(keepends=True)
            insert_at = 0
            for idx, line in enumerate(lines[:25]):
                if line.startswith("from __future__"):
                    insert_at = idx + 1
            lines.insert(insert_at, hook)
            server_py.write_text("".join(lines), encoding="utf-8")
            report["actions"].append("hooked silent_subprocess into tools/server.py")

    agent_init = ROOT / "agent" / "__init__.py"
    if agent_init.is_file():
        txt = agent_init.read_text(encoding="utf-8", errors="ignore")
        if "silent_subprocess" not in txt:
            agent_init.write_text("try:\n    import tools.silent_subprocess  # noqa: F401\nexcept Exception:\n    pass\n" + txt, encoding="utf-8")
            report["actions"].append("hooked silent_subprocess into agent/__init__.py")

    # 2. Install unified agent package under agent/unified/
    uni_dir = ROOT / "agent" / "unified"
    uni_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("__init__.py", "prompt_interpreter.py", "real_video_producer.py", "subagents.py", "orchestrator.py", "master_agent.py", "test_deep_agents.py"):
        shutil.copy2(STAGE / fname, uni_dir / fname)
    report["actions"].append("installed agent/unified/ (MasterAgent + Orchestrator + 6 subagents + RealVideoProducer)")

    # 3. Write Deep Dive Architecture Doc
    docs_dir = ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STAGE / "AGENT_COMMUNICATION_AND_EXECUTION_DEEP_DIVE.md", docs_dir / "AGENT_COMMUNICATION_AND_EXECUTION_DEEP_DIVE.md")
    report["actions"].append("wrote docs/AGENT_COMMUNICATION_AND_EXECUTION_DEEP_DIVE.md")

    # 4. Refine Frontend/components.js (Apple Circular Glowing Mode Orb + Wheel Picker, preserving exact chat box)
    comp_js = ROOT / "Frontend" / "components.js"
    if comp_js.is_file():
        txt = comp_js.read_text(encoding="utf-8", errors="ignore")
        if "initNixAppleModeOrb" not in txt:
            snippet = APPLE_ORB_JS.replace("__APPLE_ORB_CSS_JSON__", json.dumps(APPLE_ORB_CSS))
            comp_js.write_text(txt.rstrip() + "\n\n" + snippet + "\n", encoding="utf-8")
            report["actions"].append("refined Frontend/components.js with Apple-UI circular glowing orb & scroll-wheel mode picker")

    # 5. Discard Antigravity from project folder & install clean electron/main.js
    removed = []
    rt_dir = ROOT / "electron-runtime"
    if rt_dir.exists():
        shutil.rmtree(rt_dir, ignore_errors=True)
        removed.append("electron-runtime/ (Antigravity.exe)")
    ag_ps1 = ROOT / "scripts" / "start_antigravity_build.ps1"
    if ag_ps1.exists():
        ag_ps1.unlink(missing_ok=True)
        removed.append("scripts/start_antigravity_build.ps1")
    shutil.copy2(STAGE / "electron_main_clean.js", ROOT / "electron" / "main.js")
    report["antigravity_removed"] = removed
    report["actions"].append("updated electron/main.js (zero Antigravity, windowsHide: true)")

    # 6. Disable duplicate legacy Scheduled Task '\Gemini Agent Service'
    try:
        subprocess.run(
            ["schtasks", "/Change", "/TN", r"\Gemini Agent Service", "/DISABLE"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        report["actions"].append("disabled duplicate legacy scheduled task \\Gemini Agent Service")
    except Exception as exc:
        report["actions"].append(f"schtasks note: {exc}")

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
