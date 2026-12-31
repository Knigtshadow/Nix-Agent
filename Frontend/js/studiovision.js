/* Preview for the video studio: the real export engine at small size, a contact sheet and checks. */
(() => {
  const { api, on } = N;
  on('studio-built', studio => {
    const panel = document.createElement('div');
    panel.className = 'sv';
    panel.hidden = true;
    const button = document.createElement('button');
    button.className = 'vs-btn';
    button.textContent = 'Preview';
    button.title = 'Render a quick preview and check it';
    const make = (tag, props) => Object.assign(document.createElement(tag), props);
    button.onclick = async () => {
      button.disabled = true;
      studio.status('Rendering preview…');
      try {
        const res = await api.post('/api/studio/preview', { project: studio.project });
        const fresh = path => studio.url(path) + '&v=' + Date.now();
        const list = make('ul', { className: 'sv-issues' });
        list.append(...(res.issues.length ? res.issues : [{ level: 'ok', text: 'The checks found nothing.' }]).map(x =>
          make('li', { className: 'sv-' + x.level, textContent: x.level === 'ok' ? x.text : `${x.at.toFixed(1)}s · ${x.text}` })));
        panel.replaceChildren(
          make('button', { className: 'vs-btn sv-close', textContent: '✕ Close preview', onclick: () => { panel.hidden = true; panel.replaceChildren(); } }),
          make('video', { controls: true, autoplay: true, src: fresh(res.preview) }),
          make('div', { className: 'sv-report' }));
        panel.lastChild.append(list, make('img', { src: fresh(res.sheet), alt: 'Contact sheet of the video' }));
        panel.hidden = false;
        studio.status(res.issues.length ? `${res.issues.length} thing(s) to look at` : 'Preview ready');
      } catch (e) { studio.status('Preview: ' + e.message); }
      button.disabled = false;
    };
    studio.root.querySelector('.vs-status').after(button);
    studio.root.append(panel);
  });
})();
