"""1.27 Send feedback, the page side: feedback.jsx (the dialog) and feedback-core.js (links, quickScrub, the code
block), the five places that open it, the login link, and the GitHub issue form ids the links fill in.

Most of it is read from the source, like test_polish126_shared.py. Where Node and the UI's own esbuild are there
(dashboard/ui/node_modules), the dialog is also drawn for real (react-dom/server, legacy.js and ui.jsx replaced by
small stand-ins), with the e-mail address empty and with one, and the link builders are run. Nothing is written
into the repository: the bundle goes to a temp folder."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "dashboard", "ui")
SRC = os.path.join(UI, "src")
TEMPLATES = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE")


def src(name):
    with open(os.path.join(SRC, name), encoding="utf-8") as f:
        return f.read()


class Source(unittest.TestCase):
    def setUp(self):
        self.jsx, self.core = src("feedback.jsx"), src("feedback-core.js")
        self.both = self.jsx + "\n" + self.core

    def test_links_and_limits(self):
        b = self.both
        self.assertIn('"https://github.com/Csabika-dev/beammp-easyserver/issues/new"', b)
        self.assertIn('p.set("template", "bug_report.yml")', b)
        self.assertIn('p.set("template", "feature_request.yml")', b)
        for field in ("what", "version", "report", "problem"):
            self.assertIn('p.set("%s"' % field, b, field)
        self.assertNotIn('p.set("labels"', b)                  # a user without rights to set labels would get a 404
        self.assertIn('"mailto:"', b)
        self.assertIn("encodeURIComponent(body)", b)
        self.assertIn('rel: "noopener noreferrer"', b)
        self.assertIn("L.copyText", b)
        self.assertRegex(b, r"GITHUB_MAX = 4000\b")
        self.assertRegex(b, r"MAIL_MAX = 1800\b")
        self.assertRegex(b, r"MSG_MAX = 3000\b")
        self.assertIn('"```text\\n"', b)
        self.assertIn('.replace(/`{3,}/g, "\'\'\'")', b)
        self.assertIn("quickScrub", self.jsx)
        self.assertIn("security/advisories/new", b)
        # (review feedback-2) "Copy text" copies the report in the code block
        copy_all = re.search(r"const copyAll = async \(\) => \{[\s\S]*?\n  \};", self.jsx).group(0)
        self.assertIn("L.copyText(copiedText(message, report))", copy_all)
        self.assertIn('copiedText = (message, report) => plainText(message, report ? fence(report) : "")', self.core)
        # (review feedback-7) the dialog says when GitHub gets the text
        self.assertIn("Your browser opens the page, and GitHub gets the text then. It becomes public only when you "
                      "press send there.", self.jsx)

    def test_mail_address_is_one_constant(self):
        self.assertEqual(len(re.findall(r'export const FEEDBACK_MAIL = "[^"]*";', self.jsx)), 1)
        self.assertIn('export const FEEDBACK_MAIL = "";', self.jsx)     # the owner has not named it yet
        self.assertIn('{FEEDBACK_MAIL ? sendWay({ w: "mail"', self.jsx)
        self.assertNotIn("@gmail.com", self.both)
        self.assertNotIn("@", re.sub(r"\[e-mail\]|\"\[A-Za-z0-9._%+-\]\+@|@[A-Za-z0-9\-\\\[\]]", "", self.core.split("quickScrub")[0]))

    def test_never_sends_by_itself(self):
        for bad in ("fetch(", "window.open(", "<form", "location.href", "XMLHttpRequest", "sendBeacon"):
            self.assertNotIn(bad, self.both, bad)
        self.assertEqual(re.findall(r"L\.api\(([^)]*)\)", self.both), ['"/api/feedback/report"'])
        self.assertIn("e.status === 403", self.jsx)       # falls back to the short version quietly
        self.assertIn("L.dialogs.feedback = openFeedback", self.jsx)

    def test_who_asks_for_the_full_report(self):
        m = re.search(r"function mayAskFull\(\) \{[\s\S]*?\n\}", self.jsx)
        self.assertTrue(m)
        self.assertIn('r.perms.includes("settings")', m.group(0))
        self.assertIn('role === "owner" || role === "admin"', m.group(0))

    def test_report_is_shown_and_editable(self):
        j = self.jsx
        self.assertIn("This is the whole report. You can change or delete anything in it.", j)
        self.assertIn("Your changes to the report were replaced.", j)
        for label in ("Version and system", "Features that are on", "Health warnings", "Recent error lines"):
            self.assertIn('"%s"' % label, j)
        self.assertIn("<Oops inline noReport", j)
        self.assertIn('title="The report couldn\'t load"', j)
        self.assertIn("SkelLines", j)
        self.assertIn("Only the owner and admins can add the full report.", j)
        self.assertIn('"es-feedback-way"', j)
        self.assertIn("let kept = ", j)                    # the message survives closing the dialog
        self.assertNotIn("localStorage", j)                # ... but is never saved

    def test_the_places_that_open_it(self):
        ui = src("ui.jsx")
        self.assertRegex(ui, r"export function openDialog\(")
        m = re.search(r"export function Oops\([^)]*\) \{[\s\S]*?\n\}", ui)
        self.assertTrue(m)
        self.assertIn("noReport", m.group(0))
        self.assertIn("Report a problem", m.group(0))
        self.assertIn("L.dialogs.feedback", m.group(0))
        self.assertIsNone(re.search(r'from "\./feedback', ui), "ui.jsx can't import feedback.jsx (it imports ui.jsx)")
        h = src("health.jsx")
        self.assertIn("<h2>Send feedback</h2>", h)
        self.assertIn("<FeedbackCard />", re.search(r"export function Health\([\s\S]*?\n\}", h).group(0))
        self.assertIn("Report this problem", re.search(r"function HealthReport\([\s\S]*?\n\}", h).group(0))
        self.assertIn('state === "fail"', h)
        self.assertIn('["network", "Send feedback", "feedback bug problem', src("search-places.js"))
        cl = re.search(r"export function Checklist\(\) \{[\s\S]*?\n\}", src("extras.jsx")).group(0)
        self.assertIn("Stuck on a step? ", cl)
        self.assertIn("L.dialogs.feedback({})", cl)
        app = src("app.jsx")
        self.assertIn('import "./feedback.jsx";', app)
        fh = re.search(r"function ForgotHelp\(\) \{[\s\S]*?\n\}", app).group(0)
        self.assertIn('href="https://github.com/Csabika-dev/beammp-easyserver/issues/new/choose" target="_blank" rel="noopener noreferrer"', fh)
        self.assertIn("1.27 feedback", src("styles.css"))

    def test_issue_form_ids_still_there(self):
        with open(os.path.join(TEMPLATES, "bug_report.yml"), encoding="utf-8") as f:
            bug = f.read()
        with open(os.path.join(TEMPLATES, "feature_request.yml"), encoding="utf-8") as f:
            idea = f.read()
        for i in ("what", "version", "os", "report", "log"):
            self.assertRegex(bug, r"\n\s+id: %s\n" % i, i)
        for i in ("problem", "idea"):
            self.assertRegex(idea, r"\n\s+id: %s\n" % i, i)
        self.assertIn("- macOS", bug)
        self.assertIn("- Docker / Pterodactyl", bug)
        self.assertIn("Send feedback", bug)
        self.assertNotRegex(bug, r"(?m)^\s*render:.*\n(?:.*\n){0,3}?\s*id: report")   # the report box is Markdown: hence the code block


# ----------------------------------------------------------------------------- drawn for real (Node + esbuild)
STUB_LEGACY = r"""
export const dialogs = {};
export const state = () => globalThis.__state;
export const myRole = () => null;
export const store = { get: (k, d) => d, set() {} };
export const api = async () => { throw Object.assign(new Error("no"), { status: 403 }); };
export const toast = () => {};
export const copyText = async () => true;
"""
STUB_UI = r"""
import { createElement as h } from "react";
export const Dialog = ({ title, children }) => h("div", { role: "dialog" }, h("h2", null, title), children);
export const DialogButtons = ({ children }) => h("div", { className: "dlg-btns" }, children);
export const Oops = () => h("div", null, "oops");
export const SkelLines = () => h("div", null, "...");
export function openDialog(draw) { globalThis.__draw = draw; return new Promise(() => {}); }
"""
ENTRY = r"""
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { openFeedback } from "./feedback.jsx";
import * as C from "./feedback-core.js";
globalThis.__state = { SESSION: { logged_in: true, role: "viewer", version: "1.27.0", platform: "windows" }, LANG: "de" };
const draw = o => { openFeedback(o); return renderToStaticMarkup(globalThis.__draw(() => {}, null)); };
const big = "é ".repeat(1400);          // about 9800 characters once encoded
const long = "Lots of text: " + "wörd ".repeat(560);   // too long for a link even alone
const out = {
  html: draw({ kind: "bug", message: "Restart does nothing, mail bob@example.org from 192.168.1.5" }),
  idea: draw({ kind: "idea", message: "Please add a dark map" }),
  shortMsg: draw({ kind: "bug", message: "short" }),
  scrub: C.quickScrub("The mods page couldn't load: C:\\Users\\Bob Smith\\AppData\\x and /home/bob/x and /Users/bob/x at 10.0.0.2, bob@example.org"),
  scrub2: C.quickScrub("from 10.0.0.5. and ...192.168.1.9 and mail bálint@példa.hu and /mnt/c/Users/Kovacs/x and File \"/home/bob smith/x.py\""),
  scrubKeep: C.quickScrub("1.2.3.4.5 at 10:22:33 in 1.27.0"),
  fence: C.fence("a ``` b ```` c"),
  gh: C.githubLink({ kind: "bug", message: "It broke when I pressed Start", version: "1.27.0", report: "-- about --\nEasyServer 1.27.0 @someone [x](http://e.x)" }),
  ghIdea: C.githubLink({ kind: "idea", message: "An idea for you here", version: "1.27.0", report: "r" }),
  ghBare: C.githubLink({ kind: "bug", message: long, version: "1.27.0", report: "r", bare: true }),
  mail: C.mailLink({ address: "team@example.invalid", kind: "bug", message: "Two words here", version: "1.27.0", report: "line one\nline two" }),
  planDirect: C.sendPlan((r, b) => C.githubLink({ kind: "bug", message: "short message", version: "1", report: r, bare: b }), C.GITHUB_MAX, "rep"),
  planReport: C.sendPlan((r, b) => C.githubLink({ kind: "bug", message: "short message", version: "1", report: r, bare: b }), C.GITHUB_MAX, big),
  planAll: C.sendPlan((r, b) => C.githubLink({ kind: "bug", message: long, version: "1", report: r, bare: b }), C.GITHUB_MAX, big),
  short: C.shortReport({ version: "1.27.0", platform: "linux", mac: true }, "hu", ["AuthKey"]),
  join: C.joinReport([{ id: "about", text: "A" }, { id: "errors", text: "E" }], { about: true, errors: false }),
  copied: C.copiedText("My message", "a\n```\n@everyone [x](https://e.x)\n  ````"),
  copiedBare: C.copiedText("My message", ""),
};
console.log(JSON.stringify(out));
"""
BUILD = r"""
import { createRequire } from "module";
import { readFileSync, writeFileSync } from "fs";
const [ui, src, outFile, mail, legacy, uijsx, entry] = process.argv.slice(2);
const require = createRequire(ui + "/package.json");
const esbuild = require("esbuild");
const stubs = { "./legacy.js": legacy, "./ui.jsx": uijsx };
await esbuild.build({
  stdin: { contents: readFileSync(entry, "utf8"), resolveDir: src, loader: "jsx" },
  bundle: true, platform: "node", format: "cjs", outfile: outFile, nodePaths: [ui + "/node_modules"], jsx: "automatic", loader: { ".jsx": "jsx" }, logLevel: "error",
  plugins: [{ name: "stubs", setup(b) {
    b.onResolve({ filter: /^\.\/(legacy\.js|ui\.jsx)$/ }, a => a.importer.endsWith("feedback.jsx") ? { path: stubs[a.path], namespace: "file" } : undefined);
    b.onLoad({ filter: /feedback\.jsx$/ }, a => ({ loader: "jsx",
      contents: readFileSync(a.path, "utf8").replace('export const FEEDBACK_MAIL = "";', 'export const FEEDBACK_MAIL = "' + mail + '";') }));
  } }],
});
"""


@unittest.skipUnless(shutil.which("node") and os.path.isdir(os.path.join(UI, "node_modules", "esbuild"))
                     and os.path.isdir(os.path.join(UI, "node_modules", "react-dom")),
                     "needs Node and dashboard/ui/node_modules (esbuild, react-dom)")
class Drawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="es-feedback-ui-")
        files = {}
        for name, text in (("legacy.js", STUB_LEGACY), ("ui.jsx", STUB_UI), ("entry.jsx", ENTRY), ("build.mjs", BUILD)):
            files[name] = os.path.join(cls.tmp, name)
            with open(files[name], "w", encoding="utf-8") as f:
                f.write(text)
        cls.out = {}
        for key, mail in (("none", ""), ("mail", "team@example.invalid")):
            bundle = os.path.join(cls.tmp, "bundle-%s.cjs" % key)
            r = subprocess.run(["node", files["build.mjs"], UI, SRC, bundle, mail, files["legacy.js"], files["ui.jsx"], files["entry.jsx"]],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
            assert r.returncode == 0, r.stderr
            r = subprocess.run(["node", bundle], capture_output=True, text=True, encoding="utf-8", timeout=60)
            assert r.returncode == 0, r.stderr
            cls.out[key] = json.loads(r.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_without_a_mail_address(self):
        html = self.out["none"]["html"]
        self.assertIn("Open on GitHub", html)
        self.assertIn("Copy text", html)
        self.assertNotIn("Send by e-mail", html)
        self.assertNotIn("mailto:", html)
        self.assertIn('href="https://github.com/Csabika-dev/beammp-easyserver/issues/new?template=bug_report.yml', html)
        self.assertIn('target="_blank" rel="noopener noreferrer"', html)
        self.assertIn("Only the owner and admins can add the full report.", html)   # a viewer: the short version
        self.assertNotIn("bob@example.org", html)                                   # the filled-in text was cleaned
        self.assertNotIn("192.168.1.5", html)

    def test_with_a_mail_address(self):
        html = self.out["mail"]["html"]
        self.assertIn("Send by e-mail", html)
        self.assertIn('href="mailto:team@example.invalid?subject=', html)
        self.assertIn("Open on GitHub", html)
        self.assertIn("Copy text", html)

    def test_buttons_off_until_ten_characters(self):
        html = self.out["none"]["shortMsg"]
        self.assertIn("Write a few words first.", html)
        self.assertNotIn("issues/new?", html)
        self.assertRegex(html, r"<button type=\"button\" class=\"btn primary\" disabled=\"\">Open on GitHub</button>")
        self.assertNotIn("Write a few words first.", self.out["none"]["html"])

    def test_idea_has_no_report_by_default(self):
        html = self.out["none"]["idea"]
        self.assertIn("template=feature_request.yml", html)
        self.assertNotRegex(html, r'type="checkbox" checked=""/><span><b>Add a short report')

    def test_quick_scrub(self):
        s = self.out["none"]["scrub"]
        for bad in ("Bob Smith", "/home/bob", "/Users/bob", "10.0.0.2", "bob@example.org"):
            self.assertNotIn(bad, s)
        self.assertIn(r"C:\Users\[user]\AppData", s)
        self.assertIn("[ip]", s)
        self.assertIn("[e-mail]", s)
        self.assertTrue(s.startswith("The mods page couldn't load: "))
        # (review) at a sentence end, after dots, a unicode e-mail, a path inside a longer path, a name with a space
        s2 = self.out["none"]["scrub2"]
        for bad in ("10.0.0.5", "192.168.1.9", "bálint", "Kovacs", "bob smith"):
            self.assertNotIn(bad, s2)
        self.assertIn("from [ip]. and ...[ip] and", s2)
        self.assertEqual(self.out["none"]["scrubKeep"], "1.2.3.4.5 at 10:22:33 in 1.27.0")

    def test_code_block_and_links(self):
        o = self.out["none"]
        self.assertEqual(o["fence"], "```text\na ''' b ''' c\n```")
        from urllib.parse import parse_qs, urlsplit
        q = parse_qs(urlsplit(o["gh"]).query)
        self.assertEqual(q["template"], ["bug_report.yml"])
        self.assertEqual(q["what"], ["It broke when I pressed Start"])
        self.assertEqual(q["version"], ["1.27.0"])
        self.assertTrue(q["report"][0].startswith("```text\n") and q["report"][0].endswith("\n```"))
        self.assertEqual(q["title"], ["Feedback: It broke when I pressed Start"])
        self.assertNotIn("labels", q)
        qi = parse_qs(urlsplit(o["ghIdea"]).query)
        self.assertEqual(qi["template"], ["feature_request.yml"])
        self.assertTrue(qi["problem"][0].startswith("An idea for you here\n\n```text\n"))
        qb = parse_qs(urlsplit(o["ghBare"]).query)
        self.assertNotIn("what", qb)
        self.assertNotIn("report", qb)
        self.assertLessEqual(len(qb["title"][0]), len("Feedback: ") + 60)
        self.assertIn("subject=EasyServer%20problem%3A%20Two%20words%20here", o["mail"])
        self.assertIn("body=Two%20words%20here%0A%0Aline%20one%0Aline%20two", o["mail"])
        self.assertNotIn("+", o["mail"])
        self.assertEqual((o["planDirect"], o["planReport"], o["planAll"]), ("direct", "report", "all"))
        self.assertEqual(o["short"][0]["text"], "EasyServer 1.27.0\nSystem: linux on a Mac\nDashboard language: hu")
        self.assertEqual(o["short"][1], {"id": "health", "text": "[FAIL] AuthKey"})
        self.assertEqual(o["join"], "-- about --\nA")

    def test_copy_text_is_in_the_code_block(self):
        # (review feedback-2) "Copy text" fences the report too; no line of the report can close the block
        o = self.out["none"]
        self.assertEqual(o["copied"], "My message\n\n```text\na\n'''\n@everyone [x](https://e.x)\n  '''\n```")
        self.assertEqual(o["copiedBare"], "My message")
        body = o["copied"].split("```text\n", 1)[1].rsplit("\n```", 1)[0]
        self.assertNotIn("```", body)


if __name__ == "__main__":
    unittest.main()
