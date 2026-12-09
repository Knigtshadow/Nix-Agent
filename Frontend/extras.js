/* =====================================================================
   NIX AGENT — ANTIGRAVITY SHELL BRIDGE & SAFE EXTRAS
   ===================================================================== */

function initNixCognitiveUI() {
  // Intentionally a safe no-op: non-Antigravity floating cognitive FAB & drawer removed.
  return;
}

(function () {
  'use strict';

  initNixCognitiveUI();

  // Keep lightweight NixCharacterEngine stub for backward compatibility
  if (!window.NixCharacterEngine) {
    window.NixCharacterEngine = {
      setAgent: function (name) {
        if (window.ambientScene && typeof window.ambientScene.setAIContext === 'function') {
          try { window.ambientScene.setAIContext({ agent: String(name || 'nix').toLowerCase() }); } catch (_e) {}
        }
      }
    };
  }

  // Tablet / touch keyboard guard
  document.addEventListener('pointerdown', function (e) {
    var t = e.target;
    var isEditable = t && (t.tagName === 'TEXTAREA' || t.tagName === 'INPUT' || t.isContentEditable);
    if (!isEditable && document.activeElement && (document.activeElement.tagName === 'TEXTAREA' || document.activeElement.tagName === 'INPUT')) {
      if (!t.closest('.composer')) document.activeElement.blur();
    }
  }, { passive: true });

  // Exact Antigravity 18px Material Rounded SVGs (viewBox="0 -960 960 960")
  var AGY_PATHS = {
    search: 'M781.69-136.92L530.46-388.16q-30,24.77-69,38.77t-80.69,14q-102.46,0-173.54-71.08T136.16-580t71.08-173.54t173.54-71.08t173.54,71.08T625.38-580q0,42.85-14.38,81.85t-38.38,67.85L823.84-179.08l-42.15,42.15ZM380.77-395.38q77.31,0 130.96-53.65T565.39-580T511.73-710.96T380.77-764.62T249.81-710.96T196.15-580t53.65,130.96t130.96,53.65Z',
    more: 'M480-189.23q-24.75,0-42.37-17.62T420-249.23t17.62-42.37T480-309.23t42.37,17.62T540-249.23t-17.62,42.37T480-189.23ZM480-420q-24.75,0-42.37-17.62T420-480t17.62-42.37T480-540t42.37,17.62T540-480t-17.62,42.37T480-420Zm0-230.77q-24.75,0-42.37-17.62T420-710.77t17.62-42.37T480-770.77t42.37,17.62T540-710.77t-17.62,42.37T480-650.77Z',
    review: 'M510-530h60v-80h80v-60H570v-80H510v80H430v60h80v80ZM430-370H650v-60H430v60ZM332.31-220Q302-220 281-241t-21-51.31V-827.69Q260-858 281-879t51.31-21H610L820-690v397.69Q820-262 799-241t-51.31,21H332.31Zm0-60H747.69q4.62,0 8.46-3.85t3.85-8.46V-660L580-840H332.31q-4.62,0-8.46,3.85T320-827.69v535.38q0,4.62 3.85,8.46t8.46,3.85Zm-160,220Q142-60 121-81t-21-51.31V-660h60v527.69q0,4.62 3.85,8.46t8.46,3.85H580v60H172.31Z',
    files: 'M330-250H630v-60H330v60Zm0-160H630v-60H330v60ZM252.31-100Q222-100 201-121t-21-51.31V-787.69Q180-818 201-839t51.31-21H570L780-650v477.69Q780-142 759-121t-51.31,21H252.31ZM540-620V-800H252.31q-4.62,0-8.46,3.85T240-787.69v615.38q0,4.62 3.85,8.46t8.46,3.85H707.69q4.62,0 8.46-3.85t3.85-8.46V-620H540Z',
    terminal: 'M384-349.85l42.15-42.77L338.77-480l87-87l-42.15-42.77L253.85-480L384-349.85Zm192,0L706.15-480L576-610.15l-42.15,42.77L621.23-480l-87.38,87.38L576-349.85ZM212.31-140Q182-140 161-161t-21-51.31V-747.69Q140-778 161-799t51.31-21H747.69Q778-820 799-799t21,51.31v535.38Q820-182 799-161t-51.31,21H212.31Zm0-60H747.69q4.62,0 8.46-3.85t3.85-8.46V-747.69q0-4.62-3.85-8.46T747.69-760H212.31q-4.62,0-8.46,3.85T200-747.69v535.38q0,4.62 3.85,8.46t8.46,3.85Z',
    browser: 'M332.5-129.96q-69.35-29.96-120.96-81.58T129.96-332.5T100-480.31t29.96-147.5t81.58-120.65T332.5-830.04T480.31-860t147.5,29.96t120.65,81.58t81.58,120.65T860-480.31T830.04-332.5T748.46-211.54T627.81-129.96T480.31-100T332.5-129.96ZM480-160.85q30.62-40.62 51.54-81.92t34.08-90.31H394.38q13.92,50.54 34.46,91.85T480-160.85Zm-77.46-11q-23-33-41.31-75.04t-28.46-86.19H197.08q31.69,62.31 85,104.69t120.46,56.54Zm154.92,0Q624.61-186 677.92-228.38t85-104.69H627.23q-12.08,44.54-30.39,86.58t-39.39,74.65ZM171.92-393.08H320.62q-3.77-22.31-5.46-43.73T313.46-480t1.69-43.19t5.46-43.73H171.92q-5.77,20.38-8.85,42.38T160-480t3.08,44.54t8.85,42.38Zm208.69,0H579.39q3.77-22.31 5.46-43.35T586.54-480t-1.69-43.58t-5.46-43.35H380.61q-3.77,22.31-5.46,43.35T373.46-480t1.69,43.58t5.46,43.35Zm258.77,0H788.08q5.77-20.38 8.85-42.38T800-480t-3.08-44.54t-8.85-42.38H639.38q3.77,22.31 5.46,43.73T646.54-480t-1.69,43.19t-5.46,43.73ZM627.23-626.92H762.92Q730.85-690 678.5-731.62T557.46-788.54q23,34.92 40.92,76.39t28.85,85.23Zm-232.85,0H565.62q-13.92-50.15-35.04-92.42T480-799.15q-29.46,37.54-50.58,79.81t-35.04,92.42Zm-197.31,0H332.77q10.92-43.77 28.85-85.23t40.92-76.39q-69.08,15.31-121.23,57.12t-84.23,104.5Z',
    sideq: 'M240-400h320v-60H240v60Zm0-120h480v-60H240v60Zm0-120h480v-60H240v60ZM100-100v-687.69Q100-818 121-839t51.31-21h615.38Q818-860 839-839t21,51.31v455.38Q860-302 839-281t-51.31,21H260L100-100Zm135.38-220H787.69q4.62,0 8.46-3.85t3.85-8.46v-455.38q0-4.62-3.85-8.46T787.69-800H172.31q-4.62,0-8.46,3.85T160-787.69v542.31L235.38-320Z',
    plugins: 'M350-140H212.31Q182-140 161-161t-21-51.31V-350q44-4 74-33.5T244-456q0-43-30-72.5T140-562v-145.69Q140-738 161-759t51.31-21H360q6-45 36.5-72.5T468-880q41,0 71.5,27.5T576-780h131.69Q738-780 759-759t21,51.31V-576q45,6 72.5,36.5T880-468q0,41-27.5,71.5T780-360v147.69Q780-182 759-161t-51.31,21H562q-4-44-33.5-74T456-244q-43,0-72.5,30T350-140Zm-150-60h98.46q17.23-47.69 57.54-75.85T456-304q59.69,0 100,28.15T613.54-200H707.69q4.62,0 8.46-3.85t3.85-8.46V-412h48q21.54,0 36.77-15.23T820-464q0-21.54-15.23-36.77T768-516h-48v-191.69q0-4.62-3.85-8.46T707.69-720H516v-48q0-21.54-15.23-36.77T464-820q-21.54,0-36.77,15.23T412-768v48H212.31q-4.62,0-8.46,3.85T200-707.69V-612q47.69,17.23 75.85,57.54T304-456q0,59.69-28.15,100T200-298.46V-200Z'
  };

  function setMaterialSvg(svg, key, size) {
    if (!svg || !AGY_PATHS[key] || svg.getAttribute('viewBox') === '0 -960 960 960') return;
    svg.setAttribute('viewBox', '0 -960 960 960');
    svg.setAttribute('width', String(size || 18));
    svg.setAttribute('height', String(size || 18));
    svg.setAttribute('fill', 'currentColor');
    svg.classList.add('agy-ico');
    svg.innerHTML = '<path d="' + AGY_PATHS[key] + '"/>';
  }

  function upgradeOverviewIcons(root) {
    if (!root) return;
    var sIco = root.querySelector('.ov-search-bar svg');
    if (sIco) setMaterialSvg(sIco, 'search', 16);
    var mIco = root.querySelector('#ovMoreBtn svg');
    if (mIco) setMaterialSvg(mIco, 'more', 18);
    var map = [
      ['.ov-row[data-t="review"] svg', 'review'],
      ['.ov-row[data-t="files"] svg', 'files'],
      ['.ov-row[data-dock="terminal"] svg', 'terminal'],
      ['.ov-row[data-dock="browser"] svg', 'browser'],
      ['.ov-row[data-t="sideq"] svg', 'sideq'],
      ['.ov-row[data-t="plugins"] svg', 'plugins']
    ];
    for (var i = 0; i < map.length; i++) {
      var el = root.querySelector(map[i][0]);
      if (el) setMaterialSvg(el, map[i][1], 18);
    }
  }

  function initShellBridge() {
    var art = document.getElementById('art');
    var artBody = document.getElementById('artBody');
    var ovBtn = document.getElementById('overviewCardToggle');
    var artToggle = document.getElementById('artToggle');
    var abArtTabs = document.getElementById('abArtTabs');

    if (artBody) {
      upgradeOverviewIcons(artBody);
      new MutationObserver(function () {
        upgradeOverviewIcons(artBody);
      }).observe(artBody, { childList: true, subtree: true });
    }

    if (ovBtn && art) {
      var syncOvBtn = function () {
        var open = art.classList.contains('on');
        ovBtn.setAttribute('aria-pressed', String(open));
        ovBtn.classList.toggle('on', open);
      };
      syncOvBtn();
      new MutationObserver(syncOvBtn).observe(art, { attributes: true, attributeFilter: ['class'] });
      ovBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        if (artToggle) {
          artToggle.click();
        } else {
          art.classList.toggle('on');
        }
        if (art.classList.contains('on')) {
          var ovTab = document.querySelector('#artTabs button[data-t="overview"]');
          if (ovTab) ovTab.click();
        }
        syncOvBtn();
      });
    }

    if (abArtTabs) {
      abArtTabs.addEventListener('click', function (e) {
        var closeX = e.target.closest('.ab-tab-x');
        if (closeX) {
          e.stopPropagation();
          var btn = closeX.closest('button');
          if (!btn) return;
          if (btn.getAttribute('data-t') === 'overview') {
            if (artToggle && art && art.classList.contains('on')) artToggle.click();
            return;
          }
          btn.style.display = 'none';
          var ov = abArtTabs.querySelector('button[data-t="overview"]');
          if (ov) ov.click();
          return;
        }
        var tabBtn = e.target.closest('button');
        if (!tabBtn) return;
        abArtTabs.querySelectorAll('button').forEach(function (b) { b.classList.toggle('on', b === tabBtn); });
        var t = tabBtn.getAttribute('data-t');
        var d = tabBtn.getAttribute('data-dock');
        if (t) {
          var targetT = document.querySelector('#artTabs button[data-t="' + t + '"]');
          if (targetT) targetT.click();
        } else if (d) {
          var targetD = document.querySelector('#artTabs button[data-dock="' + d + '"]');
          if (targetD) targetD.click();
        }
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initShellBridge);
  } else {
    initShellBridge();
  }

  /* =====================================================================
     SHARED HELPERS FOR ANTIGRAVITY LIVE HUBS (Browser, Swarm, Plugins)
     ===================================================================== */
  function _esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
  async function _req(method, url, body) {
    var opts = { method: method, headers: {} };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    var r = await fetch(url, opts);
    var txt = await r.text();
    var data = {};
    try { data = txt ? JSON.parse(txt) : {}; } catch (_e) { data = { raw: txt }; }
    if (!r.ok) {
      var err = new Error(data.error || data.detail || ('HTTP ' + r.status));
      err.status = r.status;
      err.data = data;
      throw err;
    }
    return data;
  }
  function _toast(msg) {
    if (typeof window.toast === 'function') window.toast(msg);
  }
  function _isVisible(el) {
    if (!el || !el.isConnected || document.hidden) return false;
    var r = el.getBoundingClientRect();
    return r.width > 10 && r.height > 10;
  }
  function _normalizeUrl(raw) {
    var s = String(raw || '').trim();
    if (!s) return '';
    if (/^(https?:|about:|data:)/i.test(s)) return s;
    if (/^[a-z0-9.-]+\.[a-z]{2,}(\/|$|\?)/i.test(s) || /^localhost(:\d+)?(\/|$)/i.test(s) || /^127\.0\.0\.1(:\d+)?(\/|$)/i.test(s)) {
      return 'https://' + s;
    }
    return 'https://www.google.com/search?q=' + encodeURIComponent(s);
  }

  /* =====================================================================
     1. UNIFIED LIVE INTERACTIVE ANTIGRAVITY BROWSER UI
        window.mountLiveBrowser(container)
     ===================================================================== */
  window.mountLiveBrowser = function mountLiveBrowser(container) {
    if (!container) return null;
    if (container._agyBrowserCtrl) {
      container._agyBrowserCtrl.refresh();
      return container._agyBrowserCtrl;
    }

    var state = {
      mode: 'live', // 'live' (Playwright Chromium) | 'local' (iframe)
      tabs: [],
      activeTabId: null,
      url: '',
      title: 'New Tab',
      loading: false,
      available: true,
      viewport: { width: 1280, height: 800 },
      frameBusy: false,
      scrollTimer: null,
      scrollDx: 0,
      scrollDy: 0
    };

    container.innerHTML =
      '<div class="agy-browser-shell">' +
        '<div class="agy-browser-tabs" data-br-tabs></div>' +
        '<div class="agy-browser-toolbar">' +
          '<button type="button" class="agy-br-ico-btn" data-br-act="back" title="Back" aria-label="Back">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M294.92-450L522.77-222.15L480-180L180-480L480-780l42.77,42.15L294.92-510H780v60H294.92Z"/></svg>' +
          '</button>' +
          '<button type="button" class="agy-br-ico-btn" data-br-act="forward" title="Forward" aria-label="Forward">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M665.08-450H180v-60H665.08L437.23-737.85L480-780L780-480L480-180l-42.77-42.15L665.08-450Z"/></svg>' +
          '</button>' +
          '<button type="button" class="agy-br-ico-btn" data-br-act="reload" title="Reload" aria-label="Reload">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M480-180q-125 0-212.5-87.5T180-480q0-125 87.5-212.5T480-780q71 0 131.5 31.5T712-662v-118h60v220H552v-60h128q-34-48-86-74t-114-26q-100 0-170 70t-70 170q0 100 70 170t170 70q77 0 139-44t87-116h63q-28 97-108 158.5T480-180Z"/></svg>' +
          '</button>' +
          '<div class="agy-browser-url">' +
            '<span class="agy-browser-url-tune" title="Site settings" aria-hidden="true">' +
              '<svg viewBox="0 -960 960 960" width="15" height="15" fill="currentColor"><path d="M440-120v-240h80v80h320v80H520v80h-80Zm-320-80v-80h240v80H120Zm160-160v-80H120v-80h160v-80h80v240h-80Zm160-80v-80h400v80H440Zm160-160v-240h80v80h160v80H680v80h-80Zm-480-80v-80h400v80H120Z"/></svg>' +
            '</span>' +
            '<input type="text" data-br-url placeholder="www.google.com" autocomplete="off" spellcheck="false" />' +
          '</div>' +
          '<button type="button" class="agy-br-ico-btn" data-br-downloads title="Downloads" aria-label="Downloads">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M480-320 280-520l56-58 104 104v-326h80v326l104-104 56 58-200 200ZM240-160q-33 0-56.5-23.5T160-240v-120h80v120h480v-120h80v120q0 33-23.5 56.5T720-160H240Z"/></svg>' +
          '</button>' +
          '<button type="button" class="agy-br-ico-btn" data-br-mode title="Inspect / Switch Live Chromium & Local Frame" aria-label="Inspect / Mode">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M480-360q50 0 85-35t35-85q0-50-35-85t-85-35q-50 0-85 35t-35 85q0 50 35 85t85 35Zm0 280q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q134 0 227-93t93-227q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93Z"/></svg>' +
          '</button>' +
          '<button type="button" class="agy-br-ico-btn" data-br-capture title="Add screenshot to conversation" aria-label="Add screenshot to conversation">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M480-260q75 0 127.5-52.5T660-440q0-75-52.5-127.5T480-620q-75 0-127.5 52.5T300-440q0 75 52.5 127.5T480-260Zm0-80q-42 0-71-29t-29-71q0-42 29-71t71-29q42 0 71 29t29 71q0 42-29 71t-71 29ZM160-120q-33 0-56.5-23.5T80-200v-480q0-33 23.5-56.5T160-760h126l74-80h240l74 80h126q33 0 56.5 23.5T880-680v480q0 33-23.5 56.5T800-120H160Zm0-80h640v-480H638l-73-80H395l-73 80H160v480Z"/></svg>' +
          '</button>' +
          '<button type="button" class="agy-br-ico-btn" data-br-ext title="Open in external browser" aria-label="Open in external browser">' +
            '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M200-120q-33 0-56.5-23.5T120-200v-560q0-33 23.5-56.5T200-840h280v80H200v560h560v-280h80v280q0 33-23.5 56.5T760-120H200Zm188-212-56-56 372-372H560v-80h280v280h-80v-144L388-332Z"/></svg>' +
          '</button>' +
        '</div>' +
        '<div class="agy-browser-body">' +
          '<div class="agy-browser-stage">' +
            '<div class="agy-browser-viewport" data-br-viewport>' +
              '<img data-br-img alt="Live Chromium viewport" tabindex="0" draggable="false" style="cursor:pointer" />' +
              '<iframe data-br-iframe title="Local Browser Frame" sandbox="allow-scripts allow-forms allow-same-origin allow-popups" style="display:none;background:#111318"></iframe>' +
              '<div class="agy-browser-fallback" data-br-fallback style="display:none"></div>' +
            '</div>' +
          '</div>' +
          '<div class="agy-browser-rail" aria-label="Browser Side Rail">' +
            '<button type="button" class="agy-rail-btn agy-rail-google" data-br-rail="google" title="Open Google (https://www.google.com)" aria-label="Open Google">' +
              '<svg viewBox="0 0 24 24" width="16" height="16"><path fill="#4285F4" d="M21.35 11.1h-9.18v2.92h5.27c-.23 1.24-.92 2.29-1.97 2.99v2.48h3.19c1.87-1.72 2.95-4.25 2.95-7.25 0-.7-.06-1.38-.26-1.14z"/><path fill="#34A853" d="M12.17 21c2.66 0 4.89-.88 6.52-2.39l-3.19-2.48c-.88.59-2.01.94-3.33.94-2.56 0-4.73-1.73-5.51-4.05H3.37v2.56C5 18.81 8.33 21 12.17 21z"/><path fill="#FBBC05" d="M6.66 13.02c-.2-.59-.31-1.22-.31-1.87s.11-1.28.31-1.87V6.72H3.37A8.99 8.99 0 0 0 2.4 11.15c0 1.45.35 2.82.97 4.03l3.29-2.16z"/><path fill="#EA4335" d="M12.17 5.23c1.45 0 2.75.5 3.77 1.48l2.83-2.83C17.05 2.27 14.83 1.3 12.17 1.3 8.33 1.3 5 3.49 3.37 6.72l3.29 2.56c.78-2.32 2.95-4.05 5.51-4.05z"/></svg>' +
            '</button>' +
            '<button type="button" class="agy-rail-btn" data-br-rail="annotate" title="Annotate / Capture screenshot to chat" aria-label="Annotate screenshot">' +
              '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M200-200h57l391-391-57-57-391 391v57Zm-80 80v-170l528-527q12-11 26.5-17t30.5-6q16 0 31 6t26 18l55 56q12 11 17.5 26t5.5 30q0 16-5.5 30.5T817-647L290-120H120Zm640-584-56-56 56 56Zm-141 85-28-29 57 57-29-28Z"/></svg>' +
            '</button>' +
            '<span class="agy-rail-spacer"></span>' +
            '<button type="button" class="agy-rail-btn" data-br-rail="settings" title="Browser Settings" aria-label="Browser Settings">' +
              '<svg viewBox="0 -960 960 960" width="16" height="16" fill="currentColor"><path d="M387.69-100L372.46-221.85q-16.08-5.38-32.96-15.08t-30.19-20.77L196.46-210L104.16-370l97.61-73.77q-1.38-8.92-1.96-17.92t-0.58-17.92q0-8.54 0.58-17.35t1.96-19.27L104.16-590l92.31-159.23l112.46,47.31q14.46-11.46 30.89-20.96t32.27-15.27L387.69-860H572.31l15.23,122.23q18,6.54 32.58,15.27t29.42,20.58l114-47.31L855.84-590l-99.15,74.92q2.15,9.69 2.35,18.12T759.23-480q0,8.15-0.38,16.58t-2.77,19.27L854.46-370L762.15-210L649.54-258.08q-14.85,11.85-30.31,20.96t-31.69,14.88L572.31-100H387.69ZM440-160h78.62L533-267.15q30.62-8 55.96-22.73t48.88-37.88L737.23-286l39.38-68l-86.77-65.38q5-15.54 6.81-30.46T698.46-480q0-15.62-1.81-30.15t-6.81-29.69L777.38-606L738-674L637.46-631.62q-20.08-21.46-48.12-37.92t-56.73-23.31L520-800H440.62L427.38-693.23q-30.62,7.23-56.54,22.15t-49.46,38.46L222-674l-39.38,68L269-541.62q-5,14.23-7,29.62t-2,32.38Q260-464 262-449t6.62,29.62l-86,65.38L222-286l99-42q22.77,23.38 48.69,38.31T427-266.77L440-160Zm40.46-200q49.92,0 84.96-35.04T600.46-480t-35.04-84.96T480.46-600q-50.54,0-85.27,35.04T360.46-480t34.73,84.96T480.46-360Z"/></svg>' +
            '</button>' +
          '</div>' +
        '</div>' +
        '<div class="agy-browser-status">' +
          '<span data-br-status-l>Ready</span>' +
          '<span data-br-status-r>1280×800 · Live Chromium</span>' +
        '</div>' +
      '</div>';

    var tabsEl = container.querySelector('[data-br-tabs]');
    var urlInp = container.querySelector('[data-br-url]');
    var modeBtn = container.querySelector('[data-br-mode]');
    var capBtn = container.querySelector('[data-br-capture]');
    var dlBtn = container.querySelector('[data-br-downloads]');
    var extBtn = container.querySelector('[data-br-ext]');
    var imgEl = container.querySelector('[data-br-img]');
    var iframeEl = container.querySelector('[data-br-iframe]');
    var fbEl = container.querySelector('[data-br-fallback]');
    var stL = container.querySelector('[data-br-status-l]');
    var stR = container.querySelector('[data-br-status-r]');

    function _tabFavicon(u) {
      try {
        if (u && /^https?:\/\//i.test(u)) {
          var host = new URL(u).hostname;
          if (host) {
            return '<img class="agy-tab-fav" src="https://www.google.com/s2/favicons?sz=32&domain=' + encodeURIComponent(host) + '" alt="" onerror="this.style.display=\'none\'" />';
          }
        }
      } catch (_e) {}
      return '<svg class="agy-tab-fav" viewBox="0 -960 960 960" width="13" height="13" fill="currentColor"><path d="M480-80q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Z"/></svg>';
    }

    function renderTabs() {
      var list = state.tabs || [];
      if (!list.length) {
        list = [{ id: state.activeTabId || 'default', title: state.title || 'New Tab', url: state.url || '' }];
      }
      var html = list.map(function (t) {
        var tid = t.id || t.tab_id || '';
        var on = tid === state.activeTabId || list.length === 1;
        var label = (t.title || t.url || 'New Tab').replace(/^https?:\/\//i, '').slice(0, 24);
        return '<div class="agy-browser-tab' + (on ? ' active on' : '') + '" data-tab-id="' + _esc(tid) + '">' +
          _tabFavicon(t.url || (on ? state.url : '')) +
          '<span class="agy-tab-lbl">' + _esc(label || 'New Tab') + '</span>' +
          '<span class="tab-close" data-tab-close="' + _esc(tid) + '" title="Close tab">&times;</span>' +
        '</div>';
      }).join('');
      html += '<button type="button" class="agy-br-tab-add" data-tab-new title="New tab" aria-label="New tab">+</button>';
      tabsEl.innerHTML = html;
    }

    function showFallback(msg) {
      fbEl.style.display = 'flex';
      fbEl.innerHTML =
        '<div style="font-weight:600;color:#f1f2f4">Live Chromium Unavailable</div>' +
        '<div style="max-width:340px;color:#9ca3af;font-size:12px">' + _esc(msg || 'Playwright Chromium is not active yet. Enter a URL above or switch to Local Frame.') + '</div>' +
        '<div style="display:flex;gap:8px;margin-top:4px">' +
          '<button type="button" class="agy-hub-btn primary" data-fb-retry>Retry Live</button>' +
          '<button type="button" class="agy-hub-btn" data-fb-local>Switch to Local Frame</button>' +
        '</div>';
      var rBtn = fbEl.querySelector('[data-fb-retry]');
      var lBtn = fbEl.querySelector('[data-fb-local]');
      if (rBtn) rBtn.onclick = function () { fbEl.style.display = 'none'; fetchState(true); };
      if (lBtn) lBtn.onclick = function () { setMode('local'); };
    }

    function setMode(m) {
      state.mode = m === 'local' ? 'local' : 'live';
      if (modeBtn) modeBtn.title = state.mode === 'live' ? 'Live Chromium (click for Local Frame)' : 'Local Frame (click for Live Chromium)';
      imgEl.style.display = state.mode === 'live' ? 'block' : 'none';
      iframeEl.style.display = state.mode === 'local' ? 'block' : 'none';
      if (state.mode === 'local') {
        fbEl.style.display = 'none';
        if (state.url && iframeEl.src !== state.url) {
          iframeEl.src = state.url;
        }
      } else {
        refreshFrame();
      }
      updateStatus();
    }

    function updateStatus() {
      var vp = state.viewport || { width: 1280, height: 800 };
      stL.textContent = state.loading ? ('Loading ' + (state.url || '…')) : (state.url || 'Ready');
      stR.textContent = (vp.width || 1280) + '×' + (vp.height || 800) + ' · ' + (state.mode === 'live' ? 'Live Chromium' : 'Local Frame');
    }

    async function fetchTabs() {
      try {
        var d = await _req('GET', '/api/browser/live/tabs');
        if (Array.isArray(d.tabs)) state.tabs = d.tabs;
        if (d.active_tab_id) state.activeTabId = d.active_tab_id;
        renderTabs();
      } catch (_e) {}
    }

    async function fetchState(forceFrame) {
      if (!_isVisible(container) && !forceFrame) return;
      try {
        var qs = state.activeTabId ? ('?tab_id=' + encodeURIComponent(state.activeTabId)) : '';
        var d = await _req('GET', '/api/browser/live/state' + qs);
        state.available = d.available !== false;
        if (Array.isArray(d.tabs)) state.tabs = d.tabs;
        if (d.active_tab_id) state.activeTabId = d.active_tab_id;
        if (typeof d.url === 'string') {
          state.url = d.url;
          if (document.activeElement !== urlInp) urlInp.value = d.url;
        }
        if (typeof d.title === 'string') state.title = d.title;
        state.loading = !!d.loading;
        if (d.viewport && d.viewport.width) state.viewport = d.viewport;
        renderTabs();
        updateStatus();
        if (!state.available && state.mode === 'live') {
          showFallback(d.error || 'Playwright Chromium engine is unavailable.');
        } else if (forceFrame && state.mode === 'live') {
          refreshFrame();
        }
      } catch (_e) {
        updateStatus();
      }
    }

    function refreshFrame() {
      if (state.mode !== 'live' || !_isVisible(container) || state.frameBusy) return;
      state.frameBusy = true;
      var q = '?quality=72&t=' + Date.now();
      if (state.activeTabId) q += '&tab_id=' + encodeURIComponent(state.activeTabId);
      var probe = new Image();
      probe.onload = function () {
        state.frameBusy = false;
        fbEl.style.display = 'none';
        imgEl.src = probe.src;
      };
      probe.onerror = function () {
        state.frameBusy = false;
        if (!imgEl.getAttribute('src')) {
          showFallback('No live browser frame yet. Enter a URL above to launch Chromium or switch to Local Frame.');
        }
      };
      probe.src = '/api/browser/live/frame' + q;
    }

    async function navigateTo(raw) {
      var url = _normalizeUrl(raw);
      if (!url) return;
      state.url = url;
      urlInp.value = url;
      if (state.mode === 'local') {
        iframeEl.src = url;
        updateStatus();
        return;
      }
      state.loading = true;
      updateStatus();
      try {
        var d = await _req('POST', '/api/browser/live/navigate', { url: url, tab_id: state.activeTabId || undefined });
        if (d && d.tab_id) state.activeTabId = d.tab_id;
        state.loading = false;
        fbEl.style.display = 'none';
        await fetchState(true);
        setTimeout(refreshFrame, 350);
      } catch (err) {
        state.loading = false;
        showFallback(err.message || 'Navigation failed');
      }
    }

    async function sendAction(kind, params) {
      if (state.mode !== 'live') return;
      try {
        await _req('POST', '/api/browser/live/action', {
          kind: kind,
          params: params || {},
          tab_id: state.activeTabId || undefined
        });
        setTimeout(refreshFrame, 140);
      } catch (_e) {}
    }

    function mapCoords(e) {
      var rect = imgEl.getBoundingClientRect();
      var vpW = (state.viewport && state.viewport.width) || imgEl.naturalWidth || 1280;
      var vpH = (state.viewport && state.viewport.height) || imgEl.naturalHeight || 800;
      var scale = Math.min(rect.width / vpW, rect.height / vpH);
      var drawW = vpW * scale;
      var drawH = vpH * scale;
      var offX = rect.left + (rect.width - drawW) / 2;
      var offY = rect.top + (rect.height - drawH) / 2;
      var x = Math.round(((e.clientX - offX) / drawW) * vpW);
      var y = Math.round(((e.clientY - offY) / drawH) * vpH);
      return {
        x: Math.max(0, Math.min(vpW, x)),
        y: Math.max(0, Math.min(vpH, y))
      };
    }

    // Event bindings
    tabsEl.addEventListener('click', async function (e) {
      var closeEl = e.target.closest('[data-tab-close]');
      if (closeEl) {
        e.stopPropagation();
        var cid = closeEl.getAttribute('data-tab-close');
        try { await _req('DELETE', '/api/browser/live/tabs/' + encodeURIComponent(cid)); } catch (_e) {}
        await fetchState(true);
        return;
      }
      if (e.target.closest('[data-tab-new]')) {
        try {
          var created = await _req('POST', '/api/browser/live/tabs', { url: 'about:blank' });
          if (created && (created.id || created.tab_id)) state.activeTabId = created.id || created.tab_id;
        } catch (_e) {}
        await fetchState(true);
        return;
      }
      var tabEl = e.target.closest('[data-tab-id]');
      if (tabEl) {
        state.activeTabId = tabEl.getAttribute('data-tab-id');
        renderTabs();
        await fetchState(true);
      }
    });

    container.querySelectorAll('[data-br-act]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var act = btn.getAttribute('data-br-act');
        if (state.mode === 'local') {
          if (act === 'reload' && iframeEl.src) iframeEl.src = iframeEl.src;
          return;
        }
        sendAction(act, {});
      });
    });

    urlInp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        navigateTo(urlInp.value);
      }
    });

    modeBtn.addEventListener('click', function () {
      setMode(state.mode === 'live' ? 'local' : 'live');
    });

    if (dlBtn) {
      dlBtn.addEventListener('click', function () {
        _toast('No browser downloads yet');
      });
    }

    if (extBtn) {
      extBtn.addEventListener('click', function () {
        var target = _normalizeUrl(urlInp.value || state.url || 'https://www.google.com');
        if (target) window.open(target, '_blank', 'noopener');
      });
    }

    async function captureScreenshotToChat() {
      capBtn.disabled = true;
      try {
        var cid = (window.state && window.state.cid) || 'default';
        var res = await _req('POST', '/api/browser/live/capture', { cid: cid, tab_id: state.activeTabId || undefined });
        if (res && res.path) {
          if (typeof window.addContextFile === 'function') {
            window.addContextFile(res.path);
          } else if (window.state && Array.isArray(window.state.contextFiles)) {
            window.state.contextFiles.push(res.path);
          }
          _toast('Screenshot attached to conversation');
        } else {
          _toast('Screenshot captured');
        }
      } catch (err) {
        _toast('Capture failed: ' + (err.message || 'error'));
      } finally {
        capBtn.disabled = false;
      }
    }

    capBtn.addEventListener('click', captureScreenshotToChat);

    container.querySelectorAll('[data-br-rail]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var act = btn.getAttribute('data-br-rail');
        if (act === 'google') {
          navigateTo('https://www.google.com');
        } else if (act === 'annotate') {
          captureScreenshotToChat();
        } else if (act === 'settings') {
          if (typeof window.show === 'function') window.show('settings');
          setTimeout(function () {
            var bTab = document.querySelector('#page-settings [data-stab="browser"], #page-settings [data-sec="browser"]');
            if (bTab) bTab.click();
          }, 60);
        }
      });
    });

    imgEl.addEventListener('click', function (e) {
      imgEl.focus();
      var pt = mapCoords(e);
      sendAction('click', { x: pt.x, y: pt.y, button: e.button === 2 ? 'right' : 'left' });
    });

    imgEl.addEventListener('dblclick', function (e) {
      var pt = mapCoords(e);
      sendAction('dblclick', { x: pt.x, y: pt.y });
    });

    imgEl.addEventListener('wheel', function (e) {
      if (state.mode !== 'live') return;
      e.preventDefault();
      state.scrollDx += Math.round(e.deltaX);
      state.scrollDy += Math.round(e.deltaY);
      if (!state.scrollTimer) {
        state.scrollTimer = setTimeout(function () {
          var dx = state.scrollDx, dy = state.scrollDy;
          state.scrollDx = 0; state.scrollDy = 0; state.scrollTimer = null;
          sendAction('scroll', { dx: dx, dy: dy });
        }, 120);
      }
    }, { passive: false });

    imgEl.addEventListener('keydown', function (e) {
      if (state.mode !== 'live') return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      var special = ['Enter', 'Backspace', 'Tab', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Delete', 'Home', 'End', 'PageUp', 'PageDown'];
      if (special.indexOf(e.key) >= 0) {
        e.preventDefault();
        sendAction('press', { key: e.key });
      } else if (e.key && e.key.length === 1) {
        e.preventDefault();
        sendAction('type', { text: e.key });
      }
    });

    var frameInterval = setInterval(function () {
      if (!container.isConnected) { clearInterval(frameInterval); return; }
      if (state.mode === 'live' && _isVisible(container)) refreshFrame();
    }, 750);

    var stateInterval = setInterval(function () {
      if (!container.isConnected) { clearInterval(stateInterval); return; }
      if (_isVisible(container)) fetchState(false);
    }, 2600);

    var onSse = function () {
      if (container.isConnected && _isVisible(container)) fetchState(true);
    };
    window.addEventListener('nix:browser-sse', onSse);

    var ctrl = {
      refresh: function () { fetchState(true); },
      navigate: navigateTo,
      destroy: function () {
        clearInterval(frameInterval);
        clearInterval(stateInterval);
        window.removeEventListener('nix:browser-sse', onSse);
      }
    };
    container._agyBrowserCtrl = ctrl;
    fetchTabs();
    fetchState(true);
    return ctrl;
  };

  /* =====================================================================
     2. UNIFIED LIVE ANTIGRAVITY SWARM UI
        window.mountSwarmBoard(container)
     ===================================================================== */
  window.mountSwarmBoard = function mountSwarmBoard(container) {
    if (!container) return null;
    if (container._agySwarmCtrl) {
      container._agySwarmCtrl.refresh();
      return container._agySwarmCtrl;
    }

    var state = {
      swarms: [],
      activeId: ''
    };

    container.innerHTML =
      '<div class="agy-swarm-shell">' +
        '<div class="agy-swarm-subtabs" style="justify-content:space-between;gap:8px;padding:6px 10px">' +
          '<div style="display:flex;align-items:center;gap:6px;min-width:0">' +
            '<select class="agy-hub-sel" data-sw-select style="max-width:220px"></select>' +
            '<button type="button" class="agy-hub-btn primary sm" data-sw-new>+ New Swarm</button>' +
          '</div>' +
        '</div>' +
        '<div data-sw-create-form style="display:none;padding:8px 12px;background:#14151b;border-bottom:1px solid rgba(255,255,255,.08);gap:8px;align-items:center;flex:none">' +
          '<input class="agy-hub-inp" data-sw-new-title placeholder="Swarm goal / title…" style="flex:1" />' +
          '<button type="button" class="agy-hub-btn primary sm" data-sw-create-go>Create</button>' +
          '<button type="button" class="agy-hub-btn sm" data-sw-create-cancel>Cancel</button>' +
        '</div>' +
        '<iframe class="agy-swarm-iframe" data-sw-iframe title="Antigravity Swarm Board" src="/swarm_board/index.html"></iframe>' +
      '</div>';

    var selEl = container.querySelector('[data-sw-select]');
    var createForm = container.querySelector('[data-sw-create-form]');
    var createInp = container.querySelector('[data-sw-new-title]');
    var iframeEl = container.querySelector('[data-sw-iframe]');

    function syncIframe() {
      var target = '/swarm_board/index.html' + (state.activeId ? ('?swarm=' + encodeURIComponent(state.activeId)) : '');
      if (iframeEl && iframeEl.getAttribute('src') !== target) {
        iframeEl.setAttribute('src', target);
      }
    }

    async function loadSwarmList(selectId) {
      try {
        var d = await _req('GET', '/api/swarm/list');
        state.swarms = Array.isArray(d.swarms) ? d.swarms : [];
        if (selectId) state.activeId = selectId;
        else if (!state.activeId || !state.swarms.some(function (s) { return s.id === state.activeId; })) {
          state.activeId = state.swarms.length ? state.swarms[0].id : '';
        }
        selEl.innerHTML = state.swarms.length
          ? state.swarms.map(function (s) {
              return '<option value="' + _esc(s.id) + '"' + (s.id === state.activeId ? ' selected' : '') + '>' + _esc(s.title || s.label || s.id) + '</option>';
            }).join('')
          : '<option value="">No swarms</option>';
        syncIframe();
      } catch (_err) {
        syncIframe();
      }
    }

    selEl.onchange = function () {
      state.activeId = selEl.value;
      syncIframe();
    };
    container.querySelector('[data-sw-new]').onclick = function () {
      createForm.style.display = createForm.style.display === 'none' ? 'flex' : 'none';
      if (createForm.style.display === 'flex') createInp.focus();
    };
    container.querySelector('[data-sw-create-cancel]').onclick = function () {
      createForm.style.display = 'none';
    };
    container.querySelector('[data-sw-create-go]').onclick = async function () {
      var title = createInp.value.trim() || 'Swarm';
      try {
        var res = await _req('POST', '/api/swarm/create', { title: title, cid: (window.state && window.state.cid) || '' });
        createInp.value = '';
        createForm.style.display = 'none';
        _toast('Swarm created');
        await loadSwarmList(res.id || (res.swarm && res.swarm.id) || '');
      } catch (err) { _toast('Create failed: ' + err.message); }
    };

    var onSwarmSse = function () {
      if (container.isConnected && _isVisible(container)) loadSwarmList();
    };
    window.addEventListener('nix:swarm-sse', onSwarmSse);

    var ctrl = {
      refresh: function () { loadSwarmList(); },
      destroy: function () {
        window.removeEventListener('nix:swarm-sse', onSwarmSse);
      }
    };
    container._agySwarmCtrl = ctrl;
    loadSwarmList();
    return ctrl;
  };

  /* =====================================================================
     3. UNIFIED ANTIGRAVITY PLUGINS, MARKETPLACE & CUSTOMIZATIONS HUB
        window.mountPluginsHub(container)
     ===================================================================== */
  window.mountPluginsHub = function mountPluginsHub(container) {
    if (!container) return null;

    var state = {
      tab: 'plugins', // 'plugins' | 'marketplace' | 'skills' | 'rules' | 'mcp'
      query: '',
      plugins: [],
      skills: [],
      rules: [],
      mcpServers: [],
      accounts: [],
      marketplace: [],
      activeRuleName: '',
      activeRuleContent: ''
    };

    container.innerHTML =
      '<div class="agy-plugins-shell">' +
        '<div class="agy-plugins-subtabs">' +
          '<button type="button" class="on" data-ph-tab="plugins">Installed Plugins</button>' +
          '<button type="button" data-ph-tab="marketplace">Marketplace</button>' +
          '<button type="button" data-ph-tab="skills">Skills</button>' +
          '<button type="button" data-ph-tab="rules">Rules &amp; Workflows</button>' +
          '<button type="button" data-ph-tab="mcp">MCP Servers</button>' +
        '</div>' +
        '<div class="agy-plugins-search">' +
          '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" style="color:#9ca3af;flex:none"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4.2-4.2"/></svg>' +
          '<input type="text" data-ph-search placeholder="Filter plugins, skills, marketplace, rules, MCP…" autocomplete="off" />' +
        '</div>' +
        '<div data-ph-accounts style="display:flex;flex-wrap:wrap;gap:6px;flex:none"></div>' +
        '<div class="agy-hub-scroll" data-ph-body><div class="agy-hub-empty">Loading…</div></div>' +
      '</div>';

    var searchInp = container.querySelector('[data-ph-search]');
    var accEl = container.querySelector('[data-ph-accounts]');
    var bodyEl = container.querySelector('[data-ph-body]');

    function renderAccounts() {
      if (!state.accounts.length) { accEl.innerHTML = ''; return; }
      accEl.innerHTML = state.accounts.map(function (a) {
        var ok = !!(a.connected || a.signed_in || a.authenticated || a.status === 'connected');
        var dot = '<span style="width:7px;height:7px;border-radius:50%;background:' + (ok ? '#4ade80' : '#6b7280') + '"></span>';
        return '<span class="agy-account-chip">' + dot + '<span>' + _esc(a.provider || a.name || a.id) + '</span>' +
          (a.identity || a.email ? '<span style="color:#9ca3af">· ' + _esc(a.identity || a.email) + '</span>' : '') +
        '</span>';
      }).join('');
    }

    function matchesQ(obj) {
      var q = state.query.trim().toLowerCase();
      if (!q) return true;
      return ((obj.name || '') + ' ' + (obj.id || '') + ' ' + (obj.description || '') + ' ' + (obj.kind || '')).toLowerCase().indexOf(q) >= 0;
    }

    function renderSwitch(id, kind, enabled) {
      return '<button type="button" class="agy-switch' + (enabled ? ' on' : '') + '" role="switch" aria-checked="' + (enabled ? 'true' : 'false') + '" data-ph-toggle="' + _esc(id) + '" data-ph-kind="' + _esc(kind) + '"><i></i></button>';
    }

    function renderBody() {
      if (state.tab === 'plugins') {
        var list = state.plugins.filter(matchesQ);
        if (!list.length) {
          bodyEl.innerHTML = '<div class="agy-hub-empty">No matching installed plugins. Browse the <b>Marketplace</b> tab to install one.</div>';
          return;
        }
        bodyEl.innerHTML = list.map(function (p) {
          var on = p.enabled !== false;
          var pid = p.id || p.name;
          return '<div class="agy-plugin-card">' +
            '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
              '<div style="display:flex;align-items:center;gap:7px;min-width:0">' +
                '<strong style="font-size:13px">' + _esc(p.name || pid) + '</strong>' +
                (p.source ? '<span class="agy-badge">' + _esc(p.source) + '</span>' : '') +
              '</div>' +
              '<div style="display:flex;align-items:center;gap:8px">' +
                renderSwitch(pid, 'plugin', on) +
                '<button type="button" class="agy-hub-btn danger sm" data-ph-uninstall="' + _esc(pid) + '">Uninstall</button>' +
              '</div>' +
            '</div>' +
            (p.description ? '<div style="font-size:12px;color:#9ca3af;line-height:1.45">' + _esc(p.description) + '</div>' : '') +
          '</div>';
        }).join('');
      } else if (state.tab === 'marketplace') {
        var mList = state.marketplace;
        if (!mList.length) {
          bodyEl.innerHTML = '<div class="agy-hub-empty">No marketplace items matched your search.</div>';
          return;
        }
        bodyEl.innerHTML = mList.map(function (item) {
          var cid = item.id || item.catalog_id || item.name;
          var inst = !!item.installed;
          return '<div class="agy-plugin-card">' +
            '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
              '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">' +
                '<strong style="font-size:13px">' + _esc(item.name || cid) + '</strong>' +
                (item.kind ? '<span class="agy-mp-badge">' + _esc(item.kind) + '</span>' : '') +
                (item.official ? '<span class="agy-mp-badge official">Official</span>' : '') +
                (inst ? '<span class="agy-mp-badge installed">Installed</span>' : '') +
              '</div>' +
              (inst
                ? '<button type="button" class="agy-hub-btn danger sm" data-ph-uninstall="' + _esc(cid) + '">Uninstall</button>'
                : '<button type="button" class="agy-hub-btn primary sm" data-ph-install="' + _esc(cid) + '">Install</button>') +
            '</div>' +
            (item.description ? '<div style="font-size:12px;color:#9ca3af;line-height:1.45">' + _esc(item.description) + '</div>' : '') +
          '</div>';
        }).join('');
      } else if (state.tab === 'skills') {
        var sList = state.skills.filter(matchesQ);
        if (!sList.length) {
          bodyEl.innerHTML = '<div class="agy-hub-empty">No matching skills found.</div>';
          return;
        }
        bodyEl.innerHTML = sList.map(function (s) {
          var sid = s.id || s.name;
          var on = s.enabled !== false;
          return '<div class="agy-plugin-card">' +
            '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
              '<div style="display:flex;align-items:center;gap:7px;min-width:0">' +
                '<strong style="font-size:13px">' + _esc(s.name || sid) + '</strong>' +
                '<span class="agy-badge">Skill</span>' +
              '</div>' +
              renderSwitch(sid, 'skill', on) +
            '</div>' +
            (s.description ? '<div style="font-size:12px;color:#9ca3af;line-height:1.45">' + _esc(s.description) + '</div>' : '') +
          '</div>';
        }).join('');
      } else if (state.tab === 'rules') {
        var rList = state.rules.filter(matchesQ);
        bodyEl.innerHTML =
          '<div class="agy-mcp-runner" style="margin-bottom:8px">' +
            '<div style="font-size:12px;font-weight:600;color:#f1f2f4">Rule / Workflow Editor</div>' +
            '<input type="text" data-rule-name placeholder="Rule filename (e.g. coding-style.md)" value="' + _esc(state.activeRuleName) + '" />' +
            '<textarea rows="5" data-rule-content placeholder="Write markdown instructions or workflow steps…">' + _esc(state.activeRuleContent) + '</textarea>' +
            '<div style="display:flex;justify-content:flex-end;gap:6px">' +
              '<button type="button" class="agy-hub-btn primary sm" data-rule-save>Save Rule</button>' +
            '</div>' +
          '</div>' +
          (rList.length
            ? rList.map(function (r) {
                var rName = r.name || r.id || 'rule.md';
                return '<div class="agy-plugin-card" style="cursor:pointer" data-rule-pick="' + _esc(rName) + '">' +
                  '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
                    '<strong style="font-size:12.5px">' + _esc(rName) + '</strong>' +
                    '<span class="agy-badge">Edit</span>' +
                  '</div>' +
                  (r.content ? '<div style="font-size:11.5px;color:#9ca3af;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">' + _esc(String(r.content).slice(0, 120)) + '</div>' : '') +
                '</div>';
              }).join('')
            : '<div class="agy-hub-empty">No rules yet. Create one above.</div>');
      } else if (state.tab === 'mcp') {
        var srvList = state.mcpServers.filter(matchesQ);
        bodyEl.innerHTML =
          (srvList.length
            ? srvList.map(function (m) {
                var mid = m.id || m.name;
                var on = m.enabled !== false;
                return '<div class="agy-plugin-card">' +
                  '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
                    '<div style="display:flex;align-items:center;gap:7px">' +
                      '<strong style="font-size:13px">' + _esc(m.name || mid) + '</strong>' +
                      '<span class="agy-badge">' + _esc(m.transport || 'MCP') + '</span>' +
                    '</div>' +
                    renderSwitch(mid, 'mcp', on) +
                  '</div>' +
                  (m.command ? '<div style="font-size:11.5px;font-family:var(--mono);color:#9ca3af">' + _esc(m.command) + '</div>' : '') +
                '</div>';
              }).join('')
            : '<div class="agy-hub-empty" style="padding:12px">No MCP servers configured yet.</div>') +
          '<div class="agy-mcp-runner" style="margin-top:6px">' +
            '<div style="font-size:12px;font-weight:600;color:#f1f2f4">Interactive MCP Tool Runner</div>' +
            '<div style="display:flex;gap:6px">' +
              '<input type="text" data-mcp-server placeholder="Server name" style="flex:1" />' +
              '<input type="text" data-mcp-tool placeholder="Tool name" style="flex:1" />' +
            '</div>' +
            '<textarea rows="3" data-mcp-args placeholder=\'{"key": "value"}\'>{}</textarea>' +
            '<div style="display:flex;justify-content:flex-end">' +
              '<button type="button" class="agy-hub-btn primary sm" data-mcp-run>Run MCP Tool</button>' +
            '</div>' +
            '<pre data-mcp-out>Ready.</pre>' +
          '</div>';
      }
      bindBodyActions();
    }

    function bindBodyActions() {
      bodyEl.querySelectorAll('[data-ph-toggle]').forEach(function (btn) {
        btn.onclick = async function () {
          var id = btn.getAttribute('data-ph-toggle');
          var kind = btn.getAttribute('data-ph-kind') || 'plugin';
          var next = btn.getAttribute('aria-checked') !== 'true';
          btn.setAttribute('aria-checked', next ? 'true' : 'false');
          btn.classList.toggle('on', next);
          try {
            await _req('POST', '/api/plugins/toggle', { id: id, kind: kind, enabled: next });
            _toast((next ? 'Enabled ' : 'Disabled ') + id);
          } catch (err) {
            btn.setAttribute('aria-checked', next ? 'false' : 'true');
            btn.classList.toggle('on', !next);
            _toast('Toggle failed: ' + err.message);
          }
        };
      });
      bodyEl.querySelectorAll('[data-ph-install]').forEach(function (btn) {
        btn.onclick = async function () {
          var id = btn.getAttribute('data-ph-install');
          btn.disabled = true;
          try {
            await _req('POST', '/api/plugins/install', { id: id });
            _toast('Installed ' + id);
            await refreshAll();
          } catch (err) {
            _toast('Install failed: ' + err.message);
            btn.disabled = false;
          }
        };
      });
      bodyEl.querySelectorAll('[data-ph-uninstall]').forEach(function (btn) {
        btn.onclick = async function () {
          var id = btn.getAttribute('data-ph-uninstall');
          btn.disabled = true;
          try {
            await _req('POST', '/api/plugins/uninstall', { id: id });
            _toast('Uninstalled ' + id);
            await refreshAll();
          } catch (err) {
            _toast('Uninstall failed: ' + err.message);
            btn.disabled = false;
          }
        };
      });
      bodyEl.querySelectorAll('[data-rule-pick]').forEach(function (card) {
        card.onclick = function () {
          var nm = card.getAttribute('data-rule-pick');
          var found = state.rules.find(function (r) { return (r.name || r.id) === nm; });
          if (found) {
            state.activeRuleName = found.name || found.id || '';
            state.activeRuleContent = found.content || '';
            renderBody();
          }
        };
      });
      var saveRuleBtn = bodyEl.querySelector('[data-rule-save]');
      if (saveRuleBtn) {
        saveRuleBtn.onclick = async function () {
          var nm = (bodyEl.querySelector('[data-rule-name]')?.value || '').trim();
          var ct = bodyEl.querySelector('[data-rule-content]')?.value || '';
          if (!nm) { _toast('Enter a rule name'); return; }
          try {
            await _req('POST', '/api/rules', { name: nm, content: ct });
            state.activeRuleName = nm;
            state.activeRuleContent = ct;
            _toast('Saved rule ' + nm);
            await refreshAll();
          } catch (err) { _toast('Save failed: ' + err.message); }
        };
      }
      var mcpRunBtn = bodyEl.querySelector('[data-mcp-run]');
      if (mcpRunBtn) {
        mcpRunBtn.onclick = async function () {
          var srv = (bodyEl.querySelector('[data-mcp-server]')?.value || '').trim();
          var tool = (bodyEl.querySelector('[data-mcp-tool]')?.value || '').trim();
          var rawArgs = (bodyEl.querySelector('[data-mcp-args]')?.value || '{}').trim();
          var outEl = bodyEl.querySelector('[data-mcp-out]');
          var parsed = {};
          try { parsed = rawArgs ? JSON.parse(rawArgs) : {}; } catch (e) {
            if (outEl) outEl.textContent = 'Invalid JSON arguments: ' + e.message;
            return;
          }
          if (outEl) outEl.textContent = 'Running…';
          try {
            var res = await _req('POST', '/api/mcp/call', { server: srv, tool: tool, arguments: parsed });
            if (outEl) outEl.textContent = JSON.stringify(res, null, 2);
          } catch (err) {
            if (outEl) outEl.textContent = 'Error: ' + err.message;
          }
        };
      }
    }

    async function loadMarketplace() {
      try {
        var d = await _req('GET', '/api/plugins/marketplace?q=' + encodeURIComponent(state.query) + '&kind=all&limit=25');
        state.marketplace = Array.isArray(d.items) ? d.items : (Array.isArray(d.results) ? d.results : (Array.isArray(d.catalog) ? d.catalog : []));
      } catch (_e) {
        state.marketplace = [];
      }
      renderBody();
    }

    async function refreshAll() {
      var results = await Promise.allSettled([
        _req('GET', '/api/plugins'),
        _req('GET', '/api/plugins/accounts'),
        _req('GET', '/api/rules')
      ]);
      var pData = results[0].status === 'fulfilled' ? results[0].value : {};
      var aData = results[1].status === 'fulfilled' ? results[1].value : {};
      var rData = results[2].status === 'fulfilled' ? results[2].value : {};

      state.plugins = Array.isArray(pData.plugins) ? pData.plugins : [];
      state.skills = Array.isArray(pData.skills) ? pData.skills : [];
      state.mcpServers = Array.isArray(pData.mcp_servers) ? pData.mcp_servers : [];
      state.accounts = Array.isArray(aData.accounts) ? aData.accounts : (Array.isArray(pData.accounts) ? pData.accounts : []);
      state.rules = Array.isArray(rData.rules) ? rData.rules : (Array.isArray(pData.rules) ? pData.rules : []);
      renderAccounts();
      if (state.tab === 'marketplace') await loadMarketplace();
      else renderBody();
    }

    container.querySelectorAll('[data-ph-tab]').forEach(function (b) {
      b.onclick = function () {
        state.tab = b.getAttribute('data-ph-tab') || 'plugins';
        container.querySelectorAll('[data-ph-tab]').forEach(function (x) {
          x.classList.toggle('on', x === b);
        });
        if (state.tab === 'marketplace') loadMarketplace();
        else renderBody();
      };
    });

    var searchTimer = null;
    searchInp.addEventListener('input', function () {
      state.query = searchInp.value || '';
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () {
        if (state.tab === 'marketplace') loadMarketplace();
        else renderBody();
      }, 180);
    });

    refreshAll();
    return { refresh: refreshAll };
  };
})();
