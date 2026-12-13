"""Reserved places (1.23), the card: the UI source and the built dashboard/webui.html carry the card, the Overview
"+N reserved" and the player profile label, and the card is drawn for moderators only. (The dashboard routes
are tested in test_reserved_settings.py; the card was rendered by hand with sample data.)"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


CARD_TEXTS = [
    "Reserved places", "Keep places for my people", "Extra places", "In-game admins", "Dashboard team",
    "Friends (one BeamMP username per line, not case-sensitive)", "Discord role (optional)", "Nobody from Discord",
    "Reserved places don't get anyone past bans, maintenance, the allow-list or Discord members only. Guests never get one.",
    "Only players who linked their BeamMP name in your Discord count here.",
    "The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once.",
    "Reserved places do nothing right now: this BeamMP-Server doesn't tell the plugin its player limit.",
    "Your BeamMP-Server may be too old for reserved places - update it on the Updates page.",
    "Your hosting plan may limit how many players you may have.",
    "Set up the Discord bot first (Settings → Discord bot) to use a role.",
    "Not used in the last 7 days.", "Turn reserved places off?", "Players already on a reserved place stay connected.",
]


class ReservedCard(unittest.TestCase):
    def test_card_source_and_build_have_every_text(self):
        src, built = read("dashboard", "ui", "src", "config.jsx"), read("dashboard", "webui.html")
        for t in CARD_TEXTS:
            self.assertIn(t, src, t)
            self.assertIn(t.replace("\\", "\\\\"), built, t)

    def test_card_is_after_discord_only_and_for_moderators_only(self):
        src = read("dashboard", "ui", "src", "config.jsx")
        self.assertLess(src.index("<DiscordOnly />\n      <ReservedPlaces />"), src.index("<MapVote />"))
        # the wrapper draws nothing (and so makes no GET) unless the viewer may moderate
        self.assertRegex(src, r"const ReservedPlaces = \(\) => canModerate\(\) \? <ReservedCard /> : null;")
        self.assertEqual(src.count('useLoad("/api/reserved")'), 1)

    def test_save_posts_every_field_and_confirms_both_ways(self):
        src = read("dashboard", "ui", "src", "config.jsx")
        body = src[src.index("const save = async () =>"):src.index("const linkNote")]
        for k in ("on", "places", "admins", "team", "friends", "role"):
            self.assertRegex(body, r"\b%s:" % k if k != "on" else r"\{ on,")
        # 1.26: the dashboard's own dialog (ask) in place of confirm(), and a whole sentence per count
        self.assertIn('ask({ title: plural(p, "Keep 1 extra place for your people?", "Keep {} extra places for your people?")', body)
        self.assertIn('ask({ title: "Turn reserved places off?"', body)
        self.assertNotIn("confirm(", body)

    def test_overview_and_profile(self):
        app = read("dashboard", "ui", "src", "app.jsx")
        self.assertIn("+${d.reserved} reserved", app)
        ex = read("dashboard", "ui", "src", "extras.jsx")
        self.assertIn('FULL_WHY = ["full", "reserved_full"]', ex)
        self.assertIn('"The server was full"', ex)
        self.assertIn("evKind(h.ev, h.why)", ex)
        built = read("dashboard", "webui.html")
        for t in (" reserved", "The server was full", "reserved_full"):
            self.assertIn(t, built, t)

    def test_no_horizontal_overflow_styles_in_the_card(self):
        src = read("dashboard", "ui", "src", "config.jsx")
        card = src[src.index("function ReservedCard"):src.index("/* ---------------- map vote")]
        # only fixed pixel widths that are max-widths, never a fixed width wider than a phone
        self.assertNotRegex(card, r"[^x-]width: ?\d{3,}")


if __name__ == "__main__":
    unittest.main()
