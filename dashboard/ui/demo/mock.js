// The website demo, browser side (1.27). entry.jsx imports this file first, so all of it runs before legacy.js
// and main.jsx load: those read ?srv= and ask for /api/session as soon as they load.
// It answers the page's calls in the browser (fetch and the one XMLHttpRequest), stops links that would change
// something or open the visitor's own server, keeps only display choices in localStorage, and draws the banner.
// The page's Content-Security-Policy (demo/head.html, filled in by build.mjs) lets it reach nothing else.
import { DEMO_MSG, LINK_EVENTS, OPEN_MSG, answer, cleanHash, hideLink, inPage, keepKey, linkStop } from "./mock-core.js";

// The demo's own English texts. tools/i18n.py reads this list (each "..." text), so "missing <code>" lists them.
// The first three must stay the same as DEMO_MSG, NOT_IN_DEMO and OPEN_MSG in mock-core.js; the mod browser note
// is the "error" of the /api/modbrowser fixture. "The demo needs JavaScript." can't be translated (no script).
export const DEMO_TEXTS = [
  "This is a demo, so nothing was changed. Install EasyServer to do this for real.",
  "This part isn't in the demo.",
  "In the demo this would open a page or file of your own server.",
  "In the demo the mod browser is empty. On your own server it lists mods from the official BeamNG repository.",
  "Demo",
  "This is a demo with made-up data. Click around as much as you like: nothing you do here changes anything or reaches a real server.",
  "Install EasyServer",
  "Back to the website",
];
const [, , , , PILL, BANNER, INSTALL, BACK] = DEMO_TEXTS;
const SITE_LANGS = ["de", "es", "hu", "pl"];          // the website's own language pages (en is the root)
const SITE_ROOT = new URL("../", location.href).pathname;   // "/beammp-easyserver/" on GitHub Pages
/* global __DEMO_LANGS__ */
const LANGS = typeof __DEMO_LANGS__ !== "undefined" ? __DEMO_LANGS__ : [];   // [{code, name}], from build.mjs

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/* ---------------- localStorage: only display choices (the website's address is shared by all its pages) */
try {
  const set0 = Storage.prototype.setItem;
  Storage.prototype.setItem = function (k, v) {
    if (this === window.localStorage && !keepKey(k)) return;     // dropped: typed text, "remember me" ...
    return set0.call(this, k, v);
  };
} catch (e) {}

/* ---------------- the address: ?lang=, ?srv= and the action hashes, before the app reads them */
const isLang = c => /^[a-z]{2}(-[a-z]{2})?$/.test(c);
{
  const u = new URL(location.href), lang = (u.searchParams.get("lang") || "").toLowerCase();
  try { if (isLang(lang) && !localStorage.getItem("es-lang")) localStorage.setItem("es-lang", lang); } catch (e) {}
}
function cleanAddress() {
  const u = new URL(location.href);
  const hash = cleanHash(u.hash);
  if (!u.searchParams.has("srv") && hash === u.hash) return;
  u.searchParams.delete("srv");
  history.replaceState(history.state, "", u.pathname + u.search + hash);
}
cleanAddress();
// Added before the app's own listener (app.jsx), so a #team=... typed later is gone before boot() could see it
window.addEventListener("hashchange", cleanAddress, true);
window.addEventListener("popstate", cleanAddress, true);

/* ---------------- toasts: legacy.js is loaded by the time anyone clicks */
const toast = msg => import("../src/legacy.js").then(L => L.toast(msg, 7000, "error"), () => {});

/* ---------------- fetch */
const fetch0 = window.fetch.bind(window);
window.fetch = async (input, init) => {
  init = init || {};
  const href = typeof input === "string" ? input : input instanceof URL ? input.href : input && input.url;
  const method = String(init.method || (input instanceof Request ? input.method : "GET")).toUpperCase();
  let u;
  try { u = new URL(href, location.href); } catch (e) { throw new TypeError("Failed to fetch"); }
  // Every /api/ call, and every change (POST, PUT, DELETE ...) to any address, is answered here; the body is never read
  if (inPage(method, u.href, location.href)) {
    const r = answer(method, u.pathname, u.searchParams);
    if (r.missing) console.warn("Demo: no fixture for GET " + u.pathname + u.search + " - add it to dashboard/ui/demo/fixtures.demo.json");
    return json(r.status, r.json);
  }
  if (u.origin !== location.origin) return fetch0(input, init);
  const p = u.pathname;
  if (p === "/lang/index.json") return json(200, { languages: LANGS });
  const lm = /^\/lang\/([a-z]{2}(?:-[a-z]{2})?)\.json$/.exec(p);
  if (lm) return fetch0("./lang/" + lm[1] + ".json", { cache: "no-cache" });
  if (p === "/whatsnew.json") return fetch0("./whatsnew.json", { cache: "no-cache" }).catch(() => json(200, { version: "", languages: {} }));
  if (p === "/sw.js") return new Response("", { status: 404 });
  return fetch0(input, init);
};

/* ---------------- XMLHttpRequest: only the mod upload uses it. It never reads the file. */
{
  const X0 = window.XMLHttpRequest;
  class DemoXHR {
    constructor() { this.upload = {}; this.readyState = 0; this.status = 0; this.responseText = ""; this._real = null; }
    open(method, url, ...rest) {
      let u = null; try { u = new URL(url, location.href); } catch (e) {}
      if (u && !inPage(method, u.href, location.href)) {     // a GET of something that is not /api/
        this._real = new X0(); this._real.open(method, url, ...rest); return;
      }
      this._method = method; this._path = u ? u.pathname : "/"; this._query = u ? u.searchParams : ""; this.readyState = 1;
    }
    setRequestHeader(k, v) { if (this._real) this._real.setRequestHeader(k, v); }
    getResponseHeader(k) { return this._real ? this._real.getResponseHeader(k) : /^content-type$/i.test(k) ? "application/json" : null; }
    abort() { if (this._real) this._real.abort(); this._aborted = true; }
    send(body) {
      if (this._real) {
        const r = this._real;
        for (const k of ["onload", "onerror", "onabort", "onreadystatechange", "ontimeout", "onprogress"]) if (this[k]) r[k] = e => { this._copy(); this[k](e); };
        for (const k of ["onprogress", "onload", "onerror"]) if (this.upload[k]) r.upload[k] = this.upload[k];
        return r.send(body);
      }
      setTimeout(() => {
        if (this._aborted) return;
        const ev = { lengthComputable: true, loaded: 1, total: 1 };
        try { this.upload.onprogress && this.upload.onprogress(ev); this.upload.onload && this.upload.onload(ev); } catch (e) {}
        const r = answer(this._method, this._path, this._query);
        this.status = r.status; this.responseText = JSON.stringify(r.json); this.response = this.responseText; this.readyState = 4;
        this.onreadystatechange && this.onreadystatechange();
        this.onload && this.onload();
      }, 300);
    }
    _copy() { const r = this._real; this.readyState = r.readyState; this.status = r.status; this.responseText = r.responseText; this.response = r.response; }
  }
  window.XMLHttpRequest = DemoXHR;
}

/* ---------------- browser features that would act on the website's address */
try {
  if (navigator.serviceWorker) Object.defineProperty(navigator.serviceWorker, "register", { value: () => Promise.resolve({}), configurable: true });
} catch (e) {}
try {
  if (window.Notification) {
    Object.defineProperty(Notification, "requestPermission", { value: () => Promise.resolve("denied"), configurable: true });
    Object.defineProperty(Notification, "permission", { get: () => "denied", configurable: true });
  }
} catch (e) {}
try {
  if (window.caches) {
    const none = { put: async () => {}, delete: async () => false, match: async () => undefined, add: async () => {}, addAll: async () => {}, keys: async () => [] };
    Object.defineProperty(window.caches, "open", { value: async () => none, configurable: true });
  }
} catch (e) {}

/* ---------------- links: GitHub issues and e-mail would post demo data; server links would open nothing */
// Stopped every way a link opens: click (also Ctrl/Shift/Cmd + click), middle click, right-click menu, dragging
const onLink = e => {
  const a = e.target && e.target.closest && e.target.closest("a[href]");
  if (!a || a.closest(".demobar")) return;
  const s = linkStop(e, a.href, location.href, SITE_ROOT);
  if (!s.kind) return;
  e.preventDefault(); e.stopPropagation();
  if (s.toast) toast(s.kind === "change" ? DEMO_MSG : OPEN_MSG);
};
for (const t of LINK_EVENTS) window.addEventListener(t, onLink, true);
// (security fix demo-1) An iPhone's long-press menu sends none of those events. So a GitHub issue or mail link keeps
// no real address at all: hideLink() puts "#demo-link" in its place whenever the page draws or changes it (the
// observer runs before the browser paints, so the real address is never on screen to press or copy).
const hideIn = n => {
  if (!n || n.nodeType !== 1) return;
  hideLink(n, location.href, SITE_ROOT);
  if (n.querySelectorAll) for (const a of n.querySelectorAll("a[href]")) hideLink(a, location.href, SITE_ROOT);
};
new MutationObserver(list => {
  for (const m of list) {
    if (m.type === "attributes") hideLink(m.target, location.href, SITE_ROOT);
    else for (const n of m.addedNodes) hideIn(n);
  }
}).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["href"] });
hideIn(document.documentElement);

/* ---------------- the banner (drawn again after each language change, so the translator sees new nodes) */
const siteHome = () => {
  const l = (document.documentElement.lang || "en").slice(0, 2).toLowerCase();
  return SITE_ROOT + (SITE_LANGS.includes(l) ? l + "/" : "");
};
function drawBanner() {
  const old = document.querySelector(".demobar");
  const bar = document.createElement("div");
  bar.className = "demobar"; bar.setAttribute("role", "region"); bar.setAttribute("aria-label", PILL);
  const pill = document.createElement("span"); pill.className = "pill demopill"; pill.textContent = PILL;
  const txt = document.createElement("span"); txt.className = "demotext"; txt.textContent = BANNER;
  const go = document.createElement("a"); go.className = "btn primary sm"; go.href = siteHome() + "#start"; go.textContent = INSTALL;
  go.addEventListener("click", () => {
    try { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path: "demo-install", title: "Install from the demo", event: true }); } catch (e) {}
  });
  const back = document.createElement("a"); back.className = "demoback small"; back.href = siteHome(); back.textContent = BACK;
  bar.append(pill, txt, go, back);
  if (old) old.replaceWith(bar);
  else { const root = document.getElementById("root"); if (root) root.before(bar); else document.body.prepend(bar); }
}
drawBanner();
new MutationObserver(drawBanner).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

/* ---------------- the tab name starts with "Demo - " */
{
  const fix = () => { if (!document.title.startsWith("Demo - ")) document.title = "Demo - " + document.title; };
  fix();
  const t = document.querySelector("title");
  if (t) new MutationObserver(fix).observe(t, { childList: true, characterData: true, subtree: true });
}
