/* Full pages (Tasks, Desktop chats, Automations, Plugins), conversation search and the sign-in gate. */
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
    try { await ({ tasks, desktop, automations, plugins })[route](frag); }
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
  /* describe an automation to the agent instead of filling the form */
  function automateInChat() {
    N.chat.reset();
    const t = $('#input');
    t.value = 'Set up an automation: ';
    t.dispatchEvent(new Event('input'));
    t.focus();
  }
  async function automations(box) {
    const d = await api.get('/api/tasks/triggers');
    const list = d.triggers || [];
    const header = head('Automations', 'New');
    const actions = h('<span class="au-actions"></span>');
    actions.append(button('Create with Prompt', automateInChat), $('button', header));
    actions.lastElementChild.onclick = newAutomation;
    actions.lastElementChild.classList.remove('primary');
    header.appendChild(actions);
    box.appendChild(header);
    const hero = h('<div class="au-hero"><div><b>Set up or change an automation in chat</b><small>Describe what should run and when. The agent asks follow-up questions and sets the schedule. It runs while Orion is open.</small></div></div>');
    hero.appendChild(button('Set up in chat', automateInChat, 'primary'));
    box.appendChild(hero);
    if (!list.length) return box.appendChild(h('<div class="au-empty"><h3>No automations yet</h3><p>Run a prompt on a schedule, like a morning summary of yesterday\'s changes. Runs show up here.</p></div>'));
    box.appendChild(card(list.map(t => {
      const id = t.id || t.trigger_id;
      return row(t.display_name || t.title || id, `${t.schedule || ''} ${t.time_zone || ''} — ${t.goal || ''}`,
        button('Delete', () => N.confirmBox('Delete automation?', t.display_name || id, 'Delete', async () => {
          try { await api.del('/api/tasks/triggers/' + encodeURIComponent(id)); show('automations'); } catch (e) { toast(e.message); }
        }), 'danger'));
    })));
  }

  function newAutomation() {
    const m = N.modal(`<h3>New automation</h3>
      <label class="field">Name<input id="auName" autocomplete="off" placeholder="Daily codebase summary"></label>
      <label class="field">Prompt<textarea id="auGoal" rows="4" placeholder="Summarize recent changes and flag anything risky."></textarea></label>
      <div class="field" data-cron>Schedule</div>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Create</button></div>`);
    const cron = N.select([['0 * * * *', 'Hourly'], ['0 9 * * *', 'Daily at 09:00'], ['0 9 * * 1-5', 'Weekdays at 09:00'], ['0 9 * * 1', 'Mondays at 09:00']], '0 9 * * *', 'Schedule');
    $('[data-cron]', m.el).appendChild(cron);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      const display_name = $('#auName', m.el).value.trim(), goal = $('#auGoal', m.el).value.trim();
      if (!display_name || !goal) return toast('Name and prompt are required');
      try {
        await api.post('/api/tasks/triggers', { display_name, goal, schedule: cron.value, time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone });
        m.close(); show('automations');
      } catch (e) { toast(e.message); }
    };
  }

  /* ---------- plugins: marketplace and installed, as two-column cards ---------- */
  let pluginTab = store.get('orion.pluginTab', 'installed');
  let pluginKind = '';   // '' shows every kind
  const KINDS = [['plugins', 'Plugins'], ['skills', 'Skills'], ['mcp_servers', 'MCP Servers'], ['rules', 'Rules'], ['hooks', 'Hooks']];
  /* A lettered tile in a colour derived from the name: our own icons, not vendor artwork. */
  const tile = name => {
    const label = String(name).replace(/^[^a-z0-9]+/i, '');
    const hue = [...label].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7);
    return h(`<span class="tile" style="--hue:${hue}" aria-hidden="true">${esc((label[0] || '?').toUpperCase())}</span>`);
  };
  const useButton = item => {
    const b = h(`<button class="ibtn use" title="Use in chat" aria-label="Use ${esc(item.label)} in chat">${N.icon('at')}</button>`);
    b.onclick = () => N.composer.use(item);
    return b;
  };
  const pcard = (name, desc, control, pic, use) => {
    const c = h(`<div class="pcard"><div class="grow"><b>${esc(name)}</b><small title="${esc(desc)}">${esc(desc)}</small></div></div>`);
    c.prepend(pic || tile(name));
    if (use) c.appendChild(use);
    if (control) c.appendChild(control);
    return c;
  };
  const section = (title, sub, cards) => {
    const s = h(`<section class="psect"><h4>${esc(title)}</h4>${sub ? `<p>${esc(sub)}</p>` : ''}<div class="pgrid"></div></section>`);
    $('.pgrid', s).append(...cards);
    return s;
  };

  async function plugins(box) {
    const [d] = await Promise.all([api.get('/api/plugins'), N.mentions.load(true)]);
    let market = null;
    const header = h('<div class="page-head"><h2>Plugins</h2><div class="seg" role="radiogroup"></div></div>');
    const search = h('<label class="psearch"><i data-icon="search"></i><input type="search" placeholder="Search plugins..." aria-label="Search plugins"></label>');
    N.paintIcons(search);
    const list = h('<div></div>');
    const input = $('input', search);
    const has = (p, q) => `${p.name || p.id} ${p.description || ''}`.toLowerCase().includes(q);

    async function paint() {
      const q = input.value.trim().toLowerCase();
      $$('.seg button', header).forEach(b => b.setAttribute('aria-checked', b.dataset.k === pluginTab));
      const out = [];
      if (pluginTab === 'market') {
        if (!market) {
          list.replaceChildren(h('<div class="empty-note">Loading…</div>'));
          market = await api.get('/api/plugins/marketplace?limit=50').catch(e => ({ items: [], error: e.message }));
          if (pluginTab !== 'market') return;
        }
        const byCat = new Map();
        (market.items || []).filter(p => has(p, q)).forEach(p => {
          const k = p.category || 'More';
          if (!byCat.has(k)) byCat.set(k, []);
          byCat.get(k).push(p);
        });
        byCat.forEach((items, cat) => out.push(section(cat, '', items.map(p => pcard(p.name, p.description || '',
          p.installed ? h('<span class="padded">Added</span>') : button('Add', async () => {
            try { await api.post('/api/plugins/install', { id: p.id }); p.installed = true; paint(); toast(p.name + ' added'); }
            catch (e) { toast(e.message); }
          }, 'primary'))))));
        if (!out.length) out.push(h(`<div class="empty-note">${esc(market.error || 'Nothing matches')}</div>`));
      } else {
        const chips = h('<div class="pkinds" role="group" aria-label="Show"></div>');
        [['', 'All'], ...KINDS.filter(([key]) => (d[key] || []).length)].forEach(([key, label]) => {
          const chip = h(`<button aria-pressed="${pluginKind === key}">${label}</button>`);
          chip.onclick = () => { pluginKind = key; paint(); };
          chips.appendChild(chip);
        });
        out.push(chips);
        KINDS.filter(([key]) => !pluginKind || key === pluginKind).forEach(([key, label]) => {
          const items = (d[key] || []).filter(p => has(p, q));
          if (!items.length) return;
          out.push(section(`${label} · ${items.length}`, key === 'skills' ? 'The agent opens a skill when a task matches it.' : '',
            items.map(p => pcard((key === 'plugins' && (N.mentions.plugin(p.slug) || {}).name) || p.name || p.id, p.description || p.preview || p.command || p.path || '',
              typeof p.enabled === 'boolean' ? toggle(p.enabled, p.name || p.id, async v => {
                await api.post('/api/plugins/toggle', { id: p.id, kind: p.kind || key, enabled: v });
                p.enabled = v;
                N.mentions.load(true);
              }) : null,
              key === 'plugins' ? N.mentions.icon(N.mentions.plugin(p.slug) || p, true) : null,
              key === 'plugins' && N.mentions.plugin(p.slug) ? useButton({ kind: 'plugin', id: p.slug, label: N.mentions.plugin(p.slug).name })
                : key === 'skills' ? useButton({ kind: 'skill', id: p.id, label: p.name || p.id }) : null))));
        });
        if (out.length === 1) out.push(h('<div class="empty-note">Nothing matches</div>'));
      }
      list.replaceChildren(...out);
    }

    [['market', 'Marketplace'], ['installed', 'Installed']].forEach(([k, label]) => {
      const b = h(`<button role="radio" data-k="${k}">${label}</button>`);
      b.onclick = () => { pluginTab = k; store.set('orion.pluginTab', k); paint(); };
      $('.seg', header).appendChild(b);
    });
    input.oninput = paint;
    box.append(header, search, list);
    await paint();
  }

  /* ---------- theme ---------- */
  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    store.set('orion.theme', t);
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
    gateEl = h(`<div class="auth"><div><img src="assets/orion-logo-mark.svg" alt=""><h2>Sign in to Orion</h2>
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
      const w = window.open('/auth/google/start?popup=1&prompt=select_account', 'orion-auth', 'width=520,height=680');
      if (!w) { location.href = '/auth/google/start?popup=0&prompt=select_account'; return; }
      status.textContent = 'Waiting for sign-in to finish…';
      clearInterval(gatePoll);
      gatePoll = setInterval(finish, 2000);
    };
    const x = $('[data-x]', gateEl);
    if (x) x.onclick = () => { clearInterval(gatePoll); gateEl.remove(); gateEl = null; };
    addEventListener('message', e => { if (e.origin === location.origin && e.data?.type === 'orion:google-auth-complete') finish(); });
  }

  on('unauthorized', () => gate(false));

  N.pages = { show, search, gate, applyTheme };
})();
