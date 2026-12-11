"""1.26.0 polish, the Overview and the small pages (package 3), server side: real map names next to the map ids
(A-12, V-16), one message about a missing AuthKey (V-4), words for every write route in the Activity log (V-9),
the "is this card used" flag on /api/games (D-16) and the phone channel kept in a notification's "sent to" (A-21).
Also checks the page source for the client parts that are easy to break. No network: the dashboard runs in-process."""
import os
import re
import unittest
from unittest import mock

import harness
from harness import D

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "dashboard", "ui", "src")


def src(name):
    with open(os.path.join(SRC, name), encoding="utf-8") as f:
        return f.read()


class Maps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()
        cls.o = harness.owner()

    def test_every_builtin_map_has_a_name(self):
        self.assertEqual(set(D.MAP_TITLES), set(D.BUILTIN_MAPS))
        for k, v in D.MAP_TITLES.items():
            self.assertTrue(v and v != k and "_" not in v, k)

    def test_the_map_lists_carry_the_names(self):
        for path in ("/api/overview", "/api/config", "/api/mapvote", "/api/laps"):
            st, d, _ = self.o.call(path)
            self.assertEqual(st, 200, path)
            self.assertEqual(d["map_titles"], D.MAP_TITLES, path)

    def test_servers_has_the_maps_add_a_server_may_pick(self):
        st, d, _ = self.o.call("/api/servers")
        self.assertEqual(st, 200)
        self.assertEqual(d["maps"], D.BUILTIN_MAPS)
        self.assertEqual(d["map_titles"], D.MAP_TITLES)


class AuthKey(unittest.TestCase):
    """V-4: without a key the server can't start, private or public; every place says the same."""

    @classmethod
    def setUpClass(cls):
        harness.start()
        cls.o = harness.owner()

    def setUp(self):
        self.had = D.I().has_authkey()
        self.addCleanup(lambda: D.set_server_meta("main", has_authkey=True if self.had else None))
        if self.had:
            self.skipTest("this test server already has a key")

    def item(self):
        return next(i for i in self.o.call("/api/checklist")[1]["items"] if i["id"] == "authkey")

    def test_checklist_is_not_done_for_a_private_server_without_a_key(self):
        self.assertIn("Private = true", D.APP.read_config_text())
        self.assertFalse(self.item()["done"])
        D.set_server_meta("main", has_authkey=True)
        self.assertTrue(self.item()["done"])

    def test_health_says_the_shared_sentence(self):
        with mock.patch.object(D, "internet_ok", return_value=False):
            r = D.health_report()
        c = next(x for x in r["checks"] if x["id"] == "authkey")
        self.assertEqual((c["state"], c["detail"], c["fix"]), ("fail", D.AUTHKEY_MISSING, D.AUTHKEY_GET))

    def test_config_warning_says_the_shared_sentence(self):
        text = D.APP.read_config_text().replace("Private = true", "Private = false")
        _, issues = D.validate_config(text, 30815, False)
        self.assertIn(D.AUTHKEY_MISSING, [i["message"] for i in issues])

    def test_the_overview_and_checklist_use_the_same_words(self):
        self.assertIn('"No AuthKey yet."', src("app.jsx"))
        self.assertIn("The server can't start without one.", src("app.jsx"))
        self.assertIn("The server can't start without one.", src("extras.jsx"))
        self.assertIn("The server can't start without one.", src("pages.jsx"))
        self.assertEqual(D.AUTHKEY_MISSING, "No AuthKey yet. The server can't start without one.")


class ActivityWords(unittest.TestCase):
    # the write routes that are never written to the activity log (Handler: notifications/read, security/ack,
    # logout, 2fa/begin)
    NOT_LOGGED = {"/api/notifications/read", "/api/security/ack", "/api/logout", "/api/2fa/begin"}

    def test_license_ok_has_words(self):
        self.assertEqual(D.describe_action("/api/license/ok", {}), "Read the license notice")

    def test_every_write_route_has_words(self):
        missing = sorted(p for m, p in harness.routes() if m in ("POST", "PUT")
                         and p not in self.NOT_LOGGED and p not in D.ACTION_LABELS)
        self.assertEqual(missing, [])

    def test_labels_fill_in_and_drop_empty_parts(self):
        self.assertEqual(D.describe_action("/api/teaminvite", {}), "Team invites")
        self.assertEqual(D.describe_action("/api/gdrive", {"action": "connect"}), "Google Drive backups: connect")


class GamesUsed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()
        cls.o = harness.owner()

    def test_games_has_the_used_flags(self):
        st, d, _ = self.o.call("/api/games")
        self.assertEqual(st, 200)
        self.assertEqual(set(d["used"]), {"money", "totw", "challenges", "jobs", "bounties", "roleplay"})
        self.assertTrue(all(isinstance(v, bool) for v in d["used"].values()))

    def test_on_means_used_and_a_broken_part_counts_as_used(self):
        with mock.patch.object(D, "read_money_cfg", return_value={"on": True}):
            self.assertTrue(D.games_used()["money"])
        with mock.patch.object(D, "read_bounty_cfg", side_effect=OSError("broken")):
            self.assertTrue(D.games_used()["bounties"])
        with mock.patch.object(D, "read_rp_cfg", return_value={"on": False}):
            self.assertFalse(D.games_used()["roleplay"])


class PhoneDelivery(unittest.TestCase):
    def test_phone_stays_in_sent_to(self):
        harness.start()
        n = D.APP.notifier
        item = {"title": "t", "message": "m", "level": "info", "delivery": []}
        has = lambda k: k == "NTFY_TOPIC"
        with mock.patch.object(D, "ntfy_send"), mock.patch.object(n.sec, "has", side_effect=has), \
                mock.patch.object(n.s, "get", side_effect=lambda k, d=None: True if k == "ntfy_enabled" else d), \
                mock.patch.object(n, "_save"):
            n._deliver(item)
        self.assertEqual(item["delivery"], ["phone"])


class PageSource(unittest.TestCase):
    """The client parts: no browser pop-ups left, the right button in every server state, timers that rest."""

    def test_no_browser_popups_in_these_files(self):
        for f in ("app.jsx", "pages.jsx", "pi.jsx", "extras.jsx"):
            s = src(f)
            self.assertIsNone(re.search(r"(?<![\w.])(confirm|prompt)\(", s), f)

    def test_no_plain_timers_in_these_files(self):
        for f in ("app.jsx", "pages.jsx", "pi.jsx"):
            self.assertNotIn("setInterval(", src(f), f)

    def test_overview_shows_the_in_between_states(self):
        s = src("app.jsx")
        for w in ('"Starting…"', '"Stopping…"', '"Restarting…"'):
            self.assertIn(w, s)

    def test_overview_puts_the_server_first(self):
        s = src("app.jsx")
        o = s[s.index("function Overview("):]
        self.assertLess(o.index("<h2>Server control</h2>"), o.index("<Checklist />"))
        # 1.26 wave 3: Start / Stop right under the name, above the notices and the stat tiles (phone: first screen)
        self.assertLess(o.index("<StatePill "), o.index("<h2>Server control</h2>"))
        self.assertLess(o.index("<h2>Server control</h2>"), o.index('title="No AuthKey yet."'))
        self.assertLess(o.index("<h2>Server control</h2>"), o.index("!d.reviewed"))
        self.assertLess(o.index("<h2>Server control</h2>"), o.index('<div className="grid g4">'))
        self.assertLess(o.index("<Checklist />"), o.index("<News "))

    def test_news_is_not_shown_on_an_install_that_began_with_it(self):
        self.assertIn("first_version", src("app.jsx"))

    def test_news_matches_the_release_to_the_full_version(self):
        # review: whatsnew.json names the release ("1.25"), the install its full version ("1.25.0") - a plain ===
        # never matched, so News still showed on a fresh install
        import json
        with open(os.path.join(ROOT, "dashboard", "whatsnew.json"), encoding="utf-8") as f:
            v = json.load(f)["version"]
        self.assertTrue(D.EASY_VERSION == v or D.EASY_VERSION.startswith(v + "."), (v, D.EASY_VERSION))
        self.assertIn('fv.startsWith(NEWS.version + ".")', src("app.jsx"))

    def test_servers_cards_show_the_in_between_states(self):
        # review: A-11 names the Servers page too
        s = src("pages.jsx")
        c = s[s.index("function ServerCard("):s.index("function AddServer(")]
        self.assertIn("SRV_BUSY[x.status.state]", c)
        for w in ('"Starting…"', '"Stopping…"', '"Restarting…"'):
            self.assertIn(w, s)

    def test_overview_banners_offer_only_pages_this_account_can_open(self):
        # review: A-13 - a viewer or moderator has no Config, Mods or Updates page
        o = src("app.jsx")
        o = o[o.index("function Overview("):]
        for page in ("config", "updates", "mods"):
            self.assertIn('can("%s")' % page, o)
        self.assertNotIn('btn="Open Config"', o)
        self.assertNotIn('btn="Add AuthKey"', o)


if __name__ == "__main__":
    unittest.main()
