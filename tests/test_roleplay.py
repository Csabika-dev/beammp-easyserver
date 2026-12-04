"""Roleplay (1.25.0). The helper mod's part (WP3): what the server may tell a player's game (esRp, esRpFz, the rp
panel, the WANTED tag) and what the game reports back (esRpUp "hit", ramming). The helper mod never runs text from
the server as code, only ever touches the player's own car, and checks and clamps every value it gets."""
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
        self.assertEqual(self.lua.count('TriggerServerEvent("esRpUp"'), 1)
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
                    {"t": t - 90000, "ev": "rpduty", "name": "Old"},
                    {"t": t - 1, "ev": "rpfine", "id": "6750f1a2c3d6", "name": "Ann", "n": True, "why": "x"})
        self.write("rprefunds.txt", "6750f1a2c3d4\n")
        r = D.rp_recent()
        self.assertEqual([x["ev"] for x in r], ["rpduty", "rpcontact", "rpram", "rpwanted", "rparrest", "rpfine"])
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
        self.assertEqual((d["on"], d["zones_n"], d["zones_here"], d["damaged"], d["maxcars_need"]), (True, 2, 2, False, 3))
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
        D.write_rp_cfg(dict(D.read_rp_cfg(), ai=True, own_cars=3, ai_each=2))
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


if __name__ == "__main__":
    unittest.main()
