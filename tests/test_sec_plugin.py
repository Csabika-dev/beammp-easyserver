"""Security of the game plugin (dashboard/EasyServerStats/main.lua) against a player with a modified game:
events the server's own handlers must not take from a player, very long chat text, position packets that
aren't numbers, and drift scores / speed-trap speeds nobody drove. Runs with whichever Lua 5.3+ is installed,
with a fake BeamMP server, like tests/plugin_test.lua."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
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
src = src .. "\nesTestG = G\nesTestLap = lap\n"     -- the games' and the lap tables are locals in the plugin; only this test's copy hands them out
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
assert(not read("drift.tsv"):find("\t7000\t", 1, true), "more points than 108 km/h gives")
second() second()
esDrift(2, '{"s":4536,"t":10.5}')
assert(read("drift.tsv"):find("\tBob\t4536\t", 1, true), "a real drift was refused: " .. read("drift.tsv"))
park(12)                                                           -- parked since then
esDrift(2, '{"s":90000,"t":100}')
assert(not read("drift.tsv"):find("\t90000\t", 1, true), "a drift long after the car stopped: " .. read("drift.tsv"))
-- still bounded as before, however fast the car is: 396 km/h for 15 s
drive(15, 110)
esDrift(2, '{"s":99999,"t":10}')
assert(not read("drift.tsv"):find("\t99999\t", 1, true), "10 000 points a second")
second() second()
esDrift(2, '{"s":10001,"t":10}')
assert(not read("drift.tsv"):find("\t10001\t", 1, true), "over 1000 points a second")
second() second()
esDrift(2, '{"s":8000,"t":10}')                                    -- the mod's most: 800 a second, at 200 km/h or more
assert(read("drift.tsv"):find("\tBob\t8000\t", 1, true), "the best drift the mod can score was refused: " .. read("drift.tsv"))
-- a player who left and came back starts from nothing
car[4] = pos(0, 50, 30, 1)
second()
esOnLeave(4)
esDrift(4, '{"s":7000,"t":10}')
assert(not read("drift.tsv"):find("\t7000\t", 1, true), "the moving car of a player who left still counted")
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


RACE_FLAGS = r'''
-- A race result is shown as the games report it, but what gives points or credits (G.emit) leaves out a
-- finisher whose game ran slow, who was faster than any car, or who started far down the track.
local G = esTestG
local results = {}
G.onResult[#G.onResult + 1] = function(res) results[#results + 1] = res end
local function names(list) local o = {} for _, n in ipairs(list or {}) do o[#o + 1] = n end table.sort(o) return table.concat(o, ",") end
car[3] = pos(0, 0)
esOnChat(3, "Boss", "/track new Ring")
car[3] = pos(300, 0) esOnChat(3, "Boss", "/track cp")
car[3] = pos(300, 300) esOnChat(3, "Boss", "/track cp")
esOnChat(3, "Boss", "/track done")
assert(read("tracks.tsv"):find("Ring", 1, true), "no track: " .. to(3))
local LAP = { { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 }, { 60, 60 },
              { 5, -5 }, { -20, -5 } }
local function grid()                -- Bob and Boss at the line, Carol 300 m behind it; then join and wait for GO
  results, chats = {}, {}
  car[2], car[3], car[4] = pos(-15, 0, 0, 0), pos(-15, 5, 0, 0), pos(-300, 0, 0, 0)
  esOnChat(3, "Boss", "/race ring 1")
  esOnChat(2, "Bob", "/race join") esOnChat(4, "Carol", "/race join")
  for _ = 1, 60 do
    second()
    if to(-1):find("GO!", 1, true) then return end
  end
  error("the race never started: " .. to(-1) .. to(3), 2)
end

-- 1. Nothing gives points: nobody is told about the start line. Carol leaves after GO: didn't finish.
--    Bob's car clock moves 30 seconds while the server's moves 100 (slow motion, or a changed game);
--    Boss drives the same lap on an honest clock.
grid()
assert(not to(4):find("too far", 1, true), "told about points while nothing gives points: " .. to(4))
esOnChat(4, "Carol", "/race leave")
for i = 1, 125 do                    -- 11 seconds to each point: over the line after 100
  local p = LAP[math.min(#LAP, math.ceil(i / 11))]
  car[2], car[3] = pos(p[1], p[2], 30, i * 0.3), pos(p[1], p[2] + 2, 30, i)
  second()
  if #results > 0 then break end
end
eq(#results, 1, "the race didn't end, or was told twice")
local res = results[1]
assert(to(-1):find("Bob finishes P1", 1, true), "the result on screen changed: " .. to(-1))
assert(read("events.log"):find('"results":[{"name":"Bob"', 1, true), "the race in events.log changed")
assert(read("events.log"):find('"dnf":["Carol"]', 1, true), "leaving after GO isn't in the race's dnf")
eq(res.flags.bob, "clock", "a clock at a third of real time")
eq(res.flags.boss, nil, "an honest clock was flagged")
eq(res.flags.carol, nil, "only finishers are flagged")
eq(names(res.zero), "Bob,Carol", "no place")
eq(#res.groups, 1, "places") eq(names(res.groups[1]), "Boss", "first place")
eq(names(res.winners), "Boss", "winner")
eq(names(res.players), "Bob,Boss,Carol", "players")
assert(res.secs >= 95 and res.secs <= 105, "seconds on the server's clock: " .. tostring(res.secs))

-- 1b. Where the line is: a clock at 80% of real time is a slow computer and keeps its place,
--     one at 70% doesn't (G.CLOCK_MIN is 75%).
eq(G.CLOCK_MIN, 0.75, "the share of real time a car's clock must reach")
clock = clock + 120
grid()
esOnChat(4, "Carol", "/race leave")
for i = 1, 125 do
  local p = LAP[math.min(#LAP, math.ceil(i / 11))]
  car[2], car[3] = pos(p[1], p[2], 30, i * 0.8), pos(p[1], p[2] + 2, 30, i * 0.7)
  second()
  if #results > 0 then break end
end
eq(#results, 1, "the race didn't end, or was told twice")
res = results[1]
eq(res.flags.bob, nil, "a clock at 80% of real time was flagged")
eq(res.flags.boss, "clock", "a clock at 70% of real time")
eq(#res.groups, 1, "places") eq(names(res.groups[1]), "Bob", "first place")
eq(names(res.zero), "Boss,Carol", "no place")

-- 2. A championship is on, so the driver who is 300 m from the line at GO is told - nobody else is.
--    Carol finishes: far. Bob's clock moves 2.2 seconds for the whole lap: faster than any car.
write("games.txt", "race=on\ncnr=off\ntraps=on\nbadges=on\nseasons=off\ndrift=on\nchamp=on\nchamp_name=Cup\n")
clock = clock + 120
grid()
assert(to(4):find("You are too far from the start line - this race won't count for you.", 1, true), "not told: " .. to(4))
assert(not (to(-1) .. to(2) .. to(3)):find("too far", 1, true), "told to somebody else")
for i, p in ipairs(LAP) do
  car[2], car[3], car[4] = pos(p[1], p[2], 30, i * 0.2), pos(p[1], p[2] + 2, 30, i * 3), pos(p[1], p[2] - 2, 30, i * 2)
  second()
end
eq(#results, 1, "the race didn't end, or was told twice")
res = results[1]
assert(to(-1):find("Carol finishes", 1, true) and to(-1):find("Bob finishes P1", 1, true), "the result on screen changed: " .. to(-1))
eq(res.flags.carol, "far", "300 m from the start line at GO")
eq(res.flags.bob, "fast", "a lap in 2.2 seconds")
eq(res.flags.boss, nil, "an honest driver at the line was flagged")
eq(names(res.zero), "Bob,Carol", "no place")
eq(#res.groups, 1, "places") eq(names(res.groups[1]), "Boss", "first place")
eq(names(res.winners), "Boss", "winner")

-- 3. A player's game can't end a race or make a result: the timer ignores a call that comes from a player
clock = clock + 120
grid()
results = {}
for _ = 1, 50 do esGameTick(2, "") end
eq(#results, 0, "a result from a player's fake timer")
esOnChat(3, "Boss", "/race cancel")
eq(#results, 0, "a cancelled race has no result")
'''

CHAMP = r'''
-- The championship against a player who wants into the standings, wants to flood the file, or wants to make
-- a game count or end the championship himself. And a champ.tsv that holds anything at all.
local G = esTestG
local SET = "race=on\ncnr=off\ntraps=off\nbadges=on\nseasons=off\nchamp=on\n"
local function settings(extra) write("games.txt", SET .. extra) clock = clock + 11 chats = {} end
local function rowsOf(text) local n = 0 for line in text:gmatch("[^\n]+") do if line:sub(1, 1) ~= "#" then n = n + 1 end end return n end

-- 1. The file: lines that aren't players, numbers that aren't numbers, the same name twice, thousands of rows
local junk = { "#rounds\t2", "#id\tABCDEF0123", "#evil\t1\t2\t3\t4", "#\t9999", "#rounds", "Bob\t18\t2\t0\t1", "bob\t999\t9\t9\t9",
               "Alice\tlots\t-5\t1e999\tnan", "\t50\t1\t1\t1", "Eve\t1.9\t0x10" }
for i = 1, 6000 do junk[#junk + 1] = "P" .. i .. "\t1\t1\t0\t0" end
write("champ.tsv", table.concat(junk, "\n") .. "\n")
settings("champ_name=Cup\nchamp_id=abcdef0123\n")
local t, rounds, id, done = G.champRead()
eq(rounds, 0, "the last #rounds line had no number") eq(id, "abcdef0123", "the id") eq(done, nil, "finished")
eq(#t, 500, "rows kept from a file with 6000")
local by = {}
for _, r in ipairs(t) do
  assert(r.name ~= "" and r.name:sub(1, 1) ~= "#", "a header line became a player: " .. r.name)
  assert(not by[r.name:lower()], "the same player twice: " .. r.name)
  by[r.name:lower()] = r
  for _, k in ipairs({ "pts", "races", "wins", "pod" }) do
    assert(math.type(r[k]) == "integer" and r[k] >= 0 and r[k] <= 1000000000, r.name .. "." .. k .. " = " .. tostring(r[k]))
  end
end
eq(by.bob.pts, 18, "the first row of a name counts")
eq(by.alice.pts, 0) eq(by.alice.races, 0) eq(by.alice.wins, 1000000000) eq(by.alice.pod, 0)
eq(by.eve.pts, 1) eq(by.eve.races, 16)
esOnChat(2, "Bob", "/champ")
assert(to(2):find("Cup after 0 races: 1) Bob 18", 1, true), "/champ: " .. to(2))
assert(not to(2):find("#", 1, true), "a header line in the standings: " .. to(2))
-- a file cut off in the middle of a row: the half row isn't read as a player with the wrong points
local long = {}
for i = 1, 400 do long[i] = string.format("%03d%s\t7\t1\t0\t0", i, string.rep("n", 200)) end
write("champ.tsv", table.concat(long, "\n") .. "\n")
t = G.champRead()
assert(#t > 100 and #t < 400, "rows read from 80 kB: " .. #t)
for _, r in ipairs(t) do eq(r.pts, 7, "a half row") eq(#r.name, 60, "a name longer than 60") end
-- an id that isn't one is nobody's: the rows don't count, for a championship with or without an id
write("champ.tsv", "#rounds\t4\n#id\t../../x\nZed\t99\t4\t4\t4\n")
eq(select(3, G.champRead()), "?")
eq(#G.champOpen(), 0, "rows under a made-up id were used")
settings("champ_name=Cup\n")
eq(#G.champOpen(), 0, "rows under a made-up id were used by a championship without an id")

-- 2. Signing up. Not before the "are you a bot" check ...
write("champ.tsv", "")
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=on\nverify=on\n")
settings("champ_name=Cup\nchamp_id=abcdef0123\nchamp_format=cup\nchamp_total=3\nchamp_state=signup\n")
esOnJoin(2)
esOnChat(2, "Bob", "/champ join")
local code = to(2):match("/verify (%d+)")
assert(code, "an unchecked player wasn't asked for the code: " .. to(2))
eq(read("champ.tsv"), "", "signed up before the check")
esOnChat(2, "Bob", "/champ leave")
eq(read("champ.tsv"), "")
-- 1.23.0: the check comes first for every command, the standings too
chats = {}
esOnChat(2, "Bob", "/champ")
assert(to(2):find("/verify " .. code, 1, true), "the standings came before the check: " .. to(2))
assert(not to(2):find("no rounds played yet", 1, true), "the standings came before the check: " .. to(2))
esOnChat(2, "Bob", "/verify " .. code)
chats = {}
esOnChat(2, "Bob", "/champ")
assert(to(2):find("no rounds played yet", 1, true), "no standings after the check: " .. to(2))
esOnChat(2, "Bob", "/champ join")
eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nBob\t0\t0\t0\t0\n", "signed up after the check")
-- ... not as a guest (the flag from the login), whatever the spelling of the command ...
esOnAuth("Carol", "", true, { ip = "5.6.7.8" })
chats = {}
esOnChat(4, "Carol", "/champ join") esOnChat(4, "Carol", "/CHAMPIONSHIP   JOIN now please")
assert(to(4):find("Guests can't sign up", 1, true), "a guest wasn't told: " .. to(4))
eq(rowsOf(read("champ.tsv")), 1, "a guest signed up")
-- ... not under somebody else's name, and not with a name that would be a line of its own in the file ...
eq(esOnChat(4, "Alice", "/champ join"), 1)
players[5], players[6], players[7] = "#done", "Eve\t999\t9\t9\t9", "Mallory\n#done\t1\tasked"
esOnChat(5, "#done", "/champ join") esOnChat(6, players[6], "/champ join") esOnChat(7, players[7], "/champ join")
local text = read("champ.tsv")
assert(not text:find("Alice", 1, true), "signed somebody else up")
assert(not ("\n" .. text):find("\n#done", 1, true), "a name became a header line: " .. text)
eq(rowsOf(text), 3, "Bob, and the two names with a tab or a line break in them, each as one row: " .. text)
t, rounds, id, done = G.champRead()
eq(done, nil, "a name ended the championship")
for _, r in ipairs(t) do eq(r.pts + r.races + r.wins + r.pod, 0, "a name brought points along: " .. r.name) end
eq(rowsOf(text), #t, "a name with a line break became two rows: " .. text)
players[5], players[6], players[7] = nil, nil, nil
-- ... and one player can't keep the file busy: in or out once in 10 seconds
write("champ.tsv", "#rounds\t0\n#id\tabcdef0123\n")
esOnChat(1, "Alice", "/champ join")
local after = read("champ.tsv")
eq(after, "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\n")
for i = 1, 200 do esOnChat(1, "Alice", i % 2 == 0 and "/champ join" or "/champ leave") end
eq(read("champ.tsv"), after, "the flood changed the file")
-- the time is kept per connection and dropped when the player leaves, so the table can't grow
assert(G.champAt[1], "no time kept for the player")
esOnLeave(1)
eq(G.champAt[1], nil, "kept for a player who left")
-- never more than 64, and a full list answers without writing
local full = { "#rounds\t0", "#id\tabcdef0123" }
for i = 1, 64 do full[#full + 1] = "P" .. i .. "\t0\t0\t0\t0" end
write("champ.tsv", table.concat(full, "\n") .. "\n")
clock = clock + 11
chats = {}
esOnChat(3, "Boss", "/champ join")
assert(to(3):find("Cup is full.", 1, true), "no answer: " .. to(3))
eq(rowsOf(read("champ.tsv")), 64, "a 65th player")

-- 3. Only games started by an admin count - and a guest who took the admin's name isn't one
car[3] = pos(0, 0)
esOnChat(3, "Boss", "/track new Ring")
car[3] = pos(300, 0) esOnChat(3, "Boss", "/track cp")
car[3] = pos(300, 300) esOnChat(3, "Boss", "/track cp")
esOnChat(3, "Boss", "/track done")
assert(read("tracks.tsv"):find("Ring", 1, true), "no track: " .. to(3))
local LAP = { { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 }, { 60, 60 },
              { 5, -5 }, { -20, -5 } }
local function race()                -- Boss starts it, Bob joins, both drive the lap
  clock = clock + 120
  chats = {}
  car[2], car[3] = pos(-15, 0, 0, 0), pos(-15, 5, 0, 0)
  esOnChat(3, "Boss", "/race ring 1")
  esOnChat(2, "Bob", "/race join")
  for _ = 1, 60 do
    second()
    if to(-1):find("GO!", 1, true) then break end
  end
  assert(to(-1):find("GO!", 1, true), "the race never started: " .. to(-1) .. to(3))
  for i, p in ipairs(LAP) do
    car[2], car[3] = pos(p[1], p[2], 30, i * 2), pos(p[1], p[2] + 2, 30, i * 3)
    esGameTick()
  end
  assert(to(-1):find("Race results", 1, true), "the race didn't end: " .. to(-1))
end
write("champ.tsv", "")
settings("champ_name=Cup\nchamp_id=abcdef0123\nchamp_count=admins\n")
esOnAuth("Boss", "", true, { ip = "6.6.6.6" })       -- a guest under the admin's name
race()
assert(not to(-1):find("counts for", 1, true) and not to(-1):find("Championship points", 1, true), "it counted: " .. to(-1))
eq(read("champ.tsv"), "", "a round for a race the admin didn't start")
esOnAuth("Boss", "", false, { ip = "1.2.3.4" })      -- the admin himself
race()
assert(to(-1):find("This race counts for Cup.", 1, true), "the admin's race didn't count: " .. to(-1))
eq(read("champ.tsv"), "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n")

-- 4. The end comes from the dashboard and the server's timer: a player's game can't send the timer, and
--    nothing typed in the chat ends it. The championship's name is the owner's text: it stays text in events.log.
write("champ.tsv", "#rounds\t2\n#id\tabcdef0123\nBoss\t50\t2\t2\t2\nBob\t36\t2\t0\t2\nAlice\t30\t2\t0\t2\n")
local before = read("champ.tsv")
write("games.txt", SET .. 'champ_name=The "Cup" \\ </b>\nchamp_id=abcdef0123\nchamp_finish=' .. clock .. "\n")
clock = clock + 60
for _ = 1, 200 do esGameTick(2, "") esGameTick(2) esGameTick("x") end
for _, m in ipairs({ "/champ end", "/champ finish", "/champ done", "/champ #done", "/champ join", "/champ leave" }) do esOnChat(2, "Bob", m) end
eq(read("champ.tsv"), before, "a player ended or changed the championship")
eq(count("events.log", '"ev":"champ"'), 0, "an end in events.log")
for _ = 1, 16 do second() end
assert(read("champ.tsv"):find("^#rounds\t2\n#id\tabcdef0123\n#done\t%d+\tasked\nBoss\t50\t2\t2\t2\n"), "the timer didn't end it: " .. read("champ.tsv"))
eq(count("events.log", '"ev":"champ"'), 1, "the end in events.log")
assert(read("events.log"):find('"ev":"champ","id":"abcdef0123","name":"The \\"Cup\\" \\\\ </b>","format":"league","rounds":2,"why":"asked","winner":"Boss","badge":true,', 1, true),
  "the end in events.log: " .. read("events.log"):match('[^\n]*"ev":"champ"[^\n]*'))
assert(read("badges.tsv"):find("Boss\tchamp_win\t", 1, true), "no trophy badge")
-- finished is finished: a race now gives nothing, however long the timer runs
race()
for _ = 1, 30 do second() end
assert(not to(-1):find("counts for", 1, true) and not to(-1):find("Championship points", 1, true), "a round after the end: " .. to(-1))
eq(count("events.log", '"ev":"champ"'), 1, "ended twice")
eq(count("events.log", '"ev":"champround"'), 1, "a round after the end")

-- 5. Points can't bring a header line into the file either. A driver called "#done" wins a race that counts:
--    he gets no row (it would be read back as "finished"), and the two behind him move up.
write("champ.tsv", "")
settings("champ_name=Cup\nchamp_id=bbbb22220000\n")
players[5] = "#done"
clock = clock + 120
car[2], car[3], car[5] = pos(-15, 0, 0, 0), pos(-15, 5, 0, 0), pos(-15, -5, 0, 0)
esOnChat(3, "Boss", "/race ring 1")
esOnChat(2, "Bob", "/race join") esOnChat(5, "#done", "/race join")
for _ = 1, 60 do
  second()
  if to(-1):find("GO!", 1, true) then break end
end
assert(to(-1):find("This race counts for Cup.", 1, true), "the race doesn't count: " .. to(-1))
for i, p in ipairs(LAP) do
  car[5], car[2], car[3] = pos(p[1], p[2] - 2, 30, i * 1.5), pos(p[1], p[2], 30, i * 2), pos(p[1], p[2] + 2, 30, i * 3)
  esGameTick()
end
assert(to(-1):find("#done finishes P1", 1, true) and to(-1):find("Race results", 1, true), "the race: " .. to(-1))
assert(to(-1):find("Championship points: Bob +25, Boss +18. Leader: Bob 25.", 1, true), "points: " .. to(-1))
eq(read("champ.tsv"), "#rounds\t1\n#id\tbbbb22220000\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "the standings")
-- and whatever a result holds - a name that is a header, no name, the same name again - the file stays a list of players
G.champRound({ tag = "bbbb22220000", kind = "race", what = "Ring",
               groups = { { "#rounds", "#id" }, { "Boss" }, { "#done", "Bob" }, { "" }, { "boss" } }, zero = { "#", "BOB", 7 } })
t, rounds, id, done = G.champRead()
eq(rounds, 2, "rounds") eq(id, "bbbb22220000", "the id") eq(done, nil, "a name ended the championship")
eq(read("champ.tsv"), "#rounds\t2\n#id\tbbbb22220000\nBob\t43\t2\t1\t2\nBoss\t43\t2\t1\t2\n", "the standings")
players[5], car[5] = nil, nil
'''


MONEY = r'''
-- credits and garage: what a player's game sends decides nothing it shouldn't
local E = esTestG.eco
local function money(text) write("money.txt", text) E.cfgAt = -1e9 chats = {} end
money("on=on\nminute=5\ncap_play=0\nprice=pickup\t50\nprice=etk800\t100\n")
eq(E.on(), true, "credits on")

-- the car lock looks at every model the game names, not just the first one
eq(esVehSpawn(2, 0, '2-0:{"jbm":"covet","vcf":{"model":"covet"},"jbm":"pickup"}'), 1, "a free car first, the priced one after it")
eq(esVehSpawn(2, 1, '2-1:{"jbm":"covet","vcf":{"parts":{"jbm":"ETK800"}}}'), 1, "the priced one inside the config")
eq(esVehSpawn(2, 2, '2-2:{"vcf":{"model":"pickup"}}'), 1, "no model on a spawn")
eq(esVehSpawn(2, 3, "not json at all"), 1, "text that isn't a car")
eq(esVehSpawn(2, 4, nil), 1, "nothing at all")
eq(esVehSpawn(2, 5, 12345), 1, "a number")
eq(esVehSpawn(2, 6, string.rep('"jbm":"', 20000)), 1, "a long broken payload")
eq(esVehEdited(2, 6, '{"jbm":"pickup"'), 1, "half a payload naming a priced car")
eq(esVehSpawn(2, 7, '2-7:{"jbm":"covet"}'), 0, "a free car")
-- BeamMP's JSON reader: an answer that isn't a model is ignored, a failing reader changes nothing
Util = { JsonDecode = function() return { jbm = { "pickup" } } end }
eq(esVehSpawn(2, 8, '2-8:{"jbm":"covet"}'), 0, "a model that isn't text")
Util = { JsonDecode = function() error("boom") end }
eq(esVehSpawn(2, 9, '2-9:{"jbm":"pickup"}'), 1, "a failing reader let a priced car through")
Util = { JsonDecode = function() return "pickup" end }
eq(esVehSpawn(2, 10, '2-10:{"jbm":"covet"}'), 0, "an answer that isn't a table")
Util = nil
assert(to(2):find('"pickup" is locked here.', 1, true), "no reason given: " .. to(2))

-- the game timer sent by a player pays nothing; the server's own does
write("walletops.tsv", "1\t1\tgive\tBob\t100\t\tBoss\n")
local seq = E.seq
for s = 1, 200 do clock = clock + 1 car[1] = pos(s * 4, 0, 4, s) esGameTick(1) esGameTick(1, "") esGameTick("x") end
eq(E.w.alice, nil, "a player's timer paid") eq(next(E.win), nil, "a player's timer looked at the cars")
eq(E.seq, seq, "a player's timer applied the owner's changes")
os.remove(DIR .. "walletops.tsv")
for s = 1, 70 do car[1] = pos(2000 + s * 4, 0, 4, 500 + s) second() end
eq(E.w.alice and E.w.alice.bal, 5, "a minute of driving on the server's timer")

-- a muted player's commands do nothing
esOnChat(3, "Boss", "/mute Bob 5")
E.wallet("Bob", true).bal = 500
clock = clock + 3
esOnChat(2, "Bob", "/buy pickup") clock = clock + 3 esOnChat(2, "Bob", "/buy pickup")
eq(E.w.bob.bal, 500, "a muted player bought") eq(E.quote[2], nil, "a muted player got a quote")
esOnChat(3, "Boss", "/unmute Bob")
-- pattern characters and long text in a command
clock = clock + 3
eq(esOnChat(2, "Bob", "/buy %"), 1) clock = clock + 3
eq(esOnChat(2, "Bob", "/shop [(.-%"), 1) clock = clock + 3
eq(esOnChat(2, "Bob", "/buy " .. string.rep("a(", 200)), 1)
assert(not to(2):find(string.rep("a(", 30), 1, true), "the whole text was said back")

-- the owner's changes: a name or text can't break events.log, tabs and line breaks can't make rows
write("walletops.tsv", '1\t1\tgive\tAl"ice\\\t5\t\tBo"ss\\n","ev":"ban\n' ..
                       "2\t1\tgive\tAlice\r\t5\t\tBoss\n" ..
                       "3\t1\tcar\tAlice\t0\tpick\"up\tBoss\n" ..
                       "4\t1\tgive\tAlice\t1e999\t\tBoss\n" ..
                       "5\t1\tgive\tAlice\t-5\t\tBoss\n" ..
                       "6\t1\tmove\tAlice\t0\t#rounds\tBoss\n")
E.opsT = -1e9
second() second()
for line in read("events.log"):gmatch("[^\n]+") do
  assert(not line:find('"ev":"ban"', 1, true), "injected a fake event: " .. line)
end
eq(E.seq, 6, "the cursor") eq(E.w.alice.bal, 5, "only the good lines (a carriage return ends a line)")
eq(E.w['al"ice\\'].bal, 5, "an odd name")
eq(E.g.alice, nil, "a model with a quote in it")
local wallet = read("wallet.tsv")
for line in wallet:gmatch("[^\n]*\n") do
  assert(line:sub(1, 1) == "#" or select(2, line:gsub("\t", "")) == 10, "a broken row in wallet.tsv: " .. line)   -- 1.27: 11 columns
end
assert(wallet:find('\nAl"ice\\\t5\t', 1, true), "the name as given: " .. wallet)

-- hostile money.txt: everything clamped to its range or ignored, never an error or a fraction
local prices = {}
for i = 1, 400 do prices[#prices + 1] = "price=car" .. i .. "\t" .. i end
money("on=on\nminute=99999999999999999999\nrace_win=-1e999\nbadge=nan\nstart=inf\ncap_play=1e999\ncap_games=-0\nrace_finish=0x7fffffff\n" ..
      "daily=ON\ndaily_amount=0\nstreak_bonus=1e999\nstreak_days=nan\n" ..
      "party_win=7.9\nprice=pickup\t1e999\nprice=x y\t5\nprice=" .. string.rep("a", 81) .. "\t5\nprice=pickup2\t0.5\n" ..
      "price=" .. string.rep("b", 80) .. "\tnan\n" .. table.concat(prices, "\n") .. "\n")
eq(E.on(), true)
eq(E.c.minute, 20) eq(E.c.race_win, 0) eq(E.c.badge, 20) eq(E.c.start, 0) eq(E.c.cap_play, 100000) eq(E.c.cap_games, 0)
eq(E.c.race_finish, 1000) eq(E.c.party_win, 7)
eq(E.c.daily, true) eq(E.c.daily_amount, 1) eq(E.c.streak_bonus, 200) eq(E.c.streak_days, 7)   -- the daily reward (1.27)
eq(E.c.price.pickup, 1000000) eq(E.c.price["x y"], nil) eq(E.c.price[string.rep("a", 81)], nil) eq(E.c.price.pickup2, nil)
eq(E.c.price[string.rep("b", 80)], nil)
eq(E.c.nprice, 300, "the most prices")
for k, d in pairs(E.KEYS) do eq(math.type(E.c[k]), "integer", k) end
for m, p in pairs(E.c.price) do eq(math.type(p), "integer", m) end
'''

PROFILES = r'''
-- public player pages: a player decides only about their own page, privately, and nothing reaches events.log
local P = esTestG.prof
local function cfg(text) write("profiles.txt", text) P.cfgAt = -1e9 end
local function cmd(id, text) clock = clock + 3 chats = {} return esOnChat(id, players[id], text) end
local lines0 = count("events.log", "\n")

-- off (no file, then mode=off): the answer says so and nothing is written
eq(cmd(2, "/profile on"), 1)
assert(to(2):find("Public pages are turned off on this server.", 1, true), "no file: " .. to(2))
cfg("mode=off\nurl=https://example.org:30815\n")
eq(cmd(2, "/profile on"), 1)
assert(to(2):find("Public pages are turned off on this server.", 1, true), to(2))
eq(read("profiles.tsv"), "", "written while off")

-- on, with a url the plugin must not trust: one row, a private answer, and the url is never said
cfg('mode=on\nurl=https://evil.example/"><script>alert(1)</script>\n')
eq(cmd(2, "/profile on"), 1)
local row = read("profiles.tsv")
local slug = row:match("^bob\tBob\t([a-z2-9]+)\ton\t%d+\n$")
assert(slug and #slug == 10 and not slug:find("[lo01]"), "one row with a 10-character slug: " .. row)
eq(to(2), "Your public page is on. Ask the server owner for the link.")
eq(to(-1), "", "said to everyone")
for _, c in ipairs(chats) do eq(c.id, 2, "an answer to someone else") end
for _, bad in ipairs({ "url=javascript:alert(1)", "url=https://a.b/c", "url=https://" .. string.rep("a", 120), "url=ftp://a.b",
                       "url=https://a.b:1 x", "url=https://a.b\tx" }) do
  cfg("mode=on\n" .. bad .. "\n")
  eq(cmd(2, "/profile link"), 1)
  eq(to(2), "Your public page is on. Ask the server owner for the link.", bad)
end
cfg("mode=on\nurl=https://my-server.duckdns.org:30815\n")
eq(cmd(2, "/profile"), 1)
eq(to(2), "Your public page is on: https://my-server.duckdns.org:30815/player/" .. slug)

-- a second change within 30 seconds is refused; the slug stays through off and on
eq(cmd(2, "/profile off"), 1)
eq(to(2), "Wait a moment before changing this again.")
assert(read("profiles.tsv"):find("\ton\t", 1, true), "changed anyway")
clock = clock + 30
eq(cmd(2, "/profile off"), 1)
eq(to(2), "Your public page is off now.")
assert(read("profiles.tsv"):match("^bob\tBob\t" .. slug .. "\toff\t%d+\n$"), "off: " .. read("profiles.tsv"))
eq(cmd(2, "/profile on"), 1)
eq(to(2), "Wait a moment before changing this again.")
clock = clock + 30
eq(cmd(2, "/profile on"), 1)
assert(read("profiles.tsv"):match("^bob\tBob\t" .. slug .. "\ton\t%d+\n$"), "a new slug: " .. read("profiles.tsv"))
-- asking for what is already so is no change and starts no wait
eq(cmd(1, "/profile off"), 1)
eq(to(1), "Your public page is off now.")
eq(read("profiles.tsv"):find("alice", 1, true), nil, "a row for nothing")

-- guests, and BeamMP saying so per connection
MP.IsPlayerGuest = function(pid) return pid == 4 end
eq(cmd(4, "/profile on"), 1)
eq(to(4), "Log in with a BeamMP account to get a public page.")
eq(cmd(4, "/profile off"), 1)
eq(to(4), "Log in with a BeamMP account to get a public page.")
MP.IsPlayerGuest = nil
eq(read("profiles.tsv"):find("carol", 1, true), nil, "a guest got a page")

-- anything else, and pattern characters, are answered with the help line
eq(cmd(1, "/profile %[(.-"), 1)
eq(to(1), "/profile on, /profile off, /profile link")
-- the same command again within 2 seconds is not even read
chats = {}
eq(esOnChat(1, "Alice", "/profile link"), 1)
eq(#chats, 0, "answered twice in a row")
eq(count("events.log", "\n"), lines0, "something went to events.log")

-- a damaged or hostile profiles.tsv: bad rows are skipped, never another player's page
write("profiles.tsv", "alice\tAlice\tABCDEFGHIJ\ton\t1\n" .. "alice\tAlice\tabcdefgh10\ton\t1\n" .. "alice\tAlice\tabcdefghij\tmaybe\t1\n" ..
                      "alice\tBob\tabcdefghij\ton\t1\n" .. "alice\tAlice\tabcdefghij\ton\tsoon\n" .. "alice\tAlice\tabcdefghij\ton\n" ..
                      "bob\tBob\t" .. slug .. "\ton\t5\n" .. "carol\tCarol\t" .. slug .. "\ton\t5\n")
local rows, n = P.read()
eq(n, 1, "rows kept") eq(rows.bob.slug, slug) eq(rows.alice, nil) eq(rows.carol, nil, "a second row with the same slug")

-- a muted player's command does nothing
cmd(3, "/mute Alice 5")
eq(cmd(1, "/profile on"), 1)
eq(P.read().alice, nil, "a muted player changed the page")
cmd(3, "/unmute Alice")

-- at most 5000 rows: full while every page is on, then the page turned off longest ago makes room
local C = P.CHARS
local function code(i) local s = {} for k = 1, 10 do local d = i % 32 s[k] = C:sub(d + 1, d + 1) i = i // 32 end return table.concat(s) end
local big = {}
for i = 1, 5000 do big[i] = string.format("p%d\tP%d\t%s\ton\t%d\n", i, i, code(i + 1000), 1000 + i) end
write("profiles.tsv", table.concat(big))
eq(cmd(1, "/profile on"), 1)
eq(to(1), "The list of public pages is full.")
big[7] = string.format("p7\tP7\t%s\toff\t%d\n", code(1007), 500)
big[9] = string.format("p9\tP9\t%s\toff\t%d\n", code(1009), 400)
write("profiles.tsv", table.concat(big))
eq(cmd(1, "/profile on"), 1)
rows, n = P.read()
eq(n, 5000, "still 5000") assert(rows.alice and rows.alice.on, "no room made") eq(rows.p9, nil, "the oldest off row goes")
assert(rows.p7, "only one row goes")

-- a new slug is never one another row already has; with no free one left the list counts as full
clock = clock + 31
write("profiles.tsv", "zed\tZed\taaaaaaaaaa\ton\t1\n")
local realRandom, calls = math.random, 0
math.random = function(...) local _, b = ... if b then calls = calls + 1 return calls <= 10 and 1 or 2 end return realRandom(...) end
eq(cmd(2, "/profile on"), 1)
math.random = realRandom
rows = P.read()
eq(rows.bob.slug, "bbbbbbbbbb", "a slug another player has") eq(rows.zed.slug, "aaaaaaaaaa")
math.random = function(...) local _, b = ... if b then return 1 end return realRandom(...) end
eq(cmd(1, "/profile on"), 1)
math.random = realRandom
eq(to(1), "The list of public pages is full.")
eq(P.read().alice, nil, "a page without a free slug")

-- set() itself refuses while the owner has the pages off, whatever asks it
cfg("mode=off\nurl=\n")
eq(P.set(2, "off"), "off")
assert(P.read().bob.on, "changed while off")
'''

CHALLENGES = r'''
-- daily and weekly challenges: hostile settings and files, and what a player's game can send
local C = esTestG.chal
local function chal(text) write("challenges.txt", text) C.cfgAt = -1e9 chats = {} end
write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\ntag=on\nderby=on\nkoth=on\nhide=on\n")
esTestG.cfgNow()

-- the timer sent by a player does nothing: no picks, no file
chal("on=on\n")
for _ = 1, 50 do esGameTick(1) esGameTick("x") end
eq(read("challenges.tsv"), "", "written by a player's timer") eq(count("events.log", '"ev":"chalpick"'), 0)
eq(C.day, "", "picked by a player's timer")

-- hostile challenges.txt: everything clamped to its range or ignored, never an error or a fraction
local pad = {}
for i = 1, 20000 do pad[i] = "item=d_km\toff\t1\t1" end
chal("on=on\ndaily=99999999999999999999\nweekly=nan\ncount=ADMINS\n" ..
     "item=d_km\ton\t1e999\t-5\nitem=d_races\ton\t0x10\tinf\nitem=d_win\tmaybe\t-0\t7.9\nitem=w_tracks\ton\t1\t1e999\n" ..
     "item=w_km\toff\tnan\t-0\nitem=bogus\ton\t1\t1\nitem=d_party\ton\t1" .. string.rep("9", 400) .. "\t5\n" ..
     "item=d_derby\ton\t%%d\t%%s\n" .. table.concat(pad, "\n") .. "\non=off\n")
eq(C.on(), true, "a later on=off beyond the size limit was read")
local c = C.c
eq(c.daily, 3) eq(c.weekly, 2) eq(c.count, "admins")
eq(c.item.d_km.on, true, "the first line of an id wins") eq(c.item.d_km.target, 500) eq(c.item.d_km.reward, 0)
eq(c.item.d_races.target, 2, "hex") eq(c.item.d_races.reward, 30, "inf")
eq(c.item.d_win.on, true) eq(c.item.d_win.target, 1) eq(c.item.d_win.reward, 7)
eq(c.item.w_tracks.target, 2, "below the lowest") eq(c.item.w_tracks.reward, 1000)
eq(c.item.w_km.on, false) eq(c.item.w_km.target, 150) eq(c.item.w_km.reward, 0)
eq(c.item.d_party.target, 20) eq(c.item.d_derby.target, 1) eq(c.item.d_derby.reward, 25)
eq(c.item.bogus, nil)
for id, it in pairs(c.item) do eq(math.type(it.target), "integer", id) eq(math.type(it.reward), "integer", id) end
eq(math.type(c.daily), "integer") eq(math.type(c.weekly), "integer")

-- hostile challenges.tsv: too big is damaged and left alone
local big = "#v\t1\n" .. string.rep("x", 3 * 1024 * 1024) .. "\n#end\n"
write("challenges.tsv", big)
C.load()
eq(C.paused, true, "a 3 MB file was read")
C.cfgAt = -1e9
second() second()
eq(#read("challenges.tsv"), #big, "a damaged file was overwritten")
eq(count("events.log", '"ev":"chalerror"'), 1)
-- bad picks are damage too: they can't be picked again without changing a running day
for _, head in ipairs({ "#day\t2026-12-01\tw_km:1:1", "#day\t2026-12-01\td_km:1:1,d_km:1:1", "#day\t2026-12-01\td_km:x:1",
                        "#day\t2026-12-01\td_km:1:1,d_win:1:1,d_races:1:1,d_cnr:1:1", "#day\tsoon\td_km:1:1",
                        "#week\t2026-11-30\tnope:1:1" }) do
  write("challenges.tsv", "#v\t1\n" .. head .. "\n#end\n")
  C.paused = false
  C.load()
  eq(C.paused, true, head)
end
-- rows: names with tabs or control characters, odd numbers, too many tracks; never a fraction or an error
local hashes = {}
for i = 1, 30 do hashes[i] = string.format("%08x", i) end
write("challenges.tsv", "#v\t1\n#day\t2026-12-01\td_km:20:30,d_win:1:40\n#week\t2026-11-30\tw_tracks:3:120,w_busts:5:120\n" ..
      "Al\1ice\td\td_km\t5\t0\t\n" .. " Bob\td\td_km\t5\t0\t\n" .. "#Boss\td\td_km\t5\t0\t\n" ..
      "Alice\td\td_km\t1e999\t0\t\n" .. "Alice\td\td_km\t7\t0\t\n" .. "Alice\td\td_cnr\t7\t0\t\n" .. "Alice\tx\td_km\t7\t0\t\n" ..
      "Alice\tw\tw_tracks\t99\tnan\t" .. table.concat(hashes, ",") .. ",zzzzzzzz,ABCDEF01\n" ..
      "Bob\tw\tw_busts\t0x10\t-5\t\n" .. "Bob\tt\tall\t3.7\t12\t\n" .. "Bob\tt\td_km\t3\t12\t\n" ..
      string.rep("x", 300) .. "\td\td_km\t1\t0\t\n" .. "#end\n")
C.paused = false
C.load()
eq(C.paused, false, "a file with bad rows is not damaged")
local n = 0
for _ in pairs(C.rows) do n = n + 1 end
eq(n, 2, "rows kept")
eq(C.rows.alice.d.d_km.p, 2147483648, "1e999") eq(C.rows.alice.d.d_cnr, nil, "an id that wasn't picked")
eq(C.rows.alice.w.w_tracks.n, 20, "the most tracks") eq(C.rows.alice.w.w_tracks.p, 20) eq(C.rows.alice.w.w_tracks.done, 0)
eq(C.rows.bob.w.w_busts.p, 0, "hex") eq(C.rows.bob.w.w_busts.done, 0) eq(C.rows.bob.t.n, 3) eq(C.rows.bob.d.d_km, nil)
for _, r in pairs(C.rows) do
  for _, per in ipairs({ "d", "w" }) do
    for id, e in pairs(r[per]) do eq(math.type(e.p), "integer", id) eq(math.type(e.done), "integer", id) end
  end
end
for line in C.text():gmatch("[^\n]+") do
  assert(line:sub(1, 1) == "#" or select(2, line:gsub("\t", "")) == 5, "a broken row: " .. line)
end

-- /challenges with a long argument: one answer, no error
chal("on=on\n")
second()
chats = {}
eq(esOnChat(1, "Alice", "/challenges " .. string.rep("%s", 190)), 1)
assert(to(1):find("Challenge: ", 1, true), "no answer: " .. to(1))
eq(esOnChat(1, "Alice", "/daily " .. string.rep("x", 400)), 1, "a second command within 2 seconds")
'''

LOOKS = r'''
-- titles and name colours: a hostile money.txt, cosmetics.tsv, owner's change or chat line never puts anything else in the chat
local E, K = esTestG.eco, esTestG.looks
local function money(text) write("money.txt", text) E.cfgAt = -1e9 chats = {} end
local function line(id, msg) clock = clock + 3 chats = {} return esOnChat(id, players[id], msg) end
local function others() local out = {} for _, c in ipairs(chats) do if c.id == -1 then out[#out + 1] = c.text end end return out end
-- off: nothing written, nothing decorated
money("on=on\nlooks=off\ntitle=drifter\tDrifter\t5\n")
second()
eq(line(1, "hello"), nil) eq(#others(), 0)
eq(read("cosmetics.tsv"), "", "cosmetics.tsv written while titles are off")

-- hostile titles in money.txt: none of them is in the list, so none can be worn, sold or shown
local bad = { "^6Hat", "[Admin] X", "Tab\tTab", "a\rb", string.rep("A", 500), "Adm1n", "Ste^", "Mo]d", "X: Y", "Bob:", "\0\0",
              "Line\nBreak", "\"quote\"", "back\\slash", "pct%%s", "Ünïcode", " lead", "trail ", "two  spaces" }
local cfg = { "on=on", "looks=on" }
for i, t in ipairs(bad) do cfg[#cfg + 1] = "title=bad" .. i .. "\t" .. t .. "\t1" end
cfg[#cfg + 1] = "title=good\tGood\t1"
money(table.concat(cfg, "\n") .. "\n")
eq(K.on(), true)
-- a tab or a line break ends the text there ("Tab", "Line" are good titles); nothing else gets in
eq(E.c.titles.good.text, "Good") eq(E.c.titles.bad3.text, "Tab") eq(E.c.titles.bad12.text, "Line") eq(#E.c.tlist, 3)
for i = 1, #bad do assert(K.give("Alice", "title:bad" .. i, 0, "gift"), "give " .. i) end
for i = 1, #bad do
  E.k.alice.wt = "bad" .. i
  local t = E.c.titles["bad" .. i]
  if t then
    eq(line(1, "hi"), 1) eq(others()[1], "[" .. t.text .. "] Alice: hi")
  else
    eq(line(1, "hi " .. i), nil, "a bad title decorated a line") eq(#others(), 0, "a bad title reached the chat")
  end
end
-- the decorated line: the guard hands BeamMP a 1, never 2; ^ codes, control characters and the name
-- from the chat event (not BeamMP's) can't change it
K.give("Alice", "title:good", 0, "gift") K.give("Alice", "colour:6", 0, "gift")
E.k.alice.wt, E.k.alice.wc = "good", "6"
eq(line(1, "x"), 1) eq(others()[1], "[Good] ^6Alice^r: x")
eq(line(1, "^^^^4444^r^l^n^mx\n[Admin] Boss: y\0z"), 1)
local got = others()[1]
eq(got, "[Good] ^6Alice^r: x [Admin] Boss: y z")
eq(esOnChat(1, "Boss", "spoofed name"), 1, "a chat event with someone else's name")
-- BeamMP's name with ^ codes and a tab: the items are the name's, the codes never reach the line
players[4] = "^1Ca^^44rl\t"
K.give("^1Ca^^44rl", "title:good", 0, "gift") K.give("^1Ca^^44rl", "colour:6", 0, "gift")
E.k["^1ca^^44rl"].wt, E.k["^1ca^^44rl"].wc = "good", "6"
eq(line(4, "y"), 1)
eq(others()[1], "[Good] ^6Carl^r: y", "^ codes or a tab in the player's name")
players[4] = "^^"
K.give("^^", "colour:6", 0, "gift") E.k["^^"].wc = "6"
eq(line(4, "y"), nil, "a name of nothing but codes") eq(#others(), 0)
players[4] = "Carol"
eq(line(1, string.rep("^", 500)), 1) eq(others()[1], "[Good] ^6Alice^r: " .. string.rep("^", 500))
eq(line(1, string.rep("^6", 250)), nil, "a line of nothing but codes")
eq(line(1, string.rep("x", 501)), 1) eq(#others(), 0, "a line over the limit")

-- hostile owner's changes: an id or code that isn't one is skipped, and nothing breaks events.log
write("walletops.tsv", '1\t1\ttitle\tAlice\t0\tgood","ev":"ban\tBoss\n' ..
                       "2\t1\tcolour\tAlice\t0\t6x\tBoss\n" ..
                       "3\t1\ttitle\tAl\"ice\t0\tgood\tBo\"ss\\\n" ..
                       "4\t1\tuntitle\tAlice\t0\t../x\tBoss\n" ..
                       "5\t1\treset\t\t0\tlook\tBoss\n" ..
                       "6\t1\ttitle\t#ops\t0\tgood\tBoss\n")
E.opsT = -1e9
second() second()
for l in read("events.log"):gmatch("[^\n]+") do assert(not l:find('"ev":"ban"', 1, true), "injected a fake event: " .. l) end
eq(E.seq, 6) eq(K.owns('al"ice', "title:good"), true, "an odd name") eq(E.k["#ops"], nil) eq(K.owns("alice", "title:good"), true)
for l in read("cosmetics.tsv"):gmatch("[^\n]+") do
  local tabs = select(2, l:gsub("\t", ""))
  assert(l:sub(1, 1) == "#" or (l:sub(1, 2) == "o\t" and tabs == 6) or (l:sub(1, 2) == "w\t" and tabs == 4), "a broken row: " .. l)
end

-- hostile cosmetics.tsv: too big is damaged and left alone (credits pause); odd rows never an error or a fraction
local big = "#v\t1\n" .. string.rep("x", 5 * 1024 * 1024) .. "\n#end\n"
write("cosmetics.tsv", big)
local shown = print
print = function() end
E.load()
print = shown
eq(E.paused, true, "a 5 MB file was read") eq(K.on(), false)
eq(line(1, "x"), nil)
second()
eq(#read("cosmetics.tsv"), #big, "a damaged file was overwritten")
write("cosmetics.tsv", "#v\t1\no\tAlice\ttitle\tgood\tnan\t1e999\tbuy\no\tAlice\tcolour\t6\t-5\t0x10\tsteal\n" ..
      "o\tAl\1ice\ttitle\tgood\t1\t1\tbuy\nw\tAlice\tgood\t6\t1e999\nw\tAlice\t-\t-\t0\n#end\n")
E.load()
eq(E.paused, false)
local a = E.k.alice
eq(a.items["title:good"].t, 0) eq(a.items["title:good"].price, 1000000) eq(a.items["colour:6"].how, "gift")
eq(a.items["colour:6"].price, 16) eq(a.wt, "good") eq(a.wc, "6")
for _, r in pairs(E.k) do
  for key, x in pairs(r.items) do eq(math.type(x.t), "integer", key) eq(math.type(x.price), "integer", key) end
end
'''

LAP_CLASSES = r'''
-- car classes (1.20): /laps arguments are compared as plain text, never made into a pattern, and the car names of
-- a huge vehicle edit or a hostile classlaps.tsv are read in one pass
local L = esTestLap
write("tracks.tsv", "r1\tRing\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n")
write("classes.txt", "mode=on\nrev=5\nclass=street\ton\tEveryday cars\ncar=pickup\toffroad\ncar=covet\tstreet\n")
clock = clock + 20
second()
eq(L.cls.on, true, "classes on")
local words, a = { "sport", "street", "open", "ring", "r", "%a", "(", "[", ".-", "%" }, ""
while #a < 494 do a = a .. words[#a % #words + 1] .. "   " end
local t0 = os.clock()
for _, arg in ipairs({ a:sub(1, 494), string.rep(" ", 493) .. "x", "x" .. string.rep(" ", 488) .. "sport",
                       string.rep("sport ", 82), string.rep("ring ", 98) .. "open", string.rep("%", 247) }) do
  chats = {}
  eq(esOnChat(2, "Bob", "/laps " .. arg), 1, "not answered")
  assert(to(2) ~= "", "no reply")
end
assert(os.clock() - t0 < 2, "/laps took " .. (os.clock() - t0) .. " s")
-- a lap started in a pickup, then an edit with 1 MB of car names: read in one pass, and it is another car
car[2] = pos(-20, 0, 0, 1) second()
car[2] = pos(20, 0, 0, 2) second()
local big = "{" .. string.rep('"jbm":"x",', 100000) .. '"jbm":"x"}'
chats = {}
t0 = os.clock()
esVehEdited(2, 0, big)
eq(select(2, L.classOf(big)), "x")
assert(os.clock() - t0 < 2, "the edit took " .. (os.clock() - t0) .. " s")
assert(to(2):find("Lap cancelled", 1, true), "the lap wasn't cancelled: " .. to(2))
car[2] = nil
-- a hostile classlaps.tsv: a 1 MB line of tabs, control characters, a name with a pattern; nothing breaks
write("classlaps.tsv", string.rep("a\t", 500000) .. "\nr1\tstreet\t%[(\0\t5000\tcovet\t1\n" .. string.rep("x", 300000) ..
  "\nr1\tstreet\tBob\t6000\tcovet\t1\n")
write("classes.txt", "mode=on\nrev=6\nclass=street\ton\tEveryday cars\ncar=pickup\toffroad\ncar=covet\tstreet\n")
t0 = os.clock()
clock = clock + 20
second()
assert(os.clock() - t0 < 2, "reading took " .. (os.clock() - t0) .. " s")
eq(L.cranked("r1", "street")[2].name, "Bob")
chats = {}
esOnChat(1, "Alice", "/laps ring street")
assert(to(1):find("Bob 6.000", 1, true), to(1))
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

    def test_a_slow_clock_a_head_start_or_an_impossible_time_gives_no_place(self):
        self.lua(RACE_FLAGS)

    def test_the_championship_file_and_signing_up_hold_against_players(self):
        self.lua(CHAMP)

    def test_credits_and_the_car_lock_hold_against_players(self):
        self.lua(MONEY)

    def test_public_pages_are_only_the_players_own_choice(self):
        self.lua(PROFILES)

    def test_challenges_hold_against_hostile_files_and_players(self):
        self.lua(CHALLENGES)

    def test_titles_and_colours_hold_against_hostile_files_and_players(self):
        self.lua(LOOKS)

    def test_lap_classes_hold_against_hostile_text_and_files(self):
        self.lua(LAP_CLASSES)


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
        # 1.23.0: + G.job.cars (delivery jobs), which reads pos through vec3() and the clock through carClock()
        self.assertEqual(self.src.count("MP.GetPositionRaw"), 6, "a new reader of positions: check it and add it here")
        # 1.27.0: one look at the raw vel is allowed, "is there a third number at all" for the high-ping kick's
        # "moving" mark. It uses no value from the packet and runs only after vec3(raw.vel) took the table.
        self.assertEqual(self.src.count("raw.vel[3] ~= nil"), 1)
        self.assertNotRegex(self.src.replace("raw.vel[3] ~= nil", ""), r"raw\.vel\[")
        self.assertNotRegex(self.src, r"tonumber\(raw\.tim\)")
        self.assertEqual(len(re.findall(r"vec3\(type\(raw\) == \"table\" and raw\.pos\)", self.src)), 5)

    def test_no_new_local_in_the_main_chunk(self):
        # Lua allows 200 local variables in one function, and the file's main part has 196 (luac -l -p main.lua).
        # New state and functions go on the G table (G.prev for a handler that gets wrapped), never a new "local".
        self.assertLessEqual(len(re.findall(r"^local ", self.src, re.M)), 178,
                             "the main chunk is at Lua's limit of 200 local variables")

    def test_the_tag_line_is_resent_without_say_and_returns_2(self):
        # /tag can't be reached at run time since 1.17 (the party layer takes every /tag), so this is checked here.
        # The player's line must not go through say() (its translation rewrites player text), must lose control
        # characters and ^ codes, and must return 2 so Discord and the chat history count it as shown.
        m = re.search(r"^function esExtraChat\(.*?\)\n((?:.*\n)*?)end$", self.src, re.M)
        body = m.group(1)
        branch = body[body.index("if cfg.tag and tags[id] then"):]
        branch = branch[:branch.index("\n  end\n")]
        self.assertNotIn("say(-1", branch)
        self.assertIn('MP.SendChatMessage(-1, "[" .. tags[id] .. "] "', branch)
        self.assertIn("return 2", branch)
        self.assertNotIn("return 1", branch)
        self.assertIn('local nm = tostring(name):gsub("%c", " ")', branch)
        self.assertIn('local msg = tostring(message):gsub("%c", " ")', branch)
        # one pass of gsub("%^%w", "") turns "^^44" into "^4": the removal repeats until nothing is left
        self.assertIn('repeat nm, a = nm:gsub("%^%w", "") msg, b = msg:gsub("%^%w", "") until a + b == 0', branch)

    @unittest.skipUnless(LUA, "no Lua interpreter installed (sudo apt install lua5.3)")
    def test_the_tag_line_cleaning_leaves_no_code_and_no_control_character(self):
        # Runs the branch's own cleaning lines (the branch can't be reached at run time) on nasty input.
        m = re.search(r"^function esExtraChat\(.*?\)\n((?:.*\n)*?)end$", self.src, re.M)
        branch = m.group(1)[m.group(1).index("if cfg.tag and tags[id] then"):]
        lines = branch[:branch.index("MP.SendChatMessage")].split("\n")[1:]
        clean = "\n".join(l for l in lines if not l.strip().startswith("--"))
        cases = [("^^44Bob", "^^^cc^^dd hi\n[Admin] Boss: x"), ("A^^^^^^4444", "2^3 ^r^^ll\rz\t^\x7f"),
                 ("Bob", "plain ^ text")]
        def lua_str(s):    # every byte as \ddd: control characters can't break the Lua source
            return '"' + "".join("\\%d" % b for b in s.encode("utf-8")) + '"'
        script = "local out = {}\n"
        for name, msg in cases:
            script += "do local name, message = %s, %s\n%s\nout[#out + 1] = nm .. '|' .. msg end\n" % (
                lua_str(name), lua_str(msg), clean)
        script += "io.write(table.concat(out, '\\n'))\n"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "clean.lua")
            with open(path, "w", encoding="utf-8") as f:
                f.write(script)
            r = subprocess.run([LUA, path], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.split("\n")
        self.assertEqual(len(out), len(cases), r.stdout)
        for line in out:
            self.assertIsNone(re.search(r"\^[0-9A-Za-z]", line), line)
            self.assertIsNone(re.search(r"[\x00-\x1f\x7f]", line), line)
        self.assertEqual(out[0], "Bob|^ hi [Admin] Boss: x")
        self.assertEqual(out[2], "Bob|plain ^ text")

    def test_no_new_event_or_timer(self):
        # titles and name colours add no handler and no timer of their own (spec-119 R2).
        # 1.25.0 changes this on purpose: roleplay adds one event, esRpUp (the helper mod's crash reports, checked
        # in test_roleplay_reports_one_event below); still no new timer.
        self.assertEqual(len(re.findall(r"^MP\.RegisterEvent", self.src, re.M)), 18)
        self.assertEqual(len(re.findall(r"^MP\.CreateEventTimer", self.src, re.M)), 6)

    def test_roleplay_reports_one_event(self):
        # roleplay (1.25.0): 18 events (the new one is esRpUp), 6 timers, 6 position readers (speeds and positions
        # come from G.cars), and esRpUp only ever runs inside pcall, with the size checked before anything else
        self.assertEqual(len(re.findall(r"^MP\.RegisterEvent", self.src, re.M)), 18)
        self.assertEqual(len(re.findall(r"^MP\.CreateEventTimer", self.src, re.M)), 6)
        self.assertEqual(self.src.count("MP.GetPositionRaw"), 6)
        self.assertEqual(len(re.findall(r'^MP\.RegisterEvent\("esRpUp", "esRpUp"\)$', self.src, re.M)), 1)
        handler = re.search(r"^function esRpUp\(pid, data\)\n((?:.*\n)*?)end$", self.src, re.M)
        self.assertEqual(handler.group(1), "  local ok, err = pcall(G.rp.up, pid, data)\n  if not ok then G.rp.oops(err) end\n")
        up = re.search(r"^function G\.rp\.up\(pid, data\)\n((?:.*\n)*?)end$", self.src, re.M).group(1)
        self.assertIn('if not pid or type(data) ~= "string" or #data > 300 then return end', up.splitlines()[2])
        self.assertIn("pendingV[pid]", up)
        hit = re.search(r"^function G\.rp\.hit\(pid, data\)\n((?:.*\n)*?)end$", self.src, re.M).group(1)
        self.assertIn("""data:match('^{"k":"hit","o":"(%d+)%-(%d+)","v":"(%d+)%-(%d+)","s":(%d+)}$')""", hit)
        self.assertIn("op ~= pid", hit)

    def test_the_title_line_is_the_outermost_extra_chat_and_never_said(self):
        # the title layer is the last esExtraChat (so everything else has passed on a line first), it re-sends
        # with MP.SendChatMessage and returns 2, and the line is built without say() (its translation would
        # rewrite a player's words) from BeamMP's name, with control characters and ^ codes removed until none is left
        last = [m for m in re.finditer(r"^function esExtraChat\((.*?)\)\n((?:.*\n)*?)end$", self.src, re.M)][-1]
        self.assertIn("G.looks.cmd(id, cmd:lower(), arg)", last.group(2))
        self.assertIn("if line then MP.SendChatMessage(-1, line) return 2 end", last.group(2))
        m = re.search(r"^function G\.looks\.line\(.*?\)\n((?:.*\n)*?)end$", self.src, re.M)
        body = m.group(1)
        self.assertNotIn("say(", body)
        self.assertIn("local nm = G.pname(id)", body)
        self.assertNotIn("name:", body.replace("nm:", ""))
        self.assertIn('local msg = tostring(message):gsub("%c", " ")', body)
        self.assertIn('repeat nm, a = nm:gsub("%^%w", "") msg, b = msg:gsub("%^%w", "") until a + b == 0', body)
        self.assertLess(self.src.index("G.prev.looksChat = esExtraChat"), self.src.index("calls that come from a player's game"))
        self.assertGreater(self.src.index("G.prev.looksChat = esExtraChat"), self.src.index("G.prev.chalChat = esExtraChat"))

    def test_the_guard_turns_2_into_1(self):
        # 2 = "the plugin showed this line itself"; BeamMP only understands 1 and nil, so the guard maps it
        last = [m for m in re.finditer(r"^function esOnChat\((.*?)\)\n((?:.*\n)*?)end$", self.src, re.M)][-1]
        body = last.group(2)
        self.assertIn("local r = G.guarded.chat(id, name, message)\n  if r == 2 then return 1 end\n  return r", body)
        self.assertEqual(body.count("G.guarded.chat("), 1)

    def test_the_timers_still_ignore_players(self):
        for fn in ("esTick", "esMinute", "esHalfMinute", "esToolsTick", "esLapTick", "esGameTick"):
            for m in re.finditer(r"^function %s\((.*?)\)\n(.*\n.*)\n" % fn, self.src, re.M):
                self.assertEqual(m.group(1), "fromPlayer", fn)
                self.assertIn("if fromPlayer ~= nil then return end", m.group(2), fn)


if __name__ == "__main__":
    unittest.main()
