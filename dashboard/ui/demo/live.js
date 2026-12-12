// The demo answers that move while the tab is open (1.27): no DOM, so Node can test it.
// live(path, json, secs): json is the cleaned fixture answer, secs the seconds since the page opened.
//   /api/overview  the uptime grows
//   /api/livemap   the made-up cars drive slowly round a loop: the first track of the fixture, or a circle
const LAP_SECS = 150;                    // one lap in about two and a half minutes

function loop(json) {
  const t = json.tracks && json.tracks[0] && Array.isArray(json.tracks[0].pts) ? json.tracks[0].pts : [];
  if (t.length >= 3) return t.map(p => [Number(p[0]) || 0, Number(p[1]) || 0]);
  const cars = json.cars || [];
  const cx = cars.length ? cars.reduce((a, c) => a + (Number(c.x) || 0), 0) / cars.length : 0;
  const cy = cars.length ? cars.reduce((a, c) => a + (Number(c.y) || 0), 0) / cars.length : 0;
  return Array.from({ length: 48 }, (_, i) => [cx + 320 * Math.cos(i / 48 * 2 * Math.PI), cy + 220 * Math.sin(i / 48 * 2 * Math.PI)]);
}

// The point a share f (0..1) of the way round a closed loop of points
export function along(pts, f) {
  const seg = pts.map((p, i) => { const q = pts[(i + 1) % pts.length]; return Math.hypot(q[0] - p[0], q[1] - p[1]); });
  const total = seg.reduce((a, b) => a + b, 0) || 1;
  let d = ((f % 1) + 1) % 1 * total;
  for (let i = 0; i < pts.length; i++) {
    if (d <= seg[i] || i === pts.length - 1) {
      const p = pts[i], q = pts[(i + 1) % pts.length], k = seg[i] ? d / seg[i] : 0;
      return [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k];
    }
    d -= seg[i];
  }
  return pts[0];
}

export function live(path, json, secs) {
  if (!json || typeof json !== "object" || Array.isArray(json)) return json;
  if (path === "/api/overview" && json.status && json.status.state === "running") {
    return { ...json, status: { ...json.status, uptime: Math.floor((Number(json.status.uptime) || 0) + secs) } };
  }
  if (path === "/api/livemap" && Array.isArray(json.cars) && json.cars.length) {
    const pts = loop(json), n = json.cars.length;
    const cars = json.cars.map((c, i) => {
      const [x, y] = along(pts, secs / (LAP_SECS * (1 + i * 0.07)) + i / n);
      return { ...c, x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10,
        v: Math.max(0, Math.round((Number(c.v) || 60) + 12 * Math.sin(secs / 9 + i * 2))) };
    });
    return { ...json, cars };
  }
  return json;
}
