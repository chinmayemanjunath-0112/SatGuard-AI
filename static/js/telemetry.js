/* Satellite Monitoring: live tiles (updated every tick), history chart, min/max/avg, CSV export, simulation controls. */
(function () {
  const P = window.PARAMS;
  const groupColor = { Power: SG.COLORS.green, Thermal: SG.COLORS.orange, Communication: SG.COLORS.cyan, Orbital: SG.COLORS.purple, Attitude: SG.COLORS.yellow };
  const groupIcon = { Power: "bi-lightning-charge", Thermal: "bi-thermometer-half", Communication: "bi-broadcast", Orbital: "bi-globe2", Attitude: "bi-compass" };
  const decimals = { battery_voltage: 2, current_a: 2, solar_voltage: 1, solar_current: 2, velocity_kms: 3, latitude: 2, longitude: 2, roll: 2, pitch: 2, yaw: 2, angular_velocity: 3, altitude_km: 1, orbit_phase_deg: 1, data_rate_kbps: 0 };
  const dp = (k) => (decimals[k] !== undefined ? decimals[k] : 1);
  const sel = { param: document.getElementById("selParam"), range: document.getElementById("selRange") };
  const chart = SG.lineChart(document.getElementById("chMain"), [{ label: "", borderColor: SG.COLORS.cyan, backgroundColor: "rgba(34,211,238,.10)", fill: true, data: [] }]);

  function buildGrid() {
    const groups = {};
    Object.entries(P).forEach(([k, v]) => (groups[v.group] = groups[v.group] || []).push(k));
    document.getElementById("liveGrid").innerHTML = Object.entries(groups).map(([g, keys]) => `
      <div class="col-xl-4 col-md-6"><div class="sg-card h-100" style="border-top:2px solid ${groupColor[g]}"><div class="card-h"><i class="bi ${groupIcon[g]}" style="color:${groupColor[g]}"></i><h6>${g}</h6></div>
      <div class="card-b"><div class="row g-2">${keys.map((k) => `<div class="col-6"><div class="k small text-muted" style="font-size:.68rem">${P[k].label}</div><div class="mono" style="font-size:1.05rem"><span data-live="${k}">—</span> <small class="text-muted">${P[k].unit}</small></div></div>`).join("")}
      ${g === "Communication" ? '<div class="col-6"><div class="k small text-muted" style="font-size:.68rem">Link status</div><div><span class="pill" id="linkPill">—</span></div></div>' : ""}
      ${g === "Power" ? '<div class="col-6"><div class="k small text-muted" style="font-size:.68rem">Illumination</div><div class="mono" id="illum">—</div></div>' : ""}</div></div></div></div>`).join("");
  }
  const linkCls = { CONNECTED: "lvl-ok", DEGRADED: "lvl-warn", LOS: "lvl-info", LOST: "lvl-crit" };

  async function live() {
    try {
      const d = await SG.api("/telemetry/api/latest/?satellite=" + SG.sat);
      const t = d.telemetry;
      const lv = document.getElementById("satLevel"); lv.className = "pill ms-2 " + (SG.levelClass[d.level] || ""); lv.textContent = SG.levelLabel[d.level] + " · health " + Math.round(d.health);
      if (!t) return;
      document.querySelectorAll("[data-live]").forEach((e) => (e.textContent = SG.fmt(t[e.dataset.live], dp(e.dataset.live))));
      const lp = document.getElementById("linkPill"); lp.className = "pill " + (linkCls[t.comm_status] || ""); lp.textContent = t.comm_status + (t.ground_station ? " · " + t.ground_station : "");
      document.getElementById("illum").textContent = t.in_eclipse ? "Eclipse" : "Sunlit";
      document.getElementById("modeText").textContent = t.operating_mode + (t.power_saving ? " · power saving" : "") + (t.payload_active ? " · payload on" : " · payload off") + (t.scenario !== "NOMINAL" ? " · FAULT: " + t.scenario : "");
    } catch (e) { /* pill shows state */ }
  }
  async function history() {
    const k = sel.param.value;
    try {
      const d = await SG.api(`/telemetry/api/history/?satellite=${SG.sat}&parameter=${k}&range=${sel.range.value}`);
      chart.data.datasets[0].label = `${d.label} (${d.unit})`;
      SG.setSeries(chart, d.labels.map((l) => l.slice(11, 19)), d.values);
      const f = (v) => (v === null ? "—" : v.toFixed(dp(k)) + " " + d.unit);
      document.getElementById("sMin").textContent = f(d.stats.min); document.getElementById("sMax").textContent = f(d.stats.max); document.getElementById("sAvg").textContent = f(d.stats.avg);
      document.getElementById("sCount").textContent = d.samples;
      const g = P[k].group; chart.data.datasets[0].borderColor = groupColor[g]; chart.data.datasets[0].backgroundColor = groupColor[g] + "1a";
      document.getElementById("exportAll").href = `/telemetry/export.csv?satellite=${SG.sat}&range=${sel.range.value}`;
    } catch (e) { SG.toast(e.message, "error"); }
  }
  let statsBusy = false;
  async function stats() {
    if (statsBusy) return; statsBusy = true;
    try {
      const d = await SG.api(`/telemetry/api/stats/?satellite=${SG.sat}&range=${sel.range.value}`);
      document.getElementById("statsBody").innerHTML = Object.entries(d.stats).map(([k, s]) => `<tr><td><span class="legend-dot" style="background:${groupColor[s.group]}"></span>${s.group}</td><td>${s.label} <span class="text-muted">(${s.unit})</span></td>
        <td class="text-end mono">${SG.fmt(s.min, dp(k))}</td><td class="text-end mono">${SG.fmt(s.avg, dp(k))}</td><td class="text-end mono">${SG.fmt(s.max, dp(k))}</td>
        <td class="text-end"><button class="btn btn-sm btn-ghost py-0" data-plot="${k}" title="Plot this parameter"><i class="bi bi-graph-up"></i></button></td></tr>`).join("");
    } catch (e) { /* ignore */ } finally { statsBusy = false; }
  }
  document.getElementById("statsBody").addEventListener("click", (e) => { const b = e.target.closest("[data-plot]"); if (b) { sel.param.value = b.dataset.plot; history(); window.scrollTo({ top: 0, behavior: "smooth" }); } });
  sel.param.onchange = history; sel.range.onchange = () => { history(); stats(); };

  // simulation controls (administrator / operator only)
  const tog = document.getElementById("simToggle"), spd = document.getElementById("simSpeed");
  if (tog) {
    spd.value = String(Math.round(SG.state.speed || 20));
    tog.onclick = async () => {
      const running = tog.querySelector("span").textContent === "Stop";
      try { const d = await SG.post("/telemetry/api/sim/", { action: running ? "stop" : "start" }); setBtn(d.running); SG.toast(d.running ? "Simulation started" : "Simulation stopped", "success"); SG.tick(); } catch (e) { SG.toast(e.message, "error"); }
    };
    spd.onchange = async () => { try { await SG.post("/telemetry/api/sim/", { action: "speed", speed: spd.value }); SG.toast("Speed set to " + spd.value + "x", "success"); } catch (e) { SG.toast(e.message, "error"); } };
    function setBtn(r) { tog.className = "btn btn-sm " + (r ? "btn-outline-light" : "btn-primary"); tog.innerHTML = `<i class="bi ${r ? "bi-pause-fill" : "bi-play-fill"}"></i> <span>${r ? "Stop" : "Start"}</span>`; }
  }
  buildGrid(); live(); history(); stats();
  let n = 0;
  SG.onTick((d) => { if (tog && spd && d.speed) spd.value = String(Math.round(d.speed)); live(); if (d.advanced) { history(); if (++n % 5 === 0) stats(); } });
})();
