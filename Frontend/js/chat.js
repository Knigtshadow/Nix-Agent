/* Conversation thread: history, live streaming, process steps, approvals and questions. */
(() => {
  const { $, $$, esc, h, api, state, toast, emit, on, codeBlock, Turn, toolName, parseArgs } = N;
  const thread = () => $('#thread');
  const scroller = () => $('#chatScroll');

  /* ---------- scrolling ---------- */
  let stick = true;
  const atBottom = () => { const s = scroller(); return s.scrollHeight - s.scrollTop - s.clientHeight < 60; };
  function follow(force) {
    if (force) stick = true;
    if (stick) scroller().scrollTop = scroller().scrollHeight;
  }
  function paintRail() {
    const rail = $('#rail');
    const bubbles = $$('.user-bubble', thread());
    rail.replaceChildren(...(bubbles.length < 2 ? [] : bubbles.slice(-12).map(b => {
      const dot = h(`<button title="${esc(b.textContent.slice(0, 80))}" aria-label="Go to message"></button>`);
      dot.onclick = () => { stick = false; b.parentElement === thread() || !b.parentElement ? b.scrollIntoView({ block: 'start' }) : b.parentElement.scrollIntoView({ block: 'start' }); };
      return dot;
    })));
  }
  function initScroll() {
    new MutationObserver(paintRail).observe(thread(), { childList: true, subtree: false });
    scroller().addEventListener('scroll', () => { stick = atBottom(); $('#toBottom').hidden = stick || state.route !== 'chat'; }, { passive: true });
    $('#toBottom').onclick = () => follow(true);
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
    const el = h(`<div class="user-bubble"><div class="say" dir="${N.dirOf(text)}">${esc(text)}</div></div>`);
    /* a long message shows its first lines; a click opens it */
    const say = $('.say', el);
    N.mentions.decorate(say);
    requestAnimationFrame(() => el.classList.toggle('long', say.scrollHeight > say.clientHeight + 4));
    say.onclick = () => { if (el.classList.contains('long') && !String(getSelection())) el.classList.toggle('open'); };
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
    let turn = null, asked = 0, latest = 0;
    const endTurn = last => { if (turn) { turn.finish(asked && latest > asked ? Math.max(1, Math.round(latest - asked)) : null, last ? updated : latest); turn = null; } };
    for (const m of messages) {
      if (m.role === 'user') {
        endTurn();
        asked = m.created || 0;
        const bubble = userBubble(m.content || '');
        bubble.classList.add('past');
        box.appendChild(bubble);
      } else if (m.role === 'assistant') {
        turn = turn || new Turn(box, true);
        latest = m.created || 0;
        if (m.content) { turn.delta(m.content); turn.flush(); turn.endText(); }
        (m.tool_calls || []).forEach(c => {
          const fn = c.function || c;
          turn.tool(c.id, fn.name || 'tool', fn.arguments || fn.args, 'done', undefined, undefined, c.parent);
          if (toolName(fn.name) === 'think_plan') turn.plan(thinkPlan(fn.arguments || fn.args), 'Plan');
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

  let openSeq = 0, failed = null;
  async function open(cid) {
    const seq = ++openSeq;
    failed = null;
    state.cid = cid;
    emit('chat-switched');
    emit('route', 'chat');
    if (state.run && state.run.cid === cid) {
      thread().replaceChildren(...state.run.history, state.run.container);
      setHome(false); follow(true); N.sidebar.render(); emit('crumbs'); emit('run-state');
      return;
    }
    N.sidebar.render(); emit('crumbs'); emit('run-state');
    /* never leave the last chat's messages under this chat's name */
    const slow = setTimeout(() => { if (seq === openSeq) { thread().replaceChildren(h('<div class="working">Opening conversation</div>')); renderChecklist([]); setHome(false); } }, 180);
    try {
      const d = await api.get('/api/conversations/' + encodeURIComponent(cid)).finally(() => clearTimeout(slow));
      if (seq !== openSeq) return;
      state.artifacts = d.artifacts || [];
      renderHistory(d.messages || [], d.conversation && d.conversation.updated);
      renderChecklist([]);
      setHome(false); follow(true); emit('artifacts');
      const last = (d.messages || []).at(-1);
      const ask = N.asks.all()[cid];
      if (ask) {
        /* a later message from the user means the question was answered or dropped */
        if ((d.messages || []).some(m => m.role === 'user' && m.created > ask.at)) { N.asks.clear(cid); N.sidebar.render(); }
        else { const back = { cid }; [].concat(ask.d).forEach(d => thread().appendChild(questionCard(back, d))); }
      }
      /* a stored final answer means the run is over; replaying it would repeat old cards */
      if (last && !(last.role === 'assistant' && last.content && !last.tool_calls)) reattach(cid);
    } catch (e) {
      if (seq !== openSeq) return;
      failed = cid;
      state.artifacts = []; renderChecklist([]); emit('artifacts');
      thread().replaceChildren(errorBox('Could not open this conversation: ' + e.message, () => open(cid)));
      setHome(false);
    }
  }
  on('link-back', () => { if (failed && failed === state.cid) open(failed); });

  function reset() {
    openSeq++; failed = null;
    state.cid = null; state.artifacts = [];
    emit('chat-switched');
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
    const ask = N.request(d.name, a);
    const worker = /^Worker ([^:]{1,60}):/.exec(d.summary || '');
    const el = h(`<div class="ask">${worker ? `<p class="note">Swarm worker <b>${esc(worker[1])}</b> asks</p>` : ''}<h4>${esc(ask.title)}${a.BypassSandbox ? ' outside the sandbox' : ''}?</h4>${ask.html}
      ${a.ServerName === 'after-effects-bridge' ? '<p class="note">Accepting also allows the other ordinary After Effects steps in this chat. Deleting, new or opened projects and scripts still ask.</p>' : ''}
      <div class="acts"><button class="btn" data-v="0">Reject</button><button class="btn primary" data-v="1">Accept</button></div></div>`);
    el.addEventListener('click', async e => {
      const b = e.target.closest('[data-v]');
      if (!b) return;
      $$('[data-v]', el).forEach(x => (x.disabled = true));
      const ok = b.dataset.v === '1';
      try {
        await api.post('/api/approve', { conversation_id: run.cid, call_id: d.id, approve: ok });
        el.replaceWith(h(`<div class="note">${ok ? 'Accepted' : 'Rejected'}: ${esc(ask.title)}</div>`));
      } catch (err) { toast(err.message); $$('[data-v]', el).forEach(x => (x.disabled = false)); }
    });
    return el;
  }

  function questionCard(run, d) {
    const q = (Array.isArray(d.questions) && d.questions[0]) || d;
    const multi = !!(q.is_multi_select || d.is_multi_select);
    const options = (q.options || d.options || []).map(o => typeof o === 'string' ? o : o.label || o.text || JSON.stringify(o));
    const el = h(`<div class="ask"><h4 dir="auto">${esc(q.question || d.question || 'Question')}</h4>${d.context ? `<p class="note" dir="auto">${esc(d.context)}</p>` : ''}
      <div class="opts">${options.map((o, i) => `<button class="opt" dir="auto" data-i="${i}">${esc(o)}</button>`).join('')}</div>
      <div class="acts"><input type="text" dir="auto" placeholder="Or type your answer" aria-label="Your answer"><button class="btn primary">Send</button></div></div>`);
    const chosen = new Set();
    if (d.followup) el.dataset.followup = '1';
    const send = async answer => {
      if (!answer) return;
      /* the run that asked is already over: the answer goes as the next message */
      if (d.followup) {
        if (state.run) return toast('Wait for the current task to finish');
        const near = el.parentElement;
        el.replaceWith(h(`<div class="note">Answered: ${esc(answer)}</div>`));
        /* several questions at once: the answers go together, or the work would start with one still open */
        const said = (run.answers = run.answers || []);
        said.push(`My answer to "${q.question}": ${answer}`);
        if (near && $('[data-followup]', run.container && run.container.contains(near) ? run.container : near)) return;
        const message = said.splice(0).join('\n');
        const turbo = state.permMode === 'turbo' || state.permMode === 'auto';
        return N.chat.send({
          conversation_id: state.cid, message,
          model: state.model, engine: state.engine, effort: state.effort, profile: 'pro',
          preset: turbo ? 'turbo' : 'review', perm_mode: state.permMode, auto_approve: turbo, project: N.sidebar.active(), orchestra: N.picker.orchestra()
        });
      }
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
    run.timer = setInterval(() => run.turn.tick(), 1000);
    return run;
  }

  /* think_plan(goal, steps, done, status): `done` is how many steps are finished */
  function thinkPlan(args) {
    const a = parseArgs(args);
    const steps = Array.isArray(a.steps) ? a.steps : [];
    const done = a.status === 'completed' ? steps.length : Number(a.done) || 0;
    return steps.map((title, i) => ({ title: String(title), status: i < done ? 'done' : i === done ? 'in_progress' : 'pending' }));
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
    emit('run-activity', { run, ev, d });
    switch (ev) {
      case 'start': {
        const isNew = !run.cid;
        run.cid = d.conversation_id;
        run.readOnly = d.permission_mode === 'plan';
        if (isNew) {
          const here = state.cid === null && thread().contains(run.container);
          if (here) state.cid = run.cid;
          emit('chat-created', { cid: run.cid, here });
          N.sidebar.tag(run.cid, run.project);
          emit('conversations-changed');
        }
        break;
      }
      case 'delta': t.delta(d.text || ''); break;
      case 'replace': t.replace(d.text || ''); break;
      case 'status': t.status = d.text || ''; t.pulse(); break;
      case 'task_kind': run.kind = d; emit('run-state'); break;
      case 'thinking': if (d.text) t.endText(); t.think(d.text || ''); break;
      case 'tool': {
        /* the Antigravity engine reports completion on the same event, with status and output */
        emit('task-tool', String(d.name || '') + ' ' + String(d.args?.ServerName || ''));
        t.endText(); t.tool(d.id, d.name, d.args, !d.status || d.status === 'running' ? 'running' : 'done', d.output, d.ok, d.parent);
        /* the headless Antigravity agent cannot ask for approval, so it refuses: say so */
        if (d.ok === false && String(d.output).includes('headless mode') || String(d.output).includes('user denied permission')) {
          t.card(h('<div class="note">Command blocked: ' + (run.readOnly ? 'plan mode is read-only.' : 'the headless engine cannot ask for approval here. Switch permissions in Security Center or Permissions to run commands.') + '</div>'));
        }
        const plan = d.name === 'update_plan' && parseArgs(d.args).plan;
        if (plan) t.plan(planSteps(plan), 'Plan');
        if (toolName(d.name) === 'think_plan') t.plan(thinkPlan(d.args), 'Plan');
        break;
      }
      case 'tool_result': t.toolResult(d.id, d.ok, d.output); break;
      case 'focus': if (d.focus) { t.label = String(d.focus); t.tick(); } break;
      case 'steps': t.plan(d.steps || [], d.title); break;
      case 'approval': t.card(approvalCard(run, d)); break;
      case 'question': if (d.followup && run.cid) { N.asks.set(run.cid, run.asked = [...(run.asked || []), d]); N.sidebar.render(); } t.card(questionCard(run, d)); break;
      case 'auto_approved': t.note(`Auto-approved ${d.name || 'action'}`); break;
      case 'auto_decided': t.note(`Auto-${d.allowed ? 'allowed' : 'rejected'} ${d.name || 'action'}`); break;
      case 'subagent':
        t.endText();
        t.agent('sa-' + d.id, { name: d.name || d.role, task: d.task }, d.status === 'running' ? 'running' : 'done', d.summary, d.status !== 'error');
        break;
      case 'subagent_tool': t.note(`${d.name}${d.target ? ' · ' + d.target : ''}`); break;
      case 'swarm':
      case 'swarm_message': t.note(`${d.agent || 'Swarm'}: ${d.text || d.summary || d.title || ''}`); break;
      case 'browser': t.note(`${d.action || 'Browser'} ${d.url || d.title || ''}`); break;
      case 'router': t.card(h('<div class="note">' + esc(d.text || '') + '</div>')); break;
      case 'model_fallback': toast(`Model unavailable — switching to ${d.model}`); break;
      case 'mode': toast(`${d.command}: ${d.label}`); break;
      case 'artifact': t.artifacts.push(d); if (run.cid) refreshArtifacts(run.cid); break;
      case 'title': emit('conversations-changed'); break;
      case 'error': run.finished = true; t.card(errorBox(d.message || 'Something went wrong', run.retry)); break;
      case 'stopped': run.finished = true; run.stopped = true; break;
      case 'done': run.finished = true; run.seconds = Math.max(1, Math.round(d.elapsed || 0)); break;
    }
    if (visible(run)) follow();
  }

  function errorBox(message, retry) {
    const el = h(`<div class="error-box" role="alert"><span>${esc(message)}</span>${retry ? '<button class="btn">Retry</button>' : ''}</div>`);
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
        const res = await fetch(`/api/conversations/${encodeURIComponent(run.cid)}/events?after=${run.seq}`, { credentials: 'same-origin', signal: run.abort.signal });
        if (!isStream(res)) return;
        await pump(run, res);
      } catch { if (run.abort.signal.aborted) return; }
    }
  }

  function endRun(run) {
    clearInterval(run.timer);
    if (run.stopped) run.turn.card(h('<div class="note">Stopped</div>'));
    run.turn.finish(run.seconds, Date.now() / 1000);
    if (state.run === run) state.run = null;
    if (visible(run)) follow();
    emit('run-state'); emit('conversations-changed'); emit('run-ended', run.cid);
  }

  /* payload is the /api/chat body */
  async function send(payload, attachments) {
    if (state.run) return false;
    if (payload.conversation_id) N.asks.clear(payload.conversation_id);
    const run = newRun(state.cid);
    run.project = state.project;
    /* the same message again in the same chat: already on the page, and "retry" says it is already stored */
    run.retry = () => send({ ...payload, conversation_id: run.cid || payload.conversation_id, retry: true }, attachments);
    if (!payload.retry) run.container.prepend(userBubble(payload.message, attachments));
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
        if (!run.abort.signal.aborted && !run.cid) { run.finished = true; emit('link-lost'); run.turn.card(errorBox('Could not reach Orion: ' + e.message, run.retry)); }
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
    try { res = await fetch(`/api/conversations/${encodeURIComponent(cid)}/events?after=0`, { credentials: 'same-origin', signal: abort.signal }); }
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
