/* Omni Studio's engine: draws a composition (omni/comp.json) with three.js.
   Every layer is a plane or a mesh in one 3D space; effects are shader passes; layers are stacked with blend modes. */
(() => {
  const RAD = Math.PI / 180, FOV = 40;
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const out = q => 1 - (1 - clamp(q)) ** 3, smooth = q => q * q * (3 - 2 * q);
  const back = q => { q = clamp(q); return 1 + 2.7 * (q - 1) ** 3 + 1.7 * (q - 1) ** 2; };

  let loading = null;
  const ready = () => loading ||= window.THREE ? Promise.resolve() : new Promise((done, fail) => {
    const tag = document.createElement('script');
    tag.src = 'assets/vendor/three.min.js';
    tag.onload = done; tag.onerror = () => { loading = null; fail(new Error('the 3D engine did not load')); };
    document.head.append(tag);
  });

  /* ---------- time ---------- */
  function at(layer, prop, t) {
    const keys = layer.keys?.[prop];
    if (!keys?.length) return layer[prop];
    return along(keys, t);
  }
  /* the same curves as tools/omni.py: a third item on a key is how the value leaves it */
  const EASES = { linear: [1 / 3, 1 / 3, 2 / 3, 2 / 3], in: [.32, 0, .67, 0], out: [.33, 1, .68, 1], inout: [.65, 0, .35, 1],
    snap: [.16, 1, .3, 1], whip: [.87, 0, .13, 1], back: [.34, 1.56, .64, 1], anticipate: [.36, 0, .66, -.56] };
  function eased(q, ease) {
    if (!ease || ease === 'smooth') return smooth(q);
    if (ease === 'hold') return 0;
    if (ease === 'spring') return 1 - Math.exp(-6 * q) * Math.cos(4.5 * Math.PI * q);
    if (ease === 'bounce') { const [, b, up] = [[1 / 2.75, 0, 0], [2 / 2.75, 1.5, .75], [2.5 / 2.75, 2.25, .9375], [9, 2.625, .984375]].find(x => q < x[0]); return 7.5625 * (q - b / 2.75) ** 2 + up; }
    const c = Array.isArray(ease) ? ease : EASES[ease];
    if (!c) return smooth(q);
    let low = 0, high = 1, s = .5;
    for (let i = 0; i < 24; i++) { s = (low + high) / 2; if (3 * (1 - s) ** 2 * s * c[0] + 3 * (1 - s) * s * s * c[2] + s ** 3 < q) low = s; else high = s; }
    s = (low + high) / 2;
    return 3 * (1 - s) ** 2 * s * c[1] + 3 * (1 - s) * s * s * c[3] + s ** 3;
  }
  function along(keys, t) {
    if (t <= keys[0][0]) return keys[0][1];
    for (let i = 1; i < keys.length; i++) {
      const [a, va, ease] = keys[i - 1], [b, vb] = keys[i];
      if (t < b) return va + (vb - va) * eased((t - a) / Math.max(b - a, 1e-6), ease);
    }
    return keys[keys.length - 1][1];
  }
  /* which second of a clip is seen: keys on "in" remap its time, otherwise it just plays */
  const seen = (l, t) => l.keys?.in?.length ? along(l.keys.in, t) : l.in + (t - l.start) * (l.speed || 1);
  /* layers that only cut others are never drawn themselves */
  const mattes = comp => new Set(comp.layers.map(l => l.matte).filter(Boolean));
  /* one exported frame with the blur of a real shutter: the frame is the average of the moments the shutter was open */
  async function blurred(engine, canvas, pad, t) {
    await engine.settle(t);
    const open = (engine.comp.blur || 0) / 360 / engine.comp.fps, many = 12;
    if (!open) return canvas;
    if (pad.width !== canvas.width || pad.height !== canvas.height) { pad.width = canvas.width; pad.height = canvas.height; }
    const g = pad.getContext('2d');
    g.globalAlpha = 1; g.drawImage(canvas, 0, 0);
    engine.still = t;   /* a cut inside the open shutter must not mix two shots */
    try { for (let i = 1; i < many; i++) { engine.render(t + open * i / many); g.globalAlpha = 1 / (i + 1); g.drawImage(canvas, 0, 0); } } finally { engine.still = null; }
    return pad;
  }
  const shown = (l, t) => l.visible && t >= l.start && t < l.end;

  /* entrances: k goes 0 to 1 as the layer arrives (or 1 to 0 as it leaves) */
  const MOTION = {
    fade: k => ({ o: k }), rise: k => ({ o: k, y: 120 * (1 - out(k)) }), drop: k => ({ o: k, y: -120 * (1 - out(k)) }),
    'slide-left': k => ({ o: clamp(k * 3), x: 500 * (1 - out(k)) }), 'slide-right': k => ({ o: clamp(k * 3), x: -500 * (1 - out(k)) }),
    pop: k => ({ o: clamp(k * 3), s: back(k) }), zoom: k => ({ o: k, s: 2 - out(k) }), spin: k => ({ o: k, s: out(k), rz: -180 * (1 - out(k)) }),
    flip: k => ({ o: clamp(k * 3), ry: 90 * (1 - back(k)) })
  };
  const LOOP = {
    float: t => ({ y: 12 * Math.sin(t * 2.1) }), swing: t => ({ rz: 6 * Math.sin(t * 2.4) }), pulse: t => ({ s: 1 + .05 * Math.sin(t * 4) }),
    spin: t => ({ rz: t * 60 }), orbit: t => ({ ry: t * 50 }), shake: t => ({ x: 6 * Math.sin(t * 37), y: 5 * Math.sin(t * 43) })
  };
  /* one letter, word or line of a text layer as it arrives */
  const TEXT = {
    fade: k => ({ o: k }), rise: k => ({ o: k, y: .7 * (1 - out(k)) }), drop: k => ({ o: k, y: -.7 * (1 - out(k)) }), pop: k => ({ o: clamp(k * 3), s: back(k) }),
    typewriter: k => ({ o: k > 0 ? 1 : 0 }), decode: (k, c, t) => ({ o: clamp(k * 4), c: k < 1 && c.trim() ? 'ABCDEFGHKMNPRSTXZ0123456789#%&'[Math.floor(Math.abs(Math.sin(c.charCodeAt(0) * 7 + Math.floor(t * 22))) * 29)] : c }),
    wave: (k, c, t, i) => ({ o: k, y: .16 * Math.sin(t * 4 - i * .5) }), flip: k => ({ o: clamp(k * 3), sx: back(k) }), spin: k => ({ o: k, r: -120 * (1 - out(k)), s: out(k) }),
    spread: (k, c, t, i, n) => ({ o: k, x: (i - (n - 1) / 2) * .5 * (1 - out(k)) }), blurin: k => ({ o: k, s: 1 + .6 * (1 - out(k)), b: 14 * (1 - k) })
  };

  /* ---------- joined and right-to-left writing ---------- */
  /* these scripts change shape with their neighbours or run right to left, so their words are drawn whole and never letter by letter */
  const JOINED = /[\p{Script=Arabic}\p{Script=Syriac}\p{Script=Mandaic}\p{Script=Nko}\p{Script=Adlam}\p{Script=Mongolian}\p{Script=Devanagari}\p{Script=Bengali}\p{Script=Gurmukhi}\p{Script=Gujarati}\p{Script=Oriya}\p{Script=Tamil}\p{Script=Telugu}\p{Script=Kannada}\p{Script=Malayalam}\p{Script=Sinhala}]/u;
  const ARABIC = /[\p{Script=Arabic}\p{Script=Syriac}\p{Script=Thaana}]/u;
  const RTL = /[\p{Script=Arabic}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Hebrew}\p{Script=Mandaic}\p{Script=Samaritan}\p{Script=Nko}\p{Script=Adlam}\u200f]/u;
  const whole = line => JOINED.test(line) || RTL.test(line);
  const PAIRS = { '(': ')', '[': ']', '{': '}' };
  const kind = ch => /[\u0660-\u0669\u066b\u066c]/.test(ch) ? 'AN' : /[0-9\u06f0-\u06f9]/.test(ch) ? 'EN' : /[+-]/.test(ch) ? 'ES' : /[#%\u00b0\u2030\u066a]|\p{Sc}/u.test(ch) ? 'ET' : /[,.:/\u00a0\u060c]/.test(ch) ? 'CS'
    : /\p{Mn}|\p{Me}/u.test(ch) ? 'NSM' : ch === '\u200e' ? 'L' : ch === '\u200f' ? 'R' : /\p{Cf}/u.test(ch) ? 'NSM' : /\p{L}|\p{Mc}|\p{N}/u.test(ch) ? ARABIC.test(ch) ? 'AL' : RTL.test(ch) ? 'R' : 'L' : 'ON';
  /* the Unicode bidirectional rules (UAX 9) for one line, without embeddings: a level for each character, odd ones run right to left.
     The first strong letter sets the direction of the line; start it with U+200F or U+200E to force one */
  function levels(chars) {
    const k = chars.map(kind), n = k.length, first = k.find(x => x === 'L' || x === 'R' || x === 'AL'), base = first === 'R' || first === 'AL' ? 1 : 0, own = base ? 'R' : 'L';
    let last = own;
    for (let i = 0; i < n; i++) {
      if (k[i] === 'NSM') k[i] = i ? k[i - 1] : own;
      if (k[i] === 'L' || k[i] === 'R' || k[i] === 'AL') last = k[i]; else if (k[i] === 'EN' && last === 'AL') k[i] = 'AN';
    }
    for (let i = 0; i < n; i++) if (k[i] === 'AL') k[i] = 'R';
    for (let i = 1; i < n - 1; i++) if (k[i - 1] === k[i + 1] && (k[i - 1] === 'EN' && /^[EC]S$/.test(k[i]) || k[i - 1] === 'AN' && k[i] === 'CS')) k[i] = k[i - 1];
    for (let i = 1; i < n; i++) if (k[i] === 'ET' && k[i - 1] === 'EN') k[i] = 'EN';
    for (let i = n - 2; i >= 0; i--) if (k[i] === 'ET' && k[i + 1] === 'EN') k[i] = 'EN';
    last = own;
    for (let i = 0; i < n; i++) { if (/^(ES|ET|CS)$/.test(k[i])) k[i] = 'ON'; if (k[i] === 'L' || k[i] === 'R') last = k[i]; else if (k[i] === 'EN' && last === 'L') k[i] = 'L'; }
    const way = x => x === 'L' ? 'L' : x === 'ON' ? '' : 'R', open = [], pairs = [];
    for (let i = 0; i < n; i++) if (k[i] === 'ON') {   /* brackets follow what is inside them */
      if (PAIRS[chars[i]]) open.push(i);
      else for (let j = open.length - 1; j >= 0; j--) if (PAIRS[chars[open[j]]] === chars[i]) { pairs.push([open[j], i]); open.length = j; break; }
    }
    for (const [a, b] of pairs.sort((p, q) => p[0] - q[0])) {
      const inside = k.slice(a + 1, b).map(way);
      if (inside.includes(own)) k[a] = k[b] = own;
      else if (inside.some(Boolean)) k[a] = k[b] = k.slice(0, a).map(way).filter(Boolean).at(-1) || own;
    }
    for (let i = 0; i < n; i++) if (k[i] === 'ON') {
      let j = i; while (j < n && k[j] === 'ON') j++;
      const before = i ? way(k[i - 1]) : own, after = j < n ? way(k[j]) : own;
      k.fill(before === after ? before : own, i, j); i = j - 1;
    }
    const level = k.map(x => base ? x === 'R' ? 1 : 2 : x === 'L' ? 0 : x === 'R' ? 1 : 2);
    for (let i = n - 1; i >= 0 && !chars[i].trim(); i--) level[i] = base;
    return level;
  }
  /* a line as whole words in reading order, each with its place on the line. A word such as "x2-<Arabic>" has a part for each direction */
  function wordsOf(c, line, spacing) {
    const chars = [...line], level = levels(chars), parts = [], row = [];
    let word = null;
    chars.forEach((ch, i) => {
      const blank = !ch.trim(), near = parts.at(-1);
      if (near && near.blank === blank && near.level === level[i]) { near.text += ch; return; }
      const part = { text: ch, level: level[i], blank };
      parts.push(part);
      if (blank) word = null; else { if (!word) row.push(word = { ch: '', parts: [] }); word.parts.push(part); }
    });
    for (const p of parts) {
      p.dir = p.level % 2 ? 'rtl' : 'ltr'; p.gap = JOINED.test(p.text) ? 0 : spacing;   /* spacing would pull joined letters apart */
      c.direction = p.dir; c.letterSpacing = `${p.gap}px`; p.w = c.measureText(p.text).width;
    }
    c.direction = 'inherit'; c.letterSpacing = '0px';
    const order = [...parts];
    for (const least of [2, 1]) for (let i = 0; i < order.length; i++) if (order[i].level >= least) {
      let j = i; while (j < order.length && order[j].level >= least) j++;
      order.splice(i, j - i, ...order.slice(i, j).reverse()); i = j - 1;
    }
    let x = 0;
    for (const p of order) { p.x = x; x += p.w; }
    row.wide = x - (order.at(-1)?.gap || 0); row.whole = true;
    for (const g of row) {
      g.ch = g.parts.map(p => p.text).join('');
      g.x = Math.min(...g.parts.map(p => p.x)); g.mid = (g.x + Math.max(...g.parts.map(p => p.x + p.w))) / 2;
    }
    return row;
  }
  /* decode for a whole word: one code sign for each letter. Arabic gets its own digits, which never join */
  const coded = (p, t) => [...p.text].filter(ch => !/\p{M}|\p{Cf}/u.test(ch)).map(ch => { const code = TEXT.decode(0, ch, t).c; return whole(ch) ? String.fromCharCode((ARABIC.test(ch) ? 0x660 : 48) + code.charCodeAt(0) % 10) : code; }).join('');

  /* ---------- shaders ---------- */
  const VERT = 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }';
  const FLAT = 'varying vec2 vUv; void main(){ vUv=uv; gl_Position=vec4(position.xy,0.,1.); }';
  const HELP = `precision highp float; varying vec2 vUv; uniform sampler2D tex, src; uniform vec2 res; uniform float time; uniform int pass;
    const float TAU=6.2831853; float luma(vec3 c){ return dot(c,vec3(.299,.587,.114)); }
    float hash(vec2 p){ vec3 q=fract(vec3(p.xyx)*.1031); q+=dot(q,q.yzx+33.33); return fract((q.x+q.y)*q.z); }
    float noise(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f); return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+vec2(1.,1.)),f.x),f.y); }\n`;
  const BLENDS = ['normal', 'add', 'screen', 'multiply', 'overlay', 'softlight', 'difference', 'darken', 'lighten'];
  const BLEND = `precision highp float; varying vec2 vUv; uniform sampler2D under, over; uniform int mode;
    float one(float b,float s){ if(mode==1) return min(1.,b+s); if(mode==2) return 1.-(1.-b)*(1.-s); if(mode==3) return b*s;
      if(mode==4) return b<.5?2.*b*s:1.-2.*(1.-b)*(1.-s); if(mode==5) return (1.-2.*s)*b*b+2.*s*b; if(mode==6) return abs(b-s); if(mode==7) return min(b,s); if(mode==8) return max(b,s); return s; }
    void main(){ vec4 b=texture2D(under,vUv), s=texture2D(over,vUv); vec3 c=s.a>0.?s.rgb/s.a:vec3(0.); vec3 m=vec3(one(b.r,c.r),one(b.g,c.g),one(b.b,c.b)); gl_FragColor=vec4(mix(b.rgb,m,s.a),max(b.a,s.a)); }`;
  const BLUR = 20;

  class Engine {
    constructor(canvas, { url, model, effects, redraw }) {
      Object.assign(this, { canvas, url, loadModel: model, effects: effects || {}, redraw: redraw || (() => {}) });
      this.quality = 1; this.items = new Map(); this.programs = new Map(); this.problems = {}; this.orbit = null; this.comp = null; this.audio = null;
      this.start(canvas);
    }
    start(canvas) {
      const T = THREE;
      this.gl = new T.WebGLRenderer({ canvas, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
      this.gl.autoClear = false;
      this.gl.shadowMap.enabled = true; this.gl.shadowMap.type = T.PCFSoftShadowMap;
      this.gl.debug.checkShaderErrors = true;
      this.plane = new T.PlaneGeometry(1, 1);
      this.full = new T.Mesh(new T.PlaneGeometry(2, 2)); this.full.frustumCulled = false;
      this.fullScene = new T.Scene(); this.fullScene.add(this.full);
      this.scene = new T.Scene(); this.cam = new T.PerspectiveCamera(FOV, 1, 1, 100000);
      this.copy = this.shader(FLAT, 'varying vec2 vUv; uniform sampler2D tex; void main(){ gl_FragColor=texture2D(tex,vUv); }', { tex: null });
      this.lay = this.shader(FLAT, 'varying vec2 vUv; uniform sampler2D tex; void main(){ gl_FragColor=texture2D(tex,vUv); }', { tex: null }, true);
      this.mix = this.shader(FLAT, BLEND, { under: null, over: null, mode: 0 });
      this.grid = new T.GridHelper(4000, 40, 0x5a78ff, 0x2a3358);
      this.frame = new T.LineSegments(new T.EdgesGeometry(this.plane), new T.LineBasicMaterial({ color: 0x8fb4ff }));
    }
    shader(vertexShader, fragmentShader, values, over) {
      const T = THREE, uniforms = {};
      for (const [k, v] of Object.entries(values)) uniforms[k] = { value: v };
      return new T.ShaderMaterial({ vertexShader, fragmentShader, uniforms, transparent: !!over, depthTest: false, depthWrite: false,
        ...(over ? { blending: T.CustomBlending, blendSrc: T.OneFactor, blendDst: T.OneMinusSrcAlphaFactor, blendSrcAlpha: T.OneFactor, blendDstAlpha: T.OneMinusSrcAlphaFactor } : { blending: T.NoBlending }) });
    }
    resize() {
      const T = THREE, w = Math.max(16, Math.round(this.comp.width * this.quality)), h = Math.max(16, Math.round(this.comp.height * this.quality));
      if (this.w === w && this.h === h) return;
      this.w = w; this.h = h;
      this.gl.setSize(w, h, false);
      for (const t of this.targets || []) t.dispose();
      const smoothEdges = this.gl.capabilities.isWebGL2;
      const target = many => { const t = many && smoothEdges ? new T.WebGLMultisampleRenderTarget(w, h, { format: T.RGBAFormat }) : new T.WebGLRenderTarget(w, h, { format: T.RGBAFormat }); if (t.samples) t.samples = 4; return t; };
      this.targets = [target(false), target(false), target(true), target(false), target(false), target(false), target(false), target(false)];
      [this.sum, this.sum2, this.one, this.fxA, this.fxB, this.keep, this.held, this.cut] = this.targets;
    }
    dispose() {
      for (const id of [...this.items.keys()]) this.drop(id);
      for (const t of this.targets || []) t.dispose();
      for (const p of this.programs.values()) p?.dispose();
      this.gl.dispose(); this.gl.forceContextLoss?.();
    }

    /* ---------- content of each layer ---------- */
    drop(id) {
      const it = this.items.get(id);
      if (!it) return;
      this.items.delete(id);
      it.tex?.dispose(); it.mat?.dispose(); it.lit?.dispose(); it.depth?.dispose();
      if (it.media) { it.node?.disconnect(); it.gain?.disconnect(); it.media.pause(); it.media.removeAttribute('src'); it.media.load(); }
      it.group?.traverse(o => { o.geometry?.dispose(); if (o.material) { o.material.map?.dispose(); o.material.dispose(); } });
    }
    setComp(comp) {
      this.comp = comp;
      const live = new Set(comp.layers.map(l => l.id));
      for (const id of [...this.items.keys()]) if (!live.has(id)) this.drop(id);
      this.resize();
    }
    item(l) {
      let it = this.items.get(l.id);
      if (it && it.src !== (l.src || '')) { this.drop(l.id); it = null; }
      if (it) return it;
      it = { src: l.src || '', w: 0, h: 0, stamp: '' };
      this.items.set(l.id, it);
      const T = THREE;
      if (l.type === 'image') {
        const img = it.img = new Image();
        it.wait = new Promise(done => {
          img.onload = () => { it.w = img.naturalWidth || 512; it.h = img.naturalHeight || 512; it.tex = this.texture(img, true); done(); this.redraw(); };
          img.onerror = () => { it.failed = true; done(); this.redraw(); };
        });
        img.src = this.url(l.src);
      } else if (l.type === 'video' || l.type === 'audio') {
        const m = it.media = document.createElement(l.type);
        m.preload = 'auto'; m.playsInline = true;
        it.wait = new Promise(done => {
          m.onloadeddata = () => { it.w = m.videoWidth; it.h = m.videoHeight; it.length = m.duration; if (l.type === 'video') it.tex = this.texture(m); done(); this.redraw(); };
          m.onerror = () => { it.failed = true; done(); };
        });
        m.onseeked = () => { if (it.tex) it.tex.needsUpdate = true; if (!this.playing) this.redraw(); };
        m.src = this.url(l.src);
      } else if (l.type === 'model') {
        it.wait = this.loadModel(l.src).then(data => this.mesh(it, data, l), () => { it.failed = true; }).then(() => this.redraw());
      } else if (l.type === 'text' || l.type === 'shape') {
        it.canvas = document.createElement('canvas'); it.ctx = it.canvas.getContext('2d');
      } else if (l.type === 'solid' || l.type === 'adjustment') {
        it.canvas = document.createElement('canvas'); it.canvas.width = 2; it.canvas.height = 256; it.ctx = it.canvas.getContext('2d');
      }
      return it;
    }
    texture(source, mips) {
      const t = new THREE.Texture(source);
      t.premultiplyAlpha = true; t.generateMipmaps = !!mips && this.gl.capabilities.isWebGL2; t.minFilter = t.generateMipmaps ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
      t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; t.anisotropy = 4; t.needsUpdate = true;
      return t;
    }
    mesh(it, data, l) {
      const T = THREE, folder = l.src.slice(0, l.src.lastIndexOf('/') + 1);
      it.group = new T.Group(); it.box = data.box;
      return Promise.all(data.parts.map(part => new Promise(done => {
        const g = new T.BufferGeometry();
        g.setAttribute('position', new T.Float32BufferAttribute(part.p, 3));
        g.setAttribute('normal', new T.Float32BufferAttribute(part.n, 3));
        g.setAttribute('uv', new T.Float32BufferAttribute(part.u, 2));
        const m = new T.MeshStandardMaterial({ color: new T.Color(...part.color), side: T.DoubleSide });
        m.userData.color = m.color.clone(); m.userData.map = !!part.tex;
        if (part.metal !== undefined) { m.userData.own = part; m.envMap = this.studio(); m.envMapIntensity = .5; m.emissive.setRGB(...part.glow.map(v => Math.min(1.2, v * .3))); }
        this.buildable(m);
        const mesh = new T.Mesh(g, m); mesh.userData.part = part;
        it.group.add(mesh);
        if (!part.tex) return done();
        new T.TextureLoader().load(this.url(folder + part.tex), map => { map.anisotropy = 4; m.map = map; it.map = map; m.needsUpdate = true; done(); }, undefined, done);
      })));
    }

    /* a photo studio to reflect: a pale room with soft boxes, so metal and glass look like metal and glass */
    studio() {
      if (this.env) return this.env;
      const T = THREE, room = new T.Scene(), box = (w, h, x, y, z, power) => { const p = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ color: new T.Color(power, power, power), side: T.DoubleSide })); p.position.set(x, y, z); p.lookAt(0, 0, 0); room.add(p); };
      room.background = new T.Color(.34, .38, .44);
      box(7, 5, -7, 7, 5, 5); box(3, 8, 8, 2, 3, 2.4); box(9, 3, 0, 8, -6, 3.2); box(20, 20, 0, -9, 0, .16);
      const maker = new T.PMREMGenerator(this.gl); this.env = maker.fromScene(room, .03).texture; maker.dispose();
      return this.env;
    }
    /* build 0..1 lets a model appear as pixels, along a scan line, or out of noise */
    buildable(m) {
      const u = m.userData.build = { uBuild: { value: 1 }, uBy: { value: 0 }, uEdge: { value: new THREE.Color('#7ac2c9') } };
      m.onBeforeCompile = s => {
        Object.assign(s.uniforms, u);
        s.vertexShader = 'varying vec3 vSpot;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvSpot=position;');
        s.fragmentShader = `varying vec3 vSpot; uniform float uBuild,uBy; uniform vec3 uEdge;
          float hs(vec3 p){ return fract(sin(dot(p,vec3(12.9898,78.233,37.719)))*43758.5453); }
          float ns(vec3 p){ vec3 i=floor(p),f=fract(p); f=f*f*(3.-2.*f); return mix(mix(mix(hs(i),hs(i+vec3(1,0,0)),f.x),mix(hs(i+vec3(0,1,0)),hs(i+vec3(1,1,0)),f.x),f.y),mix(mix(hs(i+vec3(0,0,1)),hs(i+vec3(1,0,1)),f.x),mix(hs(i+vec3(0,1,1)),hs(i+vec3(1,1,1)),f.x),f.y),f.z); }
          ` + s.fragmentShader.replace('#include <dithering_fragment>', `#include <dithering_fragment>
          if(uBuild<.999){ float up=vSpot.y+.5, m=uBy<.5?mix(floor(up*22.)/22.,hs(floor(vSpot*22.)),.4):uBy<1.5?up:mix(up,ns(vSpot*9.),.7);
            float gap=uBuild*1.08-m; if(gap<0.) discard; gl_FragColor.rgb+=uEdge*(1.-smoothstep(0.,.07,gap))*1.6*gl_FragColor.a; }`);
      };
    }

    drawText(l, it, t) {
      const c = it.ctx, into = t - l.start, left = l.end - t, size = at(l, 'size', t), spacing = at(l, 'spacing', t);
      const ratio = clamp(this.quality * Math.max(1, at(l, 'scale', t) / 100), .25, 3), lines = l.text.split('\n');
      /* lines with joined or right-to-left writing move by word where others move by letter */
      const pieces = l.by === 'line' ? lines.length : lines.reduce((n, line) => n + (l.by === 'word' || whole(line) ? line.split(/\s+/).filter(Boolean).length : [...line.replace(/\s/g, '')].length), 0);
      const inTime = l.anim === 'none' ? 0 : l.animTime + l.stagger * Math.max(0, pieces - 1);
      const outTime = l.animOut === 'none' ? 0 : l.animTime + l.stagger * Math.max(0, pieces - 1);
      const moving = l.anim === 'wave' || into < inTime || left < outTime;
      const stamp = JSON.stringify([l.text, l.font, l.weight, l.color, l.stroke, l.align, size, spacing, ratio, moving ? [t, l.anim, l.animOut, l.by, l.animTime, l.stagger] : 0]);
      if (it.stamp === stamp) return;
      it.stamp = stamp;
      const font = `${l.weight} ${size}px "${l.font}", system-ui, sans-serif`;
      c.font = font;
      const rows = lines.map(line => whole(line) ? wordsOf(c, line, spacing) : [...line].map(ch => ({ ch, w: c.measureText(ch).width + spacing })));
      /* measure whole prefixes, so kerning stays right */
      rows.forEach(row => { if (row.whole) return; let text = '', x = 0; for (const g of row) { text += g.ch; const next = c.measureText(text).width + spacing * [...text].length; g.x = x; g.w = next - x; x = next; } row.wide = x - (row.length ? spacing : 0); });
      const wide = Math.max(1, ...rows.map(r => r.wide)), step = size * 1.16, pad = size * .9;
      it.w = wide + pad * 2; it.h = step * rows.length + pad * 2;
      it.inner = [wide, step * rows.length];
      const cw = Math.min(4096, Math.ceil(it.w * ratio)), ch = Math.min(4096, Math.ceil(it.h * ratio));
      if (it.canvas.width !== cw || it.canvas.height !== ch) { it.canvas.width = cw; it.canvas.height = ch; it.tex?.dispose(); it.tex = null; }
      c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, cw, ch);
      c.font = font; c.textBaseline = 'middle'; c.textAlign = 'center'; c.fillStyle = l.color; c.lineJoin = 'round';
      if (l.stroke) { c.strokeStyle = l.stroke; c.lineWidth = size * .08; }
      let piece = 0;
      rows.forEach((row, r) => {
        const from = pad + (l.align === 'left' ? 0 : l.align === 'right' ? wide - row.wide : (wide - row.wide) / 2);
        const y = pad + step * (r + .5);
        let inWord = false;
        if (l.by === 'line' && r) piece++;
        for (const g of row) {
          const blank = !g.ch.trim();
          if (blank) { if (l.by === 'word' && inWord) piece++; inWord = false; continue; }
          inWord = true;
          const i = piece;
          if (l.by === 'letter' || l.by === 'word' && row.whole) piece++;
          let p = {};
          if (l.anim !== 'none') { const k = clamp((into - i * l.stagger) / l.animTime); if (k < 1 || l.anim === 'wave') p = TEXT[l.anim](k, g.ch, into, i, pieces); }
          if (l.animOut !== 'none' && left < outTime) p = TEXT[l.animOut](clamp((left - (pieces - 1 - i) * l.stagger) / l.animTime), g.ch, into, i, pieces);
          const o = p.o ?? 1;
          if (o <= 0) continue;
          const s = p.s ?? 1, turn = (p.r || 0) * RAD;
          c.setTransform(ratio * cw / Math.ceil(it.w * ratio), 0, 0, ratio * ch / Math.ceil(it.h * ratio), 0, 0);
          c.translate(from + (row.whole ? g.mid : g.x + (g.w - spacing) / 2) + (p.x || 0) * size, y + (p.y || 0) * size);
          c.rotate(turn); c.scale(s * (p.sx ?? 1), s);
          c.globalAlpha = o; c.filter = p.b > .3 ? `blur(${p.b * ratio}px)` : 'none';
          if (row.whole) {
            for (const part of g.parts) {
              const code = p.c && p.c !== g.ch, args = code ? [coded(part, into), part.x + part.w / 2 - g.mid, 0, part.w] : [part.text, part.x + part.w / 2 - g.mid, 0];
              c.direction = code ? 'ltr' : part.dir; c.letterSpacing = code ? '0px' : `${part.gap}px`;
              if (l.stroke) c.strokeText(...args);
              c.fillText(...args);
            }
            c.direction = 'inherit'; c.letterSpacing = '0px';
            continue;
          }
          if (l.stroke) c.strokeText(p.c || g.ch, 0, 0);
          c.fillText(p.c || g.ch, 0, 0);
        }
        if (l.by === 'word' && inWord && !row.whole) piece++;
      });
      c.globalAlpha = 1; c.filter = 'none';
      this.upload(it);
    }
    drawShape(l, it, t) {
      const c = it.ctx, path = l.kind === 'path' && l.points?.length > 1;
      let w = at(l, 'width', t), h = at(l, 'height', t);
      const reveal = clamp(at(l, 'reveal', t) / 100), ratio = clamp(this.quality * Math.max(1, at(l, 'scale', t) / 100), .25, 3);
      const stamp = JSON.stringify([l.kind, w, h, l.radius, l.sides, l.color, l.color2, l.stroke, l.strokeWidth, reveal, ratio, l.points?.length, l.closed, l.points?.[1]]);
      if (it.stamp === stamp) return;
      it.stamp = stamp;
      let cx = 0, cy = 0;
      if (path) {
        const xs = l.points.map(p => p[0]), ys = l.points.map(p => p[1]);
        const far = v => Math.max(Math.abs(Math.min(...v)), Math.abs(Math.max(...v)));
        w = far(xs) * 2; h = far(ys) * 2;
      }
      const pad = l.strokeWidth + 4;
      it.w = w + pad * 2; it.h = h + pad * 2; it.inner = [w, h];
      const cw = Math.max(2, Math.min(4096, Math.ceil(it.w * ratio))), ch = Math.max(2, Math.min(4096, Math.ceil(it.h * ratio)));
      if (it.canvas.width !== cw || it.canvas.height !== ch) { it.canvas.width = cw; it.canvas.height = ch; it.tex?.dispose(); it.tex = null; }
      c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, cw, ch);
      c.setTransform(cw / it.w, 0, 0, ch / it.h, cw / 2, ch / 2);
      c.beginPath();
      let length = 0;
      if (path) {
        const p = l.points;
        c.moveTo(p[0][0], p[0][1]);
        for (let i = 1; i < p.length; i++) {
          length += Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]);
          if (p.length > 8 && i < p.length - 1) c.quadraticCurveTo(p[i][0], p[i][1], (p[i][0] + p[i + 1][0]) / 2, (p[i][1] + p[i + 1][1]) / 2); else c.lineTo(p[i][0], p[i][1]);
        }
        if (l.closed) { c.closePath(); length += Math.hypot(p[0][0] - p.at(-1)[0], p[0][1] - p.at(-1)[1]); }
      } else if (l.kind === 'ellipse') { c.ellipse(0, 0, w / 2, h / 2, 0, 0, Math.PI * 2); length = Math.PI * (w + h) / 2; }
      else if (l.kind === 'polygon' || l.kind === 'star') {
        const n = Math.round(l.sides) * (l.kind === 'star' ? 2 : 1);
        for (let i = 0; i < n; i++) { const a = -Math.PI / 2 + i * 2 * Math.PI / n, r = l.kind === 'star' && i % 2 ? .46 : 1; c.lineTo(Math.cos(a) * w / 2 * r, Math.sin(a) * h / 2 * r); }
        c.closePath(); length = (w + h) * 2;
      } else { const r = Math.min(l.radius, w / 2, h / 2); c.roundRect(-w / 2, -h / 2, w, h, r); length = (w + h) * 2; }
      if (!path || l.closed) {
        c.globalAlpha = l.strokeWidth && l.stroke ? clamp(reveal * 3 - 2) || (reveal >= 1 ? 1 : 0) : 1;
        if (l.color2) { const g = c.createLinearGradient(-w / 2, -h / 2, w / 2, h / 2); g.addColorStop(0, l.color); g.addColorStop(1, l.color2); c.fillStyle = g; } else c.fillStyle = l.color;
        c.fill(); c.globalAlpha = 1;
      }
      if (l.strokeWidth && l.stroke) {   /* reveal draws the line on, like a pen */
        c.lineWidth = l.strokeWidth; c.strokeStyle = l.stroke; c.lineCap = c.lineJoin = 'round';
        c.setLineDash(reveal < 1 ? [length * reveal, length * 2] : []);
        if (reveal > 0) c.stroke();
        c.setLineDash([]);
      }
      this.upload(it);
    }
    drawSolid(l, it) {
      const stamp = l.color + l.color2;
      it.w = this.comp.width; it.h = this.comp.height;
      if (it.stamp === stamp) return;
      it.stamp = stamp;
      const g = it.ctx.createLinearGradient(0, 0, 0, 256);
      g.addColorStop(0, l.color); g.addColorStop(1, l.color2 || l.color);
      it.ctx.fillStyle = g; it.ctx.fillRect(0, 0, 2, 256);
      this.upload(it);
    }
    upload(it) { if (it.tex) it.tex.needsUpdate = true; else it.tex = this.texture(it.canvas); }

    /* ---------- where things are ---------- */
    pose(l, t, seen = new Set()) {
      const T = THREE, { width: W, height: H } = this.comp;
      const parent = l.parent && !seen.has(l.id) ? this.comp.layers.find(x => x.id === l.parent) : null;
      seen.add(l.id);
      let x = at(l, 'x', t), y = at(l, 'y', t), z = at(l, 'z', t), rx = at(l, 'rx', t), ry = at(l, 'ry', t), rz = at(l, 'rz', t), s = at(l, 'scale', t) / 100, o = at(l, 'opacity', t) / 100;
      const add = m => { x += m.x || 0; y += m.y || 0; ry += m.ry || 0; rz += m.rz || 0; s *= m.s ?? 1; o *= m.o ?? 1; };
      const into = t - l.start, left = l.end - t, long = Math.min(.7, (l.end - l.start) / 2);
      if (l.motion !== 'none' && into < long) add(MOTION[l.motion](clamp(into / long)));
      if (l.motionOut !== 'none' && left < long) add(MOTION[l.motionOut](clamp(left / long)));
      if (l.loop !== 'none') add(LOOP[l.loop](into));
      /* x,y are pixels from the top left; a child's are measured from its parent's centre */
      const place = parent ? new T.Vector3(x, -y, -z) : new T.Vector3(x - W / 2, H / 2 - y, -z);
      const matrix = new T.Matrix4().compose(place, new T.Quaternion().setFromEuler(new T.Euler(-rx * RAD, ry * RAD, -rz * RAD, 'ZYX')), new T.Vector3(s || 1e-4, s || 1e-4, s || 1e-4));
      if (parent) matrix.premultiply(this.pose(parent, t, seen).matrix);
      return { matrix, opacity: clamp(o) };
    }
    aim(l, t) {   /* the camera for a layer: the default view for flat layers, the camera layer (or your orbit) for 3D ones */
      const { width: W, height: H } = this.comp, cam = this.cam, far = H / 2 / Math.tan(FOV / 2 * RAD);
      cam.aspect = W / H; cam.near = Math.max(1, far / 100); cam.far = far * 40;
      const eye = this.comp.layers.find(c => c.type === 'camera' && shown(c, t));
      cam.fov = FOV;
      if (this.orbit) {
        const { yaw, pitch, far: away } = this.orbit, d = far * away;
        cam.position.set(Math.sin(yaw) * Math.cos(pitch) * d, Math.sin(pitch) * d, Math.cos(yaw) * Math.cos(pitch) * d);
        cam.lookAt(0, 0, 0);
      } else if (l?.three && eye) {
        this.pose(eye, t).matrix.decompose(cam.position, cam.quaternion, cam.scale);
        cam.scale.set(1, 1, 1);
        cam.fov = 2 * Math.atan(Math.tan(FOV / 2 * RAD) / (at(eye, 'zoom', t) / 100)) / RAD;
      } else { cam.position.set(0, 0, far); cam.quaternion.set(0, 0, 0, 1); }
      cam.updateProjectionMatrix(); cam.updateMatrixWorld(true);
      return cam;
    }
    extent(l) {
      const it = this.items.get(l.id);
      if (l.type === 'model') { const b = it?.box || [1, 1, 1]; return [b[0] * l.size, b[1] * l.size]; }
      if (l.type === 'null' || l.type === 'light' || l.type === 'camera') return [80, 80];
      if (it?.inner) return it.inner;
      let w = it?.w || 0, h = it?.h || 0;
      if ((l.type === 'image' || l.type === 'video') && w) { const k = this.fit(l, w, h); w *= k; h *= k; }
      return [w, h];
    }
    fit(l, w, h) { return l.width > 0 ? at(l, 'width', this.t || 0) / w : Math.min(this.comp.width / w, this.comp.height / h); }
    /* the layer's four corners on the frame, in composition pixels */
    corners(l, t) {
      const [w, h] = this.extent(l), { matrix } = this.pose(l, t), cam = this.aim(l, t);
      return [[-1, 1], [1, 1], [1, -1], [-1, -1]].map(([a, b]) => {
        const v = new THREE.Vector3(a * w / 2, b * h / 2, 0).applyMatrix4(matrix).project(cam);
        return [(v.x + 1) / 2 * this.comp.width, (1 - v.y) / 2 * this.comp.height, v.z];
      });
    }
    pick(x, y, t) {
      for (const l of this.comp.layers) {
        if (!shown(l, t) || l.locked || l.type === 'audio' || l.type === 'adjustment' || l.type === 'camera' || l.type === 'light' || l.type === 'null') continue;
        const p = this.corners(l, t);
        let inside = false;
        for (let i = 0, j = 3; i < 4; j = i++) if ((p[i][1] > y) !== (p[j][1] > y) && x < (p[j][0] - p[i][0]) * (y - p[i][1]) / (p[j][1] - p[i][1]) + p[i][0]) inside = !inside;
        if (inside) return l;
      }
      return null;
    }
    /* how far a layer moves in its own space for a drag on the frame */
    dragged(l, t, dx, dy) {
      const cam = this.aim(l, t), v = new THREE.Vector3().setFromMatrixPosition(this.pose(l, t).matrix).project(cam);
      const to = new THREE.Vector3(v.x + dx * 2 / this.comp.width, v.y - dy * 2 / this.comp.height, v.z).unproject(cam);
      const from = v.unproject(cam), parent = l.parent && this.comp.layers.find(p => p.id === l.parent);
      const move = to.sub(from);
      if (parent) { const p = this.pose(parent, t).matrix.clone().setPosition(0, 0, 0).invert(); move.applyMatrix4(p); }
      return { x: move.x, y: -move.y, z: -move.z };
    }

    /* ---------- drawing ---------- */
    object(l, t, lights) {
      const T = THREE, it = this.item(l), pose = this.pose(l, t);
      if (l.type === 'model') {
        if (!it.group) return null;
        const g = it.group, size = l.size;
        g.matrixAutoUpdate = false; g.matrix.copy(pose.matrix).scale(new T.Vector3(size, size, size));
        g.children.forEach(m => {
          m.castShadow = l.shadow; m.receiveShadow = true;
          const own = m.material.userData.own, part = m.userData.part;
          m.material.metalness = own ? clamp(own.metal + (l.metal - 10) / 100) : l.metal / 100; m.material.roughness = own ? clamp(own.rough + (l.rough - 45) / 100, .03) : l.rough / 100;
          const apart = at(l, 'explode', t) / 100 || 0, open = at(l, 'open', t) / 100 || 0, b = m.material.userData.build;
          m.position.set(0, 0, 0); m.rotation.set(0, 0, 0);
          if (part?.hinge && open) { const [p, r] = part.hinge; m.rotation.set(r[0] * open, r[1] * open, r[2] * open); m.position.set(...p).sub(new T.Vector3(...p).applyEuler(m.rotation)); }
          if (part?.way && apart) m.position.add(new T.Vector3(...part.way).multiplyScalar(apart));
          b.uBuild.value = (at(l, 'build', t) ?? 100) / 100; b.uBy.value = Math.max(0, ['pixels', 'scan', 'dissolve'].indexOf(l.buildBy));
          m.material.color.copy(m.material.userData.color);
          if (l.color) m.material.color.multiply(new T.Color(l.color));
          const see = own?.clear > .3 ? .34 : 1; m.renderOrder = see < 1 ? 5 : 0; m.material.depthWrite = see === 1;
          m.material.opacity = pose.opacity * see; m.material.transparent = pose.opacity * see < 1; m.material.premultipliedAlpha = true;
        });
        return g;
      }
      if (l.type === 'text') this.drawText(l, it, t);
      else if (l.type === 'shape') this.drawShape(l, it, t);
      else if (l.type === 'solid') this.drawSolid(l, it);
      if (!it.tex || !it.w) return null;
      if (it.media && this.playing && it.media.readyState >= 2) it.tex.needsUpdate = true;
      it.quad ||= new T.Mesh(this.plane);
      const lit = l.three && lights;
      if (lit) {
        it.lit ||= new T.MeshStandardMaterial({ side: T.DoubleSide, transparent: true, premultipliedAlpha: false, roughness: .7, metalness: 0, alphaTest: .02,
          blending: T.CustomBlending, blendSrc: T.OneFactor, blendDst: T.OneMinusSrcAlphaFactor, blendSrcAlpha: T.OneFactor, blendDstAlpha: T.OneMinusSrcAlphaFactor });
        if (it.lit.map !== it.tex) { it.lit.map = it.tex; it.lit.needsUpdate = true; }
        /* the picture is already multiplied by its transparency, so fading scales its colour too */
        it.lit.opacity = pose.opacity; it.lit.color.setScalar(pose.opacity);
        it.depth ||= new T.MeshDepthMaterial({ depthPacking: T.RGBADepthPacking, alphaTest: .5 });
        it.depth.map = it.tex; it.quad.customDepthMaterial = it.depth;
        it.quad.material = it.lit;
      } else {
        it.mat ||= this.shader(VERT, 'varying vec2 vUv; uniform sampler2D tex; uniform float o; void main(){ vec4 c=texture2D(tex,vUv)*o; if(c.a<.004) discard; gl_FragColor=c; }', { tex: null, o: 1 }, true);
        it.mat.side = T.DoubleSide; it.mat.depthTest = l.three; it.mat.depthWrite = l.three && pose.opacity > .98;
        it.mat.uniforms.tex.value = it.tex; it.mat.uniforms.o.value = pose.opacity;
        it.quad.material = it.mat;
      }
      it.quad.castShadow = l.shadow; it.quad.receiveShadow = true;
      let w = it.w, h = it.h;
      if (l.type === 'image' || l.type === 'video') { const k = this.fit(l, w, h); w *= k; h *= k; }
      it.quad.matrixAutoUpdate = false;
      it.quad.matrix.copy(pose.matrix).scale(new T.Vector3(w, h, 1));
      return it.quad;
    }
    lamps(t, need) {
      const T = THREE, made = [], span = Math.max(this.comp.width, this.comp.height);
      for (const l of this.comp.layers) {
        if (l.type !== 'light' || !shown(l, t)) continue;
        const it = this.item(l), power = at(l, 'intensity', t) / 100 * (at(l, 'opacity', t) / 100);
        if (it.kind !== l.light) {
          it.lamp?.shadow?.map?.dispose();
          it.kind = l.light;
          it.lamp = l.light === 'sun' ? new T.DirectionalLight() : l.light === 'spot' ? new T.SpotLight(0xffffff, 1, 0, .7, .6, 0) : l.light === 'ambient' ? new T.AmbientLight() : new T.PointLight(0xffffff, 1, 0, 0);
          if (it.lamp.shadow) {
            const s = it.lamp.shadow;
            it.lamp.castShadow = true; s.mapSize.set(1024, 1024); s.bias = -.002; s.normalBias = 1; s.radius = 5;
            Object.assign(s.camera, { near: 10, far: span * 8 });
            /* a spot's depth is uneven: with a tiny near plane the margin would swallow shadows close to a wall */
            if (l.light === 'spot') { s.camera.near = span * .05; s.bias = -.0004; }
            if (l.light === 'sun') Object.assign(s.camera, { left: -span, right: span, top: span, bottom: -span });
          }
        }
        it.lamp.color.set(l.color); it.lamp.intensity = power * (l.light === 'ambient' ? .6 : 1);
        it.lamp.position.setFromMatrixPosition(this.pose(l, t).matrix);
        made.push(it.lamp);
      }
      if (made.length) { if (!made.some(m => m.isAmbientLight)) made.push(this.soft ||= new T.AmbientLight(0xffffff, .35)); return made; }
      if (!need) return null;
      if (!this.rig) {   /* models look flat without light, so they bring their own */
        const key = new T.DirectionalLight(0xffffff, .9), rim = new T.DirectionalLight(0x9db4ff, .5);
        key.position.set(-1, 1.4, 2); rim.position.set(2, .5, -1.5);
        this.rig = [new T.AmbientLight(0xffffff, .5), key, rim];
      }
      return this.rig;
    }
    program(type) {
      if (this.programs.has(type)) return this.programs.get(type);
      const fx = this.effects[type];
      let made = null;
      if (fx) {
        const values = { tex: null, src: null, res: new THREE.Vector2(), time: 0, pass: 0 };
        let head = HELP;
        for (const [k, v] of Object.entries(fx.params)) { head += `uniform ${typeof v === 'string' ? 'vec3' : 'float'} ${k};\n`; values[k] = typeof v === 'string' ? new THREE.Color(v) : v[0]; }
        made = this.shader(FLAT, `${head}${fx.body}\nvoid main(){ gl_FragColor=fx(vUv); }`, values);
        const error = this.check(made.fragmentShader);
        if (error) { this.problems[type] = error; made.dispose(); made = null; }
      }
      this.programs.set(type, made);
      return made;
    }
    /* a broken effect is reported and skipped; it never breaks the picture */
    check(source) {
      const gl = this.gl.getContext(), s = gl.createShader(gl.FRAGMENT_SHADER);
      gl.shaderSource(s, source); gl.compileShader(s);
      const error = gl.getShaderParameter(s, gl.COMPILE_STATUS) ? '' : gl.getShaderInfoLog(s) || 'does not compile';
      gl.deleteShader(s);
      return error;
    }
    pass(material, target) { this.full.material = material; this.gl.setRenderTarget(target); this.gl.render(this.fullScene, this.cam); }
    runEffects(list, from, l, t) {
      let now = from;
      for (const f of list) {
        const p = f.on !== false && this.program(f.type);
        if (!p) continue;
        const fx = this.effects[f.type], u = p.uniforms;
        this.copy.uniforms.tex.value = now.texture; this.pass(this.copy, this.keep);
        u.res.value.set(this.comp.width, this.comp.height); u.time.value = t - l.start; u.src.value = this.keep.texture;
        for (const [k, v] of Object.entries(fx.params)) {
          const mine = f.v?.[k];
          if (typeof v === 'string') u[k].value.set(typeof mine === 'string' ? mine : v); else u[k].value = Array.isArray(mine) ? (mine.length ? along(mine, t) : v[0]) : mine ?? v[0];
        }
        for (let i = 0; i < fx.passes; i++) {
          const to = now === this.fxA ? this.fxB : this.fxA;
          u.tex.value = now.texture; u.pass.value = i;
          this.pass(p, to); now = to;
        }
      }
      return now;
    }
    render(t) {
      if (!this.comp) return;
      this.t = t;
      const T = THREE, gl = this.gl, comp = this.comp, hidden = mattes(comp), now = this.still ?? t, layers = comp.layers.filter(l => shown(l, now) && !hidden.has(l.id)).reverse();
      const lamps = this.lamps(t, layers.some(l => l.type === 'model'));
      gl.setRenderTarget(this.sum);
      gl.setClearColor(new T.Color(comp.background), 1); gl.clear();
      const plain = l => !l.fx.some(f => f.on !== false) && l.blend === 'normal' && !l.matte;
      for (let i = 0; i < layers.length; i++) {
        const l = layers[i];
        if (['audio', 'null', 'camera', 'light'].includes(l.type)) continue;
        if (l.type === 'adjustment') {
          const done = this.runEffects(l.fx, this.sum, l, t), o = this.pose(l, t).opacity;
          if (done !== this.sum) this.stack(done, 'normal', o);
          continue;
        }
        /* neighbouring plain 3D layers share one space, so they can cross and shade each other */
        const group = [l];
        if (l.three && plain(l)) while (i + 1 < layers.length && (layers[i + 1].three && plain(layers[i + 1]) || ['audio', 'null', 'camera', 'light'].includes(layers[i + 1].type))) { i++; if (!['audio', 'null', 'camera', 'light'].includes(layers[i].type)) group.push(layers[i]); }
        const scene = this.scene, cam = this.aim(l, t);
        scene.clear();
        group.forEach((g, n) => { const o = this.object(g, t, !!lamps); if (o) { o.renderOrder = n; scene.add(o); } });
        if (!scene.children.length) continue;
        if (lamps && l.three) scene.add(...lamps, ...lamps.filter(x => x.target).map(x => x.target));
        gl.setClearColor(0, 0); gl.setRenderTarget(this.one); gl.clear(); gl.render(scene, cam);
        let done = this.runEffects(l.fx, this.one, l, t);
        if (l.matte) done = this.matted(done, l, t, now, lamps);
        this.stack(done, l.blend, 1);
      }
      if (this.orbit) {
        const scene = this.scene; scene.clear();
        this.grid.position.y = -comp.height / 2; this.frame.scale.set(comp.width, comp.height, 1);
        scene.add(this.grid, this.frame);
        gl.setClearColor(0, 0); gl.setRenderTarget(this.one); gl.clear(); gl.render(scene, this.aim(null, t));
        this.stack(this.one, 'normal', .55);
      }
      this.copy.uniforms.tex.value = this.sum.texture;
      this.pass(this.copy, null);
    }
    /* keep only the part of a picture where another layer is */
    matted(from, l, t, now, lamps) {
      const m = this.comp.layers.find(x => x.id === l.matte), gl = this.gl, scene = this.scene;
      if (!m) return from;
      this.copy.uniforms.tex.value = from.texture; this.pass(this.copy, this.held);
      const cam = this.aim(m, t), o = shown(m, now) && this.object(m, t, !!lamps);
      scene.clear(); if (o) scene.add(o);
      if (o && lamps && m.three) scene.add(...lamps, ...lamps.filter(x => x.target).map(x => x.target));
      gl.setClearColor(0, 0); gl.setRenderTarget(this.one); gl.clear(); gl.render(scene, cam);
      const mask = this.runEffects(m.fx, this.one, m, t);
      this.masker ||= this.shader(FLAT, 'varying vec2 vUv; uniform sampler2D tex; uniform sampler2D mask; uniform float bright; uniform float flip; void main(){ vec4 m=texture2D(mask,vUv); float k=mix(m.a,dot(m.rgb,vec3(.2126,.7152,.0722)),bright); gl_FragColor=texture2D(tex,vUv)*clamp(mix(k,1.-k,flip),0.,1.); }', { tex: null, mask: null, bright: 0, flip: 0 });
      const u = this.masker.uniforms, by = l.matteBy || 'alpha';
      u.tex.value = this.held.texture; u.mask.value = mask.texture; u.bright.value = by.startsWith('luma') ? 1 : 0; u.flip.value = by.endsWith('-out') ? 1 : 0;
      this.pass(this.masker, this.cut);
      return this.cut;
    }
    stack(from, blend, opacity) {
      if (blend === 'normal' && opacity >= .999 && from !== this.sum) { this.lay.uniforms.tex.value = from.texture; return this.pass(this.lay, this.sum); }
      if (opacity < .999) {
        this.fade ||= this.shader(FLAT, 'varying vec2 vUv; uniform sampler2D tex; uniform float o; void main(){ gl_FragColor=texture2D(tex,vUv)*o; }', { tex: null, o: 1 });
        const to = from === this.fxA ? this.fxB : this.fxA;
        this.fade.uniforms.tex.value = from.texture; this.fade.uniforms.o.value = opacity;
        this.pass(this.fade, to);
        return this.stack(to, blend, 1);
      }
      const u = this.mix.uniforms;
      u.under.value = this.sum.texture; u.over.value = from.texture; u.mode.value = BLENDS.indexOf(blend);
      this.pass(this.mix, this.sum2);
      [this.sum, this.sum2] = [this.sum2, this.sum];
    }

    /* ---------- sound and moving pictures ---------- */
    listen() {
      if (this.audio) return this.audio.resume();
      this.audio = new AudioContext(); this.out = this.audio.createGain(); this.out.connect(this.audio.destination);
      return this.audio.resume();
    }
    sync(t, playing) {
      this.playing = playing;
      for (const l of this.comp.layers) {
        if (l.type !== 'video' && l.type !== 'audio') continue;
        const live = shown(l, t), it = live || this.items.has(l.id) ? this.item(l) : null, m = it?.media;
        if (!m) continue;
        if (!live) { if (!m.paused) m.pause(); continue; }
        const speed = l.speed || 1, own = l.type === 'video' && !!l.keys?.in?.length, want = own ? seen(l, t) : l.in + (t - l.start) * speed;
        let v = at(l, 'volume', t) / 100;
        if (l.fadeIn) v *= clamp((t - l.start) / l.fadeIn);
        if (l.fadeOut) v *= clamp((l.end - t) / l.fadeOut);
        if (this.audio && !it.node) { it.node = this.audio.createMediaElementSource(m); it.gain = this.audio.createGain(); it.node.connect(it.gain).connect(this.out); }
        if (it.gain) it.gain.gain.value = v; else m.volume = clamp(v);
        if (own) { if (!m.paused) m.pause(); if (!m.seeking && Math.abs(m.currentTime - want) > .02) m.currentTime = Math.min(want, Math.max(0, (it.length || 1e9) - .03)); continue; }
        m.playbackRate = speed;
        if (Math.abs(m.currentTime - want) > (playing ? .3 : .02) && !m.seeking) m.currentTime = want;
        if (playing && m.paused) m.play().catch(() => {});
        if (!playing && !m.paused) m.pause();
      }
    }
    /* wait until everything on screen at t is really there, then draw it: used for export and previews */
    async settle(t) {
      await document.fonts.ready;
      this.playing = false;
      for (const l of this.comp.layers.filter(x => shown(x, t))) {
        const it = this.item(l);
        if (it.wait) await it.wait;
        if (l.type === 'video' && !it.failed) {
          const want = Math.min(seen(l, t), Math.max(0, (it.length || 1e9) - .03));
          if (Math.abs(it.media.currentTime - want) > .004) await new Promise(done => { const end = () => { clearTimeout(stop); it.media.removeEventListener('seeked', end); done(); }; const stop = setTimeout(end, 4000); it.media.addEventListener('seeked', end); it.media.currentTime = want; });
          if (it.tex) it.tex.needsUpdate = true;
        }
      }
      this.render(t);
    }
  }
  window.OmniEngine = { ready, Engine, at, along, eased, EASES: ['smooth', ...Object.keys(EASES), 'hold', 'spring', 'bounce'], mattes, seen, blurred, shown, FOV, TEXT: Object.keys(TEXT), MOTION: Object.keys(MOTION), LOOP: Object.keys(LOOP), BLENDS };
})();
