/* =====================================================================
   ORION AGENT — HOLIDAY FROST & SEASONAL TOUCHES
   Pure Vanilla JS port of Antigravity Desktop's Holiday Frost renderer:
   - Procedural corner frost haze, crystal specks, recursive fractal
     ice-ferns (WDd), and corner rim arc driven by composer text length.
   - 34 swaying snowflakes (Mulberry32 PRNG), Float32Array accumulating
     snow drift ridge with 26px rounded corner drop-off, typing snow
     puffs, -8px ridge right-click menu, and hover "Hide snow x" pill.
   - Live Dark/Light theme switching via MutationObserver, prefers-
     reduced-motion support, and localStorage persistence under
     "jetski.seasonalTouches.enabled" (mirrored to "orion.seasonalTouches.enabled").
   ===================================================================== */
(function () {
  'use strict';

  const STORAGE_KEY_PRIMARY = 'jetski.seasonalTouches.enabled';
  const STORAGE_KEY_MIRROR = 'orion.seasonalTouches.enabled';
  const CHANGE_EVENT = 'orion:seasonal-touches-changed';

  // Exact scale constant from main.js (MDd = 175 * (1 + 0.36))
  const MAX_CORNER_SPAN = 175 * (1 + 0.36);

  // Exact palettes from Antigravity Desktop main.js (NDd, ODd, gEd, hEd)
  const FROST_DARK = {
    hazeRgb: '196,224,255',
    hazeAlpha0: 0.13,
    hazeAlpha1: 0.05,
    speckRgb: '230,242,255',
    speckAlphaScale: 1,
    fernRgb: '226,240,255',
    fernAlphaScale: 1,
    rimRgb: '235,246,255',
    rimAlpha: 0.42,
  };

  const FROST_LIGHT = {
    hazeRgb: '110,162,218',
    hazeAlpha0: 0.14,
    hazeAlpha1: 0.055,
    speckRgb: '74,128,188',
    speckAlphaScale: 0.85,
    fernRgb: '62,118,182',
    fernAlphaScale: 1.05,
    rimRgb: '92,152,216',
    rimAlpha: 0.42,
  };

  const SNOW_DARK = {
    flakeRgb: '255,255,255',
    flakeAlphaScale: 1,
    puffRgb: '255,255,255',
    puffAlphaScale: 0.85,
    driftTopRgba: 'rgba(255,255,255,0.98)',
    driftBottomRgba: 'rgba(206,224,246,0.95)',
  };

  const SNOW_LIGHT = {
    flakeRgb: '110,162,218',
    flakeAlphaScale: 0.85,
    puffRgb: '92,152,216',
    puffAlphaScale: 0.78,
    driftTopRgba: 'rgba(235,245,255,0.98)',
    driftBottomRgba: 'rgba(168,204,240,0.92)',
    driftStrokeRgba: 'rgba(92,152,216,0.38)',
  };

  const CLOSE_ICON_SVG =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M18 6L6 18M6 6l12 12"/></svg>';

  const VISIBILITY_OFF_SVG =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M17.94 17.94A10.94 10.94 0 0 1 12 20C7 20 2.73 16.11 1 12c.73-1.74 1.84-3.3 3.22-4.56"/>' +
    '<path d="M9.9 4.24A10.94 10.94 0 0 1 12 4c5 0 9.27 3.89 11 8a11.77 11.77 0 0 1-2.16 3.19"/>' +
    '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/>' +
    '<path d="M1 1l22 22"/></svg>';

  function clamp01(v) {
    return Math.max(0, Math.min(1, v));
  }

  // LDd: text-length driven frost growth target (1.0 when empty -> 0.06 at >=24 chars)
  function frostGrowTarget(charLen) {
    return 1 - Math.min(1, Math.max(0, charLen) / 24) * 0.94;
  }

  // PDd / iEd: Mulberry32 deterministic PRNG
  function mulberry32(seed) {
    let b = seed | 0;
    return function () {
      b = (b + 1831565813) | 0;
      let c = Math.imul(b ^ (b >>> 15), 1 | b);
      c ^= c + Math.imul(c ^ (c >>> 7), 61 | c);
      return ((c ^ (c >>> 14)) >>> 0) / 4294967296;
    };
  }

  // QDd: HiDPI canvas sizing
  function setupCanvas(canvas, width, height) {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(0, width);
    const h = Math.max(0, height);
    canvas.width = Math.max(1, Math.round(w * dpr));
    canvas.height = Math.max(1, Math.round(h * dpr));
    canvas.style.width = w + 'px';
    canvas.style.height = h + 'px';
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx;
  }

  // LRU caches RDd (specks) and SDd (ferns)
  const speckCache = new Map();
  const fernCache = new Map();

  function lruGet(map, key) {
    const val = map.get(key);
    if (val !== undefined) {
      map.delete(key);
      map.set(key, val);
    }
    return val;
  }

  function lruSet(map, key, val) {
    if (map.size >= 16) {
      const oldest = map.keys().next().value;
      if (oldest !== undefined) map.delete(oldest);
    }
    map.set(key, val);
  }

  // VDd: procedural corner specks + fern anchor geometry
  function getCornerGeometry(seed, scale, radius) {
    const baseKey = seed + ':' + scale.toFixed(3);
    let specks = lruGet(speckCache, baseKey);
    if (!specks) {
      const extent = 175 * scale;
      const rng = mulberry32(seed);
      const count = Math.round(1300 * scale);
      specks = [];
      for (let i = 0; i < count; i++) {
        const d = Math.pow(rng(), 1.7) * extent;
        const ang = (rng() * Math.PI) / 2;
        const p = rng();
        const big = rng() < 0.08;
        specks.push({
          x: Math.cos(ang) * d,
          y: Math.sin(ang) * d,
          d: d,
          baseAlpha: 0.05 + p * 0.3,
          size: big ? 1.4 : 0.8,
        });
      }
      lruSet(speckCache, baseKey, specks);
    }

    const fernKey = baseKey + ':' + radius.toFixed(1);
    let ferns = lruGet(fernCache, fernKey);
    if (!ferns) {
      const rng = mulberry32(seed + 99);
      const raw = [];
      for (let h = radius - 2; h < 150 * scale; h += 9 + rng() * 7) {
        raw.push({ x: h, y: 0, a: Math.PI / 2 + (rng() - 0.5) * 0.9, d: h });
      }
      for (let h = radius - 2; h < 84 * scale + 12; h += 9 + rng() * 7) {
        raw.push({ x: 0, y: h, a: (rng() - 0.5) * 0.9, d: h * 1.7 });
      }
      for (let h = 0; h < 2; h++) {
        const k = Math.PI + ((h + 0.5) / 2) * (Math.PI / 2);
        raw.push({
          x: radius + Math.cos(k) * radius,
          y: radius + Math.sin(k) * radius,
          a: k + Math.PI + (rng() - 0.5) * 0.4,
          d: 30 * scale,
        });
      }
      ferns = raw.map(function (m, idx) {
        const near = 1 - clamp01(m.d / (150 * scale));
        const len =
          (5 + 24 * Math.pow(near, 1.3)) *
          Math.pow(scale, 0.5) *
          (0.6 + rng() * 0.7);
        return {
          seed: seed * 13 + idx * 101,
          x: m.x,
          y: m.y,
          a: m.a,
          len: len,
          near: near,
          baseAlpha: 0.1 + 0.3 * near,
        };
      });
      lruSet(fernCache, fernKey, ferns);
    }

    return { specks: specks, ferns: ferns };
  }

  // WDd: recursive fractal ice-fern branch renderer
  function drawFern(ctx, seed, x0, y0, angle, len, depth, alpha, progress) {
    if (progress <= 0 || len < 2.5) return;
    const rng = mulberry32(seed);
    const steps = Math.max(3, Math.round(len / 4.5));
    const stepLen = len / steps;
    let qx = x0;
    let qy = y0;
    let a = angle;

    for (let d = 1; d <= steps; d++) {
      a += (rng() - 0.5) * 0.16;
      const t = d / steps;
      const v = (d - 1) / steps;
      const w = rng();
      const c = rng();
      const nx = qx + Math.cos(a) * stepLen;
      const ny = qy + Math.sin(a) * stepLen;

      if (v < progress) {
        const seg = clamp01((progress - v) * steps);
        ctx.globalAlpha = clamp01(alpha * (1 - t * 0.7));
        ctx.lineWidth = Math.max(0.45, (1.05 - depth * 0.28) * (1 - t * 0.45));
        ctx.beginPath();
        ctx.moveTo(qx, qy);
        ctx.lineTo(qx + (nx - qx) * seg, qy + (ny - qy) * seg);
        ctx.stroke();

        if ((depth < 1 || (depth < 2 && len > 13)) && d < steps && seg >= 1) {
          const subLen = len * 0.36 * (1 - t * 0.8) * (0.7 + w * 0.6);
          const subProg = clamp01(((progress - t) / (1 - t + 0.001)) * 1.15);
          const subSeed = (seed * 31 + d * 7) % 2147483000;
          drawFern(ctx, subSeed + 1, nx, ny, a + 0.95, subLen, depth + 1, alpha * 0.8, subProg);
          drawFern(ctx, subSeed + 2, nx, ny, a - 0.95, subLen * (0.6 + c * 0.6), depth + 1, alpha * 0.8, subProg);
        }
      }

      qx = nx;
      qy = ny;
    }
  }

  // XDd: single corner frost renderer (radial haze + crystal specks + ferns + rim arc)
  function drawCorner(ctx, ox, oy, sx, sy, scale, seed, grow, radius, palette) {
    const n = 175 * scale * (0.25 + 0.75 * grow);
    if (n <= 1) return;
    const r = Math.max(1, Math.min(radius, n));
    const geom = getCornerGeometry(seed, scale, r);

    ctx.save();
    ctx.translate(ox, oy);
    ctx.scale(sx, sy);

    const haze = ctx.createRadialGradient(0, 0, 0, 0, 0, n);
    haze.addColorStop(0, 'rgba(' + palette.hazeRgb + ',' + palette.hazeAlpha0 * grow + ')');
    haze.addColorStop(0.45, 'rgba(' + palette.hazeRgb + ',' + palette.hazeAlpha1 * grow + ')');
    haze.addColorStop(1, 'rgba(' + palette.hazeRgb + ',0)');
    ctx.fillStyle = haze;
    ctx.fillRect(0, 0, n, n);

    const maxSpeckAlpha = 0.35 * palette.speckAlphaScale * grow;
    if (maxSpeckAlpha > 0.002) {
      const buckets = Array.from({ length: 8 }, function () {
        return [];
      });
      for (let i = 0; i < geom.specks.length; i++) {
        const sp = geom.specks[i];
        if (sp.d > n) continue;
        const bIdx = Math.min(
          7,
          Math.floor((((1 - sp.d / n) * sp.baseAlpha * palette.speckAlphaScale * grow) / maxSpeckAlpha) * 8)
        );
        buckets[bIdx].push(sp);
      }
      ctx.fillStyle = 'rgb(' + palette.speckRgb + ')';
      for (let b = 0; b < 8; b++) {
        const list = buckets[b];
        if (list.length === 0) continue;
        ctx.globalAlpha = clamp01(((b + 0.5) / 8) * maxSpeckAlpha);
        for (let j = 0; j < list.length; j++) {
          const sp = list[j];
          ctx.fillRect(sp.x, sp.y, sp.size, sp.size);
        }
      }
    }

    ctx.strokeStyle = 'rgb(' + palette.fernRgb + ')';
    for (let i = 0; i < geom.ferns.length; i++) {
      const fern = geom.ferns[i];
      drawFern(
        ctx,
        fern.seed,
        fern.x,
        fern.y,
        fern.a,
        fern.len,
        0,
        fern.baseAlpha * palette.fernAlphaScale,
        clamp01(grow * 1.7 - (1 - fern.near) * 0.7)
      );
    }

    ctx.globalAlpha = 1;
    const rim = ctx.createRadialGradient(0, 0, 0, 0, 0, n * 0.9);
    rim.addColorStop(0, 'rgba(' + palette.rimRgb + ',' + palette.rimAlpha * grow + ')');
    rim.addColorStop(1, 'rgba(' + palette.rimRgb + ',0)');
    ctx.strokeStyle = rim;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(n, 0.5);
    ctx.lineTo(r, 0.5);
    ctx.arc(r, r, Math.max(0.5, r - 0.5), -Math.PI / 2, Math.PI, true);
    ctx.lineTo(0.5, n);
    ctx.stroke();

    ctx.restore();
  }

  // YDd: full frost pass (top-right primary corner + bottom-left secondary corner)
  function renderFrost(opts) {
    const ctx = opts.ctx;
    const width = opts.width;
    const height = opts.height;
    const grow = opts.grow;
    const topRightRadius = opts.topRightRadius != null ? opts.topRightRadius : 20;
    const bottomLeftRadius = opts.bottomLeftRadius != null ? opts.bottomLeftRadius : 20;
    const palette = opts.palette || FROST_DARK;

    ctx.clearRect(0, 0, width, height);
    if (grow < 0.01 || width <= 0 || height <= 0) return;
    const k = width <= 0 ? 0 : Math.min(1, (width * 0.92) / MAX_CORNER_SPAN);
    if (k <= 0) return;

    drawCorner(ctx, width, 0, -1, 1, k, 7, grow, topRightRadius, palette);
    drawCorner(ctx, 0, height, 1, -1, 0.36 * k, 23, grow, bottomLeftRadius, palette);
  }

  // ZDd: parse computed border radius
  function parseCornerRadius(style, prop) {
    const v = Number.parseFloat(style[prop]);
    return Number.isFinite(v) && v > 0 ? v : 20;
  }

  // jEd: snowfall + accumulating snow drift ridge + typing snow puffs simulation
  function createSnowSim() {
    const rng = mulberry32(5); // iEd
    const flakes = [];
    const puffs = [];
    let width = 0;
    let height = 0;
    let ridge = { x: 0, y: 0, w: 0 };
    let heights = new Float32Array(0);
    let cornerDrop = new Float32Array(0);
    let pathDirty = true;
    let cachedPath = null;
    let cachedGrad = null;
    let cachedGradCtx = null;
    let cachedGradPalette = null;
    let cachedGradY = -1;

    function resetFlake(flake, fromTop) {
      flake.x = rng() * width;
      flake.y = fromTop ? -4 : rng() * Math.max(1, ridge.y);
      flake.vy = 13 + rng() * 16;
      flake.r = 0.6 + rng();
      flake.a = 0.35 + rng() * 0.5;
      flake.sw = 0.6 + rng() * 1.2;
      flake.ph = rng() * 6.28;
      return flake;
    }

    return {
      resize: function (w, h, r) {
        width = w;
        height = h;
        ridge = r;
        const len = Math.max(2, Math.round(ridge.w));
        if (len !== heights.length) {
          heights = new Float32Array(len);
          cornerDrop = new Float32Array(len);
          for (let i = 0; i < len; i++) {
            const edgeDist = Math.min(i, len - 1 - i);
            heights[i] =
              Math.max(
                0.3,
                1.6 +
                  1.1 * Math.sin(i * 0.045 + 1) +
                  0.7 * Math.sin(i * 0.13 + 4) +
                  0.4 * Math.sin(i * 0.31)
              ) * clamp01((edgeDist - 16) / 22);
            if (edgeDist >= 26) {
              cornerDrop[i] = 0;
            } else {
              const dx = 26 - edgeDist;
              cornerDrop[i] = 26 - Math.sqrt(Math.max(0, 676 - dx * dx));
            }
          }
        }
        pathDirty = true;
        if (flakes.length === 0 && width > 0 && height > 0) {
          for (let i = 0; i < 34; i++) {
            flakes.push(resetFlake({ x: 0, y: 0, vy: 0, r: 0, a: 0, sw: 0, ph: 0 }, false));
          }
        }
      },

      puff: function (count, retainFactor) {
        const len = heights.length;
        if (len <= 24) return;
        for (let i = 0; i < len; i++) {
          heights[i] *= retainFactor;
        }
        pathDirty = true;
        for (let i = 0; i < count; i++) {
          const idx = 12 + Math.floor(rng() * (len - 24));
          puffs.push({
            x: ridge.x + idx,
            y: ridge.y + cornerDrop[idx] - 2,
            vx: (rng() - 0.5) * 46,
            vy: -(8 + rng() * 30),
            life: 0,
            max: 0.7 + rng() * 0.6,
            r: 0.7 + rng() * 0.9,
          });
        }
      },

      hasActivePuffs: function () {
        return puffs.length > 0;
      },

      stepAndDraw: function (ctx, timeSec, dt, palette) {
        const len = heights.length;
        ctx.clearRect(0, 0, width, height);
        if (width <= 0 || height <= 0 || len <= 32) return;

        if (dt > 0) {
          ctx.fillStyle = 'rgb(' + palette.flakeRgb + ')';
          for (let i = 0; i < flakes.length; i++) {
            const fl = flakes[i];
            const prevY = fl.y;
            fl.y += fl.vy * dt;
            fl.x += Math.sin(timeSec * fl.sw + fl.ph) * 7 * dt;

            const col = Math.round(fl.x - ridge.x);
            if (col > 8 && col < len - 8) {
              const surfaceY = ridge.y + cornerDrop[col] - heights[col];
              if (prevY < surfaceY && fl.y >= surfaceY) {
                let changed = false;
                for (let d = -5; d <= 5; d++) {
                  const idx = col + d;
                  if (idx >= 0 && idx < len) {
                    const cap = 5.5 * clamp01((Math.min(idx, len - 1 - idx) - 16) / 22);
                    const nextH = Math.min(cap, heights[idx] + 0.3 * fl.r * Math.exp((-d * d) / 8));
                    if (nextH > heights[idx]) {
                      heights[idx] = nextH;
                      changed = true;
                    }
                  }
                }
                if (changed) pathDirty = true;
                resetFlake(fl, true);
                continue;
              }
            }

            if (fl.y > height + 4) {
              resetFlake(fl, true);
            }

            const alpha =
              fl.a *
              palette.flakeAlphaScale *
              clamp01(fl.y / 22) *
              (fl.y > ridge.y + 4 ? clamp01(1 - (fl.y - (ridge.y + 4)) / 18) : 1);

            if (alpha > 0.01) {
              ctx.globalAlpha = clamp01(alpha);
              ctx.beginPath();
              ctx.arc(fl.x, fl.y, fl.r, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }

        if (puffs.length > 0) {
          ctx.fillStyle = 'rgb(' + palette.puffRgb + ')';
          for (let i = puffs.length - 1; i >= 0; i--) {
            const pf = puffs[i];
            pf.life += dt;
            if (pf.life > pf.max) {
              puffs.splice(i, 1);
            } else {
              pf.vy += 70 * dt;
              pf.x += pf.vx * dt;
              pf.y += pf.vy * dt;
              ctx.globalAlpha = clamp01(palette.puffAlphaScale * (1 - pf.life / pf.max));
              ctx.beginPath();
              ctx.arc(pf.x, pf.y, pf.r, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }

        ctx.globalAlpha = 1;

        if (pathDirty || !cachedPath) {
          const path = new Path2D();
          path.moveTo(ridge.x + 16, ridge.y + cornerDrop[16] + 0.6);
          for (let w = 16; w < len - 16; w++) {
            path.lineTo(ridge.x + w, ridge.y + cornerDrop[w] - heights[w]);
          }
          for (let w = len - 16 - 1; w >= 16; w--) {
            path.lineTo(ridge.x + w, ridge.y + cornerDrop[w] + 0.6);
          }
          path.closePath();
          cachedPath = path;
          pathDirty = false;
        }

        if (
          !cachedGrad ||
          cachedGradCtx !== ctx ||
          cachedGradPalette !== palette ||
          cachedGradY !== ridge.y
        ) {
          const grad = ctx.createLinearGradient(0, ridge.y - 6, 0, ridge.y + 3);
          grad.addColorStop(0, palette.driftTopRgba);
          grad.addColorStop(1, palette.driftBottomRgba);
          cachedGrad = grad;
          cachedGradCtx = ctx;
          cachedGradPalette = palette;
          cachedGradY = ridge.y;
        }

        ctx.fillStyle = cachedGrad;
        ctx.fill(cachedPath);
        if (palette.driftStrokeRgba) {
          ctx.strokeStyle = palette.driftStrokeRgba;
          ctx.lineWidth = 0.75;
          ctx.stroke(cachedPath);
        }
      },
    };
  }

  // Theme & motion state
  function getThemeMode() {
    return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
  }

  const reducedMotionMql =
    typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)')
      : null;

  function isReducedMotion() {
    return !!(reducedMotionMql && reducedMotionMql.matches);
  }

  // Persistence: primary "jetski.seasonalTouches.enabled", mirrored to "orion.seasonalTouches.enabled"
  function readEnabled() {
    try {
      const primary = localStorage.getItem(STORAGE_KEY_PRIMARY);
      if (primary !== null) {
        const on = primary !== 'false';
        localStorage.setItem(STORAGE_KEY_MIRROR, on ? 'true' : 'false');
        return on;
      }
      const mirror = localStorage.getItem(STORAGE_KEY_MIRROR);
      if (mirror !== null) {
        const on = mirror !== 'false';
        localStorage.setItem(STORAGE_KEY_PRIMARY, on ? 'true' : 'false');
        return on;
      }
      localStorage.setItem(STORAGE_KEY_PRIMARY, 'true');
      localStorage.setItem(STORAGE_KEY_MIRROR, 'true');
      return true;
    } catch (_) {
      return true;
    }
  }

  function writeEnabled(on) {
    const val = on ? 'true' : 'false';
    try {
      localStorage.setItem(STORAGE_KEY_PRIMARY, val);
      localStorage.setItem(STORAGE_KEY_MIRROR, val);
    } catch (_) {}
  }

  // Shared context menu singleton for ridge right-click
  let activeMenu = null;

  function closeContextMenu() {
    if (!activeMenu) return;
    activeMenu.remove();
    activeMenu = null;
  }

  function openContextMenu(clientX, clientY, onHide) {
    closeContextMenu();
    const menu = document.createElement('div');
    menu.className = 'hf-context-menu';
    menu.setAttribute('role', 'menu');

    const item = document.createElement('button');
    item.type = 'button';
    item.className = 'hf-context-item';
    item.setAttribute('role', 'menuitem');
    item.setAttribute('data-testid', 'hide-seasonal-touches-menu-item');
    item.innerHTML = VISIBILITY_OFF_SVG + '<span>Hide Seasonal Touches</span>';
    item.addEventListener('click', function (ev) {
      ev.stopPropagation();
      closeContextMenu();
      onHide();
    });

    menu.appendChild(item);
    document.body.appendChild(menu);

    const rect = menu.getBoundingClientRect();
    const maxX = Math.max(8, window.innerWidth - rect.width - 8);
    const maxY = Math.max(8, window.innerHeight - rect.height - 8);
    menu.style.left = Math.min(Math.max(8, clientX), maxX) + 'px';
    menu.style.top = Math.min(Math.max(8, clientY), maxY) + 'px';

    activeMenu = menu;
  }

  document.addEventListener('pointerdown', function (ev) {
    if (activeMenu && !activeMenu.contains(ev.target)) {
      closeContextMenu();
    }
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && activeMenu) {
      closeContextMenu();
    }
  });
  window.addEventListener('blur', closeContextMenu);

  // Per-composer controller (Frost Overlay + Snowfall/Drift Overlay)
  const controllers = new Map();

  function mountComposer(composerEl) {
    if (!composerEl || controllers.has(composerEl)) return;

    const getTextarea = function () {
      return composerEl.querySelector('textarea');
    };
    const getTextLength = function () {
      const ta = getTextarea();
      return ta && typeof ta.value === 'string' ? ta.value.length : 0;
    };

    const subscribers = new Set();
    let lastKnownLen = getTextLength();

    const notifyLength = function () {
      const len = getTextLength();
      if (len !== lastKnownLen) {
        lastKnownLen = len;
        subscribers.forEach(function (fn) {
          fn(len);
        });
      }
    };

    const onComposerInput = function () {
      notifyLength();
    };
    const onComposerKeyOrClick = function () {
      // Catch programmatic ta.value = '' after Enter or Send button click
      Promise.resolve().then(notifyLength);
    };

    composerEl.addEventListener('input', onComposerInput, true);
    composerEl.addEventListener('change', onComposerInput, true);
    composerEl.addEventListener('keydown', onComposerKeyOrClick, true);
    composerEl.addEventListener('click', onComposerKeyOrClick, true);

    const subscribeTextLength = function (fn) {
      subscribers.add(fn);
      return function () {
        subscribers.delete(fn);
      };
    };

    // ---- 1. Holiday Frost Corner Overlay (fEd) ----
    const frostHost = document.createElement('div');
    frostHost.setAttribute('aria-hidden', 'true');
    frostHost.setAttribute('data-testid', 'holiday-frost-overlay');
    frostHost.className = 'hf-frost-overlay';

    const frostCanvas = document.createElement('canvas');
    frostCanvas.className = 'hf-frost-canvas';
    frostHost.appendChild(frostCanvas);
    composerEl.appendChild(frostHost);

    let frostCtx = null;
    let frostW = 0;
    let frostH = 0;
    let trRadius = 20;
    let blRadius = 20;
    let targetGrow = frostGrowTarget(getTextLength());
    let currentGrow = isReducedMotion() ? 1 : 0;
    let frostRaf = 0;
    let frostPrevTs = 0;
    let destroyed = false;

    function getFrostPalette() {
      return getThemeMode() === 'light' ? FROST_LIGHT : FROST_DARK;
    }

    function drawFrostFrame() {
      if (!frostCtx || frostW <= 0 || frostH <= 0) return;
      renderFrost({
        ctx: frostCtx,
        width: frostW,
        height: frostH,
        grow: isReducedMotion() ? 1 : currentGrow,
        topRightRadius: trRadius,
        bottomLeftRadius: blRadius,
        palette: getFrostPalette(),
      });
    }

    function syncReducedFrostOpacity() {
      frostCanvas.style.opacity = targetGrow.toFixed(3);
    }

    function stopFrostRaf() {
      if (frostRaf !== 0) {
        window.cancelAnimationFrame(frostRaf);
        frostRaf = 0;
      }
      frostPrevTs = 0;
    }

    function stepFrost(ts) {
      frostRaf = 0;
      if (destroyed || document.hidden) {
        frostPrevTs = 0;
        return;
      }
      const dt = frostPrevTs > 0 ? Math.min(0.05, (ts - frostPrevTs) / 1000) : 0.016;
      frostPrevTs = ts;
      const diff = targetGrow - currentGrow;
      if (Math.abs(diff) > 0.003) {
        currentGrow += diff * Math.min(1, dt * (diff > 0 ? 1.1 : 3.4));
        drawFrostFrame();
        frostRaf = window.requestAnimationFrame(stepFrost);
      } else {
        if (currentGrow !== targetGrow) {
          currentGrow = targetGrow;
          drawFrostFrame();
        }
        frostPrevTs = 0;
      }
    }

    function scheduleFrostRaf() {
      if (destroyed || isReducedMotion() || document.hidden) return;
      if (frostRaf === 0 && Math.abs(targetGrow - currentGrow) > 0.003) {
        frostPrevTs = 0;
        frostRaf = window.requestAnimationFrame(stepFrost);
      }
    }

    function resizeFrost() {
      const w = frostHost.clientWidth || composerEl.clientWidth;
      const h = frostHost.clientHeight || composerEl.clientHeight;
      if (w <= 0 || h <= 0) return;
      const cs = window.getComputedStyle(composerEl);
      trRadius = parseCornerRadius(cs, 'borderTopRightRadius');
      blRadius = parseCornerRadius(cs, 'borderBottomLeftRadius');
      frostW = w;
      frostH = h;
      frostCtx = setupCanvas(frostCanvas, frostW, frostH);
      drawFrostFrame();
      scheduleFrostRaf();
    }

    function applyFrostMotionMode() {
      if (isReducedMotion()) {
        stopFrostRaf();
        frostCanvas.style.transition = 'opacity 220ms ease';
        syncReducedFrostOpacity();
        drawFrostFrame();
      } else {
        frostCanvas.style.transition = '';
        frostCanvas.style.opacity = '1';
        drawFrostFrame();
        scheduleFrostRaf();
      }
    }

    const unsubFrostLen = subscribeTextLength(function (len) {
      const nextTarget = frostGrowTarget(len);
      if (nextTarget !== targetGrow) {
        targetGrow = nextTarget;
        if (isReducedMotion()) {
          syncReducedFrostOpacity();
        } else {
          scheduleFrostRaf();
        }
      }
    });

    // ---- 2. Snowfall + Drift Ridge + Puffs + Dismiss Pill (mEd) ----
    const snowHost = document.createElement('div');
    snowHost.setAttribute('data-testid', 'holiday-snow-overlay');
    snowHost.className = 'hf-snow-overlay';

    const snowCanvas = document.createElement('canvas');
    snowCanvas.setAttribute('aria-hidden', 'true');
    snowCanvas.className = 'hf-snow-canvas';
    snowHost.appendChild(snowCanvas);

    const ridgeHit = document.createElement('div');
    ridgeHit.setAttribute('data-testid', 'holiday-snow-ridge-hit');
    ridgeHit.className = 'hf-snow-ridge-hit';
    ridgeHit.addEventListener('contextmenu', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      openContextMenu(ev.clientX, ev.clientY, function () {
        setEnabled(false);
      });
    });
    snowHost.appendChild(ridgeHit);

    const dismissBtn = document.createElement('button');
    dismissBtn.type = 'button';
    dismissBtn.className = 'hf-dismiss-btn';
    dismissBtn.setAttribute('data-testid', 'holiday-frost-dismiss-button');
    dismissBtn.setAttribute('aria-label', 'Hide Seasonal Touches');
    dismissBtn.setAttribute('title', 'Hide Seasonal Touches');
    dismissBtn.setAttribute('data-tooltip', 'Hide Seasonal Touches');
    dismissBtn.innerHTML = '<span>Hide snow</span>' + CLOSE_ICON_SVG;
    dismissBtn.addEventListener('click', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      setEnabled(false);
    });
    snowHost.appendChild(dismissBtn);

    composerEl.appendChild(snowHost);

    const sim = createSnowSim();
    let snowCtx = null;
    let snowRaf = 0;
    let snowPrevTs = 0;
    let snowLastFrameTs = 0;
    let snowHostWidth = 0;
    let isIntersecting = true;
    let prevTextLen = getTextLength();
    let lastPuffMs = 0;

    function getSnowPalette() {
      return getThemeMode() === 'light' ? SNOW_LIGHT : SNOW_DARK;
    }

    function drawStaticSnow() {
      if (snowCtx) {
        sim.stepAndDraw(snowCtx, 0, 0, getSnowPalette());
      }
    }

    function stopSnowRaf() {
      if (snowRaf !== 0) {
        window.cancelAnimationFrame(snowRaf);
        snowRaf = 0;
      }
      snowLastFrameTs = 0;
      snowPrevTs = 0;
    }

    function stepSnow(ts) {
      snowRaf = 0;
      if (destroyed || document.hidden || !isIntersecting) {
        snowLastFrameTs = 0;
        snowPrevTs = 0;
        return;
      }
      if (!(!sim.hasActivePuffs() && snowLastFrameTs > 0 && ts - snowLastFrameTs < 33)) {
        const dt = snowPrevTs > 0 ? Math.min(0.05, (ts - snowPrevTs) / 1000) : 0.016;
        snowLastFrameTs = snowPrevTs = ts;
        if (snowCtx) {
          sim.stepAndDraw(snowCtx, ts / 1000, dt, getSnowPalette());
        }
      }
      snowRaf = window.requestAnimationFrame(stepSnow);
    }

    function startSnowRaf() {
      if (destroyed || isReducedMotion() || document.hidden || !isIntersecting || snowRaf !== 0) {
        return;
      }
      snowLastFrameTs = 0;
      snowPrevTs = 0;
      snowRaf = window.requestAnimationFrame(stepSnow);
    }

    function resizeSnow() {
      const w = snowHost.clientWidth || composerEl.clientWidth;
      if (w <= 0 || w === snowHostWidth) return;
      snowHostWidth = w;
      const canvasW = w + 32;
      snowCanvas.style.left = '-16px';
      snowCanvas.style.top = '-101px';
      snowCtx = setupCanvas(snowCanvas, canvasW, 124);
      sim.resize(canvasW, 124, { x: 11, y: 96, w: w + 10 });
      if (isReducedMotion()) {
        drawStaticSnow();
      } else {
        // Draw initial drift immediately so first paint is never blank
        drawStaticSnow();
        startSnowRaf();
      }
    }

    const unsubSnowLen = subscribeTextLength(function (len) {
      if (!isReducedMotion() && !document.hidden && isIntersecting) {
        const now = performance.now();
        if (len === 0 && prevTextLen >= 2) {
          sim.puff(22, 0.04);
        } else if (len > 0 && now - lastPuffMs > 90) {
          lastPuffMs = now;
          sim.puff(5, 0.74);
        }
      }
      prevTextLen = len;
    });

    // Hover detection for "Hide snow x" pill (exact bounds from mEd)
    let hoverRaf = 0;
    let pointerX = -1;
    let pointerY = -1;

    function setDismissVisible(vis) {
      dismissBtn.classList.toggle('is-visible', !!vis);
    }

    function onPointerMove(ev) {
      if (ev.buttons !== 0 || !isIntersecting || document.hidden) return;
      pointerX = ev.clientX;
      pointerY = ev.clientY;
      if (hoverRaf === 0) {
        hoverRaf = window.requestAnimationFrame(function () {
          hoverRaf = 0;
          if (destroyed || !isIntersecting || document.hidden) {
            setDismissVisible(false);
            return;
          }
          const rect = snowHost.getBoundingClientRect();
          const inside =
            rect.width > 0 &&
            pointerX >= rect.left - 16 &&
            pointerX <= rect.right + 16 &&
            pointerY >= rect.top - 5 - 96 &&
            pointerY <= rect.bottom;
          setDismissVisible(inside);
        });
      }
    }

    function onPointerClear() {
      if (hoverRaf !== 0) {
        window.cancelAnimationFrame(hoverRaf);
        hoverRaf = 0;
      }
      setDismissVisible(false);
    }

    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('blur', onPointerClear);
    document.documentElement.addEventListener('pointerleave', onPointerClear);

    const onVisibility = function () {
      if (document.hidden) {
        stopFrostRaf();
        stopSnowRaf();
      } else {
        scheduleFrostRaf();
        startSnowRaf();
      }
    };
    document.addEventListener('visibilitychange', onVisibility);

    const ro = new ResizeObserver(function () {
      resizeFrost();
      resizeSnow();
    });
    ro.observe(composerEl);

    const io = new IntersectionObserver(
      function (entries) {
        const last = entries[entries.length - 1];
        isIntersecting = last ? last.isIntersecting : false;
        if (isIntersecting) {
          resizeFrost();
          resizeSnow();
          startSnowRaf();
        } else {
          stopSnowRaf();
          setDismissVisible(false);
        }
      },
      { rootMargin: '120px' }
    );
    io.observe(snowHost);

    // Initial layout & paint
    applyFrostMotionMode();
    resizeFrost();
    resizeSnow();

    controllers.set(composerEl, {
      redrawTheme: function () {
        drawFrostFrame();
        if (isReducedMotion()) {
          drawStaticSnow();
        }
      },
      refreshMotion: function () {
        applyFrostMotionMode();
        if (isReducedMotion()) {
          stopSnowRaf();
          drawStaticSnow();
        } else {
          startSnowRaf();
        }
      },
      destroy: function () {
        destroyed = true;
        stopFrostRaf();
        stopSnowRaf();
        if (hoverRaf !== 0) {
          window.cancelAnimationFrame(hoverRaf);
          hoverRaf = 0;
        }
        ro.disconnect();
        io.disconnect();
        unsubFrostLen();
        unsubSnowLen();
        composerEl.removeEventListener('input', onComposerInput, true);
        composerEl.removeEventListener('change', onComposerInput, true);
        composerEl.removeEventListener('keydown', onComposerKeyOrClick, true);
        composerEl.removeEventListener('click', onComposerKeyOrClick, true);
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('blur', onPointerClear);
        document.documentElement.removeEventListener('pointerleave', onPointerClear);
        document.removeEventListener('visibilitychange', onVisibility);
        frostHost.remove();
        snowHost.remove();
      },
    });
  }

  let enabled = readEnabled();

  function applyDocumentDataset() {
    try {
      document.documentElement.dataset.seasonalTouches = enabled ? 'on' : 'off';
    } catch (_) {}
  }

  function purgeAllOverlays() {
    document.querySelectorAll('.hf-frost-overlay, .hf-snow-overlay').forEach(function (el) {
      el.remove();
    });
  }

  function syncSettingsUI() {
    const btn = document.getElementById('seasonalTouchesToggle');
    if (!btn) return;
    btn.classList.toggle('off', !enabled);
    btn.setAttribute('role', 'switch');
    btn.setAttribute('aria-checked', enabled ? 'true' : 'false');
  }

  function mountAll() {
    if (!enabled) return;
    document.querySelectorAll('.composer').forEach(function (el) {
      mountComposer(el);
    });
  }

  function unmountAll() {
    closeContextMenu();
    controllers.forEach(function (ctrl) {
      ctrl.destroy();
    });
    controllers.clear();
    purgeAllOverlays();
  }

  function setEnabled(next) {
    const nextBool = !!next;
    enabled = nextBool;
    applyDocumentDataset();
    writeEnabled(enabled);
    if (enabled) {
      mountAll();
    } else {
      unmountAll();
    }
    syncSettingsUI();
    try {
      window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: { enabled: enabled } }));
    } catch (_) {}
  }

  function toggle() {
    setEnabled(!enabled);
    return enabled;
  }

  function refresh() {
    applyDocumentDataset();
    syncSettingsUI();
    if (enabled) {
      mountAll();
      controllers.forEach(function (ctrl) {
        ctrl.redrawTheme();
        ctrl.refreshMotion();
      });
    } else {
      unmountAll();
    }
    return enabled;
  }

  // Apply initial dataset attribute immediately before first paint
  applyDocumentDataset();

  // Live theme observer (dark <-> light)
  const themeObserver = new MutationObserver(function () {
    controllers.forEach(function (ctrl) {
      ctrl.redrawTheme();
    });
  });
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme'],
  });

  // Live prefers-reduced-motion observer
  if (reducedMotionMql) {
    const onMotionChange = function () {
      controllers.forEach(function (ctrl) {
        ctrl.refreshMotion();
      });
    };
    if (typeof reducedMotionMql.addEventListener === 'function') {
      reducedMotionMql.addEventListener('change', onMotionChange);
    } else if (typeof reducedMotionMql.addListener === 'function') {
      reducedMotionMql.addListener(onMotionChange);
    }
  }

  // Expose public API for Settings toggle binding in app.js
  window.OrionHolidayFrost = {
    isEnabled: function () {
      return enabled;
    },
    setEnabled: setEnabled,
    toggle: toggle,
    refresh: refresh,
    mountAll: mountAll,
    unmountAll: unmountAll,
    syncSettingsUI: syncSettingsUI,
  };

  function boot() {
    applyDocumentDataset();
    syncSettingsUI();
    if (enabled) {
      mountAll();
    } else {
      unmountAll();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
