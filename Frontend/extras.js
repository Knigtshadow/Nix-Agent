
(function initNixCognitiveUI(){
  const fab = document.getElementById('nixCogFab');
  const drawer = document.getElementById('nixCogDrawer');
  const amoledBtn = document.getElementById('nixAmoledBtn');
  if(!fab || !drawer) return;

  function applyAmoled(on){
    document.body.classList.toggle('nix-amoled', !!on);
    amoledBtn.textContent = 'AMOLED: ' + (on ? 'Pure Black' : 'Off');
    localStorage.setItem('nix.amoled', on ? '1' : '0');
  }
  applyAmoled(localStorage.getItem('nix.amoled') === '1');
  amoledBtn.onclick = () => applyAmoled(!document.body.classList.contains('nix-amoled'));

  // Smart Samsung Tablet / S-Pen touch keyboard guard
  document.addEventListener('pointerdown', (e) => {
    const t = e.target;
    const isEditable = t && (t.tagName === 'TEXTAREA' || t.tagName === 'INPUT' || t.isContentEditable);
    if(!isEditable && document.activeElement && (document.activeElement.tagName === 'TEXTAREA' || document.activeElement.tagName === 'INPUT')){
      if(!t.closest('.composer') && !t.closest('#nixCogDrawer')) document.activeElement.blur();
    }
  }, {passive: true});

  let selectedCoreAgent = 'research';
  async function refreshCog(){
    try {
      const [st, pk, reg, resSt, kiSt] = await Promise.all([
        fetch('/api/cognitive/status').then(r => r.json()),
        fetch('/api/provider-keys').then(r => r.json()),
        fetch('/api/agents/registry').then(r => r.json()),
        fetch('/api/research/status').then(r => r.json()).catch(() => null),
        fetch('/api/ki/list').then(r => r.json()).catch(() => null),
      ]);
      if(kiSt && Array.isArray(kiSt.items)){
        const el = document.getElementById('kKi');
        if(el) el.textContent = String(kiSt.items.length);
      }
      if(st){
        const dcBtn = document.getElementById('nixDevCtrlBtn');
        if(dcBtn){
          const unl = !!st.device_control_unlocked;
          dcBtn.textContent = 'Tablet Control: ' + (unl ? 'Unlocked' : 'Locked');
          dcBtn.style.borderColor = unl ? '#f59e0b' : 'rgba(34,197,94,0.45)';
          dcBtn.dataset.unlocked = unl ? '1' : '0';
        }
      }
      if(resSt){
        const rt = document.getElementById('nixResToggle');
        if(rt){
          rt.textContent = 'Auto Research: ' + (resSt.enabled ? 'On' : 'Off');
          rt.dataset.enabled = resSt.enabled ? '1' : '0';
        }
        const rs = document.getElementById('nixResStatus');
        if(rs){
          const latest = (resSt.recent_cycles || [])[0];
          rs.textContent = resSt.running
            ? `Running (${resSt.phase || 'researching'}): researching development & building update...`
            : latest
              ? `Cycles: ${resSt.total_cycles} · Last: ${latest.topic}${latest.implemented ? ' · New Update Ready' : ''} (+${latest.insights_added} insights)`
              : 'Auto development researcher armed (researches & builds updates periodically).';
        }
      }
      if(reg && reg.agents){
        const box = document.getElementById('nixAgentChips');
        if(box){
          box.innerHTML = '';
          reg.agents.forEach(a => {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'nix-lv-btn' + (a.name === selectedCoreAgent ? ' active' : '');
            b.style.padding = '5px 8px';
            b.textContent = a.name + (a.enable_write_tools ? ' ✎' : '');
            b.title = a.description || '';
            b.onclick = () => {
              selectedCoreAgent = a.name;
              if(window.NixCharacterEngine) window.NixCharacterEngine.setAgent(a.name, true);
              refreshCog();
            };
            box.appendChild(b);
          });
        }
        const rBox = document.getElementById('nixSubRuns');
        if(rBox){
          const runs = (reg.runs || []).slice(0, 5);
          rBox.innerHTML = runs.length
            ? runs.map(r => `<div>• <b>${r.type_name}</b> [${r.status}]: ${(r.summary || r.prompt || '').slice(0, 90)}</div>`).join('')
            : 'Ready — 9 Nix core agents embedded natively.';
        }
      }
      if(st && st.autonomy){
        document.getElementById('nixCogLabel').textContent = `Nix Core · ${st.autonomy.id}`;
        document.getElementById('nixLvDesc').textContent = `${st.autonomy.name}: ${st.autonomy.description}`;
        document.querySelectorAll('.nix-lv-btn').forEach(b => b.classList.toggle('active', b.dataset.lv === st.autonomy.id));
      }
      if(st && st.reliability){
        document.getElementById('kRel').textContent = Math.round((st.reliability.step_accuracy || 1) * 100) + '%';
        document.getElementById('kLus').textContent = Math.round((st.reliability.lusser_10step_projection || 1) * 100) + '%';
      }
      if(st && st.memory_tiers){
        const m = st.memory_tiers;
        document.getElementById('kMem').textContent = `${m.semantic_facts_active} / ${m.ace_playbook_insights}`;
        document.getElementById('kSki').textContent = `${m.procedural_skills} / ${m.episodic_traces}`;
      }
      const tainted = (st && st.tainted_sessions && st.tainted_sessions.length > 0);
      const sh = document.getElementById('nixShield');
      sh.textContent = tainted
        ? 'Shield: External Data Taint Active — Exfiltration Escalation Enforced'
        : 'Shield: Clean (Lethal Trifecta & ASI01-10 Guard Active)';
      sh.style.color = tainted ? '#f59e0b' : '#22c55e';
      if(pk){
        document.getElementById('nixGemStatus').textContent = pk.gemini_configured
          ? `Direct Gemini API active (${pk.gemini_masked}) — models unlocked in selector`
          : 'Not set. Add your Google AI Studio key to unlock Direct Gemini models.';
      }
    } catch(_e){}
  }

  fab.onclick = () => {
    drawer.classList.toggle('open');
    if(drawer.classList.contains('open')) refreshCog();
  };

  document.querySelectorAll('#nixLvRow .nix-lv-btn').forEach(btn => {
    btn.onclick = async () => {
      try {
        await fetch('/api/cognitive/autonomy', {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({level: btn.dataset.lv})
        });
        refreshCog();
      } catch(_e){}
    };
  });

  function updateBreakpointV2Badge(){
    const w = window.innerWidth;
    const tier = w >= 1600 ? 'Extra-Large (≥1600dp · 4-Zone)'
               : w >= 1200 ? 'Large (1200–1599dp · 3-Pane)'
               : w >= 840  ? 'Expanded (840–1199dp)'
               : w >= 600  ? 'Medium (600–839dp)'
               : 'Compact (<600dp)';
    const el = document.getElementById('nixBpBadge');
    const tr = localStorage.getItem('nix.transport') || 'vm';
    if(el) el.textContent = `${tier} (${w}px) · Transport: ${tr.toUpperCase()} · 33ms Coalescer · SEP-1865`;
  }
  window.addEventListener('resize', updateBreakpointV2Badge, {passive: true});
  updateBreakpointV2Badge();

  document.querySelectorAll('#nixTransportRow .nix-lv-btn').forEach(btn => {
    const savedTr = localStorage.getItem('nix.transport') || 'vm';
    btn.classList.toggle('active', btn.dataset.tr === savedTr);
    btn.onclick = async () => {
      const tr = btn.dataset.tr;
      localStorage.setItem('nix.transport', tr);
      document.querySelectorAll('#nixTransportRow .nix-lv-btn').forEach(b => b.classList.toggle('active', b.dataset.tr === tr));
      updateBreakpointV2Badge();
      if(window.__bumpDotActivity) window.__bumpDotActivity(0.5);
      await fetch('/api/cognitive/transport', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({transport: tr})
      }).catch(() => {});
    };
  });

  const runSubBtn = document.getElementById('nixRunSub');
  if(runSubBtn){
    runSubBtn.onclick = async () => {
      const inp = document.getElementById('nixSubPrompt');
      const prompt = (inp.value || '').trim();
      if(!prompt) return;
      inp.value = '';
      try {
        await fetch('/api/agents/invoke', {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({type_name: selectedCoreAgent, role: selectedCoreAgent, prompt})
        });
        setTimeout(refreshCog, 800);
      } catch(_e){}
    };
  }

  document.getElementById('nixSaveGem').onclick = async () => {
    const inp = document.getElementById('nixGemKey');
    const key = inp.value.trim();
    try {
      const r = await fetch('/api/provider-keys', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({gemini_api_key: key})
      }).then(x => x.json());
      inp.value = '';
      if(typeof loadModels === 'function') await loadModels();
      refreshCog();
    } catch(_e){}
  };

  const dcBtn = document.getElementById('nixDevCtrlBtn');
  if(dcBtn){
    dcBtn.onclick = async () => {
      const next = dcBtn.dataset.unlocked !== '1';
      await fetch('/api/cognitive/device-control', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({unlocked: next})
      }).catch(() => {});
      refreshCog();
    };
  }
  const rtBtn = document.getElementById('nixResToggle');
  if(rtBtn){
    rtBtn.onclick = async () => {
      const next = rtBtn.dataset.enabled !== '1';
      await fetch('/api/research/toggle', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({enabled: next})
      }).catch(() => {});
      refreshCog();
    };
  }
  const rnBtn = document.getElementById('nixResNow');
  if(rnBtn){
    rnBtn.onclick = async () => {
      rnBtn.textContent = 'Running...';
      await fetch('/api/research/run', { method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}' }).catch(() => {});
      setTimeout(() => {
        rnBtn.textContent = 'Research Now';
        refreshCog();
        if(typeof loadUpdateInfo === 'function') loadUpdateInfo(true);
      }, 3500);
    };
  }

  /* ---- Minimal Agent Persona Status Controller (No Three.js moving 3D object; drives wavy-dot background) ---- */
  (function initNixCharacterEngine(){
    if(window.NixCharacterEngine) return;
    const PERSONAS = {
      nix:            { label: 'Nix Core',       rgb: '107,159,203', hex: '#6a9fcb' },
      coder:          { label: 'Coder Agent',    rgb: '16,185,129',  hex: '#10b981' },
      research:       { label: 'Research Agent', rgb: '56,189,248',  hex: '#38bdf8' },
      architect:      { label: 'Architect',      rgb: '245,158,11',  hex: '#f59e0b' },
      auditor:        { label: 'Auditor Shield', rgb: '244,63,94',   hex: '#f43f5e' },
      verifier:       { label: 'Verifier',       rgb: '45,212,191',  hex: '#2dd4bf' },
      browser:        { label: 'Browser Lens',   rgb: '168,85,247',  hex: '#a855f7' },
      self:           { label: 'Self Clone',     rgb: '129,140,248', hex: '#818cf8' },
      swarm_monitor:  { label: 'Swarm Monitor',  rgb: '251,113,133', hex: '#fb7185' },
      swarm_narrator: { label: 'Swarm Narrator', rgb: '236,72,153',  hex: '#ec4899' },
    };
    window.NixCharacterEngine = {
      setAgent(name, active){
        const k = String(name || 'nix').toLowerCase();
        const p = PERSONAS[k] || PERSONAS.nix;
        const dot = document.getElementById('nixCogDot');
        if(dot) dot.style.background = p.hex;
        if(window.ambientScene && typeof window.ambientScene.setAIContext === 'function'){
          window.ambientScene.setAIContext({agent: k});
        }
        if(active && typeof window.__bumpDotActivity === 'function'){
          window.__bumpDotActivity(0.75);
        }
      }
    };
  })();

  setTimeout(refreshCog, 1200);
})();
