"""1.26 polish, Players, Health and Settings (plan package 7): source checks for the fixes of that lane.

Nothing here starts a server: the cards are read from dashboard/ui/src and the build.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("players.jsx", "health.jsx", "settings.jsx", "settings-cards.jsx", "power.jsx")


def src(name):
    with open(os.path.join(ROOT, "dashboard", "ui", "src", name), encoding="utf-8") as f:
        return f.read()


def part(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


class NoBrowserBoxes(unittest.TestCase):
    def test_no_confirm_or_prompt_left(self):
        for f in FILES:
            s = src(f)
            self.assertIsNone(re.search(r"(?<![\w.])(confirm|prompt)\(", s), f)
            self.assertNotIn("window.confirm", s, f)

    def test_no_old_modal(self):
        self.assertNotIn('from "./mods.jsx"', src("settings-cards.jsx"))
        self.assertNotIn("<Modal", src("settings-cards.jsx"))

    def test_passwords_are_dots(self):
        two = part(src("settings.jsx"), "export function TwoStep(", "/* ---------------- BeamMP-only guard")
        self.assertRegex(two, r'askText\(\{[^\n]*type: "password"')
        users = part(src("settings-cards.jsx"), "export function Users()", "/* ---------------- backups")
        self.assertRegex(users, r'askText\(\{[^\n]*type: "password", autocomplete: "new-password"')
        self.assertIn('x.length < 10 ? "Use at least 10 characters."', users)


class Players(unittest.TestCase):
    def test_ban_starts_at_one_day_and_forever_asks(self):
        s = src("players.jsx")
        self.assertIn('useState({ name: "", len: "1440", reason: "" })', s)
        self.assertNotIn('len: "0"', s)
        mod = part(s, "function Moderation(", "/* ---------------- per-map statistics")
        self.assertRegex(mod, r'ban\.len === "0" && !\(await ask\(\{[^\n]*danger: true')

    def test_refuse_mark_all_and_delete_ask_first(self):
        s = src("players.jsx")
        self.assertRegex(part(s, "function AppealAnswer(", "let SHOW_ANSWERED"), r"const refuse = async[\s\S]*danger: true[\s\S]*action: \"refuse\"")
        self.assertRegex(part(s, "function Reports(", "/* ---------------- ban appeals"), r'id === "all" && !\(await ask\(')
        page = s[s.index("export function Players("):]
        self.assertRegex(page, r"const clear = async[\s\S]*danger: true[\s\S]*catch \(e\)")
        self.assertIn(">Delete statistics</button>", page)
        self.assertNotIn("Clear statistics", s)

    def test_unmute_sends_no_minutes(self):
        self.assertIn('act({ action: "unmute", name: n })', src("players.jsx"))

    def test_no_empty_charts_and_stats_first(self):
        page = src("players.jsx")
        page = page[page.index("export function Players("):]
        self.assertIn("{d.has_data && <><div className=\"grid g4\">", page)
        self.assertLess(page.index("Players per day"), page.index("<Moderation "))
        self.assertLess(page.index("<Chat "), page.index("<Maintenance "))
        self.assertLess(page.index("<Maintenance "), page.index("Busiest hours"))
        self.assertIn("whole values=", page)

    def test_bar_tap_is_touch_only(self):
        # a mouse already shows the tip on hover: a click must not hide it again (review fix)
        chart = part(src("players.jsx"), "function BarChart(", "/* ---------------- who comes back")
        self.assertIn('onPointerDown={e => { if (e.pointerType !== "mouse") setHover(', chart)

    def test_cards_show_loading_and_errors(self):
        s = src("players.jsx")
        for fn in ("function Maintenance(", "function Appeals(", "function Chat("):
            body = s[s.index(fn):]
            body = body[:body.index("\n}\n")]
            self.assertIn("CardWait", body, fn)


class Settings(unittest.TestCase):
    def test_security_switches_save_only_themselves(self):
        s = src("settings.jsx")
        sec = s[s.index("const security = async e"):]
        sec = sec[:sec.index("\n  };\n") if "\n  };\n" in sec else sec.index("\r\n  };")]
        self.assertIn('L.api("/api/settings", { json: { [el.id]: on } })', sec)
        self.assertNotIn("saveNotif", sec)
        save = s[s.index("const saveNotif = async"):s.index("const test = ch =>")]
        self.assertNotIn("security_alerts", save)
        self.assertNotIn("security_reminders", save)
        self.assertIn('id="security_alerts" defaultChecked={!!s.security_alerts} onChange={security}', s)
        self.assertIn('id="security_reminders" defaultChecked={!!s.security_reminders} onChange={security}', s)

    def test_restore_is_one_dialog(self):
        c = src("settings-cards.jsx")
        self.assertIn("const askRestore = (title, hasMods) => askChecks({", c)
        self.assertEqual(c.count("await askRestore("), 2)    # Google Drive and the nightly backups
        self.assertNotIn("ALERTS_ASK", c)

    def test_google_drive_wait_rests_when_hidden(self):
        c = src("settings-cards.jsx")
        self.assertNotIn("setInterval", c)
        self.assertIn('return everyVisible(() => L.api("/api/gdrive")', c)


class Health(unittest.TestCase):
    def test_errors_use_the_shared_box(self):
        h = src("health.jsx")
        self.assertNotIn("<Msg", h)
        self.assertGreaterEqual(h.count("<Oops "), 4)

    def test_tunnel_off_card_is_short(self):
        h = src("health.jsx")
        t = h[h.index("function Tunnel()"):]
        off = t[t.index("if (!d.on) return ("):]
        off = off[:off.index("</div>);")]
        self.assertIn('<details className="cmp"', off)
        self.assertIn("<ul className=\"small\" style={{ margin: \"4px 0\" }}>{fTraffic}{fPremium}{fRights}</ul>", off)

    def test_dangerous_tunnel_buttons_ask_in_red(self):
        t = src("health.jsx")
        self.assertEqual(len(re.findall(r'ok: "(Turn off|Remove)", danger: true', t)), 2)


if __name__ == "__main__":
    unittest.main()
