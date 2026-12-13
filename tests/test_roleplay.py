"""Roleplay (1.25.0). The helper mod's part (WP3): what the server may tell a player's game (esRp, esRpFz, the rp
panel, the WANTED tag) and what the game reports back (esRpUp "hit", ramming). The helper mod never runs text from
the server as code, only ever touches the player's own car, and checks and clamps every value it gets."""
import json
import sys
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

LUA = next((shutil.which(x) for x in ("lua5.3", "lua5.4", "lua", "texlua") if shutil.which(x)), None)
NODE = shutil.which("node")

# A fake BeamNG for the helper mod: our car (game id 11, server id "0-0"), other players' cars (game ids 7, 8 and 9,
# server ids "3-0", "4-0" and "5-0") and an AI car of our own (game id 12). jsonDecode reads only the strings in
# DEC (each test case's data), jsonEncode writes flat tables with sorted keys.
SIM_HEAD = r"""
local handlers, js, sent, cmds, filter, logs = {}, {}, {}, {}, {}, {}
local tracked, crashCalls, loaded = {}, {}, {}
local function obj(id) return { getID = function() return id end, getPosition = function() return { x = 0, y = 0, z = 0 } end,
  queueLuaCommand = function(_, c) cmds[#cmds + 1] = id .. " " .. c end, resetBrokenFlexMesh = function() end } end
local OBJ = { [11] = obj(11), [7] = obj(7), [8] = obj(8), [9] = obj(9), [12] = obj(12) }
local player = 11
be = { getPlayerVehicle = function() return OBJ[player] end, getObjectByID = function(_, id) return OBJ[id] end,
       queueJS = function(_, s) js[#js + 1] = s end }
MPVehicleGE = {
  isOwn = function(id) return id == 11 or id == 12 end,
  getServerVehicleID = function(id) return ({ [11] = "0-0", [12] = "0-1", [7] = "3-0", [8] = "4-0", [9] = "5-0" })[id] end,
  getGameVehicleID = function() return -1 end,
}
core_input_actionFilter = { setGroup = function() end, addAction = function(_, name, on) filter[#filter + 1] = tostring(on) end }
extensions = { load = function(name) loaded[#loaded + 1] = name end }
gameplay_util_crashDetection = {
  addTrackedVehicleById = function(id, s, owner) tracked[id] = owner crashCalls[#crashCalls + 1] = "add " .. id end,
  removeTrackedVehicleById = function(id) tracked[id] = nil crashCalls[#crashCalls + 1] = "remove " .. id end,
  isVehTracked = function(id) return tracked[id] ~= nil end,
}
AddEventHandler = function(ev, fn) handlers[ev] = fn end
TriggerServerEvent = function(ev, data) sent[#sent + 1] = ev .. " " .. data end
log = function(_, _, msg) logs[#logs + 1] = msg end
DEC = {}
function jsonDecode(s) local d = DEC[s] if d == nil then error("bad json") end return d end
function jsonEncode(t)
  local keys = {}
  for k in pairs(t) do keys[#keys + 1] = k end
  table.sort(keys)
  local out = {}
  for _, k in ipairs(keys) do
    local v = t[k]
    out[#out + 1] = string.format("%q:%s", k, type(v) == "string" and string.format("%q", v) or tostring(v))
  end
  return "{" .. table.concat(out, ",") .. "}"
end
local M = assert(load(io.read("a")))()
M.onExtensionLoaded()
local function frames(secs) for _ = 1, math.floor(secs * 10 + 0.5) do M.onPreRender(0.1, 0.1) end end
local function last(t) return t[#t] end
"""


def run_sim(test, body):
    lua = D.TOOLS_CLIENT_LUA
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "sim.lua")
        with open(path, "w", encoding="utf-8") as f:
            f.write(SIM_HEAD + body + '\nprint("ok")\n')
        r = subprocess.run([LUA, path], input=lua, capture_output=True, text=True, encoding="utf-8", timeout=30)
    test.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)


def body_of(lua, name):
    """The source of one `local function name(...)` in the helper mod."""
    m = re.search(r"^local function %s\(.*?\)\n((?:.*\n)*?)end$" % name, lua, re.M)
    return m.group(1)


class HelperModStatic(unittest.TestCase):
    def setUp(self):
        self.lua = D.TOOLS_CLIENT_LUA

    def test_no_server_text_is_ever_run(self):
        """No load(), no loadstring, and every command sent into a car is one of the fixed strings."""
        self.assertNotRegex(self.lua, r"(?<![\w.:])load\s*\(")
        # the only module loaded is the game's crash detector, by a fixed name
        self.assertEqual(re.findall(r"[\w.:]*load\s*\([^)]*\)", self.lua), ["extensions.load(CRASH)"])
        self.assertIn('local CRASH = "gameplay_util_crashDetection"', self.lua)
        self.assertNotIn("loadstring", self.lua)
        self.assertNotIn("dostring", self.lua)
        calls = self.lua.count("queueLuaCommand(")
        fixed = re.findall(r'queueLuaCommand\("([^"\\]*)"\)', self.lua)
        self.assertEqual(len(fixed), calls, "a queueLuaCommand with something else than a fixed string")
        self.assertEqual(set(fixed), {"obj:requestReset(RESET_PHYSICS)", "controller.setFreeze(1)", "controller.setFreeze(0)"})

    def test_both_callers_of_the_key_block_use_the_combined_form(self):
        # the car tools and roleplay share the reset key block: each caller must keep the other's reason, or one
        # would undo the other
        calls = re.findall(r"setBlock\(([^)]*)\)", self.lua)
        self.assertEqual(sorted(c for c in calls if c not in ("on", "false")),
                         ['cfg.repair ~= "free" or rp.b == 1'] * 2)

    def test_the_handlers_are_registered(self):
        for ev in ("esRp", "esRpFz"):
            self.assertIn('AddEventHandler("%s", ' % ev, self.lua)
        self.assertIn('TriggerServerEvent("esRpUp", table.remove(crash.q, 1))', self.lua)
        self.assertIn('TriggerServerEvent("esRpUp", msg)', body_of(self.lua, "trReport"))   # AI traffic (WP5)
        self.assertIn('TriggerServerEvent("esRpUp", table.remove(pur.q, 1))', body_of(self.lua, "purStep"))   # AI patrol (WP6)
        self.assertEqual(self.lua.count('TriggerServerEvent("esRpUp"'), 3)
        self.assertIn('wanted = { "WANTED", 215, 35, 35 }', self.lua)
        self.assertIn("civ = true", self.lua)

    def test_the_freeze_touches_only_the_own_car(self):
        fz = body_of(self.lua, "onRpFz")
        self.assertIn("local v = myVehicle()", fz)
        self.assertIn('if type(data) ~= "string" or not data:match("^%d%d?$") then return end', fz)
        un = body_of(self.lua, "unfreeze")
        self.assertIn("MPVehicleGE.isOwn(id)", un)

    def test_every_new_on_screen_word_is_in_the_list(self):
        words = ("POLICE", "ON DUTY", "WANTED", "Wanted level", "PULL OVER", "Stop in", "STOPPED", "UNDER ARREST",
                 "FLEEING", "Limit", "Resets left", "Nearest wanted", "CIVILIAN", "Held", "km/h")
        hud = re.search(r"\[==\[\(function \(s\) \{\n  var H = window\.__esHud;(.*?)\]==\]", self.lua, re.S).group(1)
        for w in words:
            self.assertIn(w, D.GAME_HUD_TEXT)
            self.assertIn('"%s"' % w, hud, w)
        for w in ("north", "north-east", "south-west"):
            self.assertIn(w, D.GAME_HUD_TEXT)


@unittest.skipUnless(LUA, "no Lua interpreter installed")
class HelperModRuns(unittest.TestCase):
    def test_esrp_clamps_and_the_key_block_is_combined(self):
        run_sim(self, r"""
DEC['{"repair":"free"}'] = { repair = "free" }
DEC['{"repair":"cooldown"}'] = { repair = "cooldown" }
DEC['b1'] = { b = 1, ai = 0, pol = 0, hw = 0, gh = 0 }
DEC['b0'] = { b = 0, ai = 0, pol = 0, hw = 0, gh = 0 }
DEC['odd'] = { b = "1", ai = 99, pol = 1, hw = 2, gh = true, x = "os.exit(1)" }
DEC['ai0pol'] = { b = 0, ai = 0, pol = 1 }
DEC['nan'] = { ai = 0 / 0 }
DEC['list'] = { 1, 2, 3 }
local h = handlers
h.esToolsCfg('{"repair":"free"}')
assert(#filter == 0, "blocked with repair free")
h.esRp("b1")
assert(last(filter) == "true", "b=1 doesn't block")
h.esToolsCfg('{"repair":"free"}')
assert(last(filter) == "true" and #filter == 1, "the car tools undid the roleplay block")
h.esRp("b0")
assert(last(filter) == "false", "b=0 doesn't unblock")
h.esToolsCfg('{"repair":"cooldown"}')
assert(last(filter) == "true")
h.esRp("b0")
assert(last(filter) == "true" and #filter == 3, "roleplay undid the car tools block")
h.esToolsCfg('{"repair":"free"}')
h.esRp("odd")
assert(last(filter) == "false", "b as text blocked")
h.esRp("not json") h.esRp(nil) h.esRp(42) h.esRp("list") h.esRp("nan") h.esRp("ai0pol")
assert(last(filter) == "false")
-- hw=2 is not 1: the crash watch stays off
frames(2)
assert(#crashCalls == 0 and #loaded == 0, "the crash watch started on hw=2")
assert(#cmds == 0 and #sent == 0, "something was sent or run")
M.onExtensionUnloaded()
""")

    def test_esrpfz_holds_only_the_own_car_for_its_seconds(self):
        run_sim(self, r"""
local h = handlers
for _, bad in ipairs({ "abc", "-1", "1e3", "100", " 5", "5 ", "", "5.5", "os.exit(1)" }) do h.esRpFz(bad) end
h.esRpFz(5) h.esRpFz(nil) h.esRpFz({})
assert(#cmds == 0, "froze on bad data: " .. table.concat(cmds, ", "))
h.esRpFz("10")
assert(cmds[1] == "11 controller.setFreeze(1)", tostring(cmds[1]))
frames(9.5)
assert(#cmds == 1, "let go too early")
frames(0.6)
assert(cmds[2] == "11 controller.setFreeze(0)" and #cmds == 2, tostring(cmds[2]))
-- 31 is held 30 s at most
h.esRpFz("31") frames(29.9)
assert(#cmds == 3) frames(0.2)
assert(#cmds == 4 and cmds[4] == "11 controller.setFreeze(0)")
-- a new freeze replaces the old one; 0 lets go now
h.esRpFz("10") frames(3) h.esRpFz("5")
assert(cmds[6] == "11 controller.setFreeze(0)" and cmds[7] == "11 controller.setFreeze(1)", table.concat(cmds, ", "))
frames(5.1)
assert(#cmds == 8, "the new freeze didn't end after its own 5 s")
h.esRpFz("10") h.esRpFz("0")
assert(#cmds == 10 and cmds[10] == "11 controller.setFreeze(0)")
-- the camera on another player's car: nothing is frozen
player = 7
h.esRpFz("10")
assert(#cmds == 10, "froze another player's car")
player = 11
-- leaving lets the car go
h.esRpFz("10") M.onClientEndMission()
assert(#cmds == 12 and cmds[12] == "11 controller.setFreeze(0)")
h.esRpFz("10") M.onExtensionUnloaded()
assert(#cmds == 14 and cmds[14] == "11 controller.setFreeze(0)")
frames(20)
assert(#cmds == 14)
""")

    def test_the_rp_panel_clamps_its_numbers(self):
        run_sim(self, r"""
DEC['rp'] = { k = "rp", role = "civ", st = "stopstopstopstop", lvl = 9, lim = 999, rl = -5, who = string.rep("x", 60),
              left = 20, cops = 2, n = 50, lead = "east", held = 1.5, need = 3, bad = "x" }
DEC['rp2'] = { k = "rp", role = "boss", lvl = 1.7, lim = "50", rl = 0 / 0 }
DEC['other'] = { k = "evil" }
handlers.esHud("rp")
local s = last(js)
for _, want in ipairs({ '"lvl":3', '"lim":300', '"rl":0', '"role":"civ"', '"st":"stopstopstop"', '"k":"rp"', '"n":50',
                        '"lead":"east"', '"held":1.5', '"need":3', '"cops":2', '"left":20' }) do
  assert(s:find(want, 1, true), "missing " .. want .. " in " .. s)
end
assert(not s:find("bad", 1, true), "an unknown field went through")
assert(s:find('"who":"' .. string.rep("x", 40) .. '"', 1, true), "who isn't cut to 40")
handlers.esHud("rp2")
s = last(js)
assert(s:find('"lvl":1', 1, true) and s:find('"lim":50', 1, true) and not s:find('"rl"', 1, true) and not s:find('"role"', 1, true), s)
handlers.esHud("other")
assert(last(js):find("(null)", 1, true), "an unknown kind isn't cleared")
-- the WANTED tag is drawn over another player's car
DEC['tags'] = { { v = "3-0", r = "wanted" }, { v = "4-0", r = "nope" } }
handlers.esTags("tags")
""")

    def test_the_crash_watch_reports_only_crashes_of_the_own_car(self):
        run_sim(self, r"""
DEC['hw'] = { b = 0, ai = 0, pol = 0, hw = 1, gh = 0 }
DEC['off'] = { b = 0, ai = 0, pol = 0, hw = 0, gh = 0 }
local h = handlers
local function crash(id, touched, speed) M.onVehicleCrashEnded({ vehId = id, sanitizedData = { touchedVehIds = touched, initialImpactSpeed = speed } }) end
crash(11, { 7 }, 12) frames(2)
assert(#sent == 0 and #crashCalls == 0, "watched before the server asked")
h.esRp("hw") frames(1.1)
assert(loaded[1] == "gameplay_util_crashDetection" and crashCalls[1] == "add 11" and tracked[11] == "easyserverTools", table.concat(crashCalls, ","))
crash(11, { 7 }, 12) frames(1.1)                        -- 12 m/s = 43 km/h
assert(sent[1] == 'esRpUp {"k":"hit","o":"0-0","v":"3-0","s":43}', tostring(sent[1]))
frames(2.1)
crash(11, { [8] = true }, 20) frames(1.1)               -- the other form: the ids as keys
assert(sent[2] == 'esRpUp {"k":"hit","o":"0-0","v":"4-0","s":72}', tostring(sent[2]))
frames(2.1)
-- not ours, too slow, our own cars, nothing hit, another car's crash, odd data: nothing
crash(7, { 11 }, 20) crash(11, { 7 }, 4) crash(11, { 12, 11 }, 20) crash(11, {}, 20) crash(11, { 99 }, 20)
crash(11, "7", 20) crash(11, { 7 }, "fast") crash(11, { 7 }, 0 / 0)
M.onVehicleCrashEnded(nil) M.onVehicleCrashEnded({ vehId = 11 })
frames(3)
assert(#sent == 2, "sent: " .. table.concat(sent, " | "))
-- three cars in one crash: one report a second; a second crash within 2 s is not reported
crash(11, { 7, 8, 9 }, 20) crash(11, { 7 }, 20)
frames(0.1) assert(#sent == 3)
frames(0.5) assert(#sent == 3, "two reports in one second")
frames(0.7) assert(#sent == 4) frames(1.2) assert(#sent == 5) frames(3) assert(#sent == 5)
assert(sent[5]:find('"v":"5-0"', 1, true))
-- a new car: the old one is let go and the new one watched
player = 12
MPVehicleGE.isOwn = function(id) return id == 11 or id == 12 end
frames(1.1)
assert(crashCalls[#crashCalls] == "add 12" and tracked[11] == nil, table.concat(crashCalls, ","))
player = 11 frames(1.1)
-- the server says stop: the watch ends, queued reports are dropped
crash(11, { 7 }, 20)
h.esRp("off")
assert(tracked[11] == nil, "still tracked")
frames(3)
assert(#sent == 5, "sent after hw=0")
-- no crash detector in this game: nothing breaks
gameplay_util_crashDetection = nil
h.esRp("hw") frames(3)
crash(11, { 7 }, 20) frames(2)
assert(#sent == 5 and #logs == 0, table.concat(logs, ","))
M.onExtensionUnloaded()
""")


@unittest.skipUnless(NODE, "no Node.js installed")
class RpPanel(unittest.TestCase):
    def test_the_panel_draws_every_state(self):
        """HUD_JS with a tiny fake page: each roleplay state draws its words and never throws."""
        hud = re.search(r"local HUD_JS = \[==\[(.*?)\]==\]", D.TOOLS_CLIENT_LUA, re.S).group(1)
        states = [
            {"k": "rp", "role": "civ", "st": "free", "lvl": 0, "lim": 0, "rl": 3, "cops": 1},
            {"k": "rp", "role": "civ", "st": "free", "lvl": 2, "lim": 50, "rl": 99, "cops": 1},
            {"k": "rp", "role": "civ", "st": "stop", "lvl": 0, "lim": 50, "rl": 2, "who": "Carol", "left": 20},
            {"k": "rp", "role": "civ", "st": "held", "lvl": 1, "who": "Carol", "held": 1.2, "need": 3},
            {"k": "rp", "role": "civ", "st": "fled", "lvl": 1},
            {"k": "rp", "role": "civ", "st": "jail", "lvl": 0, "left": 10},
            {"k": "rp", "role": "cop", "st": "duty", "lvl": 2, "who": "Bob", "n": 50, "lead": "east", "cops": 1},
            {"k": "rp", "role": "cop", "st": "duty", "lvl": 0, "cops": 1, "lim": 80},
            {"k": "rp", "role": "cop", "st": "stop", "who": "Bob", "left": 12},
            {"k": "rp", "role": "cop", "st": "held", "who": "Bob", "lvl": 1, "held": 2, "need": 3},
            {"k": "rp", "role": "civ", "st": "zzz"},
        ]
        code = r"""
const fs = require('fs');
const inp = JSON.parse(fs.readFileSync(0, 'utf8'));
function el(tag) {
  return { tag, style: {}, childNodes: [], className: '', id: '', _t: '',
    set textContent(v) { this._t = String(v); this.childNodes = []; }, get textContent() { return this._t + this.childNodes.map(c => c.textContent).join('|'); },
    appendChild(c) { this.childNodes.push(c); return c; }, setAttribute() {} };
}
global.window = global;
global.document = { createElement: el, head: el('head'), body: el('body') };
global.setInterval = () => 0;
const f = eval(inp.hud);
const out = [];
for (const s of inp.states) { f(s); const box = document.body.childNodes[0]; out.push([box.className, box.style.display, box.textContent]); }
process.stdout.write(JSON.stringify(out));
"""
        r = subprocess.run([NODE, "-e", code], input=json.dumps({"hud": hud, "states": states}), capture_output=True,
                           text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out[0], ["", "block", "CIVILIAN|Resets left 3"])
        self.assertEqual(out[1], ["robber", "block", "WANTED|Wanted level 2|Limit 50 km/h"])
        self.assertEqual(out[2], ["robber", "block", "PULL OVER|Stop in 0:20 · Carol|Limit 50 km/h · Resets left 2"])
        self.assertEqual(out[3][2], "STOPPED|Carol|Wanted level 1|Held 1.2/3 s|")
        self.assertEqual(out[4], ["robber", "block", "FLEEING|Wanted level 1"])
        self.assertEqual(out[5], ["robber", "block", "UNDER ARREST|Held 0:10"])
        self.assertEqual(out[6], ["cop", "block", "POLICE|ON DUTY|Nearest wanted: Bob · Wanted level 2 · 50 m east"])
        self.assertEqual(out[7], ["cop", "block", "POLICE|ON DUTY|Limit 80 km/h"])
        self.assertEqual(out[8], ["cop", "block", "POLICE|PULL OVER: Bob|Stop in 0:12"])
        self.assertEqual(out[9][2], "POLICE|STOPPED: Bob|Held 2.0/3 s|")
        self.assertEqual(out[10], ["", "block", "CIVILIAN"])


class ModIsHandedOut(unittest.TestCase):
    def test_roleplay_on_wants_the_helper_mod(self):
        with tempfile.TemporaryDirectory() as d:
            inst = types.SimpleNamespace(STATS_DIR=d)

            def put(name, text):
                with open(os.path.join(d, name), "w", newline="") as f:
                    f.write(text)

            put("games.txt", "race=off\ncnr=off\n")
            self.assertFalse(D.games_want_mod(inst))
            self.assertFalse(os.path.exists(os.path.join(d, "roleplay.txt")), "reading made a file")
            put("roleplay.txt", "# Managed by the dashboard (Games -> Roleplay)\non=off\nram=on\n")
            self.assertFalse(D.games_want_mod(inst))
            for text in ("on=on\n", " on = ON \r\n", "on=off\non=on\n", "x=1\non=on"):
                put("roleplay.txt", text)
                self.assertTrue(D.games_want_mod(inst), repr(text))
            for text in ("on=on\non=off\n", "on=yes\n", "on =  o n\n", "#on=on\n", "on=on" + "\n" * 0 + "x"):
                put("roleplay.txt", text)
                self.assertFalse(D.games_want_mod(inst), repr(text))


# ----------------------------------------------------------------------------- the dashboard's part (WP4)
# roleplay.txt and rpzones.tsv as both sides read them, the card's routes, the fines given back, the police names from
# a Discord role and the "Cruise and roleplay" style. Only the Http class needs Linux (or ES_HTTP_TESTS=1).
MAP = "/levels/gridmap_v2/info.json"          # the harness's ServerConfig.toml
OTHER = "/levels/italy/info.json"
RP_FILES = ("roleplay.txt", "rpzones.tsv", "rpzones.tsv.tmp", "rpzones.damaged.tsv", "rprefunds.txt", "events.log",
            "money.txt", "wallet.tsv", "wallet.tsv.tmp", "walletops.tsv", "garage.tsv", "cosmetics.tsv", "livemap.json",
            "livemap.txt", "online.json", "tools.txt", "moderation.txt", "extras.txt", "laps.txt", "games.txt")


def zrow(zid, name="Main", mp=MAP, x=-712.4, y=55.1, z=118.0, r=60, lim=50, t=1764750000, by="Alice"):
    return "z\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s" % (zid, name, mp, x, y, z, r, lim, t, by)


def zones_tsv(rows, end=True):
    return "#v\t1\n" + "".join(r + "\n" for r in rows) + ("#end\n" if end else "")


def wallet_text(rows, ops=0, day="2026-12-04"):
    return "\n".join(["#v\t1", "#ops\t%d" % ops, "#day\t%s" % day] + ["\t".join(str(x) for x in r) for r in rows] + ["#end"]) + "\n"


class RpBase(unittest.TestCase):
    def setUp(self):
        harness.owner()                     # the dashboard (D.APP) is up
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        inst = D.INSTANCES["main"]
        for path in [self.stats(n) for n in RP_FILES] + [inst.CONFIG, inst.TOOLS_FILE]:
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
            self.addCleanup(self._restore, path, old)
            if os.path.exists(path) and path not in (inst.CONFIG,):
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


class RpConfig(RpBase):
    def test_defaults_without_a_file(self):
        c = D.read_rp_cfg()
        self.assertEqual((c["on"], c["file"], c["duty"], c["cop"], c["copd"], c["role_id"], c["zone"], c["over"], c["del"]),
                         (False, False, "list", [], [], "", [], {}, []))
        self.assertEqual((c["grace"], c["fine_speed"], c["ticket_max"], c["resets_free"], c["ai_each"], c["ai_total"],
                          c["limit_all"], c["resets_block"], c["maxcars_was"], c["ram"], c["ai"], c["ai_police"]),
                         (10, 20, 50, 3, 1, 6, 0, 0, 0, False, False, "off"))
        self.assertFalse(os.path.exists(self.stats("roleplay.txt")), "reading made a file")

    def test_round_trip(self):
        c = D.read_rp_cfg()
        c.update(on=True, duty="anyone", cop=["Carol", "carol", "Dave"], copd=["Erin"], role_id="123456789012345678",
                 grace=15, limit_all=80, resets_block=6, ram=True, ai_police="nocops", ticket_free=True, maxcars_was=4)
        c["zone"] = [{"id": "r0123456789", "name": "Main", "map": MAP, "x": -712.4, "y": 55.1, "z": 118.0, "r": 60, "lim": 50, "on": True},
                     {"id": "r0123456790", "name": "School", "map": MAP, "x": 300, "y": 0, "z": 0, "r": 40, "lim": 30, "on": False}]
        c["over"] = {"z9f8e7": {"name": "Main street", "lim": 40, "on": True}, "z9f8e8": {"name": None, "lim": None, "on": False}}
        c["del"] = ["z5c6d7"]
        text = D.write_rp_cfg(c)                    # no rpzones.tsv: every over= and del= line is kept
        self.assertEqual(text, self.read("roleplay.txt"))
        self.assertTrue(text.startswith("# Managed by the dashboard (Games -> Roleplay)\non=on\nduty=anyone\ncop=Carol\ncop=Dave\n"
                                        "copd=Erin\nrole_id=123456789012345678\ncops_max=0\ngrace=15\n"), text)
        for line in ("limit_all=80", "resets_block=6", "ram=on", "ai=off", "ai_police=nocops", "ticket_free=on", "maxcars_was=4",
                     "zone=r0123456789\tMain\t%s\t-712.40\t55.10\t118.00\t60\t50\ton" % MAP,
                     "zone=r0123456790\tSchool\t%s\t300.00\t0.00\t0.00\t40\t30\toff" % MAP,
                     "over=z9f8e7\tMain street\t40\ton", "over=z9f8e8\t\t\toff", "del=z5c6d7"):
            self.assertIn(line + "\n", text)
        back = D.read_rp_cfg()
        self.assertEqual(back["cop"], ["Carol", "Dave"])
        self.assertEqual([(z["id"], z["on"]) for z in back["zone"]], [("r0123456789", True), ("r0123456790", False)])
        self.assertEqual(back["over"], c["over"])
        self.assertEqual((back["del"], back["limit_all"], back["resets_block"], back["maxcars_was"]), (["z5c6d7"], 80, 6, 4))

    def test_clamping_and_hostile_values(self):
        self.write("roleplay.txt", "on = ON \nduty=ANYONE\ngrace=99\nfine_speed=abc\nlimit_all=10\nresets_block=2\nwanted_over=5\n"
                                   "ai_police=yes\nram=1\ncop= Carol \ncop=#x\ncop=" + "C" * 33 + "\ncop=CAROL\nrole_id=12ab\n"
                                   "zone=BAD\tX\t%s\t0\t0\t0\t60\t50\nzone=r0000001\tA;B\t%s\t0\t0\t0\t5\t999\n"
                                   "zone=r0000002\tC\t%s\t0x10\t0\t0\t60\t50\nover=SHOUT01\tX\t50\ton\ndel=abc\ndel=z5c6d7\n" % (MAP, MAP, MAP))
        c = D.read_rp_cfg()
        self.assertEqual((c["on"], c["duty"], c["grace"], c["fine_speed"], c["limit_all"], c["resets_block"], c["wanted_over"],
                          c["ai_police"], c["ram"], c["cop"], c["role_id"], c["over"], c["del"]),
                         (True, "anyone", 40, 20, 30, 4, 10, "off", False, ["Carol"], "", {}, ["z5c6d7"]))
        # a name with ; in it loses it (as G.job.cleanName); radius and limit are clamped; a hex number is no number
        self.assertEqual([(z["id"], z["name"], z["r"], z["lim"]) for z in c["zone"]], [("r0000001", "AB", 20, 250)])
        # write never puts down what the plugin wouldn't read
        D.write_rp_cfg({"on": "yes", "grace": 99999, "limit_all": 12, "resets_block": 25, "cop": ["x\ncop=evil", 5],
                        "role_id": "1\non=on", "zone": [{"id": "BAD", "name": "x", "map": MAP, "x": 0, "y": 0, "z": 0, "r": 60, "lim": 50}],
                        "over": {"x\ny": {"name": "a"}}, "del": ["z\n"]})
        text = self.read("roleplay.txt")
        self.assertNotIn("\ncop=evil", text)          # the newline is taken out: one name, never a second line
        self.assertIn("\ncop=xcop=evil\n", text)
        for k in ("zone", "over", "del"):
            self.assertNotIn("\n%s=" % k, text)
        self.assertNotIn("role_id", text)
        for line in ("on=off", "grace=10", "limit_all=0", "resets_block=0"):
            self.assertIn(line + "\n", text)
        self.assertEqual(text.count("\non="), 1)

    def test_64_kb_cut(self):
        head = "on=on\ncop=Aaa\n"
        tail = "cop=Bbb\n"
        filler = "# " + "x" * (D.RP_CFG_MAX - len(head) - 10) + "\n"
        self.write("roleplay.txt", head + filler + tail)
        self.assertEqual(D.read_rp_cfg()["cop"], ["Aaa"])         # the cut line is dropped
        c = D.read_rp_cfg()
        c["zone"] = [{"id": "r%010x" % i, "name": ("N%d" % i).ljust(32, "x"), "map": "/levels/" + "m" * 100 + "/info.json",
                      "x": -99999.99, "y": -99999.99, "z": -9999.99, "r": 300, "lim": 250, "on": False} for i in range(300)]
        c["cop"] = ["C%d" % i + "c" * 28 for i in range(200)]
        with self.assertRaises(ValueError):
            D.write_rp_cfg(c)                       # past what the plugin reads: refused, the file stays
        self.assertEqual(D.read_rp_cfg()["cop"], ["Aaa"])

    def test_over_and_del_lines_are_pruned_only_after_a_complete_read(self):
        c = D.read_rp_cfg()
        c["over"] = {"z0000001": {"name": "A", "lim": 40, "on": True}, "z0000002": {"name": None, "lim": None, "on": False}}
        c["del"] = ["z0000003", "z0000004"]
        D.write_rp_cfg(c)
        self.assertEqual(len(D.read_rp_cfg()["over"]), 2)         # no rpzones.tsv: kept
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001"), zrow("z0000003", name="B", x=1000)], end=False))
        D.write_rp_cfg(D.read_rp_cfg())
        self.assertEqual((sorted(D.read_rp_cfg()["over"]), D.read_rp_cfg()["del"]), (["z0000001", "z0000002"], ["z0000003", "z0000004"]))
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001"), zrow("z0000003", name="B", x=1000)]))
        D.write_rp_cfg(D.read_rp_cfg())
        self.assertEqual((sorted(D.read_rp_cfg()["over"]), D.read_rp_cfg()["del"]), (["z0000001"], ["z0000003"]))


class RpZonesFile(RpBase):
    def test_missing_is_not_damaged_and_rows_are_checked(self):
        self.assertEqual(D.read_rp_zones(), ([], False))
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001"), zrow("z0000001", name="Twice"), zrow("BAD"), zrow("z0000002", r=5, lim=999),
                                             "x\tjunk", zrow("z0000003", mp="")]))
        rows, bad = D.read_rp_zones()
        self.assertFalse(bad)
        self.assertEqual([(z["id"], z["name"], z["r"], z["lim"], z["by"]) for z in rows],
                         [("z0000001", "Main", 60, 50, "Alice"), ("z0000002", "Main", 20, 250, "Alice")])

    def test_damaged(self):
        for text in (zones_tsv([zrow("z0000001")], end=False),
                     zones_tsv([zrow("z%07d" % i, x=i * 1000) for i in range(101)]),                       # 101 on one map
                     zones_tsv([zrow("z%07d" % i, mp="/levels/m%d/info.json" % (i % 6)) for i in range(501)]),  # 501 in all
                     zones_tsv([zrow("z0000001", by="x" * 60)] * 5000)):                                    # past 256 KiB
            self.write("rpzones.tsv", text)
            self.assertEqual(D.read_rp_zones(), ([], True), text[:80])
        self.assertTrue(D.rp_set_aside())
        self.assertFalse(os.path.exists(self.stats("rpzones.tsv")))
        self.assertTrue(os.path.exists(self.stats("rpzones.damaged.tsv")))
        self.assertFalse(D.rp_set_aside())          # fine (missing) now: nothing to do

    def test_the_list_merges_both_files_like_the_plugin(self):
        cfg = D.read_rp_cfg()
        cfg["zone"] = [{"id": "r0000001", "name": "Dash", "map": MAP, "x": 0, "y": 0, "z": 0, "r": 60, "lim": 50, "on": False}]
        cfg["over"] = {"z0000001": {"name": "Renamed", "lim": 30, "on": False}}
        cfg["del"] = ["z0000002"]
        game = [dict(zid, by="Alice") for zid in ({"id": "z0000001", "name": "Main", "map": MAP, "x": 500, "y": 0, "z": 0, "r": 60, "lim": 50},
                                                  {"id": "z0000002", "name": "Gone", "map": MAP, "x": 900, "y": 0, "z": 0, "r": 60, "lim": 50},
                                                  {"id": "z0000003", "name": "Far", "map": OTHER, "x": 0, "y": 0, "z": 0, "r": 60, "lim": 70})]
        out = D.rp_zone_list(cfg, game, MAP)
        self.assertEqual([(z["id"], z["name"], z["kmh"], z["on"], z["src"], z["here"], z["by"]) for z in out],
                         [("r0000001", "Dash", 50, False, "dash", True, ""), ("z0000001", "Renamed", 30, False, "game", True, "Alice"),
                          ("z0000003", "Far", 70, True, "game", False, "Alice")])


class RpRecent(RpBase):
    def test_the_last_24_hours_are_checked(self):
        t = D.now()
        self.events({"t": t - 10, "ev": "rpfine", "id": "6750f1a2c3d4", "name": "Bob", "n": 30, "why": "speeding", "by": ""},
                    {"t": t - 9, "ev": "rpfine", "id": "BAD", "name": "Bob", "n": 30, "why": "speeding"},
                    {"t": t - 8, "ev": "rpfine", "id": "6750f1a2c3d5", "name": "Bob\tx", "n": 30},
                    {"t": t - 7, "ev": "rparrest", "cop": "Carol", "name": "Bob", "lvl": 2, "n": 100, "r": 20},
                    {"t": t - 6, "ev": "rpwanted", "name": "Bob", "lvl": 1, "why": "left"},
                    {"t": t - 5, "ev": "rpram", "name": "Bob", "other": "Ann", "n": 0, "warn": 1},
                    {"t": t - 4, "ev": "rpcontact", "a": "Bob", "b": "Ann", "sides": 1},
                    {"t": t - 3, "ev": "rpduty", "name": "Carol"},
                    {"t": t - 2, "ev": "rpstop", "cop": "Carol", "name": "Bob"},
                    {"t": t - 2, "ev": "rpstop", "cop": "", "name": "Bob"},
                    {"t": t - 2, "ev": "rpstop", "cop": "Carol", "name": "Bob\tx"},
                    {"t": t - 90000, "ev": "rpduty", "name": "Old"},
                    {"t": t - 1, "ev": "rpfine", "id": "6750f1a2c3d6", "name": "Ann", "n": True, "why": "x"})
        self.write("rprefunds.txt", "6750f1a2c3d4\n")
        r = D.rp_recent()
        # (stops too, for moderators: spec 10, final review; a stop without a checked officer or driver is left out)
        self.assertEqual([x["ev"] for x in r], ["rpstop", "rpduty", "rpcontact", "rpram", "rpwanted", "rparrest", "rpfine"])
        self.assertEqual(r[0], {"t": t - 2, "ev": "rpstop", "cop": "Carol", "name": "Bob"})
        r = r[1:]
        self.assertEqual((r[-1]["id"], r[-1]["refunded"], r[-1]["why"]), ("6750f1a2c3d4", True, "speeding"))
        self.assertEqual((r[3]["lvl"], r[3]["why"]), (1, "left"))
        self.assertEqual((r[2]["a"], r[2]["b"], r[2]["warn"]), ("Bob", "Ann", True))


class RpLogic(RpBase):
    def test_routes(self):
        self.assertEqual((D.required_role("GET", "/api/roleplay"), D.perm_group("GET", "/api/roleplay")), ("viewer", None))
        self.assertEqual((D.required_role("GET", "/api/roleplay/detail"), D.perm_group("GET", "/api/roleplay/detail")),
                         ("moderator", "players"))
        paths = ("/api/roleplay", "/api/roleplay/zone", "/api/roleplay/reset", "/api/roleplay/maxcars",
                 "/api/roleplay/maxcars/back", "/api/roleplay/refund")
        for path in paths:
            self.assertEqual((D.required_role("POST", path), D.perm_group("POST", path)), ("admin", "config"), path)
            self.assertIn(path, D.ACTION_LABELS)
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", path), None)), path)
        for path in ("/api/roleplay", "/api/roleplay/detail"):
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("GET", path), None)), path)
        self.assertIsNone(getattr(D.Handler, "post_roleplay_detail", None))
        self.assertEqual(D.describe_action("/api/roleplay", {"on": True, "cop": ["Carol"]}), "Changed roleplay")
        self.assertEqual(D.describe_action("/api/roleplay/zone", {"action": "add", "name": "Main"}), "Roleplay zone: add Main")
        self.assertEqual(D.describe_action("/api/roleplay/refund", {"player": "Bob"}), "Gave back a roleplay fine to Bob")
        self.assertEqual(D.describe_action("/api/roleplay/maxcars/back", {}), "Put the car limit back")
        for k in ("cop", "event", "role_id", "id"):
            self.assertNotIn(k, D.SAFE_FIELDS)

    def test_backups_carry_the_files(self):
        for name in ("roleplay.txt", "rpzones.tsv", "rprefunds.txt"):
            self.assertTrue(D.GAMES_RE.fullmatch(name), name)

    def test_police_names_from_a_discord_role(self):
        links = {"1": {"uid": "1", "name": "Carol", "member": True, "roles": ["55555"]},
                 "2": {"uid": "2", "name": "Dave", "member": True, "roles": ["66666"]},
                 "3": {"uid": "3", "name": "Erin", "member": False, "roles": ["55555"]},
                 "4": {"uid": "4", "name": "Bad\tname", "member": True, "roles": ["55555"]},
                 "5": {"uid": "5", "name": "Ann", "member": True, "roles": ["55555"]}}
        self.assertEqual(D.rp_cop_names("55555", links), ["Ann", "Carol"])
        self.assertEqual(D.rp_cop_names("", links), [])
        # never creates the file, and only while on with a role picked
        self.assertFalse(D.rp_sync_copd(D.INSTANCES["main"], links))
        self.assertFalse(os.path.exists(self.stats("roleplay.txt")))
        D.write_rp_cfg(dict(D.read_rp_cfg(), on=False, role_id="55555"))
        self.assertFalse(D.rp_sync_copd(D.INSTANCES["main"], links))
        D.write_rp_cfg(dict(D.read_rp_cfg(), on=True))
        self.assertTrue(D.rp_sync_copd(D.INSTANCES["main"], links))
        self.assertEqual(D.read_rp_cfg()["copd"], ["Ann", "Carol"])
        self.assertFalse(D.rp_sync_copd(D.INSTANCES["main"], links))     # the same names: not written again
        links["2"]["roles"] = ["55555"]
        self.assertTrue(D.rp_sync_copd(D.INSTANCES["main"], links))
        self.assertEqual(D.read_rp_cfg()["copd"], ["Ann", "Carol", "Dave"])


class RpStyle(RpBase):
    def test_the_style_switches_roleplay_on_with_the_experiments_off(self):
        st = D.style_by_id("cruise-roleplay")
        self.assertEqual((st["roleplay"], st["tools"]), (True, {"tp": False, "repair": "free"}))
        D.write_rp_cfg(dict(D.read_rp_cfg(), ram=True, ai=True, resets_block=8, grace=20))
        D.write_tools(dict(D.read_tools(), tp=True, repair="off"))
        lines = D.style_plan(st, D.I(), True)
        rp = next(l for l in lines if l["id"] == "rp.on")
        self.assertEqual((rp["group"], rp["tick"], rp["info"]["experiments_off"]), ("roleplay", True, ["ai", "ram", "resets_block"]))
        tp = next(l for l in lines if l["id"] == "tools.tp")
        rep = next(l for l in lines if l["id"] == "tools.repair")
        self.assertEqual((tp["tick"], rep["tick"], rep["why"]), (True, False, "custom"))
        n, rec, err = D.style_apply(st, D.style_select(lines, ["rp.on", "tools.tp"]), D.I(), "owner")
        self.assertIsNone(err)
        c = D.read_rp_cfg()
        self.assertEqual((c["on"], c["ram"], c["ai"], c["resets_block"], c["ai_police"], c["grace"]), (True, False, False, 0, "off", 20))
        self.assertEqual((D.read_tools()["tp"], D.read_tools()["repair"]), (False, "off"))
        self.assertNotIn("rp.on", [l["id"] for l in D.style_plan(st, D.I(), True)])
        D.set_server_meta("main", style=rec)
        back, gone, kept, err = D.style_undo(D.I(), rec)
        self.assertIsNone(err)
        c = D.read_rp_cfg()
        self.assertEqual((c["on"], c["ram"], c["ai"], c["resets_block"]), (False, True, True, 8))
        self.assertTrue(D.read_tools()["tp"])

    def test_a_server_without_roleplay_gets_a_file_only_from_the_apply(self):
        st = D.style_by_id("cruise-roleplay")
        lines = D.style_plan(st, D.I(), True)
        self.assertFalse(os.path.exists(self.stats("roleplay.txt")), "the preview wrote a file")
        self.assertEqual(next(l for l in lines if l["id"] == "rp.on")["info"]["experiments_off"], [])


@unittest.skipUnless(not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1", "live tests run on Linux")
class RpHttp(RpBase):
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
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Roleplay " + perms[0], "perms": perms})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        return r["id"]

    def logged(self, who, want):
        """The activity log has a successful line `want` by `who` among its newest (it's written after the answer)."""
        for _ in range(250):
            if any(a.get("who") == who and a.get("ok") and a.get("action") == want for a in D.read_activity(5)):
                return
            time.sleep(0.02)
        self.fail("no activity line %r: %r" % (want, D.read_activity(5)))

    def test_a_viewer_sees_no_names_and_nothing_is_written(self):
        view = self.user("rpview", "viewer")
        D.write_rp_cfg(dict(D.read_rp_cfg(), on=True, cop=["Carolina"], role_id="555555",
                            zone=[{"id": "r0000001", "name": "Main", "map": MAP, "x": 0, "y": 0, "z": 0, "r": 60, "lim": 50, "on": True}]))
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001", x=900, by="Zachary")]))
        self.events({"t": D.now() - 5, "ev": "rpfine", "id": "6750f1a2c3d4", "name": "Bobbington", "n": 30, "why": "speeding"})
        before = {n: os.path.getmtime(os.path.join(self.stats(""), n)) for n in sorted(os.listdir(self.stats("")))}
        st, d, _ = view.call("/api/roleplay")
        self.assertEqual(st, 200, d)
        raw = json.dumps(d)
        for name in ("Carolina", "Zachary", "Bobbington", "555555", "Main"):
            self.assertNotIn(name, raw)
        # (shared AI traffic is the default since WP5: own_cars + ai_total)
        self.assertEqual((d["on"], d["zones_n"], d["zones_here"], d["damaged"], d["maxcars_need"]), (True, 2, 2, False, 8))
        self.assertEqual(d["limits"]["limit_all"], [30, 250])
        self.assertNotIn("maxcars_was", d["limits"])
        self.assertEqual(view.call("/api/roleplay/detail")[0], 403)
        after = {n: os.path.getmtime(os.path.join(self.stats(""), n)) for n in sorted(os.listdir(self.stats("")))}
        self.assertEqual(after, before, "a GET wrote a file")
        mod = self.user("rpmod", "moderator")
        st, d, _ = mod.call("/api/roleplay/detail")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["cops"], d["role_id"], [z["name"] for z in d["zones"]], [z["by"] for z in d["zones"]]),
                         (["Carolina"], "555555", ["Main", "Main"], ["", "Zachary"]))
        self.assertEqual([x["name"] for x in d["recent"]], ["Bobbington"])
        self.assertEqual(self.user("rpplayers", self.role(["players"])).call("/api/roleplay/detail")[0], 200)

    def test_settings(self):
        st, r, _ = self.owner.call("/api/roleplay", {"on": True, "grace": 15, "duty": "anyone", "cop": ["Carol", "CAROL", "Dave"],
                                                     "limit_all": 0, "resets_block": 6, "ram": True, "role_id": ""})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["note"].startswith("Saved - the game picks it up within 10 seconds."), r)
        c = D.read_rp_cfg()
        self.assertEqual((c["on"], c["grace"], c["duty"], c["cop"], c["resets_block"], c["ram"]), (True, 15, "anyone", ["Carol", "Dave"], 6, True))
        self.logged("owner", "Changed roleplay")
        st, r, _ = self.owner.call("/api/roleplay", {"on": False, "maxcars_was": 9})
        self.assertEqual(r["note"][:24], "Saved - roleplay is off.")
        self.assertEqual((D.read_rp_cfg()["maxcars_was"], D.read_rp_cfg()["cop"]), (0, ["Carol", "Dave"]))   # never from here; kept
        before = self.read("roleplay.txt")
        for bad, err in (({"on": "yes"}, "Pick a value from the list"), ({"ram": 1}, "Pick a value from the list"),
                         ({"duty": "all"}, "Pick a value from the list"), ({"ai_police": "on"}, "Pick a value from the list"),
                         ({"grace": 41}, "Pick a value in the allowed range"), ({"grace": True}, "Pick a value in the allowed range"),
                         ({"limit_all": 20}, "Pick a value in the allowed range"), ({"resets_block": 3}, "Pick a value in the allowed range"),
                         ({"resets_block": 21}, "Pick a value in the allowed range"), ({"ai_each": 4}, "Pick a value in the allowed range"),
                         ({"cop": "Carol"}, "Type the player's name as the game shows it"),
                         ({"cop": ["Ca\trol"]}, "Type the player's name as the game shows it"),
                         ({"cop": [" Carol"]}, "Type the player's name as the game shows it"),
                         ({"cop": ["C" * 33]}, "Type the player's name as the game shows it"),
                         ({"cop": ["P%d" % i for i in range(201)]}, "Too many names on the list."),
                         ({"role_id": "1234"}, "That isn't a Discord role id."), ({"role_id": 123456}, "That isn't a Discord role id.")):
            st, r, _ = self.owner.call("/api/roleplay", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("roleplay.txt"), before)
        links = {"1": {"uid": "1", "name": "Erin", "member": True, "roles": ["777777"]}}
        with mock.patch.object(D, "dlinks", return_value=links):
            self.assertEqual(self.owner.call("/api/roleplay", {"role_id": "777777"})[0], 200)
        self.assertEqual((D.read_rp_cfg()["role_id"], D.read_rp_cfg()["copd"]), ("777777", ["Erin"]))
        self.assertEqual(self.owner.call("/api/roleplay", {"role_id": ""})[0], 200)
        self.assertEqual((D.read_rp_cfg()["role_id"], D.read_rp_cfg()["copd"]), ("", []))

    def test_roles_and_csrf(self):
        view, mod = self.user("rpv2", "viewer"), self.user("rpm2", "moderator")
        posts = (("/api/roleplay", {"on": True}), ("/api/roleplay/zone", {"action": "delete", "id": "r0000001"}),
                 ("/api/roleplay/reset", {}), ("/api/roleplay/maxcars", {"action": "raise"}), ("/api/roleplay/maxcars/back", {}),
                 ("/api/roleplay/refund", {"event": "6750f1a2c3d4"}))
        for who in (view, mod, self.user("rpp2", self.role(["players"]))):
            for path, body in posts:
                self.assertEqual(who.call(path, body)[0], 403, path)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        for path, body in posts:
            self.assertEqual(nocsrf.call(path, body)[0], 403, path)
        self.assertEqual(self.read("roleplay.txt"), "")
        cfgc = self.user("rpc2", self.role(["config"]))
        self.assertEqual(cfgc.call("/api/roleplay", {"grace": 12})[0], 200)
        self.assertEqual(cfgc.call("/api/roleplay/detail")[0], 403)          # names: "Players"

    def test_zones(self):
        bob = {"n": "Bob", "x": 100.5, "y": -40.25, "z": 12.0, "v": 0, "car": "pickup"}
        add = {"action": "add", "name": "Main", "player": "Bob", "kmh": 50, "r": 60}
        st, r, _ = self.owner.call("/api/roleplay/zone", add)
        self.assertEqual((st, r.get("error")), (400, "That player isn't online or has no car."))
        self.live([bob], t=D.now() - 30)
        st, r, _ = self.owner.call("/api/roleplay/zone", add)
        self.assertEqual(st, 409)
        self.live([bob])
        for body, err in ((dict(add, name=" ;, "), "Give the zone a name"), (dict(add, kmh=19), "Pick a value in the allowed range"),
                          (dict(add, r=301), "Pick a value in the allowed range"), ({"action": "fly"}, "Unknown action")):
            st, r, _ = self.owner.call("/api/roleplay/zone", body)
            self.assertEqual((st, r.get("error")), (400, err), body)
        st, r, _ = self.owner.call("/api/roleplay/zone", add)
        self.assertEqual((st, r.get("note")), (200, "Zone added - the game picks it up within 10 seconds."), r)
        self.logged("owner", "Roleplay zone: add Main")
        zone = D.read_rp_cfg()["zone"]
        self.assertEqual([(z["name"], z["map"], z["x"], z["y"], z["r"], z["lim"], z["on"]) for z in zone],
                         [("Main", MAP, 100.5, -40.25, 60, 50, True)])
        self.assertRegex(zone[0]["id"], r"^r[0-9a-f]{10}$")
        st, r, _ = self.owner.call("/api/roleplay/zone", dict(add, name="MAIN"))
        self.assertEqual((st, r.get("error")), (400, "There's already a zone with that name on this map."))
        st, r, _ = self.owner.call("/api/roleplay/zone", dict(add, name="Other", r=20))
        self.assertEqual((st, r.get("error")), (400, "A zone is already that close."))
        # a zone made in the game: edit and delete go into over= and del= lines (rpzones.tsv is the plugin's)
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001", name="School", x=2000)]))
        zid = zone[0]["id"]
        for body in ({"action": "edit", "id": "z0000001", "name": "Old school", "kmh": 30}, {"action": "edit", "id": "z0000001", "on": False}):
            self.assertEqual(self.owner.call("/api/roleplay/zone", body)[0], 200)
        self.assertEqual(D.read_rp_cfg()["over"], {"z0000001": {"name": "Old school", "lim": 30, "on": False}})
        self.logged("owner", "Roleplay zone: edit Old school")
        self.assertEqual(self.owner.call("/api/roleplay/zone", {"action": "edit", "id": "z0000001", "name": "School", "kmh": 50, "on": True})[0], 200)
        self.assertEqual(D.read_rp_cfg()["over"], {})                     # back as the game made it: no line
        self.assertEqual(self.owner.call("/api/roleplay/zone", {"action": "edit", "id": zid, "on": False, "kmh": 40})[0], 200)
        self.assertEqual([(z["on"], z["lim"]) for z in D.read_rp_cfg()["zone"]], [(False, 40)])
        st, r, _ = self.owner.call("/api/roleplay/zone", {"action": "edit", "id": zid, "on": "no"})
        self.assertEqual((st, r.get("error")), (400, "Pick a value from the list"))
        self.assertEqual(self.owner.call("/api/roleplay/zone", {"action": "delete", "id": "z0000001"})[0], 200)
        self.assertEqual(D.read_rp_cfg()["del"], ["z0000001"])
        self.assertEqual(self.owner.call("/api/roleplay/zone", {"action": "delete", "id": zid})[1]["note"], "Zone deleted.")
        self.assertEqual(D.read_rp_cfg()["zone"], [])
        st, r, _ = self.owner.call("/api/roleplay/zone", {"action": "delete", "id": zid})
        self.assertEqual((st, r.get("error")), (400, "That zone doesn't exist any more."))
        # the map's cap (100 zones made in the game on it)
        self.write("rpzones.tsv", zones_tsv([zrow("z1%06d" % i, name="Z%d" % i, x=5000 + i * 700) for i in range(100)]))
        st, r, _ = self.owner.call("/api/roleplay/zone", add)
        self.assertEqual((st, r.get("error")), (400, "This map has the most zones it can take."))

    def test_a_damaged_zone_file_shows_the_warning_and_start_again_works(self):
        self.write("rpzones.tsv", zones_tsv([zrow("z0000001")], end=False))
        self.assertTrue(self.owner.call("/api/roleplay")[1]["damaged"])
        self.live([{"n": "Bob", "x": 1, "y": 1, "z": 1, "v": 0, "car": "pickup"}])
        for body in ({"action": "add", "name": "Main", "player": "Bob", "kmh": 50}, {"action": "delete", "id": "z0000001"}):
            st, r, _ = self.owner.call("/api/roleplay/zone", body)
            self.assertEqual((st, r.get("error")), (409, "The speed zone file is damaged - start zones again first."), body)
        st, r, _ = self.owner.call("/api/roleplay/reset", {})
        self.assertEqual((st, r.get("note")), (200, "Moved the damaged file aside - speed zones start again from zero."))
        self.logged("owner", "Started speed zones again from zero")
        self.assertFalse(self.owner.call("/api/roleplay")[1]["damaged"])
        st, r, _ = self.owner.call("/api/roleplay/reset", {})
        self.assertEqual((st, r.get("error")), (409, "The speed zone file is fine - nothing to do."))

    @staticmethod
    def restart_note(what):
        """Linux restarts the server by itself after a config change; Windows waits for the owner (the test server is
        stopped there)."""
        if not D.IS_WIN:
            return what + " - the server restarts once."
        if D.APP.server.status()["state"] == "running":
            return what + " - restart the server to use it."
        return what + " - it applies when the server starts."

    def test_maxcars_raise_and_back(self):
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 2))
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "raise"})
        self.assertEqual((st, r.get("error")), (409, "Switch AI traffic on first."))
        D.write_rp_cfg(dict(D.read_rp_cfg(), ai=True, own_cars=3, ai_each=2, ai_mode="each"))
        self.assertEqual(self.owner.call("/api/roleplay")[1]["maxcars"], 2)
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "raise"})
        self.assertEqual((st, r.get("note")), (200, self.restart_note("Raised the car limit")), r)
        self.assertEqual((D.rp_maxcars(), D.read_rp_cfg()["maxcars_was"]), (5, 2))
        self.logged("owner", "Raised the car limit for AI traffic")
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "raise"})
        self.assertEqual((st, r.get("error")), (400, "The car limit is already high enough."))
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "back"})
        self.assertEqual((st, r.get("error")), (400, "Unknown action"))
        # switching AI off doesn't put it back (the own-cars cap stays until the owner does)
        self.assertEqual(self.owner.call("/api/roleplay", {"ai": False})[0], 200)
        self.assertEqual((D.rp_maxcars(), D.read_rp_cfg()["maxcars_was"]), (5, 2))
        st, r, _ = self.owner.call("/api/roleplay/maxcars/back", {})
        self.assertEqual((st, r.get("note")), (200, self.restart_note("Put the car limit back")))
        self.assertEqual((D.rp_maxcars(), D.read_rp_cfg()["maxcars_was"]), (2, 0))
        self.logged("owner", "Put the car limit back")
        st, r, _ = self.owner.call("/api/roleplay/maxcars/back", {})
        self.assertEqual((st, r.get("error")), (409, "The car limit was never raised here."))

    def test_refund(self):
        t = D.now()
        fine = {"t": t - 60, "ev": "rpfine", "id": "6750f1a2c3d4", "name": "Bob", "n": 30, "why": "speeding", "by": ""}
        self.events(fine, dict(fine, t=t - 8 * 86400, id="6750f1a2c3d5"), {"t": t - 5, "ev": "rpduty", "name": "Carol", "id": "6750f1a2c3d6"})
        self.write("wallet.tsv", wallet_text([("Bob", 70, 0, 0, 0, 30, 0, 0, t)]))
        st, r, _ = self.owner.call("/api/roleplay/refund", {"event": "6750f1a2c3d4"})
        self.assertEqual((st, r.get("error")), (409, "Credits are off, so a fine can't be given back."))
        self.write("money.txt", "on=on\n")
        for body, want in (({"event": "6750f1a2c3d6"}, (400, "That fine doesn't exist.")),          # not an rpfine line
                           ({"event": "ffffffffffff"}, (400, "That fine doesn't exist.")),
                           ({"event": "x\ny"}, (400, "That fine doesn't exist.")), ({}, (400, "That fine doesn't exist.")),
                           ({"event": "6750f1a2c3d5"}, (409, "That fine is older than 7 days, so it can't be given back."))):
            st, r, _ = self.owner.call("/api/roleplay/refund", body)
            self.assertEqual((st, r.get("error")), want, body)
        self.assertEqual(self.read("walletops.tsv"), "")
        st, r, _ = self.owner.call("/api/roleplay/refund", {"event": "6750f1a2c3d4"})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["note"].startswith("Gave 30 credits back to Bob - it "), r)
        self.logged("owner", "Gave back a roleplay fine to Bob")
        ops = [l.split("\t") for l in self.read("walletops.tsv").splitlines()]
        self.assertEqual([(o[2], o[3], o[4]) for o in ops], [("give", "Bob", "30")])
        self.assertEqual(self.read("rprefunds.txt"), "6750f1a2c3d4\n")
        st, r, _ = self.owner.call("/api/roleplay/refund", {"event": "6750f1a2c3d4"})
        self.assertEqual((st, r.get("error")), (409, "That fine was given back already."))
        self.assertEqual(len(self.read("walletops.tsv").splitlines()), 1)
        mod = self.user("rpm3", "moderator")
        self.assertTrue(next(x for x in mod.call("/api/roleplay/detail")[1]["recent"] if x["ev"] == "rpfine")["refunded"])

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_a_refunded_fine_shows_in_the_wallet_after_the_plugin_applies_it(self):
        self.write("money.txt", "on=on\nminute=0\nstart=0\n")
        body = r'''
local E = esTestG.eco
MP.IsPlayerGuest = function() return false end
local phase = read("phase.txt"):match("%d+")
E.load() E.cfgAt = -1e9 E.readCfg(clock)
if phase == "1" then
  local r = E.wallet("Bob", true) r.bal, r.owner = 100, 100
  E.dirty = true E.save(true)
  clock = realTime()                 -- the prelude's clock runs 5 minutes ahead; the dashboard never reads a future line
  eq(E.charge("Bob", 30, "speeding", "Carol"), 30, "the fine")
  E.save(true)
else
  E.ops()
end
_print("BOB " .. E.w["bob"].bal)
'''
        def run(phase):
            self.write("phase.txt", phase)
            d = tempfile.mkdtemp(prefix="es-rpref-")
            self.addCleanup(shutil.rmtree, d, True)
            script = os.path.join(d, "rp_refund.lua")
            with open(script, "w", encoding="utf-8") as f:
                f.write(SP.PRELUDE % body)
            r = subprocess.run([SP.LUA, script, SP.MAIN, self.stats("")], capture_output=True, text=True, timeout=120, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return int(re.search(r"^BOB (\d+)\r?$", r.stdout, re.M).group(1))
        self.addCleanup(lambda: os.path.exists(self.stats("phase.txt")) and os.remove(self.stats("phase.txt")))
        self.assertEqual(run("1"), 70)
        fid = next(x["id"] for x in D.rp_recent() if x["ev"] == "rpfine")
        self.assertEqual(self.owner.call("/api/roleplay/refund", {"event": fid})[0], 200)
        self.assertEqual(run("2"), 100)
        self.assertEqual({r["name"]: r["balance"] for r in D.read_wallets()[0]}["Bob"], 100)
        self.assertEqual(run("2"), 100)                       # applied once
        self.assertEqual(self.owner.call("/api/roleplay/refund", {"event": fid})[0], 409)


class RpParity(unittest.TestCase):
    """The real plugin's G.rp.readCfg, loadZones and build against the dashboard's readers, on the same files."""

    BODY = r'''
local R = esTestG.rp
esTestLap.map = "/levels/gridmap_v2/info.json"
local function copy(from, to)
  local f = io.open(DIR .. from, "rb")
  if not f then os.remove(DIR .. to) return end
  local b = f:read("a") f:close()
  local g = assert(io.open(DIR .. to, "wb")) g:write(b) g:close()
end
local function keys(t) local o = {} for k in pairs(t) do o[#o + 1] = k end table.sort(o) return table.concat(o, ",") end
local i = 1
while true do
  local f = io.open(DIR .. "cfg" .. i .. ".bin", "rb")
  if not f then break end
  f:close()
  copy("cfg" .. i .. ".bin", "roleplay.txt")
  copy("zones" .. i .. ".bin", "rpzones.tsv")
  R.cfgAt = -1e9 R.c = { on = false }
  R.readCfg(os.time())
  local c = R.c
  local nums = {}
  for _, k in ipairs({ "cops_max", "grace", "fine_speed", "limit_all", "resets_block", "ticket_max", "maxcars_was", "ai_each" }) do nums[#nums + 1] = tostring(c[k]) end
  local zs = {}
  for _, z in ipairs(R.zones or {}) do zs[#zs + 1] = string.format("%s/%s/%d/%s/%s", z.id, z.name, z.lim, tostring(z.on), z.src) end
  table.sort(zs)
  _print(string.format("CASE %d %s %s %s %s %s %s %s %s %s", i, c.on and "on" or "off", c.duty or "-", table.concat(nums, ","),
    keys(c.cop or {}), keys(c.copd or {}), c.ram and "ram" or "noram", c.ai_police or "-", R.zbad and "bad" or "ok", table.concat(zs, ";")))
  i = i + 1
end
'''

    @staticmethod
    def cases():
        zl = "zone=r0000001\tDash\t%s\t0\t0\t0\t60\t50\toff\nzone=r0000002\tDash2\t%s\t500\t0\t0\t60\t70\n" % (MAP, MAP)
        good = zones_tsv([zrow("z0000001"), zrow("z0000002", name="Far", mp=OTHER), zrow("z0000003", name="Gone", x=900)])
        return [
            ("on=on\nduty=anyone\ncop=Carol\ncop=carol\ncopd=Dave\ngrace=15\nlimit_all=10\nresets_block=2\nram=on\nai_police=nocops\n"
             + zl + "over=z0000001\tRenamed\t30\toff\ndel=z0000003\n", good),
            ("on = ON \ngrace=99\nfine_speed=abc\ncops_max=-3\nlimit_all=300\nresets_block=25\nticket_max=2.9\nmaxcars_was=60\nai_each=0\n", good),
            ("on=on\n" + zl, zones_tsv([zrow("z0000001")], end=False)),
            ("on=on\n" + zl, zones_tsv([zrow("z%07d" % i, x=i * 1000) for i in range(101)])),
            ("on=off\n" + zl, good),
            ("on=on\nzone=BAD\tX\t%s\t0\t0\t0\t60\t50\nzone=r0000009\tA;B\t%s\t0\t0\t0\t5\t999\nover=z0000001\t\t\t\n" % (MAP, MAP), good),
            ("﻿on=on\r\nram=on\r\n", ""),
        ]

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_same(self):
        d = tempfile.mkdtemp(prefix="es-rpp-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        cases = self.cases()
        for i, (cfg, zones) in enumerate(cases, 1):
            with open(os.path.join(data, "cfg%d.bin" % i), "wb") as f:
                f.write(cfg.encode("utf-8"))
            if zones:
                with open(os.path.join(data, "zones%d.bin" % i), "wb") as f:
                    f.write(zones.encode("utf-8"))
        script = os.path.join(d, "rp_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=180)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual(len(lua), len(cases), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        low = lambda xs: ",".join(sorted(x.translate(D._LUA_LOWER) for x in xs))
        for i, (cfg, zones) in enumerate(cases, 1):
            for name, text in (("roleplay.txt", cfg), ("rpzones.tsv", zones)):
                path = os.path.join(data, name)
                if text:
                    with open(path, "wb") as f:
                        f.write(text.encode("utf-8"))
                elif os.path.exists(path):
                    os.remove(path)
            c = D.read_rp_cfg(inst)
            game, bad = D.read_rp_zones(inst)
            zs = []
            if c["on"] and not bad:
                zs = sorted("%s/%s/%d/%s/%s" % (z["id"], z["name"], z["kmh"], str(z["on"]).lower(), z["src"])
                            for z in D.rp_zone_list(c, game) if z["map"] == MAP)
            nums = ",".join(str(c[k]) for k in ("cops_max", "grace", "fine_speed", "limit_all", "resets_block", "ticket_max",
                                                "maxcars_was", "ai_each"))
            mine = "%s %s %s %s %s %s %s %s %s" % ("on" if c["on"] else "off", c["duty"] if c["on"] or c["file"] else "-", nums,
                                                    low(c["cop"]), low(c["copd"]), "ram" if c["ram"] else "noram", c["ai_police"],
                                                    "bad" if bad and c["on"] else "ok", ";".join(zs))
            self.assertEqual(mine.rstrip(" "), lua[str(i)].rstrip(" "), "case %d: %r" % (i, cfg[:120]))


# ---------------------------------------------------------------------------------------------- AI traffic (WP5)
class AiTrafficClientStatic(unittest.TestCase):
    """The helper mod's AI traffic part (1.25.0 WP5, addendum A5): every game call goes through try(), the traffic
    call has the fixed two-argument form, the esRpSrc data is checked, and the marks are set after resetSources."""

    def setUp(self):
        self.lua = D.TOOLS_CLIENT_LUA

    def test_every_traffic_and_source_call_goes_through_try(self):
        self.assertIn('local function try(f, ...)\n  if type(f) == "function" then return pcall(f, ...) end', self.lua)
        # no direct call of a traffic module function anywhere (gameplay_traffic.x(...), T.x(...), S.x(...))
        self.assertEqual(re.findall(r"\bgameplay_traffic(?:_source|_trafficUtils)?[.:]\w+\s*\(", self.lua), [])
        for fn in ("srcOff", "srcApply", "srcTurn", "trDelete", "trSetup", "trReport", "simpleGroup"):
            body = body_of(self.lua, fn)
            self.assertEqual(re.findall(r"\b[TSU]\.\w+\s*\(", body), [], fn)
            self.assertEqual(re.findall(r"core_multiSpawn[.:]\w+\s*\(", body), [], fn)
        self.assertIn('try(extensions.load, "gameplay_traffic")', self.lua)
        self.assertIn('try(extensions.load, "gameplay_traffic_source")', self.lua)

    def test_the_traffic_call_has_two_arguments_and_simple_cars(self):
        calls = re.findall(r"setupTraffic\b.*", self.lua)
        # (WP6: n cars, or n + 1 with the AI patrol's police car - trGroup gives the list and the number)
        self.assertEqual(calls, ["setupTraffic, total, { simpleVehs = true, police = pol, activeAmount = total, vehGroup = grp })"])
        self.assertIn("local grp, total = trGroup(n, pol)", body_of(self.lua, "trSetup"))
        self.assertIn("try(T.setActiveAmount, total)", body_of(self.lua, "trSetup"))
        self.assertIn("local civ = simpleGroup(n)", body_of(self.lua, "trGroup"))
        self.assertNotIn("autoLoadFromFile", self.lua)
        grp = body_of(self.lua, "simpleGroup")
        self.assertIn("params.filters.Type = { proptraffic = 1 }", grp)
        self.assertIn("params.allMods, params.allConfigs, params.minPop = false, true, 0", grp)

    def test_source_mode_is_only_default_or_off(self):
        modes = re.findall(r'setSourceMode, "([^"]*)"', self.lua)
        self.assertTrue(modes)
        self.assertEqual(set(modes), {"default", "off"})
        self.assertEqual(self.lua.count("setSourceMode"), len(modes))

    def test_the_marks_come_after_reset_sources(self):
        body = body_of(self.lua, "srcApply")
        reset, add = body.index("try(S.resetSources)"), body.index('try(S.addSource, "vehicle", id)')
        marks = [m.start() for m in re.finditer("trafficClearRadius|ignoreTraffic", body)]
        self.assertEqual(len(marks), 2)
        self.assertTrue(reset < add < min(marks), body)
        self.assertIn('"trafficClearRadius", 0, "160"', body)
        self.assertIn('"ignoreTraffic", 0, "true"', body)

    def test_esrpsrc_checks_every_item(self):
        body = body_of(self.lua, "onRpSrc")
        for want in ("pcall(jsonDecode, data", "for i = 1, 16 do", '#s <= 12 and s:match("^%d+%-%d+$")',
                     "try(MPVehicleGE.isOwn, gid)", "okO and not own", "gid > 0", "be:getObjectByID(gid)",
                     "try(MPVehicleGE.getGameVehicleID, s)"):
            self.assertIn(want, body)
        self.assertIn('AddEventHandler("esRpSrc", onRpSrc)', self.lua)

    def test_ai_is_clamped_to_12_and_the_report_holds_at_most_12(self):
        self.assertIn("math.max(0, math.min(12, math.floor(ai)))", body_of(self.lua, "onRp"))
        rep = body_of(self.lua, "trReport")
        self.assertIn("if #items >= 12 then break end", rep)
        self.assertIn("try(MPVehicleGE.isOwn, id)", rep)
        self.assertIn("try(MPVehicleGE.getServerVehicleID, id)", rep)
        self.assertIn("if #msg <= 300 then", rep)

    def test_the_ai_tag_and_word(self):
        self.assertIn('ai = { "AI", 140, 140, 140 }', self.lua)
        self.assertIn("AI", D.GAME_HUD_TEXT)


AI_SIM = r"""
local calls, setupArgs, groupParams = {}, nil, nil
local function rec(name) return function(...) local p = {} for i = 1, select("#", ...) do p[#p + 1] = tostring((select(i, ...))) end calls[#calls + 1] = name .. "(" .. table.concat(p, ",") .. ")" end end
local function has(s) for _, c in ipairs(calls) do if c == s then return true end end return false end
local function idx(s) for i, c in ipairs(calls) do if c == s then return i end end return nil end
gameplay_traffic = {
  setupTraffic = function(...) setupArgs = table.pack(...) calls[#calls + 1] = "setup" end,
  setActiveAmount = rec("active"), deleteVehicles = rec("delete"), setTrafficVars = rec("vars"), setFocus = rec("focus"),
  getTrafficList = function() return { 12, 11, 7 } end,
}
gameplay_traffic_trafficUtils = { getBaseGroupParams = function() return { filters = { Country = 1 } } end }
core_multiSpawn = { createGroup = function(n, p) groupParams = p return { { model = "simple_traffic" } } end }
local addOk = true
gameplay_traffic_source = {
  resetSources = function() calls[#calls + 1] = "reset" for _, o in pairs(OBJ) do o.marks = nil end end,
  addSource = function(m, id) calls[#calls + 1] = "add " .. m .. " " .. id return addOk end,
  setSourceMode = function(m, o) calls[#calls + 1] = "mode " .. m .. (o and (" " .. tostring(o.interval)) or "") end,
  updateSource = rec("update"),
}
for _, id in ipairs({ 7, 8, 9, 11, 12 }) do
  OBJ[id].setDynDataFieldbyName = function(self, k, i, v) self.marks = self.marks or {} self.marks[k] = v
    calls[#calls + 1] = "mark " .. id .. " " .. k end
end
be.getPlayerVehicleID = function() return -1 end
MPVehicleGE.getGameVehicleID = function(s) return ({ ["3-0"] = 7, ["4-0"] = 8, ["0-1"] = 12 })[s] or -1 end
local function reports() local n = 0 for _, s in ipairs(sent) do if s:find('^esRpUp {"k":"ai"') then n = n + 1 end end return n end
"""


@unittest.skipUnless(LUA, "no Lua interpreter installed")
class AiTrafficClientRuns(unittest.TestCase):
    def test_setup_report_change_and_off(self):
        run_sim(self, AI_SIM + r"""
DEC['ai2'] = { b = 0, ai = 2, pol = 0, hw = 0, gh = 0 }
DEC['ai3'] = { ai = 3 }
DEC['ai0'] = { ai = 0 }
DEC['ai99'] = { ai = 99 }
DEC['aineg'] = { ai = -4 }
local h = handlers
h.esRp("aineg") frames(1)
assert(#calls == 0 and #loaded == 0, "traffic for ai < 0")
h.esRp("ai2") frames(0.1)
assert(loaded[1] == "gameplay_traffic", tostring(loaded[1]))
assert(setupArgs and setupArgs.n == 2 and setupArgs[1] == 2, "setupTraffic arguments")
local o = setupArgs[2]
assert(type(o) == "table" and o.simpleVehs == true and o.police == false and o.activeAmount == 2 and type(o.vehGroup) == "table")
assert(groupParams.filters.Type.proptraffic == 1 and groupParams.allMods == false and groupParams.filters.Country == 1)
assert(has("active(2)"), table.concat(calls, ","))
-- the report 3 s after the set-up: our own traffic cars only (12 and 11; 7 is another player's)
frames(2.5) assert(reports() == 0)
frames(0.6)
assert(reports() == 1 and last(sent) == 'esRpUp {"k":"ai","v":["0-1","0-0"]}', tostring(last(sent)))
frames(29) assert(reports() == 1) frames(1.1) assert(reports() == 2, "no report after 30 s")
-- n -> m: delete, wait 5 s, set up again
calls = {} setupArgs = nil
h.esRp("ai3") frames(0.1)
assert(calls[1] == "delete()" and setupArgs == nil, table.concat(calls, ","))
frames(4.8) assert(setupArgs == nil, "set up again before 5 s")
frames(0.4) assert(setupArgs and setupArgs[1] == 3, "not set up again after 5 s")
-- 99 is 12 at most
h.esRp("ai99") frames(5.5)
assert(setupArgs[1] == 12, tostring(setupArgs[1]))
-- 0: deleted at once, nothing more
calls = {}
h.esRp("ai0") frames(0.1)
assert(calls[1] == "delete()", table.concat(calls, ","))
frames(40) assert(#calls == 1, table.concat(calls, ","))
-- unload and the end of a mission clear the traffic
h.esRp("ai2") frames(0.2) calls = {}
M.onClientEndMission()
assert(has("delete()"), "not cleared at the end of the mission")
h.esRp("ai2") frames(0.2) calls = {}
M.onExtensionUnloaded()
assert(has("delete()"), "not cleared on unload")
assert(#logs == 0, table.concat(logs, ","))
""")

    def test_esrpsrc_spreads_the_traffic_and_checks_the_data(self):
        run_sim(self, AI_SIM + r"""
DEC['ai6'] = { ai = 6 }
DEC['ai0'] = { ai = 0 }
DEC['src'] = { s = { "3-0", "4-0", "0-1", "9-9", "x", 5, string.rep("1", 13), "3-0x" } }
DEC['src2'] = { s = { "4-0" } }
DEC['empty'] = { s = {} }
DEC['bad'] = { s = "3-0" }
local long = {} for i = 1, 20 do long[i] = "3-0" end
DEC['long'] = { s = long }
local h = handlers
-- before ai > 0 nothing is done with a list
h.esRpSrc("src") frames(1)
assert(#calls == 0, "a list was used while ai = 0")
h.esRp("ai6") frames(0.1)
-- the stored list is applied once the traffic is set up: reset, sources, marks after the reset, then the mode
local r, a7, m7, md = idx("reset"), idx("add vehicle 7"), idx("mark 7 trafficClearRadius"), idx("mode default 5")
assert(r and a7 and m7 and md and r < a7 and a7 < m7, table.concat(calls, ","))
assert(has("add vehicle 8") and not has("add vehicle 12") and not has("add vehicle 9"), table.concat(calls, ","))
assert(OBJ[7].marks.trafficClearRadius == "160" and OBJ[7].marks.ignoreTraffic == "true" and OBJ[8].marks.ignoreTraffic == "true")
assert(OBJ[12].marks == nil and OBJ[11].marks == nil, "our own car was marked")
-- our own 5 s timer moves the source on
frames(5.1) assert(has("update()"), "updateSource not called")
-- a new list at most once per 5 s; the newest one waits
calls = {}
h.esRpSrc("src2") h.esRpSrc("src") h.esRpSrc("src2") frames(0.2)
local n1 = 0 for _, c in ipairs(calls) do if c == "reset" then n1 = n1 + 1 end end
assert(n1 <= 1, "applied more than once")
frames(5.1)
assert(not has("add vehicle 7") or idx("add vehicle 8") > idx("add vehicle 7"), table.concat(calls, ","))
-- odd data is ignored; at most 16 entries are read
calls = {}
h.esRpSrc("bad") h.esRpSrc("nope") h.esRpSrc(nil) frames(5.2)
assert(not has("reset"), "odd data was used")
h.esRpSrc("long") frames(5.2)
local adds = 0 for _, c in ipairs(calls) do if c == "add vehicle 7" then adds = adds + 1 end end
assert(adds == 16, "read " .. adds .. " entries")
-- fallback: the source module takes no car -> the focus goes round the list
addOk = false calls = {}
h.esRpSrc("src") frames(5.2)
frames(5.1)
local f = 0 for _, c in ipairs(calls) do if c:find("^focus%(vehicle") then f = f + 1 end end
assert(f >= 1, table.concat(calls, ","))
-- an empty list and ai 0 put the traffic back on the camera
calls = {}
h.esRpSrc("empty") frames(5.2)
assert(has("focus()") or has("reset"), table.concat(calls, ","))
addOk = true h.esRpSrc("src") frames(5.2) calls = {}
h.esRp("ai0") frames(0.1)
assert(has("reset") and has("mode off") and has("delete()"), table.concat(calls, ","))
-- missing modules: nothing breaks
gameplay_traffic_source, gameplay_traffic = nil, nil
h.esRp("ai6") frames(1) h.esRpSrc("src") frames(6) h.esRp("ai0") frames(1)
assert(#logs == 0, table.concat(logs, ","))
""")


# ---------------------------------------------------------------------------------------------- AI patrol (WP6)
class AiPatrolClientStatic(unittest.TestCase):
    """The helper mod's AI patrol part (1.25.0 WP6, [spec] 5.11 and 7.2, addendum A5.3 and A12): one police car of the
    game's own police configs, fixed pursuit settings through try(), never the pursuit manager, and reports of the
    own player car only, as fixed texts."""

    def setUp(self):
        self.lua = D.TOOLS_CLIENT_LUA

    def test_police_calls_go_through_try_and_never_the_pursuit_manager(self):
        self.assertNotIn("gameplay_pursuit", self.lua)
        self.assertEqual(re.findall(r"\bgameplay_police[.:]\w+\s*\(", self.lua), [])
        self.assertEqual(re.findall(r"try\(\w+\.setPursuitVars[^)]*\)", self.lua),
                         ["try(P.setPursuitVars)", "try(gameplay_police.setPursuitVars, { autoRelease = true, roadblockFrequency = 0 })"])
        for fn in ("policeCar", "trGroup", "purMine"):
            body = body_of(self.lua, fn)
            self.assertEqual(re.findall(r"\b[TSUP]\.\w+\s*\(", body), [], fn)
            self.assertEqual(re.findall(r"core_multiSpawn[.:]\w+\s*\(", body), [], fn)
            self.assertEqual(re.findall(r"MPVehicleGE[.:]\w+\s*\(", body), [], fn)
        # (second review) always the one plain patrol car the server accepts: no pick from the game's police configs
        car = body_of(self.lua, "policeCar")
        self.assertEqual(car.strip(), 'return { model = "fullsize", config = "police" }')
        self.assertNotIn("Config Type", self.lua)
        self.assertNotIn("POLICE_MODELS", self.lua)

    def test_reports_are_fixed_texts_about_the_own_player_car(self):
        act = re.search(r"local PUR_ACT = \{(.*?)\}\n", self.lua, re.S).group(1)
        self.assertEqual(sorted(re.findall(r"(\w+) = '(\{[^']*\})'", act)),
                         [(a, '{"k":"pur","a":"%s"}' % a) for a in ("arrest", "evade", "start")])
        off = re.search(r"local PUR_OFF = \{(.*?)\}\n", self.lua, re.S).group(1)
        words = ("speeding", "racing", "hitPolice", "hitTraffic", "reckless", "wrongWay", "intersection")
        self.assertEqual(sorted(re.findall(r"(\w+) = '(\{[^']*\})'", off)),
                         sorted((w, '{"k":"pur","a":"off","o":"%s"}' % w) for w in words))
        mine = body_of(self.lua, "purMine")
        for want in ("rp.pol ~= 1", "tr.pol ~= 1", 'type(vehId) ~= "number"', "be:getPlayerVehicleID(0)", "me ~= vehId",
                     "try(MPVehicleGE.isOwn, vehId)", "own == true"):
            self.assertIn(want, mine)
        for fn in ("onPurAction", "onPurOffense"):
            self.assertIn("purMine(vehId)", body_of(self.lua, fn))
        # only what is in the queue (fixed texts) is sent, one a second, through the same gap as the crash reports
        step = body_of(self.lua, "purStep")
        self.assertIn('TriggerServerEvent("esRpUp", table.remove(pur.q, 1))', step)
        self.assertIn("pur.wait >= 1", step)
        self.assertIn("pur.wait >= 1", body_of(self.lua, "watchStep"))
        self.assertIn("M.onPursuitAction = function(vehId, action)\n  if rp.pol ~= 1 then return end", self.lua)
        self.assertIn("M.onPursuitOffense = function(vehId, key)\n  if rp.pol ~= 1 then return end", self.lua)
        self.assertIn("rp.pol = (rp.ai >= 1 and d.pol == 1) and 1 or 0", body_of(self.lua, "onRp"))

    def test_the_police_car_matches_the_plugin(self):
        """The helper mod spawns exactly the one model and config the plugin takes as the AI patrol's police car
        (second review: the plain patrol car only, no fast or special police config of any model)."""
        client = re.findall(r'return \{ model = "(\w+)", config = "(\w+)" \}', body_of(self.lua, "policeCar"))
        with open(os.path.join(harness.ROOT, "dashboard", "EasyServerStats", "main.lua"), encoding="utf-8") as f:
            main = f.read()
        line = re.search(r"^  R\.POLMOD, R\.POLCFG = (.*)$", main, re.M).group(1)
        self.assertEqual(line, '{ fullsize = true }, { ["fullsize/police"] = true }')
        self.assertEqual(client, [("fullsize", "police")])


AI_PATROL_SIM = AI_SIM + r"""
local pv = {}
gameplay_police = { setPursuitVars = function(v) pv[#pv + 1] = v == nil and "reset" or (tostring(v.autoRelease) .. "," .. tostring(v.roadblockFrequency)) end }
be.getPlayerVehicleID = function() return 11 end
DEC['pol'] = { ai = 2, pol = 1 }
DEC['pol0'] = { ai = 2, pol = 0 }
DEC['polnoai'] = { ai = 0, pol = 1 }
DEC['ai0'] = { ai = 0 }
local h = handlers
local function purs() local out = {} for _, s in ipairs(sent) do if s:find('^esRpUp {"k":"pur"') then out[#out + 1] = s:sub(8) end end return out end
"""


@unittest.skipUnless(LUA, "no Lua interpreter installed")
class AiPatrolClientRuns(unittest.TestCase):
    def test_police_car_settings_and_reports(self):
        run_sim(self, AI_PATROL_SIM + r"""
-- pol without AI cars is nothing; a pursuit before pol is ignored
h.esRp("polnoai") frames(1)
assert(setupArgs == nil, "traffic without ai")
M.onPursuitAction(11, "start") frames(2) assert(#purs() == 0)
-- pol 1: n + 1 cars, the police car first, fixed pursuit settings
h.esRp("pol") frames(0.1)
assert(setupArgs and setupArgs.n == 2 and setupArgs[1] == 3, "not n + 1 cars")
local o = setupArgs[2]
assert(o.police == true and o.simpleVehs == true and o.activeAmount == 3 and #o.vehGroup == 3)
assert(o.vehGroup[1].model == "fullsize" and o.vehGroup[1].config == "police")
assert(o.vehGroup[2].model == "simple_traffic" and o.vehGroup[3].model == "simple_traffic")
assert(has("active(3)"), table.concat(calls, ","))
assert(pv[1] == "true,0", tostring(pv[1]))
-- our own player car: a start; the same start again within 3 s is one
M.onPursuitAction(11, "start") M.onPursuitAction(11, "start") frames(1.2)
assert(#purs() == 1 and purs()[1] == '{"k":"pur","a":"start"}', table.concat(purs(), ";"))
-- our AI car, another player's car, a word not reported, odd values: nothing
M.onPursuitAction(12, "arrest") M.onPursuitAction(7, "arrest") M.onPursuitAction(11, "release")
M.onPursuitAction(11, "roadblock") M.onPursuitAction("11", "arrest") M.onPursuitAction(11, {}) M.onPursuitAction(nil, nil)
frames(3) assert(#purs() == 1, table.concat(purs(), ";"))
-- offences: the fixed words only, one in 10 s
M.onPursuitOffense(11, "speeding") M.onPursuitOffense(11, "racing") M.onPursuitOffense(11, 'x"y') frames(1.2)
assert(#purs() == 2 and last(purs()) == '{"k":"pur","a":"off","o":"speeding"}', table.concat(purs(), ";"))
frames(10) M.onPursuitOffense(11, "made up") M.onPursuitOffense(12, "racing") frames(2)
assert(#purs() == 2, table.concat(purs(), ";"))
M.onPursuitOffense(11, "racing") frames(1.2) assert(#purs() == 3)
-- results go first (a waiting offence is dropped), one a second
frames(10)
M.onPursuitOffense(11, "reckless") M.onPursuitAction(11, "arrest") M.onPursuitAction(11, "evade")
frames(0.1) assert(#purs() == 4 and purs()[4] == '{"k":"pur","a":"arrest"}', table.concat(purs(), ";"))
frames(0.5) assert(#purs() == 4, "two reports within a second")
frames(0.6) assert(#purs() == 5 and purs()[5] == '{"k":"pur","a":"evade"}', table.concat(purs(), ";"))
frames(3) assert(#purs() == 5)
-- pol 0 (someone went on duty): deleted, the game's own pursuit settings back, set up again without police
calls, pv, setupArgs = {}, {}, nil
h.esRp("pol0") frames(0.1)
assert(calls[1] == "delete()" and pv[1] == "reset", table.concat(calls, ",") .. " / " .. table.concat(pv, ","))
frames(5.5)
assert(setupArgs and setupArgs[1] == 2 and setupArgs[2].police == false and #setupArgs[2].vehGroup == 1)
M.onPursuitAction(11, "arrest") frames(2) assert(#purs() == 5, "a report with pol 0")
-- set up again with police: the same plain patrol car
h.esRp("pol") frames(5.6)
assert(setupArgs[2].vehGroup[1].model == "fullsize" and setupArgs[2].vehGroup[1].config == "police")
-- ai 0: deleted, settings back; the police module missing: nothing breaks
pv = {}
h.esRp("ai0") frames(0.2) assert(pv[1] == "reset")
gameplay_police = nil
h.esRp("pol") frames(6) M.onPursuitAction(11, "start") frames(2) h.esRp("ai0") frames(1)
assert(#logs == 0, table.concat(logs, ","))
""")

    def test_crash_reports_still_go_out_without_ai_patrol(self):
        run_sim(self, AI_PATROL_SIM + r"""
DEC['hw'] = { hw = 1 }
h.esRp("hw") frames(1.5)
assert(tracked[11] ~= nil, "our car isn't watched")
M.onVehicleCrashEnded({ vehId = 11, sanitizedData = { touchedVehIds = { 7 }, initialImpactSpeed = 12 } })
frames(1.5)
local n = 0 for _, s in ipairs(sent) do if s:find('^esRpUp {"k":"hit"') then n = n + 1 end end
assert(n == 1, "the crash report was held back: " .. table.concat(sent, ";"))
""")


class AiPatrolDashboard(RpBase):
    def test_an_ai_patrol_arrest_in_the_last_24_hours(self):
        t = int(time.time())
        ok = D.rp_event({"t": t, "ev": "rparrest", "cop": "", "ai": 1, "name": "Bob", "lvl": 1, "n": 50, "r": 0})
        self.assertEqual(ok, {"t": t, "ev": "rparrest", "name": "Bob", "cop": "", "lvl": 1, "n": 50, "ai": True})
        self.assertIsNone(D.rp_event({"t": t, "ev": "rparrest", "cop": "", "name": "Bob", "lvl": 1}), "no officer and not the AI")
        self.assertIsNone(D.rp_event({"t": t, "ev": "rparrest", "cop": "", "ai": True, "name": "Bob"}))
        x = D.rp_event({"t": t, "ev": "rparrest", "cop": "Carol", "ai": 1, "name": "Bob", "lvl": 2, "n": 100})
        self.assertEqual((x["cop"], "ai" in x), ("Carol", False), "an officer's arrest became the AI's")

    def test_the_car_limit_counts_the_police_car(self):
        need = lambda **kw: D.rp_maxcars_need(dict(D.rp_defaults(), **kw))
        self.assertEqual(need(ai_mode="each", own_cars=2, ai_each=1), 3)
        self.assertEqual(need(ai_mode="each", own_cars=2, ai_each=1, ai_police="nocops"), 4)
        self.assertEqual(need(ai_mode="host", own_cars=2, ai_total=6, ai_police="nocops"), 8, "shared mode has no police car")

    def test_the_card_offers_the_switch_only_for_each_players_own_game(self):
        with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", "games.jsx"), encoding="utf-8") as f:
            ui = f.read()
        self.assertIn('if (d.cfg.ai_mode === "each") body.ai_police = chk("rp_aipol") ? "nocops" : "off";', ui)
        self.assertIn('<Toggle id="rp_aipol"', ui)
        self.assertIn("AI police hasn't been tried in a real game yet", ui)
        self.assertNotIn("AI patrol and no collisions with AI cars are not built yet", ui)


class AiTrafficConfig(RpBase):
    def test_defaults_and_damaged_lines(self):
        c = D.read_rp_cfg()
        self.assertEqual((c["ai_mode"], c["host"], c["bg_name"], c["host_fallback"], c["maxplayers_was"]), ("host", [], "", "none", 0))
        self.write("roleplay.txt", "on=on\nai=on\nai_mode=xyz\n" + "".join("host=Host%d\n" % i for i in range(6))
                   + "host=host1\nbg_name=#bad\nbg_name=Second\nmaxplayers_was=2000\n")
        c = D.read_rp_cfg()
        self.assertEqual((c["ai_mode"], c["host"], c["bg_name"], c["host_fallback"], c["maxplayers_was"]),
                         ("host", ["Host0", "Host1", "Host2", "Host3"], "", "none", 1000))    # clamped, as in the plugin
        self.write("roleplay.txt", "ai_mode=EACH\nhost_fallback=each\nhost=Alice\nhost=MyServer Traffic\nbg_name=myserver traffic\n")
        c = D.read_rp_cfg()
        self.assertEqual((c["ai_mode"], c["host_fallback"], c["host"], c["bg_name"]), ("each", "each", ["Alice"], "myserver traffic"))

    def test_round_trip_and_the_car_limit_needed(self):
        c = D.read_rp_cfg()
        c.update(on=True, ai=True, host=["Alice", "alice", "Bob", "x\nhost=evil"], bg_name="MyServer Traffic", host_fallback="each",
                 maxplayers_was=11)
        text = D.write_rp_cfg(c)
        for line in ("ai_mode=host", "host=Alice", "host=Bob", "host=xhost=evil", "bg_name=MyServer Traffic", "host_fallback=each",
                     "maxplayers_was=11"):
            self.assertIn("\n" + line + "\n", text)
        self.assertEqual(text.count("\nhost="), 3)
        back = D.read_rp_cfg()
        self.assertEqual((back["host"], back["bg_name"], back["maxplayers_was"]), (["Alice", "Bob", "xhost=evil"], "MyServer Traffic", 11))
        need = lambda **kw: D.rp_maxcars_need(dict(D.rp_defaults(), **kw))
        self.assertEqual(need(), 2 + 6)                                       # shared: own_cars + ai_total
        self.assertEqual(need(ai_mode="each"), 2 + 1)                         # each: own_cars + ai_each
        self.assertEqual(need(host_fallback="each", ai_total=1, ai_each=3), 2 + 3)

    def test_background_join_and_leave_lines_are_skipped(self):
        t = D.now() - 30
        self.events({"t": t, "ev": "join", "id": 1, "name": "Alice"}, {"t": t, "ev": "join", "id": 2, "name": "Traffic", "bg": True},
                    {"t": t + 1, "ev": "leave", "id": 2, "name": "Traffic", "bg": True}, {"t": t + 1, "ev": "count", "n": 1},
                    {"t": t + 2, "ev": "join", "id": 3, "name": "Faker", "bg": "true"})
        evs = D.read_events(t - 1)
        self.assertEqual([(e["ev"], e.get("name")) for e in evs], [("join", "Alice"), ("count", None), ("join", "Faker")])
        self.assertTrue(D.is_bg_event({"ev": "leave", "bg": True}))
        self.assertFalse(D.is_bg_event({"ev": "rpfine", "bg": True}))

    def test_routes(self):
        p = "/api/roleplay/traffic"
        self.assertEqual(D.required_role("POST", p), "owner")
        self.assertIn(p, D.OWNER_WRITE)
        self.assertNotIn(p, D._PG_EXACT)
        self.assertTrue(callable(getattr(D.Handler, D.api_handler_name("POST", p), None)))
        self.assertEqual(D.describe_action(p, {"ai_mode": "host"}), "Changed who drives the AI traffic")
        for k in ("hosts", "bg_name"):
            self.assertNotIn(k, D.SAFE_FIELDS)


@unittest.skipUnless(not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1", "live tests run on Linux")
class AiTrafficHttp(RpBase):
    setUpClass = classmethod(RpHttp.setUpClass.__func__)
    user, role, logged = RpHttp.user, RpHttp.role, RpHttp.logged

    def test_who_drives_is_the_owners(self):
        D.write_rp_cfg(dict(D.read_rp_cfg(), on=True, ai=True, cop=["Carol"]))
        before = self.read("roleplay.txt")
        # admins change the rest, never who drives the AI traffic
        for k, v in (("ai_mode", "each"), ("hosts", ["Eve"]), ("host", ["Eve"]), ("bg_name", "Eve"), ("host_fallback", "each")):
            st, r, _ = self.owner.call("/api/roleplay", {k: v, "grace": 12})
            self.assertEqual((st, r.get("error")), (400, "Only the owner can change who drives the AI traffic."), k)
        st, r, _ = self.owner.call("/api/roleplay", {"maxplayers_was": 30, "grace": 12})
        self.assertEqual(st, 200, r)
        self.assertEqual(D.read_rp_cfg()["maxplayers_was"], 0)          # never from here
        before = self.read("roleplay.txt")
        admin = self.user("rpadm", "admin")
        body = {"ai_mode": "host", "hosts": ["Alice"], "bg_name": "MyServer Traffic", "host_fallback": "each"}
        for who in (admin, self.user("rpmod3", "moderator"), self.user("rpcfg3", self.role(["config"]))):
            self.assertEqual(who.call("/api/roleplay/traffic", body)[0], 403)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        self.assertEqual(nocsrf.call("/api/roleplay/traffic", body)[0], 403)
        self.assertEqual(self.read("roleplay.txt"), before)
        for bad, err in (({"hosts": ["A", "B", "C", "D", "E"]}, "Only up to 4 names."),
                         ({"hosts": ["Al\tice"]}, "Type the player's name as the game shows it"),
                         ({"hosts": ["C" * 33]}, "Type the player's name as the game shows it"),
                         ({"hosts": "Alice"}, "Type the player's name as the game shows it"),
                         ({"bg_name": " Pad"}, "Type the player's name as the game shows it"),
                         ({"bg_name": 5}, "Type the player's name as the game shows it"),
                         ({"ai_mode": "shared"}, "Pick a value from the list"), ({"host_fallback": True}, "Pick a value from the list"),
                         ({"bg_name": "carol"}, "That name is already on another list."),
                         ({"bg_name": "Alice", "hosts": ["ALICE"]}, "That name is already on another list.")):
            st, r, _ = self.owner.call("/api/roleplay/traffic", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(self.read("roleplay.txt"), before)
        st, r, _ = self.owner.call("/api/roleplay/traffic", dict(body, hosts=["Alice", "alice", "Bob"]))
        self.assertEqual(st, 200, r)
        c = D.read_rp_cfg()
        self.assertEqual((c["ai_mode"], c["host"], c["bg_name"], c["host_fallback"], c["cop"], c["grace"]),
                         ("host", ["Alice", "Bob"], "MyServer Traffic", "each", ["Carol"], 12))
        self.logged("owner", "Changed who drives the AI traffic")
        # every account sees whether a host is set, never the names; moderators see the names
        view = self.user("rpview3", "viewer")
        self.write("online.json", json.dumps({"t": D.now(), "players": ["Zed"]}))
        d = view.call("/api/roleplay")[1]
        self.assertNotIn("Alice", json.dumps(d))
        self.assertNotIn("MyServer", json.dumps(d))
        self.assertEqual((d["hosts"], d["bg_set"], d["host_on"], d["maxcars_need"]), (2, True, False, 8))
        self.assertNotIn("maxplayers_was", d["limits"])
        self.write("online.json", json.dumps({"t": D.now(), "players": ["Zed"], "bg": {"cars": 3, "moved": D.now()}}))
        self.assertTrue(view.call("/api/roleplay")[1]["host_on"])
        self.write("online.json", json.dumps({"t": D.now(), "players": ["bob"]}))
        self.assertTrue(view.call("/api/roleplay")[1]["host_on"])
        det = self.owner.call("/api/roleplay/detail")[1]
        self.assertEqual((det["hosts"], det["bg_name"]), (["Alice", "Bob"], "MyServer Traffic"))
        # a key not sent keeps its value; the owner clears the background name
        self.assertEqual(self.owner.call("/api/roleplay/traffic", {"bg_name": ""})[0], 200)
        c = D.read_rp_cfg()
        self.assertEqual((c["bg_name"], c["host"], c["host_fallback"]), ("", ["Alice", "Bob"], "each"))
        self.assertNotIn("bg_name=", self.read("roleplay.txt"))


class AiTrafficParity(unittest.TestCase):
    """The plugin's G.rp.readCfg and the dashboard read the AI keys the same way."""
    BODY = r'''
local R = esTestG.rp
local i = 1
while true do
  local f = io.open(DIR .. "cfg" .. i .. ".bin", "rb")
  if not f then break end
  local b = f:read("a") f:close()
  local g = assert(io.open(DIR .. "roleplay.txt", "wb")) g:write(b) g:close()
  R.cfgAt = -1e9 R.c = { on = false }
  R.readCfg(os.time())
  local c = R.c
  _print(string.format("CASE %d %s|%s|%s|%s|%d", i, tostring(c.ai_mode), table.concat(c.hosts or {}, ","), tostring(c.bg_name),
    tostring(c.host_fallback), c.maxplayers_was or -1))
  i = i + 1
end
'''
    CASES = ("on=on\nai=on\n",
             "on=on\nai_mode=each\nhost_fallback=EACH\nhost=Alice\nhost= Bob \nhost=alice\nbg_name=Traffic One\nmaxplayers_was=12\n",
             "on=on\n" + "".join("host=H%d\n" % i for i in range(7)) + "bg_name=#x\nbg_name=Late\nai_mode=xyz\nmaxplayers_was=5000\n",
             "on=on\nhost=Traffic\nhost=" + "N" * 33 + "\nhost=Ok\nbg_name=traffic\nhost_fallback=nope\n",
             "on=off\nai_mode=each\nhost=Alice\n")

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_and_the_dashboard_read_the_ai_keys_the_same(self):
        d = tempfile.mkdtemp(prefix="es-rpai-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        for i, cfg in enumerate(self.CASES, 1):
            with open(os.path.join(data, "cfg%d.bin" % i), "wb") as f:
                f.write(cfg.encode("utf-8"))
        script = os.path.join(d, "rp_ai_parity.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, timeout=180)
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out + r.stderr.decode("utf-8", "replace"))
        lua = dict(re.findall(r"^CASE (\d+) (.*?)\r?$", out, re.M))
        self.assertEqual(len(lua), len(self.CASES), out)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data)
        for i, cfg in enumerate(self.CASES, 1):
            with open(os.path.join(data, "roleplay.txt"), "wb") as f:
                f.write(cfg.encode("utf-8"))
            c = D.read_rp_cfg(inst)
            low = lambda s: s.translate(D._LUA_LOWER)
            mine = "%s|%s|%s|%s|%d" % (c["ai_mode"], ",".join(low(h) for h in c["host"]), low(c["bg_name"]), c["host_fallback"],
                                       c["maxplayers_was"])
            self.assertEqual(mine, lua[str(i)], "case %d: %r" % (i, cfg))


# ----------------------------------------------------------------------------- the background traffic game (WP5B)
# EasyServer starts a second BeamNG.drive on the hoster's Windows PC with the server (addendum A9-A11 and the owner's
# decision of 4 Dec 2026). Nothing real is ever started here: a made-up Windows PC (temp folders, made-up registry
# values, a fake process list) and, where a program must run, a tiny Python script as the "launcher". These tests run
# on Linux too, where the feature itself is never offered.
G_EXE = ("BeamNG.drive.exe", os.path.join("Bin64", "BeamNG.drive.x64.exe"))
USHORT = os.path.join(os.sep, "es-short", "traffic-game", "user")
FAKE_LAUNCHER = r'''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))           # (its environment holds no ES_* names: tg_env)
with open(os.path.join(here, "args.json"), "w") as f:
    json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": sorted(os.environ)}, f)
if os.path.exists(os.path.join(here, "exit.flag")):
    sys.exit(2)
time.sleep(120)
'''


class FakeProc:
    """A subprocess.Popen stand-in: alive until terminate() or die()."""
    _next = [70000]

    def __init__(self):
        FakeProc._next[0] += 1
        self.pid, self.code, self.terminated = FakeProc._next[0], None, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated, self.code = True, 1

    def wait(self, timeout=None):
        return self.code

    def die(self):
        self.code = 2


def touch(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class TrafficGameStatic(unittest.TestCase):
    def test_the_argument_list_is_fixed(self):
        tail = ["--port", "4450", "--user-path", "U", "--no-update", "--", "-userpath", "US"]
        self.assertEqual(D.tg_argv(["L.exe"], "U", "US"), ["L.exe"] + tail + ["-lua", "extensions.load('easyserverTrafficJoin')"])
        self.assertEqual(D.tg_argv(["L.exe"], "U", "US", join=False), ["L.exe"] + tail)      # the set-up never joins
        self.assertNotIn(" ", D.TG_LUA_ARG)
        self.assertNotIn('"', D.TG_LUA_ARG)

    def test_the_join_file(self):
        for bad in (0, 65536, -1, "30814", 30814.0, True, None):
            with self.assertRaises(ValueError):
                D.traffic_join_lua(bad)
        lua = D.traffic_join_lua(30814).decode("utf-8")
        self.assertIn("local PORT = 30814\n", lua)
        self.assertNotRegex(lua, r"(?<![\w.:])load\s*\(")
        for word in ("loadstring", "dofile", "io.", "os.", "require", "queueLuaCommand", "TriggerServerEvent"):
            self.assertNotIn(word, lua)
        self.assertEqual(set(re.findall(r"N\.(\w+)", lua)), {"isMPSession", "isLauncherConnected", "isLoggedIn", "connectToServer"})
        self.assertIn('try(N.connectToServer, "127.0.0.1", PORT, "EasyServer", true)', lua)
        self.assertIn("try(quit)", lua)

    @unittest.skipUnless(LUA, "no Lua interpreter installed")
    def test_the_join_file_runs(self):
        body = r'''
local calls, quits = {}, 0
local session, launcher, logged = false, false, false
MPCoreNetwork = { isMPSession = function() return session end, isLauncherConnected = function() return launcher end,
  isLoggedIn = function() return logged end,
  connectToServer = function(ip, port, name, skip) calls[#calls + 1] = ip .. ":" .. port .. ":" .. name .. ":" .. tostring(skip) end }
quit = function() quits = quits + 1 end
local M = assert(load(io.read("a")))()
local function run(secs) for _ = 1, secs * 10 do M.onUpdate(0.1) end end
run(10) assert(#calls == 0, "joined before the login")
launcher, logged = true, true
run(3) assert(#calls == 1 and calls[1] == "127.0.0.1:30814:EasyServer:true", tostring(calls[1]))
run(30) assert(#calls == 1, "tried again within a minute")
run(31) assert(#calls == 2)
run(300) assert(#calls == 3, "more than 3 tries")
session = true run(5) session = false
run(50) assert(quits == 0, "quit too early")
run(12) assert(quits >= 1, "never quit")
M.onUpdate(0 / 0) M.onUpdate(-1) M.onUpdate("x")
MPCoreNetwork = nil run(5)
MPCoreNetwork = { isMPSession = function() error("boom") end } run(5)
print("ok")
'''
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "join.lua")
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            r = subprocess.run([LUA, path], input=D.traffic_join_lua(30814).decode(), capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)

    def test_routes(self):
        p = "/api/roleplay/bg"
        self.assertEqual((D.required_role("POST", p), D.perm_group("POST", p)), ("owner", "owner"))
        self.assertEqual(D.required_role("GET", p), "admin")
        self.assertIn(p, D.OWNER_WRITE)
        self.assertIn(p, D.CONTAINER_OFF)
        self.assertNotIn(p, D._PG_EXACT)
        for m in ("GET", "POST"):
            self.assertTrue(callable(getattr(D.Handler, D.api_handler_name(m, p), None)))
        self.assertEqual(D.describe_action(p, {"action": "setup"}), "Background traffic game: setup")
        self.assertTrue(D.TRAFFIC_BG_OFFERED)                 # the owner's yes (D27)

    def test_steam_vdf_reading(self):
        text = '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"C:\\\\Program Files (x86)\\\\Steam"\n\t\t"label"\t\t""\n\t}\n}\n'
        self.assertEqual(D.vdf_pairs(text), [("path", "C:\\Program Files (x86)\\Steam"), ("label", "")])
        self.assertEqual(D.vdf_pairs('"path" "unclosed\n"x"'), [])
        self.assertEqual(D.vdf_pairs(None), [])

    def test_the_registry_is_only_read(self):
        opened = []

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        fake = types.SimpleNamespace(HKEY_CURRENT_USER="HKCU", HKEY_LOCAL_MACHINE="HKLM", KEY_READ=0x20019, REG_SZ=1,
                                     REG_EXPAND_SZ=2, REG_DWORD=4)
        values = {("HKCU", r"Software\Valve\Steam", "SteamPath"): ("c:/steam", 1),
                  ("HKCU", r"Software\Valve\Steam", "Num"): (5, 4)}

        def open_key(root, key, res, access):
            opened.append((root, key, access))
            fake.cur = (root, key)
            return Key()

        def query(k, name):
            v = values.get(fake.cur + (name,))
            if v is None:
                raise OSError("no value")
            return v
        fake.OpenKey, fake.QueryValueEx = open_key, query
        with mock.patch.dict("sys.modules", {"winreg": fake}):
            self.assertEqual(D._tg_reg("HKCU", r"Software\Valve\Steam", "SteamPath"), "c:/steam")
            self.assertEqual(D._tg_reg("HKCU", r"Software\Valve\Steam", "Num"), "")          # not text
            self.assertEqual(D._tg_reg("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"), "")
            self.assertEqual(D._tg_reg("HKXX", "x", "y"), "")
        self.assertTrue(all(a == fake.KEY_READ for _, _, a in opened), opened)          # read access only

    def test_the_process_proof(self):
        g = os.path.join(os.sep, "games", "BeamNG.drive")
        exe, x64, crash = os.path.join(g, G_EXE[0]), os.path.join(g, G_EXE[1]), os.path.join(g, "Bin64", "CrashSender.exe")
        launcher = os.path.join(os.sep, "appdata", "BeamMP-Launcher", "BeamMP-Launcher.exe")
        rows = [{"pid": 100, "ppid": 1, "exe": launcher, "created": 1, "cmd": ""},
                {"pid": 101, "ppid": 100, "exe": exe, "created": 2, "cmd": ""},                         # ours: its parent
                {"pid": 102, "ppid": 101, "exe": x64, "created": 3, "cmd": ""},                         # ours: the chain
                {"pid": 103, "ppid": 999, "exe": x64, "created": 4, "cmd": '"%s" -userpath %s -lua x' % (x64, USHORT)},
                {"pid": 104, "ppid": 998, "exe": x64, "created": 5, "cmd": "%s -userpath %s" % (x64, os.path.join(os.sep, "other"))},
                {"pid": 105, "ppid": 101, "exe": crash, "created": 6, "cmd": "-userpath %s" % USHORT},  # never ours
                {"pid": 300, "ppid": 1, "exe": launcher, "created": 7, "cmd": ""},                      # the hoster's own
                {"pid": 301, "ppid": 300, "exe": exe, "created": 8, "cmd": exe},
                {"pid": 302, "ppid": 301, "exe": x64, "created": 9, "cmd": x64},
                {"pid": 303, "ppid": 100, "exe": os.path.join(os.sep, "elsewhere", G_EXE[0]), "created": 10, "cmd": ""}]
        self.assertEqual([r["pid"] for r in D.tg_ours(rows, 100, g, USHORT)], [101, 102, 103])
        # our launcher has ended: its pid may be someone else's now, so only the command line counts
        self.assertEqual([r["pid"] for r in D.tg_ours(rows, 100, g, USHORT, launcher_alive=False)], [103])
        self.assertEqual(D.tg_ours(rows, 100, "", USHORT), [])
        self.assertFalse(D.tg_cmd_has_userpath("x -userpath", USHORT))
        self.assertFalse(D.tg_cmd_has_userpath("x -userpath %s2" % USHORT, USHORT))

    def test_the_process_proof_checks_the_start_times(self):
        """Final review: Windows keeps a dead parent's pid in its children and reuses pid numbers. The hoster's own
        older game whose old parent's number is now our launcher's (or our game stub's) is never ours."""
        g = os.path.join(os.sep, "games", "BeamNG.drive")
        exe, x64 = os.path.join(g, G_EXE[0]), os.path.join(g, G_EXE[1])
        launcher = os.path.join(os.sep, "appdata", "BeamMP-Launcher", "BeamMP-Launcher.exe")
        rows = [{"pid": 500, "ppid": 77, "exe": x64, "created": 400, "cmd": x64},                # the hoster's, hours old
                {"pid": 100, "ppid": 1, "exe": launcher, "created": 1000, "cmd": ""},             # ours, got 500's old ppid
                {"pid": 101, "ppid": 100, "exe": exe, "created": 1001, "cmd": ""},
                {"pid": 102, "ppid": 101, "exe": x64, "created": 1002, "cmd": ""},
                {"pid": 777, "ppid": 101, "exe": x64, "created": 900, "cmd": x64}]                # older than our stub
        rows[0]["ppid"] = 100
        self.assertEqual([r["pid"] for r in D.tg_ours(rows, 100, g, USHORT)], [101, 102])
        # no older than our own start either (the launcher's row may be gone already)
        self.assertEqual([r["pid"] for r in D.tg_ours(rows[2:], 100, g, USHORT, since=990)], [101, 102])
        self.assertEqual([r["pid"] for r in D.tg_ours(rows[2:], 100, g, USHORT, since=1001.5)], [102])
        self.assertEqual(D.tg_ours(rows, 100, g, USHORT, since=5000), [])
        # the -userpath proof is unchanged
        rows.append({"pid": 103, "ppid": 3, "exe": x64, "created": 5, "cmd": "%s -userpath %s" % (x64, USHORT)})
        self.assertEqual([r["pid"] for r in D.tg_ours(rows, 100, g, USHORT, since=5000)], [103])
        self.assertEqual(D.tg_ms(0), D.TG_FT_EPOCH * 1000)

    def test_the_process_proof_sees_one_folder_by_two_names(self):
        """Final review: Steam's library path and the running program's path name one folder through a junction (or a
        link): R2 passes, so the process proof must find the game too."""
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            real = os.path.join(d, "E", "BeamNG.drive")
            for e in G_EXE:
                touch(os.path.join(real, e))
            link = os.path.join(d, "D")
            if D.IS_WIN:
                r = subprocess.run(["cmd", "/c", "mklink", "/J", link, os.path.join(d, "E")], capture_output=True)
                if r.returncode:
                    self.skipTest("no junction here")
            else:
                os.symlink(os.path.join(d, "E"), link)
            game = os.path.join(link, "BeamNG.drive")
            self.assertTrue(D._tg_same(game, real))
            rows = [{"pid": 100, "ppid": 1, "exe": os.path.join(d, "L.exe"), "created": 1, "cmd": ""},
                    {"pid": 101, "ppid": 100, "exe": os.path.join(real, G_EXE[0]), "created": 2, "cmd": ""}]
            self.assertEqual([r["pid"] for r in D.tg_ours(rows, 100, game, USHORT)], [101])
            if D.IS_WIN:
                os.rmdir(link)                          # (the junction only, never its target's files)

    def test_the_process_list_reads_any_letter(self):
        """Final review: PowerShell wrote the list in the OEM code page and Python read it in the ANSI one, so a user
        folder like C:\\Users\\Juergen with the u with two dots lost the whole list. Made-up rows, made-up paths."""
        uml, acute = "J\u00fcrgen", "B\u00e1lint"
        la = "C:\\Users\\%s\\AppData\\Roaming\\BeamMP-Launcher\\BeamMP-Launcher.exe" % uml
        game = "D:\\J\u00e1t\u00e9kok\\steamapps\\common\\BeamNG.drive\\BeamNG.drive.exe"
        text = ("4100|4|%s|\"%s\" --user-path C:\\Users\\%s\\x\r\n4101|4100|%s|\"%s\" -userpath C:\\%s\r\n"
                % (la, la, uml, game, game, acute))
        raw = "\ufeff".encode("utf-8") + text.encode("utf-8")
        self.assertEqual(D._tg_ps_text(raw), text)
        self.assertIn("\ufffd", D._tg_ps_text(b"a\x81b|c"))                     # a damaged byte: the rest is kept
        self.assertEqual(D._tg_ps_text(None), "")
        info = {4100: (la, 11), 4101: (game, 12)}
        rows = D.tg_proc_rows(D._tg_ps_text(raw), lambda pid: info.get(pid))
        self.assertEqual([(r["pid"], r["ppid"], r["exe"], r["created"]) for r in rows],
                         [(4100, 4, la, 11), (4101, 4100, game, 12)])
        self.assertIn(acute, rows[1]["cmd"])
        # the program path kept is the one read on the opened process; another program there: a reused pid
        info[4101] = ("C:\\Windows\\notepad.exe", 12)
        self.assertEqual([r["pid"] for r in D.tg_proc_rows(text, lambda pid: info.get(pid))], [4100])
        # the query itself: UTF-8 on both sides, bytes read (no text=True)
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return types.SimpleNamespace(stdout=raw, returncode=0)
        import testguard        # the real query (the guard's _tg_procs answers only made-up rows): subprocess.run is faked
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.subprocess, "run", run), \
                mock.patch.object(D, "_win_proc_info", lambda pid: {4100: (la, 11), 4101: (game, 12)}.get(pid)):
            got = testguard.real("dashboard._tg_procs")()
        self.assertEqual([r["pid"] for r in got], [4100, 4101])
        (cmd, kw), = calls
        self.assertTrue(cmd[-1].startswith(D.TG_PS_UTF8), cmd[-1])
        self.assertFalse(kw.get("text") or kw.get("encoding") or kw.get("universal_newlines"))

    @unittest.skipUnless(D.IS_WIN, "Windows facts")
    def test_the_graphics_card_list_reads_any_letter(self):
        keep = dict(D._TG_SYS)
        self.addCleanup(D._TG_SYS.update, keep)
        D._TG_SYS["t"] = -1e9
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return types.SimpleNamespace(stdout="Gr\u00fcn Made-up GPU\r\n".encode("utf-8"), returncode=0)
        with mock.patch.object(D.subprocess, "run", run):
            got = D._tg_sys()
        self.assertEqual(got["gpus"], ["Gr\u00fcn Made-up GPU"])
        (cmd, kw), = calls
        self.assertTrue(cmd[-1].startswith(D.TG_PS_UTF8))
        self.assertFalse(kw.get("text"))

    def test_the_join_file_is_written_only_inside_the_users_folder(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)                     # Windows: the long name, as the dashboard resolves it
            u = os.path.join(d, "user")
            cur = os.path.join(u, "current")
            os.makedirs(cur)
            out = os.path.join(d, "outside")
            os.makedirs(out)
            self.assertIsNone(D.tg_version_folder(u))                                         # no log yet
            touch(os.path.join(cur, "beamng.log"))
            self.assertEqual(D.tg_version_folder(u), cur)
            for v in (out, os.path.join(u, "current", ".."), os.path.join(u, "current", "..", "..", "outside"),
                      os.path.join(cur, "deeper"), os.path.join(u, "mods"), ""):
                with self.assertRaises(ValueError, msg=v):
                    D.tg_write_join(u, v, 30814)
            self.assertFalse(os.path.exists(os.path.join(out, "lua")))
            with self.assertRaises(ValueError):
                D.tg_write_join(u, cur, 0)
            moves = []
            real = os.replace
            with mock.patch.object(D.os, "replace", side_effect=lambda a, b: (moves.append((a, b)), real(a, b))):
                path = D.tg_write_join(u, cur, 30814)
            self.assertEqual(path, os.path.join(cur, "lua", "ge", "extensions", "easyserverTrafficJoin.lua"))
            self.assertEqual(moves, [(path + ".tmp", path)])
            with open(path, "rb") as f:
                self.assertEqual(f.read(), D.traffic_join_lua(30814))
            self.assertEqual(D.tg_write_join(u, u, 30814), os.path.join(u, "lua", "ge", "extensions", "easyserverTrafficJoin.lua"))
            for root, dirs, _ in os.walk(d):
                self.assertNotIn("mods", [x.lower() for x in dirs], root)


class TgWorld(RpBase):
    """A made-up Windows PC: BeamNG.drive in a Steam library, the BeamMP launcher, a set-up traffic game, roleplay
    with shared AI traffic, the limits raised. Every OS call is a fake; nothing real is ever started or ended."""

    def setUp(self):
        super().setUp()
        inst = D.INSTANCES["main"]
        for path in (inst.BANS_FILE, inst.ALLOW_FILE, os.path.join(inst.STATS_DIR, "discord.txt")):
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)
        self.addCleanup(D.set_server_meta, "main", maintenance=inst.meta.get("maintenance"), discord_gate=inst.meta.get("discord_gate"))
        D.set_server_meta("main", maintenance=None, discord_gate=None)
        keep = {k: D.APP.settings.get(k) for k in ("traffic_bg", "traffic_bg_ok", "traffic_bg_min", "traffic_bg_setup")}
        self.addCleanup(D.APP.settings.update, keep)
        D.APP.settings.update({"traffic_bg": "", "traffic_bg_ok": 0, "traffic_bg_min": False, "traffic_bg_setup": 0})
        self.tmp = tempfile.mkdtemp(prefix="es-tg-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.la, self.ap = os.path.join(self.tmp, "Local"), os.path.join(self.tmp, "Roaming")
        self.steam = os.path.join(self.tmp, "Steam")
        self.game = os.path.join(self.steam, "steamapps", "common", "BeamNG.drive")
        for e in G_EXE:
            touch(os.path.join(self.game, e))
        touch(os.path.join(self.game, "Bin64", "CrashSender.exe"))
        self.acf = os.path.join(self.steam, "steamapps", "appmanifest_284160.acf")
        touch(self.acf, '"AppState"\n{\n\t"appid"\t\t"284160"\n\t"name"\t\t"BeamNG.drive"\n\t"installdir"\t\t"BeamNG.drive"\n}\n')
        self.vdf = os.path.join(self.steam, "steamapps", "libraryfolders.vdf")
        touch(self.vdf, '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % self.steam.replace("\\", "\\\\"))
        self.ini = os.path.join(self.la, "BeamNG", "BeamNG.drive.ini")
        touch(self.ini, "\ufeffversion = 0.40.5.0\ninstallPath = %s%s\n" % (self.game, os.sep))
        self.launcher = os.path.join(self.ap, "BeamMP-Launcher", "BeamMP-Launcher.exe")
        touch(self.launcher)
        self.reg = {("HKCU", r"Software\Valve\Steam", "SteamPath"): self.steam}
        self.sys = {"admin": False, "session": 1, "gpus": ["Microsoft Basic Display Adapter", "Fake GPU 9000"], "mem_gb": 32.0,
                    "ushort": USHORT, "ports": True}
        self.procs, self.ended, self.spawned, self.minimised, self.notes = [], [], [], [], []
        self.platform = "windows"
        self.st = {"state": "running", "pid": 1, "uptime": 100, "restarts": 0}
        self.clock = [2000000000.0]
        self.auto_game = True
        self.table = {}                                         # pid -> (exe, created) of the made-up PC's processes
        p = mock.patch.dict(os.environ, {"LOCALAPPDATA": self.la, "APPDATA": self.ap})
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("_tg_reg", lambda h, k, v: self.reg.get((h, k, v), "")), ("tg_platform", lambda: self.platform),
                            ("_tg_sys", lambda: dict(self.sys)), ("_tg_procs", lambda: [dict(r) for r in self.procs]),
                            ("_tg_end", self.fake_end), ("_tg_spawn", self.fake_spawn),
                            ("_tg_minimise", lambda pids: self.minimised.append(list(pids))),
                            ("TG_LAUNCHER_WAIT", 0.2), ("TG_FAST", 0)):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(D.ServerManager, "status", lambda s: dict(self.st))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(D.APP.notifier, "add", lambda *a, **k: self.notes.append(a[1]))
        p.start()
        self.addCleanup(p.stop)
        self.tg = D.TrafficGame(D.APP)
        self.tg.now = lambda: self.clock[0]
        p = mock.patch.object(D.APP, "tgame", self.tg)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tg._end)
        D.write_rp_cfg(dict(D.read_rp_cfg(), on=True, ai=True, ai_mode="host", bg_name="MyServer Traffic", maxplayers_was=8))
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 8))
        self.u = os.path.join(self.la, *D.TG_U_TAIL)
        self.cur = os.path.join(self.u, "current")
        touch(os.path.join(self.cur, "beamng.log"))
        D.tg_write_join(self.u, self.cur, 30814)
        self.inst = D.INSTANCES["main"]
        # the made-up server already runs the limits written above (on Windows that write asks for a restart)
        keep = self.inst.server.restart_needed
        self.inst.server.restart_needed = False
        self.addCleanup(setattr, self.inst.server, "restart_needed", keep)

    def fake_spawn(self, argv, cwd):
        p = FakeProc()
        self.spawned.append((list(argv), cwd, p))
        if self.auto_game:                      # the game the launcher starts: its child, created right after it
            row = {"pid": p.pid + 100000, "ppid": p.pid, "exe": os.path.join(self.game, G_EXE[0]),
                   "created": self.ms(1), "cmd": ""}
            self.procs.append(row)
            self.table[row["pid"]] = (row["exe"], row["created"])
        return p

    def ms(self, n=0):
        """A process start time n ms after the made-up clock's now, in the rows' unit."""
        return D.tg_ms(self.clock[0]) + n

    def fake_end(self, pid, exe, created):
        """As the real _tg_end: only a process that runs exactly exe since exactly created."""
        self.ended.append((pid, exe, created))
        if self.table.get(pid) == (exe, created):
            del self.table[pid]
            self.procs = [r for r in self.procs if r["pid"] != pid]
            return True
        return False

    def online(self, bg=None, fresh=True):
        d = {"t": D.now() - (0 if fresh else 600), "players": ["Alice"]}
        if bg is not None:
            d["bg"] = bg
        self.write("online.json", json.dumps(d))

    def tick(self, secs=0):
        self.clock[0] += secs
        self.tg.tick(self.inst)

    def checks(self, **kw):
        return {c["id"]: c for c in D.tg_checks(self.inst, **kw)}

    def failing(self):
        return [(c["id"], c["text"]) for c in D.tg_checks(self.inst) if not c["ok"]]


class TgChecks(TgWorld):
    def test_all_pass_on_the_made_up_pc(self):
        self.assertEqual(self.failing(), [])
        c = self.checks()
        self.assertEqual([x["id"] for x in D.tg_checks(self.inst)],
                         ["steam", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "r12"])
        self.assertEqual((c["steam"]["text"], c["r5"]["text"], c["r5"]["warn"], c["r8"]["text"], c["r11"]["hide"], c["r12"]["hide"]),
                         ("BeamNG.drive from Steam: found", "Memory: 32 GB", "", "Account: MyServer Traffic", True, True))
        self.assertEqual(D.tg_steam_game(), (os.path.normpath(self.game), ""))
        self.assertNotIn("r7", self.checks(running=True))       # our own game uses those ports while it runs

    def test_steam(self):
        steam_fail = "BeamNG.drive from Steam was not found on this PC. The AI traffic game needs your own Steam copy of the game."
        # the HKLM value when the user's isn't there
        self.reg = {("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"): self.steam,
                    ("HKCU", r"Software\Valve\Steam", "SteamPath"): os.path.join(self.tmp, "gone")}
        self.assertEqual(D.tg_steam_game()[1], "")
        self.reg = {}
        self.assertEqual(D.tg_steam_game(), (None, "steam"))
        self.assertEqual(self.checks()["steam"]["text"], steam_fail)
        self.assertEqual(self.checks()["r2"]["code"], "r2.other")      # the launcher's game isn't a Steam copy
        self.reg = {("HKCU", r"Software\Valve\Steam", "SteamPath"): self.steam}
        # the manifest only in a second library that libraryfolders.vdf lists
        lib2 = os.path.join(self.tmp, "Lib2")
        game2 = os.path.join(lib2, "steamapps", "common", "BeamNG.drive")
        touch(os.path.join(game2, G_EXE[0]))
        os.remove(self.acf)
        self.assertEqual(D.tg_steam_game(), (None, "manifest"))
        touch(os.path.join(lib2, "steamapps", "appmanifest_284160.acf"), '"AppState"\n{\n\t"installdir"\t\t"BeamNG.drive"\n}\n')
        self.assertEqual(D.tg_steam_game(), (None, "manifest"))              # not listed yet
        touch(self.vdf, '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'
              % (self.steam.replace("\\", "\\\\"), lib2.replace("\\", "\\\\")))
        self.assertEqual(D.tg_steam_game(), (os.path.normpath(game2), ""))
        self.assertEqual(self.checks()["r2"]["code"], "r2.other")      # the launcher still starts the first copy
        touch(self.ini, "installPath = %s\n" % game2)
        self.assertEqual(self.failing(), [])
        # the installdir folder missing, the program missing, a damaged or wrong manifest, a damaged vdf
        shutil.rmtree(game2)
        self.assertEqual(D.tg_steam_game(), (None, "dir"))
        os.makedirs(game2)
        self.assertEqual(D.tg_steam_game(), (None, "exe"))
        for acf in ('"AppState"\n{\n\t"installdir"\t\t"..\\\\..\\\\Windows"\n}\n', '"AppState"\n{\n\t"appid"\t\t"999"\n\t"installdir"\t\t"BeamNG.drive"\n}\n',
                    'garbage \x00 "installdir', ""):
            touch(self.acf, acf)
            touch(os.path.join(game2, G_EXE[0]))
            touch(os.path.join(lib2, "steamapps", "appmanifest_284160.acf"), acf)
            self.assertIsNone(D.tg_steam_game()[0], acf)
        touch(self.acf, '"AppState"\n{\n\t"appid"\t\t"284160"\n\t"installdir"\t\t"BeamNG.drive"\n}\n')
        touch(self.vdf, "\x00\x01 damaged {{{ \"path")
        self.assertEqual(D.tg_steam_game(), (os.path.normpath(self.game), ""))   # Steam's own library still counts
        touch(self.ini, "installPath = %s\n" % self.game)
        self.assertEqual(self.failing(), [])

    def test_each_requirement_fails_alone_with_its_text(self):
        def only(cid, text, undo):
            try:
                self.assertEqual(self.failing(), [(cid, text)])
            finally:
                undo()
            self.assertEqual(self.failing(), [])

        def setsys(**kw):
            old = dict(self.sys)
            self.sys.update(kw)
            return lambda: self.sys.update(old)
        admin_text = "The dashboard runs with administrator rights or as a service, so it won't start a game."
        only("r1", admin_text, setsys(admin=True))
        only("r1", admin_text, setsys(session=0))
        other = os.path.join(self.tmp, "Copy")
        touch(os.path.join(other, G_EXE[0]))
        touch(self.ini, "installPath = %s\n" % other)
        only("r2", "The BeamMP launcher starts BeamNG.drive from another folder than your Steam copy.",
             lambda: touch(self.ini, "installPath = %s\n" % self.game))
        os.remove(self.ini)
        only("r2", "BeamNG.drive not found on this PC.", lambda: touch(self.ini, "installPath = %s\n" % self.game))
        os.remove(self.ini)
        self.reg[("HKCU", r"Software\BeamNG\BeamNG.drive", "rootpath")] = self.game      # the launcher's second place
        self.assertEqual(self.failing(), [])
        touch(self.ini, "installPath = %s\n" % self.game)
        os.remove(self.launcher)
        only("r3", "BeamMP launcher not found in its usual folder (%APPDATA%\\BeamMP-Launcher). Install BeamMP the normal way first.",
             lambda: touch(self.launcher))
        only("r4", "No graphics card found.", setsys(gpus=["Microsoft Basic Display Adapter", "Microsoft Remote Display Adapter"]))
        only("r5", "Less than 16 GB of memory: a second game won't run well.", setsys(mem_gb=7.9))
        undo = setsys(mem_gb=16.0)
        self.assertEqual((self.checks()["r5"]["ok"], self.checks()["r5"]["warn"]), (True, "16 GB is tight for two games."))
        undo()
        only("r6", "Your Windows user folder's path has a space, and the BeamMP launcher can't pass such a path to the game.",
             setsys(ushort="C:\\Users\\Jo Smith\\AppData\\Local\\BeamMP-EasyServer\\traffic-game\\user"))
        only("r7", "Another program uses port 4450 or 4451 on this PC.", setsys(ports=False))
        cfg = D.read_rp_cfg()
        D.write_rp_cfg(dict(cfg, bg_name=""))
        only("r8", "Type the name of the traffic game's BeamMP account.", lambda: D.write_rp_cfg(cfg))
        with open(self.inst.BANS_FILE, "w", encoding="utf-8") as f:
            f.write("myserver traffic\t0\tspam\tAlice\t0\n")
        only("r8", "MyServer Traffic is banned on this server.", lambda: os.remove(self.inst.BANS_FILE))
        D.set_server_meta("main", maintenance={"on": True, "allow": ["Alice"]})
        only("r8", "Maintenance is on and MyServer Traffic isn't on its allow list.",
             lambda: D.set_server_meta("main", maintenance={"on": True, "allow": ["Alice", "MYSERVER TRAFFIC"]}))
        D.set_server_meta("main", maintenance=None)
        D.write_rp_cfg(dict(cfg, cop=["myserver traffic"]))
        only("r8", "That name is already on another list.", lambda: D.write_rp_cfg(cfg))
        os.remove(D.tg_join_path(self.cur))
        only("r9", "Press 'Check the set-up'.", lambda: D.tg_write_join(self.u, self.cur, 30814))
        shutil.rmtree(self.u)
        self.assertEqual(self.failing(), [("r9", "Open the traffic game for set-up first.")])
        D.APP.settings.update({"traffic_bg_setup": 1764800000})       # set up once, but the game didn't use the folder
        self.assertEqual(self.failing(), [("r9", "The game didn't use its own folder. This game version may not support a "
                                                 "second folder, so the background game can't be used.")])
        touch(os.path.join(self.cur, "beamng.log"))
        D.tg_write_join(self.u, self.cur, 30814)
        D.write_rp_cfg(dict(cfg, maxplayers_was=0))
        only("r10", "Raise the car limit and add one player place for the traffic game.", lambda: D.write_rp_cfg(cfg))
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 7))
        only("r10", "Raise the car limit and add one player place for the traffic game.",
             lambda: (D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 8)),
                      setattr(self.inst.server, "restart_needed", False)))       # (as after a restart on Windows)
        with open(self.inst.ALLOW_FILE, "w", encoding="utf-8") as f:
            f.write("mode=on\nAlice\n")
        only("r11", "The server is invite-only: add MyServer Traffic to the list.",
             lambda: touch(self.inst.ALLOW_FILE, "mode=on\nAlice\nMyServer Traffic\n"))
        D.set_server_meta("main", discord_gate={"on": True, "role": ""})
        with mock.patch.object(D, "dlinks", return_value={"MyServer Traffic": {"member": False}}):
            only("r11", "Discord members only is on: MyServer Traffic must be linked to a member.",
                 lambda: D.set_server_meta("main", discord_gate=None))
        for change in ({"ai": False}, {"on": False}, {"ai_mode": "each"}):
            D.write_rp_cfg(dict(cfg, **change))
            only("r12", "Switch on roleplay and AI traffic first.", lambda: D.write_rp_cfg(cfg))

    def test_a_player_limit_at_its_highest_needs_no_extra_place(self):
        """Final review: with MaxPlayers 100 (the highest the Settings form takes) "Raise them" can't add the place, so
        r10 could never pass and the switch stayed off for good. Now the raised car limit is enough there; the traffic
        game takes a normal player place (the plugin holds none without maxplayers_was)."""
        top = ("Car limit raised. The player limit is already at its highest, so the traffic game takes a normal player "
               "place.")
        cfg = D.read_rp_cfg()
        D.write_rp_cfg(dict(cfg, maxplayers_was=0))
        for mp, ok, code in ((100, True, "r10.top"), (120, True, "r10.top"), (99, False, "r10.no")):
            D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxPlayers", mp))
            self.inst.server.restart_needed = False
            c = self.checks()["r10"]
            self.assertEqual((c["ok"], c["code"]), (ok, code), mp)
            if ok:
                self.assertEqual((c["text"], self.failing()), (top, []))
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxPlayers", 100))
        self.inst.server.restart_needed = True                                   # written, not yet in use
        self.assertEqual(self.checks()["r10"]["code"], "r10.restart")
        self.inst.server.restart_needed = False
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 7))
        self.inst.server.restart_needed = False
        c = self.checks()["r10"]                                                 # the car limit still needs the raise
        self.assertEqual((c["ok"], c["code"], c["text"]), (False, "r10.cars", "Raise the car limit for the traffic game. "
                                                           "The player limit is already at its highest."))
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 8))
        self.inst.server.restart_needed = False
        with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", "games.jsx"), encoding="utf-8") as f:
            self.assertIn('"r10.top": () => "%s"' % top, f.read())

    def test_raised_limits_wait_for_a_restart(self):
        """(second review) Raised in the config while the server still runs the old limits (Windows: no restart yet):
        r10 asks for a restart, so the game isn't switched on or started against the old MaxPlayers and MaxCars.
        While our game runs, a pending restart (any settings change) never ends it."""
        srv = self.inst.server
        keep = srv.restart_needed
        try:
            srv.restart_needed = True
            c = self.checks()["r10"]
            self.assertEqual((c["ok"], c["code"], c["text"]),
                             (False, "r10.restart", "Restart the server so it uses the raised car and player limits."))
            self.assertEqual(self.failing(), [("r10", "Restart the server so it uses the raised car and player limits.")])
            self.assertTrue(self.checks(running=True)["r10"]["ok"])
            # not raised at all: the raise is asked for, not a restart
            cfg = D.read_rp_cfg()
            D.write_rp_cfg(dict(cfg, maxplayers_was=0))
            self.assertEqual(self.checks()["r10"]["code"], "r10.no")
            D.write_rp_cfg(cfg)
            srv.restart_needed = False
            self.assertTrue(self.checks()["r10"]["ok"])
        finally:
            srv.restart_needed = keep


class TgRuns(TgWorld):
    def start_run(self):
        self.online()
        self.tick()                                          # the server just seen running: waits 20 s
        self.assertEqual((self.tg.state, self.spawned), ("waiting", []))
        self.tick(21)
        self.assertEqual(self.tg.state, "starting")
        return self.spawned[-1]

    def test_never_anything_while_off_or_not_offered(self):
        self.online()
        for _ in range(3):
            self.tick(30)
        self.assertEqual((self.spawned, self.tg.state), ([], "off"))             # the switch is off
        D.APP.settings.update({"traffic_bg": "main"})
        for plat in ("linux", "mac", "container"):
            self.platform = plat
            for _ in range(3):
                self.tick(30)
            self.assertEqual(self.spawned, [], plat)
            self.assertEqual(D.tg_offered(self.inst)[:2], (False, plat))
        self.platform = "windows"
        D.APP.settings.update({"traffic_bg": "other1"})                         # (a server that doesn't exist: free)
        self.assertEqual(D.tg_offered(self.inst), (True, "", ""))
        with mock.patch.dict(D.INSTANCES, {"other1": types.SimpleNamespace(id="other1", name="Drift night")}):
            self.assertEqual(D.tg_offered(self.inst), (False, "other", "Drift night"))
            for _ in range(3):
                self.tick(30)
            self.assertEqual(self.spawned, [])
        D.APP.settings.update({"traffic_bg": "main"})
        self.sys["admin"] = True                                                 # elevated: never
        for _ in range(3):
            self.tick(30)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.tg.state, "blocked")
        # the spawn itself checks again, whoever calls it
        self.assertIsNone(self.tg._spawn("main", ["x"], self.tmp, False))
        self.sys["admin"] = False
        D.APP.settings.update({"traffic_bg": ""})
        self.assertIsNone(self.tg._spawn("main", ["x"], self.tmp, False))
        self.platform = "linux"
        self.assertIsNone(self.tg._spawn("main", ["x"], self.tmp, True))
        self.assertEqual(self.spawned, [])
        # roleplay or AI traffic off: nothing starts either
        D.APP.settings.update({"traffic_bg": "main"})
        self.platform = "windows"
        D.write_rp_cfg(dict(D.read_rp_cfg(), ai=False))
        self.tick(30)
        self.assertEqual((self.spawned, self.tg.state, self.tg.blocked), ([], "blocked", "Switch on roleplay and AI traffic first."))

    def test_start_arguments_and_folders(self):
        D.APP.settings.update({"traffic_bg": "main"})
        os.remove(D.tg_join_path(self.cur))
        D.APP.write_config_text(D.toml_set(D.APP.read_config_text(), "General", "Port", 30999))
        self.inst.server.restart_needed = False                                 # (as after a restart on Windows)
        self.online()
        self.tick()
        self.tick(5)
        self.assertEqual(self.spawned, [])                                       # the join file is missing: R9
        D.tg_write_join(self.u, self.cur, 1)
        self.tick(30)
        argv, cwd, _ = self.spawned[0]
        self.assertEqual(argv, D.tg_argv([self.launcher], self.u, USHORT))
        self.assertEqual(argv[-2:], ["-lua", "extensions.load('easyserverTrafficJoin')"])
        self.assertEqual(cwd, os.path.join(self.la, "BeamMP-EasyServer", "traffic-game", "launcher"))
        with open(os.path.join(cwd, "Launcher.cfg"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"Port": 4450, "Build": "Default", "CachingDirectory": "./Resources"})
        with open(D.tg_join_path(self.cur), "rb") as f:
            self.assertEqual(f.read(), D.traffic_join_lua(30999))                 # written again before the start
        run = D.read_json(os.path.join(self.la, "BeamMP-EasyServer", "traffic-game", "run.json"), None)
        self.assertEqual(run["launcher"]["pid"], self.spawned[0][2].pid)

    def test_the_spawn_itself(self):
        calls = []
        made_up = {"VT_API_KEY": "made-up-vt-key-0000", "ES_FAKE_MARK": "1", "MODSCAN_CACHE": "x", "MY_API_TOKEN": "t",
                   "EASY_RUN": "1", "STEAM_LIKE_PATH": "kept"}
        with mock.patch.object(D.subprocess, "Popen", side_effect=lambda *a, **k: calls.append((a, k)) or FakeProc()), \
                mock.patch.dict(os.environ, made_up):
            TgRuns.real_spawn(["L.exe", "--port", "4450"], self.tmp)
        (a, k), = calls
        self.assertEqual(a, (["L.exe", "--port", "4450"],))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self.assertEqual((k["shell"], k["cwd"], k["creationflags"], k["stdin"], k["stdout"], k["stderr"]),
                         (False, self.tmp, flags, subprocess.DEVNULL, subprocess.DEVNULL, subprocess.DEVNULL))
        # the dashboard's environment without its own settings and secrets (final review: the VirusTotal key)
        env = k["env"]
        for name in ("VT_API_KEY", "ES_FAKE_MARK", "MODSCAN_CACHE", "MY_API_TOKEN", "EASY_RUN"):
            self.assertNotIn(name, env)
        self.assertNotIn("made-up-vt-key-0000", json.dumps(env))
        self.assertEqual(env.get("STEAM_LIKE_PATH"), "kept")
        self.assertEqual(env.get("LOCALAPPDATA"), self.la)                       # the game's own folders are still there
        if D.IS_WIN:
            self.assertEqual(flags, 0x08000000 | 0x00000200)

    def test_failures_backoff_give_up_and_reset(self):
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, p1 = self.start_run()
        self.tick(239)
        self.assertEqual(self.tg.state, "starting")
        self.tick(2)                                                             # F2: no join in 4 minutes
        self.assertEqual((self.tg.state, self.tg.why, p1.terminated), ("backoff", "nojoin", True))
        self.assertIn("It didn't join within 4 minutes", D.tg_line(self.tg.info(self.inst)[1], "MyServer Traffic"))
        self.assertTrue(D.tg_line(self.tg.info(self.inst)[1]).endswith("Trying again in 1 min (try 2 of 3)."))
        self.tick(20)
        self.assertEqual(len(self.spawned), 1)                                   # waits 30 s
        self.tick(11)
        p2 = self.spawned[-1][2]
        self.assertEqual(len(self.spawned), 2)
        p2.die()
        self.tick(10)                                                            # F1: it closed by itself
        self.assertEqual((self.tg.state, self.tg.why), ("backoff", "closed"))
        self.tick(100)
        self.assertEqual(len(self.spawned), 2)                                   # then 2 minutes
        self.tick(21)
        self.assertEqual(len(self.spawned), 3)
        self.online({"cars": 0, "moved": 0})
        self.tick(10)
        self.assertEqual(self.tg.state, "joined")
        self.assertTrue(D.APP.settings.get("traffic_bg_ok"))
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]), "Traffic game: online, no AI cars yet.")
        self.online()
        self.tick(10)                                                            # first seen gone
        self.tick(30)
        self.assertEqual(self.tg.state, "joined")                                # gone only 30 s
        self.tick(31)                                                            # F3: left the server; the 3rd in a row
        self.assertEqual((self.tg.state, self.tg.why, self.notes), ("gave_up", "left", ["The traffic game gave up"]))
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]), "Traffic game: gave up after 3 failed starts. It left the server.")
        for _ in range(5):
            self.tick(600)
        self.assertEqual(len(self.spawned), 3)
        # an automatic restart (or a map change) doesn't clear it: the server stops and runs again
        self.st["state"] = "stopped"
        self.tick(10)
        self.st["state"] = "running"
        self.tick(60)
        self.assertEqual((len(self.spawned), self.tg.state), (3, "gave_up"))
        self.tg.server_started_by_hand("main")                                   # the Start button
        self.tick(30)
        self.assertEqual(len(self.spawned), 4)
        # a run that stays joined for 30 minutes resets the count; F4 when its AI cars stop moving
        self.tg.fails = [self.clock[0] - 10, self.clock[0] - 5]
        self.online({"cars": 3, "moved": int(self.clock[0])})
        self.tick(10)
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]), "Traffic game: driving 3 AI cars.")
        for _ in range(18):                                                      # 30 minutes of moving AI cars
            self.clock[0] += 100
            self.online({"cars": 3, "moved": int(self.clock[0])})
            self.tick()
        self.assertEqual((self.tg.fails, self.tg.state), ([], "joined"))
        self.online({"cars": 3, "moved": int(self.clock[0])})
        self.tick(100)
        self.assertEqual(self.tg.state, "joined")
        self.tick(30)                                                            # 130 s without a moving AI car
        self.assertEqual((self.tg.state, self.tg.why), ("backoff", "still"))

    def test_a_stale_online_file_judges_nothing_and_minimise(self):
        D.APP.settings.update({"traffic_bg": "main", "traffic_bg_min": True})
        self.start_run()
        self.online(fresh=False)
        self.tick(600)
        self.assertEqual(self.tg.state, "starting")                              # nothing to judge by
        lp = self.spawned[-1][2].pid
        self.procs = [{"pid": 501, "ppid": lp, "exe": os.path.join(self.game, G_EXE[0]), "created": self.ms(11), "cmd": ""}]
        self.online({"cars": 1, "moved": 0})
        self.tick(16)
        self.assertEqual((self.tg.state, self.minimised), ("joined", [[lp + 100000, 501]]))
        self.tick(16)
        self.assertEqual(self.minimised, [[lp + 100000, 501]])                   # once per start

    def test_stop_ends_only_our_own_processes(self):
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, proc = self.start_run()
        lp = proc.pid
        own_launcher = os.path.join(self.tmp, "hoster", "BeamMP-Launcher.exe")
        self.procs = [{"pid": lp, "ppid": 1, "exe": self.launcher, "created": self.ms(50), "cmd": ""},
                      {"pid": 601, "ppid": lp, "exe": os.path.join(self.game, G_EXE[0]), "created": self.ms(51), "cmd": ""},
                      {"pid": 602, "ppid": 601, "exe": os.path.join(self.game, G_EXE[1]), "created": self.ms(52), "cmd": ""},
                      {"pid": 603, "ppid": 601, "exe": os.path.join(self.game, "Bin64", "CrashSender.exe"), "created": self.ms(53), "cmd": ""},
                      {"pid": 700, "ppid": 1, "exe": own_launcher, "created": self.ms(60), "cmd": ""},   # the hoster's own
                      {"pid": 701, "ppid": 700, "exe": os.path.join(self.game, G_EXE[0]), "created": self.ms(61), "cmd": ""},
                      {"pid": 702, "ppid": 701, "exe": os.path.join(self.game, G_EXE[1]), "created": self.ms(62), "cmd": ""}]
        self.table = {r["pid"]: (r["exe"], r["created"]) for r in self.procs}
        self.tg.scan(force=True)
        self.assertEqual([g["pid"] for g in self.tg.run["games"]], [601, 602])
        self.assertEqual(self.tg.run["launcher"]["created"], self.ms(50))
        # 602's pid is someone else's by now (another start time): never ended
        self.table[602] = (os.path.join(self.game, G_EXE[1]), self.ms(99))
        self.procs = [r for r in self.procs if r["pid"] != 602]
        self.tg.stop("owner")
        self.assertEqual(sorted(p for p, _, _ in self.ended), [601, 602])
        self.assertIn(602, self.table)                                           # (the fake's check refused it)
        self.assertTrue(proc.terminated)                                         # the launcher: through our own handle
        for pid in (603, 700, 701, 702):
            self.assertIn(pid, self.table)
        self.assertFalse(os.path.exists(os.path.join(self.la, "BeamMP-EasyServer", "traffic-game", "run.json")))

    def test_boot_ends_what_the_last_dashboard_left(self):
        b = os.path.join(self.la, "BeamMP-EasyServer", "traffic-game")
        os.makedirs(b, exist_ok=True)
        x64, cmd = os.path.join(self.game, G_EXE[1]), os.path.join(os.sep, "Windows", "System32", "cmd.exe")
        D.write_json(os.path.join(b, "run.json"), {"sid": "main", "launcher": {"pid": 800, "exe": self.launcher, "created": 1},
                                                   "games": [{"pid": 801, "exe": x64, "created": 2}, {"pid": 802, "exe": cmd, "created": 3},
                                                             "junk", {"pid": "803", "exe": x64}]})
        self.table = {800: (self.launcher, 1), 801: (x64, 2), 802: (cmd, 3)}
        self.tg.boot()
        self.assertEqual([p for p, _, _ in self.ended], [801, "803", 800])      # (the real _tg_end refuses "803" itself)
        self.assertEqual(self.table, {802: (cmd, 3)})                            # not a program of ours: never
        self.assertFalse(os.path.exists(os.path.join(b, "run.json")))
        self.platform = "linux"
        D.write_json(os.path.join(b, "run.json"), {"launcher": {"pid": 900, "exe": self.launcher, "created": 1}})
        self.tg.boot()
        self.assertEqual(len(self.ended), 3)

    def test_a_server_stop_stops_the_game(self):
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, proc = self.start_run()
        with mock.patch.object(D, "IS_WIN", False):
            D.ServerManager.real_action(self.inst.server, "stop")              # (the fake root helper stops the server)
        self.assertEqual((self.tg.run, proc.terminated), (None, True))
        self.st["state"] = "stopped"
        self.tick(10)
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]), "Traffic game: stopped with the server.")
        self.st["state"] = "running"
        self.tick(10)
        self.tick(25)
        _, _, proc2 = self.spawned[-1]
        self.assertEqual(len(self.spawned), 2)
        # Windows: right after the server program is ended (nothing real: no server found, nothing started)
        with mock.patch.object(D, "win_server_pids", return_value={}), mock.patch.object(D, "win_launcher_pid", return_value=0), \
                mock.patch.object(D.ServerManager, "_win_start", lambda s: None), mock.patch.object(D, "IS_WIN", True):
            D.ServerManager.real_action(self.inst.server, "restart")
        self.assertEqual((self.tg.run, proc2.terminated), (None, True))
        # the dashboard's own process list says the server stopped (a crash): the game stops with it
        self.tick(10)
        self.tick(25)
        _, _, proc3 = self.spawned[-1]
        self.st["state"] = "stopped"
        self.tick(10)
        self.assertTrue(proc3.terminated)

    def test_a_crash_loop_doesnt_loop_the_game(self):
        """Review fix: runs a server stop ends before they joined count toward the start limit (a server that crashes
        and restarts by itself again and again gives up after 3 starts), and a quick restart waits the 20 s again."""
        D.APP.settings.update({"traffic_bg": "main"})
        self.start_run()
        for n in (1, 2, 3):
            self.st["state"] = "stopped"                                         # it crashed: the monitor sees it
            self.tick(10)
            self.assertEqual(self.tg.why, "server")
            self.st["state"] = "running"                                         # auto_restart: not a start by hand
            self.tick(10)
            self.tick(25)
            self.assertEqual(len(self.spawned), min(n + 1, 3), n)
        self.assertEqual((self.tg.state, self.notes), ("gave_up", ["The traffic game gave up"]))
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]),
                         "Traffic game: gave up after 3 failed starts. The server stopped before it joined.")
        # a run that joined and is then stopped with the server doesn't count
        self.tg.server_started_by_hand("main")
        self.tick(30)
        self.assertEqual(len(self.spawned), 4)
        self.online({"cars": 0, "moved": 0})
        self.tick(10)
        self.assertEqual(self.tg.state, "joined")
        with mock.patch.object(D, "IS_WIN", False):
            D.ServerManager.real_action(self.inst.server, "restart")             # a map change: stopped right away
        self.assertEqual((self.tg.run, self.tg.fails), (None, []))
        self.tick(10)                                                            # the server runs again at once
        self.assertEqual(len(self.spawned), 4)                                   # waits 20 s from now, not from before
        self.tick(21)
        self.assertEqual(len(self.spawned), 5)

    def test_no_still_failure_without_ai_cars(self):
        """Review fix: F4 ("stopped moving") judges only while it has AI cars; with none, an old clock isn't a hang."""
        D.APP.settings.update({"traffic_bg": "main"})
        self.start_run()
        self.online({"cars": 2, "moved": int(self.clock[0])})
        self.tick(10)
        self.online({"cars": 0, "moved": int(self.clock[0])})
        for _ in range(30):
            self.tick(10)
        self.assertEqual((self.tg.state, len(self.spawned)), ("joined", 1))
        self.online({"cars": 2, "moved": int(self.clock[0]) - 1000})             # cars again: 120 s from now
        self.tick(10)
        self.tick(100)
        self.assertEqual(self.tg.state, "joined")
        self.tick(21)
        self.assertEqual((self.tg.state, self.tg.why), ("backoff", "still"))

    def test_setup_run(self):
        self.assertEqual(self.tg.start(self.inst, setup=True), "")
        argv, _, proc = self.spawned[0]
        self.assertEqual(argv, D.tg_argv([self.launcher], self.u, USHORT, join=False))
        self.assertNotIn("-lua", argv)
        self.assertEqual(self.tg.state, "setup")
        self.assertTrue(D.APP.settings.get("traffic_bg_setup"))
        self.tick(D.TG_SETUP_MAX - 5)
        self.assertFalse(proc.terminated)
        self.tick(10)                                                            # ended after 30 minutes
        self.assertTrue(proc.terminated)
        self.assertIsNone(self.tg.run)

    def test_a_real_fake_launcher(self):
        """The real _tg_spawn with a small Python script as the launcher: the arguments arrive as one list (no
        shell), and the run follows the script's life."""
        script = os.path.join(self.tmp, "fake_launcher.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(FAKE_LAUNCHER)
        out = os.path.join(self.tmp, "args.json")
        D.APP.settings.update({"traffic_bg": "main"})
        self.auto_game = False
        with mock.patch.object(D, "_tg_spawn", TgRuns.real_spawn), \
                mock.patch.object(D, "tg_find_launcher", return_value=[sys.executable, script]), \
                mock.patch.dict(os.environ, {"VT_API_KEY": "made-up-vt-key-0000"}):
            self.online()
            self.tick()
            self.tick(21)
            proc = self.tg.proc
            self.assertIsNotNone(proc)
            for _ in range(100):
                if os.path.exists(out) and os.path.getsize(out):
                    break
                time.sleep(0.1)
            got = D.read_json(out, {})
            self.assertEqual(got["argv"], D.tg_argv([], self.u, USHORT))
            self.assertTrue(D._tg_same(got["cwd"], os.path.join(self.la, "BeamMP-EasyServer", "traffic-game", "launcher")))
            self.assertNotIn("VT_API_KEY", got["env"])
            self.assertNotIn("ES_HTTP_TESTS", got["env"])
            self.online({"cars": 2, "moved": int(self.clock[0])})
            self.tick(10)
            self.assertEqual(self.tg.state, "joined")
            self.tg.stop("owner")
            self.assertIsNotNone(proc.poll())                                    # ended through our own handle
            touch(os.path.join(self.tmp, "exit.flag"))
            self.tg.held = False
            self.tick(10)
            proc = self.tg.proc
            proc.wait(30)
            self.tick(10)                                                        # F1
            self.assertEqual((self.tg.state, self.tg.why), ("backoff", "closed"))

    def test_a_game_never_found_gives_up_at_once(self):
        """Final review: the launcher runs but no game process of ours is ever found (EasyServer couldn't close it):
        no second game next to it, at once, with its own reason. A launcher that closed by itself still waits."""
        D.APP.settings.update({"traffic_bg": "main"})
        self.auto_game = False
        _, _, p1 = self.start_run()
        self.tick(241)                                                           # F2 with nothing found
        self.assertEqual((self.tg.state, self.tg.why, p1.terminated), ("gave_up", "nogame", True))
        self.assertEqual(self.notes, ["The traffic game gave up"])
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]),
                         "Traffic game: stopped starting it. EasyServer couldn't find the game's processes, so it couldn't "
                         "close the game. Close its BeamNG.drive window if it is still open.")
        for _ in range(10):
            self.tick(60)
        self.assertEqual(len(self.spawned), 1)
        self.tg.server_started_by_hand("main")
        self.tick(10)
        _, _, p2 = self.spawned[-1]
        self.assertEqual(len(self.spawned), 2)
        p2.die()
        self.tick(10)                                                            # F1: nothing runs any more
        self.assertEqual((self.tg.state, self.tg.why), ("backoff", "closed"))

    def test_the_launcher_time_is_read_only_while_it_runs(self):
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, proc = self.start_run()
        proc.die()
        self.procs = [{"pid": proc.pid, "ppid": 1, "exe": self.launcher, "created": self.ms(5), "cmd": ""}]
        self.tg.scan(force=True)
        self.assertIsNone(self.tg.run["launcher"]["created"])                   # its pid may be someone else's now

    def test_an_old_game_on_a_reused_parent_pid_is_never_ours(self):
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, proc = self.start_run()
        lp = proc.pid
        x64 = os.path.join(self.game, G_EXE[1])
        self.procs += [{"pid": 900, "ppid": lp, "exe": x64, "created": self.ms(-3 * 3600 * 1000), "cmd": x64},
                       {"pid": 901, "ppid": lp + 100000, "exe": x64, "created": self.ms(-60000), "cmd": x64}]
        self.table.update({900: (x64, self.ms(-3 * 3600 * 1000)), 901: (x64, self.ms(-60000))})
        self.tg.scan(force=True)
        self.assertEqual([g["pid"] for g in self.tg.run["games"]], [lp + 100000])
        self.tg.stop("owner")
        self.assertEqual([p for p, _, _ in self.ended], [lp + 100000])
        self.assertIn(900, self.table)
        self.assertIn(901, self.table)

    def test_switching_a_check_cannot_restart_the_game_without_limit(self):
        """Final review: a role below owner switching AI traffic off and on again (or a check that flaps) started a
        whole game each time. Now a gap of 2 minutes after a run a check ended, and a run that never joined counts."""
        D.APP.settings.update({"traffic_bg": "main"})
        self.start_run()
        cfg = D.read_rp_cfg()
        for i in range(60):                                                      # 10 minutes of switching
            D.write_rp_cfg(dict(cfg, ai=bool(i % 2)))
            self.tick(10)
        D.write_rp_cfg(dict(cfg, ai=True))
        self.assertEqual(len(self.spawned), 3)
        self.assertEqual((self.tg.state, self.tg.why), ("gave_up", "blocked"))
        self.assertEqual(D.tg_line(self.tg.info(self.inst)[1]),
                         "Traffic game: gave up after 3 failed starts. A check stopped passing before it joined.")
        # a run that joined: not counted, but the next start still waits the gap
        self.tg.server_started_by_hand("main")
        self.tick(10)
        self.assertEqual(len(self.spawned), 4)
        self.online({"cars": 0, "moved": 0})
        self.tick(10)
        self.assertEqual(self.tg.state, "joined")
        D.write_rp_cfg(dict(cfg, ai=False))
        self.tick(10)
        self.assertEqual((self.tg.run, self.tg.fails), (None, []))
        D.write_rp_cfg(dict(cfg, ai=True))
        self.tick(10)
        self.tick(100)
        self.assertEqual((len(self.spawned), self.tg.state), (4, "waiting"))
        self.tick(15)
        self.assertEqual(len(self.spawned), 5)

    def test_nothing_starts_after_the_dashboard_stop(self):
        """Final review: restart_dashboard stops the game, then a tick that waited on the lock must not start one."""
        D.APP.settings.update({"traffic_bg": "main"})
        _, _, proc = self.start_run()
        self.tg.stop("dashboard")
        self.assertTrue(proc.terminated)
        for _ in range(5):
            self.tick(30)
        self.assertEqual(len(self.spawned), 1)
        self.assertIsNone(self.tg._spawn("main", ["x"], self.tmp, False))

    def test_deleting_the_server_switches_the_game_off(self):
        """Final review: the switch named a deleted server, so a new server that got its id later would start the game
        without the owner's switch."""
        import test_servers as TS

        class Fake:
            def __init__(self, body):
                self.b, self.out = body, None

            def body_json(self):
                return self.b

            def send(self, code, body):
                self.out = (code, body)

            def fail(self, code, msg):
                self.out = (code, {"error": msg})
        with D.LOCK:
            before = set(D.INSTANCES)

        def tidy():
            with D.LOCK:
                made = [i for i in D.INSTANCES if i not in before]
                for i in made:
                    D.INSTANCES.pop(i, None)
            for i in made:
                shutil.rmtree(os.path.join(D.SERVERS_DIR, i), ignore_errors=True)
            D.save_servers()
            D.use_server("main")
        self.addCleanup(tidy)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "control", side_effect=AssertionError("no helper")):
            iid, _ = D.create_instance("Goner", 31556, TS.CreateInstance.TEXT, start=False, autostart=False)
            D.APP.settings.update({"traffic_bg": iid})
            h = Fake({"id": iid, "confirm": "goner"})
            with mock.patch.object(D.INSTANCES[iid].server, "action", lambda *a, **k: {"ok": True}):
                D.Handler.post_servers_delete(h, {})
        self.assertEqual(h.out[0], 200, h.out)
        self.assertEqual(D.APP.settings.get("traffic_bg"), "")
        # another server's switch is left alone
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "control", side_effect=AssertionError("no helper")):
            iid, _ = D.create_instance("Goner", 31557, TS.CreateInstance.TEXT, start=False, autostart=False)
            D.APP.settings.update({"traffic_bg": "main"})
            h = Fake({"id": iid, "confirm": "goner"})
            with mock.patch.object(D.INSTANCES[iid].server, "action", lambda *a, **k: {"ok": True}):
                D.Handler.post_servers_delete(h, {})
        self.assertEqual((h.out[0], D.APP.settings.get("traffic_bg")), (200, "main"))

    def test_a_server_stop_leaves_the_set_up_game_open(self):
        """Final review: a scheduled restart, a map change or an admin's Restart closed the hoster's set-up game in the
        middle of the log-in. It doesn't join the server, and it ends by itself."""
        self.assertEqual(self.tg.start(self.inst, setup=True), "")
        proc = self.spawned[0][2]
        D.tg_server_stopping("main")
        self.assertFalse(proc.terminated)
        self.assertTrue(self.tg.run and self.tg.run["setup"])
        self.assertEqual(self.tg.state, "setup")
        self.st["state"] = "stopped"
        self.tick(10)
        self.assertFalse(proc.terminated)
        proc.die()                                                               # the hoster quits it
        self.tick(10)
        self.assertIsNone(self.tg.run)
        # a game that joins goes with the server as before
        self.st["state"] = "running"
        D.APP.settings.update({"traffic_bg": "main"})
        self.online()
        self.tick(10)
        self.tick(21)
        self.assertEqual((self.tg.state, len(self.spawned)), ("starting", 2))
        proc = self.spawned[-1][2]
        D.tg_server_stopping("main")
        self.assertTrue(proc.terminated)
        self.assertIsNone(self.tg.run)

    def test_a_switch_naming_a_gone_server_is_off_at_the_start(self):
        """Final review: a traffic_bg that names a server that no longer exists is off when the dashboard starts, and
        its state is forgotten, so a new server that gets this id neither shows it on nor starts the game."""
        D.APP.settings.update({"traffic_bg": "s97"})
        self.tg.sid, self.tg.state, self.tg.gave_up, self.tg.fails, self.tg.held = "s97", "gave_up", True, [1, 2, 3], True
        self.assertTrue(D.tg_forget_gone())
        self.assertEqual(D.APP.settings.get("traffic_bg"), "")
        self.assertEqual((self.tg.sid, self.tg.state, self.tg.gave_up, self.tg.fails, self.tg.held), ("", "off", False, [], False))
        new = types.SimpleNamespace(id="s97", name="Drift")
        self.assertEqual(self.tg.info(new), (False, {"state": "off", "started": 0, "cars": 0, "why": "", "wait_min": 0,
                                                     "try": 0, "blocked": ""}))
        self.assertFalse(D.tg_forget_gone())                                     # nothing named: nothing to do
        D.APP.settings.update({"traffic_bg": "main"})                           # a server that exists: left alone
        self.tg.gave_up = True
        self.assertFalse(D.tg_forget_gone())
        self.assertEqual((D.APP.settings.get("traffic_bg"), self.tg.gave_up), ("main", True))

    def test_deleting_a_server_ends_its_set_up_game_and_forgets_its_state(self):
        """Final review (second round): the delete also ends a set-up game of that server (a server stop no longer
        does) and forgets the traffic game's state for it."""
        self.assertEqual(self.tg.start(self.inst, setup=True), "")
        proc = self.spawned[0][2]
        self.tg.run["sid"] = self.tg.sid = "s96"                                 # (as if started on that server)
        D.APP.settings.update({"traffic_bg": "s96"})
        self.tg.gave_up, self.tg.wait_until = True, self.clock[0] + 600
        self.tg.forget_server("s96")
        self.assertTrue(proc.terminated)
        self.assertIsNone(self.tg.run)
        self.assertEqual((D.APP.settings.get("traffic_bg"), self.tg.sid, self.tg.state, self.tg.gave_up, self.tg.wait_until),
                         ("", "", "off", False, 0))

    real_spawn = staticmethod(D._tg_spawn)


@unittest.skipUnless(D.IS_WIN, "Windows processes")
class TgWindowsEnd(unittest.TestCase):
    def test_end_checks_the_program_and_its_start_time(self):
        """The real _tg_end on a harmless child of this test: a wrong start time or program is never ended."""
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(lambda: p.poll() is None and p.kill())
        info = D._win_proc_info(p.pid)
        self.assertIsNotNone(info)
        exe, created = info
        self.assertFalse(D._tg_end(p.pid, exe, created + 1))
        self.assertFalse(D._tg_end(p.pid, os.path.join(os.path.dirname(exe), "other.exe"), created))
        self.assertFalse(D._tg_end(p.pid, exe, None))
        self.assertIsNone(p.poll())
        self.assertTrue(D._tg_end(p.pid, exe, created))
        self.assertIsNotNone(p.wait(10))


@unittest.skipUnless(not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1", "live tests run on Linux")
class TgHttp(TgWorld):
    setUpClass = classmethod(RpHttp.setUpClass.__func__)
    user, role, logged = RpHttp.user, RpHttp.role, RpHttp.logged

    def test_roles_and_csrf(self):
        admin = self.user("tgadm", "admin")
        st, d, _ = admin.call("/api/roleplay/bg")
        self.assertEqual(st, 200, d)
        raw = json.dumps(d)
        for secret in (self.tmp, self.la, self.ap, self.game, USHORT, os.path.basename(self.tmp)):
            self.assertNotIn(json.dumps(secret)[1:-1], raw)
        self.assertNotIn('"pid', raw)
        self.assertEqual((d["offered"], d["on"], d["state"]), (True, False, "off"))
        self.assertEqual(self.user("tgview", "viewer").call("/api/roleplay/bg")[0], 403)
        for who in (admin, self.user("tgmod", "moderator"), self.user("tgcfg", self.role(["config"]))):
            for act in ("on", "setup", "off"):
                self.assertEqual(who.call("/api/roleplay/bg", {"action": act})[0], 403, act)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = self.owner.jar, self.owner.op
        self.assertEqual(nocsrf.call("/api/roleplay/bg", {"action": "on"})[0], 403)
        self.assertEqual((D.APP.settings.get("traffic_bg"), self.spawned), ("", []))
        # every account learns from GET /api/roleplay whether it is offered, never a path
        d = self.user("tgview2", "viewer").call("/api/roleplay")[1]
        self.assertEqual(d["bg"], {"shown": True, "offered": True, "why": "", "other": "", "on": False})
        self.assertNotIn("traffic_bg", json.dumps(self.owner.call("/api/settings")[1]))

    def test_the_owners_actions(self):
        call = lambda body: self.owner.call("/api/roleplay/bg", body)
        st, r, _ = call({"action": "fly"})
        self.assertEqual((st, r.get("error")), (400, "Unknown action"))
        self.sys["ports"] = False
        st, r, _ = call({"action": "on"})
        self.assertEqual((st, r.get("error")), (400, "Not all checks pass yet."))
        st, r, _ = call({"action": "setup"})
        self.assertEqual((st, r.get("error")), (400, "Not all checks pass yet."))
        self.sys["ports"] = True
        st, r, _ = call({"action": "setup"})
        self.assertEqual((st, r.get("note")), (200, "Started the traffic game for set-up. Do the steps in its window, then quit it."))
        self.assertNotIn("-lua", self.spawned[0][0])
        self.logged("owner", "Background traffic game: setup")
        st, r, _ = call({"action": "setup"})
        self.assertEqual((st, r.get("error")), (409, "The traffic game is running - stop it first."))
        st, r, _ = call({"action": "check"})
        self.assertEqual((st, r.get("error")), (409, "Close the traffic game first."))
        self.spawned[0][2].die()
        self.tick(10)
        os.remove(D.tg_join_path(self.cur))
        st, r, _ = call({"action": "check"})
        self.assertEqual((st, r.get("note")), (200, "The set-up looks right."))
        self.assertTrue(os.path.isfile(D.tg_join_path(self.cur)))
        st, r, _ = call({"action": "on"})
        self.assertEqual((st, r.get("note")), (200, "Saved - the traffic game starts with the server."))
        self.assertEqual(D.APP.settings.get("traffic_bg"), "main")
        self.assertTrue(self.owner.call("/api/roleplay/bg")[1]["on"])
        self.online()
        self.tick()
        self.tick(21)
        self.assertEqual(len(self.spawned), 2)
        st, r, _ = call({"action": "stop"})
        self.assertEqual((st, r.get("note")), (200, "Stopped the traffic game."))
        self.assertTrue(self.spawned[1][2].terminated)
        self.tick(60)
        self.assertEqual((len(self.spawned), self.tg.state), (2, "held"))      # until the server starts again
        self.tg.gave_up = True
        st, r, _ = call({"action": "retry"})
        self.assertEqual((st, self.tg.gave_up), (200, False))
        st, r, _ = call({"action": "minimise", "minimise": "yes"})
        self.assertEqual(st, 400)
        self.assertEqual(call({"action": "minimise", "minimise": True})[0], 200)
        self.assertTrue(D.APP.settings.get("traffic_bg_min"))
        st, r, _ = call({"action": "off"})
        self.assertEqual((st, r.get("note"), D.APP.settings.get("traffic_bg")), (200, "The background traffic game is off.", ""))
        # not offered: refused with the platform's reason
        self.platform = "linux"
        st, r, _ = call({"action": "on"})
        self.assertEqual((st, r.get("error")), (400, "The background traffic game needs Windows with BeamNG.drive."))
        d = self.owner.call("/api/roleplay/bg")[1]
        self.assertEqual((d["offered"], d["why"], d["checks"]), (False, "linux", []))
        self.assertTrue(d["why_text"].startswith("The background traffic game needs Windows."))
        self.platform = "windows"
        with mock.patch.dict(D.INSTANCES, {"other1": types.SimpleNamespace(id="other1", name="Drift night")}):
            D.APP.settings.update({"traffic_bg": "other1"})
            st, r, _ = call({"action": "on"})
            self.assertEqual((st, r.get("error")), (400, "Another server on this PC already uses the background traffic game."))
            self.assertEqual(self.owner.call("/api/roleplay/bg")[1]["why_text"],
                             "Server Drift night already uses the background traffic game. Only one server on a PC can.")
        self.assertEqual(len(self.spawned), 2)

    def test_the_limits_route_raises_the_player_limit_too(self):
        D.APP.write_config_text(D.toml_set(D.toml_set(D.APP.read_config_text(), "General", "MaxCars", 1), "General", "MaxPlayers", 10))
        D.write_rp_cfg(dict(D.read_rp_cfg(), maxplayers_was=0, maxcars_was=0))
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "raise"})
        self.assertEqual((st, r.get("note")), (200, RpHttp.restart_note("Raised the car limit and the player limit")), r)
        self.assertEqual((D.rp_maxcars(), D.rp_maxplayers(), D.read_rp_cfg()["maxcars_was"], D.read_rp_cfg()["maxplayers_was"]),
                         (8, 11, 1, 10))
        if D.IS_WIN and self.st["state"] == "running":
            # (second review) the running server uses the raised limits only after a restart: until then r10 says so
            self.assertEqual(self.checks()["r10"]["code"], "r10.restart")
            self.inst.server.restart_needed = False
        self.assertTrue(self.checks()["r10"]["ok"])
        st, r, _ = self.owner.call("/api/roleplay/maxcars", {"action": "raise"})
        self.assertEqual((st, r.get("error")), (400, "The car limit is already high enough."))
        st, r, _ = self.owner.call("/api/roleplay/maxcars/back", {})
        self.assertEqual((st, r.get("note")), (200, RpHttp.restart_note("Put the car and player limits back")))
        self.assertEqual((D.rp_maxcars(), D.rp_maxplayers(), D.read_rp_cfg()["maxcars_was"], D.read_rp_cfg()["maxplayers_was"]),
                         (1, 10, 0, 0))
        # without a traffic game name only the car limit goes up (as before)
        D.write_rp_cfg(dict(D.read_rp_cfg(), bg_name=""))
        self.assertEqual(self.owner.call("/api/roleplay/maxcars", {"action": "raise"})[0], 200)
        self.assertEqual((D.rp_maxcars(), D.rp_maxplayers()), (8, 10))

    def test_a_manual_start_clears_gave_up(self):
        D.APP.settings.update({"traffic_bg": "main"})
        self.tg.gave_up = True
        self.addCleanup(D.set_server_meta, "main", reviewed=self.inst.meta.get("reviewed"))
        D.set_server_meta("main", reviewed=True)
        st, r, _ = self.owner.call("/api/server/action", {"action": "start"})
        self.assertEqual(st, 200, r)
        self.assertFalse(self.tg.gave_up)


    def test_another_servers_name_only_for_accounts_that_see_it(self):
        """Final review: a team account limited to this server never learns the name of the server that uses the
        traffic game."""
        with mock.patch.dict(D.INSTANCES, {"other1": types.SimpleNamespace(id="other1", name="Friends only test")}):
            D.APP.settings.update({"traffic_bg": "other1"})
            made = {}
            for name, servers in (("tglim", {"main": "admin"}), ("tgboth", {"main": "admin", "other1": "viewer"})):
                self.owner.call("/api/users", {"action": "delete", "name": name})
                st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": "admin",
                                                          "password": name + "-password-1", "servers": servers})
                self.assertEqual(st, 200, d)
                self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
                c = harness.Client(self.base)
                self.assertEqual(c.login(name + "-password-1", name), 200)
                made[name] = c
            st, d, _ = made["tglim"].call("/api/roleplay")
            self.assertEqual((st, d["bg"]["why"], d["bg"]["other"]), (200, "other", ""))
            st, d, _ = made["tglim"].call("/api/roleplay/bg")       # (a limited account can't read this one at all)
            self.assertEqual(st, 403, d)
            self.assertNotIn("Friends only test", json.dumps(d))
            h = types.SimpleNamespace(sess={"user": "tglim"})                      # the sentence without the name
            self.assertEqual(D.Handler._tg_other_name(h, "Friends only test"), "")
            self.assertEqual(D.Handler._tg_other_name(types.SimpleNamespace(sess={"user": "tgboth"}), "Friends only test"),
                             "Friends only test")
            self.assertEqual(D.TG_OTHER_HIDDEN, "Another server on this PC already uses the background traffic game. "
                                                "Only one server on a PC can.")
            self.assertEqual(made["tgboth"].call("/api/roleplay")[1]["bg"]["other"], "Friends only test")
            self.assertEqual(self.owner.call("/api/roleplay")[1]["bg"]["other"], "Friends only test")
            D.APP.settings.update({"traffic_bg": ""})


class RpReviewFixes(RpBase):
    def test_duty_switches_never_push_a_fine_off_the_list(self):
        """Final review: an officer switching /duty for two hours made 300 newer lines, and the fines of the day lost
        their "Give back" button."""
        t = D.now()
        evs = [{"t": t - 7000, "ev": "rpfine", "id": "6750f1a2c3d%d" % i, "name": "Bobbington", "n": 30, "why": "speeding",
                "by": "Carol"} for i in range(3)]
        evs += [{"t": t - 6000 + i * 10, "ev": "rpduty", "name": "Carol"} for i in range(400)]
        self.events(*evs)
        got = D.rp_recent()
        self.assertEqual(sorted(x["id"] for x in got if x["ev"] == "rpfine"), ["6750f1a2c3d0", "6750f1a2c3d1", "6750f1a2c3d2"])
        self.assertEqual(sum(1 for x in got if x["ev"] == "rpduty"), 300)
        self.assertEqual([x["t"] for x in got], sorted((x["t"] for x in got), reverse=True))

    def test_the_card_offers_put_back_for_the_player_limit_and_promises_no_restart(self):
        with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", "games.jsx"), encoding="utf-8") as f:
            ui = f.read()
        self.assertIn("(d.cfg.maxcars_was > 0 || d.cfg.maxplayers_was > 0)", ui)
        self.assertIn('"Put the limits back"', ui)
        self.assertNotIn("The server restarts once", ui)          # on Windows it doesn't: the toast says what happens
        self.assertNotIn("(the server restarts once)", ui)


if __name__ == "__main__":
    unittest.main()
