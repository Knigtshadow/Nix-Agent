/* The link to Orion's own server: notices when it stops answering, says so, and picks up again by itself. */
(() => {
  const { $, h, on, emit, toast, state } = N;
  let bar = null, timer = 0, busy = false, misses = 0;

  /* any answer counts, even an error: the server is there */
  async function alive() {
    const abort = new AbortController(), limit = setTimeout(() => abort.abort(), 8000);
    try { await fetch('/api/auth/status', { credentials: 'same-origin', cache: 'no-store', signal: abort.signal }); return true; }
    catch { return false; }
    finally { clearTimeout(limit); }
  }

  function show() {
    if (bar) return;
    bar = h('<div class="linkbar" role="status"><span class="linkdot"></span><span>Orion is not responding. Reconnecting; what you typed is kept.</span><button class="btn">Try now</button></div>');
    $('.btn', bar).onclick = check;
    $('.stage .topbar').after(bar);
  }

  async function check() {
    if (busy) return;
    busy = true; clearTimeout(timer);
    const ok = await alive();
    busy = false;
    if (ok) {
      misses = 0;
      if (bar) {
        bar.remove(); bar = null;
        toast('Connected again');
        N.sidebar.refresh();
        if (!state.models.length) N.composer.loadModels();
        N.composer.loadPermissions();
        emit('link-back');
      }
    } else if (++misses > 1) show();
    timer = setTimeout(check, ok ? 20000 : misses < 2 ? 800 : Math.min(10000, 1500 * misses));
  }

  on('link-lost', check);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  timer = setTimeout(check, 20000);
  N.connection = { check };
})();
