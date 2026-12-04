"""The helper mod (easyserver_tools.zip): its Lua and the JavaScript it puts on screen must at least parse
(BeamNG only tells the player, in its log, when they don't), it must listen for the games' events, and the
dashboard must hand it out when only the games need it."""
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest
import zipfile

from harness import D

LUA = next((shutil.which(x) for x in ("lua5.3", "lua5.4", "lua", "texlua") if shutil.which(x)), None)
NODE = shutil.which("node")


class HelperMod(unittest.TestCase):
    def files(self):
        with zipfile.ZipFile(io.BytesIO(D.tools_mod_bytes())) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_listens_for_the_games(self):
        lua = self.files()["lua/ge/extensions/easyserverTools.lua"]
        for ev in ("esHud", "esTags", "esCmds", "esToolsCfg", "esSky"):
            self.assertIn('AddEventHandler("%s"' % ev, lua)
        self.assertIn("M.onPreRender", lua)
        self.assertEqual(D.tools_mod_bytes(), D.tools_mod_bytes(), "the zip must be the same every time")

    @unittest.skipUnless(LUA, "no Lua interpreter installed")
    def test_lua_parses(self):
        for name, text in self.files().items():
            r = subprocess.run([LUA, "-e", "assert(load(io.read('a'), '%s'))" % name], input=text,
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(r.returncode, 0, name + ": " + r.stderr)

    @unittest.skipUnless(LUA, "no Lua interpreter installed")
    def test_drift_scoring(self):
        """The mod's drift scoring with a fake car: sideways at 60 km/h is banked once the car straightens up,
        a crash loses it, and nothing is scored until the server switches drift on."""
        sim = r"""
local sent, js = {}, {}
local handlers = {}
local V = {}
V.__index = V
function vec3(x, y, z) if type(x) == "table" then return setmetatable({ x = x.x, y = x.y, z = x.z }, V) end return setmetatable({ x = x, y = y, z = z or 0 }, V) end
function V:length() return math.sqrt(self.x ^ 2 + self.y ^ 2 + self.z ^ 2) end
local car = { vel = vec3(0, 0, 0), dir = vec3(0, 1, 0) }
function car:getVelocity() return self.vel end
function car:getDirectionVector() return self.dir end
function car:getID() return 1 end
be = { getPlayerVehicle = function() return car end, queueJS = function(_, s) js[#js + 1] = s end }
AddEventHandler = function(ev, fn) handlers[ev] = fn end
TriggerServerEvent = function(ev, data) sent[#sent + 1] = ev .. " " .. data end
log = function(_, _, msg) error(msg) end
local M = assert(load(io.read("a")))()
M.onExtensionLoaded()
local function drive(secs, kmh, deg)
  local a = math.rad(deg)
  car.vel = vec3(math.sin(a) * kmh / 3.6, math.cos(a) * kmh / 3.6, 0)
  for _ = 1, math.floor(secs * 60) do M.onPreRender(1 / 60, 1 / 60) end
end
drive(3, 60, 40)
assert(#sent == 0, "scored before the server switched drift on")
handlers.esDriftCfg("1")
drive(1, 60, 0) drive(3, 60, 40) drive(2, 60, 0)
assert(#sent == 1, "one drift should be sent, got " .. #sent)
local s, t = sent[1]:match('^esDrift {"s":(%d+),"t":([%d.]+)}$')
s, t = tonumber(s), tonumber(t)
-- 3 s at 40 degrees and 60 km/h: (40 - 10) * 60 / 20 = 90 a second
assert(t > 2.9 and t < 3.1 and s > 250 and s < 290, sent[1])
assert(js[#js]:find('("done",', 1, true), "the banked score isn't shown")
drive(3, 80, 45)
car.vel = vec3(0, 0, 0) M.onPreRender(1 / 60, 1 / 60)      -- into a wall
drive(2, 0, 0)
assert(#sent == 1, "a crashed drift was sent")
assert(js[#js]:find('("lost",', 1, true) or js[#js - 1]:find('("lost",', 1, true), "the lost drift isn't shown")
handlers.esDriftCfg("0")
drive(3, 60, 40) drive(2, 60, 0)
assert(#sent == 1, "scored after the server switched drift off")
print("ok")
"""
        lua = self.files()["lua/ge/extensions/easyserverTools.lua"]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sim.lua")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sim)
            r = subprocess.run([LUA, path], input=lua, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)

    @unittest.skipUnless(NODE, "no Node.js installed")
    def test_javascript_parses(self):
        parts = re.findall(r"\[==\[(.*?)\]==\]", D.TOOLS_CLIENT_LUA, re.S)
        self.assertGreaterEqual(len(parts), 2)
        code = "const p = JSON.parse(require('fs').readFileSync(0, 'utf8')); for (const s of p) new Function('return ' + s);"
        r = subprocess.run([NODE, "-e", code], input=json.dumps(parts), capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_games_want_the_mod(self):
        with tempfile.TemporaryDirectory() as d:
            inst = types.SimpleNamespace(STATS_DIR=d)

            def put(name, text):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)

            self.assertTrue(D.games_want_mod(inst), "races and cops and robbers are on by default")
            put("games.txt", "race=off\ncnr=off\ntraps=on\n")
            self.assertFalse(D.games_want_mod(inst))
            put("laps.txt", "mode=on\nradius=15\n")
            self.assertTrue(D.games_want_mod(inst), "lap times show a timer")
            put("laps.txt", "mode=off\n")
            put("games.txt", "race=off\ncnr=on\n")
            self.assertTrue(D.games_want_mod(inst))
            # day and night (1.24.0): on=on wants the mod; on=off leaves the result as it was
            put("games.txt", "race=off\ncnr=off\n")
            self.assertFalse(D.games_want_mod(inst))
            put("sky.txt", "on=on\nnight=on\n")
            self.assertTrue(D.games_want_mod(inst), "day and night needs the mod")
            put("sky.txt", "on=off\nnight=on\n")
            self.assertFalse(D.games_want_mod(inst))
            put("games.txt", "race=on\n")
            self.assertTrue(D.games_want_mod(inst))

    def test_read_sky(self):
        """Day and night (1.24.0): sky.txt is read by the section 2 rules; a missing file is off and is never made."""
        with tempfile.TemporaryDirectory() as d:
            inst = types.SimpleNamespace(STATS_DIR=d)
            self.assertEqual(D.read_sky(inst), D.SKY_DEFAULTS)
            D.games_want_mod(inst)
            self.assertFalse(os.path.exists(os.path.join(d, "sky.txt")), "reading made a file")
            with open(os.path.join(d, "sky.txt"), "w", newline="") as f:
                f.write("# Managed by the BeamMP EasyServer dashboard (Config -> Day and night).\r\n"
                        "on= ON \r\nvotes=on\nadmin=yes\nnight=on\nfixed=storm\nminutes=7\ncooldown=010\nmin=21\n"
                        "x y=on\n" + "junk " * 5000 + "\nday=on\n")
            # day=on stands after 16 KB of junk, past the capped read, so it is not seen
            self.assertEqual(D.read_sky(inst), {"on": True, "votes": True, "admin": False, "day": False, "night": True,
                                                "fixed": "off", "minutes": 30, "cooldown": 10, "min": 1})
            with open(os.path.join(d, "sky.txt"), "w") as f:
                f.write("on=on\nfixed=night\nminutes=0\ncooldown=" + "9" * 5000 + "\nmin=20\n")
            c = D.read_sky(inst)
            self.assertEqual((c["fixed"], c["minutes"], c["cooldown"], c["min"]), ("night", 0, 5, 20))

    @unittest.skipUnless(LUA, "no Lua interpreter installed")
    def test_time_of_day(self):
        """Day and night (esSky): only the time of day changes, only on a word from the server, the screen's own
        time comes back on "normal", and nothing happens without the event or without core_environment."""
        sim = r"""
local handlers, sets, logs = {}, {}, {}
local tod = { time = 0.3, play = true, dayLength = 1800 }
local function copy(t) local c = {} for k, v in pairs(t) do c[k] = v end return c end
core_environment = {
  getTimeOfDay = function() return copy(tod) end,
  setTimeOfDay = function(t) sets[#sets + 1] = copy(t) tod = copy(t) end,
}
be = { getPlayerVehicle = function() return nil end, queueJS = function() end }
AddEventHandler = function(ev, fn) handlers[ev] = fn end
TriggerServerEvent = function() end
log = function(_, _, msg) logs[#logs + 1] = msg end
local M = assert(load(io.read("a")))()
M.onExtensionLoaded()
M.onWorldReadyState(2)
assert(#sets == 0, "set the time without the server asking")
assert(handlers.esSky, "no esSky handler")
handlers.esSky("night")
assert(#sets == 1, "night: one set")
assert(sets[1].time == 0.5 and sets[1].play == false and sets[1].dayLength == 1800, "night: wrong table")
handlers.esSky("day")
assert(#sets == 2 and sets[2].time == 0 and sets[2].play == false, "day: wrong table")
handlers.esSky("normal")
assert(#sets == 3 and sets[3].time == 0.3 and sets[3].play == true and sets[3].dayLength == 1800, "normal: not restored")
handlers.esSky("normal") handlers.esSky("rain") handlers.esSky(nil) handlers.esSky("return os.exit(1)")
assert(#sets == 3, "a set with nothing to restore")
handlers.esSky("night")
assert(#sets == 4 and sets[4].time == 0.5, "night again")
M.onClientEndMission()
handlers.esSky("normal")
assert(#sets == 4, "restored after the level was gone")
M.onWorldReadyState(2)
assert(#sets == 4, "world ready set the time")
handlers.esSky("night") M.onExtensionUnloaded() handlers.esSky("normal")
assert(#sets == 5, "restored after unload")
-- a strange time from the game is kept in 0..1 when it is put back
tod = { time = 7.25, play = "yes" }
handlers.esSky("day") handlers.esSky("normal")
assert(sets[#sets].time == 0.25 and sets[#sets].play == false, "the restored time isn't clamped")
tod = { time = math.huge, play = true }
handlers.esSky("night") handlers.esSky("normal")
assert(sets[#sets].time == 0 and sets[#sets].play == true, "an endless time isn't clamped")
tod = { time = "x", play = true }
handlers.esSky("night") handlers.esSky("normal")
assert(sets[#sets].time == 0, "a time that isn't a number isn't clamped")
-- a failing game call is caught and logged
core_environment.setTimeOfDay = function() error("boom") end
handlers.esSky("night")
assert(#logs == 1 and logs[1]:find("time of day failed", 1, true), "the error isn't logged")
core_environment = nil
handlers.esSky("night") handlers.esSky("normal")
core_environment = { getTimeOfDay = function() return nil end, setTimeOfDay = function() error("called") end }
handlers.esSky("day")
assert(#logs == 1, "an error without core_environment")
print("ok")
"""
        lua = self.files()["lua/ge/extensions/easyserverTools.lua"]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sim.lua")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sim)
            r = subprocess.run([LUA, path], input=lua, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)

    def test_time_of_day_touches_nothing_else(self):
        """The esSky code may only read and set the time of day: no physics, no fog, no car, no code from the server."""
        lua = D.TOOLS_CLIENT_LUA
        for bad in ("setGravity", "setSimulationTimeScale", "setFogDensity", "loadstring"):
            self.assertNotIn(bad, lua)
        # Lua's own load() (1.25.0: extensions.load of a fixed module name is not that; test_roleplay pins it)
        self.assertNotRegex(lua, r"(?<![\w.:])load\s*\(")
        block = lua[lua.index("local sky = "):lua.index("local registered = false")]
        calls = set(re.findall(r"env\.(\w+)\(", block))
        self.assertEqual(calls, {"getTimeOfDay", "setTimeOfDay"})
        for bad in ("myVehicle", "be:", "queueLuaCommand", "setPosition", "io.", "os."):
            self.assertNotIn(bad, block)
        self.assertIn("pcall(skyApply)", block)


if __name__ == "__main__":
    unittest.main()
