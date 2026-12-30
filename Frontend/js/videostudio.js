/* The video studio: the window reshapes into an editor when the work is a video.
   The timeline lives in video/timeline.json, which the agent edits too. */
(() => {
  const { $, api, on, toast } = N;
  /* element builder: h('div', {class, onclick, ...attrs}, ...children) */
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith('on')) el[k] = v;
      else if (v !== false) el.setAttribute(k, v === true ? '' : v);
    }
    el.append(...kids);
    return el;
  };
  const TRACKS = [['video', 'V1'], ['titles', 'T1'], ['audio', 'A1']];
  const WANTS = /\b(videos?|reels?|footage|clips?|movie|film)\b|فيديو|ريلز?|فيلم/i;
  const CODE = /\b(code|bugs?|debug\w*|server|function|css|script\.)\b/i;

  let root = null, canvas, ctx, lanes, ruler, headEl, mediaEl, inspectorEl, timeEl, playBtn, statusEl;
  let data = null, rev = '', media = [], broken = '', project = '';
  let time = 0, playing = false, picked = '', pps = 60, exporting = null, dismissed = false;
  let saveTimer = 0, dirty = false, pollTimer = 0, raf = 0, lastTick = 0;
  const undo = [], redo = [], pool = new Map(), durations = new Map();
  let audio = null, mix = null, monitor = null;

  const url = src => N.inProject('/api/media/file?path=' + encodeURIComponent(src));
  const nameOf = src => String(src).split(/[\\/]/).pop();
  const extKind = src => /\.(png|jpe?g|gif|webp|bmp)$/i.test(src) ? 'image' : /\.(mp3|wav|m4a|ogg|flac)$/i.test(src) ? 'audio' : 'video';
  const length = (track, c) => track === 'titles' ? c.duration : (c.out - c.in) / (track === 'video' ? c.speed : 1);
  const total = () => !data ? 0 : Math.max(0, ...TRACKS.flatMap(([t]) => data.tracks[t].map(c => c.start + length(t, c))));
  const stamp = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${(s % 60).toFixed(2).padStart(5, '0')}`;
  const uid = () => Math.random().toString(36).slice(2, 10);
  const find = id => { for (const [t] of TRACKS) { const c = data.tracks[t].find(x => x.id === id); if (c) return { track: t, clip: c }; } return null; };

  /* ---------- editing ---------- */
  const snapshot = () => JSON.stringify(data);
  function remember(before) { undo.push(before); if (undo.length > 100) undo.shift(); redo.length = 0; }
  function edit(change) {
    if (!data || exporting) return;
    const before = snapshot();
    change(data.tracks);
    settle();
    if (snapshot() === before) return;
    remember(before);
    changed();
  }
  /* clips on a track keep their order and never overlap */
  function settle() {
    for (const [t] of TRACKS) {
      if (t === 'titles') continue;
      let end = 0;
      data.tracks[t].sort((a, b) => a.start - b.start);
      for (const c of data.tracks[t]) { c.start = Math.max(c.start, end); end = c.start + length(t, c); }
    }
  }
  function changed() { dirty = true; clearTimeout(saveTimer); saveTimer = setTimeout(save, 500); draw(); }
  function travel(from, to) {
    if (!from.length || exporting) return;
    to.push(snapshot());
    data = JSON.parse(from.pop());
    picked = '';
    changed();
  }

  async function save() {
    saveTimer = 0;
    try {
      const sent = snapshot();
      const res = await api.post('/api/studio/video', { project, timeline: JSON.parse(sent) });
      rev = res.rev; broken = '';
      if (snapshot() === sent) dirty = false;
      status('Saved');
    } catch (e) { status('Not saved: ' + e.message); }
  }

  async function load() {
    const at = project;
    let res;
    try { res = await api.get('/api/studio/video'); }
    catch (e) { status('Cannot load: ' + e.message); return; }
    if (at !== project || !root) return;
    const newMedia = JSON.stringify(res.media) !== JSON.stringify(media);
    media = res.media || [];
    const newError = res.error !== broken;
    broken = res.error || '';
    if (newError && broken) status(broken);
    if (!dirty && !exporting && res.timeline && (!data || res.rev !== rev)) {
      if (data && snapshot() !== JSON.stringify(res.timeline)) { remember(snapshot()); status('Timeline updated'); }
      data = res.timeline; rev = res.rev;
      settle(); draw();
    } else if (newMedia) drawMedia();
  }

  /* ---------- adding ---------- */
  function probe(src, kind) {
    if (kind === 'image') return Promise.resolve(5);
    if (durations.has(src)) return Promise.resolve(durations.get(src));
    return new Promise(done => {
      const el = document.createElement(kind);
      const finish = d => { el.removeAttribute('src'); done(d); };
      el.preload = 'metadata';
      el.onloadedmetadata = () => { const d = Number.isFinite(el.duration) ? el.duration : 5; durations.set(src, d); finish(d); };
      el.onerror = () => finish(0);
      el.src = url(src);
    });
  }
  async function add(item) {
    const d = await probe(item.src, item.kind);
    if (!d) return toast('This file cannot be played here: ' + item.name);
    const track = item.kind === 'audio' ? 'audio' : 'video';
    edit(tracks => {
      const start = Math.max(0, ...tracks[track].map(c => c.start + length(track, c)));
      const clip = { id: uid(), src: item.src, start, in: 0, out: d, volume: 1 };
      if (track === 'video') Object.assign(clip, { speed: 1, brightness: 1, contrast: 1, saturation: 1, fadeIn: 0, fadeOut: 0 });
      tracks[track].push(clip);
      picked = clip.id;
    });
  }
  function addTitle() {
    edit(tracks => {
      const clip = { id: uid(), text: 'Title', start: time, duration: 3, x: 0.5, y: 0.85, size: 64, color: '#ffffff' };
      tracks.titles.push(clip);
      picked = clip.id;
    });
  }
  async function importFiles(files) {
    for (const file of files) {
      status('Importing ' + file.name);
      try {
        const res = await fetch('/api/upload?filename=' + encodeURIComponent(file.name), { method: 'POST', credentials: 'same-origin', body: file });
        const body = await res.json();
        if (!res.ok || body.ok === false) throw new Error(body.error || res.status);
      } catch (e) { toast('Import failed: ' + e.message); }
    }
    status('');
    load();
  }
  function split() {
    const hit = find(picked);
    if (!hit) return toast('Select a clip first.');
    const { track, clip } = hit, cut = time - clip.start;
    if (cut <= 0.05 || cut >= length(track, clip) - 0.05) return toast('Move the playhead inside the selected clip.');
    edit(tracks => {
      const right = { ...clip, id: uid(), start: time };
      if (track === 'titles') { right.duration = clip.duration - cut; clip.duration = cut; }
      else {
        const at = clip.in + cut * (track === 'video' ? clip.speed : 1);
        right.in = at; clip.out = at;
        if (track === 'video') { right.fadeIn = 0; clip.fadeOut = 0; }
      }
      tracks[track].push(right);
      picked = right.id;
    });
  }
  function remove() {
    if (!find(picked)) return;
    edit(tracks => { for (const [t] of TRACKS) tracks[t] = tracks[t].filter(c => c.id !== picked); picked = ''; });
  }

  /* ---------- playback: one renderer for the monitor and the export ---------- */
  function sound() {
    if (audio) return;
    audio = new AudioContext();
    mix = audio.createGain();
    monitor = audio.createGain();
    mix.connect(monitor).connect(audio.destination);
  }
  function source(clip, kind) {
    let s = pool.get(clip.id);
    if (s && s.src === clip.src) return s;
    if (s) release(s);
    const el = kind === 'image' ? new Image() : document.createElement(kind);
    s = { src: clip.src, el, kind, gain: null, node: null };
    if (kind !== 'image') { el.preload = 'auto'; el.playsInline = true; el.onseeked = el.onloadeddata = () => { if (!playing) paint(); }; }
    else el.onload = () => { if (!playing) paint(); };
    el.src = url(clip.src);
    pool.set(clip.id, s);
    return s;
  }
  function release(s) { s.node?.disconnect(); s.gain?.disconnect(); if (s.kind !== 'image') { s.el.pause(); s.el.removeAttribute('src'); s.el.load(); } }

  const activeAt = (track, t) => data.tracks[track].filter(c => t >= c.start && t < c.start + length(track, c));

  function sync() {
    if (!data) return;
    const live = new Set();
    for (const track of ['video', 'audio']) {
      for (const c of activeAt(track, time)) {
        const s = source(c, track === 'audio' ? 'audio' : extKind(c.src));
        live.add(c.id);
        if (s.kind === 'image') continue;
        const rate = track === 'video' ? c.speed : 1, want = c.in + (time - c.start) * rate;
        if (audio && !s.node) {
          s.node = audio.createMediaElementSource(s.el);
          s.gain = audio.createGain();
          s.node.connect(s.gain).connect(mix);
        }
        if (s.gain) s.gain.gain.value = c.volume; else s.el.volume = c.volume;
        s.el.playbackRate = rate;
        if (Math.abs(s.el.currentTime - want) > (playing ? 0.3 : 0.02) && !s.el.seeking) s.el.currentTime = want;
        if (playing && s.el.paused) s.el.play().catch(() => {});
        if (!playing && !s.el.paused) s.el.pause();
      }
    }
    for (const [id, s] of pool) if (!live.has(id) && s.kind !== 'image' && !s.el.paused) s.el.pause();
  }

  function paint() {
    if (!root || !data) return;
    const { width, height } = data;
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    ctx.globalAlpha = 1; ctx.filter = 'none';
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, width, height);
    for (const c of activeAt('video', time)) {
      const s = pool.get(c.id);
      if (!s) continue;
      const w = s.el.videoWidth || s.el.naturalWidth, hgt = s.el.videoHeight || s.el.naturalHeight;
      if (!w || (s.kind === 'video' && s.el.readyState < 2)) continue;
      const into = time - c.start, left = length('video', c) - into;
      ctx.globalAlpha = Math.min(1, c.fadeIn ? into / c.fadeIn : 1, c.fadeOut ? left / c.fadeOut : 1);
      ctx.filter = `brightness(${c.brightness}) contrast(${c.contrast}) saturate(${c.saturation})`;
      const k = Math.min(width / w, height / hgt);
      ctx.drawImage(s.el, (width - w * k) / 2, (height - hgt * k) / 2, w * k, hgt * k);
    }
    ctx.globalAlpha = 1; ctx.filter = 'none'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const t of activeAt('titles', time)) {
      ctx.font = `700 ${t.size * height / 1080}px system-ui, sans-serif`;
      ctx.shadowColor = 'rgba(0,0,0,.65)'; ctx.shadowBlur = 12;
      ctx.fillStyle = t.color;
      t.text.split('\n').forEach((line, i) => ctx.fillText(line, t.x * width, t.y * height + i * t.size * 1.15 * height / 1080));
    }
    ctx.shadowBlur = 0;
  }

  function position() {
    headEl.style.left = time * pps + 'px';
    timeEl.textContent = `${stamp(time)} / ${stamp(total())}`;
  }
  function seek(t) { time = Math.min(Math.max(0, t), total()); sync(); paint(); position(); }

  function tick(now) {
    if (!playing) return;
    time += Math.min(0.1, (now - lastTick) / 1000);
    lastTick = now;
    if (time >= total()) { time = total(); position(); return exporting ? exporting.stop() : pause(); }
    sync(); paint(); position();
    raf = requestAnimationFrame(tick);
  }
  async function play() {
    if (!total()) return;
    sound();
    await audio.resume();
    if (time >= total() - 0.02) time = 0;
    playing = true; playBtn.textContent = '❚❚';
    lastTick = performance.now();
    sync();
    raf = requestAnimationFrame(tick);
  }
  function pause() {
    playing = false; if (playBtn) playBtn.textContent = '▶';
    cancelAnimationFrame(raf);
    for (const s of pool.values()) if (s.kind !== 'image') s.el.pause();
  }

  /* ---------- export: records the monitor while it plays through once ---------- */
  async function exportVideo(button) {
    if (exporting) { exporting.cancelled = true; return exporting.stop(); }
    if (!total()) return toast('Add a clip to the timeline first.');
    pause(); sound(); await audio.resume();
    const type = ['video/mp4;codecs=avc1,mp4a.40.2', 'video/webm;codecs=vp9,opus', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t));
    const out = audio.createMediaStreamDestination();
    mix.connect(out);
    const stream = new MediaStream([...canvas.captureStream(data.fps).getVideoTracks(), ...out.stream.getAudioTracks()]);
    const recorder = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 10_000_000 });
    const chunks = [];
    recorder.ondataavailable = e => e.data.size && chunks.push(e.data);
    const run = { cancelled: false, stop: () => { if (recorder.state !== 'inactive') recorder.stop(); } };
    recorder.onstop = () => {
      pause(); mix.disconnect(out); exporting = null;
      button.textContent = 'Export'; root.classList.remove('vs-exporting');
      if (run.cancelled) return status('Export cancelled');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob(chunks, { type }));
      link.download = `nix-video-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.${type.startsWith('video/mp4') ? 'mp4' : 'webm'}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
      status('Exported ' + link.download);
    };
    time = 0; sync(); paint();
    exporting = run;
    button.textContent = 'Cancel export'; root.classList.add('vs-exporting');
    status('Exporting in real time. Keep this window visible.');
    recorder.start(1000);
    play();
  }

  /* ---------- drawing the interface ---------- */
  function status(text) { if (statusEl) statusEl.textContent = text; }

  function drawMedia() {
    mediaEl.replaceChildren(...media.map(m => h('button', { class: 'vs-item', title: m.src, onclick: () => add(m) },
      h('span', { class: 'vs-kind ' + m.kind }, m.kind), h('span', { class: 'vs-name' }, m.name))));
    if (!media.length) mediaEl.append(h('p', { class: 'vs-empty' }, 'No media yet. Import files, or put them in the project folder.'));
  }

  function drawTimeline() {
    const span = Math.max(total() + 10, (lanes.parentElement.clientWidth || 600) / pps);
    lanes.style.width = ruler.style.width = span * pps + 'px';
    const step = [1, 2, 5, 10, 30, 60, 300].find(s => s * pps >= 60) || 600;
    ruler.replaceChildren(...Array.from({ length: Math.ceil(span / step) }, (_, i) => h('span', { style: `left:${i * step * pps}px` }, stamp(i * step).slice(0, 5))));
    for (const [track] of TRACKS) {
      const lane = lanes.querySelector(`[data-track=${track}]`);
      lane.replaceChildren(...data.tracks[track].map(c => {
        const el = h('div', { class: `vs-clip ${track}${c.id === picked ? ' on' : ''}`, 'data-id': c.id, style: `left:${c.start * pps}px;width:${Math.max(6, length(track, c) * pps)}px` },
          h('i', { class: 'vs-grip l' }), h('span', {}, track === 'titles' ? c.text : nameOf(c.src)), h('i', { class: 'vs-grip r' }));
        el.addEventListener('pointerdown', e => drag(e, track, c));
        return el;
      }));
    }
    headEl.style.left = time * pps + 'px';
  }

  /* move a clip by its body, trim it by its ends */
  function drag(e, track, clip) {
    if (exporting) return;
    e.preventDefault(); e.stopPropagation();
    pause();
    const side = e.target.classList.contains('vs-grip') ? (e.target.classList.contains('l') ? 'l' : 'r') : '';
    const before = snapshot(), from = { ...clip }, x = e.clientX;
    const limit = extKind(clip.src || '') === 'image' || track === 'titles' ? Infinity : durations.get(clip.src) ?? Infinity;
    const rate = track === 'video' ? clip.speed : 1;
    picked = clip.id;
    const move = ev => {
      const dt = (ev.clientX - x) / pps;
      if (!side) clip.start = Math.max(0, from.start + dt);
      else if (track === 'titles') {
        if (side === 'r') clip.duration = Math.max(0.1, from.duration + dt);
        else { const d = Math.max(-from.start, Math.min(dt, from.duration - 0.1)); clip.start = from.start + d; clip.duration = from.duration - d; }
      } else if (side === 'r') clip.out = Math.min(limit, Math.max(clip.in + 0.1, from.out + dt * rate));
      else {
        const d = Math.max(-from.start, -from.in / rate, Math.min(dt, (from.out - from.in) / rate - 0.1));
        clip.in = from.in + d * rate; clip.start = from.start + d;
      }
      drawTimeline();
    };
    const up = () => {
      removeEventListener('pointermove', move); removeEventListener('pointerup', up);
      settle();
      if (snapshot() !== before) { remember(before); changed(); } else draw();
    };
    addEventListener('pointermove', move); addEventListener('pointerup', up);
    drawTimeline(); drawInspector();
  }

  const FIELDS = {
    video: [['speed', 'Speed', 0.25, 4, 0.05], ['volume', 'Volume', 0, 1, 0.05], ['brightness', 'Brightness', 0, 2, 0.05], ['contrast', 'Contrast', 0, 2, 0.05],
      ['saturation', 'Saturation', 0, 2, 0.05], ['fadeIn', 'Fade in (s)', 0, 3, 0.1], ['fadeOut', 'Fade out (s)', 0, 3, 0.1]],
    audio: [['volume', 'Volume', 0, 1, 0.05]],
    titles: [['duration', 'Duration (s)', 0.5, 20, 0.1], ['size', 'Size', 16, 240, 2], ['x', 'Across', 0, 1, 0.01], ['y', 'Down', 0, 1, 0.01]]
  };
  function drawInspector() {
    const hit = data && find(picked);
    if (!hit) return inspectorEl.replaceChildren(h('p', { class: 'vs-empty' }, 'Select a clip to adjust it.'));
    const { track, clip } = hit;
    const rows = [h('h4', {}, track === 'titles' ? 'Title' : nameOf(clip.src))];
    if (track === 'titles') {
      const text = h('textarea', { rows: 2 });
      text.value = clip.text;
      text.addEventListener('change', () => edit(() => { clip.text = text.value; }));
      const color = h('input', { type: 'color', value: clip.color });
      color.addEventListener('change', () => edit(() => { clip.color = color.value; }));
      rows.push(h('label', {}, 'Text', text), h('label', {}, 'Colour', color));
    }
    for (const [key, label, min, max, step] of FIELDS[track]) {
      const out = h('output', {}, String(+clip[key].toFixed(2)));
      const range = h('input', { type: 'range', min, max, step });
      range.value = clip[key];
      let before = '';
      range.addEventListener('input', () => { before ||= snapshot(); clip[key] = +range.value; out.textContent = range.value; sync(); paint(); });
      range.addEventListener('change', () => { if (!before) return; settle(); remember(before); before = ''; changed(); });
      rows.push(h('label', {}, h('span', {}, label, out), range));
    }
    inspectorEl.replaceChildren(...rows);
  }

  function draw() {
    if (!root || !data) return;
    drawMedia(); drawTimeline(); drawInspector();
    seek(time);
  }

  function build() {
    const btn = (label, title, run) => h('button', { class: 'vs-btn', title, 'aria-label': title, onclick: e => run(e.currentTarget) }, label);
    const file = h('input', { type: 'file', multiple: true, accept: 'video/*,image/*,audio/*', hidden: true });
    file.addEventListener('change', () => { importFiles([...file.files]); file.value = ''; });
    canvas = h('canvas', { class: 'vs-canvas', width: 1920, height: 1080 });
    ctx = canvas.getContext('2d');
    ruler = h('div', { class: 'vs-ruler' });
    headEl = h('div', { class: 'vs-head' });
    lanes = h('div', { class: 'vs-lanes' }, ...TRACKS.map(([t]) => h('div', { class: 'vs-lane', 'data-track': t })));
    mediaEl = h('div', { class: 'vs-list' });
    inspectorEl = h('div', { class: 'vs-inspect' });
    timeEl = h('span', { class: 'vs-time' });
    statusEl = h('span', { class: 'vs-status', role: 'status' });
    playBtn = btn('▶', 'Play or pause (Space)', () => playing ? pause() : play());
    const scroll = h('div', { class: 'vs-scroll' }, ruler, lanes, headEl);
    scroll.addEventListener('pointerdown', e => {
      if (exporting) return;
      const to = ev => seek((ev.clientX - ruler.getBoundingClientRect().left) / pps);
      if (!e.target.closest('.vs-ruler') && picked) { picked = ''; drawTimeline(); drawInspector(); }
      to(e);
      const up = () => { removeEventListener('pointermove', to); removeEventListener('pointerup', up); };
      addEventListener('pointermove', to); addEventListener('pointerup', up);
    });
    const zoom = h('input', { type: 'range', min: 10, max: 200, value: pps, 'aria-label': 'Timeline zoom' });
    zoom.addEventListener('input', () => { pps = +zoom.value; if (data) { drawTimeline(); position(); } });

    root = h('section', { class: 'vstudio', id: 'studio', 'aria-label': 'Video studio' },
      h('header', { class: 'vs-bar' }, h('strong', {}, 'Video Studio'), statusEl,
        btn('Import', 'Import media', () => file.click()), btn('Title', 'Add a title at the playhead', addTitle),
        btn('Split', 'Split at the playhead (S)', split), btn('Delete', 'Delete the selected clip (Del)', remove),
        btn('Undo', 'Undo (Ctrl+Z)', () => travel(undo, redo)), btn('Redo', 'Redo (Ctrl+Y)', () => travel(redo, undo)),
        btn('Export', 'Export the video', exportVideo), btn('✕', 'Close the studio', () => close(true)), file),
      h('div', { class: 'vs-media' }, h('h3', {}, 'Media'), mediaEl),
      h('div', { class: 'vs-monitor' }, h('div', { class: 'vs-screen' }, canvas), h('div', { class: 'vs-transport' }, playBtn, timeEl, zoom)),
      h('div', { class: 'vs-side' }, h('h3', {}, 'Inspector'), inspectorEl),
      h('div', { class: 'vs-timeline' }, h('div', { class: 'vs-labels' }, h('span'), ...TRACKS.map(([, l]) => h('span', {}, l))), scroll));
  }

  /* ---------- the transform ---------- */
  function morph(change) {
    if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return change();
    document.startViewTransition(change);
  }
  function open() {
    if (root) return;
    project = N.sidebar.active() || '';
    data = null; rev = ''; media = []; broken = ''; time = 0; picked = ''; dirty = false;
    undo.length = redo.length = 0;
    build();
    morph(() => {
      $('#app').insertBefore(root, $('#app .stage'));
      document.body.classList.add('studio');
      toggle.setAttribute('aria-pressed', 'true');
    });
    load();
    pollTimer = setInterval(() => { if (!document.hidden && !saveTimer) load(); }, 2000);
  }
  function close(byUser) {
    if (!root) return;
    if (byUser) dismissed = true;
    exporting && (exporting.cancelled = true, exporting.stop());
    pause(); clearInterval(pollTimer);
    if (saveTimer) { clearTimeout(saveTimer); save(); }
    for (const s of pool.values()) release(s);
    pool.clear();
    const gone = root;
    root = null;
    morph(() => { gone.remove(); document.body.classList.remove('studio'); toggle.setAttribute('aria-pressed', 'false'); });
  }

  const toggle = h('button', { class: 'ibtn vs-toggle', title: 'Video studio', 'aria-label': 'Video studio', 'aria-pressed': 'false', onclick: () => root ? close(true) : (dismissed = false, open()) });
  toggle.innerHTML = '<svg class="ic" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14M3 12h18"/></svg>';
  $('.top-right').prepend(toggle);

  on('task-start', message => {
    const text = String(message || '');
    if (!dismissed && innerWidth >= 1000 && WANTS.test(text) && !CODE.test(text)) open();
  });
  on('run-ended', () => { if (root && !saveTimer) load(); });
  on('crumbs', () => {
    if (!root || (N.sidebar.active() || '') === project) return;
    close(false);
    open();
  });
  /* settings and the other pages take the whole window */
  on('route', name => { if (name !== 'chat') close(false); });
  addEventListener('keydown', e => {
    if (!root || e.target.closest('input,textarea,[contenteditable]')) return;
    const key = e.key.toLowerCase();
    if (e.code === 'Space') playing ? pause() : play();
    else if (key === 's' && !e.ctrlKey) split();
    else if (key === 'delete') remove();
    else if (key === 'z' && e.ctrlKey) travel(undo, redo);
    else if (key === 'y' && e.ctrlKey) travel(redo, undo);
    else return;
    e.preventDefault();
  });
})();
