/**
 * Vanguard Freight & Logistics — Frontend Application Controller
 * Connects live UI modules to Python HTTP/JSON backend endpoints on port 8095.
 */

const state = {
  shipments: [],
  selectedTrackingId: null,
  fleetStats: null,
  autoRefreshTimer: null,
  lastLatencyMs: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatMoney(num) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(Number(num) || 0);
}

function formatNumber(num) {
  return new Intl.NumberFormat("en-US").format(Number(num) || 0);
}

function statusBadgeClass(status) {
  const s = String(status || "").toLowerCase();
  if (s === "delivered" || s === "customs cleared" || s === "optimal") return "badge-success";
  if (s === "loading at hub") return "badge-amber";
  return "badge-info";
}

async function apiFetch(path, options = {}) {
  const started = performance.now();
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const elapsedMs = Math.max(1, Math.round(performance.now() - started));
  state.lastLatencyMs = elapsedMs;

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = { error: "Non-JSON response received." };
  }

  return { ok: response.ok, status: response.status, elapsedMs, data };
}

/* --------------------------------------------------------------------------
   1. Health Check & Navbar Status
   -------------------------------------------------------------------------- */
async function checkApiHealth() {
  const badge = $("apiHealthBadge");
  const text = $("apiHealthText");
  try {
    const res = await apiFetch("/api/health");
    if (res.ok) {
      badge.classList.remove("is-error");
      text.textContent = `API ONLINE · ${res.elapsedMs}ms`;
      const latEl = $("archLatencyDisplay");
      if (latEl) latEl.textContent = `${res.elapsedMs} ms`;
    } else {
      badge.classList.add("is-error");
      text.textContent = `API HTTP ${res.status}`;
    }
    return res;
  } catch (err) {
    badge.classList.add("is-error");
    text.textContent = "API OFFLINE";
    return { ok: false, status: 0, elapsedMs: 0, data: { error: String(err) } };
  }
}

/* --------------------------------------------------------------------------
   2. Live Shipment Tracker (GET /api/shipments & GET /api/shipments/<id>)
   -------------------------------------------------------------------------- */
async function loadShipments() {
  const q = ($("manifestSearch")?.value || "").trim();
  const mode = $("modeFilter")?.value || "all";
  const status = $("statusFilter")?.value || "all";

  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (mode !== "all") params.set("mode", mode);
  if (status !== "all") params.set("status", status);

  const url = params.toString() ? `/api/shipments?${params.toString()}` : "/api/shipments";
  const res = await apiFetch(url);

  if (!res.ok) {
    $("shipmentList").innerHTML = `<div class="empty-state">Unable to load shipments (HTTP ${res.status}).</div>`;
    return;
  }

  state.shipments = res.data.shipments || [];
  $("shipmentCountBadge").textContent = `${res.data.count} Shipment${res.data.count === 1 ? "" : "s"}`;

  renderShipmentList();

  if (state.shipments.length > 0) {
    const exists = state.shipments.some((s) => s.tracking_id === state.selectedTrackingId);
    if (!exists) {
      await inspectShipment(state.shipments[0].tracking_id, false);
    }
  } else {
    $("shipmentInspector").innerHTML = `<div class="empty-state">No shipments match the active filters.</div>`;
  }
}

function renderShipmentList() {
  const listEl = $("shipmentList");
  if (!state.shipments.length) {
    listEl.innerHTML = `<div class="empty-state">No matching shipments found.</div>`;
    return;
  }

  listEl.innerHTML = state.shipments
    .map((s) => {
      const active = s.tracking_id === state.selectedTrackingId ? "is-active" : "";
      return `
        <button type="button" class="shipment-item ${active}" data-id="${escapeHtml(s.tracking_id)}">
          <div class="shipment-item-top">
            <span class="tracking-code">${escapeHtml(s.tracking_id)}</span>
            <span class="badge ${statusBadgeClass(s.status)}">${escapeHtml(s.status)}</span>
          </div>
          <div class="shipment-route">${escapeHtml(s.origin.code)} → ${escapeHtml(s.destination.code)} · ${escapeHtml(s.client)}</div>
          <div class="shipment-meta">
            <span>${escapeHtml(s.mode)}</span>
            <span>${s.progress_pct}% complete</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width: ${Number(s.progress_pct) || 0}%"></div>
          </div>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll(".shipment-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      inspectShipment(btn.dataset.id, false);
    });
  });
}

async function inspectShipment(trackingId, scrollIntoView = false) {
  const cleanId = String(trackingId || "").trim().toUpperCase();
  if (!cleanId) return;

  state.selectedTrackingId = cleanId;
  renderShipmentList();

  if (scrollIntoView) {
    $("tracker")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const inspector = $("shipmentInspector");
  inspector.innerHTML = `<div class="empty-state">Fetching live telemetry for <code>${escapeHtml(cleanId)}</code>…</div>`;

  const res = await apiFetch(`/api/shipments/${encodeURIComponent(cleanId)}`);
  if (!res.ok) {
    const samples = (res.data.available_samples || [])
      .map((id) => `<button type="button" class="chip-btn retry-sample" data-id="${escapeHtml(id)}">${escapeHtml(id)}</button>`)
      .join(" ");
    inspector.innerHTML = `
      <div class="empty-state">
        <p><strong>Tracking ID not found:</strong> <code>${escapeHtml(cleanId)}</code></p>
        <p class="mono-muted">${escapeHtml(res.data.error || "HTTP " + res.status)}</p>
        <div style="margin-top:0.85rem;display:flex;flex-wrap:wrap;justify-content:center;gap:0.45rem;">${samples}</div>
      </div>
    `;
    inspector.querySelectorAll(".retry-sample").forEach((b) => {
      b.addEventListener("click", () => inspectShipment(b.dataset.id, false));
    });
    return;
  }

  const s = res.data.shipment;
  const etaDate = new Date(s.eta);
  const etaFormatted = Number.isNaN(etaDate.getTime())
    ? s.eta
    : etaDate.toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });

  inspector.innerHTML = `
    <div class="inspector-top">
      <div>
        <span class="mono-label">${escapeHtml(s.tracking_id)} · ${escapeHtml(s.mode)}</span>
        <h3>${escapeHtml(s.client)}</h3>
        <p class="inspector-sub">${escapeHtml(s.cargo)}</p>
      </div>
      <span class="badge ${statusBadgeClass(s.status)}">${escapeHtml(s.status)}</span>
    </div>

    <div class="route-banner">
      <div class="route-end">
        <strong>${escapeHtml(s.origin.code)}</strong>
        <span>${escapeHtml(s.origin.city)}</span>
      </div>
      <div class="route-mid">
        <div>${s.progress_pct}% TRANSIT</div>
        <div class="mono-muted">${escapeHtml(s.current_location.city)}</div>
      </div>
      <div class="route-end right">
        <strong>${escapeHtml(s.destination.code)}</strong>
        <span>${escapeHtml(s.destination.city)}</span>
      </div>
    </div>

    <div class="telemetry-grid">
      <div class="tele-box">
        <span>Vessel / Unit</span>
        <strong>${escapeHtml(s.vessel_or_unit)}</strong>
      </div>
      <div class="tele-box">
        <span>Container / ULD</span>
        <strong>${escapeHtml(s.container_id)}</strong>
      </div>
      <div class="tele-box">
        <span>ETA</span>
        <strong>${escapeHtml(etaFormatted)}</strong>
      </div>
      <div class="tele-box">
        <span>Payload Mass</span>
        <strong>${formatNumber(s.weight_kg)} kg · ${s.volume_cbm} CBM</strong>
      </div>
      <div class="tele-box">
        <span>Thermal Sensor</span>
        <strong class="text-cyan">${s.temperature_c}°C NOMINAL</strong>
      </div>
      <div class="tele-box">
        <span>GPS Coordinates</span>
        <strong>${s.current_location.lat.toFixed(2)}, ${s.current_location.lon.toFixed(2)}</strong>
      </div>
    </div>

    <span class="mono-label">VERIFIED MILESTONE AUDIT LOG</span>
    <ul class="timeline">
      ${(s.milestones || [])
        .map(
          (m) => `
          <li class="${m.completed ? "done" : ""}">
            <div class="timeline-title">${escapeHtml(m.event)}</div>
            <div class="timeline-meta">${escapeHtml(m.location)} · ${escapeHtml(m.timestamp)}</div>
          </li>
        `
        )
        .join("")}
    </ul>
  `;
}

/* --------------------------------------------------------------------------
   3. Instant Freight Quote Calculator (POST /api/quotes)
   -------------------------------------------------------------------------- */
async function submitQuote(event) {
  if (event) event.preventDefault();

  const btn = $("quoteSubmitBtn");
  const statusEl = $("quoteStatusMsg");
  btn.disabled = true;
  statusEl.textContent = "Computing rate via POST /api/quotes…";

  const payload = {
    origin: $("quoteOrigin").value,
    destination: $("quoteDestination").value,
    mode: $("quoteMode").value,
    service_tier: $("quoteTier").value,
    weight_kg: Number($("quoteWeight").value),
    volume_cbm: Number($("quoteVolume").value),
    cold_chain: $("quoteColdChain").checked,
    hazmat: $("quoteHazmat").checked,
  };

  try {
    const res = await apiFetch("/api/quotes", {
      method: "POST",
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      $("quoteResultPanel").innerHTML = `
        <div class="empty-state">
          <span class="badge badge-rose">QUOTE ERROR · HTTP ${res.status}</span>
          <p style="margin-top:0.75rem">${escapeHtml(res.data.error || "Unable to calculate quote.")}</p>
        </div>
      `;
      statusEl.textContent = `Error (HTTP ${res.status})`;
      return;
    }

    renderQuoteResult(res.data.quote, res.elapsedMs);
    statusEl.textContent = `Quote ${res.data.quote.quote_id} returned in ${res.elapsedMs}ms`;
    // Refresh fleet stats silently so quote counter & endpoint hit count stay accurate
    loadFleetStats(false);
  } catch (err) {
    statusEl.textContent = "Network error contacting /api/quotes";
    $("quoteResultPanel").innerHTML = `<div class="empty-state">${escapeHtml(err)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

function renderQuoteResult(q, elapsedMs) {
  const b = q.breakdown;
  const tiers = q.tier_comparison || {};
  $("quoteResultPanel").innerHTML = `
    <div class="quote-price-hero">
      <div>
        <span class="mono-label">${escapeHtml(q.quote_id)} · ${escapeHtml(q.mode)}</span>
        <div style="font-size:0.9rem;color:var(--text-secondary);margin-top:0.2rem;">
          ${escapeHtml(q.origin)} → ${escapeHtml(q.destination)}
        </div>
      </div>
      <div style="text-align:right">
        <div class="quote-total">${formatMoney(q.total_usd)}</div>
        <span class="mono-muted">Calculated in ${elapsedMs}ms · Valid 7 days</span>
      </div>
    </div>

    <div class="quote-summary-pills">
      <div class="tele-box">
        <span>Transit SLA</span>
        <strong class="text-emerald">${q.estimated_transit_days} Day${q.estimated_transit_days === 1 ? "" : "s"}</strong>
      </div>
      <div class="tele-box">
        <span>Corridor Distance</span>
        <strong>${formatNumber(q.distance_km)} km</strong>
      </div>
      <div class="tele-box">
        <span>Est. CO₂e Footprint</span>
        <strong class="text-amber">${formatNumber(q.co2_emissions_kg)} kg</strong>
      </div>
    </div>

    <div class="breakdown-list">
      <div class="breakdown-row"><span>Base Freight (${formatNumber(q.chargeable_weight_kg)} kg chg.)</span><strong>${formatMoney(b.base_freight)}</strong></div>
      <div class="breakdown-row"><span>Fuel Surcharge (BAF 14.5%)</span><strong>${formatMoney(b.fuel_surcharge_baf)}</strong></div>
      <div class="breakdown-row"><span>Customs &amp; Digital Brokerage</span><strong>${formatMoney(b.customs_brokerage)}</strong></div>
      ${b.cold_chain_surcharge > 0 ? `<div class="breakdown-row"><span>Active Cold-Chain (2–8°C)</span><strong>${formatMoney(b.cold_chain_surcharge)}</strong></div>` : ""}
      ${b.hazmat_handling > 0 ? `<div class="breakdown-row"><span>IMO / IATA Hazmat Certification</span><strong>${formatMoney(b.hazmat_handling)}</strong></div>` : ""}
      <div class="breakdown-row"><span>All-Risk Cargo Insurance</span><strong>${formatMoney(b.all_risk_insurance)}</strong></div>
    </div>

    <span class="mono-label">SERVICE TIER COMPARISON</span>
    <div class="tier-cards" style="margin-top:0.55rem">
      ${["Economy", "Standard", "Priority Express"]
        .map(
          (tierName) => `
          <div class="tier-card ${q.service_tier === tierName ? "active" : ""}">
            <span>${escapeHtml(tierName)}</span>
            <strong>${formatMoney(tiers[tierName])}</strong>
          </div>
        `
        )
        .join("")}
    </div>
  `;
}

/* --------------------------------------------------------------------------
   4. Fleet & Route Visualization Dashboard (GET /api/fleet/stats)
   -------------------------------------------------------------------------- */
function projectCoords(lat, lon) {
  // Equirectangular projection tuned for 960x460 SVG viewport
  const x = ((lon + 180) / 360) * 900 + 30;
  const y = ((90 - lat) / 180) * 410 + 25;
  return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)) };
}

function renderFleetMap(hubs, corridors) {
  const svg = $("fleetMapSvg");
  if (!svg) return;

  const hubByCode = Object.fromEntries(hubs.map((h) => [h.code, h]));

  // Subtle latitude/longitude graticule lines
  let graticule = "";
  for (let x = 90; x < 920; x += 90) {
    graticule += `<line x1="${x}" y1="20" x2="${x}" y2="440" stroke="rgba(56,189,248,0.07)" stroke-width="1" />`;
  }
  for (let y = 60; y < 440; y += 75) {
    graticule += `<line x1="20" y1="${y}" x2="940" y2="${y}" stroke="rgba(56,189,248,0.07)" stroke-width="1" />`;
  }

  // Stylized dark continent land-mass polygons for immediate visual clarity
  const continents = `
    <g fill="rgba(30, 58, 102, 0.36)" stroke="rgba(56, 189, 248, 0.18)" stroke-width="1">
      <path d="M95,95 L235,85 L285,155 L245,215 L175,220 L130,175 Z" />
      <path d="M230,245 L305,260 L320,340 L275,410 L240,365 L220,295 Z" />
      <path d="M430,85 L540,78 L560,145 L495,165 L435,145 Z" />
      <path d="M445,175 L545,180 L575,275 L525,365 L475,335 L440,245 Z" />
      <path d="M555,85 L780,82 L845,155 L790,235 L685,245 L615,205 L560,155 Z" />
      <path d="M745,295 L845,300 L860,365 L785,380 L740,345 Z" />
    </g>
  `;

  // Trade corridor Bezier arcs
  const arcs = corridors
    .map((c) => {
      const fromHub = hubByCode[c.from];
      const toHub = hubByCode[c.to];
      if (!fromHub || !toHub) return "";
      const p1 = projectCoords(fromHub.lat, fromHub.lon);
      const p2 = projectCoords(toHub.lat, toHub.lon);
      const midX = (p1.x + p2.x) / 2;
      const midY = Math.min(p1.y, p2.y) - 42;
      return `
        <path
          d="M ${p1.x} ${p1.y} Q ${midX} ${midY} ${p2.x} ${p2.y}"
          fill="none"
          stroke="rgba(56,189,248,0.55)"
          stroke-width="2"
          stroke-dasharray="6 5"
          class="corridor-arc"
          data-label="${escapeHtml(c.name)} (${c.from} → ${c.to}) · ${c.utilization_pct}% load · ${c.active_units} active units"
        />
      `;
    })
    .join("");

  // Hub markers
  const hubNodes = hubs
    .map((h) => {
      const p = projectCoords(h.lat, h.lon);
      return `
        <g class="map-hub" data-label="${escapeHtml(h.name)} (${escapeHtml(h.code)}) · Utilization ${h.util}%">
          <circle cx="${p.x}" cy="${p.y}" r="8" fill="rgba(56,189,248,0.18)" />
          <circle cx="${p.x}" cy="${p.y}" r="4" fill="#38bdf8" stroke="#050b16" stroke-width="1.5" />
          <text x="${p.x + 8}" y="${p.y + 4}" fill="#cbd5e1" font-family="JetBrains Mono, monospace" font-size="10" font-weight="600">${escapeHtml(h.code)}</text>
        </g>
      `;
    })
    .join("");

  // Live cargo beacons from active shipments
  const beacons = (state.shipments || [])
    .filter((s) => s.status !== "Delivered" && s.current_location)
    .map((s) => {
      const p = projectCoords(s.current_location.lat, s.current_location.lon);
      return `
        <g class="map-beacon" style="cursor:pointer" data-track="${escapeHtml(s.tracking_id)}" data-label="${escapeHtml(s.tracking_id)} · ${escapeHtml(s.vessel_or_unit)} (${s.progress_pct}%)">
          <circle cx="${p.x}" cy="${p.y}" r="9" fill="rgba(245,158,11,0.22)" />
          <circle cx="${p.x}" cy="${p.y}" r="4.2" fill="#f59e0b" stroke="#050b16" stroke-width="1.5" />
        </g>
      `;
    })
    .join("");

  svg.innerHTML = `${graticule}${continents}${arcs}${hubNodes}${beacons}`;

  const tooltip = $("mapTooltip");
  svg.querySelectorAll("[data-label]").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      tooltip.textContent = el.getAttribute("data-label");
    });
    if (el.dataset.track) {
      el.addEventListener("click", () => {
        inspectShipment(el.dataset.track, true);
      });
    }
  });
}

async function loadFleetStats(updateHealth = true) {
  const res = await apiFetch("/api/fleet/stats");
  if (!res.ok) return;

  const data = res.data;
  state.fleetStats = data;
  const k = data.kpis;

  // Hero KPIs
  $("heroActiveShipments").textContent = formatNumber(k.active_shipments);
  $("heroOnTimeRate").textContent = `${k.on_time_delivery_pct}%`;
  $("heroColdChain").textContent = `${k.cold_chain_compliance_pct}%`;
  $("heroTeuThroughput").textContent = formatNumber(k.daily_teu_throughput);
  $("heroLastSync").textContent = `Synced ${new Date().toLocaleTimeString()}`;

  // Fleet asset cards
  $("statVessels").textContent = formatNumber(k.active_vessels);
  $("statAircraft").textContent = formatNumber(k.cargo_aircraft);
  $("statTrucks").textContent = formatNumber(k.autonomous_trucks);
  $("statQuotesToday").textContent = formatNumber(k.quotes_processed_today);

  // Corridor table
  $("corridorList").innerHTML = (data.corridors || [])
    .map(
      (c) => `
      <div class="corridor-row">
        <div class="corridor-top">
          <strong>${escapeHtml(c.name)}</strong>
          <span class="badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span>
        </div>
        <div class="corridor-meta">
          <span>${escapeHtml(c.from)} → ${escapeHtml(c.to)} · ${escapeHtml(c.mode)}</span>
          <span>${c.utilization_pct}% load · +${c.avg_delay_min}m</span>
        </div>
        <div class="progress-track">
          <div class="progress-fill" style="width: ${c.utilization_pct}%"></div>
        </div>
      </div>
    `
    )
    .join("");

  renderFleetMap(data.hubs || [], data.corridors || []);
  renderArchitecturePanel(data.architecture);

  if (updateHealth) {
    const latEl = $("archLatencyDisplay");
    if (latEl) latEl.textContent = `${res.elapsedMs} ms`;
  }
}

/* --------------------------------------------------------------------------
   5. System Architecture Panel & Live Endpoint Probe
   -------------------------------------------------------------------------- */
function renderArchitecturePanel(arch) {
  if (!arch) return;

  const livePort = window.location.port || '8095';
  $("archRuntimeMeta").textContent = `${arch.runtime} · :${livePort}`;
  $("archUptime").textContent = `${arch.uptime_seconds}s`;
  $("archTotalRequests").textContent = formatNumber(arch.total_api_requests);
  $("archVersion").textContent = `v${arch.version}`;

  if (Array.isArray(arch.frontend_modules)) {
    $("archFrontendList").innerHTML = arch.frontend_modules
      .map((m) => `<li><code>${escapeHtml(m.file)}</code> — ${escapeHtml(m.role)}</li>`)
      .join("");
  }

  const endpointsEl = $("endpointsTable");
  endpointsEl.innerHTML = (arch.backend_endpoints || [])
    .map(
      (ep) => `
      <div class="endpoint-row">
        <span class="method-tag method-${escapeHtml(ep.method)}">${escapeHtml(ep.method)}</span>
        <div>
          <span class="endpoint-path">${escapeHtml(ep.path)}</span>
          <span class="endpoint-desc">${escapeHtml(ep.description)}</span>
        </div>
        <span class="hit-counter">${formatNumber(ep.hits)} hits</span>
        <button
          type="button"
          class="btn btn-outline btn-sm probe-ep-btn"
          data-method="${escapeHtml(ep.method)}"
          data-path="${escapeHtml(ep.path)}"
        >
          Test
        </button>
      </div>
    `
    )
    .join("");

  endpointsEl.querySelectorAll(".probe-ep-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      probeSingleEndpoint(btn.dataset.method, btn.dataset.path);
    });
  });
}

async function probeSingleEndpoint(method, rawPath) {
  const badge = $("probeMetaBadge");
  const out = $("probeOutput");
  const targetPath = rawPath.includes("<tracking_id>") ? "/api/shipments/VFL-2026-8841" : rawPath;

  badge.textContent = `Probing ${method} ${targetPath}…`;
  out.textContent = `// Sending ${method} ${targetPath}…`;

  const options = { method };
  if (method === "POST") {
    options.body = JSON.stringify({
      origin: "Shanghai",
      destination: "Rotterdam",
      mode: "Ocean Freight",
      service_tier: "Standard",
      weight_kg: 3200,
      volume_cbm: 14,
      cold_chain: false,
      hazmat: false,
    });
  }

  try {
    const res = await apiFetch(targetPath, options);
    badge.className = `badge ${res.ok ? "badge-success" : "badge-rose"}`;
    badge.textContent = `HTTP ${res.status} · ${res.elapsedMs}ms`;
    out.textContent = JSON.stringify(
      {
        request: `${method} ${targetPath}`,
        http_status: res.status,
        latency_ms: res.elapsedMs,
        response: res.data,
      },
      null,
      2
    );
    loadFleetStats(false);
  } catch (err) {
    badge.className = "badge badge-rose";
    badge.textContent = "FAILED";
    out.textContent = String(err);
  }
}

async function runFullHealthCheck() {
  const badge = $("probeMetaBadge");
  const out = $("probeOutput");
  badge.className = "badge badge-info";
  badge.textContent = "Running 5-endpoint suite…";

  const suite = [
    { method: "GET", path: "/api/health" },
    { method: "GET", path: "/api/shipments" },
    { method: "GET", path: "/api/shipments/VFL-2026-8841" },
    {
      method: "POST",
      path: "/api/quotes",
      body: JSON.stringify({
        origin: "Tokyo",
        destination: "Los Angeles",
        mode: "Air Express",
        service_tier: "Priority Express",
        weight_kg: 1200,
        volume_cbm: 6,
        cold_chain: true,
        hazmat: false,
      }),
    },
    { method: "GET", path: "/api/fleet/stats" },
  ];

  const results = [];
  for (const test of suite) {
    try {
      const res = await apiFetch(test.path, { method: test.method, body: test.body });
      results.push({
        endpoint: `${test.method} ${test.path}`,
        status: res.status,
        ok: res.ok,
        latency_ms: res.elapsedMs,
      });
    } catch (err) {
      results.push({
        endpoint: `${test.method} ${test.path}`,
        status: 0,
        ok: false,
        error: String(err),
      });
    }
  }

  const passed = results.filter((r) => r.ok).length;
  badge.className = `badge ${passed === results.length ? "badge-success" : "badge-rose"}`;
  badge.textContent = `${passed}/${results.length} PASSED`;
  out.textContent = JSON.stringify(
    {
      suite: "Vanguard Full-Stack API Health Audit",
      passed: `${passed}/${results.length}`,
      checked_at: new Date().toISOString(),
      results,
    },
    null,
    2
  );
  await checkApiHealth();
  await loadFleetStats(false);
}

/* --------------------------------------------------------------------------
   6. Bootstrap & Event Wiring
   -------------------------------------------------------------------------- */
function setupAutoRefresh() {
  const toggle = $("autoRefreshToggle");
  const start = () => {
    if (state.autoRefreshTimer) clearInterval(state.autoRefreshTimer);
    if (toggle.checked) {
      state.autoRefreshTimer = setInterval(() => {
        loadFleetStats(true);
      }, 15000);
    }
  };
  toggle.addEventListener("change", start);
  start();
}

async function init() {
  $("footerYear").textContent = String(new Date().getFullYear());
  const livePort = window.location.port || '8095';
  document.querySelectorAll("[data-live-port]").forEach((el) => {
    el.textContent = livePort;
  });

  // Hero quick-track form & sample ID chips
  $("heroTrackForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = $("heroTrackInput").value.trim();
    if (val) inspectShipment(val, true);
  });

  document.querySelectorAll(".chip-btn[data-track-id]").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("heroTrackInput").value = chip.dataset.trackId;
      inspectShipment(chip.dataset.trackId, true);
    });
  });

  // Manifest filters
  let searchDebounce = null;
  $("manifestSearch").addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(loadShipments, 200);
  });
  $("modeFilter").addEventListener("change", loadShipments);
  $("statusFilter").addEventListener("change", loadShipments);

  // Quote form
  $("quoteForm").addEventListener("submit", submitQuote);

  // Fleet & Health buttons
  $("refreshFleetBtn").addEventListener("click", () => loadFleetStats(true));
  $("apiHealthBadge").addEventListener("click", checkApiHealth);
  $("probeAllBtn").addEventListener("click", runFullHealthCheck);

  // Initial parallel bootstrap
  await Promise.all([checkApiHealth(), loadShipments(), loadFleetStats(true)]);
  // Pre-populate an initial live quote so the pricing panel is immediately rich
  await submitQuote(null);
  setupAutoRefresh();
}

document.addEventListener("DOMContentLoaded", init);
