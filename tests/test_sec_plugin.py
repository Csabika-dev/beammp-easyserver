"""Security of the game plugin (dashboard/EasyServerStats/main.lua) against a player with a modified game:
events the server's own handlers must not take from a player, very long chat text, position packets that
aren't numbers, and drift scores / speed-trap speeds nobody drove. Runs with whichever Lua 5.3+ is installed,
with a fake BeamMP server, like tests/plugin_test.lua."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.path.join(HERE, "..", "dashboard", "EasyServerStats", "main.lua")
LUA = next((shutil.which(x) for x in ("lua5.3", "lua5.4", "lua", "texlua") if shutil.which(x)), None)

# The fake server and the helpers every test below starts with. %s: the test's own Lua.
PRELUDE = r'''
local MAIN, DIR = arg[1], arg[2]
DIR = DIR:gsub("\\", "/")
if DIR:sub(-1) ~= "/" then DIR = DIR .. "/" end
local function write(name, text) local f = assert(io.open(DIR .. name, "w")) f:write(text) f:close() end
local function read(name) local f = io.open(DIR .. name, "r") if not f then return "" end local t = f:read("a") f:close() return t end
local function count(name, what) local n = 0 for _ in read(name):gmatch(what) do n = n + 1 end return n end

local players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carol" }
local chats, dropped, removed = {}, {}, {}
local car = {}            -- pid -> what MP.GetPositionRaw gives for the player's car (anything a game could send)
MP = {
  RegisterEvent = function() end, CreateEventTimer = function() end,
  GetPlayers = function() return players end, GetPlayerName = function(id) return players[id] end,
  GetPlayerCount = function() local n = 0 for _ in pairs(players) do n = n + 1 end return n end,
  GetPlayerVehicles = function(pid) if car[pid] ~= nil then return { [0] = '{"jbm":"pickup","vcf":{}}' } end return {} end,
  GetPositionRaw = function(pid) return car[pid] end,
  SendChatMessage = function(id, t) chats[#chats + 1] = { id = id, text = t } end,
  TriggerClientEvent = function() end,
  DropPlayer = function(id) dropped[#dropped + 1] = id end,
  RemoveVehicle = function(pid) removed[#removed + 1] = pid end,
}
local realTime = os.time
local clock = realTime()
os.time = function(t) if t then return realTime(t) end return clock end
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=off\nvotekick=on\nvotekick_min=3\nchatlog=on\n")
write("extras.txt", "top=on\nafk=on\nafk_minutes=5\ntag=on\n")
write("laps.txt", "mode=on\nradius=10\n")
write("games.txt", "race=on\ncnr=off\ntraps=on\nbadges=on\nseasons=off\ndrift=on\n")
local src = assert(io.open(MAIN)):read("a")
src = src:gsub('local DIR = "Resources/Server/EasyServerStats/"', 'local DIR = "' .. DIR .. '"')
local _print = print
print = function() end
assert(load(src))()
print = _print
clock = clock + 300                  -- past the caches and the 2-minute "just joined" wait
esOnAuth("Boss", "", false, { ip = "1.2.3.4" })

local function to(id) local out = {} for _, c in ipairs(chats) do if c.id == id then out[#out + 1] = c.text end end return table.concat(out, " | ") end
local function eq(a, b, msg) if a ~= b then error((msg or "") .. ": expected " .. tostring(b) .. ", got " .. tostring(a), 2) end end
local function pos(x, y, v, tim) return { pos = { x, y, 0 }, vel = { v or 0, 0, 0 }, tim = tim or 0 } end
-- one second of the server's timers: 4 game ticks, 4 lap ticks, 1 slow tick
local function second()
  clock = clock + 1
  for _ = 1, 4 do esGameTick() esLapTick() end
  esTick()
end

%s
_print("SEC-OK")
'''

FAKE_EVENTS = r'''
-- a real leave is written down; the same event sent by the player's game (id, text) is not
local before = count("events.log", '"ev":"leave"')
esOnLeave(2, "")
esOnLeave(2, "x")
eq(count("events.log", '"ev":"leave"'), before, "a leave sent by a player was taken")
esOnJoin(2, "")
eq(count("events.log", '"ev":"join"'), 0, "a join sent by a player was taken")
esOnJoined(2, "")

-- ... so it can't end a vote kick against the player (votes are for when no admin is online)
players[3], players[5] = nil, "Dave"
esOnChat(1, "Alice", "/votekick Bob ramming")
assert(to(-1):find("started a vote to kick Bob"), "no vote: " .. to(-1) .. to(1))
chats = {}
esOnLeave(2, "")
assert(not to(-1):find("vote is over"), "the player ended the vote against him: " .. to(-1))
esOnChat(5, "Dave", "/yes") esOnChat(4, "Carol", "/yes")
eq(dropped[#dropped], 2, "the vote didn't go on")
players[3], players[5] = "Boss", nil

-- chat sent as an event is (id, text): no message. And nobody talks under another name.
chats = {}
local log = read("chat.log")
eq(esOnChat(2, "hello everyone"), 1, "chat without a message")
eq(esOnChat(2, "Bob"), 1, "chat without a message, own name")
eq(esOnChat(2, "Alice", "hi"), 1, "chat under another player's name")
eq(esOnChat(2, "/tag", nil), 1)
eq(esOnChat(2, 5, "hi"), 1, "a name that isn't text")
eq(#chats, 0, "something was sent: " .. to(-1) .. to(2))
eq(read("chat.log"), log, "it reached the chat log")
-- real chat still works, and so do commands
assert(esOnChat(2, "Bob", "hello") ~= 1, "normal chat blocked")
eq(esOnChat(2, "Bob", "you badword"), 1, "the filter is gone")
chats = {}
eq(esOnChat(2, "Bob", "/drift"), 1)
assert(to(2):find("No drift scores"), "/drift: " .. to(2))

-- vehicle events sent by a game have text where the vehicle number belongs
eq(esVehSpawn(2, '{"jbm":"pickup"}'), nil, "spawn without a vehicle number")
eq(esVehEdited(2, '{"jbm":"pickup"}'), nil)
esOnReset(2, "x") esOnDeleted(2, "x") esOnReset(2) esOnDeleted(2)
eq(esVehSpawn(2, 0, '0-0:{"jbm":"pickup","vcf":{}}'), 0, "a real spawn")
esOnReset(2, 0, "{}") esOnDeleted(2, 0)

-- a login sent by a game has the player's id first, not a name: nothing is checked or written
local lines = count("events.log", "\n")
eq(esOnAuth(2, "Mallory"), nil)
eq(count("events.log", "\n"), lines, "a login sent by a player was written down")
write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\n")
assert(esOnAuth("Mallory", "", false, { ip = "9.9.9.9" }), "the ban is gone")

-- a real leave still works
esOnLeave(1)
eq(count("events.log", '"ev":"leave"'), before + 1, "a real leave")
'''

LONG_CHAT = r'''
-- "/a b", 200 000 spaces, "b": every command layer's pattern used to take minutes on this
local evil = "/a b" .. string.rep(" ", 200000) .. "b"
local t0 = os.clock()
eq(esOnChat(2, "Bob", evil), 1, "the long message went through")
eq(esOnChat(2, "Bob", string.rep("x", 501)), 1, "501 bytes")
assert(os.clock() - t0 < 2, "it took " .. (os.clock() - t0) .. " s")
assert(to(2):find("That message is too long.", 1, true), "the player wasn't told: " .. to(2))
eq(read("chat.log"):find("xxxx", 1, true), nil, "it reached the chat log")
-- what fits is as before: chat, and a command with a long argument
t0 = os.clock()
assert(esOnChat(2, "Bob", string.rep("y", 500)) ~= 1, "500 bytes blocked")
assert(read("chat.log"):find("yyyy", 1, true), "normal chat not logged")
chats = {}
eq(esOnChat(2, "Bob", "/tag" .. string.rep(" ", 480) .. "DRIFT"), 1)
esOnChat(2, "Bob", "/a b" .. string.rep(" ", 495) .. "b")
assert(os.clock() - t0 < 2, "the longest allowed message is slow: " .. (os.clock() - t0) .. " s")
'''

BAD_POSITIONS = r'''
-- a track and a speed trap, so every reader of the positions has work to do
car[3] = pos(0, 0)
esOnChat(3, "Boss", "/track new Ring")
car[3] = pos(300, 0) esOnChat(3, "Boss", "/track cp")
car[3] = pos(300, 300) esOnChat(3, "Boss", "/track cp")
esOnChat(3, "Boss", "/track done")
assert(read("tracks.tsv"):find("Ring", 1, true), "no track: " .. to(3))
car[3] = pos(1000, 0)
esOnChat(3, "Boss", "/trap new Straight")
assert(to(-1):find("put up a speed trap: Straight"), "no trap: " .. to(3))
car[3] = nil

local nan = 0 / 0
local bad = {
  { pos = { 1 }, tim = 1 },
  { pos = { {}, 0, 0 }, vel = { {}, 0, 0 }, tim = 1 },
  { pos = { "a", "b", "c" }, tim = 1 },
  { pos = { 1, 2 }, vel = { 1 }, tim = 1 },
  { pos = { 5, 5, 0 }, vel = { "x", 0, 0 }, tim = 1 },
  { pos = { 5, 5, 0 }, vel = { 0, {}, 0 }, tim = 1 },
  { pos = { 5, 5, 0 }, vel = { math.huge, 0, 0 }, tim = 1 },
  { pos = { math.huge, 0, 0 }, tim = 1 },
  { pos = { nan, 0, 0 }, tim = 1 },
  { pos = { 0, -math.huge, 0 }, vel = { nan, nan, nan }, tim = 1 },
  { pos = { 1e300, 1e300, 1e300 }, vel = { 1e300, 1e300, 1e300 }, tim = 1 },
  { pos = { 5, 5, true }, tim = 1 },
  { pos = { 5, 5, 0 }, tim = "1e999" },
  { pos = { 5, 5, 0 }, tim = {} },
  { pos = "here", vel = "fast", tim = 1 },
  { pos = {}, vel = {}, tim = 1 },
  "garbage", 7, true,
}
local t = 0
local function run(what)
  local ok, err = pcall(second)
  if not ok then error("the timers stopped on " .. what .. ": " .. tostring(err), 2) end
end
for i, raw in ipairs(bad) do
  -- a good packet first (the sums need a last position), then the bad one, then good again
  t = t + 1 car[1] = pos(-500, -500, 3, t) run("good before #" .. i)
  car[1] = raw run("#" .. i) run("#" .. i .. " again")
  t = t + 1 car[1] = pos(-500, -500, 3, t) run("good after #" .. i)
end

-- infinity as the car's clock used to end up as a lap time that isn't a number
for _, tim in ipairs({ 1, "1e999", "1e999", "1e999" }) do
  for _, p in ipairs({ { -20, 0 }, { 20, 0 }, { 290, 0 }, { 310, 0 }, { 300, 290 }, { 300, 310 }, { 20, 5 }, { -20, 0 } }) do
    car[1] = { pos = { p[1], p[2], 0 }, tim = tim }
    run("a clock of " .. tostring(tim))
  end
end
eq(read("laptimes.tsv"):find("nan", 1, true), nil, "a lap time that isn't a number")
eq(read("laptimes.tsv"):find("inf", 1, true), nil, "an endless lap time")

-- and while one car sends rubbish, everybody else's driving still counts
car[1] = { pos = { {}, 0, 0 }, vel = { {}, 0, 0 }, tim = 1 }
chats = {}
car[2] = pos(970, 0, 50, 1) run("trap 1")
car[2] = pos(1030, 0, 50, 2) run("trap 2")
assert(to(-1):find("Bob set a speed trap record at Straight: 180 km/h"), "the good car wasn't clocked: " .. to(-1))
-- a lap for Bob around the track
chats = {}
local route = { { -20, 0 }, { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 },
                { 60, 60 }, { 5, -5 }, { -30, -10 } }
for i, p in ipairs(route) do car[2] = pos(p[1], p[2], 30, 100 + i * 2.5) run("lap " .. i) end
assert(to(-1):find("Bob: ") and to(-1):find("new track record"), "the good car's lap wasn't timed: " .. to(-1))
-- positions that aren't numbers can't become a track either
car[3] = { pos = { "a", {}, 0 }, tim = 1 }
chats = {}
esOnChat(3, "Boss", "/track new Broken")
eq(read("tracks.tsv"):find("Broken", 1, true), nil)
esOnChat(3, "Boss", "/track cancel")
run("after the track command")
'''

FAKE_SCORES = r'''
-- drift: a score is only taken from a player whose car the server has just seen moving
esDrift(2, '{"s":5000,"t":10.5}')                                  -- no car at all
eq(read("drift.tsv"), "", "a drift without a car")
car[2] = pos(0, 0, 0, 1)
second() second()
clock = clock + 3
esDrift(2, '{"s":5000,"t":10.5}')                                  -- parked
eq(read("drift.tsv"), "", "a drift from a parked car")
car[2] = pos(0, 0, 4, 2)                                           -- 14 km/h: crawling isn't drifting
second()
clock = clock + 3
esDrift(2, '{"s":5000,"t":10.5}')
eq(read("drift.tsv"), "", "a drift at walking speed")
esDrift(4, '{"s":5000,"t":10.5}')                                  -- somebody else's car doesn't count
eq(read("drift.tsv"), "", "a drift on another player's driving")
-- a parked car whose game says it does 108 km/h: its clock runs, the car stays where it is
for i = 1, 15 do car[2] = pos(0, 0, 30, 2 + i) second() end
esDrift(2, '{"s":5000,"t":10.5}')
eq(read("drift.tsv"), "", "a drift from a parked car that reports a speed")
-- ...also with a clock that stands still, or one that barely moves
for _ = 1, 4 do car[2] = pos(0, 0, 30, 17) second() end
for i = 1, 4 do car[2] = pos(0, 0, 30, 17 + i / 1000) second() end
esDrift(2, '{"s":5000,"t":10.5}')
eq(read("drift.tsv"), "", "a drift from a parked car with a bent clock")
-- from here Bob really drives, along y = -2000: v metres every second, and his game reports that
-- speed (or `says`)
local bx, bt = 0, 100
local function drive(sec, v, says)
  for _ = 1, sec do
    bx, bt = bx + v, bt + 1
    car[2] = pos(bx, -2000, says or v, bt)
    second()
  end
end
local function park(sec) for _ = 1, sec do bt = bt + 1 car[2] = pos(bx, -2000, 0, bt) second() end end
-- 30 km/h for 14 seconds, reported as 300 km/h: the mod gives at most 120 points a second at 30
drive(14, 8.34, 83.4)
esDrift(2, '{"s":5000,"t":10.5}')
eq(read("drift.tsv"), "", "476 points a second at 30 km/h")
park(12)
-- 108 km/h for only 4 seconds: a 10-second drift doesn't fit in that drive
drive(4, 30)
esDrift(2, '{"s":4000,"t":10.5}')
eq(read("drift.tsv"), "", "a 10-second drift on a 4-second drive")
park(12)
-- a short honest one right after setting off: 3 s of driving, sideways for 2.5 s of it
drive(3, 30)
chats = {}
esDrift(2, '{"s":1000,"t":2.5}')
assert(to(-1):find("Bob set a new drift record: 1000 points!", 1, true), "a short real drift was refused: " .. to(-1))
park(12)
-- a long honest one: 13 s at 108 km/h, fully sideways for 10.5 s of it (432 points a second is the
-- most the mod gives at that speed), spun to a stop, sent 1.5 s later
drive(13, 30)
park(2)
esDrift(2, '{"s":7000,"t":10.5}')                                  -- 667 a second: that takes 167 km/h
assert(not read("drift.tsv"):find("7000"), "more points than 108 km/h gives")
second() second()
esDrift(2, '{"s":4536,"t":10.5}')
assert(read("drift.tsv"):find("\tBob\t4536\t", 1, true), "a real drift was refused: " .. read("drift.tsv"))
park(12)                                                           -- parked since then
esDrift(2, '{"s":90000,"t":100}')
assert(not read("drift.tsv"):find("90000"), "a drift long after the car stopped: " .. read("drift.tsv"))
-- still bounded as before, however fast the car is: 396 km/h for 15 s
drive(15, 110)
esDrift(2, '{"s":99999,"t":10}')
assert(not read("drift.tsv"):find("99999"), "10 000 points a second")
second() second()
esDrift(2, '{"s":10001,"t":10}')
assert(not read("drift.tsv"):find("10001"), "over 1000 points a second")
second() second()
esDrift(2, '{"s":8000,"t":10}')                                    -- the mod's most: 800 a second, at 200 km/h or more
assert(read("drift.tsv"):find("\tBob\t8000\t", 1, true), "the best drift the mod can score was refused: " .. read("drift.tsv"))
-- a player who left and came back starts from nothing
car[4] = pos(0, 50, 30, 1)
second()
esOnLeave(4)
esDrift(4, '{"s":7000,"t":10}')
assert(not read("drift.tsv"):find("7000"), "the moving car of a player who left still counted")
car[4] = nil

-- speed traps: the speed the game reports only counts as far as the car really moved that fast
car[3] = pos(1000, 0)
esOnChat(3, "Boss", "/trap new Straight")
assert(to(-1):find("put up a speed trap: Straight"), "no trap: " .. to(3))
car[3] = nil
local function speed(name) return tonumber(read("trapspeeds.tsv"):match("\t" .. name .. "\t([%d.]+)\t")) end
-- Alice drives through at 60 m/s (216 km/h) and says she did 18 000 km/h
clock = clock + 10
car[1] = pos(970, 0, 5000, 1) second()
car[1] = pos(1030, 0, 5000, 1.25) clock = clock + 1 esGameTick()
car[1] = pos(1030, 0, 0, 1.5)
local a = speed("Alice")
assert(a == nil or a < 1000, "an impossible speed was recorded: " .. tostring(a))
-- the same pass with honest clocks: 15 m in a quarter second, claimed 5000 m/s
clock = clock + 10
car[1] = pos(990, 0, 5000, 10) esGameTick()
car[1] = pos(1005, 0, 5000, 10.25) esGameTick()
a = speed("Alice")
assert(a and a > 200 and a < 270, "the speed wasn't held to what the car moved (216 km/h): " .. tostring(a))
-- claiming more than any car does is not a record, however the clock is bent
clock = clock + 10
car[1] = pos(990, 0, 400, 20) esGameTick()
car[1] = pos(1005, 0, 400, 20.001) esGameTick()
eq(speed("Alice"), a, "1440 km/h was clocked")
assert(not read("events.log"):find('"kmh":1[0-9][0-9][0-9]'), "a record over 1000 km/h in the events")
-- ...or stopped: with no time on the car's clock between two looks the speed can't be checked, so it isn't a pass
clock = clock + 10
car[1] = pos(990, 0, 250, 30) esGameTick()
car[1] = pos(1005, 0, 250, 30) esGameTick()
eq(speed("Alice"), a, "900 km/h was clocked on a clock that stood still")
clock = clock + 10
car[1] = pos(1002, 0, 250, 30) esGameTick() esGameTick()
eq(speed("Alice"), a, "a car standing in the trap was clocked at the speed it reports")
car[1] = nil
-- an honest pass is recorded as the game reports it
clock = clock + 10
chats = {}
car[2] = pos(970, 3, 30, 1) esGameTick()
car[2] = pos(1030, 3, 30, 3) esGameTick()
eq(speed("Bob"), 108.0, "an honest pass")
-- and a car that reports no speed at all is clocked by its movement, as before
clock = clock + 10
car[4] = { pos = { 970, 5, 0 }, tim = 1 } esGameTick()
car[4] = { pos = { 1030, 5, 0 }, tim = 3 } esGameTick()
eq(speed("Carol"), 108.0, "a car without a reported speed")
'''


@unittest.skipUnless(LUA, "no Lua interpreter installed (sudo apt install lua5.3)")
class PluginSecurity(unittest.TestCase):
    def lua(self, body):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "sec_test.lua")
            data = os.path.join(d, "data")
            os.mkdir(data)
            with open(script, "w", encoding="utf-8") as f:
                f.write(PRELUDE % body)
            r = subprocess.run([LUA, script, MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)

    def test_events_sent_by_a_players_game_are_ignored(self):
        self.lua(FAKE_EVENTS)

    def test_very_long_chat_is_dropped_before_any_pattern(self):
        self.lua(LONG_CHAT)

    def test_positions_that_are_not_numbers_dont_stop_the_timers(self):
        self.lua(BAD_POSITIONS)

    def test_drift_scores_and_trap_speeds_need_a_car_that_moved(self):
        self.lua(FAKE_SCORES)


class PluginSource(unittest.TestCase):
    """What can be checked without a Lua interpreter."""

    @classmethod
    def setUpClass(cls):
        with open(MAIN, encoding="utf-8") as f:
            cls.src = f.read()

    def test_the_guards_are_the_outermost_handlers(self):
        # every later definition of a handler wraps the earlier ones, so the last one is what BeamMP calls
        register = self.src.index('MP.RegisterEvent("onPlayerAuth"')
        for fn in ("esOnChat", "esOnJoin", "esOnJoined", "esOnLeave", "esOnReset", "esOnDeleted", "esVehSpawn",
                   "esVehEdited", "esOnAuth"):
            last = [m for m in re.finditer(r"^function %s\((.*?)\)\n((?:.*\n)*?)end$" % fn, self.src, re.M)][-1]
            self.assertLess(last.start(), register, fn)
            self.assertIn("G.guarded.", last.group(2), fn + ": the last definition isn't the guard")
            self.assertRegex(last.group(2).splitlines()[0], r"^\s*if .* then return( 1)? end$", fn)

    def test_every_position_reader_checks_the_numbers(self):
        # no reader may index the raw packet itself: pos and vel go through vec3(), the clock through carClock()
        self.assertEqual(self.src.count("MP.GetPositionRaw"), 5, "a new reader of positions: check it and add it here")
        self.assertNotRegex(self.src, r"raw\.vel\[")
        self.assertNotRegex(self.src, r"tonumber\(raw\.tim\)")
        self.assertEqual(len(re.findall(r"vec3\(type\(raw\) == \"table\" and raw\.pos\)", self.src)), 4)

    def test_the_timers_still_ignore_players(self):
        for fn in ("esTick", "esMinute", "esHalfMinute", "esToolsTick", "esLapTick", "esGameTick"):
            for m in re.finditer(r"^function %s\((.*?)\)\n(.*\n.*)\n" % fn, self.src, re.M):
                self.assertEqual(m.group(1), "fromPlayer", fn)
                self.assertIn("if fromPlayer ~= nil then return end", m.group(2), fn)


if __name__ == "__main__":
    unittest.main()
