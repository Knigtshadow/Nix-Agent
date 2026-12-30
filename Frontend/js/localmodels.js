/* Settings > Local Models: the runtime, the models on this computer, and new ones from Hugging Face. */
(() => {
  const { $, $$, esc, h, store, api, state, toast } = N;
  const API = '/api/local-models/';
  const SPARE_GB = 1;   // left free on the disk after a download

  /* ---------- words and numbers ---------- */
  const num = v => (typeof v === 'number' && isFinite(v) ? v : null);
  const gb = v => num(v) === null ? 'Unknown' : v >= 100 ? `${Math.round(v)} GB` : v < 1 ? `${Math.max(1, Math.round(v * 1024))} MB` : `${+v.toFixed(1)} GB`;
  const bytes = v => typeof v === 'string' && !/^\d+$/.test(v) ? v : gb(Number(v) / 2 ** 30);
  const count = v => v >= 1e6 ? `${+(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${+(v / 1e3).toFixed(v < 1e4 ? 1 : 0)}K` : String(v || 0);
  const context = v => v >= 1024 ? `${Math.round(v / 1024)}K` : String(v);
  const clean = v => Math.max(0, Math.min(100, Number(v) || 0));
  const base = file => String(file || '').split(/[\\/]/).pop();
  const left = d => {
    const s = (d.total_bytes - d.downloaded_bytes) / (d.speed_mb_s * 1048576);
    if (!(s >= 0 && isFinite(s))) return '';
    return s < 60 ? 'less than a minute left' : s < 3600 ? `${Math.round(s / 60)} min left` : `${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60)} min left`;
  };
  const FIT = { gpu: 'Runs on graphics card', split: 'Fits, but slower', cpu: 'Runs on processor', no: 'Too large for this PC' };
  const moving = d => !!d && ['downloading', 'checking'].includes(d.status);
  const SOURCES = { orion: "Orion's own", lmstudio: "LM Studio's", system: "this computer's" };

  /* ---------- pieces ---------- */
  /* `key` lets a repaint put the keyboard focus back on the same button */
  const button = (key, label, run, { cls = '', about = '', off = false } = {}) => {
    const b = h(`<button type="button" class="btn sm ${cls}" data-k="${esc(key)}"${about ? ` aria-label="${esc(about)}"` : ''}${off ? ' disabled' : ''}>${esc(label)}</button>`);
    b.onclick = () => run(b);
    return b;
  };
  const failure = text => h(`<small class="lm-err" role="alert">${esc(text)}</small>`);
  const meter = (id, label) => h(`<div class="lm-prog" data-prog="${esc(id)}"><div class="lm-bar" role="progressbar" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100"><i></i></div><small></small></div>`);
  function setMeter(el, d) {
    const pct = clean(d.percent), bar = $('.lm-bar', el), checking = d.status === 'checking';
    const words = checking ? 'Checking the file…' : [`${Math.round(pct)}%`,
      d.total_bytes ? `${bytes(d.downloaded_bytes || 0)} of ${bytes(d.total_bytes)}` : '',
      d.speed_mb_s > 0 ? `${+Number(d.speed_mb_s).toFixed(1)} MB/s` : '', d.speed_mb_s > 0 && d.total_bytes ? left(d) : ''].filter(Boolean).join(' · ');
    bar.setAttribute('aria-valuenow', Math.round(pct));
    bar.setAttribute('aria-valuetext', words);
    bar.classList.toggle('checking', checking);
    bar.firstChild.style.width = pct + '%';
    $('small', el).textContent = words;
  }

  /* N.confirmBox replaces the open window. Settings is put back under it, so
     nothing on this page is lost while the question is up. */
  function ask(box, key, title, text, okLabel, run, danger) {
    if (!box.isConnected) return;
    const root = $('#modalRoot'), under = box.closest('.scrim'), page = box.closest('.set-page');
    const top = page?.scrollTop;
    N.confirmBox(title, text, okLabel, run);
    const dialog = $('.scrim', root), yes = $('[data-yes]', dialog);
    dialog.classList.add('lm-ask');
    if (!danger) { yes.classList.remove('danger'); yes.classList.add('primary'); }
    if (!under) return;
    under.classList.add('lm-under');
    under.inert = true;
    root.append(under);   // after the dialog: Esc closes the first window it finds
    if (page) page.scrollTop = top;
    const watch = new MutationObserver(() => {
      if (dialog.isConnected) return;
      watch.disconnect();
      under.inert = false;
      ($$('[data-k]', box).find(b => b.dataset.k === key && !b.disabled) || $('.set-close', under))?.focus({ preventScroll: true });
    });
    watch.observe(root, { childList: true });
  }

  /* ---------- the page ---------- */
  function render(box) {
    let st = null, stError = '', stSeq = 0, timer = 0;
    let found = null, findError = '', findSeq = 0, typing = 0, query = '';
    let loading = '';                       // the model being put into memory
    const busy = new Set(), errors = {};    // by button key
    const seen = {};                        // last status of each download, to announce changes

    const view = h(`<div class="lm">
      <h4 class="set-h">This computer</h4><div class="list-card" data-part="pc"></div>
      <h4 class="set-h">On this computer</h4><div class="list-card" data-part="mine"></div>
      <h4 class="set-h">Get models from Hugging Face</h4>
      <input class="input lm-search" type="search" placeholder="Search models, for example qwen coder" aria-label="Search Hugging Face models" autocomplete="off" spellcheck="false" maxlength="120">
      <h5 class="lm-sub"></h5><div class="list-card" data-part="find"></div>
      <p class="lm-sr" role="status" aria-live="polite"></p></div>`);
    box.appendChild(view);
    const part = name => $(`[data-part="${name}"]`, view);
    const say = text => { $('.lm-sr', view).textContent = text; };

    const sigs = {};
    /* Rebuild a part only when its shape changed; progress moves in place. */
    function paint(name, sig, build) {
      if (sigs[name] === sig) return;
      sigs[name] = sig;
      const el = part(name), key = el.contains(document.activeElement) ? document.activeElement.dataset.k : '';
      el.replaceChildren(...build());
      if (key) $$('[data-k]', el).find(b => b.dataset.k === key && !b.disabled)?.focus({ preventScroll: true });
    }
    const skeleton = n => Array.from({ length: n }, () => h('<div class="item-row lm-skel" aria-hidden="true"><div class="grow"><i></i><i></i></div><i></i></div>'));
    const problem = (text, retry, key) => {
      const r = h(`<div class="item-row lm-mid" role="alert"><div class="grow"><b>${esc(text)}</b></div></div>`);
      r.append(button(key, 'Retry', retry));
      return r;
    };
    const downloads = () => Object.entries(st?.downloads || {}).map(([id, d]) => ({ ...d, model_id: d.model_id || id }));
    const installedAs = file => (st?.installed_models || []).find(m => base(m.filename).toLowerCase() === base(file).toLowerCase());
    const runtimeBusy = () => ['downloading', 'checking'].includes(st?.runtime_install?.status);

    /* ---------- status and polling ---------- */
    const active = () => !!st && (downloads().some(moving) || runtimeBusy() || !!loading || (st.running && !st.ready));
    async function refresh() {
      const mine = ++stSeq;
      clearTimeout(timer);
      try {
        const next = await api.get(API + 'status');
        if (mine !== stSeq) return;
        st = next; stError = '';
      } catch (e) {
        if (mine !== stSeq) return;
        stError = e.message;
      }
      const ended = announce();
      paintAll();
      clearTimeout(timer);
      // one more look after something ended: the model list can lag a moment behind
      if (active() || ended) timer = setTimeout(() => box.isConnected && refresh(), 1000);
    }
    function announce() {
      if (!st) return false;
      let ended = false;
      const note = (id, status, words) => {
        if (seen[id] && seen[id] !== status && words[status]) { say(words[status]); ended = ended || status !== 'checking'; }
        seen[id] = status;
      };
      downloads().forEach(d => note('d:' + d.model_id, d.status, {
        checking: `Checking ${base(d.filename)}`, completed: `${base(d.filename)} is ready`, cancelled: 'Download cancelled', error: `Download failed. ${d.error || ''}`
      }));
      note('runtime', st.runtime_install?.status || 'idle', { completed: 'The runtime is installed', error: 'The runtime could not be installed' });
      if (ended) N.composer.loadModels();
      return ended;
    }
    /* Run one action: its button waits, an error stays next to it. */
    async function act(key, run) {
      if (busy.has(key)) return;
      busy.add(key); delete errors[key]; paintAll();
      try { await run(); } catch (e) { errors[key] = e.message; }
      busy.delete(key);
      paintAll();
      await refresh();
    }

    /* ---------- this computer ---------- */
    async function installRuntime() {
      let info = null;
      await act('runtime', async () => { info = await api.get(API + 'runtime'); });
      if (!info || errors.runtime) return;
      const size = info.size ? bytes(info.size) : 'unknown size';
      ask(box, 'runtime', 'Install the runtime?', `This downloads llama.cpp ${info.version || ''} (${size}) from ${info.source || 'github.com/ggml-org/llama.cpp'}. Orion uses it to run models on this computer.`,
        'Install', () => act('runtime', () => api.post(API + 'runtime/install', {})));
    }
    function paintPc() {
      if (!st) return paint('pc', stError ? 'e' + stError : 'skeleton', () => stError ? [problem(stError, () => { stError = ''; paintAll(); refresh(); }, 'retry-status')] : skeleton(2));
      const run = st.runtime_install || {}, going = runtimeBusy(), own = st.runtime_source === 'orion';
      const fault = errors.runtime || (run.status === 'error' && run.error) || '';
      paint('pc', JSON.stringify([st.gpu, st.vram_total_mib, st.ram_gb, st.free_disk_gb, st.installed, st.runtime_source, st.version, run.status, fault, st.last_error, busy.has('runtime')]), () => {
        const card = st.gpu && st.gpu !== 'CPU';
        const facts = [['Graphics card', card ? st.gpu : 'None found'], ['Graphics memory', card && st.vram_total_mib ? gb(Math.round(st.vram_total_mib / 102.4) / 10) : 'None'],
          ['Memory (RAM)', gb(st.ram_gb)], ['Free disk space', gb(st.free_disk_gb)]];
        const about = st.installed ? `Ready, using ${SOURCES[st.runtime_source] || 'a'} llama.cpp${st.version ? ' ' + st.version : ''}` : 'Not installed. Models need it to run.';
        const row = h(`<div class="item-row"><div class="grow"><b>Runtime</b><small>${esc(about)}</small></div></div>`);
        if (going) $('.grow', row).append(meter('runtime', 'Installing the runtime'));
        if (fault) $('.grow', row).append(failure(fault));
        if (!going && !(st.installed && own)) row.append(button('runtime', busy.has('runtime') ? 'Please wait…' : fault ? 'Try again' : st.installed ? "Get Orion's own copy" : 'Install runtime', installRuntime, { cls: st.installed ? 'lm-quiet' : 'primary', off: busy.has('runtime') }));
        const out = [h(`<dl class="lm-facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd title="${esc(v)}">${esc(v)}</dd></div>`).join('')}</dl>`), row];
        if (st.last_error) out.push(h(`<div class="item-row"><div class="grow"><b>Last problem</b><small class="lm-err">${esc(st.last_error)}</small></div></div>`));
        return out;
      });
      const bar = $('[data-prog="runtime"]', part('pc'));
      if (bar) setMeter(bar, run);
    }

    /* ---------- on this computer ---------- */
    async function useInChat(id) {
      if (!state.models.some(m => m.id === id)) await N.composer.loadModels();
      state.model = id;
      store.set('orion.model', id);
      N.composer.paintPills();
      toast('New messages will use this model');
      $('.set-close', box.closest('.scrim') || document)?.click();
    }
    const useButton = (id, name) => button('use:' + id, 'Use in chat', () => useInChat(id), { cls: 'primary', about: `Use ${name} in chat`, off: !st.installed });
    const load = id => {
      loading = id; say('Loading the model into memory');
      act('model:' + id, async () => { try { await api.post(API + 'start', { model_id: id }); say('The model is loaded'); } finally { loading = ''; } });
    };
    const remove = m => ask(box, 'del:' + m.id, 'Remove this model?', `This deletes ${base(m.filename)} (${gb(m.size_gb)}) from your computer. It cannot be undone.`, 'Remove', () => act('model:' + m.id, async () => {
      await api.post(API + 'delete', { model_id: m.id });
      (found || []).forEach(x => { if (base(x.file).toLowerCase() === base(m.filename).toLowerCase()) x.installed = false; });
      say('Model removed');
      await N.composer.loadModels();
    }), true);
    const cancel = d => act('get:' + d.repo + '|' + d.filename, () => api.post(API + 'cancel', { model_id: d.model_id }));
    const cancelButton = d => button('cancel:' + d.model_id, 'Cancel', () => cancel(d), { about: `Cancel the download of ${base(d.filename)}` });

    function modelRow(m) {
      const key = 'model:' + m.id, on = st.active_model === m.id;
      const wait = loading === m.id || (on && st.running && !st.ready), ready = on && st.ready && !wait;
      const row = h(`<div class="item-row lm-model"><div class="grow"><b>${esc(m.name || m.filename)}${wait ? '<span class="lm-tag">Loading…</span>' : ready ? '<span class="lm-tag ok">Loaded</span>' : ''}</b>
        <small title="${esc(m.path || m.filename)}">${esc([gb(m.size_gb), m.fit_text].filter(Boolean).join(' · '))}</small>${st.installed ? '' : '<small>Install the runtime above to use it.</small>'}</div><div class="lm-acts"></div></div>`);
      if (errors[key]) $('.grow', row).append(failure(errors[key]));
      const name = m.name || m.filename, off = busy.has(key) || wait;
      $('.lm-acts', row).append(useButton(m.id, name),
        ready ? button('load:' + m.id, 'Unload', () => act(key, async () => { await api.post(API + 'stop', {}); say('The model is unloaded'); }), { about: `Unload ${name}`, off })
          : button('load:' + m.id, 'Load', () => load(m.id), { about: `Load ${name} into memory`, off: off || !!loading || !st.installed }));
      if (m.removable) $('.lm-acts', row).append(button('del:' + m.id, 'Remove', () => remove(m), { cls: 'danger', about: `Remove ${name}`, off }));
      return row;
    }
    async function changeFolder() {
      await act('folder', async () => {
        const { path } = await api.post('/api/projects/pick', {});
        if (!path) return;
        await api.post(API + 'dir', { path });
        await N.composer.loadModels();
      });
    }
    function paintMine() {
      if (!st) return paint('mine', stError ? 'none' : 'skeleton', () => stError ? [h('<div class="item-row"><div class="grow"><small>The list appears once the check above works.</small></div></div>')] : skeleton(2));
      const list = st.installed_models || [];
      // downloads whose card is in the results below are shown there
      const others = downloads().filter(d => (moving(d) || d.status === 'error') && !(found || []).some(m => m.repo === d.repo && m.file === d.filename));
      paint('mine', JSON.stringify([list, st.active_model, st.running, st.ready, st.installed, st.models_dir, loading, [...busy], errors, others.map(d => [d.model_id, d.status, d.error])]), () => {
        const rows = list.map(modelRow);
        others.forEach(d => {
          const row = h(`<div class="item-row"><div class="grow"><b>${esc(base(d.filename))}</b></div></div>`);
          if (moving(d)) $('.grow', row).append(meter(d.model_id, `Downloading ${base(d.filename)}`));
          else $('.grow', row).append(failure(d.error || 'The download failed'));
          if (d.status === 'downloading') row.append(cancelButton(d));
          rows.push(row);
        });
        if (!rows.length) rows.push(h('<div class="item-row"><div class="grow"><b>No models yet</b><small>Pick one below to download it.</small></div></div>'));
        const folder = h(`<div class="item-row"><div class="grow"><b>Models folder</b><small class="lm-path" title="${esc(st.models_dir)}">${esc(st.models_dir || 'Not set')}</small></div></div>`);
        if (errors.folder) $('.grow', folder).append(failure(errors.folder));
        folder.append(button('folder', 'Change folder', changeFolder, { off: busy.has('folder') }));
        return [...rows, folder];
      });
      others.filter(moving).forEach(d => { const bar = $$('[data-prog]', part('mine')).find(e => e.dataset.prog === d.model_id); if (bar) setMeter(bar, d); });
    }

    /* ---------- Hugging Face ---------- */
    async function search() {
      clearTimeout(typing);
      const mine = ++findSeq;
      query = $('.lm-search', view).value.trim();
      found = null; findError = '';
      paintAll();
      let list = null, error = '';
      try { list = (await api.get(API + 'suggest' + (query ? '?q=' + encodeURIComponent(query) : ''))).models || []; }
      catch (e) { error = e.message; }
      if (mine !== findSeq || !view.isConnected) return;   // a newer search is on its way
      found = list; findError = error;
      if (list) say(list.length ? `${list.length} models found` : 'No models found');
      paintAll();
    }
    function blocked(m) {
      if (m.fit === 'no') return m.fit_text || 'Too large for this PC';
      const free = num(st?.free_disk_gb);
      return free !== null && m.size_gb + SPARE_GB > free ? `Not enough disk space: needs ${gb(m.size_gb + SPARE_GB)}, ${gb(free)} free` : '';
    }
    const download = m => {
      const key = 'get:' + m.repo + '|' + m.file;
      const free = num(st?.free_disk_gb);
      ask(box, key, 'Download this model?', `${base(m.file)} (${gb(m.size_gb)}) from huggingface.co/${m.repo}.${free === null ? '' : ` You have ${gb(free)} of free disk space.`}`,
        'Download', () => act(key, () => api.post(API + 'download', { repo: m.repo, file: m.file })));
    };
    function card(m, d) {
      const key = 'get:' + m.repo + '|' + m.file, have = installedAs(m.file), why = have || m.installed || moving(d) ? '' : blocked(m);
      const link = /^https:\/\/huggingface\.co\//.test(m.url || '') ? m.url : '';
      const facts = [m.publisher, gb(m.size_gb), m.context ? `${context(m.context)} context` : '', `${count(m.downloads)} downloads`].filter(Boolean).map(esc).join(' · ');
      const row = h(`<div class="item-row lm-card" role="listitem"><div class="grow"><b>${esc(m.name)}</b><small>${facts}</small>
        <div class="lm-tags"><span class="lm-tag ${m.fit === 'gpu' ? 'ok' : m.fit === 'split' ? 'warn' : m.fit === 'no' ? 'bad' : ''}" title="${esc(m.fit_text)}">${esc(FIT[m.fit] || m.fit_text)}</span>${m.tools ? '<span class="lm-tag" title="Can read files, run commands and use other tools">Uses tools</span>' : ''}${
        link ? `<a href="${esc(link)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(m.name)} on Hugging Face, opens in a new tab">View page${N.icon('external')}</a>` : ''}</div></div><div class="lm-acts"></div></div>`);
      const grow = $('.grow', row), acts = $('.lm-acts', row);
      const fault = errors[key] || (d?.status === 'error' ? d.error || 'The download failed' : '');
      if (moving(d)) {
        grow.append(meter(d.model_id, `Downloading ${m.name}`));
        if (d.status === 'downloading') acts.append(cancelButton(d));
      } else if (have) acts.append(useButton(have.id, m.name));
      else if (m.installed) acts.append(h('<span class="lm-tag ok">Installed</span>'));
      else {
        if (why && m.fit !== 'no') grow.append(h(`<small class="lm-why">${esc(why)}</small>`));
        acts.append(button(key, busy.has(key) ? 'Starting…' : fault ? 'Try again' : 'Download', () => download(m), { about: `${fault ? 'Try again to download' : 'Download'} ${m.name}, ${gb(m.size_gb)}`, off: !!why || busy.has(key) }));
      }
      if (fault && !moving(d) && !have) grow.append(failure(fault));
      return row;
    }
    function paintFind() {
      const el = part('find');
      $('.lm-sub', view).textContent = query ? `Results for “${query}”` : 'Recommended for this PC';
      el.setAttribute('aria-busy', !found && !findError);
      if (found?.length) el.setAttribute('role', 'list'); else el.removeAttribute('role');
      if (findError) return paint('find', 'e' + findError, () => [problem(findError, search, 'retry-find')]);
      if (!found) return paint('find', 'skeleton', () => skeleton(4));
      if (!found.length) return paint('find', 'empty' + query, () => [query
        ? h('<div class="item-row"><div class="grow"><b>No models found</b><small>Try fewer or different words.</small></div></div>')
        : problem('No recommendations right now', search, 'retry-find')]);
      const all = downloads(), of = m => all.find(d => d.repo === m.repo && d.filename === m.file);
      paint('find', JSON.stringify([found, st?.installed, st?.free_disk_gb, found.map(m => { const d = of(m); return [d?.status, d?.error, installedAs(m.file)?.id]; }), [...busy], errors]), () => found.map(m => card(m, of(m))));
      found.forEach(m => { const d = of(m), bar = moving(d) && $$('[data-prog]', el).find(e => e.dataset.prog === d.model_id); if (bar) setMeter(bar, d); });
    }

    const paintAll = () => { paintPc(); paintMine(); paintFind(); };
    const input = $('.lm-search', view);
    input.oninput = () => { clearTimeout(typing); typing = setTimeout(() => input.value.trim() !== query && search(), 400); };
    input.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); search(); } };
    paintAll();
    refresh();
    // Settings puts this page in the window right after render returns
    setTimeout(search);
  }

  function open() {
    const tab = $('.scrim:not(.leaving) .set-list [data-key="local-models"]');
    if (tab) tab.click(); else N.settings.open('local-models');
  }

  N.localModels = { render, open };
})();
