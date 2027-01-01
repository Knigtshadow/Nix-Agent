/* Omni Studio's Templates tab: scroll the local template library, pick a card, confirm it, then name the B-roll folder. */
(() => {
  const { api, toast } = N;
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) { if (k.startsWith('on')) el[k] = v; else if (v !== false && v != null) el.setAttribute(k, v === true ? '' : v); }
    el.append(...kids);
    return el;
  };
  const src = (key, kind) => `/api/studio/templates/media?key=${key}&kind=${kind}`;
  let box = null, data = null, picked = '', confirmed = '', busy = false, scroll = 0;

  function preview(t) {
    if (t.picture === 'video') {
      const v = h('video', { src: src(t.key, 'video'), poster: src(t.key, 'poster'), loop: true, playsinline: true, preload: 'none' });
      v.muted = true;
      return v;
    }
    if (t.picture === 'art') return h('img', { src: src(t.key, 'art'), alt: '', loading: 'lazy' });
    return h('div', { class: 'tpl-blank' }, 'No preview video');
  }

  function card(t) {
    const state = confirmed === t.key ? 'confirmed' : picked === t.key ? 'pending' : '';
    const media = preview(t);
    const face = h('button', {
      class: 'tpl-face', 'aria-pressed': String(Boolean(state)), title: t.title,
      onclick: () => { if (busy || confirmed === t.key) return; picked = t.key; draw(); showConfirm(); },
      onpointerenter: () => media.play?.().catch(() => {}), onpointerleave: () => { if (!state) media.pause?.(); }
    }, media, h('span', { class: 'tpl-name' }, t.title), h('small', {}, t.category.replace(/-/g, ' ')));
    if (state) media.autoplay = true;
    const item = h('div', { class: 'tpl-item', 'data-key': t.key }, h('div', { class: `tpl-card ${state}` }, face));
    if (state === 'pending') item.append(h('div', { class: 'tpl-ask', role: 'status' }, 'Use this template?'),
      h('button', { class: 'tpl-confirm', onclick: () => confirm(t) }, busy ? 'Confirming…' : 'Confirm selection'));
    if (state === 'confirmed') item.append(h('div', { class: 'tpl-done', role: 'status' }, '✓ Selection confirmed for template'));
    return item;
  }

  /* A short window hides the button under the card: scroll the list just far enough. */
  const showConfirm = () => requestAnimationFrame(() => {
    const list = box.parentElement, button = box.querySelector('.tpl-confirm');
    if (!list || !button) return;
    const over = button.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom;
    if (over > 0) list.scrollTop += over + 8;
  });

  async function confirm(t) {
    if (busy) return;
    busy = true; draw();
    try {
      data.selection = await api.post('/api/studio/templates/select', { key: t.key });
      confirmed = t.key; picked = '';
    } catch (e) { toast(e.message); }
    busy = false; draw();
    reveal();
  }

  /* Bring the next question into view; only the panel's own list scrolls. */
  const reveal = () => requestAnimationFrame(() => box.parentElement?.scrollTo({ top: box.parentElement.scrollHeight, behavior: 'smooth' }));

  /* One question about a folder: ask it, save it, say what was found. */
  function ask(question, label, route, value, found) {
    const path = h('input', { class: 'tpl-path', placeholder: 'D:\\path\\to\\folder', value: value || '', 'aria-label': label });
    const save = h('button', { class: 'om-wide' }, `Set ${label}`);
    const note = h('p', { class: 'om-note', role: 'status' }, value ? found : '');
    save.onclick = async () => {
      try { data.selection = await api.post(route, { path: path.value }); draw(); reveal(); } catch (e) { note.textContent = e.message; }
    };
    path.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') save.click(); };
    return h('div', { class: 'tpl-broll' }, h('h4', {}, question), path, save, note);
  }

  function folders() {
    const c = data.selection || {};
    const nodes = [ask('What is your B-roll folder?', 'B-roll folder', '/api/studio/templates/broll', c.broll, `B-roll set: ${c.broll_videos} videos found.`)];
    if (c.broll) nodes.push(ask('Which video folder are we editing?', 'video folder', '/api/studio/templates/video', c.video,
      `Workspace ready: ${c.video_assets} files recorded, ${c.video_missing} missing. Nothing was copied.`));
    return nodes;
  }

  function draw() {
    const old = box.querySelector('.tpl-row');
    if (old) scroll = old.scrollLeft;
    if (!data) return box.replaceChildren(h('p', { class: 'om-note' }, 'Finding your templates…'));
    if (data.error) return box.replaceChildren(h('p', { class: 'om-note' }, data.error));
    const row = h('div', { class: 'tpl-row' }, ...data.templates.map(card));
    const move = way => row.scrollBy({ left: way * row.clientWidth * .8, behavior: 'smooth' });
    const nodes = [h('div', { class: 'tpl-head' }, h('h4', {}, `${data.templates.length} templates`),
      h('button', { class: 'om-btn', 'aria-label': 'Previous templates', onclick: () => move(-1) }, '‹'),
      h('button', { class: 'om-btn', 'aria-label': 'Next templates', onclick: () => move(1) }, '›')), row];
    if (confirmed) nodes.push(...folders());
    box.replaceChildren(...nodes);
    row.scrollLeft = scroll;
  }

  function panel() {
    if (!box) {
      box = h('div', { class: 'tpl-panel' });
      draw();
      api.get('/api/studio/templates').then(res => { data = res; confirmed = res.selection?.template?.key || ''; draw(); },
        e => { data = { templates: [], error: e.message }; draw(); });
    } else requestAnimationFrame(() => { const row = box.querySelector('.tpl-row'); if (row) row.scrollLeft = scroll; });
    return box;
  }

  N.omniTemplates = { panel };
})();
