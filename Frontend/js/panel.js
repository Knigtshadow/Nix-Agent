/* Right side panel: Overview, Review, Files, Terminal, Browser and open file tabs. */
(() => {
  const { $, $$, esc, h, store, api, state, toast, on } = N;

  const BASE = {
    overview: { title: 'Overview', icon: 'spark' },
    review: { title: 'Review', icon: 'review' },
    files: { title: 'Files', icon: 'folder' },
    terminal: { title: 'Terminal', icon: 'terminal' },
    browser: { title: 'Browser', icon: 'globe' },
    live: { title: 'Live view', icon: 'expand' }
  };
  let tabs = ['overview'];
  let active = 'overview';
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
    if (!tabs.length) { tabs = ['overview']; active = 'overview'; return setOpen(false); }
    if (active === id) active = tabs[tabs.length - 1];
    render();
  }

  function renderTabs() {
    const box = $('#panelTabs');
    box.replaceChildren(...tabs.map(id => {
      const t = info(id);
      const el = h(`<div class="ptab${id === active ? ' on' : ''}" role="tab" tabindex="0">${N.icon(t.icon)}<span>${esc(t.title)}</span><span class="x" title="Close tab">×</span></div>`);
      el.onclick = e => e.target.closest('.x') ? closeTab(id) : show(id);
      return el;
    }));
    const add = h('<button class="ibtn" title="New Tab" aria-label="New Tab"><i data-icon="plus"></i></button>');
    add.onclick = () => N.menu(add, Object.entries(BASE).map(([id, t]) => ({ label: t.title, icon: t.icon, run: () => show(id) })));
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
    if (active === 'overview') overview(body);
    else if (active === 'review') review(body);
    else if (active === 'files') files(body);
    else if (active === 'terminal') terminal(body);
    else if (active === 'browser') browser(body);
    else if (active === 'live') live(body);
    else if (active.startsWith('file:')) viewer(body, active.slice(5));
    else if (active.startsWith('diff:')) diff(body, active.slice(5));
  }
  const stale = (body, id) => !body.isConnected || active !== id;

  /* ---------- overview ---------- */
  async function overview(body) {
    const wrap = h('<div class="pad"></div>');
    body.appendChild(wrap);
    const section = (title, rows, empty) => {
      const s = h(`<div class="sect"><h5><span>${esc(title)}</span><span>${rows.length}</span></h5></div>`);
      rows.forEach(r => s.appendChild(r));
      if (!rows.length) s.appendChild(h(`<div class="empty-note">${esc(empty)}</div>`));
      wrap.appendChild(s);
    };
    const line = (icon, text, meta, run) => {
      const b = h(`<button class="line">${N.icon(icon)}<span class="grow" title="${esc(text)}">${esc(text)}</span>${meta || ''}</button>`);
      if (run) b.onclick = run;
      return b;
    };
    const arts = state.artifacts || [];
    const [mod, bg] = await Promise.allSettled([api.get('/api/files/modified'), api.get('/api/bg_tasks')]);
    if (stale(body, 'overview') || body.firstChild !== wrap) return;
    const made = await producedFiles();
    if (stale(body, 'overview') || body.firstChild !== wrap) return;
    section('Task Outputs', made.map(f => line(/\.(mp4|webm|mov|png|jpe?g|gif)$/i.test(f) ? 'spark' : 'file', name(f), '', () => show('file:' + f))), 'No task has written files yet');
    section('Artifacts', arts.map(a => line('doc', a.meta?.title || (a.path ? name(a.path) : a.kind), `<span class="meta">${esc(a.kind)}</span>`, () => openArtifact(a))), 'Nothing yet in this conversation');
    const tasks = bg.status === 'fulfilled' ? bg.value.tasks || [] : [];
    section('Background Tasks', tasks.map(t => line('terminal', t.label || t.command || t.id, `<span class="meta">${esc(t.status || '')}</span>`)), 'None running');
    const changed = mod.status === 'fulfilled' ? mod.value.files || [] : [];
    section('Modified Files', changed.slice(0, 40).map(f => line('file', f.path,
      `<span class="add">+${f.additions || 0}</span><span class="del">-${f.deletions || 0}</span>`, () => show('diff:' + f.path))), 'No changes');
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
  async function review(body) {
    const wrap = h('<div class="pad"><div class="empty-note">Loading changes…</div></div>');
    body.appendChild(wrap);
    try {
      const d = await api.get('/api/files/modified');
      if (stale(body, 'review')) return;
      const list = d.files || [];
      wrap.replaceChildren(h(`<div class="sect"><h5><span>${esc(d.branch || 'Changes')}</span><span>${list.length} file${list.length === 1 ? '' : 's'}</span></h5></div>`));
      list.forEach(f => {
        const b = h(`<button class="line">${N.icon('review')}<span class="grow" title="${esc(f.path)}">${esc(f.path)}</span><span class="add">+${f.additions || 0}</span><span class="del">-${f.deletions || 0}</span></button>`);
        b.onclick = () => show('diff:' + f.path);
        wrap.appendChild(b);
      });
      if (!list.length) wrap.appendChild(h('<div class="empty-note">Working tree is clean</div>'));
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

  async function viewer(body, path) {
    const head = h(`<div class="viewer-head"><span class="grow" title="${esc(path)}">${esc(path)}</span><button class="ibtn" title="Add to message" aria-label="Add to message"><i data-icon="at"></i></button><button class="ibtn" title="Copy contents" aria-label="Copy contents"><i data-icon="copy"></i></button></div>`);
    const view = h('<div class="viewer"></div>');
    const [mention, copyBtn] = $$('button', head);
    mention.onclick = () => N.emit('attach-file', path);
    body.append(head, view);
    if (/\.(mp4|webm|mov|mp3|wav)$/i.test(path)) {
      copyBtn.hidden = true;
      const tag = /\.(mp3|wav)$/i.test(path) ? 'audio' : 'video';
      view.innerHTML = `<${tag} controls playsinline preload="metadata" src="/api/media/file?path=${encodeURIComponent(path)}"></${tag}>`;
      return;
    }
    if (/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(path)) {
      copyBtn.hidden = true;
      view.innerHTML = `<img alt="${esc(name(path))}" src="/api/media/file?path=${encodeURIComponent(path)}">`;
      return;
    }
    try {
      const d = await api.get('/api/file?path=' + encodeURIComponent(path));
      copyBtn.onclick = () => N.copy(d.content);
      view.innerHTML = d.content.split('\n').slice(0, 5000).map((l, i) => `<div class="ln"><b>${i + 1}</b>${esc(l) || ' '}</div>`).join('');
    } catch (e) { view.innerHTML = `<div class="empty-note">${esc(e.message)}</div>`; }
  }

  /* ---------- terminal ---------- */
  let term = store.get('nix.termSession', ''), poll = 0, scrollback = '';
  function stopTerminal() { clearTimeout(poll); poll = 0; }

  async function terminal(body) {
    stopTerminal();
    const out = h('<div class="term"></div>');
    const form = h('<form class="term-input"><span>❯</span><input autocomplete="off" spellcheck="false" placeholder="Type a command" aria-label="Terminal command"></form>');
    body.append(out, form);
    try {
      const r = await api.post('/api/terminal/create', { label: 'nix', shell: 'auto', id: term || null });
      term = r.id; store.set('nix.termSession', term);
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
      url = /^https?:\/\//i.test(v) ? v : /^[\w-]+(\.[\w-]+)+/.test(v) ? 'https://' + v : 'https://duckduckgo.com/html/?q=' + encodeURIComponent(v);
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
    const sash = $('#sash'), panel = $('#panel');
    const width = +store.get('nix.panelW', 0);
    if (width) panel.style.setProperty('--panel-w', width + 'px');
    sash.addEventListener('pointerdown', e => {
      sash.setPointerCapture(e.pointerId);
      const move = ev => {
        const w = Math.round(Math.max(300, Math.min(innerWidth - ev.clientX - 8, innerWidth * 0.6)));
        panel.style.setProperty('--panel-w', w + 'px');
        store.set('nix.panelW', w);
      };
      sash.addEventListener('pointermove', move);
      sash.addEventListener('pointerup', () => sash.removeEventListener('pointermove', move), { once: true });
    });
  }

  on('artifacts', () => { if (isOpen() && active === 'overview') render(); });
  on('run-ended', () => { if (isOpen() && (active === 'overview' || active === 'review')) render(); });
  on('open-file', p => show('file:' + p));

  N.panel = { init, show, setOpen, isOpen, toggle: () => setOpen(!isOpen()), active: () => active };
})();
