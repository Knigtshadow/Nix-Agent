/* The storyboard section of the video studio: shots with script, animation and layers.
   It lives in video/storyboard.json, which the agent writes too. */
(() => {
  const { api, on, toast } = N;
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k.startsWith('on')) el[k] = v;
      else if (v !== false) el.setAttribute(k, v === true ? '' : v);
    }
    el.append(...kids);
    return el;
  };
  const CHOICES = {
    format: ['reel', 'ad', 'feed', 'promo', 'explainer', 'cartoon'],
    purpose: ['hook', 'problem', 'value', 'proof', 'transition', 'cta'],
    motion: ['none', 'zoom-in', 'zoom-out', 'pan-left', 'pan-right'],
    transition: ['none', 'fade', 'slide-left', 'slide-up', 'zoom', 'slide-right', 'flash'],
    look: ['none', 'cinematic', 'warm', 'cool', 'vivid', 'mono', 'vintage'],
    anim: ['pop', 'none', 'fade', 'rise', 'slide-left', 'float']
  };
  const FIELDS = [['visual', 'What we see'], ['script', 'Voiceover / script'], ['on_screen', 'On-screen words'],
    ['animation', 'How it moves'], ['lighting', 'Light and texture'], ['sound', 'Sound']];

  on('studio-built', studio => {
    let board = null, rev = '', score = null, dirty = false, timer = 0, poll = 0;
    const panel = h('div', { class: 'sb', hidden: true });
    const button = h('button', { class: 'vs-btn', 'aria-pressed': 'false', title: 'Storyboard and script' }, 'Storyboard');
    button.onclick = () => {
      panel.hidden = !panel.hidden;
      button.setAttribute('aria-pressed', String(!panel.hidden));
      clearInterval(poll);
      if (panel.hidden) return;
      load();
      poll = setInterval(() => studio.root.isConnected ? (!dirty && !panel.contains(document.activeElement) && load()) : clearInterval(poll), 3000);
    };
    studio.root.querySelector('.vs-status').after(button);
    studio.root.append(panel);

    async function load() {
      try {
        const res = await api.get('/api/studio/storyboard');
        if (dirty || (res.rev === rev && board)) return;
        if (res.error) return studio.status(res.error);
        ({ storyboard: board, rev, score } = res);
        draw();
      } catch (e) { studio.status('Storyboard: ' + e.message); }
    }
    async function save() {
      clearTimeout(timer);
      try {
        const res = await api.post('/api/studio/storyboard', { project: studio.project, storyboard: board });
        ({ rev, score } = res);
        dirty = false;
        studio.status('Storyboard saved');
        drawScore();
      } catch (e) { studio.status('Not saved: ' + e.message); }
    }
    function changed(redraw) {
      dirty = true;
      clearTimeout(timer);
      timer = setTimeout(save, 600);
      if (redraw) draw();
    }
    const select = (object, key, options) => {
      const el = h('select', { 'aria-label': key }, ...options.map(v => h('option', { value: v }, v)));
      el.value = object[key] || options[0];
      el.onchange = () => { object[key] = el.value; changed(); };
      return el;
    };
    const input = (object, key, label, rows = 2) => {
      const el = h('textarea', { rows });
      el.value = object[key] || '';
      el.oninput = () => { object[key] = el.value; changed(); };
      return h('label', {}, label, el);
    };

    function frame(shot) {
      const pictures = studio.media().filter(m => m.kind === 'image');
      const pick = h('select', { 'aria-label': 'Frame' }, h('option', { value: '' }, 'No frame'),
        ...pictures.map(m => h('option', { value: m.src }, m.name)));
      if (shot.image && !pictures.some(m => m.src === shot.image)) pick.append(h('option', { value: shot.image }, shot.image));
      pick.value = shot.image || '';
      pick.onchange = () => { shot.image = pick.value; changed(true); };
      return h('div', { class: 'sb-frame' },
        shot.image ? h('img', { src: studio.url(shot.image), alt: shot.visual || 'storyboard frame', loading: 'lazy' }) : h('span', {}, 'No frame yet'), pick);
    }

    function card(shot, i) {
      const seconds = h('input', { type: 'number', min: 0.3, max: 60, step: 0.1, value: shot.seconds, 'aria-label': 'Seconds' });
      seconds.onchange = () => { shot.seconds = +seconds.value || 2.5; changed(); };
      const layers = shot.elements.map((e, n) => h('div', { class: 'sb-layer', title: e.src || 'not cut out yet' },
        h('span', { class: e.src ? '' : 'missing' }, e.name), select(e, 'anim', CHOICES.anim),
        h('button', { title: 'Remove layer', onclick: () => { shot.elements.splice(n, 1); changed(true); } }, '✕')));
      return h('article', { class: 'sb-shot' },
        h('header', {}, h('b', {}, String(i + 1)), select(shot, 'purpose', CHOICES.purpose), seconds, 's',
          h('button', { title: 'Delete shot', onclick: () => { board.shots.splice(i, 1); changed(true); } }, '✕')),
        frame(shot),
        ...FIELDS.map(([key, label]) => input(shot, key, label)),
        h('div', { class: 'sb-row' }, select(shot, 'motion', CHOICES.motion), select(shot, 'transition', CHOICES.transition), select(shot, 'look', CHOICES.look)),
        h('div', { class: 'sb-layers' }, ...layers));
    }

    let scoreEl = null;
    function drawScore() {
      if (!scoreEl || !score) return;
      scoreEl.replaceChildren(
        h('summary', {}, `Plan score ${score.measured}/100`),
        ...score.checks.map(c => h('p', {}, h('b', {}, `${c.points}/${c.of} ${c.name}`), ' ' + c.note)),
        ...Object.entries(score.judged).map(([k, v]) => h('p', {}, h('b', {}, `${v.score}/10 ${k.replace('_', ' ')} (judged)`), ' ' + v.evidence)),
        h('p', { class: 'vs-empty' }, score.note));
    }

    function draw() {
      const add = () => { board.shots.push({ seconds: 2.5, purpose: board.shots.length ? 'value' : 'hook', elements: [] }); changed(true); };
      const build = async () => {
        if (!board.shots.some(s => s.image || s.on_screen || s.elements.length)) return toast('Add a frame or on-screen words first.');
        try {
          await save();
          await api.post('/api/studio/storyboard/build', { project: studio.project, storyboard: board });
          button.click();
          studio.reload();
        } catch (e) { studio.status('Build failed: ' + e.message); }
      };
      const open = scoreEl?.open;
      scoreEl = h('details', { class: 'sb-score', open: !!open });
      const top = panel.scrollTop;
      panel.replaceChildren(
        h('div', { class: 'sb-head' }, input(board, 'title', 'Title', 1), input(board, 'concept', 'Concept', 1), input(board, 'audience', 'Audience', 1),
          h('label', {}, 'Format', select(board, 'format', CHOICES.format)),
          h('button', { class: 'vs-btn', onclick: add }, 'Add shot'), h('button', { class: 'vs-btn sb-build', onclick: build }, 'Build timeline')),
        scoreEl,
        board.shots.length ? h('div', { class: 'sb-grid' }, ...board.shots.map(card))
          : h('p', { class: 'vs-empty' }, 'No shots yet. Add one, or ask the agent to storyboard your idea.'));
      panel.scrollTop = top;
      drawScore();
    }
  });
})();
