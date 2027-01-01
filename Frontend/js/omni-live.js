/* While Omni Studio is closed and an agent works in it, a small live window slides in on the right, above the chat box:
   the same picture, the same cursors, and one click to open the full studio. */
(() => {
  const { on, state, omni: S } = N;
  const make = (tag, props, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  let box = null, engine = null, time = 0, last = 0, hiddenFor = null, starting = false, looking = false;

  function show() {
    if (box || starting || S.isOpen() || hiddenFor === (state.run?.cid || state.cid)) return;
    starting = true;
    const canvas = make('canvas', {}), cursors = make('div', { className: 'om-cursors' }), stage = make('div', { className: 'ol-stage' }, canvas, cursors), steps = make('ol', { className: 'ol-steps' });
    box = make('aside', { className: 'ol', ariaLabel: 'Orion working in Omni Studio' }, make('header', {}, make('i', {}), make('strong', { textContent: 'Working in Omni Studio' }),
      make('button', { type: 'button', textContent: 'Open studio', onclick: () => S.open() }), make('button', { type: 'button', textContent: '✕', title: 'Hide', onclick: () => { hiddenFor = state.run?.cid || state.cid; hide(); } })), stage, make('div', { className: 'ol-story' }), make('div', { className: 'ol-keys', ariaHidden: 'true' }), steps);
    box.steps = steps; bars(); shots();
    document.querySelector('.view-chat .dock').append(box);
    S.view = { host: cursors, point: (e, stage2) => {
      const l = e.layer, r = stage.getBoundingClientRect();
      if (stage2 === 'key') { const dot = box?.querySelector('.ol-keys .new'); if (!dot) return null; const a = dot.getBoundingClientRect(); return [a.left - r.left, Math.min(r.height - 16, a.top - r.top)]; }
      if (!l || !S.comp) return [r.width / 2, r.height - 14];
      return [Math.min(1, Math.max(0, l.x / S.comp.width)) * r.width, Math.min(1, Math.max(0, l.y / S.comp.height)) * r.height];
    } };
    const mine = box;
    OmniEngine.ready().then(() => {
      starting = false;
      if (box !== mine || !S.comp) return;
      stage.style.aspectRatio = `${S.comp.width}/${S.comp.height}`;
      engine = OmniEngine.open(canvas, { url: S.engineUrl, effects: S.effects, model: src => N.api.post('/api/studio/omni/model', { project: S.project, src }) });
      engine.quality = Math.min(1, 460 / S.comp.width); engine.setComp(S.comp);
      last = performance.now(); requestAnimationFrame(tick);
    }).catch(() => { starting = false; hide(); });
  }
  function tick(now) {   /* plays round and round, silently, so motion is visible as it is made */
    if (!box || !engine) return;
    if (now - last > 40 && !document.hidden && !looking) { time = (time + Math.min(.2, (now - last) / 1000)) % S.comp.seconds; last = now; engine.render(time); }
    requestAnimationFrame(tick);
  }
  function bars() {   /* the timeline in small: a line for each layer and a dot for each key */
    const c = S.comp, home = box?.querySelector('.ol-keys');
    if (!c || !home) return;
    home.replaceChildren(...c.layers.slice(0, 14).map(l => {
      const row = make('i', {}), bar = make('b', {}); row.dataset.type = l.type;
      bar.style.cssText = `left:${l.start / c.seconds * 100}%;width:${Math.max(1, (l.end - l.start) / c.seconds * 100)}%`; row.append(bar);
      for (const t of new Set(Object.values(l.keys || {}).flatMap(k => k.map(x => x[0])))) { const dot = make('u', {}); dot.style.left = t / c.seconds * 100 + '%'; if (S.focus?.id === l.id && S.focus.t === t) dot.className = 'new'; row.append(dot); }
      return row;
    }));
  }
  function shots() {
    const home = box?.querySelector('.ol-story');
    if (home) home.replaceChildren(...(S.story?.shots || []).slice(0, 14).map((s, i) => s.image ? make('img', { src: S.engineUrl(s.image), alt: s.visual || `Shot ${i + 1}`, title: s.on_screen }) : make('span', { textContent: i + 1, title: s.on_screen || s.visual })));
  }
  on('omni-story', shots);
  function hide() {
    if (!box) return;
    const gone = box, old = engine;
    box = engine = null; starting = false;
    if (!S.isOpen()) S.view = null;
    N.dismiss(gone); old?.dispose();
  }

  let watching = false;
  async function watch() {
    if (S.isOpen() || !state.run || watching) return;
    watching = true;
    try { if (S.project !== (N.sidebar.active() || '') || !S.comp) await S.load(); S.watch(1200); } catch { /* the studio is optional */ }
    watching = false;
  }
  on('task-start', () => { hiddenFor = null; watch(); });
  on('run-activity', ({ d }) => { if (/studio_(act|model|get_asset|look|story|pictures|blender)|omni\.py|omni[\\/]+requests/.test(`${d?.name || ''} ${typeof d?.args === 'string' ? d.args : JSON.stringify(d?.args || '')}`)) watch().then(show); });
  on('omni-changed', () => { if (!box) return; bars(); if (!engine) return; if (S.comp) { engine.effects = S.effects; engine.setComp(S.comp); box.querySelector('.ol-stage').style.aspectRatio = `${S.comp.width}/${S.comp.height}`; } });
  on('omni-step', ({ agent, text }) => { if (!box) return; box.steps.prepend(make('li', {}, make('b', { textContent: agent }), text)); while (box.steps.children.length > 3) box.steps.lastChild.remove(); });
  on('studio-open', () => { const was = S.view; hide(); if (S.isOpen()) S.view = was; });
  on('omni-look', async () => { if (S.isOpen() || !engine || looking) return; looking = true; try { await S.sheet(engine, box.querySelector('canvas')); } catch { /* closed meanwhile */ } looking = false; });
  on('run-ended', () => { if (!S.isOpen()) setTimeout(() => { if (!state.run && !S.isOpen()) S.watch(0); }, 3000); });
  on('run-state', () => { if (box && !state.run && state.cid !== hiddenFor && !S.busy) setTimeout(() => { if (!state.run) hide(); }, 20000); });
})();
