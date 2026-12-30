/* Full pages (Automations, Plugins, Settings), conversation search and the sign-in gate. */
(() => {
  const { $, $$, esc, h, store, api, state, toast, on, emit } = N;

  const page = () => $('#page');
  const head = (title, action) => h(`<div class="page-head"><h2>${esc(title)}</h2>${action ? `<button class="btn primary">${N.icon('plus')}${esc(action)}</button>` : '<span></span>'}</div>`);
  const card = rows => { const c = h('<div class="list-card"></div>'); c.append(...rows); return c; };
  const row = (title, sub, ...controls) => {
    const r = h(`<div class="item-row"><div class="grow"><b>${esc(title)}</b>${sub ? `<small title="${esc(sub)}">${esc(sub)}</small>` : ''}</div></div>`);
    r.append(...controls);
    return r;
  };
  const button = (label, run, cls = '') => { const b = h(`<button class="btn ${cls}">${esc(label)}</button>`); b.onclick = run; return b; };
  const toggle = (checked, label, run) => {
    const s = h(`<button class="switch" role="switch" aria-checked="${!!checked}" aria-label="${esc(label)}"></button>`);
    s.onclick = async () => {
      const next = s.getAttribute('aria-checked') !== 'true';
      s.setAttribute('aria-checked', next);
      try { await run(next); } catch (e) { s.setAttribute('aria-checked', !next); toast(e.message); }
    };
    return s;
  };
  const empty = text => h(`<div class="item-row"><div class="grow"><small>${esc(text)}</small></div></div>`);

  let renderSeq = 0;
  async function show(route) {
    const seq = ++renderSeq;
    page().replaceChildren(h('<div class="empty-note">Loading…</div>'));
    const frag = document.createElement('div');
    try { await ({ tasks, desktop, automations, plugins, settings })[route](frag); }
    catch (e) { frag.appendChild(h(`<div class="error-box"><span>${esc(e.message)}</span></div>`)); }
    if (seq === renderSeq) page().replaceChildren(...frag.childNodes);
  }

  /* ---------- task board ---------- */
  const STATES = [['needs_approval', 'Needs approval'], ['running', 'Running'], ['queued', 'Queued'], ['held', 'Waiting for your OK'], ['failed', 'Failed'], ['stopped', 'Stopped'], ['done', 'Done']];
  let boardTimer = 0, boardSeen = '';
  async function tasks(box) {
    const d = await api.get('/api/board');
    const list = d.tasks || [];
    boardSeen = JSON.stringify(list);
    const header = head('Tasks', 'New task');
    $('button', header).onclick = () => newTask(false);
    const reel = button('New reel', () => newTask(true));
    header.append(reel, button('New swarm', newSwarm));
    box.appendChild(header);
    if (!list.length) box.appendChild(card([empty('No tasks yet. Each task runs as its own chat, one at a time.')]));
    STATES.forEach(([key, label]) => {
      const group = list.filter(t => t.status === key);
      if (!group.length) return;
      box.appendChild(h(`<div class="page-section">${esc(label)} · ${group.length}</div>`));
      box.appendChild(card(group.map(t => {
        const sub = [t.tokens ? `${t.tokens.toLocaleString()} tokens` : '', t.step, t.detail, (t.files || []).map(f => f.split(/[\\/]/).pop()).join(', ')].filter(Boolean).join(' · ');
        const buttons = [];
        if (t.conversation_id) buttons.push(button(key === 'needs_approval' ? 'Review' : 'Open', () => N.chat.open(t.conversation_id), key === 'needs_approval' ? 'primary' : ''));
        const before = list.find(x => x.id === t.after);
        if (key === 'held' && before?.status === 'done') buttons.push(button('Approve and start', async () => {
          try { await api.post('/api/board/' + encodeURIComponent(t.id) + '/release'); show('tasks'); }
          catch (e) { toast(e.message); }
        }, 'primary'));
        for (const file of t.files || []) {
          const found = /(template|final|compare|review)\.(mp4|png)$/i.exec(file);
          if (found) buttons.push(button('View ' + found[1], () => N.panel.show('file:' + file)));
        }
        if (key === 'done' && t.phase === 3) buttons.push(button('Send back', () => sendBack(t)));
        const active = ['running', 'needs_approval', 'queued', 'held'].includes(key);
        buttons.push(button(active ? 'Stop' : 'Remove', async () => {
          try {
            const url = '/api/board/' + encodeURIComponent(t.id);
            await (active ? api.post(url + '/stop') : api.del(url));
            show('tasks');
          } catch (e) { toast(e.message); }
        }, active ? 'danger' : ''));
        return row(t.title, sub, ...buttons);
      })));
    });
    /* refresh while the page is open and something can still change */
    clearTimeout(boardTimer);
    const watch = async () => {
      if (state.route !== 'tasks') return;
      const next = await api.get('/api/board').catch(() => null);
      if (next && JSON.stringify(next.tasks) !== boardSeen) return show('tasks');
      boardTimer = setTimeout(watch, 2000);
    };
    if (list.some(t => ['running', 'needs_approval', 'queued'].includes(t.status))) boardTimer = setTimeout(watch, 2000);
  }

  function sendBack(task) {
    const m = N.modal(`<h3>Send back</h3>
      <label class="field">What should change?<textarea id="sbNote" rows="4" placeholder="At 6s the headline is too small."></textarea></label>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Revise</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      try {
        const r = await api.post('/api/board/' + encodeURIComponent(task.id) + '/note', { note: $('#sbNote', m.el).value });
        if (!r.ok) return toast('Write a note first; the reel also needs a final.mp4.');
        m.close(); show('tasks');
      } catch (e) { toast(e.message); }
    };
  }

  function newSwarm() {
    const m = N.modal(`<h3>New swarm</h3>
      <p class="note">One agent per line, up to 6, three at a time. They read and report; they do not edit files. Each one uses model quota.</p>
      <label class="field">Parts<textarea id="swGoal" rows="6" placeholder="Research espresso trends\nResearch competitor reels\nList what our project already has"></textarea></label>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Start swarm</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      try { await api.post('/api/board/swarm', { message: $('#swGoal', m.el).value, model: state.model }); m.close(); show('tasks'); }
      catch (e) { toast(e.message); }
    };
  }

  function newTask(isReel) {
    const m = N.modal(`<h3>${isReel ? 'New reel' : 'New task'}</h3>
      <label class="field">${isReel ? 'Paste a script, or just describe the idea' : 'What should the agent do?'}<textarea id="tkGoal" rows="5" placeholder="${isReel ? 'A 15-second reel for a coffee roastery.' : 'Summarise the changes in this project.'}"></textarea></label>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Add task</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      const message = $('#tkGoal', m.el).value.trim();
      if (!message) return toast('Describe the task first');
      try {
        await api.post(isReel ? '/api/board/reel' : '/api/board', { message, model: state.model, perm_mode: state.permMode || 'default' });
        m.close(); show('tasks');
      } catch (e) { toast(e.message); }
    };
  }

  /* ---------- Antigravity desktop chats (read-only) ---------- */
  async function desktop(box) {
    const d = await api.get('/api/desktop/chats');
    box.appendChild(head('Desktop chats'));
    const list = d.chats || [];
    if (!list.length) return box.appendChild(card([empty(d.error || 'No Antigravity desktop chats on this computer.')]));
    box.appendChild(card(list.map(c => row(c.title, `${c.modified} · ${c.steps} steps`, button('Read', () => readDesktop(c))))));
  }

  async function readDesktop(c) {
    let d;
    try { d = await api.get('/api/desktop/chat?id=' + encodeURIComponent(c.id)); }
    catch (e) { return toast(e.message); }
    const body = d.messages.map(m => `<p><strong>${m.role === 'user' ? 'You' : 'Antigravity'}</strong></p>${N.md(m.text)}`).join('');
    const m = N.modal(`<h3>${esc(c.title)}</h3><div class="list prose">${body || '<p>This chat has no readable text.</p>'}</div>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Close</button><button class="btn primary" data-yes>Continue here</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = () => {
      m.close();
      N.chat.reset();
      const input = $('#input');
      input.value = `Continue my earlier Antigravity task "${c.title}". Its transcript is at ${d.path} — read it first, then carry on from where it stopped.`;
      input.dispatchEvent(new Event('input', { bubbles: true }));
    };
  }

  /* ---------- automations ---------- */
  async function automations(box) {
    const d = await api.get('/api/tasks/triggers');
    const list = d.triggers || [];
    const header = head('Automations', 'New automation');
    $('button', header).onclick = newAutomation;
    box.appendChild(header);
    box.appendChild(card(list.length ? list.map(t => {
      const id = t.id || t.trigger_id;
      return row(t.display_name || t.title || id, `${t.schedule || ''} ${t.time_zone || ''} — ${t.goal || ''}`,
        button('Delete', () => N.confirmBox('Delete automation?', t.display_name || id, 'Delete', async () => {
          try { await api.del('/api/tasks/triggers/' + encodeURIComponent(id)); show('automations'); } catch (e) { toast(e.message); }
        }), 'danger'));
    }) : [empty('No automations yet. Create one to run a prompt on a schedule.')]));
  }

  function newAutomation() {
    const m = N.modal(`<h3>New automation</h3>
      <label class="field">Name<input id="auName" autocomplete="off" placeholder="Daily codebase summary"></label>
      <label class="field">Prompt<textarea id="auGoal" rows="4" placeholder="Summarize recent changes and flag anything risky."></textarea></label>
      <label class="field">Schedule<select id="auCron"><option value="0 * * * *">Hourly</option><option value="0 9 * * *" selected>Daily at 09:00</option><option value="0 9 * * 1-5">Weekdays at 09:00</option><option value="0 9 * * 1">Mondays at 09:00</option></select></label>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Create</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      const display_name = $('#auName', m.el).value.trim(), goal = $('#auGoal', m.el).value.trim();
      if (!display_name || !goal) return toast('Name and prompt are required');
      try {
        await api.post('/api/tasks/triggers', { display_name, goal, schedule: $('#auCron', m.el).value, time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone });
        m.close(); show('automations');
      } catch (e) { toast(e.message); }
    };
  }

  /* ---------- plugins ---------- */
  let pluginTab = 'plugins';
  async function plugins(box) {
    const d = await api.get('/api/plugins');
    box.appendChild(head('Plugins'));
    const tabs = h('<div class="tabs"></div>');
    const names = { plugins: 'Plugins', skills: 'Skills', mcp_servers: 'MCP Servers', rules: 'Rules', hooks: 'Hooks' };
    const list = h('<div></div>');
    const filter = h('<input class="input" placeholder="Filter" aria-label="Filter" style="width:100%;margin-bottom:12px">');
    const paint = () => {
      const q = filter.value.toLowerCase();
      const items = (d[pluginTab] || []).filter(p => `${p.name || p.id} ${p.description || ''}`.toLowerCase().includes(q));
      list.replaceChildren(card(items.length ? items.map(p => row(p.name || p.id, p.description || p.preview || p.command || p.path || '',
        ...(typeof p.enabled === 'boolean' ? [toggle(p.enabled, p.name || p.id, async v => {
          await api.post('/api/plugins/toggle', { id: p.id, kind: p.kind || pluginTab, enabled: v });
          p.enabled = v;
        })] : []))) : [empty('Nothing here')]));
      $$('.btn', tabs).forEach(b => b.classList.toggle('primary', b.dataset.k === pluginTab));
    };
    Object.entries(names).forEach(([k, label]) => {
      const b = button(`${label} ${(d[k] || []).length}`, () => { pluginTab = k; paint(); });
      b.dataset.k = k;
      tabs.appendChild(b);
    });
    filter.oninput = paint;
    box.append(tabs, filter, list);
    paint();
  }

  /* ---------- settings ---------- */
  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    store.set('nix.theme', t);
  }

  async function settings(box) {
    const [s, auth, prov, mem, upd] = await Promise.allSettled([
      api.get('/api/settings'), api.get('/api/auth/status'), api.get('/api/providers'), api.get('/api/memories'), api.get('/api/update/state')
    ]).then(r => r.map(x => x.status === 'fulfilled' ? x.value : {}));
    box.appendChild(head('Settings'));
    const title = t => box.appendChild(h(`<div class="section-title">${esc(t)}</div>`));
    const save = patch => api.post('/api/settings', patch);

    title('General');
    const theme = document.documentElement.dataset.theme;
    box.appendChild(card([
      row('Theme', 'Dark or light appearance', button(theme === 'dark' ? 'Dark' : 'Light', () => { applyTheme(theme === 'dark' ? 'light' : 'dark'); show('settings'); })),
      row('Agent permissions', (state.permModes.find(p => p.id === state.permMode) || {}).description || '', (() => {
        const sel = h(`<select class="input" aria-label="Agent permissions">${state.permModes.map(p => `<option value="${esc(p.id)}"${p.id === state.permMode ? ' selected' : ''} style="background:var(--card)">${esc(p.label)}</option>`).join('')}</select>`);
        sel.onchange = async () => { await N.composer.setPermission(sel.value); show('settings'); };
        return sel;
      })()),
      row('Sandbox', 'Isolate commands the agent runs', toggle(s.sandbox_enabled, 'Sandbox', v => save({ sandbox_enabled: v }))),
      row('Starfield', 'Moving stars behind the chat (dark theme)', toggle(window.NixStarfield?.isEnabled() !== false, 'Starfield', v => window.NixStarfield?.setEnabled(v))),
      row('Seasonal touches','Snow and frost on the composer', toggle(store.get('nix.seasonalTouches.enabled', 'true') !== 'false', 'Seasonal touches', async v => {
        if (window.NixHolidayFrost?.setEnabled) window.NixHolidayFrost.setEnabled(v);
        else { store.set('nix.seasonalTouches.enabled', v); store.set('jetski.seasonalTouches.enabled', v); location.reload(); }
        save({ seasonal_touches: v });
      }))
    ]));

    title('Account');
    const user = auth.user || {};
    box.appendChild(card([row(user.name || 'Not signed in', user.email || '',
      auth.authenticated ? button('Sign out', () => N.confirmBox('Sign out?', 'You will need to sign in again to chat.', 'Sign out', async () => {
        try { await api.post('/api/auth/signout', { clear_cli_token: false }); location.reload(); } catch (e) { toast(e.message); }
      })) : button('Sign in', () => gate(true), 'primary'))]));

    title('Model providers');
    const providers = prov.providers || [];
    box.appendChild(card(providers.length ? providers.map(p => row(p.name, p.detail || '',
      button(p.connected ? 'Sign out' : 'Sign in', async () => {
        try {
          if (p.connected) await api.post('/api/providers/signout', { provider: p.id });
          else {
            const r = await api.post('/api/providers/signin', { provider: p.id });
            const link = r.url || r.auth_url || r.signin_url;
            if (link && /^https?:/i.test(link)) window.open(link, '_blank', 'noopener');
            toast(r.message || r.error || 'Follow the sign-in steps, then refresh');
          }
          await N.composer.loadModels(); show('settings');
        } catch (e) { toast(e.message); }
      }, p.connected ? '' : 'primary'))) : [empty('No providers reported')]));

    title('Memory');
    const memories = mem.memories || [];
    box.appendChild(card(memories.length ? memories.map(m => row(m.key, m.content, button('Delete', async () => {
      try { await api.del('/api/memories/' + m.id); show('settings'); } catch (e) { toast(e.message); }
    }, 'danger'))) : [empty('Nothing saved yet')]));

    title('About');
    box.appendChild(card([row('Nix Agent', upd.version || upd.current_version || window.__APP_CONFIG__?.appVersion || '',
      button('Check for updates', async () => {
        try { const r = await api.post('/api/update/check'); toast(r.message || (r.update_available ? 'An update is available' : 'Up to date')); }
        catch (e) { toast(e.message); }
      }))]));
  }

  /* ---------- search ---------- */
  function search() {
    const m = N.modal('<input class="input" placeholder="Search conversations" aria-label="Search conversations"><div class="list"></div>');
    const input = $('input', m.el), list = $('.list', m.el);
    let hl = 0, found = [];
    const choose = c => { m.close(); emit('open-conversation', c.id); };
    const paint = () => {
      const q = input.value.trim().toLowerCase();
      found = state.conversations.filter(c => (c.title || '').toLowerCase().includes(q)).slice(0, 50);
      hl = Math.max(0, Math.min(hl, found.length - 1));
      list.replaceChildren(...found.map((c, i) => {
        const b = h(`<button class="line" style="${i === hl ? 'background:var(--secondary)' : ''}"><span class="grow">${esc(c.title || 'New Conversation')}</span><span class="meta">${N.age(c.updated)}</span></button>`);
        b.onclick = () => choose(c);
        return b;
      }));
      if (!found.length) list.appendChild(h('<div class="empty-note">No matches</div>'));
      list.children[hl]?.scrollIntoView({ block: 'nearest' });
    };
    input.oninput = () => { hl = 0; paint(); };
    input.onkeydown = e => {
      if (e.key === 'ArrowDown') { hl++; paint(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { hl--; paint(); e.preventDefault(); }
      else if (e.key === 'Enter' && found[hl]) choose(found[hl]);
    };
    paint(); input.focus();
  }

  /* ---------- sign-in gate ---------- */
  let gateEl = null, gatePoll = 0;
  function gate(force) {
    if (gateEl) return;
    gateEl = h(`<div class="auth"><div><img src="assets/nix-logo-mark.svg" alt=""><h2>Sign in to Nix Agent</h2>
      <p class="note">Sign in with your Google account. Your session stays signed in across restarts.</p>
      <button class="btn primary">Sign in with Google</button>${force ? '<button class="btn" data-x>Cancel</button>' : ''}<p class="note" aria-live="polite"></p></div></div>`);
    document.body.appendChild(gateEl);
    const status = $$('.note', gateEl)[1];
    const finish = async () => {
      try {
        const s = await api.get('/api/auth/status');
        if (s.authenticated) location.reload();
      } catch { /* keep waiting */ }
    };
    $('.btn.primary', gateEl).onclick = () => {
      const w = window.open('/auth/google/start?popup=1&prompt=select_account', 'nix-auth', 'width=520,height=680');
      if (!w) { location.href = '/auth/google/start?popup=0&prompt=select_account'; return; }
      status.textContent = 'Waiting for sign-in to finish…';
      clearInterval(gatePoll);
      gatePoll = setInterval(finish, 2000);
    };
    const x = $('[data-x]', gateEl);
    if (x) x.onclick = () => { clearInterval(gatePoll); gateEl.remove(); gateEl = null; };
    addEventListener('message', e => { if (e.origin === location.origin && e.data?.type === 'nix:google-auth-complete') finish(); });
  }

  on('unauthorized', () => gate(false));

  N.pages = { show, search, gate, applyTheme };
})();
