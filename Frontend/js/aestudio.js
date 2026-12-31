/* After Effects inside the video studio: its real effect list, put on a clip, and rendered by AE itself. */
(() => {
  const { api, on } = N;
  const make = (tag, props, ...kids) => { const el = Object.assign(document.createElement(tag), props); el.append(...kids); return el; };
  on('studio-built', studio => {
    let effects = null;
    const search = make('input', { type: 'search', placeholder: 'Search effects (glow, blur, particle…)' });
    const list = make('div', { className: 'ae-list' }), applied = make('div', { className: 'ae-applied' });
    const render = make('button', { className: 'vs-btn ae-render', textContent: 'Render with After Effects' });
    const panel = make('aside', { className: 'ae', hidden: true },
      make('header', {}, make('strong', { textContent: 'After Effects' }),
        make('button', { className: 'vs-btn', textContent: '✕', title: 'Close', onclick: () => { panel.hidden = true; } })),
      search, applied, list, render);
    const button = make('button', { className: 'vs-btn', textContent: 'AE effects', title: 'Effects from your After Effects' });

    function drawApplied() {
      const hit = studio.selected();
      if (!hit || hit.track === 'audio') return applied.replaceChildren(make('p', { textContent: 'Select a picture, element or title, then click an effect.' }));
      applied.replaceChildren(...(hit.clip.ae || []).map((e, i) => make('button', {
        className: 'ae-chip', title: 'Remove', textContent: (effects?.find(x => x.match === e.match)?.name || e.match) + ' ✕',
        onclick: () => { studio.change(() => hit.clip.ae.splice(i, 1)); drawApplied(); }
      })));
    }
    function drawList() {
      if (!effects) return;
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      const found = effects.filter(e => words.every(w => `${e.name} ${e.category}`.toLowerCase().includes(w)));
      list.replaceChildren(make('p', { textContent: `${found.length} of ${effects.length} effects` }), ...found.slice(0, 80).map(e =>
        make('button', {
          className: 'ae-item',
          onclick: () => {
            const hit = studio.selected();
            if (!hit || hit.track === 'audio') return studio.status('Select a clip first');
            studio.change(() => { hit.clip.ae = [...(hit.clip.ae || []), { match: e.match, set: {} }]; });
            drawApplied();
          }
        }, make('span', { textContent: e.name }), make('small', { textContent: e.category }))));
    }
    search.oninput = drawList;
    button.onclick = async () => {
      panel.hidden = !panel.hidden;
      if (panel.hidden) return;
      drawApplied();
      if (effects) return;
      list.textContent = 'Asking After Effects for its effects…';
      try {
        const res = await api.get('/api/studio/ae');
        if (res.error) return void (list.textContent = res.error);
        effects = res.effects;
        drawList();
      } catch (e) { list.textContent = e.message; }
    };
    studio.root.addEventListener('pointerup', () => { if (!panel.hidden) setTimeout(drawApplied, 50); });
    render.onclick = async () => {
      render.disabled = true;
      studio.status('After Effects is rendering…');
      try {
        const res = await api.post('/api/studio/ae/render', { project: studio.project });
        const notes = [...res.lost.map(x => `${x} not carried over`), ...res.skipped];
        studio.status(`Saved ${res.path}${notes.length ? ' · ' + notes.join(', ') : ''}`);
        studio.reload();
      } catch (e) { studio.status('After Effects: ' + e.message); }
      render.disabled = false;
    };
    studio.root.querySelector('.vs-status').after(button);
    studio.root.append(panel);
  });
})();
