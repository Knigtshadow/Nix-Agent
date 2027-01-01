/* Composer: text, attachments, @ mentions, / commands, model + permission pickers, voice, send. */
(() => {
  const { $, esc, h, store, api, state, toast, menu, closeMenu, on, emit } = N;
  state.calls = [];
  const input = () => $('#input');
  let queued = null;

  /* ---------- drafts ---------- */
  /* One unsent message per chat. The text is kept on disk; files and mentions last until the window closes. */
  function draftBook(store) {
    let texts = store.json('orion.drafts', {});
    const extras = new Map();
    const read = key => ({ text: texts[key] || '', attachments: [...(extras.get(key)?.attachments || [])], calls: [...(extras.get(key)?.calls || [])] });
    function save(key, { text, attachments, calls }) {
      texts = store.json('orion.drafts', {}); /* another window may have saved since */
      delete texts[key]; /* written again at the end, so the oldest is the first to go */
      if (text.trim()) texts[key] = text;
      attachments.length || calls.length ? extras.set(key, { attachments: [...attachments], calls: [...calls] }) : extras.delete(key);
      Object.keys(texts).slice(0, -50).forEach(k => delete texts[k]);
      store.setJson('orion.drafts', texts);
    }
    return {
      read, save,
      has: key => key in texts || extras.has(key),
      add(key, d) { const was = read(key); save(key, { text: [was.text, d.text].filter(s => s.trim()).join('\n'), attachments: [...was.attachments, ...d.attachments], calls: [...was.calls, ...d.calls] }); },
      move(from, to) { const d = read(from); save(from, { text: '', attachments: [], calls: [] }); save(to, d); }
    };
  }
  /* end of draftBook */
  const book = draftBook(store);
  let shown = 'new', saving = 0; /* the chat whose draft is in the box */
  function keepDraft() {
    clearTimeout(saving);
    book.save(shown, { text: input().value, attachments: state.attachments, calls: state.calls });
  }
  function loadDraft(key) {
    shown = key;
    const d = book.read(key);
    input().value = d.text; state.attachments = d.attachments; state.calls = d.calls;
    dropSuggest(); paintChips(); grow(); sync();
  }
  on('chat-switched', () => { const key = state.cid || 'new'; if (key !== shown) { keepDraft(); loadDraft(key); } });
  /* a new chat has its id now: what was typed or queued meanwhile belongs to it */
  on('chat-created', ({ cid, here }) => {
    if (queued && queued.cid === null) queued.cid = cid;
    if (here && shown === 'new') { keepDraft(); book.move('new', cid); shown = cid; }
  });
  on('chat-deleted', cid => book.save(cid, { text: '', attachments: [], calls: [] }));
  addEventListener('pagehide', keepDraft);

  /* ---------- models and permissions ---------- */
  const current = () => state.models.find(m => m.id === state.model);

  function paintPills() {
    const m = current();
    const name = m ? N.modelNames.baseName(m) : (state.models.length ? state.model || 'Select model' : 'No models');
    /* a variant id fixes the level; keep the request in step with the label */
    if (m && N.modelNames.idEffort(m)) state.effort = N.modelNames.idEffort(m);
    const efforts = (m && m.efforts) || [];
    const duo = N.picker.duoHtml();   /* '' unless the model is a pair */
    $('#modelBtn').title = $('#modelBtn').dataset.title = duo ? N.picker.duoText() + ' (Ctrl+/)' : 'Select model (Ctrl+/)';
    $('#modelBtn').innerHTML = duo ? `<span class="name">${esc(name)}</span>${duo}${N.icon('chevDown')}` : `${N.modelNames.vendor(name, m && m.provider)}<span class="name">${esc(name)}</span>${efforts.length ? `<span class="sub">${esc(state.effort)}</span>` : ''}${N.icon('chevDown')}`;
    const perm = state.permModes.find(p => p.id === state.permMode);
    $('#permBtn').innerHTML = `${N.icon('shield')}<span class="name">${esc(perm ? perm.label : state.permMode)}</span>${N.icon('chevDown')}`;
    N.picker?.markLow();
  }

  async function loadModels() {
    try {
      const d = await api.get('/api/models');
      state.models = d.models || [];
      const ids = state.models.map(m => m.id);
      if (!ids.includes(state.model)) state.model = d.default_model || d.default || ids[0] || '';
    } catch { state.models = []; }
    paintPills();
    N.picker.loadOrchestra();
  }

  async function loadPermissions() {
    try {
      const d = await api.get('/api/permissions');
      state.permMode = d.mode || state.permMode;
      state.permModes = d.modes || [];
    } catch { /* keep default */ }
    paintPills();
  }

  async function setPermission(id) {
    try {
      await api.post('/api/permissions', { mode: id });
      state.permMode = id;
    } catch (e) { toast('Could not change permissions: ' + e.message); }
    paintPills();
  }

  const permMenu = () => { N.picker.close(); menu($('#permBtn'), state.permModes.map(p => ({ label: p.label, hint: p.description, checked: p.id === state.permMode, run: () => setPermission(p.id) }))); };

  /* ---------- the start screen's row above the box: where the work will run ---------- */
  function projectMenu(btn) {
    const names = N.sidebar.projects();
    const el = menu(btn, [
      ...names.map(n => ({ label: n, icon: 'folder', checked: n === state.project, run: () => N.sidebar.setProject(n) })),
      ...(names.length ? ['sep'] : []),
      { label: 'New Project', icon: 'folderPlus', checked: false, run: N.sidebar.newProject },
      { label: 'No Project', icon: 'chat', checked: !state.project, run: () => N.sidebar.setProject('') }
    ]);
    if (!el || names.length < 4) return;
    const find = h(`<label class="menu-find">${N.icon('search')}<input placeholder="Search projects" aria-label="Search projects"></label>`);
    el.prepend(find);
    const box = $('input', find), rows = [...el.querySelectorAll('.item')].slice(0, names.length);
    box.oninput = () => rows.forEach((r, i) => (r.hidden = !names[i].toLowerCase().includes(box.value.trim().toLowerCase())));
    box.focus();
  }
  /* Focus folder: a sub-folder of the project the user is working in. Stored per project in
     localStorage; "Main source" clears it and returns to the project root. */
  const focusKey = () => 'orion-focus:' + state.project;
  const getFocus = () => { try { return localStorage.getItem(focusKey()) || ''; } catch (_) { return ''; } };
  function setFocus(path) {
    try { path ? localStorage.setItem(focusKey(), path) : localStorage.removeItem(focusKey()); } catch (_) {}
    paintHomebar();
  }
  function focusPillHtml() {
    const f = getFocus();
    const label = f ? f.split(/[\\/]/).filter(Boolean).pop() : 'Main source';
    return `<button class="pill focus-pill${f ? ' on' : ''}" data-h="focus" title="${esc(f || 'Main source')}">${N.icon('folderOpen')}<span class="name">Focus: ${esc(label)}</span>${N.icon('chevDown')}</button>`;
  }
  async function focusMenu(btn) {
    const f = getFocus();
    menu(btn, [
      { label: 'Main source', hint: 'Back to the whole project', icon: 'back', checked: !f, run: () => setFocus('') },
      { label: 'Choose a folder…', hint: f ? 'Currently: ' + f : 'Pick the folder to work on', icon: 'folderOpen', checked: !!f,
        run: async () => {
          try {
            const { path } = await api.post('/api/projects/pick', {});
            if (path) setFocus(path);
          } catch (_) {}
        } }
    ]);
  }
  function paintHomebar() {
    const bar = $('#homebar');
    bar.innerHTML = `<button class="pill" data-h="computer">${N.icon('laptop')}<span class="name">This Computer</span>${N.icon('chevDown')}</button>` +
      `<button class="pill" data-h="project">${N.icon('folder')}<span class="name">${esc(state.project || 'No Project')}</span>${N.icon('chevDown')}</button>` +
      (state.project ? `<button class="pill" data-h="checkout">${N.icon('fork')}<span class="name">Local Checkout</span>${N.icon('chevDown')}</button>` : '') +
      (state.project ? focusPillHtml() : '');
    bar.onclick = async e => {
      const b = e.target.closest('[data-h]');
      if (!b) return;
      N.picker.close();
      if (b.dataset.h === 'focus') focusMenu(b);
      else if (b.dataset.h === 'project') projectMenu(b);
      /* these two have one real choice each, and say what it is */
      else if (b.dataset.h === 'computer') menu(b, [{ label: 'This Computer', hint: 'Tools and commands run on this PC', checked: true }]);
      else {
        const d = await api.get('/api/files/modified').catch(() => ({}));
        menu(b, [{ label: 'Local Checkout', hint: d.branch ? 'On branch ' + d.branch : 'Works directly in your folder', checked: true }]);
      }
    };
  }
  on('crumbs', paintHomebar);

  /* ---------- attachments ---------- */
  function paintChips() {
    const box = $('#attachChips');
    box.replaceChildren(...state.attachments.map((path, i) => {
      const c = h(`<span class="chip"><span title="${esc(path)}">${esc(path.split(/[\\/]/).pop())}</span><button class="row-x" aria-label="Remove" style="display:grid">${N.icon('close')}</button></span>`);
      $('button', c).onclick = () => { state.attachments.splice(i, 1); paintChips(); sync(); };
      return c;
    }));
    box.prepend(...state.calls.map((item, i) => {
      const known = item.kind === 'plugin' && N.mentions.plugin(item.id);
      const c = h(`<span class="chip call">${known ? '' : N.icon(item.kind === 'conversation' ? 'chat' : item.kind === 'server' ? 'terminal' : 'doc')}<span>${esc(item.label)}</span><button class="row-x" aria-label="Remove" style="display:grid">${N.icon('close')}</button></span>`);
      if (known) c.prepend(N.mentions.icon(known));
      $('button', c).onclick = () => { state.calls.splice(i, 1); paintChips(); sync(); input().focus(); };
      return c;
    }));
  }

  function attach(path) {
    if (!path || state.attachments.includes(path)) return;
    if (state.attachments.length >= 5) return toast('Up to 5 files per message');
    state.attachments.push(path);
    paintChips(); sync();
  }

  async function upload(files) {
    for (const file of files) {
      try {
        const res = await fetch('/api/upload?filename=' + encodeURIComponent(file.name), {
          method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
          body: file
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok || !d.ok) throw new Error(d.error || 'HTTP ' + res.status);
        attach(d.rel_path || d.path);
      } catch (e) { toast(`Upload of ${file.name} failed: ${e.message}`); }
    }
  }

  const addMenu = () => menu($('#addBtn'), [
    { label: 'Upload files', icon: 'clip', run: () => $('#fileInput').click() },
    { label: 'Plugins, files and chats', hint: '@', icon: 'at', run: () => insert('@') },
    { label: 'Skills and actions', hint: '/', icon: 'terminal', run: () => { const t = input(); t.value = '/'; t.focus(); onInput(); } }
  ]);

  function insert(text) {
    const t = input();
    t.focus();
    t.setRangeText((t.value && !/\s$/.test(t.value.slice(0, t.selectionStart)) ? ' ' : '') + text, t.selectionStart, t.selectionEnd, 'end');
    onInput();
  }

  /* ---------- @ and / suggestions ---------- */
  let files = null, suggest = null, scope = '', asked = 0;

  const dropSuggest = () => { if (suggest) closeMenu(); suggest = null; scope = ''; };
  const highlight = () => suggest.items.forEach((el, i) => {
    el.classList.toggle('hl', i === suggest.i);
    if (i === suggest.i) el.scrollIntoView({ block: 'nearest' });
  });

  async function updateSuggestions() {
    const t = input(), turn = ++asked;
    const before = t.value.slice(0, t.selectionStart);
    let m, q = '', list = [];
    if ((m = before.match(/^[\/\\]([\w:.-]*)$/))) {
      q = m[1].toLowerCase(); scope = '';
      list = await N.mentions.slash(q, c => {
        if (c.kind === 'side') { t.value = ''; grow(); sync(); return N.panel.sideQuestion(); }
        t.value = '/' + c.name + ' ' + t.value.slice(before.length).trimStart();
        t.focus(); grow(); sync();
      });
    } else if ((m = before.match(/(?:^|\s)@([^\s@]*)$/))) {
      if (!files) { try { files = (await api.get('/api/files')).files || []; } catch { files = []; } }
      q = m[1].toLowerCase();
      const start = before.length - m[1].length - 1;
      list = await N.mentions.at(q, scope, files, item => {
        t.setRangeText('', start, before.length, 'end');
        if (item.kind === 'file') attach(item.id); else call(item);
        t.focus(); grow(); sync();
      });
    }
    if (turn !== asked) return;              // a newer key press is already being answered
    if (!list.some(x => !x.head)) return dropSuggest();
    const el = N.menuAbove($('#composer'), N.mentions.draw(list, q));
    suggest = { el, items: [...el.querySelectorAll('.item')], i: 0 };
    suggest.items.forEach(b => {
      b.onmousedown = e => e.preventDefault();
      b.onclick = e => { e.stopPropagation(); choose(b.item); };
    });
    highlight();
  }
  function choose(it) {
    if (it.stay) { scope = it.stay; return updateSuggestions(); }
    dropSuggest(); it.run();
  }

  /* a plugin, rule or past chat this message will use */
  function call(item) {
    if (!state.calls.some(c => c.kind === item.kind && c.id === item.id)) state.calls.push(item);
    paintChips(); sync();
  }
  /* used by the Plugins page and the side panel: put it in the message box, ready to type */
  function use(item) {
    if (item.kind === 'skill') { const t = input(); t.value = '/' + item.label + ' ' + t.value.replace(/^\/\S*\s*/, ''); } else call(item);
    emit('route', 'chat');
    input().focus(); grow(); sync();
  }

  /* ---------- send ---------- */
  function sync() {
    const running = !!state.run;
    $('#sendBtn').disabled = !input().value.trim() && !state.attachments.length && !state.calls.length;
    $('#stopBtn').hidden = !(running && state.run.cid === state.cid);
    /* while a run is going the stop button stands alone, until there is something to queue */
    $('#sendBtn').hidden = !$('#stopBtn').hidden && $('#sendBtn').disabled;
    const q = $('#queued');
    q.replaceChildren();
    if (queued) {
      const el = h(`<div class="queued"><span>Queued: ${esc(queued.text)}</span><button class="row-x" style="display:grid" aria-label="Remove queued message">${N.icon('close')}</button></div>`);
      $('button', el).onclick = () => { queued = null; sync(); };
      q.appendChild(el);
    }
    clearTimeout(saving); saving = setTimeout(keepDraft, 300);
  }

  function grow() {
    const t = input();
    t.dir = N.dirOf(t.value);
    t.style.height = 'auto';
    t.style.height = Math.min(t.scrollHeight, 220) + 'px';
  }

  function onInput() { grow(); sync(); updateSuggestions(); }

  function dispatch(text, attachments, calls = []) {
    const named = calls.filter(c => c.kind === 'plugin' && !text.toLowerCase().includes('@' + c.label.toLowerCase())).map(c => '@' + c.label);
    /* a command has to stay in front */
    const lead = named.length ? named.join(' ') + ' ' : '';
    text = /^\/\S/.test(text) ? text.replace(/^(\/\S+\s*)/, '$1' + lead) : (lead + text).trim();
    const turbo = state.permMode === 'turbo' || state.permMode === 'auto';
    N.chat.send({
      conversation_id: state.cid, message: text,
      model: state.model, engine: state.engine, effort: state.effort, profile: 'pro',
      preset: turbo ? 'turbo' : 'review', perm_mode: state.permMode, auto_approve: turbo,
      context_files: attachments, project: N.sidebar.active(), mentions: calls.map(({ kind, id }) => ({ kind, id })),
      orchestra: N.picker.orchestra()
    }, attachments);
    if (calls.some(c => c.id === 'swarm')) N.panel.show('swarm');
  }

  function submit() {
    const t = input();
    const attachments = [...state.attachments];
    const calls = [...state.calls];
    const text = t.value.trim().replace(/^\\(?=[\w:.-])/, '/') || (attachments.length ? 'Look at the attached files.' : '');
    if (!text) return calls.length ? toast('Say what ' + calls[0].label + ' should do') : undefined;
    if (/^\/btw\b/i.test(text)) { t.value = ''; dropSuggest(); grow(); sync(); return N.panel.sideQuestion(text.slice(4).trim()); }
    if (state.run) {
      if (state.run.cid !== state.cid) return toast('Another conversation is still running');
      queued = { text, attachments, calls, cid: state.cid };
      if (store.get('orion.queueMode', 'queue') === 'now') N.chat.stop(); // the queued message goes as soon as this run ends
    } else dispatch(text, attachments, calls);
    t.value = ''; state.attachments = []; state.calls = [];
    dropSuggest(); closeMenu(); paintChips(); grow(); sync();
  }

  /* Stop: the message that waited goes back into the box, neither sent nor lost. */
  function unqueue() {
    if (!queued) return;
    const t = input(), back = queued;
    queued = null;
    t.value = [back.text, t.value].filter(s => s.trim()).join('\n');
    state.attachments = [...back.attachments, ...state.attachments];
    state.calls = [...back.calls, ...state.calls];
    paintChips(); grow(); sync();
  }

  /* A task asked for by voice: sent or queued without touching what is typed. */
  function say(text) {
    if (!state.run) return dispatch(text, []);
    if (state.run.cid !== state.cid) return toast('Another conversation is still running');
    queued = { text, attachments: [], calls: [], cid: state.cid };
    sync();
  }

  on('run-ended', cid => {
    if (!queued) return sync();
    const next = queued;
    queued = null;
    if (next.cid === state.cid) dispatch(next.text, next.attachments, next.calls);
    else { book.add(next.cid || 'new', next); N.sidebar.render(); toast('Your waiting message is kept as a draft in its chat'); }
    sync();
  });
  on('run-state', sync);
  on('attach-file', attach);

  /* ---------- voice ---------- */
  let recorder = null;
  async function toggleMic() {
    const btn = $('#micBtn');
    if (recorder) { recorder.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = e => chunks.push(e.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach(t => t.stop());
        btn.classList.remove('rec');
        const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
        recorder = null;
        try {
          const res = await fetch('/api/voice/transcribe?lang=' + encodeURIComponent(navigator.language), { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': blob.type }, body: blob });
          const d = await res.json().catch(() => ({}));
          const text = d.text || d.transcript;
          if (!res.ok || !text) throw new Error(d.error || 'No speech recognised');
          insert(text);
        } catch (e) { toast('Voice input failed: ' + e.message); }
      };
      recorder.start();
      btn.classList.add('rec');
    } catch { recorder = null; toast('Microphone is not available'); }
  }

  function init() {
    const t = input(), box = $('#composer');
    t.addEventListener('input', onInput);
    t.addEventListener('keydown', e => {
      if (suggest && suggest.el.isConnected) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          const n = suggest.items.length;
          suggest.i = (suggest.i + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
          highlight();
          return;
        }
        if ((e.key === 'Enter' || e.key === 'Tab') && !e.shiftKey) { e.preventDefault(); return choose(suggest.items[suggest.i].item); }
        if (e.key === 'Escape') { e.preventDefault(); if (scope) { scope = ''; return updateSuggestions(); } return dropSuggest(); }
      }
      const needsMod = store.get('orion.sendKey', 'enter') === 'mod';
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && (!needsMod || e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); }
    });
    t.addEventListener('paste', e => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); upload(f); } });
    box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('drag'); });
    box.addEventListener('dragleave', () => box.classList.remove('drag'));
    box.addEventListener('drop', e => { e.preventDefault(); box.classList.remove('drag'); upload([...e.dataTransfer.files]); });
    $('#sendBtn').onclick = submit;
    /* AI Prompt and Refinement: the draft is rewritten into a gap-free brief in place, so the user can review it before sending */
    $('#refineBtn').onclick = async () => {
      const box = input(), draft = box.value.trim(), btn = $('#refineBtn');
      if (!draft) return toast('Write a draft first, then press AI Prompt & Refine');
      const key = shown;
      btn.disabled = true; btn.classList.add('busy'); btn.setAttribute('aria-busy', 'true');
      toast('Writing your brief…');
      const began = Date.now(), tick = setInterval(() => toast(`Writing your brief… ${Math.round((Date.now() - began) / 1000)} s`), 3000);
      try {
        const d = await api.post('/api/prompt/refine', { text: draft, model: state.model, conversation_id: state.cid, orchestra: N.picker.orchestra() });
        const fill = d.fill || [];
        if (key !== shown && !(key === 'new' && box.value.trim() === draft)) { /* the user went to another chat: the brief goes to the draft it was made from */
          const was = book.read(key);
          if (was.text.trim() !== draft) return toast('Your draft changed, so I left it as it is.');
          book.save(key, { ...was, text: d.text });
          return toast('Your brief is ready in the chat you started it in.');
        }
        if (box.value.trim() !== draft) return toast('Your draft changed, so I left it as it is.');
        box.focus(); box.select();
        /* typed in rather than set, so Ctrl+Z brings the draft back */
        if (!document.execCommand('insertText', false, d.text)) { box.value = d.text; box.dispatchEvent(new Event('input')); }
        const gap = box.value.search(/\[(?:fill in|اكتب هنا) ?:/i);
        if (gap >= 0) box.setSelectionRange(gap, box.value.indexOf(']', gap) + 1);
        else { box.setSelectionRange(0, 0); box.scrollTop = 0; }
        toast(fill.length ? `Brief ready. Still yours to fill in: ${fill.slice(0, 3).join(', ')}. Ctrl+Z brings your draft back.`
          : 'Brief ready. Review it, then send. Ctrl+Z brings your draft back.');
      } catch (e) { toast(e.message || 'Refinement failed. Your draft is unchanged.'); }
      finally { clearInterval(tick); btn.disabled = false; btn.classList.remove('busy'); btn.removeAttribute('aria-busy'); }
    };
    $('#stopBtn').onclick = () => { unqueue(); N.chat.stop(); };
    $('#addBtn').onclick = addMenu;
    $('#modelBtn').onclick = () => N.picker.open();
    $('#permBtn').onclick = permMenu;
    $('#micBtn').onclick = toggleMic;
    $('#fileInput').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
    loadDraft('new');
    paintPills();
  }

  N.composer = { init, use, loadModels, loadPermissions, setPermission, paintPills, say, hasDraft: cid => cid !== shown && book.has(cid) };
})();
