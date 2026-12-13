// The website demo's answers (1.27): pure functions, no DOM, so Node can test them (tests/demo_mock.test.mjs).
// mock.js (the browser side) sends every /api/... call here. Nothing in this file reads or keeps a request body.
//
// Fixture files (both are JSON objects, see dashboard/ui/README.md, "The website demo"):
//   fixtures.base.json  recorded from the test dashboard by tests/demo_record.py, then cleaned
//   fixtures.demo.json  written by hand: the made-up content, laid over the base file
// Each key is a route ("/api/overview"), a route with a query ("/api/players/profile?name=Demo_Lena"), or
// "POST /api/logs/explain" for one of the few read-only POSTs (SAFE_POSTS). Keys that don't start with "/" or
// "POST /" are notes and are never answered. The value is the JSON answer. A few keys at the top of an answer
// are notes for the tests and are taken out before answering (NOTE_KEYS); "_status" sets the HTTP status.
import base from "./fixtures.base.json" with { type: "json" };
import demo from "./fixtures.demo.json" with { type: "json" };
import { live } from "./live.js";

// These three are also in DEMO_TEXTS (mock.js), so tools/i18n.py lists them for translation. Keep them the same.
export const DEMO_MSG = "This is a demo, so nothing was changed. Install EasyServer to do this for real.";
export const NOT_IN_DEMO = "This part isn't in the demo.";
export const OPEN_MSG = "In the demo this would open a page or file of your own server.";

export const NOTE_KEYS = ["_status", "_free", "_optional", "_extra_ok", "_note"];
// Query values that never change the answer: the server picker (?srv=) and cache-busting values
export const DROP_PARAMS = ["srv", "_", "ts", "nocache", "cb"];
// POSTs that only read: they get a harmless answer, so their buttons feel real
export const SAFE_POSTS = {
  "/api/config/validate": { issues: [] },
  "/api/logs/explain": { explain: { id: "unknown_warn", level: "warning", title: "Warning",
    what: "A warning from BeamMP-Server - usually not serious on its own.", fix: "Only worth a look if it repeats a lot." } },
  "/api/notifications/read": { ok: true },
};
// Values that must hold, or the demo shows the wrong screen (a login, setup or licence screen, a reload loop,
// a write to the browser's cache). They are set again here, whatever the fixture says.
export const MUST = {
  "/api/session": { logged_in: true, needs_setup: false, license_ok: true, container: false, totp: false,
    easy_required: null, role: "owner", csrf: "demo", platform: "windows", mac: false },
  "/api/power/offline": { topic: "" },
};
// Set by build.mjs (EASY_VERSION in dashboard.py). The demo is built again for every release, so the fixtures never
// hold EasyServer's own version: they write "@version" (alone, or inside a text: "EasyServer @version"), and every
// answer gets the build's version there. The places in VERSION_AT are set as well, whatever the fixture says, so
// the Updates page always says "up to date" and the sidebar, machines list and status page agree.
/* global __DEMO_VERSION__ */
export let VERSION = typeof __DEMO_VERSION__ !== "undefined" ? __DEMO_VERSION__ : null;
export function setVersion(v) { VERSION = v; }                              // for the tests (Node has no build)
export const VERSION_TOKEN = "@version";
export const VERSION_AT = {
  "/api/session": [["version"]],
  "/api/machines": [["here", "version"]],
  "/api/statuspage": [["preview", "version"]],
  "/api/updates": [["easy_installed"], ["easy_latest"]],
};

const isObj = x => x !== null && typeof x === "object" && !Array.isArray(x);
// The merge rule: objects are merged key by key (deep); a list, a number, a text or null replaces the old value
export function merge(a, b) {
  if (!isObj(a) || !isObj(b)) return b === undefined ? a : b;
  const out = { ...a };
  for (const [k, v] of Object.entries(b)) out[k] = k in a ? merge(a[k], v) : v;
  return out;
}
const isRouteKey = k => k.startsWith("/") || k.startsWith("POST /");

// "a=1&b=" or URLSearchParams -> [[key, value], ...] without DROP_PARAMS and empty values, sorted
export function cleanQuery(q) {
  const p = q instanceof URLSearchParams ? q : new URLSearchParams(String(q || "").replace(/^\?/, ""));
  return [...p].filter(([k, v]) => !DROP_PARAMS.includes(k) && v !== "").sort((x, y) => x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0);
}

// Build the lookup table: { "GET /api/x": [{params, json}, ...], "POST /api/y": [...] }
export function makeTable(...files) {
  const all = files.reduce((acc, f) => {
    for (const [k, v] of Object.entries(f || {})) if (isRouteKey(k)) acc[k] = k in acc ? merge(acc[k], v) : v;
    return acc;
  }, {});
  const table = {};
  for (const [k, json] of Object.entries(all)) {
    const m = /^(?:(POST) )?([^?]+)(?:\?(.*))?$/.exec(k);
    if (!m) continue;
    const key = (m[1] || "GET") + " " + m[2];
    (table[key] = table[key] || []).push({ params: cleanQuery(m[3] || ""), json });
  }
  return table;
}

let TABLE = makeTable(base, demo);
export const T0 = Date.now();             // all "@-N" times are counted from the moment the page opened
export function setFixtures(...files) { TABLE = makeTable(...files); }      // for the tests
export function fixtures() { return TABLE; }

// The fixture for a call: the one whose query values are all in the call's query (the most of them wins),
// else the one without a query. undefined when there is none.
export function lookup(method, path, query) {
  const list = TABLE[method + " " + path];
  if (!list) return undefined;
  const have = cleanQuery(query);
  let best = null;
  for (const c of list) {
    if (!c.params.every(([k, v]) => have.some(([k2, v2]) => k2 === k && v2 === v))) continue;
    if (!best || c.params.length > best.params.length) best = c;
  }
  return best ? best.json : undefined;
}

const pad = n => String(n).padStart(2, "0");
// "@-3600": now minus 3600 seconds (a number, like the dashboard's own times); "@day-2": the date two days ago
export function times(x, nowMs = T0) {
  if (typeof x === "string") {
    let m = /^@([+-]\d+)$/.exec(x);
    if (m) return Math.floor(nowMs / 1000) + parseInt(m[1], 10);
    m = /^@day([+-]\d+)$/.exec(x);
    if (m) { const d = new Date(nowMs + parseInt(m[1], 10) * 86400000); return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
    return x;
  }
  if (Array.isArray(x)) return x.map(y => times(y, nowMs));
  if (isObj(x)) { const o = {}; for (const [k, v] of Object.entries(x)) o[k] = times(v, nowMs); return o; }
  return x;
}

// "@version" in any text (keys too) -> the build's version. Without a version (Node, before setVersion) it stays.
export function fillVersion(x, v = VERSION) {
  if (!v) return x;
  if (typeof x === "string") return x.split(VERSION_TOKEN).join(v);
  if (Array.isArray(x)) return x.map(y => fillVersion(y, v));
  if (isObj(x)) { const o = {}; for (const [k, y] of Object.entries(x)) o[fillVersion(k, v)] = fillVersion(y, v); return o; }
  return x;
}
function setAt(o, keys, v) {
  for (const k of keys.slice(0, -1)) { if (!isObj(o[k])) return; o = o[k]; }
  o[keys[keys.length - 1]] = v;
}

// Clean a fixture for answering: no notes, real times, the values that must hold, the live parts moving
function finish(path, json, nowMs, t) {
  let out = fillVersion(times(json, nowMs));
  let status = 200;
  if (isObj(out)) {
    if (Number.isInteger(out._status)) status = out._status;
    out = { ...out };
    for (const k of NOTE_KEYS) delete out[k];
    if (MUST[path]) out = merge(out, MUST[path]);
    // installed = latest = the build's version: the demo never offers an update and never goes stale
    // (times() made a fresh copy, so setting values here never changes the fixture table)
    if (VERSION && VERSION_AT[path]) for (const keys of VERSION_AT[path]) setAt(out, keys, VERSION);
    if (path === "/api/updates") {
      out.auto = merge(isObj(out.auto) ? out.auto : {}, { pending: false });   // else the Updates page reloads itself
    }
    if (path === "/api/feedback/report" && VERSION && Array.isArray(out.sections)) {
      out.sections = out.sections.map(s => (isObj(s) && typeof s.text === "string")
        ? { ...s, text: s.text.replace(/^EasyServer \d+\.\d+\.\d+/, "EasyServer " + VERSION) } : s);
    }
  }
  if (status === 401) status = 403;       // a 401 makes the page show the login screen
  return { status, json: live(path, out, Math.max(0, (t - nowMs) / 1000)) };
}

// The answer to one call: {status, json}, plus missing: true when a GET has no fixture (mock.js warns).
// method: "GET", "POST" ...; path: "/api/x" (no query); query: "a=1&b=2" or URLSearchParams.
// opts.now: the time the page opened (ms), opts.t: the time of this call (ms), both for the tests.
export function answer(method, path, query = "", opts = {}) {
  const m = String(method || "GET").toUpperCase();
  const nowMs = opts.now ?? T0, t = opts.t ?? Date.now();
  if (m === "GET" || m === "HEAD") {
    let json = lookup("GET", path, query);
    // The session (and the cache topic) are always answered: without them the page would show its error screen
    if (json === undefined && MUST[path]) json = {};
    if (json === undefined) return { status: 404, json: { ok: false, error: NOT_IN_DEMO }, missing: true };
    return finish(path, json, nowMs, t);
  }
  if (m === "POST" && path in SAFE_POSTS) {
    const json = lookup("POST", path, query);
    return finish(path, json === undefined ? SAFE_POSTS[path] : json, nowMs, t);
  }
  // Every other change (POST, PUT, DELETE, uploads): refused with the demo message. 400 is a status the page
  // treats as a plain error (it shows data.error as a red toast); 401, 403, 404, 409, 422 and 500 mean more.
  return { status: 400, json: { ok: false, demo: true, error: DEMO_MSG } };
}

// Hashes that boot() treats as actions (a team invite, Discord sign-in, stopping alerts, approving a player).
// In the demo they would draw a "Join the team" or sign-in form on the official website: they become #overview.
export const ACTION_HASH = /^#?(team|dc|dc_err|ack|approve)=/;
export function cleanHash(h) {
  return ACTION_HASH.test(String(h || "")) ? "#overview" : String(h || "");
}

// Display choices are the only things the demo may keep in the browser (the website's address is shared)
export const KEEP_KEYS = ["es-lang", "es-theme", "es-look", "es-server", "es-news-seen", "es-modsort", "es-config-mode",
  "es-router", "es_settings_level"];
export function keepKey(k) {
  k = String(k);
  return KEEP_KEYS.includes(k) || k.startsWith("es-fold:");
}

// A link the demo stops: "change" (it would post demo data as a real GitHub issue or open a mail), "open"
// (a page or file of the visitor's own server), or "" (it may open).
// href: the link's full address; here: the page's address; siteRoot: the website's path ("/beammp-easyserver/").
const SERVER_PATH = /^\/(api|player|leaderboard|status|overlay|lang)(\/|$|\?)/;
const LOCAL_HOST = /^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|203\.0\.113\.\d+|198\.51\.100\.\d+|192\.0\.2\.\d+|\[[^\]]*\]|.*\.local|(.*\.)?example\.(com|org|net))$/i;
export function linkKind(href, here, siteRoot) {
  let u, h;
  try { h = new URL(here); u = new URL(href, h); } catch (e) { return ""; }
  if (u.protocol === "mailto:") return "change";
  if (/^(www\.)?github\.com$/i.test(u.hostname) && /^\/csabika-dev\/beammp-easyserver\/(issues\/new|security\/advisories\/new)/i.test(u.pathname)) return "change";
  // An app link (easyserver://connect?url=..., otpauth://, intent:, ...) would start an app on the visitor's
  // phone or computer with a made-up address of "your" server. Only the page's own kinds of link may go.
  if (["blob:", "data:", "about:", "javascript:"].includes(u.protocol)) return "";
  if (u.protocol !== "http:" && u.protocol !== "https:") return "open";
  if (u.origin === h.origin) {
    if (u.pathname === h.pathname) return u.hash === HIDDEN_HREF ? "change" : "";   // a #page link inside the demo
    if (SERVER_PATH.test(u.pathname)) return "open";
    return u.pathname.startsWith(siteRoot) ? "" : "open";
  }
  return LOCAL_HOST.test(u.hostname) ? "open" : "";          // a made-up address of "your" server
}

// (1.27 security fix demo-1) A "change" link (a GitHub issue filled in with the demo's report, a mail) keeps no
// real address in the page: mock.js puts HIDDEN_HREF in its place as soon as the page draws it. So a long press on
// an iPhone, "Copy link" or a menu that mock.js can't catch only finds the demo page itself. A click still shows
// DEMO_MSG (linkKind gives "change" for HIDDEN_HREF), and the link stays a link for the Tab key.
// a: the link element (getAttribute/setAttribute). Returns true when it changed the link.
export const HIDDEN_HREF = "#demo-link";
export function hideLink(a, here, siteRoot) {
  if (!a || a.tagName !== "A" || typeof a.getAttribute !== "function") return false;
  const raw = a.getAttribute("href");
  if (!raw || raw === HIDDEN_HREF || linkKind(raw, here, siteRoot) !== "change") return false;
  a.setAttribute("href", HIDDEN_HREF);
  return true;
}

// What mock.js does with a mouse or keyboard event on a link: "" (let it go) or the link's kind (stop it).
// A stopped link is stopped every way it can open: a click (also with Ctrl, Shift or Cmd: a new tab or window),
// a middle click (auxclick), the right-click menu ("Open in new tab") and dragging it to the tab bar.
// ev: {type, button}; toast: whether to show the message (not while dragging).
export const LINK_EVENTS = ["click", "auxclick", "contextmenu", "dragstart"];
export function linkStop(ev, href, here, siteRoot) {
  if (!ev || !LINK_EVENTS.includes(ev.type)) return { kind: "", toast: false };
  if (ev.type === "click" && ev.button !== undefined && ev.button !== 0) return { kind: "", toast: false };
  if (ev.type === "auxclick" && ev.button !== 1) return { kind: "", toast: false };
  const kind = linkKind(href, here, siteRoot);
  return { kind, toast: !!kind && ev.type !== "dragstart" };
}

// Whether a fetch or XMLHttpRequest is answered in the page (true) or may go to the network (false: only
// GET and HEAD of the page's own files and GoatCounter, and the CSP still decides). Any other method is
// answered in the page whatever the address, so no request body (a typed password, an uploaded file) ever
// leaves the browser, even if a page called a path without "/api/".
export function inPage(method, url, here) {
  let u;
  try { u = new URL(url, here); } catch (e) { return true; }
  const m = String(method || "GET").toUpperCase();
  if (m !== "GET" && m !== "HEAD") return true;
  return u.origin === new URL(here).origin && u.pathname.startsWith("/api/");
}
