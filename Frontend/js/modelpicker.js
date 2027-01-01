/* Model picker: one row per model, a flyout for its thinking level, and usage. */
(() => {
  const { $, $$, esc, store, api, state, toast } = N;

  const SUFFIX = /\s*\((Low|Medium|High|XHigh|Extra High)\)\s*$/i;
  const LEVELS = { low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High' };
  const baseName = m => m.name.replace(/\s*\(Orion CLI\)\s*$/i, '').replace(SUFFIX, '');
  /* Antigravity lists one model id per thinking level, e.g. ...-xhigh */
  const idEffort = m => LEVELS[(/-(low|medium|high|xhigh)$/.exec(m.id) || [])[1]] || '';
  const effortMap = () => store.json('orion.efforts', {});
  const realEfforts = m => (m.efforts || []).filter(e => e !== 'Default');
  const RANK = ['Low', 'Medium', 'High', 'Extra High'];

  /* The server lists some models once per thinking level; show each name once. */
  function rows() {
    const byKey = new Map();
    state.models.forEach(m => {
      const key = (m.provider || '') + '|' + baseName(m);
      if (!byKey.has(key)) byKey.set(key, []);
      byKey.get(key).push(m);
    });
    return [...byKey.values()].map(variants => {
      /* levels named by the ids win: the server attaches a generic list to every variant */
      const levels = variants.map(idEffort).filter(Boolean);
      return {
        name: baseName(variants[0]),
        variants,
        model: variants.find(v => v.id === state.model) || variants.find(v => /-high$/.test(v.id)) || variants[0],
        efforts: [...new Set(levels.length ? levels : variants.flatMap(realEfforts))].sort((a, b) => RANK.indexOf(a) - RANK.indexOf(b)),
        selected: variants.some(v => v.id === state.model)
      };
    });
  }
  const variant = (row, level) => row.variants.find(v => idEffort(v) === level) || row.model;

  function effortFor(row) {
    if (!row.efforts.length) return '';
    if (row.selected && idEffort(row.model)) return idEffort(row.model);
    const saved = row.selected ? state.effort : effortMap()[row.name];
    if (row.efforts.includes(saved)) return saved;
    return row.efforts.includes(state.effort) ? state.effort : row.efforts[row.efforts.length - 1];
  }

  /* Each model carries its maker's mark (assets/models/<slug>.svg). Until the file
     loads, or for a maker we have no mark for, a neutral dot stands in. */
  const MAKERS = [
    [/claude|anthropic/i, 'claude-color'], [/gemini|gemma/i, 'gemini-color'], [/solar|upstage/i, 'upstage-color'],
    [/qwen/i, 'qwen-color'], [/deepseek/i, 'deepseek-color'], [/llama|meta/i, 'meta-color'],
    [/mistral|mixtral|devstral/i, 'mistral-color'], [/nemotron|nvidia/i, 'nvidia-color'], [/gpt|openai/i, 'openai'],
    [/glm|z\.ai|zhipu/i, 'zhipu-color'], [/kimi|moonshot/i, 'moonshot'], [/minimax/i, 'minimax-color'],
    [/hermes|nous/i, 'nousresearch']
  ];
  const SHAPES = [[/claude/i, 'v-claude'], [/gemini/i, 'v-gemini'], [/gpt/i, 'v-gpt'], [/./, 'v-other']];
  function vendor(name, provider = '') {
    if (/^(orion |orchestrator)/i.test(name)) return '<span class="mp-vendor has" aria-hidden="true"><img src="/assets/orion-logo-mark.svg" alt=""></span>';
    const maker = MAKERS.find(x => x[0].test(name)) || MAKERS.find(x => x[0].test(provider));
    const mono = maker && !maker[1].endsWith('-color') ? ' class="mono"' : '';
    const img = maker ? `<img${mono} src="/assets/models/${maker[1]}.svg" alt="" onload="this.parentNode.className='mp-vendor has'" onerror="this.remove()">` : '';
    return `<span class="mp-vendor ${SHAPES.find(x => x[0].test(name))[1]}" aria-hidden="true">${img}</span>`;
  }
  function badge(row) {
    const m = row.model;
    if (/:free\b|\(free\)/i.test(m.id + ' ' + m.name)) return 'Free';
    if (/local/i.test(m.id)) return 'Local';
    return '';
  }

  function choose(row, effort) {
    const wanted = effort || effortFor(row);
    const model = variant(row, wanted);
    state.model = model.id;
    store.set('orion.model', model.id);
    if (wanted) {
      state.effort = wanted;
      store.set('orion.effort', wanted);
      store.setJson('orion.efforts', { ...effortMap(), [row.name]: wanted });
    }
    close();
    N.composer.paintPills();
    $('#input').focus();
  }

  /* ---------- popover ---------- */
  let pop = null, fly = null;
  const anchor = () => $('#modelBtn');

  function close() {
    closeFly();
    if (!pop) return;
    const el = pop;
    pop = null;
    anchor().setAttribute('aria-expanded', 'false');
    N.dismiss(el);
  }
  function closeFly() {
    if (!fly) return;
    fly.owner.classList.remove('open');
    fly.owner.setAttribute('aria-expanded', 'false');
    N.dismiss(fly.el);
    fly = null;
  }

  function openFly(owner, build) {
    if (fly && fly.owner === owner) return fly.el;
    closeFly();
    const el = document.createElement('div');
    el.className = 'mp mp-fly';
    el.setAttribute('role', 'menu');
    build(el);
    $('#menuRoot').appendChild(el);
    /* offset sizes ignore the entrance scale, unlike getBoundingClientRect */
    const o = owner.getBoundingClientRect(), p = pop.getBoundingClientRect(), f = { width: el.offsetWidth, height: el.offsetHeight };
    const right = p.right + 6 + f.width <= innerWidth - 8;
    el.style.left = Math.max(8, right ? p.right + 6 : p.left - f.width - 6) + 'px';
    el.style.top = Math.max(8, Math.min(o.top - 6, innerHeight - f.height - 8)) + 'px';
    el.style.transformOrigin = right ? 'left top' : 'right top';
    el.addEventListener('keydown', e => {
      if (e.key === 'ArrowLeft' || e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); const back = fly?.owner || owner; closeFly(); back.focus(); }
      else arrows(e, el);
    });
    owner.classList.add('open');
    owner.setAttribute('aria-expanded', 'true');
    fly = { el, owner };
    return el;
  }

  function effortFly(owner, row) {
    return openFly(owner, el => {
      el.insertAdjacentHTML('beforeend', '<div class="mp-head"><span>Thinking level</span></div>');
      const now = effortFor(row);
      row.efforts.forEach(e => {
        const b = document.createElement('button');
        b.className = 'mp-row';
        b.setAttribute('role', 'menuitemradio');
        b.setAttribute('aria-checked', String(row.selected && e === now));
        b.innerHTML = `<span class="mp-name">${esc(e)}</span><span class="mp-end">${row.selected && e === now ? N.icon('check') : ''}</span>`;
        b.onclick = () => choose(row, e);
        el.appendChild(b);
      });
    });
  }

  /* ---------- Orchestrator: a Lead that plans and checks, a Partner that does the parts ---------- */
  const ORCH = 'orion-orchestrator';
  const ROUTER = 'orion-router';
  const OWN = [ROUTER, 'orion-alpha', 'orion-coder', 'orion-blender', ORCH];   /* Orion's own section, in this order */
  /* both rows pick two models: saved under `key`, as lead and partner */
  const PAIRS = {
    [ORCH]: { key: 'orion.orchestra', label: 'Orchestrator models', from: k => orch[k], roles: [['lead', 'Lead', 'Plans and checks'], ['partner', 'Partner', 'Does the parts']] },
    [ROUTER]: { key: 'orion.router', label: 'Orion Router models', from: k => orch[k], roles: [['lead', 'Moderate', 'Simple, low-risk steps'], ['partner', 'Advanced', 'Hard or risky work']] }
  };
  /* what the server offers; false when it has no such route, null until it has answered */
  let orch = null;
  const savedDuo = (id = state.model) => { const d = store.json(PAIRS[id].key, {}); return { lead: String(d.lead || ''), partner: String(d.partner || '') }; };

  async function loadOrchestra() {
    const now = () => JSON.stringify([orch, savedDuo(ORCH), savedDuo(ROUTER)]), before = now();
    try {
      const res = await fetch('/api/orchestra/models', { credentials: 'same-origin' });
      if (res.status === 404 || res.status === 405) orch = false;
      const d = res.ok ? await res.json() : null;
      if (d && d.ok !== false && Array.isArray(d.lead) && Array.isArray(d.partner)) orch = { lead: d.lead, partner: d.partner };
    } catch { /* not reachable now: keep what is known */ }
    if (orch) {
      /* a model that is gone falls back to Automatic */
      Object.entries(PAIRS).forEach(([id, pair]) => {
        const duo = savedDuo(id), kept = { ...duo };
        pair.roles.forEach(([k]) => { if (!pair.from(k).some(m => m.id === duo[k])) kept[k] = ''; });
        if (kept.lead !== duo.lead || kept.partner !== duo.partner) store.setJson(pair.key, kept);
      });
    }
    if (now() === before) return;
    N.composer.paintPills();
    if (pop) paint(true);
  }
  /* the request's `orchestra` field, or undefined when it does not apply */
  const orchestra = () => PAIRS[state.model] && orch !== false ? savedDuo() : undefined;

  const mark = (m, name) => m && m.id ? vendor(name, m.group) : `<span class="mp-auto" aria-hidden="true">${N.icon('spark')}</span>`;
  const shortName = m => m && m.id ? baseName(m).replace(/\s*\(free\)/i, '') : 'Automatic';
  /* "Solar Mini + Gemini Neon" with both makers' marks; '' when the server has no such choice */
  function duoHtml(id = state.model) {
    if (!orch || !PAIRS[id]) return '';
    const duo = savedDuo(id), { roles, from } = PAIRS[id];
    return '<span class="mp-duo">' + roles.map(([k]) => {
      const m = from(k).find(x => x.id === duo[k]), name = shortName(m);
      return `${mark(m, name)}<span>${esc(name)}</span>`;
    }).join('<i>+</i>') + '</span>';
  }
  function duoText(id = state.model) {
    if (!orch || !PAIRS[id]) return '';
    const duo = savedDuo(id), { roles, from } = PAIRS[id];
    return roles.map(([k, label]) => `${label}: ${shortName(from(k).find(x => x.id === duo[k]))}`).join(', ');
  }

  function pickDuo(of, role, id) {
    store.setJson(PAIRS[of].key, { ...savedDuo(of), [role]: id });
    state.model = of;
    store.set('orion.model', of);
    N.composer.paintPills();
    paint(true);
  }

  function fillDuo(el) {
    const of = el.dataset.of, { roles, from } = PAIRS[of];
    const held = el.contains(document.activeElement) ? document.activeElement.dataset : null;
    const tops = $$('.mp-duo-list', el).map(x => x.scrollTop);
    const duo = savedDuo(of);
    el.replaceChildren();
    roles.forEach(([role, label, does], i) => {
      const box = document.createElement('div');
      box.className = 'mp-role';
      box.setAttribute('role', 'group');
      box.setAttribute('aria-label', `${label}: ${does}`);
      box.innerHTML = `<div class="mp-head"><span><b>${label}</b>${does}</span></div><div class="mp-duo-list"></div>`;
      const list = box.lastElementChild;
      let group = '';
      /* one heading per group, in the order the server first names them */
      const order = [...new Set(from(role).map(m => m.group || ''))];
      [...from(role)].sort((a, b) => !!a.id - !!b.id || order.indexOf(a.group || '') - order.indexOf(b.group || '')).forEach(m => {
        if (m.id && m.group && m.group !== group) list.insertAdjacentHTML('beforeend', `<div class="mp-duo-group">${esc(group = m.group)}</div>`);
        const on = m.id === duo[role], name = m.name || 'Automatic';
        const b = document.createElement('button');
        b.className = 'mp-row' + (on ? ' on' : '');
        b.setAttribute('role', 'menuitemradio');
        b.setAttribute('aria-checked', String(on));
        Object.assign(b.dataset, { role, id: m.id });
        b.title = name + (m.note ? ' · ' + m.note : '');
        b.innerHTML = `${mark(m, name)}<span class="mp-name">${esc(name)}</span>${m.note ? `<small>${esc(m.note)}</small>` : ''}<span class="mp-end">${on ? N.icon('check') : ''}</span>`;
        b.onclick = () => pickDuo(of, role, m.id);
        list.appendChild(b);
      });
      el.appendChild(box);
      if (tops.length) list.scrollTop = tops[i];
    });
    if (held) $$('.mp-row', el).find(b => b.dataset.role === held.role && b.dataset.id === held.id)?.focus({ preventScroll: true });
  }

  function orchFly(owner, row) {
    if (fly && fly.owner === owner) return fly.el;
    const el = openFly(owner, box => { box.classList.add('mp-orch'); box.dataset.of = row.model.id; box.setAttribute('aria-label', PAIRS[row.model.id].label); fillDuo(box); });
    fly.fill = fillDuo;
    /* no room on either side: rest on the right edge, so the row's name stays in view */
    const p = pop.getBoundingClientRect();
    if (el.offsetLeft < p.right && el.offsetLeft + el.offsetWidth > p.left) el.style.left = Math.max(8, innerWidth - el.offsetWidth - 8) + 'px';
    $$('.mp-duo-list', el).forEach(list => {
      const on = $('.on', list);
      if (on) list.scrollTop = on.offsetTop - list.offsetTop - (list.clientHeight - on.offsetHeight) / 2;
    });
    return el;
  }

  /* ---------- collapsible model sections; open until the user folds one ---------- */
  const openSections = () => store.json('orion.sections', {});
  function section(key, title, note, openByDefault) {
    const open = openSections()[key] ?? openByDefault;
    const el = document.createElement('div');
    el.className = 'mp-sec' + (open ? ' open' : '');
    el.innerHTML = `<button class="mp-sec-head" aria-expanded="${open}">${N.icon('chevRight')}<span>${esc(title)}</span><small>${esc(note)}</small></button><div class="mp-fold"><div></div></div>`;
    const head = el.firstElementChild, body = el.lastElementChild;
    body.inert = !open;
    head.onclick = () => {
      const now = el.classList.toggle('open');
      head.setAttribute('aria-expanded', String(now));
      body.inert = !now;
      store.setJson('orion.sections', { ...openSections(), [key]: now });
      if (!now) closeFly();
    };
    return { el, body: body.firstElementChild };
  }

  /* ---------- usage: a ring per limit, red and glowing at 30% left ---------- */
  const LOW = 30;
  const fmt = n => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M' : n >= 1e3 ? Math.round(n / 1e3) + 'k' : String(n || 0);
  function limit(label, pct, reset, used, cap) {
    const v = Math.max(0, Math.min(100, Math.round(pct)));
    const why = cap ? `${fmt(used)} of about ${fmt(cap)} used` : '';
    const tail = [why, reset ? 'resets in ' + reset : ''].filter(Boolean).join(' · ');
    return `<div class="mp-limit${v <= LOW ? ' low' : ''}" title="${esc(why ? why + ' (Orion estimate from its own token counts)' : '')}"><div><span>${label}</span><small>${esc(tail)}</small></div><b>${v}% left</b><i class="ring" style="--pct:${v}"></i></div>`;
  }
  /* the server lists some providers under several ids; show each label once */
  const providers = d => [...new Map(Object.values(d.providers || {}).map(p => [p.label || p.id, p])).values()];
  const lowest = p => Math.min(p.five_h_pct_left ?? 100, p.weekly_pct_left ?? 100);
  /* the model button warns only about the quota the selected model draws from */
  let usage = null;
  function bucket() {
    const m = state.models.find(x => x.id === state.model);
    if (!m) return '';
    if (/claude|gpt/i.test(m.id)) return 'claude_gpt';
    if (m.provider === 'gemini_desktop') return 'gemini_desktop';
    return /gemini/i.test(m.id) ? 'gemini' : 'other';
  }
  function markLow() {
    const btn = $('#modelBtn'), p = usage?.providers?.[bucket()], low = !!p && lowest(p) <= LOW;
    btn.classList.toggle('low', low);
    btn.title = (low ? `${p.label}: ${lowest(p)}% left (Orion estimate) · ` : '') + (btn.dataset.title || 'Select model (Ctrl+/)');
  }
  const watchLow = () => api.get('/api/usage').then(d => {
    usage = d;
    const b = pop && $('[data-usage]', pop);
    if (b) b.classList.toggle('low', providers(d).some(p => lowest(p) <= LOW));
    markLow();
  }).catch(() => {});

  function usageFly(owner) {
    const el = openFly(owner, box => {
      box.innerHTML = '<div class="mp-head"><span>Usage</span><button class="ibtn" data-usage-refresh title="Refresh usage" aria-label="Refresh usage">' + N.icon('refresh') + '</button></div><div class="mp-usage"><div class="mp-note">Loading…</div></div>';
    });
    const place = () => {
      const over = el.offsetTop + el.offsetHeight - (innerHeight - 8);
      if (over > 0) el.style.top = Math.max(8, parseFloat(el.style.top) - over) + 'px';
    };
    const load = () => Promise.all([
      api.get('/api/usage'),
      api.get('/api/saver?conversation=' + encodeURIComponent(state.cid || '')).catch(() => ({})),
      api.get('/api/usage/accounts').catch(() => ({ accounts: [], active: '' })),
    ]).then(([d, saver, acc]) => {
      if (!el.isConnected) return;
      const box = $('.mp-usage', el);
      box.replaceChildren();
      providers(d).forEach(p => {
        const low = lowest(p);
        const head = `<div class="mp-group-head"><b>${esc(p.label || p.id)}</b><button class="mp-mini" data-reset="${esc(p.id)}" title="Start this meter from zero now">Reset</button></div>`;
        box.insertAdjacentHTML('beforeend', `<div class="mp-group${low <= LOW ? ' low' : ''}">${head}` +
          (typeof p.weekly_pct_left === 'number' ? limit('Weekly limit', p.weekly_pct_left, p.weekly_reset_in, p.weekly_tokens, p.weekly_cap) : '') +
          (typeof p.five_h_pct_left === 'number' ? limit('5h limit', p.five_h_pct_left, p.five_h_reset_in, p.five_h_tokens, p.five_h_cap) : '') + '</div>');
      });
      if (acc.accounts && acc.accounts.length) {
        box.insertAdjacentHTML('beforeend', `<div class="mp-group"><div class="mp-group-head"><b>Gemini accounts</b></div>` +
          acc.accounts.map(e => `<button class="mp-row${e === acc.active ? ' on' : ''}" data-switch="${esc(e)}" role="menuitemradio" aria-checked="${e === acc.active}"><span class="mp-name">${esc(e)}</span><span class="mp-end">${e === acc.active ? N.icon('check') : ''}</span></button>`).join('') +
          `<div class="mp-note">Each account starts its own meter when you switch to it. Sign the Gemini app into the same account so its quota is the one used.</div></div>`);
      }
      box.insertAdjacentHTML('beforeend', `<div class="mp-note">${saver.saved_tokens ? `Token saver: ~${saver.saved_tokens.toLocaleString()} tokens kept out of this chat.<br>` : ''}Estimated by Orion from its own token counts, not your provider's meter.</div>`);
      place();
    }).catch(e => { if (el.isConnected) $('.mp-usage', el).innerHTML = `<div class="mp-note">${esc(e.message)}</div>`; });

    el.onclick = async e => {
      const t = e.target.closest('[data-reset],[data-switch],[data-usage-refresh]');
      if (!t) return;
      if (t.hasAttribute('data-usage-refresh')) return load();
      if (t.dataset.reset) {
        await api.post('/api/usage/reset', { bucket: t.dataset.reset }).catch(err => toast(err.message));
        toast('Meter reset');
      }
      if (t.dataset.switch) {
        const res = await api.post('/api/usage/accounts/switch', { email: t.dataset.switch }).catch(err => ({ ok: false, error: err.message }));
        toast(res.ok ? 'Active account: ' + t.dataset.switch : (res.error || 'Could not switch'));
      }
      load();
      watchLow();
    };
    load();
  }

  function arrows(e, box) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const items = $$('.mp-row, .mp-sec-head', box).filter(x => !x.closest('[inert]'));
    const i = items.indexOf(document.activeElement);
    const n = items.length;
    items[((i < 0 ? 0 : i + (e.key === 'ArrowDown' ? 1 : -1)) + n) % n]?.focus();
  }

  async function refresh(btn) {
    btn.classList.add('spin');
    try {
      const d = await api.post('/api/models/refresh');
      state.models = d.models || state.models;
      N.composer.paintPills();
      if (pop) paint();
      loadOrchestra();
    } catch (e) { toast('Could not refresh models: ' + e.message); btn.classList.remove('spin'); }
  }

  /* keep: redraw under an open Orchestrator flyout without closing it */
  function paint(keep) {
    const kept = keep && fly?.fill ? fly : null;
    if (!kept && !(keep && fly)) closeFly();
    const list = $('.mp-list', pop), top = list.scrollTop, held = keep && list.contains(document.activeElement) ? $$('button', list).indexOf(document.activeElement) : -1;
    list.replaceChildren();
    const family = row => OWN.includes(row.model.id) ? 'Orion' : /claude/i.test(row.name) ? 'Claude' : /^gemini-(cli|desktop)\//.test(row.model.id) ? 'Gemini app and CLI' : /gemini|gemma/i.test(row.name) ? 'Gemini' : /free|local/i.test(row.model.id + ' ' + row.model.name) ? 'Free and local' : 'Other';
    const groups = new Map(['Orion', 'Gemini', 'Claude', 'Gemini app and CLI', 'Free and local', 'Other'].map(k => [k, []]));
    rows().forEach(row => groups.get(family(row)).push(row));
    groups.forEach((members, title) => {
      if (!members.length) return;
      const own = title === 'Orion';
      if (own) members.sort((a, b) => OWN.indexOf(a.model.id) - OWN.indexOf(b.model.id));
      const sec = section('models:' + title, title, String(members.length), own || members.some(r => r.selected));
      list.appendChild(sec.el);
      members.forEach(row => {
      const b = document.createElement('button');
      b.className = 'mp-row' + (row.selected ? ' on' : '');
      b.setAttribute('role', 'menuitem');
      const duo = duoHtml(row.model.id);
      const levels = duo ? orchFly : row.efforts.length ? effortFly : null;
      const tag = badge(row), effort = duo ? '' : effortFor(row), locked = row.model.usable === false;
      b.title = row.model.role || (locked ? 'Sign in or add a key to use' : row.name);
      const title = tag ? row.name.replace(/\s*\(free\)/i, '') : row.name;
      if (duo) { b.classList.add('mp-orow'); b.title = duoText(row.model.id); }
      b.innerHTML = `${vendor(row.name, row.model.provider)}<span class="mp-name">${esc(title)}${duo}</span>` +
        (effort && row.selected ? `<span class="mp-effort">${esc(effort)}</span>` : '') +
        (tag ? `<span class="mp-badge">${tag}</span>` : '') +
        (/^orion-(alpha|coder|blender)$/.test(row.model.id) ? '<span class="mp-badge">Reads only</span>' : PAIRS[row.model.id] && !duo ? '<span class="mp-badge">New</span>' : '') +
        (locked ? '<span class="mp-badge">Sign in</span>' : '') +
        `<span class="mp-end">${row.selected ? N.icon('check') : levels ? N.icon('chevRight') : ''}</span>`;
      if (levels) b.setAttribute('aria-haspopup', 'menu');
      b.onclick = e => {
        /* the chevron (or the tick) opens the levels; the rest of the row picks the model */
        if (levels && e.target.closest('.mp-end')) levels(b, row);
        else choose(row);
      };
      b.onpointerenter = () => levels ? levels(b, row) : closeFly();
      b.onkeydown = e => {
        if (e.key === 'ArrowRight' && levels) { e.preventDefault(); $('.mp-row', levels(b, row))?.focus(); }
      };
      sec.body.appendChild(b);
      if (kept && duo && kept.el.dataset.of === row.model.id) { kept.owner = b; b.classList.add('open'); b.setAttribute('aria-expanded', 'true'); kept.fill(kept.el); }
      });
    });
    if (!list.children.length) list.innerHTML = '<div class="mp-note">No models available</div>';
    list.scrollTop = top;
    if (held >= 0) $$('button', list)[held]?.focus({ preventScroll: true });
  }

  function open() {
    if (pop) return close();
    N.closeMenu();
    pop = document.createElement('div');
    pop.className = 'mp';
    pop.setAttribute('role', 'menu');
    pop.setAttribute('aria-label', 'Select model');
    pop.innerHTML = `<div class="mp-head"><span>Model</span><button class="ibtn" data-refresh title="Refresh models" aria-label="Refresh models">${N.icon('refresh')}</button></div>
      <div class="mp-list"></div><div class="mp-sep"></div>
      <button class="mp-row" data-usage role="menuitem" aria-haspopup="menu">${N.icon('gauge')}<span class="mp-name">View Usage</span><span class="mp-end">${N.icon('chevRight')}</span></button>`;
    $('#menuRoot').appendChild(pop);
    paint();
    const a = anchor().getBoundingClientRect();
    pop.style.maxHeight = Math.min(340, Math.max(220, a.top - 16)) + 'px';
    const width = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(a.left - 4, innerWidth - width - 8)) + 'px';
    pop.style.bottom = (innerHeight - a.top + 8) + 'px';
    anchor().setAttribute('aria-expanded', 'true');

    const usage = $('[data-usage]', pop);
    usage.onclick = () => usageFly(usage);
    usage.onpointerenter = () => usageFly(usage);
    usage.onkeydown = e => { if (e.key === 'ArrowRight') { e.preventDefault(); usageFly(usage); } };
    const rf = $('[data-refresh]', pop);
    rf.onclick = () => refresh(rf);
    pop.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); anchor().focus(); }
      else if (e.key === 'Tab') close();
      else arrows(e, pop);
    });
    ($('.mp-row.on', pop) || $('.mp-sec-head', pop))?.focus({ preventScroll: true });
    watchLow();
    if (orch !== false) loadOrchestra();
  }

  document.addEventListener('pointerdown', e => {
    if (pop && !pop.contains(e.target) && !fly?.el.contains(e.target) && !anchor().contains(e.target)) close();
  });
  addEventListener('resize', close);

  N.on('run-ended', watchLow);
  setTimeout(watchLow, 1500);

  N.picker = { markLow, open, close, rows, effortFor, isOpen: () => !!pop, loadOrchestra, orchestra, duoHtml, duoText };
  N.modelNames = { rows, variant, baseName, idEffort, vendor };
})();
