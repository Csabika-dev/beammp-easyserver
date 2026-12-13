// The website demo's answers (dashboard/ui/demo/mock-core.js, live.js): run with  node tests/demo_mock.test.mjs
// (Node 22 or newer: the fixtures are imported as JSON modules). No browser and no network needed.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { DEMO_MSG, HIDDEN_HREF, NOT_IN_DEMO, OPEN_MSG, SAFE_POSTS, T0, VERSION_AT, VERSION_TOKEN, answer, cleanHash, cleanQuery, fillVersion, fixtures,
  hideLink, inPage, keepKey, linkKind, linkStop, lookup, makeTable, merge, setFixtures, setVersion, times } from "../dashboard/ui/demo/mock-core.js";
import { along, live } from "../dashboard/ui/demo/live.js";
import base from "../dashboard/ui/demo/fixtures.base.json" with { type: "json" };
import demo from "../dashboard/ui/demo/fixtures.demo.json" with { type: "json" };

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
let fails = 0;
const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else console.log("ok", m); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Every /api/ path the page calls (the same regex as test_sec_auth.test_every_path_the_page_calls_is_a_real_route)
const SRC = join(ROOT, "dashboard", "ui", "src");
const paths = new Set();
for (const f of readdirSync(SRC)) {
  const text = readFileSync(join(SRC, f), "utf8");
  for (const m of text.matchAll(/(?<![\w.])["'`](\/api\/[A-Za-z0-9_\/\-]+)/g)) paths.add(m[1].replace(/\/$/, ""));
}
ok(paths.size > 100, "the page calls " + paths.size + " /api/ paths");

// 1. Every change is refused with the demo message (except the three read-only POSTs), and nothing is ever 401
let refused = 0, bad = [];
for (const p of paths) for (const m of ["POST", "PUT", "DELETE", "PATCH"]) {
  const r = answer(m, p, "srv=main");
  if (m === "POST" && p in SAFE_POSTS) { if (r.status !== 200) bad.push(m + " " + p); continue; }
  if (r.status !== 400 || r.json.error !== DEMO_MSG || r.json.demo !== true || r.json.ok !== false) bad.push(m + " " + p);
  else refused++;
}
ok(!bad.length, "every POST, PUT, DELETE and PATCH gets 400 and the demo message (" + refused + " checked)" + (bad.length ? ": " + bad.slice(0, 5).join(", ") : ""));
ok(same(answer("POST", "/api/config/validate").json, { issues: [] }), "POST /api/config/validate answers no issues");
ok(answer("POST", "/api/logs/explain", "").json.explain.title === "Warning", "POST /api/logs/explain answers a fixed explanation");
ok(same(answer("POST", "/api/notifications/read").json, { ok: true }), "POST /api/notifications/read answers ok");
ok(answer("POST", "/api/login").status === 400 && answer("PUT", "/api/mods/upload", "name=x.zip").status === 400, "log in and uploads are refused too");
const all = [...paths].flatMap(p => ["GET", "POST", "PUT", "DELETE"].map(m => answer(m, p).status));
ok(!all.includes(401), "no answer is ever 401 (" + all.length + " calls)");
setFixtures({ "/api/x": { _status: 401, a: 1 } });
ok(answer("GET", "/api/x").status === 403, "a fixture with _status 401 is answered as 403");
setFixtures(base, demo);

// 2. An unknown GET: 404 with a sentence (not a network error), marked missing so mock.js can warn
const miss = answer("GET", "/api/no-such-route", "");
ok(miss.status === 404 && miss.json.error === NOT_IN_DEMO && miss.missing === true, "an unknown GET gets 404 and \"" + NOT_IN_DEMO + "\"");

// 3. Lookup: path?query wins over the plain path; srv= and empty values don't change the answer
setFixtures(
  { "/api/p": { who: "plain" }, "/api/p?name=Demo_Lena": { who: "lena" }, "/api/p?name=Demo_Lena&days=7": { who: "lena7" } },
  { "/api/p?name=Demo Kofi": { who: "kofi" }, "_note": "notes are never answered", "POST /api/logs/explain": { explain: null } });
ok(answer("GET", "/api/p", "").json.who === "plain", "no query: the plain fixture");
ok(answer("GET", "/api/p", "name=Demo_Lena").json.who === "lena", "a path?query fixture wins over the plain path");
ok(answer("GET", "/api/p", "srv=other&name=Demo_Lena").json.who === "lena", "srv= does not change the answer");
ok(answer("GET", "/api/p", "name=Demo_Lena&days=7&srv=x").json.who === "lena7", "the fixture with the most matching values wins");
ok(answer("GET", "/api/p", "days=7&name=Demo_Lena&extra=").json.who === "lena7", "query order and empty values don't matter");
ok(answer("GET", "/api/p", "name=Demo_Lena&x=1").json.who === "lena", "a value the fixture doesn't name is ignored");
ok(answer("GET", "/api/p", "name=Someone").json.who === "plain", "an unknown value falls back to the plain path");
ok(answer("GET", "/api/p", new URLSearchParams("name=Demo+Kofi")).json.who === "kofi", "a space in a fixture key matches + and %20");
ok(lookup("GET", "_note", "") === undefined, "a note key is never a route");
ok(answer("POST", "/api/logs/explain").json.explain === null, "a \"POST /api/...\" fixture answers a read-only POST");
ok(same(cleanQuery("?b=2&srv=main&a=1&_=123&c="), [["a", "1"], ["b", "2"]]), "cleanQuery drops srv, cache-busting and empty values and sorts");
setFixtures(base, demo);

// 4. Times and notes
ok(times("@-3600", T0) === Math.floor(T0 / 1000) - 3600, "\"@-3600\" becomes now minus 3600 seconds");
const r3600 = (setFixtures({ "/api/t": { t: "@-3600", day: "@day-2", text: "at @-5 o'clock", _free: ["x"], _optional: ["y"], _extra_ok: [], _note: "n" } }),
  answer("GET", "/api/t", "", { now: Date.now() }));
ok(Math.abs(r3600.json.t - (Date.now() / 1000 - 3600)) < 5, "a fixture time is close to now minus 3600 when answered");
const d2 = new Date(Date.now() - 2 * 86400000);
ok(r3600.json.day === `${d2.getFullYear()}-${String(d2.getMonth() + 1).padStart(2, "0")}-${String(d2.getDate()).padStart(2, "0")}`, "\"@day-2\" becomes the date two days ago");
ok(r3600.json.text === "at @-5 o'clock", "a time inside a text stays as written");
ok(!("_free" in r3600.json) && !("_optional" in r3600.json) && !("_extra_ok" in r3600.json) && !("_note" in r3600.json), "the test notes are taken out of the answer");
setFixtures(base, demo);

// 5. The merge rule: objects key by key, a list replaces the whole list
ok(same(merge({ a: { b: 1, c: [1, 2] }, d: 1 }, { a: { c: [3] }, e: 2 }), { a: { b: 1, c: [3] }, d: 1, e: 2 }), "merge: objects key by key, lists replaced");
ok(same(merge({ a: { b: 1 } }, { a: null }), { a: null }), "merge: null replaces");
const tb = makeTable({ "/api/m": { x: 1, l: [1, 2] } }, { "/api/m": { l: [], y: 2 } });
ok(same(tb["GET /api/m"][0].json, { x: 1, l: [], y: 2 }), "the demo file is laid over the base file");

// 6. The values that must hold (else the demo shows a login, setup or licence screen, or reloads itself)
const ses = answer("GET", "/api/session").json;
ok(ses.logged_in === true && ses.needs_setup === false && ses.license_ok === true && ses.container === false && ses.totp === false
  && ses.easy_required === null && ses.role === "owner" && ses.platform === "windows" && ses.mac === false && ses.csrf === "demo", "session: logged in as the owner, no setup, licence seen");
ok(typeof ses.first_version === "string" && /^1\.(1\d|2[0-6])\./.test(ses.first_version), "session: first_version is older than 1.27 (the \"New in\" card shows once): " + ses.first_version);
const raw = fixtures()["GET /api/session"][0].json;
ok(raw.logged_in === true && raw.needs_setup === false && raw.license_ok === true && raw.role === "owner", "the session fixture itself holds the values too");
const ov = answer("GET", "/api/overview").json;
ok(ov.status.state === "running" && ov.reviewed === true && ov.has_authkey === true, "overview: running, reviewed, has an AuthKey");
ok(answer("GET", "/api/power/offline").json.topic === "", "power/offline: no topic (nothing goes into the browser's cache)");
const mb = answer("GET", "/api/modbrowser", "cat=&order=&q=&page=1").json;
ok(Array.isArray(mb.items) && !mb.items.length && Array.isArray(mb.cats) && mb.cats.length && mb.orders && typeof mb.orders === "object"
  && typeof mb.cat === "string" && typeof mb.order === "string" && /mod browser is empty/.test(mb.error), "modbrowser: empty list, cats, orders and the note");
const up = answer("GET", "/api/updates");
ok(up.status === 404 || (up.json.auto && up.json.auto.pending === false), "updates: auto.pending is false (else the Updates page reloads itself)");
setFixtures({ "/api/updates": { auto: { pending: true, on: true } }, "/api/session": { logged_in: false, needs_setup: true, role: "viewer" } });
ok(answer("GET", "/api/updates").json.auto.pending === false && answer("GET", "/api/updates").json.auto.on === true, "updates: pending is forced off even if a fixture says true");
const s2 = answer("GET", "/api/session").json;
ok(s2.logged_in === true && s2.needs_setup === false && s2.role === "owner", "session: forced to the owner even if a fixture says otherwise");
setFixtures(base, demo);

// 7. Action hashes, stored keys, links
ok(cleanHash("#team=abc") === "#overview", "cleanHash(\"#team=abc\") is #overview");
ok(["#dc=x", "#dc_err=denied", "#ack=0123456789abcdef", "#approve=Demo_Lena", "team=1"].every(h => cleanHash(h) === "#overview"), "dc, dc_err, ack and approve hashes too");
ok(cleanHash("#logs") === "#logs" && cleanHash("") === "" && cleanHash("#teams") === "#teams", "page hashes stay");
ok(["es-lang", "es-theme", "es-look", "es-server", "es-news-seen", "es-fold:config-afk", "es-modsort", "es-config-mode", "es-router", "es_settings_level"].every(keepKey), "display choices may be kept");
ok(!["es_pi_user", "es_pi_user_win", "es-remember", "es-feedback-way", "anything"].some(keepKey), "typed text and other keys are dropped");
const HERE = "https://csabika-dev.github.io/beammp-easyserver/demo/#overview", SITE = "/beammp-easyserver/";
const kinds = {
  "https://github.com/Csabika-dev/beammp-easyserver/issues/new?title=x&body=y": "change",
  "https://github.com/Csabika-dev/beammp-easyserver/issues/new/choose": "change",
  "https://github.com/Csabika-dev/beammp-easyserver/security/advisories/new": "change",
  "mailto:someone@example.com?subject=x": "change",
  "/api/export?srv=main": "open", "/api/backups/download?file=a.zip": "open", "/player/demo-lena": "open", "/leaderboard": "open",
  "/api/health/report?srv=main": "open", "http://192.168.1.20:8080/status": "open", "https://demo.example.com/x": "open",
  "../": "", "../#start": "", "../de/#start": "", "#logs": "", "https://www.beamng.com/resources/": "",
  "https://keymaster.beammp.com/": "", "https://github.com/Csabika-dev/beammp-easyserver/blob/main/CHANGELOG.md": "",
};
const wrong = Object.entries(kinds).filter(([h, k]) => linkKind(h, HERE, SITE) !== k);
ok(!wrong.length, "links: GitHub issues and mail stopped as changes, server links as \"would open\", the rest open" + (wrong.length ? ": " + wrong.map(w => w[0]).join(", ") : ""));
ok(linkKind("/api/export", "http://localhost:8765/demo/", "/") === "open", "server links are stopped when the site is served from /");

// 8. Live parts
const ovf = { status: { state: "running", uptime: 100 } };
ok(live("/api/overview", ovf, 0).status.uptime === 100 && live("/api/overview", ovf, 65).status.uptime === 165, "overview: the uptime grows");
ok(live("/api/overview", { status: { state: "stopped", uptime: 0 } }, 99).status.uptime === 0, "a stopped server has no uptime");
const lm = { cars: [{ n: "Demo_Lena", x: 0, y: 0, v: 60 }, { n: "Demo_Kofi", x: 10, y: 0, v: 50 }, { n: "Demo_Mateo", x: 0, y: 10, v: 70 }], tracks: [], traps: [] };
const a0 = live("/api/livemap", lm, 0), a2 = live("/api/livemap", lm, 2), a90 = live("/api/livemap", lm, 90);
const step = Math.max(...a0.cars.map((c, i) => Math.hypot(c.x - a2.cars[i].x, c.y - a2.cars[i].y)));
ok(a0.cars.length === 3 && step > 1 && step < 400, "livemap: three cars move a little every 2 seconds (" + step.toFixed(1) + ", under the 400 that resets a trail)");
ok(a90.cars.every((c, i) => c.n === lm.cars[i].n && Number.isFinite(c.x) && Number.isFinite(c.y) && c.v >= 0), "livemap: names stay, positions are numbers");
const sq = [[0, 0], [100, 0], [100, 100], [0, 100]];
ok(same(along(sq, 0), [0, 0]) && same(along(sq, 0.25), [100, 0]) && same(along(sq, 0.5), [100, 100]) && same(along(sq, 1.25), [100, 0]), "along(): points round a loop");
ok(same(live("/api/livemap", { cars: [], tracks: [], traps: [] }, 5).cars, []), "livemap without cars stays empty");

// 9. The demo's own texts are listed for translation, and the real page has no demo code
const mockSrc = readFileSync(join(ROOT, "dashboard", "ui", "demo", "mock.js"), "utf8");
const listed = [...(/DEMO_TEXTS\s*=\s*\[([\s\S]*?)\];/.exec(mockSrc) || ["", ""])[1].matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(m => m[1]);
ok(listed.length === 8, "DEMO_TEXTS has the 8 texts");
ok([DEMO_MSG, NOT_IN_DEMO, OPEN_MSG, mb.error].every(t => listed.includes(t)), "the messages of mock-core.js and the mod browser note are in DEMO_TEXTS");
const webui = join(ROOT, "dashboard", "webui.html");
if (existsSync(webui)) {
  const w = readFileSync(webui, "utf8");
  ok(!w.includes(DEMO_MSG) && !w.includes("mock-core") && !w.includes("demobar"), "dashboard/webui.html has no demo code");
}
const idx = join(ROOT, "docs", "demo", "index.html");
if (existsSync(idx)) {
  const d = readFileSync(idx, "utf8");
  const head = d.slice(0, d.indexOf("</head>"));
  ok(/^<!DOCTYPE html>\s*<html[^>]*>\s*<head>\s*<meta charset="utf-8">\s*<meta http-equiv="Content-Security-Policy"/.test(d), "docs/demo: the CSP meta tag comes right after <meta charset>");
  ok(head.includes('<meta name="robots" content="noindex, nofollow">') && !d.includes("__NONCE__") && !d.includes("__SCRIPT_HASH__")
    && !head.includes("manifest") && !head.includes("apple-touch-icon"), "docs/demo: noindex, no placeholders, no manifest links");
  const { createHash } = await import("node:crypto");
  const js = (/<script nonce="demo">([\s\S]*)<\/script>\n<\/body>/.exec(d) || [])[1] || "";
  const h = "sha256-" + createHash("sha256").update(js, "utf8").digest("base64");
  ok(js.length > 1000 && head.includes("script-src '" + h + "' https://gc.zgo.at;"), "docs/demo: the CSP hash matches the inline script");
}

// 10. Safety review fixes (wave 3): links stopped every way they open, app links, changes to any address,
// the session always there, the CSP and the counter line, no demo data in the real page
const L = (type, button) => ({ type, button });
const GH = "https://github.com/Csabika-dev/beammp-easyserver/issues/new?title=x&body=y";
ok(linkStop(L("click", 0), GH, HERE, SITE).kind === "change" && linkStop(L("auxclick", 1), GH, HERE, SITE).kind === "change"
  && linkStop(L("contextmenu", 2), GH, HERE, SITE).kind === "change" && linkStop(L("dragstart"), GH, HERE, SITE).kind === "change",
  "a GitHub issue link is stopped on click, middle click, the right-click menu and dragging");
ok(linkStop(L("dragstart"), GH, HERE, SITE).toast === false && linkStop(L("contextmenu", 2), GH, HERE, SITE).toast === true, "dragging shows no message, the right-click menu does");
ok(linkStop(L("auxclick", 1), "/api/export?srv=main", HERE, SITE).kind === "open" && linkStop(L("auxclick", 1), "http://192.168.1.20:30815/", HERE, SITE).kind === "open",
  "a middle click on a server link or a made-up LAN address is stopped too");
ok(linkStop(L("click", 1), GH, HERE, SITE).kind === "" && linkStop(L("auxclick", 2), GH, HERE, SITE).kind === "" && linkStop(L("mousedown", 0), GH, HERE, SITE).kind === "",
  "other buttons and events are left alone");
ok(linkStop(L("auxclick", 1), "https://www.beamng.com/resources/", HERE, SITE).kind === "" && linkStop(L("contextmenu", 2), "../#start", HERE, SITE).kind === "",
  "normal outside links and the website keep their right-click menu and middle click");
ok(["easyserver://connect?url=http%3A%2F%2F192.168.1.20%3A30815%2F&fp=", "otpauth://totp/x?secret=ABC", "intent://x#Intent;end", "steam://connect/203.0.113.5"]
  .every(h => linkKind(h, HERE, SITE) === "open"), "app links (easyserver://, otpauth://, intent:, steam://) are stopped");
ok(["blob:https://csabika-dev.github.io/123", "data:text/plain,x", "about:blank"].every(h => linkKind(h, HERE, SITE) === ""), "blob:, data: and about: links (made in the page) may go");
ok(inPage("GET", "/api/overview", HERE) && inPage("POST", "/api/x", HERE) && inPage("POST", "/somewhere", HERE) && inPage("PUT", "api/mods/upload", HERE)
  && inPage("DELETE", "https://evil.example.org/x", HERE) && inPage("post", "https://easyserver.goatcounter.com/count", HERE), "every change goes to the mock, whatever the address");
ok(!inPage("GET", "./lang/de.json", HERE) && !inPage("GET", "/whatsnew.json", HERE) && !inPage("HEAD", "https://gc.zgo.at/count.v5.js", HERE) && !inPage("GET", "https://api.example.org/api/x", HERE),
  "only GETs of files (not /api/) may reach the network");
setFixtures({ "/api/overview": { status: { state: "running" } } });
const ses0 = answer("GET", "/api/session");
ok(ses0.status === 200 && ses0.json.logged_in === true && ses0.json.needs_setup === false && ses0.json.role === "owner",
  "without a session fixture the session is still answered (no error or login screen)");
ok(answer("GET", "/api/power/offline").json.topic === "", "without a power/offline fixture: no topic");
setFixtures(base, demo);

const demoHead = readFileSync(join(ROOT, "dashboard", "ui", "demo", "head.html"), "utf8");
const csp = (/http-equiv="Content-Security-Policy" content="([^"]*)"/.exec(demoHead) || [])[1] || "";
const CSP_WANT = "default-src 'none'; script-src '__SCRIPT_HASH__' https://gc.zgo.at; style-src 'unsafe-inline'; img-src 'self' data: https://easyserver.goatcounter.com; connect-src 'self' https://easyserver.goatcounter.com; base-uri 'none'; form-action 'none'";
ok(csp === CSP_WANT, "demo/head.html: the CSP is exactly the policy of demo.md (no other host)");
const hosts = [...demoHead.matchAll(/(?:src|href)="(https?:\/\/[^"]+)"/g)].map(m => new URL(m[1]).host);
ok(hosts.every(h => h === "gc.zgo.at") && !/<link[^>]+(manifest|apple-touch-icon|stylesheet|preconnect|prefetch)/.test(demoHead), "demo/head.html loads nothing but GoatCounter's script (no manifest, fonts or style sheets)");
const gcLine = l => (l.split("\n").find(x => x.includes("gc.zgo.at/count")) || "").trim();
ok(gcLine(demoHead) && gcLine(demoHead) === gcLine(readFileSync(join(ROOT, "site", "build.mjs"), "utf8")), "the GoatCounter line is the website's own (same address and integrity)");
if (existsSync(webui)) {
  const w = readFileSync(webui, "utf8");
  ok(!w.includes("This is a demo") && !w.includes("Demo_Lena") && !w.includes("fixtures.demo") && !w.includes("__DEMO_") && !w.includes("demo-install"), "dashboard/webui.html has no demo text, fixture or banner code");
}
if (existsSync(idx)) {
  const d = readFileSync(idx, "utf8");
  const js = (/<script nonce="demo">([\s\S]*)<\/script>\n<\/body>/.exec(d) || [])[1] || "";
  ok(js.length > 1000 && !js.includes("\r") && !js.includes("\0"), "docs/demo: no carriage return in the script (the browser would change it, and the CSP hash would no longer fit)");
  const tags = [...d.slice(0, d.indexOf("<script nonce=\"demo\">")).matchAll(/<(script|link|img|iframe|form|base|object|embed)\b[^>]*>/gi)].map(m => m[0]);
  ok(tags.every(t => /^<link rel="icon" href="data:/.test(t) || /src="https:\/\/gc\.zgo\.at\/count\.v5\.js"/.test(t)), "docs/demo: outside the script only the data: icon and GoatCounter's script (" + tags.length + " tags)");
}

// 10b. (security fix demo-1) hideLink: a GitHub issue or mail link keeps no real address in the demo page
{
  const el = (h, tag = "A") => { const at = new Map(h === null ? [] : [["href", h]]);
    return { tagName: tag, getAttribute: k => at.has(k) ? at.get(k) : null, setAttribute: (k, v) => { at.set(k, String(v)); } }; };
  const gh = el(GH), adv = el("https://github.com/Csabika-dev/beammp-easyserver/security/advisories/new"), mail = el("mailto:a@example.com?subject=x");
  ok(hideLink(gh, HERE, SITE) && gh.getAttribute("href") === HIDDEN_HREF && hideLink(adv, HERE, SITE) && hideLink(mail, HERE, SITE)
    && adv.getAttribute("href") === HIDDEN_HREF && mail.getAttribute("href") === HIDDEN_HREF, "hideLink: GitHub issue, security advisory and mail links lose their address");
  ok(!hideLink(gh, HERE, SITE) && gh.getAttribute("href") === HIDDEN_HREF, "hideLink: a hidden link is left as it is");
  const keep = ["https://www.beamng.com/resources/", "../#start", "#logs", "/api/export?srv=main", "https://github.com/Csabika-dev/beammp-easyserver/blob/main/CHANGELOG.md"];
  ok(keep.every(h => { const a = el(h); return !hideLink(a, HERE, SITE) && a.getAttribute("href") === h; }), "hideLink: every other link keeps its address");
  ok(!hideLink(el(GH, "LINK"), HERE, SITE) && !hideLink(el(null), HERE, SITE) && !hideLink(null, HERE, SITE), "hideLink: only <a> elements with an address");
  const opened = new URL(HIDDEN_HREF, HERE), here = new URL(HERE);
  ok(opened.origin === here.origin && opened.pathname === here.pathname, "the hidden address is the demo page itself (a long press can open nothing else)");
  ok(linkKind(HIDDEN_HREF, HERE, SITE) === "change" && linkStop(L("click", 0), HIDDEN_HREF, HERE, SITE).kind === "change"
    && linkStop(L("click", 0), HIDDEN_HREF, HERE, SITE).toast === true, "a click on a hidden link is stopped with the demo message");
  ok(linkKind("#logs", HERE, SITE) === "" && linkKind("#demo-linkx", HERE, SITE) === "", "other #page links still open");
}

// 11. mock.js itself, in a small fake browser: nothing but GETs of files reaches the network, links are stopped,
// only display choices are stored, action hashes and ?srv= are gone before the app starts
{
  const net = [], xhrs = [], listeners = {};
  let href = "https://csabika-dev.github.io/beammp-easyserver/demo/?lang=de&srv=other#team=abc123";
  const g = globalThis;
  g.window = g;
  Object.defineProperty(g, "location", { configurable: true, value: {
    get href() { return href; }, get origin() { return new URL(href).origin; }, get pathname() { return new URL(href).pathname; },
    get hash() { return new URL(href).hash; }, get search() { return new URL(href).search; } } });
  g.history = { state: null, replaceState: (s, t, u) => { href = new URL(u, href).href; } };
  class FakeStorage { constructor() { this.m = new Map(); } getItem(k) { return this.m.has(k) ? this.m.get(k) : null; } setItem(k, v) { this.m.set(String(k), String(v)); } }
  g.Storage = FakeStorage; g.localStorage = new FakeStorage(); g.sessionStorage = new FakeStorage();
  g.addEventListener = (t, f) => { (listeners[t] = listeners[t] || []).push(f); };
  g.fetch = async (input, init = {}) => { net.push([String((init && init.method) || "GET").toUpperCase(), String(input && input.url || input)]); return new Response("{}"); };
  g.XMLHttpRequest = class { open(m, u) { xhrs.push([m, u]); } send() {} setRequestHeader() {} };
  const observers = [];
  g.MutationObserver = class { constructor(f) { this.f = f; observers.push(this); } observe(target, opts) { this.opts = opts || {}; } };
  let cached = 0;
  g.caches = { open: async () => ({ put: async () => { cached++; } }) };
  g.Notification = function () {};
  const el = () => ({ setAttribute() {}, addEventListener() {}, append() {}, replaceWith() {}, before() {}, className: "" });
  let banner = 0;
  g.document = { documentElement: { lang: "en" }, title: "BeamMP EasyServer", body: { prepend: () => { banner++; } },
    querySelector: () => null, getElementById: () => ({ before: () => { banner++; } }), createElement: el };
  await import("../dashboard/ui/demo/mock.js");
  setFixtures(base, demo);
  const u = new URL(href);
  ok(u.hash === "#overview" && !u.searchParams.has("srv") && u.searchParams.get("lang") === "de", "mock.js: #team= and ?srv= are gone before the app starts, ?lang= stays");
  ok(localStorage.getItem("es-lang") === "de", "mock.js: ?lang=de is saved as the first language");
  localStorage.setItem("es_pi_user", "someone"); localStorage.setItem("es-remember", "1"); localStorage.setItem("es-theme", "dark");
  sessionStorage.setItem("x", "1");
  ok(localStorage.getItem("es_pi_user") === null && localStorage.getItem("es-remember") === null && localStorage.getItem("es-theme") === "dark",
    "mock.js: localStorage keeps only display choices");
  ok(banner === 1 && document.title === "Demo - BeamMP EasyServer", "mock.js: the banner is drawn and the tab name starts with \"Demo - \"");
  const r1 = await fetch("/api/overview?srv=main"), r2 = await fetch("/api/password", { method: "POST", body: "{\"pw\":\"secret\"}" });
  const r3 = await fetch("/not-api/save", { method: "POST", body: "x" }), r4 = await fetch(new Request("https://evil.example.org/x", { method: "PUT", body: "x" }));
  const r5 = await fetch("api/mods/upload?name=a.zip", { method: "PUT", body: "x" });
  ok(r1.status === 200 && r2.status === 400 && (await r2.json()).error === DEMO_MSG && r3.status === 400 && r4.status === 400 && r5.status === 400,
    "mock.js fetch: /api/ GETs answered, every change refused with the demo message, whatever the address");
  await fetch("/whatsnew.json"); await fetch("/lang/de.json"); await fetch("https://gc.zgo.at/count.v5.js");
  ok(net.length === 3 && net.every(([m]) => m === "GET") && !net.some(([, x]) => x.includes("/api/")), "mock.js fetch: only GETs of files reach the network (" + net.map(n => n[1]).join(", ") + ")");
  const sent = new XMLHttpRequest(); sent.open("PUT", "/api/mods/upload?name=a.zip");
  const other = new XMLHttpRequest(); other.open("POST", "https://evil.example.org/x");
  ok(xhrs.length === 0, "mock.js XMLHttpRequest: an upload and a POST to another address never open a real request");
  await (await caches.open("es-shell-v2")).put("/__wake.json", new Response("{}"));
  ok(cached === 0 && (await Notification.requestPermission()) === "denied", "mock.js: Cache Storage keeps nothing, the notification prompt says no");
  const link = h => ({ closest: s => s === "a[href]" ? { href: new URL(h, href).href, closest: () => null } : null });
  const fire = (type, h, button) => { let stopped = false; const e = { type, button, target: link(h), preventDefault: () => { stopped = true; }, stopPropagation() {} };
    for (const f of listeners[type] || []) f(e); return stopped; };
  ok(fire("click", GH, 0) && fire("auxclick", GH, 1) && fire("contextmenu", GH, 2) && fire("dragstart", GH) && fire("click", "mailto:a@example.com", 0),
    "mock.js: a GitHub issue or mail link is stopped on click, middle click, right-click menu and drag");
  ok(fire("click", "/api/backups/download?file=a.zip", 0) && !fire("click", "https://www.beamng.com/", 0) && !fire("auxclick", "#logs", 1),
    "mock.js: server links are stopped, other links work");
  // (security fix demo-1) the GitHub link of the feedback dialog keeps no real address: nothing to long-press or copy
  const linkObs = observers.find(o => o.opts && o.opts.childList && (o.opts.attributeFilter || []).includes("href"));
  ok(!!linkObs && linkObs.opts.subtree === true && linkObs.opts.attributes === true, "mock.js: one observer watches every new link and every href change");
  const fakeA = h => {
    const at = new Map([["href", h], ["target", "_blank"]]);
    const a = { nodeType: 1, tagName: "A", at, getAttribute: k => at.has(k) ? at.get(k) : null, setAttribute: (k, v) => { at.set(k, String(v)); },
      querySelectorAll: () => [], get href() { return new URL(at.get("href"), href).href; } };
    a.closest = s => s === "a[href]" ? a : null;
    return a;
  };
  const ghA = fakeA(GH + "&labels=bug"), siteA = fakeA("https://www.beamng.com/"), mailA = fakeA("mailto:team@example.com?body=x");
  const dialog = { nodeType: 1, tagName: "DIV", getAttribute: () => null, querySelectorAll: s => s === "a[href]" ? [ghA, siteA, mailA] : [] };
  linkObs.f([{ type: "childList", addedNodes: [{ nodeType: 3 }, dialog] }]);
  const noAddress = a => [...a.at.values()].every(v => !/github\.com|mailto:|example\.com/i.test(v));
  ok(ghA.getAttribute("href") === HIDDEN_HREF && noAddress(ghA) && mailA.getAttribute("href") === HIDDEN_HREF && noAddress(mailA),
    "mock.js: a drawn GitHub issue link and a mail link get \"" + HIDDEN_HREF + "\" instead of their address");
  ok(siteA.getAttribute("href") === "https://www.beamng.com/", "mock.js: other links keep their address");
  ghA.setAttribute("href", GH + "&body=typed"); linkObs.f([{ type: "attributes", target: ghA, attributeName: "href" }]);
  ok(ghA.getAttribute("href") === HIDDEN_HREF && noAddress(ghA), "mock.js: when the page writes the address again (each key press), it is taken away again");
  const fireOn = (type, a, button) => { let stopped = false; const e = { type, button, target: a, preventDefault: () => { stopped = true; }, stopPropagation() {} };
    for (const f of listeners[type] || []) f(e); return stopped; };
  ok(fireOn("click", ghA, 0) && fireOn("auxclick", ghA, 1) && fireOn("contextmenu", ghA, 2) && fireOn("dragstart", ghA),
    "mock.js: the hidden link is still stopped on click, middle click, right-click menu and drag");
  ok(linkStop(L("click", 0), ghA.href, href, SITE).kind === "change" && linkStop(L("click", 0), ghA.href, href, SITE).toast === true,
    "mock.js: a click on the hidden link still shows the demo message");
  for (const [h, want] of [["#team=zzz", "#overview"], ["#approve=Demo_Lena", "#overview"], ["#logs", "#logs"]]) {
    href = new URL(h, href).href; for (const f of listeners.hashchange || []) f({});
    ok(new URL(href).hash === want, "mock.js: a later " + h + " becomes " + want);
  }
}


// 10. EasyServer's own version: never fixed in the fixtures (the demo is built again for every release), always the
// build's version in the answers, the same everywhere, and the Updates page offers no update
{
  const EASY = (/^EASY_VERSION\s*=\s*"([^"]+)"/m.exec(readFileSync(join(ROOT, "dashboard", "dashboard.py"), "utf8")) || [])[1];
  ok(!!EASY, "EASY_VERSION is in dashboard.py: " + EASY);
  // a) the fixture files: "@version" at every place in VERSION_AT and in the feedback report's first line
  const at = (o, keys) => keys.reduce((x, k) => (x && typeof x === "object" ? x[k] : undefined), o);
  for (const [name, file] of [["fixtures.base.json", base], ["fixtures.demo.json", demo]]) {
    for (const [route, list] of Object.entries(VERSION_AT)) for (const keys of list) {
      const v = file[route] === undefined ? undefined : at(file[route], keys);
      ok(v === undefined || v === VERSION_TOKEN, name + " " + route + " " + keys.join(".") + " is \"" + VERSION_TOKEN + "\" (or not set), not a fixed version: " + v);
    }
    const fb = file["/api/feedback/report"];
    for (const sec of (fb && fb.sections) || []) if (sec.id === "about")
      ok(sec.text.startsWith("EasyServer " + VERSION_TOKEN + "\n"), name + " feedback report: \"EasyServer " + VERSION_TOKEN + "\", not a fixed version");
    // no text names a fixed EasyServer version ("EasyServer 1.27.0", "Dashboard 1.27.0"); "version" alone is also the
    // tunnel program's version (/api/tunnel), so only the keys of VERSION_AT are checked by name (above)
    const txt = JSON.stringify(file);
    const hit = txt.match(/(EasyServer|Dashboard|easyserver)[ -]v?\d+\.\d+\.\d+|"(easy_installed|easy_latest)": ?"\d+\.\d+\.\d+"/g) || [];
    ok(!hit.length, name + ": no fixed EasyServer version" + (hit.length ? ": " + hit.join(", ") : ""));
  }
  // b) the answers, with a made-up build version: every place says it, nothing older or newer is left
  const V = "9.8.7";
  setVersion(V);
  const routes = Object.keys(fixtures()).filter(k => k.startsWith("GET ")).map(k => k.slice(4));
  const left = [], fixed = [];
  for (const p of new Set(routes)) {
    const j = JSON.stringify(answer("GET", p).json);
    if (j.includes(VERSION_TOKEN)) left.push(p);
    // any 1.x.y outside first_version (the version the owner started with, older on purpose) is a stale EasyServer version
    const bad = j.replace(/"first_version":"[^"]*"/g, "").match(/(?<![\d.])1\.\d{1,2}\.\d+(?![\d.])/g);
    if (bad) fixed.push(p + " " + bad.join(","));
  }
  ok(routes.length > 100 && !left.length, "no \"" + VERSION_TOKEN + "\" is left in any answer (" + routes.length + " routes)" + (left.length ? ": " + left.join(", ") : ""));
  ok(!fixed.length, "no answer holds a fixed 1.x.y version besides first_version" + (fixed.length ? ": " + fixed.join("; ") : ""));
  const ses9 = answer("GET", "/api/session").json, up9 = answer("GET", "/api/updates").json, mc9 = answer("GET", "/api/machines").json;
  const st9 = answer("GET", "/api/statuspage").json, fb9 = answer("GET", "/api/feedback/report").json;
  ok(ses9.version === V && up9.easy_installed === V && up9.easy_latest === V && mc9.here.version === V && st9.preview.version === V,
    "session, updates (installed and latest), machines list and status page all say the build's version");
  ok(fb9.sections.find(s => s.id === "about").text.startsWith("EasyServer " + V + "\n"), "the feedback report's first line says the build's version");
  ok(typeof ses9.first_version === "string" && ses9.first_version !== V, "first_version stays older than the build (the \"New in\" card shows once)");
  // c) even a fixture with a fixed number at those places is answered with the build's version
  setFixtures({ "/api/updates": { easy_installed: "1.26.0", easy_latest: "1.30.0" }, "/api/machines": { here: { version: "1.26.0" }, machines: [] },
    "/api/statuspage": { preview: { version: "1.26.0" } }, "/api/session": { version: "1.26.0" },
    "/api/feedback/report": { sections: [{ id: "about", text: "EasyServer 1.26.0\nPython 3.12.7" }] } });
  const u = answer("GET", "/api/updates").json;
  ok(u.easy_installed === V && u.easy_latest === V && answer("GET", "/api/machines").json.here.version === V
    && answer("GET", "/api/statuspage").json.preview.version === V && answer("GET", "/api/session").json.version === V
    && answer("GET", "/api/feedback/report").json.sections[0].text === "EasyServer " + V + "\nPython 3.12.7",
    "a fixed version in a fixture is still answered with the build's version");
  ok(fillVersion({ a: ["x @version y"], "@version": 1 }, V)["@version"] === undefined && fillVersion("x @version y", V) === "x " + V + " y"
    && fillVersion("@version", null) === "@version", "fillVersion: fills texts and keys; without a version it changes nothing");
  setFixtures(base, demo);
  // d) the real build's version (what build.mjs passes in)
  setVersion(EASY);
  const u2 = answer("GET", "/api/updates").json;
  ok(u2.easy_installed === EASY && u2.easy_latest === EASY && answer("GET", "/api/session").json.version === EASY, "with the build's own version the Updates page is up to date: " + EASY);
  setVersion(null);
}

console.log(fails ? fails + " FAILED" : "all passed");
process.exit(fails ? 1 : 0);
