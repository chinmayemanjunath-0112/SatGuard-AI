/* 3D orbit visualisation (Three.js). Orbital elements + live telemetry come from /orbit/api/state/.
   Propagation uses the same simplified formulas as core/orbital.py (circular-ish Kepler orbit, no perturbations).
   Frame: ECI (x vernal equinox, z north) -> three.js (x, z, -y). The Earth mesh is rotated by GMST. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const MU = 398600.4418, RE = 6378.137, K = 1 / 1000; // 1 scene unit = 1000 km
const stage = document.getElementById("stage");
let data = null, selected = null, viewTime = 0, playing = true, viewSpeed = 60, follow = false, mode3d = true;
const lvlHex = { NORMAL: 0x22c55e, STANDBY: 0x22d3ee, WARNING: 0xfacc15, CRITICAL_WARNING: 0xfb923c, CRITICAL: 0xef4444, OFFLINE: 0x6b7280 };
const lvlCss = { NORMAL: "#22c55e", STANDBY: "#22d3ee", WARNING: "#facc15", CRITICAL_WARNING: "#fb923c", CRITICAL: "#ef4444", OFFLINE: "#6b7280" };

// ---------- orbital maths (mirror of core/orbital.py) ----------
const rad = (d) => (d * Math.PI) / 180, deg = (r) => (r * 180) / Math.PI;
const gmst = (t) => rad(((280.46061837 + 360.98564736629 * ((t - data.constants.j2000_unix) / 86400)) % 360 + 360) % 360);
function pos(el, t) {
  const a = RE + el.alt_km, n = Math.sqrt(MU / a ** 3), u = rad(el.phase_deg) + n * (t - data.constants.epoch_unix);
  const r = a * (1 - el.ecc * Math.cos(u)), i = rad(el.inc_deg), om = rad(el.raan_deg), cu = Math.cos(u), su = Math.sin(u);
  return { x: r * (Math.cos(om) * cu - Math.sin(om) * su * Math.cos(i)), y: r * (Math.sin(om) * cu + Math.cos(om) * su * Math.cos(i)), z: r * su * Math.sin(i), r, a, u };
}
const toScene = (p) => new THREE.Vector3(p.x * K, p.z * K, -p.y * K);
function subpoint(p, t) {
  const th = gmst(t), c = Math.cos(th), s = Math.sin(th), x = p.x * c + p.y * s, y = -p.x * s + p.y * c, r = Math.hypot(x, y, p.z);
  return { lat: deg(Math.asin(p.z / r)), lon: deg(Math.atan2(y, x)), alt: r - RE };
}
const speed = (el, p) => Math.sqrt(MU * (2 / p.r - 1 / p.a));
function sunDir(t) {
  const d = (t - data.constants.j2000_unix) / 86400, L = rad((280.46 + 0.9856474 * d) % 360), g = rad((357.528 + 0.9856003 * d) % 360);
  const lam = L + rad(1.915) * Math.sin(g) + rad(0.02) * Math.sin(2 * g), eps = rad(23.439);
  return toScene({ x: Math.cos(lam), y: Math.sin(lam) * Math.cos(eps), z: Math.sin(lam) * Math.sin(eps) }).normalize();
}

// ---------- scene ----------
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); stage.prepend(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 400); camera.position.set(14, 8, 16);
const controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true; controls.minDistance = 7.5; controls.maxDistance = 70;
scene.add(new THREE.AmbientLight(0x6f86a8, 0.9));
const sun = new THREE.DirectionalLight(0xffffff, 2.3); scene.add(sun);
const stars = (() => { const g = new THREE.BufferGeometry(), a = []; for (let i = 0; i < 1500; i++) { const v = new THREE.Vector3().randomDirection().multiplyScalar(180 + Math.random() * 40); a.push(v.x, v.y, v.z); }
  g.setAttribute("position", new THREE.Float32BufferAttribute(a, 3)); return new THREE.Points(g, new THREE.PointsMaterial({ color: 0xffffff, size: 0.45, sizeAttenuation: true })); })();
scene.add(stars);
const earth = new THREE.Mesh(new THREE.SphereGeometry(RE * K, 96, 64), new THREE.MeshStandardMaterial({ map: new THREE.TextureLoader().load("/static/images/earth_map.png"), roughness: 0.9, metalness: 0 }));
scene.add(earth);
scene.add(new THREE.Mesh(new THREE.SphereGeometry(RE * K * 1.035, 64, 48), new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.09, side: THREE.BackSide })));
const stationGroup = new THREE.Group(); earth.add(stationGroup);

function latLonToLocal(lat, lon, r) { const la = rad(lat), lo = rad(lon); return new THREE.Vector3(r * Math.cos(la) * Math.cos(lo), r * Math.sin(la), -r * Math.cos(la) * Math.sin(lo)); }

const sats = new Map();   // satellite_id -> {group, orbitLine, label, info}
function makeSatMesh(color) {
  const g = new THREE.Group(), body = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.16, 0.22), new THREE.MeshStandardMaterial({ color: 0xcfd6e4, metalness: 0.7, roughness: 0.35, emissive: color, emissiveIntensity: 0.45 }));
  const pm = new THREE.MeshStandardMaterial({ color: 0x1d4ed8, metalness: 0.5, roughness: 0.3, emissive: 0x1e3a8a, emissiveIntensity: 0.6 });
  const p1 = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.012, 0.18), pm), p2 = p1.clone(); p1.position.x = 0.3; p2.position.x = -0.3;
  const dish = new THREE.Mesh(new THREE.ConeGeometry(0.05, 0.05, 12), new THREE.MeshStandardMaterial({ color: 0xffffff })); dish.position.z = 0.14; dish.rotation.x = Math.PI / 2;
  const halo = new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 12), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.22 })); halo.name = "halo";
  g.add(body, p1, p2, dish, halo); g.scale.setScalar(1.4); return g;
}
function orbitLine(el, color) {
  const pts = [], period = (2 * Math.PI) / Math.sqrt(MU / (RE + el.alt_km) ** 3);
  for (let i = 0; i <= 180; i++) pts.push(toScene(pos(el, data.sim_unix + (i / 180) * period)));
  return new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.45 }));
}
function build() {
  sats.forEach((s) => { scene.remove(s.group, s.line); s.label.remove(); }); sats.clear();
  data.satellites.forEach((s) => {
    const color = lvlHex[s.level] ?? 0x888888, group = makeSatMesh(color), line = orbitLine(s.elements, color);
    group.userData.id = s.satellite_id; group.traverse((o) => (o.userData.id = s.satellite_id));
    const label = document.createElement("div"); label.className = "sat-label"; label.textContent = s.satellite_id; document.getElementById("labels").appendChild(label);
    scene.add(group, line); sats.set(s.satellite_id, { group, line, label, info: s });
  });
  stationGroup.clear();
  data.stations.forEach((st) => { const m = new THREE.Mesh(new THREE.ConeGeometry(0.06, 0.16, 10), new THREE.MeshBasicMaterial({ color: 0xfacc15 })); const p = latLonToLocal(st.lat, st.lon, RE * K + 0.06);
    m.position.copy(p); m.lookAt(p.clone().multiplyScalar(2)); m.rotateX(Math.PI / 2); stationGroup.add(m); });
  if (!selected || !sats.has(selected)) selected = data.satellites.find((s) => s.satellite_id === document.body.dataset.sat)?.satellite_id || data.satellites[0]?.satellite_id;
  renderList(); renderInfo();
}
function renderList() {
  document.getElementById("satList").innerHTML = data.satellites.map((s) => `<button class="btn btn-sm ${s.satellite_id === selected ? "btn-primary" : "btn-ghost"} text-start d-flex align-items-center gap-2" data-id="${s.satellite_id}">
    <span class="dot" style="background:${lvlCss[s.level]}"></span><span class="mono">${s.satellite_id.replace("ECE-", "")}</span><span class="small text-truncate">${s.name}</span></button>`).join("");
}
document.getElementById("satList").addEventListener("click", (e) => { const b = e.target.closest("[data-id]"); if (b) select(b.dataset.id); });
function select(id) { selected = id; renderList(); renderInfo(); sats.forEach((s, k) => { s.line.material.opacity = k === id ? 1 : 0.3; }); }

function renderInfo() {
  const s = sats.get(selected)?.info; if (!s) return;
  const p = pos(s.elements, viewTime), sp = subpoint(p, viewTime), t = s.telemetry;
  const row = (k, v) => `<div class="d-flex justify-content-between py-1 border-bottom" style="border-color:var(--border)!important"><span class="text-muted small">${k}</span><span class="mono">${v}</span></div>`;
  document.getElementById("info").innerHTML = `<div class="d-flex justify-content-between align-items-start mb-2"><div><div class="fw-semibold">${s.name}</div><div class="mono small text-muted">${s.satellite_id}</div></div><span class="pill" style="--lvl:${lvlCss[s.level]}">${SG.levelLabel[s.level]}</span></div>
    <div class="small text-muted text-uppercase mt-2" style="font-size:.62rem;letter-spacing:1px">Orbit (simulated, at view time)</div>
    ${row("Altitude", sp.alt.toFixed(1) + " km")}${row("Velocity", speed(s.elements, p).toFixed(3) + " km/s")}${row("Latitude", sp.lat.toFixed(2) + "°")}${row("Longitude", sp.lon.toFixed(2) + "°")}
    ${row("Period", s.period_min + " min")}${row("Inclination", s.elements.inc_deg + "°")}${row("Eccentricity", s.elements.ecc)}
    <div class="small text-muted text-uppercase mt-3" style="font-size:.62rem;letter-spacing:1px">Live telemetry (backend)</div>
    ${t ? row("Battery", SG.fmt(t.battery_pct, 0, " %")) + row("Temperature", SG.fmt(t.temp_internal, 1, " °C")) + row("Link", t.comm_status) + row("Illumination", t.in_eclipse ? "Eclipse" : "Sunlit") + row("Mode", t.operating_mode) : '<div class="small text-muted py-2">No telemetry (offline).</div>'}
    ${row("Health", Math.round(s.health))}
    <a class="btn btn-sm btn-ghost w-100 mt-3" href="/satellites/${s.id}/">Satellite details</a><div class="small text-muted mt-2">Orbit values are <b>simulated</b> from configured elements.</div>`;
}

// ---------- interaction ----------
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
renderer.domElement.addEventListener("click", (e) => {
  const r = renderer.domElement.getBoundingClientRect(); mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera); const hit = ray.intersectObjects([...sats.values()].map((s) => s.group), true)[0]; if (hit) select(hit.object.userData.id);
});
const playBtn = document.getElementById("btnPlay");
playBtn.onclick = () => { playing = !playing; playBtn.innerHTML = `<i class="bi ${playing ? "bi-pause-fill" : "bi-play-fill"}"></i> <span>${playing ? "Pause" : "Play"}</span>`; };
document.getElementById("viewSpeed").onchange = (e) => (viewSpeed = Number(e.target.value));
document.getElementById("chkFollow").onchange = (e) => (follow = e.target.checked);
const b3 = document.getElementById("btn3d"), b2 = document.getElementById("btn2d"), c2 = document.getElementById("map2d");
function setMode(m3) { mode3d = m3; b3.classList.toggle("active", m3); b2.classList.toggle("active", !m3); c2.classList.toggle("d-none", m3); renderer.domElement.style.visibility = m3 ? "visible" : "hidden"; document.getElementById("labels").style.display = m3 ? "" : "none"; }
b3.onclick = () => setMode(true); b2.onclick = () => setMode(false);

function resize() { const w = stage.clientWidth, h = stage.clientHeight; renderer.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix(); }
addEventListener("resize", resize); resize();

function draw2d() {
  const tracks = [], marks = [];
  data.satellites.forEach((s) => {
    const p = pos(s.elements, viewTime), sp = subpoint(p, viewTime), color = lvlCss[s.level], period = (2 * Math.PI) / Math.sqrt(MU / (RE + s.elements.alt_km) ** 3);
    marks.push({ lat: sp.lat, lon: sp.lon, label: s.satellite_id.replace("ECE-", ""), color, r: s.satellite_id === selected ? 6 : 4 });
    if (s.satellite_id === selected) { const pts = []; for (let i = 0; i <= 200; i++) { const t = viewTime + (i / 200) * period * 1.0, q = pos(s.elements, t), x = subpoint(q, t); pts.push([x.lat, x.lon]); } tracks.push({ points: pts, color, width: 1.6 }); }
  });
  SGMap.draw(c2, { tracks, sats: marks, stations: data.stations.map((s) => ({ lat: s.lat, lon: s.lon, label: s.code })) });
}

let last = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  const dt = (now - last) / 1000; last = now;
  if (!data) return;
  if (playing) viewTime += dt * viewSpeed;
  earth.rotation.y = gmst(viewTime); sun.position.copy(sunDir(viewTime).multiplyScalar(100));
  const w = stage.clientWidth, h = stage.clientHeight;
  sats.forEach((s, id) => {
    const p = pos(s.info.elements, viewTime), v = toScene(p); s.group.position.copy(v);
    s.group.lookAt(0, 0, 0); s.group.rotateY(Math.PI / 2);
    const halo = s.group.getObjectByName("halo"); halo.visible = id === selected; halo.scale.setScalar(1 + 0.2 * Math.sin(now / 250));
    const sc = v.clone().project(camera); s.label.style.display = sc.z < 1 && mode3d ? "block" : "none";
    s.label.style.left = ((sc.x + 1) / 2) * w + "px"; s.label.style.top = ((1 - sc.y) / 2) * h + "px"; s.label.classList.toggle("sel", id === selected);
    s.label.textContent = id === selected ? `${id} · ${s.info.name}` : id;
  });
  if (follow && selected) { const t = sats.get(selected).group.position; controls.target.lerp(t, 0.08); } else controls.target.lerp(new THREE.Vector3(0, 0, 0), 0.05);
  controls.update();
  if (mode3d) renderer.render(scene, camera); else draw2d();
  document.getElementById("viewClock").textContent = "View time (sim): " + new Date(viewTime * 1000).toISOString().replace("T", " ").slice(0, 19) + " UTC";
  if (Math.floor(now / 500) !== frame.k) { frame.k = Math.floor(now / 500); renderInfo(); }
}

async function load(first) {
  try {
    const d = await SG.api("/orbit/api/state/"); const rebuild = first || d.satellites.length !== (data?.satellites.length ?? -1) || d.satellites.some((s, i) => JSON.stringify(s.elements) !== JSON.stringify(data.satellites[i]?.elements) || s.level !== data.satellites[i]?.level);
    const keepTime = data ? viewTime : d.sim_unix; data = d; viewTime = keepTime; if (rebuild) build(); else data.satellites.forEach((s) => (sats.get(s.satellite_id).info = s));
    if (first) { select(selected); }
  } catch (e) { document.getElementById("info").innerHTML = `<div class="empty small">${SG.esc(e.message)}</div>`; }
}
load(true).then(() => requestAnimationFrame(frame)); setInterval(() => load(false), 6000);
