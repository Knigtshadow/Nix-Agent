/* Live work: while a picture or video is being made, the tools in use slide in on the right of the
   task tab, and open a drawer with each agent's cursor, its steps and the latest preview frames. */
(() => {
  const { $, state, on } = N;
  const MEDIA = /ae_engine|after.?effects|studio_vision|storyboard|video|reel|render|ffmpeg|blender|motion|timeline\.json|computer|gemini.*image/i;
  const TOOLS = [[/studio_pictures|"pictures"/i, 'Gemini pictures', 'gemini'], [/studio_story|"story"|storyboard/i, 'Storyboard', 'story'], [/ae_engine|after.?effects/i, 'After Effects', 'ae'],
    [/blender|studio_model/i, 'Blender', 'blender'], [/studio_vision|studio_look/i, 'Preview check', 'eye'], [/studio_get_asset/i, 'Finding files', 'down'], [/studio_act|omni[\\/]+requests/i, 'Omni Studio', 'layers'],
    [/ask_gemini|ask_antigravity/i, 'Gemini', 'gemini'], [/ffmpeg|ffprobe/i, 'FFmpeg', 'film'], [/computer|cua|screenshot/i, 'Computer use', 'pointer'], [/image/i, 'Images', 'picture'],
    [/swarm|subagent|spawn/i, 'Swarm', 'swarm'], [/search_files|glob|read|list|search\b(?=.*pattern)/i, 'Reading', 'doc'], [/search|fetch|web/i, 'Web', 'globe'], [/write|edit/i, 'Editing', 'edit']];
  const HUES = ['#7aa2ff', '#ff7ab8', '#5eead4', '#fbbf24', '#c4a0ff', '#86efac', '#fb923c', '#67e8f9'];
  const make = (tag, props, ...kids) => { const el = Object.assign(document.createElement(tag), props); el.append(...kids); return el; };

  const wrap = $('.taskwrap');
  if (!wrap) return;
  const bar = make('button', { className: 'lw-bar', type: 'button', title: 'Show live work', hidden: true });
  const cursors = make('div', { className: 'lw-cursors' }), steps = make('ol', { className: 'lw-steps' });
  const frame = make('img', { className: 'lw-frame', alt: 'Latest preview frames', hidden: true });
  const drawer = make('aside', { className: 'lw-drawer', ariaLabel: 'Live work' },
    make('header', {}, make('strong', { textContent: 'Live work' }),
      make('button', { type: 'button', textContent: '✕', title: 'Close', onclick: () => open(false) })),
    frame, cursors, steps);
  wrap.append(bar);
  wrap.parentNode.append(drawer);
  frame.onerror = () => { frame.hidden = true; };

  let run = null, agents = new Map(), used = [];
  const open = yes => drawer.classList.toggle('on', yes);
  bar.onclick = () => open(!drawer.classList.contains('on'));

  function reset(next) {
    run = next; agents = new Map(); used = [];
    cursors.replaceChildren(); steps.replaceChildren(); bar.replaceChildren();
    bar.hidden = frame.hidden = true;
    open(false);
  }
  function cursor(name, doing) {
    let a = agents.get(name);
    if (!a) {
      a = make('div', { className: 'lw-cursor' }, make('i', {}), make('b', { textContent: name }), make('span', {}));
      a.style.setProperty('--c', HUES[agents.size % HUES.length]);
      agents.set(name, a);
      cursors.append(a);
    }
    a.lastChild.textContent = doing;
  }
  function chip(label) {   /* the icon only; its name is the tooltip and what a screen reader says */
    if (used[0] === label) return;
    used = [label, ...used.filter(x => x !== label)].slice(0, 5);
    bar.replaceChildren(...used.map((x, i) => {
      const el = make('span', { className: i ? '' : 'now', title: x, innerHTML: N.icon((TOOLS.find(t => t[1] === x) || [0, 0, 'spark'])[2]) });
      el.setAttribute('role', 'img'); el.setAttribute('aria-label', x);
      return el;
    }));
  }

  on('run-activity', ({ run: current, ev, d }) => {
    if (current.cid && state.cid !== current.cid) return;
    if (current !== run) reset(current);
    if (!/^(tool|tool_result|subagent|subagent_tool|swarm|swarm_message)$/.test(ev)) return;
    const args = typeof d.args === 'string' ? d.args : JSON.stringify(d.args || {});
    const text = `${d.name || ''} ${args} ${d.target || ''}`;
    const output = String(d.output || '');
    if (bar.hidden && !(MEDIA.test(text) || /video|motion|three_d|image/.test(current.kind?.kind || ''))) return;
    bar.hidden = false;
    if (ev === 'tool_result') {
      if (/sheet\.png|preview\.mp4/.test(output)) {
        frame.src = N.inProject('/api/media/file?path=video%2Fpreviews%2Fsheet.png') + '&v=' + Date.now();
        frame.hidden = false;
      }
      if (d.ok === false) steps.firstChild?.classList.add('bad');
      return;
    }
    const label = (TOOLS.find(([re]) => re.test(text)) || [null, d.name || 'Working'])[1];
    chip(label);
    const who = String(d.agent || (ev.startsWith('s') ? d.name : '') || 'Orion').slice(0, 24);
    cursor(who, label);
    if (ev === 'tool' && d.status && d.status !== 'running') return;
    steps.prepend(make('li', {}, make('b', { textContent: label }), make('span', { textContent: `${who} · ${(d.target || args).slice(0, 90)}` })));
    while (steps.children.length > 40) steps.lastChild.remove();
  });
  on('run-state', () => { if (run && run.cid && state.cid !== run.cid) reset(null); });
})();
