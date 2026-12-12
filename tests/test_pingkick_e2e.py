"""High-ping kick (1.27), both halves together: the dashboard writes ping.txt with its own function, the real game
plugin (run with lua) reads it, judges made-up pings, drops one player and writes the pingkick event, the pingoff
event and the "pings" part of online.json; the dashboard then reads all of them back with its own functions
(online_pings, ping_status, player_profile, the event reader). Needs a Lua interpreter (skipped without one). Every
name and number here is made up. No network."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import harness
from harness import D
import test_sec_plugin as SP

NAME = 'Zoë "Z"'           # a quote and a non-ASCII letter: both halves must agree on the JSON

BODY = r'''
local G = esTestG
local P = G.ping
local NAME = "Zo\195\171 \"Z\""
assert(read("ping.txt"):find("\non=on\n", 1, true), "no ping.txt from the dashboard: " .. read("ping.txt"))
-- the plugin's clock runs 30 minutes behind the real one, so the dashboard reads every line as from the past
clock = realTime() - 1800
players = { [1] = "Alice", [2] = NAME, [3] = "Boss" }
local pingOf = { [1] = 0.05, [2] = 0.5, [3] = 0.04 }
local T = 0
MP.GetPlayerVehicles = function(pid) return { [0] = "car" } end
-- (wave 2b) only a moving car is judged: 6 m/s here; the lag guard below also counts standing cars
local speed = 6
MP.GetPositionRaw = function(pid, vid) return { pos = { 0, 0, 0 }, vel = { speed, 0, 0 }, tim = T, ping = pingOf[pid] } end
MP.DropPlayer = function(id) dropped[#dropped + 1] = id if players[id] then players[id] = nil esOnLeave(id) end end
P.at, P.sampT, P.p, P.boot = -1e9, -1e9, {}, false
local function step(k) for _ = 1, k do clock = clock + 5 T = T + 1 esGameTick() end end
step(100)
eq(P.c.on, true, "ping.txt read as off") eq(P.c.limit, 300) eq(P.c.secs, 30) eq(P.c.warns, 1) eq(P.c.reserved, true)
eq(#dropped, 1, "drops") eq(dropped[1], 2, "the wrong player was dropped")
-- most players lag at once: the pingoff event
players = { [1] = "Alice", [4] = "Carol", [5] = "Dave" }
pingOf = { [1] = 0.8, [4] = 0.8, [5] = 0.8 }
speed = 0
for _, id in ipairs({ 4, 5 }) do esOnJoined(id) end
step(40)
eq(#dropped, 1, "dropped while the whole server lagged")
assert(read("events.log"):find('"ev":"pingoff","why":"server"', 1, true), "no pingoff event")
-- online.json at the real time, with each player's own ping
clock = realTime()
players = { [1] = "Alice", [2] = NAME, [3] = "Boss" }
pingOf = { [1] = 0.05, [2] = 0.5, [3] = 0.04 }
esOnJoin(2)
'''


class BothHalves(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.addCleanup(D.set_server_meta, self.inst.id, ping=None)
        for f in ("events.log", "online.json", "ping.txt"):
            p = os.path.join(self.inst.STATS_DIR, f)
            had = os.path.exists(p)
            before = open(p, "rb").read() if had else b""
            self.addCleanup(self.put_back, p, had, before)
        with open(os.path.join(self.inst.STATS_DIR, "events.log"), "w", encoding="utf-8"):
            pass

    @staticmethod
    def put_back(p, had, before):
        if had:
            with open(p, "wb") as f:
                f.write(before)
        else:
            try:
                os.remove(p)
            except OSError:
                pass

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_dashboard_file_plugin_judges_dashboard_reads_it_back(self):
        D.set_server_meta(self.inst.id, ping={"on": True, "limit": 300, "secs": 30, "warns": 1, "reserved": True,
                                              "alert": False})
        self.assertTrue(D.write_ping(self.inst))
        d = tempfile.mkdtemp(prefix="es-ping-e2e-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        shutil.copyfile(os.path.join(self.inst.STATS_DIR, "ping.txt"), os.path.join(data, "ping.txt"))
        script = os.path.join(d, "ping_e2e.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)

        # the plugin's lines, exactly as it wrote them
        with open(os.path.join(data, "events.log"), encoding="utf-8") as f:
            lines = [x for x in f if '"ev":"pingkick"' in x or '"ev":"pingoff"' in x]
        kicks = [json.loads(x) for x in lines if '"ev":"pingkick"' in x]
        self.assertEqual(len(kicks), 1, lines)
        self.assertEqual(set(kicks[0]), {"t", "ev", "name", "ms", "limit"})
        self.assertEqual((kicks[0]["name"], kicks[0]["ms"], kicks[0]["limit"]), (NAME, 500, 300))
        self.assertEqual(sum(1 for x in lines if json.loads(x) == {"t": json.loads(x)["t"], "ev": "pingoff",
                                                                   "why": "server"}), 1, lines)

        # the dashboard reads them back
        S = D.APP._monitor_init(self.inst)
        S["last_t"] = 0                    # the plugin's clock ran behind: every line counts
        with open(os.path.join(self.inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
            f.writelines(lines)
        shutil.copyfile(os.path.join(data, "online.json"), os.path.join(self.inst.STATS_DIR, "online.json"))

        self.assertEqual(D.online_pings(), {"Alice": 50, NAME: 500, "Boss": 40})
        st = D.ping_status(D.ping_cfg(self.inst))
        self.assertEqual(st, {"dropped_7d": 1, "server_lag": True})
        hist = [h for h in D.player_profile(NAME).get("history", []) if h.get("ev") == "pingkick"]
        self.assertEqual(len(hist), 1, D.player_profile(NAME))
        self.assertEqual((hist[0]["ms"], hist[0]["limit"]), (500, 300))
        with mock.patch.object(D.APP.notifier, "add", wraps=D.APP.notifier.add) as add:
            D.APP._monitor_one(self.inst, S)
        calls = [c for c in add.call_args_list if c.args[0] == "moderation" and "high ping" in c.args[1]]
        self.assertEqual(len(calls), 1, add.call_args_list)
        self.assertEqual(calls[0].args[1], "%s left because of high ping" % D.clean_player_name(NAME))


if __name__ == "__main__":
    unittest.main()
