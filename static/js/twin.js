/* Digital twin: poll /digital-twin/api/state/, recolour SVG parts, show per-subsystem readings, quick commands. */
(function () {
  const root = document.getElementById("twRoot"); if (!root) return;
  const $ = (id) => document.getElementById(id), pk = root.dataset.pk;
  let state = null, selected = "POWER";
  const cls = { ok: "glow-ok", warn: "glow-warn", crit: "glow-crit", off: "glow-off" };
  const lvlPill = { ok: "lvl-ok", warn: "lvl-warn", crit: "lvl-crit", off: "lvl-info" };
  const names = { POWER: "Power (EPS)", THERMAL: "Thermal control", COMM: "Communication", ADCS: "Attitude control", PAYLOAD: "Payload", OBC: "On-board computer" };

  function paint() {
    const s = state; if (!s) return;
    $("twName").textContent = s.satellite;
    const lv = $("twLevel"); lv.className = "pill " + (SG.levelClass[s.level] || ""); lv.textContent = SG.levelLabel[s.level] + " · health " + Math.round(s.health);
    $("twMode").textContent = s.mode + (s.power_saving ? " · power saving" : "") + (s.scenario !== "NOMINAL" ? " · FAULT " + s.scenario : "");
    document.querySelectorAll(".twin-svg .part").forEach((p) => { const sub = s.subsystems[p.dataset.sub]; p.setAttribute("class", "part " + (sub ? cls[sub.level] : "glow-off") + (p.dataset.sub === selected ? " sel" : "")); p.style.strokeWidth = p.dataset.sub === selected ? 3 : 1.5; });
    const link = s.comm_status === "CONNECTED" || s.comm_status === "DEGRADED"; $("beam").setAttribute("opacity", link ? 1 : 0);
    const bat = s.subsystems.POWER.readings[0][1]; $("twBat").textContent = "Battery " + bat + (s.in_eclipse ? " · eclipse" : " · sunlit");
    $("ledBat").setAttribute("fill", { ok: "#22c55e", warn: "#facc15", crit: "#ef4444", off: "#6b7280" }[s.subsystems.POWER.level]);
    $("twTiles").innerHTML = Object.entries(s.subsystems).map(([k, v]) => `<div class="col-4 col-md-2"><div class="sub-tile ${k === selected ? "sel" : ""}" data-sub="${k}" style="--lvl:var(--${{ ok: "green", warn: "yellow", crit: "red", off: "grey" }[v.level]})"><div class="small">${k}</div><div class="small text-muted">${SG.esc(v.status)}</div></div></div>`).join("");
    detail(); cmds();
  }
  function detail() {
    const v = state.subsystems[selected]; $("selTitle").textContent = names[selected] || selected;
    $("selPill").className = "ms-auto pill " + lvlPill[v.level]; $("selPill").textContent = v.status;
    $("selBody").innerHTML = (v.score !== undefined && selected !== "PAYLOAD" && selected !== "OBC" ? `<div class="mb-2">Health score <b class="mono">${Math.round(v.score)}</b>/100</div>` : "")
      + v.readings.map(([k, x]) => `<div class="d-flex justify-content-between py-1 border-bottom" style="border-color:var(--border)!important"><span class="text-muted">${SG.esc(k)}</span><span class="mono">${SG.esc(x)}</span></div>`).join("")
      + (v.alerts.length ? `<div class="mt-2">${v.alerts.map((a) => `<div class="text-danger"><i class="bi bi-exclamation-triangle"></i> ${SG.esc(a)}</div>`).join("")}</div>` : "")
      + (state.anomaly.flag ? `<div class="mt-2 small" style="color:var(--orange)"><i class="bi bi-cpu"></i> ML anomaly flag active (score ${Number(state.anomaly.score).toFixed(2)}).</div>` : "");
  }
  const holder = $("twCmds");
  function cmds() {
    if (!holder || !state) return; const s = state, safe = s.mode === "SAFE";
    const list = [[safe ? "EXIT_SAFE_MODE" : "ENTER_SAFE_MODE", safe ? "Exit safe mode" : "Enter safe mode", safe ? "bi-shield-check" : "bi-shield-exclamation", !safe],
      [s.payload_active ? "DEACTIVATE_PAYLOAD" : "ACTIVATE_PAYLOAD", s.payload_active ? "Payload off" : "Payload on", "bi-camera", false],
      [s.power_saving ? "DISABLE_POWER_SAVING" : "ENABLE_POWER_SAVING", s.power_saving ? "Disable power saving" : "Enable power saving", "bi-battery-charging", false],
      ["RESTART_POWER", "Restart power", "bi-lightning-charge", true], ["RESTART_COMM", "Restart comm", "bi-reception-4", true], ["REBOOT", "Reboot satellite", "bi-arrow-repeat", true]];
    const sig = list.map((x) => x[0]).join(); if (holder.dataset.sig === sig) return; holder.dataset.sig = sig;
    holder.innerHTML = list.map(([t, l, i, d]) => `<button class="btn btn-sm ${d ? "btn-outline-danger" : "btn-ghost"} text-start" data-cmd="${t}" data-danger="${d ? 1 : 0}"><i class="bi ${i}"></i> ${l}</button>`).join("");
  }
  if (holder) holder.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-cmd]"); if (!b) return;
    if (b.dataset.danger === "1" && !confirm("Send " + b.dataset.cmd.replace(/_/g, " ") + " to the simulated satellite?")) return;
    b.disabled = true;
    try { const d = await SG.post("/commands/api/execute/", { satellite: pk, command: b.dataset.cmd }); SG.toast(d.message, "success"); }
    catch (err) { SG.toast(err.message, "danger"); }
    b.disabled = false; load();
  });
  document.addEventListener("click", (e) => { const el = e.target.closest("[data-sub]"); if (!el || !state || !state.subsystems[el.dataset.sub]) return; selected = el.dataset.sub; paint(); });
  async function load() { try { state = (await SG.api("/digital-twin/api/state/?satellite=" + SG.sat)).state; paint(); } catch (e) { $("selBody").innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; } }
  load(); SG.onTick(load);
})();
