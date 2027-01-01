/* The light that runs round the glass frame of the message box, and its glow behind the glass.
   It moves with momentum, leans towards the pointer, and changes with what the agent is doing. */
(() => {
  /* px per second, tail length in seconds of travel, number of lights, how they move. No colour = the colour of the kind of work. */
  const ACTS = {
    think: { label: 'Thinking', color: '#a78bfa', speed: 150, tail: 1.5, lights: 1, breathe: 1 },
    explore: { label: 'Reading', color: '#60a5fa', speed: 260, tail: .65, lights: 2, mirror: 1 },
    web: { label: 'Searching the web', color: '#22d3ee', speed: 380, tail: .45, lights: 2 },
    write: { label: 'Writing', color: '', speed: 250, tail: .85, lights: 1, sparks: 1 },
    run: { label: 'Running', color: '#facc15', speed: 520, tail: .42, lights: 1 },
    test: { label: 'Testing', color: '#4ade80', speed: 400, tail: .45, lights: 2, mirror: 1 },
    agents: { label: 'Subagents', color: '#e879f9', speed: 240, tail: .5, lights: 3 },
    ask: { label: 'Needs you', color: '#ffb020', speed: 0, tail: .3, lights: 2, call: 1 },
    answer: { label: 'Answering', color: '#c7d2fe', speed: 190, tail: 1.3, lights: 1 },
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
    return { len, at };
  }

  if (typeof N === 'undefined' || typeof document === 'undefined') { globalThis.beamParts = { ACTS, activityOf, rim }; return; }

  const PACE = .6, EDGE = 6, PAD = 22, TAB = 46, GREEN = '#4ade80', RED = '#ff4d5e', IDLE = '#cfd6ff';
  const box = N.$('#composer'), input = N.$('#input');
  const still = matchMedia('(prefers-reduced-motion:reduce)');
  box.insertAdjacentHTML('beforeend', '<span class="glass" aria-hidden="true"></span><canvas class="beam-line" aria-hidden="true"></canvas>');
  const lineEl = N.$('.beam-line', box), out = lineEl.getContext('2d');
  /* the tube is drawn sharp off screen, then laid down three times: two blurs for the bloom and itself */
  const tube = document.createElement('canvas'), line = tube.getContext('2d');

  const rgb = c => { const n = parseInt(c.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
  const css = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
  const white = (c, k) => c.map(v => v + (255 - v) * k);

  let path = rim(100, 60, 26), layers = [], pulses = [];
  let color = rgb(IDLE), goal = color, kind = '#ff9f43', ratio = 1;
  let running = false, power = 0, energy = 0, flash = 0, flashColor = color, blink = 0, frame = 0, last = 0, clock = 0;

  function size() {
    const w = box.offsetWidth + 2 * EDGE, h = box.offsetHeight + 2 * EDGE;
    if (w < 60 || h < 60) return;
    ratio = Math.min(2, devicePixelRatio || 1);
    const old = path;
    path = rim(w, h, 26);
    layers.forEach(l => { l.s = l.s / old.len * path.len; });
    lineEl.width = tube.width = (w + 2 * PAD) * ratio; lineEl.height = tube.height = (h + 2 * PAD) * ratio;
    line.setTransform(ratio, 0, 0, ratio, PAD * ratio, PAD * ratio);
    line.lineCap = 'round';
    wake();
  }

  function stroke(from, to, c, a, width) {
    const n = Math.max(2, Math.ceil(Math.abs(to - from) / 5));
    line.beginPath();
    for (let i = 0; i <= n; i++) { const p = path.at(from + (to - from) * i / n); line.lineTo(p[0], p[1]); }
    line.strokeStyle = css(c, a); line.lineWidth = width; line.stroke();
  }
  const ring = (c, a, width) => { if (a > .005) stroke(0, path.len, c, Math.min(1, a), width); };

  /* one light: white hot at the head, thinning into its colour along the tail */
  function comet(head, tail, c, bright) {
    const parts = 22, lit = u => Math.min(.98, bright * (1 - u) ** 1.5);
    /* every stroke runs on to the head, each adding only the light still missing, so no joints show */
    for (let k = parts - 1, had = 0; k >= 0; k--) {
      const u = k / parts, a = 1 - (1 - lit(u)) / (1 - had);
      had = lit(u);
      stroke(head + tail * (u + 1 / parts), head, c, a, 5 - 2.4 * u);
    }
    stroke(head + tail * .16, head, white(c, .85), bright, 2.2);
  }

  /* what one kind of activity looks like, at strength a */
  function paint(layer, a) {
    const act = layer.act, c = color;
    if (act.call) {
      /* something to answer: two lights climb both sides and meet at the top, then the rim beats twice */
      const top = (path.len / 2 - 52) / 2, top0 = top > 0 ? top : path.len / 8, t = (layer.t % 3.2) / 3.2;
      if (t < .55) {
        const u = t / .55, far = path.len / 2 * (1 - u * u * (3 - 2 * u));
        for (const way of [1, -1]) comet(top0 + way * far, way * Math.min(150, far + 20), c, a);
        ring(c, a * .28, 2.4);
      } else {
        const beat = x => Math.exp(-(((t - x) / .045) ** 2));
        const hit = Math.min(1, beat(.6) + beat(.78) * .75);
        ring(c, a * (.28 + hit * .62), 2.4 + hit * 1.6);
      }
      return;
    }
    const breath = act.breathe ? .7 + .3 * Math.sin(layer.t * 1.6) : 1;
    const bright = a * breath * (.85 + energy * .15);
    const reach = Math.min(path.len * .4, act.speed * act.tail);   // the tail keeps its length at the slower pace
    ring(c, a * (.24 + .06 * breath), 2.4);
    for (let i = 0; i < act.lights; i++) {
      const way = act.mirror && i ? -1 : 1;
      const head = act.mirror ? TAB + way * layer.s : layer.s + i * path.len / act.lights;
      comet(head, -way * reach, c, bright);
      if (!act.sparks) continue;
      for (let k = 1; k <= 4; k++) {   // letters landing behind the pen
        const at = head - way * (reach + k * 17);
        stroke(at, at - way * 5, white(c, .4), bright * (.35 + .35 * Math.sin(layer.t * 6 - k * 1.7)), 2);
      }
    }
  }

  function draw(now) {
    frame = 0;
    const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; clock += dt;
    const ease = (v, to, rate) => v + (to - v) * (1 - Math.exp(-rate * dt));
    power = ease(power, running ? 1 : 0, running ? 4 : 2.2);
    energy *= Math.exp(-2.4 * dt); flash *= Math.exp(-2.2 * dt);
    color = color.map((v, i) => ease(v, goal[i], 6));
    line.clearRect(-PAD, -PAD, tube.width, tube.height);

    /* a half typed command wakes a quiet, still tube */
    const typed = !running && input.value.trim();
    if (typed) ring(rgb(IDLE), .3 * (1 - power), 1.6);

    /* the old activity fades out while the new one fades in */
    layers.forEach((l, i) => {
      l.a = ease(l.a, i === layers.length - 1 ? 1 : 0, 5);
      l.t += dt;
      l.s += l.act.speed * PACE * (1 + energy * .3) * dt;
      if (l.a * power > .01) paint(l, l.a * power);
    });
    layers = layers.filter((l, i) => i === layers.length - 1 || l.a > .02);

    /* a ripple leaves the task tab both ways round the rim whenever something new begins */
    pulses = pulses.filter(p => (p.t += dt) < 1.3);
    for (const p of pulses) {
      const u = p.t / 1.3, far = path.len * .5 * (1 - (1 - u) ** 2.4), a = (1 - u) ** 1.4 * .6;
      for (const way of [1, -1]) stroke(TAB + way * far, TAB + way * Math.max(0, far - 70), white(p.c, .35), a, 2.4);
    }
    /* one glow for done or answered; a warning blinks three times */
    if (flash > .01) ring(flashColor, flash * (blink ? .5 + .5 * Math.cos(flash * 17) : 1), 3.2);

    out.clearRect(0, 0, lineEl.width, lineEl.height);
    out.globalCompositeOperation = 'lighter';
    for (const [blur, strength] of [[9, .85], [4, 1], [0, 1]]) {
      out.filter = blur ? `blur(${blur * ratio}px)` : 'none';
      out.globalAlpha = strength;
      out.drawImage(tube, 0, 0);
    }
    if (running || power > .01 || flash > .01 || pulses.length) wake();
  }
  const now = () => performance.now();
  function wake() { if (!frame && !still.matches) { if (now() - last > 100) last = now(); frame = requestAnimationFrame(draw); } }

  const enter = name => layers.push({ act: ACTS[name], name, a: 0, t: 0, s: layers.length ? layers[layers.length - 1].s : TAB });

  N.beam = {
    ACTS, activityOf,
    start(kindColor) {
      kind = kindColor || kind;
      if (!running) { running = true; flash = 0; layers = []; enter('think'); goal = rgb(ACTS.think.color); color = goal; this.push(); }
      wake();
    },
    /* a new activity: new colour, pace and pattern, and a ripple from the tab */
    set(name) {
      if (!ACTS[name]) name = 'think';
      const tone = ACTS[name].color || kind, was = layers.length ? layers[layers.length - 1].name : '';
      goal = rgb(tone);
      if (was !== name) {
        enter(name);
        if (was === 'ask') { flash = 1; flashColor = goal; blink = 0; }
      }
      this.push(); return tone;
    },
    push() { energy = Math.min(1.4, energy + .7); if (pulses.length < 3) pulses.push({ t: 0, c: goal }); wake(); },
    fail() { flash = 1; flashColor = rgb(RED); blink = 1; wake(); },
    stop(ok) { running = false; if (ok) { goal = rgb(GREEN); flash = 1; flashColor = goal; blink = 0; } wake(); },
  };

  input.addEventListener('input', wake);
  new ResizeObserver(size).observe(box);
  size();
})();
