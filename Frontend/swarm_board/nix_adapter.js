/*
 * Nix Agent Swarm Board Adapter
 * Bridges Antigravity's native Swarm Board sidecar (app.js + hive.js)
 * to Nix Agent's backend (/api/swarm/<id>/sidecar-state, /stream, /post, /list).
 */
(() => {
  const params = new URLSearchParams(window.location.search);
  let activeSwarmId = (params.get('swarm') || params.get('swarmId') || params.get('id') || '').trim();
  let sseSource = null;
  let sseSwarmId = '';
  let cachedState = null;
  let lastFetchTs = 0;

  function makeJsonResponse(data, status = 200) {
    return new Response(JSON.stringify(data), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  function buildDemoState() {
    const now = Date.now();
    return {
      swarm: 'demo-swarm',
      id: 'demo-swarm',
      etag: 'demo-v1',
      unchanged: false,
      title: 'Nix Agent Swarm',
      live: true,
      builtinOverview: true,
      head: 3,
      member: 'coordinator',
      rosterKey: 'demo-roster-1',
      plan: {
        goal: 'Ready for multi-agent swarm orchestration',
        tasks: [
          { id: 't1', title: 'Initialize swarm workspace', status: 'done', owner: 'coordinator' },
          { id: 't2', title: 'Await user task dispatch', status: 'in_progress', owner: 'worker-1' },
        ],
        threads: [
          { id: 'th1', title: 'Workspace setup', status: 'done', progress: 100, members: ['coordinator'] },
          { id: 'th2', title: 'Ready for tasks', status: 'active', progress: 50, members: ['worker-1'] },
        ],
      },
      members: [
        {
          name: 'coordinator',
          role: 'coordinator',
          model: 'gemini-3.1-pro',
          state: 'waiting',
          killed: false,
          brief: 'Coordinates swarm workers and aggregates results.',
          last_post: 1,
          conversation_id: 'demo-swarm',
        },
        {
          name: 'worker-1',
          role: 'worker',
          model: 'gemini-3.1-flash',
          state: 'waiting',
          killed: false,
          brief: 'Ready to execute assigned subtasks in parallel.',
          last_post: 2,
          conversation_id: 'demo-worker-1',
        },
      ],
      messages: [
        {
          seq: 1,
          agent: 'coordinator',
          text: '@all Swarm board is online. Create or select a swarm to watch live agent collaboration.',
          time: new Date(now - 60000).toISOString(),
          ts: now - 60000,
          channel: 'main',
        },
        {
          seq: 2,
          agent: 'worker-1',
          text: '@coordinator Standing by for task assignment.',
          time: new Date(now - 30000).toISOString(),
          ts: now - 30000,
          channel: 'main',
        },
      ],
    };
  }

  async function resolveSwarmId() {
    if (activeSwarmId) return activeSwarmId;
    try {
      const res = await window.fetch('/api/swarm/list');
      if (res.ok) {
        const data = await res.json();
        const swarms = Array.isArray(data.swarms) ? data.swarms : [];
        if (swarms.length > 0) {
          // Pick the most recently created/updated swarm
          const sorted = swarms.slice().sort((a, b) => {
            const ta = Number(a.updated_at || a.created_at || a.created || 0);
            const tb = Number(b.updated_at || b.created_at || b.created || 0);
            return tb - ta;
          });
          activeSwarmId = String(sorted[0].id || '');
          if (activeSwarmId) {
            ensureSse(activeSwarmId);
            return activeSwarmId;
          }
        }
      }
    } catch (_) {
      // Fallback to demo state if backend is unreachable
    }
    return '';
  }

  function ensureSse(swarmId) {
    if (!swarmId || sseSwarmId === swarmId) return;
    if (sseSource) {
      try { sseSource.close(); } catch (_) {}
      sseSource = null;
    }
    sseSwarmId = swarmId;
    try {
      const es = new EventSource(`/api/swarm/${encodeURIComponent(swarmId)}/stream`);
      const invalidate = () => {
        cachedState = null;
        lastFetchTs = 0;
      };
      es.addEventListener('status', invalidate);
      es.addEventListener('message', invalidate);
      es.addEventListener('plan', invalidate);
      es.addEventListener('member', invalidate);
      es.onerror = () => {
        // Browser will auto-reconnect; polling continues as fallback
      };
      sseSource = es;
    } catch (_) {
      // SSE unavailable; 2s polling still works
    }
  }

  async function fetchSidecarState(reqUrl) {
    const sid = await resolveSwarmId();
    if (!sid) {
      return makeJsonResponse(buildDemoState());
    }
    ensureSse(sid);
    const parsed = new URL(reqUrl, window.location.origin);
    const etag = parsed.searchParams.get('etag') || '';
    const qs = new URLSearchParams();
    if (etag) qs.set('etag', etag);
    const url = `/api/swarm/${encodeURIComponent(sid)}/sidecar-state${qs.toString() ? `?${qs}` : ''}`;
    try {
      const res = await window.fetch(url, { method: 'GET' });
      if (!res.ok) {
        if (res.status === 404) {
          activeSwarmId = '';
          return makeJsonResponse(buildDemoState());
        }
        return res;
      }
      const data = await res.json();
      cachedState = data;
      lastFetchTs = Date.now();
      return makeJsonResponse(data);
    } catch (_) {
      if (cachedState) return makeJsonResponse(cachedState);
      return makeJsonResponse(buildDemoState());
    }
  }

  async function postBoardMessage(text, agent = 'user') {
    const sid = await resolveSwarmId();
    if (!sid) return { ok: false, error: 'no active swarm' };
    const res = await window.fetch(`/api/swarm/${encodeURIComponent(sid)}/post`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ agent, text }),
    });
    cachedState = null;
    return res.json();
  }

  async function sidecarFetch(input, init) {
    const urlStr = typeof input === 'string' ? input : (input && input.url) || '';
    const method = ((init && init.method) || 'GET').toUpperCase();

    if (urlStr.startsWith('/api/swarm/raw')) {
      const sid = await resolveSwarmId();
      if (!sid) return makeJsonResponse({ members: [], messages: [], plan: {} });
      const res = await window.fetch(`/api/swarm/${encodeURIComponent(sid)}/sidecar-state`);
      if (!res.ok) return makeJsonResponse({ members: [], messages: [], plan: {} });
      const data = await res.json();
      return makeJsonResponse({
        members: data.members || [],
        messages: data.messages || [],
        plan: data.plan || {},
      });
    }

    if (urlStr.startsWith('/api/swarm/messages')) {
      const sid = await resolveSwarmId();
      if (!sid) return makeJsonResponse({ messages: [], messagesOffset: 0 });
      const res = await window.fetch(`/api/swarm/${encodeURIComponent(sid)}/sidecar-state`);
      if (!res.ok) return makeJsonResponse({ messages: [], messagesOffset: 0 });
      const data = await res.json();
      return makeJsonResponse({
        messages: data.messages || [],
        messagesOffset: 0,
      });
    }

    if (urlStr.startsWith('/api/swarm/post') && method === 'POST') {
      let body = {};
      try {
        body = JSON.parse((init && init.body) || '{}');
      } catch (_) {}
      const out = await postBoardMessage(body.text || '', body.agent || 'user');
      return makeJsonResponse(out, out.ok === false ? 400 : 200);
    }

    if (urlStr === '/api/swarm' || urlStr.startsWith('/api/swarm?')) {
      return fetchSidecarState(urlStr);
    }

    return window.fetch(input, init);
  }

  // Expose sidecar bridge expected by app.js
  window.sidecar = {
    conversationId: activeSwarmId || 'nix-swarm',
    fetch: sidecarFetch,
    post: postBoardMessage,
    setSwarm(id) {
      activeSwarmId = String(id || '').trim();
      window.sidecar.conversationId = activeSwarmId || 'nix-swarm';
      cachedState = null;
      if (activeSwarmId) ensureSse(activeSwarmId);
    },
  };

  // Allow parent frame (Nix Agent UI) to switch active swarm via postMessage
  window.addEventListener('message', (ev) => {
    const msg = ev && ev.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'nix:select-swarm' && msg.swarmId) {
      window.sidecar.setSwarm(msg.swarmId);
    } else if (msg.type === 'nix:post-board' && typeof msg.text === 'string') {
      postBoardMessage(msg.text, msg.agent || 'user');
    }
  });
})();
