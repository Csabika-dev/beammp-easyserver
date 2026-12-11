"""Delivery jobs on the dashboard's side (1.23.0): jobs.txt (the settings, the places made on the dashboard and the
owner's over= lines), reading the plugin's jobplaces.tsv and jobs.tsv, the deliveries in events.log, the live map
pins and the five routes. The plugin's side is in plugin_test.lua; the hand-over between the two is checked here
with the real plugin when Lua is installed. Only the HTTP class needs Linux (or ES_HTTP_TESTS=1)."""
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

FILES = ("jobs.txt", "jobplaces.tsv", "jobplaces.tsv.tmp", "jobs.tsv", "jobs.tsv.tmp", "jobs.damaged.tsv", "events.log",
         "games.txt", "laps.txt", "money.txt", "livemap.json", "livemap.txt", "online.json")
MAP = "/levels/gridmap_v2/info.json"          # the harness's ServerConfig.toml
OTHER = "/levels/italy/info.json"
CFG = "on=on\nrate=25\nmin_pay=10\nmax_pay=200\nmin_m=300\nmins_km=2\nradius=20\ncmd=job\n"


def place(pid, name, x, y, mp=MAP, state="on"):
    return "place=%s\t%s\t%s\t%.2f,%.2f,0.00\t%s\n" % (pid, name, mp, x, y, state)


def game_file(rows, end=True):
    out = ["#v\t1"] + ["%s\t%s\t%s\t%.2f,%.2f,0.00\t%s\t%d" % r for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


def totals(rows, end=True):
    out = ["#v\t1"] + ["\t".join(str(x) for x in r) for r in rows]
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

    def live(self, cars, t=None, mp=MAP, online=None):
        """livemap.json as the plugin writes it (G.writeMap) and online.json."""
        self.write("livemap.json", json.dumps({"t": D.now() if t is None else t, "map": mp, "cars": cars}))
        self.write("online.json", json.dumps({"t": D.now(), "players": online if online is not None else [c["n"] for c in cars]}))


class Config(Base):
    def test_defaults_without_a_file(self):
        c = D.read_jobs_cfg()
        self.assertEqual(c, {"on": False, "rate": 25, "min_pay": 10, "max_pay": 200, "min_m": 300, "mins_km": 2, "radius": 20,
                             "cmd": "job", "places": [], "over": {}})

    def test_round_trip(self):
        c = D.read_jobs_cfg()
        c.update(on=True, rate=40, min_pay=0, max_pay=0, min_m=1000, mins_km=3, radius=50, cmd="delivery")
        c["places"] = [{"id": "d0123456789", "name": "Harbor", "map": MAP, "x": -712.4, "y": 55.1, "z": 40.02, "on": True},
                       {"id": "d0123456790", "name": "Pier", "map": MAP, "x": 300, "y": 0, "z": 0, "on": False}]
        c["over"] = {"6750f1a2c3d4": {"state": "gone", "name": None}, "6750f1b0aa01": {"state": "off", "name": "Old depot"}}
        D.write_jobs_cfg(c)                 # no jobplaces.tsv: every over= line is kept
        text = self.read("jobs.txt")
        self.assertTrue(text.startswith("# Managed by the dashboard (Games -> Delivery jobs)\non=on\nrate=40\nmin_pay=0\n"
                                        "max_pay=0\nmin_m=1000\nmins_km=3\nradius=50\ncmd=delivery\n"), text)
        self.assertIn("place=d0123456789\tHarbor\t%s\t-712.40,55.10,40.02\ton\n" % MAP, text)
        self.assertIn("place=d0123456790\tPier\t%s\t300.00,0.00,0.00\toff\n" % MAP, text)
        self.assertIn("over=6750f1a2c3d4\tgone\t\n", text)
        self.assertIn("over=6750f1b0aa01\toff\tOld depot\n", text)
        back = D.read_jobs_cfg()
        self.assertEqual({k: v for k, v in back.items() if k not in ("places", "over")},
                         {"on": True, "rate": 40, "min_pay": 0, "max_pay": 0, "min_m": 1000, "mins_km": 3, "radius": 50, "cmd": "delivery"})
        self.assertEqual([(p["id"], p["name"], p["x"], p["y"], p["z"], p["on"]) for p in back["places"]],
                         [("d0123456789", "Harbor", -712.4, 55.1, 40.02, True), ("d0123456790", "Pier", 300.0, 0.0, 0.0, False)])
        self.assertEqual(back["over"], c["over"])

    def test_clamping_and_hostile_values(self):
        self.write("jobs.txt", "on = ON \nrate=5000\nmin_pay=-3\nmax_pay=abc\nmin_m=50\nmins_km=1e1\nradius=25\ncmd=DELIVERY\n")
        c = D.read_jobs_cfg()
        self.assertEqual((c["on"], c["rate"], c["min_pay"], c["max_pay"], c["min_m"], c["mins_km"], c["radius"], c["cmd"]),
                         (True, 1000, 0, 200, 100, 10, 20, "delivery"))
        self.write("jobs.txt", "min_pay=500\nmax_pay=100\nrate=0x10\nradius=15\n")
        c = D.read_jobs_cfg()
        self.assertEqual((c["min_pay"], c["max_pay"], c["rate"], c["radius"]), (100, 100, 25, 15))   # the most pay wins
        self.write("jobs.txt", "min_pay=500\nmax_pay=0\nrate=25 \n")
        c = D.read_jobs_cfg()
        self.assertEqual((c["min_pay"], c["max_pay"], c["rate"]), (500, 0, 25))     # 0: no ceiling of its own
        # write clamps what it is given
        D.write_jobs_cfg({"on": "yes", "rate": 99999, "radius": 12, "cmd": "x", "places": [
            {"id": "BAD", "name": "x", "map": MAP, "x": 0, "y": 0, "z": 0},
            {"id": "d0000000001", "name": "#x", "map": MAP, "x": 0, "y": 0, "z": 0},
            {"id": "d0000000002", "name": "ok", "map": "", "x": 0, "y": 0, "z": 0},
            {"id": "d0000000003", "name": "far", "map": MAP, "x": 2e6, "y": 0, "z": 0}]})
        self.assertEqual(self.read("jobs.txt"), "# Managed by the dashboard (Games -> Delivery jobs)\non=off\nrate=25\nmin_pay=10\n"
                                                "max_pay=200\nmin_m=300\nmins_km=2\nradius=20\ncmd=job\n")

    def test_64_kb_cut_and_the_first_line_of_an_id(self):
        head = CFG + place("aaaaaa01", "Harbor", 0, 0) + place("aaaaaa01", "Again", 500, 0) + "over=bbbbbb01\toff\tX\n" + \
            "over=bbbbbb01\ton\tY\n"
        filler = "# " + "x" * (D.JOB_CFG_MAX - len(head) - 40) + "\n"
        tail = place("aaaaaa02", "Cut", 900, 0)
        text = head + filler + tail
        self.assertGreater(len(text.encode()), D.JOB_CFG_MAX)
        self.assertLess(len((head + filler).encode()), D.JOB_CFG_MAX)
        self.write("jobs.txt", text)
        c = D.read_jobs_cfg()
        self.assertEqual([p["name"] for p in c["places"]], ["Harbor"])                  # the cut line is dropped
        self.assertEqual(c["over"], {"bbbbbb01": {"state": "off", "name": "X"}})
        # a file of exactly the cap: a last line without its line break may be half a line, so it is dropped too
        # (as Lua does); one that ends with its line break is whole
        exact = head + "# " + "x" * (D.JOB_CFG_MAX - len(head) - len(tail) - 2) + "\n" + tail.rstrip("\n")
        self.assertEqual(len(exact.encode()), D.JOB_CFG_MAX)
        self.write("jobs.txt", exact)
        self.assertEqual([p["name"] for p in D.read_jobs_cfg()["places"]], ["Harbor"])
        self.write("jobs.txt", exact.replace("# x", "# ", 1) + "\n")
        self.assertEqual([p["name"] for p in D.read_jobs_cfg()["places"]], ["Harbor", "Cut"])

    def test_names_maps_and_coordinates(self):
        rows = [place("aaaaaa01", " Har;bor, ", 0, 0), place("aaaaaa02", "#x", 0, 0), place("aaaaaa03", "y" * 33, 0, 0),
                "place=aaaaaa04\tA\t%s\t1e3,0,0\ton\n" % MAP, "place=aaaaaa05\tB\t%s\t0x10,0,0\ton\n" % MAP,
                "place=aaaaaa06\tC\t%s\t1,2\ton\n" % MAP, "place=aaaaaa07\tD\t%s\t 5 , 6 ,7\ton\n" % MAP,
                "place=aaaaaa08\tE\t%s\t2000000,0,0\ton\n" % MAP, "place=aaaaaa09\tF\t\t0,0,0\ton\n",
                "place=aaaaa\tG\t%s\t0,0,0\ton\n" % MAP, "place=aaaaaa10\tH\t%s\t1.,-2.50,0\tOFF\n" % MAP,
                "place=AAAAAA11\tI\t%s\t0,0,0\ton\n" % MAP, "place=aaaaaa12\tJ\t%s\t0,0,0\n" % ("/levels/" + "m" * 130)]
        self.write("jobs.txt", CFG + "".join(rows))
        got = [(p["id"], p["name"], p["x"], p["y"], p["z"], p["on"]) for p in D.read_jobs_cfg()["places"]]
        self.assertEqual(got, [("aaaaaa01", "Harbor", 0.0, 0.0, 0.0, True), ("aaaaaa07", "D", 5.0, 6.0, 7.0, True),
                               ("aaaaaa10", "H", 1.0, -2.5, 0.0, False)])
        self.assertEqual(D.job_place_name("  Ödön tér\t"), "Ödön tér")
        self.assertEqual(D._job_cut("é" * 20, 32), "é" * 16)
        self.assertEqual(D._job_cut("a" + "é" * 20, 32), "a" + "é" * 15)             # never half a letter

    def test_over_lines_are_kept_unless_jobplaces_was_read_complete(self):
        c = D.read_jobs_cfg()
        c["over"] = {"aaaaaa01": {"state": "gone", "name": None}, "aaaaaa02": {"state": "off", "name": "Kept"}}
        for missing_or_bad in (None, game_file([("aaaaaa02", "Two", MAP, 0, 0, "Boss", 1)], end=False), "half"):
            if missing_or_bad is None:
                if os.path.exists(self.stats("jobplaces.tsv")):
                    os.remove(self.stats("jobplaces.tsv"))
            else:
                self.write("jobplaces.tsv", missing_or_bad)
            D.write_jobs_cfg(c)
            self.assertEqual(set(D.read_jobs_cfg()["over"]), {"aaaaaa01", "aaaaaa02"}, missing_or_bad)
        # complete: the line of the id that vanished from jobplaces.tsv is dropped, the other kept
        self.write("jobplaces.tsv", game_file([("aaaaaa02", "Two", MAP, 0, 0, "Boss", 1)]))
        D.write_jobs_cfg(c)
        self.assertEqual(D.read_jobs_cfg()["over"], {"aaaaaa02": {"state": "off", "name": "Kept"}})
        # the .tmp while the plugin swaps the file in counts as complete
        os.remove(self.stats("jobplaces.tsv"))
        self.write("jobplaces.tsv.tmp", game_file([("aaaaaa01", "One", MAP, 0, 0, "Boss", 1)]))
        D.write_jobs_cfg(c)
        self.assertEqual(set(D.read_jobs_cfg()["over"]), {"aaaaaa01"})

    def test_over_lines_are_kept_when_jobplaces_has_more_rows_than_are_used(self):
        # (review) the plugin uses the first 300 rows; a row past them is not "vanished", so its over= line stays
        rows = [("a%07x" % i, "P%d" % i, MAP, i * 100, 0, "Boss", 1) for i in range(D.JOB_ALL + 1)]
        self.write("jobplaces.tsv", game_file(rows))
        game, state = D._job_game_places()
        self.assertEqual((len(game), state), (D.JOB_ALL, "cut"))
        c = D.read_jobs_cfg()
        last = rows[-1][0]
        c["over"] = {last: {"state": "gone", "name": None}, "ffffff01": {"state": "gone", "name": None}}
        D.write_jobs_cfg(c)
        self.assertEqual(set(D.read_jobs_cfg()["over"]), {last, "ffffff01"})
        self.write("jobplaces.tsv", game_file(rows[:5]))           # read whole again: the vanished ids go
        self.assertEqual(D._job_game_places()[1], "ok")
        D.write_jobs_cfg(c)
        self.assertEqual(D.read_jobs_cfg()["over"], {})

    def test_at_most_300_over_lines_oldest_first_out(self):
        c = D.read_jobs_cfg()
        c["over"] = {"%08x" % i: {"state": "gone", "name": None} for i in range(D.JOB_ALL + 20)}
        D.write_jobs_cfg(c)
        over = D.read_jobs_cfg()["over"]
        self.assertEqual(len(over), D.JOB_ALL)
        self.assertNotIn("%08x" % 0, over)
        self.assertIn("%08x" % (D.JOB_ALL + 19), over)

    def test_constants_match_the_plugin(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        block = src[src.index("G.job = {"):src.index("function G.job.cut(")]
        keys = dict((k, tuple(int(x) for x in v)) for k, *v in re.findall(r"(\w+) = \{ (\d+), (\d+), (\d+) \}", block))
        self.assertEqual(keys, D.JOB_KEYS)
        self.assertEqual(sorted(int(x) for x in re.findall(r"\[(\d+)\] = true", block)), list(D.JOB_RADII))
        self.assertEqual(tuple(re.findall(r'"([a-z ]+)"', block[block.index("CARGO"):block.index("MAX =")])), D.JOB_CARGO)
        m = re.search(r"MAX = \{ cfg = (\d+), places = (\d+), bytes = 1024 \* 1024, rows = (\d+), perMap = (\d+), all = (\d+), "
                      r"badge = (\d+),\s+n = (\d+)", block)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(int(x) for x in m.groups()), (D.JOB_CFG_MAX, D.JOB_PLACES_MAX_BYTES, D.JOB_ROWS_MAX, D.JOB_PER_MAP,
                                                             D.JOB_ALL, D.JOB_BADGE, D.JOB_N_MAX))
        self.assertEqual(D.JOB_FILE_MAX, 1024 * 1024)


class Places(Base):
    def test_merge(self):
        self.write("jobs.txt", CFG + place("dash000001", "Harbor", 0, 0) + place("both000001", "Dash wins", 500, 0) +
                   place("dash000002", "Elsewhere", 0, 0, mp=OTHER, state="off") +
                   "over=game000001\tgone\t\nover=game000002\toff\t\nover=game000003\ton\tRenamed\nover=dash000001\tgone\t\n")
        self.write("jobplaces.tsv", game_file([("game000001", "Gone", MAP, 900, 0, "Boss", 5), ("game000002", "Off", MAP, 1900, 0, "Boss", 6),
                                               ("game000003", "Old name", MAP, 2900, 0, "Boss", 7), ("both000001", "Game loses", MAP, 0, 900, "Boss", 8),
                                               ("game000003", "Twice", MAP, 0, 0, "Boss", 9), ("game000004", "Long by", MAP, 3900, 0, "B" * 70, 10)]))
        places, bad = D.read_job_places()
        self.assertFalse(bad)
        got = [(p["id"], p["name"], p["on"], p["src"], p["map_name"]) for p in places]
        self.assertEqual(got, [("dash000001", "Harbor", True, "dash", "gridmap_v2"), ("both000001", "Dash wins", True, "dash", "gridmap_v2"),
                               ("dash000002", "Elsewhere", False, "dash", "italy"), ("game000002", "Off", False, "game", "gridmap_v2"),
                               ("game000003", "Renamed", True, "game", "gridmap_v2"), ("game000004", "Long by", True, "game", "gridmap_v2")])
        g = {p["id"]: p for p in places}
        self.assertEqual((g["game000003"]["by"], g["game000003"]["t"]), ("Boss", 7))
        self.assertEqual(g["game000004"]["by"], "B" * 60)
        self.assertEqual(g["dash000001"]["map"], MAP)
        # damaged: only the dashboard's places
        self.write("jobplaces.tsv", game_file([("game000002", "Off", MAP, 1900, 0, "Boss", 6)], end=False))
        places, bad = D.read_job_places()
        self.assertTrue(bad)
        self.assertEqual({p["src"] for p in places}, {"dash"})
        self.write("jobplaces.tsv", game_file([]).replace("#end", "#" + "x" * D.JOB_PLACES_MAX_BYTES + "\n#end"))
        self.assertTrue(D.read_job_places()[1], "past the cap")
        # missing: not damaged; a BOM (an editor's) and CR LF are fine
        os.remove(self.stats("jobplaces.tsv"))
        self.assertFalse(D.read_job_places()[1])
        self.write("jobplaces.tsv", "﻿" + game_file([("game000009", "Bom", MAP, 0, 0, "Boss", 1)]).replace("\n", "\r\n"))
        places, bad = D.read_job_places()
        self.assertFalse(bad)
        self.assertIn("Bom", [p["name"] for p in places])

    def test_live_map_pins(self):
        self.write("jobs.txt", CFG + place("dash000001", "Harbor", 10, 20) + place("dash000002", "Shut", 900, 0, state="off") +
                   place("dash000003", "Italy", 0, 0, mp=OTHER))
        lm = D.live_map()
        self.assertEqual(lm["places"], [{"name": "Harbor", "x": 10.0, "y": 20.0}])
        self.assertTrue(D.job_here(MAP, MAP))
        self.assertTrue(D.job_here("/levels/gridmap_v2/info.json", "/levels/gridmap_v2/info.json"))
        self.assertFalse(D.job_here(OTHER, MAP))
        self.assertFalse(D.job_here("custom", MAP))


class Totals(Base):
    def test_rows_and_damage(self):
        self.assertEqual(D.read_jobs(), ({}, False))                    # no file
        self.write("jobs.tsv", totals([("Bob", 12, 28400, 540, 1764680000), ("BOB", 1, 1, 1, 1), (" Eve", 1, 1, 1, 1),
                                       ("Ann", "x", 5, 9e99, -4)]))
        rows, bad = D.read_jobs()
        self.assertFalse(bad)
        self.assertEqual(rows, {"bob": {"name": "Bob", "n": 12, "m": 28400, "paid": 540, "last": 1764680000},
                                "ann": {"name": "Ann", "n": 0, "m": 5, "paid": D.JOB_N_MAX, "last": 0}})
        for broken in (totals([("Bob", 1, 1, 1, 1)], end=False), totals([("Bob", 1, 1, 1, 1)]).replace("#end", "#ending"),
                       totals([("P%d" % i, 1, 1, 1, 1) for i in range(D.JOB_ROWS_MAX + 1)]),
                       totals([("Bob", 1, 1, 1, "x" * D.JOB_FILE_MAX)])):
            self.write("jobs.tsv", broken)
            self.assertEqual(D.read_jobs(), ({}, True))
        self.write("jobs.tsv", totals([("P%d" % i, 1, 1, 1, 1) for i in range(D.JOB_ROWS_MAX)]))
        self.assertEqual(len(D.read_jobs()[0]), D.JOB_ROWS_MAX)
        # the .tmp while the plugin swaps the new one in
        os.remove(self.stats("jobs.tsv"))
        self.write("jobs.tsv.tmp", totals([("Bob", 3, 1, 1, 1)]))
        self.assertEqual(D.read_jobs()[0]["bob"]["n"], 3)

    def test_windows_text_mode(self):
        # on Windows the plugin reads in text mode: CR LF is one byte, and Ctrl-Z ends the file
        text = totals([("Bob", 1, 0, 0, 0)])
        self.write("jobs.tsv", text.replace("Bob\t1", "Bob\x1a\t1"))
        self.assertEqual(D.read_jobs()[1], D.IS_WIN)
        big = text.replace("#end\n", "#" + "x" * (D.JOB_FILE_MAX - len(text) - 2) + "\n#end\n")
        self.assertEqual(len(big.encode()), D.JOB_FILE_MAX)
        self.write("jobs.tsv", big.replace("\n", "\r\n"))
        self.assertEqual(D.read_jobs()[1], not D.IS_WIN)

    def test_set_aside(self):
        self.assertFalse(D.jobs_set_aside())
        good = totals([("Bob", 3, 900, 30, 5)])
        self.write("jobs.tsv", good)
        self.assertFalse(D.jobs_set_aside())
        self.assertEqual(self.read("jobs.tsv"), good)
        self.write("jobs.damaged.tsv", "an older one")
        self.write("jobs.tsv", good.replace("#end\n", ""))
        self.write("jobs.tsv.tmp", "half")
        self.assertTrue(D.jobs_set_aside())
        self.assertFalse(os.path.exists(self.stats("jobs.tsv")) or os.path.exists(self.stats("jobs.tsv.tmp")))
        self.assertEqual(self.read("jobs.damaged.tsv"), good.replace("#end\n", ""))
        self.assertFalse(D.read_jobs()[1])


class Recent(Base):
    def test_validation_and_the_odd_ones(self):
        t = D.now()
        good = {"ev": "job", "name": "Bob", "from": "Harbor", "to": "Airfield", "cargo": "furniture", "m": 2400, "secs": 221,
                "paid": 60, "ok": True}
        self.events(dict(good, t=t - 100),
                    dict(good, t=t - 90, name=" Bob"), dict(good, t=t - 80, name="#x"), dict(good, t=t - 70, name=5),
                    dict(good, t=t - 60, m=1e400), dict(good, t=t - 55, m=True),
                    {k: v for k, v in dict(good, t=t - 50).items() if k != "to"},
                    dict(good, t=t - 45, cargo="gold bars", paid=10 ** 20, secs="x", to="Air\tfield" + "d" * 40),
                    dict(good, t=t - 40, name="Eve", ok=False, why="fast", paid=60),
                    dict(good, t=t - 30, name="Eve", ok=False, why="drive", paid=0),
                    dict(good, t=t - 20, name="Mal", ok=False, why="weird"),
                    dict(good, t=t - 8 * 86400, name="Old", ok=False, why="fast"))
        r = D.jobs_recent()
        self.assertEqual([(x["name"], x["ok"], x["why"]) for x in r],
                         [("Mal", False, ""), ("Eve", False, "drive"), ("Eve", False, "fast"), ("Bob", True, ""), ("Bob", True, "")])
        self.assertEqual(r[3], {"t": t - 45, "name": "Bob", "from": "Harbor", "to": "Airfield" + "d" * 24, "cargo": "", "km": 2.4,
                                "secs": 0, "paid": D.JOB_N_MAX, "ok": True, "why": ""})
        self.assertEqual(r[4]["cargo"], "furniture")
        self.assertEqual(r[2]["paid"], 0, "a delivery that didn't count paid nothing")
        self.assertEqual(D.jobs_odd(), {"Eve": 2, "Mal": 1})

    def test_at_most_200(self):
        t = D.now()
        self.events(*[{"t": t - i, "ev": "job", "name": "P%d" % i, "from": "A", "to": "B", "m": 500, "ok": True} for i in range(250)])
        r = D.jobs_recent()
        self.assertEqual((len(r), r[0]["name"]), (200, "P0"))


class Logic(Base):
    def test_routes(self):
        self.assertEqual(D.required_role("GET", "/api/jobs"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/jobs"))
        self.assertEqual((D.required_role("GET", "/api/jobs/odd"), D.perm_group("GET", "/api/jobs/odd")), ("moderator", "players"))
        self.assertIn("/api/jobs/odd", D.MOD_GET)
        for path in ("/api/jobs", "/api/jobs/place", "/api/jobs/reset"):
            self.assertEqual(D._PG_EXACT[path], "config")
            self.assertIn(path, D.ACTION_LABELS)
            self.assertEqual((D.required_role("POST", path), D.perm_group("POST", path)), ("admin", "config"))
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", path), None)), path)
        for path in ("/api/jobs", "/api/jobs/odd"):
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("GET", path), None)), path)
        for name in ("get_jobs_place", "get_jobs_reset", "post_jobs_odd"):
            self.assertIsNone(getattr(D.Handler, name, None), name)
        self.assertEqual(D.describe_action("/api/jobs", {"on": True, "rate": 30}), "Changed delivery jobs")
        self.assertEqual(D.describe_action("/api/jobs/reset", {}), "Started delivery jobs again from zero")
        # (critic) name is only ever the action's own input: delete sends only the id
        self.assertEqual(D.describe_action("/api/jobs/place", {"action": "delete", "id": "d0123456789"}), "Delivery places: delete")
        self.assertEqual(D.describe_action("/api/jobs/place", {"action": "add", "name": "Harbor", "player": "Bob"}),
                         "Delivery places: add Harbor")
        for k in ("id", "rate", "cmd", "radius"):
            self.assertNotIn(k, D.SAFE_FIELDS)

    def test_games_want_mod(self):
        inst = D.INSTANCES["main"]
        self.write("games.txt", "race=off\ncnr=off\ndrift=off\n")
        self.assertFalse(D.games_want_mod(inst))
        self.write("jobs.txt", "on=off\n")
        self.assertFalse(D.games_want_mod(inst))
        self.write("jobs.txt", "on=on\n")
        self.assertTrue(D.games_want_mod(inst))


def effective(inst, mp):
    """What the plugin's G.job.build keeps for one map: settings and the places (the same order and the same rules)."""
    cfg = D.read_jobs_cfg(inst)
    places = D.read_job_places(inst, cfg)[0] if cfg["on"] else D._job_merge(cfg, [])
    out, names = [], set()
    for p in places:
        low = p["name"].translate(D._LUA_LOWER)
        if p["map"] != mp or low in names or len(out) >= D.JOB_PER_MAP:
            continue
        names.add(low)
        out.append("%s/%s/%.2f/%.2f/%.2f/%s/%s" % (p["id"], p["name"], p["x"], p["y"], p["z"], "on" if p["on"] else "off", p["src"]))
    head = "%s %d %d %d %d %d %d %s" % ("on" if cfg["on"] else "off", cfg["rate"], cfg["min_pay"], cfg["max_pay"], cfg["min_m"],
                                         cfg["mins_km"], cfg["radius"], cfg["cmd"])
    return head + " | " + ",".join(out)


def parity_cases():
    """(jobs.txt, jobplaces.tsv or None) on which the plugin and the dashboard must agree."""
    PL = place("aaaaaa01", "Harbor", 0, 0) + place("aaaaaa02", "Airfield", 2400, 0)
    G = game_file([("bbbbbb01", "Depot", MAP, 900, 0, "Boss", 1), ("bbbbbb02", "Mine", MAP, 1900, 0, "Boss", 2),
                   ("aaaaaa02", "Loses", MAP, 0, 0, "Boss", 3), ("bbbbbb03", "harbor", MAP, 4000, 0, "Boss", 4)])
    big = CFG + "# " + "x" * (D.JOB_CFG_MAX - len(CFG) - 60) + "\n" + place("cccccc01", "Cut", 0, 0)
    many = CFG + "".join(place("dddd%04d" % i, "P%d" % i, i * 100, 0) for i in range(70))
    return [
        (CFG + PL, G),
        (CFG + PL, None),
        (CFG + PL, G.replace("#end\n", "")),                                       # damaged: the dashboard's only
        (CFG + PL, "﻿" + G.replace("\n", "\r\n")),
        (CFG + PL + "over=bbbbbb01\tgone\t\nover=bbbbbb02\tOFF\tPit\nover=bbbbbb02\ton\t\nover=bbbbbb03\tweird\tX\n", G),
        ("on = ON \nrate=5000\nmin_pay=-3\nmax_pay=abc\nmin_m=50\nmins_km=1e1\nradius=25\ncmd=DELIVERY\n", None),
        ("on=on\nmin_pay=500\nmax_pay=100\nrate=0x10\nradius=15\nmins_km=2 \n", None),
        ("on=on\nmin_pay=500\nmax_pay=0\nrate= \v30\t\nradius=50\n", None),
        (CFG + place("aaaaaa01", " Har;bor, ", 0, 0) + place("aaaaaa01", "Again", 900, 0) + place("aaaaaa03", "#x", 0, 0) +
         "place=aaaaaa04\tA\t%s\t1e3,0,0\ton\nplace=aaaaaa05\tB\t%s\t 5 , 6 ,7\ton\nplace=aaaaaa06\tC\t%s\t1.,-2.50,0\tOFF\n" % (MAP, MAP, MAP) +
         "place=aaaaaa07\tD\t%s\t2000000,0,0\ton\nplace=aaaaaa08\tE\t\t0,0,0\ton\nplace=aaaaa\tF\t%s\t0,0,0\n" % (MAP, MAP) +
         place("aaaaaa09", "Italy", 0, 0, mp=OTHER) + place("aaaaaa10", "Ödön tér", 300, 300), None),
        (big, None),
        (many, None),
        ("on=off\n" + PL, G),                                                       # off: jobplaces.tsv isn't read
    ]


class Parity(unittest.TestCase):
    """The real plugin's G.job.readCfg / G.job.build and G.job.load against the dashboard's readers, on the same files
    (needs Lua; on Windows this also checks the C library's text mode, which the plugin reads its files in there)."""

    BODY = r'''
local J, Lp = esTestG.job, esTestLap
Lp.map = "/levels/gridmap_v2/info.json"
local function copy(from, to)
  local f = io.open(DIR .. from, "rb")
  if not f then os.remove(DIR .. to) return end
  local b = f:read("a") f:close()
  local g = assert(io.open(DIR .. to, "wb")) g:write(b) g:close()
end
local i = 1
while true do
  local f = io.open(DIR .. "cfg" .. i .. ".bin", "rb")
  if not f then break end
  f:close()
  copy("cfg" .. i .. ".bin", "jobs.txt")
  copy("places" .. i .. ".bin", "jobplaces.tsv")
  J.cfgAt = -1e9
  J.readCfg(os.time())
  local c, out = J.c, {}
  for _, p in ipairs(J.list) do
    out[#out + 1] = string.format("%s/%s/%.2f/%.2f/%.2f/%s/%s", p.id, p.name, p.x, p.y, p.z, p.on and "on" or "off", p.src)
  end
  _print(string.format("CASE %d %s %d %d %d %d %d %d %s | %s", i, c.on and "on" or "off", c.rate, c.min_pay, c.max_pay, c.min_m,
    c.mins_km, c.radius, c.cmd, table.concat(out, ",")))
  i = i + 1
end
i = 1
while true do
  local f = io.open(DIR .. "tot" .. i .. ".bin", "rb")
  if not f then break end
  f:close()
  copy("tot" .. i .. ".bin", "jobs.tsv")
  J.load()
  local names = {}
  for _, r in pairs(J.paused and {} or J.rows) do names[#names + 1] = string.format("%s/%d/%d/%d/%d", r.name, r.n, r.m, r.paid, r.last) end
  table.sort(names)
  _print("TOT " .. i .. " " .. (J.paused and "damaged" or "fine") .. " " .. table.concat(names, ","))
  i = i + 1
end
'''

    @staticmethod
    def tot_cases():
        good = totals([("Bob", 12, 28400, 540, 1764680000), ("BOB", 1, 1, 1, 1), (" Eve", 1, 1, 1, 1), ("Ann", "x", 5, 9e99, -4)])
        big = totals([("P%05d" % i, 1, 1, 1, "x" * 40) for i in range(D.JOB_FILE_MAX // 60)])
        big = big.replace("#end\n", "") + "#" + "x" * (D.JOB_FILE_MAX - len(big) - 4) + "\n#end\n"
        return [good.encode(), good.replace("\n", "\r\n").encode(), totals([("Bob", 1, 1, 1, 1)], end=False).encode(),
                good.replace("Bob\t12", "Bob\x1a\t12").encode(), good.encode() + b"\x1a", good.replace("#end", "#end ").encode(),
                totals([("P%d" % i, 1, 1, 1, 1) for i in range(D.JOB_ROWS_MAX + 1)]).encode(), big.encode(),
                big.replace("\n", "\r\n").encode(), (big + "#").encode(), totals([("Bob", "12 ", "1 ", 1, 1)]).encode()]

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_same(self):
        d = tempfile.mkdtemp(prefix="es-jobp-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        cases, tots = parity_cases(), self.tot_cases()
        for i, (cfg, pl) in enumerate(cases, 1):
            with open(os.path.join(data, "cfg%d.bin" % i), "wb") as f:
                f.write(cfg.encode("utf-8"))
            if pl is not None:
                with open(os.path.join(data, "places%d.bin" % i), "wb") as f:
                    f.write(pl.encode("utf-8"))
        for i, b in enumerate(tots, 1):
            with open(os.path.join(data, "tot%d.bin" % i), "wb") as f:
                f.write(b)
        script = os.path.join(d, "job_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=180)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        tot = dict(re.findall(r"^TOT (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual((len(lua), len(tot)), (len(cases), len(tots)), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        for i, (cfg, pl) in enumerate(cases, 1):
            with open(os.path.join(data, "jobs.txt"), "wb") as f:
                f.write(cfg.encode("utf-8"))
            if os.path.exists(os.path.join(data, "jobplaces.tsv")):
                os.remove(os.path.join(data, "jobplaces.tsv"))
            if pl is not None:
                with open(os.path.join(data, "jobplaces.tsv"), "wb") as f:
                    f.write(pl.encode("utf-8"))
            self.assertEqual(effective(inst, MAP), lua[str(i)], "case %d: %r" % (i, cfg[:200]))
        for i, b in enumerate(tots, 1):
            with open(os.path.join(data, "jobs.tsv"), "wb") as f:
                f.write(b)
            rows, damaged = D.read_jobs(inst)
            mine = ",".join(sorted("%s/%d/%d/%d/%d" % (x["name"], x["n"], x["m"], x["paid"], x["last"]) for x in rows.values()))
            self.assertEqual("%s %s" % ("damaged" if damaged else "fine", mine), tot[str(i)], "jobs.tsv case %d: %r" % (i, b[:120]))


class WithThePlugin(unittest.TestCase):
    """A place added on the dashboard (POST /api/jobs/place's writer) is read by the real plugin within 10 seconds
    and a player can take a job from it; the plugin's game place, turned off on the dashboard, isn't a pickup."""

    BODY = r'''
local J, Lp = esTestG.job, esTestLap
Lp.map = "/levels/gridmap_v2/info.json"
local jpos = {}
MP.GetPositionRaw = function(pid, vid) local p = jpos[pid] if not p or vid ~= 0 then return nil end return { pos = p, tim = 5 } end
MP.GetPlayerVehicles = function(pid) if jpos[pid] then return { [0] = '{"jbm":"pickup","vcf":{}}' } end return {} end
J.load()
J.cfgAt = -1e9
clock = clock + 11
J.readCfg(os.time())
eq(J.on(), true, "jobs on from the dashboard's jobs.txt")
local names = {}
for _, p in ipairs(J.list) do names[#names + 1] = p.name .. (p.on and "" or "(off)") end
eq(table.concat(names, ","), "Harbor,Airfield,Depot(off)")
jpos[2] = { 1, 1, 0 }
chats = {}
eq(J.cmd(2, "job", "take Airfield"), 1)
assert(to(2):find("Job: take ", 1, true) and to(2):find("from Harbor to Airfield, 2.4 km", 1, true), to(2))
assert(J.run[2], "no job")
J.run[2] = nil
jpos[2] = { 2400, 0, 0 }
chats = {}
clock = clock + 20
J.cmd(2, "job", "take Depot")
assert(to(2):find("No place called Depot", 1, true), "an off place was a destination: " .. to(2))
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_uses_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-jobw-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        with open(os.path.join(data, "jobplaces.tsv"), "w", encoding="utf-8", newline="") as f:
            f.write(game_file([("bbbbbb01", "Depot", MAP, 900, 900, "Boss", 1)]))
        cfg = D.read_jobs_cfg(inst)
        cfg["on"] = True
        cfg["places"] = [{"id": "d0000000001", "name": "Harbor", "map": MAP, "x": 0.0, "y": 0.0, "z": 0.0, "on": True},
                         {"id": "d0000000002", "name": "Airfield", "map": MAP, "x": 2400.0, "y": 0.0, "z": 0.0, "on": True}]
        cfg["over"] = {"bbbbbb01": {"state": "off", "name": None}}
        D.write_jobs_cfg(cfg, inst)
        script = os.path.join(d, "job_hand.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)


@unittest.skipUnless(not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1", "live tests run on Linux")
class Http(Base):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        return c

    def last_action(self, who, start):
        for _ in range(250):
            rows = [a for a in D.read_activity(20) if a.get("who") == who]
            if rows and rows[0]["action"].startswith(start):
                return rows[0]["action"]
            time.sleep(0.02)
        self.fail("no activity line starting with %r: %r" % (start, D.read_activity(5)))

    def test_get_writes_nothing(self):
        view = self.user("jobview", "viewer")
        before = sorted(os.listdir(D.INSTANCES["main"].STATS_DIR))
        st, d, _ = view.call("/api/jobs")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["on"], d["places"], d["recent"], d["top"], d["damaged"], d["game_damaged"], d["map"]),
                         (False, [], [], [], False, False, "gridmap_v2"))
        self.assertEqual(d["cfg"], {"on": False, "rate": 25, "min_pay": 10, "max_pay": 200, "min_m": 300, "mins_km": 2, "radius": 20, "cmd": "job"})
        self.assertEqual(d["limits"]["max_pay"], [0, 5000])
        self.assertEqual(d["radii"], [10, 15, 20, 30, 50])
        self.assertNotIn("odd", d)
        self.assertEqual(sorted(os.listdir(D.INSTANCES["main"].STATS_DIR)), before, "a GET wrote a file")
        self.assertFalse(os.path.exists(self.stats("livemap.txt")))
        # (critic) not even livemap.txt when it is there
        self.write("livemap.txt", "until=5\n")
        os.utime(self.stats("livemap.txt"), (1000, 1000))
        self.owner.call("/api/jobs")
        self.assertEqual((self.read("livemap.txt"), os.path.getmtime(self.stats("livemap.txt"))), ("until=5\n", 1000))

    def test_recent_holds_only_deliveries_that_counted(self):
        t = D.now()
        ev = {"ev": "job", "from": "Harbor", "to": "Airfield", "cargo": "parcels", "m": 2400, "secs": 200, "paid": 60}
        self.events(dict(ev, t=t - 9, name="Bob", ok=True), dict(ev, t=t - 5, name="Eve", ok=False, why="fast", paid=0))
        self.write("jobs.tsv", totals([("Bob", 3, 7200, 180, t), ("Ann", 5, 1, 1, t), ("Zed", 0, 0, 0, 0)]))
        d = self.owner.call("/api/jobs")[1]
        self.assertEqual([(r["name"], r["ok"]) for r in d["recent"]], [("Bob", True)])
        self.assertEqual(d["top"], [{"name": "Ann", "n": 5}, {"name": "Bob", "n": 3}])
        # (critic) the names whose deliveries didn't count: moderators and up only
        view, mod = self.user("joboddv", "viewer"), self.user("joboddm", "moderator")
        self.assertEqual(view.call("/api/jobs/odd")[0], 403)
        st, r, _ = mod.call("/api/jobs/odd")
        self.assertEqual((st, r), (200, {"odd": {"Eve": 1}}))
        rids = []
        for perms in (["players"], ["config"]):
            st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Job " + perms[0], "perms": perms})
            self.assertEqual(st, 200, r)
            rids.append(r["id"])
            self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        pl, cf = self.user("jobplayers", rids[0]), self.user("jobconfig", rids[1])
        self.assertEqual(pl.call("/api/jobs/odd")[0], 200)
        self.assertEqual(cf.call("/api/jobs/odd")[0], 403)

    def test_settings(self):
        st, r, _ = self.owner.call("/api/jobs", {"on": True, "rate": 40, "radius": 30, "cmd": "delivery"})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["note"].startswith("Saved - the game picks it up within 10 seconds."), r)
        text = self.read("jobs.txt")
        for line in ("on=on", "rate=40", "min_pay=10", "radius=30", "cmd=delivery"):
            self.assertIn(line + "\n", text)
        self.assertEqual(self.owner.call("/api/jobs", {"max_pay": 0, "min_pay": 900})[0], 200)       # 0: no ceiling
        st, r, _ = self.owner.call("/api/jobs", {"on": False})
        self.assertEqual(r["note"][:30], "Saved - delivery jobs are off.")
        c = D.read_jobs_cfg()
        self.assertEqual((c["on"], c["rate"], c["max_pay"], c["min_pay"], c["cmd"]), (False, 40, 0, 900, "delivery"))
        before = self.read("jobs.txt")
        for bad, err in (({"on": "yes"}, "Pick a value from the list"), ({"rate": 1001}, "Pick a value in the allowed range"),
                         ({"rate": True}, "Pick a value in the allowed range"), ({"min_m": 99}, "Pick a value in the allowed range"),
                         ({"mins_km": 1.5}, "Pick a value in the allowed range"), ({"max_pay": "1e3"}, "Pick a value in the allowed range"),
                         ({"radius": 25}, "Pick a value from the list"), ({"radius": None}, "Pick a value from the list"),
                         ({"cmd": "jobs"}, "Pick a value from the list"),
                         ({"max_pay": 100}, "The least pay can't be more than the most pay")):
            st, r, _ = self.owner.call("/api/jobs", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("jobs.txt"), before)

    def test_roles_and_csrf(self):
        mod, view = self.user("jobmod", "viewer"), self.user("jobmod2", "moderator")
        for who in (mod, view):
            for path, body in (("/api/jobs", {"on": True}), ("/api/jobs/place", {"action": "delete", "id": "aaaaaa01"}),
                               ("/api/jobs/reset", {})):
                self.assertEqual(who.call(path, body)[0], 403, path)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        self.assertEqual(nocsrf.call("/api/jobs", {"on": True})[0], 403)
        self.assertEqual(nocsrf.call("/api/jobs/place", {"action": "add", "name": "X", "player": "Bob"})[0], 403)
        self.assertEqual(nocsrf.call("/api/jobs/reset", {})[0], 403)
        self.assertEqual(self.read("jobs.txt"), "")
        rids = []
        for perms in (["config"], ["players"]):
            st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Jobs " + perms[0], "perms": perms})
            self.assertEqual(st, 200, r)
            rids.append(r["id"])
            self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        cfgc, plc = self.user("jobscfg", rids[0]), self.user("jobsplayers", rids[1])
        self.assertEqual(plc.call("/api/jobs", {"on": True})[0], 403)
        self.assertEqual(cfgc.call("/api/jobs", {"rate": 30})[0], 200)
        self.assertEqual(self.last_action("jobscfg", "Changed"), "Changed delivery jobs")

    def test_add_a_place(self):
        bob = {"n": "Bob", "x": 100.5, "y": -40.25, "z": 12.0, "v": 0, "car": "pickup"}
        self.write("jobs.txt", CFG)
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Harbor", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "Pick a player who is driving now"))         # nobody online
        self.live([bob], t=D.now() - 30)                                                       # stale positions
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Harbor", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (409, "Couldn't see that player's car just now. Keep the Games page open for a few seconds and try again."))
        self.assertTrue(os.path.exists(self.stats("livemap.txt")), "the plugin wasn't asked for positions")
        self.live([dict(bob, n="Bobby"), bob, dict(bob, x=0)], online=["Bob", "Bobby"])
        for body, err in (({"action": "add", "name": " ;, ", "player": "Bob"}, "Give the place a name"),
                          ({"action": "add", "name": 5, "player": "Bob"}, "Give the place a name"),
                          ({"action": "add", "name": "X", "player": "bob"}, "Pick a player who is driving now"),
                          ({"action": "fly"}, "Unknown action")):
            st, r, _ = self.owner.call("/api/jobs/place", body)
            self.assertEqual((st, r.get("error")), (400, err), body)
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": " Harbor\t", "player": "Bob"})
        self.assertEqual((st, r.get("note")), (200, "Place added - the game picks it up within 10 seconds."), r)
        lines = [l for l in self.read("jobs.txt").splitlines() if l.startswith("place=")]
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^place=d[0-9a-f]{10}\tHarbor\t/levels/gridmap_v2/info\.json\t100\.50,-40\.25,12\.00\ton$")
        self.assertEqual(self.last_action("owner", "Delivery places: add Harbor"), "Delivery places: add Harbor")
        self.assertEqual(D.live_map()["places"], [{"name": "Harbor", "x": 100.5, "y": -40.25}])
        # the same name, too close, and the map's cap
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "HARBOR", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "There's already a place with that name on this map"))
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Pier", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "That's too close to Harbor - places must be at least 40 m apart"))
        self.write("jobs.txt", CFG + "".join(place("ffff%04d" % i, "P%d" % i, i * 100, 5000) for i in range(60)))
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Far", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "This map has 60 places - that's the most. Delete one first."))
        # 300 in all (other maps count too)
        self.write("jobs.txt", CFG + "".join(place("ffff%04d" % i, "P%d" % i, i * 100, 5000, mp=OTHER) for i in range(300)))
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Far", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "There are 300 places - that's the most. Delete one first."))
        # a damaged jobplaces.tsv: no add (its places can't be checked)
        self.write("jobs.txt", CFG)
        self.write("jobplaces.tsv", "#v\t1\n")
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Far", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (409, "The places file made in the game is damaged - fix or remove jobplaces.tsv first"))
        # the map the plugin wrote must be usable
        os.remove(self.stats("jobplaces.tsv"))
        self.live([bob], mp="")
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Far", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (409, "The server's map isn't known, so delivery places can't be added."))
        self.live([dict(bob, x=2e6)])                                                          # past the 1e6 a place may be
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Far", "player": "Bob"})
        self.assertEqual(st, 409)
        self.assertEqual(self.read("jobs.txt"), CFG)

    def test_add_never_writes_past_what_the_plugin_reads(self):
        # (review) jobs.txt stays under the 64 KB the plugin reads: a change that would pass it is refused
        long_map = "/levels/" + "m" * 108 + "/info.json"
        c = D.read_jobs_cfg()
        c["on"] = True
        c["places"] = [{"id": "d%010x" % i, "name": ("N%d" % i).ljust(32, "x"), "map": long_map, "x": -999999.99,
                        "y": -999999.99, "z": -999999.99, "on": False} for i in range(280)]
        for i in range(D.JOB_ALL):                                          # at most 300 over= lines are written
            if len(D.jobs_cfg_text(c).encode()) >= D.JOB_CFG_MAX - 60:
                break
            c["over"]["%012x" % i] = {"state": "gone", "name": None}       # no jobplaces.tsv: every over= line is kept
        self.assertGreaterEqual(len(D.jobs_cfg_text(c).encode()), D.JOB_CFG_MAX - 60)
        D.write_jobs_cfg(c)
        before = self.read("jobs.txt")
        self.assertLess(len(before.encode()), D.JOB_CFG_MAX)
        self.assertEqual(len(D.read_jobs_cfg()["places"]), 280)
        self.live([{"n": "Bob", "x": 10, "y": 10, "z": 0, "v": 0, "car": "pickup"}])
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "add", "name": "Harbor yard of the north side", "player": "Bob"})
        self.assertEqual((st, r.get("error")), (400, "The places file is full - delete a place first."))
        self.assertEqual(self.read("jobs.txt"), before)

    def test_change_a_game_place_and_a_dashboard_place(self):
        g = game_file([("bbbbbb01", "Depot", MAP, 900, 0, "Boss", 1), ("bbbbbb02", "Mine", MAP, 1900, 0, "Boss", 2)])
        self.write("jobplaces.tsv", g)
        self.write("jobs.txt", CFG + place("d000000001", "Harbor", 0, 0))
        mtime = os.path.getmtime(self.stats("jobplaces.tsv"))

        def act(body, note):
            st, r, _ = self.owner.call("/api/jobs/place", body)
            self.assertEqual((st, r.get("note") or r.get("error")), (200, note), body)

        act({"action": "rename", "id": "bbbbbb01", "name": "Old depot"}, "Renamed.")
        act({"action": "off", "id": "bbbbbb01"}, "Place turned off.")
        self.assertIn("over=bbbbbb01\toff\tOld depot\n", self.read("jobs.txt"))
        act({"action": "on", "id": "bbbbbb01"}, "Place turned on.")
        self.assertIn("over=bbbbbb01\ton\tOld depot\n", self.read("jobs.txt"))
        act({"action": "delete", "id": "bbbbbb02"}, "Place deleted.")
        self.assertIn("over=bbbbbb02\tgone\t\n", self.read("jobs.txt"))
        self.assertEqual(self.last_action("owner", "Delivery places: delete"), "Delivery places: delete")
        act({"action": "rename", "id": "d000000001", "name": "Port"}, "Renamed.")
        act({"action": "off", "id": "d000000001"}, "Place turned off.")
        self.assertIn("place=d000000001\tPort\t%s\t0.00,0.00,0.00\toff\n" % MAP, self.read("jobs.txt"))
        self.assertEqual(self.last_action("owner", "Delivery places: off"), "Delivery places: off")
        self.assertEqual(self.read("jobplaces.tsv"), g)
        self.assertEqual(os.path.getmtime(self.stats("jobplaces.tsv")), mtime, "jobplaces.tsv is the plugin's alone")
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "rename", "id": "bbbbbb01", "name": "port"})
        self.assertEqual((st, r.get("error")), (400, "There's already a place with that name on this map"))
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "delete", "id": "bbbbbb02"})
        self.assertEqual((st, r.get("error")), (400, "That place doesn't exist any more"))
        act({"action": "delete", "id": "d000000001"}, "Place deleted.")
        self.assertNotIn("place=", self.read("jobs.txt"))
        places = {p["id"]: p for p in self.owner.call("/api/jobs")[1]["places"]}
        self.assertEqual(list(places), ["bbbbbb01"])
        self.assertEqual((places["bbbbbb01"]["name"], places["bbbbbb01"]["on"], places["bbbbbb01"]["here"]), ("Old depot", True, True))
        # a damaged jobplaces.tsv: its places can't be changed (and are kept as they were)
        self.write("jobplaces.tsv", g.replace("#end\n", ""))
        st, r, _ = self.owner.call("/api/jobs/place", {"action": "off", "id": "bbbbbb01"})
        self.assertEqual((st, r.get("error")), (409, "The places file made in the game is damaged - fix or remove jobplaces.tsv first"))
        self.assertIn("over=bbbbbb02\tgone\t\n", self.read("jobs.txt"))

    def test_start_again(self):
        good = totals([("Bob", 3, 900, 30, 5)])
        self.write("jobs.tsv", good)
        st, r, _ = self.owner.call("/api/jobs/reset", {})
        self.assertEqual((st, r.get("error")), (409, "The delivery jobs file is fine - nothing to do."))
        self.assertEqual(self.read("jobs.tsv"), good)
        self.write("jobs.tsv", good.replace("#end\n", ""))
        self.assertTrue(self.owner.call("/api/jobs")[1]["damaged"])
        st, r, _ = self.owner.call("/api/jobs/reset", {})
        self.assertEqual((st, r.get("note")), (200, "Moved the damaged file aside - delivery counts start again from zero."))
        self.assertFalse(os.path.exists(self.stats("jobs.tsv")))
        self.assertEqual(self.read("jobs.damaged.tsv"), good.replace("#end\n", ""))
        self.assertFalse(self.owner.call("/api/jobs")[1]["damaged"])
        self.assertEqual(self.last_action("owner", "Started delivery"), "Started delivery jobs again from zero")


class StatusPage(Base):
    """(critic) The places stay off the public status page and the stream overlay."""

    def test_no_places_on_public_pages(self):
        c = harness.owner()
        base = harness.start()
        real = D.ServerManager.status
        D.ServerManager.status = lambda self: {"state": "running", "pid": 1, "uptime": 60, "restarts": 0}
        self.addCleanup(setattr, D.ServerManager, "status", real)
        self.addCleanup(D.APP.settings.update, {"statuspage_on": False, "statuspage_map": False, "statuspage_players": False})
        self.write("jobs.txt", CFG + place("d000000001", "Secret yard", 120, -40))
        self.live([{"n": "NightDrifter", "x": 120.5, "y": -40, "v": 88, "car": "sunburst"}])
        self.assertEqual(len(D.live_map()["places"]), 1)
        st, r, _ = c.call("/api/statuspage", {"on": True, "map": True, "players": True})
        self.assertEqual(st, 200, r)
        import urllib.request
        D._STATUS_CACHE["t"] = 0
        with urllib.request.urlopen(base + "/status.json", timeout=10) as h:
            raw = h.read().decode()
        data = json.loads(raw)
        self.assertIsNotNone(data["servers"][0]["livemap"])
        self.assertNotIn("places", data["servers"][0]["livemap"])
        self.assertNotIn("Secret yard", raw)
        self.assertNotIn("Secret yard", json.dumps(D.overlay_data()))


class Page(unittest.TestCase):
    """The Games card "Delivery jobs", the live map pins and the commands list (dashboard/ui/src, built into
    webui.html): the card sends what the routes read and uses what they send. No HTTP, so this runs on Windows too."""
    UI = os.path.join(harness.ROOT, "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def card(self):
        games = self.src("games.jsx")
        return games[games.index("/* ================================================================== delivery jobs */"):
                     games.index("/* ================================================================== public player pages */")]

    def test_the_card_sends_what_the_server_reads(self):
        card = self.card()
        for k in D.JOB_KEYS:
            self.assertIn('["%s", ' % k, card)
        self.assertIn('L.api("/api/jobs", { json: body })', card)
        self.assertIn('radius: Number(document.getElementById("jb_radius").value), cmd: chk("jb_cmd") ? "delivery" : "job"', card)
        self.assertIn('{ action: "add", name: name.trim(), player }', card)
        self.assertIn('act({ action: "rename", id: p.id, name: n })', card)        # (1.26: askText gives the name trimmed)
        self.assertIn('act({ action: p.on ? "off" : "on", id: p.id })', card)
        self.assertIn('act({ action: "delete", id: p.id })', card)          # (critic) only the id: no name in the activity log
        self.assertIn('L.api("/api/jobs/reset", { json: {} })', card)
        self.assertIn('setTimeout(poll, 2000)', card)                        # (critic) fresh positions while the add form is open
        self.assertIn('useLoad("/api/jobs/odd")', card)
        self.assertIn("{mod && <JobOdd />}", card)
        self.assertIn("if (!canEdit && !mod && !d.on && !d.recent.length) return null;", card)

    def test_the_card_uses_what_the_server_sends(self):
        card = self.card()
        for key in ("d.cfg", "d.limits", "d.radii", "d.places", "d.online", "d.recent", "d.top", "d.credits", "d.cap_games",
                    "d.damaged", "d.game_damaged", "d.unsaved", "d.plugin", "p.here", "p.map_name", "p.src", "p.by", "p.on", "r.km",
                    "r.paid", "r.from", "r.to"):
            self.assertIn(key, card)

    def test_the_page(self):
        games = self.src("games.jsx")
        self.assertIn('<DeliveryJobs key={"j" + reload} canEdit={canEdit} />', games)
        for c in ('"/job", "the nearest delivery place, or your job"', '"/job take", "take a delivery job at a delivery place"',
                  '"/job cancel", "stop your delivery job"'):
            self.assertIn(c, games)
        self.assertIn("Admins make tracks with /track new, speed traps with /trap new and delivery places with /job place.", games)
        self.assertIn("places.forEach(p => pts.push([p.x, p.y]));", games)       # the pins count for "Fit"
        self.assertIn('{"Delivery place"}', games)

    def test_page_is_built(self):
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            html = f.read()
        for t in ("Players carry cargo between places you mark and get credits by distance.", "Delivery place", "/api/jobs/odd"):
            self.assertIn(t, html)


if __name__ == "__main__":
    unittest.main()
