"""Roleplay (1.25.0). The helper mod's part (WP3): what the server may tell a player's game (esRp, esRpFz, the rp
panel, the WANTED tag) and what the game reports back (esRpUp "hit", ramming). The helper mod never runs text from
the server as code, only ever touches the player's own car, and checks and clamps every value it gets."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest

from harness import D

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


if __name__ == "__main__":
    unittest.main()
