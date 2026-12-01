// The website's mod pack code builder (site/src/packcode.js): run with  node tests/modpacks_code.test.mjs
// The dashboard decodes a code like this (post_modpack_code): strip "ES1-", base64url with the
// "=" put back, zlib (RFC 1950) inflate, JSON {"v":1,"ids":[...]}. inflateSync is that zlib.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { inflateSync } from "node:zlib";
import { MAX_IDS, packCode, zlibStored } from "../site/src/packcode.js";
import { readPacks } from "../site/packs.mjs";

let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else console.log("ok", m); };
const decode = code => {
  if (!code.startsWith("ES1-")) throw new Error("no ES1- prefix");
  const b = code.slice(4);
  const raw = inflateSync(Buffer.from(b + "=".repeat((4 - b.length % 4) % 4), "base64url"));
  return JSON.parse(raw.toString("utf8"));
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const refuses = async (ids, m) => {
  try { await packCode(ids); ok(false, m); } catch (e) { ok(e instanceof RangeError, m); }
};

// 1. The stored writer is deterministic: the exact codes from the spec (5.4).
ok(await packCode([1], { stored: true }) === "ES1-eAEBEQDu_3sidiI6MSwiaWRzIjpbMV19KrIE8Q", "stored code for [1]");
ok(await packCode([12345, 678], { stored: true }) === "ES1-eAEBGQDm_3sidiI6MSwiaWRzIjpbMTIzNDUsNjc4XX1V1gaQ", "stored code for [12345, 678]");
const sixty = Array.from({ length: 60 }, (_, i) => 20000 + 37 * i);
const s60 = await packCode(sixty, { stored: true });
ok(s60.length === 519 && s60.startsWith("ES1-eAEBdwGI_nsidiI6MSwiaWRzIjpbMjAwMDAsMjAwMzcs") && s60.endsWith("MjIxNDYsMjIxODNdfVBDSt4"),
  "stored code for 60 ids: 519 characters, right start and end");
ok(same(decode(s60), { v: 1, ids: sixty }), "stored 60-id code decodes to the same ids");
const big = Array.from({ length: 60 }, (_, i) => 9999999 - i);
const sBig = await packCode(big, { stored: true });
ok(sBig.length <= 679 && same(decode(sBig), { v: 1, ids: big }), "longest code (60 seven-digit ids) fits and decodes: " + sBig.length + " characters");

// A stored stream longer than one block (65535 bytes) is also valid zlib.
const long = new Uint8Array(70000).map((_, i) => i * 7 & 255);
ok(Buffer.compare(inflateSync(Buffer.from(zlibStored(long))), Buffer.from(long)) === 0, "stored writer: two blocks inflate back");

// 2. The CompressionStream path (what browsers use): only require that it decodes, never byte-equality.
ok("CompressionStream" in globalThis, "this Node has CompressionStream (else the test below only checks the fallback)");
for (const ids of [[1], [12345, 678], sixty, big]) {
  const c = await packCode(ids);
  ok(/^ES1-[A-Za-z0-9_-]+$/.test(c) && same(decode(c), { v: 1, ids }), "CompressionStream code decodes: " + ids.length + " ids, " + c.length + " characters");
}
ok((await packCode([1])).startsWith("ES1-eJ"), "CompressionStream writes the zlib format (78 9C), not raw deflate");

// 3. Refused input: more than 60, repeats, bad ids, empty.
ok(MAX_IDS === 60, "at most 60 mods per code, like the dashboard");
await refuses(Array.from({ length: 61 }, (_, i) => i + 1), "61 ids refused");
await refuses([], "no ids refused");
await refuses([5, 5], "the same id twice refused");
await refuses([0], "id 0 refused");
await refuses([1e7], "id 10 000 000 refused");
await refuses([1.5], "a fraction refused");
await refuses(["12"], "a string refused");
await refuses([true], "true refused");

// 4. Every shipped pack makes a code that decodes to its ids (sorted, as the website sends them).
const data = JSON.parse(readFileSync(new URL("../dashboard/modpacks.json", import.meta.url), "utf8"));
for (const p of data.packs) {
  const ids = [...new Set(p.mods.map(m => m.id))].sort((a, b) => a - b);
  const c = await packCode(ids), st = await packCode(ids, { stored: true });
  ok(same(decode(c), { v: 1, ids }) && same(decode(st), { v: 1, ids }) && st.length <= 20000, "pack " + p.id + ": " + ids.length + " mods, code decodes");
}

// 5. The site build's strict check of modpacks.json (site/packs.mjs): anything the dashboard's loader
// would drop or change stops the build. Damaged copies are written to a temp folder.
const dir = mkdtempSync(join(tmpdir(), "es-packs-"));
const tryPacks = text => { const f = join(dir, "p.json"); writeFileSync(f, text); try { return readPacks(f); } catch (e) { return e; } };
const good = { format: "easyserver-modpacks", version: 1, updated: "2026-12-01",
  packs: [{ id: "oem-plus", name: "OEM+", desc: "Factory look.", theme: "OEM+",
    mods: [{ id: 13061, title: "Gavril Vertex NA2", author: "Inn0centJok3r", note: "106 configs" }, { id: 678, title: "Cherrier Émoussé & Hikari 光", author: "" }] }] };
const variant = f => { const d = structuredClone(good); f(d); return JSON.stringify(d); };
const shipped = readPacks(fileURLToPath(new URL("../dashboard/modpacks.json", import.meta.url)));
ok(shipped.packs.length >= 1 && shipped.packs.every(p => same(decode(p.code).ids, [...new Set(p.mods.map(m => m.id))].sort((a, b) => a - b))),
  "the shipped modpacks.json passes the build check; every build-time pack code decodes to its sorted ids");
const g = tryPacks(JSON.stringify(good));
ok(!(g instanceof Error) && g.packs[0].mods[1].title === "Cherrier Émoussé & Hikari 光" && same(decode(g.packs[0].code), { v: 1, ids: [678, 13061] }),
  "a good file passes, & accents and CJK kept, code has the ids sorted");
const refusedFile = (text, m) => ok(tryPacks(text) instanceof Error, m);
refusedFile(variant(d => { d.packs[0].mods[0].title = "<b>Vertex</b>"; }), "a title with < > stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].author = "evil‮etirw"; }), "a bidi control in an author stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].note = "line\nbreak"; }), "a control character in a note stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].title = "A\u0085B"; }), "U+0085 (Python's \\s collapses it) in a title stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].title = "x".repeat(121); }), "a title over 120 characters stops the build");
refusedFile(variant(d => { d.packs[0].mods[1].id = 13061; }), "the same mod twice in a pack stops the build");
refusedFile(variant(d => { d.packs[0].mods = Array.from({ length: 61 }, (_, i) => ({ id: i + 1, title: "M" + i })); }), "61 mods stop the build");
refusedFile(variant(d => { d.packs[0].mods = []; }), "an empty pack stops the build");
refusedFile(variant(d => { d.packs[0].name = "OEM+ <3"; }), "a pack name with < stops the build");
refusedFile(variant(d => { d.packs[0].name = "OEM/plus"; }), "a pack name clean_set_name refuses stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].id = "13061"; }), "a string id stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].id = true; }), "a bool id stops the build");
refusedFile(variant(d => { d.packs[0].mods[0].id = 1e7; }), "id 10 000 000 stops the build");
refusedFile(variant(d => { d.version = 2; }), "version 2 stops the build");
{
  const sized = tryPacks(variant(d => { d.packs[0].mods[0].mb = 237; }));
  ok(!(sized instanceof Error) && sized.packs[0].mods[0].mb === 237 && !("mb" in sized.packs[0].mods[1]), "a size passes through; a mod without one has none");
  ok(!(tryPacks(variant(d => { d.packs[0].mods[0].mb = 1; d.packs[0].mods[1].mb = 20000; })) instanceof Error), "sizes 1 and 20000 are fine");
  for (const [v, why] of [[0, "0"], [20001, "20001"], [-5, "a negative"], [12.5, "a fraction"], ["50", "a string"], [true, "true"], [null, "null"]])
    refusedFile(variant(d => { d.packs[0].mods[0].mb = v; }), `size ${why} stops the build`);
  ok(shipped.packs.every(p => p.mods.every(x => Number.isInteger(x.mb))), "every shipped mod has a size");
}
refusedFile("{", "a file that is not JSON stops the build");
refusedFile(JSON.stringify(good).replace("Vertex NA2", "Vertex \\ud800NA2"), "a lone surrogate (pack_text removes it) in a title stops the build");
ok(!(tryPacks(variant(d => { d.packs[0].mods[0].title = "Vertex 🚗"; })) instanceof Error), "an emoji (a real surrogate pair) in a title is fine");
refusedFile(variant(d => { d.updated = "2026-02-30"; }), "updated 2026-02-30 (the dashboard shows no date) stops the build");
refusedFile(variant(d => { d.updated = "1999-12-01"; }), "updated before 2000 stops the build");
ok(!(tryPacks(variant(d => { delete d.updated; })) instanceof Error), "a file without updated is fine");
if (JSON.parse("1.0", (k, v, c) => c?.source) === "1.0") {
  // Python's json reads 13061.0 and 1e4 as floats and the dashboard drops them; JSON.parse makes ints.
  refusedFile(JSON.stringify(good).replace('"id":13061', '"id":13061.0'), "an id written as 13061.0 stops the build");
  refusedFile(JSON.stringify(good).replace('"id":678', '"id":6.78e2'), "an id written as 6.78e2 stops the build");
  refusedFile(JSON.stringify(good).replace('"version":1', '"version":1.0'), "a version written as 1.0 stops the build");
  refusedFile(JSON.stringify(good).replace('"id":13061,', '"id":13061,"mb":12.0,'), "a size written as 12.0 stops the build");
  ok(!(tryPacks(JSON.stringify(good).replace('"updated"', '"mb":20.5,"updated"')) instanceof Error), "a fraction in another key is still fine");
} else console.log("skip: this Node has no JSON.parse source text (Node 21+), the 13061.0 checks need it");
rmSync(dir, { recursive: true, force: true });

console.log(fails ? fails + " FAILED" : "all passed");
process.exit(fails ? 1 : 0);
