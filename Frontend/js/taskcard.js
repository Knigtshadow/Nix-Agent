/* The glass card that rises from behind the message box and says what kind of work is running. */
(() => {
  const { $, state, on } = N;

  /* 24x24 outlines, one per kind of work (see tools/task_kind.py) */
  const GLYPHS = {
    app: 'M7 3h10v18H7zM11 18h2',
    audio: 'M9 18V5l11-2v13M9 18a3 3 0 11-6 0 3 3 0 016 0zM20 16a3 3 0 11-6 0 3 3 0 016 0z',
    task: 'M5 12l4 4L19 6',
    code: 'M8.5 7L3.5 12l5 5M15.5 7l5 5-5 5M13.5 4.5l-3 15',
    web: 'M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c3 2.6 3 15.4 0 18M12 3c-3 2.6-3 15.4 0 18',
    video: 'M4 6h16v12H4zM10 9l5 3-5 3z',
    motion: 'M3 17c4-12 8 4 12-6M15 11a3 3 0 106 0 3 3 0 00-6 0M3 7h5M3 11h3',
    three_d: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
    image: 'M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15.5 9.5h.01',
    design: 'M4 20l4-1L19 8l-3-3L5 16zM14 7l3 3M4 4h7',
    files: 'M4 6h6l2 2h8v11H4z',
    research: 'M10.5 4a6.5 6.5 0 100 13 6.5 6.5 0 000-13zM15.5 15.5L21 21',
  };

  const svg = kind => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" `
    + `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${GLYPHS[kind] || GLYPHS.code}"/></svg>`;

  const PLAIN = '#8ea2ff';
  let wrap, shownFor = null, carded = false, leaving = 0, base = '', doing = '';

  function build() {
    const composer = $('#composer');
    wrap = document.createElement('div');
    wrap.className = 'taskwrap';
    wrap.setAttribute('role', 'status');
    wrap.innerHTML = '<div class="tasktab"><span class="tc-scene"><span class="tc-cube">'
      + '<i></i><i></i><i></i><i></i><i></i><i></i></span></span>'
      + '<b class="tc-label"></b>'
      + '<span class="tc-bar"></span></div>';
    composer.parentNode.insertBefore(wrap, composer);
    wrap.querySelector('.tasktab').addEventListener('click', () => {
      if (doing === 'ask') question()?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  }

  /* the approval or question card still waiting in this chat */
  const question = () => [...(shownFor?.container.querySelectorAll('.ask') || [])].find(el => el.querySelector('button:not(:disabled)'));

  const waiting = () => !!question()?.dataset.followup && (state.cid || '') === (shownFor.cid || '');

  /* every run lights the line; the tab joins only when the server names the kind of work */
  function show(run) {
    clearTimeout(leaving);
    if (shownFor !== run) {
      shownFor = run; carded = false; base = ''; doing = '';
      wrap.classList.remove('on', 'done');
      delete wrap.dataset.act; delete wrap.dataset.kind; delete $('#composer').dataset.kind;
      wrap.style.removeProperty('--tc');
      N.beam.start(PLAIN);
      if (run.doing) become(run.doing);
    }
    if (!run.kind) return;
    if (!carded) {
      carded = true;
      const { kind, label, title } = run.kind;
      wrap.querySelectorAll('.tc-cube i').forEach(face => { face.innerHTML = svg(kind); });
      wrap.querySelector('.tasktab').title = title;
      wrap.dataset.kind = $('#composer').dataset.kind = kind;
      base = label;
      N.beam.start(getComputedStyle(wrap).getPropertyValue('--tc').trim());
      const now = doing; doing = '';
      if (now) become(now); else wrap.querySelector('.tc-label').textContent = base;
    }
    wrap.classList.remove('done');
    wrap.classList.add('on');
  }

  /* the tab and the light change together: what the agent does now sets the words, colour and motion */
  function become(name) {
    if (name === doing) return;
    doing = wrap.dataset.act = name;
    const label = wrap.querySelector('.tc-label');
    label.textContent = [base, N.beam.ACTS[name].label].filter(Boolean).join(' · ');
    label.classList.remove('swap'); void label.offsetWidth; label.classList.add('swap');
    wrap.style.setProperty('--tc', N.beam.set(name));
  }
  on('run-activity', ({ run, ev, d }) => {
    const name = N.beam.activityOf(ev, d);
    if (name) run.doing = name;
    if (run !== shownFor) return;
    if (ev === 'error') N.beam.fail();
    /* other helpers may keep working while one waits for an answer: keep calling until it is given */
    if (doing === 'ask' && name !== 'ask' && question()) return;
    if (name && name !== doing) become(name);
    else if (ev === 'tool' && (!d.status || d.status === 'running') || ev === 'steps') N.beam.push();
    if (ev === 'tool_result' && d.ok === false) N.beam.fail();
  });

  function hide() {
    clearTimeout(leaving);
    shownFor = null;
    N.beam.stop(false);
    wrap.classList.remove('on', 'done');
  }

  on('run-state', () => {
    if (!wrap) return;
    const run = state.run;
    if (run && (!run.cid || state.cid === run.cid)) show(run);
    else if (!wrap.classList.contains('done') && !waiting()) {
      clearTimeout(leaving);
      leaving = setTimeout(hide, 0);   // a run that just ended reports 'run-ended' right after this
    }
  });
  /* a finished task rests for a moment, then sinks back behind the box */
  on('run-ended', cid => {
    if (!wrap || !shownFor || shownFor.cid !== cid) return;
    const failed = shownFor.stopped;
    if (failed) return hide();
    /* a question that outlives its run keeps the line calling until it is answered */
    if (waiting()) {
      become('ask');
      if (!carded) wrap.querySelectorAll('.tc-cube i').forEach(face => { face.innerHTML = svg('task'); });
      wrap.classList.add('on');
      return;
    }
    delete wrap.dataset.act;
    if (!carded) { N.beam.stop(true); shownFor = null; return; }
    wrap.classList.add('on', 'done');
    wrap.querySelector('.tc-label').textContent = base;
    wrap.style.setProperty('--tc', '#4ade80');
    N.beam.stop(true);
    leaving = setTimeout(hide, 1600);
  });

  build();
})();
