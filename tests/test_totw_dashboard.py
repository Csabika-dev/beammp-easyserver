"""Track of the week on the dashboard's side (1.23): totw.txt (the settings and the pick), reading the plugin's
totw.tsv and totwpast.tsv, the pick and its rotation, the monitor's tick (Monday's pick, Thursday's standings, the
results) with Discord faked, the four routes, and the hand-over with the real plugin when Lua is installed. The
plugin's own side is in plugin_test.lua. No real Discord request is ever made: webhook_call is replaced in every
test that could post. Only the HTTP class needs Linux."""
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

FILES = ("totw.txt", "totw.tsv", "totw.tsv.tmp", "totw.damaged.tsv", "totwpast.tsv", "totwpast.tsv.tmp", "tracks.tsv",
         "events.log", "money.txt", "laps.txt", "classes.txt")
# ring1 (utah, a loop of about 1024 m), hill (italy, a 600 m sprint), tiny (utah, 100 m), nomap (no map), modmap (a
# mod's map), grid (gridmap_v2, the map the test server is on)
TRACKS = ("ring1\tRing\t/levels/utah/info.json\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n"
          "hill\tHill sprint\t/levels/italy/info.json\tsprint\t0.00,0.00,0.00;600.00,0.00,0.00\n"
          "tiny\tTiny\t/levels/utah/info.json\tsprint\t0.00,0.00,0.00;100.00,0.00,0.00\n"
          "nomap\tNo map\t\tloop\t0.00,0.00,0.00;500.00,0.00,0.00;500.00,500.00,0.00\n"
          "modmap\tMod track\t/levels/mymod/info.json\tsprint\t0.00,0.00,0.00;900.00,0.00,0.00\n"
          "grid\tGrid run\t/levels/gridmap_v2/info.json\tsprint\t0.00,0.00,0.00;0.00,800.00,0.00\n")


def week_key(off_days=0):
    return D._totw_week_add(D.chal_keys()[1], off_days)


def totw_text(rows, week=None, track="ring1", seq=1, mode="all", name="Ring", mp="utah", mid="0", end=True):
    out = ["#v\t1", "#week\t%s\t%s\t%d\t%s\t%s\t%s\t%s" % (week or week_key(), track, seq, mode, name, mp, mid)]
    out += ["\t".join(str(x) for x in r) for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


def past_text(weeks):
    """weeks: [(week, track, name, map, mode, late, [(board, place, name, ms, car, paid, drivers)])]"""
    out = ["#v\t1"]
    for wk, tid, name, mp, mode, late, rows in weeks:
        out.append("\t".join(["W", wk, tid, name, mp, mode, "1" if late else "0"]))
        out += ["\t".join(["R", wk] + [str(x) for x in r]) for r in rows]
    out.append("#end")
    return "\n".join(out) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        for name in FILES:
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
            self.addCleanup(self._restore, path, old)
            if os.path.exists(path):
                os.remove(path)
        meta = D.INSTANCES["main"].meta.get("totw_posted")
        self.addCleanup(D.set_server_meta, "main", totw_posted=meta)
        D.set_server_meta("main", totw_posted=None)
        D._TOTW_START_AT.clear()
        self.addCleanup(D._TOTW_START_AT.clear)
        self.posts = []
        # Discord: faked for every test here (a real request must never leave a test)
        for target, value in (("webhook_parts", lambda: ("1", "x")),
                              ("webhook_call", lambda m, suffix="", body=None, query="": self.posts.append(body)),
                              ("enabled_mod_maps", lambda: ["mymod"])):
            p = mock.patch.object(D, target, value)
            p.start()
            self.addCleanup(p.stop)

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

    def on(self, **kw):
        cfg = D.read_totw_cfg()
        cfg.update(on=True, **kw)
        D.write_totw_cfg(cfg)
        return cfg

    def contents(self):
        return [b["content"] for b in self.posts]


class Config(Base):
    def test_defaults_without_a_file(self):
        self.assertEqual(D.read_totw_cfg(), {"on": False, "first": 250, "second": 100, "third": 50, "min": 3, "remind": 60,
                                             "week": "", "track": "", "seq": 0, "drop": [], "maps": "prefer", "discord": True,
                                             "public": True, "pin": "", "never": [], "past": []})

    def test_round_trip_and_key_order(self):
        wk = week_key()
        d = dict(D.totw_defaults(), on=True, first=1000, second=0, third=7, min=20, remind=120, week=wk, track="ring1", seq=4,
                 drop=[[wk, "Bob"], [wk, "bob"], [wk, "Ann"]], maps="any", discord=False, public=False, pin="hill",
                 never=["tiny", "nomap", "tiny"], past=["a1", "b2", "a1"])
        D.write_totw_cfg(d)
        text = self.read("totw.txt")
        keys = [l.split("=", 1)[0] for l in text.splitlines()[1:]]
        self.assertEqual(keys, ["on", "first", "second", "third", "min", "remind", "week", "track", "seq", "drop", "drop",
                                "maps", "discord", "public", "pin", "never", "past"])
        self.assertTrue(text.startswith("# Managed by the dashboard (Games -> Track of the week)\non=on\n"))
        self.assertIn("drop=%s\tBob\ndrop=%s\tAnn\n" % (wk, wk), text)       # each name once, compared lower-case
        c = D.read_totw_cfg()
        self.assertEqual(c, dict(d, drop=[[wk, "Bob"], [wk, "Ann"]], never=["tiny", "nomap"], past=["b2", "a1"]))

    def test_clamps_and_a_hostile_file(self):
        self.write("totw.txt", "on = ON \nfirst=1e999\nsecond=0x10\nthird=nan\nmin=1\nremind=45\nweek=2026-13-1\n"
                               "track=" + "a" * 33 + "\nseq=-5\nmaps=Any\ndiscord=no\npublic=OFF\npin=bad id\n"
                               "never=a,a,b c,,d\npast=x,y,x\ndrop=2026-11-30\t#hash\ndrop=2026-11-30\t  Bob\t\n"
                               "drop=nope\tAnn\nthird=5\x00\n")
        c = D.read_totw_cfg()
        self.assertEqual((c["on"], c["first"], c["second"], c["third"], c["min"], c["remind"]), (True, 1000, 100, 50, 2, 60))
        self.assertEqual((c["week"], c["track"], c["seq"], c["maps"], c["discord"], c["public"], c["pin"]),
                         ("", "", 1, "prefer", True, False, ""))
        self.assertEqual((c["never"], c["past"]), (["a", "d"], ["y", "x"]))
        self.assertEqual(c["drop"], [["2026-11-30", "Bob"]])
        self.write("totw.txt", "on=on\nfirst=12\nfirst=13\n")                   # the last line of a key wins, as in the plugin
        self.assertEqual(D.read_totw_cfg()["first"], 13)
        # a cut-off at the plugin's limit: the half line at the end is dropped
        self.write("totw.txt", "on=on\n" + "#" * (D.TOTW_CFG_MAX - 12) + "\nfirst=999\n")
        self.assertEqual(D.read_totw_cfg()["first"], 250)

    def test_what_the_plugin_reads_fits_its_limit(self):
        wk = week_key()
        names = ["%s%s" % (i, "x" * 58) for i in range(10, 60)]              # 50 names of 60 bytes
        d = dict(D.totw_defaults(), on=True, week=wk, track="ring1", seq=1, drop=[[wk, n] for n in names],
                 never=["n%031d" % i for i in range(100)], past=["p%031d" % i for i in range(52)])
        D.write_totw_cfg(d)
        with open(self.stats("totw.txt"), "rb") as f:
            raw = f.read()
        head = raw[:D.TOTW_CFG_MAX]
        head = head[:head.rfind(b"\n") + 1]
        c = D.read_totw_cfg()
        self.assertEqual(len(c["drop"]), 50)
        self.assertEqual(len(c["never"]), 100)
        for line in raw.decode().splitlines():
            if line.split("=", 1)[0] in ("on", "first", "second", "third", "min", "remind", "week", "track", "seq", "drop"):
                self.assertIn((line + "\n").encode(), head, line[:40])
        self.assertLessEqual(raw.index(b"\nmaps="), D.TOTW_CFG_MAX)

    def test_drop_lines_kept_for_this_week_last_week_and_the_board(self):
        this, last, old, older = week_key(), week_key(-7), week_key(-14), week_key(-21)
        self.write("totw.tsv", totw_text([], week=old))                        # the board of a server stopped long ago
        D.write_totw_cfg(dict(D.totw_defaults(), drop=[[this, "A"], [last, "B"], [old, "C"], [older, "D"], ["bad", "E"],
                                                       [this, "#x"], [this, ""]]))
        self.assertEqual(D.read_totw_cfg()["drop"], [[this, "A"], [last, "B"], [old, "C"]])
        os.remove(self.stats("totw.tsv"))
        D.write_totw_cfg(D.read_totw_cfg())
        self.assertEqual(D.read_totw_cfg()["drop"], [[this, "A"], [last, "B"]])


class Files(Base):
    def test_board(self):
        wk = week_key()
        self.write("totw.tsv", totw_text([("all", "Bob", 61234, "covet", 100), ("all", "BOB", 50000, "x", 1),
                                          ("all", "Ann", 2999, "covet", 1), ("all", "#x", 60000, "", 1),
                                          ("ALL", "Cid", 60000, "", 1), ("street", "Cid", "6e4", "a\x01b", 5),
                                          ("toolongboardname", "Dan", 60000, "", 1), ("all", "Eve", 60000, "", "soon"),
                                          ("sport", "Cid", 70000, "c" * 50, 9)], name="Ri\x02ng"))
        st, damaged = D.read_totw()
        self.assertFalse(damaged)
        self.assertEqual((st["week"], st["track"], st["seq"], st["mode"], st["tname"], st["map"], st["mid"]),
                         (wk, "ring1", 1, "all", "Ring", "utah", False))
        self.assertEqual(st["rows"], [{"cls": "all", "name": "Bob", "ms": 61234, "car": "covet", "t": 100},
                                      {"cls": "street", "name": "Cid", "ms": 60000, "car": "ab", "t": 5},
                                      {"cls": "sport", "name": "Cid", "ms": 70000, "car": "c" * 40, "t": 9}])
        self.write("totw.tsv", "#v\t1\n#week\nall\tBob\t61234\tcovet\t100\n#end\n")   # no week running
        self.assertEqual(D.read_totw(), (D._totw_empty(), False))
        self.assertEqual(D.read_totw(), (D._totw_empty(), False))
        os.remove(self.stats("totw.tsv"))
        self.assertEqual(D.read_totw(), (D._totw_empty(), False))

    def test_damaged(self):
        good = totw_text([("all", "Bob", 61234, "covet", 100)])
        for bad in (good.replace("#end\n", ""), good.replace("\tall\tRing", "\tboth\tRing"),
                    good.replace("\tring1\t", "\tri_ng\t"), good.replace("#end", "#end "),
                    good.replace("#end\n", "#" + "x" * D.TOTW_FILE_MAX + "\n#end\n")):
            self.write("totw.tsv", bad)
            st, damaged = D.read_totw()
            self.assertTrue(damaged, bad[:80])
            self.assertEqual(st, D._totw_empty())
        # exactly the limit is fine
        pad = D.TOTW_FILE_MAX - len(good.encode()) - 2
        self.write("totw.tsv", good.replace("#end\n", "#" + "x" * pad + "\n#end\n"))
        self.assertEqual(os.path.getsize(self.stats("totw.tsv")), D.TOTW_FILE_MAX)
        self.assertFalse(D.read_totw()[1])

    def test_windows_text_mode(self):
        good = totw_text([("all", "Bob", 61234, "covet", 100)])
        with open(self.stats("totw.tsv"), "wb") as f:
            f.write(good.replace("\n", "\r\n").encode() + b"\x1a junk")
        with mock.patch.object(D, "IS_WIN", True):
            st, damaged = D.read_totw()
        self.assertFalse(damaged)
        self.assertEqual([r["name"] for r in st["rows"]], ["Bob"])
        with mock.patch.object(D, "IS_WIN", False):
            self.assertTrue(D.read_totw()[1])

    def test_history(self):
        w1, w2 = week_key(-7), week_key(-14)
        self.write("totwpast.tsv", past_text([
            (w2, "hill", "Hill sprint", "italy", "class", False, [("street", 1, "Bob", 61234, "covet", 250, 5),
                                                                  ("street", 2, "Ann", 62001, "pessima", 100, 5),
                                                                  ("super", 0, "", 0, "", 0, 2)]),
            (w1, "ring1", "Ring", "utah", "all", True, [("all", 1, "Bob", 60000, "covet", 0, 3), ("all", 9, "Zed", 1, "", 0, 3),
                                                        ("ALL", 1, "Bad", 1, "", 0, 3)]),
            (w1, "dup", "Again", "", "all", False, [])]).replace("R\t%s\tsuper" % w2, "R\t%s\tsuper" % w2))
        past = D.read_totw_past()
        self.assertEqual([w["week"] for w in past], [w1, w2])                  # newest first; a second W row is left out
        self.assertEqual((past[0]["track"], past[0]["name"], past[0]["late"], past[0]["mode"]), ("ring1", "Ring", True, "all"))
        self.assertEqual(past[0]["boards"], [{"cls": "all", "drivers": 3, "rows": [
            {"place": 1, "name": "Bob", "ms": 60000, "time": "1:00.000", "car": "covet", "reward": 0},
            {"place": 3, "name": "Zed", "ms": 1, "time": "0.001", "car": "", "reward": 0}]}])   # 9 is clamped like the plugin
        self.assertEqual(past[1]["boards"][1], {"cls": "super", "drivers": 2, "rows": []})
        self.assertEqual([r["name"] for r in past[1]["boards"][0]["rows"]], ["Bob", "Ann"])
        self.assertEqual(D.totw_wins(past), {"bob": ["Bob", 1]})               # a late week's first place isn't a win
        self.write("totwpast.tsv", past_text([]).replace("#end\n", ""))
        self.assertEqual(D.read_totw_past(), [])

    def test_track_length_and_list(self):
        self.assertAlmostEqual(D.totw_track_len("0,0,0;300,0,0;300,400,0"), 700)
        self.assertAlmostEqual(D.totw_track_len("0,0,0;300,0,0;300,400,0", loop=True), 1200)
        self.assertEqual(D.totw_track_len("0,0,0;1-2,0,0"), 0)
        self.write("tracks.tsv", TRACKS + "ri_ng\tUnderscore\t/levels/utah/info.json\tloop\t0,0,0;900,0,0\n"
                                          "ring1\tTwice\t/levels/utah/info.json\tloop\t0,0,0;900,0,0\n"
                                          "one\tOne point\t/levels/utah/info.json\tloop\t0,0,0\n")
        got = {t["id"]: t for t in D.totw_tracks()}
        self.assertEqual(got["ring1"]["name"], "Ring")                         # the first line of an id
        self.assertEqual((got["ring1"]["map"], got["ring1"]["kind"], round(got["ring1"]["length"])), ("utah", "loop", 1024))
        self.assertEqual((got["nomap"]["map"], got["hill"]["kind"], got["hill"]["length"]), ("", "sprint", 600))
        self.assertFalse(got["ri_ng"]["ok"])                                    # the plugin doesn't load that id
        self.assertFalse(got["one"]["ok"])
        self.assertTrue(got["ring1"]["ok"])


class Pick(Base):
    def setUp(self):
        super().setUp()
        self.write("tracks.tsv", TRACKS)
        self.tracks = D.totw_tracks()
        self.avail = set(D.BUILTIN_MAPS) | {"mymod"}

    def pick(self, cfg, week="2026-11-30", cur="gridmap_v2", **kw):
        t = D.totw_pick(dict(D.totw_defaults(), **cfg), week, tracks=self.tracks, avail=self.avail, cur=cur, **kw)
        return t and t["id"]

    def cands(self, cfg, cur="gridmap_v2", avail=None):
        return sorted(t["id"] for t in D.totw_candidates(dict(D.totw_defaults(), **cfg), self.tracks,
                                                          self.avail if avail is None else avail, cur))

    def test_maps_rules(self):
        self.assertEqual(self.cands({"maps": "any"}), ["grid", "hill", "modmap", "ring1"])   # never "tiny" or "nomap"
        self.assertEqual(self.cands({"maps": "any"}, avail=set(D.BUILTIN_MAPS)), ["grid", "hill", "ring1"])
        self.assertEqual(self.cands({"maps": "current"}, cur="utah"), ["ring1"])
        self.assertEqual(self.cands({"maps": "current"}, cur="east_coast_usa"), [])
        self.assertEqual(self.cands({"maps": "prefer"}, cur="utah"), ["ring1"])
        self.assertEqual(self.cands({"maps": "prefer"}, cur="east_coast_usa"), ["grid", "hill", "modmap", "ring1"])
        self.assertEqual(self.cands({"maps": "any", "never": ["grid", "hill"]}), ["modmap", "ring1"])

    def test_rotation(self):
        cfg = {"maps": "any"}
        first = self.pick(cfg)
        self.assertEqual(first, self.pick(cfg), "the same week and settings give the same pick")
        seen = []
        past = []
        for i in range(4):                                                   # every candidate once before any repeats
            t = self.pick({"maps": "any", "past": past}, week=D._totw_week_add("2026-11-30", 7 * i))
            self.assertNotIn(t, seen)
            seen.append(t)
            past = [x for x in past if x != t] + [t]
        self.assertEqual(sorted(seen), ["grid", "hill", "modmap", "ring1"])
        # then the one picked longest ago
        self.assertEqual(self.pick({"maps": "any", "past": past}, week="2027-01-04"), seen[0])
        self.assertEqual(self.pick({"maps": "any", "past": ["hill", "grid", "ring1"]}), "modmap")   # never picked first
        self.assertEqual(self.pick({"maps": "any", "past": ["hill", "grid", "ring1", "modmap"]}), "hill")
        # "again": anything but the current one; nothing else -> None
        self.assertNotEqual(self.pick({"maps": "any"}, exclude=(first,)), first)
        self.assertIsNone(self.pick({"maps": "current"}, cur="utah", exclude=("ring1",)))
        self.assertEqual(self.pick({"maps": "prefer"}, cur="utah", exclude=("ring1",)) in ("grid", "hill", "modmap"), True)

    def test_pin(self):
        self.assertEqual(self.pick({"maps": "current", "pin": "hill"}, cur="utah"), "hill")   # a pin ignores the maps rule
        for bad in ("tiny", "nomap", "gone"):
            self.assertEqual(self.pick({"maps": "current", "pin": bad}, cur="utah"), "ring1")
        self.assertEqual(self.pick({"maps": "current", "pin": "hill", "never": ["hill"]}, cur="utah"), "ring1")
        self.assertEqual(self.pick({"maps": "current", "pin": "hill"}, cur="utah", pin=False), "ring1")
        self.assertTrue(D.totw_pin_ok(D.totw_defaults(), "modmap", self.tracks, self.avail))
        self.assertFalse(D.totw_pin_ok(D.totw_defaults(), "tiny", self.tracks, self.avail))

    def test_new_week_writes_one_pick(self):
        wk = week_key()
        self.on(pin="hill", past=["grid"])
        with mock.patch.object(D, "current_map", lambda: "utah"):
            cfg, t = D.totw_new_week(wk)
            self.assertIsNone(D.totw_new_week(wk), "a second call in the same week picks nothing")
        self.assertEqual((t["id"], cfg["week"], cfg["track"], cfg["seq"], cfg["pin"]), ("hill", wk, "hill", 1, ""))
        c = D.read_totw_cfg()
        self.assertEqual((c["track"], c["pin"], c["past"]), ("hill", "", ["grid", "hill"]))
        # next week: the pin is used up, the maps rule picks again
        with mock.patch.object(D, "current_map", lambda: "utah"):
            cfg, t = D.totw_new_week(week_key(7))
        self.assertEqual((t["id"], cfg["past"]), ("ring1", ["grid", "hill", "ring1"]))

    def test_no_tracks(self):
        os.remove(self.stats("tracks.tsv"))
        self.on()
        cfg, t = D.totw_new_week(week_key())
        self.assertIsNone(t)
        self.assertIn("\ntrack=\n", self.read("totw.txt"))
        self.assertEqual(D.read_totw_cfg()["week"], week_key())


class Tick(Base):
    def tick(self, S=None, at=None):
        S = {} if S is None else S
        if at is None:
            D.APP._totw_tick(D.INSTANCES["main"], S)
        else:
            with mock.patch.object(D.time, "localtime", lambda *a: time.struct_time(at)):
                D.APP._totw_tick(D.INSTANCES["main"], S)
        return S

    def test_off_writes_and_posts_nothing(self):
        self.write("tracks.tsv", TRACKS)
        self.tick()
        self.assertFalse(os.path.exists(self.stats("totw.txt")))
        self.write("totw.txt", "on=off\nweek=2001-01-01\n")
        os.utime(self.stats("totw.txt"), (1000000, 1000000))
        self.write("totwpast.tsv", past_text([(week_key(-7), "ring1", "Ring", "utah", "all", False,
                                               [("all", 1, "Bob", 60000, "covet", 250, 3)])]))
        self.tick(at=(2026, 12, 3, 19, 0, 0, 3, 337, 0))
        self.assertEqual(self.read("totw.txt"), "on=off\nweek=2001-01-01\n")
        self.assertEqual(os.path.getmtime(self.stats("totw.txt")), 1000000)
        self.assertEqual(self.posts, [])
        self.assertNotIn("totw_posted", D.INSTANCES["main"].meta)

    def test_no_plugin_folder(self):
        inst = types.SimpleNamespace(id="nowhere", name="x", meta={}, STATS_DIR=os.path.join(harness.TMP, "no-such-folder"))
        D.APP._totw_tick(inst, {})
        self.assertFalse(os.path.exists(inst.STATS_DIR))

    def test_monday_pick_and_start_post(self):
        self.write("tracks.tsv", TRACKS)
        self.write("money.txt", "on=on\n")
        self.on(week=week_key(-7), track="ring1", seq=3)
        with mock.patch.object(D, "current_map", lambda: "utah"):
            self.tick()
            before = self.read("totw.txt")
            self.tick()
        c = D.read_totw_cfg()
        self.assertEqual((c["week"], c["track"], c["seq"]), (week_key(), "ring1", 1))
        self.assertEqual(self.read("totw.txt"), before, "one pick a week")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["allowed_mentions"], {"parse": []})
        self.assertEqual(self.contents()[0], "**🏁 Track of the week: Ring**\nMap: utah. The best lap by Sunday night wins. "
                                             "1st place gets 250 credits.\nType /totw in the game to see the board.")

    def test_nothing_to_pick_posts_once(self):
        self.on(week=week_key(-7))
        self.tick()
        self.tick()
        self.assertEqual(self.contents(), ["**🏁 No track of the week**\nNone of the server's race tracks is on a map it can play."])

    def test_no_post_without_discord(self):
        self.write("tracks.tsv", TRACKS)
        self.on(discord=False)
        self.tick()
        self.assertEqual(D.read_totw_cfg()["week"], week_key())
        self.on(week="", discord=True)
        with mock.patch.object(D, "webhook_parts", lambda: (None, None)):
            self.tick()
        self.assertEqual(self.posts, [])

    def test_halfway_once(self):
        self.write("tracks.tsv", TRACKS)
        self.on(week=week_key(), track="ring1", seq=1, drop=[[week_key(), "Ann"]])
        self.write("totw.tsv", totw_text([("all", "Ann", 50000, "covet", 1), ("all", "Bob", 61234, "covet", 100),
                                          ("all", "C_d*", 62000, "covet", 101)]))
        thu = (2026, 12, 3, 18, 5, 0, 3, 337, 0)
        self.tick(at=(2026, 12, 3, 17, 59, 0, 3, 337, 0))
        self.assertEqual(self.posts, [])
        self.tick(at=thu)
        self.tick(at=thu)
        self.assertEqual(self.contents(), ["**🏁 Track of the week, halfway: Ring**\nAll cars: **Bob** 1:01.234"])
        self.assertEqual(D.INSTANCES["main"].meta["totw_posted"]["mid"], week_key())

    def test_results_once_and_nothing_old(self):
        self.write("tracks.tsv", TRACKS)
        self.on(week=week_key(), track="ring1", seq=1)
        old = past_text([(week_key(-28), "ring1", "Ring", "utah", "all", False, [("all", 1, "Old", 60000, "", 250, 3)])])
        self.write("totwpast.tsv", old)
        self.tick()                                       # switched on with history there: nothing old is posted
        self.assertEqual(self.posts, [])
        self.assertEqual(D.INSTANCES["main"].meta["totw_posted"]["end"], week_key(-28))
        wk = week_key(-7)
        self.write("totwpast.tsv", past_text([
            (week_key(-28), "ring1", "Ring", "utah", "all", False, [("all", 1, "Old", 60000, "", 250, 3)]),
            (wk, "hill", "Hill <sprint>", "italy", "class", False, [("street", 1, "B*b", 61234, "covet", 250, 4),
                                                                    ("street", 2, "Ann", 62001, "pessima", 100, 4),
                                                                    ("street", 3, "Cid", 63000, "", 50, 4),
                                                                    ("super", 0, "", 0, "", 0, 2)])]))
        S = self.tick()
        self.tick(S)
        S["totw_past_at"] = -1e9
        self.tick(S)
        self.tick()                                       # a new monitor state (a restart): still only once
        self.assertEqual(self.contents(), [
            "**🏆 Track of the week results: Hill \\<sprint\\>**\n"
            "Everyday cars: 🥇 **B\\*b** 1:01.234 · 🥈 **Ann** 1:02.001 · 🥉 **Cid** 1:03.000\n"
            "Supercars: too few drivers for prizes (2 of 3)."])
        # a week the plugin closed long after it ended (the server was off): said so
        self.posts.clear()
        self.write("totwpast.tsv", self.read("totwpast.tsv").replace("#end\n", "") +
                   "W\t%s\tring1\tRing\tutah\tall\t1\nR\t%s\tall\t1\tBob\t60000\t\t0\t3\n#end\n" % (week_key(), week_key()))
        self.tick()
        self.assertEqual(self.contents(), ["**🏆 Track of the week results: Ring**\n"
                                           "The server was off when the week ended, so there are no prizes.\n"
                                           "All cars: 🥇 **Bob** 1:00.000"])

    def test_results_read_mid_swap_are_read_again(self):
        self.on(week=week_key(), track="ring1", seq=1)
        D.set_server_meta("main", totw_posted={"end": ""})
        wk = week_key(-7)
        good = past_text([(wk, "ring1", "Ring", "utah", "all", False, [("all", 1, "Bob", 60000, "", 250, 3)])])
        self.write("totwpast.tsv", good.replace("#end\n", ""))           # caught while the plugin was writing it
        os.utime(self.stats("totwpast.tsv"), (2000000, 2000000))
        S = self.tick()
        self.assertEqual(self.posts, [])
        self.write("totwpast.tsv", good)                                 # complete now, with the same time stamp
        os.utime(self.stats("totwpast.tsv"), (2000000, 2000000))
        S["totw_past_at"] = -1e9
        self.tick(S)
        self.assertEqual(self.contents(), ["**🏆 Track of the week results: Ring**\nAll cars: 🥇 **Bob** 1:00.000"])

    def test_results_of_a_week_long_gone_are_not_posted(self):
        self.on(week=week_key(), track="ring1", seq=1)
        D.set_server_meta("main", totw_posted={"end": ""})
        self.write("totwpast.tsv", past_text([(week_key(-28), "ring1", "Ring", "utah", "all", False,
                                               [("all", 1, "Old", 60000, "", 250, 3)])]))
        self.tick()
        self.assertEqual(self.posts, [])
        self.assertEqual(D.INSTANCES["main"].meta["totw_posted"]["end"], week_key(-28))

    def test_several_servers_name_the_server(self):
        other = types.SimpleNamespace(id="second", name="Drift **night**", meta={}, STATS_DIR="")
        cfg = D.totw_defaults()
        with mock.patch.dict(D.INSTANCES, {"second": other}):
            self.assertTrue(D.totw_post(other, cfg, "🏁 Title", "Text"))
        self.assertEqual(self.contents(), ["**🏁 Title**\n**Drift \\*\\*night\\*\\***\nText"])
        self.assertFalse(D.totw_post(other, dict(cfg, discord=False), "t", "x"))

    def test_start_posts_at_most_every_ten_minutes(self):
        cfg = D.totw_defaults()
        t = {"id": "ring1", "name": "Ring", "map": "utah"}
        inst = D.INSTANCES["main"]
        self.assertTrue(D.totw_start_post(inst, cfg, t))
        self.assertFalse(D.totw_start_post(inst, cfg, t))
        D._TOTW_START_AT[inst.id] -= D.TOTW_START_GAP
        self.assertTrue(D.totw_start_post(inst, cfg, t))
        self.assertEqual(len(self.posts), 2)


class Routes(Base):
    def handler(self, body=None, sess=None):
        h = D.Handler.__new__(D.Handler)
        out = {}
        h.send = lambda code, d: out.update(code=code, d=d)
        h.fail = lambda code, msg: out.update(code=code, d={"error": msg})
        h.body_json = lambda *a, **k: body if body is not None else {}
        h.sess = sess or {"user": "owner", "role": "owner"}
        return h, out

    def call(self, name, body=None, sess=None):
        h, out = self.handler(body, sess)
        getattr(D.Handler, name)(h, {})
        return out["code"], out["d"]

    def test_tables(self):
        self.assertEqual(D.required_role("GET", "/api/totw"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/totw"))
        for path in ("/api/totw", "/api/totw/pick", "/api/totw/remove", "/api/totw/reset"):
            self.assertEqual(D._PG_EXACT[path], "config")
            self.assertIn(path, D.ACTION_LABELS)
            self.assertEqual((D.required_role("POST", path), D.perm_group("POST", path)), ("admin", "config"))
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", path), None)), path)
            self.assertNotIn(path, D.MOD_WRITE | D.VIEWER_WRITE | D.MOD_GET)
        for path in ("/api/totw/pick", "/api/totw/remove", "/api/totw/reset"):
            self.assertIsNone(getattr(D.Handler, D.api_handler_name("GET", path), None), "POST only")
        self.assertEqual(D.describe_action("/api/totw", {"on": True}), "Changed the track of the week")
        self.assertEqual(D.describe_action("/api/totw/pick", {"action": "again"}), "Track of the week: again")
        self.assertEqual(D.describe_action("/api/totw/remove", {"name": "Bob"}), "Took Bob's laps off the track of the week")
        self.assertEqual(D.describe_action("/api/totw/reset", {}), "Started the track of the week again from zero")
        self.assertIn("totwwin", D.PROFILE_EVENTS)

    def test_settings(self):
        st, d = self.call("get_totw")
        self.assertEqual(st, 200)
        self.assertEqual((d["on"], d["week"]["track"], d["history"], d["wins_top"], d["damaged"]), (False, None, [], [], False))
        self.assertFalse(os.path.exists(self.stats("totw.txt")), "a GET writes nothing")
        for bad, err in (({"on": "yes"}, "Pick a value from the list"), ({"first": 1001}, "Pick a value in the allowed range"),
                         ({"second": -1}, "Pick a value in the allowed range"), ({"third": True}, "Pick a value in the allowed range"),
                         ({"min": 1}, "Pick a value in the allowed range"), ({"min": 21}, "Pick a value in the allowed range"),
                         ({"maps": "all"}, "Pick a value from the list"), ({"maps": ["any"]}, "Pick a value from the list"),
                         ({"remind": 45}, "Pick a value from the list"), ({"remind": "1e2"}, "Pick a value from the list"),
                         ({"discord": 1}, "Pick a value from the list"), ({"public": None}, "Pick a value from the list")):
            st, r = self.call("post_totw", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertFalse(os.path.exists(self.stats("totw.txt")))
        st, r = self.call("post_totw", {"first": "300", "min": 4, "maps": "any", "remind": 0, "discord": False})
        self.assertEqual((st, r["note"]), (200, "Saved - the game picks it up within 10 seconds."))
        c = D.read_totw_cfg()
        self.assertEqual((c["on"], c["first"], c["min"], c["maps"], c["remind"], c["discord"], c["week"]),
                         (False, 300, 4, "any", 0, False, ""))
        # switching it on picks this week's track at once
        self.write("tracks.tsv", TRACKS)
        st, r = self.call("post_totw", {"on": True})
        c = D.read_totw_cfg()
        self.assertEqual((c["on"], c["week"], c["seq"]), (True, week_key(), 1))
        name = next(t["name"] for t in D.totw_tracks() if t["id"] == c["track"])
        self.assertEqual(r["note"], "Saved. This week's track: %s." % name)
        self.assertEqual(self.posts, [], "Discord posts are off")
        st, r = self.call("post_totw", {"third": 0})
        self.assertEqual(r["note"], "Saved - the game picks it up within 10 seconds.")
        self.assertEqual(D.read_totw_cfg()["track"], c["track"], "the same week keeps its pick")

    def test_off_refuses_the_actions(self):
        self.write("tracks.tsv", TRACKS)
        for name, body in (("post_totw_pick", {"action": "again"}), ("post_totw_pick", {"action": "next", "id": "ring1"}),
                           ("post_totw_pick", {"action": "never", "id": "ring1"}), ("post_totw_remove", {"name": "Bob"})):
            st, r = self.call(name, body)
            self.assertEqual((st, r["error"]), (400, "Switch the track of the week on first."), body)
        self.assertFalse(os.path.exists(self.stats("totw.txt")))

    def test_pick_actions(self):
        self.write("tracks.tsv", TRACKS)
        self.on(maps="any", week=week_key(), track="ring1", seq=2, past=["ring1"])
        st, r = self.call("post_totw_pick", {"action": "again"})
        self.assertEqual(st, 200, r)
        c = D.read_totw_cfg()
        self.assertNotEqual(c["track"], "ring1")
        self.assertEqual((c["seq"], c["past"][-1]), (3, c["track"]))
        self.assertTrue(r["note"].startswith("Picked ") and r["note"].endswith(" for this week."))
        self.assertEqual(len(self.posts), 1)
        self.call("post_totw_pick", {"action": "again"})
        self.assertEqual(len(self.posts), 1, "at most one start post in 10 minutes")
        for body in ({"action": "next", "id": "tiny"}, {"action": "next", "id": "nomap"}, {"action": "next", "id": "gone"},
                     {"action": "next"}, {"action": "next", "id": "a b"}, {"action": "never", "id": "gone"}):
            self.assertEqual(self.call("post_totw_pick", body), (400, {"error": "Pick a track from the list"}), body)
        self.assertEqual(self.call("post_totw_pick", {"action": "pin"}), (400, {"error": "Pick a value from the list"}))
        self.assertEqual(self.call("post_totw_pick", {"action": "next", "id": "hill"}),
                         (200, {"ok": True, "note": "Hill sprint is picked for next week."}))
        self.assertEqual(D.read_totw_cfg()["pin"], "hill")
        self.assertEqual(self.call("post_totw_pick", {"action": "never", "id": "hill"}),
                         (200, {"ok": True, "note": "Hill sprint won't be picked any more."}))
        c = D.read_totw_cfg()
        self.assertEqual((c["pin"], c["never"]), ("", ["hill"]))
        self.assertEqual(self.call("post_totw_pick", {"action": "allow", "id": "hill"}),
                         (200, {"ok": True, "note": "Hill sprint can be picked again."}))
        self.call("post_totw_pick", {"action": "next", "id": "grid"})
        self.assertEqual(self.call("post_totw_pick", {"action": "unpin"}),
                         (200, {"ok": True, "note": "Next week's track is picked by the server again."}))
        self.assertEqual((D.read_totw_cfg()["pin"], D.read_totw_cfg()["never"]), ("", []))
        # only one track left: "No other track can be picked."
        self.write("tracks.tsv", TRACKS.split("\n")[0] + "\n")
        self.on(week=week_key(), track="ring1", seq=1)
        self.assertEqual(self.call("post_totw_pick", {"action": "again"}), (400, {"error": "No other track can be picked."}))

    def test_remove(self):
        self.on()
        for bad in ("", " Bob", "#Bob", "B\tob", "x" * 61, 5, None):
            self.assertEqual(self.call("post_totw_remove", {"name": bad}),
                             (400, {"error": "Type the player's name as the game shows it"}), bad)
        st, r = self.call("post_totw_remove", {"name": "Bob"})
        self.assertEqual((st, r["note"]), (200, "Took Bob's laps off this week's board. The game picks it up within 10 seconds."))
        self.call("post_totw_remove", {"name": "BOB"})                     # the same player: no second line
        self.assertEqual(D.read_totw_cfg()["drop"], [[week_key(), "Bob"]])
        # the board the card shows is last week's (the server was stopped over Monday): that week's line
        self.write("totw.tsv", totw_text([("all", "Ann", 60000, "", 1)], week=week_key(-7)))
        self.call("post_totw_remove", {"name": "Ann"})
        self.assertIn("drop=%s\tAnn\n" % week_key(-7), self.read("totw.txt"))
        # the card leaves her out at once
        d = self.call("get_totw")[1]
        self.assertEqual((d["week"]["key"], d["week"]["current"], d["week"]["boards"]), (week_key(-7), False, []))

    def test_start_again(self):
        good = totw_text([("all", "Bob", 61234, "covet", 100)])
        self.write("totw.tsv", good)
        self.assertEqual(self.call("post_totw_reset"), (409, {"error": "The file isn't damaged - nothing was changed."}))
        self.assertEqual(self.read("totw.tsv"), good)
        self.write("totw.tsv", good.replace("#end\n", ""))
        self.write("totw.tsv.tmp", "half")
        self.assertTrue(self.call("get_totw")[1]["damaged"])
        self.assertEqual(self.call("post_totw_reset"), (200, {"ok": True, "note": "Started the track of the week again from zero."}))
        self.assertFalse(os.path.exists(self.stats("totw.tsv")))
        self.assertFalse(os.path.exists(self.stats("totw.tsv.tmp")))
        self.assertEqual(self.read("totw.damaged.tsv"), good.replace("#end\n", ""))

    def test_the_card_data(self):
        self.write("tracks.tsv", TRACKS)
        self.write("laps.txt", "mode=on\n")
        wk = week_key()
        self.on(week=wk, track="ring1", seq=1, never=["grid"], first=100, second=50, third=0, drop=[[wk, "Zed"]])
        self.write("totw.tsv", totw_text([("all", "Bob", 61234, "covet", 100), ("all", "Ann", 61234, "covet", 90),
                                          ("all", "Zed", 50000, "covet", 5)]))
        self.write("totwpast.tsv", past_text([(week_key(-7), "hill", "Hill sprint", "italy", "all", False,
                                               [("all", 1, "Bob", 60000, "covet", 250, 3)])]))
        with mock.patch.object(D, "current_map", lambda: "utah"):
            st, d = self.call("get_totw", sess={"user": "owner", "role": "owner"})
        self.assertEqual(st, 200)
        self.assertEqual(set(d), {"on", "cfg", "plugin", "laps_on", "classes_on", "credits", "damaged", "unsaved", "webhook",
                                  "current_map", "can_map", "tracks", "week", "next", "history", "week_max", "wins_top"})
        self.assertEqual(set(d["cfg"]), {"on", "first", "second", "third", "min", "maps", "remind", "discord", "public", "pin", "never"})
        self.assertNotIn("drop", json.dumps(d["cfg"]))
        self.assertEqual((d["laps_on"], d["classes_on"], d["webhook"], d["can_map"], d["current_map"]), (True, False, True, True, "utah"))
        w = d["week"]
        self.assertEqual((w["key"], w["current"], w["started"], w["mode"], w["map_now"], w["track"]),
                         (wk, True, True, "all", True, {"id": "ring1", "name": "Ring", "map": "utah"}))
        self.assertEqual(w["ends"], D.totw_ends(wk))
        self.assertEqual(w["boards"], [{"cls": "all", "name": "All cars", "drivers": 2, "rows": [
            {"place": 1, "name": "Ann", "time": "1:01.234", "ms": 61234, "car": "covet", "t": 90},
            {"place": 2, "name": "Bob", "time": "1:01.234", "ms": 61234, "car": "covet", "t": 100}]}])
        tr = {t["id"]: t for t in d["tracks"]}
        self.assertEqual(tr["grid"]["never"], True)
        self.assertEqual((tr["tiny"]["long_enough"], tr["nomap"]["installed"], tr["modmap"]["installed"]), (False, False, True))
        self.assertEqual((tr["ring1"]["last_week"], tr["hill"]["last_week"], tr["modmap"]["last_week"]), (wk, week_key(-7), ""))
        self.assertEqual(d["next"], {"id": "ring1", "name": "Ring", "map": "utah", "pinned": False})   # the only one on utah
        self.assertEqual(d["week_max"], 150)
        self.assertEqual(d["wins_top"], [{"name": "Bob", "n": 1}])
        self.assertEqual(d["history"][0]["boards"][0]["name"], "All cars")
        # a viewer may not switch the map; the week before the dashboard's pick shows what was picked
        users = [{"name": "viewer1", "role": "viewer"}]
        with mock.patch.object(D, "find_user", lambda n: next((u for u in users if u["name"] == n), None)), \
                mock.patch.object(D, "user_role_for", lambda u, sid: u.get("role")):
            self.assertFalse(self.call("get_totw", sess={"user": "viewer1", "role": "viewer"})[1]["can_map"])
        self.on(week=wk, track="hill", seq=2)
        d = self.call("get_totw")[1]
        self.assertEqual((d["week"]["started"], d["week"]["track"]["id"], d["week"]["boards"]), (False, "hill", []))


class Profile(Base):
    def test_profile(self):
        t = D.now()
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in (
            {"t": t - 60, "ev": "join", "id": 1, "name": "Bob"},
            {"t": t - 50, "ev": "totwwin", "name": "Bob", "week": week_key(-7), "track": "Ring", "cls": "all", "place": 1,
             "ms": 61234, "reward": 250},
            {"t": t - 40, "ev": "totwwin", "name": "Bob", "week": week_key(-7), "track": "Ring", "cls": "<b>", "place": 1,
             "ms": 61234, "reward": 250})))
        self.write("totwpast.tsv", past_text([(week_key(-7), "ring1", "Ring", "utah", "all", False,
                                               [("all", 1, "Bob", 61234, "covet", 250, 3)])]))
        p = D.player_profile("bob")
        hist = [h for h in p["history"] if h["ev"] == "totwwin"]
        self.assertEqual(len(hist), 1)
        self.assertEqual({k: hist[0][k] for k in ("track", "cls", "place", "reward", "week", "time")},
                         {"track": "Ring", "cls": "all", "place": 1, "reward": 250, "week": week_key(-7), "time": "1:01.234"})
        self.assertEqual(p["totw_wins"], 1)
        self.assertEqual(D.player_profile("ann")["totw_wins"], 0)


class WithThePlugin(unittest.TestCase):
    """The dashboard writes totw.txt, the real plugin starts the week, counts laps, takes off a player the dashboard
    removed, closes the week and pays; the dashboard reads totw.tsv and totwpast.tsv back."""

    BODY = r'''
local G, L = esTestG, esTestLap
local W = G.totw
clock = realTime()
write("money.txt", "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\nbadge=0\n")
G.eco.cfgAt = -1e9 G.eco.load()
L.read = -1000 esLapTick()
W.cfgAt = -1e9 W.load() W.roll()
eq(W.week, "%(week)s", "the week") eq(W.track, "ring1") eq(W.mode, "all")
local t
for _, x in ipairs(L.tracks) do if x.id == "ring1" then t = x end end
L.onWeek(1, 0, "Alice", t, 65000, nil, "covet", { wall = clock - 30 })
L.onWeek(2, 0, "Bob", t, 61000, nil, "pessima", { wall = clock - 30 })
L.onWeek(4, 0, "Carol", t, 66000, nil, "", { wall = clock - 30 })
W.save(true)
'''

    BODY2 = r'''
local G = esTestG
local W = G.totw
clock = realTime()
write("money.txt", "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\nbadge=0\n")
G.eco.cfgAt = -1e9 G.eco.load()
esTestLap.read = -1000 esLapTick()
W.cfgAt = -1e9 W.load()
W.readCfg(clock)
eq(W.rows["all\tbob"], nil, "the dropped player is still on the board")
clock = W.ends("%(week)s") + 3600
W.cfgAt = -1e9 W.roll()
eq(W.week, "", "the week didn't close")
_print("BAL " .. G.eco.w["alice"].bal .. " " .. G.eco.w["carol"].bal .. " " .. tostring(G.eco.w["bob"] and G.eco.w["bob"].bal))
'''

    # a restart that finds the old board again (as after a crash between the history and the payment)
    BODY3 = r'''
local G = esTestG
local W = G.totw
clock = realTime()
write("money.txt", "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\nbadge=0\n")
G.eco.cfgAt = -1e9 G.eco.load()
W.cfgAt = -1e9 W.load()
eq(W.week, "%(week)s", "the old board is back")
clock = W.ends("%(week)s") + 7200
W.cfgAt = -1e9 W.roll()
eq(W.week, "", "the week didn't close")
_print("BAL " .. G.eco.w["alice"].bal .. " " .. G.eco.w["carol"].bal .. " " .. tostring(G.eco.w["bob"] and G.eco.w["bob"].bal))
'''

    def run_lua(self, d, data, body):
        script = os.path.join(d, "totw_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % body)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=120)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        self.assertIn("SEC-OK", out)
        return out

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-totw-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        with open(os.path.join(data, "tracks.tsv"), "w") as f:
            f.write(TRACKS)
        wk = D.chal_keys()[1]
        cfg = dict(D.totw_defaults(), on=True, week=wk, track="ring1", seq=1, min=2, never=["n%031d" % i for i in range(100)])
        D.write_totw_cfg(cfg, inst)
        self.run_lua(d, data, self.BODY % {"week": wk})
        st, damaged = D.read_totw(inst)
        self.assertFalse(damaged)
        self.assertEqual((st["week"], st["track"], st["seq"], st["mode"], st["tname"], st["map"]), (wk, "ring1", 1, "all", "Ring", "utah"))
        self.assertEqual([(r["cls"], r["name"], r["ms"], r["car"]) for r in D.totw_rank(st["rows"])],
                         [("all", "Bob", 61000, "pessima"), ("all", "Alice", 65000, "covet"), ("all", "Carol", 66000, "")])
        # an admin takes Bob off: the plugin drops his row and doesn't pay him at the end
        cfg = D.read_totw_cfg(inst)
        cfg["drop"] = [[wk, "Bob"]]
        D.write_totw_cfg(cfg, inst)
        with open(os.path.join(data, "totw.tsv"), "rb") as f:
            board = f.read()
        out = self.run_lua(d, data, self.BODY2 % {"week": wk})
        self.assertIn("BAL 250 100 nil", out)
        # the week is never paid twice: the old board back on disk, the plugin restarted, the history already there
        with open(os.path.join(data, "totw.tsv"), "wb") as f:
            f.write(board)
        with open(os.path.join(data, "totwpast.tsv"), encoding="utf-8") as f:
            self.assertIn("\nW\t%s\t" % wk, "\n" + f.read())
        out = self.run_lua(d, data, self.BODY3 % {"week": wk})
        self.assertIn("BAL 250 100 nil", out)
        self.assertEqual(D.read_totw(inst), (D._totw_empty(), False))
        past = D.read_totw_past(inst)
        self.assertEqual(len(past), 1)
        self.assertEqual((past[0]["week"], past[0]["track"], past[0]["name"], past[0]["late"]), (wk, "ring1", "Ring", False))
        self.assertEqual(past[0]["boards"], [{"cls": "all", "drivers": 2, "rows": [
            {"place": 1, "name": "Alice", "ms": 65000, "time": "1:05.000", "car": "covet", "reward": 250},
            {"place": 2, "name": "Carol", "ms": 66000, "time": "1:06.000", "car": "", "reward": 100}]}])
        # the results post the tick would make from it
        self.assertEqual(D.totw_results_text(past[0], D.read_totw_cfg(inst), D.read_classes_cfg("")),
                         "All cars: 🥇 **Alice** 1:05.000 · 🥈 **Carol** 1:06.000")


def parity_cases():
    """totw.tsv files (bytes) on which the plugin and the dashboard must agree: damaged or not, and what is kept."""
    wk = D.chal_keys()[1]
    good = totw_text([("all", "Bob", 61234, "covet", 100), ("all", "Ann", 60000, "", 7)], week=wk)
    rows = totw_text([("all", "BOB", 61234, "", 1), ("all", "bob", 1, "", 1), ("all", "Bo\x00b", 61234, "", 1),
                      ("all", "Bob ", 61234, "", 1), ("street", "Cid", 3000, "", 1), ("street", "Dan", 2999, "", 1),
                      ("Street", "Eve", 61234, "", 1), ("st_reet", "Fay", 61234, "", 1), ("all", "#Gus", 61234, "", 1),
                      ("all", "Hal", "6e4", "", 1), ("all", "Ida", "0x10", "", 1), ("all", "Jo", 61234, "", "1e999")], week=wk)
    big = totw_text([], week=wk).replace("#end\n", "")
    big = big + "#" + "x" * (D.TOTW_FILE_MAX - len(big) - 7) + "\n#end\n"
    return [
        good.encode(), good.replace("\n", "\r\n").encode(), good.replace("#end\n", "").encode(),
        good.replace("#end", "#end ").encode(), good.replace("\tall\tRing", "\tboth\tRing").encode(),
        good.replace("\t1\tall\tRing", "\t1 \tall\tRing").encode(), good.replace("\t1\tall\tRing", "\t1e3\tall\tRing").encode(),
        good.replace("#week\t%s\tring1\t1\tall\tRing\tutah\t0" % wk, "#week").encode(), rows.encode(),
        good.encode() + b"\x1a", big.encode(), (big + "#").encode(), big.replace("\n", "\r\n").encode(),
    ]


class Parity(unittest.TestCase):
    """The real plugin's G.totw.load and the dashboard's read_totw on the same bytes (needs Lua; on Windows this
    also checks the C library's text mode, which the plugin reads its files in there)."""

    BODY = r'''
local W = esTestG.totw
local i = 1
while true do
  local f = io.open(DIR .. "case" .. i .. ".bin", "rb")
  if not f then break end
  local b = f:read("a") f:close()
  local g = assert(io.open(DIR .. "totw.tsv", "wb")) g:write(b) g:close()
  W.load()
  local names = {}
  for _, r in pairs(W.paused and {} or W.rows) do names[#names + 1] = r.b .. "/" .. r.name .. "/" .. r.ms end
  table.sort(names)
  _print("CASE " .. i .. " " .. (W.paused and "damaged" or ("fine " .. W.week .. " " .. W.seq .. " " .. W.mode)) .. " " .. table.concat(names, ","))
  i = i + 1
end
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_same(self):
        d = tempfile.mkdtemp(prefix="es-totwp-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        cases = parity_cases()
        for i, b in enumerate(cases, 1):
            with open(os.path.join(data, "case%d.bin" % i), "wb") as f:
                f.write(b)
        script = os.path.join(d, "totw_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=120)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual(len(lua), len(cases), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        for i, b in enumerate(cases, 1):
            with open(os.path.join(data, "totw.tsv"), "wb") as f:
                f.write(b)
            st, damaged = D.read_totw(inst)
            names = ",".join(sorted("%s/%s/%d" % (x["cls"], x["name"], x["ms"]) for x in st["rows"]))
            mine = "damaged " if damaged else "fine %s %d %s " % (st["week"], st["seq"], st["mode"])
            self.assertEqual(mine + names, lua[str(i)], "case %d: %r" % (i, b[:120]))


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

    def test_roles_and_csrf(self):
        mod, view = self.user("totwmod", "moderator"), self.user("totwview", "viewer")
        st, d, _ = view.call("/api/totw")
        self.assertEqual(st, 200, d)
        self.assertFalse(d["can_map"])
        self.assertTrue(mod.call("/api/totw")[1]["can_map"])
        for who in (mod, view):
            self.assertEqual(who.call("/api/totw", {"on": True})[0], 403)
            self.assertEqual(who.call("/api/totw/pick", {"action": "unpin"})[0], 403)
            self.assertEqual(who.call("/api/totw/remove", {"name": "Bob"})[0], 403)
            self.assertEqual(who.call("/api/totw/reset", {})[0], 403)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        for path, body in (("/api/totw", {"on": True}), ("/api/totw/pick", {"action": "unpin"}),
                           ("/api/totw/remove", {"name": "Bob"}), ("/api/totw/reset", {})):
            self.assertEqual(nocsrf.call(path, body)[0], 403, path)
        self.assertEqual(self.read("totw.txt"), "")
        st, r, _ = self.owner.call("/api/totw", {"on": True, "discord": False})
        self.assertEqual(st, 200, r)
        st, r, _ = self.owner.call("/api/totw/remove", {"name": "Bob"})
        self.assertEqual(st, 200, r)
        self.assertIn("\tBob\n", self.read("totw.txt"))


if __name__ == "__main__":
    unittest.main()
