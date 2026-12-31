/* Live voice session: a glass card behind the composer, a glow for who is speaking,
   and a talk that runs beside the chat. Only clear requests become tasks. */
(() => {
  const { $, esc, h, store, api, state, toast, menu, on } = N;
  let s = null;           // the running session
  let voices = [];

  const SVG = {
    mic: 'M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM6 11a6 6 0 0 0 12 0M12 17v4',
    sound: 'M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11',
    voice: 'M4 17a8 8 0 1 1 16 0M12 15l4-4',
    down: 'M6 9l6 6 6-6',
    x: 'M7 7l10 10M17 7L7 17'
  };
  const icon = n => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${SVG[n]}"/></svg>`;
  const voice = () => voices.find(v => v.id === store.get('orion.voice', '')) || voices[0] || { id: '', label: 'Voice', color: '#ff9d2e' };
  const clock = sec => Math.floor(sec / 60) + ':' + String(Math.floor(sec % 60)).padStart(2, '0');

  /* ---------- the glow ---------- */
  function glow(who, level = 0) {
    const a = $('#aura');
    a.dataset.who = who;
    a.style.setProperty('--aura', who === 'user' ? '#3d8bff' : who === 'agent' ? voice().color : '#3d8bff');
    a.style.setProperty('--level', Math.min(1, level).toFixed(2));
    $('#composer').style.setProperty('--aura', a.style.getPropertyValue('--aura'));
  }

  /* ---------- the card ---------- */
  function build() {
    const el = h(`<div class="live" id="live" role="region" aria-label="Live voice session">
      <div class="live-head"><span class="live-dots"><i></i><i></i><i></i></span><b>Orion Live</b><time>0:00</time>
        <span class="live-grow"></span>
        <button class="live-btn" data-mic title="Mute microphone" aria-label="Mute microphone">${icon('mic')}</button>
        <button class="live-btn" data-sound title="Mute voice" aria-label="Mute voice">${icon('sound')}</button>
        <button class="live-btn wide" data-voice title="Choose a voice" aria-label="Choose a voice"><i class="live-swatch"></i>${icon('down')}</button>
        <button class="live-btn flat" data-fold title="Collapse" aria-label="Collapse">${icon('down')}</button>
        <button class="live-end" data-end>${icon('x')}End</button></div>
      <div class="live-body"><p class="live-you"></p><p class="live-say">Listening. Ask anything.</p></div></div>`);
    $('[data-mic]', el).onclick = () => { s.muted = !s.muted; $('[data-mic]', el).classList.toggle('off', s.muted); if (s.muted) glow('idle'); };
    $('[data-sound]', el).onclick = () => { s.quiet = !s.quiet; $('[data-sound]', el).classList.toggle('off', s.quiet); if (s.quiet) hush(); };
    $('[data-voice]', el).onclick = () => menu($('[data-voice]', el), voices.map(v => ({
      label: v.label, checked: v.id === voice().id,
      run: () => { store.set('orion.voice', v.id); paintVoice(); speak(v.id.startsWith('ar') ? 'أنا جاهز.' : 'This is my voice.'); }
    })));
    $('[data-fold]', el).onclick = () => el.classList.toggle('folded');
    $('[data-end]', el).onclick = end;
    $('#composer').before(el);
    return el;
  }
  const paintVoice = () => { const sw = $('#live .live-swatch'); if (sw) sw.style.background = voice().color; };

  function show(you, say) {
    if (!s) return;
    if (you !== null) $('.live-you', s.el).textContent = you;
    if (say !== null) $('.live-say', s.el).textContent = say;
  }

  /* ---------- microphone: one recording per spoken sentence ---------- */
  function wav(chunks, rate) {
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const all = new Float32Array(total);
    chunks.reduce((at, c) => (all.set(c, at), at + c.length), 0);
    const ratio = rate / 16000, n = Math.floor(all.length / ratio);
    const view = new DataView(new ArrayBuffer(44 + n * 2));
    const str = (at, t) => [...t].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    str(0, 'RIFF'); view.setUint32(4, 36 + n * 2, true); str(8, 'WAVEfmt '); view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); view.setUint16(22, 1, true); view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    str(36, 'data'); view.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, all[Math.floor(i * ratio)])) * 0x7fff, true);
    return new Blob([view], { type: 'audio/wav' });
  }

  function listen(stream) {
    const ctx = new AudioContext();
    const source = ctx.createMediaStreamSource(stream);
    const node = ctx.createScriptProcessor(4096, 1, 1);
    let talk = [], lead = [], loud = 0, silent = 0;
    node.onaudioprocess = e => {
      if (!s || s.muted) { talk = []; return; }
      const data = new Float32Array(e.inputBuffer.getChannelData(0));
      const rms = Math.sqrt(data.reduce((n, v) => n + v * v, 0) / data.length);
      /* while Orion is speaking only a clearly louder voice interrupts it */
      const speaking = rms > (s.audio ? 0.09 : 0.018);
      if (speaking) { loud++; silent = 0; } else { silent++; loud = 0; }
      if (!talk.length) {
        lead.push(data); if (lead.length > 4) lead.shift();
        if (loud >= 2) { hush(); talk = [...lead]; lead = []; show('…', ''); }
        else if (!s.audio && !s.busy) glow('idle', rms * 8);
        return;
      }
      talk.push(data);
      glow('user', rms * 9);
      const secs = talk.length * 4096 / ctx.sampleRate;
      if (silent * 4096 / ctx.sampleRate > 0.9 || secs > 30) {
        const blob = wav(talk, ctx.sampleRate);
        talk = []; glow('idle');
        heard(blob);
      }
    };
    source.connect(node);
    node.connect(ctx.destination);
    return () => { node.onaudioprocess = null; node.disconnect(); source.disconnect(); ctx.close(); stream.getTracks().forEach(t => t.stop()); };
  }

  async function heard(blob) {
    const mine = s;
    try {
      const res = await fetch('/api/voice/transcribe?lang=' + encodeURIComponent(navigator.language), { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'audio/wav' }, body: blob });
      const d = await res.json().catch(() => ({}));
      if (s !== mine) return;
      if (!res.ok) throw new Error(/not installed/.test(d.error || '') ? 'Speech recognition is not set up: it needs a valid Gemini key or the offline speech model.' : d.error || 'Could not hear that');
      const text = (d.text || '').trim();
      if (!text) return show('', 'Listening. Ask anything.');
      show(text, '…');
      await turn(text);
    } catch (e) { if (s === mine) show(null, e.message); }
  }

  /* ---------- one turn of the talk ---------- */
  function progress() {
    const running = !!(state.run && state.run.cid === state.cid);
    const rows = [...document.querySelectorAll('#thread .prose')];
    const answer = rows.length ? rows[rows.length - 1].textContent.trim().slice(-900) : '';
    return { running, steps: [...document.querySelectorAll('#thread .step')].slice(-6).map(e => e.textContent.trim()), answer };
  }

  async function turn(text, internal) {
    const mine = s;
    s.busy = true;
    try {
      const d = await api.post('/api/voice/turn', { text, history: s.log, task: progress() });
      if (s !== mine) return;
      if (!internal) s.log.push({ role: 'user', text });
      if (d.say) s.log.push({ role: 'assistant', text: d.say });
      if (d.action === 'task' && !internal) N.composer.say(d.task);
      if (d.action === 'stop' && !internal) N.chat.stop();
      show(null, d.say || 'Listening. Ask anything.');
      if (d.say) speak(d.say);
    } finally { mine.busy = false; }
  }

  /* ---------- the agent's voice ---------- */
  function hush() {
    if (!s || !s.audio) return;
    s.audio.pause();
    URL.revokeObjectURL(s.audio.src);
    s.audio = null;
    speechSynthesis.cancel();
    glow('idle');
  }

  async function speak(text) {
    const mine = s;
    if (!mine || mine.quiet) return;
    hush();
    try {
      const res = await fetch('/api/voice/tts', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, voice: voice().id }) });
      if (!res.ok) throw new Error('voice service unavailable');
      const audio = new Audio(URL.createObjectURL(await res.blob()));
      if (s !== mine) return;
      mine.audio = audio;
      const pulse = () => { if (mine.audio !== audio) return; glow('agent', 0.45 + 0.35 * Math.abs(Math.sin(audio.currentTime * 7))); requestAnimationFrame(pulse); };
      audio.onplay = pulse;
      audio.onended = () => { if (mine.audio === audio) hush(); };
      await audio.play();
    } catch {
      /* the Windows voices, if the online one cannot be reached */
      const u = new SpeechSynthesisUtterance(text);
      u.onstart = () => glow('agent', 0.6);
      u.onend = () => glow('idle');
      speechSynthesis.speak(u);
    }
  }

  /* ---------- the record left in the chat ---------- */
  const mark = text => h(`<div class="voice-mark"><span>${esc(text)}</span></div>`);
  function record(line) {
    $('#viewChat').classList.remove('is-home');
    $('#thread').appendChild(line);
    N.chat.follow(true);
  }

  async function start() {
    if (s) return end();
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch { return toast('Microphone is not available'); }
    if (!voices.length) voices = (await api.get('/api/voice/voices').catch(() => ({}))).voices || [];
    s = { log: [], muted: false, quiet: false, audio: null, busy: false, at: Date.now() };
    s.el = build();
    paintVoice();
    s.stop = listen(stream);
    s.tick = setInterval(() => { $('time', s.el).textContent = clock((Date.now() - s.at) / 1000); }, 500);
    $('#liveBtn').classList.add('on');
    document.body.classList.add('in-live');
    glow('idle');
    record(mark('Started voice chat · ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })));
  }

  function end() {
    if (!s) return;
    const done = s, secs = Math.round((Date.now() - done.at) / 1000);
    hush();
    done.stop();
    clearInterval(done.tick);
    N.dismiss(done.el);
    s = null;
    $('#liveBtn').classList.remove('on');
    document.body.classList.remove('in-live');
    glow('off');
    record(mark(`Stopped voice chat · ${secs}s`));
    if (!done.log.length) return;
    const card = h(`<div class="voice-card"><div><b>Voice transcript</b><small>${new Date(done.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })} · ${secs}s</small></div><button class="btn">Open</button><p>${esc(done.log[done.log.length - 1].text)}</p></div>`);
    $('button', card).onclick = () => {
      const m = N.modal(`<h3>Voice transcript</h3><div class="list voice-log">${done.log.map(l => `<p dir="auto"><b>${l.role === 'user' ? 'You' : 'Orion'}</b> ${esc(l.text)}</p>`).join('')}</div><div style="display:flex;justify-content:flex-end"><button class="btn">Close</button></div>`);
      $('.btn:last-child', m.el).onclick = m.close;
    };
    record(card);
  }

  /* when a task finishes during a talk, say so */
  on('run-ended', () => { if (s && !s.busy) turn('[The task just finished. Tell me the outcome in one sentence.]', true).catch(() => {}); });

  $('#liveBtn').onclick = start;
  N.live = { start, end, active: () => !!s };
})();
