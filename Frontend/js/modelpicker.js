/* Model picker: one row per model, a flyout for its thinking level, and usage. */
(() => {
  const { $, $$, esc, store, api, state, toast } = N;

  const SUFFIX = /\s*\((Low|Medium|High|XHigh|Extra High)\)\s*$/i;
  const LEVELS = { low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High' };
  const baseName = m => m.name.replace(/\s*\(Nix CLI\)\s*$/i, '').replace(SUFFIX, '');
  /* Antigravity lists one model id per thinking level, e.g. ...-xhigh */
  const idEffort = m => LEVELS[(/-(low|medium|high|xhigh)$/.exec(m.id) || [])[1]] || '';
  const effortMap = () => store.json('nix.efforts', {});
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

  /* Neutral vendor glyphs, deliberately not any vendor's logo. */
  const VENDORS = [
    [/claude/i, 'v-claude'], [/gemini/i, 'v-gemini'], [/gpt/i, 'v-gpt'], [/./, 'v-other']
  ];
  const vendor = name => `<span class="mp-vendor ${VENDORS.find(v => v[0].test(name))[1]}" aria-hidden="true"></span>`;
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
    store.set('nix.model', model.id);
    if (wanted) {
      state.effort = wanted;
      store.set('nix.effort', wanted);
      store.setJson('nix.efforts', { ...effortMap(), [row.name]: wanted });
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
      if (e.key === 'ArrowLeft' || e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeFly(); owner.focus(); }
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

  function meter(label, pct, reset) {
    const v = Math.max(0, Math.min(100, Math.round(pct)));
    return `<div class="mp-meter"><span>${label}</span><span>${v}% left${reset ? ' · resets in ' + esc(reset) : ''}</span><i><b style="width:${v}%"></b></i></div>`;
  }

  function usageFly(owner) {
    const el = openFly(owner, box => { box.innerHTML = '<div class="mp-head"><span>Usage</span></div><div class="mp-usage"><div class="mp-note">Loading…</div></div>'; });
    api.get('/api/usage').then(d => {
      if (!el.isConnected) return;
      /* the server lists some providers under several ids; show each label once */
      const list = [...new Map(Object.values(d.providers || {}).map(p => [p.label || p.id, p])).values()];
      $('.mp-usage', el).innerHTML = list.map(p => `<div class="mp-prov"><b>${esc(p.label || p.id)}</b>` +
        (typeof p.five_h_pct_left === 'number' ? meter('5 hour', p.five_h_pct_left, p.five_h_reset_in) : '') +
        (typeof p.weekly_pct_left === 'number' ? meter('Weekly', p.weekly_pct_left, p.weekly_reset_in) : '') +
        '</div>').join('') || '<div class="mp-note">No usage reported</div>';
      const over = el.getBoundingClientRect().bottom - (innerHeight - 8);
      if (over > 0) el.style.top = Math.max(8, parseFloat(el.style.top) - over) + 'px';
    }).catch(e => { if (el.isConnected) $('.mp-usage', el).innerHTML = `<div class="mp-note">${esc(e.message)}</div>`; });
  }

  function arrows(e, box) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const items = $$('.mp-row', box);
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
    } catch (e) { toast('Could not refresh models: ' + e.message); btn.classList.remove('spin'); }
  }

  function paint() {
    closeFly();
    const list = $('.mp-list', pop);
    list.replaceChildren();
    let last = null;
    rows().forEach(row => {
      const group = row.model.provider_group || row.model.provider || '';
      if (last !== null && group !== last) list.insertAdjacentHTML('beforeend', '<div class="mp-sep"></div>');
      last = group;
      const b = document.createElement('button');
      b.className = 'mp-row' + (row.selected ? ' on' : '');
      b.setAttribute('role', 'menuitem');
      const tag = badge(row), effort = effortFor(row), locked = row.model.usable === false;
      b.title = row.model.role || (locked ? 'Sign in or add a key to use' : '');
      const title = tag ? row.name.replace(/\s*\(free\)/i, '') : row.name;
      b.innerHTML = `${vendor(row.name)}<span class="mp-name">${esc(title)}</span>` +
        (effort ? `<span class="mp-effort">${esc(effort)}</span>` : '') +
        (tag ? `<span class="mp-badge">${tag}</span>` : '') +
        (locked ? '<span class="mp-badge">Sign in</span>' : '') +
        `<span class="mp-end">${row.selected ? N.icon('check') : row.efforts.length ? N.icon('chevRight') : ''}</span>`;
      if (row.efforts.length) b.setAttribute('aria-haspopup', 'menu');
      b.onclick = e => {
        /* the chevron (or the tick) opens the levels; the rest of the row picks the model */
        if (row.efforts.length && e.target.closest('.mp-end')) effortFly(b, row);
        else choose(row);
      };
      b.onpointerenter = () => row.efforts.length ? effortFly(b, row) : closeFly();
      b.onkeydown = e => {
        if (e.key === 'ArrowRight' && row.efforts.length) { e.preventDefault(); $('.mp-row', effortFly(b, row))?.focus(); }
      };
      list.appendChild(b);
    });
    if (!list.children.length) list.innerHTML = '<div class="mp-note">No models available</div>';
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
    pop.style.maxHeight = Math.max(220, a.top - 16) + 'px';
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
    ($('.mp-row.on', pop) || $('.mp-row', pop))?.focus({ preventScroll: true });
  }

  document.addEventListener('pointerdown', e => {
    if (pop && !pop.contains(e.target) && !fly?.el.contains(e.target) && !anchor().contains(e.target)) close();
  });
  addEventListener('resize', close);

  N.picker = { open, close, rows, effortFor, isOpen: () => !!pop };
  N.modelNames = { rows, variant, baseName, idEffort };
})();
