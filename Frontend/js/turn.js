/* One agent reply: thoughts, groups of steps, the task list, subagents, prose, and the cards that close it. */
(() => {
  const { $, $$, esc, h, api, md, emit } = N;

  /* ---------- tool descriptions ---------- */
  const VERBS = {
    read_file: ['Reading', 'Read'], view_file: ['Reading', 'Read'], Read: ['Reading', 'Read'],
    list_dir: ['Listing', 'Listed'], glob_files: ['Finding', 'Found'], search: ['Searching for', 'Searched for'], grep_search: ['Searching for', 'Searched for'],
    edit_file: ['Editing', 'Edited'], write_file: ['Creating', 'Created'], replace_file_content: ['Editing', 'Edited'], write_to_file: ['Creating', 'Created'],
    run_command: ['Running', 'Ran'], Bash: ['Running', 'Ran'], web_search: ['Searching the web for', 'Searched the web for'], fetch_url: ['Reading', 'Read'],
    delete_path: ['Deleting', 'Deleted'], move_path: ['Moving', 'Moved'], copy_path: ['Copying', 'Copied'], make_dir: ['Creating folder', 'Created folder'],
    remember: ['Saving memory', 'Saved memory'], recall: ['Recalling', 'Recalled'], update_plan: ['Updating plan', 'Updated plan'], check_syntax: ['Checking', 'Checked'],
    find_skill: ['Looking for a skill:', 'Looked for a skill:'], use_skill: ['Loading skill', 'Loaded skill'], memory_context: ['Recalling', 'Recalled'], memory_recall: ['Recalling', 'Recalled'],
    memory_store: ['Saving memory', 'Saved memory'], reflect_trace: ['Saving a lesson', 'Saved a lesson'], brain_search: ['Checking notes on', 'Checked notes on'], brain_learn: ['Saving a lesson', 'Saved a lesson'],
    verify_change: ['Checking', 'Checked'], manage_task: ['Checking background task', 'Checked background task'],
    ToolSearch: ['Loading tools', 'Loaded tools'], Skill: ['Loading skill', 'Loaded skill'], write_artifact: ['Creating', 'Created'],
    swarm_start: ['Starting swarm', 'Started swarm'], swarm_board: ['Waiting for the swarm', 'Read the swarm reports'],
    ask_antigravity: ['Asking Antigravity', 'Asked Antigravity'], ask_gemini: ['Asking Gemini', 'Asked Gemini'],
    blender_film: ['Rendering in Blender', 'Rendered in Blender'], blender_script: ['Running in Blender', 'Ran in Blender']
  };
  /* MCP tools arrive as mcp__server__tool */
  const toolName = n => String(n || 'tool').replace(/^mcp__.+?__/, '');
  const EXPLORE = new Set(['read_file', 'view_file', 'Read', 'list_dir', 'glob_files', 'search', 'grep_search', 'web_search', 'fetch_url', 'recall']);
  const EDITS = new Set(['edit_file', 'write_file', 'replace_file_content', 'write_to_file']);
  const RUNS = new Set(['run_command', 'Bash']);
  const READS = new Set(['read_file', 'view_file', 'Read']);
  const AGENTS = new Set(['Agent', 'Task', 'spawn_subagent']);
  const SILENT = new Set(['think_plan', 'update_plan']); /* the task list is their display */

  function parseArgs(a) {
    if (typeof a !== 'string') return a || {};
    try { return JSON.parse(a) || {}; } catch { return { input: a }; }
  }
  const pick = (a, ...keys) => { for (const k of keys) if (typeof a[k] === 'string' && a[k]) return a[k]; return ''; };
  const filePath = a => pick(a, 'path', 'file_path', 'Path', 'TargetFile', 'AbsolutePath', 'filename');
  const lineCount = s => (s ? String(s).replace(/\n$/, '').split('\n').length : 0);
  const base = p => String(p).split(/[\\/]/).filter(Boolean).pop() || String(p);
  const words = n => n.replace(/[_-]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2');
  const upper = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const fmtSecs = s => s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
  const roughly = s => s < 60 ? `${s}s` : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.floor(s / 3600)}h ${Math.round(s % 3600 / 60)}m`;

  const SEARCHES = new Set(['search', 'grep_search', 'glob_files']);
  /* a command without a label reads better without the "cd folder &&" in front */
  const plain = cmd => cmd.replace(/^\s*cd\s+(?:\/d\s+)?(?:"[^"]*"|\S+)\s*&&\s*/i, '');
  const target = (name, a) => RUNS.has(name) ? pick(a, 'label') || plain(pick(a, 'command', 'CommandLine'))
    : SEARCHES.has(name) ? pick(a, 'pattern', 'query') + (filePath(a) ? ' in ' + base(filePath(a)) : '')
    : filePath(a) || pick(a, 'pattern', 'query', 'url', 'command', 'key', 'source', 'name', 'title', 'skill', 'task', 'prompt');
  const verbOf = (name, running) => VERBS[name] ? VERBS[name][running ? 0 : 1] : `${running ? 'Using' : 'Used'} ${words(name)}`;

  /* lines added and removed: the tool's own count when it reports one */
  function lineDelta(name, a, output) {
    const said = /\(\+(\d+)\/-(\d+) lines\)/.exec(output || '');
    if (said) return [+said[1], +said[2]];
    return [lineCount(pick(a, 'new_text', 'content', 'Content', 'ReplacementContent', 'Replacement')), lineCount(pick(a, 'old_text', 'TargetContent', 'Target'))];
  }
  const deltaHtml = ([add, del]) => `<span class="add">+${add}</span><span class="del">-${del}</span>`;
  const exitCode = output => +(/^(?:exit|Command exited with code) (-?\d+)/.exec(output || '') || [])[1] || 0;
  /* a markdown file that is itself a deliverable, not project documentation */
  const isDocument = path => /\.md$/i.test(path) && /plan|report|walkthrough|design|spec|research|summary/i.test(base(path));
  const heading = text => (/^#\s+(.+)$/m.exec(text || '') || [])[1]?.trim() || '';

  /* what a row shows when it opens: the result in plain form, never the raw call */
  const fence = text => String(text).replace(/^\[UNTRUSTED WEB CONTENT[^\]]*\]\s*/, '');
  /* a subagent's report without the notes the engine wraps around it */
  const report = text => String(text).replace(/^[\s\S]*?\[Subagent hand-back\][\s\S]*?The report follows:\r?\n/, '').replace(/\n?agentId: \S+ \(use SendMessage[\s\S]*$/, '').replace(/^ {2}/gm, '');
  const label = k => upper(words(k));
  const plainRows = o => `<dl class="facts">${Object.entries(o).filter(([, v]) => v !== '' && v !== null && v !== undefined && !(typeof v === 'object' && !Object.keys(v).length)).map(([k, v]) =>
    `<dt>${esc(label(k))}</dt><dd>${typeof v === 'object' ? (Array.isArray(v) && v.every(x => typeof x !== 'object') ? esc(v.join(', ')) : plainRows(v)) : esc(typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v))}</dd>`).join('')}</dl>`;
  function detail(name, a, output, ok) {
    const out = String(output || '').trim();
    if (RUNS.has(name)) {
      const said = out.replace(/^exit -?\d+\s*/, '').replace(/^Command exited with code -?\d+\.?\s*(Command output:\s*)?/, '');
      return `<div class="code termbox"><div class="code-head"><span>${esc(pick(a, 'cwd') ? base(pick(a, 'cwd')) : 'Terminal')}</span><button class="ibtn" data-copy-code title="Copy" aria-label="Copy command">${N.icon('copy')}</button></div><pre><code>${esc(pick(a, 'command', 'CommandLine'))}</code></pre>${
        said ? `<pre class="said">${esc(said.slice(0, 20000))}</pre>` : output === undefined ? '' : '<div class="none">No output</div>'}</div>`;
    }
    if (ok === false) return `<div class="note">${esc(out || 'It did not say why.')}</div>`;
    if (name === 'list_dir' || SEARCHES.has(name)) {
      if (/^\(empty\)$/.test(out)) return '<div class="note">Empty folder</div>';
      const dir = name === 'list_dir' ? filePath(a) : '';
      const rows = out.split('\n').filter(Boolean).slice(0, 200).map(l => {
        const hit = /^((?:[A-Za-z]:)?[^:\n]+):(\d+):\s?(.*)$/.exec(l), item = /^(file|dir)\s+(.+)$/.exec(l);
        if (hit) return `<a class="hit" data-open-file="${esc(hit[1])}">${N.fileIcon(hit[1])}<b>${esc(base(hit[1]))}</b><small>${esc(hit[2])}</small><code>${esc(hit[3].trim().slice(0, 200))}</code></a>`;
        if (item && item[1] === 'dir') return `<span class="hit">${N.icon('folder')}<b>${esc(item[2])}</b></span>`;
        const file = item ? item[2] : /\.\w+$/.test(l) && !/\s{2}/.test(l) ? l : '';
        return file ? `<a class="hit" data-open-file="${esc(dir && dir !== '.' && !/[\\/]/.test(file) ? dir.replace(/[\\/]$/, '') + '/' + file : file)}">${N.fileIcon(file)}<b>${esc(file)}</b></a>` : `<span class="hit">${esc(l)}</span>`;
      }).join('');
      return `<div class="hits">${rows || '<span class="hit">Nothing found</span>'}</div>`;
    }
    let data = null;
    try { data = JSON.parse(out); } catch { /* plain text */ }
    if (name === 'swarm_board' && data) {
      const list = (data.reports || data.messages || []).filter(m => (m.from || m.agent) !== 'coordinator');
      const wait = (data.still_working || []).map(n => `<div class="note">${esc(label(n))} is still working</div>`).join('');
      return `<div class="prose reports">${list.map(m => `<h4>${N.icon('spark')}${esc(label(m.from || m.agent))}</h4>${md(String(m.text).replace(/^@coordinator\s*\[\w+\]\s*(\[[^\]]*\]\s*)?/, '') || 'No answer')}`).join('')}${wait || (list.length ? '' : '<div class="note">No reports yet</div>')}</div>`;
    }
    if (name === 'swarm_start' && Array.isArray(a.workers)) return `<div class="prose reports">${a.workers.map(w => `<h4>${N.icon('spark')}${esc(label(w.name || 'Worker'))}</h4><p>${esc(String(w.brief || '').slice(0, 400))}${String(w.brief || '').length > 400 ? '…' : ''}</p>`).join('')}</div>`;
    if (data && typeof data === 'object') { const { ok: _, ...rest } = data; return Object.keys(rest).length ? plainRows(rest) : '<div class="note">Done</div>'; }
    if (out) return `<div class="prose found">${md(fence(out).slice(0, 6000))}</div>`;
    const ask = plainRows(a);
    return ask.includes('<dt>') ? ask : '<div class="note">Nothing to show</div>';
  }

  function stepEl(rawName, args, status, output, ok) {
    const name = toolName(rawName), a = parseArgs(args), running = status === 'running';
    const file = SEARCHES.has(name) ? '' : filePath(a), what = target(name, a), writes = EDITS.has(name);
    const doc = writes && isDocument(file) ? heading(pick(a, 'content', 'Content')) : '';
    const range = a.start ? `<span class="range">#L${esc(a.start)}${a.end ? '-' + esc(a.end) : ''}</span>` : '';
    const folder = name === 'list_dir' || name === 'make_dir';
    const what_ = file && !folder
      ? `${N.fileIcon(file)}<a class="target file" data-open-file="${esc(file)}" title="${esc(file)}">${esc(doc || base(file))}</a>${range}`
      : `<span class="target" title="${esc(what)}">${esc(folder ? (/^\.?[\\/]*$/.test(what) ? N.sidebar.active() || 'the workspace' : base(what)) : what.split('\n')[0])}</span>`;
    const code = RUNS.has(name) && !running ? exitCode(output) : 0;
    const bad = ok === false && !code && !running;
    /* a file row is the file: it opens in the side panel. Everything else opens in place. */
    const opens = !!file && !folder && !bad && (writes || READS.has(name));
    const el = h(`<details class="step${opens ? ' opens' : ''}${running ? ' running' : ''}${bad ? ' failed' : ''}${writes ? ' writes' : ''}"><summary><span class="say"><span class="verb">${esc(/replacing the file/.test(output || '') ? 'Edited' : verbOf(name, running))}</span>${what_}</span>${
      writes && !running && !bad ? deltaHtml(lineDelta(name, a, output)) : ''}${code ? `<span class="exit">· Exited with code ${code | 0}</span>` : ''}${bad ? '<span class="exit">· Failed</span>' : ''}${opens ? '' : '<i data-icon="chevRight"></i>'}</summary><div class="step-detail"></div></details>`);
    if (opens) $('summary', el).onclick = e => {
      e.preventDefault(); e.stopPropagation();
      if (!running) emit('open-file', { path: file, mark: writes ? pick(a, 'new_text', 'ReplacementContent', 'Replacement') : '' });
    };
    el.stepData = { name: rawName, args: a, output, ok, running };
    el.addEventListener('toggle', () => {
      const d = $('.step-detail', el);
      if (!el.open || d.firstChild) return;
      d.innerHTML = detail(name, a, output, ok);
    });
    return el;
  }

  /* what a running step reads as in the heading of its group */
  function activity(el) {
    const { name: raw, args: a } = el.stepData, name = toolName(raw), what = target(name, a);
    const short = RUNS.has(name) ? what.split('\n')[0] : filePath(a) && !SEARCHES.has(name) ? base(what) : what.split('\n')[0];
    return `${verbOf(name, true)} ${short}`.trim();
  }

  class Turn {
    constructor(parent, historic) {
      this.historic = historic;
      this.el = h(`<div class="turn${historic ? ' past' : ''}"></div>`);
      parent.appendChild(this.el);
      this.work = null; this.text = null; this.raw = ''; this.thought = null; this.label = '';
      this.steps = new Map(); this.agents = new Map(); this.artifacts = []; this.planSteps = [];
      this.seen = Date.now();
      if (!historic) { this.live = h('<div class="working">Working</div>'); this.pulse(); }
    }

    /* ---------- the live line: the last thing in the reply while nothing else moves ---------- */
    pulse() {
      if (!this.live) return;
      const step = $('.step.running,.sub.running', this.el);
      const waiting = $('.sub.running', this.el);
      const typing = this.text && Date.now() - this.seen < 1500;
      this.live.hidden = !!typing || (!!step && !waiting);
      this.live.textContent = waiting ? 'Waiting for subagent' : this.stalled() ? 'Waiting for the model' : this.label || this.status || 'Working';
      const home = this.work && !waiting ? $('.work-body', this.work) : this.el;
      if (this.live.parentNode !== home || home.lastElementChild !== this.live) { home.appendChild(this.live); this.scrollWork(); }
    }
    /* nothing has arrived for a while and no step is running: the model itself is slow or busy */
    stalled() { return Date.now() - Math.max(this.seen, this.beat || 0) > 25000 && !$('.step.running,.sub.running', this.el); }
    add(node) { this.el.appendChild(node); this.pulse(); return node; }

    tick() {
      if (this.thought) $('.verb', this.thought.closest('.step')).textContent = `Thinking for ${fmtSecs(Math.max(1, Math.round((Date.now() - this.thought.t0) / 1000)))}`;
      if (this.work) {
        const step = $$('.step.running:not(.think)', this.work).pop();
        if (step) { this.work.label = activity(step); this.work.last = Date.now(); }
        else if (Date.now() - (this.work.last || this.work.t0) > 1500) this.work.label = this.stalled() ? 'Waiting for the model' : 'Working';
        $('.lbl', this.work).textContent = this.label || this.work.label;
        const secs = Math.round((Date.now() - this.work.t0) / 1000);
        $('.secs', this.work).textContent = secs ? fmtSecs(secs) : '';
      }
      this.pulse();
    }

    /* ---------- groups of steps ---------- */
    workBody(label) {
      if (!this.work) {
        this.endThought();
        this.text = null;
        this.work = h('<details class="work active" open><summary><span class="lbl"></span><span class="secs"></span><i data-icon="chevRight"></i></summary><div class="work-body"></div></details>');
        this.work.t0 = Date.now();
        this.work.label = label || 'Working';
        this.el.appendChild(this.work);
        this.placePlan();
        const body = $('.work-body', this.work);
        body.addEventListener('scroll', () => body.classList.toggle('scrolled', body.scrollTop > 4));
      }
      if (label) this.work.label = label;
      return $('.work-body', this.work);
    }
    scrollWork() {
      if (!this.work) return;
      const b = $('.work-body', this.work);
      b.scrollTop = b.scrollHeight;
    }
    /* a finished group folds into one line that says what kind of work it held */
    closeWork() {
      const w = this.work;
      if (!w) return;
      this.endThought();
      this.work = null;
      this.pulse();
      const names = $$('.step:not(.think)', w).map(el => toolName(el.stepData?.name || ''));
      const n = set => names.filter(x => set.has(x)).length;
      const runs = n(RUNS), edits = n(EDITS), other = names.length - runs - edits - n(EXPLORE);
      const did = [n(EXPLORE) && 'explored', edits && `edited file${edits > 1 ? 's' : ''}`, runs && `ran command${runs > 1 ? 's' : ''}`,
        other && (other > 1 ? `used ${other} tools` : verbOf(names.find(x => !EXPLORE.has(x) && !EDITS.has(x) && !RUNS.has(x)), false).replace(/( on| for a skill)?:?$/, '').toLowerCase())].filter(Boolean).join(', ');
      if (!did && !$('.work-body', w).firstElementChild) return w.remove();
      $('.lbl', w).textContent = upper(did) || 'Worked';
      $('.secs', w).textContent = '';
      w.classList.remove('active','typing');
      w.open = false;
    }

    /* ---------- thoughts ---------- */
    think(chunk) {
      if (!chunk) return;
      this.beat = Date.now();
      if (!this.thought) {
        const el = h(`<details class="step think running"${this.historic ? '' : ' open'}><summary><span class="verb">Thinking</span><i data-icon="chevRight"></i></summary><div class="thought" dir="auto"></div></details>`);
        (this.work ? $('.work-body', this.work) : this.el).appendChild(el);
        this.thought = $('.thought', el);
        this.thought.t0 = Date.now();
      }
      /* new words fade in as they arrive */
      const s = document.createElement('span');
      s.textContent = chunk;
      this.thought.appendChild(s);
      this.thought.scrollTop = this.thought.scrollHeight;
      this.scrollWork();
      this.pulse();
    }
    endThought() {
      const t = this.thought;
      if (!t) return;
      const el = t.closest('.step');
      this.thought = null;
      el.classList.remove('running');
      $('.verb', el).textContent = this.historic ? 'Thought' : `Thought for ${fmtSecs(Math.max(1, Math.round((Date.now() - t.t0) / 1000)))}`;
      el.open = false;
    }

    /* ---------- task list: one card, always just above the work in progress ---------- */
    plan(steps, title) {
      if (!steps.length) return;
      this.planSteps = steps;
      const was = this.planEl ? $$('li', this.planEl).map(li => li.className) : [];
      const cls = s => s.status === 'done' ? 'done' : s.status === 'in_progress' ? 'active' : '';
      const card = h(`<div class="taskcard" aria-label="${esc(title || 'Plan')}"><ol>${steps.map((s, i) =>
        `<li class="${cls(s)}${was.length && cls(s) === 'done' && was[i] !== 'done' ? ' just' : ''}"><span class="mark" aria-hidden="true"></span><span>${esc(s.title || s.text || s)}</span></li>`).join('')}</ol></div>`);
      const active = steps.find(s => s.status === 'in_progress');
      const task = active ? String(active.title || active.text || '') : '';
      this.endText();
      if (task !== this.task) { this.closeWork(); this.task = task; this.label = ''; }
      if (this.planEl) this.planEl.remove();
      this.planEl = card;
      this.placePlan();
      this.pulse();
    }
    placePlan() {
      if (!this.planEl) return;
      if (this.work) { if (this.work.previousElementSibling !== this.planEl) this.work.before(this.planEl); }
      else this.el.appendChild(this.planEl);
    }

    /* ---------- steps ---------- */
    tool(id, rawName, args, status, output, ok, parent) {
      this.beat = Date.now();
      const name = toolName(rawName);
      if (AGENTS.has(name)) return this.agent(id, parseArgs(args), status, output, ok);
      /* a subagent's own steps stay inside its row */
      if (parent && !SILENT.has(name) && !this.steps.has(id)) {
        if (!this.agents.has(parent)) this.agent(parent, {}, 'running');
        const el = stepEl(rawName, args, status, output, ok);
        $('.sub-steps', this.agents.get(parent).el).appendChild(el);
        this.steps.set(id, el);
        return this.pulse();
      }
      this.endThought();
      if (SILENT.has(name)) return;
      /* a call is announced first without arguments, then again with them: one row per id */
      const old = this.steps.get(id);
      if (old) {
        const a = parseArgs(args);
        return this.swap(id, stepEl(rawName, Object.keys(a).length ? a : old.stepData.args, status, output, ok));
      }
      const body = this.workBody(EXPLORE.has(name) ? 'Exploring' : EDITS.has(name) ? 'Editing' : RUNS.has(name) ? 'Running command' : 'Working');
      const el = stepEl(rawName, args, status, output, ok);
      body.appendChild(el);
      this.steps.set(id, el);
      this.tick();
      this.scrollWork();
    }
    swap(id, el) {
      const old = this.steps.get(id);
      el.open = old.open;
      el.classList.add('same');
      old.replaceWith(el);
      this.steps.set(id, el);
      this.tick();
    }
    toolResult(id, ok, output) {
      this.beat = Date.now();
      if (this.agents.has(id)) return this.agent(id, {}, 'done', output, ok);
      const old = this.steps.get(id);
      if (old) this.swap(id, stepEl(old.stepData.name, old.stepData.args, 'done', output, ok));
    }
    note(text) { const body = this.workBody(); this.endThought(); body.appendChild(h(`<div class="note">${esc(text)}</div>`)); this.scrollWork(); this.pulse(); }

    /* ---------- subagents: "Started …", then a message from each when it reports back ---------- */
    agent(id, a, status, output, ok) {
      let one = this.agents.get(id);
      if (!one) {
        this.endText(); this.endThought(); this.closeWork();
        const last = [...this.el.children].filter(x => x !== this.live).pop();
        const row = last && last.matches('.agents:not(.said)') ? last
          : this.el.appendChild(h('<details class="step agents"><summary><span class="say"></span><i data-icon="chevRight"></i></summary><div class="step-detail"></div></details>'));
        one = { row, el: h('<div class="sub running"><div class="sub-head"></div><div class="sub-steps"></div></div>'), name: '' };
        $('.step-detail', row).appendChild(one.el);
        this.agents.set(id, one);
      }
      const name = pick(a, 'name', 'description', 'role', 'subagent_type');
      if (name) { one.name = upper(words(name)); one.task = pick(a, 'prompt', 'task', 'description'); }
      const label = one.name || 'Subagent', running = status === 'running';
      one.el.className = `sub${running ? ' running' : ''}`;
      $('.sub-head', one.el).innerHTML = `${N.icon('spark')}<div><b>${esc(label)}</b><small>${running ? 'Working' : ok === false ? 'Failed' : 'Finished'}</small><p>${esc(one.task || '')}</p></div>`;
      const all = $$('.sub', one.row);
      $('.say', one.row).innerHTML = all.length > 1 ? `Started ${all.length} subagents` : `Started ${N.icon('spark')}<span class="target">${esc(label)}</span>`;
      if (!running && output && !one.said) {
        one.said = true;
        this.endText(); this.closeWork();
        const msg = h(`<details class="step agents said"><summary><span class="say">Message from ${N.icon('spark')}<span class="target">${esc(label)}</span></span><i data-icon="chevRight"></i></summary><div class="step-detail prose"></div></details>`);
        msg.addEventListener('toggle', () => { const d = $('.step-detail', msg); if (msg.open && !d.firstChild) d.innerHTML = md(report(output)); });
        this.el.appendChild(msg);
      }
      this.pulse();
    }

    /* ---------- prose ---------- */
    delta(chunk) {
      this.seen = Date.now();
      if (!this.text) {
        if (!chunk.trim()) return;
        this.endThought(); this.closeWork();
        this.text = h(`<div class="prose${this.historic ? '' : ' typing'}"></div>`);
        this.el.appendChild(this.text);
        this.raw = '';
        this.pulse();
      }
      this.raw += chunk;
      this.paint();
    }
    replace(all) {
      if (!this.text) return this.delta(all);
      this.raw = all;
      this.paint();
    }
    /* one very long block (a big file in one code block) is slow to draw: draw it less often instead of holding up the page */
    paint() {
      this.dirty = true;
      if (!this.frame) this.frame = this.cost > 8 ? setTimeout(() => this.flush(), this.cost * 3) : requestAnimationFrame(() => this.flush());
    }
    flush() {
      this.frame = 0;
      if (this.text && this.dirty) { const t0 = performance.now(); N.mdPaint(this.text, this.raw); this.cost = performance.now() - t0; this.text.raw = this.raw; this.dirty = false; N.chat.follow(); }
    }
    endText() { if (this.text) { this.flush(); this.text.classList.remove('active','typing'); this.text = null; } }
    card(el) { this.endText(); this.closeWork(); this.add(el); }

    /* ---------- the end of a reply ---------- */
    finish(seconds, when) {
      this.endText(); this.endThought(); this.closeWork();
      if (this.live) { this.live.remove(); this.live = null; }
      $$('.running', this.el).forEach(s => s.classList.remove('running'));
      const answer = this.settle(seconds);
      this.documents().forEach(d => this.el.appendChild(d));
      const files = this.filesCard();
      if (files) this.el.appendChild(files);
      this.runningLine();
      const text = answer ? answer.raw : $$('.prose', this.el).map(p => p.raw).filter(Boolean).join('\n\n');
      if (text) this.el.appendChild(actionRow(text, when));
    }
    /* everything before the final answer folds into "Worked for 1m" with the step count */
    settle(seconds) {
      const kids = [...this.el.children], answer = kids.filter(k => k.matches('.prose')).pop();
      const before = (answer ? kids.slice(0, kids.indexOf(answer)) : kids).filter(k => !k.matches('.ask,.error-box'));
      const worked = before.some(k => k.matches('.work,.agents,.taskcard'));
      if (!worked) return null;
      const total = this.planSteps.length, done = this.planSteps.filter(s => s.status === 'done').length;
      const box = h(`<details class="worked"><summary><span class="lbl">${seconds ? 'Worked for ' + roughly(seconds) : 'Worked'}</span><i data-icon="chevRight"></i>${
        total ? `<span class="count"><span class="ring" style="--done:${done / total}"></span>${done}/${total} steps</span>` : ''}</summary><div class="worked-body"></div></details>`);
      before[0].before(box);
      $('.worked-body', box).append(...before);
      return answer;
    }
    /* files this reply wrote or edited, with the lines each gained and lost */
    changed() {
      const files = new Map();
      for (const el of this.steps.values()) {
        const { name, args, output, ok, running } = el.stepData, n = toolName(name), path = filePath(args);
        if (!EDITS.has(n) || !path || ok === false || running) continue;
        const key = path.replace(/\\/g, '/'), [add, del] = lineDelta(n, args, output), seen = files.get(key);
        /* the server's write_file says only "wrote x (n chars)" when the file did not exist */
        const f = seen || { path, add: 0, del: 0, isNew: n === 'write_file' && /^wrote .+ \(\d+ chars\)/.test(output || '') };
        /* a file this reply created has no earlier lines to lose: later edits only change its length */
        if (seen && f.isNew) f.add = Math.max(0, f.add + add - del);
        else { f.add += add; f.del += del; }
        files.set(key, f);
      }
      return [...files.values()];
    }
    filesCard() {
      const files = this.changed();
      if (!files.length) return null;
      const sum = k => files.reduce((n, f) => n + f[k], 0);
      const el = h(`<details class="files"><summary><b>${files.length} file${files.length > 1 ? 's' : ''} changed</b>${deltaHtml([sum('add'), sum('del')])}<i data-icon="chevRight"></i><span class="grow"></span><button class="btn sm">Review</button></summary><div class="files-body">${files.map(f => {
        const dir = f.path.replace(/\\/g, '/').split('/').slice(0, -1).join('/');
        return `<button class="file-row" data-open-file="${esc(f.path)}" title="${esc(f.path)}">${N.fileIcon(f.path)}<span>${esc(base(f.path))}</span><small>${esc(dir)}</small>${deltaHtml([f.add, f.del])}</button>`;
      }).join('')}</div></details>`);
      $('.btn', el).onclick = e => { e.preventDefault(); e.stopPropagation(); N.panel.review(files); };
      return el;
    }
    documents() {
      const list = this.artifacts.filter(a => a.title && a.content).map(a => ({ title: a.title, text: a.content, open: () => N.panel.openArtifact({ content: a.content, meta: { title: a.title } }) }));
      for (const el of this.steps.values()) {
        const { name, args, ok } = el.stepData, path = filePath(args), text = pick(args, 'content', 'Content');
        if (ok !== false && EDITS.has(toolName(name)) && text && isDocument(path)) list.push({ title: heading(text) || base(path), text, open: () => emit('open-file', path) });
      }
      return list.map(d => {
        const about = d.text.split(/\n\s*\n/).map(p => p.trim()).find(p => p && !/^[#>|\-*`]/.test(p)) || '';
        const el = h(`<button class="artifact">${N.icon('doc')}<b>${esc(d.title)}</b><p>${esc(about.replace(/[*_`]/g, '').slice(0, 280))}</p></button>`);
        el.onclick = d.open;
        return el;
      });
    }
    /* background tasks this reply started, for as long as they run */
    runningLine() {
      const ids = new Set();
      for (const el of this.steps.values()) for (const m of String(el.stepData.output || '').matchAll(/background task (\S+) \(/g)) ids.add(m[1]);
      if (!ids.size) return;
      const line = h('<div class="running-line" hidden></div>');
      this.el.appendChild(line);
      const look = async () => {
        const d = await api.get('/api/bg_tasks').catch(() => null);
        const n = (d?.tasks || []).filter(t => ids.has(t.id) && t.status === 'running').length;
        line.hidden = !n;
        line.textContent = `${n} task${n === 1 ? '' : 's'} running`;
        if (n) setTimeout(() => { if (line.isConnected) look(); }, 5000);
      };
      look();
    }
  }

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
      else if (b.dataset.a === 'fork') N.chat.fork();
      else {
        const was = b.classList.contains('on');
        $$('[data-a="up"],[data-a="down"]', row).forEach(x => x.classList.remove('on'));
        b.classList.toggle('on', !was);
      }
    });
    return row;
  }

  /* what a call that needs a yes is about to do, in full: every value is shown, only the layout changes */
  function request(rawName, args) {
    const { toolSummary, toolAction, WaitMsBeforeAsync, Overwrite, ...a } = parseArgs(args);   // Antigravity's own bookkeeping
    const name = toolName(rawName), file = filePath(a), command = pick(a, 'command', 'CommandLine');
    const take = (...keys) => { const k = keys.find(x => typeof a[x] === 'string' && a[x]); const v = k ? a[k] : ''; delete a[k]; return v; };
    if (command) {
      take('command', 'CommandLine');
      return { title: 'Run this command', html: (toolSummary ? `<p class="note">${esc(toolSummary)}</p>` : '') + N.codeBlock(command, 'shell') + plainRows(a) };
    }
    if (EDITS.has(name) && file) {
      take('path', 'file_path', 'Path', 'TargetFile', 'AbsolutePath', 'filename');
      const before = take('old_text', 'TargetContent', 'Target'), after = take('new_text', 'content', 'Content', 'ReplacementContent', 'Replacement'), lang = file.split('.').pop();
      return {
        title: `${before ? 'Edit' : 'Write'} ${base(file)}`,
        html: `<p class="note">${esc(file)}</p>${before ? N.codeBlock(before, 'before') : ''}${N.codeBlock(after, before ? 'after' : lang)}${plainRows(a)}`
      };
    }
    const note = name === 'studio_pictures' ? '<p class="note">The descriptions and reference pictures go to the Gemini app. Gemini brings its pictures to this PC through your own Google Drive, so copies stay there.</p>' : '';
    return { title: `Use ${words(name)}`, html: plainRows(a) + note };
  }

  Object.assign(N, { Turn, toolName, parseArgs, request });
})();
