/* Equirectangular world map drawing helper (canvas) used by the orbit view and the ground station page.
   Background = static/images/earth_map.png rendered from Natural Earth coastlines. */
(function () {
  const img = new Image(); let ready = false; const waiters = [];
  img.onload = () => { ready = true; waiters.splice(0).forEach((f) => f()); };
  img.src = "/static/images/earth_map.png";

  function draw(canvas, o) {
    if (!ready) { waiters.push(() => draw(canvas, o)); return; }
    const dpr = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
    if (!W || !H) return;
    if (canvas.width !== W * dpr) { canvas.width = W * dpr; canvas.height = H * dpr; }
    const c = canvas.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.drawImage(img, 0, 0, W, H);
    const X = (lon) => ((lon + 180) / 360) * W, Y = (lat) => ((90 - lat) / 180) * H;
    const line = (pts, color, width, dash) => {
      c.strokeStyle = color; c.lineWidth = width; c.setLineDash(dash || []); c.beginPath(); let prev = null;
      pts.forEach(([lat, lon]) => { if (prev === null || Math.abs(lon - prev) > 180) c.moveTo(X(lon), Y(lat)); else c.lineTo(X(lon), Y(lat)); prev = lon; });
      c.stroke(); c.setLineDash([]);
    };
    (o.tracks || []).forEach((t) => line(t.points, t.color, t.width || 1.4, t.dash));
    (o.footprints || []).forEach((f) => {         // circle of visibility around a sub-point
      const pts = []; const la = (f.lat * Math.PI) / 180, lo = (f.lon * Math.PI) / 180, d = f.radiusDeg * Math.PI / 180;
      for (let i = 0; i <= 72; i++) {
        const b = (i / 72) * 2 * Math.PI;
        const lat2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(b));
        const lon2 = lo + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(lat2));
        pts.push([(lat2 * 180) / Math.PI, ((((lon2 * 180) / Math.PI) + 540) % 360) - 180]);
      }
      line(pts, f.color, 1, [4, 3]);
    });
    (o.stations || []).forEach((s) => {
      c.fillStyle = s.color || "#facc15"; c.beginPath(); c.moveTo(X(s.lon), Y(s.lat) - 6); c.lineTo(X(s.lon) + 5, Y(s.lat) + 4); c.lineTo(X(s.lon) - 5, Y(s.lat) + 4); c.closePath(); c.fill();
      c.fillStyle = "#e5e7eb"; c.font = "10px monospace"; c.fillText(s.label || "", X(s.lon) + 8, Y(s.lat) + 3);
    });
    (o.sats || []).forEach((s) => {
      c.fillStyle = s.color || "#22d3ee"; c.strokeStyle = "#000"; c.lineWidth = 1; c.beginPath(); c.arc(X(s.lon), Y(s.lat), s.r || 4.5, 0, 7); c.fill(); c.stroke();
      if (s.label) { c.fillStyle = "#fff"; c.font = "10px monospace"; c.fillText(s.label, X(s.lon) + 8, Y(s.lat) - 6); }
    });
  }
  window.SGMap = { draw };
})();
