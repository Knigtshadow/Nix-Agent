/**
 * Workbench 2.0 Interactive UI Modules for Nix Agent 2
 * Loaded by index.html. Exposes window.NixWorkbenchUI and auto-initializes on DOMContentLoaded.
 *
 * Modules:
 *  1. Sticky Live Checklist Card (step progress, checkmarks, active spinner, pending items)
 *  2. Collapsible Activity & Timeline Feed (Thought for Xs, Created/Edited file +N -M,
 *     Ran command, Analyzed image, Summary Diff Card + Review, Action Bar)
 *  3. Full Settings, Customizations & Automations Views (Providers, MCP Servers,
 *     Memory Bank, LoopAgent/Verification, Customizations, Automations/Schedules)
 */
(function (global) {
  'use strict';

  if (global.NixWorkbenchUI && global.NixWorkbenchUI.__initialized) {
    return;
  }

  /* -------------------------------------------------------------------------- */
  /* Utilities                                                                  */
  /* -------------------------------------------------------------------------- */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function apiFetch(url, opts = {}) {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { ok: res.ok, raw: text };
    }
    if (!res.ok) {
      const msg = (data && (data.error || data.message)) || `HTTP ${res.status}`;
      throw new Error(msg);
    }
    return data;
  }

  const API = {
    get: (u) => apiFetch(u, { method: 'GET' }),
    post: (u, b) => apiFetch(u, { method: 'POST', body: JSON.stringify(b || {}) }),
    patch: (u, b) => apiFetch(u, { method: 'PATCH', body: JSON.stringify(b || {}) }),
    del: (u) => apiFetch(u, { method: 'DELETE' }),
  };

  function notify(msg) {
    if (typeof global.toast === 'function') {
      global.toast(msg);
      return;
    }
    const t = $('#toast');
    if (t) {
      t.textContent = msg;
      t.classList.add('on');
      clearTimeout(t._nwTimer);
      t._nwTimer = setTimeout(() => t.classList.remove('on'), 2400);
    }
  }

  function formatTime(ts) {
    const d = ts ? new Date(ts) : new Date();
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  /* -------------------------------------------------------------------------- */
  /* Scoped Styles (inherits index.html CSS variables for dark & light themes) */
  /* -------------------------------------------------------------------------- */
  function injectStyles() {
    if ($('#nw-ui-modules-style')) return;
    const style = document.createElement('style');
    style.id = 'nw-ui-modules-style';
    style.textContent = `
/* ---- 1. Sticky Live Checklist Card ---- */
.nw-checklist-wrap{
  position:sticky;top:6px;z-index:16;
  width:100%;max-width:min(var(--max-conversation,48rem),100%);
  margin:0 auto 12px;
  background:var(--glass,rgb(19 19 24/.92));
  backdrop-filter:blur(18px) saturate(1.3);-webkit-backdrop-filter:blur(18px) saturate(1.3);
  border:1px solid var(--glass-border,rgb(255 255 255/.1));
  border-radius:14px;
  box-shadow:0 10px 28px -10px rgb(0 0 0/.42);
  overflow:hidden;
  transition:opacity .22s ease,transform .25s var(--ease-expo,ease);
}
.nw-checklist-wrap.hidden{display:none}
.nw-cl-head{
  display:flex;align-items:center;gap:10px;
  padding:9px 13px;cursor:pointer;user-select:none;
}
.nw-cl-head:hover{background:rgb(255 255 255/.03)}
html[data-theme="light"] .nw-cl-head:hover{background:rgb(0 0 0/.025)}
.nw-cl-badge{
  display:inline-flex;align-items:center;gap:6px;
  font-size:11.5px;font-weight:500;
  padding:2px 8px;border-radius:999px;
  background:rgb(47 113 227/.16);color:var(--link,#6A9FCB);
  border:1px solid rgb(106 159 203/.25);flex:none;
}
.nw-cl-badge.done{
  background:rgb(122 174 102/.16);color:var(--ok,#7AAE66);
  border-color:rgb(122 174 102/.28);
}
.nw-cl-title{
  flex:1;min-width:0;font-size:12.5px;font-weight:500;color:var(--fg);
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}
.nw-cl-current{
  font-size:12px;color:var(--muted);max-width:42%;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}
.nw-cl-chev{
  width:18px;height:18px;display:grid;place-items:center;color:var(--muted);
  transition:transform .2s ease;flex:none;
}
.nw-checklist-wrap.open .nw-cl-chev{transform:rotate(180deg)}
.nw-cl-bar{height:2px;background:rgb(255 255 255/.06);width:100%}
html[data-theme="light"] .nw-cl-bar{background:rgb(0 0 0/.06)}
.nw-cl-bar-fill{height:100%;background:linear-gradient(90deg,var(--primary,#2F71E3),var(--ok,#7AAE66));transition:width .35s ease}
.nw-cl-list{
  display:none;padding:6px 13px 11px;
  border-top:1px solid var(--card-border,rgb(255 255 255/.08));
  max-height:220px;overflow-y:auto;
}
.nw-checklist-wrap.open .nw-cl-list{display:block}
.nw-cl-item{
  display:flex;align-items:center;gap:9px;padding:5px 2px;
  font-size:12.5px;line-height:1.4;color:var(--fg2);
}
.nw-cl-item.done{color:var(--muted)}
.nw-cl-item.in_progress{color:var(--fg);font-weight:500}
.nw-cl-item.failed{color:var(--err,#DE5555)}
.nw-cl-ico{width:15px;height:15px;display:grid;place-items:center;flex:none}
.nw-spin{
  width:13px;height:13px;border-radius:50%;
  border:2px solid rgb(106 159 203/.25);border-top-color:var(--link,#6A9FCB);
  animation:nwSpin .8s linear infinite;
}
@keyframes nwSpin{to{transform:rotate(360deg)}}

/* ---- 2. Collapsible Activity & Timeline Feed ---- */
.nw-timeline-item{
  margin:5px 0;border-radius:10px;
  background:var(--card,#131317);
  border:1px solid var(--card-border,rgb(255 255 255/.08));
  overflow:hidden;font-size:12.5px;
}
.nw-tl-head{
  display:flex;align-items:center;gap:8px;padding:7px 11px;
  cursor:pointer;user-select:none;
}
.nw-tl-head:hover{background:rgb(255 255 255/.03)}
html[data-theme="light"] .nw-tl-head:hover{background:rgb(0 0 0/.025)}
.nw-tl-ico{width:15px;height:15px;display:grid;place-items:center;flex:none;color:var(--link,#6A9FCB)}
.nw-tl-label{font-weight:500;color:var(--fg2);flex:none}
.nw-tl-target{
  flex:1;min-width:0;font-family:var(--mono,monospace);font-size:11.5px;
  color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}
.nw-diff-pill{
  display:inline-flex;align-items:center;gap:5px;
  font-family:var(--mono,monospace);font-size:11px;font-weight:500;
  padding:1px 7px;border-radius:6px;background:rgb(255 255 255/.045);flex:none;
}
html[data-theme="light"] .nw-diff-pill{background:rgb(0 0 0/.045)}
.nw-diff-add{color:var(--ok,#7AAE66)}
.nw-diff-del{color:var(--err,#DE5555)}
.nw-diff-zero{color:var(--muted)}
.nw-tl-dur{font-size:11px;color:var(--muted);flex:none}
.nw-tl-chev{color:var(--muted);transition:transform .18s ease;display:grid;place-items:center;flex:none}
.nw-timeline-item.open .nw-tl-chev{transform:rotate(90deg)}
.nw-tl-body{
  display:none;padding:8px 11px;border-top:1px solid var(--card-border,rgb(255 255 255/.08));
  background:rgb(0 0 0/.18);font-family:var(--mono,monospace);font-size:11.5px;
  color:var(--fg2);max-height:240px;overflow:auto;white-space:pre-wrap;word-break:break-word;
}
html[data-theme="light"] .nw-tl-body{background:rgb(0 0 0/.03)}
.nw-timeline-item.open .nw-tl-body{display:block}
.nw-tl-thumb{max-width:220px;max-height:140px;border-radius:8px;border:1px solid var(--card-border);margin-bottom:6px;display:block}

/* Thought for Xs > */
.nw-thought{
  margin:5px 0;border-radius:10px;
  border:1px solid var(--card-border,rgb(255 255 255/.08));
  background:rgb(168 85 247/.05);overflow:hidden;
}
.nw-thought-head{
  display:flex;align-items:center;gap:8px;padding:7px 11px;cursor:pointer;
  font-size:12.5px;color:var(--fg2);user-select:none;
}
.nw-thought-head:hover{background:rgb(168 85 247/.08)}
.nw-thought-chev{margin-left:auto;color:var(--muted);transition:transform .18s ease}
.nw-thought.open .nw-thought-chev{transform:rotate(90deg)}
.nw-thought-body{
  display:none;padding:8px 12px 10px;border-top:1px solid var(--card-border);
  font-size:12.5px;line-height:1.5;color:var(--muted);white-space:pre-wrap;
}
.nw-thought.open .nw-thought-body{display:block}

/* Summary Diff Card */
.nw-diff-summary{
  margin:8px 0;border-radius:12px;
  background:var(--card,#131317);
  border:1px solid var(--card-border,rgb(255 255 255/.09));
  overflow:hidden;
}
.nw-ds-head{
  display:flex;align-items:center;gap:9px;padding:9px 12px;cursor:pointer;
}
.nw-ds-head:hover{background:rgb(255 255 255/.03)}
.nw-ds-title{font-size:12.5px;font-weight:500;color:var(--fg)}
.nw-ds-review{
  margin-left:auto;padding:4px 11px;border-radius:7px;
  font-size:12px;font-weight:500;
  background:var(--primary,#2F71E3);color:#fff;
  transition:filter .15s ease;
}
.nw-ds-review:hover{filter:brightness(1.12)}
.nw-ds-files{
  display:none;border-top:1px solid var(--card-border);padding:6px 12px;
}
.nw-diff-summary.open .nw-ds-files{display:block}
.nw-ds-file{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:4px 0;font-size:12px;font-family:var(--mono,monospace);color:var(--fg2);
}

/* Action Bar */
.nw-action-bar{
  display:flex;align-items:center;gap:4px;margin-top:8px;padding-top:6px;
  border-top:1px solid rgb(255 255 255/.05);color:var(--muted);font-size:11.5px;
}
html[data-theme="light"] .nw-action-bar{border-top-color:rgb(0 0 0/.06)}
.nw-act-btn{
  display:inline-flex;align-items:center;gap:4px;padding:4px 7px;border-radius:7px;
  color:var(--muted);font-size:11.5px;transition:background .15s ease,color .15s ease;
}
.nw-act-btn:hover{background:var(--secondary,rgb(255 255 255/.07));color:var(--fg)}
.nw-act-btn.active{color:var(--link,#6A9FCB);background:rgb(47 113 227/.14)}
.nw-act-btn svg{width:13px;height:13px;stroke:currentColor;fill:none;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.nw-act-ts{margin-left:auto;font-size:11px;color:var(--muted)}

/* ---- 3. Settings, Customizations & Automations Panels ---- */
.nw-set-tabs{
  display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 18px;
  padding-bottom:10px;border-bottom:1px solid var(--card-border);
}
.nw-set-tab{
  padding:6px 12px;border-radius:8px;font-size:12.5px;font-weight:500;
  color:var(--fg2);background:rgb(255 255 255/.04);border:1px solid transparent;
  transition:background .15s ease,color .15s ease,border-color .15s ease;
}
html[data-theme="light"] .nw-set-tab{background:rgb(0 0 0/.04)}
.nw-set-tab:hover{background:var(--secondary);color:var(--fg)}
.nw-set-tab.on{
  background:rgb(47 113 227/.16);color:var(--fg);
  border-color:rgb(106 159 203/.35);
}
.nw-panel{display:none}
.nw-panel.on{display:block}
.nw-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:12px;margin-top:10px}
.nw-card{
  background:var(--card,#131317);border:1px solid var(--card-border);
  border-radius:12px;padding:13px 14px;display:flex;flex-direction:column;gap:8px;
}
.nw-card-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.nw-card-title{font-size:13.5px;font-weight:500;color:var(--fg)}
.nw-pill{
  font-size:11px;font-weight:500;padding:2px 8px;border-radius:999px;
  background:rgb(255 255 255/.07);color:var(--fg2);
}
.nw-pill.ok{background:rgb(122 174 102/.16);color:var(--ok)}
.nw-pill.warn{background:rgb(243 201 73/.16);color:var(--warn)}
.nw-pill.err{background:rgb(222 85 85/.16);color:var(--err)}
.nw-btn{
  padding:5px 11px;border-radius:8px;font-size:12px;font-weight:500;
  background:var(--secondary,rgb(255 255 255/.08));color:var(--fg);
  border:1px solid var(--card-border);transition:background .15s ease;
}
.nw-btn:hover{background:rgb(255 255 255/.14)}
.nw-btn.primary{background:var(--primary,#2F71E3);color:#fff;border-color:transparent}
.nw-btn.primary:hover{filter:brightness(1.1)}
.nw-btn:disabled{opacity:.5;cursor:not-allowed}
.nw-input{
  width:100%;background:rgb(255 255 255/.05);border:1px solid var(--glass-border);
  border-radius:8px;color:var(--fg);padding:7px 10px;font:inherit;font-size:12.5px;
}
html[data-theme="light"] .nw-input{background:rgb(0 0 0/.04)}
.nw-tool-list{display:flex;flex-wrap:wrap;gap:5px;margin-top:4px}
.nw-tool-chip{
  font-family:var(--mono,monospace);font-size:11px;padding:2px 7px;border-radius:6px;
  background:rgb(255 255 255/.05);color:var(--fg2);border:1px solid var(--card-border);
}
.nw-mem-row{
  display:flex;align-items:flex-start;justify-content:space-between;gap:10px;
  padding:10px 12px;border-radius:10px;background:var(--card);border:1px solid var(--card-border);
  margin-bottom:8px;
}
.nw-kpi-row{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 14px}
.nw-kpi{
  flex:1;min-width:130px;padding:10px 12px;border-radius:10px;
  background:var(--card);border:1px solid var(--card-border);
}
.nw-kpi b{display:block;font-size:18px;font-weight:600;color:var(--fg);margin-top:2px}
.nw-kpi span{font-size:11.5px;color:var(--muted)}
`;
    document.head.appendChild(style);
  }

  /* -------------------------------------------------------------------------- */
  /* 1. Sticky Live Checklist Card                                              */
  /* -------------------------------------------------------------------------- */
  const checklistState = {
    title: 'Execution Plan',
    steps: [],
    open: true,
  };

  function ensureChecklistMount() {
    const chat = $('#page-conversation .chat');
    if (!chat) return null;
    let wrap = $('#nwChecklistCard', chat);
    if (!wrap) {
      wrap = document.createElement('div');
      wrap.id = 'nwChecklistCard';
      wrap.className = 'nw-checklist-wrap hidden open';
      const inner = $('#chatInner', chat);
      if (inner) chat.insertBefore(wrap, inner);
      else chat.prepend(wrap);
    }
    return wrap;
  }

  function stepStatusIcon(status) {
    if (status === 'done') {
      return '<svg class="icon" style="color:var(--ok,#4ade80);width:14px;height:14px" viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg>';
    }
    if (status === 'in_progress') {
      return '<svg class="nw-dots-ico" viewBox="0 0 16 16" width="13" height="13" fill="#e5e7eb" aria-label="In progress"><circle cx="5" cy="5" r="1.5"/><circle cx="11" cy="5" r="1.5"/><circle cx="5" cy="11" r="1.5"/><circle cx="11" cy="11" r="1.5"/></svg>';
    }
    if (status === 'failed') {
      return '<svg class="icon" style="color:var(--err,#f87171);width:14px;height:14px" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    }
    if (status === 'skipped') {
      return '<svg class="icon" style="color:var(--muted);width:14px;height:14px" viewBox="0 0 24 24"><path d="M5 12h14"/></svg>';
    }
    return '<svg class="icon" style="color:#6b7280;width:14px;height:14px" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" stroke-width="1.6"/></svg>';
  }

  function renderChecklist() {
    const wrap = ensureChecklistMount();
    if (!wrap) return;
    const steps = checklistState.steps || [];
    if (!steps.length) {
      wrap.classList.add('hidden');
      wrap.innerHTML = '';
      return;
    }
    wrap.classList.remove('hidden');
    wrap.classList.toggle('open', !!checklistState.open);

    const total = steps.length;
    const doneCount = steps.filter((s) => s.status === 'done').length;
    const activeStep = steps.find((s) => s.status === 'in_progress');
    const allDone = doneCount === total;
    const pct = total ? Math.round((doneCount / total) * 100) : 0;

    const currentLabel = activeStep
      ? activeStep.title
      : allDone
      ? 'All steps complete'
      : `${total - doneCount} remaining`;

    wrap.innerHTML = `
      <div class="nw-cl-head" role="button" tabindex="0" aria-expanded="${!!checklistState.open}">
        <span class="nw-cl-badge ${allDone ? 'done' : ''}">
          ${allDone ? '✓' : activeStep ? '<span class="nw-spin" style="width:10px;height:10px;border-width:1.6px"></span>' : '•'}
          <span>${doneCount}/${total} steps</span>
        </span>
        <span class="nw-cl-title">${esc(checklistState.title)}</span>
        <span class="nw-cl-current">${esc(currentLabel)}</span>
        <span class="nw-cl-chev"><svg class="icon" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></span>
      </div>
      <div class="nw-cl-bar"><div class="nw-cl-bar-fill" style="width:${pct}%"></div></div>
      <div class="nw-cl-list">
        ${steps
          .map(
            (s) => `
          <div class="nw-cl-item ${esc(s.status || 'pending')}">
            <span class="nw-cl-ico">${stepStatusIcon(s.status)}</span>
            <span>${esc(s.title)}</span>
          </div>`
          )
          .join('')}
      </div>
    `;

    const head = $('.nw-cl-head', wrap);
    if (head) {
      head.onclick = () => {
        checklistState.open = !checklistState.open;
        wrap.classList.toggle('open', checklistState.open);
        head.setAttribute('aria-expanded', String(checklistState.open));
      };
    }
  }

  function setChecklist(steps, title) {
    checklistState.steps = Array.isArray(steps)
      ? steps.map((s) => ({
          title: String(s.title || s.name || s.label || 'Step'),
          status: ['done', 'in_progress', 'pending', 'failed', 'skipped'].includes(s.status)
            ? s.status
            : 'pending',
        }))
      : [];
    if (title) checklistState.title = String(title);
    renderChecklist();
  }

  function clearChecklist() {
    checklistState.steps = [];
    renderChecklist();
  }

  /* -------------------------------------------------------------------------- */
  /* 2. Collapsible Activity & Timeline Feed                                    */
  /* -------------------------------------------------------------------------- */
  function createThoughtBlock(opts = {}) {
    const dur = opts.durationSec != null ? `${Number(opts.durationSec).toFixed(1)}s` : '';
    const label = opts.live ? 'Thinking…' : dur ? `Thought for ${dur}` : 'Thought';
    const el = document.createElement('div');
    el.className = 'nw-thought' + (opts.collapsed === false ? ' open' : '');
    el.innerHTML = `
      <div class="nw-thought-head">
        <svg class="icon" style="color:#A855F7" viewBox="0 0 24 24"><path d="M12 3l2.2 5.4L20 10l-5.8 1.6L12 17l-2.2-5.4L4 10l5.8-1.6z"/></svg>
        <span>${esc(label)}</span>
        <span class="nw-thought-chev"><svg class="icon" style="width:13px;height:13px" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg></span>
      </div>
      <div class="nw-thought-body">${esc(opts.text || '')}</div>
    `;
    $('.nw-thought-head', el).onclick = () => el.classList.toggle('open');
    return el;
  }

  function activityIcon(type) {
    if (type === 'created') return '<svg class="icon" style="color:var(--ok)" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M12 18v-6M9 15h6"/></svg>';
    if (type === 'edited') return '<svg class="icon" style="color:#FB923C" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
    if (type === 'command') return '<svg class="icon" style="color:#F472B6" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/></svg>';
    if (type === 'image') return '<svg class="icon" style="color:#22D3EE" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5L5 20"/></svg>';
    return '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v4l3 2"/></svg>';
  }

  function defaultActivityLabel(type) {
    if (type === 'created') return 'Created file';
    if (type === 'edited') return 'Edited file';
    if (type === 'command') return 'Ran command';
    if (type === 'image') return 'Analyzed image';
    return 'Activity';
  }

  function _fileLangBadge(target) {
    const t = String(target || '').toLowerCase();
    if (t.endsWith('.js') || t.includes('.js ')) return '<span class="agy-lang-b js">JS</span>';
    if (t.endsWith('.ts') || t.endsWith('.tsx')) return '<span class="agy-lang-b ts">TS</span>';
    if (t.endsWith('.py') || t.includes('.py ')) return '<span class="agy-lang-b py">PY</span>';
    if (t.endsWith('.html') || t.endsWith('.xml')) return '<span class="agy-lang-b html">&lt;/&gt;</span>';
    if (t.endsWith('.css')) return '<span class="agy-lang-b css">#</span>';
    if (t.endsWith('.json')) return '<span class="agy-lang-b json">{}</span>';
    if (t.endsWith('.mp4') || t.endsWith('.jsx')) return '<span class="agy-lang-b vid">▶</span>';
    if (t.endsWith('.pptx') || t.endsWith('.svg')) return '<span class="agy-lang-b des">◆</span>';
    return '';
  }

  function createActivityItem(opts = {}) {
    const type = opts.type || 'tool';
    const label = opts.label || defaultActivityLabel(type);
    const hasDiff = opts.added != null || opts.removed != null || type === 'created' || type === 'edited';
    const added = Number(opts.added || 0);
    const removed = Number(opts.removed || 0);
    const langBadge = _fileLangBadge(opts.target || '');

    const diffHtml = hasDiff
      ? `<span class="nw-diff-pill">
           <span class="nw-diff-add">+${added}</span>
           <span class="${removed > 0 ? 'nw-diff-del' : 'nw-diff-zero'}">-${removed}</span>
         </span>`
      : '';

    const el = document.createElement('div');
    el.className = 'nw-timeline-item' + (opts.open ? ' open' : '');
    el.innerHTML = `
      <div class="nw-tl-head">
        <span class="nw-tl-ico">${activityIcon(type)}</span>
        <span class="nw-tl-label">${esc(label)}</span>
        ${langBadge}
        <span class="nw-tl-target">${esc(opts.target || '')}</span>
        ${diffHtml}
        ${opts.duration ? `<span class="nw-tl-dur">${esc(opts.duration)}</span>` : ''}
        <span class="nw-tl-chev"><svg class="icon" style="width:13px;height:13px" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg></span>
      </div>
      <div class="nw-tl-body">${opts.thumbnail ? `<img class="nw-tl-thumb" src="${esc(opts.thumbnail)}" alt="Analyzed image" />` : ''}${esc(opts.output || '')}</div>
    `;
    const body = $('.nw-tl-body', el);
    if (!opts.output && !opts.thumbnail) {
      body.style.display = 'none';
      $('.nw-tl-chev', el).style.visibility = 'hidden';
    } else {
      $('.nw-tl-head', el).onclick = () => el.classList.toggle('open');
    }
    return el;
  }

  function createSummaryDiffCard(opts = {}) {
    const files = Array.isArray(opts.files) ? opts.files : [];
    const totalAdd = files.reduce((s, f) => s + Number(f.added || 0), 0);
    const totalDel = files.reduce((s, f) => s + Number(f.removed || 0), 0);
    const el = document.createElement('div');
    el.className = 'nw-diff-summary';
    el.innerHTML = `
      <div class="nw-ds-head">
        <svg class="icon" style="color:var(--link)" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>
        <span class="nw-ds-title">${files.length} file${files.length === 1 ? '' : 's'} changed</span>
        <span class="nw-diff-pill"><span class="nw-diff-add">+${totalAdd}</span><span class="${totalDel > 0 ? 'nw-diff-del' : 'nw-diff-zero'}">-${totalDel}</span></span>
        <span class="nw-tl-chev"><svg class="icon" style="width:13px;height:13px" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg></span>
        <button type="button" class="nw-ds-review">Review</button>
      </div>
      <div class="nw-ds-files">
        ${files
          .map(
            (f) => `
          <div class="nw-ds-file">
            <span>${esc(f.path || f.name || 'file')}</span>
            <span class="nw-diff-pill"><span class="nw-diff-add">+${Number(f.added || 0)}</span><span class="${Number(f.removed || 0) > 0 ? 'nw-diff-del' : 'nw-diff-zero'}">-${Number(f.removed || 0)}</span></span>
          </div>`
          )
          .join('')}
      </div>
    `;
    $('.nw-ds-head', el).onclick = (e) => {
      if (e.target.closest('.nw-ds-review')) return;
      el.classList.toggle('open');
    };
    $('.nw-ds-review', el).onclick = (e) => {
      e.stopPropagation();
      if (typeof opts.onReview === 'function') {
        opts.onReview(files);
        return;
      }
      const art = $('#art');
      const reviewTab = $('#artTabs button[data-t="review"]');
      if (art && reviewTab) {
        art.classList.add('on');
        reviewTab.click();
      }
      global.dispatchEvent(new CustomEvent('nix:review', { detail: { files } }));
    };
    return el;
  }

  function createActionBar(opts = {}) {
    const bar = document.createElement('div');
    bar.className = 'nw-action-bar';
    bar.innerHTML = `
      <button type="button" class="nw-act-btn nw-copy" title="Copy response">
        <svg viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
        <span>Copy</span>
      </button>
      <button type="button" class="nw-act-btn nw-up" title="Helpful">
        <svg viewBox="0 0 24 24"><path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>
      </button>
      <button type="button" class="nw-act-btn nw-down" title="Not helpful">
        <svg viewBox="0 0 24 24"><path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3zm7-13h2.67A2.31 2.31 0 0 1 22 4v7a2.31 2.31 0 0 1-2.33 2H17"/></svg>
      </button>
      <span class="nw-act-ts">${esc(formatTime(opts.timestamp))}</span>
    `;

    const copyBtn = $('.nw-copy', bar);
    const upBtn = $('.nw-up', bar);
    const downBtn = $('.nw-down', bar);

    copyBtn.onclick = async () => {
      const txt = typeof opts.getText === 'function' ? opts.getText() : opts.text || '';
      try {
        await navigator.clipboard.writeText(txt);
        const sp = $('span', copyBtn);
        if (sp) sp.textContent = 'Copied';
        setTimeout(() => { if (sp) sp.textContent = 'Copy'; }, 1500);
      } catch {
        notify('Clipboard unavailable');
      }
      if (typeof opts.onCopy === 'function') opts.onCopy(txt);
    };

    const setVote = (vote) => {
      upBtn.classList.toggle('active', vote === 'up');
      downBtn.classList.toggle('active', vote === 'down');
      if (typeof opts.onFeedback === 'function') opts.onFeedback(vote);
      global.dispatchEvent(new CustomEvent('nix:feedback', { detail: { vote } }));
    };
    upBtn.onclick = () => setVote(upBtn.classList.contains('active') ? null : 'up');
    downBtn.onclick = () => setVote(downBtn.classList.contains('active') ? null : 'down');
    return bar;
  }

  function enhanceConversationTurn(turnEl) {
    if (!turnEl || turnEl.dataset.nwEnhanced === '1') return;
    // Only attach action bar once the turn has content or finished (.worked)
    const hasWorked = !!$('.worked', turnEl);
    const msgs = $$('.a-msg', turnEl);
    if (!hasWorked && !msgs.length) return;
    if (!$('.nw-action-bar', turnEl)) {
      turnEl.appendChild(
        createActionBar({
          getText: () => $$('.a-msg', turnEl).map((m) => m.innerText).join('\n\n'),
        })
      );
    }
    if (hasWorked) {
      turnEl.dataset.nwEnhanced = '1';
    }
  }

  function observeChatTimeline() {
    const chatInner = $('#chatInner');
    if (!chatInner || chatInner.dataset.nwObserved) return;
    chatInner.dataset.nwObserved = '1';
    const mo = new MutationObserver(() => {
      $$('.a-turn', chatInner).forEach((t) => {
        if ($('.worked', t) && t.dataset.nwEnhanced !== '1') {
          enhanceConversationTurn(t);
        }
      });
    });
    mo.observe(chatInner, { childList: true, subtree: true });
  }

  /* -------------------------------------------------------------------------- */
  /* 3. Workbench Floating Settings Modal (Full 2-Column Layout)              */
  /* -------------------------------------------------------------------------- */
  let activeSettingsTab = 'general';

  function _nwPref(key, fallback) {
    const v = localStorage.getItem('nix.nw.' + key);
    return v == null ? fallback : v;
  }
  function _setNwPref(key, val) {
    localStorage.setItem('nix.nw.' + key, String(val));
  }

  function _svgRing(pct) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    const r = 10, c = 2 * Math.PI * r;
    const off = c * (1 - p / 100);
    const stroke = p > 0 ? '#6fb35b' : '#3a3d47';
    return `<svg width="24" height="24" viewBox="0 0 24 24" class="nw-ring"><circle cx="12" cy="12" r="${r}" fill="none" stroke="rgba(255,255,255,0.12)" stroke-width="2.2"/><circle cx="12" cy="12" r="${r}" fill="none" stroke="${stroke}" stroke-width="2.2" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 12 12)"/></svg>`;
  }

  function _qrCodeSvg() {
    // Crisp decorative scannable-style QR grid for Remote Control preview
    const bits = [
      '1111111010101111111',
      '1000001001001000001',
      '1011101011101011101',
      '1011101000101011101',
      '1011101010001011101',
      '1000001011001000001',
      '1111111010101111111',
      '0000000011000000000',
      '1011011101101011010',
      '0100100010010100101',
      '1101101101011101011',
      '0000000010100010100',
      '1111111011011010111',
      '1000001000100101001',
      '1011101011011011101',
      '1011101001100100110',
      '1011101010011010101',
      '1000001011001101000',
      '1111111001101011101',
    ];
    let rects = '';
    bits.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) {
        if (row[x] === '1') rects += `<rect x="${x + 1}" y="${y + 1}" width="1" height="1" fill="#0b0c10"/>`;
      }
    });
    return `<svg viewBox="0 0 21 21" width="76" height="76" style="background:#ffffff;border-radius:6px;display:block;flex:none">${rects}</svg>`;
  }

  function ensureSettingsScaffold() {
    const page = $('#page-settings');
    if (!page) return null;
    if ($('#nwSetShell', page)) return page;

    // Collect all existing real Nix settings controls so zero backend bindings break
    const legacyBox = document.createElement('div');
    legacyBox.id = 'nwLegacySettingsHost';
    legacyBox.className = 'nw-legacy-host';
    while (page.firstChild) {
      legacyBox.appendChild(page.firstChild);
    }

    const backdrop = document.createElement('div');
    backdrop.className = 'nw-set-backdrop';
    backdrop.onclick = () => {
      if (typeof global.closeSettingsModal === 'function') global.closeSettingsModal();
    };

    const shell = document.createElement('div');
    shell.id = 'nwSetShell';
    shell.className = 'nw-set-shell';
    shell.innerHTML = `
      <aside class="nw-set-nav">
        <div class="nw-set-nav-scroll">
          <div class="nw-set-grp">Settings</div>
          <button type="button" class="nw-nav-btn on" data-nwtab="general">General</button>
          <button type="button" class="nw-nav-btn" data-nwtab="application">Application</button>
          <button type="button" class="nw-nav-btn" data-nwtab="appearance">Appearance</button>
          <button type="button" class="nw-nav-btn" data-nwtab="shortcuts">Shortcuts</button>
          <button type="button" class="nw-nav-btn" data-nwtab="notifications">Notifications</button>
          <button type="button" class="nw-nav-btn" data-nwtab="models">Models</button>
          <button type="button" class="nw-nav-btn" data-nwtab="browser">Browser</button>

          <div class="nw-set-grp" style="margin-top:12px">Nix Agent</div>
          <button type="button" class="nw-nav-btn" data-nwtab="providers">Providers &amp; Bridge</button>
          <button type="button" class="nw-nav-btn" data-nwtab="mcp">MCP Servers</button>
          <button type="button" class="nw-nav-btn" data-nwtab="memory">Memory Bank</button>
          <button type="button" class="nw-nav-btn" data-nwtab="loop">LoopAgent</button>
          <button type="button" class="nw-nav-btn" data-nwtab="custom">Customizations</button>
          <button type="button" class="nw-nav-btn" data-nwtab="automations">Automations</button>

          <div class="nw-set-grp" style="margin-top:12px">Projects</div>
          <div id="nwSetProjects"></div>

          <div class="nw-set-grp" style="margin-top:12px">Not in Project</div>
          <button type="button" class="nw-nav-btn" data-nwtab="conversations">Conversations</button>
        </div>
        <div class="nw-set-nav-foot">
          <button type="button" class="nw-nav-btn" id="nwFeedbackBtn">Give Feedback</button>
          <div class="nw-set-div"></div>
          <button type="button" class="nw-set-profile" data-nwtab="account" id="nwProfileBtn">
            <span class="nw-prof-ava">N</span>
            <span class="nw-prof-txt">
              <b id="nwProfName">Nix User</b>
              <span id="nwProfEmail">Sign in with Google</span>
            </span>
          </button>
        </div>
      </aside>
      <div class="nw-set-main">
        <button type="button" class="nw-set-close" id="nwSetCloseBtn" title="Close Settings (Esc)" aria-label="Close Settings">
          <svg class="icon" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>
        </button>
        <div class="nw-set-body" id="nwSetBody">
          <div id="nw-panel-general" class="nw-panel on"></div>
          <div id="nw-panel-application" class="nw-panel"></div>
          <div id="nw-panel-appearance" class="nw-panel"></div>
          <div id="nw-panel-shortcuts" class="nw-panel"></div>
          <div id="nw-panel-notifications" class="nw-panel"></div>
          <div id="nw-panel-models" class="nw-panel"></div>
          <div id="nw-panel-browser" class="nw-panel"></div>
          <div id="nw-panel-account" class="nw-panel"></div>
          <div id="nw-panel-conversations" class="nw-panel"></div>
          <div id="nw-panel-providers" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-mcp" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-memory" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-loop" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-custom" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-automations" class="nw-panel"><div class="muted">Loading…</div></div>
          <div id="nw-panel-legacy-bucket" style="display:none"></div>
        </div>
      </div>
    `;

    page.appendChild(backdrop);
    page.appendChild(shell);
    $('#nw-panel-legacy-bucket', shell).appendChild(legacyBox);

    $('#nwSetCloseBtn', shell).onclick = () => {
      if (typeof global.closeSettingsModal === 'function') global.closeSettingsModal();
    };
    $('#nwFeedbackBtn', shell).onclick = () => {
      notify('Feedback noted — thank you for building with Nix Agent!');
    };

    $$('[data-nwtab]', shell).forEach((btn) => {
      btn.onclick = () => openSettingsTab(btn.dataset.nwtab);
    });

    _syncSettingsProfileAndProjects();
    return page;
  }

  function _syncSettingsProfileAndProjects() {
    const email = googleAuthState.account_email || '';
    const nameEl = $('#nwProfName');
    const emailEl = $('#nwProfEmail');
    if (nameEl) nameEl.textContent = email ? email.split('@')[0] : 'Nix User';
    if (emailEl) emailEl.textContent = email || 'Sign in with Google';

    const pBox = $('#nwSetProjects');
    if (pBox) {
      let projs = [];
      try { projs = JSON.parse(localStorage.getItem('nix.projects') || '[]'); } catch {}
      const list = ['Nix Agent', ...projs.filter((x) => x && x !== 'Nix Agent')];
      pBox.innerHTML =
        list
          .slice(0, 5)
          .map((p) => `<button type="button" class="nw-nav-btn nw-proj-jump" data-pjump="${esc(p)}">${esc(p)}</button>`)
          .join('') +
        (list.length > 5 ? `<div class="nw-set-showall">Show All (${list.length})</div>` : '');
      $$('.nw-proj-jump', pBox).forEach((b) => {
        b.onclick = () => {
          const target = b.dataset.pjump === 'Nix Agent' ? '' : b.dataset.pjump;
          const btn = $(`#projList [data-proj="${CSS.escape(target)}"]`);
          if (btn) btn.click();
          if (typeof global.closeSettingsModal === 'function') global.closeSettingsModal();
        };
      });
    }
  }

  function _renderGeneralSettings() {
    const box = $('#nw-panel-general');
    if (!box) return;
    const layout = _nwPref('layout', 'se');
    const queued = _nwPref('queued', 'queue');
    const sendKey = _nwPref('sendKey', 'enter');
    const permLocal = localStorage.getItem('nix.permMode') || localStorage.getItem('nix.preset') || 'turbo';
    const permRemote = _nwPref('permRemote', 'turbo');
    const voiceVol = Number(_nwPref('voiceVol', '100'));
    const voiceName = _nwPref('voiceName', 'Tari');

    box.innerHTML = `
      <h2 class="nw-h2">General</h2>
      <p class="nw-sub">Manage core workspace layout, permissions, input behavior, and voice preferences.</p>

      <div class="nw-sec-lbl">Interface Layout</div>
      <div class="nw-layout-grid">
        <button type="button" class="nw-layout-card${layout === 'kw' ? ' on' : ''}" data-layout="kw">
          <div class="nw-lc-ico"><svg class="icon" viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg></div>
          <b>Knowledge Work</b>
          <span>Focused on documents, research, and agentic workflows.</span>
        </button>
        <button type="button" class="nw-layout-card${layout === 'se' ? ' on' : ''}" data-layout="se">
          <div class="nw-lc-ico"><svg class="icon" viewBox="0 0 24 24"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg></div>
          <b>Software Engineering</b>
          <span>Optimized for code review, terminal, files, and multi-agent tasks.</span>
        </button>
      </div>

      <div class="nw-sec-lbl">Permissions</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>This computer</b><span>Default permission level for local commands and file edits.</span></div>
          <select class="nw-sel" id="nwPermLocal">
            <option value="review"${permLocal === 'review' ? ' selected' : ''}>Request Review</option>
            <option value="default"${permLocal === 'default' ? ' selected' : ''}>Default</option>
            <option value="auto"${permLocal === 'auto' ? ' selected' : ''}>Auto</option>
            <option value="turbo"${permLocal === 'turbo' ? ' selected' : ''}>Turbo</option>
          </select>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Remote</b><span>Default permission level for remote or SSH relay agents.</span></div>
          <select class="nw-sel" id="nwPermRemote">
            <option value="review"${permRemote === 'review' ? ' selected' : ''}>Request Review</option>
            <option value="auto"${permRemote === 'auto' ? ' selected' : ''}>Auto</option>
            <option value="turbo"${permRemote === 'turbo' ? ' selected' : ''}>Turbo</option>
          </select>
        </div>
        <button type="button" class="nw-row nw-row-btn" id="nwPermAdvBtn">
          <div class="nw-row-t"><b>Advanced</b><span>Autonomy level (L1–L5) and LoopAgent verification gates.</span></div>
          <span class="nw-chev">›</span>
        </button>
      </div>

      <div class="nw-sec-lbl">Input Box</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Queued messages</b><span>Choose what happens when you send while Nix is streaming.</span></div>
          <div class="nw-seg" data-seg="queued">
            <button type="button" class="${queued === 'queue' ? 'on' : ''}" data-val="queue">Queue</button>
            <button type="button" class="${queued === 'now' ? 'on' : ''}" data-val="now">Send Immediately</button>
          </div>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Send message</b><span>Keyboard shortcut to submit prompts from the composer.</span></div>
          <div class="nw-seg" data-seg="sendKey">
            <button type="button" class="${sendKey === 'enter' ? 'on' : ''}" data-val="enter">Enter</button>
            <button type="button" class="${sendKey === 'ctrl' ? 'on' : ''}" data-val="ctrl">Ctrl+Enter</button>
          </div>
        </div>
      </div>

      <div class="nw-sec-lbl">Voice mode</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Voice</b><span>${esc(voiceName)} · Spoken voice used in Live Voice mode.</span></div>
          <button type="button" class="nw-pill-btn" id="nwVoiceChangeBtn">Change</button>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Microphone</b><span>Audio input device for voice dictation and Live mode.</span></div>
          <select class="nw-sel" id="nwMicSel"><option>System default</option></select>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Volume</b><span>Live voice playback volume.</span></div>
          <div class="nw-slider-wrap">
            <input type="range" min="0" max="100" value="${voiceVol}" class="nw-slider" id="nwVoiceVol" />
            <span class="nw-slider-val" id="nwVoiceVolVal">${voiceVol}%</span>
          </div>
        </div>
      </div>

      <details class="nw-adv-det">
        <summary>Advanced Settings</summary>
        <div id="nwGenLegacySlot" class="nw-legacy-slot"></div>
      </details>
    `;

    $$('.nw-layout-card', box).forEach((c) => {
      c.onclick = () => {
        _setNwPref('layout', c.dataset.layout);
        $$('.nw-layout-card', box).forEach((x) => x.classList.toggle('on', x === c));
        notify(`Layout: ${c.dataset.layout === 'se' ? 'Software Engineering' : 'Knowledge Work'}`);
      };
    });
    $('#nwPermLocal', box).onchange = (e) => {
      const v = e.target.value;
      localStorage.setItem('nix.permMode', v);
      localStorage.setItem('nix.preset', v === 'review' || v === 'default' ? 'review' : 'turbo');
      const sp = $('#setPreset');
      if (sp) { sp.value = v === 'review' || v === 'default' ? 'review' : 'turbo'; sp.dispatchEvent(new Event('change')); }
      notify(`Local permissions: ${v}`);
    };
    $('#nwPermRemote', box).onchange = (e) => { _setNwPref('permRemote', e.target.value); notify(`Remote permissions: ${e.target.value}`); };
    $('#nwPermAdvBtn', box).onclick = () => openSettingsTab('loop');
    $$('.nw-seg', box).forEach((seg) => {
      $$('button', seg).forEach((b) => {
        b.onclick = () => {
          _setNwPref(seg.dataset.seg, b.dataset.val);
          $$('button', seg).forEach((x) => x.classList.toggle('on', x === b));
        };
      });
    });
    const voices = ['Tari', 'Nova', 'Atlas', 'Orion'];
    $('#nwVoiceChangeBtn', box).onclick = () => {
      const idx = (voices.indexOf(_nwPref('voiceName', 'Tari')) + 1) % voices.length;
      _setNwPref('voiceName', voices[idx]);
      _renderGeneralSettings();
      notify(`Live voice: ${voices[idx]}`);
    };
    const vol = $('#nwVoiceVol', box);
    if (vol) {
      vol.oninput = () => {
        $('#nwVoiceVolVal', box).textContent = vol.value + '%';
        _setNwPref('voiceVol', vol.value);
      };
    }

    // Mount real Agent controls (#setModel, #setEngine, #setPreset, #setEffort, #setProfile) into Advanced slot
    const slot = $('#nwGenLegacySlot', box);
    ['setModel', 'setEngine', 'setPreset', 'setEffort', 'setProfile'].forEach((id) => {
      const row = $('#' + id)?.closest('.setrow');
      if (row && slot) slot.appendChild(row);
    });
  }

  function _renderApplicationSettings() {
    const box = $('#nw-panel-application');
    if (!box) return;
    const prevSleep = _nwPref('preventSleep', '1') === '1';
    const menuBar = _nwPref('menuBar', '1') === '1';
    const remoteOn = _nwPref('remoteCtrl', '1') === '1';
    const autoUpd = _nwPref('autoUpd', '1') === '1';
    const devName = _nwPref('deviceName', 'nix-agent-workstation');
    const verTxt = ($('#setUpdVersion')?.textContent || '2.35.2').trim() || '2.35.2';

    box.innerHTML = `
      <h2 class="nw-h2">Application</h2>
      <p class="nw-sub">Manage Nix Agent app settings.</p>

      <div class="nw-sec-lbl">General</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Prevent sleep</b><span>Prevent the computer from sleeping while the app is running.</span></div>
          <label class="nw-switch"><input type="checkbox" data-pref="preventSleep"${prevSleep ? ' checked' : ''}/><span></span></label>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Keep in menu bar</b><span>Keep the app accessible from the menu bar and running in the background when all windows are closed.</span></div>
          <label class="nw-switch"><input type="checkbox" data-pref="menuBar"${menuBar ? ' checked' : ''}/><span></span></label>
        </div>
      </div>

      <div class="nw-sec-lbl">Remote Control</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Enable Remote Control</b><span>Work with local agents from another device.</span></div>
          <label class="nw-switch"><input type="checkbox" data-pref="remoteCtrl"${remoteOn ? ' checked' : ''}/><span></span></label>
        </div>
        <div class="nw-row nw-row-qr">
          <div class="nw-row-t" style="flex:1">
            <b>Device name</b>
            <input type="text" class="nw-inp" id="nwDevName" value="${esc(devName)}" style="margin-top:6px" />
            <span style="margin-top:6px">Scan the code to open this device in Remote Control, or <a href="#" id="nwCopyRemoteLink" style="color:#60a5fa">copy link</a>.</span>
          </div>
          ${_qrCodeSvg()}
        </div>
      </div>

      <div class="nw-sec-lbl">Notifications</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Notification settings</b><span>To modify notification settings, open your operating system's system preferences.</span></div>
          <button type="button" class="nw-pill-btn" id="nwSysNotifBtn">Open System Preferences</button>
        </div>
      </div>

      <div class="nw-sec-lbl">Version</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>App version</b></div>
          <span class="nw-ver-txt">${esc(verTxt)}</span>
        </div>
      </div>

      <details class="nw-adv-det" open>
        <summary>Advanced Settings</summary>
        <div class="nw-group-card" style="margin-top:10px">
          <div class="nw-row">
            <div class="nw-row-t"><b>Automatic check for updates</b><span>Automatically prompt you to restart the app when a new update is available.</span></div>
            <label class="nw-switch"><input type="checkbox" data-pref="autoUpd"${autoUpd ? ' checked' : ''}/><span></span></label>
          </div>
        </div>
        <div id="nwAppLegacySlot" class="nw-legacy-slot" style="margin-top:10px"></div>
      </details>
    `;

    $$('input[data-pref]', box).forEach((inp) => {
      inp.onchange = () => _setNwPref(inp.dataset.pref, inp.checked ? '1' : '0');
    });
    $('#nwDevName', box).onchange = (e) => _setNwPref('deviceName', e.target.value.trim() || 'nix-agent-workstation');
    $('#nwCopyRemoteLink', box).onclick = (e) => {
      e.preventDefault();
      navigator.clipboard?.writeText(window.location.origin + '/newui/index.html').catch(() => {});
      notify('Remote Control link copied');
    };
    $('#nwSysNotifBtn', box).onclick = () => openSettingsTab('notifications');

    const slot = $('#nwAppLegacySlot', box);
    ['setUpdVersion', 'updSource', 'updStatus', 'updPkgList', 'updBackup', 'restartBtn'].forEach((id) => {
      const row = $('#' + id)?.closest('.setrow');
      if (row && slot) slot.appendChild(row);
    });
  }

  const NW_THEME_PRESETS = {
    workbench_black: {
      name: 'Default Black (Workbench)',
      bg: '#000000',
      shell: '#000000',
      sidebar: '#0b0c10',
      card: '#0e1015',
      fg: '#ffffff',
      accent: '#2F71E3',
    },
    obsidian_carbon: {
      name: 'Obsidian Carbon',
      bg: '#070708',
      shell: '#090a0e',
      sidebar: '#0d0e13',
      card: '#12141b',
      fg: '#ffffff',
      accent: '#2F71E3',
    },
    midnight_slate: {
      name: 'Midnight Slate',
      bg: '#0a0d14',
      shell: '#0d111a',
      sidebar: '#101521',
      card: '#151b29',
      fg: '#f8fafc',
      accent: '#3b82f6',
    },
    oled_pure: {
      name: 'OLED Pure Black',
      bg: '#000000',
      shell: '#000000',
      sidebar: '#050507',
      card: '#090a0d',
      fg: '#ffffff',
      accent: '#38bdf8',
    },
  };

  function applyThemePreset(presetKey) {
    const key = NW_THEME_PRESETS[presetKey] ? presetKey : _nwPref('themePreset', 'workbench_black');
    const p = NW_THEME_PRESETS[key] || NW_THEME_PRESETS.workbench_black;
    _setNwPref('themePreset', key);
    const root = document.documentElement;
    root.style.setProperty('--background', p.bg);
    root.style.setProperty('--shell', p.shell);
    root.style.setProperty('--sidebar', p.sidebar);
    root.style.setProperty('--card', p.card);
    root.style.setProperty('--primary', p.accent);
    document.body.dataset.nwTheme = key;
  }

  function _renderAppearanceSettings() {
    const box = $('#nw-panel-appearance');
    if (!box) return;
    const presetKey = _nwPref('themePreset', 'workbench_black');
    const curP = NW_THEME_PRESETS[presetKey] || NW_THEME_PRESETS.workbench_black;
    const contrast = _nwPref('contrast', 'default');
    const font = _nwPref('font', 'Samsung Sans');
    const fontSize = _nwPref('fontSize', '14px');
    const convW = _nwPref('convWidth', 'default');
    const sr = _nwPref('screenReader', '0') === '1';

    box.innerHTML = `
      <h2 class="nw-h2">Appearance</h2>
      <p class="nw-sub">Customize theme presets, colors, typography, and conversation layout.</p>

      <div class="nw-sec-lbl">Themes</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Theme Preset</b><span>Default uses the pure black Workbench workspace background.</span></div>
          <select class="nw-sel" id="nwThemePresetSel">
            ${Object.entries(NW_THEME_PRESETS)
              .map(([k, v]) => `<option value="${k}"${k === presetKey ? ' selected' : ''}>${esc(v.name)}</option>`)
              .join('')}
          </select>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Contrast</b></div>
          <div class="nw-seg" data-seg="contrast">
            <button type="button" class="${contrast === 'default' ? 'on' : ''}" data-val="default">Default</button>
            <button type="button" class="${contrast === 'strong' ? 'on' : ''}" data-val="strong">Strong</button>
          </div>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Font</b></div>
          <select class="nw-sel" id="nwFontSel">
            ${['Samsung Sans', 'Google Sans', 'Inter', 'System UI'].map((f) => `<option${f === font ? ' selected' : ''}>${f}</option>`).join('')}
          </select>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Font size</b></div>
          <select class="nw-sel" id="nwFontSizeSel">
            ${['13px', '14px', '15px', '16px'].map((s) => `<option${s === fontSize ? ' selected' : ''}>${s}</option>`).join('')}
          </select>
        </div>
      </div>

      <div class="nw-sec-lbl">Dark Theme</div>
      <div class="nw-group-card">
        <div class="nw-row"><div class="nw-row-t"><b>Active Preset</b></div><span class="nw-pill-btn">${esc(curP.name)}</span></div>
        <div class="nw-row"><div class="nw-row-t"><b>Background</b></div><span class="nw-swatch-pill"><i style="background:${curP.bg}"></i>${curP.bg.toUpperCase()}</span></div>
        <div class="nw-row"><div class="nw-row-t"><b>Foreground</b></div><span class="nw-swatch-pill"><i style="background:${curP.fg}"></i>${curP.fg.toUpperCase()}</span></div>
        <div class="nw-row"><div class="nw-row-t"><b>Accent</b></div><span class="nw-swatch-pill"><i style="background:${curP.accent}"></i>${curP.accent.toUpperCase()}</span></div>
        <div class="nw-code-prev">
          <div class="nw-cp-lbl">Code Preview</div>
          <pre><span style="color:#6b7280">// Greet a user by name</span>
<span style="color:#60a5fa">const</span> <span style="color:#93c5fd">greet</span> = (name: <span style="color:#34d399">string</span>) =&gt; {
  <span style="color:#c084fc">return</span> <span style="color:#fbbf24">\`Hello, \${name}!\`</span>;
};</pre>
        </div>
      </div>

      <details class="nw-adv-det" open>
        <summary>Advanced Settings</summary>
        <div class="nw-sec-lbl" style="margin-top:12px">Chat Layout</div>
        <div class="nw-group-card">
          <div class="nw-row">
            <div class="nw-row-t"><b>Conversation width</b><span>Configure the maximum width of the conversation panel.</span></div>
            <div class="nw-seg" data-seg="convWidth">
              ${['narrow', 'default', 'wide', 'fill'].map((w) => `<button type="button" class="${convW === w ? 'on' : ''}" data-val="${w}">${w[0].toUpperCase() + w.slice(1)}</button>`).join('')}
            </div>
          </div>
        </div>
        <div class="nw-sec-lbl">Accessibility</div>
        <div class="nw-group-card">
          <div class="nw-row">
            <div class="nw-row-t"><b>Screen reader mode</b><span>Optimize the interface and terminal output for screen readers.</span></div>
            <label class="nw-switch"><input type="checkbox" id="nwSrToggle"${sr ? ' checked' : ''}/><span></span></label>
          </div>
        </div>
        <div id="nwApp3dSlot" class="nw-legacy-slot" style="margin-top:10px"></div>
      </details>
    `;

    $('#nwThemePresetSel', box).onchange = (e) => {
      applyThemePreset(e.target.value);
      _renderAppearanceSettings();
      notify(`Theme: ${NW_THEME_PRESETS[e.target.value]?.name || e.target.value}`);
    };
    const widthMap = { narrow: '40rem', default: '48rem', wide: '60rem', fill: '96%' };
    $$('.nw-seg', box).forEach((seg) => {
      $$('button', seg).forEach((b) => {
        b.onclick = () => {
          _setNwPref(seg.dataset.seg, b.dataset.val);
          $$('button', seg).forEach((x) => x.classList.toggle('on', x === b));
          if (seg.dataset.seg === 'convWidth') {
            document.documentElement.style.setProperty('--max-conversation', widthMap[b.dataset.val] || '48rem');
          }
        };
      });
    });
    $('#nwFontSel', box).onchange = (e) => _setNwPref('font', e.target.value);
    $('#nwFontSizeSel', box).onchange = (e) => _setNwPref('fontSize', e.target.value);
    $('#nwSrToggle', box).onchange = (e) => _setNwPref('screenReader', e.target.checked ? '1' : '0');

    const slot = $('#nwApp3dSlot', box);
    ['vizToggle', 'miniToggle', 'aiTheme', 'setSwarmSize', 'replayBoot'].forEach((id) => {
      const row = $('#' + id)?.closest('.setrow');
      if (row && slot) slot.appendChild(row);
    });
  }

  function _renderShortcutsSettings() {
    const box = $('#nw-panel-shortcuts');
    if (!box) return;
    const groups = [
      {
        name: 'Navigation',
        items: [
          ['Open Conversation Picker', 'Ctrl + K'],
          ['Open File Search', 'Ctrl + P'],
          ['Open Command Palette', 'Ctrl + Shift + P'],
          ['New Conversation', 'Ctrl + N'],
          ['Close Tab', 'Ctrl + W'],
          ['Go Back', 'Ctrl + ['],
          ['Go Forward', 'Ctrl + ]'],
          ['Open Settings', 'Ctrl + ,'],
        ],
      },
      {
        name: 'Automations',
        items: [
          ['New Tab', 'Ctrl + T'],
          ['Reopen Closed Tab', 'Ctrl + Shift + T'],
          ['Select Previous Conversation', 'Alt + ↑'],
          ['Select Next Conversation', 'Alt + ↓'],
        ],
      },
      {
        name: 'Conversation',
        items: [
          ['Focus Input', 'Ctrl + L'],
          ['Cancel Generation', 'Ctrl + D'],
          ['Toggle Model Selector', 'Ctrl + /'],
          ['Toggle Project Selector', 'Ctrl + ;'],
          ['Toggle Voice Recording', 'Ctrl + M'],
          ['Mute Voice Mic', 'Alt + M'],
          ['Mute Voice Speaker', 'Alt + Shift + M'],
        ],
      },
    ];
    box.innerHTML = `
      <h2 class="nw-h2">Shortcuts</h2>
      <p class="nw-sub">Keyboard shortcuts for quick navigation and control.</p>
      <input type="text" class="nw-inp" id="nwScSearch" placeholder="Search shortcuts..." style="margin-bottom:14px" />
      <div id="nwScList"></div>
    `;
    const render = (q = '') => {
      const low = q.trim().toLowerCase();
      $('#nwScList', box).innerHTML = groups
        .map((g) => {
          const rows = g.items.filter(([lbl, k]) => !low || lbl.toLowerCase().includes(low) || k.toLowerCase().includes(low));
          if (!rows.length) return '';
          return `<div class="nw-sec-lbl">${g.name}</div><div class="nw-group-card">${rows
            .map(([lbl, k]) => `<div class="nw-row"><div class="nw-row-t"><b>${lbl}</b></div><kbd class="nw-kbd">${k}</kbd></div>`)
            .join('')}</div>`;
        })
        .join('') || '<div class="muted">No matching shortcuts.</div>';
    };
    render();
    $('#nwScSearch', box).oninput = (e) => render(e.target.value);
  }

  function _renderNotificationsSettings() {
    const box = $('#nw-panel-notifications');
    if (!box) return;
    const notifOn = _nwPref('notifAgent', '1') === '1';
    const soundOn = _nwPref('soundAgent', '1') === '1';
    const vol = Number(_nwPref('notifVol', '100'));
    box.innerHTML = `
      <h2 class="nw-h2">Notifications</h2>
      <p class="nw-sub">Manage your notification preferences.</p>

      <div class="nw-sec-lbl">General</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Enable notifications for agent</b><span>Show system notifications when your action is needed or the agent finishes.</span></div>
          <label class="nw-switch"><input type="checkbox" id="nwNotifOn"${notifOn ? ' checked' : ''}/><span></span></label>
        </div>
      </div>

      <div class="nw-sec-lbl">Sound</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Enable sounds for agent</b><span>Play a sound when your action is needed or the agent finishes.</span></div>
          <label class="nw-switch"><input type="checkbox" id="nwSoundOn"${soundOn ? ' checked' : ''}/><span></span></label>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Volume</b><span>Set the volume of agent sounds.</span></div>
          <div class="nw-slider-wrap">
            <input type="range" min="0" max="100" value="${vol}" class="nw-slider" id="nwNotifVol" />
            <span class="nw-slider-val" id="nwNotifVolVal">${vol}%</span>
          </div>
        </div>
      </div>
    `;
    $('#nwNotifOn', box).onchange = (e) => _setNwPref('notifAgent', e.target.checked ? '1' : '0');
    $('#nwSoundOn', box).onchange = (e) => _setNwPref('soundAgent', e.target.checked ? '1' : '0');
    const v = $('#nwNotifVol', box);
    v.oninput = () => { $('#nwNotifVolVal', box).textContent = v.value + '%'; _setNwPref('notifVol', v.value); };
  }

  function _normalizeModelPrefId(raw, liveModels, fallbackId) {
    const val = String(raw || '').trim();
    const list = Array.isArray(liveModels) ? liveModels : [];
    if (val && list.some((m) => m && m.id === val)) return val;
    if (val) {
      const slug = val.toLowerCase().replace(/[^a-z0-9./:-]+/g, '-').replace(/^-+|-+$/g, '');
      const bySlug = list.find((m) => m && (String(m.id || '').toLowerCase() === slug || String(m.name || '').toLowerCase() === val.toLowerCase()));
      if (bySlug) return bySlug.id;
    }
    if (fallbackId && list.some((m) => m && m.id === fallbackId)) return fallbackId;
    return (list[0] && list[0].id) || fallbackId || '';
  }

  function _renderModelsSettings() {
    const box = $('#nw-panel-models');
    if (!box) return;
    const planLabel = googleAuthState.plan || (googleAuthState.verified ? 'Google AI Pro' : 'Sign in to connect');
    const overage = _nwPref('overage', '0') === '1';
    const liveModels = (global.state && Array.isArray(global.state.models) && global.state.models.length)
      ? global.state.models
      : [];
    const activeChatModel = (global.state && global.state.model) || localStorage.getItem('nix.model') || '';
    const orch = _normalizeModelPrefId(_nwPref('orchModel', ''), liveModels, activeChatModel);
    const exec = _normalizeModelPrefId(_nwPref('execModel', ''), liveModels, activeChatModel);

    const buildModelOpts = (selectedId) => {
      if (!liveModels.length) {
        return `<option value="${esc(selectedId)}">${esc(selectedId || 'Loading live models…')}</option>`;
      }
      return liveModels
        .map((m) => `<option value="${esc(m.id)}"${m.id === selectedId ? ' selected' : ''}>${esc(m.name || m.id)}</option>`)
        .join('');
    };

    box.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px">
        <h2 class="nw-h2" style="margin:0">Models &amp; Usage</h2>
        <button type="button" class="icon-btn" id="nwModRefBtn" title="Refresh quota &amp; models" style="width:26px;height:26px;color:#9ca3af"><svg class="icon" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5"/></svg></button>
      </div>
      <p class="nw-sub">Manage your live model routing, quota, and credits.</p>

      <div class="nw-sec-lbl">Plan</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Your plan: ${esc(planLabel)}</b><span>Switch or refresh your Google / Workbench account anytime for fresh quota.</span></div>
          <button type="button" class="nw-btn-blue" id="nwModPlanBtn">${googleAuthState.verified ? 'Switch Account' : 'Sign in'}</button>
        </div>
      </div>

      <div class="nw-sec-lbl">Model Credits</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Enable AI credit overages</b><span>When toggled on, Nix will use AI credits to fulfill model requests once you're out of model quota.</span></div>
          <label class="nw-switch"><input type="checkbox" id="nwOverageTog"${overage ? ' checked' : ''}/><span></span></label>
        </div>
      </div>

      <div class="nw-sec-lbl">Orchestrator Settings</div>
      <p class="nw-sub" style="margin-top:-2px">Choose the live models used for Tasks &amp; ADK execution. All selections route directly to real authenticated backends.</p>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Orchestrator Model</b><span>Plans the work, makes design decisions, and reviews the result.</span></div>
          <select class="nw-sel" id="nwOrchSel">
            ${buildModelOpts(orch)}
          </select>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Executor Model</b><span>Carries out the plan: searches, edits, builds, and tests.</span></div>
          <select class="nw-sel" id="nwExecSel">
            ${buildModelOpts(exec)}
          </select>
        </div>
      </div>

      <div class="nw-sec-lbl">Live Model Usage</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Weekly Limit Remaining</b><span id="nwWeeklySub">Fetching live telemetry…</span></div>
          <div class="nw-quota-ring" id="nwWeeklyRing"><b>—</b>${_svgRing(0)}</div>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Five Hour Limit Remaining</b><span id="nwFiveHSub">Rolling 5-hour rate window.</span></div>
          <div class="nw-quota-ring" id="nwFiveHRing"><b>—</b>${_svgRing(0)}</div>
        </div>
      </div>

      <div class="nw-sec-lbl">Offline Video, Cutout &amp; Viral Reel AI Models</div>
      <div class="nw-group-card" id="nwOfflineMediaModelsBox">
        <div class="nw-row"><div class="nw-row-t"><b>Loading offline media models…</b><span>RVM Character Cutout, BiRefNet, SAM 2, Faster-Whisper, Real-ESRGAN</span></div></div>
      </div>

      <details class="nw-adv-det">
        <summary>Workspace, CLI Account &amp; Custom Providers</summary>
        <div id="nwModLegacySlot" class="nw-legacy-slot" style="margin-top:10px"></div>
      </details>
    `;

    // Populate live Offline Media & Cutout Models download manager
    const loadOfflineModels = async () => {
      const mBox = $('#nwOfflineMediaModelsBox', box);
      if (!mBox) return;
      try {
        const d = await API.get('/api/adk/media-models');
        const list = d.models || [];
        mBox.innerHTML = list.map((m) => `
          <div class="nw-row">
            <div class="nw-row-t">
              <b>${esc(m.name)} <span style="font-size:11px;color:#8e9099;font-weight:400">(${m.size_mb} MB · ${esc(m.category)})</span></b>
              <span>${esc(m.description)}</span>
            </div>
            <button type="button" class="${m.installed ? 'nw-pill-btn' : 'nw-btn-blue'} nw-dl-media-btn" data-mmid="${esc(m.id)}" ${m.installed ? 'disabled' : ''}>
              ${m.installed ? 'Installed ✓' : 'Download'}
            </button>
          </div>
        `).join('');
        $$('.nw-dl-media-btn', mBox).forEach((b) => {
          b.onclick = async () => {
            b.disabled = true;
            b.textContent = 'Downloading…';
            try {
              const r = await API.post('/api/adk/media-models/download', { model_id: b.dataset.mmid });
              notify(r.ok ? `Installed ${b.dataset.mmid}` : `Error: ${r.error}`);
              loadOfflineModels();
            } catch (err) {
              notify('Download failed: ' + err.message);
              b.disabled = false;
              b.textContent = 'Retry';
            }
          };
        });
      } catch (err) {
        mBox.innerHTML = `<div class="nw-row"><div class="nw-row-t"><b>Offline models unavailable</b><span>${esc(err.message)}</span></div></div>`;
      }
    };
    loadOfflineModels();

    // Refresh live models & live usage telemetry from backend (never static prototype data)
    (async () => {
      try {
        if (!liveModels.length) {
          const md = await API.get('/api/models');
          const list = md && Array.isArray(md.models) ? md.models : [];
          if (list.length) {
            if (global.state) global.state.models = list;
            const oSel = $('#nwOrchSel', box);
            const eSel = $('#nwExecSel', box);
            const oId = _normalizeModelPrefId(_nwPref('orchModel', ''), list, activeChatModel || md.default || '');
            const eId = _normalizeModelPrefId(_nwPref('execModel', ''), list, activeChatModel || md.default || '');
            if (oSel) oSel.innerHTML = list.map((m) => `<option value="${esc(m.id)}"${m.id === oId ? ' selected' : ''}>${esc(m.name || m.id)}</option>`).join('');
            if (eSel) eSel.innerHTML = list.map((m) => `<option value="${esc(m.id)}"${m.id === eId ? ' selected' : ''}>${esc(m.name || m.id)}</option>`).join('');
          }
        }
      } catch {}
      try {
        const u = await API.get('/api/usage');
        const pv = (u && u.providers) || {};
        const primary = pv.antigravity || pv.gemini_account || pv.gemini || null;
        const wRing = $('#nwWeeklyRing', box);
        const fRing = $('#nwFiveHRing', box);
        const wSub = $('#nwWeeklySub', box);
        if (primary && wRing && fRing) {
          const wp = Math.max(0, Math.min(100, Number(primary.weekly_pct_left ?? 100)));
          const fp = Math.max(0, Math.min(100, Number(primary.five_h_pct_left ?? 100)));
          wRing.innerHTML = `<b>${wp}%</b>${_svgRing(wp)}`;
          fRing.innerHTML = `<b>${fp}%</b>${_svgRing(fp)}`;
          if (wSub) wSub.textContent = `Resets in ${primary.weekly_reset_in || '7d'} · live telemetry`;
        } else if (wSub) {
          wSub.textContent = 'Quota automatically refreshes on your billing cycle.';
        }
      } catch {}
    })();

    $('#nwModRefBtn', box).onclick = async () => {
      await refreshGoogleAuthStatus(true);
      if (typeof global.loadModels === 'function') global.loadModels().catch(() => {});
      _renderModelsSettings();
      notify('Models & quota refreshed');
    };
    $('#nwModPlanBtn', box).onclick = () => {
      const c = $('#nwGoogleAuthCircle');
      if (c) c.click();
    };
    $('#nwOverageTog', box).onchange = (e) => _setNwPref('overage', e.target.checked ? '1' : '0');
    $('#nwOrchSel', box).onchange = (e) => { _setNwPref('orchModel', e.target.value); notify(`Orchestrator: ${e.target.value}`); };
    $('#nwExecSel', box).onchange = (e) => { _setNwPref('execModel', e.target.value); notify(`Executor: ${e.target.value}`); };

    const slot = $('#nwModLegacySlot', box);
    ['setWorkspace', 'setNixAuth', 'setModelHealth', 'customOpenaiUrl', 'fbStatus', 'fbProjectId'].forEach((id) => {
      const row = $('#' + id)?.closest('.setrow');
      if (row && slot) slot.appendChild(row);
    });
  }

  function _renderBrowserSettings() {
    const box = $('#nw-panel-browser');
    if (!box) return;
    const openIn = _nwPref('openLinksIn', 'builtin');
    const dlLoc = _nwPref('downloadLoc', 'C:\\Users\\amr22\\Downloads');
    box.innerHTML = `
      <h2 class="nw-h2">Browser</h2>
      <p class="nw-sub">Configure built-in browser, link opening, and browser subagent preferences.</p>

      <div class="nw-sec-lbl">Built-in Browser</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Open links in</b><span>Choose where links open by default when clicked.</span></div>
          <div class="nw-seg" data-seg="openLinksIn">
            <button type="button" class="${openIn === 'external' ? 'on' : ''}" data-val="external">External Browser</button>
            <button type="button" class="${openIn === 'builtin' ? 'on' : ''}" data-val="builtin">Built-in Browser</button>
          </div>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Download location</b><span>Folder where files downloaded in the built-in browser are saved.<br/><code style="color:#e5e7eb">${esc(dlLoc)}</code></span></div>
          <button type="button" class="nw-pill-btn" id="nwDlChangeBtn">Change...</button>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Browsing history</b><span>Clear visited URLs and autocomplete suggestions from the built-in browser.</span></div>
          <button type="button" class="nw-pill-btn" id="nwClearHistBtn">Clear</button>
        </div>
      </div>

      <div class="nw-sec-lbl">Browser Subagent</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Browser actuation rules</b><span>Configure allowed and denied URLs for the browser subagent. It runs in the built-in browser, so no separate browser install is needed.</span></div>
          <button type="button" class="nw-pill-btn" id="nwBrRulesBtn">Edit</button>
        </div>
      </div>
    `;
    $$('.nw-seg button', box).forEach((b) => {
      b.onclick = () => {
        _setNwPref('openLinksIn', b.dataset.val);
        $$('.nw-seg button', box).forEach((x) => x.classList.toggle('on', x === b));
      };
    });
    $('#nwDlChangeBtn', box).onclick = () => {
      const next = prompt('Download folder path:', dlLoc);
      if (next && next.trim()) { _setNwPref('downloadLoc', next.trim()); _renderBrowserSettings(); }
    };
    $('#nwClearHistBtn', box).onclick = () => {
      localStorage.removeItem('nix.browserHistory');
      notify('Built-in browser history cleared');
    };
    $('#nwBrRulesBtn', box).onclick = () => notify('Browser actuation rules: localhost & workspace origins allowed.');
  }

  function _renderAccountSettings() {
    const box = $('#nw-panel-account');
    if (!box) return;
    const telem = _nwPref('telemetry', '1') === '1';
    const mkt = _nwPref('marketing', '0') === '1';
    const email = googleAuthState.account_email || 'Not signed in';
    const planLabel = googleAuthState.plan || (googleAuthState.verified ? 'Google AI Pro' : 'Free / Local');

    box.innerHTML = `
      <h2 class="nw-h2">Account</h2>
      <p class="nw-sub">Manage your plan, credentials, and general preferences.</p>

      <div class="nw-sec-lbl">General</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Enable telemetry</b><span>Collect anonymous diagnostic metrics to improve Nix Agent reliability.</span></div>
          <label class="nw-switch"><input type="checkbox" data-pref="telemetry"${telem ? ' checked' : ''}/><span></span></label>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Marketing emails</b><span>Receive product updates, tips, and announcements via email.</span></div>
          <label class="nw-switch"><input type="checkbox" data-pref="marketing"${mkt ? ' checked' : ''}/><span></span></label>
        </div>
      </div>

      <div class="nw-sec-lbl">Account</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Your plan: ${esc(planLabel)}</b><span>Switch accounts anytime to load a fresh quota pool.</span></div>
          <button type="button" class="nw-btn-blue" id="nwAcctSwitchBtn">Switch Account</button>
        </div>
        <div class="nw-row">
          <div class="nw-row-t"><b>Email</b><span>${esc(email)}</span></div>
          <button type="button" class="nw-pill-btn" id="nwAcctSignOutBtn">${googleAuthState.verified ? 'Sign Out' : 'Sign In'}</button>
        </div>
      </div>

      <div class="nw-sec-lbl">Remote Agents Data</div>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Delete all Remote Agents data</b><span>Permanently delete cached remote sessions and local quota cache.</span></div>
          <button type="button" class="nw-btn-red" id="nwDelRemoteBtn">Delete All Data</button>
        </div>
      </div>
    `;
    $$('input[data-pref]', box).forEach((i) => { i.onchange = () => _setNwPref(i.dataset.pref, i.checked ? '1' : '0'); });
    $('#nwAcctSwitchBtn', box).onclick = async () => {
      try {
        const res = await API.post('/api/auth/switch-account', { clear_cli_token: true });
        notify(res.message || 'Cleared previous session — select your new Google account.');
        startAuthPolling('Switched account — fresh quota loaded!');
      } catch (e) { notify('Switch error: ' + e.message); }
    };
    $('#nwAcctSignOutBtn', box).onclick = async () => {
      if (googleAuthState.verified) {
        await API.post('/api/auth/signout', { clear_cli_token: true }).catch(() => {});
        await refreshGoogleAuthStatus(true);
        _renderAccountSettings();
        notify('Signed out and cleared local quota cache.');
      } else {
        $('#nwGoogleAuthCircle')?.click();
      }
    };
    $('#nwDelRemoteBtn', box).onclick = async () => {
      await API.post('/api/auth/signout', { clear_cli_token: true }).catch(() => {});
      notify('Remote agent cache cleared.');
    };
  }

  function _renderConversationsSettings() {
    const box = $('#nw-panel-conversations');
    if (!box) return;
    box.innerHTML = `
      <h2 class="nw-h2">Conversations</h2>
      <p class="nw-sub">Manage unassigned conversations not linked to a specific project.</p>
      <div class="nw-group-card">
        <div class="nw-row">
          <div class="nw-row-t"><b>Start a fresh conversation</b><span>Open a clean Home prompt in Nix Agent.</span></div>
          <button type="button" class="nw-pill-btn" id="nwConvNewBtn">New Conversation</button>
        </div>
      </div>
    `;
    $('#nwConvNewBtn', box).onclick = () => {
      if (typeof global.closeSettingsModal === 'function') global.closeSettingsModal();
      $('#newConv')?.click();
    };
  }

  function openSettingsTab(tabId) {
    activeSettingsTab = tabId === 'customizations' ? 'custom' : (tabId || 'general');
    const page = ensureSettingsScaffold();
    if (!page) return;
    _syncSettingsProfileAndProjects();
    $$('#nwSetShell [data-nwtab]', page).forEach((b) =>
      b.classList.toggle('on', b.dataset.nwtab === activeSettingsTab)
    );
    $$('.nw-panel', page).forEach((p) =>
      p.classList.toggle('on', p.id === `nw-panel-${activeSettingsTab}`)
    );
    if (activeSettingsTab === 'general') _renderGeneralSettings();
    if (activeSettingsTab === 'application') _renderApplicationSettings();
    if (activeSettingsTab === 'appearance') _renderAppearanceSettings();
    if (activeSettingsTab === 'shortcuts') _renderShortcutsSettings();
    if (activeSettingsTab === 'notifications') _renderNotificationsSettings();
    if (activeSettingsTab === 'models') _renderModelsSettings();
    if (activeSettingsTab === 'browser') _renderBrowserSettings();
    if (activeSettingsTab === 'account') _renderAccountSettings();
    if (activeSettingsTab === 'conversations') _renderConversationsSettings();
    if (activeSettingsTab === 'providers') renderProvidersPanel();
    if (activeSettingsTab === 'mcp') renderMcpPanel();
    if (activeSettingsTab === 'memory') renderMemoryPanel();
    if (activeSettingsTab === 'loop') renderLoopAgentPanel();
    if (activeSettingsTab === 'custom') renderCustomizationsPanel();
    if (activeSettingsTab === 'automations') renderAutomationsPanel($('#nw-panel-automations'));
  }

  async function renderProvidersPanel() {
    const box = $('#nw-panel-providers');
    if (!box) return;
    try {
      const [provData, customData, keysData] = await Promise.all([
        API.get('/api/providers'),
        API.get('/api/custom-providers').catch(() => ({ providers: [] })),
        API.get('/api/provider-keys').catch(() => ({})),
      ]);
      const providers = provData.providers || [];
      const grouped = provData.grouped || {};
      const custom = customData.providers || [];

      box.innerHTML = `
        <div class="setsec" style="display:flex;align-items:center;justify-content:space-between">
          <span>Model Providers &amp; No-API-Key UI Bridge</span>
          <button type="button" class="nw-btn" id="nwProvRefreshBtn">Refresh all</button>
        </div>
        <div class="nw-grid">
          ${providers
            .map((p) => {
              const count = (grouped[p.id] || []).length;
              const ok = !!p.connected;
              return `
              <div class="nw-card">
                <div class="nw-card-head">
                  <span class="nw-card-title">${esc(p.name || p.id)}</span>
                  <span class="nw-pill ${ok ? 'ok' : 'warn'}">${ok ? 'Connected' : 'Disconnected'}</span>
                </div>
                <div class="muted" style="font-size:12px">${esc(p.detail || '')}</div>
                <div class="muted" style="font-size:11.5px">${count} model(s) available</div>
                <div style="display:flex;gap:8px;margin-top:4px">
                  ${
                    ok
                      ? `<button type="button" class="nw-btn nw-prov-out" data-pid="${esc(p.id)}">Sign out</button>`
                      : `<button type="button" class="nw-btn primary nw-prov-in" data-pid="${esc(p.id)}">Sign in</button>`
                  }
                </div>
              </div>`;
            })
            .join('')}
          <div class="nw-card">
            <div class="nw-card-head">
              <span class="nw-card-title">No-API-Key UI Bridge</span>
              <span class="nw-pill ok">Active</span>
            </div>
            <div class="muted" style="font-size:12px">
              Routes through Workbench / Nous OAuth &amp; local MCP bridge without requiring raw API keys.
            </div>
            <div class="muted" style="font-size:11.5px">Custom providers configured: ${custom.length}</div>
          </div>
        </div>
        <div class="setsec" style="margin-top:18px">Optional Direct API Keys</div>
        <div class="setrow">
          <div class="t"><b>Gemini API Key</b><span>Optional fallback (${esc(keysData.gemini_api_key || 'not set')})</span></div>
          <div style="display:flex;gap:8px;align-items:center">
            <input id="nwGeminiKeyInp" class="nw-input" type="password" placeholder="AIza…" style="max-width:220px" />
            <button type="button" class="nw-btn" id="nwSaveKeyBtn">Save</button>
          </div>
        </div>
      `;

      $('#nwProvRefreshBtn', box).onclick = async () => {
        await API.post('/api/providers/refresh', {});
        notify('Providers refreshed');
        renderProvidersPanel();
      };
      $$('.nw-prov-in', box).forEach((b) => {
        b.onclick = async () => {
          const r = await API.post('/api/providers/signin', { provider: b.dataset.pid });
          if (r.endpoint === '/api/auth/login') {
            await API.post('/api/auth/login', { force: true });
          } else if (r.url) {
            window.open(r.url, '_blank');
          }
          notify(`Sign-in started for ${b.dataset.pid}`);
          setTimeout(renderProvidersPanel, 1200);
        };
      });
      $$('.nw-prov-out', box).forEach((b) => {
        b.onclick = async () => {
          await API.post('/api/providers/signout', { provider: b.dataset.pid });
          notify(`Signed out of ${b.dataset.pid}`);
          renderProvidersPanel();
        };
      });
      $('#nwSaveKeyBtn', box).onclick = async () => {
        const val = $('#nwGeminiKeyInp', box).value.trim();
        if (!val) return;
        await API.post('/api/provider-keys', { gemini_api_key: val });
        notify('Provider key saved');
        renderProvidersPanel();
      };
    } catch (e) {
      box.innerHTML = `<div class="muted">Failed to load providers: ${esc(e.message)}</div>`;
    }
  }

  async function renderMcpPanel() {
    const box = $('#nw-panel-mcp');
    if (!box) return;
    try {
      const d = await API.get('/api/mcp/servers');
      const servers = d.servers || [];
      box.innerHTML = `
        <div class="setsec" style="display:flex;align-items:center;justify-content:space-between">
          <span>MCP Servers (${servers.length})</span>
          <div style="display:flex;gap:8px">
            <button type="button" class="nw-btn" id="nwMcpSyncBtn">Sync to Gemini</button>
            <button type="button" class="nw-btn" id="nwMcpRefreshBtn">Refresh</button>
          </div>
        </div>
        <div class="nw-grid">
          ${servers
            .map((s) => {
              const ok = !s.error;
              const tools = s.tools || [];
              return `
              <div class="nw-card">
                <div class="nw-card-head">
                  <span class="nw-card-title">${esc(s.id)}</span>
                  <span class="nw-pill ${ok ? 'ok' : 'err'}">${ok ? `${tools.length} tools` : 'Error'}</span>
                </div>
                <div class="muted" style="font-size:12px">${esc(s.description || s.command || '')}</div>
                ${s.error ? `<div style="font-size:11.5px;color:var(--err)">${esc(s.error)}</div>` : ''}
                <div class="nw-tool-list">
                  ${tools.slice(0, 12).map((t) => `<span class="nw-tool-chip" title="${esc(t.description || '')}">${esc(t.name)}</span>`).join('')}
                  ${tools.length > 12 ? `<span class="nw-tool-chip">+${tools.length - 12} more</span>` : ''}
                </div>
              </div>`;
            })
            .join('') || '<div class="muted">No MCP servers configured in mcp_config.json.</div>'}
        </div>
      `;
      $('#nwMcpRefreshBtn', box).onclick = renderMcpPanel;
      $('#nwMcpSyncBtn', box).onclick = async () => {
        await API.post('/api/mcp/sync-gemini', {});
        notify('Synced MCP servers to Gemini');
      };
    } catch (e) {
      box.innerHTML = `<div class="muted">Failed to load MCP servers: ${esc(e.message)}</div>`;
    }
  }

  async function renderMemoryPanel() {
    const box = $('#nw-panel-memory');
    if (!box) return;
    try {
      const [memData, cogData] = await Promise.all([
        API.get('/api/memories').catch(() => ({ memories: [] })),
        API.get('/api/cognitive/status').catch(() => ({})),
      ]);
      const mems = memData.memories || [];
      const tiers = cogData.memory_tiers || {};

      box.innerHTML = `
        <div class="setsec" style="display:flex;align-items:center;justify-content:space-between">
          <span>CoALA 4-Tier Memory Bank</span>
          <button type="button" class="nw-btn" id="nwMemRefreshBtn">Refresh</button>
        </div>
        <div class="nw-kpi-row">
          <div class="nw-kpi"><span>Episodic Traces</span><b>${tiers.episodic_traces ?? '—'}</b></div>
          <div class="nw-kpi"><span>Semantic Facts</span><b>${tiers.semantic_facts_active ?? '—'}</b></div>
          <div class="nw-kpi"><span>ACE Playbook</span><b>${tiers.ace_playbook_insights ?? '—'}</b></div>
          <div class="nw-kpi"><span>Procedural Skills</span><b>${tiers.procedural_skills ?? '—'}</b></div>
        </div>
        <input id="nwMemSearch" class="nw-input" placeholder="Filter saved memories…" style="margin-bottom:10px" />
        <div id="nwMemList"></div>
      `;

      const renderList = (q = '') => {
        const listEl = $('#nwMemList', box);
        const filtered = mems.filter((m) =>
          (m.content || m.key || '').toLowerCase().includes(q.toLowerCase())
        );
        if (!filtered.length) {
          listEl.innerHTML = '<div class="muted">No memories found.</div>';
          return;
        }
        listEl.innerHTML = filtered
          .map(
            (m) => `
          <div class="nw-mem-row">
            <div style="flex:1;min-width:0">
              <div style="font-size:12.5px;color:var(--fg)">${esc(m.content || m.value || '')}</div>
              <div class="muted" style="font-size:11px;margin-top:3px">${esc(m.category || m.tier || 'memory')} · ${esc(m.key || m.id || '')}</div>
            </div>
            <button type="button" class="nw-btn nw-mem-del" data-mid="${esc(m.id)}">Delete</button>
          </div>`
          )
          .join('');
        $$('.nw-mem-del', listEl).forEach((b) => {
          b.onclick = async () => {
            await API.del(`/api/memories/${b.dataset.mid}`);
            notify('Memory deleted');
            renderMemoryPanel();
          };
        });
      };

      renderList();
      $('#nwMemSearch', box).oninput = (e) => renderList(e.target.value);
      $('#nwMemRefreshBtn', box).onclick = renderMemoryPanel;
    } catch (e) {
      box.innerHTML = `<div class="muted">Failed to load memory bank: ${esc(e.message)}</div>`;
    }
  }

  async function renderLoopAgentPanel() {
    const box = $('#nw-panel-loop');
    if (!box) return;
    try {
      const cog = await API.get('/api/cognitive/status');
      const rel = cog.reliability || {};
      const autoVerify = localStorage.getItem('nix.loopAgent.autoVerify') !== 'off';
      const maxLoops = localStorage.getItem('nix.loopAgent.maxLoops') || '5';

      box.innerHTML = `
        <div class="setsec">LoopAgent &amp; Cognitive Verification</div>
        <div class="nw-kpi-row">
          <div class="nw-kpi"><span>Step Accuracy</span><b>${Math.round((rel.step_accuracy ?? 1) * 100)}%</b></div>
          <div class="nw-kpi"><span>10-Step Lusser Proj.</span><b>${Math.round((rel.lusser_10step_projection ?? 1) * 100)}%</b></div>
          <div class="nw-kpi"><span>Recent Tool Calls</span><b>${rel.recent_tool_calls ?? 0}</b></div>
        </div>
        <div class="setrow">
          <div class="t"><b>Autonomy Level</b><span>Controls confirmation gates (L1 supervised → L5 autonomous)</span></div>
          <select id="nwAutonomySel">
            ${['L1', 'L2', 'L3', 'L4', 'L5']
              .map((l) => `<option value="${l}" ${cog.autonomy === l ? 'selected' : ''}>${l}</option>`)
              .join('')}
          </select>
        </div>
        <div class="setrow">
          <div class="t"><b>Harness Transport</b><span>Execution environment for verification &amp; commands</span></div>
          <select id="nwTransportSel">
            ${['vm', 'local', 'adb']
              .map((t) => `<option value="${t}" ${cog.harness_transport === t ? 'selected' : ''}>${t}</option>`)
              .join('')}
          </select>
        </div>
        <div class="setrow">
          <div class="t"><b>Device Control</b><span>Allow LoopAgent to interact with connected Android/ADB devices</span></div>
          <button type="button" class="nw-btn" id="nwDevCtrlBtn">${cog.device_control_unlocked ? 'Unlocked (Disable)' : 'Locked (Enable)'}</button>
        </div>
        <div class="setrow">
          <div class="t"><b>Auto-verify syntax after edits</b><span>Run syntax/lint checks at the end of each LoopAgent iteration</span></div>
          <button type="button" class="nw-btn" id="nwAutoVerifyBtn">${autoVerify ? 'Enabled' : 'Disabled'}</button>
        </div>
        <div class="setrow">
          <div class="t"><b>Max verification retries</b><span>Maximum self-heal iterations per turn</span></div>
          <select id="nwMaxLoopsSel">
            ${['2', '3', '5', '8', '10']
              .map((n) => `<option value="${n}" ${maxLoops === n ? 'selected' : ''}>${n}</option>`)
              .join('')}
          </select>
        </div>
      `;

      $('#nwAutonomySel', box).onchange = async (e) => {
        await API.post('/api/cognitive/autonomy', { level: e.target.value });
        notify(`Autonomy set to ${e.target.value}`);
      };
      $('#nwTransportSel', box).onchange = async (e) => {
        await API.post('/api/cognitive/transport', { transport: e.target.value });
        notify(`Transport set to ${e.target.value}`);
      };
      $('#nwDevCtrlBtn', box).onclick = async () => {
        await API.post('/api/cognitive/device-control', { unlocked: !cog.device_control_unlocked });
        renderLoopAgentPanel();
      };
      $('#nwAutoVerifyBtn', box).onclick = () => {
        const next = localStorage.getItem('nix.loopAgent.autoVerify') === 'off';
        localStorage.setItem('nix.loopAgent.autoVerify', next ? 'on' : 'off');
        renderLoopAgentPanel();
      };
      $('#nwMaxLoopsSel', box).onchange = (e) => {
        localStorage.setItem('nix.loopAgent.maxLoops', e.target.value);
        notify(`Max verification loops: ${e.target.value}`);
      };
    } catch (e) {
      box.innerHTML = `<div class="muted">Failed to load cognitive status: ${esc(e.message)}</div>`;
    }
  }

  async function renderCustomizationsPanel() {
    const box = $('#nw-panel-custom');
    if (!box) return;
    try {
      const [skData, agData] = await Promise.all([
        API.get('/api/skills').catch(() => ({ skills: [] })),
        API.get('/api/agents/registry').catch(() => ({ agents: [], runs: [] })),
      ]);
      const skills = skData.skills || [];
      const agents = agData.agents || [];
      box.innerHTML = `
        <div class="setsec">Skills (${skills.length}) &amp; Custom Subagents (${agents.length})</div>
        <div class="nw-grid">
          ${skills
            .map(
              (s) => `
            <div class="nw-card">
              <div class="nw-card-head">
                <span class="nw-card-title">${esc(s.name || s.slug || 'Skill')}</span>
                <span class="nw-pill ok">Skill</span>
              </div>
              <div class="muted" style="font-size:12px">${esc(s.description || '')}</div>
            </div>`
            )
            .join('')}
          ${agents
            .map(
              (a) => `
            <div class="nw-card">
              <div class="nw-card-head">
                <span class="nw-card-title">${esc(a.name || a.type_name || 'Agent')}</span>
                <span class="nw-pill">Subagent</span>
              </div>
              <div class="muted" style="font-size:12px">${esc(a.description || '')}</div>
            </div>`
            )
            .join('')}
        </div>
      `;
    } catch (e) {
      box.innerHTML = `<div class="muted">Failed to load customizations: ${esc(e.message)}</div>`;
    }
  }

  async function renderAutomationsPanel(container) {
    if (!container) return;
    try {
      const [tasksD, bgD, resD] = await Promise.all([
        API.get('/api/tasks').catch(() => ({ tasks: [] })),
        API.get('/api/bg_tasks').catch(() => ({ tasks: [] })),
        API.get('/api/research/status').catch(() => ({ enabled: false })),
      ]);
      const tasks = tasksD.tasks || [];
      const bg = bgD.tasks || [];
      container.innerHTML = `
        <div class="setsec" style="display:flex;align-items:center;justify-content:space-between">
          <span>Scheduled Automations (${tasks.length}) &amp; Auto-Researcher</span>
          <div style="display:flex;gap:8px">
            <button type="button" class="nw-btn" id="nwRunResearchBtn">Run Research Cycle</button>
            <button type="button" class="nw-btn primary" id="nwOpenSchedBtn">Manage Schedules</button>
          </div>
        </div>
        <div class="nw-kpi-row">
          <div class="nw-kpi"><span>Cron Schedules</span><b>${tasks.length}</b></div>
          <div class="nw-kpi"><span>Background Tasks</span><b>${bg.length}</b></div>
          <div class="nw-kpi"><span>Auto-Researcher</span><b>${resD.enabled ? 'Active' : 'Idle'}</b></div>
        </div>
        <div>
          ${tasks
            .map(
              (t) => `
            <div class="nw-mem-row">
              <div>
                <div style="font-size:13px;font-weight:500;color:var(--fg)">${esc(t.title)}</div>
                <div class="muted" style="font-size:11.5px">${esc(t.schedule)} · ${t.enabled ? 'Enabled' : 'Paused'}</div>
              </div>
              <button type="button" class="nw-btn nw-task-run" data-tid="${esc(t.id)}">Run now</button>
            </div>`
            )
            .join('') || '<div class="muted">No scheduled automations yet.</div>'}
        </div>
      `;
      $('#nwRunResearchBtn', container).onclick = async () => {
        await API.post('/api/research/run', {});
        notify('Auto-Researcher cycle started');
      };
      $('#nwOpenSchedBtn', container).onclick = () => {
        if (typeof global.show === 'function') global.show('scheduled');
      };
      $$('.nw-task-run', container).forEach((b) => {
        b.onclick = async () => {
          await API.post(`/api/tasks/${b.dataset.tid}/run`, {});
          notify('Automation triggered');
        };
      });
    } catch (e) {
      container.innerHTML = `<div class="muted">Failed to load automations: ${esc(e.message)}</div>`;
    }
  }

  function refreshSettingsPanels() {
    ensureSettingsScaffold();
    if (activeSettingsTab !== 'general') {
      openSettingsTab(activeSettingsTab);
    }
  }

  /* -------------------------------------------------------------------------- */
  /* 3b. Workbench 2.0 Shell + Top-Right Account Circle + Chat/Tasks Glow Bar */
  /* -------------------------------------------------------------------------- */
  let composerMode = localStorage.getItem('nix.composerMode') === 'tasks' ? 'tasks' : 'chat';
  global.__nixComposerMode = composerMode;

  let googleAuthState = {
    verified: false,
    installed: false,
    account_email: '',
    plan: '',
    models_count: 0,
    next_hint: 'Checking Google / Workbench authentication...',
  };
  let authPollTimer = null;

  function injectAuthAndModeStyles() {
    if ($('#nw-auth-mode-styles')) return;
    const style = document.createElement('style');
    style.id = 'nw-auth-mode-styles';
    style.textContent = `
      /* === Workbench 2.0 Full Frontend Layout & Visual System (Pure Black Workbench Default) === */
      html[data-theme="dark"] {
        --background: #000000;
        --shell: #000000;
        --sidebar: #0b0c10;
        --card: #0e1015;
        --raised: #13151d;
        --card-border: rgba(255, 255, 255, 0.07);
        --glass: rgba(14, 16, 22, 0.94);
        --glass-border: rgba(255, 255, 255, 0.1);
        --primary: #2f71e3;
      }
      html, body {
        background-color: var(--background, #000000) !important;
        font-family: 'Google Sans', 'Inter', 'Samsung Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif !important;
        -webkit-font-smoothing: antialiased;
      }
      .main {
        background-color: var(--shell, #000000) !important;
        margin: 0 !important;
        border-radius: 0 !important;
        border-left: 1px solid rgba(255, 255, 255, 0.06);
      }
      /* Hide overlapping HUD badges, bottom FAB & stray floating conversation tab bar */
      #nix3dHud,
      #nixCogFab,
      #nixCharBadge,
      .gem-above-chat,
      #tabsList,
      .tabstrip,
      .tabs-bar,
      .nix-tabbar {
        display: none !important;
      }
      /* Position Cognitive Drawer cleanly from top-right appbar menu */
      #nixCogDrawer {
        top: 48px !important;
        bottom: auto !important;
        right: 14px !important;
      }

      /* --- Left Sidebar (Workbench Navigation Rail) --- */
      .sidebar {
        background: #0b0c10 !important;
        border-right: 1px solid rgba(255, 255, 255, 0.065) !important;
      }
      .rail-head {
        height: 40px !important;
        padding: 0 10px !important;
        gap: 4px !important;
        border-bottom: 1px solid rgba(255, 255, 255, 0.045);
      }
      .rail-head .icon-btn {
        width: 26px;
        height: 26px;
        border-radius: 6px;
        color: #9ca3af;
      }
      .rail-head .icon-btn:hover {
        color: #f3f4f6;
        background: rgba(255, 255, 255, 0.07);
      }
      .sidebar .nav-group {
        display: flex;
        flex-direction: column;
        gap: 3px;
        padding: 8px 8px 0 !important;
      }
      .sidebar .nav {
        height: 32px !important;
        font-size: 13px !important;
        border-radius: 8px !important;
        padding: 0 10px !important;
        gap: 8px !important;
        color: #b4b7c2;
      }
      .sidebar .nav:hover {
        background: rgba(255, 255, 255, 0.055) !important;
        color: #f8fafc !important;
      }
      .sidebar .nav.on,
      #newConv {
        background: rgba(255, 255, 255, 0.075) !important;
        border: 1px solid rgba(255, 255, 255, 0.07) !important;
        color: #f8fafc !important;
      }
      #newConv:hover {
        background: rgba(255, 255, 255, 0.11) !important;
      }
      .proj-item {
        padding: 6px 9px !important;
        border-radius: 8px !important;
        font-size: 13px !important;
        gap: 8px !important;
        color: #a8acb8 !important;
      }
      .proj-item .proj-fld {
        width: 14px;
        height: 14px;
        color: #7d8292;
        flex: none;
      }
      .proj-item:hover {
        background: rgba(255, 255, 255, 0.05) !important;
        color: #f3f4f6 !important;
      }
      .proj-item.on {
        background: rgba(255, 255, 255, 0.085) !important;
        color: #ffffff !important;
      }
      .proj-item.on .proj-fld {
        color: #d1d5db;
      }

      /* --- Top Appbar Split-Screen Layout & Controls --- */
      .appbar {
        top: 0 !important;
        left: 0 !important;
        right: 0 !important;
        height: 40px;
        z-index: 10025 !important;
        padding: 0 !important;
        gap: 0 !important;
        background: rgba(0, 0, 0, 0.92);
        border-bottom: 1px solid rgba(255, 255, 255, 0.055);
        display: flex !important;
        align-items: center;
        pointer-events: auto !important;
        opacity: 1 !important;
        visibility: visible !important;
      }
      .main.art-open .appbar {
        right: 0 !important;
        padding: 0 !important;
        opacity: 1 !important;
        pointer-events: auto !important;
        visibility: visible !important;
      }
      .ab-zone-left {
        flex: 1 1 auto;
        min-width: 0;
        height: 100%;
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 0 6px 0 12px;
      }
      .main.art-open .ab-zone-left {
        padding-right: 10px;
      }
      .ab-left-actions {
        margin-left: auto;
        display: flex;
        align-items: center;
        gap: 4px;
        flex: none;
      }
      .ab-zone-right {
        flex: 0 0 auto;
        width: auto;
        height: 100%;
        display: flex;
        align-items: center;
        gap: 4px;
        padding: 0 12px 0 0;
        border-left: 1px solid transparent;
      }
      .main.art-open .ab-zone-right {
        flex: 0 0 var(--art-w, 420px);
        width: var(--art-w, 420px);
        max-width: 92%;
        padding: 0 10px 0 10px;
        border-left: 1px solid rgba(255, 255, 255, 0.08);
        justify-content: space-between;
        overflow: hidden;
      }
      .ab-right-controls {
        display: flex;
        align-items: center;
        gap: 2px;
        flex: none;
      }
      .ab-art-expand {
        display: none !important;
      }
      .main.art-open .ab-art-expand {
        display: inline-flex !important;
      }
      .main.art-open.art-expanded .page {
        margin-right: 0 !important;
      }
      .main.art-open.art-expanded .art {
        width: 100% !important;
        max-width: 100% !important;
        border-left: none !important;
      }
      .main.art-open.art-expanded .ab-zone-left {
        display: none !important;
      }
      .main.art-open.art-expanded .ab-zone-right {
        flex: 1 1 auto !important;
        width: 100% !important;
        max-width: 100% !important;
        border-left: none !important;
      }
      body.art-dragging .art,
      body.art-dragging .page,
      body.art-dragging .ab-zone-left,
      body.art-dragging .ab-zone-right {
        transition: none !important;
      }
      .ab-collapsed-logo,
      .ab-collapsed-nav {
        display: none;
        align-items: center;
        gap: 2px;
        flex: none;
      }
      body.side-collapsed .ab-collapsed-logo {
        display: inline-block;
        margin-right: 4px;
      }
      body.side-collapsed .ab-collapsed-nav {
        display: inline-flex;
      }
      .appbar .ab-title {
        display: inline-block !important;
        font-size: 13px !important;
        font-weight: 450;
        color: #d4d6df !important;
        letter-spacing: -0.01em;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        min-width: 0;
        flex: 0 1 auto;
      }
      .side-tab-btn {
        width: 28px !important;
        height: 28px !important;
        border-radius: 7px !important;
        background: transparent !important;
        border-color: transparent !important;
        color: #9ca3af !important;
        pointer-events: auto !important;
      }
      .side-tab-btn:hover,
      .side-tab-btn.on {
        background: rgba(255, 255, 255, 0.08) !important;
        color: #ffffff !important;
        border-color: rgba(255, 255, 255, 0.09) !important;
      }

      /* --- Right Overview Panel (Docked Cleanly Below Top Bar — Tabs Live in Top Bar) --- */
      .ab-art-strip {
        display: none;
        align-items: center;
        gap: 4px;
        flex: 1 1 auto;
        min-width: 0;
        overflow: hidden;
        pointer-events: auto;
      }
      .main.art-open .ab-art-strip {
        display: flex;
      }
      .ab-art-tabs {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        min-width: 0;
        overflow-x: auto;
        scrollbar-width: none;
        pointer-events: auto;
      }
      .ab-art-tabs::-webkit-scrollbar { display: none; }
      .ab-art-add { flex: none; }
      .ab-art-tab {
        pointer-events: auto;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 26px;
        padding: 0 9px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 450;
        color: #9ca3af;
        background: transparent;
        border: 1px solid transparent;
        white-space: nowrap;
        flex: none;
        transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease;
      }
      .ab-art-tab:hover {
        background: rgba(255, 255, 255, 0.06);
        color: #f3f4f6;
      }
      .ab-art-tab.on {
        background: rgba(255, 255, 255, 0.1);
        color: #ffffff;
        font-weight: 500;
        border-color: rgba(255, 255, 255, 0.08);
      }
      .ab-art-tab .ab-tab-x {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 15px;
        height: 15px;
        border-radius: 999px;
        font-size: 13px;
        opacity: 0.55;
        line-height: 1;
        transition: opacity 0.14s ease, background 0.14s ease, color 0.14s ease;
      }
      .ab-art-tab .ab-tab-x:hover {
        opacity: 1;
        color: #ffffff;
        background: rgba(255, 255, 255, 0.14);
      }
      html[data-theme="dark"] .art {
        top: 40px !important;
        height: calc(100vh - 40px) !important;
        z-index: 10010 !important;
        background: #08090d !important;
        border-left: 1px solid rgba(255, 255, 255, 0.07) !important;
        border-radius: 0 !important;
        transition: transform 0.26s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.2s ease !important;
      }
      .art .dock-head,
      .art .tabs {
        display: none !important;
      }
      .art .body {
        padding: 10px 12px 18px !important;
      }
      .ov-row {
        padding: 6px 8px !important;
        border-radius: 7px !important;
        font-size: 13px !important;
        gap: 9px !important;
        color: #d4d6df !important;
      }
      .ov-row .icon {
        width: 14px;
        height: 14px;
        color: #8b90a0 !important;
      }
      .ov-row .fp2 {
        flex: 1;
        min-width: 0;
      }
      .ov-sub {
        font-size: 11px;
        color: #6b7280;
        font-family: var(--mono, monospace);
        max-width: 45%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .ov-chev {
        color: #6b7280;
        font-size: 15px;
        line-height: 1;
      }
      .ov-sec {
        padding: 10px 6px 4px !important;
        margin-top: 8px !important;
        font-size: 11.5px !important;
        border-top: 1px solid rgba(255, 255, 255, 0.055) !important;
      }

      /* --- Workbench Sleek Conversation Timeline --- */
      .chat {
        padding-top: 48px !important;
      }
      .u-row .cmd-badge {
        display: none !important;
      }
      .u-bub {
        background: #181a22 !important;
        border: 1px solid rgba(255, 255, 255, 0.08) !important;
        border-radius: 14px !important;
        padding: 10px 14px !important;
        color: #f1f5f9 !important;
      }
      .think-block {
        background: transparent !important;
        border: 0 !important;
        padding: 3px 2px !important;
        margin: 2px 0 6px !important;
      }
      .think-head {
        color: #8b90a0 !important;
        font-size: 12.5px !important;
        gap: 6px !important;
      }
      .think-head:hover {
        color: #cbd5e1 !important;
      }
      .think-body {
        padding-left: 20px !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.08);
        margin-left: 8px;
      }
      .step {
        margin: 1px 0 !important;
        border-radius: 7px !important;
      }
      .step-head {
        padding: 4px 6px !important;
        gap: 8px !important;
      }
      .step-verb {
        font-size: 12.5px !important;
        color: #9ca3af !important;
        font-weight: 400 !important;
      }
      .step-target {
        font-size: 12px !important;
        color: #cbd5e1 !important;
      }

      /* --- Workbench-Exact Double-Framed Floating Composer + Popovers + Docked Live Voice --- */
      .composer-dock {
        position: relative;
        flex-direction: column !important;
        align-items: center !important;
        padding: 6px 18px 20px !important;
        gap: 10px !important;
      }
      .composer-dock::before {
        content: "";
        position: absolute;
        left: 50%;
        bottom: 6px;
        transform: translateX(-50%);
        width: min(var(--max-conversation, 48rem), 90%);
        height: 110px;
        border-radius: 50%;
        background: radial-gradient(ellipse at center, rgba(47, 113, 227, 0.24) 0%, rgba(56, 189, 248, 0.08) 48%, transparent 75%);
        filter: blur(26px);
        pointer-events: none;
        z-index: 0;
        transition: background 0.55s ease, opacity 0.45s ease;
      }
      .composer-dock.live-listening::before {
        width: min(760px, 118%);
        height: 210px;
        bottom: -42px;
        background: radial-gradient(ellipse at 50% 62%, rgba(37, 99, 235, 0.56) 0%, rgba(56, 189, 248, 0.24) 44%, rgba(30, 64, 175, 0.08) 68%, transparent 82%);
        filter: blur(40px);
        animation: nwHaloPulse 3.6s ease-in-out infinite alternate;
      }
      .composer-dock.live-speaking::before {
        width: min(760px, 118%);
        height: 210px;
        bottom: -42px;
        background: radial-gradient(ellipse at 50% 62%, rgba(196, 176, 72, 0.5) 0%, rgba(218, 198, 96, 0.2) 44%, rgba(161, 148, 66, 0.07) 68%, transparent 82%);
        filter: blur(42px);
        animation: nwHaloPulse 2.4s ease-in-out infinite alternate;
      }
      @keyframes nwHaloPulse {
        from { opacity: 0.78; transform: translateX(-50%) scale(0.97); }
        to { opacity: 1; transform: translateX(-50%) scale(1.04); }
      }
      .composer-dock > * {
        position: relative;
        z-index: 1;
      }
      .composer .composer-top-wrap {
        display: none !important;
      }
      html[data-theme="dark"] .composer {
        background: rgba(14, 15, 20, 0.56) !important;
        backdrop-filter: blur(22px) saturate(1.35) !important;
        -webkit-backdrop-filter: blur(22px) saturate(1.35) !important;
        border: 1px solid rgba(255, 255, 255, 0.11) !important;
        border-radius: 22px !important;
        padding: 4px !important;
        box-shadow: 0 20px 50px -14px rgba(0, 0, 0, 0.82), inset 0 1px 0 rgba(255, 255, 255, 0.06) !important;
        transition: border-color 0.22s ease, box-shadow 0.25s ease;
      }
      html[data-theme="dark"] .composer:focus-within {
        border-color: rgba(255, 255, 255, 0.18) !important;
        box-shadow: 0 22px 54px -14px rgba(0, 0, 0, 0.88), 0 0 28px -8px rgba(47, 113, 227, 0.3) !important;
      }
      body.nix-live-open .composer {
        border-color: rgba(96, 165, 250, 0.34) !important;
      }
      html[data-theme="dark"] .composer-surface,
      html[data-theme="dark"] .composer-surface-card {
        background: transparent !important;
        border: 0 !important;
        box-shadow: none !important;
        padding: 0 !important;
      }
      html[data-theme="dark"] .composer-card {
        background: rgba(20, 21, 27, 0.84) !important;
        backdrop-filter: blur(18px) !important;
        -webkit-backdrop-filter: blur(18px) !important;
        border: 1px solid rgba(255, 255, 255, 0.075) !important;
        box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05) !important;
        padding: 11px 13px 9px !important;
        border-radius: 18px !important;
      }
      .composer-card textarea {
        font-size: 14.5px !important;
        line-height: 22px !important;
        padding: 3px 4px 12px !important;
        min-height: 40px !important;
        color: #f3f4f6 !important;
      }
      .composer-card textarea::placeholder {
        color: #8e9099 !important;
        opacity: 1 !important;
      }
      .composer-footer {
        height: 36px !important;
        padding: 0 !important;
      }
      .composer .foot-left {
        gap: 6px !important;
      }
      .composer .foot-right {
        gap: 6px !important;
      }
      .composer .comp-context {
        width: 30px !important;
        height: 30px !important;
        border-radius: 50% !important;
        color: #d1d5db !important;
        background: transparent !important;
      }
      .composer .comp-context:hover {
        background: rgba(255, 255, 255, 0.09) !important;
        color: #ffffff !important;
      }
      .composer .chip {
        height: 30px !important;
        padding: 0 10px !important;
        border-radius: 999px !important;
        font-size: 13px !important;
        font-weight: 450 !important;
        color: #e5e7eb !important;
        gap: 6px !important;
      }
      .composer .chip:hover {
        background: rgba(255, 255, 255, 0.08) !important;
        color: #ffffff !important;
      }
      .composer .chip .eff {
        color: #8e9099 !important;
        font-weight: 400 !important;
      }
      .composer .comp-perm .p-ico {
        display: inline-grid;
        place-items: center;
        color: #d1d5db;
      }
      .composer .comp-perm .p-ico .icon {
        width: 14px;
        height: 14px;
      }
      .composer .comp-mic {
        width: 32px !important;
        height: 32px !important;
        border-radius: 50% !important;
        color: #c7cad4 !important;
      }
      .composer .comp-mic:hover {
        background: rgba(255, 255, 255, 0.08) !important;
        color: #ffffff !important;
      }
      /* White Circular Live Voice Button (Matches Workbench Reference) */
      .composer .comp-live {
        width: 34px !important;
        height: 34px !important;
        border-radius: 50% !important;
        background: #ffffff !important;
        color: #0b0c10 !important;
        box-shadow: 0 2px 10px rgba(0, 0, 0, 0.38) !important;
        transition: transform 0.16s ease, box-shadow 0.18s ease !important;
      }
      .composer .comp-live:hover {
        transform: scale(1.05);
        box-shadow: 0 0 16px rgba(255, 255, 255, 0.35) !important;
      }
      /* Blue Circular Send Button (When Text Entered) */
      .composer .send {
        width: 34px !important;
        height: 34px !important;
        border-radius: 50% !important;
        background: #3b82f6 !important;
        color: #ffffff !important;
        box-shadow: 0 0 14px rgba(59, 130, 246, 0.5) !important;
      }
      .composer .send:hover:not(:disabled) {
        filter: brightness(1.08);
        transform: scale(1.04);
      }

      /* --- Workbench Popovers (Add Context, Model+Effort, Local Permissions) --- */
      .pop {
        background: #14151a !important;
        border: 1px solid rgba(255, 255, 255, 0.11) !important;
        border-radius: 14px !important;
        padding: 7px !important;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.72) !important;
        backdrop-filter: blur(22px) !important;
      }
      #pop-context {
        min-width: 196px !important;
      }
      #pop-model {
        min-width: 264px !important;
        max-width: 264px !important;
      }
      #pop-model-effort {
        min-width: 200px !important;
      }
      #pop-perm {
        width: 328px !important;
        max-width: 92vw !important;
      }
      .pop-head {
        font-size: 12px !important;
        color: #8e9099 !important;
        padding: 6px 10px 7px !important;
        font-weight: 500 !important;
      }
      .nw-eff-head {
        display: flex !important;
        align-items: center;
        justify-content: space-between;
      }
      .pop-item {
        padding: 7px 10px !important;
        border-radius: 8px !important;
        font-size: 13.5px !important;
        color: #e5e7eb !important;
      }
      .pop-item:hover,
      .model-row:hover,
      .model-row.sel-row {
        background: rgba(255, 255, 255, 0.065) !important;
        border-radius: 8px;
      }
      .model-row .pop-item:hover {
        background: transparent !important;
      }
      .nw-ctx-row {
        gap: 11px !important;
        padding: 8px 10px !important;
      }
      .nw-ctx-row .icon {
        width: 15px;
        height: 15px;
        color: #9ca3af;
      }
      .nw-mname {
        color: #f3f4f6;
        font-weight: 450;
      }
      .sel .nw-mname {
        font-weight: 600;
        color: #ffffff;
      }
      .nw-meff {
        color: #8e9099;
        font-size: 13px;
        margin-left: 6px;
      }
      .nw-mtag {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        margin-left: 7px;
        padding: 1px 7px;
        border-radius: 999px;
        font-size: 11px;
        color: #a1a6b4;
        background: rgba(255, 255, 255, 0.065);
        border: 1px solid rgba(255, 255, 255, 0.07);
        vertical-align: middle;
      }
      .nw-info-i {
        display: inline-grid;
        place-items: center;
        width: 13px;
        height: 13px;
        border-radius: 50%;
        border: 1px solid rgba(255, 255, 255, 0.28);
        font-size: 9px;
        font-style: normal;
        line-height: 1;
        color: #a1a6b4;
      }
      .nw-mchev {
        color: #8e9099;
        font-size: 15px;
        line-height: 1;
      }
      .nw-usage-btn {
        gap: 9px !important;
        color: #d1d5db !important;
      }
      .nw-usage-btn .icon {
        width: 15px;
        height: 15px;
        color: #9ca3af;
      }
      .nw-perm-row {
        align-items: flex-start !important;
        gap: 11px !important;
        padding: 9px 10px !important;
      }
      .nw-perm-ico {
        display: grid;
        place-items: center;
        margin-top: 2px;
        color: #d1d5db;
        flex: none;
      }
      .nw-perm-ico .icon {
        width: 16px;
        height: 16px;
      }
      .nw-perm-txt {
        display: flex;
        flex-direction: column;
        gap: 2px;
        flex: 1;
        min-width: 0;
      }
      .nw-perm-row .pi-check {
        margin-top: 6px;
        color: #f3f4f6 !important;
      }

      /* --- Docked Live Voice Panel Above Composer (Screenshots 4 & 7) --- */
      .nix-live-dock {
        display: none;
        flex-direction: column;
        width: min(var(--max-conversation, 48rem), calc(100% - 28px));
        margin: 0 auto -12px auto;
        padding-bottom: 12px;
        border-radius: 16px 16px 0 0;
        background: #101116;
        border: 1px solid rgba(255, 255, 255, 0.085);
        border-bottom: 0;
        box-shadow: 0 -14px 44px -10px rgba(37, 99, 235, 0.34), 0 10px 30px rgba(0, 0, 0, 0.6);
        overflow: hidden;
        transition: box-shadow 0.45s ease, border-color 0.45s ease;
      }
      .nix-live-dock.on {
        display: flex;
      }
      .nix-live-dock.speaking {
        box-shadow: 0 -14px 44px -10px rgba(176, 160, 74, 0.3), 0 10px 30px rgba(0, 0, 0, 0.6);
      }
      .nld-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 10px 14px;
        border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        gap: 10px;
      }
      .nld-brand {
        display: flex;
        align-items: center;
        gap: 9px;
      }
      .nld-bars {
        display: inline-flex;
        align-items: center;
        gap: 2.5px;
        height: 14px;
      }
      .nld-bars i {
        display: block;
        width: 2.5px;
        height: 5px;
        border-radius: 99px;
        background: #60a5fa;
        animation: nldPulse 1s ease-in-out infinite alternate;
      }
      .nld-bars i:nth-child(2) { animation-delay: 0.2s; height: 9px; }
      .nld-bars i:nth-child(3) { animation-delay: 0.4s; height: 6px; }
      @keyframes nldPulse {
        from { transform: scaleY(0.5); opacity: 0.6; }
        to { transform: scaleY(1.35); opacity: 1; }
      }
      .nld-title {
        font-size: 13.5px;
        font-weight: 600;
        color: #f3f4f6;
      }
      .nld-timer {
        font-size: 12.5px;
        color: #8e9099;
        font-variant-numeric: tabular-nums;
      }
      .nld-ctrls {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .nld-icon-btn {
        width: 30px;
        height: 30px;
        border-radius: 50%;
        display: grid;
        place-items: center;
        background: rgba(255, 255, 255, 0.08);
        color: #d1d5db;
        transition: background 0.16s ease, color 0.16s ease;
      }
      .nld-icon-btn.plain {
        background: transparent;
      }
      .nld-icon-btn:hover {
        background: rgba(255, 255, 255, 0.14);
        color: #ffffff;
      }
      .nld-icon-btn.muted {
        color: #f87171;
        background: rgba(239, 68, 68, 0.16);
      }
      .nld-pill-btn {
        height: 30px;
        padding: 0 10px;
        border-radius: 999px;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        background: rgba(255, 255, 255, 0.08);
        color: #d1d5db;
      }
      .nld-pill-btn:hover {
        background: rgba(255, 255, 255, 0.14);
        color: #ffffff;
      }
      .nld-sep {
        width: 1px;
        height: 18px;
        background: rgba(255, 255, 255, 0.1);
        margin: 0 2px;
      }
      .nld-end-btn {
        height: 30px;
        padding: 0 13px;
        border-radius: 999px;
        display: inline-flex;
        align-items: center;
        gap: 5px;
        background: #d94040;
        color: #ffffff;
        font-size: 13px;
        font-weight: 500;
      }
      .nld-end-btn:hover {
        filter: brightness(1.1);
      }
      .nld-end-btn .icon {
        width: 13px;
        height: 13px;
      }
      .nld-body {
        min-height: 120px;
        max-height: 210px;
        overflow-y: auto;
        padding: 18px 20px 22px;
        font-size: 15.5px;
        line-height: 1.55;
      }
      .nix-live-dock.collapsed .nld-body {
        display: none;
      }
      .nld-muted {
        color: #8e9099;
      }
      .nld-spoken {
        color: #ffffff;
        font-weight: 600;
      }
      .nld-rest {
        color: #6b7280;
        font-weight: 400;
      }

      /* --- Centered Chat (Left) & Tasks (Right) Separate Glow Pills --- */
      .nw-mode-wrap {
        display: flex;
        align-items: center;
        justify-content: center;
        width: min(var(--max-conversation, 48rem), 100%);
        margin: 0 auto 2px auto;
      }
      .nw-mode-row {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 18px;
      }
      .nw-mode-pill {
        min-width: 92px;
        height: 31px;
        padding: 0 22px;
        border-radius: 999px;
        font-size: 12.5px;
        font-weight: 500;
        letter-spacing: 0.01em;
        color: #8b90a0;
        background: rgba(255, 255, 255, 0.035);
        border: 1px solid rgba(255, 255, 255, 0.085);
        transition: all 0.26s cubic-bezier(.16, 1, .3, 1);
        cursor: pointer;
        user-select: none;
      }
      .nw-mode-pill:hover {
        color: #f8fafc;
        background: rgba(255, 255, 255, 0.075);
        border-color: rgba(255, 255, 255, 0.16);
      }
      .nw-mode-pill.on {
        color: #ffffff;
        background: rgba(47, 113, 227, 0.2);
        border-color: rgba(96, 165, 250, 0.45);
      }
      /* Verified Google / Workbench Auth -> BOTH Chat & Tasks Light Up / Glow */
      .nw-mode-pill.auth-verified {
        color: #e0f2fe;
        border-color: rgba(96, 185, 255, 0.52);
        background: rgba(47, 113, 227, 0.13);
        box-shadow: 0 0 14px rgba(56, 189, 248, 0.28), inset 0 0 8px rgba(56, 189, 248, 0.12);
      }
      .nw-mode-pill.auth-verified.on {
        color: #ffffff;
        background: linear-gradient(135deg, rgba(47, 113, 227, 0.88), rgba(56, 189, 248, 0.78));
        border-color: rgba(147, 222, 255, 0.92);
        box-shadow: 0 0 22px rgba(56, 189, 248, 0.56), 0 0 8px rgba(47, 113, 227, 0.42);
      }

      /* --- Top-Right Google / Workbench Sign-In Circle --- */
      #nwGoogleAuthCircle {
        position: fixed;
        top: 6px;
        right: 12px;
        z-index: 10060;
        width: 28px;
        height: 28px;
        border-radius: 50%;
        display: grid;
        place-items: center;
        background: rgba(18, 20, 28, 0.94);
        border: 1.5px solid rgba(255, 255, 255, 0.16);
        box-shadow: 0 3px 12px rgba(0, 0, 0, 0.45);
        cursor: pointer;
        transition: all 0.22s cubic-bezier(.16, 1, .3, 1);
        padding: 0;
      }
      #nwGoogleAuthCircle:hover {
        transform: scale(1.07);
        border-color: rgba(255, 255, 255, 0.36);
      }
      #nwGoogleAuthCircle.verified {
        border-color: rgba(52, 211, 153, 0.85);
        box-shadow: 0 0 14px rgba(52, 211, 153, 0.42), 0 3px 10px rgba(0, 0, 0, 0.35);
      }
      #nwGoogleAuthCircle.unverified {
        border-color: rgba(243, 201, 73, 0.65);
        box-shadow: 0 0 10px rgba(243, 201, 73, 0.22);
      }
      #nwGoogleAuthCircle .g-dot {
        position: absolute;
        bottom: -2px;
        right: -2px;
        width: 9px;
        height: 9px;
        border-radius: 50%;
        border: 2px solid #0b0c10;
        background: #f3c949;
      }
      #nwGoogleAuthCircle.verified .g-dot {
        background: #34d399;
        box-shadow: 0 0 7px #34d399;
      }
      #nwGoogleAuthPopover {
        position: fixed;
        top: 44px;
        right: 12px;
        z-index: 10061;
        width: 306px;
        padding: 14px;
        border-radius: 14px;
        background: rgba(14, 16, 22, 0.98);
        backdrop-filter: blur(20px);
        -webkit-backdrop-filter: blur(20px);
        border: 1px solid rgba(255, 255, 255, 0.11);
        box-shadow: 0 22px 48px rgba(0, 0, 0, 0.65);
        color: var(--fg, #fff);
        display: none;
        flex-direction: column;
        gap: 10px;
      }
      #nwGoogleAuthPopover.open {
        display: flex;
      }
      .nw-auth-head {
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .nw-auth-pill {
        font-size: 11px;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 999px;
        background: rgba(243, 201, 73, 0.16);
        color: #f3c949;
        margin-left: auto;
      }
      .nw-auth-pill.ok {
        background: rgba(52, 211, 153, 0.16);
        color: #34d399;
      }
      .nw-auth-actions {
        display: flex;
        flex-wrap: wrap;
        gap: 7px;
      }
      .nw-auth-btn {
        flex: 1 1 46%;
        padding: 7px 10px;
        border-radius: 8px;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
        border: 1px solid rgba(255, 255, 255, 0.11);
        background: rgba(255, 255, 255, 0.055);
        color: #f1f5f9;
        transition: background 0.16s ease, border-color 0.16s ease;
        text-align: center;
      }
      .nw-auth-btn:hover {
        background: rgba(255, 255, 255, 0.11);
      }
      .nw-auth-btn.primary {
        background: #2f71e3;
        border-color: transparent;
        color: #fff;
      }
      .nw-auth-btn.primary:hover {
        filter: brightness(1.1);
      }
      .nw-auth-btn.danger {
        color: #fca5a5;
        border-color: rgba(239, 68, 68, 0.28);
        background: rgba(239, 68, 68, 0.1);
      }
      .nw-auth-btn.danger:hover {
        background: rgba(239, 68, 68, 0.2);
      }

      /* --- Nested Project Conversations in Left Sidebar --- */
      .proj-group { display: flex; flex-direction: column; gap: 2px; margin-bottom: 2px; }
      .proj-convs { display: flex; flex-direction: column; gap: 2px; padding-left: 14px; margin: 1px 0 4px; }
      .proj-conv-item {
        display: flex; align-items: center; justify-content: space-between; gap: 8px;
        width: 100%; padding: 6px 10px; border-radius: 8px;
        font-size: 12.5px; color: #9ca3af; background: transparent;
        text-align: left; transition: background 0.14s ease, color 0.14s ease;
      }
      .proj-conv-item:hover { background: rgba(255, 255, 255, 0.05); color: #f3f4f6; }
      .proj-conv-item.on {
        background: rgba(255, 255, 255, 0.09); color: #ffffff; font-weight: 500;
        border: 1px solid rgba(255, 255, 255, 0.06);
      }
      .proj-conv-item .pc-ttl { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .proj-conv-item .pc-age { font-size: 11.5px; color: #6b7280; flex: none; }
      .proj-conv-item .nw-dots-ico { color: #d1d5db; flex: none; }

      /* --- Workbench Floating Settings Modal --- */
      #page-settings {
        display: none !important;
        position: fixed !important;
        inset: 0 !important;
        z-index: 10040 !important;
        padding: 0 !important;
        margin: 0 !important;
        max-width: none !important;
        background: transparent !important;
        align-items: center;
        justify-content: center;
      }
      #page-settings.modal-open { display: flex !important; }
      .nw-set-backdrop {
        position: absolute; inset: 0;
        background: rgba(4, 5, 8, 0.66);
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
      }
      .nw-set-shell {
        position: relative; z-index: 2;
        width: min(880px, 92vw); height: min(650px, 84vh);
        display: flex; overflow: hidden;
        border-radius: 16px;
        background: #0a0b0f;
        border: 1px solid rgba(255, 255, 255, 0.1);
        box-shadow: 0 30px 90px rgba(0, 0, 0, 0.78);
      }
      .nw-set-nav {
        width: 204px; flex: none;
        display: flex; flex-direction: column;
        background: #111218;
        border-right: 1px solid rgba(255, 255, 255, 0.07);
      }
      .nw-set-nav-scroll {
        flex: 1; overflow-y: auto; padding: 14px 10px 10px;
        display: flex; flex-direction: column; gap: 2px;
      }
      .nw-set-grp {
        font-size: 11px; font-weight: 500; color: #6b7280;
        padding: 4px 10px 4px; letter-spacing: 0.01em;
      }
      .nw-nav-btn {
        width: 100%; text-align: left;
        padding: 7px 10px; border-radius: 8px;
        font-size: 13px; color: #b4b7c2;
        background: transparent; border: 1px solid transparent;
        transition: background 0.14s ease, color 0.14s ease;
      }
      .nw-nav-btn:hover { background: rgba(255, 255, 255, 0.055); color: #ffffff; }
      .nw-nav-btn.on {
        background: rgba(255, 255, 255, 0.095); color: #ffffff; font-weight: 500;
        border-color: rgba(255, 255, 255, 0.08);
      }
      .nw-set-showall { font-size: 11.5px; color: #6b7280; padding: 4px 10px; }
      .nw-set-nav-foot {
        padding: 8px 10px 10px;
        border-top: 1px solid rgba(255, 255, 255, 0.06);
        display: flex; flex-direction: column; gap: 6px;
      }
      .nw-set-div { height: 1px; background: rgba(255, 255, 255, 0.06); margin: 2px 0; }
      .nw-set-profile {
        display: flex; align-items: center; gap: 9px;
        width: 100%; padding: 6px 8px; border-radius: 10px;
        background: transparent; border: 1px solid transparent; text-align: left;
      }
      .nw-set-profile:hover, .nw-set-profile.on {
        background: rgba(255, 255, 255, 0.07); border-color: rgba(59, 130, 246, 0.45);
      }
      .nw-prof-ava {
        width: 28px; height: 28px; border-radius: 50%; flex: none;
        display: grid; place-items: center; font-size: 12.5px; font-weight: 700; color: #fff;
        background: linear-gradient(135deg, #3b82f6, #a855f7, #ec4899);
      }
      .nw-prof-txt { display: flex; flex-direction: column; min-width: 0; }
      .nw-prof-txt b { font-size: 12.5px; color: #f3f4f6; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .nw-prof-txt span { font-size: 11px; color: #8e9099; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .nw-set-main {
        position: relative; flex: 1; min-width: 0;
        display: flex; flex-direction: column; background: #0a0b0f;
      }
      .nw-set-close {
        position: absolute; top: 14px; right: 16px; z-index: 4;
        width: 28px; height: 28px; border-radius: 8px;
        display: grid; place-items: center; color: #9ca3af; background: transparent;
      }
      .nw-set-close:hover { background: rgba(255, 255, 255, 0.08); color: #ffffff; }
      .nw-set-body {
        flex: 1; overflow-y: auto; padding: 26px 34px 34px;
      }
      .nw-h2 { font-size: 20px; font-weight: 600; color: #f8fafc; margin: 0 0 4px; letter-spacing: -0.015em; }
      .nw-sub { font-size: 13px; color: #8e9099; margin: 0 0 18px; line-height: 1.45; }
      .nw-sec-lbl { font-size: 13px; font-weight: 500; color: #e5e7eb; margin: 18px 0 8px; }
      .nw-group-card {
        border-radius: 12px; background: #0f1015;
        border: 1px solid rgba(255, 255, 255, 0.08);
        overflow: hidden;
      }
      .nw-row {
        display: flex; align-items: center; justify-content: space-between; gap: 16px;
        padding: 13px 16px; width: 100%; text-align: left;
      }
      .nw-row + .nw-row { border-top: 1px solid rgba(255, 255, 255, 0.06); }
      .nw-row-btn:hover { background: rgba(255, 255, 255, 0.03); }
      .nw-row-qr { align-items: flex-start; }
      .nw-row-t { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
      .nw-row-t b { font-size: 13.5px; font-weight: 500; color: #f3f4f6; }
      .nw-row-t span { font-size: 12px; color: #8e9099; line-height: 1.4; }
      .nw-chev { color: #8e9099; font-size: 16px; }
      .nw-layout-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
      .nw-layout-card {
        display: flex; flex-direction: column; gap: 6px; padding: 14px 15px;
        border-radius: 12px; text-align: left;
        background: #0f1015; border: 1px solid rgba(255, 255, 255, 0.08);
        transition: border-color 0.16s ease, background 0.16s ease;
      }
      .nw-layout-card:hover { border-color: rgba(255, 255, 255, 0.18); }
      .nw-layout-card.on {
        background: rgba(47, 113, 227, 0.14);
        border-color: rgba(59, 130, 246, 0.65);
      }
      .nw-layout-card b { font-size: 13.5px; color: #f8fafc; font-weight: 500; }
      .nw-layout-card span { font-size: 12px; color: #8e9099; line-height: 1.4; }
      .nw-lc-ico { color: #93c5fd; margin-bottom: 2px; }
      .nw-sel, .nw-inp {
        background: #171921; color: #f3f4f6;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 8px; padding: 6px 10px; font: inherit; font-size: 12.5px;
      }
      .nw-inp { width: 100%; }
      .nw-pill-btn {
        padding: 6px 13px; border-radius: 999px; font-size: 12.5px; font-weight: 500;
        background: rgba(255, 255, 255, 0.075); color: #e5e7eb;
        border: 1px solid rgba(255, 255, 255, 0.08); flex: none;
      }
      .nw-pill-btn:hover { background: rgba(255, 255, 255, 0.13); color: #fff; }
      .nw-btn-blue {
        padding: 6px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 500;
        background: #2f71e3; color: #ffffff; border: 0; flex: none;
      }
      .nw-btn-blue:hover { filter: brightness(1.1); }
      .nw-btn-red {
        padding: 7px 14px; border-radius: 999px; font-size: 12.5px; font-weight: 500;
        background: #dc4c4c; color: #ffffff; border: 0; flex: none;
      }
      .nw-btn-red:hover { filter: brightness(1.1); }
      .nw-seg {
        display: inline-flex; padding: 3px; border-radius: 999px;
        background: #171921; border: 1px solid rgba(255, 255, 255, 0.08); flex: none;
      }
      .nw-seg button {
        padding: 4px 11px; border-radius: 999px; font-size: 12px; color: #9ca3af; background: transparent;
      }
      .nw-seg button.on { background: rgba(255, 255, 255, 0.12); color: #ffffff; font-weight: 500; }
      .nw-switch { position: relative; width: 38px; height: 22px; flex: none; cursor: pointer; display: inline-block; }
      .nw-switch input { opacity: 0; width: 0; height: 0; }
      .nw-switch span {
        position: absolute; inset: 0; border-radius: 999px;
        background: rgba(255, 255, 255, 0.14); transition: background 0.2s ease;
      }
      .nw-switch span::after {
        content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px;
        border-radius: 50%; background: #ffffff; transition: transform 0.2s ease;
      }
      .nw-switch input:checked + span { background: #3b82f6; }
      .nw-switch input:checked + span::after { transform: translateX(16px); }
      .nw-slider-wrap { display: flex; align-items: center; gap: 10px; min-width: 150px; }
      .nw-slider { flex: 1; accent-color: #3b82f6; cursor: pointer; }
      .nw-slider-val { font-size: 12px; color: #d1d5db; min-width: 34px; text-align: right; }
      .nw-ver-txt { font-size: 13px; color: #9ca3af; font-variant-numeric: tabular-nums; }
      .nw-swatch-pill {
        display: inline-flex; align-items: center; gap: 7px;
        padding: 4px 10px; border-radius: 999px; font-size: 12px; font-family: var(--mono, monospace);
        background: #171921; border: 1px solid rgba(255, 255, 255, 0.08); color: #e5e7eb;
      }
      .nw-swatch-pill i { width: 12px; height: 12px; border-radius: 4px; border: 1px solid rgba(255,255,255,0.2); display: inline-block; }
      .nw-code-prev { padding: 10px 16px 14px; border-top: 1px solid rgba(255, 255, 255, 0.06); }
      .nw-cp-lbl { font-size: 11.5px; color: #8e9099; margin-bottom: 8px; }
      .nw-code-prev pre {
        margin: 0; padding: 12px 14px; border-radius: 10px; background: #070709;
        border: 1px solid rgba(255, 255, 255, 0.06); font-family: var(--mono, monospace); font-size: 12px; line-height: 1.55;
      }
      .nw-kbd {
        padding: 3px 8px; border-radius: 6px; font-size: 11.5px; font-family: var(--mono, monospace);
        background: rgba(255, 255, 255, 0.065); border: 1px solid rgba(255, 255, 255, 0.1); color: #d1d5db;
      }
      .nw-quota-ring { display: flex; align-items: center; gap: 10px; font-size: 13px; color: #f3f4f6; }
      .nw-adv-det { margin-top: 16px; }
      .nw-adv-det > summary { cursor: pointer; font-size: 12.5px; color: #9ca3af; padding: 6px 0; user-select: none; }
      .nw-adv-det > summary:hover { color: #ffffff; }
      .nw-legacy-slot .setrow {
        background: #0f1015; border: 1px solid rgba(255, 255, 255, 0.07);
        border-radius: 10px; padding: 10px 14px; margin-bottom: 8px;
      }

      /* --- Top-Right ⋮ Conversation Context Menu & Submenus --- */
      #nwAppbarMenu, #nwAppbarSubMenu {
        position: fixed; z-index: 10055; min-width: 196px;
        padding: 6px; border-radius: 12px;
        background: rgba(19, 20, 26, 0.94);
        backdrop-filter: blur(22px); -webkit-backdrop-filter: blur(22px);
        border: 1px solid rgba(255, 255, 255, 0.11);
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.72);
        display: none; flex-direction: column; gap: 2px;
      }
      #nwAppbarMenu.open, #nwAppbarSubMenu.open { display: flex; }
      .nw-menu-item {
        display: flex; align-items: center; gap: 10px; width: 100%;
        padding: 7px 10px; border-radius: 8px; font-size: 13px; color: #e5e7eb;
        background: transparent; text-align: left;
      }
      .nw-menu-item:hover { background: rgba(255, 255, 255, 0.08); color: #ffffff; }
      .nw-menu-item .icon { width: 15px; height: 15px; color: #9ca3af; flex: none; }
      .nw-menu-item .nw-m-lbl { flex: 1; }
      .nw-menu-item .nw-m-hint { font-size: 11px; color: #6b7280; }
      .nw-menu-sep { height: 1px; background: rgba(255, 255, 255, 0.08); margin: 4px 6px; }

      /* --- Floating Right Overview Card (Screenshot Reference) --- */
      #nwOverviewFloat {
        position: fixed; top: 44px; right: 14px; z-index: 10050;
        width: 310px; max-height: calc(100vh - 64px); overflow-y: auto;
        border-radius: 14px; padding: 10px;
        background: rgba(16, 17, 22, 0.94);
        backdrop-filter: blur(22px); -webkit-backdrop-filter: blur(22px);
        border: 1px solid rgba(255, 255, 255, 0.1);
        box-shadow: 0 22px 60px rgba(0, 0, 0, 0.75);
        display: none; flex-direction: column; gap: 2px;
      }
      #nwOverviewFloat.open { display: flex; }
      .nw-ov-head {
        display: flex; align-items: center; justify-content: space-between;
        padding: 4px 8px 8px; font-size: 12.5px; font-weight: 500; color: #9ca3af;
      }
      .nw-ov-row {
        display: flex; align-items: center; gap: 10px; width: 100%;
        padding: 7px 8px; border-radius: 8px; font-size: 13.5px; color: #e5e7eb;
        background: transparent; text-align: left;
      }
      .nw-ov-row:hover { background: rgba(255, 255, 255, 0.07); color: #ffffff; }
      .nw-ov-row .icon { width: 15px; height: 15px; color: #9ca3af; flex: none; }
      .nw-ov-sec {
        display: flex; align-items: center; gap: 8px;
        padding: 10px 8px 5px; margin-top: 4px;
        border-top: 1px solid rgba(255, 255, 255, 0.07);
        font-size: 12.5px; font-weight: 500; color: #9ca3af;
      }
      .nw-ov-cnt {
        font-size: 11px; padding: 1px 7px; border-radius: 999px;
        background: rgba(255, 255, 255, 0.08); color: #d1d5db;
      }
      .nw-ov-file {
        display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-radius: 7px;
        font-size: 12.5px; color: #e5e7eb; cursor: pointer;
      }
      .nw-ov-file:hover { background: rgba(255, 255, 255, 0.06); }
      .nw-ov-file .ov-p { color: #6b7280; font-size: 11.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .nw-ov-more { padding: 5px 8px; font-size: 12px; color: #8e9099; text-align: left; background: transparent; }
      .nw-ov-more:hover { color: #e5e7eb; }

      /* --- Sleek Workbench Checklist, Minimalist Chat Timeline, Voice Speed & Overview Search --- */
      .nw-checklist-wrap {
        background: rgba(10, 11, 15, 0.92) !important;
        border: 1px solid rgba(255, 255, 255, 0.085) !important;
        border-radius: 12px !important;
        box-shadow: none !important;
      }
      .nw-thought {
        background: transparent !important;
        border: 0 !important;
        margin: 2px 0 !important;
      }
      .nw-thought-head {
        padding: 4px 2px !important;
        font-size: 13px !important;
        color: #8e9099 !important;
        gap: 6px !important;
      }
      .nw-thought-head:hover { background: transparent !important; color: #d1d5db !important; }
      .nw-thought-head > svg:first-child { display: none !important; }
      .nw-thought-chev { margin-left: 2px !important; }
      .nw-thought-body {
        border-top: 0 !important;
        padding: 4px 0 8px 12px !important;
        border-left: 1px solid rgba(255, 255, 255, 0.08) !important;
        color: #8e9099 !important;
        font-size: 13px !important;
      }
      .nw-timeline-item {
        background: transparent !important;
        border: 0 !important;
        border-radius: 6px !important;
        margin: 1px 0 !important;
      }
      .nw-tl-head {
        padding: 4px 2px !important;
        gap: 7px !important;
        font-size: 13px !important;
      }
      .nw-tl-head:hover { background: rgba(255, 255, 255, 0.03) !important; }
      .nw-tl-label { color: #9ca3af !important; font-weight: 400 !important; }
      .nw-tl-target { color: #d1d5db !important; font-size: 12.5px !important; }
      .nw-diff-pill {
        background: transparent !important;
        padding: 0 2px !important;
        gap: 6px !important;
        font-size: 12px !important;
      }
      .agy-lang-b {
        display: inline-flex; align-items: center; justify-content: center;
        font-family: var(--mono, monospace); font-size: 10px; font-weight: 700;
        padding: 0 4px; border-radius: 4px; line-height: 15px; flex: none;
      }
      .agy-lang-b.js { color: #facc15; background: rgba(250, 204, 21, 0.14); }
      .agy-lang-b.ts { color: #60a5fa; background: rgba(96, 165, 250, 0.14); }
      .agy-lang-b.py { color: #4ade80; background: rgba(74, 222, 128, 0.14); }
      .agy-lang-b.html { color: #fb923c; background: rgba(251, 146, 60, 0.14); }
      .agy-lang-b.css { color: #38bdf8; background: rgba(56, 189, 248, 0.14); }
      .agy-lang-b.json { color: #c084fc; background: rgba(192, 132, 252, 0.14); }
      .agy-lang-b.vid { color: #f472b6; background: rgba(244, 114, 182, 0.14); }
      .agy-lang-b.des { color: #fbbf24; background: rgba(251, 191, 36, 0.14); }
      .a-msg code {
        background: rgba(255, 255, 255, 0.075) !important;
        border: 1px solid rgba(255, 255, 255, 0.07) !important;
        border-radius: 6px !important;
        padding: 1px 6px !important;
        color: #93c5fd !important;
        font-size: 0.9em !important;
      }
      .nix-live-dock { position: relative; overflow: visible !important; }
      .nld-speed-pop {
        display: none; position: absolute; right: 72px; bottom: calc(100% + 10px); z-index: 30;
        width: 248px; padding: 12px 14px; border-radius: 13px;
        background: rgba(20, 21, 27, 0.96); backdrop-filter: blur(22px);
        border: 1px solid rgba(255, 255, 255, 0.12);
        box-shadow: 0 18px 44px rgba(0, 0, 0, 0.72);
      }
      .nld-speed-pop.open { display: block; }
      .nld-sp-lbl { font-size: 12.5px; color: #9ca3af; margin-bottom: 10px; }
      .nld-sp-row { display: flex; align-items: center; gap: 12px; }
      .nld-sp-track {
        position: relative; flex: 1; height: 28px; border-radius: 999px;
        background: #171921; border: 1.5px solid #2f71e3; overflow: hidden;
        display: flex; align-items: center;
      }
      .nld-sp-fill {
        position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px;
        background: #2f71e3; transition: width 0.18s ease;
      }
      .nld-sp-dots {
        position: relative; z-index: 2; width: 100%; padding: 0 10px;
        display: flex; align-items: center; justify-content: space-between;
      }
      .nld-sp-dot {
        width: 4px; height: 4px; border-radius: 50%; padding: 0; border: 0;
        background: rgba(255, 255, 255, 0.55); cursor: pointer; transition: transform 0.16s ease, background 0.16s ease;
      }
      .nld-sp-dot.on {
        width: 18px; height: 18px; background: #ffffff;
        box-shadow: 0 1px 6px rgba(0, 0, 0, 0.45);
      }
      .nld-sp-val { font-size: 13.5px; font-weight: 600; color: #ffffff; min-width: 38px; text-align: right; }
      .ov-search-wrap { display: flex; align-items: center; gap: 6px; margin-bottom: 10px; }
      .ov-search-bar {
        flex: 1; display: flex; align-items: center; gap: 8px;
        padding: 7px 11px; border-radius: 10px;
        background: #0d0e13; border: 1px solid rgba(255, 255, 255, 0.1);
        transition: border-color 0.18s ease, box-shadow 0.18s ease;
      }
      .ov-search-bar:focus-within {
        border-color: #3b82f6; box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.25);
      }
      .ov-search-bar .icon { width: 14px; height: 14px; color: #6b7280; flex: none; }
      .ov-search-bar input {
        width: 100%; background: transparent; border: 0; outline: 0;
        color: #f3f4f6; font: inherit; font-size: 13px;
      }
      .ov-search-bar input::placeholder { color: #6b7280; }
      #pop-usage { min-width: 264px !important; padding: 6px 8px !important; z-index: 10070 !important; }
      .nw-u-grp { font-size: 13px; font-weight: 600; color: #f8fafc; padding: 4px 4px 6px; }
      .nw-u-row {
        display: flex; align-items: center; justify-content: space-between; gap: 12px;
        padding: 5px 4px;
      }
      .nw-u-row b { display: block; font-size: 12.5px; font-weight: 500; color: #d1d5db; }
      .nw-u-row span { display: block; font-size: 11.5px; color: #8e9099; }
      .nw-u-val { display: flex; align-items: center; gap: 8px; flex: none; }
      .nw-u-val span { font-size: 12.5px; color: #b4b7c2; }
      .nw-u-grp { font-size: 13px; font-weight: 600; color: #f8fafc; padding: 4px 4px 6px; }
      .nw-u-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 5px 4px; }
      .nw-u-row b { display: block; font-size: 12.5px; font-weight: 500; color: #d1d5db; }
      .nw-u-row span { display: block; font-size: 11.5px; color: #8e9099; }
      .nw-u-val { display: flex; align-items: center; gap: 8px; flex: none; }
      .nw-u-val span { font-size: 12.5px; color: #b4b7c2; }

      /* --- Compact Chat Box, Optimized UI Sizing, Spring Animations & Responsive --- */
      html[data-theme="dark"] .composer {
        width: min(42rem, 100%) !important;
        border-radius: 18px !important;
        padding: 3px !important;
      }
      html[data-theme="dark"] .composer-card {
        padding: 8px 11px 7px !important;
        border-radius: 15px !important;
      }
      .composer-card textarea {
        font-size: 13.5px !important;
        line-height: 20px !important;
        padding: 2px 4px 7px !important;
        min-height: 26px !important;
      }
      .composer-footer { height: 30px !important; }
      .composer .foot-left, .composer .foot-right { gap: 4px !important; }
      .composer .comp-context { width: 26px !important; height: 26px !important; }
      .composer .chip { height: 26px !important; padding: 0 8px !important; font-size: 12.5px !important; gap: 5px !important; }
      .composer .comp-mic, .composer .comp-live, .composer .send { width: 28px !important; height: 28px !important; }
      .nw-mode-pill { min-width: 78px !important; height: 27px !important; padding: 0 17px !important; font-size: 12px !important; }
      .nw-mode-row { gap: 12px !important; }
      .sidebar .nav { height: 29px !important; font-size: 12.5px !important; }
      .proj-item { padding: 5px 8px !important; font-size: 12.5px !important; }
      .greeting { font-size: clamp(20px, 2.2vw, 26px) !important; letter-spacing: -0.02em; }
      .quick-chips button { padding: 5px 11px !important; font-size: 12px !important; }
      @keyframes nwPopIn {
        from { opacity: 0; transform: translateY(4px) scale(0.975); }
        to { opacity: 1; transform: translateY(0) scale(1); }
      }
      .pop.open, #nwAppbarMenu.open, #nwAppbarSubMenu.open, #nwOverviewFloat.open, .nld-speed-pop.open {
        animation: nwPopIn 0.16s cubic-bezier(0.22, 1, 0.36, 1) both;
      }
      #page-settings.modal-open .nw-set-shell {
        animation: nwPopIn 0.2s cubic-bezier(0.22, 1, 0.36, 1) both;
      }
      .sidebar {
        transition: width 0.24s cubic-bezier(0.22, 1, 0.36, 1), transform 0.24s cubic-bezier(0.22, 1, 0.36, 1) !important;
      }
      @media (max-width: 960px) {
        .nw-set-shell { width: 96vw; height: 88vh; }
        .nw-set-nav { width: 156px; }
        .nw-set-body { padding: 18px 18px 24px; }
        .nw-layout-grid { grid-template-columns: 1fr; }
      }
      @media (max-width: 740px) {
        .main.art-open .ab-zone-left { display: none; }
        .main.art-open .ab-zone-right {
          flex: 1 1 auto;
          width: 100%;
          max-width: 100%;
          border-left: none;
        }
      }

      /* --- Workbench Clean Single-Row Real Browser Bar --- */
      .nw-br-bar {
        display: flex !important;
        align-items: center !important;
        gap: 6px !important;
        height: 40px !important;
        padding: 0 10px !important;
        background: #0a0b0f !important;
        border-bottom: 1px solid rgba(255, 255, 255, 0.07) !important;
      }
      .nw-br-bar .browser-nav {
        display: inline-flex;
        align-items: center;
        gap: 2px;
      }
      .nw-br-bar .browser-nav button {
        width: 26px;
        height: 26px;
        border-radius: 6px;
        color: #9ca3af;
        background: transparent;
      }
      .nw-br-bar .browser-nav button:hover {
        background: rgba(255, 255, 255, 0.08);
        color: #ffffff;
      }
      .nw-br-url {
        flex: 1 !important;
        min-width: 0 !important;
        height: 28px !important;
        padding: 0 11px !important;
        border-radius: 999px !important;
        background: #14151b !important;
        border: 1px solid rgba(255, 255, 255, 0.08) !important;
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .nw-br-url:focus-within {
        border-color: rgba(59, 130, 246, 0.6) !important;
        box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.18);
      }
      .nw-br-url svg {
        width: 14px;
        height: 14px;
        color: #6b7280;
        flex: none;
      }
      .nw-br-url input {
        flex: 1;
        min-width: 0;
        font-size: 12.5px !important;
        color: #e5e7eb !important;
      }
      .nw-br-actions {
        display: inline-flex;
        align-items: center;
        gap: 2px;
        flex: none;
      }

      /* --- Container-Query Ultra-Responsive Chatbox & Narrow Column Protection (Zero Overlap) --- */
      .composer-dock {
        container-type: inline-size;
        container-name: composer;
      }
      .chat, #page-home {
        container-type: inline-size;
        container-name: chatcol;
      }
      .composer-footer {
        display: flex !important;
        align-items: center !important;
        justify-content: space-between !important;
        flex-wrap: nowrap !important;
        gap: 4px !important;
        overflow: hidden !important;
      }
      .composer .foot-left {
        display: flex !important;
        align-items: center !important;
        flex: 1 1 auto !important;
        min-width: 0 !important;
        overflow: hidden !important;
      }
      .composer .foot-right {
        display: flex !important;
        align-items: center !important;
        flex: 0 0 auto !important;
        gap: 3px !important;
      }
      .composer .comp-context {
        flex: 0 0 auto !important;
      }
      .composer .comp-model {
        flex: 0 1 auto !important;
        min-width: 0 !important;
        max-width: 100% !important;
        overflow: hidden !important;
      }
      .composer .comp-model .m-lbl {
        display: inline-block;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        max-width: 180px;
      }
      .composer .comp-perm,
      .composer .comp-mic,
      .composer .comp-live,
      .composer .send {
        flex: 0 0 auto !important;
      }

      @container composer (max-width: 410px) {
        .composer {
          width: 100% !important;
          border-radius: 16px !important;
        }
        .composer-card {
          padding: 7px 9px 6px !important;
        }
        .composer-card textarea {
          font-size: 13px !important;
          white-space: nowrap;
          overflow-x: hidden;
          text-overflow: ellipsis;
        }
        .composer-card textarea:focus {
          white-space: pre-wrap;
        }
        .composer .comp-model {
          padding: 0 6px !important;
          font-size: 12px !important;
        }
        .composer .comp-model .m-lbl {
          max-width: 112px;
        }
        .composer .comp-model .eff {
          display: none !important;
        }
        .composer .comp-perm {
          padding: 0 6px !important;
        }
        .composer .comp-perm .p-lbl,
        .composer .comp-perm .chev {
          display: none !important;
        }
      }

      @container composer (max-width: 290px) {
        .composer .comp-model .m-lbl {
          max-width: 78px;
        }
        .composer .comp-mic {
          width: 24px !important;
          height: 24px !important;
        }
        .composer .comp-live,
        .composer .send {
          width: 26px !important;
          height: 26px !important;
        }
      }

      @container chatcol (max-width: 380px) {
        .hero .greeting {
          font-size: 19px !important;
          padding: 0 10px;
        }
        .quick-chips {
          gap: 6px !important;
          padding: 0 8px;
        }
        .nw-ds-head {
          flex-wrap: wrap !important;
          row-gap: 6px !important;
        }
        .nw-ds-review {
          margin-left: 0 !important;
          padding: 3px 10px !important;
          font-size: 11.5px !important;
        }
      }

      /* --- Gemini Task Mode Parity: Top Pills, Vertical Spark Timeline & Inline Interactive Preview --- */
      .nw-task-top-pill {
        display: none;
        align-items: center;
        gap: 6px;
        height: 26px;
        padding: 0 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 500;
        color: #e5e7eb;
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.09);
        cursor: pointer;
        pointer-events: auto;
        transition: background 0.15s ease, border-color 0.15s ease;
      }
      .nw-task-top-pill.on { display: inline-flex; }
      .nw-task-top-pill:hover { background: rgba(255, 255, 255, 0.14); color: #ffffff; }
      .nw-task-top-pill .icon { width: 13px; height: 13px; color: #9ca3af; }

      .nw-spark-steps {
        margin: 6px 0 12px;
        padding-left: 4px;
        display: flex;
        flex-direction: column;
        gap: 6px;
      }
      .nw-spark-row {
        position: relative;
        display: flex;
        align-items: flex-start;
        gap: 10px;
        font-size: 13px;
        line-height: 1.45;
        color: #9ca3af;
      }
      .nw-spark-row::before {
        content: '';
        position: absolute;
        left: 7px;
        top: 18px;
        bottom: -8px;
        width: 1px;
        background: rgba(255, 255, 255, 0.1);
      }
      .nw-spark-row:last-child::before { display: none; }
      .nw-spark-ico {
        width: 16px;
        height: 16px;
        display: grid;
        place-items: center;
        color: #9ca3af;
        flex: none;
        margin-top: 1px;
      }
      .nw-spark-ico.done { color: #60a5fa; }
      .nw-spark-ico .icon { width: 13px; height: 13px; }
      .nw-spark-txt { flex: 1; min-width: 0; }
      .nw-spark-row.tool .nw-spark-txt { color: #d1d5db; }

      /* --- Gemini Tasks Gateway: Compact Task Options Strip, Reasoning Accordion, HITL Banner & Live Takeover --- */
      .nw-task-opts-strip {
        display: none;
        align-items: center;
        justify-content: center;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 6px;
        font-size: 11.5px;
      }
      .nw-task-opts-strip.on { display: flex; }
      .nw-task-opt-sel {
        background: rgba(255, 255, 255, .05);
        border: 1px solid rgba(255, 255, 255, .11);
        color: #d1d5db;
        border-radius: 999px;
        padding: 3px 9px;
        font-size: 11px;
        outline: none;
        cursor: pointer;
      }
      .nw-task-opt-sel:focus { border-color: rgba(96, 165, 250, .55); }
      .nw-task-active-badge {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 3px 9px;
        border-radius: 999px;
        background: rgba(96, 165, 250, .14);
        border: 1px solid rgba(96, 165, 250, .3);
        color: #93c5fd;
        font-size: 11px;
        cursor: pointer;
      }
      .nw-reasoning-acc {
        margin: 4px 0 8px;
        border: 1px solid rgba(255, 255, 255, .08);
        border-radius: 10px;
        background: rgba(255, 255, 255, .025);
        padding: 6px 10px;
        font-size: 12px;
        color: #9aa0a6;
      }
      .nw-reasoning-acc summary {
        cursor: pointer;
        font-weight: 500;
        color: #cbd5e1;
        user-select: none;
      }
      .nw-reasoning-body {
        margin-top: 6px;
        white-space: pre-wrap;
        line-height: 1.45;
        color: #9ca3af;
      }
      .nw-hitl-banner {
        margin: 8px 0 10px;
        padding: 11px 13px;
        border-radius: 12px;
        background: rgba(245, 158, 11, .12);
        border: 1px solid rgba(245, 158, 11, .42);
        color: #fde68a;
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      .nw-hitl-actions { display: flex; flex-wrap: wrap; gap: 7px; }
      .nw-hitl-btn {
        padding: 5px 11px;
        border-radius: 8px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        border: 1px solid rgba(255, 255, 255, .14);
        background: rgba(255, 255, 255, .08);
        color: #f8fafc;
      }
      .nw-hitl-btn.approve { background: #16a34a; border-color: #22c55e; }
      .nw-hitl-btn.reject { background: rgba(239, 68, 68, .22); border-color: rgba(239, 68, 68, .5); color: #fecaca; }
      .nw-takeover-card {
        margin: 8px 0 10px;
        border-radius: 12px;
        overflow: hidden;
        border: 1px solid rgba(96, 165, 250, .35);
        background: #0f131b;
      }
      .nw-takeover-bar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 7px 11px;
        background: rgba(96, 165, 250, .12);
        font-size: 12px;
        color: #dbeafe;
      }
      .nw-takeover-bar.interactive {
        background: rgba(34, 197, 94, .16);
        color: #bbf7d0;
      }
      /* --- Drive Bus Glowing Task Groups, Fading Completed Stack, Connector Lines & Three.js Subtask Bullets --- */
      .nw-dt-stack {
        display: flex;
        flex-direction: column;
        gap: 0;
        margin: 8px 0 12px;
      }
      .nw-dt-group {
        position: relative;
        transition: opacity .35s ease, transform .35s ease;
      }
      .nw-dt-group.done {
        opacity: .56;
        transform: translateY(-2px);
      }
      .nw-dt-card {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 13px;
        border-radius: 12px;
        background: rgba(255, 255, 255, .03);
        border: 1px solid rgba(255, 255, 255, .09);
        color: #e5e7eb;
        font-size: 13px;
        transition: box-shadow .35s ease, border-color .35s ease, opacity .35s ease;
      }
      .nw-dt-card.running {
        border-color: rgba(96, 165, 250, .75);
        background: rgba(37, 99, 235, .14);
        box-shadow: 0 0 18px rgba(96, 165, 250, .35), inset 0 0 10px rgba(96, 165, 250, .14);
        animation: nwDtGlow 2s ease-in-out infinite;
      }
      .nw-dt-card.done {
        border-color: rgba(255, 255, 255, .07);
        box-shadow: none;
        color: #9ca3af;
      }
      @keyframes nwDtGlow {
        0%, 100% { box-shadow: 0 0 14px rgba(96, 165, 250, .28), inset 0 0 8px rgba(96, 165, 250, .10); }
        50% { box-shadow: 0 0 24px rgba(56, 189, 248, .55), inset 0 0 14px rgba(56, 189, 248, .22); }
      }
      .nw-dt-connector {
        width: 2px;
        height: 16px;
        margin-left: 19px;
        background: linear-gradient(180deg, rgba(96, 165, 250, .65), rgba(148, 163, 184, .22));
      }
      .nw-dt-subs {
        display: flex;
        flex-direction: column;
        gap: 5px;
        margin: 0 0 6px 22px;
        padding-left: 10px;
        border-left: 1.5px dashed rgba(96, 165, 250, .3);
      }
      .nw-dt-sub {
        display: flex;
        align-items: center;
        gap: 7px;
        font-size: 11.5px;
        color: #cbd5e1;
        padding: 4px 9px;
        border-radius: 999px;
        background: rgba(255, 255, 255, .035);
        border: 1px solid rgba(255, 255, 255, .07);
        width: fit-content;
        max-width: 100%;
      }
      .nw-dt-sub.running {
        border-color: rgba(56, 189, 248, .55);
        color: #e0f2fe;
        box-shadow: 0 0 10px rgba(56, 189, 248, .25);
      }
      .nw-dt-sub.done { opacity: .62; color: #94a3b8; }
      .nw-dt-sub.failed {
        text-decoration: underline wavy #f87171;
        color: #fecaca;
        border-color: rgba(248, 113, 113, .55);
      }
      .nw-dt-sub.healing {
        border-color: rgba(251, 191, 36, .6);
        color: #fde68a;
        box-shadow: 0 0 10px rgba(251, 191, 36, .25);
      }
      .nw-dt-healer-chip {
        font-size: 10.5px;
        padding: 1px 7px;
        border-radius: 999px;
        background: rgba(251, 191, 36, .18);
        border: 1px solid rgba(251, 191, 36, .45);
        color: #fcd34d;
        margin-left: 4px;
      }
      .nw-dt-three-bullet {
        width: 14px;
        height: 14px;
        flex: none;
        display: block;
      }
      .nw-takeover-frame {
        width: 100%;
        height: 360px;
        border: 0;
        display: block;
        background: #090b10;
      }

      .nw-inline-preview {
        margin: 12px 0;
        border-radius: 16px;
        overflow: hidden;
        background: #0d0f15;
        border: 1px solid rgba(255, 255, 255, 0.1);
        box-shadow: 0 18px 48px rgba(0, 0, 0, 0.55);
      }
      .nw-inline-preview.fullscreen {
        position: fixed;
        inset: 18px;
        z-index: 10080;
        margin: 0;
        display: flex;
        flex-direction: column;
      }
      .nw-ip-head {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 10px 14px;
        background: #171921;
        border-bottom: 1px solid rgba(255, 255, 255, 0.08);
      }
      .nw-ip-title {
        flex: 1;
        min-width: 0;
        font-size: 13.5px;
        font-weight: 500;
        color: #f3f4f6;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .nw-ip-btn {
        height: 28px;
        padding: 0 9px;
        border-radius: 8px;
        display: inline-flex;
        align-items: center;
        gap: 5px;
        font-size: 12px;
        color: #cbd5e1;
        background: transparent;
        border: 1px solid transparent;
        cursor: pointer;
      }
      .nw-ip-btn:hover { background: rgba(255, 255, 255, 0.08); color: #ffffff; }
      .nw-ip-btn.export {
        background: rgba(255, 255, 255, 0.07);
        border-color: rgba(255, 255, 255, 0.1);
      }
      .nw-ip-btn .icon { width: 14px; height: 14px; }
      .nw-ip-stage {
        position: relative;
        width: 100%;
        height: 390px;
        background: #08090d;
      }
      .nw-inline-preview.fullscreen .nw-ip-stage { flex: 1; height: auto; }
      .nw-ip-stage iframe,
      .nw-ip-stage video,
      .nw-ip-stage img {
        width: 100%;
        height: 100%;
        border: 0;
        display: block;
        object-fit: contain;
        background: #08090d;
      }
    `;
    document.head.appendChild(style);
  }

  function applyAuthVisualState() {
    const verified = !!googleAuthState.verified;
    global.__nixComposerMode = composerMode;

    $$('.nw-mode-pill').forEach((btn) => {
      btn.classList.toggle('auth-verified', verified);
      btn.classList.toggle('on', btn.dataset.mode === composerMode);
    });

    $$('.composer textarea').forEach((ta) => {
      ta.placeholder =
        composerMode === 'tasks'
          ? 'Describe a task to plan, build & verify in workspace…'
          : 'Ask anything, @ to mention, / for actions';
    });

    const circle = $('#nwGoogleAuthCircle');
    if (circle) {
      circle.classList.toggle('verified', verified);
      circle.classList.toggle('unverified', !verified);
      circle.title = verified
        ? `Google Verified${googleAuthState.account_email ? ' · ' + googleAuthState.account_email : ''}`
        : 'Sign in with Google / Workbench';
    }

    const pop = $('#nwGoogleAuthPopover');
    if (pop) {
      const badge = $('.nw-auth-pill', pop);
      const acct = $('.nw-auth-acct', pop);
      const hint = $('.nw-auth-hint', pop);
      const signOutBtn = $('#nwGoogleSignOutBtn', pop);
      if (badge) {
        badge.textContent = verified ? 'Verified' : 'Sign in';
        badge.classList.toggle('ok', verified);
      }
      if (acct) {
        acct.textContent =
          googleAuthState.account_email ||
          (verified ? 'Google / Workbench Active' : 'Not signed in');
      }
      if (hint) {
        hint.textContent = verified
          ? `Access verified${googleAuthState.models_count ? ' · ' + googleAuthState.models_count + ' models' : ''} — Chat & Tasks are active and lit.`
          : googleAuthState.next_hint || 'Sign in with Google to light up Chat & Tasks with fresh quota.';
      }
      if (signOutBtn) {
        signOutBtn.style.display = verified ? '' : 'none';
      }
    }
  }

  async function refreshGoogleAuthStatus(live = false) {
    try {
      const st = await API.get(`/api/auth/unified-status${live ? '?live=1' : ''}`);
      const prevEmail = googleAuthState.account_email;
      googleAuthState = {
        verified: !!(st && (st.verified || st.ready || st.authenticated)),
        installed: !!(st && st.installed),
        account_email: (st && st.account_email) || '',
        plan: (st && st.plan) || '',
        models_count: Number((st && st.models_count) || 0),
        next_hint: (st && st.next_hint) || '',
      };
      if ((st && st.quota_refreshed) || (googleAuthState.account_email && prevEmail && googleAuthState.account_email !== prevEmail)) {
        if (typeof global.loadModels === 'function') global.loadModels().catch(() => {});
        notify(`Switched account to ${googleAuthState.account_email} — fresh quota loaded!`);
      }
    } catch {
      try {
        const st2 = await API.get('/api/agent/gemini-cli/status');
        googleAuthState.verified = !!(st2 && (st2.verified || st2.ready));
        googleAuthState.account_email = (st2 && st2.account_email) || '';
      } catch {
        googleAuthState.verified = false;
      }
    }
    applyAuthVisualState();
    _syncSettingsProfileAndProjects();
    return googleAuthState;
  }

  function startAuthPolling(onVerifiedMsg) {
    clearInterval(authPollTimer);
    let tries = 0;
    authPollTimer = setInterval(async () => {
      tries += 1;
      const st = await refreshGoogleAuthStatus(true);
      if (st.verified || tries >= 30) {
        clearInterval(authPollTimer);
        if (st.verified) {
          if (typeof global.loadModels === 'function') global.loadModels().catch(() => {});
          notify(onVerifiedMsg || 'Authentication verified — fresh quota & models loaded!');
        }
      }
    }, 2500);
  }

  function ensureGoogleAuthCircle() {
    injectAuthAndModeStyles();
    // Removed per user request — Google / Workbench account controls live in Settings -> Account & Models
    $('#nwGoogleAuthCircle')?.remove();
    $('#nwGoogleAuthPopover')?.remove();
  }

  function createInlineArtifactPreview(paths, title) {
    const rawPreviewable = (paths || []).filter((p) => /\.(html|svg|mp4|png|jpg|jpeg)$/i.test(String(p)));
    if (!rawPreviewable.length) return null;
    // Show real rendered MP4 first when present (Gemini 9:16 video player parity)
    const previewable = [
      ...rawPreviewable.filter((p) => /\.mp4$/i.test(String(p))),
      ...rawPreviewable.filter((p) => !/\.mp4$/i.test(String(p))),
    ];
    let idx = 0;

    const card = document.createElement('div');
    card.className = 'nw-inline-preview';

    const renderView = () => {
      const fp = previewable[idx];
      const base = String(fp).split(/[\\/]/).pop() || 'Artifact Preview';
      const url = '/api/adk/artifact?path=' + encodeURIComponent(fp);
      const dlUrl = url + '&download=1';
      const isVid = /\.mp4$/i.test(fp);
      const isImg = /\.(svg|png|jpg|jpeg)$/i.test(fp);
      const mediaHtml = isVid
        ? `<video src="${esc(url)}" controls playsinline preload="metadata" style="max-height:540px;width:auto;max-width:100%;border-radius:12px;background:#000"></video>`
        : isImg
        ? `<img src="${esc(url)}" alt="${esc(base)}" style="max-height:540px;object-fit:contain" />`
        : `<iframe src="${esc(url)}" sandbox="allow-scripts allow-same-origin" title="${esc(base)}"></iframe>`;

      card.innerHTML = `
        <div class="nw-ip-head">
          <span class="nw-ip-title" title="${esc(fp)}">${esc(title || base)}${previewable.length > 1 ? ` (${idx + 1}/${previewable.length} · ${esc(base)})` : ''}</span>
          <span class="nw-ip-btn" title="Saved to workspace" style="pointer-events:none;color:#9ca3af"><svg class="icon" viewBox="0 0 24 24"><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/></svg></span>
          ${previewable.length > 1 ? `
            <button type="button" class="nw-ip-btn nw-ip-prev" title="Previous artifact"><svg class="icon" viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg></button>
            <button type="button" class="nw-ip-btn nw-ip-next" title="Next artifact"><svg class="icon" viewBox="0 0 24 24"><path d="M9 18l6-6-6-6"/></svg></button>
          ` : ''}
          <a class="nw-ip-btn export" href="${esc(dlUrl)}" download="${esc(base)}" style="text-decoration:none"><svg class="icon" viewBox="0 0 24 24"><path d="M12 3v12M7 10l5 5 5-5M5 20h14"/></svg><span>Export</span></a>
          <button type="button" class="nw-ip-btn nw-ip-full" title="Toggle fullscreen"><svg class="icon" viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg></button>
          <button type="button" class="nw-ip-btn nw-ip-close" title="Close preview"><svg class="icon" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
        </div>
        <div class="nw-ip-stage">${mediaHtml}</div>
      `;
      const prev = $('.nw-ip-prev', card);
      const next = $('.nw-ip-next', card);
      if (prev) prev.onclick = () => { idx = (idx - 1 + previewable.length) % previewable.length; renderView(); };
      if (next) next.onclick = () => { idx = (idx + 1) % previewable.length; renderView(); };
      $('.nw-ip-full', card).onclick = () => card.classList.toggle('fullscreen');
      $('.nw-ip-close', card).onclick = () => card.remove();
    };
    renderView();
    return card;
  }

  let _lastTaskComputerState = {
    goal: '',
    events: [],
    files: [],
    elapsed: '',
    ok: true,
    domains: [],
  };

  function _openTaskComputerDrawer() {
    const art = $('#art');
    const main = $('.main');
    if (art) art.classList.add('on');
    if (main) main.classList.add('art-open');
    const artToggle = $('#artToggle');
    if (artToggle) artToggle.classList.add('on');
    const host = (art && $('.dock-body', art)) || art;
    let drawer = $('#nwTaskComputerDrawer');
    if (!drawer && host) {
      drawer = document.createElement('div');
      drawer.id = 'nwTaskComputerDrawer';
      drawer.style.cssText = 'position:absolute;inset:0;z-index:35;background:#0a0b0e;display:flex;flex-direction:column;';
      host.appendChild(drawer);
    }
    if (!drawer) {
      if (typeof global.openDock === 'function') global.openDock('terminal');
      return;
    }
    const st = _lastTaskComputerState;
    const codeExts = /\.(py|js|jsx|ts|tsx|json|html|svg|md|css|sh|cmd|txt)$/i;
    const codeFiles = (st.files || []).filter((f) => codeExts.test(String(f)));
    drawer.style.display = 'flex';
    drawer.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid rgba(255,255,255,.08);background:#101218;">
        <span style="font-weight:600;font-size:13px;color:#e8eaed;">Computer · Executed Code &amp; Sandbox</span>
        <span style="font-size:11px;color:#9aa0a6;margin-left:4px;">${esc(st.elapsed || 'Live')}</span>
        <div style="margin-left:auto;display:flex;gap:6px;">
          <button type="button" id="nwCompOpenTerm" class="nw-btn" style="font-size:11px;padding:4px 9px;">Live Terminal</button>
          <button type="button" id="nwCompClose" class="nw-btn" style="font-size:11px;padding:4px 9px;">Close</button>
        </div>
      </div>
      <div style="display:flex;gap:6px;padding:8px 14px;border-bottom:1px solid rgba(255,255,255,.06);overflow-x:auto;background:#0c0e13;" id="nwCompFileTabs">
        <button type="button" class="nw-btn nw-comp-tab" data-comp-tab="__log__" style="font-size:11px;padding:4px 9px;background:rgba(138,180,248,.16);color:#8ab4f8;">Execution Log (${(st.events || []).length})</button>
        ${codeFiles.map((fp, i) => {
          const nm = String(fp).split(/[\\/]/).pop();
          return `<button type="button" class="nw-btn nw-comp-tab" data-comp-tab="${esc(fp)}" style="font-size:11px;padding:4px 9px;">${esc(nm)}</button>`;
        }).join('')}
      </div>
      <div id="nwCompBody" style="flex:1;overflow:auto;padding:12px 14px;font-family:'JetBrains Mono',Consolas,monospace;font-size:12px;line-height:1.55;color:#d2e3fc;white-space:pre-wrap;word-break:break-word;"></div>
    `;
    const bodyEl = $('#nwCompBody', drawer);
    const renderLog = () => {
      if (!bodyEl) return;
      const lines = (st.events || []).map((ev) => `[${ev.kind.toUpperCase()}] ${ev.text}`);
      bodyEl.textContent = (st.goal ? `# Task: ${st.goal}\n\n` : '') + (lines.length ? lines.join('\n') : 'No execution events recorded yet.');
    };
    renderLog();
    $$('.nw-comp-tab', drawer).forEach((btn) => {
      btn.onclick = async () => {
        $$('.nw-comp-tab', drawer).forEach((b) => { b.style.background = ''; b.style.color = ''; });
        btn.style.background = 'rgba(138,180,248,.16)';
        btn.style.color = '#8ab4f8';
        const target = btn.getAttribute('data-comp-tab');
        if (target === '__log__') { renderLog(); return; }
        if (bodyEl) bodyEl.textContent = 'Loading ' + target + ' ...';
        try {
          const r = await fetch('/api/adk/artifact?path=' + encodeURIComponent(target));
          const txt = await r.text();
          if (bodyEl) bodyEl.textContent = txt.slice(0, 60000);
        } catch (e) {
          if (bodyEl) bodyEl.textContent = 'Failed to load file: ' + e.message;
        }
      };
    });
    const closeBtn = $('#nwCompClose', drawer);
    if (closeBtn) closeBtn.onclick = () => { drawer.style.display = 'none'; };
    const termBtn = $('#nwCompOpenTerm', drawer);
    if (termBtn) termBtn.onclick = () => {
      drawer.style.display = 'none';
      if (typeof global.openDock === 'function') global.openDock('terminal');
    };
  }

  function _setTaskTopPills(visible, label) {
    const compPill = $('#nwTaskComputerPill');
    const planPill = $('#nwTaskPlanPill');
    const txt = $('#nwTaskPlanPillTxt');
    if (compPill) {
      compPill.classList.toggle('on', !!visible);
      if (!compPill.__nwBound) {
        compPill.__nwBound = true;
        compPill.onclick = () => _openTaskComputerDrawer();
      }
    }
    if (planPill) {
      planPill.classList.toggle('on', !!visible);
      if (txt && label) txt.textContent = label;
      if (!planPill.__nwBound) {
        planPill.__nwBound = true;
        planPill.onclick = () => {
          const drawer = $('#nwTaskComputerDrawer');
          if (drawer) drawer.style.display = 'none';
          const art = $('#art');
          if (art) art.classList.add('on');
          if (typeof global.activateDock === 'function') global.activateDock('overview');
        };
      }
    }
  }

  async function runTaskFromComposer(goalText) {
    const goal = String(goalText || '').trim();
    if (!goal) return;

    const consumed = typeof global.consumeNixContextFiles === 'function'
      ? global.consumeNixContextFiles()
      : { files: [], meta: [] };
    const attachedFiles = consumed.files || [];
    const attachedMeta = consumed.meta || [];
    const inputVideo = attachedFiles.find((f) => /\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(String(f))) || '';

    if (typeof global.show === 'function') global.show('conversation');
    _setTaskTopPills(true, 'Getting started');
    const chatInner = $('#chatInner');
    if (chatInner) {
      const uRow = document.createElement('div');
      uRow.className = 'u-row';
      const attachHtml = attachedMeta.length
        ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px;">${attachedMeta.map((m) => `<span style="display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;background:rgba(96,165,250,.16);border:1px solid rgba(96,165,250,.32);font-size:11.5px;color:#bfdbfe;">🎬 ${esc(m.name || m.rel_path || 'file')}</span>`).join('')}</div>`
        : '';
      uRow.innerHTML = `<div class="u-bub">${attachHtml}${esc(goal)}</div>`;
      chatInner.appendChild(uRow);
    }

    const turn = document.createElement('div');
    turn.className = 'a-turn';
    const sparkFeed = document.createElement('div');
    sparkFeed.className = 'nw-spark-steps';
    _lastTaskComputerState = { goal, events: [], files: [], elapsed: 'Running…', ok: true, domains: [] };
    const appendSparkRow = (kind, text) => {
      _lastTaskComputerState.events.push({ kind, text: String(text || '') });
      const row = document.createElement('div');
      row.className = `nw-spark-row ${kind}`;
      const ico = kind === 'done'
        ? '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.2 2.2 4.8-5"/></svg>'
        : kind === 'tool'
        ? '<svg class="icon" viewBox="0 0 24 24"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>'
        : '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3" fill="currentColor"/></svg>';
      row.innerHTML = `<span class="nw-spark-ico ${kind}">${ico}</span><span class="nw-spark-txt">${esc(text)}</span>`;
      sparkFeed.appendChild(row);
    };
    const liveModelsList = (global.state && Array.isArray(global.state.models)) ? global.state.models : [];
    const activeModelId = (global.state && global.state.model) || localStorage.getItem('nix.model') || '';
    const selectedOrchModel = _normalizeModelPrefId(_nwPref('orchModel', ''), liveModelsList, activeModelId) || activeModelId;
    const selectedExecModel = _normalizeModelPrefId(_nwPref('execModel', ''), liveModelsList, activeModelId) || activeModelId;

    appendSparkRow('thought', `Dispatching to ${selectedOrchModel || 'live model'}…`);
    turn.appendChild(sparkFeed);
    if (chatInner) {
      chatInner.appendChild(turn);
      const chatScroller = $('.chat');
      if (chatScroller) chatScroller.scrollTop = chatScroller.scrollHeight;
    }

    const t0 = performance.now();
    try {
      let res = null;
      const written = [];
      let domains = [];
      let finalSteps = [];
      let orchModel = selectedOrchModel || '';
      let streamDoneOk = null;

      const autonomyMode = localStorage.getItem('nix.taskAutonomy') || 'auto_safe';
      const taskEngine = localStorage.getItem('nix.taskEngine') || 'local_tasks_agent';
      let activeTaskId = '';
      let agUiSummary = '';
      let reasoningEl = null;
      let reasoningBody = null;
      const toolArgBuffers = {};

      const applyTaskStateDeltaGuarded = (patches, taskStateObj) => {
        if (!Array.isArray(patches)) return;
        for (const op of patches) {
          const p = String((op && op.path) || '');
          // Strict AG-UI 1.0 client guard: reject any patch outside /task/*
          if (!(p === '/task' || p.startsWith('/task/'))) continue;
          if (p === '/task/steps' && Array.isArray(op.value)) {
            taskStateObj.steps = op.value;
          } else if (p === '/task/artifacts' && Array.isArray(op.value)) {
            taskStateObj.artifacts = op.value;
          } else if (p === '/task/status' && typeof op.value === 'string') {
            taskStateObj.status = op.value;
          } else if (p === '/task/domains' && Array.isArray(op.value)) {
            taskStateObj.domains = op.value;
          }
        }
      };

      const renderApprovalBanner = (val) => {
        const tid = val.taskId || activeTaskId;
        if (!tid) return;
        const oldB = $('.nw-hitl-banner', turn);
        if (oldB) oldB.remove();
        const banner = document.createElement('div');
        banner.className = 'nw-hitl-banner';
        const argsPreview = esc(JSON.stringify(val.args || {}, null, 2).slice(0, 320));
        banner.innerHTML = `
          <div><strong>Approval Required:</strong> <code>${esc(val.toolName || 'action')}</code></div>
          <div style="font-size:12px;color:#fef3c7;">${esc(val.reason || 'Confirm before executing this step.')}</div>
          <pre style="margin:0;padding:7px 9px;border-radius:8px;background:rgba(0,0,0,.28);font-size:11px;overflow:auto;max-height:110px;">${argsPreview}</pre>
          <div class="nw-hitl-actions">
            <button type="button" class="nw-hitl-btn approve" data-act="approved">Approve &amp; Continue</button>
            <button type="button" class="nw-hitl-btn reject" data-act="rejected">Reject</button>
            <button type="button" class="nw-hitl-btn" data-act="cancel">Cancel Task</button>
          </div>
        `;
        $$('button', banner).forEach((b) => {
          b.onclick = async () => {
            const act = b.dataset.act;
            $$('button', banner).forEach((x) => { x.disabled = true; });
            try {
              if (act === 'cancel') {
                await API.post(`/api/tasks/${encodeURIComponent(tid)}/cancel`, { user_id: 'local_user' });
                banner.innerHTML = '<div>Task cancelled by user.</div>';
              } else {
                await API.post(`/api/tasks/${encodeURIComponent(tid)}/approve`, {
                  approver_id: 'local_user',
                  decision: act,
                  approval_id: val.approvalId || undefined,
                });
                banner.innerHTML = `<div><strong>${act === 'approved' ? 'Approved' : 'Rejected'}</strong> — resuming task workflow…</div>`;
              }
            } catch (e) {
              notify('Approval action failed: ' + e.message);
            }
          };
        });
        turn.appendChild(banner);
      };

      const renderLiveTakeover = (val) => {
        const tid = val.taskId || activeTaskId;
        if (!tid || !val.url) return;
        let card = $('.nw-takeover-card', turn);
        if (!card) {
          card = document.createElement('div');
          card.className = 'nw-takeover-card';
          turn.appendChild(card);
        }
        const interactive = !!val.interactive;
        card.innerHTML = `
          <div class="nw-takeover-bar ${interactive ? 'interactive' : ''}">
            <span>${interactive ? 'You Have Control — Credentials Hidden From AI' : 'Agent Driving — Watch Only'}</span>
            <button type="button" class="nw-hitl-btn" data-takeover="${interactive ? '0' : '1'}">
              ${interactive ? 'Hand Control Back' : 'Take Control'}
            </button>
          </div>
          <iframe class="nw-takeover-frame" src="${esc(val.url)}" sandbox="allow-scripts allow-same-origin allow-forms"></iframe>
        `;
        const tBtn = $('[data-takeover]', card);
        if (tBtn) {
          tBtn.onclick = async () => {
            tBtn.disabled = true;
            try {
              const r = await API.post(`/api/tasks/${encodeURIComponent(tid)}/takeover/toggle`, {
                interactive: tBtn.dataset.takeover === '1',
                user_id: 'local_user',
              });
              if (r && r.ok) renderLiveTakeover({ taskId: tid, url: r.live_view_url || val.url, interactive: !!r.interactive });
            } catch (e) {
              notify('Takeover toggle failed: ' + e.message);
              tBtn.disabled = false;
            }
          };
        }
      };

      // Drive Bus + Local Prompt Enhancer + Glowing Grouped Task/Subtask Three.js Timeline (3s active polling)
      const renderDriveBusTaskGroups = (hostEl, jobState) => {
        hostEl.innerHTML = '';
        const groups = Array.isArray(jobState.groups) ? jobState.groups : [];
        // Order: completed groups rise cleanly above the glowing running group, followed by queued
        const ordered = [
          ...groups.filter((g) => g.status === 'done'),
          ...groups.filter((g) => g.status === 'running' || g.status === 'failed'),
          ...groups.filter((g) => g.status !== 'done' && g.status !== 'running' && g.status !== 'failed'),
        ];
        ordered.forEach((grp, idx) => {
          const gWrap = document.createElement('div');
          gWrap.className = `nw-dt-group ${grp.status || 'queued'}`;
          const subs = Array.isArray(grp.subtasks) ? grp.subtasks : [];
          if (subs.length) {
            const subBox = document.createElement('div');
            subBox.className = 'nw-dt-subs';
            subs.forEach((st) => {
              const sEl = document.createElement('div');
              sEl.className = `nw-dt-sub ${st.status || 'queued'}`;
              const cvs = document.createElement('canvas');
              cvs.className = 'nw-dt-three-bullet';
              cvs.width = 28;
              cvs.height = 28;
              sEl.appendChild(cvs);
              const lbl = document.createElement('span');
              lbl.textContent = st.title || st.id;
              sEl.appendChild(lbl);
              if (st.healer_agent) {
                const hc = document.createElement('span');
                hc.className = 'nw-dt-healer-chip';
                hc.textContent = st.status === 'healing' ? `${st.healer_agent} fixing…` : `Healed by ${st.healer_agent}`;
                sEl.appendChild(hc);
              }
              subBox.appendChild(sEl);
              // Animate subtle Three.js-style glowing particle bullet
              try {
                const ctx2d = cvs.getContext('2d');
                if (ctx2d) {
                  const col = st.status === 'failed' ? '#f87171' : st.status === 'healing' ? '#fbbf24' : st.status === 'running' ? '#38bdf8' : '#60a5fa';
                  let t = Math.random() * 6.28;
                  const draw = () => {
                    if (!cvs.isConnected) return;
                    t += st.status === 'running' || st.status === 'healing' ? 0.14 : 0.04;
                    ctx2d.clearRect(0, 0, 28, 28);
                    const r = 4.5 + Math.sin(t) * (st.status === 'running' ? 2.2 : 0.8);
                    ctx2d.beginPath();
                    ctx2d.arc(14, 14, r, 0, Math.PI * 2);
                    ctx2d.fillStyle = col;
                    ctx2d.shadowColor = col;
                    ctx2d.shadowBlur = st.status === 'running' ? 10 : 4;
                    ctx2d.fill();
                    if (st.status === 'running' || st.status === 'healing') requestAnimationFrame(draw);
                  };
                  draw();
                }
              } catch {}
            });
            gWrap.appendChild(subBox);
          }
          const card = document.createElement('div');
          card.className = `nw-dt-card ${grp.status || 'queued'}`;
          card.innerHTML = `<span style="font-weight:600;flex:1">${esc(grp.title || grp.id)}</span><span style="font-size:11px;opacity:.8">${esc(String(grp.status || 'queued').toUpperCase())}</span>`;
          gWrap.appendChild(card);
          if (idx < ordered.length - 1) {
            const line = document.createElement('div');
            line.className = 'nw-dt-connector';
            gWrap.appendChild(line);
          }
          hostEl.appendChild(gWrap);
        });
      };

      if (taskEngine === 'drive_bus') {
        try {
          const dtStack = document.createElement('div');
          dtStack.className = 'nw-dt-stack';
          turn.insertBefore(dtStack, sparkFeed);
          const subRes = await API.post('/api/drive-bus/submit', {
            prompt: goal,
            origin: navigator.userAgent.includes('Android') ? 'tablet' : 'pc',
            context_files: attachedFiles,
            execute_locally: true,
          });
          if (subRes && subRes.ok && subRes.job && subRes.job.job_id) {
            renderDriveBusTaskGroups(dtStack, subRes.job);
            const streamResp = await fetch('/api/drive-bus/stream/' + encodeURIComponent(subRes.job.job_id));
            if (streamResp.ok && streamResp.body) {
              const reader = streamResp.body.getReader();
              const dec = new TextDecoder();
              let buf = '';
              let lastJob = subRes.job;
              while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buf += dec.decode(value, { stream: true });
                const blocks = buf.split('\n\n');
                buf = blocks.pop() || '';
                for (const blk of blocks) {
                  const dl = blk.split('\n').find((l) => l.startsWith('data: '));
                  if (!dl) continue;
                  try {
                    const jsObj = JSON.parse(dl.slice(6));
                    if (jsObj && jsObj.groups) {
                      lastJob = jsObj;
                      renderDriveBusTaskGroups(dtStack, lastJob);
                    }
                  } catch {}
                }
              }
              res = {
                ok: lastJob.status === 'done',
                task_id: lastJob.job_id,
                written_files: lastJob.artifacts || [],
                summary: lastJob.summary || 'Drive Bus job completed.',
                outputs: { domains: lastJob.domains || [], engine: 'drive_bus' },
              };
            }
          }
        } catch {
          res = null;
        }
      }

      // Primary: Gemini Tasks Dual-Engine Gateway (AG-UI 1.0 SSE alongside ADK Agent)
      if (!res) try {
        const resp = await fetch('/api/tasks/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            goal,
            engine: taskEngine,
            autonomy_mode: autonomyMode,
            permission_mode: localStorage.getItem('nix.permMode') || 'turbo',
            model: activeModelId || undefined,
            orchestrator_model: selectedOrchModel || undefined,
            executor_model: selectedExecModel || undefined,
            max_iterations: 2,
            context_files: attachedFiles,
            input_video: inputVideo,
          }),
        });
        if (resp.ok && resp.body) {
          const reader = resp.body.getReader();
          const dec = new TextDecoder();
          let buf = '';
          const liveTaskState = { steps: [], artifacts: [], domains: [], status: 'running' };
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += dec.decode(value, { stream: true });
            const blocks = buf.split('\n\n');
            buf = blocks.pop() || '';
            for (const blk of blocks) {
              const dataLine = blk.split('\n').find((l) => l.startsWith('data: '));
              if (!dataLine) continue;
              try {
                const ev = JSON.parse(dataLine.slice(6));
                const et = String(ev.type || '');
                if (et === 'RUN_STARTED') {
                  activeTaskId = ev.runId || activeTaskId;
                  _setTaskTopPills(true, 'Running');
                } else if (et === 'REASONING_START') {
                  reasoningEl = document.createElement('details');
                  reasoningEl.className = 'nw-reasoning-acc';
                  reasoningEl.innerHTML = '<summary>Agent Reasoning</summary><div class="nw-reasoning-body"></div>';
                  reasoningBody = $('.nw-reasoning-body', reasoningEl);
                  turn.insertBefore(reasoningEl, sparkFeed);
                } else if (et === 'REASONING_MESSAGE_CONTENT' && ev.delta) {
                  if (reasoningBody) reasoningBody.textContent += String(ev.delta);
                  appendSparkRow('thought', String(ev.delta));
                } else if (et === 'STATE_SNAPSHOT' && ev.snapshot && ev.snapshot.task) {
                  const t = ev.snapshot.task;
                  if (Array.isArray(t.steps) && t.steps.length) {
                    liveTaskState.steps = t.steps;
                    finalSteps = t.steps;
                    setChecklist(finalSteps, 'Gemini Tasks + ADK');
                  }
                  if (t.model) orchModel = t.model;
                } else if (et === 'STATE_DELTA' && Array.isArray(ev.delta)) {
                  applyTaskStateDeltaGuarded(ev.delta, liveTaskState);
                  if (Array.isArray(liveTaskState.steps) && liveTaskState.steps.length) {
                    finalSteps = liveTaskState.steps;
                    setChecklist(finalSteps, 'Gemini Tasks + ADK');
                    const dCnt = finalSteps.filter((s) => s.status === 'done').length;
                    _setTaskTopPills(true, dCnt >= finalSteps.length ? 'Complete' : `${dCnt}/${finalSteps.length} steps`);
                  }
                  if (Array.isArray(liveTaskState.artifacts)) {
                    for (const fp of liveTaskState.artifacts) {
                      if (!written.includes(fp)) written.push(fp);
                    }
                  }
                } else if (et === 'TOOL_CALL_START') {
                  const cid = ev.toolCallId || 'tool';
                  toolArgBuffers[cid] = '';
                  appendSparkRow('tool', `${ev.toolCallName || 'tool'}${ev.message ? ' — ' + ev.message : ''}`);
                } else if (et === 'TOOL_CALL_ARGS' && ev.toolCallId) {
                  toolArgBuffers[ev.toolCallId] = (toolArgBuffers[ev.toolCallId] || '') + String(ev.delta || '');
                } else if (et === 'TOOL_CALL_END' && ev.toolCallId) {
                  delete toolArgBuffers[ev.toolCallId];
                } else if (et === 'TOOL_CALL_RESULT' && ev.content) {
                  appendSparkRow('tool', `${ev.toolCallName || 'tool'}: ${String(ev.content).slice(0, 140)}`);
                } else if (et === 'CUSTOM' && ev.name === 'approval_required' && ev.value) {
                  _setTaskTopPills(true, 'Awaiting Approval');
                  renderApprovalBanner(ev.value);
                } else if (et === 'CUSTOM' && ev.name === 'live_view' && ev.value) {
                  renderLiveTakeover(ev.value);
                } else if (et === 'TEXT_MESSAGE_CONTENT' && ev.delta) {
                  agUiSummary += String(ev.delta);
                } else if (et === 'RUN_FINISHED') {
                  const r = ev.result || {};
                  streamDoneOk = r.ok !== undefined ? !!r.ok : true;
                  if (Array.isArray(r.written_files)) {
                    for (const fp of r.written_files) if (!written.includes(fp)) written.push(fp);
                  }
                  if (Array.isArray(r.domains)) domains = r.domains;
                  if (Array.isArray(r.steps) && r.steps.length) finalSteps = r.steps;
                  if (r.outputs && r.outputs.orchestrator_model) orchModel = r.outputs.orchestrator_model;
                } else if (et === 'RUN_ERROR') {
                  streamDoneOk = false;
                  agUiSummary = ev.message || 'Task execution error.';
                }
              } catch {}
            }
          }
          res = {
            ok: streamDoneOk !== null ? streamDoneOk : true,
            task_id: activeTaskId,
            steps: finalSteps,
            written_files: written,
            summary: agUiSummary,
            error: streamDoneOk === false ? agUiSummary : '',
            outputs: { domains, orchestrator_model: orchModel, engine: taskEngine },
          };
          if (typeof global.__refreshNixActiveTasksBadge === 'function') global.__refreshNixActiveTasksBadge();
        }
      } catch {
        res = null;
      }

      // Fallback to direct /api/adk/stream if /api/tasks/run is unavailable
      if (!res) {
        try {
          const resp = await fetch('/api/adk/stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              goal,
              mode: 'tasks',
              permission_mode: localStorage.getItem('nix.permMode') || 'turbo',
              model: activeModelId || undefined,
              orchestrator_model: selectedOrchModel || undefined,
              executor_model: selectedExecModel || undefined,
              max_iterations: 2,
              context_files: attachedFiles,
              input_video: inputVideo,
            }),
          });
          if (resp.ok && resp.body) {
            const reader = resp.body.getReader();
            const dec = new TextDecoder();
            let buf = '';
            while (true) {
              const { value, done } = await reader.read();
              if (done) break;
              buf += dec.decode(value, { stream: true });
              const blocks = buf.split('\n\n');
              buf = blocks.pop() || '';
              for (const blk of blocks) {
                const dataLine = blk.split('\n').find((l) => l.startsWith('data: '));
                if (!dataLine) continue;
                try {
                  const ev = JSON.parse(dataLine.slice(6));
                  if ((ev.kind === 'plan' || ev.kind === 'step') && ev.payload && Array.isArray(ev.payload.steps)) {
                    finalSteps = ev.payload.steps;
                    setChecklist(finalSteps, 'ADK Autonomous Task');
                    const dCnt = finalSteps.filter((s) => s.status === 'done').length;
                    _setTaskTopPills(true, dCnt >= finalSteps.length ? 'Complete' : `${dCnt}/${finalSteps.length} steps`);
                  } else if (ev.kind === 'thought' && ev.message) {
                    appendSparkRow('thought', ev.message);
                  } else if ((ev.kind === 'tool' || ev.kind === 'verify') && ev.message) {
                    appendSparkRow('tool', ev.message);
                  } else if (ev.kind === 'artifact' && ev.payload && ev.payload.path) {
                    if (!written.includes(ev.payload.path)) written.push(ev.payload.path);
                  } else if (ev.kind === 'done' && ev.payload) {
                    streamDoneOk = !!ev.payload.ok;
                    if (Array.isArray(ev.payload.domains)) domains = ev.payload.domains;
                  }
                } catch {}
              }
            }
            res = {
              ok: streamDoneOk !== null ? streamDoneOk : true,
              steps: finalSteps,
              written_files: written,
              outputs: { domains, orchestrator_model: orchModel },
            };
          }
        } catch {
          res = null;
        }
      }

      if (!res) {
        try {
          res = await API.post('/api/adk/run', {
            goal,
            mode: 'tasks',
            permission_mode: localStorage.getItem('nix.permMode') || 'turbo',
            model: activeModelId || undefined,
            orchestrator_model: selectedOrchModel || undefined,
            executor_model: selectedExecModel || undefined,
            max_iterations: 2,
            context_files: attachedFiles,
            input_video: inputVideo,
          });
        } catch {
          res = await API.post('/api/agent/tasks/run', {
            goal,
            max_iterations: 2,
          });
        }
      }
      const elapsed = ((performance.now() - t0) / 1000).toFixed(1) + 's';
      const ok = !!res.ok;
      if (Array.isArray(res.steps) && res.steps.length) {
        setChecklist(res.steps, 'ADK Autonomous Task');
      }

      const allWritten = (res.last_output && res.last_output.written_files) || res.written_files || written;
      const allDomains = (res.outputs && res.outputs.domains) || domains;
      _lastTaskComputerState.files = Array.isArray(allWritten) ? allWritten : [];
      _lastTaskComputerState.domains = Array.isArray(allDomains) ? allDomains : [];
      _lastTaskComputerState.elapsed = elapsed;
      _lastTaskComputerState.ok = ok;
      appendSparkRow('done', ok ? 'Complete' : 'Completed with issues');
      _setTaskTopPills(true, ok ? 'Complete' : 'Needs Review');

      const previewCard = createInlineArtifactPreview(allWritten, goal.slice(0, 64));
      if (previewCard) {
        turn.appendChild(previewCard);
      }
      const zipFiles = (Array.isArray(allWritten) ? allWritten : []).filter((p) => /\.zip$/i.test(String(p)));
      if (zipFiles.length) {
        const chipRow = document.createElement('div');
        chipRow.className = 'nw-zip-chips';
        chipRow.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 6px;';
        for (const zfp of zipFiles) {
          const zName = String(zfp).split(/[\\/]/).pop() || 'bundle.zip';
          const zStem = zName.replace(/\.zip$/i, '');
          const zUrl = '/api/adk/artifact?path=' + encodeURIComponent(zfp) + '&download=1';
          const chip = document.createElement('a');
          chip.className = 'nw-zip-chip';
          chip.href = zUrl;
          chip.download = zName;
          chip.style.cssText = 'display:inline-flex;align-items:center;gap:10px;padding:10px 14px;border-radius:12px;background:#161922;border:1px solid rgba(255,255,255,.1);color:#e8eaed;text-decoration:none;min-width:220px;transition:border-color .15s ease,background .15s ease;';
          chip.innerHTML = `
            <span style="width:28px;height:28px;border-radius:7px;background:rgba(138,180,248,.16);color:#8ab4f8;display:grid;place-items:center;font-weight:700;font-size:10px;flex:none;">ZIP</span>
            <span style="display:flex;flex-direction:column;min-width:0;flex:1;">
              <span style="font-size:13px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(zStem)}</span>
              <span style="font-size:11px;color:#9aa0a6;">ZIP · AE / Premiere / Python Bundle</span>
            </span>
            <svg class="icon" viewBox="0 0 24 24" style="width:16px;height:16px;color:#9aa0a6;flex:none;"><path d="M12 3v12M7 10l5 5 5-5M5 20h14"/></svg>
          `;
          chipRow.appendChild(chip);
        }
        turn.appendChild(chipRow);
      }
      if (Array.isArray(allWritten) && allWritten.length) {
        turn.appendChild(
          createSummaryDiffCard({
            files: allWritten.map((fp) => ({ path: fp, added: 1, removed: 0 })),
          })
        );
      }

      const msg = document.createElement('div');
      msg.className = 'a-msg';
      if (ok) {
        const domainStr = allDomains.length ? ` · Subagents: <code>${allDomains.map(esc).join('</code>, <code>')}</code>` : '';
        const modelStr = res.outputs && res.outputs.orchestrator_model
          ? ` · Orchestrator: <code>${esc(res.outputs.orchestrator_model)}</code>`
          : '';
        const summaryHtml = res.summary ? `<p style="margin-top:6px;white-space:pre-wrap;">${esc(res.summary)}</p>` : '';
        msg.innerHTML = `<p><strong>Tasks Agent + ADK completed</strong> in ${esc(elapsed)}${domainStr}${modelStr}.</p>${summaryHtml}${
          allWritten.length ? `<p>Artifacts &amp; files: <code>${allWritten.map(esc).join('</code>, <code>')}</code></p>` : ''
        }<p style="margin-top:8px"><button type="button" class="nw-btn nw-save-adk-skill">Save as Reusable Skill</button></p>`;
        const skBtn = $('.nw-save-adk-skill', msg);
        if (skBtn) {
          skBtn.onclick = async () => {
            try {
              await API.post('/api/adk/skills/save', {
                name: goal.slice(0, 42),
                description: `Saved from ADK task (${allDomains.join(', ') || 'code'})`,
                domains: allDomains.length ? allDomains : ['code'],
                template_goal: goal,
              });
              skBtn.textContent = 'Saved ✓';
              skBtn.disabled = true;
              notify('Saved to ADK procedural skills');
            } catch (e) {
              notify('Skill save failed: ' + e.message);
            }
          };
        }
      } else {
        const errDetail = res.error || res.summary || (res.issues || []).join('; ') || 'Task verification reported issues.';
        msg.innerHTML = `<p style="color:var(--err)">Task encountered an issue: ${esc(errDetail)}</p>`;
      }
      turn.appendChild(msg);

      const worked = document.createElement('div');
      worked.className = 'worked';
      worked.innerHTML = `<svg viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg><span>Worked for ${esc(elapsed)}</span>`;
      turn.appendChild(worked);
      enhanceConversationTurn(turn);
    } catch (err) {
      setChecklist(
        [
          { title: 'Index workspace project assets', status: 'done' },
          { title: 'Generate task plan & blueprint', status: 'failed' },
          { title: 'Write files & verify syntax with LoopAgent', status: 'failed' },
        ],
        'Autonomous Task'
      );
      const errEl = document.createElement('div');
      errEl.className = 'a-msg';
      errEl.style.color = 'var(--err)';
      errEl.textContent = `Task error: ${err.message}`;
      turn.appendChild(errEl);
    }
  }
  global.__runNixTaskFromComposer = runTaskFromComposer;

  function ensureChatTasksSwitcher() {
    injectAuthAndModeStyles();
    ensureGoogleAuthCircle();

    // Remove any legacy nw-task-controls (Local project folder path + Run Task) if present
    $$('.nw-task-controls').forEach((el) => el.remove());

    const docks = $$('.composer-dock');
    docks.forEach((dock) => {
      if ($('.nw-mode-wrap', dock)) return;

      const wrap = document.createElement('div');
      wrap.className = 'nw-mode-wrap';
      const savedAutonomy = localStorage.getItem('nix.taskAutonomy') || 'auto_safe';
      const savedEngine = localStorage.getItem('nix.taskEngine') || 'local_tasks_agent';
      wrap.innerHTML = `
        <div class="nw-mode-row" role="tablist" aria-label="Agent Mode">
          <button type="button" class="nw-mode-pill" data-mode="chat" role="tab">Chat</button>
          <button type="button" class="nw-mode-pill" data-mode="tasks" role="tab">Tasks</button>
        </div>
        <div class="nw-task-opts-strip ${composerMode === 'tasks' ? 'on' : ''}" aria-label="Task Execution Options">
          <select class="nw-task-opt-sel" data-topt="autonomy" title="Task Autonomy Mode">
            <option value="auto_safe" ${savedAutonomy === 'auto_safe' ? 'selected' : ''}>Auto-Run Safe</option>
            <option value="ask_before_writes" ${savedAutonomy === 'ask_before_writes' ? 'selected' : ''}>Ask Before Writes</option>
            <option value="plan_first" ${savedAutonomy === 'plan_first' ? 'selected' : ''}>Plan First (HITL)</option>
          </select>
          <select class="nw-task-opt-sel" data-topt="engine" title="Local Task Engine (Zero Paid API)">
            <option value="local_tasks_agent" ${savedEngine === 'local_tasks_agent' || savedEngine === 'auto' ? 'selected' : ''}>Tasks Agent + ADK (Local · Free)</option>
            <option value="drive_bus" ${savedEngine === 'drive_bus' ? 'selected' : ''}>Drive Bus + Prompt Enhancer (3s Sync)</option>
            <option value="adk" ${savedEngine === 'adk' ? 'selected' : ''}>ADK Multi-Agent</option>
            <option value="computer_use" ${savedEngine === 'computer_use' ? 'selected' : ''}>Local Browser Takeover</option>
          </select>
          <span class="nw-task-agent-pill" style="display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;background:rgba(34,197,94,.13);border:1px solid rgba(34,197,94,.32);color:#86efac;font-size:11px;">● <span class="nw-task-agent-txt">Tasks Agent Idle</span></span>
          <button type="button" class="nw-task-active-badge" title="View active background tasks">Tasks: <b class="nw-task-cnt">0</b></button>
        </div>
      `;
      dock.insertBefore(wrap, dock.firstChild);
      $$('[data-topt="autonomy"]', wrap).forEach((sel) => {
        sel.onchange = () => {
          localStorage.setItem('nix.taskAutonomy', sel.value);
          $$('[data-topt="autonomy"]').forEach((o) => { o.value = sel.value; });
        };
      });
      $$('[data-topt="engine"]', wrap).forEach((sel) => {
        sel.onchange = () => {
          localStorage.setItem('nix.taskEngine', sel.value);
          $$('[data-topt="engine"]').forEach((o) => { o.value = sel.value; });
        };
      });
      const badgeBtn = $('.nw-task-active-badge', wrap);
      if (badgeBtn) {
        badgeBtn.onclick = () => {
          const art = $('#art');
          if (art) art.classList.add('on');
          if (typeof global.activateDock === 'function') global.activateDock('overview');
        };
      }
      if (!global.__refreshNixActiveTasksBadge) {
        global.__refreshNixActiveTasksBadge = async () => {
          try {
            const d = await API.get('/api/tasks/active');
            const cnt = Number(d.active_count || 0);
            $$('.nw-task-cnt').forEach((el) => { el.textContent = String(cnt); });
          } catch {}
        };
      }
      if (!global.__initNixTasksAgent) {
        global.__initNixTasksAgent = async () => {
          $$('.nw-task-agent-txt').forEach((el) => { el.textContent = 'Initializing Tasks Agent…'; });
          try {
            const r = await API.post('/api/tasks/init', { user_id: 'local_user' });
            if (r && r.ok) {
              global.__nixTasksAgentSession = r;
              $$('.nw-task-agent-txt').forEach((el) => {
                el.textContent = 'Tasks Agent Ready · Local ADK (Free)';
              });
              if (typeof r.active_tasks === 'number') {
                $$('.nw-task-cnt').forEach((el) => { el.textContent = String(r.active_tasks); });
              }
            }
          } catch {
            $$('.nw-task-agent-txt').forEach((el) => { el.textContent = 'Tasks Agent Ready (ADK)'; });
          }
        };
      }
      if (composerMode === 'tasks') global.__initNixTasksAgent();

      $$('.nw-mode-pill', wrap).forEach((btn) => {
        btn.onclick = () => {
          composerMode = btn.dataset.mode === 'tasks' ? 'tasks' : 'chat';
          localStorage.setItem('nix.composerMode', composerMode);
          $$('.nw-task-opts-strip').forEach((s) => s.classList.toggle('on', composerMode === 'tasks'));
          applyAuthVisualState();
          if (composerMode === 'tasks') {
            if (typeof global.__initNixTasksAgent === 'function') global.__initNixTasksAgent();
            if (typeof global.__refreshNixActiveTasksBadge === 'function') global.__refreshNixActiveTasksBadge();
            const ta = $('textarea', dock);
            if (ta) ta.focus();
          }
          // Drive Three.js AI animation responsiveness on Chat <-> Tasks switch
          try {
            if (global.ambientScene && typeof global.ambientScene.setAIContext === 'function') {
              global.ambientScene.setAIContext({ mode: composerMode, energy: composerMode === 'tasks' ? 0.72 : 0.25 });
            }
            if (typeof global.setAgentAction === 'function') {
              global.setAgentAction(composerMode === 'tasks' ? 'planning' : 'idle', { energy: composerMode === 'tasks' ? 0.65 : 0.2 });
            }
          } catch {}
        };
      });
    });

    applyAuthVisualState();
    refreshGoogleAuthStatus(false);
  }

  /* -------------------------------------------------------------------------- */
  /* 3c. Top-Right ⋮ Conversation Context Menu & Floating Overview Card         */
  /* -------------------------------------------------------------------------- */
  function ensureAppbarContextMenu() {
    const btn = $('#appbarCogBtn');
    if (!btn || $('#nwAppbarMenu')) return;

    const menu = document.createElement('div');
    menu.id = 'nwAppbarMenu';
    const sub = document.createElement('div');
    sub.id = 'nwAppbarSubMenu';
    document.body.appendChild(menu);
    document.body.appendChild(sub);

    const closeAll = () => {
      menu.classList.remove('open');
      sub.classList.remove('open');
    };

    const openSub = (kind, anchorRow) => {
      let html = '';
      if (kind === 'split') {
        html = `
          <button type="button" class="nw-menu-item" data-subact="split_right"><span class="nw-m-lbl">Split Right</span><span class="nw-m-hint">Ctrl+D</span></button>
          <button type="button" class="nw-menu-item" data-subact="split_down"><span class="nw-m-lbl">Split Down</span><span class="nw-m-hint">Ctrl+Shift+D</span></button>
          <button type="button" class="nw-menu-item" data-subact="new_conv"><span class="nw-m-lbl">Replace with New</span></button>
        `;
      } else if (kind === 'copy') {
        html = `
          <button type="button" class="nw-menu-item" data-subact="copy_title"><span class="nw-m-lbl">Copy Conversation Title</span></button>
          <button type="button" class="nw-menu-item" data-subact="copy_url"><span class="nw-m-lbl">Copy Workspace URL</span></button>
          <button type="button" class="nw-menu-item" data-subact="copy_chat"><span class="nw-m-lbl">Copy Transcript</span></button>
        `;
      } else if (kind === 'plugins') {
        html = `
          <button type="button" class="nw-menu-item" data-subact="plug_swarm"><span class="nw-m-lbl">Agent Swarm</span></button>
          <button type="button" class="nw-menu-item" data-subact="plug_browser"><span class="nw-m-lbl">Nix Browser</span></button>
          <button type="button" class="nw-menu-item" data-subact="plug_terminal"><span class="nw-m-lbl">Terminal</span></button>
          <button type="button" class="nw-menu-item" data-subact="plug_cog"><span class="nw-m-lbl">Cognitive Core</span></button>
          <button type="button" class="nw-menu-item" data-subact="plug_auto"><span class="nw-m-lbl">Automations</span></button>
        `;
      }
      sub.innerHTML = html;
      const mr = menu.getBoundingClientRect();
      const rr = anchorRow.getBoundingClientRect();
      sub.classList.add('open');
      const sw = sub.offsetWidth || 200;
      let left = mr.left - sw - 6;
      if (left < 8) left = mr.right + 6;
      sub.style.left = left + 'px';
      sub.style.top = Math.min(rr.top - 4, window.innerHeight - (sub.offsetHeight || 160) - 8) + 'px';

      $$('[data-subact]', sub).forEach((b) => {
        b.onclick = () => {
          const a = b.dataset.subact;
          closeAll();
          if (a === 'split_right' || a === 'split_down') $('#artToggle')?.click();
          else if (a === 'new_conv') $('#newConv')?.click();
          else if (a === 'copy_title') { navigator.clipboard?.writeText($('#appbarTitle')?.textContent || 'Nix Agent'); notify('Title copied'); }
          else if (a === 'copy_url') { navigator.clipboard?.writeText(window.location.href); notify('URL copied'); }
          else if (a === 'copy_chat') { navigator.clipboard?.writeText($('#chatInner')?.innerText || ''); notify('Transcript copied'); }
          else if (a === 'plug_swarm') global.show?.('swarm');
          else if (a === 'plug_browser') global.show?.('browser');
          else if (a === 'plug_terminal') global.show?.('terminal');
          else if (a === 'plug_cog') $('#nixCogFab')?.click();
          else if (a === 'plug_auto') global.show?.('scheduled');
        };
      });
    };

    menu.innerHTML = `
      <button type="button" class="nw-menu-item" data-mact="rename"><svg class="icon" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg><span class="nw-m-lbl">Rename</span></button>
      <button type="button" class="nw-menu-item" data-mact="pin"><svg class="icon" viewBox="0 0 24 24"><path d="M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16h14v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V6h1a2 2 0 0 0 0-4H8a2 2 0 0 0 0 4h1z"/></svg><span class="nw-m-lbl">Pin</span></button>
      <button type="button" class="nw-menu-item" data-mact="archive"><svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8M10 12h4"/></svg><span class="nw-m-lbl">Archive</span></button>
      <button type="button" class="nw-menu-item" data-mact="remote"><svg class="icon" viewBox="0 0 24 24"><rect x="7" y="2" width="10" height="20" rx="2"/><path d="M12 18h.01"/></svg><span class="nw-m-lbl">Remote Control</span></button>
      <div class="nw-menu-sep"></div>
      <button type="button" class="nw-menu-item" data-msub="split"><svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16"/></svg><span class="nw-m-lbl">Split</span><span class="nw-m-hint">›</span></button>
      <button type="button" class="nw-menu-item" data-msub="copy"><svg class="icon" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg><span class="nw-m-lbl">Copy</span><span class="nw-m-hint">›</span></button>
      <button type="button" class="nw-menu-item" data-msub="plugins"><svg class="icon" viewBox="0 0 24 24"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4"/></svg><span class="nw-m-lbl">Plugins</span><span class="nw-m-hint">›</span></button>
    `;

    $$('[data-mact]', menu).forEach((b) => {
      b.onmouseenter = () => sub.classList.remove('open');
      b.onclick = () => {
        const a = b.dataset.mact;
        closeAll();
        if (a === 'remote') {
          if (typeof global.openSettingsModal === 'function') global.openSettingsModal('application');
        } else if (a === 'rename') {
          const cur = $('#appbarTitle')?.textContent || 'Conversation';
          const next = prompt('Rename conversation:', cur.replace(/^Nix Agent \/ /, ''));
          if (next && next.trim() && $('#appbarTitle')) { $('#appbarTitle').textContent = 'Nix Agent / ' + next.trim(); notify('Renamed'); }
        } else if (a === 'pin') {
          notify('Conversation pinned');
        } else if (a === 'archive') {
          notify('Conversation archived');
        }
      };
    });
    $$('[data-msub]', menu).forEach((b) => {
      b.onmouseenter = () => openSub(b.dataset.msub, b);
      b.onclick = (e) => { e.stopPropagation(); openSub(b.dataset.msub, b); };
    });

    btn.onclick = (e) => {
      e.stopPropagation();
      $('#nwOverviewFloat')?.classList.remove('open');
      const willOpen = !menu.classList.contains('open');
      closeAll();
      if (willOpen) {
        const r = btn.getBoundingClientRect();
        menu.style.top = r.bottom + 6 + 'px';
        menu.style.right = Math.max(12, window.innerWidth - r.right) + 'px';
        menu.classList.add('open');
      }
    };
    document.addEventListener('click', (e) => {
      if (!menu.contains(e.target) && !sub.contains(e.target) && !btn.contains(e.target)) closeAll();
    });
  }

  function ensureOverviewFloatCard() {
    const btn = $('#overviewCardToggle');
    if (!btn || $('#nwOverviewFloat')) return;

    const card = document.createElement('div');
    card.id = 'nwOverviewFloat';
    document.body.appendChild(card);

    const renderCard = async () => {
      let subCnt = 0, bgCnt = 0;
      try {
        const [ag, bg] = await Promise.all([
          API.get('/api/agents/registry').catch(() => ({ agents: [], runs: [] })),
          API.get('/api/bg_tasks').catch(() => ({ tasks: [] })),
        ]);
        subCnt = (ag.runs || ag.agents || []).length;
        bgCnt = (bg.tasks || []).length;
      } catch {}

      card.innerHTML = `
        <div class="nw-ov-head"><span>Overview</span><span style="opacity:.6">⋮</span></div>
        <button type="button" class="nw-ov-row" data-ov="review"><svg class="icon" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M9 15h6M12 12v6"/></svg><span>Review</span></button>
        <button type="button" class="nw-ov-row" data-ov="files"><svg class="icon" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg><span>Files</span></button>
        <button type="button" class="nw-ov-row" data-ov="terminal"><svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/></svg><span>Terminal</span></button>
        <button type="button" class="nw-ov-row" data-ov="plugins"><svg class="icon" viewBox="0 0 24 24"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4"/></svg><span style="flex:1">Plugins</span><span style="color:#6b7280">›</span></button>
        <div class="nw-ov-sec"><span>Subagents</span><span class="nw-ov-cnt">${subCnt}</span></div>
        <div class="nw-ov-sec"><span>Background Tasks</span><span class="nw-ov-cnt">${bgCnt}</span></div>
        <div class="nw-ov-sec"><span>Artifacts</span><span class="nw-ov-cnt">1</span></div>
        <div class="nw-ov-file" data-ov="plan"><span style="color:#60a5fa">&lt;/&gt;</span><span>Execution Plan</span></div>
        <div class="nw-ov-sec"><span>Modified Files</span><span class="nw-ov-cnt">3</span></div>
        <div class="nw-ov-file" data-ov="files"><span>index.html</span><span class="ov-p">New UI/index.html</span></div>
        <div class="nw-ov-file" data-ov="files"><span>app.js</span><span class="ov-p">New UI/app.js</span></div>
        <div class="nw-ov-file" data-ov="files"><span>components.js</span><span class="ov-p">New UI/components.js</span></div>
        <button type="button" class="nw-ov-more" data-ov="files">See all</button>
        <div class="nw-ov-sec"><span>Uploads</span><span class="nw-ov-cnt">0</span></div>
        <div class="nw-ov-more" style="opacity:.65;cursor:default">Drop files or paste images into composer</div>
      `;

      $$('[data-ov]', card).forEach((el) => {
        el.onclick = () => {
          const k = el.dataset.ov;
          card.classList.remove('open');
          btn.classList.remove('on');
          if (k === 'terminal') { global.show?.('terminal'); return; }
          if (k === 'plugins') { if (typeof global.openSettingsModal === 'function') global.openSettingsModal('mcp'); return; }
          const art = $('#art');
          if (art) art.classList.add('on');
          $(`#artTabs button[data-t="${k === 'plan' ? 'plan' : (k === 'review' ? 'review' : 'files')}"]`)?.click();
        };
      });
    };

    btn.onclick = (e) => {
      e.stopPropagation();
      $('#nwAppbarMenu')?.classList.remove('open');
      $('#nwAppbarSubMenu')?.classList.remove('open');
      const open = card.classList.toggle('open');
      btn.classList.toggle('on', open);
      if (open) {
        const r = btn.getBoundingClientRect();
        card.style.top = r.bottom + 6 + 'px';
        card.style.right = Math.max(12, window.innerWidth - r.right) + 'px';
        renderCard();
      }
    };
    document.addEventListener('click', (e) => {
      if (!card.contains(e.target) && !btn.contains(e.target)) {
        card.classList.remove('open');
        btn.classList.remove('on');
      }
    });
  }

  function syncTopBarWorkspaceTabs() {
    const stripTabs = $('#abArtTabs');
    const srcTabs = $('#artTabs');
    const newBtn = $('#abArtNewTab');
    if (!stripTabs || !srcTabs) return;

    const DOCK_KEYS = new Set(['swarm', 'browser', 'terminal', 'automation']);
    const TAB_LABELS = {
      overview: 'Overview',
      plan: 'Plan',
      files: 'Files',
      review: 'Review',
      memory: 'Memory',
      swarm: 'Swarm',
      browser: 'Browser',
      terminal: 'Terminal',
      automation: 'Automation',
    };

    let openTabs = ['overview'];
    try {
      const saved = JSON.parse(localStorage.getItem('nix.artOpenTabs') || '[]');
      if (Array.isArray(saved) && saved.length) {
        openTabs = saved.filter((k) => !!TAB_LABELS[k]);
      }
    } catch {}
    if (!openTabs.length) openTabs = ['overview'];

    const saveOpenTabs = () => {
      try {
        localStorage.setItem('nix.artOpenTabs', JSON.stringify(openTabs));
      } catch {}
    };

    const getActiveKey = () => {
      const onBtn = $('button.on', srcTabs);
      if (onBtn) return onBtn.dataset.dock || onBtn.dataset.t || 'overview';
      return localStorage.getItem('nix.dockActive') || 'overview';
    };

    const ensureTabOpen = (key) => {
      if (!key || !TAB_LABELS[key]) return;
      if (!openTabs.includes(key)) {
        openTabs.push(key);
        saveOpenTabs();
      }
    };

    const activateKey = (key) => {
      if (!key || !TAB_LABELS[key]) return;
      ensureTabOpen(key);
      const art = $('#art');
      if (art && !art.classList.contains('on')) {
        art.classList.add('on');
        global._artUserClosed = false;
      }
      if (DOCK_KEYS.has(key)) {
        if (typeof global.openDock === 'function') {
          global.openDock(key);
        } else {
          $(`#artTabs button[data-dock="${key}"]`)?.click();
        }
      } else {
        if (typeof global.activateDock === 'function') {
          global.activateDock(key);
        } else {
          $(`#artTabs button[data-t="${key}"]`)?.click();
        }
      }
    };

    const rebuild = () => {
      const activeKey = getActiveKey();
      ensureTabOpen(activeKey);

      // Include any dock tool tabs that were opened via app.js
      $$('button[data-dock]', srcTabs).forEach((b) => {
        if (b.style.display !== 'none' && b.dataset.dock && b.classList.contains('on')) {
          ensureTabOpen(b.dataset.dock);
        }
      });

      if (!openTabs.length) openTabs = ['overview'];
      const canCloseOverview = openTabs.length > 1;

      stripTabs.innerHTML = openTabs
        .map((key) => {
          const on = key === activeKey;
          const isDock = DOCK_KEYS.has(key);
          const lbl = TAB_LABELS[key] || key;
          const showX = key !== 'overview' || canCloseOverview;
          return `<button type="button" class="ab-art-tab${on ? ' on' : ''}" data-abkey="${esc(key)}" data-abt="${isDock ? '' : esc(key)}" data-abdock="${isDock ? esc(key) : ''}" title="${esc(lbl)}"><span>${esc(lbl)}</span>${showX ? '<span class="ab-tab-x" data-abx="1" title="Close tab">×</span>' : ''}</button>`;
        })
        .join('');
    };

    if (!stripTabs.__abDelegated) {
      stripTabs.__abDelegated = true;
      stripTabs.addEventListener('click', (ev) => {
        const tabBtn = ev.target.closest('.ab-art-tab');
        if (!tabBtn) return;
        ev.stopPropagation();
        const key = tabBtn.dataset.abkey || tabBtn.dataset.abdock || tabBtn.dataset.abt;
        if (!key) return;

        if (ev.target.closest('[data-abx]')) {
          const idx = openTabs.indexOf(key);
          if (idx !== -1) openTabs.splice(idx, 1);
          const wasActive = getActiveKey() === key;
          if (!openTabs.length) openTabs = ['overview'];
          saveOpenTabs();

          if (DOCK_KEYS.has(key)) {
            if (typeof global.closeDockTab === 'function') {
              global.closeDockTab(key);
            } else {
              $(`#artTabs button[data-dock="${key}"] .tab-x`)?.click();
            }
          }

          if (wasActive) {
            const nextKey = openTabs[Math.max(0, Math.min(idx, openTabs.length - 1))] || 'overview';
            activateKey(nextKey);
          }
          rebuild();
          return;
        }

        activateKey(key);
        rebuild();
      });
    }

    rebuild();
    if (!srcTabs.__abObserved) {
      srcTabs.__abObserved = true;
      const mo = new MutationObserver(rebuild);
      mo.observe(srcTabs, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style'] });
      global.addEventListener('nix:dock-change', rebuild);
    }
    if (newBtn && !newBtn.__abBound) {
      newBtn.__abBound = true;
      newBtn.onclick = (ev) => {
        ev.stopPropagation();
        ensureTabOpen('overview');
        activateKey('overview');
        rebuild();
        setTimeout(() => { $('#ovQuickSearch')?.focus(); }, 60);
      };
    }
  }

  function ensureThreeJsResponsiveness() {
    const mainEl = document.querySelector('.main');
    if (!mainEl || mainEl.__threeResizeBound || typeof ResizeObserver === 'undefined') return;
    mainEl.__threeResizeBound = true;
    let raf = 0;
    const ro = new ResizeObserver(() => {
      if (raf) cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        raf = 0;
        try { global.ambientScene && global.ambientScene.resize && global.ambientScene.resize(); } catch {}
        try { global.heroScene && global.heroScene.resize && global.heroScene.resize(); } catch {}
        try { global.orbScene && global.orbScene.resize && global.orbScene.resize(); } catch {}
        try { global.waveScene && global.waveScene.resize && global.waveScene.resize(); } catch {}
      });
    });
    ro.observe(mainEl);
  }

  /* -------------------------------------------------------------------------- */
  /* 4. Initialization & Public API                                             */
  /* -------------------------------------------------------------------------- */
  function init() {
    injectStyles();
    applyThemePreset();
    ensureChecklistMount();
    observeChatTimeline();
    ensureSettingsScaffold();
    ensureChatTasksSwitcher();
    ensureAppbarContextMenu();
    ensureOverviewFloatCard();
    syncTopBarWorkspaceTabs();
    ensureThreeJsResponsiveness();

    const custNav = $('#navCustomizations');
    if (custNav && !custNav.__nwBound) {
      custNav.__nwBound = true;
      custNav.onclick = () => {
        if (typeof global.openSettingsModal === 'function') global.openSettingsModal('custom');
        else { if (typeof global.show === 'function') global.show('settings'); openSettingsTab('custom'); }
      };
    }

    // Listen for custom plan/checklist events if dispatched by index.html or SSE handlers
    global.addEventListener('nix:checklist', (e) => {
      const d = (e && e.detail) || {};
      if (Array.isArray(d.steps)) setChecklist(d.steps, d.title);
    });
  }

  const NixWorkbenchUI = {
    version: '2.0.0',
    __initialized: true,
    init,
    setChecklist,
    clearChecklist,
    getChecklist: () => ({ ...checklistState, steps: [...checklistState.steps] }),
    createThoughtBlock,
    createActivityItem,
    createSummaryDiffCard,
    createActionBar,
    enhanceConversationTurn,
    openSettingsTab,
    refreshSettingsPanels,
    refreshAutomations: () => renderAutomationsPanel($('#nw-panel-automations')),
  };

  global.NixWorkbenchUI = NixWorkbenchUI;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})(window);


/* === Nix Agent 2: Apple-UI Circular Glowing Mode Orb & Wheel Picker === */
(function initNixAppleModeOrb() {
  if (window.__nixAppleOrbInit) return;
  window.__nixAppleOrbInit = true;

  if (!document.getElementById('nixAppleOrbStyles')) {
    const st = document.createElement('style');
    st.id = 'nixAppleOrbStyles';
    st.textContent = "\n/* === Nix Agent 2: Apple-UI Circular Glowing Mode Orb & Wheel-Scroll Picker === */\n.nix-apple-orb-host {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  gap: 8px;\n}\n.nix-apple-mode-orb {\n  width: 32px;\n  height: 32px;\n  border-radius: 999px;\n  border: 1px solid rgba(255, 255, 255, 0.24);\n  background: radial-gradient(circle at 30% 30%, rgba(56, 189, 248, 0.92), rgba(79, 70, 229, 0.88));\n  color: #fff;\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  cursor: pointer;\n  box-shadow: 0 0 14px rgba(56, 189, 248, 0.55), inset 0 1px 2px rgba(255, 255, 255, 0.45);\n  transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.25s ease, background 0.25s ease;\n  outline: none;\n  padding: 0;\n  animation: nixOrbPulse 3.2s ease-in-out infinite;\n}\n.nix-apple-mode-orb[data-active-mode=\"tasks\"] {\n  background: radial-gradient(circle at 30% 30%, rgba(52, 211, 153, 0.95), rgba(124, 58, 237, 0.9));\n  box-shadow: 0 0 16px rgba(52, 211, 153, 0.58), inset 0 1px 2px rgba(255, 255, 255, 0.45);\n}\n.nix-apple-mode-orb:hover {\n  transform: scale(1.1);\n}\n.nix-apple-mode-orb:active {\n  transform: scale(0.95);\n}\n@keyframes nixOrbPulse {\n  0%, 100% { filter: brightness(1); }\n  50% { filter: brightness(1.14); }\n}\n.nix-apple-wheel-pop {\n  position: absolute;\n  bottom: 42px;\n  left: 0;\n  width: 148px;\n  height: 118px;\n  border-radius: 22px;\n  background: rgba(22, 26, 36, 0.78);\n  backdrop-filter: blur(28px) saturate(190%);\n  -webkit-backdrop-filter: blur(28px) saturate(190%);\n  border: 1px solid rgba(255, 255, 255, 0.18);\n  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(255, 255, 255, 0.16);\n  display: none;\n  overflow: hidden;\n  z-index: 9999;\n  transform-origin: bottom left;\n  animation: nixApplePopIn 0.22s cubic-bezier(0.22, 1, 0.36, 1);\n}\n.nix-apple-wheel-pop.open {\n  display: block;\n}\n@keyframes nixApplePopIn {\n  from { opacity: 0; transform: translateY(8px) scale(0.92); }\n  to { opacity: 1; transform: translateY(0) scale(1); }\n}\n.nix-apple-wheel-lens {\n  position: absolute;\n  left: 10px;\n  right: 10px;\n  top: 50%;\n  height: 36px;\n  transform: translateY(-50%);\n  border-radius: 12px;\n  background: rgba(255, 255, 255, 0.11);\n  border: 1px solid rgba(255, 255, 255, 0.15);\n  pointer-events: none;\n  z-index: 1;\n}\n.nix-apple-wheel-track {\n  position: relative;\n  z-index: 2;\n  height: 100%;\n  overflow-y: auto;\n  scroll-snap-type: y mandatory;\n  scrollbar-width: none;\n  padding: 41px 0;\n  box-sizing: border-box;\n}\n.nix-apple-wheel-track::-webkit-scrollbar { display: none; }\n.nix-apple-wheel-item {\n  height: 36px;\n  display: flex;\n  align-items: center;\n  justify-content: center;\n  gap: 7px;\n  font-size: 13px;\n  font-weight: 500;\n  letter-spacing: -0.01em;\n  color: rgba(255, 255, 255, 0.5);\n  scroll-snap-align: center;\n  cursor: pointer;\n  user-select: none;\n  transition: color 0.18s ease, transform 0.18s ease;\n  background: transparent;\n  border: 0;\n  width: 100%;\n}\n.nix-apple-wheel-item.active {\n  color: #ffffff;\n  font-weight: 600;\n  transform: scale(1.05);\n}\n";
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


/* === NA2 Hide Task Side Boxes (Orchestrator Auto) === */
(function(){const s=document.createElement("style");s.id="na2HideTaskBoxes";s.textContent=".nw-task-opts-strip,.nw-task-opts-strip.on,.nw-task-opt-sel,.nw-task-agent-pill,.nw-task-active-badge{display:none!important;}";document.head.appendChild(s);localStorage.setItem("nix.taskEngine","auto");localStorage.setItem("nix.taskAutonomy","auto_safe");})();


/* === NA2 Deep Fix: Inline Video Player in Chat, Live Review Panel & Overview Issues/Memory === */
(function initNA2VideoMemoryAndOverview() {
  if (window.__na2DeepFixInit) return;
  window.__na2DeepFixInit = true;

  const css = `
    .na2-video-card {
      margin: 12px 0;
      padding: 12px;
      border-radius: 16px;
      background: rgba(18, 22, 32, 0.84);
      border: 1px solid rgba(46, 230, 166, 0.35);
      box-shadow: 0 12px 28px rgba(0,0,0,0.36);
      max-width: 460px;
    }
    .na2-video-card video {
      width: 100%;
      max-height: 440px;
      border-radius: 12px;
      background: #000;
      display: block;
    }
    .na2-video-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 8px;
      font-size: 12px;
      color: rgba(255,255,255,0.82);
    }
    .na2-pill-btn {
      padding: 5px 10px;
      border-radius: 999px;
      border: 1px solid rgba(46,230,166,0.4);
      background: rgba(46,230,166,0.14);
      color: #86efac;
      font-size: 11px;
      cursor: pointer;
      text-decoration: none;
    }
    .na2-ov-widget {
      margin: 10px;
      padding: 12px;
      border-radius: 14px;
      background: rgba(18, 22, 32, 0.78);
      border: 1px solid rgba(255,255,255,0.12);
      color: #e2e8f0;
      font-size: 12px;
    }
    .na2-ov-widget h4 {
      margin: 0 0 8px 0;
      font-size: 12px;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      color: #2EE6A6;
    }
    .na2-ov-row {
      display: flex;
      justify-content: space-between;
      padding: 4px 0;
      border-bottom: 1px solid rgba(255,255,255,0.06);
    }
    .na2-issue-item {
      padding: 6px 8px;
      margin-top: 6px;
      border-radius: 8px;
      background: rgba(239,68,68,0.14);
      border: 1px solid rgba(239,68,68,0.35);
      color: #fecaca;
      font-size: 11px;
    }
  `;
  const st = document.createElement('style');
  st.id = 'na2DeepFixStyles';
  st.textContent = css;
  document.head.appendChild(st);

  async function refreshReviewAndOverview() {
    try {
      const ov = await fetch('/api/overview/issues').then((r) => r.json());
      if (!ov || !ov.ok) return;

      // 1. Populate Review / Workspace panel with latest real rendered video + Media Memory switcher
      const artBody = document.querySelector('#artBody, .art-body, #art .body, #art');
      if (artBody && ov.recent_media && ov.recent_media.length > 0) {
        let host = document.getElementById('na2LiveReviewHost');
        if (!host) {
          host = document.createElement('div');
          host.id = 'na2LiveReviewHost';
          host.className = 'na2-ov-widget';
          artBody.prepend(host);
        }
        const latest = ov.recent_media[0];
        const thumbs = ov.recent_media.slice(0, 5).map((m, i) => `
          <button type="button" class="na2-pill-btn" data-na2-vid="${m.media_url}" data-na2-title="${(m.title||'Video').replace(/"/g,'')}">
            ${i === 0 ? '▶ ' : ''}${(m.title || 'Video').slice(0, 18)} (${m.resolution || 'MP4'})
          </button>
        `).join(' ');

        host.innerHTML = `
          <h4>Live Video Review & Media Memory (${ov.media_count} saved)</h4>
          <div class="na2-video-card" style="max-width:100%;margin:6px 0;">
            <video id="na2ReviewVideoEl" controls playsinline preload="metadata" src="${latest.media_url}"></video>
            <div class="na2-video-meta">
              <span id="na2ReviewVideoTitle">${latest.title || 'Rendered Video'} · ${latest.resolution || ''} · ${latest.duration_sec || 0}s</span>
              <a class="na2-pill-btn" href="${latest.media_url}" download>Download MP4</a>
            </div>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">${thumbs}</div>
        `;
        host.querySelectorAll('[data-na2-vid]').forEach((b) => {
          b.onclick = () => {
            const v = document.getElementById('na2ReviewVideoEl');
            const t = document.getElementById('na2ReviewVideoTitle');
            if (v) { v.src = b.dataset.na2Vid; v.play().catch(()=>{}); }
            if (t) t.textContent = b.dataset.na2Title;
          };
        });
      }

      // 2. Populate Overview Panel with OAuth, Quota, Memory counts & Live Issues
      const ovHostParent = document.querySelector('#overviewCard, #artOverview, #artBody, #art');
      if (ovHostParent) {
        let ovBox = document.getElementById('na2OverviewHealthBox');
        if (!ovBox) {
          ovBox = document.createElement('div');
          ovBox.id = 'na2OverviewHealthBox';
          ovBox.className = 'na2-ov-widget';
          ovHostParent.appendChild(ovBox);
        }
        const auth = ov.auth || {};
        const qPct = auth.quota ? auth.quota.overall_pct_left : 0;
        const issueHtml = (ov.issues && ov.issues.length)
          ? ov.issues.slice(0, 5).map((is) => `<div class="na2-issue-item"><b>[${is.component}]</b> ${is.message}</div>`).join('')
          : '<div style="color:#86efac;margin-top:6px;">No open errors — all engines healthy.</div>';

        ovBox.innerHTML = `
          <h4>Overview · OAuth, Quota, Memory & Issues</h4>
          <div class="na2-ov-row"><span>Google OAuth (${auth.google_account || 'n/a'})</span><b>${auth.google_oauth_connected ? 'Connected' : 'Offline'}</b></div>
          <div class="na2-ov-row"><span>Nous Portal OAuth</span><b>${auth.nous_portal && auth.nous_portal.authenticated ? 'Authenticated' : 'Offline'}</b></div>
          <div class="na2-ov-row"><span>Active Quota Remaining</span><b>${qPct}%</b></div>
          <div class="na2-ov-row"><span>Memory (Chats / Media)</span><b>${ov.chat_count} chats · ${ov.media_count} videos</b></div>
          ${issueHtml}
        `;
      }
    } catch (_) {}
  }

  // Upgrade any .mp4 links in chat into inline playable <video> cards
  function upgradeChatVideoLinks() {
    const chat = document.getElementById('chatInner');
    if (!chat) return;
    chat.querySelectorAll('a[href*=".mp4"], a[href*="/api/media/file"]').forEach((a) => {
      if (a.dataset.na2VideoUpgraded === '1') return;
      a.dataset.na2VideoUpgraded = '1';
      const url = a.getAttribute('href');
      const card = document.createElement('div');
      card.className = 'na2-video-card';
      card.innerHTML = `<video controls playsinline preload="metadata" src="${url}"></video><div class="na2-video-meta"><span>Rendered MP4 Video</span><a class="na2-pill-btn" href="${url}" download>Download MP4</a></div>`;
      a.insertAdjacentElement('afterend', card);
    });
  }

  setTimeout(refreshReviewAndOverview, 1200);
  setInterval(refreshReviewAndOverview, 12000);
  const obs = new MutationObserver(upgradeChatVideoLinks);
  obs.observe(document.documentElement, { childList: true, subtree: true });
})();

