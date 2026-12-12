"""1.26 polish, the frame and the sign-in screens (dashboard/ui/src/app.jsx, main.jsx, head.html): Back/Forward open
the page, the phone bar has Log out / language / My account, sign-in errors are red and stay, "Loading…" at once,
"Try again" when the dashboard can't be reached, and the background prefetch only asks for pages the account can
open. Reads the source and the built page only, so it runs on Windows too."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


class Frame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = read("dashboard", "ui", "src", "app.jsx")
        cls.main = read("dashboard", "ui", "src", "main.jsx")
        cls.head = read("dashboard", "ui", "head.html")
        cls.built = read("dashboard", "webui.html")

    def part(self, start, end):
        return self.app[self.app.index(start):self.app.index(end)]

    def test_back_and_pasted_links_open_the_page(self):
        """V-1: a new page gets its own history step, and hashchange / popstate open the page named in the address."""
        self.assertIn('window.addEventListener("hashchange", onHash)', self.app)
        self.assertIn('window.addEventListener("popstate", onHash)', self.app)
        self.assertIn('history.pushState(null, "", "#" + t)', self.app)
        on = self.part("const onHash = () => {", 'window.addEventListener("hashchange"')
        self.assertIn("L.myTabs().some(x => x[0] === t)", on, "only pages this account can open")
        self.assertIn('screenRef.current !== "app"', on, "not on the login screen")

    def test_phone_bar_has_account_things(self):
        """A-2, V-2, A-3: Log out, the language and My account on the phone bar; light/dark and look are icons."""
        bar = self.part('<nav className="mobilebar"', "</nav>")
        for s in ("onClick={logout}>Log out</button>", "<LangSelect onChange={onLang}", "L.openMyAccount()",
                  "aria-label={themeLabel}", 'aria-label="Glass look"'):
            self.assertIn(s, bar)
        self.assertNotIn(">Theme</button>", bar)
        self.assertIn('b.querySelector(".nav.active")', self.app, "V-25: the open page is scrolled into view")

    def test_theme_can_go_back_to_automatic(self):
        """A-4"""
        self.assertIn('"Light or dark: follows your device"', self.app)
        self.assertRegex(self.app, r'const nextPref = pref === "auto" \?[^\n]*: "auto";')

    def test_sign_in_screens_are_forms_with_one_error_line(self):
        """A-5, A-7, F-12, V-12: Enter works; errors are red, read out and stay in place."""
        setup = self.part("function Setup(", "function Login(")
        self.assertIn("<form onSubmit={go}>", setup)
        self.assertIn("autoFocus", setup)
        self.assertIn('type="submit"', setup)
        self.assertIn('setErr("The passwords don\'t match")', setup)
        self.assertNotIn("L.toast(", setup)
        team = self.part("function TeamInvite(", "function TwoStepFirst(")
        self.assertIn("<form onSubmit={go}>", team)
        self.assertIn("<FormError msg={err} />", team)
        login = self.part("function Login(", "function DiscordCode(")
        self.assertIn("<FormError msg={msg} />", login)
        self.assertIn("<ForgotHelp />", login)
        self.assertIn('role="alert"', self.part("const FormError", "function ForgotHelp("))

    def test_forgot_password_help(self):
        """F-13: the reset tool for each kind of server."""
        help_ = self.part("function ForgotHelp(", "function Setup(")
        for s in ("Reset-Dashboard-Login.bat", "sudo beammp reset-login", "limactl shell easyserver -- sudo beammp reset-login",
                  "EASY_RESET_LOGIN", "Settings → Users &amp; roles"):
            self.assertIn(s, help_)

    def test_loading_and_no_answer_screens(self):
        """A-8, S-3: never an empty first screen, and "Try again" when the dashboard doesn't answer."""
        self.assertIn('case "loading": return <Loading />;', self.app)
        self.assertIn('case "error": return <NoAnswer msg={screen.msg} retry={boot} />;', self.app)
        self.assertIn("#root:empty::before", self.head)
        self.assertIn('nonce="__NONCE__"', self.head)
        self.assertIn("The dashboard is not answering. It may be restarting after an update. Try again in a minute.", self.built)

    def test_boot_runs_side_by_side(self):
        """S-3, S-4: the session is asked for while the language loads; a saved language comes with the list."""
        self.assertLess(self.main.index('L.api("/api/session")'), self.main.index("createRoot("))
        self.assertIn("Promise.all([L.loadLangList(), L.loadLang(saved)])", self.main)
        self.assertNotRegex(self.main, r"await L\.loadLang\(L\.pickLang\(\)\);\s*createRoot", "render doesn't wait for the language")
        boot = self.part("const boot = useCallback(", "// Back / Forward")
        self.assertLess(boot.index("first.current"), boot.index("await ready;"))
        self.assertLess(boot.index("await ready;"), boot.index('setScreen({ kind: "setup" })'))

    def test_prefetch_only_what_the_account_can_open(self):
        """S-5: per page, filtered by L.myTabs(), started when idle, stopped when the tab is hidden."""
        pre = self.app[self.app.index("const PREFETCH = ["):]
        pre = pre[:pre.index("];")]
        pairs = re.findall(r'\["(\w+)", "(/api/[^"]+)"\]', pre)
        self.assertGreater(len(pairs), 10)
        self.assertLessEqual({t for t, _ in pairs}, {"overview", "players", "config", "mods", "games", "logs"})
        for gone in ("/api/users", "/api/devices", "/api/backups", "/api/settings"):
            self.assertNotIn('"%s"' % gone, pre)
        run = self.part("function startPrefetch()", "// The browser tab's name")
        for s in ("L.myTabs()", "requestIdleCallback", "document.hidden", "saveData"):
            self.assertIn(s, run)

    def test_tab_title(self):
        """A-31, V-24"""
        self.assertIn("<title>BeamMP EasyServer</title>", self.head)
        self.assertIn('"BeamMP EasyServer"].filter(Boolean).join(" - ")', self.app)
        self.assertNotIn('"BeamMP Dashboard"', self.app.replace('name: "BeamMP Dashboard"', ""))

    def test_licence_text_has_no_now(self):
        """A-28, F-5 (client side): the server decides who sees it; the text doesn't say "now"."""
        gate = self.part("function LicenseGate(", "function ServerPick(")
        self.assertNotIn("is now under", gate)
        self.assertIn("About the EasyServer license", gate)
        self.assertIn("{!ses.license_ok && <LicenseGate", self.app)

    def test_phone_bar_icons_show_in_every_language(self):
        """Review: the page translates aria-label, so the old CSS rule .nav[aria-label=Search] stopped matching in
        other languages and the Search button was empty. Every icon-only button on the phone bar shows its icon by
        itself (inline style), not through an English aria-label in the CSS."""
        bar = self.part('<nav className="mobilebar"', "</nav>")
        for name in ("search", "glass"):
            self.assertRegex(bar, r'<Icon n="%s" style=\{ICO\} />' % name)
        self.assertIn("<Icon n={dark ? \"sun\" : \"moon\"} style={ICO} />", bar)

    def test_forgot_help_says_the_next_step_on_windows(self):
        """Review: after Reset-Dashboard-Login.bat the owner makes a new password on the server computer."""
        help_ = self.part("function ForgotHelp(", "function Setup(")
        self.assertIn("Then open the dashboard on that computer and make a new password.", help_)

    def test_forgot_help_picks_mac_or_linux(self):
        """Check step: the session says "mac" (Linux in the VM on a Mac), so the help shows one line, not both."""
        help_ = self.part("function ForgotHelp(", "function Setup(")
        self.assertIn("ses.mac ?", help_)
        dash = read("dashboard", "dashboard.py")
        ses = dash[dash.index('"logged_in": bool(sess), "csrf"'):dash.index('"authkey_from_panel": bool(sess)')]
        self.assertIn('"mac": on_mac(),', ses)


if __name__ == "__main__":
    unittest.main()
