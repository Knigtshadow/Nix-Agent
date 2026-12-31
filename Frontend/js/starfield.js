/* Starfield backdrop: drifting stars, nebula wash and shooting stars (the previous "Cosmic Star" theme). */
(function () {
  'use strict';
  const KEY = 'orion.starfield';
  const host = document.getElementById('main');
  if (!host) return;
  const cv = document.createElement('canvas');
  cv.className = 'starfield';
  cv.setAttribute('aria-hidden', 'true');
  host.prepend(cv);
  const ctx = cv.getContext('2d');
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let w = 0, h = 0, raf = 0, stars = [], shots = [];
  let enabled = false;   // the default background is plain black
  try { enabled = localStorage.getItem(KEY) === 'true'; } catch (e) {}

  function resize() {
    w = cv.clientWidth; h = cv.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(260, Math.max(90, (w * h) / 9000)));
    stars = Array.from({ length: n }, () => ({
      x: Math.random() * w,
      y: Math.random() * h,
      z: 0.25 + Math.random() * 0.75,
      r: 0.35 + Math.random() * 1.15,
      tw: Math.random() * Math.PI * 2,
      sp: 0.15 + Math.random() * 0.55,
      hue: Math.random() < 0.22 ? '147,197,253' : (Math.random() < 0.5 ? '255,255,255' : '196,181,253')
    }));
    draw(performance.now() / 1000);
  }

  function wash(x, y, radius, stops) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
    stops.forEach(([at, color]) => g.addColorStop(at, color));
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);
  }

  function draw(t) {
    ctx.clearRect(0, 0, w, h);
    const size = Math.max(w, h);
    wash(w * 0.28, h * 0.30, size * 0.85, [[0, 'rgba(47,113,227,0.16)'], [0.5, 'rgba(88,60,180,0.07)'], [1, 'rgba(7,7,8,0)']]);
    wash(w * 0.82, h * 0.72, size * 0.7, [[0, 'rgba(20,80,140,0.12)'], [1, 'rgba(7,7,8,0)']]);

    stars.forEach((s, i) => {
      s.y += s.sp * s.z * 0.35;
      s.x += Math.sin(t * 0.12 + i) * 0.06 * s.z;
      if (s.y > h + 2) { s.y = -2; s.x = Math.random() * w; }
      const tw = 0.45 + 0.55 * Math.abs(Math.sin(t * (0.7 + s.z) + s.tw));
      ctx.beginPath();
      ctx.fillStyle = `rgba(${s.hue},${(0.18 + 0.55 * tw * s.z).toFixed(3)})`;
      ctx.arc(s.x, s.y, s.r * (0.8 + 0.5 * s.z), 0, 6.2832);
      ctx.fill();
    });

    if (!reduce && shots.length < 2 && Math.random() < 0.006) {
      shots.push({ x: Math.random() * w * 0.7, y: Math.random() * h * 0.4, vx: 220 + Math.random() * 200, vy: 90 + Math.random() * 80, life: 1 });
    }
    shots = shots.filter(s => {
      s.x += s.vx * 0.016; s.y += s.vy * 0.016; s.life -= 0.014;
      if (s.life <= 0 || s.x > w + 80 || s.y > h + 80) return false;
      const tail = 70;
      const g = ctx.createLinearGradient(s.x, s.y, s.x - tail, s.y - tail * 0.4);
      g.addColorStop(0, `rgba(255,255,255,${(0.55 * s.life).toFixed(3)})`);
      g.addColorStop(1, 'rgba(147,197,253,0)');
      ctx.strokeStyle = g;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(s.x - tail, s.y - tail * 0.4);
      ctx.stroke();
      return true;
    });
  }

  function loop() {
    raf = requestAnimationFrame(loop);
    if (!document.hidden) draw(performance.now() / 1000);
  }

  function setEnabled(on) {
    enabled = !!on;
    try { localStorage.setItem(KEY, String(enabled)); } catch (e) {}
    cancelAnimationFrame(raf);
    raf = 0;
    cv.hidden = !enabled;
    if (!enabled) return;
    resize();
    if (!reduce) loop();
  }

  new ResizeObserver(() => { if (enabled) resize(); }).observe(host);
  window.OrionStarfield = { setEnabled, isEnabled: () => enabled };
  setEnabled(enabled);
})();
