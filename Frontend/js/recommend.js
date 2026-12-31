/* Glass card suggesting a model for what is being typed. It never switches by itself. */
(() => {
  const { $, h, esc, api, state, on } = N;
  const dismissed = new Set();
  let card = null, timer = 0, seq = 0;

  const hide = () => { card?.remove(); card = null; };

  function show(input, r) {
    hide();
    card = h(`<div class="reco" role="status">${N.icon('spark')}<div class="grow"><strong>${esc(N.modelNames.baseName(r.model))}${N.modelNames.idEffort(r.model) ? ' · ' + esc(N.modelNames.idEffort(r.model)) : ''}</strong><small>${esc(r.reason)}</small></div><button class="btn primary" data-use>Use it</button><button class="btn" data-keep>Keep mine</button></div>`);
    card.querySelector('[data-use]').onclick = () => { state.model = r.model.id; N.store.set('orion.model', state.model); N.composer.paintPills(); hide(); input.focus(); };
    card.querySelector('[data-keep]').onclick = () => { dismissed.add(r.kind); hide(); input.focus(); };
    const box = input.closest('.composer') || input.parentElement;
    box.parentElement.insertBefore(card, box);
  }

  async function ask(input) {
    const message = input.value.trim(), mine = ++seq;
    if (message.length < 8) return hide();
    const r = await api.post('/api/recommend', { message, current: state.model, models: state.models.map(m => m.id) }).catch(() => null);
    if (mine !== seq) return;
    const model = r?.model && state.models.find(m => m.id === r.model);
    if (!model || dismissed.has(r.kind)) return hide();
    show(input, { ...r, model });
  }

  const input = $('#input');
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => ask(input), 600); });
  input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { clearTimeout(timer); seq++; hide(); } });
  on('run-state', () => { if (!input.value.trim()) hide(); });
})();
