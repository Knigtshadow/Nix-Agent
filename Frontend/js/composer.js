/* Composer: text, attachments, @ mentions, / commands, model + permission pickers, voice, send. */
(() => {
  const { $, esc, h, store, api, state, toast, menu, closeMenu, on } = N;
  const input = () => $('#input');
  let queued = null;

  /* ---------- models and permissions ---------- */
  const current = () => state.models.find(m => m.id === state.model);

  function paintPills() {
    const m = current();
    const name = m ? N.modelNames.baseName(m) : (state.models.length ? state.model || 'Select model' : 'No models');
    /* a variant id fixes the level; keep the request in step with the label */
    if (m && N.modelNames.idEffort(m)) state.effort = N.modelNames.idEffort(m);
    const efforts = (m && m.efforts) || [];
    $('#modelBtn').innerHTML = `<span class="mp-vendor ${/claude/i.test(name) ? 'v-claude' : /gemini/i.test(name) ? 'v-gemini' : /gpt/i.test(name) ? 'v-gpt' : 'v-other'}"></span><span class="name">${esc(name)}</span>${efforts.length ? `<span class="sub">${esc(state.effort)}</span>` : ''}${N.icon('chevDown')}`;
    const perm = state.permModes.find(p => p.id === state.permMode);
    $('#permBtn').innerHTML = `${N.icon('shield')}<span class="name">${esc(perm ? perm.label : state.permMode)}</span>${N.icon('chevDown')}`;
  }

  async function loadModels() {
    try {
      const d = await api.get('/api/models');
      state.models = d.models || [];
      const ids = state.models.map(m => m.id);
      if (!ids.includes(state.model)) state.model = d.default_model || d.default || ids[0] || '';
    } catch { state.models = []; }
    paintPills();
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

  /* ---------- attachments ---------- */
  function paintChips() {
    const box = $('#attachChips');
    box.replaceChildren(...state.attachments.map((path, i) => {
      const c = h(`<span class="chip"><span title="${esc(path)}">${esc(path.split(/[\\/]/).pop())}</span><button class="row-x" aria-label="Remove" style="display:grid">${N.icon('close')}</button></span>`);
      $('button', c).onclick = () => { state.attachments.splice(i, 1); paintChips(); sync(); };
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
    { label: 'Mention a workspace file', icon: 'at', run: () => insert('@') },
    { label: 'Actions', icon: 'terminal', run: () => { const t = input(); t.value = '/'; t.focus(); onInput(); } }
  ]);

  function insert(text) {
    const t = input();
    t.focus();
    t.setRangeText((t.value && !/\s$/.test(t.value.slice(0, t.selectionStart)) ? ' ' : '') + text, t.selectionStart, t.selectionEnd, 'end');
    onInput();
  }

  /* ---------- @ and / suggestions ---------- */
  const COMMANDS = [
    ['/boost', 'Multi-pass attempt, challenge and verify'],
    ['/plan', 'Plan before changing anything'],
    ['/learn', 'Save a durable rule for this workspace']
  ];
  let files = null, suggest = null;

  async function updateSuggestions() {
    const t = input();
    const before = t.value.slice(0, t.selectionStart);
    let m, list = [];
    if ((m = before.match(/^\/(\w*)$/))) {
      list = COMMANDS.filter(c => c[0].startsWith('/' + m[1])).map(c => ({ label: c[0], hint: c[1], run: () => { t.value = c[0] + ' '; t.focus(); sync(); } }));
    } else if ((m = before.match(/(?:^|\s)@([^\s@]*)$/))) {
      if (!files) { try { files = (await api.get('/api/files')).files || []; } catch { files = []; } }
      const q = m[1].toLowerCase(), start = before.length - m[1].length - 1;
      list = files.filter(f => f.toLowerCase().includes(q)).slice(0, 8).map(f => ({
        label: f.split('/').pop(), hint: f,
        run: () => { t.setRangeText('', start, t.selectionStart, 'end'); attach(f); t.focus(); sync(); }
      }));
    }
    if (!list.length) { if (suggest) closeMenu(); suggest = null; return; }
    const el = menu($('#composer'), list, { replace: true });
    suggest = el && { el, items: list, i: 0 };
    el?.firstElementChild.classList.add('hl');
  }

  /* ---------- send ---------- */
  function sync() {
    const running = !!state.run;
    $('#sendBtn').disabled = !input().value.trim() && !state.attachments.length;
    $('#stopBtn').hidden = !(running && state.run.cid === state.cid);
    const q = $('#queued');
    q.replaceChildren();
    if (queued) {
      const el = h(`<div class="queued"><span>Queued: ${esc(queued.text)}</span><button class="row-x" style="display:grid" aria-label="Remove queued message">${N.icon('close')}</button></div>`);
      $('button', el).onclick = () => { queued = null; sync(); };
      q.appendChild(el);
    }
  }

  function grow() {
    const t = input();
    t.style.height = 'auto';
    t.style.height = Math.min(t.scrollHeight, 220) + 'px';
  }

  function onInput() { grow(); sync(); updateSuggestions(); }

  function dispatch(text, attachments) {
    const turbo = state.permMode === 'turbo' || state.permMode === 'auto';
    N.chat.send({
      conversation_id: state.cid, message: text,
      model: state.model, engine: state.engine, effort: state.effort, profile: 'pro',
      preset: turbo ? 'turbo' : 'review', perm_mode: state.permMode, auto_approve: turbo,
      context_files: attachments
    }, attachments);
  }

  function submit() {
    const t = input();
    const attachments = [...state.attachments];
    const text = t.value.trim() || (attachments.length ? 'Look at the attached files.' : '');
    if (!text) return;
    if (state.run) {
      if (state.run.cid !== state.cid) return toast('Another conversation is still running');
      queued = { text, attachments, cid: state.cid };
    } else dispatch(text, attachments);
    t.value = ''; state.attachments = [];
    closeMenu(); suggest = null; paintChips(); grow(); sync();
  }

  on('run-ended', cid => {
    if (!queued) return sync();
    const next = queued;
    queued = null;
    if (next.cid === state.cid || next.cid === null) dispatch(next.text, next.attachments);
    else { input().value = next.text; grow(); }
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
          [...suggest.el.children].forEach((c, i) => c.classList.toggle('hl', i === suggest.i));
          return;
        }
        if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); const it = suggest.items[suggest.i]; closeMenu(); suggest = null; it.run(); return; }
        if (e.key === 'Escape') { e.preventDefault(); closeMenu(); suggest = null; return; }
      }
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
    });
    t.addEventListener('paste', e => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); upload(f); } });
    box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('drag'); });
    box.addEventListener('dragleave', () => box.classList.remove('drag'));
    box.addEventListener('drop', e => { e.preventDefault(); box.classList.remove('drag'); upload([...e.dataTransfer.files]); });
    $('#sendBtn').onclick = submit;
    $('#stopBtn').onclick = () => { queued = null; N.chat.stop(); };
    $('#addBtn').onclick = addMenu;
    $('#modelBtn').onclick = () => N.picker.open();
    $('#permBtn').onclick = permMenu;
    $('#micBtn').onclick = toggleMic;
    $('#fileInput').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
    paintPills(); sync();
  }

  N.composer = { init, loadModels, loadPermissions, setPermission, paintPills };
})();
