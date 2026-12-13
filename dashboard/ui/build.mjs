// Builds dashboard/webui.html from this folder: head.html + src/styles.css + the React app in src/.
// The dashboard serves that one file with a fresh nonce, so everything stays inline:
//   cd dashboard/ui && npm install && node build.mjs
// 1.27: the same run also builds the website demo in docs/demo/ (demo/entry.jsx, see README.md). DEMO=0 skips it.
import * as esbuild from "esbuild";
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const S = "scr" + "ipt";
const bundle = async (entry, define = {}) => {
  const r = await esbuild.build({
    entryPoints: [join(here, entry)], bundle: true, write: false, format: "iife", minify: process.env.NOMIN ? false : true,
    target: ["es2020"], jsx: "automatic", loader: { ".jsx": "jsx" }, legalComments: "none", charset: "utf8",
    define: { "process.env.NODE_ENV": '"production"', ...define }, logLevel: "warning",
    nodePaths: process.env.NODE_PATH ? process.env.NODE_PATH.split(":") : [],
  });
  // The script goes inline, so text in it must not be able to end the tag early
  return r.outputFiles[0].text.split("</" + S).join("<\\/" + S).split("<!" + "--").join("<\\!--");
};
const css = readFileSync(join(here, "src/styles.css"), "utf8");
const page = (head, js, { body = "", nonce = "__NONCE__" } = {}) => head +
  `<style nonce="${nonce}">\n${css}</style>\n</head>\n<body>\n${body}<div id="root"></div>\n<div id="toast" class="hidden" role="status" aria-live="polite"></div>\n` +
  `<!-- Built from dashboard/ui by build.mjs - edit the files there, not this one. -->\n` +
  `<${S} nonce="${nonce}">${js}</${S}>\n</body>\n</html>\n`;

const html = page(readFileSync(join(here, "head.html"), "utf8"), await bundle("src/main.jsx"));
writeFileSync(join(here, "..", "webui.html"), html);
console.log("webui.html", Math.round(html.length / 1024), "KB");

if (process.env.DEMO !== "0") {
  // The website demo: docs/demo/index.html, docs/demo/lang/<code>.json, docs/demo/whatsnew.json. Nothing else in docs/.
  const dash = join(here, ".."), out = join(here, "..", "..", "docs", "demo");
  const version = (/^EASY_VERSION\s*=\s*"([^"]+)"/m.exec(readFileSync(join(dash, "dashboard.py"), "utf8")) || [])[1];
  if (!version) throw new Error("build.mjs: EASY_VERSION not found in dashboard/dashboard.py");
  mkdirSync(join(out, "lang"), { recursive: true });
  // The languages as the dashboard's /lang/index.json lists them (lang_index() in dashboard.py), each file with
  // only the parts the page reads (no about, game or public), as compact JSON
  const langs = [];
  let langBytes = 0;
  for (const f of readdirSync(join(dash, "lang")).sort()) {
    const m = /^([a-z]{2}(?:-[a-z]{2})?)\.json$/.exec(f);
    if (!m) continue;
    const d = JSON.parse(readFileSync(join(dash, "lang", f), "utf8"));
    if (typeof d.language !== "string" || !d.language.trim()) continue;
    const text = JSON.stringify({ language: d.language, strings: d.strings || {} });
    writeFileSync(join(out, "lang", f), text);
    langBytes += Buffer.byteLength(text);
    langs.push({ code: m[1], name: d.language.trim().slice(0, 40) });
  }
  // A browser reads a carriage return in the page as a plain line end before it hashes the script, so the
  // script has none (else the CSP hash would not fit and the demo would stay on "Loading")
  const js = (await bundle("demo/entry.jsx", { __DEMO_VERSION__: JSON.stringify(version), __DEMO_LANGS__: JSON.stringify(langs) }))
    .replace(/\r\n?/g, "\n");
  // The page's CSP allows exactly this one inline script (by its SHA-256), plus GoatCounter's counter
  const hash = "sha256-" + createHash("sha256").update(js, "utf8").digest("base64");
  const head = readFileSync(join(here, "demo/head.html"), "utf8").replace("__SCRIPT_HASH__", hash).split("__NONCE__").join("demo");
  const demo = page(head, js, { nonce: "demo",
    body: `<noscript><style>#root:empty::before{content:none}</style><p class="demonojs">The demo needs JavaScript.</p></noscript>\n` });
  writeFileSync(join(out, "index.html"), demo);
  const wn = join(dash, "whatsnew.json");
  if (existsSync(wn)) copyFileSync(wn, join(out, "whatsnew.json"));
  console.log("docs/demo/index.html", Math.round(demo.length / 1024), "KB; lang:", langs.length, "files,",
    Math.round(langBytes / 1024), "KB; version", version);
}
