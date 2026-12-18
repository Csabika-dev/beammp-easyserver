// Reads and strictly checks dashboard/maps.json for the website (build.mjs) and makes docs/maps-v1.json from it,
// the list dashboards fetch once a day (1.27.2) to learn new built-in maps without a new EasyServer version.
// The same checks as the dashboard's (maps_parse in dashboard.py): an id [A-Za-z0-9_-]{1,64}, a title of 1 to 60
// characters without control characters or < >, at most 100 maps, no id twice (capitals ignored), "rev" a whole number.
import { readFileSync } from "node:fs";

export const MAPS_MAX = 100;

export function readMaps(file) {
  const bad = why => { throw new Error(`${file}: ${why}`); };
  let d;
  try { d = JSON.parse(readFileSync(file, "utf8").replace(/^\uFEFF/, "")); } catch (e) { bad(`not JSON (${e.message})`); }
  if (!d || typeof d !== "object" || Array.isArray(d)) bad("not an object");
  if (d.format !== "easyserver-maps") bad('"format" must be "easyserver-maps"');
  if (!Number.isInteger(d.rev) || d.rev < 0 || d.rev > 1e9) bad('"rev" must be a whole number');
  if (!Array.isArray(d.maps) || d.maps.length > MAPS_MAX) bad(`"maps" must be a list of at most ${MAPS_MAX}`);
  const seen = new Set();
  const maps = d.maps.map((m, i) => {
    if (!m || typeof m !== "object") bad(`maps[${i}] is not an object`);
    if (typeof m.id !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(m.id)) bad(`maps[${i}]: bad id`);
    if (typeof m.title !== "string" || m.title.length < 1 || [...m.title].length > 60 || !m.title.trim()
        || /[\u0000-\u001f\u007f-\u009f<>]/.test(m.title)) bad(`maps[${i}] (${m.id}): bad title`);
    if (seen.has(m.id.toLowerCase())) bad(`maps[${i}]: ${m.id} is there twice`);
    seen.add(m.id.toLowerCase());
    return { id: m.id, title: m.title };
  });
  return { rev: d.rev, maps };
}

// Exactly the checked content, compact, LF. previousText is the file the last build wrote (or null): when the list
// changed but "rev" did not go up, dashboards would keep their old list, so the build stops.
export function publishMaps(checked, previousText) {
  const text = JSON.stringify({ format: "easyserver-maps", rev: checked.rev, maps: checked.maps }) + "\n";
  let prev = null;
  try { prev = previousText ? JSON.parse(previousText) : null; } catch { prev = null; }
  if (prev && typeof prev === "object") {
    const was = Number.isInteger(prev.rev) ? prev.rev : 0;
    if (JSON.stringify(prev.maps ?? null) !== JSON.stringify(checked.maps) && checked.rev <= was)
      throw new Error('dashboard/maps.json changed but "rev" did not go up. Raise "rev", or dashboards keep the old list.');
  }
  return text;
}
