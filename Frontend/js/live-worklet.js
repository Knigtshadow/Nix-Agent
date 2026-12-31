/* Microphone for Orion Live: 40 ms blocks of 16-bit samples with their loudness. The context runs at 16 kHz. */
registerProcessor('orion-mic', class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(640); this.n = 0; this.sum = 0; }
  process(inputs) {
    const ch = inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      const v = Math.max(-1, Math.min(1, ch[i]));
      this.buf[this.n++] = v * 0x7fff; this.sum += v * v;
      if (this.n === 640) {
        this.port.postMessage({ pcm: this.buf.buffer, level: Math.sqrt(this.sum / 640) }, [this.buf.buffer]);
        this.buf = new Int16Array(640); this.n = 0; this.sum = 0;
      }
    }
    return true;
  }
});
