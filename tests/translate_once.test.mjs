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

// (1.27) Plural endings. English writes "Backed up %d server%s." with "s" or nothing; the key keeps the ending as
// a hole: "Backed up {} server{}.". A hole right after a lower-case letter may be empty, so the singular is
// translated through the same key. The translation leaves the ending out ({1} ... or no hole at all).
files.de = {
  "Backed up {} server{}.": "{1} Server gesichert.",                              // numbered, ending left out
  "Mod update{} available": "Mod-Updates verfügbar",                               // the only hole is the ending
  "Mod{} updated by itself": "Mods haben sich selbst aktualisiert",
  "Switched to {}: {} mod{} turned on, {} turned off.": "Zu {1} gewechselt: {2} Mod(s) an, {4} aus.",
  "{} problem{} in the settings: {}": "{} Problem{} in den Einstellungen: {}",     // keeps the ending (wrong, but shown as it is)
  "{} problem{}": "{} Problem(e){}", "{} problem": "{} Problem",                   // a key of its own for the singular wins
  "{} warning{}": "{} Warnung(en)",                                                // no key of its own for "{} warning"
  "Light mode is on. {} map mod{} parked - players only download the map being played.": "Leicht-Modus an. {1} Karten-Mod(s) geparkt.",
  "{} is banned{}.": "{} ist gesperrt{}.", "Nothing found{}.": "Nichts gefunden{}.",
  "Server {}": "Server {} (de)", "Players": "Spieler",
};
await ctx.loadLang("de");
const T = ctx.tr;
ok(T("Backed up 1 server.") === "1 Server gesichert.", "singular through the plural key: " + T("Backed up 1 server."));
ok(T("Backed up 3 servers.") === "3 Server gesichert.", "plural still the same: " + T("Backed up 3 servers."));
ok(T("Mod update available") === "Mod-Updates verfügbar", "only hole is the ending, singular: " + T("Mod update available"));
ok(T("Mod updates available") === "Mod-Updates verfügbar", "only hole is the ending, plural: " + T("Mod updates available"));
ok(T("Mod updated by itself") === "Mods haben sich selbst aktualisiert", "ending right after the first word: " + T("Mod updated by itself"));
ok(T("Switched to Drift night: 1 mod turned on, 2 turned off.") === "Zu Drift night gewechselt: 1 Mod(s) an, 2 aus.",
   "numbered {1} {2} {4}, the ending {3} left out: " + T("Switched to Drift night: 1 mod turned on, 2 turned off."));
ok(T("Switched to Drift night: 5 mods turned on, 0 turned off.") === "Zu Drift night gewechselt: 5 Mod(s) an, 0 aus.", "and its plural");
ok(T("Light mode is on. 1 map mod parked - players only download the map being played.") === "Leicht-Modus an. 1 Karten-Mod(s) geparkt.",
   "two words between the number and the ending");
ok(T("1 problem in the settings: port missing") === "1 Problem in den Einstellungen: port missing",
   "a translation that keeps the ending: the singular gets nothing: " + T("1 problem in the settings: port missing"));
ok(T("2 problems in the settings: a; b") === "2 Problems in den Einstellungen: a; b", "and the plural gets the English \"s\" (why translators leave it out)");
ok(T("1 problem") === "1 Problem", "a key of its own for the singular is used first: " + T("1 problem"));
ok(T("4 problems") === "4 Problem(e)s", "the plural key still takes the plural: " + T("4 problems"));
ok(T("Nothing found.") === "Nothing found.", "a short key (2 words) does not get an empty hole: " + T("Nothing found."));
// must NOT match: the number before the word must be 1, and names stay as they are
ok(T("Backed up 2 server.") === "Backed up 2 server.", "\"2 server\" is not a singular: " + T("Backed up 2 server."));
ok(T("Backed up a server.") === "Backed up a server.", "\"a server\" is not a singular");
ok(T("1 warning") === "1 Warnung(en)" && T("2 warnings") === "2 Warnung(en)", "a short key: singular and plural: " + T("1 warning"));
ok(T("Big warning") === "Big warning", "a name ending in the key word stays: " + T("Big warning"));
ok(T("There is a warning") === "There is a warning", "a sentence ending in the key word stays: " + T("There is a warning"));
ok(T("Only 1 warning") === "Only 1 warning", "\"1\" must be the whole hole: " + T("Only 1 warning"));
ok(T("Alex is banned.") === "Alex is banned.", "\"{} is banned{}.\" with an empty ending needs a 1 before it: " + T("Alex is banned."));
ok(T("Alex is banned forever.") === "Alex ist gesperrt forever.", "and works with its phrase as before: " + T("Alex is banned forever."));
ok(T("Mod update") === "Mod update" && T("Mod updates") === "Mod updates", "half a key is not matched");
ok(T("Server started") === "Server started (de)" || T("Server started") === "Server started", "other patterns as before");
ok(T("Players") === "Spieler", "plain keys as before");
// a translated text is not translated again
const s1 = text("Backed up 1 server.");
ctx.trNode(s1); flush();
ok(s1.nodeValue === "1 Server gesichert.", "on the page, once: " + s1.nodeValue);

console.log(fails ? fails + " FAILED" : "all ok");
process.exit(fails ? 1 : 0);
