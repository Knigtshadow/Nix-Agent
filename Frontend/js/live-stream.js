/* The streaming side of Orion Live: microphone out, voice in, both as they happen.
   live.js draws the card; this file only moves sound and events. */
(() => {
  const { api } = N;
  const LOUD = 0.018;
  const CUT_IN = LOUD * 2;      // over Orion's own voice, only a clearly louder one counts

  const b64 = s => { const bin = atob(s), out = new Int16Array(bin.length >> 1); for (let i = 0; i < out.length; i++) out[i] = bin.charCodeAt(i * 2) | bin.charCodeAt(i * 2 + 1) << 8; return out; };

  /* the voice: blocks are laid end to end, and dropped at once when interrupted */
  function player() {
    const ctx = new AudioContext({ sampleRate: 24000, latencyHint: 'interactive' });
    const gain = ctx.createGain(), meter = ctx.createAnalyser(), wave = new Float32Array(512);
    meter.fftSize = 512; meter.connect(gain); gain.connect(ctx.destination);
    let at = 0, total = 0, muted = false, ducked = false;
    const live = new Set();
    const level = () => gain.gain.setTargetAtTime(muted ? 0 : ducked ? 0.2 : 1, ctx.currentTime, 0.012);
    return {
      add(pcm) {
        const buf = ctx.createBuffer(1, pcm.length, 24000), ch = buf.getChannelData(0), src = ctx.createBufferSource();
        for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
        src.buffer = buf; src.connect(meter);
        if (!live.size && ctx.currentTime > at + 1) total = 0;      // a new reply
        total += buf.duration;
        at = Math.max(at, ctx.currentTime + (live.size ? 0 : 0.05));   // a small cushion only when starting to speak
        src.start(at); at += buf.duration;
        live.add(src); src.onended = () => live.delete(src);
      },
      clear() { live.forEach(s => { s.onended = null; s.stop(); }); live.clear(); at = 0; total = 0; this.duck(false); },
      played: () => Math.max(0, total - Math.max(0, at - ctx.currentTime)),
      duck(on) { if (on !== ducked) { ducked = on; level(); } },
      level() { if (!live.size) return 0; meter.getFloatTimeDomainData(wave); return Math.sqrt(wave.reduce((n, v) => n + v * v, 0) / wave.length); },
      busy: () => live.size > 0,
      quiet(on) { muted = on; level(); },
      ready: () => ctx.resume(),
      close() { this.clear(); ctx.close(); }
    };
  }

  /* handlers: event(kind, data), lost(message) */
  async function open({ mic, voice, pace, conversation, context, event, lost }) {
    const out = player(), ear = new AudioContext({ sampleRate: 16000, latencyHint: 'interactive' });
    let over = 0, overAt = 0;
    let id = null, closed = false, muted = false, level = 0, loudAt = 0, waiting = false, latency = [], pending = [], sending = false;
    const post = (path, body) => api.post('/api/live/' + path, { id, ...body });
    const abort = new AbortController();

    /* one request at a time, each with everything recorded since the last: the order is kept and nothing piles up */
    async function push() {
      if (sending || !id) return;
      sending = true;
      while (pending.length && !closed) {
        const body = new Blob(pending); pending = [];
        try { await fetch('/api/live/audio?id=' + id, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/octet-stream' }, body }); }
        catch { await new Promise(r => setTimeout(r, 200)); }
      }
      sending = false;
    }

    function take(kind, data) {
      if (kind === 'audio') {
        if (waiting && loudAt) { latency.push(Math.round(performance.now() - loudAt)); waiting = false; }
        out.add(b64(data.pcm));
      }
      if (kind === 'interrupted') {
        const played = out.played();
        out.clear();
        if (played) post('send', { played }).catch(() => {});
      }
      event(kind, data);
    }

    async function read(res) {
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        buf += dec.decode(value, { stream: true });
        let cut;
        while ((cut = buf.indexOf('\n\n')) >= 0) {
          const [first, ...rest] = buf.slice(0, cut).split('\n');
          buf = buf.slice(cut + 2);
          const kind = first.slice(7);
          if (kind !== 'beat') take(kind, JSON.parse(rest.join('').slice(6) || '{}'));
        }
      }
    }

    function shut() {
      if (closed) return;
      closed = true; pending = [];
      out.close(); ear.close(); mic.getTracks().forEach(t => t.stop()); abort.abort();
    }

    try {
      const [, started] = await Promise.all([
        ear.audioWorklet.addModule('js/live-worklet.js'),
        api.post('/api/live/start', { voice, pace, conversation_id: conversation, context }), out.ready(), ear.resume()
      ]);
      if (!started.ok) throw Object.assign(new Error(started.error || 'Live voice is unavailable'), { code: started.code });
      id = started.id;
      const res = await fetch('/api/live/events?id=' + id, { credentials: 'same-origin', signal: abort.signal });
      if (!res.ok || !res.body) throw new Error('The live stream could not be opened');
      read(res).catch(() => {}).then(() => { if (!closed) lost('The live connection ended.'); });
      const node = new AudioWorkletNode(ear, 'orion-mic', { numberOfOutputs: 0 });
      ear.createMediaStreamSource(mic).connect(node);
      node.port.onmessage = ({ data }) => {
        if (closed) return;
        level = muted ? 0 : data.level;
        /* drop the voice the moment you speak over it; the engine confirms or it comes back */
        over = out.busy() && level > CUT_IN ? over + 1 : 0;
        if (over >= 3) { overAt = performance.now(); out.duck(true); }
        else if (performance.now() - overAt > 600) out.duck(false);
        if (level > LOUD && !out.busy()) { loudAt = performance.now(); waiting = true; }
        /* silence is still sent while muted: the service closes a talk that goes quiet on the wire */
        pending.push(muted ? new ArrayBuffer(data.pcm.byteLength) : data.pcm);
        if (pending.length > 75) pending.shift();
        push();
      };
    } catch (e) {
      /* the microphone stays open: the basic mode takes it over */
      closed = true; abort.abort(); out.close(); ear.close();
      if (id) api.post('/api/live/end', { id }).catch(() => {});
      throw e;
    }

    return {
      id,
      say: text => post('send', { text }).catch(() => {}),
      answer: (call, result) => post('send', { tool: { id: call.id, name: call.name, result } }).catch(() => {}),
      change: v => post('send', v),
      mute: on => { muted = on; },
      quiet: on => out.quiet(on),
      hush: () => out.clear(),
      levels: () => ({ user: level, agent: out.level() }),
      speaking: () => out.busy(),
      talking: () => level > LOUD,
      latency: () => latency,
      async close(cid) { shut(); return post('end', { conversation: cid }).catch(() => ({})); }
    };
  }

  N.liveStream = { open };
})();
