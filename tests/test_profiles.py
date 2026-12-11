"""Public player pages on the dashboard's side (1.19): the owner's switches, reading the plugin's profiles.tsv,
which pages show and what is on them, escaping, the rate limit, the one-minute snapshot, profiles.txt for the
plugin, and the routes. The plugin's side is in test_sec_plugin.py (PROFILES) and plugin_test.lua; the hand-over
between the two is checked here with the real plugin when Lua is installed. Only the HTTP class needs Linux."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

import harness
from harness import D
import test_sec_plugin as SP

FILES = ("profiles.tsv", "profiles.txt", "events.log", "events.log.1", "bans.txt", "badges.tsv", "laptimes.tsv", "tracks.tsv",
         "gamestats.tsv", "seasonstats.tsv", "records.tsv", "drift.tsv", "traps.tsv", "trapspeeds.tsv", "seasons.tsv",
         "games.txt", "champ.tsv", "champs.tsv", "champfinal.tsv", "challenges.tsv", "challenges.tsv.tmp")
DAY = 86400
SLUGS = {"alice": "alice23456", "bob": "bobbb23456", "carol": "carol23456", "dave": "daveb23456", "erin": "erinb23456",
         "frank": "frank23456"}


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()                     # the dashboard (D.APP) is up
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        for name in FILES:                  # put back whatever was there
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)
        old = self.inst.meta.get("profiles")
        self.addCleanup(lambda: D.set_server_meta("main", profiles=old))
        D.set_server_meta("main", profiles=None)
        s = D.APP.settings
        olds = {k: s.get(k) for k in ("remote_enabled", "credit_link")}
        self.addCleanup(s.update, olds)
        s.update({"remote_enabled": False})
        D._PROFILE_CACHE.clear()
        self.addCleanup(D._PROFILE_CACHE.clear)
        D._PUBLIC_RATE.update(t=0.0, keys={}, all=0)
        self.addCleanup(D._PUBLIC_RATE.update, t=0.0, keys={}, all=0)

    @staticmethod
    def _restore(path, old):
        if old is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "wb") as f:
                f.write(old)

    def stats(self, name):
        return os.path.join(D.INSTANCES["main"].STATS_DIR, name)

    def read(self, name):
        if not os.path.exists(self.stats(name)):
            return None
        with open(self.stats(name), encoding="utf-8", newline="") as f:
            return f.read()

    def write(self, name, text):
        with open(self.stats(name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def on(self, **kw):
        D.set_server_meta("main", profiles=dict({"on": True, "board": False, "time": False, "hidden": []}, **kw))
        D._PROFILE_CACHE.clear()

    def played(self, *who):
        """events.log: each (name, days ago) played for an hour then."""
        t, lines = D.now(), []
        for name, ago in who:
            a = t - ago * DAY - 3600
            lines.append({"t": a, "ev": "join", "id": 1, "name": name, "ip": "10.9.8.7"})
            lines.append({"t": a + 3600, "ev": "leave", "id": 1, "name": name})
        lines.sort(key=lambda e: e["t"])
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in lines))

    def pages(self, *names, state="on"):
        self.write("profiles.tsv", "".join("%s\t%s\t%s\t%s\t%d\n" % (n.lower(), n, SLUGS[n.lower()], state, D.now() - 100)
                                           for n in names))

    def snap(self):
        D._PROFILE_CACHE.clear()
        return D.public_profiles(self.inst)


class Snapshot(Base):
    def test_nothing_while_the_pages_are_off(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        with mock.patch.object(D, "read_events", side_effect=AssertionError("read while off")):
            s = self.snap()
        self.assertEqual((s["by_slug"], s["board"]), ({}, None))
        self.assertIsNone(D.find_public_profile(SLUGS["alice"]))
        self.on()
        self.assertEqual(list(self.snap()["by_slug"]), [SLUGS["alice"]])

    def test_who_has_a_page(self):
        # Alice: shown. Bob: hidden by a moderator. Carol: turned hers off. Dave: banned. Erin: last played 200 days ago.
        # Frank: banned until yesterday (that ban is over).
        self.played(("Alice", 1), ("Bob", 2), ("Carol", 3), ("Dave", 4), ("Erin", 200), ("Frank", 5))
        self.write("profiles.tsv", "".join("%s\t%s\t%s\t%s\t1\n" % (n.lower(), n, SLUGS[n.lower()], "off" if n == "Carol" else "on")
                                           for n in ("Alice", "Bob", "Carol", "Dave", "Erin", "Frank")))
        self.write("bans.txt", "DAVE\t0\tcheating\towner\t1\nFrank\t%d\tspam\towner\t1\n" % (D.now() - DAY))
        self.on(hidden=["BOB"])
        self.assertEqual(sorted(c["name"] for c in self.snap()["by_slug"].values()), ["Alice", "Frank"])
        self.on(hidden=[])
        self.assertIn("Bob", [c["name"] for c in self.snap()["by_slug"].values()])

    def test_bad_rows_of_profiles_tsv_are_skipped(self):
        self.write("profiles.tsv", "\n".join([
            "alice\tAlice\talice23456\ton\t5",          # good
            "alice\tAlice\tbobbb23456\ton\t5",          # the same name again
            "bob\tBob\talice23456\ton\t5",              # the same slug again
            "carol\tCarol\tCAROL23456\ton\t5", "carol\tCarol\tcarol12345\ton\t5", "carol\tCarol\tcarol2345\ton\t5",
            "carol\tCarol\tcarol23456\tmaybe\t5", "carol\tCarol\tcarol23456\ton\tsoon", "carol\tCarol\tcarol23456\ton\t²",
            "carol\tCarol\tcarol23456\ton", "carol\tCarol\tcarol23456\ton\t5\textra", "dave\tCarol\tcarol23456\ton\t5",
            "erin\t\tcarol23456\ton\t5", "x" * 65 + "\t" + "X" * 65 + "\tcarol23456\ton\t5",
            "dave\tDa\x1bve\tdaveb23456\toff\t7",       # control characters are taken out of the name
        ]) + "\n")
        rows = D.read_profiles()
        self.assertEqual(sorted(rows), ["alice", "dave"])
        self.assertEqual(rows["alice"], {"name": "Alice", "slug": "alice23456", "on": True, "t": 5})
        self.assertEqual(rows["dave"]["name"], "Dave")
        # at most 5000 rows, and a damaged huge file is no error
        self.write("profiles.tsv", "".join("p%d\tP%d\t%s\ton\t1\n" % (i, i, ("%010d" % i).translate(str.maketrans("0123456789", "abcdefghij")))
                                           for i in range(5100)))
        self.assertEqual(len(D.read_profiles()), 5000)

    def test_a_name_that_only_looks_like_another_never_gets_its_page(self):
        # The plugin lower-cases A-Z only, so "\u212aevin" (a Kelvin sign, not a K) is its own player there. Here
        # .lower() makes it "kevin", and the page would show Kevin's laps and games though he never asked for one.
        kelvin = "\u212aevin"
        self.played((kelvin, 1), ("Kevin", 2))
        self.write("profiles.tsv", "%s\t%s\tkevin23456\ton\t5\n\u00c1lmos\t\u00c1lmos\talmos23456\ton\t5\n" % (kelvin, kelvin))
        self.on()
        self.assertEqual(sorted(D.read_profiles()), ["\u00e1lmos"])     # other letters are fine
        self.assertNotIn("kevin23456", self.snap()["by_slug"])

    def test_a_card_has_only_the_listed_fields(self):
        t = D.now()
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice")
        self.write("badges.tsv", "Alice\tfirst_lap\t%d\nAlice\tnot_a_badge\t%d\nBob\trecord\t%d\n" % (t - 9 * DAY, t, t))
        self.write("tracks.tsv", "t1\tHill climb\t/levels/gridmap_v2/info.json\tsprint\t0,0,0;10,0,0;20,0,0\n")
        self.write("laptimes.tsv", "t1\tBob\t60000\tetk800\t%d\nt1\tAlice\t61234\tpickup\t%d\n" % (t, t))
        self.write("traps.tsv", "p1\tMain street\t/levels/gridmap_v2/info.json\t1,2,3\n")
        self.write("trapspeeds.tsv", "p1\tAlice\t187.4\tpickup\t%d\np1\tBob\tinf\tx\t%d\n" % (t, t))
        self.write("drift.tsv", "/levels/gridmap_v2/info.json\tAlice\t900\tpickup\t%d\n/levels/gridmap_v2/info.json\tAlice\t1200\tcovet\t%d\n" % (t, t))
        self.write("gamestats.tsv", "Alice\t5\t4\t3\t2\t1\t6\n")
        self.write("seasonstats.tsv", "Alice\t1\t1\t1\t0\t0\t0\n")
        self.write("records.tsv", "Alice\t987.6\t123.45\t3\n")
        self.write("seasons.tsv", "2026-10\twins\t\tAlice\t9\n")
        self.write("bans.txt", "Mallory\t0\tsecret ban reason\towner\t1\n")
        D.set_server_meta("main", player_notes={"alice": [{"id": "n1", "t": t, "by": "owner", "text": "secret note"}]})
        self.addCleanup(D.set_server_meta, "main", player_notes=None)
        self.on(time=True)
        s = self.snap()
        card = s["by_slug"][SLUGS["alice"]]
        self.assertEqual(tuple(card), D.PROFILE_CARD_KEYS)
        self.assertEqual(card["name"], "Alice")
        self.assertEqual([b["id"] for b in card["badges"]], ["first_lap"])
        self.assertEqual(card["since"], t - 9 * DAY)            # the badge is older than the first session seen
        self.assertEqual(card["hours"], 1.0)
        self.assertEqual([(x["track"], x["pos"], x["of"], x["time"]) for x in card["laps"]], [("Hill climb", 2, 2, "1:01.234")])
        self.assertEqual([(x["trap"], x["kmh"], x["pos"]) for x in card["traps"]], [("Main street", 187, 2)])     # Bob's "inf" is no crash
        self.assertEqual([(x["score"], x["car"]) for x in card["drift"]], [(1200, "covet")])
        self.assertEqual(card["games"]["all"], {"laps": 5, "races": 4, "wins": 3, "busts": 2, "escapes": 1, "cnr": 6, "party": 0})
        self.assertEqual(card["games"]["season"]["wins"], 1)
        self.assertEqual(card["km"], 123.4 if round(123.45, 1) == 123.4 else 123.5)
        self.assertEqual([x["season"] for x in card["titles"]], ["2026-10"])
        blob = json.dumps(s["by_slug"]) + D.render_player_page(card, self.inst)
        for secret in ("987", "10.9.8.7", "secret", "Mallory", "online", "last_seen", "sessions", "Bob"):
            self.assertNotIn(secret, blob, secret)

    def test_time_played_only_when_the_owner_wants_it(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on(time=False)
        card = self.snap()["by_slug"][SLUGS["alice"]]
        self.assertIsNone(card["hours"])
        self.assertNotIn("hours played", D.render_player_page(card, self.inst))
        self.on(time=True)
        card = self.snap()["by_slug"][SLUGS["alice"]]
        self.assertEqual(card["hours"], 1.0)
        self.assertIn("1 hours played", D.render_player_page(card, self.inst))

    def test_the_board_leaves_out_names_without_a_page(self):
        self.played(("Alice", 1), ("Bob", 1), ("Carol", 1))
        self.pages("Alice", "Carol")
        self.write("seasonstats.tsv", "Bob\t0\t0\t9\t0\t0\t0\nAlice\t0\t0\t5\t0\t0\t0\nCarol\t0\t0\t2\t0\t0\t0\nDave\t0\t0\t0\t0\t0\t0\n")
        self.on()
        self.assertIsNone(self.snap()["board"], "a board while the leaderboard is off")
        self.on(board=True)
        board = {b["id"]: b["rows"] for b in self.snap()["board"]}
        self.assertEqual([(r["place"], r["name"], r["n"], r["slug"]) for r in board["wins"]],
                         [(2, "Alice", 5, SLUGS["alice"]), (3, "Carol", 2, SLUGS["carol"])])
        self.assertEqual(board["busts"], [])
        page = D.render_board_page([{"server": "Test", "boards": self.snap()["board"]}])
        self.assertNotIn("Bob", page)
        self.assertIn('<a href="/player/%s"><bdi>Alice</bdi></a>' % SLUGS["alice"], page)
        # the page says "This season": a badge from before the season began doesn't count there (it still shows on the card)
        t, s0 = D.now(), D.season_start()
        self.write("badges.tsv", "Alice\tfirst_lap\t%d\nAlice\trecord\t%d\nCarol\tfirst_lap\t%d\nCarol\trace_win\t%d\n"
                   % (s0 - 10 * DAY, t, t, t))
        s = self.snap()
        board = {b["id"]: b["rows"] for b in s["board"]}
        self.assertEqual([(r["place"], r["name"], r["n"]) for r in board["badges"]], [(1, "Carol", 2), (2, "Alice", 1)])
        self.assertEqual(len(s["by_slug"][SLUGS["alice"]]["badges"]), 2)

    def test_a_season_value_that_is_not_a_number_is_skipped(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.write("seasons.tsv", "2026-10\ttrap\tMain street\tAlice\tinf\n2026-10\tlap\tHill\tAlice\tnan\n"
                                  "2026-10\twins\t\tAlice\t-1e999\n2026-10\twins\t\tAlice\t9\n")
        self.assertEqual([[w["shown"] for w in s["winners"]] for s in D.read_seasons()], [["9"]])
        self.on()
        self.assertEqual([x["shown"] for x in self.snap()["by_slug"][SLUGS["alice"]]["titles"]], ["9"])

    def test_the_public_address_is_not_looked_up_while_holding_the_lock(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        seen = []

        def base(inst=None):
            seen.append(D._PROFILE_LOCK.locked())
            return "https://a.example:1"
        with mock.patch.object(D, "public_base_url", base):
            s = self.snap()
            self.assertEqual(s["base"], "https://a.example:1")
            D.public_profiles(self.inst)            # from the snapshot: not looked up again
        self.assertEqual(seen, [False])


class Escaping(Base):
    NAME = '<script>alert(1)</script>"&'
    TRACK = '"><img src=x onerror=alert(1)>‮'

    def test_player_text_is_only_ever_escaped(self):
        t = D.now()
        self.played((self.NAME, 1), ("Evil<b>", 1))
        self.write("profiles.tsv", "%s\t%s\tevilb23456\ton\t1\nevil<b>\tEvil<b>\tbobbb23456\ton\t1\n" % (self.NAME.lower(), self.NAME))
        self.write("tracks.tsv", "t1\t%s\t%s\tloop\t0,0,0;10,0,0\n" % (self.TRACK, self.TRACK))
        self.write("laptimes.tsv", "t1\t%s\t60000\t%s\t%d\n" % (self.NAME, self.TRACK, t))
        self.write("seasonstats.tsv", "%s\t0\t0\t3\t0\t0\t0\nEvil<b>\t0\t0\t2\t0\t0\t0\n" % self.NAME)
        self.write("seasons.tsv", "2026-10\twins\t%s\t%s\t9\n" % (self.TRACK, self.NAME))
        self.on(board=True, time=True)
        D.set_server_meta("main", name='Srv <i>"x"</i>')
        self.addCleanup(D.set_server_meta, "main", name=None)
        s = self.snap()
        page = D.render_player_page(s["by_slug"]["evilb23456"], self.inst, "en", "https://a.example:1")
        board = D.render_board_page([{"server": self.inst.name, "boards": s["board"]}])
        for html_ in (page, board):
            low = html_.lower()
            self.assertNotIn("<script", low)
            self.assertNotIn("<img", low)
            self.assertNotIn("<b>", low)
            self.assertNotIn("<i>", low)
            self.assertNotIn("‮", html_)
            self.assertNotIn('"x"', html_)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;&quot;&amp;", page)
        self.assertIn("&quot;&gt;&lt;img src=x onerror=alert(1)&gt;</bdi>", page)
        # player text is never inside an attribute other than an escaped content=""
        for attr in re.findall(r'<[^>]+>', page):
            if "content=" not in attr:
                self.assertNotIn("script", attr)
                self.assertNotIn("Evil", attr)
        self.assertIn('<meta property="og:url" content="https://a.example:1/player/evilb23456">', page)
        self.assertIn('<meta property="og:description" content="0 race wins · 0 badges · 1 lap records">', page)
        # a name made of placeholders stays text
        card = dict(s["by_slug"]["evilb23456"], name="__BODY____META__")
        p2 = D.render_player_page(card, self.inst)
        self.assertEqual((p2.count("__BODY____META__"), p2.count("<main>"), p2.count("<style>")), (3, 1, 1))   # h1, title, og:title
        p3 = D.render_public_message("__BODY__ __STYLE__")
        self.assertEqual((p3.count("__BODY__"), p3.count("<main>")), (2, 1))

    def test_the_texts_of_the_pages(self):
        with open(os.path.join(harness.ROOT, "dashboard", "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        used = set(re.findall(r'\b(?:pt\(lang, |T\()"([^"]+)"', src))
        self.assertTrue(used)
        self.assertEqual(used - set(D.PUBLIC_KEYS), set(), "texts missing from PUBLIC_KEYS")
        for _, title in D.PROFILE_BOARDS:
            self.assertIn(title, D.PUBLIC_KEYS)
        for k in D.PUBLIC_KEYS:
            self.assertNotIn("<", k)
        self.assertEqual(D.pt("en", "Place {} of {}", 3, "{}"), "Place 3 of {}")
        self.assertEqual(D.pt("en", "{} badges"), "{} badges".replace("{}", ""))


class Challenges(Base):
    """1.20 WP4: the "Challenges completed: {}" line of a player's page, from the lifetime rows of challenges.tsv."""
    LINE = "Challenges completed: "

    def chal(self, rows, end=True):
        out = ["#v\t1", "#day\t2026-12-01\td_km:20:30", "#week\t2026-11-30\tw_wins:2:150"]
        out += ["\t".join(str(x) for x in r) for r in rows]
        self.write("challenges.tsv", "\n".join(out + (["#end"] if end else [])) + "\n")

    def page(self, slug):
        card = self.snap()["by_slug"][slug]
        return card, D.render_player_page(card, self.inst)

    def test_the_line_only_when_one_was_completed(self):
        t = D.now()
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on()
        # no file: 0 for everyone, no line, and the page still works
        for slug in (SLUGS["alice"], SLUGS["bob"]):
            card, html_ = self.page(slug)
            self.assertEqual(card["chal"], 0)
            self.assertNotIn(self.LINE, html_)
        # Alice completed 7 (her row is written with another case), Bob has a row with 0 and only today's progress
        self.chal([("ALICE", "t", "all", 7, t), ("Bob", "t", "all", 0, 0), ("Bob", "d", "d_km", 4200, 0)])
        card, html_ = self.page(SLUGS["alice"])
        self.assertEqual(card["chal"], 7)
        self.assertIn('<p style="margin:0">Challenges completed: 7</p>', html_)     # the Games section with only this line
        self.assertIn("<h2>Games</h2>", html_)
        self.assertNotIn("Nothing here yet.", html_)
        card, html_ = self.page(SLUGS["bob"])
        self.assertEqual(card["chal"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertNotIn("<h2>Games</h2>", html_)
        self.assertIn("Nothing here yet.", html_)
        # under the games table when there is one
        self.write("gamestats.tsv", "Alice\t0\t4\t3\t0\t0\t0\n")
        _, html_ = self.page(SLUGS["alice"])
        self.assertIn('</table><p style="margin:8px 0 0">Challenges completed: 7</p>', html_)
        self.assertEqual(html_.count(self.LINE), 1)

    def test_a_damaged_file_shows_no_line_and_no_error(self):
        t = D.now()
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        for broken in (lambda: self.chal([("Alice", "t", "all", 7, t)], end=False),            # no #end line
                       lambda: self.write("challenges.tsv", "#v\t1\n#day\tsoon\t\n#week\t\t\nAlice\tt\tall\t7\t1\n#end\n"),
                       lambda: self.write("challenges.tsv", "#v\t1\nAlice\tt\tall\t7\t1\n#" + "x" * D.CHAL_FILE_MAX + "\n#end\n")):
            broken()
            card, html_ = self.page(SLUGS["alice"])
            self.assertEqual(card["chal"], 0)
            self.assertNotIn(self.LINE, html_)
            self.assertIn("<h1><bdi>Alice</bdi></h1>", html_)
        # hostile numbers are never a fraction or an error: read as the plugin reads them (1e999 is the top of the range)
        for n, want in (("1e999", D.CHAL_N_MAX), ("nan", 0), ("-5", 0), ("0x10", 0), ("7.5", 7),("²", 0), ("inf", 0)):
            self.chal([("Alice", "t", "all", n, t)])
            card, html_ = self.page(SLUGS["alice"])
            self.assertIs(type(card["chal"]), int, n)
            self.assertEqual(card["chal"], want, n)
            self.assertEqual(self.LINE in html_, want > 0, n)

    def test_hidden_and_look_alike_players(self):
        t = D.now()
        self.played(("Alice", 1), ("Kevin", 1))
        self.write("profiles.tsv", "alice\tAlice\t%s\ton\t5\nkevin\tKevin\tkevin23456\ton\t5\n" % SLUGS["alice"])
        # a total under the Kelvin-sign spelling ("Kevin" lower-cases to "kevin" in Python) is another player's
        self.chal([("Alice", "t", "all", 3, t), ("Kevin", "t", "all", 99, t)])
        self.on(hidden=["alice"])
        self.assertNotIn(SLUGS["alice"], self.snap()["by_slug"])
        self.assertIsNone(D.find_public_profile(SLUGS["alice"]))        # the route answers 404 for it (Http class)
        card, html_ = self.page("kevin23456")
        self.assertEqual(card["chal"], 0)
        self.assertNotIn(self.LINE, html_)
        self.on()
        self.assertEqual(self.page(SLUGS["alice"])[0]["chal"], 3)

    def test_names_the_files_cannot_give_back_are_other_players(self):
        """(review) Rows in the plugin's own order (sorted by its ASCII-lower-case key): a spaced or no-break-spaced
        spelling and the Kelvin-sign spelling never lend their total to the real player, and never hide his."""
        t = D.now()
        self.played(("Alice", 1), ("Bob", 1), ("Kevin", 1))
        self.write("profiles.tsv", "".join("%s\t%s\t%s\ton\t5\n" % (n.lower(), n, s) for n, s in
                                           (("Alice", SLUGS["alice"]), ("Bob", SLUGS["bob"]), ("Kevin", "kevin23456"))))
        self.chal([(" Alice", "t", "all", 50, t), ("Alice", "t", "all", 2, t), ("Alice ", "t", "all", 40, t),
                   ("Bob ", "t", "all", 30, t), ("Bob ", "t", "all", 20, t),
                   ("kevin", "t", "all", 5, t), ("Kevin", "t", "all", 99, t)])
        self.on()
        self.assertEqual(self.page(SLUGS["alice"])[0]["chal"], 2)
        card, html_ = self.page(SLUGS["bob"])
        self.assertEqual(card["chal"], 0)
        self.assertNotIn(self.LINE, html_)
        card, html_ = self.page("kevin23456")
        self.assertEqual(card["chal"], 5)
        self.assertIn("Challenges completed: 5<", html_)

    def test_one_read_of_the_file_a_snapshot(self):
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on()
        real = D.read_chal
        with mock.patch.object(D, "read_chal", side_effect=real) as m:
            self.snap()
            D.public_profiles(self.inst)                 # from the cache
        self.assertEqual(m.call_count, 1)

    def test_in_another_language(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.chal([("Alice", "t", "all", 12, D.now())])
        self.on()
        card = self.snap()["by_slug"][SLUGS["alice"]]
        with mock.patch.object(D, "public_lang", return_value={"Challenges completed: {}": "Teljesített kihívások: {}"}):
            self.assertIn("Teljesített kihívások: 12", D.render_player_page(card, self.inst, "hu"))


class RateLimit(Base):
    def test_per_address_overall_and_the_table(self):
        for _ in range(40):
            self.assertTrue(D.public_rate_ok("203.0.113.5"))
        self.assertFalse(D.public_rate_ok("203.0.113.5"))
        self.assertTrue(D.public_rate_ok("203.0.113.6"))
        # an IPv6 /64 is one address
        for i in range(40):
            self.assertTrue(D.public_rate_ok("2001:db8::%x" % (i + 1)))
        self.assertFalse(D.public_rate_ok("2001:db8::ffff"))
        # 600 for everyone together
        n = sum(1 for i in range(1000) if D.public_rate_ok("198.51.%d.%d" % (i // 200, i % 200)))
        self.assertEqual(n + 40 + 1 + 40, 600)
        self.assertFalse(D.public_rate_ok("192.0.2.200"))
        self.assertTrue(D.public_rate_ok("127.0.0.1") if not D.on_mac() else True, "the server computer itself")
        # a new minute starts again
        D._PUBLIC_RATE["t"] -= 61
        self.assertTrue(D.public_rate_ok("203.0.113.5"))
        # at most 2000 addresses in the table
        with mock.patch.object(D, "PUBLIC_RATE_ALL", 10 ** 6):
            D._PUBLIC_RATE.update(t=0.0, keys={}, all=0)
            ok = sum(1 for i in range(2100) if D.public_rate_ok("100.64.%d.%d" % (i // 250, i % 250)))
        self.assertEqual(ok, 2000)
        self.assertEqual(len(D._PUBLIC_RATE["keys"]), 2000)


class Cache(Base):
    def test_one_read_of_events_log_a_minute(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        real, calls = D.read_events, []

        def counting(*a, **kw):
            calls.append(1)
            return real(*a, **kw)
        with mock.patch.object(D, "read_events", counting):
            for _ in range(20):
                self.assertTrue(D.find_public_profile(SLUGS["alice"]))
                self.assertIsNone(D.find_public_profile("nobody2345"))
            self.assertEqual(len(calls), 1)
            D.profiles_reset("main")                # a change in the dashboard
            D.find_public_profile(SLUGS["alice"])
            self.assertEqual(len(calls), 2)
            D._PROFILE_CACHE["main"]["t"] -= 61     # a minute later
            D.find_public_profile(SLUGS["alice"])
            self.assertEqual(len(calls), 3)

    def test_clear_statistics_empties_the_pages(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        self.assertTrue(D.find_public_profile(SLUGS["alice"]))
        sent = []
        fake = types.SimpleNamespace(send=lambda code, *a, **kw: sent.append(code))
        D.Handler.post_players_clear(fake, {})          # "Clear statistics" on the Players page
        self.assertEqual(sent, [200])
        self.assertIsNone(D.find_public_profile(SLUGS["alice"]), "a page from the old snapshot")

    def test_the_snapshot_puts_the_server_back(self):
        self.on()
        D._TL.inst = None
        D.public_profiles(self.inst)
        self.assertIsNone(getattr(D._TL, "inst", None))


class PluginFile(Base):
    def test_profiles_txt(self):
        path = self.stats("profiles.txt")
        self.assertFalse(D.write_profiles_txt(self.inst), "made for a server that never had the pages on")
        self.assertFalse(os.path.exists(path))
        self.on()
        with mock.patch.object(D, "public_ip", side_effect=AssertionError("looked up with remote access off")):
            self.assertTrue(D.write_profiles_txt(self.inst))
        self.assertIn("\nmode=on\nurl=\n", self.read("profiles.txt"))
        self.assertFalse(D.write_profiles_txt(self.inst), "written again without a change")
        D.APP.settings.update({"remote_enabled": True})
        with mock.patch.object(D, "duck_host", lambda: "my-server.duckdns.org"):
            self.assertTrue(D.write_profiles_txt(self.inst))
        self.assertIn("\nurl=https://my-server.duckdns.org:%s\n" % D.APP.settings.get("port"), self.read("profiles.txt"))
        with mock.patch.object(D, "duck_host", lambda: ""), mock.patch.object(D, "public_ip", lambda: "2001:db8::1"):
            self.assertEqual(D.public_base_url(), "https://[2001:db8::1]:%s" % D.APP.settings.get("port"))
        with mock.patch.object(D, "duck_host", lambda: ""), mock.patch.object(D, "public_ip", lambda: None):
            self.assertEqual(D.public_base_url(), "")
        with mock.patch.object(D, "duck_host", lambda: 'x"><script>'):
            self.assertEqual(D.public_base_url(), "")
        D.APP.settings.update({"remote_enabled": False})
        self.on(on=False)
        self.assertTrue(D.write_profiles_txt(self.inst))
        self.assertIn("\nmode=off\nurl=\n", self.read("profiles.txt"))


class Profile(Base):
    def test_the_profile_dialog_and_the_card(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.assertEqual(D.player_profile("Alice")["public"], {"state": "on", "hidden": False, "slug": SLUGS["alice"]})
        self.assertIsNone(D.player_profile("Bob")["public"])
        self.on(hidden=["bob"])
        self.assertEqual(D.player_profile("Bob")["public"], {"state": "off", "hidden": True, "slug": ""})
        self.assertNotIn("public", D.player_card("Alice"))


class Languages(Base):
    """The pages in the visitor's language (WP9): which language is picked, the "public" section of the language
    files, numbered {}, the language links at the bottom, and one cached page per language. No HTTP."""
    HU = {"Badges": "Kitűzők", "Place {} of {}": "{2} közül {1}.", "Player page on {}": "Játékosoldal - {}",
          "Language": "Nyelv", "Nothing here yet.": "Itt még nincs semmi.", "This page does not exist.": "Ez az oldal nem létezik.",
          "{} badges": "{} kitűző", "Leaderboard": "Ranglista",
          # not used: wrong number of {}, markup, a key the pages don't have, an empty one, not text
          "{} race wins": "győzelmek", "Best lap times": "<b>Köridők</b>", "Not a page text": "x", "Map": " ", "Car": 5}

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="es-publang-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(D, "LANG_DIR", self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.fresh()
        self.addCleanup(self.fresh)
        self.lang("hu", "Magyar", self.HU)
        self.lang("pt-br", "Português (Brasil)", {"Badges": "Emblemas"})
        self.lang("de", "Deutsch", None)            # a dashboard translation without the pages
        self.lang("fr", "Français", {})              # an empty section is no translation either

    @staticmethod
    def fresh():
        D._PUBLIC_LANG.clear()
        D._PUBLIC_LANGS.update(t=-1e9, dir=None, v=[])

    def lang(self, code, name, public):
        d = {"language": name, "strings": {"Save": "x"}}
        if public is not None:
            d["public"] = public
        with open(os.path.join(self.dir, code + ".json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        self.fresh()

    def test_which_language(self):
        P = D.pick_public_lang
        self.assertEqual(D.public_langs(), [("hu", "Magyar"), ("pt-br", "Português (Brasil)")])
        for header, want in (("hu", "hu"), ("hu-HU,hu;q=0.9,en;q=0.8", "hu"), ("pt-BR,pt;q=0.9", "pt-br"), ("pt", "pt-br"),
                             ("PT_br", "pt-br"), ("de-AT,de;q=0.9,hu;q=0.5", "hu"), ("en-US,hu", "en"), ("hu;q=0,pt", "pt-br"),
                             ("fr", "en"), ("", "en"), (None, "en"), ("*", "en"), ("<script>,;;;,,==", "en"),
                             ("x" * 5000 + ",hu", "en"), ("xx," * 70 + "hu", "en"), ("xx," * 8 + "hu", "en"),
                             ("xx," * 7 + "hu", "hu"), ("ü,hu", "hu"), ("../hu", "en")):
            self.assertEqual(P(header), want, header and header[:40])
        # ?lang= wins when the pages are translated into it, and ?lang=en always gives English
        self.assertEqual(P("hu", {"lang": "pt-br"}), "pt-br")
        self.assertEqual(P("hu", {"lang": "en"}), "en")
        for bad in ("../x", "../hu", "de", "xx", "hu.json", "HU/../pt-br", "h" * 5000, "", "%2e%2e"):
            self.assertEqual(P("pt", {"lang": bad}), "pt-br", bad)
        # nothing outside the language folder is ever looked at
        self.assertEqual(D.public_lang("../hu"), {})
        self.assertEqual(D.public_lang("hu/../de"), {})
        self.assertEqual(D.public_lang("en"), {})

    def test_the_section_and_its_texts(self):
        texts = D.public_lang("hu")
        self.assertEqual(set(texts), {"Badges", "Place {} of {}", "Player page on {}", "Language", "Nothing here yet.",
                                      "This page does not exist.", "{} badges", "Leaderboard"})
        self.assertEqual(D.pt("hu", "Badges"), "Kitűzők")
        self.assertEqual(D.pt("hu", "Place {} of {}", 3, 12), "12 közül 3.")             # numbered: the order changes
        self.assertEqual(D.pt("hu", "Place {} of {}", "{2}", "{1}"), "{1} közül {2}.")    # a value is never filled in again
        self.assertEqual(D.pt("hu", "{} race wins", 4), "4 race wins")                   # a bad translation stays English
        self.assertEqual(D.pt("hu", "Best lap times"), "Best lap times")
        self.assertEqual(D.pt("pt-br", "Place {} of {}", 1, 2), "Place 1 of 2")         # not translated: English
        self.assertEqual(D.pt("en", "Badges"), "Badges")
        self.assertEqual(D.pt("xx", "Badges"), "Badges")
        # a changed file is read again; a broken or removed one gives English
        self.lang("hu", "Magyar", {"Badges": "Jelvények"})
        self.assertEqual(D.pt("hu", "Badges"), "Jelvények")
        with open(os.path.join(self.dir, "hu.json"), "w", encoding="utf-8") as f:
            f.write('{"public": {"Badges": ')
        self.assertEqual(D.pt("hu", "Badges"), "Badges")
        os.remove(os.path.join(self.dir, "hu.json"))
        self.fresh()
        self.assertEqual(D.pt("hu", "Badges"), "Badges")
        self.assertEqual(D.public_langs(), [("pt-br", "Português (Brasil)")])

    def card(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.write("badges.tsv", "Alice\tfirst_lap\t%d\n" % (D.now() - 3600))
        self.on()
        return self.snap()["by_slug"][SLUGS["alice"]]

    def test_a_page_in_another_language(self):
        card = self.card()
        self.assertTrue(card["badges"], "the card needs a badge for this test")
        page = D.render_player_page(card, self.inst, "hu")
        self.assertIn('<html lang="hu">', page)
        self.assertIn("<h2>Kitűzők</h2>", page)
        self.assertIn("Játékosoldal - " + D.pub_text(self.inst.name), page)
        # the other languages at the bottom; this one isn't a link
        self.assertIn('Nyelv: <a href="?lang=en" hreflang="en" lang="en">English</a> · <b lang="hu">Magyar</b> · '
                      '<a href="?lang=pt-br" hreflang="pt-br" lang="pt-br">Português (Brasil)</a>', page)
        en = D.render_player_page(card, self.inst, "en")
        self.assertIn('<html lang="en">', en)
        self.assertIn("<h2>Badges</h2>", en)
        self.assertIn('Language: <b lang="en">English</b>', en)
        board = D.render_board_page([], "hu")
        self.assertIn("<h1>Ranglista</h1>", board)
        self.assertIn('<b lang="hu">Magyar</b>', board)
        self.assertIn("Ez az oldal nem létezik.", D.render_public_message(D.pt("hu", "This page does not exist."), "hu"))
        # without any "public" section the pages are English, with no language links (the cut line for D17)
        for code in ("hu", "pt-br", "fr"):
            os.remove(os.path.join(self.dir, code + ".json"))
        self.fresh()
        page = D.render_player_page(card, self.inst, D.pick_public_lang("hu"))
        self.assertIn('<html lang="en">', page)
        self.assertIn("<h2>Badges</h2>", page)
        self.assertNotIn("?lang=", page)
        self.assertNotIn("Language", page)

    def test_badge_and_season_title_names_are_page_texts(self):
        """A player's page lists badges and season titles by name, so those names are texts of the pages too: in
        PUBLIC_KEYS (what tools/i18n.py gives the translators) and shown in the page's language."""
        for b in D.BADGES:
            self.assertIn(b[1], D.PUBLIC_KEYS, b[0])
        for label in D.SEASON_CATS.values():
            self.assertIn(label, D.PUBLIC_KEYS, label)
        self.lang("hu", "Magyar", dict(self.HU, **{"First lap": "Első kör", "Most race wins": "Legtöbb győzelem"}))
        card = dict(self.card(), titles=[{"season": "2026-10", "title": "Most race wins", "what": "", "shown": "7"}])
        page = D.render_player_page(card, self.inst, "hu")
        self.assertIn("<li>Első kör</li>", page)
        self.assertIn("<td>Legtöbb győzelem</td>", page)
        en = D.render_player_page(card, self.inst, "en")
        self.assertIn("<li>First lap</li>", en)
        self.assertIn("<td>Most race wins</td>", en)

    def test_a_language_name_is_only_text(self):
        self.lang("hu", '<img src=x>‮"Magyar"', {"Badges": "Kitűzők"})
        foot = D._public_foot("en")
        self.assertNotIn("<img", foot)
        self.assertNotIn("‮", foot)
        self.assertIn("&lt;img src=x&gt;&quot;Magyar&quot;", foot)

    def test_one_cached_page_per_language(self):
        self.card()
        sent = []
        h = D.Handler.__new__(D.Handler)
        h.client_address = ("203.0.113.9", 50000)
        h.public_page = lambda code, html_: sent.append((code, html_))
        with mock.patch.object(D, "public_rate_ok", lambda ip: True):
            for header, q in (("hu-HU,hu;q=0.9", {}), ("en-GB", {}), ("en-GB", {"lang": "hu"}), ("de", {}), ("hu", {})):
                h.headers = {"Accept-Language": header}
                h.player_page("/player/" + SLUGS["alice"], q)
            h.headers = {"Accept-Language": "hu"}
            h.player_page("/player/nobody2345", {})
            self.on(board=True)
            h.board_page({})
        langs = [re.search(r'<html lang="([^"]+)">', x).group(1) for _, x in sent]
        self.assertEqual([c for c, _ in sent], [200, 200, 200, 200, 200, 404, 200])
        self.assertEqual(langs, ["hu", "en", "hu", "en", "hu", "hu", "hu"])
        self.assertIn("Ez az oldal nem létezik.", sent[5][1])
        self.assertIn("Ranglista", sent[6][1])
        self.assertEqual(sent[0][1], sent[4][1], "the second Hungarian visit gets the cached page")
        self.assertNotEqual(sent[0][1], sent[1][1])
        # a language picked with ?lang= stays on the leaderboard's links to the players; the browser's own does not need to
        link = '<a href="/player/%s' % SLUGS["alice"]
        self.assertIn(link + '"><bdi>', sent[6][1])
        with mock.patch.object(D, "public_rate_ok", lambda ip: True):
            for header, q in (("en", {"lang": "hu"}), ("hu", {"lang": "en"}), ("hu", {"lang": "../x"}), ("hu", {"lang": "de"})):
                h.headers = {"Accept-Language": header}
                h.board_page(q)
        self.assertIn(link + '?lang=hu"><bdi>', sent[7][1])
        self.assertIn('<html lang="en">', sent[8][1])
        self.assertIn(link + '?lang=en"><bdi>', sent[8][1])
        for x in sent[9:]:          # a ?lang= the pages don't have: the browser's language, and links without ?lang=
            self.assertIn('<html lang="hu">', x[1])
            self.assertIn(link + '"><bdi>', x[1])

    def test_a_file_removed_while_the_list_is_made(self):
        real = D.public_lang

        def gone(code):     # another request notices the file is gone between the check and the name lookup
            texts = real(code)
            D._PUBLIC_LANG.pop(os.path.join(self.dir, code + ".json"), None)
            return texts
        with mock.patch.object(D, "public_lang", gone):
            self.assertEqual(D.public_langs(), [("hu", "hu"), ("pt-br", "pt-br")])


def public_section_problems(code, sec, keys):
    """What is wrong with the "public" section of one language file: missing or unknown texts, a {} lost, markup."""
    bad = []
    if not isinstance(sec, dict):
        return ["%s: public is not a list of texts" % code]
    for k in keys:
        if k not in sec:
            bad.append("%s: missing %r" % (code, k))
    for k, v in sec.items():
        if k not in keys:
            bad.append("%s: %r is not a text of the pages" % (code, k))
        elif not isinstance(v, str) or not v.strip():
            bad.append("%s: %r is empty" % (code, k))
        elif "<" in v or ">" in v:
            bad.append("%s: %r has markup" % (code, k))
        elif not D._public_ok(k, v):
            bad.append("%s: %r -> %r has other {} than the English" % (code, k, v))
    return bad


class LanguageFiles(unittest.TestCase):
    """Every language file that translates the public pages has all their English texts, keeps every {} and has no
    markup. (Until the translation pass no file has the section, and the pages are English.)"""

    def test_every_public_section(self):
        lang_dir = os.path.join(harness.ROOT, "dashboard", "lang")
        keys = list(D.PUBLIC_KEYS)
        bad = []
        for n in sorted(os.listdir(lang_dir)):
            if n.endswith(".json"):
                with open(os.path.join(lang_dir, n), encoding="utf-8") as f:
                    d = json.load(f)
                if "public" in d:
                    bad += public_section_problems(n[:-5], d["public"], keys)
        self.assertEqual(bad, [])

    def test_the_check_itself(self):
        keys = ["Badges", "Place {} of {}", "{} badges"]
        good = {"Badges": "Kitűzők", "Place {} of {}": "{2} közül {1}.", "{} badges": "{} kitűző"}
        self.assertEqual(public_section_problems("hu", good, keys), [])
        self.assertEqual(len(public_section_problems("hu", dict(good, **{"Place {} of {}": "{} közül"}), keys)), 1)
        self.assertEqual(len(public_section_problems("hu", dict(good, **{"Place {} of {}": "{3} {1}"}), keys)), 1)
        self.assertEqual(len(public_section_problems("hu", dict(good, Badges="<b>K</b>"), keys)), 1)
        self.assertEqual(len(public_section_problems("hu", dict(good, Extra="x"), keys)), 1)
        self.assertEqual(len(public_section_problems("hu", {"Badges": "K"}, keys)), 2)
        self.assertEqual(len(public_section_problems("hu", [], keys)), 1)


class Page(unittest.TestCase):
    """The Games page's Public player pages card and the profile's pill and button (dashboard/ui/src, built into
    webui.html). No HTTP, so this runs on Windows too."""
    UI = os.path.join(harness.ROOT, "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def test_the_card(self):
        games = self.src("games.jsx")
        card = games[games.index("function PublicPages()"):games.index("function Seasons(")]
        self.assertIn('useLoad("/api/profiles")', card)
        # the three switches are the three keys post_profiles takes, and only the owner sees them
        for key in ("on", "board", "time"):
            self.assertIn('id="pp_%s" checked={d.%s}' % (key, key), card)
            self.assertIn('set("%s", e.target.checked)' % key, card)
        self.assertIn('send("/api/profiles", { [key]: on })', card)
        self.assertIn("{owner && <>", card)
        self.assertIn("const owner = isOwnerHere();", card)
        # owner = the owner account on the selected server, not SESSION.role alone
        owner = games[games.index("export function isOwnerHere()"):games.index("function PublicPages()")]
        self.assertIn("!L.myRole() && ", owner)
        # turning the pages on asks first
        self.assertIn('key === "on" && on && !(await ask({ title: "Turn on public player pages?", text: "Anyone with a link can see that player\'s stats."', card)
        # hide and show send what post_profiles_hide reads
        self.assertIn('send("/api/profiles/hide", { name: p.name, state: hidden ? "hidden" : "shown" })', card)
        # the links: what get_profiles sends, a slug only in a path
        for t in ('d.base + "/player/" + p.slug', 'href={"/player/" + p.slug}', 'd.base + "/leaderboard"', "{p.visible && ",
                  ": !d.remote && <Warn>", "{d.ip_hidden ? <Warn>", "d.players.map(", "d.total === 1"):
            self.assertIn(t, card)
        self.assertNotIn("dangerouslySetInnerHTML", card)
        # after the results card and the overlay, before the recap; for those who may see players
        page = games[games.index("export function Games("):]
        self.assertLess(page.index("<Spread "), page.index("<PublicPages "))
        self.assertLess(page.index("<PublicPages "), page.index("<Recap "))
        # (1.26: mod = canModerate(); the card is drawn when it comes near the screen)
        self.assertIn("mod = canModerate()", page)
        self.assertIn('{mod && <Later places={["Public player pages"]}><PublicPages key={"p" + reload} /></Later>}', page)
        self.assertIn('["/profile on", "get a public page with your stats and a link to share"]', games)
        self.assertIn('["games", "Public player pages", "profile link share leaderboard"]', self.src("search-places.js"))

    def test_the_profile(self):
        extras = self.src("extras.jsx")
        for t in ("p.public.hidden", 'p.public.state === "on"', '"Public page"', '"Hide public page"', '"Show public page"',
                  'L.api("/api/profiles/hide", { json: { name: p.name, state: hidden ? "hidden" : "shown" } })'):
            self.assertIn(t, extras)

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ("Public player pages",
                  "A page for each player with their stats, badges and best times. Players turn it on themselves with /profile on, and share it with a link. No addresses or Discord names are shown.",
                  "Public leaderboard page", "One page with the top players and links to their pages.", "Show time played",
                  "Players with a public page", "Nobody has a public page yet.", "Hide", "Show", "Hidden", "Open page", "Copy link",
                  "Hide public page", "Show public page", "Public page",
                  "Turn on public player pages?", "Anyone with a link can see that player's stats.",
                  "Only people on your network can open these links until access from the internet is on (Settings → Access from the internet). Players get their link in the chat once it is.",
                  "1 page", "{} pages", "get a public page with your stats and a link to share",
                  "1 credit", "{} credits"):     # the money line of the same dialog (WP7)
            self.assertIn(k, i18n.keys, k)
        self.assertEqual(i18n.public_keys(), list(D.PUBLIC_KEYS))

    def test_page_is_built(self):
        with open(os.path.join(self.UI, os.pardir, "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Players with a public page", "/api/profiles/hide", "pp_board", "Show public page", "/profile on"):
            self.assertIn(text, page, "run: cd dashboard/ui && npm run build")


class Roles(unittest.TestCase):
    def test_who_may_use_the_routes(self):
        self.assertEqual((D.required_role("GET", "/api/profiles"), D.perm_group("GET", "/api/profiles")), ("moderator", "players"))
        self.assertEqual((D.required_role("POST", "/api/profiles"), D.perm_group("POST", "/api/profiles")), ("owner", "owner"))
        self.assertEqual((D.required_role("POST", "/api/profiles/hide"), D.perm_group("POST", "/api/profiles/hide")),
                         ("moderator", "players"))
        for name in ("get_profiles", "post_profiles", "post_profiles_hide"):
            self.assertTrue(callable(getattr(D.Handler, name, None)), name)
        self.assertEqual(D.describe_action("/api/profiles", {"on": True}), "Changed public player pages")
        self.assertEqual(D.describe_action("/api/profiles/hide", {"name": "Bob", "state": "hidden"}), "Public page of Bob: hidden")


class Headers(unittest.TestCase):
    """Only a public player page may be cached. Every other answer keeps the "no-store" it had before 1.19, also
    the ones that add a Cache-Control of their own (the status page, icons, the language files)."""

    def sent(self, extra):
        h = D.Handler.__new__(D.Handler)
        got = []
        h.send_header = lambda k, v: got.append((k, v))
        h.end_headers = lambda: None
        h.connection = None
        h.headers_common("text/html", 1, extra)
        return [v for k, v in got if k == "Cache-Control"]

    def test_only_public_pages_drop_no_store(self):
        self.assertEqual(self.sent(None), ["no-store"])
        self.assertEqual(self.sent({"Cache-Control": "max-age=20"}), ["no-store", "max-age=20"])     # /status, as in 1.18
        self.assertEqual(self.sent({"Cache-Control": "no-cache"}), ["no-store", "no-cache"])         # language files
        self.assertEqual(self.sent({"Cache-Control": "public, max-age=60"}), ["public, max-age=60"])


class WithThePlugin(unittest.TestCase):
    """The dashboard writes profiles.txt, the real plugin answers /profile on with the link and writes profiles.tsv,
    and the dashboard shows that page."""

    BODY = r'''
local P = esTestG.prof
P.cfgAt = -1e9
chats = {}
eq(esOnChat(2, "Bob", "/profile on"), 1)
local slug = read("profiles.tsv"):match("^bob\tBob\t(%w+)\ton\t")
assert(slug, read("profiles.tsv"))
eq(to(2), "Your public page is on: https://my-server.duckdns.org:30815/player/" .. slug)
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-profiles-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={"profiles": {"on": True}}, STATS_DIR=data, name="Test")
        s = D.APP.settings
        olds = {k: s.get(k) for k in ("remote_enabled", "port")}
        self.addCleanup(s.update, olds)
        s.update({"remote_enabled": True, "port": 30815})
        with mock.patch.object(D, "duck_host", lambda: "my-server.duckdns.org"):
            self.assertTrue(D.write_profiles_txt(inst))
        s.update(olds)
        script = os.path.join(d, "profiles_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        rows = D.read_profiles(inst)
        self.assertEqual(list(rows), ["bob"])
        self.assertTrue(D.PROFILE_SLUG_RE.fullmatch(rows["bob"]["slug"]))


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class Http(Base):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def user(self, name, role):
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertIn(st, (200, 400), d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def get(self, path):
        c = harness.Client(self.base, origin=False)
        return c.call(path)

    def test_pages_need_the_owner_and_the_player(self):
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        st, body, h = self.get("/player/" + SLUGS["alice"])
        self.assertEqual(st, 404, "a page by default")
        not_found = body
        self.assertEqual(h.get("Cache-Control"), "no-store")
        self.assertEqual(self.get("/leaderboard")[0], 404)
        st, d, _ = self.owner.call("/api/profiles", {"on": True})
        self.assertEqual((st, d.get("note")), (200, "Player pages are public now - anyone with a link can see them."))
        self.assertIn("mode=on\nurl=\n", self.read("profiles.txt"))
        st, body, h = self.get("/player/" + SLUGS["alice"])
        self.assertEqual(st, 200)
        self.assertIn(b"Alice", body)
        self.assertEqual(h.get("Cache-Control"), "public, max-age=60")
        self.assertEqual(h.get_all("Cache-Control"), ["public, max-age=60"])
        self.assertEqual(h.get("Content-Security-Policy"), D.PUBLIC_CSP)
        self.assertEqual((h.get("Referrer-Policy"), h.get("X-Robots-Tag"), h.get("Vary")), ("no-referrer", "noindex", "Accept-Language"))
        self.assertEqual(h.get_all("Referrer-Policy"), ["no-referrer"])
        # HEAD: the headers, no body
        c = harness.Client(self.base, origin=False)
        st, body, _ = c.call("/player/" + SLUGS["alice"], method="HEAD")
        self.assertEqual((st, body), (200, {}))
        # unknown, malformed, hidden and turned off all get the same answer
        st, d, _ = self.owner.call("/api/profiles/hide", {"name": "Bob", "state": "hidden"})
        self.assertEqual((st, d.get("note")), (200, "Bob's page is hidden."))
        self.write("profiles.tsv", "alice\tAlice\t%s\toff\t1\nbob\tBob\t%s\ton\t1\n" % (SLUGS["alice"], SLUGS["bob"]))
        D._PROFILE_CACHE.clear()
        for slug in (SLUGS["alice"], SLUGS["bob"], "nobody2345", "AAAAAAAAAA", "x" * 300, "../../etc"):
            st, body, h = self.get("/player/" + slug)
            self.assertEqual((st, body), (404, not_found), slug)
        st, d, _ = self.owner.call("/api/profiles/hide", {"name": "Bob", "state": "shown"})
        self.assertEqual((st, d.get("note")), (200, "Bob's page is visible again."))
        self.assertEqual(self.get("/player/" + SLUGS["bob"])[0], 200)
        # the leaderboard needs its own switch
        self.assertEqual(self.get("/leaderboard")[0], 404)
        self.assertEqual(self.owner.call("/api/profiles", {"board": True})[0], 200)
        self.assertEqual(self.get("/leaderboard")[0], 200)
        st, d, _ = self.owner.call("/api/profiles")
        self.assertEqual(st, 200)
        self.assertEqual((d["on"], d["board"], d["remote"], d["total"]), (True, True, False, 1))
        self.assertEqual(d["players"][0]["slug"], SLUGS["bob"])
        for bad in ({"on": "yes"}, {"board": 1}, {"time": None}):
            self.assertEqual(self.owner.call("/api/profiles", bad)[0], 400, bad)
        for bad in ({"name": "", "state": "hidden"}, {"name": "Bob", "state": "gone"}, {"name": "Bob"}):
            self.assertEqual(self.owner.call("/api/profiles/hide", bad)[0], 400, bad)
        # "Clear statistics" empties the pages (they are made from events.log)
        self.assertEqual(self.owner.call("/api/players/clear", {})[0], 200)
        self.assertEqual(self.get("/player/" + SLUGS["bob"])[0], 404)
        st, d, _ = self.owner.call("/api/profiles", {"on": False})
        self.assertEqual(d.get("note"), "Player pages are off. Nobody can open them now.")

    def test_too_many_requests(self):
        self.on()
        with mock.patch.object(D, "at_server", lambda ip: False):
            codes = [self.get("/player/nobody2345") for _ in range(41)]
        self.assertEqual([c[0] for c in codes[:40]], [404] * 40)
        st, body, h = codes[40]
        self.assertEqual((st, h.get("Retry-After"), h.get("Cache-Control")), (429, "30", "no-store"))
        self.assertIn(b"Too many requests", body)

    def test_the_visitors_language(self):
        d = tempfile.mkdtemp(prefix="es-publang-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "hu.json"), "w", encoding="utf-8") as f:
            json.dump({"language": "Magyar", "public": {"This page does not exist.": "Ez az oldal nem létezik."}}, f)
        p = mock.patch.object(D, "LANG_DIR", d)
        p.start()
        self.addCleanup(p.stop)
        Languages.fresh()
        self.addCleanup(Languages.fresh)
        self.on()
        c = harness.Client(self.base, origin=False)
        for headers, path, want in (({"Accept-Language": "hu-HU,hu;q=0.9"}, "/player/nobody2345", "Ez az oldal nem létezik."),
                                    ({"Accept-Language": "fr"}, "/player/nobody2345", "This page does not exist."),
                                    ({"Accept-Language": "hu"}, "/player/nobody2345?lang=en", "This page does not exist.")):
            st, body, h = c.call(path, headers=headers)
            self.assertEqual((st, h.get("Vary")), (404, "Accept-Language"))
            self.assertIn(want.encode(), body)

    def test_roles(self):
        mod = self.user("pagemod", "moderator")
        self.assertEqual(mod.call("/api/profiles")[0], 200)
        self.assertEqual(mod.call("/api/profiles/hide", {"name": "Bob", "state": "hidden"})[0], 200)
        self.assertEqual(mod.call("/api/profiles", {"on": True})[0], 403)
        viewer = self.user("pageview", "viewer")
        self.assertEqual(viewer.call("/api/profiles")[0], 403)
        self.assertEqual(viewer.call("/api/profiles/hide", {"name": "Bob", "state": "shown"})[0], 403)
        admin = self.user("pageadmin", "admin")
        self.assertEqual(admin.call("/api/profiles", {"on": True})[0], 403)


if __name__ == "__main__":
    unittest.main()
