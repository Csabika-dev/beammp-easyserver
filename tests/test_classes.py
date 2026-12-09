"""Lap leaderboards per car class (1.20), the dashboard's side: classes.txt and classlaps.tsv, the class of a car,
the limits, the Fill button, seasons, the profile and the public card, Discord's /leaderboard class option and the
route /api/laps/classes. The plugin's side is in plugin_test.lua; the hand-over between the two is checked here with
the real plugin when Lua is installed. Only the HTTP class needs Linux (or ES_HTTP_TESTS=1)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import harness
from harness import D
import test_sec_plugin as SP

FILES = ("classes.txt", "classes.txt.tmp", "classlaps.tsv", "classlaps.tsv.tmp", "laptimes.tsv", "laptimes.tsv.tmp", "tracks.tsv",
         "tracks.tsv.tmp", "laps.txt", "seasons.tsv", "events.log", "events.log.1", "profiles.tsv", "profiles.txt")
RING = "ring1\tRing\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n"
HILL = "hill1\tHill: climb\t\tsprint\t0.00,0.00,0.00;100.00,0.00,0.00\n"
BUILTIN_IDS = [c for c, _ in D.CLASS_BUILTIN]


def body(**kw):
    """A whole save body: every built-in class on, plus what the test changes."""
    d = {"action": "save", "on": True, "classes": [{"id": c, "on": True} for c in BUILTIN_IDS], "over": {}}
    d.update(kw)
    return d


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

    def classes_on(self, extra=""):
        self.write("classes.txt", "mode=on\nrev=5\n" + extra)


class Table(unittest.TestCase):
    def test_every_stock_car_has_a_built_in_class(self):
        for m in D.BASE_CARS:
            self.assertIn(m, D.CLASS_STOCK, m)
        self.assertEqual(set(D.CLASS_STOCK.values()) - set(BUILTIN_IDS), set())
        self.assertNotIn("open", D.CLASS_STOCK.values())
        self.assertEqual(D.CLASS_STOCK["sunburst2"], "sport")      # the plugin test drives one
        self.assertEqual((D.CLASS_STOCK["covet"], D.CLASS_STOCK["bolide"], D.CLASS_STOCK["pickup"]), ("street", "super", "offroad"))
        for c in BUILTIN_IDS:
            self.assertTrue(D.CLASS_ID_RE.fullmatch(c))
            self.assertNotIn(c, D.CLASS_RESERVED)

    def test_the_built_in_names_match_the_plugin(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        i = src.index("lap.CLS = {")
        import re
        got = re.findall(r'\{ "(\w+)", "([^"]+)" \}', src[i:src.index("lap.CLS_NAMES", i)])
        self.assertEqual(tuple(got), D.CLASS_BUILTIN)
        m = re.search(r"lap\.CLS_RESERVED = \{([^}]*)\}", src)
        self.assertEqual(set(re.findall(r"(\w+) = true", m.group(1))), D.CLASS_RESERVED)
        self.assertIn("BOARD_MAX = %d" % D.CLASS_BOARD_MAX, src)
        self.assertIn("ROWS_MAX = %d" % D.CLASS_ROWS_MAX, src)

    def test_routes(self):
        self.assertEqual(D.required_role("GET", "/api/laps/classes"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/laps/classes"))
        self.assertEqual((D.required_role("POST", "/api/laps/classes"), D.perm_group("POST", "/api/laps/classes")), ("admin", "config"))
        for m in ("GET", "POST"):
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name(m, "/api/laps/classes"), None)), m)
        self.assertEqual(D.describe_action("/api/laps/classes", {"action": "save", "classes": [], "over": {}}), "Car classes: save")
        for s in (D.MOD_WRITE, D.VIEWER_WRITE, D.OWNER_WRITE):
            self.assertNotIn("/api/laps/classes", s)

    def test_seasons_label_is_a_page_text(self):
        self.assertEqual(D.SEASON_CATS["lapclass"], "Fastest lap in a class")
        self.assertIn("Fastest lap in a class", D.PUBLIC_KEYS)
        self.assertEqual(D.PROFILE_CARD_KEYS[-1], "class_laps")


class Config(Base):
    def test_no_file_is_off(self):
        cfg = D.read_classes_cfg()
        self.assertEqual((cfg["on"], cfg["rev"], cfg["over"]), (False, "", {}))
        self.assertEqual([c["id"] for c in cfg["classes"]], BUILTIN_IDS)
        self.assertTrue(all(c["on"] and c["builtin"] for c in cfg["classes"]))
        self.assertEqual(cfg["classes"][-1]["name"], "Open (other cars)")

    def test_reading_a_file(self):
        self.write("classes.txt", "\n".join([
            "mode=on", "rev=123", "class=street\toff\tWhatever", "class=open\toff\tNope", "class=sport\ton\tSports cars",
            "class=spec\ton\tSpec Covet", "class=Bad\ton\tX", "class=a\ton\tX", "class=toolongtoolong\ton\tX",
            "class=all\ton\tAll", "class=mine\ton\tMine", "class=spec\toff\tAgain", "class=dark\tmaybe\tX",
            "class=c1\ton\tOne", "class=c2\toff\tTwo", "class=c3\ton\t\x01Three ", "class=c4\ton\tFour", "class=c5\ton\tFive",
            "over=covet\tspec", "over=Pickup\tsport", "over=van\tgone", "over=bad name\tsport", "car=bolide\tstreet",
        ]) + "\r\n")
        cfg = D.read_classes_cfg()
        self.assertTrue(cfg["on"])
        self.assertEqual(cfg["rev"], "123")
        ids = [c["id"] for c in cfg["classes"]]
        self.assertEqual(ids, BUILTIN_IDS + ["spec", "c1", "c2", "c3", "c4"])        # 5 own ones at most, first wins
        by = {c["id"]: c for c in cfg["classes"]}
        self.assertFalse(by["street"]["on"])
        self.assertEqual(by["street"]["name"], "Everyday cars")                        # built-in names are the dashboard's
        self.assertTrue(by["open"]["on"], "Open can't be off")
        self.assertEqual((by["spec"]["name"], by["spec"]["on"], by["spec"]["builtin"]), ("Spec Covet", True, False))
        self.assertFalse(by["c2"]["on"])
        self.assertEqual(by["c3"]["name"], "Three")
        self.assertEqual(cfg["over"], {"covet": "spec", "pickup": "sport"})          # to a missing class: dropped

    def test_a_huge_file_is_cut_not_an_error(self):
        self.write("classes.txt", "mode=on\nrev=9\n" + "over=x%d\tsport\n" * 0 + "".join("over=car%d\tsport\n" % i for i in range(6000)))
        cfg = D.read_classes_cfg()
        self.assertTrue(cfg["on"])
        self.assertEqual(len(cfg["over"]), D.CLASS_MAX_OVER)
        self.write("classes.txt", "mode=on\n" + "x" * (70 * 1024) + "\nclass=late\ton\tLate\n")
        cfg = D.read_classes_cfg()
        self.assertNotIn("late", [c["id"] for c in cfg["classes"]])

    def test_write_and_read_back(self):
        cfg = D.read_classes_cfg()
        cfg["on"] = True
        cfg["classes"][1]["on"] = False                                                 # sport off
        cfg["classes"].append({"id": "spec", "name": "Spec\tCovet\n", "builtin": False, "on": True})
        cfg["over"] = {"covet": "spec", "etk800": "sport"}
        rev = D.write_classes_cfg(cfg)
        text = self.read("classes.txt")
        self.assertTrue(text.startswith("mode=on\nrev=%s\nclass=street\ton\tEveryday cars\nclass=sport\toff\tSports cars\n" % rev))
        self.assertIn("class=spec\ton\tSpec Covet\n", text)
        self.assertIn("car=covet\tstreet\n", text)
        self.assertNotIn("car=sunburst2\t", text, "a car= line of a class that is off")
        self.assertIn("over=covet\tspec\nover=etk800\tsport\n", text)
        back = D.read_classes_cfg()
        self.assertEqual((back["on"], back["rev"], back["over"]), (True, rev, {"covet": "spec", "etk800": "sport"}))
        self.assertEqual([(c["id"], c["on"]) for c in back["classes"]][:2], [("street", True), ("sport", False)])
        self.assertEqual(back["classes"][-1]["name"], "Spec Covet")
        rev2 = D.write_classes_cfg(back)
        self.assertGreater(int(rev2), int(rev))
        self.assertEqual(D.write_classes_cfg(D.read_classes_cfg(), bump=False), rev2)

    def test_class_of_a_model(self):
        self.classes_on("class=sport\toff\tx\nclass=spec\ton\tSpec\nclass=dark\toff\tDark\n"
                        "over=covet\tspec\nover=bolide\tdark\nover=modcar\tsport\nover=etk800\tsport\n")
        cfg = D.read_classes_cfg()
        self.assertEqual(D.class_of_model("Covet", cfg), "spec")          # the owner's move wins
        self.assertEqual(D.class_of_model("bolide", cfg), "super")        # moved to a class that is off: the built-in one
        self.assertEqual(D.class_of_model("sunburst2", cfg), "open")      # its class is off
        self.assertEqual(D.class_of_model("modcar", cfg), "open")         # moved to a class that is off, no built-in
        self.assertEqual(D.class_of_model("etk800", cfg), "street")
        self.assertEqual(D.class_of_model("unknown_mod", cfg), "open")
        self.assertEqual(D.class_of_model("pick\\u0075p", cfg), "open")
        self.assertEqual(D.class_of_model("", cfg), "open")


class Boards(Base):
    def test_reading_classlaps(self):
        self.write("classlaps.tsv", "\n".join([
            "# a comment", "ring1\tsport\tBob\t61000\tsunburst2\t5", "ring1\tsport\tAnn\t60000\tetkc\t6",
            "ring1\tsport\tbob\t59000\tbx\t7",                                   # the same player again: the fastest stays
            "ring1\tstreet\tCid\t70000\t\t8", "ring1\tBAD\tX\t1\tc\t1", "ring1\tsport\tX\tfast\tc\t1",
            "ring1\tsport\tX\t1\tc", "ring1\tsport\tX\t1\tc\t1\textra", "ring1\tsport\t\t1\tc\t1", "\tsport\tX\t1\tc\t1",
            "ring1\tsport\tX\t²\tc\t1", "ring1\tzzz\tKeep\t5000\tc\t1", "gone1\tstreet\tOld\t5000\tc\t1",
        ]) + "\r\n")
        cb = D.read_classlaps()
        self.assertEqual([(r["name"], r["ms"], r["car"]) for r in cb["ring1"]["sport"]], [("bob", 59000, "bx"), ("Ann", 60000, "etkc")])
        self.assertEqual([r["name"] for r in cb["ring1"]["street"]], ["Cid"])
        self.assertEqual(cb["ring1"]["zzz"][0]["name"], "Keep", "a class this dashboard doesn't know is kept")
        self.assertIn("gone1", cb)
        self.assertEqual(set(cb["ring1"]), {"sport", "street", "zzz"})

    def test_the_read_cap(self):
        row = "ring1\tsport\tP%07d\t%d\tcovet\t1\n"
        text = "".join(row % (i, 60000 + i % 10000) for i in range(130000))
        self.assertGreater(len(text), D.CLASSLAPS_READ)
        self.write("classlaps.tsv", text)
        cb = D.read_classlaps()
        n = len(cb["ring1"]["sport"])
        self.assertLess(n, 130000)
        self.assertEqual(n, D.CLASSLAPS_READ // len(row % (0, 60000)), "cut at the last whole line")

    def test_limits_when_writing(self):
        self.write("tracks.tsv", RING)
        cb = {"ring1": {"sport": [{"name": "P%d" % i, "ms": 90000 - i, "car": "x", "t": 1} for i in range(150)],
                        "zzz": [{"name": "Z", "ms": 1, "car": "", "t": 1}]},
              "gone1": {"street": [{"name": "Old", "ms": 5, "car": "", "t": 1}]}}
        with D._CLASS_LOCK:
            D.write_classlaps(cb)
        got = D.read_classlaps()
        self.assertEqual(len(got["ring1"]["sport"]), 100)
        self.assertEqual(got["ring1"]["sport"][0]["name"], "P149", "the fastest are kept")
        self.assertIn("zzz", got["ring1"])
        self.assertIn("gone1", got, "under 20 000 rows, a gone track's rows stay")
        self.assertIsNone(self.read("classes.txt"), "no classes.txt is made")
        # over 20 000 rows: the gone tracks go first, then every board is cut to the same size
        cb = {"t%03d" % i: {"sport": [{"name": "P%d" % j, "ms": 1000 + j, "car": "", "t": 1} for j in range(100)]} for i in range(205)}
        tracks = {"t%03d" % i for i in range(5, 205)}
        D.classlaps_trim(cb, tracks)
        self.assertEqual(sum(len(r) for tb in cb.values() for r in tb.values()), 20000)
        self.assertNotIn("t000", cb)
        self.assertEqual(len(cb["t100"]["sport"]), 100)
        cb = {"t%03d" % i: {"sport": [{"name": "P%d" % j, "ms": 1000 + j, "car": "", "t": 1} for j in range(100)]} for i in range(250)}
        D.classlaps_trim(cb, set(cb))
        sizes = sorted({len(tb["sport"]) for tb in cb.values()})
        self.assertEqual(sum(len(tb["sport"]) for tb in cb.values()), 20000)
        self.assertEqual(sizes, [80])
        self.assertEqual(cb["t000"]["sport"][-1]["name"], "P79", "the slowest go")

    def test_rev_changes_when_classes_txt_exists(self):
        self.write("tracks.tsv", RING)
        self.classes_on()
        with D._CLASS_LOCK:
            D.write_classlaps({"ring1": {"sport": [{"name": "A\tB", "ms": 1, "car": "c\nd", "t": 2}]}})
        self.assertEqual(self.read("classlaps.tsv"), "ring1\tsport\tA B\t1\tc d\t2\n")
        rev = D.read_classes_cfg()["rev"]
        self.assertNotEqual(rev, "5")
        self.assertTrue(D.read_classes_cfg()["on"], "the rest of classes.txt stays")

    def test_fill(self):
        self.classes_on("class=spec\ton\tSpec\nover=covet\tspec\n")
        cfg = D.read_classes_cfg()
        times = {"ring1": [{"name": "guest123", "ms": 1, "car": "covet", "t": 1}, {"name": "GUEST9", "ms": 2, "car": "covet", "t": 1},
                           {"name": "Guesty", "ms": 3, "car": "covet", "t": 1}, {"name": "NoCar", "ms": 4, "car": "", "t": 1},
                           {"name": "Ann", "ms": 5, "car": "Sunburst2", "t": 1}, {"name": "Mod", "ms": 6, "car": "my_mod", "t": 1},
                           {"name": "Esc", "ms": 7, "car": "pick\\u0075p", "t": 1}],
                 "gone1": [{"name": "Old", "ms": 1, "car": "covet", "t": 1}]}
        cb, n = D.classes_fill(times, cfg, {"ring1"})
        self.assertEqual(n, 4)
        self.assertEqual({c: [r["name"] for r in rows] for c, rows in cb["ring1"].items()},
                         {"spec": ["Guesty"], "sport": ["Ann"], "open": ["Mod", "Esc"]})
        self.assertNotIn("gone1", cb)

    def test_fill_a_real_laptimes_file(self):
        """Rows as a 1.19 plugin writes them (one best lap per player per track, the car as the game named it)."""
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1700000000\nring1\tBob\t59000\tbolide\t1700000001\n"
                                   "ring1\tguest4711\t58000\tbolide\t1700000002\nhill1\tAnn\t30000\tpickup\t1700000003\n"
                                   "hill1\tCid\t31000\tmoonhawk\t1700000004\nhill1\tDan\t32000\tcitybus\t1700000005\n"
                                   "ring1\tEve\t65000\tsome_mod_car\t1700000006\n")
        self.classes_on()
        cb, n = D.classes_fill(D.read_laptimes(), D.read_classes_cfg(), {t["id"] for t in D.read_tracks()})
        self.assertEqual(n, 6)
        flat = sorted((tid, c, r["name"]) for tid, tb in cb.items() for c, rows in tb.items() for r in rows)
        self.assertEqual(flat, [("hill1", "classic", "Cid"), ("hill1", "heavy", "Dan"), ("hill1", "offroad", "Ann"),
                                ("ring1", "open", "Eve"), ("ring1", "street", "Ann"), ("ring1", "super", "Bob")])

    def test_class_boards_and_the_laps_summary(self):
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\nring1\tBob\t59000\tbolide\t2\n")
        before = D.laps_summary(10)
        self.assertEqual(D.laps_summary(10, classes=True), before, "classes off: nothing added")
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61234\tetk800\t1\nring1\tsuper\tBob\t59000\tbolide\t2\n"
                                    "ring1\tsport\tCid\t60000\tbx\t3\nring1\tzzz\tZed\t1\tx\t4\n")
        self.classes_on("class=sport\toff\tx\n")
        self.assertEqual(D.laps_summary(10), before, "only the Games page asks for the class boards")
        self.assertEqual(set(before[0]), {"id", "name", "map", "kind", "checkpoints", "drivers", "top"}, "the 1.19 keys")
        got = D.laps_summary(10, classes=True)
        ring = next(t for t in got if t["id"] == "ring1")
        self.assertEqual([(c["id"], c["name"], c["drivers"], c["top"][0]["time"]) for c in ring["classes"]],
                         [("street", "Everyday cars", 1, "1:01.234"), ("super", "Supercars", 1, "59.000")])
        self.assertEqual(next(t for t in got if t["id"] == "hill1")["classes"], [])
        self.assertEqual({k: v for k, v in ring.items() if k != "classes"}, before[0])


class Seasons(Base):
    def test_class_winners(self):
        self.classes_on("class=spec\ton\tSpec Covet\n")
        self.write("seasons.tsv", "2026-10\tlap\tRing\tAnn\t61234\n2026-10\tlapclass\tspec:Hill: climb\tBob\t30500\n"
                                  "2026-10\tlapclass\tgone:Ring\tCid\t70000\n2026-10\tlapclass\tsport\tX\t1\n"
                                  "2026-10\tlapclass\tBAD:Ring\tX\t1\n2026-10\tlapclass\tsport:" + "T" * 60 + "\tDan\t1000\n")
        w = D.read_seasons()[0]["winners"]
        self.assertEqual([(x["cat"], x["label"], x["what"], x["name"], x["shown"]) for x in w], [
            ("lap", "Fastest lap", "Ring", "Ann", "1:01.234"),
            ("lapclass", "Fastest lap in a class", "Hill: climb · Spec Covet", "Bob", "30.500"),
            ("lapclass", "Fastest lap in a class", "Ring · gone", "Cid", "1:10.000"),            # a class that's gone: its id
            ("lapclass", "Fastest lap in a class", "T" * 40 + " · Sports cars", "Dan", "1.000")])


class Profile(Base):
    def test_history_and_class_laps(self):
        t = D.now()
        evs = [{"t": t - 50, "ev": "lap", "name": "Ann", "track": "Ring", "ms": 61000, "car": "covet", "record": False,
                "cls": "street", "crec": True},
               {"t": t - 40, "ev": "lap", "name": "Ann", "track": "Ring", "ms": 61000, "car": "covet", "record": False,
                "cls": "../x", "crec": True},
               {"t": t - 30, "ev": "lap", "name": "Ann", "track": "Ring", "ms": 61000, "car": "covet", "record": False,
                "cls": "street", "crec": "yes"},
               {"t": t - 20, "ev": "lap", "name": "Ann", "track": "Ring", "ms": 61000, "car": "covet", "record": True,
                "cls": "gone", "crec": False},
               {"t": t - 10, "ev": "lap", "name": "Ann", "track": "Ring", "ms": 62000, "car": "covet", "record": True}]
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in evs))
        self.write("tracks.tsv", RING + HILL)
        self.write("classlaps.tsv", "ring1\tstreet\tBob\t60000\tcovet\t1\nring1\tstreet\tAnn\t61000\tcovet\t1\n"
                                    "hill1\tsport\tann\t30000\tbx\t1\nring1\tsport\tAnn\t1\tx\t1\ngone1\tstreet\tAnn\t1\tx\t1\n")
        p = D.player_profile("Ann")
        self.assertEqual(p["class_laps"], [], "classes off")
        h = [x for x in p["history"] if x["ev"] == "lap"]
        self.assertEqual([("cls" in x, "crec" in x, "class" in x) for x in h],
                         [(False, False, False), (True, True, True), (False, False, False), (False, False, False), (True, True, True)])
        self.assertEqual((h[1]["cls"], h[1]["crec"], h[1]["class"]), ("gone", False, "gone"))
        self.assertEqual((h[4]["cls"], h[4]["crec"], h[4]["class"]), ("street", True, "Everyday cars"))
        self.classes_on("class=sport\toff\tx\n")
        p = D.player_profile("Ann")
        self.assertEqual(p["class_laps"], [{"track": "Ring", "cls": "street", "class": "Everyday cars", "time": "1:01.000", "pos": 2,
                                            "of": 2, "car": "covet"}])
        self.write("classes.txt", "mode=on\n")
        self.assertEqual([(x["track"], x["cls"], x["pos"]) for x in D.player_profile("ann")["class_laps"]],
                         [("Hill: climb", "sport", 1), ("Ring", "sport", 1), ("Ring", "street", 2)])

    def test_public_card(self):
        t = D.now()
        self.write("events.log", json.dumps({"t": t - 7200, "ev": "join", "id": 1, "name": "Ann", "ip": "10.0.0.1"}) + "\n" +
                   json.dumps({"t": t - 3600, "ev": "leave", "id": 1, "name": "Ann"}) + "\n")
        self.write("profiles.tsv", "ann\tAnn\tannaa23456\ton\t%d\n" % (t - 100))
        old = self.inst.meta.get("profiles")
        self.addCleanup(lambda: D.set_server_meta("main", profiles=old))
        D.set_server_meta("main", profiles={"on": True, "board": False, "time": False, "hidden": []})
        D._PROFILE_CACHE.clear()
        self.addCleanup(D._PROFILE_CACHE.clear)
        self.write("tracks.tsv", RING)
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61000\tcovet\t1\n")
        card = D.public_profiles(self.inst)["by_slug"]["annaa23456"]
        self.assertEqual(tuple(card), D.PROFILE_CARD_KEYS)
        self.assertEqual(card["class_laps"], [], "classes off")
        self.classes_on()
        D._PROFILE_CACHE.clear()
        card = D.public_profiles(self.inst)["by_slug"]["annaa23456"]
        self.assertEqual(card["class_laps"], [{"track": "Ring", "cls": "street", "class": "Everyday cars", "time": "1:01.000",
                                               "pos": 1, "of": 1, "car": "covet"}])


class Discord(Base):
    def embed(self, cls):
        return D.discord_leaderboard_embed(self.inst, "laps", cls)

    def test_the_class_option(self):
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\n")
        plain = D.discord_leaderboard_embed(self.inst, "laps")
        self.assertEqual(self.embed(""), plain, "no class: the 1.19 board")
        self.assertEqual(self.embed("street")["description"], "Car classes are turned off on this server.")
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61234\tetk800\t1\nring1\tstreet\tB_b*\t62000\tcovet\t1\n"
                                    "hill1\tstreet\tCid\t30000\tcovet\t1\nhill1\tstreet\tDan\t31000\tcovet\t1\n"
                                    "hill1\tstreet\tEve\t32000\tcovet\t1\nring1\tsport\tZed\t1\tbx\t1\n")
        self.classes_on("class=sport\toff\tx\nclass=spec\ton\tSpec_Car\n")
        for bad in ("<@everyone>", "sport", "nope", "x" * 12, "../etc"):
            d = self.embed(bad)["description"]
            self.assertEqual(d, "No class called that. Classes: street, super, classic, offroad, heavy, open, spec.", bad)
        e = self.embed("street")
        self.assertEqual(e["title"], "Lap records - Everyday cars")
        lines = e["description"].splitlines()
        self.assertEqual(lines[0], "**Hill: climb**", "the board with the most drivers first")
        self.assertEqual(len(lines), 1 + 3 + 1 + 2)
        self.assertIn("B\\_b\\*", e["description"])
        self.assertEqual(self.embed("spec")["description"], "Nothing here yet - go set some records!")
        self.assertEqual(self.embed("spec")["title"], "Lap records - Spec\\_Car")
        self.assertEqual(D.I().id, "main")

    def test_the_command_always_has_the_option(self):
        cmds = D.DiscordBot.commands(mock.Mock())
        lb = next(c for c in cmds if c["name"] == "leaderboard")
        names = [o["name"] for o in lb["options"]]
        self.assertEqual(names[:2], ["what", "class"])
        opt = lb["options"][1]
        self.assertEqual((opt["type"], opt["required"], opt["max_length"]), (3, False, 12))
        self.assertTrue(lb["options"][0]["required"])

    def test_the_option_reaches_the_board(self):
        calls, seen = [], []
        bot = mock.Mock()
        bot.app.settings = {"discord_bot_guild": "g1"}
        bot.app_id = "a1"
        with mock.patch.object(D, "discord_api", lambda *a, **kw: calls.append((a, kw))), \
                mock.patch.object(D, "discord_leaderboard_embed", lambda inst, what, cls="": seen.append((what, cls)) or {"title": "x"}):
            for opts in ([{"name": "what", "value": "laps"}, {"name": "class", "value": "  STREET  "}],
                         [{"name": "what", "value": "drift"}, {"name": "class", "value": "street"}],
                         [{"name": "what", "value": "laps"}, {"name": "class", "value": "a" * 40}],
                         [{"name": "what", "value": "laps"}]):
                D.DiscordBot.on_interaction(bot, {"type": 2, "id": "1", "token": "t", "guild_id": "g1",
                                                  "data": {"name": "leaderboard", "options": opts}, "member": {"user": {"id": "5"}}})
        self.assertEqual(seen, [("laps", "street"), ("drift", ""), ("laps", "a" * 12), ("laps", "")])


class WithThePlugin(unittest.TestCase):
    """The dashboard writes classes.txt and classlaps.tsv, the real plugin drives one lap, and the dashboard reads
    the new row back (and the old rows are still there)."""

    NAME = "Spec " + "\u65e5" * 19          # 24 characters, 62 bytes in UTF-8

    BODY = r'''
local L = esTestLap
local ROUTE = { { -20, 0 }, { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 },
                { 150, 150 }, { 60, 60 }, { 5, -5 }, { -30, -10 } }
local cpos, ctim = {}, {}
MP.GetPositionRaw = function(pid) local p = cpos[pid] if not p then return nil end return { pos = { p[1], p[2], 0 }, tim = ctim[pid] } end
MP.GetPlayerVehicles = function(pid) if pid == 3 then return { [0] = '{"jbm":"covet","vcf":{}}' } end return {} end
L.read = -1000 esLapTick()
eq(L.cls.on, true, "classes.txt from the dashboard")
eq(L.cls.car.covet, "spec", "the owner's move")
eq(L.cls.byId.sport, nil, "a class switched off")
eq(L.cls.byId.spec.name, esTestName, "an own class name of 24 characters (62 bytes) reaches the game whole")
for i, p in ipairs(ROUTE) do cpos[3], ctim[3] = p, 1000 + i * 2.5 esLapTick() end
cpos[3] = nil esLapTick()
assert(to(-1):find("Boss: ", 1, true), "no lap: " .. to(-1) .. " / " .. to(3))
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-classes-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        with mock.patch.object(D, "laps_file", lambda name: os.path.join(data, name)):
            with open(os.path.join(data, "tracks.tsv"), "w", newline="") as f:
                f.write(RING)
            cfg = D.read_classes_cfg()
            cfg["on"] = True
            cfg["classes"][1]["on"] = False
            cfg["classes"].append({"id": "spec", "name": self.NAME, "builtin": False, "on": True})
            cfg["over"] = {"covet": "spec"}
            D.write_classes_cfg(cfg)
            self.assertEqual(D.read_classes_cfg()["classes"][-1]["name"], self.NAME)
            with D._CLASS_LOCK:
                D.write_classlaps({"ring1": {"spec": [{"name": "Ann", "ms": 999999, "car": "covet", "t": 1}],
                                             "sport": [{"name": "Off", "ms": 5000, "car": "bx", "t": 1}]}})
            script = os.path.join(d, "classes_test.lua")
            with open(script, "w", encoding="utf-8") as f:
                f.write(SP.PRELUDE % ("esTestName = %s\n" % json.dumps(self.NAME, ensure_ascii=False) + self.BODY))
            r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("SEC-OK", r.stdout)
            cb = D.read_classlaps()
            self.assertEqual([(x["name"], x["car"]) for x in cb["ring1"]["spec"]], [("Boss", "covet"), ("Ann", "covet")])
            self.assertEqual([x["name"] for x in cb["ring1"]["sport"]], ["Off"], "the rows of a class that is off stay")
            self.assertEqual([x["name"] for x in D.read_laptimes()["ring1"]], ["Boss"], "the All cars board too")

class ReviewFixes(Base):
    """What the WP2 review found: the dashboard must read classlaps.tsv and classes.txt the way the plugin does,
    or a write from the dashboard drops rows the game keeps (and the other way round)."""

    KELVIN = "\u212aelly"                   # "Kelly" spelt with the Kelvin sign: Python's lower() gives "kelly", Lua's doesn't

    def test_classlaps_is_read_like_the_plugin_reads_it(self):
        self.write("tracks.tsv", RING)
        self.write("classlaps.tsv", "".join([
            "ring1\tsport\tKelly\t60000\tbx\t1\n",
            "ring1\tsport\t%s\t50000\tbx\t1\n" % self.KELVIN,          # another player for the game: kept apart
            "ring1\tsport\tLine\u2028Sep\t61000\tbx\t1\n",             # splitlines() would cut this row in two
            "ring1\tsport\tNel\u0085X\t62000\tbx\t1\n",
            "ring1\tsport\tArabic\t\u0663\u0663\u0663\tbx\t1\n",         # not digits for the plugin (%d is 0-9)
            "ring 1\tsport\tSpace\t1000\tbx\t1\n", "../x\tsport\tDots\t1000\tbx\t1\n",    # not a track id for the plugin
        ]))
        cb = D.read_classlaps()
        self.assertEqual([r["name"] for r in cb["ring1"]["sport"]], [self.KELVIN, "Kelly", "Line\u2028Sep", "Nel\u0085X"])
        self.assertEqual(set(cb), {"ring1"})
        with D._CLASS_LOCK:
            D.write_classlaps(cb)
        self.assertEqual(len(D.read_classlaps()["ring1"]["sport"]), 4, "a write from the dashboard keeps every row the game keeps")

    def test_the_read_cap_counts_bytes(self):
        row = "ring1\tsport\t\u00c1d\u00e1m%07d\t%d\tcovet\t1\n"       # 2 bytes for each of the two accented letters
        text = "".join(row % (i, 600000 + i) for i in range(105000))
        size = len((row % (0, 600000)).encode("utf-8"))
        self.assertGreater(len(text.encode("utf-8")), D.CLASSLAPS_READ)
        self.assertLess(len(text), D.CLASSLAPS_READ, "fewer characters than the cap, more bytes")
        self.write("classlaps.tsv", text)
        self.assertEqual(len(D.read_classlaps()["ring1"]["sport"]), D.CLASSLAPS_READ // size, "the plugin's 4 MB: bytes, cut at a line")

    def test_a_look_alike_never_lends_its_times(self):
        self.write("tracks.tsv", RING)
        self.classes_on()
        cb = {"ring1": {"street": [{"name": self.KELVIN, "ms": 50000, "car": "covet", "t": 1}]}}
        got = D.class_laps_by_player({"kelly"}, D.read_classes_cfg(), cb, D.read_tracks())
        self.assertEqual(got, {})
        self.write("classlaps.tsv", "ring1\tstreet\t%s\t50000\tcovet\t1\nring1\tstreet\tKelly\t60000\tcovet\t1\n" % self.KELVIN)
        self.assertEqual([(x["pos"], x["of"]) for x in D.player_profile("Kelly")["class_laps"]], [(2, 2)])

    def test_classes_txt_is_read_like_the_plugin_reads_it(self):
        self.write("classes.txt", "mode=on \t\r\nrev=\u0661\u0662\nclass=spec\ton\tA\u2028B\nover=covet\tspec\n")
        cfg = D.read_classes_cfg()
        self.assertEqual((cfg["on"], cfg["rev"], cfg["classes"][-1]["name"], cfg["over"]), (True, "", "A\u2028B", {"covet": "spec"}))
        for line, on in (("mode=on", True), ("mode=on x", True), ("mode= on", False), ("mode=onx", False), ("mode=ON", False)):
            self.write("classes.txt", line + "\n")
            self.assertEqual(D.read_classes_cfg()["on"], on, line)

    def test_an_unreadable_classes_txt_is_never_overwritten(self):
        self.write("tracks.tsv", RING)
        self.classes_on("class=spec\ton\tSpec\nover=covet\tspec\n")
        before = self.read("classes.txt")
        real = D.open_shared

        def deny(path, mode="r"):
            if path.endswith("classes.txt"):
                raise PermissionError("locked")
            return real(path, mode)
        with mock.patch.object(D, "open_shared", deny), D._CLASS_LOCK:
            D.write_classlaps({"ring1": {"spec": [{"name": "Ann", "ms": 1, "car": "covet", "t": 1}]}})
        self.assertEqual(self.read("classes.txt"), before, "not replaced by the defaults (classes off, no own class)")

    def test_fill_keeps_one_row_per_player(self):
        self.classes_on()
        times = {"ring1": [{"name": "Ann", "ms": 2000, "car": "covet", "t": 1}, {"name": "ann", "ms": 1000, "car": "covet", "t": 1},
                           {"name": "Kelly", "ms": 3000, "car": "covet", "t": 1}, {"name": self.KELVIN, "ms": 4000, "car": "covet", "t": 1}]}
        cb, n = D.classes_fill(times, D.read_classes_cfg(), {"ring1"})
        self.assertEqual([(r["name"], r["ms"]) for r in cb["ring1"]["street"]], [("ann", 1000), ("Kelly", 3000), (self.KELVIN, 4000)])
        self.assertEqual(n, 3)

    def test_class_names(self):
        for raw, clean in (("  Spec\u200b Covet ", "Spec Covet"), ("A\u2028B\u0085C", "A B C"), ("\u200e\u200f", ""), ("Mods  2", "Mods 2")):
            self.assertEqual(D.class_name_clean(raw), clean, raw)
        key = D.class_name_key
        for a, b in (("Track", "\uff34\uff32\uff21\uff23\uff2b"), ("Sports cars", "SPORTS\u200b  CARS"), ("all cars", "All\u00a0cars"),
                     ("Strasse", "STRASSE")):
            self.assertEqual(key(a), key(b), (a, b))

    def test_the_plugin_keeps_a_whole_own_class_name(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('nm = nm:gsub("%c", ""):sub(1, 96)', src, "24 characters can be 96 bytes")

    def test_an_own_class_switched_off_stays_off(self):
        cfg = D.read_classes_cfg()
        cfg["classes"] += [{"id": "spec", "name": "Spec", "builtin": False, "on": False},
                           {"id": "kart", "name": "Karts", "builtin": False, "on": True}]
        D.write_classes_cfg(cfg)
        self.assertIn("class=spec\toff\tSpec\nclass=kart\ton\tKarts\n", self.read("classes.txt"))
        self.assertEqual([(c["id"], c["on"]) for c in D.read_classes_cfg()["classes"][-2:]], [("spec", False), ("kart", True)])


class FinalPass(Base):
    """What the last review of 1.20 found."""

    ROWS = "hill1\tstreet\tAnn\t3000\tcovet\t1\nring1\tstreet\tAnn\t61234\tetk800\t1\n"

    def test_reading_the_boards_for_a_change(self):
        self.assertIs(D.classlaps_for_change(), False, "no file: car classes were never used")
        self.write("classlaps.tsv", "")
        self.assertEqual(D.classlaps_for_change(), {})
        self.write("classlaps.tsv", self.ROWS)
        self.assertEqual(D.classlaps_for_change(), D.read_classlaps())
        self.assertEqual(sorted(D.classlaps_for_change()), ["hill1", "ring1"])

    def test_the_moment_the_plugin_puts_a_new_file_in_place(self):
        # Windows: the old file is removed, then the .tmp is renamed. "No file" in between is not "no times".
        self.write("classlaps.tsv.tmp", self.ROWS)
        t = threading.Timer(0.15, os.replace, (self.stats("classlaps.tsv.tmp"), self.stats("classlaps.tsv")))
        t.start()
        self.addCleanup(t.join)
        got = D.classlaps_for_change()
        t.join()
        self.assertEqual(sorted(got or {}), ["hill1", "ring1"], "read as empty while the new file was on its way")
        # a .tmp nobody renames is a leftover: after about a second there is no file, as before
        os.remove(self.stats("classlaps.tsv"))
        self.write("classlaps.tsv.tmp", self.ROWS)
        naps = []
        with mock.patch.object(D.time, "sleep", naps.append):
            self.assertIs(D.classlaps_for_change(), False)
        self.assertGreaterEqual(sum(naps), 0.9)
        self.assertLessEqual(sum(naps), 2)

    def test_the_file_appears_between_the_two_looks(self):
        # missing at the read, and the rename is done before the look at the .tmp: the file is read again
        self.write("classlaps.tsv", self.ROWS)
        real, calls = D._class_file, []

        def first_missing(name, cap, missing=""):
            calls.append(name)
            return missing if len(calls) == 1 else real(name, cap, missing)
        with mock.patch.object(D, "_class_file", first_missing), mock.patch.object(D.time, "sleep", lambda s: None):
            self.assertEqual(sorted(D.classlaps_for_change()), ["hill1", "ring1"])
        self.assertEqual(len(calls), 2)

    def test_a_file_that_cant_be_read_is_not_an_empty_one(self):
        self.write("classlaps.tsv", self.ROWS)
        real = D.open_shared

        def deny(path, mode="r"):
            if path.endswith("classlaps.tsv"):
                raise PermissionError("locked")
            return real(path, mode)
        with mock.patch.object(D, "open_shared", deny), mock.patch.object(D.time, "sleep", lambda s: None):
            self.assertIsNone(D.classlaps_for_change())
            self.assertEqual(D.read_classlaps(), {}, "for showing: no times")
        self.assertEqual(self.read("classlaps.tsv"), self.ROWS)

    def test_the_plugin_replaces_the_file_in_one_step(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        fn = src[src.index("function lap.writeCBest()"):src.index("function lap.modelClass(")]
        self.assertLess(fn.index('if os.rename(lap.F.cbest .. ".tmp", lap.F.cbest) then return end'), fn.index("os.remove(lap.F.cbest)"),
                        "rename first: where it can replace the file, the dashboard never finds it missing")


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

    def test_roles(self):
        view, mod = self.user("clsview", "viewer"), self.user("clsmod", "moderator")
        st, d, _ = view.call("/api/laps/classes")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["on"], d["over"], d["can_fill"]), (False, {}, False))
        self.assertEqual([c["id"] for c in d["classes"]], BUILTIN_IDS)
        self.assertIn({"jbm": "covet", "cls": "street", "base": "street"}, d["stock"])
        for who in (view, mod):
            self.assertEqual(who.call("/api/laps/classes", body())[0], 403)
        self.assertIsNone(self.read("classes.txt"))
        nocsrf = harness.Client(self.base)
        nocsrf.login()
        nocsrf.csrf = ""
        self.assertEqual(nocsrf.call("/api/laps/classes", body())[0], 403)
        self.assertIsNone(self.read("classes.txt"))
        # a custom role: config may, players may not
        rids = []
        for perms in (["config"], ["players"]):
            st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Cls " + perms[0], "perms": perms})
            self.assertEqual(st, 200, r)
            rids.append(r["id"])
        cfgc, plc = self.user("clsconfig", rids[0]), self.user("clsplayers", rids[1])
        self.assertEqual(plc.call("/api/laps/classes", body())[0], 403)
        st, r, _ = cfgc.call("/api/laps/classes", body())
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds."), r)
        self.assertTrue(self.read("classes.txt").startswith("mode=on\n"))
        acts = [a for a in D.read_activity(20) if a.get("who") == "clsconfig"]
        self.assertEqual(acts[0]["action"], "Car classes: save")
        for rid in rids:
            self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": rid})

    def test_save(self):
        st, r, _ = self.owner.call("/api/laps/classes", body(on=False))
        self.assertEqual((st, r.get("note")), (200, "Saved - car classes are off."))
        self.assertTrue(self.read("classes.txt").startswith("mode=off\n"))
        classes = [{"id": c, "on": c != "sport"} for c in BUILTIN_IDS] + [{"id": "spec", "name": " Spec\tCovet ", "on": True}]
        st, r, _ = self.owner.call("/api/laps/classes", body(classes=classes, over={"Covet": "spec", "my_mod": "super"}))
        self.assertEqual(st, 200, r)
        d = self.owner.call("/api/laps/classes")[1]
        self.assertEqual(d["over"], {"covet": "spec", "my_mod": "super"})
        self.assertEqual(d["classes"][-1], {"id": "spec", "name": "Spec Covet", "builtin": False, "on": True})
        self.assertFalse(next(c for c in d["classes"] if c["id"] == "sport")["on"])
        # "base" is the built-in class: the card's "back to its own class" needs it when a car was moved or its class is off
        self.assertIn({"jbm": "covet", "cls": "spec", "base": "street"}, d["stock"])
        self.assertIn({"jbm": "sunburst2", "cls": "open", "base": "sport"}, d["stock"])
        self.assertEqual({tuple(sorted(r)) for r in d["stock"]}, {("base", "cls", "jbm")})
        before = self.read("classes.txt")
        own = lambda *x: [{"id": c, "on": True} for c in BUILTIN_IDS] + list(x)
        for bad, err in [
            ({"action": "nope"}, "Unknown action"),
            (body(classes=own({"id": "spec", "name": ""})), "Give the class a name"),
            (body(classes=own({"id": "Spec", "name": "X"})), "That class id is taken or not allowed"),
            (body(classes=own({"id": "all", "name": "X"})), "That class id is taken or not allowed"),
            (body(classes=own({"id": "x", "name": "X"})), "That class id is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "A"}, {"id": "spec", "name": "B"})), "That class id is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "supercars"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "Track"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "all cars"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "aa", "name": "Same"}, {"id": "bb", "name": "same"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "X" * 25})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "\uff34rack"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "Track\u200b"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "Sports  Cars"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "aa", "name": "Same"}, {"id": "bb", "name": "S\u200bame"})), "That class name is taken or not allowed"),
            (body(classes=own({"id": "spec", "name": "\u200b\u2060"})), "Give the class a name"),
            (body(classes=own(*[{"id": "own%d" % i, "name": "Own %d" % i} for i in range(6)])), "Too many classes - 5 of your own at most"),
            (body(over={"car%d" % i: "sport" for i in range(501)}), "Too many cars moved - 500 at most"),
            (body(over={"covet": "nope"}), "Unknown class"),
            (body(over={"bad name": "sport"}), "Unknown class"),
            (body(over=["covet"]), "Unknown class"),
            (body(classes=[{"id": c, "on": True} for c in BUILTIN_IDS if c != "heavy"]), "Unknown class"),
            (body(classes="street"), "Unknown class"),
            (body(on="yes"), "Unknown action"),
        ]:
            st, r, _ = self.owner.call("/api/laps/classes", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("classes.txt"), before)
        # Open can't be switched off; built-in names sent by the page are ignored
        classes = [{"id": c, "on": False, "name": "Mine"} for c in BUILTIN_IDS]
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes))[0], 200)
        cfg = D.read_classes_cfg()
        self.assertEqual([c["id"] for c in cfg["classes"] if c["on"]], ["open"])
        self.assertEqual(cfg["classes"][0]["name"], "Everyday cars")

    def test_removing_an_own_class_removes_its_times(self):
        self.write("tracks.tsv", RING)
        classes = [{"id": c, "on": True} for c in BUILTIN_IDS] + [{"id": "spec", "name": "Spec", "on": True}]
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes, over={"covet": "spec"}))[0], 200)
        self.write("classlaps.tsv", "ring1\tspec\tAnn\t1000\tcovet\t1\nring1\tstreet\tBob\t2000\tcovet\t1\nring1\tzzz\tZed\t3\tx\t1\n")
        rev = D.read_classes_cfg()["rev"]
        self.assertEqual(self.owner.call("/api/laps/classes", body())[0], 200)
        self.assertEqual(self.read("classlaps.tsv"), "ring1\tstreet\tBob\t2000\tcovet\t1\nring1\tzzz\tZed\t3\tx\t1\n")
        self.assertEqual(D.read_classes_cfg()["over"], {})
        self.assertGreater(int(D.read_classes_cfg()["rev"]), int(rev))
        # a save that leaves "over" out keeps the moved cars, minus those of a class it removes
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes, over={"covet": "spec", "bolide": "sport"}))[0], 200)
        b = body()
        del b["over"]
        st, r, _ = self.owner.call("/api/laps/classes", b)
        self.assertEqual(st, 200, r)
        self.assertEqual(D.read_classes_cfg()["over"], {"bolide": "sport"})
        classes[-1]["name"] = "Spec\u2028Covet\u200b"
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes))[0], 200)
        self.assertIn("class=spec\ton\tSpec Covet\n", self.read("classes.txt"))

    def test_fill(self):
        self.write("tracks.tsv", RING)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\nring1\tguest77\t1000\tbolide\t1\n")
        self.assertEqual(self.owner.call("/api/laps/classes", {"action": "fill"})[1].get("error"), "The class boards already have times.")
        self.assertEqual(self.owner.call("/api/laps/classes", body())[0], 200)
        self.assertTrue(self.owner.call("/api/laps/classes")[1]["can_fill"])
        st, r, _ = self.owner.call("/api/laps/classes", {"action": "fill"})
        self.assertEqual((st, r.get("note")), (200, "Copied 1 time into the classes."))
        self.assertEqual(self.read("classlaps.tsv"), "ring1\tstreet\tAnn\t61234\tetk800\t1\n")
        self.assertFalse(self.owner.call("/api/laps/classes")[1]["can_fill"])
        st, r, _ = self.owner.call("/api/laps/classes", {"action": "fill"})
        self.assertEqual((st, r.get("error")), (400, "The class boards already have times."))
        self.assertEqual(self.read("classlaps.tsv"), "ring1\tstreet\tAnn\t61234\tetk800\t1\n")

    def test_the_laps_route(self):
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\nring1\t Bob\t62000\tcovet\t1\nhill1\tAnn\t3000\tcovet\t1\n")
        d = self.owner.call("/api/laps")[1]
        self.assertEqual(d["classes"], {"on": False, "list": []})
        self.assertNotIn("classes", d["tracks"][0])
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61234\tetk800\t1\nring1\tstreet\t Bob\t62000\tcovet\t1\n"
                                    "hill1\tstreet\tAnn\t3000\tcovet\t1\nhill1\tsport\tAnn\t2000\tbx\t1\n")
        self.classes_on("class=heavy\toff\tx\n")
        d = self.owner.call("/api/laps")[1]
        self.assertEqual(d["classes"]["on"], True)
        self.assertEqual([c["id"] for c in d["classes"]["list"]], ["street", "sport", "super", "classic", "offroad", "open"])
        ring = next(t for t in d["tracks"] if t["id"] == "ring1")
        self.assertEqual([(c["id"], c["drivers"]) for c in ring["classes"]], [("street", 2)])
        # remove a time from one class board only: laptimes.tsv is not touched
        lt = self.read("laptimes.tsv")
        st, r, _ = self.owner.call("/api/laps", {"action": "remove_time", "id": "ring1", "name": " bob", "cls": "street"})
        self.assertEqual((st, r.get("note")), (200, "Time removed."))
        self.assertEqual(self.read("laptimes.tsv"), lt)
        self.assertNotIn(" Bob", self.read("classlaps.tsv"), "a name with a space at the start can be removed")
        for bad in ("Street", "../x", 5, ""):
            st, r, _ = self.owner.call("/api/laps", {"action": "remove_time", "id": "ring1", "name": "Ann", "cls": bad})
            self.assertEqual((st, r.get("error")), (400, "Unknown class"), bad)
        # without a class: from every board of that track
        self.assertEqual(self.owner.call("/api/laps", {"action": "remove_time", "id": "hill1", "name": "ANN"})[0], 200)
        self.assertNotIn("hill1", self.read("laptimes.tsv"))
        self.assertNotIn("hill1", self.read("classlaps.tsv"))
        self.assertIn("ring1\tstreet\tAnn", self.read("classlaps.tsv"))
        # clear and delete empty the class boards of that track too, and give classes.txt a new rev
        rev = D.read_classes_cfg()["rev"]
        self.assertEqual(self.owner.call("/api/laps", {"action": "clear", "id": "ring1"})[0], 200)
        self.assertEqual(self.read("classlaps.tsv"), "")
        self.assertNotEqual(D.read_classes_cfg()["rev"], rev)
        self.write("classlaps.tsv", "hill1\tstreet\tAnn\t3000\tcovet\t1\nring1\tstreet\tAnn\t3000\tcovet\t1\n")
        self.assertEqual(self.owner.call("/api/laps", {"action": "delete", "id": "hill1"})[0], 200)
        self.assertEqual(self.read("classlaps.tsv"), "ring1\tstreet\tAnn\t3000\tcovet\t1\n")

    def test_a_plugin_write_in_progress_never_empties_the_boards(self):
        """(final pass) On Windows the plugin removes classlaps.tsv and then renames its .tmp into place. A Clear in
        that moment read "no times" and wrote that back: every track's class boards were gone."""
        boards = "hill1\tstreet\tAnn\t3000\tcovet\t1\nring1\tstreet\tAnn\t61234\tetk800\t1\nring1\tstreet\tBob\t62000\tcovet\t1\n"
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\nhill1\tAnn\t3000\tcovet\t1\n")
        self.classes_on()

        def gap():
            self.write("classlaps.tsv.tmp", boards)
            if os.path.exists(self.stats("classlaps.tsv")):
                os.remove(self.stats("classlaps.tsv"))
            t = threading.Timer(0.2, os.replace, (self.stats("classlaps.tsv.tmp"), self.stats("classlaps.tsv")))
            t.start()
            self.addCleanup(t.join)
            return t
        t = gap()
        st, r, _ = self.owner.call("/api/laps", {"action": "clear", "id": "ring1"})
        t.join()
        self.assertEqual((st, r.get("note")), (200, "Times cleared - the next lap is a new record."), r)
        self.assertEqual(self.read("classlaps.tsv"), "hill1\tstreet\tAnn\t3000\tcovet\t1\n", "only that track's boards go")
        t = gap()
        st, r, _ = self.owner.call("/api/laps", {"action": "remove_time", "id": "ring1", "name": "bob", "cls": "street"})
        t.join()
        self.assertEqual(st, 200, r)
        self.assertEqual(self.read("classlaps.tsv"), boards.replace("ring1\tstreet\tBob\t62000\tcovet\t1\n", ""))
        t = gap()
        self.assertFalse(self.owner.call("/api/laps/classes")[1]["can_fill"], "the boards have times")
        t.join()
        t = gap()
        st, r, _ = self.owner.call("/api/laps/classes", {"action": "fill"})
        t.join()
        self.assertEqual((st, r.get("error")), (400, "The class boards already have times."))
        self.assertEqual(self.read("classlaps.tsv"), boards, "Fill wrote the old times over the boards")
        classes = [{"id": c, "on": True} for c in BUILTIN_IDS] + [{"id": "spec", "name": "Spec", "on": True}]
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes))[0], 200)
        t = gap()
        st, r, _ = self.owner.call("/api/laps/classes", body())           # the own class goes: its times are taken out
        t.join()
        self.assertEqual(st, 200, r)
        self.assertEqual(self.read("classlaps.tsv"), boards)

    def test_class_times_that_cant_be_read_stop_the_change(self):
        """(final pass) A classlaps.tsv that is there but can't be opened was read as "no times" and written back empty."""
        boards = "hill1\tstreet\tAnn\t3000\tcovet\t1\nring1\tspec\tAnn\t61234\tcovet\t1\n"
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tcovet\t1\nhill1\tAnn\t3000\tcovet\t1\n")
        classes = [{"id": c, "on": True} for c in BUILTIN_IDS] + [{"id": "spec", "name": "Spec", "on": True}]
        self.assertEqual(self.owner.call("/api/laps/classes", body(classes=classes))[0], 200)
        self.write("classlaps.tsv", boards)
        keep = {n: self.read(n) for n in ("classlaps.tsv", "laptimes.tsv", "tracks.tsv", "classes.txt")}
        real = D.open_shared

        def deny(path, mode="r"):
            if path.endswith("classlaps.tsv") and "r" in mode:
                raise PermissionError("locked")
            return real(path, mode)
        busy = "Couldn't read the class times - try again in a moment."
        with mock.patch.object(D, "open_shared", deny), mock.patch.object(D.time, "sleep", lambda s: None):
            for path, b in (("/api/laps", {"action": "clear", "id": "ring1"}), ("/api/laps", {"action": "delete", "id": "hill1"}),
                            ("/api/laps", {"action": "remove_time", "id": "ring1", "name": "Ann"}),
                            ("/api/laps", {"action": "remove_time", "id": "ring1", "name": "Ann", "cls": "spec"}),
                            ("/api/laps/classes", {"action": "fill"}), ("/api/laps/classes", body())):
                st, r, _ = self.owner.call(path, b)
                self.assertEqual((st, r.get("error")), (503, busy), b)
                self.assertEqual({n: self.read(n) for n in keep}, keep, "something was changed: %r" % (b,))
            self.assertFalse(self.owner.call("/api/laps/classes")[1]["can_fill"])
            # a rename doesn't touch the class times: it still works
            self.assertEqual(self.owner.call("/api/laps", {"action": "rename", "id": "ring1", "name": "Ring 2"})[0], 200)
        self.assertEqual(self.owner.call("/api/laps", {"action": "clear", "id": "ring1"})[0], 200)
        self.assertEqual(self.read("classlaps.tsv"), "hill1\tstreet\tAnn\t3000\tcovet\t1\n")

    def test_no_class_file_is_made_while_unused(self):
        self.write("tracks.tsv", RING + HILL)
        self.write("laptimes.tsv", "ring1\tAnn\t61234\tetk800\t1\n")
        for b in ({"action": "remove_time", "id": "ring1", "name": "Ann"}, {"action": "clear", "id": "ring1"},
                  {"action": "remove_time", "id": "ring1", "name": "Ann", "cls": "street"}, {"action": "delete", "id": "hill1"}):
            self.assertEqual(self.owner.call("/api/laps", b)[0], 200, b)
        self.assertIsNone(self.read("classlaps.tsv"))
        self.assertIsNone(self.read("classes.txt"))


class PublicPage(Base):
    """WP3 (spec 7.5): the "Best lap times by class" table on a player's public page, only while classes are on.
    A built-in class name goes through the page's translation; an owner's own name is only ever escaped."""

    def setUp(self):
        super().setUp()
        t = D.now()
        self.write("events.log", json.dumps({"t": t - 7200, "ev": "join", "id": 1, "name": "Ann", "ip": "10.0.0.1"}) + "\n" +
                   json.dumps({"t": t - 3600, "ev": "leave", "id": 1, "name": "Ann"}) + "\n")
        self.write("profiles.tsv", "ann\tAnn\tannaa23456\ton\t%d\n" % (t - 100))
        old = self.inst.meta.get("profiles")
        self.addCleanup(lambda: D.set_server_meta("main", profiles=old))
        D.set_server_meta("main", profiles={"on": True, "board": False, "time": False, "hidden": []})
        D._PROFILE_CACHE.clear()
        self.addCleanup(D._PROFILE_CACHE.clear)
        self.write("tracks.tsv", RING + HILL)
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61000\tcovet\t1\nhill1\tspec\tAnn\t30000\t<b>pickup</b>\t1\n")

    def page(self, lang="en"):
        D._PROFILE_CACHE.clear()
        card = D.public_profiles(self.inst)["by_slug"]["annaa23456"]
        return card, D.render_player_page(card, self.inst, lang)

    def test_only_while_classes_are_on(self):
        card, html_ = self.page()
        self.assertEqual(card["class_laps"], [])
        self.assertNotIn("Best lap times by class", html_)
        self.classes_on("class=spec\ton\tSpec <i>Co</i> & \"x\"\n")
        card, html_ = self.page()
        self.assertEqual(len(card["class_laps"]), 2)
        self.assertIn("<h2>Best lap times by class</h2>", html_)
        sec = html_[html_.index("Best lap times by class"):]
        sec = sec[:sec.index("</section>")]
        self.assertIn("<th>Track</th><th>Class</th><th>Time</th><th>Place</th><th>Car</th>", sec)
        self.assertIn("<td>Everyday cars</td>", sec)                       # a built-in name, through T()
        self.assertIn("<bdi>Spec &lt;i&gt;Co&lt;/i&gt; &amp; &quot;x&quot;</bdi>", sec)     # an own name: escaped
        self.assertNotIn("<i>", sec)
        self.assertNotIn("<b>pickup", sec)
        self.assertIn("&lt;b&gt;pickup&lt;/b&gt;", sec)
        self.assertIn('<span class="num">1:01.000</span>', sec)

    def test_built_in_names_are_translated_and_own_names_are_not(self):
        # a built-in name goes through pt() (the "public" section); an own class called like a built-in one's
        # translation stays as written - pt() is never asked about it
        self.classes_on("class=spec\ton\tSupercars2\n")
        with mock.patch.object(D, "pt", side_effect=lambda lang, key, *a: ("T:" + key.format(*a)) if lang == "xx" else key.format(*a)):
            _, html_ = self.page("xx")
        self.assertIn("T:Best lap times by class", html_)
        self.assertIn("<td>T:Everyday cars</td>", html_)
        self.assertIn("<bdi>Supercars2</bdi>", html_)
        self.assertNotIn("T:Supercars2", html_)
        for k in ("Best lap times by class", "Class") + tuple(n for _, n in D.CLASS_BUILTIN):
            self.assertIn(k, D.PUBLIC_KEYS, k)


class Page(Base):
    """WP3 (spec 7.1-7.4): the class buttons on the Lap times card, the Car classes card, the profile's "By class"
    list and history line, HOWTO, search and prefetch (dashboard/ui/src, built into webui.html). The card sends
    what post_laps_classes reads and reads what get_laps_classes sends. No HTTP, so this runs on Windows too."""
    UI = os.path.join(harness.ROOT, "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def part(self, text, start, end):
        return text[text.index(start):text.index(end, text.index(start))]

    def card(self):
        return self.part(self.src("extras.jsx"), "/* ================================================================== car classes",
                         "/* ================================================================== player profiles */")

    def laptimes(self):
        return self.part(self.src("extras.jsx"), "export function LapTimes(", "/* ================================================================== car classes")

    def answer(self, name):
        h = D.Handler.__new__(D.Handler)
        out = {}
        h.send = lambda code, d: out.update(code=code, d=d)
        getattr(D.Handler, name)(h, {})
        self.assertEqual(out["code"], 200)
        return out["d"]

    def test_class_names_and_rules_match_the_dashboard(self):
        import re
        card = self.card()
        names = dict(re.findall(r'(\w+): "([^"]+)"', self.part(card, "export const CLASS_NAMES = {", "};")))
        self.assertEqual(names, dict(D.CLASS_BUILTIN))
        self.assertEqual(list(names), [c for c, _ in D.CLASS_BUILTIN], "the built-in order")
        self.assertIn("const CLASS_ID_RE = /^%s$/;" % D.CLASS_ID_RE.pattern, card)
        reserved = re.search(r"const CLASS_RESERVED = \[([^\]]*)\];", card).group(1)
        self.assertEqual(set(re.findall(r'"(\w+)"', reserved)), D.CLASS_RESERVED)
        self.assertIn("const CLASS_MAX_OWN = %d, CLASS_MAX_OVER = %d;" % (D.CLASS_MAX_OWN, D.CLASS_MAX_OVER), card)
        # an own class's name is never translated: data-notr; a built-in one is (no data-notr)
        self.assertIn("export const ClassName = ({ id, name }) => CLASS_NAMES[id] ? <span>{CLASS_NAMES[id]}</span> : <span data-notr>{name}</span>;", card)

    def test_the_card_sends_what_the_server_reads(self):
        card = self.card()
        self.assertIn('useLoad("/api/laps/classes")', card)
        self.assertIn('const body = { action: "save", on: chk("cc_on"), classes: classes.map(c => ({ id: c.id, name: c.name, on: c.on })), over };', card)
        self.assertIn('L.api("/api/laps/classes", { json: body })', card)
        self.assertIn('L.api("/api/laps/classes", { json: { action: "fill" } })', card)
        self.assertIn('<Toggle id="cc_on" on={d.on}', card)
        # removing a saved class asks first, and its moved cars go with it (the server refuses a move to a class that's gone)
        # 1.26: the dashboard's own dialog, red because the times go
        self.assertIn("if (d.classes.some(x => x.id === c.id) && !(await ask({ title: `Remove the class ${c.name}?`, text: \"Its times are deleted.\", ok: \"Remove\", danger: true }))) return;", card)
        self.assertIn("over: Object.fromEntries(Object.entries(over).filter(([, id]) => id !== a))", card)
        # Open has no switch; the other built-ins have one, own classes Rename and Remove
        self.assertIn('c.id === "open" ? null : <label', card)
        self.assertNotIn("dangerouslySetInnerHTML", card)
        # the body is one the server accepts as it is (the same shape, built from the GET answer)
        got = self.answer("get_laps_classes")
        bodyk = {"action": "save", "on": got["on"], "classes": [{"id": c["id"], "name": c["name"], "on": c["on"]} for c in got["classes"]],
                 "over": got["over"]}
        h = D.Handler.__new__(D.Handler)
        out = {}
        h.send = lambda code, d: out.update(code=code, d=d)
        h.fail = lambda code, msg: out.update(code=code, d=msg)
        h.body_json = lambda: bodyk
        D.Handler.post_laps_classes(h, {})
        self.assertEqual(out["code"], 200, out["d"])

    def test_the_card_uses_what_the_server_sends(self):
        card = self.card()
        got = self.answer("get_laps_classes")
        self.assertEqual(set(got), {"on", "classes", "over", "stock", "mods", "can_fill", "plugin"})
        for t in ("d.on", "d.classes", "d.over", "d.stock", "d.mods", "d.can_fill", "d.plugin", "c.base", "c.jbm", "c.mod", "c.name",
                  "c.builtin", "c.on", "c.id"):
            self.assertIn(t, card, t)
        self.assertEqual(set(got["stock"][0]), {"jbm", "cls", "base"})
        self.assertEqual({c["jbm"]: c["base"] for c in got["stock"]}, D.CLASS_STOCK)
        self.assertEqual(set(got["classes"][0]), {"id", "name", "builtin", "on"})
        # the Lap times card: the top-level "classes" and each track's class boards (laps_summary(classes=True))
        lt = self.laptimes()
        laps = self.answer("get_laps")
        self.assertEqual(set(laps["classes"]), {"on", "list"})
        for t in ("d.classes && d.classes.on", "c.drivers", "c.id", "c.name", "r.name", "r.time", "r.car"):
            self.assertIn(t, lt, t)
        board = D.class_boards("x", {"classes": [{"id": "street", "name": "Everyday cars", "on": True}]},
                               {"x": {"street": [{"name": "A", "ms": 1000, "car": "covet", "t": 1}]}})
        self.assertEqual(set(board[0]), {"id", "name", "drivers", "top"})
        # lapBoard (in node) on what GET /api/laps really sends with a class time
        if shutil.which("node"):
            self.write("tracks.tsv", RING)
            self.write("laptimes.tsv", "ring1\tAnn\t60000\tbolide\t1\n")
            self.write("classlaps.tsv", "ring1\tstreet\tBob\t61000\tcovet\t1\n")
            self.classes_on()
            laps = self.answer("get_laps")
            t = next(x for x in laps["tracks"] if x["id"] == "ring1")
            res = self.plain("const t = %s; const b = lapBoard(t, %s, 'street'), a = lapBoard(t, true, null);\n"
                             "out([b.rows.map(r => [r.name, r.time, r.car]), b.removeBody(b.rows[0]), a.rows.map(r => r.name), b.boards.map(c => [c.id, c.drivers])]);"
                             % (json.dumps(t), json.dumps(laps["classes"]["on"])))
            self.assertEqual(res[0], [[["Bob", "1:01.000", "covet"]], {"action": "remove_time", "id": "ring1", "name": "Bob", "cls": "street"},
                                      ["Ann"], [["street", 1]]])

    def test_the_lap_times_buttons(self):
        lt = self.laptimes()
        # one choice per track, kept in LapTimes (Board is drawn anew every time): All cars or a class with times
        self.assertIn("const [pick, setPick] = useState({});", lt)
        self.assertIn("aria-pressed={!sel}", lt)
        self.assertIn("aria-pressed={sel === c}", lt)
        self.assertIn('{"All cars"}', lt)
        # Remove: in a class view only that class (cls), in All cars every board of the track (today's body)
        self.assertIn("const { boards, sel, rows, noClass, clearText, removeTitle, removeBody } = lapBoard(t, classesOn, pick[t.id]);", lt)
        self.assertIn("if (await ask({ title: \"Clear times?\", text: clearText, ok: \"Clear times\", danger: true })) save({ action: \"clear\", id: t.id });", lt)
        self.assertIn("title={removeTitle}", lt)
        self.assertIn("onClick={() => save(removeBody(r))}>Remove</button>", lt)
        self.assertIn("{rows.length ? <table><tbody>{rows.map((r, i) =>", lt)
        self.assertIn('{noClass && <p className="small muted" style={{ padding: "0 14px 6px", margin: 0 }}>{"No class times on this track yet."}</p>}', lt)
        self.assertIn('{boards.length > 0 && <div className="row" role="group"', lt)
        self.assertIn("onClick={() => show(c.id)}>", lt)
        self.assertIn("onClick={() => show(null)}>{\"All cars\"}", lt)

    def plain(self, js):
        """Runs the card's plain logic (extras.jsx, from "plain logic" to "end of the plain logic") in node, then js;
        returns each line js printed with out(...), read as JSON."""
        card = self.card()
        block = card[card.index("// ---- plain logic"):card.index("// ---- end of the plain logic")]
        self.assertNotRegex(block, r"<[A-Za-z/>]", "no JSX in the plain logic")
        code = block.replace("export const ", "const ") + "\nconst out = x => console.log(JSON.stringify(x));\n" + js
        r = subprocess.run([shutil.which("node"), "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [json.loads(x) for x in r.stdout.splitlines()]

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_lap_board_in_node(self):
        """One track's board: what it shows, the Clear question, and what Remove sends, for every view."""
        t = {"id": "ring1", "name": "Ring", "top": [{"name": "Ann", "time": "1:00.000"}],
             "classes": [{"id": "sport", "name": "Sports cars", "drivers": 1, "top": [{"name": "Bob", "time": "1:01.000"}]}]}
        empty = dict(t, classes=[])
        res = self.plain("""
const t = %s, empty = %s;
for (const [tt, on, pick] of [[t, false, "sport"], [t, true, undefined], [t, true, "sport"], [t, true, "gone"], [empty, true, undefined],
                              [Object.assign({}, empty, { top: [] }), true, undefined], [Object.assign({}, t, { classes: undefined }), true, "sport"]]) {
  const b = lapBoard(tt, on, pick);
  out({ boards: b.boards.map(c => c.id), sel: b.sel && b.sel.id, rows: b.rows.map(r => r.name), noClass: b.noClass, clear: b.clearText,
        title: b.removeTitle, remove: b.removeBody({ name: " Bob" }) });
}""" % (json.dumps(t), json.dumps(empty)))
        allb = {"action": "remove_time", "id": "ring1", "name": " Bob"}
        # classes off: the 1.19 board, texts and body, even with a class picked earlier
        self.assertEqual(res[0], {"boards": [], "sel": None, "rows": ["Ann"], "noClass": False, "clear": "Clear every time on Ring? The track stays.",
                                  "title": "Remove this time", "remove": allb})
        # on, All cars: Remove takes the time from every board (no cls), and says so
        self.assertEqual(res[1], {"boards": ["sport"], "sel": None, "rows": ["Ann"], "noClass": False,
                                  "clear": "Clear every time on Ring, in all classes too? The track stays.",
                                  "title": "Removes this time from every board of this track.", "remove": allb})
        # a class picked: its rows, and Remove only from that board (the name exactly as written: no trim)
        self.assertEqual(res[2]["rows"], ["Bob"])
        self.assertEqual(res[2]["remove"], dict(allb, cls="sport"))
        self.assertEqual(res[2]["title"], "Remove this time")
        # a class that has no times any more (removed, cleared): back to All cars
        self.assertEqual((res[3]["sel"], res[3]["rows"], res[3]["remove"]), (None, ["Ann"], allb))
        # All-cars times but no class times: the note; no times at all: no note
        self.assertEqual((res[4]["noClass"], res[4]["boards"]), (True, []))
        self.assertFalse(res[5]["noClass"])
        self.assertEqual((res[6]["boards"], res[6]["sel"]), ([], None))
        self.assertTrue(D.CLASS_ID_RE.fullmatch(res[2]["remove"]["cls"]))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_plain_logic_in_node(self):
        """The profile's history line and the editor's key."""
        res = self.plain("""
out(lapHist({ record: true, crec: true, class: "Sports cars", track: "Ring", time: "1:00.000" }));
out(lapHist({ record: false, crec: true, class: "Sports cars", track: "Ring", time: "1:00.000" }));
out(lapHist({ record: false, crec: false, class: "Sports cars", track: "Ring", time: "1:00.000" }));
out(lapHist({ record: false, track: "Ring", time: "1:00.000" }));
const d = { on: true, classes: [{ id: "street", on: true }], over: {} };
out([classesKey(d) === classesKey(JSON.parse(JSON.stringify(d))), classesKey(d) === classesKey(Object.assign({}, d, { on: false })),
     classesKey(d) === classesKey(Object.assign({}, d, { classes: [{ id: "street", on: false }] })),
     classesKey(d) === classesKey(Object.assign({}, d, { over: { covet: "street" } }))]);
""")
        self.assertEqual(res[:4], ["Track record on Ring: 1:00.000", "Sports cars record on Ring: 1:00.000",
                                   "Personal best on Ring: 1:00.000", "Personal best on Ring: 1:00.000"])
        self.assertEqual(res[4], [True, False, False, False], "the editor is drawn again when any saved setting changes")

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_editor_in_node(self):
        """Every change of the editor, and what Save then sends: the server accepts what the card lets through and
        refuses, with the same text, what the card refuses."""
        got = self.answer("get_laps_classes")
        start = {"classes": [{"id": c["id"], "name": c["name"], "builtin": c["builtin"], "on": c["on"]} for c in got["classes"]],
                 "over": got["over"], "to": got["classes"][0]["id"]}
        adds = [("spec", "Spec Covet"), ("  Spec2 ", "  Two   words "), ("s", "Short id"), ("1abc", "Digit first"), ("all", "Reserved"),
                ("mine", "Reserved 2"), ("street", "Built-in id"), ("abcdefghijklm", "Too long id"), ("ab-c", "Dash"),
                ("okid", ""), ("okid", "   "), ("okid", "Track"), ("okid", " all  CARS "), ("okid", "sports cars"),
                ("okid", "\uff33\uff50\uff4f\uff52\uff54\uff53 cars"), ("okid", "x" * 25), ("okid", "y" * 24), ("okid", "Open (other cars)")]
        res = self.plain("""
const st0 = %s, adds = %s;
for (const [id, name] of adds) {
  const r = editClasses(st0, "add", id, name, st0.classes);
  out(r.error ? { error: r.error, classes: st0.classes.concat([{ id: id.trim().toLowerCase(), name: name.trim().replace(/\\s+/g, " "), on: true }]) } : { classes: r.classes });
}
""" % (json.dumps(start), json.dumps(adds)))
        for (cid, name), r in zip(adds, res):
            b = {"action": "save", "on": True, "classes": [{"id": c["id"], "name": c["name"], "on": c["on"]} for c in r["classes"]], "over": {}}
            h = D.Handler.__new__(D.Handler)
            out = {}
            h.send = lambda code, d, out=out: out.update(code=code, d=d)
            h.fail = lambda code, msg, out=out: out.update(code=code, d=msg)
            h.body_json = lambda b=b: b
            D.Handler.post_laps_classes(h, {})
            if "error" in r:
                self.assertEqual((out["code"], out["d"]), (400, r["error"]), (cid, name))
            else:
                self.assertEqual(out["code"], 200, (cid, name, out["d"]))
        ok = [(n, x) for (n, x), r in zip(adds, res) if "error" not in r]
        self.assertEqual(ok, [("spec", "Spec Covet"), ("  Spec2 ", "  Two   words "), ("okid", "y" * 24)], "the card's own answers")

        res = self.plain("""
const saved = %s;
let st = { classes: saved.map(c => Object.assign({}, c)), over: { covet: "street" }, to: "street" };
const step = (op, a, b) => { const r = editClasses(st, op, a, b, saved); if (!r.error) st = r; return r.error || null; };
out(step("add", "spec", "Spec"));                      // 0
out(step("add", "spec2", "spec"));                     // 1 same name, other case
out(step("move", "covet", "spec")); out(st.over);      // 2, 3
out(step("move", "bolide", "nope")); out(st.over);     // 4, 5 a class that isn't there: nothing
st.to = "spec";
out(step("rename", "spec", "  Spec   One ")); out(st.classes.find(c => c.id === "spec").name);  // 6, 7
out(step("rename", "street", "Mine")); out(st.classes.find(c => c.id === "street").name);     // 8, 9 built-in: no rename
out(step("rename", "spec", "Supercars"));              // 10
out(step("flip", "sport", false)); out(st.classes.find(c => c.id === "sport").on);           // 11, 12
out(step("flip", "open", false)); out(st.classes.find(c => c.id === "open").on);             // 13, 14 Open stays on
out(step("flip", "spec", false)); out(st.classes.find(c => c.id === "spec").on);             // 15, 16 own: no switch
out(step("remove", "street")); out(st.classes.some(c => c.id === "street"));                // 17, 18 built-in: stays
out(step("remove", "spec")); out([st.classes.some(c => c.id === "spec"), st.over, st.to]);  // 19, 20
step("move", "covet", "sport"); step("move", "bolide", "super");
out(step("unmove", "covet")); out(st.over);            // 21, 22
for (let i = 0; i < 500; i++) step("move", "car" + i, "street");
out(step("move", "car0", "sport"));                    // 23 already moved: still fine at 500
out(step("move", "one-more", "sport"));                // 24 the 501st
out(step("move", "constructor", "street"));            // 25 a name like an object's own field is a car like any other
out(Object.keys(st.over).length);                      // 26
for (let i = 1; i <= 5; i++) out(step("add", "own" + i, "Own " + i));   // 27-31
out(step("add", "own6", "Own 6"));                     // 32 the 6th own class
out(st.classes.filter(c => !c.builtin).length);        // 33
""" % json.dumps(start["classes"]))
        self.assertEqual(res[27:34], [None] * 5 + ["Too many classes - 5 of your own at most", 5])
        self.assertEqual(res[0:2], [None, "That class name is taken or not allowed"])
        self.assertEqual((res[2], res[3]), (None, {"covet": "spec"}))
        self.assertEqual((res[4], res[5]), (None, {"covet": "spec"}))
        self.assertEqual((res[6], res[7]), (None, "Spec One"))
        self.assertEqual((res[8], res[9]), (None, "Everyday cars"))
        self.assertEqual(res[10], "That class name is taken or not allowed")
        self.assertEqual((res[11], res[12]), (None, False))
        self.assertEqual((res[13], res[14]), (None, True))
        self.assertEqual((res[15], res[16]), (None, True))
        self.assertEqual((res[17], res[18]), (None, True))
        self.assertEqual((res[19], res[20]), (None, [False, {}, "street"]), "its moved cars and the Class picker go with it")
        self.assertEqual((res[21], res[22]), (None, {"bolide": "super"}))
        self.assertEqual(res[23], None)
        self.assertEqual(res[24], "Too many cars moved - 500 at most")
        self.assertEqual((res[25], res[26]), ("Too many cars moved - 500 at most", 500))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_a_removed_class_id_stays_taken_until_saved(self):
        """Removing a saved class and adding its id again before Save would keep the old class's times under the new
        class (the server only deletes times of ids that are gone), though the Remove question said they are deleted."""
        self.classes_on("class=spec\ton\tSpec\n")
        got = self.answer("get_laps_classes")
        self.assertIn("spec", [c["id"] for c in got["classes"]])
        res = self.plain("""
const saved = %s;
let st = { classes: saved.map(c => Object.assign({}, c)), over: {}, to: "street" };
st = editClasses(st, "remove", "spec", null, saved);
out(st.classes.some(c => c.id === "spec"));
out(editClasses(st, "add", "spec", "Other", saved).error || null);
out(editClasses(st, "add", "spec", "Other", []).error || null);
""" % json.dumps(got["classes"]))
        self.assertEqual(res, [False, "That class id is taken or not allowed", None])

    def test_the_editor_is_wired_to_its_logic(self):
        """The parts of the card that are drawing, not logic: only an admin edits, and each control calls its change."""
        card = self.card()
        self.assertIn("{canEdit ? <ClassEditor key={classesKey(d)} d={d} changed={changed} />", card)
        self.assertIn("{canEdit && d.can_fill && <div", card)
        self.assertIn("{canEdit && !d.plugin && <p", card)
        self.assertIn("const r = editClasses(st, op, a, b, d.classes);", card)
        self.assertIn('onChange={e => ed("flip", c.id, e.target.checked)}', card)
        self.assertIn('onClick={() => ed("move", car, to)}', card)
        self.assertIn('onClick={() => ed("unmove", m)}', card)
        self.assertIn('const add = () => { if (ed("add", nid, nname)) { setNid(""); setNname(""); } };', card)
        self.assertIn('if (n !== null) ed("rename", c.id, n);', card)
        self.assertIn('onChange={e => setSt({ ...st, to: e.target.value })}', card)
        self.assertIn("<ClassRows classes={d.classes} by={carsByClass(d.classes, d.over, d)} />", card)
        viewer = card[card.index("{canEdit ? <ClassEditor"):]
        viewer = viewer[:viewer.index("{canEdit && d.can_fill")]
        for x in ("<button", "<input", "<select", "ed("):
            self.assertNotIn(x, viewer, "a viewer's list has no controls")

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_cars_by_class_is_the_dashboards_rule(self):
        """carsByClass (extras.jsx) runs in node and gives every car the class D.class_of_model gives it."""
        cfg = D.read_classes_cfg("mode=on\nclass=sport\toff\tx\nclass=heavy\toff\tx\nclass=spec\ton\tSpec\nclass=gone\toff\tGone\n"
                                 "over=covet\tspec\nover=bolide\tsport\nover=mymod\tspec\nover=pickup\tgone\nover=van\tstreet\n")
        d = {"stock": [{"jbm": m, "base": c} for m, c in sorted(D.CLASS_STOCK.items())],
             "mods": [{"jbm": "mymod", "name": "My mod", "mod": "m.zip"}, {"jbm": "other", "name": "Other", "mod": "o.zip"}]}
        by = self.plain("out(carsByClass(%s, %s, %s))" % (json.dumps(cfg["classes"]), json.dumps(cfg["over"]), json.dumps(d)))[0]
        got = {m: c for c, ms in by.items() for m in ms}
        want = {m: D.class_of_model(m, cfg) for m in list(D.CLASS_STOCK) + ["mymod", "other"]}
        self.assertEqual(got, want)
        self.assertEqual((got["covet"], got["bolide"], got["pickup"], got["van"], got["bx"], got["mymod"], got["other"]),
                         ("spec", "super", "offroad", "street", "open", "spec", "open"))   # a move to a class that's off: the table

    def test_placement_howto_search_and_prefetch(self):
        games = self.src("games.jsx")
        page = games[games.index("export function Games("):]
        self.assertLess(page.index("<LapTimes "), page.index("<CarClasses "))
        self.assertLess(page.index("<CarClasses "), page.index("<Traps "))
        self.assertIn('<CarClasses key={"k" + reload} canEdit={canEdit} onChange={() => setLapsKey(x => x + 1)} />', page)
        self.assertIn('<LapTimes key={"l" + reload + "." + lapsKey} canEdit={canEdit} />', page)
        import re
        keys = re.findall(r'key=\{"(\w+)" \+ reload', page)
        self.assertEqual(len(keys), len(set(keys)), "sibling cards need different keys")
        # the hook comes before the early return (React's rule of hooks)
        self.assertLess(page.index("const [lapsKey, setLapsKey] = useState(0);"), page.index("if (!d) return"))
        self.assertIn('["/laps Canyon run street", "best lap times of one class on a track"]', games)
        self.assertIn('["/class", "which lap class your car is in"]', games)
        self.assertIn('["games", "Car classes", "class classes lap board car"]', self.src("search-places.js"))
        self.assertIn('"/api/laps/classes"', self.src("app.jsx")[:3000])

    def test_profile(self):
        extras = self.src("extras.jsx")
        self.assertIn("(p.laps.length > 0 || (p.class_laps || []).length > 0 || p.records)", extras)
        self.assertIn('<b>{"By class"}</b>', extras)
        self.assertIn("<span data-notr>{l.track}</span>{\", \"}<ClassName id={l.cls} name={l.class} />", extras)
        self.assertIn("{` · P${l.pos} of ${l.of}`}", extras)
        hist = self.part(extras, "const evText = h =>", "const evKind")
        self.assertIn('case "lap": return lapHist(h);', hist)        # lapHist itself: test_plain_logic_in_node
        # the keys player_profile sends for this
        self.write("tracks.tsv", RING)
        self.write("classlaps.tsv", "ring1\tstreet\tAnn\t61000\tcovet\t1\n")
        self.classes_on()
        self.assertEqual(set(D.player_profile("ann")["class_laps"][0]), {"track", "cls", "class", "time", "pos", "of", "car"})

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ["Car classes", "Lap boards per car class",
                  "Each track gets a board per car class next to the All cars board. Players see them with /laps followed by the track and the class.",
                  "Classes go by car model. Two cars of the same model can still have very different engines and parts.",
                  "A lap only counts if it's driven in the same car from start to finish.",
                  "Mod cars and cars the server can't tell go in Open.", "All cars", "Class", "Cars", "Add a class",
                  "Class id (what players type)", "Class name", "Move a car", "Car", "Move", "Moved cars", "Rename", "Remove",
                  "Remove the class {}?", "Its times are deleted.", "Fill classes from old times",
                  "Copies each player's old best lap into the class of the car they drove. Names that look like guest names are skipped; old times don't say for sure who was a guest.",
                  "{} record on {}: {}", "/class looks at the player's first car.", "1 driver", "{} drivers",
                  "No class times on this track yet.", "Clear every time on {}, in all classes too? The track stays.",
                  "Removes this time from every board of this track.", "By class", "best lap times of one class on a track",
                  "which lap class your car is in", "Give the class a name", "That class id is taken or not allowed",
                  "That class name is taken or not allowed", "Too many classes - 5 of your own at most",
                  "Too many cars moved - 500 at most"] + [n for _, n in D.CLASS_BUILTIN]:
            self.assertIn(k, i18n.keys, k)

    def test_no_text_looks_like_markup(self):
        """(final pass) "/laps <track> <class>" in a page text: every faithful translation keeps the <word>, and
        test_i18n refuses a translation with markup in it. No dashboard text may need one."""
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        self.assertEqual([k for k in i18n.ENGLISH if re.search(r"<\s*[a-zA-Z/!]", k)], [])

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Lap boards per car class", "/laps followed by the track and the class.", "/api/laps/classes", "Fill classes from old times", "record on ${",
                     "Removes this time from every board of this track.", "cc_on", "By class"):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


if __name__ == "__main__":
    unittest.main()
