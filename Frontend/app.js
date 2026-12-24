
"use strict";
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
function safeJsonParse(s,fallback){try{const v=JSON.parse(s);return v==null?fallback:v;}catch{return fallback;}}
async function _apiJson(res){
  let data=null;
  const txt=await res.text();
  if(txt){try{data=JSON.parse(txt);}catch{data=null;}}
  if(res.status===401&&data&&data.auth_required&&window.NixAuth&&typeof window.NixAuth.openGate==='function'){
    window.NixAuth.openGate(data.message||'Sign in with your Google Account to continue.');
  }
  if(!res.ok){throw new Error((data&&(data.error||data.detail||data.message))||('HTTP '+res.status));}
  return data??{};
}
function _isAuthPublicApi(p){
  const s=String(p||'');
  return s.startsWith('/api/auth/')||s==='/api/health'||s.startsWith('/api/settings')||s==='/api/quota';
}
const API = {
  async get(p){
    if(window.NixAuth&&!window.NixAuth.status?.authenticated&&!_isAuthPublicApi(p))return {};
    if(window.__bumpDotActivity)window.__bumpDotActivity(0.18);
    return _apiJson(await fetch(p,{credentials:'same-origin'}));
  },
  async post(p,b){
    if(window.NixAuth&&!window.NixAuth.status?.authenticated&&!_isAuthPublicApi(p))return {};
    if(window.__bumpDotActivity)window.__bumpDotActivity(0.45);
    return _apiJson(await fetch(p,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}));
  },
  async patch(p,b){
    if(window.NixAuth&&!window.NixAuth.status?.authenticated&&!_isAuthPublicApi(p))return {};
    if(window.__bumpDotActivity)window.__bumpDotActivity(0.35);
    return _apiJson(await fetch(p,{method:'PATCH',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}));
  },
  async del(p){
    if(window.NixAuth&&!window.NixAuth.status?.authenticated&&!_isAuthPublicApi(p))return {};
    if(window.__bumpDotActivity)window.__bumpDotActivity(0.35);
    return _apiJson(await fetch(p,{method:'DELETE',credentials:'same-origin'}));
  }
};
const _savedProjects=(()=>{try{const x=JSON.parse(localStorage.getItem('nix.projects')||'null');return Array.isArray(x)?x:['Meta Agent'];}catch{return ['Meta Agent'];}})();
const state={
  cid:null,models:[],model:localStorage.getItem('nix.model')||'',
  engine:localStorage.getItem('nix.engine')||'auto',
  activeEngine:'nix_cli',
  preset:localStorage.getItem('nix.preset')||'turbo',
  permMode:localStorage.getItem('nix.permMode')||null,
  effort:localStorage.getItem('nix.effort')||'High',
  profile:localStorage.getItem('nix.profile')||'pro',
  projects:_savedProjects,
  project:localStorage.getItem('nix.project')||(_savedProjects[0]||''),
  streaming:false,streamingCid:null,paused:false,userStopped:false,abortCtrl:null,
  queuedMessage:null,queuedFiles:[],
  artifacts:[],conversations:[],memories:[],files:[],contextFiles:[],swarm:[],skills:[],
  editorPath:null,intent:'chat',
  taskMeta:{mode:'chat',task_type:'chat',icon:'chat',label:'Conversation'},
  action:'idle',vizOn:true,runStartedAt:0,
  metrics:{turns:0,tools:0,subagents:0,elapsed:0}
};
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
/* Agent profiles: a profile selects preset + effort + a backend behaviour hint. */
const AGENT_PROFILES=[
  {id:'pro',name:'Nix Pro',preset:'review',effort:'High',color:'#8B5CF6',desc:'Deep reasoning, plan → build → verify. Asks before risky actions.'},
  {id:'turbo',name:'Nix Turbo',preset:'turbo',effort:'High',color:'#FF9A3C',desc:'Fast autonomous execution; auto-approves tools and commands.'},
  {id:'research',name:'Nix Research',preset:'review',effort:'Extra High',color:'#22D3EE',desc:'Read-only deep research with fetch_url, cross-checks and sources.'},
  {id:'quick',name:'Nix Quick',preset:'turbo',effort:'Low',color:'#7AAE66',desc:'Short answers, minimal deliberation, quick tool use.'}
];
window.nixState={working:false,subagents:0,intent:'chat',taskType:'chat',phase:'idle',action:'idle',paused:false,energy:0};

/* ================= Duotone Animated Task & Action Icons ================= */
const ICON_COLORS={
  ui_prototype:'#FF4E8C',html_web:'#FF4E8C',threejs_visual:'#EC4899',designing:'#FF4E8C',
  code_build:'#FF9A3C',edit_file:'#F59E0B',bug_fix:'#FB923C',database_data:'#F59E0B',file_docs:'#FBBF24',building:'#FF9A3C',
  research:'#22D3EE',web_fetch:'#22D3EE',web_search:'#22D3EE',glob_files:'#38BDF8',researching:'#22D3EE',
  plan:'#8B5CF6',thinking:'#9B30D6',planning:'#8B5CF6',
  fork_branch:'#38BDF8',forking:'#22D3EE',
  verify_test:'#7AAE66',verifying:'#7AAE66',
  run_terminal:'#F472B6',running:'#FF4E8C',
  pause:'#F3C949',pausing:'#F3C949',
  compact:'#60A5FA',memory:'#818CF8',compacting:'#60A5FA',
  responding:'#6A9FCB',chat:'#6A9FCB',idle:'#6A9FCB'
};

const TASK_ICONS={
  ui_prototype:'<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5" fill="currentColor" fill-opacity=".14"/><path d="M3 9h18"/><rect class="ico-block-1" x="6" y="11.5" width="4.5" height="6" rx="1" fill="currentColor" fill-opacity=".28"/><rect class="ico-block-2" x="12" y="11.5" width="6" height="2.6" rx=".8" fill="currentColor" fill-opacity=".24"/><rect class="ico-block-3" x="12" y="15.3" width="6" height="2.2" rx=".8"/></svg>',
  html_web:'<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3" stroke="none" fill="currentColor" fill-opacity=".12"/><path class="ico-bracket-l" d="M8.5 7.5L4 12l4.5 4.5"/><path class="ico-bracket-r" d="M15.5 7.5L20 12l-4.5 4.5"/><path class="ico-pulse" d="M13.5 5.5l-3 13"/></svg>',
  threejs_visual:'<svg class="icon" viewBox="0 0 24 24"><g class="ico-spin-slow"><polygon points="12,3 20,7.5 20,16.5 12,21 4,16.5 4,7.5" fill="currentColor" fill-opacity=".16"/><path d="M12 3v9m0 0l8-4.5M12 12L4 7.5m8 4.5v9"/></g><circle class="ico-orbit" cx="12" cy="3.5" r="1.4" fill="currentColor" stroke="none"/></svg>',
  code_build:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="7.5" stroke="none" fill="currentColor" fill-opacity=".12"/><g class="ico-spin-slow"><circle cx="12" cy="12" r="3.2" fill="currentColor" fill-opacity=".2"/><path d="M12 4.5v2M12 17.5v2M4.5 12h2M17.5 12h2M6.7 6.7l1.4 1.4M15.9 15.9l1.4 1.4M17.3 6.7l-1.4 1.4M8.1 15.9l-1.4 1.4"/></g><circle class="ico-pulse" cx="12" cy="12" r="1.2" fill="currentColor" stroke="none"/></svg>',
  edit_file:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 20h9" class="ico-line-1"/><path class="ico-pen" d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" fill="currentColor" fill-opacity=".22"/></svg>',
  bug_fix:'<svg class="icon" viewBox="0 0 24 24"><circle class="ico-scan" cx="11.5" cy="12" r="5" fill="currentColor" fill-opacity=".18"/><path class="ico-pulse" d="M11.5 9.5v5M9 12h5"/><path d="M5 8l2 1.5M5 16l2-1.5M18 8l-2 1.5M18 16l-2-1.5M15.2 15.7L19 19.5"/></svg>',
  research:'<svg class="icon" viewBox="0 0 24 24"><g class="ico-scan"><circle cx="11" cy="11" r="6.5" fill="currentColor" fill-opacity=".16"/><path d="M20 20l-4.4-4.4"/></g><circle class="ico-pulse" cx="11" cy="11" r="2.2"/></svg>',
  glob_files:'<svg class="icon" viewBox="0 0 24 24"><path d="M4 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" fill="currentColor" fill-opacity=".14"/><circle class="ico-scan" cx="13.5" cy="13" r="3"/><path class="ico-scan" d="M16 15.5l2.5 2.5"/></svg>',
  web_search:'<svg class="icon" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7.5" fill="currentColor" fill-opacity=".15"/><path d="M3.5 11h15"/><ellipse class="ico-spin-slow" cx="11" cy="11" rx="3.4" ry="7.5"/><path class="ico-scan" d="M19.5 19.5l-3.2-3.2"/></svg>',
  web_fetch:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity=".14"/><path d="M3.5 12h17"/><ellipse class="ico-spin-slow" cx="12" cy="12" rx="4" ry="8.5"/><circle class="ico-orbit" cx="12" cy="3.5" r="1.3" fill="currentColor" stroke="none"/></svg>',
  plan:'<svg class="icon" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2.5" fill="currentColor" fill-opacity=".14"/><path class="ico-line-1" d="M8 9h8"/><path class="ico-line-2" d="M8 12.5h6"/><path class="ico-line-3" d="M8 16h4"/></svg>',
  verify_test:'<svg class="icon" viewBox="0 0 24 24"><path class="ico-pulse" d="M12 3l7 3v5.2c0 4.5-3 7.9-7 9.8-4-1.9-7-5.3-7-9.8V6z" fill="currentColor" fill-opacity=".16"/><path class="ico-draw" d="M8.8 12.2l2.2 2.2 4.4-4.6"/></svg>',
  run_terminal:'<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4.5" width="18" height="15" rx="2.5" fill="currentColor" fill-opacity=".14"/><path class="ico-pulse" d="M7.5 9.5l3 2.5-3 2.5"/><path class="ico-blink" d="M12.5 15h4"/></svg>',
  fork_branch:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="18.5" r="2.2" fill="currentColor" fill-opacity=".22"/><circle class="ico-fork-l" cx="6.5" cy="5.5" r="2.2" fill="currentColor" fill-opacity=".22"/><circle class="ico-fork-r" cx="17.5" cy="5.5" r="2.2" fill="currentColor" fill-opacity=".22"/><path d="M12 16.3V13"/><path class="ico-fork-l" d="M12 13c0-2.4-5.5-2.1-5.5-5.3"/><path class="ico-fork-r" d="M12 13c0-2.4 5.5-2.1 5.5-5.3"/></svg>',
  compact:'<svg class="icon" viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="4" rx="2" stroke="none" fill="currentColor" fill-opacity=".16"/><path d="M4 12h16"/><path class="ico-comp-l" d="M8 5l4 4 4-4"/><path class="ico-comp-r" d="M8 19l4-4 4 4"/><circle class="ico-pulse" cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/></svg>',
  memory:'<svg class="icon" viewBox="0 0 24 24"><path class="ico-pulse" d="M12 3l2.2 5.4L20 10l-5.8 1.6L12 17l-2.2-5.4L4 10l5.8-1.6z" fill="currentColor" fill-opacity=".20"/><circle class="ico-orbit" cx="18.5" cy="18.5" r="1.4" fill="currentColor" stroke="none"/></svg>',
  pause:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" fill="currentColor" fill-opacity=".14"/><rect class="ico-pause-1" x="8.6" y="7.5" width="2.6" height="9" rx="1" fill="currentColor" stroke="none"/><rect class="ico-pause-2" x="12.8" y="7.5" width="2.6" height="9" rx="1" fill="currentColor" stroke="none"/></svg>',
  thinking:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" stroke="none" fill="currentColor" fill-opacity=".12"/><circle class="ico-block-1" cx="7.5" cy="9" r="2" fill="currentColor" fill-opacity=".28"/><circle class="ico-block-2" cx="16.5" cy="9" r="2" fill="currentColor" fill-opacity=".28"/><circle class="ico-block-3" cx="12" cy="16.5" r="2" fill="currentColor" fill-opacity=".28"/><path class="ico-pulse" d="M9.3 9.7l5.4 0M8.6 10.7l2.5 4.1M15.4 10.7l-2.5 4.1"/></svg>',
  database_data:'<svg class="icon" viewBox="0 0 24 24"><ellipse cx="12" cy="6.5" rx="7" ry="2.6" fill="currentColor" fill-opacity=".20"/><path class="ico-line-1" d="M5 6.5v5.5c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6V6.5"/><path class="ico-line-2" d="M5 12v5.5c0 1.4 3.1 2.6 7 2.6s7-1.2 7-2.6V12"/></svg>',
  file_docs:'<svg class="icon" viewBox="0 0 24 24"><path d="M14 2.5H7a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7.5z" fill="currentColor" fill-opacity=".14"/><path d="M14 2.5v5h5"/><path class="ico-line-1" d="M8.5 12h7"/><path class="ico-line-2" d="M8.5 15.5h5"/></svg>',
  responding:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" stroke="none" fill="currentColor" fill-opacity=".12"/><path class="ico-wave-1" d="M6 9v6"/><path class="ico-wave-2" d="M10 6.5v11"/><path class="ico-wave-3" d="M14 8v8"/><path class="ico-wave-1" d="M18 10v4"/></svg>',
  chat:'<svg class="icon" viewBox="0 0 24 24"><path d="M20 14.5a2 2 0 0 1-2 2H8l-4 3.5V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z" fill="currentColor" fill-opacity=".14"/><circle class="ico-wave-1" cx="9" cy="10.2" r=".95" fill="currentColor" stroke="none"/><circle class="ico-wave-2" cx="12" cy="10.2" r=".95" fill="currentColor" stroke="none"/><circle class="ico-wave-3" cx="15" cy="10.2" r=".95" fill="currentColor" stroke="none"/></svg>'
};

const ACTION_ICONS={
  idle:TASK_ICONS.chat,thinking:TASK_ICONS.thinking,planning:TASK_ICONS.plan,
  forking:TASK_ICONS.fork_branch,running:TASK_ICONS.run_terminal,building:TASK_ICONS.code_build,
  designing:TASK_ICONS.ui_prototype,researching:TASK_ICONS.research,verifying:TASK_ICONS.verify_test,
  pausing:TASK_ICONS.pause,compacting:TASK_ICONS.compact,responding:TASK_ICONS.responding
};

const TASK_RULES=[
  ['ui_prototype','designing','UI Prototype',/\b(prototype|wireframe|mockup|dashboard|ui|ux|interface|component|landing page|layout|frontend|navbar|sidebar|modal|hero)\b/],
  ['html_web','designing','HTML & Web',/\b(html|css|webpage|web page|website|web app|stylesheet|tailwind|dom|svg)\b/],
  ['threejs_visual','designing','3D & Motion',/\b(three\.?js|webgl|3d|3gs|shader|canvas|particle|animat\w*|visual effect|motion|scene)\b/],
  ['fork_branch','forking','Fork & Parallel',/\b(fork|branch|parallel|swarm|subagent|split|compare)\b/],
  ['compact','compacting','Compact Context',/\b(compact|compress|condense|trim context|summarize history|clean context)\b/],
  ['memory','compacting','Memory & Recall',/\b(remember|recall|memory|memorize|forget|preference)\b/],
  ['bug_fix','building','Debug & Fix',/\b(fix|debug|bug|error|crash|broken|issue|patch|troubleshoot|traceback|exception)\b/],
  ['verify_test','verifying','Test & Verify',/\b(tests?|testing|verify|verifying|validate|validating|lint|assert|confirm|check|audit|benchmark)\b/],
  ['run_terminal','running','Run & Execute',/\b(run|execute|compile|install|deploy|start|launch|server|terminal|command|script|npm|pip|cli)\b/],
  ['database_data','building','Data & Schema',/\b(sql|sqlite|database|db|schema|table|query|json|csv|dataset|migrate)\b/],
  ['plan','planning','Architecture Plan',/\b(plan|architect\w*|roadmap|steps|strategy|outline|spec|blueprint)\b/],
  ['web_fetch','researching','Web Research',/\b(https?|url|fetch|online|internet|docs|documentation|api reference|scrape)\b/],
  ['research','researching','Research & Analyze',/\b(research|investigate|explore|find out|look up|analyze|understand|explain|how does|what is|summari[sz]e|review|inspect|read)\b/],
  ['file_docs','building','Docs & Writing',/\b(readme|markdown|document|guide|report|brief|notes|changelog)\b/],
  ['code_build','building','Build Code',/\b(build|create|implement|write|add|make|generate|refactor|edit|update|develop|code|function|class|module|api|endpoint|app)\b/]
];
function classifyCommand(text){
  const t=(text||'').toLowerCase().trim();
  if(t.startsWith('/fork'))return {mode:'forking',task_type:'fork_branch',icon:'fork_branch',label:'Fork Conversation'};
  if(t.startsWith('/compact'))return {mode:'compacting',task_type:'compact',icon:'compact',label:'Compact Context'};
  if(t.startsWith('/pause'))return {mode:'pausing',task_type:'pause',icon:'pause',label:'Pause / Resume'};
  if(t.startsWith('/clear'))return {mode:'idle',task_type:'chat',icon:'chat',label:'New Conversation'};
  for(const [task_type,mode,label,rx] of TASK_RULES){
    if(rx.test(t))return {mode,task_type,icon:task_type,label};
  }
  return {mode:'chat',task_type:'chat',icon:'chat',label:'Conversation'};
}
function taskSvg(name){return TASK_ICONS[name]||TASK_ICONS.chat;}
function actionSvg(act){return ACTION_ICONS[act]||TASK_ICONS.chat;}
function iconHue(key){return ICON_COLORS[key]||'#6A9FCB';}

const AGY_BRAND_ICONS={
  gemini:'<svg class="agy-brand-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><defs><linearGradient id="agyGemGrad" x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#078EFA"/><stop offset="40%" stop-color="#8E75B2"/><stop offset="75%" stop-color="#AD89EB"/><stop offset="100%" stop-color="#4796E3"/></linearGradient><filter id="agyGemGlow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="2.5" result="blur"/><feComposite in="SourceGraphic" in2="blur" operator="over"/></filter></defs><path d="M12 2C12.7 7.2 16.8 11.3 22 12C16.8 12.7 12.7 16.8 12 22C11.3 16.8 7.2 12.7 2 12C7.2 11.3 11.3 7.2 12 2Z" fill="url(#agyGemGrad)" filter="url(#agyGemGlow)"/><circle cx="12" cy="12" r="1.4" fill="#FFFFFF" opacity="0.9"/></svg>',
  cloud:'<svg class="agy-brand-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18.2 14.2c-1.1 0-2-.9-2-2 0-1.1-.9-2-2-2h0c-1.1 0-2-.9-2-2 0-1.1-.9-2-2-2a2 2 0 0 0-2 2c0 1.1.9 2 2 2h16c1.1 0 2 .9 2 2 0 1.1-.9 2-2 2z"/><path d="M16 22v-4a4 4 0 0 0-4-4h-2a4 4 0 0 0-4 4v4"/></svg>',
  claude:'<svg class="agy-brand-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 2.5V21.5M2.5 12H21.5M5.2 5.2L18.8 18.8M18.8 5.2L5.2 18.8M7.6 3.2L16.4 20.8M20.8 7.6L3.2 16.4" stroke="#D97757" stroke-width="1.9" stroke-linecap="round"/></svg>',
  orchestrator:'<svg class="agy-brand-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"></svg>',
  local:'<svg class="agy-brand-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#34d399" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>'
};
function modelBrandIcon(idOrName){
  const s=String(idOrName||'').toLowerCase();
  if(s.startsWith('local:')||s.endsWith('.gguf'))return AGY_BRAND_ICONS.local;
  if(s.includes('claude')||s.includes('opus')||s.includes('sonnet')||s.includes('haiku'))return AGY_BRAND_ICONS.claude;
  if(s.includes('cloud')||s.includes('antigravity')||s.includes('nix_cli')||s.includes('nix-native'))return AGY_BRAND_ICONS.cloud;
  if(s.includes('orchestrator'))return AGY_BRAND_ICONS.orchestrator;
  return AGY_BRAND_ICONS.gemini;
}

function fileIconSvg(path){
  const raw=String(path||'');
  const ext=raw.split('.').pop().toLowerCase();
  if(['png','jpg','jpeg','gif','webp','bmp','ico'].includes(ext))return '<svg class="icon agy-ficon" style="color:#60a5fa" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2.5"/><circle cx="8.5" cy="8.5" r="1.5" fill="currentColor" stroke="none"/><path d="M21 15l-5-5L5 21"/></svg>';
  if(ext==='py'||ext==='pyi')return '<svg class="icon agy-ficon" style="color:#38BDF8" viewBox="0 0 24 24"><path d="M12 3h4a2 2 0 0 1 2 2v4H9a2 2 0 0 0-2 2v4H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h7V5a2 2 0 0 1 2-2z" fill="currentColor" fill-opacity=".18"/><path d="M12 21H8a2 2 0 0 1-2-2v-4h9a2 2 0 0 0 2-2V9h2a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-7v2a2 2 0 0 1-2 2z"/></svg>';
  if(ext==='html'||ext==='htm'||ext==='svg')return '<svg class="icon agy-ficon" style="color:#f97316" viewBox="0 0 24 24"><path d="M8 8L4 12l4 4M16 8l4 4-4 4M13.5 6l-3 12"/></svg>';
  if(ext==='css'||ext==='scss'||ext==='less')return '<svg class="icon agy-ficon" style="color:#60a5fa" viewBox="0 0 24 24"><path d="M4 5l1.5 14L12 21l6.5-2L20 5H4z" fill="currentColor" fill-opacity=".14"/><path d="M8 9h8l-.5 4H9.5l.3 2.5L12 16.2l2.2-.7"/></svg>';
  if(ext==='ts'||ext==='tsx')return '<svg class="icon agy-ficon" style="color:#3b82f6" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3" fill="currentColor" fill-opacity=".16"/><path d="M7.5 10h5M10 10v7M14.5 15.3c.4.8 1.2 1.2 2.1 1.2 1.1 0 1.9-.6 1.9-1.5 0-1.6-3.6-1.1-3.6-2.9 0-.9.8-1.5 1.8-1.5.9 0 1.6.4 1.9 1"/></svg>';
  if(ext==='js'||ext==='jsx'||ext==='mjs'||ext==='cjs')return '<svg class="icon agy-ficon" style="color:#F3C949" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3" fill="currentColor" fill-opacity=".16"/><path d="M10 10v5a2 2 0 0 1-2 2M14 14.5c0 1.2 1 2 2.2 2s2-.7 2-1.7c0-2-4-1.3-4-3.3 0-.9.8-1.6 1.9-1.6 1 0 1.8.5 2 1.3"/></svg>';
  if(ext==='json')return '<svg class="icon agy-ficon" style="color:#7AAE66" viewBox="0 0 24 24"><path d="M8 5c-1.5 0-2 1-2 2.5v2.2c0 1.3-1 2.3-2 2.3 1 0 2 1 2 2.3v2.2C6 18 6.5 19 8 19M16 5c1.5 0 2 1 2 2.5v2.2c0 1.3 1 2.3 2 2.3-1 0-2 1-2 2.3v2.2c0 1.5-.5 2.5-2 2.5"/></svg>';
  if(ext==='md'||ext==='mdx')return '<svg class="icon agy-ficon" style="color:#a78bfa" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2" fill="currentColor" fill-opacity=".14"/><path d="M6.5 15V9l3 3.5 3-3.5v6M16.5 9v6m0 0l-2-2m2 2l2-2"/></svg>';
  if(ext==='sh'||ext==='ps1'||ext==='bat'||ext==='cmd')return '<svg class="icon agy-ficon" style="color:#34d399" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5" fill="currentColor" fill-opacity=".12"/><path d="M7 9l3 3-3 3M12 15h5"/></svg>';
  if(ext==='gguf'||ext==='onnx'||ext==='safetensors')return '<svg class="icon agy-ficon" style="color:#34d399" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3" fill="currentColor" fill-opacity=".14"/><rect x="9" y="9" width="6" height="6" rx="1"/></svg>';
  return '<svg class="icon agy-ficon" style="color:var(--link,#60a5fa)" viewBox="0 0 24 24"><path d="M14 2.5H7a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7.5z" fill="currentColor" fill-opacity=".12"/><path d="M14 2.5v5h5"/></svg>';
}

/* ================= Minimalist Shader-Driven Three.js Engine (NO Orbit Ball!) ================= */
const ACTIONS={
  idle:{c1:0x6a9fcb,c2:0x2f71e3,c3:0x6d2edb,lc1:0x2b6cb0,lc2:0x1e40af,lc3:0x6d28d9,speed:.32,spread:1.12,opacity:.16,ribOpacity:.04,aurora:.03,choreo:'idle',label:'Idle',accent:'#6a9fcb',accent2:'#2f71e3'},
  thinking:{c1:0x9b30d6,c2:0x6a9fcb,c3:0x4f46e5,lc1:0x6d28d9,lc2:0x2563eb,lc3:0x4338ca,speed:.78,spread:1.08,opacity:.56,ribOpacity:.30,aurora:.24,choreo:'thinking',label:'Thinking',accent:'#9b30d6',accent2:'#6a9fcb'},
  planning:{c1:0x8b5cf6,c2:0x6a9fcb,c3:0x38bdf8,lc1:0x5b21b6,lc2:0x1d4ed8,lc3:0x0284c7,speed:.66,spread:1.04,opacity:.58,ribOpacity:.32,aurora:.24,choreo:'planning',label:'Planning',accent:'#8b5cf6',accent2:'#6a9fcb'},
  forking:{c1:0x22d3ee,c2:0x9b30d6,c3:0x38bdf8,lc1:0x0891b2,lc2:0x7c3aed,lc3:0x0284c7,speed:1.12,spread:1.24,opacity:.64,ribOpacity:.34,aurora:.28,choreo:'forking',label:'Forking',accent:'#22d3ee',accent2:'#9b30d6'},
  running:{c1:0xff4e8c,c2:0x9b30d6,c3:0x2f71e3,lc1:0xdb2777,lc2:0x7c3aed,lc3:0x1d4ed8,speed:1.58,spread:1.10,opacity:.66,ribOpacity:.34,aurora:.28,choreo:'running',label:'Running',accent:'#ff4e8c',accent2:'#9b30d6'},
  building:{c1:0xff9a3c,c2:0xff4e8c,c3:0x8b5cf6,lc1:0xd97706,lc2:0xdb2777,lc3:0x7c3aed,speed:1.05,spread:.86,opacity:.62,ribOpacity:.32,aurora:.26,choreo:'building',label:'Building',accent:'#ff9a3c',accent2:'#ff4e8c'},
  designing:{c1:0xff4e8c,c2:0x22d3ee,c3:0xff9a3c,lc1:0xdb2777,lc2:0x0891b2,lc3:0xd97706,speed:.90,spread:1.18,opacity:.60,ribOpacity:.32,aurora:.26,choreo:'designing',label:'Designing',accent:'#ff4e8c',accent2:'#22d3ee'},
  researching:{c1:0x22d3ee,c2:0x2f71e3,c3:0x2dd4bf,lc1:0x0284c7,lc2:0x1d4ed8,lc3:0x0d9488,speed:.86,spread:1.36,opacity:.58,ribOpacity:.30,aurora:.24,choreo:'researching',label:'Researching',accent:'#22d3ee',accent2:'#2f71e3'},
  verifying:{c1:0x7aae66,c2:0x2dd4bf,c3:0x38bdf8,lc1:0x15803d,lc2:0x0d9488,lc3:0x0284c7,speed:.72,spread:.98,opacity:.58,ribOpacity:.30,aurora:.24,choreo:'verifying',label:'Verifying',accent:'#7aae66',accent2:'#2dd4bf'},
  pausing:{c1:0xf3c949,c2:0xe8975f,c3:0xd97706,lc1:0xb45309,lc2:0xc2410c,lc3:0x92400e,speed:.07,spread:1.14,opacity:.50,ribOpacity:.22,aurora:.20,choreo:'pausing',label:'Paused',accent:'#f3c949',accent2:'#e8975f'},
  compacting:{c1:0x2f71e3,c2:0x9b30d6,c3:0x60a5fa,lc1:0x1d4ed8,lc2:0x6d28d9,lc3:0x2563eb,speed:1.22,spread:.46,opacity:.68,ribOpacity:.34,aurora:.28,choreo:'compacting',label:'Compacting',accent:'#2f71e3',accent2:'#9b30d6'},
  responding:{c1:0x6a9fcb,c2:0x22d3ee,c3:0x2f71e3,lc1:0x0369a1,lc2:0x0b57d0,lc3:0x0284c7,speed:.88,spread:1.10,opacity:.56,ribOpacity:.28,aurora:.22,choreo:'responding',label:'Responding',accent:'#6a9fcb',accent2:'#22d3ee'}
};
const CHOREO_KEYS=Object.keys(ACTIONS);
const ACTION_ALIASES={
  reason:'thinking',think:'thinking',thinking:'thinking',
  plan:'planning',planning:'planning',
  fork:'forking',forking:'forking',fork_branch:'forking',
  run:'running',running:'running',act:'running',
  build:'building',building:'building',
  design:'designing',designing:'designing',
  research:'researching',researching:'researching',
  verify:'verifying',verifying:'verifying',
  pause:'pausing',pausing:'pausing',paused:'pausing',
  compact:'compacting',compacting:'compacting',memory:'compacting',
  respond:'responding',responding:'responding',
  chat:'idle',done:'idle',idle:'idle'
};
function normalizeAction(raw){return ACTION_ALIASES[(raw||'').toLowerCase()]||'idle';}

const AURORA_VERT=`
varying vec2 vUv;
void main(){
  vUv = uv;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;
const AURORA_FRAG=`
uniform float uTime;
uniform float uEnergy;
uniform vec3 uColor1;
uniform vec3 uColor2;
uniform vec3 uColor3;
uniform float uLightMode;
uniform float uFork;
uniform float uCompact;
uniform vec2 uMouse;
varying vec2 vUv;
void main(){
  vec2 p = (vUv - 0.5) * vec2(1.55, 1.0) - uMouse * 0.04;
  float wave1 = sin(p.x * 2.8 + uTime * 0.36 + cos(p.y * 2.2 - uTime * 0.25));
  float wave2 = cos(p.y * 3.2 - uTime * 0.30 + sin(p.x * 2.0 + uTime * 0.22));
  float flow = 0.5 + 0.25 * wave1 + 0.25 * wave2;

  float baseR = mix(0.68, 0.30, uCompact);
  float centerGlow = exp(-dot(p, p) / (baseR * baseR));
  float forkL = exp(-dot(p - vec2(-0.36, 0.05), p - vec2(-0.36, 0.05)) * 7.5);
  float forkR = exp(-dot(p - vec2(0.36, -0.05), p - vec2(0.36, -0.05)) * 7.5);
  float lobe = mix(centerGlow, max(forkL, forkR) * 1.1, uFork);

  vec3 col = mix(uColor1, uColor2, smoothstep(0.18, 0.85, flow));
  col = mix(col, uColor3, 0.32 * (0.5 + 0.5 * wave2));

  float edgeFade = smoothstep(0.95, 0.12, length(p));
  float alpha = lobe * (0.35 + 0.65 * flow) * edgeFade * uEnergy;
  if (uLightMode > 0.5) alpha *= 0.65;
  gl_FragColor = vec4(col, clamp(alpha, 0.0, 0.22));
}`;

const BOKEH_VERT=`
attribute float aSize;
attribute float aPhase;
attribute float aMix;
uniform float uTime;
uniform float uPixelRatio;
varying float vMix;
varying float vTwinkle;
void main(){
  vMix = aMix;
  vTwinkle = 0.62 + 0.38 * sin(uTime * 1.5 + aPhase);
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_PointSize = aSize * uPixelRatio * (150.0 / max(1.0, -mv.z));
  gl_Position = projectionMatrix * mv;
}`;
const BOKEH_FRAG=`
uniform vec3 uColor1;
uniform vec3 uColor2;
uniform float uOpacity;
uniform float uLightMode;
varying float vMix;
varying float vTwinkle;
void main(){
  vec2 d = gl_PointCoord - vec2(0.5);
  float r2 = dot(d, d);
  if (r2 > 0.25) discard;
  float core = exp(-r2 * 32.0);
  float halo = smoothstep(0.25, 0.02, r2) * 0.46;
  float alpha = (core + halo) * uOpacity * vTwinkle;
  vec3 col = mix(uColor1, uColor2, vMix);
  if (uLightMode < 0.5) col += vec3(0.18) * core;
  gl_FragColor = vec4(col, alpha);
}`;

const RIBBON_VERT=`
attribute float aT;
varying float vT;
void main(){
  vT = aT;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;
const RIBBON_FRAG=`
uniform vec3 uColor1;
uniform vec3 uColor2;
uniform float uOpacity;
varying float vT;
void main(){
  float f = sin(vT * 3.14159265);
  float alpha = (f * f) * uOpacity;
  vec3 col = mix(uColor1, uColor2, vT);
  gl_FragColor = vec4(col, alpha);
}`;

const pointerState={x:0,y:0,tx:0,ty:0};
window.addEventListener('pointermove',e=>{
  pointerState.tx=(e.clientX/Math.max(1,innerWidth)-.5)*2;
  pointerState.ty=(e.clientY/Math.max(1,innerHeight)-.5)*2;
},{passive:true});

class NixScene{
  constructor(canvas,{count=420,aurora=true,ribbons=4,subagentNodes=false,ptSize=0.22,interactive=false,isVisible=null,opaque=false}={}){
    this.canvas=canvas;this.ok=false;this.disposed=false;this.interactive=interactive;this.isVisible=isVisible;
    this.targetAction='idle';this.targetEnergy=0.08;this.energy=0.08;this.t=0;
    this.curSpeed=ACTIONS.idle.speed;this.curSpread=ACTIONS.idle.spread;
    this.curOpacity=ACTIONS.idle.opacity;this.curRibOpacity=ACTIONS.idle.ribOpacity;this.curAurora=ACTIONS.idle.aurora;
    this.layoutTargetY=0.1;this.layoutY=0.1;this.layoutTargetZ=8.4;this.layoutZ=8.4;
    this.weights={};for(const k of CHOREO_KEYS)this.weights[k]=k==='idle'?1:0;
    if(!window.THREE||!canvas)return;
    try{this.opaque=opaque;this.R=new THREE.WebGLRenderer({canvas,alpha:!opaque,antialias:true,powerPreference:'low-power'});if(opaque)this.R.setClearColor(document.documentElement.dataset.theme==='light'?0xF3F4F6:0x08080b,1);}catch(e){return;}
    const dpr=Math.min(devicePixelRatio||1,1.5);
    this.R.setPixelRatio(dpr);
    this.sc=new THREE.Scene();
    this.cam=new THREE.PerspectiveCamera(46,1,.1,100);
    this.cam.position.set(0,0,this.layoutZ);
    this.group=new THREE.Group();
    this.sc.add(this.group);

    this.isLight=document.documentElement.dataset.theme==='light';
    this._c1=new THREE.Color(this.isLight?ACTIONS.idle.lc1:ACTIONS.idle.c1);
    this._c2=new THREE.Color(this.isLight?ACTIONS.idle.lc2:ACTIONS.idle.c2);
    this._c3=new THREE.Color(this.isLight?ACTIONS.idle.lc3:ACTIONS.idle.c3);
    this._tc1=new THREE.Color();this._tc2=new THREE.Color();this._tc3=new THREE.Color();

    // 1. Liquid volumetric aurora plane
    if(aurora){
      this.auroraGeo=new THREE.PlaneGeometry(34,20);
      this.auroraMat=new THREE.ShaderMaterial({
        vertexShader:AURORA_VERT,fragmentShader:AURORA_FRAG,transparent:true,depthWrite:false,
        uniforms:{
          uTime:{value:0},uEnergy:{value:this.curAurora},
          uColor1:{value:this._c1.clone()},uColor2:{value:this._c2.clone()},uColor3:{value:this._c3.clone()},
          uLightMode:{value:this.isLight?1:0},uFork:{value:0},uCompact:{value:0},
          uMouse:{value:new THREE.Vector2(0,0)}
        }
      });
      this.auroraMesh=new THREE.Mesh(this.auroraGeo,this.auroraMat);
      this.auroraMesh.position.set(0,0,-5);
      this.sc.add(this.auroraMesh);
    }

    // 2. Depth-bokeh particle field (framed clear of center hero)
    const N=count;this.N=N;
    this.base=new Float32Array(N*3);this.pos=new Float32Array(N*3);
    this.seeds=new Float32Array(N);
    const sizes=new Float32Array(N),phases=new Float32Array(N),mixes=new Float32Array(N);
    for(let i=0;i<N;i++){
      const r=2.3+Math.random()*3.9,th=Math.random()*Math.PI*2,ph=Math.acos(2*Math.random()-1);
      this.base[i*3]=r*Math.sin(ph)*Math.cos(th);
      this.base[i*3+1]=r*Math.sin(ph)*Math.sin(th)*.58;
      this.base[i*3+2]=r*Math.cos(ph)*.68;
      this.pos.set(this.base.subarray(i*3,i*3+3),i*3);
      this.seeds[i]=Math.random();
      sizes[i]=ptSize*(0.65+Math.random()*1.15);
      phases[i]=Math.random()*6.283;
      mixes[i]=i/N;
    }
    this.g=new THREE.BufferGeometry();
    this.g.setAttribute('position',new THREE.BufferAttribute(this.pos,3));
    this.g.setAttribute('aSize',new THREE.BufferAttribute(sizes,1));
    this.g.setAttribute('aPhase',new THREE.BufferAttribute(phases,1));
    this.g.setAttribute('aMix',new THREE.BufferAttribute(mixes,1));
    const blend=this.isLight?THREE.NormalBlending:THREE.AdditiveBlending;
    this.mat=new THREE.ShaderMaterial({
      vertexShader:BOKEH_VERT,fragmentShader:BOKEH_FRAG,
      transparent:true,depthWrite:false,blending:blend,
      uniforms:{
        uTime:{value:0},uPixelRatio:{value:dpr},uOpacity:{value:this.curOpacity},
        uColor1:{value:this._c1.clone()},uColor2:{value:this._c2.clone()},
        uLightMode:{value:this.isLight?1:0}
      }
    });
    this.pts=new THREE.Points(this.g,this.mat);
    this.group.add(this.pts);

    // 3. Tip-fading silk flow ribbons
    this.ribbonCount=ribbons;this.ribbonSegs=48;this.ribbons=[];
    const tAttr=new Float32Array(this.ribbonSegs);
    for(let k=0;k<this.ribbonSegs;k++)tAttr[k]=k/(this.ribbonSegs-1);
    for(let r=0;r<ribbons;r++){
      const rPos=new Float32Array(this.ribbonSegs*3);
      const rGeo=new THREE.BufferGeometry();
      rGeo.setAttribute('position',new THREE.BufferAttribute(rPos,3));
      rGeo.setAttribute('aT',new THREE.BufferAttribute(tAttr,1));
      const rMat=new THREE.ShaderMaterial({
        vertexShader:RIBBON_VERT,fragmentShader:RIBBON_FRAG,
        transparent:true,depthWrite:false,blending:blend,
        uniforms:{uColor1:{value:this._c1.clone()},uColor2:{value:this._c2.clone()},uOpacity:{value:this.curRibOpacity}}
      });
      const line=new THREE.Line(rGeo,rMat);
      this.group.add(line);
      this.ribbons.push({line,geo:rGeo,mat:rMat,pos:rPos,idx:r});
    }

    // 4. Optional subagent constellation motes (in Artifacts #swarm only)
    if(subagentNodes){
      this.saMax=8;this.saPos=new Float32Array(this.saMax*3);
      const sSz=new Float32Array(this.saMax),sPh=new Float32Array(this.saMax),sMx=new Float32Array(this.saMax);
      for(let i=0;i<this.saMax;i++){sSz[i]=ptSize*2.6;sPh[i]=i*.9;sMx[i]=i/this.saMax;}
      this.saGeo=new THREE.BufferGeometry();
      this.saGeo.setAttribute('position',new THREE.BufferAttribute(this.saPos,3));
      this.saGeo.setAttribute('aSize',new THREE.BufferAttribute(sSz,1));
      this.saGeo.setAttribute('aPhase',new THREE.BufferAttribute(sPh,1));
      this.saGeo.setAttribute('aMix',new THREE.BufferAttribute(sMx,1));
      this.saMat=new THREE.ShaderMaterial({
        vertexShader:BOKEH_VERT,fragmentShader:BOKEH_FRAG,transparent:true,depthWrite:false,blending:blend,
        uniforms:{uTime:{value:0},uPixelRatio:{value:dpr},uOpacity:{value:0},uColor1:{value:new THREE.Color(0x22d3ee)},uColor2:{value:new THREE.Color(0xff4e8c)},uLightMode:{value:this.isLight?1:0}}
      });
      this.saPts=new THREE.Points(this.saGeo,this.saMat);
      this.group.add(this.saPts);
    }

    // 5. Interactive Build x Process x Agent x Model 3D Holographic AI Core
    this.aiContext={build:'chat',process:'idle',agent:'pro',model:'',engine:'nix_cli'};
    this.pulseWave=0;
    this.coreScale=0.85;
    this.coreGeoKey='';
    this.modelPalette={c1:0x6a9fcb,c2:0x2f71e3,c3:0x8b5cf6,harmonic:1.0,label:'Nix Core'};
    this.agentTopology={rings:2,speedMul:1.0,tilt:0.55,label:'Nix Pro'};
    if(interactive){
      this.coreGroup=new THREE.Group();
      this.coreGroup.position.set(0,0.08,-0.6);
      this.group.add(this.coreGroup);

      this.coreWireMat=new THREE.MeshBasicMaterial({
        color:this._c1.clone(),wireframe:true,transparent:true,opacity:this.isLight?0.22:0.26,depthWrite:false,blending:blend
      });
      this.coreInnerMat=new THREE.MeshBasicMaterial({
        color:this._c2.clone(),transparent:true,opacity:this.isLight?0.06:0.09,depthWrite:false,blending:blend
      });
      this.coreMesh=null;
      this.coreInner=null;
      this._buildCoreGeometry('chat');

      // Dynamic gyroscopic orbital rings (topology shaped by active Agent profile)
      this.gyroRings=[];
      const ringSpecs=[[1.95,0.014,0.45,0.2],[2.45,0.011,-0.55,0.4],[2.95,0.009,0.25,-0.6]];
      for(let r=0;r<ringSpecs.length;r++){
        const [rad,tube,rx,rz]=ringSpecs[r];
        const rg=new THREE.TorusGeometry(rad,tube,12,72);
        const rm=new THREE.MeshBasicMaterial({
          color:(r===0?this._c1:(r===1?this._c2:this._c3)).clone(),
          transparent:true,opacity:this.isLight?0.18:0.24,depthWrite:false,blending:blend
        });
        const mesh=new THREE.Mesh(rg,rm);
        mesh.rotation.set(rx,0,rz);
        this.coreGroup.add(mesh);
        this.gyroRings.push({mesh,geo:rg,mat:rm,baseRx:rx,baseRz:rz,idx:r});
      }

      // Interactive shockwave impulse ring (fires on click, send, tool call, model switch)
      this.shockGeo=new THREE.RingGeometry(0.95,1.03,64);
      this.shockMat=new THREE.MeshBasicMaterial({
        color:this._c1.clone(),side:THREE.DoubleSide,transparent:true,opacity:0,depthWrite:false,blending:blend
      });
      this.shockMesh=new THREE.Mesh(this.shockGeo,this.shockMat);
      this.coreGroup.add(this.shockMesh);

      // Orbiting subagent / swarm satellite orbs
      this.satGroup=new THREE.Group();
      this.satOrbs=[];
      this.satGeo=new THREE.OctahedronGeometry(0.11,0);
      for(let s=0;s<6;s++){
        const sm=new THREE.MeshBasicMaterial({
          color:this._c2.clone(),wireframe:true,transparent:true,opacity:0,depthWrite:false,blending:blend
        });
        const orb=new THREE.Mesh(this.satGeo,sm);
        this.satGroup.add(orb);
        this.satOrbs.push({mesh:orb,mat:sm,phase:(s/6)*Math.PI*2});
      }
      this.coreGroup.add(this.satGroup);
    }

    this.ok=true;this.last=performance.now();
    this._resize=this.resize.bind(this);
    this._ro=new ResizeObserver(this._resize);this._ro.observe(canvas);
    this.resize();
    this._frame=this.frame.bind(this);
    requestAnimationFrame(this._frame);
  }
  _buildCoreGeometry(buildType){
    if(!this.coreGroup)return;
    const bt=String(buildType||'chat').toLowerCase();
    let geoKey='sphere';
    if(/code_build|database_data|file_docs|build/.test(bt))geoKey='torusknot';
    else if(/plan|architect/.test(bt))geoKey='icosahedron';
    else if(/ui_prototype|html_web|threejs_visual|design/.test(bt))geoKey='dodecahedron';
    else if(/bug_fix|run_terminal|run/.test(bt))geoKey='octahedron';
    else if(/verify_test|verify/.test(bt))geoKey='torus';
    else if(/fork_branch|swarm|fork/.test(bt))geoKey='icosahedron_hi';
    if(geoKey===this.coreGeoKey&&this.coreMesh)return;
    this.coreGeoKey=geoKey;
    if(this.coreMesh){this.coreGroup.remove(this.coreMesh);this.coreMesh.geometry.dispose();}
    if(this.coreInner){this.coreGroup.remove(this.coreInner);this.coreInner.geometry.dispose();}
    let geo;
    if(geoKey==='torusknot')geo=new THREE.TorusKnotGeometry(0.86,0.22,72,12,2,3);
    else if(geoKey==='icosahedron')geo=new THREE.IcosahedronGeometry(1.18,1);
    else if(geoKey==='icosahedron_hi')geo=new THREE.IcosahedronGeometry(1.05,2);
    else if(geoKey==='dodecahedron')geo=new THREE.DodecahedronGeometry(1.15,0);
    else if(geoKey==='octahedron')geo=new THREE.OctahedronGeometry(1.22,0);
    else if(geoKey==='torus')geo=new THREE.TorusGeometry(1.02,0.3,14,48);
    else geo=new THREE.SphereGeometry(1.08,20,14);
    this.coreMesh=new THREE.Mesh(geo,this.coreWireMat);
    this.coreInner=new THREE.Mesh(geo.clone(),this.coreInnerMat);
    this.coreInner.scale.setScalar(0.86);
    this.coreGroup.add(this.coreMesh);
    this.coreGroup.add(this.coreInner);
    this.coreScale=0.55;
    this.triggerPulse(0.75);
  }
  _computeModelProfile(modelId){
    const m=String(modelId||'').toLowerCase();
    if(m.includes('neon'))return {c1:0x00e5ff,c2:0x2f71e3,c3:0x7c3aed,harmonic:1.35,label:'Gemini 4 Neon'};
    if(m.includes('hydrogen'))return {c1:0x60a5fa,c2:0x38bdf8,c3:0xbae6fd,harmonic:1.5,label:'Gemini 4 Hydrogen'};
    if(m.includes('argon'))return {c1:0x818cf8,c2:0x6366f1,c3:0xc084fc,harmonic:1.12,label:'Gemini 4 Argon'};
    if(m.includes('claude')||m.includes('opus')||m.includes('sonnet'))return {c1:0xf59e0b,c2:0xf97316,c3:0xfb7185,harmonic:1.2,label:m.includes('opus')?'Claude Opus 5.5':'Claude Sonnet 5.5'};
    if(m.includes('gemini'))return {c1:0x38bdf8,c2:0x6366f1,c3:0x22d3ee,harmonic:1.3,label:'Gemini'};
    if(m.includes('gpt-oss'))return {c1:0x2dd4bf,c2:0x94a3b8,c3:0x38bdf8,harmonic:1.05,label:'GPT-OSS 120B'};
    if(m.includes('flash'))return {c1:0x38bdf8,c2:0x34d399,c3:0x818cf8,harmonic:1.65,label:'Gemini Flash'};
    return {c1:0x6a9fcb,c2:0x2f71e3,c3:0x8b5cf6,harmonic:1.0,label:shortModel(modelId)||'Nix Model'};
  }
  _computeAgentTopology(agentId){
    const a=String(agentId||'pro').toLowerCase();
    if(a==='turbo')return {rings:3,speedMul:1.6,tilt:0.85,label:'Nix Turbo'};
    if(a==='research'||a==='browser')return {rings:2,speedMul:0.85,tilt:0.25,label:'Nix Research'};
    if(a==='quick')return {rings:1,speedMul:1.35,tilt:0.4,label:'Nix Quick'};
    if(a==='auditor')return {rings:3,speedMul:1.15,tilt:1.0,label:'Auditor'};
    if(a==='coder')return {rings:2,speedMul:1.3,tilt:0.65,label:'Coder'};
    if(a==='architect')return {rings:3,speedMul:0.75,tilt:0.5,label:'Architect'};
    if(a==='verifier')return {rings:2,speedMul:0.95,tilt:0.35,label:'Verifier'};
    return {rings:2,speedMul:1.05,tilt:0.55,label:'Nix Pro'};
  }
  setAIContext({build,process,agent,model,engine}={}){
    let changed=false;
    if(build&&build!==this.aiContext.build){this.aiContext.build=build;this._buildCoreGeometry(build);changed=true;}
    if(process&&process!==this.aiContext.process){this.aiContext.process=process;changed=true;}
    if(agent&&agent!==this.aiContext.agent){this.aiContext.agent=agent;this.agentTopology=this._computeAgentTopology(agent);changed=true;}
    if(model!==undefined&&model!==this.aiContext.model){this.aiContext.model=model;this.modelPalette=this._computeModelProfile(model);changed=true;}
    if(engine&&engine!==this.aiContext.engine){this.aiContext.engine=engine;changed=true;}
    if(changed){
      this.triggerPulse(0.65);
      const hud=$('#nix3dHudText');
      if(hud){
        const bLbl=(state.taskMeta&&state.taskMeta.label)||this.aiContext.build;
        const pLbl=(ACTIONS[normalizeAction(this.aiContext.process)]?.label)||this.aiContext.process;
        const engLbl=this.aiContext.engine==='nix_native'?'Direct':'Workbench';
        hud.textContent=`${this.modelPalette.label} · ${this.agentTopology.label} · ${bLbl} · ${pLbl} (${engLbl})`;
      }
    }
  }
  triggerPulse(strength=0.9){
    this.pulseWave=Math.min(1.3,Math.max(this.pulseWave,strength));
  }
  dispose(){
    this.disposed=true;this.ok=false;
    if(this._ro){this._ro.disconnect();this._ro=null;}
    if(this.auroraGeo)this.auroraGeo.dispose();if(this.auroraMat)this.auroraMat.dispose();
    if(this.g)this.g.dispose();if(this.mat)this.mat.dispose();
    for(const r of this.ribbons){r.geo.dispose();r.mat.dispose();}
    if(this.saGeo)this.saGeo.dispose();if(this.saMat)this.saMat.dispose();
    if(this.R)this.R.dispose();
  }
  resize(){
    if(!this.ok)return;
    const w=this.canvas.clientWidth||1,h=this.canvas.clientHeight||1;
    this.R.setSize(w,h,false);this.cam.aspect=w/h;this.cam.updateProjectionMatrix();
  }
  setAction(action,energy){
    const key=normalizeAction(action);
    this.targetAction=key;
    if(typeof energy==='number')this.targetEnergy=energy;
  }
  setLayout(page){
    if(page==='home'){this.layoutTargetY=0.18;this.layoutTargetZ=8.3;}
    else if(page==='conversation'){this.layoutTargetY=0.0;this.layoutTargetZ=9.4;}
    else{this.layoutTargetY=0.0;this.layoutTargetZ=9.8;}
  }
  setTheme(light){
    this.isLight=!!light;if(!this.ok)return;if(this.opaque)this.R.setClearColor(this.isLight?0xF3F4F6:0x08080b,1);
    const blend=this.isLight?THREE.NormalBlending:THREE.AdditiveBlending;
    this.mat.blending=blend;this.mat.uniforms.uLightMode.value=this.isLight?1:0;this.mat.needsUpdate=true;
    if(this.auroraMat)this.auroraMat.uniforms.uLightMode.value=this.isLight?1:0;
    for(const r of this.ribbons){r.mat.blending=blend;r.mat.needsUpdate=true;}
    if(this.saMat){this.saMat.blending=blend;this.saMat.uniforms.uLightMode.value=this.isLight?1:0;this.saMat.needsUpdate=true;}
  }
  choreoPos(choreo,i,N,t,spread,out){
    const ix=i*3,bx=this.base[ix],by=this.base[ix+1],bz=this.base[ix+2];
    const u=i/N;
    if(choreo==='idle'){
      const ph=this.seeds[i]*6.283;
      out[0]=bx*spread+Math.sin(t*.65+ph)*.16;
      out[1]=by*spread+Math.cos(t*.5+ph)*.16;
      out[2]=bz*spread+Math.sin(t*.4+ph)*.12;
    }else if(choreo==='thinking'){
      const r=Math.hypot(bx,by,bz)||1,ripple=1+Math.sin(r*1.7-t*2.4)*.15;
      out[0]=bx*spread*ripple;out[1]=by*spread*ripple;out[2]=bz*spread*ripple;
    }else if(choreo==='planning'){
      const layer=i%3,rr=2.1+layer*1.15,ang=t*(.36-layer*.05)+u*Math.PI*2*3,tilt=(layer-1)*.42;
      const rx=Math.cos(ang)*rr,ry=Math.sin(ang)*rr*.32,rz=Math.sin(ang)*rr;
      out[0]=rx;out[1]=ry*Math.cos(tilt)-rz*Math.sin(tilt);out[2]=ry*Math.sin(tilt)+rz*Math.cos(tilt);
    }else if(choreo==='forking'){
      const cl=i%2,cAng=t*.42+cl*Math.PI,cx=Math.cos(cAng)*2.35,cy=Math.sin(cAng*.7)*.9,cz=Math.sin(cAng)*1.1;
      out[0]=cx+bx*.36;out[1]=cy+by*.36;out[2]=cz+bz*.36;
    }else if(choreo==='running'){
      const strand=i%2,ang=t*1.45+u*18+strand*Math.PI,rr=1.8+this.seeds[i]*.6;
      out[0]=Math.cos(ang)*rr;out[1]=((u-.5)*4.6)+Math.sin(t*2+u*10)*.24;out[2]=Math.sin(ang)*rr;
    }else if(choreo==='building'){
      const ga=i*2.39996+t*.52,rad=1.05+Math.sqrt(u)*2.55;
      out[0]=Math.cos(ga)*rad;out[1]=(u-.5)*1.6+Math.sin(t*1.8+i*.1)*.18;out[2]=Math.sin(ga)*rad*.78;
    }else if(choreo==='designing'){
      const a=u*Math.PI*2+t*.4,jx=(this.seeds[i]-.5)*.65;
      out[0]=Math.sin(a*2+t*.3)*3.1+jx;out[1]=Math.sin(a*3+t*.82)*1.4+by*.2;out[2]=Math.cos(a*2-t*.4)*1.3+bz*.25;
    }else if(choreo==='researching'){
      const ang=Math.atan2(bz,bx)+t*.42,rad=Math.hypot(bx,bz)*spread,sweep=Math.max(0,Math.cos(ang-t*2.4));
      out[0]=Math.cos(ang)*(rad+sweep*.48);out[1]=by*spread;out[2]=Math.sin(ang)*(rad+sweep*.48);
    }else if(choreo==='verifying'){
      const R=2.35,r=.42+Math.sin(t*2.2)*.06,uA=u*Math.PI*2+t*.48,vA=i*1.1+t*1.3;
      out[0]=(R+r*Math.cos(vA))*Math.cos(uA);out[1]=r*Math.sin(vA)+(i%2===0?.24:-.24);out[2]=(R+r*Math.cos(vA))*Math.sin(uA);
    }else if(choreo==='pausing'){
      const ph=this.seeds[i]*6.283;
      out[0]=bx*spread;out[1]=by*spread+Math.sin(t*3+ph)*.08;out[2]=bz*spread;
    }else if(choreo==='compacting'){
      const r=.45+this.seeds[i]*.75,ang=u*24+t*1.2,ph=Math.acos(2*((i%41)/41)-1);
      out[0]=r*Math.sin(ph)*Math.cos(ang);out[1]=r*Math.sin(ph)*Math.sin(ang);out[2]=r*Math.cos(ph);
    }else{
      const flow=((u+t*.09)%1-.5)*7.6;
      out[0]=flow;out[1]=Math.sin(flow*1.05-t*1.5)*.95+by*.34;out[2]=Math.cos(flow*.85-t*1.1)*.75+bz*.35;
    }
  }
  frame(now){
    if(this.disposed)return;
    requestAnimationFrame(this._frame);
    const dt=Math.min((now-this.last)/1000,.05);this.last=now;
    if(document.hidden||!this.ok||(this.isVisible&&!this.isVisible()))return;

    const act=ACTIONS[this.targetAction]||ACTIONS.idle;
    const damp=1-Math.exp(-3.4*dt),fastDamp=1-Math.exp(-6*dt);
    this.energy+=(this.targetEnergy-this.energy)*damp;
    this.curSpeed+=(act.speed-this.curSpeed)*damp;
    this.curSpread+=(act.spread-this.curSpread)*damp;
    this.curOpacity+=(act.opacity-this.curOpacity)*damp;
    this.curRibOpacity+=(act.ribOpacity-this.curRibOpacity)*damp;
    this.curAurora+=(act.aurora-this.curAurora)*damp;
    this.layoutY+=(this.layoutTargetY-this.layoutY)*damp;
    this.layoutZ+=(this.layoutTargetZ-this.layoutZ)*damp;

    if(!reduce){
      const hMul=(this.modelPalette?this.modelPalette.harmonic:1)*(this.agentTopology?this.agentTopology.speedMul:1);
      const rate=this.curSpeed*(.46+this.energy*1.12)*Math.min(2.1,Math.max(0.65,hMul));
      this.t+=dt*rate;
    }

    let wSum=0;
    for(const k of CHOREO_KEYS){
      const tgt=k===act.choreo?1:0;
      this.weights[k]+=(tgt-this.weights[k])*damp;
      if(this.weights[k]<.004&&tgt===0)this.weights[k]=0;
      wSum+=this.weights[k];
    }
    if(wSum<=0){this.weights.idle=1;wSum=1;}

    this._tc1.setHex(this.isLight?act.lc1:act.c1);
    this._tc2.setHex(this.isLight?act.lc2:act.c2);
    this._tc3.setHex(this.isLight?act.lc3:act.c3);
    if(this.interactive&&this.modelPalette&&!this.isLight){
      const mc1=new THREE.Color(this.modelPalette.c1);
      const mc2=new THREE.Color(this.modelPalette.c2);
      const mc3=new THREE.Color(this.modelPalette.c3);
      const mBlend=this.targetAction==='idle'?0.72:0.46;
      this._tc1.lerp(mc1,mBlend);
      this._tc2.lerp(mc2,mBlend);
      this._tc3.lerp(mc3,mBlend);
    }
    this._c1.lerp(this._tc1,fastDamp);
    this._c2.lerp(this._tc2,fastDamp);
    this._c3.lerp(this._tc3,fastDamp);

    if(this.interactive&&!reduce){
      pointerState.x+=(pointerState.tx-pointerState.x)*fastDamp;
      pointerState.y+=(pointerState.ty-pointerState.y)*fastDamp;
      this.group.rotation.y=pointerState.x*.18;
      this.group.rotation.x=-pointerState.y*.11;
    }
    this.group.position.y=this.layoutY;
    this.cam.position.z=this.layoutZ;

    // Animate 3D Holographic Core + Gyro Rings + Shockwave + Satellites
    if(this.coreGroup){
      this.pulseWave=Math.max(0,this.pulseWave-dt*1.35);
      const breath=1+Math.sin(this.t*1.9)*(0.04+this.energy*0.08)+this.pulseWave*0.18;
      const targetScale=(document.body.dataset.page==='conversation'?0.78:0.96)*breath;
      this.coreScale+=(targetScale-this.coreScale)*fastDamp;
      this.coreGroup.scale.setScalar(this.coreScale);
      if(this.coreMesh&&!reduce){
        const spin=0.22+this.energy*0.65;
        this.coreMesh.rotation.y+=dt*spin*(this.agentTopology?.speedMul||1);
        this.coreMesh.rotation.x+=dt*spin*0.58;
        this.coreInner.rotation.y-=dt*spin*0.75;
        this.coreInner.rotation.z+=dt*spin*0.42;
      }
      this.coreWireMat.color.copy(this._c1);
      this.coreWireMat.opacity=(this.isLight?0.15:0.17)+this.energy*0.18+this.pulseWave*0.14;
      this.coreInnerMat.color.copy(this._c2);
      this.coreInnerMat.opacity=(this.isLight?0.04:0.06)+this.energy*0.08;

      const visRings=this.agentTopology?this.agentTopology.rings:2;
      const tiltMul=this.agentTopology?this.agentTopology.tilt:0.55;
      for(const rg of this.gyroRings){
        const activeRing=rg.idx<visRings;
        rg.mesh.visible=activeRing;
        if(!activeRing)continue;
        const dir=rg.idx%2===0?1:-1;
        if(!reduce){
          rg.mesh.rotation.z+=dt*(0.28+this.energy*0.9)*dir*(this.agentTopology?.speedMul||1)*(1+rg.idx*0.2);
          rg.mesh.rotation.x=rg.baseRx*tiltMul+Math.sin(this.t*0.6+rg.idx)*0.22+pointerState.y*0.25;
          rg.mesh.rotation.y=Math.cos(this.t*0.5+rg.idx)*0.28+pointerState.x*0.3;
        }
        rg.mat.color.copy(rg.idx===0?this._c1:(rg.idx===1?this._c2:this._c3));
        rg.mat.opacity=(this.isLight?0.14:0.16)+this.energy*0.2+this.pulseWave*0.15;
      }

      if(this.shockMesh){
        const p=this.pulseWave;
        this.shockMesh.visible=p>0.01;
        if(p>0.01){
          const s=1.0+(1.3-p)*2.6;
          this.shockMesh.scale.setScalar(s);
          this.shockMat.color.copy(this._c1);
          this.shockMat.opacity=Math.min(0.45,p*0.42);
        }
      }

      if(this.satOrbs){
        const showSats=(this.targetAction==='forking'||this.coreGeoKey==='icosahedron_hi'||(window.nixState.subagents||0)>0||this.energy>0.55);
        const satCount=showSats?Math.max(3,Math.min(6,(window.nixState.subagents||0)+3)):0;
        for(let i=0;i<this.satOrbs.length;i++){
          const so=this.satOrbs[i];
          const on=i<satCount;
          so.mesh.visible=on;
          if(!on)continue;
          const a=this.t*(0.9+i*0.12)+so.phase;
          const rr=2.15+Math.sin(this.t*1.3+i)*0.28;
          so.mesh.position.set(Math.cos(a)*rr,Math.sin(a*1.4)*0.85,Math.sin(a)*rr*0.7);
          so.mesh.rotation.y+=dt*1.8;
          so.mat.color.copy(i%2===0?this._c2:this._c3);
          so.mat.opacity=0.22+this.energy*0.35;
        }
      }
    }

    // Update Aurora uniforms
    if(this.auroraMat){
      const u=this.auroraMat.uniforms;
      u.uTime.value=this.t;
      u.uEnergy.value=this.curAurora*(.55+this.energy*.75);
      u.uColor1.value.copy(this._c1);
      u.uColor2.value.copy(this._c2);
      u.uColor3.value.copy(this._c3);
      u.uFork.value=(this.weights.forking||0)/wSum;
      u.uCompact.value=(this.weights.compacting||0)/wSum;
      if(this.interactive)u.uMouse.value.set(pointerState.x,pointerState.y);
    }

    // Update Bokeh uniforms & positions
    this.mat.uniforms.uTime.value=this.t;
    this.mat.uniforms.uOpacity.value=(this.isLight?this.curOpacity*.75:this.curOpacity)+this.energy*.18;
    this.mat.uniforms.uColor1.value.copy(this._c1);
    this.mat.uniforms.uColor2.value.copy(this._c2);

    const active=[];
    for(const k of CHOREO_KEYS)if(this.weights[k]>.005)active.push([k,this.weights[k]/wSum]);
    const P=this.pos,N=this.N,tmp=[0,0,0];
    const pDamp=reduce?1:(1-Math.exp(-5.0*dt));
    for(let i=0;i<N;i++){
      const ix=i*3;let tx=0,ty=0,tz=0;
      for(let a=0;a<active.length;a++){
        this.choreoPos(active[a][0],i,N,this.t,this.curSpread,tmp);
        const w=active[a][1];tx+=tmp[0]*w;ty+=tmp[1]*w;tz+=tmp[2]*w;
      }
      P[ix]+=(tx-P[ix])*pDamp;P[ix+1]+=(ty-P[ix+1])*pDamp;P[ix+2]+=(tz-P[ix+2])*pDamp;
    }
    this.g.attributes.position.needsUpdate=true;

    // Update smooth silk ribbons
    const wFork=(this.weights.forking||0)/wSum,wComp=(this.weights.compacting||0)/wSum;
    const ribScale=1-wComp*.62;
    for(let r=0;r<this.ribbonCount;r++){
      const rb=this.ribbons[r],RP=rb.pos,seg=this.ribbonSegs;
      rb.mat.uniforms.uColor1.value.copy(r%2===0?this._c1:this._c2);
      rb.mat.uniforms.uColor2.value.copy(r%2===0?this._c2:this._c3);
      rb.mat.uniforms.uOpacity.value=(this.isLight?this.curRibOpacity*.7:this.curRibOpacity)+this.energy*.12;
      const off=r*1.57,forkSep=wFork*(r%2===0?-1.65:1.65);
      for(let k=0;k<seg;k++){
        const u=k/(seg-1),a=(u-.5)*5.6+this.t*.42+off;
        const x=forkSep+Math.sin(a*.75+off)*(3.4*ribScale);
        const y=Math.sin(a*1.35+this.t*.65)*(1.25*ribScale)+((r-1.5)*.18);
        const z=Math.cos(a*1.05-off)*(1.25*ribScale);
        const o=k*3;RP[o]=x;RP[o+1]=y;RP[o+2]=z;
      }
      rb.geo.attributes.position.needsUpdate=true;
    }

    // Update optional subagent constellation nodes in #swarm
    if(this.saMat){
      const sc=Math.min(this.saMax,window.nixState.subagents||0);
      this.saMat.uniforms.uTime.value=this.t;
      this.saMat.uniforms.uOpacity.value=sc>0?.85:0;
      if(sc>0){
        for(let i=0;i<this.saMax;i++){
          const o=i*3;
          if(i<sc){
            const ang=this.t*1.2+(i/sc)*Math.PI*2;
            this.saPos[o]=Math.cos(ang)*2.1;this.saPos[o+1]=Math.sin(ang*1.5)*.65;this.saPos[o+2]=Math.sin(ang)*1.2;
          }else{this.saPos[o]=999;this.saPos[o+1]=999;this.saPos[o+2]=999;}
        }
        this.saGeo.attributes.position.needsUpdate=true;
      }
    }

    if(!reduce)this.pts.rotation.y=this.t*.035;
    this.R.render(this.sc,this.cam);
  }
}
let ambientScene=null,orbScene=null,bootScene=null,waveScene=null,swarmScene=null,heroScene=null;

/* ---- dotted-wave dock (2D canvas, 12-mode phase-reactive) ---- */
function hexLerp(a,b,t){const pa=[parseInt(a.slice(1,3),16),parseInt(a.slice(3,5),16),parseInt(a.slice(5,7),16)],pb=[parseInt(b.slice(1,3),16),parseInt(b.slice(3,5),16),parseInt(b.slice(5,7),16)];return `rgb(${pa.map((v,i)=>Math.round(v+(pb[i]-v)*t)).join(',')})`;}
const WAVES={
  idle:{pal:['#6a9fcb','#2f71e3'],amp:6,freq:.04,speed:1.1,label:'Idle',split:0,taper:0},
  thinking:{pal:['#9b30d6','#6a9fcb'],amp:8,freq:.045,speed:1.35,label:'Thinking',split:0,taper:0},
  planning:{pal:['#8b5cf6','#6a9fcb'],amp:9,freq:.048,speed:1.8,label:'Planning',split:0,taper:0},
  forking:{pal:['#22d3ee','#9b30d6'],amp:11,freq:.055,speed:2.5,label:'Forking',split:1,taper:0},
  running:{pal:['#ff4e8c','#9b30d6'],amp:14,freq:.075,speed:3.4,label:'Running',split:0,taper:0},
  building:{pal:['#ff9a3c','#ff4e8c'],amp:12,freq:.052,speed:2.3,label:'Building',split:0,taper:0},
  designing:{pal:['#ff4e8c','#22d3ee'],amp:12,freq:.055,speed:2.3,label:'Designing',split:0,taper:0},
  researching:{pal:['#22d3ee','#2f71e3'],amp:11,freq:.06,speed:2.2,label:'Researching',split:0,taper:0},
  verifying:{pal:['#7aae66','#2dd4bf'],amp:8,freq:.04,speed:1.7,label:'Verifying',split:0,taper:0},
  pausing:{pal:['#f3c949','#e8975f'],amp:3.2,freq:.032,speed:.18,label:'Paused',split:0,taper:0},
  compacting:{pal:['#2f71e3','#9b30d6'],amp:11,freq:.065,speed:2.6,label:'Compacting',split:0,taper:1},
  responding:{pal:['#6a9fcb','#22d3ee'],amp:11.5,freq:.05,speed:2.5,label:'Responding',split:0,taper:0}
};
class WaveField{
  constructor(canvas){
    this.cv=canvas;this.ctx=canvas.getContext('2d');this.t=0;this.energy=0;this.tEnergy=0;
    this.cfg=WAVES.thinking;this.amp=8;this.freq=.045;this.speed=1.35;this.split=0;this.taper=0;
    this.last=performance.now();this.resize();
    new ResizeObserver(()=>this.resize()).observe(canvas);
    this._f=this.frame.bind(this);requestAnimationFrame(this._f);
  }
  resize(){const w=this.cv.clientWidth||1,h=this.cv.clientHeight||1,dpr=Math.min(devicePixelRatio||1,2);this.cv.width=w*dpr;this.cv.height=h*dpr;this.ctx.setTransform(dpr,0,0,dpr,0,0);this.w=w;this.h=h;}
  set(action,energy){this.cfg=WAVES[normalizeAction(action)]||WAVES.responding;this.tEnergy=energy;}
  frame(now){
    requestAnimationFrame(this._f);
    const dt=Math.min((now-this.last)/1000,.05);this.last=now;
    if(document.hidden||!this.w||!$('#waveDock')?.classList?.contains('on'))return;
    const k=1-Math.exp(-6*dt),c=this.cfg;
    this.energy+=(this.tEnergy-this.energy)*k;
    this.amp+=(c.amp-this.amp)*k;this.freq+=(c.freq-this.freq)*k;this.speed+=(c.speed-this.speed)*k;
    this.split+=(c.split-this.split)*k;this.taper+=(c.taper-this.taper)*k;
    if(!reduce)this.t+=dt*this.speed*(.45+this.energy*.85);
    const ctx=this.ctx,w=this.w,h=this.h,mid=h/2,amp=this.amp*(.5+this.energy*.65);
    ctx.clearRect(0,0,w,h);const N=Math.max(44,Math.floor(w/9));
    for(let layer=0;layer<2;layer++){
      const la=layer?.36:1,ph=layer*1.5;
      for(let i=0;i<=N;i++){
        const frac=i/N,x=frac*w,d=(frac-.5)*4;
        const env=1-this.taper*(1-Math.exp(-d*d*.75));
        const forkShift=(layer?1:-1)*this.split*Math.max(0,frac-.22)*11;
        const y=mid+forkShift+(Math.sin(x*this.freq+this.t+ph)*amp+Math.sin(x*this.freq*2.2+this.t*1.6+ph)*amp*.32)*env;
        const col=hexLerp(c.pal[0],c.pal[1],frac);
        const r=(layer?1.4:2.2)*(.75+.25*Math.sin(this.t*2+i));
        ctx.globalAlpha=la*(.42+.55*this.energy);ctx.fillStyle=col;ctx.shadowColor=col;ctx.shadowBlur=layer?3:8;
        ctx.beginPath();ctx.arc(x,y,Math.max(.5,r),0,7);ctx.fill();
      }
    }
    ctx.globalAlpha=1;ctx.shadowBlur=0;
  }
}

/* ---- animated hero mark: Three.js particle-ribbon N (same curve as make_logo.py) ---- */
class HeroMark{
  constructor(canvas,{isVisible=null,opaque=false}={}){
    this.canvas=canvas;this.ok=false;this.isVisible=isVisible;this.opaque=!!opaque;
    this.energy=.12;this.tEnergy=.12;this.t=0;this.last=performance.now();
    if(!window.THREE||!canvas)return;
    try{this.R=new THREE.WebGLRenderer({canvas,alpha:!this.opaque,antialias:true,powerPreference:'low-power'});if(this.opaque)this.R.setClearColor(document.documentElement.dataset.theme==='light'?0xF3F4F6:0x08080b,1);}catch(e){return;}
    const dpr=Math.min(devicePixelRatio||1,2);this.R.setPixelRatio(dpr);
    this.sc=new THREE.Scene();
    this.cam=new THREE.PerspectiveCamera(40,1,.1,50);this.cam.position.set(0,0,7.2);
    this.group=new THREE.Group();this.sc.add(this.group);
    this.isLight=document.documentElement.dataset.theme==='light';

    // Sample the logo ribbon curve (1000x1000 design space) uniformly by arc length.
    const cubic=(p0,p1,p2,p3,n)=>{const o=[];for(let k=1;k<=n;k++){const t=k/n,m=1-t;
      o.push([m*m*m*p0[0]+3*m*m*t*p1[0]+3*m*t*t*p2[0]+t*t*t*p3[0],m*m*m*p0[1]+3*m*m*t*p1[1]+3*m*t*t*p2[1]+t*t*t*p3[1]]);}return o;};
    const seg=(p0,p1,n)=>{const o=[];for(let k=0;k<=n;k++){const t=k/n;o.push([p0[0]+(p1[0]-p0[0])*t,p0[1]+(p1[1]-p0[1])*t]);}return o;};
    let raw=seg([310,740],[310,320],220);
    raw=raw.concat(cubic([310,320],[310,252],[347.5,250],[378,300],160));
    raw=raw.concat(seg([378,300],[622,700],260).slice(1));
    raw=raw.concat(cubic([622,700],[652.5,750],[690,748],[690,680],160));
    raw=raw.concat(seg([690,680],[690,260],220).slice(1));
    const cum=[0];for(let i=1;i<raw.length;i++)cum.push(cum[i-1]+Math.hypot(raw[i][0]-raw[i-1][0],raw[i][1]-raw[i-1][1]));
    const total=cum[cum.length-1],S=960,pts=[];let j=0;
    for(let k=0;k<=S;k++){const target=total*k/S;while(j<cum.length-2&&cum[j+1]<target)j++;
      const span=cum[j+1]-cum[j],f=span>1e-6?(target-cum[j])/span:0;
      pts.push([raw[j][0]+(raw[j+1][0]-raw[j][0])*f,raw[j][1]+(raw[j+1][1]-raw[j][1])*f]);}
    const W=p=>[(p[0]-500)/105,(500-p[1])/105];

    // Brand gradient stops: amber -> rose -> violet -> blue -> cyan.
    const stops=[[1,.604,.235],[1,.306,.549],[.545,.361,.965],[.18,.486,.965],[.133,.827,.933]];
    const grad=t=>{const x=Math.max(0,Math.min(1,t))*(stops.length-1),i=Math.min(Math.floor(x),stops.length-2),f=x-i;
      return [stops[i][0]+(stops[i+1][0]-stops[i][0])*f,stops[i][1]+(stops[i+1][1]-stops[i][1])*f,stops[i][2]+(stops[i+1][2]-stops[i][2])*f];};

    const N=420,pos=new Float32Array(N*3),aT=new Float32Array(N),aSeed=new Float32Array(N),aSize=new Float32Array(N),aCol=new Float32Array(N*3);
    for(let i=0;i<N;i++){
      const t=Math.random(),fi=t*S,i0=Math.floor(fi),fr=fi-i0;
      const p0=W(pts[i0]),p1=W(pts[Math.min(i0+1,S)]);
      const bx=p0[0]+(p1[0]-p0[0])*fr,by=p0[1]+(p1[1]-p0[1])*fr;
      const ang=Math.random()*6.283,rr=Math.sqrt(Math.random())*.295;
      pos[i*3]=bx+Math.cos(ang)*rr;pos[i*3+1]=by+Math.sin(ang)*rr;pos[i*3+2]=(Math.random()-.5)*.34;
      aT[i]=t;aSeed[i]=Math.random();aSize[i]=.085+Math.random()*.105;
      const c=grad(t);aCol[i*3]=c[0];aCol[i*3+1]=c[1];aCol[i*3+2]=c[2];
    }
    const geo=new THREE.BufferGeometry();
    geo.setAttribute('position',new THREE.BufferAttribute(pos,3));
    geo.setAttribute('aT',new THREE.BufferAttribute(aT,1));
    geo.setAttribute('aSeed',new THREE.BufferAttribute(aSeed,1));
    geo.setAttribute('aSize',new THREE.BufferAttribute(aSize,1));
    geo.setAttribute('aColor',new THREE.BufferAttribute(aCol,3));
    this.mat=new THREE.ShaderMaterial({
      transparent:true,depthWrite:false,blending:this.isLight?THREE.NormalBlending:THREE.AdditiveBlending,
      uniforms:{uTime:{value:0},uEnergy:{value:.12},uPixelRatio:{value:dpr}},
      vertexShader:`attribute float aT;attribute float aSeed;attribute float aSize;attribute vec3 aColor;
        uniform float uTime;uniform float uEnergy;uniform float uPixelRatio;
        varying vec3 vColor;varying float vGlow;
        void main(){
          vec3 p=position;
          float w=uTime*(.9+uEnergy*1.7)+aSeed*6.2831;
          p.x+=sin(w)*.022*(.4+uEnergy);p.y+=cos(w*.8)*.022*(.4+uEnergy);p.z+=sin(w*.6)*.03;
          vec4 mv=modelViewMatrix*vec4(p,1.);
          gl_Position=projectionMatrix*mv;
          float pulse=.8+.2*sin(uTime*2.2+aSeed*12.);
          gl_PointSize=aSize*uPixelRatio*pulse*(1.+uEnergy*.4)*(160./-mv.z);
          vColor=aColor;
          vGlow=.55+.45*sin(aT*18.85-uTime*(1.4+uEnergy*3.6)+aSeed*.5);
        }`,
      fragmentShader:`varying vec3 vColor;varying float vGlow;uniform float uEnergy;
        void main(){
          vec2 q=gl_PointCoord-.5;float d=length(q);
          float a=smoothstep(.5,.06,d);float core=smoothstep(.22,0.,d);
          vec3 col=vColor*(.7+.6*vGlow)+vec3(core*.35);
          gl_FragColor=vec4(col,a*(.5+.5*uEnergy)*(.6+.4*vGlow));
        }`
    });
    this.pts=new THREE.Points(geo,this.mat);this.group.add(this.pts);this.geo=geo;

    // Orbiting starlight motes (echoes the static logo accents).
    const M=10;this.moteN=M;this.moteSeed=[];
    const mp=new Float32Array(M*3),mt=new Float32Array(M),ms=new Float32Array(M),msz=new Float32Array(M),mc=new Float32Array(M*3);
    for(let i=0;i<M;i++){this.moteSeed.push({r:2.55+Math.random()*.7,sp:.12+Math.random()*.2,ph:Math.random()*6.283,y:(Math.random()-.5)*3.4});
      mt[i]=i/M;ms[i]=Math.random();msz[i]=.07+Math.random()*.06;const c=grad(i/M);mc[i*3]=c[0];mc[i*3+1]=c[1];mc[i*3+2]=c[2];}
    const mg=new THREE.BufferGeometry();
    mg.setAttribute('position',new THREE.BufferAttribute(mp,3));
    mg.setAttribute('aT',new THREE.BufferAttribute(mt,1));
    mg.setAttribute('aSeed',new THREE.BufferAttribute(ms,1));
    mg.setAttribute('aSize',new THREE.BufferAttribute(msz,1));
    mg.setAttribute('aColor',new THREE.BufferAttribute(mc,3));
    this.moteGeo=mg;this.motePos=mp;
    this.motes=new THREE.Points(mg,this.mat);this.group.add(this.motes);

    this.ok=true;
    const wrap=canvas.parentElement;if(wrap)wrap.classList.add('has-gl');
    this._resize=this.resize.bind(this);this._ro=new ResizeObserver(this._resize);this._ro.observe(canvas);
    this.resize();
    this._frame=this.frame.bind(this);requestAnimationFrame(this._frame);
  }
  resize(){if(!this.ok)return;const w=this.canvas.clientWidth||1,h=this.canvas.clientHeight||1;
    this.R.setSize(w,h,false);this.cam.aspect=w/h;this.cam.updateProjectionMatrix();}
  setAction(action,energy){if(typeof energy==='number')this.tEnergy=energy;}
  setTheme(light){this.isLight=!!light;if(!this.ok)return;
    this.mat.blending=this.isLight?THREE.NormalBlending:THREE.AdditiveBlending;this.mat.needsUpdate=true;}
  dispose(){this.ok=false;if(this._ro)this._ro.disconnect();
    if(this.geo)this.geo.dispose();if(this.moteGeo)this.moteGeo.dispose();if(this.mat)this.mat.dispose();if(this.R)this.R.dispose();}
  frame(now){
    requestAnimationFrame(this._frame);
    if(!this.ok||document.hidden||(this.isVisible&&!this.isVisible()))return;
    const dt=Math.min((now-this.last)/1000,.05);this.last=now;
    this.energy+=(this.tEnergy-this.energy)*(1-Math.exp(-5*dt));
    if(!reduce)this.t+=dt;
    const t=this.t,e=this.energy;
    this.group.rotation.y=Math.sin(t*.35)*(.12+e*.1);
    this.group.rotation.x=Math.cos(t*.27)*(.06+e*.05);
    this.group.scale.setScalar(1+.025*Math.sin(t*2.6)*e);
    this.mat.uniforms.uTime.value=t;this.mat.uniforms.uEnergy.value=.25+e*.75;
    for(let i=0;i<this.moteN;i++){const s=this.moteSeed[i],a=t*s.sp*(1+e*1.6)+s.ph;
      this.motePos[i*3]=Math.cos(a)*s.r;this.motePos[i*3+1]=s.y+Math.sin(t*.5+s.ph)*.2;this.motePos[i*3+2]=Math.sin(a)*s.r*.5;}
    this.moteGeo.attributes.position.needsUpdate=true;
    this.R.render(this.sc,this.cam);
  }
}

/* ================= Central Action State Synchronization ================= */
let timerInterval=null;
function startRunTimer(){
  clearInterval(timerInterval);
  state.runStartedAt=performance.now();
  const el=$('#waveTimer');if(el)el.textContent='0.0s';
  timerInterval=setInterval(()=>{
    if(!state.streaming||state.paused)return;
    const t=((performance.now()-state.runStartedAt)/1000).toFixed(1)+'s';
    if(el)el.textContent=t;
  },100);
}
function stopRunTimer(){clearInterval(timerInterval);timerInterval=null;}

function setAgentAction(rawAction,{energy,label,sub,tempMs=0}={}){
  const act=normalizeAction(rawAction);
  const cfg=ACTIONS[act]||ACTIONS.idle;
  state.action=act;
  window.nixState.action=act;
  window.nixState.phase=act;
  const e=typeof energy==='number'?energy:(act==='idle'?0.08:(act==='pausing'?0.35:0.92));
  window.nixState.energy=e;

  document.documentElement.style.setProperty('--action-accent',cfg.accent);
  document.documentElement.style.setProperty('--action-accent2',cfg.accent2);
  document.body.classList.toggle('agent-active',act!=='idle');
  document.body.classList.toggle('agent-paused',act==='pausing');

  ambientScene&&ambientScene.setAction(act,e);
  ambientScene&&ambientScene.setAIContext({
    build:state.taskMeta?.task_type||'chat',
    process:act,
    agent:state.profile||'pro',
    model:state.model||'',
    engine:state.activeEngine||state.engine||'nix_cli'
  });
  window.__setMiniMode&&window.__setMiniMode(act);  // minimal AI-reactive backdrop
  orbScene&&orbScene.setAction(act,act==='idle'?0.18:1);
  heroScene&&heroScene.setAction(act,act==='idle'?0.12:1);
  swarmScene&&swarmScene.setAction(act,act==='idle'?0.28:1);
  waveScene&&waveScene.set(act,e);

  const badge=$('#intentBadge');
  if(badge){
    const showBadge=act!=='idle'||state.streaming||(state.taskMeta&&state.taskMeta.task_type!=='chat'&&state.cid);
    badge.classList.toggle('on',!!showBadge);
    const icoKey=act==='idle'?(state.taskMeta?.icon||'chat'):null;
    const bi=badge.querySelector('.iico');
    bi.innerHTML=icoKey?taskSvg(icoKey):actionSvg(act);
    bi.style.setProperty('--ico-c',iconHue(icoKey||act));
    const taskName=state.taskMeta?.label||'Conversation';
    badge.querySelector('.ilbl').textContent=label||(act==='idle'?taskName:(state.streaming&&taskName!=='Conversation'?`${taskName} · ${cfg.label}`:cfg.label));
  }

  const ow=$('#orbWrap');
  if(ow){
    ow.style.setProperty('--halo',cfg.accent2);
    ow.classList.toggle('think',act==='thinking');
    ow.classList.toggle('paused',act==='pausing');
  }
  const wi=$('#waveIco'),wl=$('#waveLabel'),ws=$('#waveSub');
  if(wi){wi.innerHTML=actionSvg(act);wi.style.setProperty('--ico-c',iconHue(act));}
  if(wl)wl.textContent=label||cfg.label;
  if(ws)ws.textContent=sub!==undefined?sub:(state.taskMeta?.label&&state.taskMeta.label!=='Conversation'?state.taskMeta.label:'');
  updateAgentStatus();

  if(tempMs>0){
    clearTimeout(setAgentAction._tm);
    setAgentAction._tm=setTimeout(()=>{if(!state.streaming)setAgentAction('idle');},tempMs);
  }
}
window.nixAction=setAgentAction;

function showWave(_on){
  // Wave dock above chatbox removed per user request.
}

/* ================= opening animation ================= */
function _startBoot2DFallback(cv){
  if(!cv||cv.__fbActive)return;
  cv.__fbActive=true;
  const ctx=cv.getContext('2d');if(!ctx)return;
  const pts=Array.from({length:70},(_,i)=>({a:(i/70)*Math.PI*2,r:60+Math.random()*160,s:0.4+Math.random()*0.9,sz:1.5+Math.random()*2.2}));
  let t=0;
  function draw(){
    const boot=$('#boot');
    if(!boot||boot.classList.contains('gone')){cv.__fbActive=false;return;}
    const dpr=Math.min(devicePixelRatio||1,2);
    const w=cv.clientWidth||window.innerWidth||800,h=cv.clientHeight||window.innerHeight||600;
    if(cv.width!==w*dpr||cv.height!==h*dpr){cv.width=w*dpr;cv.height=h*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);}
    t+=0.025;
    ctx.clearRect(0,0,w,h);
    const g=ctx.createRadialGradient(w/2,h/2,10,w/2,h/2,Math.max(w,h)*0.5);
    g.addColorStop(0,'rgba(99,102,241,0.22)');g.addColorStop(0.5,'rgba(56,189,248,0.08)');g.addColorStop(1,'rgba(0,0,0,0)');
    ctx.fillStyle=g;ctx.fillRect(0,0,w,h);
    for(const p of pts){
      const ang=p.a+t*p.s;
      const x=w/2+Math.cos(ang)*p.r*(1+0.12*Math.sin(t*1.6+p.a));
      const y=h/2+Math.sin(ang)*p.r*0.62;
      ctx.fillStyle='rgba(125,211,252,0.75)';
      ctx.beginPath();ctx.arc(x,y,p.sz,0,Math.PI*2);ctx.fill();
    }
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
}
function runBoot(){
  if(Array.isArray(runBoot._timers)){runBoot._timers.forEach(clearTimeout);}
  runBoot._timers=[];
  const boot=$('#boot');boot.classList.remove('gone');$('#app').classList.remove('ready');
  $('#bootMark').classList.remove('show');$('#bootTitle').classList.remove('show');$('#bootSub').classList.remove('show');
  const cv=$('#bootCanvas');
  if(!bootScene&&window.THREE&&cv){
    bootScene=new NixScene(cv,{count:420,aurora:true,ribbons:4,ptSize:.26,interactive:true,isVisible:()=>!$('#boot').classList.contains('gone')});
  }
  if(bootScene&&bootScene.ok){
    requestAnimationFrame(()=>{bootScene.resize();bootScene.triggerPulse(1.25);});
    bootScene.setAction('designing',1.0);
  }else{
    _startBoot2DFallback(cv);
  }
  const finish=()=>{
    if(Array.isArray(runBoot._timers)){runBoot._timers.forEach(clearTimeout);runBoot._timers=[];}
    boot.classList.add('gone');$('#app').classList.add('ready');
    bootScene&&bootScene.setAction('idle',0);
    ambientScene&&ambientScene.resize();
    heroScene&&heroScene.resize();
  };
  runBoot._finish=finish;
  if(reduce){$('#bootMark').classList.add('show');$('#bootTitle').classList.add('show');$('#bootSub').classList.add('show');runBoot._timers.push(setTimeout(finish,450));return;}
  runBoot._timers.push(setTimeout(()=>{$('#bootMark').classList.add('show');bootScene&&bootScene.ok&&(bootScene.setAction('building',.85),bootScene.triggerPulse(1.0));},380));
  runBoot._timers.push(setTimeout(()=>{$('#bootTitle').classList.add('show');$('#bootSub').classList.add('show');bootScene&&bootScene.ok&&bootScene.setAction('verifying',.55);},950));
  runBoot._timers.push(setTimeout(finish,2200));
}
$('#bootSkip').onclick=()=>{if(runBoot._finish)runBoot._finish();else{$('#boot').classList.add('gone');$('#app').classList.add('ready');}};
const _rbBtn=$('#replayBoot');if(_rbBtn)_rbBtn.onclick=runBoot;

/* ================= navigation ================= */
const TITLES={home:'New Conversation',conversation:'Conversation',scheduled:'Automations',settings:'Settings',editor:'Editor',browser:'Nix Browser',terminal:'Terminal',swarm:'Agent Swarm'};
const navHistory=['home'];
const navForward=[];
function currentTitle(){const c=state.conversations.find(x=>x.id===state.cid);return c?c.title:'';}
function openSettingsModal(tabId){
  const sp=$('#page-settings');
  if(!sp)return;
  sp.classList.add('modal-open');
  document.body.classList.add('settings-modal-open');
  $$('.sidebar .nav[data-page="settings"]').forEach(n=>n.classList.add('on'));
  loadSettings();
  if(window.NixWorkbenchUI&&typeof window.NixWorkbenchUI.openSettingsTab==='function'){
    window.NixWorkbenchUI.openSettingsTab(tabId||'general');
  }
}
function closeSettingsModal(){
  const sp=$('#page-settings');
  if(sp)sp.classList.remove('modal-open');
  document.body.classList.remove('settings-modal-open');
  $$('.sidebar .nav[data-page="settings"]').forEach(n=>n.classList.remove('on'));
}
window.openSettingsModal=openSettingsModal;
window.closeSettingsModal=closeSettingsModal;
function show(page,opts){
  if(DOCK_TOOLS[page]){openDock(page);return;}
  if(page==='settings'){openSettingsModal(opts&&opts.tab);return;}
  closeSettingsModal();
  if(!opts||!opts.fromBack){
    if(navHistory[navHistory.length-1]!==page){
      navHistory.push(page);
      if(navHistory.length>30)navHistory.shift();
      if(!opts||!opts.fromForward)navForward.length=0;
    }
  }
  $$('.page').forEach(p=>{if(p.id!=='page-settings')p.classList.toggle('on',p.id==='page-'+page);});
  $$('.sidebar .nav[data-page]').forEach(n=>n.classList.toggle('on',n.dataset.page===page));
  $('#newConv').classList.toggle('on',page==='home');
  const ab=$('#appbarTitle');if(ab){const sub=page==='conversation'?(currentTitle()||'Conversation'):(page==='home'?(state.project||''):(TITLES[page]||''));ab.textContent=sub?('Nix Agent / '+sub):'Nix Agent';}
  document.body.dataset.page=page;
  if(typeof syncGeminiWorkspaceUI==='function')syncGeminiWorkspaceUI();
  ambientScene&&ambientScene.setLayout(page);
  if(page==='home'&&!state.streaming){
    state.taskMeta={mode:'chat',task_type:'chat',icon:'chat',label:'Conversation'};
    setAgentAction('idle');
  }
  if(page==='conversation'){if(window.innerWidth>1200&&!window._artUserClosed&&!$('#art').classList.contains('on')){$('#art').classList.add('on');const a=$('#artToggle');a&&a.classList.add('on');activateDock(dockActive);}orbScene&&orbScene.resize();waveScene&&waveScene.resize();}
  if(page==='scheduled')loadTasks();
  if(page==='editor')loadTree();
  if(page==='browser'){const c=$('#nixBrowserRoot');if(c&&typeof window.mountLiveBrowser==='function')window.mountLiveBrowser(c);}
  if(page==='terminal')ensureTerminal();
  if(page==='swarm'){const c=$('#page-swarm .swarm-page');if(c&&typeof window.mountSwarmBoard==='function')window.mountSwarmBoard(c);else loadSwarms();}
  if(page==='home'||page==='conversation')restoreDraft();
  if(typeof updateTurnRail==='function')updateTurnRail();
  if(page!=='conversation'){const sb=$('#agyScrollBottomBtn');if(sb)sb.classList.remove('on');}
}
function nixNavigateBack(){
  const sp=$('#page-settings');
  if(sp&&sp.classList.contains('modal-open')){closeSettingsModal();return true;}
  const liveOv=$('#liveConvOverlay');
  if(liveOv&&liveOv.classList.contains('on')){stopLiveConversation();return true;}
  const logM=$('#updSimpleLogModal');
  if(logM&&logM.style.display==='flex'){logM.style.display='none';return true;}
  const updM=$('#updateModal');
  if(updM&&updM.style.display==='flex'&&!_updModalBusy){updM.style.display='none';return true;}
  if(openPopId){closePops();return true;}
  const cogDr=$('#nixCogDrawer');
  if(cogDr&&cogDr.classList.contains('open')){cogDr.classList.remove('open');return true;}
  const art=$('#art');
  if(art&&art.classList.contains('on')&&window.innerWidth<=1200){art.classList.remove('on');return true;}
  if(navHistory.length>1){
    const cur=navHistory.pop();
    if(cur)navForward.push(cur);
    const prev=navHistory[navHistory.length-1]||(state.cid?'conversation':'home');
    show(prev,{fromBack:true});
    return true;
  }
  const cur=document.body.dataset.page||'home';
  if(cur!=='home'){
    navForward.push(cur);
    show(state.cid&&cur!=='conversation'?'conversation':'home',{fromBack:true});
    return true;
  }
  return false;
}
function nixNavigateForward(){
  if(!navForward.length)return false;
  const next=navForward.pop();
  if(next){show(next,{fromForward:true});return true;}
  return false;
}
window.nixNavigateBack=nixNavigateBack;
window.nixNavigateForward=nixNavigateForward;
if($('#settingsBackBtn'))$('#settingsBackBtn').onclick=()=>closeSettingsModal();
$$('button[data-page], .nav[data-page]').forEach(n=>n.addEventListener('click',e=>{
  e.stopPropagation();
  const target=n.dataset.page;
  if(target==='settings'){
    const sp=$('#page-settings');
    if(sp&&sp.classList.contains('modal-open'))closeSettingsModal();
    else openSettingsModal('general');
    return;
  }
  show(target);
}));
const _oe=$('#openEditor');if(_oe)_oe.onclick=()=>show('editor');
$('#backHome').onclick=()=>nixNavigateBack();
if(window.innerWidth<=900)document.body.classList.add('side-collapsed');
const toggleSide=(manual=true)=>{
  if(manual)window._sideUserSet=true;
  const collapsed=document.body.classList.toggle('side-collapsed');
  const btn=$('#sideToggle2');
  if(btn){btn.setAttribute('aria-expanded',String(!collapsed));btn.title=collapsed?'Expand Sidebar':'Collapse Sidebar';}
  setTimeout(()=>ambientScene&&ambientScene.resize(),330);
};
$('#sideToggle').onclick=toggleSide;$('#sideToggle2').onclick=toggleSide;
if($('#railBackBtn'))$('#railBackBtn').onclick=()=>nixNavigateBack();
if($('#railFwdBtn'))$('#railFwdBtn').onclick=()=>nixNavigateForward();
if($('#abBackBtn'))$('#abBackBtn').onclick=()=>nixNavigateBack();
if($('#abFwdBtn'))$('#abFwdBtn').onclick=()=>nixNavigateForward();
if($('#abSearchBtn'))$('#abSearchBtn').onclick=()=>{const c=$('#convSearch');if(c){if(document.body.classList.contains('side-collapsed'))toggleSide(true);c.focus();c.select();}};
if($('#railSearchBtn'))$('#railSearchBtn').onclick=()=>{const c=$('#convSearch');if(c){if(document.body.classList.contains('side-collapsed'))toggleSide(true);c.focus();c.select();}};
if($('#projFilterBtn'))$('#projFilterBtn').onclick=()=>{const c=$('#convSearch');if(c){if(document.body.classList.contains('side-collapsed'))toggleSide(true);c.focus();c.select();}};
try{localStorage.removeItem('nix.composerMode');}catch{}
if($('#appbarCogBtn'))$('#appbarCogBtn').onclick=(e)=>{e.stopPropagation();$('#nixCogFab')?.click();};
function setTheme(light){
  const isLight=light===true||light==='light';
  const theme=isLight?'light':'dark';
  document.documentElement.dataset.theme=theme;
  const meta=document.querySelector('meta[name="color-scheme"]');
  if(meta)meta.setAttribute('content',theme);
  localStorage.setItem('nix.theme',theme);
  ambientScene&&ambientScene.setTheme(isLight);
  heroScene&&heroScene.setTheme(isLight);
  orbScene&&orbScene.setTheme(isLight);
  swarmScene&&swarmScene.setTheme(isLight);
  bootScene&&bootScene.setTheme(isLight);
  const tb2=$('#themeBtn2');
  if(tb2)tb2.textContent=isLight?'Switch to Dark':'Switch to Light';
  window.dispatchEvent(new CustomEvent('nix:theme-change',{detail:{theme,light:isLight}}));
}
const flipTheme=()=>{
  const curLight=document.documentElement.dataset.theme==='light';
  setTheme(!curLight);
  toast(curLight?'Switched to Dark theme':'Switched to Light theme');
};
const _tb=$('#themeBtn');if(_tb)_tb.onclick=flipTheme;
const _tb2=$('#themeBtn2');if(_tb2)_tb2.onclick=flipTheme;
setTheme(localStorage.getItem('nix.theme')==='light');
const _at=$('#artToggle');if(_at)_at.onclick=()=>{
  const open=$('#art').classList.toggle('on');window._artUserClosed=!open;
  _at.classList.toggle('on',open);
  if(open)renderArt();
};

/* ---- overview drawer: page-independent, resizable, responsive ---- */
(function(){
  const art=$('#art'),main=document.querySelector('.main'),h=$('#artResize');if(!art||!main)return;
  const clamp=w=>Math.max(280,Math.min(w,Math.max(360,Math.round(main.clientWidth*.68))));
  const saved=parseInt(localStorage.getItem('nix.artW')||'420',10);
  const setW=w=>document.documentElement.style.setProperty('--art-w',clamp(w)+'px');setW(saved);
  const syncExpandBtn=()=>{
    const eb=$('#artExpandBtn');if(!eb)return;
    const exp=main.classList.contains('art-expanded');
    eb.classList.toggle('on',exp);
    eb.setAttribute('aria-pressed',String(exp));
    eb.title=exp?'Restore Split View':'Expand Workspace Panel';
  };
  const sync=()=>{
    const isOpen=art.classList.contains('on');
    main.classList.toggle('art-open',isOpen);
    if(!isOpen)main.classList.remove('art-expanded');
    const b=$('#artToggle');
    if(b){b.classList.toggle('on',isOpen);b.setAttribute('aria-expanded',isOpen);}
    syncExpandBtn();
  };
  new MutationObserver(sync).observe(art,{attributes:true,attributeFilter:['class']});sync();
  const eb=$('#artExpandBtn');
  if(eb)eb.onclick=e=>{
    e.stopPropagation();
    if(eb._lastExp&&Date.now()-eb._lastExp<60)return;
    eb._lastExp=Date.now();
    if(!art.classList.contains('on'))art.classList.add('on');
    const next=!main.classList.contains('art-expanded');
    main.classList.toggle('art-expanded',next);
    syncExpandBtn();
    setTimeout(()=>{ambientScene&&ambientScene.resize();waveScene&&waveScene.resize();},260);
  };
  h.addEventListener('pointerdown',e=>{e.preventDefault();if(main.classList.contains('art-expanded')){main.classList.remove('art-expanded');syncExpandBtn();}h.setPointerCapture(e.pointerId);h.classList.add('drag');document.body.classList.add('art-dragging');});
  h.addEventListener('pointermove',e=>{if(!h.hasPointerCapture(e.pointerId))return;setW(main.getBoundingClientRect().right-e.clientX);});
  const end=e=>{h.classList.remove('drag');document.body.classList.remove('art-dragging');const w=parseInt(getComputedStyle(document.documentElement).getPropertyValue('--art-w'),10);if(w)localStorage.setItem('nix.artW',w);};
  h.addEventListener('pointerup',end);h.addEventListener('pointercancel',end);
  h.addEventListener('dblclick',()=>{setW(420);localStorage.setItem('nix.artW',420);});
  window.addEventListener('resize',()=>setW(parseInt(getComputedStyle(document.documentElement).getPropertyValue('--art-w'),10)||420));
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&art.classList.contains('on')&&window.innerWidth<=1100&&!/INPUT|TEXTAREA/.test(document.activeElement.tagName)){art.classList.remove('on');window._artUserClosed=true;}});
})();
/* ================= right workspace dock: tabbed tools + context ================= */
const DOCK_TOOLS={
  terminal:{init:()=>ensureTerminal(),refresh:null},
  browser:{init:()=>{const c=$('#dockPanes [data-pane="browser"] .browser-page')||$('#nixBrowserRoot');if(c&&typeof window.mountLiveBrowser==='function')window.mountLiveBrowser(c);},refresh:()=>{const c=$('#dockPanes [data-pane="browser"] .browser-page')||$('#nixBrowserRoot');if(c&&typeof window.mountLiveBrowser==='function')window.mountLiveBrowser(c);}},
  swarm:{init:()=>{const c=$('#dockPanes [data-pane="swarm"] .swarm-page')||$('#page-swarm .swarm-page');if(c&&typeof window.mountSwarmBoard==='function')window.mountSwarmBoard(c);else loadSwarms();},refresh:()=>{const c=$('#dockPanes [data-pane="swarm"] .swarm-page')||$('#page-swarm .swarm-page');if(c&&typeof window.mountSwarmBoard==='function')window.mountSwarmBoard(c);else loadSwarms();}},
  automation:{init:()=>loadTasks(),refresh:()=>loadTasks()}
};
const DOCK_LABEL={terminal:'Terminal',browser:'Browser',swarm:'Swarm',automation:'Automation','side-question':'Side Question',plugins:'Plugins'};
const ART_BODY_TABS=new Set(['overview','plan','files','review','memory','side-question','plugins']);
let dockActive='overview';
function dockPane(tool){
  const panes=$('#dockPanes');if(!panes)return null;
  let p=panes.querySelector(`[data-pane="${tool}"]`);
  if(!p){
    p=document.createElement('div');p.className='dock-pane';p.dataset.pane=tool;panes.appendChild(p);
    // Relocate the existing tool UI into the dock (preserves IDs + listeners).
    const src={terminal:'#page-terminal .terminal-page',browser:'#page-browser .browser-page',swarm:'#page-swarm .swarm-page'}[tool];
    const el=src&&$(src);
    if(el)p.appendChild(el);
    else if(tool==='automation'){
      const wrap=document.createElement('div');wrap.className='listpage';
      const page=$('#page-scheduled');while(page&&page.firstChild)wrap.appendChild(page.firstChild);
      p.appendChild(wrap);
    }
  }
  return p;
}
function dockTabBtn(tool){return $(`#artTabs button[data-dock="${tool}"]`);}
function activateDock(key){
  if(!DOCK_TOOLS[key]&&!ART_BODY_TABS.has(key))return;
  dockActive=key;
  const isTool=!!DOCK_TOOLS[key];
  $$('#artTabs button').forEach(b=>b.classList.toggle('on',isTool?b.dataset.dock===key:!!b.dataset.t&&b.dataset.t===key));
  const panes=$('#dockPanes'),body=$('#artBody');
  if(isTool){
    panes.classList.add('on');body.style.display='none';
    $$('.dock-pane',panes).forEach(p=>p.classList.toggle('on',p.dataset.pane===key));
    const cfg=DOCK_TOOLS[key];if(cfg.init){cfg.init();cfg.init=null;}
    else if(cfg.refresh)cfg.refresh();
  }else{
    panes.classList.remove('on');body.style.display='';
    renderArt();
  }
  localStorage.setItem('nix.dockActive',key);
  window.dispatchEvent(new CustomEvent('nix:dock-change',{detail:{active:key,isTool}}));
  setTimeout(()=>{ambientScene&&ambientScene.resize();waveScene&&waveScene.resize();},360);
}
function openDock(tool,{fromHome=false}={}){
  // Always keep a chat session on the left — never replace it with a full tool page.
  if(window.innerWidth<1000&&!document.body.classList.contains('side-collapsed'))toggleSide(false);
  if(fromHome||(!state.cid&&document.body.dataset.page!=='conversation')){show('conversation');}
  else if(!['conversation','home'].includes(document.body.dataset.page))show(state.cid?'conversation':'home');
  const art=$('#art');if(art&&!art.classList.contains('on'))art.classList.add('on');
  window._artUserClosed=false;const a=$('#artToggle');a&&a.classList.add('on');
  if(DOCK_TOOLS[tool]){
    const tb=dockTabBtn(tool);if(tb)tb.style.display='';
    dockPane(tool);
    const open=new Set(safeJsonParse(localStorage.getItem('nix.dockOpen')||'[]',[]));open.add(tool);
    localStorage.setItem('nix.dockOpen',JSON.stringify([...open]));
  }
  activateDock(tool);
}
window.activateDock=activateDock;
window.openDock=openDock;
function closeDockTab(tool){
  const btn=dockTabBtn(tool);if(btn)btn.style.display='none';
  const p=$('#dockPanes')?.querySelector(`[data-pane="${tool}"]`);if(p)p.classList.remove('on');
  const open=new Set(safeJsonParse(localStorage.getItem('nix.dockOpen')||'[]',[]));open.delete(tool);
  localStorage.setItem('nix.dockOpen',JSON.stringify([...open]));
  if(dockActive===tool){const rest=[...open];activateDock(rest.length?rest[rest.length-1]:'overview');}
  window.dispatchEvent(new CustomEvent('nix:dock-change',{detail:{closed:tool,active:dockActive}}));
}
window.closeDockTab=closeDockTab;
function initDock(){
  const savedOpen=safeJsonParse(localStorage.getItem('nix.dockOpen')||'[]',[]);
  for(const tool of savedOpen){dockPane(tool);const b=dockTabBtn(tool);if(b)b.style.display='';}
  const savedActive=localStorage.getItem('nix.dockActive')||'overview';
  if(DOCK_TOOLS[savedActive])openDock(savedActive);else activateDock(savedActive);
  $$('#artTabs button').forEach(b=>{
    b.onclick=e=>{
      if(e.target.closest('.tab-x')){e.stopPropagation();closeDockTab(b.dataset.dock);return;}
      if(b.dataset.dock){openDock(b.dataset.dock);}else{activateDock(b.dataset.t);}
    };
  });
  $$('.dock-nav').forEach(n=>n.onclick=e=>{e.stopPropagation();openDock(n.dataset.dock,{fromHome:document.body.dataset.page==='home'});});
  const dc=$('#dockClose');if(dc)dc.onclick=()=>{const art=$('#art');art&&art.classList.remove('on');window._artUserClosed=true;};
}
function toast(msg){const t=$('#toast');t.textContent=msg;t.classList.add('on');clearTimeout(t._h);t._h=setTimeout(()=>t.classList.remove('on'),2400);}

/* ================= quick-start hero pills ================= */
const QUICK_STARTERS=[
  {icon:'responding',label:'Live Conversation',action:'live'},
  {icon:'ui_prototype',label:'UI Prototype',prompt:'Design and build a minimalist interactive HTML UI prototype '},
  {icon:'research',label:'Research Codebase',prompt:'Explore this workspace in parallel and explain how the agent architecture works.'},
  {icon:'plan',label:'Architecture Plan',prompt:'Create a clear architectural plan before modifying '},
  {icon:'bug_fix',label:'Debug & Fix',prompt:'Audit and fix issues in '}
];
function buildQuickChips(){
  const box=$('#quickChips');if(!box)return;
  box.innerHTML='';
  for(const q of QUICK_STARTERS){
    const b=document.createElement('button');
    b.className='qchip';
    b.style.setProperty('--ico-c',iconHue(q.icon));
    b.innerHTML=`<span class="qico">${taskSvg(q.icon)}</span><span>${q.label}</span>`;
    b.onclick=()=>{
      if(q.action==='live'){startLiveConversation();return;}
      const comp=document.querySelector('[data-composer="home"]');
      const ta=comp&&comp.querySelector('textarea');
      if(ta){ta.value=q.prompt;ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';updateComposerDetect(comp,ta.value);syncSendButtons();ta.focus();}
    };
    box.appendChild(b);
  }
}

/* ================= composer, context chips & @mention autocomplete ================= */
const ICO={folder:'<svg class="icon" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  chev:'<svg class="icon" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
  plus:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  spark:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 3l2.2 5.4L20 10l-5.8 1.6L12 17l-2.2-5.4L4 10l5.8-1.6z"/></svg>',
  shield:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/></svg>',
  brain:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 4a4 4 0 0 0-4 4 3 3 0 0 0-1 5.8A3 3 0 0 0 12 19a3 3 0 0 0 5-5.2A3 3 0 0 0 16 8a4 4 0 0 0-4-4z"/></svg>',
  mic:'<svg class="icon" viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg>',
  live:'<svg class="icon" viewBox="0 0 24 24"><path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/></svg>',
  send:'<svg class="ary" viewBox="0 -960 960 960"><path d="M665.08-450H180v-60H665.08L437.23-737.85L480-780L780-480L480-180l-42.77-42.15L665.08-450Z"/></svg>'};
/* Exact icon geometry from the composer controls in the captured renderer. */
const REAL_ICO={
  plus:'<svg viewBox="0 -960 960 960" fill="currentColor" class="ri"><path d="M450-450H250q-12.75,0-21.37-8.63T220-480.01t8.62-21.37T250-510H450V-710q0-12.75 8.63-21.37T480.01-740t21.37,8.62T510-710v200H710q12.75,0 21.37,8.63T740-479.99t-8.62,21.37T710-450H510v200q0,12.75-8.63,21.37T479.99-220t-21.37-8.62T450-250V-450Z"/></svg>',
  chev:'<svg viewBox="0 -960 960 960" fill="currentColor" class="ri ri-chev"><path d="M480-357.85L253.85-584L296-626.15l184,184l184-184L706.15-584L480-357.85Z"/></svg>',
  shield:'<svg viewBox="0 -960 960 960" fill="currentColor" class="ri"><path d="M502.92-344.77q9.38-9.38 9.38-22.92t-9.38-22.92T480-400t-22.92,9.38t-9.38,22.92t9.38,22.92T480-335.39t22.92-9.38ZM450-471.54h60V-664.61H450v193.08Zm30,370.77Q350.23-136.16 265.12-253.54T180-516V-746.15L480-858.46L780-746.15V-516q0,145.08-85.11,262.46T480-100.77ZM480-164q104-33 172-132t68-220V-705L480-794.62L240-705v189q0,121 68,220T480-164Zm0-315.62Z"/></svg>',
  mic:'<svg viewBox="0 -960 960 960" fill="currentColor" class="ri"><path d="M409.04-449.04Q380-478.08 380-520V-760q0-41.92 29.04-70.96T480-860t70.96,29.04T580-760v240q0,41.92-29.04,70.96T480-420t-70.96-29.04ZM480-640ZM450-130V-261.85q-99-11.31-164.5-84.92T220-520h60q0,83 58.5,141.5T480-320t141.5-58.5T680-520h60q0,99.61-65.5,173.23T510-261.85V-130H450Zm58.5-361.5Q520-503 520-520V-760q0-17-11.5-28.5T480-800t-28.5,11.5T440-760v240q0,17 11.5,28.5T480-480t28.5-11.5Z"/></svg>',
  wave:'<svg viewBox="0 -960 960 960" fill="none" class="ri ri-wave"><g transform="translate(34, -48)"><rect x="167.8" y="-575.2" width="82" height="350" rx="41" fill="currentColor"/><rect x="359.8" y="-662.7" width="82" height="525" rx="41" fill="currentColor"/><rect x="551.8" y="-512.7" width="82" height="225" rx="41" fill="currentColor"/></g></svg>',
  close:'<svg viewBox="0 -960 960 960" fill="currentColor" class="ri"><path d="M480-437.85L277.08-234.92q-8.31,8.31-20.88,8.5t-21.27-8.5T226.23-256t8.69-21.08L437.85-480L234.92-682.92q-8.31-8.31-8.5-20.88t8.5-21.27T256-733.77t21.08,8.69L480-522.15L682.92-725.08q8.31-8.31 20.88-8.5t21.27,8.5T733.77-704t-8.69,21.08L522.15-480L725.08-277.08q8.31,8.31 8.5,20.88t-8.5,21.27T704-226.23t-21.08-8.69L480-437.85Z"/></svg>'
};
function shortModel(id){
  const mObj=(state.models||[]).find(x=>x.id===id);
  const raw=(mObj&&mObj.name)||String(id||'').split('/').pop();
  return raw
    .replace(/\s*\((low|medium|high|extra\s*high|nix cli|gemini direct|custom openai|thinking|\d+%)\)/gi,'')
    .replace(/-(low|medium|high|extra-high)$/i,'')
    .replace(/\s{2,}/g,' ')
    .trim();
}

async function loadWorkspaceFiles(){
  try{const d=await API.get('/api/files');state.files=d.files||[];}catch{}
}
window._nixUploadedMeta=window._nixUploadedMeta||{};
function _fmtBytes(n){
  const b=Number(n)||0;
  if(b>=1048576)return (b/1048576).toFixed(1)+' MB';
  if(b>=1024)return Math.round(b/1024)+' KB';
  return b+' B';
}
function _fmtDur(sec){
  const s=Math.max(0,Math.round(Number(sec)||0));
  if(!s)return '';
  const m=Math.floor(s/60),r=s%60;
  return `${m}:${r<10?'0':''}${r}`;
}
function renderContextChips(){
  $$('.ctx-chips').forEach(box=>{
    box.innerHTML='';
    box.classList.toggle('has-items',state.contextFiles.length>0);
    for(const f of state.contextFiles){
      const meta=window._nixUploadedMeta[f];
      const isImg=/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(f)||(meta&&meta.kind==='image')||(meta&&String(meta.mime||'').startsWith('image/'));
      const isVid=/\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(f)||(meta&&meta.kind==='video');
      const label=meta?meta.name:String(f).split(/[\\/]/).pop();
      if(isImg){
        const thumbSrc=(meta&&(meta.previewUrl||meta.dataUrl))||('/api/artifact/file?path='+encodeURIComponent(meta&&meta.path?meta.path:f));
        const wrap=document.createElement('div');
        wrap.className='ctx-img-thumb';
        wrap.title=label;
        wrap.innerHTML=`<img src="${esc(thumbSrc)}" alt="${esc(label)}" /><button type="button" class="ctx-img-rm" title="Remove image" aria-label="Remove ${esc(label)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button>`;
        wrap.querySelector('.ctx-img-rm').onclick=(ev)=>{ev.stopPropagation();state.contextFiles=state.contextFiles.filter(x=>x!==f);renderContextChips();};
        box.appendChild(wrap);
        continue;
      }
      const el=document.createElement('span');el.className='ctx-chip'+(isVid?' ctx-video':'');
      const extra=meta?((meta.duration_sec?_fmtDur(meta.duration_sec)+' · ':'')+_fmtBytes(meta.size)):'';
      const ico=isVid
        ?'<svg class="icon" viewBox="0 0 24 24" style="color:#60a5fa"><rect x="2" y="4" width="20" height="16" rx="2.5"/><path d="M10 9l5 3-5 3z" fill="currentColor" stroke="none"/></svg>'
        :fileIconSvg(f);
      el.innerHTML=`<span class="ficon">${ico}</span><span class="ctx-lbl"></span>${extra?`<span class="ctx-meta" style="font-size:10.5px;color:var(--muted);margin-left:4px">${esc(extra)}</span>`:''}<button class="rm" title="Remove"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>`;
      el.querySelector('.ctx-lbl').textContent=label;
      el.title=f;
      el.querySelector('.rm').onclick=()=>{state.contextFiles=state.contextFiles.filter(x=>x!==f);renderContextChips();};
      box.appendChild(el);
    }
  });
}
function addContextFile(path){
  if(!path||state.contextFiles.includes(path))return;
  if(state.contextFiles.length>=5){toast('Up to 5 context files per turn.');return;}
  state.contextFiles.push(path);renderContextChips();
}
window.addContextFile=addContextFile;
function _ensureGlobalFileInput(){
  let inp=$('#nixGlobalFileInput');
  if(!inp){
    inp=document.createElement('input');
    inp.type='file';
    inp.id='nixGlobalFileInput';
    inp.multiple=true;
    inp.accept='video/*,image/*,audio/*,.mp4,.mov,.mkv,.webm,.pdf,.txt,.md,.json,.py,.js,.jsx,.ts,.tsx,.html,.css,.csv,.zip,.pptx';
    inp.style.display='none';
    document.body.appendChild(inp);
    inp.addEventListener('change',()=>{
      if(inp.files&&inp.files.length){
        uploadFilesToNix(inp.files);
        inp.value='';
      }
    });
  }
  return inp;
}
async function uploadFilesToNix(fileList){
  const files=Array.from(fileList||[]);
  if(!files.length)return [];
  const uploaded=[];
  for(const file of files){
    if(state.contextFiles.length>=5){toast('Up to 5 files attached per turn.');break;}
    const isImageFile=(file.type&&file.type.startsWith('image/'))||/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(file.name||'');
    const previewUrl=isImageFile?URL.createObjectURL(file):'';
    if(!isImageFile)toast(`Uploading ${file.name} (${_fmtBytes(file.size)})…`);
    try{
      const resp=await fetch('/api/upload?filename='+encodeURIComponent(file.name),{
        method:'POST',
        headers:{
          'Content-Type':file.type||'application/octet-stream',
          'X-Filename':encodeURIComponent(file.name)
        },
        body:file
      });
      const data=await resp.json().catch(()=>({ok:false,error:'Invalid server response'}));
      if(!resp.ok||!data.ok){
        toast('Upload failed: '+(data.error||('HTTP '+resp.status)));
        continue;
      }
      if(previewUrl)data.previewUrl=previewUrl;
      if(isImageFile)data.kind='image';
      const key=data.rel_path||data.path;
      window._nixUploadedMeta[key]=data;
      addContextFile(key);
      uploaded.push(data);
      if(!isImageFile){
        const dur=data.duration_sec?` · ${_fmtDur(data.duration_sec)}`:'';
        toast(`Attached ${data.name}${dur} (${_fmtBytes(data.size)})`);
      }
      window.dispatchEvent(new CustomEvent('nix:upload-complete',{detail:data}));
    }catch(err){
      toast('Upload error: '+(err&&err.message?err.message:err));
    }
  }
  return uploaded;
}
window.uploadFilesToNix=uploadFilesToNix;
window.openNixFilePicker=(accept)=>{
  const inp=_ensureGlobalFileInput();
  if(accept)inp.accept=accept;
  else inp.accept='video/*,image/*,audio/*,.mp4,.mov,.mkv,.webm,.pdf,.txt,.md,.json,.py,.js,.jsx,.ts,.tsx,.html,.css,.csv,.zip,.pptx';
  inp.click();
};
window.consumeNixContextFiles=()=>{
  const attached=[...state.contextFiles];
  const meta=attached.map(f=>window._nixUploadedMeta[f]||{rel_path:f,name:String(f).split(/[\\/]/).pop()});
  state.contextFiles=[];
  renderContextChips();
  return {files:attached,meta};
};

const AGY_SLASH_COMMANDS=[
  {cmd:'/swarm',desc:'Spawn multi-agent swarm collaboration',cat:'Commands'},
  {cmd:'/compact',desc:'Summarize and compact conversation context',cat:'Commands'},
  {cmd:'/goal',desc:'Run autonomous long-running goal loop',cat:'Commands'},
  {cmd:'/plan',desc:'Create step-by-step plan before execution',cat:'Commands'},
  {cmd:'/grill-me',desc:'Interactive interview to align design decisions',cat:'Commands'},
  {cmd:'/boost',desc:'High-effort deep reasoning mode',cat:'Commands'},
  {cmd:'/teamwork',desc:'Delegate parallel specialist subagents',cat:'Commands'},
  {cmd:'/browser',desc:'Live browser automation & visual verification',cat:'Commands'},
  {cmd:'/schedule',desc:'Create recurring cron or one-shot timer',cat:'Commands'},
  {cmd:'/learn',desc:'Persist learned workflow or rule for future tasks',cat:'Commands'}
];
let mentionState={open:false,kind:'mention',ta:null,comp:null,start:0,items:[],idx:0};
function _ensureSlashPop(){
  let p=$('#pop-slash');
  if(!p){
    p=document.createElement('div');
    p.id='pop-slash';
    p.className='pop';
    p.setAttribute('role','listbox');
    p.setAttribute('aria-label','Typeahead menu');
    document.body.appendChild(p);
  }
  return p;
}
function closeMention(){
  const p=$('#pop-mention');if(p)p.classList.remove('open');
  const s=$('#pop-slash');if(s)s.classList.remove('open');
  mentionState.open=false;
}
function _loadMcpServersOnce(){
  if(state._mcpLoaded)return;
  state._mcpLoaded=true;
  API.get('/api/mcp/servers').then(d=>{state.mcpServers=d.servers||d.mcp||[];}).catch(()=>{});
}
function openSlashFor(ta,comp){
  const pos=ta.selectionStart||0,before=ta.value.slice(0,pos);
  const m=before.match(/(^|\s)\/([a-zA-Z0-9_-]*)$/);
  if(!m)return false;
  const q=(m[2]||'').toLowerCase();
  const start=pos-m[2].length-1;
  if(!state.skills||!state.skills.length)loadSkills();
  const skillItems=(state.skills||[]).map(sk=>{
    const nm=typeof sk==='string'?sk:(sk.name||sk.id||'');
    const desc=typeof sk==='string'?'Skill':(sk.description||'Agent skill');
    return {cmd:'/'+nm,desc,cat:'Skills'};
  }).filter(x=>x.cmd.length>1);
  const seen=new Set();
  const all=[...AGY_SLASH_COMMANDS,...skillItems].filter(it=>{
    const k=it.cmd.toLowerCase();
    if(seen.has(k))return false;
    seen.add(k);
    return !q||k.slice(1).includes(q)||(it.desc||'').toLowerCase().includes(q);
  }).slice(0,14);
  if(!all.length){closeMention();return true;}
  const pm=$('#pop-mention');if(pm)pm.classList.remove('open');
  mentionState={open:true,kind:'slash',ta,comp,start,items:all,idx:0};
  const pop=_ensureSlashPop();
  pop.setAttribute('aria-label','Typeahead menu');
  let h='',lastCat='';
  all.forEach((it,i)=>{
    if(it.cat!==lastCat){lastCat=it.cat;h+=`<div class="agy-ta-cat">${esc(it.cat)}</div>`;}
    h+=`<button type="button" role="option" class="pop-item agy-ta-item${i===0?' active':''}" data-sidx="${i}"><span class="agy-ta-ico"><svg class="icon" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M14.5 7.5l-5 9"/></svg></span><span class="agy-ta-body"><span class="agy-ta-title">${esc(it.cmd)}</span><span class="agy-ta-desc">${esc(it.desc)}</span></span><span class="agy-ta-badge">${it.cat==='Skills'?'Skill':'Action'}</span></button>`;
  });
  pop.innerHTML=h;
  pop.querySelectorAll('[data-sidx]').forEach(b=>b.onclick=()=>pickSlash(all[+b.dataset.sidx]));
  positionPop(pop,ta);
  return true;
}
function pickSlash(item){
  if(!mentionState.ta||!item)return;
  const ta=mentionState.ta,pos=ta.selectionStart||0;
  const before=ta.value.slice(0,mentionState.start),after=ta.value.slice(pos);
  const ins=item.cmd+' ';
  ta.value=before+ins+after.replace(/^\s+/,'');
  ta.selectionStart=ta.selectionEnd=(before+ins).length;
  ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
  updateComposerDetect(mentionState.comp,ta.value);
  syncSendButtons();
  closeMention();ta.focus();
}
function openMentionFor(ta,comp){
  if(openSlashFor(ta,comp))return;
  const pos=ta.selectionStart||0,before=ta.value.slice(0,pos);
  const m=before.match(/(?:^|\s)@([^\s]*)$/);
  if(!m){closeMention();return;}
  const q=(m[1]||'').toLowerCase();
  const start=pos-m[1].length-1;
  if(!state.files.length)loadWorkspaceFiles();
  if(!state.skills||!state.skills.length)loadSkills();
  _loadMcpServersOnce();
  const items=[];
  const pushCat=(cat,list,max)=>{
    let n=0;
    for(const it of list){
      if(n>=max)break;
      const hay=(it.label+' '+(it.sub||'')).toLowerCase();
      if(!q||hay.includes(q)){items.push({...it,cat});n++;}
    }
  };
  pushCat('Files',(state.files||[]).map(f=>({type:'file',value:f,label:f.split('/').pop(),sub:f.includes('/')?f.slice(0,f.lastIndexOf('/')):'',ico:fileIconSvg(f)})),6);
  const folders=[...new Set((state.files||[]).filter(f=>f.includes('/')).map(f=>f.slice(0,f.lastIndexOf('/'))))];
  pushCat('Folders',folders.map(d=>({type:'folder',value:d,label:d,sub:'Folder',ico:ICO.folder})),3);
  pushCat('Projects',(state.projects||[]).map(p=>({type:'project',value:p,label:p,sub:'Project',ico:ICO.folder})),3);
  pushCat('Conversations',(state.conversations||[]).map(c=>({type:'conversation',value:c.title||c.id,label:c.title||'Untitled',sub:'Conversation',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>'})),3);
  pushCat('Terminals',[{type:'terminal',value:'terminal',label:'Terminal',sub:'Active workspace shell',ico:'<svg class="icon" viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>'}],1);
  pushCat('Rules',(state.rules||['user_global']).map(r=>{const nm=typeof r==='string'?r:(r.name||'rule');return {type:'rule',value:nm,label:nm,sub:'Rule',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>'};}),2);
  pushCat('Skills',(state.skills||[]).map(sk=>{const nm=typeof sk==='string'?sk:(sk.name||sk.id||'');return {type:'skill',value:nm,label:nm,sub:(typeof sk==='string'?'Skill':(sk.description||'Skill')),ico:ICO.spark};}).filter(x=>x.label),3);
  pushCat('MCP Servers',(state.mcpServers||[]).map(mc=>{const nm=typeof mc==='string'?mc:(mc.name||mc.id||'');return {type:'mcp',value:nm,label:nm,sub:'MCP Server',ico:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83"/></svg>'};}).filter(x=>x.label),3);
  if(!items.length){closeMention();return;}
  const ps=$('#pop-slash');if(ps)ps.classList.remove('open');
  mentionState={open:true,kind:'mention',ta,comp,start,items,idx:0};
  const pop=$('#pop-mention');
  if(!pop)return;
  pop.setAttribute('role','listbox');
  pop.setAttribute('aria-label','Typeahead menu');
  let h='',lastCat='';
  items.forEach((it,i)=>{
    if(it.cat!==lastCat){lastCat=it.cat;h+=`<div class="agy-ta-cat">${esc(it.cat)}</div>`;}
    h+=`<button type="button" role="option" class="pop-item agy-ta-item${i===0?' active':''}" data-midx="${i}"><span class="agy-ta-ico">${it.ico||''}</span><span class="agy-ta-body"><span class="agy-ta-title">${esc(it.label)}</span>${it.sub?`<span class="agy-ta-desc">${esc(it.sub)}</span>`:''}</span><span class="agy-ta-badge">${esc(it.cat)}</span></button>`;
  });
  pop.innerHTML=h;
  pop.querySelectorAll('[data-midx]').forEach(b=>b.onclick=()=>pickMention(items[+b.dataset.midx]));
  positionPop(pop,ta);
}
function pickMention(item){
  if(!mentionState.ta||!item)return;
  const ta=mentionState.ta,pos=ta.selectionStart||0;
  const before=ta.value.slice(0,mentionState.start),after=ta.value.slice(pos);
  if(typeof item==='string'||item.type==='file'){
    const path=typeof item==='string'?item:item.value;
    ta.value=(before+after).replace(/  +/g,' ');
    ta.selectionStart=ta.selectionEnd=before.length;
    addContextFile(path);
  }else{
    const token='@'+String(item.value||item.label)+' ';
    ta.value=before+token+after.replace(/^\s+/,'');
    ta.selectionStart=ta.selectionEnd=(before+token).length;
  }
  updateComposerDetect(mentionState.comp,ta.value);
  syncSendButtons();
  closeMention();ta.focus();
}

function updateComposerDetect(comp,val){
  const det=comp.querySelector('.cmd-detect');if(!det)return;
  const trimmed=(val||'').trim();
  const icoEl=det.querySelector('.cd-ico'),lblEl=det.querySelector('.cd-lbl');
  if(!trimmed){
    det.classList.remove('typing','is-anim');
    icoEl.innerHTML=taskSvg('chat');det.style.removeProperty('--ico-c');
    lblEl.textContent='Ready';det.dataset.icon='chat';
    if(!state.streaming&&document.body.dataset.page==='home')ambientScene&&ambientScene.setAction('idle',.08);
    return;
  }
  const meta=classifyCommand(trimmed);
  det.classList.add('typing','is-anim');
  det.style.setProperty('--ico-c',iconHue(meta.icon));
  if(det.dataset.icon!==meta.icon){icoEl.innerHTML=taskSvg(meta.icon);det.dataset.icon=meta.icon;}
  lblEl.textContent=meta.label;
  if(!state.streaming&&document.body.dataset.page==='home'){
    const previewAct=meta.mode==='chat'?'idle':meta.mode;
    const cfg=ACTIONS[normalizeAction(previewAct)]||ACTIONS.idle;
    document.documentElement.style.setProperty('--action-accent',cfg.accent);
    document.documentElement.style.setProperty('--action-accent2',cfg.accent2);
    ambientScene&&ambientScene.setAction(previewAct,previewAct==='idle'?.12:.28);
    ambientScene&&ambientScene.setAIContext({build:meta.task_type||'chat',process:previewAct,agent:state.profile,model:state.model,engine:state.activeEngine||state.engine});
  }
}
function stopCurrentRun(){
  if(!state.streaming)return;
  state.userStopped=true;
  state.queuedMessage=null;state.queuedFiles=[];
  if(state.abortCtrl){try{state.abortCtrl.abort();}catch{}}
  const targetCid=state.streamingCid||state.cid||'';
  fetch('/api/stop',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({conversation_id:targetCid,all:!targetCid})
  }).catch(()=>{});
  ambientScene&&ambientScene.triggerPulse(1.0);
  setAgentAction('idle',{energy:.1,label:'Stopped'});
  toast('Stopped');
}
function syncSendButtons(){
  const liveOn=!!(typeof voiceState!=='undefined'&&voiceState.liveOpen);
  $$('.composer').forEach(c=>{
    const ta=c.querySelector('textarea'),btn=c.querySelector('.send'),stop=c.querySelector('.stop-btn'),liveBtn=c.querySelector('.comp-live'),micBtn=c.querySelector('.comp-mic');
    if(!ta||!btn)return;
    const hasText=ta.value.trim().length>0;
    if(stop){
      stop.classList.toggle('on',!!state.streaming);
      stop.disabled=!state.streaming;
    }
    if(micBtn){
      micBtn.style.display=liveOn?'none':'';
    }
    if(liveBtn){
      liveBtn.style.display=(!liveOn&&!hasText&&!state.streaming)?'':'none';
    }
    if(state.streaming&&!hasText){
      btn.style.display='none';
    }else if(!hasText){
      btn.style.display='none';
    }else{
      btn.style.display='';
      btn.classList.toggle('ready',hasText);
      btn.disabled=!hasText;
      btn.innerHTML=ICO.send;
      btn.title=state.streaming?'Send new command (stops current run)':'Send message';
      btn.setAttribute('aria-label',btn.title);
    }
  });
}
const LIVE_SPARK_ICO='<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M7.5 11v4M11 8.5v9M14.5 11.5v3"/><path d="M17.5 4.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" fill="currentColor" stroke="none"/></svg>';
const PERM_ICONS={
  review:'<svg class="icon" viewBox="0 0 24 24"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/></svg>',
  default:'<svg class="icon" viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
  auto:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/></svg>',
  turbo:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M12 8.5v3.5M12 15.2h.01"/></svg>'
};
function buildComposers(){
  $$('.composer').forEach(c=>{
    c.innerHTML=`<div class="composer-surface"><div class="composer-surface-card surface-composer-card">
    <div class="ctx-chips"></div>
    <div class="composer-card">
      <div class="composer-input-shell"><textarea rows="1" class="composer-input" aria-label="Message input" placeholder="Ask anything, @ to mention, / for actions"></textarea></div>
      <div class="composer-footer" data-agent-composer-root><div class="foot-left">
        <button class="cbtn comp-context" data-act="context" title="Add context" aria-label="Add context">${REAL_ICO.plus}</button>
        <button class="chip comp-model" data-act="model" data-testid="model-selector-trigger" title="Model &amp; thinking"><span class="m-brand-ico">${AGY_BRAND_ICONS.gemini}</span><span class="clbl m-lbl"></span><span class="eff m-eff"></span>${REAL_ICO.chev}</button>
      </div><div class="foot-right">
        <button class="chip comp-perm" data-act="perm" aria-label="Agent permissions preset selector" title="Local Permissions"><span class="p-ico">${PERM_ICONS.turbo}</span><span class="clbl p-lbl"></span>${REAL_ICO.chev}</button>
        <button class="cbtn mic-btn comp-mic" data-act="mic" type="button" title="Record voice memo" aria-label="Record voice memo">${REAL_ICO.mic}</button>
        <button class="cbtn live-icon-btn comp-live" data-act="live" type="button" title="Nix Live Voice" aria-label="Nix Live Voice">${LIVE_SPARK_ICO}</button>
        <button class="stop-btn" type="button" title="Stop current run (Esc)" aria-label="Stop current run">${REAL_ICO.close}<span>End</span></button>
        <button class="send" type="button" title="Send message" aria-label="Send message">${ICO.send}</button>
      </div></div>
    </div></div></div>`;
    c.querySelectorAll('[data-gem-tab]').forEach(b=>b.onclick=()=>setGeminiTab(b.dataset.gemTab));
    const ta=c.querySelector('textarea'),send=c.querySelector('.send'),stop=c.querySelector('.stop-btn');
    const go=()=>{
      const v=ta.value.trim();
      if(!v)return;
      const raw=ta.value;
      ta.value='';ta.style.height='auto';closeMention();updateComposerDetect(c,'');syncSendButtons();clearDraft();
      if(state.streaming){
        state.queuedMessage=raw;
        state.queuedFiles=[...state.contextFiles];
        state.contextFiles=[];renderContextChips();
        const tcid=state.streamingCid||state.cid||'';
        fetch('/api/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({conversation_id:tcid,all:!tcid})}).catch(()=>{});
        toast('Switching to your new command…');
        return;
      }
      send_(raw);
    };
    send.onclick=go;
    if(stop)stop.onclick=(e)=>{e.stopPropagation();stopCurrentRun();};
    ta.addEventListener('keydown',e=>{
      if(mentionState.open&&mentionState.ta===ta){
        const popSel=mentionState.kind==='slash'?'#pop-slash .pop-item':'#pop-mention .pop-item';
        const items=$$(popSel);
        if(items.length){
          if(e.key==='ArrowDown'){e.preventDefault();mentionState.idx=(mentionState.idx+1)%items.length;items.forEach((x,i)=>x.classList.toggle('active',i===mentionState.idx));items[mentionState.idx]?.scrollIntoView({block:'nearest'});return;}
          if(e.key==='ArrowUp'){e.preventDefault();mentionState.idx=(mentionState.idx-1+items.length)%items.length;items.forEach((x,i)=>x.classList.toggle('active',i===mentionState.idx));items[mentionState.idx]?.scrollIntoView({block:'nearest'});return;}
          if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();const p=mentionState.items[mentionState.idx];if(p){mentionState.kind==='slash'?pickSlash(p):pickMention(p);}return;}
        }
        if(e.key==='Escape'){e.preventDefault();closeMention();return;}
      }
      if(e.key==='Escape'&&state.streaming){e.preventDefault();stopCurrentRun();return;}
      if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();go();}
    });
    ta.addEventListener('input',()=>{
      ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
      updateComposerDetect(c,ta.value);
      openMentionFor(ta,c);
      syncSendButtons();
      saveDraft();
    });
    c.querySelectorAll('[data-act]').forEach(b=>b.addEventListener('click',e=>{e.stopPropagation();handleAct(b.dataset.act,b);}));
    // Drag-and-drop & paste video/file uploads directly onto the composer
    c.addEventListener('dragover',e=>{e.preventDefault();c.classList.add('drag-over');});
    c.addEventListener('dragleave',()=>c.classList.remove('drag-over'));
    c.addEventListener('drop',e=>{
      e.preventDefault();c.classList.remove('drag-over');
      if(e.dataTransfer&&e.dataTransfer.files&&e.dataTransfer.files.length){
        uploadFilesToNix(e.dataTransfer.files);
      }
    });
    ta.addEventListener('paste',e=>{
      const items=e.clipboardData&&e.clipboardData.files;
      if(items&&items.length){uploadFilesToNix(items);}
    });
  });
  refreshChips();renderContextChips();syncSendButtons();
}
function modelEffortsFor(id){
  const raw=String(id||'');
  const base=raw.replace(/-(low|medium|high|extra[-_]?high)$/i,'').toLowerCase();
  const m=(state.models||[]).find(x=>x.id===raw)||(state.models||[]).find(x=>String(x.id||'').replace(/-(low|medium|high|extra[-_]?high)$/i,'').toLowerCase()===base);
  if(m&&Array.isArray(m.efforts)&&m.efforts.length)return m.efforts.slice();
  const mid=base;
  if(/gemini-2\.5-pro|gemini-3|gemini-4|claude|o3|o4|deepseek-r|qwq|reasoning/.test(mid)){
    return /gemini-2\.5-flash|gemini-2\.5-lite/.test(mid)?['Low','Medium','High']:['Low','Medium','High','Extra High'];
  }
  return ['Default'];
}
function globalNormalizedEffort(){
  const supported=modelEffortsFor(state.model);
  if(supported.indexOf(state.effort)>=0)return state.effort;
  if(supported.indexOf('High')>=0)return 'High';
  return supported[0]||'Default';
}
function refreshChips(){
  const permMode=state.permMode||(state.preset==='turbo'?'turbo':'review');
  const permLabels={review:'Request Review',default:'Default',auto:'Auto',turbo:'Turbo'};
  $$('.composer').forEach(c=>{
    const pl=c.querySelector('.proj-chip .lbl');if(pl)pl.textContent=state.project||'No project';
    const al=c.querySelector('.a-lbl');if(al)al.textContent=(AGENT_PROFILES.find(p=>p.id===state.profile)||AGENT_PROFILES[0]).name;
    const spi=c.querySelector('.agent-chip .spi');if(spi)spi.style.color=(AGENT_PROFILES.find(p=>p.id===state.profile)||AGENT_PROFILES[0]).color;
    const ml=c.querySelector('.m-lbl');if(ml)ml.textContent=shortModel(state.model)||'Model';
    const mb=c.querySelector('.m-brand-ico');if(mb)mb.innerHTML=modelBrandIcon(state.model);
    const supported=modelEffortsFor(state.model);
    const eff=supported.length>1?globalNormalizedEffort():'Default';
    const me=c.querySelector('.m-eff');if(me)me.textContent=eff;
    const el=c.querySelector('.e-lbl');if(el)el.textContent=eff;
    const pe=c.querySelector('.p-lbl');if(pe)pe.textContent=permLabels[permMode]||'Turbo';
    const pi=c.querySelector('.p-ico');if(pi&&typeof PERM_ICONS!=='undefined')pi.innerHTML=PERM_ICONS[permMode]||PERM_ICONS.turbo;
  });
}
async function loadPermissions(){
  try{
    const d=await API.get('/api/permissions');
    const m=String(d.mode||d.permission||d.perm_mode||'').toLowerCase();
    if(['review','default','auto','turbo'].includes(m)){
      state.permMode=m;
      state.preset=(m==='turbo'||m==='auto')?'turbo':'review';
      localStorage.setItem('nix.permMode',state.permMode);
      localStorage.setItem('nix.preset',state.preset);
      refreshChips();syncSettings();
    }
  }catch{}
}
function syncPermissionsToBackend(mode,preset){
  return fetch('/api/permissions',{
    method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({mode,preset}),
    keepalive:true
  }).catch(()=>{});
}
function selectProfile(id){
  const p=AGENT_PROFILES.find(x=>x.id===id);if(!p)return;
  state.profile=id;state.preset=p.preset;state.effort=p.effort;
  state.permMode=p.preset==='turbo'?'turbo':'review';
  localStorage.setItem('nix.profile',id);localStorage.setItem('nix.preset',p.preset);localStorage.setItem('nix.effort',p.effort);
  localStorage.setItem('nix.permMode',state.permMode);
  syncPermissionsToBackend(state.permMode,state.preset);
  refreshChips();syncSettings();closePops();updateAgentStatus();
  ambientScene&&ambientScene.setAIContext({agent:id});
  toast(`Agent: ${p.name} · ${p.effort} · ${p.preset==='turbo'?'Turbo':'Review'}`);
}
function saveProjects(){
  localStorage.setItem('nix.projects',JSON.stringify(state.projects));
  localStorage.setItem('nix.project',state.project||'');
  refreshChips();renderProjList();
}
const PROJ_COLORS=['#2F71E3','#8B5CF6','#22D3EE','#FF9A3C','#7AAE66','#FF4E8C'];
function _shortAge(ts){
  if(!ts)return '';
  const ms=Date.now()-(typeof ts==='number'?ts:Date.parse(ts));
  if(!Number.isFinite(ms)||ms<0)return '';
  const m=Math.floor(ms/60000);
  if(m<60)return (m||1)+'m';
  const h=Math.floor(m/60);
  if(h<24)return h+'h';
  const d=Math.floor(h/24);
  if(d>=30)return Math.floor(d/30)+'mo';
  return d+'d';
}
function renderProjList(){
  const box=$('#projList');if(!box)return;
  const all=state.projects||[];
  const tags=JSON.parse(localStorage.getItem('nix.convProjects')||'{}');
  const pinnedMap=JSON.parse(localStorage.getItem('nix.pinnedConvs')||'{}');
  const convs=state.conversations||[];
  const folderSvg='<svg class="icon proj-fld" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
  const dotsSvg='<svg class="nw-dots-ico" viewBox="0 0 16 16" width="13" height="13" fill="currentColor"><circle cx="5" cy="5" r="1.4"/><circle cx="11" cy="5" r="1.4"/><circle cx="5" cy="11" r="1.4"/><circle cx="11" cy="11" r="1.4"/></svg>';
  const renderNested=(projKey)=>{
    const projConvs=convs.filter(c=>(tags[c.id]||'')===projKey);
    const pinnedCount=projConvs.filter(c=>c.pinned||pinnedMap[c.id]).length;
    const list=projConvs.slice(0,4);
    if(!list.length&&!pinnedCount)return '';
    const rows=list.map(c=>{
      const active=c.id===state.cid;
      const age=_shortAge(c.updated_at||c.created_at);
      return `<button type="button" class="proj-conv-item${active?' on':''}" data-pcid="${esc(c.id)}" title="${esc(c.title||'Untitled')}"><span class="pc-ttl">${esc(c.title||'Untitled')}</span>${active?dotsSvg:(age?`<span class="pc-age">${esc(age)}</span>`:'')}</button>`;
    }).join('');
    const pinnedRow=pinnedCount?`<div class="proj-pinned-row">${pinnedCount} pinned conversation${pinnedCount===1?'':'s'}</div>`:'';
    return '<div class="proj-convs">'+rows+pinnedRow+'</div>';
  };
  let html=`<div class="proj-group"><button class="proj-item${state.project?'':' on'}" data-proj="">${folderSvg}<span class="pn">Nix Agent</span></button>${renderNested('')}</div>`;
  for(const p of all){
    html+=`<div class="proj-group"><button class="proj-item${p===state.project?' on':''}" data-proj="${esc(p)}">${folderSvg}<span class="pn">${esc(p)}</span></button>${renderNested(p)}</div>`;
  }
  box.innerHTML=html;
  box.querySelectorAll('[data-proj]').forEach(b=>b.onclick=()=>{
    state.project=b.dataset.proj;saveProjects();closePops();
    const ab=$('#appbarTitle');if(ab)ab.textContent='Nix Agent'+(state.project?' / '+state.project:(currentTitle()?' / '+currentTitle():''));
    if(!state.project){state.cid=null;show('home');loadConversations();return;}
    if(state.cid&&!state.conversations.find(c=>c.id===state.cid))state.cid=null;
    loadConversations();toast('Project: '+(state.project||'Nix Agent'));
  });
  box.querySelectorAll('[data-pcid]').forEach(b=>b.onclick=(ev)=>{
    ev.stopPropagation();
    openConv(b.dataset.pcid);
  });
}
const _pa=$('#projAdd');if(_pa)_pa.onclick=e=>{e.stopPropagation();openPop('project',_pa);};
function handleAct(act,anchor){
  if(act==='profile')openPop('profile',anchor);
  else if(act==='model')openPop('model',anchor);
  else if(act==='perm')openPop('perm',anchor);
  else if(act==='effort')openPop('effort',anchor);
  else if(act==='context')openPop('context',anchor);
  else if(act==='project')openPop('project',anchor);
  else if(act==='mic')toggleComposerMic(anchor);
  else if(act==='live')startLiveConversation();
}

/* ================= Voice Input (Mic) & Live Agent Conversation ================= */
const voiceState={
  rec:null,mediaRec:null,mediaStream:null,audioCtx:null,vadTimer:null,
  chunks:[],listening:false,transcribing:false,cancelNext:false,submitOnStop:false,
  mode:'composer',composer:null,origPlaceholder:'',
  liveOpen:false,ttsOn:true,handsFree:true,speaking:false,
  rate:Number(localStorage.getItem('nix.voiceRate')||1.25),
  spokenIdx:0,liveTurnEl:null,liveAcc:'',finalBuffer:'',
  preferServerStt:/\bElectron\b/i.test(navigator.userAgent||'')
};
function _getSpeechRecognition(){
  return window.SpeechRecognition||window.webkitSpeechRecognition||null;
}
function _syncVoiceButtons(){
  const active=!!(voiceState.listening||voiceState.transcribing);
  $$('.mic-btn').forEach(b=>{
    b.classList.toggle('listening',active&&voiceState.mode==='composer');
    b.setAttribute('aria-pressed',active&&voiceState.mode==='composer'?'true':'false');
  });
  const nldMic=$('#nldMicBtn');
  if(nldMic)nldMic.classList.toggle('muted',!voiceState.listening&&!voiceState.transcribing);
}
function _cleanupMediaCapture(){
  if(voiceState.vadTimer){clearInterval(voiceState.vadTimer);voiceState.vadTimer=null;}
  if(voiceState.audioCtx){try{voiceState.audioCtx.close();}catch{}voiceState.audioCtx=null;}
  if(voiceState.mediaStream){
    try{voiceState.mediaStream.getTracks().forEach(t=>t.stop());}catch{}
    voiceState.mediaStream=null;
  }
}
function _pickAudioMime(){
  if(typeof MediaRecorder==='undefined'||!MediaRecorder.isTypeSupported)return '';
  const cands=['audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus','audio/mp4'];
  for(const m of cands){try{if(MediaRecorder.isTypeSupported(m))return m;}catch{}}
  return '';
}
async function _transcribeAudioBlob(blob){
  const lang=navigator.language||'en-US';
  const mime=(blob&&blob.type)||'audio/webm';
  const res=await fetch('/api/voice/transcribe?lang='+encodeURIComponent(lang),{
    method:'POST',
    headers:{'Content-Type':mime,'X-Voice-Lang':lang},
    body:blob
  });
  const data=await res.json().catch(()=>({ok:false,error:'Invalid server response'}));
  if(!res.ok||!data.ok){
    throw new Error(data.error||('HTTP '+res.status));
  }
  return String(data.text||'').trim();
}
let _liveClockTimer=null,_liveStartAt=0;
function _ensureDockedLivePanel(){
  const activeDock=document.querySelector(document.body.dataset.page==='conversation'?'#page-conversation .composer-dock':'#page-home .composer-dock')||document.querySelector('.composer-dock');
  if(!activeDock)return null;
  let panel=$('#nixLiveDock');
  if(!panel){
    panel=document.createElement('div');
    panel.id='nixLiveDock';
    panel.className='nix-live-dock listening';
    panel.innerHTML=`
      <div class="nld-head">
        <div class="nld-brand">
          <span class="nld-bars" aria-hidden="true"><i></i><i></i><i></i></span>
          <strong class="nld-title">Nix</strong>
          <span class="nld-timer" id="nldTimer">0:00</span>
        </div>
        <div class="nld-ctrls">
          <button type="button" class="nld-icon-btn" id="nldMicBtn" title="Mute / Unmute Mic"><svg class="icon" viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8"/></svg></button>
          <button type="button" class="nld-icon-btn" id="nldSpkBtn" title="Mute / Unmute Voice"><svg class="icon" viewBox="0 0 24 24"><path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/></svg></button>
          <button type="button" class="nld-pill-btn" id="nldAutoBtn" title="Voice Speed"><svg class="icon" viewBox="0 0 24 24"><path d="M12 14l4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0z"/></svg><svg class="icon" style="width:11px;height:11px" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></button>
          <button type="button" class="nld-icon-btn plain" id="nldCollapseBtn" title="Collapse / Expand"><svg class="icon" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></button>
          <span class="nld-sep"></span>
          <button type="button" class="nld-end-btn" id="nldEndBtn"><svg class="icon" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg><span>End</span></button>
        </div>
      </div>
      <div class="nld-body" id="nldBody"><span class="nld-muted">Listening. Ask anything.</span></div>
    `;
    panel.querySelector('#nldEndBtn').onclick=stopLiveConversation;
    panel.querySelector('#nldMicBtn').onclick=async()=>{
      if(voiceState.speaking||state.streaming){stopSpeaking();if(state.streaming)stopCurrentRun();}
      if(voiceState.listening){
        stopListening({submit:true});
      }else if(!voiceState.transcribing){
        await startListening('live');
      }
      _syncVoiceButtons();
    };
    panel.querySelector('#nldSpkBtn').onclick=()=>{
      voiceState.ttsOn=!voiceState.ttsOn;
      if(!voiceState.ttsOn)stopSpeaking();
      panel.querySelector('#nldSpkBtn').classList.toggle('muted',!voiceState.ttsOn);
      toast('Live voice: '+(voiceState.ttsOn?'On':'Muted'));
    };
    const speedStops=[0.75,1.0,1.25,1.5,1.75,2.0];
    let speedPop=panel.querySelector('#nldSpeedPop');
    if(!speedPop){
      speedPop=document.createElement('div');
      speedPop.id='nldSpeedPop';
      speedPop.className='nld-speed-pop';
      panel.appendChild(speedPop);
    }
    const renderSpeedPop=()=>{
      const idx=Math.max(0,speedStops.findIndex(v=>Math.abs(v-(voiceState.rate||1.25))<0.05));
      const cur=speedStops[idx>=0?idx:2];
      const pct=((idx>=0?idx:2)/(speedStops.length-1))*100;
      speedPop.innerHTML=`
        <div class="nld-sp-lbl">Voice speed</div>
        <div class="nld-sp-row">
          <div class="nld-sp-track" id="nldSpTrack">
            <div class="nld-sp-fill" style="width:${Math.max(14,pct)}%"></div>
            <div class="nld-sp-dots">${speedStops.map((v,i)=>`<button type="button" class="nld-sp-dot${i===(idx>=0?idx:2)?' on':''}" data-srate="${v}" title="${v}x"></button>`).join('')}</div>
          </div>
          <span class="nld-sp-val">${cur.toFixed(cur%1===0?1:2).replace(/\.00$/,'')}x</span>
        </div>`;
      speedPop.querySelectorAll('[data-srate]').forEach(b=>b.onclick=(ev)=>{
        ev.stopPropagation();
        voiceState.rate=Number(b.dataset.srate)||1.25;
        localStorage.setItem('nix.voiceRate',String(voiceState.rate));
        renderSpeedPop();
        toast('Voice speed: '+voiceState.rate+'x');
      });
    };
    renderSpeedPop();
    panel.querySelector('#nldAutoBtn').onclick=(ev)=>{
      ev.stopPropagation();
      renderSpeedPop();
      speedPop.classList.toggle('open');
    };
    document.addEventListener('click',(ev)=>{
      if(speedPop&&!speedPop.contains(ev.target)&&!panel.querySelector('#nldAutoBtn')?.contains(ev.target)){
        speedPop.classList.remove('open');
      }
    });
    panel.querySelector('#nldCollapseBtn').onclick=()=>{
      panel.classList.toggle('collapsed');
    };
  }
  const comp=activeDock.querySelector('.composer');
  if(comp&&panel.parentElement!==activeDock){
    activeDock.insertBefore(panel,comp);
  }
  return panel;
}
function _updateDockedLiveText(statusKey,text,spokenChars){
  const panel=$('#nixLiveDock');if(!panel)return;
  panel.classList.remove('listening','speaking','thinking');
  panel.classList.add(statusKey||'listening');
  const dock=panel.closest('.composer-dock');
  if(dock){
    dock.classList.toggle('live-speaking',statusKey==='speaking');
    dock.classList.toggle('live-listening',statusKey!=='speaking');
  }
  const body=$('#nldBody');if(!body)return;
  const clean=String(text||'').trim();
  if(!clean){
    body.innerHTML='<span class="nld-muted">Listening. Ask anything.</span>';
    return;
  }
  if(statusKey==='speaking'&&typeof spokenChars==='number'&&spokenChars>0&&spokenChars<clean.length){
    body.innerHTML=`<span class="nld-spoken">${esc(clean.slice(0,spokenChars))}</span><span class="nld-rest">${esc(clean.slice(spokenChars))}</span>`;
  }else if(statusKey==='speaking'){
    body.innerHTML=`<span class="nld-spoken">${esc(clean)}</span>`;
  }else{
    body.innerHTML=`<span class="nld-muted">${esc(clean)}</span>`;
  }
}
function _setLiveUI(statusKey,statusText,interimText){
  const ov=$('#liveConvOverlay');
  if(ov){
    ov.classList.remove('listening','speaking','thinking');
    if(statusKey==='listening'||statusKey==='speaking'||statusKey==='thinking')ov.classList.add(statusKey);
  }
  if(voiceState.liveOpen){
    const txt=(statusKey==='speaking'&&voiceState.liveAcc)?voiceState.liveAcc:(interimText&&interimText!=='Speak your command now…'&&interimText!=='Streaming response…'?interimText:'Listening. Ask anything.');
    _updateDockedLiveText(statusKey||'listening',txt,voiceState.spokenIdx||0);
  }
}
function _appendLiveMsg(role,text){
  const feed=$('#liveFeed');if(!feed||!text)return null;
  const el=document.createElement('div');
  el.className='live-msg '+role;
  el.textContent=text;
  feed.appendChild(el);
  feed.scrollTop=feed.scrollHeight;
  return el;
}
function stopSpeaking(){
  voiceState.speaking=false;
  if(window.speechSynthesis){try{window.speechSynthesis.cancel();}catch{}}
  if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening)_setLiveUI('','Live Agent · Ready','Tap Speak or type below');
}
function _speakSegment(txt){
  if(!voiceState.liveOpen||!voiceState.ttsOn||!window.speechSynthesis)return;
  const clean=(txt||'').replace(/```[\s\S]*?```/g,' code block ').replace(/[`*_#>\[\]()]/g,' ').replace(/\s+/g,' ').trim();
  if(!clean)return;
  try{
    const u=new SpeechSynthesisUtterance(clean);
    u.rate=Math.max(0.5,Math.min(2.0,Number(voiceState.rate)||1.25));u.pitch=1.0;
    u.onstart=()=>{
      voiceState.speaking=true;
      _setLiveUI('speaking','Live Agent · Speaking…','Tap Interrupt to speak');
      setAgentAction('responding',{energy:.95,label:'Speaking'});
    };
    u.onend=()=>{
      if(!window.speechSynthesis.speaking&&!window.speechSynthesis.pending){
        voiceState.speaking=false;
        if(voiceState.liveOpen&&!state.streaming){
          setAgentAction('idle',{energy:.15});
          if(voiceState.handsFree){_setLiveUI('','Live Agent · Listening next…','Listening…');setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},320);}
          else{_setLiveUI('','Live Agent · Ready','Tap Speak when ready');}
        }
      }
    };
    u.onerror=()=>{voiceState.speaking=false;};
    window.speechSynthesis.speak(u);
  }catch{}
}
function _flushLiveSpeech(finalFlush=false){
  if(!voiceState.liveOpen)return;
  const text=voiceState.liveAcc||'';
  if(voiceState.liveTurnEl){voiceState.liveTurnEl.innerHTML=md(text);}
  const feed=$('#liveFeed');if(feed)feed.scrollTop=feed.scrollHeight;
  if(!voiceState.ttsOn)return;
  const rest=text.slice(voiceState.spokenIdx);
  if(finalFlush){
    if(rest.trim()){_speakSegment(rest);voiceState.spokenIdx=text.length;}
    return;
  }
  const m=rest.match(/^([\s\S]*?[.!?\n])(?:\s|$)/);
  if(m&&m[1].trim().length>=12){
    _speakSegment(m[1]);
    voiceState.spokenIdx+=m[1].length;
  }
}
function _restoreComposerPlaceholder(comp){
  if(!comp)return;
  const ta=comp.querySelector('textarea');
  if(ta&&voiceState.origPlaceholder){
    ta.placeholder=voiceState.origPlaceholder;
    voiceState.origPlaceholder='';
  }
}
function stopListening(opts){
  const cfg=opts||{};
  voiceState.cancelNext=!!cfg.cancel;
  voiceState.submitOnStop=!!cfg.submit;
  if(voiceState.rec){
    const r=voiceState.rec;
    voiceState.rec=null;
    try{if(cfg.cancel&&r.abort)r.abort();else r.stop();}catch{}
  }
  if(voiceState.mediaRec){
    const mr=voiceState.mediaRec;
    voiceState.mediaRec=null;
    if(mr.state&&mr.state!=='inactive'){
      try{mr.stop();}catch{}
    }
  }
  _cleanupMediaCapture();
  voiceState.listening=false;
  if(cfg.cancel){
    voiceState.transcribing=false;
    _restoreComposerPlaceholder(voiceState.composer);
  }
  _syncVoiceButtons();
  if(voiceState.liveOpen&&!state.streaming&&!voiceState.speaking&&!voiceState.transcribing){
    _setLiveUI('','Live Agent · Ready','Tap Mic to talk');
  }
}
async function _startMediaRecorderListening(mode,comp){
  if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia||typeof MediaRecorder==='undefined'){
    toast('Microphone recording is not supported in this browser.');
    if(mode==='live'&&voiceState.liveOpen)_setLiveUI('','Live Agent · Unavailable','Microphone unavailable — type below');
    return false;
  }
  let stream=null;
  try{
    stream=await navigator.mediaDevices.getUserMedia({
      audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}
    });
  }catch(err){
    const denied=(err&&(err.name==='NotAllowedError'||err.name==='PermissionDeniedError'));
    const msg=denied?'Microphone permission denied — allow mic access in Windows/app settings.':'Could not access microphone: '+(err&&err.message?err.message:err);
    toast(msg);
    if(mode==='live'&&voiceState.liveOpen)_setLiveUI('','Live Agent · Mic Error',denied?'Microphone permission denied':'No microphone detected');
    return false;
  }
  const mimeType=_pickAudioMime();
  let mr=null;
  try{
    mr=mimeType?new MediaRecorder(stream,{mimeType}):new MediaRecorder(stream);
  }catch(err){
    stream.getTracks().forEach(t=>t.stop());
    toast('Could not start audio recorder: '+(err&&err.message?err.message:err));
    return false;
  }
  voiceState.mediaStream=stream;
  voiceState.mediaRec=mr;
  voiceState.chunks=[];
  voiceState.mode=mode;
  voiceState.composer=comp||null;
  voiceState.listening=true;
  voiceState.cancelNext=false;
  voiceState.submitOnStop=false;
  _syncVoiceButtons();

  if(mode==='composer'&&comp){
    const ta=comp.querySelector('textarea');
    if(ta){
      voiceState.origPlaceholder=ta.placeholder||'';
      ta.placeholder='Listening… Click mic again to transcribe & send';
    }
    toast('Listening… Click mic again when done.');
  }else if(mode==='live'){
    _setLiveUI('listening','Live Agent · Listening…','Listening. Speak your command…');
    setAgentAction('researching',{energy:.78,label:'Listening…'});
  }

  // Web Audio VAD (Voice Activity Detection) for Live Agent & live level feedback
  let speechDetected=false;
  let speechStartAt=0;
  let lastVoiceAt=0;
  let noiseFloor=0.012;
  let calibSamples=0;
  const startedAt=Date.now();
  try{
    const AC=window.AudioContext||window.webkitAudioContext;
    if(AC){
      const ctx=new AC();
      const src=ctx.createMediaStreamSource(stream);
      const analyser=ctx.createAnalyser();
      analyser.fftSize=1024;
      src.connect(analyser);
      voiceState.audioCtx=ctx;
      const buf=new Float32Array(analyser.fftSize);
      voiceState.vadTimer=setInterval(()=>{
        if(!voiceState.listening||!voiceState.mediaRec)return;
        analyser.getFloatTimeDomainData(buf);
        let sum=0;
        for(let i=0;i<buf.length;i++)sum+=buf[i]*buf[i];
        const rms=Math.sqrt(sum/buf.length);
        const now=Date.now();
        if(calibSamples<6){
          noiseFloor=Math.min(0.06,Math.max(0.008,(noiseFloor*calibSamples+rms)/(calibSamples+1)));
          calibSamples++;
        }
        const thresh=Math.max(0.016,noiseFloor*2.3);
        if(rms>=thresh){
          if(!speechDetected){
            if(!speechStartAt)speechStartAt=now;
            if(now-speechStartAt>=110){
              speechDetected=true;
              if(mode==='live'&&voiceState.liveOpen){
                _setLiveUI('listening','Live Agent · Hearing you…','Hearing you…');
              }
            }
          }
          lastVoiceAt=now;
        }else{
          if(!speechDetected)speechStartAt=0;
        }
        if(mode==='live'){
          if(speechDetected&&lastVoiceAt&&(now-lastVoiceAt>=1350)){
            stopListening({submit:true});
          }else if(speechDetected&&(now-startedAt>=30000)){
            stopListening({submit:true});
          }else if(!speechDetected&&(now-startedAt>=14000)){
            // Restart quietly if hands-free and still open with no speech yet
            stopListening({cancel:true});
            if(voiceState.liveOpen&&voiceState.handsFree&&!state.streaming&&!voiceState.speaking){
              setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},250);
            }
          }
        }else if(mode==='composer'&&(now-startedAt>=60000)){
          stopListening({submit:true});
        }
      },60);
    }
  }catch{}

  mr.ondataavailable=ev=>{
    if(ev.data&&ev.data.size>0)voiceState.chunks.push(ev.data);
  };
  mr.onstop=async()=>{
    const cancelled=voiceState.cancelNext;
    const shouldSubmit=voiceState.submitOnStop;
    const chunks=voiceState.chunks.slice();
    voiceState.chunks=[];
    voiceState.listening=false;
    voiceState.mediaRec=null;
    _cleanupMediaCapture();
    if(cancelled||!chunks.length){
      _restoreComposerPlaceholder(comp);
      _syncVoiceButtons();
      if(!state.streaming)setAgentAction('idle',{energy:.08});
      return;
    }
    const blob=new Blob(chunks,{type:mr.mimeType||mimeType||'audio/webm'});
    if(blob.size<350){
      _restoreComposerPlaceholder(comp);
      _syncVoiceButtons();
      if(mode==='live'&&voiceState.liveOpen&&!state.streaming){
        if(voiceState.handsFree){
          setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},300);
        }else{
          _setLiveUI('','Live Agent · Ready','Did not catch that — tap Mic to talk');
        }
      }
      return;
    }

    voiceState.transcribing=true;
    _syncVoiceButtons();
    if(mode==='composer'&&comp){
      const ta=comp.querySelector('textarea');
      if(ta)ta.placeholder='Transcribing voice…';
    }else if(mode==='live'&&voiceState.liveOpen){
      _setLiveUI('thinking','Live Agent · Transcribing…','Transcribing…');
    }

    try{
      const spoken=await _transcribeAudioBlob(blob);
      voiceState.transcribing=false;
      _restoreComposerPlaceholder(comp);
      _syncVoiceButtons();
      if(mode==='live'&&voiceState.liveOpen){
        if(spoken){
          submitLiveCommand(spoken);
        }else if(!state.streaming){
          if(voiceState.handsFree){
            _setLiveUI('listening','Live Agent · Listening…','Did not catch that — listening again…');
            setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},350);
          }else{
            _setLiveUI('','Live Agent · Ready','Did not catch that — tap Mic to talk');
            setAgentAction('idle',{energy:.12});
          }
        }
      }else if(mode==='composer'&&comp){
        const ta=comp.querySelector('textarea');
        if(spoken){
          const existing=(ta&&ta.value?ta.value.trim():'');
          const combined=existing?(existing+' '+spoken):spoken;
          if(shouldSubmit){
            if(ta){ta.value='';ta.style.height='auto';updateComposerDetect(comp,'');syncSendButtons();clearDraft();}
            send_(combined);
          }else if(ta){
            ta.value=combined;
            ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
            updateComposerDetect(comp,ta.value);syncSendButtons();ta.focus();
          }
        }else{
          toast('No speech detected — try speaking closer to the mic.');
        }
        if(!state.streaming)setAgentAction('idle',{energy:.08});
      }
    }catch(err){
      voiceState.transcribing=false;
      _restoreComposerPlaceholder(comp);
      _syncVoiceButtons();
      toast('Voice transcription failed: '+(err&&err.message?err.message:err));
      if(mode==='live'&&voiceState.liveOpen&&!state.streaming){
        _setLiveUI('','Live Agent · Error','Transcription error — tap Mic to retry');
      }
      if(!state.streaming)setAgentAction('idle',{energy:.08});
    }
  };

  try{
    mr.start(250);
    return true;
  }catch(err){
    voiceState.listening=false;
    voiceState.mediaRec=null;
    _cleanupMediaCapture();
    _restoreComposerPlaceholder(comp);
    _syncVoiceButtons();
    toast('Could not start recording: '+(err&&err.message?err.message:err));
    return false;
  }
}
async function startListening(mode,comp){
  stopSpeaking();
  if(voiceState.listening){stopListening({cancel:true});return false;}
  if(voiceState.transcribing)return false;

  const SR=_getSpeechRecognition();
  // In Electron or browsers without SpeechRecognition (or after an SR network/service error),
  // use MediaRecorder + backend /api/voice/transcribe directly.
  if(voiceState.preferServerStt||!SR){
    return _startMediaRecorderListening(mode,comp);
  }

  if(navigator.mediaDevices&&navigator.mediaDevices.getUserMedia){
    try{const s=await navigator.mediaDevices.getUserMedia({audio:true});s.getTracks().forEach(t=>t.stop());}catch(err){
      toast('Microphone permission denied — allow mic access to use voice.');
      if(mode==='live'&&voiceState.liveOpen)_setLiveUI('','Live Agent · Mic Denied','Microphone permission denied');
      return false;
    }
  }
  const rec=new SR();
  rec.lang=navigator.language||'en-US';
  rec.interimResults=true;
  rec.continuous=(mode==='composer');
  voiceState.rec=rec;
  voiceState.mode=mode;
  voiceState.composer=comp||null;
  voiceState.finalBuffer='';
  voiceState.cancelNext=false;
  voiceState.submitOnStop=false;
  voiceState.listening=true;
  _syncVoiceButtons();
  if(mode==='live'){
    _setLiveUI('listening','Live Agent · Listening…','Speak your command now…');
    setAgentAction('researching',{energy:.78,label:'Listening…'});
  }
  let lastTranscript='';
  let fellBack=false;
  rec.onresult=ev=>{
    let fin='',inter='';
    for(let i=0;i<ev.results.length;i++){
      const res=ev.results[i];
      if(res.isFinal)fin+=res[0].transcript+' ';
      else inter+=res[0].transcript;
    }
    const combined=(fin+inter).trim();
    lastTranscript=combined;
    voiceState.finalBuffer=fin.trim();
    if(mode==='composer'&&comp){
      const ta=comp.querySelector('textarea');
      if(ta){
        ta.value=combined;
        ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
        updateComposerDetect(comp,ta.value);syncSendButtons();
      }
    }else if(mode==='live'){
      _setLiveUI('listening','Live Agent · Listening…',combined||'Listening…');
    }
  };
  rec.onerror=ev=>{
    voiceState.listening=false;
    voiceState.rec=null;
    _syncVoiceButtons();
    // Automatically fall back to MediaRecorder + server STT when browser SpeechRecognition fails
    if(ev.error==='network'||ev.error==='service-not-allowed'||ev.error==='audio-capture'){
      fellBack=true;
      voiceState.preferServerStt=true;
      _startMediaRecorderListening(mode,comp);
      return;
    }
    if(ev.error!=='aborted'&&ev.error!=='no-speech'){
      toast('Voice input error: '+ev.error);
    }
    if(mode==='live'&&voiceState.liveOpen&&!state.streaming){
      _setLiveUI('','Live Agent · Ready',ev.error==='not-allowed'?'Microphone permission denied':'Tap Mic to retry');
    }
  };
  rec.onend=()=>{
    if(fellBack)return;
    const wasListening=voiceState.listening;
    const cancelled=voiceState.cancelNext;
    const shouldSubmit=voiceState.submitOnStop;
    voiceState.listening=false;
    voiceState.rec=null;
    _syncVoiceButtons();
    if(cancelled)return;
    const spoken=(voiceState.finalBuffer||lastTranscript||'').trim();
    if(mode==='live'&&voiceState.liveOpen){
      if(spoken){
        submitLiveCommand(spoken);
      }else if(wasListening&&!state.streaming){
        if(voiceState.handsFree){
          setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},350);
        }else{
          _setLiveUI('','Live Agent · Ready','Did not catch that — tap Mic to talk');
          setAgentAction('idle',{energy:.12});
        }
      }
    }else if(mode==='composer'&&comp){
      const ta=comp.querySelector('textarea');
      if(spoken){
        if(shouldSubmit){
          if(ta){ta.value='';ta.style.height='auto';updateComposerDetect(comp,'');syncSendButtons();clearDraft();}
          send_(spoken);
        }else if(ta){
          ta.value=spoken;ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
          updateComposerDetect(comp,ta.value);syncSendButtons();ta.focus();
        }
      }
      if(!state.streaming)setAgentAction('idle',{energy:.08});
    }
  };
  try{rec.start();return true;}catch(e){
    voiceState.listening=false;voiceState.rec=null;_syncVoiceButtons();
    voiceState.preferServerStt=true;
    return _startMediaRecorderListening(mode,comp);
  }
}
function toggleComposerMic(anchor){
  const comp=anchor?anchor.closest('.composer'):document.querySelector(bodyComposerSel());
  if(voiceState.transcribing)return;
  if(voiceState.listening){
    stopListening({submit:true});
    return;
  }
  startListening('composer',comp);
}
function submitLiveCommand(text){
  const cmd=(text||'').trim();if(!cmd)return;
  stopListening({cancel:true});stopSpeaking();
  _appendLiveMsg('user',cmd);
  voiceState.liveAcc='';voiceState.spokenIdx=0;
  voiceState.liveTurnEl=document.createElement('div');
  voiceState.liveTurnEl.className='live-msg agent';
  voiceState.liveTurnEl.textContent='Thinking…';
  const feed=$('#liveFeed');if(feed){feed.appendChild(voiceState.liveTurnEl);feed.scrollTop=feed.scrollHeight;}
  _setLiveUI('thinking','Live Agent · Thinking…',cmd);
  if(state.streaming){
    state.queuedMessage=cmd;
    const tcid=state.streamingCid||state.cid||'';
    fetch('/api/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({conversation_id:tcid,all:!tcid})}).catch(()=>{});
    return;
  }
  send_(cmd);
}
function startLiveConversation(){
  voiceState.liveOpen=true;
  document.body.classList.add('nix-live-open');
  const panel=_ensureDockedLivePanel();
  if(panel){
    panel.classList.add('on');
    panel.classList.remove('collapsed');
  }
  _liveStartAt=Date.now();
  clearInterval(_liveClockTimer);
  const tick=()=>{
    const tEl=$('#nldTimer');if(!tEl)return;
    const sec=Math.max(0,Math.floor((Date.now()-_liveStartAt)/1000));
    tEl.textContent=Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0');
  };
  tick();
  _liveClockTimer=setInterval(tick,1000);
  $$('.live-btn,.comp-live').forEach(b=>b.classList.add('on'));
  syncSendButtons();
  _setLiveUI('listening','Nix','Listening. Ask anything.');
  ambientScene&&ambientScene.triggerPulse(0.85);
  startListening('live');
}
function stopLiveConversation(){
  voiceState.liveOpen=false;
  document.body.classList.remove('nix-live-open');
  clearInterval(_liveClockTimer);_liveClockTimer=null;
  stopListening({cancel:true});stopSpeaking();
  const panel=$('#nixLiveDock');
  if(panel){
    panel.classList.remove('on');
    const dock=panel.closest('.composer-dock');
    if(dock)dock.classList.remove('live-speaking','live-listening');
  }
  const ov=$('#liveConvOverlay');if(ov)ov.classList.remove('on');
  $$('.live-btn,.comp-live').forEach(b=>b.classList.remove('on'));
  syncSendButtons();
  if(!state.streaming)setAgentAction('idle',{energy:.08});
}
if($('#liveCloseBtn'))$('#liveCloseBtn').onclick=stopLiveConversation;
if($('#liveMicBtn'))$('#liveMicBtn').onclick=()=>{
  if(voiceState.speaking||state.streaming){stopSpeaking();if(state.streaming)stopCurrentRun();}
  if(voiceState.listening){stopListening({submit:true});}else if(!voiceState.transcribing){startListening('live');}
};
if($('#liveInterruptBtn'))$('#liveInterruptBtn').onclick=()=>{
  stopSpeaking();
  if(state.streaming)stopCurrentRun();
  stopListening({cancel:true});
  startListening('live');
};
if($('#liveTtsToggle'))$('#liveTtsToggle').onclick=e=>{
  voiceState.ttsOn=!voiceState.ttsOn;
  if(!voiceState.ttsOn)stopSpeaking();
  e.target.textContent='Voice: '+(voiceState.ttsOn?'On':'Muted');
};
if($('#liveLoopToggle'))$('#liveLoopToggle').onclick=e=>{
  voiceState.handsFree=!voiceState.handsFree;
  e.target.textContent='Hands-Free: '+(voiceState.handsFree?'On':'Off');
};
if($('#liveTypeForm'))$('#liveTypeForm').onsubmit=e=>{
  e.preventDefault();
  const inp=$('#liveTypeInput');if(!inp)return;
  const v=inp.value.trim();if(!v)return;
  inp.value='';
  submitLiveCommand(v);
};

/* ================= popovers ================= */
let openPopId=null;
function positionPop(pop,anchor){
  const r=anchor.getBoundingClientRect();
  pop.style.visibility='hidden';
  pop.classList.add('open');
  const availAbove=Math.max(140,r.top-16);
  const maxH=Math.min(360,availAbove);
  pop.style.maxHeight=maxH+'px';
  const pw=pop.offsetWidth;
  const ph=Math.min(pop.offsetHeight,maxH);
  let left=Math.min(Math.max(8,r.left),innerWidth-pw-8);
  // Always open upwards above the anchor (never flip downward off the screen)
  let top=Math.max(8,r.top-ph-8);
  pop.style.left=left+'px';pop.style.top=top+'px';pop.style.visibility='';
}
function closePops(){$$('.pop').forEach(p=>p.classList.remove('open'));openPopId=null;mentionState.open=false;}
function openPop(id,anchor){
  if(openPopId===id){closePops();return;}
  closePops();buildPop(id);const pop=$('#pop-'+id);positionPop(pop,anchor);openPopId=id;
}
document.addEventListener('click',e=>{if(!e.target.closest('.pop')&&!e.target.closest('[data-act]'))closePops();});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closePops();});
function buildPop(id){
  const pop=$('#pop-'+id);
  if(id==='project'){
    let h='<div class="pop-head">Projects</div>';
    if(!state.projects.length){
      h+='<div class="pop-empty">No projects yet</div>';
    }else{
      for(const p of state.projects){
        const sel=p===state.project;
        h+=`<button class="pop-item${sel?' sel':''}" data-proj="${esc(p)}">${ICO.folder}<span class="pi-main">${esc(p)}</span><svg class="pi-check icon" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg></button>`;
      }
    }
    h+='<div class="pop-sep"></div><button class="pop-item" data-new-proj="1">'+ICO.plus+'<span class="pi-main">Create new project</span></button>';
    h+='<form class="pop-create-form" id="newProjForm" style="display:none"><input id="newProjInput" placeholder="Project name…" maxlength="60" /><button type="submit">Create</button></form>';
    pop.innerHTML=h;
    pop.querySelectorAll('[data-proj]').forEach(b=>b.onclick=()=>{
      state.project=b.dataset.proj;saveProjects();closePops();toast('Project: '+state.project);
    });
    const newBtn=pop.querySelector('[data-new-proj]'),form=pop.querySelector('#newProjForm'),inp=pop.querySelector('#newProjInput');
    if(newBtn&&form&&inp){
      newBtn.onclick=(e)=>{e.stopPropagation();form.style.display='flex';inp.focus();};
      form.onsubmit=async(e)=>{
        e.preventDefault();
        const name=inp.value.trim();if(!name)return;
        try{await API.post('/api/projects',{name});}catch{}
        if(!state.projects.includes(name))state.projects.push(name);
        state.project=name;saveProjects();closePops();toast('Created project: '+name);
      };
    }
    return;
  }
  if(id==='profile'){
    let h='<div class="pop-head">Agent profile</div>';
    for(const p of AGENT_PROFILES){
      h+=`<button class="pop-item col${p.id===state.profile?' sel':''}" data-profile="${p.id}"><span class="pi-main">${p.name} <span style="font-size:11px;color:var(--muted)">· ${p.effort}</span></span><span class="pi-desc">${p.desc}</span></button>`;
    }
    pop.innerHTML=h;
    pop.querySelectorAll('[data-profile]').forEach(b=>b.onclick=()=>selectProfile(b.dataset.profile));
    return;
  }
function _baseModelInfo(m){
  const rawId=String(m.id||'');
  const rawName=String(m.name||rawId);
  const effMatch=rawId.match(/-(low|medium|high|xhigh|extra[-_ ]?high)$/i);
  const effKey=effMatch?effMatch[1].toLowerCase().replace(/[-_ ]/g,''):'';
  const baseId=effMatch?rawId.slice(0,rawId.length-effMatch[0].length):rawId;
  let cleanName=rawName
    .replace(/\s*\((low|medium|high|xhigh|extra\s*high|nix cli|gemini direct|custom openai|thinking|quota|\d+%)\)/gi,'')
    .replace(/-(low|medium|high|xhigh|extra-high)$/i,'')
    .replace(/\s{2,}/g,' ')
    .trim();
  if(!cleanName)cleanName=baseId;
  const lowId=rawId.toLowerCase();
  const pg=String(m.provider_group||m.provider||'').toLowerCase();
  const isLocal=lowId.startsWith('local:')||pg==='llamacpp'||pg==='local'||lowId.endsWith('.gguf')||m.engine==='llamacpp';
  const isLegacy=lowId.startsWith('gemini-cli/')||lowId.includes('gemini-2.5')||lowId.includes('gemini-3.1')||lowId.includes('desktop-app');
  const isAntigravity=!isLocal&&!isLegacy&&(lowId.includes('gemini-4')||lowId.includes('claude-')||lowId.includes('orchestrator')||lowId.startsWith('antigravity')||pg==='antigravity'||m.engine==='nix_cli'||m.engine==='antigravity');
  const group=isLocal?'local':(isAntigravity?'antigravity':'other');
  return {baseId,cleanName,effKey,group,engine:isLocal?'llamacpp':(m.engine||'nix_cli')};
}
function _groupModelsByProvider(models){
  const groups={antigravity:[],local:[],other:[]};
  const byKey=new Map();
  for(const m of (models||[])){
    const info=_baseModelInfo(m);
    const key=info.group+'::'+info.baseId.toLowerCase();
    let entry=byKey.get(key);
    if(!entry){
      entry={baseId:info.baseId,name:info.cleanName,group:info.group,engine:info.engine,defaultId:m.id,variants:{},_metaEff:null};
      byKey.set(key,entry);
      groups[info.group].push(entry);
    }
    if(info.effKey){entry.variants[info.effKey]=m.id;}
    if(info.effKey==='medium'||!entry.defaultId)entry.defaultId=m.id;
    if(Array.isArray(m.efforts)&&m.efforts.length)entry._metaEff=m.efforts.slice();
  }
  const EFF_LABEL={low:'Low',medium:'Medium',high:'High',xhigh:'Extra High',extrahigh:'Extra High'};
  const order=['gemini-4-neon','gemini-4-carbon','gemini-4-hydrogen','orchestrator','claude-opus-5-5','claude-sonnet-5-5'];
  groups.antigravity.sort((a,b)=>{
    const ia=order.findIndex(k=>a.baseId.toLowerCase().includes(k));
    const ib=order.findIndex(k=>b.baseId.toLowerCase().includes(k));
    return (ia<0?99:ia)-(ib<0?99:ib);
  });
  for(const grp of ['antigravity','local','other'])for(const e of groups[grp]){
    const fromMeta=e._metaEff&&e._metaEff.length?e._metaEff:null;
    const fromVariants=Object.keys(e.variants).filter(k=>EFF_LABEL[k]).map(k=>EFF_LABEL[k]);
    e.efforts=fromMeta||(fromVariants.length?Array.from(new Set(fromVariants)):['Default']);
    delete e._metaEff;
  }
  return groups;
}
function effortsForModel(id){
  const groups=_groupModelsByProvider(state.models);
  const base=_baseModelInfo({id:id,name:id}).baseId.toLowerCase();
  const all=[...(groups.antigravity||[]),...(groups.local||[]),...(groups.other||[])];
  const e=all.find(x=>x.baseId.toLowerCase()===base)||all.find(x=>x.id===id);
  return (e&&e.efforts&&e.efforts.length)?e.efforts:['Default'];
}
function normalizedEffort(){
  const supported=effortsForModel(state.model);
  if(supported.indexOf(state.effort)>=0)return state.effort;
  if(supported.indexOf('High')>=0)return 'High';
  return supported[0]||'Default';
}
function _resolveModelVariant(entry,effort){
  const k=String(effort||'High').toLowerCase().replace(/\s+/g,'');
  if(entry.variants[k])return entry.variants[k];
  if(k==='extrahigh'&&entry.variants.high)return entry.variants.high;
  return entry.defaultId||Object.values(entry.variants)[0]||entry.baseId;
}
function _selectGroupedModel(entry,effort){
  if(effort){state.effort=effort;localStorage.setItem('nix.effort',state.effort);}
  const resolved=_resolveModelVariant(entry,state.effort);
  state.model=resolved;localStorage.setItem('nix.model',state.model);
  if(entry.engine)state.activeEngine=entry.engine;
  refreshChips();syncSettings();closePops();updateAgentStatus();
  if(typeof syncGeminiWorkspaceUI==='function')syncGeminiWorkspaceUI();
  ambientScene&&ambientScene.setAIContext({model:state.model,engine:state.activeEngine});
}
function _openModelEffortPop(entry,anchorBtn){
  const sub=$('#pop-model-effort');if(!sub)return;
  $$('.model-eff-btn.open').forEach(b=>b.classList.remove('open'));
  if(anchorBtn)anchorBtn.classList.add('open');
  const activeBase=_baseModelInfo({id:state.model,name:state.model}).baseId.toLowerCase();
  const isSameModel=activeBase===entry.baseId.toLowerCase();
  let h=`<div class="pop-head nw-eff-head"><span>Thinking effort</span><span class="nw-info-i" title="Controls reasoning depth for this model">i</span></div>`;
  const supported=(entry.efforts&&entry.efforts.length)?entry.efforts:['Default'];
  for(const e of supported){
    const sel=isSameModel&&e===normalizedEffort();
    h+=`<button class="pop-item${sel?' sel':''}" data-meff="${e}"><span class="pi-main">${e}</span><svg class="pi-check icon" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg></button>`;
  }
  sub.innerHTML=h;
  sub.style.visibility='hidden';
  sub.classList.add('open');
  const popEl=$('#pop-model');
  const pr=popEl?popEl.getBoundingClientRect():anchorBtn.getBoundingClientRect();
  const rr=anchorBtn.getBoundingClientRect();
  const pw=sub.offsetWidth||188,ph=sub.offsetHeight||184;
  let left=pr.right+6;
  if(left+pw>innerWidth-8)left=Math.max(8,pr.left-pw-6);
  let top=Math.min(Math.max(8,rr.top-36),innerHeight-ph-8);
  sub.style.left=left+'px';sub.style.top=top+'px';sub.style.visibility='';
  sub.querySelectorAll('[data-meff]').forEach(b=>b.onclick=(ev)=>{
    ev.stopPropagation();
    _selectGroupedModel(entry,b.dataset.meff);
  });
}
  if(id==='model'){
    const grouped=_groupModelsByProvider(state.models);
    const activeBase=_baseModelInfo({id:state.model,name:state.model}).baseId.toLowerCase();
    const agEntries=grouped.antigravity||[];
    const gemEntries=grouped.gemini||[];
    const nousEntries=grouped.nous||[];
    const localEntries=grouped.local||[];
    const otherEntries=Object.keys(grouped)
      .filter(k=>!['antigravity','gemini','nous','local'].includes(k))
      .flatMap(k=>grouped[k]||[]);
    const allEntries=[...agEntries,...gemEntries,...nousEntries,...localEntries,...otherEntries];
    const badgeFor=(entry)=>{
      const low=(entry.baseId+' '+entry.name).toLowerCase();
      const raw=(state.models||[]).find(m=>m.id===entry.baseId)||entry.raw||entry;
      const parts=[];
      if(raw.is_free||low.includes(':free'))parts.push('<span class="nw-mtag free">FREE</span>');
      const ctx=Number(raw.context_length||0);
      if(ctx>=1000000)parts.push(`<span class="nw-mtag ctx">${Math.round(ctx/1000000)}M</span>`);
      else if(ctx>=16000)parts.push(`<span class="nw-mtag ctx">${Math.round(ctx/1000)}K</span>`);
      if(entry.group==='local')parts.push('<span class="nw-mtag">GPU</span>');
      else if(low.includes('claude-agent-sdk'))parts.push('<span class="nw-mtag">BG</span>');
      else if(entry.group==='gemini'&&!parts.length)parts.push('<span class="nw-mtag">OAuth</span>');
      return parts.join('');
    };
    const renderEntryRow=(entry)=>{
      const sel=entry.baseId.toLowerCase()===activeBase;
      const raw=(state.models||[]).find(m=>m.id===entry.baseId)||entry;
      const isFree=!!(raw.is_free||(entry.baseId||'').toLowerCase().includes(':free'));
      const hasEff=(entry.efforts&&entry.efforts.length)>1;
      const effLabel=sel?normalizedEffort():(entry.efforts&&entry.efforts.includes('Medium')?'Medium':(entry.efforts&&entry.efforts[0]||''));
      const effTxt=hasEff?`<span class="nw-meff">${esc(effLabel)}</span>`:'';
      const dotCls=entry.usable===false?'nix-live-dot idle':'nix-live-dot';
      const rightGlyph=sel
        ? '<svg class="pi-check icon" style="opacity:1" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg>'
        : '<span class="nw-mchev">›</span>';
      return `<div class="model-row${sel?' sel-row':''}" data-model-grp="${esc(entry.group)}" data-model-free="${isFree?'1':'0'}" data-model-search="${esc((entry.name+' '+entry.baseId+' '+entry.group).toLowerCase())}"><button type="button" class="pop-item model-pick${sel?' sel':''}" data-base-model="${esc(entry.baseId)}" data-group="${entry.group}"><span class="${dotCls}" title="${entry.usable===false?'Standby':'Live'}"></span>${modelBrandIcon(entry.baseId)}<span class="pi-main"><span class="nw-mname">${esc(entry.name)}</span>${effTxt}${badgeFor(entry)}</span></button>${hasEff?`<button type="button" class="model-eff-btn" data-eff-trigger="${esc(entry.baseId)}" data-group="${entry.group}" title="Thinking effort for ${esc(entry.name)}" aria-label="Thinking effort">${rightGlyph}</button>`:`<span class="model-eff-btn" style="pointer-events:none">${rightGlyph}</span>`}</div>`;
    };
    const renderGroup=(label,color,items)=>{
      if(!items.length)return '';
      let s=`<div class="nix-mgroup" data-group-wrap="${esc(label)}"><div class="nw-u-grp" style="padding:4px 8px 2px;font-size:10px;text-transform:uppercase;letter-spacing:.04em;color:${color};">${esc(label)} (${items.length})</div>`;
      for(const entry of items)s+=renderEntryRow(entry);
      return s+'</div>';
    };
    const liveProviders=[agEntries.length,gemEntries.length,nousEntries.length,localEntries.length,otherEntries.length].filter(Boolean).length;
    let h=`<div class="nix-model-head"><div class="pop-head">Live Models · ${allEntries.length}</div><button type="button" class="nix-model-refresh" data-refresh-models="1">Refresh</button></div>`;
    if(allEntries.length>4){
      h+=`<input type="search" class="nix-model-search" placeholder="Filter live models…" autocomplete="off" />`;
      h+=`<div class="nix-mfilters"><button type="button" class="nix-mf-btn on" data-mf="all">All</button><button type="button" class="nix-mf-btn" data-mf="free">Free</button><button type="button" class="nix-mf-btn" data-mf="google">Google</button><button type="button" class="nix-mf-btn" data-mf="nous">Nous (${nousEntries.length})</button><button type="button" class="nix-mf-btn" data-mf="local">GPU</button></div>`;
    }
    h+='<div class="nix-model-scroll">';
    if(!allEntries.length){
      h+='<div class="pop-empty">No live models detected — click Refresh</div>';
    }else{
      h+=renderGroup('Google CLI / Antigravity','#60a5fa',agEntries);
      h+=renderGroup('Gemini Account','#a78bfa',gemEntries);
      h+=renderGroup('Nous Portal (Live Proxy)','#f59e0b',nousEntries);
      h+=renderGroup('Local GPU (E:\\Model)','#34d399',localEntries);
      h+=renderGroup('Background SDK','#38bdf8',otherEntries);
    }
    h+='</div>';
    h+='<div class="pop-sep"></div><button type="button" class="pop-item nw-usage-btn" data-open-usage="1"><svg class="icon" viewBox="0 0 24 24"><path d="M12 14l4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0z"/></svg><span class="pi-main">View Usage</span><span class="nw-mchev">›</span></button>';
    h+=`<div class="pop-sep"></div><div class="agy-plan-foot"><div class="agy-plan-meta"><b>${liveProviders} Active Provider${liveProviders===1?'':'s'}</b><span>Live sync · BG: Claude SDK</span></div><button type="button" class="agy-plan-btn" data-open-settings-models="1">Manage</button></div>`;
    pop.innerHTML=h;
    const refBtn=pop.querySelector('[data-refresh-models]');
    if(refBtn)refBtn.onclick=async(ev)=>{
      ev.stopPropagation();
      refBtn.disabled=true;refBtn.textContent='…';
      try{await API.post('/api/models/refresh',{});await loadModels();openPop('model');}
      catch(_){refBtn.disabled=false;refBtn.textContent='Refresh';}
    };
    const searchEl=pop.querySelector('.nix-model-search');
    let activeFilter='all';
    const applyModelFilter=()=>{
      const q=(searchEl?searchEl.value:'').trim().toLowerCase();
      pop.querySelectorAll('.model-row').forEach(r=>{
        const txt=r.dataset.modelSearch||'';
        const grp=r.dataset.modelGrp||'';
        const isFree=r.dataset.modelFree==='1';
        let ok=!q||txt.includes(q);
        if(ok&&activeFilter==='free')ok=isFree;
        else if(ok&&activeFilter==='google')ok=(grp==='antigravity'||grp==='gemini');
        else if(ok&&activeFilter==='nous')ok=(grp==='nous');
        else if(ok&&activeFilter==='local')ok=(grp==='local');
        r.style.display=ok?'':'none';
      });
      pop.querySelectorAll('.nix-mgroup').forEach(g=>{
        const any=[...g.querySelectorAll('.model-row')].some(r=>r.style.display!=='none');
        g.style.display=any?'':'none';
      });
    };
    if(searchEl){
      searchEl.onclick=(ev)=>ev.stopPropagation();
      searchEl.oninput=applyModelFilter;
    }
    pop.querySelectorAll('[data-mf]').forEach(btn=>{
      btn.onclick=(ev)=>{
        ev.stopPropagation();
        activeFilter=btn.dataset.mf||'all';
        pop.querySelectorAll('[data-mf]').forEach(b=>b.classList.toggle('on',b===btn));
        applyModelFilter();
      };
    });
    const planBtn=pop.querySelector('[data-open-settings-models]');
    if(planBtn)planBtn.onclick=()=>{closePops();if(window.NixWorkbenchUI&&window.NixWorkbenchUI.openSettings)window.NixWorkbenchUI.openSettings('models');};
    const findEntry=(base,grp)=>allEntries.find(x=>x.baseId===base&&x.group===grp)||allEntries.find(x=>x.baseId===base);
    pop.querySelectorAll('.model-row').forEach(row=>{
      const pick=row.querySelector('[data-base-model]');
      const trig=row.querySelector('[data-eff-trigger]');
      if(pick){
        pick.onclick=()=>{
          const entry=findEntry(pick.dataset.baseModel,pick.dataset.group);
          if(entry)_selectGroupedModel(entry,null);
        };
      }
      row.onmouseenter=()=>{
        const up=$('#pop-usage');if(up)up.classList.remove('open');
        if(trig){
          const entry=findEntry(trig.dataset.effTrigger,trig.dataset.group);
          if(entry)_openModelEffortPop(entry,trig);
        }else{
          const sub=$('#pop-model-effort');
          if(sub)sub.classList.remove('open');
        }
      };
      if(trig){
        trig.onclick=(ev)=>{
          ev.stopPropagation();
          const entry=findEntry(trig.dataset.effTrigger,trig.dataset.group);
          if(entry)_openModelEffortPop(entry,trig);
        };
      }
    });
    const uBtn=pop.querySelector('[data-open-usage]');
    if(uBtn){
      const openUsageFlyout=(ev)=>{
        if(ev)ev.stopPropagation();
        const sub=$('#pop-model-effort');if(sub)sub.classList.remove('open');
        const up=$('#pop-usage');if(!up)return;
        const ring=(pct)=>{
          const p=Math.max(0,Math.min(100,Number(pct)||0)),r=7.5,c=2*Math.PI*r,off=c*(1-p/100);
          const col=p>30?'#52a354':p>12?'#f59e0b':'#ef4444';
          return `<svg width="18" height="18" viewBox="0 0 20 20"><circle cx="10" cy="10" r="${r}" fill="none" stroke="rgba(255,255,255,0.14)" stroke-width="2"/><circle cx="10" cy="10" r="${r}" fill="none" stroke="${col}" stroke-width="2" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 10 10)"/></svg>`;
        };
        const renderUsageLoading=()=>{
          up.innerHTML=`<div class="pop-head">Usage</div><div class="usage-note" style="padding:10px;color:var(--muted)">Loading usage…</div>`;
        };
        const renderUsageLive=(u)=>{
          window._nixLastUsage=u||{};
          const pv=u&&u.providers?u.providers:{};
          const perModel=Array.isArray(u&&u.per_model?u.per_model:[])?u.per_model:[];
          const fmt=n=>n>=1e6?(n/1e6).toFixed(1)+'M':n>=1e3?(n/1e3).toFixed(1)+'K':String(n||0);
          const pctColor=(pct)=>{
            const p=Number(pct)||0;
            return p>30?'#52a354':p>12?'#f59e0b':'#ef4444';
          };
          const ring=(pct)=>{
            const p=Math.max(0,Math.min(100,Number(pct)||0)),r=7.5,c=2*Math.PI*r,off=c*(1-p/100);
            const col=p>30?'#52a354':p>12?'#f59e0b':'#ef4444';
            return `<svg width="18" height="18" viewBox="0 0 20 20"><circle cx="10" cy="10" r="${r}" fill="none" stroke="rgba(255,255,255,0.14)" stroke-width="2"/><circle cx="10" cy="10" r="${r}" fill="none" stroke="${col}" stroke-width="2" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 10 10)"/></svg>`;
          };
          // Per-model usage rows with accurate limits (infinity or token counts)
          let modelRows='';
          for(const m of perModel){
            const mid=m.id||m.name||'unknown';
            const bucket=m.bucket||'other';
            const t5h=m.tokens_5h||0, t7d=m.tokens_7d||0;
            const tr5h=m.turns_5h||0, tr7d=m.turns_7d||0;
            const qpct=m.quota_pct_left==null?null:m.quota_pct_left;
            const depleted=Boolean(m.depleted);
            const hasLimit=qpct!=null;
            const limitLabel=hasLimit?`${qpct}% left`:(depleted?'Depleted':'∞');
            const limitColor=hasLimit?pctColor(qpct):'#60a5fa';
            modelRows+=`
              <div class="nw-u-row" style="border-bottom:1px solid rgba(255,255,255,0.06);padding:6px 0">
                <div style="display:flex;align-items:center;gap:8px;flex:1;min-width:0">
                  <div style="font-size:11.5px;color:var(--fg);font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(mid)}</div>
                  <span style="font-size:10px;color:var(--muted);flex:none">${bucket}</span>
                </div>
                <div style="display:flex;align-items:center;gap:10px;font-size:11px;color:var(--muted);flex:none;min-width:120px">
                  <span>5h: ${fmt(t5h)} (${tr5h}t) · 7d: ${fmt(t7d)} (${tr7d}t)</span>
                  <span style="color:${limitColor};font-weight:500">${hasLimit?limitLabel:'∞ no limit'}</span>
                </div>
              </div>`;
          }
          if(!modelRows){
            modelRows='<div style="padding:8px 10px;font-size:11.5px;color:var(--muted)">No per-model usage data yet.</div>';
          }
          const gem=pv.gemini_desktop||pv.antigravity||pv.gemini_account||{weekly_pct_left:100,weekly_reset_in:'7d',five_h_pct_left:100,five_h_reset_in:'5h'};
          const cg=pv.claude_gpt||{weekly_pct_left:100,weekly_reset_in:'7d',five_h_pct_left:100,five_h_reset_in:'5h'};
          up.innerHTML=`
            <div class="pop-head">Usage</div>
            <div class="nw-u-grp agy-u-section">Per-Model Usage</div>
            ${modelRows}
            <div class="nw-u-grp agy-u-section" style="margin-top:10px">Provider Limits</div>
            <div class="nw-u-row"><div><div class="agy-u-lbl">Gemini Models</div><span>Resets in ${esc(gem.weekly_reset_in||'7d')}</span></div><div class="nw-u-val"><span>${gem.weekly_pct_left}% left</span>${ring(gem.weekly_pct_left)}</div></div>
            <div class="nw-u-row"><div><div class="agy-u-lbl">Gemini 5h limit</div><span>Resets in ${esc(gem.five_h_reset_in||'5h')}</span></div><div class="nw-u-val"><span>${gem.five_h_pct_left}% left</span>${ring(gem.five_h_pct_left)}</div></div>
            <div class="nw-u-row"><div><div class="agy-u-lbl">Claude &amp; GPT Weekly</div><span>Resets in ${esc(cg.weekly_reset_in||'7d')}</span></div><div class="nw-u-val"><span>${cg.weekly_pct_left}% left</span>${ring(cg.weekly_pct_left)}</div></div>
            <div class="nw-u-row"><div><div class="agy-u-lbl">Claude &amp; GPT 5h</div><span>Resets in ${esc(cg.five_h_reset_in||'5h')}</span></div><div class="nw-u-val"><span>${cg.five_h_pct_left}% left</span>${ring(cg.five_h_pct_left)}</div></div>
          `;
        };
        const positionUsage=()=>{
          const pr=pop.getBoundingClientRect();
          const pw=up.offsetWidth||308,ph=up.offsetHeight||360;
          let left=pr.right+8;
          if(left+pw>innerWidth-8)left=Math.max(8,pr.left-pw-8);
          let top=Math.min(Math.max(8,pr.bottom-ph),innerHeight-ph-8);
          up.style.left=left+'px';up.style.top=top+'px';up.style.visibility='';
        };
        renderUsageLoading();
        up.style.visibility='hidden';
        up.classList.add('open');
        positionUsage();
        const _pollU=()=>API.get('/api/usage').then(u=>{renderUsageLive(u);positionUsage();});
        if(window._nixUsageTimer)clearInterval(window._nixUsageTimer);
        window._nixUsageTimer=setInterval(()=>{if(!up.classList.contains('open')){clearInterval(window._nixUsageTimer);window._nixUsageTimer=null;return;}_pollU().catch(()=>{});},3000);
        _pollU().catch(()=>{
          up.innerHTML='<div class="pop-head">Live Usage</div><div class="usage-note" style="padding:10px">Unable to fetch live usage right now.</div>';
        });
      };
      uBtn.onmouseenter=openUsageFlyout;
      uBtn.onclick=openUsageFlyout;
    }
  } else if(id==='perm'){
    const curMode=state.permMode||(state.preset==='turbo'?'turbo':'review');
    const opts=[
      {key:'review',preset:'review',title:'Request Review',desc:'Every command requires approval.',ico:PERM_ICONS.review},
      {key:'default',preset:'review',title:'Default',desc:'Ask before sensitive operations.',ico:PERM_ICONS.default},
      {key:'auto',preset:'turbo',title:'Auto',desc:'Automatically decide if commands run.',ico:PERM_ICONS.auto},
      {key:'turbo',preset:'turbo',title:'Turbo',desc:'Approval requests are auto-approved for this chat session.',ico:PERM_ICONS.turbo,badge:'Default'}
    ];
    let h='<div class="pop-head">Local Permissions</div>';
    opts.forEach(o=>{
      const sel=curMode===o.key;
      h+=`<button class="pop-item nw-perm-row${sel?' sel':''}" data-preset="${o.preset}" data-pmode="${o.key}"><span class="nw-perm-ico">${o.ico}</span><span class="nw-perm-txt"><span class="pi-main">${o.title}${o.badge?` <span class="nw-mtag">${o.badge} <span class="nw-info-i">i</span></span>`:''}</span><span class="pi-desc">${o.desc}</span></span><svg class="pi-check icon" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg></button>`;
    });
    pop.innerHTML=h;
    pop.querySelectorAll('[data-pmode]').forEach(b=>b.onclick=()=>{
      const mode=b.dataset.pmode;
      const preset=b.dataset.preset;
      state.permMode=mode;
      state.preset=preset;
      syncPermissionsToBackend(mode,preset);
      localStorage.setItem('nix.permMode',mode);
      localStorage.setItem('nix.preset',preset);
      const modeMsgs={
        review:'Review: every tool call will ask for approval',
        default:'Default: only sensitive operations ask for approval',
        auto:'Auto: safe commands run, risky ones are blocked',
        turbo:'Turbo: approval requests are auto-approved this session'
      };
      if(state.permMode==='turbo'||state.permMode==='auto'){
        const n=autoResolvePendingApprovals();
        const label=state.permMode==='turbo'?'Turbo':'Auto';
        toast(n?`${label}: ${n} pending approval request${n>1?'s':''} auto-approved`
               :(modeMsgs[state.permMode]||''));
      }else toast(modeMsgs[state.permMode]||'');
      refreshChips();syncSettings();closePops();
    });
  } else if(id==='effort'){
    let h='<div class="pop-head">Thinking effort</div>';
    const supported=effortsForModel(state.model);
    for(const e of supported){h+=`<button class="pop-item${e===normalizedEffort()?' sel':''}" data-eff="${e}"><span class="pi-main">${e}</span><svg class="pi-check icon" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg></button>`;}
    pop.innerHTML=h;
    pop.querySelectorAll('[data-eff]').forEach(b=>b.onclick=()=>{state.effort=b.dataset.eff;localStorage.setItem('nix.effort',state.effort);refreshChips();syncSettings();closePops();});
  } else if(id==='context'){
    const ctxItems=[
      {k:'upload',lbl:'Upload video / file',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 16V4M7 9l5-5 5 5M4 20h16"/></svg>'},
      {k:'files',lbl:'Workspace Editor',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>'},
      {k:'folder',lbl:'Folder',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>'},
      {k:'mention',lbl:'Mentions',ico:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/></svg>'},
      {k:'action',lbl:'Actions',ico:'<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M15 7l-6 10"/></svg>'},
      {k:'browser',lbl:'Browser',ico:'<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5"/><path d="M12 8.5h8M8.9 13.8L5 7M15 13.8L11.5 21"/></svg>'},
      {k:'drive',lbl:'Drive',ico:'<svg class="icon" viewBox="0 0 24 24"><path d="M12 4L4.5 17h15L12 4z"/><path d="M8.5 17l3.5-6 3.5 6"/></svg>'}
    ];
    let h='<div class="pop-head">Add Context &amp; Media</div>';
    for(const it of ctxItems)h+=`<button class="pop-item nw-ctx-row" data-ctx="${it.k}">${it.ico}<span class="pi-main">${it.lbl}</span></button>`;
    pop.innerHTML=h;
    pop.querySelectorAll('[data-ctx]').forEach(b=>b.onclick=()=>{
      const k=b.dataset.ctx;closePops();
      const comp=document.querySelector(bodyComposerSel());
      const ta=comp&&comp.querySelector('textarea');
      if(k==='upload'){window.openNixFilePicker();}
      else if(k==='files'){show('editor');}
      else if(k==='folder'){const pa=$('#projAdd');openPop('project',pa||comp);}
      else if(k==='mention'){if(ta){ta.value+=(ta.value&&!/\s$/.test(ta.value)?' ':'')+'@';ta.focus();openMentionFor(ta,comp);syncSendButtons();}}
      else if(k==='action'){if(ta){ta.value+=(ta.value&&!/\s$/.test(ta.value)?' ':'')+'/';ta.focus();openSlashFor(ta,comp);syncSendButtons();}}
      else if(k==='browser'){openDock('browser');}
      else if(k==='drive'){window.openNixFilePicker();}
    });
  } else if(id==='usage'){
    pop.innerHTML='<div class="pop-head">Usage · Real Token Totals</div><div class="usage-note">Loading…</div>';
    API.get('/api/usage').then(u=>{
      const fmt=n=>n>=1e6?(n/1e6).toFixed(1)+'M':n>=1e3?(n/1e3).toFixed(1)+'K':String(n||0);
      const tot=x=>(x.prompt_tokens||0)+(x.completion_tokens||0);
      const wk=tot(u.week),dy=tot(u.day),all=tot(u.all_time);
      const wkPct=all?Math.max(3,Math.round(wk/all*100)):0;
      const dyPct=wk?Math.max(3,Math.round(dy/wk*100)):0;
      pop.innerHTML='<div class="pop-head">Usage · Real Token Totals</div>'+
        usageRow('Last 24h',fmt(dy)+' tokens',dyPct)+
        `<div class="usage-note">${u.day.turns} assistant turn(s) · ${fmt(u.day.prompt_tokens)} in / ${fmt(u.day.completion_tokens)} out</div>`+
        usageRow('Last 7 days',fmt(wk)+' tokens',wkPct)+
        `<div class="usage-note">${u.week.turns} assistant turn(s) · ${fmt(u.week.prompt_tokens)} in / ${fmt(u.week.completion_tokens)} out</div>`+
        `<div class="usage-note" style="margin-top:6px">All time: ${fmt(all)} tokens · ${u.all_time.turns} turns · ${u.conversations} conversation(s)</div>`;
    }).catch(()=>{pop.innerHTML='<div class="pop-head">Usage</div><div class="usage-note">Could not load usage stats.</div>';});
  }
}
function usageRow(label,left,pct){return `<div class="usage-row"><div class="ut"><span>${label}</span><span>${left}</span></div><div class="usage-bar"><i style="width:${pct}%"></i></div></div>`;}

/* ================= rich markdown + code cards with Copy ================= */
function esc(s){return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
const AGY_FILE_PILL_SVG='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>';
function _decodeFileUri(uri){
  let p=String(uri||'').replace(/^file:\/\/\/?/i,'');
  try{p=decodeURIComponent(p);}catch{}
  p=p.replace(/#L\d+(?:-L?\d+)?$/i,'');
  if(!/^[a-zA-Z]:/.test(p)&&!p.startsWith('/'))p='/'+p;
  return p;
}
function inlineMd(s){
  return s
    .replace(/`([^`\n]+)`/g,'<code class="agy-inline-code">$1</code>')
    .replace(/\[([^\]]+)\]\((sidecar:\/\/[^\s)]+)\)/gi,(_,lbl,u)=>{
      return `<a class="agy-sidecar-pill" href="javascript:void(0)" data-open-sidecar="${u.replace(/"/g,'&quot;')}" title="${lbl}"><span class="agy-sidecar-bee">🐝</span><span>${lbl}</span></a>`;
    })
    .replace(/\[([^\]]+)\]\((file:\/\/\/?[^\s)]+)\)/gi,(_,lbl,u)=>{
      const fp=_decodeFileUri(u);
      return `<a class="agy-file-pill" href="javascript:void(0)" data-open-file="${fp.replace(/"/g,'&quot;')}" title="${fp.replace(/"/g,'&quot;')}">${fileIconSvg(fp)}<span>${lbl}</span></a>`;
    })
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,(_,t,u)=>`<a href="${u.replace(/"/g,'&quot;')}" target="_blank" rel="noopener">${t}</a>`)
    .replace(/(^|[\s(>])(file:\/\/\/?[^\s<)"']+)/gi,(_,pre,u)=>{
      const fp=_decodeFileUri(u);
      const base=fp.split(/[\\/]/).pop()||fp;
      return `${pre}<a class="agy-file-pill" href="javascript:void(0)" data-open-file="${fp.replace(/"/g,'&quot;')}" title="${fp.replace(/"/g,'&quot;')}">${fileIconSvg(fp)}<span>${esc(base)}</span></a>`;
    })
    .replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g,'$1<em>$2</em>');
}
const AGY_EMBED_TOKEN_NAMES=[
  '--background','--content','--card','--card-border','--border','--foreground',
  '--muted-foreground','--placeholder','--code-foreground','--primary','--primary-foreground',
  '--secondary','--secondary-foreground','--accent','--link','--success','--warning','--error',
  '--chart-1','--chart-2','--chart-3','--chart-4','--chart-5','--chart-6'
];
const AGY_EMBED_FALLBACK_DARK={
  '--background':'#0e0e11','--content':'#111114','--card':'#18181c','--card-border':'rgba(255,255,255,0.12)',
  '--border':'rgba(255,255,255,0.1)','--foreground':'#f4f4f6','--muted-foreground':'#9ca3af',
  '--placeholder':'#6b7280','--code-foreground':'#e5e7eb','--primary':'#60a5fa','--primary-foreground':'#0b0b0e',
  '--secondary':'#22232a','--secondary-foreground':'#e5e7eb','--accent':'#38bdf8','--link':'#60a5fa',
  '--success':'#4ade80','--warning':'#fbbf24','--error':'#f87171',
  '--chart-1':'#60a5fa','--chart-2':'#4ade80','--chart-3':'#fbbf24','--chart-4':'#c084fc','--chart-5':'#f472b6','--chart-6':'#2dd4bf'
};
const AGY_EMBED_FALLBACK_LIGHT={
  '--background':'#ffffff','--content':'#f8fafc','--card':'#ffffff','--card-border':'rgba(15,23,42,0.1)',
  '--border':'rgba(15,23,42,0.1)','--foreground':'#111827','--muted-foreground':'#64748b',
  '--placeholder':'#94a3b8','--code-foreground':'#1e293b','--primary':'#2563eb','--primary-foreground':'#ffffff',
  '--secondary':'rgba(15,23,42,0.06)','--secondary-foreground':'#334155','--accent':'#2563eb','--link':'#2563eb',
  '--success':'#16a34a','--warning':'#d97706','--error':'#dc2626',
  '--chart-1':'#2563eb','--chart-2':'#16a34a','--chart-3':'#d97706','--chart-4':'#9333ea','--chart-5':'#db2777','--chart-6':'#0d9488'
};
function _resolveEmbedSrc(raw){
  let s=String(raw||'').trim();
  if(!s)return '';
  if(/^https?:\/\//i.test(s)||s.startsWith('/api/artifact/file'))return s;
  if(/^file:\/\//i.test(s)){
    s=s.replace(/^file:\/\/\/?/i,'');
    if(!/^[a-zA-Z]:/.test(s)&&!s.startsWith('/'))s='/'+s;
  }
  return '/api/artifact/file?path='+encodeURIComponent(s);
}
function _applyThemeToEmbed(iframe){
  try{
    const doc=iframe.contentDocument;
    if(!doc||!doc.documentElement)return;
    const isLight=document.documentElement.dataset.theme==='light';
    const scheme=isLight?'light':'dark';
    const fb=isLight?AGY_EMBED_FALLBACK_LIGHT:AGY_EMBED_FALLBACK_DARK;
    const fgColor=isLight?'#111827':'#f4f4f6';
    iframe.style.colorScheme=scheme;
    iframe.style.background='transparent';
    doc.documentElement.dataset.theme=scheme;
    doc.documentElement.style.colorScheme=scheme;
    doc.documentElement.style.background='transparent';
    doc.documentElement.style.color=fgColor;
    if(doc.body){
      doc.body.style.background='transparent';
      doc.body.style.colorScheme=scheme;
      doc.body.style.color=fgColor;
    }
    for(const name of AGY_EMBED_TOKEN_NAMES){
      const val=fb[name]||'';
      if(val)doc.documentElement.style.setProperty(name,val);
    }
    iframe.contentWindow?.dispatchEvent(new CustomEvent('themechange',{detail:{theme:scheme,light:isLight}}));
  }catch{}
}
function _resizeEmbedFrame(iframe){
  try{
    const doc=iframe.contentDocument;
    if(!doc||!doc.body)return;
    const cap=window.innerWidth<=640?450:800;
    const h=Math.max(120,Math.min(cap,Math.max(doc.documentElement.scrollHeight||0,doc.body.scrollHeight||0)+4));
    iframe.style.height=h+'px';
  }catch{}
}
function hydrateAgentEmbeds(root){
  if(!root)return;
  root.querySelectorAll('iframe.agy-embed-frame').forEach(fr=>{
    if(fr.dataset.agyBound==='1')return;
    fr.dataset.agyBound='1';
    fr.addEventListener('load',()=>{
      _applyThemeToEmbed(fr);
      _resizeEmbedFrame(fr);
      setTimeout(()=>_resizeEmbedFrame(fr),250);
    });
  });
}
window.addEventListener('nix:theme-change',()=>{
  $$('iframe.agy-embed-frame').forEach(_applyThemeToEmbed);
});
const AGY_ALERT_META={
  note:{label:'Note',ico:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/></svg>'},
  tip:{label:'Tip',ico:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/></svg>'},
  important:{label:'Important',ico:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3l9 16H3z"/><path d="M12 9v4M12 17h.01"/></svg>'},
  warning:{label:'Warning',ico:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>'},
  caution:{label:'Caution',ico:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><path d="M12 8v4M12 16h.01"/></svg>'}
};
function _renderCodeWrap(lang,code){
  const lbl=lang||'code';
  return `<div class="agy-code-wrap code-card"><div class="agy-code-head code-head"><span class="agy-code-lang code-lang">${esc(lbl)}</span><button type="button" class="agy-code-copy copy-btn" data-copy-code="1"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg><span>Copy</span></button></div><pre class="agy-code-body"><code>${code.replace(/\n$/,'')}</code></pre></div>`;
}
function md(src){
  if(!src)return '';
  const blocks=[];
  let raw=String(src);
  // Extract <agent-embed src="..."></agent-embed> or self-closing <agent-embed src="..."/> before HTML escaping
  raw=raw.replace(/<agent-embed\b[^>]*\bsrc\s*=\s*["']([^"']+)["'][^>]*>(?:<\/agent-embed>)?/gi,(_,embedSrc)=>{
    const url=_resolveEmbedSrc(embedSrc);
    const html=url
      ? `<div class="agy-embed-wrap"><iframe class="agy-embed-frame" src="${url.replace(/"/g,'&quot;')}" sandbox="allow-scripts allow-same-origin" loading="lazy" title="Interactive widget"></iframe></div>`
      : '';
    blocks.push(html);
    return '\n\u0000'+(blocks.length-1)+'\u0000\n';
  });
  let text=esc(raw);
  text=text.replace(/```([\w-]*)\n([\s\S]*?)```/g,(m,lang,code)=>{
    blocks.push(_renderCodeWrap(lang,code));return '\u0000'+(blocks.length-1)+'\u0000';
  });
  // Streaming-safe: render an unclosed trailing code fence cleanly while tokens arrive.
  text=text.replace(/```([\w-]*)\n([\s\S]*)$/,(_,lang,code)=>{
    blocks.push(_renderCodeWrap(lang,code));return '\n\u0000'+(blocks.length-1)+'\u0000';
  });
  const lines=text.split('\n');const out=[];let list=null,listItems=[],tblRows=[],alertKind=null,alertLines=[];
  const flushList=()=>{if(list){out.push('<'+list+'>'+listItems.join('')+'</'+list+'>');listItems=[];list=null;}};
  const flushAlert=()=>{
    if(!alertKind)return;
    const meta=AGY_ALERT_META[alertKind]||AGY_ALERT_META.note;
    const bodyHtml=alertLines.filter(x=>x.trim()!=='').map(x=>'<p>'+inlineMd(x)+'</p>').join('');
    out.push(`<div class="agy-alert ${alertKind}"><div class="agy-alert-head">${meta.ico}<span>${meta.label}</span></div>${bodyHtml}</div>`);
    alertKind=null;alertLines=[];
  };
  const flushTbl=()=>{
    if(!tblRows.length)return;
    const parseRow=r=>r.replace(/^\|/,'').replace(/\|$/,'').split('|').map(c=>inlineMd(c.trim()));
    let th=parseRow(tblRows[0]),bodyStart=1;
    if(tblRows.length>1&&/^\|?[\s:|-]+\|?$/.test(tblRows[1]))bodyStart=2;
    let h='<div class="md-table-wrap"><table class="md-table"><thead><tr>'+th.map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>';
    for(let i=bodyStart;i<tblRows.length;i++)h+='<tr>'+parseRow(tblRows[i]).map(c=>'<td>'+c+'</td>').join('')+'</tr>';
    h+='</tbody></table></div>';
    out.push(h);tblRows=[];
  };
  for(const ln of lines){
    let m;
    if((m=ln.match(/^&gt;\s?\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i))){
      flushList();flushTbl();flushAlert();
      alertKind=m[1].toLowerCase();
      if(m[2]&&m[2].trim())alertLines.push(m[2].trim());
      continue;
    }
    if(alertKind&&(m=ln.match(/^&gt;\s?(.*)$/))){
      alertLines.push(m[1]);
      continue;
    }
    if(alertKind)flushAlert();
    if((m=ln.match(/^\u0000(\d+)\u0000$/))){flushList();flushTbl();out.push(blocks[+m[1]]);continue;}
    if(/^\s*\|.*\|\s*$/.test(ln)){flushList();tblRows.push(ln.trim());continue;}
    flushTbl();
    if(/^\s*([-*_]){3,}\s*$/.test(ln)){flushList();out.push('<hr/>');continue;}
    if((m=ln.match(/^(#{1,4})\s+(.*)/))){flushList();const h=Math.min(5,m[1].length+1);out.push('<h'+h+'>'+inlineMd(m[2])+'</h'+h+'>');continue;}
    if((m=ln.match(/^&gt;\s?(.*)/))){flushList();out.push('<blockquote>'+inlineMd(m[1])+'</blockquote>');continue;}
    if((m=ln.match(/^\s*[-*]\s+\[( |x|X)\]\s+(.*)/))){if(list!=='ul'){flushList();list='ul';}const chk=m[1].toLowerCase()==='x'?'☑ ':'☐ ';listItems.push('<li>'+chk+inlineMd(m[2])+'</li>');continue;}
    if((m=ln.match(/^\s*[-*]\s+(.*)/))){if(list!=='ul'){flushList();list='ul';}listItems.push('<li>'+inlineMd(m[1])+'</li>');continue;}
    if((m=ln.match(/^\s*\d+\.\s+(.*)/))){if(list!=='ol'){flushList();list='ol';}listItems.push('<li>'+inlineMd(m[1])+'</li>');continue;}
    flushList();
    if(ln.trim()!=='')out.push('<p>'+inlineMd(ln)+'</p>');
  }
  flushAlert();flushList();flushTbl();
  return out.join('\n');
}
document.addEventListener('click',async e=>{
  const scEl=e.target.closest('[data-open-sidecar]');
  if(scEl){
    e.preventDefault();
    if(typeof openRightPanel==='function')openRightPanel('swarm');
    else if(window.NixWorkbenchUI&&window.NixWorkbenchUI.openSwarmPanel)window.NixWorkbenchUI.openSwarmPanel();
    return;
  }
  const fpEl=e.target.closest('[data-open-file]');
  if(fpEl){
    e.preventDefault();
    const p=fpEl.dataset.openFile;
    if(p&&typeof openFile==='function')openFile(p);
    return;
  }
  const btn=e.target.closest('[data-copy-code]');if(!btn)return;
  const code=btn.closest('.agy-code-wrap,.code-card')?.querySelector('pre code')?.textContent||'';
  try{
    await navigator.clipboard.writeText(code);
    btn.classList.add('copied');
    const sp=btn.querySelector('span');if(sp)sp.textContent='Copied';
    setTimeout(()=>{btn.classList.remove('copied');if(sp)sp.textContent='Copy';},1500);
  }catch{toast('Could not copy to clipboard.');}
});

/* ================= conversations ================= */
async function loadConversations(){
  const d=await API.get('/api/conversations');
  let list=d.conversations||[];
  if(state.project){
    const tags=JSON.parse(localStorage.getItem('nix.convProjects')||'{}');
    list=list.filter(c=>tags[c.id]===state.project);
  }
  state.conversations=list;renderConvList();
}
function tagConversation(cid){
  if(!cid||!state.project)return;
  const tags=JSON.parse(localStorage.getItem('nix.convProjects')||'{}');
  tags[cid]=state.project;localStorage.setItem('nix.convProjects',JSON.stringify(tags));
}
function renderConvList(){
  renderProjList();
  const box=$('#convList');
  const q=($('#convSearch')?.value||'').trim().toLowerCase();
  const list=q?state.conversations.filter(c=>(c.title||'').toLowerCase().includes(q)):state.conversations;
  if(!list.length){box.innerHTML='<div class="rail-empty">'+(q?'No matches':'No conversations yet')+'</div>';return;}
  box.innerHTML='';
  for(const c of list){
    const meta=classifyCommand(c.title||'');
    const isRun=state.streaming&&state.streamingCid===c.id;
    const el=document.createElement('button');
    el.className='conv-item'+(c.id===state.cid?' on':'')+(isRun?' running':'');
    el.innerHTML=`<span class="conv-ico${isRun?' is-anim':''}" style="--ico-c:${iconHue(meta.icon)}">${taskSvg(meta.icon)}</span><span class="ttl"></span>${isRun?'<span class="conv-live"></span>':''}<span class="del" title="Delete"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></span>`;
    el.querySelector('.ttl').textContent=c.title||'Untitled';
    el.onclick=e=>{if(e.target.closest('.del')){e.stopPropagation();deleteConv(c.id);return;}openConv(c.id);};
    box.appendChild(el);
  }
}
async function deleteConv(id){await API.del('/api/conversations/'+id);if(window.NixTabs)window.NixTabs.closeByCid(id);if(state.cid===id){state.cid=null;show('home');}loadConversations();}
$('#newConv').onclick=()=>{if(!state.streaming){saveDraft();state.cid=null;if(window.NixTabs)window.NixTabs.newTab();show('home');}};
const _cs=$('#convSearch');if(_cs){_cs.oninput=renderConvList;_cs.onkeydown=e=>{if(e.key==='Escape'){_cs.value='';renderConvList();_cs.blur();}};}
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();const c=$('#convSearch');if(c){c.focus();c.select();}}
  if((e.ctrlKey||e.metaKey)&&e.key===','){e.preventDefault();openSettingsModal('general');}
  if(e.key==='Escape'){const sp=$('#page-settings');if(sp&&sp.classList.contains('modal-open')){closeSettingsModal();}}
});
$('#newConv2').onclick=()=>{if(!state.streaming){saveDraft();state.cid=null;if(window.NixTabs)window.NixTabs.newTab();show('home');}};

/* ================= render ================= */
const AGY_SVG={
  copy:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 -960 960 960" fill="currentColor"><path d="M362.31-260Q332-260 311-281t-21-51.31V-787.69Q290-818 311-839t51.31-21H697.69Q728-860 749-839t21,51.31v455.38Q770-302 749-281t-51.31,21H362.31Zm0-60H697.69q4.62,0 8.46-3.85T710-332.31V-787.69q0-4.62-3.85-8.46T697.69-800H362.31q-4.62,0-8.46,3.85T350-787.69v455.38q0,4.62 3.85,8.46t8.46,3.85Zm-140,200Q192-120 171-141t-21-51.31V-677.69q0-12.77 8.62-21.38T180-707.69t21.38,8.62T210-677.69v485.38q0,4.62 3.85,8.46t8.46,3.85H587.69q12.77,0 21.38,8.62T617.69-150t-8.62,21.38T587.69-120H222.31Z"/></svg>',
  undo:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 -960 960 960" fill="currentColor"><path d="M288.08-220v-60H575.15q62.62,0 107.77-41.35t45.15-102.12T682.92-525.39T575.15-566.54H294.31L405.61-455.23l-42.15,42.15L180-596.54L363.46-780l42.15,42.15L294.31-626.54H575.15q87.77,0 150.34,58.58t62.58,144.5T725.5-278.77T575.15-220H288.08Z"/></svg>',
  expand:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 -960 960 960" fill="currentColor"><path d="M480-345 240-585l43-43 197 198 197-197 43 43-240 239Z"/></svg>',
  chevRight:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 -960 960 960" fill="currentColor" class="agy-worked-chev"><path d="M517.85-480l-184-184L376-706.15L602.15-480L376-253.85L333.85-296l184-184Z"/></svg>',
  downArrow:'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 -960 960 960" fill="currentColor"><path d="M450-780v485.08L222.15-522.77L180-480L480-180L780-480l-42.15-42.77L510-294.92V-780H450Z"/></svg>'
};
function _relAge(ts){
  if(!ts)return 'Just now';
  const sec=Math.max(0,Math.floor((Date.now()-(typeof ts==='number'?ts:Date.parse(ts)))/1000));
  if(sec<45)return 'Just now';
  if(sec<3600)return Math.floor(sec/60)+'m ago';
  if(sec<86400)return Math.floor(sec/3600)+'h ago';
  return Math.floor(sec/86400)+'d ago';
}
function userRow(t,meta,isActive,files,ts){
  const text=String(t||'');
  const isLong=text.length>280||text.split('\n').length>6;
  const d=document.createElement('div');
  d.className='u-row agy-user-turn';
  d.setAttribute('data-testid','user-message');
  d.innerHTML=`<h5 class="sr-only">You said</h5><div class="agy-user-turn-inner">${files&&files.length?'<div class="u-files"></div>':''}<div class="agy-user-bubble-frame"><div class="agy-user-bubble u-bub" data-testid="user-message-bubble"><div class="agy-user-content${isLong?' is-clamped':''}" data-testid="user-message-content" dir="auto"></div></div></div><div class="agy-user-actions" data-testid="user-message-actions"><span class="agy-user-age" data-screenshot-volatile="true">${esc(_relAge(ts||Date.now()))}</span>${isLong?`<button type="button" class="agy-icon-btn agy-expand-btn" aria-label="Expand message" title="Expand message">${AGY_SVG.expand}</button>`:''}<button type="button" class="agy-icon-btn agy-copy-btn" aria-label="Copy" title="Copy">${AGY_SVG.copy}</button><button type="button" class="agy-icon-btn agy-undo-btn" data-testid="revert-button" aria-label="Undo to this point" title="Undo to this point">${AGY_SVG.undo}</button></div></div>`;
  if(files&&files.length){
    const uf=d.querySelector('.u-files');
    for(const f of files){const s=document.createElement('span');s.className='u-file';s.textContent='@'+f;uf.appendChild(s);}
  }
  const contentEl=d.querySelector('.agy-user-content');
  contentEl.textContent=text;
  d.querySelector('.agy-copy-btn')?.addEventListener('click',async()=>{
    try{await navigator.clipboard.writeText(text);toast('Copied');}catch{toast('Could not copy');}
  });
  d.querySelector('.agy-expand-btn')?.addEventListener('click',()=>{
    const clamped=contentEl.classList.toggle('is-clamped');
    const b=d.querySelector('.agy-expand-btn');
    if(b)b.title=clamped?'Expand message':'Collapse message';
  });
  d.querySelector('.agy-undo-btn')?.addEventListener('click',()=>{
    if(state.streaming){toast('Stop the current run before undoing.');return;}
    const ta=document.querySelector(bodyComposerSel()+' textarea');
    if(ta){ta.value=text;ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';ta.focus();syncSendButtons();}
    let next=d.nextElementSibling;
    while(next){const rm=next;next=next.nextElementSibling;rm.remove();}
    d.remove();
    updateTurnRail();
    toast('Restored message to composer');
  });
  return d;
}
const TOOL_ICO={
  check_syntax:'<svg class="icon" viewBox="0 0 24 24"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
  update_plan:TASK_ICONS.plan,
  read_file:TASK_ICONS.file_docs,
  search:TASK_ICONS.research,
  glob_files:TASK_ICONS.glob_files,
  list_dir:'<svg class="icon" viewBox="0 0 24 24"><path class="ico-pulse" d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" fill="currentColor" fill-opacity=".16"/></svg>',
  edit_file:TASK_ICONS.edit_file,
  write_file:'<svg class="icon" viewBox="0 0 24 24"><path class="ico-line-1" d="M12 20h9"/><path class="ico-pen" d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" fill="currentColor" fill-opacity=".22"/></svg>',
  run_command:TASK_ICONS.run_terminal,
  web_search:TASK_ICONS.web_search,
  fetch_url:TASK_ICONS.web_fetch,
  remember:TASK_ICONS.memory,
  recall:TASK_ICONS.memory,
  spawn_subagent:TASK_ICONS.fork_branch,
  load_skill:TASK_ICONS.plan,
  ask_question:TASK_ICONS.chat,
  swarm:TASK_ICONS.fork_branch,
  run_workflow:TASK_ICONS.code_build,
  write_artifact:TASK_ICONS.ui_prototype,
  manage_task:TASK_ICONS.run_terminal,
  schedule_task:TASK_ICONS.plan
};
const TOOL_HUE={
  update_plan:'#A855F7',read_file:'#FBBF24',search:'#22D3EE',glob_files:'#38BDF8',
  list_dir:'#60A5FA',edit_file:'#FB923C',write_file:'#FF7A45',run_command:'#F472B6',
  web_search:'#2DD4BF',fetch_url:'#34D399',remember:'#818CF8',recall:'#A78BFA',spawn_subagent:'#38BDF8',
  load_skill:'#C084FC',ask_question:'#F3C949',swarm:'#22D3EE',run_workflow:'#A855F7',
  write_artifact:'#FF4E8C',manage_task:'#F472B6',schedule_task:'#60A5FA'
};
const TOOL_HUE2={
  update_plan:'#6366F1',read_file:'#F97316',search:'#3B82F6',glob_files:'#818CF8',
  list_dir:'#22D3EE',edit_file:'#EC4899',write_file:'#F43F5E',run_command:'#A855F7',
  web_search:'#0EA5E9',fetch_url:'#22D3EE',remember:'#EC4899',recall:'#38BDF8',spawn_subagent:'#A855F7',
  load_skill:'#8B5CF6',ask_question:'#FB923C',swarm:'#8B5CF6',run_workflow:'#38BDF8',
  write_artifact:'#8B5CF6',manage_task:'#EC4899',schedule_task:'#818CF8'
};
const TOOL_VERB={
  check_syntax:'Verified syntax',
  update_plan:'Updated plan',read_file:'Read',search:'Searched',glob_files:'Found files',
  list_dir:'Listed',edit_file:'Edited',write_file:'Wrote',run_command:'Ran',
  web_search:'Web search',fetch_url:'Fetched',remember:'Saved memory',recall:'Recalled',
  spawn_subagent:'Forked subagent',
  load_skill:'Loaded skill',ask_question:'Asked user',swarm:'Swarm',
  run_workflow:'Ran workflow',write_artifact:'Published artifact',
  manage_task:'Managed task',schedule_task:'Scheduled task'
};
function thinkingBlock(){
  const d=document.createElement('div');
  d.className='think-block live';
  d.dataset.started=String(performance.now());
  d.innerHTML=`<div class="think-head"><span class="think-ico"><svg viewBox="0 0 24 24"><circle class="tk-ring" cx="12" cy="12" r="8.5" stroke-dasharray="14 8" stroke-opacity=".8"/><circle class="tk-core" cx="12" cy="12" r="3" fill="currentColor" stroke="none"/></svg></span><span class="think-lbl">Thinking…</span><span class="think-dur"></span><span class="think-chev"><svg class="icon" style="width:13px;height:13px" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></span></div><div class="think-body"></div>`;
  d.querySelector('.think-head').addEventListener('click',()=>d.classList.toggle('collapsed'));
  return d;
}
function toolCard(name,args,status,output,ok,durStr){
  const d=document.createElement('div');d.className='step '+(status==='running'?'run':(ok?'ok':'bad'));
  const target=name==='update_plan'?'Implementation Plan':(args?(args.CommandLine||args.command||args.TargetFile||args.AbsolutePath||args.Path||args.path||args.pattern||args.query||args.url||args.key||args.task||args.name||args.role||''):'');
  const ico=TOOL_ICO[name]||TOOL_ICO.read_file;
  const argStr=args?JSON.stringify(args):'';
  const c1=TOOL_HUE[name]||'#60A5FA',c2=TOOL_HUE2[name]||'#A855F7';
  let diffHtml='';
  if(name==='edit_file'||name==='write_file'||name==='write_to_file'){
    let added=0,removed=0;
    if(args){
      if(typeof args.Replacement==='string'||typeof args.Target==='string'){
        added=(args.Replacement||'').split('\n').length;
        removed=args.Target?(args.Target||'').split('\n').length:0;
      }else if(Array.isArray(args.Edits)){
        for(const ed of args.Edits){
          added+=(String(ed.Replacement||'')).split('\n').length;
          removed+=ed.Target?(String(ed.Target||'')).split('\n').length:0;
        }
      }else if(typeof args.Content==='string'||typeof args.content==='string'){
        added=String(args.Content||args.content||'').split('\n').length;
      }
    }
    if(added||removed){
      diffHtml=`<span class="agy-diff-pill" title="Open diff in Review panel"><span class="agy-diff-add">+${added}</span><span class="agy-diff-del">-${removed}</span></span>`;
    }
  }
  d.innerHTML=`<div class="step-head"><span class="step-ico is-anim" style="--ico-c:${c1};--ico-c2:${c2}">${ico}</span><span class="step-txt"><span class="step-verb"></span><span class="step-target"></span>${diffHtml}</span><span class="step-dur"></span><span class="step-chev"><svg class="icon" style="width:14px;height:14px" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></span></div><div class="step-details"><div class="step-details-inner"><div class="args"></div><pre></pre></div></div>`;
  d.querySelector('.step-verb').textContent=TOOL_VERB[name]||name;
  d.querySelector('.step-target').textContent=target;
  if(durStr)d.querySelector('.step-dur').textContent=durStr;
  d.querySelector('.args').textContent=argStr;
  d.querySelector('pre').textContent=output||'(no output)';
  if(!output&&!argStr)d.querySelector('.step-details').style.display='none';
  const diffPill=d.querySelector('.agy-diff-pill');
  if(diffPill){
    diffPill.addEventListener('click',e=>{
      e.stopPropagation();
      const art=$('#art');if(art)art.classList.add('on');
      const revTab=$('#artTabs button[data-t="review"]');
      if(revTab)revTab.click();
    });
  }
  d.querySelector('.step-head').addEventListener('click',()=>d.classList.toggle('open'));
  return d;
}
function approvalCard(id,name,args,onResolve){
  const d=document.createElement('div');d.className='approval';d.dataset.callId=id;const sum=args.path||args.command||JSON.stringify(args);
  d.innerHTML='<div class="ah"><svg class="icon" viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg><span>Approve <b class="an"></b>?</span></div><div class="asum"></div><div class="abtns"><button class="yes">Approve</button><button class="no">Reject</button></div>';
  d.querySelector('.an').textContent=name;d.querySelector('.asum').textContent=sum;
  const resolve=ok=>{d.classList.add('resolved');d.querySelector('.abtns').innerHTML='<span class="muted" style="font-size:12px">'+(ok?'Approved':'Rejected')+'</span>';onResolve(ok);};
  d.querySelector('.yes').onclick=()=>resolve(true);d.querySelector('.no').onclick=()=>resolve(false);return d;
}
function autoResolvePendingApprovals(){
  const cards=[...document.querySelectorAll('.approval:not(.resolved)')];
  for(const card of cards){
    const id=card.dataset.callId||'';
    if(id)API.post('/api/approve',{conversation_id:state.cid,call_id:id,approve:true}).catch(()=>{});
    card.classList.add('resolved');
    const btns=card.querySelector('.abtns');
    if(btns)btns.innerHTML='<span class="muted" style="font-size:12px">Auto-approved by Turbo</span>';
  }
  return cards.length;
}
function questionCard(id,question,options,context,onAnswer,extra){
  const cfg=(extra&&typeof extra==='object')?extra:{};
  const isMulti=!!(cfg.is_multi_select||cfg.multi);
  const d=document.createElement('div');
  d.className='agy-question-card qcard';
  d.dataset.qid=String(id||'');
  d.innerHTML='<div class="agy-q-head qh"><svg class="icon" style="color:var(--warn,#fbbf24)" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 0 1 5 0c0 1.8-2.5 2-2.5 3.5M12 17h.01"/></svg><span class="qt"></span>'+(isMulti?'<span class="agy-badge" style="margin-left:auto">Select multiple</span>':'')+'</div>'+(context?'<div class="qctx" style="font-size:12px;color:#9ca3af;margin-bottom:6px"></div>':'')+'<div class="agy-q-opts qopts"></div><form class="qcustom" style="display:flex;gap:6px;margin-top:8px"><input placeholder="Or type a custom answer…" style="flex:1;min-width:0"/><button type="submit">'+(isMulti?'Submit':'Reply')+'</button></form>';
  d.querySelector('.qt').textContent=question||'Question';
  if(context)d.querySelector('.qctx').textContent=context;
  const optsBox=d.querySelector('.agy-q-opts'),form=d.querySelector('.qcustom'),inp=form.querySelector('input');
  const selected=new Set();
  const finish=ans=>{
    if(d.classList.contains('resolved'))return;
    d.classList.add('resolved');
    const txt=Array.isArray(ans)?ans.join(', '):String(ans||'');
    optsBox.innerHTML='<span class="muted" style="font-size:12px">Answered: </span><span style="font-size:12.5px;color:#f1f2f4">'+esc(txt)+'</span>';
    form.remove();
    if(typeof onAnswer==='function')onAnswer(ans);
  };
  (options||[]).forEach((o,idx)=>{
    const label=typeof o==='string'?o:(o&&o.label?o.label:String(o));
    const b=document.createElement('button');
    b.type='button';
    b.className='agy-q-opt qopt';
    b.setAttribute('aria-pressed','false');
    b.innerHTML=`<span style="font-family:var(--mono);font-size:11px;opacity:.65;min-width:16px">${idx+1}.</span><span style="flex:1">${esc(label)}</span>`;
    b.onclick=()=>{
      if(isMulti){
        if(selected.has(label)){selected.delete(label);b.classList.remove('selected');b.setAttribute('aria-pressed','false');}
        else{selected.add(label);b.classList.add('selected');b.setAttribute('aria-pressed','true');}
      }else{
        b.classList.add('selected');b.setAttribute('aria-pressed','true');
        finish(label);
      }
    };
    optsBox.appendChild(b);
  });
  form.onsubmit=e=>{
    e.preventDefault();
    const v=inp.value.trim();
    if(isMulti){
      const arr=[...selected];
      if(v)arr.push(v);
      if(arr.length)finish(arr);
    }else if(v){
      finish(v);
    }
  };
  return d;
}
function subagentCard(name,task,status,summary,role){
  const d=document.createElement('div');d.className='subagent'+(status==='done'?' done':'');
  d.innerHTML=`<span class="sa-ico${status==='done'?'':' is-anim'}">${TASK_ICONS.fork_branch}</span><div style="flex:1;min-width:0"><div class="sa-top"><b></b>${role?'<span class="sa-role"></span>':''}</div><span class="tk"></span>${status==='done'?'':'<div class="sa-live"></div>'}${summary?'<div class="sum"></div>':''}</div>`;
  d.querySelector('b').textContent=name;
  if(role)d.querySelector('.sa-role').textContent=role;
  d.querySelector('.tk').textContent=task;
  if(summary)d.querySelector('.sum').textContent=summary;
  return d;
}
/* ---- Workbench live checklist: parse update_plan text into steps ---- */
function nwParsePlan(text){
  const steps=[];
  for(const raw of String(text||'').split(/\r?\n/)){
    const line=raw.trim();
    if(!line)continue;
    const m=line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if(!m)continue;
    let body=m[1],status='pending';
    const cm=body.match(/^\[([^\]]*)\]\s*(.*)$/);
    if(cm){
      const mark=cm[1].trim().toLowerCase();
      body=cm[2];
      if(mark==='x'||mark==='✓'||mark==='done')status='done';
      else if(mark==='~'||mark==='>'||mark==='..'||mark.includes('progress'))status='in_progress';
      else if(mark==='!'||mark==='fail'||mark==='failed')status='failed';
      else if(mark==='-'||mark==='skip'||mark==='skipped')status='skipped';
    }else if(/^~~.*~~$/.test(body)){status='done';}
    body=body.replace(/^\*\*(.*)\*\*$/,'$1').replace(/~~/g,'').trim();
    if(body)steps.push({title:body.slice(0,180),status});
  }
  return steps;
}
function nwSyncPlan(text){
  const steps=nwParsePlan(text);
  if(!steps.length)return;
  const ui=window.NixWorkbenchUI;
  if(ui&&ui.setChecklist)ui.setChecklist(steps,'Execution Plan');
}
function nwClearPlan(){
  const ui=window.NixWorkbenchUI;
  if(ui&&ui.clearChecklist)ui.clearChecklist();
}
function ensureWorkedBox(turn,initialLabel='Thinking…'){
  if(!turn)return null;
  let wrap=turn.querySelector('.agy-worked-wrap');
  if(!wrap){
    wrap=document.createElement('div');
    wrap.className='agy-worked-wrap';
    wrap.innerHTML=`<button type="button" class="agy-worked-btn is-live" aria-expanded="false" data-testid="worked-for-collapsible"><span class="agy-worked-lbl"></span>${AGY_SVG.chevRight}</button><div class="agy-worked-body"></div>`;
    wrap.querySelector('.agy-worked-lbl').textContent=initialLabel;
    const btn=wrap.querySelector('.agy-worked-btn');
    btn.addEventListener('click',()=>{
      const open=wrap.classList.toggle('open');
      btn.setAttribute('aria-expanded',String(open));
    });
    const sr=turn.querySelector('h6.sr-only');
    if(sr&&sr.nextSibling)turn.insertBefore(wrap,sr.nextSibling);
    else if(sr)turn.appendChild(wrap);
    else turn.prepend(wrap);
  }
  return wrap;
}
function finalizeWorkedBox(turn,label){
  if(!turn)return;
  const wrap=turn.querySelector('.agy-worked-wrap');
  if(!wrap)return;
  wrap.classList.add('done');
  const btn=wrap.querySelector('.agy-worked-btn');
  if(btn)btn.classList.remove('is-live');
  const lbl=wrap.querySelector('.agy-worked-lbl');
  if(lbl&&label)lbl.textContent=label;
}
function ensureTurnRailAndScrollBtn(){
  if(!$('#agyTurnRail')){
    const rail=document.createElement('nav');
    rail.id='agyTurnRail';
    rail.className='agy-turn-rail';
    rail.setAttribute('aria-label','Conversation turns');
    rail.setAttribute('data-testid','conversation-navigator');
    document.body.appendChild(rail);
  }
  if(!$('#agyScrollBottomBtn')){
    const btn=document.createElement('button');
    btn.id='agyScrollBottomBtn';
    btn.type='button';
    btn.className='agy-scroll-bottom';
    btn.setAttribute('aria-label','Scroll to Bottom');
    btn.title='Scroll to Bottom';
    btn.innerHTML=AGY_SVG.downArrow;
    btn.onclick=()=>{const c=$('.chat');if(c)c.scrollTo({top:c.scrollHeight,behavior:'smooth'});};
    document.body.appendChild(btn);
  }
  const chat=$('.chat');
  if(chat&&!chat.dataset.agyScrollBound){
    chat.dataset.agyScrollBound='1';
    chat.addEventListener('scroll',()=>{
      const dist=chat.scrollHeight-chat.scrollTop-chat.clientHeight;
      const sb=$('#agyScrollBottomBtn');
      if(sb)sb.classList.toggle('on',document.body.dataset.page==='conversation'&&dist>140);
      syncActiveTurnDot();
    },{passive:true});
  }
}
function syncActiveTurnDot(){
  const chat=$('.chat'),rail=$('#agyTurnRail');
  if(!chat||!rail)return;
  const turns=$$('#chatInner .u-row');
  const dots=$$('.agy-turn-dot',rail);
  if(!turns.length||turns.length!==dots.length)return;
  const mid=chat.getBoundingClientRect().top+chat.clientHeight*0.35;
  let activeIdx=0;
  turns.forEach((t,i)=>{if(t.getBoundingClientRect().top<=mid)activeIdx=i;});
  dots.forEach((d,i)=>d.classList.toggle('active',i===activeIdx));
}
function updateTurnRail(){
  ensureTurnRailAndScrollBtn();
  const rail=$('#agyTurnRail');if(!rail)return;
  const isConv=document.body.dataset.page==='conversation';
  const turns=$$('#chatInner .u-row');
  if(!isConv||turns.length<2){rail.classList.remove('on');rail.innerHTML='';return;}
  rail.classList.add('on');
  rail.innerHTML='';
  const total=turns.length;
  turns.forEach((t,i)=>{
    const snippet=(t.querySelector('.agy-user-content')?.textContent||'').trim().slice(0,48);
    const dot=document.createElement('button');
    dot.type='button';
    dot.className='agy-turn-dot';
    const label=`Turn ${i+1} of ${total}`;
    dot.setAttribute('aria-label',label);
    dot.title=snippet?`${label}: ${snippet}`:label;
    dot.onclick=()=>t.scrollIntoView({behavior:'smooth',block:'start'});
    rail.appendChild(dot);
  });
  syncActiveTurnDot();
}
function renderHistory(msgs){
  nwClearPlan();
  const box=$('#chatInner');box.innerHTML='';const tr={};
  for(const m of msgs)if(m.role==='tool')tr[m.tool_call_id]=m.content;
  for(const m of msgs){
    if(m.role==='user')box.appendChild(userRow(m.content||'',null,false,null,m.timestamp||m.created_at));
    else if(m.role==='assistant'){
      const turn=document.createElement('div');
      turn.className='a-turn';
      turn.setAttribute('data-testid','agent-response');
      turn.innerHTML='<h6 class="sr-only">Agent said</h6>';
      const tcs=m.tool_calls||[];
      if(tcs.length){
        const wb=ensureWorkedBox(turn,`Used ${tcs.length} tool${tcs.length>1?'s':''}`);
        const body=wb.querySelector('.agy-worked-body');
        for(const tc of tcs){
          const fn=tc.function.name,args=(()=>{try{return JSON.parse(tc.function.arguments||'{}')}catch{return{}}})();
          if(fn==='update_plan'&&args.plan)nwSyncPlan(args.plan);
          if(fn==='spawn_subagent'||fn==='invoke_subagent')body.appendChild(subagentCard(args.name||args.Role||'Researcher',args.task||args.Task||'','done',(tr[tc.id]||'').slice(0,400),args.role||args.Role));
          else{const out=tr[tc.id];body.appendChild(toolCard(fn,args,'done',out,!/^tool error|^edit_file error|^remember error|^not a|^user rejected|^approval timed|^fetch failed|^web_search failed/.test(out||'')));}
        }
        finalizeWorkedBox(turn,`Worked · ${tcs.length} step${tcs.length>1?'s':''}`);
      }
      if(m.content){
        const a=document.createElement('div');
        a.className='a-msg';
        a.setAttribute('data-markdown-root','');
        a.innerHTML=md(m.content);
        hydrateAgentEmbeds(a);
        turn.appendChild(a);
      }
      turn.dataset.turnDone='1';
      box.appendChild(turn);
      if(window.NixWorkbenchUI&&window.NixWorkbenchUI.enhanceConversationTurn)window.NixWorkbenchUI.enhanceConversationTurn(turn);
    }
  }
  updateTurnRail();
  scrollChat();
}
function scrollChat(){const c=$('.chat');if(c)c.scrollTop=c.scrollHeight;}

/* ================= open / artifacts / memory / fork / compact / pause ================= */
function updateConvButtons(){
  syncSendButtons();
}

/* ================= per-conversation composer drafts ================= */
function draftKey(){return 'nix.draft.'+(state.cid||'home');}
function saveDraft(){
  const c=document.querySelector(bodyComposerSel());const ta=c&&c.querySelector('textarea');
  if(!ta)return;
  try{
    const k=draftKey();
    if(ta.value.trim())localStorage.setItem(k,ta.value);else localStorage.removeItem(k);
  }catch{}
}
function bodyComposerSel(){return document.body.dataset.page==='conversation'?'[data-composer="conv"]':'[data-composer="home"]';}
function restoreDraft(){
  const c=document.querySelector(bodyComposerSel());const ta=c&&c.querySelector('textarea');
  if(!ta)return;
  let v='';try{v=localStorage.getItem(draftKey())||'';}catch{}
  ta.value=v;ta.style.height='auto';ta.style.height=Math.min(ta.scrollHeight,300)+'px';
  updateComposerDetect(c,ta.value);syncSendButtons();
}
function clearDraft(){try{localStorage.removeItem(draftKey());}catch{}}

async function openConv(id,{keepAction=false}={}){
  saveDraft();
  state.cid=id;const d=await API.get('/api/conversations/'+id);
  if(d.error){toast(d.error);return;}
  state.artifacts=d.artifacts||[];
  state.swarm=d.swarm||[];
  const title=d.conversation.title||'Conversation';
  if(window.NixTabs)window.NixTabs.open(id,title);
  const _ct=$('#convTitle');if(_ct)_ct.textContent=title;
  if(d.conversation.model)state.model=d.conversation.model;
  if(d.conversation.preset)state.preset=d.conversation.preset;
  state.taskMeta=classifyCommand(title);
  refreshChips();renderHistory(d.messages||[]);show('conversation');loadConversations();renderArt();
  $('#agentConvLabel').textContent=title;
  updateConvButtons();
  if(!keepAction&&!state.streaming)setAgentAction('idle');
}
window.NixOpenConv=function(id){return openConv(id);};
window.NixNewConv=function(){saveDraft();state.cid=null;show('home');};

async function forkCurrent(){
  if(!state.cid){toast('Start or open a conversation first.');return;}
  if(state.streaming){toast('Stop or finish the active run before forking.');return;}
  setAgentAction('forking',{energy:.9,label:'Forking Branch'});
  try{
    const res=await API.post('/api/conversations/'+state.cid+'/fork',{});
    if(res.error){toast(res.error);setAgentAction('idle');return;}
    toast('Forked branch: '+(res.title||'Branch'));
    await openConv(res.id,{keepAction:true});
    setAgentAction('forking',{energy:.75,label:'Branch Ready',tempMs:1100});
  }catch(e){toast('Fork failed: '+e);setAgentAction('idle');}
}

async function compactCurrent(){
  if(!state.cid){toast('Start or open a conversation first.');return;}
  if(state.streaming){toast('Stop or finish the active run before compacting.');return;}
  setAgentAction('compacting',{energy:.95,label:'Compacting Context'});
  showWave(true);
  const timerEl=$('#waveTimer');if(timerEl)timerEl.textContent='…';
  try{
    const res=await API.post('/api/conversations/'+state.cid+'/compact',{model:state.model});
    if(res.error){toast(res.error);showWave(false);setAgentAction('idle');return;}
    await openConv(state.cid,{keepAction:true});
    toast(res.unchanged?'Conversation is already compact.':`Compacted ${res.before} → ${res.after} messages`);
    setTimeout(()=>{showWave(false);setAgentAction('idle');},850);
  }catch(e){toast('Compact failed: '+e);showWave(false);setAgentAction('idle');}
}

let prePauseAction='thinking';
async function togglePause(){
  if(!state.cid||!state.streaming)return;
  const next=!state.paused;
  if(next)prePauseAction=(state.action==='pausing'?'thinking':state.action);
  state.paused=next;window.nixState.paused=next;
  updateConvButtons();
  setAgentAction(next?'pausing':prePauseAction);
  try{
    const res=await API.post('/api/pause',{conversation_id:state.cid,paused:next});
    if(res&&typeof res.paused==='boolean'){
      state.paused=res.paused;window.nixState.paused=res.paused;
      updateConvButtons();
    }
  }catch(e){toast('Pause failed: '+e);}
}

async function loadMemories(){
  try{const d=await API.get('/api/memories');state.memories=d.memories||[];}catch{}
}

window._nixSideQHistory=window._nixSideQHistory||[];
function _renderSideQuestionPane(body){
  const items=window._nixSideQHistory;
  const msgsHtml=items.length?items.map(m=>`<div class="sq-msg ${m.role==='user'?'sq-user':'sq-ai'}"><div class="sq-role">${m.role==='user'?'You':'Nix'}</div><div class="sq-txt a-msg">${m.role==='user'?esc(m.text):md(m.text)}</div></div>`).join(''):'<div class="empty" style="padding:18px 8px">Ask a quick side question without interrupting the main conversation.</div>';
  body.innerHTML=`<div class="sq-pane" style="display:flex;flex-direction:column;height:100%;gap:10px">`+
    `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px"><div class="lbl" style="margin:0">Side Question</div><div style="display:flex;gap:6px"><button type="button" id="sqToMainBtn" style="font-size:11px;padding:3px 8px;border-radius:7px;background:rgb(255 255 255/.06);border:1px solid var(--card-border);color:var(--fg2);cursor:pointer">To Main Chat</button><button type="button" id="sqClearBtn" style="font-size:11px;padding:3px 8px;border-radius:7px;background:rgb(255 255 255/.06);border:1px solid var(--card-border);color:var(--fg2);cursor:pointer">Clear</button></div></div>`+
    `<div id="sqFeed" style="flex:1;overflow:auto;display:flex;flex-direction:column;gap:8px;padding-right:2px">${msgsHtml}</div>`+
    `<form id="sqForm" style="display:flex;gap:6px;align-items:flex-end;padding-top:6px;border-top:1px solid var(--card-border)"><textarea id="sqInput" rows="2" placeholder="Ask a side question…" style="flex:1;resize:none;background:rgb(255 255 255/.05);border:1px solid var(--card-border);border-radius:10px;color:var(--fg);padding:8px 10px;font:inherit;font-size:12.5px"></textarea><button type="submit" id="sqSendBtn" style="height:34px;padding:0 12px;border-radius:9px;background:var(--primary,#2F71E3);color:#fff;border:none;font-weight:600;font-size:12px;cursor:pointer">Ask</button></form>`+
    `</div>`;
  const feed=$('#sqFeed');if(feed)feed.scrollTop=feed.scrollHeight;
  const clr=$('#sqClearBtn');if(clr)clr.onclick=()=>{window._nixSideQHistory=[];_renderSideQuestionPane(body);};
  const toMain=$('#sqToMainBtn');if(toMain)toMain.onclick=()=>{
    const last=[...window._nixSideQHistory].reverse().find(x=>x.role==='assistant'||x.role==='user');
    const ta=document.querySelector(bodyComposerSel()+' textarea');
    if(ta&&last){ta.value=(ta.value?ta.value+'\n\n':'')+last.text;ta.focus();syncSendButtons();toast('Copied to main composer');}
    else if(ta){ta.focus();}
  };
  const form=$('#sqForm'),inp=$('#sqInput'),btn=$('#sqSendBtn');
  if(inp)inp.addEventListener('keydown',ev=>{if(ev.key==='Enter'&&!ev.shiftKey){ev.preventDefault();form?.requestSubmit();}});
  if(form)form.onsubmit=async ev=>{
    ev.preventDefault();
    const q=(inp?.value||'').trim();if(!q)return;
    inp.value='';if(btn){btn.disabled=true;btn.textContent='…';}
    window._nixSideQHistory.push({role:'user',text:q});
    window._nixSideQHistory.push({role:'assistant',text:'Thinking…'});
    _renderSideQuestionPane(body);
    const idx=window._nixSideQHistory.length-1;
    try{
      const res=await fetch('/api/chat',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({conversation_id:null,message:q,model:state.model,engine:state.engine,preset:'review',effort:'Medium',ephemeral:true,side_question:true})
      });
      const ctype=(res.headers.get('content-type')||'').toLowerCase();
      let reply='';
      if(ctype.includes('event-stream')&&res.body){
        const reader=res.body.getReader();const dec=new TextDecoder();let buf='';
        while(true){
          const {done,value}=await reader.read();if(done)break;
          buf+=dec.decode(value,{stream:true});let cut;
          while((cut=buf.indexOf('\n\n'))>=0){
            const chunk=buf.slice(0,cut);buf=buf.slice(cut+2);
            const lines=chunk.split('\n');let evName='message',dataStr='';
            for(const l of lines){if(l.startsWith('event:'))evName=l.slice(6).trim();else if(l.startsWith('data:'))dataStr+=l.slice(5).trim();}
            if(!dataStr)continue;
            try{
              const d=JSON.parse(dataStr);
              if((evName==='delta'||evName==='token'||evName==='text')&&(d.text||d.delta||d.content)){
                reply+=(d.text||d.delta||d.content);
                window._nixSideQHistory[idx].text=reply;
                const lastTxt=$('#sqFeed .sq-msg:last-child .sq-txt');if(lastTxt)lastTxt.innerHTML=md(reply);
              }else if(evName==='done'&&d.text&&!reply){reply=d.text;}
            }catch{}
          }
        }
      }else{
        const d=await res.json().catch(()=>({}));
        reply=d.reply||d.response||d.text||d.error||'No response.';
      }
      window._nixSideQHistory[idx].text=reply||'Done.';
    }catch(err){
      window._nixSideQHistory[idx].text='Error: '+(err&&err.message?err.message:String(err));
    }finally{
      if(btn){btn.disabled=false;btn.textContent='Ask';}
      _renderSideQuestionPane(body);
    }
  };
}
async function _renderPluginsPane(body){
  if(typeof window.mountPluginsHub==='function'){
    return window.mountPluginsHub(body);
  }
  body.innerHTML='<div class="lbl">Plugins &amp; Integrations</div><div class="empty">Loading plugins…</div>';
}

async function renderArt(){
  const t=$('#artTabs button.on[data-t]')?.dataset.t||(dockActive&&!DOCK_TOOLS[dockActive]?dockActive:'overview');
  const body=$('#artBody');if(!body)return;
  const arts=Array.isArray(state.artifacts)?state.artifacts:[];
  try{
    if(t==='overview'){
      if(swarmScene){try{swarmScene.dispose();}catch{}swarmScene=null;}
      const artFiles=[...new Set(arts.filter(a=>a.kind==='file').map(a=>a.path))];
      const docs=arts.filter(a=>a.kind!=='file');
      const row=(ic,txt,attr,sub='',chev=false)=>`<div class="ov-row" ${attr}><svg class="icon" viewBox="0 0 24 24">${ic}</svg><span class="fp2">${esc(txt)}</span>${sub?`<span class="ov-sub">${esc(sub)}</span>`:''}${chev?'<span class="ov-chev">›</span>':''}</div>`;
      const sec=(name,n)=>`<div class="ov-sec"><b>${name}</b>${n!=null?`<span class="n">${n}</span>`:''}</div>`;
      const ICO={
        rev:'<path d="M5 4h10l4 4v12H5z"/><path d="M9 13h6M9 17h4"/>',
        file:'<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5"/>',
        term:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
        ext:'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18"/>',
        plug:'<path d="M12 2v4M8 4v4M16 4v4M5 8h14v5a7 7 0 0 1-14 0zM12 20v2"/>',
        goal:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/>',
        chevR:'<path d="M9 6l6 6-6 6"/>'
      };
      let ov=`<div class="ov-search-wrap"><div class="ov-search-bar"><svg class="icon" viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.3-4.3"/></svg><input id="ovQuickSearch" type="text" placeholder="Search or enter a URL" autocomplete="off"/></div><button type="button" class="icon-btn" id="ovMoreBtn" title="Refresh &amp; More"><svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="5" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="19" r="1.4" fill="currentColor"/></svg></button></div>`+
             row(ICO.rev,'Review','data-t="review"')+
             row(ICO.file,'Open File','data-t="files"')+
             row(ICO.term,'Terminal','data-dock="terminal"')+
             row(ICO.ext,'Browser','data-dock="browser"')+
             row('<circle cx="12" cy="5" r="2.5"/><circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><path d="M10.8 7.2L7.2 14.8M13.2 7.2l3.6 7.6M8.5 17h7"/>','Open Swarm','data-dock="swarm"','',true)+
             row('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>','Side Question','data-t="sideq"')+
             row(ICO.plug,'Plugins','data-t="plugins"','',true);
      const cidPath=state.cid?encodeURIComponent(state.cid):'';
      const [convSubR,convArtR,subR,regR,bgR,bgLegacyR,schedR,goalsR,artR,cpR,modR]=await Promise.allSettled([
        cidPath?API.get(`/api/conversations/${cidPath}/subagents`):Promise.resolve({}),
        cidPath?API.get(`/api/conversations/${cidPath}/artifacts`):Promise.resolve({}),
        API.get('/api/subagents'),
        API.get('/api/agents/registry'),
        API.get('/api/tasks/background'),
        API.get('/api/bg_tasks'),
        API.get('/api/tasks'),
        API.get('/api/goals'),
        API.get('/api/artifacts'),
        API.get('/api/adk/checkpoints'),
        API.get('/api/files/modified')
      ]);
      const val=r=>(r.status==='fulfilled'&&r.value)?r.value:{};
      const convSubData=val(convSubR),convArtData=val(convArtR);
      const subData=val(subR),regData=val(regR),bgData=val(bgR),bgLegData=val(bgLegacyR),schedData=val(schedR),goalsData=val(goalsR),artData=val(artR),cpData=val(cpR),modData=val(modR);
      const convSubs=convSubData.subagents||convSubData.runs||[];
      const baseSubs=(subData.subagents||subData.runs||[]).length?(subData.subagents||subData.runs):(regData.runs||[]);
      const subList=[...convSubs,...baseSubs.filter(b=>!convSubs.some(c=>(c.id&&c.id===b.id)||(c.name&&c.name===b.name)))];
      const bgList=(bgData.tasks||[]).length?(bgData.tasks||[]):(bgLegData.tasks||[]);
      const sched=schedData.tasks||[];
      const goals=goalsData.goals||[];
      const convArts=convArtData.artifacts||[];
      const apiArts=[...convArts,...(artData.artifacts||[]).filter(a=>!convArts.some(c=>c.path&&c.path===a.path))];
      const adkCps=cpData.checkpoints||[];
      const modFilesRaw=modData.files||modData.modified||[];
      const modMap=new Map();
      for(const f of artFiles)if(f)modMap.set(f,{path:f,status:'edited'});
      for(const mf of modFilesRaw){
        const p=typeof mf==='string'?mf:(mf.path||mf.file||'');
        if(p)modMap.set(p,{path:p,status:mf.status||'M'});
      }
      const modFiles=[...modMap.values()];
      const allDocs=[...docs,...apiArts.filter(a=>!docs.some(d=>d.id===a.id&&d.path===a.path))];

      const subCount=Math.max(window.nixState.subagents||0,subList.length);
      ov+=sec('Subagents',subCount);
      for(const sr of subList.slice(0,4)){
        ov+=row('<circle cx="12" cy="12" r="8"/><path d="M9 12l2 2 4-4"/>',sr.role||sr.name||sr.type_name||'Subagent','data-dock="swarm"',sr.status||'',false);
      }
      ov+=sec('Background Tasks',bgList.length+sched.length);
      for(const bt of bgList.slice(0,4))ov+=row(ICO.chevR,(bt.label||bt.title||bt.command||bt.id),'data-dock="terminal"',bt.status||'',false);
      for(const st of sched.slice(0,3))ov+=row(ICO.chevR,(st.title||st.id),'data-dock="automation"',st.enabled?'scheduled':'paused',false);
      ov+=sec('Goals',goals.length);
      for(const g of goals.slice(0,4)){
        const gTitle=g.title||g.goal||g.name||g.id||'Goal';
        ov+=row(ICO.goal,String(gTitle).slice(0,44),g.id?'data-goal-id="'+esc(g.id)+'"':'data-t="plan"',g.status||'');
      }
      ov+=sec('Artifacts',allDocs.length+adkCps.length);
      for(const cp of adkCps.slice(0,4))ov+=row(ICO.file,(cp.goal||cp.task_id).slice(0,36),'data-adk-cp="'+esc(cp.task_id)+'"',`${(cp.artifacts||[]).length} art`);
      for(const a of allDocs.slice(-6).reverse()){
        const aName=String(a.title||a.path||a.kind||'Artifact').split(/[\\/]/).pop();
        ov+=row(ICO.file,aName,a.path?'data-open="'+esc(a.path)+'"':'data-t="plan"',a.kind||'');
      }
      ov+=sec('Modified Files',modFiles.length);
      for(const mf of modFiles.slice(-8).reverse()){
        const parts=String(mf.path).split(/[\\/]/);
        const base=parts.pop()||mf.path;
        const dir=parts.join('/');
        ov+=row(ICO.file,base,'data-open="'+esc(mf.path)+'"',(mf.status?mf.status+' · ':'')+dir);
      }
      const showSwarm=(state.swarm&&state.swarm.length>0)||(window.nixState.subagents||0)>0;
      body.innerHTML='<div id="ovList">'+ov+'</div>'+
        (showSwarm?'<div class="lbl" style="margin-top:14px">Active Swarm</div><div class="agent-status" id="agentStatus"></div><div class="swarm-feed" id="swarmFeed"></div>':'<div id="agentStatus" style="display:none"></div>');
      updateAgentStatus();if(showSwarm)renderSwarmFeed();
      $$('#ovList [data-t]').forEach(r=>r.onclick=()=>activateDock(r.dataset.t));
      $$('#ovList [data-dock]').forEach(r=>r.onclick=()=>openDock(r.dataset.dock));
      $$('#ovList [data-open]').forEach(r=>r.onclick=()=>openFile(r.dataset.open));
      $$('#ovList [data-goal-id]').forEach(r=>r.onclick=()=>{
        const g=goals.find(x=>String(x.id)===r.dataset.goalId);
        if(g&&Array.isArray(g.steps)&&window.NixWorkbenchUI){
          show('conversation');
          window.NixWorkbenchUI.setChecklist(g.steps,g.title||g.goal||'Goal');
        }else activateDock('plan');
      });
      $$('#ovList [data-adk-cp]').forEach(r=>r.onclick=async ()=>{
        try{
          const d=await API.get('/api/adk/checkpoints/'+encodeURIComponent(r.dataset.adkCp));
          const cp=d.checkpoint;
          if(cp&&window.NixWorkbenchUI&&Array.isArray(cp.steps)){
            show('conversation');
            window.NixWorkbenchUI.setChecklist(cp.steps,'Checkpoint: '+(cp.goal||cp.task_id).slice(0,48));
            toast('Restored ADK checkpoint ('+(cp.artifacts||[]).length+' artifacts)');
          }
        }catch(err){toast('Checkpoint error: '+err.message);}
      });
      const omb=$('#ovMoreBtn');if(omb)omb.onclick=()=>renderArt();
      const oqs=$('#ovQuickSearch');
      if(oqs){
        oqs.oninput=()=>{
          const q=oqs.value.trim().toLowerCase();
          const list=$('#ovList');if(!list)return;
          const children=[...list.children];
          let curSec=null,secVisible=0;
          const flushSec=()=>{if(curSec)curSec.style.display=(!q||secVisible>0)?'':'none';};
          for(const el of children){
            if(el.classList.contains('ov-sec')){
              flushSec();curSec=el;secVisible=0;
            }else if(el.classList.contains('ov-row')){
              const match=!q||el.textContent.toLowerCase().includes(q)||(el.dataset.open||'').toLowerCase().includes(q);
              el.style.display=match?'':'none';
              if(curSec&&match)secVisible++;
            }
          }
          flushSec();
        };
        oqs.onkeydown=(ev)=>{
          if(ev.key==='Enter'){
            const v=oqs.value.trim();if(!v)return;
            if(/^https?:\/\//i.test(v)||/\.[a-z]{2,}(\/|$)/i.test(v)){
              openDock('browser');
              const brC=$('#dockPanes [data-pane="browser"] .browser-page')||$('#nixBrowserRoot');
              if(brC&&brC._agyBrowserCtrl&&brC._agyBrowserCtrl.navigate){brC._agyBrowserCtrl.navigate(v);}
              else{const bu=$('#brUrl');if(bu){bu.value=v;browserGo(v);}}
            }
            else{
              const firstVis=$('#ovList .ov-row:not([style*="display: none"])');
              if(firstVis)firstVis.click();
              else activateDock('files');
            }
          }
        };
      }
    }else if(t==='sideq'){
      _renderSideQuestionPane(body);
    }else if(t==='plugins'){
      await _renderPluginsPane(body);
    }else if(t==='plan'){
      const p=arts.filter(a=>a.kind==='plan');
      const docs=arts.filter(a=>a.kind==='walkthrough'||a.kind==='report'||a.kind==='widget');
      let h='<div class="lbl">Implementation Plan & Artifacts</div>';
      if(p.length)h+='<div class="a-msg">'+md(p[p.length-1].content)+'</div>';
      for(const a of docs){
        h+=`<h4>${esc(a.path||a.kind)} <span class="mem-tag">${esc(a.kind)}</span></h4>`;
        if(a.kind==='widget'){
          h+=`<iframe class="art-widget" sandbox="allow-scripts" srcdoc="${esc(a.content).replace(/"/g,'&quot;')}"></iframe>`;
        }else{
          h+='<div class="a-msg">'+md(a.content)+'</div>';
        }
      }
      if(!p.length&&!docs.length)h+='<div class="empty">No plan or walkthrough artifacts yet.</div>';
      body.innerHTML=h;
    }else if(t==='files'){
      let modFiles=[];
      try{const d=await API.get('/api/files/modified');modFiles=d.files||d.modified||[];}catch{}
      const f=arts.filter(a=>a.kind==='file');
      const map=new Map();
      for(const x of f)if(x.path)map.set(x.path,{path:x.path,status:'edited'});
      for(const mf of modFiles){const p=typeof mf==='string'?mf:(mf.path||mf.file||'');if(p)map.set(p,{path:p,status:mf.status||'M'});}
      const list=[...map.values()];
      body.innerHTML='<div class="lbl">Files changed ('+list.length+')</div>'+(list.length?'':'<div class="empty">No files changed yet.</div>');
      for(const x of list){
        const r=document.createElement('div');r.className='file-row';
        r.innerHTML=`${fileIconSvg(x.path)}<span class="fp"></span>${x.status?`<span class="mem-tag" style="margin-left:auto">${esc(x.status)}</span>`:''}`;
        r.querySelector('.fp').textContent=x.path;r.onclick=()=>openFile(x.path);body.appendChild(r);
      }
    }else if(t==='review'){
      let modFiles=[];
      try{const d=await API.get('/api/files/modified');modFiles=d.files||d.modified||[];}catch{}
      const f=arts.filter(a=>a.kind==='file');
      const latest={};for(const x of f)if(x.path)latest[x.path]=x;
      const toFetchDiff=[];
      for(const mf of modFiles){
        const p=typeof mf==='string'?mf:(mf.path||mf.file||'');
        if(p&&!latest[p]){
          latest[p]={path:p,content:mf.content||mf.diff||'',meta:{old:mf.old||''},diff:mf.diff||'',status:mf.status_label||mf.status||''};
          if(!mf.diff&&toFetchDiff.length<5)toFetchDiff.push(p);
        }
      }
      if(toFetchDiff.length){
        await Promise.allSettled(toFetchDiff.map(async p=>{
          try{
            const dr=await API.get('/api/files/modified?path='+encodeURIComponent(p)+'&diff=1');
            if(dr&&dr.diff)latest[p].diff=dr.diff;
          }catch{}
        }));
      }
      const paths=Object.keys(latest);
      body.innerHTML='<div class="lbl">Review changes ('+paths.length+')</div>'+(paths.length?'':'<div class="empty">No diffs yet.</div>');
      for(const path of paths){
        const x=latest[path];
        const meta=typeof x.meta==='string'?safeJsonParse(x.meta,{}):(x.meta||{});
        const h=document.createElement('h4');h.style.cssText='font-family:var(--mono);font-size:12px;display:flex;align-items:center;justify-content:space-between;gap:8px';
        h.innerHTML=`<span>${esc(path)}</span><button type="button" style="font-size:11px;padding:2px 7px;border-radius:6px;background:rgb(255 255 255/.06);border:1px solid var(--card-border);color:var(--fg2);cursor:pointer">Open</button>`;
        h.querySelector('button').onclick=()=>openFile(path);
        body.appendChild(h);
        if(x.diff){
          const d=document.createElement('div');d.className='diff';
          x.diff.split('\n').slice(0,400).forEach(ln=>{
            const row=document.createElement('div');
            row.className=ln.startsWith('+')?'add':(ln.startsWith('-')?'del':'ctx');
            row.textContent=ln;d.appendChild(row);
          });
          body.appendChild(d);
        }else{
          body.appendChild(diffBlock(meta.old||'',x.content||''));
        }
      }
    }else if(t==='memory'){
      await loadMemories();
      body.innerHTML='<div class="lbl">Persistent Memories</div>'+(state.memories.length?'':'<div class="empty">No cross-session memories saved yet.</div>');
      for(const m of state.memories){
        const card=document.createElement('div');card.className='mem-card';
        card.innerHTML=`<div class="mem-head"><b></b>${m.tags?'<span class="mem-tag"></span>':''}<button class="mem-del" title="Forget memory"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div><div class="mem-body"></div>`;
        card.querySelector('b').textContent=m.key;
        if(m.tags)card.querySelector('.mem-tag').textContent=m.tags;
        card.querySelector('.mem-body').textContent=m.content;
        card.querySelector('.mem-del').onclick=async()=>{await API.del('/api/memories/'+m.id);renderArt();updateAgentStatus();};
        body.appendChild(card);
      }
    }
  }catch(e){
    body.innerHTML=`<div class="empty">Could not render panel: ${esc(e.message||'unknown error')}</div>`;
  }
}
function diffBlock(o,n){const a=o.split('\n'),b=n.split('\n');const d=document.createElement('div');d.className='diff';let rows;
  if(a.length*b.length<=90000)rows=lcsDiff(a,b);else rows=b.map(s=>({t:'+',s}));
  for(const r of rows.slice(0,600)){const div=document.createElement('div');div.className=r.t==='+'?'add':r.t==='-'?'del':'ctx';div.textContent=(r.t==='+'?'+ ':r.t==='-'?'- ':'  ')+r.s;d.appendChild(div);}return d;}
function lcsDiff(a,b){const n=a.length,m=b.length;const dp=Array.from({length:n+1},()=>new Int32Array(m+1));
  for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)dp[i][j]=a[i]===b[j]?dp[i+1][j+1]+1:Math.max(dp[i+1][j],dp[i][j+1]);
  const out=[];let i=0,j=0;while(i<n&&j<m){if(a[i]===b[j]){out.push({t:' ',s:a[i]});i++;j++;}else if(dp[i+1][j]>=dp[i][j+1]){out.push({t:'-',s:a[i]});i++;}else{out.push({t:'+',s:b[j]});j++;}}
  while(i<n)out.push({t:'-',s:a[i++]});while(j<m)out.push({t:'+',s:b[j++]});return out;}
function renderSwarmFeed(){
  const el=$('#swarmFeed');if(!el)return;
  if(!state.swarm.length){el.innerHTML='<div class="empty" style="padding:10px 0">No swarm messages yet. Try /swarm to collaborate.</div>';return;}
  el.innerHTML='';
  for(const m of state.swarm.slice(-20)){
    const c=document.createElement('div');c.className='swarm-msg';
    c.innerHTML=`<div class="sm-h"><b></b><span class="sm-role"></span><span class="muted" style="margin-left:auto;font-size:10.5px">${esc(m.status||'')}</span></div><div class="sm-body"></div>`;
    c.querySelector('b').textContent=m.sender||'worker';
    c.querySelector('.sm-role').textContent=m.role||'worker';
    c.querySelector('.sm-body').textContent=m.message||'';
    el.appendChild(c);
  }
}
function updateAgentStatus(){
  const el=$('#agentStatus');if(!el)return;const w=window.nixState,mt=state.metrics;
  el.innerHTML=`<div class="row"><span class="dot${w.working?' live':''}"></span>${w.working?(w.paused?'Agent paused':'Agent '+w.action):'Agent idle'}</div>
    <div class="row"><span class="dot${w.subagents?' live':''}"></span>${w.subagents} subagent(s) active</div>
    <div class="row muted">Task: ${esc(state.taskMeta?.label||w.intent)} · Model: ${esc(shortModel(state.model))}</div>
    <div class="metrics-grid">
      <div class="m-card"><b>${mt.turns||0}</b><span>Turns</span></div>
      <div class="m-card"><b>${mt.tools||0}</b><span>Tools Run</span></div>
      <div class="m-card"><b>${mt.subagents||0}</b><span>Subagents</span></div>
      <div class="m-card"><b>${state.memories.length}</b><span>Memories</span></div>
    </div>`;
}

/* ================= streaming chat ================= */
let activeTurn=null;
function newTurn(){
  const t=document.createElement('div');
  t.className='a-turn';
  t.setAttribute('data-testid','agent-response');
  t.innerHTML='<h6 class="sr-only">Agent said</h6>';
  $('#chatInner').appendChild(t);
  activeTurn=t;
  return t;
}
function turnMsg(){
  let a=activeTurn.querySelector('.a-msg.live');
  if(!a){
    a=document.createElement('div');
    a.className='a-msg live';
    a.setAttribute('data-markdown-root','');
    activeTurn.appendChild(a);
  }
  return a;
}
async function send_(text){
  text=(text||'').trim();if(!text)return;
  const low=text.toLowerCase();
  if(low==='/fork'){return forkCurrent();}
  if(low==='/compact'){return compactCurrent();}
  if(low==='/pause'){if(state.streaming)return togglePause();toast('Pause is available while the agent is running.');return;}
  if(low==='/clear'){if(!state.streaming){state.cid=null;clearDraft();show('home');}return;}
  if(state.streaming)return;

  const attached=[...state.contextFiles];
  state.contextFiles=[];renderContextChips();

  const cmdMeta=classifyCommand(text);
  state.taskMeta=cmdMeta;state.intent=cmdMeta.mode;
  state.metrics={turns:0,tools:0,subagents:0,elapsed:0};
  window.nixState.intent=cmdMeta.mode;window.nixState.taskType=cmdMeta.task_type;

  if(!state.cid){show('conversation');$('#chatInner').innerHTML='';const _ct=$('#convTitle');if(_ct)_ct.textContent=text.slice(0,60);}
  else if(!$('#page-conversation').classList.contains('on'))show('conversation');

  const uEl=userRow(text,cmdMeta,true,attached,Date.now());
  $('#chatInner').appendChild(uEl);
  newTurn();updateTurnRail();scrollChat();

  state.streaming=true;state.paused=false;state.userStopped=false;state.streamingCid=state.cid;
  state.abortCtrl=new AbortController();
  window.nixState.working=true;window.nixState.paused=false;
  updateConvButtons();syncSendButtons();
  showWave(true);startRunTimer();
  ambientScene&&ambientScene.triggerPulse(1.0);
  setAgentAction('thinking',{energy:.95,sub:cmdMeta.label});

  let acc='',thinkEl=null;const toolEls={},toolStart={};
  function closeThink(){
    if(!thinkEl)return;
    thinkEl.classList.remove('live');
    const lbl=thinkEl.querySelector('.think-lbl');
    const st=parseFloat(thinkEl.dataset.started||'0');
    const secs=st?Math.max(0.1,(performance.now()-st)/1000):0;
    if(lbl)lbl.textContent=secs?('Thought for '+(secs>=10?Math.round(secs):secs.toFixed(1))+'s'):'Thought';
    const dur=thinkEl.querySelector('.think-dur');
    if(dur)dur.textContent='';
    thinkEl=null;
  }
  function closeMsg(){
    const live=activeTurn&&activeTurn.querySelector('.a-msg.live');
    if(live)live.classList.remove('live');
    acc='';
  }
  let finished=false;
  async function pump(res){
    const reader=res.body.getReader();const dec=new TextDecoder();let buf='';
    while(true){
      const {done,value}=await reader.read();if(done)break;
      buf+=dec.decode(value,{stream:true});let idx;
      while((idx=buf.indexOf('\n\n'))>=0){const chunk=buf.slice(0,idx);buf=buf.slice(idx+2);handle(chunk);}
    }
  }
  let stoppedRendered=false;
  let lastSendErr='';
  const _gemMode='';
  const _perm=state.permMode||(state.preset==='turbo'?'turbo':'review');
  const chatPayload={conversation_id:state.cid,message:text,model:state.model,engine:state.engine,preset:state.preset,effort:globalNormalizedEffort(),profile:state.profile,context_files:attached,gemini_mode:_gemMode,auto_approve:(_perm==='turbo'||_perm==='auto'),perm_mode:_perm};
  try{
    let attempt=0;
    while(!finished&&!state.userStopped&&attempt<3){
      attempt++;
      if(attempt>1){
        toast('Retrying chat connection ('+attempt+'/3)…');
        // Wait briefly for backend readiness if it just restarted after an update
        for(let w=0;w<6;w++){
          await new Promise(r=>setTimeout(r,600));
          if(state.userStopped)break;
          try{const h=await fetch('/api/health',{cache:'no-store'});if(h.ok)break;}catch{}
        }
        if(state.userStopped)break;
      }
      let res=null;
      try{
        res=await fetch('/api/chat',{
          method:'POST',headers:{'Content-Type':'application/json'},
          signal:state.abortCtrl?state.abortCtrl.signal:undefined,
          body:JSON.stringify({...chatPayload,conversation_id:state.cid})
        });
      }catch(netErr){
        lastSendErr=String(netErr);
        if(state.userStopped)break;
        continue;
      }
      if(!res.ok){
        const errTxt=await res.text().catch(()=>('HTTP '+res.status));
        lastSendErr=errTxt||('HTTP '+res.status);
        if(res.status>=500&&attempt<3)continue;
        break;
      }
      const ctype=(res.headers.get('content-type')||'').toLowerCase();
      if(!ctype.includes('event-stream')||!res.body){
        const errTxt=await res.text().catch(()=>'Unexpected server response');
        lastSendErr=errTxt||'Unexpected server response';
        if(attempt<3)continue;
        break;
      }
      state.lastSeq=0;
      try{await pump(res);}catch(e){lastSendErr=String(e);if(state.userStopped)break;}
      // Network blip or early EOF: the agent keeps running server-side.
      // Reattach ONLY when the user did NOT click Stop and we have a conversation id.
      let tries=0;
      while(!finished&&!state.userStopped&&state.cid&&tries<4){
        tries++;
        if(tries===1)toast('Connection dropped — reattaching to the live run…');
        await new Promise(r=>setTimeout(r,700*tries));
        if(state.userStopped)break;
        try{
          const r2=await fetch('/api/conversations/'+state.cid+'/events?after='+(state.lastSeq||0),{
            signal:state.abortCtrl?state.abortCtrl.signal:undefined
          });
          const ct=r2.headers.get('content-type')||'';
          if(!r2.ok||!ct.includes('event-stream'))break;
          await pump(r2);
        }catch(e){if(state.userStopped)break;}
      }
      if(finished||state.userStopped)break;
    }
    if(state.userStopped&&!stoppedRendered){
      stoppedRendered=true;
      closeThink();closeMsg();
      const w=document.createElement('div');w.className='worked';
      w.innerHTML='<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg><span>Stopped</span>';
      activeTurn&&activeTurn.appendChild(w);
    }else if(!finished&&!state.userStopped){
      appendError(lastSendErr?('Chat did not respond ('+lastSendErr.slice(0,140)+'). Click Retry to try again.'):'Chat did not respond after retries. Click Retry to try again.',text);
    }
  }catch(e){
    if(state.userStopped){
      if(!stoppedRendered){
        stoppedRendered=true;
        closeThink();closeMsg();
        const w=document.createElement('div');w.className='worked';
        w.innerHTML='<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg><span>Stopped</span>';
        activeTurn&&activeTurn.appendChild(w);
      }
    }else{appendError(String(e),text);}
  }

  function handle(chunk){
    let ev='message',data='';
    for(const ln of chunk.split('\n')){if(ln.startsWith('event:'))ev=ln.slice(6).trim();else if(ln.startsWith('data:'))data+=ln.slice(5).trim();}
    let d={};try{d=JSON.parse(data||'{}');}catch{}
    if(typeof d._seq==='number')state.lastSeq=Math.max(state.lastSeq||0,d._seq);
    if(ev==='done'||ev==='stopped'||ev==='error')finished=true;
    if(ev==='start'){
      state.cid=d.conversation_id;state.streamingCid=d.conversation_id;tagConversation(state.cid);
      updateConvButtons();loadConversations();
    }else if(ev==='intent'){
      const m={mode:d.mode||cmdMeta.mode,task_type:d.task_type||cmdMeta.task_type,icon:d.icon||cmdMeta.icon,label:d.label||cmdMeta.label};
      state.taskMeta=m;state.intent=m.mode;
      window.nixState.intent=m.mode;window.nixState.taskType=m.task_type;
      const badgeEl=uEl.querySelector('.cmd-badge');
      if(badgeEl&&badgeEl.dataset.icon!==m.icon){
        badgeEl.dataset.icon=m.icon;
        badgeEl.style.setProperty('--ico-c',iconHue(m.icon));
        badgeEl.querySelector('.cbi').innerHTML=taskSvg(m.icon);
        badgeEl.querySelector('.cbl').textContent=m.label;
      }
      setAgentAction(state.action,{sub:m.label});
    }else if(ev==='phase'){
      if(!state.paused)setAgentAction(d.phase==='done'?'idle':d.phase);
    }else if(ev==='paused'){
      if(d.paused&&state.action!=='pausing')prePauseAction=state.action;
      state.paused=!!d.paused;window.nixState.paused=state.paused;
      updateConvButtons();
      setAgentAction(state.paused?'pausing':prePauseAction);
    }else if(ev==='metrics'){
      state.metrics=d;updateAgentStatus();
    }else if(ev==='model_fallback'){
      toast('Model unavailable — switching to '+shortModel(d.model));
      setAgentAction('researching',{label:'Switching model',sub:shortModel(d.model),tempMs:1600});
    }else if(ev==='delta'){
      closeThink();
      acc+=d.text;
      const msgEl=turnMsg();
      msgEl.innerHTML=md(acc);
      hydrateAgentEmbeds(msgEl);
      if(voiceState.liveOpen){voiceState.liveAcc=acc;_setLiveUI('speaking','Live Agent · Responding…','Streaming response…');_flushLiveSpeech(false);}
      if(!state.paused&&state.action!=='responding')setAgentAction('responding',{energy:1});
      scrollChat();
    }else if(ev==='focus'){
      const focusText=String(d.focus||'').trim();
      if(focusText&&activeTurn){
        const wb=ensureWorkedBox(activeTurn,focusText);
        const lbl=wb?.querySelector('.agy-worked-lbl');
        if(lbl)lbl.textContent=focusText;
      }
      if(focusText)setAgentAction(state.action||'thinking',{sub:focusText});
    }else if(ev==='steps'){
      const steps=Array.isArray(d.steps)?d.steps:[];
      const ui=window.NixWorkbenchUI;
      if(ui&&ui.setChecklist&&steps.length){
        const norm=steps.map(s=>({
          text:s.title||s.text||String(s),
          status:s.status==='done'?'done':(s.status==='in_progress'?'active':'pending')
        }));
        ui.setChecklist(norm,d.title||'Steps');
      }
    }else if(ev==='thinking'){
      closeMsg();
      if(voiceState.liveOpen)_setLiveUI('thinking','Live Agent · Thinking…','Reasoning…');
      if(!state.paused&&state.action!=='thinking')setAgentAction('thinking',{energy:.9});
      const wb=ensureWorkedBox(activeTurn,'Thinking…');
      const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
      if(!thinkEl){thinkEl=thinkingBlock();wBody.appendChild(thinkEl);}
      const tb=thinkEl.querySelector('.think-body');if(tb)tb.textContent+=d.text;
      scrollChat();
    }else if(ev==='tool'){
      closeThink();closeMsg();
      toolStart[d.id]=performance.now();
      if(d.name==='update_plan'&&d.args&&d.args.plan)nwSyncPlan(d.args.plan);
      const wb=ensureWorkedBox(activeTurn,(TOOL_VERB[d.name]||d.name)+'…');
      const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
      const el=toolCard(d.name,d.args,'running');el.dataset.name=d.name;el.dataset.args=JSON.stringify(d.args||{});
      wBody.appendChild(el);toolEls[d.id]=el;
      const toolAct={update_plan:'planning',read_file:'researching',search:'researching',glob_files:'researching',list_dir:'researching',web_search:'researching',fetch_url:'researching',recall:'researching',remember:'compacting',edit_file:'building',write_file:'building',run_command:'running',spawn_subagent:'forking'}[d.name]||'running';
      if(voiceState.liveOpen){_setLiveUI('thinking','Live Agent · '+(TOOL_VERB[d.name]||d.name),'Running '+d.name+'…');}
      if(!state.paused)setAgentAction(toolAct,{energy:1});
      scrollChat();
    }else if(ev==='engine'){
      if(d.engine){
        state.activeEngine=d.engine;
        ambientScene&&ambientScene.setAIContext({engine:d.engine,model:d.model||state.model});
        setAgentAction(state.action,{sub:(d.engine==='nix_cli'?'Nix CLI':'Nix Native')+(d.model?' · '+shortModel(d.model):'')});
      }
    }else if(ev==='mode'){
      toast(`${d.command}: ${d.label}`);
    }else if(ev==='swarm'||ev==='swarm_message'){
      state.swarm.push(d);
      if(activeTurn){
        const wb=ensureWorkedBox(activeTurn,'Swarm activity…');
        const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
        const r=document.createElement('div');r.className='agy-tool-row agy-tool-swarm';
        r.innerHTML=`<span class="agy-tool-ico">◈</span><span class="agy-tool-verb">${esc(d.agent||d.action||'Swarm')}</span><span class="agy-tool-target">${esc(d.text||d.summary||d.title||'')}</span>`;
        wBody.appendChild(r);
      }
      if($('#art')?.classList.contains('on'))renderSwarmFeed();
      window.dispatchEvent(new CustomEvent('nix:swarm-sse',{detail:d}));
      scrollChat();
    }else if(ev==='browser'){
      if(activeTurn){
        const wb=ensureWorkedBox(activeTurn,'Browser action…');
        const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
        const r=document.createElement('div');r.className='agy-tool-row agy-tool-browser';
        r.innerHTML=`<span class="agy-tool-ico">🌐</span><span class="agy-tool-verb">${esc(d.action||d.kind||'Browser')}</span><span class="agy-tool-target">${esc(d.url||d.title||d.detail||'')}</span>`;
        wBody.appendChild(r);
      }
      window.dispatchEvent(new CustomEvent('nix:browser-sse',{detail:d}));
      scrollChat();
    }else if(ev==='question'){
      closeThink();
      setAgentAction('pausing',{label:'Awaiting Answer'});
      const qObj=(Array.isArray(d.questions)&&d.questions[0])?d.questions[0]:d;
      const el=questionCard(d.id||d.qid,qObj.question||d.question,qObj.options||d.options,d.context,ans=>{
        setAgentAction('thinking');
        API.post('/api/answer',{conversation_id:state.cid,call_id:d.id||d.qid,qid:d.id||d.qid,answer:ans});
      },{is_multi_select:!!(qObj.is_multi_select||d.is_multi_select)});
      activeTurn.appendChild(el);scrollChat();
    }else if(ev==='auto_approved'){
      const w=document.createElement('div');w.className='worked';
      w.innerHTML='<svg viewBox="0 0 24 24"><path d="M5 13l4 4L19 7"/></svg><span>Auto-approved '+
        esc(d.name||'action')+(d.summary?' · '+esc(String(d.summary).slice(0,60)):'')+'</span>';
      activeTurn&&activeTurn.appendChild(w);scrollChat();
    }else if(ev==='auto_decided'){
      const w=document.createElement('div');w.className='worked';
      w.innerHTML='<svg viewBox="0 0 24 24">'+(d.allowed
        ?'<path d="M5 13l4 4L19 7"/>'
        :'<path d="M6 6l12 12M18 6L6 18"/>')+'</svg><span>Auto-'+
        (d.allowed?'allowed ':'rejected ')+esc(d.name||'action')+
        (d.reason?' · '+esc(d.reason):'')+'</span>';
      activeTurn&&activeTurn.appendChild(w);scrollChat();
    }else if(ev==='approval'){
      closeThink();
      setAgentAction('pausing',{label:'Awaiting Approval'});
      const el=approvalCard(d.id,d.name,d.args,ok=>{
        setAgentAction(ok?'running':'thinking');
        API.post('/api/approve',{conversation_id:state.cid,call_id:d.id,approve:ok});
      });
      activeTurn.appendChild(el);scrollChat();
    }else if(ev==='tool_result'){
      const el=toolEls[d.id];
      const dur=toolStart[d.id]?((performance.now()-toolStart[d.id])/1000).toFixed(1)+'s':'';
      if(el){
        const nm=el.dataset.name||'read_file';
        const ar=(()=>{try{return JSON.parse(el.dataset.args||'{}')}catch{return{}}})();
        const wasOpen=el.classList.contains('open');
        const f=toolCard(nm,ar,'done',d.output,d.ok,dur);if(wasOpen)f.classList.add('open');
        el.replaceWith(f);toolEls[d.id]=f;
      }
      scrollChat();
    }else if(ev==='subagent'){
      closeThink();closeMsg();
      const saName=d.name||d.role||d.type||'Subagent';
      const saTask=d.task||d.type||'';
      const wb=ensureWorkedBox(activeTurn,'Running '+saName+'…');
      const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
      if(d.status==='running'){
        window.nixState.subagents++;
        const el=subagentCard(saName,saTask,'running',null,d.role);el.dataset.sid=d.id;wBody.appendChild(el);
        setAgentAction('forking',{energy:1});
      }else{
        window.nixState.subagents=Math.max(0,window.nixState.subagents-1);
        const el=activeTurn.querySelector('[data-sid="'+d.id+'"]');
        if(el)el.replaceWith(subagentCard(saName,saTask,'done',d.summary,d.role));
      }
      updateAgentStatus();scrollChat();
    }else if(ev==='subagent_tool'){
      const el=activeTurn.querySelector('[data-sid="'+d.id+'"] .sa-live');
      if(el)el.textContent=(TOOL_VERB[d.name]||d.name)+(d.target?' · '+d.target:'');
    }else if(ev==='artifact'){
      if(state.cid){
        Promise.allSettled([
          API.get('/api/conversations/'+encodeURIComponent(state.cid)+'/artifacts'),
          API.get('/api/conversations/'+encodeURIComponent(state.cid))
        ]).then(([aR,cR])=>{
          const a1=aR.status==='fulfilled'&&Array.isArray(aR.value?.artifacts)?aR.value.artifacts:[];
          const a2=cR.status==='fulfilled'&&Array.isArray(cR.value?.artifacts)?cR.value.artifacts:[];
          state.artifacts=[...a1,...a2.filter(x=>!a1.some(y=>y.path&&y.path===x.path))];
          if($('#art')?.classList.contains('on'))renderArt();
        }).catch(()=>{});
      }
      if(d.path&&activeTurn){
        const wb=ensureWorkedBox(activeTurn,'Created artifact');
        const wBody=wb?wb.querySelector('.agy-worked-body'):activeTurn;
        const r=document.createElement('div');r.className='agy-tool-row agy-tool-edit';
        r.innerHTML=`<span class="agy-tool-ico">✦</span><span class="agy-tool-verb">Artifact</span><a class="agy-file-pill" href="javascript:void(0)" data-open-file="${esc(d.path)}">${AGY_FILE_PILL_SVG}<span>${esc(d.title||String(d.path).split(/[\\/]/).pop())}</span></a>`;
        wBody.appendChild(r);
      }
    }else if(ev==='memory'){
      loadMemories().then(()=>{if($('#art')?.classList.contains('on'))renderArt();updateAgentStatus();});
    }else if(ev==='error'){
      closeThink();appendError(d.message);
      if(voiceState.liveOpen){_appendLiveMsg('meta','Error: '+(d.message||'unknown'));_setLiveUI('','Live Agent · Error','Tap Speak to retry');}
    }else if(ev==='stopped'){
      stoppedRendered=true;
      closeThink();closeMsg();
      ensureWorkedBox(activeTurn,'Stopped');
      finalizeWorkedBox(activeTurn,'Stopped');
      if(activeTurn)activeTurn.dataset.turnDone='1';
      if(voiceState.liveOpen){_setLiveUI('','Live Agent · Stopped','Tap Speak when ready');}
    }else if(ev==='done'){
      closeThink();closeMsg();
      state.metrics={turns:d.turns||state.metrics.turns,tools:d.tools||state.metrics.tools,subagents:d.subagents||state.metrics.subagents,elapsed:d.elapsed||0};
      const secs=Math.max(1,Math.round(Number(d.elapsed||0)));
      const workedLbl=`Worked for ${secs}s`;
      if(activeTurn){
        if(activeTurn.querySelector('.agy-worked-wrap')||d.tools){
          ensureWorkedBox(activeTurn,workedLbl);
          finalizeWorkedBox(activeTurn,workedLbl);
        }
        activeTurn.dataset.turnDone='1';
        if(window.NixWorkbenchUI&&window.NixWorkbenchUI.enhanceConversationTurn){
          window.NixWorkbenchUI.enhanceConversationTurn(activeTurn);
        }
      }
      updateTurnRail();
      if(voiceState.liveOpen){
        _flushLiveSpeech(true);
        if(!voiceState.ttsOn||!window.speechSynthesis||!window.speechSynthesis.speaking){
          if(voiceState.handsFree){_setLiveUI('','Live Agent · Listening next…','Listening…');setTimeout(()=>{if(voiceState.liveOpen&&!state.streaming&&!voiceState.listening&&!voiceState.transcribing)startListening('live');},350);}
          else{_setLiveUI('','Live Agent · Ready','Tap Speak when ready');}
        }
      }
    }
  }
  function appendError(m,retryText=''){
    const e=document.createElement('div');e.className='a-msg';e.style.color='var(--err)';
    e.style.display='flex';e.style.alignItems='center';e.style.gap='8px';e.style.flexWrap='wrap';
    e.innerHTML='<svg class="icon" viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg><span></span>';
    e.querySelector('span').textContent=m;
    const msgToRetry=retryText||text;
    if(msgToRetry){
      const rb=document.createElement('button');
      rb.type='button';rb.textContent='Retry';
      rb.style.cssText='background:rgba(56,189,248,.16);color:#7dd3fc;border:1px solid rgba(56,189,248,.35);border-radius:8px;padding:4px 10px;font-size:12px;font-weight:600;cursor:pointer';
      rb.onclick=()=>{if(!state.streaming)send_(msgToRetry);};
      e.appendChild(rb);
    }
    activeTurn&&activeTurn.appendChild(e);
  }

  closeThink();closeMsg();
  state.streaming=false;state.paused=false;state.userStopped=false;state.abortCtrl=null;state.streamingCid=null;
  window.nixNative&&window.nixNative.turnDone&&window.nixNative.turnDone();
  window.nixState.working=false;window.nixState.paused=false;window.nixState.subagents=0;
  stopRunTimer();updateConvButtons();syncSendButtons();
  showWave(false);setAgentAction('idle',{energy:.08});
  activeTurn=null;loadConversations();loadWorkspaceFiles();scrollChat();
  if(state.queuedMessage){
    const nextMsg=state.queuedMessage;
    const nextFiles=state.queuedFiles||[];
    state.queuedMessage=null;state.queuedFiles=[];
    if(nextFiles.length){state.contextFiles=nextFiles;renderContextChips();}
    send_(nextMsg);
  }
}
function setSendDisabled(b){syncSendButtons();}

/* ================= models / settings ================= */
function syncSettings(){
  const sm=$('#setModel');if(sm)sm.value=state.model;
  const seng=$('#setEngine');if(seng)seng.value=state.engine;
  const sp=$('#setPreset');if(sp)sp.value=state.preset;
  const se=$('#setEffort');
  if(se){
    const supported=modelEffortsFor(state.model);
    se.innerHTML=supported.map(e=>`<option value="${e}">${e}</option>`).join('');
    se.value=supported.length>1?globalNormalizedEffort():supported[0];
    se.disabled=supported.length<2;
    const desc=se.parentElement&&se.parentElement.querySelector('.t span');
    if(desc)desc.textContent=supported.length>1
      ?'Levels supported by the selected model'
      :'This model uses a single default reasoning level';
  }
  const spr=$('#setProfile');if(spr)spr.value=state.profile;
}
async function loadModels(){
  const d=await API.get('/api/models');state.models=d.models||[];
  const agDefault=d.default_model||d.default||'';
  const firstAg=(state.models.find(m=>_baseModelInfo(m).group==='antigravity')||{}).id||'';
  if(!state.model||!state.models.some(m=>m.id===state.model)){
    state.model=(agDefault&&state.models.some(m=>m.id===agDefault))?agDefault:(firstAg||state.models[0]?.id||'');
  }
  const mObj=state.models.find(m=>m.id===state.model);
  if(mObj&&mObj.engine)state.activeEngine=mObj.engine;
  const sm=$('#setModel');
  if(sm){sm.innerHTML='';for(const m of state.models){const o=document.createElement('option');o.value=m.id;o.textContent=m.name;sm.appendChild(o);}}
  refreshChips();syncSettings();
  if(typeof syncGeminiWorkspaceUI==="function")syncGeminiWorkspaceUI();
  ambientScene&&ambientScene.setAIContext({model:state.model,agent:state.profile,engine:state.activeEngine});
}
const _setMod=$('#setModel');if(_setMod)_setMod.addEventListener('change',e=>{
  state.model=e.target.value;localStorage.setItem('nix.model',state.model);
  const mObj=state.models.find(m=>m.id===state.model);
  if(mObj&&mObj.engine)state.activeEngine=mObj.engine;
  refreshChips();updateAgentStatus();
  if(typeof syncGeminiWorkspaceUI==="function")syncGeminiWorkspaceUI();
  ambientScene&&ambientScene.setAIContext({model:state.model,engine:state.activeEngine});
});
const _setEng=$('#setEngine');if(_setEng)_setEng.addEventListener('change',e=>{
  state.engine=e.target.value;localStorage.setItem('nix.engine',state.engine);
  updateAgentStatus();
  ambientScene&&ambientScene.setAIContext({engine:state.engine==='auto'?(state.activeEngine||'nix_cli'):state.engine});
  toast('Agent engine: '+e.target.options[e.target.selectedIndex].text);
});
const _setPre=$('#setPreset');if(_setPre)_setPre.addEventListener('change',e=>{state.preset=e.target.value;state.permMode=state.preset==='turbo'?'turbo':'review';localStorage.setItem('nix.preset',state.preset);localStorage.setItem('nix.permMode',state.permMode);syncPermissionsToBackend(state.permMode,state.preset);refreshChips();});
const _setEff=$('#setEffort');if(_setEff)_setEff.addEventListener('change',e=>{state.effort=e.target.value;localStorage.setItem('nix.effort',state.effort);refreshChips();});
const _setPro=$('#setProfile');if(_setPro)_setPro.addEventListener('change',e=>{selectProfile(e.target.value);});
const _spSize=$('#setSwarmSize');if(_spSize){_spSize.value=localStorage.getItem('nix.swarmSize')||'3';_spSize.addEventListener('change',e=>localStorage.setItem('nix.swarmSize',e.target.value));}
const _miniBtn=$('#miniToggle');if(_miniBtn){const miniOn=localStorage.getItem('nix.miniBg')!=='off';_miniBtn.textContent=miniOn?'Turn off':'Turn on';_miniBtn.onclick=()=>{const on=localStorage.getItem('nix.miniBg')==='off';localStorage.setItem('nix.miniBg',on?'off':'on');_miniBtn.textContent=on?'Turn off':'Turn on';const c=$('#miniAmbient');if(c)c.style.display=on?'':'none';};}
function _getSeasonalEnabled(){
  if(window.NixHolidayFrost&&typeof window.NixHolidayFrost.isEnabled==='function'){
    return !!window.NixHolidayFrost.isEnabled();
  }
  return localStorage.getItem('jetski.seasonalTouches.enabled')!=='false'&&localStorage.getItem('nix.seasonalTouches.enabled')!=='false';
}
function _applySeasonalBtnState(on){
  const btn=$('#seasonalTouchesToggle');
  if(!btn)return;
  btn.classList.toggle('off',!on);
  btn.classList.toggle('on',!!on);
  btn.setAttribute('aria-checked',on?'true':'false');
}
function _bindSeasonalToggle(btn){
  if(!btn||btn.dataset.seasonalBound==='1')return;
  btn.dataset.seasonalBound='1';
  _applySeasonalBtnState(_getSeasonalEnabled());
  btn.addEventListener('click',()=>{
    const next=!_getSeasonalEnabled();
    if(window.NixHolidayFrost&&typeof window.NixHolidayFrost.setEnabled==='function'){
      window.NixHolidayFrost.setEnabled(next);
    }else{
      localStorage.setItem('jetski.seasonalTouches.enabled',next?'true':'false');
      localStorage.setItem('nix.seasonalTouches.enabled',next?'true':'false');
      document.documentElement.dataset.seasonalTouches=next?'on':'off';
    }
    _applySeasonalBtnState(next);
    API.post('/api/settings',{seasonal_touches:next}).catch(()=>{});
  });
}
window.bindSeasonalTouchesToggle=_bindSeasonalToggle;
_bindSeasonalToggle($('#seasonalTouchesToggle'));
window.addEventListener('nix:seasonal-touches-changed',e=>{
  const on=typeof e?.detail?.enabled==='boolean'?e.detail.enabled:_getSeasonalEnabled();
  _applySeasonalBtnState(on);
});
API.get('/api/settings').then(s=>{
  if(s&&typeof s.seasonal_touches==='boolean'){
    const on=!!s.seasonal_touches;
    if(window.NixHolidayFrost&&typeof window.NixHolidayFrost.setEnabled==='function'){
      window.NixHolidayFrost.setEnabled(on);
    }else{
      localStorage.setItem('jetski.seasonalTouches.enabled',on?'true':'false');
      localStorage.setItem('nix.seasonalTouches.enabled',on?'true':'false');
      document.documentElement.dataset.seasonalTouches=on?'on':'off';
    }
    _applySeasonalBtnState(on);
  }else{
    _applySeasonalBtnState(_getSeasonalEnabled());
  }
}).catch(()=>{_applySeasonalBtnState(_getSeasonalEnabled());});

/* ================= tasks ================= */
async function loadTasks(){
  const box=$('#taskList');if(!box)return;
  try{
    const d=await API.get('/api/tasks');box.innerHTML='';
    if(!(d.tasks||[]).length){box.innerHTML='<div class="rail-empty">No scheduled tasks.</div>';return;}
    for(const t of d.tasks){
      const el=document.createElement('div');el.className='task';const next=t.next_run?new Date(t.next_run*1000).toLocaleString():'—';
      const meta=classifyCommand((t.title||'')+' '+(t.prompt||''));
      const c1=iconHue(meta.icon),c2=TOOL_HUE2[meta.icon]||'#8B5CF6';
      el.innerHTML=`<span class="task-ico is-anim" style="--ico-c:${c1};--ico-c2:${c2}">${taskSvg(meta.icon)}</span><div class="t"><b></b><span></span></div><button class="run">Run now</button><span class="kebab" title="Delete"><svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg></span><button class="toggle`+(t.enabled?'':' off')+`"><i></i></button>`;
      el.querySelector('b').textContent=t.title;el.querySelector('.t span').textContent=t.schedule+' · next '+next+(t.last_status?' · '+t.last_status:'');
      el.querySelector('.run').onclick=async()=>{await API.post('/api/tasks/'+t.id+'/run');el.querySelector('.run').textContent='Running…';setTimeout(loadTasks,1500);};
      el.querySelector('.kebab').onclick=async()=>{await API.del('/api/tasks/'+t.id);loadTasks();};
      el.querySelector('.toggle').onclick=async e=>{const on=e.currentTarget.classList.contains('off');await API.patch('/api/tasks/'+t.id,{enabled:on?1:0});loadTasks();};
      box.appendChild(el);
    }
  }catch(e){box.innerHTML=`<div class="rail-empty">Failed to load tasks: ${esc(e.message||'error')}</div>`;}
}
$('#newTaskBtn').onclick=()=>$('#taskForm').classList.toggle('on');
$('#tfSave').onclick=async()=>{
  const title=$('#tfTitle').value.trim(),prompt=$('#tfPrompt').value.trim();
  if(!title||!prompt){toast('Add a title and a prompt.');return;}
  await API.post('/api/tasks',{title,prompt,schedule:$('#tfSchedule').value,preset:$('#tfPreset').value,enabled:1});
  $('#tfTitle').value='';$('#tfPrompt').value='';$('#taskForm').classList.remove('on');loadTasks();
};

/* ================= settings ================= */
async function loadSettings(){
  syncSettings();
  const h=await API.get('/api/health');
  const wsEl=$('#setWorkspace');if(wsEl)wsEl.textContent=h.workspace||'—';
  const eng=h.nix_engine||{};
  const cli=h.nix_cli||{};
  const cliOk=(eng.status==='ok'&&eng.authenticated)||(cli.status==='ok'&&cli.authenticated);
  const authEl=$('#setNixAuth');
  if(authEl){
    authEl.textContent=cliOk?(cli.authenticated?cli.detail:(eng.detail||('Signed in · '+(eng.email||eng.credential_store||'nix-agent')+' · '+(eng.models_count||0)+' models'))):(cli.detail||eng.detail||'Not signed in');
  }
  const loginBtn=$('#nixLoginBtn');
  if(loginBtn)loginBtn.textContent=cliOk?'Switch / Re-auth':'Sign in with Google';
  const sd=$('#statusDot');if(sd)sd.classList.toggle('down',!cliOk);
}
function nixOpenExternal(url){
  const u=String(url||'').trim();
  if(!u)return false;
  try{
    if(window.NixAndroid){
      if(typeof window.NixAndroid.openExternalChrome==='function'){window.NixAndroid.openExternalChrome(u);return true;}
      if(typeof window.NixAndroid.openExternal==='function'){window.NixAndroid.openExternal(u);return true;}
    }
  }catch(e){}
  try{
    const w=window.open(u,'_blank');
    if(w){try{w.opener=null;}catch(e){}return true;}
  }catch(e){}
  try{
    const a=document.createElement('a');
    a.href=u;a.target='_blank';a.rel='noopener noreferrer';a.style.display='none';
    document.body.appendChild(a);a.click();a.remove();
    return true;
  }catch(e){}
  return false;
}
window.nixOpenExternal=nixOpenExternal;
document.addEventListener('click',e=>{
  const a=e.target&&e.target.closest?e.target.closest('a[href]'):null;
  if(!a)return;
  const href=a.getAttribute('href')||'';
  if(a.target==='_blank'&&/^https?:\/\//i.test(href)&&window.NixAndroid){
    e.preventDefault();
    nixOpenExternal(a.href||href);
  }
},true);
const _mhBtn=$('#modelHealthBtn');if(_mhBtn)_mhBtn.onclick=async()=>{
  const el=$('#setModelHealth'),btn=$('#modelHealthBtn');if(!el||!btn)return;btn.disabled=true;el.textContent='Checking '+shortModel(state.model)+'…';
  try{
    const r=await API.post('/api/models/validate',{model:state.model});
    if(r.ok){el.textContent='✓ '+shortModel(state.model)+' responds normally.';}
    else if(r.suggested){state.model=r.suggested;localStorage.setItem('nix.model',state.model);refreshChips();syncSettings();el.textContent='⚠ Switched to '+shortModel(r.suggested)+' — '+(r.error||'model unavailable');}
    else{el.textContent='✕ '+(r.error||'Model check failed');}
  }catch(e){el.textContent='✕ Check error: '+e.message;}
  btn.disabled=false;
};
const _nrBtn=$('#nixRefreshBtn');if(_nrBtn)_nrBtn.onclick=async()=>{
  const btn=$('#nixRefreshBtn');btn.disabled=true;btn.textContent='Refreshing…';
  try{
    const r=await API.post('/api/models/refresh',{});
    await loadModels();await loadSettings();
    toast('Loaded '+(r.models||[]).length+' available models.');
  }catch(e){toast('Refresh failed: '+e.message);}
  finally{btn.disabled=false;btn.textContent='Refresh models';}
};
const _nlBtn=$('#nixLoginBtn');if(_nlBtn)_nlBtn.onclick=async()=>{
  const btn=$('#nixLoginBtn');btn.disabled=true;btn.textContent='Signing in…';
  toast('Opening Nix Agent account sign-in…');
  try{
    const r=await API.post('/api/auth/login',{force:true});
    await loadModels();await loadSettings();
    if(r.ok)toast('Signed in · '+(r.models||[]).length+' models added.');
    else toast('Sign-in incomplete: '+(r.detail||'check terminal/browser'));
  }catch(e){toast('Sign-in failed: '+e.message);}
  finally{btn.disabled=false;loadSettings();}
};

/* ================= Gemini Subscription Dual-Mode Workspace (Minimalist Research + Agentic Tasks) ================= */
state.geminiTab=localStorage.getItem('nix.geminiTab')||'research';
let _gemTaskPoll=null,_gemStorageLoaded=false,_gemExpandedTask=null,_gemPreviewImg=null;

function isGeminiModel(mid){
  const s=String(mid||'').trim().toLowerCase();
  return s.startsWith('gemini-')||s.startsWith('gemini-direct/');
}

function _resolveGeminiTargetDir(){
  const sel=$('#gemStorageSelect'),cust=$('#gemStorageCustom');
  const base=(sel&&sel.value||'').trim();
  const extra=(cust&&cust.value||'').trim();
  if(!extra)return base;
  if(extra.startsWith('/')||extra.startsWith('~'))return extra;
  return base?(base.replace(/\/+$/,'')+'/'+extra.replace(/^\/+/,'')):extra;
}

async function refreshGeminiAccount(){
  const dot=$('#gemAcctDot'),txt=$('#gemAcctText');
  if(!txt)return;
  try{
    const a=await API.get('/api/gemini/account');
    const ok=!!a.authenticated;
    if(dot)dot.classList.toggle('ok',ok);
    txt.textContent=ok?(a.email?a.email.split('@')[0]:'Google Connected'):'Sign in';
  }catch{
    if(dot)dot.classList.remove('ok');
    txt.textContent='Sign in';
  }
}

async function loadGeminiStorageRoots(){
  const sel=$('#gemStorageSelect');if(!sel)return;
  try{
    const si=await API.get('/api/storage/info');
    const roots=si.authorized_roots||[];
    const prev=sel.value||localStorage.getItem('nix.gemStorageRoot')||'';
    sel.innerHTML='';
    for(const r of roots){
      const o=document.createElement('option');
      o.value=r.path;
      const free=r.free_gb!=null?` (${r.free_gb}G)`:'';
      o.textContent=r.path+free;
      sel.appendChild(o);
    }
    if(prev&&roots.some(r=>r.path===prev))sel.value=prev;
    else if(si.workspace)sel.value=si.workspace;
    _gemStorageLoaded=true;
  }catch{}
}

function setGeminiTab(tab){
  const t=(tab==='tasks')?'tasks':'research';
  state.geminiTab=t;
  localStorage.setItem('nix.geminiTab',t);
  document.body.dataset.geminiTab=t;
  $$('[data-gem-tab]').forEach(b=>{
    const on=b.dataset.gemTab===t;
    b.classList.toggle('on',on);
    b.setAttribute('aria-selected',String(on));
  });
  syncGeminiComposerCopy();
  if(t==='tasks'&&isGeminiModel(state.model)){
    if(!_gemStorageLoaded)loadGeminiStorageRoots();
    loadGeminiTasks();
  }else if(_gemTaskPoll){
    clearInterval(_gemTaskPoll);_gemTaskPoll=null;
  }
}

function syncGeminiComposerCopy(){
  const heroSub=document.querySelector('#page-home .hero-sub');
  if(heroSub)heroSub.textContent='';
  const ph='Ask anything, @ to mention, / for actions';
  $$('.composer textarea').forEach(ta=>{ta.placeholder=ph;});
}

function syncGeminiWorkspaceUI(){
  const gemOn=isGeminiModel(state.model);
  if(gemOn){
    document.body.dataset.geminiWorkspace='1';
    document.body.dataset.geminiTab=state.geminiTab||'research';
    refreshGeminiAccount();
    setGeminiTab(state.geminiTab||'research');
  }else{
    delete document.body.dataset.geminiWorkspace;
    delete document.body.dataset.geminiTab;
    if(_gemTaskPoll){clearInterval(_gemTaskPoll);_gemTaskPoll=null;}
    syncGeminiComposerCopy();
  }
}

function handoffResearchToTask(userPrompt,researchReply){
  setGeminiTab('tasks');
  const compTa=document.querySelector(bodyComposerSel()+' textarea')||document.querySelector('.composer textarea');
  const fullGoal=`Build and apply this researched solution internally on storage:\n\n## Request\n${String(userPrompt||'')}\n\n## Gemini Research Findings\n${String(researchReply||'').slice(0,5000)}`;
  if(compTa){
    compTa.value=fullGoal;
    compTa.style.height='auto';compTa.style.height=Math.min(compTa.scrollHeight,220)+'px';
    syncSendButtons();
    compTa.focus();
  }
  toast('Loaded into Tasks composer — press Enter to grip from Gemini & build on storage!');
}

async function submitGeminiTask({title='',goal='',workspace_dir='',effort=''}={}){
  const g=(goal||'').trim();
  if(!g){toast('Type a task in the bottom composer first.');return;}
  const t=(title||g.split('\n')[0].slice(0,72)).trim();
  const wdir=(workspace_dir||_resolveGeminiTargetDir()).trim();
  const eff=effort||state.effort||'Extra High';
  try{
    const r=await API.post('/api/gemini/tasks',{
      title:t,goal:g,workspace_dir:wdir,model:state.model,effort:eff,conversation_id:state.cid||''
    });
    if(!r.ok){toast('Task failed to start: '+(r.error||'unknown'));return;}
    _gemExpandedTask=r.task&&r.task.id;
    toast('⚡ Gripping from Gemini & building internally on storage…');
    await loadGeminiTasks();
  }catch(e){toast('Could not launch task: '+e.message);}
}

async function loadGeminiTasks(){
  const feed=$('#gemTaskFeed');if(!feed)return;
  try{
    const d=await API.get('/api/heavy-tasks');
    const tasks=d.tasks||[];
    const anyActive=tasks.some(x=>x.status==='queued'||x.status==='running');
    if(anyActive&&!_gemTaskPoll){
      _gemTaskPoll=setInterval(()=>{
        if(!document.hidden&&isGeminiModel(state.model)&&state.geminiTab==='tasks')loadGeminiTasks();
      },2500);
    }else if(!anyActive&&_gemTaskPoll){
      clearInterval(_gemTaskPoll);_gemTaskPoll=null;
    }
    if(!tasks.length){
      feed.innerHTML='<div class="gem-task-card" style="text-align:center;color:var(--fg2);padding:26px 18px">Type any build, app, asset, or refactor goal in the composer below (or pick a quick template above). Nix Agent runs Gemini in the backend, grips the blueprint, and builds + verifies directly on your storage.</div>';
      return;
    }
    let detailTask=null;
    if(_gemExpandedTask&&tasks.some(x=>x.id===_gemExpandedTask)){
      try{const dt=await API.get('/api/heavy-tasks/'+_gemExpandedTask);if(dt.ok)detailTask=dt.task;}catch{}
    }
    feed.innerHTML='';
    for(const t of tasks){
      const card=document.createElement('div');card.className='gem-task-card';
      const st=String(t.status||'queued');
      const stg=String(t.stage||st);
      const isGemStage=stg.includes('gemini')||stg==='planning'||stg==='starting';
      const isBuildStage=stg.includes('build')||stg.includes('tool:')||stg==='verifying'||st==='completed';
      const expanded=(_gemExpandedTask===t.id);
      const arts=(t.artifacts||[]).map(a=>{
        const p=String(a.path||'');
        const base=p.split(/[\\/]/).pop()||p;
        const isImg=/\.(png|svg|ico|jpg|jpeg|gif|webp)$/i.test(p);
        return `<button type="button" class="gem-stage-chip art-link" data-art-path="${esc(p)}" data-art-img="${isImg?'1':'0'}" title="${esc(p)}">${isImg?'🖼 ':'📄 '}${esc(base)}</button>`;
      }).join('');
      card.innerHTML=`
        <div class="gem-task-head">
          <div style="min-width:0">
            <div class="gem-task-title">${esc(t.title)}</div>
            <div style="font-size:11px;color:var(--fg2);margin-top:2px"><code>${esc(shortModel(t.model||'auto'))}</code> · 📁 <code>${esc(t.workspace_dir||'workspace')}</code> · ${t.elapsed||0}s</div>
          </div>
          <div style="display:flex;align-items:center;gap:5px">
            <span class="gem-pill ${esc(st)}">${esc(st)} · ${t.progress||0}%</span>
            ${(st==='running'||st==='queued')
              ?`<button type="button" data-cancel="${esc(t.id)}" style="background:rgba(239,68,68,.16);color:#fca5a5;border:1px solid rgba(239,68,68,.35);border-radius:7px;padding:3px 8px;font-size:11px">Stop</button>`
              :`<button type="button" data-rerun="${esc(t.id)}" title="Re-run this task" style="background:rgba(59,130,246,.14);color:#93c5fd;border:1px solid rgba(96,165,250,.3);border-radius:7px;padding:3px 8px;font-size:11px">↻ Re-run</button>`}
            <button type="button" data-toggle="${esc(t.id)}" style="background:rgba(255,255,255,.06);color:var(--fg2);border:1px solid var(--glass-border);border-radius:7px;padding:3px 8px;font-size:11px">${expanded?'Hide':'Output'}</button>
            <button type="button" data-del="${esc(t.id)}" style="background:transparent;color:var(--fg2);border:1px solid var(--glass-border);border-radius:7px;padding:3px 7px;font-size:11px" title="Delete">×</button>
          </div>
        </div>
        <div class="gem-stages">
          <span class="gem-stage-chip${isGemStage?' active':''}">1. Gemini Blueprint${isGemStage?' ●':''}</span>
          <span class="gem-stage-chip${isBuildStage?' active':''}">2. Storage Build (${esc(stg)})</span>
          ${arts}
        </div>
        <div class="gem-prog"><i style="width:${Math.max(4,Math.min(100,t.progress||0))}%"></i></div>
        ${t.last_log?`<div style="font-size:11px;color:#94a3b8">${esc(t.last_log)}</div>`:''}
        ${t.error?`<div style="font-size:11.5px;color:#fca5a5">Error: ${esc(t.error)}</div>`:''}
      `;
      if(_gemPreviewImg&&t.artifacts&&t.artifacts.some(a=>a.path===_gemPreviewImg)){
        const prevBox=document.createElement('div');
        prevBox.style.cssText='padding:8px;border-radius:10px;background:rgba(0,0,0,.45);display:flex;align-items:center;gap:10px';
        prevBox.innerHTML=`<img src="/api/storage/file?path=${encodeURIComponent(_gemPreviewImg)}&t=${Date.now()}" style="max-height:96px;max-width:180px;border-radius:8px;border:1px solid rgba(255,255,255,.12)" /><div style="font-size:11.5px;color:#cbd5e1;flex:1"><code>${esc(_gemPreviewImg)}</code></div>`;
        card.appendChild(prevBox);
      }
      if(expanded&&detailTask){
        const logsEl=document.createElement('pre');logsEl.className='gem-task-logs';
        logsEl.textContent=(detailTask.logs||[]).join('\n')||'(waiting for logs…)';
        card.appendChild(logsEl);
        if(detailTask.result){
          const resEl=document.createElement('div');resEl.className='a-msg';resEl.style.fontSize='12px';
          resEl.innerHTML=md(detailTask.result);
          card.appendChild(resEl);
        }
      }
      card.querySelectorAll('[data-art-path]').forEach(b=>b.onclick=()=>{
        const p=b.dataset.artPath;
        if(b.dataset.artImg==='1'){_gemPreviewImg=(_gemPreviewImg===p)?null:p;loadGeminiTasks();}
        else{openFile(p);}
      });
      const tb=card.querySelector('[data-toggle]');
      if(tb)tb.onclick=()=>{_gemExpandedTask=(_gemExpandedTask===t.id)?null:t.id;loadGeminiTasks();};
      const rb=card.querySelector('[data-rerun]');
      if(rb)rb.onclick=()=>submitGeminiTask({title:t.title,goal:t.goal,workspace_dir:t.workspace_dir,effort:t.effort});
      const cb=card.querySelector('[data-cancel]');
      if(cb)cb.onclick=async()=>{await API.post('/api/heavy-tasks/'+t.id+'/cancel',{});loadGeminiTasks();};
      const dbBtn=card.querySelector('[data-del]');
      if(dbBtn)dbBtn.onclick=async()=>{await API.del('/api/heavy-tasks/'+t.id);if(_gemExpandedTask===t.id)_gemExpandedTask=null;loadGeminiTasks();};
      feed.appendChild(card);
    }
  }catch{}
}

if($('#gemTabResearch'))$('#gemTabResearch').onclick=()=>setGeminiTab('research');
if($('#gemTabTasks'))$('#gemTabTasks').onclick=()=>setGeminiTab('tasks');
if($('#gemTasksRefreshBtn'))$('#gemTasksRefreshBtn').onclick=()=>{loadGeminiStorageRoots();loadGeminiTasks();};
if($('#gemStorageSelect'))$('#gemStorageSelect').addEventListener('change',e=>localStorage.setItem('nix.gemStorageRoot',e.target.value));
$$('.gem-tpl').forEach(b=>b.onclick=()=>{
  const compTa=document.querySelector(bodyComposerSel()+' textarea')||document.querySelector('.composer textarea');
  if(compTa){
    compTa.value=b.dataset.tpl||'';
    compTa.style.height='auto';compTa.style.height=Math.min(compTa.scrollHeight,180)+'px';
    syncSendButtons();compTa.focus();
  }
});
if($('#gemSignInBtn'))$('#gemSignInBtn').onclick=async()=>{
  const btn=$('#gemSignInBtn'),txt=$('#gemAcctText');btn.disabled=true;if(txt)txt.textContent='Signing in…';
  toast('Opening direct Google Gemini subscription sign-in…');
  try{
    const r=await API.post('/api/auth/login',{force:true});
    await loadModels();await refreshGeminiAccount();await loadSettings();
    if(r.ok)toast('Signed in to your Google Gemini subscription account!');
    else toast('Sign-in incomplete: '+(r.detail||'complete login in browser/terminal'));
  }catch(e){toast('Sign-in failed: '+e.message);}
  finally{btn.disabled=false;refreshGeminiAccount();}
};
if($('#saveCustomOpenaiBtn'))$('#saveCustomOpenaiBtn').onclick=async()=>{
  const u=($('#customOpenaiUrl')&&$('#customOpenaiUrl').value||'').trim();
  const k=($('#customOpenaiKey')&&$('#customOpenaiKey').value||'').trim();
  const btn=$('#saveCustomOpenaiBtn');btn.disabled=true;btn.textContent='Syncing…';
  try{
    await API.post('/api/provider-keys',{custom_openai_url:u,custom_openai_key:k});
    await API.post('/api/models/refresh',{});
    await loadModels();
    toast(u?'Custom OpenAI provider saved & models synced!':'Cleared Custom OpenAI provider.');
  }catch(e){toast('Failed: '+e.message);}
  finally{btn.disabled=false;btn.textContent='Save & Sync';}
};
if($('#dbCompactBtn'))$('#dbCompactBtn').onclick=async()=>{
  const btn=$('#dbCompactBtn');btn.disabled=true;btn.textContent='Optimizing…';
  try{
    const r=await API.post('/api/maintenance/compact',{});
    const savedMb=((r.saved_bytes||0)/(1024*1024)).toFixed(2);
    const afterMb=((r.after_bytes||0)/(1024*1024)).toFixed(2);
    toast(`Database optimized (${afterMb} MB · reclaimed ${savedMb} MB)`);
  }catch(e){toast('Optimize failed: '+e.message);}
  finally{btn.disabled=false;btn.textContent='Optimize DB';}
};
if($('#apkDownloadBtn'))$('#apkDownloadBtn').onclick=()=>{
  if(window.NixAndroid&&typeof window.NixAndroid.installApk==='function'){
    window.NixAndroid.installApk('/Nix-Agent.apk');
  }else{
    window.open('/Nix-Agent.apk','_blank');
  }
};

/* ================= app updater ================= */
function renderUpdatePackages(pkgs){
  const list=$('#updPkgList');if(!list)return;
  if(!pkgs||!pkgs.length){list.innerHTML='<span>No packages in updates/ yet. Click <b>Build package</b> to publish one.</span>';return;}
  list.innerHTML='';
  for(const p of pkgs){
    const row=document.createElement('div');
    row.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:10px;background:rgb(255 255 255/.04);border:1px solid var(--glass-border)';
    const kb=Math.round((p.total_size||0)/1024);
    const badge=p.is_latest?'<span style="padding:1px 6px;border-radius:999px;font-size:10px;background:rgb(56 189 248/.18);color:#38bdf8;margin-left:6px">LATEST</span>':'';
    const inst=p.installed?'<span style="padding:1px 6px;border-radius:999px;font-size:10px;background:rgb(34 197 94/.16);color:#4ade80;margin-left:6px">INSTALLED</span>':'';
    const notes=(p.changelog&&p.changelog.length)?('<div style="margin-top:3px;opacity:.78">'+esc(p.changelog.slice(0,2).join(' · '))+'</div>'):'';
    row.innerHTML=`<div style="min-width:0"><div style="color:var(--fg);font-weight:500">${esc(p.release_name||p.id)}${badge}${inst}</div><div style="opacity:.7;margin-top:2px">build ${esc(p.version)} · ${p.file_count||0} files (${kb} KB)${p.built_at?(' · '+esc(p.built_at.replace('T',' ').replace('Z',' UTC'))):''}</div>${notes}</div><button data-pkg="${esc(p.id)}" data-force="${p.installed?'1':'0'}" style="flex-shrink:0">${p.installed?'Reinstall':'Install'}</button>`;
    const btn=row.querySelector('button');
    btn.onclick=()=>applyUpdatePackage(p.id,p.installed);
    list.appendChild(row);
  }
}
let _updModalBusy=false,_updDismissedVer=sessionStorage.getItem('nix.dismissedUpd')||'',_updLastCheck=null;
function hideUpdateBanner(){
  const b=$('#updNotifyBanner');if(b)b.classList.remove('on');
}
async function openSimpleUpdateLog(focusChk=null){
  const m=$('#updSimpleLogModal'),body=$('#updLogBody'),badge=$('#updLogVerBadge'),instBtn=$('#updLogInstallBtn');
  if(!m||!body)return;
  m.style.display='flex';
  body.innerHTML='<div style="opacity:.75">Loading simple update explanation…</div>';
  if(instBtn)instBtn.style.display='none';
  try{
    const savedSrc=(($('#updSource')&&$('#updSource').value)||localStorage.getItem('nix.updSource')||'').trim();
    const q=savedSrc?('?source='+encodeURIComponent(savedSrc)):'';
    const d=await API.get('/api/update/log'+q);
    if(badge)badge.textContent=d.local_version?('Current v'+d.local_version.slice(0,8)):'';
    const parts=[];
    const pend=d.pending||(focusChk&&focusChk.update_available?{
      package_id:focusChk.package_id||'',
      version:focusChk.remote_version||'',
      release_name:focusChk.release_name||'New Update',
      simple_explanation:focusChk.simple_explanation||'',
      simple_bullets:focusChk.changelog||[],
      research_topic:focusChk.research_topic||'',
      changed_count:(focusChk.changed?.length||0)+(focusChk.added?.length||0),
    }:null);
    if(pend){
      const bullets=(pend.simple_bullets||pend.changelog||[]).map(b=>`<li style="margin:4px 0">${esc(b)}</li>`).join('');
      const topicTag=pend.research_topic?`<div style="font-size:11.5px;color:#7dd3fc;margin-bottom:6px">Researched &amp; built automatically · ${esc(pend.research_topic)}</div>`:'';
      parts.push(
        `<div style="padding:12px 14px;border-radius:12px;background:rgba(56,189,248,.09);border:1px solid rgba(56,189,248,.28)">`+
        `<div style="font-weight:700;color:#fff;font-size:14px;margin-bottom:4px">New Update Ready: ${esc(pend.release_name||'Nix Agent Update')}</div>`+
        topicTag+
        `<div style="color:#e2e8f0;margin-bottom:${bullets?'8px':'0'}">${esc(pend.simple_explanation||'This update makes Nix Agent smoother, smarter, and more reliable.')}</div>`+
        (bullets?`<ul style="margin:0;padding-left:18px;color:#cbd5e1;font-size:12.5px">${bullets}</ul>`:'')+
        `</div>`
      );
      if(instBtn){
        instBtn.style.display='';
        instBtn.onclick=()=>{
          m.style.display='none';
          hideUpdateBanner();
          streamUpdateInstall(pend.package_id||null,false,null);
        };
      }
    }else{
      parts.push(
        `<div style="padding:10px 12px;border-radius:10px;background:rgba(34,197,94,.08);border:1px solid rgba(34,197,94,.24);color:#bbf7d0;font-size:12.5px">`+
        `You're on the latest version of Nix Agent.`+
        `</div>`
      );
    }
    const hist=(d.history||[]).slice(0,6);
    if(hist.length){
      parts.push('<div style="font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--fg-dim);margin-top:4px">Recent Updates</div>');
      for(const h of hist){
        const bullets=(h.simple_bullets||[]).slice(0,3).map(b=>`<li style="margin:2px 0">${esc(b)}</li>`).join('');
        const tag=h.installed?'<span style="padding:1px 6px;border-radius:999px;font-size:10px;background:rgba(34,197,94,.16);color:#4ade80;margin-left:6px">INSTALLED</span>':(h.is_latest?'<span style="padding:1px 6px;border-radius:999px;font-size:10px;background:rgba(56,189,248,.18);color:#38bdf8;margin-left:6px">NEW</span>':'');
        parts.push(
          `<div style="padding:10px 12px;border-radius:10px;background:rgb(255 255 255/.04);border:1px solid var(--glass-border)">`+
          `<div style="font-weight:600;color:var(--fg);font-size:12.5px">${esc(h.release_name||h.id)}${tag}</div>`+
          `<div style="font-size:12px;color:var(--fg2);margin-top:4px">${esc(h.simple_explanation||'General improvements and bug fixes.')}</div>`+
          (bullets?`<ul style="margin:6px 0 0;padding-left:18px;color:var(--fg-dim);font-size:11.5px">${bullets}</ul>`:'')+
          `</div>`
        );
      }
    }
    body.innerHTML=parts.join('');
  }catch(e){
    body.innerHTML=`<div style="color:#fca5a5">Could not load update log: ${esc(e.message)}</div>`;
  }
}
if($('#updLogCloseBtn'))$('#updLogCloseBtn').onclick=()=>{$('#updSimpleLogModal').style.display='none';};
if($('#updSimpleLogModal'))$('#updSimpleLogModal').onclick=e=>{if(e.target===$('#updSimpleLogModal'))$('#updSimpleLogModal').style.display='none';};
if($('#updLogOpenBtn'))$('#updLogOpenBtn').onclick=()=>openSimpleUpdateLog(_updLastCheck);

let _updLastNotifiedVer=sessionStorage.getItem('nix.notifiedUpd')||'';
function setUpdateAvailableBadges(avail,chk=null){
  const pill=$('#appbarUpdPill'),dot=$('#navSettingsUpdDot');
  if(pill){
    pill.classList.toggle('on',!!avail);
    if(chk){
      const v=chk.remote_version?(' v'+chk.remote_version.slice(0,8)):'';
      pill.textContent='⬆ Update Ready'+v;
      pill.onclick=()=>openUpdateModal(chk);
    }
  }
  if(dot)dot.classList.toggle('on',!!avail);
}
function showUpdateBanner(chk){
  const b=$('#updNotifyBanner');if(!b||!chk)return;
  _updLastCheck=chk;
  setUpdateAvailableBadges(true,chk);
  const verKey=chk.remote_version||chk.package_id||'';
  const rel=chk.release_name||chk.package_id||('Build '+(chk.remote_version||'?'));
  const nFiles=(chk.changed?.length||0)+(chk.added?.length||0);
  const simple=chk.simple_explanation||((chk.changelog&&chk.changelog.length)?chk.changelog[0]:'');
  if(verKey&&verKey!==_updLastNotifiedVer){
    _updLastNotifiedVer=verKey;
    sessionStorage.setItem('nix.notifiedUpd',verKey);
    toast('⬆ New update package available: '+rel);
    if(window.NixAndroid&&typeof window.NixAndroid.notifyUpdate==='function'){
      try{window.NixAndroid.notifyUpdate('Nix Agent Update Available',rel);}catch{}
    }else if('Notification' in window&&Notification.permission==='granted'){
      try{new Notification('Nix Agent Update Available',{body:simple||rel,icon:'assets/nix-logo-mark.png'});}catch{}
    }
  }
  if(verKey&&verKey===_updDismissedVer)return;
  $('#updBannerVer').textContent=chk.remote_version?('v'+chk.remote_version.slice(0,8)):'';
  $('#updBannerDesc').textContent=simple?`${rel} — ${simple}`:`${rel}${nFiles?` (${nFiles} file(s) updated)`:''}`;
  if($('#updBannerLogBtn'))$('#updBannerLogBtn').onclick=()=>openSimpleUpdateLog(chk);
  $('#updBannerInstallBtn').onclick=()=>{
    hideUpdateBanner();
    streamUpdateInstall(chk.package_id||null,!!chk.force,chk.source||null);
  };
  $('#updBannerLaterBtn').onclick=()=>{
    if(verKey){_updDismissedVer=verKey;sessionStorage.setItem('nix.dismissedUpd',verKey);}
    hideUpdateBanner();
  };
  b.classList.add('on');
}
function _updLog(line){
  const el=$('#updModalLog');if(!el)return;
  el.textContent+=(el.textContent?'\n':'')+line;
  el.scrollTop=el.scrollHeight;
}
function openUpdateModal(info){
  const m=$('#updateModal');if(!m)return;
  $('#updModalTitle').textContent=info?.installing?'Installing Nix Agent Update':'New Nix Agent Update Available';
  const rel=info?.release_name||info?.package_id||('Build '+(info?.remote_version||info?.version||'?'));
  const files=(info?.changed?.length||0)+(info?.added?.length||0);
  $('#updModalMeta').textContent=rel+(files?` · ${files} updated file(s)`:'');
  const notesBox=$('#updModalNotes');
  if(notesBox&&info?.changelog&&info.changelog.length){
    notesBox.style.display='block';
    notesBox.innerHTML=info.changelog.map(n=>'• '+esc(n)).join('<br>');
  }else if(notesBox){notesBox.style.display='none';}
  if(!_updModalBusy){
    $('#updModalBar').style.width='0%';
    $('#updModalPct').textContent='0%';
    $('#updModalStage').textContent='Ready to verify, backup, install, and reinitiate Nix Agent.';
    $('#updModalLog').textContent='';
    $('#updModalInstallBtn').disabled=false;
    $('#updModalInstallBtn').style.display='';
    $('#updModalInstallBtn').textContent='Install & Reinitiate';
    $('#updModalCloseBtn').disabled=false;
    $('#updModalInstallBtn').onclick=()=>streamUpdateInstall(info?.package_id||null,!!info?.force,info?.source||null);
  }
  if($('#updModalLogBtn'))$('#updModalLogBtn').onclick=()=>openSimpleUpdateLog(info||_updLastCheck);
  $('#updModalCloseBtn').onclick=()=>{
    if(_updModalBusy)return;
    if(info?.remote_version){_updDismissedVer=info.remote_version;sessionStorage.setItem('nix.dismissedUpd',info.remote_version);}
    m.style.display='none';
  };
  m.style.display='flex';
}
async function streamUpdateInstall(pkgId,force=false,explicitSrc=null){
  if(_updModalBusy)return;
  _updModalBusy=true;
  const src=pkgId?null:(explicitSrc||($('#updSource').value||'').trim()||null);
  openUpdateModal({installing:true,package_id:pkgId,source:src,force,release_name:pkgId||'Latest Nix Agent Package'});
  $('#updModalTitle').textContent='Installing Nix Agent Update…';
  $('#updModalInstallBtn').disabled=true;
  $('#updModalCloseBtn').disabled=true;
  $('#updApplyBtn').disabled=true;
  $('#updModalDot').style.background='#f59e0b';
  const sp=$('#updModalSpin');if(sp)sp.style.display='inline-block';
  $('#updModalStage').textContent='Connecting to updater…';
  _updLog('[updater] Starting verified update & APK pipeline…');

  let finished=false;
  try{
    const resp=await fetch('/api/update/apply/stream',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({source:src,package_id:pkgId||null,force:!!force,pack_latest:false,build_apk:true,restart:true}),
    });
    if(!resp.ok||!resp.body)throw new Error('HTTP '+resp.status);
    const reader=resp.body.getReader();
    const dec=new TextDecoder();
    let buf='',evName='message';
    while(true){
      const {value,done}=await reader.read();
      if(done)break;
      buf+=dec.decode(value,{stream:true});
      const lines=buf.split('\n');
      buf=lines.pop()||'';
      for(const raw of lines){
        const line=raw.trimEnd();
        if(!line){evName='message';continue;}
        if(line.startsWith('event:')){evName=line.slice(6).trim();continue;}
        if(line.startsWith('data:')){
          let d={};
          try{d=JSON.parse(line.slice(5).trim());}catch{continue;}
          if(evName==='progress'){
            const pct=Math.max(0,Math.min(100,Number(d.percent||0)));
            $('#updModalBar').style.width=pct+'%';
            $('#updModalPct').textContent=pct+'%';
            $('#updModalStage').textContent=d.message||'Working…';
            _updLog(`[${d.stage||'step'}] ${d.message||''}`);
          }else if(evName==='done'){
            finished=true;
            $('#updModalBar').style.width='100%';
            $('#updModalPct').textContent='100%';
            $('#updModalDot').style.background='#22c55e';
            if(!d.applied||!d.applied.length){
              $('#updModalStage').textContent='Already up to date (build '+(d.version||'?')+').';
              _updLog('[done] No changed files to apply.');
              _updModalBusy=false;$('#updModalCloseBtn').disabled=false;$('#updModalCloseBtn').textContent='Close';
              $('#updModalInstallBtn').style.display='none';
              return;
            }
            const msg=`Applied ${(d.applied||[]).length} file(s) · backup ${d.backup||'ok'} · reinitiating Nix Agent…`;
            $('#updModalStage').textContent=msg;
            $('#updStatus').textContent=msg;
            _updLog('[done] '+msg);
            if(d.apk_url&&window.NixAndroid&&typeof window.NixAndroid.installApk==='function'){
              _updLog('[apk] Launching native APK installer for '+d.apk_url+'…');
              try{window.NixAndroid.installApk(d.apk_url);}catch(_e){}
            }
            await waitForServerBack('Update installed — reinitiating Nix Agent…',true);
            return;
          }else if(evName==='error'){
            throw new Error(d.error||'Update failed');
          }
        }
      }
    }
    if(!finished)throw new Error('Update stream ended unexpectedly');
  }catch(e){
    _updModalBusy=false;
    $('#updModalDot').style.background='#ef4444';
    $('#updModalStage').textContent='Update failed: '+e.message;
    _updLog('[error] '+e.message);
    $('#updModalCloseBtn').disabled=false;
    $('#updModalInstallBtn').disabled=false;
    $('#updModalInstallBtn').textContent='Retry';
    $('#updApplyBtn').disabled=false;
  }
}
async function applyUpdatePackage(pkgId,force=false){
  return streamUpdateInstall(pkgId,force,null);
}
async function loadUpdateInfo(autoNotify=true){
  try{
    const savedSrc=(($('#updSource')&&$('#updSource').value)||localStorage.getItem('nix.updSource')||'').trim();
    const q=savedSrc?('?source='+encodeURIComponent(savedSrc)):'';
    const u=await API.get('/api/update/status'+q);
    const rel=u.state?.release_name?(' · '+u.state.release_name):'';
    const verEl=$('#setUpdVersion');if(verEl)verEl.textContent='build '+(u.manifest?.version||'?')+rel+(u.state?.last_apply?(' · updated '+u.state.last_apply):'');
    const src=$('#updSource');
    if(src){
      const saved=localStorage.getItem('nix.updSource')||'';
      if(!src.value)src.value=saved||u.source||u.updates_dir||'';
    }
    const rb=$('#updRollbackBtn');if(rb)rb.disabled=!(u.state?.last_apply||u.state?.last_rollback);
    renderUpdatePackages(u.packages||[]);
    const chk=u.latest_check;
    const updSt=$('#updStatus'),updAp=$('#updApplyBtn'),updBk=$('#updBackup');
    if(chk&&chk.ok){
      if(chk.update_available){
        if(updSt)updSt.textContent=`Update ready: ${chk.release_name||chk.remote_version} — ${chk.changed.length} changed, ${chk.added.length} new file(s).`;
        if(updAp){updAp.disabled=false;updAp.textContent='Install Now';updAp.dataset.force='0';}
        const verKey=chk.remote_version||chk.package_id||'';
        setUpdateAvailableBadges(true,chk);
        if(autoNotify&&!_updModalBusy&&verKey!==_updDismissedVer){
          showUpdateBanner(chk);
        }
      }else if(chk.remote_version){
        setUpdateAvailableBadges(false);
        hideUpdateBanner();
        if(updSt)updSt.textContent=`Up to date with latest package (${chk.release_name||('build '+chk.remote_version)}).`;
        if(updAp){updAp.disabled=false;updAp.textContent='Reinstall & restart';updAp.dataset.force='1';}
      }
      if(chk.backups&&chk.backups.length){if(updBk)updBk.textContent='Latest backup: '+chk.backups[0];if(rb)rb.disabled=false;}
    }
  }catch{}
}
const _ucBtn=$('#updCheckBtn');if(_ucBtn)_ucBtn.onclick=async()=>{
  const src=(($('#updSource')&&$('#updSource').value)||'').trim();
  localStorage.setItem('nix.updSource',src);
  const updSt=$('#updStatus'),updAp=$('#updApplyBtn');
  if(updSt)updSt.textContent='Checking…';if(updAp)updAp.disabled=true;
  const r=await API.get('/api/update/check'+(src?('?source='+encodeURIComponent(src)):''));
  if(!r.ok){if(updSt)updSt.textContent='Check failed: '+(r.error||'unknown');return;}
  if(r.update_available){
    if(updSt)updSt.textContent=`Update ${r.release_name||r.remote_version} available — ${r.changed.length} changed, ${r.added.length} new file(s): ${[...r.changed,...r.added].slice(0,8).join(', ')}`;
    if(updAp){updAp.disabled=false;updAp.textContent='Install & restart';updAp.dataset.force='0';}
    openUpdateModal(r);
  }else{
    if(updSt)updSt.textContent='Up to date (build '+r.local_version+(r.release_name?(' · '+r.release_name):'')+').';
    if(updAp){updAp.disabled=false;updAp.textContent='Reinstall & restart';updAp.dataset.force='1';}
  }
  if(r.backups&&r.backups.length){const bk=$('#updBackup'),rb=$('#updRollbackBtn');if(bk)bk.textContent='Latest backup: '+r.backups[0];if(rb)rb.disabled=false;}
  try{const p=await API.get('/api/update/packages');if(p.ok)renderUpdatePackages(p.packages||[]);}catch{}
};
if($('#updBuildBtn'))$('#updBuildBtn').onclick=async()=>{
  const btn=$('#updBuildBtn');btn.disabled=true;
  $('#updStatus').textContent='Building latest update package in updates/…';
  try{
    const r=await API.post('/api/update/build',{make_latest:true});
    if(!r.ok){$('#updStatus').textContent='Package build failed: '+(r.error||'unknown');return;}
    $('#updStatus').textContent=`Published ${r.id} (${r.file_count} files) to updates/latest.`;
    toast('Latest update package built: '+r.id);
    loadUpdateInfo();
  }catch(e){$('#updStatus').textContent='Package build failed: '+e.message;}
  finally{btn.disabled=false;}
};
async function waitForServerBack(msg,inModal=false){
  toast(msg);
  if(inModal)_updLog('[restart] Waiting for Nix Agent server to reinitiate…');
  await new Promise(r=>setTimeout(r,1400));
  for(let i=0;i<40;i++){
    await new Promise(r=>setTimeout(r,750));
    try{
      const h=await fetch('/api/health',{cache:'no-store'});
      if(h.ok){
        if(inModal){
          $('#updModalStage').textContent='Nix Agent reinitiated! Reloading UI…';
          _updLog('[restart] Server healthy — reloading Nix Agent.');
        }
        toast('App is back — reloading.');
        setTimeout(()=>location.replace(location.pathname+'?upd='+Date.now()),400);
        return;
      }
    }catch{}
  }
  toast('Server did not come back yet — refresh manually in a moment.');
  if(inModal){_updModalBusy=false;$('#updModalCloseBtn').disabled=false;}
}
const _uaBtn=$('#updApplyBtn');if(_uaBtn)_uaBtn.onclick=()=>applyUpdatePackage(null,_uaBtn.dataset.force==='1');
setInterval(()=>{if(!state.streaming&&!_updModalBusy)loadUpdateInfo(true);},300000);
window.addEventListener('focus',()=>{if(!state.streaming&&!_updModalBusy)loadUpdateInfo(true);});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!state.streaming&&!_updModalBusy){loadUpdateInfo(true);}});
const _urBtn=$('#updRollbackBtn');if(_urBtn)_urBtn.onclick=async()=>{
  if(!confirm('Restore the most recent backup and restart the app?'))return;
  try{
    const r=await API.post('/api/update/rollback',{restart:true});
    if(!r.ok){toast('Rollback failed: '+(r.error||'unknown'));return;}
    waitForServerBack('Rolled back to '+r.backup+' — restarting…');
  }catch(e){toast('Rollback failed: '+e.message);}
};
const _rstBtn=$('#restartBtn');if(_rstBtn)_rstBtn.onclick=async()=>{
  if(!confirm('Restart the Nix Agent backend now? Active runs will be interrupted.'))return;
  try{await API.post('/api/restart',{});}catch{}
  waitForServerBack('Restarting the app…');
};
loadUpdateInfo();
const _vzBtn=$('#vizToggle');if(_vzBtn)_vzBtn.onclick=e=>{
  state.vizOn=!state.vizOn;
  const abg=$('#ambientBg');if(abg)abg.style.display=state.vizOn?'':'none';
  const hud=$('#nix3dHud');if(hud)hud.style.display=state.vizOn?'':'none';
  const hcv=$('#heroMark');if(hcv)hcv.style.display=state.vizOn?'':'none';
  const hw=$('#heroWrap');if(hw)hw.classList.toggle('has-gl',!!(state.vizOn&&heroScene&&heroScene.ok));
  if(state.vizOn){ambientScene&&ambientScene.resize();heroScene&&heroScene.resize();}
  e.target.textContent=state.vizOn?'Turn off':'Turn on';
};

/* ================= editor ================= */
async function loadTree(){
  const d=await API.get('/api/tree');const box=$('#fileTree');box.innerHTML='<div class="grp">Workspace</div>';
  const render=(nodes,depth)=>{for(const n of nodes){
    if(n.dir){
      const el=document.createElement('div');el.className='dir';el.style.paddingLeft=(8+depth*12)+'px';
      el.innerHTML='<svg class="icon" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg><span></span>';
      el.querySelector('span').textContent=n.name;box.appendChild(el);
      if(n.children)render(n.children,depth+1);
    }else{
      const el=document.createElement('div');el.className='file'+(n.path===state.editorPath?' on':'');el.style.paddingLeft=(12+depth*12)+'px';
      el.innerHTML=`${fileIconSvg(n.path)}<span></span>`;
      el.querySelector('span').textContent=n.name;el.onclick=()=>openFile(n.path);box.appendChild(el);
    }
  }};
  render(d.tree||[],0);
}
async function openFile(path){
  show('editor');state.editorPath=path;const d=await API.get('/api/file?path='+encodeURIComponent(path));
  $('#editorTab').textContent=path;const block=$('#codeBlock');block.innerHTML='';
  if(d.error){block.innerHTML='<div class="ln"><i>1</i><span class="muted">'+esc(d.error)+'</span></div>';return;}
  (d.content||'').split('\n').forEach((ln,i)=>{const row=document.createElement('div');row.className='ln';row.innerHTML='<i>'+(i+1)+'</i><span></span>';row.querySelector('span').textContent=ln||' ';block.appendChild(row);});
  loadTree();
}

/* ================= scenes init (Interactive Three.js AI Animation Engine) ================= */
function initScenes(){
  const abg=$('#ambientBg');
  const hcv=$('#heroMark');
  if(hcv&&window.THREE&&!heroScene){
    heroScene=new HeroMark(hcv,{
      isVisible:()=>state.vizOn&&document.body.dataset.page==='home'
    });
    window.heroScene=heroScene;
    const hw=$('#heroWrap');
    if(hw){
      hw.classList.toggle('has-gl',!!(state.vizOn&&heroScene&&heroScene.ok));
      if(!hw.__pulseBound){
        hw.__pulseBound=true;
        hw.style.cursor='pointer';
        hw.addEventListener('click',()=>{
          heroScene&&heroScene.setAction('designing',1.0);
          ambientScene&&ambientScene.triggerPulse(1.1);
          setTimeout(()=>{if(!state.streaming)heroScene&&heroScene.setAction('idle',0.15);},900);
        });
      }
    }
  }
  if(abg&&window.THREE){
    abg.style.display=state.vizOn?'':'none';
    if(!ambientScene){
      ambientScene=new NixScene(abg,{
        count:110,aurora:false,ribbons:0,ptSize:.12,interactive:true,
        isVisible:()=>state.vizOn&&document.body.dataset.page!=='editor'
      });
      window.ambientScene=ambientScene;
    }
    // Calm backdrop: keep the field pointer-reactive but drop the heavy
    // wireframe core and gyroscopic rings that dominate the home view.
    if(ambientScene.coreGroup)ambientScene.coreGroup.visible=false;
    ambientScene.setLayout(document.body.dataset.page||'home');
    ambientScene.setAIContext({
      build:state.taskMeta?.task_type||'chat',
      process:state.action||'idle',
      agent:state.profile||'pro',
      model:state.model||'',
      engine:state.activeEngine||state.engine||'nix_cli'
    });
    if(!window.__nix3dListenersBound){
      window.__nix3dListenersBound=true;
      window.addEventListener('pointermove',e=>{
        const w=window.innerWidth||1,h=window.innerHeight||1;
        pointerState.tx=(e.clientX/w-0.5)*2;
        pointerState.ty=(e.clientY/h-0.5)*2;
      },{passive:true});
      window.addEventListener('pointerdown',()=>{
        ambientScene&&ambientScene.triggerPulse(0.55);
      },{passive:true});
    }
  }
}

/* ---- minimalistic AI-reactive wavy-dot background (faint, slightly glowing, reacts to commands & client requests) ---- */
let miniAmbientDots=[],miniAmbientRAF=null;
function initMiniAmbient(){
  if($('#miniAmbient'))return;
  const host=$('.main');
  if(!host)return;
  const cv=document.createElement('canvas');cv.id='miniAmbient';cv.className='mini-ambient';
  if(localStorage.getItem('nix.miniBg')==='off')cv.style.display='none';
  host.insertBefore(cv,host.firstChild);
  const ctx=cv.getContext('2d');
  let w=0,h=0,dpr=1;
  const COLS=18,ROWS=9;
  const seedGrid=()=>{
    miniAmbientDots.length=0;
    for(let r=0;r<ROWS;r++){
      for(let c=0;c<COLS;c++){
        miniAmbientDots.push({
          u:(c+0.5)/COLS,
          v:(r+0.5)/ROWS,
          ph:(c*0.52)+(r*0.78),
          sz:1.15+((c+r)%3)*0.35
        });
      }
    }
  };
  const resize=()=>{
    dpr=Math.min(devicePixelRatio||1,2);
    w=cv.clientWidth||1;h=cv.clientHeight||1;
    cv.width=w*dpr;cv.height=h*dpr;
    ctx.setTransform(dpr,0,0,dpr,0,0);
    if(!miniAmbientDots.length)seedGrid();
  };
  new ResizeObserver(resize).observe(cv);resize();
  // Faint, slightly-glowing wavy-dot phase palettes — subtle idle drift, responsive wave motion on commands/requests
  const PAL={
    idle:{c:'107,159,203',a:.13,s:.38,amp:5.5},
    thinking:{c:'155,48,214',a:.22,s:.95,amp:11.0},
    responding:{c:'34,211,238',a:.21,s:1.15,amp:12.5},
    researching:{c:'56,189,248',a:.22,s:1.10,amp:12.0},
    building:{c:'16,185,129',a:.23,s:1.25,amp:13.5},
    running:{c:'244,63,94',a:.25,s:1.55,amp:15.5},
    verifying:{c:'45,212,191',a:.20,s:.85,amp:10.0},
    planning:{c:'139,92,246',a:.21,s:.85,amp:10.5},
    forking:{c:'34,211,238',a:.24,s:1.35,amp:14.0},
    compacting:{c:'107,159,203',a:.19,s:.80,amp:9.0},
    pausing:{c:'243,201,73',a:.14,s:.18,amp:4.0},
    designing:{c:'168,85,247',a:.21,s:1.0,amp:11.5}
  };
  let cur={...PAL.idle},target=PAL.idle,t=0,activityBoost=0,last=performance.now();
  window.__setMiniMode=(act)=>{
    target=PAL[act]||PAL.idle;
    if(act&&act!=='idle')activityBoost=Math.min(1.4,activityBoost+0.45);
  };
  window.__bumpDotActivity=(amt=0.55)=>{
    activityBoost=Math.min(1.6,activityBoost+(typeof amt==='number'?amt:0.55));
  };
  const frame=(now)=>{
    miniAmbientRAF=requestAnimationFrame(frame);
    if(document.hidden)return;
    const dt=Math.min((now-last)/1000,.05);last=now;
    activityBoost=Math.max(0,activityBoost-dt*0.55);
    const k=1-Math.exp(-3.2*dt);
    cur.a+=(target.a-cur.a)*k;
    cur.s+=(target.s-cur.s)*k;
    cur.amp+=(target.amp-cur.amp)*k;
    cur.c=target.c;
    t+=dt*(cur.s+activityBoost*0.85);
    if(!state.vizOn||document.body.dataset.page==='editor'){ctx.clearRect(0,0,w,h);return;}
    ctx.clearRect(0,0,w,h);
    const [cr,cg,cb]=cur.c.split(',').map(Number);
    const effAmp=cur.amp*(1+activityBoost*0.45);
    const effAlpha=Math.min(0.32,cur.a+activityBoost*0.06);
    ctx.shadowColor=`rgba(${cr},${cg},${cb},${Math.min(0.45,effAlpha*1.6)})`;
    ctx.shadowBlur=7;
    for(let i=0;i<miniAmbientDots.length;i++){
      const d=miniAmbientDots[i];
      const waveY=Math.sin(d.u*6.283*1.35+t*1.25+d.v*3.1)*effAmp + Math.cos(d.v*6.283-t*0.85+d.ph)*effAmp*0.42;
      const waveX=Math.cos(d.v*6.283+t*0.75+d.ph)*(effAmp*0.35);
      const x=d.u*w+waveX;
      const y=d.v*h+waveY;
      const pulse=0.65+0.35*Math.sin(t*1.6+d.ph);
      ctx.fillStyle=`rgba(${cr},${cg},${cb},${(effAlpha*pulse).toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(x,y,d.sz*(0.85+0.25*pulse),0,6.2832);
      ctx.fill();
    }
    ctx.shadowBlur=0;
  };
  miniAmbientRAF=requestAnimationFrame(frame);
}
function initSwarm(){
  // Three.js swarm scene removed; background uses minimal wavy-dot canvas.
}

async function loadServerProjects(){
  try{
    const d=await API.get('/api/projects');
    const names=(d.projects||[]).map(p=>p.name).filter(Boolean);
    if(names.length){
      state.projects=names;
      if(!state.project||!names.includes(state.project))state.project=names[0];
      saveProjects();
    }
  }catch{}
}
async function loadSkills(){
  try{const d=await API.get('/api/skills');state.skills=d.skills||[];}catch{}
}

/* ================= Nix Browser (Samsung Internet-style full internal browser) ================= */
const NIX_BR_DEFAULTS=[
  {title:'Google',url:'https://www.google.com',icon:'G'},
  {title:'DuckDuckGo',url:'https://duckduckgo.com',icon:'D'},
  {title:'GitHub',url:'https://github.com',icon:'GH'},
  {title:'Wikipedia',url:'https://en.wikipedia.org',icon:'W'},
  {title:'Firebase',url:'https://console.firebase.google.com',icon:'F'},
  {title:'Hacker News',url:'https://news.ycombinator.com',icon:'Y'},
];
const nixBr={
  tabs:[],activeId:null,reader:false,darkWeb:localStorage.getItem('nix.brDarkWeb')!=='0',
  ua:localStorage.getItem('nix.brUa')||'mobile',
  bookmarks:(()=>{try{return JSON.parse(localStorage.getItem('nix.brBookmarks')||'[]');}catch{return[];}})(),
  history:(()=>{try{return JSON.parse(localStorage.getItem('nix.brHistory')||'[]');}catch{return[];}})(),
};
function _brSave(){
  try{
    localStorage.setItem('nix.brBookmarks',JSON.stringify(nixBr.bookmarks.slice(0,40)));
    localStorage.setItem('nix.brHistory',JSON.stringify(nixBr.history.slice(0,60)));
    localStorage.setItem('nix.brDarkWeb',nixBr.darkWeb?'1':'0');
    localStorage.setItem('nix.brUa',nixBr.ua);
  }catch{}
}
function _brActiveTab(){return nixBr.tabs.find(t=>t.id===nixBr.activeId)||nixBr.tabs[0]||null;}
function _brNormalizeInput(raw){
  const s=(raw||'').trim();if(!s)return '';
  if(/^https?:\/\//i.test(s))return s;
  if(!/\s/.test(s)&&/\.[a-z]{2,}(\/|$)/i.test(s))return 'https://'+s;
  return 'https://html.duckduckgo.com/html/?q='+encodeURIComponent(s);
}
function _brRenderTabs(){
  const list=$('#brTabsList');if(!list)return;
  list.innerHTML='';
  for(const t of nixBr.tabs){
    const on=t.id===nixBr.activeId;
    const chip=document.createElement('div');
    chip.style.cssText=`display:inline-flex;align-items:center;gap:6px;max-width:170px;height:26px;padding:0 8px;border-radius:7px;cursor:pointer;font-size:11.5px;flex:none;border:1px solid ${on?'rgba(56,189,248,.45)':'var(--card-border)'};background:${on?'rgba(56,189,248,.14)':'rgb(255 255 255/.04)'};color:${on?'var(--fg)':'var(--fg2)'}`;
    chip.innerHTML=`<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(t.title||'New Tab')}</span><button type="button" style="background:none;border:none;color:inherit;opacity:.65;cursor:pointer;padding:0 2px;font-size:12px">×</button>`;
    chip.onclick=e=>{if(e.target.tagName==='BUTTON')return;nixBr.activeId=t.id;_brShowActiveTab();};
    chip.querySelector('button').onclick=e=>{
      e.stopPropagation();
      const idx=nixBr.tabs.findIndex(x=>x.id===t.id);
      nixBr.tabs.splice(idx,1);
      if(!nixBr.tabs.length)_brCreateTab('',true);
      else{if(nixBr.activeId===t.id)nixBr.activeId=nixBr.tabs[Math.max(0,idx-1)].id;_brShowActiveTab();}
    };
    list.appendChild(chip);
  }
}
function _brUpdateStar(){
  const t=_brActiveTab(),btn=$('#brStarBtn');if(!btn)return;
  const saved=t&&t.url&&nixBr.bookmarks.some(b=>b.url===t.url);
  btn.textContent=saved?'★':'☆';
  btn.style.color=saved?'#fbbf24':'var(--muted)';
}
function _brRenderHome(){
  const hv=$('#brHomeView');if(!hv)return;
  const tiles=NIX_BR_DEFAULTS.map(s=>`<button type="button" data-br-url="${esc(s.url)}" style="display:flex;flex-direction:column;align-items:center;gap:7px;padding:12px 8px;border-radius:14px;background:rgb(255 255 255/.04);border:1px solid var(--card-border);color:var(--fg);cursor:pointer"><span style="width:38px;height:38px;border-radius:12px;display:grid;place-items:center;background:linear-gradient(135deg,rgba(56,189,248,.22),rgba(139,92,246,.22));font-weight:700;font-size:13px;color:#e0f2fe">${esc(s.icon)}</span><span style="font-size:11.5px;color:var(--fg2)">${esc(s.title)}</span></button>`).join('');
  const bms=nixBr.bookmarks.slice(0,8).map(b=>`<button type="button" data-br-url="${esc(b.url)}" style="padding:6px 11px;border-radius:999px;background:rgba(251,191,36,.1);border:1px solid rgba(251,191,36,.28);color:#fde68a;font-size:12px;cursor:pointer">★ ${esc(b.title||b.url)}</button>`).join('');
  hv.innerHTML=`<div style="max-width:640px;margin:10px auto;display:flex;flex-direction:column;gap:20px">`+
    `<div style="text-align:center"><div style="font-size:20px;font-weight:600;color:var(--fg)">Nix Browser</div><div style="font-size:12.5px;color:var(--muted);margin-top:4px">Quick Access · Multi-Tab · Dark Web Mode · Reader Mode</div></div>`+
    `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:10px">${tiles}</div>`+
    (bms?`<div><div style="font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);margin-bottom:8px">Bookmarks</div><div style="display:flex;flex-wrap:wrap;gap:7px">${bms}</div></div>`:'')+
    `</div>`;
  hv.querySelectorAll('[data-br-url]').forEach(b=>b.onclick=()=>browserGo(b.dataset.brUrl));
}
function _brShowActiveTab(){
  const t=_brActiveTab();
  _brRenderTabs();_brUpdateStar();
  const hv=$('#brHomeView'),fr=$('#brFrame'),rv=$('#brReaderView'),dr=$('#brDrawer');
  if(dr)dr.style.display='none';
  if(!t||!t.url){
    $('#brUrl').value='';
    if(hv){hv.style.display='block';_brRenderHome();}
    if(fr)fr.style.display='none';
    if(rv)rv.style.display='none';
    return;
  }
  $('#brUrl').value=t.url;
  if(hv)hv.style.display='none';
  if(nixBr.reader){
    if(fr)fr.style.display='none';
    if(rv){rv.style.display='block';_brLoadReader(t.url);}
  }else{
    if(rv)rv.style.display='none';
    if(fr){
      fr.style.display='block';
      const isLocal=/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/i.test(t.url);
      const targetUrl=isLocal?t.url:('/api/browser/proxy?url='+encodeURIComponent(t.url)+'&ua=desktop&dark=0');
      if(fr.dataset.loaded!==targetUrl){fr.dataset.loaded=targetUrl;fr.src=targetUrl;}
    }
  }
}
async function _brLoadReader(url){
  const rv=$('#brReaderView');if(!rv)return;
  rv.innerHTML='<div class="browser-loading"><span>Loading Reader Mode…</span></div>';
  try{
    const r=await API.get('/api/browser/fetch?url='+encodeURIComponent(url));
    if(!r.ok)throw new Error(r.error||'fetch failed');
    const t=_brActiveTab();if(t&&r.title){t.title=r.title.slice(0,36);_brRenderTabs();}
    rv.innerHTML=`<div class="browser-meta"><b>${esc(r.title||r.url)}</b><span>${esc(r.url)}</span></div><div class="browser-content">${esc(r.content)}</div>`;
  }catch(e){
    rv.innerHTML=`<div class="browser-empty"><div>Reader Mode could not load page</div><div style="font-size:12px;color:var(--muted)">${esc(e.message)}</div></div>`;
  }
}
function _brCreateTab(url='',activate=true){
  const tab={id:'t'+Date.now()+Math.random().toString(36).slice(2,5),url:url||'',title:url?url.replace(/^https?:\/\//,'').split('/')[0]:'New Tab',hist:url?[url]:[],idx:url?0:-1};
  nixBr.tabs.push(tab);
  if(activate){nixBr.activeId=tab.id;_brShowActiveTab();}
  else _brRenderTabs();
  return tab;
}
async function browserGo(raw,opts={}){
  const url=_brNormalizeInput(raw);if(!url)return;
  let t=_brActiveTab();if(!t)t=_brCreateTab('',true);
  t.url=url;
  t.title=url.replace(/^https?:\/\//,'').split('/')[0].slice(0,32);
  if(!opts.fromNav){
    t.hist=t.hist.slice(0,t.idx+1);
    t.hist.push(url);t.idx=t.hist.length-1;
  }
  nixBr.history=[{url,title:t.title,at:Date.now()},...nixBr.history.filter(h=>h.url!==url)].slice(0,60);
  _brSave();
  const fr=$('#brFrame');if(fr)fr.dataset.loaded='';
  _brShowActiveTab();
}
function initBrowser(){
  if(!nixBr.tabs.length)_brCreateTab('',true);
  const go=()=>browserGo($('#brUrl').value);
  $('#brGo').onclick=go;
  $('#brUrl').addEventListener('keydown',e=>{if(e.key==='Enter')go();});
  if($('#brNewTab'))$('#brNewTab').onclick=()=>_brCreateTab('',true);
  $('#brBack').onclick=()=>{const t=_brActiveTab();if(t&&t.idx>0){t.idx--;browserGo(t.hist[t.idx],{fromNav:true});}};
  if($('#brFwd'))$('#brFwd').onclick=()=>{const t=_brActiveTab();if(t&&t.idx<t.hist.length-1){t.idx++;browserGo(t.hist[t.idx],{fromNav:true});}};
  $('#brReload').onclick=()=>{const t=_brActiveTab();if(t&&t.url){const fr=$('#brFrame');if(fr)fr.dataset.loaded='';_brShowActiveTab();}};
  $('#brHome').onclick=()=>{const t=_brActiveTab();if(t){t.url='';t.title='New Tab';_brShowActiveTab();}};
  if($('#brStarBtn'))$('#brStarBtn').onclick=()=>{
    const t=_brActiveTab();if(!t||!t.url){toast('Open a page first to bookmark it.');return;}
    const idx=nixBr.bookmarks.findIndex(b=>b.url===t.url);
    if(idx>=0){nixBr.bookmarks.splice(idx,1);toast('Removed bookmark');}
    else{nixBr.bookmarks.unshift({url:t.url,title:t.title||t.url});toast('Bookmarked in Nix Browser');}
    _brSave();_brUpdateStar();
  };
  if($('#brReaderBtn'))$('#brReaderBtn').onclick=()=>{
    nixBr.reader=!nixBr.reader;
    $('#brReaderBtn').textContent='Reader: '+(nixBr.reader?'On':'Off');
    _brShowActiveTab();
  };
  const syncDarkBtn=()=>{if($('#brDarkWebBtn'))$('#brDarkWebBtn').textContent='Dark Web: '+(nixBr.darkWeb?'On':'Off');};
  syncDarkBtn();
  if($('#brDarkWebBtn'))$('#brDarkWebBtn').onclick=()=>{
    nixBr.darkWeb=!nixBr.darkWeb;_brSave();syncDarkBtn();
    const fr=$('#brFrame');if(fr)fr.dataset.loaded='';
    _brShowActiveTab();
  };
  const syncUaBtn=()=>{if($('#brUaBtn'))$('#brUaBtn').textContent=nixBr.ua==='desktop'?'Desktop':'Mobile';};
  syncUaBtn();
  if($('#brUaBtn'))$('#brUaBtn').onclick=()=>{
    nixBr.ua=nixBr.ua==='desktop'?'mobile':'desktop';_brSave();syncUaBtn();
    const fr=$('#brFrame');if(fr)fr.dataset.loaded='';
    _brShowActiveTab();
  };
  if($('#brBmBtn'))$('#brBmBtn').onclick=()=>{
    const dr=$('#brDrawer');if(!dr)return;
    if(dr.style.display==='block'){dr.style.display='none';return;}
    const bmHtml=nixBr.bookmarks.length?nixBr.bookmarks.map(b=>`<div style="display:flex;align-items:center;justify-content:space-between;padding:8px 10px;border-radius:9px;background:rgb(255 255 255/.04);border:1px solid var(--card-border);margin-bottom:6px"><button type="button" data-br-url="${esc(b.url)}" style="background:none;border:none;color:var(--fg);text-align:left;cursor:pointer;flex:1"><b>${esc(b.title||b.url)}</b><div style="font-size:11px;color:var(--muted)">${esc(b.url)}</div></button></div>`).join(''):'<div style="color:var(--muted);font-size:12px">No bookmarks yet. Tap ☆ in the address bar to save pages.</div>';
    const hiHtml=nixBr.history.slice(0,15).map(h=>`<div style="padding:7px 10px;border-radius:8px;background:rgb(255 255 255/.03);margin-bottom:5px"><button type="button" data-br-url="${esc(h.url)}" style="background:none;border:none;color:var(--fg2);text-align:left;cursor:pointer;width:100%;font-size:12px">${esc(h.title||h.url)} <span style="opacity:.55">· ${esc(h.url.slice(0,55))}</span></button></div>`).join('');
    dr.innerHTML=`<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px"><strong>Bookmarks &amp; History</strong><button id="brDrawerClose" type="button" style="background:rgb(255 255 255/.08);border:1px solid var(--card-border);color:var(--fg);border-radius:8px;padding:5px 11px;cursor:pointer">Close</button></div><div style="font-size:11px;text-transform:uppercase;color:var(--muted);margin-bottom:6px">Bookmarks</div>${bmHtml}<div style="font-size:11px;text-transform:uppercase;color:var(--muted);margin:14px 0 6px">Recent History</div>${hiHtml||'<div style="color:var(--muted);font-size:12px">No history yet.</div>'}`;
    dr.querySelector('#brDrawerClose').onclick=()=>{dr.style.display='none';};
    dr.querySelectorAll('[data-br-url]').forEach(b=>b.onclick=()=>{dr.style.display='none';browserGo(b.dataset.brUrl);});
    dr.style.display='block';
  };
  if($('#brAskNixBtn'))$('#brAskNixBtn').onclick=()=>{
    const t=_brActiveTab();
    if(!t||!t.url){toast('Open a webpage first.');return;}
    show(state.cid?'conversation':'home');
    setTimeout(()=>send_('Summarize and explain this webpage: '+t.url),150);
  };
  if($('#brExtBtn'))$('#brExtBtn').onclick=()=>{
    const t=_brActiveTab();
    if(t&&t.url)nixOpenExternal(t.url);
  };
  window.addEventListener('message',e=>{
    const d=e.data;if(!d||typeof d!=='object')return;
    if(d.type==='nix-browser-go'&&d.url){browserGo(d.url);}
    else if(d.type==='nix-browser-nav'&&d.url){
      const t=_brActiveTab();
      if(t){t.url=d.url;if(d.title)t.title=String(d.title).slice(0,34);$('#brUrl').value=d.url;_brRenderTabs();_brUpdateStar();}
    }
  });
}

/* ================= built-in terminal ================= */
let termSession=localStorage.getItem('nix.termSession')||null,termPoll=null;
function stripAnsi(s){return (s||'').replace(/\x1b\[[0-9;?]*[A-Za-z]/g,'').replace(/\r/g,'');}
async function ensureTerminal(forceNew=false){
  const screen=$('#termScreen');if(!screen)return;
  if(termSession&&!forceNew&&termPoll){return;}
  if(termPoll){clearInterval(termPoll);termPoll=null;}
  try{
    const shell=($('#termShell')?.value||'auto');
    const r=await API.post('/api/terminal/create',{label:'nix-'+shell,shell,id:forceNew?null:termSession});
    termSession=r.id;
    localStorage.setItem('nix.termSession',termSession);
    $('#termStatus').textContent=(r.shell||shell)+' · '+r.id.slice(0,8)+' (persistent)';
    if(!r.reused||!screen.textContent.trim()){
      screen.innerHTML='<span class="prompt">Nix Persistent Terminal ready — session stays active across runs &amp; restarts.</span>\n';
    }
    termPoll=setInterval(async()=>{
      if(!termSession||document.hidden)return;
      const tv=document.getElementById('view-terminal');
      if(tv&&!tv.classList.contains('active'))return;
      try{
        const d=await API.get('/api/terminal/read/'+termSession);
        if(d.output){screen.textContent+=stripAnsi(d.output);screen.scrollTop=screen.scrollHeight;}
        if(d.shell)$('#termStatus').textContent=d.shell+' · '+termSession.slice(0,8)+' (persistent)';
      }catch(_e){
        // Never end session automatically on transient reload/restart — keep polling and auto-resume
      }
    },750);
  }catch(e){
    $('#termStatus').textContent='reconnecting…';
    setTimeout(()=>ensureTerminal(false),1500);
  }
}
function initTerminal(){
  const inp=$('#termInput');
  inp.addEventListener('keydown',async e=>{
    if(e.key!=='Enter')return;
    const cmd=inp.value;inp.value='';
    if(!termSession||!termPoll)await ensureTerminal(false);
    if(!termSession)return;
    $('#termScreen').textContent+='❯ '+cmd+'\n';
    const shell=($('#termShell')?.value||'auto');
    try{
      await API.post('/api/terminal/'+termSession+'/write',{data:cmd+'\n',shell});
    }catch(_err){
      try{
        const ex=await API.post('/api/terminal/exec',{command:cmd,shell});
        const out=(ex.output||ex.stdout||'')+(ex.stderr?'\n'+ex.stderr:'');
        if(out){$('#termScreen').textContent+=stripAnsi(out)+(out.endsWith('\n')?'':'\n');}
        $('#termScreen').scrollTop=$('#termScreen').scrollHeight;
      }catch(err2){
        $('#termScreen').textContent+='[terminal error: '+(err2.message||err2)+']\n';
      }
    }
  });
  $('#termClear').onclick=()=>{$('#termScreen').textContent='';};
  $('#termNew').onclick=async()=>{
    const old=termSession;termSession=null;localStorage.removeItem('nix.termSession');
    if(termPoll){clearInterval(termPoll);termPoll=null;}
    if(old){try{await API.post('/api/terminal/'+old+'/close',{});}catch{}}
    await ensureTerminal(true);
  };
  if($('#termShell'))$('#termShell').onchange=()=>$('#termNew').click();
}

/* ================= agent swarm ================= */
async function loadSwarms(){
  const c=$('#dockPanes [data-pane="swarm"] .swarm-page')||$('#page-swarm .swarm-page');
  if(c&&typeof window.mountSwarmBoard==='function'){
    return window.mountSwarmBoard(c);
  }
  try{
    const d=await API.get('/api/swarm/list');
    const box=$('#swarmList');
    if(!box)return;
    if(!(d.swarms||[]).length){box.innerHTML='<div class="rail-empty" style="padding:24px;text-align:center">No swarms yet. Launch one to orchestrate parallel agents.</div>';return;}
    box.innerHTML=d.swarms.map(sw=>`<div class="swarm-card" data-sw="${sw.id}"><div class="sh">${esc(sw.title||sw.label||'Swarm')} <span class="sbadge">${esc(sw.status||'active')}</span></div><div class="stask">${esc(sw.task||'')}</div></div>`).join('');
  }catch(e){const box=$('#swarmList');if(box)box.textContent='Failed to load swarms: '+e.message;}
}
async function pollSwarm(sid){
  const el=$('#swAgents-'+sid);if(!el)return;
  try{
    const d=await API.get('/api/swarm/'+sid);
    el.innerHTML=(d.agents||[]).map(a=>`<div class="swarm-agent ${a.status==='done'?'done':''}"><div class="sa-h"><span class="sa-dot"></span>${esc(a.role)} <span class="sa-role">${a.status}</span></div><div class="sa-role">${esc(a.sub_task)}</div>${a.result?`<div class="sa-res">${esc(a.result.slice(0,300))}</div>`:''}</div>`).join('')||'No agents';
    if(d.status!=='done')setTimeout(()=>pollSwarm(sid),1500);
  }catch{}
}
function initSwarmPage(){
  $('#swarmNew').onclick=()=>$('#swarmForm').classList.toggle('on');
  $('#swCancel').onclick=()=>$('#swarmForm').classList.remove('on');
  $('#swCreate').onclick=async()=>{
    const label=$('#swLabel').value||'Swarm';
    const task=$('#swTask').value.trim();
    if(!task){toast('Enter a shared task first.');return;}
    const n=parseInt(localStorage.getItem('nix.swarmSize')||'3',10)||3;
    const agents=($('#swAgents').value.split('\n').map(l=>l.trim()).filter(Boolean).map(l=>{const i=l.indexOf(':');return i>0?{role:l.slice(0,i).trim(),task:l.slice(i+1).trim()}:{role:'Agent',task:l};}));
    if(!agents.length){for(let i=0;i<n;i++)agents.push({role:'Agent '+(i+1),task:task});}
    try{
      await API.post('/api/swarm/create',{label,task,model:state.model,agents});
      $('#swarmForm').classList.remove('on');$('#swLabel').value='';$('#swTask').value='';$('#swAgents').value='';
      toast('Swarm launched');loadSwarms();
    }catch(e){toast('Swarm failed: '+e.message);}
  };
}

/* ================= responsive layout controller ================= */
function initResponsive(){
  const main=document.querySelector('.main');if(!main)return;
  const apply=()=>{
    const w=main.clientWidth;
    const density=w<540?'compact':(w<820?'cozy':'spacious');
    if(document.body.dataset.density!==density)document.body.dataset.density=density;
  };
  new ResizeObserver(apply).observe(main);apply();
  const art=$('#art');
  if(art)new MutationObserver(()=>document.body.classList.toggle('dock-open',art.classList.contains('on')&&window.innerWidth<=900)).observe(art,{attributes:true,attributeFilter:['class']});
  window.addEventListener('resize',()=>{
    if(!window._sideUserSet){
      const wide=window.innerWidth>=1100;
      document.body.classList.toggle('side-collapsed',!wide);
      const btn=$('#sideToggle2');if(btn)btn.setAttribute('aria-expanded',String(wide));
    }
    document.body.classList.toggle('dock-open',!!art?.classList.contains('on')&&window.innerWidth<=900);
  });
  document.addEventListener('click',e=>{
    if(window.innerWidth<=900&&art&&art.classList.contains('on')){
      if(!art.contains(e.target)&&!e.target.closest('#artToggle,#abArtTabs,#abArtNewTab,#artExpandBtn,#nwOverviewFloat')){
        art.classList.remove('on');window._artUserClosed=true;
      }
    }
  });
}

/* ================= Google Account Auth Gate ================= */
let _workspaceHydrated=false;
async function _hydrateWorkspaceAfterAuth(){
  if(_workspaceHydrated){
    await Promise.allSettled([loadModels(),loadConversations(),loadWorkspaceFiles(),loadServerProjects(),loadPermissions()]);
    renderProjList();
    return;
  }
  _workspaceHydrated=true;
  await Promise.allSettled([loadModels(),loadConversations(),loadWorkspaceFiles(),loadMemories(),loadServerProjects(),loadSkills(),loadPermissions()]);
  renderProjList();
  loadSettings();
  syncStartupUpdates();
  show('home');
  updateConvButtons();
  try{
    const _deepConv=new URLSearchParams(location.search).get('conv');
    if(_deepConv)setTimeout(()=>openConv(_deepConv),60);
  }catch{}
}

const NixAuth=(()=>{
  let _status={authenticated:false,user:null,accounts:[],oauth_configured:false};
  let _wired=false;

  function _setGateStatus(msg,cls=''){
    const el=$('#authGateStatus');
    if(!el)return;
    el.textContent=msg||'';
    el.className='auth-status'+(cls?' '+cls:'');
  }

  function _hydrateUserUI(st){
    const u=st&&st.user?st.user:null;
    const email=(u&&u.email)||st.account_email||'';
    const name=(u&&u.name)||(email?email.split('@')[0]:'Nix User');
    const pic=(u&&u.picture)||'';
    const first=name.split(/\s+/)[0]||'there';
    const greet=$('#page-home .greeting');
    if(greet&&u){greet.textContent=`Hey ${first}, what should we build today?`;}
    const nameEl=$('#nwProfName'),emailEl=$('#nwProfEmail'),avEl=$('#nwProfAvatar');
    if(nameEl)nameEl.textContent=u?name:'Nix User';
    if(emailEl)emailEl.textContent=u?email:'Sign in with Google';
    if(avEl){
      if(pic){avEl.innerHTML=`<img src="${esc(pic)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:50%"/>`;}
      else{avEl.textContent=(name||'N').trim().charAt(0).toUpperCase()||'N';}
    }
    window.dispatchEvent(new CustomEvent('nix:google-auth-changed',{detail:st}));
  }

  function _renderSavedAccounts(st){
    const box=$('#authSavedAccounts');
    if(!box)return;
    const accts=(st&&Array.isArray(st.accounts))?st.accounts:[];
    if(!accts.length){box.hidden=true;box.innerHTML='';return;}
    box.hidden=false;
    box.innerHTML=accts.slice(0,4).map(a=>{
      const init=(a.name||a.email||'G').trim().charAt(0).toUpperCase();
      const av=a.picture?`<img src="${esc(a.picture)}" alt=""/>`:esc(init);
      return `<button type="button" class="auth-saved-item" data-auth-email="${esc(a.email)}"><span class="auth-saved-av">${av}</span><span style="min-width:0;flex:1"><div style="font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(a.name||a.email)}</div><div style="font-size:11px;color:#9ca3af;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(a.email)}</div></span><span style="font-size:11px;color:#60a5fa">Continue</span></button>`;
    }).join('');
    box.querySelectorAll('[data-auth-email]').forEach(btn=>{
      btn.onclick=()=>signInWithGoogle({mode:'saved',email:btn.dataset.authEmail});
    });
  }

  function openGate(reason=''){
    const gate=$('#authGate');
    if(!gate)return;
    gate.hidden=false;
    document.body.classList.add('auth-locked');
    const redir=$('#authRedirectUri');
    if(redir)redir.value=(_status&&_status.redirect_uri)||'http://127.0.0.1:8081/auth/google/callback';
    const cid=$('#authOauthClientId');
    if(cid&&!cid.value&&_status&&_status.google_client_id)cid.value=_status.google_client_id;
    _renderSavedAccounts(_status);
    if(reason)_setGateStatus(reason);
  }

  function closeGate(){
    const gate=$('#authGate');
    if(gate)gate.hidden=true;
    document.body.classList.remove('auth-locked');
  }

  function _wireGate(){
    if(_wired)return;
    _wired=true;
    const btn=$('#authGoogleSignInBtn');
    if(btn)btn.onclick=()=>signInWithGoogle({mode:'oauth',force:false});
    const saveBtn=$('#authOauthSaveBtn');
    if(saveBtn){
      saveBtn.onclick=async()=>{
        const payload={
          google_client_id:($('#authOauthClientId')?.value||'').trim(),
          google_client_secret:($('#authOauthClientSecret')?.value||'').trim(),
        };
        try{
          saveBtn.disabled=true;
          const res=await API.post('/api/auth/config',payload);
          _setGateStatus(res.ok!==false?'Google OAuth configuration saved. Sign in above.':'Failed to save configuration.','ok');
          await checkAuth();
        }catch(e){
          _setGateStatus('Failed to save Google OAuth config: '+e.message,'err');
        }finally{saveBtn.disabled=false;}
      };
    }
    window.addEventListener('message',async(ev)=>{
      if(ev.origin!==location.origin||!ev.data)return;
      if(ev.data.type==='nix:google-auth-complete'){
        _setGateStatus('Signed in with Google! Loading workspace…','ok');
        const st=await checkAuth();
        if(st.authenticated){closeGate();await _hydrateWorkspaceAfterAuth();}
      }else if(ev.data.type==='nix:google-auth-error'){
        _setGateStatus('Google Sign-In error: '+(ev.data.error||'cancelled'),'err');
      }
    });
  }

  async function checkAuth(){
    _wireGate();
    let st=null;
    try{
      const r=await fetch('/auth/google/status',{credentials:'same-origin',cache:'no-store'});
      if(r.ok)st=await r.json();
    }catch{}
    if(!st){
      try{
        const r=await fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store'});
        if(r.ok)st=await r.json();
      }catch{}
    }
    _status=st||{authenticated:false,user:null,accounts:[]};
    _hydrateUserUI(_status);
    // CRITICAL: Keep #authGate completely hidden if authenticated: true (never flash on reload/reopen)
    if(_status.authenticated){closeGate();}
    else{openGate();}
    return _status;
  }

  async function signInWithGoogle(opts={}){
    _wireGate();
    const btn=$('#authGoogleSignInBtn');
    if(btn)btn.disabled=true;
    _setGateStatus('Opening Google Sign-In…');
    try{
      const authUrl='/auth/google/start?popup=1&prompt=select_account';
      const pop=window.open(authUrl,'nix_google_oauth','width=520,height=660,menubar=no,toolbar=no');
      if(!pop){
        location.href='/auth/google/start?popup=0&prompt=select_account';
        return {ok:true,mode:'redirect'};
      }
      _setGateStatus('Complete Google Sign-In in the popup window…');
      return {ok:true,mode:'popup'};
    }catch(e){
      _setGateStatus(e.message||'Google Sign-In failed.','err');
      return {ok:false,error:e.message};
    }finally{
      if(btn)btn.disabled=false;
    }
  }

  async function switchAccount(email=''){
    try{
      const res=await API.post('/api/auth/switch-account',{email});
      if(res.mode==='oauth_pkce'&&res.auth_url){
        window.open(res.auth_url,'nix_google_oauth','width=520,height=660,menubar=no,toolbar=no');
        return res;
      }
      const st=await checkAuth();
      if(st.authenticated){await _hydrateWorkspaceAfterAuth();toast('Switched Google Account: '+(st.user?.email||''));}
      return res;
    }catch(e){toast('Switch account error: '+e.message);return {ok:false};}
  }

  async function signOut(){
    try{await API.post('/auth/google/logout',{});}
    catch{try{await API.post('/api/auth/signout',{clear_cli_token:false});}catch{}}
    _status={..._status,authenticated:false,user:null};
    _hydrateUserUI(_status);
    openGate('You have signed out. Sign in with Google to continue.');
    return _status;
  }

  return {
    get status(){return _status;},
    checkAuth,signInWithGoogle,switchAccount,signOut,openGate,closeGate
  };
})();
window.NixAuth=NixAuth;

/* ================= boot ================= */
async function syncStartupUpdates(){
  try{loadUpdateInfo(true);}catch{}
  setTimeout(()=>{if(!state.streaming&&NixAuth.status?.authenticated)loadModels().catch(()=>{});},3500);
}
(async function boot(){
  document.body.classList.toggle('side-collapsed',window.innerWidth<=900);
  buildQuickChips();
  buildComposers();
  initScenes();
  initBrowser();initTerminal();initSwarmPage();
  initMiniAmbient();initDock();initResponsive();renderProjList();
  // Load public UI settings (theme / seasonal touches) even before sign-in
  loadSettings();
  const seen=sessionStorage.getItem('nix.bootSeenSession');
  if(location.search.includes('noboot')){$('#boot').classList.add('gone');$('#app').classList.add('ready');}
  else if(seen&&!location.search.includes('intro')){$('#boot').classList.add('gone');$('#app').classList.add('ready');}
  else{runBoot();sessionStorage.setItem('nix.bootSeenSession','1');}
  const authSt=await NixAuth.checkAuth();
  if(authSt&&authSt.authenticated){
    await _hydrateWorkspaceAfterAuth();
  }
  // Auto-reflect Frontend & backend updates without manual restarts
  (function initLiveReload(){
    let lastFe=null,lastBoot=null;
    const poll=async()=>{
      try{
        const r=await fetch('/api/live-reload',{cache:'no-store',credentials:'same-origin'});
        if(!r.ok)return;
        const d=await r.json();
        if(lastFe&&d.frontend_hash&&d.frontend_hash!==lastFe){
          if(!state.streaming){location.reload();return;}
        }
        if(lastBoot&&d.boot_version&&d.boot_version!==lastBoot){
          if(!state.streaming){location.reload();return;}
        }
        lastFe=d.frontend_hash||lastFe;
        lastBoot=d.boot_version||lastBoot;
      }catch{}
    };
    poll();
    setInterval(poll,2500);
  })();
})();
