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
  const whole = (k, v, c) => (k === "id" || k === "version" || k === "mb") && typeof v === "number" && /[.eE]/.test(c?.source ?? "") ? c.source : v;
  try { d = JSON.parse(raw.toString("utf8").replace(/^﻿/, ""), whole); } catch (e) { bad("not JSON: " + e.message); }
  if (!d || typeof d !== "object" || Array.isArray(d)) bad("not a JSON object");
  if (d.format !== "easyserver-modpacks") bad('"format" must be "easyserver-modpacks"');
  if (d.version !== 1) bad('"version" must be 1');
  // A real day from 2000 on, like load_modpacks (Date.parse would take 2026-02-30 as 2 March).
  const day = typeof d.updated === "string" && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(d.updated) ? new Date(d.updated + "T12:00:00Z") : null;
  if (d.updated !== undefined && !(day && !isNaN(day) && day.toISOString().slice(0, 10) === d.updated && d.updated >= "2000"))
    bad('"updated" must be a date like 2026-12-01');
  if (!Array.isArray(d.packs) || d.packs.length < 1 || d.packs.length > 12) bad('"packs" must hold 1 to 12 packs');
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
  const ids = new Set();
  const packs = d.packs.map((p, i) => {
    if (!p || typeof p !== "object" || Array.isArray(p)) bad(`pack ${i + 1}: not an object`);
    const at = `pack ${i + 1} (${p.id})`;
    if (typeof p.id !== "string" || !/^[a-z0-9][a-z0-9-]{1,31}$/.test(p.id)) bad(`${at}: "id" must be 2-32 of a-z, 0-9 and -`);
    if (ids.has(p.id)) bad(`${at}: the id is used twice`);
    ids.add(p.id);
    const name = text(p.name, 40, at + " name", false);
    // clean_set_name in dashboard.py, so "Save as a mod pack" can use the name unchanged.
    // Python's \w is Unicode; \p{L}\p{N}_ with the u flag is the same here.
    if (!/^[\p{L}\p{N}_ .,'!&()+#-]+$/u.test(name)) bad(`${at}: the name may only have letters, numbers, spaces and . , ' ! & ( ) + # -`);
    const desc = text(p.desc, 160, at + " desc", false), theme = text(p.theme, 32, at + " theme", false);
    if (!Array.isArray(p.mods) || p.mods.length < 1 || p.mods.length > 60) bad(`${at}: "mods" must hold 1 to 60 mods`);
    const seen = new Set();
    const mods = p.mods.map((m, j) => {
      const w = `${at} mod ${j + 1}`;
      if (!m || typeof m !== "object" || Array.isArray(m)) bad(`${w}: not an object`);
      if (!Number.isInteger(m.id) || m.id <= 0 || m.id >= 1e7) bad(`${w}: "id" must be a whole number from 1 to 9999999`);
      if (seen.has(m.id)) bad(`${w}: mod ${m.id} is in this pack twice`);
      seen.add(m.id);
      const out = { id: m.id, title: text(m.title, 120, `${w} (${m.id}) title`, false), author: text(m.author ?? "", 60, `${w} (${m.id}) author`) };
      if (m.note !== undefined) { const note = text(m.note, 140, `${w} (${m.id}) note`); if (note) out.note = note; }
      // Download size in whole MB (load_modpacks: an int 1-20000, else it leaves the size out).
      if (m.mb !== undefined) {
        if (!Number.isInteger(m.mb) || m.mb < 1 || m.mb > 20000) bad(`${w} (${m.id}): "mb" must be a whole number from 1 to 20000`);
        out.mb = m.mb;
      }
      return out;
    });
    // The pack's own code, made like get_modpack_code in dashboard.py: zlib of {"v":1,"ids":[sorted]}.
    const code = "ES1-" + deflateSync(Buffer.from(JSON.stringify({ v: 1, ids: [...seen].sort((a, b) => a - b) })), { level: 9 })
      .toString("base64url").replace(/=+$/, "");
    return { id: p.id, name, desc, theme, code, mods };
  });
  return { updated: d.updated || "", packs };
}
