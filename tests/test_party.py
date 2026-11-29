"""Party games (infection, demolition derby, king of the hill, hide and seek), results cards for Discord and
sharing, the stream overlay, who comes back (Players page) and the game commands of the Discord bot."""
import json
import os
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import harness
from harness import D


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class Party(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def stats(self, name):
        return os.path.join(D.INSTANCES["main"].STATS_DIR, name)

    def read(self, name):
        with open(self.stats(name)) as f:
            return f.read()

    def write(self, name, text):
        with open(self.stats(name), "w") as f:
            f.write(text)
        self.addCleanup(lambda: os.path.exists(self.stats(name)) and os.remove(self.stats(name)))

    def games(self, evs):
        self.write("events.log", "".join(json.dumps(x) + "\n" for x in evs))

    def sample(self):
        t = int(time.time())
        return [
            {"t": t - 900, "ev": "race", "track": "Ring", "laps": 2, "by": "Bob",
             "results": [{"name": "Bob", "ms": 120500, "pos": 1}, {"name": "Alice", "ms": 123000, "pos": 2}], "dnf": ["Carl"]},
            {"t": t - 600, "ev": "cnr", "winner": "cops", "seconds": 412, "cops": ["Alice"], "robbers": ["Bob", "Carl"], "escaped": [],
             "busts": [{"cop": "Alice", "robber": "Bob"}, {"cop": "Alice", "robber": "Carl"}]},
            {"t": t - 300, "ev": "party", "mode": "derby", "side": "last", "winners": ["Carl"], "players": ["Alice", "Bob", "Carl"],
             "seconds": 95, "minutes": 5, "by": "Bob", "log": [], "rank": [{"name": "Carl"}, {"name": "Alice"}, {"name": "Bob"}]},
            {"t": t - 200, "ev": "party", "mode": "koth", "side": "hill", "winners": ["Alice"], "players": ["Alice", "Bob"],
             "seconds": 70, "minutes": 5, "by": "Alice", "log": [], "rank": [{"name": "Alice", "v": 60}, {"name": "Bob", "v": 12}]},
            {"t": t - 100, "ev": "party", "mode": "tag", "side": "runners", "winners": ["Bob"], "players": ["Alice", "Bob", "Carl"],
             "seconds": 300, "minutes": 5, "by": "Carl", "log": [{"by": "Alice", "who": "Carl"}], "rank": []},
            {"t": t - 50, "ev": "party", "mode": "<script>", "winners": ["X"]},
        ]

    def test_party_rules_are_saved_for_the_plugin(self):
        self.addCleanup(lambda: os.path.exists(self.stats("games.txt")) and os.remove(self.stats("games.txt")))
        d = self.owner.call("/api/games")[1]
        self.assertTrue(d["tag"] and d["derby"] and d["koth"] and d["hide"])
        self.assertEqual((d["party_who"], d["party_minutes"]), ("everyone", 5))
        st, r, _ = self.owner.call("/api/games", {"derby": False, "party_who": "admins", "party_minutes": 10})
        self.assertEqual(st, 200, r)
        txt = self.read("games.txt")
        for line in ("derby=off", "tag=on", "party_who=admins", "party_minutes=10"):
            self.assertIn(line + "\n", txt)
        self.assertEqual(self.owner.call("/api/games", {"party_minutes": 7})[0], 400)
        self.assertEqual(self.owner.call("/api/games", {"party_who": "anyone"})[0], 400)

    def test_party_results_and_cards(self):
        self.games(self.sample())
        d = self.owner.call("/api/games")[1]
        modes = [g["mode"] for g in d["party_games"]]
        self.assertEqual(modes, ["tag", "koth", "derby"], "the broken line must be skipped")
        tag = d["party_games"][0]
        self.assertEqual(tag["card"]["headline"], "Still free: Bob")
        self.assertEqual([(r["name"], r["value"]) for r in tag["card"]["rows"]], [("Bob", "free"), ("Alice", "1 catch")])
        koth = d["party_games"][1]["card"]
        self.assertEqual(koth["headline"], "Alice is the king of the hill!")
        self.assertEqual([r["value"] for r in koth["rows"]], ["60 points", "12 points"])
        derby = d["party_games"][2]["card"]
        self.assertEqual([(r["name"], r["value"]) for r in derby["rows"]], [("Carl", "last one standing"), ("Alice", "out"), ("Bob", "out")])
        self.assertEqual({r["name"]: r["n"] for r in d["party_board"]}, {"Alice": 1, "Bob": 1, "Carl": 1})
        race = d["races"][0]["card"]
        self.assertEqual((race["title"], race["headline"], race["note"]), ("Ring · 2 laps", "Bob wins!", "Didn't finish: Carl"))
        self.assertEqual([r["value"] for r in race["rows"]], ["2:00.500", "+2.500"])
        cnr = d["cnr_games"][0]["card"]
        self.assertEqual((cnr["headline"], cnr["title"]), ("Cops win!", "Cops and robbers · 6:52"))
        self.assertEqual(cnr["rows"], [{"place": 1, "name": "Alice", "value": "2 busts"}])
        emb = D.result_embed(race, "My server")
        self.assertIn("🏁", emb["title"])
        self.assertIn("🥇 **Bob** - 2:00.500", emb["description"])
        self.assertEqual(emb["author"]["name"], "My server")
        self.assertIn("EasyServer", emb["footer"]["text"])

    def test_results_go_to_discord_once(self):
        self.addCleanup(lambda: D.set_server_meta("main", results_post=None, results_seen=None))
        posted = []
        fake = lambda method, suffix="", body=None, query="": posted.append(body)
        inst = D.INSTANCES["main"]
        with mock.patch.object(D, "webhook_parts", lambda: ("1", "x")), mock.patch.object(D, "webhook_call", fake):
            st, r, _ = self.owner.call("/api/games", {"action": "results_post", "on": True})
            self.assertEqual(st, 200, r)
            self.assertTrue(self.owner.call("/api/games")[1]["results_post"])
            self.games(self.sample())                 # finished before it was turned on: not posted
            D.set_server_meta("main", results_seen=int(time.time()) - 400)
            D.APP._results_tick(inst)
            titles = [b["embeds"][0]["title"] for b in posted]
            self.assertEqual(len(titles), 3, titles)
            self.assertTrue(titles[0].startswith("💥 Demolition derby"), titles)
            D.APP._results_tick(inst)
            self.assertEqual(len(posted), 3, "posted twice")
            posted.clear()
            st, r, _ = self.owner.call("/api/games", {"action": "results_test"})
            self.assertEqual(st, 200, r)
            self.assertTrue(posted[0]["embeds"][0]["title"].startswith("🦠 Infection"))
            self.owner.call("/api/games", {"action": "results_post", "on": False})
            D.APP._results_tick(inst)
            self.assertEqual(len(posted), 1)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_stream_overlay(self):
        self.addCleanup(lambda: D.set_server_meta("main", overlay=None))
        d = self.owner.call("/api/overlay")[1]
        self.assertEqual(d, {"on": False, "path": ""})
        self.assertEqual(self.get("/overlay/" + "a" * 32)[0], 404)
        st, r, _ = self.owner.call("/api/overlay", {"action": "new"})
        self.assertEqual(st, 200, r)
        path = r["path"]
        self.assertTrue(path.startswith("/overlay/") and len(path) > 30)
        st, body, h = self.get(path)
        self.assertEqual(st, 200)
        self.assertIn(b"EasyServer overlay", body)
        self.assertIn("script-src 'nonce-", h["Content-Security-Policy"])
        self.games(self.sample())
        self.write("livemap.json", json.dumps({"t": int(time.time()), "map": "", "cars": [{"n": "Alice", "x": 1, "y": 2, "v": 50, "role": ""}],
                                               "race": {"track": "Ring", "laps": 2, "state": "on"},
                                               "standings": [{"n": "Alice", "pos": 1, "lap": 2, "done": False, "ms": 61000},
                                                             {"n": "Bob", "pos": 2, "lap": 1, "done": False, "ms": 60000}],
                                               "party": {"mode": "koth", "state": "on", "left": 100,
                                                         "players": [{"n": "Alice", "r": "on", "s": 20}], "hill": [0, 0]}}))
        st, body, h = self.get(path + ".json")
        self.assertEqual(st, 200)
        o = json.loads(body)
        self.assertEqual([r["n"] for r in o["race"]["standings"]], ["Alice", "Bob"])
        self.assertEqual(o["party"]["title"], "King of the hill")
        self.assertEqual(o["party"]["players"][0]["s"], 20)
        self.assertEqual(o["result"]["kind"], "tag")
        self.assertNotIn("cars", o, "the overlay shows the game, not where everyone is")
        old = path
        self.owner.call("/api/overlay", {"action": "new"})
        self.assertEqual(self.get(old)[0], 404, "the old link still works")
        self.owner.call("/api/overlay", {"action": "off"})
        self.assertEqual(self.owner.call("/api/overlay")[1]["on"], False)
        self.assertEqual(D.required_role("GET", "/api/overlay"), "admin")

    def test_who_comes_back(self):
        t = int(time.time())
        day = 86400
        evs = []
        def play(name, start, minutes=30):
            evs.append({"t": start, "ev": "join", "id": 1, "name": name})
            evs.append({"t": start + minutes * 60, "ev": "leave", "id": 1, "name": name})
        play("Old", t - 80 * day)
        play("Old", t - 20 * day)                 # seen before: came back
        play("New1", t - 20 * day)
        play("New1", t - 18 * day)                # came back two days later
        play("New2", t - 15 * day)                # never again
        play("Fresh", t - 2 * day)                # too new to tell
        self.games(sorted(evs, key=lambda e: e["t"]))
        r = self.owner.call("/api/players")[1]["retention"]
        self.assertEqual(r["new_30d"], 3)
        self.assertEqual(r["returning_30d"], 1)
        self.assertEqual((r["came_back"], r["came_back_of"], r["came_back_pct"]), (1, 2, 50))
        self.assertEqual(len(r["weeks"]), 8)
        self.assertEqual(sum(w["new"] for w in r["weeks"]), 3)

    def test_discord_game_commands(self):
        self.games(self.sample())
        self.write("traps.tsv", "aa1\tStraight\t\t1000.00,0.00,0.00\n")
        self.write("trapspeeds.tsv", "aa1\tBob\t201.5\tpickup\t%d\n" % int(time.time()))
        inst = D.INSTANCES["main"]
        e = D.discord_leaderboard_embed(inst, "traps")
        self.assertIn("🥇 Bob - 201 km/h", e["description"])
        e = D.discord_leaderboard_embed(inst, "party")
        self.assertIn("**Alice** - 1 win", e["description"])
        names = [c["name"] for c in D.DiscordBot.commands(mock.Mock())] if hasattr(D, "DiscordBot") else []
        if names:
            self.assertIn("results", names)


class Plugin(unittest.TestCase):
    def test_badges_match(self):
        """The dashboard knows every badge the plugin can give."""
        import re
        with open(os.path.join(os.path.dirname(D.__file__), "EasyServerStats", "main.lua"), encoding="utf-8") as f:
            src = f.read()
        ids = set(re.findall(r'\{ "([a-z0-9_]+)", "[^"]+", "[^"]+" \}', src))
        self.assertEqual(ids, {b[0] for b in D.BADGES})
