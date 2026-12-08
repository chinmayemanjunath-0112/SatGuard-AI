/* Ground station page: polar antenna plot, 2D ground track map, link status, passes and logs. */
(function () {
  const root = document.getElementById("gsRoot"), $ = (id) => document.getElementById(id);
  let sat = root.dataset.sat, station = root.dataset.station;
  $("selStation").addEventListener("change", (e) => { location.search = `?station=${e.target.value}&satellite=${sat}`; });
  const hhmm = (iso) => iso.slice(11, 16) + " UTC", dur = (s) => `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, "0")}s`;
  const pillCls = { CONNECTED: "lvl-ok", DEGRADED: "lvl-warn", LOS: "lvl-info", LOST: "lvl-crit", UNKNOWN: "lvl-info" };

  function polar(d) {
    const cv = $("polar"), c = cv.getContext("2d"), W = cv.width, R = W / 2 - 24, cx = W / 2, cy = W / 2;
    c.clearRect(0, 0, W, W); c.strokeStyle = "#2a2f39"; c.fillStyle = "#6b7280"; c.font = "10px monospace"; c.lineWidth = 1;
    [0, 30, 60].forEach((el) => { c.beginPath(); c.arc(cx, cy, R * (1 - el / 90), 0, 7); c.stroke(); c.fillText(el + "°", cx + 3, cy - R * (1 - el / 90) + 10); });
    c.beginPath(); c.moveTo(cx - R, cy); c.lineTo(cx + R, cy); c.moveTo(cx, cy - R); c.lineTo(cx, cy + R); c.stroke();
    [["N", 0], ["E", 90], ["S", 180], ["W", 270]].forEach(([t, a]) => { const x = cx + (R + 12) * Math.sin((a * Math.PI) / 180), y = cy - (R + 12) * Math.cos((a * Math.PI) / 180); c.fillStyle = "#cbd5e1"; c.fillText(t, x - 3, y + 4); });
    const xy = (az, el) => [cx + R * (1 - Math.max(el, 0) / 90) * Math.sin((az * Math.PI) / 180), cy - R * (1 - Math.max(el, 0) / 90) * Math.cos((az * Math.PI) / 180)];
    const p = d.passes.find((q) => q.track && q.track.length && new Date(q.aos) <= new Date(d.sim_clock) && new Date(d.sim_clock) <= new Date(q.los)) || d.passes[0];
    if (p && p.track.length) { c.strokeStyle = "rgba(34,211,238,.6)"; c.setLineDash([4, 3]); c.beginPath(); p.track.forEach((t, i) => { const [x, y] = xy(t[0], t[1]); i ? c.lineTo(x, y) : c.moveTo(x, y); }); c.stroke(); c.setLineDash([]); }
    if (d.above_horizon) { const [x, y] = xy(d.azimuth, d.elevation); c.fillStyle = d.visible ? "#22c55e" : "#facc15"; c.beginPath(); c.arc(x, y, 6, 0, 7); c.fill(); c.strokeStyle = "#000"; c.stroke(); }
    else { c.fillStyle = "#6b7280"; c.fillText("below horizon", cx - 32, cy + 4); }
  }
  function map(d) {
    const sats = d.sub_lat !== null ? [{ lat: d.sub_lat, lon: d.sub_lon, label: d.satellite, color: "#22d3ee", r: 5 }] : [];
    const p = d.passes[0]; const track = p && p.track ? [] : [];
    SGMap.draw($("gsMap"), { sats, stations: d.stations.map((s) => ({ lat: s.lat, lon: s.lon, label: s.code, color: s.code === d.station.code ? "#facc15" : "#9ca3af" })),
      footprints: sats.length ? [{ lat: sats[0].lat, lon: sats[0].lon, radiusDeg: 22, color: "rgba(34,211,238,.7)" }] : [], tracks: track });
  }
  const row = (k, v) => `<div class="d-flex justify-content-between py-1 border-bottom" style="border-color:var(--border)!important"><span class="text-muted">${k}</span><span class="mono">${v}</span></div>`;
  async function status() {
    try {
      const d = await SG.api(`/ground-station/api/status/?satellite=${sat}&station=${station}`);
      $("simClock").textContent = "Sim clock " + d.sim_clock.slice(0, 19).replace("T", " ") + " UTC";
      $("gAz").textContent = d.azimuth + "°"; $("gEl").textContent = d.elevation + "°"; $("gRg").textContent = Math.round(d.range_km) + " km";
      $("gPill").className = "ms-auto pill " + (pillCls[d.comm_status] || ""); $("gPill").textContent = d.comm_status;
      $("gStatus").innerHTML = row("Satellite", SG.esc(d.satellite + " · " + d.sat_name)) + row("Station", SG.esc(d.station.code)) + row("In contact", d.in_contact ? "Yes" : "No")
        + row("Downlink", d.downlink) + row("Uplink", d.uplink) + row("Data rate", SG.fmt(d.data_rate_kbps, 0, " kbps")) + row("Signal (measured)", SG.fmt(d.signal_dbm, 1, " dBm"))
        + row("Signal (expected)", SG.fmt(d.expected_dbm, 1, " dBm")) + row("SNR", SG.fmt(d.snr_db, 1, " dB")) + row("Min elevation", d.station.min_el + "°");
      const w = d.current_window, n = d.next_window;
      $("gWin").innerHTML = (w ? `<div class="mb-3"><span class="pill lvl-ok">IN WINDOW</span><div class="mt-2 mono">${hhmm(w.aos)} → ${hhmm(w.los)}</div><div class="text-muted">Max elevation ${w.max_el}°</div></div>` : '<div class="mb-3 text-muted">No active communication window.</div>')
        + (n ? `<div class="small text-muted text-uppercase" style="font-size:.62rem;letter-spacing:1px">Next window</div><div class="mono">${hhmm(n.aos)} → ${hhmm(n.los)}</div><div class="text-muted">In ${dur(n.in_s)} · duration ${dur(n.duration_s)} · max el ${n.max_el}°</div>` : '<div class="text-muted">No pass in the next 24 simulated hours.</div>');
      $("gPasses").innerHTML = d.passes.length ? d.passes.map((p) => `<tr><td class="mono">${hhmm(p.aos)}</td><td>${dur(p.duration_s)}</td><td>${p.max_el}°</td></tr>`).join("") : '<tr><td colspan="3" class="text-muted">No passes predicted.</td></tr>';
      polar(d); map(d);
    } catch (e) { $("gStatus").innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; }
  }
  async function logs() {
    try {
      const d = await SG.api(`/ground-station/api/logs/?satellite=${sat}&station=${station}`);
      $("gLogs").innerHTML = d.logs.length ? d.logs.map((l) => `<tr><td class="mono small">${SG.esc(String(l.timestamp).slice(0, 19).replace("T", " "))}</td><td>${SG.esc(l.satellite_id)}</td><td>${SG.esc(l.station_code)}</td>
        <td><span class="pill ${l.event === "AOS" ? "lvl-ok" : "lvl-info"}">${SG.esc(l.event)}</span></td><td class="mono">${SG.fmt(l.elevation_deg, 1, "°")}</td><td class="mono">${SG.fmt(l.signal_dbm, 1, " dBm")}</td><td class="small">${SG.esc(l.message)}</td></tr>`).join("")
        : '<tr><td colspan="7" class="text-muted">No communication events recorded yet.</td></tr>';
    } catch (e) { $("gLogs").innerHTML = `<tr><td colspan="7" class="text-muted">${SG.esc(e.message)}</td></tr>`; }
  }
  status(); logs(); let n = 0; SG.onTick(() => { status(); if (++n % 3 === 0) logs(); }); addEventListener("resize", status);
})();
