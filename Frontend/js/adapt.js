/* While a task runs the workspace takes its shape (accent, label, side panel); afterwards it goes back. */
(root => {
  const MODES = {
    video: { label: 'Video studio', tab: 'overview', words: /\b(reels?|motion|videos?|animat\w*|after\s*effects|blender)\b|ريلز?|موشن|فيديو/i, tools: /after-effects|motion_film|blender|comp/i },
    code: { label: 'Code', tab: 'review', words: /\b(code|bugs?|debug\w*|tests?|refactor\w*|server|script(?!\.md)|function)\b/i, tools: /write|edit|replace|run_command|bash/i },
    research: { label: 'Research', tab: 'overview', words: /\b(research|search the web|compare|sources|find out)\b|ابحث/i, tools: /web_?search|fetch|read_url/i },
    browse: { label: 'Computer use', tab: 'live', words: /\b(browser|website|click|open the app|screen)\b/i, tools: /browser|cua|chrome|computer|screenshot/i }
  };
  const fromMessage = text => Object.keys(MODES).find(k => MODES[k].words.test(String(text || ''))) || '';
  const fromTool = name => ['video', 'browse', 'research', 'code'].find(k => MODES[k].tools.test(String(name || ''))) || '';

  if (typeof document === 'undefined') { root.adaptModes = { fromMessage, fromTool }; return; }

  const { $, h, esc, on } = N;
  let mode = '', before = null, chip = null;

  function apply(next) {
    if (!next || next === mode) return;
    const m = MODES[next];
    if (!before) before = { open: N.panel.isOpen(), tab: N.panel.active() };
    mode = next;
    document.body.dataset.mode = next;
    chip?.remove();
    chip = h(`<button class="mode-chip" title="Return to the normal layout">${esc(m.label)}<span aria-hidden="true">×</span></button>`);
    chip.onclick = () => revert(true);
    document.body.appendChild(chip);
    if (innerWidth >= 900) { N.panel.show(m.tab); before.shown = m.tab; }
  }

  function revert(byUser) {
    if (!mode) return;
    /* leave the panel alone if the user has moved to another tab meanwhile */
    if (before.shown && N.panel.active() === before.shown) {
      N.panel.show(before.tab);
      if (!before.open) N.panel.setOpen(false);
    }
    delete document.body.dataset.mode;
    chip?.remove();
    mode = byUser ? mode : '';
    if (!byUser) before = null; else before.shown = '';
  }

  on('task-start', message => { mode = ''; before = null; apply(fromMessage(message)); });
  /* the first tool only decides when the request itself did not say */
  on('task-tool', name => { if (!mode) apply(fromTool(name)); });
  on('run-ended', () => { revert(false); mode = ''; before = null; });
})(typeof window === 'undefined' ? globalThis : window);
