/* The light that runs round the glass frame of the message box, and its glow behind the glass.
   It moves with momentum, leans towards the pointer, and changes with what the agent is doing. */
(() => {
  /* px per second, tail length in seconds of travel, number of lights. No colour = the colour of the kind of work. */
  const ACTS = {
    think: { label: 'Thinking', color: '#a78bfa', speed: 150, tail: 1.5, lights: 1, breathe: 1 },
    explore: { label: 'Reading', color: '#60a5fa', speed: 300, tail: .7, lights: 1 },
    web: { label: 'Searching the web', color: '#22d3ee', speed: 380, tail: .7, lights: 1 },
    write: { label: 'Writing', color: '', speed: 260, tail: .95, lights: 1 },
    run: { label: 'Running', color: '#facc15', speed: 460, tail: .5, lights: 1 },
    test: { label: 'Testing', color: '#4ade80', speed: 420, tail: .5, lights: 1 },
    agents: { label: 'Subagents', color: '#e879f9', speed: 250, tail: .5, lights: 3 },
    ask: { label: 'Needs you', color: '#ffb020', speed: 40, tail: 1, lights: 1, breathe: 1 },
    answer: { label: 'Answering', color: '#c7d2fe', speed: 210, tail: 1.2, lights: 1 },
  };
  const TOOLS = [
    [/^(Agent|Task|spawn_subagent|swarm\w*)$/, 'agents'],
    [/^(web_search|fetch_url|browser\w*|open_url)$/, 'web'],
    [/^(edit_file|write_file|replace_file_content|write_to_file|make_dir|move_path|copy_path)$/, 'write'],
    [/^(verify_change|check_syntax)$/, 'test'],
    [/^(think_plan|update_plan|reflect_trace)$/, 'think'],
    [/^(run_command|Bash|manage_task|blender\w*)$/, 'run'],
    [/^(read_file|view_file|Read|list_dir|glob_files|search|grep_search|recall|memory\w*|find_skill|use_skill|brain\w*|ToolSearch)$/, 'explore'],
  ];
  /* which activity a chat event stands for; '' when it says nothing new */
  function activityOf(ev, d) {
    if (ev === 'thinking') return d.text ? 'think' : '';
    if (ev === 'delta') return String(d.text || '').trim() ? 'answer' : '';
    if (ev === 'approval' || ev === 'question') return 'ask';
    if (ev === 'subagent') return 'agents';
    if (ev !== 'tool' || d.parent) return '';
    const name = String(d.name || '').replace(/^mcp__.+?__/, '');
    const args = typeof d.args === 'string' ? d.args : JSON.stringify(d.args || {});
    const act = (TOOLS.find(([re]) => re.test(name)) || [0, 'run'])[1];
    return act === 'run' && /\b(py)?tests?\b|test_|unittest|\bcheck\b/i.test(args) ? 'test' : act;
  }

  /* a rounded rectangle as one line: distance along it -> point */
  function rim(w, h, r) {
    const a = w - 2 * r, b = h - 2 * r, q = Math.PI * r / 2, len = 2 * (a + b) + 4 * q;
    const arc = (cx, cy, from, t) => [cx + r * Math.cos(from + t / r), cy + r * Math.sin(from + t / r)];
    const at = s => {
      s = ((s % len) + len) % len;
      if (s < a) return [r + s, 0]; s -= a;
      if (s < q) return arc(w - r, r, -Math.PI / 2, s); s -= q;
      if (s < b) return [w, r + s]; s -= b;
      if (s < q) return arc(w - r, h - r, 0, s); s -= q;
      if (s < a) return [w - r - s, h]; s -= a;
      if (s < q) return arc(r, h - r, Math.PI / 2, s); s -= q;
      if (s < b) return [0, h - r - s]; s -= b;
      return arc(r, r, Math.PI, s);
    };
    const near = (x, y) => {
      let best = 0, d = Infinity;
      for (let s = 0; s < len; s += 6) { const p = at(s), k = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (k < d) { d = k; best = s; } }
      return best;
    };
    /* the short way round from one place to another, signed */
    const way = (from, to) => { const d = (((to - from) % len) + len) % len; return d > len / 2 ? d - len : d; };
    return { len, at, near, way };
  }

  /* one step of motion: held by the pointer like a spring, otherwise easing to its cruising speed */
  function move(light, dt, cruise, pull) {
    light.v += (pull === null ? (cruise - light.v) * 2.6 : pull * 55 - light.v * 10) * dt;
    light.v = Math.max(-1600, Math.min(1600, light.v));
    light.s += light.v * dt;
  }

  if (typeof N === 'undefined' || typeof document === 'undefined') { globalThis.beamParts = { ACTS, activityOf, rim, move }; return; }

  const EDGE = 6, SPREAD = 84, GREEN = '#4ade80', RED = '#ff5d5d', IDLE = '#cfd6ff';
  const box = N.$('#composer');
  const still = matchMedia('(prefers-reduced-motion:reduce)');
  box.insertAdjacentHTML('beforeend', '<canvas class="beam-glow" aria-hidden="true"></canvas><span class="glass" aria-hidden="true"></span><canvas class="beam-line" aria-hidden="true"></canvas>');
  const glowEl = N.$('.beam-glow', box), glass = N.$('.glass', box), lineEl = N.$('.beam-line', box);
  const glow = glowEl.getContext('2d'), line = lineEl.getContext('2d');

  const rgb = c => { const n = parseInt(c.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
  const css = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
  const white = (c, k) => c.map(v => v + (255 - v) * k);

  let path = rim(100, 60, 26), lights = [{ s: 40, v: 0, on: 1 }], pulses = [];
  let color = rgb(IDLE), goal = color, act = ACTS.think, kind = '#ff9f43';
  let running = false, power = 0, near = 0, hover = null, energy = 0, flash = 0, flashColor = color, frame = 0, last = 0, clock = 0;

  /* the glow is one soft picture, tinted once per colour and stamped along the tail */
  const stamp = document.createElement('canvas'); stamp.width = stamp.height = 128;
  let stamped = '';
  function tint(c) {
    const key = c.map(v => v >> 2).join();
    if (key === stamped) return;
    stamped = key;
    const g = stamp.getContext('2d'), f = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    /* light falls off with the square of the distance */
    for (let i = 0; i <= 10; i++) { const u = i / 10; f.addColorStop(u, css(c, ((1 / (1 + 14 * u * u) - 1 / 15) * 15 / 14).toFixed(4))); }
    g.clearRect(0, 0, 128, 128); g.fillStyle = f; g.fillRect(0, 0, 128, 128);
  }

  function size() {
    const w = box.offsetWidth + 2 * EDGE, h = box.offsetHeight + 2 * EDGE, ratio = Math.min(2, devicePixelRatio || 1);
    if (w < 60 || h < 60) return;
    const old = path;
    path = rim(w - 1.5, h - 1.5, 25);
    lights.forEach(l => { l.s = l.s / old.len * path.len; });
    lineEl.width = (w + 8) * ratio; lineEl.height = (h + 8) * ratio;
    line.setTransform(ratio, 0, 0, ratio, 4.75 * ratio, 4.75 * ratio);
    glowEl.width = (w + 2 * SPREAD) / 2; glowEl.height = (h + 2 * SPREAD) / 2;   // soft anyway: half size is enough
    glow.setTransform(.5, 0, 0, .5, (SPREAD + .75) / 2, (SPREAD + .75) / 2);
    wake();
  }

  function stroke(from, to, c, a, width) {
    const n = Math.max(2, Math.ceil(Math.abs(to - from) / 5));
    line.beginPath();
    for (let i = 0; i <= n; i++) { const p = path.at(from + (to - from) * i / n); line.lineTo(p[0], p[1]); }
    line.strokeStyle = css(c, a); line.lineWidth = width; line.stroke();
  }
  function halo(s, radius, a) {
    const p = path.at(s);
    glow.globalAlpha = Math.max(0, Math.min(1, a));
    glow.drawImage(stamp, p[0] - radius, p[1] - radius, radius * 2, radius * 2);
  }

  function draw(now) {
    frame = 0;
    const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; clock += dt;
    const ease = (v, to, rate) => v + (to - v) * (1 - Math.exp(-rate * dt));
    power = ease(power, running ? 1 : 0, running ? 4 : 1.8);
    near = ease(near, hover ? 1 : 0, 6);
    energy *= Math.exp(-2.4 * dt); flash *= Math.exp(-1.9 * dt);
    color = color.map((v, i) => ease(v, goal[i], 5));
    tint(color);

    const want = running ? act.lights : 1;
    while (lights.length < want) lights.push({ s: lights[0].s, v: lights[0].v, on: 0 });
    line.clearRect(-6, -6, lineEl.width, lineEl.height);
    glow.clearRect(-SPREAD - 2, -SPREAD - 2, glowEl.width * 2 + 4, glowEl.height * 2 + 4);

    const breath = act.breathe && running ? .72 + .28 * Math.sin(clock * 2.6) : 1;
    const level = Math.max(power, near * .45);
    lights.forEach((l, i) => {
      l.on = ease(l.on, i < want ? 1 : 0, 4);
      /* extra lights keep an even distance from the first one */
      const lead = lights[0], cruise = act.speed * (1 + energy * .9) + (i && !hover ? path.way(l.s, lead.s + i * path.len / want) * 1.4 : 0);
      move(l, dt, running ? cruise : 0, hover ? path.way(l.s, hover.s + (i - (want - 1) / 2) * 46) : null);
      const bright = l.on * level * breath * (.8 + energy * .5);
      if (bright < .01) return;
      const tail = -Math.sign(l.v || 1) * Math.min(path.len * .42, Math.abs(l.v) * act.tail), parts = 26;
      /* the line: white hot at the head, thinning and cooling into the colour along the tail */
      /* every stroke runs on to the head, each adding only the light still missing, so no joints show */
      const lit = u => Math.min(.97, bright * (1 - u) ** 1.7);
      for (let k = parts - 1, had = 0; k >= 0; k--) {
        const u = k / parts, a = 1 - (1 - lit(u)) / (1 - had);
        had = lit(u);
        stroke(l.s + tail * (u + 1 / parts), l.s, white(color, .85 * (1 - u) ** 5), a, 1.5 - .7 * u);
      }
      for (let k = 0; k < 6; k++) stroke(l.s - 16 + k * 2.4, l.s + 16 - k * 2.4, white(color, .3 + k * .1), bright * .24, 1.4);
      const steps = Math.max(2, Math.ceil(Math.abs(tail) / 34));
      for (let k = 0; k < steps; k++) { const u = k / steps; halo(l.s + tail * u, 84 - 30 * u, bright * .66 * (1 - u) ** 1.5); }
    });
    lights = lights.filter((l, i) => i < want || l.on > .02);

    /* a ripple leaves the task tab both ways round the rim whenever something new begins */
    pulses = pulses.filter(p => (p.t += dt) < 1.1);
    for (const p of pulses) {
      const u = p.t / 1.1, far = path.len * .5 * (1 - (1 - u) ** 2.4), a = (1 - u) ** 1.6 * .8;
      for (const way of [1, -1]) { stroke(p.s + way * far, p.s + way * Math.max(0, far - 90), white(p.c, .35), a, 1.2); halo(p.s + way * far, 60, a * .3); }
    }
    if (flash > .01) {
      stroke(0, path.len, flashColor, flash * .9, 1.4);
      for (let s = 0; s < path.len; s += 60) halo(s, 62, flash * .24);
    }
    if (running || power > .01 || near > .01 || flash > .01 || pulses.length) wake();
    else { line.clearRect(-6, -6, lineEl.width, lineEl.height); glow.clearRect(-SPREAD - 2, -SPREAD - 2, glowEl.width * 2 + 4, glowEl.height * 2 + 4); lights.length = 1; }
  }
  function wake() { if (!frame && !still.matches) { if (now() - last > 100) last = now(); frame = requestAnimationFrame(draw); } }
  const now = () => performance.now();

  const TAB = 46;   // where the task tab meets the rim
  N.beam = {
    ACTS, activityOf,
    start(kindColor) { kind = kindColor || kind; if (!running) { running = true; lights = [{ s: TAB, v: 0, on: 1 }]; act = ACTS.think; goal = rgb(act.color); color = goal; } wake(); },
    /* a new activity: new colour and pace, a push, and a ripple from the tab */
    set(name) {
      act = ACTS[name] || act; goal = rgb(act.color || kind);
      this.push(); return act.color || kind;
    },
    push() { energy = Math.min(1.4, energy + .7); if (pulses.length < 4) pulses.push({ s: TAB, t: 0, c: goal }); wake(); },
    fail() { flash = 1; flashColor = rgb(RED); energy = 1; wake(); },
    stop(ok) { running = false; if (ok) { goal = rgb(GREEN); flash = 1; flashColor = goal; } wake(); },
  };

  /* the light leans to the pointer while it is on or just outside the box, and a press sends a ripple */
  document.addEventListener('pointermove', e => {
    if (e.pointerType === 'touch') return;
    const r = box.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    const inside = r.width > 0 && x > -40 && y > -40 && x < r.width + 40 && y < r.height + 16;
    if (!inside) { if (hover) { hover = null; glass.style.setProperty('--lit', 0); wake(); } return; }
    const s = path.near(x + EDGE, y + EDGE);
    if (!hover && !running && near < .05) { lights = [{ s, v: 0, on: 1 }]; goal = color = rgb(IDLE); }
    hover = { s };
    glass.style.setProperty('--mx', x + EDGE + 'px'); glass.style.setProperty('--my', y + EDGE + 'px'); glass.style.setProperty('--lit', 1);
    wake();
  }, { passive: true });
  document.documentElement.addEventListener('pointerleave', () => { hover = null; glass.style.setProperty('--lit', 0); wake(); });
  box.addEventListener('pointerdown', () => { if (hover) { pulses.push({ s: hover.s, t: 0, c: goal }); energy = Math.min(1.4, energy + .4); wake(); } });
  new ResizeObserver(size).observe(box);
  size();
})();
