/* Sidebar: projects, their conversations, and unfiled conversations. */
(() => {
  const { $, esc, h, store, api, state, toast, age, emit, on } = N;

  /* Projects come from the server plus names kept locally; a conversation's project is tagged locally. */
  const localProjects = () => store.json('nix.projects', []).filter(x => typeof x === 'string' && x);
  const tags = () => store.json('nix.convProjects', {});
  const projects = () => [...new Set([...state.serverProjects.map(p => p.name), ...localProjects()])];
  const closed = new Set(store.json('nix.closedProjects', []));

  function tag(cid, name) {
    if (!cid || !name) return;
    const t = tags(); t[cid] = name; store.setJson('nix.convProjects', t);
  }

  function setProject(name) {
    state.project = name || '';
    store.set('nix.project', state.project);
    render(); emit('crumbs');
  }

  /* Only rows that appear after the first paint animate in; re-renders stay still. */
  const seen = new Set();
  let painted = false;

  function convRow(c, flat) {
    const running = state.run && state.run.cid === c.id;
    const row = h(`<div class="row conv${flat ? ' flat' : ''}${c.id === state.cid && state.route === 'chat' ? ' on' : ''}" role="button" tabindex="0">
      <span>${esc(c.title || 'New Conversation')}</span>
      ${running ? '<b class="dot" title="Running"></b>' : `<small class="age">${age(c.updated)}</small>`}
      <button class="row-x" title="Delete conversation" aria-label="Delete conversation">${N.icon('trash')}</button></div>`);
    if (painted && !seen.has(c.id)) row.classList.add('fresh');
    seen.add(c.id);
    row.onclick = () => emit('open-conversation', c.id);
    row.onkeydown = e => { if (e.key === 'Enter') emit('open-conversation', c.id); };
    N.$('.row-x', row).onclick = e => { e.stopPropagation(); remove(c); };
    return row;
  }

  function remove(c) {
    N.confirmBox('Delete conversation?', `"${c.title || 'New Conversation'}" and its messages will be removed. This cannot be undone.`, 'Delete', async () => {
      try {
        await api.del('/api/conversations/' + encodeURIComponent(c.id));
        if (state.cid === c.id) emit('new-conversation');
        await refresh();
      } catch (e) { toast('Delete failed: ' + e.message); }
    });
  }

  function newProject() {
    const m = N.modal(`<h3>Create New Project</h3>
      <label class="field">Name<input id="npName" autocomplete="off"></label>
      <label class="field">Folder<input id="npPath" autocomplete="off" placeholder="." value="."></label>
      <div style="display:flex;justify-content:flex-end;gap:8px"><button class="btn" data-no>Cancel</button><button class="btn primary" data-yes>Create</button></div>`);
    $('[data-no]', m.el).onclick = m.close;
    $('[data-yes]', m.el).onclick = async () => {
      const name = $('#npName', m.el).value.trim();
      if (!name) return toast('Enter a project name');
      try {
        await api.post('/api/projects', { name, path: $('#npPath', m.el).value.trim() || '.' });
        store.setJson('nix.projects', [...new Set([...localProjects(), name])]);
        m.close(); await refresh(); setProject(name);
      } catch (e) { toast(e.message); }
    };
  }

  function render() {
    const box = $('#sideList');
    const top = box.scrollTop;
    const t = tags(), names = projects();
    const head = h('<div class="group-head"><span>Projects</span><button class="ibtn" title="Create New Project" aria-label="Create New Project"><i data-icon="plus"></i></button></div>');
    N.$('button', head).onclick = newProject;
    const frag = document.createDocumentFragment();
    frag.appendChild(head);
    names.forEach(name => {
      const open = !closed.has(name);
      const convs = state.conversations.filter(c => t[c.id] === name);
      const row = h(`<div class="row project" role="button" tabindex="0" aria-expanded="${open}">${N.icon(open && convs.length ? 'folderOpen' : 'folder')}<span>${esc(name)}</span>
        <button class="row-x" title="New Conversation in Project" aria-label="New Conversation in ${esc(name)}">${N.icon('plus')}</button></div>`);
      const add = N.$('.row-x', row);
      add.onclick = e => { e.stopPropagation(); closed.delete(name); setProject(name); emit('new-conversation'); };
      row.onkeydown = e => { if (e.target === row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); row.click(); } };
      row.onclick = () => {
        if (state.project === name) closed.has(name) ? closed.delete(name) : closed.add(name);
        else closed.delete(name);
        store.setJson('nix.closedProjects', [...closed]);
        setProject(name);
      };
      frag.appendChild(row);
      if (open) convs.forEach(c => frag.appendChild(convRow(c)));
    });
    const loose = state.conversations.filter(c => !names.includes(t[c.id]));
    frag.appendChild(h('<div class="group-head"><span>Conversations</span></div>'));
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
    if (!state.project) state.project = projects()[0] || '';
    render(); emit('crumbs');
  }

  on('conversations-changed', refresh);
  setInterval(() => { if (!document.hidden) render(); }, 60000);

  N.sidebar = { refresh, render, tag, projectOf: cid => tags()[cid] || '', setProject };
})();
