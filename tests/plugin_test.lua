-- Tests for the EasyServerStats plugin (dashboard/EasyServerStats/main.lua) with a fake BeamMP server.
-- Run: lua5.3 tests/plugin_test.lua <path to main.lua> <empty temp folder>
local MAIN, DIR = arg[1], arg[2]
assert(MAIN and DIR, "usage: lua plugin_test.lua main.lua tmpdir")
DIR = DIR:gsub("\\", "/")          -- Windows paths: the folder is pasted into Lua source below
if DIR:sub(-1) ~= "/" then DIR = DIR .. "/" end

local function write(name, text) local f = assert(io.open(DIR .. name, "w")) f:write(text) f:close() end
local function lines(name)
  local n = 0
  local f = io.open(DIR .. name, "r")
  if not f then return 0 end
  for _ in f:lines() do n = n + 1 end
  f:close()
  return n
end

-- fake BeamMP server API
local players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
local chats, client, dropped = {}, {}, {}
MP = {
  RegisterEvent = function() end, CreateEventTimer = function() end,
  GetPlayers = function() return players end, GetPlayerName = function(id) return players[id] end,
  GetPlayerCount = function() local n = 0 for _ in pairs(players) do n = n + 1 end return n end,
  GetPlayerVehicles = function() return { [0] = "car" } end,
  SendChatMessage = function(id, t) chats[#chats + 1] = { id = id, text = t } end,
  TriggerClientEvent = function(id, ev, data) client[#client + 1] = { id = id, ev = ev, data = data } end,
  DropPlayer = function(id, why) dropped[#dropped + 1] = id end, RemoveVehicle = function() end,
}
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=off\n")
write("tools.txt", "tp=on\ntp_cd=0\nrepair=cooldown\nrepair_cd=3\n")
write("vehicles.txt", "on=on\ncooldown=0\nspam=3\nexempt=on\nblock=cones\tprops are off\nblock=Pigeon\n")
local src = assert(io.open(MAIN)):read("a")
src = src:gsub('local DIR = "Resources/Server/EasyServerStats/"', 'local DIR = "' .. DIR .. '"')
src = src .. "\nesTestG = G\n"     -- the games' table is a local in the plugin; only this test's copy hands it out
local _print = print
print = function() end
assert(load(src))()
print = _print

local failed, passed = 0, 0
local function test(name, fn)
  chats, client = {}, {}
  local ok, err = pcall(fn)
  if ok then passed = passed + 1 else failed = failed + 1 _print("FAIL " .. name .. ": " .. tostring(err)) end
end
local function eq(a, b, msg) if a ~= b then error((msg or "") .. " expected " .. tostring(b) .. ", got " .. tostring(a), 2) end end
local function to(id) local out = {} for _, c in ipairs(chats) do if c.id == id then out[#out + 1] = c.text end end return out end

-- ------------------------------------------------------------------ joining
test("allow-list refuses unlisted players and guests", function()
  write("allowlist.txt", "mode=on\nAlice\n")
  eq(esOnAuth("Alice", "", false, {}), nil)
  assert(esOnAuth("Mallory", "", false, {}), "unlisted player let in")
  assert(esOnAuth("Alice", "", true, {}), "guest using a listed name let in")
  os.remove(DIR .. "allowlist.txt")
end)

test("banned players are refused", function()
  write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\n")
  local why = esOnAuth("mallory", "", false, {})
  assert(why and why:find("banned"), "ban not enforced: " .. tostring(why))
  os.remove(DIR .. "bans.txt")
end)

test("names with links are refused by the filter", function()
  assert(esOnAuth("discord.gg/spam", "", false, {}), "link in name let in")
end)

-- ------------------------------------------------------------------ commands
test("only real admins can kick", function()
  esOnAuth("Boss", "", true, { ip = "1.2.3.4" })         -- a guest named Boss
  esOnChat(3, "Boss", "/kick Alice")
  eq(#dropped, 0, "guest kicked someone")
  assert(to(3)[1]:find("Only admins"))
  esOnAuth("Boss", "", false, { ip = "1.2.3.4" })        -- the real account
  esOnChat(1, "Alice", "/kick Bob")
  eq(#dropped, 0, "normal player kicked someone")
end)

test("timer events sent by a player are ignored", function()
  local before = lines("events.log")
  for _ = 1, 2000 do esMinute(1, "") esHalfMinute(1, "") esTick(1, "") esToolsTick(1, "") end
  eq(lines("events.log") - before, 0, "spoofed events written")
  esMinute()
  eq(lines("events.log") - before, 1, "real timer")
end)

test("teleport needs the other player to accept", function()
  esOnChat(1, "Alice", "/tp bob")
  eq(#client, 0, "teleported without consent")
  esOnChat(2, "Bob", "/tpaccept")
  eq(client[1].ev, "esTpTo")
  eq(client[1].id, 1, "the asking player moves, not the other one")
end)

test("teleport requests can't be spammed", function()
  esMsgLeft(1) esMsgLeft(2)
  for _ = 1, 20 do esOnChat(1, "Alice", "/tp bob") end
  eq(#to(2), 1, "requests delivered")
end)

test("repair cooldown", function()
  esMsgLeft(1)
  esOnChat(1, "Alice", "/repair")
  esOnChat(1, "Alice", "/repair")
  local n = 0
  for _, c in ipairs(client) do if c.ev == "esRepair" then n = n + 1 end end
  eq(n, 1, "repairs inside the cooldown")
end)

test("chat filter hides blocked words", function()
  eq(esOnChat(2, "Bob", "you badword"), 1)
end)

-- ------------------------------------------------------------------ command suggestions
local function sent(id, ev)
  for i = #client, 1, -1 do if client[i].id == id and client[i].ev == ev then return client[i].data end end
end

test("players get their command list when they join", function()
  esOnJoined(1)
  local data = sent(1, "esCmds")
  assert(data and data:find('"c":"tp"', 1, true), "no /tp in the list: " .. tostring(data))
  assert(data:find('"c":"repair"', 1, true), "no /repair")
  assert(not data:find('"c":"kick"', 1, true), "admin commands sent to a normal player")
  esOnJoined(3)
  assert(sent(3, "esCmds"):find('"c":"kick"', 1, true), "admin didn't get the admin commands")
end)

test("the list is only sent again when it changes", function()
  esOnJoined(1)
  client = {}
  esToolsTick()
  eq(sent(1, "esCmds"), nil, "unchanged list sent again")
end)

test("a player can't make the server resend the list in a loop", function()
  for _ = 1, 50 do esToolsHello(1) end
  local n = 0
  for _, c in ipairs(client) do if c.ev == "esCmds" then n = n + 1 end end
  assert(n <= 1, "list sent " .. n .. " times")
end)

test("/help lists the commands", function()
  eq(esOnChat(1, "Alice", "/help"), 1)
  local all = table.concat(to(1), "\n")
  assert(all:find("/tp player", 1, true), all)
  assert(not all:find("/kick", 1, true), "normal player sees admin commands")
end)

test("a typo gets a suggestion and isn't shown to everyone", function()
  eq(esOnChat(1, "Alice", "/tpacept"), 1)
  assert(to(1)[1]:find("did you mean /tpaccept", 1, true), tostring(to(1)[1]))
  chats = {}
  eq(esOnChat(1, "Alice", "/hlep"), 1)
  assert(to(1)[1]:find("/help", 1, true))
  chats = {}
  eq(esOnChat(1, "Alice", "/repa"), 1, "start of a command")
  assert(to(1)[1]:find("/repair", 1, true))
end)

test("commands nothing is close to are left alone (other plugins)", function()
  eq(esOnChat(1, "Alice", "/garage open"), nil)
  eq(#to(1), 0)
  eq(esOnChat(3, "Boss", "/kik Alice"), 1)
  assert(to(3)[1]:find("/kick", 1, true), "admin typo")
  eq(#dropped, 0, "a typo kicked someone")
end)

test("hostile text can't break the list", function()
  local j = (function()
    esOnJoined(3)
    return sent(3, "esCmds")
  end)()
  assert(j:sub(1, 1) == "[" and j:sub(-1) == "]")
end)

test("json in events.log stays valid with hostile names", function()
  esOnAuth('x"},{"ev":"ban","name":"Boss', "", false, {})
  local f = io.open(DIR .. "events.log")
  for line in f:lines() do
    assert(not line:find('"},{"ev":"ban"', 1, true), "injected a fake event: " .. line)
  end
  f:close()
end)

local function spawnData(pid, vid, jbm)
  return string.format('%d-%d:{"jbm":"%s","vcf":{"model":"%s","parts":{}},"pos":[0,0,0]}', pid, vid, jbm, jbm)
end

test("vehicle rules: blocked props and cars are cancelled with a message", function()
  eq(esVehSpawn(1, 0, spawnData(1, 0, "cones")), 1, "cones spawn")
  assert(chats[1] and chats[1].text:find("props are off"), "no reason given")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "pigeon")), 1, "blocked regardless of case")
  eq(esVehEdited(1, 2, spawnData(1, 2, "PIGEON")), 1, "swapping into a blocked car")
  eq(esVehSpawn(1, 3, spawnData(1, 3, "etk800")), 0, "normal car")
end)

test("vehicle rules: admins are exempt, spawn spam is limited", function()
  eq(esVehSpawn(3, 0, spawnData(3, 0, "cones")), 0, "admin may spawn props")
  eq(esVehSpawn(2, 0, spawnData(2, 0, "van")), 0)
  eq(esVehSpawn(2, 1, spawnData(2, 1, "van")), 0)
  eq(esVehSpawn(2, 2, spawnData(2, 2, "van")), 0)
  eq(esVehSpawn(2, 3, spawnData(2, 3, "van")), 1, "4th spawn in a minute")
  eq(esVehEdited(2, 0, spawnData(2, 0, "van")), 0, "editing a car is not a spawn")
  esMsgLeft(2)
  eq(esVehSpawn(2, 4, spawnData(2, 4, "van")), 0, "limit resets when the player leaves")
  eq(esVehSpawn(1, 9, "garbage"), 0, "data without a model is let through")
end)

test("vehicle rules: spawns are logged for the dashboard", function()
  local f = assert(io.open(DIR .. "events.log", "r"))
  local txt = f:read("a") f:close()
  assert(txt:find('"ev":"spawn","name":"Alice","jbm":"etk800"', 1, true), "spawn not logged")
  assert(txt:find('"ev":"vehblock","name":"Alice","jbm":"cones"', 1, true), "block not logged")
  assert(txt:find('"ev":"vehspam","name":"Bob"', 1, true), "spam not logged")
end)

-- maintenance last: the plugin re-reads maintenance.txt only every 5 seconds
test("maintenance refuses players but lets admins in", function()
  write("maintenance.txt", "on\nmessage=Back soon\nTester\n")
  local t0 = os.time()
  while os.time() - t0 < 6 do end          -- wait until the plugin's 5-second cache runs out
  eq(esOnAuth("Random", "", false, { ip = "1.2.3.4" }), "Back soon")
  eq(esOnAuth("Boss", "", false, { ip = "1.2.3.4" }), nil, "admin")
  eq(esOnAuth("Tester", "", false, { ip = "1.2.3.4" }), nil, "listed tester")
end)

test("a guest with an admin's name gets no bypass and no admin commands", function()
  eq(esOnAuth("Boss", "", true, { ip = "1.2.3.4" }), "Back soon")
  os.remove(DIR .. "maintenance.txt")
end)

test("suggestions can be switched off", function()
  write("tools.txt", "tp=on\ntp_cd=0\nrepair=cooldown\nrepair_cd=3\nsuggest=off\n")
  local t0 = os.time()
  while os.time() - t0 < 11 do end         -- the plugin re-reads tools.txt every 10 seconds
  esToolsTick()
  eq(sent(1, "esCmds"), "[]", "list not cleared")
  eq(esOnChat(1, "Alice", "/tpacept"), 1, "typos still answered")
end)

-- ------------------------------------------------------------------ reports, vote kick, chat history
local realTime, shift = os.time, 0
os.time = function(...) if select("#", ...) > 0 then return realTime(...) end return realTime() + shift end
local function read(name) local f = io.open(DIR .. name, "r") if not f then return "" end local t = f:read("a") f:close() return t end
write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=off\nreport=on\nvotekick=on\nvotekick_min=3\nchatlog=on\n")
shift = shift + 300                       -- past the 10-second cache and the 2-minute "just joined" wait
esOnAuth("Boss", "", false, { ip = "1.2.3.4" })    -- the real admin account (an earlier test logged in a guest "Boss")

test("/report tells the admins and the dashboard", function()
  eq(esOnChat(1, "Alice", "/report Bob ramming at spawn"), 1)
  assert(read("events.log"):find('"ev":"report","name":"Alice","target":"Bob","reason":"ramming at spawn"', 1, true), "not logged")
  assert(to(3)[1] and to(3)[1]:find("Alice reported Bob"), "admin not told")
  assert(to(1)[1]:find("Thanks"), "reporter not answered")
  chats = {}
  esOnChat(1, "Alice", "/report Bob again")
  assert(to(1)[1]:find("wait a minute"), "no spam limit")
  esOnChat(2, "Bob", "/report Bob x")
  assert(to(2)[1]:find("yourself"), "self report")
  esOnChat(2, "Bob", "/report Nobody x")
  assert(to(2)[2]:find("No player"), "unknown player")
end)

test("chat history keeps messages and marks hidden ones", function()
  esOnChat(2, "Bob", "hello there")
  esOnChat(2, "Bob", "you badword")
  local c = read("chat.log")
  assert(c:find('"name":"Bob","msg":"hello there"}', 1, true), "message not kept")
  assert(c:find('"msg":"you badword","hid":1', 1, true), "blocked message not marked")
end)

test("vote kick needs no admin online and a majority", function()
  esOnChat(1, "Alice", "/votekick Bob trolling")
  assert(to(1)[1]:find("admin is online"), "vote allowed with an admin online")
  players[3] = nil
  players[4], players[5] = "Carol", "Dave"
  chats = {}
  esOnChat(1, "Alice", "/votekick Boss x")
  esOnChat(1, "Alice", "/votekick Bob trolling")
  assert(to(-1)[1]:find("started a vote to kick Bob"), "vote not started: " .. tostring(to(-1)[1]))
  eq(#dropped, 0, "kicked too early")
  esOnChat(2, "Bob", "/yes")
  assert(to(2)[1]:find("about you"), "target voted")
  esOnJoined(5)                                 -- Dave just (re)joined: can't vote yet
  esOnChat(5, "Dave", "/yes")
  assert(to(5)[#to(5)]:find("2 minutes"), "new arrival voted")
  eq(#dropped, 0, "kicked without a majority")
  esOnChat(4, "Carol", "/yes")
  eq(dropped[#dropped], 2, "Bob not kicked")
  assert(read("events.log"):find('"ev":"ban","name":"Bob","by":"vote kick"', 1, true), "ban not sent to the dashboard")
  local why = esOnAuth("Bob", "", false, { ip = "5.6.7.8" })
  assert(why and why:find("banned"), "kicked player can rejoin: " .. tostring(why))
  players[3], players[4], players[5] = "Boss", nil, nil
end)

test("a failed vote kick ends after 90 seconds", function()
  players[4], players[5], players[6] = "Carol", "Dave", "Eve"
  players[3] = nil
  chats = {}
  esOnChat(4, "Carol", "/votekick Dave camping")
  shift = shift + 100
  esModTick()
  assert(to(-1)[#to(-1)]:find("failed"), "vote didn't end")
  chats = {}
  esOnChat(6, "Eve", "/votekick Dave again")
  assert(to(6)[1]:find("failed just now"), "same player voted on again right away")
  players[3], players[4], players[5], players[6] = "Boss", nil, nil, nil
end)

test("reports and vote kick can be switched off", function()
  write("moderation.txt", "admins=Boss\nreport=off\nvotekick=off\nchatlog=off\n")
  shift = shift + 20
  local before = read("chat.log")
  esOnChat(1, "Alice", "/report Bob x")
  assert(to(1)[1]:find("turned off"), "report not off")
  esOnChat(1, "Alice", "/votekick Bob x")
  assert(to(1)[2]:find("turned off"), "vote kick not off")
  esOnChat(1, "Alice", "secret")
  eq(read("chat.log"), before, "chat kept while off")
end)
test("kick words remove a player at once, whole words only", function()
  write("moderation.txt", "admins=Boss\nkickwords=slur1,bad phrase\nkickwords_action=kick\n")
  shift = shift + 20
  local n = #dropped
  eq(esOnChat(1, "Alice", "this is a classy slur1less word"), nil, "part of a word matched")
  eq(#dropped, n)
  eq(esOnChat(1, "Alice", "you SLUR1!"), 1)
  eq(dropped[#dropped], 1, "not kicked")
  assert(read("events.log"):find('"ev":"kick","name":"Alice","by":"kick words"', 1, true), "kick not logged")
  esOnChat(3, "Boss", "slur1")
  eq(dropped[#dropped], 1, "admin removed")
  write("moderation.txt", "admins=Boss\nkickwords=slur1\nkickwords_action=banperm\n")
  shift = shift + 20
  esOnChat(2, "Bob", "slur1")
  assert(read("events.log"):find('"ev":"ban","name":"Bob","by":"kick words","until":0', 1, true), "ban not logged")
  local why = esOnAuth("Bob", "", false, { ip = "5.6.7.8" })
  assert(why and why:find("banned"), "banned player can rejoin")
end)
os.time = realTime

-- ------------------------------------------------------------------ lap times
test("an admin makes a loop track and laps are timed with the car's clock", function()
  local pos, tim = { 0, 0, 0 }, 0
  MP.GetPositionRaw = function() return { pos = { pos[1], pos[2], pos[3] }, tim = tim } end
  MP.GetPlayerVehicles = function() return { [0] = '{"jbm":"sunburst2","vcf":{}}' } end
  local onlyBoss = players
  players = { [3] = "Boss" }
  write("laps.txt", "mode=on\nradius=10\n")
  esOnChat(3, "Boss", "/track new Ring")          -- start line at 0,0
  assert(to(3)[1]:find("Start line set"), "no start: " .. tostring(to(3)[1]))
  pos = { 300, 0, 0 } esOnChat(3, "Boss", "/track cp")
  pos = { 300, 300, 0 } esOnChat(3, "Boss", "/track cp")
  esOnChat(3, "Boss", "/track done")
  assert(read("tracks.tsv"):find("Ring\t\tloop\t", 1, true), "track not saved: " .. read("tracks.tsv"))
  chats = {}
  -- drive a lap: across the start, both checkpoints, back over the start
  local route = { { -20, 0, 0 }, { 20, 0, 0 }, { 150, 0, 0 }, { 290, 0, 0 }, { 310, 0, 0 }, { 300, 150, 0 }, { 300, 290, 0 },
                  { 300, 310, 0 }, { 150, 150, 0 }, { 60, 60, 0 }, { 5, -5, 0 }, { -30, -10, 0 } }
  for i, p in ipairs(route) do pos, tim = p, i * 2.5 esLapTick() end
  local text = table.concat(to(-1), " | ")
  assert(text:find("Boss: ") and text:find("new track record"), "no lap announced: " .. text)
  assert(read("laptimes.tsv"):find("\tBoss\t", 1, true), "best lap not saved")
  assert(read("laptimes.tsv"):find("sunburst2", 1, true), "car not saved")
  -- a slower lap is only told to the driver
  chats = {}
  local route2 = { { 150, 0, 0 }, { 290, 0, 0 }, { 310, 0, 0 }, { 300, 150, 0 }, { 300, 290, 0 }, { 300, 310, 0 }, { 150, 150, 0 },
                   { 60, 60, 0 }, { 5, -5, 0 } }
  for i, p in ipairs(route2) do pos, tim = p, 30 + i * 4 esLapTick() end
  assert(#to(-1) == 0, "slower lap announced to everyone")
  assert(table.concat(to(3), " "):find("your best is"), "driver not told about the slower lap")
  -- skipping a checkpoint doesn't count
  chats = {}
  local cut = { { -20, 0, 0 }, { 20, 0, 0 }, { 150, 150, 0 }, { 60, 60, 0 }, { 5, -5, 0 }, { -30, -10, 0 } }
  for i, p in ipairs(cut) do pos, tim = p, 100 + i * 2 esLapTick() end
  eq(#to(-1) + #to(3), 0, "a cut lap was timed")
  esOnChat(2, "Bob", "/laps")
  assert(table.concat(to(2), " "):find("Ring: 1%) Boss"), "/laps doesn't list the time")
  esOnChat(2, "Bob", "/track new Cheat")
  assert(table.concat(to(2), " "):find("Only the server's admins"), "non-admin could make a track")
  players = onlyBoss
end)

test("lap times do nothing while they're off", function()
  write("laps.txt", "mode=off\n")
  chats = {}
  esOnChat(3, "Boss", "/track new Off")
  assert(table.concat(to(3), " "):find("turned off"), "tracks could be made while off")
end)

os.time = realTime

-- ------------------------------------------------------------------ games
local clock = realTime()
os.time = function(t) if t then return realTime(t) end return clock end
local car = {}            -- pid -> { x, y, v (m/s), tim }
MP.GetPositionRaw = function(pid, vid)
  local c = car[pid]
  if not c then return nil end
  return { pos = { c[1], c[2], 0 }, vel = { c.v or 0, 0, 0 }, tim = c.tim or 0 }
end
MP.GetPlayerVehicles = function(pid) if car[pid] then return { [0] = '{"jbm":"pickup","vcf":{}}' } end return {} end
local function tick(n) for _ = 1, (n or 1) do esGameTick() end end
local function wait(sec) for _ = 1, sec do clock = clock + 1 tick(4) end end
local function all() return table.concat(to(-1), " | ") end
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
write("laps.txt", "mode=on\nradius=10\n")
write("games.txt", "race=on\ncnr=on\ncnr_catch=10\ncnr_hold=3\ntraps=on\nbadges=on\nseasons=off\n")
clock = clock + 20

test("a race: join, countdown, checkpoints in order, results by time", function()
  car[2] = { -15, 0, tim = 0 } car[3] = { -15, 5, tim = 0 }
  esOnChat(3, "Boss", "/race ring 2")
  assert(all():find("started a race on Ring, 2 laps"), "no start message: " .. all())
  esOnChat(2, "Bob", "/race join")
  assert(all():find("Bob joined the race"), "join not announced")
  esOnChat(1, "Alice", "/tp bob")            -- Alice isn't racing: the race doesn't block her
  wait(31)
  assert(all():find("starts in 5 seconds"), "no countdown")
  wait(6)
  assert(all():find("GO!"), "no GO: " .. all())
  chats = {}
  -- two laps; Bob drives each step in 2 s of game time, Boss in 3 s
  local route = { { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 }, { 60, 60 }, { 5, -5 }, { -20, -5 } }
  local lapRoute = {}
  for _ = 1, 2 do for _, p in ipairs(route) do lapRoute[#lapRoute + 1] = p end end
  for i, p in ipairs(lapRoute) do
    car[2] = { p[1], p[2], v = 30, tim = i * 2 } car[3] = { p[1], p[2] + 2, v = 20, tim = i * 3 }
    tick()
  end
  local text = all()
  assert(text:find("Bob finishes P1"), "Bob should win: " .. text)
  assert(text:find("Boss finishes P2"), "Boss second: " .. text)
  assert(text:find("Race results %- Ring, 2 laps: 1%) Bob"), "no results: " .. text)
  assert(table.concat(to(2), " "):find("Lap 2/2"), "no lap message to the driver")
  assert(read("events.log"):find('"ev":"race","track":"Ring","laps":2,"results":[{"name":"Bob"', 1, true), "race not logged")
  assert(read("gamestats.tsv"):find("Bob\t%d+\t1\t1\t"), "Bob's win not counted: " .. read("gamestats.tsv"))
  assert(all():find("Bob earned a badge: Race winner"), "no winner badge")
end)

test("a cut checkpoint means no finish, and only the starter or an admin can cancel", function()
  clock = clock + 120
  car[1] = { -15, 0, tim = 0 }
  esOnChat(1, "Alice", "/race ring 1")
  esOnChat(2, "Bob", "/race cancel")
  assert(table.concat(to(2), " "):find("Only Alice or an admin"), "Bob cancelled Alice's race")
  wait(37)
  chats = {}
  local cut = { { 20, 0 }, { 150, 150 }, { 60, 60 }, { 5, -5 }, { -20, -5 } }
  for i, p in ipairs(cut) do car[1] = { p[1], p[2], v = 30, tim = i * 2 } tick() end
  assert(not all():find("finishes"), "a cut lap finished: " .. all())
  esOnChat(3, "Boss", "/race cancel")
  assert(all():find("cancelled by Boss"), "admin couldn't cancel")
end)

test("the helper mod gets the race on screen: start line, checkpoints, timer, result", function()
  clock = clock + 120
  car[1] = { -15, 0, tim = 0 }
  esOnChat(1, "Alice", "/race ring 1")
  tick()
  local h = sent(1, "esHud")
  assert(h and h:find('"k":"race"', 1, true) and h:find('"st":"join"', 1, true) and h:find('"cp":[0,0,0]', 1, true) and
    h:find('"cpn":0', 1, true), "join HUD: " .. tostring(h))
  eq(sent(2, "esHud"), nil, "a player who isn't racing got the race HUD")
  wait(37)
  h = sent(1, "esHud")
  for _, s in ipairs({ '"st":"on"', '"lap":1', '"laps":1', '"cpn":1', '"cps":3', '"cp":[300,0,0]', '"cp2":[300,300,0]', '"fin":false' }) do
    assert(h:find(s, 1, true), s .. " missing: " .. h)
  end
  car[1] = { 310, 0, v = 30, tim = 4 } tick()
  h = sent(1, "esHud")
  assert(h:find('"cpn":2', 1, true) and h:find('"cp2":[0,0,0]', 1, true) and h:find('"ms":4000', 1, true), "after checkpoint 1: " .. h)
  car[1] = { 300, 305, v = 30, tim = 6 } tick()
  h = sent(1, "esHud")
  assert(h:find('"fin":true', 1, true) and h:find('"last":true', 1, true) and not h:find('"cp2"', 1, true), "finish next: " .. h)
  car[1] = { 150, 150, v = 30, tim = 7 } tick()
  car[1] = { 5, 5, v = 30, tim = 8 } tick()
  h = sent(1, "esHud")
  assert(h:find('"st":"done"', 1, true) and h:find('"ms":8000', 1, true) and h:find('"pos":1', 1, true), "result: " .. h)
  local n = #client
  tick(3)
  eq(#client, n, "an unchanged HUD was sent again within 2 seconds")
  wait(10)
  eq(sent(1, "esHud"), "", "the result stayed on screen")
end)

test("cops and robbers: roles, head start, a bust, robbers that get away win", function()
  clock = clock + 120
  car[1] = { 0, 0, tim = 0 } car[2] = { 2000, 2000, tim = 0 } car[3] = { 100, 0, tim = 0 }
  esOnChat(3, "Boss", "/cnr start 5")
  esOnChat(3, "Boss", "/cnr join cop")
  esOnChat(1, "Alice", "/cnr join robber")
  esOnChat(2, "Bob", "/cnr join")
  wait(31)
  assert(all():find("Cops: Boss%."), "Boss should be the cop: " .. all())
  assert(table.concat(to(3), " "):find("You're a COP"), "cop not told")
  assert(table.concat(to(1), " "):find("You're a ROBBER"), "robber not told")
  -- during the head start nobody can be busted
  car[3] = { 5, 0, tim = 0 }
  for i = 1, 8 do car[1].tim = i car[3].tim = i tick() end
  assert(not all():find("busted"), "busted during the head start")
  esOnChat(1, "Alice", "/tp bob")
  assert(table.concat(to(1), " "):find("No teleporting during cops and robbers"), "teleport not blocked")
  wait(30)
  assert(all():find("Cops, go!"), "cops never started")
  assert(table.concat(to(3), " "):find("Nearest robber: "), "no radar for the cop")
  -- Boss parks next to Alice for 3+ seconds of game time
  chats = {}
  for i = 1, 16 do car[1] = { 0, 0, v = 0, tim = 100 + i * 0.25 } car[3] = { 6, 0, v = 0, tim = 100 + i * 0.25 } tick() end
  assert(all():find("Boss busted Alice! 1 robber left"), "no bust: " .. all())
  -- a robber driving past fast isn't busted
  for i = 1, 16 do car[2] = { 3000 + i * 10, 0, v = 30, tim = 200 + i * 0.25 } car[3] = { 3000 + i * 10, 4, v = 30, tim = 200 + i * 0.25 } tick() end
  assert(not all():find("busted Bob"), "a moving robber was busted")
  car[3] = { 0, 0, v = 0, tim = 300 }
  wait(5 * 60)
  local text = all()
  assert(text:find("Robbers win! Bob got away"), "robbers should win: " .. text)
  assert(read("events.log"):find('"ev":"bust","name":"Boss","target":"Alice"', 1, true), "bust not logged")
  assert(read("events.log"):find('"ev":"cnr","winner":"robbers"', 1, true), "game not logged")
  assert(text:find("Bob earned a badge: Getaway driver"), "no getaway badge")
end)

test("cops and robbers needs two players and ends when every robber is caught", function()
  clock = clock + 60
  esOnChat(3, "Boss", "/cnr start")
  wait(31)
  assert(all():find("needs at least 2 players"), "a one-player game started")
  chats = {}
  esOnChat(3, "Boss", "/cnr start 3")
  esOnChat(1, "Alice", "/cnr join robber")
  wait(61)
  for i = 1, 16 do car[1] = { 0, 0, v = 0, tim = 500 + i * 0.25 } car[3] = { 3, 0, v = 1, tim = 500 + i * 0.25 } tick() end
  assert(all():find("Cops win!"), "cops should win: " .. all())
end)

test("the helper mod shows who's a cop and who's a robber", function()
  clock = clock + 60
  car[1] = { 0, 0, tim = 600 } car[3] = { 500, 0, tim = 600 }
  esOnChat(3, "Boss", "/cnr start 3")
  esOnChat(3, "Boss", "/cnr join cop")
  esOnChat(1, "Alice", "/cnr join robber")
  tick()
  assert((sent(1, "esHud") or ""):find('"st":"join"', 1, true), "no join HUD: " .. tostring(sent(1, "esHud")))
  wait(31)
  eq(sent(2, "esTags"), '[{"r":"robber","v":"1-0"},{"r":"cop","v":"3-0"}]', "tags for a player who isn't playing")
  assert(sent(1, "esHud"):find('"role":"robber"', 1, true) and sent(1, "esHud"):find('"st":"head"', 1, true), "robber HUD: " .. sent(1, "esHud"))
  assert(sent(3, "esHud"):find('"role":"cop"', 1, true), "cop HUD: " .. sent(3, "esHud"))
  esOnChat(3, "Boss", "/cnr stop")
  tick()
  eq(sent(2, "esTags"), "[]", "tags not cleared")
  eq(sent(1, "esHud"), "", "HUD not cleared")
end)

test("speed traps: a record for everyone, slower passes only for the driver", function()
  clock = clock + 60
  car[3] = { 1000, 0, tim = 0 }
  esOnChat(3, "Boss", "/trap new Straight")
  assert(all():find("put up a speed trap: Straight"), "trap not made")
  esOnChat(2, "Bob", "/trap new Cheat")
  assert(table.concat(to(2), " "):find("Only the server's admins"), "non-admin made a trap")
  car[3] = { 0, 9000, tim = 0 }
  chats = {}
  car[1] = { 970, 0, v = 50, tim = 1 } tick()
  car[1] = { 1030, 0, v = 50, tim = 2 } tick()
  assert(all():find("Alice set a speed trap record at Straight: 180 km/h"), "no record: " .. all())
  clock = clock + 10
  car[2] = { 970, 3, v = 30, tim = 1 } tick()
  car[2] = { 1030, 3, v = 30, tim = 2 } tick()
  assert(table.concat(to(2), " "):find("Speed trap Straight: 108 km/h %(record 180 km/h by Alice%)"), "slower pass: " .. table.concat(to(2), " "))
  assert(read("trapspeeds.tsv"):find("\tBob\t108.0\tpickup\t", 1, true), "speed not saved")
  esOnChat(1, "Alice", "/trap")
  assert(table.concat(to(1), " "):find("1%) Alice 180 km/h   2%) Bob 108 km/h"), "/trap list: " .. table.concat(to(1), " "))
end)

test("badges for laps and records, and /badges", function()
  assert(read("badges.tsv"):find("Boss\tfirst_lap\t"), "no first lap badge")
  esOnChat(3, "Boss", "/badges")
  assert(table.concat(to(3), " "):find("Your badges %(%d+/18%):.*First lap"), "/badges: " .. table.concat(to(3), " "))
  esOnChat(1, "Alice", "/badges bob")
  assert(table.concat(to(1), " "):find("Bob's badges"), "other player's badges")
end)

test("the live map is written only while the dashboard asks for it", function()
  os.remove(DIR .. "livemap.json")
  clock = clock + 10
  tick(4)
  eq(read("livemap.json"), "", "map written without being asked")
  write("livemap.txt", "until=" .. (clock + 60) .. "\n")
  clock = clock + 4
  tick(4)
  local m = read("livemap.json")
  assert(m:find('"n":"Alice"', 1, true) and m:find('"car":"pickup"', 1, true), "live map: " .. m)
end)

test("a new month ends the season: winners kept, times back to zero", function()
  write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=on\n")
  write("season.txt", "2000-01\n")
  clock = clock + 20
  chats = {}
  tick(240)
  local arch = read("seasons.tsv")
  assert(arch:find("2000-01\tlap\tRing\tBoss", 1, true), "lap winner not kept: " .. arch)
  assert(arch:find("2000-01\ttrap\tStraight\tAlice", 1, true), "trap winner not kept")
  assert(arch:find("2000-01\twins\t\tBob", 1, true), "race wins winner not kept")
  eq(read("laptimes.tsv"), "", "lap times not reset")
  eq(read("trapspeeds.tsv"), "", "trap speeds not reset")
  eq(read("season.txt"), os.date("%Y-%m") .. "\n")
  assert(all():find("Season 2000%-01 is over!"), "season end not announced")
  assert(read("badges.tsv"):find("Boss\tseason_champ"), "no champion badge")
  esOnChat(2, "Bob", "/season")
  assert(table.concat(to(2), " "):find("Season 2000%-01 winners %- Ring: Boss"), "/season: " .. table.concat(to(2), " "))
end)

test("games can be switched off, and a player can't fake the game timer", function()
  write("games.txt", "race=off\ncnr=off\ntraps=off\nbadges=off\nseasons=off\n")
  clock = clock + 20
  esOnChat(2, "Bob", "/race ring")
  esOnChat(2, "Bob", "/cnr start")
  local t = table.concat(to(2), " ")
  assert(t:find("Races are turned off") and t:find("Cops and robbers is turned off"), "games ran while off: " .. t)
  write("livemap.txt", "until=" .. (clock + 60) .. "\n")
  os.remove(DIR .. "livemap.json")
  clock = clock + 4
  for _ = 1, 50 do esGameTick(1, "") end
  eq(read("livemap.json"), "", "a player's fake timer did work")
end)
test("the game chat in the server's language", function()
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\n")
  write("chatlang.tsv", "Races are turned off on this server.\tVersenyek kikapcsolva.\n" ..
    "Commands on this server:\tParancsok:\n" ..
    "Ask to teleport to a player\tTeleport kérése\n" ..
    "player\tjátékos\n" ..
    "Unknown command /{} - did you mean /{}? Type /help to see all commands.\tTalán /{2}? Nem ismerem: /{1}\n" ..
    "Start a race: /race <track> [laps]. {}\tVerseny: /race <pálya>. {}\n" ..
    "Tracks here: {}.\tPályák: {}.\n" ..
    "GO!\tRAJT!\thud\n" ..
    "{} left\tmég {}\thud\n")
  clock = clock + 40
  esOnChat(2, "Bob", "/race")
  local t = table.concat(to(2), " | ")
  assert(t:find("Verseny: /race <pálya>. Pályák: Ring", 1, true), "a message with a translated piece: " .. t)
  assert(t:find("Also: /race join", 1, true), "a message with no translation stays English: " .. t)
  chats = {}
  esOnChat(2, "Bob", "/hepl")
  eq(to(2)[1], "Talán /help? Nem ismerem: /hepl", "the translation can change the order")
  chats = {}
  esOnChat(2, "Bob", "/help")
  t = table.concat(to(2), " | ")
  assert(t:find("Parancsok:", 1, true) and t:find("/tp játékos  -  Teleport kérése", 1, true), "/help: " .. t)
  tick()
  local lang = sent(2, "esLang")
  assert(lang and lang:find('"GO!":"RAJT!"', 1, true) and lang:find('"{} left":"még {}"', 1, true), "on-screen text: " .. tostring(lang))
  assert(not lang:find("Parancsok", 1, true), "chat text sent to the mod")
  write("games.txt", "race=off\ncnr=off\ntraps=off\nbadges=off\nseasons=off\n")
  clock = clock + 20
  chats = {}
  esOnChat(2, "Bob", "/race")
  eq(to(2)[1], "Versenyek kikapcsolva.")
  os.remove(DIR .. "chatlang.tsv")
  clock = clock + 31
  chats = {}
  esOnChat(2, "Bob", "/race")
  eq(to(2)[1], "Races are turned off on this server.", "back to English")
  tick()
  eq(sent(2, "esLang"), "{}", "the mod wasn't told to go back to English")
end)

test("a championship: points by place, kept between races, /champ", function()
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\nchamp=on\nchamp_name=Winter Cup\nchamp_points=f1\n")
  write("champ.tsv", "#rounds\t1\nBoss\t25\t1\t1\t1\nBob\t18\t1\t0\t1\n")
  clock = clock + 20
  chats = {}
  esOnChat(2, "Bob", "/champ")
  assert(table.concat(to(2), " "):find("Winter Cup after 1 race: 1) Boss 25   2) Bob 18", 1, true), "/champ: " .. table.concat(to(2), " "))
  car[2] = { -15, 0, tim = 0 } car[3] = { -15, 5, tim = 0 }
  esOnChat(3, "Boss", "/race ring 1")
  esOnChat(2, "Bob", "/race join")
  wait(37)
  chats = {}
  local route = { { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 }, { 60, 60 }, { 5, -5 }, { -20, -5 } }
  for i, p in ipairs(route) do
    car[2] = { p[1], p[2], v = 30, tim = 100 + i * 2 } car[3] = { p[1], p[2] + 2, v = 20, tim = 100 + i * 3 }
    tick()
  end
  assert(all():find("Championship points: Bob +25, Boss +18. Leader: Bob 43.", 1, true), "points not announced: " .. all())
  local t = read("champ.tsv")
  eq(t, "#rounds\t2\nBob\t43\t2\t1\t2\nBoss\t43\t2\t1\t2\n", "standings")
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\nchamp=off\n")
  clock = clock + 20
  chats = {}
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "There's no championship on this server right now.")
end)

test("drift scores: records, personal bests, and scores no drift could give are refused", function()
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\ndrift=off\n")
  clock = clock + 20
  chats = {}
  esDrift(2, '{"s":5000,"t":10.5}')
  eq(read("drift.tsv"), "", "scored while drift is off")
  esOnChat(2, "Bob", "/drift")
  eq(to(2)[1], "Drift scoring is turned off on this server.")
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\ndrift=on\n")
  clock = clock + 20
  tick()
  eq(sent(2, "esDriftCfg"), "1", "the mod wasn't told to score drifts")
  -- Bob and Boss really drive: 35 m every second (126 km/h), which is what their games report too.
  -- Fully sideways at that speed the mod gives 504 points a second.
  local x, t = 0, 500
  local function drive(sec)
    for _ = 1, sec do
      clock, x, t = clock + 1, x + 35, t + 1
      car[2] = { x, -3000, v = 35, tim = t } car[3] = { x, -3050, v = 35, tim = t }
      tick(4)
    end
  end
  drive(13)
  chats = {}
  esDrift(2, '{"s":5000,"t":10.5}')
  assert(all():find("Bob set a new drift record: 5000 points!", 1, true), "record not announced: " .. all())
  assert(read("drift.tsv"):find("\tBob\t5000\tpickup\t", 1, true), "not saved: " .. read("drift.tsv"))
  esDrift(2, '{"s":9000,"t":10}')                  -- 2 seconds haven't passed
  drive(3)
  esDrift(2, '{"s":99999,"t":10}')                 -- 10 000 a second: no car does that
  esDrift(3, '{"s":5000,"t":0.5}')                 -- too short
  esDrift(3, "garbage")
  drive(3)
  esDrift(3, '{"s":1200,"t":4}')
  drive(3)
  chats = {}
  esDrift(3, '{"s":3000,"t":6}')
  eq(to(3)[1], "New personal best drift: 3000 points.")
  eq(#to(-1), 0, "a personal best isn't for everyone")
  drive(3)
  esDrift(3, '{"s":2000,"t":6}')                   -- worse than his best: nothing changes
  local t = read("drift.tsv")
  assert(t:find("\tBob\t5000\t", 1, true) and t:find("\tBoss\t3000\t", 1, true) and not t:find("9000") and not t:find("99999"), t)
  chats = {}
  esOnChat(1, "Alice", "/drift")
  eq(to(1)[1], "Best drifts here: 1) Bob 5000   2) Boss 3000")
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=off\nseasons=off\ndrift=off\n")
  clock = clock + 20
  tick()
  eq(sent(2, "esDriftCfg"), "0", "the mod wasn't told to stop")
  car[2], car[3] = nil, nil
end)

test("a mod that has just loaded gets the screen settings again, but can't ask for them in a loop", function()
  local function count(ev) local n = 0 for _, c in ipairs(client) do if c.id == 2 and c.ev == ev then n = n + 1 end end return n end
  clock = clock + 20
  tick()
  client = {}
  tick()
  eq(count("esDriftCfg"), 0, "sent again though nothing changed")
  for _ = 1, 50 do esToolsHello(2) tick() end
  eq(count("esDriftCfg"), 1, "drift setting after 50 hellos")
  clock = clock + 6                                -- a map reload a little later is answered again
  esToolsHello(2) tick()
  eq(count("esDriftCfg"), 2, "a later hello wasn't answered")
  client = {}
  esToolsHello(99, "x") tick()                     -- nobody with that id
  eq(#client, 0, "an answer for a player who isn't there")
end)

-- ------------------------------------------------------------------ party games
local gameT = 10000
local function play(sec, fn)      -- game time moves with the clock; fn(i) places the cars each second
  for i = 1, sec do
    clock = clock + 1 gameT = gameT + 1
    if fn then fn(i) end
    for _, c in pairs(car) do c.tim = gameT end
    tick(4)
  end
end

test("infection: IT catches a runner, the one still free wins", function()
  clock = clock + 120
  write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\ntag=on\nderby=on\nkoth=on\nhide=on\nparty_minutes=3\n")
  car[1] = { 0, 0 } car[2] = { 500, 0 } car[3] = { 1000, 0 }
  esOnChat(3, "Boss", "/tag start")
  assert(all():find("Boss started Infection %(3 minutes%)"), "no start: " .. all())
  esOnChat(1, "Alice", "/tag join") esOnChat(2, "Bob", "/tag join")
  esOnChat(2, "Bob", "/cnr start")
  assert(table.concat(to(2), " "):find("Infection is on %- one game at a time"), "a second game started")
  play(31)
  local it = all():match("(%a+) is IT!")
  assert(it, "nobody is IT: " .. all())
  local ids = { Alice = 1, Bob = 2, Boss = 3 }
  local runner = it == "Alice" and "Bob" or "Alice"
  local other = ({ Alice = true, Bob = true, Boss = true })
  other[it], other[runner] = nil, nil
  local last = next(other)
  play(16)
  assert(all():find("coming %- run!"), "never started")
  chats = {}
  play(2, function() car[ids[runner]] = { car[ids[it]][1] + 3, car[ids[it]][2] } end)
  assert(all():find(it .. " caught " .. runner .. "! 1 left."), "no catch: " .. all())
  car[ids[runner]] = { 5000, 5000 }
  car[ids[it]] = { -5000, 0 }
  play(3 * 60)
  assert(all():find("Infection is over! Still free: " .. last), "runner should win: " .. all())
  assert(read("events.log"):find('"ev":"party","mode":"tag","side":"runners"', 1, true), "game not logged")
  assert(all():find(last .. " earned a badge: Untouchable"), "no badge")
end)

test("demolition derby: still cars and resets are out, the last one wins", function()
  clock = clock + 60
  car[1] = { 0, 0 } car[2] = { 100, 0 } car[3] = { 200, 0 }
  esOnChat(3, "Boss", "/derby start")
  esOnChat(1, "Alice", "/derby join") esOnChat(2, "Bob", "/derby join")
  play(31)
  assert(all():find("Demolition derby in 10 seconds"), "no countdown: " .. all())
  play(11)
  assert(all():find("GO! Wreck them!"), "never started")
  chats = {}
  esOnReset(2, 0)
  assert(all():find("Bob reset and is out"), "reset not out: " .. all())
  -- Boss keeps driving, Alice parks
  play(16, function(i) car[3] = { 200 + i * 10, 0 } end)
  assert(table.concat(to(1), " "):find("Keep moving!"), "no warning")
  assert(all():find("Boss is the last one standing"), "Boss should win: " .. all())
  assert(read("events.log"):find('"mode":"derby","side":"last","winners":["Boss"]', 1, true), "derby not logged")
end)

test("king of the hill: the only car on the hill scores, first to 60 wins", function()
  clock = clock + 60
  car[1] = { 300, 0 } car[2] = { 600, 0 } car[3] = { 0, 0 }
  esOnChat(3, "Boss", "/koth start 5")
  esOnChat(1, "Alice", "/koth join") esOnChat(2, "Bob", "/koth join")
  play(31)
  assert(all():find("The hill is where Boss is now"), "no hill: " .. all())
  local hud = sent(1, "esHud") or ""
  assert(hud:find('"k":"party"', 1, true) and hud:find('"lbl":"HILL"', 1, true), "no hill on screen: " .. hud)
  play(15)
  -- Alice drives onto the hill too: contested, nobody scores
  play(10, function() car[1] = { 5, 0 } end)
  hud = sent(3, "esHud") or ""
  local me = tonumber(hud:match('"me":(%d+)'))
  assert(hud:find('"hold":"many"', 1, true) and me and me <= 2, "contested hill scored: " .. hud)
  write("livemap.txt", "until=" .. (clock + 60) .. "\n")
  play(2)
  local lm = read("livemap.json")
  assert(lm:find('"party":{"hill":[0,0],"left":', 1, true) and lm:find('"mode":"koth"', 1, true), "no party game on the live map: " .. lm)
  chats = {}
  play(61, function() car[1] = { 300, 0 } end)
  assert(all():find("Boss is the king of the hill with 60 points"), "no king: " .. all())
  assert(read("events.log"):find('"mode":"koth","side":"hill","winners":["Boss"]', 1, true), "koth not logged")
  assert(read("badges.tsv"):find("Boss\tkoth_win\t", 1, true), "no badge")
end)

test("hide and seek: the seeker finds a hider, the hidden one wins", function()
  clock = clock + 60
  car[1] = { 0, 0 } car[2] = { 2000, 0 } car[3] = { -2000, 0 }
  esOnChat(1, "Alice", "/hide start 3")
  esOnChat(2, "Bob", "/hide join") esOnChat(3, "Boss", "/hide join")
  play(31)
  local seeker = all():match("Seeking: (%a+)%.")
  assert(seeker, "no seeker: " .. all())
  local ids = { Alice = 1, Bob = 2, Boss = 3 }
  local hiders = {}
  for n in pairs(ids) do if n ~= seeker then hiders[#hiders + 1] = n end end
  table.sort(hiders)
  -- during the minute to hide, being close doesn't count
  play(10, function() car[ids[hiders[1]]] = { car[ids[seeker]][1] + 5, 0 } end)
  assert(not all():find("found"), "found during the head start")
  play(51)
  assert(all():find("here they come"), "seekers never started")
  play(2)
  assert(all():find(seeker .. " found " .. hiders[1] .. "! 1 still hidden."), "not found: " .. all())
  car[ids[hiders[1]]] = { 9000, 0 } car[ids[seeker]] = { 9000, 50 }
  chats = {}
  play(3 * 60)
  assert(all():find("Never found: " .. hiders[2]), "hider should win: " .. all())
  assert(table.concat(to(ids[seeker]), " "):find("The nearest hider is"), "no hint for the seeker")
end)

test("party games can be turned off and stopped", function()
  clock = clock + 60
  write("games.txt", "race=on\ncnr=on\ntag=off\nderby=on\nparty_who=admins\n")
  esOnChat(1, "Alice", "/tag start")
  assert(table.concat(to(1), " "):find("Infection is turned off"), "off but started")
  esOnChat(1, "Alice", "/derby start")
  assert(table.concat(to(1), " "):find("Only admins can start Demolition derby"), "non-admin started")
  esOnChat(3, "Boss", "/derby start")
  esOnChat(3, "Boss", "/derby stop")
  assert(all():find("Demolition derby was stopped by Boss"), "not stopped")
  write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=off\n")
end)

-- ------------------------------------------------------------------ one result for every game
-- Every game tells G.emit() how it ended, once; championship points and credits listen there.
local G = esTestG
local results, badgesGot = {}, {}
local function onResult(res) results[#results + 1] = res end
local function onBadge(name, id) badgesGot[#badgesGot + 1] = name .. ":" .. id end
G.onResult[#G.onResult + 1] = onResult
G.onBadge[#G.onBadge + 1] = onBadge
local function names(list)         -- { "Bob", "Alice" } -> "Alice,Bob"
  local out = {}
  for _, n in ipairs(list or {}) do out[#out + 1] = n end
  table.sort(out)
  return table.concat(out, ",")
end
local function order(groups)       -- { { "Bob", "Alice" }, { "Boss" } } -> "Alice=Bob > Boss"
  local out = {}
  for _, g in ipairs(groups or {}) do out[#out + 1] = (names(g):gsub(",", "=")) end
  return table.concat(out, " > ")
end
local function lastEvent(kind)
  local found = ""
  for line in read("events.log"):gmatch("[^\n]+") do if line:find('"ev":"' .. kind .. '"', 1, true) then found = line end end
  return found
end
local LAP = { { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 }, { 150, 150 }, { 60, 60 }, { 5, -5 }, { -20, -5 } }

test("a race tells its result once: the finishing order and who started it", function()
  clock = clock + 120
  results = {}
  car[1] = nil car[2] = { -15, 0, tim = 0 } car[3] = { -15, 5, tim = 0 }
  esOnChat(3, "Boss", "/race ring 1")
  esOnChat(2, "Bob", "/race join")
  wait(37)
  assert(all():find("GO!"), "no GO: " .. all())
  eq(#results, 0, "a result before the race was over")
  for i, p in ipairs(LAP) do
    car[2] = { p[1], p[2], v = 30, tim = i * 2 } car[3] = { p[1], p[2] + 2, v = 20, tim = i * 3 }
    tick()
  end
  eq(#results, 1, "results for one race")
  local res = results[1]
  eq(res.kind, "race") eq(res.what, "Ring", "track") eq(res.byAdmin, true, "started by an admin")
  eq(order(res.groups), "Bob > Boss", "finishing order")
  eq(names(res.players), "Bob,Boss", "players") eq(names(res.zero), "", "nobody without a place") eq(names(res.winners), "Bob", "winner")
  eq(next(res.flags), nil, "an honest race was flagged")
  assert(type(res.secs) == "number" and res.secs >= 0, "seconds: " .. tostring(res.secs))
  eq(res.groups ~= nil and res.busts == nil, true)
  tick(8)
  eq(#results, 1, "the same race was told twice")
end)

test("/race leave after GO is \"didn't finish\", like disconnecting; leaving before the start isn't", function()
  clock = clock + 120
  results = {}
  car[1] = { -15, -5, tim = 0 } car[2] = { -15, 0, tim = 0 } car[3] = { -15, 5, tim = 0 }
  esOnChat(2, "Bob", "/race ring 1")
  esOnChat(1, "Alice", "/race join") esOnChat(3, "Boss", "/race join")
  esOnChat(3, "Boss", "/race leave")             -- still the 30 seconds to join: he just isn't in it
  wait(37)
  chats = {}
  esOnChat(1, "Alice", "/race leave")
  eq(to(1)[1], "You left the race.")
  esOnChat(1, "Alice", "/race leave")
  eq(to(1)[2], "You're not in a race.", "left twice")
  for i, p in ipairs(LAP) do car[2] = { p[1], p[2], v = 30, tim = i * 2 } tick() end
  assert(all():find("1) Bob", 1, true) and all():find("Didn't finish: Alice", 1, true), "the results: " .. all())
  local ev = lastEvent("race")
  assert(ev:find('"dnf":["Alice"],"by":"Bob"', 1, true), "the race in events.log: " .. ev)
  eq(ev:find("Boss", 1, true), nil, "a driver who left before the start is in the race")
  eq(#results, 1, "results for one race")
  local res = results[1]
  eq(res.byAdmin, false, "Bob isn't an admin")
  eq(order(res.groups), "Bob") eq(names(res.zero), "Alice", "no place") eq(names(res.players), "Alice,Bob", "players")
  eq(next(res.flags), nil, "leaving isn't a flag")
end)

test("a derby that runs out of time: the cars still going share first place", function()
  clock = clock + 60
  results = {}
  car[1] = { 0, 0 } car[2] = { 100, 0 } car[3] = { 200, 500 }
  esOnChat(3, "Boss", "/derby start 3")
  esOnChat(1, "Alice", "/derby join") esOnChat(2, "Bob", "/derby join")
  play(31) play(11)
  assert(all():find("GO! Wreck them!"), "never started: " .. all())
  esOnReset(2, 0)                                -- Bob is out; Alice and Boss keep driving until the time is up
  chats = {}
  play(181, function(i) car[1] = { i * 10, 0 } car[3] = { 200 + i * 10, 500 } end)
  assert(all():find("Time's up! Still going: Alice, Boss.", 1, true), "no time-out: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(res.kind, "derby") eq(res.what, "") eq(res.byAdmin, true)
  eq(order(res.groups), "Alice=Boss > Bob", "the two still going are tied, then the one who went out")
  eq(names(res.zero), "", "everyone has a place") eq(names(res.winners), "Alice,Boss") eq(names(res.players), "Alice,Bob,Boss")
  assert(res.secs >= 175 and res.secs <= 185, "seconds played: " .. tostring(res.secs))
end)

test("a derby with a winner: behind the winner, the last one out is ahead of the first one out", function()
  clock = clock + 60
  results = {}
  car[1] = { 0, 0 } car[2] = { 100, 0 } car[3] = { 200, 500 }
  esOnChat(3, "Boss", "/derby start 3")
  esOnChat(1, "Alice", "/derby join") esOnChat(2, "Bob", "/derby join")
  play(31) play(11)
  assert(all():find("GO! Wreck them!"), "never started: " .. all())
  esOnReset(2, 0)                                -- Bob is out first
  play(3, function(i) car[1] = { i * 10, 0 } car[3] = { 200 + i * 10, 500 } end)
  eq(#results, 0, "a result while two cars were still going")
  esOnChat(1, "Alice", "/derby leave")           -- then Alice gives up: Boss is the last one
  play(1, function() car[3] = { 300, 500 } end)
  assert(all():find("Boss is the last one standing", 1, true), "no winner: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(order(res.groups), "Boss > Alice > Bob", "the winner, then the last one out, then the first one out")
  eq(names(res.zero), "", "everyone has a place") eq(names(res.winners), "Boss") eq(names(res.players), "Alice,Bob,Boss")
end)

test("a derby where the last two go out at the same moment: they are tied, nobody won", function()
  clock = clock + 60
  results = {}
  car[1] = { 0, 0 } car[2] = { 100, 0 } car[3] = { 200, 500 }
  esOnChat(3, "Boss", "/derby start 3")
  esOnChat(1, "Alice", "/derby join") esOnChat(2, "Bob", "/derby join")
  play(31) play(11)
  esOnReset(2, 0)                                -- Bob is out first
  play(3, function(i) car[1] = { i * 10, 0 } car[3] = { 200 + i * 10, 500 } end)
  chats = {}
  esOnReset(3, 0) esOnReset(1, 0)                -- the last two wreck each other
  tick()
  assert(all():find("Demolition derby is over - nobody is left.", 1, true), "not over: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(order(res.groups), "Alice=Boss > Bob", "out together is a tie, whoever was checked first")
  eq(names(res.winners), "", "nobody was the last one standing") eq(names(res.zero), "")
end)

test("king of the hill: the same points is a tie, and no points is no place", function()
  clock = clock + 60
  results = {}
  players[4] = "Carol"
  car[1] = { 300, 0 } car[2] = { 600, 0 } car[3] = { 0, 0 } car[4] = { 900, 0 }
  esOnChat(3, "Boss", "/koth start 5")
  esOnChat(1, "Alice", "/koth join") esOnChat(2, "Bob", "/koth join") esOnChat(4, "Carol", "/koth join")
  play(31)
  assert(all():find("The hill is where Boss is now"), "no hill: " .. all())
  play(16, function() car[3] = { -300, 0 } end)  -- nobody is on the hill when it opens
  play(5, function() car[1] = { 0, 0 } end)      -- Alice holds it for 5 seconds, then Bob for 5, then Boss to the end
  play(5, function() car[1] = { 300, 0 } car[2] = { 0, 0 } end)
  chats = {}
  play(61, function() car[2] = { 600, 0 } car[3] = { 0, 0 } end)
  assert(all():find("Boss is the king of the hill with 60 points"), "no king: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(res.kind, "koth")
  eq(order(res.groups), "Boss > Alice=Bob", "by points, the same points tied")
  eq(names(res.zero), "Carol", "no points, no place") eq(names(res.winners), "Boss") eq(names(res.players), "Alice,Bob,Boss,Carol")
end)
players[4], car[4] = nil, nil

test("cops and robbers and the other party games tell who played and who won, without places", function()
  clock = clock + 60
  results = {}
  car[1] = { 0, 0, tim = 0 } car[2] = nil car[3] = { 100, 0, tim = 0 }
  esOnChat(1, "Alice", "/cnr start 3")
  esOnChat(1, "Alice", "/cnr join robber") esOnChat(3, "Boss", "/cnr join cop")
  wait(91)                                       -- 30 seconds to join, 30 of head start, 30 of chase
  for i = 1, 16 do car[1] = { 0, 0, v = 0, tim = 900 + i * 0.25 } car[3] = { 3, 0, v = 1, tim = 900 + i * 0.25 } tick() end
  assert(all():find("Cops win!"), "cops should win: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(res.kind, "cnr") eq(res.byAdmin, false, "Alice isn't an admin") eq(res.groups, nil, "no finishing order in cops and robbers")
  eq(names(res.players), "Alice,Boss") eq(names(res.winners), "Boss") eq(names(res.escaped), "") eq(names(res.zero), "")
  eq(#res.busts, 1) eq(res.busts[1].cop .. ">" .. res.busts[1].robber, "Boss>Alice", "the bust")
  assert(res.secs >= 25 and res.secs <= 35, "seconds since the head start: " .. tostring(res.secs))
  -- infection: the one who is IT can't reach anybody
  clock = clock + 60
  results = {}
  car[1] = { 0, 0 } car[2] = { 5000, 0 } car[3] = { -5000, 0 }
  esOnChat(3, "Boss", "/tag start 3")
  esOnChat(1, "Alice", "/tag join") esOnChat(2, "Bob", "/tag join")
  play(31 + 16 + 181)
  assert(all():find("Infection is over! Still free: "), "runners should win: " .. all())
  eq(#results, 1, "results for one game")
  res = results[1]
  eq(res.kind, "tag") eq(res.byAdmin, true) eq(res.groups, nil, "no finishing order in infection")
  eq(names(res.players), "Alice,Bob,Boss") eq(#res.winners, 2, "the two who stayed free")
end)

test("cops and robbers: the robbers who got away win; a busted robber who was made a cop doesn't", function()
  clock = clock + 60
  results = {}
  car[1] = { 0, 0, tim = 0 } car[2] = nil car[3] = { 5000, 0, tim = 0 }
  esOnChat(3, "Boss", "/cnr start 3")
  esOnChat(3, "Boss", "/cnr join cop") esOnChat(1, "Alice", "/cnr join robber")
  wait(30 + 30 + 181)                            -- the cop never gets near
  assert(all():find("Robbers win! Alice got away", 1, true), "robbers should win: " .. all())
  eq(#results, 1, "results for one game")
  local res = results[1]
  eq(res.kind, "cnr") eq(res.byAdmin, true, "Boss is an admin")
  eq(names(res.winners), "Alice") eq(names(res.escaped), "Alice") eq(#res.busts, 0) eq(names(res.players), "Alice,Boss")
  assert(res.secs >= 175 and res.secs <= 185, "seconds since the head start: " .. tostring(res.secs))
  -- a busted robber becomes a cop on this server: when the cops win, only the one who started as a cop won
  write("games.txt", "race=on\ncnr=on\ncnr_busted=cop\ntraps=on\nbadges=on\nseasons=off\n")
  clock = clock + 60
  results, chats = {}, {}
  car[1] = { 0, 0, tim = 0 } car[2] = { 2000, 0, tim = 0 } car[3] = { 5000, 0, tim = 0 }
  esOnChat(3, "Boss", "/cnr start 3")
  esOnChat(3, "Boss", "/cnr join cop") esOnChat(1, "Alice", "/cnr join robber") esOnChat(2, "Bob", "/cnr join robber")
  wait(61)
  for i = 1, 16 do
    car[1] = { 0, 0, v = 0, tim = 900 + i * 0.25 } car[2] = { 2000, 0, v = 0, tim = 900 + i * 0.25 } car[3] = { 3, 0, v = 1, tim = 900 + i * 0.25 }
    tick()
  end
  assert(all():find("Boss busted Alice! 1 robber left", 1, true), "no first bust: " .. all())
  eq(#results, 0, "a result while a robber was still free")
  for i = 17, 32 do
    car[1] = { 0, 0, v = 0, tim = 900 + i * 0.25 } car[2] = { 2000, 0, v = 0, tim = 900 + i * 0.25 } car[3] = { 2003, 0, v = 1, tim = 900 + i * 0.25 }
    tick()
  end
  write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=off\n")
  assert(all():find("Cops win!", 1, true), "cops should win: " .. all())
  eq(#results, 1, "results for one game")
  res = results[1]
  eq(names(res.winners), "Boss", "the cop who started as a cop") eq(names(res.players), "Alice,Bob,Boss") eq(#res.busts, 2, "busts")
  eq(names(res.escaped), "")
end)

test("a new badge is told to the listeners once, and a listener that fails stops nothing", function()
  badgesGot, results = {}, {}
  local shown = print
  print = function() end
  table.insert(G.onBadge, 1, function() error("boom") end)
  table.insert(G.onResult, 1, function() error("boom") end)
  local ok, err = pcall(function()
    G.give("Zed", "night_owl") G.give("Zed", "night_owl") G.give("Zed", "no_such_badge")
    G.emit({ kind = "hide" })
  end)
  table.remove(G.onBadge, 1) table.remove(G.onResult, 1)
  print = shown
  assert(ok, err)
  eq(table.concat(badgesGot, " "), "Zed:night_owl", "badges told")
  assert(all():find("Zed earned a badge: Night owl", 1, true), "the badge itself: " .. all())
  eq(#results, 1, "the listener after the broken one")
  eq(#results[1].players + #results[1].zero + #results[1].winners, 0, "missing lists are empty lists")
  eq(results[1].what, "") eq(results[1].secs, 0) eq(results[1].byAdmin, false)
end)

test("guests: the flag from the login, or what BeamMP says about the connection", function()
  eq(G.pidOf("bob"), 2) eq(G.pidOf("nobody"), nil) eq(G.pidOf(""), nil) eq(G.pidOf(nil), nil)
  esOnAuth("Alice", "", false, { ip = "1.2.3.4" })
  eq(G.isGuest(1), false) eq(G.guestNow("alice"), false) eq(G.isGuest(nil), false) eq(G.isGuest(99), false, "nobody with that id")
  esOnAuth("Alice", "", true, { ip = "1.2.3.4" })
  eq(G.isGuest(1), true, "a guest logged in under the name") eq(G.guestNow("alice"), true)
  esOnAuth("Ghost", "", true, { ip = "1.2.3.4" })
  eq(G.guestNow("ghost"), true, "not connected: the flag from the login")
  eq(G.guestNow("never seen"), false)
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  eq(G.isGuest(2), true, "BeamMP says this connection is a guest") eq(G.guestNow("bob"), true)
  eq(G.isGuest(1), false, "BeamMP says this connection isn't a guest")
  MP.IsPlayerGuest = function() error("no such player") end
  eq(G.isGuest(1), true, "a failing call falls back to the login flag")
  MP.IsPlayerGuest = function() return "yes" end
  eq(G.isGuest(2), false, "an answer that isn't true or false falls back to the login flag")
  MP.IsPlayerGuest = nil
  esOnAuth("Alice", "", false, { ip = "1.2.3.4" })
  eq(G.isGuest(1), false)
end)
MP.IsPlayerGuest = nil
for i = #G.onResult, 1, -1 do if G.onResult[i] == onResult then table.remove(G.onResult, i) end end
for i = #G.onBadge, 1, -1 do if G.onBadge[i] == onBadge then table.remove(G.onBadge, i) end end

-- ------------------------------------------------------------------ championship: leagues and tournaments
-- (the 1.18 championship - a games.txt and champ.tsv without any of the new settings - is tested further up)
local ID = { Alice = 1, Bob = 2, Boss = 3, Carol = 4 }
local CHAMP = "race=on\ncnr=off\ntraps=off\nbadges=on\nseasons=off\ntag=on\nderby=on\nkoth=on\nhide=on\nparty_minutes=3\nchamp=on\nchamp_name=Cup\n"
local function champ(extra, file)  -- the championship's settings, and champ.tsv (nil: leave it as it is)
  write("games.txt", CHAMP .. (extra or ""))
  if file then write("champ.tsv", file) end
  clock = clock + 20
  chats = {}
end
-- One lap of Ring. order: the drivers by finishing place (the starter drives only if he's in it).
-- how[name]: "far" (300 m from the line at GO), "fast" (a lap in 2.2 s) or "dnf" (never leaves the line).
-- mid: called once right after GO, before anyone drives.
local function race(starter, order, how, mid)
  how = how or {}
  clock = clock + 120
  car[ID[starter]] = nil
  for k, n in ipairs(order) do car[ID[n]] = { how[n] == "far" and -300 or -15, (k - 1) * 2, tim = 0 } end
  esOnChat(ID[starter], starter, "/race ring 1")
  for _, n in ipairs(order) do if n ~= starter then esOnChat(ID[n], n, "/race join") end end
  wait(37)
  assert(all():find("GO!", 1, true), "no GO: " .. all())
  if mid then mid() end
  local waitFor = false
  for i, p in ipairs(LAP) do
    for k, n in ipairs(order) do
      if how[n] == "dnf" then waitFor = true
      else car[ID[n]] = { p[1], p[2] + (k - 1) * 2, v = 30, tim = i * (how[n] == "fast" and 0.2 or (1 + k)) } end
    end
    tick()
  end
  if waitFor then wait(121) end      -- the race waits two minutes for whoever is still out there
  assert(all():find("Race results", 1, true), "the race didn't end: " .. all())
end
local function badgeOf(name) return read("badges.tsv"):find(name .. "\tchamp_win\t", 1, true) ~= nil end
local function logged(kind) return select(2, read("events.log"):gsub('"ev":"' .. kind .. '"', "")) end

test("a round needs enough players: fewer than the owner asked for adds nothing, and everyone is told", function()
  champ("champ_min=3\n", "")
  local before = logged("champround")
  race("Boss", { "Bob", "Boss" })
  assert(all():find("This race counts for Cup.", 1, true), "not announced at the start: " .. all())
  assert(all():find("Not enough players for championship points - 3 needed.", 1, true), "not told: " .. all())
  assert(not all():find("Championship points", 1, true), "points for a race with too few drivers: " .. all())
  eq(read("champ.tsv"), "", "a round was written")
  eq(logged("champround"), before, "a round in events.log")
  chats = {}
  race("Boss", { "Bob", "Boss", "Alice" }, { Alice = "dnf" })     -- three at the start: it counts, also for the one who didn't finish
  assert(all():find("Championship points: Bob +25, Boss +18. Leader: Bob 25.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\nAlice\t0\t1\t0\t0\n", "standings")
  chats = {}
  race("Alice", { "Alice" })                                      -- driving alone never counted: nothing is said about it
  assert(not all():find("counts for", 1, true) and not all():find("Not enough players", 1, true), "a solo race: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\nAlice\t0\t1\t0\t0\n", "standings after a solo race")
end)

test("only games started by an admin count, when the owner says so", function()
  champ("champ_count=admins\n", "")
  race("Bob", { "Bob", "Alice" })
  assert(not all():find("counts for", 1, true) and not all():find("Championship points", 1, true), "a player's race counted: " .. all())
  eq(read("champ.tsv"), "", "a round was written")
  chats = {}
  race("Boss", { "Bob", "Alice" })                                -- the admin starts it and watches
  assert(all():find("This race counts for Cup.", 1, true), "not announced: " .. all())
  assert(all():find("Championship points: Bob +25, Alice +18. Leader: Bob 25.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBob\t25\t1\t1\t1\nAlice\t18\t1\t0\t1\n", "standings")
  local ev = lastEvent("champround")
  assert(ev:find('"ev":"champround","id":"","name":"Cup","round":1,"of":0,"kind":"race","what":"Ring",' ..
    '"rows":[{"name":"Bob","place":1,"pts":25},{"name":"Alice","place":2,"pts":18}],' ..
    '"top":[{"name":"Bob","pts":25},{"name":"Alice","pts":18}]}', 1, true), "the round in events.log: " .. ev)
end)

test("a tournament: /champ join while sign-up is open - not a guest, not twice in 10 seconds, not once it runs", function()
  players[4] = "Carol"
  champ("champ_id=abcdef0123\nchamp_format=cup\nchamp_total=2\nchamp_state=signup\n", "")
  esOnChat(2, "Bob", "/champ help")
  eq(to(2)[1], "/champ join - sign up for the tournament. /champ - standings.")
  esOnChat(2, "Bob", "/champ leave")
  eq(to(2)[2], "You're not playing.", "leaving without being in")
  esOnChat(2, "Bob", "/champ join")
  eq(to(2)[3], "You are in Cup. Rounds start when the admin begins the tournament.")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nBob\t0\t0\t0\t0\n", "a signed-up player is a row of zeros")
  esOnChat(2, "Bob", "/champ leave")
  eq(to(2)[4], "Wait a moment before changing this again.", "in and out within 10 seconds")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nBob\t0\t0\t0\t0\n")
  clock = clock + 11
  esOnChat(2, "Bob", "/champ leave")
  eq(to(2)[5], "You left Cup.")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\n", "the row is gone")
  clock = clock + 11
  esOnChat(2, "Bob", "/CHAMP Join") esOnChat(1, "Alice", "/championship join")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\n")
  clock = clock + 11
  esOnChat(2, "Bob", "/champ join")
  eq(to(2)[#to(2)], "You are in Cup. Rounds start when the admin begins the tournament.", "already in: told again")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\n", "signed up twice")
  MP.IsPlayerGuest = function(pid) return pid == 4 end
  esOnChat(4, "Carol", "/champ join")
  MP.IsPlayerGuest = nil
  eq(to(4)[1], "Guests can't sign up - log in with a BeamMP account.")
  assert(not read("champ.tsv"):find("Carol", 1, true), "a guest signed up")
  chats = {}
  esOnChat(1, "Alice", "/champ")
  eq(to(1)[1], "Cup - round 0 of 2: 1) Alice 0   2) Bob 0", "the standings during sign-up")
  eq(to(1)[2], "/champ join - sign up for the tournament. /champ - standings.")
  race("Boss", { "Bob", "Alice" })                                -- sign-up is still open: no round yet
  assert(not all():find("counts for", 1, true), "a round during sign-up: " .. all())
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\n")
  -- the list is full at 64
  local full = { "#rounds\t0", "#id\tabcdef0123" }
  for i = 1, 64 do full[#full + 1] = string.format("P%02d\t0\t0\t0\t0", i) end
  write("champ.tsv", table.concat(full, "\n") .. "\n")
  chats = {}
  esOnChat(3, "Boss", "/champ join")
  eq(to(3)[1], "Cup is full.")
  eq(read("champ.tsv"), table.concat(full, "\n") .. "\n", "a 65th row")
  -- the owner started it: sign-up is closed
  champ("champ_id=abcdef0123\nchamp_format=cup\nchamp_total=2\nchamp_state=running\n",
    "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\n")
  esOnChat(3, "Boss", "/champ join") esOnChat(2, "Bob", "/champ leave")
  eq(to(3)[1], "Sign-up for Cup is closed.") eq(to(2)[1], "Sign-up for Cup is closed.")
  eq(read("champ.tsv"), "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\n")
end)

test("a tournament: a driver who didn't sign up is skipped in the places, and it ends by itself after the last round", function()
  players[4] = "Carol"
  champ("champ_id=abcdef0123\nchamp_format=cup\nchamp_total=2\nchamp_state=running\nchamp_min=3\n",
    "#rounds\t0\n#id\tabcdef0123\nAlice\t0\t0\t0\t0\nBob\t0\t0\t0\t0\nBoss\t0\t0\t0\t0\n")
  assert(not badgeOf("Bob"), "the trophy badge before the tournament")
  race("Boss", { "Carol", "Bob", "Boss", "Alice" })               -- Carol is first over the line, but isn't in the tournament
  assert(all():find("This race counts for Cup - round 1 of 2.", 1, true), "not announced: " .. all())
  assert(all():find("Carol finishes P1", 1, true), "the race itself changed: " .. all())
  assert(all():find("Championship points: Bob +25, Boss +18, Alice +15. Leader: Bob 25.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\nAlice\t15\t1\t0\t1\n", "after round 1")
  eq(logged("champ"), 0, "over after one round of two")
  chats = {}
  esOnChat(1, "Alice", "/champ")
  eq(to(1)[1], "Cup - round 1 of 2: 1) Bob 25   2) Boss 18   3) Alice 15")
  race("Boss", { "Alice", "Bob", "Boss" })
  assert(all():find("This race counts for Cup - round 2 of 2.", 1, true), "not announced: " .. all())
  assert(all():find("Bob wins Cup with 43 points!", 1, true), "no winner: " .. all())
  assert(all():find("Cup is over. Final: 1) Bob 43   2) Alice 40   3) Boss 33", 1, true), "no final standings: " .. all())
  local t = read("champ.tsv")
  assert(t:find("^#rounds\t2\n#id\tabcdef0123\n#done\t%d+\trounds\nBob\t43\t2\t1\t2\nAlice\t40\t2\t1\t2\nBoss\t33\t2\t0\t2\n$"), "the finished file: " .. t)
  local ev = lastEvent("champ")
  assert(ev:find('"ev":"champ","id":"abcdef0123","name":"Cup","format":"cup","rounds":2,"why":"rounds","winner":"Bob","badge":true,' ..
    '"top":[{"name":"Bob","pts":43,"wins":1},{"name":"Alice","pts":40,"wins":1},{"name":"Boss","pts":33,"wins":0}]}', 1, true), "the end in events.log: " .. ev)
  assert(badgeOf("Bob") and all():find("Bob earned a badge: Trophy winner", 1, true), "no trophy badge: " .. all())
  -- it's over: the next race gives nothing, and the timer doesn't end it a second time
  chats = {}
  race("Boss", { "Alice", "Bob", "Boss" })
  wait(12)
  assert(not all():find("counts for", 1, true) and not all():find("Championship points", 1, true) and not all():find("wins Cup", 1, true),
    "a round after the end: " .. all())
  eq(read("champ.tsv"), t, "the finished standings changed")
  esOnChat(1, "Alice", "/champ")
  eq(to(1)[#to(1)], "Cup - round 2 of 2: 1) Bob 43   2) Alice 40   3) Boss 33", "the final standings stay readable")
end)

test("the owner ends it on the dashboard: over within seconds; no trophy after one round or with two players", function()
  local function asked(id, file)
    champ("champ_id=" .. id .. "\n", file)
    wait(12)
    eq(read("champ.tsv"), file, "ended without being asked")
    write("games.txt", CHAMP .. "champ_id=" .. id .. "\nchamp_finish=" .. clock .. "\n")
    chats = {}
    wait(16)
  end
  -- two players, two rounds
  asked("aaaa1111", "#rounds\t2\n#id\taaaa1111\nBoss\t43\t2\t1\t2\nBob\t36\t2\t1\t2\n")
  assert(read("champ.tsv"):find("^#rounds\t2\n#id\taaaa1111\n#done\t%d+\tasked\nBoss\t43\t2\t1\t2\nBob\t36\t2\t1\t2\n$"), "not finished: " .. read("champ.tsv"))
  assert(all():find("Boss wins Cup with 43 points!", 1, true) and all():find("Cup is over. Final: 1) Boss 43   2) Bob 36", 1, true), "not announced: " .. all())
  local ev = lastEvent("champ")
  assert(ev:find('"id":"aaaa1111","name":"Cup","format":"league","rounds":2,"why":"asked","winner":"Boss","badge":false,', 1, true), "the end in events.log: " .. ev)
  assert(not badgeOf("Boss"), "a trophy for beating one player")
  local n = logged("champ")
  wait(30)
  eq(logged("champ"), n, "ended twice")
  -- three players, one round
  asked("bbbb2222", "#rounds\t1\n#id\tbbbb2222\nAlice\t25\t1\t1\t1\nBob\t18\t1\t0\t1\nBoss\t15\t1\t0\t1\n")
  ev = lastEvent("champ")
  assert(ev:find('"id":"bbbb2222"', 1, true) and ev:find('"winner":"Alice","badge":false,', 1, true), "the end in events.log: " .. ev)
  assert(not badgeOf("Alice"), "a trophy after one round")
  -- three players, two rounds, but the third never drove a round (signed up only)
  asked("cccc3333", "#rounds\t2\n#id\tcccc3333\nAlice\t50\t2\t2\t2\nBob\t36\t2\t0\t2\nBoss\t0\t0\t0\t0\n")
  assert(lastEvent("champ"):find('"id":"cccc3333"', 1, true) and not badgeOf("Alice"), "a trophy with two players who drove")
  -- three players, two rounds: the trophy
  asked("dddd4444", "#rounds\t2\n#id\tdddd4444\nAlice\t50\t2\t2\t2\nBob\t36\t2\t0\t2\nBoss\t30\t2\t0\t2\n")
  ev = lastEvent("champ")
  assert(ev:find('"id":"dddd4444"', 1, true) and ev:find('"winner":"Alice","badge":true,', 1, true), "the end in events.log: " .. ev)
  assert(badgeOf("Alice"), "no trophy")
  -- nobody has driven a round: nothing to finish here (the dashboard just closes it)
  asked("eeee5555", "#rounds\t0\n#id\teeee5555\nAlice\t0\t0\t0\t0\n")
  eq(read("champ.tsv"), "#rounds\t0\n#id\teeee5555\nAlice\t0\t0\t0\t0\n", "finished without a round")
  G.champFinish("asked") G.champFinish("rounds")
  eq(read("champ.tsv"), "#rounds\t0\n#id\teeee5555\nAlice\t0\t0\t0\t0\n", "finished without a round")
  assert(not lastEvent("champ"):find("eeee5555", 1, true), "an end without a round in events.log")
  -- the end is checked against the settings as they are now, not against a copy from a few seconds ago
  local file = "#rounds\t2\n#id\tffff6666\nAlice\t50\t2\t2\t2\nBob\t36\t2\t0\t2\nBoss\t30\t2\t0\t2\n"
  champ("champ_id=ffff6666\n", file)
  G.cfgNow()
  G.cfg.champ_finish = clock
  G.champPoll(clock)
  eq(read("champ.tsv"), file, "ended although the settings don't ask for it")
end)

test("demolition derby and king of the hill can give points: a tie gets the lower place, no hill points no championship points", function()
  players[4] = "Carol"
  champ("champ_games=derby,koth\ntraps=on\n", "")                 -- (speed traps on, so the cars are looked at while players join)
  race("Boss", { "Bob", "Alice" })                                -- races aren't on the list
  assert(not all():find("counts for", 1, true), "a race counted: " .. all())
  eq(read("champ.tsv"), "")
  -- a derby that runs out of time with two cars still going
  clock = clock + 60
  chats = {}
  car[1] = { 0, 0 } car[2] = { 100, 0 } car[3] = { 200, 500 } car[4] = nil
  esOnChat(3, "Boss", "/derby start 3")
  esOnChat(1, "Alice", "/derby join") esOnChat(2, "Bob", "/derby join")
  play(31) play(11)
  assert(all():find("This game counts for Cup.", 1, true), "not announced: " .. all())
  esOnReset(2, 0)
  play(181, function(i) car[1] = { i * 10, 0 } car[3] = { 200 + i * 10, 500 } end)
  assert(all():find("Time's up! Still going: Alice, Boss.", 1, true), "no time-out: " .. all())
  assert(all():find("Championship points: Alice +18, Boss +18, Bob +15. Leader: Alice 18.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nAlice\t18\t1\t0\t1\nBoss\t18\t1\t0\t1\nBob\t15\t1\t0\t1\n", "two share first: second-place points, no win")
  -- king of the hill: Boss 60 points, Alice and Bob 5 each, Carol none
  clock = clock + 60
  chats = {}
  car[1] = { 300, 0 } car[2] = { 600, 0 } car[3] = { 0, 0 } car[4] = { 900, 0 }
  esOnChat(3, "Boss", "/koth start 5")
  esOnChat(1, "Alice", "/koth join") esOnChat(2, "Bob", "/koth join") esOnChat(4, "Carol", "/koth join")
  play(31)
  assert(all():find("This game counts for Cup.", 1, true), "not announced: " .. all())
  play(16, function() car[3] = { -300, 0 } end)
  play(5, function() car[1] = { 0, 0 } end)
  play(5, function() car[1] = { 300, 0 } car[2] = { 0, 0 } end)
  play(61, function() car[2] = { 600, 0 } car[3] = { 0, 0 } end)
  assert(all():find("Boss is the king of the hill with 60 points", 1, true), "no king: " .. all())
  assert(all():find("Championship points: Boss +25, Alice +15, Bob +15. Leader: Boss 43.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t2\nBoss\t43\t2\t1\t2\nAlice\t33\t2\t0\t2\nBob\t30\t2\t0\t2\nCarol\t0\t1\t0\t0\n", "standings")
  local ev = lastEvent("champround")
  assert(ev:find('"round":2,"of":0,"kind":"koth","what":"","rows":[{"name":"Boss","place":1,"pts":25},{"name":"Alice","place":3,"pts":15},' ..
    '{"name":"Bob","place":3,"pts":15},{"name":"Carol","place":0,"pts":0}]', 1, true), "the round in events.log: " .. ev)
  -- infection never counts, whatever the settings say
  champ("champ_games=tag,hide,cnr,derby\ntraps=on\n", nil)
  clock = clock + 60
  car[1] = { 0, 0 } car[2] = { 5000, 0 } car[3] = { -5000, 0 } car[4] = nil
  esOnChat(3, "Boss", "/tag start 3")
  esOnChat(1, "Alice", "/tag join") esOnChat(2, "Bob", "/tag join")
  play(31 + 16 + 181)
  assert(all():find("Infection is over!", 1, true), "infection didn't end: " .. all())
  assert(not all():find("counts for", 1, true) and not all():find("Championship points", 1, true), "infection counted: " .. all())
  assert(read("champ.tsv"):find("^#rounds\t2\n"), "a round for infection")
end)

test("a driver who started far from the line, or was faster than any car, gets no points - the round still counts", function()
  players[4] = "Carol"
  champ("", "")
  race("Boss", { "Bob", "Carol", "Boss", "Alice" }, { Bob = "fast", Carol = "far" })
  assert(table.concat(to(4), " "):find("You are too far from the start line - this race won't count for you.", 1, true), "Carol wasn't told")
  assert(all():find("Bob finishes P1", 1, true) and all():find("Carol finishes P2", 1, true), "the race itself changed: " .. all())
  assert(all():find("Championship points: Boss +25, Alice +18. Leader: Boss 25.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBoss\t25\t1\t1\t1\nAlice\t18\t1\t0\t1\nBob\t0\t1\t0\t0\nCarol\t0\t1\t0\t0\n", "standings")
  local ev = lastEvent("champround")
  assert(ev:find('"rows":[{"name":"Boss","place":1,"pts":25},{"name":"Alice","place":2,"pts":18},{"name":"Bob","place":0,"pts":0},' ..
    '{"name":"Carol","place":0,"pts":0}]', 1, true), "the round in events.log: " .. ev)
end)

test("guests score only when the owner lets them", function()
  players[4] = "Carol"
  MP.IsPlayerGuest = function(pid) return pid == 4 end
  champ("champ_guests=off\n", "")
  race("Boss", { "Carol", "Bob", "Boss" })
  assert(all():find("Championship points: Bob +25, Boss +18. Leader: Bob 25.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "a guest in the standings")
  champ("champ_guests=on\n", "")
  race("Boss", { "Carol", "Bob", "Boss" })
  MP.IsPlayerGuest = nil
  eq(read("champ.tsv"), "#rounds\t1\nCarol\t25\t1\t1\t1\nBob\t18\t1\t0\t1\nBoss\t15\t1\t0\t1\n", "guests allowed")
end)

test("the standings belong to one championship: another one's file counts as empty, a file from 1.18 is taken over", function()
  champ("champ_id=abcdef0123\n", "#rounds\t7\n#id\t99999999\n#done\t5\trounds\nZed\t99\t7\t7\t7\n")
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "Cup - no races yet. Every race with 2 or more drivers gives points.", "another championship's standings were shown")
  race("Boss", { "Bob", "Boss" })
  assert(all():find("This race counts for Cup.", 1, true), "the other championship's end stopped this one: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "started from nothing")
  -- a file without an id: the championship that was running before the update
  champ("champ_id=abcdef0123\n", "#rounds\t1\nBoss\t25\t1\t1\t1\nBob\t18\t1\t0\t1\n")
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "Cup after 1 race: 1) Boss 25   2) Bob 18")
  race("Boss", { "Bob", "Boss" })
  eq(read("champ.tsv"), "#rounds\t2\n#id\tabcdef0123\nBob\t43\t2\t1\t2\nBoss\t43\t2\t1\t2\n", "taken over, with the id")
  -- lines that start with # are never players, and equal points and wins go by podiums
  champ("", "#rounds\t3\n#later\tx\t5\n#id\t\nAlice\t10\t3\t1\t1\nBob\t10\t3\t1\t2\n")
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "Cup after 3 races: 1) Bob 10   2) Alice 10")
  -- without a file at all
  os.remove(DIR .. "champ.tsv")
  chats = {}
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "Cup - no races yet. Every race with 2 or more drivers gives points.")
  champ("champ_min=3\n", nil)
  esOnChat(2, "Bob", "/champ")
  eq(to(2)[1], "Cup - no rounds played yet.", "the old sentence would be wrong with 3 needed")
end)

test("a game counts for the championship it was started for: not for the next one, and not once that one is over", function()
  -- the owner starts a new championship while a race is on: that race was started for the old one
  champ("champ_id=aaaa1111\n", "")
  race("Boss", { "Bob", "Boss" }, nil, function()
    assert(all():find("This race counts for Cup.", 1, true), "not announced: " .. all())
    write("games.txt", CHAMP .. "champ_id=bbbb2222\n")
    write("champ.tsv", "")
  end)
  assert(not all():find("Championship points", 1, true), "points in the new championship: " .. all())
  eq(read("champ.tsv"), "", "a round in the new championship")
  -- the owner ends it while a race is on: the standings were final before that race finished
  champ("champ_id=cccc3333\n", "#rounds\t1\n#id\tcccc3333\nBoss\t25\t1\t1\t1\nBob\t18\t1\t0\t1\n")
  local final = nil
  race("Boss", { "Bob", "Boss" }, nil, function()
    write("games.txt", CHAMP .. "champ_id=cccc3333\nchamp_finish=" .. clock .. "\n")
    wait(16)
    final = read("champ.tsv")
    assert(final:find("\n#done\t%d+\tasked\n"), "not finished: " .. final)
  end)
  assert(not all():find("Championship points", 1, true), "points after the end: " .. all())
  eq(read("champ.tsv"), final, "the final standings changed")
  -- the owner has already asked to end it (no round yet, so the dashboard closes it): a race that starts now doesn't count
  champ("champ_id=dddd4444\nchamp_finish=" .. clock .. "\n", "")
  race("Boss", { "Bob", "Boss" })
  assert(not all():find("counts for", 1, true) and not all():find("Championship points", 1, true), "a round while it is ending: " .. all())
  eq(read("champ.tsv"), "", "a round while it is ending")
end)

test("the championship's settings: a games.txt from 1.18 means 1.18, and anything out of range falls back to something safe", function()
  local function cfg(text) write("games.txt", "race=on\nchamp=on\nchamp_name=Cup\n" .. text) G.cfgNow() return G.cfg end
  local function games(c) local o = {} for k in pairs(c.champ_games) do o[#o + 1] = k end table.sort(o) return table.concat(o, ",") end
  local c = cfg("")
  eq(c.champ_id, "") eq(c.champ_format, "league") eq(c.champ_total, 0) eq(games(c), "race") eq(c.champ_min, 2)
  eq(c.champ_count, "all") eq(c.champ_guests, true) eq(c.champ_state, "running") eq(c.champ_finish, 0)
  c = cfg("champ_id=../../etc\nchamp_format=knockout\nchamp_total=999\nchamp_games=tag,hide,cnr\nchamp_min=1000\nchamp_count=nobody\n" ..
    "champ_guests=maybe\nchamp_state=paused\nchamp_finish=-5\n")
  eq(c.champ_id, "", "an id that isn't one") eq(c.champ_format, "league") eq(c.champ_total, 20, "more than 20 rounds")
  eq(games(c), "race", "games without a finishing order") eq(c.champ_min, 8, "more than 8 players needed") eq(c.champ_count, "all")
  eq(c.champ_guests, true) eq(c.champ_state, "running") eq(c.champ_finish, 0, "a time before 1970")
  c = cfg("champ_id=ABCDEF0123\nchamp_format=cup\nchamp_total=1\nchamp_games=koth, derby,tag\nchamp_min=0\nchamp_count=admins\n" ..
    "champ_guests=off\nchamp_state=signup\nchamp_finish=1e999\n")
  eq(c.champ_id, "abcdef0123") eq(c.champ_format, "cup") eq(c.champ_total, 0, "one round isn't a tournament") eq(games(c), "derby,koth")
  eq(c.champ_min, 2, "fewer than 2 players needed") eq(c.champ_count, "admins") eq(c.champ_guests, false) eq(c.champ_state, "signup")
  eq(c.champ_finish, 100000000000)
  c = cfg("champ_id=abcdef0\nchamp_total=2.9\nchamp_min=3.7\nchamp_finish=12.5\n")
  eq(c.champ_id, "", "7 characters") eq(c.champ_total, 2) eq(c.champ_min, 3) eq(c.champ_finish, 12)
  for _, k in ipairs({ "champ_total", "champ_min", "champ_finish" }) do eq(math.type(c[k]), "integer", k) end
  eq(cfg("champ_id=abcdef0123456\n").champ_id, "", "13 characters")
  eq(cfg("champ_total=x\nchamp_min=\nchamp_finish=soon\n").champ_total, 0) eq(G.cfg.champ_min, 2) eq(G.cfg.champ_finish, 0)
  -- only a tournament has a sign-up: a league that says "signup" still scores (nobody could ever start it)
  eq(cfg("champ_state=signup\n").champ_state, "running", "a league waiting for a sign-up")
  eq(cfg("champ_state=signup\nchamp_format=cup\n").champ_state, "signup", "the order of the lines mattered")
  champ("champ_state=signup\n", "")
  race("Boss", { "Bob", "Boss" })
  eq(read("champ.tsv"), "#rounds\t1\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "a league with a sign-up gave no points")
end)

test("points: the owner's scale, a podium for the first three only, and nobody twice in one round", function()
  players[4] = "Carol"
  champ("champ_points=simple\n", "")
  race("Boss", { "Bob", "Boss", "Alice", "Carol" })
  assert(all():find("Championship points: Bob +10, Boss +8, Alice +6, Carol +5. Leader: Bob 10.", 1, true), "points: " .. all())
  eq(read("champ.tsv"), "#rounds\t1\nBob\t10\t1\t1\t1\nBoss\t8\t1\t0\t1\nAlice\t6\t1\t0\t1\nCarol\t5\t1\t0\t0\n", "standings")
  -- a result that names a player twice (whatever the spelling) counts the first place only
  champ("champ_id=abcdef0123\n", "")
  G.champRound({ tag = "abcdef0123", kind = "race", what = "Ring", groups = { { "Bob" }, { "bob" }, { "Boss" } }, zero = { "BOSS", "Bob" } })
  eq(read("champ.tsv"), "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "a player twice in one round")
  -- a result without a mark, or with another championship's, is nobody's round
  G.champRound({ kind = "race", what = "Ring", groups = { { "Alice" }, { "Bob" } }, zero = {} })
  G.champRound({ tag = "legacy", kind = "race", what = "Ring", groups = { { "Alice" }, { "Bob" } }, zero = {} })
  G.champRound({ tag = "abcdef0123", kind = "cnr", what = "", zero = { "Alice", "Bob" } })
  eq(read("champ.tsv"), "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\nBoss\t18\t1\t0\t1\n", "a round that wasn't this championship's")
end)

test("a crowd: a league stops at 500 players, and events.log gets 20 rows and the top 10 of a round, the top 20 of the end", function()
  champ("champ_id=abcdef0123\n", "")
  local function count(ev, key) return select(2, (ev:match('"' .. key .. '":(%b[])') or ""):gsub('"name"', "")) end
  local groups = {}
  for i = 1, 30 do groups[i] = { string.format("D%02d", i) } end
  G.champRound({ tag = "abcdef0123", kind = "race", what = "Ring", groups = groups, zero = { "Z1", "Z2" } })
  local ev = lastEvent("champround")
  eq(count(ev, "rows"), 20, "rows of the round in events.log") eq(count(ev, "top"), 10, "top of the round in events.log")
  eq(select(2, read("champ.tsv"):gsub("\n", "\n")), 34, "32 players and two header lines")
  -- 499 in the standings: one more gets in, the next ones don't - and they get no points said in the chat either
  local full = { "#rounds\t1", "#id\tabcdef0123" }
  for i = 1, 499 do full[#full + 1] = string.format("P%03d\t1\t1\t0\t0", i) end
  write("champ.tsv", table.concat(full, "\n") .. "\n")
  chats = {}
  G.champRound({ tag = "abcdef0123", kind = "race", what = "Ring", groups = { { "New1" }, { "New2" }, { "P001" } }, zero = { "New3" } })
  local text = read("champ.tsv")
  eq(select(2, text:gsub("\n", "\n")), 502, "500 players and two header lines")
  assert(text:find("\nNew1\t25\t1\t1\t1\n", 1, true) and text:find("\nP001\t16\t2\t0\t1\n", 1, true), "the round wasn't counted")
  assert(not text:find("New2", 1, true) and not text:find("New3", 1, true), "a 501st player")
  assert(all():find("Championship points: New1 +25, P001 +15. Leader: New1 25.", 1, true), "points: " .. all())
  -- the end: the first 20 in events.log
  write("games.txt", CHAMP .. "champ_id=abcdef0123\nchamp_finish=" .. clock .. "\n")
  G.champFinish("asked")
  ev = lastEvent("champ")
  assert(ev:find('"id":"abcdef0123"', 1, true) and ev:find('"winner":"New1","badge":true,"top":[{"name":"New1","pts":25,"wins":1},', 1, true), "the end: " .. ev)
  eq(count(ev, "top"), 20, "top of the end in events.log")
  assert(badgeOf("New1"), "no trophy")
end)

test("no trophy while badges are switched off, and no sign-up once it is over", function()
  champ("badges=off\nchamp_id=abcdef0123\nchamp_finish=" .. clock .. "\n", "#rounds\t2\n#id\tabcdef0123\nZed\t50\t2\t2\t2\nBob\t36\t2\t0\t2\nBoss\t30\t2\t0\t2\n")
  G.champFinish("asked")
  local ev = lastEvent("champ")
  assert(ev:find('"winner":"Zed","badge":false,', 1, true), "the end in events.log: " .. ev)
  assert(all():find("Zed wins Cup with 50 points!", 1, true) and not all():find("earned a badge", 1, true), "said: " .. all())
  assert(not badgeOf("Zed"), "a badge although badges are off")
  -- a tournament whose file says it is finished takes nobody, whatever the settings say about its sign-up
  local file = "#rounds\t0\n#id\tabcdef0123\n#done\t5\tasked\nAlice\t0\t0\t0\t0\n"
  champ("champ_id=abcdef0123\nchamp_format=cup\nchamp_total=2\nchamp_state=signup\n", file)
  esOnChat(2, "Bob", "/champ join") esOnChat(1, "Alice", "/champ leave")
  eq(to(2)[1], "Sign-up for Cup is closed.") eq(to(1)[1], "Sign-up for Cup is closed.")
  eq(read("champ.tsv"), file, "the finished file changed")
end)

test("the standings file is swapped in one step where the system can do that, and a write that fails loses nothing", function()
  local old = "#rounds\t1\n#id\tabcdef0123\nBob\t25\t1\t1\t1\n"
  local new = "#rounds\t2\n#id\tabcdef0123\nBob\t30\t2\t1\t2\n"
  local function put() return G.champWrite({ { name = "Bob", pts = 30, races = 2, wins = 1, pod = 2 } }, 2, "abcdef0123") end
  local realRename, realRemove, removed = os.rename, os.remove, 0
  local function there(p) local f = io.open(p, "r") if f then f:close() end return f ~= nil end
  local function windows(a, b) if there(b) then return nil, "File exists" end return realRename(a, b) end
  local function run(rename, remove)
    write("champ.tsv", old)
    removed = 0
    os.rename, os.remove = rename, remove
    local ok, res = pcall(put)
    os.rename, os.remove = realRename, realRemove
    assert(ok, res)
    return res
  end
  local function counted(p) if p == G.F.champ then removed = removed + 1 end return realRemove(p) end
  -- Linux and Mac: a rename replaces the file, so the old one is never deleted first
  eq(run(function(a, b) realRemove(b) return realRename(a, b) end, counted), true)
  eq(removed, 0, "deleted before the new one was in place") eq(read("champ.tsv"), new)
  -- Windows: a rename refuses while the old file is there
  eq(run(windows, counted), true)
  eq(removed, 1) eq(read("champ.tsv"), new)
  -- Windows, while the dashboard is reading the file: it can't be deleted. Nothing is written, and the caller is told
  eq(run(windows, function(p) if p == G.F.champ then return nil, "Permission denied" end return realRemove(p) end), false)
  eq(read("champ.tsv"), old, "the standings after a write that failed")
  -- ... so a round then isn't announced as counted, and the next one works again
  champ("champ_id=abcdef0123\n", old)
  os.rename, os.remove = windows, function(p) if p == G.F.champ then return nil, "Permission denied" end return realRemove(p) end
  local ok, err = pcall(G.champRound, { tag = "abcdef0123", kind = "race", what = "Ring", groups = { { "Bob" }, { "Boss" } }, zero = {} })
  os.rename, os.remove = realRename, realRemove
  assert(ok, err)
  assert(not all():find("Championship points", 1, true), "points said for a round that wasn't saved: " .. all())
  eq(read("champ.tsv"), old)
  G.champRound({ tag = "abcdef0123", kind = "race", what = "Ring", groups = { { "Bob" }, { "Boss" } }, zero = {} })
  eq(read("champ.tsv"), "#rounds\t2\n#id\tabcdef0123\nBob\t50\t2\t2\t2\nBoss\t18\t1\t0\t1\n")
  os.remove(DIR .. "champ.tsv.tmp")
end)
players[4], car[4] = nil, nil
MP.IsPlayerGuest = nil
os.remove(DIR .. "champ.tsv")
write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=off\n")

-- ------------------------------------------------------------------ credits and garage
local E = G.eco
local MONEY = "on=on\nminute=0\nrace_finish=10\nrace_win=25\nrace_podium=10\ncnr_play=10\ncnr_bust=15\ncnr_escape=25\n" ..
              "party_play=5\nparty_win=20\nbadge=20\nstart=0\ncap_play=240\ncap_games=500\nadmins_free=on\n"
local PRICES = "price=pickup\t50\nprice=etk800\t100\nprice=etkc\t80\nprice=Pigeon\t10\n"      -- vehicles.txt blocks the pigeon
local VEH = "on=on\ncooldown=0\nspam=3\nexempt=on\nblock=cones\tprops are off\nblock=Pigeon\n"
local function money(text) write("money.txt", text) E.cfgAt = -1e9 chats = {} end
local function bal(name) local r = E.w[name:lower()] return r and r.bal or 0 end
local function exists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local function fresh()             -- no wallet, no garage, no owner's changes: the first start with credits
  for _, f in ipairs({ "wallet.tsv", "garage.tsv", "walletops.tsv", "wallet.tsv.tmp", "garage.tsv.tmp", "wallet.bak.tsv", "garage.bak.tsv" }) do
    os.remove(DIR .. f)
  end
  E.load()
  E.win, E.pos, E.quote, E.stamp, E.paidBadge, E.capSaid, E.lockAt = {}, {}, {}, {}, {}, {}, {}
end
local function ops(text) write("walletops.tsv", text) E.opsT = -1e9 tick() end
local function cmd(id, msg)        -- 2 seconds apart: one money command per 2 seconds per player
  clock = clock + 2
  chats = {}
  local r = esOnChat(id, players[id], msg)
  return table.concat(to(id), " | "), r
end
-- One lap of Ring that takes `secs` seconds of the server's clock; the drivers finish in the order given.
local function moneyRace(order, secs)
  clock = clock + 120
  for k, n in ipairs(order) do car[ID[n]] = { -15, (k - 1) * 2, tim = 0 } end
  esOnChat(ID[order[1]], order[1], "/race ring 1")
  for k = 2, #order do esOnChat(ID[order[k]], order[k], "/race join") end
  wait(37)
  assert(all():find("GO!", 1, true), "no GO: " .. all())
  chats = {}
  for i, p in ipairs(LAP) do
    clock = clock + math.floor(secs * i / #LAP) - math.floor(secs * (i - 1) / #LAP)
    for k, n in ipairs(order) do car[ID[n]] = { p[1], p[2] + (k - 1) * 2, v = 30, tim = i * (3 + k * 0.01) } end
    tick()
  end
  assert(all():find("Race results", 1, true), "the race didn't end: " .. all())
end

test("credits off: a priced car spawns, nothing is written, /money says so and /shop stays free for other plugins", function()
  fresh()
  money("on=off\n" .. PRICES)
  car[1], car[2], car[3] = nil, nil, nil
  eq(esVehSpawn(1, 5, spawnData(1, 5, "pickup")), 0, "a priced car while credits are off")
  local t, r = cmd(1, "/money")
  eq(r, 1) eq(t, "Credits are turned off on this server.")
  t, r = cmd(1, "/shop")
  eq(r, nil, "/shop taken while credits are off") eq(t, "")
  G.cfgNow()
  eq(G.scoring(), false, "credits off and no championship")
  for s = 1, 70 do clock = clock + 1 car[1] = { s * 4, 900, tim = s } tick(4) end
  G.emit({ kind = "race", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } } })
  eq(next(E.w), nil, "credits paid while off")
  eq(exists("wallet.tsv"), false, "wallet.tsv written while off") eq(exists("garage.tsv"), false)
  -- midnight on a server that never used credits: still no files
  clock = clock + 86400
  wait(15)
  eq(exists("wallet.tsv"), false, "wallet.tsv written at the day change while off") eq(exists("garage.tsv"), false)
  eq(exists("wallet.bak.tsv"), false, "a copy of nothing at the day change") eq(exists("garage.bak.tsv"), false)
  esOnChat(1, "Alice", "/help")
  assert(not table.concat(to(1), " "):find("/money", 1, true), "/money in /help while off")
end)

test("driving: a minute of driving pays, a parked car or one jumping 500 m doesn't, up to the daily limit, and a new day starts again", function()
  local d = os.date("*t", clock)        -- from 10:00, so that midnight doesn't come in the middle of the test
  d.hour, d.min, d.sec = 10, 0, 0
  local ten = os.time(d)
  clock = ten > clock and ten or ten + 86400
  fresh()
  money((MONEY:gsub("minute=0", "minute=5"):gsub("cap_play=240", "cap_play=7")) .. PRICES)
  eq(G.scoring(), true, "credits on")
  local function drive(sec)
    for s = 1, sec do
      clock = clock + 1
      car[1] = { 1000 + s * 4, 900, tim = s }               -- Alice: 20 m between two looks
      car[2] = { 2000, 900, tim = s }                        -- Bob is parked
      car[3] = { 3000 + (s % 2) * 500, 900, tim = s }        -- Boss: 500 m away at every look
      tick(4)
    end
  end
  drive(60)
  eq(bal("Alice"), 5, "a minute of driving") eq(E.w.bob, nil, "a parked car earned") eq(E.w.boss, nil, "jumps earned")
  eq(#to(1), 0, "driving is paid without a word")
  drive(60)
  eq(bal("Alice"), 7, "the daily limit")
  eq(to(1)[1], "You reached today's limit for credits from driving.")
  drive(60)
  eq(bal("Alice"), 7) eq(#to(1), 1, "the limit said twice")
  local t = cmd(1, "/money")
  eq(t, "You have 7 credits. Today: 7 of 7 from driving, 0 of 500 from games.")
  esTick()
  eq(exists("wallet.tsv"), true, "not saved within 10 seconds")
  local day = os.date("%Y-%m-%d", clock)
  assert(read("wallet.tsv"):find("#day\t" .. day .. "\nAlice\t7\t7\t0\t0\t0\t7\t0\t", 1, true), "wallet.tsv: " .. read("wallet.tsv"))
  clock = clock + 86400
  chats = {}
  drive(60)
  eq(bal("Alice"), 12, "a new day, a new limit")
  eq(#to(1), 0)
  assert(read("wallet.bak.tsv"):find("#day\t" .. day .. "\nAlice\t7\t", 1, true), "yesterday's copy: " .. read("wallet.bak.tsv"))
  assert(exists("garage.bak.tsv"), "no copy of the garage")
  drive(10)
  assert(read("wallet.tsv"):find("Alice\t12\t12\t0\t0\t0\t5\t0\t", 1, true), "wallet.tsv: " .. read("wallet.tsv"))
  esTestG.eco.win = {}
end)

test("races pay with 2 drivers after 20 seconds: not a quick one, not alone, a podium only with 4", function()
  fresh()
  money(MONEY .. PRICES)
  car[1], car[2], car[3] = nil, nil, nil
  moneyRace({ "Bob", "Alice" }, 33)
  eq(to(2)[#to(2)], "+35 credits (race)", "the winner") eq(to(1)[#to(1)], "+10 credits (race)", "second of two")
  eq(bal("Bob"), 35) eq(bal("Alice"), 10)
  moneyRace({ "Bob", "Alice" }, 5)
  eq(bal("Bob"), 35, "a race of 5 seconds paid") eq(bal("Alice"), 10)
  moneyRace({ "Alice" }, 33)
  eq(bal("Alice"), 10, "driving alone paid")
  players[4] = "Carol"
  moneyRace({ "Bob", "Alice", "Boss", "Carol" }, 33)
  eq(bal("Bob"), 70) eq(bal("Alice"), 30, "second of four") eq(bal("Boss"), 20, "third of four") eq(bal("Carol"), 10, "fourth")
  -- the race's own result: a tie shares the lower place, and no place (flagged, didn't finish) is no credits
  G.emit({ kind = "race", secs = 60, players = { "Alice", "Bob", "Boss", "Carol" }, groups = { { "Alice", "Bob" } }, zero = { "Boss", "Carol" } })
  eq(bal("Alice"), 50, "a tie for first: second place, a podium of four") eq(bal("Bob"), 90)
  eq(bal("Boss"), 20, "no place, credits") eq(bal("Carol"), 10)
  players[4], car[4] = nil, nil
end)

test("cops and robbers and party games pay after 60 seconds; a player who left gets nothing", function()
  fresh()
  money(MONEY .. PRICES)
  G.emit({ kind = "cnr", secs = 59, players = { "Alice", "Bob" }, busts = { { cop = "Bob", robber = "Alice" } }, winners = { "Bob" }, escaped = {} })
  eq(next(E.w), nil, "a game of 59 seconds paid")
  G.emit({ kind = "cnr", secs = 60, players = { "Alice", "Bob", "Dave" }, busts = { { cop = "Bob", robber = "Alice" } },
           winners = { "Dave" }, escaped = { "Dave" } })
  eq(bal("Alice"), 10, "played") eq(bal("Bob"), 25, "played and a bust") eq(E.w.dave, nil, "a player who left")
  eq(to(2)[1], "+25 credits (cops and robbers)") eq(#to(2), 1, "one line per player per game")
  G.emit({ kind = "koth", secs = 59, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } }, winners = { "Alice" } })
  eq(bal("Alice"), 10, "a party game of 59 seconds paid")
  G.emit({ kind = "koth", secs = 60, players = { "Alice" }, groups = { { "Alice" } }, winners = { "Alice" } })
  eq(bal("Alice"), 10, "a party game alone paid")
  chats = {}
  G.emit({ kind = "koth", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } }, winners = { "Alice" } })
  eq(bal("Alice"), 35, "won") eq(bal("Bob"), 30, "played")
  eq(to(1)[1], "+25 credits (party game)")
  G.emit({ kind = "derby", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice", "Bob" } }, winners = { "Alice", "Bob" } })
  eq(bal("Alice"), 40, "a tie for first in a derby is no win") eq(bal("Bob"), 35)
  G.emit({ kind = "tag", secs = 60, players = { "Alice", "Bob", "Boss" }, winners = { "Alice", "Bob" } })
  eq(bal("Alice"), 65, "infection: everyone still free won") eq(bal("Bob"), 60) eq(bal("Boss"), 5)
end)

test("a badge pays once; guests and the daily limit for games", function()
  fresh()
  money((MONEY:gsub("cap_games=500", "cap_games=30")) .. PRICES)
  G.badges.alice = G.badges.alice or {}
  G.badges.alice.getaway = nil
  G.give("Alice", "getaway")
  eq(bal("Alice"), 20) eq(to(1)[#to(1)], "+20 credits (badge)")
  G.give("Alice", "getaway") E.onBadge("Alice", "getaway")
  eq(bal("Alice"), 20, "a badge paid twice")
  chats = {}
  G.emit({ kind = "tag", secs = 60, players = { "Alice", "Bob" }, winners = { "Alice" } })
  eq(bal("Alice"), 30, "the daily limit for games")
  eq(table.concat(to(1), " | "), "+10 credits (party game) | You reached today's limit for credits from games.")
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  G.emit({ kind = "tag", secs = 60, players = { "Alice", "Bob" }, winners = { "Bob" } })
  MP.IsPlayerGuest = nil
  eq(E.w.bob.bal, 5, "a guest earned") eq(bal("Alice"), 30)
end)

test("/buy: the price first, the same again buys; too poor, unknown, which one, price changed, already owned, blocked", function()
  fresh()
  money(MONEY .. PRICES)
  E.wallet("Alice", true).bal = 60
  local t = cmd(1, "/buy pickup")
  eq(t, "pickup costs 50 credits and you have 60. Type /buy pickup again within 30 seconds to buy it.")
  eq(exists("garage.tsv"), false, "bought on the first /buy")
  t = cmd(1, "/buy PICKUP")
  eq(t, "You bought pickup for 50 credits. You have 10 left.")
  eq(read("garage.tsv"):match("^Alice\tpickup\t%d+\t50\tbuy\n#end\n$") ~= nil, true, "garage.tsv: " .. read("garage.tsv"))
  assert(read("wallet.tsv"):find("\nAlice\t10\t0\t0\t60\t50\t", 1, true) == nil and read("wallet.tsv"):find("\nAlice\t10\t", 1, true),
    "saved at once: " .. read("wallet.tsv"))
  assert(lastEvent("buy"):find('"name":"Alice","jbm":"pickup","price":50', 1, true), "events.log: " .. lastEvent("buy"))
  eq(cmd(1, "/buy pickup"), "You already own pickup.")
  eq(cmd(1, "/buy etk800"), "etk800 costs 100 credits - you only have 10.")
  eq(cmd(1, "/buy zz9"), "No car called \"zz9\" is for sale. Type /shop to see the list.")
  eq(cmd(1, "/buy etk"), "Which one? etk800, etkc")
  eq(cmd(1, "/buy pigeon"), "No car called \"pigeon\" is for sale. Type /shop to see the list.", "a car the vehicle rules block")
  E.w.alice.bal = 200
  eq(cmd(1, "/buy etkc"), "etkc costs 80 credits and you have 200. Type /buy etkc again within 30 seconds to buy it.")
  money(MONEY .. (PRICES:gsub("etkc\t80", "etkc\t90")))
  eq(cmd(1, "/buy etkc"), "The price of etkc changed - it is 90 credits now. Type /buy etkc again to buy it.")
  clock = clock + 31
  eq(cmd(1, "/buy etkc"), "etkc costs 90 credits and you have 200. Type /buy etkc again within 30 seconds to buy it.", "after 30 seconds")
  eq(cmd(1, "/buy etkc"), "You bought etkc for 90 credits. You have 110 left.")
  chats = {}
  esOnChat(1, "Alice", "/money")
  eq(#to(1), 0, "two commands within 2 seconds")
  eq(cmd(1, "/shop"), "Cars you can unlock: etk800 100", "owned and blocked cars in the shop")
  eq(cmd(1, "/shop zz"), "No cars are for sale here.")
  eq(cmd(1, "/garage"), "Your cars: etkc, pickup")
  eq(cmd(2, "/garage"), "You haven't unlocked any cars yet. Type /shop to see what's for sale.")
  eq(cmd(1, "/money"), "You have 110 credits. Today: 0 of 240 from driving, 0 of 500 from games.")
  E.wallet("Bob", true).bal = 500
  eq(cmd(1, "/money top"), "Most credits: 1) Bob 500   2) Alice 110")
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  eq(cmd(2, "/buy etk800"), "Guests can't earn credits or buy cars - log in with your BeamMP account.")
  eq(cmd(2, "/money"), "Guests can't earn credits or buy cars - log in with your BeamMP account.")
  MP.IsPlayerGuest = nil
  eq(E.w.bob.bal, 500, "a guest bought")
  esOnChat(1, "Alice", "/help")
  assert(table.concat(to(1), "\n"):find("/money  -  Your credits", 1, true), "/money not in /help: " .. table.concat(to(1), "\n"))
end)

test("the car lock: a priced car needs unlocking; owned, free and admins' cars spawn; guests and unknown cars don't", function()
  write("vehicles.txt", "on=on\ncooldown=30\nspam=0\nexempt=on\nblock=Pigeon\n")
  clock = clock + 11
  fresh()
  money(MONEY .. PRICES)
  E.addCar("Alice", "pickup", 50, "buy")
  eq(esVehSpawn(2, 0, spawnData(2, 0, "pickup")), 1, "a car Bob hasn't unlocked")
  eq(to(2)[1], "\"pickup\" is locked here. It costs 50 credits and you have 0. Type /buy pickup to unlock it.")
  eq(esVehSpawn(2, 1, spawnData(2, 1, "covet")), 0, "the refused car started the spawn cooldown")
  eq(esVehSpawn(2, 2, spawnData(2, 2, "covet")), 1, "the cooldown")
  eq(esVehSpawn(1, 0, spawnData(1, 0, "pickup")), 0, "a car Alice owns")
  eq(esVehSpawn(3, 0, spawnData(3, 0, "etk800")), 0, "an admin, while admins drive every car")
  eq(esVehEdited(2, 1, spawnData(2, 1, "ETK800")), 1, "swapping into a priced car")
  eq(esVehEdited(2, 1, '{"pos":[0,0,0]}'), 0, "an edit that doesn't say the car")
  chats = {}
  eq(esVehSpawn(1, 3, '1-3:{"vcf":{"parts":{}}}'), 1, "a spawn that doesn't say the car")
  eq(to(1)[1], "This car can't be used here - the server couldn't tell which car it is.")
  eq(esVehSpawn(2, 3, string.format('2-3:{"jbm":"covet","vcf":{"jbm":"%s"}}', "pickup")), 1, "a free car first, then a priced one")
  chats = {}
  eq(esVehSpawn(2, 4, spawnData(2, 4, "pigeon")), 1, "a blocked car")
  assert(to(2)[1]:find("isn't allowed on this server", 1, true), "the vehicle rules answer for a blocked car: " .. tostring(to(2)[1]))
  local n = select(2, read("events.log"):gsub('"ev":"carlock","name":"Bob"', ""))
  eq(n, 1, "carlock in events.log more than once a minute")
  -- the vehicle rules only answer for the first car named, so a blocked priced car behind a free one is the lock's
  chats = {}
  eq(esVehSpawn(2, 4, '2-4:{"jbm":"covet","vcf":{"jbm":"pigeon"}}'), 1, "a blocked priced car behind a free one")
  assert(table.concat(to(2), " "):find('"pigeon" is locked here.', 1, true), "the lock didn't answer: " .. table.concat(to(2), " "))
  money(MONEY .. PRICES .. "admins_free=off\n")
  eq(esVehSpawn(3, 1, spawnData(3, 1, "etk800")), 1, "an admin, while admins don't drive every car")
  eq(esVehSpawn(3, 2, spawnData(3, 2, "pigeon")), 1, "a blocked priced car the vehicle rules let an admin have")
  MP.IsPlayerGuest = function(pid) return pid == 1 end
  chats = {}
  eq(esVehSpawn(1, 4, spawnData(1, 4, "pickup")), 1, "a guest using a name that owns the car")
  eq(to(1)[1], "\"pickup\" is locked here and guests can't unlock cars.")
  MP.IsPlayerGuest = nil
  -- BeamMP's JSON reader sees a "jbm" the plain search misses
  local sneaky = '2-5:{"\\u006abm":"pickup","vcf":{}}'
  Util = { JsonDecode = function(s) return s:find("u006abm", 1, true) and { jbm = "pickup" } or {} end }
  eq(esVehSpawn(2, 5, sneaky), 1, "an escaped key")
  chats = {}
  eq(esVehSpawn(2, 5, '2-5:{"\\u006abm":"pickup","vcf":{"jbm":"covet"}}'), 1, "an escaped key next to a free car")
  assert(table.concat(to(2), " "):find('"pickup" is locked here.', 1, true), "the lock didn't refuse it: " .. table.concat(to(2), " "))
  Util = { JsonDecode = function() error("bad json") end }
  eq(esVehSpawn(2, 5, sneaky), 1, "a reader that fails: no car found, refused")
  Util = nil
  money("on=on\n")
  clock = clock + 31                                  -- Bob's spawn cooldown from the free car above
  eq(esVehSpawn(2, 6, spawnData(2, 6, "pickup")), 0, "no prices, no lock")
end)
write("vehicles.txt", VEH)
clock = clock + 11

test("the car lock: a car's name written with escapes is not a free car, also without BeamMP's JSON reader", function()
  fresh()
  money(MONEY .. PRICES)
  Util = nil
  chats = {}
  -- every JSON reader turns "pick\u0075p" into "pickup"; the plain search alone saw an unknown, free car
  eq(esVehSpawn(2, 7, '2-7:{"jbm":"pick\\u0075p","vcf":{}}'), 1, "an escaped priced car spawned")
  eq(to(2)[1], "This car can't be used here - the server couldn't tell which car it is.")
  eq(esVehEdited(2, 7, '2-7:{"jbm":"covet","vcf":{"jbm":"pick\\u0075p"}}'), 1, "an escaped priced car behind a free one")
  eq(esVehSpawn(2, 8, spawnData(2, 8, "covet")), 0, "a free car")
  money("on=off\n")
  eq(esVehSpawn(2, 9, '2-9:{"jbm":"pick\\u0075p","vcf":{}}'), 0, "credits off: the lock stays out of it")
end)

test("the owner's changes: each applied once, bad lines skipped, and the ones from before the first start ignored", function()
  fresh()
  money(MONEY .. PRICES)
  local before = select(2, read("events.log"):gsub('"ev":"moneyop"', ""))
  ops("1\t1\tgive\tAlice\t100\t\tBoss\n" ..
      "2\t1\ttake\tAlice\t30\t\tBoss\n" ..
      "3\t1\tcar\tBob\t0\tETK800\tBoss\n" ..
      "4\t1\tgive\tAlice\tlots\t\tBoss\n" ..
      "5\t1\tfly\tAlice\t5\t\tBoss\n" ..
      "junk line\n" ..
      "6\t1\tcar\tBob\t0\t../x\tBoss\n" ..
      "7\t1\tgive\t#rounds\t5\t\tBoss\n")
  eq(bal("Alice"), 70) eq(E.w.alice.owner, 70, "from the owner") eq(E.g.bob.cars.etk800 ~= nil, true, "a car given")
  eq(table.concat(to(1), " | "), "An admin gave you 100 credits. | An admin took 30 credits.")
  eq(to(2)[1], "An admin unlocked etk800 for you.")
  eq(E.seq, 7, "the bad lines weren't passed over")
  eq(select(2, read("events.log"):gsub('"ev":"moneyop"', "")) - before, 3, "moneyop events")
  assert(read("wallet.tsv"):find("#ops\t7\n", 1, true), "the cursor isn't saved: " .. read("wallet.tsv"))
  assert(read("garage.tsv"):find("Bob\tetk800\t%d+\t0\tgift\n"), "garage.tsv: " .. read("garage.tsv"))
  ops(read("walletops.tsv"))
  eq(bal("Alice"), 70, "applied twice")
  ops("8\t1\tuncar\tBob\t0\tetk800\tBoss\n9\t1\tcar\tAlice\t0\tpickup\tBoss\n10\t1\tmove\tAlice\t0\tAlicia\tBoss\n")
  eq(E.g.bob, nil, "a car taken back") eq(E.w.alice, nil, "moved") eq(E.w.alicia.bal, 70) eq(E.w.alicia.name, "Alicia")
  eq(E.g.alicia.cars.pickup ~= nil, true, "the car moved too")
  E.wallet("Bob", true).bal = 5
  ops("11\t1\tmove\tAlicia\t0\tBob\tBoss\n12\t1\tforget\tCarl\t0\t\tBoss\n")
  eq(bal("Bob"), 75, "moved onto a name with credits") eq(E.w.alicia, nil) eq(E.g.bob.cars.pickup ~= nil, true)
  ops("13\t1\tforget\tBob\t0\t\tBoss\n")
  eq(E.w.bob, nil) eq(E.g.bob, nil, "forgotten")
  E.wallet("Alice", true).bal = 9
  E.addCar("Alice", "pickup", 50, "buy")
  ops("14\t1\treset\t\t0\tcars\tBoss\n")
  eq(bal("Alice"), 9) eq(next(E.g), nil, "cars reset")
  ops("15\t1\treset\t\t0\tcredits\tBoss\n16\t1\treset\t\t0\teverything\tBoss\n")
  eq(next(E.w), nil, "credits reset") eq(E.seq, 16)
  -- the first start with credits: what is in walletops.tsv already is not applied
  for _, f in ipairs({ "wallet.tsv", "garage.tsv" }) do os.remove(DIR .. f) end
  write("walletops.tsv", "20\t1\tgive\tAlice\t100\t\tBoss\n21\t1\tgive\tBob\t100\t\tBoss\n")
  E.load()
  eq(E.seq, 21) eq(next(E.w), nil, "applied at the first start")
  ops(read("walletops.tsv") .. "22\t1\tgive\tBob\t7\t\tBoss\n")
  eq(bal("Bob"), 7, "a change after the start") eq(bal("Alice"), 0)
  -- a line the dashboard hasn't finished writing waits for the rest of it
  local whole = read("walletops.tsv")
  ops(whole .. "23\t1\tgive\tBob\t1")
  eq(bal("Bob"), 7, "half a line applied") eq(E.seq, 22, "half a line passed over")
  ops(whole .. "23\t1\tgive\tBob\t15\t\tBoss\n")
  eq(bal("Bob"), 22, "the whole line, once it is there") eq(E.seq, 23)
end)

test("a damaged wallet.tsv pauses credits and is never overwritten; a .tmp left by a crash is used", function()
  fresh()
  money((MONEY:gsub("minute=0", "minute=1")) .. PRICES)
  local damaged = "#v\t1\n#ops\t3\n#day\t2026-01-01\nAlice\t500\t0\t0\t500\t0\t0\t0\t0\n"
  write("wallet.tsv", damaged)
  write("walletops.tsv", "4\t1\tgive\tAlice\t100\t\tBoss\n")
  local errors = select(2, read("events.log"):gsub('"ev":"moneyerror"', ""))
  local shown = print
  print = function() end
  E.load()
  print = shown
  eq(E.paused, true) eq(select(2, read("events.log"):gsub('"ev":"moneyerror"', "")) - errors, 1, "moneyerror")
  E.dirty = true                                  -- even with a change from before still unsaved
  eq(G.eco.on(), false, "credits on with a damaged file")
  G.emit({ kind = "race", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } } })
  chats = {}
  eq(esVehSpawn(2, 7, spawnData(2, 7, "etk800")), 0, "a car locked while paused: " .. table.concat(to(2), " | "))
  eq(cmd(1, "/money"), "Credits are turned off on this server.")
  for s = 1, 70 do clock = clock + 1 car[1] = { s * 4, 900, tim = s } tick(4) end
  eq(next(E.w), nil, "credits paid while paused")
  esMsgLeft(2)
  eq(read("wallet.tsv"), damaged, "the damaged file was changed")
  eq(exists("garage.tsv"), false, "garage.tsv written while paused") eq(exists("wallet.bak.tsv"), false)
  -- fixed by hand: picked up again within 10 seconds, and the owner's change waiting is applied
  write("wallet.tsv", damaged .. "#end\n")
  clock = clock + 11
  tick(4) clock = clock + 2 tick(4)
  eq(E.paused, false, "still paused after the fix") eq(bal("Alice"), 600)
  -- the moment between removing wallet.tsv and renaming the new one: the .tmp is complete, so it is used
  os.remove(DIR .. "wallet.tsv")
  write("wallet.tsv.tmp", "#v\t1\n#ops\t4\n#day\t2026-01-01\nBob\t77\t0\t0\t77\t0\t0\t0\t0\n#end\n")
  E.load()
  eq(E.paused, false) eq(bal("Bob"), 77, "the .tmp") eq(E.seq, 4)
  write("wallet.tsv.tmp", "#v\t1\n#ops\t4\nBob\t88\t0\t0\t")
  E.load()
  eq(E.paused, false, "a half-written .tmp next to no wallet.tsv") eq(bal("Bob"), 0)
  -- hostile money.txt: numbers out of range are clamped, text and bad prices ignored
  money("on=on\nminute=1e999\nrace_win=-5\ncnr_play=lots\nstart=0x10\ncap_games=nan\nprice=pickup\t0\nprice=../x\t5\n" ..
        "price=etk800\t1e999\nprice=etkc\t-1\nprice=covet\t12.7\n")
  E.readCfg(clock)
  eq(E.c.minute, 20) eq(E.c.race_win, 0) eq(E.c.cnr_play, 10) eq(E.c.start, 16) eq(E.c.cap_games, 500)
  eq(E.c.price.pickup, nil) eq(E.c.price["../x"], nil) eq(E.c.price.etk800, 1000000) eq(E.c.price.etkc, nil) eq(E.c.price.covet, 12)
  eq(E.c.nprice, 2)
end)

test("a name the files can't keep gets no wallet: not a header line, not someone else's wallet after a restart", function()
  fresh()
  money(MONEY .. PRICES)
  ops("1\t1\tgive\tAlice\t100\t\tBoss\n2\t1\tgive\tBob\t30\t\tBoss\n")
  eq(bal("Alice"), 100) eq(E.seq, 2)
  local function as(name, fn) players[4] = name local ok, err = pcall(fn) players[4] = nil assert(ok, err) end
  -- "#ops" would be written as a second cursor line: after a restart the owner's changes 1 and 2 would be applied again
  as("#ops", function()
    G.emit({ kind = "tag", secs = 60, players = { "#ops", "Bob" }, winners = { "#ops" } })
  end)
  -- " Alice" is read back as "Alice": after a restart it would replace Alice's wallet
  as(" Alice", function()
    G.emit({ kind = "tag", secs = 60, players = { " Alice", "Bob" }, winners = { " Alice" } })
    eq(E.locked(4, spawnData(4, 9, "pickup"), true), true, "a priced car for a name without a wallet")
  end)
  eq(E.w["#ops"], nil, "a wallet called #ops") eq(E.w[" alice"], nil, "a wallet called \" Alice\"")
  eq(bal("Bob"), 40, "the other player wasn't paid")
  E.save(true)
  E.load()
  eq(E.seq, 2, "the cursor moved") eq(bal("Alice"), 100, "Alice's wallet after a restart") eq(bal("Bob"), 40)
  ops(read("walletops.tsv"))
  eq(bal("Alice"), 100, "the owner's changes applied twice")
end)

test("the limits: 5000 wallets (moneyfull logged once), 200 cars a player, a balance of at most 1000000000", function()
  fresh()
  money(MONEY .. PRICES)
  local function count(ev) return select(2, read("events.log"):gsub('"ev":"' .. ev .. '"', "")) end
  for i = 1, E.MAX.wallets do E.wallet("P" .. i, true) end
  eq(E.nw, 5000)
  local full = count("moneyfull")
  eq(E.wallet("Alice", true), nil, "a wallet past the limit") eq(E.wallet("Bob", true), nil)
  eq(count("moneyfull") - full, 1, "moneyfull once per start")
  eq(E.pay("Alice", 10, "games", "race"), 0, "paid without a wallet") eq(E.nw, 5000)
  eq(E.wallet("P7", true) ~= nil, true, "an existing wallet")
  -- a reset of the credits makes room again
  ops("1\t1\treset\t\t0\tcredits\tBoss\n")
  eq(E.nw, 0) eq(E.full, false)
  eq(E.pay("Alice", 10, "games"), 10, "paid after the reset")
  -- 200 cars a player: the 201st is refused, by the owner and by /buy
  for i = 1, E.MAX.cars do eq(E.addCar("Alice", "car" .. i, 0, "gift"), true) end
  eq(E.addCar("Alice", "car201", 0, "gift"), false, "a 201st car")
  eq(E.g.alice.n, 200)
  E.w.alice.bal = 1000
  eq(cmd(1, "/buy pickup"):find("costs 50 credits", 1, true) ~= nil, true)
  eq(cmd(1, "/buy pickup"), "Your garage is full.")
  eq(bal("Alice"), 1000, "paid for a car that didn't fit") eq(E.owns("alice", "pickup"), false)
  -- the balance stops at 1000000000, from games and from the owner
  E.w.alice.bal = E.MAX.bal - 5
  eq(E.pay("Alice", 20, "games"), 5, "paid past the most credits") eq(bal("Alice"), E.MAX.bal)
  ops(read("walletops.tsv") .. "2\t1\tgive\tAlice\t500\t\tBoss\n")
  eq(E.seq, 2) eq(bal("Alice"), E.MAX.bal, "given past the most credits")
  eq(cmd(1, "/balance"), "You have 1000000000 credits. Today: 0 of 240 from driving, 15 of 500 from games.", "/balance is /money")
end)
os.remove(DIR .. "money.txt")
fresh()
E.cfgAt = -1e9
MP.IsPlayerGuest, Util = nil, nil
write("vehicles.txt", VEH)

os.time = realTime

test("how long joining takes is measured", function()
  local t0, c = os.time, 5000
  os.time = function() return c end
  esOnJoin(2) c = c + 75 esOnJoined(2)
  assert(read("events.log"):find('"ev":"loaded","id":2,"secs":75}', 1, true), "join time not logged")
  esOnJoin(2) c = c + 40 esOnLeave(2)
  assert(read("events.log"):find('"ev":"gaveup","id":2,"secs":40}', 1, true), "gave up not logged")
  local before = select(2, read("events.log"):gsub('"ev":"gaveup"', ""))
  esOnJoin(2) c = c + 10 esOnJoined(2) c = c + 600 esOnLeave(2)     -- played, then left: didn't give up
  eq(select(2, read("events.log"):gsub('"ev":"gaveup"', "")), before, "a normal leave counted as giving up")
  os.time = t0
end)

test("Discord members only: a code to link, then in", function()
  local t0, c = os.time, 9000
  os.time = function() return c end
  write("discord.txt", "on=on\ninvite=https://discord.gg/abc\nname=carl\n")
  eq(esOnAuth("Carl", "", false, {}), nil, "linked player refused")
  eq(esOnAuth("Boss", "", false, {}), nil, "admin refused")
  local why = esOnAuth("Alice", "", false, {})
  local code = why and why:match("/link (%w+)")
  assert(code and #code == 6 and why:find("discord.gg/abc", 1, true), tostring(why))
  assert(read("events.log"):find('"ev":"linkcode","name":"Alice","code":"' .. code .. '"', 1, true), "code not sent to the dashboard")
  c = c + 60
  eq(esOnAuth("Alice", "", false, {}):match("/link (%w+)"), code, "a new code every try")
  assert(esOnAuth("Alice", "", true, {}), "guest let in")
  write("allowlist.txt", "mode=off\nAlice\n")
  c = c + 11
  eq(esOnAuth("Alice", "", false, {}), nil, "allow-listed player refused")
  os.remove(DIR .. "allowlist.txt")
  write("discord.txt", "on=on\nname=carl\nname=alice\n")
  c = c + 11
  eq(esOnAuth("alice", "", false, {}), nil, "linked after typing the code, still refused")
  write("discord.txt", "on=off\n")
  c = c + 11
  eq(esOnAuth("Mallory", "", false, {}), nil, "off but still refusing")
  os.time = t0
end)

test("/help lists /profile only while public pages are on", function()
  local P = esTestG.prof
  os.remove(DIR .. "profiles.txt")
  P.cfgAt = -1e9
  eq(esOnChat(1, "Alice", "/help"), 1)
  assert(not table.concat(to(1), "\n"):find("/profile", 1, true), "listed while off")
  write("profiles.txt", "mode=on\nurl=\n")
  P.cfgAt, chats = -1e9, {}
  eq(esOnChat(1, "Alice", "/help"), 1)
  local all = table.concat(to(1), "\n")
  os.remove(DIR .. "profiles.txt")
  P.cfgAt = -1e9
  assert(all:find("/profile  -  A public page with your stats", 1, true), "/help: " .. all)
end)

test("/profile on from \" Alice\" doesn't turn on Alice's page", function()
  local P = esTestG.prof
  os.remove(DIR .. "profiles.tsv")
  write("profiles.txt", "mode=on\nurl=https://example.test:8080\n")
  P.cfgAt, P.at, P.stamp = -1e9, {}, {}
  players[4] = " Alice"
  chats = {}
  eq(esOnChat(4, " Alice", "/profile on"), 1)
  local said = table.concat(to(4), " | ")
  players[4] = nil
  os.remove(DIR .. "profiles.txt")
  P.cfgAt = -1e9
  eq(read("profiles.tsv"), "", "a page turned on for another name")
  eq(said, "Log in with a BeamMP account to get a public page.")
end)

_print(string.format("%d passed, %d failed", passed, failed))
os.exit(failed == 0 and 0 or 1)
