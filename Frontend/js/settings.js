/* Settings window: grouped menu on the left, one section at a time on the right.
   Every control here changes something real; nothing is decorative. */
(() => {
  const { $, $$, esc, h, store, api, state, toast, emit } = N;

  /* ---------- small builders ---------- */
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
  const segmented = (options, value, run) => {
    const box = h('<div class="seg" role="radiogroup"></div>');
    options.forEach(([id, label]) => {
      const b = h(`<button role="radio" aria-checked="${id === value}">${esc(label)}</button>`);
      b.onclick = async () => {
        try { await run(id); $$('button', box).forEach(x => x.setAttribute('aria-checked', x === b)); }
        catch (e) { toast(e.message); }
      };
      box.appendChild(b);
    });
    return box;
  };
  const row = (title, sub, ...controls) => {
    const r = h(`<div class="item-row"><div class="grow"><b>${esc(title)}</b>${sub ? `<small title="${esc(sub)}">${esc(sub)}</small>` : ''}</div></div>`);
    r.append(...controls);
    return r;
  };
  const group = (box, title, rows) => {
    if (title) box.appendChild(h(`<h4 class="set-h">${esc(title)}</h4>`));
    const card = h('<div class="list-card"></div>');
    card.append(...(rows.length ? rows : [row('Nothing here yet')]));
    box.appendChild(card);
  };

  /* ---------- sections ---------- */
  async function general(box) {
    const about = await api.get('/api/update/state').catch(() => ({}));
    group(box, 'Input box', [
      row('Queued messages', 'What happens to a message you send while the agent is working.',
        segmented([['queue', 'Queue'], ['now', 'Send immediately']], store.get('orion.queueMode', 'queue'), v => store.set('orion.queueMode', v))),
      row('Send message', 'Which key sends. The other one starts a new line.',
        segmented([['enter', 'Enter'], ['mod', 'Ctrl+Enter']], store.get('orion.sendKey', 'enter'), v => store.set('orion.sendKey', v)))
    ]);
    group(box, 'Version', [row('Orion', String(about.version || about.current_version || window.__APP_CONFIG__?.appVersion || ''),
      button('Check for updates', async () => {
        try { const r = await api.post('/api/update/check'); toast(r.message || (r.update_available ? 'An update is available' : 'Up to date')); }
        catch (e) { toast(e.message); }
      }))]);
  }

  async function appearance(box) {
    group(box, 'Theme', [row('Colour mode', 'Dark or light appearance.',
      segmented([['dark', 'Dark'], ['light', 'Light']], document.documentElement.dataset.theme, v => N.pages.applyTheme(v)))]);
    group(box, 'Effects', [
      row('Starfield', 'Stars on the start screen (dark theme).', toggle(window.OrionStarfield?.isEnabled() !== false, 'Starfield', v => window.OrionStarfield?.setEnabled(v))),
      row('Seasonal touches', 'Snow and frost on the message box.', toggle(store.get('orion.seasonalTouches.enabled', 'true') !== 'false', 'Seasonal touches', async v => {
        if (window.OrionHolidayFrost?.setEnabled) window.OrionHolidayFrost.setEnabled(v);
        else { store.set('orion.seasonalTouches.enabled', v); store.set('jetski.seasonalTouches.enabled', v); location.reload(); }
        await api.post('/api/settings', { seasonal_touches: v });
      }))
    ]);
  }

  async function keyboard(box) {
    const send = store.get('orion.sendKey', 'enter') === 'mod' ? 'Ctrl+Enter' : 'Enter';
    group(box, '', [['New conversation', 'Ctrl+Shift+O'], ['Search conversations', 'Ctrl+K'], ['Select model', 'Ctrl+/'], ['Settings', 'Ctrl+,'],
      ['Toggle sidebar', 'Ctrl+B'], ['Toggle side panel', 'Ctrl+Alt+B'], ['Send message', send], ['Stop the agent / close a window', 'Esc']]
      .map(([what, keys]) => row(what, '', h(`<kbd>${esc(keys)}</kbd>`))));
  }

  async function notifications(box) {
    const supported = 'Notification' in window;
    group(box, '', [row('When a task finishes', supported ? 'Show a system notification if Orion is in the background.' : 'This window cannot show notifications.',
      toggle(supported && store.get('orion.notify', '0') === '1' && Notification.permission === 'granted', 'Notify when a task finishes', async v => {
        if (v && (!supported || await Notification.requestPermission() !== 'granted')) throw new Error('Notifications are blocked for this site');
        store.set('orion.notify', v ? '1' : '0');
      }))]);
  }

  /* Google sign-in that only calls Gemini models; the app's own login is separate. */
  async function geminiRow(reload) {
    const g = await api.get('/api/gemini-model/status').catch(() => ({}));
    const post = async (path, body) => { try { await api.post(path, body); await N.composer.loadModels(); reload(); } catch (e) { toast(e.message); } };
    const note = g.signed_in ? `Signed in · project ${g.project_id}`
      : g.source === 'api_key' ? (g.error ? `The saved Gemini API key does not work: ${g.error}` : 'Using a Gemini API key')
      : g.client_added ? 'Client added. Sign in with Google to list models.'
      : 'Add your own "Desktop app" OAuth client file from Google Cloud, then sign in.';
    const file = h('<input type="file" accept=".json,application/json" hidden>');
    file.onchange = async () => {
      try { await post('/api/gemini-model/client', { client: JSON.parse(await file.files[0].text()) }); }
      catch { toast('That file is not valid JSON'); }
    };
    const controls = [button(g.client_added ? 'Replace client file' : 'Add client file', () => file.click()), file];
    if (g.signed_in) controls.push(button('Sign out', () => post('/api/gemini-model/signout', {})));
    else if (g.client_added) controls.push(button('Sign in', async () => {
      const w = window.open('', '_blank');
      try {
        const { url } = await api.post('/api/gemini-model/signin', {});
        if (w) w.location = url; else location.href = url;
        toast('Finish signing in, then reopen Settings');
      } catch (e) { w?.close(); toast(e.message); }
    }, 'primary'));
    return row('Gemini API models', note, ...controls);
  }

  async function models(box, reload) {
    const prov = await api.get('/api/providers').catch(() => ({}));
    const list = N.picker.rows();
    group(box, 'Default', [row('Model', 'Used for new messages. Thinking level is chosen in the model menu.',
      N.select(list.map(r => [r.model.id, r.name]), list.find(r => r.selected)?.model.id, 'Default model',
        id => { state.model = id; store.set('orion.model', id); N.composer.paintPills(); })), row('Model list', `${list.length} models available`, button('Refresh', async () => {
      try { await api.post('/api/models/refresh'); await N.composer.loadModels(); reload(); } catch (e) { toast(e.message); }
    }))]);
    // the local runtime has no account to sign in to
    group(box, 'Providers', (prov.providers || []).map(p => row(p.name, p.detail || '', ...p.id === 'llamacpp' ? [] : [button(p.connected ? 'Sign out' : 'Sign in', async () => {
      try {
        if (p.connected) await api.post('/api/providers/signout', { provider: p.id });
        else {
          const r = await api.post('/api/providers/signin', { provider: p.id });
          const link = r.url || r.auth_url || r.signin_url;
          if (link && /^https?:/i.test(link)) window.open(link, '_blank', 'noopener');
          toast(r.message || r.error || 'Follow the sign-in steps, then refresh');
        }
        await N.composer.loadModels(); reload();
      } catch (e) { toast(e.message); }
    }, p.connected ? '' : 'primary')])));
    group(box, 'Gemini (separate sign-in)', [await geminiRow(reload)]);
  }

  async function usage(box) {
    const d = await api.get('/api/usage');
    /* the server lists some providers under several ids; show each label once */
    const list = [...new Map(Object.values(d.providers || {}).map(p => [p.label || p.id, p])).values()];
    const meter = (label, pct, reset) => typeof pct !== 'number' ? '' :
      `<div class="mp-meter"><span>${label}</span><span>${Math.round(pct)}% left${reset ? ' · resets in ' + esc(reset) : ''}</span><i><b style="width:${Math.max(0, Math.min(100, pct))}%"></b></i></div>`;
    group(box, '', list.map(p => h(`<div class="item-row"><div class="grow"><b>${esc(p.label || p.id)}</b>${p.source ? `<small>${esc(p.source)}</small>` : ''}${meter('5 hour', p.five_h_pct_left, p.five_h_reset_in)}${meter('Weekly', p.weekly_pct_left, p.weekly_reset_in)}</div></div>`)));
  }

  async function security(box, reload) {
    const res = await api.get('/api/security/status').catch(() => ({ ok: false }));
    const pol = res.policy || {};
    const chain = res.audit_chain || {};
    const events = res.recent_events || [];
    const savePol = async (patch) => {
      await api.post('/api/security/policy', patch);
      emit('security-changed');
      reload();
    };

    group(box, 'Emergency Kill Switch', [
      row(
        pol.lockdown ? 'LOCKDOWN ACTIVE' : 'Emergency Lockdown',
        pol.lockdown
          ? 'All mutating, shell, desktop, and internet tools are hard-blocked.'
          : 'Immediately kill running tasks and lock Orion into Offline Read-Only mode.',
        pol.lockdown
          ? button('Release Lockdown', async () => { await api.post('/api/security/unlock', {}); emit('security-changed'); toast('Lockdown released'); reload(); }, 'primary')
          : button('Lockdown Now', () => N.confirmBox(
              'Activate Emergency Lockdown?',
              'This immediately terminates active commands and blocks all edits, shell commands, desktop actions, and internet access.',
              'Lockdown',
              async () => { await api.post('/api/security/lockdown', { reason: 'owner_ui' }); emit('security-changed'); toast('Emergency Lockdown active'); reload(); }
            ), 'danger')
      ),
    ]);

    group(box, 'Internet & External Recall', [
      row(
        'Offline / Air-Gap Mode',
        'Hard-block all outbound internet fetches, searches, and browser tools.',
        toggle(!!pol.offline_mode, 'Offline / Air-Gap Mode', v => savePol({ offline_mode: v }))
      ),
      row(
        'Internet permission',
        'Controls whether the agent must ask before recalling data from the internet.',
        segmented(
          [['ask_always', 'Ask always'], ['allowlist_only', 'Allowlist'], ['offline', 'Offline']],
          pol.internet_permission_mode || 'ask_always',
          v => savePol({ internet_permission_mode: v })
        )
      ),
      row(
        'Outbound DLP secret scanner',
        'Block URLs and payloads containing API keys, tokens, or private keys.',
        toggle(pol.dlp_scan_outbound !== false, 'Outbound DLP', v => savePol({ dlp_scan_outbound: v }))
      ),
      row(
        'Prompt-injection quarantine',
        'Tag external web data as untrusted and require approval for actions afterward.',
        toggle(pol.ipi_quarantine !== false, 'IPI Quarantine', v => savePol({ ipi_quarantine: v }))
      ),
    ]);

    group(box, 'PC & Execution Containment', [
      row(
        'Local-only PC control',
        'Accept control exclusively from 127.0.0.1 (blocks LAN devices & DNS rebinding).',
        toggle(pol.local_only !== false, 'Local-only control', v => savePol({ local_only: v }))
      ),
      row(
        'Zero-credential subprocesses',
        'Strip API keys and OAuth tokens from child shell environments.',
        toggle(pol.zero_credential_subprocesses !== false, 'Zero-credential subprocesses', v => savePol({ zero_credential_subprocesses: v }))
      ),
      row(
        'Desktop mouse/keyboard control',
        pol.desktop_unlocked_remaining_s > 0
          ? `Temporarily unlocked (${pol.desktop_unlocked_remaining_s}s remaining).`
          : 'Locked by default so OS automation cannot act without permission.',
        button('Unlock 2m', async () => { await api.post('/api/security/desktop-unlock', { seconds: 120 }); toast('Desktop control unlocked for 2 minutes'); reload(); }),
        toggle(!!pol.desktop_control_enabled, 'Always allow desktop control', v => savePol({ desktop_control_enabled: v }))
      ),
    ]);

    const chainLabel = chain.tampered ? 'TAMPERED' : chain.forked ? `Entries intact, order forked (${chain.entries || 0} entries)` : `Verified (${chain.entries || 0} entries)`;
    const eventRows = [
      row('Audit log integrity (SHA-256 chain)', chainLabel),
      ...events.slice(0, 8).map(ev => row(
        `${ev.event || 'event'} · ${ev.decision || 'info'}`,
        `${ev.tool ? ev.tool + ' · ' : ''}${ev.rule_id || ''} · ${N.age(ev.ts)}`
      ))
    ];
    group(box, 'Recent Security Events', eventRows);
  }

  async function permissions(box, reload) {
    const s = await api.get('/api/settings').catch(() => ({}));
    group(box, 'Approvals', state.permModes.map(p => row(p.label, p.description || '', (() => {
      const b = h(`<button class="radio" role="radio" aria-checked="${p.id === state.permMode}" aria-label="${esc(p.label)}"></button>`);
      b.onclick = async () => { await N.composer.setPermission(p.id); reload(); };
      return b;
    })())));
    group(box, 'Isolation', [row('Sandbox', 'Isolate the commands the agent runs.', toggle(s.sandbox_enabled, 'Sandbox', v => api.post('/api/settings', { sandbox_enabled: v })))]);
  }

  async function memory(box, reload) {
    const d = await api.get('/api/memories');
    const list = d.memories || [];
    const yours = list.filter(m => String(m.key).startsWith('user/'));
    const rows = items => items.map(m => row(m.key.replace(/^user\//, ''), m.content, button('Delete', async () => {
      try { await api.del('/api/memories/' + m.id); reload(); } catch (e) { toast(e.message); }
    }, 'danger')));
    group(box, 'What the agent has learned about you', rows(yours));
    group(box, 'Project notes', rows(list.filter(m => !yours.includes(m))));
  }

  async function account(box) {
    const auth = await api.get('/api/auth/status').catch(() => ({}));
    const user = auth.user || {};
    group(box, '', [row(user.name || 'Not signed in', user.email || '',
      auth.authenticated ? button('Sign out', () => N.confirmBox('Sign out?', 'You will need to sign in again to chat.', 'Sign out', async () => {
        try { await api.post('/api/auth/signout', { clear_cli_token: false }); location.reload(); } catch (e) { toast(e.message); }
      })) : button('Sign in', () => N.pages.gate(true), 'primary'))]);
  }

  const SECTIONS = [
    ['Preferences', [
      ['general', 'General', 'gear', 'How you type, send and update.', general],
      ['appearance', 'Appearance', 'palette', 'Theme and visual effects.', appearance],
      ['keyboard', 'Keyboard Shortcuts', 'keyboard', 'Keys that work anywhere in Orion.', keyboard],
      ['notifications', 'Notifications', 'bell', 'When Orion should get your attention.', notifications]]],
    ['Agent', [
      ['models', 'Models', 'spark', 'The default model and who provides them.', models],
      ['local-models', 'Local Models', 'laptop', 'Models that run on this computer.', (box, reload) => N.localModels.render(box, reload)],
      ['usage', 'Usage', 'chart', 'Estimates from the tokens Orion has counted, against assumed limits. Your provider’s real quota may differ.', usage],
      ['permissions', 'Permissions', 'shield', 'What the agent may do without asking.', permissions],
      ['security', 'Security Center', 'shield', 'Zero-trust PC lock, internet gate, DLP, and kill switch.', security],
      ['memory', 'Memory', 'memory', 'What the agent remembers between chats.', memory],
      ['plugins', 'Plugins & Skills', 'plugins', '', null]]],
    ['System', [['account', 'Account', 'user', 'Who is signed in on this computer.', account]]]
  ];
  const ALL = SECTIONS.flatMap(([, items]) => items);

  let modalRef = null, seq = 0;
  function open(id) {
    if (modalRef?.el.isConnected && !modalRef.el.classList.contains('leaving')) return;
    N.closeMenu();
    modalRef = N.modal(`<aside class="set-nav"><input class="input" type="search" placeholder="Search settings" aria-label="Search settings"><div class="set-list"></div><div class="set-user"></div></aside>
      <section class="set-main"><button class="ibtn set-close" aria-label="Close settings"><i data-icon="close"></i></button><div class="set-page"></div></section>`);
    const el = modalRef.el;
    $('.modal', el).classList.add('settings'); $('.modal', el).setAttribute('aria-label', 'Settings');
    $('.set-close', el).onclick = modalRef.close;
    api.get('/api/auth/status').then(a => {
      const u = a.user || {};
      if (u.name) $('.set-user', el).innerHTML = `<b>${esc(u.name.slice(0, 1).toUpperCase())}</b><span>${esc(u.name)}<small>${esc(u.email || '')}</small></span>`;
    }).catch(() => {});

    const nav = $('.set-list', el);
    SECTIONS.forEach(([title, items]) => {
      nav.appendChild(h(`<div class="set-group">${esc(title)}</div>`));
      items.forEach(([key, label, icon, about]) => {
        const b = h(`<button class="row" data-key="${key}" data-find="${esc((label + ' ' + about).toLowerCase())}">${N.icon(icon)}<span>${esc(label)}</span></button>`);
        b.onclick = () => key === 'plugins' ? (modalRef.close(), emit('route', 'plugins')) : show(key);
        nav.appendChild(b);
      });
    });
    const search = $('.set-nav input', el);
    search.oninput = () => {
      const q = search.value.trim().toLowerCase();
      $$('.row', nav).forEach(b => (b.hidden = !b.dataset.find.includes(q)));
      $$('.set-group', nav).forEach(g => {
        let n = g.nextElementSibling, any = false;
        while (n && !n.classList.contains('set-group')) { any = any || !n.hidden; n = n.nextElementSibling; }
        g.hidden = !any;
      });
    };
    show(id || store.get('orion.settingsPage', 'general'));
    search.focus();
  }

  async function show(key) {
    const item = ALL.find(i => i[0] === key && i[4]) || ALL[0];
    const mine = ++seq, el = modalRef.el, page = $('.set-page', el);
    store.set('orion.settingsPage', item[0]);
    $$('.set-list .row', el).forEach(b => {
      const on = b.dataset.key === item[0];
      b.classList.toggle('on', on);
      on ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
      if (on) b.scrollIntoView({ block: 'nearest', inline: 'center' });
    });
    const box = h('<div></div>');
    box.append(h(`<h3>${esc(item[1])}</h3>`), h(`<p class="set-about">${esc(item[3])}</p>`));
    try { await item[4](box, () => show(item[0])); }
    catch (e) { box.appendChild(h(`<div class="error-box"><span>${esc(e.message)}</span></div>`)); }
    if (mine === seq) { page.replaceChildren(box); N.paintIcons(page); }
  }

  /* ---------- notify when a background run ends ---------- */
  N.on('run-ended', () => {
    if (document.hidden && store.get('orion.notify', '0') === '1' && window.Notification?.permission === 'granted') {
      new Notification('Orion', { body: 'The task has finished.' });
    }
  });

  N.settings = { open };
})();
