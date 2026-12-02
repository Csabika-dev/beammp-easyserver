// Reads and strictly checks dashboard/modpacks.json for the website (build.mjs), and makes each
// pack's code. Its own file so tests/modpacks_code.test.mjs can feed it damaged files.
import { readFileSync } from "node:fs";
import { deflateSync } from "node:zlib";

// The ready-made mod packs: the same file the dashboard ships (dashboard/modpacks.json). The dashboard
// quietly leaves out entries that fail its checks; here the same checks stop the build instead, with
// the reason, so the published lists are exactly what every dashboard shows. Only lists of ids,
// titles and authors: no mod file is ever part of the site, and links are built from the id.
export function readPacks(file) {
  const bad = why => { throw new Error(`${file}: ${why}`); };
  const raw = readFileSync(file);
  if (raw.length > 1024 * 1024) bad("bigger than 1 MB");
  let d;
  // JSON.parse turns 13061.0 and 1e3 into whole numbers, but Python's json gives a float there, which
  // the dashboard drops (type(x) is not int). So an "id" or "version" written with "." or "e" stays
  // text here and fails the checks below. ("mb" too: the dashboard leaves a float size out.) (context.source: Node 21 and later; CI uses 22.)
  const whole = (k, v, c) => (k === "id" || k === "version" || k === "mb" || k === "rev") && typeof v === "number" && /[.eE]/.test(c?.source ?? "") ? c.source : v;
  try { d = JSON.parse(raw.toString("utf8").replace(/^﻿/, ""), whole); } catch (e) { bad("not JSON: " + e.message); }
  if (!d || typeof d !== "object" || Array.isArray(d)) bad("not a JSON object");
  if (d.format !== "easyserver-modpacks") bad('"format" must be "easyserver-modpacks"');
  if (d.version !== 1) bad('"version" must be 1');
  // A real day from 2000 on, like load_modpacks (Date.parse would take 2026-02-30 as 2 March).
  const day = typeof d.updated === "string" && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(d.updated) ? new Date(d.updated + "T12:00:00Z") : null;
  if (d.updated !== undefined && !(day && !isNaN(day) && day.toISOString().slice(0, 10) === d.updated && d.updated >= "2000"))
    bad('"updated" must be a date like 2026-12-01');
  if (!Array.isArray(d.packs) || d.packs.length < 1 || d.packs.length > 12) bad('"packs" must hold 1 to 12 packs');
  // 1.22: "more_packs" holds packs with a "kind" ("cars" or "maps"); a 1.21 dashboard never reads it. The
  // limits here are FROZEN for the published modpacks-v1.json (see MOREPACKS_MAX in dashboard.py): a 1.22
  // dashboard rejects a whole fetched file as soon as one entry breaks its limits, so they never get looser.
  if (d.more_packs !== undefined && (!Array.isArray(d.more_packs) || d.more_packs.length > 12)) bad('"more_packs" must be a list of at most 12 packs');
  if (d.rev !== undefined && !(Number.isInteger(d.rev) && d.rev >= 1 && d.rev <= 1e6)) bad('"rev" must be a whole number from 1 to 1000000');
  // pack_text in dashboard.py: control and bidi characters and < > removed, spaces collapsed, cut.
  // A text that cleaning would change is refused, so the site never shows something the dashboard doesn't.
  const text = (v, n, where, empty = true) => {
    if (typeof v !== "string") bad(`${where}: must be text`);
    // (lone surrogates first, as pack_text does; with the u flag a real pair such as an emoji is left alone)
    const c = v.replace(/[\ud800-\udfff]/gu, "").replace(/[\x00-\x1f\x7f‎‏‪-‮⁦-⁩<>]/g, "").replace(/[\s\x85]+/g, " ").trim();   // Python's \s also has U+0085, JS's hasn't
    if (c !== v) bad(`${where}: has control characters, < or >, or extra spaces: ${JSON.stringify(v)}`);
    if (c.length > n) bad(`${where}: longer than ${n} characters`);
    if (!empty && !c) bad(`${where}: empty`);
    return c;
  };
  // Not read by the dashboard; copied into the published file, so it gets the same checks as other text.
  const about = d.about === undefined ? "" : text(d.about, 600, '"about"');
  const ids = new Set();
  const onePack = (p, i, more) => {
    const where = (more ? "more_packs pack " : "pack ") + (i + 1);
    if (!p || typeof p !== "object" || Array.isArray(p)) bad(`${where}: not an object`);
    const at = `${where} (${p.id})`;
    // In "packs" only car packs (a 1.21 dashboard would add a map pack as cars and turn every map on). In
    // "more_packs" a kind the dashboard doesn't know is skipped there; here it stops the build instead.
    const kind = more || p.kind !== undefined ? p.kind : "cars";   // "kind": null in "packs" is dropped by the dashboard too
    if (!more && kind !== "cars") bad(`${at}: "packs" may only hold car packs; put other kinds into "more_packs"`);
    if (more && !["cars", "maps"].includes(kind)) bad(`${at}: "kind" must be "cars" or "maps"`);
    const maps = kind === "maps", most = maps ? 20 : 60, mbMax = maps ? 4000 : 20000;
    if (typeof p.id !== "string" || !/^[a-z0-9][a-z0-9-]{1,31}$/.test(p.id)) bad(`${at}: "id" must be 2-32 of a-z, 0-9 and -`);
    if (ids.has(p.id)) bad(`${at}: the id is used twice`);
    ids.add(p.id);
    const name = text(p.name, 40, at + " name", false);
    // clean_set_name in dashboard.py, so "Save as a mod pack" can use the name unchanged.
    // Python's \w is Unicode; \p{L}\p{N}_ with the u flag is the same here.
    if (!/^[\p{L}\p{N}_ .,'!&()+#-]+$/u.test(name)) bad(`${at}: the name may only have letters, numbers, spaces and . , ' ! & ( ) + # -`);
    const desc = text(p.desc, 160, at + " desc", false), theme = text(p.theme, 32, at + " theme", false);
    if (!Array.isArray(p.mods) || p.mods.length < 1 || p.mods.length > most) bad(`${at}: "mods" must hold 1 to ${most} ${maps ? "maps" : "mods"}`);
    const seen = new Set();
    const mods = p.mods.map((m, j) => {
      const w = `${at} mod ${j + 1}`;
      if (!m || typeof m !== "object" || Array.isArray(m)) bad(`${w}: not an object`);
      if (!Number.isInteger(m.id) || m.id <= 0 || m.id >= 1e7) bad(`${w}: "id" must be a whole number from 1 to 9999999`);
      if (seen.has(m.id)) bad(`${w}: mod ${m.id} is in this pack twice`);
      seen.add(m.id);
      const out = { id: m.id, title: text(m.title, 120, `${w} (${m.id}) title`, false), author: text(m.author ?? "", 60, `${w} (${m.id}) author`) };
      if (m.note !== undefined) { const note = text(m.note, 140, `${w} (${m.id}) note`); if (note) out.note = note; }
      // Download size in whole MB (load_modpacks: an int 1-20000, else it leaves the size out). Every
      // published map has a size (maps are big; a map over 4000 MB is left out by the dashboard).
      if (maps && m.mb === undefined) bad(`${w} (${m.id}): a map needs "mb"`);
      if (m.mb !== undefined) {
        if (!Number.isInteger(m.mb) || m.mb < 1 || m.mb > mbMax) bad(`${w} (${m.id}): "mb" must be a whole number from 1 to ${mbMax}`);
        out.mb = m.mb;
      }
      return out;
    });
    // The pack's own code, made like get_modpack_code in dashboard.py: zlib of {"v":1,"ids":[sorted]}.
    const code = "ES1-" + deflateSync(Buffer.from(JSON.stringify({ v: 1, ids: [...seen].sort((a, b) => a - b) })), { level: 9 })
      .toString("base64url").replace(/=+$/, "");
    return { id: p.id, kind, name, desc, theme, code, mods };
  };
  const packs = d.packs.map((p, i) => onePack(p, i, false));
  const carPacks = packs.length;
  packs.push(...(d.more_packs || []).map((p, i) => onePack(p, i, true)));
  // carPacks: the first ones came from "packs" (publishPacks writes them back there).
  return { updated: d.updated || "", rev: d.rev ?? 0, about, carPacks, packs };
}

// The published copy for dashboards (docs/modpacks-v1.json; 1.22+ fetch it once a day and check it with
// the strict loader). Exactly the checked content with only the documented keys, in a fixed order.
// previousText is the file the last build wrote (or null): when the lists changed but (updated, rev) did
// not go up, dashboards would keep their old lists, so the build stops. Returns the text to write.
export const PUBLISH_MAX = 200 * 1024;
export function publishPacks(checked, previousText, today = new Date()) {
  const bad = why => { throw new Error("modpacks-v1.json: " + why); };
  if (!checked.updated) bad('"updated" is missing in dashboard/modpacks.json');
  // A dashboard's strict check refuses a date more than 2 days ahead of its clock.
  if (checked.updated > new Date(today.getTime() + 2 * 86400e3).toISOString().slice(0, 10)) bad('"updated" is more than 2 days in the future');
  const mod = m => ({ id: m.id, title: m.title, author: m.author, ...(m.note ? { note: m.note } : {}), ...(m.mb !== undefined ? { mb: m.mb } : {}) });
  const pack = (p, more) => ({ id: p.id, ...(more ? { kind: p.kind } : {}), name: p.name, desc: p.desc, theme: p.theme, mods: p.mods.map(mod) });
  const out = { format: "easyserver-modpacks", version: 1, updated: checked.updated, ...(checked.rev ? { rev: checked.rev } : {}),
    ...(checked.about ? { about: checked.about } : {}),
    packs: checked.packs.slice(0, checked.carPacks).map(p => pack(p, false)),
    more_packs: checked.packs.slice(checked.carPacks).map(p => pack(p, true)) };
  const text = JSON.stringify(out) + "\n";
  if (Buffer.byteLength(text) > PUBLISH_MAX) bad(`bigger than ${PUBLISH_MAX / 1024} KB (dashboards read at most 256 KB)`);
  let prev = null;
  try { prev = previousText ? JSON.parse(previousText) : null; } catch { prev = null; }
  if (prev && typeof prev === "object") {
    const lists = x => JSON.stringify([x.packs ?? null, x.more_packs ?? null]);
    const newer = out.updated > String(prev.updated ?? "") || (out.updated === prev.updated && (out.rev ?? 0) > (Number.isInteger(prev.rev) ? prev.rev : 0));
    if (lists(out) !== lists(prev) && !newer)
      throw new Error('dashboard/modpacks.json changed but "updated"/"rev" did not go up. Raise "rev" (or the date), or dashboards keep the old lists.');
  }
  return text;
}
