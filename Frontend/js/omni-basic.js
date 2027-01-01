/* Omni Studio without a graphics card: the same composition, drawn on the processor.
   Layout, text, shapes and sound come from omni-engine.js; this file replaces only the drawing.
   Flat layers use the 2D canvas; tilted layers, models, lights and shadows use a small triangle painter;
   the effects are hand-made copies of omni/effects.glsl (an effect that is not here is reported, not faked). */
(() => {
  const { Engine, shown } = OmniEngine, RAD = Math.PI / 180, TAU = Math.PI * 2, STRIDE = 17;
  const { sin, cos, exp, sqrt, floor, abs, min, max, hypot, atan2 } = Math;
  const clamp = (v, a = 0, b = 1) => v < a ? a : v > b ? b : v, mix = (a, b, k) => a + (b - a) * k, fract = v => v - floor(v);
  const step = (e, v) => v < e ? 0 : 1, smooth = (a, b, v) => { const k = clamp((v - a) / (b - a)); return k * k * (3 - 2 * k); };
  const HIDDEN = ['audio', 'null', 'camera', 'light'], CSS = { normal: 'source-over', add: 'lighter', softlight: 'soft-light' };
  const canvas = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d', { willReadFrequently: true }); g.c = c; return g; };

  /* a picture that can be drawn whole, or read pixel by pixel (colours multiplied by transparency) */
  class Pic {
    constructor(source) { this.source = source; }
    set needsUpdate(_) { this.read = null; }
    dispose() { }
    size() { const s = this.source; return [s.videoWidth || s.naturalWidth || s.width, s.videoHeight || s.naturalHeight || s.height]; }
    pixels() {
      if (this.read) return this.read;
      let [w, h] = this.size(); const k = min(1, 1400 / max(w, h)); w = max(1, Math.round(w * k)); h = max(1, Math.round(h * k));
      if (!this.g || this.g.c.width !== w || this.g.c.height !== h) this.g = canvas(w, h);
      this.g.clearRect(0, 0, w, h); this.g.drawImage(this.source, 0, 0, w, h);
      const d = this.g.getImageData(0, 0, w, h).data;
      for (let i = 0; i < d.length; i += 4) { const a = d[i + 3]; if (a < 255) { d[i] = d[i] * a / 255; d[i + 1] = d[i + 1] * a / 255; d[i + 2] = d[i + 2] * a / 255; } }
      return this.read = { w, h, d };
    }
  }

  /* ---------- effects ----------
     `each` runs one function per pixel, like a shader; tex(u, v) reads the layer into r, g, b, a */
  let r = 0, g = 0, b = 0, a = 0, S = null, SW = 0, SH = 0;
  function tex(u, v) {
    let x = u * SW - .5, y = (1 - v) * SH - .5;
    x = x > 0 ? x < SW - 1 ? x : SW - 1 : 0; y = y > 0 ? y < SH - 1 ? y : SH - 1 : 0;
    const x0 = x | 0, y0 = y | 0, fx = x - x0, fy = y - y0, i = (y0 * SW + x0) * 4;
    if (fx < .01 && fy < .01) { r = S[i]; g = S[i + 1]; b = S[i + 2]; a = S[i + 3]; return; }
    const j = x0 < SW - 1 ? i + 4 : i, k = y0 < SH - 1 ? i + SW * 4 : i, l = k + j - i, A = (1 - fx) * (1 - fy), B = fx * (1 - fy), C = (1 - fx) * fy, D = fx * fy;
    r = S[i] * A + S[j] * B + S[k] * C + S[l] * D; g = S[i + 1] * A + S[j + 1] * B + S[k + 1] * C + S[l + 1] * D;
    b = S[i + 2] * A + S[j + 2] * B + S[k + 2] * C + S[l + 2] * D; a = S[i + 3] * A + S[j + 3] * B + S[k + 3] * C + S[l + 3] * D;
  }
  const luma = (x, y, z) => x * .299 + y * .587 + z * .114;
  const hash = (x, y) => { let p = fract(x * .1031), q = fract(y * .1031), s = p; const k = p * (q + 33.33) + q * (s + 33.33) + s * (p + 33.33); p += k; q += k; s += k; return fract((p + q) * s); };
  const noise = (x, y) => { const i = floor(x), j = floor(y); let u = x - i, v = y - j; u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v); return mix(mix(hash(i, j), hash(i + 1, j), u), mix(hash(i, j + 1), hash(i + 1, j + 1), u), v); };
  const tone = f => (p, o) => { const go = f(p, o); return (u, v) => { tex(u, v); if (a > .001) { r /= a; g /= a; b /= a; go(u, v); r = clamp(r) * a; g = clamp(g) * a; b = clamp(b) * a; } }; };
  const cover = f => (p, o) => { const go = f(p, o); return (u, v) => { tex(u, v); const k = go(u, v); r *= k; g *= k; b *= k; a *= k; }; };
  const over2 = (c, k) => { r += c[0] * k; g += c[1] * k; b += c[2] * k; };
  const over = (c, k) => { r += c[0] * k; g += c[1] * k; b += c[2] * k; a = min(1, a + k); };
  /* o: X, Y the frame in composition pixels, R its shape, t the layer's own time */
  const PIXEL = {
    lightsweep: (p, { R, t }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), where = fract(t * p.speed) * 3 - 1.5; return (u, v) => { tex(u, v); const k = a * exp(((((u - .5) * R * c + (v - .5) * s - where) / p.width) ** 2) * -4) * p.amount * min(1, max(0, (.3 * r + .59 * g + .11 * b - .02) / .23)); r += k; g += k; b += k; }; },
    rays: p => (u, v) => { let R = 0, G = 0, B = 0, A = 0, k = 2; const du = (u - p.x) * p.reach / 14, dv = (v - 1 + p.y) * p.reach / 14; for (let i = 1; i <= 14; i++) { tex(u - du * i, v - dv * i); const m = k * smooth(.3, .9, luma(r, g, b)); R += r * m; G += g * m; B += b * m; A += a * m; k *= .865; } tex(u, v); const m = p.amount / 14; r += R * m; g += G * m; b += B * m; a = min(1, a + A * m * .5); },
    bevel: (p, { X, Y }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), dx = p.size / X, dy = p.size / Y; return (u, v) => { tex(u + dx, v); let gx = a; tex(u - dx, v); gx -= a; tex(u, v + dy); let gy = a; tex(u, v - dy); gy -= a; tex(u, v); const l = -(gx * c + gy * s) * p.depth * a; r = clamp(r + l); g = clamp(g + l); b = clamp(b + l); }; },
    dirblur: (p, { X, Y }) => { const dx = cos(p.angle * RAD) * p.reach / X / 14, dy = sin(p.angle * RAD) * p.reach / Y / 14; return gather(15, (i, u, v) => tex(u + dx * (i - 7), v + dy * (i - 7))); },
    zoomblur: p => gather(14, (i, u, v) => { const k = 1 - p.amount * i / 14; tex(p.x + (u - p.x) * k, 1 - p.y + (v - 1 + p.y) * k); }),
    sharpen: (p, { X, Y }) => (u, v) => { let R = 0, G = 0, B = 0; for (const [x, y] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { tex(u + x / X, v + y / Y); R += r; G += g; B += b; } tex(u, v); r = clamp(r + (r * 4 - R) * p.amount, 0, a); g = clamp(g + (g * 4 - G) * p.amount, 0, a); b = clamp(b + (b * 4 - B) * p.amount, 0, a); },
    color: tone(p => { const c = cos(p.hue * RAD), s = sin(p.hue * RAD) * .57735; return () => { const d = (r + g + b) / 3 * (1 - c); let x = r * c + (b - g) * s + d, y = g * c + (r - b) * s + d, z = b * c + (g - r) * s + d; x = (x - .5) * p.contrast + .5 + p.brightness; y = (y - .5) * p.contrast + .5 + p.brightness; z = (z - .5) * p.contrast + .5 + p.brightness; const l = luma(x, y, z); r = mix(l, x, p.saturation); g = mix(l, y, p.saturation); b = mix(l, z, p.saturation); }; }),
    exposure: tone(p => { const k = 2 ** p.stops, e = 1 / p.gamma; return () => { r = (r * k) ** e; g = (g * k) ** e; b = (b * k) ** e; }; }),
    tint: tone(p => () => { const l = luma(r, g, b), [d, w] = [p.dark, p.light]; r = mix(r, mix(d[0], w[0], l), p.amount); g = mix(g, mix(d[1], w[1], l), p.amount); b = mix(b, mix(d[2], w[2], l), p.amount); }),
    cinematic: tone(p => () => { const k = smooth(.2, .8, luma(r, g, b)), f = (c, x, y) => mix(c, clamp((c + mix(x, y, k) - .5) * 1.12 + .5), p.amount); r = f(r, -.06, .12); g = f(g, .03, .03); b = f(b, .1, -.09); }),
    gradient: tone(p => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD); return (u, v) => { const k = clamp((u - .5) * c + (v - .5) * s + .5); r = mix(r, mix(p.to[0], p.from[0], k), p.amount); g = mix(g, mix(p.to[1], p.from[1], k), p.amount); b = mix(b, mix(p.to[2], p.from[2], k), p.amount); }; }),
    invert: tone(p => () => { r = mix(r, 1 - r, p.amount); g = mix(g, 1 - g, p.amount); b = mix(b, 1 - b, p.amount); }),
    posterize: tone(p => () => { r = floor(r * p.levels + .5) / p.levels; g = floor(g * p.levels + .5) / p.levels; b = floor(b * p.levels + .5) / p.levels; }),
    chromakey: p => { const l = luma(...p.key), x = p.key[0] - l, y = p.key[2] - l; return (u, v) => { tex(u, v); if (a < .001) return; r /= a; g /= a; b /= a; const m = luma(r, g, b), k = smooth(p.tolerance, p.tolerance + p.softness, hypot(r - m - x, b - m - y) * 1.6); g = min(g, max(r, b) + .1 * k); a *= k; r *= a; g *= a; b *= a; }; },
    wave: (p, { X, Y, t }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD); return (u, v) => { const w = sin((u * X * c + v * Y * s) / p.reach * TAU + t * p.speed * TAU) * p.height; tex(u - s * w / X, v + c * w / Y); }; },
    turbulent: (p, { X, Y, t }) => { const q = t * p.speed; return (u, v) => { const x = u * X / p.size, y = v * Y / p.size, dx = noise(x + q, y + q) + .5 * noise(x * 2.1 - q, y * 2.1 - q) - .75, dy = noise(x + 37 + q, y + 37 + q) + .5 * noise(x * 2.1 + 11, y * 2.1 + 11) - .75; tex(u + dx * p.amount / X, v + dy * p.amount / Y); }; },
    ripple: (p, { X, Y, t }) => (u, v) => { const x = (u - p.x) * X, y = (v - 1 + p.y) * Y, l = hypot(x, y) + .001, k = sin(l / p.size * TAU - t * p.speed * TAU) * p.amount / l; tex(u + x * k / X, v + y * k / Y); },
    bulge: (p, { R }) => (u, v) => { let x = u - p.x, y = v - 1 + p.y; const l = hypot(x * R, y) / p.radius; if (l < 1) { const k = mix(1, l ** .9 * .5 + .5 * l * l, p.amount * (1 - l * l)); x *= k; y *= k; } tex(p.x + x, 1 - p.y + y); },
    twirl: (p, { R }) => (u, v) => { const x = (u - .5) * R, y = v - .5, k = max(0, 1 - hypot(x, y) / p.radius), q = p.angle * RAD * k * k, c = cos(q), s = sin(q); tex((c * x + s * y) / R + .5, -s * x + c * y + .5); },
    kaleido: (p, { R, t }) => { const s = TAU / floor(p.sides); return (u, v) => { const x = (u - .5) * R, y = v - .5, q0 = atan2(y, x) + t * p.spin * TAU, q = abs(q0 - s * floor(q0 / s) - s * .5), l = hypot(x, y); tex(abs(fract(l * cos(q) / R * .5 + .25) * 2 - 1), abs(fract(l * sin(q) * .5 + .25) * 2 - 1)); }; },
    mirror: p => (u, v) => p.vertical > .5 ? tex(u, p.center + abs(v - p.center)) : tex(p.center - abs(u - p.center), v),
    glitch: (p, { t }) => { const q = floor(t * p.speed), on = step(.45, hash(q, 3)), c = .006 * p.amount * (on + .2); return (u, v) => { const n = floor(v * p.bands), s = (hash(n, q) - .5) * step(.6, hash(n, q + 9)) * .12 * p.amount * on; split(u + s, v, c, 0); }; },
    rgbsplit: (p, { X, Y }) => { const x = cos(p.angle * RAD) * p.amount / X, y = sin(p.angle * RAD) * p.amount / Y; return (u, v) => split(u, v, x, y); },
    mosaic: (p, { X, Y }) => { const x = p.size / X, y = p.size / Y; return (u, v) => tex((floor(u / x) + .5) * x, (floor(v / y) + .5) * y); },
    halftone: (p, { X, Y }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD); return (u, v) => { tex(u, v); if (a < .001) return; const x = u * X / p.size, y = v * Y / p.size, k = 1 - smooth(-.06, .06, hypot(fract(c * x + s * y) - .5, fract(-s * x + c * y) - .5) - sqrt(luma(r, g, b) / a) * .62); r *= k; g *= k; b *= k; a *= k; }; },
    scanlines: (p, { t }) => (u, v) => { let x = u - .5, y = v - .5; const k = 1 + (x * x + y * y) * p.curve; x *= k; y *= k; if (abs(x) > .5 || abs(y) > .5) { r = g = b = a = 0; return; } tex(x + .5, y + .5); const l = (1 - p.amount * (.5 + .5 * sin((y + .5) * p.lines * TAU))) * (1 - .04 * sin(t * 40) * p.amount); r *= l; g *= l; b *= l; },
    grain: (p, { X, Y, t }) => { const q = fract(t) * 991; return (u, v) => { tex(u, v); const k = (hash(u * X + q, v * Y + q) - .5) * p.amount * a; r = clamp(r + k); g = clamp(g + k); b = clamp(b + k); }; },
    vignette: p => (u, v) => { tex(u, v); const k = 1 - p.amount * smooth(p.size * .5, p.size, hypot(u - .5, v - .5)); r *= k; g *= k; b *= k; },
    clouds: tone((p, { X, Y, t }) => (u, v) => { let x = u * X / p.size, y = v * Y / p.size, n = 0, k = .5; for (let i = 0; i < 4; i++) { n += k * noise(x + t * p.speed * .3, y + t * p.speed * .3); x = x * 2.03 + 17; y = y * 2.03 + 17; k *= .5; } n = smooth(.2, .8, n); r = mix(r, mix(p.dark[0], p.light[0], n), p.amount); g = mix(g, mix(p.dark[1], p.light[1], n), p.amount); b = mix(b, mix(p.dark[2], p.light[2], n), p.amount); }),
    grid: (p, { X, Y }) => (u, v) => { tex(u, v); const x = u * X, y = v * Y, k = x - p.size * floor(x / p.size) < p.width || y - p.size * floor(y / p.size) < p.width ? p.opacity : 0; r = mix(r, p.color[0], k); g = mix(g, p.color[1], k); b = mix(b, p.color[2], k); a = max(a, k); },
    wipe: cover(p => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), n = abs(c) + abs(s), e = p.done * (1 + p.feather); return (u, v) => smooth(e - p.feather, e + .0001, ((u - .5) * c + (v - .5) * s) / n + .5); }),
    iris: cover((p, { R }) => { const n = hypot(R, 1) * .5, e = (1 - p.done) * (1 + p.feather); return (u, v) => 1 - smooth(e - p.feather, e + .0001, hypot((u - .5) * R, v - .5) / n); }),
    blinds: cover(p => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD); return (u, v) => step(p.done, fract((u * c + v * s) * p.count) + .0001); }),
    dissolve: (p, { X, Y }) => { const k = p.done * 1.15 - .07; return (u, v) => { tex(u, v); const n = (noise(u * X / p.size, v * Y / p.size) + .5 * noise(u * X / p.size * 2.3, v * Y / p.size * 2.3)) / 1.5, m = smooth(k, k + .02, n), e = p.done > .001 ? (1 - smooth(k + .02, k + .09, n)) * m * a : 0; r = r * m + p.edge[0] * e; g = g * m + p.edge[1] * e; b = b * m + p.edge[2] * e; a *= m; }; },
    pixels: (p, { X, Y }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), n = abs(c) + abs(s); return (u, v) => { const x = u * X / p.size, y = v * Y / p.size, i = floor(x), j = floor(y), U = (i + .5) * p.size / X, V = (j + .5) * p.size / Y, k = clamp(((1 - p.done) * 1.3 - mix(hash(i, j), ((U - .5) * c + (V - .5) * s) / n + .5, p.order)) / .28); if (k <= 0 || max(abs(x - i - .5), abs(y - j - .5)) > k * .5 + .001) { r = g = b = a = 0; return; } if (k > .8) { tex(u, v); } else tex(U, V); over2(p.edge, a * (1 - k) * 1.2); }; },
    scan: (p, { X, Y }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), n = abs(c) + abs(s); return (u, v) => { const d = (1 - p.done) * (1 + p.band) - ((u - .5) * c + (v - .5) * s) / n - .5; if (d <= 0) { r = g = b = a = 0; return; } if (d >= p.band) { tex(u, v); return; } const k = d / p.band, z = max(1, p.size * (1 - k)); if (k > .7) tex(u, v); else tex((floor(u * X / z) + .5) * z / X, (floor(v * Y / z) + .5) * z / Y); over2(p.edge, a * (exp(-d * 90) * 2 + (1 - k) * .35)); }; },
    slices: p => (u, v) => { const i = floor(v * p.count); let k = clamp((1 - p.done) * 1.4 - hash(i, 7) * .4); k = 1 - (1 - k) ** 3; const x = u + (hash(i, 3) < .5 ? -1 : 1) * (1 - k) * p.push; if (x < 0 || x > 1) { r = g = b = a = 0; return; } tex(x, v); const m = smooth(0, .35, k); r *= m; g *= m; b *= m; a *= m; },
    dots: cover((p, { X, Y }) => { const c = cos(p.angle * RAD), s = sin(p.angle * RAD), n = abs(c) + abs(s); return (u, v) => { const x = u * X / p.size, y = v * Y / p.size, i = floor(x), j = floor(y), k = clamp(((1 - p.done) * 1.5 - (((i + .5) * p.size / X - .5) * c + ((j + .5) * p.size / Y - .5) * s) / n - .5) / .5); return k > 0 ? 1 - smooth(k * .78 - .05, k * .78 + .0001, hypot(x - i - .5, y - j - .5)) : 0; }; })
  };
  const gather = (n, read) => (u, v) => { let R = 0, G = 0, B = 0, A = 0; for (let i = 0; i < n; i++) { read(i, u, v); R += r; G += g; B += b; A += a; } r = R / n; g = G / n; b = B / n; a = A / n; };
  const split = (u, v, x, y) => { tex(u + x, v + y); const R = r, A = a; tex(u - x, v - y); const B = b, C = a; tex(u, v); r = R; b = B; a = max(A, C, a); };
  const rgb = (c, k = 1) => `rgba(${c.map(v => Math.round(v * 255)).join()},${clamp(k)})`;

  /* effects made of blurs and copies: the canvas does those far faster than pixel by pixel. q = canvas pixels per composition pixel */
  const COPY = {
    glow(e, p, now, q) { const m = e.pad('m', p.radius * q > 12 ? 2 : 1); m.drawImage(now.c, 0, 0, m.c.width, m.c.height); e.each(m, (u, v) => { tex(u, v); const k = smooth(p.threshold, p.threshold + .25, luma(r, g, b)); r *= k; g *= k; b *= k; a *= k; }); e.add(now, e.hazy(m, p.radius * .417 * q), 'lighter', p.amount); },
    softglow(e, p, now, q) { e.add(now, e.hazy(now, p.radius * .42 * q), 'screen', p.amount); },
    neon(e, p, now, q) {
      const near = e.hazy(now, p.width * .8 * q).getImageData(0, 0, e.w, e.h).data, far = e.hazy(now, p.width * 4 * q).getImageData(0, 0, e.w, e.h).data; let i = -1;
      e.each(now, (u, v) => { i += 4; tex(u, v); const k = min(1.5, ((1 - abs(near[i] / 127.5 - 1)) + .7 * far[i] / 255 * (1 - a)) * p.amount); over(p.color, k); });
    },
    dropshadow(e, p, now, q) { const s = e.hazy(e.flat(now, rgb(p.color)), p.softness * .53 * q); now.globalCompositeOperation = 'destination-over'; now.globalAlpha = p.opacity; now.drawImage(s.c, sin(p.angle * RAD) * p.offset * q, -cos(p.angle * RAD) * p.offset * q); e.plain(now); },
    innershadow(e, p, now, q) { const m = e.pad('m'); m.fillStyle = rgb(p.color); m.fillRect(0, 0, e.w, e.h); m.globalCompositeOperation = 'destination-out'; m.drawImage(now.c, 0, 0); e.plain(m); const s = e.hazy(m, p.softness * .6 * q); now.globalCompositeOperation = 'source-atop'; now.globalAlpha = p.opacity; now.drawImage(s.c, p.offset * q, p.offset * q); e.plain(now); },
    blur(e, p, now, q) { const s = e.hazy(now, p.radius * .417 * q); now.clearRect(0, 0, e.w, e.h); now.drawImage(s.c, 0, 0); },
    outline(e, p, now, q) { const m = e.flat(now, rgb(p.color)); now.globalCompositeOperation = 'destination-over'; for (const k of [1, .5]) for (let i = 0; i < 24; i++) now.drawImage(m.c, cos(i * TAU / 24) * p.width * k * q, sin(i * TAU / 24) * p.width * k * q); e.plain(now); },
    particles(e, p, now, q, t) {
      now.globalCompositeOperation = 'lighter';
      for (let i = 0; i < 40; i++) {
        const x = (hash(i, 1) + .03 * sin(t + i)) * e.w, y = (1 - fract(hash(i, 2) + t * p.speed * (.4 + hash(i, 3)))) * e.h, z = p.size * (.4 + hash(i, 4)) * q * 2, k = min(1, (.4 + .6 * hash(i, 5)) * p.amount), f = now.createRadialGradient(x, y, 0, x, y, z);
        for (const s of [0, .25, .5, .75, 1]) f.addColorStop(s, rgb(p.color, s === 1 ? 0 : k * exp(-4 * s * s)));
        now.fillStyle = f; now.fillRect(x - z, y - z, z * 2, z * 2);
      }
      e.plain(now);
    }
  };

  class Basic extends Engine {
    start(host) {
      this.basic = true; this.detail = 1; this.slow = 0; this.pads = new Map(); this.ctx = host.getContext('2d', { willReadFrequently: true }); this.ctx.c = host;
      this.cam = new THREE.PerspectiveCamera(OmniEngine.FOV, 1, 1, 100000);
    }
    resize() {
      const k = this.quality * this.detail, w = max(16, Math.round(this.comp.width * k)), h = max(16, Math.round(this.comp.height * k));
      if (this.w === w && this.h === h) return;
      this.w = this.canvas.width = w; this.h = this.canvas.height = h; this.pads.clear();
    }
    dispose() { for (const id of [...this.items.keys()]) this.drop(id); this.pads.clear(); }
    texture(source) { return new Pic(source); }
    mesh(it, data, l) {
      const folder = l.src.slice(0, l.src.lastIndexOf('/') + 1);
      it.box = data.box; it.group = { traverse() { } };
      it.parts = data.parts.map(p => ({ p: new Float32Array(p.p), n: new Float32Array(p.n), u: new Float32Array(p.u), color: p.glow && Math.max(...p.glow) > .5 ? p.glow.map(v => min(1.6, v)) : p.color, own: p }));
      return Promise.all(data.parts.map((p, i) => p.tex && new Promise(done => { const img = new Image(); img.onload = () => { it.parts[i].map = new Pic(img); done(); }; img.onerror = done; img.src = this.url(folder + p.tex); })));
    }

    /* ---------- canvases to work on ---------- */
    pad(name, k = 1) {   /* k: this many times smaller, for soft things that need no detail */
      let p = this.pads.get(name + k);
      if (!p) this.pads.set(name + k, p = canvas(Math.ceil(this.w / k), Math.ceil(this.h / k))); else { this.plain(p); p.clearRect(0, 0, p.c.width, p.c.height); }
      return p;
    }
    plain(c) { c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.filter = 'none'; }
    hazy(from, px) {
      const s = this.pad('soft'), k = px > 12 ? 4 : px > 5 ? 2 : 1;
      if (px <= .2) { s.drawImage(from.c, 0, 0, this.w, this.h); return s; }
      if (k === 1 && from.c.width === this.w) { s.filter = `blur(${px.toFixed(2)}px)`; s.drawImage(from.c, 0, 0); s.filter = 'none'; return s; }
      const tiny = this.pad('tiny', k), done = this.pad('done', k);
      tiny.drawImage(from.c, 0, 0, tiny.c.width, tiny.c.height);
      done.filter = `blur(${(px / k).toFixed(2)}px)`; done.drawImage(tiny.c, 0, 0); done.filter = 'none';
      s.imageSmoothingQuality = 'medium'; s.drawImage(done.c, 0, 0, this.w, this.h); return s;
    }
    flat(from, color) { const m = this.pad('m'); m.drawImage(from.c, 0, 0); m.globalCompositeOperation = 'source-in'; m.fillStyle = color; m.fillRect(0, 0, this.w, this.h); this.plain(m); return m; }
    add(to, from, how, amount) { to.globalCompositeOperation = how; for (let k = amount; k > .004; k--) { to.globalAlpha = min(1, k); to.drawImage(from.c, 0, 0); } this.plain(to); }
    each(c, go) {
      const w = SW = c.c.width, h = SH = c.c.height, picture = c.getImageData(0, 0, w, h), d = picture.data, n = d.length;
      if (!this.floats || this.floats.length < n) this.floats = new Float32Array(n);
      S = this.floats;
      for (let i = 0; i < n; i += 4) { const k = d[i + 3] / 65025; S[i] = d[i] * k; S[i + 1] = d[i + 1] * k; S[i + 2] = d[i + 2] * k; S[i + 3] = d[i + 3] / 255; }
      for (let y = 0, i = 0; y < h; y++) { const v = 1 - (y + .5) / h; for (let x = 0; x < w; x++, i += 4) { go((x + .5) / w, v); const k = a > 0 ? 255 / a : 0; d[i] = r * k; d[i + 1] = g * k; d[i + 2] = b * k; d[i + 3] = a * 255; } }
      c.putImageData(picture, 0, 0);
    }
    runEffects(list, now, l, t) {
      for (const f of list) {
        const fx = f.on !== false && this.effects[f.type];
        if (!fx) continue;
        if (!COPY[f.type] && !PIXEL[f.type]) { this.problems[f.type] = 'needs a graphics card'; continue; }
        const p = {};
        for (const [k, v] of Object.entries(fx.params)) {
          const mine = f.v?.[k];
          if (typeof v === 'string') { const c = new THREE.Color(typeof mine === 'string' ? mine : v); p[k] = [c.r, c.g, c.b]; } else p[k] = Array.isArray(mine) ? (mine.length ? OmniEngine.along(mine, t) : v[0]) : mine ?? v[0];
        }
        const X = this.comp.width, Y = this.comp.height;
        if (COPY[f.type]) COPY[f.type](this, p, now, this.w / X, t - l.start); else this.each(now, PIXEL[f.type](p, { X, Y, R: X / Y, t: t - l.start }));
      }
    }

    /* ---------- drawing ---------- */
    ready(l, t) {
      const it = this.item(l);
      if (l.type === 'model') return it.parts ? it : null;
      if (l.type === 'text') this.drawText(l, it, t); else if (l.type === 'shape') this.drawShape(l, it, t); else if (l.type === 'solid') this.drawSolid(l, it);
      if (!it.tex || !it.w) return null;
      if (it.media && this.playing && it.media.readyState >= 2) it.tex.needsUpdate = true;
      const k = l.type === 'image' || l.type === 'video' ? this.fit(l, it.w, it.h) : 1;
      it.across = it.w * k; it.down = it.h * k;
      return it;
    }
    render(t) {
      if (!this.comp) return;
      const began = performance.now();
      if (!this.playing && this.detail !== 1) this.detail = 1;
      this.resize(); this.t = t;
      const comp = this.comp, hidden = OmniEngine.mattes(comp), now = this.still ?? t, layers = comp.layers.filter(l => shown(l, now) && !hidden.has(l.id)).reverse(), lamps = this.lamps(t, layers.some(l => l.type === 'model')), sum = this.ctx;
      this.plain(sum); sum.fillStyle = comp.background; sum.fillRect(0, 0, this.w, this.h);
      const plain = l => !l.fx.some(f => f.on !== false) && l.blend === 'normal' && !l.matte;
      for (let i = 0; i < layers.length; i++) {
        const l = layers[i];
        if (HIDDEN.includes(l.type)) continue;
        if (l.type === 'adjustment') {
          const one = this.pad('one'); one.drawImage(sum.c, 0, 0);
          this.runEffects(l.fx, one, l, t);
          sum.globalAlpha = this.pose(l, t).opacity; sum.drawImage(one.c, 0, 0); this.plain(sum);
          continue;
        }
        const group = [l];
        if (l.three && plain(l)) while (i + 1 < layers.length && (layers[i + 1].three && plain(layers[i + 1]) || HIDDEN.includes(layers[i + 1].type))) if (!HIDDEN.includes(layers[++i].type)) group.push(layers[i]);
        const ready = group.map(x => [x, this.ready(x, t)]).filter(x => x[1]);
        if (!ready.length) continue;
        const direct = plain(l), one = direct ? sum : this.pad('one');
        this.paint(one, ready, t, lamps);
        if (direct) continue;
        this.runEffects(l.fx, one, l, t);
        if (l.matte) this.matted(one, l, t, now, lamps);
        sum.globalCompositeOperation = CSS[l.blend] || l.blend; sum.drawImage(one.c, 0, 0); this.plain(sum);
      }
      if (this.orbit) this.guides(sum, t);
      /* too slow to play smoothly: draw smaller while it moves, sharp again when it stops */
      if (this.playing) { this.slow = this.slow * .7 + (performance.now() - began) * .3; if (this.slow > 55 && this.detail > .45) { this.detail = max(.45, this.detail * .8); this.slow = 30; } }
    }
    /* keep only the part of a picture where another layer is */
    matted(one, l, t, now, lamps) {
      const m = this.comp.layers.find(x => x.id === l.matte), by = l.matteBy || 'alpha';
      if (!m) return;
      const mask = this.pad('matte'), it = shown(m, now) && this.ready(m, t);
      if (it) { this.paint(mask, [[m, it]], t, lamps); this.runEffects(m.fx, mask, m, t); }
      if (by.startsWith('luma')) {
        const pic = mask.getImageData(0, 0, mask.c.width, mask.c.height), d = pic.data;
        for (let i = 0; i < d.length; i += 4) d[i + 3] *= (d[i] * .2126 + d[i + 1] * .7152 + d[i + 2] * .0722) / 255;
        mask.putImageData(pic, 0, 0);
      }
      one.globalCompositeOperation = by.endsWith('-out') ? 'destination-out' : 'destination-in'; one.drawImage(mask.c, 0, 0); this.plain(one);
    }
    paint(c, ready, t, lamps) {
      const flat = [];
      for (const [l, it] of ready) {
        if (l.type === 'model' || l.three && lamps) break;
        const p = this.quad(l, it, t);
        if (!p) break;
        flat.push([l, it, p]);
      }
      if (flat.length < ready.length) return this.solid(c, ready, t, lamps);
      if (flat.length > 1) flat.sort((x, y) => y[2].z - x[2].z);
      for (const [, it, p] of flat) {
        const [w, h] = it.tex.size();
        c.imageSmoothingQuality = this.playing ? 'low' : 'high'; c.globalAlpha = p.opacity;
        c.setTransform((p[1][0] - p[0][0]) / w, (p[1][1] - p[0][1]) / w, (p[3][0] - p[0][0]) / h, (p[3][1] - p[0][1]) / h, p[0][0], p[0][1]);
        c.drawImage(it.tex.source, 0, 0, w, h);
      }
      this.plain(c);
    }
    /* the layer's corners on the canvas, or nothing when it is tilted and needs real perspective */
    quad(l, it, t) {
      const { matrix, opacity } = this.pose(l, t), cam = this.aim(l, t), all = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse).multiply(matrix);
      const p = [[-1, 1], [1, 1], [1, -1], [-1, -1]].map(([x, y]) => new THREE.Vector4(x * it.across / 2, y * it.down / 2, 0, 1).applyMatrix4(all));
      if (p.some(v => v.w < 1 || abs(v.w / p[0].w - 1) > .0005)) return null;
      const made = p.map(v => [(v.x / v.w + 1) / 2 * this.w, (1 - v.y / v.w) / 2 * this.h]);
      return Object.assign(made, { z: p[0].w, opacity });
    }

    /* ---------- the triangle painter ---------- */
    solid(c, ready, t, lamps) {
      const k = this.playing ? 1 : clamp(sqrt(3e6 / (this.w * this.h)), 1, 2), w = Math.round(this.w * k), h = Math.round(this.h * k);
      if (!this.deep || this.deep.w !== w || this.deep.h !== h) this.deep = { w, h, color: new Uint8ClampedArray(w * h * 4), depth: new Float32Array(w * h), g: canvas(w, h) };
      const o = this.deep; o.color.fill(0); o.depth.fill(1);
      const span = max(this.comp.width, this.comp.height), lights = [];
      let key = null;
      for (const m of lamps || []) {
        const L = { ambient: m.isAmbientLight, sun: m.isDirectionalLight, spot: m.isSpotLight, c: [m.color.r * m.intensity, m.color.g * m.intensity, m.color.b * m.intensity], p: m.position };
        lights.push(L);
        if (!key && m.castShadow && ready.some(([l]) => l.shadow)) {
          const cam = L.sun ? new THREE.OrthographicCamera(-span, span, span, -span, 10, span * 8) : new THREE.PerspectiveCamera(L.spot ? 82 : 110, 1, 10, span * 8);
          cam.position.copy(m.position); cam.lookAt(0, 0, 0); cam.updateMatrixWorld(true); cam.updateProjectionMatrix();
          key = { light: L, view: cam.matrixWorldInverse, all: new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse), size: this.playing ? 512 : 1024, bias: span * .002 };
          key.step = (L.sun ? 2 * span : 2 * Math.tan(cam.fov / 2 * RAD)) / key.size;
          key.depth = new Float32Array(key.size ** 2).fill(1e9);
        }
      }
      const cam = this.aim(ready[0][0], t), seen = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse), eye = cam.position.clone(), jobs = [];
      for (const [l, it] of ready) {
        const { matrix, opacity } = this.pose(l, t);
        if (l.type === 'model') {
          const size = l.size, tint = l.color ? new THREE.Color(l.color) : { r: 1, g: 1, b: 1 };
          for (const whole of it.parts) { const part = this.posed(whole, l, t); jobs.push({ l, opacity, pic: part.map, V: this.vertices(part, matrix.clone().scale(new THREE.Vector3(size, size, size)), seen, eye, lights, key, [part.color[0] * tint.r, part.color[1] * tint.g, part.color[2] * tint.b], whole.own.metal ?? l.metal / 100, whole.own.rough ?? l.rough / 100) }); }
        } else jobs.push({ l, opacity, pic: it.tex, V: this.vertices(GRID, matrix.clone().scale(new THREE.Vector3(it.across, it.down, 1)), seen, eye, l.three && lamps ? lights : null, key, [1, 1, 1], 0, .7) });
      }
      if (key) for (const j of jobs) if (j.l.shadow) cast(key, j.V, j.pic?.pixels());
      for (const j of jobs) fill(o, j.V, j.pic?.pixels(), j.opacity, key);
      const picture = o.g.createImageData(w, h), d = picture.data, s = o.color;
      for (let i = 0; i < d.length; i += 4) { const A = s[i + 3]; if (!A) continue; const m = 255 / A; d[i] = s[i] * m; d[i + 1] = s[i + 1] * m; d[i + 2] = s[i + 2] * m; d[i + 3] = A; }
      o.g.putImageData(picture, 0, 0);
      c.imageSmoothingQuality = 'high'; c.drawImage(o.g.c, 0, 0, this.w, this.h);
    }
    /* a part where its explode, open and build settings put it */
    posed(part, l, t) {
      const at = (k, or) => { const v = l.keys?.[k]?.length ? OmniEngine.along(l.keys[k], t) : l[k]; return (v ?? or) / 100; }, apart = at('explode', 0), open = at('open', 0), build = at('build', 100), { way, hinge } = part.own;
      if (!(way && apart) && !(hinge && open) && build >= .999) return part;
      let p = Float32Array.from(part.p), n = part.n, u = part.u;
      if (hinge && open) {
        const turn = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(...hinge[1].map(v => v * open))), pin = new THREE.Vector3(...hinge[0]), v = new THREE.Vector3(); n = Float32Array.from(n);
        for (let i = 0; i < p.length; i += 3) { v.set(p[i], p[i + 1], p[i + 2]).sub(pin).applyMatrix4(turn).add(pin).toArray(p, i); v.set(n[i], n[i + 1], n[i + 2]).applyMatrix4(turn).toArray(n, i); }
      }
      if (build < .999) {
        const keep = [], cell = v => floor(v * 22);
        for (let i = 0; i < p.length; i += 9) { const y = (part.p[i + 1] + part.p[i + 4] + part.p[i + 7]) / 3 + .5, h = Math.sin(cell(part.p[i]) * 12.9 + cell(part.p[i + 1]) * 78.2 + cell(part.p[i + 2]) * 37.7) * 43758.5; if ((l.buildBy === 'scan' ? y : y * .6 + (h - floor(h)) * .4) < build * 1.08) keep.push(i); }
        const pick = (a, k) => { const out = new Float32Array(keep.length * 3 * k); keep.forEach((i, j) => out.set(a.subarray(i / 3 * k, i / 3 * k + 3 * k), j * 3 * k)); return out; };
        p = pick(p, 3); n = pick(n, 3); u = pick(u, 2);
      }
      if (way && apart) for (let i = 0; i < p.length; i += 3) { p[i] += way[0] * apart; p[i + 1] += way[1] * apart; p[i + 2] += way[2] * apart; }
      return { ...part, p, n, u };
    }
    /* each corner: place on screen, picture position, light that always reaches it, light that a shadow can block, place in the shadow map */
    vertices(part, world, seen, eye, lights, key, color, metal, rough) {
      const { p, n, u } = part, count = p.length / 3, V = new Float32Array(count * STRIDE), m = world.elements, s = seen.elements, q = new THREE.Matrix3().getNormalMatrix(world).elements, K = key?.all.elements, W = key?.view.elements;
      const dull = 1 - metal * .6, shine = (1 - rough) * .6, power = 6 + (1 - rough) ** 2 * 90, C = [0, 0, 0];
      for (let i = 0; i < count; i++) {
        const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2], o = i * STRIDE;
        const X = m[0] * x + m[4] * y + m[8] * z + m[12], Y = m[1] * x + m[5] * y + m[9] * z + m[13], Z = m[2] * x + m[6] * y + m[10] * z + m[14];
        for (let j = 0; j < 4; j++) V[o + j] = s[j] * X + s[j + 4] * Y + s[j + 8] * Z + s[j + 12];
        V[o + 4] = u[i * 2]; V[o + 5] = u[i * 2 + 1];
        if (key) { V[o + 12] = K[0] * X + K[4] * Y + K[8] * Z + K[12]; V[o + 13] = K[1] * X + K[5] * Y + K[9] * Z + K[13]; V[o + 14] = K[3] * X + K[7] * Y + K[11] * Z + K[15]; V[o + 15] = -(W[2] * X + W[6] * Y + W[10] * Z + W[14]); }
        if (!lights) { V[o + 6] = color[0]; V[o + 7] = color[1]; V[o + 8] = color[2]; continue; }
        const a0 = n[i * 3], a1 = n[i * 3 + 1], a2 = n[i * 3 + 2];
        let nx = q[0] * a0 + q[3] * a1 + q[6] * a2, ny = q[1] * a0 + q[4] * a1 + q[7] * a2, nz = q[2] * a0 + q[5] * a1 + q[8] * a2, k = 1 / (sqrt(nx * nx + ny * ny + nz * nz) || 1);
        let ex = eye.x - X, ey = eye.y - Y, ez = eye.z - Z; const e = 1 / (sqrt(ex * ex + ey * ey + ez * ez) || 1); ex *= e; ey *= e; ez *= e;
        if (nx * ex + ny * ey + nz * ez < 0) k = -k;
        nx *= k; ny *= k; nz *= k;
        for (const L of lights) {
          const to = key?.light === L ? o + 9 : o + 6;
          let hit = 1, spec = 0;
          if (!L.ambient) {
            let lx = L.p.x - (L.sun ? 0 : X), ly = L.p.y - (L.sun ? 0 : Y), lz = L.p.z - (L.sun ? 0 : Z); const d = 1 / (sqrt(lx * lx + ly * ly + lz * lz) || 1); lx *= d; ly *= d; lz *= d;
            hit = nx * lx + ny * ly + nz * lz;
            /* the more a surface leans away from the light, the more room it needs before it counts as shading itself */
            if (key?.light === L) V[o + 16] = min(5, sqrt(max(0, 1 - hit * hit)) / max(.05, abs(hit))) * key.step * (L.sun ? 1 : V[o + 15]) * 3;
            if (hit <= 0) continue;
            let reach = 1;
            if (L.spot) { const len = L.p.length() || 1; reach = smooth(cos(.7), cos(.28), (lx * L.p.x + ly * L.p.y + lz * L.p.z) / len); }
            let hx = lx + ex, hy = ly + ey, hz = lz + ez; const b = 1 / (sqrt(hx * hx + hy * hy + hz * hz) || 1);
            spec = max(0, (nx * hx + ny * hy + nz * hz) * b) ** power * shine * reach; hit *= reach;
          }
          C[0] = L.c[0]; C[1] = L.c[1]; C[2] = L.c[2];
          for (let j = 0; j < 3; j++) V[to + j] += C[j] * (color[j] * hit * dull + spec * mix(1, color[j], metal));
        }
      }
      return V;
    }
    guides(c, t) {
      const cam = this.aim(null, t), all = new THREE.Matrix4().multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse), { width: W, height: H } = this.comp;
      const line = (from, to, color) => {
        const [A, B] = [from, to].map(v => new THREE.Vector4(...v, 1).applyMatrix4(all));
        if (A.w < 5 && B.w < 5) return;
        if (A.w < 5) A.lerp(B, (5 - A.w) / (B.w - A.w)); else if (B.w < 5) B.lerp(A, (5 - B.w) / (A.w - B.w));
        c.strokeStyle = color; c.beginPath(); for (const v of [A, B]) c.lineTo((v.x / v.w + 1) / 2 * this.w, (1 - v.y / v.w) / 2 * this.h); c.stroke();
      };
      c.globalAlpha = .5; c.lineWidth = 1;
      for (let i = -20; i <= 20; i++) { const s = i * 100, color = i ? '#2a3358' : '#5a78ff'; line([s, -H / 2, -2000], [s, -H / 2, 2000], color); line([-2000, -H / 2, s], [2000, -H / 2, s], color); }
      const f = [[-W / 2, H / 2, 0], [W / 2, H / 2, 0], [W / 2, -H / 2, 0], [-W / 2, -H / 2, 0]];
      f.forEach((v, i) => line(v, f[(i + 1) % 4], '#8fb4ff')); this.plain(c);
    }
  }

  /* a flat layer as a grid of small squares, so light can fall unevenly across it */
  const GRID = (() => {
    const N = 10, p = [], n = [], u = [];
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) for (const [i, j] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) { const U = (x + i) / N, V = (y + j) / N; p.push(U - .5, V - .5, 0); n.push(0, 0, 1); u.push(U, V); }
    return { p: new Float32Array(p), n: new Float32Array(n), u: new Float32Array(u) };
  })();

  function fill(o, V, pic, opacity, key) {
    const { w: W, h: H, color, depth } = o, T = pic?.d, tw = pic?.w, th = pic?.h, P = new Float64Array(12), MAP = key?.size;
    for (let t = 0; t < V.length; t += STRIDE * 3) {
      const B = t + STRIDE, C = B + STRIDE, wa = V[t + 3], wb = V[B + 3], wc = V[C + 3];
      if (wa < 1 || wb < 1 || wc < 1) continue;
      const ia = 1 / wa, ib = 1 / wb, ic = 1 / wc;
      const xa = (V[t] * ia + 1) / 2 * W, ya = (1 - V[t + 1] * ia) / 2 * H, xb = (V[B] * ib + 1) / 2 * W, yb = (1 - V[B + 1] * ib) / 2 * H, xc = (V[C] * ic + 1) / 2 * W, yc = (1 - V[C + 1] * ic) / 2 * H;
      const area = (xb - xa) * (yc - ya) - (xc - xa) * (yb - ya);
      if (abs(area) < 1e-6) continue;
      const x0 = max(0, Math.ceil(min(xa, xb, xc) - .5)), x1 = min(W - 1, floor(max(xa, xb, xc) - .5)), y0 = max(0, Math.ceil(min(ya, yb, yc) - .5)), y1 = min(H - 1, floor(max(ya, yb, yc) - .5));
      if (x0 > x1 || y0 > y1) continue;
      const za = V[t + 2] * ia, zb = V[B + 2] * ib, zc = V[C + 2] * ic, inv = 1 / area;
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
        const px = x + .5 - xa, py = y + .5 - ya, b1 = (px * (yc - ya) - (xc - xa) * py) * inv, b2 = ((xb - xa) * py - px * (yb - ya)) * inv, b0 = 1 - b1 - b2;
        if (b0 < 0 || b1 < 0 || b2 < 0) continue;
        const at = y * W + x, z = b0 * za + b1 * zb + b2 * zc;
        if (z >= depth[at] || z < -1) continue;
        let p0 = b0 * ia, p1 = b1 * ib, p2 = b2 * ic; const w = 1 / (p0 + p1 + p2); p0 *= w; p1 *= w; p2 *= w;
        let R = 255, G = 255, L = 255, A = 255;
        if (T) {
          let u = (p0 * V[t + 4] + p1 * V[B + 4] + p2 * V[C + 4]) * tw - .5, v = (1 - (p0 * V[t + 5] + p1 * V[B + 5] + p2 * V[C + 5])) * th - .5;
          u = u > 0 ? u < tw - 1.001 ? u : max(0, tw - 1.001) : 0; v = v > 0 ? v < th - 1.001 ? v : max(0, th - 1.001) : 0;
          const u0 = u | 0, v0 = v | 0, fu = u - u0, fv = v - v0, i = (v0 * tw + u0) * 4, j = tw > 1 ? i + 4 : i, k = th > 1 ? i + tw * 4 : i, l = k + j - i, a0 = (1 - fu) * (1 - fv), a1 = fu * (1 - fv), a2 = (1 - fu) * fv, a3 = fu * fv;
          A = T[i + 3] * a0 + T[j + 3] * a1 + T[k + 3] * a2 + T[l + 3] * a3;
          if (A < 3) continue;
          R = T[i] * a0 + T[j] * a1 + T[k] * a2 + T[l] * a3; G = T[i + 1] * a0 + T[j + 1] * a1 + T[k + 1] * a2 + T[l + 1] * a3; L = T[i + 2] * a0 + T[j + 2] * a1 + T[k + 2] * a2 + T[l + 2] * a3;
        }
        for (let q = 6; q < 12; q++) P[q] = p0 * V[t + q] + p1 * V[B + q] + p2 * V[C + q];
        let lit = 1;
        if (key && P[9] + P[10] + P[11] > .001) {
          const lw = p0 * V[t + 14] + p1 * V[B + 14] + p2 * V[C + 14], far = p0 * V[t + 15] + p1 * V[B + 15] + p2 * V[C + 15] - key.bias - (p0 * V[t + 16] + p1 * V[B + 16] + p2 * V[C + 16]);
          const lx = ((p0 * V[t + 12] + p1 * V[B + 12] + p2 * V[C + 12]) / lw + 1) / 2 * MAP | 0, ly = (1 - (p0 * V[t + 13] + p1 * V[B + 13] + p2 * V[C + 13]) / lw) / 2 * MAP | 0;
          if (lw > 0 && lx > 1 && ly > 1 && lx < MAP - 2 && ly < MAP - 2) {
            const D = key.depth, s = ly * MAP + lx; let open = 0;
            for (let j = -2; j <= 2; j += 2) for (let i = -2; i <= 2; i += 2) if (D[s + j * MAP + i] > far) open++;
            lit = open / 9;
          }
        }
        const i = at * 4, sa = A * opacity, keep = 1 - sa / 255;
        color[i] = min(sa, R * opacity * (P[6] + P[9] * lit)) + color[i] * keep; color[i + 1] = min(sa, G * opacity * (P[7] + P[10] * lit)) + color[i + 1] * keep; color[i + 2] = min(sa, L * opacity * (P[8] + P[11] * lit)) + color[i + 2] * keep; color[i + 3] = sa + color[i + 3] * keep;
        if (sa > 127) depth[at] = z;
      }
    }
  }
  /* the same triangles as the light sees them: only how far away the nearest one is */
  function cast({ depth: D, size: MAP }, V, pic) {
    for (let t = 0; t < V.length; t += STRIDE * 3) {
      const B = t + STRIDE, C = B + STRIDE, wa = V[t + 14], wb = V[B + 14], wc = V[C + 14];
      if (wa <= 0 || wb <= 0 || wc <= 0) continue;
      const xa = (V[t + 12] / wa + 1) / 2 * MAP, ya = (1 - V[t + 13] / wa) / 2 * MAP, xb = (V[B + 12] / wb + 1) / 2 * MAP, yb = (1 - V[B + 13] / wb) / 2 * MAP, xc = (V[C + 12] / wc + 1) / 2 * MAP, yc = (1 - V[C + 13] / wc) / 2 * MAP;
      const area = (xb - xa) * (yc - ya) - (xc - xa) * (yb - ya);
      if (abs(area) < 1e-6) continue;
      const x0 = max(0, Math.ceil(min(xa, xb, xc) - .5)), x1 = min(MAP - 1, floor(max(xa, xb, xc) - .5)), y0 = max(0, Math.ceil(min(ya, yb, yc) - .5)), y1 = min(MAP - 1, floor(max(ya, yb, yc) - .5));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
        const px = x + .5 - xa, py = y + .5 - ya, b1 = (px * (yc - ya) - (xc - xa) * py) / area, b2 = ((xb - xa) * py - px * (yb - ya)) / area, b0 = 1 - b1 - b2;
        if (b0 < 0 || b1 < 0 || b2 < 0) continue;
        const far = b0 * V[t + 15] + b1 * V[B + 15] + b2 * V[C + 15], i = y * MAP + x;
        if (far >= D[i]) continue;
        if (pic) { const u = b0 * V[t + 4] + b1 * V[B + 4] + b2 * V[C + 4], v = 1 - (b0 * V[t + 5] + b1 * V[B + 5] + b2 * V[C + 5]); if (pic.d[(clamp(v * pic.h | 0, 0, pic.h - 1) * pic.w + clamp(u * pic.w | 0, 0, pic.w - 1)) * 4 + 3] < 128) continue; }
        D[i] = far;
      }
    }
  }

  let card = null;
  const hasCard = () => { if (card === null) { try { const g = document.createElement('canvas').getContext('webgl2') || document.createElement('canvas').getContext('webgl'); card = !!g; g?.getExtension('WEBGL_lose_context')?.loseContext(); } catch { card = false; } } return card; };
  /* the right engine for this machine */
  OmniEngine.open = (host, options) => { const Kind = hasCard() && !OmniEngine.forceBasic ? Engine : Basic; return new Kind(host, options); };
})();
