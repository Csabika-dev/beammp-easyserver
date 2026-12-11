"""Daily and weekly challenges on the dashboard's side (1.20): challenges.txt (the settings), reading the plugin's
challenges.tsv, the completions in events.log, the profile, and the three routes. The plugin's side is in
plugin_test.lua and test_sec_plugin.py; the hand-over between the two is checked here with the real plugin when
Lua is installed. Only the HTTP class needs Linux."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest

import harness
from harness import D
import test_sec_plugin as SP

FILES = ("challenges.txt", "challenges.tsv", "challenges.tsv.tmp", "challenges.damaged.tsv", "events.log", "games.txt",
         "money.txt")
IDS = [r[0] for r in D.CHAL_CAT]


def chal_text(rows, day="2026-12-01", week="2026-11-30", dpicks="d_km:20:30,d_win:1:40", wpicks="w_wins:2:150,w_tracks:3:120",
              end=True):
    out = ["#v\t1", "#day\t%s\t%s" % (day, dpicks), "#week\t%s\t%s" % (week, wpicks)]
    out += ["\t".join(str(x) for x in r) for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()                     # the dashboard (D.APP) is up
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        for name in FILES:                  # put back whatever was there
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
            self.addCleanup(self._restore, path, old)
            if os.path.exists(path):
                os.remove(path)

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
            return ""
        with open(self.stats(name), encoding="utf-8", newline="") as f:
            return f.read()

    def write(self, name, text):
        with open(self.stats(name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def events(self, *evs):
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in evs))


class Config(Base):
    def test_defaults_without_a_file(self):
        c = D.read_chal_cfg()
        self.assertEqual((c["on"], c["daily"], c["weekly"], c["count"]), (False, 2, 2, "all"))
        self.assertEqual(list(c["items"]), IDS)
        self.assertEqual(c["items"]["w_tracks"], {"on": True, "target": 3, "reward": 120})

    def test_round_trip(self):
        c = D.read_chal_cfg()
        c.update(on=True, daily=3, weekly=1, count="admins")
        c["items"]["d_km"] = {"on": False, "target": 500, "reward": 0}
        c["items"]["w_tracks"] = {"on": True, "target": 20, "reward": 1000}
        D.write_chal_cfg(c)
        text = self.read("challenges.txt")
        self.assertTrue(text.startswith("# Managed by the dashboard (Games -> Daily and weekly challenges)\non=on\ndaily=3\n"
                                        "weekly=1\ncount=admins\nitem=d_km\toff\t500\t0\nitem=d_races\ton\t2\t30\n"), text)
        self.assertEqual(text.count("item="), len(IDS))
        self.assertEqual(D.read_chal_cfg(), c)

    def test_write_clamps_what_it_is_given(self):
        D.write_chal_cfg({"on": "yes", "daily": 9, "weekly": True, "count": "x", "items": {"d_km": {"target": 501, "reward": -1},
                                                                                         "w_km": "x", "nope": {}}})
        c = D.read_chal_cfg()
        self.assertEqual((c["on"], c["daily"], c["weekly"], c["count"]), (False, 2, 2, "all"))
        self.assertEqual(c["items"]["d_km"], {"on": True, "target": 20, "reward": 30})

    def test_hostile_file(self):
        lines = ["on = ON ", "daily=1e999", "weekly=nan", "count=ADMINS",
                 "item=d_km\toff\t1e999\t-5", "item=d_km\ton\t1\t1",              # the first line of an id counts
                 "item=d_races\ton\tnan\tinf", "item=d_win\tON\t0x10\t-0", "item=w_tracks\t\t1\t1000.9",
                 "item=w_km\toff\t12.7\t", "item=nope\ton\t1\t1", "item=d_party", "garbage", "=", "item=d_cnr\ton\t3"]
        self.write("challenges.txt", "\r\n".join(lines) + "\r\n")
        c = D.read_chal_cfg()
        self.assertEqual((c["on"], c["daily"], c["weekly"], c["count"]), (True, 3, 2, "admins"))
        it = c["items"]
        self.assertEqual(it["d_km"], {"on": False, "target": 500, "reward": 0})
        self.assertEqual(it["d_races"], {"on": True, "target": 2, "reward": 30})       # not numbers: the defaults
        self.assertEqual(it["d_win"], {"on": True, "target": 1, "reward": 0})
        self.assertEqual(it["w_tracks"], {"on": True, "target": 2, "reward": 1000})    # the lowest; rounded down
        self.assertEqual(it["w_km"], {"on": False, "target": 12, "reward": 150})
        self.assertEqual(it["d_party"], {"on": True, "target": 2, "reward": 25})
        self.assertEqual(it["d_cnr"], {"on": True, "target": 3, "reward": 25})
        for v in it.values():
            self.assertIsInstance(v["target"], int)
            self.assertIsInstance(v["reward"], int)

    def test_only_what_the_plugin_reads(self):
        # 16384 bytes and no more: the line cut in half there is dropped, as in the plugin
        head = "on=on\n" + "#" * (D.CHAL_CFG_MAX - 6 - 12) + "\n"
        self.write("challenges.txt", head + "daily=3\nweekly=3\n")       # "weekly=3" crosses byte 16384
        c = D.read_chal_cfg()
        self.assertTrue(c["on"])
        self.assertEqual((c["daily"], c["weekly"]), (3, 2))
        self.write("challenges.txt", "on=on\n" + "x\n" * 20000 + "daily=1\n")
        self.assertEqual(D.read_chal_cfg()["daily"], 2)


class Files(Base):
    def test_a_complete_file(self):
        self.write("challenges.tsv", chal_text([
            ("Bob", "d", "d_km", 7420, 0, ""), ("Bob", "d", "d_win", 1, 1764590000, ""),
            ("Bob", "w", "w_tracks", 99, 0, "3fa2c1d0,91B0E7AA,3fa2c1d0,xyz,1234567"), ("Bob", "t", "all", 12, 1764590000, ""),
            ("Ann", "w", "w_wins", "1e999", "nan", "")]))
        st, damaged = D.read_chal()
        self.assertFalse(damaged)
        self.assertEqual((st["day"], st["week"], st["missing"]), ("2026-12-01", "2026-11-30", False))
        self.assertEqual(st["picks"]["d"], [{"id": "d_km", "target": 20, "reward": 30}, {"id": "d_win", "target": 1, "reward": 40}])
        self.assertEqual([p["id"] for p in st["picks"]["w"]], ["w_wins", "w_tracks"])
        rows = {(r["name"], r["period"], r["id"]): (r["progress"], r["done"]) for r in st["rows"]}
        self.assertEqual(rows, {("Bob", "d", "d_km"): (7420, 0), ("Bob", "d", "d_win"): (1, 1764590000),
                                ("Bob", "w", "w_tracks"): (2, 0),            # two good different hashes
                                ("Ann", "w", "w_wins"): (2 ** 31, 0)})
        self.assertEqual(st["totals"], {"bob": {"name": "Bob", "n": 12, "last": 1764590000}})

    def test_bad_rows_are_skipped(self):
        self.write("challenges.tsv", chal_text([
            (" Bob", "d", "d_km", 5, 0, ""),          # comes back trimmed: would take Bob's row
            ("#bob", "d", "d_km", 5, 0, ""),          # a header line
            ("Bob\x01", "d", "d_km", 5, 0, ""), ("x" * 61, "d", "d_km", 5, 0, ""),
            ("Bob", "x", "d_km", 5, 0, ""),           # no such period
            ("Bob", "d", "d_races", 5, 0, ""),        # not picked today
            ("Bob", "w", "d_km", 5, 0, ""),           # a daily one in the week
            ("Bob", "d", "d_km", 6, 0, ""), ("BOB", "d", "d_km", 7, 0, ""),     # the first one counts
            ("Bob", "t", "d_km", 3, 0, ""), ("bob", "t", "all", 4, 0, ""), ("Bob", "t", "all", 5, 0, ""),
            ("Ann", "d", "d_win", "0x10", "abc", ""), ("Cid",)]))
        st, damaged = D.read_chal()
        self.assertFalse(damaged)
        self.assertEqual([(r["name"], r["id"], r["progress"]) for r in st["rows"]], [("Bob", "d_km", 6), ("Ann", "d_win", 0)])
        self.assertEqual(st["totals"], {"bob": {"name": "Bob", "n": 4, "last": 0}})

    def test_damaged_or_missing(self):
        self.assertEqual(D.read_chal(), ({"day": "", "week": "", "picks": {"d": [], "w": []}, "rows": [], "totals": {}, "missing": True}, False))
        good = chal_text([("Bob", "t", "all", 3, 1, "")])
        self.write("challenges.tsv.tmp", good)                     # the moment the plugin swaps the new file in
        st, damaged = D.read_chal()
        self.assertEqual((damaged, st["totals"]["bob"]["n"], st["missing"]), (False, 3, False))
        os.remove(self.stats("challenges.tsv.tmp"))
        for bad in (chal_text([("Bob", "t", "all", 3, 1, "")], end=False),
                    good.replace("#end", "#ending"),
                    chal_text([], day="1st December"),
                    chal_text([], dpicks="w_km:1:1"),               # a weekly one in the day
                    chal_text([], dpicks="d_km:1:1,d_km:2:2"),      # twice
                    chal_text([], wpicks="w_km:1:1,w_wins:1:1,w_races:1:1,w_busts:1:1"),     # four
                    chal_text([], dpicks="d_km:x:1"), chal_text([], dpicks="d_km:1"), chal_text([], dpicks="nope:1:1"),
                    chal_text([], dpicks="d_km:1:1,"),
                    "#day\td\n#end\n",                              # a player called #day is a header line
                    chal_text([("Bob", "t", "all", 1, 1, "x" * (D.CHAL_FILE_MAX + 1))])):
            self.write("challenges.tsv", bad)
            st, damaged = D.read_chal()
            self.assertTrue(damaged, bad[:80])
            self.assertEqual((st["rows"], st["totals"], st["picks"]), ([], {}, {"d": [], "w": []}))
        # nothing picked (every game off) and an empty week key are fine
        self.write("challenges.tsv", "#v\t1\n#day\t2026-12-01\t\n#week\t\n#end\n")
        st, damaged = D.read_chal()
        self.assertEqual((damaged, st["day"], st["week"], st["picks"]), (False, "2026-12-01", "", {"d": [], "w": []}))
        # out-of-range numbers in a pick are clamped, as in the plugin
        self.write("challenges.tsv", chal_text([], dpicks="d_km:9999:-4", wpicks="w_tracks:1:1e999"))
        st, _ = D.read_chal()
        self.assertEqual((st["picks"]["d"][0]["target"], st["picks"]["d"][0]["reward"]), (500, 0))
        self.assertEqual((st["picks"]["w"][0]["target"], st["picks"]["w"][0]["reward"]), (2, 1000))

    def test_read_exactly_as_the_plugin(self):
        # (review) only Lua's own spaces may stand around a number: a no-break space made a pick the plugin calls
        # damaged look fine here, so "Start again" refused and challenges stayed paused
        self.assertIsNone(D._chal_int("20 ", 1, 500))
        self.assertEqual(D._chal_int(" \v20\t", 1, 500), 20)
        self.write("challenges.tsv", chal_text([], dpicks="d_km:20 :30"))
        self.assertTrue(D.read_chal()[1])
        self.write("challenges.txt", "daily=3 \nweekly=1\n")
        self.assertEqual((D.read_chal_cfg()["daily"], D.read_chal_cfg()["weekly"]), (2, 1))
        # the plugin names a player by the first row it keeps, not by a row it skipped
        self.write("challenges.tsv", chal_text([("BOB", "d", "d_races", 1, 0, ""), ("bob", "t", "all", 1, 0, "")]))
        self.assertEqual(D.read_chal()[0]["totals"]["bob"]["name"], "bob")
        # on Windows the plugin reads in text mode: CR LF is one byte, and Ctrl-Z ends the file
        text = chal_text([("Bob", "t", "all", 1, 0, "")])
        self.write("challenges.tsv", text.replace("Bob\tt", "Bob\x1a\tt"))
        self.assertEqual(D.read_chal()[1], D.IS_WIN)
        big = text.replace("#end\n", "#" + "x" * (D.CHAL_FILE_MAX - len(text) - 2) + "\n#end\n")
        self.assertEqual(len(big.encode()), D.CHAL_FILE_MAX)
        self.write("challenges.tsv", big.replace("\n", "\r\n"))
        self.assertEqual(D.read_chal()[1], not D.IS_WIN)

    def test_player_limits(self):
        rows = [("P%d" % i, "d", "d_km", 1, 0, "") for i in range(D.CHAL_PLAYERS_MAX + 5)]
        rows += [("P0", "d", "d_win", 1, 0, "")]                   # a player already in still counts
        rows += [("T%d" % i, "t", "all", 1, 0, "") for i in range(D.CHAL_TOTALS_MAX + 5)]
        self.write("challenges.tsv", chal_text(rows))
        st, damaged = D.read_chal()
        self.assertFalse(damaged)
        self.assertEqual(len({r["name"] for r in st["rows"]}), D.CHAL_PLAYERS_MAX)
        self.assertIn(("P0", "d_win"), [(r["name"], r["id"]) for r in st["rows"]])
        self.assertEqual(len(st["totals"]), D.CHAL_TOTALS_MAX)

    def test_set_aside(self):
        self.assertFalse(D.chal_set_aside())                        # no file: nothing to do
        good = chal_text([("Bob", "t", "all", 3, 1, "")])
        self.write("challenges.tsv", good)
        self.assertFalse(D.chal_set_aside())
        self.assertEqual(self.read("challenges.tsv"), good)
        self.write("challenges.damaged.tsv", "an older one")
        self.write("challenges.tsv", good.replace("#end\n", ""))
        self.write("challenges.tsv.tmp", "half")
        self.assertTrue(D.chal_set_aside())
        self.assertFalse(os.path.exists(self.stats("challenges.tsv")) or os.path.exists(self.stats("challenges.tsv.tmp")))
        self.assertEqual(self.read("challenges.damaged.tsv"), good.replace("#end\n", ""))
        self.assertFalse(D.read_chal()[1])


class Profile(Base):
    def test_keys_of_today_and_this_week(self):
        t = time.mktime((2026, 12, 1, 0, 0, 1, 0, 0, -1))           # a Tuesday, just after midnight
        self.assertEqual(D.chal_keys(t), ("2026-12-01", "2026-11-30"))
        for (y, m, d), want in (((2026, 12, 6), "2026-11-30"), ((2026, 12, 7), "2026-12-07"), ((2027, 1, 1), "2026-12-28")):
            self.assertEqual(D.chal_keys(time.mktime((y, m, d, 23, 59, 0, 0, 0, -1)))[1], want)

    def test_profile_and_history(self):
        day, week = D.chal_keys()
        self.write("challenges.tsv", chal_text([("Bob", "d", "d_km", 7420, 0, ""), ("Bob", "w", "w_wins", 2, 5, ""),
                                                ("Bob", "t", "all", 12, 5, ""), ("Ann", "t", "all", 1, 5, "")], day=day, week=week))
        p = D.chal_profile("bob")
        self.assertEqual(p, {"total": 12, "day": [{"id": "d_km", "kind": "km", "target": 20, "progress": 7420, "done": 0},
                                                  {"id": "d_win", "kind": "wins", "target": 1, "progress": 0, "done": 0}],
                             "week": [{"id": "w_wins", "kind": "wins", "target": 2, "progress": 2, "done": 5},
                                      {"id": "w_tracks", "kind": "tracks", "target": 3, "progress": 0, "done": 0}]})
        self.assertEqual(D.chal_profile("ann")["total"], 1)
        self.assertIsNone(D.chal_profile("nobody"))
        # the server was stopped since: those picks are an earlier day's and week's, the total stays
        self.write("challenges.tsv", chal_text([("Bob", "d", "d_km", 7420, 0, ""), ("Bob", "t", "all", 12, 5, ""),
                                                ("Cid", "d", "d_km", 1, 0, "")], day="2001-01-01", week="2001-01-01"))
        self.assertEqual(D.chal_profile("bob"), {"total": 12, "day": [], "week": []})
        self.assertIsNone(D.chal_profile("cid"))
        self.write("challenges.tsv", "Bob\tt\tall\t12\t5\t\n")      # damaged
        self.assertIsNone(D.chal_profile("bob"))
        t = D.now()
        self.events({"t": t - 60, "ev": "join", "id": 1, "name": "Bob"},
                    {"t": t - 50, "ev": "chal", "name": "Bob", "id": "d_win", "period": "d", "goal": 1, "reward": 40},
                    {"t": t - 40, "ev": "chal", "name": "Bob", "id": "w_tracks", "period": "w", "goal": 3, "reward": 0},
                    {"t": t - 30, "ev": "chal", "name": "Bob", "id": "d_lap", "period": "d", "goal": 1, "reward": 5},
                    {"t": t - 20, "ev": "chal", "name": "Ann", "id": "d_win", "period": "d", "goal": 1, "reward": 40})
        p = D.player_profile("Bob")
        self.assertIsNone(p["challenges"])
        hist = [h for h in p["history"] if h["ev"] == "chal"]
        self.assertEqual([(h["id"], h["kind"], h["period"], h["goal"], h["reward"]) for h in hist],
                         [("w_tracks", "tracks", "w", 3, 0), ("d_win", "wins", "d", 1, 40)])

    def test_recent(self):
        t = D.now()
        self.events({"t": t - 8 * 86400, "ev": "chal", "name": "Old", "id": "d_km", "period": "d", "goal": 20, "reward": 30},
                    {"t": t - 50, "ev": "chal", "name": "Bob", "id": "d_win", "period": "w", "goal": 1, "reward": 40},
                    {"t": t - 45, "ev": "chal", "name": "Bob", "id": "nope", "goal": 1, "reward": 40},
                    {"t": t - 44, "ev": "chal", "name": "#x", "id": "d_win", "goal": 1, "reward": 40},
                    {"t": t - 44, "ev": "chal", "name": " Bob", "id": "d_win", "goal": 1, "reward": 40},   # not Bob
                    {"t": t - 44, "ev": "chal", "name": "Bob", "id": "d_win", "goal": 1, "reward": 40},
                    {"t": t - 43, "ev": "chal", "name": ["Bob"], "id": "d_win", "goal": 1, "reward": 40},
                    {"t": t - 42, "ev": "chal", "name": "Bob", "id": ["d_win"], "goal": 1, "reward": 40},
                    {"t": t - 41, "ev": "chal", "name": "Bob", "id": "d_win", "goal": "lots", "reward": 40},
                    {"t": t - 40, "ev": "chal", "name": "Ann", "id": "w_km", "period": "w", "goal": 9999, "reward": 1e9},
                    {"t": t - 30, "ev": "chalpick", "period": "d", "key": "2026-12-01", "ids": ["d_km"]})
        self.assertEqual(D.chal_recent(), [
            {"t": t - 40, "name": "Ann", "id": "w_km", "kind": "km", "period": "w", "goal": 5000, "reward": 1000},
            {"t": t - 50, "name": "Bob", "id": "d_win", "kind": "wins", "period": "d", "goal": 1, "reward": 40}])
        self.assertEqual(len(D.chal_recent(days=9)), 3)


class Logic(Base):
    def test_week_max(self):
        cfg = D.read_chal_cfg()
        every = {k: True for k in ("race", "cnr", "tag", "derby", "koth", "hide")}
        self.assertEqual(D.chal_week_max(cfg, every), (150 + 150) + 7 * (40 + 30))
        self.assertEqual(D.chal_week_max(cfg, dict(every, race=False)), (150 + 120) + 7 * (30 + 25))
        self.assertEqual(D.chal_week_max(cfg, {"race": False, "cnr": False, "tag": False, "derby": False, "koth": False, "hide": False}),
                         150 + 7 * 30)                              # only the distance ones are left
        for it in cfg["items"].values():
            it["reward"] = 1000
        cfg.update(daily=3, weekly=3)
        self.assertEqual(D.chal_week_max(cfg, every), 24000)       # the most, as the plan says
        cfg["items"]["d_km"]["on"] = False
        self.assertEqual(len(D.chal_eligible(cfg, every)), 11)

    def test_catalogue_matches_the_plugin(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        i = src.index("G.chal = {")
        block = src[i:src.index("TITLE = {", i)]
        rows = re.findall(r'\{ "(\w+)", "([dw])", "(\w+)", "(\w*)", (\d+), (\d+), (\d+), (\d+) \}', block)
        self.assertEqual([(a, b, c, d) + tuple(int(x) for x in rest) for a, b, c, d, *rest in rows], list(D.CHAL_CAT))
        m = re.search(r"MAX = \{ bytes = 2 \* 1024 \* 1024, players = (\d+), totals = (\d+), tracks = (\d+), cfg = (\d+), n = (\d+) \}", src)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(int(x) for x in m.groups()), (D.CHAL_PLAYERS_MAX, D.CHAL_TOTALS_MAX, D.CHAL_TRACKS_MAX,
                                                             D.CHAL_CFG_MAX, D.CHAL_N_MAX))
        self.assertEqual(D.CHAL_FILE_MAX, 2 * 1024 * 1024)

    def test_routes(self):
        self.assertEqual(D.required_role("GET", "/api/challenges"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/challenges"))
        for path in ("/api/challenges", "/api/challenges/reset"):
            self.assertEqual(D._PG_EXACT[path], "config")
            self.assertIn(path, D.ACTION_LABELS)
            self.assertEqual((D.required_role("POST", path), D.perm_group("POST", path)), ("admin", "config"))
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", path), None)), path)
        self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("GET", "/api/challenges"), None)))
        self.assertIsNone(getattr(D.Handler, "get_challenges_reset", None), "the reset is a POST only")
        self.assertEqual(D.describe_action("/api/challenges", {"on": True, "items": {}}), "Changed daily and weekly challenges")
        self.assertEqual(D.describe_action("/api/challenges/reset", {}), "Started daily and weekly challenges again from zero")
        for k in ("items", "daily", "weekly", "count", "target", "reward"):
            self.assertNotIn(k, D.SAFE_FIELDS)


class WithThePlugin(unittest.TestCase):
    """The dashboard writes challenges.txt, the real plugin reads it and writes challenges.tsv, and the dashboard
    reads that back."""

    BODY = r'''
local G = esTestG
local C = G.chal
write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\ntag=on\nderby=on\nkoth=on\nhide=on\n")
G.cfgNow()
C.cfgAt = -1e9
eq(C.on(), true, "challenges.txt from the dashboard")
eq(C.c.daily, 3) eq(C.c.weekly, 1) eq(C.c.count, "admins")
eq(C.c.item.d_races.target, 5) eq(C.c.item.d_races.reward, 77) eq(C.c.item.d_km.on, false) eq(C.c.item.w_tracks.target, 4)
C.roll()
eq(#C.picks.d, 3, "three a day") eq(#C.picks.w, 1, "one a week") eq(C.picks.w[1].id, "w_tracks")
C.add(1, "races", 2)
C.add(2, "races", 5)
C.add(1, "tracks", 0, "0000abcd") C.add(1, "tracks", 0, "0000abcd") C.add(1, "tracks", 0, "1234abcd")
C.dirty = true
C.save(true)
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-chal-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        cfg = D.read_chal_cfg(inst)
        cfg.update(on=True, daily=3, weekly=1, count="admins")
        for cid in IDS:
            cfg["items"][cid]["on"] = cid in ("d_races", "d_win", "d_cnr", "w_tracks")
        cfg["items"]["d_races"].update(target=5, reward=77)
        cfg["items"]["w_tracks"]["target"] = 4
        D.write_chal_cfg(cfg, inst)
        script = os.path.join(d, "chal_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        st, damaged = D.read_chal(inst)
        self.assertFalse(damaged)
        self.assertEqual(sorted((p["id"], p["target"], p["reward"]) for p in st["picks"]["d"]),
                         [("d_cnr", 1, 25), ("d_races", 5, 77), ("d_win", 1, 40)])
        self.assertEqual(st["picks"]["w"], [{"id": "w_tracks", "target": 4, "reward": 120}])
        rows = {(x["name"], x["id"]): x for x in st["rows"]}
        self.assertEqual(rows[("Alice", "d_races")]["progress"], 2)
        self.assertEqual(rows[("Alice", "d_races")]["done"], 0)
        self.assertEqual(rows[("Bob", "d_races")]["progress"], 5)
        self.assertGreater(rows[("Bob", "d_races")]["done"], 0)
        self.assertEqual(rows[("Alice", "w_tracks")]["progress"], 2)
        self.assertEqual(st["totals"], {"bob": {"name": "Bob", "n": 1, "last": rows[("Bob", "d_races")]["done"]}})
        with open(os.path.join(data, "events.log"), encoding="utf-8") as f:
            evs = [json.loads(l) for l in f if '"ev":"chal"' in l]
        self.assertEqual([(e["name"], e["id"], e["period"], e["goal"], e["reward"]) for e in evs], [("Bob", "d_races", "d", 5, 0)])


def parity_cases():
    """challenges.tsv files (bytes) on which the plugin and the dashboard must agree: damaged or not, and what is kept.
    "Start again" moves the file only when the dashboard calls it damaged, so a disagreement either loses good
    progress or leaves challenges paused for good."""
    good = chal_text([("Bob", "d", "d_km", 7420, 0, ""), ("Bob", "t", "all", 3, 9, ""), ("Ann", "w", "w_tracks", 0, 0, "0000abcd")])
    big = chal_text([("P%05d" % i, "t", "all", 1, 0, "x" * 40) for i in range(D.CHAL_FILE_MAX // 60)])
    big = big.replace("#end\n", "") + "#" + "x" * (D.CHAL_FILE_MAX - len(big) - 4) + "\n#end\n"
    return [
        good.encode(),
        good.replace("\n", "\r\n").encode(),                                    # what the plugin writes on Windows
        good.replace("d_km:20:30", "d_km:20 :30").encode(),                 # a no-break space: not a space to Lua
        good.replace("d_km:20:30", "d_km:\v20 :30").encode(),                   # spaces Lua does know
        good.replace("d_km:20:30", "d_km:20\x1f:30").encode(),
        good.replace("7420", "7420 ").encode(),                            # a row's number: read as 0, not damaged
        good.replace("Bob\td\td_km", "Bob\td\td_km\x1a").encode(),              # Ctrl-Z: the end of a text file on Windows
        good.encode() + b"\x1a",
        good.replace("#end", "#end ").encode(), good.replace("#end", "#END").encode(),
        chal_text([("BOB", "d", "d_races", 1, 0, ""), ("bob", "t", "all", 1, 0, ""), ("Bob", "d", "d_km", 1, 0, "")]).encode(),
        chal_text([("Bo\x00b", "t", "all", 1, 0, ""), ("Bob ", "t", "all", 2, 0, ""), ("Cid", "t", "all", 3, 0, "")]).encode(),
        big.encode(),                                                           # 2 MB to the byte: fine
        big.replace("\n", "\r\n").encode(),                                     # over 2 MB on disk, not once read on Windows
        (big + "#").encode(),                                                   # one byte too many
    ]


class Parity(unittest.TestCase):
    """The real plugin's G.chal.load and the dashboard's read_chal on the same bytes (needs Lua; on Windows this also
    checks the C library's text mode, which the plugin reads its files in there)."""

    BODY = r'''
local C = esTestG.chal
local i = 1
while true do
  local f = io.open(DIR .. "case" .. i .. ".bin", "rb")
  if not f then break end
  local b = f:read("a") f:close()
  local g = assert(io.open(DIR .. "challenges.tsv", "wb")) g:write(b) g:close()
  C.load()
  local names = {}
  for _, r in pairs(C.paused and {} or C.rows) do
    local n = 0
    for _ in pairs(r.d) do n = n + 1 end
    for _ in pairs(r.w) do n = n + 1 end
    names[#names + 1] = r.name .. "/" .. n .. "/" .. (r.t and r.t.n or -1)
  end
  table.sort(names)
  _print("CASE " .. i .. " " .. (C.paused and "damaged" or "fine") .. " " .. table.concat(names, ","))
  i = i + 1
end
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_same(self):
        d = tempfile.mkdtemp(prefix="es-chalp-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        cases = parity_cases()
        for i, b in enumerate(cases, 1):
            with open(os.path.join(data, "case%d.bin" % i), "wb") as f:
                f.write(b)
        script = os.path.join(d, "chal_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=120)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual(len(lua), len(cases), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        for i, b in enumerate(cases, 1):
            with open(os.path.join(data, "challenges.tsv"), "wb") as f:
                f.write(b)
            st, damaged = D.read_chal(inst)
            n, names = {}, {}
            for x in st["rows"]:
                n[x["name"].lower()] = n.get(x["name"].lower(), 0) + 1
                names.setdefault(x["name"].lower(), x["name"])
            for k, t in st["totals"].items():
                names.setdefault(k, t["name"])
            mine = ",".join(sorted("%s/%d/%d" % (names[k], n.get(k, 0), st["totals"].get(k, {}).get("n", -1)) for k in names))
            self.assertEqual("%s %s" % ("damaged" if damaged else "fine", mine), lua[str(i)], "case %d: %r" % (i, b[:120]))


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

    def test_defaults_and_settings(self):
        st, d, _ = self.owner.call("/api/challenges")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["on"], d["damaged"], d["recent"], d["top"], d["credits"]), (False, False, [], [], False))
        self.assertEqual([x["id"] for x in d["catalog"]], IDS)
        self.assertEqual(d["catalog"][9], {"id": "w_tracks", "period": "w", "kind": "tracks", "needs": "race", "target": [2, 20],
                                           "reward": [0, 1000], "default_target": 3, "default_reward": 120})
        self.assertEqual(d["day"], {"key": "", "current": False, "picks": []})
        st, r, _ = self.owner.call("/api/challenges", {"on": True, "daily": 3, "count": "admins",
                                                       "items": {"d_km": {"on": False}, "w_tracks": {"target": "7", "reward": 0}}})
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds. "
                                                    "New targets and rewards apply from the next day or week."))
        text = self.read("challenges.txt")
        for line in ("on=on", "daily=3", "weekly=2", "count=admins", "item=d_km\toff\t20\t30", "item=w_tracks\ton\t7\t0"):
            self.assertIn(line + "\n", text)
        self.assertEqual(self.owner.call("/api/challenges", {"weekly": 1})[0], 200)  # the rest stays
        c = D.read_chal_cfg()
        self.assertEqual((c["on"], c["daily"], c["weekly"], c["items"]["w_tracks"]["target"]), (True, 3, 1, 7))
        before = self.read("challenges.txt")
        for bad, err in (({"daily": True}, "Pick a value in the allowed range"), ({"daily": 4}, "Pick a value in the allowed range"),
                         ({"weekly": 0}, "Pick a value in the allowed range"), ({"weekly": 1.5}, "Pick a value in the allowed range"),
                         ({"on": "yes"}, "Pick a value from the list"), ({"count": "everyone"}, "Pick a value from the list"),
                         ({"items": []}, "Bad request"), ({"items": {"d_km": 5}}, "Bad request"),
                         ({"items": {"x%d" % i: {} for i in range(51)}}, "Bad request"),
                         ({"items": {"d_lap": {"on": True}}}, "Unknown challenge"),
                         ({"items": {"d_km": {"target": 501}}}, "Pick a value in the allowed range"),
                         ({"items": {"w_tracks": {"target": 1}}}, "Pick a value in the allowed range"),
                         ({"items": {"d_km": {"reward": 1001}}}, "Pick a value in the allowed range"),
                         ({"items": {"d_km": {"reward": True}}}, "Pick a value in the allowed range"),
                         ({"items": {"d_km": {"on": 1}}}, "Pick a value from the list"),
                         ({"on": False, "items": {"d_km": {"target": "1e3"}}}, "Pick a value in the allowed range")):
            st, r, _ = self.owner.call("/api/challenges", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("challenges.txt"), before)

    def test_the_card(self):
        day, week = D.chal_keys()
        self.write("challenges.tsv", chal_text([("Bob", "d", "d_win", 1, 200, ""), ("ann", "d", "d_win", 1, 100, ""),
                                                ("Cid", "d", "d_win", 0, 0, ""), ("Cid", "d", "d_km", 50, 0, ""),
                                                ("Bob", "t", "all", 3, 200, ""), ("ann", "t", "all", 3, 100, ""),
                                                ("Zed", "t", "all", 0, 0, "")], day=day, week=week))
        t = D.now()
        self.events({"t": t - 5, "ev": "chal", "name": "Bob", "id": "d_win", "period": "d", "goal": 1, "reward": 40})
        D.write_money_cfg(dict(D.read_money_cfg(), on=True))
        d = self.owner.call("/api/challenges")[1]
        self.assertTrue(d["credits"])
        self.assertEqual((d["day"]["key"], d["day"]["current"], d["week"]["current"]), (day, True, True))
        win = next(p for p in d["day"]["picks"] if p["id"] == "d_win")
        self.assertEqual(win, {"id": "d_win", "kind": "wins", "target": 1, "reward": 40, "done": ["ann", "Bob"], "n_done": 2, "n_going": 0})
        km = next(p for p in d["day"]["picks"] if p["id"] == "d_km")
        self.assertEqual((km["n_done"], km["n_going"]), (0, 1))
        self.assertEqual(d["top"], [{"name": "ann", "n": 3}, {"name": "Bob", "n": 3}])
        self.assertEqual([(x["name"], x["kind"]) for x in d["recent"]], [("Bob", "wins")])
        self.assertEqual(d["week_max"], D.chal_week_max(D.read_chal_cfg()))

    def test_roles_and_csrf(self):
        mod, view = self.user("chalmod", "moderator"), self.user("chalview", "viewer")
        st, d, _ = view.call("/api/challenges")
        self.assertEqual(st, 200, d)
        self.write("challenges.tsv", "Bob\tt\tall\t1\t1\t\n")      # damaged
        for who in (mod, view):
            self.assertEqual(who.call("/api/challenges", {"on": True})[0], 403)
            self.assertEqual(who.call("/api/challenges/reset", {})[0], 403)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        self.assertEqual(nocsrf.call("/api/challenges", {"on": True})[0], 403)
        self.assertEqual(nocsrf.call("/api/challenges/reset", {})[0], 403)
        self.assertEqual(self.read("challenges.txt"), "")
        self.assertTrue(os.path.exists(self.stats("challenges.tsv")))

    def test_start_again(self):
        good = chal_text([("Bob", "t", "all", 3, 1, "")])
        self.write("challenges.tsv", good)
        st, r, _ = self.owner.call("/api/challenges/reset", {})
        self.assertEqual((st, r.get("error")), (409, "The challenges file is fine - nothing to do."))
        self.assertEqual(self.read("challenges.tsv"), good)
        self.write("challenges.tsv", good.replace("#end\n", ""))
        self.assertTrue(self.owner.call("/api/challenges")[1]["damaged"])
        st, r, _ = self.owner.call("/api/challenges/reset", {})
        self.assertEqual((st, r.get("note")), (200, "Moved the damaged file aside - challenges start again from zero."))
        self.assertFalse(os.path.exists(self.stats("challenges.tsv")))
        self.assertEqual(self.read("challenges.damaged.tsv"), good.replace("#end\n", ""))
        self.assertFalse(self.owner.call("/api/challenges")[1]["damaged"])


class Page(unittest.TestCase):
    """The Games card "Daily and weekly challenges" and the profile's challenge lines (dashboard/ui/src, built into
    webui.html): the card sends what post_challenges reads, names every challenge the way the game does, shows what
    get_challenges and chal_profile send, and its texts can be translated. No HTTP, so this runs on Windows too."""
    UI = os.path.join(harness.ROOT, "dashboard", "ui")
    MAIN = os.path.join(harness.ROOT, "dashboard", "EasyServerStats", "main.lua")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def card(self):
        games = self.src("games.jsx")
        return games[games.index("/* ================================================================== daily and weekly challenges */"):
                     games.index("/* ================================================================== public player pages */")]

    def ui_titles(self):
        """chalTitle in extras.jsx as {kind: (title for 1, title for more)}, with "{}" for the number."""
        extras = self.src("extras.jsx")
        body = extras[extras.index("export const chalTitle = (kind, n) => {"):]
        body = body[:body.index("\n};")]
        out = {}
        for kind, ret in re.findall(r'case "(\w+)": return (.+?);\n', body):
            ret = ret.replace("${n}", "{}")
            m = re.fullmatch(r'n === 1 \? "([^"`]+)" : `([^`]+)`', ret)
            if m:
                out[kind] = (m.group(1), m.group(2))
            else:
                m = re.fullmatch(r"`([^`]+)`", ret)
                self.assertTrue(m, ret)
                out[kind] = (m.group(1), m.group(1))
        return out

    def test_titles_match_the_game(self):
        # every kind of the catalogue has a title, and it is the same English as the game's chat (G.chal.TITLE),
        # so a player reads the same challenge on the dashboard as in /challenges
        with open(self.MAIN, encoding="utf-8") as f:
            lua = f.read()
        block = lua[lua.index("  TITLE = {"):]
        block = block[:block.index("\n  },")]
        game = {k: (a.replace("%d", "{}"), b.replace("%d", "{}"))
                for k, a, b in re.findall(r'(\w+) = \{ "([^"]+)", "([^"]+)" \}', block)}
        ui = self.ui_titles()
        self.assertEqual(sorted(ui), sorted({r[2] for r in D.CHAL_CAT}), "a title for every kind, and only those")
        for kind, (one, more) in ui.items():
            g1, gm = game[kind]
            self.assertEqual(more, gm, kind)
            self.assertEqual(one, g1, kind)

    def test_the_settings_send_what_the_server_reads(self):
        card = self.card()
        self.assertIn('useLoad("/api/challenges")', card)
        self.assertIn('{ on: chk("ch_on"), count: chk("ch_admins") ? "admins" : "all", items: {} }', card)
        self.assertIn('for (const [k, label] of [["daily", "Challenges per day"], ["weekly", "Challenges per week"]])', card)
        self.assertIn("whole(el.value, 1, 3)", card)
        self.assertIn('["target", c.target, "Target"], ["reward", c.reward, "Reward (credits)"]', card)   # the ranges get_challenges sends
        self.assertIn("body.items[c.id] = { on: it.on, target: Number(it.target), reward: Number(it.reward) };", card)
        self.assertIn('L.api("/api/challenges", { json: body })', card)
        for t in ('id="ch_on"', 'id="ch_admins"', 'id="ch_daily"', 'id="ch_weekly"', 'id={"ch_item_" + c.id}',
                  'id={"ch_target_" + c.id}', 'id={"ch_reward_" + c.id}'):
            self.assertIn(t, card)
        # the ids the save builds are the ones its error path looks up
        self.assertIn("document.getElementById(`ch_${k}_${c.id}`)", card)
        # "Start again" asks first and posts to its own route
        self.assertIn('if (!(await askDanger("Start challenges again from zero?", "Everyone\'s progress and totals on this server are lost.", "Start again"))) return;', card)
        self.assertIn('L.api("/api/challenges/reset", { json: {} })', card)
        self.assertNotIn("dangerouslySetInnerHTML", card)

    def test_who_sees_what(self):
        card = self.card()
        # a viewer: nothing while challenges are off and nobody completed one lately (the Money card's rule)
        self.assertIn("if (!canEdit && !mod && !d.on && !d.recent.length) return null;", card)
        # the damaged warning for those who may see players, its button and the settings only for admins
        self.assertIn("{mod && d.damaged && <Warn>", card)
        self.assertIn('{canEdit && <>{" "}<button className="btn sm danger" onClick={startAgain}>', card)
        self.assertIn("{canEdit && <ChalSettings key={cfgKey} d={d} again={again} />}", card)
        self.assertEqual(card.count("<ChalSettings "), 1)
        # the weekly maximum and the "outside the limits" line only while credits are on
        self.assertIn("{d.credits && <p", card)
        self.assertIn("d.week_max.toLocaleString()", card)
        # placement: after Money, redrawn with the page (1.26: Seasons sits next to Badges, before the credits group)
        games = self.src("games.jsx")
        page = games[games.index("export function Games("):]
        self.assertLess(page.index("<Money "), page.index("<Challenges "))
        self.assertLess(page.index("<Seasons "), page.index("<Challenges "))
        self.assertIn('<Challenges key={"c" + reload} canEdit={canEdit} />', page)
        self.assertIn('["/challenges", "today\'s and this week\'s challenges"]', games)
        self.assertIn('["games", "Daily and weekly challenges", ', self.src("search-places.js"))

    def test_the_card_uses_what_the_server_sends(self):
        card = self.card()
        # get_challenges: a pick is {id, kind, target, reward, done (names), n_done, n_going}; a period has current
        for t in ("pk.kind", "pk.target", "pk.reward", "pk.done.slice(0, CHAL_SHOWN)", "pk.n_done", "d.day.current",
                  "d.week.current", "d.day.picks", "d.week.picks", "r.kind, r.goal", "L.ago(r.t)", "rows={d.top}",
                  "d.catalog", "d.cfg.items[c.id]", "c.default_target", "c.default_reward", "d.damaged", "d.plugin", "d.credits"):
            self.assertIn(t, card, t)
        # "+{n} more" counts from n_done: done holds at most 100 names
        self.assertIn("pk.n_done > CHAL_SHOWN && ", card)
        self.assertIn("`+${pk.n_done - CHAL_SHOWN} more`", card)
        # the names are in .mono, which the page's translator skips (NO_TR in legacy.js); "+{n} more" must be outside
        with open(os.path.join(self.UI, "src", "legacy.js"), encoding="utf-8") as f:
            self.assertIn(".mono", re.search(r'const NO_TR = "([^"]*)"', f.read()).group(1))
        mono = card.index('<span className="mono">{pk.done.slice(0, CHAL_SHOWN)')
        shut = card.index(")}</span>", mono)
        self.assertGreater(card.index("more`", mono), shut, "+{n} more sits inside the .mono names")
        self.assertNotIn('"small mono"', card)

    def test_profile(self):
        extras = self.src("extras.jsx")
        self.assertIn("|| p.champ || p.challenges) && <><h3 className=\"ph\">Games</h3>", extras)
        self.assertIn("`Challenges: ${p.challenges.total} completed`", extras)
        for t in ("[...c.day, ...c.week]", "x.progress > 0 || x.done", "c.day.length", "c.week.length"):
            self.assertIn(t, extras)
        self.assertIn('case "chal": return chalHist(h);', extras)
        # the history fields player_profile fills in for a "chal" event
        for t in ("chalTitle(h.kind, h.goal)", "h.reward > 0", 'h.period === "w"'):
            self.assertIn(t, extras)
        self.assertIn("chal", D.PROFILE_EVENTS)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_the_profile_line_leaves_out_a_period_with_no_challenges(self):
        """(final pass) Nothing picked for today (the games they need are off, or the server was off since midnight)
        and progress this week gave "Today: 0 of 0 done · This week: 1 of 2 done"."""
        fn = re.search(r"const chalNow = c => \{.*?\n\};", self.src("extras.jsx"), re.S).group(0)
        cases = [{"day": [], "week": [{"progress": 3, "done": True}, {"progress": 0, "done": False}]},
                 {"day": [{"progress": 1, "done": False}], "week": []},
                 {"day": [{"progress": 5, "done": True}], "week": [{"progress": 0, "done": False}, {"progress": 0, "done": False}]},
                 {"day": [], "week": []}, {"day": [{"progress": 0, "done": False}], "week": []}]
        js = fn + "console.log(JSON.stringify(%s.map(chalNow)))" % json.dumps(cases)
        r = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["This week: 1 of 2 done", "Today: 0 of 1 done",
                                                "Today: 1 of 1 done \u00b7 This week: 0 of 2 done", None, None])

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        titles = [t for pair in self.ui_titles().values() for t in pair]
        for k in titles + [
                "Daily and weekly challenges",
                "Players get a few challenges each day and each week, like driving a distance or winning races. They are paid in credits when credits are on. Off: nothing is counted or saved.",
                "Players do challenges", "Guests never take part.", "Challenges per day", "Challenges per week",
                "Only games started by an admin count", "Distance and deliveries always count.", "Target", "Reward (credits)", "Daily", "Weekly",
                "Credits are off, so challenges pay nothing. They still count, and give badges.",
                "New targets and rewards apply from the next day or week.",
                "At most {} credits a week per player from challenges.", "Challenge rewards don't count toward the daily limits.",
                "Distance comes from the players' own games, so a modified game can fake it.", "Today", "This week",
                "No challenges today - the games they need are turned off.",
                "No challenges this week - the games they need are turned off.", "1 player finished", "{} players finished",
                "Nobody has finished it yet.", "+{} more", "Last 7 days", "Nobody has completed a challenge in the last 7 days.",
                "Most challenges completed", "Nobody has completed a challenge yet.",
                "The challenges file on this server is damaged, so challenges are paused.", "Start again",
                "Start challenges again from zero?", "Everyone's progress and totals on this server are lost.",
                "Challenges: {} completed", "Today: {} of {} done · This week: {} of {} done",
                "Today: {} of {} done", "This week: {} of {} done",
                "Completed a daily challenge: {}", "Completed a weekly challenge: {}",
                "Completed a daily challenge: {} (+{} credits)", "Completed a weekly challenge: {} (+{} credits)",
                "today's and this week's challenges"]:
            self.assertIn(k, i18n.keys, k)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Players do challenges", "/api/challenges/reset", "Finish races on ${", "Completed a weekly challenge: ${",
                     "ch_target_", "Daily and weekly challenges"):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


if __name__ == "__main__":
    unittest.main()
