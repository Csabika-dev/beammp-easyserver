"""1.26 shared parts (ui.jsx, legacy.js, styles.css): one dialog, one toast, plain errors, phone CSS.
Read from the source, like test_ui_fixes_123.py: the browser behaviour itself was checked by hand."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "dashboard", "ui", "src")


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


class Dialogs(unittest.TestCase):
    def test_helpers_exported(self):
        ui = src("ui.jsx")
        for name in ("Dialog", "DialogButtons", "DialogText", "ask", "askText", "askChoice", "askChecks", "Fold", "revealIn",
                     "plural", "everyVisible", "useEveryVisible", "SkelLines"):
            self.assertRegex(ui, r"export (const|function) %s\b" % name, name)
        self.assertIn('role="dialog" aria-modal="true"', ui)
        self.assertIn("L.dialogs.ask = ask", ui)

    def test_password_box_shows_dots(self):
        ui = src("ui.jsx")
        self.assertIn("type={type}", ui)                     # askText passes type "password" to the input
        leg = src("legacy.js")
        self.assertIn('type: "password"', leg)              # My account: turn off two-step login

    def test_escape_and_focus(self):
        leg = src("legacy.js")
        self.assertIn('e.key === "Escape"', leg)
        self.assertIn('/^Tab$/.test(e.key)', leg)
        m = re.search(r"function modal\(inner\) \{[\s\S]*?\n\}", leg)
        self.assertTrue(m)
        self.assertIn("holdFocus", m.group(0))
        self.assertIn("labelDialog", m.group(0))

    def test_legacy_popups_use_the_dialog(self):
        leg = src("legacy.js")
        # the browser's boxes are left only as fallbacks for the moment before ui.jsx has loaded
        self.assertNotIn("!confirm(", leg)
        self.assertNotIn("&& confirm(", leg)
        self.assertIn("dialogs.askText ? await dialogs.askText(", leg)
        for text in ("Stop the server?", "Restart the server?", "Put the server computer to sleep now?"):
            self.assertIn('title: "%s"' % text, leg)


class ToastAndApi(unittest.TestCase):
    def test_toast(self):
        leg = src("legacy.js")
        self.assertIn('x.setAttribute("aria-label", "Close")', leg)
        self.assertIn('.tmsg:not(.withundo)', leg)          # a new toast never removes one with Undo
        self.assertIn('el.setAttribute("role", "alert")', leg)

    def test_api_plain_errors_and_timeout(self):
        leg = src("legacy.js")
        self.assertIn("Can't reach the dashboard. Check your connection and try again.", leg)
        self.assertIn("The dashboard didn't answer in time. Is the computer awake? Try again.", leg)
        self.assertIn("Something went wrong on the server.", leg)
        self.assertNotIn('"Error " + r.status', leg)
        self.assertIn("new AbortController()", leg)
        self.assertIn("25000", leg)
        self.assertIn('throw new Error("Please log in")', leg)   # useLoad checks this exact text

    def test_slow_gets_get_more_time(self):
        # review: reading calls that go out to the internet or the router may take longer than 25 s on the
        # server side; they must not end with "didn't answer in time" while the server is still working
        leg = src("legacy.js")
        m = re.search(r"const SLOW_GET = /(.*)/;", leg)
        self.assertTrue(m)
        slow = re.compile(m.group(1).replace("\\/", "/"))
        for p in ("/api/modbrowser?cat=x&page=1", "/api/health/join?player=a", "/api/relay-check", "/api/tunnel/test",
                  "/api/upnp?check=1", "/api/mods/packs?pack=a", "/api/players/profile?name=a", "/api/health?deep=1",
                  "/api/network?deep=1", "/api/discordroles/preview", "/api/gdrive?details=1"):
            self.assertTrue(slow.search(p), p)
        for p in ("/api/overview", "/api/modbrowser/job?job=1", "/api/servers", "/api/logs?lines=200"):
            self.assertFalse(slow.search(p), p)
        self.assertIn("SLOW_GET.test(path) ? 90000 : 25000", leg)

    def test_focus_back_before_the_answer(self):
        # review: a second dialog opened right after the first must return the focus to the real opener
        ui = src("ui.jsx")
        m = re.search(r"function openDialog\(draw\) \{[\s\S]*?\n\}", ui)
        self.assertTrue(m)
        body = m.group(0)
        self.assertLess(body.index("back.focus("), body.index("resolve(v)"))


class Css(unittest.TestCase):
    def test_tight_cards_scroll(self):
        css = src("styles.css")
        self.assertNotRegex(css, r"\.card\.tight\{[^}]*overflow:hidden")
        self.assertRegex(css, r"\.card\.tight\{padding:0;overflow-x:auto")

    def test_focus_visible(self):
        css = src("styles.css")
        m = re.search(r":is\(([^)]*)\):focus-visible\{outline:2px solid var\(--accent\)", css)
        self.assertTrue(m)
        for sel in (".nav", ".iconbtn", ".seg button", ".searchbtn", ".linkbtn"):
            self.assertIn(sel, m.group(1))

    def test_phone_tap_targets_and_footer(self):
        css = src("styles.css")
        self.assertRegex(css, r"@media \(pointer:coarse\),\(max-width:520px\)\{\s*\.btn\.sm\{min-height:40px")
        self.assertIn(".side .foot{flex-wrap:wrap", css)
        self.assertIn(".mobilebar{scrollbar-width:none}", css)

    def test_inputs_without_type_are_styled(self):
        self.assertIn("input:not([type]),select,textarea{width:100%", src("styles.css"))


if __name__ == "__main__":
    unittest.main()
