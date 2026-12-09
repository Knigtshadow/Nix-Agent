/* =====================================================================
   NIX AGENT — TAB STRIP
   Adds the multi-tab chrome used by the workbench front end. Tabs mirror
   open conversations plus a blank "New conversation" tab. No framework.
   ===================================================================== */
(function () {
  'use strict';

  var list = [], activeId = null, seq = 0;
  var bar = null;

  var $=function(s,r){return (r||document).querySelector(s);};
  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}

  function render() {
    if (!bar) return;
    bar.innerHTML = list.map(function (t) {
      return '<div class="tab' + (t.id === activeId ? ' on' : '') + '" role="tab" aria-selected="' +
        (t.id === activeId) + '" data-tab="' + t.id + '">' +
        '<img class="tab-ico" src="assets/nix-logo-mark.svg" alt="" />' +
        '<span class="tab-label">' + esc(t.title) + '</span>' +
        '<button class="tab-close" data-close="' + t.id + '" title="Close tab" aria-label="Close tab">' +
        '<svg class="agy-ico" width="13" height="13" viewBox="0 -960 960 960" fill="currentColor"><path d="M480-437.85L277.08-234.92q-8.31,8.31-20.88,8.5t-21.27-8.5T226.23-256t8.69-21.08L437.85-480L234.92-682.92q-8.31-8.31-8.5-20.88t8.5-21.27T256-733.77t21.08,8.69L480-522.15L682.92-725.08q8.31-8.31 20.88-8.5t21.27,8.5T733.77-704t-8.69,21.08L522.15-480L725.08-277.08q8.31,8.31 8.5,20.88t-8.5,21.27T704-226.23t-21.08-8.69L480-437.85Z"/></svg>' +
        '</button>' +
        '</div>';
    }).join('');
  }

  function focusTab(t) {
    if (!t) return;
    activeId = t.id;
    render();
    if (t.cid) {
      if (typeof window.NixOpenConv === 'function') window.NixOpenConv(t.cid);
    } else {
      if (typeof window.NixNewConv === 'function') window.NixNewConv();
      else { var btn = $('#newConv'); if (btn) btn.click(); }
    }
  }

  function add(title, cid, focus) {
    var t = { id: 'tab-' + (++seq), title: title || 'New conversation', cid: cid || null };
    list.push(t);
    if (focus !== false) focusTab(t); else render();
    return t;
  }

  function open(cid, title) {
    if (!cid) return newTab();
    var t = list.filter(function (x) { return x.cid === cid; })[0];
    if (t) { if (activeId !== t.id) focusTab(t); else render(); return t; }
    // Replace the blank tab with this conversation when possible.
    var blank = list.filter(function (x) { return !x.cid; })[0];
    if (blank) { blank.cid = cid; blank.title = title || 'Conversation'; focusTab(blank); return blank; }
    return add(title || 'Conversation', cid);
  }

  function newTab() {
    return add('New conversation', null);
  }

  function close(id) {
    var i = list.findIndex(function (x) { return x.id === id; });
    if (i < 0) return;
    var wasActive = list[i].id === activeId;
    list.splice(i, 1);
    if (!list.length) { add('New conversation', null); return; }
    if (wasActive) focusTab(list[Math.max(0, i - 1)]);
    else render();
  }

  function closeByCid(cid) {
    list.filter(function (x) { return x.cid === cid; }).forEach(function (x) { close(x.id); });
  }

  function init() {
    bar = $('#tabsList');
    if (!bar) return;
    bar.addEventListener('click', function (e) {
      var x = e.target.closest('[data-close]');
      if (x) { e.stopPropagation(); close(x.getAttribute('data-close')); return; }
      var t = e.target.closest('[data-tab]');
      if (t) {
        var id = t.getAttribute('data-tab');
        var tab = list.filter(function (v) { return v.id === id; })[0];
        if (tab && tab.id !== activeId) focusTab(tab);
      }
    });
    var plus = $('#tabAdd');
    if (plus) plus.onclick = function () { newTab(); };
    if (!list.length) add('New conversation', null, false), render(), activeId = list[0].id, render();
  }

  window.NixTabs = { open: open, newTab: newTab, close: close, closeByCid: closeByCid,
                     render: render, tabs: function () { return list.slice(); } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
