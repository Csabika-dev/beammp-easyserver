"""Security test 1.23.0, the game plugin (dashboard/EasyServerStats/main.lua): what a player types or what a
changed game sends.

- Vehicle rules read the car the way the game does: the "jbm" at the top of the packet, not the first one in the
  text. A packet that can't be read for certain is not allowed where a rule about cars is on.
- A mute, the anti-spam and the "are you a bot" check come before every command, not only before chat.
- The reason of a /votekick or a /report and the name of a new track go through the chat filter, the kick words
  and the cleaning like a chat line.
- Line separators and control characters never reach the files the dashboard reads, and a Ctrl-Z byte in a file
  from the dashboard doesn't end the file for the plugin.
- A number that is huge, negative or not a number answers with a plain line and changes nothing.

Runs like tests/test_sec_plugin.py: one new Lua with a fake BeamMP server for every test."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import unittest

import test_sec_plugin as P

# ------------------------------------------------------------------------------------------------ vehicle rules
CAR_RULES = r'''
local function rules(text) write("vehicles.txt", text) clock = clock + 11 chats = {} end
local function both(data, want, why)
  eq(esVehSpawn(2, 0, data), want, "spawn: " .. why)
  eq(esVehEdited(2, 0, data), want, "edit: " .. why)
end

-- 1. Pigeons are blocked here. The game drives the "jbm" at the top of the packet, wherever else the word is.
rules("on=on\nexempt=on\nblock=pigeon\ttoo slow\n")
both('2-0:{"vcf":{"jbm":"covet"},"jbm":"pigeon"}', 1, "a free car inside the config, the blocked one after it")
both('2-0:{"a":[{"jbm":"covet"}],"jbm":"pigeon","pos":[0,0,0]}', 1, "a free car inside a list")
both('2-0:{"jbm":"covet","jbm":"pigeon"}', 1, "the key twice, the blocked car last")
both('2-0:{"jbm":"pigeon","jbm":"covet"}', 1, "the key twice, the blocked car first")
both('2-0:{"\\u006abm":"pigeon"}', 1, "the key written with an escape")
both('2-0:{"jbm":"covet","\\u006a\\u0062\\u006d":"pigeon"}', 1, "the key again, written with escapes")
both('2-0:{"jbm":"p\\u0069geon"}', 1, "the name written with an escape")
both('2-0:{"jbm":"PiGeOn","vcf":{}}', 1, "upper and lower case")
both('USER:x{"jbm":"covet"}:2-0:{"jbm":"pigeon"}', 1, "a second JSON text in front")
assert(to(2):find('"pigeon" isn\'t allowed on this server (too slow).', 1, true), "no reason given: " .. to(2))
-- what can't be read for certain isn't allowed while a rule about cars is on
chats = {}
both('2-0:{"jbm":"covet"', 1, "half a packet")
both('2-0:{"jbm":"covet"} {"jbm":"pigeon"}', 1, "two JSON texts")
both('2-0:{"jbm":"covet",}', 1, "a comma too many")
both('2-0:{"jbm":["pigeon"]}', 1, "a model that isn't text")
both('2-0:{"jbm":"../pigeon"}', 1, "a model that is a path")
both('2-0:{"jbm":"pigeon\\u0000"}', 1, "a model with a NUL")
both('2-0:{"jbm":""}', 1, "an empty model")
both("garbage", 1, "no JSON at all")
both(nil, 1, "nothing")
assert(to(2):find("This car can't be used here - the server couldn't tell which car it is.", 1, true), "no reason given: " .. to(2))
assert(read("events.log"):find('"ev":"vehblock","name":"Bob","jbm":"?","why":"the server couldn\'t tell which car it is"', 1, true),
  "not in events.log")
eq(esVehSpawn(2, 0, '2-0:{"vcf":{"parts":{}}}'), 1, "a spawn that names no car")
-- honest packets are as before: the car's name somewhere inside is not the car, and an edit needn't name one
both('2-0:{"jbm":"covet","vcf":{"model":"covet","parts":{"a":[1,2,{"jbm":"pigeon"}],"c":-1.5e+3,"d":true,"e":null,"f":"x\\"y\\\\"}},"pos":[0,0,0]}', 0,
  "a normal car")
both('USER:Bob:2-1:{"jbm" : "etk800" , "vcf" : { } }', 0, "spaces, role and name in front")
eq(esVehEdited(2, 0, '2-0:{"vcf":{"parts":{"x":"y"}}}'), 0, "an edit that names no car")
-- admins are exempt, from this too
eq(esVehSpawn(3, 0, '3-0:{"vcf":{"jbm":"covet"},"jbm":"pigeon"}'), 0, "an admin")
eq(esVehSpawn(3, 1, "garbage"), 0, "an admin, no JSON")

-- 2. Only the listed cars: every "jbm" at the top has to be one of them
rules("on=on\nonly=on\nallow=covet\nallow=pickup\n")
both('2-0:{"jbm":"covet","jbm":"etk800"}', 1, "an allowed car, then one that isn't")
both('2-0:{"\\u006abm":"etk800","jbm":"covet"}', 1, "one that isn't behind an escaped key")
both('2-0:{"vcf":{"jbm":"covet"},"jbm":"etk800"}', 1, "an allowed car inside the config")
both('2-0:{"jbm":"covet"', 1, "half a packet")
both('2-0:{"jbm":"covet","vcf":{"jbm":"etk800"}}', 0, "an allowed car")
both('2-0:{"jbm":"covet","jbm":"pickup"}', 0, "two allowed cars")

-- 3. No rule about cars: nothing is refused for being unreadable, and the list of cars used here gets the real one
rules("on=on\ncooldown=0\n")
both("garbage", 0, "no JSON, no rule")
both('2-0:{"jbm":"covet"', 0, "half a packet, no rule")
rules("on=off\nblock=pigeon\n")
both('2-0:{"jbm":"pigeon"}', 0, "the rules are off")
esVehSpawn(2, 0, '2-0:{"vcf":{"jbm":"covet"},"jbm":"etk800"}')
local last
for line in read("events.log"):gmatch("[^\n]+") do if line:find('"ev":"spawn"', 1, true) then last = line end end
assert(last and last:find('"name":"Bob","jbm":"etk800"', 1, true), "the spawn in events.log: " .. tostring(last))

-- 4. The car lock (credits) reads the same way, with or without BeamMP's own JSON reader
write("money.txt", "on=on\nminute=5\ncap_play=0\nprice=pickup\t50\n")
esTestG.eco.cfgAt = -1e9
both('2-0:{"\\u006abm":"pickup"}', 1, "a priced car behind an escaped key")
both('2-0:{"jbm":"p\\u0069ckup"}', 1, "a priced car with an escaped name")
both('2-0:{"jbm":"covet","\\u006abm":"pickup"}', 1, "a free car first, the priced one behind an escaped key")
eq(esVehSpawn(2, 0, '2-0:{"jbm":"covet","vcf":{}}'), 0, "a free car")
eq(esVehEdited(2, 0, '2-0:{"vcf":{"parts":{}}}'), 0, "an edit that names no car")
'''

# -------------------------------------------------------------------------- the checks before every command
COMMANDS = r'''
write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=on\ndrift=on\n")
write("money.txt", "on=on\nminute=5\nprice=pickup\t50\n")
esTestG.eco.cfgAt = -1e9
clock = clock + 60
-- every kind of command: games, party games, laps, traps, reports and votes, credits, looks, the extras
local CMDS = { "/cnr", "/cnr start", "/cnr join", "/tag", "/tag start", "/derby start 5", "/koth start", "/hide start",
  "/infection", "/race", "/race ring 3", "/race join", "/laps", "/laps ring", "/track", "/track list", "/class", "/trap",
  "/traps", "/badges", "/season", "/champ", "/drift", "/top", "/report Carol ramming", "/votekick Carol ramming",
  "/yes", "/no", "/buy pickup", "/balance", "/garage", "/pay Carol 5", "/help", "/rules", "/vote 1", "/countdown",
  "/title", "/color", "/job", "/challenges", "/week", "/profile", "/afk", "/whatever" }
local function quiet(id, name, why, want)
  for _, c in ipairs(CMDS) do
    chats = {}
    local log = read("events.log")
    eq(esOnChat(id, name, c), 1, why .. ": " .. c)
    eq(#chats, 1, why .. ": " .. c .. " answered " .. to(id) .. to(-1) .. to(3))
    assert(chats[1].id == id and chats[1].text:find(want, 1, true), why .. ": " .. c .. " answered " .. chats[1].text)
    eq(read("events.log"), log, why .. ": " .. c .. " wrote an event")
    clock = clock + 1
  end
end

-- 1. A muted player: every command answers with the mute, and nothing else happens
esOnChat(3, "Boss", "/mute Bob 600")
quiet(2, "Bob", "muted", "You are muted for ")
-- the line still reaches the chat history, as a hidden one; a command as a command
local n = count("chat.log", "\n")
esOnChat(2, "Bob", "let me talk")
esOnChat(2, "Bob", "/cnr start")
eq(count("chat.log", "\n"), n + 2, "a muted player's lines in the chat history")
assert(read("chat.log"):find('"name":"Bob","msg":"let me talk","hid":1}', 1, true), "the muted line isn't hidden: " .. read("chat.log"))
assert(read("chat.log"):find('"name":"Bob","msg":"/cnr start"}', 1, true), "the muted command: " .. read("chat.log"))
esOnChat(3, "Boss", "/unmute Bob")
chats = {}
esOnChat(2, "Bob", "/drift")
assert(to(2):find("No drift scores", 1, true), "a command after the mute: " .. to(2))

-- 2. A player who hasn't passed the "are you a bot" check: every command asks for the code
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=on\nverify=on\nchatlog=on\n")
clock = clock + 11
players[5] = "Dave"
esOnJoin(5)
chats = {}
esOnChat(5, "Dave", "/laps")
local code = to(5):match("/verify (%d+)")
assert(code, "no code asked for: " .. to(5))
quiet(5, "Dave", "not checked", "/verify " .. code)
-- a drift sent by that player's game counts as little as his commands
local bx, bt = 0, 100
for _ = 1, 20 do bx, bt = bx + 30, bt + 1 car[5] = pos(bx, -2000, 30, bt) second() end
clock = clock + 3
esDrift(5, '{"s":500,"t":5.5}')
eq(read("drift.tsv"), "", "a drift before the check")
chats = {}
esOnChat(5, "Dave", "/verify " .. code)
assert(to(5):find("you're verified", 1, true), "the code wasn't taken: " .. to(5))
for _ = 1, 20 do bx, bt = bx + 30, bt + 1 car[5] = pos(bx, -2000, 30, bt) second() end
clock = clock + 3
esDrift(5, '{"s":500,"t":5.5}')
assert(read("drift.tsv"):find("Dave\t500\t", 1, true), "a drift after the check: " .. read("drift.tsv"))
players[5], car[5] = nil, nil

-- 3. Commands count for the anti-spam like chat does
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=on\nspam_limit=4\nantibot=off\nchatlog=on\n")
clock = clock + 11
chats = {}
for _ = 1, 4 do eq(esOnChat(4, "Carol", "/laps"), 1) end
assert(not to(4):find("Slow down", 1, true), "4 commands in 10 seconds: " .. to(4))
chats = {}
eq(esOnChat(4, "Carol", "/cnr start"), 1)
eq(to(4), "Slow down - you're muted for 2 minutes for spamming.", "the 5th command in 10 seconds")
eq(to(-1), "", "the 5th command still ran")
assert(read("events.log"):find('"ev":"mute","name":"Carol","by":"anti-spam","minutes":2', 1, true), "the mute in events.log")
chats = {}
esOnChat(4, "Carol", "/track")
assert(to(4):find("You are muted for ", 1, true), "muted by the anti-spam, and /track answered: " .. to(4))
-- the admin isn't counted
chats = {}
for _ = 1, 12 do esOnChat(3, "Boss", "/laps") end
assert(not to(3):find("Slow down", 1, true), "the admin was muted: " .. to(3))

-- 4. A command asks for the newest files at most every 2 seconds, however often it is typed
write("moderation.txt", "admins=Boss\nspam=off\nantibot=off\n")
clock = clock + 11
local opens, open = 0, io.open
io.open = function(path, mode)
  if tostring(path):find("laps.txt", 1, true) and not tostring(mode or "r"):find("[wa]") then opens = opens + 1 end
  return open(path, mode)
end
for i = 1, 200 do esOnChat(2, "Bob", ({ "/laps", "/track", "/class", "/race" })[i % 4 + 1]) end
io.open = open
assert(opens <= 2, "laps.txt was read " .. opens .. " times for 200 commands in one second")
-- ...and a change is still there for the next command 2 seconds later
write("laps.txt", "mode=off\n")
clock = clock + 2
chats = {}
esOnChat(2, "Bob", "/laps")
assert(to(2):find("off", 1, true), "the new setting wasn't read: " .. to(2))
'''

# -------------------------------------------------------- what a player writes for others: reasons and names
REASONS = r'''
local dropWhy = {}
MP.DropPlayer = function(id, why) dropped[#dropped + 1] = id dropWhy[#dropWhy + 1] = tostring(why) end
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nkickwords=slurword\nspam=off\nantibot=off\nreport=on\nvotekick=on\nvotekick_min=3\nchatlog=on\n")
clock = clock + 11
local SEP = "\226\128\168"            -- U+2028
local function lines(name)
  local out = {}
  for line in read(name):gmatch("[^\n]+") do out[#out + 1] = line end
  return out
end
local function clean(text, what)
  assert(not text:find("[%c]") and not text:find("\226\128[\168\169]") and not text:find("\194\133") and not text:find("%^%w"),
    what .. " isn't clean: " .. text)
end

-- 1. /report: the admin reads the reason in the game and on the dashboard
chats = {}
eq(esOnChat(1, "Alice", "/report Bob he is a badword"), 1)
eq(to(1), "Your message was blocked by the chat filter.", "a filtered word in a report")
eq(to(3), "", "the admin got it")
eq(count("events.log", '"ev":"report"'), 0, "a filtered report in events.log")
chats = {}
eq(esOnChat(1, "Alice", "/report Bob ba^1dword"), 1)
eq(to(1), "Your message was blocked by the chat filter.", "a filtered word with a colour code in it")
eq(to(3), "")
chats = {}
eq(esOnChat(1, "Alice", "/report Bob ^1ramming" .. SEP .. "[Admin] Boss:\tBob is banned\r\n^^44x\194\133y\226\128\169z"), 1)
eq(to(3), "[Report] Alice reported Bob: ramming [Admin] Boss: Bob is banned  x y z", "what the admin reads")
clean(to(3), "the report in the game")
local ev = lines("events.log")
assert(ev[#ev]:find('"ev":"report","name":"Alice","target":"Bob","reason":"ramming [Admin] Boss: Bob is banned  x y z"}', 1, true),
  "the report in events.log: " .. ev[#ev])
-- a kick word in a reason is a kick word
chats, dropped = {}, {}
clock = clock + 120
eq(esOnChat(4, "Carol", "/report Bob slurword"), 1)
eq(dropped[1], 4, "a kick word in a report")
eq(to(3), "", "the admin got the kick word")
assert(to(-1):find("Carol was kicked for using a banned word.", 1, true), to(-1))

-- 2. /votekick: everyone reads the reason, as a line from the server (votes are for when no admin is online)
players[3], players[5] = nil, "Dave"
clock = clock + 700                  -- past the ten minutes the blocked reports above count for
chats, dropped = {}, {}
eq(esOnChat(1, "Alice", "/votekick Bob you BADWORD"), 1)
eq(to(1), "Your message was blocked by the chat filter.", "a filtered word in a vote")
eq(to(-1), "", "the vote started")
eq(count("events.log", '"ev":"votekick"'), 0, "a filtered vote in events.log")
eq(esOnChat(4, "Carol", "/votekick Bob total slurword"), 1)
eq(dropped[1], 4, "a kick word in a vote")
assert(not to(-1):find("started a vote", 1, true), "the vote started: " .. to(-1))
chats, dropped = {}, {}
eq(esOnChat(1, "Alice", "/votekick Bob ^1ramming\n[Admin] Boss: everyone type /yes" .. SEP .. "^r^^44now"), 1)
assert(to(-1):find("Alice started a vote to kick Bob (ramming [Admin] Boss: everyone type /yes now). Type /yes to agree", 1, true),
  "the vote: " .. to(-1) .. to(1))
clean(to(-1), "the vote's line")
ev = lines("events.log")
assert(ev[#ev]:find('"ev":"votekick","name":"Bob","by":"Alice","reason":"ramming [Admin] Boss: everyone type /yes now"}', 1, true),
  "the vote in events.log: " .. ev[#ev])
esOnChat(5, "Dave", "/yes") esOnChat(4, "Carol", "/yes")
eq(dropped[#dropped], 2, "the vote didn't pass")
eq(dropWhy[#dropWhy], "Kicked by a player vote for 10 minutes: ramming [Admin] Boss: everyone type /yes now", "what the kicked player reads")
-- three blocked reasons in ten minutes are a mute, like three blocked chat lines
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=off\nreport=on\nvotekick=on\nvotekick_min=3\nchatlog=on\n")
clock = clock + 400
chats = {}
esOnChat(5, "Dave", "/votekick Carol badword")
esOnChat(5, "Dave", "/report Carol badword")
esOnChat(5, "Dave", "/votekick Carol badword again")
assert(to(5):find("Your message was blocked. You're muted for 5 minutes.", 1, true), "no mute after three: " .. to(5))
chats = {}
esOnChat(5, "Dave", "/votekick Carol ramming")
assert(to(5):find("You are muted for ", 1, true) and to(-1) == "", "a vote from a muted player: " .. to(5) .. to(-1))
players[3], players[5] = "Boss", nil

-- 3. The name of a new track or speed trap is told to everyone and kept in the dashboard's files
car[3] = pos(0, 0)
chats = {}
eq(esOnChat(3, "Boss", "/track new badword"), 1)
eq(to(3), "Your message was blocked by the chat filter.", "a filtered word as a track's name")
chats = {}
esOnChat(3, "Boss", "/track new ^1Red" .. SEP .. "Ring\194\133^^44!")
assert(to(3):find("Start line set for Red Ring !.", 1, true), "the track's name: " .. to(3))
car[3] = pos(300, 0) esOnChat(3, "Boss", "/track cp")
car[3] = pos(300, 300) esOnChat(3, "Boss", "/track cp")
esOnChat(3, "Boss", "/track done")
assert(read("tracks.tsv"):find("\tRed Ring !\t", 1, true), "the track in tracks.tsv: " .. read("tracks.tsv"))
car[3] = pos(1000, 0)
chats = {}
eq(esOnChat(3, "Boss", "/trap new bad^4word"), 1)
eq(to(-1), "", "a filtered word as a trap's name")
chats = {}
esOnChat(3, "Boss", "/trap new ^2Long" .. SEP .. "Straight")
assert(to(-1):find("Boss put up a speed trap: Long Straight. ", 1, true), "the trap: " .. to(-1) .. to(3))
clean(to(-1), "the trap's line")

-- 4. A kick's and a ban's reason go to the player's screen and to the dashboard: cleaned
players[5] = "Dave"
esOnChat(3, "Boss", "/kick Dave ^1out" .. SEP .. "you\tgo")
eq(dropWhy[#dropWhy], "Kicked: out you go")
esOnChat(3, "Boss", "/ban Carol 1d ^1ramming" .. SEP .. "again")
assert(dropWhy[#dropWhy]:find(": ramming again", 1, true), dropWhy[#dropWhy])
ev = lines("events.log")
assert(ev[#ev]:find('"by":"Boss","until":%d+,"reason":"ramming again"}'), "the ban in events.log: " .. ev[#ev])
for _, name in ipairs({ "events.log", "chat.log", "tracks.tsv", "traps.tsv" }) do
  local f = assert(io.open(DIR .. name, "rb")) local text = f:read("a") f:close()
  assert(not text:find("\226\128[\168\169]") and not text:find("\194\133") and not text:find("[%z\1-\8\11\12\14-\31\127]"),
    name .. " holds a line separator or a control character")
end
'''

# ------------------------------------------------- line separators and control characters; the dashboard's files
SEPARATORS = r'''
local function readb(name) local f = io.open(DIR .. name, "rb") if not f then return "" end local t = f:read("a") f:close() return t end
local function writeb(name, text) local f = assert(io.open(DIR .. name, "wb")) f:write(text) f:close() end
write("bridge.txt", "bridge=on\n")
clock = clock + 61
local LS, PS, NEL = "\226\128\168", "\226\128\169", "\194\133"

-- 1. A chat line with any of them is one line in the chat history and one for the Discord bridge: a reader that
--    splits lines at U+2028, U+2029 or U+0085 (Python's splitlines) used to lose the line
local nasty = { LS, PS, NEL, "\0", "\26", "\r", "\n", "\t", "\11", "\12", "\28", "\29", "\30", "\127" }
os.remove(DIR .. "chat.log")
local evBefore = count("events.log", '"ev":"chat"')
for i, c in ipairs(nasty) do
  assert(esOnChat(2, "Bob", "before" .. i .. c .. "after") ~= 1, "the line was blocked")
  clock = clock + 1
end
local chat = readb("chat.log"):gsub("\r\n", "\n")
local n = 0
for line in chat:gmatch("([^\n]*)\n") do
  n = n + 1
  assert(line:find('^{"t":%d+,"name":"Bob","msg":"before' .. n .. ' after"}$'), "line " .. n .. " of chat.log: " .. line)
end
eq(n, #nasty, "lines in chat.log")
assert(not chat:find("\226\128[\168\169]") and not chat:find(NEL) and not chat:find("[%z\1-\9\11-\31\127]"), "chat.log holds a separator")
eq(count("events.log", '"ev":"chat"'), evBefore + #nasty, "chat lines for the bridge")
for i = 1, #nasty do
  assert(read("events.log"):find('"ev":"chat","name":"Bob","msg":"before' .. i .. ' after"}', 1, true), "bridge line " .. i)
end
-- a hidden line (blocked by the filter) is kept the same way
esOnChat(2, "Bob", "bad" .. LS .. "badword")
assert(readb("chat.log"):find('"msg":"bad badword","hid":1}', 1, true), "the hidden line: " .. readb("chat.log"))

-- 2. Whatever else a player's text gets into (a name is BeamMP's, a car's name is the game's): one JSON line each
players[5] = "Da" .. LS .. "ve" .. NEL .. PS
esOnAuth(players[5], "", false, { ip = "7.7.7.7" })
esOnJoin(5) esOnJoined(5)
esVehSpawn(5, 0, '5-0:{"jbm":"covet"}')
assert(esOnChat(5, players[5], "hello") ~= 1)
esOnLeave(5)
players[5] = nil
local ev = readb("events.log")
assert(not ev:find("\226\128[\168\169]") and not ev:find(NEL) and not ev:find("[%z\1-\9\11\12\14-\31\127]"), "events.log holds a separator")
assert(ev:find('"name":"Da\\u2028ve\\u0085\\u2029"', 1, true), "the name in events.log")
assert(not readb("chat.log"):find("\226\128[\168\169]") and not readb("chat.log"):find(NEL), "chat.log holds a separator from a name")
for line in ev:gsub("\r\n", "\n"):gmatch("([^\n]*)\n") do
  assert(line:find('^{"t":%d+,"ev":"%a+".*}$'), "a broken line in events.log: " .. line)
end

-- 3. The plugin reads the dashboard's files in binary mode: a Ctrl-Z byte (it ends a text file on Windows) or a
--    NUL in one line doesn't hide the lines after it
writeb("bans.txt", "Zed\t0\tgone \26 for good\tBoss\t0\r\nNul\t0\ta\0b\tBoss\t0\r\nMallory\t0\tcheating\tBoss\t0\r\n")
assert(esOnAuth("Mallory", "", false, { ip = "9.9.9.9" }), "the ban after a Ctrl-Z byte isn't seen")
assert(esOnAuth("Nul", "", false, { ip = "9.9.9.8" }), "the ban with a NUL isn't seen")
eq(esOnAuth("Carol", "", false, { ip = "9.9.9.7" }), nil, "somebody who isn't banned")
writeb("moderation.txt", "admins=Boss\r\nwords=first\26\r\nfilter=on\r\nkickwords=slurword\r\nchatlog=on\r\n")
clock = clock + 11
chats = {}
eq(esOnChat(2, "Bob", "slurword"), 1, "the settings after a Ctrl-Z byte aren't read")
assert(to(-1):find("Bob was kicked for using a banned word.", 1, true), to(-1))
-- Windows line ends are still line ends, in a file read line by line and in one read as a whole
writeb("vehicles.txt", "on=on\r\nblock=pigeon\tslow \26 car\r\nblock=cones\tprops are off\r\n")
clock = clock + 11
chats = {}
eq(esVehSpawn(4, 0, '4-0:{"jbm":"cones"}'), 1, "the rule after a Ctrl-Z byte isn't read")
eq(to(4), '"cones" isn\'t allowed on this server (props are off).', "the reason, without the line end")
'''

# ------------------------------------------------------------------------------- numbers in commands
NUMBERS = r'''
local dropWhy = {}
MP.DropPlayer = function(id, why) dropped[#dropped + 1] = id dropWhy[#dropWhy + 1] = tostring(why) end
local NO_TIME = "That isn't a time a ban can have. Use 30m, 12h or 7d (3650d at most), or perm."
-- 1. /ban: a time that can't be one bans nobody (it used to stop the command with a Lua error, or to ban for a
--    time that had wrapped around)
for _, bad in ipairs({ "99999999999999999999999999", "99999999999999999d", "9223372036854775807", "106751991167301d",
                       "213503982334602d", "3651d", "87601h", "5256001m", "-5", "-1d", "+5", "1e5", "1e999", "0x10", "1.5",
                       "1.5h", "nan", "-nan", "inf", "-inf", "infinity", "5x", "0000000000005" }) do
  chats, dropped = {}, {}
  local log = read("events.log")
  local ok, err = pcall(esOnChat, 3, "Boss", "/ban Alice " .. bad .. " ramming")
  assert(ok, "/ban Alice " .. bad .. " stopped with an error: " .. tostring(err))
  eq(err, 1, "/ban Alice " .. bad)
  eq(to(3), NO_TIME, "/ban Alice " .. bad)
  eq(#dropped, 0, "/ban Alice " .. bad .. " dropped the player")
  eq(to(-1), "", "/ban Alice " .. bad .. " was announced")
  eq(read("events.log"), log, "/ban Alice " .. bad .. " wrote an event")
  eq(esOnAuth("Alice", "", false, { ip = "2.2.2.2" }), nil, "/ban Alice " .. bad .. " banned her")
end
-- times that are times, and a reason instead of a time, are as before
local function banned(cmd, untilWant, reasonWant)
  chats, dropped = {}, {}
  eq(esOnChat(3, "Boss", cmd), 1, cmd)
  eq(dropped[1], 1, cmd .. " didn't drop the player: " .. to(3))
  local last
  for line in read("events.log"):gmatch("[^\n]+") do last = line end
  local u, r = last:match('"ev":"ban","name":"Alice","by":"Boss","until":(%d+),"reason":"(.-)"}$')
  eq(tonumber(u), untilWant, cmd .. ": until, in " .. last)
  eq(r, reasonWant, cmd .. ": the reason")
  assert(esOnAuth("Alice", "", false, { ip = "2.2.2.2" }), cmd .. ": not banned")
  esOnChat(3, "Boss", "/unban Alice")
  eq(esOnAuth("Alice", "", false, { ip = "2.2.2.2" }), nil, "/unban")
end
banned("/ban Alice 7d ramming", clock + 7 * 86400, "ramming")
banned("/ban Alice 12h", clock + 12 * 3600, "")
banned("/ban Alice 30 afk in the road", clock + 30 * 60, "afk in the road")
banned("/ban Alice 3650d", clock + 3650 * 86400, "")
banned("/ban Alice perm cheating", 0, "cheating")
banned("/ban Alice 0", 0, "")
banned("/ban Alice cheating", 0, "cheating")
banned("/ban Alice 3rd time ramming", 0, "3rd time ramming")
banned("/ban Alice", 0, "")

-- 2. /mute: minutes from 1 to 1440, like on the dashboard
for _, bad in ipairs({ "99999999999999999999999999", "9223372036854775807", "1441", "0", "-5", "1e3", "0x10", "1.5", "nan",
                       "inf", "soon" }) do
  chats = {}
  local log = read("events.log")
  local ok, err = pcall(esOnChat, 3, "Boss", "/mute Bob " .. bad)
  assert(ok, "/mute Bob " .. bad .. " stopped with an error: " .. tostring(err))
  eq(to(3), "Use: /mute <player> <minutes>, from 1 to 1440.", "/mute Bob " .. bad)
  eq(to(-1), "", "/mute Bob " .. bad .. " was announced")
  eq(read("events.log"), log, "/mute Bob " .. bad .. " wrote an event")
  chats = {}
  esOnChat(2, "Bob", "/drift")
  assert(not to(2):find("You are muted", 1, true), "/mute Bob " .. bad .. " muted him")
end
chats = {}
esOnChat(3, "Boss", "/mute Bob 1440 spamming")
eq(to(-1), "Bob is muted for 1440 minutes.")
esOnChat(3, "Boss", "/mute Bob")
assert(to(-1):find("Bob is muted for 10 minutes.", 1, true), "no number: 10 minutes")
esOnChat(3, "Boss", "/unmute Bob")

-- 3. The games' numbers: what isn't a number in the range starts nothing
write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=off\ndrift=on\n")
write("extras.txt", "top=on\nafk=on\nafk_minutes=5\ntag=on\ncountdown=on\nvote=on\n")
clock = clock + 61
car[3] = pos(0, 0)
esOnChat(3, "Boss", "/track new Ring")
car[3] = pos(300, 0) esOnChat(3, "Boss", "/track cp")
car[3] = pos(300, 300) esOnChat(3, "Boss", "/track cp")
esOnChat(3, "Boss", "/track done")
assert(read("tracks.tsv"):find("Ring", 1, true), "no track: " .. to(3))
car[1], car[2], car[3], car[4] = pos(-15, 10, 0, 0), pos(-15, 0, 0, 0), pos(-15, 5, 0, 0), pos(-15, 15, 0, 0)
local BAD = { "99999999999999999999999999", "9223372036854775807", "-3", "1e1", "0x5", "4.5", "nan", "inf", "999" }
local function nothing(cmd, want, alt)
  for _, bad in ipairs(BAD) do
    chats = {}
    local line = cmd:gsub("#", bad)
    local ok, err = pcall(esOnChat, 3, "Boss", line)
    assert(ok, line .. " stopped with an error: " .. tostring(err))
    if not (alt and to(3):find(alt, 1, true)) then eq(to(3), want, line) end
    eq(to(-1), "", line .. " started something")
    eq(esTestG.race, nil, line .. " started a race")
    eq(esTestG.cnr, nil, line .. " started cops and robbers")
    eq(esTestG.party, nil, line .. " started a party game")
    clock = clock + 3
  end
end
-- (for /race, what isn't digits is part of the track's name: no such track)
nothing("/race ring #", "Use /race <track> and the laps, from 1 to 20.", "There's no track called ring ")
nothing("/cnr start #", "Use /cnr start and the minutes, from 3 to 60.")
nothing("/derby start #", "Use /derby start and the minutes, from 3 to 30.")
nothing("/koth start #", "Use /koth start and the minutes, from 3 to 30.")
nothing("/countdown #", "Use /countdown and a number from 3 to 10.")
-- a number in the range still starts the game
chats = {}
esOnChat(3, "Boss", "/race ring 2")
assert(esTestG.race and esTestG.race.laps == 2 and to(-1) ~= "", "/race ring 2 started nothing: " .. to(3))
esTestG.race = nil
clock = clock + 120
esOnChat(3, "Boss", "/cnr start 60")
assert(esTestG.cnr ~= nil, "/cnr start 60 started nothing: " .. to(3))
'''


@unittest.skipUnless(P.LUA, "no Lua interpreter installed (sudo apt install lua5.3)")
class PluginInput(unittest.TestCase):
    lua = P.PluginSecurity.lua

    def test_vehicle_rules_read_the_car_the_way_the_game_does(self):
        self.lua(CAR_RULES)

    def test_mute_anti_spam_and_the_bot_check_come_before_every_command(self):
        self.lua(COMMANDS)

    def test_reasons_and_names_go_through_the_filter_and_the_cleaning(self):
        self.lua(REASONS)

    def test_line_separators_and_control_characters_stay_out_of_the_files(self):
        self.lua(SEPARATORS)

    def test_numbers_that_are_not_numbers_change_nothing(self):
        self.lua(NUMBERS)


class PluginSource123(unittest.TestCase):
    """What can be checked without a Lua interpreter."""

    @classmethod
    def setUpClass(cls):
        with open(P.MAIN, encoding="utf-8") as f:
            cls.src = f.read()

    def test_the_guard_runs_the_moderation_before_any_layer(self):
        last = [m for m in P.re.finditer(r"^function esOnChat\((.*?)\)\n((?:.*\n)*?)end$", self.src, P.re.M)][-1]
        body = last.group(2)
        self.assertIn("if esModGate(id, name, message) then", body)
        self.assertLess(body.index("esModGate("), body.index("G.guarded.chat("))
        self.assertLess(body.index("#message > G.CHAT_MAX"), body.index("esModGate("))
        # ...and it is the only place: no layer has a mute or bot check of its own that could come later or not at all
        self.assertEqual(self.src.count("esModGate("), 2)

    def test_every_file_is_read_in_binary_mode(self):
        # U.open is the one reader ("rb"); a plain io.open for reading would end at a Ctrl-Z byte on Windows.
        # Three readers stay in text mode on purpose: the plugin's own files with an "#end" line that the dashboard
        # reads byte for byte the same way (_chal_slurp, _job_slurp in dashboard.py; the Parity tests). A file cut
        # short there has no #end line: it is "damaged" for both, never read half.
        text_mode = []
        for m in P.re.finditer(r"io\.open\(([^()]*(?:\([^()]*\))?[^()]*)\)", self.src):
            args = m.group(1)
            if P.re.search(r',\s*"(w|a|wb|ab|a\+|rb)"\s*$', args):
                continue
            self.assertEqual(args, 'path, "r"', "a file opened for reading in text mode: io.open(%s)" % args)
            head = self.src[:m.start()].rstrip().rsplit("function ", 1)[1].split("(")[0]
            text_mode.append(head)
        self.assertEqual(text_mode, ["G.chal.slurp", "G.totw.slurp", "G.job.slurp"])
        for fn in text_mode:
            body = P.re.search(r"^function %s\(.*?\)\n((?:.*\n)*?)end$" % P.re.escape(fn), self.src, P.re.M).group(1)
            self.assertIn('match("\\n#end[\\r\\n]*$") then return nil end', body, fn)
        self.assertEqual(self.src.count('io.open(path, "rb")'), 1)

    def test_no_number_from_a_command_is_used_unchecked(self):
        # a number a player or an admin typed goes through U.num (digits only, a range); what is left of
        # tonumber(arg...) / tonumber(rest...) would take "1e999", "-5" or "0x10"
        self.assertNotRegex(self.src, r"tonumber\((arg|rest|lq|dur)\b")


if __name__ == "__main__":
    unittest.main()
