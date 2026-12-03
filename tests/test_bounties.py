"""Bounties on the dashboard's side (1.24.0): bounties.txt (the settings and the moderators' remove= lines), reading
the plugin's bounties.tsv, the collections in events.log and the five routes. The plugin's side is in
plugin_test.lua; the hand-over between the two is checked here with the real plugin when Lua is installed (and there
the credits are added up before and after every Remove and "Start again": the dashboard never makes credits).
Only the HTTP class needs Linux (or ES_HTTP_TESTS=1)."""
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
import test_profiles as TP
import test_sec_plugin as SP

FILES = ("bounties.txt", "bounties.tsv", "bounties.tsv.tmp", "bounties.damaged.tsv", "events.log", "games.txt", "money.txt")
CFG = "on=on\nmin=50\nmax=500\nfee=10\nper_placer=3\nper_target=3\nhours=72\ncap_day=500\nplayers=3\n"
T0 = 1764750000


def tsv(rows, end=True, day="2026-12-03"):
    out = ["#v\t1", "#day\t" + day] + ["\t".join(str(x) for x in r) for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


def brow(bid, by="Alice", on="Bob", held=90, fee=10, t=T0, until=T0 + 72 * 3600):
    return ("b", bid, by, on, held, fee, t, until)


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
        c = D.read_bounty_cfg()
        self.assertEqual(c, {"on": False, "min": 50, "max": 500, "fee": 10, "per_placer": 3, "per_target": 3, "hours": 72,
                             "cap_day": 500, "players": 3, "remove": [], "file": False})

    def test_round_trip(self):
        c = D.read_bounty_cfg()
        c.update(on=True, min=100, max=1000, fee=0, per_placer=1, per_target=10, hours=168, cap_day=0, players=8,
                 remove=["6750f1a2c3d4", "6750f1a2c3d5"])
        D.write_bounty_cfg(c)               # no bounties.tsv: every remove= line is kept
        text = self.read("bounties.txt")
        self.assertEqual(text, "# Managed by the dashboard (Games -> Bounties)\non=on\nmin=100\nmax=1000\nfee=0\nper_placer=1\n"
                               "per_target=10\nhours=168\ncap_day=0\nplayers=8\nremove=6750f1a2c3d4\nremove=6750f1a2c3d5\n")
        back = D.read_bounty_cfg()
        self.assertEqual(back, dict(c, file=True))

    def test_clamping_and_hostile_values(self):
        self.write("bounties.txt", "on = ON \nmin=5\nmax=abc\nfee=99\nhours=0x10\nplayers=1e1\nremove=SHOUT01\nremove=abc\n"
                                   "remove= 6750f1a2c3d4 \nremove=6750f1a2c3d4\nremove=6750f1a2c3d4x0000000\n")
        c = D.read_bounty_cfg()
        self.assertEqual((c["on"], c["min"], c["max"], c["fee"], c["hours"], c["players"], c["remove"]),
                         (True, 10, 500, 50, 72, 8, ["6750f1a2c3d4"]))
        self.write("bounties.txt", "min=400\nmax=100\n")
        c = D.read_bounty_cfg()
        self.assertEqual((c["min"], c["max"]), (100, 100))       # the most wins
        # write clamps what it is given, and never writes an id that isn't one
        D.write_bounty_cfg({"on": "yes", "min": 99999999, "fee": True, "hours": 0, "remove": ["BAD", 5, "x\nremove=aaaaaa"]})
        self.assertEqual(self.read("bounties.txt"), "# Managed by the dashboard (Games -> Bounties)\non=off\nmin=50\nmax=500\nfee=10\n"
                                                    "per_placer=3\nper_target=3\nhours=72\ncap_day=500\nplayers=3\n")

    def test_64_kb_cut(self):
        head = CFG + "remove=aaaaaa01\n"
        tail = "remove=aaaaaa02\n"
        filler = "# " + "x" * (D.BOUNTY_CFG_MAX - len(head) - 10) + "\n"
        self.assertGreater(len((head + filler + tail).encode()), D.BOUNTY_CFG_MAX)
        self.write("bounties.txt", head + filler + tail)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])          # the cut line is dropped
        exact = head + "# " + "x" * (D.BOUNTY_CFG_MAX - len(head) - len(tail) - 2) + "\n" + tail.rstrip("\n")
        self.assertEqual(len(exact.encode()), D.BOUNTY_CFG_MAX)
        self.write("bounties.txt", exact)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])
        self.write("bounties.txt", exact.replace("# x", "# ", 1) + "\n")
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01", "aaaaaa02"])

    def test_remove_lines_are_dropped_only_when_bounties_tsv_was_read_complete(self):
        c = D.read_bounty_cfg()
        c["remove"] = ["aaaaaa01", "aaaaaa02"]
        # missing (maybe the moment the plugin swaps it), damaged, or caught half written: every line stays
        for missing_or_bad in (None, tsv([brow("aaaaaa02")], end=False), "half"):
            if missing_or_bad is None:
                if os.path.exists(self.stats("bounties.tsv")):
                    os.remove(self.stats("bounties.tsv"))
            else:
                self.write("bounties.tsv", missing_or_bad)
            D.write_bounty_cfg(c)
            self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01", "aaaaaa02"], missing_or_bad)
        # complete: the line of the bounty that isn't open any more is dropped, the other kept
        self.write("bounties.tsv", tsv([brow("aaaaaa02")]))
        D.write_bounty_cfg(c)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa02"])
        # the .tmp while the plugin swaps the file in counts as complete
        os.remove(self.stats("bounties.tsv"))
        self.write("bounties.tsv.tmp", tsv([brow("aaaaaa01")]))
        D.write_bounty_cfg(c)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])

    def test_at_most_200_remove_lines_oldest_first_out(self):
        c = D.read_bounty_cfg()
        c["remove"] = ["%08x" % i for i in range(D.BOUNTY_REMOVE_MAX + 20)]
        D.write_bounty_cfg(c)
        rem = D.read_bounty_cfg()["remove"]
        self.assertEqual(len(rem), D.BOUNTY_REMOVE_MAX)
        self.assertNotIn("%08x" % 0, rem)
        self.assertIn("%08x" % (D.BOUNTY_REMOVE_MAX + 19), rem)
        # and the reader takes no more than 200 either
        self.write("bounties.txt", "".join("remove=%08x\n" % i for i in range(D.BOUNTY_REMOVE_MAX + 5)))
        self.assertEqual(len(D.read_bounty_cfg()["remove"]), D.BOUNTY_REMOVE_MAX)

    def test_constants_match_the_plugin(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        block = src[src.index("G.bounty = {"):src.index("function G.bounty.readCfg(")]
        keys = block[block.index("KEYS = {"):block.index("MAX = {")]
        self.assertEqual(dict((k, tuple(int(x) for x in v)) for k, *v in re.findall(r"(\w+) = \{ (\d+), (\d+), (\d+) \}", keys)),
                         D.BOUNTY_KEYS)
        m = re.search(r"MAX = \{ cfg = (\d+), bytes = 1024 \* 1024, open = (\d+), out = (\d+), day = (\d+), done = (\d+), "
                      r"remove = (\d+), list = \d+ \}", block)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(int(x) for x in m.groups()), (D.BOUNTY_CFG_MAX, D.BOUNTY_OPEN_MAX, D.BOUNTY_OUT_MAX,
                                                             D.BOUNTY_DAY_MAX, D.BOUNTY_ROWS_MAX, D.BOUNTY_REMOVE_MAX))
        self.assertEqual(D.BOUNTY_FILE_MAX, 1024 * 1024)
        # the defaults the plugin starts with before it reads bounties.txt are the same too
        c = re.search(r"c = \{ on = false, (.*?)\s+remove = \{\}", block, re.S).group(1)
        self.assertEqual(dict((k, int(v)) for k, v in re.findall(r"(\w+) = (\d+)", c)), {k: v[0] for k, v in D.BOUNTY_KEYS.items()})


class State(Base):
    def test_every_row_kind(self):
        self.assertEqual(D.read_bounties(), ({"open": [], "out": [], "done": {}, "complete": False}, False))   # no file
        rows = [brow("6750f1a2c3d4", t=T0 + 5), brow("6750f1a2c3d4", by="Eve"),            # the same id twice: the first
                brow("6750f1a2c3d5", by="Eve", on="Dan", held=180, fee=20, t=T0 + 1),
                brow("BAD000"), brow("aaaaaa01", by=" Alice"), brow("aaaaaa02", held="x"), ("b", "aaaaaa03", "Alice", "Bob", 1),
                brow("aaaaaa04", on="#x"), brow("aaaaaa05", by="A" * 61), brow("aaaaaa06", held=9e99),
                ("o", "Eve", T0), ("o", "EVE", T0), ("o", " Bad", T0), ("o", "Zed"),
                ("d", "alice", "bob"), ("p", "alice", "carol"), ("g", "Carol", 90), ("x", "unknown kind"),
                ("c", "Carol", 1, 90, T0 + 9), ("c", "CAROL", 5, 5, 5), ("c", "Dan", "x", 7), ("c", "#n", 1, 1, 1)]
        self.write("bounties.tsv", tsv(rows))
        st, bad = D.read_bounties()
        self.assertFalse(bad)
        self.assertTrue(st["complete"])
        self.assertEqual([(b["id"], b["by"], b["on"], b["held"], b["fee"], b["t"], b["until"]) for b in st["open"]],
                         [("aaaaaa06", "Alice", "Bob", D.BOUNTY_N_MAX, 10, T0, T0 + 72 * 3600),     # oldest first
                          ("6750f1a2c3d5", "Eve", "Dan", 180, 20, T0 + 1, T0 + 72 * 3600),
                          ("6750f1a2c3d4", "Alice", "Bob", 90, 10, T0 + 5, T0 + 72 * 3600)])
        self.assertEqual(st["out"], ["Eve", "Zed"])
        self.assertEqual(st["done"], {"carol": {"name": "Carol", "n": 1, "credits": 90, "last": T0 + 9},
                                      "dan": {"name": "Dan", "n": 0, "credits": 7, "last": 0}})

    def test_caps_and_damage(self):
        many = lambda kind, n: [(kind, "P%05d" % i, "Q", 1) for i in range(n)]
        fine = (tsv([brow("a%07x" % i) for i in range(D.BOUNTY_OPEN_MAX)]), tsv(many("o", D.BOUNTY_OUT_MAX)),
                tsv(many("d", 1000) + many("p", 999) + many("g", 1)), tsv(many("c", D.BOUNTY_ROWS_MAX)))
        for text in fine:
            self.write("bounties.tsv", text)
            self.assertFalse(D.read_bounties()[1], text[:40])
        broken = (tsv([brow("a%07x" % i) for i in range(D.BOUNTY_OPEN_MAX + 1)]), tsv(many("o", D.BOUNTY_OUT_MAX + 1)),
                  tsv(many("d", 1000) + many("p", 1000) + many("g", 1)), tsv(many("c", D.BOUNTY_ROWS_MAX + 1)),
                  tsv([brow("aaaaaa01")], end=False), tsv([brow("aaaaaa01")]).replace("#end", "#ending"),
                  tsv([brow("aaaaaa01")]).replace("#end", "#" + "x" * D.BOUNTY_FILE_MAX + "\n#end"))
        for text in broken:
            self.write("bounties.tsv", text)
            self.assertEqual(D.read_bounties(), ({"open": [], "out": [], "done": {}, "complete": False}, True), text[:40])
        # a bad b row still counts toward the cap, as in the plugin
        self.write("bounties.tsv", tsv([brow("a%07x" % i) for i in range(D.BOUNTY_OPEN_MAX)] + [brow("BAD")]))
        self.assertTrue(D.read_bounties()[1])
        # the .tmp while the plugin swaps the new one in
        os.remove(self.stats("bounties.tsv"))
        self.write("bounties.tsv.tmp", tsv([brow("aaaaaa07")]))
        self.assertEqual([b["id"] for b in D.read_bounties()[0]["open"]], ["aaaaaa07"])

    def test_windows_text_mode_and_a_bom(self):
        # on Windows the plugin reads in text mode: CR LF is one byte, and Ctrl-Z ends the file
        text = tsv([brow("aaaaaa01")])
        self.write("bounties.tsv", text.replace("Alice", "Alice\x1a"))
        self.assertEqual(D.read_bounties()[1], D.IS_WIN)
        big = text.replace("#end\n", "#" + "x" * (D.BOUNTY_FILE_MAX - len(text) - 2) + "\n#end\n")
        self.assertEqual(len(big.encode()), D.BOUNTY_FILE_MAX)
        self.write("bounties.tsv", big.replace("\n", "\r\n"))
        self.assertEqual(D.read_bounties()[1], not D.IS_WIN)
        self.write("bounties.tsv", "﻿" + text.replace("\n", "\r\n"))       # an editor's BOM and CR LF
        st, bad = D.read_bounties()
        self.assertFalse(bad)
        self.assertEqual([b["id"] for b in st["open"]], ["aaaaaa01"])

    def test_set_aside(self):
        self.assertFalse(D.bounties_set_aside())
        good = tsv([brow("aaaaaa01")])
        self.write("bounties.tsv", good)
        self.assertFalse(D.bounties_set_aside())
        self.assertEqual(self.read("bounties.tsv"), good)
        self.write("bounties.damaged.tsv", "an older one")
        self.write("bounties.tsv", good.replace("#end\n", ""))
        self.write("bounties.tsv.tmp", "half")
        self.assertTrue(D.bounties_set_aside())
        self.assertFalse(os.path.exists(self.stats("bounties.tsv")) or os.path.exists(self.stats("bounties.tsv.tmp")))
        self.assertEqual(self.read("bounties.damaged.tsv"), good.replace("#end\n", ""))
        self.assertFalse(D.read_bounties()[1])


class Recent(Base):
    def test_validation(self):
        t = D.now()
        good = {"ev": "bountypaid", "name": "Carol", "target": "Bob", "by": "Alice", "paid": 90, "id": "aaaaaa01"}
        self.events(dict(good, t=t - 100),
                    dict(good, t=t - 90, name=" Carol"), dict(good, t=t - 85, name="#x"), dict(good, t=t - 80, target=5),
                    dict(good, t=t - 75, by="B" * 61), dict(good, t=t - 70, paid=True), dict(good, t=t - 65, paid="x"),
                    {k: v for k, v in dict(good, t=t - 60).items() if k != "by"},
                    {k: v for k, v in dict(good, t=t - 55).items() if k != "paid"},
                    dict(good, t=t - 50, paid=10 ** 20), dict(good, t=t - 45, paid=0, name="Eve"),
                    dict(good, t=t - 40, ev="bounty"), dict(good, t=t - 8 * 86400, name="Old"))
        r = D.bounties_recent()
        self.assertEqual(r, [{"t": t - 45, "name": "Eve", "target": "Bob", "by": "Alice", "paid": 0},
                             {"t": t - 50, "name": "Carol", "target": "Bob", "by": "Alice", "paid": D.BOUNTY_N_MAX},
                             {"t": t - 100, "name": "Carol", "target": "Bob", "by": "Alice", "paid": 90}])

    def test_at_most_200(self):
        t = D.now()
        self.events(*[{"t": t - i, "ev": "bountypaid", "name": "P%d" % i, "target": "Bob", "by": "Alice", "paid": 9}
                      for i in range(250)])
        r = D.bounties_recent()
        self.assertEqual((len(r), r[0]["name"]), (200, "P0"))


class Remove(Base):
    """The Remove / Remove all writer (the route's logic, without HTTP)."""

    def setUp(self):
        super().setUp()
        self.write("money.txt", "on=on\n")
        self.write("bounties.txt", CFG)
        self.write("bounties.tsv", tsv([brow("aaaaaa01"), brow("aaaaaa02", by="Eve"), brow("aaaaaa03", by="Eve", on="Dan")]))

    def test_remove_and_clear(self):
        self.assertEqual(D.bounties_remove("remove", "aaaaaa01"), (200, "Removed - the credits go back within 10 seconds."))
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])
        self.assertIn("on=on\nmin=50\n", self.read("bounties.txt"))         # the settings are kept as they were
        # again: still one line
        self.assertEqual(D.bounties_remove("remove", "aaaaaa01")[0], 200)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])
        self.assertEqual(D.bounties_remove("clear", "Bob")[0], 200)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01", "aaaaaa02"])
        # clear matches the name exactly as the file keeps it
        self.assertEqual(D.bounties_remove("clear", "dan"), (400, "There's no open bounty on that player."))
        self.assertEqual(D.bounties_remove("clear", "Dan")[0], 200)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01", "aaaaaa02", "aaaaaa03"])

    def test_refusals(self):
        before = self.read("bounties.txt")
        for action, value, want in (("remove", "ffffff01", (400, "That bounty isn't open any more.")),
                                    ("remove", "BAD", (400, "Pick a value from the list")),
                                    ("remove", 5, (400, "Pick a value from the list")),
                                    ("remove", None, (400, "Pick a value from the list")),
                                    ("clear", "Zed", (400, "There's no open bounty on that player.")),
                                    ("clear", "Bob\tx", (400, "Pick a value from the list")),
                                    ("clear", "B" * 61, (400, "Pick a value from the list")),
                                    ("clear", " Bob", (400, "Pick a value from the list")),
                                    ("clear", None, (400, "Pick a value from the list")),
                                    ("fly", "aaaaaa01", (400, "Unknown action"))):
            self.assertEqual(D.bounties_remove(action, value), want, (action, value))
        self.write("bounties.tsv", tsv([brow("aaaaaa01")], end=False))
        self.assertEqual(D.bounties_remove("remove", "aaaaaa01"), (409, "The bounty file is damaged - start bounties again first."))
        self.assertEqual(D.bounties_remove("clear", "Bob")[0], 409)
        self.assertEqual(self.read("bounties.txt"), before)
        # no bounties.txt: a new one would say on=off, and the plugin would give every bounty back
        os.remove(self.stats("bounties.txt"))
        self.write("bounties.tsv", tsv([brow("aaaaaa01")]))
        self.assertEqual(D.bounties_remove("remove", "aaaaaa01"),
                         (409, "Bounties have no settings on this server yet - save the bounty settings first."))
        self.assertFalse(os.path.exists(self.stats("bounties.txt")))

    def test_credits_off_note(self):
        self.write("money.txt", "on=off\n")
        self.assertEqual(D.bounties_remove("remove", "aaaaaa01"), (200, "Removed - the credits go back once credits are on again."))


class Logic(Base):
    def test_routes(self):
        self.assertEqual(D.required_role("GET", "/api/bounties"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/bounties"))
        self.assertEqual((D.required_role("GET", "/api/bounties/list"), D.perm_group("GET", "/api/bounties/list")), ("moderator", "players"))
        self.assertIn("/api/bounties/list", D.MOD_GET)
        self.assertEqual((D.required_role("POST", "/api/bounties/remove"), D.perm_group("POST", "/api/bounties/remove")),
                         ("moderator", "players"))
        self.assertIn("/api/bounties/remove", D.MOD_WRITE)
        for path in ("/api/bounties", "/api/bounties/reset"):
            self.assertEqual((D.required_role("POST", path), D.perm_group("POST", path)), ("admin", "config"))
        for path in ("/api/bounties", "/api/bounties/remove", "/api/bounties/reset"):
            self.assertIn(path, D.ACTION_LABELS)
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", path), None)), path)
        for path in ("/api/bounties", "/api/bounties/list"):
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("GET", path), None)), path)
        for name in ("get_bounties_remove", "get_bounties_reset", "post_bounties_list"):
            self.assertIsNone(getattr(D.Handler, name, None), name)
        self.assertEqual(D.describe_action("/api/bounties", {"on": True, "fee": 5}), "Changed bounties")
        self.assertEqual(D.describe_action("/api/bounties/reset", {}), "Started bounties again from zero")
        self.assertEqual(D.describe_action("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"}), "Bounties: remove")
        self.assertEqual(D.describe_action("/api/bounties/remove", {"action": "clear", "player": "Bob"}), "Bounties: clear Bob")
        for k in ("id", "fee", "min", "max", "cap_day"):
            self.assertNotIn(k, D.SAFE_FIELDS)

    def test_backups_carry_the_files(self):
        for name in ("bounties.txt", "bounties.tsv"):
            self.assertTrue(D.GAMES_RE.fullmatch(name), name)


def lua_cfg(c):
    return "%s %d %d %d %d %d %d %d %d %s" % ("on" if c["on"] else "off", c["min"], c["max"], c["fee"], c["per_placer"],
                                             c["per_target"], c["hours"], c["cap_day"], c["players"], ",".join(sorted(c["remove"])))


class Parity(unittest.TestCase):
    """The real plugin's G.bounty.readCfg and G.bounty.load against the dashboard's readers, on the same files (needs
    Lua; on Windows this also checks the C library's text mode, which the plugin reads its files in there)."""

    BODY = r'''
local B = esTestG.bounty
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
  copy("cfg" .. i .. ".bin", "bounties.txt")
  B.cfgAt = -1e9
  B.readCfg(os.time())
  local c, rem = B.c, {}
  for id in pairs(c.remove) do rem[#rem + 1] = id end
  table.sort(rem)
  _print(string.format("CASE %d %s %d %d %d %d %d %d %d %d %s", i, c.on and "on" or "off", c.min, c.max, c.fee, c.per_placer,
    c.per_target, c.hours, c.cap_day, c.players, table.concat(rem, ",")))
  i = i + 1
end
i = 1
while true do
  local f = io.open(DIR .. "tsv" .. i .. ".bin", "rb")
  if not f then break end
  f:close()
  copy("tsv" .. i .. ".bin", "bounties.tsv")
  B.paused = false
  B.load()
  local open, out, done = {}, {}, {}
  if not B.paused then
    for _, x in ipairs(B.open) do open[#open + 1] = string.format("%s/%s/%s/%d/%d/%d/%d", x.id, x.by, x.on, x.held, x.fee, x.t, x.untilT) end
    for _, r in pairs(B.out) do out[#out + 1] = r.name end
    for _, r in pairs(B.done) do done[#done + 1] = string.format("%s/%d/%d/%d", r.name, r.n, r.credits, r.last) end
  end
  table.sort(out) table.sort(done)
  _print("TSV " .. i .. " " .. (B.paused and "damaged" or "fine") .. " " .. table.concat(open, ",") .. " | " ..
    table.concat(out, ",") .. " | " .. table.concat(done, ","))
  i = i + 1
end
'''

    @staticmethod
    def cfg_cases():
        big = CFG + "remove=aaaaaa01\n# " + "x" * (D.BOUNTY_CFG_MAX - len(CFG) - 40) + "\nremove=aaaaaa02\n"
        return [CFG, "on = ON \nmin=5\nmax=abc\nfee=99\nhours=0x10\nplayers=1e1\ncap_day=-3\nper_placer= \v7\t\n",
                "min=400\nmax=100\nfee=2.9\nper_target=10.5\n", "on=off\nremove=SHOUT01\nremove=abc\nremove= 6750f1a2c3d4 \n"
                "remove=6750f1a2c3d4\nremove=6750f1a2c3d4x0000000\nremove=0123456789abcdef\n",
                "".join("remove=%08x\n" % i for i in range(D.BOUNTY_REMOVE_MAX + 5)), big, "﻿on=on\r\nfee=0\r\n"]

    @staticmethod
    def tsv_cases():
        rows = [brow("6750f1a2c3d4", t=T0 + 5), brow("6750f1a2c3d4", by="Eve"), brow("6750f1a2c3d5", by="Eve", on="Dan", held=180, fee=20, t=T0 + 1),
                brow("BAD000"), brow("aaaaaa01", by=" Alice"), brow("aaaaaa02", held="x"), ("b", "aaaaaa03", "Alice", "Bob", 1),
                brow("aaaaaa04", on="#x"), brow("aaaaaa05", by="A" * 61), brow("aaaaaa06", held=9e99), brow("aaaaaa08", held="12 "),
                ("o", "Eve", T0), ("o", "EVE", T0), ("o", " Bad", T0), ("o", "Zed"), ("d", "alice", "bob"), ("g", "Carol", 90),
                ("c", "Carol", 1, 90, T0 + 9), ("c", "CAROL", 5, 5, 5), ("c", "Dan", "x", 7), ("c", "Ödön", 2, 3, 4)]
        good = tsv(rows)
        many = lambda kind, n: [(kind, "P%05d" % i, "Q", 1) for i in range(n)]
        big = tsv([brow("aaaaaa01")])
        big = big.replace("#end\n", "#" + "x" * (D.BOUNTY_FILE_MAX - len(big) - 2) + "\n#end\n")
        return [good.encode(), good.replace("\n", "\r\n").encode(), tsv(rows, end=False).encode(),
                good.replace("Alice", "Alice\x1a", 1).encode(), good.encode() + b"\x1a", good.replace("#end", "#end ").encode(),
                tsv([brow("a%07x" % i) for i in range(D.BOUNTY_OPEN_MAX + 1)]).encode(),
                tsv(many("o", D.BOUNTY_OUT_MAX + 1)).encode(), tsv(many("d", 1000) + many("p", 1001)).encode(),
                tsv(many("c", D.BOUNTY_ROWS_MAX)).encode(), big.encode(), big.replace("\n", "\r\n").encode(), (big + "#").encode(),
                ("﻿" + good).encode()]

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_same(self):
        d = tempfile.mkdtemp(prefix="es-bntp-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        cfgs, tsvs = self.cfg_cases(), self.tsv_cases()
        for i, c in enumerate(cfgs, 1):
            with open(os.path.join(data, "cfg%d.bin" % i), "wb") as f:
                f.write(c.encode("utf-8"))
        for i, b in enumerate(tsvs, 1):
            with open(os.path.join(data, "tsv%d.bin" % i), "wb") as f:
                f.write(b)
        script = os.path.join(d, "bounty_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=180)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        tot = dict(re.findall(r"^TSV (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual((len(lua), len(tot)), (len(cfgs), len(tsvs)), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        for i, c in enumerate(cfgs, 1):
            with open(os.path.join(data, "bounties.txt"), "wb") as f:
                f.write(c.encode("utf-8"))
            self.assertEqual(lua_cfg(D.read_bounty_cfg(inst)).rstrip(" "), lua[str(i)].rstrip(" "), "case %d: %r" % (i, c[:200]))
        for i, b in enumerate(tsvs, 1):
            with open(os.path.join(data, "bounties.tsv"), "wb") as f:
                f.write(b)
            st, damaged = D.read_bounties(inst)
            mine = "%s %s | %s | %s" % ("damaged" if damaged else "fine",
                                        ",".join("%s/%s/%s/%d/%d/%d/%d" % (x["id"], x["by"], x["on"], x["held"], x["fee"], x["t"], x["until"])
                                                 for x in st["open"]),
                                        ",".join(sorted(st["out"])),
                                        ",".join(sorted("%s/%d/%d/%d" % (x["name"], x["n"], x["credits"], x["last"]) for x in st["done"].values())))
            self.assertEqual(mine, tot[str(i)], "bounties.tsv case %d: %r" % (i, b[:120]))


class WithThePlugin(unittest.TestCase):
    """The hand-over with the real plugin, over several runs of it (as server restarts): it places bounties and
    writes bounties.tsv, the dashboard reads them the same; a Remove and a Remove all written by the dashboard are
    given back to the placers within 10 seconds; "Start again" on a damaged file. The credits are added up at every
    step: wallets plus what sits in open bounties never grows (only the fee leaves, and the held credits of a
    damaged file that was started again)."""

    BODY = r'''
local G, B, E = esTestG, esTestG.bounty, esTestG.eco
local phase = read("phase.txt"):match("%d+")
MP.IsPlayerGuest = function() return false end
write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\n") G.cfgNow()
E.load() E.cfgAt = -1e9 E.readCfg(clock)
B.load() B.cfgAt = -1e9 B.readCfg(clock)
local function wallets() local s = 0 for _, r in pairs(E.w) do s = s + r.bal end return s end
local function show(tag)
  local held, names = 0, {}
  for _, x in ipairs(B.open) do held = held + x.held end
  for _, r in pairs(E.w) do names[#names + 1] = string.format("%s=%d", r.name, r.bal) end
  table.sort(names)
  _print(string.format("%s WALLETS %d HELD %d %s", tag, wallets(), held, table.concat(names, ",")))
  for _, x in ipairs(B.open) do _print(string.format("%s OPEN %s/%s/%s/%d/%d/%d/%d", tag, x.id, x.by, x.on, x.held, x.fee, x.t, x.untilT)) end
end
if phase == "1" then
  eq(B.on(), true, "bounties on from the dashboard's bounties.txt")
  eq(E.on(), true, "credits on")
  for _, n in ipairs({ "Alice", "Bob", "Boss", "Carol" }) do local r = E.wallet(n, true) r.bal, r.owner = 1000, 1000 end
  E.dirty = true
  E.save(true)
  show("BEFORE")
  for _, w in ipairs({ { 1, "Alice", "/bounty Bob 100" }, { 4, "Carol", "/bounty Bob 200" }, { 4, "Carol", "/bounty Alice 50" } }) do
    for _ = 1, 2 do clock = clock + 3 chats = {} esOnChat(w[1], w[2], w[3]) end
    assert(to(w[1]):find("Bounty placed", 1, true), to(w[1]))
  end
  show("AFTER")
else
  eq(B.paused, false, "paused")
  show("BEFORE")
  -- phase 5: long enough for two reads of on=off and the minute after them
  for _ = 1, (phase == "5" and 130 or 12) do clock = clock + 1 esGameTick() end
  show("AFTER")
end
'''

    def run_plugin(self, d, data, phase):
        with open(os.path.join(data, "phase.txt"), "w") as f:
            f.write(str(phase))
        script = os.path.join(d, "bounty_hand.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        out = {}
        for tag in ("BEFORE", "AFTER"):
            m = re.search(r"^%s WALLETS (\d+) HELD (\d+) (\S*)\r?$" % tag, r.stdout, re.M)
            self.assertIsNotNone(m, r.stdout)
            out[tag] = {"wallets": int(m.group(1)), "held": int(m.group(2)),
                        "bal": dict(x.split("=") for x in m.group(3).split(",") if x),
                        "open": re.findall(r"^%s OPEN (\S+)\r?$" % tag, r.stdout, re.M)}
        return out

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_uses_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-bntw-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        with open(os.path.join(data, "money.txt"), "w", encoding="utf-8", newline="") as f:
            f.write("on=on\nminute=0\nstart=0\n")
        cfg = D.read_bounty_cfg(inst)
        cfg["on"] = True
        D.write_bounty_cfg(cfg, inst)
        flat = lambda st: ["%s/%s/%s/%d/%d/%d/%d" % (x["id"], x["by"], x["on"], x["held"], x["fee"], x["t"], x["until"]) for x in st["open"]]

        # 1: three bounties placed in the game; the dashboard reads bounties.tsv the same as the plugin keeps it
        r = self.run_plugin(d, data, 1)
        self.assertEqual(r["BEFORE"]["wallets"] + r["BEFORE"]["held"], 4000)
        self.assertEqual((r["AFTER"]["wallets"], r["AFTER"]["held"]), (4000 - 350, 90 + 180 + 45))     # the fees (35) left the game
        st, damaged = D.read_bounties(inst)
        self.assertFalse(damaged)
        self.assertEqual(flat(st), r["AFTER"]["open"])
        ids = {x["by"] + ">" + x["on"]: x["id"] for x in st["open"]}
        total = r["AFTER"]["wallets"] + r["AFTER"]["held"]

        # 2: a moderator's Remove of Alice's bounty: back to Alice within 10 seconds, nothing else changes
        self.assertEqual(D.bounties_remove("remove", ids["Alice>Bob"], inst), (200, "Removed - the credits go back within 10 seconds."))
        r = self.run_plugin(d, data, 2)
        self.assertEqual(r["BEFORE"]["open"], flat(st))
        self.assertEqual(int(r["AFTER"]["bal"]["Alice"]), int(r["BEFORE"]["bal"]["Alice"]) + 90)
        self.assertEqual(r["AFTER"]["bal"]["Carol"], r["BEFORE"]["bal"]["Carol"])
        self.assertEqual(r["AFTER"]["wallets"] + r["AFTER"]["held"], total, "credits made or lost by a Remove")
        st = D.read_bounties(inst)[0]
        self.assertEqual(sorted(x["id"] for x in st["open"]), sorted([ids["Carol>Bob"], ids["Carol>Alice"]]))
        # the next save drops the line of the bounty that was given back (bounties.tsv read complete)
        D.write_bounty_cfg(D.read_bounty_cfg(inst), inst)
        self.assertEqual(D.read_bounty_cfg(inst)["remove"], [])

        # 3: Remove all on Bob (one left there): back to Carol; her bounty on Alice stays
        self.assertEqual(D.bounties_remove("clear", "Bob", inst)[0], 200)
        r = self.run_plugin(d, data, 3)
        self.assertEqual(int(r["AFTER"]["bal"]["Carol"]), int(r["BEFORE"]["bal"]["Carol"]) + 180)
        self.assertEqual([x.split("/")[0] for x in r["AFTER"]["open"]], [ids["Carol>Alice"]])
        self.assertEqual(r["AFTER"]["wallets"] + r["AFTER"]["held"], total, "credits made or lost by a Remove all")
        # the line stays in the file: applied again, it finds nothing open and gives nothing
        self.assertEqual(D.read_bounty_cfg(inst)["remove"], [ids["Carol>Bob"]])
        r2 = self.run_plugin(d, data, 3)
        self.assertEqual(r2["AFTER"]["bal"], r["AFTER"]["bal"])

        # 4: a damaged bounties.tsv, started again on the dashboard: the held credits are lost, none are made
        path = os.path.join(data, "bounties.tsv")
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace("#end", ""))
        self.assertTrue(D.read_bounties(inst)[1])
        self.assertEqual(D.bounties_remove("clear", "Alice", inst)[0], 409)
        self.assertTrue(D.bounties_set_aside(inst))
        r = self.run_plugin(d, data, 4)
        self.assertEqual((r["AFTER"]["open"], r["AFTER"]["held"]), ([], 0))
        self.assertEqual(r["AFTER"]["bal"], r2["AFTER"]["bal"], "a wallet changed when the file was started again")
        self.assertEqual(r["AFTER"]["wallets"], total - 45)

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_turning_bounties_off_on_the_dashboard_gives_every_bounty_back(self):
        d = tempfile.mkdtemp(prefix="es-bnto-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        with open(os.path.join(data, "money.txt"), "w", encoding="utf-8", newline="") as f:
            f.write("on=on\nminute=0\nstart=0\n")
        cfg = D.read_bounty_cfg(inst)
        cfg["on"] = True
        D.write_bounty_cfg(cfg, inst)
        r = self.run_plugin(d, data, 1)
        total = r["AFTER"]["wallets"] + r["AFTER"]["held"]
        self.assertEqual((total, len(r["AFTER"]["open"])), (4000 - 35, 3))
        # the admin's save with the switch off (as POST /api/bounties writes it)
        cfg = D.read_bounty_cfg(inst)
        cfg["on"] = False
        D.write_bounty_cfg(cfg, inst)
        r = self.run_plugin(d, data, 5)
        self.assertEqual((r["AFTER"]["open"], r["AFTER"]["held"]), ([], 0))
        self.assertEqual(r["AFTER"]["wallets"], total, "credits made or lost when bounties were turned off")
        self.assertEqual(int(r["AFTER"]["bal"]["Alice"]), int(r["BEFORE"]["bal"]["Alice"]) + 90)
        self.assertEqual(int(r["AFTER"]["bal"]["Carol"]), int(r["BEFORE"]["bal"]["Carol"]) + 180 + 45)
        self.assertEqual(D.read_bounties(inst)[0]["open"], [])
        # run again: nothing more comes back
        r2 = self.run_plugin(d, data, 5)
        self.assertEqual(r2["AFTER"]["bal"], r["AFTER"]["bal"])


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

    def role(self, perms):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Bounty " + perms[0], "perms": perms})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        return r["id"]

    def last_action(self, who, start):
        for _ in range(250):
            rows = [a for a in D.read_activity(20) if a.get("who") == who]
            if rows and rows[0]["action"].startswith(start):
                return rows[0]["action"]
            time.sleep(0.02)
        self.fail("no activity line starting with %r: %r" % (start, D.read_activity(5)))

    def test_get_works_for_a_viewer_names_nobody_and_writes_nothing(self):
        view = self.user("bntview", "viewer")
        before = sorted(os.listdir(D.INSTANCES["main"].STATS_DIR))
        st, d, _ = view.call("/api/bounties")
        self.assertEqual(st, 200, d)
        self.assertEqual(d["cfg"], {"on": False, "min": 50, "max": 500, "fee": 10, "per_placer": 3, "per_target": 3, "hours": 72,
                                    "cap_day": 500, "players": 3})
        self.assertEqual((d["on"], d["open_n"], d["held"], d["paid7"], d["damaged"], d["unsaved"]),
                         (False, 0, 0, {"n": 0, "credits": 0}, False, []))
        self.assertEqual(d["limits"]["fee"], [0, 50])
        self.assertEqual(sorted(os.listdir(D.INSTANCES["main"].STATS_DIR)), before, "a GET wrote a file")
        # with bounties and collections there: numbers only
        t = D.now()
        self.write("bounties.txt", CFG + "remove=aaaaaa01\n")
        self.write("bounties.tsv", tsv([brow("aaaaaa01", by="Alice", on="Bob"), brow("aaaaaa02", by="Eve", on="Dan", held=180)]
                                       + [("o", "Zed", 1), ("c", "Carol", 1, 90, 1)]))
        self.events({"t": t - 5, "ev": "bountypaid", "name": "Carol", "target": "Bob", "by": "Alice", "paid": 90, "id": "aaaaaa09"})
        self.write("money.txt", "on=on\nstart=100\n")
        before = {n: os.path.getmtime(self.stats(n)) for n in ("bounties.txt", "bounties.tsv")}
        st, d, _ = view.call("/api/bounties")
        self.assertEqual((d["on"], d["open_n"], d["held"], d["paid7"], d["credits"], d["start"]),
                         (True, 2, 270, {"n": 1, "credits": 90}, True, 100))
        for name in ("Alice", "Bob", "Eve", "Dan", "Carol", "Zed", "aaaaaa01"):
            self.assertNotIn(name, json.dumps(d), name)
        self.assertEqual({n: os.path.getmtime(self.stats(n)) for n in before}, before)
        # the list is for moderators (and custom roles with "Players")
        self.assertEqual(view.call("/api/bounties/list")[0], 403)
        mod = self.user("bntmod", "moderator")
        st, d, _ = mod.call("/api/bounties/list")
        self.assertEqual(st, 200, d)
        self.assertEqual([(x["id"], x["by"], x["on"], x["held"], x["removing"]) for x in d["open"]],
                         [("aaaaaa01", "Alice", "Bob", 90, True), ("aaaaaa02", "Eve", "Dan", 180, False)])
        self.assertEqual((d["out_n"], [x["name"] for x in d["recent"]]), (1, ["Carol"]))
        pl, cf = self.user("bntplayers", self.role(["players"])), self.user("bntconfig", self.role(["config"]))
        self.assertEqual(pl.call("/api/bounties/list")[0], 200)
        self.assertEqual(cf.call("/api/bounties/list")[0], 403)

    def test_settings(self):
        st, r, _ = self.owner.call("/api/bounties", {"on": True, "fee": 20, "cap_day": 0})
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds."), r)
        text = self.read("bounties.txt")
        for line in ("on=on", "min=50", "fee=20", "cap_day=0", "players=3"):
            self.assertIn(line + "\n", text)
        st, r, _ = self.owner.call("/api/bounties", {"on": False})
        self.assertEqual(r["note"], "Saved - bounties are off. Open bounties go back to the players who placed them within a minute "
                                    "while credits are on.")
        c = D.read_bounty_cfg()
        self.assertEqual((c["on"], c["fee"], c["cap_day"]), (False, 20, 0))
        before = self.read("bounties.txt")
        for bad, err in (({"on": "yes"}, "Pick a value from the list"), ({"fee": 51}, "Pick a value in the allowed range"),
                         ({"fee": True}, "Pick a value in the allowed range"), ({"min": 9}, "Pick a value in the allowed range"),
                         ({"hours": 1.5}, "Pick a value in the allowed range"), ({"players": "1e1"}, "Pick a value in the allowed range"),
                         ({"min": 600}, "The least bounty can't be more than the most."),
                         ({"min": 300, "max": 200}, "The least bounty can't be more than the most.")):
            st, r, _ = self.owner.call("/api/bounties", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("bounties.txt"), before)

    def test_a_settings_save_right_after_a_remove_keeps_the_remove_line(self):
        self.write("money.txt", "on=on\n")
        self.write("bounties.txt", CFG)
        self.write("bounties.tsv", tsv([brow("aaaaaa01"), brow("aaaaaa02", by="Eve")]))
        mod = self.user("bntrem", "moderator")
        st, r, _ = mod.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"})
        self.assertEqual((st, r.get("note")), (200, "Removed - the credits go back within 10 seconds."), r)
        self.assertEqual(self.last_action("bntrem", "Bounties"), "Bounties: remove")
        st, r, _ = self.owner.call("/api/bounties", {"fee": 5})
        self.assertEqual(st, 200, r)
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01"])          # the id is still open in bounties.tsv
        self.assertIn("fee=5\n", self.read("bounties.txt"))
        st, r, _ = mod.call("/api/bounties/remove", {"action": "clear", "player": "Bob"})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.last_action("bntrem", "Bounties: clear"), "Bounties: clear Bob")
        self.assertEqual(D.read_bounty_cfg()["remove"], ["aaaaaa01", "aaaaaa02"])
        for body, want in (({"action": "remove", "id": "ffffff01"}, (400, "That bounty isn't open any more.")),
                           ({"action": "clear", "player": "Zed"}, (400, "There's no open bounty on that player.")),
                           ({"action": "clear", "player": "Bob\tx"}, (400, "Pick a value from the list")),
                           ({"action": "clear", "player": "B" * 61}, (400, "Pick a value from the list")),
                           ({"action": "zap"}, (400, "Unknown action"))):
            st, r, _ = mod.call("/api/bounties/remove", body)
            self.assertEqual((st, r.get("error")), want, body)
        self.write("money.txt", "on=off\n")
        self.write("bounties.tsv", tsv([brow("aaaaaa03")]))
        st, r, _ = mod.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa03"})
        self.assertEqual((st, r.get("note")), (200, "Removed - the credits go back once credits are on again."))
        self.write("bounties.tsv", tsv([brow("aaaaaa03")], end=False))
        st, r, _ = mod.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa03"})
        self.assertEqual((st, r.get("error")), (409, "The bounty file is damaged - start bounties again first."))

    def test_roles_and_csrf(self):
        self.write("bounties.txt", CFG)
        self.write("bounties.tsv", tsv([brow("aaaaaa01")]))
        view, mod = self.user("bntv", "viewer"), self.user("bntm", "moderator")
        for who in (view, mod):
            for path, body in (("/api/bounties", {"on": True}), ("/api/bounties/reset", {})):
                self.assertEqual(who.call(path, body)[0], 403, path)
        self.assertEqual(view.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"})[0], 403)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        self.assertEqual(nocsrf.call("/api/bounties", {"on": False})[0], 403)
        self.assertEqual(nocsrf.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"})[0], 403)
        self.assertEqual(nocsrf.call("/api/bounties/reset", {})[0], 403)
        self.assertEqual(self.read("bounties.txt"), CFG)
        cfgc, plc = self.user("bntcfg", self.role(["config"])), self.user("bntpl", self.role(["players"]))
        self.assertEqual(plc.call("/api/bounties", {"on": True})[0], 403)
        self.assertEqual(cfgc.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"})[0], 403)
        adm = self.user("bnta", "admin")
        self.assertEqual(adm.call("/api/bounties", {"fee": 11})[0], 200)
        self.assertEqual(adm.call("/api/bounties/reset", {})[0], 409)          # allowed, but the file is fine
        self.assertEqual(cfgc.call("/api/bounties", {"fee": 12})[0], 200)
        self.assertEqual(self.last_action("bntcfg", "Changed"), "Changed bounties")
        self.assertEqual(plc.call("/api/bounties/remove", {"action": "remove", "id": "aaaaaa01"})[0], 200)
        self.assertEqual(self.owner.call("/api/bounties", {"on": True})[0], 200)

    def test_reset(self):
        st, r, _ = self.owner.call("/api/bounties/reset", {})
        self.assertEqual((st, r.get("error")), (409, "The bounty file is fine - nothing to do."))
        self.write("bounties.tsv", tsv([brow("aaaaaa01")]))
        self.assertEqual(self.owner.call("/api/bounties/reset", {})[0], 409)
        self.write("bounties.tsv", tsv([brow("aaaaaa01")], end=False))
        self.assertTrue(self.owner.call("/api/bounties")[1]["damaged"])
        st, r, _ = self.owner.call("/api/bounties/reset", {})
        self.assertEqual((st, r.get("note")), (200, "Moved the damaged file aside - bounties start again from zero."))
        self.assertFalse(os.path.exists(self.stats("bounties.tsv")))
        self.assertTrue(os.path.exists(self.stats("bounties.damaged.tsv")))
        self.assertEqual(self.last_action("owner", "Started bounties"), "Started bounties again from zero")


class PublicPage(TP.Base):
    """Test 7 (WP4): the "Bounties collected: {}" line on a player's public page - only the bounties the player
    collected, never bounties on the player or who placed one; a look-alike spelling never lends its count."""
    LINE = "Bounties collected: "

    def setUp(self):
        super().setUp()
        for name in ("bounties.tsv", "bounties.tsv.tmp", "bounties.txt", "jobs.tsv"):
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)

    def page(self, slug):
        card = self.snap()["by_slug"][slug]
        return card, D.render_player_page(card, self.inst)

    def test_the_line_only_for_bounties_collected(self):
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on()
        for slug in (TP.SLUGS["alice"], TP.SLUGS["bob"]):           # no bounties.tsv: 0 for everyone, no line
            card, html_ = self.page(slug)
            self.assertIs(type(card["bounty"]), int)
            self.assertEqual(card["bounty"], 0)
            self.assertNotIn(self.LINE, html_)
        # Alice collected 2 (her row in another case); an open bounty Carol put on Bob, and Bob opted out: nothing of
        # it shows on Bob's page or in his card
        self.write("bounties.tsv", tsv([brow("6750f1a2c3d4", by="Carol", on="Bob", held=4321), ("o", "Bob", T0),
                                        ("g", "ALICE", 180), ("c", "ALICE", 2, 180, T0 + 9)]))
        card, html_ = self.page(TP.SLUGS["alice"])
        self.assertEqual(card["bounty"], 2)
        self.assertIn('<p style="margin:0">Bounties collected: 2</p>', html_)      # the Games section with only this line
        self.assertIn("<h2>Games</h2>", html_)
        self.assertEqual(html_.count(self.LINE), 1)
        self.assertNotIn("180", html_)                                             # never the credits
        card, html_ = self.page(TP.SLUGS["bob"])
        self.assertEqual(card["bounty"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertNotIn("<h2>Games</h2>", html_)
        blob = json.dumps(card) + html_
        for word in ("Carol", "4321", "6750f1a2c3d4", "ounty on", "Bounties on"):
            self.assertNotIn(word, blob)
        self.assertEqual(sorted(k for k in card if "bount" in k), ["bounty"])
        # under the deliveries line when there is one
        self.write("jobs.tsv", "#v\t1\nAlice\t3\t7200\t180\t%d\n#end\n" % D.now())
        _, html_ = self.page(TP.SLUGS["alice"])
        self.assertIn('Deliveries made: 3</p><p style="margin:8px 0 0">Bounties collected: 2</p>', html_)

    def test_a_damaged_file_or_odd_numbers(self):
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        self.write("bounties.tsv", tsv([("c", "Alice", 2, 180, T0)], end=False))     # damaged: 0, the page still shows
        card, html_ = self.page(TP.SLUGS["alice"])
        self.assertEqual(card["bounty"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertIn("<h1><bdi>Alice</bdi></h1>", html_)
        for n, want in (("1e999", D.BOUNTY_N_MAX), ("nan", 0), ("-5", 0), ("7.5", 7), ("0", 0)):
            self.write("bounties.tsv", tsv([("c", "Alice", n, 1, T0)]))
            card, html_ = self.page(TP.SLUGS["alice"])
            self.assertIs(type(card["bounty"]), int, n)
            self.assertEqual(card["bounty"], want, n)
            self.assertEqual(self.LINE in html_, want > 0, n)
        # a card with a hostile value (not a whole number above 0) shows no line
        for bad in (True, -1, 2.5, "3", None):
            self.assertNotIn(self.LINE, D.render_player_page(dict(card, bounty=bad), self.inst))

    def test_a_look_alike_spelling_never_lends_its_count(self):
        kelvin = "\u212aevin"                 # lower-cases to "kevin" in Python, not in Lua
        self.played(("Alice", 1), ("Kevin", 1))
        self.write("profiles.tsv", "alice\tAlice\t%s\ton\t5\nkevin\tKevin\tkevin23456\ton\t5\n" % TP.SLUGS["alice"])
        self.write("bounties.tsv", tsv([("c", kelvin, 9, 900, T0), ("c", "Alice", 2, 1, T0)]))
        self.on()
        card, html_ = self.page("kevin23456")
        self.assertEqual(card["bounty"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertEqual(self.page(TP.SLUGS["alice"])[0]["bounty"], 2)
        self.write("bounties.tsv", tsv([("c", kelvin, 9, 900, T0), ("c", "Kevin", 4, 1, T0)]))
        self.assertEqual(self.page("kevin23456")[0]["bounty"], 4)
        # two spellings Lua keeps apart and Python joins: neither count is lent
        big, small = "Émile", "émile"
        self.played((big, 1))
        self.write("profiles.tsv", small + "\t" + big + "\temile23456\ton\t5\n")
        self.write("bounties.tsv", tsv([("c", big, 7, 1, T0), ("c", small, 9, 1, T0)]))
        self.assertEqual(self.page("emile23456")[0]["bounty"], 0)
        self.write("bounties.tsv", tsv([("c", big, 7, 1, T0)]))
        self.assertEqual(self.page("emile23456")[0]["bounty"], 7)

    def test_the_card_and_the_text(self):
        self.assertIn("bounty", D.PROFILE_CARD_KEYS)
        self.assertIn("Bounties collected: {}", D.PUBLIC_KEYS)


if __name__ == "__main__":
    unittest.main()
