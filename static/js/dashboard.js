/* Mission dashboard: renders satellite cards, charts and activity lists from /dashboard/api/overview/. */
(function () {
  const palette = [SG.COLORS.cyan, SG.COLORS.purple, SG.COLORS.green, SG.COLORS.orange, SG.COLORS.blue, SG.COLORS.yellow];
  const battery = SG.lineChart(document.getElementById("chBattery"), [], { y: { min: 0, max: 100, title: { display: true, text: "%" } } });
  const health = new Chart(document.getElementById("chHealth"), { type: "bar", data: { labels: [], datasets: [{ data: [], backgroundColor: [], borderRadius: 5 }] },
    options: { indexAxis: "y", responsive: true, maintainAspectRatio: false, scales: { x: { min: 0, max: 100 }, y: { grid: { display: false } } }, plugins: { legend: { display: false } } } });
  const lvlColor = { NORMAL: "#22c55e", STANDBY: "#22d3ee", WARNING: "#facc15", CRITICAL_WARNING: "#fb923c", CRITICAL: "#ef4444", OFFLINE: "#6b7280" };

  function card(c) {
    const off = c.level === "OFFLINE", cls = SG.levelClass[c.level] || "lvl-off";
    return `<div class="col-sm-6 col-xl-4 col-xxl-2"><a class="sg-card sat-card ${cls}" href="/satellites/${c.pk}/">
      <div class="d-flex justify-content-between align-items-start"><div><div class="nm">${SG.esc(c.name)}</div><div class="id">${SG.esc(c.satellite_id)}</div></div>
      <span class="pill"><span class="dot ${off ? "" : "pulse"}"></span>${SG.levelLabel[c.level]}</span></div>
      <div class="d-flex align-items-center gap-3 mt-3"><div class="health-ring" style="--p:${c.health ?? 0}">${c.health === null ? "—" : Math.round(c.health)}</div>
        <div class="flex-grow-1"><div class="k small text-muted text-uppercase" style="font-size:.64rem;letter-spacing:.8px">Battery</div><div class="bar mt-1 mb-1"><i style="width:${c.battery_pct ?? 0}%"></i></div>
        <div class="mono small">${SG.fmt(c.battery_pct, 0, " %")}</div></div></div>
      <div class="kv"><div><div class="k">Temperature</div><div class="val">${SG.fmt(c.temp_internal, 1, " °C")}</div></div><div><div class="k">Signal</div><div class="val">${SG.fmt(c.signal_dbm, 0, " dBm")}</div></div>
      <div><div class="k">Altitude</div><div class="val">${SG.fmt(c.altitude_km, 0, " km")}</div></div><div><div class="k">Mode / link</div><div class="val" style="font-size:.78rem">${off ? "OFFLINE" : c.mode + " · " + (c.comm_status || "—")}</div></div></div>
      ${c.open_alerts ? `<div class="mt-2 small text-warning"><i class="bi bi-bell-fill"></i> ${c.open_alerts} open alert(s)</div>` : ""}</a></div>`;
  }
  const row = (inner, href) => `<a class="d-flex gap-2 px-3 py-2 border-bottom text-decoration-none text-reset" style="border-color:var(--border)!important" ${href ? `href="${href}"` : ""}>${inner}</a>`;
  const empty = (t) => `<div class="empty small">${t}</div>`;

  function render(d) {
    const s = d.stats;
    const set = (k, v) => { const e = document.getElementById("st-" + k); if (e) e.textContent = v; };
    ["total", "active", "standby", "warning", "offline", "active_missions", "active_alerts"].forEach((k) => set(k, s[k]));
    set("fleet_health", s.fleet_health === null ? "—" : Math.round(s.fleet_health) + "%");
    document.getElementById("satCards").innerHTML = d.cards.length ? d.cards.map(card).join("") : '<div class="col-12">' + empty("No satellites yet. Run <code>python manage.py seed_demo_data</code> or add one in Settings.") + "</div>";
    // battery chart: align all series on the longest label set
    const names = Object.keys(d.series);
    const longest = names.reduce((a, n) => (d.series[n].labels.length > a.length ? d.series[n].labels : a), []);
    battery.data.labels = longest;
    battery.data.datasets = names.map((n, i) => ({ label: n, data: d.series[n].battery, borderColor: palette[i % palette.length], borderWidth: 1.6, pointRadius: 0, tension: 0.25 }));
    battery.update("none");
    const online = d.cards.filter((c) => c.health !== null);
    health.data.labels = online.map((c) => c.satellite_id.replace("ECE-", ""));
    health.data.datasets[0].data = online.map((c) => c.health);
    health.data.datasets[0].backgroundColor = online.map((c) => lvlColor[c.level]);
    health.update("none");
    const a = d.activity;
    document.getElementById("anomList").innerHTML = a.anomalies.length ? a.anomalies.map((x) => `<div class="d-flex justify-content-between py-1 border-bottom" style="border-color:var(--border)!important"><span><b>${x.satellite}</b> <span class="text-muted">${x.subsystem || ""}</span><br><span class="text-muted">${x.parameter ? x.parameter.replace(/_/g, " ") : ""}</span></span><span class="text-end mono">${x.score.toFixed(2)}<br><span class="text-muted">${SG.ago(x.time)}</span></span></div>`).join("") : empty("No anomalies detected");
    document.getElementById("alertList").innerHTML = a.alerts.length ? a.alerts.map((x) => row(`<span class="dot ${SG.sevClass[x.severity]} mt-1 pulse"></span><div><div class="small text-white">${SG.esc(x.title)}</div><div class="small text-muted">${x.satellite} · ${x.status.toLowerCase()} · ${SG.ago(x.time)}</div></div>`, `/alerts/${x.id}/`)).join("") : empty('<i class="bi bi-check-circle text-success"></i> All clear');
    document.getElementById("cmdList").innerHTML = a.commands.length ? a.commands.map((x) => row(`<span class="pill st-${x.status}">${x.status}</span><div><div class="small text-white">${SG.esc(x.command)}</div><div class="small text-muted">${x.satellite} · ${SG.esc(x.operator)} · ${SG.ago(x.time)}</div></div>`)).join("") : empty("No commands yet");
    document.getElementById("missionList").innerHTML = a.missions.map((x) => row(`<span class="pill st-${x.status}">${x.status}</span><div><div class="small text-white">${SG.esc(x.code)} · ${SG.esc(x.name)}</div><div class="small text-muted">${x.satellite}</div></div>`, `/missions/${x.id}/`)).join("") +
      a.events.slice(0, 3).map((e) => row(`<i class="bi bi-lightning text-info"></i><div class="small text-muted">${SG.esc(e.message)}<br>${SG.ago(e.timestamp)}</div>`)).join("") || empty("No missions");
  }
  async function load() { try { render(await SG.api("/dashboard/api/overview/")); } catch (e) { /* connection pill already shows state */ } }
  render(JSON.parse(document.getElementById("initialData").textContent));
  SG.onTick(load);
})();
