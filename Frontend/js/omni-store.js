/* Omni Studio's shared state. The user's edits and every agent's actions meet here:
   edits are sent as small layer actions, agents' actions are queued and played one by one with a cursor each. */
(() => {
  const { api, on, emit, toast, state } = N;
  const HUES = ['#7aa2ff', '#ff7ab8', '#5eead4', '#fbbf24', '#c4a0ff', '#86efac', '#fb923c', '#67e8f9'];
  const HEAD = ['width', 'height', 'fps', 'seconds', 'background', 'blur'];
  const text = x => JSON.stringify(x);
  const uid = () => Math.random().toString(36).slice(2, 10);

  const S = {
    comp: null, seq: 0, media: [], ideas: [], effects: {}, project: '', exists: false, cut: false,
    story: null, storyRev: '', work: [], focus: null,   // the storyboard, longer jobs, and the key an agent is setting right now
    view: null,                 // {point(event, stage) -> [x, y], host, still} of the open studio or the small live window
    agents: new Map(), busy: 0, undo: [], redo: []
  };
  let synced = new Map(), head = '', order = '', sending = 0, timer = 0, dirty = false, server = null, newest = new Map(), polling = false;

  const overwrite = (old, next) => { for (const k of Object.keys(old)) if (!(k in next)) delete old[k]; return Object.assign(old, next); };
  const headOf = c => text(HEAD.map(k => c[k]));
  const changed = why => emit('omni-changed', why);
  function trust(comp) {   /* this is what the server has */
    synced = new Map(comp.layers.map(l => [l.id, text(l)])); head = headOf(comp); order = comp.layers.map(l => l.id).join();
  }

  async function load() {
    S.project = N.sidebar.active() || '';
    const at = S.project, [res, fx] = await Promise.all([api.get('/api/studio/omni'), api.get('/api/studio/omni/effects')]);
    if (at !== S.project) return;
    for (const a of S.agents.values()) a.el.remove();
    S.agents.clear(); newest.clear(); S.undo = []; S.redo = []; server = null; dirty = false; S.busy = 0;
    Object.assign(S, { comp: res.comp, seq: res.seq, media: res.media, ideas: res.ideas, exists: res.exists, cut: res.cut, effects: fx.effects });
    trust(res.comp);
    S.storyRev = ''; S.story = null; S.work = []; S.focus = null;
    changed('load');
    readStory().catch(() => {});
  }
  async function refresh() {   /* media and effects may have grown */
    const [res, fx] = await Promise.all([api.get('/api/studio/omni'), api.get('/api/studio/omni/effects')]);
    S.media = res.media; S.effects = fx.effects;
    changed('media');
  }

  async function readStory() {
    const at = S.project, res = await api.get('/api/studio/storyboard');
    if (at !== S.project) return;
    S.story = res.storyboard; S.storyRev = res.rev; S.score = res.score;
    emit('omni-story');
  }

  /* ---------- the user's edits ---------- */
  function edit(change, keep) {
    if (!S.comp) return;
    const before = new Map(S.comp.layers.map(l => [l.id, text(l)])), was = { head: headOf(S.comp), order: S.comp.layers.map(l => l.id) };
    change(S.comp);
    remember(before, was, keep);
    dirty = true;
    changed('edit');
    clearTimeout(timer);
    timer = setTimeout(send, 300);
  }
  /* one step back: only the layers this step touched, so it never wipes out someone else's work */
  function remember(before, was, keep) {
    const step = { layers: new Map(), head: null, order: null }, now = new Map(S.comp.layers.map(l => [l.id, text(l)]));
    for (const id of new Set([...before.keys(), ...now.keys()])) if (before.get(id) !== now.get(id)) step.layers.set(id, [before.get(id) || null, now.get(id) || null]);
    const ids = S.comp.layers.map(l => l.id);
    if (was.head !== headOf(S.comp)) step.head = [was.head, headOf(S.comp)];
    if (was.order.join() !== ids.join()) step.order = [was.order, ids];
    if (!step.layers.size && !step.head && !step.order) return;
    const last = S.undo.at(-1);
    if (keep && last?.keep === keep && last.layers.size === step.layers.size && [...step.layers.keys()].every(id => last.layers.has(id))) {
      for (const [id, [, b]] of step.layers) last.layers.get(id)[1] = b;   /* one drag is one step */
    } else { step.keep = keep; S.undo.push(step); if (S.undo.length > 200) S.undo.shift(); }
    S.redo = [];
  }
  function travel(from, to, side) {
    const step = from.pop();
    if (!step) return;
    to.push({ ...step, keep: null });
    for (const [id, pair] of step.layers) {
      const i = S.comp.layers.findIndex(l => l.id === id), want = pair[side] && JSON.parse(pair[side]);
      if (want && i >= 0) overwrite(S.comp.layers[i], want); else if (want) S.comp.layers.unshift(want); else if (i >= 0) S.comp.layers.splice(i, 1);
    }
    if (step.head) JSON.parse(step.head[side]).forEach((v, i) => { S.comp[HEAD[i]] = v; });
    if (step.order) arrange(step.order[side]);
    dirty = true; changed('edit'); clearTimeout(timer); timer = setTimeout(send, 100);
  }
  function arrange(ids) {
    const rank = new Map(ids.map((id, i) => [id, i])), old = new Map(S.comp.layers.map((l, i) => [l.id, i]));
    S.comp.layers.sort((a, b) => (rank.get(a.id) ?? old.get(a.id) - .5) - (rank.get(b.id) ?? old.get(b.id) - .5));
  }
  async function send() {
    timer = 0;
    if (!S.comp || !dirty) return;
    if (sending) { timer = setTimeout(send, 150); return; }
    const comp = S.comp, project = S.project, actions = [], ids = comp.layers.map(l => l.id);
    if (headOf(comp) !== head) actions.push({ op: 'comp', ...Object.fromEntries(HEAD.map(k => [k, comp[k]])) });
    const line = order.split(',').filter(Boolean);
    for (const id of synced.keys()) if (!ids.includes(id)) { actions.push({ op: 'remove', id }); if (line.includes(id)) line.splice(line.indexOf(id), 1); }
    comp.layers.forEach((l, index) => {
      if (synced.get(l.id) !== text(l)) actions.push({ op: 'put', layer: l, index });
      if (!line.includes(l.id)) line.splice(index, 0, l.id);
    });
    ids.forEach((id, index) => { if (line[index] !== id) { actions.push({ op: 'order', id, index }); line.splice(line.indexOf(id), 1); line.splice(index, 0, id); } });
    dirty = false;
    if (!actions.length) return;
    sending++;
    const sent = JSON.parse(text(comp));
    try {
      for (let i = 0; i < actions.length; i += 100) {
        const res = await api.post('/api/studio/omni/act', { project, actions: actions.slice(i, i + 100) });
        if (res.problems.length) toast('Studio: ' + res.problems[0]);
      }
      if (project === S.project) { trust(sent); S.exists = true; emit('omni-status', 'Saved'); }
    } catch (e) { dirty = true; emit('omni-status', 'Not saved: ' + e.message); clearTimeout(timer); timer = setTimeout(send, 4000); }
    sending--;
  }

  /* ---------- the agents' actions ---------- */
  async function poll() {
    if (polling || !S.comp || sending || dirty) return;
    polling = true;
    const project = S.project;
    try {
      const res = await api.post('/api/studio/omni/poll', { project, since: S.seq });
      if (project !== S.project || sending || dirty) return;
      if (text(res.ideas) !== text(S.ideas)) {
        const fresh = res.ideas.filter(i => i.effect && !S.ideas.some(o => o.id === i.id));
        S.ideas = res.ideas;
        if (fresh.length) refresh().catch(() => {});
        emit('omni-ideas');
      }
      if (res.story !== undefined && res.story !== S.storyRev) await readStory();
      if (text(res.work) !== text(S.work)) { S.work = res.work || []; emit('omni-work'); }
      if (res.comp && res.seq !== S.seq) {
        S.seq = res.seq; server = res.comp;
        const others = res.events.filter(e => e.agent !== 'You');
        if (others.some(e => e.op === 'look')) emit('omni-look');
        if (!S.view || document.hidden || others.length > 120) settle(); else others.forEach(queue);
        if (!S.busy) settle();
        if (others.some(e => e.op === 'export')) { settle(); emit('omni-export'); }   /* the film is what the server has, not what is still being played */
      }
    } catch { /* the next poll tries again */ } finally { polling = false; }
  }
  /* everything played: take the server's version, which is the truth */
  function settle() {
    if (!server || dirty || sending) return;
    if (text(server) !== text(S.comp)) { const old = new Map(S.comp.layers.map(l => [l.id, l])); server.layers = server.layers.map(l => old.has(l.id) ? overwrite(old.get(l.id), l) : l); S.comp = server; S.exists = true; trust(server); changed('agents'); } else trust(server);
    server = null; newest.clear();
  }
  function agent(name) {
    let a = S.agents.get(name);
    if (a) { if (!a.el.isConnected && S.view) S.view.host.append(a.el); return a; }
    const el = document.createElement('div'), label = document.createElement('b'), says = document.createElement('span');
    el.className = 'om-cursor';
    el.style.setProperty('--c', HUES[S.agents.size % HUES.length]);
    el.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 2.5 20 12l-7.2 1.6L9.4 20.500z"/></svg>';
    label.textContent = name; el.append(label, says);
    S.view?.host.append(el);
    a = { name, el, says, line: [], running: false };
    S.agents.set(name, a);
    emit('omni-agents');
    return a;
  }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const DOING = { add: 'Adding', put: 'Editing', set: 'Editing', key: 'Animating', fx: 'Effect on', unfx: 'Clearing', order: 'Moving', remove: 'Removing', comp: 'Setting the frame', ask: 'Asking you', effect: 'New effect', look: 'Checking' };
  function queue(event) {
    const a = agent(event.agent);
    a.line.push(event); S.busy++;
    if (!a.running) play(a);
  }
  async function play(a) {   /* each agent has its own line, so several cursors move at the same time */
    a.running = true;
    a.el.classList.remove('gone');
    while (a.line.length) {
      const e = a.line.shift(), pace = a.line.length > 40 ? .15 : a.line.length > 12 ? .4 : 1;
      a.says.textContent = e.op === 'say' || e.op === 'ask' ? e.text : `${DOING[e.op] || e.op} ${e.layer?.name || e.name || ''}`.trim();
      emit('omni-step', { agent: a.name, text: a.says.textContent, op: e.op, layer: e.layer });
      for (const stage of S.view && !document.hidden ? (e.op === 'add' ? ['shelf', 'place'] : ['place']) : []) {
        const p = S.view?.point(e, stage);
        if (!p) continue;
        a.el.style.transitionDuration = 420 * pace + 'ms';
        a.el.style.transform = `translate(${p[0]}px,${p[1]}px)`;
        await wait(440 * pace);
        a.el.classList.remove('tap'); void a.el.offsetWidth; a.el.classList.add('tap');
        await wait(110 * pace);
      }
      if (S.view && !document.hidden && pace > .15) await reveal(a, e, pace);
      apply(e);
      S.focus = null;
      S.busy--;
      await wait((e.op === 'say' ? 900 : 90) * pace);
    }
    a.running = false;
    if (!S.busy) settle();
    setTimeout(() => { if (!a.line.length && !a.running) a.el.classList.add('gone'); }, 6000);
  }
  /* a layer arrives bare, then its effects and every keyframe are set one at a time, with the cursor on each */
  function stages(old, next) {
    const out = [], now = { ...next, keys: { ...(old?.keys || {}) }, fx: old ? old.fx : [] };
    const add = (focus, says) => out.push({ layer: JSON.parse(text(now)), focus, says });
    for (const k of Object.keys(now.keys)) if (!next.keys?.[k]) delete now.keys[k];
    if (!old) add(null, '');
    const had = new Set((old?.fx || []).map(f => f.type));
    for (const f of next.fx || []) if (!had.has(f.type)) { now.fx = [...now.fx, f]; add(null, `Effect ${S.effects[f.type]?.label || f.type}`); }
    now.fx = next.fx;
    for (const [prop, keys] of Object.entries(next.keys || {})) {
      if (text(old?.keys?.[prop]) === text(keys)) continue;
      keys.forEach((k, i) => { now.keys = { ...now.keys, [prop]: keys.slice(0, i + 1) }; add({ id: next.id, prop, t: k[0] }, `Key ${prop} ${+(+k[1]).toFixed(1)} at ${+k[0].toFixed(2)}s`); });
    }
    return out;
  }
  async function reveal(a, e, pace) {
    if (!e.layer?.id || !['add', 'put', 'set', 'key', 'fx'].includes(e.op) || (newest.get(e.layer.id) || 0) > e.seq) return;
    const i = S.comp.layers.findIndex(l => l.id === e.layer.id), old = i >= 0 ? S.comp.layers[i] : null;
    let steps = stages(old, e.layer);
    if (steps.length < 2 && !(e.op === 'key' && steps.length)) return;
    const every = Math.max(1, Math.ceil(steps.length / 28));   /* a long list is shown in bigger bites */
    steps = steps.filter((s, n) => n % every === 0);
    const was = old && JSON.parse(text(old)), project = S.project;
    for (const s of steps) {
      if (project !== S.project || !S.view || document.hidden) break;
      const at = S.comp.layers.findIndex(l => l.id === e.layer.id);
      if (at >= 0) overwrite(S.comp.layers[at], s.layer); else { S.comp.layers.unshift(s.layer); arrange(e.order); }
      S.focus = s.focus;
      if (s.says) { a.says.textContent = `${e.layer.name}: ${s.says}`; emit('omni-step', { agent: a.name, text: a.says.textContent, op: e.op, layer: e.layer }); }
      changed({ agent: e.agent, id: e.layer.id, part: true });
      const p = s.focus && S.view?.point(e, 'key');
      if (p) { a.el.style.transitionDuration = 110 * pace + 'ms'; a.el.style.transform = `translate(${p[0]}px,${p[1]}px)`; a.el.classList.remove('tap'); void a.el.offsetWidth; a.el.classList.add('tap'); }
      await wait((s.focus ? 130 : 260) * pace);
    }
    if (project !== S.project) return;
    const at = S.comp.layers.findIndex(l => l.id === e.layer.id);   /* undo must see one step, not each bite */
    if (at >= 0) { if (was) overwrite(S.comp.layers[at], was); else S.comp.layers.splice(at, 1); }
  }
  function apply(e) {
    const c = S.comp, id = e.layer?.id || e.id;
    if (e.op === 'comp' && server) HEAD.forEach(k => { c[k] = server[k]; });
    if (id && (newest.get(id) || 0) > e.seq) return;   /* a newer step on this layer was already shown */
    if (id) newest.set(id, e.seq);
    const before = new Map(c.layers.map(l => [l.id, text(l)])), was = { head: headOf(c), order: c.layers.map(l => l.id) };
    const i = c.layers.findIndex(l => l.id === id);
    if (e.op === 'remove') { if (i >= 0) c.layers.splice(i, 1); synced.delete(id); }
    else if (e.layer) {
      const layer = JSON.parse(text(e.layer));
      if (i >= 0) overwrite(c.layers[i], layer); else c.layers.unshift(layer);
      synced.set(id, text(layer));
      arrange(e.order);
    }
    order = c.layers.map(l => l.id).join(); head = headOf(c);
    remember(before, was);
    changed({ agent: e.agent, id });
  }

  /* the studio polls quickly; with it closed, a running chat is still watched so its work can pop up */
  let clock = null;
  /* A window that is covered or minimized still answers a working agent, or the agent cannot see its own film.
     Its timers are slowed to one a minute there, so the clock runs in a worker. */
  function ticker(ms, run) {
    try {
      const link = URL.createObjectURL(new Blob([`setInterval(() => postMessage(0), ${+ms})`], { type: 'text/javascript' })), w = new Worker(link);
      URL.revokeObjectURL(link);
      w.onmessage = run;
      return () => w.terminate();
    } catch { const t = setInterval(run, ms); return () => clearInterval(t); }
  }
  function watch(ms) { clock?.(); clock = ms ? ticker(ms, () => { if (!document.hidden || state.run) poll(); }) : null; }

  /* ---------- questions and ideas ---------- */
  async function answer(idea, words, yes) {
    const res = await api.post('/api/studio/omni/idea', { project: S.project, id: idea.id, answer: words, yes });
    S.ideas = S.ideas.map(i => i.id === res.id ? res : i);
    if (idea.effect) await refresh();
    emit('omni-ideas');
    if (idea.by !== 'You' && !idea.effect) N.composer.say(`About your question in Omni Studio, “${idea.text}”: ${words}`);
    if (idea.by === 'You' && yes) N.composer.say(`Improve Omni Studio with this idea: ${idea.text}\nIf it can be a new visual effect, make it with an "effect" action. Otherwise tell me which studio files you would change and wait for my yes before editing them.`);
  }
  async function suggest(words) {
    await api.post('/api/studio/omni/idea', { project: S.project, text: words });
    await poll();
  }

  /* the moments worth looking at: the middle of every shot, or even steps when the plan does not fit the film */
  function moments() {
    const c = S.comp, shots = S.story?.shots || [], total = shots.reduce((n, s) => n + s.seconds, 0);
    if (shots.length < 2 || Math.abs(total - c.seconds) > .6) return Array.from({ length: 6 }, (_, i) => [c.seconds * (i + .5) / 6, '']);
    let from = 0;
    const all = shots.map(s => { const t = from + s.seconds * .55; from += s.seconds; return [Math.min(t, c.seconds - .05), s.id]; });
    return all.length <= 9 ? all : Array.from({ length: 9 }, (_, i) => all[Math.round(i * (all.length - 1) / 8)]);
  }
  /* what can be measured rather than judged: words off the frame, picture edges showing, layers nobody can see */
  function measure(engine) {
    const c = S.comp, out = [], live = (l, t) => l.visible && t >= l.start && t < l.end;
    c.layers.forEach((l, i) => {
      if (!['text', 'image', 'video', 'shape'].includes(l.type) || !l.visible || l.three || l.opacity < 30) return;
      const t = (l.start + Math.min(l.end, c.seconds)) / 2, over = c.layers.slice(0, i).find(o => o.type === 'solid' && live(o, t) && o.opacity > 98 && o.blend === 'normal' && !o.keys.opacity && !o.keys.scale?.some(k => k[1] < 100));
      if (over) { out.push(`${l.name} (${l.id}) cannot be seen at ${t.toFixed(1)}s: ${over.name} (${over.id}) lies on top of it`); return; }
      const p = engine.corners(l, t), xs = p.map(q => q[0]), ys = p.map(q => q[1]), box = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)].map(Math.round);
      const sides = [box[0] < 0 && 'left', box[1] < 0 && 'top', box[2] > c.width && 'right', box[3] > c.height && 'bottom'].filter(Boolean);
      if (l.type === 'text' && sides.length) out.push(`${l.name} (${l.id}): words are cut off at the ${sides.join(' and ')} at ${t.toFixed(1)}s; it spans x ${box[0]} to ${box[2]}, y ${box[1]} to ${box[3]}, and x,y is its centre`);
      if (/\.(jpe?g|mp4|mov)$/i.test(l.src || '') && l.blend !== 'screen') {
        const wide = box[0] <= 4 && box[2] >= c.width - 4, tall = box[1] <= 4 && box[3] >= c.height - 4;
        if (wide !== tall) out.push(`${l.name} (${l.id}) does not fill the frame, so its straight ${wide ? 'top and bottom' : 'side'} edges show at ${t.toFixed(1)}s; enlarge it, or make it clearly smaller`);
      }
    });
    return out.slice(0, 20);
  }
  /* how bright a colour looks, 0 to 1, as the contrast rule for text counts it */
  const light = (r, g, b) => { const f = v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  /* words whose background has nearly their own colour: the frame is drawn once without them and looked at where they stand */
  function unreadable(engine, canvas, t, id, pad) {
    const c = S.comp, live = l => l.visible && t >= l.start && t < l.end, words = c.layers.filter(l => l.type === 'text' && live(l) && !l.three && l.opacity > 50 && /^#[0-9a-f]{6}$/i.test(l.color || ''));
    if (!words.length) return [];
    const out = [], g = pad.getContext('2d', { willReadFrequently: true }), k = pad.width / c.width;
    try { words.forEach(l => { l.visible = false; }); engine.render(t); g.drawImage(canvas, 0, 0, pad.width, pad.height); } finally { words.forEach(l => { l.visible = true; }); }
    for (const l of words) {
      const p = engine.corners(l, t), xs = p.map(q => q[0] * k), ys = p.map(q => q[1] * k), x = Math.max(0, Math.floor(Math.min(...xs))), y = Math.max(0, Math.floor(Math.min(...ys)));
      const w = Math.min(pad.width, Math.ceil(Math.max(...xs))) - x, h = Math.min(pad.height, Math.ceil(Math.max(...ys))) - y;
      if (w < 2 || h < 2) continue;
      const d = g.getImageData(x, y, w, h).data, n = parseInt(l.color.slice(1), 16), own = light(n >> 16, n >> 8 & 255, n & 255);
      let bad = 0;
      for (let i = 0; i < d.length; i += 4) { const b = light(d[i], d[i + 1], d[i + 2]); if ((Math.max(own, b) + .05) / (Math.min(own, b) + .05) < 2) bad++; }
      const share = bad / (w * h);
      if (share > .08) out.push([l.id, share, `${l.name} (${l.id}) is hard to read at ${t.toFixed(1)}s${id ? ` in ${id}` : ''}: ${Math.round(share * 100)}% of what is behind it has nearly its own brightness. Move the words or the moving things apart, or change the colour`]);
    }
    return out;
  }
  /* on a phone a shot needs one line that is read at a glance */
  function small() {
    const c = S.comp, shots = S.story?.shots || [], out = [];
    if (c.height <= c.width || Math.abs(shots.reduce((n, s) => n + s.seconds, 0) - c.seconds) > .6) return out;
    let from = 0;
    for (const s of shots) {
      const to = from + s.seconds, words = c.layers.filter(l => l.type === 'text' && l.visible && !l.three && l.start < to - .05 && l.end > from + .05), size = Math.max(0, ...words.map(l => l.size * Math.max(l.scale, ...(l.keys.scale || []).map(k => k[1])) / 100));
      if (words.length && size < c.height * .054) out.push(`${s.id}: its biggest words are only ${Math.round(size)} px high. On a phone make one line at least ${Math.round(c.height * .065)} px: set it in two lines so that it fits`);
      from = to;
    }
    return out;
  }
  async function sheet(engine, canvas) {   /* one frame of each shot on one picture, so an agent can look at its own work */
    const c = S.comp, project = S.project, at = moments(), w = at.length > 6 ? 420 : 480, tall = Math.round(w * c.height / c.width), page = document.createElement('canvas'); page.width = w * 3; page.height = (tall + 18) * Math.ceil(at.length / 3);
    const g = page.getContext('2d'); g.fillStyle = '#111'; g.fillRect(0, 0, page.width, page.height); g.font = '13px sans-serif'; g.fillStyle = '#fff';
    const pad = document.createElement('canvas'), hard = new Map(); pad.width = 270; pad.height = Math.round(270 * c.height / c.width);
    for (const [i, [t, id]] of at.entries()) { const x = i % 3 * w, y = Math.floor(i / 3) * (tall + 18); await engine.settle(t); g.drawImage(canvas, x, y + 18, w, tall); g.fillText(`${t.toFixed(2)}s ${id}`, x + 6, y + 13); }
    for (const [t, id] of at) for (const near of [t - .4, t, t + .4]) {   /* things that fall or fly pass behind the words in a moment */
      if (near < 0 || near >= c.seconds) continue;
      try { await engine.settle(near); for (const [layer, share, words] of unreadable(engine, canvas, near, id, pad)) if (share > (hard.get(layer)?.[0] || 0)) hard.set(layer, [share, words]); } catch { break; /* measured only where it can be */ }
    }
    await api.post('/api/studio/omni/snapshot', { project, image: page.toDataURL('image/jpeg', .85), problems: { ...engine.problems, notes: [...measure(engine), ...[...hard.values()].map(x => x[1]), ...small()].slice(0, 24), missing: c.layers.filter(l => engine.items.get(l.id)?.failed).map(l => `${l.name}: ${l.src}`) } }).catch(() => {});
  }

  N.omni = Object.assign(S, { load, sheet, measure, moments, refresh, readStory, edit, send, poll, watch, uid, answer, suggest, hues: HUES,
    back: () => travel(S.undo, S.redo, 0), forth: () => travel(S.redo, S.undo, 1),
    layer: id => S.comp?.layers.find(l => l.id === id) || null, pending: () => dirty || sending > 0,
    ask: words => N.composer.say(words) });
  on('run-ended', () => { setTimeout(poll, 400); });
  addEventListener('beforeunload', () => { if (dirty) send(); });
})();
