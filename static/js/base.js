/* SatGuard AI - shared client helpers.
   - SG.api(): fetch wrapper with CSRF + JSON error handling
   - SG.toast(): notifications
   - SG.onTick(fn): run fn after every simulation tick (pages refresh their own data)
   - A single ticker POSTs /telemetry/api/tick/ every few seconds: that is what advances the simulation. */
(function () {
  const SG = (window.SG = window.SG || {});
  SG.csrf = document.querySelector('meta[name="csrf-token"]').content;
  SG.sat = document.body.dataset.sat || "";
  SG.tickMs = 3000;
  const listeners = [];
  SG.onTick = (fn) => listeners.push(fn);

  SG.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  SG.fmt = (v, d = 1, unit = "") => (v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(d) + unit);
  SG.time = (iso, secs = true) => { if (!iso) return "—"; const d = new Date(iso); return d.toISOString().slice(5, 10) + " " + d.toISOString().slice(11, secs ? 19 : 16); };
  SG.ago = (iso) => { const s = (Date.now() - new Date(iso)) / 1000; if (s < 90) return Math.max(0, Math.round(s)) + "s ago"; if (s < 5400) return Math.round(s / 60) + "m ago"; if (s < 129600) return Math.round(s / 3600) + "h ago"; return Math.round(s / 86400) + "d ago"; };
  SG.levelClass = { NORMAL: "lvl-ok", STANDBY: "lvl-standby", WARNING: "lvl-warn", CRITICAL_WARNING: "lvl-crit-warn", CRITICAL: "lvl-crit", OFFLINE: "lvl-off" };
  SG.levelLabel = { NORMAL: "Nominal", STANDBY: "Standby", WARNING: "Warning", CRITICAL_WARNING: "Critical warning", CRITICAL: "Critical", OFFLINE: "Offline" };
  SG.sevClass = { CRITICAL: "lvl-crit", WARNING: "lvl-warn", INFO: "lvl-info" };

  SG.api = async function (url, opts = {}) {
    const o = { credentials: "same-origin", headers: { "X-Requested-With": "fetch", Accept: "application/json" }, ...opts };
    if (o.method && o.method !== "GET") o.headers["X-CSRFToken"] = SG.csrf;
    if (o.body && !(o.body instanceof FormData) && typeof o.body === "object") { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.body); }
    let res;
    try { res = await fetch(url, o); } catch (e) { throw new Error("Network error: the server is not reachable."); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* non JSON */ }
    if (!res.ok || (data && data.ok === false && !opts.allowFail)) {
      const msg = (data && (data.message || data.error)) || `Request failed (${res.status})`;
      const err = new Error(msg); err.status = res.status; err.data = data; throw err;
    }
    return data;
  };
  SG.post = (url, obj) => { const fd = new FormData(); Object.entries(obj || {}).forEach(([k, v]) => fd.append(k, v)); return SG.api(url, { method: "POST", body: fd }); };

  SG.toast = function (msg, level = "info", ms = 4500) {
    const cls = { success: "lvl-ok", error: "lvl-crit", warning: "lvl-warn", info: "lvl-info" }[level] || "lvl-info";
    const el = document.createElement("div"); el.className = `sg-toast ${cls}`;
    el.innerHTML = `<div class="small">${SG.esc(msg)}</div>`;
    document.getElementById("toasts").appendChild(el);
    setTimeout(() => el.remove(), ms);
  };

  // ---- clock ----
  function clock() {
    const d = new Date();
    document.getElementById("utcClock").textContent = d.toISOString().slice(11, 19) + " UTC";
    document.getElementById("utcDate").textContent = d.toUTCString().slice(0, 16) + " · " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) + " local";
  }
  clock(); setInterval(clock, 1000);

  // ---- sidebar (mobile) ----
  const tg = document.getElementById("sidebarToggle");
  if (tg) tg.onclick = () => document.getElementById("sidebar").classList.toggle("open");

  // ---- connection pill + badges ----
  function setConn(kind, text, title) {
    const p = document.getElementById("connPill"); if (!p) return;
    p.classList.toggle("paused", kind === "paused"); p.classList.toggle("down", kind === "down");
    document.getElementById("connText").textContent = text; if (title) p.title = title;
  }
  function setBadges(n) {
    ["notifBadge", "sideAlertCount"].forEach((id) => { const b = document.getElementById(id); if (b) { b.hidden = !n; b.textContent = n; } });
  }
  SG.state = { running: document.body.dataset.simRunning === "1", speed: 0 };

  let busy = false, lastOpen = null;
  async function tick() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const d = await SG.api(document.body.dataset.tickUrl, { method: "POST" });
      SG.state = d;
      setConn(d.running ? "live" : "paused", d.running ? `Live · ${Math.round(d.speed)}x` : "Sim paused", "Simulation clock " + d.sim_clock);
      setBadges(d.open_alerts);
      if (lastOpen !== null && d.critical_alerts > (SG.lastCritical || 0)) SG.toast("New critical alert raised — check the Alerts page.", "error");
      SG.lastCritical = d.critical_alerts; lastOpen = d.open_alerts;
      listeners.forEach((fn) => { try { fn(d); } catch (e) { console.error(e); } });
    } catch (e) {
      if (e.status === 503) setConn("down", "DB offline", e.message); else setConn("down", "Disconnected", e.message);
    } finally { busy = false; }
  }
  SG.tick = tick;
  setTimeout(tick, 400); setInterval(tick, SG.tickMs);

  // ---- notifications dropdown ----
  async function loadNotifs() {
    const box = document.getElementById("notifList");
    try {
      const d = await SG.api(document.body.dataset.alertsUrl);
      setBadges(d.open);
      box.innerHTML = d.latest.length ? d.latest.map((a) => `<a class="notif-item text-decoration-none" href="/alerts/${a.id}/">
        <span class="dot ${SG.sevClass[a.severity]} mt-1"></span><div class="flex-grow-1"><div class="small text-white">${SG.esc(a.title)}</div>
        <div class="small text-muted">${SG.esc(a.satellite)} · ${a.status.toLowerCase()} · ${SG.ago(a.time)}</div></div></a>`).join("")
        : '<div class="empty small"><i class="bi bi-check-circle text-success"></i><br>No active alerts</div>';
    } catch (e) { box.innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; }
  }
  document.querySelector('[aria-label="Notifications"]').addEventListener("click", loadNotifs);
  loadNotifs();

  // ---- chart defaults (dark theme) ----
  if (window.Chart) {
    Chart.defaults.color = "#8b93a1"; Chart.defaults.borderColor = "rgba(255,255,255,.06)";
    Chart.defaults.font.family = '"Segoe UI", system-ui, sans-serif'; Chart.defaults.font.size = 11;
    Chart.defaults.plugins.legend.labels.boxWidth = 10; Chart.defaults.animation.duration = 350;
    Chart.defaults.plugins.tooltip.backgroundColor = "#0d0f12"; Chart.defaults.plugins.tooltip.borderColor = "#292d35"; Chart.defaults.plugins.tooltip.borderWidth = 1;
  }
  SG.COLORS = { blue: "#3b82f6", cyan: "#22d3ee", purple: "#a78bfa", green: "#22c55e", orange: "#fb923c", yellow: "#facc15", red: "#ef4444", grey: "#6b7280" };
  SG.lineChart = function (canvas, datasets, opts = {}) {
    return new Chart(canvas, {
      type: "line", data: { labels: [], datasets: datasets.map((d) => ({ borderWidth: 1.6, pointRadius: 0, tension: 0.25, fill: false, spanGaps: true, ...d })) },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 7, maxRotation: 0 }, grid: { display: false } }, y: { grace: "8%", ...(opts.y || {}) }, ...(opts.scales || {}) },
        plugins: { legend: { display: datasets.length > 1 }, ...(opts.plugins || {}) }, ...(opts.chart || {}) },
    });
  };
  SG.setSeries = (chart, labels, ...series) => { chart.data.labels = labels; series.forEach((s, i) => (chart.data.datasets[i].data = s)); chart.update("none"); };
})();
