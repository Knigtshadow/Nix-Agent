/* Right side panel: Overview, Review, Files, Terminal, Browser and open file tabs. */
(() => {
  const { $, $$, esc, h, store, api, state, toast, on } = N;

  const BASE = {
    overview: { title: 'Overview', icon: 'spark' },
    review: { title: 'Review', icon: 'review' },
    files: { title: 'Files', icon: 'folder' },
    terminal: { title: 'Terminal', icon: 'terminal' },
    browser: { title: 'Browser', icon: 'globe' },
    live: { title: 'Live view', icon: 'expand' },
    swarm: { title: 'Swarm', icon: 'spark' }
  };
  BASE.new = { title: 'New Tab', icon: 'plus' };
  let tabs = ['new'];
  let active = 'new';
  const name = p => p.split(/[\\/]/).pop();
  const info = id => BASE[id] || { title: name(id.slice(id.indexOf(':') + 1)), icon: 'file' };
  const isOpen = () => !$('#panel').hidden;

  function setOpen(open) {
    $('#panel').hidden = !open;
    $('#sash').hidden = !open;
    $$('[data-act="panel"]').forEach(b => b.classList.toggle('on', open));
    if (open) render(); else stopTerminal();
  }

  function show(id) {
    if (!tabs.includes(id)) tabs.push(id);
    active = id;
    if (!isOpen()) setOpen(true); else render();
  }

  function closeTab(id) {
    tabs = tabs.filter(t => t !== id);
    if (!tabs.length) { tabs = ['new']; active = 'new'; return setOpen(false); }
    if (active === id) active = tabs[tabs.length - 1];
    render();
  }

  function renderTabs() {
    const box = $('#panelTabs');
    box.replaceChildren(...tabs.map(id => {
      const t = info(id);
      const el = h(`<div class="ptab${id === active ? ' on' : ''}" role="tab" tabindex="0">${/^(file|diff):/.test(id) ? N.fileIcon(id) : N.icon(t.icon)}<span>${esc(t.title)}</span><span class="x" title="Close tab">×</span></div>`);
      el.onclick = e => e.target.closest('.x') ? closeTab(id) : show(id);
      return el;
    }));
    const add = h('<button class="ibtn" title="New Tab" aria-label="New Tab"><i data-icon="plus"></i></button>');
    add.onclick = () => show('new');
    box.appendChild(add);
    const wide = $('#panel').classList.contains('max');
    const max = h(`<button class="ibtn panel-max${wide ? ' on' : ''}" title="${wide ? 'Restore panel' : 'Maximize panel'}" aria-label="${wide ? 'Restore panel' : 'Maximize panel'}" aria-pressed="${wide}"><i data-icon="expand"></i></button>`);
    max.onclick = () => { $('#panel').classList.toggle('max'); renderTabs(); };
    box.appendChild(max);
  }

  function render() {
    if (!isOpen()) return;
    renderTabs();
    const body = $('#panelBody');
    body.replaceChildren();
    if (active !== 'terminal') stopTerminal();
    if (active === 'new') launcher(body);
    else if (active === 'overview') overview(body);
    else if (active === 'review') review(body);
    else if (active === 'files') files(body);
    else if (active === 'terminal') terminal(body);
    else if (active === 'browser') browser(body);
    else if (active === 'live') live(body);
    else if (active === 'swarm') swarm(body);
    else if (active.startsWith('file:')) viewer(body, active.slice(5));
    else if (active.startsWith('diff:')) diff(body, active.slice(5));
  }
  const stale = (body, id) => !body.isConnected || active !== id;

  /* ---------- swarm: the board of this conversation's workers ---------- */
  function swarm(body) {
    const q = state.cid ? '?conversation=' + encodeURIComponent(state.cid) : '';
    const frame = h('<iframe class="swarm-frame" title="Swarm"></iframe>');
    frame.dataset.cid = state.cid || '';
    frame.src = '/swarm_board/index.html' + q;
    body.appendChild(frame);
  }
  /* a new chat gets its id only when the reply starts: show that chat's board, not an empty one */
  on('conversations-changed', () => { if (isOpen() && active === 'swarm' && $('.swarm-frame')?.dataset.cid !== (state.cid || '')) render(); });
  on('task-tool', tool => { if (/swarm_start/.test(tool) && active !== 'swarm') show('swarm'); });

  /* ---------- overview: the floating card and the side panel's New Tab share these ---------- */
  const line = (icon, text, meta, run) => {
    const b = h(`<button class="line">${icon ? N.icon(icon) : ''}<span class="grow" title="${esc(text)}">${esc(text)}</span>${meta || ''}</button>`);
    if (run) b.onclick = run;
    return b;
  };
  /* a titled group with its count; long ones show two rows and "See all" */
  function section(wrap, title, rows, empty, keep = 2) {
    if (!rows.length && !empty) return;
    const s = h(`<div class="sect"><h5><span>${esc(title)}</span>${rows.length ? `<b class="count">${rows.length}</b>` : ''}</h5></div>`);
    rows.slice(0, keep).forEach(r => s.appendChild(r));
    if (rows.length > keep) {
      const all = h('<button class="line see-all">See all</button>');
      all.onclick = e => { e.stopPropagation(); all.remove(); rows.slice(keep).forEach(r => s.appendChild(r)); };
      s.appendChild(all);
    }
    if (!rows.length && empty) s.appendChild(h(`<div class="empty-note">${esc(empty)}</div>`));
    wrap.appendChild(s);
  }

  function pluginsRow(go) {
    return line('plugins', 'Plugins', N.icon('chevRight'), e => {
      e.stopPropagation();
      N.menu(e.currentTarget, [
        { label: 'Swarm board', icon: 'plugins', run: () => go('swarm') },
        { label: 'Live view', icon: 'expand', run: () => go('live') },
        { label: 'Manage plugins', icon: 'gear', run: () => N.emit('route', 'plugins') },
        { head: 'Use in this chat' },
        ...((N.mentions.all() || {}).plugins || []).map(p => ({ label: p.name, iconEl: () => N.mentions.icon(p), run: () => N.composer.use({ kind: 'plugin', id: p.slug, label: p.name }) }))
      ]);
    });
  }

  async function activity(wrap, alive) {
    const [mod, bg, sub] = await Promise.allSettled([api.get('/api/files/modified'), api.get('/api/bg_tasks'), api.get('/api/subagents')]);
    const made = await producedFiles();
    if (!alive()) return;
    const value = (r, key) => r.status === 'fulfilled' ? r.value[key] || [] : [];
    const changed = value(mod, 'files');
    const add = changed.reduce((n, f) => n + (f.additions || 0), 0), del = changed.reduce((n, f) => n + (f.deletions || 0), 0);
    const count = wrap.querySelector('[data-diff]');
    if (count && changed.length) count.innerHTML = `<span class="add">+${add}</span> <span class="del">-${del}</span>`;
    section(wrap, 'Subagents', value(sub, 'subagents').map(a => line('spark', a.role || a.name || a.id, `<span class="meta">${esc(a.status || '')}</span>`)), '');
    section(wrap, 'Background Tasks', value(bg, 'tasks').map(t => line('terminal', t.label || t.command || t.id, `<span class="meta">${esc(t.status || '')}</span>`)), '');
    const arts = (state.artifacts || []).map(a => line('doc', a.meta?.title || (a.path ? name(a.path) : a.kind), '', () => openArtifact(a)));
    const files = made.map(f => line('doc', name(f), '', () => show('file:' + f)));
    section(wrap, 'Artifacts', [...arts, ...files], '', 4);
  }

  function overview(body, alive = () => !stale(body, 'overview')) {
    const wrap = h('<div class="pad"></div>');
    body.appendChild(wrap);
    wrap.appendChild(line('review', 'Review', '<span data-diff></span>', () => show('review')));
    for (const [id, label] of [['files', 'Files'], ['terminal', 'Terminal'], ['browser', 'Browser']]) wrap.appendChild(line(BASE[id].icon, label, '', () => show(id)));
    wrap.appendChild(pluginsRow(show));
    activity(wrap, () => alive() && wrap.isConnected);
  }

  function launcher(body) {
    const wrap = h('<div class="pad launch"></div>');
    const bar = h('<form class="launch-search">' + N.icon('search') + '<input placeholder="Search or enter a URL" aria-label="Search or enter a URL"></form>');
    bar.onsubmit = e => { e.preventDefault(); const v = $('input', bar).value.trim(); if (v) { url = toUrl(v); show('browser'); } };
    wrap.appendChild(bar);
    wrap.appendChild(line('review', 'Review', '', () => show('review')));
    wrap.appendChild(line('file', 'Open File', '', () => show('files')));
    wrap.appendChild(line('terminal', 'Terminal', '', () => show('terminal')));
    wrap.appendChild(line('globe', 'Browser', '', () => show('browser')));
    wrap.appendChild(line('chat', 'Side Question', '', sideQuestion));
    wrap.appendChild(pluginsRow(show));
    body.appendChild(wrap);
    activity(wrap, () => !stale(body, 'new') && wrap.isConnected);
  }

  /* answered beside the chat: nothing is added to the conversation */
  function sideQuestion(first) {
    const m = N.modal('<h3>Side question</h3><label class="field">Ask without adding to the chat<input id="sq" autocomplete="off" dir="auto"></label><p class="note" id="sqOut" dir="auto"></p><div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Close</button><button class="btn primary" data-yes>Ask</button></div>');
    const input = $('#sq', m.el), out = $('#sqOut', m.el);
    const ask = async () => {
      const text = input.value.trim();
      if (!text) return;
      out.textContent = 'Thinking…';
      try {
        const answer = [...document.querySelectorAll('#thread .prose')].pop();
        const d = await api.post('/api/voice/turn', { text, mode: 'side', task: { running: !!state.run, answer: answer ? answer.textContent.slice(-900) : '' } });
        out.textContent = d.say || 'No answer.';
      } catch (e) { out.textContent = e.message; }
    };
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = ask;
    input.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); ask(); } };
    if (typeof first === 'string' && first) { input.value = first; ask(); }
  }

  /* The Overview button: a card resting in the free space beside the chat when there is room,
     otherwise a popup that closes on the next click. */
  const ROOM = 262;
  let dock = null, dockFor = '';
  const wantDock = () => store.get('orion.overview', '1') === '1';
  const freeSide = () => ($('#main').clientWidth - $('#thread').clientWidth) / 2;
  const canDock = () => state.route === 'chat' && !$('#viewChat').classList.contains('is-home') && freeSide() >= ROOM;
  function paintDock(fresh) {
    const on = wantDock() && canDock();
    const btn = $('[data-act="overview"]');
    if (!card) btn.classList.toggle('on', on);
    if (!on) { dock?.remove(); dock = null; return; }
    if (dock && !fresh && dockFor === state.cid) return;
    const el = h('<aside class="ov-card docked" aria-label="Overview"><div class="ov-head"><span>Overview</span><button class="ibtn" aria-label="Overview options"><i data-icon="more"></i></button></div></aside>');
    $('.ibtn', el).onclick = e => N.menu(e.currentTarget, [
      { label: 'Open in side panel', icon: 'panel', run: () => show('overview') },
      { label: 'Hide overview', icon: 'close', run: () => { store.set('orion.overview', '0'); paintDock(); } }
    ]);
    if (dock) { el.classList.add('same'); dock.replaceWith(el); } else $('#main').appendChild(el);
    dock = el; dockFor = state.cid;
    overview(el, () => dock === el);
  }

  let card = null;
  function closeCard() {
    if (!card) return;
    card.el.remove();
    removeEventListener('pointerdown', card.outside, true);
    removeEventListener('keydown', card.key, true);
    card.anchor.setAttribute('aria-expanded', 'false');
    card = null;
  }
  function overviewCard(anchor) {
    if (card) return closeCard();
    if (canDock()) { store.set('orion.overview', wantDock() ? '0' : '1'); return paintDock(); }
    const el = h('<div class="ov-card" role="dialog" aria-label="Overview"><div class="ov-head">Overview</div></div>');
    document.body.appendChild(el);
    const at = anchor.getBoundingClientRect();
    el.style.top = `${at.bottom + 6}px`;
    el.style.right = `${Math.max(8, innerWidth - at.right - 4)}px`;
    card = {
      el, anchor,
      outside: e => { if (!el.contains(e.target) && !anchor.contains(e.target) && !e.target.closest('.menu')) closeCard(); },
      key: e => { if (e.key === 'Escape') { e.stopPropagation(); closeCard(); anchor.focus(); } }
    };
    addEventListener('pointerdown', card.outside, true);
    addEventListener('keydown', card.key, true);
    el.addEventListener('click', e => { const b = e.target.closest('.line'); if (b && !b.matches('.see-all') && !b.textContent.startsWith('Plugins')) closeCard(); });
    anchor.setAttribute('aria-expanded', 'true');
    overview(el, () => card?.el === el);
  }

  /* files written by the task that owns this conversation */
  async function producedFiles() {
    const d = await api.get('/api/board').catch(() => null);
    return (d?.tasks || []).filter(t => t.conversation_id && t.conversation_id === state.cid).flatMap(t => t.files || []);
  }

  function openArtifact(a) {
    if (a.content) {
      const m = N.modal(`<h3>${esc(a.meta?.title || a.kind)}</h3><div class="list prose">${N.md(a.content)}</div><div style="display:flex;justify-content:flex-end"><button class="btn">Close</button></div>`);
      $('.btn:last-child', m.el).onclick = m.close;
    } else if (a.path) show('file:' + a.path);
  }

  /* ---------- review ---------- */
  /* the files one reply changed, listed first when Review is opened from that reply */
  let replyFiles = [];
  function replySection() {
    const s = h(`<div class="sect"><h5><span>This reply</span><span>${replyFiles.length} file${replyFiles.length === 1 ? '' : 's'}</span></h5></div>`);
    replyFiles.forEach(f => {
      const b = h(`<button class="line">${N.fileIcon(f.path)}<span class="grow" title="${esc(f.path)}">${esc(name(f.path))}</span><span class="add">+${f.add}</span><span class="del">-${f.del}</span></button>`);
      b.onclick = () => show('file:' + f.path);
      s.appendChild(b);
    });
    return s;
  }
  async function review(body) {
    const wrap = h('<div class="pad"><div class="empty-note">Loading changes…</div></div>');
    body.appendChild(wrap);
    try {
      const d = await api.get('/api/files/modified');
      if (stale(body, 'review')) return;
      const list = d.files || [];
      wrap.replaceChildren(h(`<div class="sect"><h5><span>${esc(d.branch || 'Changes')}</span><span>${list.length} file${list.length === 1 ? '' : 's'}</span></h5></div>`));
      if (replyFiles.length) wrap.prepend(replySection());
      list.forEach(f => {
        const b = h(`<button class="line">${N.icon('review')}<span class="grow" title="${esc(f.path)}">${esc(f.path)}</span><span class="add">+${f.additions || 0}</span><span class="del">-${f.deletions || 0}</span></button>`);
        b.onclick = () => show('diff:' + f.path);
        wrap.appendChild(b);
      });
      if (!list.length) wrap.appendChild(h(`<div class="empty-note">${d.is_git === false ? 'This folder has no Git history. Files a reply changes are listed in the chat.' : 'Working tree is clean'}</div>`));
    } catch (e) { wrap.innerHTML = `<div class="empty-note">${esc(e.message)}</div>`; }
  }

  async function diff(body, path) {
    const head = h(`<div class="viewer-head"><span class="grow">${esc(path)}</span><button class="btn">Open file</button></div>`);
    const view = h('<div class="viewer"></div>');
    $('button', head).onclick = () => show('file:' + path);
    body.append(head, view);
    try {
      const d = await api.get('/api/files/modified?diff=1&path=' + encodeURIComponent(path));
      const text = d.diff || d.files?.[0]?.diff || '';
      if (!text) { view.innerHTML = '<div class="empty-note">No diff to show</div>'; return; }
      view.innerHTML = text.split('\n').slice(0, 4000).map(l => {
        const cls = l.startsWith('@@') ? 'hunk' : /^\+(?!\+\+)/.test(l) ? 'add' : /^-(?!--)/.test(l) ? 'del' : '';
        return `<div class="ln ${cls}"><b></b>${esc(l) || ' '}</div>`;
      }).join('');
    } catch (e) { view.innerHTML = `<div class="empty-note">${esc(e.message)}</div>`; }
  }

  /* ---------- files ---------- */
  async function files(body) {
    const wrap = h('<div class="pad tree"><div class="empty-note">Loading…</div></div>');
    body.appendChild(wrap);
    try {
      const d = await api.get('/api/tree');
      if (stale(body, 'files')) return;
      const build = nodes => nodes.map(n => {
        if (n.dir) {
          const el = h(`<details><summary class="line">${N.icon('folder')}<span class="grow">${esc(n.name)}</span></summary><div class="kids"></div></details>`);
          el.addEventListener('toggle', () => { const k = $('.kids', el); if (el.open && !k.firstChild) k.append(...build(n.children || [])); });
          return el;
        }
        const b = h(`<button class="line">${N.icon('file')}<span class="grow">${esc(n.name)}</span></button>`);
        b.onclick = () => show('file:' + n.path);
        return b;
      });
      wrap.replaceChildren(...build(d.tree || []));
    } catch (e) { wrap.innerHTML = `<div class="empty-note">${esc(e.message)}</div>`; }
  }

  const marks = new Map();
  /* project > folder > file */
  const crumbs = path => {
    const parts = path.split(/[\\/]/).filter(p => p && p !== '.'), file = parts.pop() || path, project = /^[A-Za-z]:|^[\\/]/.test(path) ? '' : N.sidebar.active();
    return [project, ...parts].filter(Boolean).map(p => `<span>${esc(p)}</span>${N.icon('chevRight')}`).join('') + N.fileIcon(file) + `<b>${esc(file)}</b>`;
  };
  async function viewer(body, path) {
    const head = h(`<div class="viewer-head"><span class="grow crumbs-path" title="${esc(path)}">${crumbs(path)}</span><button class="ibtn" title="Add to message" aria-label="Add to message"><i data-icon="at"></i></button><button class="ibtn" title="Copy contents" aria-label="Copy contents"><i data-icon="copy"></i></button></div>`);
    const view = h('<div class="viewer"></div>');
    const [mention, copyBtn] = $$('button', head);
    mention.onclick = () => N.emit('attach-file', path);
    body.append(head, view);
    if (/\.(mp4|webm|mov|mp3|wav)$/i.test(path)) {
      copyBtn.hidden = true;
      const tag = /\.(mp3|wav)$/i.test(path) ? 'audio' : 'video';
      view.innerHTML = `<${tag} controls playsinline preload="metadata" src="${esc(N.inProject('/api/media/file?path=' + encodeURIComponent(path)))}"></${tag}>`;
      return;
    }
    if (/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(path)) {
      copyBtn.hidden = true;
      view.innerHTML = `<img alt="${esc(name(path))}" src="${esc(N.inProject('/api/media/file?path=' + encodeURIComponent(path)))}">`;
      return;
    }
    try {
      const d = await api.get('/api/file?path=' + encodeURIComponent(path));
      copyBtn.onclick = () => N.copy(d.content);
      const lines = N.codeLines(d.content, path.split('.').pop()).slice(0, 5000), at = marks.get(path), from = at ? d.content.indexOf(at) : -1;
      const first = from < 0 ? -1 : d.content.slice(0, from).split('\n').length - 1, count = from < 0 ? 0 : at.replace(/\n$/, '').split('\n').length;
      const all = count >= lines.length - 1;
      view.innerHTML = lines.map((l, i) => `<div class="ln${!all && i >= first && i < first + count ? ' add' : ''}"><b>${i + 1}</b>${l || ' '}</div>`).join('');
      if (first > 0 && !all) view.children[first].scrollIntoView({ block: 'center' });
    } catch (e) { view.innerHTML = `<div class="empty-note">${esc(e.message)}</div>`; }
  }

  /* ---------- terminal ---------- */
  let term = store.get('orion.termSession', ''), poll = 0, scrollback = '';
  function stopTerminal() { clearTimeout(poll); poll = 0; }

  async function terminal(body) {
    stopTerminal();
    const out = h('<div class="term"></div>');
    const form = h('<form class="term-input"><span>❯</span><input autocomplete="off" spellcheck="false" placeholder="Type a command" aria-label="Terminal command"></form>');
    body.append(out, form);
    try {
      const r = await api.post('/api/terminal/create', { label: 'orion', shell: 'auto', id: term || null });
      term = r.id; store.set('orion.termSession', term);
    } catch (e) { out.textContent = e.message; return; }
    /* each read returns only the output produced since the previous one */
    const print = chunk => {
      scrollback = (scrollback + chunk.replace(/\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07/g, '').replace(/\r\n/g, '\n')).slice(-100000);
      out.textContent = scrollback;
      out.scrollTop = out.scrollHeight;
    };
    print('');
    const read = async () => {
      if (stale(body, 'terminal') || !isOpen() || !out.isConnected) return;
      try {
        const d = await api.get('/api/terminal/read/' + encodeURIComponent(term));
        if (d.output && out.isConnected) print(d.output);
        else if (d.output) scrollback += d.output;
      } catch { /* retry on the next tick */ }
      if (out.isConnected) poll = setTimeout(read, 900);
    };
    form.onsubmit = async e => {
      e.preventDefault();
      const inp = $('input', form), cmd = inp.value;
      inp.value = '';
      try { await api.post(`/api/terminal/${encodeURIComponent(term)}/write`, { data: cmd + '\n', shell: 'auto' }); }
      catch (err) { toast(err.message); }
    };
    read();
    $('input', form).focus();
  }

  /* ---------- browser ---------- */
  let url = '';
  const toUrl = v => /^https?:\/\//i.test(v) ? v : /^[\w-]+(\.[\w-]+)+/.test(v) ? 'https://' + v : 'https://duckduckgo.com/html/?q=' + encodeURIComponent(v);
  function browser(body) {
    const bar = h('<form class="url-bar"><input class="input" placeholder="Search or enter a URL" aria-label="Address"><button class="btn">Go</button></form>');
    const frame = h('<iframe class="browser-frame" title="Browser" sandbox="allow-scripts allow-forms allow-popups"></iframe>');
    body.append(bar, frame);
    const inp = $('input', bar);
    const go = () => { if (url) frame.src = '/api/browser/proxy?url=' + encodeURIComponent(url); };
    bar.onsubmit = e => {
      e.preventDefault();
      const v = inp.value.trim();
      if (!v) return;
      url = toUrl(v);
      inp.value = url; go();
    };
    inp.value = url; go();
  }

  /* ---------- live view: what the agent is looking at ---------- */
  let liveSource = 'browser';
  function live(body) {
    const bar = h('<div class="viewer-head"><span class="grow"></span><button class="btn">Agent browser</button><button class="btn">My screen</button></div>');
    const note = $('span', bar), view = h('<div class="viewer"></div>'), img = h('<img alt="Live view">');
    const [browserBtn, screenBtn] = $$('button', bar);
    body.append(bar, view);
    let timer = 0;
    const paint = () => {
      browserBtn.classList.toggle('primary', liveSource === 'browser');
      screenBtn.classList.toggle('primary', liveSource === 'screen');
    };
    const fail = text => { view.innerHTML = `<div class="empty-note">${esc(text)}</div>`; note.textContent = ''; };
    img.onload = () => { note.textContent = 'Updates every 2 seconds'; };
    img.onerror = () => fail(liveSource === 'screen' ? 'The screen cannot be captured right now.' : 'The agent has no browser open.');
    const read = () => {
      clearTimeout(timer);
      if (stale(body, 'live') || !isOpen() || !view.isConnected) return;
      img.src = (liveSource === 'screen' ? '/api/computer/frame' : '/api/browser/live/frame') + '?t=' + Date.now();
      if (!img.isConnected) view.replaceChildren(img);
      timer = setTimeout(read, 2000);
    };
    const pick = source => () => { liveSource = source; paint(); read(); };
    browserBtn.onclick = pick('browser');
    screenBtn.onclick = pick('screen');
    paint();
    read();
  }

  function init() {
    new ResizeObserver(() => paintDock()).observe($('#main'));
    const sash = $('#sash'), panel = $('#panel');
    const width = +store.get('orion.panelW', 0);
    if (width) panel.style.setProperty('--panel-w', width + 'px');
    sash.addEventListener('pointerdown', e => {
      sash.setPointerCapture(e.pointerId);
      const move = ev => {
        const w = Math.round(Math.max(300, Math.min(innerWidth - ev.clientX - 8, innerWidth * 0.6)));
        panel.style.setProperty('--panel-w', w + 'px');
        store.set('orion.panelW', w);
      };
      sash.addEventListener('pointermove', move);
      sash.addEventListener('pointerup', () => sash.removeEventListener('pointermove', move), { once: true });
    });
  }

  const refreshDock = () => { if (dock || wantDock()) paintDock(true); };
  ['artifacts', 'run-ended'].forEach(e => on(e, refreshDock));
  ['crumbs', 'run-state', 'task-start'].forEach(e => on(e, () => paintDock()));
  on('artifacts', () => { if (isOpen() && active === 'overview') render(); });
  on('run-ended', () => { if (isOpen() && (active === 'overview' || active === 'review')) render(); });
  /* a path, or { path, mark }: mark is text to point out in the file */
  on('open-file', f => {
    const path = f.path || f;
    if (f.mark) marks.set(path, f.mark); else marks.delete(path);
    show('file:' + path);
  });

  const reviewReply = files => { replyFiles = files; show('review'); };
  N.panel = { sideQuestion, init, show, review: reviewReply, openArtifact, setOpen, isOpen, overviewCard, toggle: () => setOpen(!isOpen()), active: () => active };
})();
