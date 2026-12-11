// A translated text must not be translated a second time when our own change fires the MutationObserver
// (1.26: "Port megnyitása a routeren" became "megnyitása a routeren port" through the pattern "Port {}").
// Runs the language part of dashboard/ui/src/legacy.js with a tiny fake page:  node tests/translate_once.test.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";

const src = readFileSync(new URL("../dashboard/ui/src/legacy.js", import.meta.url), "utf8");
const part = src.slice(src.indexOf('let LANG = "en"'), src.indexOf("// The browser's own boxes"));
let fails = 0; const ok = (c, m) => { if (!c) { fails++; console.log("FAIL", m); } else console.log("ok", m); };

// fake page: changes are queued like a real MutationObserver and delivered by flush()
let observer = null, queue = [];
const flush = () => { for (let i = 0; queue.length && i < 20; i++) { const q = queue; queue = []; observer(q); } };
const el = { nodeType: 1, closest: () => null, matches: () => false, attrs: {},
  getAttribute(a) { return this.attrs[a] ?? null; },
  setAttribute(a, v) { this.attrs[a] = v; queue.push({ type: "attributes", target: this, attributeName: a }); } };
const text = v => ({ nodeType: 3, parentElement: el, _v: v,
  get nodeValue() { return this._v; }, set nodeValue(x) { this._v = x; queue.push({ type: "characterData", target: this }); } });
let files = {};
const ctx = {
  store: { get: (k, d) => d, set() {} }, navigator: { languages: ["en"] },
  document: { documentElement: {} }, NodeFilter: {},
  MutationObserver: class { constructor(f) { observer = f; } observe() {} },
  fetch: async u => { const c = u.split("/").pop().replace(".json", ""); return { ok: true, json: async () => ({ strings: files[c] }) }; },
};
vm.createContext(ctx);
vm.runInContext(part + "\nthis.loadLang = loadLang; this.tr = tr; this.trNode = trNode;", ctx);

files.hu = { "Open a port on your router": "Port megnyitása a routeren", "Port {}": "{} port", "Players": "Játékosok" };
files.de = { "Open a port on your router": "Einen Port am Router öffnen", "Port {}": "Port {}", "Players": "Spieler",
             "Server {}": "Server {} (de)" , "Server started": "Server gestartet" };
await ctx.loadLang("hu");

// before the fix: tr() on its own output matches "Port {}" again
ok(ctx.tr("Port megnyitása a routeren") === "megnyitása a routeren port", "the cause: the translation fits an English pattern");

const n = text("Open a port on your router");
ctx.trNode(n); flush();
ok(n.nodeValue === "Port megnyitása a routeren", "text node translated once: " + n.nodeValue);

const p = text("Port 30814");
ctx.trNode(p); flush();
ok(p.nodeValue === "30814 port", "filled pattern translated once: " + p.nodeValue);

// React puts new English text into the same node: it is translated
n.nodeValue = "Players"; flush();
ok(n.nodeValue === "Játékosok", "new English text in the same node is translated: " + n.nodeValue);
n.nodeValue = "Open a port on your router"; flush();
ok(n.nodeValue === "Port megnyitása a routeren", "and back again: " + n.nodeValue);

// text app code already translated (L.tr in JSX) is put in: left alone
const q = text("Port megnyitása a routeren");
ctx.trNode(q); flush();
ok(q.nodeValue === "Port megnyitása a routeren", "already translated text left alone: " + q.nodeValue);

// attributes
el.setAttribute("title", "Open a port on your router"); flush();
ok(el.attrs.title === "Port megnyitása a routeren", "title translated once: " + el.attrs.title);
el.setAttribute("title", "Players"); flush();
ok(el.attrs.title === "Játékosok", "new English title translated: " + el.attrs.title);

// a text node put straight into a log or code box (NO_TR) stays as it is
const box = { nodeType: 1, closest: () => ({}), matches: () => true };
const lg = { nodeType: 3, parentElement: box, nodeValue: "Players" };
ctx.trNode(lg); flush();
ok(lg.nodeValue === "Players", "text node added inside a log box is not translated: " + lg.nodeValue);

// switching the language: the same nodes get the new language
await ctx.loadLang("de");
const d = text("Server started");
ctx.trNode(d); flush();
ok(d.nodeValue === "Server gestartet", "German text not taken as \"Server {}\": " + d.nodeValue);
n.nodeValue = "Open a port on your router"; flush();
ok(n.nodeValue === "Einen Port am Router öffnen", "after a switch the same node gets German: " + n.nodeValue);
el.setAttribute("title", "Players"); flush();
ok(el.attrs.title === "Spieler", "after a switch the same title gets German: " + el.attrs.title);
await ctx.loadLang("hu");
el.setAttribute("title", "Players"); flush();
ok(el.attrs.title === "Játékosok", "switching back works: " + el.attrs.title);

console.log(fails ? fails + " FAILED" : "all ok");
process.exit(fails ? 1 : 0);
