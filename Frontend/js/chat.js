/* Conversation thread: history, live streaming, process steps, approvals and questions. */
(() => {
  const { $, $$, esc, h, api, state, toast, emit, on, md, codeBlock } = N;
  const thread = () => $('#thread');
  const scroller = () => $('#chatScroll');

  /* ---------- scrolling ---------- */
  let stick = true;
  const atBottom = () => { const s = scroller(); return s.scrollHeight - s.scrollTop - s.clientHeight < 60; };
  function follow(force) {
    if (force) stick = true;
    if (stick) scroller().scrollTop = scroller().scrollHeight;
  }
  function initScroll() {
    scroller().addEventListener('scroll', () => { stick = atBottom(); $('#toBottom').hidden = stick || state.route !== 'chat'; }, { passive: true });
    $('#toBottom').onclick = () => follow(true);
  }

  /* ---------- tool descriptions ---------- */
  const VERBS = {
    read_file: ['Reading', 'Read'], view_file: ['Reading', 'Read'], Read: ['Reading', 'Read'],
    list_dir: ['Listing', 'Listed'], glob_files: ['Finding', 'Found'], search: ['Searching', 'Searched'], grep_search: ['Searching', 'Searched'],
    edit_file: ['Editing', 'Edited'], write_file: ['Writing', 'Wrote'], replace_file_content: ['Editing', 'Edited'], write_to_file: ['Writing', 'Wrote'],
    run_command: ['Running', 'Ran'], Bash: ['Running', 'Ran'], web_search: ['Searching web', 'Searched web'], fetch_url: ['Fetching', 'Fetched'],
    delete_path: ['Deleting', 'Deleted'], move_path: ['Moving', 'Moved'], copy_path: ['Copying', 'Copied'], make_dir: ['Creating', 'Created'],
    remember: ['Saving memory', 'Saved memory'], recall: ['Recalling', 'Recalled'], update_plan: ['Planning', 'Updated plan'], check_syntax: ['Checking', 'Checked'],
    spawn_subagent: ['Delegating', 'Delegated'], ToolSearch: ['Loading tools', 'Loaded tools']
  };
  /* MCP tools arrive as mcp__server__tool */
  const toolName = n => String(n || 'tool').replace(/^mcp__.+?__/, '');
  const EXPLORE = new Set(['read_file', 'view_file', 'Read', 'list_dir', 'glob_files', 'search', 'grep_search', 'web_search', 'fetch_url', 'recall']);
  const EDITS = new Set(['edit_file', 'write_file', 'replace_file_content', 'write_to_file']);
  const RUNS = new Set(['run_command', 'Bash']);

  function parseArgs(a) {
    if (typeof a !== 'string') return a || {};
    try { return JSON.parse(a) || {}; } catch { return { input: a }; }
  }
  const pick = (a, ...keys) => { for (const k of keys) if (typeof a[k] === 'string' && a[k]) return a[k]; return ''; };
  const filePath = a => pick(a, 'path', 'file_path', 'Path', 'TargetFile', 'AbsolutePath', 'filename');
  const lineCount = s => (s ? String(s).split('\n').length : 0);

  function stepTarget(name, a) {
    if (RUNS.has(name)) return pick(a, 'label', 'command', 'CommandLine');
    return filePath(a) || pick(a, 'pattern', 'query', 'url', 'command', 'key', 'source', 'name', 'task');
  }

  function stepEl(rawName, args, status, output, ok) {
    const name = toolName(rawName);
    const a = parseArgs(args);
    const v = VERBS[name];
    const running = status === 'running';
    const verb = v ? v[running ? 0 : 1] : name;
    const file = filePath(a);
    const target = stepTarget(name, a);
    let delta = '';
    if (EDITS.has(name) && !running) {
      const add = lineCount(pick(a, 'new_text', 'content', 'Content', 'ReplacementContent'));
      const del = lineCount(pick(a, 'old_text', 'TargetContent'));
      delta = `${add ? `<span class="add">+${add}</span>` : ''} ${del ? `<span class="del">-${del}</span>` : ''}`;
    }
    const targetHtml = file && (EDITS.has(name) || EXPLORE.has(name))
      ? `<a class="target" data-open-file="${esc(file)}" title="${esc(file)}">${esc(file.split(/[\\/]/).pop())}</a>`
      : `<span class="target" title="${esc(target)}">${esc(target.split('\n')[0])}</span>`;
    const el = h(`<details class="step ${running ? 'running' : ''} ${ok === false ? 'failed' : ''}"><summary><span class="verb">${esc(verb)}</span>${targetHtml}${delta}<i data-icon="chevRight"></i></summary><div class="step-detail"></div></details>`);
    el.stepData = { name: rawName, args: a };
    el.addEventListener('toggle', () => {
      const d = $('.step-detail', el);
      if (!el.open || d.firstChild) return;
      d.innerHTML = `<div class="step-label">Tool arguments</div>${codeBlock(JSON.stringify(a, null, 2), 'json')}` +
        (output ? `<div class="step-label">Tool output</div>${codeBlock(String(output), 'output')}` : '');
    });
    return el;
  }

  /* ---------- a turn = one agent reply: collapsible process blocks, prose, cards ---------- */
  class Turn {
    constructor(parent, historic) {
      this.historic = historic;
      this.el = h(`<div class="turn${historic ? ' past' : ''}"></div>`);
      parent.appendChild(this.el);
      this.work = null; this.text = null; this.raw = ''; this.thought = null;
      this.steps = new Map(); this.allText = [];
    }
    workBody(label) {
      if (!this.work) {
        this.text = null;
        this.work = h('<details class="work live" open><summary><span class="lbl"></span><i data-icon="chevRight"></i></summary><div class="work-body"></div></details>');
        this.work.t0 = Date.now();
        this.work.label = label || 'Working';
        this.el.appendChild(this.work);
        const body = $('.work-body', this.work);
        body.addEventListener('scroll', () => body.classList.toggle('scrolled', body.scrollTop > 4));
      }
      if (label) this.work.label = label;
      this.tick();
      return $('.work-body', this.work);
    }
    tick() {
      if (!this.work) return;
      const secs = Math.round((Date.now() - this.work.t0) / 1000);
      $('.lbl', this.work).textContent = `${this.work.label}${secs ? '  ' + secs + 's' : ''}`;
    }
    scrollWork() {
      if (!this.work) return;
      const b = $('.work-body', this.work);
      b.scrollTop = b.scrollHeight;
    }
    /* seconds: known duration, or null for history where it was not stored */
    closeWork(seconds) {
      const w = this.work;
      if (!w) return;
      const secs = seconds === undefined ? Math.max(1, Math.round((Date.now() - w.t0) / 1000)) : seconds;
      const n = $$('.step', w).length;
      $('.lbl', w).textContent = secs ? `Worked for ${fmtSecs(secs)}` : n ? `Worked through ${n} step${n === 1 ? '' : 's'}` : 'Thought';
      w.classList.remove('live');
      w.open = false;
      this.work = null; this.thought = null;
    }
    think(chunk) {
      const body = this.workBody('Thinking');
      if (!this.thought) { this.thought = h('<div class="thought"></div>'); body.appendChild(this.thought); }
      this.thought.textContent += chunk;
      this.scrollWork();
    }
    tool(id, rawName, args, status, output, ok) {
      const name = toolName(rawName);
      const label = EXPLORE.has(name) ? 'Exploring' : EDITS.has(name) ? 'Editing' : RUNS.has(name) ? 'Running' : 'Working';
      this.thought = null;
      /* a call is announced first without arguments, then again with them: one row per id */
      const old = this.steps.get(id);
      if (old) {
        const a = parseArgs(args);
        const el = stepEl(rawName, Object.keys(a).length ? a : old.stepData.args, status, output, ok);
        el.open = old.open;
        old.replaceWith(el);
        this.steps.set(id, el);
        return;
      }
      const body = this.workBody(label);
      const el = stepEl(rawName, args, status, output, ok);
      body.appendChild(el);
      this.steps.set(id, el);
      this.scrollWork();
    }
    toolResult(id, ok, output) {
      const old = this.steps.get(id);
      if (!old) return;
      const el = stepEl(old.stepData.name, old.stepData.args, 'done', output, ok);
      el.open = old.open;
      old.replaceWith(el);
      this.steps.set(id, el);
    }
    note(text) { this.workBody().appendChild(h(`<div class="note">${esc(text)}</div>`)); this.thought = null; this.scrollWork(); }
    delta(chunk) {
      if (!this.text) {
        this.closeWork(this.historic ? null : undefined);
        this.text = h(`<div class="prose${this.historic ? '' : ' live'}"></div>`);
        this.el.appendChild(this.text);
        this.raw = '';
      }
      this.raw += chunk;
      this.dirty = true;
      if (!this.frame) this.frame = requestAnimationFrame(() => this.flush());
    }
    flush() {
      this.frame = 0;
      if (this.text && this.dirty) { this.text.innerHTML = md(this.raw); this.dirty = false; follow(); }
    }
    endText() { if (this.text) { this.flush(); this.text.classList.remove('live'); this.allText.push(this.raw); this.text = null; } }
    card(el) { this.endText(); this.closeWork(this.historic ? null : undefined); this.el.appendChild(el); }
    finish(seconds, when) {
      this.endText();
      this.closeWork(seconds);
      $$('.step.running', this.el).forEach(s => s.classList.remove('running'));
      if (this.allText.length) this.el.appendChild(actionRow(this.allText.join('\n\n'), when));
    }
  }

  const fmtSecs = s => s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;

  function actionRow(text, when) {
    const row = h(`<div class="actions">
      <button class="ibtn" data-a="copy" title="Copy" aria-label="Copy response"><i data-icon="copy"></i></button>
      <button class="ibtn" data-a="fork" title="Fork conversation" aria-label="Fork conversation"><i data-icon="fork"></i></button>
      <button class="ibtn" data-a="up" title="Good response" aria-label="Good response"><i data-icon="up"></i></button>
      <button class="ibtn" data-a="down" title="Bad response" aria-label="Bad response"><i data-icon="thumbDown"></i></button>
      <time>${when ? (N.age(when) === 'now' ? 'just now' : N.age(when) + ' ago') : ''}</time></div>`);
    row.addEventListener('click', e => {
      const b = e.target.closest('[data-a]');
      if (!b) return;
      if (b.dataset.a === 'copy') N.copy(text);
      else if (b.dataset.a === 'fork') fork();
      else {
        const was = b.classList.contains('on');
        $$('[data-a="up"],[data-a="down"]', row).forEach(x => x.classList.remove('on'));
        b.classList.toggle('on', !was);
      }
    });
    return row;
  }

  async function fork() {
    if (!state.cid) return;
    try {
      const from = state.cid;
      const r = await api.post(`/api/conversations/${encodeURIComponent(from)}/fork`);
      const id = r.id || r.conversation_id || (r.conversation && r.conversation.id);
      if (!id) throw new Error('No conversation returned');
      N.sidebar.tag(id, N.sidebar.projectOf(from));
      await N.sidebar.refresh();
      open(id);
    } catch (e) { toast('Fork failed: ' + e.message); }
  }

  function userBubble(text, attachments) {
    const el = h(`<div class="user-bubble">${esc(text)}</div>`);
    if (attachments && attachments.length) {
      el.appendChild(h(`<div class="atts">${attachments.map(a => `<span class="chip"><span>${esc(String(a).split(/[\\/]/).pop())}</span></span>`).join('')}</div>`));
    }
    return el;
  }

  function setHome(isHome) { $('#viewChat').classList.toggle('is-home', isHome); }

  /* ---------- history ---------- */
  function renderHistory(messages, updated) {
    const box = thread();
    box.replaceChildren();
    let turn = null;
    const endTurn = last => { if (turn) { turn.finish(null, last ? updated : 0); turn = null; } };
    for (const m of messages) {
      if (m.role === 'user') {
        endTurn();
        const bubble = userBubble(m.content || '');
        bubble.classList.add('past');
        box.appendChild(bubble);
      } else if (m.role === 'assistant') {
        turn = turn || new Turn(box, true);
        if (m.content) { turn.delta(m.content); turn.flush(); turn.endText(); }
        (m.tool_calls || []).forEach(c => {
          const fn = c.function || c;
          turn.tool(c.id, fn.name || 'tool', fn.arguments || fn.args, 'done');
        });
      } else if (m.role === 'tool' && turn) {
        turn.toolResult(m.tool_call_id, !/^(error|denied)\b/i.test(m.content || ''), m.content);
      }
    }
    endTurn(true);
    box.classList.remove('history');
    void box.offsetWidth; /* restart the fade when switching between two conversations */
    box.classList.add('history');
  }

  let openSeq = 0;
  async function open(cid) {
    const seq = ++openSeq;
    state.cid = cid;
    emit('route', 'chat');
    if (state.run && state.run.cid === cid) {
      thread().replaceChildren(...state.run.history, state.run.container);
      setHome(false); follow(true); N.sidebar.render(); emit('crumbs'); emit('run-state');
      return;
    }
    N.sidebar.render(); emit('crumbs'); emit('run-state');
    try {
      const d = await api.get('/api/conversations/' + encodeURIComponent(cid));
      if (seq !== openSeq) return;
      state.artifacts = d.artifacts || [];
      renderHistory(d.messages || [], d.conversation && d.conversation.updated);
      renderChecklist([]);
      setHome(false); follow(true); emit('artifacts');
      const last = (d.messages || []).at(-1);
      /* a stored final answer means the run is over; replaying it would repeat old cards */
      if (last && !(last.role === 'assistant' && last.content && !last.tool_calls)) reattach(cid);
    } catch (e) { if (seq === openSeq) toast('Could not open conversation: ' + e.message); }
  }

  function reset() {
    openSeq++;
    state.cid = null; state.artifacts = [];
    thread().replaceChildren();
    renderChecklist([]);
    setHome(true);
    emit('route', 'chat'); N.sidebar.render(); emit('crumbs'); emit('run-state'); emit('artifacts');
    $('#input').focus();
  }

  function renderChecklist(steps, title) {
    const box = $('#checklist');
    if (!steps.length) { box.replaceChildren(); return; }
    const done = steps.filter(s => s.status === 'done').length;
    const wasOpen = $('details', box)?.open;
    box.replaceChildren(h(`<details class="checklist" ${wasOpen ? 'open' : ''}><summary><span>${esc(title || 'Steps')}</span><span>${done}/${steps.length}</span></summary><ol>${steps.map(s =>
      `<li class="${s.status === 'done' ? 'done' : s.status === 'in_progress' ? 'active' : ''}">${esc(s.title || s.text || s)}</li>`).join('')}</ol></details>`));
  }

  const planSteps = plan => String(plan).split('\n').map(l => l.match(/^\s*(?:[-*]|\d+[.)])\s*(?:\[([ xX~/-])\]\s*)?(.+)/)).filter(Boolean)
    .map(m => ({ title: m[2], status: /x/i.test(m[1] || '') ? 'done' : /[~\/-]/.test(m[1] || '') ? 'in_progress' : 'pending' }));

  /* ---------- approvals and questions ---------- */
  function approvalCard(run, d) {
    const a = parseArgs(d.args);
    const el = h(`<div class="ask"><h4>Allow ${esc(d.name)}${a.BypassSandbox ? ' outside the sandbox' : ''}?</h4>${codeBlock(a.command || a.CommandLine || JSON.stringify(a, null, 2), a.command || a.CommandLine ? 'shell' : 'json')}
      ${a.ServerName === 'after-effects-bridge' ? '<p class="note">Accepting also allows the other ordinary After Effects steps in this chat. Deleting, new or opened projects and scripts still ask.</p>' : ''}
      <div class="acts"><button class="btn" data-v="0">Reject</button><button class="btn primary" data-v="1">Accept</button></div></div>`);
    el.addEventListener('click', async e => {
      const b = e.target.closest('[data-v]');
      if (!b) return;
      $$('[data-v]', el).forEach(x => (x.disabled = true));
      const ok = b.dataset.v === '1';
      try {
        await api.post('/api/approve', { conversation_id: run.cid, call_id: d.id, approve: ok });
        el.replaceWith(h(`<div class="note">${ok ? 'Accepted' : 'Rejected'} ${esc(d.name)}</div>`));
      } catch (err) { toast(err.message); $$('[data-v]', el).forEach(x => (x.disabled = false)); }
    });
    return el;
  }

  function questionCard(run, d) {
    const q = (Array.isArray(d.questions) && d.questions[0]) || d;
    const multi = !!(q.is_multi_select || d.is_multi_select);
    const options = (q.options || d.options || []).map(o => typeof o === 'string' ? o : o.label || o.text || JSON.stringify(o));
    const el = h(`<div class="ask"><h4>${esc(q.question || d.question || 'Question')}</h4>${d.context ? `<p class="note">${esc(d.context)}</p>` : ''}
      <div class="opts">${options.map((o, i) => `<button class="opt" data-i="${i}">${esc(o)}</button>`).join('')}</div>
      <div class="acts"><input type="text" placeholder="Or type your answer"><button class="btn primary">Send</button></div></div>`);
    const chosen = new Set();
    const send = async answer => {
      if (!answer) return;
      try {
        await api.post('/api/answer', { conversation_id: run.cid, call_id: d.id || d.qid, qid: d.id || d.qid, answer });
        el.replaceWith(h(`<div class="note">Answered: ${esc(answer)}</div>`));
      } catch (err) { toast(err.message); }
    };
    $$('.opt', el).forEach(b => (b.onclick = () => {
      const o = options[+b.dataset.i];
      if (!multi) return send(o);
      chosen.has(o) ? chosen.delete(o) : chosen.add(o);
      b.classList.toggle('on', chosen.has(o));
    }));
    const input = $('input', el);
    const submit = () => send([...chosen, input.value.trim()].filter(Boolean).join(', '));
    $('.btn.primary', el).onclick = submit;
    input.onkeydown = e => { if (e.key === 'Enter') submit(); };
    return el;
  }

  /* ---------- live run ---------- */
  const visible = run => state.cid === run.cid && thread().contains(run.container);

  function newRun(cid) {
    const container = h('<div></div>');
    const run = { cid, container, abort: new AbortController(), seq: 0, finished: false, stopped: false };
    run.turn = new Turn(container);
    run.working = h('<div class="working">Working</div>');
    container.appendChild(run.working);
    run.timer = setInterval(() => run.turn.tick(), 1000);
    return run;
  }

  async function refreshArtifacts(cid) {
    try {
      const d = await api.get('/api/conversations/' + encodeURIComponent(cid));
      if (state.cid === cid) { state.artifacts = d.artifacts || []; emit('artifacts'); }
    } catch { /* panel keeps the last list */ }
  }

  function handle(run, ev, d) {
    const t = run.turn;
    if (typeof d._seq === 'number') run.seq = Math.max(run.seq, d._seq);
    switch (ev) {
      case 'start': {
        const isNew = !run.cid;
        run.cid = d.conversation_id;
        if (isNew) {
          if (state.cid === null && thread().contains(run.container)) state.cid = run.cid;
          N.sidebar.tag(run.cid, run.project);
          emit('conversations-changed');
        }
        break;
      }
      case 'delta': t.delta(d.text || ''); break;
      case 'thinking': t.endText(); t.think(d.text || ''); break;
      case 'tool': {
        /* the Antigravity engine reports completion on the same event, with status and output */
        emit('task-tool', String(d.name || '') + ' ' + String(d.args?.ServerName || ''));
        t.endText(); t.tool(d.id, d.name, d.args, !d.status || d.status === 'running' ? 'running' : 'done', d.output, d.ok);
        /* the headless Antigravity agent cannot ask for approval, so it refuses: say so */
        if (d.ok === false && String(d.output).includes('headless mode') || String(d.output).includes('user denied permission')) {
          t.card(h('<div class="note">Command blocked: the Antigravity agent cannot ask for approval here. Switch permissions to Turbo to let it run commands.</div>'));
        }
        const plan = d.name === 'update_plan' && parseArgs(d.args).plan;
        if (plan && visible(run)) renderChecklist(planSteps(plan), 'Plan');
        break;
      }
      case 'tool_result': t.toolResult(d.id, d.ok, d.output); break;
      case 'focus': if (d.focus) { t.endText(); t.workBody(String(d.focus)); } break;
      case 'steps': if (visible(run)) renderChecklist(d.steps || [], d.title); break;
      case 'approval': t.card(approvalCard(run, d)); break;
      case 'question': t.card(questionCard(run, d)); break;
      case 'auto_approved': t.note(`Auto-approved ${d.name || 'action'}`); break;
      case 'auto_decided': t.note(`Auto-${d.allowed ? 'allowed' : 'rejected'} ${d.name || 'action'}`); break;
      case 'subagent':
        t.endText();
        if (d.status === 'running') t.tool('sa-' + d.id, 'spawn_subagent', { name: d.name || d.role, task: d.task }, 'running');
        else t.toolResult('sa-' + d.id, true, d.summary);
        break;
      case 'subagent_tool': t.note(`${d.name}${d.target ? ' · ' + d.target : ''}`); break;
      case 'swarm':
      case 'swarm_message': t.note(`${d.agent || 'Swarm'}: ${d.text || d.summary || d.title || ''}`); break;
      case 'browser': t.note(`${d.action || 'Browser'} ${d.url || d.title || ''}`); break;
      case 'model_fallback': toast(`Model unavailable — switching to ${d.model}`); break;
      case 'mode': toast(`${d.command}: ${d.label}`); break;
      case 'artifact': if (run.cid) refreshArtifacts(run.cid); break;
      case 'title': emit('conversations-changed'); break;
      case 'error': run.finished = true; t.card(errorBox(d.message || 'Something went wrong', run.retry)); break;
      case 'stopped': run.finished = true; run.stopped = true; break;
      case 'done': run.finished = true; run.seconds = Math.max(1, Math.round(d.elapsed || 0)); break;
    }
    if (visible(run)) follow();
  }

  function errorBox(message, retry) {
    const el = h(`<div class="error-box"><span>${esc(message)}</span>${retry ? '<button class="btn">Retry</button>' : ''}</div>`);
    if (retry) $('.btn', el).onclick = () => { el.remove(); retry(); };
    return el;
  }

  /* Read a server-sent event stream to its end. */
  async function pump(run, res) {
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      buf = (buf + dec.decode(value, { stream: true })).replace(/\r\n/g, '\n');
      let cut;
      while ((cut = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, cut);
        buf = buf.slice(cut + 2);
        let ev = 'message', data = '';
        for (const line of chunk.split('\n')) {
          if (line.startsWith('event:')) ev = line.slice(6).trim();
          else if (line.startsWith('data:')) data += line.slice(5).trim();
        }
        if (!data) continue;
        let parsed;
        try { parsed = JSON.parse(data); } catch { continue; }
        handle(run, ev, parsed);
      }
    }
  }

  const isStream = res => res.ok && (res.headers.get('content-type') || '').includes('event-stream') && res.body;

  /* If the connection drops, the agent keeps running; follow it from the last event seen. */
  async function followEvents(run) {
    for (let i = 1; i <= 4 && !run.finished && !run.stopped && run.cid; i++) {
      await new Promise(r => setTimeout(r, 700 * i));
      try {
        const res = await fetch(`/api/conversations/${encodeURIComponent(run.cid)}/events?after=${run.seq}`, { signal: run.abort.signal });
        if (!isStream(res)) return;
        await pump(run, res);
      } catch { if (run.abort.signal.aborted) return; }
    }
  }

  function endRun(run) {
    clearInterval(run.timer);
    run.working.remove();
    if (run.stopped) run.turn.card(h('<div class="note">Stopped</div>'));
    run.turn.finish(run.seconds, Date.now() / 1000);
    if (state.run === run) state.run = null;
    if (visible(run)) follow();
    emit('run-state'); emit('conversations-changed'); emit('run-ended', run.cid);
  }

  /* payload is the /api/chat body */
  async function send(payload, attachments) {
    if (state.run) return false;
    const run = newRun(state.cid);
    run.project = state.project;
    run.retry = () => send(payload, attachments);
    run.container.prepend(userBubble(payload.message, attachments));
    const box = thread();
    run.history = [...box.children];
    box.appendChild(run.container);
    state.run = run;
    setHome(false); follow(true); emit('run-state'); emit('task-start', payload.message);

    try {
        const res = await fetch('/api/chat', {
          method: 'POST', credentials: 'same-origin', signal: run.abort.signal,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (!isStream(res)) {
          const body = await res.json().catch(() => ({}));
          if (res.status === 401) emit('unauthorized');
          run.finished = true;
          run.turn.card(errorBox(body.error || `Chat request failed (HTTP ${res.status})`));
        } else {
          await pump(run, res);
        }
      } catch (e) {
        if (!run.abort.signal.aborted && !run.cid) { run.finished = true; run.turn.card(errorBox('Could not reach Nix Agent: ' + e.message)); }
      }
      if (!run.finished && !run.stopped) await followEvents(run);
      if (!run.finished && !run.stopped) run.turn.card(errorBox('The reply ended unexpectedly. Reopen the conversation to check on it.'));
    endRun(run);
    return true;
  }

  /* Opening a conversation that is still running on the server shows it live. */
  async function reattach(cid) {
    if (state.run) return;
    let res;
    const abort = new AbortController();
    try { res = await fetch(`/api/conversations/${encodeURIComponent(cid)}/events?after=0`, { signal: abort.signal }); }
    catch { return; }
    if (!isStream(res) || state.cid !== cid || state.run) { abort.abort(); return; }
    const run = newRun(cid);
    run.abort = abort;
    /* the replay starts from the first event of this run, so drop the stored partial reply */
    const box = thread();
    while (box.lastElementChild && !box.lastElementChild.classList.contains('user-bubble')) box.lastElementChild.remove();
    run.history = [...box.children];
    box.appendChild(run.container);
    state.run = run;
    emit('run-state'); follow(true);
    try { await pump(run, res); } catch { /* stopped or dropped */ }
    if (!run.finished && !run.stopped) await followEvents(run);
    endRun(run);
  }

  async function stop() {
    const run = state.run;
    if (!run) return;
    run.stopped = true;
    try { if (run.cid) await api.post('/api/stop', { conversation_id: run.cid }); }
    catch (e) { toast('Stop failed: ' + e.message); }
    run.abort.abort();
  }

  on('open-conversation', open);
  on('new-conversation', reset);

  N.chat = { open, reset, send, stop, fork, initScroll, follow };
})();
