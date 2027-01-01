/* What "@" and "/" can call: plugins, skills, rules, past chats. The server lists them (tools/mentions.py)
   and turns "@Name" in a message into instructions; this file draws them. */
(() => {
  const { $, esc, h, api, state } = N;
  let data = null, asked = 0, names = null;

  /* our own marks for the plugins that ship with Orion */
  const OWN = {
    swarm: 'M12 3.2l3.4 2v3.900L12 11 8.6 9.100V5.200zM7.6 12.200l3.4 2v3.900l-3.400 1.900-3.400-1.900v-3.900zM16.4 12.200l3.4 2v3.900l-3.400 1.900-3.400-1.900v-3.900z',
    code_assistant: 'M8.5 7L3.500 12l5 5M15.5 7l5 5-5 5', security_audit: 'M12 3l7 2.700V11c0 4.600-2.900 8.300-7 10-4.100-1.700-7-5.400-7-10V5.700zM9 11.800l2.200 2.200 4-4.200',
    data_ingest: 'M12 3v10M8 9.500l4 4 4-4M4.500 15v4.500h15V15', nous_keepalive: 'M3.500 12h4l2-5.500 4.500 11 2-5.500h4.500'
  };
  const hueOf = name => [...String(name)].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7);

  /* A plugin's own logo, our mark, or its initial in a colour made from its name. */
  function icon(p, big) {
    const letter = (String(p.name || p.slug).replace(/^[^a-z0-9]+/i, '')[0] || '?').toUpperCase();
    const el = h(`<span class="pic${big ? ' big' : ''}" style="--hue:${hueOf(p.name || p.slug)}" aria-hidden="true"></span>`);
    const own = OWN[p.slug || p.id];
    const plain = () => { el.classList.remove('has'); el.innerHTML = own ? `<svg class="ic" viewBox="0 0 24 24"><path d="${own}"/></svg>` : esc(letter); };
    if (!p.logo) { plain(); return el; }
    el.classList.add('has');
    const img = new Image();
    img.alt = ''; img.loading = 'lazy'; img.decoding = 'async'; img.referrerPolicy = 'no-referrer';
    img.onerror = plain;
    img.src = p.logo;
    el.appendChild(img);
    return el;
  }

  async function load(fresh) {
    if (data && !fresh && Date.now() - asked < 120000) return data;
    asked = Date.now();
    try { data = await api.get('/api/mentions'); names = null; } catch { data = data || { plugins: [], commands: [], rules: [], servers: [] }; }
    N.emit('mentions');
    return data;
  }
  const plugin = key => (data ? data.plugins : []).find(p => p.slug === key || p.id === key || p.name.toLowerCase() === String(key).toLowerCase());

  /* "@Swarm" in a sent message becomes a small mark with its icon */
  function decorate(el) {
    if (!data || !el.textContent.includes('@')) return;
    names = names || new RegExp('(^|[^\\w@./])@(' + [...data.plugins].sort((a, b) => b.name.length - a.name.length)
      .map(p => p.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?![\\w-])', 'i');
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (let node of nodes) {
      for (let m; (m = names.exec(node.data));) {
        const at = node.splitText(m.index + m[1].length);
        node = at.splitText(m[2].length + 1);
        const p = plugin(m[2]), chip = h('<span class="called"></span>');
        chip.append(icon(p), p.name);
        at.replaceWith(chip);
      }
    }
  }

  /* ---------- the menu above the message box ---------- */
  const rank = (name, q) => { const n = name.toLowerCase(), i = n.indexOf(q); return i < 0 ? -1 : i === 0 ? 0 : /[\s:_-]/.test(n[i - 1]) ? 1 : 2; };
  const find = (list, q, limit = 60) => q ? list.map(x => [rank(x.name, q), x]).filter(([r]) => r >= 0).sort((a, b) => a[0] - b[0]).slice(0, limit).map(([, x]) => x) : list.slice(0, limit);

  /* "@": what to show for the words typed so far. `scope` is a section the user stepped into. */
  async function at(q, scope, files, pick) {
    const d = await load();
    const chats = () => state.conversations.map(c => ({ ...c, name: c.title || 'Untitled' }));
    const rules = list => list.map(r => ({ label: r.name, iconName: 'doc', run: () => pick({ kind: 'rule', id: r.id, label: r.name }) }));
    const talk = list => list.map(c => ({ label: c.name, iconName: 'chat', run: () => pick({ kind: 'conversation', id: c.id, label: c.name }) }));
    if (scope === 'rules') return [{ head: 'Rules' }, ...rules(find(d.rules, q))];
    if (scope === 'chats') return [{ head: 'Conversations' }, ...talk(find(chats(), q, 30))];
    const out = [];
    if (!q) out.push({ head: 'Browse' },
      { label: 'Rules', hint: 'Browse rules', iconName: 'doc', stay: 'rules' }, { label: 'Conversation', hint: 'Search conversations', iconName: 'chat', stay: 'chats' });
    const plugins = find(d.plugins, q);
    if (plugins.length) out.push({ head: 'Plugins' }, ...plugins.map(p => ({ label: p.name, hint: p.description, iconEl: icon(p), run: () => pick({ kind: 'plugin', id: p.slug, label: p.name }) })));
    const servers = q ? find(d.servers, q, 4) : [];
    if (servers.length) out.push({ head: 'Tool servers' }, ...servers.map(s => ({ label: s.name, hint: s.description, iconName: 'terminal', run: () => pick({ kind: 'server', id: s.id, label: s.name }) })));
    const hits = files.map(f => ({ name: f.split('/').pop(), path: f })).filter(f => !q || f.path.toLowerCase().includes(q))
      .sort((a, b) => q ? (rank(a.name, q) + 9) % 9 - (rank(b.name, q) + 9) % 9 : 0).slice(0, 8);
    if (hits.length) out.push({ head: 'Files' }, ...hits.map(f => ({ label: f.name, hint: f.path.slice(0, -f.name.length - 1), iconHtml: N.fileIcon(f.name), run: () => pick({ kind: 'file', id: f.path, label: f.name }) })));
    const past = q ? find(chats(), q, 4) : [];
    if (past.length) out.push({ head: 'Conversations' }, ...talk(past));
    return out;
  }

  /* "/": commands first, then every installed skill */
  async function slash(q, pick) {
    const d = await load();
    const list = [{ name: 'btw', hint: 'Ask a quick question without interrupting the main conversation', kind: 'side' }, ...d.commands];
    return find(list, q, 80).map(c => ({ label: c.name, hint: c.hint, iconEl: c.plugin && plugin(c.plugin) ? icon(plugin(c.plugin)) : null,
      iconName: c.kind === 'side' ? 'chat' : c.kind === 'command' ? 'terminal' : 'doc', run: () => pick(c) }));
  }

  function draw(items, q) {
    const el = h('<div class="menu suggest" role="listbox"></div>');
    items.forEach(it => {
      if (it.head) { el.appendChild(h(`<div class="head">${esc(it.head)}</div>`)); return; }
      const i = q ? it.label.toLowerCase().indexOf(q) : -1;
      const label = i < 0 ? esc(it.label) : `${esc(it.label.slice(0, i))}<mark>${esc(it.label.slice(i, i + q.length))}</mark>${esc(it.label.slice(i + q.length))}`;
      const b = h(`<button class="item" role="option"><span class="lead">${it.iconHtml || (it.iconEl ? '' : N.icon(it.iconName))}</span><b>${label}</b><small>${esc(it.hint || '')}</small></button>`);
      if (it.iconEl) $('.lead', b).appendChild(it.iconEl);
      b.item = it;
      el.appendChild(b);
    });
    return el;
  }

  N.mentions = { load, icon, plugin, decorate, at, slash, draw, all: () => data };
  load();
})();
