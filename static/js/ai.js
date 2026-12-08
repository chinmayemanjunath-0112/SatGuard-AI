/* AI page: health analysis (charts, history, model info, retrain) + assistant chat. */
(function () {
  const $ = (id) => document.getElementById(id);
  const sat = new URLSearchParams(location.search).get("satellite") || SG.sat;
  let model = null; try { model = JSON.parse($("ai-model").textContent); } catch (e) { /* none */ }
  const canRetrain = !!$("tab-health").dataset.canRetrain;

  // ---------- tabs ----------
  document.querySelectorAll("#aiTabs [data-tab]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#aiTabs [data-tab]").forEach((x) => x.classList.toggle("active", x === b));
    ["health", "assistant"].forEach((t) => $("tab-" + t).classList.toggle("d-none", t !== b.dataset.tab));
    history.replaceState(null, "", b.dataset.tab === "assistant" ? "/ai/assistant/" : "/ai/");
    if (b.dataset.tab === "assistant") loadChat();
  }));

  // ---------- health ----------
  const chScore = SG.lineChart($("chScore"), [
    { label: "Anomaly score", borderColor: SG.COLORS.cyan, backgroundColor: "rgba(34,211,238,.10)", fill: true, data: [] },
    { label: "Threshold", borderColor: SG.COLORS.red, borderDash: [6, 4], data: [] }], { y: { min: 0 } });
  const chSub = new Chart($("chSub"), { type: "bar", data: { labels: [], datasets: [{ data: [], backgroundColor: [SG.COLORS.green, SG.COLORS.orange, SG.COLORS.cyan, SG.COLORS.yellow] }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } }, x: { grid: { display: false } } } } });

  function modelBox(m) {
    $("modelBox").innerHTML = !m ? '<div class="empty small">No trained model found.</div>' : `
      <div class="d-flex justify-content-between"><span class="text-muted">Version</span><span class="mono">${SG.esc(m.version)}</span></div>
      <div class="d-flex justify-content-between"><span class="text-muted">Trained</span><span class="mono">${SG.esc(String(m.trained_at).slice(0, 16).replace("T", " "))}</span></div>
      <div class="d-flex justify-content-between"><span class="text-muted">Alert threshold</span><span class="mono">${m.threshold}</span></div>
      <div class="d-flex justify-content-between"><span class="text-muted">Precision / Recall</span><span class="mono">${m.metrics.precision} / ${m.metrics.recall}</span></div>
      <div class="d-flex justify-content-between"><span class="text-muted">F1</span><span class="mono">${m.metrics.f1}</span></div>
      <div class="text-muted mt-2" style="font-size:.72rem">Metrics are measured on <b>simulated</b> labelled data (injected faults), so they describe the simulator, not real spacecraft.</div>
      ${canRetrain ? '<button class="btn btn-sm btn-ghost w-100 mt-2" id="btnRetrain"><i class="bi bi-arrow-repeat"></i> Retrain model</button>' : ""}`;
    const b = $("btnRetrain"); if (b) b.onclick = retrain;
  }
  async function retrain() {
    const b = $("btnRetrain"); b.disabled = true; b.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Training…';
    try { const d = await SG.post("/ai/api/retrain/", { hours: 48 }); SG.toast("Model retrained (v" + d.model.version + ").", "success"); modelBox(d.model); health(); }
    catch (e) { SG.toast(e.message, "danger"); modelBox(model); }
  }
  async function health() {
    try {
      const d = await SG.api("/ai/api/health/?satellite=" + encodeURIComponent(sat));
      const s = d.summary, lvl = s.score >= 80 ? "lvl-ok" : s.score >= 60 ? "lvl-warn" : "lvl-crit";
      $("hHead").className = "ms-auto pill " + lvl; $("hHead").textContent = s.headline + (s.score !== undefined ? " · " + Math.round(s.score) : "");
      $("hText").textContent = s.text;
      $("hSteps").innerHTML = s.steps && s.steps.length ? `<div class="small text-muted text-uppercase mb-1" style="font-size:.62rem;letter-spacing:1px">Recommended actions</div><ul class="mb-3">${s.steps.map((x) => `<li>${SG.esc(x)}</li>`).join("")}</ul>` : "";
      $("hSubs").innerHTML = Object.entries(s.subsystems || {}).map(([k, v]) => `<div class="col-6 col-md-3"><div class="sub-tile"><div class="small text-muted">${SG.esc(k)}</div><div class="mono fs-5">${Math.round(v)}</div><div class="bar"><i style="width:${Math.max(0, Math.min(100, v))}%;background:${v >= 80 ? SG.COLORS.green : v >= 60 ? SG.COLORS.yellow : SG.COLORS.red}"></i></div></div></div>`).join("");
      const labels = d.scores.labels.map((l) => l.slice(11, 19));
      SG.setSeries(chScore, labels, d.scores.anomaly, d.scores.anomaly.map(() => d.threshold));
      const subs = Object.keys(d.by_subsystem || {}); chSub.data.labels = subs; chSub.data.datasets[0].data = subs.map((k) => d.by_subsystem[k]); chSub.update("none");
      $("histBody").innerHTML = d.history.length ? d.history.map((h) => `<tr><td class="mono small">${SG.esc(h.time.slice(0, 19).replace("T", " "))}</td><td>${SG.esc(h.subsystem || "—")}</td><td class="mono">${Number(h.score).toFixed(2)}</td>
        <td class="small">${h.parameter ? SG.esc(h.parameter.replace(/_/g, " ")) + " = " + SG.esc(h.value) + " (" + (h.z >= 0 ? "+" : "") + Number(h.z).toFixed(1) + " σ)" : "—"}</td></tr>`).join("") : '<tr><td colspan="4" class="text-muted">No anomalies recorded for this satellite.</td></tr>';
      modelBox(d.model);
    } catch (e) { $("hText").textContent = e.message; }
  }
  modelBox(model); health(); SG.onTick(() => { if (!$("tab-health").classList.contains("d-none")) health(); });

  // ---------- assistant ----------
  const chat = $("chat"); let loaded = false, busy = false;
  const srcTag = (m) => m.source === "llm" ? `<span class="src-tag src-llm">LLM${m.model ? " · " + SG.esc(m.model) : ""}</span>` : m.source === "demo" ? '<span class="src-tag src-demo">DEMO RESPONDER</span>' : "";
  function bubble(m) {
    const d = document.createElement("div"); d.className = "msg " + m.role;
    const t = m.timestamp ? new Date(m.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    d.innerHTML = `<div class="body"></div><div class="meta"><span>${m.role === "user" ? "You" : "SATGUARD AI"}</span><span>${t}</span>${m.role === "assistant" ? srcTag(m) : ""}</div>`;
    d.querySelector(".body").textContent = m.content; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d;
  }
  async function loadChat() {
    if (loaded) return; loaded = true;
    try { const d = await SG.api("/ai/api/chat/history/"); chat.innerHTML = ""; d.messages.forEach(bubble);
      if (!d.messages.length) bubble({ role: "assistant", source: "", content: "Hello, I'm the SATGUARD AI assistant. Ask me about satellite health, alerts, anomalies, ground station passes or what to do next. I only see simulated data." }); }
    catch (e) { chat.innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; }
  }
  async function send(text) {
    if (busy || !text.trim()) return; busy = true; $("chatSend").disabled = true;
    bubble({ role: "user", content: text }); $("chatInput").value = "";
    const t = document.createElement("div"); t.className = "msg assistant"; t.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>'; chat.appendChild(t); chat.scrollTop = chat.scrollHeight;
    try { const d = await SG.post("/ai/api/chat/", { message: text, satellite: sat }); t.remove(); bubble({ role: "assistant", content: d.content, source: d.source, model: d.model });
      if (d.fallback_reason && !/^No LLM_API_KEY/.test(d.fallback_reason)) SG.toast("LLM unavailable, used the demo responder: " + d.fallback_reason, "warning", 7000); }
    catch (e) { t.remove(); bubble({ role: "assistant", content: "Error: " + e.message, source: "" }); }
    busy = false; $("chatSend").disabled = false; $("chatInput").focus();
  }
  $("chatForm").addEventListener("submit", (e) => { e.preventDefault(); send($("chatInput").value); });
  document.querySelectorAll(".sg-q").forEach((b) => b.addEventListener("click", () => { send(b.textContent); }));
  $("btnClear").addEventListener("click", async () => {
    if (!confirm("Delete your whole conversation history?")) return;
    try { await SG.post("/ai/api/chat/clear/", {}); chat.innerHTML = ""; loaded = false; await loadChat(); SG.toast("Conversation cleared.", "success"); } catch (e) { SG.toast(e.message, "danger"); }
  });
  if (!$("tab-assistant").classList.contains("d-none")) loadChat();
})();
