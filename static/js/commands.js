/* Command Center: confirmation dialog -> POST /commands/api/execute/ -> feedback + live state refresh. */
(function () {
  const panel = document.getElementById("statePanel"), satPk = panel.dataset.sat;
  const modalEl = document.getElementById("confirmModal"), modal = new bootstrap.Modal(modalEl);
  let pending = null;
  const pillCls = { ONLINE: "lvl-ok", DEGRADED: "lvl-warn", RESTARTING: "lvl-warn", OFFLINE: "lvl-off" };

  async function state() {
    try {
      const [s, t] = await Promise.all([SG.api("/commands/api/state/" + satPk + "/"), SG.api("/telemetry/api/latest/?satellite=" + panel.dataset.sid)]);
      const d = t.telemetry || {};
      const row = (k, v) => `<div class="d-flex justify-content-between py-1 border-bottom" style="border-color:var(--border)!important"><span class="text-muted">${k}</span><span class="mono">${v}</span></div>`;
      const on = (b, y = "ON", n = "OFF") => `<span class="pill ${b ? "lvl-ok" : "lvl-off"}">${b ? y : n}</span>`;
      panel.innerHTML = row("Operating mode", `<span class="pill ${s.mode === "SAFE" ? "lvl-warn" : "lvl-ok"}">${s.mode}</span>`) + row("Payload", on(s.payload, "ACTIVE", "INACTIVE")) + row("Power saving", on(s.power_saving)) +
        row("Link", d.comm_status || "—") + row("Battery", SG.fmt(d.battery_pct, 0, " %")) + row("Temperature", SG.fmt(d.temp_internal, 1, " °C")) +
        row("Simulated fault", s.scenario === "NOMINAL" ? "none" : `<span class="text-warning">${s.scenario}</span>`) +
        `<div class="small text-muted text-uppercase mt-3 mb-1" style="font-size:.64rem;letter-spacing:1px">Subsystems</div>` + Object.entries(s.subsystems).map(([k, v]) => row(k, `<span class="pill ${pillCls[v] || ""}">${v}</span>`)).join("");
    } catch (e) { panel.innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; }
  }
  document.querySelectorAll(".cmd-btn").forEach((b) => b.addEventListener("click", () => {
    pending = b.dataset.cmd;
    document.getElementById("cmLabel").textContent = b.dataset.label; document.getElementById("cmDesc").textContent = b.dataset.desc;
    document.getElementById("cmWarn").classList.toggle("d-none", b.dataset.danger !== "1");
    modal.show();
  }));
  document.getElementById("cmGo").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget, sp = btn.querySelector(".spinner-border"); btn.disabled = true; sp.classList.remove("d-none");
    try {
      const d = await SG.post("/commands/api/execute/", { satellite: satPk, command: pending });
      SG.toast(d.message, d.ok ? "success" : "warning", 6000);
    } catch (e) { SG.toast(e.status === 403 ? "Permission denied: your role cannot send commands." : e.message, "error", 6000); }
    finally { btn.disabled = false; sp.classList.add("d-none"); modal.hide(); state(); refreshHistory(); }
  });
  async function refreshHistory() {
    try {
      const d = await SG.api("/commands/api/history/" + location.search);
      if (new URLSearchParams(location.search).get("page") > 1) return;     // keep paginated views stable
      document.getElementById("histBody").innerHTML = d.commands.length ? d.commands.map((c) => `<tr><td class="mono small">${SG.time(c.issued_at)}</td><td class="mono">${c.satellite}</td><td>${SG.esc(c.command)}</td><td>${SG.esc(c.operator)}</td><td><span class="pill st-${c.status}">${c.status}</span></td><td class="mono small">${c.executed_at ? SG.time(c.executed_at).slice(6) : "—"}</td><td class="small">${SG.esc(c.result)}</td></tr>`).join("") : '<tr><td colspan="7" class="empty">No commands match.</td></tr>';
    } catch (e) { /* ignore */ }
  }
  state(); SG.onTick(state);
})();
