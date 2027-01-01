/* Sidebar: projects, their conversations, and unfiled conversations. */
(() => {
  const { $, esc, h, store, api, state, toast, age, emit, on } = N;

  /* Projects come from the server plus names kept locally; a conversation's project is tagged locally. */
  const localProjects = () => store.json('orion.projects', []).filter(x => typeof x === 'string' && x);
  const tags = () => store.json('orion.convProjects', {});
  const projects = () => [...new Set([...state.serverProjects.map(p => p.name), ...localProjects()])];
  const closed = new Set(store.json('orion.closedProjects', []));

  function tag(cid, name) {
    if (!cid || !name) return;
    const t = tags(); t[cid] = name; store.setJson('orion.convProjects', t);
  }

  function setProject(name) {
    state.project = name || '';
    store.set('orion.project', state.project);
    render(); emit('crumbs');
  }

  /* Only rows that appear after the first paint animate in; re-renders stay still. */
  const seen = new Set();
  let painted = false;

  /* Pinned chats (ids), and the list filter: 'all' | 'running' | 'unfiled'. Both are kept on this machine. */
  const pinned = () => store.json('orion.pinnedChats', []);
  const isPinned = cid => pinned().includes(cid);
  function togglePin(cid) {
    const p = pinned();
    store.setJson('orion.pinnedChats', p.includes(cid) ? p.filter(x => x !== cid) : [...p, cid]);
    render();
  }
  const filterOf = () => store.get('orion.sideFilter', 'all');

  function convRow(c, flat) {
    const running = state.run && state.run.cid === c.id;
    const pin = isPinned(c.id);
    const row = h(`<div class="row conv${flat ? ' flat' : ''}${c.id === state.cid && state.route === 'chat' ? ' on' : ''}" role="button" tabindex="0">
      <span dir="auto" title="${esc(c.title || '')}">${esc(N.shortTitle(c.title))}</span>
      ${running ? '<b class="dot" title="Running"></b>' : N.asks.all()[c.id] ? '<b class="dot wait" title="Waiting for your answer"></b>' : N.composer.hasDraft(c.id) ? '<small class="age" title="Has a message you have not sent">Draft</small>' : `<small class="age">${age(c.updated)}</small>`}
      <button class="row-x pin-x${pin ? ' on' : ''}" title="${pin ? 'Unpin chat' : 'Pin chat'}" aria-label="${pin ? 'Unpin chat' : 'Pin chat'}">${N.icon('pin')}</button>
      <button class="row-x" title="Delete conversation" aria-label="Delete conversation">${N.icon('trash')}</button>
      <button class="row-more" aria-label="Chat actions">${N.icon('more')}</button></div>`);
    if (painted && !seen.has(c.id)) row.classList.add('fresh');
    seen.add(c.id);
    row.onclick = () => emit('open-conversation', c.id);
    row.onkeydown = e => { if (e.target === row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); emit('open-conversation', c.id); } };
    /* right click, long press or the button shown on touch screens */
    const actions = anchor => N.menu(anchor, [
      { label: pin ? 'Unpin chat' : 'Pin chat', icon: 'pin', run: () => togglePin(c.id) },
      { label: 'Delete conversation', icon: 'trash', run: () => remove(c) }
    ]);
    row.oncontextmenu = e => { e.preventDefault(); actions(row); };
    N.$('.row-more', row).onclick = e => { e.stopPropagation(); actions(e.currentTarget); };
    N.$('.pin-x', row).onclick = e => { e.stopPropagation(); togglePin(c.id); };
    N.$('.row-x:not(.pin-x)', row).onclick = e => { e.stopPropagation(); remove(c); };
    return row;
  }

  /* Filter menu: narrows the chat lists; projects always stay visible. */
  function filterMenu(btn) {
    const cur = filterOf();
    N.menu(btn, [
      { label: 'All chats', icon: 'chat', checked: cur === 'all', run: () => { store.set('orion.sideFilter', 'all'); render(); } },
      { label: 'Running only', icon: 'sparkles', checked: cur === 'running', run: () => { store.set('orion.sideFilter', 'running'); render(); } },
      { label: 'Unfiled only', icon: 'folder', checked: cur === 'unfiled', run: () => { store.set('orion.sideFilter', 'unfiled'); render(); } }
    ]);
  }
  const passes = (c, names, t) => {
    const f = filterOf();
    if (f === 'running') return !!(state.run && state.run.cid === c.id);
    if (f === 'unfiled') return !names.includes(t[c.id]);
    return true;
  };

  function remove(c) {
    N.confirmBox('Delete conversation?', `"${c.title || 'New Conversation'}" and its messages will be removed. This cannot be undone.`, 'Delete', async () => {
      try {
        await api.del('/api/conversations/' + encodeURIComponent(c.id));
        if (state.cid === c.id) emit('new-conversation');
        emit('chat-deleted', c.id);
        await refresh();
      } catch (e) { toast('Delete failed: ' + e.message); }
    });
  }

  /* The system folder window. One at a time: a dialog reopened while it is still up waits for the same answer. */
  let picking = null;
  const pickFolder = start => picking ||= (async () => {
    let res;
    try {
      res = await fetch('/api/projects/pick', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(start ? { start } : {})
      });
    } catch { throw new Error('Orion did not answer. Check that it is running, then try again.'); }
    if (res.status === 401) emit('unauthorized');
    /* a server from before this feature has no such route */
    if (res.status === 404 || res.status === 405) throw new Error('Restart Orion to choose folders.');
    const d = await res.json().catch(() => ({}));
    if (!res.ok || d.ok === false) throw new Error(d.error || `Could not open the folder window (HTTP ${res.status}).`);
    return d.path || '';
  })().finally(() => { picking = null; });

  const baseOf = path => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const samePath = (a, b) => a.replace(/[\\/]+$/, '').toLowerCase() === b.replace(/[\\/]+$/, '').toLowerCase();

  /* Create Project: choose a folder in the computer's own window, or open one Orion already knows */
  function newProject(e) {
    const fromSidebar = !!e?.currentTarget;
    let folder = '', bare = false, typed = false, waiting = false, busy = false, error = '';
    const m = N.modal(`<div class="modal-head"><h3 id="npTitle">Create Project</h3><button class="ibtn" data-no title="Close" aria-label="Close">${N.icon('close')}</button></div>
      <div class="np-where" role="tablist" aria-label="Where the project is"><button role="tab" aria-selected="true" data-w="here">${N.icon('monitor')}This Computer</button><button role="tab" aria-selected="false" tabindex="-1" data-w="remote">${N.icon('cloud')}Remote</button></div>
      <div class="np-remote" hidden>Orion works on this computer only. Remote machines are not supported yet.</div>
      <div class="np-here"><div data-folder></div>
      <p class="np-error" role="alert"></p>
      <label class="field" hidden>Project name<input id="npName" autocomplete="off" maxlength="80"></label>
      <p class="note np-note"></p>
      <div class="np-recent" hidden><div class="np-label" id="npRecent">Recent folders</div><div class="np-rows" role="group" aria-labelledby="npRecent"></div></div>
      <div class="np-foot"><button class="np-quiet" data-bare>Create without a folder</button><button class="btn" data-yes>Create</button></div></div>`);
    const box = m.el.firstElementChild, at = s => $(s, box);
    box.classList.add('np');
    box.tabIndex = -1;
    box.setAttribute('aria-labelledby', 'npTitle');
    const slot = at('[data-folder]'), field = at('.field'), name = at('#npName'), ok = at('[data-yes]');
    const known = () => state.serverProjects.find(p => folder && samePath(p.path || '', folder));

    function open(project) {
      m.close();
      closed.delete(project); store.setJson('orion.closedProjects', [...closed]);
      setProject(project); emit('new-conversation');
    }

    function paint() {
      const held = slot.contains(document.activeElement);
      slot.replaceChildren(folder && !waiting
        ? h(`<div class="np-folder">${N.icon('folder')}<span title="${esc(folder)}"><b>${esc(baseOf(folder))}</b><small>${esc(folder)}</small></span><button class="btn" data-pick>Change</button></div>`)
        : h(`<button class="np-pick${waiting ? ' waiting' : ''}" data-pick aria-disabled="${waiting}">${waiting ? '<i class="np-spin"></i>' : N.icon('folderPlus')}<span role="status"><b>${waiting ? 'Waiting for you to choose…' : 'Choose a folder'}</b><small>${waiting ? 'The folder window may be behind this one. Check your taskbar.' : 'Orion starts and saves its work there.'}</small></span></button>`));
      const pick = $('[data-pick]', slot), same = known();
      pick.onclick = choose;
      if (held) pick.focus();
      at('.np-error').textContent = error;
      field.hidden = !!same || !(folder || bare);
      ok.textContent = same ? 'Open' : 'Create';
      ok.disabled = busy || waiting || !(folder || bare);
      ok.classList.toggle('primary', !!folder || bare);
      at('.np-note').textContent = same ? `This folder is already the project "${same.name}".` : folder ? 'Chats in this project start and save their work in this folder.' : bare ? 'Without a folder, chats are only grouped under this name.' : '';
      at('[data-bare]').hidden = !!folder || bare;
      at('.np-recent').hidden = !!folder || bare || !at('.np-rows').children.length;
    }

    async function choose() {
      if (waiting || busy) return;
      waiting = true; error = '';
      paint();
      try {
        const path = await pickFolder(folder);
        if (path) {
          folder = path; bare = false;
          if (!typed) name.value = baseOf(path);
        }
        waiting = false; paint();
        if (path && box.isConnected && !m.el.inert) known() ? ok.focus() : (name.focus(), name.select());
      } catch (err) { error = err.message; waiting = false; paint(); }
    }

    async function create() {
      if (busy || waiting || !(folder || bare)) return;
      const same = known();
      if (same) return open(same.name);
      if (!name.value.trim()) { error = 'Enter a project name.'; paint(); return name.focus(); }
      busy = true; error = ''; paint();
      try {
        const d = await api.post('/api/projects', { name: name.value.trim(), path: folder || '.' });
        await refresh();
        open(d.project.name);
      } catch (err) { error = err.message; busy = false; paint(); }
    }

    state.serverProjects.filter(p => p.path && p.path !== '.').slice(0, 8).forEach(p => {
      const b = h(`<button class="np-row" title="${esc(p.path)}">${N.icon('folder')}<span><b>${esc(p.name)}</b><small>${esc(p.path)}</small></span><em>Open</em></button>`);
      b.onclick = () => { if (!busy) open(p.name); };
      at('.np-rows').appendChild(b);
    });

    const tabs = N.$$('[data-w]', box);
    const show = tab => {
      tabs.forEach(x => { x.setAttribute('aria-selected', x === tab); x.tabIndex = x === tab ? 0 : -1; });
      at('.np-remote').hidden = tab.dataset.w !== 'remote';
      at('.np-here').hidden = tab.dataset.w === 'remote';
    };
    tabs.forEach(t => {
      t.onclick = () => show(t);
      t.onkeydown = ev => {
        if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
        ev.preventDefault();
        const to = tabs.find(x => x !== t);
        show(to); to.focus();
      };
    });
    at('[data-bare]').onclick = () => { bare = true; error = ''; paint(); name.focus(); };
    at('[data-no]').onclick = m.close;
    ok.onclick = create;
    name.oninput = () => { typed = !!name.value.trim(); };
    name.onkeydown = ev => { if (ev.key === 'Enter' && !ev.isComposing) { ev.preventDefault(); create(); } };

    /* Tab stays inside the dialog */
    box.addEventListener('keydown', ev => {
      if (ev.key !== 'Tab') return;
      const stops = N.$$('button,input', box).filter(x => x.offsetParent && !x.disabled && x.tabIndex >= 0);
      const first = stops[0], last = stops[stops.length - 1], now = document.activeElement;
      if (ev.shiftKey ? now === first || now === box : now === last) { ev.preventDefault(); (ev.shiftKey ? last : first).focus(); }
    });
    /* Esc, a click outside and every button close through .leaving; the sidebar is redrawn meanwhile, so find the opener again */
    new MutationObserver((_, seen) => {
      if (!m.el.classList.contains('leaving')) return;
      seen.disconnect();
      const now = document.activeElement;
      if (now && now !== document.body && !m.el.contains(now)) return;
      (fromSidebar ? $('#sideList .group-head button') : $('#homebar [data-h="project"]'))?.focus();
    }).observe(m.el, { attributes: true, attributeFilter: ['class'] });

    paint();
    $('[data-pick]', slot).focus();
    if (picking) choose();
  }
  const folderOf = name => { const p = state.serverProjects.find(x => x.name === name)?.path || ''; return p === '.' ? '' : p; };
  /* the project of the chat in view, or the one a new chat would start in */
  const active = () => state.cid ? tags()[state.cid] || '' : state.project;

  function render() {
    const box = $('#sideList');
    const top = box.scrollTop;
    const t = tags(), names = projects();
    const pins = pinned();
    const frag = document.createDocumentFragment();

    /* 1. Pinned chats, across every project */
    const pinnedConvs = state.conversations.filter(c => pins.includes(c.id) && passes(c, names, t));
    if (pinnedConvs.length) {
      frag.appendChild(h(`<div class="group-head"><span>Pinned</span><span class="count">${pinnedConvs.length}</span></div>`));
      pinnedConvs.forEach(c => frag.appendChild(convRow(c)));
    }

    /* 2. Projects, each with its chats (pinned chats stay in the Pinned group) */
    const head = h('<div class="group-head"><span>Projects</span><button class="ibtn" title="Create New Project" aria-label="Create New Project"><i data-icon="folderPlus"></i></button></div>');
    N.$('button', head).onclick = newProject;
    frag.appendChild(head);
    names.forEach(name => {
      const open = !closed.has(name);
      const convs = state.conversations.filter(c => t[c.id] === name && !pins.includes(c.id) && passes(c, names, t));
      const row = h(`<div class="row project" role="button" tabindex="0" aria-expanded="${open}" title="${esc(folderOf(name) || name)}">${N.icon(open && convs.length ? 'folderOpen' : 'folder')}<span>${esc(name)}</span>
        <button class="row-x" title="New Conversation in Project" aria-label="New Conversation in ${esc(name)}">${N.icon('plus')}</button></div>`);
      const add = N.$('.row-x', row);
      add.onclick = e => { e.stopPropagation(); closed.delete(name); setProject(name); emit('new-conversation'); };
      row.onkeydown = e => { if (e.target === row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); row.click(); } };
      row.onclick = () => {
        if (state.project === name) closed.has(name) ? closed.delete(name) : closed.add(name);
        else closed.delete(name);
        store.setJson('orion.closedProjects', [...closed]);
        setProject(name);
      };
      frag.appendChild(row);
      if (open) convs.forEach(c => frag.appendChild(convRow(c)));
    });
    /* 3. Unfiled chats, with the filter menu */
    const loose = state.conversations.filter(c => !names.includes(t[c.id]) && !pins.includes(c.id) && passes(c, names, t));
    const fHead = h(`<div class="group-head"><span>Conversations</span><button class="ibtn${filterOf() !== 'all' ? ' on' : ''}" title="Filter chats" aria-label="Filter chats">${N.icon('filter')}</button></div>`);
    N.$('button', fHead).onclick = e => { e.stopPropagation(); filterMenu(e.currentTarget); };
    frag.appendChild(fHead);
    if (!loose.length) frag.appendChild(h('<div class="empty-note">No conversations yet</div>'));
    loose.forEach(c => frag.appendChild(convRow(c, true)));
    box.replaceChildren(frag);
    box.scrollTop = top;
    if (state.conversations.length) painted = true;
  }

  async function refresh() {
    const [c, p] = await Promise.allSettled([api.get('/api/conversations'), api.get('/api/projects')]);
    if (c.status === 'fulfilled') state.conversations = c.value.conversations || [];
    if (p.status === 'fulfilled') state.serverProjects = p.value.projects || [];
    /* an explicit "No Project" is kept; only a first visit picks one */
    if (!state.project && store.get('orion.project', null) === null) state.project = projects()[0] || '';
    render(); emit('crumbs');
  }

  on('conversations-changed', refresh);
  setInterval(() => { if (!document.hidden) render(); }, 60000);

  N.sidebar = { refresh, render, tag, projectOf: cid => tags()[cid] || '', setProject, projects, newProject, active, folderOf };
})();
