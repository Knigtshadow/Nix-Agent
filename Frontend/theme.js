
/* =====================================================================
   AI ANIMATION THEMES — Default / Waveform / Cosmic Star
   Standalone canvas layers drawn behind the workbench. The Three.js
   scenes (hero orb, 3D HUD, ambient motes) are untouched; a theme only
   toggles an extra backdrop layer, so the 3D animation stays available.
   ===================================================================== */
(function () {
  'use strict';
  var KEY = 'nix.aiTheme';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function fit(cv) {
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var w = cv.clientWidth || cv.parentElement.clientWidth || window.innerWidth;
    var h = cv.clientHeight || cv.parentElement.clientHeight || window.innerHeight;
    if (!w || !h) return null;
    var bw = Math.round(w * dpr), bh = Math.round(h * dpr);
    if (cv.width !== bw || cv.height !== bh) { cv.width = bw; cv.height = bh; }
    var ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx: ctx, w: w, h: h };
  }

  /* ---------------------------------------------------------------- */
  /* Waveform — layered flowing audio-style waves + mirrored bars      */
  /* ---------------------------------------------------------------- */
  function WaveBackground(cv) {
    this.cv = cv;
    this.raf = 0;
    this.t0 = performance.now();
    this.energy = 0.55;
    this.target = 0.55;
    this._onResize = this._onResize.bind(this);
  }
  WaveBackground.prototype._onResize = function () { this.dims = fit(this.cv); };
  WaveBackground.prototype.start = function () {
    if (this.raf) return;
    this.dims = fit(this.cv);
    window.addEventListener('resize', this._onResize);
    if (reduce) { this.draw(0); return; }
    var self = this;
    (function loop() {
      self.raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      self.draw((performance.now() - self.t0) / 1000);
    })();
  };
  WaveBackground.prototype.stop = function () {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    window.removeEventListener('resize', this._onResize);
  };
  WaveBackground.prototype.setEnergy = function (v) { this.target = Math.max(0.2, Math.min(1, v || 0.55)); };
  WaveBackground.prototype.draw = function (t) {
    var d = this.dims || fit(this.cv); this.dims = d;
    if (!d) return;
    var ctx = d.ctx, w = d.w, h = d.h;
    this.energy += (this.target - this.energy) * 0.04;
    ctx.clearRect(0, 0, w, h);

    var mid = h * 0.5;
    // soft radial glow behind the waves
    var g = ctx.createRadialGradient(w * 0.5, mid, 0, w * 0.5, mid, Math.max(w, h) * 0.62);
    g.addColorStop(0, 'rgba(47,113,227,0.16)');
    g.addColorStop(0.45, 'rgba(47,113,227,0.05)');
    g.addColorStop(1, 'rgba(7,7,8,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);

    var waves = [
      { amp: 0.16, freq: 0.0052, speed: 0.55, a: 0.30, lw: 1.6, off: 0.0, col: '106,159,203' },
      { amp: 0.10, freq: 0.0088, speed: 0.85, a: 0.22, lw: 1.2, off: 1.9, col: '47,113,227' },
      { amp: 0.06, freq: 0.0135, speed: 1.25, a: 0.16, lw: 1.0, off: 3.7, col: '180,205,255' }
    ];
    for (var i = 0; i < waves.length; i++) {
      var wv = waves[i];
      ctx.beginPath();
      for (var x = 0; x <= w; x += 3) {
        var edge = Math.sin((x / w) * Math.PI);            // fade at the sides
        var y = mid
          + Math.sin(x * wv.freq + t * wv.speed + wv.off) * h * wv.amp * this.energy * edge
          + Math.sin(x * wv.freq * 2.7 - t * wv.speed * 0.6 + wv.off) * h * wv.amp * 0.34 * this.energy * edge;
        if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = 'rgba(' + wv.col + ',' + wv.a + ')';
      ctx.lineWidth = wv.lw;
      ctx.stroke();
    }

    // mirrored amplitude bars along the bottom, like a live voice meter
    var bars = Math.max(28, Math.min(96, Math.round(w / 18)));
    var bw = w / bars;
    for (var b = 0; b < bars; b++) {
      var p = b / bars;
      var env = Math.sin(p * Math.PI);
      var v = (0.35 + 0.65 * Math.abs(Math.sin(t * 1.6 + b * 0.55) * Math.cos(t * 0.7 + b * 0.21))) * env * this.energy;
      var bh = Math.max(1.5, v * h * 0.10);
      var x0 = b * bw + bw * 0.22, x1 = bw * 0.56;
      var grad = ctx.createLinearGradient(0, h - bh - 6, 0, h - 6);
      grad.addColorStop(0, 'rgba(106,159,203,0.30)');
      grad.addColorStop(1, 'rgba(47,113,227,0.05)');
      ctx.fillStyle = grad;
      ctx.fillRect(x0, h - bh - 6, x1, bh);
    }
  };

  /* ---------------------------------------------------------------- */
  /* Cosmic Star — drifting starfield, nebula, shooting stars          */
  /* ---------------------------------------------------------------- */
  function CosmicStars(cv) {
    this.cv = cv;
    this.raf = 0;
    this.stars = [];
    this.shots = [];
    this.t0 = performance.now();
    this._onResize = this._onResize.bind(this);
  }
  CosmicStars.prototype._seed = function () {
    var d = this.dims; if (!d) return;
    var n = Math.round(Math.min(260, Math.max(90, (d.w * d.h) / 9000)));
    this.stars = [];
    for (var i = 0; i < n; i++) {
      this.stars.push({
        x: Math.random() * d.w,
        y: Math.random() * d.h,
        z: 0.25 + Math.random() * 0.75,
        r: 0.35 + Math.random() * 1.15,
        tw: Math.random() * Math.PI * 2,
        sp: 0.15 + Math.random() * 0.55,
        hue: Math.random() < 0.22 ? 'rgba(147,197,253,' : (Math.random() < 0.5 ? 'rgba(255,255,255,' : 'rgba(196,181,253,')
      });
    }
  };
  CosmicStars.prototype._onResize = function () { this.dims = fit(this.cv); this._seed(); };
  CosmicStars.prototype.start = function () {
    if (this.raf) return;
    this.dims = fit(this.cv);
    this._seed();
    window.addEventListener('resize', this._onResize);
    if (reduce) { this.draw(0); return; }
    var self = this;
    (function loop() {
      self.raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      self.draw((performance.now() - self.t0) / 1000);
    })();
  };
  CosmicStars.prototype.stop = function () {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    window.removeEventListener('resize', this._onResize);
  };
  CosmicStars.prototype.draw = function (t) {
    var d = this.dims || fit(this.cv); this.dims = d;
    if (!d) return;
    var ctx = d.ctx, w = d.w, h = d.h;
    ctx.clearRect(0, 0, w, h);

    // nebula wash
    var g = ctx.createRadialGradient(w * 0.28, h * 0.30, 0, w * 0.28, h * 0.30, Math.max(w, h) * 0.85);
    g.addColorStop(0, 'rgba(47,113,227,0.16)');
    g.addColorStop(0.5, 'rgba(88,60,180,0.07)');
    g.addColorStop(1, 'rgba(7,7,8,0)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
    var g2 = ctx.createRadialGradient(w * 0.82, h * 0.72, 0, w * 0.82, h * 0.72, Math.max(w, h) * 0.7);
    g2.addColorStop(0, 'rgba(20,80,140,0.12)');
    g2.addColorStop(1, 'rgba(7,7,8,0)');
    ctx.fillStyle = g2; ctx.fillRect(0, 0, w, h);

    for (var i = 0; i < this.stars.length; i++) {
      var s = this.stars[i];
      s.y += s.sp * s.z * 0.35;
      s.x += Math.sin(t * 0.12 + i) * 0.06 * s.z;
      if (s.y > h + 2) { s.y = -2; s.x = Math.random() * w; }
      var tw = 0.45 + 0.55 * Math.abs(Math.sin(t * (0.7 + s.z) + s.tw));
      ctx.beginPath();
      ctx.fillStyle = s.hue + (0.18 + 0.55 * tw * s.z).toFixed(3) + ')';
      ctx.arc(s.x, s.y, s.r * (0.8 + 0.5 * s.z), 0, 6.2832);
      ctx.fill();
    }

    // occasional shooting star
    if (this.shots.length < 2 && Math.random() < 0.006) {
      this.shots.push({ x: Math.random() * w * 0.7, y: Math.random() * h * 0.4, vx: 220 + Math.random() * 200, vy: 90 + Math.random() * 80, life: 1 });
    }
    for (var k = this.shots.length - 1; k >= 0; k--) {
      var sh = this.shots[k];
      sh.x += sh.vx * 0.016; sh.y += sh.vy * 0.016; sh.life -= 0.014;
      if (sh.life <= 0 || sh.x > w + 80 || sh.y > h + 80) { this.shots.splice(k, 1); continue; }
      var tail = 70;
      var lg = ctx.createLinearGradient(sh.x, sh.y, sh.x - tail, sh.y - tail * 0.4);
      lg.addColorStop(0, 'rgba(255,255,255,' + (0.55 * sh.life).toFixed(3) + ')');
      lg.addColorStop(1, 'rgba(147,197,253,0)');
      ctx.strokeStyle = lg; ctx.lineWidth = 1.4;
      ctx.beginPath(); ctx.moveTo(sh.x, sh.y); ctx.lineTo(sh.x - tail, sh.y - tail * 0.4); ctx.stroke();
    }
  };

  /* ---------------------------------------------------------------- */
  var waveCv = document.getElementById('waveBg');
  var cosCv = document.getElementById('cosmicBg');
  var wave = waveCv ? new WaveBackground(waveCv) : null;
  var cosmic = cosCv ? new CosmicStars(cosCv) : null;
  var current = 'default';

  function applyAiTheme(name, persist) {
    var v = (name === 'waveform' || name === 'cosmic') ? name : 'default';
    current = v;
    document.body.setAttribute('data-ai-theme', v);
    if (wave) { v === 'waveform' ? wave.start() : wave.stop(); }
    if (cosmic) { v === 'cosmic' ? cosmic.start() : cosmic.stop(); }
    // Keep clean Antigravity dark backdrop (#0b0b0d / #111114) and crisp Nix SVG logo by default
    var amb = document.getElementById('ambientBg');
    if (amb) amb.style.display = (v === 'default') ? 'none' : '';
    var hud = document.getElementById('nix3dHud');
    if (hud) hud.style.display = 'none';
    var heroCv = document.getElementById('heroMark');
    if (heroCv) heroCv.style.display = 'none';
    var sel = document.getElementById('aiTheme');
    if (sel && sel.value !== v) sel.value = v;
    if (persist !== false) { try { localStorage.setItem(KEY, v); } catch (e) {} }
    return v;
  }

  // Live energy: the waveform reacts to agent activity.
  function themeEnergy(v) { if (wave) wave.setEnergy(v); }

  function boot() {
    var saved = 'default';
    try { saved = localStorage.getItem(KEY) || 'default'; } catch (e) {}
    try {
      var forced = new URLSearchParams(location.search).get('theme');
      if (forced) saved = forced;
    } catch (e) {}
    applyAiTheme(saved, false);
    var sel = document.getElementById('aiTheme');
    if (sel) sel.addEventListener('change', function () { applyAiTheme(sel.value, true); });
    // The workbench exposes setAgentAction for its 3D animation; mirror its
    // activity into the waveform so the backdrop breathes with the agent.
    if (typeof window.setAgentAction === 'function' && !window.setAgentAction.__themeWrapped) {
      var orig = window.setAgentAction;
      var wrapped = function () {
        var r = orig.apply(this, arguments);
        try {
          var act = arguments[0];
          themeEnergy(act === 'idle' ? 0.35 : (act === 'thinking' ? 0.8 : 1));
        } catch (e) {}
        return r;
      };
      wrapped.__themeWrapped = true;
      window.setAgentAction = wrapped;
    }
  }

  window.NixThemes = { apply: applyAiTheme, current: function () { return current; }, energy: themeEnergy };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
