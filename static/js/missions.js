/* Mission detail + reports hub: metrics KPIs, charts, tables, AI summary, mission comparison. */
(function () {
  const root = document.getElementById("mRoot"); if (!root) return;
  const $ = (id) => document.getElementById(id), C = SG.COLORS;
  const mk = (id, ds, o) => $(id) ? SG.lineChart($(id), ds, o) : null;
  const cA = mk("chA", [{ label: "Battery %", borderColor: C.green, data: [] }, { label: "Health", borderColor: C.cyan, data: [] }], { y: { min: 0, max: 100 } });
  const cB = mk("chB", [{ label: "Internal °C", borderColor: C.orange, data: [] }, { label: "Battery °C", borderColor: C.yellow, data: [] }]);
  const cC = mk("chC", [{ label: "Consumption W", borderColor: C.red, data: [] }, { label: "Solar W", borderColor: C.blue, data: [] }]);
  const cD = mk("chD", [{ label: "Signal dBm", borderColor: C.purple, data: [], spanGaps: false }]);
  const f = (v, d = 1, u = "") => SG.fmt(v, d, u), kpi = (l, v, s) => `<div class="col-6 col-md-3 col-xl-2"><div class="sg-card stat"><div class="l">${l}</div><div class="v">${v}</div>${s ? `<div class="small text-muted">${s}</div>` : ""}</div></div>`;
  const time = (t) => SG.esc(String(t).slice(5, 16).replace("T", " "));

  function render(m) {
    $("mKpis").innerHTML = m.samples ? kpi("Samples", m.samples, f(m.hours, 1, " h")) + kpi("Avg health", f(m.health.avg, 0), "min " + f(m.health.min, 0)) + kpi("Battery avg", f(m.battery.avg_pct, 0, " %"), "min " + f(m.battery.min_pct, 0, " %"))
      + kpi("Avg power", f(m.power.avg_w, 1, " W"), "peak " + f(m.power.max_w, 1, " W")) + kpi("Max temp", f(m.thermal.max_internal, 1, " °C"), "battery " + f(m.thermal.max_battery, 1, " °C"))
      + kpi("Contact", f(m.comm.contact_pct, 0, " %"), "SNR " + f(m.comm.avg_snr_db, 1, " dB")) + kpi("Anomalies", m.anomalies.count, f(m.anomalies.pct, 1, " % of samples"))
      + kpi("Alerts", m.alerts.critical + m.alerts.warning, m.alerts.critical + " critical · " + m.alerts.warning + " warning") + kpi("Commands", m.commands.total, m.commands.success + " ok · " + m.commands.rejected + " rejected")
      : '<div class="col-12"><div class="sg-card"><div class="card-b empty">No telemetry stored for this period. Choose another window or start the simulation.</div></div></div>';
    const s = m.series || { labels: [] }, lb = (a) => a.map((l) => l.slice(5, 16).replace("T", " "));
    if (cA) { cA.data.datasets[1].data = []; SG.setSeries(cA, lb(s.labels), s.battery_pct);
      // health series has its own time base: align onto the same axis by nearest index
      const hv = s.labels.map((l) => { const i = (s.health_labels || []).findIndex((x) => x >= l); return i < 0 ? null : s.health[i]; }); cA.data.datasets[1].data = hv; cA.update("none"); }
    if (cB) SG.setSeries(cB, lb(s.labels), s.temp_internal, s.temp_battery);
    if (cC) SG.setSeries(cC, lb(s.labels), s.power_w, s.solar_w);
    if (cD) SG.setSeries(cD, lb(s.labels), s.signal_dbm);
    $("mCmds").innerHTML = m.commands.list.length ? m.commands.list.map((c) => `<tr><td class="mono small">${time(c.time)}</td><td>${SG.esc(c.command)}</td><td><span class="pill st-${c.status}">${c.status}</span></td><td>${SG.esc(c.operator)}</td></tr>`).join("") : '<tr><td colspan="4" class="text-muted">No commands in this period.</td></tr>';
    $("mAlerts").innerHTML = m.alerts.list.length ? m.alerts.list.map((a) => `<tr><td class="mono small">${time(a.time)}</td><td><span class="pill ${SG.sevClass[a.severity] || ""}">${a.severity}</span></td><td class="small">${SG.esc(a.title)}</td><td class="small">${SG.esc(a.status)}</td></tr>`).join("") : '<tr><td colspan="4" class="text-muted">No alerts in this period.</td></tr>';
  }
  async function load() {
    let url = root.dataset.url;
    if ($("repForm")) { url += (url.includes("?") ? "&" : "?") + new URLSearchParams(new FormData($("repForm"))).toString(); }
    try { const d = await SG.api(url); render(d.metrics); }
    catch (e) { $("mKpis").innerHTML = `<div class="col-12"><div class="sg-card"><div class="card-b empty">${SG.esc(e.message)}</div></div></div>`; }
  }
  load();

  // ---- reports: export links follow the form
  if ($("repForm")) {
    const upd = () => { const q = new URLSearchParams(new FormData($("repForm"))).toString(); $("lnkCsv").href = "/missions/reports/export.csv?" + q; $("lnkPdf").href = "/missions/reports/export.pdf?" + q; };
    $("repForm").addEventListener("change", upd); upd();
    $("btnCmp").addEventListener("click", async () => {
      const out = $("cmpOut"); out.innerHTML = '<span class="spinner-border spinner-border-sm"></span>';
      try {
        const d = await SG.api(`/missions/reports/compare/?a=${$("cmpA").value}&b=${$("cmpB").value}`), [a, b] = d.missions;
        const rows = [["Satellite", "satellite", 0], ["Samples", "samples", 0], ["Duration (h)", "hours", 1], ["Avg power (W)", "avg_power_w", 1], ["Avg battery (%)", "avg_battery_pct", 0], ["Min battery (%)", "min_battery_pct", 0],
          ["Max temperature (°C)", "max_temp_c", 1], ["Contact (%)", "contact_pct", 1], ["Avg health", "avg_health", 0], ["Anomalies", "anomalies", 0], ["Commands", "commands", 0], ["Critical alerts", "critical_alerts", 0], ["Warning alerts", "warning_alerts", 0]];
        const cell = (v, d) => (typeof v === "number" ? v.toFixed(d) : v === null || v === undefined ? "—" : SG.esc(v));
        out.innerHTML = `<table class="table table-sg mb-0"><thead><tr><th>Metric</th><th>${SG.esc(a.code)}</th><th>${SG.esc(b.code)}</th></tr></thead><tbody>${rows.map(([l, k, d]) => `<tr><td>${l}</td><td class="mono">${cell(a[k], d)}</td><td class="mono">${cell(b[k], d)}</td></tr>`).join("")}</tbody></table>`;
      } catch (e) { out.innerHTML = `<div class="text-danger small">${SG.esc(e.message)}</div>`; }
    });
  }
  // ---- mission detail: AI summary
  if ($("btnSum")) $("btnSum").addEventListener("click", async () => {
    const b = $("btnSum"); b.disabled = true; b.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Generating…';
    try { const d = await SG.api(root.dataset.summaryUrl); $("sumText").textContent = d.summary; $("sumText").style.whiteSpace = "pre-wrap";
      $("sumSrc").innerHTML = d.source === "llm" ? '<span class="src-tag src-llm">LLM</span>' : '<span class="src-tag src-demo">DEMO SUMMARY</span>'; }
    catch (e) { SG.toast(e.message, "danger"); }
    b.disabled = false; b.innerHTML = '<i class="bi bi-magic"></i> Regenerate';
  });
})();
