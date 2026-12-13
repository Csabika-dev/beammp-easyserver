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
src = src .. "\nesTestG = G\nesTestLap = lap\n"     -- the games' and the lap tables are locals in the plugin; only this test's copy hands them out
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
  -- 1.23.0: while a rule about cars is on (cars are blocked here), a spawn the server can't read is not allowed
  chats = {}
  eq(esVehSpawn(1, 9, "garbage"), 1, "data without a model while cars are blocked")
  eq(to(1)[1], "This car can't be used here - the server couldn't tell which car it is.")
  eq(esVehSpawn(3, 9, "garbage"), 0, "an admin is exempt from that too")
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

-- A chat layer that re-sends a player's line itself (titles, /tag) returns 2. A stand-in outermost esExtraChat
-- plays that layer here: the line must reach Discord and the chat history as shown, and BeamMP must get a 1.
test("a line the plugin re-sends itself (2) is relayed and kept as shown; the guard hands BeamMP a 1", function()
  write("bridge.txt", "bridge=on\n")
  shift = shift + 20
  local inner = esExtraChat
  esExtraChat = function(id, name, message, cmd, arg)
    if not cmd and id == 1 then MP.SendChatMessage(-1, "[Stand-in] " .. name .. ": " .. message) return 2 end
    return inner(id, name, message, cmd, arg)
  end
  local ok, err = pcall(function()
    eq(esOnChat(1, "Alice", "stand in line"), 1, "the guard passed a 2 on to BeamMP")
    eq(to(-1)[1], "[Stand-in] Alice: stand in line", "re-sent line")
    assert(read("events.log"):find('"ev":"chat","name":"Alice","msg":"stand in line"}', 1, true), "not relayed to Discord")
    local c = read("chat.log")
    assert(c:find('"name":"Alice","msg":"stand in line"}', 1, true), "not kept, or kept as hidden")
    -- the filter still runs first: a blocked line never reaches the layer
    chats = {}
    eq(esOnChat(1, "Alice", "a badword here"), 1)
    eq(#to(-1), 0, "a blocked line was re-sent")
    assert(not read("events.log"):find('"msg":"a badword here"', 1, true), "a blocked line was relayed")
    -- a player the layer leaves alone keeps BeamMP's own line (nil) and is relayed as before
    eq(esOnChat(2, "Bob", "plain line"), nil)
    assert(read("events.log"):find('"ev":"chat","name":"Bob","msg":"plain line"}', 1, true), "plain line not relayed")
    -- commands are never treated as shown lines
    for _ = 1, 3 do
      local r = esOnChat(1, "Alice", "/help")
      assert(r ~= 2, "the guard passed a 2 on to BeamMP for a command")
    end
  end)
  esExtraChat = inner
  os.remove(DIR .. "bridge.txt")
  shift = shift + 20
  esOnChat(2, "Bob", "bridge off again")       -- reads bridge.txt again (cached for 10 s)
  assert(ok, err)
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
  esTestLap.forced = nil       -- 1.23.0: a command makes the plugin read the files again at most every 2 seconds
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
  assert(table.concat(to(3), " "):find("Your badges %(%d+/" .. #esTestG.BADGES .. "%):.*First lap"), "/badges: " .. table.concat(to(3), " "))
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

test("/tag picks a chat tag next to Infection (1.21.1)", function()
  clock = clock + 60
  write("extras.txt", "tag=on\ntags=VIP,PRO\n")
  write("games.txt", "race=on\ntag=on\n")
  esTestG.cfgNow()
  esOnChat(1, "Alice", "/tag vip")
  assert(all():find("Alice is now [VIP]", 1, true), "chat tag not set with Infection on: " .. all())
  chats = {}
  esOnChat(1, "Alice", "/tag")
  local t = table.concat(to(1), " ")
  assert(t:find("Infection: /tag start", 1, true) and t:find("Pick a tag: /tag VIP", 1, true), "both helps expected: " .. t)
  chats = {}
  esOnChat(1, "Alice", "/tag off")
  eq(to(1)[1], "Tag removed.")
  clock = clock + 60
  write("games.txt", "race=on\ntag=off\n")
  esTestG.cfgNow()
  chats = {}
  esOnChat(1, "Alice", "/tag PRO")
  assert(all():find("Alice is now [PRO]", 1, true), "chat tag not set with Infection off: " .. all())
  esOnChat(1, "Alice", "/tag off")
  clock = clock + 60
  os.remove(DIR .. "extras.txt")
  write("games.txt", "race=on\ncnr=on\ntraps=on\nbadges=on\nseasons=off\n")
  esTestG.cfgNow()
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

test("a file that can't be saved is told once after three failures in a row (1.21.1)", function()
  local p = DIR .. "no-such-folder/wallet.tsv"
  local before = select(2, read("events.log"):gsub('"ev":"saveerror"', ""))
  eq(E.put(p, "x"), false) eq(E.put(p, "x"), false)
  eq(select(2, read("events.log"):gsub('"ev":"saveerror"', "")), before, "told too early")
  eq(E.put(p, "x"), false) eq(E.put(p, "x"), false)
  eq(select(2, read("events.log"):gsub('"ev":"saveerror"', "")), before + 1, "told once")
  assert(read("events.log"):find('"ev":"saveerror","file":"wallet.tsv"', 1, true), "the file isn't named")
  eq(E.put(DIR .. "saveerror-probe.tsv", "x"), true)
  eq(E.fails[DIR .. "saveerror-probe.tsv"], nil)
  os.remove(DIR .. "saveerror-probe.tsv")
end)

test("credits switched off: no copies and no rewrite at the day change (1.21.1)", function()
  fresh()
  money(MONEY .. PRICES)
  E.opsT = -1e9
  tick()
  E.wallet("Alice", true).bal = 9
  E.dirty = true
  E.save(true)
  eq(exists("wallet.tsv"), true)
  money("on=off\n")
  tick()
  local was = read("wallet.tsv")
  clock = clock + 86400
  E.opsT = -1e9
  tick()
  E.save(true)
  eq(exists("wallet.bak.tsv"), false, "a copy while credits are off")
  eq(read("wallet.tsv"), was, "rewritten while credits are off")
  money(MONEY .. PRICES)
  E.opsT = -1e9
  tick()
  eq(exists("wallet.bak.tsv"), true, "the day change once credits are on again")
end)

test("taking more than the admin credits: the columns still add up to the balance (1.21.1)", function()
  fresh()
  money(MONEY .. PRICES)
  local r = E.wallet("Alice", true)
  r.bal, r.play, r.games, r.owner, r.spent = 60, 10, 0, 50, 0
  ops("1\t1\ttake\tAlice\t55\t\tBoss\n")
  eq(r.bal, 5) eq(r.owner, 0) eq(r.spent, 5)
  eq(r.play + r.games + r.owner - r.spent, r.bal, "breakdown")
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
  write("linkcodes.txt", "t=" .. c .. "\npool=K7QM4Z\npool=PQRS23\n")
  esTestG.dgate.pat = -1e9
  eq(esOnAuth("Carl", "", false, {}), nil, "linked player refused")
  eq(esOnAuth("Boss", "", false, {}), nil, "admin refused")
  local why = esOnAuth("Alice", "", false, {})
  local code = why and why:match("/link (%w+)")
  assert(code == "K7QM4Z" and why:find("discord.gg/abc", 1, true), tostring(why))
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
  os.remove(DIR .. "linkcodes.txt")
  os.time = t0
end)

test("1.23 link codes come from the dashboard's pool, each to one name, never from math.random", function()
  local G, t0, c, rnd = esTestG, os.time, 20000, math.random
  os.time = function() return c end
  local ok, err = pcall(function()
    G.dgate.codes, G.dgate.given = {}, {}
    math.random = function() error("math.random used for a link code") end
    write("discord.txt", "on=on\ninvite=\nname=carl\n")
    local function auth(n) c = c + 11 G.dgate.pat = -1e9 return esOnAuth(n, "", false, {}) end
    local function codes() return select(2, read("events.log"):gsub('"ev":"linkcode"', "")) end
    -- no pool (the dashboard never ran): no code, no event, a plain "try again"
    os.remove(DIR .. "linkcodes.txt")
    local before = codes()
    eq(auth("Ann"), "This server is for members of its Discord. Try again in a minute to get your link code.")
    eq(codes(), before, "a code without a pool")
    -- a pool the dashboard wrote more than 15 minutes ago: it isn't running
    write("linkcodes.txt", "t=" .. (c - 1000) .. "\npool=AAAA22\n")
    assert(auth("Ann"):find("Try again in a minute", 1, true))
    eq(codes(), before, "a code from an old pool")
    -- fresh: each pool code goes to one name; a bad line is never handed out
    write("linkcodes.txt", "t=" .. c .. "\npool=abcd22\npool=AAAA2\npool=AAAA22\npool=BBBB33\n")
    eq(auth("Ann"):match("/link (%w+)"), "AAAA22")
    eq(auth("Ann"):match("/link (%w+)"), "AAAA22", "the same name, a new code")
    eq(auth("Ben"):match("/link (%w+)"), "BBBB33", "Ann's code given again")
    -- the file is read again (the dashboard hasn't moved AAAA22 to live= yet): still not given twice
    assert(auth("Cy"):find("Try again in a minute", 1, true), "a pool code given twice")
    -- the dashboard took Ann's code out (she used it, or it is too old): she gets a new one, never the old
    write("linkcodes.txt", "t=" .. c .. "\nlive=BBBB33\npool=CCCC44\n")
    eq(auth("Ann"):match("/link (%w+)"), "CCCC44", "a used code handed out again")
    eq(auth("Ben"):match("/link (%w+)"), "BBBB33", "a live code dropped")
    -- /discord with role rewards: the same pool and the same plain line when it is empty
    write("discord.txt", "on=off\ninvite=\nlink=on\n")
    G.dr.stamp, chats = {}, {}
    c = c + 11
    G.dgate.pat = -1e9
    esOnChat(1, "Alice", "/discord")
    eq(to(1)[1], "Linking isn't ready right now. Try again in a minute.")
  end)
  math.random = rnd
  os.time = t0
  os.remove(DIR .. "discord.txt")
  os.remove(DIR .. "linkcodes.txt")
  assert(ok, err)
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

-- ------------------------------------------------------------------ daily and weekly challenges
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local C = G.chal
os.time = function(t) if t then return realTime(t) end return clock end     -- the tests above put the real clock back
local GAMES_ALL = "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\ntag=on\nderby=on\nkoth=on\nhide=on\nchamp=off\n"
local IDS = { "d_km", "d_races", "d_win", "d_party", "d_derby", "d_cnr", "w_km", "w_races", "w_wins", "w_tracks", "w_partywin", "w_busts" }
local function chal(text) write("challenges.txt", text) C.cfgAt = -1e9 chats = {} end
-- challenges.txt with only these items on ("d_races=5:30": target 5, reward 30; empty = the default), 3 a day and 3 a week
local function only(list, extra)
  local on, out = {}, { "on=on", "daily=3", "weekly=3" }
  for _, x in ipairs(list) do
    local id, t, w = x:match("^([%w_]+)=?(%d*):?(%d*)$")
    on[id] = { t, w }
  end
  for _, id in ipairs(IDS) do
    local o = on[id]
    out[#out + 1] = o and ("item=" .. id .. "\ton\t" .. o[1] .. "\t" .. o[2]) or ("item=" .. id .. "\toff\t\t")
  end
  return table.concat(out, "\n") .. "\n" .. (extra or "")
end
-- no challenges.tsv, every game on, credits off, these settings; then the first picks
local function chalFresh(text)
  os.remove(DIR .. "challenges.tsv") os.remove(DIR .. "challenges.tsv.tmp")
  write("games.txt", GAMES_ALL) G.cfgNow()
  money("on=off\n")
  car[1], car[2], car[3], car[4] = nil, nil, nil, nil
  chal(text)
  C.load()
  C.stamp, C.pos, C.sampT, C.rollT, C.drvT, C.savedAt, C.full = {}, {}, -1000, -1000, -1000, -1000, false
  assert(C.on(), "challenges didn't switch on")
  C.roll()
  chats = {}
end
local function entry(name, per, id) local r = C.rows[name:lower()] return r and r[per][id] end
local function prog(name, per, id) local e = entry(name, per, id) return e and e.p or 0 end
local function finished(name, per, id) local e = entry(name, per, id) return (e and e.done > 0) and true or false end
local function total(name) local r = C.rows[name:lower()] return r and r.t and r.t.n or 0 end
local function ids(list) local out = {} for _, pk in ipairs(list) do out[#out + 1] = pk.id end return table.concat(out, ",") end
-- the clock to the next given weekday (1 = Sunday ... 7 = Saturday), at least a day ahead, at h:m:s
local function at(wday, h, m, s)
  local d = os.date("*t", clock + 86400)
  d.hour, d.min, d.sec, d.isdst = 12, 0, 0, nil
  local t = os.time(d)
  while os.date("*t", t).wday ~= wday do t = t + 86400 end
  d = os.date("*t", t)
  d.hour, d.min, d.sec, d.isdst = h, m, s, nil
  clock = os.time(d)
end
local function race(first, second, more)    -- a race of 60 s that the server saw: first won, second came second
  local res = { kind = "race", secs = 60, what = "Ring", players = { first, second }, groups = { { first }, { second } } }
  for k, v in pairs(more or {}) do res[k] = v end
  G.emit(res)
end

test("challenges are off by default: nothing written by any game above, /challenges says so, /daily stays free", function()
  eq(exists("challenges.tsv"), false, "challenges.tsv written while off")
  eq(read("events.log"):find('"ev":"chal', 1, true), nil, "a challenge line in events.log while off")
  C.cfgAt = -1e9
  local t, r = cmd(1, "/challenges")
  eq(r, 1) eq(t, "Challenges are turned off on this server.")
  t, r = cmd(1, "/challenge")
  eq(r, 1)
  t, r = cmd(1, "/daily")
  eq(r, nil, "/daily taken while off") eq(t, "")
  t, r = cmd(1, "/weekly")
  eq(r, nil, "/weekly taken while off")
  cmd(1, "/help")
  assert(not table.concat(to(1), " "):find("/challenges", 1, true), "/challenges in /help while off")
  local dirty = C.dirty
  C.dirty = true
  C.save(true)                              -- even when asked: nothing is saved while off
  C.dirty = dirty
  eq(exists("challenges.tsv"), false, "saved while off")
end)

test("a damaged challenges.tsv while off: nothing logged, the file left alone; switched on: told once, nothing counted, fixed: on again", function()
  local bad = "#v\t1\n#day\t2026-12-01\td_km:20:30\nAlice\td\td_km\t5\t0\t\n"      -- no #end
  write("challenges.tsv", bad)
  write("games.txt", GAMES_ALL) G.cfgNow()
  chal("on=off\n")
  local before = logged("chalerror")
  C.load()                                  -- what the plugin does when it starts
  eq(C.paused, true, "damaged file not noticed")
  wait(60)
  eq(logged("chalerror"), before, "chalerror logged while off")
  eq(read("challenges.tsv"), bad, "the file was changed while off")
  chal("on=on\n")
  wait(25)
  eq(logged("chalerror"), before + 1, "told once")
  eq(read("challenges.tsv"), bad, "a damaged file was overwritten")
  eq(C.on(), false, "on with a damaged file")
  race("Alice", "Bob")
  eq(next(C.rows), nil, "counted while paused")
  local t = cmd(1, "/challenges")
  eq(t, "Challenges are turned off on this server.")
  write("challenges.tsv", bad .. "#end\n")
  wait(11)
  eq(C.paused, false, "not picked up again") eq(C.on(), true)
  eq(logged("chalerror"), before + 1, "told again")
  chal("on=off\n")
end)

test("1.22.1: challenges off with challenges.txt there: /daily and /weekly say so; with no challenges.txt they stay free", function()
  chal("on=off\n")
  local t, r = cmd(1, "/daily")
  eq(r, 1, "/daily silent while off") eq(t, "Challenges are turned off on this server.")
  t, r = cmd(1, "/weekly")
  eq(r, 1, "/weekly silent while off") eq(t, "Challenges are turned off on this server.")
  os.remove(DIR .. "challenges.txt") C.cfgAt = -1e9
  t, r = cmd(1, "/daily")
  eq(r, nil, "/daily taken with no challenges.txt") eq(t, "")
  chal("on=off\n")
end)

test("switched on: the first tick picks 2 for today and 2 for this week and writes them down", function()
  at(4, 10, 0, 0)
  os.remove(DIR .. "challenges.tsv")
  write("games.txt", GAMES_ALL) G.cfgNow()
  chal("on=on\n")
  C.load()
  local before = logged("chalpick")
  tick()
  local f = read("challenges.tsv")
  eq(C.day, C.dayKey(clock)) eq(C.week, C.weekKey(clock))
  eq(#C.picks.d, 2) eq(#C.picks.w, 2)
  assert(f:find("#v\t1\n#day\t" .. C.day .. "\t" .. C.pickText(C.picks.d) .. "\n#week\t" .. C.week .. "\t" .. C.pickText(C.picks.w) .. "\n#end\n", 1, true),
    "challenges.tsv: " .. f)
  assert(C.pickText(C.picks.d):match("^d_[%w_]+:%d+:%d+,d_[%w_]+:%d+:%d+$"), C.pickText(C.picks.d))
  eq(logged("chalpick"), before + 2)
  assert(lastEvent("chalpick"):find('"period":"w","key":"' .. C.week .. '","ids":["w_', 1, true), lastEvent("chalpick"))
  tick(40)
  eq(logged("chalpick"), before + 2, "picked again")
  chats = {}
  cmd(1, "/help")
  assert(table.concat(to(1), "\n"):find("/challenges  -  Daily and weekly challenges", 1, true), "/help: " .. table.concat(to(1), "\n"))
end)

test("the week starts on Monday", function()
  local function day(y, m, d) return os.time({ year = y, month = m, day = d, hour = 15 }) end
  eq(C.weekKey(day(2026, 12, 1)), "2026-11-30", "Tuesday")
  eq(C.weekKey(day(2026, 12, 6)), "2026-11-30", "Sunday")
  eq(C.weekKey(day(2026, 12, 7)), "2026-12-07", "Monday")
  eq(C.weekKey(day(2027, 1, 1)), "2026-12-28", "Friday, a new year")
  eq(C.weekKey(os.time({ year = 2026, month = 3, day = 1, hour = 0, min = 30 })), "2026-02-23", "Sunday just after midnight")
  eq(C.dayKey(day(2026, 12, 1)), "2026-12-01")
end)

test("the picks: the same date always gives the same ones, only games that are on, none when everything is off", function()
  write("games.txt", GAMES_ALL) G.cfgNow()
  chal("on=on\n")
  C.on()
  eq(ids(C.pick("d", "2026-12-01")), "d_races,d_win", "the golden list")
  eq(ids(C.pick("d", "2026-12-01")), "d_races,d_win", "twice")
  eq(ids(C.pick("w", "2026-11-30")), "w_tracks,w_busts")
  chal("on=on\ndaily=3\n")
  C.on()
  eq(ids(C.pick("d", "2026-12-01")), "d_races,d_win,d_cnr")
  write("games.txt", (GAMES_ALL:gsub("race=on", "race=off")))
  for i = 1, 40 do
    local key = string.format("2027-01-%02d", i % 28 + 1)
    for _, pk in ipairs(C.pick(i % 2 == 0 and "d" or "w", key)) do
      assert(not (pk.id == "d_races" or pk.id == "d_win" or pk.id == "w_races" or pk.id == "w_wins" or pk.id == "w_tracks"),
        "a race challenge with races off: " .. pk.id)
    end
  end
  write("games.txt", "race=off\ncnr=off\ntag=off\nderby=off\nkoth=off\nhide=off\nbadges=on\n")
  eq(ids(C.pick("d", "2026-12-01")), "d_km", "only distance needs no game")
  chalFresh(only({}))
  eq(#C.picks.d, 0) eq(#C.picks.w, 0)
  local t = cmd(1, "/daily")
  eq(t, "No challenges today - the games they need are turned off.")
  t = cmd(1, "/weekly")
  eq(t, "No challenges this week - the games they need are turned off.")
end)

test("races count with 2 drivers after 20 seconds: not a quick one, not alone, not a driver without a place", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "d_win=3" }))
  eq(#C.picks.d, 2) eq(#C.picks.w, 0)
  moneyRace({ "Bob", "Alice" }, 33)
  eq(prog("Alice", "d", "d_races"), 1) eq(prog("Bob", "d", "d_races"), 1)
  eq(prog("Bob", "d", "d_win"), 1, "the winner") eq(prog("Alice", "d", "d_win"), 0, "second place won")
  moneyRace({ "Bob", "Alice" }, 5)
  eq(prog("Bob", "d", "d_races"), 1, "a race of 5 seconds")
  moneyRace({ "Alice" }, 33)
  eq(prog("Alice", "d", "d_races"), 1, "driving alone")
  race("Bob", "Alice", { groups = { { "Bob" } }, zero = { "Alice" }, flags = { alice = "far" } })
  eq(prog("Bob", "d", "d_races"), 2) eq(prog("Alice", "d", "d_races"), 1, "a flagged driver")
  race("Bob", "Alice", { groups = { { "Bob", "Alice" } } })
  eq(prog("Bob", "d", "d_win"), 2, "a tie for first is no win")
  race("Bob", "Dave")
  eq(C.rows.dave, nil, "a driver who left")
end)

test("cops and robbers and party games count like credits pay", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_party=9", "d_derby=9", "d_cnr=9", "w_partywin=9", "w_busts=9" }))
  eq(ids(C.picks.d):len() > 0, true) eq(#C.picks.d, 3) eq(#C.picks.w, 2)
  G.emit({ kind = "cnr", secs = 59, players = { "Alice", "Bob" }, busts = { { cop = "Bob", robber = "Alice" } } })
  eq(next(C.rows), nil, "a chase of 59 seconds")
  G.emit({ kind = "derby", secs = 59, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } }, winners = { "Alice" } })
  eq(next(C.rows), nil, "a party game of 59 seconds")
  G.emit({ kind = "cnr", secs = 60, players = { "Alice", "Bob" }, busts = { { cop = "Bob", robber = "Alice" }, { cop = "Bob", robber = "Alice" } } })
  eq(prog("Alice", "d", "d_cnr"), 1) eq(prog("Bob", "d", "d_cnr"), 1) eq(prog("Bob", "w", "w_busts"), 2) eq(prog("Alice", "w", "w_busts"), 0)
  G.emit({ kind = "derby", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob" } }, winners = { "Alice" } })
  eq(prog("Alice", "d", "d_party"), 1) eq(prog("Bob", "d", "d_derby"), 1) eq(prog("Alice", "w", "w_partywin"), 1)
  eq(prog("Bob", "w", "w_partywin"), 0)
  G.emit({ kind = "koth", secs = 60, players = { "Alice", "Bob" }, groups = { { "Alice", "Bob" } }, winners = { "Alice", "Bob" } })
  eq(prog("Alice", "w", "w_partywin"), 1, "a tie on the hill is no win") eq(prog("Alice", "d", "d_derby"), 1, "king of the hill as a derby")
  G.emit({ kind = "tag", secs = 60, players = { "Alice", "Bob" }, winners = { "Bob" } })
  eq(prog("Bob", "w", "w_partywin"), 1) eq(prog("Bob", "d", "d_party"), 3)
  G.emit({ kind = "hide", secs = 60, players = { "Alice" }, winners = { "Alice" } })
  eq(prog("Alice", "d", "d_party"), 3, "a party game alone")
end)

test("guests take no part", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "d_km=20" }))
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  race("Alice", "Bob")
  G.cars = { { pid = 2, key = "2:0", x = 0, y = 0, z = 0 } } C.drvT = clock C.drive()
  clock = clock + 5
  G.cars = { { pid = 2, key = "2:0", x = 100, y = 0, z = 0 } } C.drive()
  local t, r = cmd(2, "/challenges")
  MP.IsPlayerGuest = nil
  eq(C.rows.bob, nil, "a guest got a row") eq(prog("Alice", "d", "d_races"), 1)
  eq(r, 1) eq(t, "Guests can't do challenges - log in with your BeamMP account.")
  C.save(true)
  eq(read("challenges.tsv"):find("Bob", 1, true), nil, "a guest in the file")
end)

test("credits on: the reward is paid outside the daily limit, after the public line", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=2:40" }))
  fresh()
  money((MONEY:gsub("cap_games=500", "cap_games=30")) .. PRICES)
  race("Alice", "Bob")
  eq(bal("Alice"), 30, "the daily limit for games") eq(prog("Alice", "d", "d_races"), 1)
  race("Alice", "Bob")
  eq(bal("Alice"), 70, "the challenge paid inside the limit")
  eq(E.w.alice.dgames, 30, "counted toward the daily limit") eq(E.w.alice.games, 70, "not counted as earned from games")
  eq(bal("Bob"), 60, "Bob: 2 x 10, and the challenge")
  local said = table.concat(to(1), " | ")
  eq(select(2, said:gsub("You reached today's limit for credits from games%.", "")), 1, "the limit said: " .. said)
  assert(said:find("+40 credits (challenge)", 1, true), said)
  local pub, paid
  for i, c in ipairs(chats) do
    if c.id == -1 and c.text == "Alice completed today's challenge: Finish 2 races!" then pub = i end
    if c.id == 1 and c.text == "+40 credits (challenge)" then paid = i end
  end
  assert(pub and paid and pub < paid, "the public line first: " .. all() .. " / " .. said)
  assert(read("events.log"):find('"ev":"chal","name":"Alice","id":"d_races","period":"d","goal":2,"reward":40}', 1, true), lastEvent("chal"))
  assert(said:find("That's all of today's challenges - new ones tomorrow.", 1, true), said)
  local t = cmd(1, "/daily")
  assert(t:find("Challenge: Finish 2 races - done", 1, true), t)
  money("on=off\n")
end)

test("credits off: still completed, told to everyone, counted, logged with no reward", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_win=1:40", "d_races=9:30" }))
  race("Alice", "Bob")
  eq(finished("Alice", "d", "d_win"), true) eq(finished("Bob", "d", "d_win"), false)
  assert(all():find("Alice completed today's challenge: Win a race!", 1, true), all())
  eq(table.concat(to(1), " "):find("credits", 1, true), nil, "credits said while off")
  assert(lastEvent("chal"):find('"name":"Alice","id":"d_win","period":"d","goal":1,"reward":0}', 1, true), lastEvent("chal"))
  eq(total("Alice"), 1)
  eq(table.concat(to(1), " "):find("That's all", 1, true), nil, "all done with one still open")
  race("Alice", "Bob")
  eq(total("Alice"), 1, "completed twice")
  local t = cmd(1, "/daily")
  assert(t:find("Challenge: Finish 9 races - 2 of 9 | ", 1, true) or t:find("Challenge: Finish 9 races - 2 of 9", 1, true), t)
  eq(t:find("credits", 1, true), nil, "credits shown while off")
end)

test("targets and rewards stay as they were picked until the next day", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=3:30" }))
  chal(only({ "d_races=1:99" }))
  C.on()
  race("Alice", "Bob")
  eq(C.picks.d[1].target, 3) eq(C.picks.d[1].reward, 30)
  eq(prog("Alice", "d", "d_races"), 1) eq(finished("Alice", "d", "d_races"), false, "the new target counted")
  clock = clock + 86400
  tick()
  eq(C.picks.d[1].target, 1, "the next day") eq(C.picks.d[1].reward, 99)
end)

test("a new day: today's progress goes, this week's and the totals stay; a new week: the week's goes too", function()
  at(4, 23, 59, 40)                         -- a Wednesday night
  chalFresh(only({ "d_races=5", "d_win=1", "w_races=50", "w_tracks=5" }))
  race("Alice", "Bob", { what = "Ring" })
  race("Alice", "Bob", { what = "Hill" })
  race("Alice", "Bob", { what = "ring" })
  race("Alice", "Bob", { what = "" })
  eq(prog("Alice", "d", "d_races"), 4) eq(prog("Alice", "w", "w_races"), 4)
  eq(prog("Alice", "w", "w_tracks"), 2, "two tracks (names compared in lower case; no name is no track)")
  eq(total("Alice"), 1)
  local day1, week1 = C.day, C.week
  clock = clock + 30
  tick()
  assert(C.day ~= day1, "no new day") eq(C.week, week1)
  eq(prog("Alice", "d", "d_races"), 0) eq(prog("Alice", "w", "w_races"), 4) eq(prog("Alice", "w", "w_tracks"), 2) eq(total("Alice"), 1)
  local f = read("challenges.tsv")
  assert(f:find("#day\t" .. C.day .. "\t", 1, true), f)
  eq(f:find("\td\t", 1, true), nil, "yesterday's rows kept: " .. f)
  assert(f:find("Alice\tw\tw_tracks\t2\t0\t", 1, true), f)
  assert(f:find("Alice\tt\tall\t1\t", 1, true), f)
  at(2, 0, 0, 10)                           -- Monday
  tick()
  eq(C.week, C.dayKey(clock), "Monday is the week's key")
  eq(prog("Alice", "w", "w_races"), 0) eq(total("Alice"), 1)
  eq(read("challenges.tsv"):find("\tw\t", 1, true), nil, "last week's rows kept")
end)

test("a restart keeps the picks and the progress, also from a .tmp left between two steps of a save", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "w_tracks=5" }))
  race("Alice", "Bob", { what = "Ring" })
  race("Bob", "Alice", { what = "Hill" })
  C.save(true)
  local before = C.text()
  C.rows, C.picks = {}, { d = {}, w = {} }
  C.load()
  eq(C.text(), before, "after a restart")
  eq(prog("Bob", "w", "w_tracks"), 2)
  os.rename(DIR .. "challenges.tsv", DIR .. "challenges.tsv.tmp")
  C.load()
  eq(C.text(), before, "from the .tmp")
  os.rename(DIR .. "challenges.tsv.tmp", DIR .. "challenges.tsv")
  tick()
  eq(C.text(), before, "the same day picked again")
end)

test("distance: 5 to 400 m between two looks counts, a jump doesn't, two cars count once", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_km=20" }))
  for s = 1, 300 do clock = clock + 1 car[1] = { s * 20, 900, tim = s } tick(4) end
  eq(prog("Alice", "d", "d_km"), 5900, "5 minutes at 20 m/s (the first look has nothing to compare with)")
  eq(C.rows.bob, nil, "a player without a car")
  car[1] = nil
  local t = cmd(1, "/daily")
  assert(t:find("Challenge: Drive 20 km - 5 of 20", 1, true), t)
  local before = prog("Alice", "d", "d_km")
  C.pos, C.drvT = {}, clock
  G.cars = { { pid = 1, key = "1:0", x = 0, y = 0, z = 0 }, { pid = 1, key = "1:1", x = 1000, y = 0, z = 0 } }
  C.drive()
  clock = clock + 5
  G.cars = { { pid = 1, key = "1:0", x = 500, y = 0, z = 0 }, { pid = 1, key = "1:1", x = 1000, y = 0, z = 0 } }
  C.drive()
  eq(prog("Alice", "d", "d_km"), before, "a jump of 500 m")
  clock = clock + 5
  G.cars = { { pid = 1, key = "1:0", x = 550, y = 0, z = 0 }, { pid = 1, key = "1:1", x = 1120, y = 0, z = 0 } }
  C.drive()
  eq(prog("Alice", "d", "d_km"), before + 120, "two cars: the bigger step only")
  clock = clock + 60
  G.cars = { { pid = 1, key = "1:0", x = 650, y = 0, z = 0 } }
  C.drive()
  eq(prog("Alice", "d", "d_km"), before + 120, "a step after a long gap")
  esMsgLeft(1)
  eq(C.pos["1:0"], nil, "positions kept after leaving")
  -- finishing it: 20 km
  C.rows.alice.d.d_km.p = 19950
  clock = clock + 5
  G.cars = { { pid = 1, key = "1:0", x = 650, y = 0, z = 0 } } C.drive()
  clock = clock + 5
  G.cars = { { pid = 1, key = "1:0", x = 750, y = 0, z = 0 } } C.drive()
  eq(finished("Alice", "d", "d_km"), true)
  assert(all():find("Alice completed today's challenge: Drive 20 km!", 1, true), all())
  eq(C.wantsKm(), true, "Bob and Boss haven't finished")
  G.cars = {}
end)

test("10 challenges give a badge, once", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_win=1" }))
  G.badges.alice = G.badges.alice or {}
  G.badges.alice.chal_10 = nil
  C.rows.alice = { name = "Alice", d = {}, w = {}, t = { n = 9, last = 1 } }
  C.ntot = C.ntot + 1
  race("Alice", "Bob")
  eq(total("Alice"), 10)
  assert(all():find("Alice earned a badge: Go-getter (complete 10 challenges)", 1, true), all())
  clock = clock + 86400
  tick()
  race("Alice", "Bob")
  eq(total("Alice"), 11)
  eq(select(2, read("badges.tsv"):gsub("Alice\tchal_10\t", "")), 1, "the badge twice")
end)

test("only games started by an admin count, when the owner says so; distance always counts", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "d_km=20" }, "count=admins\n"))
  moneyRace({ "Bob", "Alice" }, 33)
  eq(prog("Bob", "d", "d_races"), 0, "a race Bob started")
  race("Alice", "Bob", { byAdmin = true })
  eq(prog("Bob", "d", "d_races"), 1, "a race an admin started")
  local km0 = prog("Bob", "d", "d_km")
  C.pos, C.drvT = {}, clock
  G.cars = { { pid = 2, key = "2:0", x = 0, y = 0, z = 0 } } C.drive()
  clock = clock + 5
  G.cars = { { pid = 2, key = "2:0", x = 50, y = 0, z = 0 } } C.drive()
  eq(prog("Bob", "d", "d_km"), km0 + 50)
  G.cars = {}
end)

test("a name the file can't keep gets no row: \" Bob\" never takes Bob's progress", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5" }))
  players[4] = " Bob"
  race(" Bob", "Bob")
  eq(C.rows[" bob"], nil, "a row for \" Bob\"") eq(prog("Bob", "d", "d_races"), 1)
  local t, r = cmd(4, "/challenges")
  players[4] = nil
  eq(r, 1) eq(t, "Challenges can't count for a name that starts or ends with a space.")
  C.save(true)
  C.load()
  local n = 0
  for k in pairs(C.rows) do if k:find("bob", 1, true) then n = n + 1 end end
  eq(n, 1, "Bob's rows") eq(prog("Bob", "d", "d_races"), 1)
  eq(read("challenges.tsv"):find("\n Bob", 1, true), nil)
end)

test("a race that ends just after midnight counts for the new day", function()
  at(4, 23, 59, 50)
  chalFresh(only({ "d_races=5" }))
  race("Alice", "Bob")
  eq(prog("Alice", "d", "d_races"), 1)
  local day1 = C.day
  clock = clock + 11                        -- 00:00:01, and no tick in between
  race("Alice", "Bob")
  assert(C.day ~= day1, "still yesterday") eq(C.day, C.dayKey(clock))
  eq(prog("Alice", "d", "d_races"), 1, "counted for yesterday, or lost")
end)

test("/challenges, /daily and /weekly: one period each, every challenge on a line that starts with Challenge:", function()
  at(4, 10, 0, 0)
  chalFresh("on=on\n")
  local t, r = cmd(1, "/challenges")
  eq(r, 1)
  local got = to(1)
  eq(#got, 6, t)
  eq(got[1], "Today's challenges - new ones in 14 h:")
  eq(got[4], "This week's challenges - new ones in 5 days:")
  for _, i in ipairs({ 2, 3, 5, 6 }) do assert(got[i]:find("^Challenge: .+ %- 0 of %d+$"), got[i]) end
  t = cmd(1, "/daily")
  eq(#to(1), 3) eq(t:find("This week's", 1, true), nil, t)
  t = cmd(1, "/weekly")
  eq(#to(1), 3) eq(t:find("Today's", 1, true), nil, t)
  clock, chats = clock + 2, {}
  esOnChat(1, "Alice", "/weekly")
  eq(esOnChat(1, "Alice", "/weekly"), 1)
  eq(#to(1), 3, "two answers within 2 seconds")
  at(1, 23, 30, 0)                          -- Sunday night
  chalFresh("on=on\n")
  t = cmd(1, "/challenges")
  assert(t:find("Today's challenges - new ones in less than an hour:", 1, true), t)
  assert(t:find("This week's challenges - new ones tomorrow:", 1, true), t)
  fresh()
  money(MONEY .. PRICES)
  t = cmd(1, "/challenges")
  assert(t:find("^Today's.-Challenge: .+ %- 0 of %d+ %(%d+ credits%)"), t)
  money("on=off\n")
  chal("on=off\n")
end)

test("the limits hold: players, all-time totals and tracks; chalfull told once; no empty row for a player over the limit", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "w_tracks=20" }))
  local maxP, maxT, maxK = C.MAX.players, C.MAX.totals, C.MAX.tracks
  C.MAX.players, C.MAX.tracks = 1, 2
  local before = logged("chalfull")
  race("Alice", "Bob", { what = "A" })
  race("Alice", "Bob", { what = "B" })
  race("Alice", "Bob", { what = "C" })
  C.MAX.players, C.MAX.tracks = maxP, maxK
  eq(prog("Alice", "d", "d_races"), 3) eq(prog("Alice", "w", "w_tracks"), 2, "more tracks than the most")
  eq(C.rows.bob, nil, "a row for a player over the limit") eq(C.nplay, 1)
  eq(logged("chalfull"), before + 1, "chalfull not told exactly once")
  -- all-time totals: when full, the one added to the longest ago makes room
  chalFresh(only({ "d_win=1" }))
  C.MAX.totals = 1
  race("Alice", "Bob")
  clock = clock + 1
  race("Bob", "Alice")
  C.MAX.totals = maxT
  eq(total("Bob"), 1) eq(total("Alice"), 0, "the older total kept") eq(C.ntot, 1)
  eq(finished("Alice", "d", "d_win"), true, "today's progress lost with the total")
end)

test("a weekly challenge: told to everyone as this week's, and written down at once", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "w_wins=1" }))
  race("Alice", "Bob")
  assert(all():find("Alice completed this week's challenge: Win a race!", 1, true), all())
  assert(table.concat(to(1), " "):find("That's all of this week's challenges - new ones on Monday.", 1, true), table.concat(to(1), " | "))
  local f = read("challenges.tsv")
  assert(f:find("Alice\tw\tw_wins\t1\t" .. clock .. "\t\n", 1, true), "a completion not saved at once: " .. f)
  assert(f:find("Alice\tt\tall\t1\t" .. clock .. "\t\n", 1, true), f)
end)

test("a name twice in one result counts once; distance in whole metres; two cars: the bigger step also when it comes first", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5", "d_km=20" }))
  G.emit({ kind = "race", secs = 60, what = "Ring", players = { "Alice", "Bob" }, groups = { { "Alice" }, { "Bob", "alice" } } })
  eq(prog("Alice", "d", "d_races"), 1, "counted twice") eq(prog("Bob", "d", "d_races"), 1)
  C.pos, C.drvT = {}, clock
  G.cars = { { pid = 1, key = "1:0", x = 0, y = 0, z = 0 }, { pid = 1, key = "1:1", x = 1000, y = 0, z = 0 } }
  C.drive()
  clock = clock + 5
  G.cars = { { pid = 1, key = "1:0", x = 100, y = 100, z = 0 }, { pid = 1, key = "1:1", x = 1010, y = 0, z = 0 } }
  C.drive()
  eq(prog("Alice", "d", "d_km"), 141, "the bigger step, rounded down") eq(math.type(prog("Alice", "d", "d_km")), "integer")
  G.cars = {}
end)

-- (final pass) a hand-edited or damaged file must not hold up the server: the number pattern backtracked, and a run of
-- 2000 digits with a letter behind it took it half a minute, every 10 seconds, also while challenges were off
test("a number that goes on for thousands of digits is read at once, in challenges.txt and in challenges.tsv", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_races=5" }))
  local long = string.rep("7", 3000)
  local t0 = os.clock()
  eq(C.int(long .. "x", 0, 10), nil) eq(C.int(long, 0, 10), 10, "a huge number is limited, as before")
  -- what counts as a number is what it was with the pattern
  for text, want in pairs({ [" 12 "] = 12, ["1e2"] = 100, ["7.9"] = 7, ["-0"] = 0, ["+.5e1"] = 5, ["1e999"] = 1000, ["-1e999"] = 0,
                            ["1."] = 1, ["\t3\n"] = 3 }) do
    eq(C.int(text, 0, 1000), want, text)
  end
  for _, text in ipairs({ "", ".", "e", "+", "1e", "e5", "1 2", "1_0", "0x10", "0X1p4", "inf", "-inf", "nan", "NaN", "infinity", "1,5",
                          "12abc", "1.2.3", "++1" }) do
    eq(C.int(text, 0, 1000), nil, text)
  end
  chal("on=on\ndaily=" .. long .. "x\nweekly=3\nitem=d_races\ton\t" .. long .. "x\t" .. long .. "x\n")
  C.readCfg(clock)
  eq(C.c.daily, 2, "the default") eq(C.c.weekly, 3) eq(C.c.item.d_races.target, C.cat("d_races")[5], "the default")
  eq(C.c.item.d_races.reward, C.cat("d_races")[8], "the default")
  eq(C.readPicks("d", "d_races:" .. long .. "x:30"), nil, "a pick with such a number is damaged, like any other text")
  write("challenges.tsv", "#v\t1\n#day\t" .. C.day .. "\td_races:5:30\n#week\t" .. C.week .. "\t\nAlice\td\td_races\t" .. long ..
    "x\t" .. long .. "x\t\n#end\n")
  C.load()
  eq(C.paused, false, "a bad progress number only reads as 0") eq(prog("Alice", "d", "d_races"), 0)
  assert(os.clock() - t0 < 2, "took " .. (os.clock() - t0) .. " s")
  chalFresh(only({ "d_races=5" }))
end)

-- (final pass) the completion was saved at once and the wallet up to 10 s later: a crash in between kept "done"
-- and lost the credits, and a challenge completes only once
test("credits on: the reward is on disk as soon as the challenge is done - the challenge first, then the wallet", function()
  at(4, 10, 0, 0)
  chalFresh(only({ "d_win=1:40" }))
  fresh()
  money(MONEY .. PRICES)
  tick(12)                                  -- the wallet's own 10 s save is behind us
  E.savedAt = clock                         -- ...and the next one is 10 s away
  local order, put = {}, E.put
  E.put = function(path, text) order[#order + 1] = path:match("[^/]+$") return put(path, text) end
  local ok, err = pcall(race, "Alice", "Bob")
  E.put = put
  assert(ok, err)
  eq(finished("Alice", "d", "d_win"), true)
  local list = table.concat(order, ",")
  local c, w = list:find("challenges.tsv", 1, true), list:find("wallet.tsv", 1, true)
  assert(c and w and c < w, "written: " .. list)
  eq(E.dirty, false, "the wallet still waits for its save")
  local have = bal("Alice")
  assert(have >= 40, "not paid: " .. have)
  E.load()                                  -- what a restart reads
  eq(bal("Alice"), have, "the reward wasn't on disk")
  -- a challenge that pays nothing doesn't write the wallet
  chalFresh(only({ "d_win=1:0" }))
  fresh()
  money(MONEY .. PRICES)
  tick(12)
  E.savedAt, order = clock, {}
  E.put = function(path, text) order[#order + 1] = path:match("[^/]+$") return put(path, text) end
  ok, err = pcall(race, "Alice", "Bob")
  E.put = put
  assert(ok, err)
  eq(finished("Alice", "d", "d_win"), true)
  list = table.concat(order, ",")
  assert(list:find("challenges.tsv", 1, true), "written: " .. list)
  eq(list:find("wallet.tsv", 1, true), nil, "the wallet written for no reward: " .. list)
  money("on=off\n")
end)

os.time = realTime
end

-- ------------------------------------------------------------------ titles and name colours
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local K = G.looks
os.time = function(t) if t then return realTime(t) end return clock end     -- the tests above put the real clock back
clock = clock + 100
local LOOKS = "looks=on\ntitle=drifter\tDrifter\t500\ntitle=racer\tRacer\t300\ntitle=rally\tRally\t300\n" ..
              "title=champion\tChampion\t0\ncolour=6\t200\ncolour=c\t100\n"
local MODTXT = "admins=Boss\nfilter=on\nwords=badword\nspam=off\nantibot=off\nchatlog=on\n"
local function modtxt(text) write("moderation.txt", text) clock = clock + 11 end
-- no wallet, garage, titles or owner's changes; then money.txt (default: credits and titles on)
local function lfresh(cfgText)
  for _, f in ipairs({ "cosmetics.tsv", "cosmetics.tsv.tmp", "cosmetics.bak.tsv" }) do os.remove(DIR .. f) end
  fresh()
  money(cfgText or (MONEY .. PRICES .. LOOKS))
  E.cdirty = false
end
local function wear(name, tid, code)
  if tid then assert(K.give(name, "title:" .. tid, 0, "gift"), "give " .. tid) end
  if code then assert(K.give(name, "colour:" .. code, 0, "gift"), "give " .. code) end
  local r = E.k[name:lower()]
  r.wt, r.wc = tid, code
end
local function line(id, msg)       -- a chat line: what esOnChat gives BeamMP; to(-1) is what everyone got from the plugin
  clock = clock + 2
  chats = {}
  return esOnChat(id, players[id], msg)
end
local function quiet(fn) local shown = print print = function() end local ok, err = pcall(fn) print = shown assert(ok, err) end
local OFF = "Titles and name colours are turned off on this server."
modtxt(MODTXT)
car[1], car[2], car[3], car[4] = nil, nil, nil, nil

test("titles: a wearer's line is re-sent as [Drifter] ^6Alice^r: hi; Discord gets the plain line, the chat history keeps it as shown", function()
  lfresh()
  wear("Alice", "drifter", "6")
  write("bridge.txt", "bridge=on\n")
  clock = clock + 11
  eq(line(1, "hi"), 1, "the guard must hand BeamMP a 1")
  eq(#to(-1), 1) eq(to(-1)[1], "[Drifter] ^6Alice^r: hi")
  assert(read("events.log"):find('"ev":"chat","name":"Alice","msg":"hi"}\n', 1, true), "not relayed with the plain name")
  local last = read("chat.log"):match("([^\n]*)\n$")
  assert(last:find('"name":"Alice","msg":"hi"}', 1, true), "chat.log: " .. last)
  -- ^ codes go (again and again), control characters can't start a second line
  line(1, "^chi ^4there")
  eq(to(-1)[1], "[Drifter] ^6Alice^r: hi there")
  line(1, "a^^44b")
  eq(to(-1)[1], "[Drifter] ^6Alice^r: ab")
  line(1, "hi\n[Admin] Boss: x\r")
  eq(to(-1)[1], "[Drifter] ^6Alice^r: hi [Admin] Boss: x ")
  eq(to(-1)[1]:find("%c"), nil, "a control character in the line")
  -- nothing left once the codes are gone: BeamMP's own line
  eq(line(1, "^^cc^4"), nil) eq(#to(-1), 0)
  -- only a title, only a colour
  E.k.alice.wc = nil
  line(1, "x") eq(to(-1)[1], "[Drifter] Alice: x")
  E.k.alice.wt, E.k.alice.wc = nil, "6"
  line(1, "x") eq(to(-1)[1], "^6Alice^r: x")
  -- a player who wears nothing: BeamMP's own line, relayed as before
  eq(line(2, "plain line"), nil) eq(#to(-1), 0)
  assert(read("events.log"):find('"ev":"chat","name":"Bob","msg":"plain line"}', 1, true))
  -- commands are never decorated
  eq(line(1, "/money"), 1) eq(#to(-1), 0)
  -- a message near the 500-byte limit still goes out decorated, whole
  local long = string.rep("a", 500)
  eq(line(1, long), 1) eq(to(-1)[1], "^6Alice^r: " .. long)
  os.remove(DIR .. "bridge.txt")
  clock = clock + 11
end)

test("1.23 honest chat: accents, an emoji and non-Latin letters arrive as typed (only odd characters are cleaned)", function()
  lfresh()
  wear("Alice", "drifter", "6")
  write("bridge.txt", "bridge=on\n")
  clock = clock + 11
  local msg = "Szia! Árvíztűrő tükörfúrógép 🚗 Привет 名前 ¡olé!"
  eq(line(1, msg), 1)
  eq(to(-1)[1], "[Drifter] ^6Alice^r: " .. msg)
  assert(read("events.log"):find('"ev":"chat","name":"Alice","msg":"' .. msg .. '"}\n', 1, true), "events.log changed the letters")
  assert(read("chat.log"):match("([^\n]*)\n$"):find('"msg":"' .. msg .. '"}', 1, true), "chat.log changed the letters")
  -- a player who wears nothing: the line stays BeamMP's own, and the relayed copy keeps the letters too
  eq(line(2, msg), nil)
  assert(read("events.log"):find('"ev":"chat","name":"Bob","msg":"' .. msg .. '"}\n', 1, true), "relay changed the letters")
  os.remove(DIR .. "bridge.txt")
  clock = clock + 11
end)

test("titles: muted and filtered lines, guests, titles off, credits off and a title no longer in the list stay BeamMP's", function()
  lfresh()
  wear("Alice", "drifter", "6")
  eq(line(1, "a badword here"), 1) eq(#to(-1), 0, "a filtered line was re-sent")
  line(3, "/mute Alice 5")
  eq(line(1, "hello"), 1) eq(#to(-1), 0, "a muted line was re-sent")
  line(3, "/unmute Alice")
  eq(line(1, "hello"), 1) eq(to(-1)[1], "[Drifter] ^6Alice^r: hello")
  MP.IsPlayerGuest = function(pid) return pid == 1 end
  eq(line(1, "as a guest"), nil) eq(#to(-1), 0, "a guest's line was decorated")
  eq(cmd(1, "/title"), "Guests can't have titles or name colours - log in with your BeamMP account.")
  eq(cmd(1, "/buy title racer"), "Guests can't have titles or name colours - log in with your BeamMP account.")
  local t = cmd(1, "/shop titles")
  assert(t:find("^Titles you can buy: "), "guests may look at the list: " .. t)
  MP.IsPlayerGuest = nil
  money(MONEY .. PRICES .. (LOOKS:gsub("looks=on", "looks=off")))
  eq(line(1, "off"), nil) eq(#to(-1), 0, "decorated while titles are off")
  eq(cmd(1, "/title"), OFF) eq(cmd(1, "/colour"), OFF) eq(cmd(1, "/color red"), OFF)
  eq(cmd(1, "/shop titles"), OFF) eq(cmd(1, "/buy title racer"), OFF)
  t = cmd(1, "/shop")
  eq(t:find("/shop titles", 1, true), nil, "the hint while off")
  esOnChat(1, "Alice", "/help")
  eq(table.concat(to(1), "\n"):find("/title", 1, true), nil, "/title in /help while off")
  money("on=off\n" .. LOOKS)
  eq(line(1, "credits off"), nil) eq(cmd(1, "/title"), OFF)
  -- the title leaves the list: hidden at once, the colour stays; it is still owned
  money(MONEY .. PRICES .. (LOOKS:gsub("title=drifter\tDrifter\t500\n", "")))
  line(1, "x") eq(to(-1)[1], "^6Alice^r: x")
  eq(K.owns("alice", "title:drifter"), true, "a title left the list and the player lost it")
  money(MONEY .. PRICES .. LOOKS)
  line(1, "x") eq(to(-1)[1], "[Drifter] ^6Alice^r: x", "back in the list")
  esOnChat(1, "Alice", "/help")
  assert(table.concat(to(1), "\n"):find("/title name  -  Wear one of your titles", 1, true), "/help: " .. table.concat(to(1), "\n"))
end)

-- (final pass) the filter read the line as typed, and the title line was sent without its ^ codes: "ba^1dword"
-- passed the filter and went out to everyone as "badword"
test("titles: ^ codes don't get a filtered word, a link, @everyone or a kick word past the filter", function()
  lfresh()
  wear("Alice", "drifter", "6")
  clock = clock + 700                       -- earlier strikes are forgotten
  eq(line(1, "you ba^1dword"), 1) eq(#to(-1), 0, "re-sent: " .. tostring(to(-1)[1]))
  eq(to(1)[1], "Your message was blocked by the chat filter.")
  eq(line(1, "join disc^0ord.gg/abc now"), 1) eq(#to(-1), 0, "a link re-sent: " .. tostring(to(-1)[1]))
  clock = clock + 700
  eq(line(1, "@every^fone look"), 1) eq(#to(-1), 0)
  eq(line(1, "ba^^11dword"), 1) eq(#to(-1), 0, "a code inside a code")
  clock = clock + 700
  eq(line(2, "you ba^1dword"), 1, "without a title the game draws the same word")
  eq(line(1, "a good^1word"), 1) eq(to(-1)[1], "[Drifter] ^6Alice^r: a goodword", "a clean line still goes out")
  modtxt(MODTXT .. "kickwords=slur\n")
  local n = #dropped
  eq(line(1, "you sl^rur"), 1)
  eq(#dropped, n + 1, "not kicked") eq(dropped[#dropped], 1)
  eq(to(-1)[1], "Alice was kicked for using a banned word.") eq(#to(-1), 1, "the line went out too")
  eq(line(3, "an admin says sl^rur"), nil, "admins are never kicked for a word") eq(#dropped, n + 1)
  modtxt(MODTXT)
  clock = clock + 700
end)

-- (final pass) "!pm Bob ..." isn't a command of this plugin, so it was re-sent to everyone behind the title, also
-- when the plugin it belongs to hides it
test("titles: a line that looks like another plugin's command is left to BeamMP, never re-sent", function()
  lfresh()
  wear("Alice", "drifter", "6")
  for _, m in ipairs({ "!pm Bob my secret", ";ban Bob cheating", "/8ball will it rain", "  /8ball", ".help", "#team hi", "$pay Bob 5", "/ hm" }) do
    eq(line(1, m), nil, m) eq(#to(-1), 0, "re-sent: " .. m)
  end
  for _, m in ipairs({ "#1 driver here", "... what", "!!!", "$5 says no", "hi /there", "wow!" }) do
    eq(line(1, m), 1, m) eq(to(-1)[1], "[Drifter] ^6Alice^r: " .. m)
  end
end)

test("/buy title and /buy colour: the price first, the same again buys; the item is written before the wallet; shop and garage", function()
  lfresh()
  E.wallet("Alice", true).bal = 1000
  local order, put = {}, E.put
  E.put = function(path, text) order[#order + 1] = path:match("[^/]+$") return put(path, text) end
  local ok, err = pcall(function()
    eq(cmd(1, "/buy title drift"), "[Drifter] costs 500 credits and you have 1000. Type /buy title Drifter again within 30 seconds to buy it.")
    eq(exists("cosmetics.tsv"), false, "bought on the first /buy")
    eq(cmd(1, "/buy title DRIFTER"), "You bought the title [Drifter] for 500 credits. You have 500 left. Wear it: /title Drifter")
  end)
  E.put = put
  assert(ok, err)
  eq(bal("Alice"), 500)
  eq(table.concat(order, ","), "garage.tsv,cosmetics.tsv,wallet.tsv", "the order of the writes")
  assert(read("cosmetics.tsv"):match("^#v\t1\no\tAlice\ttitle\tdrifter\t%d+\t500\tbuy\n#end\n$"), "cosmetics.tsv: " .. read("cosmetics.tsv"))
  assert(read("wallet.tsv"):find("\nAlice\t500\t", 1, true), "wallet.tsv: " .. read("wallet.tsv"))
  assert(lastEvent("buylook"):find('"name":"Alice","look":"title","id":"drifter","text":"Drifter","price":500}', 1, true), lastEvent("buylook"))
  eq(cmd(1, "/buy title drifter"), "You already own [Drifter].")
  eq(cmd(1, "/buy title champion"), "No title called \"champion\" is for sale. Type /shop titles to see the list.", "price 0 is never free")
  -- 1.22.1: the answer echoes the name as it was typed
  eq(cmd(1, "/buy title Grand Champion"), "No title called \"Grand Champion\" is for sale. Type /shop titles to see the list.")
  eq(cmd(1, "/buy colour Plaid"), "No colour called \"Plaid\" is for sale. Type /shop colours to see the list.")
  eq(cmd(1, "/buy title r"), "Which one? Racer, Rally")
  E.w.alice.bal = 50
  eq(cmd(1, "/buy title racer"), "[Racer] costs 300 credits - you only have 50.")
  E.w.alice.bal = 1000
  eq(cmd(1, "/buy title racer"), "[Racer] costs 300 credits and you have 1000. Type /buy title Racer again within 30 seconds to buy it.")
  money(MONEY .. PRICES .. (LOOKS:gsub("Racer\t300", "Racer\t350")))
  eq(cmd(1, "/buy title racer"), "The price of title Racer changed - it is 350 credits now. Type /buy title Racer again to buy it.")
  eq(cmd(1, "/buy title racer"), "You bought the title [Racer] for 350 credits. You have 650 left. Wear it: /title Racer")
  -- a car quote and a title quote are one quote: the second replaces the first
  eq(cmd(1, "/buy pickup"):find("^pickup costs 50 credits") ~= nil, true)
  eq(cmd(1, "/buy colour orange"), "The name colour orange costs 200 credits and you have 650. Type /buy colour orange again within 30 seconds to buy it.")
  eq(cmd(1, "/buy pickup"):find("^pickup costs 50 credits") ~= nil, true, "the car quote outlived the colour quote")
  eq(cmd(1, "/buy colour orange"):find("^The name colour orange costs") ~= nil, true)
  eq(cmd(1, "/buy color 6"), "You bought the name colour orange for 200 credits. You have 450 left. Use it: /colour orange")
  assert(lastEvent("buylook"):find('"look":"colour","id":"6","text":"orange","price":200}', 1, true), lastEvent("buylook"))
  eq(cmd(1, "/buy colour pink"), "No colour called \"pink\" is for sale. Type /shop colours to see the list.")
  -- (review) credits spent between the price and the buy: nothing bought, nothing taken; a price older than 30 s is said again
  eq(cmd(1, "/buy title rally"):find("^%[Rally%] costs 300 credits and you have 450") ~= nil, true)
  E.w.alice.bal = 299
  eq(cmd(1, "/buy title rally"), "[Rally] costs 300 credits - you only have 299.") eq(bal("Alice"), 299)
  eq(K.owns("alice", "title:rally"), false, "bought without the credits")
  E.w.alice.bal = 450
  eq(cmd(1, "/buy title rally"):find("^%[Rally%] costs 300") ~= nil, true)
  clock = clock + 31
  eq(cmd(1, "/buy title rally"):find("^%[Rally%] costs 300") ~= nil, true, "bought on a price said more than 30 seconds ago")
  eq(K.owns("alice", "title:rally"), false) eq(bal("Alice"), 450)
  eq(cmd(1, "/buy colour"), "Name colours you can buy: red 100 | Type /buy colour <name> to buy one.")
  eq(cmd(1, "/shop titles"), "Titles you can buy: Rally 300 | Type /buy title <name> to buy one.")
  eq(cmd(2, "/shop colors"), "Name colours you can buy: red 100, orange 200 | Type /buy colour <name> to buy one.")
  eq(cmd(2, "/shop"), "Cars you can unlock: pickup 50, etkc 80, etk800 100 | Titles and name colours: /shop titles, /shop colours")
  eq(cmd(1, "/garage"), "You haven't unlocked any cars yet. Type /shop to see what's for sale. | Your titles: Drifter, Racer | Your name colours: orange")
  eq(cmd(2, "/garage"), "You haven't unlocked any cars yet. Type /shop to see what's for sale.")
  money(MONEY .. PRICES .. "looks=on\ntitle=champion\tChampion\t0\n")
  eq(cmd(2, "/shop titles"), "No titles are for sale here.") eq(cmd(2, "/shop colours"), "No name colours are for sale here.")
  eq(cmd(2, "/shop"), "Cars you can unlock: pickup 50, etkc 80, etk800 100", "the hint with nothing for sale")
end)

test("/title and /colour: wear what you own, a unique start, off; colour names in the chat's language, one by one", function()
  lfresh()
  for _, k in ipairs({ "title:drifter", "title:racer", "title:rally", "colour:6", "colour:c" }) do K.give("Alice", k, 0, "gift") end
  E.cdirty = false
  eq(cmd(1, "/title"), "Your titles: Drifter, Racer, Rally | You're not wearing a title. Pick one: /title <name>")
  eq(cmd(1, "/title ra"), "Which one? Racer, Rally")
  eq(cmd(1, "/title DRI"), "You're now wearing [Drifter].")
  eq(E.k.alice.wt, "drifter") eq(E.cdirty, true, "a new title worn isn't saved") eq(E.dirty, true)
  eq(cmd(1, "/title champion"), "You don't own a title called \"champion\". Type /title to see yours.")
  eq(cmd(1, "/title"), "Your titles: Drifter, Racer, Rally | You're wearing [Drifter]. Change it: /title <name>, or /title off.")
  eq(cmd(1, "/title off"), "Title removed.") eq(E.k.alice.wt, nil)
  eq(cmd(2, "/title"), "You don't have any titles yet. Type /shop titles to see what's for sale.")
  eq(cmd(2, "/colour"), "You don't have any name colours yet. Type /shop colours to see what's for sale.")
  cmd(1, "/title")
  chats = {}
  esOnChat(1, "Alice", "/title rally")
  eq(#to(1), 0, "two commands within 2 seconds")
  write("chatlang.tsv", "orange\tOrange\nred\tRot\nYour name colours: {}\tDeine Namensfarben: {}\n")
  clock = clock + 31
  eq(cmd(1, "/colour Orange"), "You're now using the name colour Orange.")
  eq(cmd(1, "/colour rot"), "You're now using the name colour Rot.") eq(E.k.alice.wc, "c")
  eq(cmd(1, "/color"), "Deine Namensfarben: Orange, Rot | Your name colour is Rot. Change it: /colour <name>, or /colour off.")
  eq(cmd(2, "/shop colours"), "Name colours you can buy: Rot 100, Orange 200 | Type /buy colour <name> to buy one.")
  E.wallet("Bob", true).bal = 500
  eq(cmd(2, "/buy colour rot"):find("^The name colour Rot costs 100 credits") ~= nil, true)
  eq(cmd(1, "/colour pink"), "You don't own the name colour \"pink\". Type /colour to see yours.")
  eq(cmd(1, "/colour 6"), "You're now using the name colour Orange.")
  eq(cmd(1, "/colour off"), "Name colour removed.") eq(E.k.alice.wc, nil)
  os.remove(DIR .. "chatlang.tsv")
  clock = clock + 31
  eq(cmd(1, "/colour red"), "You're now using the name colour red.")
end)

test("the owner's changes: title, colour, untitle, uncolour, move, forget, reset looks; a title-only change is saved at once", function()
  lfresh()
  eq(exists("cosmetics.tsv"), false)
  ops("1\t1\ttitle\tAlice\t0\tdrifter\tBoss\n")
  assert(read("cosmetics.tsv"):find("\no\tAlice\ttitle\tdrifter\t%d+\t0\tgift\n#end\n$"), "a title-only change not saved: " .. read("cosmetics.tsv"))
  eq(to(1)[1], "An admin gave you the title [Drifter].")
  assert(lastEvent("moneyop"):find('"name":"Alice","op":"title","amount":0,"text":"Drifter","by":"Boss"}', 1, true), lastEvent("moneyop"))
  local all = "1\t1\ttitle\tAlice\t0\tdrifter\tBoss\n"
  local function more(text) all = all .. text ops(all) end
  chats = {}
  more("2\t1\tcolour\tAlice\t0\t6\tBoss\n3\t1\ttitle\tBob\t0\tgone-title\tBoss\n4\t1\tcolour\tBob\t0\tz\tBoss\n" ..
       "5\t1\ttitle\t Alice\t0\tracer\tBoss\n6\t1\ttitle\tBob\t0\tBAD ID\tBoss\n7\t1\tcolour\tBob\t0\t0\tBoss\n")
  eq(to(1)[1], "An admin gave you the name colour orange.")
  eq(#to(2), 0, "a title that isn't in the list is given without a word")
  eq(K.owns("bob", "title:gone-title"), true) eq(K.owns("bob", "colour:z"), false) eq(K.owns("bob", "colour:0"), false)
  eq(K.owns("alice", "title:racer"), false, "\" Alice\" gave Alice a title") eq(E.k[" alice"], nil)
  assert(lastEvent("moneyop"):find('"name":"Bob","op":"title","amount":0,"text":"gone-title"', 1, true), lastEvent("moneyop"))
  eq(E.seq, 7)
  E.k.alice.wt, E.k.alice.wc = "drifter", "6"
  more("8\t1\tuntitle\tAlice\t0\tdrifter\tBoss\n")
  eq(K.owns("alice", "title:drifter"), false) eq(E.k.alice.wt, nil, "a removed title still worn") eq(E.k.alice.wc, "6")
  more("9\t1\tmove\tAlice\t0\tAlicia\tBoss\n")
  eq(E.k.alice, nil) eq(E.k.alicia.name, "Alicia") eq(E.k.alicia.wc, "6", "the colour moved and is still used")
  more("10\t1\tmove\tAlicia\t0\tBob\tBoss\n")
  eq(E.k.alicia, nil) eq(K.owns("bob", "colour:6"), true) eq(K.owns("bob", "title:gone-title"), true) eq(E.k.bob.wc, "6")
  E.k.bob.wc = nil
  K.give("Carl", "colour:c", 0, "gift") E.k.carl.wc = "c"
  more("11\t1\tmove\tCarl\t0\tBob\tBoss\n")
  eq(E.k.bob.wc, "c", "a name that wears nothing takes the moved one's")
  K.give("Dave", "colour:a", 0, "gift") E.k.dave.wc = "a"
  more("12\t1\tmove\tDave\t0\tBob\tBoss\n")
  eq(E.k.bob.wc, "c", "the name moved into keeps its own") eq(E.k.bob.n, 4)
  more("13\t1\tuncolour\tBob\t0\tc\tBoss\n")
  eq(E.k.bob.wc, nil) eq(K.owns("bob", "colour:c"), false)
  more("14\t1\tforget\tBob\t0\t\tBoss\n")
  eq(E.k.bob, nil, "forgotten")
  K.give("Alice", "title:racer", 0, "gift")
  E.wallet("Alice", true).bal = 9
  E.addCar("Alice", "pickup", 50, "buy")
  more("15\t1\treset\t\t0\tcredits\tBoss\n16\t1\treset\t\t0\tcars\tBoss\n")
  eq(K.owns("alice", "title:racer"), true, "reset credits or cars took the titles")
  E.wallet("Alice", true).bal = 9
  E.addCar("Alice", "pickup", 50, "buy")
  more("17\t1\treset\t\t0\tlooks\tBoss\n")
  eq(next(E.k), nil, "titles reset") eq(bal("Alice"), 9, "reset looks took the credits") eq(E.owns("alice", "pickup"), true)
  eq(read("cosmetics.tsv"), "#v\t1\n#end\n")
  K.give("Alice", "title:racer", 0, "gift")
  more("18\t1\treset\t\t0\tall\tBoss\n")
  eq(next(E.k), nil) eq(next(E.w), nil) eq(next(E.g), nil)
  eq(E.seq, 18)
end)

test("cosmetics.tsv that can't be written: the wallet isn't either, and the next save writes both", function()
  lfresh()
  E.wallet("Alice", true).bal = 1000
  E.save(true)
  local put = E.put
  E.put = function(path, text) if path:find("cosmetics.tsv", 1, true) then return false end return put(path, text) end
  local ok, err = pcall(function()
    cmd(1, "/buy title drifter")
    eq(cmd(1, "/buy title drifter"):find("^You bought the title") ~= nil, true)
  end)
  E.put = put
  assert(ok, err)
  eq(bal("Alice"), 500)
  assert(read("wallet.tsv"):find("\nAlice\t1000\t", 1, true), "the wallet was written without the title: " .. read("wallet.tsv"))
  eq(exists("cosmetics.tsv"), false)
  eq(E.dirty, true) eq(E.cdirty, true)
  clock = clock + 11
  E.save(false)
  assert(read("wallet.tsv"):find("\nAlice\t500\t", 1, true), "wallet.tsv: " .. read("wallet.tsv"))
  assert(read("cosmetics.tsv"):find("\no\tAlice\ttitle\tdrifter\t", 1, true), "cosmetics.tsv: " .. read("cosmetics.tsv"))
  eq(E.dirty, false) eq(E.cdirty, false)
end)

test("credits on, titles never used: no cosmetics.tsv after a minute of play, a car bought and a new day", function()
  lfresh(MONEY .. PRICES)
  E.wallet("Alice", true).bal = 100
  cmd(1, "/buy pickup")
  eq(cmd(1, "/buy pickup"), "You bought pickup for 50 credits. You have 50 left.")
  for _ = 1, 60 do clock = clock + 1 tick(4) end
  clock = clock + 86400
  for _ = 1, 15 do clock = clock + 1 tick(4) end
  eq(exists("garage.bak.tsv"), true, "the day didn't change")
  eq(exists("cosmetics.tsv"), false, "cosmetics.tsv written") eq(exists("cosmetics.bak.tsv"), false)
  -- with titles: the day's copy too
  K.give("Alice", "title:drifter", 0, "gift")
  clock = clock + 11
  tick()
  eq(exists("cosmetics.tsv"), true)
  clock = clock + 86400
  tick()
  assert(read("cosmetics.bak.tsv"):find("\no\tAlice\ttitle\tdrifter\t", 1, true), "no copy at the day change: " .. read("cosmetics.bak.tsv"))
end)

test("cosmetics.tsv: damaged pauses all credits; bad rows, doubles, an unowned wear and the 60 limit are skipped; a .tmp is used", function()
  lfresh()
  E.wallet("Alice", true).bal = 70
  E.save(true)
  write("cosmetics.tsv", "#v\t1\no\tAlice\ttitle\tdrifter\t1\t0\tgift\nw\tAlice\tdrifter\t-\t1\n")
  local before = logged("moneyerror")
  quiet(function() E.load() end)
  eq(E.paused, true) eq(K.on(), false) eq(E.on(), false, "credits on with a damaged cosmetics.tsv")
  eq(logged("moneyerror"), before + 1)
  assert(lastEvent("moneyerror"):find('"file":"cosmetics.tsv"', 1, true), lastEvent("moneyerror"))
  eq(line(1, "x"), nil, "decorated while paused") eq(cmd(1, "/title"), OFF)
  clock = clock + 11
  tick()
  eq(read("cosmetics.tsv"), "#v\t1\no\tAlice\ttitle\tdrifter\t1\t0\tgift\nw\tAlice\tdrifter\t-\t1\n", "the damaged file was changed")
  local rows = { "#v\t1", "o\tAlice\ttitle\tdrifter\t5\t500\tbuy", "o\talice\ttitle\tdrifter\t6\t0\tgift", "o\tAlice\ttitle\tBAD\t1\t0\tgift",
                 "o\tAlice\tcolour\tz\t1\t0\tgift", "o\tAlice\that\tx\t1\t0\tgift", "o\t#ops\ttitle\tracer\t1\t0\tgift",
                 "o\tAlice\ttitle\t" .. string.rep("x", 25) .. "\t1\t0\tgift",
                 "o\tBob\tcolour\t6\t1e999\tlots\tbuy", "w\tAlice\tracer\t6\t9", "w\tAlice\tdrifter\t-\t9", "w\tBob\t-\t6\t9\tx" }
  for i = 1, 70 do rows[#rows + 1] = "o\tCarl\ttitle\tt" .. i .. "\t1\t0\tgift" end
  rows[#rows + 1] = "#end"
  write("cosmetics.tsv", table.concat(rows, "\n") .. "\n")
  clock = clock + 11
  tick()
  eq(E.paused, false, "still paused after the fix")
  eq(E.k.alice.n, 1) eq(E.k.alice.items["title:drifter"].price, 500, "the first row wins") eq(E.k.alice.items["title:drifter"].how, "buy")
  eq(E.k.alice.wt, nil, "a wear of a title the player doesn't own") eq(E.k.alice.wc, nil)
  eq(E.k.bob.wc, "6") eq(E.k.bob.items["colour:6"].t, 100000000000) eq(E.k.bob.items["colour:6"].price, 0)
  eq(E.k["#ops"], nil) eq(E.k.carl.n, 60, "the 60 limit")
  local again = K.parse(E.looksText())
  eq(again.carl.n, 60) eq(again.bob.wc, "6") eq(again.alice.items["title:drifter"].price, 500)
  -- the moment between removing cosmetics.tsv and renaming the new one: the .tmp is complete, so it is used
  os.remove(DIR .. "cosmetics.tsv")
  write("cosmetics.tsv.tmp", "#v\t1\no\tDave\tcolour\ta\t1\t0\tgift\n#end\n")
  E.load()
  eq(E.paused, false) eq(K.owns("dave", "colour:a"), true, "the .tmp")
  os.remove(DIR .. "cosmetics.tsv.tmp")
  -- 60 items a player: the 61st is refused, by the owner and by /buy (no credits taken)
  for i = 1, 60 do eq(K.give("Alice", "title:t" .. i, 0, "gift"), true) end
  eq(K.give("Alice", "title:t61", 0, "gift"), false, "a 61st item") eq(E.k.alice.n, 60)
  E.wallet("Alice", true).bal = 1000
  cmd(1, "/buy title drifter")
  eq(cmd(1, "/buy title drifter"), "You can't have more titles and colours.") eq(bal("Alice"), 1000)
end)

test("title rules: characters, length, staff words and look-alikes, the chat filter and kick words", function()
  for _, t in ipairs({ "Drifter", "Night rider", "Rock & Roll", "Mr. T", "Don't stop!", "AB", "Modern", "Top-1", "Legend",
                       "Champion", "Racer", "Cruiser", "Hostess", "Speed Demon",
                       "Hi!", "A B C", "O.G.", "Mo Drift", "Go Kart", "Pop Art" }) do
    eq(K.okTitle(t), true, t)
  end
  for _, t in ipairs({ "A", "ABCDEFGHIJKLMNOPQ", "12", "Drift  er", "Drifter ", " Drifter", "[Drifter]", "Dri^6fter", "Dri:fter",
                       "Drift\ter", "Dr\195\175fter", "-Drifter", "Admin", "Mod", "MODS", "Staff", "The Owner", "Server", "OP", "Gm",
                       "Dev", "Host", "Super-Admin", "A d m i n", "Adm1n", "M0d", "Admln", "Adrnin", "Moderador", "Moderateur",
                       "Badminton", "BeamMP Fan", "Easy Server", "EasyServer", "5taff", "0wner", "Supp0rt",
                       -- (review) ! as i, single letters in a row, a staff word split by a space
                       "Adm!n", "M o d", "M.O.D.", "S-t-a-f-f", "G M", "G.M. Racer", "G. M. Racer", "Mo d", "St aff", "The O w n e r", "0 P" }) do
    eq(K.okTitle(t), false, t)
  end
  eq(K.okTitle("Badword Fan"), false, "a word from the chat filter")
  eq(K.okTitle("Badword Fan", true), true, "the fixed rules only")
  modtxt("admins=Boss\nfilter=off\nwords=drift\nkickwords=slur1\nspam=off\nantibot=off\nchatlog=on\n")
  eq(K.okTitle("Drifter"), false, "the chat filter, also while it is switched off")
  eq(K.okTitle("Slur1 King"), false, "a kick word") eq(K.okTitle("Slur1less"), true, "kick words are whole words")
  -- in money.txt: the title is not in the list (not shown, sold or worn); a bad id, a double text and the 41st are dropped
  local list = { "looks=on", "title=drifter\tDrifter\t500", "title=Bad Id\tRacer\t5", "title=racer2\tRACER\t5", "title=racer\tRacer\t5",
                 "title=racer\tRally\t5", "title=staff\tAdmin\t5", "title=hat\t^6Hat\t5", "title=long\t" .. string.rep("a", 500) .. "\t5",
                 "title=tab\tA\tB\t5", "title=free\tFree ride\t", "title=neg\tNeg\t-5", "title=nan\tNan\tnan", "title=big\tBig\t1e999", "title=drifter\tDrift King\t5" }
  for i = 1, 40 do list[#list + 1] = "title=t" .. i .. "\tTitle " .. i .. "\t1" end
  list[#list + 1] = "colour=6\t200\ncolour=6\t300\ncolour=0\t5\ncolour=A\t5\ncolour=a\t0\ncolour=b\t1e999\ncolour=c\t-1\ncolour=d\tlots"
  lfresh(MONEY .. PRICES .. table.concat(list, "\n") .. "\n")
  E.readCfg(clock)
  local c = E.c
  eq(c.titles.drifter, nil, "a title with a word from the chat filter, or a second line with its id")
  eq(c.titles.racer2.text, "RACER") eq(c.titles.racer.text, "Rally", "the same text twice: the id is free again")
  eq(c.titles.staff, nil) eq(c.titles.hat, nil)
  eq(c.titles.long, nil) eq(c.titles.tab, nil) eq(c.titles["Bad Id"], nil)
  eq(c.titles.free.price, 0) eq(c.titles.neg.price, 0) eq(c.titles.nan.price, 0) eq(c.titles.big.price, 1000000)
  -- drifter (hidden), racer2, racer, free, neg, nan, big and 33 more: 40 counted
  eq(#c.tlist, 39) eq(c.titles.t33 ~= nil, true) eq(c.titles.t34, nil, "past 40 titles")
  eq(c.colours["6"], 200, "the first line of a colour") eq(c.colours["0"], nil) eq(c.colours.A, nil) eq(c.colours.a, nil)
  eq(c.colours.b, 1000000) eq(c.colours.c, nil) eq(c.colours.d, nil)
  for _, x in pairs(c.titles) do eq(math.type(x.price), "integer") end
  wear("Alice", "drifter", nil)
  eq(line(1, "x"), nil, "a title hidden by the chat filter was shown")
  eq(cmd(1, "/title"), "You don't have any titles yet. Type /shop titles to see what's for sale.")
  eq(cmd(1, "/title drifter"), "You don't own a title called \"drifter\". Type /title to see yours.")
  modtxt(MODTXT)
  money(MONEY .. PRICES .. table.concat(list, "\n") .. "\n")
  line(1, "x") eq(to(-1)[1], "[Drifter] Alice: x", "back once the word left the filter")
end)

test("\" Alice\" (a leading space) gets no title by purchase or from the owner, and Alice doesn't either", function()
  lfresh()
  players[4] = " Alice"
  E.w[" alice"] = { name = " Alice", bal = 1000, play = 0, games = 0, owner = 1000, spent = 0, dplay = 0, dgames = 0, seen = 0 }
  local ok, err = pcall(function()
    cmd(4, "/buy title drifter")
    eq(cmd(4, "/buy title drifter"), "You can't have more titles and colours.")
    eq(E.w[" alice"].bal, 1000, "paid for a title that wasn't given")
    ops("1\t1\ttitle\t Alice\t0\tdrifter\tBoss\n2\t1\tcolour\t Alice\t0\t6\tBoss\n")
  end)
  players[4], E.w[" alice"] = nil, nil
  assert(ok, err)
  eq(next(E.k), nil, "an item for \" Alice\" or Alice") eq(E.seq, 2)
end)

-- (review) checks a mutation of a copy of main.lua showed no test held
test("the player limit of cosmetics.tsv (given, loaded) and a name that ends in ^ before a colour", function()
  lfresh()
  local max = E.MAX.wallets
  E.MAX.wallets = 2
  local ok, err = pcall(function()
    eq(K.give("Alice", "title:drifter", 0, "gift"), true) eq(K.give("Bob", "colour:6", 0, "gift"), true)
    eq(K.give("Carl", "colour:6", 0, "gift"), false, "a third player past the limit")
    eq(K.give("Bob", "colour:c", 0, "gift"), true, "a player already in the list")
    local k = K.parse("#v\t1\no\tAlice\ttitle\tdrifter\t1\t0\tgift\no\tBob\tcolour\t6\t1\t0\tgift\n" ..
                      "o\tCarl\tcolour\t6\t1\t0\tgift\no\tAlice\tcolour\tc\t1\t0\tgift\n#end\n")
    eq(k.carl, nil, "a third player loaded past the limit") eq(k.alice.n, 2) eq(k.bob.n, 1)
  end)
  E.MAX.wallets = max
  assert(ok, err)
  lfresh()
  players[4] = "Dan^"
  local ok2, err2 = pcall(function()
    K.give("Dan^", "colour:6", 0, "gift") E.k["dan^"].wc = "6"
    eq(line(4, "x"), 1) eq(to(-1)[1], "^6Dan^r: x", "Dan^ and ^r make ^^r")
    E.k["dan^"].wc, players[4] = nil, "Dan^^"
    K.give("Dan^^", "title:drifter", 0, "gift") E.k["dan^^"].wt = "drifter"
    eq(line(4, "x"), 1) eq(to(-1)[1], "[Drifter] Dan^^: x", "without a colour the name is left as it is")
  end)
  players[4] = nil
  assert(ok2, err2)
end)

money("on=off\n")
for _, f in ipairs({ "cosmetics.tsv", "cosmetics.tsv.tmp", "cosmetics.bak.tsv" }) do os.remove(DIR .. f) end
fresh()
os.time = realTime
end

-- ------------------------------------------------------------------ car classes (1.20): a lap board per class
do
local L, G = esTestLap, esTestG
local keep = { tracks = read("tracks.tsv"), laptimes = read("laptimes.tsv"), laps = read("laps.txt"), games = read("games.txt") }
local keepPos, keepVeh, keepPlayers = MP.GetPositionRaw, MP.GetPlayerVehicles, players
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
local RING = "ring1\tRing\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n"
write("tracks.tsv", RING)
write("laptimes.tsv", "")
write("laps.txt", "mode=on\nradius=10\n")
for _, f in ipairs({ "classes.txt", "classlaps.tsv", "classlaps.tsv.tmp" }) do os.remove(DIR .. f) end
local cpos, ctim, ccar = {}, {}, {}
MP.GetPositionRaw = function(pid) local p = cpos[pid] if not p then return nil end return { pos = { p[1], p[2], 0 }, tim = ctim[pid] } end
MP.GetPlayerVehicles = function(pid) if ccar[pid] == nil then return {} end return { [0] = ccar[pid] } end
local function car(j) return '{"jbm":"' .. j .. '","vcf":{}}' end
local function reload() L.read = -1000 esLapTick() end
local ROUTE = { { -20, 0 }, { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 },
                { 150, 150 }, { 60, 60 }, { 5, -5 }, { -30, -10 } }
local T0 = 0
local function drive(pid, step, mid)        -- one lap of Ring, step seconds between the points; mid(i) before point i
  T0 = T0 + 1000
  for i, p in ipairs(ROUTE) do
    if mid then mid(i) end
    cpos[pid], ctim[pid] = p, T0 + i * step
    esLapTick()
  end
  cpos[pid] = nil
  esLapTick()                               -- the car is gone: its run is dropped
end
local rev = 1
local BUILTIN = "class=street\ton\tEveryday cars\nclass=sport\ton\tSports cars\nclass=super\ton\tSupercars\n" ..
  "class=classic\ton\tMuscle and classics\nclass=offroad\ton\tTrucks and off-road\nclass=heavy\ton\tVans, buses and lorries\n" ..
  "class=open\ton\tOpen (other cars)\ncar=covet\tstreet\ncar=sunburst2\tsport\ncar=bolide\tsuper\ncar=pickup\toffroad\n"
local function classes(extra, mode)
  rev = rev + 1
  write("classes.txt", "mode=" .. (mode or "on") .. "\nrev=" .. rev .. "\n" .. BUILTIN .. (extra or ""))
  reload()
end
local function newRev() rev = rev + 1 write("classes.txt", "mode=on\nrev=" .. rev .. "\n" .. BUILTIN) end
local function rowsOf(text, pat) local n = 0 for _ in text:gmatch(pat) do n = n + 1 end return n end
local function exists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local function said(id) return table.concat(to(id), " | ") end

test("car classes off: a lap gives exactly the 1.19 messages and no class file is made", function()
  reload()
  eq(L.cls.on, false)
  ccar[3] = car("sunburst2")
  drive(3, 2.5)
  eq(#to(-1), 1, "one line for everyone: " .. said(-1))
  assert(to(-1)[1]:find("^Boss: [%d%.:]+ on Ring %- new track record!$"), to(-1)[1])
  eq(#to(3), 0, "nothing private: " .. said(3))
  chats = {}
  drive(3, 2.6)
  eq(#to(-1), 0) assert(to(3)[1]:find("^Lap [%d%.:]+ on Ring %- your best is [%d%.:]+%.$"), said(3))
  eq(exists("classlaps.tsv"), false, "classlaps.tsv made while off")
  eq(exists("classes.txt"), false)
  assert(not read("events.log"):find('"cls"', 1, true), "a class in the event while off")
  chats = {}
  esOnChat(1, "Alice", "/laps Ring")
  eq(to(1)[1], "Car classes are turned off on this server - /laps shows all cars.")
  assert(to(1)[2]:find("^Ring: 1%) Boss "), said(1))
  eq(#to(1), 2)
  chats = {}
  eq(esOnChat(1, "Alice", "/class"), 1)
  eq(said(1), "Car classes are turned off on this server.")
  chats = {}
  esOnChat(1, "Alice", "/help")
  assert(not said(1):find("/class", 1, true), "/class in the help while off")
  -- the season end while off and without a file: still no file
  G.endSeason("1999-01")
  eq(exists("classlaps.tsv"), false, "the season end made the file")
end)

test("car classes on: the class is worked out at the start line, the overall record wins the message", function()
  write("laptimes.tsv", "") reload()
  classes()
  eq(L.cls.on, true) eq(L.cls.car.covet, "street") eq(L.cls.byId.open.name, "Open (other cars)")
  chats = {}
  ccar[3] = car("sunburst2")
  drive(3, 2.4)
  eq(#to(-1), 1, said(-1))
  assert(to(-1)[1]:find("new track record!$"), said(-1))
  assert(read("classlaps.tsv"):find("^ring1\tsport\tBoss\t%d+\tsunburst2\t%d+\n$"), read("classlaps.tsv"))
  assert(read("events.log"):find('"name":"Boss","ms":%d+,"car":"sunburst2","record":true,"cls":"sport","crec":true}'), "event")
  chats = {}
  esOnChat(3, "Boss", "/help")
  assert(said(3):find("/class", 1, true), "no /class in the help: " .. said(3))
end)

test("a class record that isn't the overall one is told to everyone; class bests only to the driver", function()
  chats = {}
  ccar[1] = car("covet")
  drive(1, 2.6)                              -- slower than Boss overall, first in Everyday cars (and maybe a badge)
  assert(to(-1)[1]:find("^Alice: [%d%.:]+ on Ring %- new Everyday cars record!$"), said(-1))
  assert(read("classlaps.tsv"):find("ring1\tstreet\tAlice\t", 1, true))
  chats = {}
  drive(1, 2.7)                              -- slower again: the old private line
  eq(#to(-1), 0, said(-1))
  assert(to(1)[1]:find("^Lap [%d%.:]+ on Ring %- your best is [%d%.:]+%.$"), said(1))
  chats = {}
  ccar[1] = car("sunburst2")
  drive(1, 2.65)                             -- not her best overall, her best in Sports cars (Boss leads it)
  eq(#to(-1), 0, said(-1))
  eq(to(1)[1]:match(" %- your best in Sports cars, P2%.$"), " - your best in Sports cars, P2.", said(1))
  chats = {}
  ccar[1] = car("someone_s_mod_car")
  drive(1, 2.66)                             -- not her best overall, the first Open time: a record for everyone
  assert(said(-1):find("Alice: [%d%.:]+ on Ring %- new Open %(other cars%) record!"), said(-1))
  assert(read("events.log"):find('"car":"someone_s_mod_car","record":false,"cls":"open","crec":true}', 1, true), "crec event")
  chats = {}
  ccar[2] = car("bolide")
  drive(2, 2.62)                             -- Bob: a personal best overall (P3), and a Supercars record
  assert(said(-1):find("Bob: [%d%.:]+ on Ring %- new Supercars record!"), said(-1))
  chats = {}
  ccar[2] = car("covet")
  drive(2, 2.55)                             -- Bob: overall P2 now, Everyday cars P1 too: that record is the line
  assert(said(-1):find("^Bob: [%d%.:]+ on Ring %- new Everyday cars record!$"), said(-1))
  chats = {}
  ccar[1] = car("bolide")
  drive(1, 2.5)                              -- Alice: overall personal best (P2), Supercars P1 again? no: Bob 2.62 -> record
  assert(said(-1):find("new Supercars record!"), said(-1))
  chats = {}
  ccar[1] = car("pickup")
  drive(1, 2.45)                             -- personal best P2 overall and an empty Trucks board: the class record line
  assert(said(-1):find("new Trucks and off%-road record!"), said(-1))
end)

test("a personal best overall that's no class record: the usual line, and the class place to the driver", function()
  newRev() reload()
  chats = {}
  ccar[2] = car("covet")
  drive(2, 2.47)                             -- Bob: overall best (P3), Everyday cars: his own record beaten -> record
  chats = {}
  write("classlaps.tsv", "ring1\tstreet\tZed\t1000\tcovet\t1\n") newRev()
  ccar[2] = car("covet")
  drive(2, 2.46)                             -- overall personal best, Everyday cars P2 behind Zed's 1 s
  assert(said(-1):find("^Bob: [%d%.:]+ on Ring %- personal best, P%d$"), said(-1))
  eq(said(2), "In Everyday cars you're P2.")
end)

test("a lap in another model at the finish doesn't count anywhere", function()
  chats = {}
  local laps = G.stats.alice.laps
  local before = read("laptimes.tsv")
  local cb = read("classlaps.tsv")
  ccar[1] = car("covet")
  drive(1, 2.0, function(i) if i == 11 then ccar[1] = car("bolide") end end)
  eq(said(1), "That lap didn't count - you changed car during the lap.")
  eq(#to(-1), 0, said(-1))
  eq(read("laptimes.tsv"), before, "All cars board changed")
  eq(read("classlaps.tsv"), cb, "class board changed")
  eq(G.stats.alice.laps, laps, "the lap was counted")
end)

test("changing car in the middle of a lap cancels it; paint, parts and an edit without a car name don't", function()
  local function edited(data)
    chats = {}
    ccar[1] = car("covet")
    drive(1, 1.9, function(i) if i == 5 then esVehEdited(1, 0, data) end end)
  end
  edited('{"jbm":"bolide"}')
  assert(said(1):find("^Lap cancelled %- you changed car%. Cross the start line again%."), said(1))
  eq(#to(-1), 0, said(-1)) assert(not said(1):find("Lap %d"), said(1))
  edited('{"jbm":"bol\\u0069de"}')
  assert(said(1):find("^Lap cancelled"), "escaped name: " .. said(1))
  edited('{"jbm":"covet","trailer":{"jbm":"bolide"}}')
  assert(said(1):find("^Lap cancelled"), "two classes: " .. said(1))
  edited('{"jbm":"covet","vcf":{"paint":1}}')
  assert(said(-1):find("Alice: "), "same model: the lap didn't count: " .. said(1))
  edited('{"vcf":{}}')
  assert(not said(1):find("cancelled"), "an edit without a car name cancelled the lap")
  assert(said(1):find("^Lap ") or said(-1):find("Alice"), "no lap: " .. said(1))
  -- classes off: an edit changes nothing (1.19)
  classes(nil, "off")
  edited('{"jbm":"bolide"}')
  assert(not said(1):find("cancelled"), "cancelled while classes are off")
  classes()
end)

test("a car the server can't read is Open; a start without a car name counts for Open, not void", function()
  chats = {}
  ccar[1] = car("pick\\u0075p")
  esOnChat(1, "Alice", "/class")
  eq(to(1)[1], "Your car is in the Open class - the server can't tell which car it is.")
  assert(to(1)[2]:find("^Classes: street %(Everyday cars%), sport %(Sports cars%),"), said(1))
  eq(select(3, L.classOf(car("pick\\u0075p"))), "escaped")
  eq(L.classOf(car("unknown_mod")), "open") eq(select(2, L.classOf(car("unknown_mod"))), "unknown_mod")
  eq(select(3, L.classOf('{"vcf":{}}')), "none")
  write("classlaps.tsv", "") newRev()
  chats = {}
  ccar[3] = '{"vcf":{}}'
  drive(3, 2.8, function(i) if i == 11 then ccar[3] = car("covet") end end)
  assert(not said(3):find("didn't count"), said(3))
  assert(read("classlaps.tsv"):find("^ring1\topen\tBoss\t%d+\t\t%d+\n$"), read("classlaps.tsv"))
  chats = {}
  ccar[1] = car("covet")
  esOnChat(1, "Alice", "/class")
  eq(to(1)[1], "Your car (covet) is in the Everyday cars class.")
end)

test("guests: the All cars board, not the class boards, told once per connection", function()
  players[4] = "Gus"
  MP.IsPlayerGuest = function(pid) return pid == 4 end
  local ok, err = pcall(function()
    chats = {}
    ccar[4] = car("covet")
    drive(4, 2.9)
    drive(4, 2.95)
    assert(read("laptimes.tsv"):find("\tGus\t", 1, true), "no All cars time")
    assert(not read("classlaps.tsv"):find("Gus", 1, true), "a guest on a class board")
    eq(rowsOf(said(4), "Guests' times only go on the All cars board%."), 1, said(4))
    esMsgLeft(4)
    chats = {}
    drive(4, 2.99)
    eq(rowsOf(said(4), "Guests' times only go on the All cars board%."), 1, "again after leave and join: " .. said(4))
  end)
  MP.IsPlayerGuest, players[4], ccar[4] = nil, nil, nil
  assert(ok, err)
  -- the guest check missing (only before the games' part of the plugin has loaded): everyone counts as a guest
  local hook = L.isGuest
  L.isGuest = nil
  eq(select(2, L.clsLap(1, "Alice", { id = "ring1", name = "Ring" }, 5000, "street", "covet")), "guest")
  L.isGuest = hook
end)

test("/laps and /class: a track, a track and a class, a class, a typo, pattern characters", function()
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\nring1\tsport\tAlice\t21000\tsunburst2\t1\n" ..
    "ring1\tstreet\tAlice\t22000\tcovet\t1\n")
  newRev() reload()
  chats = {}
  esOnChat(2, "Bob", "/laps")
  assert(to(2)[1]:find("^Ring: 1%) "), said(2))
  eq(to(2)[2], "Classes: street, sport, super, classic, offroad, heavy, open. Type /laps <track> <class>, or /class to see your car's class.")
  chats = {}
  esOnChat(2, "Bob", "/laps ring")
  assert(to(2)[1]:find("^Ring: 1%) "), said(2))
  eq(to(2)[2], "Ring class leaders: Everyday cars Alice 22.000   Sports cars Boss 20.000")
  chats = {}
  esOnChat(2, "Bob", "/laps Ring sport")
  eq(said(2), "Ring - Sports cars board: 1) Boss 20.000   2) Alice 21.000")
  chats = {}
  esOnChat(2, "Bob", "/laps ri  SPORT")
  eq(said(2), "Ring - Sports cars board: 1) Boss 20.000   2) Alice 21.000", "start of a name, upper case")
  chats = {}
  esOnChat(2, "Bob", "/laps sport")
  eq(said(2), "Ring - Sports cars board: 1) Boss 20.000   2) Alice 21.000")
  chats = {}
  esOnChat(2, "Bob", "/laps heavy")
  eq(said(2), "Ring - Vans, buses and lorries board: no times yet")
  chats = {}
  esOnChat(2, "Bob", "/laps Ring heavy")
  eq(said(2), "No Vans, buses and lorries times on Ring yet.")
  chats = {}
  esOnChat(2, "Bob", "/laps Nope")
  eq(said(2), "No track called Nope on this map. Tracks: Ring.")
  for _, evil in ipairs({ "%[(", ".*", "%", "ring %", "(", "[%a]+ sport" }) do
    chats = {}
    eq(esOnChat(2, "Bob", "/laps " .. evil), 1, evil)
    eq(said(2), "No track called " .. evil .. " on this map. Tracks: Ring.", evil)
  end
  -- a track called Sport: its exact name wins over the class
  write("tracks.tsv", RING .. "sp1\tSport\t\tsprint\t0.00,500.00,0.00;300.00,500.00,0.00\n") reload()
  chats = {}
  esOnChat(2, "Bob", "/laps sport")
  eq(to(2)[1], "Sport: no times yet") eq(to(2)[2], "No class times on Sport yet.")
  chats = {}
  esOnChat(2, "Bob", "/laps r")
  assert(to(2)[1]:find("^Ring: "), "the only track starting with r: " .. said(2))
  write("tracks.tsv", RING) reload()
  -- an own class and a car moved into it
  classes("class=spec\ton\tSpec Covet\nover=covet\tspec\n")
  eq(L.cls.car.covet, "spec") eq(L.clsName("spec"), "Spec Covet")
  chats = {}
  ccar[1] = car("covet")
  esOnChat(1, "Alice", "/class")
  eq(to(1)[1], "Your car (covet) is in the Spec Covet class.")
  assert(to(1)[2]:find(", spec %(Spec Covet%)$"), said(1))
end)

test("classes.txt: bad lines, reserved and too many own classes, a class switched off, Open always on", function()
  local own = ""
  for i = 1, 7 do own = own .. "class=own" .. i .. "\ton\tOwn " .. i .. "\n" end
  rev = rev + 1
  write("classes.txt", "mode=on\r\nrev=" .. rev .. "\r\nclass=street\toff\tEveryday cars\r\nclass=open\toff\tx\n" ..
    "class=all\ton\tAll\nclass=x\ton\tTooShort\nclass=waytoolongid1\ton\tLong\nclass=Bad\ton\tBad\n" .. own ..
    "car=covet\tstreet\ncar=bolide\tsuper\nover=Pickup\town1\nover=etk800\tnope\n")
  reload()
  eq(L.cls.on, true)
  eq(L.cls.byId.street, nil, "a class switched off") eq(L.cls.byId.open ~= nil, true, "Open is always on")
  eq(L.cls.byId.all, nil) eq(L.cls.byId.x, nil) eq(L.cls.byId.waytoolongid1, nil)
  eq(L.cls.byId.own5 ~= nil, true) eq(L.cls.byId.own6, nil, "6 own classes")
  eq(L.classOf(car("covet")), "open", "a car of a class that is off") eq(L.classOf(car("bolide")), "super")
  eq(L.classOf(car("pickup")), "own1", "moves are lower-cased and win") eq(L.classOf(car("etk800")), "open")
  -- the file without mode=on, or lap times off: classes are off
  classes(nil, "off") eq(L.cls.on, false)
  write("laps.txt", "mode=off\n") classes() eq(L.cls.on, false, "classes on with lap times off")
  write("laps.txt", "mode=on\nradius=10\n") classes() eq(L.cls.on, true)
  -- a 70 KB file: read up to the cap, no error
  rev = rev + 1
  write("classes.txt", "mode=on\nrev=" .. rev .. "\n" .. BUILTIN .. string.rep("over=x\tstreet\n", 7000))
  reload()
  eq(L.cls.on, true)
end)

test("the limits: 100 times a board; unknown classes and gone tracks are kept while the file is small", function()
  classes()
  local rows = {}
  for i = 1, 150 do rows[#rows + 1] = string.format("ring1\tstreet\tP%d\t%d\tcovet\t1\n", i, 3000 + i * 200) end
  rows[#rows + 1] = "ring1\tzzz\tZed\t5000\tx\t1\n"
  rows[#rows + 1] = "gone1\tsport\tOld\t5000\tx\t1\n"
  rows[#rows + 1] = "# a comment\nbad line\nring1\tstreet\tShort\t12\n"
  write("classlaps.tsv", table.concat(rows))
  newRev()
  chats = {}
  ccar[1] = car("covet")
  drive(1, 2.1)
  local f = read("classlaps.tsv")
  eq(rowsOf(f, "ring1\tstreet\t"), 100, "rows of the board")
  assert(f:find("ring1\tzzz\tZed\t5000", 1, true), "an unknown class's row was lost")
  assert(f:find("gone1\tsport\tOld\t5000", 1, true), "a gone track's row was lost")
  assert(f:find("\tAlice\t", 1, true), "Alice's time isn't on the board")
  assert(not f:find("P150", 1, true), "the slowest weren't dropped")
  assert(not f:find("#", 1, true) and not f:find("bad line", 1, true), "bad lines written back")
  chats = {}
  esOnChat(1, "Alice", "/laps Ring street")
  assert(to(1)[1]:find("^Ring %- Everyday cars board: 1%) P1 3%.200 "), said(1))
  assert(to(1)[2]:find("^You: P%d+ [%d%.:]+%.$"), said(1))
end)

test("a dashboard clear while the server runs: the next lap doesn't bring the old times back", function()
  write("classlaps.tsv", "")
  newRev()                                   -- the 10-second look hasn't happened yet: the write looks first
  ccar[3] = car("sunburst2")
  drive(3, 2.9)
  local f = read("classlaps.tsv")
  eq(f:match("^ring1\tsport\tBoss\t%d+\tsunburst2\t%d+\n$") ~= nil, true, f)
end)

test("a 5 MB classlaps.tsv: only the first 4 MB are read, cut at a line; the file goes down to 20 000 rows", function()
  local rows, n = {}, 0
  while n < 5 * 1024 * 1024 do
    local tid = string.format("t%05d", #rows // 100)
    local r = string.format("%s\tstreet\tDriver%d\t%d\tcovet\t1700000000\n", tid, #rows % 100, 10000 + #rows % 100)
    rows[#rows + 1] = r
    n = n + #r
  end
  for i = 1, 50 do rows[#rows + 1] = string.format("ring1\tsport\tLate%d\t4000\tsunburst2\t1\n", i) end
  write("classlaps.tsv", table.concat(rows))
  newRev()
  local t0 = os.clock()
  ccar[1] = car("sunburst2")
  drive(1, 2.2)
  assert(os.clock() - t0 < 20, "took " .. (os.clock() - t0) .. " s")
  local f = read("classlaps.tsv")
  local total, bad = 0, 0
  for line in f:gmatch("[^\n]+") do
    total = total + 1
    if not line:match("^[%w%-]+\t%l[%l%d]*\t[^\t]+\t%d+\t[^\t]*\t%d+$") then bad = bad + 1 end
  end
  assert(total <= 20000 and total > 19000, "rows: " .. total)
  eq(bad, 0, "a cut line was written")
  assert(not f:find("Late", 1, true), "rows past 4 MB were read")
  assert(f:find("ring1\tsport\tAlice\t", 1, true), "the lap wasn't kept")
  -- the t... tracks don't exist: whole gone tracks go first (the oldest ids), the boards left keep all 100 times
  local per = {}
  for tid in f:gmatch("(t%d+)\tstreet\t") do per[tid] = (per[tid] or 0) + 1 end
  local full = 0
  for _, n in pairs(per) do if n == 100 then full = full + 1 end end
  assert(full >= 150, "gone tracks weren't dropped first: " .. full .. " full boards")
  eq(per.t00000, nil, "the first gone track is still there")
end)

test("the season end: class boards emptied, class winners only from boards with 2 drivers, 40 at most", function()
  write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=on\nseasons=off\n")
  G.cfgRead = -1000
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\nring1\tsport\tAlice\t21000\tsunburst2\t1\n" ..
    "ring1\tstreet\tAlice\t22000\tcovet\t1\n")
  newRev() reload()
  os.remove(DIR .. "seasons.tsv")
  chats = {}
  G.endSeason("2000-02")
  local s = read("seasons.tsv")
  assert(s:find("2000-02\tlapclass\tsport:Ring\tBoss\t20000\n", 1, true), s)
  assert(not s:find("street:", 1, true), "a board with one driver has a winner: " .. s)
  eq(read("classlaps.tsv"), "", "class boards not emptied")
  assert(said(-1):find("Class winners: 1 - see the dashboard.", 1, true), said(-1))
  local overall = rowsOf(s, "2000%-02	") - rowsOf(s, "	lapclass	")
  assert(read("events.log"):find('"ev":"season","season":"2000-02","winners":' .. overall .. '}', 1, true), "the event counts a class winner")
  -- 45 tracks with two drivers on a board each: 40 winners
  local tracks, cb = { RING }, {}
  for i = 1, 45 do
    tracks[#tracks + 1] = string.format("x%d\tTrack:%d\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00\n", i, i)
    cb[#cb + 1] = string.format("x%d\tsport\tA\t%d\tz\t1\nx%d\tsport\tB\t%d\tz\t1\n", i, 1000 + i, i, 2000 + i)
  end
  cb[#cb + 1] = "x1\tsport\tC\t3000\tz\t1\n"       -- the board with the most drivers comes first
  write("tracks.tsv", table.concat(tracks))
  write("classlaps.tsv", table.concat(cb))
  newRev() reload()
  os.remove(DIR .. "seasons.tsv")
  G.endSeason("2000-03")
  s = read("seasons.tsv")
  eq(rowsOf(s, "\tlapclass\t"), 40, "class winners")
  assert(s:find("2000-03\tlapclass\tsport:Track:1\tA\t1001\n", 1, true), "track names with a colon")
  write("tracks.tsv", RING)
  -- classes off with a file left from before: emptied at the season end
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\n")
  classes(nil, "off")
  G.endSeason("2000-04")
  eq(read("classlaps.tsv"), "", "old class times would come back")
  assert(not read("seasons.tsv"):find("2000-04\tlapclass", 1, true), "class winners while classes are off")
end)

test("the season end looks at classes.txt first: a dashboard clear just before it names no class winner", function()
  classes()
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\nring1\tsport\tAlice\t21000\tsunburst2\t1\n")
  newRev() reload()
  eq(#L.cranked("ring1", "sport"), 2)
  write("classlaps.tsv", "") newRev()        -- cleared on the dashboard; the 10-second look hasn't come yet
  os.remove(DIR .. "seasons.tsv")
  G.endSeason("2000-05")
  assert(not read("seasons.tsv"):find("lapclass", 1, true), "a cleared board named a winner: " .. read("seasons.tsv"))
end)

test("a class switched off during a lap: the lap goes on Open, not on the class that's off", function()
  classes()
  write("laptimes.tsv", "ring1\tBoss\t1000\tsunburst2\t1\n")
  write("classlaps.tsv", "") newRev() reload()
  ccar[1] = car("covet")
  chats = {}
  drive(1, 2.3, function(i)
    if i == 6 then
      rev = rev + 1
      write("classes.txt", "mode=on\nrev=" .. rev .. "\n" .. BUILTIN:gsub("class=street\ton", "class=street\toff"))
    end
  end)
  local f = read("classlaps.tsv")
  assert(f:find("^ring1\topen\tAlice\t%d+\tcovet\t%d+\n$"), f)
  assert(said(-1):find("^Alice: [%d%.:]+ on Ring %- new Open %(other cars%) record!$"), said(-1))
  assert(not said(1):find("Everyday cars", 1, true), said(1))
  assert(read("events.log"):find('"name":"Alice","ms":%d+,"car":"covet","record":false,"cls":"open","crec":true}'), "event")
  classes()
end)

test("a car the server can't read at the finish voids the lap; switching classes off mid-lap keeps edits harmless", function()
  classes()
  write("classlaps.tsv", "") newRev() reload()
  local before = read("laptimes.tsv")
  for _, bad in ipairs({ car("bol\\u0069de"), '{"jbm":"covet","trailer":{"jbm":"bolide"}}' }) do
    chats = {}
    ccar[1] = car("covet")
    drive(1, 1.5, function(i) if i == 11 then ccar[1] = bad end end)
    eq(said(1), "That lap didn't count - you changed car during the lap.", bad)
    eq(#to(-1), 0, said(-1))
  end
  eq(read("laptimes.tsv"), before, "All cars board changed")
  eq(read("classlaps.tsv"), "", "class board changed")
  -- the lap started with classes on; they go off; then an edit to another car: 1.19 behaviour, nothing cancelled
  chats = {}
  ccar[1] = car("covet")
  drive(1, 2.9, function(i)
    if i == 4 then classes(nil, "off") end
    if i == 6 then esVehEdited(1, 0, '{"jbm":"bolide"}') end
  end)
  assert(not said(1):find("cancelled", 1, true), said(1))
  classes()
end)

test("a lap too slow for a full class board: no \"P0\", the usual private line", function()
  classes()
  local rows = {}
  for i = 1, 100 do rows[#rows + 1] = string.format("ring1\tstreet\tQ%d\t%d\tcovet\t1\n", i, 1000 + i) end
  write("classlaps.tsv", table.concat(rows))
  write("laptimes.tsv", "ring1\tAlice\t1000\tcovet\t1\n") newRev() reload()
  chats = {}
  ccar[1] = car("covet")
  drive(1, 2.2)
  assert(said(1):find("^Lap [%d%.:]+ on Ring %- your best is 1%.000%.$"), said(1))
  eq(#to(-1), 0, said(-1))
  assert(not read("classlaps.tsv"):find("Alice", 1, true), "kept past 100")
end)

test("classlaps.tsv is never written when it couldn't be read", function()
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\n") newRev() reload()
  L.cls.loaded = false
  L.cls.cbest = {}
  L.writeCBest()
  eq(read("classlaps.tsv"), "ring1\tsport\tBoss\t20000\tsunburst2\t1\n")
  eq(select(1, L.clsLap(1, "Alice", { id = "ring1", name = "Ring" }, 5000, "street", "covet")) ~= nil, true,
    "a new rev reads the file again")
  newRev() reload()
end)

-- (final pass) a 30-digit time is a float in Lua: /laps and every later write of the class boards failed on it
test("a classlaps.tsv row with a number too long to be a whole number is skipped: /laps and the next write still work", function()
  classes()
  write("classlaps.tsv", "ring1\tstreet\tMallory\t999999999999999999999999999999\tcovet\t1\n" ..
    "ring1\tstreet\tZed\t1000\tcovet\t99999999999999999999999\n" ..
    "ring1\tstreet\tOld\t123456789012345\tcovet\t123456789012345\n" ..
    "ring1\tstreet\tBob\t5000\tcovet\t1\n")
  newRev() reload()
  chats = {}
  eq(esOnChat(1, "Alice", "/laps ring street"), 1)
  assert(said(1):find("1) Bob 5.000", 1, true), said(1))
  assert(not said(1):find("Mallory", 1, true) and not said(1):find("Zed", 1, true), said(1))
  L.writeCBest()
  eq(read("classlaps.tsv"), "ring1\tstreet\tBob\t5000\tcovet\t1\nring1\tstreet\tOld\t123456789012345\tcovet\t123456789012345\n")
  chats = {}
  ccar[1] = car("covet")
  drive(1, 2.5)                             -- a class lap goes through the whole lap tick again
  assert(read("classlaps.tsv"):find("ring1\tstreet\tAlice\t", 1, true), read("classlaps.tsv"))
  write("classlaps.tsv", "") write("laptimes.tsv", "") newRev() reload()
end)

-- (final pass) the old file was removed before the new one was put in place: a dashboard Clear in that moment
-- read "no times at all" and wrote that back for every track
test("classlaps.tsv is replaced in one step: the old file is only removed first where a rename can't replace it", function()
  classes()
  write("classlaps.tsv", "ring1\tsport\tBoss\t20000\tsunburst2\t1\n") newRev() reload()
  local rm, mv, calls = os.remove, os.rename, {}
  -- a system whose rename replaces the file (Linux, Mac)
  os.remove = function(path) calls[#calls + 1] = "remove " .. path:match("[^/]+$") return rm(path) end
  os.rename = function(a, b) calls[#calls + 1] = "rename" rm(b) return mv(a, b) end
  local ok, err = pcall(function()
    L.cls.cbest.ring1.sport.zed = { name = "Zed", ms = 30000, car = "sunburst2", t = 2 }
    L.writeCBest()
    eq(table.concat(calls, ","), "rename", "the file was gone for a moment")
    eq(read("classlaps.tsv"), "ring1\tsport\tBoss\t20000\tsunburst2\t1\nring1\tsport\tZed\t30000\tsunburst2\t2\n")
    -- Windows: rename refuses while the old file is there
    calls = {}
    os.rename = function(a, b)
      calls[#calls + 1] = "rename"
      local f = io.open(b, "r")
      if f then f:close() return nil, "File exists" end
      return mv(a, b)
    end
    L.cls.cbest.ring1.sport.zed = nil
    L.writeCBest()
    eq(table.concat(calls, ","), "rename,remove classlaps.tsv,rename")
    eq(read("classlaps.tsv"), "ring1\tsport\tBoss\t20000\tsunburst2\t1\n")
    eq(exists("classlaps.tsv.tmp"), false)
  end)
  os.remove, os.rename = rm, mv
  assert(ok, err)
  write("classlaps.tsv", "") newRev() reload()
end)

-- (tools/game_i18n.py must extract the track record line whole - test_game_i18n checks that - else the class
-- line "{}: {} on {} - new {} record!" is the longest match for it and the class is "track")
test("the chat translation: the track record, the class record and the personal best are each their own line", function()
  local rt = os.time
  os.time = function(t) if t then return rt(t) end return clock end
  local ok, err = pcall(function()
    classes()
    write("classlaps.tsv", "") write("laptimes.tsv", "") newRev() reload()
    write("chatlang.tsv", "{}: {} on {}\t{}: {} auf {}\n" ..
      "{}: {} on {} - new track record!\t{}: {} auf {} - neuer Streckenrekord!\n" ..
      "{}: {} on {} - new {} record!\t{}: {} auf {} - neuer Rekord der Klasse {}!\n" ..
      "{}: {} on {} - personal best, P{}\t{}: {} auf {} - persönliche Bestzeit, P{}\n" ..
      "Everyday cars\tAlltagsautos\n")
    clock = clock + 40
    chats = {}
    ccar[3] = car("sunburst2")
    drive(3, 2.4)                            -- the overall record
    eq(#to(-1), 1, said(-1))
    assert(to(-1)[1]:find("^Boss: [%d%.:]+ auf Ring %- neuer Streckenrekord!$"), said(-1))
    chats = {}
    ccar[1] = car("covet")
    drive(1, 2.6)                            -- slower overall, the first Everyday cars time: the class line
    assert(to(-1)[1]:find("^Alice: [%d%.:]+ auf Ring %- neuer Rekord der Klasse Alltagsautos!$"), said(-1))
    write("classlaps.tsv", "ring1\tstreet\tZed\t1000\tcovet\t1\n") newRev()
    chats = {}
    drive(1, 2.5)                            -- an overall personal best, no class record
    assert(to(-1)[1]:find("^Alice: [%d%.:]+ auf Ring %- persönliche Bestzeit, P2$"), said(-1))
    os.remove(DIR .. "chatlang.tsv")
    clock = clock + 40
    chats = {}
    esOnChat(1, "Alice", "/class")           -- the translations are read again: none now
    eq(to(1)[1], "Your car (covet) is in the Everyday cars class.")
  end)
  os.remove(DIR .. "chatlang.tsv")
  os.time = rt
  assert(ok, err)
end)

MP.GetPositionRaw, MP.GetPlayerVehicles, players = keepPos, keepVeh, keepPlayers
write("tracks.tsv", keep.tracks) write("laptimes.tsv", keep.laptimes) write("laps.txt", keep.laps) write("games.txt", keep.games)
for _, f in ipairs({ "classes.txt", "classlaps.tsv" }) do os.remove(DIR .. f) end
L.read = -1000
end

-- ------------------------------------------------------------------ 1.22.1: size caps on the older readers
test("1.22.1: games.txt, laps, tracks, lap times, stats, badges, seasons and discord.txt are read with a cap", function()
  local L, G = esTestLap, esTestG
  eq(L.capped(DIR .. "no-such-file.txt", 100), nil)
  write("cap.txt", "a=1\nb=2\n")
  eq(L.capped(DIR .. "cap.txt", 100), "a=1\nb=2\n", "a small file is read whole")
  write("cap.txt", "a=1\n" .. string.rep("x", 300 * 1024))
  eq(L.capped(DIR .. "cap.txt", 64 * 1024), "a=1", "cut after the last whole line")
  write("cap.txt", string.rep("\0", 6 * 1024 * 1024))
  local t0 = os.clock()
  eq(L.capped(DIR .. "cap.txt", L.CAP.rows), "", "a huge file with no line break is nothing")
  eq(next(G.readStats(DIR .. "cap.txt")), nil, "rows from zero bytes")
  assert(os.clock() - t0 < 0.5, "6 MB took " .. (os.clock() - t0) .. " s")
  os.remove(DIR .. "cap.txt")
  -- games.txt: the settings before a hand-made huge tail still count, and reading it is quick
  local keepGames, keepCfg = read("games.txt"), G.F.cfg
  write("games.txt", "race=off\ncnr=off\n" .. string.rep("z", 3 * 1024 * 1024))
  t0 = os.clock()
  G.cfgNow()
  assert(os.clock() - t0 < 0.5, "games.txt took " .. (os.clock() - t0) .. " s")
  eq(G.cfg.race, false, "race=off before the tail") eq(G.cfg.cnr, false)
  write("games.txt", keepGames) G.cfgNow()
  -- season.txt: one short line, never a whole huge one
  local keepSeason = read("season.txt")
  write("season.txt", "2026-11" .. string.rep("9", 2 * 1024 * 1024))
  eq(G.readSeason(), "2026-11")
  if keepSeason ~= "" then write("season.txt", keepSeason) else os.remove(DIR .. "season.txt") end
  -- badges.tsv: rows past the cap are not read
  local keepBadges = read("badges.tsv")
  write("badges.tsv", "Zed\tfirst_lap\t5\n" .. string.rep("\0", L.CAP.rows + 10))
  G.readBadges()
  eq(G.badges.zed and G.badges.zed.first_lap, 5, "the row before the cap")
  write("badges.tsv", keepBadges) G.readBadges()
  eq(L.CAP.cfg, 64 * 1024) eq(L.CAP.rows, 4 * 1024 * 1024) eq(L.CAP.list, 1024 * 1024)
end)

-- ------------------------------------------------------------------ 1.23.0: reserved places
do
local G = esTestG
local rt, keepPlayers, keepDropped = os.time, players, #dropped
local keepSettings, keepGet = MP.Settings, MP.Get
local keepFiles = {}
for _, f in ipairs({ "moderation.txt", "allowlist.txt", "bans.txt", "maintenance.txt", "discord.txt", "reserved.txt" }) do
  keepFiles[f] = exists(f) and read(f) or false
  os.remove(DIR .. f)
end
-- far past every clock the tests above used (they reach months ahead), so every reader's "read again after N seconds" is due
local rclock = rt() + 100000000
os.time = function(t) if t then return rt(t) end return rclock end
local function later(s) rclock = rclock + s end
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
write("moderation.txt", "admins=Boss\nfilter=off\nantibot=off\n")
local getLive = 3
MP.Settings = { MaxPlayers = 3 }          -- the setting's id, as BeamMP has one; MP.Get answers getLive for it
MP.Get = function(k) if k == 3 then return getLive end end   -- 3 = MP.Settings.MaxPlayers here
local function log() return read("events.log") end
local function count(text, pat) local n = 0 for _ in text:gmatch(pat) do n = n + 1 end return n end
local function since(mark) return log():sub(mark + 1) end
local function reserved(text) write("reserved.txt", text) later(31) end   -- read again, old grants gone

test("reserved places: no reserved.txt changes nothing at all", function()
  later(31)
  local mark = #log()
  eq(esOnAuth("Newbie", "", false, {}), nil, "a new player while 3 of 3 are online")
  eq(esOnAuth("Dani", "", false, {}), nil)
  eq(esOnAuth("Boss", "", false, {}), nil, "an admin")
  eq(esOnAuth("Guesty", "", true, {}), nil, "a guest")
  for _, n in ipairs({ "Newbie", "Boss", "Zed" }) do
    eq(G.reserveAuth(n, "", false, {}), G.authBeforeReserved(n, "", false, {}), n)
  end
  esOnJoined(1)
  for _, c in ipairs(to(1)) do assert(not c:find("reserved place"), c) end
  eq(since(mark), "", "events written")
  eq(exists("reserved.txt"), false, "the plugin made the file")
  eq(G.res.on, false)
end)

test("reserved places: a listed friend gets past a full server, everyone else gets a clear text", function()
  reserved("# Managed by the BeamMP EasyServer dashboard (Config -> Reserved places).\non=on\nplaces=1\nadmins=on\nname=Dani\n")
  local mark = #log()
  local why = esOnAuth("Zed", "", false, {})
  eq(why, "The server is full (3 players). Try again in a few minutes.")
  local ev = since(mark)
  eq(count(ev, '"ev":"refused"'), 1) eq(count(ev, '"name":"Zed","why":"full"'), 1, ev)
  eq(esOnAuth("dani", "", false, {}), 2, "the friend, any case")
  ev = since(mark)
  eq(count(ev, '"ev":"reserved","name":"dani","n":3,"max":3'), 1, ev)
  mark = #log()
  eq(esOnAuth("Zed", "", false, {}), why, "the text again")
  eq(since(mark), "", "a second refused line within 60 s")
end)

test("reserved places: admins only when ticked, guests never", function()
  reserved("on=on\nplaces=2\nadmins=on\nname=Dani\n")
  eq(esOnAuth("Boss", "", false, {}), 2, "the admin")
  later(31)
  eq(type(esOnAuth("Boss", "", true, {})), "string", "a guest named like the admin")
  eq(type(esOnAuth("Dani", "", true, {})), "string", "a guest named like the friend")
  reserved("on=on\nplaces=2\nadmins=off\nname=Dani\n")
  local why = esOnAuth("Boss", "", false, {})
  assert(type(why) == "string" and why:find("full"), tostring(why))
end)

test("reserved places: two friends back to back can't both get the last place", function()
  reserved("on=on\nplaces=1\nadmins=off\nname=Dani\nname=Erik\n")
  local mark = #log()
  eq(esOnAuth("Dani", "", false, {}), 2)
  eq(esOnAuth("Erik", "", false, {}), "The server is full and the reserved places are taken too. Try again in a few minutes.")
  eq(count(since(mark), '"name":"Erik","why":"reserved_full"'), 1)
  later(31)                                        -- Dani never arrived: the place is free again
  eq(esOnAuth("Erik", "", false, {}), 2)
  -- once a granted player is counted by the server, the grant isn't counted twice
  later(31)
  players[4] = "Dani"
  getLive = 4
  eq(esOnAuth("Erik", "", false, {}), 2, "4 of 4 online, one place over")
  players[5] = "Erik"
  eq(type(esOnAuth("Fay", "", false, {})), "string")
  players[4], players[5], getLive = nil, nil, 3
end)

test("reserved places: never 2 while the server isn't full", function()
  reserved("on=on\nplaces=2\nadmins=on\nname=Dani\n")
  getLive = 5
  local mark = #log()
  for _, n in ipairs({ "Dani", "Boss", "Zed" }) do eq(esOnAuth(n, "", false, {}), nil, n) end
  eq(esOnAuth("Dani", "", true, {}), nil, "guest")
  eq(since(mark), "")
  getLive = 3
end)

test("reserved places: maintenance, bans, the name filter, anti-bot, the allow-list and Discord members only still win", function()
  reserved("on=on\nplaces=2\nadmins=on\nname=Dani\nname=Erik\nname=badwordguy\n")
  write("bans.txt", "Dani\t0\tcheating\tBoss\t0\n")
  assert(tostring(esOnAuth("Dani", "", false, {})):find("banned"), "ban")
  os.remove(DIR .. "bans.txt")
  write("maintenance.txt", "on\nmessage=Back soon\n")
  later(6)
  eq(esOnAuth("Dani", "", false, {}), "Back soon", "maintenance")
  os.remove(DIR .. "maintenance.txt")
  later(6)
  write("moderation.txt", "admins=Boss\nfilter=on\nwords=badword\nantibot=off\n")
  later(11)
  assert(tostring(esOnAuth("badwordguy", "", false, {})):find("isn't allowed"), "name filter")
  write("moderation.txt", "admins=Boss\nfilter=off\nantibot=on\nguests=block\nverify=off\nper_ip=0\njoin_flood=1\n")
  later(61)
  local gw = tostring(esOnAuth("Dani", "", true, {})) assert(gw:find("Guests can.t join"), "anti-bot guests: " .. gw)
  eq(esOnAuth("Dani", "", false, {}), 2, "the first new player this minute")
  assert(tostring(esOnAuth("Erik", "", false, {})):find("Lots of new players"), "anti-bot join flood")
  write("moderation.txt", "admins=Boss\nfilter=off\nantibot=off\n")
  later(121)
  write("allowlist.txt", "mode=on\nAlice\n")
  assert(tostring(esOnAuth("Dani", "", false, {})):find("invite%-only"), "allow-list")
  os.remove(DIR .. "allowlist.txt")
  write("discord.txt", "on=on\ninvite=discord.gg/x\n")
  later(11)
  assert(tostring(esOnAuth("Dani", "", false, {})):find("members of its Discord"), "Discord members only")
  os.remove(DIR .. "discord.txt")
  later(11)
  eq(esOnAuth("Dani", "", false, {}), 2, "all doors open again")
end)

test("reserved places: only the live player limit counts; without it they do nothing", function()
  reserved("on=on\nplaces=2\nadmins=on\nmax=3\nname=Dani\n")
  getLive = 10
  local mark = #log()
  eq(esOnAuth("Dani", "", false, {}), nil, "a hand-written max= is ignored")
  eq(esOnAuth("Zed", "", false, {}), nil)
  eq(since(mark), "")
  G.res.noLive = false
  for _, get in ipairs({ function() error("no such setting") end, function() return nil end,
                         function() return "3" end, function() return 0 end, function() return 3.5 end,
                         function() return 1 / 0 end, function() return 0 / 0 end }) do
    MP.Get = get
    for _, n in ipairs({ "Dani", "Zed", "Boss" }) do eq(esOnAuth(n, "", false, {}), nil, n) end
  end
  local keepS = MP.Settings
  MP.Settings = nil
  MP.Get = function() return 3 end
  eq(esOnAuth("Zed", "", false, {}), nil, "no MP.Settings")
  MP.Settings = keepS
  local ev = since(mark)
  eq(count(ev, '"ev":"reservedoff","why":"nolimit"'), 1, ev)
  eq(count(ev, '"ev":"refused"'), 0) eq(count(ev, '"ev":"reserved"'), 0)
  MP.Get = function() return 3.0 end
  later(31)
  eq(esOnAuth("Zed", "", false, {}), "The server is full (3 players). Try again in a few minutes.")
  eq(esOnAuth("Dani", "", false, {}), 2)
  assert(log():sub(mark + 1):find('"n":3,"max":3}', 1, true))
  MP.Get = function(k) if k == 3 then return getLive end end   -- 3 = MP.Settings.MaxPlayers here
  getLive = 3
end)

test("reserved places: a guest flood while full writes at most 30 lines a minute", function()
  reserved("on=on\nplaces=1\nadmins=on\nname=Dani\n")
  later(61)
  local mark, texts = #log(), 0
  for i = 1, 40 do
    if tostring(esOnAuth("Guest" .. i, "", true, {})):find("full") then texts = texts + 1 end
  end
  eq(texts, 40)
  eq(count(since(mark), '"ev":"refused"'), 30)
  later(61)
  assert(tostring(esOnAuth("Guest41", "", true, {})):find("full"))
  eq(count(since(mark), '"ev":"refused"'), 31, "a new minute")
end)

test("reserved places: a huge hand-made reserved.txt", function()
  local t = { "on=on", "places=1", "admins=off", "garbage", "=x", "name=", "name=   ", "name=" .. string.rep("L", 65) }
  for i = 1, 5000 do t[#t + 1] = "name=P" .. i if i % 7 == 0 then t[#t + 1] = "### junk ### " .. i end end
  local text = table.concat(t, "\n") .. "\n"
  text = text .. string.rep("z", 100 * 1024 - #text)
  assert(#text >= 100 * 1024)
  reserved(text)
  local t0 = os.clock()
  eq(esOnAuth("P1", "", false, {}), 2)
  assert(os.clock() - t0 < 0.5, "slow")
  local n = 0
  for _ in pairs(G.res.names) do n = n + 1 end
  eq(n, 1000)
  later(31)
  eq(esOnAuth("P1000", "", false, {}), 2)
  later(31)
  eq(type(esOnAuth("P1001", "", false, {})), "string", "name 1001")
  eq(type(esOnAuth(string.rep("L", 65), "", false, {})), "string", "a name over 64 bytes")
end)

test("reserved places: the player who got one hears it once on joining, nobody else does", function()
  reserved("on=on\nplaces=1\nadmins=off\nname=Dani\n")
  eq(esOnAuth("Dani", "", false, {}), 2)
  players[4] = "Dani"
  esOnJoined(4)
  local line = "You joined on a reserved place - the server is full for everyone else."
  local n = 0
  for _, c in ipairs(to(4)) do if c == line then n = n + 1 end end
  eq(n, 1)
  chats = {}
  esOnJoined(4)
  for _, c in ipairs(to(4)) do assert(c ~= line, "said twice") end
  esOnJoined(1)
  for _, c in ipairs(to(1)) do assert(c ~= line, "an ordinary player heard it") end
  esOnLeave(4)
  players[4] = nil
  -- a later login under the same name that wasn't granted (not full now) hears nothing
  later(31)
  eq(esOnAuth("Dani", "", false, {}), 2)
  getLive = 5
  eq(esOnAuth("Dani", "", false, {}), nil)
  players[4] = "Dani"
  chats = {}
  esOnJoined(4)
  for _, c in ipairs(to(4)) do assert(c ~= line, "line from an older grant") end
  esOnLeave(4)
  players[4], getLive = nil, 3
end)

test("reserved places: the guard stays outermost, and an error inside lets the login through", function()
  eq(esOnAuth(5, "Mallory"), nil, "a call from a player's game")
  eq(G.guarded.auth, G.reserveAuth)
  eq(G.prev.afkJoined, G.reserveJoined)
  reserved("on=on\nplaces=1\nadmins=off\nname=Dani\n")
  local keepGP, out = MP.GetPlayers, {}
  MP.GetPlayers = function() error("boom") end
  print = function(s) out[#out + 1] = s end
  local ok, a = pcall(esOnAuth, "Dani", "", false, {})
  local b = esOnAuth("Zed", "", false, {})
  print = _print
  MP.GetPlayers = keepGP
  eq(ok, true) eq(a, nil) eq(b, nil)
  eq(#out, 1, "logged once")
  assert(out[1]:find("^EasyServerStats: reserved places failed: "), out[1])
end)

test("reserved places: places outside 1..5 or on= anything but on is off", function()
  for _, text in ipairs({ "on=on\nplaces=9\nname=Zed\n", "on=yes\nplaces=2\nname=Zed\n", "on=on\nplaces=0\nname=Zed\n",
                          "on=on\nname=Zed\n", "on=on\nplaces=1.5\nname=Zed\n", "places=2\nname=Zed\n" }) do
    reserved(text)
    local mark = #log()
    eq(esOnAuth("Zed", "", false, {}), nil, text)
    eq(esOnAuth("Bert", "", false, {}), nil, text)
    eq(since(mark), "", text)
    eq(G.res.on, false, text)
  end
  eq(#dropped, keepDropped, "somebody was kicked")
end)

test("reserved places: player names are escaped in the events, and old grants don't greet", function()
  local evil = 'Ev"il\\\n{"ev":"x"}'
  reserved("on=on\nplaces=1\nadmins=off\nname=" .. 'Fr"iend' .. "\n")
  local mark = #log()
  eq(esOnAuth(evil, "", false, {}), "The server is full (3 players). Try again in a few minutes.")
  eq(esOnAuth('fr"iend', "", false, {}), 2)
  local ev = since(mark)
  eq(count(ev, "\n"), 2, ev)                      -- one line each, the name can't break out
  assert(ev:find('"name":"Ev\\"il\\\\\\u000a{\\"ev\\":\\"x\\"}","why":"full"', 1, true), ev)
  assert(ev:find('"name":"fr\\"iend","n":3', 1, true), ev)
  -- a grant whose player never finished loading for over 5 minutes: no line when they finally arrive
  later(301)
  players[4] = 'fr"iend'
  chats = {}
  esOnJoined(4)
  for _, c in ipairs(to(4)) do assert(not c:find("reserved place"), c) end
  esOnLeave(4)
  players[4] = nil
end)

test("reserved places: turning them off while over the limit kicks nobody and lets nobody past", function()
  reserved("on=on\nplaces=1\nadmins=off\nname=Dani\n")
  eq(esOnAuth("Dani", "", false, {}), 2)
  players[4] = "Dani"
  reserved("on=off\nplaces=1\nadmins=off\nname=Dani\nname=Erik\n")
  local mark = #log()
  eq(esOnAuth("Erik", "", false, {}), nil, "off: BeamMP decides as before")
  eq(esOnAuth("Zed", "", false, {}), nil)
  eq(since(mark), "")
  eq(#dropped, keepDropped, "somebody was kicked")
  esOnLeave(4)
  players[4] = nil
end)

test("reserved places: a clock stepped back keeps no stale grant counted and doesn't stop the refused lines", function()
  reserved("on=on\nplaces=1\nadmins=off\nname=Dani\n")
  later(61)
  eq(esOnAuth("Dani", "", false, {}), 2)          -- 3 of 3 online: Dani gets the reserved place, then never arrives
  local keepBob = players[2]
  players[2] = nil                                 -- Bob leaves: 2 of 3, a public place is free
  rclock = rclock - 600                            -- the host clock is stepped back 10 minutes
  eq(esOnAuth("Zed", "", false, {}), nil, "an ordinary player refused although a public place is free")
  -- full again: the refused lines start a new minute although the clock went back
  players[2] = keepBob
  G.res.fullN = 30
  local mark = #log()
  rclock = rclock - 600
  assert(tostring(esOnAuth("Yan", "", false, {})):find("full"))
  eq(count(since(mark), '"name":"Yan","why":"full"'), 1, "no refused line after the clock went back")
  -- a name refused before the step is logged again too
  G.res.lastFull["xena"] = rclock + 600
  mark = #log()
  assert(tostring(esOnAuth("Xena", "", false, {})):find("full"))
  eq(count(since(mark), '"name":"Xena","why":"full"'), 1, "the name's line stayed held back")
  -- a reserved-place greeting from a grant stamped 10 minutes "ahead" is not sent
  G.res.hello["dani"] = rclock + 600
  players[4] = "Dani"
  chats = {}
  esOnJoined(4)
  for _, c in ipairs(to(4)) do assert(not c:find("reserved place"), c) end
  esOnLeave(4)
  players[4] = nil
  rclock = rclock + 1300                           -- past every stamp above again
end)

os.time, players, MP.Settings, MP.Get = rt, keepPlayers, keepSettings, keepGet
for f, text in pairs(keepFiles) do if text then write(f, text) else os.remove(DIR .. f) end end
G.res.at = -100
end

-- ------------------------------------------------------------------ track of the week (1.23.0)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local L, G = esTestLap, esTestG
local W, E = G.totw, G.eco
local keep = { tracks = read("tracks.tsv"), laptimes = read("laptimes.tsv"), laps = read("laps.txt"), games = read("games.txt"),
               money = read("money.txt"), vote = read("mapvote.txt") }
local keepPos, keepVeh, keepPlayers, keepTime, keepMap, keepTotw = MP.GetPositionRaw, MP.GetPlayerVehicles, players, os.time, L.map, G.F.totw
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
os.time = function(t) if t then return realTime(t) end return clock end
-- Every test runs in a week of its own, after every date the tests before it used: the clock only goes forward.
local MON, NEXT, BASE = "", "", nil
local function day(off, h, m)              -- the clock to this week's Monday + off days, at h:m
  clock = realTime({ year = BASE.year, month = BASE.month, day = BASE.day + off, hour = h, min = m or 0, sec = 0 })
end
local function key(off) return os.date("%Y-%m-%d", realTime({ year = BASE.year, month = BASE.month, day = BASE.day + off, hour = 12 })) end
local function newWeek()                   -- Monday 08:00 of a week that starts more than a day from now
  local d = os.date("*t", clock + 8 * 86400)
  BASE = { year = d.year, month = d.month, day = d.day - (d.wday + 5) % 7 }
  MON, NEXT = key(0), key(7)
  day(0, 8)
end
write("tracks.tsv", "ring1\tRing\t/levels/utah/info.json\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n" ..
  "long1\tLong\t/levels/utah/info.json\tsprint\t0.00,0.00,0.00;5000.00,0.00,0.00\n")
write("laptimes.tsv", "")
write("laps.txt", "mode=on\nradius=10\n")
write("games.txt", "badges=on\n") G.cfgNow()
for _, f in ipairs({ "classes.txt", "classlaps.tsv", "totw.txt", "mapvote.txt" }) do os.remove(DIR .. f) end
L.map = ""                                -- every track is on "this map" (the server's map isn't known here)
local function reload() L.read = -1000 esLapTick() end
reload()
local function track(id) for _, t in ipairs(L.tracks) do if t.id == id then return t end end end
local function cfg(text) write("totw.txt", text) W.cfgAt = -1e9 end
local function on(extra) cfg("on=on\nweek=" .. MON .. "\ntrack=ring1\nseq=1\n" .. (extra or "")) end
local function gone(f) os.remove(DIR .. f) os.remove(DIR .. f .. ".tmp") end
local function reset()                    -- a new week, no files of the feature, a plugin that has just started
  newWeek()
  G.F.totw = keepTotw
  gone("totw.tsv") gone("totwpast.tsv") gone("totw.txt")
  W.cfgAt = -1e9
  W.load()
  W.stamp, W.guestSaid, W.dropSaid, W.rollT, W.remT, W.leadT, W.gone = {}, {}, {}, -1000, -1000, -1000, nil
end
local function roll() W.cfgAt = -1e9 W.roll() end
-- a lap straight into the hook, as lapDone hands it over: the car's own time, the class, the car, the run
local function hook(pid, ms, cls, carName, wall, tid)
  L.onWeek(pid, 0, players[pid], track(tid or "ring1"), ms, cls, carName, { wall = wall or clock })
end
local function row(b, name) return W.rows[b .. "\t" .. name:lower()] end
local function count(kind) return select(2, read("events.log"):gsub('"ev":"' .. kind .. '"', "")) end
local function totwEvents() return select(2, read("events.log"):gsub('"ev":"totw', "")) end
local function exists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local function said(id) return table.concat(to(id), " | ") end
local function credits()                  -- credits on, no wallets yet
  for _, f in ipairs({ "wallet.tsv", "garage.tsv", "walletops.tsv", "wallet.tsv.tmp", "garage.tsv.tmp" }) do os.remove(DIR .. f) end
  write("money.txt", "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\nbadge=0\n")
  E.cfgAt = -1e9
  E.load()
  assert(E.on(), "credits didn't switch on")
end
local function bal(name) local r = E.w[name:lower()] return r and r.bal or 0 end
-- totw.tsv with a running board of this test's week (mode, rows "board name ms car t"), read as at a start
local function board(mode, rows)
  local out = { "#v\t1", "#week\t" .. MON .. "\tring1\t1\t" .. mode .. "\tRing\tutah\t0" }
  for _, r in ipairs(rows) do out[#out + 1] = r end
  out[#out + 1] = "#end"
  write("totw.tsv", table.concat(out, "\n") .. "\n")
  W.load()
end
esOnChat(3, "Boss", "/unban Bob")            -- the chat filter tests above banned Bob for a word
local THREE = { "all\tAlice\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tBoss\t62000\tcovet\t100" }
local CPOS, CTIM, CCAR, T0 = {}, {}, {}, 5000
MP.GetPositionRaw = function(pid) local p = CPOS[pid] if not p then return nil end return { pos = { p[1], p[2], 0 }, tim = CTIM[pid] } end
MP.GetPlayerVehicles = function(pid) if CCAR[pid] == nil then return {} end return { [0] = CCAR[pid] } end
local ROUTE = { { -20, 0 }, { 20, 0 }, { 150, 0 }, { 290, 0 }, { 310, 0 }, { 300, 150 }, { 300, 290 }, { 300, 310 },
                { 150, 150 }, { 60, 60 }, { 5, -5 }, { -30, -10 } }
local function drive(pid, step)            -- one lap of Ring, step seconds of the car's clock between the points
  T0 = T0 + 1000
  CCAR[pid] = '{"jbm":"covet","vcf":{}}'
  for i, p in ipairs(ROUTE) do
    CPOS[pid], CTIM[pid] = p, T0 + i * step
    esLapTick()
  end
  CPOS[pid] = nil
  esLapTick()
end

test("track of the week off: laps on the picked track write nothing, /totw says so, nothing in /help", function()
  reset()
  cfg("on=off\nweek=" .. MON .. "\ntrack=ring1\nseq=1\n")
  local before = totwEvents()
  tick(20)
  hook(1, 60000)
  drive(1, 2.5)
  tick(20)
  eq(exists("totw.tsv"), false, "totw.tsv written while off")
  eq(exists("totwpast.tsv"), false, "totwpast.tsv written while off")
  eq(totwEvents(), before, "a totw event while off")
  eq(read("totw.txt"), "on=off\nweek=" .. MON .. "\ntrack=ring1\nseq=1\n", "totw.txt changed")
  local t, r = cmd(1, "/totw")
  eq(r, 1) eq(t, "Track of the week is turned off on this server.")
  cmd(1, "/help")
  assert(not said(1):find("/totw", 1, true), "/totw in /help while off")
  W.dirty = true W.save(true)
  eq(exists("totw.tsv"), false, "saved while off")
  W.dirty = false
  reset()
  eq(cmd(1, "/totw"), "Track of the week is turned off on this server.", "no totw.txt at all")
  eq(W.nrows, 0)
end)

test("track of the week on: the start, the board, and a lap slower than the all-time best still counts", function()
  reset()
  day(2, 10)
  write("mapvote.txt", "mode=on\nitaly\nutah\n")
  write("laptimes.tsv", "ring1\tAlice\t5000\tcovet\t1\n") reload()
  on()
  chats = {}
  local before = count("totwstart")
  tick()
  eq(W.week, MON) eq(W.track, "ring1") eq(W.mode, "all") eq(W.tname, "Ring") eq(W.tmap, "utah") eq(W.mid, false)
  eq(count("totwstart"), before + 1)
  assert(lastEvent("totwstart"):find('"week":"' .. MON .. '","track":"Ring","map":"utah","mode":"all"', 1, true), lastEvent("totwstart"))
  eq(to(-1)[1], "Track of the week: Ring on utah. The best lap by Sunday night wins. Type /totw for the board.")
  eq(to(-1)[2], "Track of the week: it's on utah, not on the map we're on now.")
  eq(to(-1)[3], "Track of the week: type /vote to ask for utah.")
  eq(read("totw.tsv"), "#v\t1\n#week\t" .. MON .. "\tring1\t1\tall\tRing\tutah\t0\n#end\n")
  chats = {}
  drive(1, 2.5)                               -- about 24 s: far slower than her all-time 5 s
  assert(said(1):find("your best is 5.000", 1, true), "lapDone's own line: " .. said(1))
  local r = row("all", "Alice")
  assert(r, "the lap isn't on the week's board")
  assert(r.ms > 5000, "ms " .. r.ms)
  eq(r.car, "covet") eq(r.t, clock)
  assert(said(-1):find("Track of the week: Alice leads with ", 1, true), "leader line: " .. said(-1))
  assert(read("totw.tsv"):find("\nall\tAlice\t" .. r.ms .. "\tcovet\t" .. clock .. "\n#end\n", 1, true), "saved at once: " .. read("totw.tsv"))
  chats = {}
  drive(1, 2.6)                               -- slower than her week's best: nothing from the track of the week
  assert(not said(1):find("Track of the week", 1, true), said(1))
  eq(#to(-1), 0, said(-1))
  chats = {}
  drive(1, 2.4)                               -- her week's best got better: the private line only (she leads already)
  assert(said(1):find("Track of the week: your best this week is [%d%.:]+, P1%."), said(1))
  eq(#to(-1), 0, said(-1))
  local t = cmd(2, "/totw")
  assert(t:find("^Track of the week: Ring on utah %- ends in 5 days%."), t)
  assert(t:find("1) Alice ", 1, true), t)
  cmd(1, "/help")
  assert(said(1):find("/totw", 1, true), "no /totw in /help: " .. said(1))
  day(6, 12)
  t = cmd(2, "/totw")
  assert(t:find("^Track of the week: Ring on utah %- ends tonight%."), t)
  write("laptimes.tsv", "") reload()
  os.remove(DIR .. "mapvote.txt")
end)

test("track of the week: only this week's track, this week's key and a running week count", function()
  reset() on() tick()
  hook(1, 60000, nil, nil, nil, "long1")       -- another track
  eq(W.nrows, 0, "another track counted")
  cfg("on=on\nweek=" .. NEXT .. "\ntrack=long1\nseq=1\n")   -- a key that isn't this week's: no new board
  roll()
  eq(W.week, MON) eq(W.track, "ring1")
  hook(2, 60000)
  eq(row("all", "Bob").ms, 60000)
  day(7, 0, 0) clock = clock - 1             -- Sunday 23:59:59: still counts
  hook(3, 61000)
  assert(row("all", "Boss"), "Sunday night")
  clock = clock + 2                          -- Monday: the week is over and not closed yet (no tick in between)
  local n = W.nrows
  hook(1, 59000)
  eq(W.nrows, n, "a lap after the week ended") eq(W.week, MON)
  reset()
  cfg("on=on\nweek=" .. MON .. "\ntrack=nosuch\nseq=1\n")
  roll()
  eq(W.week, "", "started on a track that isn't there")
  eq(cmd(1, "/totw"), "Track of the week: this week's track was deleted.")
  cfg("on=on\nweek=" .. MON .. "\ntrack=\nseq=1\n")
  eq(cmd(1, "/totw"), "Track of the week: there's no track this week - no race track is on a map this server can play.")
  cfg("on=on\nweek=2000-01-03\ntrack=ring1\nseq=1\n")
  eq(cmd(1, "/totw"), "Track of the week: the new track is being picked - try again in a minute.")
end)

test("track of the week: guests and players an admin took off get nothing, each told once", function()
  reset() on() tick()
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  chats = {}
  hook(2, 60000)
  hook(2, 59000)
  eq(W.nrows, 0, "a guest's lap counted")
  eq(said(2), "Guests' laps don't count for the track of the week - log in with your BeamMP account.")
  MP.IsPlayerGuest = nil
  hook(1, 60000) hook(3, 61000)
  eq(W.nrows, 2)
  on("drop=" .. MON .. "\tboss\n")           -- lower case in the file: names are compared lower-case
  clock = clock + 11
  tick()
  eq(row("all", "Boss"), nil, "the dropped player's row is still there")
  eq(W.nrows, 1)
  assert(not read("totw.tsv"):find("Boss", 1, true), "still in the file: " .. read("totw.tsv"))
  chats = {}
  hook(3, 50000) hook(3, 49000)
  eq(row("all", "Boss"), nil, "a dropped player's lap counted")
  eq(said(3), "Track of the week: an admin took your laps off this week's board.")
  on("drop=2000-01-03\tAlice\n")             -- a line of another week: not this board
  clock = clock + 11 tick()
  assert(row("all", "Alice"), "a line of another week removed Alice")
end)

test("track of the week: a slow car's clock, a speed no car reaches and a lap from before the update don't count", function()
  reset() on() tick()
  chats = {}
  hook(1, 20000, nil, nil, clock - 60)        -- 60 s on the server's clock, 20 s on the car's
  eq(row("all", "Alice"), nil)
  eq(said(1), "Track of the week: that lap didn't count - your car's clock ran slow.")
  hook(1, 50000, nil, nil, clock - 60)        -- 50 of 60 s: fine
  eq(row("all", "Alice").ms, 50000)
  chats = {}
  cfg("on=on\nweek=" .. MON .. "\ntrack=long1\nseq=1\n") roll()
  eq(W.track, "long1")
  hook(2, 3500, nil, nil, nil, "long1")       -- 5 km in 3.5 s
  eq(row("all", "Bob"), nil)
  eq(said(2), "Track of the week: that lap didn't count - it was faster than any car can go.")
  hook(2, 60000, nil, nil, nil, "long1")      -- 300 km/h: fine
  eq(row("all", "Bob").ms, 60000)
  L.onWeek(3, 0, "Boss", track("long1"), 70000, nil, nil, {})    -- no s.wall: the lap started before the update
  L.onWeek(3, 0, "Boss", track("long1"), 70000, nil, nil, nil)
  eq(row("all", "Boss"), nil, "a lap without the server's start time")
  -- the sums: a loop has one leg more (back to the start line)
  eq(math.floor(W.length(track("ring1"))), 1024)
  eq(W.length(track("long1")), 5000)
  -- Ring's shortest line is 1024 - 2 x 10 m x 3 legs = 964 m: 6.8 s is 141.8 m/s (refused), 7 s is 137.8 m/s
  cfg("on=on\nweek=" .. MON .. "\ntrack=ring1\nseq=2\n") roll()
  hook(1, 6800) eq(row("all", "Alice"), nil, "141 m/s")
  hook(1, 7000) eq(row("all", "Alice").ms, 7000)
end)

test("track of the week with car classes: a board per class; classes off mid-week: no count", function()
  reset()
  write("classes.txt", "mode=on\nrev=9001\nclass=street\ton\tEveryday cars\nclass=sport\ton\tSports cars\nclass=open\ton\tOpen (other cars)\n" ..
    "car=covet\tstreet\ncar=sunburst2\tsport\n")
  reload()
  eq(L.cls.on, true)
  on() chats = {} tick()
  eq(W.mode, "class")
  eq(to(-1)[1], "Track of the week: Ring on utah. The best lap in each car class by Sunday night wins. Type /totw for the board.")
  chats = {}
  CCAR[3] = '{"jbm":"covet","vcf":{}}'
  hook(1, 60000, "street", "covet")
  hook(2, 61000, "sport", "sunburst2")
  hook(3, 62000, "gone", "")                   -- a class that was removed: Open; no car name from the game: the car now
  hook(2, 59000, "street", "covet")
  eq(row("street", "Alice").ms, 60000) eq(row("sport", "Bob").ms, 61000) eq(row("open", "Boss").car, "covet")
  eq(row("street", "Bob").ms, 59000)
  assert(said(-1):find("Track of the week: Alice leads Everyday cars with 1:00.000!", 1, true), said(-1))
  assert(said(2):find("Track of the week: your best in Sports cars this week is 1:01.000, P1.", 1, true), "inside 20 s: " .. said(2))
  W.save(true)
  assert(read("totw.tsv"):find("\nopen\tBoss\t62000\tcovet\t", 1, true), read("totw.tsv"))
  hook(1, 60000, nil, "covet")                 -- a lap that has no class (it began before classes were on)
  eq(W.nrows, 4)
  local t = cmd(1, "/totw")
  assert(t:find("Track of the week, Everyday cars: 1) Bob 59.000", 1, true), t)
  assert(t:find("Track of the week, Sports cars: 1) Bob 1:01.000", 1, true), t)
  assert(t:find("Track of the week, Open (other cars): 1) Boss 1:02.000", 1, true), t)
  assert(t:find("Track of the week: your best in Everyday cars this week is 1:00.000, P2.", 1, true), t)
  t = cmd(1, "/totw sports cars")
  assert(t:find("Track of the week, Sports cars: 1%) Bob 1:01%.000$"), t)
  t = cmd(1, "/totw STREET")
  assert(t:find("Track of the week, Everyday cars: 1%) Bob 59%.000   2%) Alice 1:00%.000$"), t)
  t = cmd(1, "/totw " .. string.rep("x", 40))
  assert(t:find("Track of the week: no class called " .. string.rep("x", 20) .. ".", 1, true), t)
  write("classes.txt", "mode=off\nrev=9002\n") reload()
  eq(L.cls.on, false)
  hook(1, 50000, nil, nil)                     -- classes off: lapDone hands over no class
  eq(row("street", "Alice").ms, 60000, "counted with classes off")
  eq(W.nrows, 4)
  os.remove(DIR .. "classes.txt") reload()
end)

test("track of the week: a new pick in the same week drops the board", function()
  reset() on() tick()
  hook(1, 60000)
  local before = count("totwskip")
  cfg("on=on\nweek=" .. MON .. "\ntrack=ring1\nseq=2\n")
  roll()
  eq(count("totwskip"), before + 1)
  assert(lastEvent("totwskip"):find('"week":"' .. MON .. '","track":"Ring"', 1, true), lastEvent("totwskip"))
  eq(W.nrows, 0, "the old board stayed") eq(W.seq, 2)
  roll()
  eq(count("totwskip"), before + 1, "dropped twice")
  cfg("on=on\nweek=" .. MON .. "\ntrack=long1\nseq=3\n") roll()
  eq(W.track, "long1") eq(count("totwskip"), before + 2)
end)

test("track of the week: the week's end pays 250/100/50 once, an offline winner too, ties go to the earlier lap", function()
  reset() credits()
  board("all", { "all\tAlice\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tZed\t61000\tpickup\t50",
                 "all\tAnn\t63000\tetk800\t100" })
  on()
  day(7, 0, 5)                               -- the next Monday, 00:05
  local wins, ends = count("totwwin"), count("totwend")
  chats = {}
  tick()
  eq(bal("Alice"), 250) eq(bal("Zed"), 100, "the offline winner (and the earlier of two equal times)") eq(bal("Bob"), 50)
  eq(bal("Ann"), 0)
  eq(E.w.zed.games, 100, "counted with games") eq(E.w.zed.dgames, 0, "inside the daily limit")
  eq(count("totwwin"), wins + 3) eq(count("totwend"), ends + 1)
  assert(lastEvent("totwend"):find('"week":"' .. MON .. '","track":"Ring","boards":1,"paid":400,"late":false', 1, true), lastEvent("totwend"))
  assert(read("events.log"):find('"ev":"totwwin","name":"Zed","week":"' .. MON .. '","track":"Ring","cls":"all","place":2,"ms":61000,"reward":100', 1, true))
  local past = read("totwpast.tsv")
  eq(past, "#v\t1\nW\t" .. MON .. "\tring1\tRing\tutah\tall\t0\n" ..
    "R\t" .. MON .. "\tall\t1\tAlice\t60000\tcovet\t250\t4\n" ..
    "R\t" .. MON .. "\tall\t2\tZed\t61000\tpickup\t100\t4\n" ..
    "R\t" .. MON .. "\tall\t3\tBob\t61000\tcovet\t50\t4\n#end\n")
  assert(read("badges.tsv"):find("Alice\ttotw_win\t", 1, true), "no Weekly winner badge")
  assert(read("wallet.tsv"):find("\nZed\t100\t", 1, true), "the payment isn't saved: " .. read("wallet.tsv"))
  eq(read("totw.tsv"), "#v\t1\n#week\n#end\n")
  assert(said(-1):find("Track of the week is over: Ring.", 1, true), said(-1))
  assert(said(-1):find("Track of the week winner: Alice (1:00.000)", 1, true), said(-1))
  assert(said(1):find("+250 credits (track of the week)", 1, true), said(1))
  -- the history and the wallets agree: what an R row says was paid
  for line in past:gmatch("R\t[^\n]+") do
    local p = E.split(line)
    eq(bal(p[5]), tonumber(p[8]), p[5])
  end
  tick(20) roll()
  eq(count("totwwin"), wins + 3, "paid twice") eq(bal("Alice"), 250)
  -- a restart with the same board on disk (a crash after the history was written): nothing more
  board("all", THREE)
  eq(W.week, MON)
  roll()
  eq(bal("Alice"), 250, "paid again after a crash") eq(count("totwwin"), wins + 3)
  eq(read("totw.tsv"), "#v\t1\n#week\n#end\n", "the board wasn't cleared")
  eq(select(2, read("totwpast.tsv"):gsub("\nW\t", "")), 1, "a second W row")
end)

test("track of the week: too few drivers, a late close, a removed player and credits off", function()
  reset() credits()
  board("class", { "street\tAlice\t60000\tcovet\t100", "street\tBob\t61000\tcovet\t100", "sport\tBoss\t60000\tx\t1",
                   "sport\tAnn\t61000\tx\t2", "sport\tZed\t62000\tx\t3", "sport\tCid\t63000\tx\t4" })
  on("drop=" .. MON .. "\tAnn\n")
  day(7, 0, 5) chats = {}
  tick()
  eq(bal("Alice"), 0, "a board of 2 with min 3 paid") eq(bal("Bob"), 0)
  eq(bal("Ann"), 0, "a removed player was paid")
  eq(bal("Boss"), 250) eq(bal("Zed"), 100) eq(bal("Cid"), 50)
  local past = read("totwpast.tsv")
  assert(past:find("\nR\t" .. MON .. "\tstreet\t0\t\t0\t\t0\t2\n", 1, true), past)
  assert(past:find("\nR\t" .. MON .. "\tsport\t2\tZed\t62000\tx\t100\t3\n", 1, true), past)
  assert(said(-1):find("Track of the week: too few drivers in Everyday cars for prizes.", 1, true), said(-1))
  assert(said(-1):find("Track of the week winner in Sports cars: Boss (1:00.000)", 1, true), said(-1))
  -- a week closed more than 8 days after it ended: the history, no prizes
  reset() credits()
  board("all", { "all\tLou\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tBoss\t62000\tcovet\t100" })
  on()
  day(7 + 9, 10)
  local wins = count("totwwin")
  tick()
  eq(bal("Lou"), 0, "a late week paid") eq(bal("Bob"), 0) eq(count("totwwin"), wins + 3)
  eq(G.badges.lou, nil, "a badge for a stale week")
  assert(lastEvent("totwend"):find('"paid":0,"late":true', 1, true), lastEvent("totwend"))
  assert(read("totwpast.tsv"):find("\nW\t" .. MON .. "\tring1\tRing\tutah\tall\t1\n", 1, true), read("totwpast.tsv"))
  -- 7 days late still pays (the owner's 8 days)
  reset() credits()
  board("all", THREE)
  on()
  day(7 + 7, 10)
  tick()
  eq(bal("Alice"), 250, "7 days after the end")
  -- a server stopped over Monday: last week's drop line still takes the player off at the late start
  reset() credits()
  board("all", { "all\tAlice\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tBoss\t62000\tcovet\t100",
                 "all\tZed\t63000\tcovet\t100" })
  cfg("on=on\nweek=" .. NEXT .. "\ntrack=ring1\nseq=1\ndrop=" .. MON .. "\talice\n")
  day(9, 10)
  tick()
  eq(bal("Alice"), 0, "dropped last week, paid at the close") eq(bal("Bob"), 250) eq(bal("Zed"), 50)
  eq(W.week, NEXT, "the new week didn't start after the close")
  -- a banned player and a guest at the end: no place, the next one moves up
  reset() credits()
  board("all", { "all\tAlice\t60000\tcovet\t100", "all\tMallory\t60500\tcovet\t100", "all\tBob\t61000\tcovet\t100",
                 "all\tBoss\t62000\tcovet\t100", "all\tZed\t63000\tcovet\t100" })
  write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\n")
  MP.IsPlayerGuest = function(pid) return pid == 1 end
  on() day(7, 1) tick()
  MP.IsPlayerGuest = nil
  os.remove(DIR .. "bans.txt")
  eq(bal("Alice"), 0, "a guest was paid") eq(bal("Mallory"), 0, "a banned player was paid")
  eq(bal("Bob"), 250) eq(bal("Boss"), 100) eq(bal("Zed"), 50)
  assert(read("totwpast.tsv"):find("\tall\t3\tZed\t63000\tcovet\t50\t3\n", 1, true), read("totwpast.tsv"))
  -- credits off: the places and the badge, no credits (0 in the history)
  reset()
  write("money.txt", "on=off\n") E.cfgAt = -1e9
  board("all", THREE)
  on() day(7, 1) tick()
  assert(read("totwpast.tsv"):find("\tall\t1\tAlice\t60000\tcovet\t0\t3\n", 1, true), read("totwpast.tsv"))
  assert(lastEvent("totwend"):find('"paid":0,"late":false', 1, true), lastEvent("totwend"))
end)

test("track of the week: totw.tsv that can't be saved at the close pays nothing; a restart never pays twice", function()
  reset() credits()
  board("all", THREE)
  on()
  G.F.totw = DIR .. "no-such-folder/totw.tsv"         -- like a folder in its place: every write fails
  day(7, 0, 5)
  local wins = count("totwwin")
  local shown = print print = function() end
  tick()
  print = shown
  eq(bal("Alice"), 0, "paid although the board couldn't be cleared") eq(count("totwwin"), wins)
  assert(lastEvent("totwend"):find('"paid":0', 1, true), lastEvent("totwend"))
  assert(read("totwpast.tsv"):find("\nW\t" .. MON, 1, true), "the history")
  local rows = 0
  for line in read("totwpast.tsv"):gmatch("[^\n]+") do
    local paid = line:sub(1, #MON + 3) == "R\t" .. MON .. "\t" and line:match("\t(%d+)\t%d+\r?$")
    if paid then
      rows = rows + 1
      eq(paid, "0", "the history says a prize was paid:\n" .. read("totwpast.tsv"))
    end
  end
  eq(rows, 3, "the places in the history")
  -- the restart: the board is still on disk, the history has the week: nothing is paid
  G.F.totw = keepTotw
  W.load() eq(W.week, MON)
  roll()
  eq(bal("Alice"), 0) eq(count("totwwin"), wins) eq(W.week, "")
  -- with a damaged history as well: the board is paid once (it never was), then cleared
  board("all", THREE)
  write("totwpast.tsv", "#v\t1\nW\t" .. MON .. "\tring1\tRing\tutah\tall\t0\n")        -- no #end
  roll()
  eq(bal("Alice"), 250) eq(W.pastBad, true)
  roll()
  W.load() roll()
  eq(bal("Alice"), 250, "paid twice")
  eq(read("totwpast.tsv"), "#v\t1\nW\t" .. MON .. "\tring1\tRing\tutah\tall\t0\n", "a damaged history was written")
end)

test("track of the week: 5 first places give Track master", function()
  reset() credits()
  local rows = {}
  for i = 4, 1, -1 do
    local wk = key(-7 * i)
    rows[#rows + 1] = "W\t" .. wk .. "\tring1\tRing\tutah\tall\t0\nR\t" .. wk .. "\tall\t1\tBoss\t6000" .. i .. "\tx\t250\t3\n"
  end
  write("totwpast.tsv", "#v\t1\n" .. table.concat(rows) .. "#end\n")
  board("all", { "all\tBoss\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tAlice\t62000\tcovet\t100" })
  on() day(7, 1) tick()
  assert(read("badges.tsv"):find("Boss\ttotw_5\t", 1, true), "no Track master")
  local w = 0
  for _ in read("totwpast.tsv"):gmatch("\nW\t") do w = w + 1 end
  eq(w, 5)
end)

test("track of the week: a damaged totw.tsv pauses it, told once and only while on; fixed: on again", function()
  reset()
  local bad = "#v\t1\n#week\t" .. MON .. "\tring1\t1\tall\tRing\tutah\t0\nall\tAlice\t60000\tcovet\t1\n"   -- no #end
  write("totw.tsv", bad)
  cfg("on=off\n")
  W.load()
  eq(W.paused, true)
  local before = count("totwerror")
  for _ = 1, 30 do clock = clock + 1 tick(4) end
  eq(count("totwerror"), before, "told while off")
  on()
  for _ = 1, 25 do clock = clock + 1 tick(4) end
  eq(count("totwerror"), before + 1, "told once")
  eq(read("totw.tsv"), bad, "a damaged file was written")
  eq(W.on(), false)
  hook(2, 60000)
  eq(row("all", "Bob"), nil, "counted while paused")
  eq(cmd(1, "/totw"), "Track of the week is turned off on this server.")
  write("totw.tsv", bad .. "#end\n")
  for _ = 1, 11 do clock = clock + 1 tick(4) end
  eq(W.paused, false) eq(W.on(), true) eq(row("all", "Alice").ms, 60000)
  eq(count("totwerror"), before + 1)
  write("totw.tsv", "#v\t1\n#week\n" .. string.rep("all\tX\t5000\tc\t1\n", 40000) .. "#end\n")      -- over 512 KB
  W.load() eq(W.paused, true, "over 512 KB")
  reset()
  write("totw.tsv", "#v\t1\n#week\t" .. MON .. "\tring1\t0x10\tall\tRing\tutah\t0\n#end\n")   -- a hex number
  W.load() eq(W.paused, true, "a broken #week line")
  -- hostile rows: skipped one by one, the first of two kept
  write("totw.tsv", "#v\t1\n#week\t" .. MON .. "\tring1\t1\tall\tRing\tutah\t0\n" ..
    "all\tAlice\t1e999\tc\t1\nall\t#Bob\t60000\tc\t1\nall\t Ann\t60000\tc\t1\nBAD\tZed\t60000\tc\t1\nall\tCid\t2000\tc\t1\n" ..
    "all\tDee\t0x5000\tc\t1\nall\tEve\t70000\tc\t1\nall\teve\t60000\tc\t1\n#end\n")
  W.load()
  eq(W.paused, false) eq(W.nrows, 2)
  eq(row("all", "Eve").ms, 70000, "the first row is kept")
  eq(row("all", "Alice").ms, 2147483648, "1e999 is clamped")
  reset()
end)

test("track of the week: totw.txt is read with a cap, numbers are clamped, at most 50 drop lines", function()
  reset()
  cfg("on=on\nfirst=1e999\nsecond=0x50\nthird=-5\nmin=1\nremind=45\nweek=" .. MON .. "\ntrack=" .. string.rep("a", 33) .. "\nseq=nan\n" ..
      "drop=" .. MON .. "\tBob\n" .. string.rep("never=" .. string.rep("b", 100) .. "\n", 400))
  W.readCfg(clock)
  eq(W.c.on, true) eq(W.c.prize[1], 1000) eq(W.c.prize[2], 100) eq(W.c.prize[3], 0) eq(W.c.min, 2)
  eq(W.c.remind, 60) eq(W.c.track, "") eq(W.c.seq, 0) eq(W.c.drop[MON].bob, true)
  local lines = {}
  for i = 1, 60 do lines[#lines + 1] = "drop=" .. MON .. "\tP" .. i end
  cfg("on=on\nremind=0\n" .. table.concat(lines, "\n") .. "\n")
  W.readCfg(clock)
  eq(W.c.remind, 0)
  eq(W.c.drop[MON].p50, true) eq(W.c.drop[MON].p51, nil, "more than 50 drop lines")
  reset()
end)

test("track of the week: 2000 rows at most, totwfull once", function()
  reset() on() tick()
  local out = { "#v\t1", "#week\t" .. MON .. "\tring1\t1\tall\tRing\tutah\t0" }
  for i = 1, 2000 do out[#out + 1] = "all\tP" .. i .. "\t" .. (70000 + i) .. "\tc\t1" end
  out[#out + 1] = "#end"
  write("totw.tsv", table.concat(out, "\n") .. "\n")
  W.load() eq(W.nrows, 2000)
  local before = count("totwfull")
  hook(1, 60000) hook(2, 60000)
  eq(row("all", "Alice"), nil) eq(count("totwfull"), before + 1)
  hook(3, 60000)
  eq(count("totwfull"), before + 1, "told twice")
  reset()
end)

test("track of the week: Thursday 18:00 once a week (also after a restart), the reminder every few minutes", function()
  reset()
  on("remind=30\n")
  day(1, 9) tick()                          -- Tuesday: the start
  eq(W.week, MON)
  hook(1, 60000)
  chats = {}
  clock = clock + 29 * 60 tick() tick()
  eq(#to(-1), 0, "reminded too early: " .. said(-1))
  clock = clock + 61 tick()
  eq(to(-1)[1], "Track of the week: Ring on utah. The best lap by Sunday night wins. Type /totw for the board.")
  day(3, 17, 59) chats = {} tick()
  assert(not said(-1):find("halfway", 1, true), "halfway before 18:00")
  day(3, 18, 0) chats = {} tick()
  eq(said(-1), "Track of the week, halfway: Alice leads with 1:00.000.")
  assert(read("totw.tsv"):find("\tutah\t1\n", 1, true), "the halfway flag isn't saved")
  W.load()
  eq(W.mid, true)
  clock = clock + 5 chats = {} tick()
  assert(not said(-1):find("halfway", 1, true), "said again after a restart")
  -- remind=0: no reminder; no laps yet at halfway
  reset() on("remind=0\n") day(1, 9) tick()
  chats = {}
  day(4, 10) tick()
  eq(said(-1), "Track of the week, halfway: no laps yet - there's still time.")
  clock = clock + 7200 chats = {} tick()
  eq(#to(-1), 0, "reminded with remind=0")
  -- nobody online: not said (and not used up)
  reset() on() day(1, 9)
  local keepP = players
  players = {}
  tick()
  day(3, 19) tick()
  players = keepP
  eq(W.mid, false, "halfway said to nobody")
  -- a week that starts on Friday has no halfway line left
  reset() on() day(4, 10) tick()
  eq(W.week, MON) eq(W.mid, true)
  reset()
end)

test("track of the week: the badges and the numbers the dashboard relies on", function()
  local found = {}
  for _, b in ipairs(G.BADGES) do found[b[1]] = b[2] end
  eq(found.totw_win, "Weekly winner") eq(found.totw_5, "Track master")
  eq(W.MAX.cfg, 16384) eq(W.MAX.rows, 2000) eq(W.MAX.bytes, 512 * 1024) eq(W.MAX.past, 256 * 1024) eq(W.LATE, 8 * 86400)
  eq(W.mapShort("/levels/italy/info.json"), "italy") eq(W.mapShort("italy"), "") eq(W.mapShort(nil), "")
end)

test("track of the week: the history never grows past the 256 KB its readers take", function()
  reset() credits()
  -- 104 weeks of 12 class boards, 3 places each, 60-character names and 40-character cars: about 600 KB unchecked
  local weeks, long = {}, string.rep("n", 58)
  for i = 104, 1, -1 do
    local wk = { week = key(-7 * i), track = "ring1", name = "Ring", map = "utah", mode = "class", late = false, rows = {} }
    for b = 1, 12 do
      for p = 1, 3 do
        wk.rows[#wk.rows + 1] = { b = "c" .. string.rep("x", 10) .. string.char(96 + b), place = p, name = "P" .. p .. long,
                                  ms = 60000 + p, car = string.rep("c", 40), paid = 250, n = 3 }
      end
    end
    weeks[#weeks + 1] = wk
  end
  local text = W.pastText(weeks)
  local lines = select(2, text:gsub("\n", ""))
  assert(#text + lines <= W.MAX.past, "too big: " .. #text .. " bytes and " .. lines .. " lines")
  assert(text:find("\nW\t" .. key(-7) .. "\t", 1, true), "the newest week was dropped")
  assert(not text:find("\nW\t" .. key(-7 * 104) .. "\t", 1, true), "the oldest week stayed")
  write("totwpast.tsv", text)
  local past = W.readPast()
  assert(past, "the history reads as damaged")
  -- a close on top of the full history: the new week is written, the file stays readable, Boss is paid once
  board("all", { "all\tBoss\t60000\tcovet\t100", "all\tBob\t61000\tcovet\t100", "all\tAlice\t62000\tcovet\t100" })
  on() day(7, 1) tick()
  eq(bal("Boss"), 250)
  local after = W.readPast()
  assert(after, "damaged after the close")
  eq(after[#after].week, MON) eq(W.pastBad, false)
  board("all", THREE) roll()
  eq(bal("Boss"), 250, "paid twice") eq(bal("Alice"), 50, "paid twice")
end)

reset()
gone("totw.txt")
MP.GetPositionRaw, MP.GetPlayerVehicles, players, os.time, L.map = keepPos, keepVeh, keepPlayers, keepTime, keepMap
write("tracks.tsv", keep.tracks) write("laptimes.tsv", keep.laptimes) write("laps.txt", keep.laps) write("games.txt", keep.games)
write("money.txt", keep.money)
if keep.vote ~= "" then write("mapvote.txt", keep.vote) end
E.cfgAt = -1e9 G.cfgNow() L.read = -1000
end

-- ------------------------------------------------------------------ 1.23: Discord role rewards (/discord, discord.txt link=)
test("1.23 role rewards: /discord gives the link code while link=on", function()
  local G, t0, c = esTestG, os.time, 50000
  os.time = function() return c end
  local ok, err = pcall(function()
    write("discord.txt", "on=off\ninvite=\nlink=on\n")
    write("linkcodes.txt", "t=" .. c .. "\npool=ABCD23\npool=EFGH45\n")
    G.dgate.pat, G.dgate.codes = -1e9, {}
    G.dr.stamp = {}
    chats = {}
    eq(esOnChat(1, "Alice", "/discord"), 1)
    local said = to(1)
    eq(#said, 1, "lines said")
    local code = said[1]:match("^In our Discord, type /link (%w+) within 25 minutes%.$")
    assert(code and #code == 6, said[1])
    assert(read("events.log"):find('"ev":"linkcode","name":"Alice","code":"' .. code .. '"', 1, true), "code not sent to the dashboard")
    -- a second /discord within 2 seconds says nothing
    chats = {}
    c = c + 1
    eq(esOnChat(1, "Alice", "/DISCORD"), 1)
    eq(#to(1), 0, "said again within 2 s")
    -- later: the same code (one per name, as for "Discord members only" and /event link)
    c = c + 5
    chats = {}
    esOnChat(1, "Alice", "/discord")
    eq(to(1)[1]:match("/link (%w+)"), code, "a new code inside 25 minutes")
    c = c + 11
    write("discord.txt", "on=on\ninvite=\nlink=on\nname=carl\n")
    eq(esOnAuth("Alice", "", false, {}):match("/link (%w+)"), code, "the gate's code differs")
    G.su.c.link, G.su.c.linked = true, {}
    chats = {}
    G.su.link(1)
    G.su.c.link = false
    eq(to(1)[1], "In our Discord, type /link " .. code .. " within 25 minutes.", "/event link")
    -- a guest gets no code
    MP.IsPlayerGuest = function(pid) return pid == 2 end
    chats = {}
    local before = select(2, read("events.log"):gsub('"ev":"linkcode"', ""))
    esOnChat(2, "Bob", "/discord")
    MP.IsPlayerGuest = nil
    eq(to(2)[1], "Log in with a BeamMP account to link your Discord.")
    eq(select(2, read("events.log"):gsub('"ev":"linkcode"', "")), before, "a code for a guest")
    -- leaving clears the 2-second stamp
    esMsgLeft(1)
    eq(G.dr.stamp[1], nil)
    -- /help lists /discord
    chats = {}
    esOnChat(3, "Boss", "/help")
    assert(table.concat(to(3), "\n"):find("/discord  -  Link your Discord for role rewards", 1, true), table.concat(to(3), "\n"))
  end)
  os.time = t0
  MP.IsPlayerGuest = nil
  os.remove(DIR .. "discord.txt")
  os.remove(DIR .. "linkcodes.txt")
  assert(ok, err)
end)

test("1.23 role rewards: with link=off /discord is passed on untouched", function()
  local G, t0, c = esTestG, os.time, 60000
  os.time = function() return c end
  local keep, got = G.prev.drChat, {}
  G.prev.drChat = function(id, name, message, cmd, arg)
    if cmd == "discord" then got[#got + 1] = { id, cmd, arg } end     -- every other command passes here too
    return keep(id, name, message, cmd, arg)
  end
  local ok, err = pcall(function()
    for _, text in ipairs({ "on=off\ninvite=\nlink=off\n", "on=on\ninvite=\n", false }) do
      if text then write("discord.txt", text) else os.remove(DIR .. "discord.txt") end
      c = c + 11
      G.dr.stamp, chats = {}, {}
      local before = select(2, read("events.log"):gsub('"ev":"linkcode"', ""))
      esOnChat(1, "Alice", "/discord me")
      eq(#got, 1, "the previous chat handler didn't get /discord")
      eq(got[1][2], "discord") eq(got[1][3], "me")
      got = {}
      for _, x in ipairs(to(1)) do
        assert(not x:find("/link", 1, true) and not x:find("Discord", 1, true), "said: " .. x)
      end
      eq(select(2, read("events.log"):gsub('"ev":"linkcode"', "")), before, "a code while link is off")
      eq(G.dr.stamp[1], nil, "stamped while off")
      chats = {}
      esOnChat(3, "Boss", "/help")
      assert(not table.concat(to(3), "\n"):find("/discord", 1, true), "/discord listed while link is off")
    end
  end)
  G.prev.drChat = keep
  os.time = t0
  os.remove(DIR .. "discord.txt")
  assert(ok, err)
end)


-- ------------------------------------------------------------------ delivery jobs (1.23.0)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local J, L = G.job, esTestLap
local rt = os.time
os.time = function(t) if t then return realTime(t) end return clock end     -- the tests above put the real clock back
local keep = { games = read("games.txt"), map = L.map }
local keepPos, keepVeh, keepPlayers = MP.GetPositionRaw, MP.GetPlayerVehicles, players
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
local MAP = "/levels/test/info.json"
local FILES = { "jobs.txt", "jobplaces.tsv", "jobs.tsv", "jobplaces.tsv.tmp", "jobs.tsv.tmp" }
local jpos, jtim, jcar = {}, {}, {}         -- pid -> { x, y, z }; the car's clock; its model ("" = the game names none)
MP.GetPositionRaw = function(pid, vid)
  local p = jpos[pid]
  if not p or vid ~= 0 then return nil end
  return { pos = { p[1], p[2], p[3] or 0 }, tim = jtim[pid] }
end
MP.GetPlayerVehicles = function(pid)
  if jcar[pid] == nil then return {} end
  if jcar[pid] == "" then return { [0] = '{"vcf":{}}' } end
  return { [0] = '{"jbm":"' .. jcar[pid] .. '","vcf":{}}' }
end
local function edit(jbm) return jbm and ('{"jbm":"' .. jbm .. '","vcf":{}}') or '{"vcf":{"paint":"red"}}' end
local CFG = "on=on\nrate=25\nmin_pay=10\nmax_pay=200\nmin_m=300\nmins_km=2\nradius=20\ncmd=job\n"
local function place(id, name, x, y, state) return string.format("place=%s\t%s\t%s\t%.2f,%.2f,0.00\t%s\n", id, name, MAP, x, y, state or "on") end
local PLACES = place("aaaaaa01", "Harbor", 0, 0) .. place("aaaaaa02", "Airfield", 2400, 0) .. place("aaaaaa03", "Depot", 900, 0)
local function jobs(text) write("jobs.txt", text) J.cfgAt = -1e9 end
local function jfresh(text)              -- no totals, no game places, these settings, nobody on a job
  for _, f in ipairs(FILES) do os.remove(DIR .. f) end
  jobs(text or (CFG .. PLACES))
  J.run, J.stamp, J.lastEnd, J.sampT, J.savedAt, J.full, J.errSaid = {}, {}, {}, -1000, -1000, false, false
  J.load()
  J.readCfg(clock)
  jpos, jtim, jcar = {}, {}, {}
  chats = {}
end
local function at(pid, x, y) jpos[pid] = { x, y, 0 } jtim[pid] = (jtim[pid] or 100) + 1 jcar[pid] = jcar[pid] or "pickup" end
local function sec(n) for _ = 1, (n or 1) do clock = clock + 1 esGameTick() end end
-- drive from where the car is to (x, y) at v m/s, one step a second, the car's clock running (or frozen)
local function driveTo(pid, x, y, v, frozen)
  local p = jpos[pid]
  local sx, sy = p[1], p[2]
  local n = math.max(1, math.ceil(math.sqrt((x - sx) ^ 2 + (y - sy) ^ 2) / v))
  for i = 1, n do
    jpos[pid] = { sx + (x - sx) * i / n, sy + (y - sy) * i / n, 0 }
    if not frozen then jtim[pid] = jtim[pid] + 1 end
    sec()
    if not J.run[pid] then return end
  end
end
local function said(id) return table.concat(to(id), " | ") end
local function jobLines() local n = 0 for _ in read("events.log"):gmatch('"ev":"job"') do n = n + 1 end return n end
local function evCount(kind) local n = 0 for _ in read("events.log"):gmatch('"ev":"' .. kind .. '"') do n = n + 1 end return n end
local function lastJob() local l for x in read("events.log"):gmatch('[^\n]*"ev":"job"[^\n]*') do l = x end return l or "" end
write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\ntag=on\nderby=on\nkoth=on\nhide=on\nchamp=off\n")
G.cfgNow()
write("vehicles.txt", VEH)
money("on=off\n")
L.map = MAP

test("delivery jobs 1: off by default - /job, /jobs and /delivery are left to other plugins, no file in 10 minutes", function()
  for _, f in ipairs(FILES) do eq(exists(f), false, f .. " before") end
  J.cfgAt = -1e9
  eq(J.cmd(1, "job", ""), nil) eq(J.cmd(1, "jobs", "take"), nil) eq(J.cmd(1, "delivery", ""), nil)
  eq(J.cmd(1, "delivery", "take"), nil)
  at(1, 0, 0)
  local before = jobLines()
  for _ = 1, 600 do sec() end
  for _, f in ipairs(FILES) do eq(exists(f), false, f .. " written while off") end
  eq(jobLines(), before) eq(evCount("joberror"), 0)
  eq(J.cmd(2, "job", "take"), nil)
  eq(said(1):find("deliver", 1, true), nil, "said something while off: " .. said(1))
  jpos = {}
end)

test("delivery jobs 2: admins add places in the game; too close, the same name and the 61st on a map are refused", function()
  jfresh(CFG)
  at(1, 100, 100) at(3, 100, 100)
  local t, r = cmd(1, "/job place Harbor")
  eq(r, 1) eq(t, "Only the server's admins can add delivery places.")
  eq(exists("jobplaces.tsv"), false)
  t = cmd(3, "/job place Harbor")
  eq(t, "Added the delivery place Harbor.")
  local f = read("jobplaces.tsv")
  assert(f:find("^#v\t1\n"), f)
  assert(f:find("\tHarbor\t" .. MAP:gsub("%p", "%%%0") .. "\t100.00,100.00,0.00\tBoss\t%d+\n#end\n$"), f)
  local id = f:match("\n([0-9a-z]+)\tHarbor")
  assert(id and #id >= 6 and #id <= 16, tostring(id))
  sec(11)
  eq(J.list[1] and J.list[1].name, "Harbor")
  at(3, 110, 100)
  eq(cmd(3, "/job place Pier"), "That's too close to Harbor - places must be at least 40 m apart.")
  at(3, 900, 100)
  eq(cmd(3, "/job place harbor"), "There's already a place called Harbor on this map.")
  eq(cmd(3, "/job place"), "Give the place a name: /job place <name>")
  eq(cmd(3, "/job place ;,"), "Give the place a name: /job place <name>")
  -- 60 on this map already (the dashboard's): the 61st is refused
  local rows = {}
  for i = 1, 59 do rows[#rows + 1] = place(string.format("bbbbbb%02d", i), "P" .. i, i * 100, 5000) end
  jobs(CFG .. table.concat(rows))
  sec()
  eq(#J.list, 60)
  at(3, 9000, 9000)
  eq(cmd(3, "/job place Far"), "This map has 60 places - that's the most. Remove one first.")
  eq(select(2, read("jobplaces.tsv"):gsub("\n", "")), 3, "a row written for a refused place")
  -- places on another map don't count for this one
  rows[60] = string.format("place=cccccc01\tElse\t/levels/other/info.json\t0.00,0.00,0.00\ton\n")
  table.remove(rows, 1)
  jobs(CFG .. table.concat(rows))
  sec()
  eq(cmd(3, "/job place Far"), "Added the delivery place Far.")
end)

test("delivery jobs 3: a guest gets the guest line and no job", function()
  jfresh()
  MP.IsPlayerGuest = function(pid) return pid == 2 end
  at(2, 0, 0)
  local t, r = cmd(2, "/job take Airfield")
  MP.IsPlayerGuest = nil
  eq(r, 1) eq(t, "Guests can't take delivery jobs - log in with your BeamMP account.")
  eq(J.run[2], nil)
end)

test("delivery jobs 4: a full delivery pays 60 credits toward the games limit, logs it and counts it", function()
  jfresh()
  fresh()
  money(MONEY)
  at(2, 0, 0)
  local t = cmd(2, "/job take Airfield")
  local cargo = t:match("^Job: take (.-) from Harbor to Airfield, 2%.4 km%. Pay: 60 credits%. Time: 6:18%. /job cancel stops it%.$")
  assert(cargo, t)
  eq(J.run[2].pay, 60) eq(J.run[2].m, 2400) eq(J.run[2].model, "pickup")
  t = cmd(2, "/job")
  assert(t:find("^Taking " .. cargo .. " to Airfield: 2400 m east, 6:1%d left%.$"), t)
  chats = {}
  driveTo(2, 2400, 0, 20)
  eq(J.run[2], nil, "the job ended")
  local s = said(2)
  assert(s:find("Delivered " .. cargo .. " to Airfield in 2:%d%d!"), s)
  assert(s:find("+60 credits (delivery)", 1, true), s)
  eq(E.w.bob.dgames, 60) eq(bal("Bob"), 60)
  local ev = lastJob()
  assert(ev:find('"name":"Bob","from":"Harbor","to":"Airfield","cargo":"' .. cargo .. '","m":2400,"secs":%d+,"paid":60,"ok":true'), ev)
  assert(read("jobs.tsv"):find("^#v\t1\nBob\t1\t2400\t60\t%d+\n#end\n$"), read("jobs.tsv"))
  t = cmd(2, "/job")
  assert(t:find("No job right now. You've made 1 delivery.", 1, true), t)
  assert(t:find("Nearest place: Airfield, 20 m east. Type /job take there.", 1, true), t)
  -- a new job waits 15 seconds after the last one ended
  t = cmd(2, "/job take Harbor")
  assert(t:find("^Wait %d+ seconds before the next job%.$"), t)
  money("on=off\n")
end)

test("delivery jobs 5: the daily limit for games caps the pay and says so", function()
  jfresh()
  fresh()
  money((MONEY:gsub("cap_games=500", "cap_games=50")))
  at(2, 0, 0)
  local t = cmd(2, "/job take Airfield")
  assert(t:find("Pay: 60 credits", 1, true), t)
  driveTo(2, 2400, 0, 20)
  local s = said(2)
  assert(s:find("+50 credits (delivery)", 1, true), s)
  assert(s:find("You reached today's limit for credits from games.", 1, true), s)
  eq(E.w.bob.dgames, 50)
  assert(lastJob():find('"paid":50,"ok":true', 1, true), lastJob())
  assert(read("jobs.tsv"):find("Bob\t1\t2400\t50\t", 1, true), read("jobs.tsv"))
  money("on=off\n")
end)

test("delivery jobs 6: arriving faster than a car can drive doesn't count", function()
  jfresh()
  fresh()
  money(MONEY)
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  chats = {}
  driveTo(2, 2400, 0, 240)                 -- 10 seconds for 2.4 km
  eq(J.run[2], nil)
  local s = said(2)
  assert(s:find("That was faster than any car can drive, so the delivery doesn't count.", 1, true), s)
  eq(s:find("credits", 1, true), nil, s)
  eq(bal("Bob"), 0)
  assert(lastJob():find('"paid":0,"ok":false,"why":"fast"', 1, true), lastJob())
  eq(exists("jobs.tsv"), false, "a delivery that didn't count was counted")
  money("on=off\n")
end)

test("delivery jobs 7: hops with a frozen car clock aren't driving", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Depot")
  chats = {}
  for _, x in ipairs({ 300, 600, 900 }) do
    jpos[2] = { x, 0, 0 }                  -- the car's clock doesn't move
    sec(8)
  end
  eq(J.run[2], nil)
  assert(said(2):find("The server didn't see you drive from Harbor to Depot, so the delivery doesn't count.", 1, true), said(2))
  assert(lastJob():find('"m":900,"secs":%d+,"paid":0,"ok":false,"why":"drive"'), lastJob())
end)

test("delivery jobs 8: a jump of 1000 m cancels the job without an event", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  driveTo(2, 200, 0, 20)
  local n = jobLines()
  chats = {}
  at(2, 1200, 0)
  sec()
  eq(J.run[2], nil)
  eq(said(2), "Your car jumped (a teleport or a reset to home), so the job was cancelled.")
  eq(jobLines(), n)
end)

test("delivery jobs 9: standing still past the time limit fails with no pay", function()
  jfresh()
  fresh()
  money(MONEY)
  at(2, 0, 0)
  local t = cmd(2, "/job take Airfield")
  local cargo = t:match("^Job: take (.-) from")
  chats = {}
  sec(377)
  assert(J.run[2], "ended early: " .. said(2))
  sec(3)
  eq(J.run[2], nil)
  eq(said(2), "Out of time - the " .. cargo .. " didn't reach Airfield. No pay.")
  eq(bal("Bob"), 0)
  money("on=off\n")
end)

test("delivery jobs 10: leaving, a removed car, a refused edit and another car end the job; the same car doesn't", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  chats = {}
  esMsgLeft(2)
  eq(J.run[2], nil) eq(#to(2), 0, "said something to a player who left")
  clock = clock + 20
  cmd(2, "/job take Airfield")
  assert(J.run[2])
  chats = {}
  esOnDeleted(2, 0)
  eq(J.run[2], nil) eq(said(2), "Your car was removed, so the cargo is gone - job cancelled.")
  clock = clock + 20
  cmd(2, "/job take Airfield")
  chats = {}
  esVehEdited(2, 0, edit("pickup"))
  assert(J.run[2], "the same car ended the job")
  eq(esVehEdited(2, 0, edit("Pigeon")), 1, "the vehicle rules refuse the pigeon")
  -- (1.24.0 final pass) BeamMP deletes a vehicle whose edit was refused, without an event: the cargo is gone
  eq(J.run[2], nil, "a refused edit left the job running")
  assert(said(2):find("Your car was removed, so the cargo is gone - job cancelled.", 1, true), said(2))
  clock = clock + 20
  cmd(2, "/job take Airfield")
  assert(J.run[2])
  chats = {}
  esVehEdited(2, 0, edit("etk800"))
  eq(J.run[2], nil)
  assert(said(2):find("You changed car, so the cargo is gone - job cancelled.", 1, true), said(2))
end)

test("delivery jobs 11: a reset in place keeps the job", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  driveTo(2, 100, 0, 20)
  esOnReset(2, 0)
  sec(2)
  assert(J.run[2], "a reset ended the job: " .. said(2))
end)

test("delivery jobs 12: joining a race ends the job at the next look", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  chats = {}
  G.race = { track = { name = "Ring", pts = { { 0, 0, 0 } }, kind = "loop", id = "ring1" }, laps = 1, by = 3, byName = "Boss",
             byAdmin = true, state = "join", untilT = clock + 100, ent = { [2] = { name = "Bob", idx = 2, lap = 0 } } }
  sec()
  G.race = nil
  eq(J.run[2], nil)
  eq(said(2), "You joined a game, so the job was cancelled.")
end)

test("delivery jobs 13: switched off mid-job: cancelled, then no file changes", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  chats = {}
  jobs("on=off\n" .. PLACES)
  sec()
  eq(J.run[2], nil)
  eq(said(2), "Delivery jobs were turned off - job cancelled.")
  local before = {}
  for _, f in ipairs(FILES) do before[f] = read(f) end
  sec(60)
  for _, f in ipairs(FILES) do eq(read(f), before[f], f .. " changed while off") end
  eq(J.cmd(2, "job", ""), nil)
end)

test("delivery jobs 14: a damaged jobs.tsv pauses jobs once; removing it works again within 10 seconds", function()
  jfresh()
  write("jobs.tsv", "#v\t1\nBob\t3\t900\t30\t5\n")
  J.load()
  local n = evCount("joberror")
  J.cfgAt = -1e9
  sec(30)
  eq(evCount("joberror"), n + 1, "told once")
  at(2, 0, 0)
  local t, r = cmd(2, "/job take Airfield")
  eq(r, 1) eq(t, "Delivery jobs are paused - the server's jobs file is damaged.")
  eq(J.run[2], nil)
  eq(read("jobs.tsv"), "#v\t1\nBob\t3\t900\t30\t5\n", "the damaged file was touched")
  os.remove(DIR .. "jobs.tsv")
  sec(11)
  t = cmd(2, "/job take Airfield")
  assert(t:find("^Job: take"), t)
  -- more than 5000 rows is damaged too
  local rows = { "#v\t1" }
  for i = 1, 5001 do rows[#rows + 1] = "P" .. i .. "\t1\t1\t1\t1" end
  write("jobs.tsv", table.concat(rows, "\n") .. "\n#end\n")
  J.load()
  eq(J.paused, true)
  os.remove(DIR .. "jobs.tsv")
  J.load()
  eq(J.paused, false)
end)

test("delivery jobs 15: cmd=delivery leaves /job to other plugins, /delivery works", function()
  jfresh((CFG:gsub("cmd=job", "cmd=delivery")) .. PLACES)
  at(2, 0, 0)
  eq(J.cmd(2, "job", "take"), nil) eq(J.cmd(2, "jobs", "take"), nil)
  local t, r = cmd(2, "/delivery take Airfield")
  eq(r, 1)
  assert(t:find("^Job: take .- from Harbor to Airfield"), t)
end)

test("delivery jobs 19: over= lines: gone isn't used, off isn't a pickup, a new name shows", function()
  jfresh()
  at(3, 0, 1000)
  eq(cmd(3, "/job place North"), "Added the delivery place North.")
  at(3, 1000, 1000)
  eq(cmd(3, "/job place East"), "Added the delivery place East.")
  local f = read("jobplaces.tsv")
  local north, east = f:match("\n([0-9a-z]+)\tNorth"), f:match("\n([0-9a-z]+)\tEast")
  jobs(CFG .. PLACES .. "over=" .. north .. "\tgone\t\nover=" .. east .. "\toff\t\nover=aaaaaa01\tgone\t\n")
  sec()
  jpos[3] = nil
  local t = cmd(3, "/job places")
  eq(t, "Delivery places on this map: Airfield, Depot, Harbor")    -- by name without a car; over= only changes game places
  at(2, 1000, 1000)
  t = cmd(2, "/job take Airfield")
  assert(t:find("^Drive to a delivery place first%. Nearest: "), t)
  jobs(CFG .. PLACES .. "over=" .. east .. "\ton\tEast Gate\n")
  sec()
  jpos[3] = nil
  t = cmd(3, "/job places")
  eq(t, "Delivery places on this map: Airfield, Depot, East Gate, Harbor, North")
  clock = clock + 20
  t = cmd(2, "/job take Airfield")
  assert(t:find(" from East Gate to Airfield, ", 1, true), t)
  -- the dashboard turns a place off during a job: cancelled
  chats = {}
  jobs(CFG .. PLACES .. "over=" .. east .. "\toff\tEast Gate\n")
  sec()
  eq(J.run[2], nil)
  eq(said(2), "East Gate isn't a delivery place any more - job cancelled.")
end)

test("delivery jobs 20: race and cops-and-robbers sign-ups block a job; paint and a nameless car keep it", function()
  jfresh()
  at(2, 0, 0)
  G.race = { track = { name = "Ring", pts = { { 0, 0, 0 } }, kind = "loop", id = "ring1" }, laps = 1, by = 3, byName = "Boss",
             byAdmin = true, state = "join", untilT = clock + 100, ent = { [2] = { name = "Bob", idx = 2, lap = 0 } } }
  local t = cmd(2, "/job take Airfield")
  G.race = nil
  eq(t, "You're in a game right now - finish it first.")
  G.cnr = { state = "join", by = 3, byName = "Boss", byAdmin = true, untilT = clock + 100, minutes = 5,
            join = { [2] = "any" }, names = { [2] = "Bob" } }
  t = cmd(2, "/job take Airfield")
  G.cnr = nil
  eq(t, "You're in a game right now - finish it first.")
  t = cmd(2, "/job take Airfield")
  assert(t:find("^Job: take"), t)
  esVehEdited(2, 0, edit(nil))
  assert(J.run[2], "a paint edit ended the job")
  cmd(2, "/job cancel")
  eq(J.run[2], nil)
  -- a car the game didn't name: a named edit doesn't end the job
  clock = clock + 20
  jcar[2] = ""
  t = cmd(2, "/job take Airfield")
  assert(t:find("^Job: take"), t)
  eq(J.run[2].model, "")
  esVehEdited(2, 0, edit("etk800"))
  assert(J.run[2], "a named edit ended a job in a nameless car")
end)

test("delivery jobs 21: writing jobplaces.tsv leaves out the places an over=...gone line deletes", function()
  jfresh()
  at(3, 0, 1000) cmd(3, "/job place North")
  at(3, 1000, 1000) cmd(3, "/job place East")
  at(3, 2000, 1000) cmd(3, "/job place West")
  local f = read("jobplaces.tsv")
  local north = f:match("\n([0-9a-z]+)\tNorth")
  jobs(CFG .. PLACES .. "over=" .. north .. "\tgone\t\n")
  sec()
  eq(read("jobplaces.tsv"), f, "rewritten without a change")
  eq(cmd(3, "/job unplace east"), "Removed the delivery place East.")
  f = read("jobplaces.tsv")
  eq(f:find("North", 1, true), nil, f) eq(f:find("East", 1, true), nil, f)
  assert(f:find("\tWest\t", 1, true), f)
  eq(cmd(3, "/job unplace Harbor"), "No place called Harbor that was made in the game. Places made on the dashboard are removed there.")
  eq(cmd(3, "/job unplace North"), "No place called North that was made in the game. Places made on the dashboard are removed there.")
  -- a damaged places file: both refuse, the dashboard's places still work
  write("jobplaces.tsv", "#v\t1\nxxxxxx01\tBroken\t" .. MAP .. "\t0.00,3000.00,0.00\tBoss\t1\n")
  at(3, 5000, 5000)
  eq(cmd(3, "/job place Somewhere"), "The places file is damaged - fix or remove jobplaces.tsv first.")
  eq(cmd(3, "/job unplace West"), "The places file is damaged - fix or remove jobplaces.tsv first.")
  at(2, 0, 0)
  assert(cmd(2, "/job take Airfield"):find("^Job: take"))
end)

test("delivery jobs 22: an unknown map, a long list of places and a long name", function()
  jfresh()
  L.map = ""
  J.cfgAt = -1e9
  at(3, 5000, 5000)
  eq(cmd(3, "/job place Harbor2"), "The server's map isn't known, so delivery places can't be added.")
  eq(exists("jobplaces.tsv"), false)
  at(2, 0, 0)
  eq(cmd(2, "/job take"), "There are no delivery places on this map yet.")
  L.map = MAP
  local rows = {}
  for i = 1, 25 do rows[#rows + 1] = place(string.format("dddddd%02d", i), string.format("Spot %02d", i), i * 100, 0) end
  jobs(CFG .. table.concat(rows))
  sec()
  jpos[1] = nil
  local t = cmd(1, "/job places")
  eq(t, "Delivery places on this map: Spot 01, Spot 02, Spot 03, Spot 04, Spot 05, Spot 06, Spot 07, Spot 08, Spot 09, " ..
        "Spot 10, Spot 11, Spot 12, Spot 13, Spot 14, Spot 15, Spot 16, Spot 17, Spot 18, Spot 19, Spot 20 and 5 more.")
  at(1, 2500, 0)                           -- with a car: nearest first
  t = cmd(1, "/job places")
  assert(t:find("^Delivery places on this map: Spot 25, Spot 24, "), t)
  at(2, 100, 0)
  t = cmd(2, "/job take " .. string.rep("x", 70))
  eq(t, "No place called " .. string.rep("x", 32) .. " on this map.")
  t = cmd(2, "/job take " .. string.rep("é", 20))
  eq(t, "No place called " .. string.rep("é", 16) .. " on this map.")
end)

test("delivery jobs 23: a second /job within 2 seconds is handled and says nothing", function()
  jfresh()
  at(2, 0, 0)
  local t, r = cmd(2, "/job")
  eq(r, 1)
  assert(t ~= "", "the first /job said nothing")
  chats = {}
  eq(esOnChat(2, "Bob", "/job take Airfield"), 1)
  eq(#to(2), 0, said(2))
  eq(J.run[2], nil)
end)

test("delivery jobs: pay rules, the place file rules and the help line", function()
  jfresh(CFG:gsub("max_pay=200", "max_pay=40"):gsub("min_pay=10", "min_pay=50") .. PLACES)
  eq(J.c.min_pay, 40, "the most pay wins") eq(J.payFor(2400), 40) eq(J.payFor(300), 40)
  jfresh(CFG:gsub("max_pay=200", "max_pay=0") .. PLACES)
  eq(J.payFor(100000), 2500, "0 = no ceiling of its own")
  jfresh(CFG:gsub("rate=25", "rate=0") .. PLACES)
  eq(J.payFor(2400), 0)
  jfresh(CFG:gsub("rate=25", "rate=0x10"):gsub("radius=20", "radius=25"):gsub("mins_km=2", "mins_km=99") .. PLACES)
  eq(J.c.rate, 25, "hex is no number") eq(J.c.radius, 20, "a radius off the list") eq(J.c.mins_km, 10, "clamped")
  eq(J.parse("ab", "X", MAP, "1,2,3"), nil, "a short id")
  eq(J.parse("abcdef", "#X", MAP, "1,2,3"), nil, "# first")
  eq(J.parse("abcdef", "X", "", "1,2,3"), nil, "no map")
  eq(J.parse("abcdef", "X", MAP, "1,2,inf"), nil, "infinity")
  eq(J.parse("abcdef", "X", MAP, "1,2,2000000"), nil, "too far")
  eq(J.parse("abcdef", "X", MAP, "0x10,2,3"), nil, "hex")
  eq(J.parse("abcdef", string.rep("n", 33), MAP, "1,2,3"), nil, "a long name")
  eq(J.parse("abcdef", " A;b, ", MAP, "1.5,-2,3").name, "Ab")
  jfresh()
  at(2, 0, 0)
  local t = cmd(2, "/job help")
  eq(t, "Delivery jobs: drive to a delivery place, type /job take, and take the cargo where it has to go. /job cancel stops a job.")
  eq(cmd(2, "/job cancel"), "You don't have a job.")
  eq(cmd(2, "/job take Harb"), "Harbor is too close - pick a place at least 300 m away.")
  eq(cmd(2, "/job take Nowhere"), "No place called Nowhere on this map.")
  assert(cmd(2, "/job take Air"):find("^Job: take .- from Harbor to Airfield"))
  eq(cmd(2, "/job take Depot"), "You already have a job: Harbor to Airfield. Type /job cancel to stop it.")
  eq(cmd(2, "/job cancel"), "Job cancelled.")
  at(2, 5000, 5000)
  clock = clock + 20
  eq(cmd(2, "/job take"), "Drive to a delivery place first. Nearest: Airfield, 5636 m south-west.")
  jcar[2], jpos[2] = nil, nil
  eq(cmd(2, "/job take"), "Get in a car first.")
end)

test("delivery jobs: /help has /job only while on, the place line only for admins", function()
  jfresh()
  local function help(id) clock = clock + 2 chats = {} esOnChat(id, players[id], "/help") return said(id) end
  local t = help(1)
  assert(t:find("/job take or cancel  -  Delivery jobs: carry cargo for credits", 1, true), t)
  eq(t:find("/job place name", 1, true), nil, t)
  t = help(3)
  assert(t:find("/job place name  -  Admin: add a delivery place where you are", 1, true), t)
  jobs((CFG:gsub("cmd=job", "cmd=delivery")) .. PLACES)
  assert(help(1):find("/delivery take or cancel", 1, true), help(1))
  jobs("on=off\n")
  sec()
  eq(help(1):find("/job", 1, true), nil, "listed while off")
end)

test("delivery jobs (review): a full jobs.tsv drops the oldest delivery and tells it once", function()
  jfresh()
  local rows = { "#v\t1" }
  for i = 1, 5000 do rows[#rows + 1] = string.format("P%d\t1\t1\t1\t%d", i, 1000 + i) end
  write("jobs.tsv", table.concat(rows, "\n") .. "\n#end\n")
  J.load()
  eq(J.paused, false) eq(J.nrows, 5000)
  local n = evCount("jobfull")
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  driveTo(2, 2400, 0, 20)
  eq(J.run[2], nil)
  eq(evCount("jobfull"), n + 1)
  local f = read("jobs.tsv")
  eq(select(2, f:gsub("\n", "")), 5002, "5000 rows, #v and #end")
  eq(f:find("\nP1\t", 1, true), nil, "the oldest row stayed")
  assert(f:find("\nP2\t", 1, true), "a newer row went")
  assert(f:find("\nBob\t1\t2400\t", 1, true), "the delivery wasn't counted")
end)

test("delivery jobs (review): /job place refuses a place that would make jobplaces.tsv too big to read back", function()
  jfresh()
  local function row(i, mapLen)
    return string.format("eeeeeeee%04d\tLong place name number %04d\t/levels/%s\t0.00,0.00,0.00\t%s\t1764680000\n", i, i,
      string.rep("m", mapLen - 8), string.rep("b", 60))
  end
  local out, size, i = { "#v\t1\n" }, 5, 0
  while size + #row(0, 128) + 5 <= 65480 do i = i + 1 out[#out + 1] = row(i, 128) size = size + #row(i, 128) end
  local last = 65480 - 5 - size - #row(0, 9) + 9
  if last >= 9 then i = i + 1 out[#out + 1] = row(i, math.min(128, last)) end
  out[#out + 1] = "#end\n"
  local text = table.concat(out)
  assert(#text > 65400 and #text <= 65480, #text)
  write("jobplaces.tsv", text)
  at(3, 9000, 9000)
  eq(cmd(3, "/job place Far"), "The places file is full - remove a place first.")
  eq(read("jobplaces.tsv"), text, "the file was changed")
  J.readPlaces()
  eq(J.gameBad, false)
end)

test("delivery jobs (review): a damaged jobs.tsv isn't read again or told while jobs are off", function()
  jfresh()
  local n = evCount("joberror")
  jobs("on=off\n")
  write("jobs.tsv", "#v\t1\nBob\t3\t900\t30\t5\n")
  J.load()
  local t = J.loadT
  for _ = 1, 4 do clock = clock + 15 J.cfgAt = -1e9 sec() end
  eq(J.loadT, t, "jobs.tsv was read again while off")
  eq(evCount("joberror"), n, "told while off")
  os.remove(DIR .. "jobs.tsv")
  jobs(CFG .. PLACES)
  sec()
  eq(J.paused, false, "not read again once on")
end)

-- ---- delivery jobs: HUD, challenge, badge (1.23.0)
local C = G.chal
-- challenges.txt with only these items on, then the first picks of a fresh challenges.tsv
local function chalOnly(list)
  local on, out = {}, { "on=on", "daily=3", "weekly=3" }
  for _, id in ipairs(list) do on[id] = true end
  for _, r in ipairs(C.CAT) do out[#out + 1] = "item=" .. r[1] .. (on[r[1]] and "\ton\t\t" or "\toff\t\t") end
  os.remove(DIR .. "challenges.tsv") os.remove(DIR .. "challenges.tsv.tmp")
  write("challenges.txt", table.concat(out, "\n") .. "\n") C.cfgAt = -1e9
  C.load()
  C.stamp, C.pos, C.sampT, C.rollT, C.drvT, C.savedAt, C.full = {}, {}, -1000, -1000, -1000, -1000, false
  C.day, C.week = nil, nil
  assert(C.on(), "challenges didn't switch on")
  C.roll()
end
local function chalOff()
  write("challenges.txt", "on=off\n") C.cfgAt = -1e9
  os.remove(DIR .. "challenges.tsv") os.remove(DIR .. "challenges.tsv.tmp")
  C.load()
end
-- one delivery from where the player's car is (a place) to the place at (x, 0), 15 seconds after the last one
local function deliver(pid, dest, x)
  clock = clock + 16
  local t = cmd(pid, "/job take " .. dest)
  assert(t:find("^Job: "), t)
  driveTo(pid, x, 0, 20)
  assert(not J.run[pid], "still on the job: " .. said(pid))
end

test("delivery jobs 16: a delivery challenge is picked only while jobs are on, and completes after 2 deliveries", function()
  jfresh()
  chalOnly({ "d_jobs", "w_jobs" })
  eq(C.needs("jobs"), true)
  local ids = {}
  for _, pk in ipairs(C.picks.d) do ids[#ids + 1] = pk.id end
  for _, pk in ipairs(C.picks.w) do ids[#ids + 1] = pk.id end
  eq(table.concat(ids, ","), "d_jobs,w_jobs")
  eq(C.title("d_jobs", 2), "Make 2 deliveries") eq(C.title("w_jobs", 1), "Make a delivery")
  chats = {}
  at(2, 0, 0)
  deliver(2, "Airfield", 2400)
  eq(C.rows.bob.d.d_jobs.p, 1) eq(C.rows.bob.d.d_jobs.done, 0)
  deliver(2, "Harbor", 0)
  assert(C.rows.bob.d.d_jobs.done > 0, "not completed")
  eq(C.rows.bob.w.w_jobs.p, 2) eq(C.rows.bob.w.w_jobs.done, 0)
  assert(table.concat(to(-1), " | "):find("Bob completed today's challenge: Make 2 deliveries!", 1, true), table.concat(to(-1), " | "))
  -- jobs off: the delivery challenges aren't wanted, and a fresh pick leaves them out
  jobs("on=off\n" .. PLACES)
  J.readCfg(clock)
  eq(C.needs("jobs"), false)
  eq(#C.pick("d", "2026-12-07"), 0) eq(#C.pick("w", "2026-12-07"), 0)
  chalOff()
end)

test("delivery jobs 16b: with jobs off, the picks for a date are the same as before the delivery challenges existed", function()
  jfresh("on=off\n" .. PLACES)
  write("challenges.txt", "on=on\ndaily=3\nweekly=3\n") C.cfgAt = -1e9
  C.readCfg(clock)
  local function ids(list) local out = {} for _, pk in ipairs(list) do out[#out + 1] = pk.id .. ":" .. pk.target .. ":" .. pk.reward end return table.concat(out, ",") end
  local keepCat, old = C.CAT, {}
  for _, r in ipairs(keepCat) do if r[3] ~= "jobs" then old[#old + 1] = r end end
  eq(#old, #keepCat - 2)
  for d = 1, 30 do
    local key = string.format("2026-12-%02d", d)
    local nowD, nowW = ids(C.pick("d", key)), ids(C.pick("w", key))
    C.CAT = old
    local thenD, thenW = ids(C.pick("d", key)), ids(C.pick("w", key))
    C.CAT = keepCat
    eq(nowD, thenD, "daily " .. key) eq(nowW, thenW, "weekly " .. key)
    assert(not nowD:find("jobs", 1, true) and not nowW:find("jobs", 1, true), "a delivery challenge picked while jobs are off")
  end
  chalOff()
end)

test("delivery jobs 17: the Courier badge comes with the 25th delivery, once", function()
  jfresh()
  G.badges.bob = G.badges.bob or {}
  G.badges.bob.courier = nil
  write("jobs.tsv", "#v\t1\nBob\t23\t9000\t0\t5\n#end\n")
  J.load()
  at(2, 0, 0)
  chats = {}
  deliver(2, "Airfield", 2400)
  eq(J.rows.bob.n, 24)
  eq(read("badges.tsv"):find("Bob\tcourier\t", 1, true), nil, "the badge at 24")
  deliver(2, "Harbor", 0)
  eq(J.rows.bob.n, 25)
  eq(select(2, read("badges.tsv"):gsub("Bob\tcourier\t", "")), 1, "no badge at 25")
  assert(table.concat(to(-1), " | "):find("Bob earned a badge: Courier (make 25 deliveries)", 1, true), table.concat(to(-1), " | "))
  deliver(2, "Airfield", 2400)
  eq(select(2, read("badges.tsv"):gsub("Bob\tcourier\t", "")), 1, "the badge twice")
  eq(G.badge("courier")[2], "Courier")
end)

test("delivery jobs 18: the job's panel goes to the helper mod; a race's panel wins over it", function()
  jfresh()
  at(2, 0, 0)
  cmd(2, "/job take Airfield")
  client = {}
  sec()
  local h = sent(2, "esHud") or ""
  for _, s in ipairs({ '"k":"job"', '"st":"on"', '"track":"Airfield"', '"cp":[2400,0,0]', '"lbl":"DROP-OFF"', '"rad":20', '"left":' }) do
    assert(h:find(s, 1, true), s .. " missing: " .. h)
  end
  eq(sent(1, "esHud"), nil, "a player without a job got the panel")
  -- a race the player signed up for: its panel is sent, and the job ends at the same look
  G.race = { track = { name = "Ring", pts = { { 0, 0, 0 } }, kind = "loop", id = "ring1" }, laps = 1, by = 3, byName = "Boss",
             byAdmin = true, state = "join", untilT = clock + 100, ent = { [2] = { name = "Bob", idx = 2, lap = 0 } } }
  client = {}
  sec()
  h = sent(2, "esHud") or ""
  assert(h:find('"k":"race"', 1, true), "the race's panel didn't win: " .. h)
  G.race = nil
  eq(J.run[2], nil)
  -- no job: the panel is cleared
  client = {}
  sec(3)
  eq(sent(2, "esHud"), "", "the panel stayed on screen")
end)

MP.GetPositionRaw, MP.GetPlayerVehicles, players = keepPos, keepVeh, keepPlayers
for _, f in ipairs(FILES) do os.remove(DIR .. f) end
J.cfgAt = -1e9
J.readCfg(clock)
J.load()
J.run = {}
write("games.txt", keep.games) G.cfgNow()
L.map = keep.map
os.time = rt
end

-- ------------------------------------------------------------------ day and night votes (1.24.0)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local G = esTestG
local S = G.sky
local rt, keepPlayers, keepGuest, keepDropped = os.time, players, MP.IsPlayerGuest, #dropped
local keepFiles = {}
for _, f in ipairs({ "moderation.txt", "mapvote.txt", "sky.txt", "reserved.txt", "allowlist.txt", "bans.txt" }) do
  local f0 = io.open(DIR .. f, "r")
  keepFiles[f] = f0 and f0:read("a") or false
  if f0 then f0:close() end
  os.remove(DIR .. f)
end
-- far past every clock the tests above used, so every reader's "read again after N seconds" is due
local sclock = realTime() + 300000000
os.time = function(t) if t then return realTime(t) end return sclock end
local function later(s) sclock = sclock + s end
local function exists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local function count(text, pat) local n = 0 for _ in text:gmatch(pat) do n = n + 1 end return n end
local function has(list, line) for _, x in ipairs(list) do if x == line then return true end end return false end
local function skyEv(id) local n = 0 for _, c in ipairs(client) do if c.ev == "esSky" and (id == nil or c.id == id) then n = n + 1 end end return n end
local function skyTo(id) for i = #client, 1, -1 do if client[i].ev == "esSky" and client[i].id == id then return client[i].data end end end
local function tick(n) for _ = 1, n or 1 do later(1) esModTick() end end
local function sky(text) write("sky.txt", text) S.at = -100 end
local function fresh(text)             -- no vote, nothing active, nothing on screen, no waits
  if text then sky(text) else os.remove(DIR .. "sky.txt") S.at = -100 end
  S.vote, S.active, S.sent, S.known = nil, nil, nil, true
  S.lastPass, S.lastFail, S.failedBy, S.helloAt, S.adminAt, S.failed = -1e9, -1e9, {}, {}, -1e9, false
  later(11)                            -- moderation.txt and sky.txt are read again
  S.read(sclock)
  chats, client = {}, {}
end
local function mark() return #read("events.log") end
local function since(m) return read("events.log"):sub(m + 1) end
-- the plugin's command list table is a local there: found through a global function that uses it
local sug
for _, fn in pairs(_G) do
  if type(fn) == "function" and not sug then
    for i = 1, 255 do
      local n, v = debug.getupvalue(fn, i)
      if n == nil then break end
      if n == "sug" and type(v) == "table" and type(v.list) == "function" then sug = v break end
    end
  end
end
assert(sug, "the command list table wasn't found")
local ALL = "on=on\nvotes=on\nadmin=on\nday=on\nnight=on\nfixed=off\nminutes=30\ncooldown=5\nmin=1\n"
MP.IsPlayerGuest = function(pid) return pid == 9 end
write("moderation.txt", "admins=Boss\nfilter=off\nantibot=off\nspam=off\nvotekick=on\nvotekick_min=3\n")
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
later(11)
esOnAuth("Boss", "", false, {})        -- the real admin account

test("day and night 1: no sky.txt changes nothing - /vote, /yes, /sky and the ticks as in 1.23.0", function()
  fresh(nil)
  S.known = false                      -- as just after the plugin loaded
  local m = mark()
  eq(esOnChat(1, "Alice", "/vote night"), 1)
  eq(table.concat(to(1), "|"), "Map voting is turned off on this server.")
  for _, line in ipairs({ "/sky", "/sky night", "/yes", "/vote day" }) do
    chats = {}
    local r1 = esOnChat(1, "Alice", line)
    local a = table.concat(to(1), "|") .. "#" .. table.concat(to(-1), "|")
    chats = {}
    local r2 = G.prev.skyChat(1, "Alice", line)
    eq(r1, r2, line)
    eq(a, table.concat(to(1), "|") .. "#" .. table.concat(to(-1), "|"), line)
    assert(not a:find("Now:", 1, true) and not a:find("time of day", 1, true), a)
  end
  tick(20)
  eq(skyEv(), 0, "esSky sent")
  eq(since(m), "", "events written")
  eq(exists("sky.txt"), false, "the plugin made the file")
  for _, x in ipairs(sug.list(1)) do assert(x.c ~= "sky", "/sky in the command list") end
  eq(S.known, false)
end)

test("day and night 2: one logged-in player alone: the vote passes at once, every game gets night, one event without names", function()
  fresh("on=on\nvotes=on\nnight=on\nmin=1\n")
  players = { [1] = "Alice", [9] = "Guesty" }
  local m = mark()
  eq(esOnChat(1, "Alice", "/vote night"), 1)
  eq(skyTo(1), "night") eq(skyTo(9), "night") eq(skyEv(), 2)
  local ev = since(m)
  eq(count(ev, '"ev":"sky"'), 1, ev)
  assert(ev:find('"set":"night","by":"vote","until":' .. (sclock + 1800), 1, true), ev)
  assert(not ev:find("Alice", 1, true), "a name in the event")
  assert(has(to(-1), "Vote passed - it's night now for 30 minutes."), table.concat(to(-1), "|"))
  client = {}
  tick(3)
  eq(skyEv(), 0, "sent again")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

test("day and night 3: 2 of 3 logged-in players pass it; a guest can't vote and isn't counted", function()
  fresh("on=on\nvotes=on\nnight=on\nmin=1\n")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [9] = "Guesty" }
  esOnChat(1, "Alice", "/vote night")
  assert(has(to(-1), "Alice wants night. Type /yes to agree - 2 votes needed within 60 seconds."), table.concat(to(-1), "|"))
  assert(S.vote, "no vote running") eq(skyEv(), 0)
  esOnChat(1, "Alice", "/yes")
  eq(to(1)[#to(1)], "You already voted.")
  esOnChat(9, "Guesty", "/yes")
  eq(to(9)[#to(9)], "Guests can't vote - log in with your BeamMP account.")
  esOnChat(9, "Guesty", "/vote night")
  eq(to(9)[#to(9)], "Guests can't vote - log in with your BeamMP account.")
  eq(G.sky.count(), 1) assert(S.vote, "a guest ended the vote")
  esOnChat(2, "Bob", "/yes")
  eq(S.vote, nil) eq(S.active.choice, "night") eq(S.active.by, "vote")
  assert(has(to(-1), "Vote passed - it's night now for 30 minutes."), table.concat(to(-1), "|"))
  eq(skyEv(), 4)
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

test("day and night 4: a vote ends after 60 s; the starter waits 2 min, everyone 1 min", function()
  fresh("on=on\nvotes=on\nnight=on\nmin=1\n")
  esOnChat(1, "Alice", "/vote night")
  later(30) esModTick()
  assert(S.vote, "ended early")
  later(31) esModTick()
  eq(S.vote, nil)
  assert(has(to(-1), "The vote for night failed (1/2 votes)."), table.concat(to(-1), "|"))
  eq(skyEv(), 0)
  esOnChat(2, "Bob", "/vote night")
  eq(to(2)[#to(2)], "A vote just ended - try again in a minute.")
  later(61)
  esOnChat(1, "Alice", "/vote night")
  eq(to(1)[#to(1)], "Your last vote failed - you can start another in 1 min.")
  esOnChat(2, "Bob", "/vote night")
  assert(S.vote and S.vote.by == "bob", "Bob couldn't start one")
end)

test("day and night 5: a word that isn't ticked, and votes turned off", function()
  fresh("on=on\nvotes=on\nnight=on\nday=off\nmin=1\n")
  esOnChat(1, "Alice", "/vote day")
  eq(to(1)[1], "Day isn't allowed on this server.")
  fresh("on=on\nvotes=off\nadmin=on\nnight=on\nday=on\n")
  esOnChat(1, "Alice", "/vote night")
  eq(to(1)[1], "Day and night votes are turned off on this server.")
  eq(S.vote, nil) eq(skyEv(), 0)
  fresh("on=on\nvotes=on\nday=on\n")
  esOnChat(1, "Alice", "/vote Night")
  eq(to(1)[1], "Night isn't allowed on this server.")
end)

test("day and night 6: after a passed vote the next waits for the cooldown; an admin's /sky doesn't", function()
  fresh(ALL)
  esOnChat(1, "Alice", "/vote night")
  esOnChat(2, "Bob", "/vote night")              -- the same word counts as /yes
  eq(S.active and S.active.choice, "night")
  later(10)
  chats = {}
  esOnChat(1, "Alice", "/vote day")
  eq(to(1)[1], "The time of day was changed recently - you can vote again in 5 min.")
  esOnChat(1, "Alice", "/vote night")
  eq(to(1)[2], "It's already night.")
  local m = mark()
  esOnChat(3, "Boss", "/sky day")
  assert(has(to(-1), "An admin set it to day."), table.concat(to(-1), "|"))
  eq(skyTo(1), "day") eq(skyTo(3), "day")
  eq(S.active.by, "admin")
  assert(since(m):find('"ev":"sky","set":"day","by":"admin","until":' .. (sclock + 1800), 1, true), since(m))
  eq(S.lastPass, sclock - 10, "the admin started the vote cooldown")
end)

test("day and night 7: the time runs out - back to normal, or to the fixed setting", function()
  fresh("on=on\nvotes=on\nnight=on\nday=on\nminutes=15\nmin=1\n")
  players = { [1] = "Alice" }
  esOnChat(1, "Alice", "/vote night")
  eq(skyTo(1), "night")
  client, chats = {}, {}
  later(899) esModTick()
  eq(skyEv(), 0, "too early")
  local m = mark()
  later(1) esModTick()
  eq(skyEv(), 1) eq(skyTo(1), "normal")
  assert(has(to(-1), "Back to the normal time of day."), table.concat(to(-1), "|"))
  local ev = since(m)
  eq(count(ev, '"ev":"sky"'), 1) assert(ev:find('"set":"normal","by":"time"}', 1, true), ev)
  tick(5)
  eq(skyEv(), 1, "normal sent again")
  -- the fixed setting comes back after a vote
  fresh("on=on\nvotes=on\nnight=on\nday=on\nfixed=night\nminutes=15\nmin=1\n")
  tick()
  eq(skyTo(1), "night")
  esOnChat(1, "Alice", "/vote day")
  eq(skyTo(1), "day")
  later(900) esModTick()
  eq(skyTo(1), "night")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

test("day and night 8: a fixed setting alone - sent on the first tick, to a player who says hello, not on joining", function()
  fresh("on=on\nvotes=off\nadmin=off\nfixed=night\n")
  local m = mark()
  tick()
  eq(skyTo(1), "night") eq(skyTo(2), "night") eq(skyTo(3), "night") eq(skyEv(), 3)
  players[4] = "Dave"
  client = {}
  esOnJoined(4)
  eq(skyEv(), 0, "sent on joining")
  esToolsHello(4)
  esToolsHello(4)
  eq(skyEv(4), 1, "hello twice in a second") eq(skyTo(4), "night")
  later(6)
  esToolsHello(4)
  eq(skyEv(4), 2)
  esToolsHello("4") esToolsHello(77)
  eq(skyEv(), 2, "a hello that isn't a player")
  tick(3)
  eq(skyEv(), 2)
  eq(since(m), "", "the fixed setting wrote an event")
  esOnChat(1, "Alice", "/vote night")
  eq(to(1)[#to(1)], "Day and night votes are turned off on this server.")
  esMsgLeft(4) players[4] = nil
end)

test("day and night 9: turned off while night is on - normal once, then nothing", function()
  fresh(ALL)
  esOnChat(3, "Boss", "/sky night")
  eq(skyTo(1), "night")
  client = {}
  sky("on=off\nvotes=on\nadmin=on\nday=on\nnight=on\n")
  local m = mark()
  tick()
  eq(skyEv(), 3) eq(skyTo(1), "normal") eq(skyTo(2), "normal")
  tick(15)
  eq(skyEv(), 3, "sent again while off")
  eq(since(m), "", "events written while off")
  chats = {}
  esToolsHello(1)
  eq(skyEv(), 3, "a hello got something while off")
  esOnChat(1, "Alice", "/vote night")
  eq(table.concat(to(1), "|"), "Map voting is turned off on this server.")
end)

test("day and night 9b: after a reload with nothing on, the first tick puts every screen back to normal once", function()
  fresh("on=on\nvotes=on\nnight=on\n")
  S.sent, S.known = nil, false
  tick()
  eq(skyEv(), 3) eq(skyTo(1), "normal") eq(skyTo(3), "normal")
  tick(5)
  eq(skyEv(), 3)
  esToolsHello(2)
  eq(skyEv(), 3, "normal sent to a hello")
end)

test("day and night 10: never at the same time as a vote kick, so /yes is never for the wrong vote", function()
  fresh(ALL)
  players = { [1] = "Alice", [2] = "Bob", [4] = "Carol", [5] = "Dave", [6] = "Eve", [7] = "Fay" }
  esOnChat(1, "Alice", "/votekick Dave trolling")
  assert(table.concat(to(-1), "|"):find("started a vote to kick Dave", 1, true), table.concat(to(-1), "|"))
  esOnChat(2, "Bob", "/vote night")
  eq(to(2)[#to(2)], "A vote kick is running - try again after it ends.")
  eq(S.vote, nil)
  esMsgLeft(5) players[5] = nil              -- Dave leaves: the vote kick is over
  later(11)
  -- a sky vote runs, then a vote kick starts: the next tick stops the sky vote
  esOnChat(1, "Alice", "/vote night")
  assert(S.vote, "no sky vote")
  esOnChat(2, "Bob", "/votekick Carol camping")
  assert(table.concat(to(-1), "|"):find("started a vote to kick Carol", 1, true), table.concat(to(-1), "|"))
  tick()
  eq(S.vote, nil)
  assert(has(to(-1), "The day and night vote was stopped - a vote kick started."), table.concat(to(-1), "|"))
  chats = {}
  esOnChat(6, "Eve", "/yes")
  eq(table.concat(to(-1), "|"), "Eve voted to kick Carol (2/3). Type /yes to agree.")
  eq(S.active, nil)
  esMsgLeft(4) players[4] = nil              -- Carol leaves: that vote is over too
  eq(#dropped, keepDropped, "somebody was kicked")
  -- no vote kick: /yes counts for the sky vote
  later(11)
  chats = {}
  esOnChat(1, "Alice", "/vote night")
  esOnChat(2, "Bob", "/yes")
  assert(has(to(-1), "Bob agreed (2/3)."), table.concat(to(-1), "|"))
  esOnChat(6, "Eve", "/yes")
  eq(S.active and S.active.choice, "night")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

test("day and night 11: no votes during a race; an admin's /sky still works", function()
  fresh(ALL)
  local keepRace = G.race
  G.race = { state = "join" }
  local ok, err = pcall(function()
    esOnChat(1, "Alice", "/vote night")
    eq(to(1)[1], "A race is on - vote for day or night after it ends.")
    eq(S.vote, nil)
    esOnChat(3, "Boss", "/sky night")
    assert(has(to(-1), "An admin set it to night."), table.concat(to(-1), "|"))
  end)
  G.race = keepRace
  assert(ok, err)
  eq(skyTo(2), "night")
end)

test("day and night 12: /sky for players, a typo and a typo loop from an admin", function()
  fresh(ALL)
  esOnChat(1, "Alice", "/sky night")
  eq(to(1)[1], "Only admins can set the time of day. Type /vote night to ask everyone.")
  esOnChat(1, "Alice", "/sky")
  eq(to(1)[2], "Now: the map's normal time of day.")
  eq(to(1)[3], "Type /vote day or /vote night to ask everyone.")
  esOnChat(9, "Guesty", "/sky")
  assert(to(9)[1]:find("^Now: "), tostring(to(9)[1]))
  esOnChat(3, "Boss", "/sky storm")
  eq(to(3)[1], "Use: /sky day, /sky night or /sky normal")
  esOnChat(3, "Boss", "/sky day")
  esOnChat(3, "Boss", "/sky night")
  eq(to(3)[#to(3)], "Wait a few seconds.")
  eq(S.active.choice, "day")
  chats = {}
  esOnChat(1, "Alice", "/sky")
  eq(to(1)[1], "Now: day, set by an admin - back to normal in 30 min.")
  later(5)
  local m = mark()
  esOnChat(3, "Boss", "/sky normal")
  assert(has(to(-1), "An admin set the time of day back to normal."), table.concat(to(-1), "|"))
  eq(skyTo(1), "normal") eq(S.active, nil)
  assert(since(m):find('"ev":"sky","set":"normal","by":"admin"}', 1, true), since(m))
  -- the admin command off: admins are players like everyone; votes off too: the shorter line
  fresh("on=on\nvotes=off\nadmin=off\nday=on\nnight=on\nfixed=day\n")
  esOnChat(3, "Boss", "/sky night")
  eq(to(3)[1], "Only admins can set the time of day.")
  esOnChat(3, "Boss", "/sky")
  eq(to(3)[2], "Now: always day on this server.")
  eq(#to(3), 2, "the vote hint while votes are off")
  -- until the server restarts
  fresh("on=on\nadmin=on\nnight=on\nminutes=0\n")
  esOnChat(3, "Boss", "/sky night")
  later(100000) esModTick()
  eq(S.active and S.active.choice, "night", "ran out")
  chats = {}
  esOnChat(1, "Alice", "/sky")
  eq(to(1)[1], "Now: night until the server restarts.")
  -- only one word ticked: the hints name only that one
  fresh("on=on\nvotes=on\nadmin=on\nday=on\n")
  esOnChat(1, "Alice", "/sky day")
  eq(to(1)[1], "Only admins can set the time of day. Type /vote day to ask everyone.")
  esOnChat(1, "Alice", "/vote")
  eq(to(1)[2], "Vote for the time of day: /vote day.")
  esOnChat(3, "Boss", "/sky night")
  eq(to(3)[1], "Night isn't allowed on this server.")
end)

test("day and night 13: with the map vote on, /vote lists the maps and then the day and night line", function()
  fresh(ALL)
  write("mapvote.txt", "mode=on\nitaly\nutah\n")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carol", [5] = "Dave" }
  eq(esOnChat(1, "Alice", "/vote"), 1)
  local a = to(1)
  eq(a[1], "Vote for the next map - type /vote and a number:")
  eq(a[2], "1) italy   2) utah")
  eq(a[3], "Vote for the time of day: /vote day or /vote night.")
  eq(#a, 3)
  chats = {}
  esOnChat(1, "Alice", "/vote 1")
  eq(table.concat(to(-1), "|"), "Alice voted for italy (1/3 votes). Type /vote to join in.")
  eq(S.vote, nil)
  local vote
  for _, x in ipairs(sug.list(1)) do if x.c == "vote" then vote = x end end
  eq(vote and vote.a, "number, map, day or night")
  local skyc
  for _, x in ipairs(sug.list(3)) do if x.c == "sky" then skyc = x end end
  eq(skyc and skyc.a, "day, night or normal")
  for _, x in ipairs(sug.list(1)) do if x.c == "sky" then skyc = x end end
  eq(skyc.d, "See the time of day setting")
  os.remove(DIR .. "mapvote.txt")
  local n = 0
  for _, x in ipairs(sug.list(1)) do if x.c == "vote" then n = n + 1 vote = x end end
  eq(n, 1) eq(vote.a, "day or night") eq(vote.d, "Vote for day or night")
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

test("day and night 14: a hand-made 100 KB sky.txt full of junk, and odd values", function()
  local junk = {}
  for i = 1, 4000 do junk[#junk + 1] = "x" .. i .. "=\1\2 garbage " .. string.rep("z", 20) end
  fresh("on=on\nvotes=on\nnight=on\nminutes=7\ncooldown=3\nmin=99\nfixed=storm\n" .. table.concat(junk, "\n") .. "\n")
  local c = S.c
  eq(c.on, true) eq(c.minutes, 30) eq(c.cooldown, 5) eq(c.min, 1) eq(c.fixed, "off") eq(c.day, false)
  tick(2)
  esOnChat(1, "Alice", "/vote night")
  assert(S.vote, "no vote")
  fresh("on=yes\nvotes=on\nnight=on\n")
  eq(S.c.on, false)
  fresh("on=on\nmin=20\nminutes=0\ncooldown=15\nfixed=day\n")
  eq(S.c.min, 20) eq(S.c.minutes, 0) eq(S.c.cooldown, 15) eq(S.c.fixed, "day")
end)

test("day and night 15: an error inside falls through to the older layers, printed once", function()
  fresh(ALL)
  local keepCmd, out = G.sky.voteCmd, {}
  G.sky.voteCmd = function() error("boom") end
  print = function(s) out[#out + 1] = s end
  local ok, err = pcall(function()
    eq(esOnChat(1, "Alice", "/vote night"), 1)
    eq(to(1)[1], "Map voting is turned off on this server.")
    esOnChat(2, "Bob", "/vote day")
    eq(to(2)[1], "Map voting is turned off on this server.")
  end)
  print = _print
  G.sky.voteCmd = keepCmd
  assert(ok, err)
  eq(#out, 1, "printed " .. #out .. " times")
  assert(out[1]:find("^EasyServerStats: day and night failed: "), out[1])
  S.failed = false
end)

test("day and night 16: the guards stay outermost; the new code never touches cars or players", function()
  eq(G.guarded.joined, G.pingJoined)               -- high-ping kick (1.27) wraps the join hook after AFK kick
  eq(G.prev.pingJoined, G.afkJoined)               -- AFK kick (same release) wraps the join hook after reserved places
  eq(G.guarded.auth, G.reserveAuth)
  assert(G.guarded.chat ~= G.prev.skyChat, "the day and night chat layer isn't inside the guard")
  local f = assert(io.open(MAIN, "r"))
  local src = f:read("a")
  f:close()
  local a = src:find("-- ------------------------------------------------------------------ day and night", 1, true)
  -- the day and night section ends where the next section starts (other 1.24.0 sections follow it)
  local b = a and src:find("\n-- ------------------------------------------------------------------ ", a + 1, true)
  assert(a and b and a < b, "section markers")
  local part = src:sub(a, b)
  assert(part:find("G.prev.skySug", 1, true), "the cut-out part isn't the day and night section")
  for _, bad in ipairs({ "RemoveVehicle", "DropPlayer", "esTpTo", "esRepair", "RegisterEvent", "CreateEventTimer",
                         "function esExtraChat", "function esOnJoined", "setGravity", "TimeScale" }) do
    assert(not part:find(bad, 1, true), bad .. " in the day and night code")
  end
end)

test("day and night 17: a player who leaves takes their yes along, the vote goes on, and rejoining counts once", function()
  fresh(ALL)
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carol", [5] = "Dave" }
  esOnChat(1, "Alice", "/vote night")
  esOnChat(2, "Bob", "/yes")
  eq(G.sky.count(), 2) eq(G.sky.needed(), 3)
  esMsgLeft(2) players[2] = nil
  assert(S.vote, "the vote ended when a player left")
  eq(G.sky.count(), 1) eq(G.sky.needed(), 3)
  esMsgLeft(1) players[1] = nil                -- the starter leaves too: the vote still runs
  assert(S.vote, "the vote ended when the starter left")
  players[2] = "Bob"                           -- Bob comes back and votes again: one vote, not two
  esOnChat(2, "Bob", "/yes")
  esOnChat(2, "Bob", "/yes")
  eq(to(2)[#to(2)], "You already voted.")
  eq(G.sky.count(), 1)
  later(61) esModTick()
  eq(S.vote, nil) eq(S.active, nil)
  assert(has(to(-1), "The vote for night failed (1/3 votes)."), table.concat(to(-1), "|"))
  players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
end)

os.time, players, MP.IsPlayerGuest = rt, keepPlayers, keepGuest
for f, text in pairs(keepFiles) do if text then write(f, text) else os.remove(DIR .. f) end end
os.remove(DIR .. "sky.txt")
S.at, S.vote, S.active, S.sent, S.known = -100, nil, nil, nil, false
end

-- ------------------------------------------------------------------ prop and trailer rules (1.24.0)
-- props and trailers per player (vehicles.txt maxprops/maxtrailers/kind); a do-block for the 200-locals limit
do
local G = esTestG
local rt, keepVeh, keepGuest = os.time, MP.GetPlayerVehicles, MP.IsPlayerGuest
local vt = math.max(clock, realTime()) + 100000
os.time = function(t) if t then return realTime(t) end return vt end
local fake = {}                                   -- pid -> { [vid] = BeamMP's stored data }; nil = no vehicles, like BeamMP
MP.GetPlayerVehicles = function(pid) return fake[pid] end
local NAMES = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
-- what MP.GetPlayerVehicles gives: the stored packet minus its first 3 characters
local function out(pid, vid, jbm)
  fake[pid] = fake[pid] or {}
  fake[pid][vid] = string.format('0:%s:%d-%d:{"jbm":"%s","vcf":{"model":"%s","parts":{}},"pos":[0,0,0]}', NAMES[pid], pid, vid, jbm, jbm)
end
local KINDS = "kind=cones\tprop\nkind=barrier\tprop\nkind=megaramp\tprop\nkind=large_roller\tprop\n" ..
              "kind=dryvan\ttrailer\nkind=dolly\ttrailer\nkind=caravan\ttrailer\nkind=tiltdeck\ttrailer\n"
local BASE = "on=on\ncooldown=0\nspam=0\nexempt=on\n"
local function rules(text)                        -- a new vehicles.txt, read at the next spawn; nobody has anything out
  write("vehicles.txt", text)
  vt = vt + 11
  fake = {}
  G.vlim.cars, G.vlim.said = {}, {}
  chats = {}
end
local function limitEvents() local n = 0 for _ in read("events.log"):gmatch('"why":"the [%a]+ limit is reached"') do n = n + 1 end return n end
local function said(id) return table.concat(to(id), " | ") end
local ONE_PROP = "This server allows 1 prop per player, and you already have one. Delete it first."
local REMOVED = "That change wasn't allowed, so the server removed this vehicle."
local COULDNT = "This car can't be used here - the server couldn't tell which car it is."
money("on=off\n")

test("prop and trailer rules 1: a 1.23.0 vehicles.txt behaves as before and keeps nothing", function()
  rules(BASE)
  for v = 0, 4 do out(1, v, "cones") end
  local before = limitEvents()
  eq(esVehSpawn(1, 5, spawnData(1, 5, "cones")), 0, "a prop with no limit")
  eq(esVehSpawn(1, 6, "garbage"), 0, "no rule about cars: an unreadable spawn as in 1.23.0")
  eq(esVehEdited(1, 0, spawnData(1, 0, "barrier")), 0, "a swap")
  eq(next(G.vlim.cars), nil, "something kept while the limits are unused")
  eq(limitEvents(), before, "a limit event")
  rules(BASE .. "block=cones\tprops are off\n" .. KINDS)   -- kind lines alone are no limit
  eq(esVehSpawn(1, 0, spawnData(1, 0, "cones")), 1, "a blocked prop")
  eq(to(1)[1], "\"cones\" isn't allowed on this server (props are off).")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "barrier")), 0, "kinds without a limit")
  eq(next(G.vlim.cars), nil, "something kept")
end)

test("prop and trailer rules 2: two props per player; a car is fine; deleting one lets a new one in", function()
  rules(BASE .. "maxprops=2\n" .. KINDS)
  out(1, 0, "cones") out(1, 1, "cones")
  local before = limitEvents()
  eq(esVehSpawn(1, 2, spawnData(1, 2, "cones")), 1, "a third prop")
  eq(to(1)[1], "This server allows 2 props per player, and you have that many. Delete one first.")
  eq(limitEvents(), before + 1, "vehblock events")
  assert(read("events.log"):find('"ev":"vehblock","name":"Alice","jbm":"cones","why":"the prop limit is reached"', 1, true), "event")
  eq(esVehSpawn(1, 2, spawnData(1, 2, "etk800")), 0, "a car")
  out(1, 2, "etk800")
  eq(esVehSpawn(2, 0, spawnData(2, 0, "cones")), 0, "another player's props don't count")
  fake[1][1] = nil
  esOnDeleted(1, 1)
  eq(esVehSpawn(1, 3, spawnData(1, 3, "cones")), 0, "a prop after one was deleted")
  eq(G.vlim.cars[1]["3"].prop, true, "the accepted prop is remembered")
end)

test("prop and trailer rules 3: one prop per player", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(1, 0, "cones")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "large_roller")), 1, "a second prop")
  eq(to(1)[1], ONE_PROP)
end)

test("prop and trailer rules 4: trailers per player; the dolly and a caravan are trailers", function()
  rules(BASE .. "maxtrailers=1\n" .. KINDS)
  out(1, 0, "dolly")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "dryvan")), 1, "a dry van behind a dolly")
  eq(to(1)[1], "This server allows 1 trailer per player, and you already have one. Delete it first.")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "caravan")), 1, "a caravan")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 0, "a prop: no prop limit")
  rules(BASE .. "maxtrailers=3\n" .. KINDS)
  out(1, 0, "dolly") out(1, 1, "dryvan") out(1, 2, "tiltdeck")
  eq(esVehSpawn(1, 3, spawnData(1, 3, "caravan")), 1, "a fourth trailer")
  eq(to(1)[1], "This server allows 3 trailers per player, and you have that many. Delete one first.")
end)

test("prop and trailer rules 5 and 16: swaps count, the vehicle isn't counted against itself, a refused swap is told", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(1, 0, "cones") out(1, 1, "etk800")
  eq(esVehEdited(1, 0, spawnData(1, 0, "barrier")), 0, "a prop into another prop at the limit")
  eq(G.vlim.cars[1]["0"].prop, true)
  eq(esVehEdited(1, 0, '{"vcf":{"paint":"red"}}'), 0, "a paint edit")
  eq(G.vlim.cars[1]["0"].prop, true, "a paint edit changed the kind")
  chats = {}
  eq(esVehEdited(1, 1, spawnData(1, 1, "cones")), 1, "a car into a prop at the limit")
  eq(said(1), ONE_PROP .. " | " .. REMOVED)
  eq(G.vlim.cars[1]["1"], nil, "the deleted vehicle is still remembered")
  fake[1][1] = nil                                -- BeamMP deleted it
  -- an edit refused further in (a block rule) also forgets the vehicle: BeamMP deletes it
  rules(BASE .. "maxprops=1\nblock=pigeon\tno pigeons\n" .. KINDS)
  out(1, 4, "cones")
  eq(esVehSpawn(1, 5, spawnData(1, 5, "etk800")), 0)
  eq(esVehSpawn(1, 6, spawnData(1, 6, "barrier")), 1, "count from the data text")
  eq(G.vlim.cars[1]["4"].prop, true)
  eq(esVehEdited(1, 4, spawnData(1, 4, "pigeon")), 1, "a swap into a blocked car")
  eq(G.vlim.cars[1]["4"], nil, "an edit refused by a block rule kept the vehicle")
end)

test("prop and trailer rules 6 and 7: admins follow 'Admins may spawn anything'; guests are limited", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(3, 0, "cones") out(3, 1, "cones")
  eq(esVehSpawn(3, 2, spawnData(3, 2, "cones")), 0, "an admin while admins may spawn anything")
  rules("on=on\ncooldown=0\nspam=0\nexempt=off\nmaxprops=1\n" .. KINDS)
  out(3, 0, "cones")
  eq(esVehSpawn(3, 1, spawnData(3, 1, "cones")), 1, "an admin while admins follow the rules")
  rules(BASE .. "maxprops=1\n" .. KINDS)
  MP.IsPlayerGuest = function(pid) return pid == 1 end
  out(1, 0, "cones")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 1, "a guest")
  eq(to(1)[1], ONE_PROP)
  MP.IsPlayerGuest = keepGuest
end)

test("prop and trailer rules 8, 9 and 17: a doubled model counts as a prop; unreadable packets are refused", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(1, 0, "cones")
  eq(esVehSpawn(1, 1, '1-1:{"jbm":"etk800","jbm":"cones","vcf":{}}'), 1, "a car and a prop in one packet")
  eq(to(1)[1], ONE_PROP)
  chats = {}
  eq(esVehSpawn(1, 2, "garbage"), 1, "an unreadable spawn while only a limit is on")
  eq(to(1)[1], COULDNT)
  chats = {}
  eq(esVehSpawn(1, 2, '1-2:{"jbm":"cones","vcf":{'), 1, "broken JSON")
  eq(to(1)[1], COULDNT)
  chats = {}
  eq(esVehEdited(1, 0, '1-0:{"jbm":"cones","vcf":{"paint":'), 1, "an unreadable edit while only a limit is on")
  eq(to(1)[1], COULDNT)
  chats = {}
  eq(esVehEdited(1, 1, '1-1:{"\\u006abm":"cones","vcf":{}}'), 1, "an escaped key is read as the model it names")
  eq(said(1), ONE_PROP .. " | " .. REMOVED)
end)

test("prop and trailer rules 10 and 18: a blocked model or one the 'only these cars' rule refuses gets that reason", function()
  rules(BASE .. "maxprops=1\nblock=cones\tprops are off\n" .. KINDS)
  out(1, 0, "barrier")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 1)
  eq(said(1), "\"cones\" isn't allowed on this server (props are off).")
  rules(BASE .. "only=on\nallow=etk800\nallow=barrier\nmaxprops=1\n" .. KINDS)
  out(1, 0, "barrier")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 1)
  eq(said(1), "\"cones\" isn't allowed on this server (only certain cars are allowed here).")
  chats = {}
  eq(esVehSpawn(1, 1, spawnData(1, 1, "barrier")), 1, "an allowed prop at the limit")
  eq(said(1), ONE_PROP)
end)

test("prop and trailer rules 11: every try is answered, one event per player per 30 seconds", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(1, 0, "cones")
  local before = limitEvents()
  for v = 1, 20 do eq(esVehSpawn(1, v, spawnData(1, v, "cones")), 1, "try " .. v) end
  eq(#to(1), 20, "chat lines")
  eq(limitEvents(), before + 1, "events in 30 seconds")
  vt = vt + 31
  eq(esVehSpawn(1, 21, spawnData(1, 21, "cones")), 1)
  eq(limitEvents(), before + 2, "an event after 30 seconds")
end)

test("prop and trailer rules 12 and 15: a failing vehicle list uses the memory; nil means no vehicles", function()
  rules(BASE .. "maxprops=2\n" .. KINDS)
  eq(esVehSpawn(1, 0, spawnData(1, 0, "cones")), 0)
  out(1, 0, "cones")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 0)
  out(1, 1, "cones")
  MP.GetPlayerVehicles = function() error("the list failed") end
  local ok, r = pcall(esVehSpawn, 1, 2, spawnData(1, 2, "cones"))
  MP.GetPlayerVehicles = function(pid) return fake[pid] end
  eq(ok, true, "a Lua error: " .. tostring(r))
  eq(r, 1, "the remembered props count")
  eq(to(1)[1], "This server allows 2 props per player, and you have that many. Delete one first.")
  -- BeamMP lists nothing (nil): the remembered cones are gone (another plugin refused them)
  fake = {}
  eq(esVehSpawn(1, 2, spawnData(1, 2, "cones")), 0, "a prop while BeamMP lists no vehicles")
  eq(G.vlim.cars[1]["0"], nil) eq(G.vlim.cars[1]["1"], nil)
  local n = 0 for _ in pairs(G.vlim.cars[1]) do n = n + 1 end
  eq(n, 1, "only the new prop is remembered")
end)

test("prop and trailer rules 13: bad numbers and kinds are ignored", function()
  for _, bad in ipairs({ "maxprops=50\n", "maxprops=x\n", "maxprops=-1\n", "maxprops=1.5\n", "maxprops=1\nkind=cones\tbanana\nkind=cones\t\n" }) do
    rules(BASE .. bad .. (bad:find("kind", 1, true) and "" or KINDS))
    out(1, 0, "cones") out(1, 1, "cones")
    eq(esVehSpawn(1, 2, spawnData(1, 2, "cones")), 0, bad)
  end
  rules(BASE .. "maxtrailers=11\n" .. KINDS)
  out(1, 0, "dolly")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "dryvan")), 0, "maxtrailers=11")
end)

test("prop and trailer rules 19: a vehicle classified from its data text is remembered", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  out(1, 7, "cones")
  eq(esVehSpawn(1, 8, spawnData(1, 8, "cones")), 1)
  eq(G.vlim.cars[1]["7"].prop, true, "the prop out before isn't remembered")
  fake[1][7] = '0:Alice:1-7:{"jbm":"etk800","vcf":{}}'   -- read once: the memory answers next time
  eq(esVehSpawn(1, 8, spawnData(1, 8, "cones")), 1, "the remembered kind")
end)

test("prop and trailer rules: honest stock cars are never refused by a limit (1.23 security fix holds)", function()
  local CARS = { "autobello", "barstow", "bastion", "bluebuck", "bolide", "burnside", "bx", "citybus", "covet", "etk800",
                 "etkc", "etki", "fullsize", "hopper", "lansdale", "legran", "md_series", "midsize", "midtruck", "miramar",
                 "moonhawk", "pessima", "pickup", "pigeon", "racetruck", "roamer", "rockbouncer", "sbr", "scintilla",
                 "sunburst", "us_semi", "van", "vivace", "wendover", "wigeon" }
  rules(BASE .. "maxprops=1\nmaxtrailers=1\n" .. KINDS)
  out(1, 0, "cones") out(1, 1, "dolly")
  for i, m in ipairs(CARS) do
    eq(esVehSpawn(1, 10 + i, spawnData(1, 10 + i, m)), 0, "spawning " .. m)
    eq(esVehEdited(1, 10 + i, spawnData(1, 10 + i, m)), 0, "swapping into " .. m)
  end
  eq(#to(1), 0, "a car got a chat line: " .. said(1))
  -- and a car the escape trick hides is still refused, now also while only a limit is on
  eq(esVehSpawn(1, 99, '1-99:{"jbm":"etk800","vcf":{"jbm":"cones"}}'), 0, "a prop name inside vcf is not the car")
  eq(esVehSpawn(1, 99, '1-99:{"jbm":"con\\u0065s","vcf":{}}'), 1, "a prop's name written with escapes is still that prop")
  eq(to(1)[1], ONE_PROP)
end)

test("prop and trailer rules: leaving forgets the player; an error in the limits never blocks a spawn; memory is capped", function()
  rules(BASE .. "maxprops=1\n" .. KINDS)
  eq(esVehSpawn(1, 0, spawnData(1, 0, "cones")), 0)
  out(1, 0, "cones")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "cones")), 1)
  assert(G.vlim.cars[1] and G.vlim.said[1], "nothing kept before leaving")
  esMsgLeft(1)
  eq(G.vlim.cars[1], nil, "the memory after leaving") eq(G.vlim.said[1], nil, "the event clock after leaving")
  -- a Lua error inside the limit code: logged, and the spawn goes on to the other rules
  local keepKinds, keepPrint, logged = G.vlim.kinds, print, {}
  G.vlim.kinds = function() error("boom") end
  print = function(s) logged[#logged + 1] = tostring(s) end
  local ok, r = pcall(esVehSpawn, 1, 2, spawnData(1, 2, "cones"))
  print, G.vlim.kinds = keepPrint, keepKinds
  eq(ok, true, "a Lua error: " .. tostring(r))
  eq(r, 0, "a spawn blocked by an error in the limits")
  assert(table.concat(logged, "\n"):find("EasyServerStats: the prop and trailer limits failed:", 1, true), "not logged")
  -- at most MAX vehicles are remembered per player
  rules(BASE .. "maxprops=20\n" .. KINDS)
  for v = 1, G.vlim.MAX + 5 do esVehSpawn(2, v, spawnData(2, v, "etk800")) end
  local n = 0 for _ in pairs(G.vlim.cars[2]) do n = n + 1 end
  assert(n <= G.vlim.MAX, "remembered " .. n)
end)

write("vehicles.txt", VEH)
G.vlim.cars, G.vlim.said = {}, {}
MP.GetPlayerVehicles, MP.IsPlayerGuest = keepVeh, keepGuest
os.time = rt
end

-- ------------------------------------------------------------------ AFK kick (1.24.0)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local G = esTestG
local A = G.afk
local rt = os.time
local keepPlayers, keepPos, keepVeh, keepDrop = players, MP.GetPositionRaw, MP.GetPlayerVehicles, MP.DropPlayer
local keepSettings, keepGet, keepGuest = MP.Settings, MP.Get, MP.IsPlayerGuest
local keepFiles = {}
for _, f in ipairs({ "moderation.txt", "reserved.txt", "afk.txt" }) do
  keepFiles[f] = exists(f) and read(f) or false
  os.remove(DIR .. f)
end
-- far past every clock the tests above used, so every reader's "read again after N seconds" is due
local aclock = realTime() + 200000000
os.time = function(t) if t then return realTime(t) end return aclock end
MP.IsPlayerGuest = nil
write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
local getLive = 3
MP.Settings = { MaxPlayers = 3 }
MP.Get = function(k) if k == 3 then return getLive end end
local pos, nocar, leaves = {}, {}, true       -- pid -> { x, y, z } of its car; players without a car; a drop takes
MP.GetPlayerVehicles = function(pid) if nocar[pid] then return {} end return { [0] = "car" } end
MP.GetPositionRaw = function(pid, vid)
  local p = pos[pid] or { 0, 0, 0 }
  if vid ~= 0 then return nil end
  return { pos = { p[1], p[2], p[3] }, tim = aclock % 1000000 }   -- a car's clock: seconds, under 1e9
end
MP.DropPlayer = function(id, why)
  dropped[#dropped + 1] = id
  if leaves and players[id] then players[id] = nil esOnLeave(id) end
end
local function log() return read("events.log") end
local function n(text, s) local c, i = 0, 1 while true do local a, b = text:find(s, i, true) if not a then return c end c, i = c + 1, b + 1 end end
local dmark, emark = #dropped, #log()
local function drops(id) local c = 0 for i = dmark + 1, #dropped do if dropped[i] == id then c = c + 1 end end return c end
local function since() return log():sub(emark + 1) end
local function said(id) return table.concat(to(id), " | ") end
local function warns(id) return n(said(id), "Move your car or type in chat, or you leave the server in 1 minute.") end
local W2 = "You have been away for %d minutes. Move your car or type in chat, or you leave the server in 1 minute."
local W1 = "You have been away for %d minutes and the server is full. Move your car or type in chat, or you leave the server in 1 minute."
local B1 = "Welcome back - you stay on the server."
local ON = "# Managed by the BeamMP EasyServer dashboard (Config -> AFK kick).\non=on\nminutes=3\nwhen=always\nreserved=on\n"
local function step(k) for _ = 1, (k or 1) do aclock = aclock + 5 esGameTick() end end
-- these players, this afk.txt (nil = none), a fresh plugin state; the first look starts everyone's clock
local function fresh(text, who)
  if text then write("afk.txt", text) else os.remove(DIR .. "afk.txt") end
  A.at, A.p, A.anc, A.boot, A.lastDrop, A.noLive, A.failed, A.sampT = -1e9, {}, {}, false, -1000, false, false, -1000
  players = who or { [1] = "Alice", [3] = "Boss" }
  pos, nocar, leaves, getLive = {}, {}, true, 3
  aclock = aclock + 1000
  chats = {}
  dmark, emark = #dropped, #log()
end

test("AFK kick 1: no afk.txt - 20 minutes of still cars drop nobody, say nothing, write nothing", function()
  fresh(nil, { [1] = "Alice", [2] = "Bob", [3] = "Boss" })
  local before = #chats
  step(240)
  eq(#dropped, dmark, "somebody was dropped")
  eq(#chats, before, "a chat line: " .. said(1))
  eq(since(), "", "events written while off")
  eq(exists("afk.txt"), false, "the plugin made the file")
  eq(A.c.on, false) eq(next(A.p), nil) eq(A.sampT, -1000, "sampled for AFK kick while off")
end)

test("AFK kick 2: always, 3 minutes - one warning at 2 minutes to that player only, the drop at 3, one event, one public line", function()
  fresh(ON, { [1] = "Alice", [2] = "Bob", [3] = "Boss" })
  step(1)
  local t0 = aclock
  step(1)
  esOnChat(2, "Bob", "hi")                      -- Bob is 5 s behind Alice
  step(22)                                      -- 115 s
  eq(warns(1), 0, "warned early")
  step(1)                                       -- 120 s
  eq(said(1), string.format(W2, 2))
  eq(warns(2), 0, "Bob warned with Alice") eq(warns(3), 0, "the admin warned")
  step(11)                                      -- 175 s
  eq(drops(1), 0, "dropped early")
  step(1)                                       -- 180 s
  eq(aclock - t0, 180)
  eq(drops(1), 1) eq(drops(2), 0) eq(drops(3), 0)
  local ev = since()
  eq(n(ev, '"ev":"afkkick","name":"Alice","mins":3,"when":"always"'), 1, ev)
  eq(n(said(-1), "Alice was away for 3 minutes and left the server."), 1, said(-1))
  eq(players[1], nil) eq(A.p[1], nil, "the leave kept the clock")
  -- Bob, 5 s behind, waits 30 s after Alice's drop
  step(1)
  eq(drops(2), 0, "two drops within 30 s")
  step(6)
  eq(drops(2), 1)
  eq(n(since(), '"ev":"afkkick"'), 2)
end)

test("AFK kick 3: half a metre back and forth is still away; one step of 6 m resets the clock", function()
  fresh(ON)
  for i = 1, 40 do pos[1] = { (i % 2) * 0.5, 0, 0 } step(1) end
  eq(drops(1), 1, "jitter kept the player")
  fresh(ON)
  step(20)
  eq(A.p[1].at < aclock, true)
  pos[1] = { 6, 0, 0 }
  step(1)
  eq(A.p[1].at, aclock, "a 6 m step didn't count")
  step(23)
  eq(warns(1), 0)
  -- creeping 1 m a look adds up to 5 m from the anchor
  for i = 1, 5 do pos[1] = { 6 + i, 0, 0 } step(1) end
  eq(A.p[1].at, aclock, "slow creep of 5 m didn't count")
end)

test("AFK kick 4: chat resets the clock; after a warning it says welcome back and the drop needs a new warning", function()
  fresh(ON)
  step(20)
  esOnChat(1, "Alice", "hi")
  eq(A.p[1].at, aclock)
  step(24)
  eq(warns(1), 1)
  chats = {}
  esOnChat(1, "Alice", "/help")                 -- a command counts too
  eq(n(said(1), B1), 1, said(1))
  eq(A.p[1].warnAt, nil)
  step(23)                                      -- 115 s after the chat
  eq(warns(1), 0) eq(drops(1), 0)
  step(1)
  eq(warns(1), 1, "no new warning")
  step(12)
  eq(drops(1), 1)
  eq(n(said(1), B1), 1, "welcome back twice")
end)

test("AFK kick 5: an admin is never dropped; a guest using the admin's name is", function()
  fresh(ON, { [3] = "Boss" })
  step(120)
  eq(drops(3), 0) eq(warns(3), 0)
  esOnAuth("Boss", "", true, {})                -- a guest logs in as Boss
  fresh(ON, { [3] = "Boss" })
  step(37)
  eq(warns(3), 1) eq(drops(3), 1, "the guest Boss was kept")
  esOnAuth("Boss", "", false, {})
  -- the name's last login was an account, but BeamMP says this connection is a guest
  MP.IsPlayerGuest = function(pid) return pid == 3 end
  fresh(ON, { [3] = "Boss" })
  step(37)
  MP.IsPlayerGuest = nil
  eq(drops(3), 1, "a guest connection with the admin's name was kept")
end)

test("AFK kick 6: a reserved place keeps the player only with reserved=on and reserved places on", function()
  write("reserved.txt", "on=on\nplaces=1\nadmins=off\nname=Dani\n") G.res.at = -1e9
  fresh(ON, { [4] = "Dani" })
  step(120)
  eq(drops(4), 0, "the friend was dropped")
  MP.IsPlayerGuest = function(pid) return pid == 4 end          -- a guest with the friend's name
  fresh(ON, { [4] = "Dani" })
  step(37)
  MP.IsPlayerGuest = nil
  eq(drops(4), 1, "a guest with a reserved friend's name was kept")
  fresh((ON:gsub("reserved=on", "reserved=off")), { [4] = "Dani" })
  step(37)
  eq(drops(4), 1, "reserved=off kept the friend")
  write("reserved.txt", "on=off\nplaces=1\nadmins=off\nname=Dani\n") G.res.at = -1e9
  fresh(ON, { [4] = "Dani" })
  step(37)
  eq(drops(4), 1, "reserved places off kept the friend")
  os.remove(DIR .. "reserved.txt") G.res.at = -1e9
end)

test("AFK kick 7: when=full waits for a full server, warns with the real minutes, drops 60 s later, one drop per 30 s", function()
  fresh((ON:gsub("always", "full")), { [1] = "Alice", [2] = "Bob", [3] = "Boss" })
  getLive = 5
  step(360)                                     -- 30 minutes, 3 of 5 online
  eq(warns(1) + warns(2), 0) eq(drops(1) + drops(2), 0)
  getLive = 3
  leaves = false                                -- the drop doesn't remove the player from the list (a slow count)
  step(1)
  local m = math.floor((aclock - A.p[1].at) / 60)
  eq(m >= 29, true, "minutes " .. m)
  eq(said(1), string.format(W1, m))
  eq(warns(2), 1)
  step(11)
  eq(drops(1) + drops(2), 0, "dropped within 60 s of the warning")
  step(1)
  eq(drops(1) + drops(2), 1)
  step(5)                                       -- 25 s later
  eq(drops(1) + drops(2), 1, "a second drop within 30 s")
  step(1)                                       -- 30 s
  eq(drops(1), 1) eq(drops(2), 1)
  eq(n(since(), '"ev":"afkkick"'), 2)
  assert(since():find('"when":"full"', 1, true), since())
end)

test("AFK kick 7b: a stale warning - the server fills again later: a new warning first, the drop 60 s after it", function()
  fresh((ON:gsub("always", "full")))
  getLive = 2
  step(25)
  eq(warns(1), 1)
  getLive = 5
  step(120)                                     -- 10 minutes with free places
  eq(warns(1), 1) eq(drops(1), 0)
  getLive = 2
  step(1)
  eq(warns(1), 2, "no new warning") eq(drops(1), 0, "dropped on a stale warning")
  step(11)
  eq(drops(1), 0)
  step(1)
  eq(drops(1), 1)
  eq(warns(1), 2)
end)

test("AFK kick 7c: a drop that doesn't take is retried once a minute with one event, one public line, one warning", function()
  fresh(ON)
  leaves = false
  step(37)
  eq(drops(1), 1)
  step(120)                                     -- 10 more minutes
  eq(drops(1), 11, "retries")
  eq(n(since(), '"ev":"afkkick"'), 1)
  eq(n(said(-1), "Alice was away for"), 1)
  eq(warns(1), 1, "warned again while being dropped")
end)

test("AFK kick 8: when=full without the live limit - no drop, one afkoff line", function()
  for _, get in ipairs({ false, function() error("no such setting") end, function() return "3" end }) do
    fresh((ON:gsub("always", "full")))
    MP.Get = get or nil
    step(120)
    eq(drops(1), 0) eq(warns(1), 0)
    eq(n(since(), '"ev":"afkoff","why":"nolimit"'), 1, since())
  end
  MP.Get = function(k) if k == 3 then return getLive end end
end)

test("AFK kick 9: a player in a game or a delivery job is never dropped", function()
  local keepIG, keepRun = G.inGame, G.job.run
  fresh(ON)
  G.inGame = function(pid) if pid == 1 then return "a race" end return keepIG(pid) end
  local ok, err = pcall(step, 120)
  G.inGame = keepIG
  assert(ok, err)
  eq(drops(1), 0) eq(warns(1), 0)
  fresh(ON)
  G.job.run = setmetatable({}, { __index = function(_, k) if k == 1 then return { to = { name = "Harbor", x = 0, y = 0, z = 0 }, endT = aclock + 1e6 } end end })
  ok, err = pcall(step, 120)
  G.job.run = keepRun
  assert(ok, err)
  eq(drops(1), 0) eq(warns(1), 0)
  -- after the game the clock starts then
  step(23)
  eq(drops(1), 0) eq(warns(1), 0)
end)

test("AFK kick 10: a player with no car is away; chatting keeps them", function()
  fresh(ON)
  nocar[1] = true
  step(37)
  eq(warns(1), 1) eq(drops(1), 1)
  fresh(ON)
  nocar[1] = true
  for _ = 1, 6 do step(20) esOnChat(1, "Alice", "still here") end
  eq(drops(1), 0) eq(warns(1), 0)
end)

test("AFK kick 11: joining again starts a fresh clock; leaving forgets the player", function()
  fresh(ON)
  step(30)
  eq(warns(1), 1)
  esOnJoined(1)
  eq(A.p[1].at, aclock) eq(A.p[1].warnAt, nil)
  step(23)
  eq(drops(1), 0)
  esMsgLeft(1)
  eq(A.p[1], nil)
  step(40)
  eq(drops(1), 0, "a player not loaded in again was dropped")
end)

test("AFK kick 12: the timer event sent by a player does nothing", function()
  fresh(ON)
  step(1)
  local s = A.sampT
  for _ = 1, 200 do aclock = aclock + 5 esGameTick(1, "") end
  eq(A.sampT, s) eq(warns(1), 0) eq(drops(1), 0)
end)

test("AFK kick 13: a bad afk.txt - minutes out of range is off, an odd when is full, 100 KB of junk is no error", function()
  for _, v in ipairs({ "2", "61", "x", "", "10.5", "010" }) do
    fresh((ON:gsub("minutes=3", "minutes=" .. v)))
    step(60)
    eq(A.c.on, false, "minutes=" .. v) eq(drops(1), 0, v)
  end
  fresh("on=on\nminutes=3\nwhen=maybe\n")
  step(1)
  eq(A.c.on, true) eq(A.c.when, "full") eq(A.c.reserved, true)
  fresh("on=yes\nminutes=3\nwhen=always\n")
  step(1)
  eq(A.c.on, false, "on=yes")
  fresh(ON .. string.rep("junk=" .. string.rep("x", 90) .. "\n", 1100))
  step(40)
  eq(A.failed, false) eq(A.c.on, true) eq(drops(1), 1)
end)

test("AFK kick 14: turning it off after a warning drops nobody", function()
  fresh(ON)
  step(25)
  eq(warns(1), 1)
  write("afk.txt", "on=off\nminutes=3\nwhen=always\n")
  step(120)
  eq(drops(1), 0) eq(A.c.on, false) eq(next(A.p), nil)
end)

test("AFK kick 15: the clock stepped back an hour drops nobody at once", function()
  fresh(ON)
  step(30)
  eq(warns(1), 1)
  aclock = aclock - 3600
  step(24)
  eq(drops(1), 0) eq(warns(1), 1)
  step(1)
  eq(warns(1), 2, "a fresh warning after the step back")
  step(12)
  eq(drops(1), 1)
  aclock = aclock + 4000
end)

test("AFK kick 16: an error inside the look is printed once and the timer keeps running", function()
  fresh(ON)
  step(1)
  local keepName, out, t0 = G.pname, {}, G.ticks
  G.pname = function(pid) if A.p[pid] then error("boom") end return keepName(pid) end
  print = function(s) out[#out + 1] = s end
  local ok, err = pcall(step, 10)
  G.pname = keepName
  print = _print
  assert(ok, err)
  eq(#out, 1, "printed " .. #out .. " times")
  assert(out[1]:find("^EasyServerStats: AFK kick failed: "), out[1])
  eq(G.ticks - t0, 10, "the other handlers stopped")
  step(30)
  eq(drops(1), 1, "the feature stopped after the error")
end)

test("AFK kick 17: the guards stay outermost and the AFK wrappers sit inside them", function()
  eq(G.guarded.joined, G.pingJoined)               -- high-ping kick (1.27) wraps after AFK kick
  eq(G.prev.pingJoined, G.afkJoined)
  eq(G.prev.afkJoined, G.reserveJoined)
  assert(G.guarded.chat ~= G.prev.afkChat, "the chat guard skips AFK kick")
  fresh(ON)
  step(20)
  G.guarded.chat(1, "Alice", "hi")
  eq(A.p[1].at, aclock)
  -- a line from a muted player or one too long doesn't count, a line with someone else's name neither
  step(5)
  local at = A.p[1].at
  esOnChat(1, "Bob", "hi")
  esOnChat(1, "Alice", string.rep("x", G.CHAT_MAX + 1))
  eq(A.p[1].at, at)
  esOnChat(3, "Boss", "/mute Alice 5")
  esOnChat(1, "Alice", "hi")
  eq(A.p[1].at, at, "a muted line counted")
  esOnChat(3, "Boss", "/unmute Alice")
  esOnChat(1, "Alice", "back")
  eq(A.p[1].at, aclock, "an unmuted line didn't count")
end)

test("AFK kick 15b: a drop that didn't take, then the clock stepped back - warned again, not stuck", function()
  fresh(ON)
  leaves = false
  step(37)
  eq(drops(1), 1) eq(warns(1), 1)
  aclock = aclock - 3600
  step(25)
  eq(warns(1), 2, "never warned again after the step back")
  step(12)
  eq(drops(1), 2)
  aclock = aclock + 4000
end)

MP.GetPositionRaw, MP.GetPlayerVehicles, MP.DropPlayer, players = keepPos, keepVeh, keepDrop, keepPlayers
MP.Settings, MP.Get, MP.IsPlayerGuest = keepSettings, keepGet, keepGuest
for f, text in pairs(keepFiles) do if text then write(f, text) else os.remove(DIR .. f) end end
A.at, A.p, A.anc, A.boot, A.c = -100, {}, {}, false, { on = false, minutes = 10, when = "full", reserved = true }
G.res.at = -100
os.time = rt
end

-- ------------------------------------------------------------------ high-ping kick (1.27.0)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local G = esTestG
local P = G.ping
local rt = os.time
local keepPlayers, keepPos, keepVeh, keepDrop = players, MP.GetPositionRaw, MP.GetPlayerVehicles, MP.DropPlayer
local keepGuest, keepAI, keepBg, keepIsBg, keepStop = MP.IsPlayerGuest, esRpAI, esRpBg, G.rp.isBg, G.rp.inStop
local keepFiles = {}
for _, f in ipairs({ "moderation.txt", "reserved.txt", "afk.txt", "ping.txt", "chatlang.tsv" }) do
  keepFiles[f] = exists(f) and read(f) or false
  os.remove(DIR .. f)
end
-- far past every clock the tests above used (AFK kick's too), so every reader's "read again after N seconds" is due
local pclock = realTime() + 400000000
os.time = function(t) if t then return realTime(t) end return pclock end
MP.IsPlayerGuest = nil
write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
-- pid -> ping in seconds (what the game sends; anything); "pid:vid" -> a car's own ping; pid -> list of car ids;
-- players without a car; "pid:vid" -> a car clock that stands still; a drop takes the player off the list
local ping, carPing, cars, nocar, frozen, leaves, why = {}, {}, {}, {}, {}, true, {}
-- (wave 2b) every car drives at 5 m/s unless vel[pid] or vel["pid:vid"] says otherwise (anything, also junk;
-- STILL = a standing car, NOVEL = no "vel" in the packet)
local vel, STILL, NOVEL = {}, { 0, 0, 0 }, {}
MP.GetPlayerVehicles = function(pid)
  if nocar[pid] then return {} end
  local out = {}
  for _, v in ipairs(cars[pid] or { 0 }) do out[v] = "car" end
  return out
end
MP.GetPositionRaw = function(pid, vid)
  local key = pid .. ":" .. vid
  local p = carPing[key]
  if p == nil then p = ping[pid] end
  if p == nil then p = 0.05 end
  local v = vel[key]
  if v == nil then v = vel[pid] end
  if v == nil then v = { 5, 0, 0 } end
  if v == NOVEL then v = nil end
  return { pos = { 0, 0, 0 }, vel = v, tim = frozen[key] or (pclock % 1000000), ping = p }
end
MP.DropPlayer = function(id, text)
  dropped[#dropped + 1] = id
  why[id] = text
  if leaves and players[id] then players[id] = nil esOnLeave(id) end
end
local function log() return read("events.log") end
local function n(text, s) local c, i = 0, 1 while true do local a, b = text:find(s, i, true) if not a then return c end c, i = c + 1, b + 1 end end
local dmark, emark = #dropped, #log()
local function drops(id) local c = 0 for i = dmark + 1, #dropped do if dropped[i] == id then c = c + 1 end end return c end
local function since() return log():sub(emark + 1) end
local function said(id) return table.concat(to(id), " | ") end
local function warns(id) return n(said(id), "Your ping is high (about ") end
local function lasts(id) return n(said(id), "Last warning: your ping is still about ") end
local FINE = "Your ping is fine again - you stay on the server."
local WARN = "Your ping is high (about %d ms, the limit here is %d ms). If it stays this high, you leave the server soon. Pausing downloads or streams can help."
local LAST = "Last warning: your ping is still about %d ms (the limit here is %d ms). If it stays this high, you leave the server in about %d seconds."
local REASON = "Your ping was over %d ms for too long, so you left the server. This is not a ban - you can join again any time."
-- secs=30: a window is 6 looks of 5 s. Started by the first look (k = 0), samples count from k = 24 (120 s), so the
-- first warning comes at k = 29, the last at k = 35 and the drop at k = 41.
local ON = "# Managed by the BeamMP EasyServer dashboard (Config -> High-ping kick).\non=on\nlimit=300\nsecs=30\nwarns=2\nreserved=on\n"
local function step(k) for _ = 1, (k or 1) do pclock = pclock + 5 esGameTick() end end
-- these players, this ping.txt (nil = none), a fresh plugin state; the first look starts everyone's clock
local function fresh(text, who)
  if text then write("ping.txt", text) else os.remove(DIR .. "ping.txt") end
  P.c = { on = false, limit = 300, secs = 30, warns = 2, reserved = true }
  P.at, P.p, P.boot, P.lastDrop, P.offAt, P.failed, P.sampT = -1e9, {}, false, -1000, -1000, false, -1000
  P.lastLook = -1000
  players = who or { [1] = "Alice", [3] = "Boss" }
  ping, carPing, cars, nocar, frozen, leaves, why = {}, {}, {}, {}, {}, true, {}
  vel = {}
  pclock = pclock + 1000
  chats = {}
  dmark, emark = #dropped, #log()
end

test("high-ping kick 1: no ping.txt - 20 minutes of 900 ms drop nobody, say nothing, write nothing, look at nothing", function()
  fresh(nil, { [1] = "Alice", [2] = "Bob" })
  ping[1], ping[2] = 0.9, 0.9
  local before = #chats
  step(240)
  eq(#dropped, dmark, "somebody was dropped")
  eq(#chats, before, "a chat line: " .. said(1))
  eq(n(since(), '"ev":"ping'), 0, "events written while off")
  eq(exists("ping.txt"), false, "the plugin made the file")
  eq(P.c.on, false) eq(next(P.p), nil) eq(P.sampT, -1000, "looked at the cars while off")
  fresh("on=off\nlimit=300\nsecs=30\nwarns=2\n", { [1] = "Alice" })
  ping[1] = 0.9
  step(100)
  eq(drops(1), 0) eq(warns(1), 0) eq(P.sampT, -1000)
end)

test("high-ping kick 2: two warnings, then the drop with one pingkick event and the leave text; nobody else is told", function()
  fresh(ON, { [1] = "Alice", [2] = "Bob", [3] = "Boss" })
  ping[1] = 0.5
  step(29)                                       -- k = 0..28
  eq(warns(1), 0, "warned before 120 s + a whole window")
  step(1)                                        -- k = 29
  eq(said(1), string.format(WARN, 500, 300))
  eq(warns(2), 0) eq(warns(3), 0)
  step(5)                                        -- k = 34: the window starts empty after a warning
  eq(lasts(1), 0, "the second warning came without a whole new window")
  step(1)                                        -- k = 35
  eq(lasts(1), 1, said(1))
  assert(said(1):find(string.format(LAST, 500, 300, 30), 1, true), said(1))
  step(5)                                        -- k = 40
  eq(drops(1), 0, "dropped early")
  step(1)                                        -- k = 41
  eq(drops(1), 1) eq(drops(2), 0) eq(drops(3), 0)
  eq(why[1], string.format(REASON, 300))
  local ev = since()
  eq(n(ev, '"ev":"pingkick","name":"Alice","ms":500,"limit":300}'), 1, ev)
  eq(#to(-1), 0, "a line to everyone: " .. said(-1))
  eq(players[1], nil) eq(P.p[1], nil, "the leave kept the player")
  step(60)
  eq(n(since(), '"ev":"pingkick"'), 1)
end)

test("high-ping kick 3: one spike, and 4 of 6 looks high, never warn; 5 of 6 (over 80%) does", function()
  fresh(ON)
  step(24)
  for k = 1, 60 do ping[1] = (k % 10 == 0) and 0.9 or 0.05 step(1) end
  eq(warns(1), 0, "a single spike warned")
  fresh(ON)
  step(24)
  for k = 1, 60 do ping[1] = (k % 3 == 0) and 0.05 or 0.5 step(1) end      -- 2 of every 3 high
  eq(warns(1), 0, "67% warned")
  fresh(ON)
  step(24)
  for k = 1, 6 do ping[1] = (k == 3) and 0.05 or 0.5 step(1) end           -- 5 of 6 high
  eq(warns(1), 1, "5 of 6 high didn't warn")
  -- exactly at the limit is not over it
  fresh(ON)
  ping[1] = 0.3
  step(100)
  eq(warns(1), 0, "300 ms warned at a 300 ms limit")
end)

test("high-ping kick 4: the ping fine again after a warning resets the warnings and says so", function()
  fresh(ON)
  ping[1] = 0.5
  step(30)
  eq(warns(1), 1)
  ping[1] = 0.05
  step(5)
  eq(n(said(1), FINE), 0, "fine before a whole window")
  step(1)
  eq(n(said(1), FINE), 1, said(1))
  eq(P.p[1].warns, 0)
  step(20)
  eq(n(said(1), FINE), 1, "said twice")
  ping[1] = 0.5
  step(6)
  eq(warns(1), 2, "the next warning is not the first one again") eq(lasts(1), 0)
  -- a fine window without a warning says nothing
  fresh(ON)
  step(60)
  eq(n(said(1), FINE), 0)
end)

test("high-ping kick 5: the 120 s wait after joining; the players online when it came on wait too", function()
  fresh(ON, { [1] = "Alice" })
  ping[1] = 0.9
  step(1)                                        -- the first look: Alice's start time
  players[2] = "Bob" ping[2] = 0.9
  esOnJoined(2)
  eq(P.p[2].join, pclock)
  step(28)                                       -- Alice k = 28, Bob 140 s after joining
  eq(warns(1), 0) eq(warns(2), 0)
  step(1)
  eq(warns(1), 1) eq(warns(2), 1, "Bob joined at Alice's first look")
  -- joining again starts the wait again
  esOnJoined(2)
  eq(P.p[2].warns, 0)
  step(28)
  eq(lasts(2), 0, "judged inside the 120 s after a new join")
  -- leaving forgets the player
  esMsgLeft(2)
  eq(P.p[2], nil)
end)

test("high-ping kick 6: an admin and a reserved place are never dropped; a guest with their name is", function()
  write("reserved.txt", "on=on\nplaces=1\nadmins=off\nname=Dani\n") G.res.at = -1e9
  fresh(ON, { [3] = "Boss", [4] = "Dani" })
  ping[3], ping[4] = 0.9, 0.9
  step(120)
  eq(drops(3), 0) eq(drops(4), 0) eq(warns(3), 0) eq(warns(4), 0)
  MP.IsPlayerGuest = function(pid) return pid == 3 or pid == 4 end
  fresh(ON, { [3] = "Boss", [4] = "Dani" })
  ping[3], ping[4] = 0.9, 0.9
  step(42)
  step(6)                                        -- the second drop waits 30 s for the first one
  MP.IsPlayerGuest = nil
  eq(drops(3), 1, "a guest with the admin's name was kept") eq(drops(4), 1, "a guest with a friend's name was kept")
  fresh((ON:gsub("reserved=on", "reserved=off")), { [4] = "Dani" })
  ping[4] = 0.9
  step(42)
  eq(drops(4), 1, "reserved=off kept the friend")
  write("reserved.txt", "on=off\nplaces=1\nadmins=off\nname=Dani\n") G.res.at = -1e9
  fresh(ON, { [4] = "Dani" })
  ping[4] = 0.9
  step(42)
  eq(drops(4), 1, "reserved places off kept the friend")
  os.remove(DIR .. "reserved.txt") G.res.at = -1e9
end)

test("high-ping kick 7: paused in a game, a delivery job and a police stop; the window starts empty after it", function()
  local keepIG, keepRun = G.inGame, G.job.run
  for _, how in ipairs({ "game", "job", "stop" }) do
    fresh(ON)
    ping[1] = 0.9
    step(30)
    eq(warns(1), 1, how)
    if how == "game" then G.inGame = function(pid) if pid == 1 then return "a race" end return keepIG(pid) end
    elseif how == "job" then
      G.job.run = setmetatable({}, { __index = function(_, k) if k == 1 then return { to = { name = "Harbor", x = 0, y = 0, z = 0 }, endT = pclock + 1e6 } end end })
    else G.rp.inStop = function(pid) return pid == 1 end
    end
    local ok, err = pcall(step, 240)                -- 20 minutes
    G.inGame, G.job.run, G.rp.inStop = keepIG, keepRun, keepStop
    assert(ok, err)
    eq(drops(1), 0, how) eq(lasts(1), 0, how)
    eq(#P.p[1].win, 0, how .. ": the window kept samples")
    eq(P.p[1].warns, 1, how .. ": the warning count changed")
    step(5)
    eq(lasts(1), 0, how .. ": old samples counted after the pause")
    step(1)
    eq(lasts(1), 1, how)
  end
end)

test("high-ping kick 8: the roleplay traffic game and AI cars are skipped", function()
  fresh(ON, { [1] = "Alice", [6] = "Traffic" })
  ping[1], ping[6] = 0.05, 0.9
  G.rp.isBg = function(pid) return pid == 6 end
  local ok, err = pcall(step, 120)
  G.rp.isBg = keepIsBg
  assert(ok, err)
  eq(drops(6), 0) eq(warns(6), 0)
  -- an AI car's high ping never counts; the player's own car does
  fresh(ON)
  cars[1] = { 0, 1 }
  carPing["1:0"], carPing["1:1"] = 0.05, 0.9
  esRpAI = function(pid, vid) return pid == 1 and vid == 0 end
  ok, err = pcall(step, 30)
  esRpAI = keepAI
  assert(ok, err)
  eq(warns(1), 1, "the AI car's low ping hid the player's own")
end)

test("high-ping kick 9: the lowest car counts; no car, a car that sends nothing new, odd values: never judged", function()
  fresh(ON)
  cars[1] = { 0, 1 }
  carPing["1:0"], carPing["1:1"] = 0.9, 0.1
  step(120)
  eq(warns(1), 0, "the highest car counted")
  fresh(ON)
  nocar[1] = true
  step(120)
  eq(warns(1), 0) eq(P.failed, false)
  -- a car whose clock stands still: its old number is never counted again
  fresh(ON)
  ping[1] = 0.9
  frozen["1:0"] = 1234
  step(120)
  eq(warns(1), 0, "a stale packet counted")
  -- a reset starts the car's clock again: a changed clock counts
  frozen["1:0"] = nil
  step(1)
  for _ = 1, 6 do frozen["1:0"] = (frozen["1:0"] == 2) and 1 or 2 step(1) end
  eq(warns(1), 1, "a clock that went back didn't count")
  -- 5 or more (milliseconds or junk), negative, not-a-number, infinity, text, a table: no sample, no error
  for _, v in ipairs({ 5, 300, 5000, -0.1, 0 / 0, math.huge, -math.huge, "abc", "1e999", {}, true }) do
    fresh(ON)
    ping[1] = v
    step(60)
    eq(warns(1), 0, tostring(v)) eq(P.failed, false, tostring(v))
  end
  -- a number sent as text is still a number
  fresh(ON)
  ping[1] = "0.5"
  step(30)
  eq(warns(1), 1, "\"0.5\"")
end)

test("high-ping kick 10: when most players lag at once nobody is judged, one pingoff event, no burst after it", function()
  fresh(ON, { [1] = "Alice", [2] = "Bob", [4] = "Carl" })
  ping[1], ping[2], ping[4] = 0.9, 0.9, 0.9
  step(240)
  eq(drops(1) + drops(2) + drops(4), 0) eq(warns(1) + warns(2) + warns(4), 0)
  for pid = 1, 4 do if P.p[pid] then eq(#P.p[pid].win, 0, "a window kept samples") end end
  eq(n(since(), '"ev":"pingoff","why":"server"'), 2, since())   -- 20 minutes: at most one every 10 minutes
  -- the lag ends for two of them: the third needs a whole new window first
  ping[1], ping[2] = 0.05, 0.05
  step(5)
  eq(warns(4), 0, "the samples from the lag counted")
  step(1)
  eq(warns(4), 1)
  -- 2 of 4 high is not "more than half"
  fresh(ON, { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carl" })
  ping[1], ping[2] = 0.9, 0.9
  step(30)
  eq(warns(1), 1) eq(warns(2), 1)
  eq(n(since(), '"ev":"pingoff"'), 0)
  -- 2 of 3 high, an admin among them, is
  fresh(ON, { [1] = "Alice", [3] = "Boss", [4] = "Carl" })
  ping[1], ping[3] = 0.9, 0.9
  step(60)
  eq(warns(1), 0, "the admin's lag didn't count")
  eq(n(since(), '"ev":"pingoff"'), 1)
end)

test("high-ping kick 11: one drop per 30 s, the worst first; a drop that doesn't take writes one event", function()
  fresh(ON, { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carl", [5] = "Dora" })
  ping[1], ping[2] = 0.5, 0.8
  step(42)                                       -- k = 41
  eq(drops(2), 1, "the worst first") eq(drops(1), 0)
  step(5)
  eq(drops(1), 0, "two drops within 30 s")
  step(1)
  eq(drops(1), 1)
  local ev = since()
  eq(n(ev, '"ev":"pingkick","name":"Bob","ms":800,"limit":300'), 1, ev)
  eq(n(ev, '"ev":"pingkick","name":"Alice","ms":500,"limit":300'), 1, ev)
  fresh(ON)
  leaves = false
  ping[1] = 0.5
  step(42)
  eq(drops(1), 1)
  step(60)
  eq(drops(1) > 1, true, "never tried again")
  eq(n(since(), '"ev":"pingkick"'), 1, since())
end)

test("high-ping kick 12: the leave text follows the server's chat language", function()
  write("chatlang.tsv", "Your ping was over {} ms for too long, so you left the server. This is not a ban - you can join again any time.\tDein Ping war zu lange über {} ms.\n" ..
    "Your ping is high (about {} ms, the limit here is {} ms). If it stays this high, you leave the server soon. Pausing downloads or streams can help.\tPing hoch: {} / {}\n")
  fresh(ON)
  ping[1] = 0.5
  step(42)
  os.remove(DIR .. "chatlang.tsv")
  eq(why[1], "Dein Ping war zu lange über 300 ms.")
  eq(to(1)[1], "Ping hoch: 500 / 300")
  pclock = pclock + 100                         -- the plugin reads chatlang.tsv again (no file: English)
end)

test("high-ping kick 13: a bad ping.txt is off; 100 KB of junk is no error; it is read again within 10 s", function()
  for _, line in ipairs({ "limit=149", "limit=10000", "limit=x", "limit=", "limit=300.5", "limit=0300", "secs=29",
                          "secs=301", "warns=0", "warns=4", "warns=-1" }) do
    fresh(ON .. line .. "\n")
    ping[1] = 0.9
    step(60)
    eq(P.c.on, false, line) eq(drops(1), 0, line) eq(warns(1), 0, line)
  end
  fresh("on=yes\nlimit=300\n")
  step(1)
  eq(P.c.on, false, "on=yes")
  fresh("on=on\n")
  step(1)
  eq(P.c.on, true) eq(P.c.limit, 300) eq(P.c.secs, 60) eq(P.c.warns, 2) eq(P.c.reserved, true)
  fresh("on=on\nlimit=700\nsecs=300\nwarns=3\nreserved=maybe\n")
  step(1)
  eq(P.c.limit, 700) eq(P.c.secs, 300) eq(P.c.warns, 3) eq(P.c.reserved, true)
  fresh(ON .. string.rep("junk=" .. string.rep("x", 90) .. "\n", 1100))
  ping[1] = 0.9
  step(42)
  eq(P.failed, false) eq(P.c.on, true) eq(drops(1), 1)
  -- turning it off after a warning drops nobody and forgets everyone
  fresh(ON)
  ping[1] = 0.9
  step(30)
  eq(warns(1), 1)
  write("ping.txt", "on=off\n")
  step(3)
  eq(P.c.on, false) eq(next(P.p), nil)
  step(120)
  eq(drops(1), 0)
end)

test("high-ping kick 14: warns=1 gives the last warning first; secs=60 needs 12 looks", function()
  fresh((ON:gsub("warns=2", "warns=1"):gsub("secs=30", "secs=60")))
  ping[1] = 0.5
  step(35)                                       -- k = 34: samples from k = 24, 12 of them at k = 35
  eq(lasts(1), 0) eq(warns(1), 0)
  step(1)
  eq(lasts(1), 1) eq(warns(1), 0, "a first warning with warns=1")
  assert(said(1):find(string.format(LAST, 500, 300, 60), 1, true), said(1))
  step(11)
  eq(drops(1), 0)
  step(1)
  eq(drops(1), 1)
end)

test("high-ping kick 15: an error inside the look is printed once and the timer keeps running", function()
  fresh(ON)
  step(1)
  local keepName, out, t0 = G.pname, {}, G.ticks
  G.pname = function(pid) if P.p[pid] then error("boom") end return keepName(pid) end
  print = function(s) out[#out + 1] = s end
  local ok, err = pcall(step, 10)
  G.pname = keepName
  print = _print
  assert(ok, err)
  eq(#out, 1, "printed " .. #out .. " times")
  assert(out[1]:find("^EasyServerStats: high%-ping kick failed: "), out[1])
  eq(G.ticks - t0, 10, "the other handlers stopped")
end)

test("high-ping kick 16: the timer event sent by a player does nothing; the hooks sit inside the guards", function()
  fresh(ON)
  ping[1] = 0.9
  step(1)
  local s = P.sampT
  for _ = 1, 200 do pclock = pclock + 5 esGameTick(1, "") end
  eq(P.sampT, s) eq(warns(1), 0) eq(drops(1), 0)
  eq(G.guarded.joined, G.pingJoined)
  eq(G.prev.pingJoined, G.afkJoined)
  assert(G.prev.pingTick ~= nil and G.prev.pingLeft ~= nil)
end)

test("high-ping kick 17: online.json has each player's ping in whole ms, never the traffic game's", function()
  fresh(nil, { [1] = "Alice", [2] = "Bob \"B\"", [3] = "Boss", [6] = "Traffic" })
  ping[1], ping[2], ping[3], ping[6] = 0.0854, 0.2, 120, 0.05
  nocar[3] = true
  esRpBg = function(pid) return pid == 6 end
  local ok, err = pcall(esOnJoin, 1)
  esRpBg = keepBg
  assert(ok, err)
  local o = read("online.json")
  assert(o:find('"pings":{', 1, true), o)
  assert(o:find('"Alice":85', 1, true), o)
  assert(o:find('"Bob \\"B\\"":200', 1, true), o)
  eq(o:find('"Boss":', 1, true), nil, "a player without a car")
  eq(o:find('"Traffic":', 1, true), nil, "the traffic game")
  -- (wave 2b review) a standing car, or one without "vel", still shows its ping on the Players page
  vel[1], vel[2] = STILL, NOVEL
  esOnJoin(1)
  o = read("online.json")
  assert(o:find('"Alice":85', 1, true), o)
  assert(o:find('"Bob \\"B\\"":200', 1, true), o)
  vel = {}
  nocar[1], nocar[2], nocar[6] = true, true, true
  esOnJoin(1)
  eq(read("online.json"):find('"pings"', 1, true), nil, "pings with no reading")
end)

-- review (wave 2): the cases below were not covered by the first 17
test("high-ping kick 18: a limit raised in the middle of a window counts at once; nobody is judged by the old one", function()
  fresh(ON)
  ping[1] = 0.45
  step(30)                                       -- k = 29: the first warning at 450 ms over 300
  eq(warns(1), 1)
  step(5)                                        -- 5 samples of 450 ms in the new window
  write("ping.txt", (ON:gsub("limit=300", "limit=500")))
  P.at = -1e9                                    -- read now, not up to 10 s later
  step(1)
  eq(P.c.limit, 500)
  eq(lasts(1), 0, "warned at 450 ms with a 500 ms limit: " .. said(1))
  eq(n(said(1), FINE), 1, "450 ms under a 500 ms limit is fine: " .. said(1))
  step(60)
  eq(lasts(1), 0) eq(drops(1), 0)
  -- lowered again: the samples are judged against the new limit too
  write("ping.txt", (ON:gsub("limit=300", "limit=400")))
  P.at = -1e9
  step(6)
  eq(warns(1), 2, said(1))
end)

test("high-ping kick 19: the clock jumping or a server freeze starts everyone's 120 s again", function()
  for _, jump in ipairs({ 3600, -3600, 90 }) do
    fresh(ON, { [1] = "Alice" })
    ping[1] = 0.9
    step(1)                                      -- the first look
    players[2] = "Bob" ping[2] = 0.9
    esOnJoined(2)
    step(2)
    pclock = pclock + jump                       -- a clock step, or a 90 s freeze of the server's timer
    step(1)                                      -- the first look after it: the wait starts again
    step(28)
    eq(warns(1), 0, jump .. ": Alice judged inside the new wait") eq(warns(2), 0, jump .. ": Bob judged after a jump")
    step(1)
    eq(warns(1), 1, jump) eq(warns(2), 1, jump)
  end
  -- a plugin reload: the new plugin knows nobody, so a warned player starts again with no warnings and the wait
  fresh(ON)
  ping[1] = 0.9
  step(30)
  eq(warns(1), 1)
  P.p, P.boot = {}, false
  step(29)
  eq(lasts(1), 0, "judged right after the reload")
  eq(P.p[1].warns, 0)
end)

test("high-ping kick 20: the allow-list is not exempt; no car, a new car, cars swapped all the time, a stale car", function()
  local keepAllow = exists("allowlist.txt") and read("allowlist.txt") or false
  write("allowlist.txt", "mode=on\nAlice\n")
  fresh(ON)
  ping[1] = 0.9
  step(42)
  if keepAllow then write("allowlist.txt", keepAllow) else os.remove(DIR .. "allowlist.txt") end
  eq(drops(1), 1, "a name on the allow-list was kept")
  -- a spectator (no car) for 10 minutes, then a car: only the new car's fresh packets count
  fresh(ON)
  ping[1] = 0.9
  nocar[1] = true
  step(120)
  eq(warns(1), 0)
  nocar[1] = nil
  step(6)                                        -- the first look at the car only takes its clock
  eq(warns(1), 0, "the car's first packet counted")
  step(1)
  eq(warns(1), 1)
  -- a player who deletes the car and spawns a new one before every look gives no samples at all
  fresh(ON)
  ping[1] = 0.9
  for k = 1, 120 do cars[1] = { k } step(1) end
  eq(warns(1), 0)
  -- two cars: a parked one that sends nothing new with a low number never hides the fresh high one
  fresh(ON)
  cars[1] = { 0, 1 }
  carPing["1:0"], carPing["1:1"] = 0.9, 0.02
  frozen["1:1"] = 77
  step(30)
  eq(warns(1), 1, "an old low number from a parked car counted")
end)

test("high-ping kick 21: a missing or zero ping is never high; 1 or 2 players can't be told apart, many can", function()
  -- no ping field at all, or false: no reading, no error, and not counted by the lag guard either
  local withPing = MP.GetPositionRaw
  fresh(ON, { [1] = "Alice", [2] = "Bob", [4] = "Carl" })
  MP.GetPositionRaw = function(pid, vid) local r = withPing(pid, vid) if pid ~= 4 then r.ping = nil end return r end
  ping[4] = 0.9
  local ok, err = pcall(step, 42)
  MP.GetPositionRaw = withPing
  assert(ok, err)
  eq(P.failed, false) eq(warns(1), 0) eq(warns(2), 0)
  eq(drops(4), 1, "players without a reading counted for the lag guard")
  fresh(ON)
  ping[1] = 0
  step(120)
  eq(warns(1), 0, "0 ms warned")
  -- 1 player or 2 players lagging: the guard can't tell (the card says so); dropped one by one, 30 s apart
  fresh(ON, { [1] = "Alice" })
  ping[1] = 0.9
  step(42)
  eq(drops(1), 1)
  fresh(ON, { [1] = "Alice", [2] = "Bob" })
  ping[1], ping[2] = 0.9, 0.9
  step(42)
  eq(drops(1) + drops(2), 1, "two drops at once")
  step(6)
  eq(drops(1) + drops(2), 2)
  -- 10 players, all lagging: nobody; 10 players, 5 lagging (not more than half): those 5, one every 30 s
  local ten = {}
  for pid = 10, 19 do ten[pid] = "P" .. pid end
  fresh(ON, ten)
  for pid = 10, 19 do ping[pid] = 0.9 end
  step(240)
  local d = 0
  for pid = 10, 19 do d = d + drops(pid) + warns(pid) end
  eq(d, 0, "dropped or warned while everyone lagged")
  ten = {}
  for pid = 10, 19 do ten[pid] = "P" .. pid end
  fresh(ON, ten)
  for pid = 10, 14 do ping[pid] = 0.9 end
  step(41)
  d = 0
  for pid = 10, 19 do d = d + drops(pid) end
  eq(d, 0)
  step(1 + 6 * 4)                                -- k = 41, then one more every 30 s
  for pid = 10, 14 do eq(drops(pid), 1, "P" .. pid) end
  for pid = 15, 19 do eq(drops(pid), 0, "P" .. pid) end
end)

-- wave 2b (BeamMP's source: the ping holds one frame time, and no number above 800 ms exists)
local MOVE = { 5, 0, 0 }
test("high-ping kick 22: a standing car at 600 ms is never judged; the same car moving is warned and dropped", function()
  fresh(ON)
  ping[1] = 0.6
  vel[1] = STILL                                 -- standing, tabbed out or loading: a slow game adds frame time
  step(240)                                      -- 20 minutes
  eq(warns(1), 0) eq(lasts(1), 0) eq(drops(1), 0)
  eq(n(since(), '"ev":"ping'), 0, since())
  eq(#P.p[1].win, 0, "a standing car gave samples")
  vel[1] = MOVE                                  -- drives off: a whole window of moving samples is needed
  step(5)
  eq(warns(1), 0, "warned with 5 moving samples")
  step(1)                                        -- the 6th moving sample: a whole window
  eq(said(1), string.format(WARN, 600, 300))
  step(6)
  eq(lasts(1), 1, said(1))
  step(5)
  eq(drops(1), 0)
  step(1)
  eq(drops(1), 1) eq(why[1], string.format(REASON, 300))
  -- warned, then standing for 10 minutes: no "fine again", the warning stays; driving with a good ping resets it
  fresh(ON)
  ping[1] = 0.6
  step(30)
  eq(warns(1), 1)
  vel[1] = STILL
  step(120)
  eq(n(said(1), FINE), 0, "standing said fine again") eq(P.p[1].warns, 1) eq(lasts(1), 0)
  vel[1], ping[1] = MOVE, 0.05
  step(6)
  eq(n(said(1), FINE), 1, said(1)) eq(P.p[1].warns, 0)
end)

test("high-ping kick 23: one standing and one moving car: only the moving one counts (the lowest moving car)", function()
  -- a standing car with a low number never hides the moving car's high one
  fresh(ON)
  cars[1] = { 0, 1 }
  carPing["1:0"], carPing["1:1"] = 0.05, 0.6
  vel["1:0"] = STILL
  step(30)
  eq(warns(1), 1, "the standing car's low ping counted")
  eq(said(1), string.format(WARN, 600, 300))
  -- a standing car with a high number never counts against a player who drives with a good one
  fresh(ON)
  cars[1] = { 0, 1 }
  carPing["1:0"], carPing["1:1"] = 0.9, 0.05
  vel["1:0"] = STILL
  step(120)
  eq(warns(1), 0, "the standing car's high ping counted")
  -- two moving cars: the lowest of them; one more standing car with an even lower number changes nothing
  fresh(ON)
  cars[1] = { 0, 1, 2 }
  carPing["1:0"], carPing["1:1"], carPing["1:2"] = 0.7, 0.45, 0.01
  vel["1:2"] = STILL
  step(30)
  eq(said(1), string.format(WARN, 450, 300))
  -- both standing: nothing; one starts to move: judged from then on
  fresh(ON)
  cars[1] = { 0, 1 }
  ping[1] = 0.9
  vel[1] = STILL
  step(120)
  eq(warns(1), 0)
  vel["1:1"] = MOVE
  step(5)
  eq(warns(1), 0)
  step(1)
  eq(warns(1), 1)
end)

test("high-ping kick 24: no vel, not three numbers, junk, or 1 m/s or less: no sample and no error", function()
  local odd = { NOVEL, { 5, 0 }, { "5", 0, 0 }, { 0 / 0, 0, 0 }, { math.huge, 0, 0 }, { 5, 0, "x" }, { 5, 0, {} },
                {}, "fast", 5, true, { 1, 0, 0 }, { 0.5, 0.5, 0.5 }, { 2e6, 0, 0 } }
  for i, v in ipairs(odd) do
    fresh(ON)
    ping[1] = 0.9
    vel[1] = v
    step(60)
    eq(warns(1), 0, "vel " .. i) eq(P.failed, false, "vel " .. i) eq(#P.p[1].win, 0, "a sample with vel " .. i)
  end
  -- just over 1 m/s (0.6 on each axis is about 1.04 m/s) is moving; so is driving backwards or falling
  for _, v in ipairs({ { 0.6, 0.6, 0.6 }, { -5, 0, 0 }, { 0, 0, -9 } }) do
    fresh(ON)
    ping[1] = 0.9
    vel[1] = v
    step(30)
    eq(warns(1), 1, table.concat(v, ","))
  end
  -- negative pings and pings that are no number never count while moving either (the launcher's -1 / -2)
  for _, v in ipairs({ -0.001, -0.002, -5, 0 / 0, "x", {} }) do
    fresh(ON)
    ping[1] = v
    step(60)
    eq(warns(1), 0, tostring(v)) eq(P.failed, false, tostring(v))
    eq(#P.p[1].win, 0, "a sample from ping " .. tostring(v))
  end
end)

test("high-ping kick 25: a whole window is secs seconds of driving within 2 x secs: few samples never judge", function()
  local function drive(moving, looks) for k = 1, looks do vel[1] = moving(k) and MOVE or STILL step(1) end end
  -- secs=30 (6 samples, all from the last 60 s): 10 s and 20 s of driving per minute at 900 ms for 30 minutes: nothing
  fresh(ON)
  ping[1] = 0.9
  step(24)
  drive(function(k) return k % 12 < 2 end, 360)
  eq(warns(1), 0, "10 s per minute warned") eq(drops(1), 0)
  drive(function(k) return k % 12 < 4 end, 360)
  eq(warns(1), 0, "20 s per minute warned") eq(drops(1), 0)
  -- a laggy driver who stops now and then (20 of every 30 seconds driving, or 15 s at a red light each minute) is
  -- still warned and dropped: the stops only stretch the window
  fresh(ON)
  ping[1] = 0.9
  step(24)
  drive(function(k) return k % 6 < 4 end, 9)
  eq(warns(1), 1, "4 of 6 looks driving was never judged")
  fresh(ON)
  ping[1] = 0.6
  step(24)
  drive(function(k) return k % 12 < 9 end, 60)
  eq(warns(1), 1, "a red light each minute hid the lag") eq(lasts(1), 1) eq(drops(1), 1)
  -- the same driving with a good line: never anything
  fresh(ON)
  ping[1] = 0.08
  step(24)
  drive(function(k) return k % 12 < 9 end, 360)
  eq(#chats, 0, said(1))
  -- warned, then driving with a good line only 10 s per minute: too few samples, so no "fine again" (the warning
  -- stays); a whole window of good driving resets it
  fresh(ON)
  ping[1] = 0.6
  step(30)
  eq(warns(1), 1)
  ping[1] = 0.05
  drive(function(k) return k % 12 < 2 end, 360)
  eq(n(said(1), FINE), 0, "fine again from a few samples") eq(P.p[1].warns, 1)
  drive(function() return true end, 6)
  eq(n(said(1), FINE), 1) eq(P.p[1].warns, 0)
  -- secs=300 (60 samples within 600 s): 10 s and 20 s per minute never warn; 40 s per minute does
  local LONG = (ON:gsub("secs=30", "secs=300"))
  fresh(LONG)
  ping[1] = 0.9
  step(24)
  drive(function(k) return k % 12 < 2 end, 360)
  drive(function(k) return k % 12 < 4 end, 360)
  eq(warns(1), 0, "20 s per minute warned with secs=300") eq(drops(1), 0)
  drive(function(k) return k % 12 < 8 end, 120)
  eq(warns(1), 1, "40 s per minute didn't warn")
  -- creeping: 0.5 m/s is standing, 1.5 m/s is moving
  for _, sp in ipairs({ { 0.5, 0 }, { 1.5, 1 } }) do
    fresh(ON)
    ping[1] = 0.9
    vel[1] = { sp[1], 0, 0 }
    step(60)
    eq(warns(1), sp[2], "creeping at " .. sp[1] .. " m/s")
  end
end)

test("high-ping kick 26: the server-wide lag guard still counts standing cars", function()
  fresh(ON, { [1] = "Alice", [2] = "Bob", [4] = "Carl" })
  ping[1], ping[2], ping[4] = 0.9, 0.9, 0.9
  vel[1], vel[2] = STILL, STILL                  -- two standing, one driving: all three lag
  step(60)
  eq(warns(4), 0, "the driver was judged while the whole server lagged")
  eq(n(since(), '"ev":"pingoff","why":"server"'), 1, since())
  -- the two standing ones have a good line: only the driver lags, so he is judged
  ping[1], ping[2] = 0.05, 0.05
  step(6)
  eq(warns(4), 1)
  -- all three standing and lagging: the guard still sees it (and nobody is judged anyway)
  fresh(ON, { [1] = "Alice", [2] = "Bob", [4] = "Carl" })
  ping[1], ping[2], ping[4] = 0.9, 0.9, 0.9
  vel[1], vel[2], vel[4] = STILL, STILL, STILL
  step(60)
  eq(n(since(), '"ev":"pingoff"'), 1) eq(warns(1) + warns(2) + warns(4), 0)
end)

test("high-ping kick 27: the limit stops at 700 ms; a higher one in ping.txt is read as 700, not as off", function()
  for _, l in ipairs({ "701", "800", "1000", "9999" }) do
    fresh((ON:gsub("limit=300", "limit=" .. l)))
    step(1)
    eq(P.c.on, true, l) eq(P.c.limit, 700, l)
  end
  fresh((ON:gsub("limit=300", "limit=700")))
  step(1)
  eq(P.c.on, true) eq(P.c.limit, 700)
  -- an old file with limit=1000: a driver at 750 ms is warned against 700; one at 650 ms never
  fresh((ON:gsub("limit=300", "limit=1000")), { [1] = "Alice", [2] = "Bob", [3] = "Boss" })
  ping[1], ping[2] = 0.75, 0.65
  step(30)
  eq(said(1), string.format(WARN, 750, 700))
  step(100)
  eq(warns(2), 0) eq(drops(2), 0)
end)

test("high-ping kick 28: no guessing 'over 800' from a sudden drop to a tiny or negative ping", function()
  -- 600 ms, then what BeamMP sends when the launcher's ping is over 800 (-0.002 plus one frame): a tiny number
  fresh(ON)
  for k = 1, 120 do ping[1] = (k <= 28) and 0.6 or 0.014 step(1) end
  eq(warns(1), 0, "a drop to a tiny ping was read as high") eq(drops(1), 0)
  -- 4 looks at 600 ms, 2 looks with the launcher's -1 / -2 (no sample, neither high nor good), over and over: only
  -- the real 600 ms samples count, so it is warned after 6 of them (never sooner: the negative ones are no samples)
  fresh(ON)
  step(24)
  for k = 1, 7 do ping[1] = (k % 6 < 4) and 0.6 or -0.002 step(1) end
  eq(warns(1), 0, "a negative ping counted as a sample")
  step(1)
  eq(said(1), string.format(WARN, 600, 300))
  -- a good line with the odd -1 / -2 in between: never anything
  fresh(ON)
  for k = 1, 360 do ping[1] = (k % 6 < 4) and 0.06 or -0.002 step(1) end
  eq(warns(1), 0) eq(drops(1), 0)
  -- a good player whose ping falls from 50 ms to almost nothing: nothing at all
  fresh(ON)
  for k = 1, 120 do ping[1] = (k % 20 < 10) and 0.05 or 0.014 step(1) end
  eq(#chats, 0, said(1))
end)

MP.GetPositionRaw, MP.GetPlayerVehicles, MP.DropPlayer, players = keepPos, keepVeh, keepDrop, keepPlayers
MP.IsPlayerGuest = keepGuest
esRpAI, esRpBg, G.rp.isBg, G.rp.inStop = keepAI, keepBg, keepIsBg, keepStop
for f, text in pairs(keepFiles) do if text then write(f, text) else os.remove(DIR .. f) end end
P.at, P.p, P.boot, P.sampT, P.c = -100, {}, false, 0, { on = false, limit = 300, secs = 60, warns = 2, reserved = true }
G.res.at = -100
os.time = rt
end

-- ------------------------------------------------------------------ bounties (1.24.0): placing and the board
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local B, E = G.bounty, G.eco
local rt = os.time
os.time = function(t) if t then return realTime(t) end return clock end     -- the tests above put the real clock back
local keep = { games = read("games.txt"), money = read("money.txt"), wallet = G.F.wallet, bounties = G.F.bounties }
local keepPlayers = players
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Gus", [5] = "Eve" }
MP.IsPlayerGuest = function(pid) return pid == 4 end                       -- Gus is a guest
local FILES = { "bounties.txt", "bounties.tsv", "bounties.tsv.tmp" }
local MONEY = "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\n"
local CFG = "on=on\nmin=50\nmax=500\nfee=10\nper_placer=3\nper_target=3\nhours=72\ncap_day=500\nplayers=3\n"
local GAMES = "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\n"
local function exists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local function cfg(text) if text then write("bounties.txt", text) else os.remove(DIR .. "bounties.txt") end B.cfgAt = -1e9 end
local function credits(text) write("money.txt", text) E.cfgAt = -1e9 end
local function evCount(kind) local n = 0 for _ in read("events.log"):gmatch('"ev":"' .. kind .. '"') do n = n + 1 end return n end
local function lastEv(kind) local l for x in read("events.log"):gmatch('[^\n]*"ev":"' .. kind .. '"[^\n]*') do l = x end return l or "" end
local function bal(name) local r = E.w[name:lower()] return r and r.bal or 0 end
local function spent(name) local r = E.w[name:lower()] return r and r.spent or 0 end
-- every credit there is: the wallets and what sits in open bounties (fees leave the game)
local function total()
  local s = 0
  for _, r in pairs(E.w) do s = s + r.bal end
  for _, x in ipairs(B.open) do s = s + x.held end
  return s
end
local function cmd(id, msg)                 -- past the 2-second stamp; what the player was told, and esOnChat's answer
  clock = clock + 3
  chats = {}
  local r = esOnChat(id, players[id], msg)
  return table.concat(to(id), " | "), r
end
-- no bounty files, these settings, credits on with 1000 for each player who isn't a guest, cops and robbers on
local function bfresh(text)
  for _, f in ipairs(FILES) do os.remove(DIR .. f) end
  for _, f in ipairs({ "wallet.tsv", "garage.tsv", "walletops.tsv", "wallet.tsv.tmp", "garage.tsv.tmp" }) do os.remove(DIR .. f) end
  G.F.wallet, G.F.bounties = keep.wallet, keep.bounties
  write("games.txt", GAMES) G.cfgNow()
  credits(MONEY)
  E.load()
  E.quote, E.stamp = {}, {}
  E.readCfg(clock)
  for _, n in ipairs({ "Alice", "Bob", "Boss", "Eve" }) do
    local r = E.wallet(n, true)
    r.bal, r.owner = 1000, 1000
  end
  E.dirty = true
  E.save(true)
  cfg(text or CFG)
  B.load()
  B.stamp, B.quote, B.offSeen = {}, {}, 0
  B.readCfg(clock)
  G.cnr = nil
  chats = {}
end
local function place(id, msg)              -- the quote, then the same again: placed
  cmd(id, msg)
  return cmd(id, msg)
end
local function row(kind) for l in read("bounties.tsv"):gmatch("[^\n]+") do if l:sub(1, #kind + 1) == kind .. "\t" then return l end end end
local function cmdsOf(id) return (cmd(id, "/help")) end      -- the command list as /help gives it
local function walletRow(name) for l in read("wallet.tsv"):gmatch("[^\n]+") do if l:sub(1, #name + 1) == name .. "\t" then return l end end end

test("bounties 1: off by default - /bounty and /bounties are left to other plugins, no file in 10 minutes", function()
  for _, f in ipairs(FILES) do os.remove(DIR .. f) end
  cfg(nil)
  B.load()
  write("games.txt", GAMES) G.cfgNow()
  credits(MONEY)
  eq(B.cmd(1, "bounty", "Bob 100"), nil) eq(B.cmd(1, "bounties", ""), nil) eq(B.cmd(1, "bounty", "off"), nil)
  for _ = 1, 600 do clock = clock + 1 esGameTick() end
  for _, f in ipairs(FILES) do eq(exists(f), false, f .. " written while off") end
  eq(cmdsOf(1):find("/bount", 1, true), nil, "/bounty in the command list while off")
  -- a bounties.txt that says off: the same
  cfg("on=off\n")
  eq(B.cmd(1, "bounty", "Bob 100"), nil) eq(B.cmd(1, "bounties", ""), nil)
  eq(exists("bounties.tsv"), false)
  eq(evCount("bountyerror"), 0)
end)

test("bounties 2: the quote takes nothing; the same again places it: wallet first, then bounties.tsv", function()
  bfresh()
  local before = total()
  local t, r = cmd(1, "/bounty Bob 100")
  eq(r, 1)
  eq(t, "A bounty of 100 credits on Bob: 10 is the fee, 90 go to the cop who busts Bob in cops and robbers. If nobody does in 72 hours, the 90 come back to you. Type the same again within 30 seconds to place it.")
  eq(bal("Alice"), 1000, "taken at the quote") eq(exists("bounties.tsv"), false)
  local evs = evCount("bounty")
  chats = {}
  clock = clock + 3
  esOnChat(1, "Alice", "/bounty Bob 100")
  eq(to(1)[1], "Bounty placed: 90 credits on Bob. You have 900 credits left.")
  eq(to(2)[1], "Someone put a bounty of 90 credits on you. A cop who busts you in cops and robbers gets it. Type /bounty off if you don't want bounties.")
  eq(table.concat(to(2), " "):find("Alice", 1, true), nil, "the target was told who placed it")
  eq(#to(-1), 0, "a public line")
  eq(bal("Alice"), 900) eq(spent("Alice"), 100)
  eq(walletRow("Alice"):match("^Alice\t(%d+)\t%d+\t%d+\t%d+\t(%d+)"), "900", "wallet.tsv")
  eq(select(2, walletRow("Alice"):match("^Alice\t(%d+)\t%d+\t%d+\t%d+\t(%d+)")), "100")
  local x = B.open[1]
  eq(#B.open, 1) eq(x.by, "Alice") eq(x.on, "Bob") eq(x.held, 90) eq(x.fee, 10) eq(x.untilT, x.t + 72 * 3600)
  assert(x.id:match("^[0-9a-z]+$") and #x.id >= 6 and #x.id <= 16, "id " .. x.id)
  eq(row("b"), string.format("b\t%s\tAlice\tBob\t90\t10\t%d\t%d", x.id, x.t, x.untilT))
  eq(row("d"), "d\talice\tbob")
  assert(read("bounties.tsv"):find("^#v\t1\n#day\t%d%d%d%d%-%d%d%-%d%d\n"), read("bounties.tsv"))
  assert(read("bounties.tsv"):find("\n#end\n$"), "no #end")
  eq(evCount("bounty"), evs + 1)
  eq(lastEv("bounty"):match('"name":"Alice","target":"Bob","held":90,"fee":10,"id":"' .. x.id .. '"') ~= nil, true, lastEv("bounty"))
  eq(total(), before - 10, "credits made or lost besides the fee")
  -- read back as written
  B.load()
  eq(#B.open, 1) eq(B.open[1].id, x.id) eq(B.open[1].held, 90) eq(B.nday, 1) eq(B.dirty, false)
  -- the command list while on
  local list = cmdsOf(1)
  assert(list:find("/bounty name credits  -  Put credits on a player's head", 1, true), list)
  assert(list:find("/bounties  -  Open bounties", 1, true), list)
  -- a target in a running game of cops and robbers: it counts from the next one
  G.cnr = { state = "on", join = {}, names = {}, role = { [5] = "robber", [3] = "cop" } }
  cmd(1, "/bounty Eve 100")
  t = cmd(1, "/bounty Eve 100")
  G.cnr = nil
  eq(t, "Bounty placed: 90 credits on Eve. You have 800 credits left. | It counts from the next game of cops and robbers.")
end)

test("bounties 3: every refusal says its line and takes nothing", function()
  bfresh()
  local before = total()
  local function no(id, msg, want)
    local t, r = place(id, msg)
    eq(r, 1, msg)
    eq(t, want, msg)
    eq(total(), before, msg .. ": credits moved")
    eq(#B.open, 0, msg .. ": placed")
  end
  no(1, "/bounty Alice 100", "You can't put a bounty on yourself.")
  no(1, "/bounty Gus 100", "Gus is a guest - guests can't have bounties.")
  no(4, "/bounty Bob 100", "Guests can't use bounties - log in with your BeamMP account.")
  no(1, "/bounty Zed 100", "No player called Zed is online.")
  no(1, "/bounty bo 100", "More than one player matches bo - type more of the name.")
  no(1, "/bounty Bob 49", "A bounty must be from 50 to 500 credits.")
  no(1, "/bounty Bob 501", "A bounty must be from 50 to 500 credits.")
  no(1, "/bounty Bob lots", "Use /bounty name credits, for example /bounty Bob 100.")
  no(1, "/bounty 100", "Use /bounty name credits, for example /bounty Bob 100.")
  no(1, "/bounty Bob -100", "Use /bounty name credits, for example /bounty Bob 100.")
  E.w.alice.bal = 60
  before = total()
  no(1, "/bounty Bob 100", "You only have 60 credits.")
  E.w.alice.bal = 1000
  before = total()
  -- an opted-out target
  eq(cmd(5, "/bounty off"), "Nobody can put a bounty on you now.")
  no(1, "/bounty Eve 100", "Eve doesn't take part in bounties.")
  -- the quote is cleared by anything else: a different amount quotes again
  cmd(1, "/bounty Bob 100")
  local t = cmd(1, "/bounty Bob 120")
  assert(t:find("^A bounty of 120 credits on Bob"), t)
  cmd(1, "/bounties")
  t = cmd(1, "/bounty Bob 120")
  assert(t:find("^A bounty of 120 credits on Bob"), "the board didn't clear the quote: " .. t)
  -- an open one on the same target, then the same target again the same day after taking it back
  place(1, "/bounty Bob 100")
  before = total()
  local function no2(id, msg, want, n)
    local t2 = place(id, msg)
    eq(t2, want, msg)
    eq(total(), before, msg .. ": credits moved")
    eq(#B.open, n, msg)
  end
  no2(1, "/bounty Bob 100", "You already have a bounty on Bob. /bounty cancel Bob takes it back.", 1)
  cmd(1, "/bounty cancel Bob")
  before = total()
  no2(1, "/bounty Bob 100", "You can put a bounty on Bob only once a day.", 0)
  -- per_placer and per_target
  bfresh(CFG:gsub("per_placer=3", "per_placer=1"):gsub("per_target=3", "per_target=1"))
  place(1, "/bounty Bob 100")
  before = total()
  no2(1, "/bounty Boss 100", "You have 1 bounties open - that's the most. Wait for one to end.", 1)
  no2(3, "/bounty Bob 100", "Bob already has 1 bounties - that's the most.", 1)
  -- min above max: the most wins
  cfg("on=on\nmin=400\nmax=200\n")
  no2(3, "/bounty Eve 300", "A bounty must be from 200 to 200 credits.", 1)
end)

test("bounties 11: /bounty off gives back what is on the player, not during cops and robbers; /bounty on", function()
  bfresh()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Bob 200")
  eq(#B.open, 2)
  local before, a, s = total(), bal("Alice"), bal("Boss")
  eq(bal("Alice"), 900) eq(bal("Boss"), 800)
  -- signed up for a game, or a robber in one: refused
  G.cnr = { state = "join", join = { [2] = "any" }, names = { [2] = "Bob" } }
  eq(cmd(2, "/bounty off"), "You can't change this during cops and robbers.")
  G.cnr = { state = "on", join = {}, names = {}, role = { [2] = "robber" } }
  eq(cmd(2, "/bounty off"), "You can't change this during cops and robbers.")
  G.cnr = nil
  eq(#B.open, 2)
  local evs = evCount("bountyback")
  chats = {}
  clock = clock + 3
  esOnChat(2, "Bob", "/bounty off")
  eq(table.concat(to(2), " | "), "Nobody can put a bounty on you now. | 2 bounties on you were taken back.")
  eq(to(1)[1], "Bob doesn't take part in bounties any more - 90 credits came back to you.")
  eq(to(3)[1], "Bob doesn't take part in bounties any more - 180 credits came back to you.")
  eq(bal("Alice"), a + 90) eq(bal("Boss"), s + 180) eq(spent("Alice"), 10) eq(spent("Boss"), 20)
  eq(total(), before, "credits made or lost at the opt-out")
  eq(#B.open, 0) eq(row("b"), nil)
  assert(row("o"):find("^o\tBob\t%d+$"), row("o"))
  eq(evCount("bountyback"), evs + 2)
  assert(lastEv("bountyback"):find('"why":"optout"', 1, true), lastEv("bountyback"))
  eq(walletRow("Alice"):match("^Alice\t(%d+)"), "990", "the wallet wasn't saved")
  eq(cmd(2, "/bounty off"), "You already don't take part in bounties.")
  eq(cmd(2, "/bounties"), "No open bounties. | Bust a player in cops and robbers to collect their bounty. | You don't take part in bounties. /bounty on changes that.")
  eq(cmd(2, "/bounty on"), "Players can put bounties on you again.")
  eq(row("o"), nil)
  eq(cmd(2, "/bounty on"), "You already take part in bounties.")
  eq(cmd(4, "/bounty off"), "Guests can't use bounties - log in with your BeamMP account.")
  -- cops and robbers off: placing and the board refuse; off, on and cancel still work
  place(1, "/bounty Eve 100")
  write("games.txt", GAMES:gsub("cnr=on", "cnr=off")) G.cfgNow()
  eq(place(1, "/bounty Boss 100"), "Bounties need cops and robbers, and it is turned off on this server.")
  eq(cmd(1, "/bounties"), "Bounties need cops and robbers, and it is turned off on this server.")
  eq(cmdsOf(1):find("/bount", 1, true), nil, "/bounty in the command list with cops and robbers off")
  before = total()
  eq(cmd(5, "/bounty off"), "Nobody can put a bounty on you now. | 1 bounties on you were taken back.")
  eq(total(), before)
  eq(cmd(5, "/bounty on"), "Players can put bounties on you again.")
  write("games.txt", GAMES) G.cfgNow()
end)

test("bounties 12: /bounty cancel takes back the placer's own bounty (the target offline); /bounty clear isn't a command", function()
  bfresh()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Bob 300")
  local before = total()
  players[2] = nil                                   -- Bob left
  eq(cmd(1, "/bounty cancel Eve"), "You have no bounty on Eve.")
  local evs = evCount("bountyback")
  local gone = B.open[1]
  eq(gone.by, "Alice")
  eq(cmd(1, "/bounty cancel b"), "Bounty on Bob taken back - 90 credits came back to you. The fee isn't paid back.")
  eq(bal("Alice"), 990) eq(spent("Alice"), 10) eq(bal("Boss"), 700)
  eq(total(), before, "credits made or lost at a cancel")
  -- a bounty that isn't open any more (or one given twice) is never paid back again
  local ok, back = B.refund({ gone, gone }, "cancel")
  eq(ok, true) eq(back[gone], 0)
  eq(bal("Alice"), 990) eq(total(), before, "a refund paid twice")
  eq(evCount("bountyback"), evs + 1)
  eq(#B.open, 1) eq(B.open[1].by, "Boss")
  eq(evCount("bountyback"), evs + 1)
  assert(lastEv("bountyback"):find('"name":"Alice","target":"Bob","back":90,"why":"cancel"', 1, true), lastEv("bountyback"))
  eq(cmd(1, "/bounty cancel Bob"), "You have no bounty on Bob.")
  eq(cmd(3, "/bounty clear Bob"), "Use /bounty name credits, for example /bounty Bob 100.")
  eq(#B.open, 1)
  players[2] = "Bob"
  -- credits off: nothing is given back or written
  credits("on=off\n")
  local text = read("bounties.tsv")
  eq(cmd(3, "/bounty cancel Bob"), "Credits are turned off on this server, so there are no bounties.")
  eq(B.refund({ B.open[1] }, "cancel"), false)
  eq(read("bounties.tsv"), text) eq(#B.open, 1)
  credits(MONEY)
  eq(cmd(3, "/bounty cancel Bob"), "Bounty on Bob taken back - 270 credits came back to you. The fee isn't paid back.")
  eq(bal("Boss"), 970)
end)

test("bounties 15: a damaged bounties.tsv pauses bounties, told once; removed, they work again within 10 seconds", function()
  bfresh()
  write("bounties.tsv", "#v\t1\nb\tabcdef123456\tAlice\tBob\t90\t10\t1\t2\n")
  B.load()
  eq(B.paused, true)
  local evs = evCount("bountyerror")
  eq(cmd(1, "/bounty Bob 100"), "Bounties are paused - the bounty file on this server is damaged. An admin can fix it on the dashboard.")
  eq(cmd(1, "/bounties"), "Bounties are paused - the bounty file on this server is damaged. An admin can fix it on the dashboard.")
  clock = clock + 11
  cmd(1, "/bounty")
  eq(evCount("bountyerror"), evs + 1, "told more than once")
  eq(bal("Alice"), 1000)
  -- too many rows of a kind is damaged too
  local many = { "#v\t1" }
  for i = 1, B.MAX.open + 1 do many[#many + 1] = string.format("b\t%012x\tAlice\tBob\t9\t1\t1\t2", i) end
  many[#many + 1] = "#end"
  write("bounties.tsv", table.concat(many, "\n") .. "\n")
  clock = clock + 11
  eq(cmd(1, "/bounties"):find("^Bounties are paused"), 1)
  os.remove(DIR .. "bounties.tsv")
  clock = clock + 11
  eq(cmd(1, "/bounties"), "No open bounties. | Bust a player in cops and robbers to collect their bounty.")
  eq(B.paused, false)
  eq(place(1, "/bounty Bob 100"), "Bounty placed: 90 credits on Bob. You have 900 credits left.")
end)

test("bounties 17: when the wallet or bounties.tsv can't be written, nothing is placed and nothing is taken", function()
  bfresh()
  place(1, "/bounty Eve 100")                       -- a file there before
  local text, before, a = read("bounties.tsv"), total(), bal("Alice")
  G.F.wallet = DIR .. "no-such-folder/wallet.tsv"     -- like a folder in its place: every write fails
  eq(place(1, "/bounty Bob 100"), "Credits can't be saved right now, so the bounty wasn't placed. Try again later.")
  G.F.wallet = keep.wallet
  eq(read("bounties.tsv"), text) eq(bal("Alice"), a) eq(total(), before) eq(#B.open, 1) eq(B.nday, 1)
  -- the wallet written, bounties.tsv not: the credits go back (and are saved)
  G.F.bounties = DIR .. "no-such-folder/bounties.tsv"
  eq(place(1, "/bounty Bob 100"), "Credits can't be saved right now, so the bounty wasn't placed. Try again later.")
  G.F.bounties = keep.bounties
  eq(bal("Alice"), a) eq(total(), before) eq(#B.open, 1) eq(B.nday, 1)
  eq(walletRow("Alice"):match("^Alice\t(%d+)"), tostring(a), "the wallet on disk kept the taken credits")
  eq(read("bounties.tsv"), text)
  -- a refund that can't be written: the bounty stays open, no wallet changes
  G.F.bounties = DIR .. "no-such-folder/bounties.tsv"
  eq(cmd(1, "/bounty cancel Eve"), "Bounties can't be saved right now. Try again later.")
  eq(cmd(5, "/bounty off"), "Bounties can't be saved right now. Try again later.")
  G.F.bounties = keep.bounties
  eq(B.out.eve, nil) eq(#B.open, 1) eq(bal("Alice"), a) eq(total(), before)
  -- and placing works again afterwards
  eq(place(1, "/bounty Bob 100"), string.format("Bounty placed: 90 credits on Bob. You have %d credits left.", a - 100))
end)

test("bounties 18: /bounties lists the targets, the most first, and tells a player what is on their head", function()
  bfresh()
  place(1, "/bounty Bob 100")
  place(1, "/bounty Eve 100")
  place(3, "/bounty Eve 67")                         -- a fee of 6.7 rounds up: 60 held
  eq(cmd(1, "/bounties"), "Open bounties: Eve 150 (2), Bob 90. | Bust a player in cops and robbers to collect their bounty.")
  eq(cmd(2, "/bounties"), "Open bounties: Eve 150 (2), Bob 90. | Bust a player in cops and robbers to collect their bounty. | There are 90 credits on your head.")
  eq(cmd(2, "/bounty list"), "Open bounties: Eve 150 (2), Bob 90. | Bust a player in cops and robbers to collect their bounty. | There are 90 credits on your head.")
  local t = cmd(4, "/bounties")                      -- guests may look
  assert(t:find("^Open bounties: Eve 150"), t)
  eq(t:find("Alice", 1, true), nil, "a placer shown") eq(t:find("Boss", 1, true), nil, "a placer shown")
  -- the help
  eq(cmd(1, "/bounty"), "Bounties: /bounty name credits puts credits on a player's head. A cop who busts that player in cops and robbers gets them. /bounties shows the list. | The fee is 10%. A bounty ends after 72 hours and comes back to you if nobody collects it. | You have 2 bounties open. | Type /bounty off if you don't want bounties on you.")
  -- more than 8 targets
  for i = 1, 10 do B.open[#B.open + 1] = { id = string.format("aaaa%04d", i), by = "Boss", on = "T" .. i, held = 1000 + i, fee = 1, t = 1, untilT = clock + 99 } end
  t = cmd(1, "/bounties")
  assert(t:find("^Open bounties: T10 1010, T9 1009, T8 1008, T7 1007, T6 1006, T5 1005, T4 1004, T3 1003 and 4 more%."), t)
end)

test("bounties 19: a second /bounty within 2 seconds is quiet; typed text comes back cut and without colour codes", function()
  bfresh()
  chats = {}
  eq(esOnChat(1, "Alice", "/bounty Bob 100"), 1)
  eq(esOnChat(1, "Alice", "/bounty Bob 100"), 1)
  eq(#to(1), 1, "a line inside 2 seconds") eq(#B.open, 0)
  local long = string.rep("z", 70)
  eq(cmd(1, "/bounty " .. long .. " 100"), "No player called " .. string.rep("z", 32) .. " is online.")
  eq(cmd(1, "/bounty Z^4ed 100"), "No player called Zed is online.")
  eq(cmd(1, "/bounty cancel ^1Z^ced"), "You have no bounty on Zed.")
end)

test("bounties 20: a file full to every cap stays under 1 MiB; one more row is refused or makes room", function()
  bfresh()
  local function n60(i) return ("N" .. i .. string.rep("x", 60)):sub(1, 60) end
  B.open, B.out, B.nout, B.dset, B.got, B.done, B.ndone = {}, {}, 0, {}, {}, {}, 0
  for i = 1, B.MAX.open do
    B.open[i] = { id = string.format("%012x", i), by = n60(i), on = n60(i + 1), held = 100000, fee = 100000, t = 99999999999, untilT = 99999999999 }
  end
  for i = 1, B.MAX.out do B.out[n60(i):lower()] = { name = n60(i), t = 99999999999 } end
  B.nout = B.MAX.out
  for i = 1, B.MAX.day do B.dset["d\t" .. n60(i):lower() .. "\t" .. n60(i + 1):lower()] = true end
  B.nday = B.MAX.day
  for i = 1, B.MAX.done do B.done[n60(i):lower() .. i] = { name = n60(i), n = 999999, credits = 999999999, last = 99999999999 } end
  B.ndone = B.MAX.done
  local text = B.text()
  assert(text and #text <= B.MAX.bytes, "over 1 MiB: " .. (text and #text or "nil"))
  -- one more opt-out: the list is full
  eq(cmd(5, "/bounty off"), "The list is full - ask an admin to remove the bounties on you.")
  -- one more day row: refused (the open list has room)
  B.open = {}
  eq(place(1, "/bounty Bob 100"), "There are too many bounties on this server right now. Try again later.")
  eq(bal("Alice"), 1000)
  -- one more collected total: the oldest makes room
  B.done[n60(7):lower() .. 7].last = 5
  B.addDone("Carol", 90, clock)
  eq(B.ndone, B.MAX.done) eq(B.done[n60(7):lower() .. 7], nil) eq(B.done.carol.credits, 90)
  -- a full open list refuses too
  B.nday, B.dset = 0, {}
  for i = 1, B.MAX.open do B.open[i] = { id = string.format("%012x", i), by = "X" .. i, on = "Y" .. i, held = 9, fee = 1, t = 1, untilT = clock + 99 } end
  eq(place(1, "/bounty Bob 100"), "There are too many bounties on this server right now. Try again later.")
end)

-- ------------------------------------------------------------------ bounties (1.24.0): collecting and refunds
-- a running game of cops and robbers that began now (roles: pid -> "cop" | "robber" | "out")
local function bround(roles)
  local names = {}
  for pid in pairs(roles) do names[pid] = players[pid] end
  G.cnr = { state = "on", join = {}, names = names, role = roles, busts = {}, hold = {}, warn = {}, noCar = {}, log = {},
            startT = clock, headT = clock, endT = clock + 3600, nextRadar = clock + 3600, minutes = 60, toldLeft = 3600,
            cops = {}, robbers = {}, byName = "Boss" }
  return G.cnr
end
local function bust(cop, robber) chats = {} G.cnrBust(G.cnr, cop, robber) return table.concat(to(cop), " | ") end
local function secs(n) for _ = 1, n do clock = clock + 1 tick() end end     -- the timer, n seconds
local function fresh2(text) bfresh(text) B.minT, B.expT = -1e9, -1e9 end
local function has(list, s) for i, x in ipairs(list) do if x == s then return i end end end

test("bounties 4: a cop busts a robber with a bounty: paid from the bounty, the busted line first", function()
  fresh2()
  place(1, "/bounty Bob 100")
  local before, evs = total(), evCount("bountypaid")
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  -- the real way in: G.cnrTick sees Boss hold Bob, and calls G.cnrBust
  chats = {}
  local gT = 70000
  for i = 1, 16 do
    car[2] = { 0, 0, v = 0, tim = gT + i * 0.25 } car[3] = { 6, 0, v = 0, tim = gT + i * 0.25 } car[5] = { 5000, 5000, v = 0, tim = gT + i * 0.25 }
    tick()
  end
  G.cnr = nil
  local pub = to(-1)
  local i1, i2 = has(pub, "Boss busted Bob! 1 robber left."), has(pub, "Boss collected a bounty of 90 credits on Bob!")
  assert(i1 and i2 and i1 < i2, "the busted line, then the bounty line: " .. table.concat(pub, " | "))
  assert(has(to(3), "+90 credits (bounty)"), table.concat(to(3), " | "))
  eq(has(to(1), "Boss collected your bounty on Bob.") ~= nil, true, table.concat(to(1), " | "))
  eq(bal("Boss"), 1090) eq(E.w.boss.games, 90) eq(E.w.boss.dgames, 0, "counted in today's limit for games")
  eq(#B.open, 0) eq(row("b"), nil)
  eq(row("p"), "p\talice\tboss") eq(row("g"), "g\tBoss\t90")
  assert((row("c") or ""):find("^c\tBoss\t1\t90\t%d+$"), row("c"))
  eq(evCount("bountypaid"), evs + 1)
  assert(lastEv("bountypaid"):find('"name":"Boss","target":"Bob","by":"Alice","paid":90,"id":"', 1, true), lastEv("bountypaid"))
  eq(total(), before, "credits made or lost at a collection")
  eq(walletRow("Boss"):match("^Boss\t(%d+)"), "1090", "the wallet wasn't saved")
  -- Bob (the robber) heard nothing about it
  for _, t in ipairs(to(2)) do eq(t:find("bounty", 1, true), nil, t) end
end)

test("bounties 5: a game with fewer than 3 players who aren't guests pays nothing; the bounty stays", function()
  fresh2()
  place(1, "/bounty Bob 100")
  place(5, "/bounty Bob 100")
  local before = total()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber" })
  local t = bust(3, 2)
  eq(t, "This game has fewer than 3 players who aren't guests, so bounties don't count.")   -- once, two bounties
  eq(#B.open, 2) eq(bal("Boss"), 1000) eq(total(), before)
  -- the third player is a guest: the same
  bround({ [3] = "cop", [2] = "robber", [4] = "robber" })
  eq(bust(3, 2), "This game has fewer than 3 players who aren't guests, so bounties don't count.")
  eq(#B.open, 2) eq(bal("Boss"), 1000) eq(total(), before)
  -- a guest cop leaves the bounty open, silently
  bround({ [4] = "cop", [2] = "robber", [5] = "robber", [3] = "robber" })
  eq(bust(4, 2), "")
  eq(#B.open, 2) eq(total(), before)
  -- a robber without a bounty: no line for the cop
  bround({ [3] = "cop", [5] = "robber" })
  eq(bust(3, 5), "")
  G.cnr = nil
end)

test("bounties 6: a bounty placed after the game began counts from the next game", function()
  fresh2()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  eq(place(1, "/bounty Bob 100"), "Bounty placed: 90 credits on Bob. You have 900 credits left. | It counts from the next game of cops and robbers.")
  local before = total()
  eq(bust(3, 2), "The bounty on Bob was placed after this game began, so it counts from the next game.")
  eq(#B.open, 1) eq(bal("Boss"), 1000) eq(total(), before)
  -- the next game
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  bust(3, 2)
  G.cnr = nil
  eq(#B.open, 0) eq(bal("Boss"), 1090) eq(total(), before)
end)

test("bounties 7: the placer never collects their own bounty; another placer's on the same robber is paid", function()
  fresh2()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Bob 200")
  local before, a = total(), bal("Alice")
  clock = clock + 1
  bround({ [1] = "cop", [2] = "robber", [5] = "robber" })
  local t = bust(1, 2)
  G.cnr = nil
  eq(t, "You placed the bounty on Bob, so it isn't for you. | +180 credits (bounty)")
  eq(bal("Alice"), a + 180) eq(#B.open, 1) eq(B.open[1].by, "Alice")
  eq(total(), before)
  eq(has(to(3), "Alice collected your bounty on Bob.") ~= nil, true)
end)

test("bounties 8: one collection per placer and cop a day; the next day it pays", function()
  fresh2()
  place(1, "/bounty Bob 100")
  place(1, "/bounty Eve 100")
  local before = total()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  bust(3, 2)
  eq(bal("Boss"), 1090)
  eq(bust(3, 5), "You already collected a bounty from the same player today.")
  G.cnr = nil
  eq(bal("Boss"), 1090) eq(#B.open, 1) eq(B.open[1].on, "Eve") eq(total(), before)
  -- the next day
  clock = clock + 86400
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  bust(3, 5)
  G.cnr = nil
  eq(bal("Boss"), 1180) eq(#B.open, 0) eq(total(), before)
  eq(row("p"), "p\talice\tboss") eq(row("d"), nil, "yesterday's rows kept")
  eq(B.done.boss.n, 2) eq(B.done.boss.credits, 180)
end)

test("bounties 9: cap_day: what one player collects a day; 500 when the file doesn't say", function()
  fresh2(CFG:gsub("cap_day=500", "cap_day=100"))
  place(1, "/bounty Bob 100")
  place(5, "/bounty Alice 100")
  local before = total()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [1] = "robber", [5] = "robber" })
  bust(3, 2)
  eq(bal("Boss"), 1090)
  eq(bust(3, 1), "You reached today's limit for bounties.")
  eq(#B.open, 1) eq(B.open[1].on, "Alice") eq(bal("Boss"), 1090) eq(total(), before)
  -- no cap_day in the file: 500
  cfg("on=on\n")
  B.readCfg(clock)
  eq(B.c.cap_day, 500)
  bround({ [3] = "cop", [2] = "robber", [1] = "robber", [5] = "robber" })
  bust(3, 1)
  G.cnr = nil
  eq(bal("Boss"), 1180) eq(#B.open, 0) eq(total(), before)
end)

test("bounties 10: a bounty nobody collects goes back after its hours; with credits off only once they are on", function()
  fresh2(CFG:gsub("hours=72", "hours=1"))
  place(1, "/bounty Bob 100")
  local before, evs = total(), evCount("bountyback")
  clock = clock + 3600 - 20
  secs(15)
  eq(#B.open, 1, "back before its time")
  chats = {}
  clock = clock + 5
  secs(65)
  eq(has(to(1), "Your bounty on Bob ran out - 90 credits came back to you.") ~= nil, true, table.concat(to(1), " | "))
  eq(bal("Alice"), 990) eq(spent("Alice"), 10) eq(#B.open, 0) eq(total(), before)
  eq(evCount("bountyback"), evs + 1)
  assert(lastEv("bountyback"):find('"name":"Alice","target":"Bob","back":90,"why":"expired"', 1, true), lastEv("bountyback"))
  eq(walletRow("Alice"):match("^Alice\t(%d+)"), "990")
  -- credits off when the time is up: nothing written, nothing back
  place(1, "/bounty Eve 100")
  before = total()
  credits("on=off\n")
  local text, wallet = read("bounties.tsv"), read("wallet.tsv")
  clock = clock + 3601
  secs(130)
  eq(#B.open, 1) eq(read("bounties.tsv"), text) eq(read("wallet.tsv"), wallet) eq(bal("Alice"), 890)
  -- credits on again: back within a minute
  credits(MONEY)
  secs(65)
  eq(#B.open, 0) eq(bal("Alice"), 980) eq(total(), before)
end)

test("bounties 13: a moderator's Remove (remove= in bounties.txt) gives back within 10 seconds, once", function()
  fresh2()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Eve 100")
  local before, evs = total(), evCount("bountyback")
  local id = B.open[1].id
  eq(B.open[1].on, "Bob")
  cfg(CFG .. "remove=" .. id .. "\nremove=zzzzzz999\n")
  chats = {}
  secs(11)
  eq(has(to(1), "An admin took back your bounty on Bob - 90 credits came back to you.") ~= nil, true, table.concat(to(1), " | "))
  eq(bal("Alice"), 990) eq(#B.open, 1) eq(B.open[1].on, "Eve") eq(total(), before)
  eq(evCount("bountyback"), evs + 1)
  assert(lastEv("bountyback"):find('"why":"removed","id":"' .. id .. '"', 1, true), lastEv("bountyback"))
  -- the line stays in the file: nothing a second time
  local text = read("bounties.tsv")
  secs(70)
  eq(evCount("bountyback"), evs + 1) eq(bal("Alice"), 990) eq(read("bounties.tsv"), text)
  -- with credits off the line waits: nothing written, the wallet unchanged
  local id2 = B.open[1].id
  credits("on=off\n")
  cfg(CFG .. "remove=" .. id2 .. "\n")
  secs(30)
  eq(#B.open, 1) eq(read("bounties.tsv"), text) eq(bal("Boss"), 900)
  credits(MONEY)
  secs(11)
  eq(#B.open, 0) eq(bal("Boss"), 990) eq(total(), before)
end)

test("bounties 14: on=off gives every bounty back within a minute; a missing bounties.txt never does", function()
  fresh2()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Bob 100")
  local before, evs = total(), evCount("bountyback")
  cfg("on=off\n")
  eq(B.cmd(1, "bounty", "Bob 100"), nil) eq(B.cmd(1, "bounties", ""), nil)
  chats = {}
  secs(70)
  eq(#B.open, 0) eq(bal("Alice"), 990) eq(bal("Boss"), 990) eq(total(), before)
  eq(evCount("bountyback"), evs + 2)
  assert(lastEv("bountyback"):find('"why":"off"', 1, true), lastEv("bountyback"))
  eq(has(to(1), "Bounties were turned off - 90 credits came back to you.") ~= nil, true)
  -- bounties.txt removed (by hand, a restore): /bounty isn't ours, and nothing comes back in 10 minutes
  fresh2()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Eve 100")
  before = total()
  local text = read("bounties.tsv")
  cfg(nil)
  eq(B.cmd(1, "bounty", "Bob 100"), nil)
  B.open[1].untilT = clock                          -- even one whose time is up
  secs(600)
  eq(#B.open, 2) eq(read("bounties.tsv"), text) eq(total(), before) eq(bal("Alice"), 900)
  -- the file back with on=on: still open
  cfg(CFG)
  eq(cmd(2, "/bounties"):find("^Open bounties: Bob 90, Eve 90%."), 1)
  B.open[1].untilT = clock + 3600
  secs(70)
  eq(#B.open, 2) eq(total(), before)
end)

test("bounties 15b: a damaged bounties.tsv pays nothing at a bust and gives nothing back", function()
  fresh2()
  place(1, "/bounty Bob 100")
  local a = bal("Alice")
  write("bounties.tsv", "#v\t1\nb\tabcdef123456\tAlice\tBob\t90\t10\t1\t2\n")
  B.load()
  eq(B.paused, true)
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  eq(bust(3, 2), "")
  G.cnr = nil
  secs(130)
  eq(bal("Boss"), 1000) eq(bal("Alice"), a)
  os.remove(DIR .. "bounties.tsv")
end)

test("bounties 16: the owner's money changes: reset drops bounties, move and forget give them back", function()
  local function op(kind, name, text)
    write("walletops.tsv", string.format("%d\t1\t%s\t%s\t\t%s\tBoss\n", E.seq + 1, kind, name, text))
    E.opsT = -1e9
    tick()
  end
  -- reset credits: dropped, nothing given back, no wallet made again
  fresh2()
  place(1, "/bounty Bob 100")
  place(3, "/bounty Eve 100")
  local evs = evCount("bountyback")
  op("reset", "", "credits")
  eq(next(E.w), nil, "a wallet made again")
  eq(#B.open, 0) eq(row("b"), nil) eq(total(), 0)
  eq(evCount("bountyback"), evs + 2)
  assert(lastEv("bountyback"):find('"back":0,"why":"reset"', 1, true), lastEv("bountyback"))
  -- move Alice -> Al: her bounty goes back to Al
  fresh2()
  place(1, "/bounty Bob 100")
  local before = total()
  op("move", "Alice", "Al")
  eq(E.w.alice, nil) eq(bal("Al"), 990) eq(#B.open, 0) eq(total(), before)
  assert(lastEv("bountyback"):find('"name":"Al","target":"Bob","back":90,"why":"removed"', 1, true), lastEv("bountyback"))
  -- move: the opt-out and the collected totals go along
  B.out.bob, B.nout = { name = "Bob", t = 1 }, B.nout + 1
  B.addDone("Bob", 50, 7) B.addDone("Boss", 20, 9)
  B.dirty = true
  op("move", "Bob", "Boss")
  eq(B.out.bob, nil) eq(B.out.boss.name, "Boss") eq(B.done.bob, nil) eq(B.done.boss.n, 2) eq(B.done.boss.credits, 70)
  -- forget Bob: bounties on Bob back to their placers, Bob's own dropped, his rows gone
  fresh2()
  place(1, "/bounty Bob 100")
  place(5, "/bounty Bob 100")
  place(2, "/bounty Eve 100")
  B.addDone("Bob", 50, 7)
  B.dirty = true
  B.save(true)
  before = total()
  op("forget", "Bob", "")
  eq(#B.open, 0) eq(bal("Alice"), 990) eq(bal("Eve"), 990) eq(E.w.bob, nil, "Bob's wallet made again")
  eq(B.done.bob, nil)
  eq(total(), before - 900 - 90, "credits made at a forget")        -- Bob's wallet and his own bounty are gone
end)

test("bounties 17b: bounties.tsv that can't be written at a bust or an expiry: nothing paid, nothing back", function()
  fresh2()
  place(1, "/bounty Bob 100")
  local before = total()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  G.F.bounties = DIR .. "no-such-folder/bounties.tsv"
  local t = bust(3, 2)
  G.F.bounties = keep.bounties
  eq(t, "", "the cop heard something")
  eq(bal("Boss"), 1000) eq(#B.open, 1) eq(B.nday, 1) eq(B.got.boss, nil) eq(B.done.boss, nil) eq(B.ndone, 0)
  eq(B.dset["p\talice\tboss"], nil)
  eq(total(), before)
  eq(has(to(-1), "Boss collected a bounty of 90 credits on Bob!"), nil)
  -- written again: the next bust pays
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  bust(3, 2)
  G.cnr = nil
  eq(bal("Boss"), 1090) eq(#B.open, 0) eq(total(), before)
  -- an expiry that can't be written: the bounty stays open, the wallet unchanged
  place(1, "/bounty Eve 100")
  before = total()
  B.open[1].untilT = clock
  G.F.bounties = DIR .. "no-such-folder/bounties.tsv"
  secs(70)
  G.F.bounties = keep.bounties
  eq(#B.open, 1) eq(bal("Alice"), 800) eq(total(), before)
  secs(65)
  eq(#B.open, 0) eq(bal("Alice"), 890) eq(total(), before)
end)

test("bounties 17c: a failed write at a bust puts back the collected row that made room; credits off or bounties off pay nothing", function()
  fresh2()
  place(1, "/bounty Bob 100")
  -- the collected list is full: Boss's first collection would push out the oldest row
  local keepMax = B.MAX.done
  B.MAX.done = 2
  B.addDone("Old", 5, 1) B.addDone("Older", 5, 2)
  B.dirty = true B.save(true)
  local before = total()
  clock = clock + 1
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  G.F.bounties = DIR .. "no-such-folder/bounties.tsv"
  bust(3, 2)
  G.F.bounties = keep.bounties
  eq(B.ndone, 2) eq(B.done.old ~= nil, true, "the pushed-out row stayed gone") eq(B.done.boss, nil)
  eq(bal("Boss"), 1000) eq(#B.open, 1) eq(total(), before)
  B.MAX.done = keepMax
  -- credits off: a bust pays nothing and writes nothing
  local text, wallet = read("bounties.tsv"), read("wallet.tsv")
  credits("on=off\n")
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  eq(bust(3, 2), "")
  eq(read("bounties.tsv"), text) eq(read("wallet.tsv"), wallet) eq(#B.open, 1) eq(total(), before)
  credits(MONEY)
  -- bounties off: the same
  cfg("on=off\n")
  bround({ [3] = "cop", [2] = "robber", [5] = "robber" })
  eq(bust(3, 2), "")
  eq(read("bounties.tsv"), text) eq(bal("Boss"), 1000) eq(#B.open, 1)
  cfg(CFG)
  -- a bounty that fails with an error never breaks the bust itself
  local keepClaim = B.claim
  B.claim = function() error("boom") end
  chats = {}
  G.cnrBust(G.cnr, 3, 2)
  B.claim = keepClaim
  G.cnr = nil
  eq(has(to(-1), "Boss busted Bob! 1 robber left.") ~= nil, true, table.concat(to(-1), " | "))
  eq(bal("Boss"), 1000) eq(#B.open, 1) eq(total(), before)
end)

for _, f in ipairs(FILES) do os.remove(DIR .. f) end
G.F.wallet, G.F.bounties = keep.wallet, keep.bounties
B.cfgAt = -1e9
B.load()
B.readCfg(clock)
B.stamp, B.quote = {}, {}
players = keepPlayers
MP.IsPlayerGuest = nil
G.cnr = nil
write("games.txt", keep.games) G.cfgNow()
write("money.txt", keep.money) E.cfgAt = -1e9
os.time = rt
end

-- ------------------------------------------------------------------ 1.24.0: rules and ban appeals (WP1 plugin)
do
local G = esTestG
local R = G.rules
local rt, keepPlayers = os.time, players
local FILES = { "moderation.txt", "vehicles.txt", "bans.txt", "money.txt", "reserved.txt", "maintenance.txt",
                "allowlist.txt", "rules.txt", "rulesok.tsv", "appeals.txt" }
local keepFiles = {}
for _, f in ipairs(FILES) do
  keepFiles[f] = exists(f) and read(f) or false
  os.remove(DIR .. f)
end
local rclock = rt() + 300000000          -- past every clock above, so every reader reads again
os.time = function(t) if t then return rt(t) end return rclock end
local function later(s) rclock = rclock + s end
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\nblock=Pigeon\n")
write("money.txt", "on=off\n") G.eco.cfgAt = -1e9
later(20)
esOnAuth("Bob", "", false, {}) esOnAuth("Boss", "", false, {}) esOnAuth("Alice", "", false, {})
local RULES = "# Managed by the BeamMP EasyServer dashboard (Config -> Server rules).\non=on\nv=1\nstrict=off\n" ..
              "line=No ramming or blocking the road.\nline=Be nice in the ^1chat^r.\n"
local function rules(text)
  if text then write("rules.txt", text) else os.remove(DIR .. "rules.txt") end
  R.at = -1e12
end
local function rfresh(text)              -- these rules, nobody agreed, nothing queued
  os.remove(DIR .. "rulesok.tsv")
  R.ok, R.guest, R.due, R.said, R.shown, R.sig = {}, {}, {}, {}, {}, ""
  rules(text)
  R.read(os.time())
  R.due = {}
  chats = {}
end
local function count(list, s) local n = 0 for _, c in ipairs(list) do if c == s then n = n + 1 end end return n end
local function has(list, s) for _, c in ipairs(list) do if c:find(s, 1, true) then return true end end return false end
local ACCEPT = "Type /accept to agree to the rules. /rules shows them again."
local REMIND = "Please type /accept to agree to the server rules. /rules shows them."
local STRICT = "Type /accept to agree to the server rules first, then spawn your car. /rules shows them."
local function spy(ret)                  -- the layer inside the rules' chat layer, recording what reached it
  local seen, keep = {}, G.prev.rulesChat
  G.prev.rulesChat = function(id, name, message, cmd, arg) seen[#seen + 1] = { id, message, cmd } return ret end
  return seen, function() G.prev.rulesChat = keep end
end

test("rules 1: no rules.txt - /rules and /accept go on untouched, nothing queued, written or blocked", function()
  rfresh(nil)
  eq(R.on, false)
  local seen, undo = spy("X")
  eq(esExtraChat(2, "Bob", "/rules", "rules", ""), "X")
  eq(esExtraChat(2, "Bob", "/Accept", "Accept", ""), "X")
  undo()
  eq(#seen, 2) eq(seen[2][3], "Accept")
  esOnJoined(2)
  eq(next(R.due), nil, "queued while off")
  R.tick(rclock + 10)
  eq(has(to(2), "rules"), false)
  eq(esVehSpawn(2, 1, spawnData(2, 1, "etk800")), G.prev.rulesSpawn(2, 2, spawnData(2, 2, "etk800")))
  eq(esVehSpawn(2, 3, spawnData(2, 3, "etk800")) == 1, false)
  esOnChat(2, "Bob", "/accept")
  eq(exists("rulesok.tsv"), false, "rulesok.tsv made while off")
  eq(exists("rules.txt"), false)
end)

test("rules 2: on - the rules 6 s after joining, as written, then 3 reminders 2 minutes apart", function()
  rfresh(RULES)
  local t = rclock
  esOnJoined(2)
  R.tick(t + 5)
  eq(#to(2) > 0 and has(to(2), "Server rules:"), false, "the rules before 6 s")
  R.tick(t + 7)
  local out = to(2)
  eq(out[1], "Server rules:")
  eq(out[2], "No ramming or blocking the road.")
  eq(out[3], "Be nice in the ^1chat^r.", "the owner's text as written")
  eq(out[4], ACCEPT)
  eq(#out, 4)
  local n = {}
  for _, s in ipairs({ 126, 127, 246, 247, 366, 367, 487, 700 }) do
    chats = {}
    R.tick(t + s)
    n[#n + 1] = count(to(2), REMIND)
  end
  eq(table.concat(n, ","), "0,1,0,1,0,1,0,0")
  eq(R.due[2], nil, "still queued after 3 reminders")
end)

test("rules 3: /accept writes one row, a second says already, a reload keeps it", function()
  rfresh(RULES)
  esOnJoined(2)
  eq(esOnChat(2, "Bob", "/accept"), 1)
  eq(to(2)[1], "Thanks for agreeing to the rules - have fun!")
  eq(#to(2), 1, "the strict line while strict is off")
  eq(read("rulesok.tsv"), "bob\t1\t" .. rclock .. "\n")
  eq(R.due[2], nil, "reminders after agreeing")
  chats = {}
  esOnChat(2, "Bob", "/accept")
  eq(to(2)[1], "You already agreed to the rules.")
  eq(read("rulesok.tsv"), "bob\t1\t" .. rclock .. "\n", "a second row")
  R.ok = {}
  R.load()
  eq(R.ok.bob, 1)
  eq(R.agreed(2), true)
  chats = {}
  esOnJoined(2)
  R.tick(rclock + 10)
  eq(#to(2) == 0 or not has(to(2), "Server rules:"), true, "shown again after agreeing")
end)

test("rules 4: a new version asks again, with 'changed'; /accept adds a v2 row", function()
  rfresh(RULES)
  esOnChat(2, "Bob", "/accept")
  chats = {}
  rules(RULES:gsub("v=1", "v=2"))
  local t = rclock
  R.tick(t)
  R.tick(t + 2)
  local out = to(2)
  eq(out[1], "The server rules changed:")
  eq(out[#out], ACCEPT)
  chats = {}
  esOnChat(2, "Bob", "/accept")
  local text = read("rulesok.tsv")
  eq(select(2, text:gsub("\n", "")), 2)
  assert(text:find("bob\t2\t", 1, true), text)
end)

test("rules 5: strict - no car until /accept, once-in-10-s line, admins pass, blocked cars stay blocked, errors pass", function()
  rfresh(RULES:gsub("strict=off", "strict=on"))
  esOnJoined(2)
  R.tick(rclock + 7)
  eq(to(2)[#to(2)], "You can spawn a car after you type /accept.")
  chats = {}
  eq(esVehSpawn(2, 1, spawnData(2, 1, "etk800")), 1)
  eq(esVehSpawn(2, 2, spawnData(2, 2, "etk800")), 1)
  eq(count(to(2), STRICT), 1, "the line twice within 10 s")
  later(10)
  eq(esVehSpawn(2, 3, spawnData(2, 3, "etk800")), 1)
  eq(count(to(2), STRICT), 2)
  eq(esVehSpawn(3, 1, spawnData(3, 1, "etk800")) == 1, false, "the admin was blocked")
  eq(esVehSpawn(1, 1, spawnData(1, 1, "etk800")), 1, "Alice hasn't agreed either")
  chats = {}
  esOnChat(2, "Bob", "/accept")
  eq(to(2)[2], "You can spawn a car now.")
  eq(esVehSpawn(2, 4, spawnData(2, 4, "etk800")) == 1, false, "blocked after /accept")
  chats = {}
  eq(esVehSpawn(2, 5, spawnData(2, 5, "pigeon")), 1, "a blocked model after /accept")
  assert(has(to(2), "isn't allowed"), table.concat(to(2), " | "))
  local keep = R.blocked
  R.blocked = function() error("boom") end
  eq(esVehSpawn(1, 2, spawnData(1, 2, "etk800")) == 1, false, "an error blocked the car")
  R.blocked = keep
  eq(G.guarded.spawn, esTestG.guarded.spawn)
  eq(esVehSpawn(1, "x", spawnData(1, 3, "etk800")), nil, "the guard still drops a forged call first")
end)

test("rules 6: a guest agrees for this visit only, nothing written", function()
  rfresh(RULES)
  esOnAuth("Bob", "", true, {})
  eq(G.isGuest(2), true)
  esOnChat(2, "Bob", "/accept")
  eq(to(2)[1], "Thanks for agreeing to the rules - have fun!")
  eq(exists("rulesok.tsv"), false, "a row for a guest")
  eq(R.agreed(2), true)
  esMsgLeft(2)
  eq(R.agreed(2), false)
  esOnJoined(2)
  assert(R.due[2], "a guest isn't asked again on the next visit")
  esOnAuth("Bob", "", false, {})
end)

test("rules 7: odd rules.txt is off; long lines are cut whole, at most 8", function()
  local many = "on=on\nstrict=on\n"
  for i = 1, 50 do many = many .. "line=Rule " .. i .. "\n" end
  local long = "line=a" .. string.rep("\195\169", 2500) .. "\n"        -- "é" x 2500: 5 KB
  rfresh(many .. long .. "v=abc\n")
  eq(R.on, false, "v=abc")
  rfresh(long .. many .. "v=4\n")
  eq(R.on, true)
  eq(#R.lines, 8)
  eq(#R.lines[1], 599, "cut at 600 bytes, the half letter dropped")
  assert(utf8.len(R.lines[1]), "a broken letter at the end")
  for _, l in ipairs(R.lines) do assert(#l <= 600) end
  eq(R.lines[8], "Rule 7")
  rfresh("on=on\nv=1\nline=   \n")
  eq(R.on, false, "no line")
  rfresh("on=yes\nv=1\nline=x\n")
  eq(R.on, false, "on=yes")
  rfresh("on=on\nv=0\nline=x\n")
  eq(R.on, false, "v=0")
end)

test("rules 8: turned off after on - /rules goes on, strict stops, nothing written", function()
  rfresh(RULES:gsub("strict=off", "strict=on"))
  eq(esVehSpawn(2, 1, spawnData(2, 1, "etk800")), 1)
  rules(RULES:gsub("on=on", "on=off"):gsub("strict=off", "strict=on"))
  local seen, undo = spy(nil)
  eq(esExtraChat(2, "Bob", "/rules", "rules", ""), nil)
  esExtraChat(2, "Bob", "/accept", "accept", "")
  undo()
  eq(#seen, 2)
  eq(esVehSpawn(2, 2, spawnData(2, 2, "etk800")) == 1, false, "strict still blocks while off")
  eq(exists("rulesok.tsv"), false)
  R.due[2] = { at = 0, full = true, left = 3 }
  R.tick(rclock + 100)
  eq(next(R.due), nil, "reminders while off")
end)

test("rules 9: nothing is sent while the anti-bot check runs; the rules come after it", function()
  rfresh(RULES)
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=on\n")
  later(11)
  players[4] = "Newbie"
  esModJoin(4)
  esOnJoined(4)
  R.tick(rclock + 7)
  R.tick(rclock + 13)
  eq(has(to(4), "Server rules:"), false, "the rules during the bot check")
  esModLeft(4)                       -- the check is over (pendingV cleared)
  R.tick(rclock + 19)
  eq(count(to(4), "Server rules:"), 1)
  esMsgLeft(4)
  players[4] = nil
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
  later(11)
  esOnAuth("Boss", "", false, {})
end)

test("rules 10: /help lists /rules only while on, /accept only until agreed", function()
  rfresh(nil)
  esOnChat(2, "Bob", "/help")
  eq(has(to(2), "/rules"), false)
  rfresh(RULES)
  esOnChat(2, "Bob", "/help")
  assert(has(to(2), "/rules  -  Show the server rules"), table.concat(to(2), " | "))
  assert(has(to(2), "/accept  -  Agree to the server rules"))
  esOnChat(2, "Bob", "/accept")
  chats = {}
  later(5)
  esOnChat(2, "Bob", "/help")
  assert(has(to(2), "/rules  -  Show the server rules"))
  eq(has(to(2), "/accept"), false)
end)

test("rules 11: a big rulesok.tsv is loaded, compacted only while on; at most 20000 names", function()
  rfresh(RULES)
  local rows = {}
  for i = 1, 85000 do rows[#rows + 1] = "p" .. (i % 1000) .. "\t1\t" .. (1764750000 + i) .. "\n" end
  rows[#rows + 1] = "p7\t2\t1764900000\n"
  rows[#rows + 1] = "bad row\n" .. "p8\tx\t1\n"
  local big = table.concat(rows)
  assert(#big > 1400000, #big)
  rules(RULES:gsub("on=on", "on=off"))
  R.read(os.time())
  write("rulesok.tsv", big)
  local size = #read("rulesok.tsv")
  R.load()
  eq(R.ok.p7, 2, "the last row wins")
  eq(R.ok.p999, 1)
  eq(#read("rulesok.tsv"), size, "rewritten while off")
  rules(RULES)
  R.read(os.time())
  R.load()
  local text = read("rulesok.tsv")
  eq(select(2, text:gsub("\n", "")), 1000, "one row per name")
  assert(text:find("p7\t2\t1764900000\n", 1, true))
  R.load()
  eq(R.ok.p7, 2) eq(R.ok.p0, 1)
  rows = {}
  for i = 1, 25000 do rows[#rows + 1] = "n" .. i .. "\t1\t" .. (1764750000 + i) .. "\n" end
  write("rulesok.tsv", table.concat(rows))
  R.load()
  local n = 0
  for _ in pairs(R.ok) do n = n + 1 end
  eq(n, 20000)
  eq(R.ok.n25000, 1) eq(R.ok.n5001, 1) eq(R.ok.n5000, nil, "an old name kept")
  os.remove(DIR .. "rulesok.tsv")
  R.ok = {}
end)

test("rules 12: /rules twice within 10 s shows one list", function()
  rfresh(RULES)
  esOnChat(2, "Bob", "/rules")
  eq(esOnChat(2, "Bob", "/rules"), 1)
  eq(count(to(2), "Server rules:"), 1)
  eq(count(to(2), ACCEPT), 1)
  later(10)
  esOnChat(2, "Bob", "/rules")
  eq(count(to(2), "Server rules:"), 2)
end)

test("rules 12b: esModTick runs the reminders; an error is logged once and the tick goes on", function()
  rfresh(RULES)
  R.due[2] = { at = 0, full = true, left = 3 }
  esModTick()
  eq(count(to(2), "Server rules:"), 1)
  local keep, out = R.tick, {}
  R.tick = function() error("boom") end
  R.failed = false
  print = function(s) out[#out + 1] = s end
  esModTick() esModTick()
  print = _print
  R.tick = keep
  eq(#out, 1)
  assert(out[1]:find("^EasyServerStats: server rules failed: "), out[1])
end)

local BAN = "You are banned from this server forever. Reason: cheating"      -- as before 1.24.0: no full stop after a reason
local BANN = BAN .. "."                   -- with an appeal note after it
local function ap(text) if text then write("appeals.txt", text) else os.remove(DIR .. "appeals.txt") end G.ap.at = -1e12 end

test("ban note 13/14: only the reason column is shown; without appeals.txt the text is as before", function()
  ap(nil)
  write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\nDave\t0\t\tBoss\t1764700000\nOld\t0\tthree columns\n")
  eq(esOnAuth("Mallory", "", false, {}), BAN)
  eq(esOnAuth("Dave", "", false, {}), "You are banned from this server forever.")
  eq(esOnAuth("old", "", false, {}), "You are banned from this server forever. Reason: three columns")
end)

test("ban note 14b: a guest with a banned name never gets the code", function()
  ap("on=on\nhow=hand\ncode=Mallory\tK7QM4ZP2\tnone\t\n")
  eq(esOnAuth("Mallory", "", true, {}), BAN)
  eq(esOnAuth("Mallory", "", false, {}), BANN .. " Appeal code: K7QM4ZP2 - send it to the server's team.")
end)

test("rules 14c: a line that isn't a command reaches the layer inside unchanged (2 stays 2, 1 at the guard)", function()
  rfresh(RULES)
  local seen, undo = spy(2)
  eq(G.prev.looksChat(2, "Bob", "hello there", nil, nil), 2, "the rules' layer (just inside the titles)")
  eq(esOnChat(2, "Bob", "hi all"), 1)
  eq(esOnChat(2, "Bob", "/8ball"), 1)
  undo()
  eq(seen[1][2], "hello there") eq(seen[1][3], nil)
  eq(seen[#seen][2], "/8ball") eq(seen[#seen][3], nil)
end)

test("ban note 15: every state and way to appeal", function()
  local cases = {
    { "how=discord\ncode=Mallory\tK7QM4ZP2\tnone\t\n", " Appeal code: K7QM4ZP2 - use /appeal in the server's Discord." },
    { "how=discord\ncontact=discord.gg/example\ncode=Mallory\tK7QM4ZP2\tnone\t\n",
      " Appeal code: K7QM4ZP2 - use /appeal in the server's Discord (discord.gg/example)." },
    { "how=hand\ncode=Mallory\tK7QM4ZP2\tnone\t\n", " Appeal code: K7QM4ZP2 - send it to the server's team." },
    { "how=hand\ncontact=a@b.c\ncode=Mallory\tK7QM4ZP2\tnone\t\n", " Appeal code: K7QM4ZP2 - send it to the server's team (a@b.c)." },
    { "how=discord\ncode=Mallory\tK7QM4ZP2\topen\t\n", " Your appeal (code K7QM4ZP2) is waiting for an answer." },
    { "how=discord\ncode=Mallory\tK7QM4ZP2\trefused\t\n", " Your appeal was refused." },
    { "how=discord\ncode=Mallory\tK7QM4ZP2\trefused\tPlease read the rules first.\n", " Your appeal was refused: Please read the rules first." },
    { "how=discord\ncode=Mallory\tK7QM4ZP2\tshortened\t\n", " Your ban was made shorter after your appeal." },
    { "how=discord\ncode=Mallory\tK7QM4ZP2\tshortened\tOne more chance.\n", " Your ban was made shorter after your appeal: One more chance." },
  }
  for i, c in ipairs(cases) do
    ap("# Managed by the BeamMP EasyServer dashboard (Players -> Ban appeals). Keep it private.\non=on\n" .. c[1])
    eq(esOnAuth("Mallory", "", false, {}), BANN .. c[2], "case " .. i)
  end
  ap("on=off\nhow=hand\ncode=Mallory\tK7QM4ZP2\tnone\t\n")
  eq(esOnAuth("Mallory", "", false, {}), BAN, "off")
  ap("on=on\nhow=hand\ncode=Dave\tQ2W9ZZ4P\tnone\t\n")
  eq(esOnAuth("Mallory", "", false, {}), BAN, "another name's code")
end)

test("ban note 16: odd appeals.txt lines are skipped, at most 5000 codes", function()
  local t = { "on=on", "how=sideways", "contact=" .. string.rep("x", 400) .. "\1",
              "code=Mallory\tK7QM4Z\tnone\t", "code=Mallory\tK7QM4ZP2\tgone\t", "code=Mallory\tK7QM4ZPI\tnone\t",
              "code=\tK7QM4ZP2\tnone\t" }
  for i = 1, 10000 do t[#t + 1] = string.format("code=P%d\tAAAA222%d\tnone\t\0\27x", i, i % 8 + 2) end
  ap(table.concat(t, "\n") .. "\n")
  eq(esOnAuth("Mallory", "", false, {}), BAN, "a bad code shown")
  local n = 0
  for _ in pairs(G.ap.codes) do n = n + 1 end
  eq(n, 5000)
  eq(G.ap.how, "hand")
  eq(#G.ap.contact, 320)
  write("bans.txt", "P3\t0\tx\n")
  ap(table.concat(t, "\n") .. "\n")
  local why = esOnAuth("P3", "", false, {})
  eq(why, "You are banned from this server forever. Reason: x. Appeal code: AAAA2225 - send it to the server's team (" .. string.rep("x", 320) .. ").")
  ap("on=on\ncode=Mallory\tK7QM4ZP2\trefused\t" .. string.rep("\208\175", 300) .. "\n")
  write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\n")
  why = esOnAuth("Mallory", "", false, {})
  local ans = why:match("refused: (.*)$")
  eq(#ans, 480) assert(utf8.len(ans), "a broken letter")
end)

test("ban note 17: an error in the appeals reader still refuses, without a note", function()
  ap("on=on\nhow=hand\ncode=Mallory\tK7QM4ZP2\tnone\t\n")
  local keep = G.ap.read
  G.ap.read = function() error("boom") end
  eq(esOnAuth("Mallory", "", false, {}), BAN)
  G.ap.read = keep
  ap(nil)
  eq(esOnAuth("Mallory", "", false, {}), BAN)
  eq(exists("appeals.txt"), false)
end)

test("rules 5b: strict - a guest using an admin's name is blocked; nothing is written for that guest", function()
  rfresh(RULES:gsub("strict=off", "strict=on"))
  esOnAuth("Boss", "", true, {})
  eq(G.isGuest(3), true)
  eq(esVehSpawn(3, 1, spawnData(3, 1, "etk800")), 1, "a guest named Boss passed as an admin")
  esOnChat(3, "Boss", "/accept")
  eq(esVehSpawn(3, 2, spawnData(3, 2, "etk800")) == 1, false, "blocked after the guest's /accept")
  eq(exists("rulesok.tsv"), false, "a row for a guest")
  esMsgLeft(3)
  later(11)
  esOnAuth("Boss", "", false, {})
  eq(esVehSpawn(3, 3, spawnData(3, 3, "etk800")) == 1, false, "the real admin was blocked")
end)

rfresh(nil)
players = keepPlayers
for _, f in ipairs(FILES) do
  if keepFiles[f] then write(f, keepFiles[f]) else os.remove(DIR .. f) end
end
G.eco.cfgAt = -1e9
R.at, G.ap.at = -1e12, -1e12
later(20)
os.time = rt
end

-- ------------------------------------------------------------------ 1.24.0 final pass
-- (where the 1.24.0 items meet; a do-block: this file's main part has its own limit of 200 local variables)
do
local G = esTestG
local R, A, B, E = G.rules, G.afk, G.bounty, G.eco
local rt, keepPlayers, keepDrop = os.time, players, MP.DropPlayer
local FILES = { "moderation.txt", "vehicles.txt", "rules.txt", "rulesok.tsv", "appeals.txt", "bans.txt", "afk.txt",
                "money.txt", "games.txt", "bounties.txt", "bounties.tsv", "wallet.tsv", "garage.tsv", "walletops.tsv",
                "wallet.tsv.tmp", "garage.tsv.tmp", "bounties.tsv.tmp" }
local function fexists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local keepFiles = {}
for _, f in ipairs(FILES) do
  keepFiles[f] = fexists(f) and read(f) or false
  os.remove(DIR .. f)
end
local fclock = realTime() + 400000000       -- past every clock above, so every reader reads again
os.time = function(t) if t then return realTime(t) end return fclock end
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss" }
write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\n")
write("money.txt", "on=off\n") E.cfgAt = -1e9
fclock = fclock + 20
esOnAuth("Bob", "", false, {}) esOnAuth("Boss", "", false, {}) esOnAuth("Alice", "", false, {})
local function rules(text)
  if text then write("rules.txt", text) else os.remove(DIR .. "rules.txt") end
  os.remove(DIR .. "rulesok.tsv")
  R.at, R.ok, R.guest, R.due, R.said, R.shown, R.sig = -1e12, {}, {}, {}, {}, {}, ""
  R.read(os.time())
  R.due = {}
end
local STRICT = "on=on\nv=1\nstrict=on\nline=No ramming.\n"

test("final 1: a rule of 150 letters in any script reaches the players whole, and so does an 80-letter contact", function()
  local cyr, cjk, emo = string.rep("\208\175", 150), string.rep("\228\184\173", 150), string.rep("\240\159\154\151", 150)
  rules("on=on\nv=1\nstrict=off\nline=" .. cyr .. "\nline=" .. cjk .. "\nline=" .. emo .. "\n")
  eq(R.on, true)
  eq(R.lines[1], cyr, "150 Cyrillic letters cut") eq(R.lines[2], cjk, "150 CJK letters cut") eq(R.lines[3], emo, "150 emoji cut")
  local BAN = "You are banned from this server forever. Reason: cheating. Appeal code: K7QM4ZP2 - send it to the server's team ("
  write("bans.txt", "Mallory\t0\tcheating\tBoss\t0\n")
  for _, contact in ipairs({ string.rep("\208\175", 80), string.rep("\228\184\173", 80), string.rep("\240\159\154\151", 80) }) do
    write("appeals.txt", "on=on\nhow=hand\ncontact=" .. contact .. "\ncode=Mallory\tK7QM4ZP2\tnone\t\n")
    G.ap.at = -1e12
    eq(esOnAuth("Mallory", "", false, {}), BAN .. contact .. ").", "an 80-letter contact cut")
  end
  os.remove(DIR .. "appeals.txt") os.remove(DIR .. "bans.txt") G.ap.at = -1e12
  rules(nil)
end)

-- strict rules and AFK kick (3 minutes, always): Bob has no car; the look runs every 5 s with the reminders
local function afkRun(untilS, accept)
  local dropT, warnT, t0 = nil, nil, fclock
  local keepC = A.c
  A.c = { on = true, minutes = 3, when = "always", reserved = false }
  A.p, A.anc, A.boot, A.lastDrop = { [2] = { at = t0 } }, {}, true, -1000
  MP.DropPlayer = function(id) if id == 2 and not dropT then dropT = fclock - t0 end end
  G.rules.joined(2)
  chats = {}
  for s = 5, untilS, 5 do
    fclock = t0 + s
    if accept == s then esOnChat(2, "Bob", "/accept") end
    R.tick(fclock)
    G.cars = {}
    G.afk.look(fclock)
    if not warnT then for _, x in ipairs(to(2)) do if x:find("Move your car", 1, true) then warnT = s end end end
  end
  A.c, A.p, A.anc, A.boot = keepC, {}, {}, false
  MP.DropPlayer = keepDrop
  fclock = fclock + 1000
  return dropT, warnT
end

test("final 2: strict rules keep a new player off the AFK clock while the reminders run; /accept starts it", function()
  -- not strict: the normal clock (dropped at 3 minutes)
  rules((STRICT:gsub("strict=on", "strict=off")))
  local d, w = afkRun(300)
  eq(d, 180) eq(w, 120)
  -- strict, never agrees: nothing until the last reminder is over (486 s), then the normal clock
  rules(STRICT)
  d, w = afkRun(900)
  assert(w and w >= 480 + 120, "warned at " .. tostring(w) .. " s while the reminders still ran")
  assert(d and d >= 480 + 180 and d <= 490 + 200, "dropped at " .. tostring(d) .. " s")
  -- strict, agrees after 200 s: the clock starts at /accept
  rules(STRICT)
  d, w = afkRun(600, 200)
  eq(w, 200 + 120) eq(d, 200 + 180)
  eq(R.agreed(2), true)
  -- an error in the rules never makes a player exempt
  local keep = R.blocked
  R.blocked = function() error("boom") end
  R.due[2] = { at = fclock + 100, full = false, left = 3 }
  eq(G.afk.exempt(2, "bob"), false)
  R.blocked = keep
  rules(nil)
end)

test("final 3: a refused edit of the delivery job's car ends the job (BeamMP deleted the car)", function()
  rules(nil)
  local keepPrev, keepEnd = G.prev.jobEdited, G.job.lastEnd[2]
  local function job() return { vid = 3, model = "etk800", cargo = "crates", from = { name = "A" }, to = { name = "B" } } end
  G.job.run[2] = job()
  G.prev.jobEdited = function() return 1 end
  chats = {}
  local ok, r = pcall(esVehEdited, 2, 3, spawnData(2, 3, "pickup"))
  G.prev.jobEdited = keepPrev
  local left = G.job.run[2]
  G.job.run[2] = nil
  assert(ok, r)
  eq(r, 1)
  eq(left, nil, "the job runs on with a deleted car")
  eq(to(2)[1], "Your car was removed, so the cargo is gone - job cancelled.")
  -- a refused edit of another car leaves the job alone
  G.job.run[2] = job()
  G.prev.jobEdited = function() return 1 end
  ok, r = pcall(esVehEdited, 2, 4, spawnData(2, 4, "pickup"))
  G.prev.jobEdited = keepPrev
  local still = G.job.run[2]
  G.job.run[2], G.job.lastEnd[2] = nil, keepEnd
  assert(ok, r)
  assert(still, "the job ended for another car")
end)

test("final 4: vehicles.txt is read again after the clock stepped back", function()
  rules(nil)
  G.job.run[2] = nil
  write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\n")
  fclock = fclock + 100
  eq(esVehSpawn(2, 11, spawnData(2, 11, "etk800")) == 1, false)
  fclock = fclock - 3600
  write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\nblock=etk800\n")
  eq(esVehSpawn(2, 12, spawnData(2, 12, "etk800")), 1, "the new block waited for the clock")
  write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\n")
  fclock = fclock + 3600 + 100
end)

-- credits on with 1000 for Alice, Bob and Boss, bounties on, no bounty files
local function bfresh()
  for _, f in ipairs({ "bounties.tsv", "wallet.tsv", "garage.tsv", "walletops.tsv" }) do os.remove(DIR .. f) end
  write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=on\nseasons=off\n") G.cfgNow()
  write("money.txt", "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\n") E.cfgAt = -1e9
  E.load()
  E.quote, E.stamp = {}, {}
  E.readCfg(os.time())
  for _, n in ipairs({ "Alice", "Bob", "Boss" }) do
    local r = E.wallet(n, true)
    r.bal, r.owner = 1000, 1000
  end
  E.dirty = true
  E.save(true)
  write("bounties.txt", "on=on\nmin=50\nmax=500\nfee=10\nper_placer=3\nper_target=3\nhours=72\ncap_day=500\nplayers=3\n")
  B.cfgAt = -1e9
  B.load()
  B.stamp, B.quote, B.offSeen, B.later = {}, {}, 0, {}
  B.readCfg(os.time())
  B.minT, B.expT = -1e9, -1e9
  G.cnr = nil
end
local function bounty(id, by, on, t)
  B.open[#B.open + 1] = { id = id, by = by, on = on, held = 90, fee = 10, t = t, untilT = t + 600 }
  B.dirty = true
  assert(B.save(true), "bounties.tsv not written")
end

test("final 5: 'reset credits' while bounties.tsv is damaged still drops the open bounties once the file reads again", function()
  bfresh()
  local now = os.time()
  bounty("abcdef12", "Alice", "Bob", now)
  local good = read("bounties.tsv")
  write("bounties.tsv", "#v\t1\nb\tabcdef123456\tAlice\tBob\t90\t10\t1\t2\n")
  B.load()
  eq(B.paused, true)
  write("walletops.tsv", string.format("%d\t1\treset\t\t\tcredits\tBoss\n", E.seq + 1))
  E.opsT = -1e9
  tick()
  eq(next(E.w), nil, "the wallets weren't emptied")
  write("bounties.tsv", good)                -- restored from a copy
  fclock = fclock + 11
  B.cfgAt, B.minT = -1e9, -1e9
  tick()
  eq(B.paused, false)
  eq(#B.open, 0, "a bounty from before the reset is open again")
  eq(read("bounties.tsv"):find("\nb\t", 1, true), nil, "bounties.tsv still holds it")
  fclock = now + 700                         -- past its end: nothing to give back, no wallet made
  B.minT, B.expT = -1e9, -1e9
  tick()
  eq(next(E.w), nil, "a wallet made again by a refund")
end)

test("final 6: a bounty stays open when the cop can't get a wallet", function()
  bfresh()
  players[4] = "Carol"
  esOnAuth("Carol", "", false, {})
  local now = os.time()
  bounty("abcdef34", "Alice", "Bob", now - 10)
  local k = { state = "on", role = { [4] = "cop", [2] = "robber", [1] = "robber" }, startT = now - 5 }
  local keepMax = E.MAX.wallets
  E.MAX.wallets = E.nw
  chats = {}
  B.claim(k, 4, 2)
  E.MAX.wallets = keepMax
  eq(#B.open, 1, "the bounty was used up with nothing paid")
  eq(E.w.carol, nil)
  -- with room: paid
  B.claim(k, 4, 2)
  eq(#B.open, 0) eq(E.w.carol and E.w.carol.bal, 90)
  players[4] = nil
end)

test("final 7: an error in an inner timer layer is printed once; the bounty minute still runs", function()
  local keepJob, out = G.prev.jobTick, {}
  G.prev.jobTick = function() error("boom") end
  print = function(s) out[#out + 1] = s end
  B.minT = -1e9
  local ok, err = pcall(esGameTick)
  local minT = B.minT
  fclock = fclock + 1
  local ok2 = pcall(esGameTick)
  print = _print
  G.prev.jobTick = keepJob
  assert(ok and ok2, err)
  eq(minT, fclock - 1, "the bounty minute stopped")
  eq(#out, 1, "printed " .. #out .. " times")
  assert(out[1]:find("^EasyServerStats: the timer failed: "), out[1])
  fclock = fclock + 1
  tick()
  eq(G.tickErr.bounty, nil) eq(G.tickErr.afk, nil)
end)

test("final 8: a spawn refused by strict rules never reaches the car checks: no spawn event, no cooldown, no prop count", function()
  write("money.txt", "on=off\n") E.cfgAt = -1e9
  rules(STRICT)
  local keepGPV = MP.GetPlayerVehicles
  MP.GetPlayerVehicles = function() return nil end      -- Bob has nothing out
  write("vehicles.txt", "on=on\ncooldown=30\nspam=0\nexempt=on\nmaxprops=1\nkind=cones\tprop\n")
  fclock = fclock + 20
  G.vlim.cars, G.vlim.said = {}, {}
  local function spawns()
    if not fexists("events.log") then return 0 end
    return select(2, read("events.log"):gsub('"ev":"spawn","name":"Bob"', ""))
  end
  local before = spawns()
  chats = {}
  eq(esVehSpawn(2, 21, spawnData(2, 21, "cones")), 1, "strict let a car through")
  eq(G.vlim.cars[2], nil, "the refused prop was counted")
  eq(spawns(), before, "a refused spawn was logged as a spawn")
  esOnChat(2, "Bob", "/accept")
  chats = {}
  local r = esVehSpawn(2, 22, spawnData(2, 22, "cones"))
  local told = table.concat(to(2), " | ")
  MP.GetPlayerVehicles = keepGPV
  write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\n")
  fclock = fclock + 40
  G.vlim.cars, G.vlim.said = {}, {}
  rules(nil)
  eq(r, 0, "the refused spawn started the cooldown or used up the prop limit: " .. told)
  eq(spawns(), before + 1)
end)

for _, f in ipairs(FILES) do
  if keepFiles[f] then write(f, keepFiles[f]) else os.remove(DIR .. f) end
end
players = keepPlayers
MP.DropPlayer = keepDrop
R.at, G.ap.at, E.cfgAt, B.cfgAt = -1e12, -1e12, -1e9, -1e9
R.due, R.ok = {}, {}
B.later = {}
G.cnr = nil
G.cfgNow()
os.time = rt
end

-- ------------------------------------------------------------------ roleplay (1.25.0): rules core (WP1)
-- (a do-block: this file's main part has its own limit of 200 local variables)
do
local G = esTestG
local R, E = G.rp, G.eco
local rt, keepPlayers = os.time, players
local keepPos, keepVeh, keepGuest, keepRemove = MP.GetPositionRaw, MP.GetPlayerVehicles, MP.IsPlayerGuest, MP.RemoveVehicle
local keepMap = esTestLap.map
local FILES = { "roleplay.txt", "rpzones.tsv", "rpzones.tsv.tmp", "moderation.txt", "vehicles.txt", "tools.txt", "money.txt",
                "wallet.tsv", "garage.tsv", "walletops.tsv", "wallet.tsv.tmp", "garage.tsv.tmp", "rules.txt", "games.txt",
                "afk.txt", "jobs.txt" }
local function fexists(name) local f = io.open(DIR .. name, "r") if f then f:close() end return f ~= nil end
local keepFiles = {}
for _, f in ipairs(FILES) do
  keepFiles[f] = fexists(f) and read(f) or false
  os.remove(DIR .. f)
end
local rclock = realTime() + 600000000       -- past every clock above, so every reader reads again
os.time = function(t) if t then return realTime(t) end return rclock end
players = { [1] = "Alice", [2] = "Bob", [3] = "Boss", [4] = "Carol", [5] = "Eve" }
MP.IsPlayerGuest = function(pid) return pid == 5 end                -- Eve is a guest
esTestLap.map = "testmap"
write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
write("vehicles.txt", "on=off\n")
write("tools.txt", "tp=on\ntp_cd=0\nrepair=free\n")
write("games.txt", "race=on\ncnr=on\ntraps=off\nbadges=off\nseasons=off\n") G.cfgNow()
G.rules.at, G.rules.on = -1e12, false
G.job.run = {}
for _, n in ipairs({ "Alice", "Bob", "Boss", "Carol" }) do esOnAuth(n, "", false, {}) end
-- the cars: pid -> { x, y, z, tim, v = km/h, dir }; every tick the car moves v for one second of its clock, back and
-- forth (so it stays where it is put)
local car = {}
local removed = 0
local keepInGame, busy = G.inGame, {}             -- busy[pid]: in a race (paused from roleplay)
G.inGame = function(pid) if busy[pid] then return "a race" end return keepInGame(pid) end
MP.RemoveVehicle = function() removed = removed + 1 end
MP.GetPlayerVehicles = function(pid)
  local c = car[pid]
  if not c then return {} end
  local out = {}
  for _, vid in ipairs(c.vids or { 0 }) do out[vid] = spawnData(pid, vid, "etk800") end
  return out
end
MP.GetPositionRaw = function(pid, vid)
  local c = car[pid]
  if not c or vid ~= (c.vids or { 0 })[1] then return nil end
  return { pos = { c.x, c.y, c.z }, vel = { c.v / 3.6, 0, 0 }, tim = c.tim }
end
local function put(pid, x, y, v) car[pid] = { x = x, y = y or 0, z = 0, tim = 100, v = v or 0, dir = 1 } end
local function tick(n)
  for _ = 1, (n or 1) do
    rclock = rclock + 1
    for _, c in pairs(car) do
      c.tim = c.tim + 1
      c.x = c.x + c.dir * c.v / 3.6
      c.dir = -c.dir
    end
    esGameTick()
  end
end
local function said(id) return table.concat(to(id), " | ") end
local function n(text, s) local c, i = 0, 1 while true do local a, b = text:find(s, i, true) if not a then return c end c, i = c + 1, b + 1 end end
local function log() return read("events.log") end
local function bal(name) local r = E.w[name:lower()] return r and r.bal or 0 end
local function count(l) return #R.recent(l, rclock) end
local function rpSent(id) local out = {} for _, c in ipairs(client) do if c.id == id and c.ev == "esRp" then out[#out + 1] = c.data end end return out end
local function cmd(id, msg)                 -- past the 2-second stamp; what the player was told, and esOnChat's answer
  rclock = rclock + 3
  chats = {}
  local r = esOnChat(id, players[id], msg)
  return said(id), r
end
local MONEY = "on=on\nminute=0\nstart=0\ncap_play=240\ncap_games=500\n"
local function credits(text)
  for _, f in ipairs({ "wallet.tsv", "garage.tsv", "walletops.tsv", "wallet.tsv.tmp", "garage.tsv.tmp" }) do os.remove(DIR .. f) end
  if text then write("money.txt", text) else os.remove(DIR .. "money.txt") end
  E.cfgAt = -1e9
  E.load()
  E.readCfg(rclock)
  if text and text:find("on=on", 1, true) then
    for _, nm in ipairs({ "Alice", "Bob", "Boss", "Carol" }) do
      local r = E.wallet(nm, true)
      r.bal, r.owner = 1000, 1000
    end
    E.dirty = true
    E.save(true)
  end
end
-- the zone Main (dashboard-made): x 0, y 0, radius 300 m, 50 km/h on this map
local MAIN = "zone=zmain01\tMain\ttestmap\t0\t0\t0\t300\t50\n"
local CFG = "# Managed by the dashboard (Games -> Roleplay)\non=on\nduty=list\ncop=Carol\n" .. MAIN
-- this roleplay.txt (nil = none), no rpzones.tsv, nothing in memory, no cars
local function fresh(text)
  if text then write("roleplay.txt", text) else os.remove(DIR .. "roleplay.txt") end
  os.remove(DIR .. "rpzones.tsv")
  R.c = { on = false, file = false }
  R.clear()
  R.hello, R.sent, R.zgame, R.zbad, R.zones, R.failed, R.secT, R.pruneT = {}, {}, {}, false, {}, false, -1000, -1000
  R.cfgAt = -1e12
  car = {}
  G.job.run, busy = {}, {}
  rclock = rclock + 100
  for _, r in pairs(E.w) do r.bal = 1000 end
  R.readCfg(rclock)
  G.cars, G.last = {}, {}
  chats, client = {}, {}
end
-- the names in the stats folder (the plugin's folder in this test)
local function listing()
  local dir = DIR:sub(1, -2)
  local how = package.config:sub(1, 1) == "\\" and ('dir /b "' .. dir:gsub("/", "\\") .. '"') or ('ls -A "' .. dir .. '"')
  local p = io.popen(how)
  local t = p:read("a")
  p:close()
  local names = {}
  for x in t:gmatch("[^\r\n]+") do names[#names + 1] = x end
  table.sort(names)
  return table.concat(names, "\n")
end

credits(MONEY)

test("roleplay 1: off (no roleplay.txt) - commands not handled, nothing written, no fines, one esRp of zeros on hello", function()
  fresh(nil)
  local files, ev = listing(), log()
  for _, x in ipairs({ { "duty", "" }, { "zone", "new Main 50" }, { "zones", "" }, { "rp", "" } }) do
    eq(R.cmd(4, x[1], x[2]), nil, "/" .. x[1] .. " handled while off")
  end
  put(3, 0, 0, 0)
  local _, r = cmd(3, "/zone new Main 50")
  assert(r == nil or not said(3):find("Zone", 1, true), "answered as a zone: " .. said(3))
  eq(fexists("rpzones.tsv"), false, "made a zone while off")
  put(2, 0, 0, 160)                                  -- 160 km/h where a zone would be
  tick(70)
  for _ = 1, 6 do esOnReset(2, 0) end
  eq(esVehSpawn(2, 1, spawnData(2, 1, "etk800")), 0)
  esVehEdited(2, 0, spawnData(2, 0, "etk800"))
  tick(5)
  eq(n(said(2), "Speeding"), 0) eq(n(said(2), "Reset"), 0) eq(n(said(2), "wanted"), 0)
  eq(bal("Bob"), 1000, "a fine while off")
  eq(next(R.resets), nil, "counted resets while off") eq(next(R.want), nil)
  esToolsHello(2)
  eq(table.concat(rpSent(2), " "), '{"b":0,"ai":0,"pol":0,"hw":0,"gh":0}', "hello while off")
  client = {}
  esToolsHello(2) tick(20)
  eq(#rpSent(2), 0, "sent again while off")
  eq(listing(), files, "the stats folder changed while off")
  eq(log():sub(#ev + 1):find('"ev":"rp', 1, true), nil, "a roleplay event while off")
end)

test("roleplay 2: settings - bad numbers take the default, out of range is clamped, words from the list", function()
  fresh("on=on\ngrace=abc\nfine_speed=99999\nwanted_mins=0\nlimit_all=10\nresets_block=2\nduty=ANYONE\nai_police=nocops\n" ..
        "ram=on\nai=yes\ncop=#bad\ncop=Carol\ncop=carol\ncop=" .. string.rep("x", 33) .. "\nstop_secs=1e2\nfine_hour=0x10\n" ..
        "zone=BAD\tX\ttestmap\t0\t0\t0\t60\t50\nzone=zok0001\tOk\ttestmap\t1e3\t0\t0\t60\t50\nzone=zok0002\tOk2\ttestmap\t5\t0\t0\t999\t5\n")
  local c = R.c
  eq(c.on, true) eq(c.grace, 10) eq(c.fine_speed, 1000) eq(c.wanted_mins, 1) eq(c.limit_all, 30) eq(c.resets_block, 4)
  eq(c.duty, "anyone") eq(c.ai_police, "nocops") eq(c.ram, true) eq(c.ai, false) eq(c.stop_secs, 60) eq(c.fine_hour, 300)
  eq(c.cop.carol, true) eq(c.cop["#bad"], nil)
  local names = 0 for _ in pairs(c.cop) do names = names + 1 end
  eq(names, 1, "a name of 33 letters or a second Carol")
  eq(#c.zone, 1, "a bad zone line was taken") eq(c.zone[1].r, 300, "radius clamped") eq(c.zone[1].lim, 20, "limit clamped")
  fresh("on=on\nlimit_all=0\nresets_block=0\n")
  eq(R.c.limit_all, 0) eq(R.c.resets_block, 0) eq(R.c.duty, "list")
  local many = { "on=on" }
  for i = 1, 250 do many[#many + 1] = "copd=Cop" .. i end
  fresh(table.concat(many, "\n") .. "\n")
  names = 0 for _ in pairs(R.c.copd) do names = names + 1 end
  eq(names, 200, "more than 200 names")
end)

test("roleplay 3: 82 km/h in a 50 zone is fined exactly once a minute (grace and two looks in a row)", function()
  fresh(CFG)
  put(2, 0, 0, 82)
  tick(2)
  eq(n(said(2), "Speeding"), 0, "fined on the first look")
  tick(1)
  eq(said(2), "Speeding: 82 km/h in a 50 zone (Main). Fine: 40 credits.")
  eq(bal("Bob"), 960)
  assert(log():find('"ev":"rpfine","id":"%x+","name":"Bob","n":40,"why":"speeding","by":""'), "no rpfine event")
  tick(59)
  eq(n(said(2), "Speeding"), 1, "a second ticket within 60 s")
  tick(1)
  eq(n(said(2), "Speeding"), 2, "no ticket after 60 s")
  eq(R.lvl("bob"), 0, "32 over made Bob wanted")
  -- the grace: 59 km/h (limit 50 + grace 10) is no ticket, 61 is
  fresh(CFG)
  put(2, 0, 0, 59) tick(10)
  eq(n(said(2), "Speeding"), 0, "fined inside the grace")
  car[2].v = 61 tick(3)
  eq(said(2), "Speeding: 61 km/h in a 50 zone (Main). Fine: 20 credits.")
  -- one fast look between slow ones is no ticket
  fresh(CFG)
  put(2, 0, 0, 40) tick(3)
  for _ = 1, 10 do car[2].v = 90 tick(1) car[2].v = 40 tick(1) end
  eq(n(said(2), "Speeding"), 0, "one look over the limit was fined")
  -- outside every zone with no limit_all: never
  fresh(CFG)
  put(2, 1000, 0, 200) tick(10)
  eq(n(said(2), "Speeding"), 0)
  -- limit_all applies outside the zones
  fresh(CFG .. "limit_all=100\n")
  put(2, 1000, 0, 130) tick(3)
  eq(said(2), "Speeding: 130 km/h where the limit is 100. Fine: 40 credits.")
end)

test("roleplay 4: heavy speeding makes a player wanted; the level drops after 5 minutes; busy players are paused", function()
  fresh(CFG)
  put(2, 0, 0, 95)
  tick(3)
  eq(said(2), "Speeding: 95 km/h in a 50 zone (Main). Fine: 50 credits. | You're now wanted (level 1) for heavy speeding.")
  eq(R.lvl("bob"), 1)
  assert(log():find('"ev":"rpwanted","name":"Bob","lvl":1,"why":"speed"', 1, true), "no rpwanted event")
  car[2].v = 0
  tick(250)
  eq(R.lvl("bob"), 1, "dropped early")
  busy[2] = true                                     -- in a race: the clock waits, nothing is fined
  car[2].v = 120
  tick(120)
  busy[2] = nil
  eq(R.lvl("bob"), 1, "dropped while busy")
  eq(n(said(2), "Speeding"), 1, "fined while busy")
  car[2].v = 0
  chats = {}
  tick(60)
  eq(R.lvl("bob"), 0)
  eq(said(2), "You're no longer wanted.")
  -- level 2 drops to 1 first
  R.want.bob = { lvl = 2, idle = 0 }
  chats = {}
  tick(301)
  eq(said(2), "Wanted level down to 1.")
end)

test("roleplay 5: the 4th reset in an hour costs 25; the hour rolls; the key block goes on and off", function()
  fresh(CFG .. "resets_block=5\n")
  put(2, 2000, 0, 0)
  esToolsHello(2)
  eq(rpSent(2)[1], '{"b":0,"ai":0,"pol":0,"hw":0,"gh":0}')
  for i = 1, 3 do rclock = rclock + 10 esOnReset(2, 0) end
  eq(said(2), "That was your last free reset this hour.")
  eq(bal("Bob"), 1000)
  chats = {}
  rclock = rclock + 10 esOnReset(2, 0)
  eq(said(2), "Reset: 25 credits (over 3 free resets this hour).")
  eq(bal("Bob"), 975)
  chats, client = {}, {}
  rclock = rclock + 10 esOnReset(2, 0)
  eq(said(2), "Reset: 25 credits (over 3 free resets this hour). | Too many resets this hour - resetting is off for you for now.")
  eq(rpSent(2)[1], '{"b":1,"ai":0,"pol":0,"hw":0,"gh":0}', "block not sent")
  local _, r = cmd(2, "/repair")
  eq(r, 1) eq(said(2), "Too many resets this hour - resetting is off for you for now.")
  eq(sent(2, "esRepair"), nil, "repaired while blocked")
  chats, client = {}, {}
  rclock = rclock + 3600
  tick(2)
  eq(said(2), "Resetting is back on for you.")
  eq(rpSent(2)[1], '{"b":0,"ai":0,"pol":0,"hw":0,"gh":0}')
  eq(count("bob"), 0)
  chats = {}
  esOnReset(2, 0)
  eq(said(2), "", "the hour didn't roll")
end)

test("roleplay 6: spawns and edits count as resets, but not the first car after joining or after 5 minutes", function()
  fresh(CFG)
  esOnJoined(2)
  eq(esVehSpawn(2, 0, spawnData(2, 0, "etk800")), 0)
  eq(count("bob"), 0, "the first car counted")
  put(2, 2000, 0, 0)
  car[2].vids = { 0 }
  eq(esVehSpawn(2, 1, spawnData(2, 1, "etk800")), 0)
  eq(count("bob"), 1, "a second car didn't count")
  esVehEdited(2, 0, spawnData(2, 0, "etk800"))
  eq(count("bob"), 2, "an edit didn't count")
  car[2] = nil
  esOnDeleted(2, 0)
  rclock = rclock + 60
  esVehSpawn(2, 2, spawnData(2, 2, "etk800"))
  eq(count("bob"), 3, "delete and spawn again didn't count")
  esOnDeleted(2, 2)
  rclock = rclock + 301
  esVehSpawn(2, 3, spawnData(2, 3, "etk800"))
  eq(count("bob"), 3, "the first car after 5 minutes without one counted")
  -- a spawn the vehicle rules refuse never counts
  write("vehicles.txt", "on=on\ncooldown=0\nspam=0\nexempt=on\nblock=pigeon\n")
  rclock = rclock + 20
  put(2, 2000, 0, 0)
  eq(esVehSpawn(2, 4, spawnData(2, 4, "pigeon")), 1)
  eq(count("bob"), 3, "a refused spawn counted")
  write("vehicles.txt", "on=off\n")
  rclock = rclock + 20
end)

test("roleplay 7: a position jump counts only while wanted (and not twice with its reset)", function()
  fresh(CFG)
  put(2, 2000, 0, 0)
  tick(3)
  car[2].x = 2600 tick(1)                            -- 600 m in one second
  eq(count("bob"), 0, "a jump counted while not wanted")
  R.want.bob = { lvl = 1, idle = 0 }
  tick(3)
  chats = {}
  car[2].x = 3200 tick(1)
  eq(count("bob"), 1, "the jump while wanted")
  eq(R.lvl("bob"), 2)
  eq(said(2), "You're now wanted (level 2) for resetting while wanted. | Fine: 50 credits.")
  esOnReset(2, 0)                                    -- the reset event that came with the jump
  eq(count("bob"), 1, "counted twice")
  rclock = rclock + 5
  esOnReset(2, 0)                                    -- a reset while wanted later: wanted +1 and the arrest fine
  eq(count("bob"), 2) eq(R.lvl("bob"), 3)
  -- 2 s of clock and 150 m is a drive, not a jump
  fresh(CFG)
  R.want.bob = { lvl = 1, idle = 0 }
  put(2, 2000, 0, 0) tick(3)
  car[2].tim = car[2].tim + 1 car[2].x = car[2].x + 150 tick(1)
  eq(count("bob"), 0, "a fast drive was a jump")
end)

test("roleplay 8: /repair is counted once - by its reset, or by the command when no reset comes", function()
  fresh(CFG)
  put(2, 2000, 0, 0)
  local _, r = cmd(2, "/repair")
  eq(r, 1) assert(sent(2, "esRepair"), "not repaired")
  esOnReset(2, 0)
  tick(6)
  eq(count("bob"), 1, "a repair with its reset")
  cmd(2, "/repair")
  tick(2)
  eq(count("bob"), 1, "counted before the 3 s")
  tick(3)
  eq(count("bob"), 2, "a repair without a reset")
end)

test("roleplay 9: /tp is refused while wanted; otherwise the move counts as a reset", function()
  fresh(CFG)
  put(2, 2000, 0, 0) put(1, 3000, 0, 0)
  R.want.bob = { lvl = 1, idle = 0 }
  local out, r = cmd(2, "/tp alice")
  eq(r, 1) eq(out, "You can't teleport while the police want you.")
  eq(#to(1), 0, "Alice was asked")
  R.want.bob = nil
  cmd(2, "/tp alice")
  cmd(1, "/tpaccept")
  assert(sent(2, "esTpTo"), "no teleport")
  tick(5)
  eq(count("bob"), 1, "the teleport didn't count")
  -- Alice accepts after Bob became wanted
  rclock = rclock + 20
  cmd(2, "/tp alice")
  R.want.bob = { lvl = 1, idle = 0 }
  client = {}
  cmd(1, "/tpaccept")
  eq(sent(2, "esTpTo"), nil, "a wanted player teleported")
end)

test("roleplay 10: a guest gets warnings, never pays, never goes on duty", function()
  fresh(CFG .. "duty=anyone\n")
  put(5, 0, 0, 82)
  tick(3)
  eq(said(5), "Speeding: 82 km/h in a 50 zone (Main). This is a warning.")
  car[5] = nil
  for _ = 1, 4 do rclock = rclock + 5 esOnReset(5, 0) end
  assert(said(5):find("Reset: over 3 free resets this hour. This is a warning.", 1, true), said(5))
  eq(E.w.eve, nil, "a wallet for a guest")
  local out = cmd(5, "/duty")
  eq(out, "Guests can't go on police duty - join with a BeamMP account.")
  eq(R.duty[5], nil)
  -- credits off: everyone gets warnings
  credits("on=off\n")
  fresh(CFG)
  put(2, 0, 0, 82) tick(3)
  eq(said(2), "Speeding: 82 km/h in a 50 zone (Main). This is a warning.")
  credits(MONEY)
end)

test("roleplay 11: at most fine_hour credits of fines an hour, then warnings and one line", function()
  fresh(CFG .. "fine_hour=50\n")
  put(2, 0, 0, 82) tick(3)
  eq(bal("Bob"), 960)
  car[2] = nil
  for _ = 1, 4 do rclock = rclock + 5 esOnReset(2, 0) end
  assert(said(2):find("Reset: 10 credits (over 3 free resets this hour).", 1, true), said(2))
  eq(bal("Bob"), 950)
  chats = {}
  rclock = rclock + 5 esOnReset(2, 0)
  eq(said(2), "No more fines for you this hour - but the police can still stop you. | Reset: over 3 free resets this hour. This is a warning.")
  chats = {}
  rclock = rclock + 5 esOnReset(2, 0)
  eq(said(2), "Reset: over 3 free resets this hour. This is a warning.", "the cap line twice")
  eq(bal("Bob"), 950)
end)

test("roleplay 12: /duty - the list, admins, guests, wanted, no car, busy, the most at once, 10 s between switches", function()
  fresh(CFG)
  put(4, 2000, 0, 0) put(1, 2100, 0, 0) put(3, 2200, 0, 0)
  local out, r = cmd(1, "/duty")
  eq(r, 1) eq(out, "Only the server's police can go on duty.")
  chats = {}
  rclock = rclock + 3
  esOnChat(4, "Carol", "/duty")
  eq(said(4), "You're on police duty. Type /duty again to go off duty.")
  eq(said(-1), "Carol is now on police duty.")
  assert(log():find('"ev":"rpduty","name":"Carol"', 1, true), "no rpduty event")
  eq(cmd(4, "/duty"), "Wait a few seconds before asking again.")
  rclock = rclock + 10
  eq(cmd(4, "/duty"), "You're off police duty.")
  eq(R.duty[4], nil)
  rclock = rclock + 10
  eq(cmd(3, "/duty"), "You're on police duty. Type /duty again to go off duty.", "an admin")
  -- the most at once
  fresh(CFG .. "cops_max=1\n")
  put(4, 2000, 0, 0) put(3, 2200, 0, 0)
  cmd(4, "/duty")
  eq(cmd(3, "/duty"), "There are already 1 police on duty.")
  -- no car, wanted, busy
  fresh(CFG)
  eq(cmd(4, "/duty"), "Spawn a car first.")
  put(4, 2000, 0, 0)
  R.want.carol = { lvl = 1, idle = 0 }
  eq(cmd(4, "/duty"), "You can't go on duty while you're wanted.")
  R.want.carol = nil
  busy[4] = true
  eq(cmd(4, "/duty"), "Finish your game first.")
  busy[4] = nil
  -- on duty: a job ends duty; heavy speeding ends duty first, then counts
  cmd(4, "/duty")
  busy[4] = true
  chats = {}
  tick(2)
  busy[4] = nil
  eq(said(4), "You're off police duty.")
  rclock = rclock + 10
  cmd(4, "/duty")
  chats = {}
  car[4] = { x = 0, y = 0, z = 0, tim = 100, v = 95, dir = 1 }
  tick(3)
  eq(said(4), "Speeding: 95 km/h in a 50 zone (Main). Fine: 50 credits. | You're off police duty. | You're now wanted (level 1) for heavy speeding.")
  -- duty=anyone
  fresh(CFG .. "duty=anyone\n")
  put(1, 2100, 0, 0)
  eq(cmd(1, "/duty"), "You're on police duty. Type /duty again to go off duty.")
end)

test("roleplay 13: /zone new, /zones, /zone delete; only admins; zones need room; del= and over= lines", function()
  fresh("on=on\n")
  put(3, 500, 0, 0)
  local out, r = cmd(3, "/zone new Main 50")
  eq(r, 1) eq(out, "Zone Main made here: 50 km/h, 60 m.")
  local text = read("rpzones.tsv")
  assert(text:find("^#v\t1\nz\t%x+\tMain\ttestmap\t500%.00\t0%.00\t0%.00\t60\t50\t%d+\tBoss\n#end\n$"), text)
  eq(cmd(3, "/zone new School 30"), "A zone is already within 60 m of here.")
  car[3].x = 1000
  eq(cmd(3, "/zone new School 30 100"), "Zone School made here: 30 km/h, 100 m.")
  eq(cmd(3, "/zone new School"), "Use /zone new name kmh, or /zone new name kmh radius (20-300 m).")
  eq(cmd(3, "/zone new Far 10"), "Use /zone new name kmh, or /zone new name kmh radius (20-300 m).", "10 km/h")
  eq(cmd(3, "/zone new Far 50 500"), "Use /zone new name kmh, or /zone new name kmh radius (20-300 m).", "500 m")
  eq(cmd(1, "/zone new Mine 50"), "Only admins can make speed zones.")
  eq(cmd(1, "/zones"), "Speed zones here: Main 50 km/h, School 30 km/h")
  -- speeding in a zone made in the game
  put(2, 1000, 0, 60) tick(3)
  eq(said(2), "Speeding: 60 km/h in a 30 zone (School). Fine: 40 credits.")
  car[2] = nil
  eq(cmd(3, "/zone delete Nope"), "No zone called Nope on this map.")
  eq(cmd(3, "/zone delete school"), "Deleted the zone School.")
  eq(cmd(1, "/zones"), "Speed zones here: Main 50 km/h")
  -- the dashboard: over= renames and changes the limit; del= takes it out of rpzones.tsv
  local id = read("rpzones.tsv"):match("\nz\t(%x+)\tMain")
  write("roleplay.txt", "on=on\nover=" .. id .. "\tHigh street\t40\ton\n") R.cfgAt = -1e12
  eq(cmd(1, "/zones"), "Speed zones here: High street 40 km/h")
  write("roleplay.txt", "on=on\nover=" .. id .. "\tHigh street\t40\toff\n") R.cfgAt = -1e12
  eq(cmd(1, "/zones"), "No speed zones on this map.")
  write("roleplay.txt", "on=on\ndel=" .. id .. "\n") R.cfgAt = -1e12
  R.readCfg(rclock)
  eq(read("rpzones.tsv"), "#v\t1\n#end\n", "del= not applied")
  -- another map's zones don't count here
  write("roleplay.txt", "on=on\nzone=zother1\tElse\tothermap\t0\t0\t0\t60\t50\n") R.cfgAt = -1e12
  eq(cmd(1, "/zones"), "No speed zones on this map.")
end)

test("roleplay 14: a damaged rpzones.tsv pauses every zone (one rperror), until it is fixed", function()
  fresh(CFG)
  write("rpzones.tsv", "#v\t1\nz\tzgame01\tGame\ttestmap\t2000\t0\t0\t60\t50\t0\tBoss\n")      -- no #end
  R.cfgAt = -1e12 R.readCfg(rclock)
  eq(R.zbad, true)
  R.cfgAt = -1e12 R.readCfg(rclock)
  eq(n(log(), '"ev":"rperror","file":"rpzones.tsv"'), 1, "rperror not once")
  eq(cmd(1, "/zones"), "Speed zones are paused: the zone file is damaged.")
  eq(cmd(3, "/zone new X 50"), "Speed zones are paused: the zone file is damaged.")
  put(2, 0, 0, 95) tick(3)
  eq(n(said(2), "Speeding"), 0, "fined in a paused zone")
  eq(read("rpzones.tsv"):find("#end", 1, true), nil, "the damaged file was written")
  write("rpzones.tsv", "#v\t1\nz\tzgame01\tGame\ttestmap\t2000\t0\t0\t60\t50\t0\tBoss\n#end\n")
  R.cfgAt = -1e12 R.readCfg(rclock)
  eq(R.zbad, false)
  eq(cmd(1, "/zones"), "Speed zones here: Game 50 km/h, Main 50 km/h")
end)

test("roleplay 15: /rp shows the status; /help lists the commands while on", function()
  fresh(CFG)
  put(4, 2000, 0, 0)
  R.want.bob = { lvl = 1, idle = 0 }
  R.resets.bob = { rclock - 10 }
  eq(cmd(2, "/rp"), "Roleplay: wanted level 1. Resets left this hour: 2. Police on duty: 0.")
  cmd(4, "/duty")
  eq(cmd(4, "/rp"), "Roleplay: you're on police duty. Police on duty: 1. Wanted drivers: 1.")
  local help = cmd(4, "/help")
  assert(help:find("/duty", 1, true) and help:find("/rp", 1, true) and help:find("/zones", 1, true), help)
  assert(not help:find("/zone new", 1, true), "a player sees the admin command")
  help = cmd(1, "/help")
  assert(not help:find("/duty", 1, true), "/duty offered to a player who may not go on duty")
  assert(cmd(3, "/help"):find("/zone new name kmh", 1, true), "the admin command is missing")
  fresh(nil)
  assert(not cmd(4, "/help"):find("/duty", 1, true), "/duty listed while off")
end)

test("roleplay 16: switching off forgets duty, wanted levels and counts; ai=on does nothing yet", function()
  fresh(CFG)
  put(4, 2000, 0, 0)
  cmd(4, "/duty")
  R.want.bob = { lvl = 2, idle = 0 }
  esOnReset(2, 0)
  write("roleplay.txt", "on=off\n") R.cfgAt = -1e12
  tick(2)
  eq(R.c.on, false) eq(next(R.duty), nil) eq(next(R.want), nil) eq(next(R.resets), nil)
  eq(R.cmd(4, "duty", ""), nil)
  -- AI traffic is a later part: the setting is read and kept, nothing happens with it
  fresh(CFG .. "ai=on\nai_each=3\nai_total=12\nai_police=nocops\n")
  eq(R.c.ai, true) eq(R.c.ai_each, 3)
  put(2, 2000, 0, 0)
  esToolsHello(2)
  tick(40)
  eq(table.concat(rpSent(2), " "), '{"b":0,"ai":0,"pol":0,"hw":0,"gh":0}')
  eq(removed, 0, "a car was removed")
  eq(next(R.ai.mark), nil)
end)

test("roleplay 16b (second review): duty on and off says it to everyone and logs rpduty at most once in 5 minutes", function()
  fresh(CFG)
  put(4, 2000, 0, 0)
  local ev, lines = log(), 0
  for _ = 1, 6 do
    rclock = rclock + 10
    eq(cmd(4, "/duty"), "You're on police duty. Type /duty again to go off duty.", "going on duty was refused")
    lines = lines + n(said(-1), "Carol is now on police duty.")
    rclock = rclock + 10
    eq(cmd(4, "/duty"), "You're off police duty.")
  end
  eq(lines, 1, "the line to everyone more than once in 5 minutes")
  eq(n(log():sub(#ev + 1), '"ev":"rpduty"'), 1, "rpduty more than once in 5 minutes")
  -- 5 minutes after the last line: said and logged again; an admin is an officer of their own
  rclock = rclock + 300
  cmd(4, "/duty")
  eq(said(-1), "Carol is now on police duty.")
  put(3, 2200, 0, 0)
  cmd(3, "/duty")
  eq(said(-1), "Boss is now on police duty.")
  eq(n(log():sub(#ev + 1), '"ev":"rpduty"'), 3)
end)

test("roleplay 16c (second review): a roleplay.txt that can't be opened for a moment keeps the settings", function()
  fresh(CFG)
  put(4, 2000, 0, 0)
  cmd(4, "/duty")
  R.want.bob = { lvl = 2, idle = 0 }
  local open = io.open
  local locked = true
  io.open = function(p, m)
    if locked and p == G.F.rpcfg then return nil, p .. ": Permission denied", 13 end
    return open(p, m)
  end
  local ok, err = pcall(function()
    for _ = 1, 3 do R.cfgAt = -1e12 R.readCfg(rclock) end
    eq(R.c.on, true, "a locked file switched roleplay off") eq(R.duty[4] ~= nil, true) eq(R.lvl("bob"), 2)
    locked = false R.cfgAt = -1e12 R.readCfg(rclock)             -- read again: the count starts again
    locked = true
    for _ = 1, 3 do R.cfgAt = -1e12 R.readCfg(rclock) end
    eq(R.c.on, true) eq(R.lvl("bob"), 2)
    R.cfgAt = -1e12 R.readCfg(rclock)                           -- a 4th read in a row: as no file
    eq(R.c.on, false) eq(R.lvl("bob"), 0) eq(next(R.duty), nil)
  end)
  io.open = open
  assert(ok, err)
  -- no file at all: off at once
  fresh(CFG)
  R.want.bob = { lvl = 1, idle = 0 }
  os.remove(DIR .. "roleplay.txt") R.cfgAt = -1e12 R.readCfg(rclock)
  eq(R.c.on, false) eq(R.lvl("bob"), 0)
end)

test("roleplay 17: leaving keeps the wanted level and counts by name for 30 minutes", function()
  fresh(CFG)
  R.want.bob = { lvl = 2, idle = 0 }
  for _ = 1, 2 do rclock = rclock + 5 esOnReset(2, 0) end
  eq(R.lvl("bob"), 3)
  local keep = players[2]
  esOnLeave(2)
  players[2] = nil
  rclock = rclock + 1200 tick(61)
  players[2] = keep
  esOnJoined(2)
  eq(R.lvl("bob"), 3, "forgotten within 30 minutes")
  eq(count("bob"), 2)
  esOnLeave(2)
  players[2] = nil
  rclock = rclock + 1801 tick(61)
  players[2] = keep
  eq(R.lvl("bob"), 0, "kept after 30 minutes")
  eq(R.resets.bob, nil)
end)

test("roleplay 18: an error inside is printed once and the game tick keeps running", function()
  fresh(CFG)
  put(2, 0, 0, 82)
  local keepAt, out, t0 = R.zoneAt, {}, G.ticks
  R.zoneAt = function() error("boom") end
  print = function(s) out[#out + 1] = s end
  local ok, err = pcall(tick, 10)
  print = _print
  R.zoneAt = keepAt
  assert(ok, err)
  eq(G.ticks - t0, 10, "the other handlers stopped")
  eq(#out, 1, "printed " .. #out .. " times")
  assert(out[1]:find("^EasyServerStats: roleplay failed: "), out[1])
  R.failed = false
end)

test("roleplay 19: the look at the cars with 20 players and 3 cars each (timing for the lane report)", function()
  fresh(CFG)
  local many = {}
  for i = 1, 20 do many[i] = "P" .. i end
  local keepP = players
  players = many
  for i = 1, 20 do car[i] = { x = i * 50, y = 0, z = 0, tim = 100, v = 60, dir = 1, vids = { 0, 1, 2 } } end
  local keepRaw = MP.GetPositionRaw
  MP.GetPositionRaw = function(pid, vid)
    local c = car[pid]
    if not c then return nil end
    return { pos = { c.x + vid * 5, c.y, c.z }, vel = { c.v / 3.6, 0, 0 }, tim = c.tim }
  end
  local runs = 200
  local t0 = os.clock()
  for _ = 1, runs do
    for _, c in pairs(car) do c.tim = c.tim + 0.25 c.x = c.x + c.dir * 4 c.dir = -c.dir end
    G.sample()
    R.speedTick(rclock)
  end
  local ms = (os.clock() - t0) * 1000 / runs
  MP.GetPositionRaw = keepRaw
  players = keepP
  eq(#G.cars, 60)
  _print(string.format("roleplay: G.sample + speeding with 20 players x 3 cars: %.3f ms a look", ms))
  assert(ms < 50, "too slow")
end)

test("roleplay 20 (review): two /repair, props and trailers, a reset spam at level 3, an offence restarts the wanted clock", function()
  -- two repairs within 3 s and no reset: both count; two repairs with their two resets: two, never four
  fresh(CFG)
  put(2, 2000, 0, 0)
  cmd(2, "/repair") rclock = rclock - 2 cmd(2, "/repair")
  tick(5)
  eq(count("bob"), 2, "two repairs without resets")
  fresh(CFG)
  put(2, 2000, 0, 0)
  cmd(2, "/repair") rclock = rclock - 2 cmd(2, "/repair")
  esOnReset(2, 0) esOnReset(2, 0)
  tick(5)
  eq(count("bob"), 2, "two repairs with their resets")
  -- a prop or a trailer (the vehicle rules' kind lines) is not a reset; a car is
  write("vehicles.txt", "on=off\nkind=cones\tprop\nkind=tanker\ttrailer\n")
  rclock = rclock + 20
  fresh(CFG)
  put(2, 2000, 0, 0)
  esOnJoined(2)
  esVehSpawn(2, 0, spawnData(2, 0, "etk800"))
  car[2].vids = { 0 }
  esVehSpawn(2, 1, spawnData(2, 1, "cones"))
  esVehSpawn(2, 2, spawnData(2, 2, "tanker"))
  esVehEdited(2, 1, spawnData(2, 1, "cones"))
  eq(count("bob"), 0, "a prop or a trailer counted")
  esVehSpawn(2, 3, spawnData(2, 3, "etk800"))
  eq(count("bob"), 1, "a second car didn't count")
  write("vehicles.txt", "on=off\n")
  rclock = rclock + 20
  -- at level 3 a reset spam writes no more wanted events or lines (the fines stay capped by fine_hour)
  fresh(CFG)
  R.want.bob = { lvl = 3, idle = 0 }
  local before = n(log(), '"ev":"rpwanted"')
  chats = {}
  for _ = 1, 5 do rclock = rclock + 1 esOnReset(2, 0) end
  eq(n(log(), '"ev":"rpwanted"'), before, "a wanted event at level 3")
  eq(n(said(2), "You're now wanted"), 0)
  eq(R.lvl("bob"), 3)
  -- a speeding ticket (under wanted_over) starts the wanted level's clock again
  fresh(CFG)
  R.want.bob = { lvl = 1, idle = 0 }
  put(2, 0, 0, 0)
  tick(200)
  car[2].v = 70
  tick(3)
  eq(n(said(2), "Speeding"), 1)
  car[2].v = 0
  tick(150)
  eq(R.lvl("bob"), 1, "the clock didn't start again after an offence")
  tick(160)
  eq(R.lvl("bob"), 0)
end)

-- ------------------------------------------------------------------ roleplay (1.25.0): police stops and arrests (WP2)
-- Carol (4) is on the police list; Bob (2) drives. Away from the zone Main (x 2000 and on).
local P = {}
-- Carol on duty at x, Bob at bx going v km/h, his helper mod said hello (unless noHello)
function P.setup(bx, v, noHello, cfg)
  fresh(cfg or CFG)
  put(4, 2000, 0, 0)
  cmd(4, "/duty")
  put(2, bx or 2050, 0, v or 0)
  if not noHello then esToolsHello(2) end
  tick(1)                                            -- the first look at the cars
  chats, client = {}, {}
end
-- Bob stops 20 m from Carol and the stop is held
function P.hold()
  car[2].v, car[2].x = 0, car[4].x + 20
  tick(2)                                            -- the first look still sees the move there
end
-- the next stop of the same pair may start: past the pair's 120 s and the officer's 30 s
function P.later() rclock = rclock + 121 end
-- a car whose game says one speed (vel) while it really moves another (positions): G.moved decides
P.raw = MP.GetPositionRaw
function P.lying()
  MP.GetPositionRaw = function(pid, vid)
    local c = car[pid]
    if not c or vid ~= (c.vids or { 0 })[1] then return nil end
    local said = c.lie ~= nil and c.lie or c.v
    return { pos = { c.x, c.y, c.z }, vel = { said / 3.6, 0, 0 }, tim = c.tim }
  end
end

test("roleplay 21: off - /pullover, /po, /ticket and /release are not handled", function()
  fresh(nil)
  for _, c in ipairs({ "pullover", "po", "ticket", "release" }) do eq(R.cmd(4, c, ""), nil, "/" .. c .. " handled while off") end
  fresh(CFG)
  eq(cmd(2, "/pullover"), "Only police on duty can pull drivers over.")
  eq(cmd(2, "/ticket 10"), "You have no stopped driver.")
  eq(cmd(2, "/release"), "You have no stopped driver.")
end)

test("roleplay 22: stop -> held -> ticket: a warning without an offence the server saw, credits with one", function()
  P.setup(2050, 40)
  local out, r = cmd(4, "/pullover")
  eq(r, 1) eq(out, "You're pulling Bob over. Stay close.")
  eq(said(2), "Police! Carol is pulling you over - stop within 20 seconds.")
  assert(log():find('"ev":"rpstop","cop":"Carol","name":"Bob"', 1, true), "no rpstop event")
  eq(cmd(4, "/ticket 30"), "You have no stopped driver.", "a ticket before the driver stopped")
  chats = {}
  P.hold()
  eq(said(4), "Bob stopped. Use /ticket credits, /arrest waits for a wanted driver, or /release.")
  eq(said(2), "You stopped. Wait for the officer.")
  eq(cmd(4, "/ticket 51"), "Use /ticket and a number of credits, up to 50.")
  eq(cmd(4, "/ticket x"), "Use /ticket and a number of credits, up to 50.")
  eq(cmd(4, "/ticket 30"), "No offence on record - this is a warning.")
  eq(said(2), "Carol gave you a warning.")
  eq(bal("Bob"), 1000) eq(R.stop[2], nil, "the stop didn't end")
  -- an offence the server saw (a reset over the free ones): credits
  R.offence("bob", rclock)
  P.later()
  cmd(4, "/po bob")
  P.hold()
  eq(cmd(4, "/ticket 30"), "Ticket given.")
  eq(said(2), "Carol gave you a ticket of 30 credits.")
  eq(bal("Bob"), 970)
  assert(log():find('"ev":"rpfine","id":"%x+","name":"Bob","n":30,"why":"ticket","by":"Carol"'), "no rpfine event")
  -- ticket_free=on: no offence needed
  P.setup(2050, 0, false, CFG .. "ticket_free=on\n")
  cmd(4, "/pullover Bob") P.hold()
  eq(cmd(4, "/ticket 5"), "Ticket given.") eq(bal("Bob"), 995)
  -- credits off: a warning
  credits("on=off\n")
  P.setup(2050, 0)
  R.offence("bob", rclock)
  cmd(4, "/pullover") P.hold()
  eq(cmd(4, "/ticket 30"), "Ticket given.") eq(said(2), "Carol gave you a warning.")
  credits(MONEY)
end)

test("roleplay 23: at most 4 tickets with credits an hour per officer; /release; 120 s held without action releases", function()
  P.setup(2050, 0)
  for i = 1, 5 do
    R.want.bob = { lvl = 1, idle = 0 }                 -- wanted: an offence on record, and no limit of 3 stops a pair
    cmd(4, "/pullover Bob") P.hold()
    local out = cmd(4, "/ticket 10")
    if i <= 4 then eq(out, "Ticket given.", "ticket " .. i) else eq(out, "You've given the most tickets for this hour.") end
    P.later()
  end
  eq(bal("Bob"), 960)
  assert(R.stop[2] and R.stop[2].st == "held", "the refused ticket ended the stop")
  eq(cmd(4, "/release"), "Released Bob.") eq(said(2), "You're free to go.")
  eq(R.stop[2], nil)
  -- a held stop nobody acts on for 120 s
  P.setup(2050, 0)
  cmd(4, "/pullover") P.hold()
  chats = {}
  tick(119)
  assert(R.stop[2], "released early")
  tick(1)
  eq(said(4), "Released Bob.") eq(said(2), "You're free to go.") eq(R.stop[2], nil)
end)

test("roleplay 24: stop -> fled -> wanted 1 -> arrested after 3 s by the car's clock (speed from G.moved)", function()
  P.lying()
  P.setup(2050, 40)
  cmd(4, "/pullover")
  chats = {}
  tick(19)
  eq(said(2), "", "fled early")
  tick(1)
  eq(said(2), "You didn't stop - you're now wanted (level 1).")
  eq(said(4), "Bob didn't stop - they're wanted now.")
  eq(R.lvl("bob"), 1) eq(R.stop[2], nil)
  eq(R.hud(2).st, "fled")
  -- next to Carol, really moving 60 km/h while the game says 0: no arrest
  car[2].x, car[2].v, car[2].lie = 2005, 60, 0
  chats = {}
  tick(6)
  eq(n(said(-1), "arrested"), 0, "arrested on the game's word")
  -- really slow (10 km/h): held 3 s by the car clock, then the arrest
  car[2].x, car[2].v, car[2].lie = 2040, 0, nil tick(1)
  car[2].x, car[2].v = 2005, 10
  tick(1)                                            -- the look that sees it get there is not slow
  tick(3)
  eq(n(said(-1), "arrested"), 0, "arrested before 3 s")
  eq(R.hud(2).held, 2) eq(R.hud(2).need, 3) eq(R.hud(4).who, "Bob")
  client = {}
  tick(1)
  eq(said(-1), "Carol arrested Bob!")
  eq(said(2), "You're under arrest: 50 credits fine. Your car is held for 10 seconds.")
  eq(sent(2, "esRpFz"), "10")
  assert(said(4):find("+20 credits (arrest)", 1, true), said(4))
  eq(bal("Bob"), 950) eq(bal("Carol"), 1020) eq(R.lvl("bob"), 0)
  assert(log():find('"ev":"rparrest","cop":"Carol","name":"Bob","lvl":1,"n":50,"r":20', 1, true), "no rparrest event")
  eq(R.hud(2).st, "jail")
  MP.GetPositionRaw = P.raw
end)

test("roleplay 25: not 'fled' without the helper mod's hello, nor while the car's clock stands still", function()
  P.setup(2050, 40, true)
  cmd(4, "/pullover")
  chats = {}
  tick(21)
  eq(said(2), "The stop ended.") eq(said(4), "The stop ended.") eq(R.lvl("bob"), 0)
  -- the clock stands still (paused game): the deadline moves on
  P.setup(2050, 40)
  P.later()
  cmd(4, "/pullover")
  chats = {}
  for _ = 1, 40 do car[2].tim = car[2].tim - 1 tick(1) end
  assert(R.stop[2], "the stop ended while the clock stood still")
  eq(R.lvl("bob"), 0)
  tick(21)
  eq(R.lvl("bob"), 1, "not fled once the clock ran again")
  -- a still clock for over 2 minutes: the stop just ends
  P.setup(2050, 40)
  cmd(4, "/pullover")
  chats = {}
  for _ = 1, 130 do car[2].tim = car[2].tim - 1 tick(1) end
  eq(R.stop[2], nil) eq(R.lvl("bob"), 0) eq(said(2), "The stop ended.")
  -- driving 150 m away, or off at over 20 km/h after stopping: fled
  P.setup(2050, 0)
  cmd(4, "/pullover")
  tick(1)
  car[2].x = 2120 tick(1)                            -- 70 m a second twice: a drive, not a jump
  eq(R.lvl("bob"), 0)
  car[2].x = 2190 tick(1)
  eq(R.lvl("bob"), 1, "150 m away")
  P.setup(2050, 0)
  cmd(4, "/pullover") P.hold()
  car[2].v = 40 tick(1)
  eq(R.lvl("bob"), 1, "drove off")
end)

test("roleplay 26: leaving during a stop - wanted +1 said on the way back, no credits taken", function()
  P.setup(2050, 0)
  cmd(4, "/pullover") P.hold()
  local keep = players[2]
  chats = {}
  esOnLeave(2)
  players[2] = nil
  eq(said(4), "Bob left during the stop.")
  eq(R.lvl("bob"), 1) eq(bal("Bob"), 1000)
  assert(log():find('"ev":"rpwanted","name":"Bob","lvl":1,"why":"left"', 1, true), "no rpwanted event")
  rclock = rclock + 600 tick(2)
  players[2] = keep
  chats = {}
  esOnJoined(2)
  eq(n(said(2), "You left during a police stop - you're wanted (level 1)."), 1)
  eq(R.lvl("bob"), 1) eq(bal("Bob"), 1000)
  chats = {}
  esOnLeave(2) players[2] = nil
  players[2] = keep esOnJoined(2)
  eq(n(said(2), "You left during a police stop"), 0, "said twice")
  -- without the helper mod's hello: no wanted level
  P.setup(2050, 0, true)
  cmd(4, "/pullover") P.hold()
  esOnLeave(2) players[2] = nil
  players[2] = keep esOnJoined(2)
  eq(R.lvl("bob"), 0, "wanted without the helper mod")
  -- the officer leaves: the stop ends
  P.setup(2050, 0)
  cmd(4, "/pullover")
  keep = players[4]
  esOnLeave(4) players[4] = nil
  eq(n(said(2), "The stop ended."), 1) eq(R.stop[2], nil)
  players[4] = keep
  esOnJoined(4)
end)

test("roleplay 27: the reward comes out of the fine, once per pair in 30 minutes; a broke driver gives nothing", function()
  P.setup(2005, 10)
  local function arrestBob()
    R.want.bob = { lvl = 1, idle = 0 }
    car[2].x = 2005
    tick(5)
  end
  arrestBob()
  eq(n(said(-1), "Carol arrested Bob!"), 1) eq(bal("Carol"), 1020) eq(bal("Bob"), 950)
  tick(11)                                           -- the freeze is over
  arrestBob()
  eq(n(said(-1), "Carol arrested Bob!"), 2) eq(bal("Carol"), 1020, "paid twice in 30 minutes") eq(bal("Bob"), 900)
  rclock = rclock + 1800
  arrestBob()
  eq(bal("Carol"), 1040, "not paid after 30 minutes")
  -- broke: no credits taken, no reward
  rclock = rclock + 1800
  E.w.bob.bal = 0
  chats = {}
  arrestBob()
  eq(said(2), "You're under arrest. Your car is held for 10 seconds.")
  eq(bal("Carol"), 1040, "a reward for a broke driver")
  -- a reward smaller than cop_reward when less was taken
  rclock = rclock + 1800
  E.w.bob.bal = 7
  arrestBob()
  eq(bal("Carol"), 1047)
  -- a guest: never a reward, nothing taken
  P.setup(2050, 0)
  put(5, 2005, 0, 10)
  R.want.eve = { lvl = 2, idle = 0 }
  chats = {}
  tick(5)
  eq(said(5), "You're under arrest. Your car is held for 10 seconds.")
  eq(bal("Carol"), 1000) eq(R.lvl("eve"), 0)
end)

test("roleplay 28: a reset or a jump during the arrest freeze is fleeing again (wanted 1, no extra fine); no /tp", function()
  P.setup(2005, 10)
  R.want.bob = { lvl = 1, idle = 0 }
  tick(5)
  eq(bal("Bob"), 950)
  chats = {}
  eq(cmd(2, "/tp alice"), "You can't teleport while the police want you.")
  rclock = rclock + 1
  esOnReset(2, 0)
  eq(R.lvl("bob"), 1) eq(bal("Bob"), 950)
  eq(said(2), "You can't teleport while the police want you. | You didn't stop - you're now wanted (level 1).")
  -- a jump while held
  P.setup(2005, 10)
  R.want.bob = { lvl = 1, idle = 0 }
  tick(5)
  car[2].v = 0 tick(2)
  car[2].x = 2600 tick(1)
  eq(R.lvl("bob"), 1, "a jump in the freeze")
  eq(bal("Bob"), 950)
  -- after the freeze a reset is a normal reset again
  P.setup(2005, 10)
  R.want.bob = { lvl = 1, idle = 0 }
  tick(5)
  car[2].v = 0
  tick(11)
  esOnReset(2, 0)
  eq(R.lvl("bob"), 0)
end)

test("roleplay 29: 3 stops per pair an hour unless wanted; 30 s per officer; 120 s per pair; two stops at once", function()
  P.setup(2050, 0)
  for _ = 1, 3 do
    eq(cmd(4, "/pullover Bob"), "You're pulling Bob over. Stay close.")
    cmd(4, "/release")
    P.later()
  end
  eq(cmd(4, "/pullover Bob"), "You've stopped Bob enough this hour.")
  R.want.bob = { lvl = 1, idle = 0 }
  eq(cmd(4, "/pullover Bob"), "You're pulling Bob over. Stay close.", "a wanted driver")
  R.want.bob = nil
  cmd(4, "/release")
  rclock = rclock + 3600
  eq(cmd(4, "/pullover Bob"), "You're pulling Bob over. Stay close.", "the hour didn't roll")
  cmd(4, "/release")
  eq(cmd(4, "/pullover Bob"), "Wait 24 seconds before the next stop.")
  rclock = rclock + 30
  eq(cmd(4, "/pullover Bob"), "Wait 84 seconds before the next stop.")
  -- the other rules for the target
  P.setup(2050, 0)
  eq(cmd(4, "/pullover Nobody"), "No player called Nobody is online.")
  eq(cmd(4, "/pullover Carol"), "You can't pull over police on duty.")
  car[2].x = 2200 tick(1)
  eq(cmd(4, "/pullover Bob"), "Bob is too far away (200 m) - get within 80 m.")
  eq(cmd(4, "/pullover"), "Nobody to pull over within 80 m.")
  busy[2], car[2].x = true, 2050
  tick(1)
  eq(cmd(4, "/pullover Bob"), "Bob can't be stopped right now.")
  busy[2] = nil
  put(1, 2060, 0, 0) put(3, 2070, 0, 0)
  tick(1)
  eq(cmd(4, "/pullover"), "You're pulling Bob over. Stay close.", "not the nearest")
  rclock = rclock + 30
  eq(cmd(4, "/pullover Bob"), "Bob is already being stopped.")
  eq(cmd(4, "/pullover"), "You're pulling Alice over. Stay close.")
  rclock = rclock + 30
  eq(cmd(4, "/pullover Boss"), "You're already running two stops.")
  -- a driver in a stop can't go on duty; a game ends the stop
  eq(cmd(2, "/duty"), "Only the server's police can go on duty.")
  write("roleplay.txt", CFG .. "duty=anyone\n") R.cfgAt = -1e12
  eq(cmd(2, "/duty"), "You can't go on duty during a police stop.")
  R.stop[1].dl, R.stop[2].dl = rclock + 100, rclock + 100     -- no deadline in the way
  chats = {}
  busy[1] = true tick(1) busy[1] = nil
  eq(said(1), "The stop ended.") eq(R.stop[1], nil)
  assert(R.stop[2], "Bob's stop ended too")
  -- the officer goes off duty: every stop ends
  rclock = rclock + 10
  eq(cmd(4, "/duty"), "You're off police duty.")
  eq(said(2), "The stop ended.")
  eq(next(R.stop), nil)
end)

test("roleplay 29b (review): 150 m apart is fleeing only when the driver opened the gap, not the officer", function()
  P.setup(2050, 60)
  cmd(4, "/pullover")
  car[2].v = 30 tick(1)                              -- braking in good faith
  car[4].x = 1930 tick(1)
  car[4].x = 1880 tick(1)                            -- Carol drives off: 170 m apart
  eq(R.lvl("bob"), 0, "wanted because the officer drove away")
  eq(R.stop[2], nil) eq(n(said(2), "The stop ended."), 1)
  -- the driver driving off with the officer standing: still fled (roleplay 25)
  P.setup(2050, 0)
  cmd(4, "/pullover")
  tick(1)
  car[2].x = 2120 tick(1)
  car[2].x = 2190 tick(1)
  eq(R.lvl("bob"), 1, "150 m away")
end)

test("roleplay 29c (review): no delivery job or game during a stop, the arrest freeze or while wanted", function()
  local line = "You can't join a game or take a job while you're wanted or stopped by the police."
  P.setup(2050, 40)
  cmd(4, "/pullover")
  chats = {}
  G.job.take(2, "")
  eq(said(2), line) eq(G.job.run[2], nil)
  eq(cmd(2, "/cnr start"), line) eq(G.cnr, nil)
  assert(R.stop[2], "the refused job ended the stop")
  -- wanted, no stop
  P.setup(2050, 0)
  R.want.bob = { lvl = 1, idle = 0 }
  eq(cmd(2, "/cnr start"), line) eq(G.cnr, nil)
  -- not wanted: the job's own checks go on
  R.want.bob = nil
  chats = {}
  G.job.take(2, "")
  assert(not said(2):find(line, 1, true), said(2))
end)

test("roleplay 29d (review): the police watch the car the driver drives, not a parked second car", function()
  P.setup(2050, 60)
  car[2].vids = { 0, 1 }
  local raw = MP.GetPositionRaw
  MP.GetPositionRaw = function(pid, vid)
    if pid == 2 and vid == 1 then return { pos = { 5000, 0, 0 }, vel = { 0, 0, 0 }, tim = car[2].tim } end
    return raw(pid, vid)
  end
  local ok, err = pcall(function()
    tick(2)
    eq(G.carOf(2).vid, 1, "the parked car isn't the first (the test shows nothing)")
    eq(R.car(2).vid, 0)
    eq(cmd(4, "/pullover Bob"), "You're pulling Bob over. Stay close.")
    chats = {}
    tick(20)
    eq(R.lvl("bob"), 1, "drove on in the other car and wasn't wanted")
    -- stopped next to the officer: the stopped car stays the one watched
    car[2].v, car[2].x = 0, car[4].x + 5
    tick(5)
    eq(R.car(2).vid, 0)
    eq(n(said(-1), "Carol arrested Bob!"), 1, "no arrest of the driven car")
  end)
  MP.GetPositionRaw = raw
  car[2].vids = nil
  assert(ok, err)
end)

test("roleplay 29e (review): the wanted clock waits while the player has no car", function()
  P.setup(2050, 0)
  R.want.bob = { lvl = 1, idle = 0 }
  local keep = car[2]
  car[2] = nil
  tick(400)
  eq(R.lvl("bob"), 1, "the level dropped with no car")
  car[2] = keep
  tick(301)
  eq(R.lvl("bob"), 0)
end)

test("roleplay 29f (review): an empty wallet gets the warning line, never 'Fine: 0 credits'", function()
  fresh(CFG)
  put(2, 0, 0, 0)
  tick(200)
  E.w.bob.bal = 0
  car[2].v = 82
  tick(3)
  assert(said(2):find("Speeding: 82 km/h in a 50 zone (Main). This is a warning.", 1, true), said(2))
  eq(n(said(2), "Fine: 0"), 0)
  fresh(CFG .. "resets_free=0\nreset_cost=10\n")
  put(2, 2000, 0, 0)
  tick(2)
  E.w.bob.bal = 0
  chats = {}
  esOnReset(2, 0)
  eq(said(2), "Reset: over 0 free resets this hour. This is a warning.")
end)

test("roleplay 30: the panel (esHud kind rp) has only the 7.1 fields, in range; COP and WANTED tags", function()
  P.setup(2050, 0)
  tick(1)
  local ok = { k = true, st = true, role = true, who = true, lvl = true, lim = true, rl = true, left = true, held = true,
               need = true, n = true, cops = true, lead = true }
  local function check(p)
    for k in pairs(p) do assert(ok[k], "a field outside 7.1: " .. k) end
    assert(p.lvl >= 0 and p.lvl <= 3 and p.lim >= 0 and p.lim <= 300 and p.rl >= 0 and p.rl <= 99, G.json(p))
    return G.json(p)
  end
  eq(check(R.hud(2)), '{"cops":1,"k":"rp","lim":0,"lvl":0,"rl":3,"role":"civ","st":"free"}')
  eq(check(R.hud(4)), '{"cops":1,"k":"rp","lim":0,"lvl":0,"rl":3,"role":"cop","st":"duty"}')
  R.want.bob = { lvl = 2, idle = 0 }
  eq(check(R.hud(4)), '{"cops":1,"k":"rp","lead":"east","lim":0,"lvl":2,"n":50,"rl":3,"role":"cop","st":"duty","who":"Bob"}')
  R.want.bob = nil
  cmd(4, "/pullover")
  local p = R.hud(2)
  check(p)
  eq(p.st, "stop") eq(p.who, "Carol") eq(p.left, 20)
  eq(R.hud(4).st, "stop") eq(R.hud(4).who, "Bob") eq(R.hud(4).left, 20)
  P.hold()
  eq(check(R.hud(2)), '{"cops":1,"k":"rp","lim":0,"lvl":0,"rl":3,"role":"civ","st":"held","who":"Carol"}')
  -- in the zone Main: its limit; resets left; no limit to show when resets cost nothing
  P.setup(0, 0)
  tick(1)
  eq(R.hud(2).lim, 50)
  esOnReset(2, 0)
  eq(R.hud(2).rl, 2)
  P.setup(2050, 0, false, CFG .. "reset_cost=0\n")
  eq(R.hud(2).rl, 99)
  -- sent to the player's game
  client = {}
  tick(3)
  assert((sent(2, "esHud") or ""):find('"k":"rp"', 1, true), "no rp panel sent")
  -- tags: COP over Carol's car, WANTED over Bob's; a player in a round keeps the round's tags only
  R.want.bob = { lvl = 1, idle = 0 }
  tick(1)
  eq(G.tagsJson(), '[{"r":"wanted","v":"2-0"},{"r":"cop","v":"4-0"}]')
  busy[2] = true
  eq(G.tagsJson(), '[{"r":"cop","v":"4-0"}]', "a busy player's tag")
  eq(R.hud(2), nil, "a panel while busy")
  busy[2] = nil
  -- off: no panel, no tags
  fresh(nil)
  put(2, 2050, 0, 0) tick(1)
  eq(G.hudLap(2), nil) eq(G.tagsJson(), "[]")
end)

test("roleplay 31 (review): a driver who stopped is never 'fled'; an AFK kick is not leaving; a broke driver's ticket", function()
  -- Bob stops 50 m from Carol, who never comes within 30 m: at the deadline the stop just ends
  P.setup(2050, 40)
  cmd(4, "/pullover")
  car[2].v = 0
  chats = {}
  tick(21)
  eq(R.stop[2], nil) eq(R.lvl("bob"), 0, "wanted although he stopped")
  eq(said(2), "The stop ended.") eq(said(4), "The stop ended.")
  -- the officer drives 150 m away from a driver who stopped: no 'fled' either
  P.setup(2050, 0)
  P.later()
  cmd(4, "/pullover")
  car[4].x = 2120 tick(1)
  car[4].x = 2190 tick(1)
  car[4].x = 2260 tick(1)
  eq(R.stop[2], nil) eq(R.lvl("bob"), 0, "wanted when the officer drove away")
  -- the AFK kick drops a driver in a stop: not made wanted
  P.setup(2050, 0)
  cmd(4, "/pullover") P.hold()
  local keep = players[2]
  G.afk.p[2] = { at = rclock - 600, gone = true }
  esOnLeave(2) players[2] = nil
  eq(R.lvl("bob"), 0, "wanted after an AFK kick")
  players[2] = keep esOnJoined(2)
  G.afk.p[2] = nil
  -- a ticket that takes nothing (a broke driver) is a warning and doesn't count towards the officer's 4 an hour
  P.setup(2050, 0)
  R.offence("bob", rclock)
  E.w.bob.bal = 0
  cmd(4, "/pullover") P.hold()
  eq(cmd(4, "/ticket 30"), "Ticket given.")
  eq(said(2), "Carol gave you a warning.")
  eq(#(R.tix.carol or {}), 0, "a ticket of 0 credits counted")
  -- an officer's tickets of the hour are not forgotten with the name (leaving 30 minutes doesn't reset them)
  R.tix.carol = { rclock, rclock, rclock, rclock }
  R.forget("carol")
  eq(#R.tix.carol, 4)
end)

-- ------------------------------------------------------------------ roleplay (1.25.0): helper mod and ramming (WP3)
-- Bob (2) and Alice (1) crash into each other away from the zone Main; each game reports its own car (esRpUp "hit").
local H = {}
function H.hit(pid, o, v, s) esRpUp(pid, string.format('{"k":"hit","o":"%s","v":"%s","s":%d}', o, v, s or 40)) end
-- ram=on; Bob at x 2050 going bv km/h, Alice 6 m on going av; a few looks at the cars
function H.setup(bv, av, cfg)
  fresh(cfg or (CFG .. "ram=on\n"))
  put(2, 2050, 0, bv or 60)
  put(1, 2056, 0, av or 0)
  tick(3)
  chats, client = {}, {}
end
function H.waiting() local n = 0 for _ in pairs(R.hits) do n = n + 1 end return n end
function H.since(ev) return log():sub(#ev + 1) end

test("roleplay 32: ramming needs both games' reports within 3 s - a warning first, then a fine and wanted +1", function()
  H.setup(60, 0)
  esToolsHello(2)
  eq(table.concat(rpSent(2), " "), '{"b":0,"ai":0,"pol":0,"hw":1,"gh":0}', "hw with ram=on")
  local ev = log()
  H.hit(2, "2-0", "1-0")
  eq(H.waiting(), 1) eq(said(2), "", "a line from one report")
  H.hit(1, "1-0", "2-0", 35)
  eq(H.waiting(), 0)
  eq(said(2), "Contact with Alice - drive carefully. Next time it's a fine.")
  eq(said(1), "", "the driver who was hit was told something")
  eq(bal("Bob"), 1000) eq(R.lvl("bob"), 0)
  assert(H.since(ev):find('"ev":"rpram","name":"Bob","other":"Alice","n":0,"warn":1', 1, true), "no rpram warning event")
  -- the same crash reported again within 10 s is not judged twice
  H.hit(2, "2-0", "1-0") H.hit(1, "1-0", "2-0")
  eq(n(said(2), "Contact"), 1) eq(n(said(2), "Ramming"), 0)
  -- the next ram within 10 minutes: fine_ram and wanted +1
  rclock = rclock + 11 tick(2)
  chats = {}
  H.hit(1, "1-0", "2-0") H.hit(2, "2-0", "1-0")
  eq(said(2), "Ramming Alice: 50 credits fine. | You're now wanted (level 1) for ramming.")
  eq(bal("Bob"), 950) eq(R.lvl("bob"), 1) eq(bal("Alice"), 1000)
  assert(H.since(ev):find('"ev":"rpfine","id":"%x+","name":"Bob","n":50,"why":"ramming"'), "no rpfine event")
  assert(H.since(ev):find('"ev":"rpram","name":"Bob","other":"Alice","n":50,"warn":0', 1, true), "no rpram fine event")
  -- credits off: a warning line, the wanted level still goes up
  credits("on=off\n")
  rclock = rclock + 11 tick(2)
  chats = {}
  H.hit(1, "1-0", "2-0") H.hit(2, "2-0", "1-0")
  eq(said(2), "Ramming Alice: this is a warning. | You're now wanted (level 2) for ramming.")
  credits(MONEY)
  -- switching ram off: the helper mod is told to stop watching
  client = {}
  write("roleplay.txt", CFG) R.cfgAt = -1e12
  tick(2)
  eq(rpSent(2)[1], '{"b":0,"ai":0,"pol":0,"hw":0,"gh":0}')
end)

test("roleplay 33: one report is only logged; too late, too far apart, no clear fault or a PIT is never a fine", function()
  H.setup(60, 0)
  local ev = log()
  -- one report alone: one-sided contact after 3 s, nothing said, nothing taken
  H.hit(2, "2-0", "1-0")
  tick(4)
  eq(H.waiting(), 0)
  assert(H.since(ev):find('"ev":"rpcontact","a":"Bob","b":"Alice","sides":1', 1, true), "no one-sided rpcontact")
  eq(said(2), "") eq(bal("Bob"), 1000)
  -- the other report 4 s later: not a match
  H.setup(60, 0)
  H.hit(2, "2-0", "1-0")
  rclock = rclock + 4
  H.hit(1, "1-0", "2-0")
  eq(said(2), "") eq(R.ram.bob, nil, "matched after 4 s")
  -- the server never saw the two cars within 12 m: not confirmed
  H.setup(60, 0)
  car[1].x = 2200 rclock = rclock + 9 tick(3)       -- (only the looks of the last 8 s count)
  ev = log()
  H.hit(2, "2-0", "1-0") H.hit(1, "1-0", "2-0")
  eq(said(2), "") eq(H.since(ev):find('"ev":"rp', 1, true), nil, "an event for cars the server saw apart")
  -- both as fast: contact only (logged, no fault)
  H.setup(60, 60)
  ev = log()
  H.hit(2, "2-0", "1-0") H.hit(1, "1-0", "2-0")
  eq(said(2), "") eq(said(1), "")
  assert(H.since(ev):find('"ev":"rpcontact","a":"Alice","b":"Bob","sides":2', 1, true), "no contact event")
  -- slow (under 25 km/h): no fault either
  H.setup(22, 0)
  H.hit(2, "2-0", "1-0") H.hit(1, "1-0", "2-0")
  eq(said(2), "") eq(R.ram.bob, nil)
  -- a PIT: Carol on duty hits the wanted Bob - no warning, no fine, she stays on duty
  H.setup(0, 0)
  put(4, 2044, 0, 0) cmd(4, "/duty")
  R.want.bob = { lvl = 1, idle = 0 }
  car[4].v = 60 tick(3)
  chats = {}
  H.hit(4, "4-0", "2-0") H.hit(2, "2-0", "4-0")
  eq(said(4), "") eq(R.duty[4] ~= nil, true) eq(bal("Carol"), 1000) eq(R.ram.carol, nil)
  -- an officer hitting someone else is fined like anyone (the first one is a warning)
  R.want.bob = nil
  rclock = rclock + 11 tick(2)
  chats = {}
  H.hit(4, "4-0", "2-0") H.hit(2, "2-0", "4-0")
  eq(said(4), "Contact with Bob - drive carefully. Next time it's a fine.")
end)

test("roleplay 34: esRpUp - every bad report is dropped (pattern, size, sender, cars, AI, off, busy, bot check, rate)", function()
  local function none(why) eq(H.waiting(), 0, why) eq(said(2), "", why) end
  H.setup(60, 0)
  for _, d in ipairs({
    '{"k":"hit","o":"2-0","v":"1-0","s":401}', '{"k":"hit","o":"2-0","v":"1-0","s":-1}', '{"k":"hit","o":"2-0","v":"1-0","s":4.5}',
    '{"k":"hit","o":"2-0","v":"1-0"}', '{"k":"hit", "o":"2-0","v":"1-0","s":40}', '{"k":"hit","v":"1-0","o":"2-0","s":40}',
    '{"k":"hit","o":"2-0","v":"1-0","s":40,"x":1}', ' {"k":"hit","o":"2-0","v":"1-0","s":40}', '{"k":"hit","o":"2-0","v":"1-0","s":40}\n',
    '{"k":"hit","o":"1-0","v":"2-0","s":40}',          -- not the sender's own car
    '{"k":"hit","o":"2-0","v":"2-0","s":40}',          -- its own car
    '{"k":"hit","o":"2-9","v":"1-0","s":40}',          -- a car the sender doesn't have
    '{"k":"hit","o":"2-0","v":"1-7","s":40}',          -- a car the other player doesn't have
    '{"k":"hit","o":"2-0","v":"9-0","s":40}',          -- nobody online
    '{"k":"ai","v":["2-0"]}', '{"k":"pur","a":"arrest"}', "", "x" }) do
    esRpUp(2, d)
    R.upAt[2] = nil                                  -- (the rate limit is tested below)
    none(d)
  end
  esRpUp(2, nil) esRpUp(2, 42) esRpUp(nil, '{"k":"hit","o":"2-0","v":"1-0","s":40}') esRpUp("x", "{}")
  none("not text") eq(R.failed, false, "an error")
  -- 300 bytes at most
  local pre = '{"k":"hit","o":"2-0","v":"1-0","s":'
  local long = pre .. string.rep("0", 301 - #pre - 3) .. '40}'
  eq(#long, 301)
  esRpUp(2, long) R.upAt[2] = nil none("301 bytes")
  esRpUp(2, long:sub(1, #pre) .. long:sub(#pre + 2)) R.upAt[2] = nil
  eq(H.waiting(), 1, "300 bytes") R.hits = {}
  -- an AI car (a later part marks them) is never part of a ram
  R.ai.mark["1:0"] = true
  H.hit(2, "2-0", "1-0") R.upAt[2] = nil none("an AI car")
  R.ai.mark = {}
  -- a busy player (in a race), on either side
  busy[2] = true H.hit(2, "2-0", "1-0") R.upAt[2] = nil busy[2] = nil none("busy sender")
  busy[1] = true H.hit(2, "2-0", "1-0") R.upAt[2] = nil busy[1] = nil none("busy other")
  -- a guest's report counts (the rules apply to guests too)
  put(5, 2060, 0, 0) tick(1)
  H.hit(5, "5-0", "1-0") eq(H.waiting(), 1, "a guest's report") R.hits = {}
  -- ram off, roleplay off
  H.setup(60, 0, CFG)
  H.hit(2, "2-0", "1-0") none("ram off")
  H.setup(60, 0, "on=off\nram=on\n" .. MAIN)
  H.hit(2, "2-0", "1-0") none("roleplay off")
  eq(R.upAt[2], nil, "counted while off")
  -- still in the "are you a bot" check
  H.setup(60, 0)
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=on\n")
  rclock = rclock + 11
  esModJoin(2)
  H.hit(2, "2-0", "1-0") none("in the bot check")
  esModLeft(2)
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n")
  rclock = rclock + 11
  -- at most 5 reports in 10 s; more are dropped (one log line a minute)
  H.setup(60, 0)
  for _ = 1, 5 do esRpUp(2, "x") end
  H.hit(2, "2-0", "1-0") none("the 6th report in 10 s")
  rclock = rclock + 10
  H.hit(2, "2-0", "1-0") eq(H.waiting(), 1, "after 10 s")
end)

test("roleplay 35 (review): fault goes by the speeds when the cars came close, not by earlier driving", function()
  -- Alice drove fast far away, then stood still; Bob drove into her at 30 km/h: Bob is at fault, not Alice
  fresh(CFG .. "ram=on\n")
  put(1, 2056, 0, 60)
  put(2, 2300, 0, 30)
  tick(3)
  car[1].v = 0 tick(3)
  car[2].x = car[1].x - 4 tick(2)               -- (each look moves a car back or forth: one of these is 4 m away)
  chats = {}
  H.hit(2, "2-0", "1-0") H.hit(1, "1-0", "2-0")
  eq(said(2), "Contact with Alice - drive carefully. Next time it's a fine.")
  eq(said(1), "", "the car that had stopped was blamed")
  eq(R.ram.alice, nil) eq(R.ram.bob ~= nil, true)
  -- a one-sided report about a car the server never saw close fills no log
  H.setup(60, 0)
  car[1].x = 2400 rclock = rclock + 9 tick(3)
  local ev = log()
  H.hit(2, "2-0", "1-0") tick(4)
  eq(H.waiting(), 0) eq(H.since(ev):find('"ev":"rpcontact"', 1, true), nil, "a far-away one-sided report was logged")
end)

-- ------------------------------------------------------------------ roleplay: AI traffic (WP5, experimental)
-- Every car here comes from AI.cars (pid -> vid -> { x, y, z, tim, v, jbm, still, ping }); each tick is one second,
-- each moving car goes on by v for one second of its own clock. One table for the helpers (the main part's locals).
local AI = { cars = {}, removed = {}, keepRaw = MP.GetPositionRaw, keepVeh = MP.GetPlayerVehicles,
             keepRm = MP.RemoveVehicle, keepSet = MP.Settings, keepGet = MP.Get, keepPlayers = players,
             keepBlocked = G.rules.blocked }
function AI.fake()
  MP.GetPlayerVehicles = function(pid)
    local out = {}
    for vid, c in pairs(AI.cars[pid] or {}) do out[vid] = spawnData(pid, vid, c.jbm) end
    return out
  end
  MP.GetPositionRaw = function(pid, vid)
    local c = (AI.cars[pid] or {})[vid]
    if not c then return nil end
    return { pos = { c.x, c.y, c.z }, vel = { c.v / 3.6, 0, 0 }, tim = c.tim, ping = c.ping }
  end
  MP.RemoveVehicle = function(pid, vid)
    AI.removed[#AI.removed + 1] = pid .. "-" .. vid
    if AI.cars[pid] then AI.cars[pid][vid] = nil end
    esOnDeleted(pid, vid)
  end
end
function AI.put(pid, vid, jbm, x, v)
  AI.cars[pid] = AI.cars[pid] or {}
  AI.cars[pid][vid] = { x = x or 5000 + pid * 1000, y = 0, z = 0, tim = 100, v = v or 0, jbm = jbm or "etk800" }
end
function AI.spawn(pid, vid, jbm, x, v)
  AI.put(pid, vid, jbm, x, v)
  local r = esVehSpawn(pid, vid, spawnData(pid, vid, jbm or "etk800"))
  if r == 1 then AI.cars[pid][vid] = nil end
  return r
end
function AI.tick(n)
  for _ = 1, (n or 1) do
    rclock = rclock + 1
    for _, cs in pairs(AI.cars) do
      for _, c in pairs(cs) do if not c.still then c.tim, c.x = c.tim + 1, c.x + c.v / 3.6 end end
    end
    esGameTick()
  end
end
-- tick until f() is true (at most max seconds); the seconds it took, or nil
function AI.till(f, max)
  for i = 1, max do AI.tick(1) if f() then return i end end
  return nil
end
-- the "ai" of the last esRp sent to a player, and the esRpSrc lists sent to a player
function AI.ai(pid)
  local s = rpSent(pid)
  return s[#s] and tonumber(s[#s]:match('"ai":(%d+)')) or 0
end
function AI.src(pid)
  local out = {}
  for _, c in ipairs(client) do if c.id == pid and c.ev == "esRpSrc" then out[#out + 1] = c.data end end
  return out
end
function AI.report(pid, ids)
  R.upAt[pid] = nil
  local items = {}
  for i, s in ipairs(ids) do items[i] = '"' .. s .. '"' end
  esRpUp(pid, '{"k":"ai","v":[' .. table.concat(items, ",") .. ']}')
end
-- roleplay on with AI traffic: this roleplay.txt; every player online has a car (Eve, the guest, too unless noEve),
-- a hello, and joined in pid order; the shared host is chosen 30 + 60 s later
function AI.setup(extra, opts)
  opts = opts or {}
  fresh(CFG .. "ai=on\n" .. (extra or ""))
  AI.cars, AI.removed = {}, {}
  AI.fake()
  for pid in pairs(players) do
    if not (opts.noEve and pid == 5) and not (opts.noCar and opts.noCar[pid]) then AI.put(pid, 0) end
    R.hello[pid] = rclock
  end
  R.ai.jt, R.ai.seq = {}, 0
  for pid = 1, 12 do if players[pid] then R.ai.jt[pid] = { t = rclock, n = pid } R.ai.seq = pid end end
  chats, client = {}, {}
end
function AI.ups(pid)                                 -- how often the player's share went from 0 to more
  local n, was = 0, 0
  for _, s in ipairs(rpSent(pid)) do
    local a = tonumber(s:match('"ai":(%d+)')) or 0
    if a > 0 and was == 0 then n = n + 1 end
    was = a
  end
  return n
end

test("roleplay AI 1: off by default - ai=off sends no AI, no esRpSrc, writes nothing, online.json has no bg part", function()
  AI.setup("")
  fresh(CFG .. "bg_name=Traffic\nhost=Bob\n")             -- ai=off (the default); names set
  eq(R.c.ai_mode, "host", "the default mode")
  AI.fake()
  for pid in pairs(players) do AI.put(pid, 0) R.hello[pid] = rclock end
  local files = listing()
  AI.tick(130)
  for pid in pairs(players) do
    for _, s in ipairs(rpSent(pid)) do eq(s:find('"ai":0', 1, true) ~= nil, true, "ai while off: " .. s) end
    eq(#AI.src(pid), 0, "esRpSrc while off")
  end
  eq(#AI.removed, 0, "a car was removed")
  eq(listing(), files, "something was written")
  eq(esRpBg(2), false) eq((esRpBgN()), 0)
  esOnJoin(1)
  eq(read("online.json"):find('"bg"', 1, true), nil, "online.json changed while off")
  -- AI on but nobody named: shared mode with no host - no AI for anyone
  AI.setup("")
  AI.tick(400)
  for pid in pairs(players) do eq(AI.ai(pid), 0, "AI without a host") end
end)

test("roleplay AI 2: the shared host - host= in file order, 30 + 60 s, share = ai_total, the window and the marks", function()
  AI.setup("ai_total=6\nai_police=nocops\nhost=Bob\nhost=Alice\nhost=Eve\n")
  local t = AI.till(function() return AI.ai(2) > 0 end, 120)
  assert(t and t >= 89 and t <= 91, "Bob took over after " .. tostring(t) .. " s")
  eq(AI.ai(2), 6) eq(AI.ai(1), 0, "the second name drives too") eq(AI.ai(5), 0, "a guest drives")
  local s = rpSent(2)
  eq(s[#s], '{"b":0,"ai":6,"pol":0,"hw":0,"gh":0}', "pol isn't 0 in shared mode")
  eq(said(2), "Your game drives the shared AI traffic now: 6 cars. Type /rp ai off to stop.")
  -- inside the window: a simplified traffic car is pending AI; a pickup (or anything else) stays Bob's own car
  eq(AI.spawn(2, 1, "simple_traffic"), nil, "a pending AI car went to the inner layers")
  eq(R.isAI(2, 1), true)
  AI.spawn(2, 2, "pickup")
  eq(R.isAI(2, 2), false, "a pickup in the window became AI")
  AI.spawn(1, 1, "simple_traffic")
  eq(R.isAI(1, 1), false, "a player who isn't the host got an AI car")
  -- the report: only Bob's own pending cars become AI
  AI.report(2, { "2-1", "2-2", "1-1", "2-9" })
  eq(R.ai.mark["2:1"], 2) eq(R.ai.mark["2:2"], nil) eq(R.ai.mark["1:1"], nil) eq(R.ai.pend["2:1"], nil)
  -- AI cars are out of the look at the cars: G.carOf never gives one, the tag says AI
  AI.tick(2)
  for _, c in ipairs(G.cars) do eq(c.key ~= "2:1", true, "an AI car in G.cars") end
  eq(G.carOf(2).vid ~= 1, true, "G.carOf gave the AI car")
  assert(G.tagsJson():find('{"r":"ai","v":"2-1"}', 1, true), G.tagsJson())
  -- a guest named on host= is never the host; nor Alice while Bob is online
  esOnLeave(2) players[2] = nil AI.cars[2] = nil
  t = AI.till(function() return AI.ai(1) > 0 end, 70)
  assert(t and t >= 59, "Alice took over after " .. tostring(t) .. " s")
  eq(AI.ai(5), 0)
  players[2] = "Bob"
end)

test("roleplay AI 3: reports - 12 items for a share of 12, a 13th drops the report, 12 for a share of 6 marks 6", function()
  AI.setup("ai_total=12\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  eq(AI.ai(2), 12)
  local ids = {}
  for vid = 1, 13 do AI.spawn(2, vid, "simple_traffic") ids[vid] = "2-" .. vid end
  eq(R.isAI(2, 13), false, "more pending cars than the share")
  AI.report(2, ids)
  eq(R.aiMarks(2), 0, "a report of 13 items was used")
  table.remove(ids)
  AI.report(2, ids)
  eq(R.aiMarks(2), 12)
  -- a report of 12 when the share is 6
  AI.setup("ai_total=6\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  ids = {}
  for vid = 1, 12 do AI.spawn(2, vid, "simple_traffic") ids[vid] = "2-" .. vid end
  AI.report(2, ids)
  eq(R.aiMarks(2), 6)
  -- odd reports are dropped
  for _, d in ipairs({ '{"k":"ai","v":["2-7" ]}', '{"k":"ai","v":[2-7]}', '{"k":"ai","v":["2-7"],"x":1}', '{"k":"ai","v":["2-7",]}' }) do
    R.upAt[2] = nil esRpUp(2, d)
  end
  eq(R.aiMarks(2), 6)
  -- pending and never reported: removed after 45 s (one log line, no chat line)
  AI.setup("ai_total=6\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.spawn(2, 1, "simple_traffic")
  chats = {}
  AI.tick(44) eq(#AI.removed, 0)
  AI.tick(2) eq(AI.removed[1], "2-1") eq(said(2), "")
  -- (review) a car that got its id just after the helper's first report (3 s) is first reported 30 s later: it is
  -- still pending then, and marked
  AI.setup("ai_total=6\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.spawn(2, 1, "simple_traffic")
  AI.tick(3) AI.report(2, { "2-1" })
  AI.spawn(2, 2, "simple_traffic")
  AI.tick(31)
  eq(#AI.removed, 0, "removed as late before the next report")
  AI.report(2, { "2-1", "2-2" })
  eq(R.ai.mark["2:2"], 2) eq(R.aiMarks(2), 2)
end)

test("roleplay AI 4: AI cars skip the reset count, the inner spawn and edit layers; an edit to another model drops the mark", function()
  AI.setup("ai_total=6\nhost=Bob\nresets_free=0\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.spawn(2, 1, "simple_traffic") AI.report(2, { "2-1" })
  local before = count("bob")
  esOnReset(2, 1)
  eq(count("bob"), before, "an AI car's reset counted")
  eq(esVehEdited(2, 1, spawnData(2, 1, "simple_traffic")), nil)
  eq(R.isAI(2, 1), true)
  esVehEdited(2, 1, spawnData(2, 1, "pickup"))
  eq(R.isAI(2, 1), false, "an edit to a pickup kept the mark")
  AI.spawn(2, 2, "simple_traffic") AI.report(2, { "2-2" })
  esOnDeleted(2, 2)
  eq(R.isAI(2, 2), false, "a deleted car kept its mark")
end)

test("roleplay AI 5: 140 km/h on two looks, near a stop, and a still clock for 20 s remove an AI car", function()
  AI.setup("ai_total=6\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.spawn(2, 1, "simple_traffic", 20000, 150) AI.spawn(2, 2, "simple_traffic", 30000, 100)
  AI.report(2, { "2-1", "2-2" })
  chats = {}
  AI.tick(1) eq(#AI.removed, 0, "removed on one look")
  AI.tick(2)
  eq(AI.removed[1], "2-1") eq(R.isAI(2, 2), true, "100 km/h was removed")
  eq(said(2), "The AI car was driven like a player's car and was removed.")
  -- within 10 m of a car in a police stop: traffic driving past stays; kept there slow for 3 looks it goes, and the
  -- host is not told it was driven like a player's car (review: nobody may have driven it)
  AI.cars[2][2].x, AI.cars[2][2].v = AI.cars[1][0].x + 6 - 50 / 3.6, 50
  AI.tick(1)                                         -- 6 m from Alice's car at 50 km/h
  eq(math.floor(AI.cars[2][2].x - AI.cars[1][0].x + 0.5), 6)
  R.stop[1] = { cop = 4, st = "held", at = rclock, dl = rclock + 60, act = rclock, tim0 = 0, tim = 0, moved = false, ext = 0 }
  for _ = 1, 3 do R.aiLook(rclock) end
  eq(AI.removed[2], nil, "an AI car driving past a stop was removed")
  AI.cars[2][2].x, AI.cars[2][2].v = AI.cars[1][0].x + 6, 0
  AI.tick(2)
  R.stop[1] = { cop = 4, st = "held", at = rclock, dl = rclock + 60, act = rclock, tim0 = 0, tim = 0, moved = false, ext = 0 }
  chats = {}
  R.aiLook(rclock) R.aiLook(rclock)
  eq(AI.removed[2], nil, "removed on two looks")
  R.aiLook(rclock)
  R.stop[1] = nil
  eq(AI.removed[2], "2-2", "an AI car next to a stop stayed")
  eq(said(2), "", "the host was told an AI car near a stop was driven like a player's car")
  -- a clock that stands still for 20 s
  AI.spawn(2, 3, "simple_traffic") AI.report(2, { "2-3" })
  AI.cars[2][3].still = true
  chats = {}
  AI.tick(19) eq(AI.removed[3], nil)
  AI.tick(2) eq(AI.removed[3], "2-3") eq(said(2), "", "a line for a still car")
end)

test("roleplay AI 6: esRpSrc - only to the active host, the covered players, at most 16, not resent unchanged, 5 s apart, again after hello", function()
  for pid = 6, 20 do players[pid] = "P" .. pid end
  AI.setup("ai_total=6\nhost=Bob\n", { noCar = { [3] = true } })
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.tick(1)
  local l = AI.src(2)
  -- Alice, Carol, Eve (a guest is covered), P6..P18: 16 in join order; Bob (the host) and Boss (no car) are not
  eq(l[#l], '{"s":["1-0","4-0","5-0","6-0","7-0","8-0","9-0","10-0","11-0","12-0","13-0","14-0","15-0","16-0","17-0","18-0"]}')
  for pid in pairs(players) do if pid ~= 2 then eq(#AI.src(pid), 0, "esRpSrc to " .. pid) end end
  local n = #AI.src(2)
  AI.tick(10) eq(#AI.src(2), n, "an unchanged list was sent again")
  for pid = 6, 20 do players[pid] = nil AI.cars[pid] = nil end
  -- busy, AFK, held by the server rules: not covered; the list changes at most every 5 s
  busy[1] = true
  write("afk.txt", "on=on\nminutes=10\n") G.afk.at = -1e12 G.afk.read(rclock)
  G.afk.p[4] = { at = rclock, warnAt = rclock }
  G.rules.blocked = function(pid) return pid == 5 end
  AI.tick(1)
  l = AI.src(2)
  eq(l[#l], '{"s":[]}')
  local m = #l
  busy[1] = nil
  AI.tick(1) eq(#AI.src(2), m, "sent again within 5 s")
  AI.tick(5) l = AI.src(2) eq(l[#l], '{"s":["1-0"]}')
  G.rules.blocked = AI.keepBlocked
  G.afk.p[4] = nil os.remove(DIR .. "afk.txt") G.afk.at = -1e12 G.afk.read(rclock)
  -- the same list again after a hello
  AI.tick(6) l = AI.src(2) eq(l[#l], '{"s":["1-0","4-0","5-0"]}', "Carol and Eve back")
  n = #AI.src(2)
  R.hello[2] = rclock
  AI.tick(1) eq(#AI.src(2), n + 1, "not sent again after a hello")
  -- "each" mode: never
  AI.setup("ai_mode=each\n")
  AI.tick(200)
  for pid in pairs(players) do eq(#AI.src(pid), 0) end
end)

test("roleplay AI 7: refill - marks below the share for 30 s: 0, then the share 10 s later; not again within 2 minutes", function()
  AI.setup("ai_total=3\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  AI.spawn(2, 1, "simple_traffic") AI.report(2, { "2-1" })
  local t = AI.till(function() return AI.ai(2) == 0 end, 120)
  assert(t and t >= 88 and t <= 92, "refill asked after " .. tostring(t) .. " s")   -- 60 s window + 30 s
  local srcs = AI.src(2)
  local nsrc, lastSrc = #srcs, srcs[#srcs]
  assert(nsrc > 0 and lastSrc, "no esRpSrc before the refill")
  t = AI.till(function() return AI.ai(2) == 3 end, 20)
  assert(t and t >= 9 and t <= 11, "the share came back after " .. tostring(t) .. " s")
  -- the helper forgot its list with ai 0: the same list is sent again with the cars
  AI.tick(1)
  srcs = AI.src(2)
  eq(#srcs, nsrc + 1, "the list wasn't sent again after the refill") eq(srcs[#srcs], lastSrc)
  eq(said(2), "Your game drives the shared AI traffic now: 3 cars. Type /rp ai off to stop.", "a line for the refill")
  t = AI.till(function() return AI.ai(2) == 0 end, 200)
  assert(t and t >= 100, "a second refill after " .. tostring(t) .. " s")
end)

test("roleplay AI 8: hand-over - 60 s, left -> next after 60 s, fallback each after 180 s and 5 minutes, 120 s after busy", function()
  AI.setup("ai_total=6\nai_each=1\nhost=Bob\nhost=Alice\nhost_fallback=each\n", { noEve = true })
  AI.till(function() return AI.ai(2) > 0 end, 120)
  esOnLeave(2) players[2] = nil AI.cars[2] = nil
  local t = AI.till(function() return AI.ai(1) > 0 end, 100)
  assert(t and t >= 60 and t <= 62, "Alice after " .. tostring(t) .. " s")
  -- Alice busy: the role goes at once; the fallback only 5 minutes after Alice took over
  chats = {}
  busy[1] = true AI.tick(1)
  eq(AI.ai(1), 0) eq(said(1), "Your game no longer drives the shared AI traffic.")
  t = AI.till(function() return AI.ai(3) > 0 end, 400)
  assert(t and t >= 296 and t <= 300, "the fallback after " .. tostring(t) .. " s")
  eq((AI.ai(3)), 1) eq(AI.ai(4), 1) eq(AI.ai(1), 0)
  -- Alice free again 250 s later: she waits 120 s of being free (not 60) and takes over from the fallback
  AI.tick(250) busy[1] = nil
  t = AI.till(function() return AI.ai(1) == 6 end, 200)       -- (the fallback may give her a share meanwhile)
  assert(t and t >= 119 and t <= 122, "Alice back after " .. tostring(t) .. " s")
  eq(AI.ai(3), 0) eq(AI.ai(4), 0)
  players[2] = "Bob"
  -- a host that flips between busy and free every 20 s for 30 minutes: at most 6 changes; fallback none: nobody else
  AI.setup("ai_total=6\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  for i = 1, 90 do busy[2] = (i % 2 == 1) or nil AI.tick(20) end
  busy[2] = nil
  assert(AI.ups(2) <= 6, "changes: " .. AI.ups(2))
  for pid in pairs(players) do if pid ~= 2 then eq(AI.ai(pid), 0) end end
  -- a join starts the 60 s calm; the background game's own join doesn't
  AI.setup("ai_total=6\nhost=Bob\nbg_name=Traffic\n")
  players[6] = "Traffic"
  R.ai.calmT = 0
  esOnJoined(6)
  eq(R.ai.calmT, 0, "the traffic game's join started the calm")
  esOnJoined(1)
  eq(R.ai.calmT, rclock + 60)
  players[6] = nil
end)

test("roleplay AI 9: each mode - shares, /rp ai off and on, the own-cars cap (also while ai=off)", function()
  AI.setup("ai_mode=each\nai_each=2\nai_total=3\n", { noEve = true })
  local t = AI.till(function() return AI.ai(1) > 0 end, 60)
  assert(t and t >= 30 and t <= 32, "each mode started after " .. tostring(t))
  -- 4 hosts (Alice, Bob, Boss, Carol): min(2, floor(3 / 4)) = 0, so the 3 who joined first get 1
  eq(AI.ai(1), 1) eq(AI.ai(2), 1) eq(AI.ai(3), 1) eq(AI.ai(4), 0)
  eq(to(1)[1], "Your game drives 1 AI cars near you. Type /rp ai off to stop.")
  local s, r = cmd(1, "/rp ai off")
  eq(s, "Your game won't drive AI traffic.") eq(r, 1)
  AI.tick(1) eq(AI.ai(1), 0)
  AI.tick(16) eq(AI.ai(4), 1, "Carol didn't get Alice's car")
  s = cmd(1, "/rp ai on")
  eq(s, "Your game can drive AI traffic again.")
  -- the own-cars cap: while the car limit is raised (maxcars_was), at most own_cars cars of one's own
  AI.setup("ai_mode=each\nown_cars=2\nmaxcars_was=4\n")
  eq(AI.spawn(1, 1, "pickup"), 0)
  chats = {}
  eq(AI.spawn(1, 2, "pickup"), 1, "a third own car")
  eq(said(1), "Too many cars - you can have 2 of your own while AI traffic is on.")
  fresh(CFG .. "own_cars=2\nmaxcars_was=4\n") AI.fake()
  eq(AI.spawn(1, 2, "pickup"), 1, "the cap went with ai=off")
  fresh(CFG .. "ai=on\nown_cars=2\n") AI.fake()
  eq(AI.spawn(1, 2, "pickup"), 0, "capped without a raised car limit")
end)

test("roleplay AI 10: the background game - first host, its own cars, chat, AFK, rules, credits, bot check, bans, police", function()
  players[6] = "Traffic"
  AI.setup("ai_total=6\nhost=Bob\nbg_name=Traffic\n", { noCar = { [6] = true } })
  eq(esRpBg(6), true) eq(esRpBg(2), false)
  local t = AI.till(function() return AI.ai(6) > 0 end, 120)
  assert(t and t >= 89 and t <= 91, "the traffic game took over after " .. tostring(t))
  eq(AI.ai(2), 0, "Bob drives too") eq(said(6), "", "a line to the traffic game")
  -- its own car that isn't AI goes after 10 s; a pending AI car stays (the 30 s pending rule)
  AI.spawn(6, 1, "etk800") AI.spawn(6, 2, "simple_traffic")
  eq(R.isAI(6, 1), false) eq(R.isAI(6, 2), true)
  AI.tick(9) eq(#AI.removed, 0)
  AI.tick(2) eq(AI.removed[1], "6-1") eq(#AI.removed, 1)
  AI.report(6, { "6-2" })
  eq(R.aiMarks(6), 1)
  -- chat dropped, never AFK, never held by the rules, never paid, never in the police's reach
  eq(esOnChat(6, "Traffic", "hello everyone"), 1)
  eq(esOnChat(6, "Traffic", "/rp"), 1)
  eq(G.afk.exempt(6, "traffic"), true)
  eq(G.rules.blocked(6), false)
  eq(E.pay("Traffic", 50, "drive"), 0)
  eq(R.busy(6), false)
  eq(R.wantUp(6, "speed"), 0) eq(R.want.traffic, nil)
  eq(R.charge(6, 10, "speeding"), nil)
  eq(R.countReset(6, 2, "reset"), nil)
  -- no bot code (Bob still gets one)
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=on\n") rclock = rclock + 11
  esModJoin(6) esModJoin(2)
  eq(R.ok(6), true, "asked for a bot code") eq(R.ok(2), false)
  esModLeft(6) esModLeft(2)
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n") rclock = rclock + 11
  -- a banned bg_name is refused like anyone
  write("bans.txt", "Traffic\t0\tx\tBoss\t0\n") rclock = rclock + 11
  local why = esOnAuth("Traffic", "", false, {})
  assert(why and why:find("banned"), "a banned traffic game got in: " .. tostring(why))
  os.remove(DIR .. "bans.txt") rclock = rclock + 11
  players[6] = nil
end)

test("roleplay AI 11: esRpBg and esRpBgN - off, ai off, each mode, a guest, and errors inside give false and 0", function()
  players[6] = "Traffic"
  AI.setup("bg_name=Traffic\n")
  eq(esRpBg(6), true) eq((esRpBgN()), 1)
  for _, text in ipairs({ CFG .. "bg_name=Traffic\n", CFG .. "ai=on\nai_mode=each\nbg_name=Traffic\n",
                          "on=off\nai=on\nbg_name=Traffic\n" }) do
    fresh(text)
    eq(esRpBg(6), false, text) eq((esRpBgN()), 0, text)
  end
  fresh(CFG .. "ai=on\nbg_name=Eve\n")                  -- Eve is a guest
  eq(esRpBg(5), false) eq((esRpBgN()), 0)
  fresh(CFG .. "ai=on\nbg_name=Traffic\n")
  local keepBg, keepInfo = R.isBg, R.bgInfo
  R.isBg = function() error("boom") end
  R.bgInfo = function() error("boom") end
  eq(esRpBg(6), false) eq(select("#", esRpBgN()), 3) eq((esRpBgN()), 0)
  R.isBg, R.bgInfo = keepBg, keepInfo
  players[6] = nil
end)

test("roleplay AI 12: online.json, join and leave lines, the stats folder, votes, vote kick of the traffic game", function()
  players[6] = "Traffic"
  AI.setup("bg_name=Traffic\n")
  AI.cars[1][0].ping, AI.cars[6][0].ping = 100, 900
  R.ai.mark["6:7"], R.ai.mark["6:8"], R.ai.movedT = 6, 6, 12345
  esOnJoin(1)
  local files = listing()
  local o = read("online.json")
  eq(o:find('"Traffic"', 1, true), nil, "the traffic game is listed")
  assert(o:find('"Alice"', 1, true) and o:find(',"bg":{"cars":2,"moved":12345}', 1, true), o)
  assert(o:find('"ping":100', 1, true), "the ping average counted the traffic game: " .. o)
  local mark = #log()
  esOnJoin(6) esOnJoined(6) esOnLeave(6)
  local ev = log():sub(mark + 1)
  assert(ev:find('"ev":"join","id":6,"name":"Traffic","bg":true}', 1, true), ev)
  assert(ev:find('"ev":"leave","id":6,"name":"Traffic","bg":true}', 1, true), ev)
  eq(listing(), files, "the traffic game's visit wrote a file")
  -- the map vote: one vote fewer needed (Alice, Bob, Boss, Carol, Eve and the traffic game online: 5 count)
  write("mapvote.txt", "mode=on\nitaly\nutah\n")
  chats = {}
  esOnChat(1, "Alice", "/vote italy")
  eq(to(-1)[#to(-1)], "Alice voted for italy (1/3 votes). Type /vote to join in.")
  os.remove(DIR .. "mapvote.txt")
  -- vote kick: the traffic game can't be voted out; a vote needs one fewer (no admin online)
  players[3] = nil
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\nvotekick=on\nvotekick_min=2\n") rclock = rclock + 11
  chats = {}
  esOnChat(1, "Alice", "/votekick Traffic driving into people")
  eq(to(1)[1], "You can't vote to kick the server's traffic game.")
  esOnChat(1, "Alice", "/votekick Eve driving into people")
  assert(to(-1)[1] and to(-1)[1]:find("2 votes needed", 1, true), tostring(to(-1)[1]))
  write("moderation.txt", "admins=Boss\nfilter=off\nspam=off\nantibot=off\n") rclock = rclock + 400
  esModTick()
  -- (second review) the traffic game's own loads are no player waiting to join: no "loaded" or "gaveup" line, also
  -- for a load that ends early (a restart); a player's load still counts
  players[3] = "Boss"
  mark = #log()
  esOnJoin(6) rclock = rclock + 90 esOnJoined(6) esOnLeave(6)
  esOnJoin(6) rclock = rclock + 30 esOnLeave(6)
  rclock = rclock + 20 esOnJoined(1)
  ev = log():sub(mark + 1)
  eq(ev:find('"ev":"loaded","id":6', 1, true), nil, ev) eq(ev:find('"ev":"gaveup","id":6', 1, true), nil, ev)
  assert(ev:find('"ev":"loaded","id":1,"secs":', 1, true), ev)
  -- the welcome text's {players}: the five players, not the traffic game
  write("messages.txt", "welcome=on\nwelcome_text=Hi {name}, {players} online\n")
  rclock = rclock + 20
  chats = {}
  esOnJoined(2)
  rclock = rclock + 5 esMsgTick(rclock)
  eq(to(2)[1], "Hi Bob, 5 online")
  os.remove(DIR .. "messages.txt") rclock = rclock + 20 esMsgTick(rclock)
  players[3], players[6] = "Boss", nil
end)

test("roleplay AI 13: the extra player place is kept for the traffic game (auth, reserved places, AFK full)", function()
  MP.Settings = { MaxPlayers = 3 }
  MP.Get = function(k) if k == 3 then return 11 end end
  AI.setup("bg_name=Traffic\nmaxplayers_was=10\n")
  players = {}
  for pid = 1, 10 do players[pid] = "N" .. pid end
  eq(esOnAuth("Newbie", "", false, {}), "The server is full (10 players). Try again in a few minutes.")
  eq(esOnAuth("Traffic", "", false, {}), nil, "the traffic game was refused")
  write("afk.txt", "on=on\nminutes=10\nwhen=full\n") G.afk.at = -1e12 G.afk.read(rclock)
  eq(G.afk.full(), true, "AFK: 10 of 10 isn't full")
  players[10], players[11] = nil, "Traffic"
  eq(esOnAuth("Newbie", "", false, {}), nil, "9 players and the traffic game: refused")
  eq(G.afk.full(), false)
  players[10], players[11] = "N10", nil
  -- a reserved name still gets its reserved place
  write("reserved.txt", "on=on\nplaces=1\nadmins=off\nname=Dani\n") G.res.at = -1e12
  eq(esOnAuth("Dani", "", false, {}), 2)
  eq(esOnAuth("Newbie", "", false, {}), "The server is full (10 players). Try again in a few minutes.")
  os.remove(DIR .. "reserved.txt") G.res.at, G.res.granted = -1e12, {}
  -- without the raise (maxplayers_was=0) nothing changes
  fresh(CFG .. "ai=on\nbg_name=Traffic\n")
  eq(esOnAuth("Newbie", "", false, {}), nil)
  -- (second review) raised in the config, but the running server still uses the old limit (Windows, no restart
  -- yet): no place is held, so nobody is refused one player early
  MP.Get = function(k) if k == 3 then return 10 end end
  fresh(CFG .. "ai=on\nbg_name=Traffic\nmaxplayers_was=10\n")
  players[10] = nil
  eq(R.bgSlot(), 0)
  eq(esOnAuth("Newbie", "", false, {}), nil, "9 of 10: refused before the raised limit was in use")
  MP.Get = function(k) if k == 3 then return 11 end end
  eq(R.bgSlot(), 1)
  eq(esOnAuth("Newbie", "", false, {}), nil)
  players[10] = "N10"
  eq(esOnAuth("Newbie", "", false, {}), "The server is full (10 players). Try again in a few minutes.")
  os.remove(DIR .. "afk.txt") G.afk.at = -1e12 G.afk.read(rclock)
  players = AI.keepPlayers
  players[1], players[2], players[3], players[4], players[5] = "Alice", "Bob", "Boss", "Carol", "Eve"
  for pid = 6, 12 do players[pid] = nil end
  MP.Settings, MP.Get = AI.keepSet, AI.keepGet
end)

test("roleplay AI 14: roleplay.txt - 6 host lines, a bad bg_name, ai_mode=xyz and no host_fallback", function()
  fresh(CFG .. "ai=on\nai_mode=xyz\nhost=H1\nhost=h1\nhost=H2\nhost=#x\nhost=H3\nhost=H4\nhost=H5\nhost=H6\nbg_name=#bad\nbg_name=Late\n")
  eq(table.concat(R.c.hosts, ","), "h1,h2,h3,h4") eq(R.c.bg_name, "") eq(R.c.ai_mode, "host") eq(R.c.host_fallback, "none")
  fresh(CFG .. "ai=on\nhost=Traffic\nhost=Bob\nbg_name=traffic\nhost_fallback=EACH\nmaxplayers_was=12\n")
  eq(table.concat(R.c.hosts, ","), "bob", "a name on both lists stayed a host") eq(R.c.bg_name, "traffic")
  eq(R.c.host_fallback, "each") eq(R.c.maxplayers_was, 12)
end)

test("roleplay AI 15: an AI car edited into an own car past the own-cars cap goes; AI cars and the traffic game set no driving records", function()
  AI.setup("ai_total=6\nhost=Bob\nown_cars=1\nmaxcars_was=2\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  eq(AI.spawn(2, 1, "simple_traffic"), nil) AI.report(2, { "2-1" })
  eq(R.isAI(2, 1), true)
  chats = {}
  eq(esVehEdited(2, 1, spawnData(2, 1, "pickup")), 1, "an edit past the cap went through")
  eq(AI.removed[#AI.removed], "2-1") eq(R.isAI(2, 1), false)
  eq(said(2), "Too many cars - you can have 1 of your own while AI traffic is on.")
  -- the old driving records (/top, records.tsv): the traffic game's AI car drives, Alice drives; only Alice counts
  players[6] = "Traffic"
  AI.setup("ai_total=6\nbg_name=Traffic\n", { noCar = { [6] = true } })
  AI.till(function() return AI.ai(6) > 0 end, 120)
  AI.spawn(6, 1, "simple_traffic", 9000, 100) AI.report(6, { "6-1" })
  eq(R.aiMarks(6), 1)
  AI.cars[1][0].v = 60
  local keepRec = exists("records.tsv") and read("records.tsv") or nil
  write("extras.txt", "top=on\nclear=off\n") rclock = rclock + 11
  for _ = 1, 130 do AI.tick(1) esTick() end
  local rec = read("records.tsv") or ""
  assert(rec:find("Alice\t", 1, true), "the test drove nobody: " .. rec)
  eq(rec:find("Traffic\t", 1, true), nil, "the traffic game got a driving record")
  eq(R.aiMarks(6), 1, "the AI car was removed as idle or by a rule")
  os.remove(DIR .. "extras.txt")
  if keepRec then write("records.tsv", keepRec) else os.remove(DIR .. "records.tsv") end
  AI.cars[1][0].v = 0
  players[6] = nil
end)

test("roleplay AI 16 (review): AI cars time no lap and are never 'here' for /zone new or a job; the traffic game casts no sky vote", function()
  AI.setup("ai_mode=each\nai_each=1\n")
  -- lap timing: an AI car driving a sprint track sets no lap; the same car not AI does (the test drives for real)
  local keepT, keepL, keepLaps = read("tracks.tsv"), read("laptimes.tsv"), read("laps.txt")
  write("tracks.tsv", "sp9\tMain St\t\tsprint\t0.00,0.00,0.00;300.00,0.00,0.00\n")
  write("laptimes.tsv", "")
  write("laps.txt", "mode=on\nradius=10\n")
  esTestLap.read = -1000
  local function drive(pid, vid)
    local c = AI.cars[pid][vid]
    for _, x in ipairs({ -20, 20, 150, 290, 310 }) do c.x, c.tim = x, c.tim + 4 esLapTick() end
    c.x = 50000 esLapTick()
  end
  AI.put(2, 1, "simple_traffic", -20)
  R.ai.mark["2:1"] = 2
  local before = n(log(), '"ev":"lap","track":"Main St"')
  drive(2, 1)
  eq(n(log(), '"ev":"lap","track":"Main St"'), before, "an AI car timed a lap")
  eq(read("laptimes.tsv"), "", "an AI car's lap was saved")
  R.ai.mark["2:1"] = nil
  AI.cars[2][1].x = -20 esLapTick()
  drive(2, 1)
  eq(n(log(), '"ev":"lap","track":"Main St"'), before + 1, "the test timed no lap")
  write("tracks.tsv", keepT) write("laptimes.tsv", keepL) write("laps.txt", keepLaps)
  esTestLap.read = -1000
  AI.cars[2][1] = nil
  -- /zone new and the delivery job's cars: Boss's own car (vid 0, x 8000), never his AI car (vid 1, x 9000, the first
  -- in pairs order)
  AI.put(3, 1, "simple_traffic", 9000)
  R.ai.mark["3:1"] = 3
  local first
  for vid in pairs(MP.GetPlayerVehicles(3)) do first = first or vid end
  eq(first, 1, "the AI car isn't the first car (the test shows nothing)")
  eq(cmd(3, "/zone new School 30"), "Zone School made here: 30 km/h, 60 m.")
  assert(read("rpzones.tsv"):find("\tSchool\ttestmap\t8000%.00\t"), read("rpzones.tsv"))
  local cars = G.job.cars(3)
  eq(#cars, 1) eq(cars[1].vid, 0)
  -- the day/night vote: Alice, Bob, Boss and Carol count (Eve is a guest); the traffic game doesn't
  players[6] = "Traffic"
  AI.setup("bg_name=Traffic\n")
  eq(esRpBg(6), true)
  eq(G.sky.voters(), 4) eq(G.sky.needed(), 3)
  -- (second review) Alice alone with the traffic game can pass a day/night vote: 1 of 1
  local keepP = { players[2], players[3], players[4], players[5] }
  players[2], players[3], players[4], players[5] = nil, nil, nil, nil
  eq(G.sky.voters(), 1) eq(G.sky.needed(), 1)
  players[2], players[3], players[4], players[5] = keepP[1], keepP[2], keepP[3], keepP[4]
  players[6] = nil
end)

test("roleplay AI 17 (second review): no bounty can be put on the background traffic game", function()
  credits(MONEY)
  players[6] = "Traffic"
  AI.setup("bg_name=Traffic\n")
  eq(esRpBg(6), true)
  local bc = G.bounty.c
  chats = {}
  G.bounty.place(1, "Traffic", bc.min, rclock)
  eq(said(1), "Traffic doesn't take part in bounties.")
  eq(bal("Alice"), 1000, "credits left the wallet")
  -- a player still can be the target (the check goes on to the quote or the next rule)
  chats = {}
  G.bounty.place(1, "Bob", bc.min, rclock)
  eq(said(1):find("doesn't take part in bounties", 1, true), nil, said(1))
  players[6] = nil
end)

-- ------------------------------------------------------------------ roleplay: AI patrol (WP6, experimental)
-- pol of the last esRp sent to a player; a spawn with the config file named; a "pur" report
function AI.pol(pid)
  local s = rpSent(pid)
  return s[#s] and tonumber(s[#s]:match('"pol":(%d+)')) or 0
end
function AI.spawnCfg(pid, vid, jbm, cfg)
  AI.put(pid, vid, jbm)
  local data = string.format('%d-%d:{"jbm":"%s","vcf":{"model":"%s","partConfigFilename":"vehicles/%s/%s.pc","parts":{}},"pos":[0,0,0]}',
    pid, vid, jbm, jbm, jbm, cfg)
  local r = esVehSpawn(pid, vid, data)
  if r == 1 then AI.cars[pid][vid] = nil end
  return r
end
function AI.pur(pid, a, o)
  R.upAt[pid] = nil
  esRpUp(pid, o and string.format('{"k":"pur","a":"%s","o":"%s"}', a, o) or string.format('{"k":"pur","a":"%s"}', a))
end
AI.EACH = "ai_mode=each\nai_each=1\nai_total=6\nai_police=nocops\n"

test("roleplay AI patrol 1: pol only in each mode with ai_police=nocops, with AI cars, nobody on duty; never a guest or in shared mode", function()
  AI.setup(AI.EACH)
  local t = AI.till(function() return AI.ai(1) > 0 end, 60)
  assert(t, "no AI cars in each mode")
  eq(rpSent(1)[#rpSent(1)], '{"b":0,"ai":1,"pol":1,"hw":0,"gh":0}')
  eq(AI.pol(2), 1) eq(AI.pol(4), 1) eq(AI.pol(5), 0, "a guest got the AI police") eq(AI.ai(5), 0)
  -- Carol goes on duty: pol 0 for everyone within a second; off duty again: back
  local s = cmd(4, "/duty")
  eq(s, "You're on police duty. Type /duty again to go off duty.")
  AI.tick(1)
  eq(AI.pol(1), 0) eq(AI.pol(4), 0) eq(AI.ai(1), 1, "the AI cars went with the AI police")
  rclock = rclock + 11
  cmd(4, "/duty")
  AI.tick(1) eq(AI.pol(1), 1)
  -- ai_police=off: never
  AI.setup("ai_mode=each\nai_each=1\n")
  AI.till(function() return AI.ai(1) > 0 end, 60)
  eq(AI.pol(1), 0)
  -- shared mode: never, also with ai_police=nocops (test AI 2 checks the host's esRp too)
  AI.setup("ai_total=6\nai_police=nocops\nhost=Bob\nhost_fallback=each\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  eq(AI.pol(2), 0)
  -- ai=off: all zeros
  fresh(CFG .. "ai_mode=each\nai_police=nocops\n") AI.fake()
  for pid in pairs(players) do AI.put(pid, 0) R.hello[pid] = rclock end
  AI.tick(60)
  for pid in pairs(players) do eq(AI.pol(pid), 0) end
end)

test("roleplay AI patrol 2: one police car of a police config is AI with pol 1; not another config, not a second, not without pol", function()
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  -- the same model in a config that isn't police: Alice's own car
  eq(AI.spawnCfg(1, 1, "fullsize", "sport"), 0)
  eq(R.isAI(1, 1), false, "a fullsize sport car became AI")
  eq(AI.spawnCfg(1, 2, "fullsize", "police"), nil, "the police car went to the inner layers")
  eq(R.ai.isPol["1:2"], 1)
  eq(AI.spawnCfg(1, 3, "fullsize", "police"), 0)
  eq(R.isAI(1, 3), false, "a second police car became AI")
  eq(AI.spawn(1, 4, "simple_traffic"), nil) eq(R.isAI(1, 4), true)
  eq(R.aiCount(1), 1, "the police car took a traffic car's place") eq(R.polCount(1), 1)
  -- the report marks both; another player's police car is never Alice's
  AI.report(1, { "1-2", "1-4", "1-3" })
  eq(R.ai.mark["1:2"], 1) eq(R.ai.mark["1:4"], 1) eq(R.ai.mark["1:3"], nil)
  eq(R.aiMarks(1), 1) eq(R.polCount(1, true), 1)
  -- an edit keeps the police car AI only as a police model
  local function cfgData(vid, m, cfg)
    return string.format('1-%d:{"jbm":"%s","vcf":{"model":"%s","partConfigFilename":"vehicles/%s/%s.pc","parts":{}},"pos":[0,0,0]}',
      vid, m, m, m, cfg)
  end
  eq(esVehEdited(1, 2, cfgData(2, "fullsize", "police")), nil) eq(R.isAI(1, 2), true)
  esVehEdited(1, 2, spawnData(1, 2, "simple_traffic"))
  eq(R.isAI(1, 2), false, "a police car edited into a traffic car stayed AI")
  -- (review) no config named in the spawn: never the police car (a player's own fast car of a police model, or a
  -- crafted spawn, would skip the inner layers); a model that has no police config never
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  eq(AI.spawn(1, 1, "scintilla"), 0) eq(R.isAI(1, 1), false, "a scintilla without a config became the police car")
  eq(AI.spawn(1, 2, "fullsize"), 0) eq(R.ai.isPol["1:2"], nil)
  eq(AI.spawnCfg(1, 3, "fullsize", "police"), nil) eq(AI.spawn(1, 4, "etki"), 0)
  eq(R.ai.isPol["1:3"], 1) eq(R.isAI(1, 4), false, "an etki became the police car")
  -- an edit of the police car that names no config, or into a faster police config: no longer AI
  esVehEdited(1, 3, spawnData(1, 3, "fullsize")) eq(R.isAI(1, 3), false,"an edit without a config kept the police car AI")
  -- (second review) only the plain patrol car, fullsize "police", is ever the AI police car: no fast or special
  -- police config of any model, also as the first police car in the window (the helper spawns only that one)
  for i, mc in ipairs({ { "scintilla", "gts_polizia" }, { "bolide", "polizia" }, { "sunburst2", "interceptor" },
                        { "etk800", "854_police_a" }, { "fullsize", "interceptor" }, { "fullsize", "bcpd" },
                        { "fullsize", "unmarked" }, { "midsize", "police" }, { "covet", "police" } }) do
    AI.setup(AI.EACH)
    AI.till(function() return AI.ai(1) > 0 end, 60)
    eq(AI.spawnCfg(1, 10 + i, mc[1], mc[2]), 0, mc[1] .. "/" .. mc[2] .. " skipped the inner layers")
    eq(R.isAI(1, 10 + i), false, mc[1] .. "/" .. mc[2] .. " became the AI police car")
    eq(AI.spawnCfg(1, 30 + i, "fullsize", "police"), nil)
    eq(R.ai.isPol["1:" .. (30 + i)], 1, "the plain patrol car isn't the AI police car")
  end
  eq(next(R.POLMOD), "fullsize") eq(next(R.POLMOD, "fullsize"), nil)
  eq(next(R.POLCFG), "fullsize/police") eq(next(R.POLCFG, "fullsize/police"), nil)
  -- shared mode: a police car of the host is never AI
  AI.setup("ai_total=6\nai_police=nocops\nhost=Bob\n")
  AI.till(function() return AI.ai(2) > 0 end, 120)
  eq(AI.spawnCfg(2, 1, "fullsize", "police"), 0) eq(R.isAI(2, 1), false)
  -- ai_police=off: never
  AI.setup("ai_mode=each\nai_each=1\n")
  AI.till(function() return AI.ai(1) > 0 end, 60)
  eq(AI.spawnCfg(1, 1, "fullsize", "police"), 0) eq(R.isAI(1, 1), false)
end)

test("roleplay AI patrol 3: a player going on duty removes the AI police within 15 s; a pol change opens a new window", function()
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  AI.spawnCfg(1, 1, "fullsize", "police") AI.spawn(1, 2, "simple_traffic")
  AI.report(1, { "1-1", "1-2" })
  eq(R.polCount(1, true), 1)
  AI.tick(70)                                         -- the window is over
  cmd(4, "/duty")
  local t = AI.till(function() return AI.removed[1] ~= nil end, 30)
  assert(t and t >= 14 and t <= 17, "the AI police went after " .. tostring(t) .. " s")
  eq(AI.removed[1], "1-1") eq(R.isAI(1, 2), true, "the traffic car went too")
  -- the helper sets its traffic up again: a new window for the traffic car without police
  eq(AI.spawn(1, 3, "simple_traffic"), 0, "no window after the change")  -- (the share is full: one traffic car)
  esOnDeleted(1, 2) AI.cars[1][2] = nil
  eq(AI.spawn(1, 4, "simple_traffic"), nil, "no window after the change")
  eq(AI.spawnCfg(1, 5, "fullsize", "police"), 0, "a police car with pol 0")
end)

test("roleplay AI patrol 4: pur - start, arrest (slow, once in 2 minutes, no reward), evade, offences, odd reports, who may send", function()
  credits(MONEY)
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  AI.spawnCfg(1, 1, "fullsize", "police") AI.spawn(1, 2, "simple_traffic")
  AI.report(1, { "1-1", "1-2" })
  chats = {}
  local before = log()
  AI.pur(1, "start")
  eq(R.lvl("alice"), 1) eq(said(1), "You're now wanted (level 1) - the AI police saw you.") eq(bal("Alice"), 1000)
  AI.pur(1, "start") eq(R.lvl("alice"), 1, "a second start raised the level")
  -- moving fast: the server doesn't agree, no arrest
  AI.cars[1][0].v = 80 AI.tick(2)
  AI.pur(1, "arrest") eq(R.lvl("alice"), 1) eq(bal("Alice"), 1000)
  AI.cars[1][0].v = 0 AI.tick(2)
  chats, client = {}, {}
  local carol = bal("Carol")
  AI.pur(1, "arrest")
  eq(R.lvl("alice"), 0) eq(bal("Alice"), 950) eq(bal("Carol"), carol, "somebody got a reward")
  eq(said(1), "The AI police stopped you: 50 credits fine.")
  local fz
  for _, c in ipairs(client) do if c.id == 1 and c.ev == "esRpFz" then fz = c.data end end
  -- (second review) the helper holds the car exactly as long as the server's arrest window (jail 10, the game's
  -- police let go after about 5 s): never frozen while the panel already says free
  eq(fz, "5", "the helper's freeze and the arrest window differ")
  eq(R.jail[1].till - R.jail[1].at, 5, "a reset counts as fleeing after the game let the car go")
  local new = log():sub(#before + 1)
  assert(new:find('"ev":"rparrest","cop":"","ai":1,"name":"Alice","lvl":1,"n":50,"r":0', 1, true), new)
  assert(new:find('"ev":"rpfine"', 1, true) and new:find('"why":"arrest"', 1, true), new)
  -- once in 2 minutes
  AI.pur(1, "start") AI.pur(1, "arrest") eq(bal("Alice"), 950) eq(R.lvl("alice"), 1)
  AI.tick(121)
  AI.pur(1, "arrest") eq(bal("Alice"), 900) eq(R.lvl("alice"), 0)
  -- evade: one line a minute, nothing else
  chats = {}
  AI.pur(1, "evade") AI.pur(1, "evade")
  eq(said(1), "You got away from the AI police.") eq(bal("Alice"), 900) eq(R.lvl("alice"), 0)
  -- offences are only logged; odd reports are dropped
  chats = {}
  before = log()
  AI.pur(1, "off", "speeding") AI.pur(1, "off", "flying")
  for _, d in ipairs({ '{"k":"pur","a":"start","x":1}', '{"k":"pur","a":"START"}', '{"k":"pur","a":"release"}',
                       '{"k":"pur","a":"off"}', '{"k":"pur","a":"off","o":"speeding","x":1}', '{"k":"pur", "a":"start"}',
                       '{"k":"pur","a":"start"} ' }) do
    R.upAt[1] = nil esRpUp(1, d)
  end
  eq(R.lvl("alice"), 0) eq(bal("Alice"), 900) eq(said(1), "") eq(log(), before, "an event for an offence or an odd report")
  -- a guest (no AI cars, pol 0), a player who isn't a host (/rp ai off), busy, someone on duty: dropped
  AI.pur(5, "start") eq(R.lvl("eve"), 0)
  cmd(2, "/rp ai off") AI.tick(1)
  AI.pur(2, "start") eq(R.lvl("bob"), 0)
  busy[3] = true AI.pur(3, "start") eq(R.lvl("boss"), 0) busy[3] = nil
  cmd(4, "/duty") AI.tick(1)
  AI.pur(1, "start") eq(R.lvl("alice"), 0, "a start with a player on duty")
  -- credits off: a warning, the level goes, the car is held
  credits(nil)
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  AI.spawn(1, 2, "simple_traffic") AI.report(1, { "1-2" })
  chats = {}
  AI.pur(1, "start") AI.pur(1, "arrest")
  eq(R.lvl("alice"), 0) eq(to(1)[2], "The AI police stopped you. This is a warning.")
  credits(MONEY)
end)

test("roleplay AI patrol 5: a missing police car asks for a refill at most once in 10 minutes", function()
  AI.setup(AI.EACH, { noEve = true })
  AI.till(function() return AI.ai(1) > 0 end, 60)
  AI.spawn(1, 1, "simple_traffic") AI.report(1, { "1-1" })
  local t = AI.till(function() return AI.ai(1) == 0 end, 120)
  assert(t and t >= 88 and t <= 92, "refill after " .. tostring(t) .. " s")
  AI.till(function() return AI.ai(1) == 1 end, 20)
  AI.tick(500)
  eq(AI.ups(1), 2, "refills for the police car")
  eq(R.isAI(1, 1), true)
end)

test("roleplay AI patrol 6: an offence is one server log line in 10 s per player, only the known words", function()
  AI.setup(AI.EACH)
  AI.till(function() return AI.ai(1) > 0 end, 60)
  local out = {}
  print = function(s) out[#out + 1] = s end
  local ok, err = pcall(function()
    AI.pur(1, "off", "speeding") AI.pur(1, "off", "racing") AI.pur(1, "off", "flying")
    AI.tick(5) AI.pur(1, "off", "racing")
    AI.tick(6) AI.pur(1, "off", "flying") AI.pur(1, "off", "racing")
  end)
  print = _print
  assert(ok, err)
  local lines = {}
  for _, s in ipairs(out) do if s:find("AI police saw an offence", 1, true) then lines[#lines + 1] = s end end
  eq(#lines, 2, table.concat(lines, " | "))
  eq(lines[1], "EasyServerStats: roleplay AI police saw an offence by player 1: speeding")
  eq(lines[2], "EasyServerStats: roleplay AI police saw an offence by player 1: racing")
  eq(R.lvl("alice"), 0, "an offence raised the level")
end)

-- (AI traffic's own fakes back)
MP.GetPositionRaw, MP.GetPlayerVehicles, MP.RemoveVehicle = AI.keepRaw, AI.keepVeh, AI.keepRm
MP.Settings, MP.Get, G.rules.blocked = AI.keepSet, AI.keepGet, AI.keepBlocked
os.remove(DIR .. "mapvote.txt") os.remove(DIR .. "reserved.txt") os.remove(DIR .. "bans.txt")
busy = {}

-- put everything back
for _, f in ipairs(FILES) do
  if keepFiles[f] then write(f, keepFiles[f]) else os.remove(DIR .. f) end
end
R.c = { on = false, file = false }
R.clear()
R.hello, R.sent, R.zgame, R.zbad, R.zones, R.cfgAt = {}, {}, {}, false, {}, -1e12
players = keepPlayers
MP.GetPositionRaw, MP.GetPlayerVehicles, MP.IsPlayerGuest, MP.RemoveVehicle = keepPos, keepVeh, keepGuest, keepRemove
esTestLap.map = keepMap
G.job.run = {}
G.inGame = keepInGame
G.cars, G.last = {}, {}
E.cfgAt = -1e9
G.cfgNow()
os.time = rt
end

_print(string.format("%d passed, %d failed", passed, failed))
os.exit(failed == 0 and 0 or 1)
