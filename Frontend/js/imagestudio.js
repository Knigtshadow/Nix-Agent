/* The image studio: layers on a canvas, saved in image/project.json, which the agent edits too. */
(() => {
  const { $, api, on, emit, toast } = N;
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith('on')) el[k] = v;
      else if (v !== false) el.setAttribute(k, v === true ? '' : v);
    }
    el.append(...kids);
    return el;
  };
  const WANTS = /\b(images?|photos?|pictures?|poster|thumbnail|banner|flyer)\b|صورة|بوستر/i;
  const NOT = /\b(code|bugs?|debug\w*|server|function|css|docker|disk|videos?|reels?|clips?|movie|film)\b|فيديو|ريلز?|فيلم/i;
  const SLIDERS = {
    all: [['x', 'Across', 0, 1, 0.005], ['y', 'Down', 0, 1, 0.005], ['rotation', 'Rotation', -180, 180, 1], ['opacity', 'Opacity', 0, 1, 0.05]],
    image: [['width', 'Width', 0.05, 2, 0.005], ['brightness', 'Brightness', 0, 2, 0.05], ['contrast', 'Contrast', 0, 2, 0.05], ['saturation', 'Saturation', 0, 2, 0.05], ['blur', 'Blur', 0, 40, 1], ['radius', 'Corners', 0, 300, 2]],
    text: [['size', 'Size', 12, 400, 2]],
    rect: [['width', 'Width', 0.01, 1.5, 0.005], ['height', 'Height', 0.01, 1.5, 0.005], ['radius', 'Corners', 0, 300, 2]]
  };
  const SIZES = [['Square', 1080, 1080], ['Story', 1080, 1920], ['Wide', 1920, 1080], ['Portrait', 1080, 1350]];

  let root = null, canvas, ctx, layersEl, mediaEl, inspectorEl, statusEl, sizeEl;
  let doc = null, rev = '', media = [], project = '', picked = '', dirty = false, dismissed = false;
  let saveTimer = 0, pollTimer = 0;
  const undo = [], redo = [], pictures = new Map(), boxes = new Map();

  const url = src => N.inProject('/api/media/file?path=' + encodeURIComponent(src));
  const nameOf = src => String(src).split(/[\\/]/).pop();
  const uid = () => Math.random().toString(36).slice(2, 10);
  const find = () => doc && doc.layers.find(l => l.id === picked);
  const snapshot = () => JSON.stringify(doc);
  const status = text => { if (statusEl) statusEl.textContent = text; };

  function remember(before) { undo.push(before); if (undo.length > 100) undo.shift(); redo.length = 0; }
  function edit(change) {
    if (!doc) return;
    const before = snapshot();
    change();
    if (snapshot() === before) return;
    remember(before);
    changed();
  }
  function changed() { dirty = true; clearTimeout(saveTimer); saveTimer = setTimeout(save, 500); draw(); }
  function travel(from, to) {
    if (!from.length) return;
    to.push(snapshot());
    doc = JSON.parse(from.pop());
    picked = '';
    changed();
  }
  async function save() {
    saveTimer = 0;
    try {
      const sent = snapshot();
      const res = await api.post('/api/studio/image', { project, document: JSON.parse(sent) });
      rev = res.rev;
      if (snapshot() === sent) dirty = false;
      status('Saved');
    } catch (e) { status('Not saved: ' + e.message); }
  }
  async function load() {
    const at = project;
    let res;
    try { res = await api.get('/api/studio/image'); }
    catch (e) { status('Cannot load: ' + e.message); return; }
    if (at !== project || !root) return;
    const newMedia = JSON.stringify(res.media) !== JSON.stringify(media);
    media = res.media || [];
    if (res.error) status(res.error);
    if (!dirty && res.project && (!doc || res.rev !== rev)) {
      if (doc && snapshot() !== JSON.stringify(res.project)) { remember(snapshot()); status('Image updated'); }
      doc = res.project; rev = res.rev;
      draw();
    } else if (newMedia) drawMedia();
  }

  /* ---------- the canvas, which is also the export ---------- */
  function picture(src) {
    let el = pictures.get(src);
    if (!el) {
      el = new Image();
      el.onload = () => paint();
      el.src = url(src);
      pictures.set(src, el);
    }
    return el;
  }
  function paint(clean) {
    if (!root || !doc) return;
    const { width, height } = doc;
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    ctx.globalAlpha = 1; ctx.filter = 'none';
    ctx.fillStyle = doc.background;
    ctx.fillRect(0, 0, width, height);
    boxes.clear();
    for (const l of doc.layers) {
      let w = l.width * width, hgt = l.height * height, lines = [];
      const el = l.type === 'image' ? picture(l.src) : null;
      if (el) { if (!el.naturalWidth) continue; hgt = w * el.naturalHeight / el.naturalWidth; }
      if (l.type === 'text') {
        ctx.font = `700 ${l.size}px system-ui, sans-serif`;
        lines = l.text.split('\n');
        w = Math.max(...lines.map(t => ctx.measureText(t).width)); hgt = lines.length * l.size * 1.15;
      }
      ctx.save();
      ctx.translate(l.x * width, l.y * height);
      ctx.rotate(l.rotation * Math.PI / 180);
      ctx.globalAlpha = l.opacity;
      if (l.type === 'text') {
        ctx.fillStyle = l.color; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        lines.forEach((t, i) => ctx.fillText(t, 0, (i - (lines.length - 1) / 2) * l.size * 1.15));
      } else {
        ctx.beginPath();
        ctx.roundRect(-w / 2, -hgt / 2, w, hgt, l.radius);
        if (el) {
          ctx.clip();
          ctx.filter = `brightness(${l.brightness}) contrast(${l.contrast}) saturate(${l.saturation}) blur(${l.blur}px)`;
          ctx.drawImage(el, -w / 2, -hgt / 2, w, hgt);
        } else { ctx.fillStyle = l.color; ctx.fill(); }
      }
      ctx.restore();
      boxes.set(l.id, { x: l.x * width, y: l.y * height, w, h: hgt, a: l.rotation * Math.PI / 180 });
    }
    const box = !clean && boxes.get(picked);
    if (box) {
      ctx.save();
      ctx.translate(box.x, box.y); ctx.rotate(box.a);
      ctx.strokeStyle = '#ffb020'; ctx.lineWidth = Math.max(2, width / 400); ctx.setLineDash([12, 8]);
      ctx.strokeRect(-box.w / 2, -box.h / 2, box.w, box.h);
      ctx.restore();
    }
  }
  /* click picks the top layer under the pointer; dragging moves it */
  function press(e) {
    if (!doc) return;
    const rect = canvas.getBoundingClientRect(), k = canvas.width / rect.width;
    const px = (e.clientX - rect.left) * k, py = (e.clientY - rect.top) * k;
    const hit = [...doc.layers].reverse().find(l => {
      const b = boxes.get(l.id);
      if (!b) return false;
      const dx = px - b.x, dy = py - b.y, c = Math.cos(b.a), s = Math.sin(b.a);
      return Math.abs(dx * c + dy * s) <= b.w / 2 && Math.abs(dy * c - dx * s) <= b.h / 2;
    });
    picked = hit ? hit.id : '';
    draw();
    if (!hit) return;
    const before = snapshot(), from = { x: hit.x, y: hit.y };
    const move = ev => {
      hit.x = from.x + (ev.clientX - e.clientX) * k / doc.width;
      hit.y = from.y + (ev.clientY - e.clientY) * k / doc.height;
      paint();
    };
    const up = () => {
      removeEventListener('pointermove', move); removeEventListener('pointerup', up);
      if (snapshot() !== before) { remember(before); changed(); }
    };
    addEventListener('pointermove', move); addEventListener('pointerup', up);
  }

  /* ---------- layers ---------- */
  function add(layer) {
    edit(() => {
      const item = { id: uid(), x: 0.5, y: 0.5, width: 0.6, height: 0.3, rotation: 0, opacity: 1, brightness: 1, contrast: 1, saturation: 1, blur: 0, radius: 0, size: 96, color: '#111111', text: '', src: '', ...layer };
      doc.layers.push(item);
      picked = item.id;
    });
  }
  function remove() { if (find()) edit(() => { doc.layers = doc.layers.filter(l => l.id !== picked); picked = ''; }); }
  function raise(by) {
    const i = doc ? doc.layers.findIndex(l => l.id === picked) : -1, to = i + by;
    if (i < 0 || to < 0 || to >= doc.layers.length) return;
    edit(() => doc.layers.splice(to, 0, ...doc.layers.splice(i, 1)));
  }
  async function importFiles(files) {
    for (const file of files) {
      status('Importing ' + file.name);
      try {
        const res = await fetch('/api/upload?filename=' + encodeURIComponent('studio-' + file.name), { method: 'POST', credentials: 'same-origin', body: file });
        const body = await res.json();
        if (!res.ok || body.ok === false) throw new Error(body.error || res.status);
      } catch (e) { toast('Import failed: ' + e.message); }
    }
    status('');
    load();
  }
  function exportImage() {
    if (!doc) return;
    paint(true);
    canvas.toBlob(blob => {
      paint();
      if (!blob) return status('Export failed');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `orion-image-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.png`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
      status('Exported ' + link.download);
    }, 'image/png');
  }

  /* ---------- panels ---------- */
  function drawMedia() {
    mediaEl.replaceChildren(...media.filter(m => m.kind === 'image').map(m => h('button', { class: 'vs-item', title: m.src, onclick: () => add({ type: 'image', src: m.src }) },
      h('span', { class: 'vs-kind image' }, 'img'), h('span', { class: 'vs-name' }, m.name))));
    if (!mediaEl.children.length) mediaEl.append(h('p', { class: 'vs-empty' }, 'No images yet. Import some, or put them in the project folder.'));
  }
  function drawLayers() {
    layersEl.replaceChildren(...[...doc.layers].reverse().map(l => h('button', { class: 'vs-item' + (l.id === picked ? ' on' : ''), onclick: () => { picked = l.id; draw(); } },
      h('span', { class: 'vs-kind ' + (l.type === 'image' ? 'image' : l.type === 'text' ? 'video' : 'audio') }, l.type),
      h('span', { class: 'vs-name' }, l.type === 'image' ? nameOf(l.src) : l.text || 'Shape'))));
    if (!doc.layers.length) layersEl.append(h('p', { class: 'vs-empty' }, 'Add text, a shape or an image.'));
  }
  function colorRow(label, value, set) {
    const input = h('input', { type: 'color', value });
    input.addEventListener('change', () => edit(() => set(input.value)));
    return h('label', {}, label, input);
  }
  function drawInspector() {
    const layer = find();
    if (!layer) return inspectorEl.replaceChildren(colorRow('Background', doc.background, v => { doc.background = v; }));
    const rows = [];
    if (layer.type === 'text') {
      const text = h('textarea', { rows: 2 });
      text.value = layer.text;
      text.addEventListener('change', () => edit(() => { layer.text = text.value; }));
      rows.push(h('label', {}, 'Text', text));
    }
    if (layer.type !== 'image') rows.push(colorRow('Colour', layer.color, v => { layer.color = v; }));
    for (const [key, label, min, max, step] of [...SLIDERS[layer.type], ...SLIDERS.all]) {
      const out = h('output', {}, String(+layer[key].toFixed(2)));
      const range = h('input', { type: 'range', min, max, step });
      range.value = layer[key];
      let before = '';
      range.addEventListener('input', () => { before ||= snapshot(); layer[key] = +range.value; out.textContent = range.value; paint(); });
      range.addEventListener('change', () => { if (before) { remember(before); before = ''; changed(); } });
      rows.push(h('label', {}, h('span', {}, label, out), range));
    }
    inspectorEl.replaceChildren(...rows);
  }
  function draw() {
    if (!root || !doc) return;
    sizeEl.value = `${doc.width}x${doc.height}`;
    drawMedia(); drawLayers(); drawInspector(); paint();
  }

  function build() {
    const btn = (label, title, run) => h('button', { class: 'vs-btn', title, 'aria-label': title, onclick: run }, label);
    const file = h('input', { type: 'file', multiple: true, accept: 'image/*', hidden: true });
    file.addEventListener('change', () => { importFiles([...file.files]); file.value = ''; });
    canvas = h('canvas', { class: 'vs-canvas', width: 1080, height: 1080 });
    ctx = canvas.getContext('2d');
    canvas.addEventListener('pointerdown', press);
    sizeEl = h('select', { class: 'vs-btn', 'aria-label': 'Canvas size' }, ...SIZES.map(([n, w, hgt]) => h('option', { value: `${w}x${hgt}` }, `${n} ${w}×${hgt}`)));
    sizeEl.addEventListener('change', () => edit(() => { [doc.width, doc.height] = sizeEl.value.split('x').map(Number); }));
    layersEl = h('div', { class: 'vs-list' });
    mediaEl = h('div', { class: 'vs-list' });
    inspectorEl = h('div', { class: 'vs-inspect' });
    statusEl = h('span', { class: 'vs-status', role: 'status' });
    root = h('section', { class: 'vstudio istudio', 'aria-label': 'Image studio' },
      h('header', { class: 'vs-bar' }, h('strong', {}, 'Image Studio'), statusEl, sizeEl,
        btn('Import', 'Import images', () => file.click()),
        btn('Text', 'Add text', () => add({ type: 'text', text: 'Your text' })),
        btn('Shape', 'Add a rectangle', () => add({ type: 'rect', color: '#3b6fd4', width: 0.5, height: 0.2 })),
        btn('Up', 'Bring forward', () => raise(1)), btn('Down', 'Send back', () => raise(-1)),
        btn('Delete', 'Delete the selected layer (Del)', remove),
        btn('Undo', 'Undo (Ctrl+Z)', () => travel(undo, redo)), btn('Redo', 'Redo (Ctrl+Y)', () => travel(redo, undo)),
        btn('Export', 'Export a PNG', exportImage), btn('✕', 'Close the studio', () => close(true)), file),
      h('div', { class: 'vs-media' }, h('h3', {}, 'Layers'), layersEl, h('h3', {}, 'Media'), mediaEl),
      h('div', { class: 'vs-monitor' }, h('div', { class: 'vs-screen' }, canvas)),
      h('div', { class: 'vs-side' }, h('h3', {}, 'Inspector'), inspectorEl));
  }

  function morph(change) {
    if (document.hidden || !document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return change();
    document.startViewTransition(change);
  }
  function open() {
    if (root) return;
    emit('studio-open', 'image');
    project = N.sidebar.active() || '';
    doc = null; rev = ''; media = []; picked = ''; dirty = false;
    undo.length = redo.length = 0;
    pictures.clear();
    build();
    const mine = root;
    morph(() => {
      $('#app').insertBefore(mine, $('#app .stage'));
      document.body.classList.add('studio');
      toggle.setAttribute('aria-pressed', 'true');
    });
    load();
    pollTimer = setInterval(() => { if (!document.hidden && !saveTimer) load(); }, 2000);
  }
  /* instant: the other studio is taking over, and two screen transitions cancel each other */
  function close(byUser, instant) {
    if (!root) return;
    if (byUser) dismissed = true;
    clearInterval(pollTimer);
    if (saveTimer) { clearTimeout(saveTimer); save(); }
    const gone = root;
    root = null;
    toggle.setAttribute('aria-pressed', 'false');
    const drop = () => { gone.remove(); if (!$('#app .vstudio')) document.body.classList.remove('studio'); };
    instant ? drop() : morph(drop);
  }

  const toggle = h('button', { class: 'ibtn vs-toggle tool', title: 'Image studio', 'aria-label': 'Image studio', 'aria-pressed': 'false', onclick: () => root ? close(true) : (dismissed = false, open()) });
  toggle.innerHTML = '<svg class="ic" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2"/><circle cx="9" cy="9" r="1.6"/><path d="m20 15-4.5-4.5L5 20"/></svg><span>Images</span>';
  $('.top-right').prepend(toggle);

  on('studio-open', name => { if (name !== 'image') close(false, true); });
  on('task-start', message => {
    const text = String(message || '');
    if (!dismissed && innerWidth >= 1000 && WANTS.test(text) && !NOT.test(text)) open();
  });
  on('run-ended', () => { if (root && !saveTimer) load(); });
  on('crumbs', () => {
    if (!root || (N.sidebar.active() || '') === project) return;
    close(false);
    open();
  });
  on('route', name => { if (name !== 'chat') close(false); });
  addEventListener('keydown', e => {
    if (!root || e.target.closest('input,textarea,select,[contenteditable]')) return;
    const key = e.key.toLowerCase();
    if (key === 'delete') remove();
    else if (key === 'z' && e.ctrlKey) travel(undo, redo);
    else if (key === 'y' && e.ctrlKey) travel(redo, undo);
    else return;
    e.preventDefault();
  });
})();
