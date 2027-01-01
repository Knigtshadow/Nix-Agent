/* Shared state, backend client and UI primitives. */
(() => {
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const h = html => { const t = document.createElement('template'); t.innerHTML = html.trim(); const el = t.content.firstElementChild; N.paintIcons(el.parentNode); return el; };

  /* localStorage that never throws (private mode, quota, corrupt JSON). */
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* unavailable */ } },
    json(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    setJson(k, v) { this.set(k, JSON.stringify(v)); }
  };

  /* files are read from the folder of the project in view */
  const inProject = url => {
    const name = N.sidebar?.active() || '';
    return name && /^\/api\/(files?|files\/modified|tree|media\/file|studio\/(video|image|omni|storyboard))(\?|$)/.test(url) ? url + (url.includes('?') ? '&' : '?') + 'project=' + encodeURIComponent(name) : url;
  };

  async function request(method, url, body) {
    if (method === 'GET') url = inProject(url);
    let res;
    try {
      res = await fetch(url, {
        method, credentials: 'same-origin',
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body)
      });
    } catch { N.emit('link-lost'); throw new Error('Orion is not responding'); }
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text.slice(0, 200) }; }
    if (!res.ok) {
      if (res.status === 401) N.emit('unauthorized');
      throw new Error(data.error || data.message || `HTTP ${res.status}`);
    }
    return data;
  }
  const api = {
    get: u => request('GET', u),
    post: (u, b) => request('POST', u, b || {}),
    del: u => request('DELETE', u)
  };

  const bus = new EventTarget();
  const emit = (name, detail) => bus.dispatchEvent(new CustomEvent(name, { detail }));
  const on = (name, fn) => bus.addEventListener(name, e => fn(e.detail));

  const state = {
    cid: null, route: 'chat',
    conversations: [], serverProjects: [],
    project: store.get('orion.project', ''),
    models: [], model: store.get('orion.model', ''),
    effort: store.get('orion.effort', 'High'),
    engine: store.get('orion.engine', 'auto'),
    permMode: 'default', permModes: [],
    artifacts: [], attachments: [],
    run: null
  };

  let toastTimer;
  function toast(msg) {
    const t = $('#toast');
    t.textContent = String(msg);
    t.classList.add('on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.remove('on'), 3200);
  }

  /* One floating menu at a time, anchored to a button. items: {label, hint, checked, icon, disabled, run} | 'sep' | {head} */
  let openMenu = null;
  /* Remove a floating element after its exit animation; instant when motion is off. */
  function dismiss(el) {
    el.classList.add('leaving');
    el.inert = true;
    holdPage();
    const done = () => el.remove();
    Promise.allSettled(el.getAnimations().map(a => a.finished)).then(done);
    setTimeout(done, 300);
  }
  function closeMenu() {
    if (!openMenu) return;
    const { el, anchor } = openMenu;
    openMenu = null;
    if (anchor.getAttribute('aria-expanded') === 'true' && el.getAttribute('role') === 'menu') anchor.setAttribute('aria-expanded', 'false');
    /* whoever was using the menu by keyboard goes back to the button it came from */
    if (el.contains(document.activeElement)) anchor.focus({ preventScroll: true });
    dismiss(el);
  }
  const menuItems = el => $$('.item', el).filter(b => !b.disabled && !b.hidden);
  function menuKeys(e) {
    const el = e.currentTarget, items = menuItems(el), i = items.indexOf(document.activeElement);
    const typing = e.target.tagName === 'INPUT';
    const to = { ArrowDown: i + 1, ArrowUp: i < 0 ? items.length - 1 : i - 1, ...(typing ? {} : { Home: 0, End: items.length - 1 }) }[e.key];
    if (to !== undefined && items.length) { e.preventDefault(); items[(to + items.length) % items.length].focus(); }
    else if (e.key === 'Escape' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); closeMenu(); }
  }
  /* opened with the mouse, a menu leaves the focus alone; the down arrow still steps into it */
  document.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' && openMenu && openMenu.el.getAttribute('role') === 'menu' && document.activeElement === openMenu.anchor) { e.preventDefault(); menuItems(openMenu.el)[0]?.focus(); }
  });
  function menu(anchor, items, opts = {}) {
    const again = openMenu && openMenu.anchor === anchor && !opts.replace;
    const byKeys = anchor.matches(':focus-visible') || !!openMenu?.el.contains(document.activeElement);
    closeMenu();
    if (again || !items.length) return null;
    const el = document.createElement('div');
    el.className = 'menu';
    el.setAttribute('role', 'menu');
    items.forEach(it => {
      if (it === 'sep') { el.insertAdjacentHTML('beforeend', '<div class="sepline"></div>'); return; }
      if (it.head) { el.insertAdjacentHTML('beforeend', `<div class="head">${esc(it.head)}</div>`); return; }
      const b = document.createElement('button');
      b.className = 'item';
      b.setAttribute('role', 'menuitem');
      b.disabled = !!it.disabled;
      b.innerHTML = (it.checked !== undefined ? `<span class="tick">${it.checked ? '✓' : ''}</span>` : '') +
        (it.icon ? N.icon(it.icon) : '') +
        `<span class="grow">${esc(it.label)}${it.hint ? `<small>${esc(it.hint)}</small>` : ''}</span>` +
        (it.more ? N.icon('chevRight') : '');
      if (it.iconEl) b.prepend(it.iconEl());
      b.onmousedown = e => e.preventDefault();
      b.onclick = e => { e.stopPropagation(); if (!it.more) closeMenu(); it.run && it.run(); };
      el.appendChild(b);
    });
    $('#menuRoot').appendChild(el);
    const a = anchor.getBoundingClientRect(), m = { width: el.offsetWidth, height: el.offsetHeight };
    const up = a.bottom + m.height + 8 > innerHeight && a.top > m.height;
    el.style.left = Math.max(8, Math.min(a.left, innerWidth - m.width - 8)) + 'px';
    el.style.top = Math.max(8, up ? a.top - m.height - 6 : a.bottom + 6) + 'px';
    el.style.transformOrigin = up ? 'left bottom' : 'left top';
    openMenu = { el, anchor };
    el.addEventListener('keydown', menuKeys);
    anchor.setAttribute('aria-haspopup', 'menu');
    anchor.setAttribute('aria-expanded', 'true');
    if (byKeys) menuItems(el)[0]?.focus({ preventScroll: true });
    return el;
  }
  /* A drop-down drawn like every other menu; the browser's own list ignores the theme. */
  function select(options, value, label, run) {
    const b = h('<button class="input pick" type="button" aria-haspopup="menu"><span></span></button>');
    b.insertAdjacentHTML('beforeend', N.icon('chevDown'));
    const set = v => {
      b.value = v;
      b.firstChild.textContent = (options.find(o => o[0] === v) || ['', ''])[1];
      b.setAttribute('aria-label', `${label}: ${b.firstChild.textContent}`);
    };
    set(value);
    b.onclick = () => {
      const el = menu(b, options.map(([id, text]) => ({ label: text, checked: id === b.value, run: () => { set(id); run && run(id); } })));
      if (!el) return;
      el.classList.add('picklist');
      el.style.minWidth = b.offsetWidth + 'px';
      const items = $$('.item', el);
      items[Math.max(0, options.findIndex(o => o[0] === b.value))]?.focus();
    };
    return b;
  }
  /* Every plain <select> opens this menu instead of the browser's white list. The select stays the source of truth. */
  function openSelect(el) {
    const m = menu(el, [...el.options].map(o => ({ label: o.textContent, checked: o.selected, disabled: o.disabled, run: () => {
      if (o.selected) return;
      el.value = o.value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    } })));
    if (!m) return;
    m.classList.add('picklist');
    m.style.minWidth = el.offsetWidth + 'px';
    const items = $$('.item', m);
    items[Math.max(0, el.selectedIndex)]?.focus();
  }
  const ownSelect = e => { const el = e.target.closest?.('select'); return el && !el.multiple && !el.disabled && el.size <= 1 ? el : null; };
  document.addEventListener('mousedown', e => {
    const el = ownSelect(e);
    if (!el || e.button) return;
    e.preventDefault(); el.focus({ preventScroll: true }); openSelect(el);
  }, true);
  document.addEventListener('keydown', e => {
    const el = ownSelect(e);
    if (el && [' ', 'Enter', 'ArrowDown', 'ArrowUp'].includes(e.key)) { e.preventDefault(); e.stopPropagation(); openSelect(el); }
  }, true);
  /* Show a ready-made list as the menu, as wide as its anchor and resting on top of it. */
  function menuAbove(anchor, el) {
    const again = openMenu && openMenu.anchor === anchor && openMenu.el.className.startsWith(el.className);
    if (again) { openMenu.el.replaceChildren(...el.childNodes); el = openMenu.el; el.scrollTop = 0; }
    else { closeMenu(); $('#menuRoot').appendChild(el); openMenu = { el, anchor }; }
    const a = anchor.getBoundingClientRect();
    Object.assign(el.style, { left: a.left - 6 + 'px', width: a.width + 12 + 'px', maxHeight: Math.max(120, Math.min(300, a.top - 24)) + 'px', bottom: innerHeight - a.top + 14 + 'px' });
    return el;
  }
  document.addEventListener('pointerdown', e => {
    if (openMenu && !openMenu.el.contains(e.target) && !openMenu.anchor.contains(e.target)) closeMenu();
  });
  addEventListener('resize', closeMenu);

  /* While a window is open the page behind it cannot be clicked, tabbed to or read out; afterwards the focus goes back. */
  let cameFrom = null;
  function holdPage() {
    const open = !!$('#modalRoot .scrim:not(.leaving)');
    $('#app').inert = open;
    if (open || !cameFrom) return;
    const back = cameFrom, now = document.activeElement;
    cameFrom = null;
    if (back.isConnected && (!now || now === document.body || now.closest('.leaving'))) back.focus({ preventScroll: true });
  }
  new MutationObserver(holdPage).observe($('#modalRoot'), { childList: true });

  function modal(html) {
    const from = document.activeElement;
    if (!cameFrom && from && from !== document.body && !from.closest('#modalRoot')) cameFrom = from;
    const scrim = h(`<div class="scrim"><div class="modal" role="dialog" aria-modal="true">${html}</div></div>`);
    const close = () => dismiss(scrim);
    scrim.addEventListener('pointerdown', e => { if (e.target === scrim) close(); });
    const name = $('h3', scrim)?.textContent || $('input', scrim)?.getAttribute('aria-label');
    if (name) $('.modal', scrim).setAttribute('aria-label', name);
    $('#modalRoot').replaceChildren(scrim);
    const f = $('input,textarea,button', scrim);
    if (f) f.focus();
    return { el: scrim, close };
  }

  function confirmBox(title, text, okLabel, run) {
    const m = modal(`<h3>${esc(title)}</h3><p class="note">${esc(text)}</p><div class="ask" style="border:0;padding:0;background:none"><div class="acts"><button class="btn" data-no>Cancel</button><button class="btn danger" data-yes>${esc(okLabel)}</button></div></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = () => { m.close(); run(); };
  }

  function age(ts) {
    if (!ts) return '';
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 60) return 'now';
    if (s < 3600) return Math.floor(s / 60) + 'm';
    if (s < 86400) return Math.floor(s / 3600) + 'h';
    return Math.floor(s / 86400) + 'd';
  }

  const copy = text => navigator.clipboard.writeText(text).then(() => toast('Copied'), () => toast('Copy failed'));

  /* A chat is stored under its first words; show what it is about instead. */
  const FILLER = /^(?:right now|now|please|hey|ok(?:ay)?|can you|could you|i want (?:you )?to|i need (?:you )?to|let'?s|(?:use|call) the \w+ tool(?: now)? to)(?![\w'])[\s,:]*/i;
  function shortTitle(text) {
    let raw = String(text || '');
    if (raw.length === 60) raw = raw.replace(/\s+\S*$/, '…');   // the server cuts at 60, often mid-word
    let t = raw.replace(/\s+/g, ' ').trim().replace(/^(?:\/[\w:-]+ )+/, ''), prev;
    do { prev = t; t = t.replace(FILLER, ''); } while (t !== prev);
    t = t.split(/(?<=[^.\d])[.!?](?=\s|…|$)/)[0].replace(/[,:;\s]+$/, '');
    if (t.length > 44) t = t.slice(0, 45).replace(/\s+\S*$/, '') + '…';
    return t ? t[0].toUpperCase() + t.slice(1) : 'New Conversation';
  }

  /* Questions whose run has already ended are not in the server's history; keep them until answered. */
  const asks = {
    all: () => store.json('orion.pendingAsks', {}),
    set(cid, d) { store.setJson('orion.pendingAsks', { ...asks.all(), [cid]: { d, at: Date.now() / 1000 } }); },
    clear(cid) { const a = asks.all(); if (!(cid in a)) return; delete a[cid]; store.setJson('orion.pendingAsks', a); }
  };

  Object.assign(window.N, { shortTitle, asks, $, $$, esc, h, store, api, inProject, emit, on, state, toast, menu, select, menuAbove, closeMenu, dismiss, modal, confirmBox, age, copy });
})();
