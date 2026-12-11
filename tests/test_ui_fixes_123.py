"""1.23.0 joined-tree UI fixes: string checks on the UI source and the built dashboard/webui.html for the small
help-text, search and look fixes found when the six features were first seen together."""
import os
import re
import unittest

import harness

UI = os.path.join(harness.ROOT, "dashboard", "ui", "src")


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


def built():
    with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
        return f.read()


class Fixes(unittest.TestCase):
    def test_relay_card_points_to_the_built_in_tunnel_and_warns_about_the_dashboard_port(self):
        s = src("settings.jsx")
        self.assertNotIn("easiest: install their app", s)
        self.assertIn("easiest: Health → Join without port forwarding sets it up for you.", s)
        self.assertIn("Tunnel the game port only - never the dashboard's port.", s)
        self.assertIn("Tunnel the game port only - never the dashboard's port.", built())

    def test_search_finds_reserved_places_and_delivery_jobs(self):
        s = src("search-places.js")
        self.assertIn('["config", "Reserved places", ', s)
        self.assertIn('["games", "Delivery jobs", ', s)
        self.assertIn('"Reserved places"', src("config.jsx"))   # the card title the search jumps to
        self.assertIn('"Delivery jobs"', src("games.jsx"))
        for w in ("/job", "/delivery"):
            self.assertRegex(s, r'\["games", "Delivery jobs", "[^"]*' + re.escape(w) + r'\b')

    def test_a_disabled_switch_does_not_look_on(self):
        self.assertRegex(src("styles.css"), r"\.toggle input:disabled\{[^}]*opacity")

    def test_style_preview_scrolls_into_view(self):
        s = src("serverstyles.jsx")
        m = s[s.index("function Preview("):]
        self.assertIn("scrollIntoView", m)
        self.assertIn("prefers-reduced-motion: reduce", m)
        self.assertEqual(m[:m.index("\n}\n")].count("ref={ref}"), 2)   # the loading card and the loaded card

    def test_reserved_card_names_the_discord_command(self):
        self.assertIn("or by typing /discord in the game when the Discord bot is set up (role rewards).", src("config.jsx"))

    def test_tunnel_card_headings_and_summary(self):
        s = src("health.jsx")
        t = s[s.index("function Tunnel("):]
        self.assertNotRegex(t, r"<h3 style=")
        self.assertIn("<summary className=\"small\"><b>What to know about playit.gg</b></summary>", t)

    def test_no_ceiling_hint_only_under_the_most_pay(self):
        s = src("games.jsx")
        # (1.26: in plain words, D-13)
        self.assertRegex(s, r'\["max_pay", "Most pay per delivery", "0 means no maximum of its own')
        self.assertEqual(s.count("0 means no maximum of its own"), 1)


if __name__ == "__main__":
    unittest.main()
