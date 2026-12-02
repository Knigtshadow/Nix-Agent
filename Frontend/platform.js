/* =====================================================================
   NIX AGENT — PLATFORM MOTION BINDINGS
   Applies the extracted renderer motion primitives to live UI elements.
   ===================================================================== */
(function () {
  'use strict';

  function bind() {
    // Live agent dots use the renderer's state pulse.
    document.querySelectorAll('.hud-dot, .ldot').forEach(function (el) {
      el.classList.add('pl-state-dot');
    });

    // Home entrance uses the renderer's intro easing.
    var greeting = document.querySelector('.greeting');
    if (greeting) greeting.classList.add('pl-rise');
    var mark = document.querySelector('.hero-mark');
    if (mark) mark.classList.add('pl-fade');

    var pill = document.getElementById('liveStatusPill');
    if (pill) pill.classList.add('pl-enter');

    // Streaming status gets a blinking caret while the agent is working.
    var text = document.getElementById('liveStatusText');
    if (text) {
      var original = text.textContent;
      var observer = new MutationObserver(function () {
        var working = /working|thinking|building|researching|responding/i.test(text.textContent || '');
        text.classList.toggle('pl-caret', working);
      });
      observer.observe(text, { childList: true, characterData: true, subtree: true });
      text.dataset.original = original;
    }

    // Skeleton shimmer for conversation/loading placeholders.
    var loading = document.querySelector('.rail-empty');
    if (loading && /loading/i.test(loading.textContent || '')) loading.classList.add('pl-skeleton');
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
