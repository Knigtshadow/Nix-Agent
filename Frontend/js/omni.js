/* Omni Studio: layers, a live preview you can edit on, and the agents' cursors at work.
   State and saving live in omni-store.js, drawing in omni-engine.js. */
(() => {
  const { $, api, on, emit, toast, omni: S } = N;
  const { at } = OmniEngine;
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) { if (k.startsWith('on')) el[k] = v; else if (v !== false && v != null) el.setAttribute(k, v === true ? '' : v); }
    el.append(...kids);
    return el;
  };
  const NS = 'http://www.w3.org/2000/svg';
  const svg = (tag, attrs) => { const el = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); return el; };
  const ICON = {
    text: 'M5 6V4h14v2M12 4v16M9 20h6', shape: 'M4 4h9v9H4zM15 20a5 5 0 1 0 0-10', image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01', video: 'M4 6h11v12H4zM15 10l5-3v10l-5-3',
    audio: 'M4 10v4M8 7v10M12 4v16M16 8v8M20 10v4', solid: 'M5 5h14v14H5z', adjustment: 'M12 4a8 8 0 1 0 0 16zM12 4a8 8 0 0 1 0 16', null: 'M12 4v16M4 12h16', camera: 'M3 8h11v9H3zM14 11l6-3v9l-6-3M6 5h5',
    light: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-3.500 10.900V16h7v-2.100A6 6 0 0 0 12 3z', model: 'M12 3l8 4.500v9L12 21l-8-4.500v-9zM12 12l8-4.500M12 12v9M12 12L4 7.500',
    eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6', lock: 'M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3', select: 'M5 3l14 8-6 2-3 6z', rect: 'M4 6h16v12H4z',
    ellipse: 'M12 5a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', star: 'M12 3l2.700 5.800 6.300.7-4.700 4.200 1.300 6.300L12 16.800 6.400 20l1.300-6.300L3 9.500l6.300-.7z', pen: 'M4 20l4-1L20 7l-3-3L5 16zM14 7l3 3',
    dots: 'M5 12h.01M12 12h.01M19 12h.01', bulb: 'M9 18h6M10 21h4M12 3a6 6 0 0 0-3.500 10.900V16h7v-2.100A6 6 0 0 0 12 3z', undo: 'M9 7L4 12l5 5M4 12h10a5 5 0 0 1 5 5', redo: 'M15 7l5 5-5 5M20 12H10a5 5 0 0 0-5 5', bin: 'M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13'
  };
  const icon = name => { const el = svg('svg', { viewBox: '0 0 24 24', class: 'ic' }); el.append(svg('path', { d: ICON[name] })); return el; };
  const FORMATS = [['1920x1080', '16:9 Wide'], ['1080x1920', '9:16 Reel'], ['1080x1350', '4:5 Feed'], ['1080x1080', '1:1 Square'], ['3840x2160', '4K Wide']];
  const FONTS = ['Segoe UI', 'Arial', 'Arial Black', 'Bahnschrift', 'Calibri', 'Cambria', 'Candara', 'Consolas', 'Georgia', 'Impact', 'Palatino Linotype', 'Segoe Print', 'Segoe Script', 'Tahoma', 'Times New Roman', 'Trebuchet MS', 'Verdana'];
  const TITLES = [
    ['Big title', { text: 'BIG IDEA', size: 170, weight: 900, anim: 'rise', stagger: .05 }], ['Soft glow', { text: 'Soft glow', size: 120, weight: 600, anim: 'blurin', fx: [{ type: 'glow', v: { amount: 1, radius: 50 } }] }],
    ['Typewriter', { text: 'Typed as you watch', size: 70, font: 'Consolas', weight: 400, anim: 'typewriter', animTime: .05, stagger: .06 }], ['Decode', { text: 'ACCESS GRANTED', size: 90, font: 'Consolas', anim: 'decode', stagger: .05, color: '#5eead4' }],
    ['Neon', { text: 'NEON', size: 180, weight: 700, color: '#1b2140', anim: 'fade', fx: [{ type: 'neon', v: { color: '#ff5cc8' } }, { type: 'softglow', v: {} }] }], ['Bouncy words', { text: 'One word at a time', size: 100, by: 'word', anim: 'pop', stagger: .18 }],
    ['Gradient', { text: 'Gradient', size: 160, weight: 900, anim: 'spread', fx: [{ type: 'gradient', v: { angle: 0 } }] }], ['Glitch', { text: 'GLITCH', size: 170, weight: 900, anim: 'decode', fx: [{ type: 'glitch', v: {} }, { type: 'scanlines', v: {} }] }],
    ['3D title', { text: 'DEPTH', size: 200, weight: 900, three: true, shadow: true, ry: -25, anim: 'flip', loop: 'swing' }], ['Caption', { text: 'Clear caption text', size: 54, weight: 600, by: 'line', anim: 'fade', y: 'low', fx: [{ type: 'dropshadow', v: { offset: 4, softness: 10 } }] }]
  ];
  const AGENT_JOBS = 'First write the storyboard (studio_story) and place the main layers, then put the whole crew on it with studio_swarm, so I can watch every cursor. ';

  let root = null, engine = null, el = {}, time = 0, playing = false, picked = '', tool = 'select', tab = 'Add', pps = 70, search = '', real = null, exporting = null;
  let frame = 0, last = 0, need = false, dismissed = false, orbit = null, openGroups = new Set(['Light']);

  const layer = () => S.layer(picked);
  const say = words => { if (el.status) el.status.textContent = words; };
  const url = src => N.inProject('/api/media/file?path=' + encodeURIComponent(src));
  const cap = s => s.replace(/-/g, ' ').replace(/^./, c => c.toUpperCase());
  const stamp = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${(s % 60).toFixed(2).padStart(5, '0')}`;

  /* ---------- changing layers ---------- */
  function put(l, prop, value) {   /* an animated property gets a key at the playhead; a still one just changes */
    const keys = l.keys?.[prop];
    if (!keys?.length) { l[prop] = value; return; }
    const t = +time.toFixed(3), i = keys.findIndex(k => Math.abs(k[0] - t) < .02);
    if (i >= 0) keys[i] = [keys[i][0], value, ...keys[i].slice(2)]; else { keys.push([t, value]); keys.sort((a, b) => a[0] - b[0]); }
  }
  function toggleKey(l, prop) {
    S.edit(() => {
      const keys = (l.keys ||= {})[prop] || [], t = +time.toFixed(3), i = keys.findIndex(k => Math.abs(k[0] - t) < .02);
      if (i >= 0) { const value = keys[i][1]; keys.splice(i, 1); if (!keys.length) { delete l.keys[prop]; l[prop] = value; return; } } else keys.push([t, at(l, prop, t)]);
      keys.sort((a, b) => a[0] - b[0]);
      l.keys[prop] = keys;
    });
  }
  const BASE = () => ({ id: S.uid(), start: 0, end: S.comp.seconds, x: S.comp.width / 2, y: S.comp.height / 2, z: 0, rx: 0, ry: 0, rz: 0, scale: 100, opacity: 100, visible: true, locked: false,
    three: false, shadow: false, blend: 'normal', motion: 'none', motionOut: 'none', loop: 'none', keys: {}, fx: [] });
  const OWN = {
    text: () => ({ text: 'Text', font: 'Segoe UI', size: 120, weight: 700, spacing: 0, animTime: .6, stagger: .05, anim: 'none', animOut: 'none', by: 'letter', align: 'center', color: '#ffffff', stroke: '' }),
    shape: () => ({ kind: 'rect', width: 300, height: 300, radius: 0, sides: 5, strokeWidth: 0, reveal: 100, color: '#6ea8ff', color2: '', stroke: '' }),
    image: () => ({ width: 0 }), video: () => ({ width: 0, in: 0, speed: 1, volume: 100 }), audio: () => ({ in: 0, volume: 100, fadeIn: 0, fadeOut: 0 }), solid: () => ({ color: '#1b2140', color2: '#0a0c18' }),
    adjustment: () => ({}), null: () => ({}), camera: () => ({ zoom: 100, three: true, z: -Math.round(S.comp.height / 2 / Math.tan(20 * Math.PI / 180)) }),
    light: () => ({ light: 'point', color: '#ffffff', intensity: 100, three: true, z: -600 }), model: () => ({ size: Math.min(S.comp.width, S.comp.height) * .6, metal: 10, rough: 45, color: '', three: true })
  };
  function add(type, set = {}, below) {
    const l = { type, name: cap(type === 'null' ? 'Controller' : type), ...BASE(), ...OWN[type](), ...set };
    if (l.y === 'low') l.y = S.comp.height * .85;
    l.fx = l.fx.map(f => ({ on: true, v: {}, ...f }));
    S.edit(c => { if (below) c.layers.push(l); else c.layers.unshift(l); });
    pick(l.id);
    return l;
  }
  function pick(id) { if (picked !== id) { stopTyping(); picked = id; } draw(); }
  function removePicked() { const l = layer(); if (!l) return; S.edit(c => { c.layers = c.layers.filter(x => x !== l); c.layers.forEach(x => { if (x.parent === l.id) delete x.parent; }); }); pick(''); }
  function duplicate() {
    const l = layer();
    if (!l) return;
    const copy = { ...JSON.parse(JSON.stringify(l)), id: S.uid(), name: l.name + ' copy' };
    S.edit(c => c.layers.splice(c.layers.indexOf(l), 0, copy)); pick(copy.id);
  }
  function cut() {
    const l = layer();
    if (!l || time <= l.start + .05 || time >= l.end - .05) return toast('Select a layer and put the playhead inside it.');
    const right = { ...JSON.parse(JSON.stringify(l)), id: S.uid(), start: time, motion: 'none' };
    if ('in' in l) right.in = l.in + (time - l.start) * (l.speed || 1);
    if (l.type === 'text') right.anim = 'none';
    S.edit(c => { l.end = time; l.motionOut = 'none'; if (l.type === 'text') l.animOut = 'none'; c.layers.splice(c.layers.indexOf(l), 0, right); });
    pick(right.id);
  }
  function setParent(l, id) {   /* keep it where it is on screen */
    S.edit(c => {
      const old = c.layers.find(x => x.id === l.parent), next = c.layers.find(x => x.id === id);
      if (old) { l.x += at(old, 'x', time); l.y += at(old, 'y', time); l.z += at(old, 'z', time); }
      if (next) { l.x -= at(next, 'x', time); l.y -= at(next, 'y', time); l.z -= at(next, 'z', time); l.parent = id; } else delete l.parent;
    });
  }
  async function addMedia(m) {
    const start = m.kind === 'image' ? 0 : time, set = { src: m.src, name: m.name.replace(/\.\w+$/, '').slice(0, 60), start };
    if (m.kind !== 'image') {
      const long = await new Promise(done => { const v = document.createElement(m.kind); v.preload = 'metadata'; v.onloadedmetadata = () => done(v.duration); v.onerror = () => done(0); v.src = url(m.src); });
      if (!long) return toast('This file cannot be played here: ' + m.name);
      set.end = start + (Number.isFinite(long) ? long : 5);
      if (set.end > S.comp.seconds) S.edit(c => { c.seconds = Math.min(600, set.end); });
    }
    add(m.kind, set);
  }
  async function importFiles(files) {
    for (const file of files) {
      say('Importing ' + file.name);
      try {
        const res = await fetch('/api/upload?filename=' + encodeURIComponent('studio-' + file.name), { method: 'POST', credentials: 'same-origin', body: file }), body = await res.json();
        if (!res.ok || body.ok === false) throw new Error(body.error || res.status);
        if (/\.(glb|gltf|obj|stl|fbx)$/i.test(file.name)) await make3D(body.path || body.file || body.url, 'import', file.name);
      } catch (e) { toast('Import failed: ' + e.message); }
    }
    say(''); S.refresh();
  }
  async function make3D(src, mode, name, from) {
    say('Blender is building the 3D shape…');
    root?.classList.add('om-working');
    try {
      const made = await api.post('/api/studio/omni/build', { project: S.project, src, mode });
      const look = from ? { x: from.x, y: from.y, start: from.start, end: from.end } : {};
      if (!S.comp.layers.some(l => l.type === 'light')) { add('light', { name: 'Key light', x: S.comp.width * .25, y: S.comp.height * .1, z: -900, light: 'point', shadow: true }); }
      if (from) S.edit(() => { from.visible = false; });
      add('model', { src: made.src, name: (name || src.split(/[\\/]/).pop()).replace(/\.\w+$/, '') + ' 3D', loop: 'swing', shadow: true, ...look });
      say(`3D shape ready: ${made.triangles.toLocaleString()} triangles, also saved as ${made.blend}`);
    } catch (e) { say('3D: ' + e.message); toast(e.message); }
    root?.classList.remove('om-working');
  }
  const SHOTS = {
    'Push in': (z, W) => ({ z: [[0, z], [S.comp.seconds, z * .62]] }), 'Pull out': z => ({ z: [[0, z * .55], [S.comp.seconds, z * 1.05]] }),
    'Slide': (z, W) => ({ x: [[0, W * .3], [S.comp.seconds, W * .7]] }), 'Crane': (z, W, H) => ({ y: [[0, H * .05], [S.comp.seconds, H * .55]], rx: [[0, -14], [S.comp.seconds, 0]] }),
    'Orbit': (z, W) => { const n = 8, x = [], zz = [], ry = []; for (let i = 0; i <= n; i++) { const a = -.6 + 1.2 * i / n, t = S.comp.seconds * i / n; x.push([t, W / 2 + Math.sin(a) * -z]); zz.push([t, z * Math.cos(a)]); ry.push([t, a * 180 / Math.PI]); } return { x, z: zz, ry }; }
  };
  function shoot(name) {
    const old = S.comp.layers.find(l => l.type === 'camera'), z = OWN.camera().z, keys = SHOTS[name](z, S.comp.width, S.comp.height);
    if (old) { S.edit(() => Object.assign(old, { keys, x: S.comp.width / 2, y: S.comp.height / 2, z, rx: 0, ry: 0, rz: 0 })); pick(old.id); } else add('camera', { keys, name: 'Camera' });
    if (!S.comp.layers.some(l => l.three && l.type !== 'camera' && l.type !== 'light')) toast('The camera moves 3D layers. Turn on the cube on a layer to put it in 3D.');
    play(true);
  }

  /* ---------- playing ---------- */
  function paint() { need = false; if (!root || !engine || exporting) return; engine.sync(time, playing); engine.render(time); drawBox(); faults(); }
  function repaint() { if (!need && !playing) { need = true; requestAnimationFrame(paint); } }
  /* the preview goes where an agent is building, unless the user is working here */
  let hands = -1e9;
  on('omni-step', ({ op, layer: l }) => {
    if (!l || !['add', 'put', 'key', 'fx'].includes(op) || !root || playing || exporting || time >= l.start && time < l.end || performance.now() - hands < 10000) return;
    seek(Math.min(l.start + 1, (l.start + l.end) / 2));
  });
  function seek(t) { time = Math.min(S.comp.seconds, Math.max(0, t)); head(); if (!playing) repaint(); }
  function head() { el.head.style.left = time * pps + 'px'; el.time.textContent = `${stamp(time)} / ${stamp(S.comp.seconds)}`; }
  function tick(now) {
    if (!playing || !root) return;
    time += Math.min(.1, (now - last) / 1000); last = now;
    if (time >= S.comp.seconds) time = 0;
    head(); paint();
    frame = requestAnimationFrame(tick);
  }
  async function play(restart) {
    if (!engine || exporting) return;
    if (restart) time = 0;
    if (playing) return;
    await engine.listen();
    playing = true; el.play.textContent = '❚❚'; last = performance.now(); frame = requestAnimationFrame(tick);
  }
  function pause() { if (!playing) return; playing = false; el.play.textContent = '▶'; cancelAnimationFrame(frame); repaint(); drawSide(); }
  function faults() {
    const bad = Object.keys(engine.problems);
    if (bad.length && el.faults !== bad.join()) { el.faults = bad.join(); say(`Effect not drawn: ${bad.join(', ')}`); console.warn('Omni effects', engine.problems); }
  }

  /* ---------- the preview: select, move, scale, turn, type and draw ---------- */
  const spot = e => { const r = el.canvas.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * S.comp.width, (e.clientY - r.top) / r.height * S.comp.height]; };
  const unit = () => S.comp.width / (el.canvas.getBoundingClientRect().width || 1);
  function fitScreen() {
    const box = el.screen.getBoundingClientRect(), k = Math.min((box.width - 24) / S.comp.width, (box.height - 24) / S.comp.height), w = Math.max(40, S.comp.width * k), hgt = Math.max(40, S.comp.height * k);
    Object.assign(el.stage.style, { width: w + 'px', height: hgt + 'px' });
    el.over.setAttribute('viewBox', `0 0 ${S.comp.width} ${S.comp.height}`);
    const q = Math.min(1, Math.max(.25, w * Math.min(devicePixelRatio, 1.5) / S.comp.width));
    if (engine && !exporting && Math.abs(engine.quality - q) > .02) { engine.quality = q; engine.resize(); }
  }
  const CANNOT = ['audio', 'adjustment', 'solid'];
  function drawBox() {
    const l = layer(), out = [];
    if (l && !CANNOT.includes(l.type) && l.visible && time >= l.start && time < l.end) {
      const p = engine.corners(l, time), u = unit();
      if (p.every(c => c[2] < 1) && (l.type !== 'camera' || orbit)) {
        const mid = [(p[0][0] + p[2][0]) / 2, (p[0][1] + p[2][1]) / 2], up = [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2], n = Math.hypot(up[0] - mid[0], up[1] - mid[1]) || 1;
        const turn = [up[0] + (up[0] - mid[0]) / n * 26 * u, up[1] + (up[1] - mid[1]) / n * 26 * u];
        out.push(svg('polygon', { points: p.map(c => c.slice(0, 2).join()).join(' '), class: 'om-box', 'stroke-width': 1.5 * u }));
        if (l.type !== 'camera' && l.type !== 'light') {
          out.push(svg('line', { x1: up[0], y1: up[1], x2: turn[0], y2: turn[1], class: 'om-box', 'stroke-width': 1.5 * u }), svg('circle', { cx: turn[0], cy: turn[1], r: 6 * u, class: 'om-turn', 'data-grip': 'turn' }));
          p.forEach(c => out.push(svg('rect', { x: c[0] - 5 * u, y: c[1] - 5 * u, width: 10 * u, height: 10 * u, rx: 2 * u, class: 'om-grip', 'data-grip': 'scale' })));
        }
      }
    }
    if (orbit) for (const l2 of S.comp.layers) if ((l2.type === 'light' || l2.type === 'camera') && l2.visible) {
      const p = engine.corners(l2, time), x = (p[0][0] + p[2][0]) / 2, y = (p[0][1] + p[2][1]) / 2, u = unit() * .9;
      const g = svg('g', { transform: `translate(${x - 12 * u} ${y - 12 * u}) scale(${u})`, class: 'om-prop' }); g.append(svg('path', { d: ICON[l2.type] })); out.push(g);
    }
    el.over.replaceChildren(...out);
  }
  function onStage(e) {
    if (e.button || exporting || !engine) return;
    e.preventDefault();
    stopTyping(); pause();
    const [x, y] = spot(e), from = [x, y], grip = e.target.dataset?.grip;
    const track = (move, end) => {
      const mv = ev => move(spot(ev), ev), up = ev => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); end?.(spot(ev)); };
      addEventListener('pointermove', mv); addEventListener('pointerup', up);
    };
    if (tool === 'text') { const l = add('text', { x, y, start: 0 }); setTool('select'); return typing(l); }
    if (tool === 'pen') {
      const dots = [[x, y]], line = svg('polyline', { class: 'om-ink', 'stroke-width': 8 }); el.over.append(line);
      return track(p => { const q = dots.at(-1); if (Math.hypot(p[0] - q[0], p[1] - q[1]) > 3) { dots.push(p); line.setAttribute('points', dots.map(d => d.join()).join(' ')); } }, () => {
        if (dots.length < 3) return drawBox();
        const xs = dots.map(d => d[0]), ys = dots.map(d => d[1]), cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
        const closed = Math.hypot(xs[0] - xs.at(-1), ys[0] - ys.at(-1)) < 24;
        add('shape', { name: 'Drawing', kind: 'path', points: dots.map(d => [+(d[0] - cx).toFixed(1), +(d[1] - cy).toFixed(1)]), closed, x: cx, y: cy, stroke: '#ffffff', strokeWidth: 8, color: '#6ea8ff', keys: { reveal: [[time, 0], [Math.min(S.comp.seconds, time + 1), 100]] } });
        seek(Math.min(S.comp.seconds, time + 1));
      });
    }
    if (['rect', 'ellipse', 'star'].includes(tool)) {
      const l = add('shape', { kind: tool, name: cap(tool), x, y, width: 2, height: 2, radius: tool === 'rect' ? 24 : 0 });
      setTool('select');
      return track((p, ev) => S.edit(() => {
        const now = layer(); let w = Math.abs(p[0] - from[0]), t = Math.abs(p[1] - from[1]);
        if (ev.shiftKey) w = t = Math.max(w, t);
        Object.assign(now, { width: Math.max(2, w), height: Math.max(2, t), x: (from[0] + p[0]) / 2, y: (from[1] + p[1]) / 2 });
      }, l.id), p => { if (Math.hypot(p[0] - from[0], p[1] - from[1]) < 6) S.edit(() => Object.assign(layer(), { width: 300, height: 300, x, y }), l.id); });
    }
    const l = grip ? layer() : engine.pick(x, y, time);
    if (grip && l) {
      const p = engine.corners(l, time), mid = [(p[0][0] + p[2][0]) / 2, (p[0][1] + p[2][1]) / 2], far = Math.hypot(x - mid[0], y - mid[1]) || 1, was = { scale: at(l, 'scale', time), rz: at(l, 'rz', time) }, a0 = Math.atan2(y - mid[1], x - mid[0]), step = S.uid();
      return track((q, ev) => S.edit(() => {
        const now = layer();
        if (grip === 'scale') return put(now, 'scale', Math.max(1, +(was.scale * Math.hypot(q[0] - mid[0], q[1] - mid[1]) / far).toFixed(1)));
        const turn = was.rz + (Math.atan2(q[1] - mid[1], q[0] - mid[0]) - a0) * 180 / Math.PI; put(now, 'rz', ev.shiftKey ? Math.round(turn / 15) * 15 : +turn.toFixed(1));
      }, step));
    }
    if (l) {
      pick(l.id);
      const was = { x: at(l, 'x', time), y: at(l, 'y', time), z: at(l, 'z', time) }, step = S.uid();
      return track(p => {
        const m = engine.dragged(l, time, p[0] - from[0], p[1] - from[1]), snap = 8 * unit();
        S.edit(c => {
          const now = layer(); if (!now) return;
          let nx = was.x + m.x, ny = was.y + m.y;
          if (!now.three && !now.parent) { if (Math.abs(nx - c.width / 2) < snap) nx = c.width / 2; if (Math.abs(ny - c.height / 2) < snap) ny = c.height / 2; }
          put(now, 'x', +nx.toFixed(1)); put(now, 'y', +ny.toFixed(1));
          if (now.three && Math.abs(m.z) > .5) put(now, 'z', +(was.z + m.z).toFixed(1));
        }, step);
      });
    }
    pick('');
    if (orbit) { const was = { ...orbit }, k = Math.PI / S.comp.width; track(p => { orbit.yaw = was.yaw - (p[0] - from[0]) * k; orbit.pitch = Math.min(1.5, Math.max(-1.5, was.pitch + (p[1] - from[1]) * k)); repaint(); }); }
  }
  function typing(l) {   /* edit text right where it is */
    stopTyping();
    pick(l.id);
    engine.render(Math.min(l.end - .01, Math.max(time, l.start)));
    const p = engine.corners(l, time), u = unit(), xs = p.map(c => c[0]), ys = p.map(c => c[1]);
    const area = el.typing = h('textarea', { class: 'om-type', 'aria-label': 'Edit text', rows: String(l.text.split('\n').length) });
    area.value = l.text;
    const size = at(l, 'size', time) * at(l, 'scale', time) / 100 / u;
    Object.assign(area.style, { left: Math.min(...xs) / u - 10 + 'px', top: Math.min(...ys) / u - 6 + 'px', width: Math.max(120, (Math.max(...xs) - Math.min(...xs)) / u + 40) + 'px', height: Math.max(size * 1.3, (Math.max(...ys) - Math.min(...ys)) / u + 12) + 'px',
      font: `${l.weight} ${size}px/1.16 "${l.font}", system-ui`, color: l.color });
    const step = S.uid();
    area.oninput = () => S.edit(() => { const now = S.layer(l.id); if (now) { if (now.name === now.text.replace(/\n/g, ' ').slice(0, 60) || now.name === 'Text') now.name = area.value.replace(/\n/g, ' ').slice(0, 60) || 'Text'; now.text = area.value; } }, step);
    area.onkeydown = e => { e.stopPropagation(); if (e.key === 'Escape' || (e.key === 'Enter' && e.ctrlKey)) stopTyping(); };
    area.onblur = stopTyping;
    el.stage.append(area); root.classList.add('om-typing');
    area.focus(); area.select();
  }
  function stopTyping() { const a = el.typing; if (!a) return; el.typing = null; a.onblur = null; a.remove(); root?.classList.remove('om-typing'); }
  function setTool(name) { tool = name; for (const b of el.tools.children) b.setAttribute('aria-pressed', String(b.dataset.tool === name)); el.stage.dataset.tool = name; }
  function setOrbit(yes) { orbit = yes ? { yaw: .6, pitch: .35, far: 1.7 } : null; if (engine) engine.orbit = orbit; el.space.setAttribute('aria-pressed', String(yes)); repaint(); }

  /* ---------- left: things to add ---------- */
  function effectCard(name, fx) {
    return h('button', { class: 'om-fx', 'data-fx': name, title: fx.ae ? `${fx.label} (After Effects: ${fx.ae})` : fx.label, onclick: () => {
      const l = layer();
      if (!l || ['audio', 'camera', 'light', 'null'].includes(l.type)) return toast('Select a picture, text, shape or adjustment layer first.');
      if (fx.mix) return S.edit(() => { l.fx = [...l.fx.filter(f => !fx.mix.some(m => m.type === f.type)), ...JSON.parse(JSON.stringify(fx.mix))]; });
      S.edit(() => l.fx.push({ type: name, on: true, v: S.effects[name]?.params?.done ? { done: [[l.start, 1], [Math.min(l.end, l.start + 1), 0]] } : {} }));
    } }, h('i'), h('span', {}, fx.label), fx.own ? h('b', { class: 'om-drop', role: 'button', title: 'Take this effect out of the studio', onclick: async e => { e.stopPropagation(); try { await api.post('/api/studio/omni/drop', { name }); await S.refresh(); } catch (x) { toast(x.message); } } }, '✕') : '');
  }
  /* ---------- Blender scenes the user can start with one click ---------- */
  const SCENES = {
    '3D title': t => ({ lights: 'studio', objects: [{ id: 'title', type: 'text', text: t, depth: .35, bevel: .03, material: { kind: 'metal', color: '#c9d4ff', color2: '#6a5cff' }, keys: { turn: [[0, [0, 0, -70]], [1.2, [0, 0, 0]]], scale: [[0, .01], [.9, 1]] }, ease: 'back' }], camera: { orbit: 24 } }),
    'DNA': () => ({ lights: 'neon', palette: ['#22d3ee', '#8b5cf6'], objects: [{ id: 'dna', type: 'dna', radius: .9, height: 6, turns: 2.5, spin: [0, 0, 45], turn: [0, 18, 0], material: { kind: 'plastic', color: '#22d3ee' }, material2: { kind: 'metal', color: '#8b5cf6' }, keys: { grow: [[0, 0], [1.5, 1]] } }, { id: 'dust', type: 'scatter', count: 80, area: [5, 4, 8], material: { kind: 'glow', color: '#7dd3fc' } }] }),
    'Glass shapes': () => ({ lights: 'neon', objects: [{ id: 'ring', type: 'torus', scale: 2.4, material: 'glass', spin: [40, 20, 0] }, { id: 'ball', type: 'sphere', material: 'holo', keys: { at: [[0, [0, 0, -.2]], [2, [0, 0, .2]], [4, [0, 0, -.2]]] } }, { id: 'cube', type: 'cube', bevel: .1, at: [1.6, .6, 1], scale: .5, material: 'metal', spin: [0, 60, 60] }] }),
    'Podium': t => ({ lights: 'dramatic', objects: [{ id: 'base', type: 'cylinder', scale: [3, 3, .3], bevel: .03, at: [0, 0, -1], material: { kind: 'matte', color: '#20264a' } }, { id: 'glow', type: 'torus', scale: [3, 3, .4], at: [0, 0, -1.14], material: { kind: 'glow', color: '#7c8cff' } }, { id: 'title', type: 'text', text: t, size: .8, material: 'gold', keys: { at: [[0, [0, 0, 1.4]], [1, [0, 0, -.45]]] }, ease: 'bounce' }], camera: { orbit: 40 } })
  };
  async function blend(name, scene, output) {
    say('Blender is starting…'); root?.classList.add('om-working');
    try { await api.post('/api/studio/omni/scene', { project: S.project, scene: { ...scene, name: name.replace(/\W+/g, '-').toLowerCase(), title: name, output, start: 0, seconds: Math.min(6, S.comp.seconds) } }); S.poll(); } catch (e) { say('Blender: ' + e.message); toast(e.message); }
  }

  /* ---------- the story: research, script and the picture of every shot ---------- */
  function drawStory() {
    const b = S.story, kids = [], ask = (label, words) => h('button', { class: 'om-wide', onclick: () => { S.ask(words); say('Orion is on it…'); } }, label);
    if (!b?.shots.length) return [h('p', { class: 'om-note' }, 'No storyboard yet. Tell Orion what the video is about; it researches, writes the script and draws every shot here.'),
      ask('Write the story from my project', 'In Omni Studio: read this project’s files, research what is missing, then write the script and storyboard with studio_story and draw the pictures with studio_pictures. Do not build the video yet.')];
    let t = 0;
    kids.push(h('h3', { class: 'om-story-title' }, b.title || 'Storyboard'), b.concept ? h('p', { class: 'om-note' }, b.concept) : '');
    if (b.research?.length) kids.push(h('details', { open: openGroups.has('Research') }, h('summary', {}, `Research (${b.research.length})`), ...b.research.map(r => h('p', { class: 'om-note' }, r.note, r.source ? h('small', {}, r.source) : ''))));
    b.shots.forEach((s, i) => {
      const from = t; t += s.seconds;
      kids.push(h('button', { class: 'om-shot', 'data-shot': s.id, title: s.prompt || s.visual, onclick: () => seek(Math.min(from + .05, S.comp.seconds)) },
        s.image ? h('img', { src: url(s.image), alt: s.visual || `Shot ${i + 1}`, loading: 'lazy' }) : h('em', {}, S.work.some(w => /^Pictures.*working/.test(w)) ? 'Drawing…' : 'No picture yet'),
        h('b', {}, `${i + 1} · ${s.purpose}`, h('small', {}, `${from.toFixed(1)}–${t.toFixed(1)}s`)), s.on_screen ? h('strong', {}, s.on_screen) : '', s.script ? h('span', {}, s.script) : '', s.animation ? h('small', {}, s.animation) : ''));
    });
    if (b.shots.some(s => !s.image)) kids.push(ask('Draw the missing pictures', 'In Omni Studio: draw the missing storyboard pictures with studio_pictures.'));
    kids.push(ask('Build the video from this', 'In Omni Studio: build the finished video from the storyboard: every shot, animated, nothing standing still.'));
    return kids;
  }
  function drawLeft() {
    for (const b of el.tabs.children) b.setAttribute('aria-selected', String(b.textContent === tab));
    root.classList.toggle('om-templates', tab === 'Templates');
    const kids = [], group = (name, ...inner) => { const d = h('details', { open: openGroups.has(name) }, h('summary', {}, name), h('div', { class: 'om-cards' }, ...inner)); d.ontoggle = () => { d.open ? openGroups.add(name) : openGroups.delete(name); }; return d; };
    const tile = (type, label, run) => h('button', { class: 'om-tile', 'data-add': type, onclick: run || (() => add(type)) }, icon(type), h('span', {}, label));
    if (tab === 'Add') {
      kids.push(h('div', { class: 'om-tiles' }, tile('text', 'Text'), tile('shape', 'Shape'), tile('solid', 'Background', () => add('solid', { name: 'Background' }, true)), tile('adjustment', 'Adjustment'), tile('null', 'Controller'), tile('camera', '3D camera'), tile('light', 'Light', () => add('light', { x: S.comp.width * .25, y: S.comp.height * .1, z: -900 })),
        tile('image', 'Picture', () => { tab = 'Media'; drawLeft(); }), tile('video', 'Video', () => { tab = 'Media'; drawLeft(); }), tile('audio', 'Sound', () => { tab = 'Media'; drawLeft(); }), tile('model', '3D object', () => { tab = '3D'; drawLeft(); })),
        h('h4', {}, 'Soundtrack'), ...soundBox(), h('h4', {}, 'Animated titles'), ...TITLES.map(([name, set]) => h('button', { class: 'om-title', onclick: () => { add('text', { ...set, name }); play(true); } }, h('b', {}, set.text), h('small', {}, name))));
    } else if (tab === 'Media') {
      kids.push(h('button', { class: 'om-wide', onclick: () => el.file.click() }, '+ Import files'));
      if (S.cut) kids.push(h('button', { class: 'om-wide', title: 'Copy the clips from the cut editor as layers', onclick: async e => { e.currentTarget.disabled = true; try { await api.post('/api/studio/omni/import', { project: S.project }); await S.load(); } catch (x) { toast(x.message); } } }, 'Bring in the cut timeline'));
      kids.push(h('div', { class: 'om-media' }, ...S.media.map(m => h('button', { title: m.src, onclick: () => addMedia(m) }, m.kind === 'image' ? h('img', { src: url(m.src), loading: 'lazy', alt: '' }) : h('em', {}, icon(m.kind)), h('span', {}, m.name)))));
      if (!S.media.length) kids.push(h('p', { class: 'om-note' }, 'No media yet. Import files, or ask Orion to find or make some.'));
    } else if (tab === 'Effects') {
      const find = h('input', { type: 'search', placeholder: 'Search effects', value: search }); find.oninput = () => { search = find.value; list(); };
      const box = h('div');
      const list = () => {
        const shelves = {}, words = search.toLowerCase();
        for (const [name, fx] of Object.entries(S.effects)) if (!fx.waiting && (!words || `${fx.label} ${fx.shelf} ${fx.ae}`.toLowerCase().includes(words))) (shelves[fx.shelf] ||= []).push(effectCard(name, fx));
        box.replaceChildren(...Object.entries(shelves).map(([name, cards]) => { if (words) openGroups.add(name); return group(name, ...cards); }));
        const more = h('details', { class: 'om-ae' }, h('summary', {}, 'All After Effects effects')), rows = h('div'); more.append(h('p', { class: 'om-note' }, 'Drawn by After Effects itself when you use “Render in AE”; not shown live.'), rows);
        const fill = () => { const found = real.filter(e => `${e.name} ${e.category}`.toLowerCase().includes(words)); rows.replaceChildren(...found.slice(0, 120).map(e => h('button', { class: 'om-row', onclick: () => { const l = layer(); if (!l) return toast('Select a layer first.'); S.edit(() => { l.ae = [...(l.ae || []), { match: e.match, set: {} }]; }); } }, h('span', {}, e.name), h('small', {}, e.category)))); };
        more.ontoggle = async () => { if (!more.open) return; if (!real) { rows.textContent = 'Asking After Effects…'; const res = await api.get('/api/studio/ae').catch(e => ({ error: e.message, effects: [] })); if (res.error) return void (rows.textContent = res.error); real = res.effects; } fill(); };
        box.append(more);
      };
      list(); kids.push(find, box);
    } else if (tab === 'Story') kids.push(...drawStory());
    else if (tab === 'Templates') kids.push(N.omniTemplates.panel());
    else {
      const pictures = S.media.filter(m => m.kind === 'image'), l = layer(), chosen = l?.type === 'image' ? l : null;
      const words = h('input', { value: 'TITLE', 'aria-label': 'Words in 3D' }), out = h('select', { 'aria-label': 'What Blender makes' }, h('option', { value: 'film' }, 'Moving film'), h('option', { value: 'still' }, 'Still picture'), h('option', { value: 'live' }, 'Live 3D object'));
      words.onkeydown = e => e.stopPropagation();
      const wish = h('textarea', { rows: 2, placeholder: 'Or describe any 3D scene…', 'aria-label': 'Describe a 3D scene' }); wish.onkeydown = e => e.stopPropagation();
      kids.push(h('h4', {}, 'Blender scenes'), words, out, h('div', { class: 'om-tiles two' }, ...Object.entries(SCENES).map(([name, make]) => tile('model', name, () => blend(name, make(words.value.trim() || 'TITLE'), out.value)))),
        wish, h('button', { class: 'om-wide', onclick: () => { if (wish.value.trim()) { S.ask(`In Omni Studio, build this 3D scene with studio_blender: ${wish.value.trim()}`); say('Orion is on it…'); } } }, 'Ask Orion to build it'),
        ...S.work.map(w => h('p', { class: 'om-note' }, w)));
      kids.push(h('h4', {}, 'Picture to 3D, built by Blender'), h('p', { class: 'om-note' }, chosen ? `Using “${chosen.name}”.` : 'Select a picture layer, or choose a picture below.'));
      const pickSrc = h('select', { 'aria-label': 'Picture' }, ...pictures.map(m => h('option', { value: m.src }, m.name)));
      if (!chosen && pictures.length) kids.push(pickSrc);
      const go = mode => { const src = chosen?.src || pickSrc.value; if (!src) return toast('Import a picture first.'); make3D(src, mode, chosen?.name, chosen); };
      kids.push(h('div', { class: 'om-tiles two' }, tile('model', 'Solid shape', () => go('extrude')), tile('image', 'Relief', () => go('relief'))), h('p', { class: 'om-note' }, 'Solid follows the outline (logos, cut-outs). Relief raises light areas (photos).'),
        h('button', { class: 'om-wide', onclick: () => el.file.click() }, 'Import a 3D file'), h('h4', {}, 'Camera moves'), h('div', { class: 'om-chips' }, ...Object.keys(SHOTS).map(n => h('button', { onclick: () => shoot(n) }, n))),
        h('h4', {}, 'Lights'), h('div', { class: 'om-chips' }, ...[['point', 'Bulb'], ['sun', 'Sun'], ['spot', 'Spot'], ['ambient', 'Fill']].map(([k, n]) => h('button', { onclick: () => add('light', { light: k, name: n, x: S.comp.width * .25, y: S.comp.height * .1, z: -900 }) }, n))),
        h('button', { class: 'om-wide', onclick: () => { add('solid', { name: 'Floor', three: true, rx: 90, y: S.comp.height * .85, color: '#2a3158', color2: '#10142a' }, true); } }, '+ Floor that catches shadows'));
    }
    el.list.replaceChildren(...kids);
  }

  /* ---------- right: only the settings that matter for this layer ---------- */
  const RANGE = { opacity: ['Opacity', 0, 100, 1], scale: ['Scale', 1, 400, 1], rz: ['Turn', -180, 180, 1], rx: ['Tilt', -180, 180, 1], ry: ['Swivel', -180, 180, 1], z: ['Depth', -2000, 2000, 10], size: ['Size', 10, 600, 1], volume: ['Volume', 0, 100, 1], zoom: ['Lens zoom', 30, 400, 1], intensity: ['Brightness', 0, 400, 5], reveal: ['Drawn', 0, 100, 1], radius: ['Corners', 0, 300, 1], strokeWidth: ['Outline', 0, 80, 1], width: ['Width', 2, 3840, 1], height: ['Height', 2, 3840, 1], spacing: ['Letter gap', -20, 100, 1], explode: ['Take apart', 0, 200, 1], open: ['Open lid', 0, 100, 1], build: ['Built', 0, 100, 1], metal: ['Metal', 0, 100, 1], rough: ['Roughness', 0, 100, 1], speed: ['Speed', .25, 4, .05], animTime: ['Each takes (s)', .05, 3, .05], stagger: ['Delay between', 0, .5, .01], fadeIn: ['Fade in (s)', 0, 5, .1], fadeOut: ['Fade out (s)', 0, 5, .1] };
  const STILL = ['radius', 'strokeWidth', 'metal', 'rough', 'speed', 'animTime', 'stagger', 'fadeIn', 'fadeOut'];
  const MAIN = { text: ['size', 'opacity', 'scale', 'rz'], shape: ['width', 'height', 'opacity', 'rz'], image: ['scale', 'opacity', 'rz'], video: ['scale', 'opacity', 'speed', 'volume'], audio: ['volume', 'fadeIn', 'fadeOut'], solid: ['opacity'], adjustment: ['opacity'], null: ['scale', 'rz'], camera: ['zoom', 'z', 'ry', 'rx'], light: ['intensity', 'z'], model: ['scale', 'ry', 'rx', 'explode', 'open', 'build', 'metal', 'rough', 'opacity'] };
  const MORE = { text: ['spacing', 'animTime', 'stagger'], shape: ['radius', 'strokeWidth', 'reveal', 'scale'], model: ['rz', 'z'] };
  function slider(l, prop) {
    const [label, min, max, step] = RANGE[prop], value = +at(l, prop, time).toFixed(2), keyed = l.keys?.[prop]?.some(k => Math.abs(k[0] - time) < .02), many = l.keys?.[prop]?.length;
    const box = h('input', { type: 'number', step, value, 'aria-label': label }), range = h('input', { type: 'range', min, max, step, 'aria-label': label }); range.value = value;
    const id = S.uid(), set = v => { if (Number.isFinite(v)) S.edit(() => put(S.layer(l.id) || l, prop, v), id); };
    range.oninput = () => { box.value = range.value; set(+range.value); }; box.onchange = () => { range.value = box.value; set(+box.value); };
    return h('div', { class: 'om-field' }, h('span', {}, label), box, STILL.includes(prop) ? '' : h('button', { class: 'om-key' + (keyed ? ' on' : many ? ' some' : ''), title: keyed ? 'Remove this key' : 'Animate: add a key at the playhead', onclick: () => { toggleKey(l, prop); drawSide(); } }, '◆'), range, keyed && many > 1 ? easeBox(l, prop) : '');
  }
  function easeBox(l, prop) {   /* how the value leaves the key under the playhead */
    const key = () => (S.layer(l.id) || l).keys[prop]?.find(k => Math.abs(k[0] - time) < .02), now = key()?.[2], own = Array.isArray(now);
    const label = { smooth: 'Smooth', linear: 'Steady', in: 'Slow start', out: 'Soft landing', inout: 'Slow both ends', snap: 'Snap', whip: 'Whip', back: 'Overshoot', anticipate: 'Pull back first', hold: 'Hold, then jump', spring: 'Spring', bounce: 'Bounce' };
    const box = h('select', { class: 'om-ease', 'aria-label': 'Movement to the next key' }, ...(own ? [h('option', { value: 'own' }, 'Own curve')] : []), ...OmniEngine.EASES.map(v => h('option', { value: v }, label[v]))); box.value = own ? 'own' : now || 'smooth';
    box.onchange = () => { if (box.value !== 'own') S.edit(() => { const k = key(); if (k) k.splice(2, 1, ...(box.value === 'smooth' ? [] : [box.value])); }); };
    return h('label', { class: 'om-pick' }, h('span', {}, 'To the next key'), box);
  }
  function choice(l, prop, label, options) {
    const box = h('select', { 'aria-label': label }, ...options.map(o => Array.isArray(o) ? h('option', { value: o[0] }, o[1]) : h('option', { value: o }, cap(o)))); box.value = l[prop] ?? '';
    box.onchange = () => { S.edit(() => { l[prop] = box.value; }); if (['anim', 'motion', 'loop'].includes(prop) && box.value !== 'none') { seek(l.start); play(); } };
    return h('label', { class: 'om-pick' }, h('span', {}, label), box);
  }
  function colour(l, prop, label, optional) {
    const box = h('input', { type: 'color', value: l[prop] || '#ffffff', 'aria-label': label }), id = S.uid(); box.oninput = () => S.edit(() => { l[prop] = box.value; if (prop === 'stroke' && !l.strokeWidth && l.type === 'shape') l.strokeWidth = 8; }, id);
    return h('label', { class: 'om-swatch' + (l[prop] ? '' : ' none') }, box, h('span', {}, label), optional && l[prop] ? h('button', { title: 'None', onclick: e => { e.preventDefault(); S.edit(() => { l[prop] = ''; }); drawSide(); } }, '✕') : '');
  }
  function toggleBox(l, prop, label) { return h('button', { class: 'om-toggle', 'aria-pressed': String(!!l[prop]), onclick: () => { S.edit(() => { l[prop] = !l[prop]; }); drawSide(); } }, label); }
  function drawSide() {
    if (!root || el.side.contains(document.activeElement) && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName) && document.activeElement.type !== 'range') return;
    const l = layer(), kids = [];
    if (!l) {
      const c = S.comp, long = h('input', { type: 'number', min: 1, max: 3600, step: .5, value: c.seconds, 'aria-label': 'Length in seconds' }), bg = h('input', { type: 'color', value: c.background, 'aria-label': 'Background' });
      long.onchange = () => S.edit(() => { c.seconds = Math.min(3600, Math.max(.5, +long.value || 8)); }); const id = S.uid(); bg.oninput = () => S.edit(() => { S.comp.background = bg.value; }, id);
      const blurBox = h('select', { 'aria-label': 'Motion blur' }, ...[[0, 'Off'], [90, 'Light'], [180, 'Film'], [360, 'Strong']].map(o => h('option', { value: o[0] }, o[1]))), blur = h('label', { class: 'om-pick', title: 'Shown in the exported video, not in the live preview' }, h('span', {}, 'Motion blur'), blurBox);
      blurBox.value = [0, 90, 180, 360].reduce((a, b) => Math.abs(b - (c.blur || 0)) < Math.abs(a - (c.blur || 0)) ? b : a); blurBox.onchange = () => S.edit(() => { S.comp.blur = +blurBox.value; });
      kids.push(h('h3', {}, 'Video'), h('label', { class: 'om-pick' }, h('span', {}, 'Length (s)'), long), h('label', { class: 'om-swatch' }, bg, h('span', {}, 'Background')), blur, h('p', { class: 'om-note' }, 'Click something in the preview to change it. Double-click text to rewrite it.'));
      return el.side.replaceChildren(...kids);
    }
    const name = h('input', { class: 'om-name', value: l.name, 'aria-label': 'Layer name' }); name.onchange = () => S.edit(() => { l.name = name.value.slice(0, 60) || l.type; });
    kids.push(h('div', { class: 'om-head' }, icon(l.type), name));
    if (l.type === 'text') { const t = h('textarea', { rows: 2, 'aria-label': 'Text' }), id = S.uid(); t.value = l.text; t.oninput = () => S.edit(() => { (S.layer(l.id) || l).text = t.value; }, id); kids.push(t, choice(l, 'font', 'Font', [...new Set([l.font, ...FONTS])].map(f => [f, f])), choice(l, 'anim', 'Text animation', OmniEngine.TEXT.concat('none').map(v => [v, v === 'blurin' ? 'Blur in' : cap(v)])), choice(l, 'by', 'Animate by', ['letter', 'word', 'line'])); }
    const colours = { text: [['color', 'Colour'], ['stroke', 'Outline', 1]], shape: [['color', 'Fill'], ['color2', 'Blend to', 1], ['stroke', 'Outline', 1]], solid: [['color', 'Top'], ['color2', 'Bottom', 1]], light: [['color', 'Light']], model: [['color', 'Tint', 1]] }[l.type];
    if (colours) kids.push(h('div', { class: 'om-colours' }, ...colours.map(c => colour(l, ...c))));
    if (l.type === 'light') kids.push(choice(l, 'light', 'Kind', [['point', 'Bulb'], ['sun', 'Sun'], ['spot', 'Spot'], ['ambient', 'Fill']]));
    if (l.type === 'image') kids.push(h('button', { class: 'om-wide', onclick: () => { tab = '3D'; drawLeft(); make3D(l.src, 'extrude', l.name, l); } }, 'Turn into a 3D shape'));
    kids.push(...MAIN[l.type].filter(p => !(l.type === 'shape' && l.kind === 'path' && (p === 'width' || p === 'height'))).map(p => slider(l, p)));
    if (l.three && !['camera', 'light', 'model'].includes(l.type)) kids.push(...['ry', 'rx', 'z'].map(p => slider(l, p)));
    if (!['camera', 'light', 'audio', 'adjustment'].includes(l.type)) {
      const more = h('details', { open: openGroups.has('More') }, h('summary', {}, 'More')); more.ontoggle = () => { more.open ? openGroups.add('More') : openGroups.delete('More'); };
      more.append(choice(l, 'motion', 'Enters', ['none', ...OmniEngine.MOTION]), choice(l, 'motionOut', 'Leaves', ['none', ...OmniEngine.MOTION]), choice(l, 'loop', 'Keeps moving', ['none', ...OmniEngine.LOOP]), ...(l.type === 'model' ? [choice(l, 'buildBy', 'Builds as', ['pixels', 'scan', 'dissolve'])] : []), choice(l, 'blend', 'Blend', OmniEngine.BLENDS.map(v => [v, v === 'softlight' ? 'Soft light' : cap(v)])),
        ...(l.type === 'text' ? [choice(l, 'animOut', 'Text leaves', ['none', ...OmniEngine.TEXT]), choice(l, 'align', 'Align', ['center', 'left', 'right'])] : []), ...(MORE[l.type] || []).map(p => slider(l, p)),
        h('div', { class: 'om-chips' }, l.type === 'model' ? '' : toggleBox(l, 'three', '3D layer'), toggleBox(l, 'shadow', 'Casts shadow')));
      const others = S.comp.layers.filter(x => x.id !== l.id && !x.matte && !['audio', 'null', 'camera', 'light', 'adjustment'].includes(x.type));
      if (l.matte || others.length && !OmniEngine.mattes(S.comp).has(l.id)) {
        const pickMatte = h('select', { 'aria-label': 'Show only inside' }, h('option', { value: '' }, 'Everywhere'), ...others.map(x => h('option', { value: x.id }, x.name))); pickMatte.value = l.matte || '';
        pickMatte.onchange = () => { S.edit(() => { const n = S.layer(l.id) || l; if (pickMatte.value) { n.matte = pickMatte.value; n.matteBy ||= 'alpha'; } else { delete n.matte; delete n.matteBy; } }); drawSide(); };
        more.append(h('label', { class: 'om-pick' }, h('span', {}, 'Show only inside'), pickMatte), ...(l.matte ? [choice(l, 'matteBy', 'Using its', [['alpha', 'Shape'], ['alpha-out', 'Outside'], ['luma', 'Bright parts'], ['luma-out', 'Dark parts']])] : []));
      }
      kids.push(more);
    }
    if (l.fx.length || l.ae?.length) {
      kids.push(h('h4', {}, 'Effects'));
      l.fx.forEach((f, i) => {
        const fx = S.effects[f.type], id = S.uid();
        const box = h('details', { class: 'om-applied', open: i === l.fx.length - 1 }, h('summary', {}, h('input', { type: 'checkbox', checked: f.on !== false, 'aria-label': 'On', onclick: e => { e.stopPropagation(); S.edit(() => { f.on = e.target.checked; }); } }), h('span', {}, fx?.label || f.type), h('button', { title: 'Remove', onclick: e => { e.preventDefault(); S.edit(() => l.fx.splice(i, 1)); drawSide(); } }, '✕')));
        for (const [k, v] of Object.entries(fx?.params || {})) {
          const now = f.v[k], put2 = value => S.edit(() => { const g = S.layer(l.id)?.fx[i]; if (g) g.v[k] = value; }, id + k);
          if (typeof v === 'string') { const c = h('input', { type: 'color', value: now || v, 'aria-label': cap(k) }); c.oninput = () => put2(c.value); box.append(h('label', { class: 'om-swatch' }, c, h('span', {}, cap(k)))); }
          else if (Array.isArray(now)) box.append(h('p', { class: 'om-note' }, `${cap(k)} is animated `, h('button', { onclick: () => { put2(v[0]); drawSide(); } }, 'make still')));
          else { const r = h('input', { type: 'range', min: v[1], max: v[2], step: (v[2] - v[1]) / 200, 'aria-label': cap(k) }); r.value = now ?? v[0]; r.oninput = () => put2(+r.value); box.append(h('label', { class: 'om-mini' }, h('span', {}, cap(k)), r)); }
        }
        kids.push(box);
      });
      for (const [i, e] of (l.ae || []).entries()) kids.push(h('div', { class: 'om-applied ae' }, h('span', {}, (real?.find(x => x.match === e.match)?.name || e.match) + ' (AE)'), h('button', { title: 'Remove', onclick: () => { S.edit(() => { l.ae.splice(i, 1); if (!l.ae.length) delete l.ae; }); drawSide(); } }, '✕')));
    }
    el.side.replaceChildren(...kids);
  }

  /* ---------- bottom: the layer stack ---------- */
  function drawStack() {
    const c = S.comp, span = Math.max(c.seconds * pps + 60, el.lanes.clientWidth - 4), step = [.5, 1, 2, 5, 10, 30, 60].find(s => s * pps >= 56) || 120;
    el.ruler.style.width = span + 'px';
    el.ruler.replaceChildren(...Array.from({ length: Math.floor(c.seconds / step) + 1 }, (_, i) => h('span', { style: `left:${i * step * pps}px` }, step < 1 ? (i * step).toFixed(1) : stamp(i * step).slice(0, 5))), h('i', { style: `left:${c.seconds * pps}px` }));
    const names = [], bars = [];
    for (const l of c.layers) {
      const on = l.id === picked ? ' on' : '', flip = prop => e => { e.stopPropagation(); S.edit(() => { l[prop] = !l[prop]; }); };
      const row = h('div', { class: 'om-layer' + on + (l.visible ? '' : ' off'), 'data-id': l.id, 'data-type': l.type },
        h('button', { class: 'om-mark', title: l.visible ? 'Hide' : 'Show', 'aria-pressed': String(l.visible), onclick: flip('visible') }, icon('eye')), icon(l.type), h('span', { class: 'om-label' }, l.name),
        ['audio', 'camera', 'light', 'model', 'adjustment'].includes(l.type) ? '' : h('button', { class: 'om-mark', title: 'Put this layer in 3D', 'aria-pressed': String(l.three), onclick: flip('three') }, icon('model')),
        h('button', { class: 'om-mark', title: l.locked ? 'Unlock' : 'Lock', 'aria-pressed': String(l.locked), onclick: flip('locked') }, icon('lock')), h('button', { class: 'om-mark', title: 'More', onclick: e => { e.stopPropagation(); picked = l.id; layerMenu(e.currentTarget, l); } }, icon('dots')));
      row.onpointerdown = e => { if (!e.target.closest('button')) reorder(e, l); };
      names.push(row);
      const keys = [...new Set(Object.values(l.keys || {}).flatMap(k => k.map(x => x[0])))];
      const bar = h('div', { class: 'om-bar' + on, 'data-type': l.type, style: `left:${l.start * pps}px;width:${Math.max(6, (l.end - l.start) * pps)}px` }, h('i', { class: 'l' }), h('span', {}, l.name), h('i', { class: 'r' }));
      bar.onpointerdown = e => slide(e, l);
      bars.push(h('div', { class: 'om-lane' + on, style: `width:${span}px` }, bar, ...keys.map(t => h('b', { class: 'om-dot' + (S.focus?.id === l.id && S.focus.t === t ? ' new' : ''), 'data-key': `${l.id}@${t}`, style: `left:${t * pps}px`, title: `Key at ${t}s`, onpointerdown: e => slideKey(e, l, t) }))));
    }
    el.names.replaceChildren(...names); el.bars.replaceChildren(...bars);
    if (!c.layers.length) el.names.replaceChildren(h('p', { class: 'om-note' }, 'No layers yet.'));
    head();
  }
  function layerMenu(anchor, l) {
    const others = S.comp.layers.filter(x => x !== l && x.parent !== l.id && x.type !== 'audio');
    N.menu(anchor, [{ label: 'Duplicate', run: duplicate }, { label: 'Split at the playhead', run: cut }, ...(l.type === 'image' ? [{ label: 'Turn into a 3D shape', run: () => make3D(l.src, 'extrude', l.name, l) }] : []),
      { label: 'Ask Orion to change this layer', run: () => { el.ask.value = ''; el.ask.placeholder = `Change “${l.name}”: `; el.ask.focus(); } }, 'sep', { head: 'Follow another layer' }, { label: 'Nothing', checked: !l.parent, run: () => l.parent && setParent(l, '') },
      ...others.slice(0, 12).map(x => ({ label: x.name, checked: l.parent === x.id, run: () => setParent(l, x.id) })), 'sep', { label: 'Delete', run: removePicked }]);
    drawSide();
  }
  function drag(e, move, end) {
    e.preventDefault(); e.stopPropagation();
    const mv = ev => move(ev), up = ev => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); end?.(ev); };
    addEventListener('pointermove', mv); addEventListener('pointerup', up);
  }
  function slide(e, l) {
    if (exporting) return;
    const side = e.target.className === 'l' ? 'l' : e.target.className === 'r' ? 'r' : '', x = e.clientX, was = { ...l, keys: JSON.parse(JSON.stringify(l.keys || {})) }, id = S.uid();
    pick(l.id);
    if (l.locked) return;
    drag(e, ev => {
      let d = (ev.clientX - x) / pps;
      S.edit(c => {
        const n = layer(); if (!n) return;
        if (side === 'r') { n.end = Math.max(n.start + .1, was.end + d); if (n.end > c.seconds) n.end = Math.abs(n.end - c.seconds) < 8 / pps ? c.seconds : n.end; return; }
        if (side === 'l') { d = Math.max(-was.start, Math.min(d, was.end - was.start - .1)); if ('in' in n) d = Math.max(d, -was.in / (n.speed || 1)); n.start = was.start + d; if ('in' in n) n.in = was.in + d * (n.speed || 1); return; }
        d = Math.max(-was.start, d); n.start = was.start + d; n.end = was.end + d;
        for (const [k, list] of Object.entries(was.keys)) n.keys[k] = list.map(([t, ...rest]) => [+Math.max(0, t + d).toFixed(3), ...rest]);
      }, id);
    });
  }
  function slideKey(e, l, t) {
    const x = e.clientX, was = JSON.parse(JSON.stringify(l.keys)), id = S.uid();
    pick(l.id); seek(t);
    drag(e, ev => { const to = +Math.max(0, t + (ev.clientX - x) / pps).toFixed(3); S.edit(() => { const n = layer(); for (const [k, list] of Object.entries(was)) n.keys[k] = list.map(p => p[0] === t ? [to, ...p.slice(1)] : p).sort((a, b) => a[0] - b[0]); }, id); });
  }
  function reorder(e, l) {
    if (e.button) return;
    pick(l.id);
    const y = e.clientY, from = S.comp.layers.indexOf(l), id = S.uid(); let now = from;
    drag(e, ev => { const to = Math.min(S.comp.layers.length - 1, Math.max(0, from + Math.round((ev.clientY - y) / 28))); if (to === now) return; now = to; S.edit(c => { const n = layer(); c.layers.splice(c.layers.indexOf(n), 1); c.layers.splice(to, 0, n); }, id); });
  }

  /* ---------- questions from Orion, and the idea box ---------- */
  function drawIdeas() {
    if (!root) return;
    const open = S.ideas.filter(i => i.status === 'open');
    el.ideas.dataset.count = open.length || '';
    const card = i => {
      const other = h('input', { placeholder: 'Or tell me your idea…', 'aria-label': 'Another idea' }), reply = async (words, yes) => { try { await S.answer(i, words, yes); } catch (e) { toast(e.message); } };
      other.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter' && other.value.trim()) reply(other.value.trim(), true); };
      const buttons = i.effect ? [['Keep it', true], ['No thanks', false]] : i.options.length ? i.options.map(o => [o, true]) : [[i.by === 'You' ? 'Build this' : 'Yes, do it', true], ['Not now', false]];
      return h('div', { class: 'om-ask' }, h('small', {}, i.by === 'You' ? 'Your idea' : `${i.by} asks`), h('p', {}, i.text), i.effect && S.effects[i.effect] ? h('button', { class: 'om-try', onclick: () => tryEffect(i.effect) }, 'Try it on the selected layer') : '', h('div', { class: 'om-chips' }, ...buttons.map(([label, yes], n) => h('button', { class: n ? '' : 'om-go', onclick: () => reply(label, yes) }, label))), i.by === 'You' || i.effect ? '' : other);
    };
    el.asks.replaceChildren(...open.filter(i => i.by !== 'You').slice(-3).map(card));
    const box = h('textarea', { rows: 3, placeholder: 'What should Omni Studio do better, or what is missing?', 'aria-label': 'Your idea' });
    const send = h('button', { class: 'om-go', onclick: async () => { try { await S.suggest(box.value); } catch (e) { toast(e.message); } } }, 'Add idea');
    el.ideaBox.replaceChildren(h('h3', {}, 'Ideas'), box, send, ...open.filter(i => i.by === 'You').reverse().map(card), ...S.ideas.filter(i => i.status !== 'open').slice(-8).reverse().map(i => h('p', { class: 'om-done ' + i.status }, i.text, h('small', {}, i.status === 'approved' ? i.answer || 'Approved' : 'Declined'))));
  }
  function tryEffect(name) {   /* seen before it is kept: only in this window, never saved */
    const l = layer();
    if (!l) return toast('Select a layer first.');
    engine.effects = S.effects;
    const real2 = l.fx; l.fx = [...real2, { type: name, on: true, v: {} }]; engine.render(time); l.fx = real2;
    const bad = engine.problems[name];
    toast(bad && engine.basic ? 'This effect needs a graphics card, which this window does not have.' : bad ? 'This effect has a mistake and cannot be drawn.' : 'Shown until the next change. Keep it to use it.');
  }

  /* ---------- the agents ---------- */
  const middle = (node, host) => { if (!node) return null; const a = node.getBoundingClientRect(), b = host.getBoundingClientRect(); return [a.left + Math.min(a.width / 2, 60) - b.left, a.top + a.height / 2 - b.top]; };
  function pointFor(event, stage) {
    const l = event.layer, home = el.cursors;
    if (stage === 'key') {   /* on the timeline, where this key is being set */
      const k = S.focus, dot = k && el.bars.querySelector(`[data-key="${CSS.escape(`${k.id}@${k.t}`)}"]`);
      if (!dot) return null;
      const a = dot.getBoundingClientRect(), lanes = el.lanes.getBoundingClientRect();
      if (a.left > lanes.right - 30 || a.left < lanes.left) { el.lanes.scrollLeft = Math.max(0, k.t * pps - lanes.width / 2); return pointFor(event, 'shown'); }
      return middle(dot, home);
    }
    if (stage === 'shown') { const k = S.focus; return middle(el.bars.querySelector(`[data-key="${CSS.escape(`${k.id}@${k.t}`)}"]`), home); }
    if (stage === 'shelf') {
      const want = l.type === 'model' ? '3D' : ['image', 'video', 'audio'].includes(l.type) ? 'Media' : 'Add';
      if (tab !== want) { tab = want; drawLeft(); }
      return middle(el.list.querySelector(`[data-add="${l.type}"]`) || (l.src && [...el.list.querySelectorAll('.om-media button')].find(b => b.title === l.src)) || el.list, home);
    }
    if (event.op === 'fx') return middle(el.names.querySelector(`[data-id="${l.id}"]`), home);
    if (event.op === 'order' || event.op === 'remove' || l && ['audio', 'adjustment', 'camera', 'light', 'null'].includes(l.type)) return middle(el.names.querySelector(`[data-id="${l?.id || event.id}"]`) || el.names, home);
    const r = el.canvas.getBoundingClientRect(), b = home.getBoundingClientRect();
    if (!l) return [r.left - b.left + r.width / 2, r.top - b.top + 20];
    let x = l.x, y = l.y;
    try { const p = engine.corners({ ...l, keys: l.keys || {} }, Math.max(l.start, Math.min(time, l.end))); x = (p[0][0] + p[2][0]) / 2; y = (p[0][1] + p[2][1]) / 2; } catch { /* its content is not loaded yet */ }
    return [r.left - b.left + Math.min(1, Math.max(0, x / S.comp.width)) * r.width, r.top - b.top + Math.min(1, Math.max(0, y / S.comp.height)) * r.height];
  }
  async function sheet() {
    if (!engine || exporting) return;
    const was = time, wasPlaying = playing; pause();
    await S.sheet(engine, el.canvas);
    time = was; if (wasPlaying) play(); else repaint();
  }
  /* a track made from the video's own cuts and moves, with one of the user's songs under it */
  let songs = null, song = '';
  function soundBox() {
    const pickSong = h('select', { 'aria-label': 'Song' }), fill = () => pickSong.replaceChildren(h('option', { value: '' }, 'No music, effects only'), ...(songs || []).map(n => h('option', { value: n }, n)));
    fill(); pickSong.value = song; pickSong.onchange = () => { song = pickSong.value; };
    if (!songs) { songs = []; api.post('/api/studio/omni/sound', { project: S.project, list: 'music' }).then(r => { songs = r.music; if (tab === 'Add') drawLeft(); }, () => { songs = null; }); }
    const go = h('button', { class: 'om-wide', title: 'The song lifts at the playhead, or at the first big cut when the playhead is at the start', onclick: async () => {
      go.disabled = true; say('Scoring the video…');
      try { const r = await api.post('/api/studio/omni/sound', { project: S.project, music: song, drop: time > .5 ? time : 0 }); say(`${r.sounds.length} sounds placed, ${r.loudness.lufs} LUFS`); await S.poll?.(); } catch (e) { toast(e.message); say(''); } finally { go.disabled = false; }
    } }, 'Score this video');
    return [pickSong, go];
  }
  function askOrion(swarm) {
    const words = el.ask.value.trim(), l = layer(), crew = S.work.some(w => /^Swarm.*working/.test(w));
    if (swarm && crew) { api.post('/api/studio/omni/swarm', { project: S.project, stop: true }).then(() => say('The crew stops after what each one is doing.'), e => toast(e.message)); return; }
    if (swarm && S.story?.shots.length && S.comp.layers.length) {   /* a planned video: straight to the crew, on free models */
      api.post('/api/studio/omni/swarm', { project: S.project, goal: words }).then(r => { el.ask.value = ''; say(`${r.workers} designers are starting, one per shot…`); }, e => toast(e.message)); return;
    }
    if (!words) return el.ask.focus();
    S.ask(`${swarm ? AGENT_JOBS : ''}In Omni Studio (use studio_look and studio_act): ${words}${l ? `\nSelected layer: “${l.name}” (id ${l.id})` : ''}`);
    el.ask.value = ''; say(swarm ? 'The swarm is starting…' : 'Orion is on it…');
  }

  /* ---------- out ---------- */
  /* let clicks and painting through, without the one-second wait timers have in a covered window */
  const breathe = () => new Promise(done => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); done(); }; c.port2.postMessage(0); });
  async function exportVideo(forAgent) {
    if (exporting) { exporting.stop = true; return; }
    if (!S.comp.layers.length) return toast('Add a layer first.');
    pause(); stopTyping(); setOrbit(false);
    const run = exporting = { stop: false }, job = Array.from({ length: 16 }, () => Math.floor(Math.random() * 36).toString(36)).join(''), comp = JSON.parse(JSON.stringify(S.comp)), total = Math.max(1, Math.round(comp.seconds * comp.fps)), project = S.project;
    root.classList.add('om-exporting'); el.export.textContent = 'Cancel';
    const quality = engine.quality, shutter = document.createElement('canvas'); let batch = [], size = 0, first = 0;
    const flush = async () => { if (!batch.length) return; await api.post('/api/studio/omni/frames', { project, job, first, images: batch }); first += batch.length; batch = []; size = 0; };
    try {
      await api.post('/api/studio/omni/frames', { project, job, first: 0, images: [] });   /* tells a waiting agent that the export has begun */
      engine.quality = 1; engine.setComp(comp);
      for (let i = 0; i < total && !run.stop; i++) {
        const frame = await OmniEngine.blurred(engine, el.canvas, shutter, i / comp.fps);
        const data = frame.toDataURL('image/jpeg', .95).split(',')[1];   /* toBlob waits a second per frame while the window is covered */
        await breathe();
        if (size + data.length > 7_000_000 || batch.length >= 30) await flush();
        batch.push(data); size += data.length;
        if (i % 5 === 0) say(`Exporting ${Math.round(i / total * 100)}%`);
      }
      if (run.stop) { await api.post('/api/studio/omni/cancel', { job }); say('Export cancelled'); } else {
        await flush(); say('Adding sound and saving…');
        const res = await api.post('/api/studio/omni/export', { project, comp, job });
        say(`Saved ${res.path}`);
        if (forAgent !== true) h('a', { href: url(res.path), download: res.name }).click();   /* an agent's film stays in the project */
      }
    } catch (e) { say('Export failed: ' + e.message); api.post('/api/studio/omni/cancel', { job }).catch(() => {}); }
    exporting = null;
    if (!root) return;
    engine.quality = quality; engine.setComp(S.comp); el.export.textContent = 'Export'; root.classList.remove('om-exporting'); fitScreen(); repaint();
  }
  async function renderAE(button) {
    button.disabled = true; say('After Effects is building the project and rendering…');
    try { const res = await api.post('/api/studio/omni/ae', { project: S.project, comp: S.comp }), notes = [...res.lost.map(x => 'without ' + x), ...res.skipped]; say(`Saved ${res.path} and its .aep project${notes.length ? ' · ' + notes.join(', ') : ''}`); }
    catch (e) { say('After Effects: ' + e.message); }
    button.disabled = false;
  }

  /* ---------- the window ---------- */
  function draw(why) {
    if (!root || !S.comp) return;
    if (engine && !exporting) { engine.effects = S.effects; engine.setComp(S.comp); }
    if (picked && !layer()) picked = '';
    if (time > S.comp.seconds) time = S.comp.seconds;
    el.format.value = `${S.comp.width}x${S.comp.height}`;
    el.empty.hidden = !!S.comp.layers.length;
    fitScreen(); drawStack(); drawSide(); repaint();
    if (why?.agent) { const row = el.names.querySelector(`[data-id="${why.id}"]`); row?.classList.add('fresh'); row?.scrollIntoView({ block: 'nearest' }); }
  }
  function build() {
    const btn = (label, title, run, cls = '') => h('button', { class: 'om-btn ' + cls, title, 'aria-label': title, onclick: e => run(e.currentTarget) }, label);
    el = {};
    el.file = h('input', { type: 'file', multiple: true, hidden: true, accept: 'image/*,video/*,audio/*,.glb,.gltf,.obj,.stl,.fbx' }); el.file.onchange = () => { importFiles([...el.file.files]); el.file.value = ''; };
    el.canvas = h('canvas', { class: 'om-canvas' }); el.over = svg('svg', { class: 'om-over' });
    el.empty = h('div', { class: 'om-empty' }, h('b', {}, 'What are we making?'), h('span', {}, 'Describe it above and watch Orion build it here, or add a layer from the left.'));
    el.stage = h('div', { class: 'om-stage', 'data-tool': 'select' }, el.canvas, el.over, el.empty); el.stage.addEventListener('pointerdown', onStage);
    el.stage.addEventListener('dblclick', e => { const [x, y] = spot(e), l = engine?.pick(x, y, time); if (l?.type === 'text') typing(l); });
    el.screen = h('div', { class: 'om-screen' }, el.stage);
    el.screen.addEventListener('wheel', e => { if (!orbit) return; e.preventDefault(); orbit.far = Math.min(8, Math.max(.3, orbit.far * (1 + e.deltaY / 900))); repaint(); }, { passive: false });
    el.tools = h('div', { class: 'om-tools', role: 'toolbar', 'aria-label': 'Tools' }, ...[['select', 'Select and move (V)'], ['text', 'Write text (T)'], ['rect', 'Rectangle (R)'], ['ellipse', 'Ellipse (O)'], ['star', 'Star'], ['pen', 'Draw (P)']].map(([name, title]) => h('button', { 'data-tool': name, title, 'aria-label': title, 'aria-pressed': String(name === 'select'), onclick: () => setTool(name) }, icon(name))));
    el.format = h('select', { 'aria-label': 'Frame format' }, ...FORMATS.map(([v, n]) => h('option', { value: v }, n)));
    el.format.onchange = () => { const [w, t] = el.format.value.split('x').map(Number); S.edit(c => { const dx = w / c.width, dy = t / c.height; for (const l of c.layers) if (!l.parent) { l.x *= dx; l.y *= dy; for (const [k, m] of [['x', dx], ['y', dy]]) if (l.keys?.[k]) l.keys[k] = l.keys[k].map(([a, v, ...ease]) => [a, v * m, ...ease]); if (l.type === 'camera') { l.z *= dy; if (l.keys?.z) l.keys.z = l.keys.z.map(([a, v, ...ease]) => [a, v * dy, ...ease]); } } c.width = w; c.height = t; }); };
    el.ask = h('input', { class: 'om-prompt', placeholder: 'Tell Orion what to make or change…', 'aria-label': 'Tell Orion what to make or change' }); el.ask.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') askOrion(false); };
    el.status = h('span', { class: 'om-status', role: 'status' }); el.export = btn('Export', 'Export an MP4', exportVideo, 'om-go');
    el.space = h('button', { class: 'om-btn', 'aria-pressed': 'false', title: 'Look around the scene in 3D: drag to orbit, scroll to zoom', onclick: () => setOrbit(!orbit) }, '3D view');
    el.ideas = h('button', { class: 'om-btn', title: 'Ideas for the studio', onclick: () => { el.ideaBox.hidden = !el.ideaBox.hidden; drawIdeas(); } }, icon('bulb'), 'Ideas');
    el.tabs = h('div', { class: 'om-tabs', role: 'tablist' }, ...['Templates', 'Story', 'Add', 'Media', 'Effects', '3D'].map(n => h('button', { role: 'tab', onclick: () => { tab = n; drawLeft(); } }, n))); el.list = h('div', { class: 'om-list' });
    el.side = h('div', { class: 'om-side' }); el.play = btn('▶', 'Play or pause (Space)', () => playing ? pause() : play()); el.time = h('span', { class: 'om-time' });
    const zoom = h('input', { type: 'range', min: 12, max: 260, value: pps, 'aria-label': 'Timeline zoom' }); zoom.oninput = () => { pps = +zoom.value; drawStack(); };
    el.ruler = h('div', { class: 'om-ruler' }); el.bars = h('div', { class: 'om-bars' }); el.head = h('div', { class: 'om-playhead' }); el.names = h('div', { class: 'om-names' });
    el.lanes = h('div', { class: 'om-lanes' }, el.ruler, el.bars, el.head);
    el.lanes.addEventListener('pointerdown', e => { if (e.button || exporting || e.target === el.lanes && e.offsetX > el.lanes.clientWidth) return; const go = ev => seek((ev.clientX - el.ruler.getBoundingClientRect().left) / pps); go(e); if (!e.target.closest('.om-ruler')) pick(''); drag(e, go, () => drawSide()); });
    el.lanes.onscroll = () => { el.names.scrollTop = el.lanes.scrollTop; }; el.names.onscroll = () => { el.lanes.scrollTop = el.names.scrollTop; };
    el.cursors = h('div', { class: 'om-cursors', 'aria-hidden': 'true' }); el.asks = h('div', { class: 'om-asks', 'aria-live': 'polite' }); el.ideaBox = h('aside', { class: 'om-ideas', hidden: true });
    root = h('section', { class: 'vstudio omni', id: 'omni', 'aria-label': 'Omni Studio' },
      h('header', { class: 'om-top' }, h('strong', {}, 'Omni Studio'), h('div', { class: 'om-command' }, el.ask, btn('Create', 'Ask Orion', () => askOrion(false), 'om-go'), el.swarm = btn('Swarm', 'Many designers at once, one per shot, on free models. Click again to stop them.', () => askOrion(true))), el.format, el.ideas, btn('Cut editor', 'Simple clip editor, storyboard and checks', () => { close(false, true); N.cutEditor.open(); }), btn('Render in AE', 'Build this in After Effects and render it there', renderAE), el.export, btn('✕', 'Close the studio', () => close(true)), el.file),
      h('div', { class: 'om-left' }, el.tabs, el.list), h('div', { class: 'om-mid' }, h('div', { class: 'om-tray' }, el.tools, h('span', { class: 'om-gap' }), el.status, el.space, btn(icon('undo'), 'Undo (Ctrl+Z)', S.back), btn(icon('redo'), 'Redo (Ctrl+Y)', S.forth)), el.screen, h('div', { class: 'om-transport' }, el.play, el.time, h('span', { class: 'om-gap' }), zoom)),
      el.side, h('div', { class: 'om-time-area' }, h('div', { class: 'om-corner' }, h('span', {}, 'Layers'), btn('Split', 'Split at the playhead (S)', cut), btn(icon('bin'), 'Delete the layer (Del)', removePicked)), el.names, el.lanes), el.asks, el.ideaBox, el.cursors);
  }
  function morph(change) { if (document.hidden || !document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return change(); document.startViewTransition(change); }
  async function open() {
    if (root) return;
    emit('studio-open', 'omni');
    time = 0; picked = ''; tab = 'Add'; orbit = null; tool = 'select';
    build();
    const mine = root;
    mine.addEventListener('pointerdown', () => { hands = performance.now(); }, true);
    morph(() => { $('#app').insertBefore(mine, $('#app .stage')); document.body.classList.add('studio'); button.setAttribute('aria-pressed', 'true'); });
    S.view = { host: el.cursors, point: pointFor };
    try {
      await Promise.all([OmniEngine.ready(), S.load()]);
      if (root !== mine) return;
      engine = OmniEngine.open(el.canvas, { url, effects: S.effects, model: src => api.post('/api/studio/omni/model', { project: S.project, src }), redraw: repaint });
      drawLeft(); draw(); drawIdeas();
      if (engine.basic) say('No graphics card in this window: drawing on the processor');
      S.watch(700);
      new ResizeObserver(() => { if (root === mine && S.comp) { fitScreen(); repaint(); } }).observe(el.screen);
    } catch (e) { say('Could not open: ' + e.message); }
  }
  function close(byUser, instant) {
    if (!root) return;
    if (byUser) dismissed = true;
    if (exporting) exporting.stop = true;
    pause(); stopTyping(); S.send(); S.view = null; S.watch(N.state.run ? 2000 : 0);
    const gone = root, old = engine; root = engine = null;
    button.setAttribute('aria-pressed', 'false');
    const drop = () => { gone.remove(); old?.dispose(); if (!$('#app .vstudio')) document.body.classList.remove('studio'); };
    instant ? drop() : morph(drop);
  }
  const button = N.cutEditor.button;
  button.title = 'Omni Studio'; button.setAttribute('aria-label', 'Omni Studio');
  button.classList.add('tool'); button.insertAdjacentHTML('beforeend', '<span>Omni</span>');
  button.onclick = () => N.cutEditor.isOpen() ? N.cutEditor.close() : root ? close(true) : (dismissed = false, open());
  Object.assign(S, { open, close, isOpen: () => !!root, dismissed: () => dismissed, engineUrl: url });

  on('omni-changed', e => { const why = e?.detail ?? e; draw(why); if (why === 'media' || why === 'load') { if (root && S.comp) drawLeft(); } });
  on('omni-status', e => say(e?.detail ?? e)); on('omni-ideas', drawIdeas);
  on('omni-story', () => { if (!root || !S.story?.shots.length) return; if (tab === 'Add' && !S.comp.layers.length) tab = 'Story'; if (tab === 'Story') drawLeft(); });
  on('omni-work', () => { if (!root) return; const busy = S.work.filter(w => /working/.test(w)); root.classList.toggle('om-working', !!busy.length); el.swarm.textContent = busy.some(w => w.startsWith('Swarm')) ? 'Stop swarm' : 'Swarm'; if (S.work.length) say(busy[0] || S.work.at(-1)); if (tab === 'Story' || tab === '3D' && !el.list.contains(document.activeElement)) drawLeft(); }); on('omni-look', sheet);
  /* an agent finished a film: the studio opens by itself to draw it */
  on('omni-export', async () => { if (exporting) return; if (!root) await open(); if (engine && !exporting) exportVideo(true); });
  on('studio-open', e => { if ((e?.detail ?? e) !== 'omni') close(false, true); });
  on('crumbs', () => { if (!root || (N.sidebar.active() || '') === S.project) return; close(false, true); open(); });
  on('route', e => { if ((e?.detail ?? e) !== 'chat') close(false); });
  addEventListener('keydown', e => {
    if (!root || exporting || e.target.closest?.('input,textarea,select,[contenteditable],.menu')) return;
    const key = e.key.toLowerCase(), l = layer(), ctrl = e.ctrlKey || e.metaKey, nudge = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[key];
    if (e.code === 'Space') playing ? pause() : play();
    else if (ctrl && key === 'z') e.shiftKey ? S.forth() : S.back(); else if (ctrl && key === 'y') S.forth(); else if (ctrl && key === 'd') duplicate(); else if (ctrl) return;
    else if (key === 'delete' || key === 'backspace') removePicked(); else if (key === 's') cut(); else if (key === 'escape') { setTool('select'); pick(''); }
    else if ({ v: 1, t: 1, r: 1, o: 1, p: 1 }[key]) setTool({ v: 'select', t: 'text', r: 'rect', o: 'ellipse', p: 'pen' }[key]);
    else if (nudge && l && !l.locked) S.edit(() => { const n = e.shiftKey ? 10 : 1; put(l, 'x', at(l, 'x', time) + nudge[0] * n); put(l, 'y', at(l, 'y', time) + nudge[1] * n); }, 'nudge' + l.id);
    else return;
    e.preventDefault();
  });
})();
