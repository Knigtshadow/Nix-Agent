
"use strict";
/**
 * Nix Agent — desktop bridge (TypeScript).
 *
 * Compiled to tools/native/native.js and injected into the app by make_app.py.
 * Activates only inside the C++/WebView2 Windows shell (window.chrome.webview):
 *  - renders the native-style titlebar (drag region + window controls)
 *  - forwards window commands / notifications / titles to the C++ host
 *  - receives window-state updates from the host
 * In a plain browser this file is a no-op, so the web app stays unchanged.
 */
(() => {
    const w = window;
    const bridge = w.chrome && w.chrome.webview;
    /* Tauri also exposes chrome.webview, but it has its own window frame. */
    if (!bridge || w.__NIX_SHELL__ === "tauri")
        return;
    const post = (msg) => {
        try {
            bridge.postMessage(msg);
        }
        catch { /* host gone */ }
    };
    /* ---------------- titlebar ---------------- */
    const css = `
body.native{padding-top:36px}
.native-titlebar{position:fixed;top:0;left:0;right:0;height:36px;z-index:100000;display:flex;align-items:center;justify-content:space-between;background:rgb(13 13 17/.94);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);border-bottom:1px solid rgb(255 255 255/.06);-webkit-app-region:drag;user-select:none}
html[data-theme="light"] .native-titlebar{background:rgb(243 244 246/.94);border-bottom-color:rgb(0 0 0/.08)}
.ntb-left{display:flex;align-items:center;gap:8px;padding-left:12px;pointer-events:none}
.ntb-left img{width:18px;height:18px;border-radius:5px}
.ntb-name{font-size:12px;font-weight:500;color:var(--fg2);letter-spacing:.02em}
.ntb-tag{font-size:10px;line-height:14px;color:var(--muted);border:1px solid var(--card-border);padding:0 6px;border-radius:999px}
.ntb-actions{display:flex;height:100%;-webkit-app-region:no-drag}
.ntb-btn{width:46px;height:100%;display:grid;place-items:center;background:none;border:0;color:var(--fg2);cursor:default;transition:background .12s ease,color .12s ease}
.ntb-btn:hover{background:rgb(127 127 127/.16)}
.ntb-btn:active{background:rgb(127 127 127/.26)}
.ntb-btn svg{width:12px;height:12px;stroke:currentColor;fill:none;stroke-width:1.4;stroke-linecap:round}
.ntb-close:hover{background:#e81123;color:#fff}
.ntb-close:active{background:#c50f1f;color:#fff}
`;
    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
    document.body.classList.add("native");
    const ICONS = {
        minimize: '<svg viewBox="0 0 12 12"><path d="M1.5 6h9"/></svg>',
        maximize: '<svg viewBox="0 0 12 12"><rect x="1.5" y="1.5" width="9" height="9" rx="1"/></svg>',
        restore: '<svg viewBox="0 0 12 12"><rect x="1.5" y="3.5" width="7" height="7" rx="1"/><path d="M4 3.5v-2h6.5V8h-2"/></svg>',
        close: '<svg viewBox="0 0 12 12"><path d="M2 2l8 8M10 2l-8 8"/></svg>',
    };
    const bar = document.createElement("div");
    bar.className = "native-titlebar";
    bar.innerHTML =
        '<div class="ntb-left"><img src="assets/nix-logo.png" alt="" />' +
            '<span class="ntb-name">Nix Agent</span><span class="ntb-tag">Desktop</span></div>' +
            '<div class="ntb-actions">' +
            '<button class="ntb-btn" data-win="minimize" title="Minimize">' + ICONS.minimize + "</button>" +
            '<button class="ntb-btn" data-win="maximize" title="Maximize">' + ICONS.maximize + "</button>" +
            '<button class="ntb-btn ntb-close" data-win="close" title="Close (runs in tray)">' + ICONS.close + "</button>" +
            "</div>";
    document.body.appendChild(bar);
    const maxBtn = bar.querySelector('[data-win="maximize"]');
    bar.querySelectorAll(".ntb-btn").forEach((b) => {
        b.addEventListener("click", () => {
            post({ type: "window", action: b.dataset.win });
        });
    });
    /* ---------------- host -> page ---------------- */
    bridge.addEventListener("message", (ev) => {
        const d = ev.data || {};
        if (d.type === "window-state") {
            const maxed = !!d.maximized;
            maxBtn.innerHTML = maxed ? ICONS.restore : ICONS.maximize;
            maxBtn.title = maxed ? "Restore" : "Maximize";
        }
    });
    /* ---------------- page -> host ---------------- */
    // Keep the native taskbar/title in sync with the conversation title.
    const syncTitle = () => post({ type: "set-title", title: document.title || "Nix Agent" });
    new MutationObserver(syncTitle).observe(document.querySelector("title") || document.head, {
        childList: true, subtree: true, characterData: true,
    });
    syncTitle();
    // Turn finished: flash the taskbar / show a tray note when the window is hidden.
    const turnDone = () => {
        if (document.hidden)
            post({ type: "turn-done" });
    };
    w.nixNative = { isNative: true, turnDone, post };
    post({ type: "ready" });
})();

