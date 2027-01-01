/* Boot, routing, header and keyboard shortcuts. */
(() => {
  const { $, $$, esc, store, api, state, toast, on, emit } = N;
  const app = $('#app');

  /* ---------- routes with back / forward ---------- */
  const trail = [{ route: 'chat', cid: null }];
  let at = 0, replaying = false;

  function record() {
    const now = { route: state.route, cid: state.route === 'chat' ? state.cid : null };
    const prev = trail[at];
    if (replaying || (prev.route === now.route && prev.cid === now.cid)) return paintNav();
    trail.splice(at + 1);
    trail.push(now);
    at = trail.length - 1;
    paintNav();
  }
  function paintNav() {
    $('[data-act="back"]').disabled = at === 0;
    $('[data-act="forward"]').disabled = at >= trail.length - 1;
  }
  async function travel(step) {
    const to = trail[at + step];
    if (!to) return;
    at += step;
    replaying = true;
    if (to.route !== 'chat') go(to.route);
    else if (to.cid) await N.chat.open(to.cid);
    else N.chat.reset();
    replaying = false;
    paintNav();
  }

  function go(route) {
    /* settings is a window over the current screen, not a page */
    if (route === 'settings') return N.settings.open();
    state.route = route;
    const isChat = route === 'chat';
    $('#viewChat').classList.toggle('on', isChat);
    $('#viewPage').classList.toggle('on', !isChat);
    $$('[data-route]').forEach(b => b.classList.toggle('on', b.dataset.route === route));
    if (!isChat) N.pages.show(route);
    $('#toBottom').hidden = true;
    N.sidebar.render(); crumbs(); record();
    if (innerWidth <= 700) app.classList.add('side-closed');
  }

  const TITLES = { tasks: 'Tasks', desktop: 'Desktop chats', automations: 'Automations', plugins: 'Plugins' };
  /* narrow = the chat column, not the window: a studio beside the chat squeezes it too */
  const stage = $('.stage');
  const isCompact = () => stage.classList.contains('compact');
  const STARTERS = [
    ['Plan a change', '/plan '],
    ['Check what changed', 'Review the uncommitted changes in this project and list any problems.'],
    ['Edit a video', 'I want to edit a video. First ask me which footage and which template to use.']
  ];
  function paintHome() {
    const box = $('#homeMore');
    const recent = [...state.conversations].sort((a, b) => b.updated - a.updated).slice(0, 3);
    box.innerHTML = (recent.length ? `<div class="home-recent"><h2>Continue where you left off</h2>${recent.map(c =>
      `<button data-cid="${esc(c.id)}" title="${esc(c.title || '')}"><span dir="auto">${esc(N.shortTitle(c.title))}</span><small>${N.age(c.updated)}</small></button>`).join('')}</div>` : '') +
      `<div class="home-starters">${STARTERS.map(([label], i) => `<button class="pill" data-start="${i}">${label}</button>`).join('')}</div>`;
  }
  $('#homeMore').onclick = e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.cid) return N.emit('open-conversation', b.dataset.cid);
    const box = $('#input');
    box.value = STARTERS[b.dataset.start][1];
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.focus();
  };

  function crumbs() {
    const conv = state.conversations.find(c => c.id === state.cid);
    const project = state.cid ? N.sidebar.projectOf(state.cid) : state.project;
    const title = state.route !== 'chat' ? TITLES[state.route] : conv ? conv.title : state.cid ? 'Conversation' : 'New Conversation';
    $('#crumbs').innerHTML = (state.route === 'chat' && project ? `<span class="proj">${esc(project)}</span><span class="sep">/</span>` : '') + `<span class="title" dir="auto" title="${esc(title)}">${esc(state.route === 'chat' && conv ? N.shortTitle(title) : title)}</span>`;
    $('#moreBtn').hidden = !(state.route === 'chat' && state.cid) && !isCompact();
    document.title = state.route === 'chat' && conv ? `${N.shortTitle(conv.title)} — Orion` : 'Orion';
    paintHome();
    record();
  }

  function newConversation() { N.chat.reset(); if (innerWidth <= 700) app.classList.add('side-closed'); }

  function toggleSidebar() {
    const closed = app.classList.toggle('side-closed');
    if (innerWidth > 700) store.set('orion.sideClosed', closed ? '1' : '0');
  }

  const ACTIONS = {
    toggleSidebar, newConversation,
    back: () => travel(-1), forward: () => travel(1),
    search: () => N.pages.search(),
    panel: () => N.panel.toggle(),
    overview: () => N.panel.overviewCard($('[data-act="overview"]'))
  };

  document.addEventListener('click', e => {
    const a = e.target.closest('[data-act]');
    if (a && ACTIONS[a.dataset.act]) ACTIONS[a.dataset.act]();
    const r = e.target.closest('[data-route]');
    if (r) go(r.dataset.route);
  });

  document.addEventListener('keydown', e => {
    const mod = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    if (mod && e.altKey && k === 'b') { e.preventDefault(); N.panel.toggle(); }
    else if (mod && k === 'b') { e.preventDefault(); toggleSidebar(); }
    else if (mod && k === ',') { e.preventDefault(); N.settings.open(); }
    else if (mod && k === '/') { e.preventDefault(); N.picker.open(); }
    else if (mod && k === 'k') { e.preventDefault(); N.pages.search(); }
    else if (mod && e.shiftKey && k === 'o') { e.preventDefault(); newConversation(); }
    else if (mod && e.shiftKey && k === 'l') { e.preventDefault(); N.settings.open('security'); }
    else if (e.key === 'Escape' && !e.defaultPrevented) {
      if ($('.menu:not(.leaving)')) N.closeMenu();
      else if (N.picker.isOpen()) N.picker.close();
      else if ($('.scrim:not(.leaving)')) N.dismiss($('.scrim'));
      else if (state.run && state.run.cid === state.cid) N.chat.stop();
    }
  });

  /* in a narrow column the top-bar tools move into this menu */
  const tools = () => [...$$('.top-right .tool'), $('#cuPill'), $('#secPill'), $('.top-right [data-act="overview"]')]
    .map(b => ({ label: b.getAttribute('aria-label'), run: () => b.click() }));
  new ResizeObserver(([e]) => {
    const compact = e.contentRect.width < 600;
    if (compact === isCompact()) return;
    stage.classList.toggle('compact', compact);
    crumbs();
  }).observe(stage);
  const chatItems = () => [
    { label: 'Fork conversation', icon: 'fork', run: () => N.chat.fork() },
    { label: 'Compact conversation', icon: 'doc', run: async () => {
      try { await api.post(`/api/conversations/${encodeURIComponent(state.cid)}/compact`, { model: state.model }); await N.chat.open(state.cid); toast('Conversation compacted'); }
      catch (e) { toast(e.message); }
    } },
    'sep',
    { label: 'Delete conversation', icon: 'trash', run: () => {
      const cid = state.cid;
      N.confirmBox('Delete conversation?', 'Its messages will be removed. This cannot be undone.', 'Delete', async () => {
        try { await api.del('/api/conversations/' + encodeURIComponent(cid)); N.chat.reset(); emit('chat-deleted', cid); await N.sidebar.refresh(); }
        catch (e) { toast(e.message); }
      });
    } }
  ];
  $('#moreBtn').onclick = () => {
    const chat = state.route === 'chat' && state.cid ? chatItems() : [];
    N.menu($('#moreBtn'), isCompact() ? [...tools(), ...(chat.length ? ['sep', ...chat] : [])] : chat);
  };

  $('#appMenuBtn').onclick = () => N.menu($('#appMenuBtn'), [
    { label: 'New Conversation', icon: 'plus', run: newConversation },
    { label: 'Search Conversations', icon: 'search', run: () => N.pages.search() },
    { label: 'Toggle Side Panel', icon: 'panel', run: () => N.panel.toggle() },
    { label: 'Tasks', icon: 'tasks', run: () => go('tasks') },
    { label: 'Desktop chats', icon: 'chat', run: () => go('desktop') },
    'sep',
    { label: 'Settings', icon: 'gear', run: () => go('settings') },
    { label: 'Reload', icon: 'refresh', run: () => location.reload() }
  ]);

  let _cuActive = false;
  async function refreshSecurityPill() {
    const pill = $('#secPill');
    const cu = $('#cuPill');
    try {
      const s = await api.get('/api/security/status');
      const p = s.policy || {};
      if (pill) {
        const label = p.lockdown ? 'LOCKDOWN' : p.offline_mode ? 'Offline' : 'Protected';
        const span = $('span', pill);
        if (span) span.textContent = label;
        pill.style.color = p.lockdown ? '#f87171' : p.offline_mode ? '#fbbf24' : '';
        pill.title = `Security Center: ${label} (Ctrl+Shift+L)`;
      }
      if (cu) {
        const rem = Number(p.desktop_unlocked_remaining_s || 0);
        _cuActive = !p.lockdown && (!!p.desktop_control_enabled || rem > 0);
        const span = $('span', cu);
        if (span) span.textContent = _cuActive ? (p.desktop_control_enabled ? 'Computer Use · ON' : `Computer Use · ${Math.ceil(rem / 60)}m`) : 'Computer Use';
        cu.classList.toggle('on', _cuActive);
        cu.style.color = _cuActive ? '#34d399' : '';
        cu.style.background = _cuActive ? 'rgba(52,211,153,0.14)' : '';
        cu.title = _cuActive ? 'Computer Use is ON — click to stop immediately (or move mouse to top-left corner)' : 'Enable Computer Use for 5 minutes';
      }
    } catch { /* ignore when offline */ }
  }
  const _secPill = $('#secPill');
  if (_secPill) _secPill.onclick = () => N.settings.open('security');
  const _cuPill = $('#cuPill');
  if (_cuPill) {
    _cuPill.onclick = async () => {
      if (_cuActive) {
        await api.post('/api/security/desktop-lock', {});
        toast('Computer Use stopped');
        refreshSecurityPill();
      } else {
        N.confirmBox(
          'Enable Computer Use for 5 minutes?',
          'Orion will be able to see screenshots, move the mouse, click, type, and focus windows. Click this pill again or move your mouse to the top-left corner (0,0) to stop instantly.',
          'Enable (5 min)',
          async () => {
            await api.post('/api/security/desktop-unlock', { seconds: 300 });
            toast('Computer Use enabled for 5 minutes');
            refreshSecurityPill();
          }
        );
      }
    };
  }
  on('security-changed', refreshSecurityPill);

  /* one short line for screen readers; the reply itself is not read out word by word */
  const tell = text => { $('#spoken').textContent = text; };
  on('task-start', () => tell('Orion is working'));
  on('run-activity', ({ ev }) => { if (ev === 'approval' || ev === 'question') tell('Orion needs your answer'); });
  on('run-ended', () => tell('Orion has finished'));

  on('route', go);
  on('crumbs', crumbs);

  (async function boot() {
    N.pages.applyTheme(store.get('orion.theme', 'dark'));
    N.paintIcons();
    if (innerWidth <= 700 || store.get('orion.sideClosed', '0') === '1') app.classList.add('side-closed');
    // a window made narrow later closes the sidebar too; widening restores the saved choice
    matchMedia('(max-width:700px)').addEventListener('change', e =>
      app.classList.toggle('side-closed', e.matches || store.get('orion.sideClosed', '0') === '1'));
    N.chat.initScroll();
    N.composer.init();
    N.panel.init();
    $('#viewChat').classList.add('is-home');
    crumbs(); paintNav();
    try {
      const auth = await api.get('/api/auth/status');
      const first = String(auth.user?.name || '').split(' ')[0];
      if (first) $('#greeting').textContent = `Hey ${first}, what should we build today?`;
      if (auth.auth_required && !auth.authenticated) return N.pages.gate(false);
    } catch { toast('Cannot reach the Orion backend'); }
    await Promise.allSettled([N.sidebar.refresh(), N.composer.loadModels(), N.composer.loadPermissions(), refreshSecurityPill()]);
    $('#input').focus();
  })();
})();
