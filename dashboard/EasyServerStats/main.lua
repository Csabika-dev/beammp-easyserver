-- BeamMP EasyServer - player statistics plugin
-- Records joins, leaves and the player count once a minute so the dashboard
-- can show player analytics. Stores only player names and times, locally.
-- It also enforces the allow-list ("Who can join" in the dashboard).
-- Files (next to this script):
--   events.log     one JSON line per event
--   online.json    who is online right now (refreshed every 30 s)
--   allowlist.txt  written by the dashboard: "mode=on|off" + one name per line
--   mapvote.txt    written by the dashboard: "mode=on|off" + maps players may vote for
--   extras.txt     written by the dashboard: car cleanup + chat command settings (key=value)
--   records.tsv    server records for /top (name, top speed, distance, longest drive)
--   moderation.txt written by the dashboard: admins, chat filter, anti-spam, anti-bot settings
--   bans.txt       written by the dashboard: name<TAB>until (0 = forever)<TAB>reason
--   actions.txt    written by the dashboard: kick / mute / chat messages to run now
--   verified.txt   players who passed the anti-bot check (one name per line)
--   messages.txt   written by the dashboard: welcome message + timed announcements
--   bridge.txt     written by the dashboard: "bridge=on" sends the game chat to Discord (via events.log)
--   maintenance.txt written by the dashboard: "on|off", "message=...", then names that may still join
--   tools.txt      written by the dashboard: /tp and /repair settings (key=value); needs the client mod
--                  easyserver_tools.zip that the dashboard puts into Resources/Client
--   vehicles.txt   written by the dashboard: vehicle rules (blocked cars and props, spawn cooldown, spam limit)
--   tracks.tsv / laptimes.tsv / laps.txt  lap times: tracks made in the game with /track, best laps, on/off (see below)
--   games.txt, traps.tsv, trapspeeds.tsv, gamestats.tsv, seasonstats.tsv, badges.tsv, season.txt, seasons.tsv,
--   livemap.txt / livemap.json   races, cops and robbers, speed traps, badges, seasons, live map (see below)
--   chat.log       every chat message, for the dashboard's chat history (only while it's on; rolls over at 5 MB)
--   challenges.txt / challenges.tsv  daily and weekly challenges: the owner's settings, and the picks and
--                  everyone's progress (see below)
--   reserved.txt   written by the dashboard: reserved places (on=on|off, places=1..5, admins=on|off, name=...):
--                  when the server is full, those players may still join, up to "places" over the limit
--   sky.txt        written by the dashboard: day and night votes (on, votes, admin, day, night, fixed, minutes,
--                  cooldown, min); the helper mod sets the time of day on each player's screen (see below)
--   afk.txt        written by the dashboard: AFK kick (on=on|off, minutes=3..60, when=full|always, reserved=on|off)
--   ping.txt       written by the dashboard: high-ping kick (on=on|off, limit=150..700, secs=30..300, warns=1..3,
--                  reserved=on|off)
--   rules.txt      written by the dashboard: server rules (on=on|off, v=version, strict=on|off, line=...)
--   rulesok.tsv    who agreed to the rules: lower-case name<TAB>version<TAB>time (only while the rules are on)
--   appeals.txt    written by the dashboard: ban appeals (on=, how=, contact=, code=name<TAB>code<TAB>state<TAB>answer)
--   roleplay.txt   written by the dashboard: roleplay (police duty, speed zones, wanted levels, fines; see below)
--   rpzones.tsv    speed zones made in the game with /zone new (written here only, see below)

local DIR = "Resources/Server/EasyServerStats/"
local EVENTS = DIR .. "events.log"
local ONLINE = DIR .. "online.json"
local ALLOW = DIR .. "allowlist.txt"
local VOTEFILE = DIR .. "mapvote.txt"
local EXTRAS = DIR .. "extras.txt"
local RECORDS = DIR .. "records.tsv"
local MODFILE = DIR .. "moderation.txt"
local BANS = DIR .. "bans.txt"
local ACTIONS = DIR .. "actions.txt"
local VERIFIED = DIR .. "verified.txt"
local MSGFILE = DIR .. "messages.txt"
local BRIDGEFILE = DIR .. "bridge.txt"
local MAINTFILE = DIR .. "maintenance.txt"
local TOOLSFILE = DIR .. "tools.txt"
local VEHFILE = DIR .. "vehicles.txt"
-- Small helpers every section shares. The file's main part is at Lua's limit of 200 local variables, so they hang
-- on one table (it took the place of the local MAX_LOG).
local U = { MAX_LOG = 20 * 1024 * 1024 }   -- roll the log over at 20 MB

-- The one cleaning function for text that came from a player before it is shown, compared or written to a file:
-- every control character (NUL, tab, CR, LF, Ctrl-Z...) and the three Unicode line separators (U+2028, U+2029,
-- U+0085) become `with` (a space; "" takes them out). A reader that splits a file into lines at any of them would
-- lose the line (the dashboard's chat history, a report's chat lines, the Discord bridge), and Ctrl-Z ends a text
-- file on Windows.
function U.clean(s, with)
  with = with or " "
  s = tostring(s or ""):gsub("%c", with):gsub("\226\128[\168\169]", with):gsub("\194\133", with)
  return s
end

-- the text as players see it: cleaned, and without the game's ^ codes (taken out until none is left: one pass
-- turns "^^44" into "^4")
function U.plain(s)
  s = U.clean(s)
  local n
  repeat s, n = s:gsub("%^%w", "") until n == 0
  return s
end

-- What goes into a file the dashboard reads, one row or many: tabs and line ends stay (they are the file's own),
-- every other control character and the Unicode line separators become a space. Used at every write.
function U.rows(text)
  text = tostring(text):gsub("[\0-\8\11-\31\127]", " "):gsub("\226\128[\168\169]", " "):gsub("\194\133", " ")
  return text
end

-- A whole number from lo to hi that a player or an admin typed, or nil: digits only (no sign, no "1e9", no "0x10",
-- no "nan"), and few enough of them that Lua still counts exactly. A command answers nil with a plain line and
-- changes nothing.
function U.num(s, lo, hi)
  s = tostring(s or "")
  if not s:match("^%d+$") or #s > 9 then return nil end
  local n = math.floor(tonumber(s))
  if n < lo or n > hi then return nil end
  return n
end

-- A file opened for reading, in binary mode: in text mode Windows ends the file at the first Ctrl-Z byte, so one
-- such byte in a ban's reason or a welcome text would hide every line after it from the plugin. What comes back
-- reads like a text file did (lines without their "\r\n" or "\n", "\r\n" counted as one character), and a NUL
-- byte is a character like any other. nil (and io.open's message and number) when the file isn't there.
function U.open(path)
  local f, err, code = io.open(path, "rb")
  if not f then return nil, err, code end
  local h = {}
  function h.close() f:close() return true end
  function h.read(_, n)
    local raw = f:read(n)
    if raw == nil then return nil end
    local text = raw:gsub("\r\n", "\n")
    if type(n) ~= "number" then return text end
    while #text < n do                       -- as many characters as asked for, like a text file gave
      raw = f:read(n - #text)
      if not raw then break end
      text = (text .. raw):gsub("\r\n", "\n")
    end
    return text
  end
  function h.lines()
    local text, pos = f:read("a") or "", 1
    return function()
      if pos > #text then return nil end
      local e = text:find("\n", pos, true)
      local line = text:sub(pos, (e or #text + 1) - 1)
      pos = (e or #text) + 1
      if line:sub(-1) == "\r" then line = line:sub(1, -2) end
      return line
    end
  end
  return h
end

-- What the game reads as the car in a spawn or edit packet ("USER:name:0-1:{json}"): the "jbm" at the top of the
-- JSON, read the way a JSON reader does - not the first "jbm" that shows up in the text, which the sender chooses
-- (one inside "vcf", the key twice, or the key written as "jbm"). Returns the models as written (every one
-- when the key is there more than once: readers differ on which one wins) and whether the text was read for
-- certain. Not certain: no JSON, JSON that isn't well-formed (readers differ on what they make of that), a model
-- that isn't text, or one no car's folder can have (empty, over 80 bytes, part of a path, control characters).
U.ESC = { ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }
function U.carRead(s, at, out)
  local function ws(p) return s:find("[^ \t\r\n]", p) or #s + 1 end
  -- a string that starts at p: where it ends, and (when asked for) what it says
  local function str(p, want)
    local q, parts = p + 1, want and {} or nil
    while true do
      local e = s:find('["\\]', q)
      if not e then error("string") end
      if parts then parts[#parts + 1] = s:sub(q, e - 1) end
      if s:byte(e) == 34 then return e + 1, parts and table.concat(parts) end
      q = e + 2
      if parts then
        local c = s:sub(e + 1, e + 1)
        if c == "u" then
          local hex = s:match("^%x%x%x%x", e + 2)
          if not hex then error("escape") end
          parts[#parts + 1] = utf8.char(tonumber(hex, 16))
          q = e + 6
        elseif U.ESC[c] then parts[#parts + 1] = U.ESC[c]
        else error("escape") end
      end
    end
  end
  -- any value that starts at p: where it ends
  local function skip(p, depth)
    local c = s:byte(p)
    if c == 34 then return (str(p)) end
    if c == 123 or c == 91 then
      if depth > 64 then error("deep") end
      local close = c == 123 and 125 or 93
      p = ws(p + 1)
      if s:byte(p) == close then return p + 1 end
      while true do
        if c == 123 then
          if s:byte(p) ~= 34 then error("key") end
          p = ws(str(p))
          if s:byte(p) ~= 58 then error("colon") end
          p = ws(p + 1)
        end
        p = ws(skip(p, depth + 1))
        local d = s:byte(p)
        if d == close then return p + 1 end
        if d ~= 44 then error("comma") end
        p = ws(p + 1)
      end
    end
    local e = s:match("^[%w%.%+%-]+()", p)       -- a number, true, false, null
    if not e then error("value") end
    return e
  end
  local p, seen = ws(at + 1), {}
  if s:byte(p) ~= 125 then
    while true do
      if s:byte(p) ~= 34 then error("key") end
      local key
      p, key = str(p, true)
      p = ws(p)
      if s:byte(p) ~= 58 then error("colon") end
      p = ws(p + 1)
      if key == "jbm" then
        if s:byte(p) ~= 34 then error("model") end
        local m
        p, m = str(p, true)
        if m == "" or #m > 80 or U.clean(m, "") ~= m or m:find('[/\\:%*%?"<>|]') or m:find("^[ %.]") or m:find("[ %.]$") then
          error("model")
        end
        if not seen[m] then seen[m] = true out[#out + 1] = m end
      else
        p = skip(p, 1)
      end
      p = ws(p)
      local d = s:byte(p)
      if d == 125 then break end
      if d ~= 44 then error("comma") end
      p = ws(p + 1)
    end
  end
  if ws(p + 1) <= #s then error("more") end
end
function U.car(data)
  local s, out = tostring(data or ""), {}
  local at = s:find("{", 1, true)
  if not at then return out, false end
  return out, (pcall(U.carRead, s, at, out))
end

-- U+2028, U+2029 and U+0085 are escaped too, so that one JSON line stays one line for every reader
local function jsonEscape(s)
  s = tostring(s or "")
  s = s:gsub('[%c"\\]', function(c)
    if c == '"' then return '\\"' elseif c == "\\" then return "\\\\" end
    return string.format("\\u%04x", c:byte())
  end)
  s = s:gsub("\226\128([\168\169])", function(c) return c == "\168" and "\\u2028" or "\\u2029" end):gsub("\194\133", "\\u0085")
  return s
end

local function append(line)
  local f = io.open(EVENTS, "a")
  if not f then return end
  local size = f:seek("end")
  if size and size > U.MAX_LOG then
    f:close()
    os.remove(EVENTS .. ".1")
    os.rename(EVENTS, EVENTS .. ".1")
    f = io.open(EVENTS, "a")
    if not f then return end
  end
  f:write((U.rows(line):gsub("\n", " ")), "\n")     -- one event, one line
  f:close()
end

local function event(kind, extra)
  append(string.format('{"t":%d,"ev":"%s"%s}', os.time(), kind, extra or ""))
end

-- What a car's position packet says comes straight from the player's game, and a modified game can
-- send anything: text or a table where a number belongs, a missing value, infinity. One such value
-- used in a sum is a Lua error that stops the whole timer for everyone, so every reader goes through
-- these two: three real numbers no map is big enough for, or nothing (the car is then skipped).
local function vec3(v)
  if type(v) ~= "table" then return nil end
  local x, y, z = v[1], v[2], v[3]
  if z == nil then z = 0 end
  if math.type(x) == nil or math.type(y) == nil or math.type(z) == nil then return nil end
  -- "not <=" instead of ">" so that not-a-number is refused too
  if not (math.abs(x) <= 1e6 and math.abs(y) <= 1e6 and math.abs(z) <= 1e6) then return nil end
  return x, y, z
end
-- the car's own clock (seconds): tonumber() alone lets "1e999" (infinity) through
local function carClock(v)
  local n = tonumber(v)
  if n and math.abs(n) <= 1e9 then return n end
  return nil
end

local function writeOnline()
  local names = {}
  local players = MP.GetPlayers() or {}
  -- the roleplay background traffic game (esRpBg, a global like esGameNow) is no player for the lists or the ping
  for pid, name in pairs(players) do
    if not (esRpBg and esRpBg(pid)) then names[#names + 1] = '"' .. jsonEscape(name) .. '"' end
  end
  -- the players' average ping, for the dashboard's lag graph (the game sends it with every position), and each
  -- player's own ping for the Players page ("pings": name -> whole ms; only players with a reading)
  local sum, n, pings = 0, 0, {}
  for pid, _ in pairs(players) do
    local ok, vs = pcall(MP.GetPlayerVehicles, pid)
    if esRpBg and esRpBg(pid) then ok = false end
    if ok and type(vs) == "table" then
      for vid, _ in pairs(vs) do
        local ok2, raw = pcall(MP.GetPositionRaw, pid, vid)
        local ping = ok2 and type(raw) == "table" and tonumber(raw.ping)
        if ping and ping >= 0 then
          if ping < 5 then ping = ping * 1000 end      -- sent in seconds by some game versions
          if ping < 10000 then
            sum, n = sum + ping, n + 1
            pings[#pings + 1] = string.format('"%s":%d', jsonEscape(players[pid]), math.min(9999, math.floor(ping + 0.5)))
          end
        end
        break
      end
    end
  end
  local game = esGameNow and esGameNow()      -- a race or game running (see esGameNow)
  local bgN, bgCars, bgMoved = 0, 0, 0
  if esRpBgN then bgN, bgCars, bgMoved = esRpBgN() end
  local f = io.open(ONLINE .. ".tmp", "w")
  if not f then return end
  f:write(string.format('{"t":%d,"players":[%s]%s%s%s%s}', os.time(), table.concat(names, ","), n > 0 and string.format(',"ping":%d', math.floor(sum / n + 0.5)) or "",
    n > 0 and (',"pings":{' .. table.concat(pings, ",") .. "}") or "",
    game and string.format(',"game":"%s"', game) or "",
    bgN > 0 and string.format(',"bg":{"cars":%d,"moved":%d}', bgCars, bgMoved) or ""))
  f:close()
  os.remove(ONLINE)
  os.rename(ONLINE .. ".tmp", ONLINE)
end

function esOnJoin(id)
  event("join", string.format(',"id":%d,"name":"%s"%s', id, jsonEscape(MP.GetPlayerName(id)), (esRpBg and esRpBg(id)) and ',"bg":true' or ""))
  writeOnline()
  if esModJoin then esModJoin(id) end
end

local votes = {}          -- player id -> map name
local voteStarted = 0
local lastChange = os.time() - 240  -- allow a vote 1 minute after start
local pending = nil
local VOTE_TIMEOUT = 300  -- votes older than 5 minutes are forgotten
local COOLDOWN = 300      -- at most one map change per 5 minutes

function esOnLeave(id)
  votes[id] = nil
  if esMsgLeft then esMsgLeft(id) end
  if esPlayerLeft then esPlayerLeft(id) end
  local bg = esRpBg and esRpBg(id)            -- asked before the roleplay leave layer forgets the player
  if esModLeft then esModLeft(id) end
  event("leave", string.format(',"id":%d,"name":"%s"%s', id, jsonEscape(MP.GetPlayerName(id)), bg and ',"bg":true' or ""))
  writeOnline()
end

-- Allow-list. The file is read on every join attempt, so changes in the
-- dashboard work immediately - no server restart needed.
local function trim(s)
  return (tostring(s or ""):gsub("^%s+", ""):gsub("%s+$", ""))
end

local function readAllowList()
  local f = U.open(ALLOW)
  if not f then return false, {} end
  local on, names = false, {}
  for line in f:lines() do
    line = trim(line)
    local mode = line:match("^mode%s*=%s*(%a+)$")
    if mode then
      on = mode:lower() == "on"
    elseif line ~= "" and line:sub(1, 1) ~= "#" then
      names[line:lower()] = true
    end
  end
  f:close()
  return on, names
end

function esOnAuth(name, role, isGuest, identifiers)
  if esModAuth then
    local why = esModAuth(tostring(name or ""), isGuest, identifiers)
    if why then return why end
  end
  local on, names = readAllowList()
  if not on then return end
  name = tostring(name or "")
  if not isGuest and names[name:lower()] then return end
  event("denied", string.format(',"name":"%s","guest":%s', jsonEscape(name), isGuest and "true" or "false"))
  if isGuest then
    return "This server is invite-only. Log in with your BeamMP account and ask the owner to add you."
  end
  return "This server is invite-only and " .. name .. " is not on the list. Ask the server owner to add you."
end

-- Map vote: players type /vote in chat. The plugin counts the votes; when a
-- map gets a majority it writes a "mapvote" event and the dashboard switches
-- the map and restarts the server (BeamMP can't change the map live).
local function readVote()
  local f = U.open(VOTEFILE)
  if not f then return false, {} end
  local on, maps = false, {}
  for line in f:lines() do
    line = trim(line)
    local mode = line:match("^mode%s*=%s*(%a+)$")
    if mode then
      on = mode:lower() == "on"
    elseif line ~= "" and line:sub(1, 1) ~= "#" then
      maps[#maps + 1] = line
    end
  end
  f:close()
  return on and #maps > 0, maps
end

-- Game chat in the server's language (dashboard: Config -> Welcome message & announcements).
--   chatlang.tsv  written by the dashboard: English <TAB> translation [<TAB> hud], one per line; missing = English
-- {} in the English text stands for a name, a number or another message; the translation uses {} in the
-- same order or {1}, {2}... Lines marked hud are also sent to the helper mod for the on-screen text.
-- The owner's own text (welcome, announcements) is sent as written.
local i18n = { at = -100, sig = "", exact = nil, pats = nil, hud = "{}" }

function i18n.read(t)
  if t - i18n.at < 30 then return end
  i18n.at = t
  local f = U.open(DIR .. "chatlang.tsv")
  local text = f and f:read("a") or ""
  if f then f:close() end
  if text == i18n.sig then return end
  i18n.sig = text
  local exact, pats, hud = {}, {}, {}
  for line in text:gmatch("[^\n]+") do
    local en, tr, mark = line:match("^([^\t]+)\t([^\t\r]+)\t?([^\t\r]*)")
    if en then
      if mark == "hud" then hud[#hud + 1] = '"' .. jsonEscape(en) .. '":"' .. jsonEscape(tr) .. '"' end
      if mark == "hud" and en:find("{}", 1, true) then
        -- on-screen only ("{} left"): too loose to match chat messages with
      elseif en:find("{}", 1, true) then
        local pat = (en:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0"):gsub("{}", "(.-)"))
        pats[#pats + 1] = { pat = "^" .. pat .. "$", tr = tr, len = #(en:gsub("{}", "")) }
      else
        exact[en] = tr
      end
    end
  end
  table.sort(pats, function(a, b) return a.len > b.len end)   -- the most specific message first
  if next(exact) == nil and #pats == 0 then exact, pats = nil, nil end
  i18n.exact, i18n.pats, i18n.hud = exact, pats, "{" .. table.concat(hud, ",") .. "}"
end

function i18n.tr(text, depth)
  if not i18n.pats or text == "" or text:match("^[%d%s%.,:%+%-/%%]*$") then return text end
  local pre, core, post = text:match("^(%s*)(.-)(%s*)$")
  local hit = i18n.exact[core]
  if hit then return pre .. hit .. post end
  for _, p in ipairs(i18n.pats) do
    local caps = { core:match(p.pat) }
    if caps[1] ~= nil then
      local n = 0
      local out = p.tr:gsub("{(%d*)}", function(d)
        if d == "" then n = n + 1 d = n else d = tonumber(d) end
        local c = caps[d] or ""
        if depth < 2 then c = i18n.tr(c, depth + 1) end      -- "for the next one", "north-east"...
        return c
      end)
      return pre .. out .. post
    end
  end
  return text
end

local function say(id, text)
  i18n.read(os.time())
  MP.SendChatMessage(id, i18n.tr(tostring(text), 0))
end

function esOnChat(id, name, message)
  if esModChat and esModChat(id, tostring(name or ""), tostring(message or "")) then return 1 end
  local cmd, arg = tostring(message or ""):match("^%s*/(%a+)%s*(.-)%s*$")
  if not cmd or cmd:lower() ~= "vote" then return esExtraChat(id, name, message, cmd, arg) end
  local on, maps = readVote()
  if not on then say(id, "Map voting is turned off on this server.") return 1 end
  if pending then say(id, "The map is already changing to " .. pending .. ".") return 1 end
  if arg == "" then
    say(id, "Vote for the next map - type /vote and a number:")
    local line = {}
    for i, m in ipairs(maps) do
      line[#line + 1] = i .. ") " .. m
      if #line == 4 or i == #maps then say(id, table.concat(line, "   ")) line = {} end
    end
    return 1
  end
  local pick = maps[U.num(arg, 1, #maps) or 0]      -- a whole number from the list, or a map's name
  if not pick then
    for _, m in ipairs(maps) do if m:lower() == arg:lower() then pick = m end end
  end
  if not pick then say(id, "Unknown map. Type /vote to see the list.") return 1 end
  local wait = COOLDOWN - (os.time() - lastChange)
  if wait > 0 then say(id, "The map was changed recently - you can vote again in " .. math.ceil(wait / 60) .. " min.") return 1 end
  if os.time() - voteStarted > VOTE_TIMEOUT then votes = {} end
  if next(votes) == nil then voteStarted = os.time() end
  votes[id] = pick
  local n = 0
  for _, m in pairs(votes) do if m == pick then n = n + 1 end end
  local online = (MP.GetPlayerCount() or 1) - (esRpBgN and esRpBgN() or 0)   -- the traffic game never votes
  local needed = math.floor(math.max(1, online) / 2) + 1
  if n >= needed then
    pending, lastChange, votes = pick, os.time(), {}
    event("mapvote", string.format(',"map":"%s","by":"%s"', jsonEscape(pick), jsonEscape(name)))
    say(-1, "Vote passed! The server switches to " .. pick .. " in about 30 seconds - you'll reconnect on the new map.")
  else
    say(-1, tostring(name) .. " voted for " .. pick .. " (" .. n .. "/" .. needed .. " votes). Type /vote to join in.")
  end
  return 1
end

-- ---------------------------------------------------------------------------
-- Car cleanup, abandoned cars and chat commands (Config -> Cars & chat in the
-- dashboard). Settings come from extras.txt; without the file the defaults
-- below apply: the scheduled cleanup is ON (every day at 04:00), the rest OFF.
local cfg = { clear = true, every = 24, at = "04:00", warn = 30,
              afk = false, afk_minutes = 5,
              countdown = false, tag = false, top = false,
              tags = { "DRIFT", "COP", "CRUISE", "RACE", "CHILL", "AFK" } }
local cfgRead = -1000

local VALID_EVERY = { [1] = true, [2] = true, [3] = true, [4] = true, [6] = true, [8] = true, [12] = true, [24] = true }

local function readExtras(now)
  if now - cfgRead < 10 then return end
  cfgRead = now
  local f = U.open(EXTRAS)
  if not f then return end
  local c = { clear = true, every = 24, at = "04:00", warn = 30, afk = false, afk_minutes = 5,
              countdown = false, tag = false, top = false, tags = cfg.tags }
  for line in f:lines() do
    local k, v = trim(line):match("^([%w_]+)%s*=%s*(.-)$")
    if k then
      if k == "clear" or k == "afk" or k == "countdown" or k == "tag" or k == "top" then
        c[k] = v:lower() == "on"
      elseif k == "every" then
        local n = tonumber(v); if n and VALID_EVERY[n] then c.every = n end
      elseif k == "at" then
        local h, m = v:match("^(%d%d?):(%d%d)$")
        if h and tonumber(h) < 24 and tonumber(m) < 60 then c.at = string.format("%02d:%02d", tonumber(h), tonumber(m)) end
      elseif k == "warn" then
        local n = tonumber(v); if n and n >= 0 and n <= 60 then c.warn = math.floor(n) end
      elseif k == "afk_minutes" then
        local n = tonumber(v); if n and n >= 2 and n <= 120 then c.afk_minutes = math.floor(n) end
      elseif k == "tags" then
        local t = {}
        for w in v:gmatch("[^,]+") do
          w = trim(w):upper():gsub("[^%w%-]", ""):sub(1, 12)
          if w ~= "" and #t < 20 then t[#t + 1] = w end
        end
        if #t > 0 then c.tags = t end
      end
    end
  end
  f:close()
  cfg = c
end

local function players() return MP.GetPlayers() or {} end
local function anyoneOnline() return next(players()) ~= nil end

local function removeAllCars()
  local n = 0
  for pid, _ in pairs(players()) do
    local vs = MP.GetPlayerVehicles(pid)
    if type(vs) == "table" then
      for vid, _ in pairs(vs) do MP.RemoveVehicle(pid, vid) n = n + 1 end
    end
  end
  return n
end

-- the cleanup runs at "at" and then every "every" hours (every = 24: once a day)
local function nextClear(now)
  local t = os.date("*t", now)
  local h, m = cfg.at:match("^(%d+):(%d+)$")
  local base = os.time({ year = t.year, month = t.month, day = t.day, hour = tonumber(h), min = tonumber(m), sec = 0 }) - 86400
  local step = cfg.every * 3600
  return base + (math.floor((now - base) / step) + 1) * step
end

local function fmtLeft(s)
  if s >= 120 then return math.floor(s / 60 + 0.5) .. " minutes" end
  if s >= 60 then return "1 minute" end
  return s .. " seconds"
end

local WARN_AT = { 3600, 1800, 1200, 900, 600, 300, 120, 60, 30, 10, 5, 4, 3, 2, 1 }
local clearAt, lastLeft, clearKey = nil, nil, nil

local function cleanupTick(now)
  if not cfg.clear then clearAt = nil return end
  local key = cfg.every .. "@" .. cfg.at .. "/" .. cfg.warn
  if key ~= clearKey or not clearAt then          -- (re)plan after a settings change
    clearKey, clearAt = key, nextClear(now)
    lastLeft = clearAt - now
  end
  local left = clearAt - now
  local warnSecs = math.min(cfg.warn * 60, cfg.every * 3600 - 60)
  for _, s in ipairs(WARN_AT) do
    if s <= warnSecs and lastLeft > s and left <= s and left > 0 and anyoneOnline() then
      if s > 10 then
        say(-1, "Scheduled cleanup: all cars will be removed in " .. fmtLeft(s) .. ".")
      else
        say(-1, "Removing all cars in " .. s .. "...")
      end
    end
  end
  if warnSecs > 0 and lastLeft > warnSecs and left <= warnSecs and left > 0 and anyoneOnline() then
    local listed = false
    for _, s in ipairs(WARN_AT) do if s == warnSecs then listed = true end end
    if not listed then say(-1, "Scheduled cleanup: all cars will be removed in " .. fmtLeft(warnSecs) .. ".") end
  end
  lastLeft = left
  if left <= 0 then
    local n = removeAllCars()
    event("cleanup", string.format(',"cars":%d', n))
    if n > 0 or anyoneOnline() then
      say(-1, "Cleanup done - " .. n .. " car" .. (n == 1 and "" or "s") .. " removed. Spawn a fresh one and have fun!")
    end
    clearAt = nextClear(now + 1)
    lastLeft = clearAt - now
  end
end

-- Positions (abandoned cars + records), sampled every 2 seconds
local seen = {}        -- "pid:vid" -> { x, y, z, still = time it last moved, warned }
local stats = {}       -- player name -> { speed, dist, streak }
local driving = {}     -- pid -> seconds driven since the last reset
local statsDirty = false

local function loadRecords()
  local f = U.open(RECORDS)
  if not f then return end
  for line in f:lines() do
    local name, sp, di, st = line:match("^([^\t]+)\t([%d%.]+)\t([%d%.]+)\t([%d%.]+)$")
    if name then stats[name] = { speed = tonumber(sp), dist = tonumber(di), streak = tonumber(st) } end
  end
  f:close()
end

local function saveRecords()
  if not statsDirty then return end
  statsDirty = false
  local f = io.open(RECORDS .. ".tmp", "w")
  if not f then return end
  for name, r in pairs(stats) do
    f:write(U.rows(string.format("%s\t%.1f\t%.3f\t%d\n", name, r.speed, r.dist, r.streak)))
  end
  f:close()
  os.remove(RECORDS)
  os.rename(RECORDS .. ".tmp", RECORDS)
end

local function rec(pid)
  local name = U.clean(MP.GetPlayerName(pid) or "", "")
  if name == "" then return nil end
  stats[name] = stats[name] or { speed = 0, dist = 0, streak = 0 }
  return stats[name]
end

local function endStreak(pid)
  local d = driving[pid]
  if d and d > 0 and cfg.top then
    local r = rec(pid)
    if r and d > r.streak then r.streak = d statsDirty = true end
  end
  driving[pid] = 0
end

local function sampleTick(now)
  if not (cfg.afk or cfg.top) then seen = {} return end
  local still = {}
  for pid, _ in pairs(players()) do
    -- roleplay AI traffic (globals, like esGameNow): the background traffic game and AI cars set no records and
    -- are never removed as idle here (the roleplay part removes AI cars whose clock stands still)
    local vs = not (esRpBg and esRpBg(pid)) and MP.GetPlayerVehicles(pid) or nil
    local moved = false
    if type(vs) == "table" then
      for vid, _ in pairs(vs) do
        local raw = not (esRpAI and esRpAI(pid, vid)) and MP.GetPositionRaw(pid, vid) or nil
        local px, py, pz = vec3(type(raw) == "table" and raw.pos)
        if px then
          local key = pid .. ":" .. vid
          local old = seen[key]
          local cur = { x = px, y = py, z = pz, still = now }
          if old then
            local d = math.sqrt((px - old.x) ^ 2 + (py - old.y) ^ 2 + (pz - old.z) ^ 2)
            if d < 0.5 then cur.still, cur.warned = old.still, old.warned else moved = true end
            if cfg.top and d >= 0.5 and d < 400 then        -- bigger jumps are resets / teleports
              local r = rec(pid)
              if r then r.dist = r.dist + d / 1000 statsDirty = true end
            end
          end
          local vx, vy, vz = vec3(raw.vel)
          if cfg.top and vx then
            local kmh = math.sqrt(vx ^ 2 + vy ^ 2 + vz ^ 2) * 3.6
            local r = rec(pid)
            if r and kmh < 1000 and kmh > r.speed + 0.5 then r.speed = kmh statsDirty = true end
          end
          if cfg.afk then
            local idle, limit = now - cur.still, cfg.afk_minutes * 60
            if idle >= limit then
              MP.RemoveVehicle(pid, vid)
              say(pid, "Your car was removed because it didn't move for " .. cfg.afk_minutes .. " minutes.")
              cur = nil
            elseif idle >= limit - 60 and not cur.warned then
              cur.warned = true
              say(pid, "One of your cars hasn't moved for a while - it will be removed in 1 minute unless you drive it.")
            end
          end
          still[key] = cur
        end
      end
    end
    if moved then driving[pid] = (driving[pid] or 0) + 2 end
  end
  seen = still
end

function esOnReset(pid, vid) endStreak(pid) end
function esOnDeleted(pid, vid) endStreak(pid) end

-- chat commands
local tags = {}               -- pid -> tag
local countdownLeft, countdownLast = nil, -1000

function esPlayerLeft(id)
  endStreak(id)
  driving[id], tags[id] = nil, nil
end

local function top3(field, fmt)
  local list = {}
  for name, r in pairs(stats) do if r[field] > 0 then list[#list + 1] = { name, r[field] } end end
  table.sort(list, function(a, b) return a[2] > b[2] end)
  local out = {}
  for i = 1, math.min(3, #list) do out[#out + 1] = i .. ") " .. list[i][1] .. " " .. string.format(fmt, list[i][2]) end
  return #out > 0 and table.concat(out, "   ") or "nobody yet"
end

function esExtraChat(id, name, message, cmd, arg)
  readExtras(os.time())
  if cmd then
    cmd = cmd:lower()
    if cmd == "countdown" or cmd == "race" then
      if not cfg.countdown then say(id, "Countdowns are turned off on this server.") return 1 end
      if countdownLeft then say(id, "A countdown is already running.") return 1 end
      if os.time() - countdownLast < 20 then say(id, "Wait a few seconds before starting another countdown.") return 1 end
      -- no number: 5. Anything but a whole number from 3 to 10 ("-5", "1e999", "abc"): said, and nothing starts
      local n = 5
      if trim(arg) ~= "" then n = U.num(trim(arg), 3, 10) end
      if not n then say(id, "Use /countdown and a number from 3 to 10.") return 1 end
      countdownLeft, countdownLast = n, os.time()
      say(-1, tostring(name) .. " started a countdown - get ready!")
      return 1
    elseif cmd == "tag" then
      if not cfg.tag then say(id, "Chat tags are turned off on this server.") return 1 end
      arg = trim(arg):upper()
      if arg == "" then say(id, "Pick a tag: /tag " .. table.concat(cfg.tags, ", /tag ") .. "  (/tag off removes it)") return 1 end
      if arg == "OFF" or arg == "NONE" then tags[id] = nil say(id, "Tag removed.") return 1 end
      for _, t in ipairs(cfg.tags) do
        if t == arg then tags[id] = t say(-1, tostring(name) .. " is now [" .. t .. "]") return 1 end
      end
      say(id, "Unknown tag. Pick one of: " .. table.concat(cfg.tags, ", "))
      return 1
    elseif cmd == "top" then
      if not cfg.top then say(id, "Server records are turned off on this server.") return 1 end
      if trim(arg):lower() == "me" then
        local r = stats[tostring(name)]
        if not r then say(id, "No records for you yet - go for a drive!") return 1 end
        say(id, string.format("Your records: top speed %d km/h, %.1f km driven, longest drive without a reset %d min",
          math.floor(r.speed), r.dist, math.floor(r.streak / 60)))
        return 1
      end
      say(id, "Top speed: " .. top3("speed", "%.0f km/h"))
      say(id, "Distance: " .. top3("dist", "%.1f km"))
      local list = {}
      for n2, r in pairs(stats) do if r.streak >= 60 then list[#list + 1] = { n2, r.streak / 60 } end end
      table.sort(list, function(a, b) return a[2] > b[2] end)
      local out = {}
      for i = 1, math.min(3, #list) do out[#out + 1] = i .. ") " .. list[i][1] .. " " .. math.floor(list[i][2]) .. " min" end
      say(id, "Longest drive without a reset: " .. (#out > 0 and table.concat(out, "   ") or "nobody yet"))
      say(id, "Type /top me for your own records.")
      return 1
    elseif cmd == "help" then
      local list = {}
      local on = readVote()
      if on then list[#list + 1] = "/vote" end
      if cfg.countdown then list[#list + 1] = "/countdown 5" end
      if cfg.tag then list[#list + 1] = "/tag" end
      if cfg.top then list[#list + 1] = "/top" end
      if #list == 0 then return end
      say(id, "Commands on this server: " .. table.concat(list, "   "))
      if cfg.clear then say(id, "All cars are removed " .. (cfg.every == 24 and ("every day at " .. cfg.at) or ("every " .. cfg.every .. " hour" .. (cfg.every == 1 and "" or "s"))) .. ".") end
      return 1
    end
    return
  end
  if cfg.tag and tags[id] then
    -- The player's own words never go through say(): its translation would rewrite a line that happens to
    -- match a game text. No control characters (a forged second line) and no ^ formatting codes.
    -- Return 2 = "the plugin showed this line itself": the Discord bridge and the chat history treat it as
    -- shown, and the guard (the outermost esOnChat) hands BeamMP a 1 so its own line is not shown as well.
    -- Repeat until nothing is left: one pass turns "^^44" into "^4", a code that would still be drawn.
    local nm = tostring(name):gsub("%c", " ")
    local msg = tostring(message):gsub("%c", " ")
    local a, b
    repeat nm, a = nm:gsub("%^%w", "") msg, b = msg:gsub("%^%w", "") until a + b == 0
    MP.SendChatMessage(-1, "[" .. tags[id] .. "] " .. nm .. ": " .. msg)
    return 2
  end
end

-- ---------------------------------------------------------------------------
-- Moderation + anti-bot (Config -> Moderation & anti-bot and Players in the dashboard).
-- Bans are stored by the dashboard (bans.txt). Bans made in game take effect
-- right away and are sent to the dashboard as events, which saves them.
local mod = { admins = {}, filter = false, words = {}, spam = false, spam_limit = 5,
              antibot = false, verify = true, per_ip = 3, join_flood = 8, guests = true,
              report = true, votekick = false, votekick_min = 4, chatlog = true,
              kickwords = {}, kickwords_action = "kick" }
local modRead = -1000

local function splitList(v, lower)
  local t = {}
  for w in tostring(v or ""):gmatch("[^,]+") do
    w = trim(w)
    if lower then w = w:lower() end
    if w ~= "" and #t < 500 then t[#t + 1] = w end
  end
  return t
end

local function readMod(now)
  if now >= modRead and now - modRead < 10 then return end   -- (a clock that stepped back reads again)
  modRead = now
  local f = U.open(MODFILE)
  if not f then return end
  local m = { admins = {}, filter = false, words = {}, spam = false, spam_limit = 5,
              antibot = false, verify = true, per_ip = 3, join_flood = 8, guests = true,
              report = true, votekick = false, votekick_min = 4, chatlog = true,
              kickwords = {}, kickwords_action = "kick" }
  for line in f:lines() do
    local k, v = trim(line):match("^([%w_]+)%s*=%s*(.-)$")
    if k == "admins" then
      for _, n in ipairs(splitList(v, true)) do m.admins[n] = true end
    elseif k == "words" then m.words = splitList(v, true)
    elseif k == "kickwords" then m.kickwords = splitList(v, true)
    elseif k == "kickwords_action" then
      local a = v:lower(); if a == "kick" or a == "ban60" or a == "ban1440" or a == "ban10080" or a == "banperm" then m.kickwords_action = a end
    elseif k == "filter" or k == "spam" or k == "antibot" or k == "verify" or k == "report" or k == "votekick"
        or k == "chatlog" then m[k] = v:lower() == "on"
    elseif k == "guests" then m.guests = v:lower() ~= "block"
    elseif k == "votekick_min" then
      local n = tonumber(v); if n and n >= 3 and n <= 20 then m.votekick_min = math.floor(n) end
    elseif k == "spam_limit" or k == "per_ip" or k == "join_flood" then
      local n = tonumber(v); if n and n >= 0 and n <= 100 then m[k] = math.floor(n) end
    end
  end
  f:close()
  mod = m
end

local gameBans, unbanned = {}, {}      -- in-game changes until the dashboard saves them
local muted = {}                        -- lower name -> until
local function now_() return os.time() end

local function banFor(lname)
  if unbanned[lname] then return nil end
  local gb = gameBans[lname]
  if gb and (gb.untilT == 0 or gb.untilT > now_()) then return gb end
  local f = U.open(BANS)
  if not f then return nil end
  local found = nil
  for line in f:lines() do
    -- only the third column is the reason: the dashboard adds who banned and when (players must not see those)
    local n, u, r = line:match("^([^\t]+)\t(%d+)\t?([^\t]*)")
    if n and trim(n):lower() == lname then
      u = tonumber(u)
      if u == 0 or u > now_() then found = { untilT = u, reason = r } end
    end
  end
  f:close()
  return found
end

local function fmtUntil(u)
  if u == 0 then return "forever" end
  local left = u - now_()
  local n = left >= 86400 and math.ceil(left / 86400) or left >= 3600 and math.ceil(left / 3600) or math.max(1, math.ceil(left / 60))
  local unit = left >= 86400 and "day" or left >= 3600 and "hour" or "minute"
  return "for " .. n .. " more " .. unit .. (n == 1 and "" or "s")
end

local verified = nil
local function isVerified(lname)
  if not verified then
    verified = {}
    local f = U.open(VERIFIED)
    if f then for line in f:lines() do verified[trim(line):lower()] = true end f:close() end
  end
  return verified[lname]
end
local function markVerified(lname)
  isVerified(lname)
  verified[lname] = true
  local f = io.open(VERIFIED, "a")
  if f then f:write(U.clean(lname, ""), "\n") f:close() end
end

local authIp, idIp = {}, {}            -- lower name -> ip at login; player id -> ip
local recentJoins, floodUntil = {}, 0

local function isPrivate(ip)
  ip = tostring(ip or "")
  return ip == "" or ip:match("^127%.") or ip:match("^10%.") or ip:match("^192%.168%.")
      or ip:match("^172%.1[6-9]%.") or ip:match("^172%.2%d%.") or ip:match("^172%.3[01]%.")
      or ip == "::1" or ip:lower():match("^f[cd]") or ip:lower():match("^fe80")
end

local function badName(lname)
  if lname:find("http", 1, true) or lname:find("www.", 1, true) or lname:find("discord.gg", 1, true)
      or lname:find("@everyone", 1, true) or lname:find("@here", 1, true) then return true end
  for _, w in ipairs(mod.words) do if lname:find(w, 1, true) then return true end end
  return false
end

local maint = { at = -1, on = false, msg = "", allow = {} }
local function readMaint(t)
  if t - maint.at < 5 then return end
  maint.at = t
  maint.on, maint.msg, maint.allow = false, "", {}
  local f = U.open(MAINTFILE)
  if not f then return end
  local first = true
  for line in f:lines() do
    line = trim(line)
    if first then maint.on = line:lower() == "on"; first = false
    elseif line:sub(1, 8) == "message=" then maint.msg = line:sub(9)
    elseif line ~= "" then maint.allow[line:lower()] = true end
  end
  f:close()
end

local guestName = {}                   -- lower-case name -> true while a guest uses it
local function isAdmin(lname) return mod.admins[lname] and not guestName[lname] end

function esModAuth(name, isGuest, identifiers)
  readMod(now_())
  local lname = name:lower()
  guestName[lname] = isGuest and true or nil
  readMaint(now_())
  if maint.on and (isGuest or (not mod.admins[lname] and not maint.allow[lname])) then
    event("refused", string.format(',"name":"%s","why":"maintenance"', jsonEscape(name)))
    return (maint.msg ~= "" and maint.msg or "The server is in maintenance - back soon!")
  end
  local b = banFor(lname)
  if b then
    event("refused", string.format(',"name":"%s","why":"banned"', jsonEscape(name)))
    -- 1.24.0 rules and ban appeals: the appeal code or the answer (U.banNote, the appeals section near the end).
    -- A guest may use any name, so a guest is never shown a code.
    local note = ""
    if U.banNote and not isGuest then
      local ok, s = pcall(U.banNote, lname)
      if ok and type(s) == "string" then note = s end
    end
    -- the reason ends with a full stop only when a note follows it (without one the text is as it always was)
    local stop = (note ~= "" and b.reason ~= "" and not b.reason:find("[%.!?]$")) and "." or ""
    return "You are banned from this server " .. fmtUntil(b.untilT) .. (b.reason ~= "" and (". Reason: " .. b.reason .. stop) or ".") .. note
  end
  if mod.filter and badName(lname) then
    event("refused", string.format(',"name":"%s","why":"name"', jsonEscape(name)))
    return "Your name isn't allowed on this server (links, @everyone or blocked words)."
  end
  if not mod.antibot then return end
  if isGuest and not mod.guests then
    event("refused", string.format(',"name":"%s","why":"guest"', jsonEscape(name)))
    return "Guests can't join this server - log in with your BeamMP account."
  end
  local ip = type(identifiers) == "table" and tostring(identifiers.ip or "") or ""
  authIp[lname] = ip
  if mod.per_ip > 0 and not isPrivate(ip) then
    local n = 0
    for _, other in pairs(idIp) do if other == ip then n = n + 1 end end
    if n >= mod.per_ip then
      event("refused", string.format(',"name":"%s","why":"per_ip"', jsonEscape(name)))
      return "Too many players are already connected from your internet connection."
    end
  end
  if mod.join_flood > 0 and not isVerified(lname) then
    local t, keep = now_(), {}
    for _, x in ipairs(recentJoins) do if x > t - 60 then keep[#keep + 1] = x end end
    recentJoins = keep
    if t < floodUntil or #recentJoins >= mod.join_flood then
      if t >= floodUntil then
        floodUntil = t + 120
        event("joinflood", string.format(',"count":%d', #recentJoins))
      end
      return "Lots of new players are joining right now - please try again in a few minutes."
    end
    recentJoins[#recentJoins + 1] = t
  end
end

local pendingV = {}                    -- player id -> { code, deadline, nextMsg }

function esModJoin(id)
  local name = tostring(MP.GetPlayerName(id) or "")
  local lname = name:lower()
  idIp[id] = authIp[lname]
  readMod(now_())
  if mod.antibot and mod.verify and not isVerified(lname) and not isAdmin(lname) and not (esRpBg and esRpBg(id)) then
    pendingV[id] = { code = tostring(math.random(1000, 9999)), deadline = now_() + 120, nextMsg = now_() }
  end
end

function esModLeft(id)
  pendingV[id], idIp[id] = nil, nil
end

local function findPlayer(q)
  q = trim(q):lower()
  if q == "" then return nil end
  local exact, hits = nil, {}
  for pid, n in pairs(MP.GetPlayers() or {}) do
    local ln = tostring(n):lower()
    if ln == q then exact = pid end
    if ln:sub(1, #q) == q then hits[#hits + 1] = pid end
  end
  if exact then return exact end
  if #hits == 1 then return hits[1] end
  return nil, #hits > 1
end

-- /ban's time in seconds (0 = for good); nil when the word isn't a time (it is the start of the reason then);
-- false when it is meant as a time but can't be one: negative, a decimal, "1e9", "0x10", "nan", or more than ten
-- years. Whole numbers only: a number too big for one would be a float that string.format("%d") refuses, and a
-- big one times 86400 wraps around to a ban that is already over.
local function parseDuration(s)
  s = tostring(s or ""):lower()
  if s == "perm" or s == "forever" then return 0 end
  local n, u = s:match("^(%d+)([mhd]?)$")
  local unit = u == "d" and 86400 or u == "h" and 3600 or 60
  n = n and U.num(n, 0, 3650 * 86400 // unit)
  if n then return n * unit end
  if tonumber(s) or s:match("^[%+%-]?[%d%.]+%a?$") or s:match("^[%+%-]?nan$") or s:match("^[%+%-]?inf$")
     or s:match("^[%+%-]?infinity$") then return false end
  return nil
end

local spamTimes, strikes = {}, {}

local function adminCommand(id, name, cmd, arg)
  local who, rest = arg:match("^(%S+)%s*(.-)$")
  if cmd == "unban" then
    if not who then say(id, "Use: /unban <name>") return end
    local l = who:lower()
    unbanned[l], gameBans[l] = true, nil
    event("unban", string.format(',"name":"%s","by":"%s"', jsonEscape(who), jsonEscape(name)))
    say(id, who .. " is unbanned.")
    return
  end
  if not who then say(id, "Use: /" .. cmd .. " <player> ...") return end
  local pid, many = findPlayer(who)
  local target = pid and tostring(MP.GetPlayerName(pid)) or who
  -- the reason goes to the player's screen and to the dashboard: no control characters, line separators or ^ codes
  rest = trim(U.plain(rest))
  if cmd == "kick" then
    if not pid then say(id, many and "More than one player matches - type more of the name." or "No player called " .. who .. " is online.") return end
    MP.DropPlayer(pid, rest ~= "" and ("Kicked: " .. rest) or "Kicked by an admin")
    event("kick", string.format(',"name":"%s","by":"%s","reason":"%s"', jsonEscape(target), jsonEscape(name), jsonEscape(rest)))
    say(-1, target .. " was kicked.")
  elseif cmd == "ban" then
    if many then say(id, "More than one player matches - type more of the name.") return end
    local dur, reason = rest:match("^(%S+)%s*(.-)$")
    local secs = parseDuration(dur)
    -- a time that can't be one: said, and nobody is banned (not a ban for good with the number as its reason)
    if secs == false then say(id, "That isn't a time a ban can have. Use 30m, 12h or 7d (3650d at most), or perm.") return end
    if secs == nil then secs, reason = 0, rest end
    local l = target:lower()
    gameBans[l] = { untilT = secs == 0 and 0 or now_() + secs, reason = reason or "" }
    unbanned[l] = nil
    event("ban", string.format(',"name":"%s","by":"%s","until":%d,"reason":"%s"', jsonEscape(target), jsonEscape(name),
      gameBans[l].untilT, jsonEscape(reason or "")))
    if pid then MP.DropPlayer(pid, "Banned " .. fmtUntil(gameBans[l].untilT) .. ((reason or "") ~= "" and (": " .. reason) or "")) end
    say(-1, target .. " was banned " .. fmtUntil(gameBans[l].untilT) .. ".")
  elseif cmd == "mute" then
    if not pid then say(id, "No player called " .. who .. " is online.") return end
    -- no number: 10 minutes. Anything but a whole number from 1 to 1440 (like the dashboard): said, nobody is muted
    local mins = 10
    if rest ~= "" then mins = U.num(rest:match("^%S+"), 1, 1440) end
    if not mins then say(id, "Use: /mute <player> <minutes>, from 1 to 1440.") return end
    muted[target:lower()] = now_() + mins * 60
    event("mute", string.format(',"name":"%s","by":"%s","minutes":%d', jsonEscape(target), jsonEscape(name), mins))
    say(-1, target .. " is muted for " .. mins .. " minutes.")
  elseif cmd == "unmute" then
    muted[target:lower()] = nil
    say(id, target .. " can chat again.")
  end
end

-- kick words: whole words only ("ass" doesn't match "class"), not case-sensitive
local function kickWordIn(low)
  for _, w in ipairs(mod.kickwords) do
    local pat = w:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
    if w:match("^%w") then pat = "%f[%w]" .. pat end
    if w:match("%w$") then pat = pat .. "%f[%W]" end
    if low:find(pat) then return w end
  end
end

-- The checks every chat line and every command passes before anything else looks at it: the guard (the outermost
-- esOnChat, at the end of this file) calls this first, so no command of any section - games, laps, reports, the
-- shop - is reached by a player who is muted, over the anti-spam limit or still has to pass the "are you a bot"
-- check. Then the kick words, on the whole line. Returns true when the line stops here.
function esModGate(id, name, message)
  local t = now_()
  readMod(t)
  local lname = name:lower()
  local p = pendingV[id]
  if p then
    local code = message:match("^%s*/verify%s+(%d+)%s*$") or message:match("^%s*(%d%d%d%d)%s*$")
    if code == p.code then
      pendingV[id] = nil
      markVerified(lname)
      say(id, "Thanks, you're verified - have fun!")
    else
      say(id, "First type /verify " .. p.code .. " to show you're not a bot.")
    end
    return true
  end
  local m = muted[lname]
  if m and m > t then
    local n = math.ceil((m - t) / 60)
    say(id, n == 1 and "You are muted for 1 more minute." or "You are muted for " .. n .. " more minutes.")
    return true
  end
  -- every line counts, commands too: a command that tells everyone something ("/cnr start") is chat like any other
  if mod.spam and mod.spam_limit > 0 and not isAdmin(lname) then
    local keep = {}
    for _, x in ipairs(spamTimes[id] or {}) do if x > t - 10 then keep[#keep + 1] = x end end
    keep[#keep + 1] = t
    spamTimes[id] = keep
    if #keep > mod.spam_limit then
      muted[lname] = t + 120
      spamTimes[id] = {}
      event("mute", string.format(',"name":"%s","by":"anti-spam","minutes":2', jsonEscape(name)))
      say(id, "Slow down - you're muted for 2 minutes for spamming.")
      return true
    end
  end
  -- the text as players see it: "ba^1dword" is drawn (and re-sent behind a title) as "badword", so the kick
  -- words and the filter look at the line without its ^ codes too (taken out like G.looks.line does)
  if #mod.kickwords > 0 and not isAdmin(lname) then
    local w = kickWordIn(message:lower()) or kickWordIn(U.plain(message):lower())
    if w then
      local act = mod.kickwords_action
      local mins = ({ ban60 = 60, ban1440 = 1440, ban10080 = 10080, banperm = 0 })[act]
      if mins then
        local untilT = mins == 0 and 0 or t + mins * 60
        local howLong = ({ [60] = "for 1 hour", [1440] = "for 1 day", [10080] = "for 7 days", [0] = "for good" })[mins]
        gameBans[lname] = { untilT = untilT, reason = "Banned word" }
        unbanned[lname] = nil
        event("ban", string.format(',"name":"%s","by":"kick words","until":%d,"reason":"%s"', jsonEscape(name), untilT,
          jsonEscape("said a banned word: " .. w)))
        MP.DropPlayer(id, "Banned " .. howLong .. " for using a banned word.")
        say(-1, name .. " was banned " .. howLong .. " for using a banned word.")
      else
        event("kick", string.format(',"name":"%s","by":"kick words","reason":"%s"', jsonEscape(name), jsonEscape("said a banned word: " .. w)))
        MP.DropPlayer(id, "Kicked for using a banned word.")
        say(-1, name .. " was kicked for using a banned word.")
      end
      return true
    end
  end
  return false
end

-- The chat filter on a text a player wrote: a chat line, or the words of a command that other players or the
-- admins get to read (the reason of a /report or a /votekick, the name of a new track). Returns true when it is
-- blocked: the player is told, and three in ten minutes is a 5-minute mute - the same as for a chat line.
function esModText(id, name, text)
  if not mod.filter then return false end
  local bad = false
  for _, low in ipairs({ text:lower(), U.plain(text):lower() }) do
    bad = bad or low:find("@everyone", 1, true) or low:find("@here", 1, true) or low:find("discord.gg/", 1, true)
    if not bad then for _, w in ipairs(mod.words) do if low:find(w, 1, true) then bad = true break end end end
  end
  if not bad then return false end
  local t, lname, keep = now_(), name:lower(), {}
  for _, x in ipairs(strikes[id] or {}) do if x > t - 600 then keep[#keep + 1] = x end end
  keep[#keep + 1] = t
  strikes[id] = keep
  if #keep >= 3 then
    muted[lname] = t + 300
    strikes[id] = {}
    event("mute", string.format(',"name":"%s","by":"chat filter","minutes":5', jsonEscape(name)))
    say(id, "Your message was blocked. You're muted for 5 minutes.")
  else
    say(id, "Your message was blocked by the chat filter.")
  end
  return true
end

-- returns true when the message must not be shown. esModGate has let the line through before this is reached.
function esModChat(id, name, message)
  readMod(now_())
  local lname = name:lower()
  local cmd, arg = message:match("^%s*/(%a+)%s*(.-)%s*$")
  cmd = cmd and cmd:lower()
  if cmd == "kick" or cmd == "ban" or cmd == "unban" or cmd == "mute" or cmd == "unmute" then
    if not isAdmin(lname) then say(id, "Only admins can use /" .. cmd .. ".") return true end
    adminCommand(id, name, cmd, arg)
    return true
  end
  return not cmd and esModText(id, name, message)
end

-- dashboard -> plugin: kick / mute / unmute / say, one per line
-- seq<TAB>time<TAB>action<TAB>name<TAB>number<TAB>text
local actionSeq = nil
local function runActions(t)
  local f = U.open(ACTIONS)
  if not f then actionSeq = actionSeq or 0 return end
  local lines = {}
  for line in f:lines() do lines[#lines + 1] = line end
  f:close()
  local first = actionSeq == nil
  actionSeq = actionSeq or 0
  for _, line in ipairs(lines) do
    local seq, ts, act, who, num, text = line:match("^(%d+)\t(%d+)\t(%a+)\t([^\t]*)\t(%d*)\t?(.*)$")
    seq, ts = tonumber(seq), tonumber(ts)
    if seq and seq > actionSeq then
      actionSeq = seq
      if not first and ts > t - 120 then
        if act == "say" then
          MP.SendChatMessage(-1, text)          -- the owner's own words: never translated
        elseif act == "kick" or act == "ban" then
          local pid = findPlayer(who)
          if pid and tostring(MP.GetPlayerName(pid)):lower() == who:lower() then
            MP.DropPlayer(pid, text ~= "" and text or (act == "ban" and "Banned" or "Kicked by an admin"))
          end
          if act == "ban" then unbanned[who:lower()] = nil end
        elseif act == "unban" then
          gameBans[who:lower()] = nil
        elseif act == "mute" then
          local mins = U.num(num, 1, 1440) or 10         -- the dashboard's own range; a damaged line mutes for 10
          muted[who:lower()] = t + mins * 60
          local pid = findPlayer(who)
          if pid then say(pid, "You were muted for " .. mins .. " minutes by an admin.") end
        elseif act == "unmute" then
          muted[who:lower()] = nil
        elseif act == "game" then
          -- a step of a planned event (Config -> Events): G.ev further down. G is a local declared after this
          -- function, so it isn't visible here; esEventGame is the global G.ev hands it over with (like esExtraChat,
          -- it is not registered for any BeamMP event, so a player's game can't call it)
          if esEventGame then esEventGame(who, tonumber(num), text) end
        end
      end
    end
  end
end

function esModTick()
  local t = now_()
  runActions(t)
  for id, p in pairs(pendingV) do
    if t >= p.deadline then
      pendingV[id] = nil
      local n = tostring(MP.GetPlayerName(id) or "")
      event("botkick", string.format(',"name":"%s"', jsonEscape(n)))
      MP.DropPlayer(id, "You didn't type the verification code in time. Rejoin and type /verify CODE in chat.")
    elseif t >= p.nextMsg then
      p.nextMsg = t + 20
      say(id, "Welcome! Type /verify " .. p.code .. " in chat within " .. (p.deadline - t) .. " seconds to keep playing.")
    end
  end
end

math.randomseed(os.time())

local ticks = 0
function esTick(fromPlayer)
  if fromPlayer ~= nil then return end   -- sent by a player, not by the server's timer
  local now = os.time()
  ticks = ticks + 1
  readExtras(now)
  esModTick()
  cleanupTick(now)
  if countdownLeft then
    if countdownLeft > 0 then say(-1, countdownLeft .. "...") countdownLeft = countdownLeft - 1
    else say(-1, "GO!") countdownLeft = nil end
  end
  if ticks % 2 == 0 then sampleTick(now) end
  if esMsgTick then esMsgTick(now) end
  if ticks % 60 == 0 then saveRecords() end
end

loadRecords()

-- Welcome message (sent to a player a few seconds after they've loaded in) and
-- announcements (one message to everyone every few minutes, in turn).
-- {name} = the player's name, {players} = how many are online.
local msgs = { welcome = false, welcome_text = {}, announce = false, every = 15, list = {} }
local msgRead, welcomeQ, annNext, annIdx = -1000, {}, nil, 0
local VALID_MSG_EVERY = { [5] = true, [10] = true, [15] = true, [20] = true, [30] = true, [45] = true, [60] = true, [90] = true, [120] = true }

local function readMsgs(now)
  if now - msgRead < 10 then return end
  msgRead = now
  local c = { welcome = false, welcome_text = {}, announce = false, every = 15, list = {}, bridge = false }
  local f = U.open(MSGFILE)
  if f then
    for line in f:lines() do
      local k, v = trim(line):match("^([%w_]+)%s*=%s*(.-)$")
      if k == "welcome" or k == "announce" then c[k] = v:lower() == "on"
      elseif k == "every" then local n = tonumber(v); if n and VALID_MSG_EVERY[n] then c.every = n end
      elseif k == "welcome_text" and v ~= "" and #c.welcome_text < 5 then c.welcome_text[#c.welcome_text + 1] = v:sub(1, 200)
      elseif k == "msg" and v ~= "" and #c.list < 30 then c.list[#c.list + 1] = v:sub(1, 200) end
    end
    f:close()
  end
  local b = U.open(BRIDGEFILE)
  if b then
    for line in b:lines() do
      local k, v = trim(line):match("^([%w_]+)%s*=%s*(.-)$")
      if k == "bridge" then c.bridge = v:lower() == "on" end
    end
    b:close()
  end
  if c.every ~= msgs.every or c.announce ~= msgs.announce then annNext = nil end
  msgs = c
end

local function fill(text, pid)
  local count = 0
  for p in pairs(players()) do
    if not (esRpBg and esRpBg(p)) then count = count + 1 end   -- (never the roleplay background traffic game)
  end
  local name = pid and tostring(MP.GetPlayerName(pid) or "") or ""
  return (text:gsub("{name}", function() return name end):gsub("{players}", tostring(count)))
end

function esMsgLeft(id) welcomeQ[id] = nil end

-- Chat bridge: normal chat messages (not commands, not hidden by the filter or
-- a mute) are logged for the dashboard, which posts them in Discord. Only while
-- the bridge is switched on in the dashboard.
local chatOrig = esOnChat
function esOnChat(id, name, message)
  local r = chatOrig(id, name, message)
  -- r == 2: a layer re-sent the line itself (titles, /tag). Players saw it, so it is relayed like a normal line.
  -- Never test r == nil here: 2 must count as shown.
  if r ~= 1 then
    readMsgs(os.time())
    local m = tostring(message or "")
    if msgs.bridge and m ~= "" and not m:match("^%s*/") then
      event("chat", string.format(',"name":"%s","msg":"%s"', jsonEscape(name), jsonEscape(U.clean(m):sub(1, 300))))
    end
  end
  return r
end

function esOnJoined(id)
  readMsgs(os.time())
  if msgs.welcome and #msgs.welcome_text > 0 then welcomeQ[id] = os.time() + 3 end
end

function esMsgTick(now)
  readMsgs(now)
  for pid, at in pairs(welcomeQ) do
    if now >= at then
      welcomeQ[pid] = nil
      if MP.GetPlayerName(pid) and MP.GetPlayerName(pid) ~= "" then
        for _, line in ipairs(msgs.welcome_text) do MP.SendChatMessage(pid, fill(line, pid)) end
      end
    end
  end
  if msgs.announce and #msgs.list > 0 then
    if not annNext then annNext = now + msgs.every * 60 end
    if now >= annNext then
      annNext = now + msgs.every * 60
      if anyoneOnline() then
        annIdx = annIdx % #msgs.list + 1
        MP.SendChatMessage(-1, fill(msgs.list[annIdx]))
      end
    end
  else
    annNext = nil
  end
end

function esMinute(fromPlayer)
  if fromPlayer ~= nil then return end
  event("count", string.format(',"n":%d', math.max(0, (MP.GetPlayerCount() or 0) - (esRpBgN and esRpBgN() or 0))))
end

function esHalfMinute(fromPlayer)
  if fromPlayer ~= nil then return end
  writeOnline()
end

-- ---------------------------------------------------------------------------
-- Teleport and repair (Config -> Cars & chat -> In-game tools). The server
-- decides (who may teleport where, cooldowns), the small client mod
-- easyserver_tools.zip moves or repairs the player's own car.
local tools = { at = -100, tp = false, tp_cd = 60, repair = "free", repair_cd = 5, suggest = true }
local tpReq = {}         -- target id -> { from = id, t = time }
local tpLast, repLast, tpAsked, helloAt = {}, {}, {}, {}

local function readTools(t)
  if t - tools.at < 10 then return end
  local c = { at = t, tp = false, tp_cd = 60, repair = "free", repair_cd = 5, suggest = true }
  local f = U.open(TOOLSFILE)
  if f then
    for line in f:lines() do
      local k, v = trim(line):match("^([%w_]+)%s*=%s*(.-)$")
      if k == "tp" then c.tp = v:lower() == "on"
      elseif k == "repair" and (v == "free" or v == "cooldown" or v == "off") then c.repair = v
      elseif k == "suggest" then c.suggest = v:lower() ~= "off"
      elseif k == "tp_cd" then local n = tonumber(v); if n and n >= 0 and n <= 3600 then c.tp_cd = math.floor(n) end
      elseif k == "repair_cd" then local n = tonumber(v); if n and n >= 1 and n <= 120 then c.repair_cd = math.floor(n) end end
    end
    f:close()
  end
  tools = c
end

local function toolsCfgFor(pid)
  return string.format('{"tp":%s,"repair":"%s","repair_cd":%d}', tools.tp and "true" or "false", tools.repair, tools.repair_cd)
end

local function sendToolsCfg(pid)
  if MP.TriggerClientEvent then MP.TriggerClientEvent(pid, "esToolsCfg", toolsCfgFor(pid)) end
end

local function findPlayer(arg)
  arg = trim(arg or ""):lower()
  if arg == "" then return nil end
  local exact, part, many = nil, nil, false
  for pid, n in pairs(players()) do
    local ln = tostring(n):lower()
    if ln == arg then exact = pid
    elseif ln:find(arg, 1, true) then if part then many = true end part = pid end
  end
  if exact then return exact end
  if many then return nil, "more than one player matches \"" .. arg .. "\" - type more of the name" end
  return part
end

local function firstVehicle(pid)
  local vs = MP.GetPlayerVehicles(pid)
  if type(vs) ~= "table" then return nil end
  local best
  for vid, _ in pairs(vs) do
    if (not best or vid < best) and not (esRpAI and esRpAI(pid, vid)) then best = vid end   -- never a roleplay AI car
  end
  return best
end

local function toolsCmd(id, name, cmd, arg)
  readTools(os.time())
  local t = os.time()
  if cmd == "tp" then
    if not tools.tp then say(id, "Teleporting is turned off on this server.") return 1 end
    local target, err = findPlayer(arg)
    if err then say(id, "Can't teleport: " .. err .. ".") return 1 end
    if not target then say(id, "Type /tp and a player's name, e.g. /tp " .. tostring(name)) return 1 end
    if target == id then say(id, "You're already here!") return 1 end
    if not firstVehicle(id) then say(id, "Spawn a car first.") return 1 end
    local wait = tools.tp_cd - (t - (tpLast[id] or 0))
    if wait > 0 then say(id, "You can teleport again in " .. wait .. " seconds.") return 1 end
    if t - (tpAsked[id] or 0) < 15 then say(id, "Wait a few seconds before asking again.") return 1 end
    local cur = tpReq[target]
    if cur and cur.from ~= id and t - cur.t <= 60 then say(id, tostring(MP.GetPlayerName(target)) .. " already has a teleport request - try again in a minute.") return 1 end
    tpAsked[id] = t
    tpReq[target] = { from = id, t = t }
    say(target, tostring(name) .. " wants to teleport to you. Type /tpaccept to allow or /tpdeny to refuse (60 s).")
    say(id, "Asked " .. tostring(MP.GetPlayerName(target)) .. " - waiting for them to accept.")
    return 1
  elseif cmd == "tpaccept" or cmd == "tpdeny" then
    local r = tpReq[id]
    tpReq[id] = nil
    if not r or t - r.t > 60 or not MP.GetPlayerName(r.from) or MP.GetPlayerName(r.from) == "" then
      say(id, "Nobody is waiting to teleport to you.") return 1
    end
    if cmd == "tpdeny" then
      say(r.from, tostring(name) .. " said no to your teleport.") say(id, "Refused.") return 1
    end
    local vid = firstVehicle(id)
    if not vid then say(id, "Spawn a car first, then type /tp... again.") say(r.from, tostring(name) .. " has no car right now.") return 1 end
    tpLast[r.from] = t
    MP.TriggerClientEvent(r.from, "esTpTo", tostring(id) .. "-" .. tostring(vid))
    say(r.from, "Teleporting to " .. tostring(name) .. "...")
    say(id, tostring(MP.GetPlayerName(r.from)) .. " is on the way.")
    event("tp", string.format(',"name":"%s","to":"%s"', jsonEscape(MP.GetPlayerName(r.from)), jsonEscape(name)))
    return 1
  elseif cmd == "repair" or cmd == "fix" then
    if tools.repair == "off" then say(id, "Repairing is turned off on this server - drive carefully!") return 1 end
    if not firstVehicle(id) then say(id, "Spawn a car first.") return 1 end
    if tools.repair == "cooldown" then
      local wait = tools.repair_cd * 60 - (t - (repLast[id] or 0))
      if wait > 0 then say(id, string.format("Next repair in %d:%02d.", math.floor(wait / 60), wait % 60)) return 1 end
    end
    repLast[id] = t
    MP.TriggerClientEvent(id, "esRepair", "1")
    say(id, "Repaired." .. (tools.repair == "cooldown" and (" Next repair in " .. tools.repair_cd .. " min.") or ""))
    return 1
  end
end

local extraOrig = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local c = cmd:lower()
    if c == "tp" or c == "tpaccept" or c == "tpdeny" or c == "repair" or c == "fix" then
      return toolsCmd(id, name, c, arg)
    end
  end
  local r = extraOrig(id, name, message, cmd, arg)
  if cmd and cmd:lower() == "help" then
    readTools(os.time())
    local list = {}
    if tools.tp then list[#list + 1] = "/tp name (then they type /tpaccept)" end
    if tools.repair == "cooldown" then list[#list + 1] = "/repair (every " .. tools.repair_cd .. " min - resetting is off)"
    elseif tools.repair == "free" and tools.tp then list[#list + 1] = "/repair" end
    if #list > 0 then say(id, "Car tools: " .. table.concat(list, "   ")) return 1 end
  end
  return r
end

local joinedOrig = esOnJoined
function esOnJoined(id)
  joinedOrig(id)
  readTools(os.time())
  sendToolsCfg(id)
end

local leftOrig = esMsgLeft
function esMsgLeft(id)
  leftOrig(id)
  tpReq[id], tpLast[id], repLast[id], tpAsked[id], helloAt[id] = nil, nil, nil, nil, nil
  for k, r in pairs(tpReq) do if r.from == id then tpReq[k] = nil end end
end

-- a player's client mod asks for the settings when it loads (covers dashboard changes too)
function esToolsHello(id)
  if type(id) ~= "number" or not MP.GetPlayerName(id) then return end
  local t = os.time()
  if t - (helloAt[id] or 0) < 5 then return end   -- at most every 5 s per player
  helloAt[id] = t
  readTools(t)
  sendToolsCfg(id)
end
local toolsSent = ""
function esToolsTick(fromPlayer)
  if fromPlayer ~= nil then return end
  readTools(os.time())
  local now = toolsCfgFor(-1)
  if now ~= toolsSent then
    toolsSent = now
    for pid, _ in pairs(players()) do sendToolsCfg(pid) end
  end
end

-- ---------------------------------------------------------------------------
-- Command suggestions. The commands a player can use right now (depends on
-- what's switched on in the dashboard, and admins get the admin commands):
-- /help lists them, a mistyped command gets "did you mean /...?", and the
-- client mod shows them as you type "/" in the chat (event esCmds).
local sug = { sent = {} }      -- sent[player id] = last list sent to that player

function sug.modOn()           -- is the client mod (easyserver_tools.zip) in place?
  return tools.tp or tools.repair ~= "free" or tools.suggest
end

function sug.list(id)
  local t = os.time()
  readExtras(t) readTools(t) readMod(t)
  local out = {}
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  add("help", "", "List the commands on this server")
  if readVote() then add("vote", "number or map", "Vote for the next map") end
  if cfg.countdown then add("countdown", "3-10", "Start a race countdown for everyone") end
  if cfg.tag then add("tag", "name or off", "Show a tag before your name") end
  if cfg.top then add("top", "me", "Server records - add \"me\" for your own") end
  if tools.tp then
    add("tp", "player", "Ask to teleport to a player")
    add("tpaccept", "", "Let a player teleport to you")
    add("tpdeny", "", "Refuse a teleport request")
  end
  if tools.repair ~= "off" and sug.modOn() then
    add("repair", "", tools.repair == "cooldown" and ("Repair your car (every " .. tools.repair_cd .. " min)") or "Repair your car")
  end
  if mod.report then add("report", "player what happened", "Tell the admins about a player") end
  if mod.votekick then add("votekick", "player reason", "Start a vote to kick a player (when no admin is on)") end
  local name = MP.GetPlayerName(id)
  if name and isAdmin(tostring(name):lower()) then
    add("kick", "player reason", "Admin: kick a player")
    add("ban", "player 1d reason", "Admin: ban (1h, 1d, 7d... or leave out for forever)")
    add("unban", "player", "Admin: lift a ban")
    add("mute", "player minutes", "Admin: mute a player")
    add("unmute", "player", "Admin: unmute a player")
  end
  return out
end

function sug.json(list)
  local parts = {}
  i18n.read(os.time())
  for _, x in ipairs(list) do
    parts[#parts + 1] = string.format('{"c":"%s","a":"%s","d":"%s"}', jsonEscape(x.c), jsonEscape(i18n.tr(x.a, 1)),
      jsonEscape(i18n.tr(x.d, 1)))
  end
  return "[" .. table.concat(parts, ",") .. "]"
end

-- send the list when it changed (or always with force); "[]" when suggestions are off
function sug.send(pid, force)
  if not MP.TriggerClientEvent or not sug.modOn() then return end
  local data = tools.suggest and sug.json(sug.list(pid)) or "[]"
  if force or sug.sent[pid] ~= data then
    sug.sent[pid] = data
    MP.TriggerClientEvent(pid, "esCmds", data)
  end
end

-- typo distance; a swapped pair of letters counts as one typo
function sug.dist(a, b)
  if math.abs(#a - #b) > 2 then return 9 end
  local d = {}
  for i = 0, #a do d[i] = { [0] = i } end
  for j = 0, #b do d[0][j] = j end
  for i = 1, #a do
    for j = 1, #b do
      local c = a:sub(i, i) == b:sub(j, j) and 0 or 1
      d[i][j] = math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + c)
      if i > 1 and j > 1 and a:sub(i, i) == b:sub(j - 1, j - 1) and a:sub(i - 1, i - 1) == b:sub(j, j) then
        d[i][j] = math.min(d[i][j], d[i - 2][j - 2] + 1)
      end
    end
  end
  return d[#a][#b]
end

-- the closest command this player can use, or nil if nothing is close enough
function sug.guess(id, cmd)
  local best, bestD
  for _, x in ipairs(sug.list(id)) do
    local d
    if #cmd >= 2 and x.c:sub(1, #cmd) == cmd then d = 0.5
    else d = sug.dist(cmd, x.c) end
    if d <= (#cmd <= 4 and 1 or 2) and (not bestD or d < bestD) then best, bestD = x.c, d end
  end
  return best
end

function sug.help(id)
  local list = sug.list(id)
  if #list <= 1 then
    say(id, "There are no chat commands on this server.")
  else
    say(id, "Commands on this server:")
    for _, x in ipairs(list) do
      if x.c ~= "help" then
        say(id, "/" .. x.c .. (x.a ~= "" and (" " .. i18n.tr(x.a, 1)) or "") .. "  -  " .. i18n.tr(x.d, 1))
      end
    end
  end
  if cfg.clear then say(id, "All cars are removed " .. (cfg.every == 24 and ("every day at " .. cfg.at) or ("every " .. cfg.every .. " hour" .. (cfg.every == 1 and "" or "s"))) .. ".") end
  return 1
end

local extraSug = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if not cmd then return extraSug(id, name, message, cmd, arg) end
  local c = cmd:lower()
  if c == "help" or c == "commands" then return sug.help(id) end
  local r = extraSug(id, name, message, cmd, arg)
  if r == 1 then return 1 end
  local g = sug.guess(id, c)
  if g and g ~= c then
    say(id, "Unknown command /" .. c .. " - did you mean /" .. g .. "? Type /help to see all commands.")
    return 1
  end
  return r
end

local joinedSug = esOnJoined
function esOnJoined(id)
  joinedSug(id)
  sug.send(id, true)
end

local helloSug = esToolsHello
sug.hello = {}
function esToolsHello(id)
  helloSug(id)
  if type(id) ~= "number" or not MP.GetPlayerName(id) then return end
  local t = os.time()
  if t - (sug.hello[id] or 0) < 5 then return end     -- at most every 5 s per player
  sug.hello[id] = t
  sug.send(id, true)
end

local tickSug = esToolsTick
function esToolsTick(fromPlayer)
  tickSug(fromPlayer)
  if fromPlayer ~= nil then return end
  for pid, _ in pairs(players()) do sug.send(pid) end
end

local leftSug = esMsgLeft
function esMsgLeft(id)
  leftSug(id)
  sug.sent[id], sug.hello[id] = nil, nil
end

-- ---------------------------------------------------------------- vehicle rules (Config -> Vehicle rules)
-- The dashboard writes vehicles.txt:
--   on=on|off  cooldown=<seconds between spawns>  spam=<max spawns a minute, 0 = no limit>
--   exempt=on|off (admins may spawn anything)  only=on|off (only the "allow=" cars)
--   block=<model><TAB><reason>   allow=<model>
--   maxprops=<0-20>  maxtrailers=<0-10> (props and trailers per player, 0 = no limit)
--   kind=<model><TAB>prop|trailer (what counts against those limits; written only while a limit is set)
-- A spawn or a swap to a blocked model is cancelled before anyone sees the car.
-- Every spawn is logged (player + model) so the dashboard can list what is used here.
local veh = { at = -100, on = false, cooldown = 0, spam = 0, exempt = true, only = false, block = {}, allow = {},
              maxprops = 0, maxtrail = 0, kind = {} }
local vehLast, vehTimes, vehSpamSaid = {}, {}, {}

local function readVeh(t)
  if t >= veh.at and t - veh.at < 10 then return end   -- (a clock that stepped back reads again)
  local c = { at = t, on = false, cooldown = 0, spam = 0, exempt = true, only = false, block = {}, allow = {},
              maxprops = 0, maxtrail = 0, kind = {} }
  local kinds = 0
  local f = U.open(VEHFILE)
  if f then
    for line in f:lines() do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif k == "exempt" then c.exempt = v:lower() ~= "off"
      elseif k == "only" then c.only = v:lower() == "on"
      elseif k == "cooldown" then local n = tonumber(v); if n and n >= 0 and n <= 3600 then c.cooldown = math.floor(n) end
      elseif k == "spam" then local n = tonumber(v); if n and n >= 0 and n <= 120 then c.spam = math.floor(n) end
      elseif k == "block" then
        local m, why = v:match("^([^\t]+)\t?(.*)$")
        if m and m ~= "" then c.block[m:lower()] = (why ~= "" and why) or "it's blocked here" end
      elseif k == "allow" and v ~= "" then c.allow[v:lower()] = true
      -- props and trailers per player (1.24.0): a whole number in range, else no limit
      elseif k == "maxprops" then local n = tonumber(v); if n and n == math.floor(n) and n >= 0 and n <= 20 then c.maxprops = math.floor(n) end
      elseif k == "maxtrailers" then local n = tonumber(v); if n and n == math.floor(n) and n >= 0 and n <= 10 then c.maxtrail = math.floor(n) end
      elseif k == "kind" then
        local m, what = v:match("^([^\t]+)\t(%a+)$")
        if m and (what == "prop" or what == "trailer") and kinds < 3000 then
          if not c.kind[m:lower()] then kinds = kinds + 1 end
          c.kind[m:lower()] = what
        end
      end
    end
    f:close()
  end
  veh = c
end

local function jbmOf(data)
  local m = tostring(data or ""):match('"jbm"%s*:%s*"([^"]+)"')
  return m and m:sub(1, 80) or nil
end

local function vehCheck(pid, data, spawning)
  local t = os.time()
  readVeh(t)
  -- The car the game will use: the "jbm" at the top of the packet's JSON (U.car), every one if it is there more
  -- than once. Not the first "jbm" in the text: the sender picks where that is, so a free car's name inside "vcf"
  -- or in front of the real one would hide a blocked car.
  local models, sure = U.car(data)
  local name = MP.GetPlayerName(pid)
  local jbm = models[#models]
  if not sure then jbm = jbmOf(data) end       -- only for the dashboard's list of the cars used here
  if spawning and jbm then
    event("spawn", string.format(',"name":"%s","jbm":"%s"', jsonEscape(name), jsonEscape(jbm)))
  end
  if not veh.on then return 0 end
  if veh.exempt and name and isAdmin(tostring(name):lower()) then return 0 end
  -- 1.24.0: a props or trailers per player limit is a rule about cars too, so an unreadable packet can't slip
  -- past the count (G.vlim leaves those to this check)
  if veh.only or next(veh.block) ~= nil or veh.maxprops > 0 or veh.maxtrail > 0 then
    -- a rule about cars is on: a packet that can't be read for certain, or a spawn that names no car, isn't allowed
    if not sure or (spawning and #models == 0) then
      say(pid, "This car can't be used here - the server couldn't tell which car it is.")
      event("vehblock", string.format(',"name":"%s","jbm":"?","why":"the server couldn\'t tell which car it is"', jsonEscape(name)))
      return 1
    end
    for _, m in ipairs(models) do
      local key = m:lower()
      local why = veh.block[key]
      if not why and veh.only and not veh.allow[key] then why = "only certain cars are allowed here" end
      if why then
        say(pid, "\"" .. m .. "\" isn't allowed on this server (" .. why .. ").")
        event("vehblock", string.format(',"name":"%s","jbm":"%s","why":"%s"', jsonEscape(name), jsonEscape(m), jsonEscape(why)))
        return 1
      end
    end
  end
  if not spawning then return 0 end
  if veh.cooldown > 0 and vehLast[pid] then
    local wait = veh.cooldown - (t - vehLast[pid])
    if wait > 0 then
      say(pid, "Wait " .. wait .. " more second" .. (wait == 1 and "" or "s") .. " before spawning another car.")
      return 1
    end
  end
  if veh.spam > 0 then
    local list, keep = vehTimes[pid] or {}, {}
    for _, at in ipairs(list) do if t - at < 60 then keep[#keep + 1] = at end end
    if #keep >= veh.spam then
      vehTimes[pid] = keep
      if t - (vehSpamSaid[pid] or 0) >= 60 then
        vehSpamSaid[pid] = t
        say(pid, "Too many cars spawned in a minute - slow down a little.")
        event("vehspam", string.format(',"name":"%s","count":%d', jsonEscape(name), #keep))
      end
      return 1
    end
    keep[#keep + 1] = t
    vehTimes[pid] = keep
  end
  vehLast[pid] = t
  return 0
end

function esVehSpawn(pid, vid, data) return vehCheck(pid, data, true) end
function esVehEdited(pid, vid, data) return vehCheck(pid, data, false) end

local leftVeh = esMsgLeft
function esMsgLeft(id)
  leftVeh(id)
  vehLast[id], vehTimes[id], vehSpamSaid[id] = nil, nil, nil
end

-- ---------------------------------------------------------------------------
-- Reports, vote kick and chat history (Config -> Moderation & anti-bot in the dashboard).
--   /report <player> <what happened>   tells the admins (dashboard, Discord, phone) and admins in game
--   /votekick <player> <reason>        when no admin is online: more than half the players agree -> out for 10 minutes
--   chat.log                           every chat message, for the dashboard's chat history (off with chatlog=off)
local CHATLOG = DIR .. "chat.log"
local CHAT_MAX = 5 * 1024 * 1024
local startT = os.time()
local joinedAt = {}          -- player id -> when they joined (vote kick: new arrivals can't vote straight away)
local repTimes = {}          -- lower name -> report times (spam limit)
local vk = nil               -- the running vote kick
local vkLast, vkFailed = {}, {}
local VK_SECONDS, VK_BAN, VK_SETTLE = 90, 600, 120

local function chatLog(t, name, msg, hidden)
  if not mod.chatlog or msg == "" then return end
  local f = io.open(CHATLOG, "a")
  if not f then return end
  local size = f:seek("end")
  if size and size > CHAT_MAX then
    f:close()
    os.remove(CHATLOG .. ".1")
    os.rename(CHATLOG, CHATLOG .. ".1")
    f = io.open(CHATLOG, "a")
    if not f then return end
  end
  -- the line as players saw it: a control character or a Unicode line separator in it is a space here
  f:write(U.rows(string.format('{"t":%d,"name":"%s","msg":"%s"%s}\n', t, jsonEscape(name), jsonEscape(U.clean(msg):sub(1, 300)),
    hidden and ',"hid":1' or "")))
  f:close()
end

local function adminsOnline()
  local out = {}
  for pid, n in pairs(MP.GetPlayers() or {}) do
    if isAdmin(tostring(n):lower()) then out[#out + 1] = pid end
  end
  return out
end

local function settled(id, t) return t - (joinedAt[id] or startT) >= VK_SETTLE end

local function vkNeeded()
  local online = (MP.GetPlayerCount() or 0) - (esRpBgN and esRpBgN() or 0)   -- nor does the traffic game
  return math.floor(math.max(1, online - 1) / 2) + 1     -- the player the vote is about doesn't count
end

local function vkCount()
  local n = 0
  for pid in pairs(vk.yes) do if MP.GetPlayerName(pid) and pid ~= vk.pid then n = n + 1 end end
  return n
end

local function vkCheck(t)
  if not vk then return end
  local n, needed = vkCount(), vkNeeded()
  if n >= needed then
    local v = vk
    vk = nil
    gameBans[v.lname] = { untilT = t + VK_BAN, reason = "Vote kick: " .. v.reason }
    unbanned[v.lname] = nil
    event("ban", string.format(',"name":"%s","by":"vote kick","until":%d,"reason":"%s"', jsonEscape(v.name), t + VK_BAN,
      jsonEscape("Vote kick (" .. n .. " votes, started by " .. v.by .. "): " .. v.reason)))
    if MP.GetPlayerName(v.pid) then MP.DropPlayer(v.pid, "Kicked by a player vote for 10 minutes: " .. v.reason) end
    say(-1, "Vote passed - " .. v.name .. " is kicked for 10 minutes.")
  elseif t >= vk.ends then
    say(-1, "The vote to kick " .. vk.name .. " failed (" .. n .. "/" .. needed .. " votes).")
    vkFailed[vk.lname] = t
    vk = nil
  end
end

local function reportCmd(id, name, arg, t)
  if not mod.report then say(id, "Reports are turned off on this server.") return 1 end
  local who, reason = arg:match("^(%S+)%s*(.-)$")
  -- the reason is read by the admins (in the game and on the dashboard): cleaned like a chat line that is shown
  -- again (no control characters, line separators or ^ codes), and the chat filter looks at it like at any line
  reason = trim(U.plain(reason or ""))
  if not who or reason == "" then say(id, "Use: /report <player> <what happened>, for example /report Bob ramming at spawn") return 1 end
  local pid, many = findPlayer(who)
  if not pid then say(id, many and "More than one player matches - type more of the name." or "No player called " .. who .. " is online.") return 1 end
  if pid == id then say(id, "You can't report yourself.") return 1 end
  if esModText(id, name, reason) then return 1 end
  local lname, keep = name:lower(), {}
  for _, x in ipairs(repTimes[lname] or {}) do if x > t - 3600 then keep[#keep + 1] = x end end
  if #keep > 0 and keep[#keep] > t - 60 then say(id, "Please wait a minute before sending another report.") return 1 end
  if #keep >= 5 then say(id, "You've sent a lot of reports this hour - the admins will look at them.") return 1 end
  keep[#keep + 1] = t
  repTimes[lname] = keep
  local target = tostring(MP.GetPlayerName(pid))
  reason = reason:sub(1, 150)
  event("report", string.format(',"name":"%s","target":"%s","reason":"%s"', jsonEscape(name), jsonEscape(target), jsonEscape(reason)))
  for _, a in ipairs(adminsOnline()) do
    if a ~= id then say(a, "[Report] " .. name .. " reported " .. target .. ": " .. reason) end
  end
  say(id, "Thanks - your report about " .. target .. " was sent to the server's admins.")
  return 1
end

local function votekickCmd(id, name, arg, t)
  if not mod.votekick then say(id, "Vote kick is turned off on this server." .. (mod.report and " Use /report <player> <what happened> to tell the admins." or "")) return 1 end
  local who, reason = arg:match("^(%S+)%s*(.-)$")
  if vk and (not who or findPlayer(who) == vk.pid) then
    if id == vk.pid then say(id, "You can't vote in a vote about you.") return 1 end
    if not settled(id, t) then say(id, "You joined just now - you can vote after 2 minutes on the server.") return 1 end
    vk.yes[id] = true
    local n, needed = vkCount(), vkNeeded()
    if n < needed then say(-1, name .. " voted to kick " .. vk.name .. " (" .. n .. "/" .. needed .. "). Type /yes to agree.") end
    vkCheck(t)
    return 1
  end
  if vk then say(id, "A vote to kick " .. vk.name .. " is already running - type /yes to agree.") return 1 end
  -- the reason is told to everyone as a line from the server: cleaned like a chat line that is shown again (no
  -- control characters, line separators or ^ codes - nothing that looks like a second line or a notice), and the
  -- chat filter looks at it like at any line
  reason = trim(U.plain(reason or ""))
  if not who or reason == "" then say(id, "Use: /votekick <player> <reason>") return 1 end
  if esModText(id, name, reason) then return 1 end
  if (MP.GetPlayerCount() or 0) - (esRpBgN and esRpBgN() or 0) < mod.votekick_min then
    say(id, "Vote kick needs at least " .. mod.votekick_min .. " players online." .. (mod.report and " Use /report to tell the admins." or "")) return 1
  end
  if #adminsOnline() > 0 then say(id, "An admin is online - use /report " .. who .. " <what happened> instead.") return 1 end
  local pid, many = findPlayer(who)
  if not pid then say(id, many and "More than one player matches - type more of the name." or "No player called " .. who .. " is online.") return 1 end
  if pid == id then say(id, "You can't start a vote about yourself.") return 1 end
  if esRpBg and esRpBg(pid) then say(id, "You can't vote to kick the server's traffic game.") return 1 end
  local target = tostring(MP.GetPlayerName(pid))
  local lt = target:lower()
  if isAdmin(lt) then say(id, target .. " is an admin - use /report instead.") return 1 end
  if not settled(id, t) then say(id, "You joined just now - you can start a vote after 2 minutes on the server.") return 1 end
  local lname = name:lower()
  if vkLast[lname] and t - vkLast[lname] < 300 then say(id, "You can start another vote in " .. math.ceil((300 - (t - vkLast[lname])) / 60) .. " min.") return 1 end
  if vkFailed[lt] and t - vkFailed[lt] < 300 then say(id, "A vote about " .. target .. " failed just now - wait a few minutes.") return 1 end
  vkLast[lname] = t
  vk = { pid = pid, name = target, lname = lt, reason = reason:sub(1, 100), by = name, yes = { [id] = true }, ends = t + VK_SECONDS }
  event("votekick", string.format(',"name":"%s","by":"%s","reason":"%s"', jsonEscape(target), jsonEscape(name), jsonEscape(vk.reason)))
  say(-1, name .. " started a vote to kick " .. target .. " (" .. vk.reason .. "). Type /yes to agree - " .. vkNeeded() ..
    " votes needed within " .. VK_SECONDS .. " seconds.")
  vkCheck(t)
  return 1
end

local chatBeforeMod2 = esOnChat
function esOnChat(id, name, message)
  local t = os.time()
  readMod(t)
  name = tostring(name or "")
  local msg = tostring(message or "")
  local cmd, arg = msg:match("^%s*/(%a+)%s*(.-)%s*$")
  cmd = cmd and cmd:lower()
  local r
  if not pendingV[id] then
    if cmd == "report" then r = reportCmd(id, name, arg, t)
    elseif cmd == "votekick" then r = votekickCmd(id, name, arg, t)
    elseif cmd == "yes" and vk then r = votekickCmd(id, name, "", t) end
  end
  if r == nil then r = chatBeforeMod2(id, name, message) end
  -- r == 2 (a layer re-sent the line itself) is logged as shown: only 1 means players didn't see it.
  chatLog(t, name, msg, r == 1 and not cmd)
  return r
end

local tickBeforeVk = esModTick
function esModTick()
  tickBeforeVk()
  if vk then vkCheck(os.time()) end
end

local joinedBeforeVk = esOnJoined
function esOnJoined(id)
  joinedAt[id] = os.time()
  joinedBeforeVk(id)
end

local leftBeforeVk = esMsgLeft
function esMsgLeft(id)
  leftBeforeVk(id)
  joinedAt[id] = nil
  if vk then
    vk.yes[id] = nil
    if vk.pid == id then
      say(-1, vk.name .. " left - the vote is over.")
      vk = nil
    end
  end
end

-- Lap times. Admins make a track in the game with /track: the start line where their car is,
-- then checkpoints in order, then either "/track done" (a loop: the start line is also the
-- finish) or "/track finish" (a sprint: this spot is the finish). Every lap is timed with the
-- game's own clock from the car, so a laggy connection doesn't change the time.
--   tracks.tsv    id <TAB> name <TAB> map <TAB> loop|sprint <TAB> x,y,z;x,y,z;...  (first point = start)
--   laptimes.tsv  track id <TAB> player <TAB> ms <TAB> car <TAB> unix time   (each player's best lap)
--   laps.txt      written by the dashboard: "mode=on|off", "radius=15" (how wide a line is, in metres)
--   classes.txt   written by the dashboard: car classes. "mode=on|off", "rev=<ms>" (changes whenever the dashboard
--                 changes classes.txt or classlaps.tsv), "class=id<TAB>on|off<TAB>name", "car=model<TAB>id" (the
--                 built-in table), "over=model<TAB>id" (the owner's moves, they win)
--   classlaps.tsv each player's best lap per track per class: track id <TAB> class id <TAB> player <TAB> ms <TAB>
--                 car <TAB> unix time. Written here, and by the dashboard only for the owner's clears.
-- laptimes.tsv stays the "All cars" board, in the same format as before (a 1.19 plugin can still read it).
local TRACKS = DIR .. "tracks.tsv"
local LAPTIMES = DIR .. "laptimes.tsv"
local LAPCFG = DIR .. "laps.txt"
local lap = { on = false, radius = 15, read = -1000, tracks = {}, best = {}, map = nil,
              cls = { on = false, rev = "", list = {}, byId = {}, car = {}, cbest = {}, loaded = false, guestSaid = {} },
              F = { cls = DIR .. "classes.txt", cbest = DIR .. "classlaps.tsv" },
              BOARD_MAX = 100, ROWS_MAX = 20000 }
local lapRun = {}      -- "pid:vid" -> { x, y, z, tim, track, idx, start, left, cls, car }
local lapDraft = {}    -- pid -> { name, pts }
-- the built-in classes, in the order the dashboard writes them; their names are the plugin's own (translated in the chat)
lap.CLS = { { "street", "Everyday cars" }, { "sport", "Sports cars" }, { "super", "Supercars" },
            { "classic", "Muscle and classics" }, { "offroad", "Trucks and off-road" },
            { "heavy", "Vans, buses and lorries" }, { "open", "Open (other cars)" } }
lap.CLS_NAMES = { street = "Everyday cars", sport = "Sports cars", super = "Supercars", classic = "Muscle and classics",
                  offroad = "Trucks and off-road", heavy = "Vans, buses and lorries", open = "Open (other cars)" }
lap.CLS_RESERVED = { all = true, help = true, class = true, classes = true, mine = true }

-- a file's text read with a cap, cut after its last whole line when the cap is reached; nil when it isn't there.
-- A hand-made 50 MB file then costs a few milliseconds instead of stalling the game tick for a second.
function lap.capped(path, max)
  local f = U.open(path)
  if not f then return nil end
  local text = f:read(max) or ""
  f:close()
  if #text >= max then text = text:match("^(.*)\n") or "" end
  return text
end
lap.CAP = { cfg = 64 * 1024, rows = 4 * 1024 * 1024, list = 1024 * 1024 }

local function currentMap()
  if lap.map == nil then
    local ok, m = pcall(function() return MP.Get(MP.Settings.Map) end)
    lap.map = (ok and type(m) == "string") and m or ""
  end
  return lap.map
end

local function readTracks()
  local list = {}
  local text = lap.capped(TRACKS, lap.CAP.list)
  if text then
    for line in text:gmatch("[^\n]+") do
      local id, name, map, kind, pts = line:match("^([%w%-]+)\t([^\t]+)\t([^\t]*)\t(%a+)\t([%d%.,;%-]+)$")
      if id then
        local t = { id = id, name = name, map = map, kind = kind == "sprint" and "sprint" or "loop", pts = {} }
        for x, y, z in pts:gmatch("([%-%d%.]+),([%-%d%.]+),([%-%d%.]+)") do
          t.pts[#t.pts + 1] = { tonumber(x), tonumber(y), tonumber(z) }
        end
        if #t.pts >= 2 then list[#list + 1] = t end
      end
    end
  end
  lap.tracks = list
end

local function writeTracks()
  local f = io.open(TRACKS .. ".tmp", "w")
  if not f then return end
  for _, t in ipairs(lap.tracks) do
    local pts = {}
    for _, p in ipairs(t.pts) do pts[#pts + 1] = string.format("%.2f,%.2f,%.2f", p[1], p[2], p[3]) end
    f:write(U.rows(table.concat({ t.id, t.name, t.map, t.kind, table.concat(pts, ";") }, "\t") .. "\n"))
  end
  f:close()
  os.remove(TRACKS)
  os.rename(TRACKS .. ".tmp", TRACKS)
end

local function readBest()
  lap.best = {}
  local text = lap.capped(LAPTIMES, lap.CAP.rows)
  if not text then return end
  for line in text:gmatch("[^\n]+") do
    local id, name, ms, car, t = line:match("^([%w%-]+)\t([^\t]+)\t(%d+)\t([^\t]*)\t(%d+)$")
    if id then
      lap.best[id] = lap.best[id] or {}
      lap.best[id][name:lower()] = { name = name, ms = tonumber(ms), car = car, t = tonumber(t) }
    end
  end
end

local function writeBest()
  local f = io.open(LAPTIMES .. ".tmp", "w")
  if not f then return end
  for id, rows in pairs(lap.best) do
    for _, r in pairs(rows) do
      f:write(U.rows(string.format("%s\t%s\t%d\t%s\t%d\n", id, r.name, r.ms, r.car, r.t)))
    end
  end
  f:close()
  os.remove(LAPTIMES)
  os.rename(LAPTIMES .. ".tmp", LAPTIMES)
end

local function readLapCfg(now)
  if now - lap.read < 10 then return end
  lap.read = now
  local on, radius = false, 15
  local text = lap.capped(LAPCFG, lap.CAP.cfg)
  if text then
    for line in text:gmatch("[^\n]+") do
      local k, v = line:match("^(%w+)=(.-)%s*$")
      if k == "mode" then on = v == "on"
      elseif k == "radius" then radius = math.max(5, math.min(60, tonumber(v) or 15)) end
    end
  end
  lap.on, lap.radius = on, radius
  readTracks()      -- the dashboard can rename or delete tracks
  readBest()        -- ...and clear their times
  if lap.readCls then lap.readCls() end     -- car classes (and the class boards when the dashboard changed them)
end

local function fmtLap(ms)
  local m = math.floor(ms / 60000)
  local s = (ms % 60000) / 1000
  return m > 0 and string.format("%d:%06.3f", m, s) or string.format("%.3f", s)
end

local function ranked(id)
  local list = {}
  for _, r in pairs(lap.best[id] or {}) do list[#list + 1] = r end
  table.sort(list, function(a, b) return a.ms < b.ms end)
  return list
end

local function activeTracks()
  local map, out = currentMap(), {}
  for _, t in ipairs(lap.tracks) do
    if map == "" or t.map == "" or t.map == map then out[#out + 1] = t end
  end
  return out
end

-- Did the car pass within the line's radius between two samples? Returns how far along (0..1).
local function crossed(a, b, p, r)
  local dx, dy, dz = b[1] - a[1], b[2] - a[2], b[3] - a[3]
  local len2 = dx * dx + dy * dy + dz * dz
  local u = 0
  if len2 > 0 then u = math.max(0, math.min(1, ((p[1] - a[1]) * dx + (p[2] - a[2]) * dy + (p[3] - a[3]) * dz) / len2)) end
  local cx, cy, cz = a[1] + u * dx - p[1], a[2] + u * dy - p[2], a[3] + u * dz - p[3]
  if cx * cx + cy * cy + cz * cz <= r * r then return u end
  return nil
end

local function carName(pid, vid)
  local vs = MP.GetPlayerVehicles(pid)
  local data = type(vs) == "table" and vs[vid]
  local m
  if type(data) == "string" then
    -- the car the game uses (U.car), not the first "jbm" in the text; the plain search only when that can't be read
    local top, sure = U.car(data)
    if sure then m = top[#top] else m = data:match('"jbm"%s*:%s*"([^"]+)"') end
  end
  return U.clean(m or "", ""):sub(1, 40)
end

-- ---- car classes: one board per track per class next to the All cars board (laptimes.tsv).
-- Everything is on the lap table: the main part of this file is at Lua's limit of 200 local variables.
-- What this section needs from the games' G table further down (G.eco.models, G.isGuest) is handed over
-- as lap.models and lap.isGuest right after lap.onLap is set.

-- classes.txt: which classes are on and which car is in which. Read with every look at laps.txt (10 s),
-- and before every write of classlaps.tsv, so a clear on the dashboard is seen at once.
function lap.readCls()
  local c = lap.cls
  local text = ""
  local f = U.open(lap.F.cls)
  if f then
    text = f:read(64 * 1024) or ""
    f:close()
    if #text >= 64 * 1024 then text = text:sub(1, (text:match("^.*()\n") or 0)) end
  end
  local mode, rev, list, byId, car, over, own, nover = false, "", {}, {}, {}, {}, 0, 0
  local state = {}            -- id -> "on" | "off" | name of an own class
  local ownList = {}
  for line in text:gmatch("[^\n]+") do
    line = #line <= 400 and line:gsub("[\r%s]+$", "") or ""     -- the dashboard's lines are short
    local id, st, nm = line:match("^class=(%l[%l%d]+)\t(o[nf]f?)\t([^\t\r]+)")
    if id then
      if #id <= 12 and state[id] == nil then
        if lap.CLS_NAMES[id] then
          state[id] = st == "on" and "on" or "off"
        elseif not lap.CLS_RESERVED[id] and own < 5 then
          own = own + 1
          state[id] = st == "on" and "on" or "off"
          nm = nm:gsub("%c", ""):sub(1, 96)       -- the dashboard's 24 characters are at most 96 bytes: never cut in a letter
          ownList[#ownList + 1] = { id = id, name = nm ~= "" and nm or id, builtin = false, on = st == "on" }
        end
      end
    else
      local m, cid = line:match("^car=([%w_%.%-]+)\t(%l[%l%d]+)")
      if m then car[#car + 1] = { m:lower(), cid }
      else
        m, cid = line:match("^over=([%w_%.%-]+)\t(%l[%l%d]+)")
        if m then
          if nover < 500 then nover = nover + 1 over[#over + 1] = { m:lower(), cid } end
        else
          local k = line:match("^mode=(%a+)")
          if k then mode = k == "on"
          else
            local r = line:match("^rev=(%d+)")
            if r then rev = r end
          end
        end
      end
    end
  end
  for _, k in ipairs(lap.CLS) do       -- built-in ones first, in their order; a missing line is on; Open always is
    if k[1] == "open" or state[k[1]] ~= "off" then
      local e = { id = k[1], name = k[2], builtin = true }
      list[#list + 1] = e
      byId[e.id] = e
    end
  end
  for _, e in ipairs(ownList) do
    if e.on then list[#list + 1] = e byId[e.id] = e end
  end
  local map = {}
  for _, p in ipairs(car) do if byId[p[2]] then map[p[1]] = p[2] end end
  for _, p in ipairs(over) do if byId[p[2]] then map[p[1]] = p[2] end end
  c.list, c.byId, c.car = list, byId, map
  c.on = mode and lap.on and true or false
  if not c.on then
    c.cbest, c.loaded, c.rev = {}, false, ""
    return
  end
  if rev ~= c.rev or not c.loaded then
    c.rev = rev
    lap.readCBest()
  end
end

-- classlaps.tsv. Every well-formed row is kept, also of classes that are off or unknown here: a write never
-- loses them (only the dashboard removes a class's times). A file that is there but can't be read is never written.
function lap.readCBest()
  local c = lap.cls
  local f, _, code = U.open(lap.F.cbest)
  if not f then
    if code == 2 then c.cbest, c.loaded = {}, true else c.loaded = false end     -- 2: no such file
    return
  end
  local cap = 4 * 1024 * 1024
  local text = f:read(cap) or ""
  f:close()
  if #text >= cap then text = text:sub(1, (text:match("^.*()\n") or 0)) end
  local cb = {}
  for line in text:gmatch("[^\n]+") do
    line = line:gsub("\r$", "")
    local tid, cls, name, ms, car, t = line:match("^([%w%-]+)\t(%l[%l%d]*)\t([^\t]+)\t(%d+)\t([^\t]*)\t(%d+)$")
    if tid and #ms <= 15 and #t <= 15 then      -- like the dashboard: longer numbers aren't whole numbers any more
      local tb = cb[tid] or {}
      cb[tid] = tb
      local rows = tb[cls] or {}
      tb[cls] = rows
      local l, n = name:lower(), tonumber(ms)
      if not rows[l] or n < rows[l].ms then rows[l] = { name = name, ms = n, car = car, t = tonumber(t) } end
    end
  end
  c.cbest, c.loaded = cb, true
end

-- one class board, fastest first
function lap.cranked(tid, cls)
  local list = {}
  for _, r in pairs((lap.cls.cbest[tid] or {})[cls] or {}) do list[#list + 1] = r end
  table.sort(list, function(a, b) if a.ms ~= b.ms then return a.ms < b.ms end return a.name < b.name end)
  return list
end

-- the limits: 100 times a board, 20 000 rows in the file. Over 20 000: first the rows of tracks that are gone,
-- then the slowest rows of the biggest boards (every board cut to the same size, the fastest kept).
function lap.trimCBest()
  local cb, total, boards = lap.cls.cbest, 0, {}
  for tid, tb in pairs(cb) do
    for cls, rows in pairs(tb) do
      local list = lap.cranked(tid, cls)
      for i = lap.BOARD_MAX + 1, #list do rows[list[i].name:lower()] = nil end
      local n = math.min(#list, lap.BOARD_MAX)
      if n == 0 then tb[cls] = nil else total = total + n end
    end
    if next(tb) == nil then cb[tid] = nil end
  end
  if total <= lap.ROWS_MAX then return end
  local known, gone = {}, {}
  for _, t in ipairs(lap.tracks) do known[t.id] = true end
  for tid in pairs(cb) do if not known[tid] then gone[#gone + 1] = tid end end
  table.sort(gone)
  for _, tid in ipairs(gone) do
    if total <= lap.ROWS_MAX then break end
    for _, rows in pairs(cb[tid]) do for _ in pairs(rows) do total = total - 1 end end
    cb[tid] = nil
  end
  if total <= lap.ROWS_MAX then return end
  for tid, tb in pairs(cb) do
    for cls in pairs(tb) do boards[#boards + 1] = { tid = tid, cls = cls, list = lap.cranked(tid, cls) } end
  end
  table.sort(boards, function(a, b) if a.tid ~= b.tid then return a.tid < b.tid end return a.cls < b.cls end)
  local function fits(level)
    local n = 0
    for _, b in ipairs(boards) do n = n + math.min(#b.list, level) end
    return n
  end
  local lo, hi = 0, lap.BOARD_MAX          -- the biggest size every board can keep
  while lo < hi do
    local mid = math.floor((lo + hi + 1) / 2)
    if fits(mid) <= lap.ROWS_MAX then lo = mid else hi = mid - 1 end
  end
  local spare = lap.ROWS_MAX - fits(lo)     -- one more row for the first few boards that are bigger
  for _, b in ipairs(boards) do
    local keep = lo
    if #b.list > lo and spare > 0 then keep, spare = lo + 1, spare - 1 end
    local rows = cb[b.tid][b.cls]
    for i = keep + 1, #b.list do rows[b.list[i].name:lower()] = nil end
  end
end

function lap.writeCBest()
  local c = lap.cls
  if not c.loaded then return end          -- never overwrite a file that couldn't be read
  lap.trimCBest()
  local out, tids = {}, {}
  for tid in pairs(c.cbest) do tids[#tids + 1] = tid end
  table.sort(tids)
  for _, tid in ipairs(tids) do
    local ids = {}
    for cls in pairs(c.cbest[tid]) do ids[#ids + 1] = cls end
    table.sort(ids)
    for _, cls in ipairs(ids) do
      for _, r in ipairs(lap.cranked(tid, cls)) do
        out[#out + 1] = string.format("%s\t%s\t%s\t%d\t%s\t%d\n", tid, cls, (r.name:gsub("[%c\t]", "")), r.ms,
          (tostring(r.car or ""):gsub("[%c\t]", "")), r.t or 0)
      end
    end
  end
  local f = io.open(lap.F.cbest .. ".tmp", "w")
  if not f then return end
  f:write(U.rows(table.concat(out)))
  f:close()
  -- in one step where the system can (Linux, Mac): the dashboard never finds the file missing. Windows can't
  -- rename onto a file that is there, so only then the old one goes first (the dashboard waits out that moment).
  if os.rename(lap.F.cbest .. ".tmp", lap.F.cbest) then return end
  os.remove(lap.F.cbest)
  os.rename(lap.F.cbest .. ".tmp", lap.F.cbest)
end

-- The class of a model: the owner's move or the built-in table, if that class is on; else Open.
function lap.modelClass(m)
  local id = lap.cls.car[m]
  if id and lap.cls.byId[id] then return id end
  return "open"
end

-- Which class the car in this vehicle data is in: class id, model ("" when not sure), and why it wasn't sure:
-- "none" (the game didn't name a car), "escaped" (a name written with escapes), "mixed" (cars of two classes).
-- Any doubt is Open: nobody puts a fast car on a slower class's board by confusing the reader.
function lap.classOf(data)
  local ms
  if lap.models then ms = lap.models(data)
  else
    ms = {}
    local j = jbmOf(data)
    if j and j:find("\\", 1, true) then ms.escaped = true elseif j and j ~= "" then ms[1] = j:lower() end
  end
  if ms.escaped then return "open", "", "escaped" end
  if #ms == 0 then return "open", "", "none" end
  local cls
  for _, m in ipairs(ms) do
    local k = lap.modelClass(m)
    if cls and k ~= cls then return "open", "", "mixed" end
    cls = k
  end
  return cls, U.clean(ms[1], ""):sub(1, 40), nil
end

function lap.clsName(cls)
  local k = lap.cls.byId[cls]
  return (k and k.name) or lap.CLS_NAMES[cls] or tostring(cls)
end

-- One lap on its class board. nil, "guest" for a guest (or while the guest check isn't there yet);
-- nil when classes went off or the file can't be read. Else { rec, pb, pos, cls = the board it went on }.
function lap.clsLap(pid, name, t, ms, cls, car)
  if not lap.isGuest or lap.isGuest(pid) then return nil, "guest" end
  lap.readCls()                            -- the dashboard may have just cleared times (a new rev)
  local c = lap.cls
  if not c.on or not c.loaded then return nil end
  if not c.byId[cls] then cls = "open" end  -- its class was switched off or removed during the lap: Open, like its car now
  local tb = c.cbest[t.id] or {}
  c.cbest[t.id] = tb
  local rows = tb[cls] or {}
  tb[cls] = rows
  local before = lap.cranked(t.id, cls)[1]
  local l = name:lower()
  local mine = rows[l]
  local out = { rec = false, pb = false, pos = 0, cls = cls }
  if not mine or ms < mine.ms then
    out.pb, out.rec = true, (not before or ms < before.ms) and true or false
    rows[l] = { name = name, ms = ms, car = car or "", t = os.time() }
    lap.writeCBest()
  end
  for i, r in ipairs(lap.cranked(t.id, cls)) do if r.name:lower() == l then out.pos = i break end end
  if out.pos == 0 then out.pb, out.rec = false, false end     -- too slow for a full board
  return out
end

-- A car changed in the middle of a lap (a vehicle edit with another model): the lap doesn't count.
-- An edit that names no car (paint, parts sent without "jbm") changes nothing.
function lap.onEdit(pid, vid, data)
  local s = lapRun[pid .. ":" .. tostring(vid)]
  if not (s and s.track and s.cls) then return end
  local _, car, doubt = lap.classOf(data)
  if doubt == "none" then return end
  if doubt == "escaped" or doubt == "mixed" or (s.car ~= "" and car ~= s.car) then
    s.track, s.cls = nil, nil
    say(pid, "Lap cancelled - you changed car. Cross the start line again.")
  end
end

local function lapDone(pid, vid, t, ms, data, s)
  local name = U.clean(MP.GetPlayerName(pid) or "", "")
  if name == "" or ms < 3000 then return end
  local cls, car, cr, why = nil, nil, nil, nil
  if lap.cls.on and s and s.cls then
    local c2, m2, doubt = lap.classOf(data)
    if doubt == "escaped" or doubt == "mixed" or (s.car ~= "" and m2 ~= "" and m2 ~= s.car) then
      say(pid, "That lap didn't count - you changed car during the lap.")
      s.cls = nil
      return
    end
    cls, car = s.cls, s.car                  -- the car at the start line ("" at the finish: the game didn't say)
    if m2 ~= "" then s.cls, s.car = c2, m2 end
    cr, why = lap.clsLap(pid, name, t, ms, cls, car)
    if cr then cls = cr.cls end
    if why == "guest" and not lap.cls.guestSaid[pid] then
      lap.cls.guestSaid[pid] = true
      say(pid, "Guests' times only go on the All cars board.")
    end
  end
  -- the track of the week (G.totw, further down): before the early return below, because a week's best is often
  -- slower than the player's all-time best. With car classes off, cls and car are nil here.
  if lap.onWeek then lap.onWeek(pid, vid, name, t, ms, cls, car, s) end
  local extra = cr and string.format(',"cls":"%s","crec":%s', cls, cr.rec and "true" or "false") or ""
  local rows = lap.best[t.id] or {}
  lap.best[t.id] = rows
  local before = ranked(t.id)[1]
  local mine = rows[name:lower()]
  if mine and ms >= mine.ms then
    if cr and cr.rec then
      say(-1, name .. ": " .. fmtLap(ms) .. " on " .. t.name .. " - new " .. lap.clsName(cls) .. " record!")
      event("lap", string.format(',"track":"%s","name":"%s","ms":%d,"car":"%s","record":false%s', jsonEscape(t.name),
        jsonEscape(name), ms, jsonEscape(carName(pid, vid)), extra))
    elseif cr and cr.pb then
      say(pid, "Lap " .. fmtLap(ms) .. " on " .. t.name .. " - your best in " .. lap.clsName(cls) .. ", P" .. cr.pos .. ".")
    else
      say(pid, "Lap " .. fmtLap(ms) .. " on " .. t.name .. " - your best is " .. fmtLap(mine.ms) .. ".")
    end
    if lap.onLap then lap.onLap(name, false) end
    return
  end
  rows[name:lower()] = { name = name, ms = ms, car = carName(pid, vid), t = os.time() }
  writeBest()
  local pos = 0
  for i, r in ipairs(ranked(t.id)) do if r.name == name then pos = i break end end
  local record = (not before or ms < before.ms) and true or false
  -- each line one whole say(): the chat translation would otherwise read "new track record!" as the class
  -- line "new {} record!" with the class "track" (the longest template wins)
  if record then
    say(-1, name .. ": " .. fmtLap(ms) .. " on " .. t.name .. " - new track record!")
  elseif cr and cr.rec then
    say(-1, name .. ": " .. fmtLap(ms) .. " on " .. t.name .. " - new " .. lap.clsName(cls) .. " record!")
  else
    say(-1, name .. ": " .. fmtLap(ms) .. " on " .. t.name .. " - personal best, P" .. pos)
    if cr and cr.pos > 0 then say(pid, "In " .. lap.clsName(cls) .. " you're P" .. cr.pos .. ".") end
  end
  event("lap", string.format(',"track":"%s","name":"%s","ms":%d,"car":"%s","record":%s%s', jsonEscape(t.name), jsonEscape(name), ms,
    jsonEscape(rows[name:lower()].car), record and "true" or "false", extra))
  if lap.onLap then lap.onLap(name, record) end
end

function esLapTick(fromPlayer)
  if fromPlayer ~= nil then return end   -- sent by a player, not by the server's timer
  readLapCfg(os.time())
  if not lap.on then lapRun = {} return end
  local tracks = activeTracks()
  if #tracks == 0 then return end
  local r, keep = lap.radius, {}
  for pid, _ in pairs(players()) do
    -- roleplay AI traffic (as sampleTick): the background traffic game and AI cars never time a lap (not kept, so a
    -- lap they had started is dropped)
    local vs = not (esRpBg and esRpBg(pid)) and MP.GetPlayerVehicles(pid) or nil
    if type(vs) == "table" then
      for vid, _ in pairs(vs) do
        local raw = not (esRpAI and esRpAI(pid, vid)) and MP.GetPositionRaw(pid, vid) or nil
        local px, py, pz = vec3(type(raw) == "table" and raw.pos)
        local tim = type(raw) == "table" and carClock(raw.tim)
        if px and tim then
          local key = pid .. ":" .. vid
          local s = lapRun[key]
          local cur = { px, py, pz }
          if s and (tim < s.tim or tim - s.tim > 5 or (cur[1] - s.x) ^ 2 + (cur[2] - s.y) ^ 2 > 400 ^ 2) then
            s.track = nil                    -- reset, teleport or a long gap: that lap doesn't count
          end
          if s then
            local a = { s.x, s.y, s.z }
            local at = function(u) return s.tim + u * (tim - s.tim) end
            if s.track then
              local t = s.track
              local target = t.pts[s.idx] or (t.kind == "loop" and t.pts[1])
              if t.kind == "loop" and s.idx > #t.pts then target = t.pts[1] end
              if not s.left then
                local d = (cur[1] - t.pts[1][1]) ^ 2 + (cur[2] - t.pts[1][2]) ^ 2
                if d > (3 * r) ^ 2 then s.left = true end
              end
              local u = target and (s.left or s.idx > 1) and crossed(a, cur, target, r)
              if u then
                local finish = (t.kind == "loop" and s.idx > #t.pts) or (t.kind == "sprint" and s.idx == #t.pts)
                if finish then
                  local tEnd = at(u)
                  lapDone(pid, vid, t, math.floor((tEnd - s.start) * 1000 + 0.5), vs[vid], s)
                  if t.kind == "loop" then
                    s.start, s.idx, s.left, s.wall = tEnd, 2, false, os.time()   -- s.wall: the server's clock (track of the week)
                    -- the next lap's car: what lapDone saw at the finish, or worked out now
                    if not lap.cls.on then s.cls, s.car = nil, nil
                    elseif not s.cls then s.cls, s.car = lap.classOf(vs[vid]) end
                  else
                    s.track = nil
                  end
                else
                  s.idx = s.idx + 1
                end
              end
            end
            if not s.track then
              for _, t in ipairs(tracks) do
                local u = crossed(a, cur, t.pts[1], r)
                if u then
                  s.track, s.idx, s.start, s.left, s.wall = t, 2, at(u), false, os.time()
                  if lap.cls.on then s.cls, s.car = lap.classOf(vs[vid]) else s.cls, s.car = nil, nil end
                  break
                end
              end
            end
            s.x, s.y, s.z, s.tim = cur[1], cur[2], cur[3], tim
            keep[key] = s
          else
            keep[key] = { x = cur[1], y = cur[2], z = cur[3], tim = tim }
          end
        end
      end
    end
  end
  lapRun = keep
end

local resetBeforeLaps = esOnReset
function esOnReset(pid, vid)
  resetBeforeLaps(pid, vid)
  local s = lapRun[pid .. ":" .. vid]
  if s then s.track = nil end
end

-- car classes: a lap only counts in the car it started in. Runs after the inner handlers (the vehicle rules,
-- and further down the credits lock): when one of them refused the edit (1), the car didn't change.
lap.prevEdited = esVehEdited
function esVehEdited(pid, vid, data)
  local r = lap.prevEdited(pid, vid, data)
  if r ~= 1 and lap.cls.on then lap.onEdit(pid, vid, data) end
  return r
end

local function carPos(pid)
  local vs = MP.GetPlayerVehicles(pid)
  if type(vs) ~= "table" then return nil end
  for vid, _ in pairs(vs) do
    local raw = not (esRpAI and esRpAI(pid, vid)) and MP.GetPositionRaw(pid, vid) or nil   -- never a roleplay AI car
    local px, py, pz = vec3(type(raw) == "table" and raw.pos)
    if px then return { px, py, pz } end
  end
  return nil
end

local function trackCmd(id, name, arg)
  local sub, rest = arg:match("^(%a*)%s*(.-)$")
  sub = (sub or ""):lower()
  if sub == "" or sub == "help" then
    say(id, "Make a track: /track new <name> at the start line, drive to each checkpoint and type /track cp, then /track done (a loop) or /track finish (a sprint, where you are is the finish). Also: /track undo, /track cancel, /track list, /track delete <name>.")
    return 1
  end
  if sub == "list" then
    local names = {}
    for _, t in ipairs(activeTracks()) do names[#names + 1] = t.name .. " (" .. t.kind .. ", " .. (#t.pts - 1) .. " checkpoints)" end
    say(id, #names > 0 and ("Tracks on this map: " .. table.concat(names, ", ")) or "There are no tracks on this map yet.")
    return 1
  end
  if not isAdmin(name:lower()) then say(id, "Only the server's admins can make tracks (dashboard: Config -> Moderation & anti-bot -> Admins).") return 1 end
  if not lap.on then say(id, "Lap times are turned off on this server (dashboard: Games -> Lap times).") return 1 end
  local d = lapDraft[id]
  if sub == "new" then
    local p = carPos(id)
    if not p then say(id, "Get in a car first - the start line goes where your car is.") return 1 end
    -- the name is told to everyone and kept in the files: cleaned like a chat line, and the chat filter looks at it
    local tname = trim(U.plain(rest):gsub("[;,]", "")):sub(1, 40)
    if tname == "" then say(id, "Give the track a name: /track new <name>") return 1 end
    if esModText(id, name, tname) then return 1 end
    lapDraft[id] = { name = tname, pts = { p } }
    say(id, "Start line set for " .. tname .. ". Drive to the next checkpoint and type /track cp.")
    return 1
  end
  if sub == "delete" then
    local want, keep, gone = rest:lower(), {}, nil
    for _, t in ipairs(lap.tracks) do if not gone and t.name:lower() == want then gone = t else keep[#keep + 1] = t end end
    if not gone then say(id, "No track called " .. rest .. ".") return 1 end
    lap.tracks = keep
    writeTracks()
    say(id, "Deleted " .. gone.name .. ". Its lap times stay in the dashboard until you clear them there.")
    return 1
  end
  if not d then say(id, "Start with /track new <name> at the start line.") return 1 end
  if sub == "cancel" then lapDraft[id] = nil say(id, "Track cancelled.") return 1 end
  if sub == "undo" then
    if #d.pts > 1 then table.remove(d.pts) say(id, "Removed the last checkpoint (" .. (#d.pts - 1) .. " left).")
    else say(id, "Nothing to undo - use /track cancel to start again.") end
    return 1
  end
  if sub == "cp" or sub == "finish" then
    local p = carPos(id)
    if not p then say(id, "Get in a car first.") return 1 end
    local last = d.pts[#d.pts]
    if (p[1] - last[1]) ^ 2 + (p[2] - last[2]) ^ 2 < (2 * lap.radius) ^ 2 then
      say(id, "That's too close to the last point - drive a bit further.") return 1
    end
    d.pts[#d.pts + 1] = p
    if sub == "cp" then say(id, "Checkpoint " .. (#d.pts - 1) .. " set. Next checkpoint: /track cp. Done: /track done (loop) or /track finish (sprint).") return 1 end
  end
  if sub == "done" or sub == "finish" then
    if sub == "done" and #d.pts < 2 then say(id, "A loop needs at least one checkpoint, so a lap can't be cut short. Drive on and type /track cp.") return 1 end
    for _, t in ipairs(lap.tracks) do
      if t.name:lower() == d.name:lower() then say(id, "There's already a track called " .. t.name .. " - delete it first or pick another name.") return 1 end
    end
    local tid = string.format("%x%04x", os.time(), math.random(0, 65535))
    lap.tracks[#lap.tracks + 1] = { id = tid, name = d.name, map = currentMap(), kind = sub == "finish" and "sprint" or "loop", pts = d.pts }
    writeTracks()
    lapDraft[id] = nil
    event("track", string.format(',"name":"%s","by":"%s"', jsonEscape(d.name), jsonEscape(name)))
    say(-1, name .. " made a new track: " .. d.name .. "! Cross the start line to set a time. Best times: /laps")
    return 1
  end
  say(id, "Unknown /track command. Type /track for help.")
  return 1
end

-- top n of a board as "1) Name 1:02.345   2) ..."
function lap.topText(list, n)
  local out = {}
  for i, r in ipairs(list) do
    if i > n then break end
    out[#out + 1] = i .. ") " .. r.name .. " " .. fmtLap(r.ms)
  end
  return out
end

-- /laps <track>: the All cars top 3 and the leader of every class
function lap.trackView(id, t)
  local out = lap.topText(ranked(t.id), 3)
  say(id, t.name .. ": " .. (#out > 0 and table.concat(out, "   ") or "no times yet"))
  local lead = {}
  for _, k in ipairs(lap.cls.list) do
    local w = lap.cranked(t.id, k.id)[1]
    if w then lead[#lead + 1] = lap.clsName(k.id) .. " " .. w.name .. " " .. fmtLap(w.ms) end
  end
  if #lead == 0 then say(id, "No class times on " .. t.name .. " yet.") return 1 end
  for i = 1, #lead, 4 do say(id, t.name .. " class leaders: " .. table.concat(lead, "   ", i, math.min(i + 3, #lead))) end
  return 1
end

-- /laps <track> <class>: that board's top 5, and where the asker is when not in it
function lap.boardView(id, t, cls)
  local list = lap.cranked(t.id, cls)
  if #list == 0 then say(id, "No " .. lap.clsName(cls) .. " times on " .. t.name .. " yet.") return 1 end
  say(id, t.name .. " - " .. lap.clsName(cls) .. " board: " .. table.concat(lap.topText(list, 5), "   "))
  local me = U.clean(MP.GetPlayerName(id) or "", ""):lower()
  for i, r in ipairs(list) do
    if i > 5 and r.name:lower() == me then say(id, "You: P" .. i .. " " .. fmtLap(r.ms) .. ".") break end
  end
  return 1
end

-- What comes after /laps. Only plain comparisons: no Lua pattern is ever made from the player's text.
function lap.lapsArg(id, arg, tracks)
  local want, c = arg:lower(), lap.cls
  local function exact(w)
    for _, t in ipairs(tracks) do if t.name:lower() == w then return t end end
  end
  local function prefix(w)
    if w == "" then return nil end
    local hit, n = nil, 0
    for _, t in ipairs(tracks) do if t.name:lower():sub(1, #w) == w then hit, n = t, n + 1 end end
    return n == 1 and hit or nil
  end
  local t = exact(want)                                -- 1. a track's exact name wins (a track called "Sport")
  if t then return lap.trackView(id, t) end
  local last = want:match("(%S+)$")
  if last and last ~= want and c.byId[last] then       -- 2. a track (or the start of one) and a class
    local rest = want:sub(1, #want - #last):gsub("%s+$", "")
    t = exact(rest) or prefix(rest)
    if t then return lap.boardView(id, t, last) end
  end
  if c.byId[want] then                                 -- 3. a class on every track
    for _, tt in ipairs(tracks) do
      local out = lap.topText(lap.cranked(tt.id, want), 3)
      say(id, tt.name .. " - " .. lap.clsName(want) .. " board: " .. (#out > 0 and table.concat(out, "   ") or "no times yet"))
    end
    return 1
  end
  t = prefix(want)                                     -- 4. the start of one track's name
  if t then return lap.trackView(id, t) end
  local names = {}
  for _, tt in ipairs(tracks) do names[#names + 1] = tt.name end
  say(id, "No track called " .. arg .. " on this map. Tracks: " .. table.concat(names, ", ") .. ".")
  return 1
end

-- /class: which class the player's car is in (the first car: the lowest vehicle number), and the classes
function lap.classCmd(id)
  if not lap.cls.on then say(id, "Car classes are turned off on this server.") return 1 end
  local vs, low = MP.GetPlayerVehicles(id), nil
  if type(vs) == "table" then
    for vid in pairs(vs) do
      local n = tonumber(vid)
      if n and (low == nil or n < tonumber(low)) then low = vid end
    end
  end
  if low == nil then say(id, "Get in a car first.")
  else
    local cls, model = lap.classOf(vs[low])
    if model == "" then say(id, "Your car is in the Open class - the server can't tell which car it is.")
    else say(id, "Your car (" .. model .. ") is in the " .. lap.clsName(cls) .. " class.") end
  end
  local list = {}
  for i, k in ipairs(lap.cls.list) do
    if i > 12 then break end
    list[#list + 1] = k.id .. " (" .. k.name .. ")"
  end
  say(id, "Classes: " .. table.concat(list, ", "))
  return 1
end

local function lapsCmd(id, arg)
  if not lap.on then say(id, "Lap times are turned off on this server.") return 1 end
  local tracks = activeTracks()
  if #tracks == 0 then say(id, "There are no tracks on this map yet.") return 1 end
  arg = tostring(arg or "")
  if arg ~= "" and not lap.cls.on then say(id, "Car classes are turned off on this server - /laps shows all cars.") arg = "" end
  if arg ~= "" then return lap.lapsArg(id, arg, tracks) end
  for _, t in ipairs(tracks) do
    local out = {}
    for i, r in ipairs(ranked(t.id)) do
      if i > 3 then break end
      out[#out + 1] = i .. ") " .. r.name .. " " .. fmtLap(r.ms)
    end
    say(id, t.name .. ": " .. (#out > 0 and table.concat(out, "   ") or "no times yet"))
  end
  if lap.cls.on then
    local ids = {}
    for _, k in ipairs(lap.cls.list) do ids[#ids + 1] = k.id end
    say(id, "Classes: " .. table.concat(ids, ", ") .. ". Type /laps <track> <class>, or /class to see your car's class.")
  end
  return 1
end

-- A command wants the dashboard's newest tracks and times, so it doesn't wait for the 10-second look. But not a
-- new read of every file for every command: at most one forced read every 2 seconds, however many are typed
-- (a script sending /laps in a loop would otherwise hold up lap timing and the games for everyone).
function lap.fresh(now)
  if math.abs(now - (lap.forced or -1000)) >= 2 then lap.forced, lap.read = now, -1000 end
  readLapCfg(now)
end

local chatBeforeLaps = esOnChat
function esOnChat(id, name, message)
  local cmd, arg = tostring(message or ""):match("^%s*/(%a+)%s*(.-)%s*$")
  cmd = cmd and cmd:lower()
  if cmd == "track" or cmd == "tracks" then lap.fresh(os.time()) return trackCmd(id, tostring(name or ""), arg) end
  if cmd == "laps" then lap.fresh(os.time()) return lapsCmd(id, arg) end
  if cmd == "class" or cmd == "classes" then lap.fresh(os.time()) return lap.classCmd(id) end
  return chatBeforeLaps(id, name, message)
end

local leftBeforeLaps = esMsgLeft
function esMsgLeft(id)
  leftBeforeLaps(id)
  lapDraft[id] = nil
  lap.cls.guestSaid[id] = nil
end

readLapCfg(os.time())

-- ---------------------------------------------------------------------------
-- Games: races, cops and robbers, speed traps, badges, seasons and the dashboard's live map.
-- Everything shares one look at where the cars are, four times a second, and only while a
-- game needs it. Times come from each car's own game clock, like lap times.
--   games.txt       written by the dashboard: which games are on and their rules (key=value)
--   traps.tsv       speed traps: id <TAB> name <TAB> map <TAB> x,y,z
--   trapspeeds.tsv  each player's best speed per trap: trap id <TAB> name <TAB> km/h <TAB> car <TAB> unix time
--   gamestats.tsv   all-time counts: name <TAB> laps <TAB> races <TAB> wins <TAB> busts <TAB> escapes <TAB> cops and robbers games
--   seasonstats.tsv the same counts for this season only
--   badges.tsv      name <TAB> badge id <TAB> unix time
--   season.txt      the season that's running (like 2026-11); seasons.tsv: past winners
--                   season <TAB> lap|trap|wins|busts|escapes <TAB> track or trap <TAB> name <TAB> value
--   livemap.txt     written by the dashboard while someone has the live map open: "until=<unix time>"
--   livemap.json    where every car is, once a second while the live map is open
local G = {
  F = { cfg = DIR .. "games.txt", traps = DIR .. "traps.tsv", speeds = DIR .. "trapspeeds.tsv", stats = DIR .. "gamestats.tsv",
        sstats = DIR .. "seasonstats.tsv", badges = DIR .. "badges.tsv", season = DIR .. "season.txt", seasons = DIR .. "seasons.tsv",
        mapwant = DIR .. "livemap.txt", map = DIR .. "livemap.json" },
  cfg = {}, cfgRead = -1000, ticks = 0, cars = {}, last = {}, race = nil, cnr = nil,
  traps = {}, trapBest = {}, trapLast = {}, stats = {}, sstats = {}, dirty = false, badges = {},
  mapUntil = 0, mapRead = -1000, mapWrote = -1000, lastRace = {},
  BADGES = {
    { "first_lap", "First lap", "set a lap time" },
    { "laps_25", "Lap regular", "drive 25 timed laps" },
    { "record", "Record breaker", "set a track record" },
    { "race_win", "Race winner", "win a race against other players" },
    { "race_5", "Champion", "win 5 races" },
    { "sheriff", "Sheriff", "bust 5 robbers" },
    { "getaway", "Getaway driver", "stay free as a robber until the time runs out" },
    { "speed_demon", "Speed demon", "set a speed trap record" },
    { "flat_out", "Flat out", "drive 200 km/h" },
    { "km_100", "100 km club", "drive 100 km" },
    { "km_1000", "Road tripper", "drive 1000 km" },
    { "night_owl", "Night owl", "drive between 2 and 5 in the morning" },
    { "season_champ", "Season champion", "win a season leaderboard" },
  },
  COUNTS = { "laps", "races", "wins", "busts", "escapes", "cnr" },
  DIRS = { "north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west" },
  CNR_SLOW = 20,        -- a robber going slower than this (km/h) next to a cop is being stopped
  JOIN_SECONDS = 30,
}

function G.pname(pid) return U.clean(MP.GetPlayerName(pid) or "", "") end

-- ------------------------------------------------------------------ shared by every game
-- This file's main part is at Lua's limit of 200 local variables: nothing new may be a top-level
-- "local". New state and functions hang on G; a handler that a later section wraps is kept in G.prev.
G.prev = {}
G.onResult, G.onBadge = {}, {}          -- listeners: fn(res) when a game ends, fn(name, badge id) for a new badge
G.GRID_M = 150                          -- further than this from the start line at GO: the race doesn't count for that driver
G.CLOCK_MIN = 0.75                      -- a car's clock that ran slower than this share of real time doesn't count either

-- Guests: per connection when BeamMP can tell, else the flag kept per name at login.
function G.isGuest(pid)
  if pid == nil then return false end
  if type(MP.IsPlayerGuest) == "function" then
    local ok, g = pcall(MP.IsPlayerGuest, pid)
    if ok and type(g) == "boolean" then return g end
  end
  return guestName[G.pname(pid):lower()] and true or false
end

-- the connected player's id for a lower-case name, or nil
function G.pidOf(lname)
  if type(lname) ~= "string" or lname == "" then return nil end
  for pid in pairs(players()) do
    if G.pname(pid):lower() == lname then return pid end
  end
end

function G.guestNow(lname)
  local pid = G.pidOf(lname)
  if pid ~= nil then return G.isGuest(pid) end
  return guestName[lname] and true or false
end

-- ------------------------------------------------------------------ props and trailers per player (1.24.0)
-- Prop and trailer rules (Config -> Vehicle rules, vehicles.txt maxprops/maxtrailers/kind). The server can't see
-- what a trailer is hooked to: it counts what each player has spawned. Never removes a car that is already out;
-- a refused swap is deleted by BeamMP itself (as for every refused edit), and the player is told. Wraps the
-- vehicle rules (vehCheck) and the lap-class edit layer; the credits lock and the guards stay outside it.
-- Only the model names the server reads for certain (U.car) are trusted; nothing from the helper mod.
G.vlim = { cars = {}, said = {}, MAX = 200 }   -- cars[pid][tostring(vid)] = { prop = true } / { trailer = true } / {}
function G.vlim.on() return veh.on and (veh.maxprops > 0 or veh.maxtrail > 0) end
-- the kinds of the models a packet names (every one, see U.car): a prop and a trailer in one packet count as both
function G.vlim.kinds(models)
  local k = {}
  for _, m in ipairs(models) do
    local what = veh.kind[tostring(m):lower()]
    if what then k[what] = true end
  end
  return k
end
function G.vlim.forget(pid, vid)
  local mem = G.vlim.cars[pid]
  if mem then mem[tostring(vid)] = nil end
end
-- props, trailers this player has out, not counting vehicle vid. Only what BeamMP still lists counts.
function G.vlim.count(pid, vid)
  local props, trailers = 0, 0
  local mem = G.vlim.cars[pid] or {}
  G.vlim.cars[pid] = mem
  local ok, vs = pcall(MP.GetPlayerVehicles, pid)
  if ok and vs == nil then vs = {} end              -- BeamMP returns nil for a player with no vehicles
  if ok and type(vs) == "table" then
    for key in pairs(mem) do                         -- forget the vids BeamMP no longer lists
      if vs[tonumber(key)] == nil and vs[key] == nil then mem[key] = nil end
    end
  else                                               -- the call failed: count what is remembered
    vs = {}
    for key in pairs(mem) do vs[key] = false end
  end
  local skip = tostring(vid)
  for v, raw in pairs(vs) do
    local key = tostring(v)
    if key ~= skip then
      local k = mem[key]
      if not k then                                  -- out before the plugin started or while the limits were off
        k = {}
        if type(raw) == "string" then
          local ms, sure = U.car(raw)
          if sure then k = G.vlim.kinds(ms) end
        end
        mem[key] = k                                 -- each vehicle's data text is read once
      end
      if k.prop then props = props + 1 end
      if k.trailer then trailers = trailers + 1 end
    end
  end
  return props, trailers
end
-- nil, or 1 after telling the player
function G.vlim.check(pid, vid, data, spawning)
  readVeh(os.time())
  if not G.vlim.on() then return nil end
  local name = MP.GetPlayerName(pid)
  if veh.exempt and name and isAdmin(tostring(name):lower()) then return nil end
  local ms, sure = U.car(data)
  if not sure or #ms == 0 then return nil end     -- vehCheck refuses unreadable ones; an edit naming no car changes nothing
  for _, m in ipairs(ms) do                        -- vehCheck answers with the block or "only these cars" reason
    local key = m:lower()
    if veh.block[key] or (veh.only and not veh.allow[key]) then return nil end
  end
  local k = G.vlim.kinds(ms)
  if not (k.prop or k.trailer) then return nil end
  local props, trailers = G.vlim.count(pid, vid)
  local what
  if k.prop and veh.maxprops > 0 and props >= veh.maxprops then
    what = "prop"
    if veh.maxprops == 1 then
      say(pid, "This server allows 1 prop per player, and you already have one. Delete it first.")
    else
      say(pid, string.format("This server allows %d props per player, and you have that many. Delete one first.", veh.maxprops))
    end
  elseif k.trailer and veh.maxtrail > 0 and trailers >= veh.maxtrail then
    what = "trailer"
    if veh.maxtrail == 1 then
      say(pid, "This server allows 1 trailer per player, and you already have one. Delete it first.")
    else
      say(pid, string.format("This server allows %d trailers per player, and you have that many. Delete one first.", veh.maxtrail))
    end
  end
  if not what then return nil end
  if not spawning then                             -- BeamMP deletes a vehicle whose edit was refused, with no event
    say(pid, "That change wasn't allowed, so the server removed this vehicle.")
    G.vlim.forget(pid, vid)
  end
  local t = os.time()
  if G.vlim.said[pid] == nil or t - G.vlim.said[pid] >= 30 then
    G.vlim.said[pid] = t
    local jbm = ms[#ms]
    for _, m in ipairs(ms) do if veh.kind[m:lower()] == what then jbm = m break end end
    local why = what == "prop" and "the prop limit is reached" or "the trailer limit is reached"
    event("vehblock", string.format(',"name":"%s","jbm":"%s","why":"%s"', jsonEscape(name), jsonEscape(jbm), why))
  end
  return 1
end
-- after an accepted spawn or edit: what the vehicle is now. Keeps nothing while the limits are unused.
function G.vlim.remember(pid, vid, data, spawning)
  if not G.vlim.on() then G.vlim.forget(pid, vid) return end
  local ms, sure = U.car(data)
  if not spawning and not (sure and #ms > 0) then return end   -- a paint edit: the vehicle is what it was
  local mem, key = G.vlim.cars[pid] or {}, tostring(vid)
  if mem[key] == nil then
    local n = 0
    for _ in pairs(mem) do n = n + 1 end
    if n >= G.vlim.MAX then mem = {} end
  end
  G.vlim.cars[pid] = mem
  mem[key] = sure and G.vlim.kinds(ms) or {}
end
function G.vlim.guard(pid, vid, data, spawning)  -- an error in the limits never blocks a spawn
  local ok, r = pcall(G.vlim.check, pid, vid, data, spawning)
  if not ok then print("EasyServerStats: the prop and trailer limits failed: " .. tostring(r)) return nil end
  return r
end
G.prev.vlimSpawn, G.prev.vlimEdited = esVehSpawn, esVehEdited
G.prev.vlimDeleted, G.prev.vlimLeft = esOnDeleted, esMsgLeft
function esVehSpawn(pid, vid, data)
  if G.vlim.guard(pid, vid, data, true) == 1 then return 1 end
  local out = G.prev.vlimSpawn(pid, vid, data)
  if out ~= 1 then pcall(G.vlim.remember, pid, vid, data, true) end
  return out
end
function esVehEdited(pid, vid, data)
  if G.vlim.guard(pid, vid, data, false) == 1 then return 1 end
  local out = G.prev.vlimEdited(pid, vid, data)
  if out == 1 then pcall(G.vlim.forget, pid, vid)  -- refused further in: BeamMP deletes the vehicle
  else pcall(G.vlim.remember, pid, vid, data, false) end
  return out
end
function esOnDeleted(pid, vid, ...)
  local r = G.prev.vlimDeleted(pid, vid, ...)
  pcall(G.vlim.forget, pid, vid)
  return r
end
function esMsgLeft(id)
  G.prev.vlimLeft(id)
  G.vlim.cars[id], G.vlim.said[id] = nil, nil
end

-- Every game ends in one place and tells its result here, once. Championship points and credits
-- listen; a listener that fails doesn't stop the others or the game.
--   kind     "race", "cnr", "tag", "derby", "koth" or "hide"
--   what     the track's name, or ""
--   byAdmin  the player who started it was an admin at that moment
--   secs     seconds played on the server's clock (race: since GO; others: since the head start ended)
--   players  the names of everyone who took part
--   groups   finishing order, best first; names in one inner list are tied (race, derby, koth; else nil)
--   zero     took part, no place: didn't finish, left, or flagged
--   flags    race only: lower-case name -> "far", "fast" or "clock"
--   winners  names; cnr also has busts = { { cop =, robber = }, ... } and escaped = { name, ... }
--   tag      the championship this game was started for (G.champTag), or nil when it doesn't count
function G.emit(res)
  res.what, res.secs, res.byAdmin = res.what or "", res.secs or 0, res.byAdmin and true or false
  res.players, res.zero, res.winners, res.flags = res.players or {}, res.zero or {}, res.winners or {}, res.flags or {}
  for _, fn in ipairs(G.onResult) do
    local ok, err = pcall(fn, res)
    if not ok then print("EasyServerStats: a game result listener failed: " .. tostring(err)) end
  end
end

-- is anything on that gives points or credits for a game?
function G.scoring()
  if G.cfg.champ then return true end
  return (G.eco and G.eco.on()) and true or false
end

function G.readCfg(now)
  if now - G.cfgRead < 10 then return end
  G.cfgRead = now
  local c = { race = true, race_who = "everyone", cnr = true, cnr_who = "everyone", cnr_minutes = 10, cnr_catch = 10,
              cnr_hold = 3, cnr_busted = "out", traps = true, badges = true, seasons = false,
              champ = false, champ_points = "f1", champ_name = "", drift = false,
              -- a games.txt from before tournaments has none of these: a league that every race with 2 drivers counts for
              champ_id = "", champ_format = "league", champ_total = 0, champ_games = { race = true }, champ_min = 2,
              champ_count = "all", champ_guests = true, champ_state = "running", champ_finish = 0 }
  local text = lap.capped(G.F.cfg, lap.CAP.cfg)
  if text then
    for line in text:gmatch("[^\n]+") do
      local k, v = line:match("^([%w_]+)=(.-)%s*$")
      if k == "race" or k == "cnr" or k == "traps" or k == "badges" or k == "seasons" or k == "drift" then c[k] = v == "on"
      elseif k == "race_who" or k == "cnr_who" then c[k] = v == "admins" and "admins" or "everyone"
      elseif k == "cnr_busted" then c[k] = v == "cop" and "cop" or "out"
      elseif k == "champ" then c.champ = v == "on"
      elseif k == "champ_points" then c[k] = v == "simple" and "simple" or "f1"
      elseif k == "champ_name" then c[k] = v:gsub("%c", ""):sub(1, 60)
      elseif k == "champ_id" then c[k] = (v:match("^%x+$") and #v >= 8 and #v <= 12) and v:lower() or ""
      elseif k == "champ_format" then c[k] = v == "cup" and "cup" or "league"
      elseif k == "champ_total" then
        local n = math.floor(math.max(0, math.min(20, tonumber(v) or 0)))
        c[k] = n >= 2 and n or 0
      elseif k == "champ_games" then
        local set = {}
        for w in v:gmatch("[%a]+") do if w == "race" or w == "derby" or w == "koth" then set[w] = true end end
        c[k] = next(set) and set or { race = true }
      elseif k == "champ_min" then c[k] = math.floor(math.max(2, math.min(8, tonumber(v) or 2)))
      elseif k == "champ_count" then c[k] = v == "admins" and "admins" or "all"
      elseif k == "champ_guests" then c[k] = v ~= "off"
      elseif k == "champ_state" then c[k] = v == "signup" and "signup" or "running"
      elseif k == "champ_finish" then c[k] = math.floor(math.max(0, math.min(1e11, tonumber(v) or 0)))
      elseif k == "cnr_minutes" then c[k] = math.max(3, math.min(60, math.floor(tonumber(v) or 10)))
      elseif k == "cnr_catch" then c[k] = math.max(4, math.min(30, tonumber(v) or 10))
      elseif k == "cnr_hold" then c[k] = math.max(1, math.min(10, tonumber(v) or 3)) end
    end
  end
  if c.champ_format ~= "cup" then c.champ_state = "running" end   -- only a tournament has a sign-up; a league always scores
  G.cfg = c
  G.readTraps()
end

-- the settings as they are in the file right now, for a decision that mustn't be made on a 10-second-old copy
function G.cfgNow()
  G.cfgRead = -1000
  G.readCfg(os.time())
end

-- ------------------------------------------------------------------ counts and badges
function G.readStats(file)
  local out = {}
  local text = lap.capped(file, lap.CAP.rows)
  if not text then return out end
  for line in text:gmatch("[^\n]+") do
    local p = {}
    for x in (line .. "\t"):gmatch("([^\t]*)\t") do p[#p + 1] = x end
    if p[1] and p[1] ~= "" then
      local r = { name = p[1] }
      for i, k in ipairs(G.COUNTS) do r[k] = tonumber(p[i + 1]) or 0 end
      out[p[1]:lower()] = r
    end
  end
  return out
end

function G.writeStats(file, tbl)
  local f = io.open(file .. ".tmp", "w")
  if not f then return end
  for _, r in pairs(tbl) do
    local row = { r.name }
    for _, k in ipairs(G.COUNTS) do row[#row + 1] = tostring(math.floor(r[k] or 0)) end
    f:write(U.rows(table.concat(row, "\t") .. "\n"))
  end
  f:close()
  os.remove(file)
  os.rename(file .. ".tmp", file)
end

function G.saveStats()
  if not G.dirty then return end
  G.dirty = false
  G.writeStats(G.F.stats, G.stats)
  G.writeStats(G.F.sstats, G.sstats)
end

function G.bump(name, key, n)
  if name == "" then return end
  for _, tbl in ipairs({ G.stats, G.sstats }) do
    local r = tbl[name:lower()] or { name = name }
    for _, k in ipairs(G.COUNTS) do r[k] = r[k] or 0 end
    r.name = name
    r[key] = r[key] + (n or 1)
    tbl[name:lower()] = r
  end
  G.dirty = true
  G.checkBadges(name)
end

function G.readBadges()
  G.badges = {}
  local text = lap.capped(G.F.badges, lap.CAP.rows)
  if not text then return end
  for line in text:gmatch("[^\n]+") do
    local name, id, t = line:match("^([^\t]+)\t([%w_]+)\t(%d+)$")
    if name then
      G.badges[name:lower()] = G.badges[name:lower()] or {}
      G.badges[name:lower()][id] = tonumber(t)
    end
  end
end

function G.badge(id)
  for _, b in ipairs(G.BADGES) do if b[1] == id then return b end end
end

function G.give(name, id)
  if not G.cfg.badges or name == "" then return end
  local mine = G.badges[name:lower()] or {}
  if mine[id] then return end
  local b = G.badge(id)
  if not b then return end
  mine[id] = os.time()
  G.badges[name:lower()] = mine
  local f = io.open(G.F.badges, "a")
  if f then f:write(U.rows(string.format("%s\t%s\t%d\n", name, id, os.time()))) f:close() end
  say(-1, name .. " earned a badge: " .. b[2] .. " (" .. b[3] .. ")")
  event("badge", string.format(',"name":"%s","badge":"%s","title":"%s"', jsonEscape(name), id, jsonEscape(b[2])))
  for _, fn in ipairs(G.onBadge) do
    local ok, err = pcall(fn, name, id)
    if not ok then print("EasyServerStats: a badge listener failed: " .. tostring(err)) end
  end
end

function G.checkBadges(name)
  if not G.cfg.badges then return end
  local c = G.stats[name:lower()]
  if c then
    if c.laps >= 1 then G.give(name, "first_lap") end
    if c.laps >= 25 then G.give(name, "laps_25") end
    if c.wins >= 1 then G.give(name, "race_win") end
    if c.wins >= 5 then G.give(name, "race_5") end
    if c.busts >= 5 then G.give(name, "sheriff") end
    if c.escapes >= 1 then G.give(name, "getaway") end
  end
  local r = stats[name]               -- the /top records: top speed and distance
  if r then
    if r.speed >= 200 then G.give(name, "flat_out") end
    if r.dist >= 100 then G.give(name, "km_100") end
    if r.dist >= 1000 then G.give(name, "km_1000") end
  end
end

lap.onLap = function(name, record)
  G.bump(name, "laps")
  if record then G.give(name, "record") end
end

-- lap classes: what the lap section needs from G (G.eco.models is defined later; it is looked up when called)
lap.models = function(data) return G.eco.models(data) end
lap.isGuest = function(pid) return G.isGuest(pid) end

-- ------------------------------------------------------------------ where the cars are
function G.sample()
  local cars, keep = {}, {}
  for pid, _ in pairs(players()) do
    local vs = MP.GetPlayerVehicles(pid)
    if type(vs) == "table" then
      for vid, _ in pairs(vs) do
        local raw = MP.GetPositionRaw(pid, vid)
        local px, py, pz = vec3(type(raw) == "table" and raw.pos)
        local tim = type(raw) == "table" and carClock(raw.tim)
        if px and tim then
          local key = pid .. ":" .. vid
          local c = { pid = pid, vid = vid, key = key, x = px, y = py, z = pz, tim = tim }
          -- the driver's ping (ms) for the high-ping kick: only a real number of seconds under 5 (a value of 5 or
          -- more, a negative one, not-a-number or infinity gives none: both checks are false for not-a-number)
          local rp = tonumber(raw.ping)
          if rp and rp >= 0 and rp < 5 then c.ping = rp * 1000 end
          local old = G.last[key]
          local vx, vy, vz = vec3(raw.vel)
          if vx then
            c.kmh = math.sqrt(vx ^ 2 + vy ^ 2 + vz ^ 2) * 3.6
            -- moving (over 1 m/s by the packet's own three-number "vel"): only these cars are judged by the high-ping
            -- kick, because the ping holds one frame time and a standing, tabbed-out game can run very slowly
            if raw.vel[3] ~= nil and vx ^ 2 + vy ^ 2 + vz ^ 2 > 1 then c.moving = true end
          elseif old and tim > old.tim then
            c.kmh = math.sqrt((c.x - old.x) ^ 2 + (c.y - old.y) ^ 2 + (c.z - old.z) ^ 2) / (tim - old.tim) * 3.6
          else
            c.kmh = 0
          end
          -- the step since the last look counts for lines and traps only if it's a real drive,
          -- not a reset, a teleport or a long gap
          if old and tim >= old.tim and tim - old.tim <= 5 and (c.x - old.x) ^ 2 + (c.y - old.y) ^ 2 <= 400 ^ 2 then c.from = old end
          cars[#cars + 1] = c
          keep[key] = { x = c.x, y = c.y, z = c.z, tim = tim }
        end
      end
    end
  end
  G.last, G.cars = keep, cars
  return cars
end

function G.carOf(pid, vid)
  for _, c in ipairs(G.cars) do
    if c.pid == pid and (vid == nil or c.vid == vid) then return c end
  end
end

function G.dist(a, b) return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2 + (a.z - b.z) ^ 2) end

function G.compass(from, to)
  local ang = math.deg(math.atan(to.x - from.x, to.y - from.y)) % 360
  return G.DIRS[math.floor((ang + 22.5) / 45) % 8 + 1]
end

-- Did the car pass a point between the last look and now? Returns the time it did.
function G.passed(c, pt, r)
  if not c.from then return nil end
  local u = crossed({ c.from.x, c.from.y, c.from.z }, { c.x, c.y, c.z }, pt, r)
  if u then return c.from.tim + u * (c.tim - c.from.tim) end
end

function G.inGame(pid)
  local r, k = G.race, G.cnr
  if r and r.state ~= "join" and r.ent[pid] and not r.ent[pid].done then return "a race" end
  if k and k.role and (k.role[pid] == "cop" or k.role[pid] == "robber") then return "cops and robbers" end
end

function G.may(pid, who)
  return who ~= "admins" or isAdmin(G.pname(pid):lower())
end

function G.findTrack(q)
  q = (q or ""):lower()
  if q == "" then return nil end
  local list = activeTracks()
  for _, t in ipairs(list) do if t.name:lower() == q then return t end end
  for _, t in ipairs(list) do if t.name:lower():sub(1, #q) == q then return t end end
  for _, t in ipairs(list) do if t.name:lower():find(q, 1, true) then return t end end
end

-- ------------------------------------------------------------------ races
-- /race <track> [laps]: everyone who types /race join in the next 30 seconds races. A 5-second
-- countdown, then the checkpoints in order, lap after lap. Positions come from each car's time.
function G.raceCmd(id, name, arg)
  local sub, rest = arg:match("^(%S*)%s*(.-)$")
  local low = (sub or ""):lower()
  local r = G.race
  if not G.cfg.race then say(id, "Races are turned off on this server.") return 1 end
  if low == "" or low == "help" then
    if r then
      local n = 0
      for _ in pairs(r.ent) do n = n + 1 end
      say(id, string.format("Race on %s, %d lap%s, %d driver%s. %s", r.track.name, r.laps, r.laps == 1 and "" or "s", n, n == 1 and "" or "s",
        r.state == "join" and "Type /race join to take part." or "It's already started."))
    else
      local names = {}
      for _, t in ipairs(activeTracks()) do names[#names + 1] = t.name end
      say(id, "Start a race: /race <track> [laps]. " .. (#names > 0 and ("Tracks here: " .. table.concat(names, ", ") .. ".") or "There are no tracks on this map yet - an admin makes one with /track new."))
      say(id, "Also: /race join, /race leave, /race cancel, /race top")
    end
    return 1
  end
  if low == "top" then
    local list = {}
    for _, s in pairs(G.sstats) do if s.wins > 0 then list[#list + 1] = s end end
    table.sort(list, function(a, b) return a.wins > b.wins end)
    local out = {}
    for i = 1, math.min(5, #list) do out[#out + 1] = i .. ") " .. list[i].name .. " " .. list[i].wins end
    say(id, "Race wins this season: " .. (#out > 0 and table.concat(out, "   ") or "none yet"))
    return 1
  end
  if low == "join" then
    if not r then say(id, "No race is starting. Start one: /race <track>") return 1 end
    if r.state ~= "join" then say(id, "This race has already started - wait for the next one.") return 1 end
    if G.cnr and G.cnr.role and G.cnr.role[id] then say(id, "You're playing cops and robbers - one game at a time.") return 1 end
    if r.ent[id] then say(id, "You're already in.") return 1 end
    if G.rp.noRound(id) then return 1 end
    r.ent[id] = { name = name, idx = 2, lap = 0 }
    say(-1, name .. " joined the race on " .. r.track.name .. ".")
    G.toStart(id, r)
    return 1
  end
  if low == "leave" then
    if r and r.ent[id] then
      -- leaving after GO is "didn't finish", the same as disconnecting
      if r.state == "on" and not r.ent[id].done then r.gone = r.gone or {} r.gone[#r.gone + 1] = r.ent[id].name end
      r.ent[id] = nil
      say(id, "You left the race.")
    else
      say(id, "You're not in a race.")
    end
    return 1
  end
  if low == "cancel" or low == "stop" then
    if not r then say(id, "No race is running.") return 1 end
    if r.by ~= id and not isAdmin(name:lower()) then
      -- by = nil: a planned event started it (G.ev.start), so there is no player to name
      if r.by == nil then say(id, "Only an admin can cancel an event race.")
      else say(id, "Only " .. r.byName .. " or an admin can cancel this race.") end
      return 1
    end
    G.race = nil
    say(-1, "The race on " .. r.track.name .. " was cancelled by " .. name .. ".")
    return 1
  end
  -- start one
  if r then say(id, "A race on " .. r.track.name .. " is already on. Type /race join" .. (r.state == "join" and "" or " for the next one later") .. ".") return 1 end
  if G.cnr then say(id, "Cops and robbers is on - start the race when it's over.") return 1 end
  if not G.may(id, G.cfg.race_who) then say(id, "Only admins can start races on this server.") return 1 end
  local tq, lq = arg:match("^(.-)%s+(%d+)$")
  local t = (tq and G.findTrack(tq)) or G.findTrack(arg)
  if not t then say(id, "There's no track called " .. arg .. " on this map. /race lists the tracks.") return 1 end
  if not (tq and G.findTrack(tq) == t) then lq = nil end
  -- no number: 3 laps. Anything but a whole number from 1 to 20: said, and no race starts (a sprint is always 1)
  local laps = 3
  if lq then laps = U.num(lq, 1, 20) end
  if not laps then say(id, "Use /race <track> and the laps, from 1 to 20.") return 1 end
  if t.kind == "sprint" then laps = 1 end
  local now = os.time()
  if G.lastRace[id] and now - G.lastRace[id] < 60 then say(id, "Wait a minute before starting another race.") return 1 end
  if G.rp.noRound(id) then return 1 end
  G.lastRace[id] = now
  G.race = { track = t, laps = laps, by = id, byName = name, byAdmin = isAdmin(name:lower()) and true or false, state = "join",
             untilT = now + G.JOIN_SECONDS, ent = {} }
  G.race.ent[id] = { name = name, idx = 2, lap = 0 }
  say(-1, string.format("%s started a race on %s, %d lap%s! Type /race join in the next %d seconds and drive to the start line.",
    name, t.name, laps, laps == 1 and "" or "s", G.JOIN_SECONDS))
  G.toStart(id, G.race)
  return 1
end

function G.toStart(pid, r)
  local c = carPos(pid)
  if not c then say(pid, "Get in a car and drive to the start line of " .. r.track.name .. ".") return end
  local s = r.track.pts[1]
  local d = math.sqrt((c[1] - s[1]) ^ 2 + (c[2] - s[2]) ^ 2)
  if d > 150 then say(pid, string.format("The start line of %s is %d m %s of you.", r.track.name, math.floor(d),
    G.compass({ x = c[1], y = c[2] }, { x = s[1], y = s[2] }))) end
end

function G.racePos(r, pid)
  local me, n = r.ent[pid], 1
  for p, e in pairs(r.ent) do
    if p ~= pid and e.start then
      if e.done and not me.done then n = n + 1
      elseif e.done and me.done and e.ms < me.ms then n = n + 1
      elseif not e.done and not me.done and (e.lap > me.lap or (e.lap == me.lap and (e.idx > me.idx or (e.idx == me.idx and (e.at or 0) < (me.at or 0))))) then n = n + 1 end
    end
  end
  return n
end

function G.raceTick(now)
  local r = G.race
  if not r then return end
  if r.state == "join" then
    if now < r.untilT then return end
    local n = 0
    for _ in pairs(r.ent) do n = n + 1 end
    if n == 0 then G.race = nil say(-1, "Nobody joined the race on " .. r.track.name .. ".") return end
    r.state, r.count, r.nextT = "countdown", 5, now
    say(-1, "Race on " .. r.track.name .. " starts in 5 seconds!")
    return
  end
  if r.state == "countdown" then
    if now < r.nextT then return end
    if r.count > 0 then say(-1, tostring(r.count)) r.count, r.nextT = r.count - 1, now + 1 return end
    r.state, r.goT, r.started = "on", now, 0
    for pid, e in pairs(r.ent) do
      local c = G.carOf(pid)
      if c then
        e.vid, e.start, e.at = c.vid, c.tim, c.tim r.started = r.started + 1
        local s = r.track.pts[1]
        if not ((c.x - s[1]) ^ 2 + (c.y - s[2]) ^ 2 <= G.GRID_M ^ 2) then
          e.far = true                   -- a head start: raced and shown as usual, but it gives no points or credits
          if G.scoring() then say(pid, "You are too far from the start line - this race won't count for you.") end
        end
      else r.ent[pid] = nil say(pid, "You weren't in a car at the start, so you're out of this race.") end
    end
    if r.started == 0 then G.race = nil say(-1, "Nobody was in a car - race cancelled.") return end
    r.champ = G.champTag("race", r.byAdmin, r.started)   -- decided now: does this race count for the championship?
    say(-1, "GO!")
    return
  end
  -- racing
  local t, rad = r.track, lap.radius
  local fins = {}                        -- finished in this look: places go by time, not by who was checked first
  for pid, e in pairs(r.ent) do
    if not e.done then
      local c = G.carOf(pid, e.vid)
      local target = t.pts[e.idx] or t.pts[1]
      local at = c and G.passed(c, target, rad)
      if at then
        e.at = at
        local last = (t.kind == "loop" and e.idx > #t.pts) or (t.kind == "sprint" and e.idx == #t.pts)
        if last then
          e.lap = e.lap + 1
          if e.lap >= r.laps then
            e.done, e.ms, e.finT = true, math.floor((at - e.start) * 1000 + 0.5), now
            fins[#fins + 1] = e
          else
            e.idx = 2
            say(pid, string.format("Lap %d/%d - P%d", e.lap + 1, r.laps, G.racePos(r, pid)))
          end
        else
          e.idx = e.idx + 1
        end
      end
    end
  end
  table.sort(fins, function(a, b) return a.ms < b.ms end)
  for _, e in ipairs(fins) do
    r.finished = (r.finished or 0) + 1
    e.pos = r.finished
    r.firstT = r.firstT or now
    say(-1, string.format("%s finishes P%d in %s", e.name, r.finished, fmtLap(e.ms)))
  end
  local left = 0
  for _, e in pairs(r.ent) do if not e.done then left = left + 1 end end
  if left == 0 or (r.firstT and now - r.firstT >= 120) or now - r.goT >= math.min(3600, r.laps * 600) then G.raceEnd(r) end
end

function G.raceEnd(r)
  G.race = nil
  local fin, dnf = {}, {}
  for _, e in pairs(r.ent) do if e.done then fin[#fin + 1] = e else dnf[#dnf + 1] = e.name end end
  for _, name in ipairs(r.gone or {}) do dnf[#dnf + 1] = name end
  table.sort(fin, function(a, b) return a.ms < b.ms end)
  local parts, json = {}, {}
  for i, e in ipairs(fin) do
    parts[#parts + 1] = i == 1 and (i .. ") " .. e.name .. " " .. fmtLap(e.ms)) or string.format("%d) %s +%.3f", i, e.name, (e.ms - fin[1].ms) / 1000)
    json[#json + 1] = string.format('{"name":"%s","ms":%d,"pos":%d}', jsonEscape(e.name), e.ms, i)
  end
  local starters = #fin + #dnf
  say(-1, "Race results - " .. r.track.name .. ", " .. r.laps .. " lap" .. (r.laps == 1 and "" or "s") .. ": " ..
    (#parts > 0 and table.concat(parts, "   ") or "nobody finished") .. (#dnf > 0 and ("   Didn't finish: " .. table.concat(dnf, ", ")) or ""))
  local dj = {}
  for _, n in ipairs(dnf) do dj[#dj + 1] = '"' .. jsonEscape(n) .. '"' end
  event("race", string.format(',"track":"%s","laps":%d,"results":[%s],"dnf":[%s],"by":"%s"', jsonEscape(r.track.name), r.laps,
    table.concat(json, ","), table.concat(dj, ","), jsonEscape(r.byName)))
  local done = {}
  for pid, e in pairs(r.ent) do
    if e.done then done[pid] = { k = "race", st = "done", track = r.track.name, laps = r.laps, ms = e.ms, pos = e.pos or 0, of = starters,
                                 untilT = os.time() + 8 } end
  end
  G.doneHud = done                       -- finishers keep their result on screen for a few seconds
  for i, e in ipairs(fin) do
    event("racepos", string.format(',"name":"%s","track":"%s","pos":%d,"of":%d,"ms":%d', jsonEscape(e.name), jsonEscape(r.track.name), i, starters, e.ms))
    G.bump(e.name, "races")
    if i == 1 and starters >= 2 then G.bump(e.name, "wins") end
  end
  for _, n in ipairs(dnf) do G.bump(n, "races") end
  G.saveStats()
  -- The one result for whoever gives points or credits. A finisher who started far from the line,
  -- was faster than any car (under 3 s a lap), or whose car's clock ran much slower than the
  -- server's keeps the result above but has no place here.
  local res = { kind = "race", what = r.track.name, byAdmin = r.byAdmin, secs = math.max(0, os.time() - (r.goT or os.time())),
                players = {}, groups = {}, zero = {}, flags = {}, winners = {} }
  local lastMs = nil
  for _, e in ipairs(fin) do
    res.players[#res.players + 1] = e.name
    local real = (e.finT or r.goT or 0) - (r.goT or 0)
    local flag = (e.far and "far") or (e.ms < 3000 * r.laps and "fast") or
      (real >= 20 and e.ms < (real - 2) * 1000 * G.CLOCK_MIN and "clock") or nil
    if flag then
      res.flags[e.name:lower()] = flag
      res.zero[#res.zero + 1] = e.name
    elseif e.ms == lastMs then           -- the same time to the millisecond: a tie
      local g = res.groups[#res.groups]
      g[#g + 1] = e.name
    else
      res.groups[#res.groups + 1] = { e.name }
      lastMs = e.ms
    end
  end
  for _, n in ipairs(dnf) do
    res.players[#res.players + 1] = n
    res.zero[#res.zero + 1] = n
  end
  for _, n in ipairs(res.groups[1] or {}) do res.winners[#res.winners + 1] = n end
  res.tag = r.champ
  G.emit(res)
end

-- ------------------------------------------------------------------ championship
-- While one is on (switched on and named on the dashboard's Games page), games give points by
-- finishing position. A league: everyone can score, and it runs until the owner ends it. A
-- tournament ("cup"): players sign up with /champ join, the owner starts it, and it finishes by
-- itself after a set number of rounds. games.txt says which games count (races, demolition derby,
-- king of the hill), who can make one count, how many players a round needs and whether guests score.
-- champ.tsv:  #rounds <TAB> n
--             #id <TAB> the championship's id from games.txt (written here once it is known)
--             #done <TAB> unix time <TAB> rounds|asked      (only once it is finished)
--             name <TAB> points <TAB> races <TAB> wins <TAB> podiums      (signed up, no round yet: all 0)
-- The dashboard starts a championship by putting a new id in games.txt and emptying this file. The
-- file is read again before every change, and its rows only count when its id is the one in the
-- settings (or it has none yet), so a new championship is never mixed up with the one before it.
G.F.champ = DIR .. "champ.tsv"
G.POINTS = { f1 = { 25, 18, 15, 12, 10, 8, 6, 4, 2, 1 }, simple = { 10, 8, 6, 5, 4, 3, 2, 1 } }
G.CHAMP_ROWS, G.CUP_ROWS = 500, 64      -- the most players in a league's standings, and in a tournament
G.champAt = {}                          -- player id -> when they last signed up or left (10 seconds apart)
G.BADGES[#G.BADGES + 1] = { "champ_win", "Trophy winner", "win a championship or tournament" }

function G.champTitle() return (G.cfg.champ_name or "") ~= "" and G.cfg.champ_name or "Championship" end

-- what a game is marked with when it starts, so its points only go to the championship it was started for
function G.champId() return (G.cfg.champ_id or "") ~= "" and G.cfg.champ_id or "legacy" end

-- the file as it is: rows, rounds played, the id ("" in a file from before 1.19), and when and why it
-- finished (nil while it runs). Every line that starts with # is a header, never a player.
function G.champRead()
  local t, rounds, id, done, why = {}, 0, "", nil, nil
  local f = U.open(G.F.champ)
  if not f then return t, rounds, id, done, why end
  local text = f:read(65536) or ""
  f:close()
  if #text >= 65536 then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a row
  local function num(x)
    x = tonumber(x)
    if not x or x ~= x then return 0 end
    return math.floor(math.max(0, math.min(1e9, x)))
  end
  local seen = {}
  for line in text:gmatch("[^\r\n]+") do
    local p = {}
    for x in (line .. "\t"):gmatch("([^\t]*)\t") do p[#p + 1] = x end
    local k = p[1] or ""
    if k:sub(1, 1) == "#" then
      if k == "#rounds" then rounds = num(p[2])
      elseif k == "#id" then
        local v = p[2] or ""
        id = v == "" and "" or ((v:match("^%x+$") and #v >= 8 and #v <= 12) and v:lower() or "?")   -- "?" is nobody's id
      elseif k == "#done" then done, why = num(p[2]), p[3] == "asked" and "asked" or "rounds" end
    else
      local name = k:gsub("%c", ""):sub(1, 60)
      if name ~= "" and not seen[name:lower()] and #t < G.CHAMP_ROWS then
        seen[name:lower()] = true
        t[#t + 1] = { name = name, pts = num(p[2]), races = num(p[3]), wins = num(p[4]), pod = num(p[5]) }
      end
    end
  end
  return t, rounds, id, done, why
end

function G.champSort(t)
  table.sort(t, function(a, b)
    if a.pts ~= b.pts then return a.pts > b.pts end
    if a.wins ~= b.wins then return a.wins > b.wins end
    if a.pod ~= b.pod then return a.pod > b.pod end
    return a.name:lower() < b.name:lower()
  end)
  return t
end

-- done: the unix time it finished (nil while it runs), why: "rounds" or "asked". True when it was written.
function G.champWrite(rows, rounds, id, done, why)
  G.champSort(rows)
  local f = io.open(G.F.champ .. ".tmp", "w")
  if not f then return false end
  f:write("#rounds\t" .. math.floor(rounds) .. "\n")
  if id and id ~= "" then f:write("#id\t" .. id .. "\n") end
  if done then f:write("#done\t" .. math.floor(done) .. "\t" .. (why == "asked" and "asked" or "rounds") .. "\n") end
  for _, r in ipairs(rows) do f:write(U.rows(table.concat({ r.name, r.pts, r.races, r.wins, r.pod }, "\t") .. "\n")) end
  f:close()
  -- The dashboard reads and changes this file too. Where a rename can replace a file (Linux, Mac) it is
  -- swapped in one step, so there is never a moment without standings; Windows needs the old one gone first.
  if os.rename(G.F.champ .. ".tmp", G.F.champ) then return true end
  os.remove(G.F.champ)
  return os.rename(G.F.champ .. ".tmp", G.F.champ) and true or false
end

-- the standings of the championship that's on now: a file with another championship's id counts as
-- empty, one without an id (from before 1.19, or just emptied by the dashboard) is taken over
function G.champOpen()
  local rows, rounds, id, done, why = G.champRead()
  if id ~= "" and id ~= (G.cfg.champ_id or "") then return {}, 0, nil, nil end
  return rows, rounds, done, why
end

-- A game is starting (kind: "race", "derby" or "koth", with n players): does it count? Decided here,
-- once, and said in the chat. Returns what to mark the game with, or nil when it doesn't count.
function G.champTag(kind, byAdmin, n)
  G.cfgNow()
  local c = G.cfg
  if not c.champ or not c.champ_games[kind] or c.champ_state ~= "running" or c.champ_finish > 0 then return nil end
  if c.champ_count == "admins" and not byAdmin then return nil end
  if n and n < 2 then return nil end     -- driving alone never counted
  local _, rounds, done = G.champOpen()
  if done or (c.champ_total > 0 and rounds >= c.champ_total) then return nil end
  local title = G.champTitle()
  if kind == "race" then
    if c.champ_total > 0 then say(-1, string.format("This race counts for %s - round %d of %d.", title, rounds + 1, c.champ_total))
    else say(-1, "This race counts for " .. title .. ".") end
  else
    if c.champ_total > 0 then say(-1, string.format("This game counts for %s - round %d of %d.", title, rounds + 1, c.champ_total))
    else say(-1, "This game counts for " .. title .. ".") end
  end
  return G.champId()
end

-- A game that counts has ended (G.emit): points by place. Players tied for a place all get the points of
-- the lowest place in the tie, so drawing on purpose never pays. Guests are left out unless the owner
-- lets them score, and so is everyone who didn't sign up for a tournament; the others move up.
function G.champRound(res)
  if not res.tag or type(res.groups) ~= "table" then return end
  G.cfgNow()
  local c = G.cfg
  if not c.champ or c.champ_state ~= "running" or res.tag ~= G.champId() then return end
  local rows, rounds, done = G.champOpen()
  if done or (c.champ_total > 0 and rounds >= c.champ_total) then return end
  local by, seen, cup = {}, {}, c.champ_format == "cup"
  for _, r in ipairs(rows) do by[r.name:lower()] = r end
  local function counts(name)
    if type(name) ~= "string" then return false end
    local l = name:lower()
    if l == "" or l:sub(1, 1) == "#" or seen[l] then return false end   -- a name starting with # would be a header line of the file
    seen[l] = true
    if cup and not by[l] then return false end
    if not c.champ_guests and G.guestNow(l) then return false end
    return true
  end
  local groups, zero, n = {}, {}, 0
  for _, g in ipairs(res.groups) do
    local keep = {}
    for _, name in ipairs(g) do if counts(name) then keep[#keep + 1] = name end end
    if #keep > 0 then groups[#groups + 1] = keep n = n + #keep end
  end
  for _, name in ipairs(res.zero or {}) do if counts(name) then zero[#zero + 1] = name n = n + 1 end end
  if n < c.champ_min then
    say(-1, string.format("Not enough players for championship points - %d needed.", c.champ_min))
    return
  end
  local function row(name)
    local r = by[name:lower()]
    if not r then
      if #rows >= G.CHAMP_ROWS then return nil end
      r = { name = name, pts = 0, races = 0, wins = 0, pod = 0 }
      rows[#rows + 1] = r
      by[name:lower()] = r
    end
    r.races = r.races + 1
    return r
  end
  local scale, got, list, place = G.POINTS[c.champ_points] or G.POINTS.f1, {}, {}, 0
  for _, g in ipairs(groups) do
    local last = place + #g               -- the lowest place in this tie
    local p = scale[last] or 0
    for _, name in ipairs(g) do
      local r = row(name)
      if r then
        r.pts = r.pts + p
        if last == 1 then r.wins = r.wins + 1 end
        if last <= 3 then r.pod = r.pod + 1 end
        if p > 0 then got[#got + 1] = name .. " +" .. p end
        if #list < 20 then list[#list + 1] = { name = name, place = last, pts = p } end
      end
    end
    place = last
  end
  for _, name in ipairs(zero) do          -- took part without a place: a round driven, no points
    if row(name) and #list < 20 then list[#list + 1] = { name = name, place = 0, pts = 0 } end
  end
  if not G.champWrite(rows, rounds + 1, c.champ_id) then return end
  if #got > 0 then say(-1, "Championship points: " .. table.concat(got, ", ") .. ". Leader: " .. rows[1].name .. " " .. rows[1].pts .. ".") end
  local top = {}
  for i = 1, math.min(10, #rows) do top[i] = { name = rows[i].name, pts = rows[i].pts } end
  event("champround", string.format(',"id":"%s","name":"%s","round":%d,"of":%d,"kind":"%s","what":"%s","rows":%s,"top":%s',
    c.champ_id, jsonEscape(c.champ_name), rounds + 1, c.champ_total, jsonEscape(res.kind), jsonEscape(res.what),
    #list > 0 and G.json(list) or "[]", #top > 0 and G.json(top) or "[]"))
  if c.champ_total > 0 and rounds + 1 >= c.champ_total then G.champFinish("rounds") end
end
G.onResult[#G.onResult + 1] = function(res) return G.champRound(res) end

-- The end: after a tournament's last round ("rounds"), or because the owner pressed "End it" on the
-- dashboard ("asked"). The file is marked done first, so nothing scores after this; the dashboard
-- then puts it with the past championships. The trophy badge needs a real contest: at least 2
-- rounds, at least 3 players who played one, and a leader with points.
function G.champFinish(why)
  G.cfgNow()
  local c = G.cfg
  if not c.champ then return end
  local rows, rounds, done = G.champOpen()
  if done or rounds < 1 then return end
  if why == "asked" then
    if c.champ_finish <= 0 then return end
  else
    why = "rounds"
    if c.champ_total <= 0 or rounds < c.champ_total then return end
  end
  if not G.champWrite(rows, rounds, c.champ_id, os.time(), why) then return end
  local title, first, played = G.champTitle(), rows[1], 0
  for _, r in ipairs(rows) do if r.races > 0 then played = played + 1 end end
  local winner = (first and first.pts > 0) and first.name or ""
  local badge = (winner ~= "" and rounds >= 2 and played >= 3 and c.badges) and true or false
  if winner ~= "" then say(-1, string.format("%s wins %s with %d points!", winner, title, first.pts)) end
  local top, all = {}, {}
  for i = 1, math.min(20, #rows) do
    local r = rows[i]
    if i <= 3 then top[#top + 1] = i .. ") " .. r.name .. " " .. r.pts end
    all[#all + 1] = { name = r.name, pts = r.pts, wins = r.wins }
  end
  if #top > 0 then say(-1, title .. " is over. Final: " .. table.concat(top, "   ")) end
  event("champ", string.format(',"id":"%s","name":"%s","format":"%s","rounds":%d,"why":"%s","winner":"%s","badge":%s,"top":%s',
    c.champ_id, jsonEscape(c.champ_name), c.champ_format, rounds, why, jsonEscape(winner), tostring(badge),
    #all > 0 and G.json(all) or "[]"))
  if badge then G.give(winner, "champ_win") end
end

-- every 5 seconds: has the owner asked to end it, or is a tournament's last round already played?
function G.champPoll(now)
  local c = G.cfg
  if not c.champ then return end
  local why = (c.champ_finish > 0 and "asked") or (c.champ_total > 0 and c.champ_state == "running" and "rounds") or nil
  if not why then return end
  local _, rounds, done = G.champOpen()
  if done or rounds < 1 or (why == "rounds" and rounds < c.champ_total) then return end
  G.champFinish(why)
end

-- /champ: the standings. /champ join and /champ leave: while a tournament's sign-up is open.
function G.champCmd(id, name, arg)
  local c = G.cfg
  if not c.champ then say(id, "There's no championship on this server right now.") return 1 end
  local low = (tostring(arg or ""):match("^(%S*)") or ""):lower()
  local title = G.champTitle()
  local signup = c.champ_format == "cup" and c.champ_state == "signup"
  if low == "help" then say(id, "/champ join - sign up for the tournament. /champ - standings.") return 1 end
  if low == "join" or low == "leave" then
    local me = G.pname(id)
    if me == "" or me:sub(1, 1) == "#" then return 1 end
    if not signup then say(id, "Sign-up for " .. title .. " is closed.") return 1 end
    if low == "join" and G.isGuest(id) then say(id, "Guests can't sign up - log in with a BeamMP account.") return 1 end
    local now = os.time()
    if G.champAt[id] and now - G.champAt[id] < 10 then say(id, "Wait a moment before changing this again.") return 1 end
    local rows, rounds, done = G.champOpen()
    if done then say(id, "Sign-up for " .. title .. " is closed.") return 1 end
    local at = nil
    for i, r in ipairs(rows) do if r.name:lower() == me:lower() then at = i end end
    if low == "join" then
      if not at then
        if #rows >= G.CUP_ROWS then say(id, title .. " is full.") return 1 end
        rows[#rows + 1] = { name = me, pts = 0, races = 0, wins = 0, pod = 0 }
        if not G.champWrite(rows, rounds, c.champ_id) then say(id, "Wait a moment before changing this again.") return 1 end
        G.champAt[id] = now
      end
      say(id, "You are in " .. title .. ". Rounds start when the admin begins the tournament.")
    else
      if not at then say(id, "You're not playing.") return 1 end
      table.remove(rows, at)
      if not G.champWrite(rows, rounds, c.champ_id) then say(id, "Wait a moment before changing this again.") return 1 end
      G.champAt[id] = now
      say(id, "You left " .. title .. ".")
    end
    return 1
  end
  local t, rounds = G.champOpen()
  G.champSort(t)
  if #t == 0 then
    if c.champ_format == "league" and c.champ_min == 2 and c.champ_count == "all" and c.champ_games.race then
      say(id, title .. " - no races yet. Every race with 2 or more drivers gives points.")
    else
      say(id, title .. " - no rounds played yet.")
    end
  else
    local top = {}
    for i = 1, math.min(5, #t) do top[#top + 1] = i .. ") " .. t[i].name .. " " .. t[i].pts end
    if c.champ_total > 0 then
      say(id, string.format("%s - round %d of %d: %s", title, rounds, c.champ_total, table.concat(top, "   ")))
    else
      say(id, title .. " after " .. rounds .. " race" .. (rounds == 1 and "" or "s") .. ": " .. table.concat(top, "   "))
    end
    for i, r in ipairs(t) do
      if r.name:lower() == name:lower() and i > 5 then say(id, "You are in place " .. i .. " with " .. r.pts .. " points.") end
    end
  end
  if signup then say(id, "/champ join - sign up for the tournament. /champ - standings.") end
  return 1
end

-- ------------------------------------------------------------------ cops and robbers
-- /cnr start: everyone who types /cnr join in the next 30 seconds plays. About one in three are
-- cops. Robbers get a head start, then cops catch them by staying close (catch distance) while
-- the robber is stopped or crawling, for a few seconds. Robbers still free when the time runs out win.
function G.cnrCmd(id, name, arg)
  local sub, rest = arg:match("^(%S*)%s*(.-)$")
  sub = (sub or ""):lower()
  local k = G.cnr
  if not G.cfg.cnr then say(id, "Cops and robbers is turned off on this server.") return 1 end
  if sub == "" or sub == "help" then
    if k and k.state ~= "join" then
      say(id, string.format("Cops and robbers: %d cop%s, %d robber%s free, %s left.", G.cnrCount("cop"), G.cnrCount("cop") == 1 and "" or "s",
        G.cnrCount("robber"), G.cnrCount("robber") == 1 and "" or "s", fmtLeft(math.max(0, k.endT - os.time()))))
    elseif k then
      say(id, "A game of cops and robbers is starting. Type /cnr join (or /cnr join cop, /cnr join robber).")
    else
      say(id, "Cops and robbers: /cnr start [minutes] starts a game, then everyone types /cnr join. Cops catch robbers by keeping them stopped within " ..
        math.floor(G.cfg.cnr_catch) .. " m for " .. G.cfg.cnr_hold .. " seconds. Also: /cnr leave, /cnr stop, /cnr top")
    end
    return 1
  end
  if sub == "top" then
    local function best(key)
      local list = {}
      for _, s in pairs(G.sstats) do if s[key] > 0 then list[#list + 1] = s end end
      table.sort(list, function(a, b) return a[key] > b[key] end)
      local out = {}
      for i = 1, math.min(3, #list) do out[#out + 1] = i .. ") " .. list[i].name .. " " .. list[i][key] end
      return #out > 0 and table.concat(out, "   ") or "nobody yet"
    end
    say(id, "Most busts this season: " .. best("busts"))
    say(id, "Most escapes this season: " .. best("escapes"))
    return 1
  end
  if sub == "start" then
    if k then say(id, "A game is already on - type /cnr join" .. (k.state == "join" and "" or " for the next one") .. ".") return 1 end
    if G.race then say(id, "A race is on - start cops and robbers when it's over.") return 1 end
    if not G.may(id, G.cfg.cnr_who) then say(id, "Only admins can start cops and robbers on this server.") return 1 end
    if G.rp.noRound(id) then return 1 end
    -- no number: the server's own length. Anything but a whole number from 3 to 60: said, and no game starts
    local mins = G.cfg.cnr_minutes
    if rest ~= "" then mins = U.num(rest:match("^%S+"), 3, 60) end
    if not mins then say(id, "Use /cnr start and the minutes, from 3 to 60.") return 1 end
    G.cnr = { state = "join", by = id, byName = name, byAdmin = isAdmin(name:lower()) and true or false,
              untilT = os.time() + G.JOIN_SECONDS, minutes = mins, join = { [id] = "any" }, names = { [id] = name } }
    say(-1, string.format("%s started cops and robbers (%d minutes)! Type /cnr join in the next %d seconds - add cop or robber if you have a wish.",
      name, mins, G.JOIN_SECONDS))
    return 1
  end
  if sub == "join" then
    if not k then say(id, "No game is starting. Start one: /cnr start") return 1 end
    if k.state ~= "join" then say(id, "This game has already started - wait for the next one.") return 1 end
    if G.race and G.race.ent[id] then say(id, "You're in a race - one game at a time.") return 1 end
    if G.rp.noRound(id) then return 1 end
    local want = rest:lower():match("^cop") and "cop" or rest:lower():match("^rob") and "robber" or "any"
    local was = k.join[id]
    k.join[id], k.names[id] = want, name
    if not was then say(-1, name .. " joined cops and robbers.") else say(id, "Got it.") end
    return 1
  end
  if sub == "leave" then
    if k and k.join[id] then G.cnrDrop(id, "left the game") say(id, "You left cops and robbers.") else say(id, "You're not playing.") end
    return 1
  end
  if sub == "stop" or sub == "cancel" then
    if not k then say(id, "No game is running.") return 1 end
    if k.by ~= id and not isAdmin(name:lower()) then say(id, "Only " .. k.byName .. " or an admin can stop this game.") return 1 end
    G.cnr = nil
    say(-1, "Cops and robbers was stopped by " .. name .. ".")
    return 1
  end
  say(id, "Unknown /cnr command. Type /cnr for help.")
  return 1
end

function G.cnrCount(role)
  local n, k = 0, G.cnr
  if k and k.role then for _, r in pairs(k.role) do if r == role then n = n + 1 end end end
  return n
end

function G.cnrDrop(pid, why)
  local k = G.cnr
  if not k then return end
  k.join[pid] = nil
  if k.role and k.role[pid] then
    local was = k.role[pid]
    k.role[pid] = nil
    if was == "cop" or was == "robber" then say(-1, (k.names[pid] or "A player") .. " " .. why .. ".") end
  end
end

function G.cnrBegin(k, now)
  local list, cops, robbers = {}, {}, {}
  for pid, want in pairs(k.join) do list[#list + 1] = { pid = pid, want = want, r = math.random() } end
  if #list < 2 then G.cnr = nil say(-1, "Cops and robbers needs at least 2 players - game cancelled.") return end
  local nCops = math.max(1, math.floor(#list / 3 + 0.5))
  if nCops >= #list then nCops = #list - 1 end
  -- wishes first: people who asked to be cops, then the ones who didn't mind, robbers last
  local rank = { cop = 0, any = 1, robber = 2 }
  table.sort(list, function(a, b) if rank[a.want] ~= rank[b.want] then return rank[a.want] < rank[b.want] end return a.r < b.r end)
  k.role, k.busts, k.hold, k.warn, k.noCar = {}, {}, {}, {}, {}
  for i, x in ipairs(list) do
    k.role[x.pid] = i <= nCops and "cop" or "robber"
    if i <= nCops then cops[#cops + 1] = k.names[x.pid] else robbers[#robbers + 1] = k.names[x.pid] end
  end
  k.cops, k.robbers = cops, robbers
  k.state, k.headT, k.endT, k.nextRadar, k.startT = "head", now + 30, now + 30 + k.minutes * 60, now + 30, now
  say(-1, "Cops: " .. table.concat(cops, ", ") .. ".  Robbers: " .. table.concat(robbers, ", ") .. ".  Robbers, get away - the cops start in 30 seconds!")
  local catch, hold = math.floor(G.cfg.cnr_catch), G.cfg.cnr_hold
  for pid, role in pairs(k.role) do
    if role == "cop" then
      say(pid, string.format("You're a COP. In 30 seconds, chase the robbers: stay within %d m of one while they're stopped for %d seconds to bust them. You'll get a hint where the nearest robber is every 30 seconds.", catch, hold))
    else
      say(pid, string.format("You're a ROBBER. Stay free for %d minutes. If a cop keeps you stopped (under %d km/h) within %d m for %d seconds, you're busted. Stay in your car!", k.minutes, G.CNR_SLOW, catch, hold))
    end
  end
end

function G.cnrTick(now)
  local k = G.cnr
  if not k then return end
  if k.state == "join" then
    if now >= k.untilT then G.cnrBegin(k, now) end
    return
  end
  if k.state == "head" and now >= k.headT then
    k.state, k.toldLeft = "on", k.endT - now
    say(-1, "Cops, go! " .. fmtLeft(k.endT - now) .. " on the clock.")
  end
  local cfg = G.cfg
  local free = {}
  for pid, role in pairs(k.role) do
    if role == "robber" then
      local c = G.carOf(pid)
      if c then k.noCar[pid] = nil free[#free + 1] = { pid = pid, c = c }
      elseif k.state == "on" then
        if not k.noCar[pid] then
          k.noCar[pid] = now
          say(pid, "Get back in a car within 30 seconds or you're out!")
        elseif now - k.noCar[pid] >= 30 then
          k.role[pid] = "out"
          say(-1, k.names[pid] .. " left their car and is out.")
        end
      end
    end
  end
  local cops = {}
  for pid, role in pairs(k.role) do
    if role == "cop" then local c = G.carOf(pid) if c then cops[#cops + 1] = { pid = pid, c = c } end end
  end
  if k.state == "on" then
    for _, rb in ipairs(free) do
      local holder, near = nil, nil
      for _, cp in ipairs(cops) do
        local d = G.dist(rb.c, cp.c)
        if not near or d < near then near = d end
        if d <= cfg.cnr_catch and rb.c.kmh <= G.CNR_SLOW and (not holder or cp.pid == (k.hold[rb.pid] or {}).cop) then holder = cp end
      end
      if holder then
        local h = k.hold[rb.pid]
        if not h or h.cop ~= holder.pid or rb.c.tim < h.since then
          k.hold[rb.pid] = { cop = holder.pid, since = rb.c.tim }
        elseif rb.c.tim - h.since >= cfg.cnr_hold then
          G.cnrBust(k, holder.pid, rb.pid)
        end
      else
        k.hold[rb.pid] = nil
        if near and near <= 60 and (not k.warn[rb.pid] or now - k.warn[rb.pid] >= 20) then
          k.warn[rb.pid] = now
          say(rb.pid, string.format("A cop is close - %d m!", math.floor(near)))
        end
      end
    end
    if G.cnr and now >= k.nextRadar then
      k.nextRadar = now + 30
      for _, cp in ipairs(cops) do
        local best, bd = nil, nil
        for _, rb in ipairs(free) do
          if k.role[rb.pid] == "robber" then
            local d = G.dist(cp.c, rb.c)
            if not bd or d < bd then best, bd = rb, d end
          end
        end
        if best then say(cp.pid, string.format("Nearest robber: %s, %d m %s.", k.names[best.pid], math.floor(bd), G.compass(cp.c, best.c))) end
      end
    end
  end
  if not G.cnr then return end
  local left = k.endT - now
  if k.state == "on" and left > 0 and left ~= k.toldLeft and (left == 60 or left == 30 or left == 10 or (left % 300 == 0)) then
    k.toldLeft = left
    say(-1, "Cops and robbers: " .. fmtLeft(left) .. " left, " .. G.cnrCount("robber") .. " robber" .. (G.cnrCount("robber") == 1 and "" or "s") .. " free.")
  end
  if G.cnrCount("robber") == 0 then G.cnrEnd(k, "cops", now)
  elseif G.cnrCount("cop") == 0 then G.cnrEnd(k, "robbers", now)
  elseif now >= k.endT then G.cnrEnd(k, "robbers", now) end
end

function G.cnrBust(k, cop, robber)
  local cname, rname = k.names[cop] or "A cop", k.names[robber] or "a robber"
  k.busts[cop] = (k.busts[cop] or 0) + 1
  k.hold[robber] = nil
  k.log = k.log or {}
  k.log[#k.log + 1] = { cop = cname, robber = rname }
  G.bump(cname, "busts")
  event("bust", string.format(',"name":"%s","target":"%s"', jsonEscape(cname), jsonEscape(rname)))
  if G.cfg.cnr_busted == "cop" then
    k.role[robber] = "cop"
    say(robber, "Busted! You're a cop now - help catch the rest.")
  else
    k.role[robber] = "out"
    say(robber, "Busted! You're out of this game - please stay out of the way of the others.")
  end
  local n = G.cnrCount("robber")
  say(-1, string.format("%s busted %s! %d robber%s left.", cname, rname, n, n == 1 and "" or "s"))
end

function G.cnrEnd(k, winner, now)
  G.cnr = nil
  local escaped = {}
  for pid, role in pairs(k.role) do if role == "robber" then escaped[#escaped + 1] = k.names[pid] end end
  local played = math.max(0, now - (k.headT or now))
  if winner == "cops" then
    say(-1, "Cops win! Every robber was busted in " .. fmtLeft(played) .. ".")
  elseif #escaped > 0 then
    say(-1, "Robbers win! " .. table.concat(escaped, ", ") .. " got away.")
  else
    say(-1, "Cops and robbers is over - no cops left.")
  end
  local top, topN = nil, 0
  for pid, n in pairs(k.busts) do if n > topN then top, topN = k.names[pid], n end end
  if top then say(-1, "Most busts: " .. top .. " (" .. topN .. ")") end
  local function list(t) local o = {} for _, n in ipairs(t) do o[#o + 1] = '"' .. jsonEscape(n) .. '"' end return "[" .. table.concat(o, ",") .. "]" end
  local bj = {}
  for _, b in ipairs(k.log or {}) do bj[#bj + 1] = string.format('{"cop":"%s","robber":"%s"}', jsonEscape(b.cop), jsonEscape(b.robber)) end
  event("cnr", string.format(',"winner":"%s","minutes":%d,"seconds":%d,"cops":%s,"robbers":%s,"escaped":%s,"busts":[%s],"by":"%s"',
    winner, k.minutes, played, list(k.cops or {}), list(k.robbers or {}), list(escaped), table.concat(bj, ","), jsonEscape(k.byName)))
  for _, n in ipairs(k.cops or {}) do G.bump(n, "cnr") end
  for _, n in ipairs(k.robbers or {}) do G.bump(n, "cnr") end
  if winner == "robbers" then for _, n in ipairs(escaped) do G.bump(n, "escapes") end end
  G.saveStats()
  local res = { kind = "cnr", byAdmin = k.byAdmin, secs = played, players = {}, winners = {}, busts = {}, escaped = {} }
  for _, n in ipairs(k.cops or {}) do res.players[#res.players + 1] = n end
  for _, n in ipairs(k.robbers or {}) do res.players[#res.players + 1] = n end
  for _, b in ipairs(k.log or {}) do res.busts[#res.busts + 1] = { cop = b.cop, robber = b.robber } end
  if winner == "robbers" then
    for _, n in ipairs(escaped) do
      res.escaped[#res.escaped + 1] = n
      res.winners[#res.winners + 1] = n
    end
  else
    -- the cops who started as cops and are still playing; a busted robber who was made a cop didn't win
    local still = {}
    for pid, role in pairs(k.role) do if role == "cop" and k.names[pid] then still[k.names[pid]] = true end end
    for _, n in ipairs(k.cops or {}) do if still[n] then res.winners[#res.winners + 1] = n end end
  end
  G.emit(res)
end

-- ------------------------------------------------------------------ speed traps
function G.readTraps()
  local list = {}
  local f = U.open(G.F.traps)
  if f then
    for line in f:lines() do
      local id, name, map, x, y, z = line:match("^([%w%-]+)\t([^\t]+)\t([^\t]*)\t([%-%d%.]+),([%-%d%.]+),([%-%d%.]+)$")
      if id then list[#list + 1] = { id = id, name = name, map = map, p = { tonumber(x), tonumber(y), tonumber(z) } } end
    end
    f:close()
  end
  G.traps = list
  G.trapBest = {}
  f = U.open(G.F.speeds)
  if f then
    for line in f:lines() do
      local id, name, kmh, car, t = line:match("^([%w%-]+)\t([^\t]+)\t([%d%.]+)\t([^\t]*)\t(%d+)$")
      if id then
        G.trapBest[id] = G.trapBest[id] or {}
        G.trapBest[id][name:lower()] = { name = name, kmh = tonumber(kmh), car = car, t = tonumber(t) }
      end
    end
    f:close()
  end
end

function G.writeTraps()
  local f = io.open(G.F.traps .. ".tmp", "w")
  if not f then return end
  for _, t in ipairs(G.traps) do f:write(U.rows(string.format("%s\t%s\t%s\t%.2f,%.2f,%.2f\n", t.id, t.name, t.map, t.p[1], t.p[2], t.p[3]))) end
  f:close()
  os.remove(G.F.traps)
  os.rename(G.F.traps .. ".tmp", G.F.traps)
end

function G.writeSpeeds()
  local f = io.open(G.F.speeds .. ".tmp", "w")
  if not f then return end
  for id, rows in pairs(G.trapBest) do
    for _, r in pairs(rows) do f:write(U.rows(string.format("%s\t%s\t%.1f\t%s\t%d\n", id, r.name, r.kmh, r.car, r.t))) end
  end
  f:close()
  os.remove(G.F.speeds)
  os.rename(G.F.speeds .. ".tmp", G.F.speeds)
end

function G.trapsHere()
  local map, out = currentMap(), {}
  for _, t in ipairs(G.traps) do if map == "" or t.map == "" or t.map == map then out[#out + 1] = t end end
  return out
end

function G.trapTop(id)
  local best = nil
  for _, r in pairs(G.trapBest[id] or {}) do if not best or r.kmh > best.kmh then best = r end end
  return best
end

-- The speed a car is clocked at. c.kmh is what the player's game says its speed is, and a modified
-- game can say anything, so it only counts as far as the car really moved that fast between the last
-- two looks (a little more is allowed: it may still be speeding up), and never past G.TRAP_MAX -
-- the same limit /top has. nil: not a speed any car does.
-- G.moved: how fast the car really went over the last step, by the car's own clock. nil when no time
-- passed on that clock (the same packet looked at twice - or a game that holds its clock still so
-- that this can't be worked out): such a step is never a pass or a drive.
G.TRAP_MAX = 1000
function G.moved(c)
  local f = c.from
  if not f or not (c.tim > f.tim) then return nil end
  return math.sqrt((c.x - f.x) ^ 2 + (c.y - f.y) ^ 2 + (c.z - f.z) ^ 2) / (c.tim - f.tim) * 3.6
end
function G.trapSpeed(c)
  local moved = G.moved(c)
  if not moved then return nil end
  local kmh = math.min(c.kmh, moved * 1.15 + 10)
  if not (kmh >= 20 and kmh < G.TRAP_MAX) then return nil end
  return kmh
end

function G.trapTick(now)
  if not G.cfg.traps then return end
  local here = G.trapsHere()
  if #here == 0 then return end
  for _, c in ipairs(G.cars) do
    for _, t in ipairs(here) do
      local k = c.key .. "@" .. t.id
      if (not G.trapLast[k] or now - G.trapLast[k] >= 5) and c.kmh >= 20 and G.passed(c, t.p, 12) then
        G.trapLast[k] = now
        local name = G.pname(c.pid)
        local speed = G.trapSpeed(c)
        if name ~= "" and speed then
          local kmh = math.floor(speed * 10 + 0.5) / 10
          local rows = G.trapBest[t.id] or {}
          G.trapBest[t.id] = rows
          local top, mine = G.trapTop(t.id), rows[name:lower()]
          if not mine or kmh > mine.kmh then
            rows[name:lower()] = { name = name, kmh = kmh, car = carName(c.pid, c.vid), t = now }
            G.writeSpeeds()
          end
          if not top or kmh > top.kmh then
            say(-1, string.format("%s set a speed trap record at %s: %d km/h!", name, t.name, math.floor(kmh)))
            event("trap", string.format(',"name":"%s","trap":"%s","kmh":%.1f,"record":true', jsonEscape(name), jsonEscape(t.name), kmh))
            G.give(name, "speed_demon")
          else
            say(c.pid, string.format("Speed trap %s: %d km/h (record %d km/h by %s)", t.name, math.floor(kmh), math.floor(top.kmh), top.name))
          end
        end
      end
    end
  end
  for k, t in pairs(G.trapLast) do if now - t > 60 then G.trapLast[k] = nil end end
end

function G.trapCmd(id, name, arg)
  local sub, rest = arg:match("^(%a*)%s*(.-)$")
  sub = (sub or ""):lower()
  if not G.cfg.traps then say(id, "Speed traps are turned off on this server.") return 1 end
  if sub == "" or sub == "list" or sub == "top" then
    local here = G.trapsHere()
    if #here == 0 then say(id, "There are no speed traps on this map. Admins make one with /trap new <name> where their car is.") return 1 end
    for _, t in ipairs(here) do
      local list = {}
      for _, r in pairs(G.trapBest[t.id] or {}) do list[#list + 1] = r end
      table.sort(list, function(a, b) return a.kmh > b.kmh end)
      local out = {}
      for i = 1, math.min(3, #list) do out[#out + 1] = i .. ") " .. list[i].name .. " " .. math.floor(list[i].kmh) .. " km/h" end
      say(id, "Speed trap " .. t.name .. ": " .. (#out > 0 and table.concat(out, "   ") or "no speeds yet"))
    end
    return 1
  end
  if not isAdmin(name:lower()) then say(id, "Only the server's admins can make speed traps.") return 1 end
  if sub == "new" then
    local p = carPos(id)
    if not p then say(id, "Get in a car first - the trap goes where your car is.") return 1 end
    -- the name is told to everyone and kept in the files: cleaned like a chat line, and the chat filter looks at it
    local tname = trim(U.plain(rest):gsub("[;,]", "")):sub(1, 40)
    if tname == "" then say(id, "Give the trap a name: /trap new <name>") return 1 end
    if esModText(id, name, tname) then return 1 end
    for _, t in ipairs(G.traps) do if t.name:lower() == tname:lower() then say(id, "There's already a trap called " .. t.name .. ".") return 1 end end
    G.traps[#G.traps + 1] = { id = string.format("%x%04x", os.time(), math.random(0, 65535)), name = tname, map = currentMap(), p = p }
    G.writeTraps()
    say(-1, name .. " put up a speed trap: " .. tname .. ". Drive through it as fast as you can! /trap shows the fastest.")
    return 1
  end
  if sub == "delete" then
    local keep, gone = {}, nil
    for _, t in ipairs(G.traps) do if not gone and t.name:lower() == rest:lower() then gone = t else keep[#keep + 1] = t end end
    if not gone then say(id, "No trap called " .. rest .. ".") return 1 end
    G.traps = keep
    G.writeTraps()
    say(id, "Deleted the speed trap " .. gone.name .. ".")
    return 1
  end
  say(id, "Speed traps: /trap (fastest), /trap new <name>, /trap delete <name>")
  return 1
end

-- ------------------------------------------------------------------ seasons
function G.readSeason()
  local f = U.open(G.F.season)
  if not f then return nil end
  local s = f:read(64)      -- "2026-12": never a whole hand-made 50 MB line
  f:close()
  return s and s:match("^(%d%d%d%d%-%d%d)") or nil
end

function G.writeSeason(s)
  local f = io.open(G.F.season, "w")
  if f then f:write(s .. "\n") f:close() end
end

function G.seasonTick()
  if not G.cfg.seasons then return end
  local cur, was = os.date("%Y-%m"), G.readSeason()
  if was == cur then return end
  if was then G.endSeason(was) end
  G.writeSeason(cur)
end

function G.endSeason(season)
  local lines, winners, champs = {}, {}, {}
  local function add(cat, what, name, value, text)
    lines[#lines + 1] = table.concat({ season, cat, what, name, tostring(value) }, "\t")
    winners[#winners + 1] = text
    champs[name] = true
  end
  for _, t in ipairs(lap.tracks) do
    local w = ranked(t.id)[1]
    if w then add("lap", t.name, w.name, w.ms, t.name .. ": " .. w.name .. " " .. fmtLap(w.ms)) end
  end
  -- class winners: only boards with 2 drivers or more, at most 40 a season (seasons.tsv is read from its start
  -- with a size cap). Not in the chat line's winners and no season_champ badge for them.
  local nOverall, cands = #lines, {}
  lap.readCls()                     -- the dashboard may have just cleared class times (a new rev)
  if lap.cls.on then
    for ti, t in ipairs(lap.tracks) do
      for ci, k in ipairs(lap.cls.list) do
        local rows = lap.cranked(t.id, k.id)
        if #rows >= 2 then
          cands[#cands + 1] = { n = #rows, ti = ti, ci = ci,
            line = table.concat({ season, "lapclass", k.id .. ":" .. t.name, rows[1].name, tostring(rows[1].ms) }, "\t") }
        end
      end
    end
    table.sort(cands, function(a, b)
      if a.n ~= b.n then return a.n > b.n end
      if a.ti ~= b.ti then return a.ti < b.ti end
      return a.ci < b.ci
    end)
    for i = 1, math.min(40, #cands) do lines[#lines + 1] = cands[i].line end
  end
  local nClass = #lines - nOverall
  for _, t in ipairs(G.traps) do
    local w = G.trapTop(t.id)
    if w then add("trap", t.name, w.name, w.kmh, t.name .. ": " .. w.name .. " " .. math.floor(w.kmh) .. " km/h") end
  end
  for _, x in ipairs({ { "wins", "most race wins" }, { "busts", "most busts" }, { "escapes", "most escapes" } }) do
    local best = nil
    for _, s in pairs(G.sstats) do if s[x[1]] > 0 and (not best or s[x[1]] > best[x[1]]) then best = s end end
    if best then add(x[1], "", best.name, best[x[1]], x[2] .. ": " .. best.name .. " (" .. best[x[1]] .. ")") end
  end
  if #lines > 0 then
    local f = io.open(G.F.seasons, "a")
    if f then f:write(U.rows(table.concat(lines, "\n") .. "\n")) f:close() end
  end
  say(-1, "Season " .. season .. " is over!" .. (#winners > 0 and (" Winners - " .. table.concat(winners, ", ")) or "") .. " A new season starts now - all times are back to zero.")
  if nClass > 0 then say(-1, "Class winners: " .. nClass .. " - see the dashboard.") end
  event("season", string.format(',"season":"%s","winners":%d', season, #lines - nClass))
  for name in pairs(champs) do G.give(name, "season_champ") end
  lap.best = {}
  writeBest()
  -- the class boards start again too. The one write while classes are off: a file left from before is emptied,
  -- else last season's class times would come back when classes are switched on again. None is ever created.
  lap.cls.cbest, lap.cls.loaded = {}, true
  local cf = U.open(lap.F.cbest)
  if cf then cf:close() end
  if lap.cls.on or cf then lap.writeCBest() end
  G.trapBest = {}
  G.writeSpeeds()
  G.sstats = {}
  G.dirty = true
  G.saveStats()
end

function G.seasonCmd(id)
  if not G.cfg.seasons then say(id, "Seasons are turned off on this server - times stay forever.") return 1 end
  local now = os.date("*t")
  local nextMonth = os.time({ year = now.month == 12 and now.year + 1 or now.year, month = now.month % 12 + 1, day = 1, hour = 0 })
  local days = math.max(0, math.ceil((nextMonth - os.time()) / 86400))
  say(id, "Season " .. os.date("%Y-%m") .. " - " .. days .. " day" .. (days == 1 and "" or "s") .. " left. Then lap times, speed traps and win counts start again from zero, and the winners get a badge.")
  local last, out = nil, {}
  local text = lap.capped(G.F.seasons, lap.CAP.list)
  if text then
    for line in text:gmatch("[^\n]+") do
      local s, cat, what, name, v = line:match("^([^\t]+)\t([^\t]+)\t([^\t]*)\t([^\t]+)\t([^\t]+)$")
      if s then
        if s ~= last then last, out = s, {} end
        out[#out + 1] = (what ~= "" and what or ({ wins = "race wins", busts = "busts", escapes = "escapes" })[cat] or cat) .. ": " .. name
      end
    end
  end
  if last then say(id, "Season " .. last .. " winners - " .. table.concat(out, ", ")) end
  return 1
end

-- ------------------------------------------------------------------ badges command
function G.badgesCmd(id, name, arg)
  if not G.cfg.badges then say(id, "Badges are turned off on this server.") return 1 end
  local who = name
  if arg ~= "" then
    local q = arg:lower()
    who = nil
    for _, n in pairs(players()) do if tostring(n):lower() == q then who = tostring(n) end end
    if not who then for lname, _ in pairs(G.badges) do if lname == q then who = arg end end end
    if not who then for _, n in pairs(players()) do if tostring(n):lower():sub(1, #q) == q then who = tostring(n) end end end
    if not who then say(id, "Nobody called " .. arg .. " has badges.") return 1 end
  end
  local mine, have, next_ = G.badges[who:lower()] or {}, {}, nil
  for _, b in ipairs(G.BADGES) do
    if mine[b[1]] then have[#have + 1] = b[2] elseif not next_ then next_ = b end
  end
  local head = who == name and "Your badges" or (who .. "'s badges")
  say(id, head .. " (" .. #have .. "/" .. #G.BADGES .. "): " .. (#have > 0 and table.concat(have, ", ") or "none yet"))
  if who == name and next_ then say(id, "Next one to get: " .. next_[2] .. " - " .. next_[3] .. ".") end
  return 1
end

-- ------------------------------------------------------------------ live map for the dashboard
function G.mapWanted(now)
  if now - G.mapRead >= 3 then
    G.mapRead = now
    G.mapUntil = 0
    local f = U.open(G.F.mapwant)
    if f then
      local u = tonumber((f:read("a") or ""):match("until=(%d+)") or "")
      f:close()
      if u then G.mapUntil = math.min(u, now + 120) end
    end
  end
  return now < G.mapUntil
end

function G.writeMap(now)
  local rows = {}
  local r, k = G.race, G.cnr
  for _, c in ipairs(G.cars) do
    local role = ""
    if k and k.role and k.role[c.pid] then role = k.role[c.pid]
    elseif r and r.ent[c.pid] then role = "race" end
    rows[#rows + 1] = string.format('{"n":"%s","x":%.1f,"y":%.1f,"z":%.1f,"v":%d,"car":"%s","role":"%s"}',
      jsonEscape(G.pname(c.pid)), c.x, c.y, c.z, math.floor(c.kmh + 0.5), jsonEscape(carName(c.pid, c.vid)), role)
  end
  local game = ""
  if r then game = string.format(',"race":{"track":"%s","laps":%d,"state":"%s"}', jsonEscape(r.track.name), r.laps, r.state) end
  if k then game = game .. string.format(',"cnr":{"state":"%s","left":%d}', k.state, math.max(0, (k.endT or now) - now)) end
  local f = io.open(G.F.map .. ".tmp", "w")
  if not f then return end
  f:write(string.format('{"t":%d,"map":"%s","cars":[%s]%s}', now, jsonEscape(currentMap()), table.concat(rows, ","), game))
  f:close()
  os.remove(G.F.map)
  os.rename(G.F.map .. ".tmp", G.F.map)
end

-- ------------------------------------------------------------------ on-screen HUD (client mod)
-- The helper mod (easyserver_tools.zip) draws what chat can't: the next checkpoint on the road,
-- a lap/race timer, and COP / ROBBER above the cars. Each player gets their own state (event
-- esHud, "" clears it); everyone gets the cop and robber cars (event esTags, "[]" clears).
-- Sent when something changes, and every 2 seconds to keep the timers in step; the mod runs the
-- clocks itself in between. Players without the mod just ignore the events.
G.hudSent, G.tagsSent, G.langSent = {}, {}, {}
G.VOLATILE = { ms = true, left = true, held = true, go = true }

function G.json(v)
  local t = type(v)
  if t == "number" then return v == math.floor(v) and string.format("%d", v) or string.format("%.2f", v) end
  if t == "boolean" then return tostring(v) end
  if t == "string" then return '"' .. jsonEscape(v) .. '"' end
  if t ~= "table" then return "null" end
  local out = {}
  if #v > 0 then
    for i, x in ipairs(v) do out[i] = G.json(x) end
    return "[" .. table.concat(out, ",") .. "]"
  end
  local keys = {}
  for k in pairs(v) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do out[#out + 1] = '"' .. k .. '":' .. G.json(v[k]) end
  return "{" .. table.concat(out, ",") .. "}"
end

-- the idx-th thing to drive through (idx 2.. like the lap and race code), or nil past the end
function G.target(t, idx)
  if t.pts[idx] then return t.pts[idx] end
  if t.kind == "loop" and idx == #t.pts + 1 then return t.pts[1] end
end

-- next checkpoint, the one after it, which one it is, whether it ends the lap (fin) and the
-- whole run (last: the final lap of a race, or a sprint's finish)
function G.cpInfo(t, idx, lastLap)
  local n = t.kind == "loop" and #t.pts or #t.pts - 1
  local fin = (t.kind == "loop" and idx > #t.pts) or (t.kind == "sprint" and idx == #t.pts)
  local p = { cp = G.target(t, idx), cpn = idx - 1, cps = n, fin = fin, last = fin and lastLap, rad = lap.radius }
  local after
  if not fin then after = G.target(t, idx + 1) elseif not lastLap and t.kind == "loop" then after = t.pts[2] end
  if after then p.cp2 = after end
  return p
end

function G.hudRace(pid, now)
  local r = G.race
  local e = r and r.ent[pid]
  if not e then
    local d = G.doneHud and G.doneHud[pid]
    if not d or now >= d.untilT then return nil end
    local p = {}
    for k, v in pairs(d) do if k ~= "untilT" then p[k] = v end end
    return p
  end
  local p = { k = "race", st = r.state, track = r.track.name, laps = r.laps }
  if r.state == "join" then
    p.left, p.cp, p.cpn, p.cps, p.rad = math.max(0, r.untilT - now), r.track.pts[1], 0, 0, lap.radius
  elseif r.state == "countdown" then
    p.go, p.cp, p.cpn, p.cps, p.rad = math.max(0, r.nextT - now) + r.count, r.track.pts[1], 0, 0, lap.radius
  elseif e.done then
    p.st, p.ms, p.pos, p.of = "done", e.ms, e.pos or 0, r.started or 0
  else
    for k, v in pairs(G.cpInfo(r.track, e.idx, e.lap + 1 >= r.laps)) do p[k] = v end
    p.lap, p.pos, p.of = e.lap + 1, G.racePos(r, pid), r.started or 0
    local c = G.carOf(pid, e.vid)
    e.lastMs = c and math.max(0, math.floor((c.tim - e.start) * 1000)) or e.lastMs or 0
    p.ms = e.lastMs
  end
  return p
end

function G.hudLap(pid)
  if not lap.on then return nil end
  local pre = pid .. ":"
  for key, s in pairs(lapRun) do
    if s.track and key:sub(1, #pre) == pre then
      local t = s.track
      local p = { k = "lap", st = "on", track = t.name, ms = math.max(0, math.floor((s.tim - s.start) * 1000)) }
      for k, v in pairs(G.cpInfo(t, s.idx, t.kind == "sprint")) do p[k] = v end
      local mine = (lap.best[t.id] or {})[G.pname(pid):lower()]
      if mine then p.best = mine.ms end
      return p
    end
  end
end

function G.hudCnr(pid, now)
  local k = G.cnr
  if not k then return nil end
  if k.state == "join" then
    if k.join[pid] then return { k = "cnr", st = "join", left = math.max(0, k.untilT - now) } end
    return nil
  end
  local role = k.role and k.role[pid]
  if not role then return nil end
  local p = { k = "cnr", st = k.state, role = role, left = math.max(0, k.endT - now), free = G.cnrCount("robber"),
              cops = G.cnrCount("cop"), need = G.cfg.cnr_hold }
  if k.state == "head" then p.go = math.max(0, k.headT - now) end
  for rb, h in pairs(k.hold or {}) do
    if rb == pid or h.cop == pid then
      local c = G.carOf(rb)
      p.held = c and math.max(0, c.tim - h.since) or 0
      p.who = rb == pid and (k.names[h.cop] or "") or (k.names[rb] or "")
      break
    end
  end
  return p
end

function G.tagsJson()
  local k = G.cnr
  if not (k and k.role and k.state ~= "join") then return "[]" end
  local list = {}
  for _, c in ipairs(G.cars) do
    local role = k.role[c.pid]
    if role == "cop" or role == "robber" then list[#list + 1] = { v = c.pid .. "-" .. c.vid, r = role } end
  end
  table.sort(list, function(a, b) return a.v < b.v end)
  return #list > 0 and G.json(list) or "[]"
end

function G.hudTick(now)
  if not MP.TriggerClientEvent then return end
  local tags = G.tagsJson()
  i18n.read(now)
  for pid, _ in pairs(players()) do
    local p = G.hudRace(pid, now) or G.hudCnr(pid, now) or G.hudLap(pid)
    local data, key = "", ""
    if p then
      data = G.json(p)
      local stable = {}
      for k, v in pairs(p) do if not G.VOLATILE[k] then stable[k] = v end end
      key = G.json(stable)
    end
    local last = G.hudSent[pid]
    if (last and last.key or "") ~= key or (key ~= "" and now - last.at >= 2) then
      G.hudSent[pid] = { key = key, at = now }
      MP.TriggerClientEvent(pid, "esHud", data)
    end
    if (G.tagsSent[pid] or "[]") ~= tags then
      G.tagsSent[pid] = tags
      MP.TriggerClientEvent(pid, "esTags", tags)
    end
    if (G.langSent[pid] or "{}") ~= i18n.hud then      -- the on-screen text in the server's language
      G.langSent[pid] = i18n.hud
      MP.TriggerClientEvent(pid, "esLang", i18n.hud)
    end
  end
end

-- a player whose mod just loaded (joined, or reloaded the map) gets everything again - at most
-- every 5 s per player, like the settings and the command list above: the event comes from the
-- player's game, and one that sends it in a loop would otherwise get four messages back every tick
G.helloBefore = esToolsHello
G.helloAt = {}
function esToolsHello(id)
  G.helloBefore(id)
  if type(id) ~= "number" or not MP.GetPlayerName(id) then return end
  local t = os.time()
  if t - (G.helloAt[id] or 0) < 5 then return end
  G.helloAt[id] = t
  G.hudSent[id], G.tagsSent[id], G.langSent[id], G.driftSent[id] = nil, nil, nil, nil
end

-- ------------------------------------------------------------------ drift scoring
-- The helper mod scores drifts on the player's own PC, where the car's angle and speed are known
-- every frame: points for every second sideways, more for a bigger angle and more speed. A drift
-- ends when the car straightens up for a moment (banked and sent here) or hits something (lost).
-- The server only accepts scores a real drift could give, at most one every 2 seconds, none
-- during a race or a chase, and only from a player whose car it has just seen moving (the score
-- is the game's word, so a modified game could otherwise send records from a parked car or with
-- no car at all). "Moving" is what the car really covered between two looks, not the speed its
-- game reports; the drift can't be longer than that drive, nor worth more than its top speed
-- allows. drift.tsv: best per player per map:
--   map <TAB> name <TAB> points <TAB> car <TAB> unix time
G.F.drift = DIR .. "drift.tsv"
G.driftSent, G.driftAt = {}, {}
G.DRIFT_RATE = 1000          -- most points a second of drifting can give (the mod: 800, at 200 km/h fully sideways)
-- The mod gives at most 4 points a second per km/h (fully sideways). Here: 5 per km/h of the
-- fastest the car was seen going on this drive, plus 100 - the server looks 4 times a second and
-- the car may have been a little faster in between.
G.DRIFT_PER_KMH, G.DRIFT_BASE = 5, 100
-- pid -> the drive the player is on: { since, last = when a car of theirs was first / last seen
-- really doing 20 km/h or more, top = the fastest it was seen going }
G.driftMoved = {}
G.DRIFT_SEEN = 10            -- a score counts if that was in the last 10 seconds (a drift is sent 1.5 s after it ends);
                             -- a longer stop (or gap in what the server sees) starts a new drive
G.DRIFT_SLACK = 3            -- seconds a drift may be longer than the drive was seen: whole-second clock, first look

-- every timer tick while drift scoring is on: remember who is really driving, since when and how fast
function G.driftWatch(now)
  if not G.cfg.drift then G.driftMoved = {} return end
  for _, c in ipairs(G.cars) do
    local kmh = G.trapSpeed(c)             -- nil for a car that didn't cover the ground, whatever speed it reports
    if kmh then
      local d = G.driftMoved[c.pid]
      if not d or now - d.last > G.DRIFT_SEEN then
        d = { since = now, top = 0 }
        G.driftMoved[c.pid] = d
      end
      d.last = now
      if kmh > d.top then d.top = kmh end
    end
  end
end

function G.driftRead()
  local rows = {}
  local f = U.open(G.F.drift)
  if not f then return rows end
  for line in f:lines() do
    local m, n, s, car, t = line:match("^([^\t]*)\t([^\t]+)\t(%d+)\t([^\t]*)\t(%d+)$")
    if m then rows[#rows + 1] = { map = m, name = n, score = tonumber(s), car = car, t = tonumber(t) } end
  end
  f:close()
  return rows
end

function G.driftTop(rows, map)
  local out = {}
  for _, r in ipairs(rows) do if r.map == map then out[#out + 1] = r end end
  table.sort(out, function(a, b) return a.score > b.score end)
  return out
end

function esDrift(pid, data)
  pid = tonumber(pid)
  if not pid or not G.cfg.drift or G.inGame(pid) then return end
  -- like the chat (esModGate): nothing counts from a player who still has to pass the "are you a bot" check
  if pendingV[pid] then return end
  local now = os.time()
  if G.driftAt[pid] and now - G.driftAt[pid] < 2 then return end
  G.driftAt[pid] = now
  local s, secs = tostring(data or ""):match('^{"s":(%d+),"t":([%d.]+)}$')
  s, secs = tonumber(s), tonumber(secs)
  if not s or not secs or secs < 1 or secs > 120 or s < 1 or s > secs * G.DRIFT_RATE then return end
  -- the mod only scores above 25 km/h and sends the drift 1.5 s after it ends: no car seen moving, no drift
  local d = G.driftMoved[pid]
  if not d or now - d.last > G.DRIFT_SEEN then return end
  -- ...and no drift is longer than the drive it was part of, or worth more than that speed gives
  if secs > d.last - d.since + G.DRIFT_SLACK then return end
  if s > secs * math.min(G.DRIFT_RATE, d.top * G.DRIFT_PER_KMH + G.DRIFT_BASE) then return end
  local name = G.pname(pid)
  if name == "" then return end
  local vs, car = MP.GetPlayerVehicles(pid), ""
  if type(vs) == "table" then for vid, _ in pairs(vs) do car = carName(pid, vid) break end end
  local map, rows = currentMap(), G.driftRead()
  local top = G.driftTop(rows, map)
  local mine
  for _, r in ipairs(rows) do if r.map == map and r.name:lower() == name:lower() then mine = r end end
  if mine and mine.score >= s then return end
  if mine then mine.score, mine.car, mine.t = s, car, now
  else rows[#rows + 1] = { map = map, name = name, score = s, car = car, t = now } end
  local f = io.open(G.F.drift .. ".tmp", "w")
  if not f then return end
  for _, r in ipairs(rows) do f:write(U.rows(table.concat({ r.map, r.name, r.score, r.car, r.t }, "\t") .. "\n")) end
  f:close()
  os.remove(G.F.drift)
  os.rename(G.F.drift .. ".tmp", G.F.drift)
  event("drift", string.format(',"name":"%s","score":%d,"map":"%s"', jsonEscape(name), s, jsonEscape(map)))
  -- a muted player's score is kept, but it is no line to everyone while the mute lasts
  local quiet = muted[name:lower()]
  if (not top[1] or s > top[1].score) and not (quiet and quiet > now) then
    say(-1, name .. " set a new drift record: " .. s .. " points!")
  else
    say(pid, "New personal best drift: " .. s .. " points.")
  end
end

function G.driftCmd(id, name)
  if not G.cfg.drift then say(id, "Drift scoring is turned off on this server.") return 1 end
  local top = G.driftTop(G.driftRead(), currentMap())
  if #top == 0 then say(id, "No drift scores on this map yet. Go sideways - the score shows on screen.") return 1 end
  local out = {}
  for i = 1, math.min(5, #top) do out[#out + 1] = i .. ") " .. top[i].name .. " " .. top[i].score end
  say(id, "Best drifts here: " .. table.concat(out, "   "))
  for i, r in ipairs(top) do
    if r.name:lower() == name:lower() and i > 5 then say(id, "Your best: " .. r.score .. " points, place " .. i .. ".") end
  end
  return 1
end

function G.driftTick()
  if not MP.TriggerClientEvent then return end
  for pid, _ in pairs(players()) do
    local w = (G.cfg.drift and not G.inGame(pid)) and "1" or "0"
    if G.driftSent[pid] ~= w then
      G.driftSent[pid] = w
      MP.TriggerClientEvent(pid, "esDriftCfg", w)
    end
  end
end

-- ------------------------------------------------------------------ the timer
function G.minute(now)
  G.saveStats()
  G.seasonTick()
  if not G.cfg.badges then return end
  local h = tonumber(os.date("%H"))
  for pid, name in pairs(players()) do
    local n = tostring(name)
    G.checkBadges(n)
    if h >= 2 and h < 5 then
      local c = G.carOf(pid)
      if c and c.kmh > 10 then G.give(n, "night_owl") end
    end
  end
end

function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end   -- sent by a player, not by the server's timer
  local now = os.time()
  G.ticks = G.ticks + 1
  G.readCfg(now)
  if G.race and not G.cfg.race then G.race = nil end
  if G.cnr and not G.cfg.cnr then G.cnr = nil end
  local wantMap = G.mapWanted(now)
  local need = G.needCars or wantMap or (G.race and G.race.state ~= "join") or (G.cnr and G.cnr.state ~= "join") or
    (G.cfg.traps and #G.trapsHere() > 0) or (G.ticks % 240 == 0 and G.cfg.badges) or G.cfg.drift
  if need then G.sample() else G.cars, G.last = {}, {} end
  G.driftWatch(now)
  G.raceTick(now)
  G.cnrTick(now)
  G.trapTick(now)
  G.hudTick(now)
  G.driftTick()
  if wantMap and now ~= G.mapWrote then G.mapWrote = now G.writeMap(now) end
  if G.ticks % 20 == 0 then G.champPoll(now) end
  if G.ticks % 240 == 0 then G.minute(now) end
end

-- commands
local chatBeforeGames = esOnChat
function esOnChat(id, name, message)
  local cmd, arg = tostring(message or ""):match("^%s*/(%a+)%s*(.-)%s*$")
  cmd = cmd and cmd:lower()
  local nm = (tostring(name or ""):gsub("[%c\t]", ""))
  if cmd then
    G.readCfg(os.time())
    if cmd == "race" or cmd == "races" then lap.fresh(os.time()) return G.raceCmd(id, nm, arg) end
    if cmd == "cnr" or cmd == "copsandrobbers" then return G.cnrCmd(id, nm, arg) end
    if cmd == "trap" or cmd == "traps" then return G.trapCmd(id, nm, arg) end
    if cmd == "badges" or cmd == "badge" then return G.badgesCmd(id, nm, arg) end
    if cmd == "season" then return G.seasonCmd(id) end
    if cmd == "champ" or cmd == "championship" then
      -- signing up waits for the "are you a bot" check: the chat below asks for the code first
      local first = (arg:match("^(%S*)") or ""):lower()
      if not ((first == "join" or first == "leave") and pendingV[id]) then return G.champCmd(id, nm, arg) end
    end
    if cmd == "drift" or cmd == "drifts" then return G.driftCmd(id, nm) end
    -- no teleporting out of a race or a chase
    if cmd == "tp" or cmd == "tpaccept" then
      local mover = id
      if cmd == "tpaccept" and tpReq[id] then mover = tpReq[id].from end
      local busy = G.inGame(mover)
      if busy then say(id, "No teleporting during " .. busy .. ".") return 1 end
    end
  end
  return chatBeforeGames(id, name, message)
end

local leftBeforeGames = esMsgLeft
function esMsgLeft(id)
  leftBeforeGames(id)
  local r = G.race
  if r and r.ent[id] then
    if r.state == "on" and not r.ent[id].done then r.gone = r.gone or {} r.gone[#r.gone + 1] = r.ent[id].name end
    r.ent[id] = nil
  end
  G.cnrDrop(id, "left the server")
  G.lastRace[id] = nil
  G.champAt[id] = nil
  G.hudSent[id], G.tagsSent[id], G.langSent[id], G.driftSent[id], G.driftAt[id] = nil, nil, nil, nil, nil
  G.driftMoved[id], G.helloAt[id] = nil, nil
  if G.doneHud then G.doneHud[id] = nil end
end

-- the new commands in /help and in the in-game suggestions
local sugListBeforeGames = sug.list
function sug.list(id)
  local out = sugListBeforeGames(id)
  G.readCfg(os.time())
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if lap.on then add("laps", lap.cls.on and "track class" or "", "Best lap times on this map") end
  if lap.on and lap.cls.on then add("class", "", "Which lap class your car is in") end
  if G.cfg.race then add("race", "track laps", "Start a race, or /race join") end
  if G.cfg.cnr then add("cnr", "start or join", "Cops and robbers") end
  if G.cfg.traps then add("trap", "", "Speed trap records") end
  if G.cfg.badges then add("badges", "player", "Your badges") end
  if G.cfg.seasons then add("season", "", "This season and last season's winners") end
  if G.cfg.champ then add("champ", "", "Championship standings") end
  if G.cfg.drift then add("drift", "", "Best drift scores on this map") end
  local n = MP.GetPlayerName(id)
  if n and isAdmin(tostring(n):lower()) then add("track", "new name", "Admin: make a race track") end
  return out
end

-- ------------------------------------------------------------------ party games
-- Four more games started from the chat, one game of any kind at a time (races and cops and robbers
-- included). Everyone types /<game> join in the 30 seconds after someone starts one.
--   /tag    Infection: one player is IT. Drive into a runner (within 6 m) and they're IT too.
--           Runners still free when the time runs out win; if everyone is caught, IT wins.
--   /derby  Demolition derby: a car that stays put for 15 seconds, resets or leaves is out.
--           The last car still going wins (everyone still in, if the time runs out).
--   /koth   King of the hill: the hill is where the player who started it was. Every second
--           you're the only car on it scores a point. First to 60 points, or the most at the end.
--   /hide   Hide and seek: seekers wait a minute, then find the hiders by getting within 12 m.
--           A found hider seeks too. Hiders still hidden when the time runs out win.
-- games.txt: tag / derby / koth / hide = on/off, party_who = everyone/admins, party_minutes = 3..30
G.PARTY = {
  tag = { title = "Infection", min = 2 },
  derby = { title = "Demolition derby", min = 2 },
  koth = { title = "King of the hill", min = 2 },
  hide = { title = "Hide and seek", min = 2 },
}
G.TAG_REACH, G.SEEK_REACH, G.HILL_RADIUS, G.HILL_POINTS, G.DERBY_STILL = 6, 12, 20, 60, 15
G.party = nil
-- What game is on right now, for online.json ("game"): the dashboard doesn't restart the server for a mod update
-- in the middle of one. A global function, like esModJoin: writeOnline comes before G.
function esGameNow()
  if G.race then return "race" end
  if G.cnr then return "cnr" end
  if G.party then return "party" end
  return nil
end
G.BADGES[#G.BADGES + 1] = { "tag_survivor", "Untouchable", "stay free in a game of infection" }
G.BADGES[#G.BADGES + 1] = { "derby_win", "Last one standing", "win a demolition derby" }
G.BADGES[#G.BADGES + 1] = { "koth_win", "King of the hill", "win king of the hill" }
G.BADGES[#G.BADGES + 1] = { "hide_win", "Invisible", "stay hidden in hide and seek" }

G.readCfgBeforeParty = G.readCfg
function G.readCfg(now)
  local before = G.cfgRead
  G.readCfgBeforeParty(now)
  if G.cfgRead == before then return end
  local c = G.cfg
  c.tag, c.derby, c.koth, c.hide, c.party_who, c.party_minutes = true, true, true, true, "everyone", 5
  local text = lap.capped(G.F.cfg, lap.CAP.cfg)
  if not text then return end
  for line in text:gmatch("[^\n]+") do
    local k, v = line:match("^([%w_]+)=(.-)%s*$")
    if G.PARTY[k] then c[k] = v == "on"
    elseif k == "party_who" then c[k] = v == "admins" and "admins" or "everyone"
    elseif k == "party_minutes" then c[k] = math.max(3, math.min(30, math.floor(tonumber(v) or 5))) end
  end
end

-- what's on right now, as words for "... is on - one game at a time."
function G.busyWith()
  if G.race then return "A race" end
  if G.cnr then return "Cops and robbers" end
  if G.party then return G.PARTY[G.party.mode].title end
end

function G.partyCount(role)
  local n, k = 0, G.party
  if k and k.role then for _, r in pairs(k.role) do if r == role then n = n + 1 end end end
  return n
end

function G.partyCmd(mode, id, name, arg)
  local info = G.PARTY[mode]
  local sub, rest = arg:match("^(%S*)%s*(.-)$")
  sub = (sub or ""):lower()
  local k = G.party
  if not G.cfg[mode] then say(id, info.title .. " is turned off on this server.") return 1 end
  if sub == "" or sub == "help" then
    if k and k.mode == mode and k.state == "join" then
      say(id, string.format("%s is starting. Type /%s join.", info.title, mode))
    elseif k and k.mode == mode then
      say(id, string.format("%s: %s left.", info.title, fmtLeft(math.max(0, k.endT - os.time()))))
    elseif mode == "tag" then
      say(id, "Infection: /tag start [minutes], then everyone types /tag join. One player is IT - drive into the others to make them IT too. Stay free until the time runs out to win.")
    elseif mode == "derby" then
      say(id, "Demolition derby: /derby start [minutes], then everyone types /derby join. Wreck the others - a car that stays put for 15 seconds, resets or leaves is out. Last car going wins.")
    elseif mode == "koth" then
      say(id, "King of the hill: /koth start [minutes] where you want the hill, then everyone types /koth join. Every second you're the only car on the hill scores a point - first to 60 wins.")
    else
      say(id, "Hide and seek: /hide start [minutes], then everyone types /hide join. Seekers wait a minute, then find the hiders by getting within 12 m. Stay hidden until the time runs out to win.")
    end
    return 1
  end
  if sub == "start" then
    local busy = G.busyWith()
    if busy then say(id, busy .. " is on - one game at a time.") return 1 end
    if not G.may(id, G.cfg.party_who) then say(id, "Only admins can start " .. info.title .. " on this server.") return 1 end
    if G.rp.noRound(id) then return 1 end
    -- no number: the server's own length. Anything but a whole number from 3 to 30: said, and no game starts
    local mins = G.cfg.party_minutes
    if rest ~= "" then mins = U.num(rest:match("^%S+"), 3, 30) end
    if not mins then say(id, string.format("Use /%s start and the minutes, from 3 to 30.", mode)) return 1 end
    G.party = { mode = mode, state = "join", by = id, byName = name, byAdmin = isAdmin(name:lower()) and true or false,
                untilT = os.time() + G.JOIN_SECONDS, minutes = mins, join = { [id] = true }, names = { [id] = name } }
    say(-1, string.format("%s started %s (%d minutes)! Type /%s join in the next %d seconds.", name, info.title, mins, mode, G.JOIN_SECONDS))
    return 1
  end
  if sub == "join" then
    if not k or k.mode ~= mode then say(id, "No game is starting. Start one: /" .. mode .. " start") return 1 end
    if k.state ~= "join" then say(id, "This game has already started - wait for the next one.") return 1 end
    if G.rp.noRound(id) then return 1 end
    if not k.join[id] then
      k.join[id], k.names[id] = true, name
      say(-1, string.format("%s joined %s.", name, info.title))
    else
      say(id, "Got it.")
    end
    return 1
  end
  if sub == "leave" then
    if k and k.mode == mode and k.join[id] then G.partyDrop(id, "left the game") say(id, "You left the game.") else say(id, "You're not playing.") end
    return 1
  end
  if sub == "stop" or sub == "cancel" then
    if not k or k.mode ~= mode then say(id, "No game is running.") return 1 end
    if k.by ~= id and not isAdmin(name:lower()) then
      if k.by == nil then say(id, "Only an admin can stop an event game.")      -- started by a planned event
      else say(id, "Only " .. k.byName .. " or an admin can stop this game.") end
      return 1
    end
    G.party = nil
    say(-1, string.format("%s was stopped by %s.", info.title, name))
    return 1
  end
  say(id, "Unknown command. Type /" .. mode .. " for help.")
  return 1
end

function G.partyDrop(pid, why)
  local k = G.party
  if not k then return end
  k.join[pid] = nil
  if k.role and k.role[pid] and k.role[pid] ~= "out" then
    k.role[pid] = "out"
    k.outOrder = k.outOrder or {}
    k.outOrder[#k.outOrder + 1] = k.names[pid]
    k.outTick = k.outTick or {}
    k.outTick[#k.outOrder] = G.ticks     -- two who go out in the same look went out together (a tie in a derby)
    say(-1, (k.names[pid] or "A player") .. " " .. why .. ".")
  end
end

function G.partyBegin(k, now)
  local list = {}
  for pid in pairs(k.join) do list[#list + 1] = { pid = pid, r = math.random() } end
  local info = G.PARTY[k.mode]
  if #list < info.min then G.party = nil say(-1, string.format("%s needs at least %d players - game cancelled.", info.title, info.min)) return end
  table.sort(list, function(a, b) return a.r < b.r end)
  k.role, k.score, k.log, k.outOrder, k.noCar, k.anchor, k.warned = {}, {}, {}, {}, {}, {}, {}
  k.players = {}
  for _, x in ipairs(list) do k.players[#k.players + 1] = k.names[x.pid] end
  k.startT = now
  if k.mode == "tag" then
    for i, x in ipairs(list) do k.role[x.pid] = i == 1 and "it" or "runner" end
    k.first = k.names[list[1].pid]
    k.state, k.headT, k.endT = "head", now + 15, now + 15 + k.minutes * 60
    say(-1, string.format("%s is IT! Everyone else, get away - %s starts in 15 seconds.", k.first, k.first))
  elseif k.mode == "hide" then
    local nSeek = math.max(1, math.floor(#list / 4))
    local seekers = {}
    for i, x in ipairs(list) do
      k.role[x.pid] = i <= nSeek and "seek" or "hider"
      if i <= nSeek then seekers[#seekers + 1] = k.names[x.pid] end
    end
    k.state, k.headT, k.endT, k.nextHint = "head", now + 60, now + 60 + k.minutes * 60, now + 120
    say(-1, "Seeking: " .. table.concat(seekers, ", ") .. ". Everyone else, hide - the seekers start in 60 seconds!")
  elseif k.mode == "derby" then
    for _, x in ipairs(list) do k.role[x.pid] = "in" end
    k.state, k.headT, k.endT = "head", now + 10, now + 10 + k.minutes * 60
    say(-1, "Demolition derby in 10 seconds! A car that stays put for 15 seconds, resets or leaves is out.")
  else
    local c = G.carOf(k.by) or G.carOf(list[1].pid)
    if not c then G.party = nil say(-1, "King of the hill needs the player who started it in a car - game cancelled.") return end
    for _, x in ipairs(list) do k.role[x.pid] = "on" k.score[x.pid] = 0 end
    k.hill = { x = c.x, y = c.y, z = c.z }
    k.state, k.headT, k.endT = "head", now + 15, now + 15 + k.minutes * 60
    say(-1, string.format("The hill is where %s is now. Get there - points start in 15 seconds. First to %d wins!",
      k.names[k.by] or k.names[list[1].pid], G.HILL_POINTS))
  end
  -- decided now: does this game count for the championship? (only games with a finishing order can)
  if k.mode == "derby" or k.mode == "koth" then k.champ = G.champTag(k.mode, k.byAdmin, #list) end
end

-- a player without a car for 30 seconds (15 in a derby) is out
function G.partyCars(k, now)
  local cars = {}
  for pid, role in pairs(k.role) do
    if role ~= "out" then
      local c = G.carOf(pid)
      if c then k.noCar[pid] = nil cars[pid] = c
      elseif k.state == "on" then
        local limit = k.mode == "derby" and 15 or 30
        if not k.noCar[pid] then
          k.noCar[pid] = now
          say(pid, string.format("Get back in a car within %d seconds or you're out!", limit))
        elseif now - k.noCar[pid] >= limit then
          G.partyDrop(pid, "left their car and is out")
        end
      end
    end
  end
  return cars
end

function G.partyTick(now)
  local k = G.party
  if not k then return end
  if k.state == "join" then
    if now >= k.untilT then G.partyBegin(k, now) end
    return
  end
  if k.state == "head" and now >= k.headT then
    k.state = "on"
    if k.mode == "tag" then say(-1, k.first .. " is coming - run!")
    elseif k.mode == "hide" then say(-1, "Ready or not, here they come!")
    elseif k.mode == "derby" then say(-1, "GO! Wreck them!")
    else say(-1, "The hill is open - hold it!") end
  end
  local cars = G.partyCars(k, now)
  if not G.party then return end
  if k.state == "on" then
    if k.mode == "tag" or k.mode == "hide" then
      local hunter, prey, reach = "it", "runner", G.TAG_REACH
      if k.mode == "hide" then hunter, prey, reach = "seek", "hider", G.SEEK_REACH end
      for pid, c in pairs(cars) do
        if k.role[pid] == prey then
          for hid, hc in pairs(cars) do
            if k.role[hid] == hunter and G.dist(c, hc) <= reach then
              k.role[pid] = hunter
              k.log[#k.log + 1] = { by = k.names[hid], who = k.names[pid] }
              local left = G.partyCount(prey)
              if k.mode == "tag" then
                say(-1, string.format("%s caught %s! %d left.", k.names[hid], k.names[pid], left))
                say(pid, "You're IT now - catch the others!")
              else
                say(-1, string.format("%s found %s! %d still hidden.", k.names[hid], k.names[pid], left))
                say(pid, "Found! Now you seek too.")
              end
              break
            end
          end
        end
      end
      if k.mode == "hide" and now >= k.nextHint then
        k.nextHint = now + 60
        for sid, sc in pairs(cars) do
          if k.role[sid] == "seek" then
            local best
            for pid, c in pairs(cars) do
              if k.role[pid] == "hider" then local d = G.dist(sc, c) if not best or d < best then best = d end end
            end
            if best then say(sid, string.format("The nearest hider is %d m away.", math.floor(best / 10 + 0.5) * 10)) end
          end
        end
      end
    elseif k.mode == "derby" then
      for pid, c in pairs(cars) do
        if k.role[pid] == "in" then
          local a = k.anchor[pid]
          if not a or G.dist(a, c) > 3 or c.tim < a.tim then
            k.anchor[pid], k.warned[pid] = { x = c.x, y = c.y, z = c.z, tim = c.tim }, nil
          else
            local still = c.tim - a.tim
            if still >= G.DERBY_STILL then
              G.partyDrop(pid, "stopped moving and is out")
            elseif still >= 8 and not k.warned[pid] then
              k.warned[pid] = true
              say(pid, string.format("Keep moving! You're out in %d seconds.", math.ceil(G.DERBY_STILL - still)))
            end
          end
        end
      end
    else
      if now ~= k.lastSec then
        k.lastSec = now
        local on = {}
        for pid, c in pairs(cars) do
          if k.role[pid] == "on" and G.dist(c, k.hill) <= G.HILL_RADIUS then on[#on + 1] = pid end
        end
        k.holder = #on == 1 and on[1] or nil
        k.contested = #on > 1
        if k.holder then
          local pid = k.holder
          k.score[pid] = k.score[pid] + 1
          if k.score[pid] == 30 then say(-1, string.format("%s has 30 points on the hill!", k.names[pid])) end
          if k.score[pid] >= G.HILL_POINTS then return G.partyEnd(k, now) end
        end
      end
    end
  end
  if not G.party then return end
  local left = k.endT - now
  if k.state == "on" and left > 0 and left ~= k.toldLeft and (left == 60 or left == 10 or left % 300 == 0) then
    k.toldLeft = left
    say(-1, string.format("%s: %s left.", G.PARTY[k.mode].title, fmtLeft(left)))
  end
  if k.state ~= "on" then return end
  if k.mode == "tag" and G.partyCount("runner") == 0 then return G.partyEnd(k, now) end
  if k.mode == "hide" and G.partyCount("hider") == 0 then return G.partyEnd(k, now) end
  if (k.mode == "tag" and G.partyCount("it") == 0) or (k.mode == "hide" and G.partyCount("seek") == 0) then return G.partyEnd(k, now) end
  if k.mode == "derby" and G.partyCount("in") <= 1 then return G.partyEnd(k, now) end
  if k.mode == "koth" and G.partyCount("on") == 0 then G.party = nil say(-1, "King of the hill is over - nobody is left.") return end
  if now >= k.endT then return G.partyEnd(k, now) end
end

function G.partyEnd(k, now)
  G.party = nil
  local function names(role)
    local out = {}
    for pid, r in pairs(k.role) do if r == role then out[#out + 1] = k.names[pid] end end
    table.sort(out)
    return out
  end
  local side, winners, rank = "", {}, {}
  local played = math.max(0, now - (k.headT or now))
  if k.mode == "tag" then
    winners = names("runner")
    if #winners > 0 then
      side = "runners"
      say(-1, "Infection is over! Still free: " .. table.concat(winners, ", ") .. ".")
      for _, n in ipairs(winners) do G.give(n, "tag_survivor") end
    else
      side, winners = "it", { k.first }
      say(-1, string.format("Everyone was caught in %s! %s started it.", fmtLeft(played), k.first))
    end
  elseif k.mode == "hide" then
    winners = names("hider")
    if #winners > 0 then
      side = "hiders"
      say(-1, "Hide and seek is over! Never found: " .. table.concat(winners, ", ") .. ".")
      for _, n in ipairs(winners) do G.give(n, "hide_win") end
    else
      side, winners = "seekers", names("seek")
      say(-1, string.format("The seekers found everyone in %s!", fmtLeft(played)))
    end
  elseif k.mode == "derby" then
    side, winners = "last", names("in")
    if #winners == 1 then
      say(-1, winners[1] .. " is the last one standing - demolition derby won!")
      G.give(winners[1], "derby_win")
    elseif #winners > 1 then
      say(-1, "Time's up! Still going: " .. table.concat(winners, ", ") .. ".")
    else
      say(-1, "Demolition derby is over - nobody is left.")
    end
    for i = #(k.outOrder or {}), 1, -1 do rank[#rank + 1] = { name = k.outOrder[i] } end
    for i = #winners, 1, -1 do table.insert(rank, 1, { name = winners[i] }) end
  else
    side = "hill"
    for pid, s in pairs(k.score) do rank[#rank + 1] = { name = k.names[pid], v = s } end
    table.sort(rank, function(a, b) if a.v ~= b.v then return a.v > b.v end return a.name < b.name end)
    if rank[1] and rank[1].v > 0 then
      winners = { rank[1].name }
      say(-1, string.format("%s is the king of the hill with %d points!", rank[1].name, rank[1].v))
      G.give(rank[1].name, "koth_win")
    else
      say(-1, "King of the hill is over - nobody held the hill.")
    end
  end
  local function list(t) local o = {} for _, n in ipairs(t) do o[#o + 1] = G.json(n) end return "[" .. table.concat(o, ",") .. "]" end
  local log = {}
  for _, x in ipairs(k.log or {}) do log[#log + 1] = { by = x.by, who = x.who } end
  local rk = {}
  for _, r in ipairs(rank) do rk[#rk + 1] = r.v and { name = r.name, v = r.v } or { name = r.name } end
  event("party", string.format(',"mode":"%s","side":"%s","winners":%s,"players":%s,"seconds":%d,"minutes":%d,"by":"%s","log":%s,"rank":%s',
    k.mode, side, list(winners), list(k.players or {}), played, k.minutes, jsonEscape(k.byName),
    #log > 0 and G.json(log) or "[]", #rk > 0 and G.json(rk) or "[]"))
  local res = { kind = k.mode, byAdmin = k.byAdmin, secs = played, players = {}, winners = {} }
  for _, n in ipairs(k.players or {}) do res.players[#res.players + 1] = n end
  for _, n in ipairs(winners) do res.winners[#res.winners + 1] = n end
  if k.mode == "derby" then
    -- whoever is still going shares first place, then everyone who went out, the last one out first;
    -- two who went out in the same look are tied, so their order never hangs on which was checked first
    res.groups, res.zero = {}, {}
    if #winners > 0 then
      local g = {}
      for _, n in ipairs(winners) do g[#g + 1] = n end
      res.groups[1] = g
    end
    local lastT = nil
    for i = #(k.outOrder or {}), 1, -1 do
      local t = (k.outTick or {})[i]
      if t ~= nil and t == lastT then
        local g = res.groups[#res.groups]
        g[#g + 1] = k.outOrder[i]
      else
        res.groups[#res.groups + 1] = { k.outOrder[i] }
      end
      lastT = t
    end
  elseif k.mode == "koth" then
    -- by points; the same points is a tie, and no points is no place
    res.groups, res.zero = {}, {}
    local lastV = nil
    for _, r in ipairs(rank) do
      if r.v <= 0 then
        res.zero[#res.zero + 1] = r.name
      elseif r.v == lastV then
        local g = res.groups[#res.groups]
        g[#g + 1] = r.name
      else
        res.groups[#res.groups + 1] = { r.name }
        lastV = r.v
      end
    end
  end
  res.tag = k.champ
  G.emit(res)
end

-- on screen: the game's state for this player (the helper mod draws it)
function G.hudParty(pid, now)
  local k = G.party
  if not k then return nil end
  if k.state == "join" then
    if k.join[pid] then return { k = "party", m = k.mode, st = "join", left = math.max(0, k.untilT - now) } end
    return nil
  end
  local role = k.role and k.role[pid]
  if not role then return nil end
  local p = { k = "party", m = k.mode, st = k.state, role = role, left = math.max(0, k.endT - now) }
  if k.state == "head" then p.go = math.max(0, k.headT - now) end
  if k.mode == "tag" then p.n = G.partyCount("runner")
  elseif k.mode == "hide" then p.n = G.partyCount("hider")
  elseif k.mode == "derby" then
    p.n = G.partyCount("in")
    local a, c = k.anchor and k.anchor[pid], G.carOf(pid)
    if role == "in" and a and c and k.state == "on" then
      local still = c.tim - a.tim
      if still >= 5 then p.still = math.max(0, math.ceil(G.DERBY_STILL - still)) end
    end
  else
    p.cp, p.lbl, p.rad, p.me, p.need = { k.hill.x, k.hill.y, k.hill.z }, "HILL", G.HILL_RADIUS, k.score[pid] or 0, G.HILL_POINTS
    local best, bn = -1, ""
    for id, s in pairs(k.score) do if s > best then best, bn = s, k.names[id] end end
    p.top, p.lead = best, bn
    p.hold = k.holder == pid and "me" or (k.contested and "many") or (k.holder and "other") or "none"
  end
  return p
end

G.hudCnrBeforeParty = G.hudCnr
function G.hudCnr(pid, now) return G.hudCnrBeforeParty(pid, now) or G.hudParty(pid, now) end

-- above the cars: who's IT, who's seeking, who's holding the hill
G.tagsBeforeParty = G.tagsJson
function G.tagsJson()
  local k = G.party
  if not (k and k.role and k.state ~= "join") then return G.tagsBeforeParty() end
  local list = {}
  for _, c in ipairs(G.cars) do
    local role = k.role[c.pid]
    local r = (role == "it" and "it") or (role == "seek" and "seek") or (k.holder == c.pid and "king") or nil
    if r then list[#list + 1] = { v = c.pid .. "-" .. c.vid, r = r } end
  end
  table.sort(list, function(a, b) return a.v < b.v end)
  return #list > 0 and G.json(list) or "[]"
end

G.inGameBeforeParty = G.inGame
function G.inGame(pid)
  local busy = G.inGameBeforeParty(pid)
  if busy then return busy end
  local k = G.party
  if k and k.role and k.role[pid] and k.role[pid] ~= "out" then return "a game" end
end

-- the live map and the stream overlay: the party game and the race standings
G.writeMapBeforeParty = G.writeMap
function G.writeMap(now)
  G.writeMapBeforeParty(now)
  local r, k = G.race, G.party
  if not r and not k then return end
  local f = U.open(G.F.map)
  local text = f and f:read("a") or ""
  if f then f:close() end
  if text:sub(-1) ~= "}" then return end
  local extra = {}
  if r and r.state ~= "join" then
    local rows = {}
    for pid, e in pairs(r.ent) do
      if e.start then
        rows[#rows + 1] = { n = e.name or G.pname(pid), pos = G.racePos(r, pid), lap = math.min(r.laps, e.lap + 1), done = e.done and true or false,
                            ms = e.done and e.ms or (e.lastMs or 0) }
      end
    end
    table.sort(rows, function(a, b) return a.pos < b.pos end)
    extra[#extra + 1] = '"standings":' .. (#rows > 0 and G.json(rows) or "[]")
  end
  if k then
    local p = { mode = k.mode, state = k.state, left = math.max(0, (k.endT or k.untilT or now) - now) }
    if k.role then
      local roles = {}
      for pid, role in pairs(k.role) do roles[#roles + 1] = { n = k.names[pid], r = role, s = k.score and k.score[pid] or nil } end
      table.sort(roles, function(a, b) return (a.s or 0) > (b.s or 0) or ((a.s or 0) == (b.s or 0) and a.n < b.n) end)
      p.players = roles
    end
    if k.hill then p.hill = { k.hill.x, k.hill.y } end
    extra[#extra + 1] = '"party":' .. G.json(p)
  end
  if #extra == 0 then return end
  local out = io.open(G.F.map .. ".tmp", "w")
  if not out then return end
  out:write(text:sub(1, -2) .. "," .. table.concat(extra, ",") .. "}")
  out:close()
  os.remove(G.F.map)
  os.rename(G.F.map .. ".tmp", G.F.map)
end

-- the timer: sample the cars while a party game is on, then run it
G.tickBeforeParty = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local k = G.party
  if k and not G.cfg[k.mode] then G.party, k = nil, nil end
  if k and k.state ~= "join" then G.needCars = true end
  G.tickBeforeParty(fromPlayer)
  G.needCars = false
  if G.party then G.partyTick(os.time()) end
end

local chatBeforeParty = esOnChat
function esOnChat(id, name, message)
  local cmd, arg = tostring(message or ""):match("^%s*/(%a+)%s*(.-)%s*$")
  cmd = cmd and cmd:lower()
  if cmd then
    local nm = (tostring(name or ""):gsub("[%c\t]", ""))
    G.readCfg(os.time())
    -- /tag is both Infection and the chat tags (Config -> Cars & chat): a configured tag, "off" or "none"
    -- goes to the chat tags, and so does every /tag while Infection is off. Plain /tag shows both helps.
    if cmd == "tag" then
      readExtras(os.time())
      local first = (arg:match("^(%S*)") or ""):upper()
      local chat = cfg.tag and (not G.cfg.tag or first == "OFF" or first == "NONE")
      for _, t in ipairs(cfg.tag and cfg.tags or {}) do if t == first then chat = true end end
      if chat then return chatBeforeParty(id, name, message) end
      if cfg.tag and first == "" then G.partyCmd("tag", id, nm, arg) return chatBeforeParty(id, name, message) end
    end
    local mode = (cmd == "tag" or cmd == "infection") and "tag" or (cmd == "derby") and "derby" or
      (cmd == "koth" or cmd == "hill") and "koth" or (cmd == "hide" or cmd == "hideandseek") and "hide" or nil
    if mode then return G.partyCmd(mode, id, nm, arg) end
    if G.party then
      local first = (arg:match("^(%S*)") or ""):lower()
      local starts = (cmd == "cnr" or cmd == "copsandrobbers") and first == "start" or
        (cmd == "race" or cmd == "races") and first ~= "" and first ~= "help" and first ~= "join" and first ~= "leave" and
        first ~= "cancel" and first ~= "stop" and first ~= "top"
      if starts then say(id, G.PARTY[G.party.mode].title .. " is on - one game at a time.") return 1 end
    end
  end
  return chatBeforeParty(id, name, message)
end

local leftBeforeParty = esMsgLeft
function esMsgLeft(id)
  leftBeforeParty(id)
  G.partyDrop(id, "left the server")
end

local resetBeforeParty = esOnReset
function esOnReset(pid, vid)
  resetBeforeParty(pid, vid)
  local k = G.party
  if k and k.mode == "derby" and k.state == "on" and k.role and k.role[pid] == "in" then G.partyDrop(pid, "reset and is out") end
end

local sugBeforeParty = sug.list
function sug.list(id)
  local out = sugBeforeParty(id)
  G.readCfg(os.time())
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.cfg.tag then add("tag", "start or join", "Infection") end
  if G.cfg.derby then add("derby", "start or join", "Demolition derby") end
  if G.cfg.koth then add("koth", "start or join", "King of the hill") end
  if G.cfg.hide then add("hide", "start or join", "Hide and seek") end
  return out
end

-- How long joining really takes: from "joining" (downloading the mods, loading the map) to
-- driving. Players who leave before that gave up waiting. The Mods page shows both. The roleplay background traffic
-- game's own loads (each restart too) are no player waiting: never counted.
local loadingSince = {}
local joiningBeforeWait = esOnJoin
function esOnJoin(id)
  loadingSince[id] = os.time()
  joiningBeforeWait(id)
end
local joinedBeforeWait = esOnJoined
function esOnJoined(id)
  local t = loadingSince[id]
  loadingSince[id] = nil
  if t and not (esRpBg and esRpBg(id)) then event("loaded", string.format(',"id":%d,"secs":%d', id, os.time() - t)) end
  joinedBeforeWait(id)
end
local leaveBeforeWait = esOnLeave
function esOnLeave(id)
  local t = loadingSince[id]
  loadingSince[id] = nil
  if t and not (esRpBg and esRpBg(id)) then event("gaveup", string.format(',"id":%d,"secs":%d', id, os.time() - t)) end
  leaveBeforeWait(id)
end

-- Discord members only (dashboard: Config -> Who can join). discord.txt lists the BeamMP names that
-- linked their Discord and have the role. Anyone else gets a code to type in the Discord (/link CODE):
-- only they see it, so it proves the name is theirs. Players on the allow-list and admins always get in.
local dgate = { at = -100, on = false, invite = "", names = {}, codes = {}, link = false }
local CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
local function readDiscordGate(t)
  if math.abs(t - dgate.at) < 10 then return end
  dgate.at = t
  local text = lap.capped(DIR .. "discord.txt", lap.CAP.list)
  dgate.on, dgate.invite, dgate.names, dgate.link = false, "", {}, false
  if not text then return end
  for line in text:gmatch("[^\n]+") do
    line = trim(line)
    local k, v = line:match("^(%a+)=(.*)$")
    if k == "on" then dgate.on = v == "on"
    elseif k == "invite" then dgate.invite = v
    elseif k == "link" then dgate.link = v == "on"         -- Discord role rewards (1.23): /discord gives a code
    elseif k == "name" and v ~= "" then dgate.names[v:lower()] = true end
  end
end
-- 1.23: the link codes come from the dashboard (linkcodes.txt, a pool made with Python's secrets module and
-- refilled), never from math.random: its stream follows the server's start second, so a player could work out
-- another player's code from two of his own. Each pool code goes to one name. Lines: pool= free, live= handed
-- out and not used yet, t= when the dashboard wrote the file (older than 15 minutes: it isn't running).
dgate.pool, dgate.live, dgate.given, dgate.stamp, dgate.pat = {}, {}, {}, 0, -100
G.dgate = dgate
function dgate.readPool(t)
  if math.abs(t - dgate.pat) < 10 then return end
  dgate.pat = t
  local text = lap.capped(DIR .. "linkcodes.txt", lap.CAP.list)
  dgate.pool, dgate.live, dgate.stamp = {}, {}, 0
  if not text then return end
  for line in text:gmatch("[^\n]+") do
    local k, v = trim(line):match("^(%a+)=(.*)$")
    if k == "t" then dgate.stamp = tonumber(v) or 0
    elseif (k == "pool" or k == "live") and #v == 6 and v:gsub("[" .. CODE_CHARS .. "]", "") == "" then
      if k == "pool" then dgate.pool[#dgate.pool + 1] = v end
      dgate.live[v] = true
    end
  end
  -- a code the dashboard took out (used, or 30 minutes old) never comes back: no need to remember it
  for c in pairs(dgate.given) do if not dgate.live[c] then dgate.given[c] = nil end end
end
-- The code for a name ("Discord members only", /discord and /event link): one per name, kept 25 minutes (the
-- dashboard accepts it for 30) while the dashboard still lists it. nil while there is no code to give: the
-- dashboard isn't running, or every code is handed out (it refills the pool within seconds).
function dgate.code(name, t)
  local l = name:lower()
  dgate.readPool(t)
  local c = dgate.codes[l]
  if c and t - c.t <= 1500 and dgate.live[c.code] then return c.code end
  -- codes the dashboard no longer accepts (30 minutes) go, so the table doesn't keep every name ever seen
  for k, v in pairs(dgate.codes) do
    if math.abs(t - v.t) > 1800 then dgate.codes[k] = nil end
  end
  if math.abs(t - dgate.stamp) > 900 then return nil end
  for _, p in ipairs(dgate.pool) do
    if not dgate.given[p] then
      dgate.given[p] = t
      dgate.codes[l] = { code = p, t = t }
      event("linkcode", string.format(',"name":"%s","code":"%s"', jsonEscape(name), p))
      return p
    end
  end
  return nil
end
local authBeforeDiscord = esOnAuth
function esOnAuth(name, role, isGuest, identifiers)
  local why = authBeforeDiscord(name, role, isGuest, identifiers)
  if why then return why end
  local t = os.time()
  readDiscordGate(t)
  if not dgate.on then return end
  name = tostring(name or "")
  local lname = name:lower()
  if isGuest then
    event("denied", string.format(',"name":"%s","guest":true', jsonEscape(name)))
    return "This server is for members of its Discord. Log in with your BeamMP account first."
  end
  if dgate.names[lname] or isAdmin(lname) then return end
  local on, listed = readAllowList()
  if listed[lname] then return end
  local code = dgate.code(name, t)
  event("denied", string.format(',"name":"%s","guest":false,"why":"discord"', jsonEscape(name)))
  local head = "This server is for members of its Discord" .. (dgate.invite ~= "" and (" (" .. dgate.invite .. ")") or "")
  if not code then return head .. ". Try again in a minute to get your link code." end
  return head .. ". In the Discord, type  /link " .. code .. "  then join again."
end

-- ------------------------------------------------------------------ credits and garage
-- Off until the owner switches it on (dashboard: Games -> Credits and garage). Players earn credits for
-- driving and for games, and spend them on the cars the owner put a price on; a car without a price
-- stays free. Everything is kept by the player's name, like every other stat here. Positions and race
-- times come from the players' games, so this is a game rule, not a security wall: the daily limits
-- are what bound a modified game. Drift scores, speed traps, records and solo laps never pay - except the
-- track of the week's weekly prizes, when the owner switches it on.
--   money.txt      written by the dashboard: on=on|off, the rewards and daily limits (key=value),
--                  admins_free=on|off and price=<model><TAB><credits> for each priced car
--   wallet.tsv     written here only: #v, #ops (the last owner change applied), #day, then one row each:
--                  name balance from_play from_games from_owner spent day_play day_games last_seen, then #end
--   garage.tsv     written here only: name model unix price_paid buy|gift, then #end
--   walletops.tsv  written by the dashboard: seq unix op name amount text by - the owner's changes,
--                  each applied once (also while credits are off, and when the server was stopped)
--   cosmetics.tsv  written here only: the titles and name colours players own and wear (section below)
-- A file without its #end line is damaged: then nothing is earned, locked or written until it is fixed.
G.F.money = DIR .. "money.txt"
G.F.wallet = DIR .. "wallet.tsv"
G.F.garage = DIR .. "garage.tsv"
G.F.ops = DIR .. "walletops.tsv"
G.F.looks = DIR .. "cosmetics.tsv"     -- titles and name colours (section below)
G.eco = {
  c = { on = false, admins_free = true, price = {}, nprice = 0 }, cfgAt = -1000,
  w = {}, nw = 0,           -- lower-case name -> wallet; how many wallets there are
  g = {},                   -- lower-case name -> { name =, n = how many cars, cars = { [model] = { t =, price =, how = } } }
  seq = 0, dayStr = "", dirty = false, savedAt = -1000, ready = false, paused = false, full = false, loadT = -1000,
  quote = {}, stamp = {}, win = {}, pos = {}, lockAt = {}, capSaid = {}, paidBadge = {},
  sampT = -1000, opsT = -1000,
  -- titles and name colours (section below): lower-case name -> { name =, n = how many, items = { ["title:<id>"] =
  -- { t =, price =, how = }, ["colour:<code>"] = {...} }, wt = worn title id, wc = colour code, ws = when chosen }.
  -- cdirty: cosmetics.tsv needs writing (every change sets dirty too, or save() never runs)
  k = {}, cdirty = false,
  -- the daily reward (1.27): lower-case name -> minutes of real driving today (memory only), and how many it takes
  dmin = {}, DAILY_MIN = 5,
  -- key = { default, lowest, highest }
  KEYS = { minute = { 1, 0, 20 }, race_finish = { 10, 0, 1000 }, race_win = { 25, 0, 1000 }, race_podium = { 10, 0, 1000 },
           cnr_play = { 10, 0, 1000 }, cnr_bust = { 15, 0, 1000 }, cnr_escape = { 25, 0, 1000 }, party_play = { 5, 0, 1000 },
           party_win = { 20, 0, 1000 }, badge = { 20, 0, 1000 }, start = { 0, 0, 10000 }, cap_play = { 240, 0, 100000 },
           cap_games = { 500, 0, 100000 },
           daily_amount = { 50, 1, 1000 }, streak_bonus = { 10, 0, 200 }, streak_days = { 7, 1, 30 } },
  MAX = { bal = 1000000000, wallets = 5000, cars = 200, prices = 300, price = 1000000, bytes = 4 * 1024 * 1024, ops = 262144 },
}

-- a whole number from lo to hi, or nil for anything else (text, not-a-number)
function G.eco.int(x, lo, hi)
  x = tonumber(x)
  if not x or x ~= x then return nil end
  return math.floor(math.max(lo, math.min(hi, x)))
end

-- a car's model as the prices and the garage keep it, or nil
function G.eco.model(m)
  m = trim(m):lower()
  if m == "" or #m > 80 or not m:match("^[%w_.%-]+$") then return nil end
  return m
end

-- a player's name as the wallet and the garage keep it, or nil
function G.eco.name(s)
  s = trim(U.clean(s, ""))
  if s == "" or #s > 60 or s:sub(1, 1) == "#" then return nil end
  return s
end

function G.eco.split(line)
  local p = {}
  for x in (line .. "\t"):gmatch("([^\t]*)\t") do p[#p + 1] = x end
  return p
end

function G.eco.readCfg(now)
  local e = G.eco
  if math.abs(now - e.cfgAt) < 10 then return end
  e.cfgAt = now
  local c = { on = false, admins_free = true, price = {}, nprice = 0, looks = false, titles = {}, tlist = {}, colours = {}, daily = false }
  for k, d in pairs(e.KEYS) do c[k] = d[1] end
  -- titles counted against the 40 (also one hidden by the chat filter), and the ids, texts and colours seen
  local ntitle, ids, texts, codes = 0, {}, {}, {}
  local f = U.open(G.F.money)
  if f then
    local text = f:read(65536) or ""
    f:close()
    if #text >= 65536 then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a price
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif k == "admins_free" then c.admins_free = v:lower() ~= "off"
      elseif k == "daily" then c.daily = v:lower() == "on"          -- the daily reward (1.27)
      elseif k == "price" then
        local m, n = v:match("^([^\t]+)\t%s*(%S+)$")
        m, n = m and G.eco.model(m), tonumber(n)
        if m and n and n == n and n >= 1 and not c.price[m] and c.nprice < e.MAX.prices then
          c.price[m], c.nprice = math.floor(math.min(e.MAX.price, n)), c.nprice + 1
        end
      elseif k == "looks" then c.looks = v:lower() == "on"
      elseif k == "title" then
        -- id, text, price (0 or none: not for sale, only an admin gives it). A title that breaks the rules
        -- (a staff word, a word from the chat filter...) is not in the list: not shown, sold or worn.
        local p = G.eco.split(v)
        local id, text = p[1], p[2] or ""
        if G.looks.okId(id) and not ids[id] and ntitle < G.looks.MAX.titles and G.looks.okTitle(text, true)
           and not texts[text:lower()] then
          ntitle, ids[id], texts[text:lower()] = ntitle + 1, true, true
          if G.looks.okTitle(text) then
            c.titles[id] = { text = text, price = G.eco.int(p[3], 0, e.MAX.price) or 0 }
            c.tlist[#c.tlist + 1] = id
          end
        end
      elseif k == "colour" then
        local p = G.eco.split(v)
        local n = G.eco.int(p[2], 0, e.MAX.price)
        if G.looks.COLOURS[p[1]] and not codes[p[1]] then
          codes[p[1]] = true
          if n and n >= 1 then c.colours[p[1]] = n end       -- 0 or none: not for sale, only an admin gives it
        end
      elseif e.KEYS[k] then
        local d = e.KEYS[k]
        c[k] = G.eco.int(v, d[2], d[3]) or d[1]
      end
    end
  end
  e.c = c
  if e.paused and math.abs(now - e.loadT) >= 10 then G.eco.load() end   -- a damaged file the owner fixed or removed
end

function G.eco.on()
  local e = G.eco
  e.readCfg(os.time())
  return (e.c.on and e.ready and not e.paused) and true or false
end

-- a file of ours: its text when it is complete, false when it isn't there, nil when it is damaged
function G.eco.slurp(path)
  local f = U.open(path)
  if not f then return false end
  local text = f:read(G.eco.MAX.bytes + 1) or ""
  f:close()
  if text:sub(1, 3) == "\239\187\191" then text = text:sub(4) end     -- saved by an editor with a BOM
  if #text > G.eco.MAX.bytes or not ("\n" .. text):match("\n#end[\r\n]*$") then return nil end
  return text
end

function G.eco.open(path)
  local text = G.eco.slurp(path)
  if text == false then
    local tmp = G.eco.slurp(path .. ".tmp")      -- the moment between removing the old file and putting the new one in place
    if tmp then return tmp end
  end
  return text
end

-- .tmp, then swapped in; true when it was written. The third failure in a row for a file (read-only, a folder
-- in its place) is told once: a line in the server log and a "saveerror" event the dashboard shows.
function G.eco.put(path, text)
  local f = io.open(path .. ".tmp", "w")
  local ok = false
  if f then
    f:write(U.rows(text))
    f:close()
    ok = os.rename(path .. ".tmp", path) and true or false
    if not ok then
      os.remove(path)
      ok = os.rename(path .. ".tmp", path) and true or false
    end
  end
  local fails = G.eco.fails or {}
  G.eco.fails = fails
  fails[path] = not ok and (fails[path] or 0) + 1 or nil
  if fails[path] == 3 then
    local file = path:match("[^/]+$") or path
    print("EasyServerStats: " .. file .. " can't be saved - check that it isn't read-only and isn't a folder")
    event("saveerror", string.format(',"file":"%s"', jsonEscape(file)))
  end
  return ok
end

-- At the start (and again once a damaged file is fixed): the wallets and the garage into memory.
function G.eco.load()
  local e = G.eco
  e.loadT = os.time()
  local wt, gt, kt = G.eco.open(G.F.wallet), G.eco.open(G.F.garage), G.eco.open(G.F.looks)
  if wt == nil or gt == nil or kt == nil then
    if not e.paused then
      local which = wt == nil and "wallet.tsv" or (gt == nil and "garage.tsv" or "cosmetics.tsv")
      event("moneyerror", string.format(',"file":"%s"', which))
      print("EasyServerStats: " .. which .. " is damaged - credits are paused until it is fixed or removed")
    end
    e.paused, e.ready = true, false
    return
  end
  local w, nw, g, seq, day = {}, 0, {}, 0, ""
  for line in (wt or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1] == "#ops" then seq = G.eco.int(p[2], 0, 2 ^ 53) or 0
    elseif p[1] == "#day" then day = (p[2] or ""):match("^%d%d%d%d%-%d%d%-%d%d$") or ""
    elseif p[1]:sub(1, 1) ~= "#" then
      local name = G.eco.name(p[1])
      if name and not w[name:lower()] and nw < e.MAX.wallets then
        local function n(i) return G.eco.int(p[i], 0, e.MAX.bal) or 0 end
        -- columns 10 and 11 (1.27): the day of the last daily reward and its streak; a 1.26 file has neither
        w[name:lower()] = { name = name, bal = n(2), play = n(3), games = n(4), owner = n(5), spent = n(6), dplay = n(7),
                            dgames = n(8), seen = G.eco.int(p[9], 0, 1e11) or 0,
                            dday = (p[10] or ""):match("^%d%d%d%d%-%d%d%-%d%d$") or "", streak = G.eco.int(p[11], 0, 100000) or 0 }
        nw = nw + 1
      end
    end
  end
  for line in (gt or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    local name, m = G.eco.name(p[1]), G.eco.model(p[2] or "")
    if name and m then
      local r = g[name:lower()] or { name = name, n = 0, cars = {} }
      if not r.cars[m] and r.n < e.MAX.cars then
        r.cars[m] = { t = G.eco.int(p[3], 0, 1e11) or 0, price = G.eco.int(p[4], 0, e.MAX.price) or 0, how = p[5] == "buy" and "buy" or "gift" }
        r.n = r.n + 1
      end
      g[name:lower()] = r
    end
  end
  e.w, e.nw, e.g, e.seq, e.dayStr = w, nw, g, seq, day
  e.k, e.cdirty = G.looks.parse(kt or ""), false
  e.paused, e.ready, e.dirty, e.full = false, true, false, false
  -- the first start with credits: the owner's changes from before are not applied, there is nothing to apply them to
  if wt == false then
    for _, o in ipairs(G.eco.readOps()) do if o.seq > e.seq then e.seq = o.seq end end
  end
  G.eco.day()
end

function G.eco.walletText()
  local e, out, keys = G.eco, { "#v\t1", string.format("#ops\t%d", G.eco.seq), "#day\t" .. G.eco.dayStr }, {}
  for k in pairs(e.w) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local r = e.w[k]
    out[#out + 1] = string.format("%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%s\t%d", r.name, r.bal, r.play, r.games, r.owner, r.spent, r.dplay,
      r.dgames, r.seen, r.dday or "", r.streak or 0)
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

function G.eco.garageText()
  local e, out, keys = G.eco, {}, {}
  for k in pairs(e.g) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local r, ms = e.g[k], {}
    for m in pairs(r.cars) do ms[#ms + 1] = m end
    table.sort(ms)
    for _, m in ipairs(ms) do
      local x = r.cars[m]
      out[#out + 1] = string.format("%s\t%s\t%d\t%d\t%s", r.name, m, x.t, x.price, x.how)
    end
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

-- at most every 10 seconds when something changed; at once (force) after a purchase or an owner's change
function G.eco.save(force)
  local e = G.eco
  if e.paused or not e.ready or not e.dirty then return end
  local now = os.time()
  if not force and math.abs(now - e.savedAt) < 10 then return end
  e.savedAt = now
  -- garage, titles, then the wallet: a crash in between gives a free item, never lost credits. cosmetics.tsv
  -- only once a title or colour changed (a server that never used them never gets the file); when it can't
  -- be written, the wallet isn't either, and the next save tries all three again.
  local ok = G.eco.put(G.F.garage, G.eco.garageText())
  if ok and e.cdirty then
    ok = G.eco.put(G.F.looks, G.eco.looksText())
    if ok then e.cdirty = false end
  end
  if ok and G.eco.put(G.F.wallet, G.eco.walletText()) then e.dirty = false end
end

-- A new day: yesterday's files are kept as wallet.bak.tsv / garage.bak.tsv (and cosmetics.bak.tsv) and the
-- daily limits start again.
function G.eco.day()
  local e = G.eco
  local d = os.date("%Y-%m-%d", os.time())
  -- credits off: nothing is written; the new day is taken in once they are switched on again (1.21.1)
  if d == e.dayStr or e.paused or not e.ready or not e.c.on then return end
  if e.dayStr ~= "" and next(e.k) then G.eco.put(DIR .. "cosmetics.bak.tsv", G.eco.looksText()) end
  -- nothing kept yet (credits never used here): no copies, and no files written just because a day began
  if e.dayStr ~= "" and (next(e.w) or next(e.g)) then
    G.eco.put(DIR .. "wallet.bak.tsv", G.eco.walletText())
    G.eco.put(DIR .. "garage.bak.tsv", G.eco.garageText())
    for _, r in pairs(e.w) do r.dplay, r.dgames = 0, 0 end
    e.dirty = true
  end
  e.dayStr, e.capSaid, e.dmin = d, {}, {}
end

function G.eco.wallet(name, create)
  local e = G.eco
  local l = name:lower()
  if e.w[l] or not create then return e.w[l] end
  -- only a name wallet.tsv gives back as it is: "#ops" would be a header line, and " Bob" would come
  -- back as "Bob" after a restart and take Bob's wallet
  if G.eco.name(name) ~= name then return nil end
  if e.nw >= e.MAX.wallets then
    if not e.full then e.full = true event("moneyfull") end
    return nil
  end
  local r = { name = name, bal = e.c.start, play = 0, games = 0, owner = e.c.start, spent = 0, dplay = 0, dgames = 0, seen = os.time(),
              dday = "", streak = 0 }
  e.w[l], e.nw, e.dirty = r, e.nw + 1, true
  return r
end

function G.eco.owns(lname, m)
  local r = G.eco.g[lname]
  return r and r.cars[m] ~= nil or false
end

-- a car into a player's garage; false when the garage is full
function G.eco.addCar(name, m, price, how)
  local e = G.eco
  local l = name:lower()
  local r = e.g[l] or { name = name, n = 0, cars = {} }
  if r.cars[m] then return true end
  if r.n >= e.MAX.cars then return false end
  r.cars[m], r.n = { t = os.time(), price = price, how = how }, r.n + 1
  e.g[l], e.dirty = r, true
  return true
end

-- Credits for a connected player who isn't a guest, up to today's limit. kind: "play" (driving),
-- "games", "chal" (a challenge: counted with games, but outside the daily limits), "daily" (the daily reward, 1.27: the same) or "bounty" (a bounty collected:
-- the same; it moves credits a player paid in, and bounties have their own daily limit). what: said to the player as "+20 credits (race)"; driving is paid without a word.
-- Returns what was paid.
function G.eco.pay(name, amount, kind, what)
  if G.rp and G.rp.isBgName and G.rp.isBgName(name) then return 0 end   -- the roleplay traffic game never earns
  local e = G.eco
  if type(name) ~= "string" or not G.eco.on() then return 0 end
  amount = G.eco.int(amount, 0, e.MAX.bal) or 0
  if amount <= 0 then return 0 end
  local pid = G.pidOf(name:lower())
  if pid == nil or G.isGuest(pid) then return 0 end
  G.eco.day()
  local r = G.eco.wallet(G.pname(pid), true)
  if not r then return 0 end
  r.name, r.seen, e.dirty = G.pname(pid), os.time(), true
  local cap, key = e.c.cap_games, "dgames"
  if kind == "play" then cap, key = e.c.cap_play, "dplay"
  elseif kind == "chal" or kind == "bounty" or kind == "daily" then cap, key = 0, nil end   -- a challenge pays once per day or week, a bounty is a transfer, the daily reward (1.27) has its own most: no daily limit
  local give = amount
  if cap > 0 then give = math.max(0, math.min(give, cap - r[key])) end
  give = math.max(0, math.min(give, e.MAX.bal - r.bal))
  if give > 0 then
    r.bal = r.bal + give
    if key then r[key] = r[key] + give end
    if kind == "play" then r.play = r.play + give else r.games = r.games + give end
    if what then say(pid, string.format("+%d credits (%s)", give, what)) end
  end
  if key then
    local said = r.name:lower() .. "\t" .. key
    if give < amount and cap > 0 and r[key] >= cap and e.capSaid[said] ~= e.dayStr then
      e.capSaid[said] = e.dayStr
      say(pid, kind == "play" and "You reached today's limit for credits from driving." or "You reached today's limit for credits from games.")
    end
  end
  return give
end

-- A fine (roleplay, 1.25.0): takes what the player has, up to amount, never below 0 (no debt); fines leave the game
-- (nobody receives them). Only a connected player who isn't a guest, while credits are on: else nil, and the caller
-- says "This is a warning.". Otherwise what was really taken (0 for an empty or missing wallet). Each fine taken is
-- an rpfine event with an id, so an admin can give it back from the dashboard. by: the officer's name, or nil.
function G.eco.charge(name, amount, why, by)
  local e = G.eco
  if type(name) ~= "string" or not G.eco.on() then return nil end
  local pid = G.pidOf(name:lower())
  if pid == nil or G.isGuest(pid) then return nil end
  amount = G.eco.int(amount, 0, e.MAX.bal) or 0
  G.eco.day()
  local r = e.w[G.pname(pid):lower()]
  local taken = r and math.min(amount, r.bal) or 0
  if taken <= 0 then return 0 end
  r.bal, r.spent, r.seen, e.dirty = r.bal - taken, r.spent + taken, os.time(), true
  event("rpfine", string.format(',"id":"%x%04x","name":"%s","n":%d,"why":"%s","by":"%s"', os.time(), math.random(0, 65535),
    jsonEscape(r.name), taken, jsonEscape(tostring(why or "")), jsonEscape(tostring(by or ""))))
  G.eco.save(false)
  return taken
end

-- A game ended (G.emit). Only what the server saw counts: who took part, the places and the time.
function G.eco.onResult(res)
  if not G.eco.on() then return end
  local c, got, n = G.eco.c, {}, #res.players
  local function add(name, x)
    if type(name) ~= "string" or name == "" or x <= 0 then return end
    local l = name:lower()
    got[l] = got[l] or { name = name, x = 0 }
    got[l].x = got[l].x + x
  end
  local what
  if res.kind == "race" then
    -- 2 drivers or more, 20 s or more; finishers without a place (flagged), DNF and leavers get nothing.
    -- Tied drivers share the lower place, like championship points.
    if n < 2 or res.secs < 20 then return end
    what = "race"
    local place = 0
    for _, g in ipairs(res.groups or {}) do
      local last = place + #g
      for _, name in ipairs(g) do
        add(name, c.race_finish)
        if last == 1 then add(name, c.race_win) elseif last <= 3 and n >= 4 then add(name, c.race_podium) end
      end
      place = last
    end
  elseif res.kind == "cnr" then
    if res.secs < 60 then return end
    what = "cops and robbers"
    for _, name in ipairs(res.players) do add(name, c.cnr_play) end
    for _, b in ipairs(res.busts or {}) do if type(b) == "table" then add(b.cop, c.cnr_bust) end end
    for _, name in ipairs(res.escaped or {}) do add(name, c.cnr_escape) end
  else
    if n < 2 or res.secs < 60 then return end
    what = "party game"
    for _, name in ipairs(res.players) do add(name, c.party_play) end
    local won = res.winners
    -- derby and king of the hill have places: only one player alone in first place won
    if res.groups then won = (res.groups[1] and #res.groups[1] == 1) and res.groups[1] or {} end
    for _, name in ipairs(won) do add(name, c.party_win) end
  end
  local keys = {}
  for l in pairs(got) do keys[#keys + 1] = l end
  table.sort(keys)
  for _, l in ipairs(keys) do G.eco.pay(got[l].name, got[l].x, "games", what) end
end

function G.eco.onBadge(name, id)
  if type(name) ~= "string" or not G.eco.on() then return end
  local k = name:lower() .. "\t" .. tostring(id)
  if G.eco.paidBadge[k] then return end
  G.eco.paidBadge[k] = true
  G.eco.pay(name, G.eco.c.badge, "games", "badge")
end

-- Every 5 seconds: did each player's car move 5 to 400 m since the last look? 6 of 12 looks in a minute pay.
function G.eco.drive()
  local e = G.eco
  local moved, pos = {}, {}
  for _, c in ipairs(G.cars) do
    local old = e.pos[c.key]
    pos[c.key] = { x = c.x, y = c.y, z = c.z }
    if old then
      local d = G.dist(old, c)
      if d >= 5 and d <= 400 then moved[c.pid] = true end
    end
  end
  e.pos = pos
  for pid in pairs(players()) do
    local w = e.win[pid] or { n = 0, m = 0 }
    w.n = w.n + 1
    if moved[pid] then w.m = w.m + 1 end
    if w.n >= 12 then
      if w.m >= 6 then
        G.eco.pay(G.pname(pid), e.c.minute, "play")
        -- the daily reward (1.27): this minute counts toward the 5; the day is taken in first, so a minute driven
        -- yesterday never counts for today. "at least": a player who drove before the reward was turned on gets it too
        local l = G.pname(pid):lower()
        G.eco.day()
        if l ~= "" then
          e.dmin[l] = (e.dmin[l] or 0) + 1
          if e.dmin[l] >= e.DAILY_MIN then G.eco.daily(pid) end
        end
      end
      w = { n = 0, m = 0 }
    end
    e.win[pid] = w
  end
end

-- The daily reward (1.27): once a day for each wallet, after DAILY_MIN minutes of real driving today. Each day in a
-- row pays streak_bonus more, up to streak_days; a missed day starts the streak again. Outside the daily limits,
-- counted with games. dday (YYYY-MM-DD) is kept in wallet.tsv with the credits, so leaving and joining never pays twice.
function G.eco.daily(pid)
  local e = G.eco
  if not G.eco.on() or not e.c.daily or G.isGuest(pid) then return end
  local name = G.pname(pid)
  if name == "" or (G.rp and G.rp.isBgName and G.rp.isBgName(name)) then return end
  G.eco.day()
  local today = e.dayStr
  if not today:match("^%d%d%d%d%-%d%d%-%d%d$") then return end
  local r = e.w[name:lower()]
  if r and (r.dday or "") >= today then return end     -- paid today already (also when the clock went back)
  r = r or G.eco.wallet(name, true)
  if not r then return end
  local streak, amount = G.eco.dailyNext(r)
  local give = G.eco.pay(name, amount, "daily")
  -- also when nothing could be paid (the balance is at its most): not tried again every minute
  r.dday, r.streak, e.dirty = today, streak, true
  if give > 0 then
    event("daily", string.format(',"name":"%s","n":%d,"streak":%d', jsonEscape(r.name), give, streak))
    if streak == 1 then say(pid, string.format("+%d credits: daily reward.", give))
    else say(pid, string.format("+%d credits: daily reward, day %d in a row.", give, streak)) end
  end
  G.eco.save(false)
end

-- A daily reward today for this wallet (or nil: none yet): the streak it would have, and what it pays (also /streak)
function G.eco.dailyNext(r)
  local e = G.eco
  local y, m, d = e.dayStr:match("^(%d%d%d%d)%-(%d%d)%-(%d%d)$")
  local streak = 1
  if y and r and r.dday and r.dday ~= "" then
    -- yesterday from noon of today, so a summer-time change never skips or repeats a day
    local yesterday = os.date("%Y-%m-%d", os.time({ year = tonumber(y), month = tonumber(m), day = tonumber(d) - 1, hour = 12 }))
    if r.dday == yesterday then streak = math.min((r.streak or 0) + 1, 100000) end
  end
  return streak, e.c.daily_amount + e.c.streak_bonus * (math.min(streak, e.c.streak_days) - 1)
end

-- the owner's changes (walletops.tsv), in order
function G.eco.readOps()
  local f = U.open(G.F.ops)
  if not f then return {} end
  local text = f:read(G.eco.MAX.ops) or ""
  f:close()
  if #text >= G.eco.MAX.ops then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a line
  local out = {}
  for line in text:gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    local seq = tonumber(p[1])
    -- all seven columns: a line the dashboard is still writing waits instead of being applied cut short
    if #p >= 7 and seq and seq == seq and seq >= 1 and seq < 2 ^ 53 and seq == math.floor(seq) then
      out[#out + 1] = { seq = math.floor(seq), op = p[3] or "", name = p[4] or "", amount = p[5] or "", text = p[6] or "", by = p[7] or "" }
    end
  end
  table.sort(out, function(a, b) return a.seq < b.seq end)
  return out
end

-- one owner's change; true when it was a valid one (a bad line is skipped)
function G.eco.apply(o)
  local e = G.eco
  local name = G.eco.name(o.name)
  local l = name and name:lower()
  local amount, text = 0, ""
  local pid = l and G.pidOf(l)
  if o.op == "give" or o.op == "take" then
    local n = tonumber(o.amount)
    if not name or not n or n ~= n or n < 1 or n > 1000000 then return false end
    amount = math.floor(n)
    if o.op == "give" then
      local r = G.eco.wallet(name, true)
      if not r then return false end
      amount = math.min(amount, e.MAX.bal - r.bal)
      r.bal, r.owner = r.bal + amount, r.owner + amount
      if pid and amount > 0 then say(pid, string.format("An admin gave you %d credits.", amount)) end
    else
      local r = e.w[l]
      amount = r and math.min(amount, r.bal) or 0
      -- what is taken beyond the admin and starting credits counts as spent, so the columns still add up
      local cut = r and math.min(r.owner, amount) or 0
      if r then r.bal, r.owner, r.spent = r.bal - amount, r.owner - cut, r.spent + amount - cut end
      if pid and amount > 0 then say(pid, string.format("An admin took %d credits.", amount)) end
    end
  elseif o.op == "car" or o.op == "uncar" then
    local m = G.eco.model(o.text)
    if not name or not m then return false end
    text = m
    if o.op == "car" then
      local had = G.eco.owns(l, m)
      if not G.eco.addCar(name, m, 0, "gift") then return false end
      if pid and not had then say(pid, string.format("An admin unlocked %s for you.", m)) end
    else
      local r = e.g[l]
      if r and r.cars[m] then r.cars[m], r.n = nil, r.n - 1 end
      if r and r.n <= 0 then e.g[l] = nil end
    end
  elseif o.op == "move" then
    local to = G.eco.name(o.text)
    if not name or not to or to:lower() == l then return false end
    text = to
    local tl = to:lower()
    local from, into = e.w[l], e.w[tl]
    if from and into then
      for _, k in ipairs({ "bal", "play", "games", "owner", "spent", "dplay", "dgames" }) do into[k] = math.min(e.MAX.bal, into[k] + from[k]) end
      into.seen = math.max(into.seen, from.seen)
      -- the daily reward (1.27): the later day and its streak, never the two added up (no second reward that day)
      local fd, td = from.dday or "", into.dday or ""
      if fd > td then into.dday, into.streak = fd, from.streak or 0
      elseif fd == td then into.streak = math.max(into.streak or 0, from.streak or 0) end
      e.w[l], e.nw = nil, e.nw - 1
    elseif from then
      from.name, e.w[tl], e.w[l] = to, from, nil
    end
    local gf = e.g[l]
    if gf then
      e.g[l] = nil
      for m, x in pairs(gf.cars) do
        local r = e.g[tl] or { name = to, n = 0, cars = {} }
        if not r.cars[m] and r.n < e.MAX.cars then r.cars[m], r.n = x, r.n + 1 end
        e.g[tl] = r
      end
    end
    G.looks.move(l, tl, to)
  elseif o.op == "forget" then
    if not name then return false end
    if e.w[l] then e.w[l], e.nw = nil, e.nw - 1 end
    e.g[l] = nil
    if e.k[l] then e.k[l], e.cdirty = nil, true end
  elseif o.op == "reset" then
    local w = o.text
    if w ~= "credits" and w ~= "cars" and w ~= "looks" and w ~= "all" then return false end
    text = w
    if w == "credits" or w == "all" then e.w, e.nw, e.full = {}, 0, false end
    if w == "cars" or w == "all" then e.g = {} end
    if (w == "looks" or w == "all") and next(e.k) then e.k, e.cdirty = {}, true end
  elseif o.op == "title" or o.op == "untitle" or o.op == "colour" or o.op == "uncolour" then
    -- only the name exactly as the files keep it: " Bob" must not hand Bob (or nobody) an item
    if not name or name ~= o.name then return false end
    local ok, got = G.looks.op(o.op, name, o.text, pid)
    if not ok then return false end
    text = got
  else
    return false
  end
  e.dirty = true
  event("moneyop", string.format(',"name":"%s","op":"%s","amount":%d,"text":"%s","by":"%s"', jsonEscape(name or ""), o.op, amount,
    jsonEscape(text), jsonEscape((o.by:gsub("%c", "")):sub(1, 60))))
  return true
end

function G.eco.ops()
  local e = G.eco
  if e.paused or not e.ready then return end
  local any = false
  for _, o in ipairs(G.eco.readOps()) do
    if o.seq > e.seq then
      e.seq, any = o.seq, true
      local ok, err = pcall(G.eco.apply, o)
      if not ok then print("EasyServerStats: an owner's money change failed: " .. tostring(err)) end
    end
  end
  if any then
    e.dirty = true
    G.eco.save(true)
  end
end

-- ---- the car lock
-- Every "jbm" (the car's model) in what the game sent, and the one at the top of it when BeamMP can read JSON.
function G.eco.models(data)
  local text, out, seen = tostring(data or ""), {}, {}
  local function add(m)
    if type(m) ~= "string" then return end
    -- no car's name has a backslash: an escape ("pick\u0075p") is a car the plain search can't read
    if m:find("\\", 1, true) then out.escaped = true return end
    m = m:lower():sub(1, 80)
    if m ~= "" and not seen[m] then seen[m] = true out[#out + 1] = m end
  end
  for m in text:gmatch('"jbm"%s*:%s*"([^"]*)"') do add(m) end
  -- the car at the top of the JSON, read the way a JSON reader does: also when the key or the name is written
  -- with escapes and this BeamMP has no JSON reader of its own. unread: there is JSON, but it isn't well-formed
  -- (readers differ on what they make of that) or its model isn't one a car can have.
  local top, sure = U.car(text)
  for _, m in ipairs(top) do add(m) end
  if not sure and text:find("{", 1, true) then out.unread = true end
  if type(Util) == "table" and type(Util.JsonDecode) == "function" then
    local at = text:find("{", 1, true)
    if at then
      local ok, t = pcall(Util.JsonDecode, text:sub(at))
      if ok and type(t) == "table" then add(t.jbm) end
    end
  end
  return out
end

-- blocked by the vehicle rules: those answer for the car, not the price
function G.eco.blocked(m)
  readVeh(os.time())
  if not veh.on then return false end
  return veh.block[m] ~= nil or (veh.only and not veh.allow[m])
end

function G.eco.locked(pid, data, spawning)
  local e = G.eco
  if not G.eco.on() or e.c.nprice == 0 then return false end
  local name = G.pname(pid)
  local l = name:lower()
  if e.c.admins_free and isAdmin(l) then return false end
  local models = G.eco.models(data)
  if #models == 0 or models.escaped or models.unread then
    if spawning or models.escaped or models.unread then
      say(pid, "This car can't be used here - the server couldn't tell which car it is.")
      return true
    end
    return false
  end
  local guest = G.isGuest(pid)
  -- a car the vehicle rules refuse is theirs to answer: they look at the car at the top of the packet (U.car).
  -- But they let admins through when "exempt" is on: then the price still counts
  local ruled = {}
  readVeh(os.time())
  if not (veh.exempt and isAdmin(l)) then
    for _, m in ipairs((U.car(data))) do
      if G.eco.blocked(m:lower()) then ruled[m:lower()] = true end
    end
  end
  for _, m in ipairs(models) do
    local price = e.c.price[m]
    if price and not ruled[m] and (guest or not G.eco.owns(l, m)) then
      local now = os.time()
      if math.abs(now - (e.lockAt[l] or -1000)) >= 60 then
        e.lockAt[l] = now
        event("carlock", string.format(',"name":"%s","jbm":"%s"', jsonEscape(name), jsonEscape(m)))
      end
      if guest then
        say(pid, string.format("\"%s\" is locked here and guests can't unlock cars.", m))
      else
        local r = e.w[l]
        say(pid, string.format("\"%s\" is locked here. It costs %d credits and you have %d. Type /buy %s to unlock it.", m, price, r and r.bal or 0, m))
      end
      return true
    end
  end
  return false
end

-- ---- chat: /money (/balance), /shop, /buy, /garage
-- priced cars this player can still unlock, cheapest first (cars the vehicle rules block are left out)
function G.eco.forSale(lname, q)
  local list = {}
  for m, p in pairs(G.eco.c.price) do
    if not G.eco.owns(lname, m) and not G.eco.blocked(m) and (q == "" or m:find(q, 1, true)) then list[#list + 1] = { m = m, p = p } end
  end
  table.sort(list, function(a, b) if a.p ~= b.p then return a.p < b.p end return a.m < b.m end)
  return list
end

function G.eco.cmd(id, cmd, arg)
  local e = G.eco
  local money = cmd == "money" or cmd == "balance"
  if not (money or cmd == "shop" or cmd == "buy" or cmd == "garage" or cmd == "streak") then return nil end
  if not G.eco.on() then
    if money or cmd == "streak" then say(id, "Credits are turned off on this server.") return 1 end
    return nil                       -- another plugin may have its own /shop, /buy or /garage
  end
  local now = os.time()
  if e.stamp[id] and math.abs(now - e.stamp[id]) < 2 then return 1 end
  e.stamp[id] = now
  local name = G.pname(id)
  if name == "" then return 1 end
  local l, guest = name:lower(), G.isGuest(id)
  local oq = trim((tostring(arg or ""):gsub("%c", ""))):sub(1, 40)     -- as typed: the answers echo it
  local q = oq:lower()
  -- titles and name colours (section below) before the cars: guests may look at the list, like at the cars
  if cmd == "shop" and (q == "titles" or q == "colours" or q == "colors") then
    return G.looks.shop(id, l, q == "titles" and "title" or "colour")
  end
  local lw, lq = q:match("^(%S+)%s*(.-)$")
  if cmd == "buy" and (lw == "title" or lw == "colour" or lw == "color") then
    local kind = lw == "title" and "title" or "colour"
    if not G.looks.on() then say(id, "Titles and name colours are turned off on this server.") return 1 end
    if guest then say(id, "Guests can't have titles or name colours - log in with your BeamMP account.") return 1 end
    if lq == "" then return G.looks.shop(id, l, kind) end
    -- the name as the player typed it: the title and colour lookups ignore case, "No title called" echoes it
    return G.looks.buy(id, name, kind, oq:match("^%S+%s*(.-)$") or lq, now)
  end
  local function noGuests() say(id, "Guests can't earn credits or buy cars - log in with your BeamMP account.") return 1 end
  -- /streak (1.27): the daily reward, and how much more driving it takes today
  if cmd == "streak" then
    if not e.c.daily then say(id, "There is no daily reward on this server.") return 1 end
    if guest then return noGuests() end
    G.eco.day()
    local r = e.w[l]
    if r and (r.dday or "") >= e.dayStr then
      if (r.streak or 0) >= 2 then say(id, string.format("You got today's daily reward. Your streak: %d days in a row.", r.streak))
      else say(id, "You got today's daily reward. Come back tomorrow to start a streak.") end
      return 1
    end
    local _, amount = G.eco.dailyNext(r)
    local left = math.max(1, e.DAILY_MIN - (e.dmin[l] or 0))
    if left == 1 then say(id, string.format("Drive for 1 more minute today to get your daily reward of %d credits.", amount))
    else say(id, string.format("Drive for %d more minutes today to get your daily reward of %d credits.", left, amount)) end
    return 1
  end
  if money then
    if q == "top" then
      local list = {}
      for _, r in pairs(e.w) do if r.bal > 0 then list[#list + 1] = r end end
      table.sort(list, function(a, b) if a.bal ~= b.bal then return a.bal > b.bal end return a.name:lower() < b.name:lower() end)
      local out = {}
      for i = 1, math.min(5, #list) do out[#out + 1] = i .. ") " .. list[i].name .. " " .. list[i].bal end
      say(id, "Most credits: " .. (#out > 0 and table.concat(out, "   ") or "none yet"))
      return 1
    end
    if guest then return noGuests() end
    G.eco.day()
    local r = e.w[l]
    local c = e.c
    if c.cap_play > 0 and c.cap_games > 0 then
      say(id, string.format("You have %d credits. Today: %d of %d from driving, %d of %d from games.", r and r.bal or 0,
        r and r.dplay or 0, c.cap_play, r and r.dgames or 0, c.cap_games))
    else
      say(id, string.format("You have %d credits.", r and r.bal or 0))
    end
    return 1
  end
  local function shop(filter)
    local list = G.eco.forSale(l, filter)
    if #list == 0 then say(id, "No cars are for sale here.") end
    local line = {}
    for i = 1, math.min(#list, 40) do
      line[#line + 1] = list[i].m .. " " .. list[i].p
      if #line == 8 or i == math.min(#list, 40) then say(id, "Cars you can unlock: " .. table.concat(line, ", ")) line = {} end
    end
    if filter == "" and G.looks.on() and G.looks.anyForSale() then say(id, "Titles and name colours: /shop titles, /shop colours") end
    return 1
  end
  if cmd == "shop" then return shop(q) end
  if guest then return noGuests() end
  if cmd == "garage" then
    local r, ms = e.g[l], {}
    for m in pairs(r and r.cars or {}) do ms[#ms + 1] = m end
    table.sort(ms)
    if #ms == 0 then say(id, "You haven't unlocked any cars yet. Type /shop to see what's for sale.") end
    local line = {}
    for i = 1, math.min(#ms, 40) do
      line[#line + 1] = ms[i]
      if #line == 8 or i == math.min(#ms, 40) then say(id, "Your cars: " .. table.concat(line, ", ")) line = {} end
    end
    G.looks.garage(id, l)
    return 1
  end
  -- /buy <car>: the first time says the price, the same again within 30 seconds buys it
  if q == "" then return shop("") end
  local exact, hits = nil, {}
  for m in pairs(e.c.price) do
    if not G.eco.blocked(m) then
      if m == q then exact = m end
      if m:find(q, 1, true) then hits[#hits + 1] = m end
    end
  end
  table.sort(hits)
  local m = exact or (#hits == 1 and hits[1]) or nil
  if not m then
    e.quote[id] = nil
    if #hits == 0 then say(id, string.format("No car called \"%s\" is for sale. Type /shop to see the list.", q))
    else say(id, "Which one? " .. table.concat(hits, ", ", 1, math.min(8, #hits))) end
    return 1
  end
  if G.eco.owns(l, m) then say(id, "You already own " .. m .. ".") return 1 end
  local price, r = e.c.price[m], e.w[l]
  local bal, qt = r and r.bal or 0, e.quote[id]
  if qt and qt.m == m and math.abs(now - qt.t) <= 30 then
    if qt.p ~= price then
      e.quote[id] = { m = m, p = price, t = now }
      say(id, string.format("The price of %s changed - it is %d credits now. Type /buy %s again to buy it.", m, price, m))
      return 1
    end
    e.quote[id] = nil
    if not r or bal < price then say(id, string.format("%s costs %d credits - you only have %d.", m, price, bal)) return 1 end
    if not G.eco.addCar(name, m, price, "buy") then say(id, "Your garage is full.") return 1 end
    r.bal, r.spent, r.name, r.seen, e.dirty = r.bal - price, r.spent + price, name, now, true
    event("buy", string.format(',"name":"%s","jbm":"%s","price":%d', jsonEscape(name), jsonEscape(m), price))
    G.eco.save(true)
    say(id, string.format("You bought %s for %d credits. You have %d left.", m, price, r.bal))
    return 1
  end
  if bal < price then
    e.quote[id] = nil
    say(id, string.format("%s costs %d credits - you only have %d.", m, price, bal))
    return 1
  end
  e.quote[id] = { m = m, p = price, t = now }
  say(id, string.format("%s costs %d credits and you have %d. Type /buy %s again within 30 seconds to buy it.", m, price, bal, m))
  return 1
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam)
G.onResult[#G.onResult + 1] = function(res) return G.eco.onResult(res) end
G.onBadge[#G.onBadge + 1] = function(name, id) return G.eco.onBadge(name, id) end

G.prev.ecoChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.eco.cmd(id, cmd:lower(), arg)
    if r then return r end
  end
  return G.prev.ecoChat(id, name, message, cmd, arg)
end

G.prev.ecoSug = sug.list
function sug.list(id)
  local out = G.prev.ecoSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.eco.on() then
    add("money", "", "Your credits")
    add("shop", "", "Cars you can unlock")
    add("buy", "car", "Unlock a car")
    add("garage", "", "Your cars")
    if G.eco.c.daily then add("streak", "", "Your daily reward streak") end
  end
  return out
end

G.prev.ecoLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.ecoLeft(id)
  local e = G.eco
  e.quote[id], e.stamp[id], e.win[id] = nil, nil, nil
  local r = e.w[G.pname(id):lower()]
  if r and e.ready and not e.paused then r.seen, e.dirty = os.time(), true end
end

G.prev.ecoSpawn = esVehSpawn
G.prev.ecoEdited = esVehEdited
function esVehSpawn(pid, vid, data)
  local ok, locked = pcall(G.eco.locked, pid, data, true)
  if ok and locked then return 1 end
  if not ok then print("EasyServerStats: the car lock failed: " .. tostring(locked)) end
  return G.prev.ecoSpawn(pid, vid, data)
end
function esVehEdited(pid, vid, data)
  local ok, locked = pcall(G.eco.locked, pid, data, false)
  if ok and locked then return 1 end
  if not ok then print("EasyServerStats: the car lock failed: " .. tostring(locked)) end
  return G.prev.ecoEdited(pid, vid, data)
end

-- the timer: one look at the cars every 5 seconds while credits are on, the owner's changes every 2 seconds
G.prev.ecoTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local e, now = G.eco, os.time()
  local look = G.eco.on() and (e.c.minute > 0 or e.c.daily) and math.abs(now - e.sampT) >= 5   -- 1.27: also for the daily reward
  if look then e.sampT, G.needCars = now, true end
  G.prev.ecoTick(fromPlayer)
  if look then G.eco.drive() end
  if math.abs(now - e.opsT) >= 2 then
    e.opsT = now
    G.eco.day()
    G.eco.ops()
  end
  G.eco.save(false)
end

-- (G.eco.load() runs after the titles section further down: it reads cosmetics.tsv with G.looks)

-- ------------------------------------------------------------------ public player pages
-- Off until the owner switches it on (dashboard: Games -> Public player pages), and then only for the
-- players who ask for it themselves with /profile on. The page is made by the dashboard; here a player
-- only says yes or no, and gets the link. Nothing here goes to events.log.
--   profiles.txt  written by the dashboard: mode=on|off, url=<the dashboard's address on the internet>, or
--                 url= (empty) while it can only be opened at home: then nobody is given a link
--   profiles.tsv  written here only: lower-case name, name, slug, on|off, unix time of the last change.
--                 The slug (10 letters and digits) is the page's address; it stays when a player turns
--                 the page off and on again. An unlisted link, not a secret.
G.F.profcfg = DIR .. "profiles.txt"
G.F.profiles = DIR .. "profiles.tsv"
G.prof = { c = { on = false, url = "" }, cfgAt = -1000, at = {}, stamp = {}, MAX = 5000, WAIT = 30,
           CHARS = "abcdefghijkmnpqrstuvwxyz23456789" }

function G.prof.readCfg(now)
  local p = G.prof
  if math.abs(now - p.cfgAt) < 10 then return p.c end
  p.cfgAt = now
  local c = { on = false, url = "" }
  local f = U.open(G.F.profcfg)
  if f then
    local text = f:read(4096) or ""
    f:close()
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "mode" then c.on = v:lower() == "on"
      elseif k == "url" and #v <= 120 and v:match("^https?://[%w%.%-:%[%]]+$") then c.url = v end
    end
  end
  p.c = c
  return c
end

-- every good row of profiles.tsv: lower-case name -> { lname, name, slug, on, t }, and how many there are
function G.prof.read()
  local rows, slugs, n = {}, {}, 0
  local f = U.open(G.F.profiles)
  if not f then return rows, 0 end
  local text = f:read(1048576) or ""
  f:close()
  for line in text:gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    local name, slug, t = G.eco.name(p[2]), p[3] or "", tonumber(p[5])
    if #p == 5 and name and p[1] == name:lower() and #slug == 10 and slug:match("^[a-z2-9]+$") and not slugs[slug]
       and (p[4] == "on" or p[4] == "off") and t and t == t and not rows[p[1]] and n < G.prof.MAX then
      rows[p[1]] = { lname = p[1], name = name, slug = slug, on = p[4] == "on", t = math.floor(math.max(0, math.min(t, 1e11))) }
      slugs[slug], n = true, n + 1
    end
  end
  return rows, n
end

function G.prof.write(rows)
  local keys, out = {}, {}
  for k in pairs(rows) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local r = rows[k]
    out[#out + 1] = string.format("%s\t%s\t%s\t%s\t%d\n", r.lname, r.name, r.slug, r.on and "on" or "off", r.t)
  end
  return G.eco.put(G.F.profiles, table.concat(out))
end

-- a new page address nobody in rows has, or nil
function G.prof.slug(rows)
  local used, C = {}, G.prof.CHARS
  for _, r in pairs(rows) do used[r.slug] = true end
  for _ = 1, 50 do
    local s = {}
    for i = 1, 10 do
      local k = math.random(1, #C)
      s[i] = C:sub(k, k)
    end
    s = table.concat(s)
    if not used[s] then return s end
  end
end

-- A player turns the page on or off: "ok", "same" (nothing to change), "off" (the owner has it off),
-- "guest", "noname", "wait" (changed less than 30 s ago), "full" or "fail" (the file can't be written).
function G.prof.set(pid, state)
  local p, now = G.prof, os.time()
  if not p.readCfg(now).on then return "off" end
  local name = G.eco.name(G.pname(pid))
  -- only the name as it is: " Bob" (trimmed to "Bob") must not turn Bob's page on or off
  if not name or name ~= G.pname(pid) then return "noname" end
  if G.isGuest(pid) then return "guest" end
  local l = name:lower()
  local rows, n = p.read()
  local r = rows[l]
  if (r and r.on or false) == (state == "on") then return "same" end
  if p.at[l] and math.abs(now - p.at[l]) < p.WAIT then return "wait" end
  if not r then
    if n >= p.MAX then           -- full: the page that was turned off longest ago makes room
      local old
      for k, x in pairs(rows) do
        if not x.on and (not old or x.t < rows[old].t or (x.t == rows[old].t and k < old)) then old = k end
      end
      if not old then return "full" end
      rows[old] = nil
    end
    r = { lname = l, slug = p.slug(rows) }
    if not r.slug then return "full" end
    rows[l] = r
  end
  r.name, r.on, r.t = name, state == "on", now
  if not p.write(rows) then
    print("EasyServerStats: couldn't write profiles.tsv")
    return "fail"
  end
  p.at[l] = now
  return "ok"
end

function G.prof.show(id)
  local p = G.prof
  local name = G.eco.name(G.pname(id))
  if not name or name ~= G.pname(id) or G.isGuest(id) then say(id, "Log in with a BeamMP account to get a public page.") return 1 end
  local r = (p.read())[name:lower()]
  if not (r and r.on) then say(id, "Your public page is off. Type /profile on to share your stats.") return 1 end
  local link = p.c.url ~= "" and (p.c.url .. "/player/" .. r.slug)
  if link then say(id, "Your public page is on: " .. link)
  else say(id, "Your public page is on. Ask the server owner for the link.") end
  return 1
end

-- /profile, /profile on, /profile off, /profile link
function G.prof.cmd(id, arg)
  local p, now = G.prof, os.time()
  if p.stamp[id] and math.abs(now - p.stamp[id]) < 2 then return 1 end   -- the file is read for each one
  p.stamp[id] = now
  if not p.readCfg(now).on then say(id, "Public pages are turned off on this server.") return 1 end
  local sub = trim(arg):lower():match("^(%S+)") or ""
  if sub == "on" or sub == "off" then
    local code = p.set(id, sub)
    if code == "guest" or code == "noname" then say(id, "Log in with a BeamMP account to get a public page.") return 1 end
    if code == "wait" then say(id, "Wait a moment before changing this again.") return 1 end
    if code == "full" then say(id, "The list of public pages is full.") return 1 end
    if sub == "off" and code ~= "fail" then say(id, "Your public page is off now.") return 1 end
    return p.show(id)
  end
  if sub == "" or sub == "link" then return p.show(id) end
  say(id, "/profile on, /profile off, /profile link")
  return 1
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam)
G.prev.profChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd and cmd:lower() == "profile" then return G.prof.cmd(id, arg) end
  return G.prev.profChat(id, name, message, cmd, arg)
end

G.prev.profSug = sug.list
function sug.list(id)
  local out = G.prev.profSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.prof.readCfg(os.time()).on then add("profile", "", "A public page with your stats") end
  return out
end

G.prev.profLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.profLeft(id)
  local p, now = G.prof, os.time()
  p.stamp[id] = nil
  for l, t in pairs(p.at) do
    if math.abs(now - t) >= p.WAIT then p.at[l] = nil end    -- the 30-second waits that are over
  end
end

-- ------------------------------------------------------------------ daily and weekly challenges
-- Off until the owner switches it on (dashboard: Games -> Daily and weekly challenges). Each day the
-- server picks a few challenges from the fixed list below, and each week a few more (the week starts on
-- Monday, server time). Targets and rewards are kept with the picks, so a change on the dashboard counts
-- from the next day or week. Only what the server saw counts: game results (G.emit) and its own looks at
-- the cars every 5 seconds. Each challenge completes once per day or week per player; the reward is paid
-- in credits when credits are on, outside the daily limits. Guests take part in nothing.
--   challenges.txt  written by the dashboard: on=on|off, daily=1-3, weekly=1-3, count=all|admins,
--                   item=<id><TAB>on|off<TAB>target<TAB>reward
--   challenges.tsv  written here only: #v, #day <date> <picks>, #week <Monday's date> <picks>, then one row
--                   each: name, d|w|t (today, this week, all time), id, progress, done (unix), track hashes,
--                   then #end. Picks are id:target:reward, comma separated.
-- A file without its #end line is damaged: then nothing is counted or written until it is fixed or the
-- dashboard starts the challenges again. Nothing in this section has a top-level local (Lua's limit).
G.F.chalcfg = DIR .. "challenges.txt"
G.F.chal = DIR .. "challenges.tsv"
G.chal = {
  c = { on = false, daily = 2, weekly = 2, count = "all", item = {} }, cfgAt = -1000,
  day = "", week = "", picks = { d = {}, w = {} },     -- picks.d = { { id =, target =, reward = }, ... }
  rows = {},            -- lower-case name -> { name =, d = { [id] = { p =, done = } }, w = { ..., set =, n = }, t = { n =, last = } }
  nplay = 0, ntot = 0,  -- players with today's or this week's progress; players with an all-time total
  ready = false, paused = false, dirty = false, full = false, savedAt = -1000, loadT = -1000, errSaid = false,
  pos = {}, sampT = -1000, drvT = -1000, rollT = -1000, stamp = {},
  -- id, period, kind, needs ("" / "race" / "cnr" / "derby" / "party"), default target, lowest, highest, default reward
  CAT = {
    { "d_km", "d", "km", "", 20, 1, 500, 30 },
    { "d_races", "d", "races", "race", 2, 1, 20, 30 },
    { "d_win", "d", "wins", "race", 1, 1, 10, 40 },
    { "d_party", "d", "party", "party", 2, 1, 20, 25 },
    { "d_derby", "d", "derby", "derby", 1, 1, 10, 25 },
    { "d_cnr", "d", "cnr", "cnr", 1, 1, 10, 25 },
    { "w_km", "w", "km", "", 150, 1, 5000, 150 },
    { "w_races", "w", "races", "race", 10, 1, 100, 120 },
    { "w_wins", "w", "wins", "race", 2, 1, 50, 150 },
    { "w_tracks", "w", "tracks", "race", 3, 2, 20, 120 },
    { "w_partywin", "w", "partywin", "party", 2, 1, 50, 120 },
    { "w_busts", "w", "busts", "cnr", 5, 1, 100, 120 },
    -- delivery jobs (1.23.0): picked only while delivery jobs are on
    { "d_jobs", "d", "jobs", "jobs", 2, 1, 20, 30 },
    { "w_jobs", "w", "jobs", "jobs", 10, 1, 100, 120 },
  },
  -- kind -> { the title for a target of 1, for more }: whole messages, so the chat can translate them
  TITLE = {
    km = { "Drive %d km", "Drive %d km" },
    races = { "Finish a race", "Finish %d races" },
    wins = { "Win a race", "Win %d races" },
    party = { "Play a party game", "Play %d party games" },
    derby = { "Finish a demolition derby", "Finish %d demolition derbies" },
    cnr = { "Play a round of cops and robbers", "Play %d rounds of cops and robbers" },
    tracks = { "Finish races on %d different tracks", "Finish races on %d different tracks" },
    partywin = { "Win a party game", "Win %d party games" },
    busts = { "Bust a robber", "Bust %d robbers" },
    jobs = { "Make a delivery", "Make %d deliveries" },
  },
  MAX = { bytes = 2 * 1024 * 1024, players = 2000, totals = 5000, tracks = 20, cfg = 16384, n = 2147483648 },
}
G.BADGES[#G.BADGES + 1] = { "chal_10", "Go-getter", "complete 10 challenges" }
G.BADGES[#G.BADGES + 1] = { "chal_50", "Never idle", "complete 50 challenges" }

-- the catalogue row of an id, or nil
function G.chal.cat(id)
  for _, r in ipairs(G.chal.CAT) do if r[1] == id then return r end end
end

-- a whole number from the files, from lo to hi, or nil: like G.eco.int, but hex and "inf" are not numbers
-- here either (the dashboard reads the same files the same way). Without an x or an n, tonumber takes plain
-- decimal numbers only. (Not a pattern with three "%d*" in a row: 2000 digits and then a letter took it half a
-- minute, and challenges.txt is read every 10 seconds.)
function G.chal.int(x, lo, hi)
  x = tostring(x or "")
  if x:find("[xXnN]") then return nil end
  return G.eco.int(x, lo, hi)
end

function G.chal.readCfg(now)
  local ch = G.chal
  if math.abs(now - ch.cfgAt) < 10 then return end
  ch.cfgAt = now
  local c = { on = false, daily = 2, weekly = 2, count = "all", item = {} }
  local f = U.open(G.F.chalcfg)
  if f then
    c.file = true                      -- the owner has set up challenges here: /daily and /weekly are ours
    local text = f:read(ch.MAX.cfg) or ""
    f:close()
    if #text >= ch.MAX.cfg then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a line
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif k == "daily" or k == "weekly" then c[k] = G.chal.int(v, 1, 3) or 2
      elseif k == "count" then c.count = v:lower() == "admins" and "admins" or "all"
      elseif k == "item" then
        local p = G.eco.split(v)
        local r = G.chal.cat(p[1])
        if r and not c.item[r[1]] then
          c.item[r[1]] = { on = (p[2] or ""):lower() ~= "off", target = G.chal.int(p[3], r[6], r[7]) or r[5],
                           reward = G.chal.int(p[4], 0, 1000) or r[8] }
        end
      end
    end
  end
  ch.c = c
  if ch.paused and math.abs(now - ch.loadT) >= 10 then G.chal.load() end   -- a damaged file that was fixed or removed
  -- a damaged file is told once per pause, and only while challenges are switched on (nothing is written while off)
  if ch.paused and c.on and not ch.errSaid then
    ch.errSaid = true
    event("chalerror", ',"file":"challenges.tsv"')
    print("EasyServerStats: challenges.tsv is damaged - challenges are paused until it is fixed or started again")
  end
end

function G.chal.on()
  local ch = G.chal
  ch.readCfg(os.time())
  return (ch.c.on and ch.ready and not ch.paused) and true or false
end

-- the file's text when it is complete, false when it isn't there, nil when it is damaged (too big, no #end)
function G.chal.slurp(path)
  -- Text mode on purpose (not U.open): the dashboard reads this file the same way, byte for byte (on Windows: CR LF
  -- as one character, a Ctrl-Z byte as the end), so both always agree on "damaged". A file cut short there has no
  -- #end line and is damaged for both - it is never read half.
  local f = io.open(path, "r")
  if not f then return false end
  local text = f:read(G.chal.MAX.bytes + 1) or ""
  f:close()
  if #text > G.chal.MAX.bytes or not ("\n" .. text):match("\n#end[\r\n]*$") then return nil end
  return text
end

-- "d_km:20:30,d_win:1:40" -> the picks, or nil when it is anything but a list a running period can go on with
function G.chal.readPicks(per, s)
  local out, seen = {}, {}
  if s == "" then return out end
  for x in (s .. ","):gmatch("([^,]*),") do
    local id, t, w = x:match("^([%w_]+):([^:]*):([^:]*)$")
    local r = id and G.chal.cat(id)
    if not r or r[2] ~= per or seen[id] or #out >= 3 then return nil end
    t, w = G.chal.int(t, r[6], r[7]), G.chal.int(w, 0, 1000)
    if not t or not w then return nil end
    seen[id] = true
    out[#out + 1] = { id = id, target = t, reward = w }
  end
  return out
end

function G.chal.pickText(list)
  local out = {}
  for _, pk in ipairs(list) do out[#out + 1] = string.format("%s:%d:%d", pk.id, pk.target, pk.reward) end
  return table.concat(out, ",")
end

-- At the start, and every 10 seconds while the file is damaged. Reads only: never writes a file or a log line.
function G.chal.load()
  local ch = G.chal
  ch.loadT = os.time()
  local text = G.chal.slurp(G.F.chal)
  if text == false then
    local tmp = G.chal.slurp(G.F.chal .. ".tmp")      -- the moment between removing the old file and putting the new one in place
    if tmp then text = tmp end
  end
  local day, week, picks, lines, bad = "", "", { d = {}, w = {} }, {}, text == nil
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1] == "#day" or p[1] == "#week" then
      local per = p[1] == "#day" and "d" or "w"
      local key = (p[2] or ""):match("^%d%d%d%d%-%d%d%-%d%d$")
      local list = G.chal.readPicks(per, p[3] or "")
      if (not key and (p[2] or "") ~= "") or not list then bad = true
      else
        if per == "d" then day = key or "" else week = key or "" end
        picks[per] = list
      end
    elseif p[1]:sub(1, 1) ~= "#" then lines[#lines + 1] = p end
  end
  if bad then
    if not ch.paused then ch.errSaid = false end
    ch.paused, ch.ready = true, false
    return
  end
  local rows, nplay, ntot = {}, 0, 0
  local function picked(per, id)
    for _, pk in ipairs(picks[per]) do if pk.id == id then return true end end
    return false
  end
  for _, p in ipairs(lines) do
    local name, per, id = p[1], p[2], p[3] or ""
    if G.eco.name(name) == name and (per == "d" or per == "w" or per == "t") then
      local l = name:lower()
      local r = rows[l] or { name = name, d = {}, w = {} }
      local active = next(r.d) ~= nil or next(r.w) ~= nil
      local num, done = G.chal.int(p[4], 0, ch.MAX.n) or 0, G.chal.int(p[5], 0, ch.MAX.n) or 0
      if per == "t" then
        if id == "all" and not r.t and ntot < ch.MAX.totals then
          r.t, ntot = { n = num, last = done }, ntot + 1
          rows[l] = r
        end
      elseif picked(per, id) and not r[per][id] and (active or nplay < ch.MAX.players) then
        local e = { p = num, done = done }
        if G.chal.cat(id)[3] == "tracks" then
          e.set, e.n = {}, 0
          for h in ((p[6] or "") .. ","):gmatch("([^,]*),") do
            h = h:lower()
            if h:match("^%x%x%x%x%x%x%x%x$") and not e.set[h] and e.n < ch.MAX.tracks then e.set[h], e.n = true, e.n + 1 end
          end
          e.p = e.n
        end
        r[per][id] = e
        if not active then nplay = nplay + 1 end
        rows[l] = r
      end
    end
  end
  ch.day, ch.week, ch.picks, ch.rows, ch.nplay, ch.ntot = day, week, picks, rows, nplay, ntot
  ch.paused, ch.ready, ch.dirty, ch.full, ch.errSaid = false, true, false, false, false
end

-- the whole file: rows by name, then today, this week, all time
function G.chal.text()
  local ch = G.chal
  local out, keys = { "#v\t1", "#day\t" .. ch.day .. "\t" .. G.chal.pickText(ch.picks.d),
                      "#week\t" .. ch.week .. "\t" .. G.chal.pickText(ch.picks.w) }, {}
  for k in pairs(ch.rows) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local r = ch.rows[k]
    for _, per in ipairs({ "d", "w" }) do
      local ids = {}
      for id in pairs(r[per]) do ids[#ids + 1] = id end
      table.sort(ids)
      for _, id in ipairs(ids) do
        local e, set = r[per][id], {}
        for h in pairs(e.set or {}) do set[#set + 1] = h end
        table.sort(set)
        out[#out + 1] = string.format("%s\t%s\t%s\t%d\t%d\t%s", r.name, per, id, e.p, e.done, table.concat(set, ","))
      end
    end
    if r.t then out[#out + 1] = string.format("%s\tt\tall\t%d\t%d\t", r.name, r.t.n, r.t.last) end
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

-- at most every 30 seconds when something changed; at once (force) after a completion or a new day or week
function G.chal.save(force)
  local ch = G.chal
  if not ch.c.on or ch.paused or not ch.ready or not ch.dirty then return end
  local now = os.time()
  if not force and math.abs(now - ch.savedAt) < 30 then return end
  ch.savedAt = now
  if G.eco.put(G.F.chal, G.chal.text()) then ch.dirty = false end
end

-- every date comes from os.date(fmt, os.time()), never os.date(fmt): the tests move os.time
function G.chal.dayKey(t) return os.date("%Y-%m-%d", t) end

-- the date of that week's Monday (noon keeps it clear of daylight saving changes)
function G.chal.weekKey(t)
  local d = os.date("*t", t)
  local back = (d.wday + 5) % 7
  return os.date("%Y-%m-%d", os.time({ year = d.year, month = d.month, day = d.day - back, hour = 12 }))
end

-- a fixed 31-bit number for a text (the pick's seed, and the tracks a player finished races on)
function G.chal.hash(s)
  local h = 0
  for i = 1, #s do h = (h * 31 + s:byte(i)) % 2147483647 end
  return h
end

-- is what the challenge needs switched on in games.txt?
function G.chal.needs(what)
  local c = G.cfg
  if what == "" then return true end
  if what == "jobs" then return (G.job and G.job.on()) and true or false end    -- delivery jobs (1.23.0)
  if what == "party" then return (c.tag or c.derby or c.koth or c.hide) and true or false end
  return c[what] and true or false
end

-- The challenges of one day ("d", date) or week ("w", Monday's date): always the same for the same date and
-- settings. No math.random: a fixed shuffle seeded with the date.
function G.chal.pick(per, key)
  local ch, list = G.chal, {}
  G.cfgNow()
  for _, r in ipairs(ch.CAT) do
    local it = ch.c.item[r[1]]
    if r[2] == per and (not it or it.on) and G.chal.needs(r[4]) then list[#list + 1] = r end
  end
  local n = math.min(per == "d" and ch.c.daily or ch.c.weekly, #list)
  local x = G.chal.hash(per .. key)
  for i = 1, n do
    x = (x * 1103515245 + 12345) % 2147483648
    local j = i + x % (#list - i + 1)
    list[i], list[j] = list[j], list[i]
  end
  local out = {}
  for i = 1, n do
    local r = list[i]
    local it = ch.c.item[r[1]]
    out[i] = { id = r[1], target = it and it.target or r[5], reward = it and it.reward or r[8] }
  end
  return out
end

-- a new day or week: yesterday's (last week's) progress goes, the totals stay
function G.chal.roll()
  local ch = G.chal
  if not ch.ready or ch.paused or not ch.c.on then return end
  local now = os.time()
  local keys = { d = G.chal.dayKey(now), w = G.chal.weekKey(now) }
  local changed = false
  for _, per in ipairs({ "d", "w" }) do
    if keys[per] ~= (per == "d" and ch.day or ch.week) then
      for _, r in pairs(ch.rows) do r[per] = {} end
      if per == "d" then ch.day = keys.d else ch.week = keys.w end
      ch.picks[per] = G.chal.pick(per, keys[per])
      local ids = {}
      for _, pk in ipairs(ch.picks[per]) do ids[#ids + 1] = '"' .. pk.id .. '"' end
      event("chalpick", string.format(',"period":"%s","key":"%s","ids":[%s]', per, keys[per], table.concat(ids, ",")))
      changed = true
    end
  end
  if not changed then return end
  local nplay = 0
  for l, r in pairs(ch.rows) do
    if next(r.d) or next(r.w) then nplay = nplay + 1 elseif not r.t then ch.rows[l] = nil end
  end
  ch.nplay, ch.dirty = nplay, true
  G.chal.save(true)
end

-- the row of a connected player who can take part (not a guest, a name the file gives back as it is), or nil
function G.chal.row(pid, create)
  if pid == nil or G.isGuest(pid) then return nil end
  local n = G.pname(pid)
  if n == "" or G.eco.name(n) ~= n then return nil end
  local ch, l = G.chal, n:lower()
  local r = ch.rows[l]
  if r then r.name = n return r end
  if not create then return nil end
  r = { name = n, d = {}, w = {} }
  ch.rows[l] = r
  return r
end

function G.chal.title(id, target)
  local t = G.chal.TITLE[G.chal.cat(id)[3]]
  return string.format(target == 1 and t[1] or t[2], target)
end

-- progress for a player: n more (metres for km), or a track for "tracks"
function G.chal.add(pid, kind, n, track)
  local ch, r = G.chal, nil
  for _, per in ipairs({ "d", "w" }) do
    for _, pk in ipairs(ch.picks[per]) do
      if G.chal.cat(pk.id)[3] == kind then
        r = r or G.chal.row(pid, true)
        if not r then return end
        local e = r[per][pk.id]
        if not e then
          if not next(r.d) and not next(r.w) then
            if ch.nplay >= ch.MAX.players then
              if not ch.full then ch.full = true event("chalfull") end
              if not r.t then ch.rows[r.name:lower()] = nil end   -- no empty row left behind for a player over the limit
              return
            end
            ch.nplay = ch.nplay + 1
          end
          e = { p = 0, done = 0 }
          if kind == "tracks" then e.set, e.n = {}, 0 end
          r[per][pk.id] = e
        end
        if e.done == 0 then
          if kind == "tracks" then
            if track and not e.set[track] and e.n < ch.MAX.tracks then e.set[track], e.n = true, e.n + 1 end
            e.p = e.n
          else
            e.p = math.min(ch.MAX.n, e.p + n)
          end
          ch.dirty = true
          if e.p >= (kind == "km" and pk.target * 1000 or pk.target) then G.chal.done(pid, r, per, pk, e) end
        end
      end
    end
  end
end

-- a challenge completed: everyone is told, the reward is paid, the totals and the badges
function G.chal.done(pid, r, per, pk, e)
  local ch, now = G.chal, os.time()
  e.done = now
  if not r.t then
    if ch.ntot >= ch.MAX.totals then         -- full: the total that was added to the longest ago makes room
      local oldL, oldT = nil, nil
      for l, x in pairs(ch.rows) do
        if x.t and (oldT == nil or x.t.last < oldT) then oldL, oldT = l, x.t.last end
      end
      if oldL then
        local x = ch.rows[oldL]
        x.t, ch.ntot = nil, ch.ntot - 1
        if not next(x.d) and not next(x.w) and x ~= r then ch.rows[oldL] = nil end
      end
    end
    r.t, ch.ntot = { n = 0, last = 0 }, ch.ntot + 1
  end
  r.t.n, r.t.last = math.min(ch.MAX.n, r.t.n + 1), now
  local title = G.chal.title(pk.id, pk.target)
  if per == "d" then say(-1, string.format("%s completed today's challenge: %s!", r.name, title))
  else say(-1, string.format("%s completed this week's challenge: %s!", r.name, title)) end
  local paid = 0
  if pk.reward > 0 then paid = G.eco.pay(r.name, pk.reward, "chal", "challenge") end
  event("chal", string.format(',"name":"%s","id":"%s","period":"%s","goal":%d,"reward":%d', jsonEscape(r.name), pk.id, per,
    pk.target, paid))
  if r.t.n >= 10 then G.give(r.name, "chal_10") end
  if r.t.n >= 50 then G.give(r.name, "chal_50") end
  local all = true
  for _, x in ipairs(ch.picks[per]) do
    local y = r[per][x.id]
    if not (y and y.done > 0) then all = false end
  end
  if all then
    if per == "d" then say(pid, "That's all of today's challenges - new ones tomorrow.")
    else say(pid, "That's all of this week's challenges - new ones on Monday.") end
  end
  ch.dirty = true
  G.chal.save(true)
  -- the reward goes to disk right after the completion (not up to 10 s later): a crash can't keep the "done"
  -- and lose the credits. The challenge first, so a crash in between never pays twice.
  if paid > 0 then G.eco.save(true) end
end

-- A game ended (G.emit): the same rules as credits, so nothing counts here that credits would refuse.
function G.chal.onResult(res)
  if not G.chal.on() then return end
  G.chal.roll()                               -- a game that ends just after midnight counts for the new day
  if G.chal.c.count == "admins" and not res.byAdmin then return end
  local n, seen = #res.players, {}
  local function who(name)                    -- a connected player who isn't a guest, once per game
    if type(name) ~= "string" or name == "" or seen[name:lower()] then return nil end
    local pid = G.pidOf(name:lower())
    if pid == nil or G.isGuest(pid) then return nil end
    seen[name:lower()] = true
    return pid
  end
  if res.kind == "race" then
    if n < 2 or res.secs < 20 then return end
    local track = res.what ~= "" and string.format("%08x", G.chal.hash(res.what:lower())) or nil
    local g1 = res.groups and res.groups[1]
    local won = (type(g1) == "table" and #g1 == 1) and g1[1] or nil
    for _, g in ipairs(res.groups or {}) do
      for _, name in ipairs(g) do
        local pid = who(name)
        if pid then
          G.chal.add(pid, "races", 1)
          if track then G.chal.add(pid, "tracks", 1, track) end
          if name == won then G.chal.add(pid, "wins", 1) end
        end
      end
    end
  elseif res.kind == "cnr" then
    if res.secs < 60 then return end
    local busts = {}
    for _, b in ipairs(res.busts or {}) do
      if type(b) == "table" and type(b.cop) == "string" then busts[b.cop:lower()] = (busts[b.cop:lower()] or 0) + 1 end
    end
    for _, name in ipairs(res.players) do
      local pid = who(name)
      if pid then
        G.chal.add(pid, "cnr", 1)
        if busts[name:lower()] then G.chal.add(pid, "busts", busts[name:lower()]) end
      end
    end
  elseif res.kind == "tag" or res.kind == "derby" or res.kind == "koth" or res.kind == "hide" then
    if n < 2 or res.secs < 60 then return end
    local won, wins = res.winners, {}
    -- derby and king of the hill have places: only one player alone in first place won (the credits rule)
    if res.groups then won = (res.groups[1] and #res.groups[1] == 1) and res.groups[1] or {} end
    for _, name in ipairs(won) do if type(name) == "string" then wins[name:lower()] = true end end
    for _, name in ipairs(res.players) do
      local pid = who(name)
      if pid then
        G.chal.add(pid, "party", 1)
        if res.kind == "derby" then G.chal.add(pid, "derby", 1) end
        if wins[name:lower()] then G.chal.add(pid, "partywin", 1) end
      end
    end
  end
end

-- is there a distance challenge that a connected player hasn't finished yet?
function G.chal.wantsKm()
  local ch = G.chal
  for _, per in ipairs({ "d", "w" }) do
    for _, pk in ipairs(ch.picks[per]) do
      if G.chal.cat(pk.id)[3] == "km" then
        for pid in pairs(players()) do
          local r = ch.rows[G.pname(pid):lower()]
          local e = r and r[per][pk.id]
          if not (e and e.done > 0) then return true end
        end
      end
    end
  end
  return false
end

-- Every 5 seconds: how far did each player's car go since the last look? A step of 5 to 400 m is driving;
-- a player with two cars gets the bigger step, not both.
function G.chal.drive()
  local ch, now = G.chal, os.time()
  local fresh = math.abs(now - ch.drvT) <= 7        -- the last look was the one before this: a gap is not a drive
  ch.drvT = now
  G.chal.roll()
  local best, pos = {}, {}
  for _, c in ipairs(G.cars) do
    local old = ch.pos[c.key]
    pos[c.key] = { x = c.x, y = c.y, z = c.z }
    if old and fresh then
      local d = G.dist(old, c)
      if d >= 5 and d <= 400 and d > (best[c.pid] or 0) then best[c.pid] = d end
    end
  end
  ch.pos = pos
  for pid, d in pairs(best) do G.chal.add(pid, "km", math.floor(d)) end
end

-- the list for /challenges, /daily or /weekly: one period
function G.chal.show(id, r, per, credits, now)
  local picks = G.chal.picks[per]
  local d = os.date("*t", now)
  d.hour, d.min, d.sec, d.isdst = 0, 0, 0, nil
  if per == "d" then
    if #picks == 0 then say(id, "No challenges today - the games they need are turned off.") return end
    d.day = d.day + 1
    local secs = os.time(d) - now
    if secs < 3600 then say(id, "Today's challenges - new ones in less than an hour:")
    else say(id, string.format("Today's challenges - new ones in %d h:", math.ceil(secs / 3600))) end
  else
    if #picks == 0 then say(id, "No challenges this week - the games they need are turned off.") return end
    d.day = d.day + 7 - (d.wday + 5) % 7                -- next Monday
    local days = math.ceil((os.time(d) - now) / 86400)
    if days <= 1 then say(id, "This week's challenges - new ones tomorrow:")
    else say(id, string.format("This week's challenges - new ones in %d days:", days)) end
  end
  for _, pk in ipairs(picks) do
    local e = r and r[per][pk.id]
    local title = G.chal.title(pk.id, pk.target)
    if e and e.done > 0 then say(id, string.format("Challenge: %s - done", title))
    else
      local p = e and e.p or 0
      if G.chal.cat(pk.id)[3] == "km" then p = p // 1000 end
      if credits and pk.reward > 0 then say(id, string.format("Challenge: %s - %d of %d (%d credits)", title, p, pk.target, pk.reward))
      else say(id, string.format("Challenge: %s - %d of %d", title, p, pk.target)) end
    end
  end
end

-- /challenges (/challenge): today's and this week's; /daily and /weekly: one of them
function G.chal.cmd(id, cmd, arg)
  local ch = G.chal
  local full = cmd == "challenges" or cmd == "challenge"
  if not (full or cmd == "daily" or cmd == "weekly") then return nil end
  if not G.chal.on() then
    -- 1.22.1: /daily and /weekly say so too once challenges.txt is there (the owner has used the Challenges card).
    -- With no challenges.txt they stay free: another plugin may have its own /daily or /weekly.
    if full or ch.c.file then say(id, "Challenges are turned off on this server.") return 1 end
    return nil
  end
  local now = os.time()
  if ch.stamp[id] and math.abs(now - ch.stamp[id]) < 2 then return 1 end
  ch.stamp[id] = now
  G.chal.roll()
  if G.isGuest(id) then say(id, "Guests can't do challenges - log in with your BeamMP account.") return 1 end
  local n = G.pname(id)
  if n == "" then return 1 end
  if G.eco.name(n) ~= n then say(id, "Challenges can't count for a name that starts or ends with a space.") return 1 end
  local r, credits = ch.rows[n:lower()], G.eco.on()
  if cmd ~= "weekly" then G.chal.show(id, r, "d", credits, now) end
  if cmd ~= "daily" then G.chal.show(id, r, "w", credits, now) end
  return 1
end

function G.chal.left(pid)
  local ch, pre = G.chal, tostring(pid) .. ":"
  ch.stamp[pid] = nil
  for k in pairs(ch.pos) do
    if k:sub(1, #pre) == pre then ch.pos[k] = nil end
  end
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam)
G.onResult[#G.onResult + 1] = function(res) return G.chal.onResult(res) end

G.prev.chalChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.chal.cmd(id, cmd:lower(), arg)
    if r then return r end
  end
  return G.prev.chalChat(id, name, message, cmd, arg)
end

G.prev.chalSug = sug.list
function sug.list(id)
  local out = G.prev.chalSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.chal.on() then add("challenges", "", "Daily and weekly challenges") end
  return out
end

G.prev.chalLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.chalLeft(id)
  G.chal.left(id)
end

-- the timer: one look at the cars every 5 seconds while a distance challenge is open, a new day or week
-- every 2 seconds, and the file at most every 30 seconds
G.prev.chalTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local ch, now = G.chal, os.time()
  local on = G.chal.on()
  local look = on and math.abs(now - ch.sampT) >= 5 and next(players()) ~= nil and G.chal.wantsKm()
  if look then ch.sampT, G.needCars = now, true end
  G.prev.chalTick(fromPlayer)
  if look then G.chal.drive() end
  if on and math.abs(now - ch.rollT) >= 2 then ch.rollT = now G.chal.roll() end
  if on then G.chal.save(false) end
end

G.chal.load()

-- ------------------------------------------------------------------ planned events: sign-up (/event)
-- Off until the owner turns it on (dashboard: Config -> Events -> Let players sign up). Players type
-- /event join 1 to sign up for an event; when it starts, the dashboard pings everyone who signed up and
-- linked their Discord. Nothing is written while it is off, and nothing goes to events.log.
--   signup.txt   written by the dashboard: mode=on|off, link=on|off (players can link their Discord),
--                max=<places>, event=<id> <start> <minutes> <map> <name>, skip=<id> <start>,
--                removed=<id>@<start> <lower-case name>, linked=<lower-case name>,
--                dc=<id>@<start> <Interested in Discord>, dname=<id>@<start> <name of one of them>
--   signups.tsv  written here only: #v 1, then <id> <start> <lower-case name> <name> <unix>, then #end
G.F.sucfg = DIR .. "signup.txt"
G.F.signups = DIR .. "signups.tsv"
G.su = { c = { on = false, link = false, max = 50, ev = {}, skip = {}, removed = {}, linked = {}, dc = {}, dname = {} },
         cfgAt = -1000, stamp = {}, at = {}, PER = 5, ROWS = 4000, WAIT = 10, BYTES = 524288, bad = false }

function G.su.id(x) return type(x) == "string" and #x >= 1 and #x <= 12 and x:match("^[a-z0-9]+$") ~= nil end
function G.su.occ(id, st) return id .. "@" .. string.format("%d", st) end

-- A name the dashboard can use as it is (its clean_player_name keeps letters, digits, _ . - and single
-- spaces): " Bob", "[TAG]Bob" or "Bob  Smith" would be listed here but never pinged. Bytes of non-ASCII
-- letters pass: Lua can't tell them from symbols, so the dashboard has the last word on those.
function G.su.okName(n)
  if type(n) ~= "string" or G.eco.name(n) ~= n or #n > 40 or n:find("  ", 1, true) then return false end
  for i = 1, #n do
    local b = n:byte(i)
    if b < 128 and not string.char(b):match("[%w_ .%-]") then return false end
  end
  return true
end

-- Told why this player can't sign up or link (true), or nothing (false). A guest has no account; a logged-in
-- player can still have a name the dashboard can't use (okName), and "log in" would be the wrong thing to say.
function G.su.cant(id, name)
  if G.isGuest(id) then say(id, "Log in with a BeamMP account to sign up.") return true end
  if not G.su.okName(name) then
    say(id, #tostring(name) > 40 and "Sign-up doesn't work with your name. It can have at most 40 characters." or
      "Sign-up doesn't work with your name. It can only have letters, numbers, single spaces and . _ -")
    return true
  end
  return false
end

-- "2d 4h", "3h 20m", "45m": players' time zones differ, so never a clock time
function G.su.left(secs)
  local m = math.max(1, math.ceil(secs / 60))
  local d, h = m // 1440, (m % 1440) // 60
  if d > 0 then return string.format("%dd %dh", d, h) end
  if h > 0 then return string.format("%dh %dm", h, m % 60) end
  return string.format("%dm", m)
end

function G.su.readCfg(now)
  local s = G.su
  if math.abs(now - s.cfgAt) < 10 then return s.c end
  s.cfgAt = now
  local c = { on = false, link = false, max = 50, ev = {}, skip = {}, removed = {}, linked = {}, dc = {}, dname = {} }
  local f = U.open(G.F.sucfg)
  if f then
    -- up to 2000 linked names, 500 removed and 1000 Discord names fit in 256 KB (64 KB cut the linked list short,
    -- and a cut line could name a player who isn't linked); a line cut at the limit is dropped
    local text = f:read(262145) or ""
    f:close()
    if #text > 262144 then text = text:sub(1, 262144):match("^(.*\n)") or "" end
    local n = { skip = 0, removed = 0, linked = 0, dc = 0, dname = 0 }
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^(%a+)=(.*)$")
      if k == "mode" then c.on = v == "on"
      elseif k == "link" then c.link = v == "on"
      elseif k == "max" then
        local m = v:match("^%d+$") and tonumber(v)
        if m and m >= 2 and m <= 200 then c.max = m end
      elseif k == "event" and #c.ev < 20 then
        local p = G.eco.split(v)
        if #p == 5 and s.id(p[1]) and p[2]:match("^%d+$") and #p[2] <= 11 and p[3]:match("^%d+$") and #p[3] <= 4 then
          c.ev[#c.ev + 1] = { id = p[1], st = tonumber(p[2]), min = tonumber(p[3]), map = p[4],
                              name = (p[5] ~= "" and p[5] or p[1]):sub(1, 240) }   -- 60 letters (the dashboard cuts)
        end
      elseif k == "skip" and n.skip < 240 then
        local id, st = v:match("^([a-z0-9]+)\t(%d+)$")
        if id and s.id(id) and #st <= 11 then c.skip[id .. "@" .. st] = true n.skip = n.skip + 1 end
      elseif k == "removed" and n.removed < 500 then
        local o, l = v:match("^([a-z0-9]+@%d+)\t(.+)$")
        if o then c.removed[o .. "\t" .. l] = true n.removed = n.removed + 1 end
      elseif k == "linked" and n.linked < 2000 and v ~= "" then
        c.linked[v] = true n.linked = n.linked + 1
      elseif k == "dc" and n.dc < 20 then
        local o, x = v:match("^([a-z0-9]+@%d+)\t(%d+)$")
        if o and #x <= 6 then c.dc[o] = tonumber(x) n.dc = n.dc + 1 end
      elseif k == "dname" and n.dname < 1000 then
        local o, x = v:match("^([a-z0-9]+@%d+)\t(.+)$")
        x = x and G.eco.name(x)
        if o and x and #x <= 40 then
          c.dname[o] = c.dname[o] or {}
          if #c.dname[o] < 50 then c.dname[o][#c.dname[o] + 1] = x n.dname = n.dname + 1 end
        end
      end
    end
  end
  table.sort(c.ev, function(a, b) return a.st < b.st or (a.st == b.st and a.id < b.id) end)
  s.c = c
  return c
end

-- signups.tsv as text: false (no file), nil (too big or cut off before #end) or the text
function G.su.slurp(path)
  local f = U.open(path)
  if not f then return false end
  local text = f:read(G.su.BYTES + 1) or ""
  f:close()
  if #text > G.su.BYTES or not ("\n" .. text):match("\n#end[\r\n]*$") then return nil end
  return text
end

-- every good row: { id, st, l, name, t }, or nil while the file is damaged (sign-up is paused then)
function G.su.read()
  local s = G.su
  local text = s.slurp(G.F.signups)
  if text == false then text = s.slurp(G.F.signups .. ".tmp") or "" end   -- between removing the old one and the new one
  if text == nil then
    if not s.bad then print("EasyServerStats: signups.tsv is damaged - sign-up is paused until it is removed") end
    s.bad = true
    return nil
  end
  s.bad = false
  local rows = {}
  for line in text:gmatch("[^\r\n]+") do
    if line:sub(1, 1) ~= "#" and #rows < s.ROWS then
      local p = G.eco.split(line)
      if #p == 5 and s.id(p[1]) and p[2]:match("^%d+$") and #p[2] <= 11 and p[5]:match("^%d+$") and #p[5] <= 11
         and p[4] ~= "" and p[3] == p[4]:lower() then
        rows[#rows + 1] = { id = p[1], st = tonumber(p[2]), l = p[3], name = p[4], t = tonumber(p[5]) }
      end
    end
  end
  return rows
end

-- Before every write: drop what is over (12 hours after the start), skipped, removed, or of an event that is
-- gone or paused; follow an event whose time changed before it started; one row per name and occurrence.
function G.su.prune(rows, now, c)
  local open, keep, seen = {}, {}, {}
  for _, e in ipairs(c.ev) do open[e.id] = e.st end
  table.sort(rows, function(a, b)            -- oldest first: of two rows for one name, the older one stays
    if a.t ~= b.t then return a.t < b.t end
    if a.st ~= b.st then return a.st < b.st end
    if a.id ~= b.id then return a.id < b.id end
    return a.l < b.l
  end)
  for _, r in ipairs(rows) do
    local o = G.su.occ(r.id, r.st)
    local st = open[r.id]
    if r.st >= now - 43200 and not c.skip[o] and not c.removed[o .. "\t" .. r.l] and (st or r.st <= now) then
      if st and st ~= r.st and r.st > now then r.st = st o = G.su.occ(r.id, st) end      -- moved
      if not c.removed[o .. "\t" .. r.l] and not seen[o .. "\t" .. r.l] then
        seen[o .. "\t" .. r.l] = true
        keep[#keep + 1] = r
      end
    end
  end
  while #keep > G.su.ROWS do table.remove(keep, 1) end
  return keep
end

function G.su.write(rows)
  local out = { "#v\t1\n" }
  for _, r in ipairs(rows) do
    out[#out + 1] = string.format("%s\t%d\t%s\t%s\t%d\n", r.id, r.st, r.l, r.name, r.t)
  end
  out[#out + 1] = "#end\n"
  return G.eco.put(G.F.signups, table.concat(out))
end

function G.su.help(id)
  say(id, "/event join 1 - sign up. /event leave 1 - take your name off. /event who 1 - who is in.")
  return 1
end

-- /event link: a code to type in the Discord (/link CODE). The same codes as "Discord members only".
function G.su.link(id)
  local name = G.pname(id)
  if G.su.cant(id, name) then return 1 end
  if not G.su.c.link then say(id, "Linking with Discord isn't set up on this server.") return 1 end
  local l, t = name:lower(), os.time()
  if G.su.c.linked[l] then say(id, "Your Discord is already linked. You'll get a ping for the events you sign up for.") return 1 end
  G.dr.say(id, name, t)
  return 1
end

-- /event, /event join|leave|who [n], /event link, /event help
function G.su.cmd(id, arg)
  local s, now = G.su, os.time()
  if s.stamp[id] and math.abs(now - s.stamp[id]) < 2 then return 1 end   -- every command reads the files
  s.stamp[id] = now
  local c = s.readCfg(now)
  if not c.on then say(id, "Event sign-up is turned off on this server.") return 1 end
  local w = {}
  for x in trim(arg or ""):gmatch("%S+") do w[#w + 1] = x end
  local sub = (w[1] or ""):lower()
  if sub == "link" then return s.link(id) end
  if sub ~= "" and sub ~= "list" and sub ~= "join" and sub ~= "leave" and sub ~= "who" then return s.help(id) end
  local name = G.pname(id)
  local l = name:lower()
  if (sub == "join" or sub == "leave") and s.cant(id, name) then return 1 end
  local open = {}
  for _, e in ipairs(c.ev) do if e.st > now then open[#open + 1] = e end end
  if #open == 0 then say(id, "No events are planned right now.") return 1 end
  local rows = s.read()
  if not rows then say(id, "Sign-up isn't working right now. Tell the server's team.") return 1 end
  rows = s.prune(rows, now, c)
  local count, mine, nmine = {}, {}, 0
  for _, r in ipairs(rows) do
    local o = s.occ(r.id, r.st)
    count[o] = (count[o] or 0) + 1
    if r.l == l then
      mine[o] = true
      if r.st > now then nmine = nmine + 1 end
    end
  end
  if sub == "" or sub == "list" then
    for i = 1, math.min(5, #open) do
      local e = open[i]
      local o = s.occ(e.id, e.st)
      local n, d, left = count[o] or 0, c.dc[o] or 0, s.left(e.st - now)
      if d > 0 and mine[o] then
        say(id, string.format("%d) %s - in %s - %d signed up - %d on Discord (you're in)", i, e.name, left, n, d))
      elseif d > 0 then
        say(id, string.format("%d) %s - in %s - %d signed up - %d on Discord", i, e.name, left, n, d))
      elseif mine[o] then
        say(id, string.format("%d) %s - in %s - %d signed up (you're in)", i, e.name, left, n))
      else
        say(id, string.format("%d) %s - in %s - %d signed up", i, e.name, left, n))
      end
    end
    return s.help(id)
  end
  -- which event: the number given, else the next one (for leave: the next one you're in)
  local idx = 1
  if w[2] then
    idx = w[2]:match("^%d+$") and #w[2] <= 3 and tonumber(w[2])
    if not idx or idx < 1 or idx > #open then
      say(id, string.format("There's no event %s. Type /event to see the list.", w[2]:sub(1, 12)))
      return 1
    end
    if w[3] and sub ~= "who" then say(id, "You can only sign yourself up.") return 1 end
  elseif sub == "leave" then
    for i, e in ipairs(open) do if mine[s.occ(e.id, e.st)] then idx = i break end end
  end
  local e = open[idx]
  local o = s.occ(e.id, e.st)
  if sub == "who" then
    local names = {}
    for _, r in ipairs(rows) do if s.occ(r.id, r.st) == o then names[#names + 1] = r.name end end
    for _, x in ipairs(c.dname[o] or {}) do names[#names + 1] = x .. " (Discord)" end
    if #names == 0 then say(id, string.format("Nobody has signed up for %s yet.", e.name)) return 1 end
    local shown = {}
    for i = 1, math.min(20, #names) do shown[i] = names[i] end
    say(id, string.format("Signed up for %s: %s", e.name, table.concat(shown, ", ")))
    if #names > 20 then say(id, string.format("and %d more.", #names - 20)) end
    return 1
  end
  if sub == "join" then
    if c.removed[o .. "\t" .. l] then say(id, string.format("You can't sign up for %s. Ask the server's team.", e.name)) return 1 end
    if mine[o] then say(id, string.format("You're already signed up for %s.", e.name)) return 1 end
  elseif not mine[o] then
    say(id, string.format("You're not signed up for %s.", e.name))
    return 1
  end
  if s.at[l] and math.abs(now - s.at[l]) < s.WAIT then say(id, "Wait a moment before changing this again.") return 1 end
  if sub == "join" then
    if nmine >= s.PER then say(id, "You can sign up for at most 5 events at once.") return 1 end
    if (count[o] or 0) >= c.max then say(id, string.format("%s is full.", e.name)) return 1 end
    rows[#rows + 1] = { id = e.id, st = e.st, l = l, name = name, t = now }
  else
    local keep = {}
    for _, r in ipairs(rows) do if not (r.l == l and s.occ(r.id, r.st) == o) then keep[#keep + 1] = r end end
    rows = keep
  end
  if not s.write(rows) then
    print("EasyServerStats: couldn't write signups.tsv")
    say(id, "Sign-up isn't working right now. Tell the server's team.")
    return 1
  end
  s.at[l] = now
  if sub == "leave" then say(id, string.format("You're off the list for %s.", e.name)) return 1 end
  say(id, string.format("You're signed up for %s (in %s).", e.name, s.left(e.st - now)))
  if c.linked[l] then say(id, "You'll get a ping on Discord when it starts.")
  elseif c.link then say(id, "To get a ping on Discord, type /event link.") end
  return 1
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam)
G.prev.suChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local c = cmd:lower()
    if c == "event" or c == "events" then return G.su.cmd(id, arg) end
  end
  return G.prev.suChat(id, name, message, cmd, arg)
end

G.prev.suSug = sug.list
function sug.list(id)
  local out = G.prev.suSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.su.readCfg(os.time()).on then add("event", "join number", "Sign up for an event") end
  return out
end

G.prev.suLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.suLeft(id)
  local s, now = G.su, os.time()
  s.stamp[id] = nil
  for l, t in pairs(s.at) do
    if math.abs(now - t) >= s.WAIT then s.at[l] = nil end    -- the 10-second waits that are over
  end
end

-- ------------------------------------------------------------------ track of the week
-- Off until the owner switches it on (dashboard: Games -> Track of the week). Every Monday the dashboard picks
-- one race track (only it knows which maps are installed) and writes it to totw.txt; this section counts each
-- player's best lap on that track this week - one board per car class when classes were on at the start, else
-- one "All cars" board - and at the end of the week (Monday 00:00, the plugin's own clock) pays the first three
-- of each board in credits and gives the winners a badge. Solo laps never pay anywhere else.
--   totw.txt      written by the dashboard: on=on|off, first/second/third=<credits>, min=<drivers>, remind=<min>,
--                 week=<Monday>, track=<id>, seq=<n>, drop=<week><TAB><name> (an admin took that player off), and
--                 lists only the dashboard reads (maps, discord, public, pin, never, past)
--   totw.tsv      written here only: #v, #week week track seq class|all name map halfway(0|1) (or #week alone),
--                 then board name ms car unix, then #end
--   totwpast.tsv  written here only: #v, W week track name map mode late, R week board place name ms car paid
--                 drivers, then #end. The last 104 weeks.
-- A file without its #end line is damaged: totw.tsv then pauses the feature; a damaged totwpast.tsv only loses the
-- history. Nothing in this section has a top-level local (Lua's limit); laps reach it through lap.onWeek.
G.F.totwcfg = DIR .. "totw.txt"
G.F.totw = DIR .. "totw.tsv"
G.F.totwpast = DIR .. "totwpast.tsv"
G.totw = {
  c = { on = false, prize = { 250, 100, 50 }, min = 3, remind = 60, week = "", track = "", seq = 0, drop = {} }, cfgAt = -1000,
  week = "", track = "", seq = 0, mode = "all", tname = "", tmap = "", mid = false,
  rows = {}, nrows = 0,          -- board .. "\t" .. lower-case name -> { b =, name =, ms =, car =, t = }
  ready = false, paused = false, dirty = false, full = false, savedAt = -1000, loadT = -1000, errSaid = false,
  remT = -1000, rollT = -1000, leadT = -1000, stamp = {}, guestSaid = {}, dropSaid = {}, pastBad = false, gone = nil,
  MAX = { cfg = 16384, bytes = 512 * 1024, past = 256 * 1024, rows = 2000, weeks = 104, id = 32, n = 2147483648, drop = 50 },
  VMAX = 140,                    -- metres a second (504 km/h): a lap faster than this on average didn't happen
  LATE = 8 * 86400,              -- a week closed later than this after its end pays no prizes
  REMIND = { [0] = true, [30] = true, [60] = true, [120] = true },
}
G.BADGES[#G.BADGES + 1] = { "totw_win", "Weekly winner", "win the track of the week" }
G.BADGES[#G.BADGES + 1] = { "totw_5", "Track master", "win the track of the week 5 times" }

-- totw.txt, at most every 10 seconds. The keys read here come first in the file; a cut-off loses only the tail.
function G.totw.readCfg(now)
  local w = G.totw
  if math.abs(now - w.cfgAt) < 10 then return end
  w.cfgAt = now
  local c = { on = false, prize = { 250, 100, 50 }, min = 3, remind = 60, week = "", track = "", seq = 0, drop = {} }
  local text, ndrop = lap.capped(G.F.totwcfg, w.MAX.cfg), 0
  for line in (text or ""):gmatch("[^\r\n]+") do
    local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
    if k == "on" then c.on = v:lower() == "on"
    elseif k == "first" then c.prize[1] = G.chal.int(v, 0, 1000) or 250
    elseif k == "second" then c.prize[2] = G.chal.int(v, 0, 1000) or 100
    elseif k == "third" then c.prize[3] = G.chal.int(v, 0, 1000) or 50
    elseif k == "min" then c.min = G.chal.int(v, 2, 20) or 3
    elseif k == "remind" then
      local n = G.chal.int(v, 0, 1000)
      c.remind = (n and w.REMIND[n]) and n or 60
    elseif k == "week" then c.week = v:match("^%d%d%d%d%-%d%d%-%d%d$") or ""
    elseif k == "track" then c.track = (#v <= w.MAX.id and v:match("^[%w%-]+$")) or ""
    elseif k == "seq" then c.seq = G.chal.int(v, 1, 1000000) or 0
    elseif k == "drop" then
      local wk, nm = v:match("^(%d%d%d%d%-%d%d%-%d%d)\t(.+)$")
      nm = nm and G.eco.name(nm)
      if nm and ndrop < w.MAX.drop then
        ndrop = ndrop + 1
        c.drop[wk] = c.drop[wk] or {}
        c.drop[wk][nm:lower()] = true
      end
    end
  end
  w.c = c
  -- a player an admin took off: off the running board at once
  local gone = w.week ~= "" and c.drop[w.week]
  if gone then
    for key, r in pairs(w.rows) do
      if gone[r.name:lower()] then w.rows[key], w.nrows, w.dirty = nil, w.nrows - 1, true end
    end
  end
  if w.paused and math.abs(now - w.loadT) >= 10 then G.totw.load() end   -- a damaged file that was fixed or removed
  if w.paused and c.on and not w.errSaid then
    w.errSaid = true
    event("totwerror", ',"file":"totw.tsv"')
    print("EasyServerStats: totw.tsv is damaged - the track of the week is paused until it is fixed or started again")
  end
end

function G.totw.on()
  local w = G.totw
  w.readCfg(os.time())
  return (w.c.on and w.ready and not w.paused) and true or false
end

-- the file's text when it is complete, false when it isn't there, nil when it is damaged (too big, no #end)
function G.totw.slurp(path, cap)
  -- text mode on purpose, like G.chal.slurp: the dashboard reads this file the same way
  local f = io.open(path, "r")
  if not f then return false end
  local text = f:read(cap + 1) or ""
  f:close()
  if #text > cap or not ("\n" .. text):match("\n#end[\r\n]*$") then return nil end
  return text
end

-- At the start, and every 10 seconds while the file is damaged. Reads only: never writes a file or a log line.
function G.totw.load()
  local w = G.totw
  w.loadT = os.time()
  local text = G.totw.slurp(G.F.totw, w.MAX.bytes)
  if text == false then
    local tmp = G.totw.slurp(G.F.totw .. ".tmp", w.MAX.bytes)   -- the moment between removing the old file and the new one
    if tmp then text = tmp end
  end
  local bad, hdr, rows, n = text == nil, nil, {}, 0
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1] == "#week" then
      if (p[2] or "") == "" then hdr = { week = "" }
      else
        local key = p[2]:match("^%d%d%d%d%-%d%d%-%d%d$")
        local tid = #(p[3] or "") <= w.MAX.id and (p[3] or ""):match("^[%w%-]+$")
        local seq = G.chal.int(p[4], 1, 1000000)
        local mode = (p[5] == "class" or p[5] == "all") and p[5] or nil
        if not (key and tid and seq and mode) then bad = true
        else
          hdr = { week = key, track = tid, seq = seq, mode = mode, tname = (p[6] or ""):gsub("%c", ""):sub(1, 60),
                  tmap = (p[7] or ""):match("^[%w_%.%-]*$") or "", mid = p[8] == "1" }
        end
      end
    elseif p[1]:sub(1, 1) ~= "#" then
      local b, name = p[1], p[2] or ""
      local ms, t = G.chal.int(p[3], 0, w.MAX.n), G.chal.int(p[5], 0, 1e11)
      local key = b .. "\t" .. name:lower()
      if #b <= 12 and (b == "all" or b:match("^%l[%l%d]*$")) and G.eco.name(name) == name and ms and ms >= 3000 and t
         and not rows[key] and n < w.MAX.rows then
        rows[key] = { b = b, name = name, ms = ms, car = (p[4] or ""):gsub("[%c\t]", ""):sub(1, 40), t = t }
        n = n + 1
      end
    end
  end
  if bad then
    if not w.paused then w.errSaid = false end
    w.paused, w.ready = true, false
    return
  end
  hdr = hdr or { week = "" }
  if hdr.week == "" then
    w.week, w.track, w.seq, w.mode, w.tname, w.tmap, w.mid, rows, n = "", "", 0, "all", "", "", false, {}, 0
  else
    w.week, w.track, w.seq, w.mode, w.tname, w.tmap, w.mid = hdr.week, hdr.track, hdr.seq, hdr.mode, hdr.tname, hdr.tmap, hdr.mid
  end
  w.rows, w.nrows = rows, n
  w.paused, w.ready, w.dirty, w.full, w.errSaid = false, true, false, false, false
end

-- one board, fastest first; the same time: who set it first, then the name
function G.totw.ranked(b)
  local list = {}
  for _, r in pairs(G.totw.rows) do if r.b == b then list[#list + 1] = r end end
  table.sort(list, function(x, y)
    if x.ms ~= y.ms then return x.ms < y.ms end
    if x.t ~= y.t then return x.t < y.t end
    return x.name:lower() < y.name:lower()
  end)
  return list
end

-- the boards that have rows: "all", or the classes in the classes' order, then any others by id
function G.totw.boards()
  local seen, out = {}, {}
  for _, r in pairs(G.totw.rows) do seen[r.b] = true end
  for _, k in ipairs(lap.cls.list) do if seen[k.id] then out[#out + 1] = k.id seen[k.id] = nil end end
  local rest = {}
  for b in pairs(seen) do rest[#rest + 1] = b end
  table.sort(rest)
  for _, b in ipairs(rest) do out[#out + 1] = b end
  return out
end

function G.totw.text()
  local w = G.totw
  local out = { "#v\t1" }
  if w.week == "" then out[2] = "#week"
  else
    out[2] = table.concat({ "#week", w.week, w.track, tostring(w.seq), w.mode, (w.tname:gsub("[%c\t]", "")), w.tmap,
                            w.mid and "1" or "0" }, "\t")
  end
  local list = {}
  for _, r in pairs(w.rows) do list[#list + 1] = r end
  table.sort(list, function(x, y)
    if x.b ~= y.b then return x.b < y.b end
    if x.ms ~= y.ms then return x.ms < y.ms end
    if x.t ~= y.t then return x.t < y.t end
    return x.name:lower() < y.name:lower()
  end)
  for _, r in ipairs(list) do
    out[#out + 1] = string.format("%s\t%s\t%d\t%s\t%d", r.b, r.name, r.ms, (r.car:gsub("[%c\t]", "")), r.t)
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

-- at most every 10 seconds when something changed; at once (force) on a new leader, a start and a close
function G.totw.save(force)
  local w = G.totw
  if not w.c.on or w.paused or not w.ready or not w.dirty then return end
  local now = os.time()
  if not force and math.abs(now - w.savedAt) < 10 then return end
  w.savedAt = now
  if G.eco.put(G.F.totw, G.totw.text()) then w.dirty = false end
end

-- "/levels/utah/info.json" -> "utah"; anything else -> ""
function G.totw.mapShort(raw)
  return tostring(raw or ""):match("^/?levels/([%w_%.%-]+)/info%.json$") or ""
end

-- metres along the track's points (a loop: and back to the start line); the dashboard adds them up the same way
function G.totw.length(t)
  local sum, p = 0, t.pts
  for i = 2, #p do sum = sum + math.sqrt((p[i][1] - p[i - 1][1]) ^ 2 + (p[i][2] - p[i - 1][2]) ^ 2 + (p[i][3] - p[i - 1][3]) ^ 2) end
  if t.kind == "loop" and #p >= 2 then
    sum = sum + math.sqrt((p[1][1] - p[#p][1]) ^ 2 + (p[1][2] - p[#p][2]) ^ 2 + (p[1][3] - p[#p][3]) ^ 2)
  end
  return sum
end

-- unix time of the Monday 00:00 that ends the week of this key (local time)
function G.totw.ends(week)
  local y, m, d = week:match("^(%d+)%-(%d+)%-(%d+)$")
  if not y then return 0 end
  return os.time({ year = tonumber(y), month = tonumber(m), day = tonumber(d) + 7, hour = 0 })
end

-- What a winner is paid: with dry, only worked out (sim keeps the balances of earlier dry runs in the same close,
-- so the history and the payments agree to the credit); else paid into the wallet, connected or not. Outside
-- the daily limits, counted with games. Returns the credits.
function G.totw.grant(name, amount, dry, sim)
  if not G.eco.on() or amount <= 0 then return 0 end
  local e, l = G.eco, name:lower()
  local r = e.w[l]
  local bal = sim and sim.bal[l] or (r and r.bal)
  if bal == nil then
    if G.eco.name(name) ~= name or (sim and sim.nw or e.nw) >= e.MAX.wallets then return 0 end   -- what G.eco.wallet refuses
    if dry then
      local give = math.max(0, math.min(amount, e.MAX.bal - e.c.start))
      if sim then sim.bal[l], sim.nw = e.c.start + give, sim.nw + 1 end
      return give
    end
    r = G.eco.wallet(name, true)
    if not r then return 0 end
    bal = r.bal
  end
  local give = math.max(0, math.min(amount, e.MAX.bal - bal))
  if dry then
    if sim then sim.bal[l] = bal + give end
    return give
  end
  if give <= 0 then return 0 end
  r.bal, r.games, e.dirty = r.bal + give, r.games + give, true
  local pid = G.pidOf(l)
  if pid ~= nil then say(pid, string.format("+%d credits (%s)", give, "track of the week")) end
  return give
end

-- totwpast.tsv: { { week =, track =, name =, map =, mode =, late =, rows = { { b =, place =, name =, ms =, car =, paid =, n = } } } }
-- oldest first; nil when the file is damaged
function G.totw.readPast()
  local text = G.totw.slurp(G.F.totwpast, G.totw.MAX.past)
  if text == false then text = G.totw.slurp(G.F.totwpast .. ".tmp", G.totw.MAX.past) or "" end
  if text == nil then return nil end
  local weeks, byKey = {}, {}
  for line in text:gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    local key = (p[2] or ""):match("^%d%d%d%d%-%d%d%-%d%d$")
    if p[1] == "W" and key and not byKey[key] then
      local wk = { week = key, track = (#(p[3] or "") <= 32 and (p[3] or ""):match("^[%w%-]*$")) or "",
                   name = (p[4] or ""):gsub("%c", ""):sub(1, 60), map = (p[5] or ""):match("^[%w_%.%-]*$") or "",
                   mode = p[6] == "class" and "class" or "all", late = p[7] == "1", rows = {} }
      weeks[#weeks + 1], byKey[key] = wk, wk
    elseif p[1] == "R" and key and byKey[key] then
      local b, place = p[3] or "", G.chal.int(p[4], 0, 3)
      local name = p[5] or ""
      if (b == "all" or (#b <= 12 and b:match("^%l[%l%d]*$"))) and place and (name == "" or G.eco.name(name) == name) then
        local rows = byKey[key].rows
        rows[#rows + 1] = { b = b, place = place, name = name, ms = G.chal.int(p[6], 0, G.totw.MAX.n) or 0,
                            car = (p[7] or ""):gsub("[%c\t]", ""):sub(1, 40), paid = G.chal.int(p[8], 0, 1e9) or 0,
                            n = G.chal.int(p[9], 0, 100000) or 0 }
      end
    end
  end
  table.sort(weeks, function(x, y) return x.week < y.week end)
  return weeks
end

-- The last 104 weeks, and never more than the 256 KB the readers take (12 class boards with long names could
-- pass it, and a file over the cap reads as damaged): the oldest weeks go first, the newest always stays.
function G.totw.pastText(weeks)
  local parts, lens, size = {}, {}, 0
  for i = math.max(1, #weeks - G.totw.MAX.weeks + 1), #weeks do
    local wk = weeks[i]
    local out = { table.concat({ "W", wk.week, wk.track, (wk.name:gsub("[%c\t]", "")), wk.map, wk.mode, wk.late and "1" or "0" }, "\t") }
    for _, r in ipairs(wk.rows) do
      out[#out + 1] = string.format("R\t%s\t%s\t%d\t%s\t%d\t%s\t%d\t%d", wk.week, r.b, r.place, r.name, r.ms,
        (r.car:gsub("[%c\t]", "")), r.paid, r.n)
    end
    parts[#parts + 1] = table.concat(out, "\n") .. "\n"
    lens[#parts] = #parts[#parts] + #out          -- + a CR a line: Windows writes text files with CR LF
    size = size + lens[#parts]
  end
  local from = 1
  while from < #parts and size + 16 > G.totw.MAX.past do     -- 16: "#v\t1\n" and "#end\n", with room to spare
    size, from = size - lens[from], from + 1
  end
  return "#v\t1\n" .. table.concat(parts, "", from) .. "#end\n"
end

-- The week is over (the plugin's own clock). The order makes sure a crash never pays twice: the history first,
-- then the board cleared on disk, and only when that worked the credits.
function G.totw.close(now)
  local w = G.totw
  w.cfgAt = -1000
  w.readCfg(now)                                     -- the newest "drop" lines: a removed player is never paid
  G.cfgNow()                                         -- badges on or off, now
  local c, week = w.c, w.week
  local dropped = c.drop[week] or {}
  -- 1. the boards, without guests, banned players and players an admin took off
  local boards = {}
  for _, b in ipairs(G.totw.boards()) do
    local list = {}
    for _, r in ipairs(G.totw.ranked(b)) do
      local l = r.name:lower()
      if not (G.guestNow(l) or banFor(l) or dropped[l]) then list[#list + 1] = r end
    end
    boards[#boards + 1] = { b = b, list = list }
  end
  -- 2. a week the plugin closes long after it ended pays nothing
  local late = now - G.totw.ends(week) > w.LATE
  local function clear()
    w.week, w.track, w.seq, w.mode, w.tname, w.tmap, w.mid = "", "", 0, "all", "", "", false
    w.rows, w.nrows, w.full, w.dirty = {}, 0, false, true
    local ok = G.eco.put(G.F.totw, G.totw.text())
    if ok then w.dirty = false end
    return ok
  end
  -- 3. already in the history (a crash after the history was written last time): nothing more
  local past = G.totw.readPast()
  w.pastBad = past == nil
  if past then
    for _, wk in ipairs(past) do
      if wk.week == week then clear() return end
    end
  end
  -- 4. what each place gets, worked out exactly; the history; the board cleared on disk
  local credits, sim = G.eco.on(), { bal = {}, nw = G.eco.nw }
  local wk = { week = week, track = w.track, name = w.tname, map = w.tmap, mode = w.mode, late = late, rows = {} }
  local places = {}
  for _, bd in ipairs(boards) do
    local n = #bd.list
    if n >= c.min then
      for i = 1, math.min(3, n) do
        local r = bd.list[i]
        local paid = 0
        if credits and not late and c.prize[i] > 0 then paid = G.totw.grant(r.name, c.prize[i], true, sim) end
        local x = { b = bd.b, place = i, name = r.name, ms = r.ms, car = r.car, paid = paid, n = n }
        wk.rows[#wk.rows + 1], places[#places + 1] = x, x
      end
    else
      wk.rows[#wk.rows + 1] = { b = bd.b, place = 0, name = "", ms = 0, car = "", paid = 0, n = n }
    end
  end
  if past then
    past[#past + 1] = wk
    G.eco.put(G.F.totwpast, G.totw.pastText(past))
  end
  local tname, mode = w.tname, w.mode
  if not clear() then
    -- totw.tsv still holds the board: paying now could pay again after a restart. Nothing is paid,
    -- and the history written above is corrected to say so.
    if past then
      for _, x in ipairs(wk.rows) do x.paid = 0 end
      G.eco.put(G.F.totwpast, G.totw.pastText(past))
    end
    event("totwend", string.format(',"week":"%s","track":"%s","boards":%d,"paid":0,"late":%s', week, jsonEscape(tname),
      #boards, late and "true" or "false"))
    print("EasyServerStats: totw.tsv can't be saved - the track of the week's prizes were not paid")
    return
  end
  -- 5. pay, badges, events, chat
  local total = 0
  for _, x in ipairs(places) do
    local got = x.paid > 0 and G.totw.grant(x.name, x.paid) or 0
    total = total + got
    event("totwwin", string.format(',"name":"%s","week":"%s","track":"%s","cls":"%s","place":%d,"ms":%d,"reward":%d',
      jsonEscape(x.name), week, jsonEscape(tname), x.b, x.place, x.ms, got))
    if x.place == 1 and not late then             -- a stale board gives no prizes: no credits and no badge
      G.give(x.name, "totw_win")
      if past then
        local wins, l = 0, x.name:lower()
        for _, pw in ipairs(past) do
          if not pw.late then
            for _, r in ipairs(pw.rows) do if r.place == 1 and r.name:lower() == l then wins = wins + 1 end end
          end
        end
        if wins >= 5 then G.give(x.name, "totw_5") end
      end
    end
  end
  event("totwend", string.format(',"week":"%s","track":"%s","boards":%d,"paid":%d,"late":%s', week, jsonEscape(tname),
    #boards, total, late and "true" or "false"))
  if next(players()) ~= nil then
    say(-1, string.format("Track of the week is over: %s.", tname))
    for _, bd in ipairs(boards) do
      local r = bd.list[1]
      if #bd.list < c.min then
        if mode == "class" then say(-1, string.format("Track of the week: too few drivers in %s for prizes.", lap.clsName(bd.b)))
        else say(-1, "Track of the week: too few drivers for prizes.") end
      elseif mode == "class" then
        say(-1, string.format("Track of the week winner in %s: %s (%s)", lap.clsName(bd.b), r.name, fmtLap(r.ms)))
      else
        say(-1, string.format("Track of the week winner: %s (%s)", r.name, fmtLap(r.ms)))
      end
    end
  end
  if total > 0 then G.eco.save(true) end
end

-- the start lines (#1-#3): to everyone (-1) or one player
function G.totw.sayStart(id)
  local w = G.totw
  local m = w.tmap ~= "" and w.tmap or G.totw.mapShort(currentMap())
  if w.mode == "class" then
    say(id, string.format("Track of the week: %s on %s. The best lap in each car class by Sunday night wins. Type /totw for the board.", w.tname, m))
  else
    say(id, string.format("Track of the week: %s on %s. The best lap by Sunday night wins. Type /totw for the board.", w.tname, m))
  end
  G.totw.sayMap(id)
end

-- the week's map isn't the one the server is on: say so, and /vote when the map vote offers it
function G.totw.sayMap(id)
  local w = G.totw
  if w.tmap == "" or G.totw.mapShort(currentMap()) == w.tmap then return end
  say(id, string.format("Track of the week: it's on %s, not on the map we're on now.", w.tmap))
  local on, maps = readVote()
  if not on then return end
  for _, m in ipairs(maps) do
    if m:lower() == w.tmap:lower() or G.totw.mapShort(m) == w.tmap then
      say(id, string.format("Track of the week: type /vote to ask for %s.", w.tmap))
      return
    end
  end
end

-- the dashboard's pick for this week: start its board (a new pick in the same week drops the old board)
function G.totw.start(now)
  local w, c = G.totw, G.totw.c
  readLapCfg(now)
  local t
  for _, x in ipairs(lap.tracks) do if x.id == c.track then t = x break end end
  if not t then w.gone = c.track return end
  w.gone = nil
  if w.week == c.week then
    event("totwskip", string.format(',"week":"%s","track":"%s"', w.week, jsonEscape(w.tname)))
  end
  w.week, w.track, w.seq = c.week, c.track, c.seq
  w.mode = lap.cls.on and "class" or "all"
  w.tname, w.tmap = (t.name:gsub("[%c\t]", "")), G.totw.mapShort(t.map)
  w.rows, w.nrows, w.full, w.dirty = {}, 0, false, true
  -- started after Thursday 18:00: there is no halfway left to tell
  local back = (os.date("*t", now).wday + 5) % 7
  w.mid = back > 3 or (back == 3 and os.date("*t", now).hour >= 18)
  G.totw.save(true)
  event("totwstart", string.format(',"week":"%s","track":"%s","map":"%s","mode":"%s"', w.week, jsonEscape(w.tname),
    jsonEscape(w.tmap), w.mode))
  w.remT = now
  if next(players()) ~= nil then G.totw.sayStart(-1) end
end

-- a week that is over is closed; this week's pick is started
function G.totw.roll()
  local w = G.totw
  if not G.totw.on() then return end
  local now = os.time()
  local key = G.chal.weekKey(now)
  if w.week ~= "" and key > w.week then G.totw.close(now) end
  local c = w.c
  if c.week == key and c.track ~= "" and (w.week == "" or w.week == key)
     and (c.week ~= w.week or c.track ~= w.track or c.seq ~= w.seq) then
    G.totw.start(now)
  end
end

-- the lap hook (lap.onWeek): a lap on this week's track, already settled by lapDone (class, car)
function G.totw.onLap(pid, vid, name, t, ms, cls, car, s)
  local w = G.totw
  if not G.totw.on() or w.week == "" or type(t) ~= "table" or t.id ~= w.track then return end
  local now = os.time()
  if G.chal.weekKey(now) ~= w.week then return end      -- after Sunday midnight, while the close waits
  if G.isGuest(pid) then
    if not w.guestSaid[pid] then
      w.guestSaid[pid] = true
      say(pid, "Guests' laps don't count for the track of the week - log in with your BeamMP account.")
    end
    return
  end
  if G.eco.name(name) ~= name then return end
  local l = name:lower()
  if (w.c.drop[w.week] or {})[l] then
    if not w.dropSaid[pid] then
      w.dropSaid[pid] = true
      say(pid, "Track of the week: an admin took your laps off this week's board.")
    end
    return
  end
  -- the car's clock against the server's (the race's "clock" rule), then a speed no car reaches
  if type(s) ~= "table" or type(s.wall) ~= "number" then return end
  local real = now - s.wall
  if real >= 20 and ms < (real - 2) * 1000 * G.CLOCK_MIN then
    say(pid, "Track of the week: that lap didn't count - your car's clock ran slow.")
    return
  end
  local segs = (t.kind == "loop") and #t.pts or (#t.pts - 1)
  local d = G.totw.length(t) - 2 * lap.radius * segs
  if d > 0 and d / (ms / 1000) > w.VMAX then
    say(pid, "Track of the week: that lap didn't count - it was faster than any car can go.")
    return
  end
  local b = "all"
  if w.mode == "class" then
    if not cls or not lap.cls.on then return end
    b = lap.cls.byId[cls] and cls or "open"
  end
  local key = b .. "\t" .. l
  local mine = w.rows[key]
  if mine and ms >= mine.ms then return end              -- slower: lapDone already told the player
  if not mine then
    if w.nrows >= w.MAX.rows then
      if not w.full then w.full = true event("totwfull") end
      return
    end
    w.nrows = w.nrows + 1
  end
  local lead = G.totw.ranked(b)[1]
  local model = (type(car) == "string" and car ~= "") and car or carName(pid, vid)
  w.rows[key] = { b = b, name = name, ms = ms, car = (tostring(model):gsub("[%c\t]", "")):sub(1, 40), t = now }
  w.dirty = true
  local pos = 0
  for i, r in ipairs(G.totw.ranked(b)) do if r.name:lower() == l then pos = i break end end
  if pos == 1 and not (lead and lead.name:lower() == l) and math.abs(now - w.leadT) >= 20 then
    w.leadT = now
    if w.mode == "class" then say(-1, string.format("Track of the week: %s leads %s with %s!", name, lap.clsName(b), fmtLap(ms)))
    else say(-1, string.format("Track of the week: %s leads with %s!", name, fmtLap(ms))) end
    G.totw.save(true)
  elseif w.mode == "class" then
    say(pid, string.format("Track of the week: your best in %s this week is %s, P%d.", lap.clsName(b), fmtLap(ms), pos))
  else
    say(pid, string.format("Track of the week: your best this week is %s, P%d.", fmtLap(ms), pos))
  end
end

-- "1) Bob 1:02.345   2) Ann 1:03.001" (put together, not a chat template)
function G.totw.rowsText(list, n, from)
  local out = {}
  for i = from or 1, math.min(n, #list) do out[#out + 1] = i .. ") " .. list[i].name .. " " .. fmtLap(list[i].ms) end
  return table.concat(out, "   ")
end

-- the player's own place on a board when it wasn't shown
function G.totw.sayMine(id, b, shown)
  local w, me = G.totw, G.pname(id):lower()
  for i, r in ipairs(G.totw.ranked(b)) do
    if r.name:lower() == me then
      if i > shown then
        if w.mode == "class" then
          say(id, string.format("Track of the week: your best in %s this week is %s, P%d.", lap.clsName(b), fmtLap(r.ms), i))
        else
          say(id, string.format("Track of the week: your best this week is %s, P%d.", fmtLap(r.ms), i))
        end
      end
      return
    end
  end
end

-- /totw [class]
function G.totw.cmd(id, cmd, arg)
  if cmd ~= "totw" then return nil end
  local w = G.totw
  if not G.totw.on() then say(id, "Track of the week is turned off on this server.") return 1 end
  local now = os.time()
  if w.stamp[id] and math.abs(now - w.stamp[id]) < 2 then return 1 end
  w.stamp[id] = now
  G.totw.roll()
  local key = G.chal.weekKey(now)
  if w.week == "" then
    if w.c.week == key and w.c.track == "" then
      say(id, "Track of the week: there's no track this week - no race track is on a map this server can play.")
    elseif w.c.week == key and w.gone == w.c.track then
      say(id, "Track of the week: this week's track was deleted.")
    else
      say(id, "Track of the week: the new track is being picked - try again in a minute.")
    end
    return 1
  end
  local m = w.tmap ~= "" and w.tmap or G.totw.mapShort(currentMap())
  local days = math.ceil((G.totw.ends(w.week) - now) / 86400)
  if days <= 1 then say(id, string.format("Track of the week: %s on %s - ends tonight.", w.tname, m))
  else say(id, string.format("Track of the week: %s on %s - ends in %d days.", w.tname, m, days)) end
  G.totw.sayMap(id)
  local boards = G.totw.boards()
  if #boards == 0 then say(id, "Track of the week: no laps yet.") return 1 end
  if w.mode == "all" then
    say(id, G.totw.rowsText(G.totw.ranked("all"), 5))
    G.totw.sayMine(id, "all", 5)
    return 1
  end
  arg = tostring(arg or "")
  if arg == "" then
    for _, b in ipairs(boards) do say(id, string.format("Track of the week, %s: %s", lap.clsName(b), G.totw.rowsText(G.totw.ranked(b), 1))) end
    for _, b in ipairs(boards) do G.totw.sayMine(id, b, 1) end
    return 1
  end
  local want, hit = arg:lower(), nil
  for _, b in ipairs(boards) do if b == want or lap.clsName(b):lower() == want then hit = b break end end
  if not hit then
    for _, k in ipairs(lap.cls.list) do if k.id == want or k.name:lower() == want then hit = k.id break end end
  end
  if not hit then
    say(id, string.format("Track of the week: no class called %s.", (arg:gsub("%c", "")):sub(1, 20)))
    return 1
  end
  local list = G.totw.ranked(hit)
  if #list == 0 then say(id, "Track of the week: no laps yet.") return 1 end
  say(id, string.format("Track of the week, %s: %s", lap.clsName(hit), G.totw.rowsText(list, 5)))
  G.totw.sayMine(id, hit, 5)
  return 1
end

-- the reminder every few minutes and, once a week, the halfway line after Thursday 18:00
function G.totw.remind(now)
  local w = G.totw
  if w.week == "" or next(players()) == nil or G.chal.weekKey(now) ~= w.week then return end
  if w.c.remind > 0 and math.abs(now - w.remT) >= w.c.remind * 60 then
    w.remT = now
    G.totw.sayStart(-1)
  end
  if w.mid then return end
  local d = os.date("*t", now)
  local back = (d.wday + 5) % 7                      -- days since Monday: Thursday is 3
  if back < 3 or (back == 3 and d.hour < 18) then return end
  w.mid, w.dirty = true, true
  local boards = G.totw.boards()
  if #boards == 0 then say(-1, "Track of the week, halfway: no laps yet - there's still time.") end
  for _, b in ipairs(boards) do
    local r = G.totw.ranked(b)[1]
    if w.mode == "class" then
      say(-1, string.format("Track of the week, halfway: %s leads %s with %s.", r.name, lap.clsName(b), fmtLap(r.ms)))
    else
      say(-1, string.format("Track of the week, halfway: %s leads with %s.", r.name, fmtLap(r.ms)))
    end
  end
  G.totw.save(true)
end

function G.totw.left(pid)
  local w = G.totw
  w.stamp[pid], w.guestSaid[pid], w.dropSaid[pid] = nil, nil, nil
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam)
lap.onWeek = function(...)
  local ok, err = pcall(G.totw.onLap, ...)
  if not ok then print("EasyServerStats: track of the week failed: " .. tostring(err)) end
end

G.prev.totwChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.totw.cmd(id, cmd:lower(), arg)
    if r then return r end
  end
  return G.prev.totwChat(id, name, message, cmd, arg)
end

G.prev.totwSug = sug.list
function sug.list(id)
  local out = G.prev.totwSug(id)
  if G.totw.on() then out[#out + 1] = { c = "totw", a = "", d = "Track of the week" } end
  return out
end

G.prev.totwLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.totwLeft(id)
  G.totw.left(id)
end

-- the timer: the week's end and the new pick every 2 seconds, the reminders, the file at most every 10 seconds
G.prev.totwTick = esGameTick
function esGameTick(fromPlayer)
  G.prev.totwTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local w, now = G.totw, os.time()
  if not G.totw.on() then return end
  if math.abs(now - w.rollT) >= 2 then
    w.rollT = now
    G.totw.roll()
    G.totw.remind(now)
  end
  G.totw.save(false)
end

G.totw.load()

-- ------------------------------------------------------------------ Discord role rewards (1.23): /discord
-- While role rewards are on (discord.txt: link=on), any logged-in player can get a code to link their
-- Discord (/link CODE in the Discord), also on a server without "Discord members only" or event sign-up.
-- While they are off, /discord is passed on untouched, exactly as before (another plugin may use the word).
G.dr = { stamp = {} }

-- The code for a name: the same codes as "Discord members only" and /event link (dgate.code: one per name
-- from the dashboard's pool; a new one after 25 minutes, since the dashboard accepts a code for 30). nil while
-- there is none to give; G.dr.say then tells the player to try again in a minute.
function G.dr.code(name, t)
  return dgate.code(name, t)
end

function G.dr.say(id, name, t)
  local code = G.dr.code(name, t)
  if not code then say(id, "Linking isn't ready right now. Try again in a minute.") return end
  say(id, string.format("In our Discord, type /link %s within 25 minutes.", code))
end

function G.dr.cmd(id, name, message, cmd, arg)
  local t = os.time()
  readDiscordGate(t)
  if not dgate.link then return G.prev.drChat(id, name, message, cmd, arg) end
  local s = G.dr
  if s.stamp[id] and math.abs(t - s.stamp[id]) < 2 then return 1 end
  s.stamp[id] = t
  if G.isGuest(id) then say(id, "Log in with a BeamMP account to link your Discord.") return 1 end
  local pname = G.pname(id)
  if pname == "" then return 1 end
  s.say(id, pname, t)
  return 1
end

G.prev.drChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd and cmd:lower() == "discord" then return G.dr.cmd(id, name, message, cmd, arg) end
  return G.prev.drChat(id, name, message, cmd, arg)
end

G.prev.drSug = sug.list
function sug.list(id)
  local out = G.prev.drSug(id)
  readDiscordGate(os.time())
  if dgate.link then out[#out + 1] = { c = "discord", a = "", d = "Link your Discord for role rewards" } end
  return out
end

G.prev.drLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.drLeft(id)
  G.dr.stamp[id] = nil
end

-- ------------------------------------------------------------------ delivery jobs
-- Off until the owner switches it on (dashboard: Games -> Delivery jobs). Admins mark delivery places (in the
-- game with /job place <name> where their car is, or on the dashboard at a player's car). A player at a place
-- types /job take and gets cargo for another place at least min_m away, with a time limit. Arriving in the same
-- car pays credits for the straight-line distance between the two places, through G.eco.pay(..., "games"), so the
-- pay counts toward the daily limit for games. One job at a time; guests get nothing. Positions come from each
-- player's game, so this is a game rule, not a security wall: the daily limit, the most a delivery pays and the
-- shortest time a delivery may take keep a faked one small. Jobs are kept in memory only.
--   jobs.txt       written by the dashboard: on=, rate=, min_pay=, max_pay=, min_m=, mins_km=, radius=, cmd=,
--                  place=<id><TAB>name<TAB>map<TAB>x,y,z<TAB>on|off (made on the dashboard),
--                  over=<id><TAB>on|off|gone<TAB>new name (the owner's changes to places made in the game)
--   jobplaces.tsv  written here only (/job place, /job unplace): #v, id, name, map, x,y,z, made by, unix time, #end
--   jobs.tsv       written here only, the totals: #v, name, deliveries, straight metres, credits paid, last, #end
-- A jobs.tsv without its #end line is damaged: then jobs pause until it is fixed or the dashboard starts them
-- again. Nothing is written while jobs are off. Nothing in this section has a top-level local (Lua's limit).
G.F.jobcfg, G.F.jobplaces, G.F.jobs = DIR .. "jobs.txt", DIR .. "jobplaces.tsv", DIR .. "jobs.tsv"
G.job = {
  c = { on = false, rate = 25, min_pay = 10, max_pay = 200, min_m = 300, mins_km = 2, radius = 20, cmd = "job",
        place = {}, over = {} }, cfgAt = -1000,
  game = {}, gameBad = false,  -- jobplaces.tsv rows; damaged flag
  list = {},                   -- the effective places of THIS map: { id =, name =, x =, y =, z =, on =, src = "game"|"dash" }
  nall = 0,                    -- places on every map (both files, on and off; gone ones don't count)
  run = {},                    -- pid -> the running job
  rows = {}, nrows = 0,        -- jobs.tsv: lower-case name -> { name =, n =, m =, paid =, last = }
  ready = false, paused = false, dirty = false, full = false, savedAt = -1000, loadT = -1000, errSaid = false,
  sampT = -1000, stamp = {}, lastEnd = {},
  KEYS = { rate = { 25, 0, 1000 }, min_pay = { 10, 0, 1000 }, max_pay = { 200, 0, 5000 }, min_m = { 300, 100, 5000 },
           mins_km = { 2, 1, 10 } },
  RADII = { [10] = true, [15] = true, [20] = true, [30] = true, [50] = true },
  CARGO = { "parcels", "furniture", "groceries", "tyres", "timber", "machine parts" },
  MAX = { cfg = 65536, places = 65536, bytes = 1024 * 1024, rows = 5000, perMap = 60, all = 300, badge = 25,
          n = 2147483647, list = 20 },
}
G.BADGES[#G.BADGES + 1] = { "courier", "Courier", "make 25 deliveries" }

-- a text from a player or a file without control characters, at most n bytes (never half a UTF-8 letter)
function G.job.cut(s, n)
  s = tostring(s or ""):gsub("%c", "")
  if #s <= n then return s end
  s = s:sub(1, n)
  for i = #s, math.max(1, #s - 3), -1 do
    local b = s:byte(i)
    if b < 0x80 then break end
    if b >= 0xC0 then                         -- the first byte of a letter: is the letter whole?
      local need = b >= 0xF0 and 4 or (b >= 0xE0 and 3 or 2)
      if #s - i + 1 < need then s = s:sub(1, i - 1) end
      break
    end
  end
  return s
end

-- a place's name as both files keep it, or nil: no control characters, tab, ";" or ",", 1-32 bytes, no "#" first
function G.job.cleanName(s)
  s = trim((tostring(s or ""):gsub("[%c\t;,]", "")))
  if s == "" or #s > 32 or s:sub(1, 1) == "#" then return nil end
  return s
end

-- a map text both sides compare byte for byte: not empty, at most 128 bytes, no control character or tab
function G.job.okMap(m)
  return type(m) == "string" and m ~= "" and #m <= 128 and not m:find("%c")
end

-- one place from the columns of a file (id, name, map, "x,y,z"), or nil when anything is wrong with it
function G.job.parse(id, name, map, xyz)
  if type(id) ~= "string" or #id < 6 or #id > 16 or not id:match("^[0-9a-z]+$") then return nil end
  name = G.job.cleanName(name)
  if not name or not G.job.okMap(map) then return nil end
  local n = {}
  for v in ((xyz or "") .. ","):gmatch("([^,]*),") do
    if not v:match("^%s*%-?%d+%.?%d*%s*$") then return nil end    -- plain decimals only: no hex, no "inf"
    n[#n + 1] = tonumber(v)
  end
  if #n ~= 3 then return nil end
  local x, y, z = vec3(n)
  if not x then return nil end
  return { id = id, name = name, map = map, x = x, y = y, z = z }
end

-- the file's text when it is complete, false when it isn't there, nil when it is damaged (too big, no #end).
-- G.eco.slurp has a fixed cap, so this is a small copy with the cap given.
function G.job.slurp(path, max)
  -- text mode on purpose, like G.chal.slurp: the dashboard reads this file the same way
  local f = io.open(path, "r")
  if not f then return false end
  local text = f:read(max + 1) or ""
  f:close()
  if text:sub(1, 3) == "\239\187\191" then text = text:sub(4) end     -- saved by an editor with a BOM
  if #text > max or not ("\n" .. text):match("\n#end[\r\n]*$") then return nil end
  return text
end

function G.job.open(path, max)
  local text = G.job.slurp(path, max)
  if text == false then
    local tmp = G.job.slurp(path .. ".tmp", max)    -- the moment between removing the old file and putting the new one in place
    if tmp then text = tmp end
  end
  return text
end

-- jobplaces.tsv into G.job.game. Damaged: no places made in the game (the dashboard's places still work).
function G.job.readPlaces()
  local jb = G.job
  local text = G.job.open(G.F.jobplaces, jb.MAX.places)
  jb.game, jb.gameBad = {}, text == nil
  local seen = {}
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1]:sub(1, 1) ~= "#" and #jb.game < jb.MAX.all then
      local pl = G.job.parse(p[1], p[2], p[3], p[4])
      if pl and not seen[pl.id] then
        seen[pl.id] = true
        pl.by, pl.t = G.job.cut(p[5], 60), G.chal.int(p[6], 0, jb.MAX.n) or 0
        jb.game[#jb.game + 1] = pl
      end
    end
  end
end

-- The effective list of this map (both files, the owner's over= lines applied) and the count on every map.
-- jobs.txt rows first; an id in both: the jobs.txt row wins; a name twice on a map: the first one is used.
function G.job.build()
  local jb, c, map = G.job, G.job.c, currentMap()
  local list, ids, names, all = {}, {}, {}, 0
  local function add(pl, on, name, src)
    all = all + 1
    if pl.map ~= map or not G.job.okMap(map) or names[name:lower()] or #list >= jb.MAX.perMap then return end
    names[name:lower()] = true
    list[#list + 1] = { id = pl.id, name = name, x = pl.x, y = pl.y, z = pl.z, on = on, src = src }
  end
  for _, pl in ipairs(c.place) do
    if not ids[pl.id] then ids[pl.id] = true add(pl, pl.on, pl.name, "dash") end
  end
  for _, pl in ipairs(jb.game) do
    local o = c.over[pl.id]
    if not ids[pl.id] and not (o and o.state == "gone") then
      ids[pl.id] = true
      add(pl, not (o and o.state == "off"), (o and o.name) or pl.name, "game")
    end
  end
  jb.list, jb.nall = list, all
end

-- jobs.txt every 10 seconds (and jobplaces.tsv with it while jobs are on)
function G.job.readCfg(now)
  local jb = G.job
  if math.abs(now - jb.cfgAt) < 10 then return end
  jb.cfgAt = now
  local c = { on = false, radius = 20, cmd = "job", place = {}, over = {} }
  for k, d in pairs(jb.KEYS) do c[k] = d[1] end
  local f = U.open(G.F.jobcfg)
  if f then
    local text = f:read(jb.MAX.cfg) or ""
    f:close()
    if #text >= jb.MAX.cfg then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a line
    local seen = {}
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif jb.KEYS[k] then
        local d = jb.KEYS[k]
        c[k] = G.chal.int(v, d[2], d[3]) or d[1]
      elseif k == "radius" then
        local r = G.chal.int(v, 0, 1000)
        c.radius = (r and jb.RADII[r]) and r or 20
      elseif k == "cmd" then c.cmd = v:lower() == "delivery" and "delivery" or "job"
      elseif k == "place" then
        local p = G.eco.split(v)
        local pl = G.job.parse(p[1], p[2], p[3], p[4])
        if pl and not seen[pl.id] and #c.place < jb.MAX.all then
          seen[pl.id] = true
          pl.on = (p[5] or ""):lower() ~= "off"
          c.place[#c.place + 1] = pl
        end
      elseif k == "over" then
        local p = G.eco.split(v)
        local st = (p[2] or ""):lower()
        if (p[1] or ""):match("^[0-9a-z]+$") and not c.over[p[1]] and (st == "on" or st == "off" or st == "gone") then
          c.over[p[1]] = { state = st, name = G.job.cleanName(p[3]) }
        end
      end
    end
  end
  if c.max_pay > 0 and c.min_pay > c.max_pay then c.min_pay = c.max_pay end   -- the most pay wins
  jb.c = c
  if c.on then G.job.readPlaces() else jb.game, jb.gameBad = {}, false end     -- off: no other file is read
  G.job.build()
  -- a damaged file that was fixed or removed (only while on: an off server reads nothing but jobs.txt)
  if jb.paused and c.on and math.abs(now - jb.loadT) >= 10 then G.job.load() end
  -- a damaged file is told once per pause, and only while jobs are switched on (nothing is written while off)
  if jb.paused and c.on and not jb.errSaid then
    jb.errSaid = true
    event("joberror", ',"file":"jobs.tsv"')
    print("EasyServerStats: jobs.tsv is damaged - delivery jobs are paused until it is fixed or started again")
  end
end

function G.job.on()
  local jb = G.job
  jb.readCfg(os.time())
  return (jb.c.on and jb.ready and not jb.paused) and true or false
end

-- At the start, and every 10 seconds while the file is damaged. Reads only: never writes a file or a log line.
function G.job.load()
  local jb = G.job
  jb.loadT = os.time()
  local text = G.job.open(G.F.jobs, jb.MAX.bytes)
  local rows, n, lines = {}, 0, 0
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1]:sub(1, 1) ~= "#" then
      lines = lines + 1
      local name = p[1]
      if G.eco.name(name) == name and not rows[name:lower()] then
        rows[name:lower()] = { name = name, n = G.chal.int(p[2], 0, jb.MAX.n) or 0, m = G.chal.int(p[3], 0, jb.MAX.n) or 0,
                               paid = G.chal.int(p[4], 0, jb.MAX.n) or 0, last = G.chal.int(p[5], 0, jb.MAX.n) or 0 }
        n = n + 1
      end
    end
  end
  if text == nil or lines > jb.MAX.rows then
    if not jb.paused then jb.errSaid = false end
    jb.paused, jb.ready = true, false
    return
  end
  jb.rows, jb.nrows = rows, n
  jb.paused, jb.ready, jb.dirty, jb.full, jb.errSaid = false, true, false, false, false
end

-- the whole jobs.tsv: rows by name
function G.job.text()
  local jb, out, keys = G.job, { "#v\t1" }, {}
  for k in pairs(jb.rows) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do
    local r = jb.rows[k]
    out[#out + 1] = string.format("%s\t%d\t%d\t%d\t%d", r.name, r.n, r.m, r.paid, r.last)
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

-- at most every 30 seconds when something changed; at once (force) after a delivery
function G.job.save(force)
  local jb = G.job
  if not jb.c.on or jb.paused or not jb.ready or not jb.dirty then return end
  local now = os.time()
  if not force and math.abs(now - jb.savedAt) < 30 then return end
  jb.savedAt = now
  if G.eco.put(G.F.jobs, G.job.text()) then jb.dirty = false end
end

-- jobplaces.tsv from G.job.game, sorted by id, without the rows an over=...gone line marks. True when written;
-- false, "full" when the text would be more than the readers take (it would read back as damaged).
function G.job.writePlaces()
  local jb, keep = G.job, {}
  for _, pl in ipairs(jb.game) do
    local o = jb.c.over[pl.id]
    if not (o and o.state == "gone") then keep[#keep + 1] = pl end
  end
  table.sort(keep, function(a, b) return a.id < b.id end)
  local out = { "#v\t1" }
  for _, pl in ipairs(keep) do
    out[#out + 1] = string.format("%s\t%s\t%s\t%.2f,%.2f,%.2f\t%s\t%d", pl.id, pl.name, pl.map, pl.x, pl.y, pl.z, pl.by or "", pl.t or 0)
  end
  out[#out + 1] = "#end"
  local text = table.concat(out, "\n") .. "\n"
  if #text > jb.MAX.places then return false, "full" end
  if not G.eco.put(G.F.jobplaces, text) then return false end
  jb.game = keep
  return true
end

-- "m:ss"
function G.job.clock(s)
  s = math.max(0, math.floor(s))
  return string.format("%d:%02d", s // 60, s % 60)
end

-- straight-line metres on the ground (x and y only)
function G.job.flat(a, b) return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2) end

-- the places of this map that are on
function G.job.onPlaces()
  local out = {}
  for _, pl in ipairs(G.job.list) do if pl.on then out[#out + 1] = pl end end
  return out
end

-- a place of this map by its id, or nil
function G.job.byId(id)
  for _, pl in ipairs(G.job.list) do if pl.id == id then return pl end end
end

-- the place within r metres of a point (the nearest), or nil
function G.job.placeAt(x, y, z, r)
  local best, bestD
  for _, pl in ipairs(G.job.onPlaces()) do
    local d = math.sqrt((pl.x - x) ^ 2 + (pl.y - y) ^ 2 + (pl.z - z) ^ 2)
    if d <= r and (not bestD or d < bestD) then best, bestD = pl, d end
  end
  return best, bestD
end

-- an on place by name: the exact name, then the first that starts with it (like G.findTrack)
function G.job.findPlace(q)
  q = (q or ""):lower()
  if q == "" then return nil end
  local list = G.job.onPlaces()
  for _, pl in ipairs(list) do if pl.name:lower() == q then return pl end end
  for _, pl in ipairs(list) do if pl.name:lower():sub(1, #q) == q then return pl end end
end

-- the nearest on place to a point on the ground, and how far
function G.job.nearest(x, y)
  local best, bestD
  for _, pl in ipairs(G.job.onPlaces()) do
    local d = G.job.flat(pl, { x = x, y = y })
    if not bestD or d < bestD then best, bestD = pl, d end
  end
  return best, bestD
end

-- the player's cars with a valid position and clock, read now (as carPos does; never G.sample)
function G.job.cars(pid)
  local out = {}
  local vs = MP.GetPlayerVehicles(pid)
  if type(vs) ~= "table" then return out end
  for vid, data in pairs(vs) do
    local raw = not (esRpAI and esRpAI(pid, vid)) and MP.GetPositionRaw(pid, vid) or nil   -- never a roleplay AI car
    local x, y, z = vec3(type(raw) == "table" and raw.pos)
    local tim = type(raw) == "table" and carClock(raw.tim)
    if x and tim then out[#out + 1] = { vid = vid, x = x, y = y, z = z, tim = tim, data = data } end
  end
  return out
end

-- in a game or signed up for one: a race, cops and robbers or a party game
function G.job.busy(pid)
  if G.inGame(pid) then return true end
  local r, k, p = G.race, G.cnr, G.party
  if r and r.ent and r.ent[pid] and not r.ent[pid].done then return true end
  if k and k.join and k.join[pid] then return true end
  if p and p.join and p.join[pid] then return true end
  return false
end

-- what a delivery of m straight metres pays (before the daily limit)
function G.job.payFor(m)
  local c = G.job.c
  if c.rate <= 0 then return 0 end
  local hi = c.max_pay > 0 and c.max_pay or G.job.MAX.n
  local p = math.floor(m / 1000 * c.rate + 0.5)
  return math.floor(math.max(math.min(c.min_pay, hi), math.min(hi, p)))
end

-- /job take [place]
function G.job.take(id, arg)
  local jb, now = G.job, os.time()
  if G.isGuest(id) then say(id, "Guests can't take delivery jobs - log in with your BeamMP account.") return 1 end
  local n = G.pname(id)
  if n == "" then return 1 end
  if G.eco.name(n) ~= n then say(id, "Delivery jobs can't count for a name that starts or ends with a space.") return 1 end
  local j = jb.run[id]
  if j then say(id, string.format("You already have a job: %s to %s. Type /job cancel to stop it.", j.from.name, j.to.name)) return 1 end
  if G.job.busy(id) then say(id, "You're in a game right now - finish it first.") return 1 end
  if G.rp.noRound(id) then return 1 end
  if jb.lastEnd[id] and math.abs(now - jb.lastEnd[id]) < 15 then
    say(id, string.format("Wait %d seconds before the next job.", 15 - math.abs(now - jb.lastEnd[id])))
    return 1
  end
  local cars = G.job.cars(id)
  if #cars == 0 then say(id, "Get in a car first.") return 1 end
  if #G.job.onPlaces() == 0 then say(id, "There are no delivery places on this map yet.") return 1 end
  local from, car, best
  for _, c in ipairs(cars) do
    local pl, d = G.job.placeAt(c.x, c.y, c.z, jb.c.radius)
    if pl and (not best or d < best) then from, car, best = pl, c, d end
  end
  if not from then
    local pl, d = G.job.nearest(cars[1].x, cars[1].y)
    say(id, string.format("Drive to a delivery place first. Nearest: %s, %d m %s.", pl.name, math.floor(d + 0.5),
      G.compass({ x = cars[1].x, y = cars[1].y }, pl)))
    return 1
  end
  local to
  local q = G.job.cut(arg, 32)
  if q ~= "" then
    to = G.job.findPlace(q)
    if not to then say(id, string.format("No place called %s on this map.", q)) return 1 end
    if to.id == from.id or G.job.flat(from, to) < jb.c.min_m then
      say(id, string.format("%s is too close - pick a place at least %d m away.", to.name, jb.c.min_m))
      return 1
    end
  else
    local far = {}
    for _, pl in ipairs(G.job.onPlaces()) do
      if pl.id ~= from.id and G.job.flat(from, pl) >= jb.c.min_m then far[#far + 1] = pl end
    end
    if #far == 0 then say(id, "There's nowhere to deliver to from here - the other places are too close, or there are none.") return 1 end
    to = far[math.random(1, #far)]
  end
  local m = math.floor(G.job.flat(from, to) + 0.5)
  local limit = math.min(3600, 90 + math.ceil(m / 1000 * jb.c.mins_km * 60))
  local _, model = lap.classOf(car.data)
  j = { pid = id, vid = car.vid, model = model or "", cargo = jb.CARGO[math.random(1, #jb.CARGO)], m = m,
        from = { id = from.id, name = from.name, x = from.x, y = from.y, z = from.z },
        to = { id = to.id, name = to.name, x = to.x, y = to.y, z = to.z },
        pay = G.job.payFor(m), startT = now, endT = now + limit,
        lx = car.x, ly = car.y, lz = car.z, ltim = car.tim, lt = now, driven = 0 }
  jb.run[id] = j
  local km = string.format("%.1f", m / 1000)
  if G.eco.on() and j.pay > 0 then
    say(id, string.format("Job: take %s from %s to %s, %s km. Pay: %d credits. Time: %s. /job cancel stops it.", j.cargo,
      from.name, to.name, km, j.pay, G.job.clock(limit)))
  else
    say(id, string.format("Job: take %s from %s to %s, %s km. Time: %s. /job cancel stops it.", j.cargo, from.name, to.name, km,
      G.job.clock(limit)))
  end
  return 1
end

-- The one place a job ends without a delivery: says the line for why ("left" says nothing) and logs the two
-- kinds of delivery that didn't count ("fast", "drive").
function G.job.finish(pid, why)
  local jb, j = G.job, G.job.run[pid]
  if not j then return end
  local now = os.time()
  jb.run[pid], jb.lastEnd[pid] = nil, now
  if why == "cancel" then say(pid, "Job cancelled.")
  elseif why == "time" then say(pid, string.format("Out of time - the %s didn't reach %s. No pay.", j.cargo, j.to.name))
  elseif why == "fast" then say(pid, "That was faster than any car can drive, so the delivery doesn't count.")
  elseif why == "drive" then
    say(pid, string.format("The server didn't see you drive from %s to %s, so the delivery doesn't count.", j.from.name, j.to.name))
  elseif why == "jump" then say(pid, "Your car jumped (a teleport or a reset to home), so the job was cancelled.")
  elseif why == "car" then say(pid, "You changed car, so the cargo is gone - job cancelled.")
  elseif why == "gone" then say(pid, "Your car was removed, so the cargo is gone - job cancelled.")
  elseif why == "game" then say(pid, "You joined a game, so the job was cancelled.")
  elseif why == "off" then say(pid, "Delivery jobs were turned off - job cancelled.")
  elseif why == "place" then
    local gone = G.job.byId(j.to.id) and G.job.byId(j.to.id).on and j.from or j.to
    say(pid, string.format("%s isn't a delivery place any more - job cancelled.", gone.name))
  end
  if why == "fast" or why == "drive" then
    event("job", string.format(',"name":"%s","from":"%s","to":"%s","cargo":"%s","m":%d,"secs":%d,"paid":0,"ok":false,"why":"%s"',
      jsonEscape(G.pname(pid)), jsonEscape(j.from.name), jsonEscape(j.to.name), jsonEscape(j.cargo), j.m, now - j.startT, why))
  end
end

-- the totals row of a player, made when there is none (the oldest last delivery makes room when full)
function G.job.row(name)
  local jb, l = G.job, name:lower()
  local r = jb.rows[l]
  if r then r.name = name return r end
  if jb.nrows >= jb.MAX.rows then
    local oldL, oldT = nil, nil
    for k, x in pairs(jb.rows) do
      if oldT == nil or x.last < oldT then oldL, oldT = k, x.last end
    end
    if oldL then jb.rows[oldL], jb.nrows = nil, jb.nrows - 1 end
    if not jb.full then jb.full = true event("jobfull") end
  end
  r = { name = name, n = 0, m = 0, paid = 0, last = 0 }
  jb.rows[l], jb.nrows = r, jb.nrows + 1
  return r
end

-- arrived: the checks of a delivery that counts, then the totals, the challenge, the badge and the pay
function G.job.deliver(pid, j, now)
  local jb, secs = G.job, now - j.startT
  if secs < j.m / 60 then return G.job.finish(pid, "fast") end           -- faster than 216 km/h in a straight line
  if j.driven < 0.8 * j.m then return G.job.finish(pid, "drive") end
  jb.run[pid], jb.lastEnd[pid] = nil, now
  local name = G.pname(pid)
  -- the count first, then the pay (as G.chal.done does): a crash in between can lose the pay but never pays twice
  local r = G.job.row(name)
  r.n, r.m, r.last = math.min(jb.MAX.n, r.n + 1), math.min(jb.MAX.n, r.m + j.m), now
  jb.dirty = true
  say(pid, string.format("Delivered %s to %s in %s!", j.cargo, j.to.name, G.job.clock(secs)))
  -- deliveries always count for challenges (also with count=admins), straight from here and not through G.emit
  if G.chal.on() then G.chal.roll() G.chal.add(pid, "jobs", 1) end
  if r.n >= jb.MAX.badge then G.give(name, "courier") end       -- once; nothing while badges are off
  local paid = 0
  if j.pay > 0 then paid = G.eco.pay(name, j.pay, "games", "delivery") end
  r.paid = math.min(jb.MAX.n, r.paid + paid)
  event("job", string.format(',"name":"%s","from":"%s","to":"%s","cargo":"%s","m":%d,"secs":%d,"paid":%d,"ok":true',
    jsonEscape(name), jsonEscape(j.from.name), jsonEscape(j.to.name), jsonEscape(j.cargo), j.m, secs, paid))
  G.job.save(true)
  if paid > 0 then G.eco.save(true) end
end

-- Once a second while any job runs: the job's car in G.cars (the tick sampled it just before)
function G.job.look(now)
  local jb = G.job
  if next(jb.run) == nil then return end
  if not G.job.on() then
    for pid in pairs(jb.run) do G.job.finish(pid, "off") end
    return
  end
  local r = jb.c.radius
  for pid, j in pairs(jb.run) do
    local c
    for _, x in ipairs(G.cars) do if x.pid == pid and x.vid == j.vid then c = x break end end
    local arrived, jumped = false, false
    if c then                                   -- no car this look (lag): nothing happens
      local dt = now - j.lt
      local step = math.sqrt((c.x - j.lx) ^ 2 + (c.y - j.ly) ^ 2)
      if step > 400 and step > 80 * dt + 50 then jumped = true
      else
        local counted = dt <= 6 and c.tim > j.ltim and step <= 80 * dt + 50
        if counted then j.driven = j.driven + step end
        local to = j.to
        if (counted and crossed({ j.lx, j.ly, j.lz }, { c.x, c.y, c.z }, { to.x, to.y, to.z }, r))
           or math.sqrt((c.x - to.x) ^ 2 + (c.y - to.y) ^ 2 + (c.z - to.z) ^ 2) <= r then arrived = true end
        j.lx, j.ly, j.lz, j.ltim, j.lt = c.x, c.y, c.z, c.tim, now
      end
    end
    local from, to = G.job.byId(j.from.id), G.job.byId(j.to.id)
    if jumped then G.job.finish(pid, "jump")
    elseif G.job.busy(pid) then G.job.finish(pid, "game")
    elseif not (from and from.on and to and to.on) then G.job.finish(pid, "place")
    elseif arrived then G.job.deliver(pid, j, now)
    elseif now >= j.endT then G.job.finish(pid, "time") end
  end
end

-- the on-screen panel while a job runs, or nil (the helper mod draws it: a panel and a DROP-OFF column)
function G.job.hud(pid)
  local j = G.job.run[pid]
  if not j then return nil end
  return { k = "job", st = "on", track = j.to.name, cp = { j.to.x, j.to.y, j.to.z }, rad = G.job.c.radius,
           left = math.max(0, j.endT - os.time()), lbl = "DROP-OFF" }
end

function G.job.left(pid)
  local jb = G.job
  jb.run[pid], jb.stamp[pid], jb.lastEnd[pid] = nil, nil, nil
end

-- /job, /job status: your job, or the nearest place
function G.job.status(id)
  local jb, now = G.job, os.time()
  local j = jb.run[id]
  if j then
    local here = { x = j.lx, y = j.ly }          -- the last look, unless the job's car can be read now
    for _, c in ipairs(G.job.cars(id)) do if c.vid == j.vid then here = c end end
    say(id, string.format("Taking %s to %s: %d m %s, %s left.", j.cargo, j.to.name, math.floor(G.job.flat(here, j.to) + 0.5),
      G.compass(here, j.to), G.job.clock(j.endT - now)))
    return 1
  end
  local r = not G.isGuest(id) and jb.rows[G.pname(id):lower()]
  if r and r.n > 0 then
    if r.n == 1 then say(id, "No job right now. You've made 1 delivery.")
    else say(id, string.format("No job right now. You've made %d deliveries.", r.n)) end
  end
  local cars = G.job.cars(id)
  local pl, d = nil, nil
  if cars[1] then pl, d = G.job.nearest(cars[1].x, cars[1].y) end
  if #G.job.onPlaces() == 0 then say(id, "There are no delivery places on this map yet.")
  elseif pl then
    say(id, string.format("Nearest place: %s, %d m %s. Type /job take there.", pl.name, math.floor(d + 0.5),
      G.compass({ x = cars[1].x, y = cars[1].y }, pl)))
  else
    say(id, "Delivery jobs: drive to a delivery place, type /job take, and take the cargo where it has to go. /job cancel stops a job.")
  end
  return 1
end

-- /job places: at most 20 names, nearest first when the player has a car, else by name
function G.job.places(id)
  local list = G.job.onPlaces()
  if #list == 0 then say(id, "There are no delivery places on this map yet.") return 1 end
  local car = G.job.cars(id)[1]
  if car then
    for _, pl in ipairs(list) do pl.d = G.job.flat(pl, car) end
    table.sort(list, function(a, b) return a.d < b.d end)
  else
    table.sort(list, function(a, b) return a.name:lower() < b.name:lower() end)
  end
  local names, max = {}, G.job.MAX.list
  for i = 1, math.min(max, #list) do names[i] = list[i].name end
  if #list > max then say(id, string.format("Delivery places on this map: %s and %d more.", table.concat(names, ", "), #list - max))
  else say(id, string.format("Delivery places on this map: %s", table.concat(names, ", "))) end
  return 1
end

-- /job place <name> (admins): a new place where the admin's car is
function G.job.addPlace(id, name, arg)
  local jb, map = G.job, currentMap()
  if not G.job.okMap(map) then say(id, "The server's map isn't known, so delivery places can't be added.") return 1 end
  -- the name is shown to every player who takes a job: cleaned like a chat line, and the chat filter looks at it
  local pname = G.job.cleanName(G.job.cut((U.plain(arg):gsub("[;,]", "")), 32))
  if not pname then say(id, "Give the place a name: /job place <name>") return 1 end
  if esModText(id, name, pname) then return 1 end
  G.job.readPlaces()
  if jb.gameBad then say(id, "The places file is damaged - fix or remove jobplaces.tsv first.") return 1 end
  G.job.build()
  local p = carPos(id)
  if not p then say(id, "Get in a car first.") return 1 end
  local here = { x = p[1], y = p[2] }
  for _, pl in ipairs(jb.list) do
    if pl.name:lower() == pname:lower() then say(id, string.format("There's already a place called %s on this map.", pl.name)) return 1 end
  end
  for _, pl in ipairs(jb.list) do
    if G.job.flat(pl, here) < 2 * jb.c.radius then
      say(id, string.format("That's too close to %s - places must be at least %d m apart.", pl.name, 2 * jb.c.radius))
      return 1
    end
  end
  if #jb.list >= jb.MAX.perMap then say(id, string.format("This map has %d places - that's the most. Remove one first.", jb.MAX.perMap)) return 1 end
  if jb.nall >= jb.MAX.all then say(id, string.format("There are %d delivery places - that's the most. Remove one first.", jb.MAX.all)) return 1 end
  local used = {}
  for _, pl in ipairs(jb.game) do used[pl.id] = true end
  for _, pl in ipairs(jb.c.place) do used[pl.id] = true end
  local pid
  repeat pid = string.format("%x%04x", os.time(), math.random(0, 65535)) until not used[pid]
  local function r2(v) return tonumber(string.format("%.2f", v)) end
  local keep = jb.game
  local game = {}
  for i, pl in ipairs(keep) do game[i] = pl end
  game[#game + 1] = { id = pid, name = pname, map = map, x = r2(p[1]), y = r2(p[2]), z = r2(p[3]), by = G.job.cut(name, 60),
                      t = os.time() }
  jb.game = game
  local ok, why = G.job.writePlaces()
  if not ok then
    jb.game = keep
    if why == "full" then say(id, "The places file is full - remove a place first.")
    else say(id, "The places file can't be saved right now - check that jobplaces.tsv isn't read-only.") end
    return 1
  end
  G.job.build()
  say(id, string.format("Added the delivery place %s.", pname))
  return 1
end

-- /job unplace <name> (admins): only places made in the game; jobplaces.tsv is written again
function G.job.removePlace(id, arg)
  local jb = G.job
  local q = G.job.cut(arg, 32)
  G.job.readPlaces()
  if jb.gameBad then say(id, "The places file is damaged - fix or remove jobplaces.tsv first.") return 1 end
  G.job.build()
  local hit
  for _, pl in ipairs(jb.list) do
    if pl.src == "game" and q ~= "" and pl.name:lower() == q:lower() then hit = pl break end
  end
  if not hit then
    say(id, string.format("No place called %s that was made in the game. Places made on the dashboard are removed there.", q))
    return 1
  end
  local keep, game = jb.game, {}
  for _, pl in ipairs(keep) do if pl.id ~= hit.id then game[#game + 1] = pl end end
  jb.game = game
  if not G.job.writePlaces() then
    jb.game = keep
    say(id, "The places file can't be saved right now - check that jobplaces.tsv isn't read-only.")
    return 1
  end
  G.job.build()
  say(id, string.format("Removed the delivery place %s.", hit.name))
  return 1
end

-- /job, /jobs and /delivery. nil (not ours) while jobs are off, so another plugin's /job keeps working.
function G.job.cmd(id, cmd, arg)
  if cmd ~= "job" and cmd ~= "jobs" and cmd ~= "delivery" then return nil end
  local jb = G.job
  local on = G.job.on()
  if not jb.c.on or (jb.c.cmd == "delivery" and cmd ~= "delivery") then return nil end
  if not on and not jb.paused then return nil end
  if jb.paused then say(id, "Delivery jobs are paused - the server's jobs file is damaged.") return 1 end
  local now = os.time()
  if jb.stamp[id] and math.abs(now - jb.stamp[id]) < 2 then return 1 end   -- handled: the line stays out of the chat
  jb.stamp[id] = now
  local sub, rest = tostring(arg or ""):match("^(%S*)%s*(.-)$")
  sub = (sub or ""):lower()
  if sub == "" or sub == "status" then return G.job.status(id) end
  if sub == "take" then return G.job.take(id, rest) end
  if sub == "cancel" then
    if not jb.run[id] then say(id, "You don't have a job.") return 1 end
    G.job.finish(id, "cancel")
    return 1
  end
  if sub == "places" then return G.job.places(id) end
  if sub == "place" or sub == "unplace" then
    local name = G.pname(id)
    if not isAdmin(name:lower()) then say(id, "Only the server's admins can add delivery places.") return 1 end
    if sub == "place" then return G.job.addPlace(id, name, rest) end
    return G.job.removePlace(id, rest)
  end
  say(id, "Delivery jobs: drive to a delivery place, type /job take, and take the cargo where it has to go. /job cancel stops a job.")
  return 1
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam). This section sits
-- before the titles section, so the title line stays the outermost esExtraChat.
G.prev.jobChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.job.cmd(id, cmd:lower(), arg)
    if r then return r end
  end
  return G.prev.jobChat(id, name, message, cmd, arg)
end

G.prev.jobSug = sug.list
function sug.list(id)
  local out = G.prev.jobSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.job.on() then
    local c = G.job.c.cmd == "delivery" and "delivery" or "job"
    add(c, "take or cancel", "Delivery jobs: carry cargo for credits")
    if isAdmin(G.pname(id):lower()) then add(c, "place name", "Admin: add a delivery place where you are") end
  end
  return out
end

-- the job's panel on screen (the helper mod): a race, cops and robbers or a party game still win, as G.hudTick
-- asks them first; a running job hides a lap-timing panel
G.prev.jobHudLap = G.hudLap
function G.hudLap(pid)
  return G.job.hud(pid) or G.prev.jobHudLap(pid)
end

G.prev.jobLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.jobLeft(id)
  G.job.left(id)
end

-- the job's car removed: the cargo is gone
G.prev.jobDeleted = esOnDeleted
function esOnDeleted(pid, vid, ...)
  local r = G.prev.jobDeleted(pid, vid, ...)
  local j = G.job.run[pid]
  if j and j.vid == vid then G.job.finish(pid, "gone") end
  return r
end

-- another car in the job's car (the lap.onEdit rule): runs after the inner handlers. When one of them refused
-- the edit (1), BeamMP deletes the car without an event: the cargo is gone. An edit that names no car (paint,
-- parts) changes nothing.
G.prev.jobEdited = esVehEdited
function esVehEdited(pid, vid, data, ...)
  local r = G.prev.jobEdited(pid, vid, data, ...)
  local j = G.job.run[pid]
  if r == 1 and j and j.vid == vid then
    G.job.finish(pid, "gone")
  elseif r ~= 1 and j and j.vid == vid then
    local _, car, doubt = lap.classOf(data)
    if doubt == "escaped" or doubt == "mixed" or (doubt ~= "none" and j.model ~= "" and car ~= j.model) then
      G.job.finish(pid, "car")
    end
  end
  return r
end

-- the timer: one look at the cars a second while a job runs (after the tick inside sampled them), the totals
-- at most every 30 seconds
G.prev.jobTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local jb, now = G.job, os.time()
  local on = G.job.on()
  local look = next(jb.run) ~= nil and math.abs(now - jb.sampT) >= 1
  if look then jb.sampT, G.needCars = now, true end
  G.prev.jobTick(fromPlayer)
  if look then G.job.look(now) end
  if on then G.job.save(false) end
end

G.job.load()

-- ------------------------------------------------------------------ bounties (1.24.0)
-- Off until the owner switches it on (dashboard: Games -> Bounties), and only while credits and cops and robbers
-- are on. A player types /bounty Bob 100: the 100 credits leave their wallet at once, the fee (10%) leaves the
-- game, the rest sits on Bob's head until a cop busts Bob in cops and robbers, the placer takes it back
-- (/bounty cancel), Bob turns bounties off for himself (/bounty off), or it runs out and goes back. Bounties make no
-- credits: they move them from one player to another, so the bounds are per pair and per collector a day.
-- Guests never place, are never a target and never collect. The placer stays anonymous to players.
--   bounties.txt   written by the dashboard: on=, min=, max=, fee=, per_placer=, per_target=, hours=, cap_day=,
--                  players=, remove=<id> (a moderator's Remove)
--   bounties.tsv   written here only: #v, #day, then rows b (open: id placer target held fee placed ends),
--                  o (opted out: name since), d (placer target: placed today), p (placer collector: collected today),
--                  g (collector credits today), c (collected: name count credits last), then #end
-- A bounties.tsv without its #end line (or too big, or too many rows of a kind) is damaged: then bounties pause
-- until it is fixed or the dashboard starts them again. Wallet first, then bounties.tsv when a bounty is placed;
-- bounties.tsv first, then the wallet when credits come back: a crash in between loses credits, never makes them.
-- Nothing is written while bounties are off. Nothing in this section has a top-level local (Lua's limit).
G.F.bountycfg, G.F.bounties = DIR .. "bounties.txt", DIR .. "bounties.tsv"
G.bounty = {
  c = { on = false, min = 50, max = 500, fee = 10, per_placer = 3, per_target = 3, hours = 72, cap_day = 500, players = 3,
        remove = {}, file = false }, cfgAt = -1000, offSeen = 0,   -- file: bounties.txt was there and read; offSeen: reads in a row that said on=off
  open = {},             -- list of { id =, by =, on =, held =, fee =, t =, untilT = }, oldest first
  out = {}, nout = 0,    -- lower-case name -> { name =, t = }
  day = "", dset = {}, nday = 0, got = {},  -- dset["d\talice\tbob"] / ["p\talice\tcarol"] = true; got[lower] = { name =, n = }
  done = {}, ndone = 0,  -- lower-case name -> { name =, n =, credits =, last = }
  loaded = false, ready = false, paused = false, dirty = false, loadT = -1000, minT = -1000, expT = -1000, errSaid = false,
  stamp = {}, quote = {},
  later = {},            -- the owner's money changes made while bounties.tsv was damaged: applied once it reads again
  KEYS = { min = { 50, 10, 100000 }, max = { 500, 10, 100000 }, fee = { 10, 0, 50 }, per_placer = { 3, 1, 10 },
           per_target = { 3, 1, 10 }, hours = { 72, 1, 168 }, cap_day = { 500, 0, 100000 }, players = { 3, 2, 8 } },
  MAX = { cfg = 65536, bytes = 1024 * 1024, open = 100, out = 2000, day = 2000, done = 5000, remove = 200, list = 8 },
}

-- bounties.txt every 10 seconds (the jobs.txt rules: at most 64 KB, a cut-off last line dropped, a bad number
-- takes the default). A missing file is "off" for the commands, but only a file that says on=off counts toward
-- giving the bounties back (offSeen).
function G.bounty.readCfg(now)
  local b = G.bounty
  if math.abs(now - b.cfgAt) < 10 then return end
  b.cfgAt = now
  local c = { on = false, remove = {}, file = false }
  for k, d in pairs(b.KEYS) do c[k] = d[1] end
  local f = U.open(G.F.bountycfg)
  if f then
    c.file = true
    local text = f:read(b.MAX.cfg) or ""
    f:close()
    if #text >= b.MAX.cfg then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a line
    local nrem = 0
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif b.KEYS[k] then
        local d = b.KEYS[k]
        c[k] = G.chal.int(v, d[2], d[3]) or d[1]
      elseif k == "remove" and #v >= 6 and #v <= 16 and v:match("^[0-9a-z]+$") and not c.remove[v] and nrem < b.MAX.remove then
        c.remove[v], nrem = true, nrem + 1
      end
    end
  end
  if c.max < c.min then c.min = c.max end       -- the most wins
  b.offSeen = (c.file and not c.on) and b.offSeen + 1 or 0
  b.c = c
  -- a damaged file that was fixed or removed
  if b.paused and math.abs(now - b.loadT) >= 10 then G.bounty.load() end
  -- a damaged file is told once per pause, and only while bounties are switched on (nothing is written while off)
  if b.paused and c.on and not b.errSaid then
    b.errSaid = true
    event("bountyerror", ',"file":"bounties.tsv"')
    print("EasyServerStats: bounties.tsv is damaged - bounties are paused until it is fixed or started again")
  end
end

function G.bounty.on()
  local b = G.bounty
  b.readCfg(os.time())
  return (b.c.on and b.ready and not b.paused) and true or false
end

-- At the start, and every 10 seconds while the file is damaged. Reads only: never writes a file or a log line.
-- No file: ready and empty (a server that never used bounties never gets one).
function G.bounty.load()
  local b, M = G.bounty, G.bounty.MAX
  b.loadT = os.time()
  local text = G.job.open(G.F.bounties, M.bytes)
  local open, ids, out, nout, dset, nday, got, done, ndone, day = {}, {}, {}, 0, {}, 0, {}, {}, 0, ""
  local n = { b = 0, o = 0, day = 0, c = 0 }
  local function int(x) return G.chal.int(x, 0, 1e11) end
  local function nm(x) return x and G.eco.name(x) == x and x or nil end
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    local k = p[1]
    if k == "#day" then day = (p[2] or ""):match("^%d%d%d%d%-%d%d%-%d%d$") or ""
    elseif k == "b" then
      n.b = n.b + 1
      local id, by, on, held, fee, t, untilT = p[2] or "", nm(p[3]), nm(p[4]), int(p[5]), int(p[6]), int(p[7]), int(p[8])
      if #id >= 6 and #id <= 16 and id:match("^[0-9a-z]+$") and not ids[id] and by and on and held and fee and t and untilT then
        ids[id] = true
        open[#open + 1] = { id = id, by = by, on = on, held = held, fee = fee, t = t, untilT = untilT }
      end
    elseif k == "o" then
      n.o = n.o + 1
      local name = nm(p[2])
      if name and not out[name:lower()] then out[name:lower()], nout = { name = name, t = int(p[3]) or 0 }, nout + 1 end
    elseif k == "d" or k == "p" then
      n.day = n.day + 1
      local a, z = nm(p[2]), nm(p[3])
      local key = a and z and (k .. "\t" .. a:lower() .. "\t" .. z:lower())
      if key and not dset[key] then dset[key], nday = true, nday + 1 end
    elseif k == "g" then
      n.day = n.day + 1
      local name, v = nm(p[2]), int(p[3])
      if name and v and not got[name:lower()] then got[name:lower()], nday = { name = name, n = v }, nday + 1 end
    elseif k == "c" then
      n.c = n.c + 1
      local name = nm(p[2])
      if name and not done[name:lower()] then
        done[name:lower()] = { name = name, n = int(p[3]) or 0, credits = int(p[4]) or 0, last = int(p[5]) or 0 }
        ndone = ndone + 1
      end
    end
  end
  if text == nil or n.b > M.open or n.o > M.out or n.day > M.day or n.c > M.done then
    if not b.paused then b.errSaid = false end
    b.paused, b.ready = true, false
    return
  end
  table.sort(open, function(x, y) if x.t ~= y.t then return x.t < y.t end return x.id < y.id end)
  b.open, b.out, b.nout, b.dset, b.nday, b.got, b.done, b.ndone, b.day = open, out, nout, dset, nday, got, done, ndone, day
  b.loaded = text ~= false
  b.paused, b.ready, b.dirty, b.errSaid = false, true, false, false
  G.bounty.dayCheck()
end

-- the whole bounties.tsv, or nil when it would be more than the readers take (it would read back as damaged)
function G.bounty.text()
  local b = G.bounty
  local out = { "#v\t1", "#day\t" .. b.day }
  local function sorted(t) local keys = {} for k in pairs(t) do keys[#keys + 1] = k end table.sort(keys) return keys end
  for _, x in ipairs(b.open) do
    out[#out + 1] = string.format("b\t%s\t%s\t%s\t%d\t%d\t%d\t%d", x.id, x.by, x.on, x.held, x.fee, x.t, x.untilT)
  end
  for _, k in ipairs(sorted(b.out)) do out[#out + 1] = string.format("o\t%s\t%d", b.out[k].name, b.out[k].t) end
  for _, k in ipairs(sorted(b.dset)) do out[#out + 1] = k end
  for _, k in ipairs(sorted(b.got)) do out[#out + 1] = string.format("g\t%s\t%d", b.got[k].name, b.got[k].n) end
  for _, k in ipairs(sorted(b.done)) do
    local r = b.done[k]
    out[#out + 1] = string.format("c\t%s\t%d\t%d\t%d", r.name, r.n, r.credits, r.last)
  end
  out[#out + 1] = "#end"
  local text = table.concat(out, "\n") .. "\n"
  if #text > b.MAX.bytes then return nil end
  return text
end

-- Only when something changed (a server where no bounty was ever placed never gets the file). True when the
-- file holds what memory holds; false when it couldn't be written (callers then undo their change).
function G.bounty.save(force)
  local b = G.bounty
  if b.paused or not b.ready then return false end
  if not b.dirty then return true end
  local text = G.bounty.text()
  if not text then
    print("EasyServerStats: a bounty failed: bounties.tsv would be bigger than 1 MiB")
    return false
  end
  if G.eco.put(G.F.bounties, text) then b.dirty = false return true end
  return false
end

-- a new day: who placed on whom and who collected from whom start again
function G.bounty.dayCheck()
  local b = G.bounty
  local d = os.date("%Y-%m-%d", os.time())
  if d == b.day then return end
  if b.nday > 0 then b.dirty = true end
  b.dset, b.got, b.nday, b.day = {}, {}, 0, d
end

-- credits on one player's head (and how many bounties), the open bounties a player placed, and on a player
function G.bounty.headTotal(lname)
  local sum, n = 0, 0
  for _, x in ipairs(G.bounty.open) do if x.on:lower() == lname then sum, n = sum + x.held, n + 1 end end
  return sum, n
end
function G.bounty.openBy(lname)
  local n = 0
  for _, x in ipairs(G.bounty.open) do if x.by:lower() == lname then n = n + 1 end end
  return n
end
function G.bounty.openOn(lname)
  return select(2, G.bounty.headTotal(lname))
end
function G.bounty.byId(id)
  for _, x in ipairs(G.bounty.open) do if x.id == id then return x end end
end

-- the bounty of a list whose target is q (lower case): the exact name, else the only one that starts with it
function G.bounty.matchTarget(list, q)
  local hit, n = nil, 0
  for _, x in ipairs(list) do
    if x.on:lower() == q then return x end
    if x.on:lower():sub(1, #q) == q then hit, n = x, n + 1 end
  end
  return n == 1 and hit or nil
end

-- a collection into the totals (c rows): when the list is full, the row collected longest ago makes room
function G.bounty.addDone(name, credits, now)
  local b = G.bounty
  local l = name:lower()
  local r = b.done[l]
  if not r then
    if b.ndone >= b.MAX.done then
      local oldK
      for k, x in pairs(b.done) do if not oldK or x.last < b.done[oldK].last or (x.last == b.done[oldK].last and k < oldK) then oldK = k end end
      b.done[oldK], b.ndone = nil, b.ndone - 1
    end
    r = { name = name, n = 0, credits = 0, last = 0 }
    b.done[l], b.ndone = r, b.ndone + 1
  end
  r.n, r.credits, r.last, b.dirty = r.n + 1, r.credits + credits, now, true
  return r
end

-- Credits back to the players who placed these bounties (why: expired, cancel, removed, optout, off). Only while
-- credits are on. bounties.tsv first: when it can't be written, the bounties stay open and no wallet changes.
-- Returns true when written, and the credits that came back per bounty.
function G.bounty.refund(list, why)
  local b, e = G.bounty, G.eco
  if b.paused or not b.ready or not G.eco.on() then return false end
  local gone, keep, back, hit = {}, {}, {}, {}
  for _, x in ipairs(list) do gone[x] = true back[x] = 0 end
  -- only bounties open right now come back: one given twice, or already gone, is never paid again
  for _, x in ipairs(b.open) do
    if gone[x] then hit[#hit + 1], gone[x] = x, nil else keep[#keep + 1] = x end
  end
  local old = b.open
  b.open = keep
  if #keep ~= #old then b.dirty = true end
  if not G.bounty.save(true) then
    b.open = old
    print("EasyServerStats: a bounty failed: bounties.tsv can't be written - the credits stay in the bounties for now")
    return false
  end
  for _, x in ipairs(hit) do
    local r = G.eco.wallet(x.by, true)
    local n = 0
    if r then
      n = math.max(0, math.min(x.held, e.MAX.bal - r.bal))
      r.bal, r.spent, e.dirty = r.bal + n, math.max(0, r.spent - n), true
    end
    back[x] = n
    event("bountyback", string.format(',"name":"%s","target":"%s","back":%d,"why":"%s","id":"%s"', jsonEscape(x.by),
      jsonEscape(x.on), n, why, x.id))
    local pid = G.pidOf(x.by:lower())
    if pid ~= nil then
      if why == "expired" then say(pid, string.format("Your bounty on %s ran out - %d credits came back to you.", x.on, n))
      elseif why == "removed" then say(pid, string.format("An admin took back your bounty on %s - %d credits came back to you.", x.on, n))
      elseif why == "optout" then say(pid, string.format("%s doesn't take part in bounties any more - %d credits came back to you.", x.on, n))
      elseif why == "off" then say(pid, string.format("Bounties were turned off - %d credits came back to you.", n)) end
    end
  end
  G.eco.save(true)
  return true, back
end

-- is this player in a game of cops and robbers (signed up, or a cop or robber in the running one)?
function G.bounty.inGame(id)
  local k = G.cnr
  if not k then return false end
  local role = k.role and k.role[id]
  return (k.join and k.join[id]) and true or role == "cop" or role == "robber"
end

-- /bounty name credits: every rule, then the quote; the same again within 30 seconds places it (qt: the quote
-- this player was given last, already taken out of G.bounty.quote, so every refusal clears it)
function G.bounty.place(id, q, credits, now, qt)
  local b, c = G.bounty, G.bounty.c
  local name = G.pname(id)
  local l = name:lower()
  local shown = U.plain(G.job.cut(q, 32))
  if G.isGuest(id) then say(id, "Guests can't use bounties - log in with your BeamMP account.") return 1 end
  if G.eco.name(name) ~= name then say(id, "Bounties can't count for a name that starts or ends with a space.") return 1 end
  if credits < c.min or credits > c.max then say(id, string.format("A bounty must be from %d to %d credits.", c.min, c.max)) return 1 end
  local tpid, err = findPlayer(q)
  if err then say(id, string.format("More than one player matches %s - type more of the name.", shown)) return 1 end
  if tpid == nil then say(id, string.format("No player called %s is online.", shown)) return 1 end
  local tname = G.pname(tpid)
  local tl = tname:lower()
  if tl == l then say(id, "You can't put a bounty on yourself.") return 1 end
  if G.isGuest(tpid) then say(id, string.format("%s is a guest - guests can't have bounties.", tname)) return 1 end
  -- (nor does the roleplay background traffic game: it never plays, so nobody could collect)
  if G.eco.name(tname) ~= tname or b.out[tl] or esRpBg(tpid) then
    say(id, string.format("%s doesn't take part in bounties.", tname))
    return 1
  end
  for _, x in ipairs(b.open) do
    if x.by:lower() == l and x.on:lower() == tl then
      say(id, string.format("You already have a bounty on %s. /bounty cancel %s takes it back.", tname, tname))
      return 1
    end
  end
  G.bounty.dayCheck()
  if b.dset["d\t" .. l .. "\t" .. tl] then say(id, string.format("You can put a bounty on %s only once a day.", tname)) return 1 end
  local mine = G.bounty.openBy(l)
  if mine >= c.per_placer then say(id, string.format("You have %d bounties open - that's the most. Wait for one to end.", mine)) return 1 end
  local on = G.bounty.openOn(tl)
  if on >= c.per_target then say(id, string.format("%s already has %d bounties - that's the most.", tname, on)) return 1 end
  if #b.open >= b.MAX.open or b.nday >= b.MAX.day then
    say(id, "There are too many bounties on this server right now. Try again later.")
    return 1
  end
  G.eco.day()
  local e = G.eco
  local r = e.w[l]
  local bal = r and r.bal or 0
  if bal < credits then say(id, string.format("You only have %d credits.", bal)) return 1 end
  local fee = c.fee > 0 and math.ceil(credits * c.fee / 100) or 0
  local held = credits - fee
  if not (qt and qt.l == tl and qt.a == credits and math.abs(now - qt.t) <= 30) then
    b.quote[id] = { l = tl, a = credits, t = now }
    say(id, string.format("A bounty of %d credits on %s: %d is the fee, %d go to the cop who busts %s in cops and robbers. If nobody does in %d hours, the %d come back to you. Type the same again within 30 seconds to place it.",
      credits, tname, fee, held, tname, c.hours, held))
    return 1
  end
  -- the wallet first: when it can't be written, nothing happened
  r.bal, r.spent, r.seen, e.dirty = r.bal - credits, r.spent + credits, now, true
  G.eco.save(true)
  if e.dirty then
    r.bal, r.spent = r.bal + credits, r.spent - credits
    say(id, "Credits can't be saved right now, so the bounty wasn't placed. Try again later.")
    return 1
  end
  local bid
  for _ = 1, 100 do
    bid = string.format("%x%04x", math.floor(now), math.random(0, 65535))
    if not G.bounty.byId(bid) and not c.remove[bid] then break end
  end
  local x = { id = bid, by = name, on = tname, held = held, fee = fee, t = now, untilT = now + c.hours * 3600 }
  local dk = "d\t" .. l .. "\t" .. tl
  b.open[#b.open + 1] = x
  b.dset[dk], b.nday, b.dirty = true, b.nday + 1, true
  if not G.bounty.save(true) then
    table.remove(b.open)
    b.dset[dk], b.nday = nil, b.nday - 1
    r.bal, r.spent, e.dirty = r.bal + credits, r.spent - credits, true
    G.eco.save(true)
    print("EasyServerStats: a bounty failed: bounties.tsv can't be written - the bounty wasn't placed")
    say(id, "Credits can't be saved right now, so the bounty wasn't placed. Try again later.")
    return 1
  end
  event("bounty", string.format(',"name":"%s","target":"%s","held":%d,"fee":%d,"id":"%s"', jsonEscape(name), jsonEscape(tname),
    held, fee, bid))
  say(id, string.format("Bounty placed: %d credits on %s. You have %d credits left.", held, tname, r.bal))
  say(tpid, string.format("Someone put a bounty of %d credits on you. A cop who busts you in cops and robbers gets it. Type /bounty off if you don't want bounties.", held))
  if G.cnr and G.cnr.role and G.cnr.role[tpid] then say(id, "It counts from the next game of cops and robbers.") end
  return 1
end

-- /bounties: the targets with the most on their head first (never who placed them), then the asking player's own
function G.bounty.board(id)
  local b = G.bounty
  local by, list = {}, {}
  for _, x in ipairs(b.open) do
    local k = x.on:lower()
    if not by[k] then by[k] = { name = x.on, sum = 0, n = 0 } list[#list + 1] = by[k] end
    by[k].sum, by[k].n = by[k].sum + x.held, by[k].n + 1
  end
  table.sort(list, function(x, y) if x.sum ~= y.sum then return x.sum > y.sum end return x.name:lower() < y.name:lower() end)
  if #list == 0 then
    say(id, "No open bounties.")
  else
    local items = {}
    for i = 1, math.min(#list, b.MAX.list) do
      items[i] = string.format("%s %d", list[i].name, list[i].sum) .. (list[i].n > 1 and string.format(" (%d)", list[i].n) or "")
    end
    if #list > b.MAX.list then say(id, string.format("Open bounties: %s and %d more.", table.concat(items, ", "), #list - b.MAX.list))
    else say(id, string.format("Open bounties: %s.", table.concat(items, ", "))) end
  end
  say(id, "Bust a player in cops and robbers to collect their bounty.")
  local l = G.pname(id):lower()
  if G.isGuest(id) then return 1 end
  if b.out[l] then say(id, "You don't take part in bounties. /bounty on changes that.")
  elseif by[l] then say(id, string.format("There are %d credits on your head.", by[l].sum)) end
  return 1
end

-- /bounty off and /bounty on: a player's own choice (not during a game of cops and robbers)
function G.bounty.optOut(id, off, now)
  local b = G.bounty
  local name = G.pname(id)
  local l = name:lower()
  if G.isGuest(id) then say(id, "Guests can't use bounties - log in with your BeamMP account.") return 1 end
  if G.eco.name(name) ~= name then say(id, "Bounties can't count for a name that starts or ends with a space.") return 1 end
  if G.bounty.inGame(id) then say(id, "You can't change this during cops and robbers.") return 1 end
  if not off then
    if not b.out[l] then say(id, "You already take part in bounties.") return 1 end
    local was = b.out[l]
    b.out[l], b.nout, b.dirty = nil, b.nout - 1, true
    if not G.bounty.save(true) then
      b.out[l], b.nout = was, b.nout + 1
      say(id, "Bounties can't be saved right now. Try again later.")
      return 1
    end
    say(id, "Players can put bounties on you again.")
    return 1
  end
  if b.out[l] then say(id, "You already don't take part in bounties.") return 1 end
  if b.nout >= b.MAX.out then say(id, "The list is full - ask an admin to remove the bounties on you.") return 1 end
  local list = {}
  for _, x in ipairs(b.open) do if x.on:lower() == l then list[#list + 1] = x end end
  b.out[l], b.nout, b.dirty = { name = name, t = now }, b.nout + 1, true
  if not G.bounty.refund(list, "optout") then
    b.out[l], b.nout = nil, b.nout - 1
    say(id, "Bounties can't be saved right now. Try again later.")
    return 1
  end
  say(id, "Nobody can put a bounty on you now.")
  if #list > 0 then say(id, string.format("%d bounties on you were taken back.", #list)) end
  return 1
end

-- /bounty cancel <name>: the placer takes back their own open bounty (the target may be offline); the fee stays gone
function G.bounty.cancel(id, q)
  local b = G.bounty
  local l = G.pname(id):lower()
  local mine = {}
  for _, x in ipairs(b.open) do if x.by:lower() == l then mine[#mine + 1] = x end end
  local x = G.bounty.matchTarget(mine, trim(q):lower())
  if not x then say(id, string.format("You have no bounty on %s.", U.plain(G.job.cut(q, 32)))) return 1 end
  local ok, back = G.bounty.refund({ x }, "cancel")
  if not ok then say(id, "Bounties can't be saved right now. Try again later.") return 1 end
  say(id, string.format("Bounty on %s taken back - %d credits came back to you. The fee isn't paid back.", x.on, back[x]))
  return 1
end

function G.bounty.help(id)
  local b, c = G.bounty, G.bounty.c
  local l = G.pname(id):lower()
  say(id, "Bounties: /bounty name credits puts credits on a player's head. A cop who busts that player in cops and robbers gets them. /bounties shows the list.")
  say(id, string.format("The fee is %d%%. A bounty ends after %d hours and comes back to you if nobody collects it.", c.fee, c.hours))
  if G.isGuest(id) then return 1 end
  local n = G.bounty.openBy(l)
  if n > 0 then say(id, string.format("You have %d bounties open.", n)) end
  if b.out[l] then say(id, "You don't take part in bounties. /bounty on changes that.")
  else say(id, "Type /bounty off if you don't want bounties on you.") end
  return 1
end

-- /bounty and /bounties. nil (not ours) while bounties are off, so another plugin's /bounty keeps working.
function G.bounty.cmd(id, cmd, arg)
  if cmd ~= "bounty" and cmd ~= "bounties" then return nil end
  local b = G.bounty
  local now = os.time()
  b.readCfg(now)
  if not b.c.on or not (b.ready or b.paused) then return nil end
  if b.stamp[id] and math.abs(now - b.stamp[id]) < 2 then return 1 end   -- handled: the line stays out of the chat
  b.stamp[id] = now
  if b.paused then say(id, "Bounties are paused - the bounty file on this server is damaged. An admin can fix it on the dashboard.") return 1 end
  if not G.eco.on() then say(id, "Credits are turned off on this server, so there are no bounties.") return 1 end
  local quote = b.quote[id]
  b.quote[id] = nil                                    -- anything but the same /bounty again clears the quote
  local a = trim(U.clean(arg or ""))
  local head, last = a:match("^(.-)%s+(%S+)$")
  local credits = head and head ~= "" and U.num(last, 1, 1e9)
  local sub, rest = a:match("^(%S*)%s*(.-)$")
  sub = (sub or ""):lower()
  local board = cmd == "bounties" or (not credits and sub == "list")
  if credits or board then
    G.readCfg(now)
    if not G.cfg.cnr then say(id, "Bounties need cops and robbers, and it is turned off on this server.") return 1 end
    if board then return G.bounty.board(id) end
    return G.bounty.place(id, head, credits, now, quote)
  end
  if sub == "off" and rest == "" then return G.bounty.optOut(id, true, now) end
  if sub == "on" and rest == "" then return G.bounty.optOut(id, false, now) end
  if sub == "cancel" and rest ~= "" then return G.bounty.cancel(id, rest) end
  if sub == "" or sub == "help" then return G.bounty.help(id) end
  say(id, "Use /bounty name credits, for example /bounty Bob 100.")
  return 1
end

function G.bounty.left(id)
  local b = G.bounty
  b.stamp[id], b.quote[id] = nil, nil
  if b.told then b.told[id] = nil end       -- the cop's "once per bust" marks (collecting)
end

-- ---- collecting (a bust in cops and robbers) and giving back (expiry, Remove on the dashboard, bounties off)
-- A cop busted a robber (called after the bust itself, see the G.cnrBust hook below). Every open bounty on the
-- robber that was placed before this game began, by someone else than the cop, is paid to the cop: at most one
-- per placer and cop a day, and at most cap_day credits a day into one player. bounties.tsv is written first:
-- when it can't be, everything goes back in memory and nothing is paid (a crash in between loses a payout, it
-- never pays twice). The robber hears nothing more; the cop hears each reason a bounty wasn't for them once.
function G.bounty.claim(k, cop, robber)
  local b, c = G.bounty, G.bounty.c
  if not G.bounty.on() or not G.eco.on() or k.state ~= "on" then return end
  local here = players()
  if here[cop] == nil or here[robber] == nil or G.isGuest(cop) or G.isGuest(robber) then return end
  local cname, rname = G.pname(cop), G.pname(robber)
  if G.eco.name(cname) ~= cname or G.eco.name(rname) ~= rname then return end
  local cl, rl = cname:lower(), rname:lower()
  local list = {}
  for _, x in ipairs(b.open) do if x.on:lower() == rl then list[#list + 1] = x end end
  if #list == 0 then return end
  local told = {}
  -- each reason once per bust (several bounties on one robber)
  local function once(key) if told[key] then return false end told[key] = true return true end
  -- the game's size at the bust: everyone still in it (any role) who isn't a guest
  local n = 0
  for pid in pairs(k.role or {}) do if not G.isGuest(pid) then n = n + 1 end end
  if n < c.players then
    say(cop, string.format("This game has fewer than %d players who aren't guests, so bounties don't count.", c.players))
    return
  end
  G.bounty.dayCheck()
  local now = os.time()
  for _, x in ipairs(list) do
    local pk = "p\t" .. x.by:lower() .. "\t" .. cl
    local g = b.got[cl]
    if not k.startT or x.t >= k.startT then
      if once("late") then say(cop, string.format("The bounty on %s was placed after this game began, so it counts from the next game.", x.on)) end
    elseif x.by:lower() == cl then
      if once("mine") then say(cop, string.format("You placed the bounty on %s, so it isn't for you.", x.on)) end
    elseif b.dset[pk] then
      if once("pair") then say(cop, "You already collected a bounty from the same player today.") end
    elseif c.cap_day > 0 and (g and g.n or 0) + x.held > c.cap_day then
      if once("cap") then say(cop, "You reached today's limit for bounties.") end
    elseif b.nday + 2 > b.MAX.day then
      -- no room for today's rows: it stays open (said nowhere; the server is full of bounties today)
    elseif not G.eco.wallet(cname, true) then
      -- no wallet can be made for the cop (the wallet list is full, told on the dashboard): it stays open
    else
      local oldOpen, oldNday, oldG = b.open, b.nday, g and g.n
      local oldDone, oldNdone, rec = {}, b.ndone, b.done[cl]
      for key, r in pairs(b.done) do oldDone[key] = r end
      local oldRec = rec and { n = rec.n, credits = rec.credits, last = rec.last }
      local keep = {}
      for _, y in ipairs(b.open) do if y ~= x then keep[#keep + 1] = y end end
      b.open = keep
      b.dset[pk], b.nday = true, b.nday + 1
      if g then g.n = g.n + x.held else b.got[cl], b.nday = { name = cname, n = x.held }, b.nday + 1 end
      G.bounty.addDone(cname, x.held, now)
      b.dirty = true
      if not G.bounty.save(true) then
        -- not written: all of it back, nothing paid, the bounty stays open for a later bust
        b.open, b.nday, b.done, b.ndone = oldOpen, oldNday, oldDone, oldNdone
        b.dset[pk] = nil
        if g then g.n = oldG else b.got[cl] = nil end
        if rec then rec.n, rec.credits, rec.last = oldRec.n, oldRec.credits, oldRec.last end
        print("EasyServerStats: a bounty failed: bounties.tsv can't be written - the bounty stays open")
        return
      end
      local paid = G.eco.pay(cname, x.held, "bounty", "bounty")
      G.eco.save(true)
      event("bountypaid", string.format(',"name":"%s","target":"%s","by":"%s","paid":%d,"id":"%s"', jsonEscape(cname),
        jsonEscape(x.on), jsonEscape(x.by), paid, x.id))
      say(-1, string.format("%s collected a bounty of %d credits on %s!", cname, x.held, x.on))
      local ppid = G.pidOf(x.by:lower())
      if ppid ~= nil then say(ppid, string.format("%s collected your bounty on %s.", cname, x.on)) end
    end
  end
end

-- the bounties whose time is up go back to the players who placed them
function G.bounty.expire(now)
  local list = {}
  for _, x in ipairs(G.bounty.open) do if x.untilT <= now then list[#list + 1] = x end end
  if #list > 0 then G.bounty.refund(list, "expired") end
end

-- bounties.txt said on=off twice in a row: every open bounty goes back
function G.bounty.offPass()
  local list = {}
  for i, x in ipairs(G.bounty.open) do list[i] = x end
  if #list > 0 then G.bounty.refund(list, "off") end
end

-- a moderator's Remove (remove=<id> in bounties.txt): only ids still open, so a line read again does nothing
function G.bounty.applyRemove()
  local b, list = G.bounty, {}
  for _, x in ipairs(b.open) do if b.c.remove[x.id] then list[#list + 1] = x end end
  if #list > 0 then G.bounty.refund(list, "removed") end
end

-- bounties dropped without giving anything back (the owner emptied the wallets, or forgot the placer)
function G.bounty.drop(list)
  local b, gone, keep = G.bounty, {}, {}
  for _, x in ipairs(list) do gone[x] = true end
  for _, x in ipairs(b.open) do
    if gone[x] then
      b.dirty = true
      event("bountyback", string.format(',"name":"%s","target":"%s","back":0,"why":"reset","id":"%s"', jsonEscape(x.by),
        jsonEscape(x.on), x.id))
    else
      keep[#keep + 1] = x
    end
  end
  b.open = keep
end

-- The owner's money changes (walletops.tsv, after G.eco.apply took one): open bounties follow the wallets.
--   reset credits|all  open bounties dropped, nothing given back (the wallets were just emptied)
--   forget <name>      bounties placed by the name dropped; bounties on it go back to their placers; its rows gone
--   move <name> <to>   bounties placed by the name go back to <to>; bounties on it go back to their placers;
--                      its opt-out and collected totals move to <to>
function G.bounty.onOp(o)
  local b = G.bounty
  if not b.ready or b.paused then       -- damaged: kept for when the file reads again (a fixed or restored file)
    if #b.later < 200 then b.later[#b.later + 1] = o end
    return
  end
  if #b.open == 0 and b.nout == 0 and b.ndone == 0 then return end
  local name = G.eco.name(o.name)
  local l = name and name:lower()
  local function on(lname) local t = {} for _, x in ipairs(b.open) do if x.on:lower() == lname then t[#t + 1] = x end end return t end
  local function by(lname) local t = {} for _, x in ipairs(b.open) do if x.by:lower() == lname then t[#t + 1] = x end end return t end
  if o.op == "reset" and (o.text == "credits" or o.text == "all") then
    G.bounty.drop(b.open)
  elseif o.op == "forget" and l then
    G.bounty.drop(by(l))
    G.bounty.refund(on(l), "removed")
    if b.out[l] then b.out[l], b.nout, b.dirty = nil, b.nout - 1, true end
    if b.done[l] then b.done[l], b.ndone, b.dirty = nil, b.ndone - 1, true end
  elseif o.op == "move" and l then
    local to = G.eco.name(o.text)
    if not to or to:lower() == l then return end
    local tl = to:lower()
    local mine = by(l)
    for _, x in ipairs(mine) do x.by, b.dirty = to, true end   -- their credits moved to <to>: so does what comes back
    G.bounty.refund(mine, "removed")
    G.bounty.refund(on(l), "removed")
    if b.out[l] then
      if not b.out[tl] then b.out[tl] = { name = to, t = b.out[l].t } else b.nout = b.nout - 1 end
      b.out[l], b.dirty = nil, true
    end
    local d = b.done[l]
    if d then
      local into = b.done[tl]
      if into then
        into.n, into.credits, into.last = into.n + d.n, into.credits + d.credits, math.max(into.last, d.last)
        b.ndone = b.ndone - 1
      else
        b.done[tl] = { name = to, n = d.n, credits = d.credits, last = d.last }
      end
      b.done[l], b.dirty = nil, true
    end
  end
  -- not written now: the next minute tries again
  G.bounty.save(true)
end

-- Every 10 seconds from the timer: bounties.txt, a moderator's Remove; once a minute: the day, expiry, bounties
-- turned off. With credits off nothing is given back (and nothing written): it waits until they are on again.
-- A missing bounties.txt never gives anything back (only one that says on=off, twice in a row).
function G.bounty.minute(now)
  local b = G.bounty
  b.readCfg(now)
  if not b.ready or b.paused then return end
  if #b.later > 0 then                  -- the owner's changes made while the file was damaged, in their order
    local list = b.later
    b.later = {}
    for _, o in ipairs(list) do G.bounty.onOp(o) end
  end
  local credits = G.eco.on()
  if credits and b.c.file and next(b.c.remove) then G.bounty.applyRemove() end
  if math.abs(now - b.expT) < 60 then return end
  b.expT = now
  if credits and b.c.on then
    G.bounty.dayCheck()
    G.bounty.expire(now)
  end
  if credits and b.c.file and not b.c.on and b.offSeen >= 2 and #b.open > 0 then G.bounty.offPass() end
  G.bounty.save(false)
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam). This section sits
-- before the titles section, so the title line stays the outermost esExtraChat.
G.prev.bountyChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.bounty.cmd(id, cmd:lower(), arg)
    if r then return r end
  end
  return G.prev.bountyChat(id, name, message, cmd, arg)
end

G.prev.bountySug = sug.list
function sug.list(id)
  local out = G.prev.bountySug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.bounty.on() and G.eco.on() and G.cfg.cnr then
    add("bounty", "name credits", "Put credits on a player's head")
    add("bounties", "", "Open bounties")
  end
  return out
end

G.prev.bountyLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.bountyLeft(id)
  G.bounty.left(id)
end

-- a bust (G.cnrTick looks G.cnrBust up when it calls it): the bust itself first, then the bounties on the robber.
-- A failure here never breaks the game.
G.prev.bountyBust = G.cnrBust
function G.cnrBust(k, cop, robber)
  G.prev.bountyBust(k, cop, robber)
  local ok, err = pcall(G.bounty.claim, k, cop, robber)
  if not ok then print("EasyServerStats: a bounty failed: " .. tostring(err)) end
end

-- the owner's money changes (G.eco.ops looks G.eco.apply up when it calls it)
G.prev.bountyApply = G.eco.apply
function G.eco.apply(o)
  local ok = G.prev.bountyApply(o)
  if ok then
    local fine, err = pcall(G.bounty.onOp, o)
    if not fine then print("EasyServerStats: a bounty failed: " .. tostring(err)) end
  end
  return ok
end

-- the timer layers further in, in a pcall: an error there is printed (once while it repeats) and this layer still
-- runs. Returns true when they ran through. key: the calling layer (each one remembers its own last error).
G.tickErr = {}
function G.tickInside(key, f, fromPlayer)
  local ok, err = pcall(f, fromPlayer)
  if ok then G.tickErr[key] = nil return true end
  err = tostring(err)
  if err ~= G.tickErr[key] then G.tickErr[key] = err print("EasyServerStats: the timer failed: " .. err) end
  return false
end

G.prev.bountyTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  G.tickInside("bounty", G.prev.bountyTick, fromPlayer)      -- an error further in doesn't stop the bounties' minute
  local b, now = G.bounty, os.time()
  if math.abs(now - b.minT) < 10 then return end
  b.minT = now
  local ok, err = pcall(G.bounty.minute, now)
  if not ok then print("EasyServerStats: a bounty failed: " .. tostring(err)) end
end

G.bounty.load()

-- ------------------------------------------------------------------ titles and name colours
-- Something more to spend credits on: a title shown before the name in the chat ("[Drifter] Bob: hi") and
-- a colour for the name (BeamMP's ^ codes). Off until the owner switches it on (dashboard: Games -> Credits
-- and garage -> Titles and name colours), and only while credits are on. Guests get nothing.
--   money.txt      looks=on|off, title=<id><TAB><text><TAB><price>, colour=<code><TAB><price> (price 0 or
--                  none: not for sale, only an admin gives it)
--   cosmetics.tsv  written here only (saved with the wallet, see G.eco.save): #v, then
--                  o <name> title|colour <id or code> <unix> <price paid> buy|gift   (owned)
--                  w <name> <title id or -> <colour code or -> <unix>              (worn)
--                  then #end. Damaged (no #end) = credits pause, like wallet.tsv and garage.tsv.
-- A player's line is re-sent with the title and colour (MP.SendChatMessage, never say(): its translation
-- would rewrite a player's words) and the layer returns 2 = "the plugin showed this line itself" (see
-- the guard at the bottom). The Discord bridge keeps the plain name.
G.looks = {
  COLOURS = { ["1"] = "dark blue", ["2"] = "dark green", ["3"] = "teal", ["4"] = "dark red", ["5"] = "purple",
              ["6"] = "orange", ["7"] = "grey", ["8"] = "dark grey", ["9"] = "blue", ["a"] = "green",
              ["b"] = "aqua", ["c"] = "red", ["d"] = "pink", ["e"] = "yellow", ["f"] = "white" },
  ORDER = { "1", "2", "3", "4", "5", "6", "7", "8", "9", "a", "b", "c", "d", "e", "f" },
  -- a title may not look like a staff tag: none of these as a whole word...
  STAFF = { admin = true, admins = true, administrator = true, mod = true, mods = true, moderator = true,
            moderators = true, owner = true, staff = true, server = true, console = true, system = true, dev = true,
            developer = true, official = true, support = true, helper = true, host = true, op = true, gm = true },
  -- ...and none of these anywhere once everything but the letters is gone ("A d m i n", "moderador")
  STAFF_IN = { "admin", "modera", "beammp", "easyserver" },
  MAX = { titles = 40, items = 60, len = 16 },
}

-- an id the dashboard makes for a title (players never see it)
function G.looks.okId(id)
  return type(id) == "string" and #id <= 24 and id:match("^[a-z0-9][a-z0-9%-]*$") ~= nil
end

-- the lower-case text and the forms a look-alike would take: digits (and !) as letters ("adm1n", "m0d",
-- "adm!n"), then also l as i and rn as m ("admln", "adrnin")
function G.looks.alike(low)
  local a = low:gsub("[013457!]", { ["0"] = "o", ["1"] = "i", ["3"] = "e", ["4"] = "a", ["5"] = "s", ["7"] = "t", ["!"] = "i" })
  local b = a:gsub("l", "i"):gsub("rn", "m")
  return { low, a, b }
end

-- A title the game may show and sell. fixed = true: only the rules that never change (characters, length,
-- staff words); otherwise also the chat filter and the kick words from the Moderation page.
function G.looks.okTitle(text, fixed)
  if type(text) ~= "string" or #text < 2 or #text > G.looks.MAX.len then return false end
  if not text:match("^[A-Za-z0-9][A-Za-z0-9 '!&%.%-]*$") or not text:find("%a") or text:find("  ", 1, true)
     or text:sub(-1) == " " then return false end
  for _, form in ipairs(G.looks.alike(text:lower())) do
    -- single letters in a row count as one word: "M o d", "G.M.", "S-t-a-f-f"
    local run = ""
    for w in (form .. " "):gmatch("(%w*)%W") do
      if #w == 1 then run = run .. w
      elseif #w > 1 then
        if G.looks.STAFF[w] or G.looks.STAFF[run] then return false end
        run = ""
      end
    end
    if G.looks.STAFF[run] then return false end
    local letters = form:gsub("%A", "")
    if G.looks.STAFF[letters] then return false end         -- "Mo d", "St aff"
    for _, w in ipairs(G.looks.STAFF_IN) do
      if letters:find(w, 1, true) then return false end
    end
  end
  if fixed then return true end
  readMod(os.time())
  local low = text:lower()
  for _, w in ipairs(mod.words) do
    if low:find(w, 1, true) then return false end
  end
  return kickWordIn(low) == nil
end

function G.looks.on()
  return (G.eco.on() and G.eco.c.looks) and true or false
end

-- cosmetics.tsv's text -> what players own and wear (bad rows, doubles and rows past the limits skipped;
-- a worn item the player doesn't own is dropped)
function G.looks.parse(text)
  local e, L = G.eco, G.looks
  local k, n, wear = {}, 0, {}
  for line in text:gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1] == "o" then
      local name, x = G.eco.name(p[2]), p[4] or ""
      local key = nil
      if p[3] == "title" and L.okId(x) then key = "title:" .. x
      elseif p[3] == "colour" and L.COLOURS[x] then key = "colour:" .. x end
      if name and key then
        local l = name:lower()
        local r = k[l]
        if not r and n < e.MAX.wallets then
          r, n = { name = name, n = 0, items = {} }, n + 1
          k[l] = r
        end
        if r and not r.items[key] and r.n < L.MAX.items then
          r.items[key] = { t = G.eco.int(p[5], 0, 1e11) or 0, price = G.eco.int(p[6], 0, e.MAX.price) or 0,
                           how = p[7] == "buy" and "buy" or "gift" }
          r.n = r.n + 1
        end
      end
    elseif p[1] == "w" then
      wear[#wear + 1] = p
    end
  end
  local done = {}
  for _, p in ipairs(wear) do
    local name = G.eco.name(p[2])
    local l = name and name:lower()
    local r = l and k[l]
    if r and not done[l] then
      done[l] = true
      if r.items["title:" .. (p[3] or "")] then r.wt = p[3] end
      if r.items["colour:" .. (p[4] or "")] then r.wc = p[4] end
      r.ws = G.eco.int(p[5], 0, 1e11) or 0
    end
  end
  return k
end

function G.eco.looksText()
  local e, out, keys = G.eco, { "#v\t1" }, {}
  for l in pairs(e.k) do keys[#keys + 1] = l end
  table.sort(keys)
  for _, l in ipairs(keys) do
    local r, ks = e.k[l], {}
    for key in pairs(r.items) do ks[#ks + 1] = key end
    table.sort(ks)
    for _, key in ipairs(ks) do
      local x = r.items[key]
      local kind, v = key:match("^(%a+):(.*)$")
      out[#out + 1] = string.format("o\t%s\t%s\t%s\t%d\t%d\t%s", r.name, kind, v, x.t, x.price, x.how)
    end
    if r.wt or r.wc then out[#out + 1] = string.format("w\t%s\t%s\t%s\t%d", r.name, r.wt or "-", r.wc or "-", r.ws or 0) end
  end
  out[#out + 1] = "#end"
  return table.concat(out, "\n") .. "\n"
end

function G.looks.owns(l, key)
  local r = G.eco.k[l]
  return r and r.items[key] ~= nil or false
end

-- An item for a player; false when the player has 60 already, the list of players is full, or the name is one
-- cosmetics.tsv wouldn't give back as it is (" Bob" would come back as "Bob" after a restart).
function G.looks.give(name, key, price, how)
  local e = G.eco
  if type(name) ~= "string" or G.eco.name(name) ~= name then return false end
  local l = name:lower()
  local r = e.k[l]
  if r and r.items[key] then return true end
  if not r then
    local n = 0
    for _ in pairs(e.k) do n = n + 1 end
    if n >= e.MAX.wallets then return false end
    r = { name = name, n = 0, items = {} }
  end
  if r.n >= G.looks.MAX.items then return false end
  r.items[key], r.n = { t = os.time(), price = price, how = how }, r.n + 1
  e.k[l], e.cdirty, e.dirty = r, true, true
  return true
end

-- the owner's changes (walletops.tsv): title / untitle <id>, colour / uncolour <code>.
-- Returns valid, and the text for the moneyop event (the title's text when it is in the list).
function G.looks.op(op, name, x, pid)
  local e = G.eco
  local t = (op == "title" or op == "untitle") and "title" or "colour"
  if (t == "title" and not G.looks.okId(x)) or (t == "colour" and not G.looks.COLOURS[x]) then return false end
  G.eco.readCfg(os.time())
  local key, l = t .. ":" .. x, name:lower()
  local known = t == "title" and e.c.titles[x] and e.c.titles[x].text or nil
  if op == "title" or op == "colour" then
    local had = G.looks.owns(l, key)
    if not G.looks.give(name, key, 0, "gift") then return false end
    if pid and not had and G.looks.on() then
      if known then say(pid, string.format("An admin gave you the title [%s].", known))
      elseif t == "colour" then say(pid, string.format("An admin gave you the name colour %s.", G.looks.cname(x))) end
    end
  else
    local r = e.k[l]
    if r and r.items[key] then
      r.items[key], r.n = nil, r.n - 1
      if t == "title" and r.wt == x then r.wt = nil end
      if t == "colour" and r.wc == x then r.wc = nil end
      if r.n <= 0 then e.k[l] = nil end
      e.cdirty = true
    end
  end
  return true, known or x
end

-- move: everything to the new name; a name that already wears something keeps its own
function G.looks.move(l, tl, to)
  local e = G.eco
  local from = e.k[l]
  if not from then return end
  e.k[l], e.cdirty = nil, true
  local into = e.k[tl] or { name = to, n = 0, items = {} }
  local ks = {}
  for key in pairs(from.items) do ks[#ks + 1] = key end
  table.sort(ks)
  for _, key in ipairs(ks) do
    if not into.items[key] and into.n < G.looks.MAX.items then into.items[key], into.n = from.items[key], into.n + 1 end
  end
  if not (into.wt or into.wc) then
    if from.wt and into.items["title:" .. from.wt] then into.wt = from.wt end
    if from.wc and into.items["colour:" .. from.wc] then into.wc = from.wc end
    into.ws = from.ws
  end
  if into.n > 0 then e.k[tl] = into end
end

-- a colour from what a player typed: the code ("6"), the English name, or its name in the chat's language
function G.looks.colourBy(q)
  q = trim(tostring(q or "")):lower()
  if G.looks.COLOURS[q] then return q end
  i18n.read(os.time())
  for _, code in ipairs(G.looks.ORDER) do
    local en = G.looks.COLOURS[code]
    if q == en or q == i18n.tr(en, 1):lower() then return code end
  end
  return nil
end

-- a colour's name in the chat's language (one at a time: a list joined into one {} is never translated)
function G.looks.cname(code)
  i18n.read(os.time())
  return i18n.tr(G.looks.COLOURS[code] or "", 1)
end

-- a title among ids: its exact text (any case), or the only one that starts with q. The id (or nil) and the hits.
function G.looks.titleBy(q, ids)
  q = trim(tostring(q or "")):lower()
  local titles, hits = G.eco.c.titles, {}
  if q == "" then return nil, hits end
  for _, tid in ipairs(ids) do
    local low = titles[tid] and titles[tid].text:lower()
    if low == q then return tid, { tid } end
    if low and low:sub(1, #q) == q then hits[#hits + 1] = tid end
  end
  if #hits == 1 then return hits[1], hits end
  return nil, hits
end

-- the titles a player owns that are still in the list, by their text; the colours a player owns
function G.looks.mine(l, kind)
  local r, c, out = G.eco.k[l], G.eco.c, {}
  if not r then return out end
  if kind == "title" then
    for _, tid in ipairs(c.tlist) do if r.items["title:" .. tid] then out[#out + 1] = tid end end
    table.sort(out, function(a, b) return c.titles[a].text:lower() < c.titles[b].text:lower() end)
  else
    for _, code in ipairs(G.looks.ORDER) do if r.items["colour:" .. code] then out[#out + 1] = code end end
  end
  return out
end

-- for sale: titles and colours with a price that the player doesn't own, cheapest first
function G.looks.forSale(l, kind)
  local c, list = G.eco.c, {}
  if kind == "title" then
    for _, tid in ipairs(c.tlist) do
      local t = c.titles[tid]
      if t.price >= 1 and not G.looks.owns(l, "title:" .. tid) then list[#list + 1] = { name = t.text, p = t.price } end
    end
  else
    for _, code in ipairs(G.looks.ORDER) do
      local p = c.colours[code]
      if p and not G.looks.owns(l, "colour:" .. code) then list[#list + 1] = { name = G.looks.cname(code), p = p } end
    end
  end
  table.sort(list, function(a, b) if a.p ~= b.p then return a.p < b.p end return a.name:lower() < b.name:lower() end)
  return list
end

function G.looks.anyForSale()
  local c = G.eco.c
  if next(c.colours) then return true end
  for _, tid in ipairs(c.tlist) do if c.titles[tid].price >= 1 then return true end end
  return false
end

-- /shop titles, /shop colours (guests may look, like at the cars)
function G.looks.shop(id, l, kind)
  if not G.looks.on() then say(id, "Titles and name colours are turned off on this server.") return 1 end
  local list = G.looks.forSale(l, kind)
  if #list == 0 then
    say(id, kind == "title" and "No titles are for sale here." or "No name colours are for sale here.")
    return 1
  end
  local line = {}
  for i, x in ipairs(list) do
    line[#line + 1] = x.name .. " " .. x.p
    if #line == 8 or i == #list then
      local all = table.concat(line, ", ")
      if kind == "title" then say(id, "Titles you can buy: " .. all) else say(id, "Name colours you can buy: " .. all) end
      line = {}
    end
  end
  say(id, kind == "title" and "Type /buy title <name> to buy one." or "Type /buy colour <name> to buy one.")
  return 1
end

-- /buy title <name>, /buy colour <name>: the first time says the price, the same again within 30 seconds buys.
-- Only what has a price of 1 or more is for sale (0 or none: only an admin gives it, never "free").
function G.looks.buy(id, name, kind, q, now)
  local e = G.eco
  local l = name:lower()
  local title = kind == "title"
  local key, label, price
  if title then
    local ids = {}
    for _, tid in ipairs(e.c.tlist) do if e.c.titles[tid].price >= 1 then ids[#ids + 1] = tid end end
    local tid, hits = G.looks.titleBy(q, ids)
    if not tid then
      e.quote[id] = nil
      if #hits > 1 then
        local texts = {}
        for i = 1, math.min(8, #hits) do texts[i] = e.c.titles[hits[i]].text end
        table.sort(texts)
        say(id, "Which one? " .. table.concat(texts, ", "))
      else
        say(id, string.format("No title called \"%s\" is for sale. Type /shop titles to see the list.", q))
      end
      return 1
    end
    key, label, price = "title:" .. tid, e.c.titles[tid].text, e.c.titles[tid].price
  else
    local code = G.looks.colourBy(q)
    if not (code and e.c.colours[code]) then
      e.quote[id] = nil
      say(id, string.format("No colour called \"%s\" is for sale. Type /shop colours to see the list.", q))
      return 1
    end
    key, label, price = "colour:" .. code, G.looks.cname(code), e.c.colours[code]
  end
  if G.looks.owns(l, key) then
    say(id, title and string.format("You already own [%s].", label) or string.format("You already own the name colour %s.", label))
    return 1
  end
  local r = e.w[l]
  local bal, qt = r and r.bal or 0, e.quote[id]
  local function poor()
    if title then say(id, string.format("[%s] costs %d credits - you only have %d.", label, price, bal))
    else say(id, string.format("The name colour %s costs %d credits - you only have %d.", label, price, bal)) end
    return 1
  end
  if qt and qt.m == key and math.abs(now - qt.t) <= 30 then
    if qt.p ~= price then
      e.quote[id] = { m = key, p = price, t = now }
      local what = (title and "title " or "colour ") .. label
      say(id, string.format("The price of %s changed - it is %d credits now. Type /buy %s again to buy it.", what, price, what))
      return 1
    end
    e.quote[id] = nil
    if not r or bal < price then return poor() end
    -- the item first, then the credits: a crash in between gives a free item, never lost credits
    if not G.looks.give(name, key, price, "buy") then say(id, "You can't have more titles and colours.") return 1 end
    r.bal, r.spent, r.name, r.seen, e.dirty = r.bal - price, r.spent + price, name, now, true
    local x = key:match(":(.*)$")
    event("buylook", string.format(',"name":"%s","look":"%s","id":"%s","text":"%s","price":%d', jsonEscape(name),
      title and "title" or "colour", jsonEscape(x), jsonEscape(title and label or G.looks.COLOURS[x]), price))
    G.eco.save(true)
    if title then
      say(id, string.format("You bought the title [%s] for %d credits. You have %d left. Wear it: /title %s", label, price, r.bal, label))
    else
      say(id, string.format("You bought the name colour %s for %d credits. You have %d left. Use it: /colour %s", label, price, r.bal, label))
    end
    return 1
  end
  if bal < price then
    e.quote[id] = nil
    return poor()
  end
  e.quote[id] = { m = key, p = price, t = now }
  if title then
    say(id, string.format("[%s] costs %d credits and you have %d. Type /buy title %s again within 30 seconds to buy it.", label, price, bal, label))
  else
    say(id, string.format("The name colour %s costs %d credits and you have %d. Type /buy colour %s again within 30 seconds to buy it.",
      label, price, bal, label))
  end
  return 1
end

-- the two lines /garage adds
function G.looks.garage(id, l)
  if not G.looks.on() then return end
  local ts, cs = G.looks.mine(l, "title"), G.looks.mine(l, "colour")
  for i, tid in ipairs(ts) do ts[i] = G.eco.c.titles[tid].text end
  for i, code in ipairs(cs) do cs[i] = G.looks.cname(code) end
  if #ts > 0 then say(id, "Your titles: " .. table.concat(ts, ", ")) end
  if #cs > 0 then say(id, "Your name colours: " .. table.concat(cs, ", ")) end
end

-- /title, /title <name>, /title off; /colour (/color), /colour <name>, /colour off. Choosing is private and free.
function G.looks.cmd(id, cmd, arg)
  local kind = (cmd == "title" and "title") or ((cmd == "colour" or cmd == "color") and "colour") or nil
  if not kind then return nil end
  local e, now = G.eco, os.time()
  if e.stamp[id] and math.abs(now - e.stamp[id]) < 2 then return 1 end
  e.stamp[id] = now
  if not G.looks.on() then say(id, "Titles and name colours are turned off on this server.") return 1 end
  local name = G.pname(id)
  if name == "" then return 1 end
  if G.isGuest(id) then say(id, "Guests can't have titles or name colours - log in with your BeamMP account.") return 1 end
  local l = name:lower()
  local q = trim((tostring(arg or ""):gsub("%c", ""))):sub(1, 40)
  local r, c = e.k[l], e.c
  local mine = G.looks.mine(l, kind)
  if kind == "title" then
    local worn = r and r.wt and r.items["title:" .. r.wt] and c.titles[r.wt] and c.titles[r.wt].text
    if q == "" then
      if #mine == 0 then say(id, "You don't have any titles yet. Type /shop titles to see what's for sale.") return 1 end
      for i, tid in ipairs(mine) do mine[i] = c.titles[tid].text end
      say(id, "Your titles: " .. table.concat(mine, ", "))
      if worn then say(id, string.format("You're wearing [%s]. Change it: /title <name>, or /title off.", worn))
      else say(id, "You're not wearing a title. Pick one: /title <name>") end
      return 1
    end
    if q:lower() == "off" or q:lower() == "none" then
      if r and r.wt then r.wt, r.ws, e.cdirty, e.dirty = nil, now, true, true end
      say(id, "Title removed.")
      return 1
    end
    local tid, hits = G.looks.titleBy(q, mine)
    if not tid then
      if #hits > 1 then
        local texts = {}
        for i = 1, math.min(8, #hits) do texts[i] = c.titles[hits[i]].text end
        say(id, "Which one? " .. table.concat(texts, ", "))
      else
        say(id, string.format("You don't own a title called \"%s\". Type /title to see yours.", q))
      end
      return 1
    end
    if r.wt ~= tid then r.wt, r.ws, e.cdirty, e.dirty = tid, now, true, true end
    say(id, string.format("You're now wearing [%s].", c.titles[tid].text))
    return 1
  end
  local using = r and r.wc and r.items["colour:" .. r.wc] and r.wc
  if q == "" then
    if #mine == 0 then say(id, "You don't have any name colours yet. Type /shop colours to see what's for sale.") return 1 end
    for i, code in ipairs(mine) do mine[i] = G.looks.cname(code) end
    say(id, "Your name colours: " .. table.concat(mine, ", "))
    if using then say(id, string.format("Your name colour is %s. Change it: /colour <name>, or /colour off.", G.looks.cname(using)))
    else say(id, "You're not using a name colour. Pick one: /colour <name>") end
    return 1
  end
  if q:lower() == "off" or q:lower() == "none" then
    if r and r.wc then r.wc, r.ws, e.cdirty, e.dirty = nil, now, true, true end
    say(id, "Name colour removed.")
    return 1
  end
  local code = G.looks.colourBy(q)
  if not (code and r and r.items["colour:" .. code]) then
    say(id, string.format("You don't own the name colour \"%s\". Type /colour to see yours.", q))
    return 1
  end
  if r.wc ~= code then r.wc, r.ws, e.cdirty, e.dirty = code, now, true, true end
  say(id, string.format("You're now using the name colour %s.", G.looks.cname(code)))
  return 1
end

-- The line the plugin sends instead of BeamMP's own: "[Drifter] ^6Bob^r: hello", or nil for BeamMP's own line
-- (titles off, a guest, a player who wears nothing that still counts, an empty line). Ownership is looked at
-- for every line, so a removed item stops at once. The name comes from BeamMP, not from the chat event;
-- control characters (a forged second line) and every ^ code in the name and the message are removed, again
-- and again until none is left (one pass turns "^^44" into "^4").
function G.looks.line(id, name, message)
  if not G.looks.on() then return nil end
  local nm = G.pname(id)
  if nm == "" or G.isGuest(id) or not tostring(message):find("%S") then return nil end
  local r, c = G.eco.k[nm:lower()], G.eco.c
  if not r then return nil end
  local title = r.wt and r.items["title:" .. r.wt] and c.titles[r.wt] and c.titles[r.wt].text
  local code = r.wc and r.items["colour:" .. r.wc] and G.looks.COLOURS[r.wc] and r.wc
  if not title and not code then return nil end
  readExtras(os.time())
  local tag = (cfg.tag and tags[id]) and ("[" .. tags[id] .. "] ") or ""     -- the chat tag (/tag VIP)
  nm = nm:gsub("%c", " ")
  local msg = tostring(message):gsub("%c", " ")
  local a, b
  repeat nm, a = nm:gsub("%^%w", "") msg, b = msg:gsub("%^%w", "") until a + b == 0
  if code then nm = nm:gsub("%^+$", "") end        -- "Bob^" and then "^r" would make "^^r"
  if nm == "" or not msg:find("%S") then return nil end
  if code then nm = "^" .. code .. nm .. "^r" end
  return tag .. (title and ("[" .. title .. "] ") or "") .. nm .. ": " .. msg
end

-- ---- hooked into the handlers above (the chat after mute, the bot check, the anti-spam and the filter)
-- The outermost esExtraChat: a line that isn't a command may be answered here without going further in -
-- the only thing further in for such a line is the /tag re-send, and the title line carries the tag too.
G.prev.looksChat = esExtraChat
function esExtraChat(id, name, message, cmd, arg)
  if cmd then
    local r = G.looks.cmd(id, cmd:lower(), arg)
    if r then return r end
    return G.prev.looksChat(id, name, message, cmd, arg)
  end
  -- a line that looks like a command of another plugin ("/8ball", "!pm Bob ...", ";ban", ".help") stays BeamMP's
  -- own: that plugin may hide it, and a re-sent copy would show it to everyone
  local m = tostring(message)
  if m:find("^%s*/") or m:find("^%s*[!;%.#%$]%a") then return G.prev.looksChat(id, name, message, cmd, arg) end
  local ok, line = pcall(G.looks.line, id, name, message)
  if not ok then print("EasyServerStats: titles failed: " .. tostring(line)) line = nil end
  -- 2 = shown by the plugin: Discord and the chat history count it as shown, the guard gives BeamMP a 1
  if line then MP.SendChatMessage(-1, line) return 2 end
  return G.prev.looksChat(id, name, message, cmd, arg)
end

G.prev.looksSug = sug.list
function sug.list(id)
  local out = G.prev.looksSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.looks.on() then
    add("title", "name", "Wear one of your titles")
    add("colour", "name", "Use one of your name colours")
  end
  return out
end

-- the credits are loaded here, after this section: cosmetics.tsv is read with G.looks
G.eco.load()

-- ------------------------------------------------------------------ planned events: games the event starts
-- The dashboard runs a planned event's steps (Config -> Events -> Steps) and sends each game as an action line
-- ("game", mode, laps or minutes, track), read by runActions. The game is started by nobody (by = nil, and an
-- empty byName, so the results name no starter): nobody is auto-joined, only admins can cancel it, and it counts
-- as admin-started (the owner planned it).
-- The join window is longer than a player's (60 s): the start is announced to people still driving over.
G.ev = { JOIN = 60 }

function G.ev.start(mode, num, text)
  G.cfgNow()                     -- the dashboard switched the game on for the event seconds ago: no 10 s old copy
  if mode ~= "race" and not G.PARTY[mode] then return end
  if mode == "koth" then return end              -- the hill needs a player's car: not an event step
  if not G.cfg[mode] then return end             -- turned off since the event started: the owner's choice
  local busy = G.busyWith()
  if busy then say(-1, busy .. " is still on, so the event skipped the next game.") return end
  local now = os.time()
  if mode == "race" then
    local t
    for _, x in ipairs(activeTracks()) do if x.name == text then t = x break end end   -- exact name only
    if not t then say(-1, "The event's race track isn't on this map, so the race was skipped.") return end
    local laps = (t.kind == "sprint") and 1 or math.max(1, math.min(20, math.floor(num or 3)))
    G.race = { track = t, laps = laps, by = nil, byName = "", byAdmin = true, state = "join",
               untilT = now + G.ev.JOIN, ent = {} }
    if laps == 1 then
      say(-1, string.format("Event race on %s, 1 lap! Type /race join in the next %d seconds and drive to the start line.", t.name, G.ev.JOIN))
    else
      say(-1, string.format("Event race on %s, %d laps! Type /race join in the next %d seconds and drive to the start line.", t.name, laps, G.ev.JOIN))
    end
    return
  end
  local mins = math.max(3, math.min(30, math.floor(num or G.cfg.party_minutes or 5)))
  G.party = { mode = mode, state = "join", by = nil, byName = "", byAdmin = true,
              untilT = now + G.ev.JOIN, minutes = mins, join = {}, names = {} }
  say(-1, string.format("Event game: %s (%d minutes)! Type /%s join in the next %d seconds.", G.PARTY[mode].title, mins, mode, G.ev.JOIN))
end

-- runActions (above G) reaches G.ev.start through this global
function esEventGame(mode, num, text)
  local ok, err = pcall(G.ev.start, mode, num, text)
  if not ok then print("EasyServerStats: event game failed: " .. tostring(err)) end
end

-- ------------------------------------------------------------------ reserved places
-- Dashboard: Config -> Reserved places. When the server is full, the names in reserved.txt (and the in-game
-- admins, if ticked) may still join, up to "places" over the limit: the login answers 2, which BeamMP reads as
-- "let this player past Max players". Only when the server really is full, so a BeamMP that reads 2 as "refuse"
-- refuses them only where they'd have been refused anyway. Never kicks anyone, never gets anyone past the
-- layers before it (maintenance, bans, the name filter, anti-bot, the allow-list, Discord members only), and a
-- guest never gets a place. Off (no file, or anything odd in it): the login is exactly as without this.
G.res = { at = -100, on = false, places = 0, admins = false, names = {}, granted = {}, hello = {},
          lastFull = {}, fullMin = 0, fullN = 0, noLive = false, failed = false }

function G.readReserved(t)
  local r = G.res
  if math.abs(t - r.at) < 10 then return end
  r.at = t
  local text = lap.capped(DIR .. "reserved.txt", lap.CAP.cfg)
  local on, places, admins, names, count = false, 0, false, {}, 0
  for line in (text or ""):gmatch("[^\n]+") do
    local k, v = trim(line):match("^(%a+)=(.*)$")
    if k == "on" then on = v == "on"
    elseif k == "places" then places = v:match("^[1-5]$") and tonumber(v) or 0
    elseif k == "admins" then admins = v == "on"
    elseif k == "name" and count < 1000 then
      v = trim(v)
      if v ~= "" and #v <= 64 and not names[v:lower()] then names[v:lower()] = true; count = count + 1 end
    end
  end
  r.on = on and places >= 1
  r.places, r.admins, r.names = places, admins, r.on and names or {}
end

-- the limit the running server really uses, or 0 when this BeamMP doesn't say (then the feature does nothing:
-- a guessed limit could answer 2 while public places are still free)
function G.reserveMax()
  local ok, v = pcall(function() return MP.Get(MP.Settings.MaxPlayers) end)
  if ok and type(v) == "number" and v >= 1 and v <= 1000 and v == math.floor(v) then return math.floor(v) end
  return 0
end

-- a "refused" line for the dashboard: once a minute per name and at most 30 a minute in all (guests come with
-- a new name each time). The text itself is answered every time.
function G.reserveRefused(name, lname, why, t)
  local r = G.res
  local last = r.lastFull[lname]
  if last and math.abs(t - last) < 60 then return end
  if math.abs(t - r.fullMin) >= 60 then r.fullMin, r.fullN = t, 0 end
  if r.fullN >= 30 then return end
  r.fullN = r.fullN + 1
  local n = 0
  for _ in pairs(r.lastFull) do n = n + 1 end
  if n > 200 then
    for k, x in pairs(r.lastFull) do if math.abs(t - x) >= 60 then r.lastFull[k] = nil end end
  end
  r.lastFull[lname] = t
  event("refused", string.format(',"name":"%s","why":"%s"', jsonEscape(name), why))
end

-- nil = nothing to say (BeamMP decides as usual), a text = refuse, 2 = let past the limit
function G.reserveCheck(name, isGuest)
  local t = os.time()
  G.readReserved(t)
  local r = G.res
  if not r.on then return nil end
  -- the roleplay traffic game's extra place (G.rp.bgSlot): it is never refused here, and the others see the old limit
  if G.rp.bgName(name, isGuest) then return nil end
  local max = G.reserveMax()
  if max < 1 then
    if not r.noLive then r.noLive = true; event("reservedoff", ',"why":"nolimit"') end
    return nil
  end
  max = max - G.rp.bgSlot()
  for k, h in pairs(r.hello) do if math.abs(t - h) > 300 then r.hello[k] = nil end end
  local online = {}
  for _, p in pairs(MP.GetPlayers() or {}) do online[tostring(p):lower()] = true end
  local n = MP.GetPlayerCount()
  n = (type(n) == "number" and n >= 0 and n < 1e6) and math.floor(n) or 0
  n = math.max(0, n - esRpBgN())
  -- a player let in a moment ago may not be counted yet: two friends at the same second can't both get the last place
  for k, gt in pairs(r.granted) do
    if online[k] or math.abs(t - gt) > 30 then r.granted[k] = nil else n = n + 1 end
  end
  if n < max then return nil end
  local lname = name:lower()
  if isGuest or not (r.names[lname] or (r.admins and isAdmin(lname))) then
    G.reserveRefused(name, lname, "full", t)
    return string.format("The server is full (%d players). Try again in a few minutes.", max)
  end
  if n >= max + r.places then
    G.reserveRefused(name, lname, "reserved_full", t)
    return "The server is full and the reserved places are taken too. Try again in a few minutes."
  end
  r.granted[lname], r.hello[lname] = t, t
  event("reserved", string.format(',"name":"%s","n":%d,"max":%d', jsonEscape(name), n, max))
  return 2
end

G.authBeforeReserved = esOnAuth
function esOnAuth(name, role, isGuest, identifiers)
  local why = G.authBeforeReserved(name, role, isGuest, identifiers)
  if why then return why end                -- maintenance, ban, name filter, anti-bot, allow-list, Discord gate
  name = tostring(name or "")
  G.res.hello[name:lower()] = nil           -- only a grant of this very login sends the line on joining
  local ok, r = pcall(G.reserveCheck, name, isGuest)
  if ok and r == nil then
    -- a player limit raised for the roleplay background traffic game keeps that place for it (G.rp.authFull; the
    -- roleplay section is further down, so it is looked up when called). Asked here, so this stays the outer layer.
    local ok2, r2 = pcall(function() return G.rp.authFull(name, isGuest) end)
    if ok2 then return r2 end
    return nil
  end
  if ok then return r end
  if not G.res.failed then
    G.res.failed = true
    print("EasyServerStats: reserved places failed: " .. tostring(r))
  end
  return nil
end
G.reserveAuth = esOnAuth

G.joinedBeforeReserved = esOnJoined
function esOnJoined(id)
  G.joinedBeforeReserved(id)
  local lname = tostring(MP.GetPlayerName(id) or ""):lower()
  local h = G.res.hello[lname]
  if h then
    G.res.hello[lname] = nil
    if math.abs(os.time() - h) <= 300 then say(id, "You joined on a reserved place - the server is full for everyone else.") end
  end
end
G.reserveJoined = esOnJoined

-- ------------------------------------------------------------------ day and night (Config -> Day and night)
-- Players vote for day or night, an admin sets it, or the owner fixes one. The helper mod sets the time of day on
-- each player's own screen (esSky); the clock stands still while one is active. Never touches cars or physics.
-- No sky.txt (or on=off): nothing is sent and no command is answered here, so /vote is the map vote as before.
--   sky.txt  written by the dashboard: on, votes, admin, day, night = on|off; fixed = off|day|night;
--            minutes = 15|30|60|0 (0 = until the server restarts); cooldown = 2|5|10|15; min = 1..20
G.sky = { at = -100, c = { on = false }, vote = nil, active = nil, sent = nil, known = false, lastPass = -1e9,
          lastFail = -1e9, failedBy = {}, helloAt = {}, adminAt = -1e9, failed = false }
G.SKY_WORDS = { day = true, night = true }
G.SKY_VOTE_SECONDS = 60
G.SKY_MINUTES = { ["15"] = 15, ["30"] = 30, ["60"] = 60, ["0"] = 0 }
G.SKY_COOLDOWNS = { ["2"] = 2, ["5"] = 5, ["10"] = 10, ["15"] = 15 }

-- an error in this section is printed once; chat then goes on to the older layers
function G.sky.oops(err)
  if G.sky.failed then return end
  G.sky.failed = true
  print("EasyServerStats: day and night failed: " .. tostring(err))
end

-- the owner's settings, read again at most every 10 s; anything odd = the default, and no file = off
function G.sky.read(t)
  local s = G.sky
  if math.abs(t - s.at) < 10 then return s.c end
  s.at = t
  local c = { on = false, votes = false, admin = false, day = false, night = false, fixed = "off", minutes = 30,
              cooldown = 5, min = 1 }
  local text = lap.capped(DIR .. "sky.txt", lap.CAP.cfg)
  for line in (text or ""):gmatch("[^\n]+") do
    local k, v = trim(line):match("^(%a+)=(.*)$")
    if k == "on" or k == "votes" or k == "admin" or k == "day" or k == "night" then c[k] = v == "on"
    elseif k == "fixed" then c.fixed = G.SKY_WORDS[v] and v or "off"
    elseif k == "minutes" then c.minutes = G.SKY_MINUTES[v] or 30
    elseif k == "cooldown" then c.cooldown = G.SKY_COOLDOWNS[v] or 5
    elseif k == "min" then
      local n = v:match("^%d%d?$") and tonumber(v)
      c.min = (n and n >= 1 and n <= 20) and n or 1
    end
  end
  s.c = c
  return c
end

-- the word everyone should see now, or nil (the map's own time). Only reads: no line, no event.
function G.sky.want(t)
  local s = G.sky
  if not s.c.on then return nil end
  local a = s.active
  if a and (a.untilT == 0 or t < a.untilT) then return a.choice end
  if s.c.fixed ~= "off" then return s.c.fixed end
  return nil
end

-- from the tick only: a vote's or an admin's choice whose time is up
function G.sky.expire(t)
  local a = G.sky.active
  if a and a.untilT > 0 and t >= a.untilT then
    G.sky.active = nil
    say(-1, "Back to the normal time of day.")
    event("sky", ',"set":"normal","by":"time"')
  end
end

-- tell every game what to show, only when it changed (and once after the plugin loaded while on)
function G.sky.push(t)
  local s = G.sky
  if not s.c.on and s.sent == nil then return end
  if type(MP.TriggerClientEvent) ~= "function" then return end
  local w = G.sky.want(t)
  if w ~= s.sent or (s.c.on and not s.known) then
    for pid in pairs(players()) do MP.TriggerClientEvent(pid, "esSky", w or "normal") end
    s.sent, s.known = w, s.c.on
  end
end

-- logged-in players online (guests can't vote and aren't counted, nor the roleplay background traffic game)
function G.sky.voters()
  local n = 0
  for pid in pairs(players()) do if not G.isGuest(pid) and not esRpBg(pid) then n = n + 1 end end
  return n
end

function G.sky.needed() return math.floor(G.sky.voters() / 2) + 1 end

-- the yes votes of players still online
function G.sky.count()
  local v, n, on = G.sky.vote, 0, {}
  if not v then return 0 end
  for pid, nm in pairs(players()) do on[tostring(nm):lower()] = pid end
  for lname in pairs(v.yes) do if on[lname] and not G.isGuest(on[lname]) then n = n + 1 end end
  return n
end

function G.sky.check(t)
  local s = G.sky
  local v = s.vote
  if not v then return end
  local n, needed = G.sky.count(), G.sky.needed()
  if n >= needed then
    local untilT = s.c.minutes > 0 and t + s.c.minutes * 60 or 0
    s.active = { choice = v.choice, untilT = untilT, by = "vote" }
    s.lastPass, s.vote = t, nil
    event("sky", ',"set":"' .. v.choice .. '","by":"vote","until":' .. untilT)
    if untilT > 0 then say(-1, "Vote passed - it's " .. v.choice .. " now for " .. s.c.minutes .. " minutes.")
    else say(-1, "Vote passed - it's " .. v.choice .. " now until the server restarts.") end
    G.sky.push(t)
  elseif t >= v.ends then
    say(-1, "The vote for " .. v.choice .. " failed (" .. n .. "/" .. needed .. " votes).")
    for k, x in pairs(s.failedBy) do if math.abs(t - x) >= 120 then s.failedBy[k] = nil end end
    s.failedBy[v.by], s.lastFail, s.vote = t, t, nil
  end
end

-- the hint after /vote alone and /sky alone: only the words this server allows (command words are never
-- filled in, so a translation can't change what to type)
function G.sky.hint(id, ask)
  local c = G.sky.c
  if ask then
    say(id, (c.day and c.night) and "Vote for the time of day: /vote day or /vote night."
      or c.night and "Vote for the time of day: /vote night." or "Vote for the time of day: /vote day.")
  else
    say(id, (c.day and c.night) and "Type /vote day or /vote night to ask everyone."
      or c.night and "Type /vote night to ask everyone." or "Type /vote day to ask everyone.")
  end
end

function G.sky.notAllowed(id, word)
  say(id, word == "day" and "Day isn't allowed on this server." or "Night isn't allowed on this server.")
end

function G.sky.yesCmd(id, name, t)
  local s = G.sky
  if G.isGuest(id) then say(id, "Guests can't vote - log in with your BeamMP account.") return 1 end
  local lname = name:lower()
  if s.vote.yes[lname] then say(id, "You already voted.") return 1 end
  s.vote.yes[lname] = true
  local n, needed = G.sky.count(), G.sky.needed()
  if n < needed then say(-1, U.clean(name, "") .. " agreed (" .. n .. "/" .. needed .. ").") end
  G.sky.check(t)
  return 1
end

function G.sky.voteCmd(id, name, word, t)
  local s, c = G.sky, G.sky.c
  local lname = name:lower()
  if not c.votes then say(id, "Day and night votes are turned off on this server.") return 1 end
  if c[word] ~= true then G.sky.notAllowed(id, word) return 1 end
  if G.isGuest(id) then say(id, "Guests can't vote - log in with your BeamMP account.") return 1 end
  if s.vote and s.vote.choice == word then return G.sky.yesCmd(id, name, t) end
  if s.vote then say(id, "A vote for " .. s.vote.choice .. " is running - type /yes to agree or wait for it to end.") return 1 end
  if G.sky.want(t) == word then
    say(id, word == "day" and "It's already day." or "It's already night.") return 1
  end
  if vk then say(id, "A vote kick is running - try again after it ends.") return 1 end
  local busy = G.busyWith()
  if busy then say(id, busy .. " is on - vote for day or night after it ends.") return 1 end
  local wait = c.cooldown * 60 - (t - s.lastPass)
  if wait > 0 and t >= s.lastPass then
    say(id, "The time of day was changed recently - you can vote again in " .. math.ceil(wait / 60) .. " min.") return 1
  end
  if t - s.lastFail < 60 and t >= s.lastFail then say(id, "A vote just ended - try again in a minute.") return 1 end
  local f = s.failedBy[lname]
  if f and t - f < 120 and t >= f then
    say(id, "Your last vote failed - you can start another in " .. math.ceil((120 - (t - f)) / 60) .. " min.") return 1
  end
  if G.sky.voters() < c.min then say(id, "Day and night votes need at least " .. c.min .. " players online.") return 1 end
  s.vote = { choice = word, yes = { [lname] = true }, by = lname, ends = t + G.SKY_VOTE_SECONDS }
  say(-1, U.clean(name, "") .. " wants " .. word .. ". Type /yes to agree - " .. G.sky.needed() ..
    " votes needed within 60 seconds.")
  G.sky.check(t)
  return 1
end

-- /sky: everyone may ask what's on; admins (when the owner allows it) set it without a vote
function G.sky.adminCmd(id, name, arg, t)
  local s, c = G.sky, G.sky.c
  local a = trim(arg):lower()
  if a == "" then
    local w, act = G.sky.want(t), s.active
    if w and act and act.choice == w and act.untilT > 0 then
      local n = math.max(1, math.ceil((act.untilT - t) / 60))
      if act.by == "vote" then say(id, "Now: " .. w .. ", set by a vote - back to normal in " .. n .. " min.")
      else say(id, "Now: " .. w .. ", set by an admin - back to normal in " .. n .. " min.") end
    elseif w and act and act.choice == w then say(id, "Now: " .. w .. " until the server restarts.")
    elseif w then say(id, "Now: always " .. w .. " on this server.")
    else say(id, "Now: the map's normal time of day.") end
    if c.votes and (c.day or c.night) then G.sky.hint(id, false) end
    return 1
  end
  if not c.admin or not isAdmin(name:lower()) then
    if c.votes and (c.day or c.night) then
      say(id, c.night and "Only admins can set the time of day. Type /vote night to ask everyone."
        or "Only admins can set the time of day. Type /vote day to ask everyone.")
    else
      say(id, "Only admins can set the time of day.")
    end
    return 1
  end
  if a ~= "normal" and not G.SKY_WORDS[a] then say(id, "Use: /sky day, /sky night or /sky normal") return 1 end
  if a ~= "normal" and c[a] ~= true then G.sky.notAllowed(id, a) return 1 end
  if math.abs(t - s.adminAt) < 5 then say(id, "Wait a few seconds.") return 1 end
  s.adminAt, s.vote = t, nil              -- a running vote is over, without a "failed" line
  if a == "normal" then
    s.active = nil
    event("sky", ',"set":"normal","by":"admin"')
    say(-1, "An admin set the time of day back to normal.")
  else
    local untilT = c.minutes > 0 and t + c.minutes * 60 or 0
    s.active = { choice = a, untilT = untilT, by = "admin" }
    event("sky", ',"set":"' .. a .. '","by":"admin","until":' .. untilT)
    say(-1, "An admin set it to " .. a .. ".")
  end
  G.sky.push(t)
  return 1
end

-- a chat line: a number when answered here, "map" for /vote alone with the map vote on (the older layer lists
-- the maps, then the hint follows), nil for everything else (the older layers, unchanged)
function G.sky.chat(id, name, message)
  local t = os.time()
  local c = G.sky.read(t)
  if not c.on then return nil end
  local cmd, arg = tostring(message or ""):match("^%s*/(%a+)%s*(.-)%s*$")
  if not cmd then return nil end
  cmd = cmd:lower()
  name = tostring(name or "")
  if cmd == "yes" then
    if G.sky.vote and not vk then return G.sky.yesCmd(id, name, t) end
    return nil
  end
  if cmd == "vote" then
    local word = arg:lower()
    if G.SKY_WORDS[word] then return G.sky.voteCmd(id, name, word, t) end
    if arg == "" and c.votes and (c.day or c.night) then
      if readVote() then return "map" end
      G.sky.hint(id, true)
      return 1
    end
    return nil
  end
  if cmd == "sky" then return G.sky.adminCmd(id, name, arg, t) end
  return nil
end

function G.sky.tick(t)
  local s = G.sky
  local c = G.sky.read(t)
  if not c.on then
    s.vote, s.active = nil, nil             -- off: nothing is said or logged; the screens get "normal" once
    G.sky.push(t)
    return
  end
  if s.vote and vk then
    s.vote = nil
    say(-1, "The day and night vote was stopped - a vote kick started.")
  elseif s.vote then
    G.sky.check(t)
  end
  G.sky.expire(t)
  G.sky.push(t)
end

-- a player whose helper mod just loaded gets what's on now (never "normal": nothing to put back)
function G.sky.hello(id)
  local s = G.sky
  if type(id) ~= "number" or not MP.GetPlayerName(id) then return end
  if not s.c.on or not s.sent or type(MP.TriggerClientEvent) ~= "function" then return end
  local t = os.time()
  if math.abs(t - (s.helloAt[id] or -1e9)) < 5 then return end
  s.helloAt[id] = t
  MP.TriggerClientEvent(id, "esSky", s.sent)
end

function G.sky.left(id)
  local s = G.sky
  s.helloAt[id] = nil
  if s.vote then
    local n = MP.GetPlayerName(id)
    if n then s.vote.yes[tostring(n):lower()] = nil end
  end
end

function G.sky.sug(id, out)
  local c = G.sky.read(os.time())
  if not c.on then return end
  local function add(cm, a, d) out[#out + 1] = { c = cm, a = a, d = d } end
  if c.votes and (c.day or c.night) then
    local have
    for _, x in ipairs(out) do if x.c == "vote" then have = x end end
    if have then have.a = "number, map, day or night" else add("vote", "day or night", "Vote for day or night") end
  end
  if c.admin and isAdmin(G.pname(id):lower()) then add("sky", "day, night or normal", "Admin: set the time of day")
  else add("sky", "", "See the time of day setting") end
end

G.prev.skyChat = esOnChat
function esOnChat(id, name, message)
  local ok, r = pcall(G.sky.chat, id, name, message)
  if not ok then G.sky.oops(r) return G.prev.skyChat(id, name, message) end
  if r == "map" then
    r = G.prev.skyChat(id, name, message)
    local ok2, err = pcall(G.sky.hint, id, true)
    if not ok2 then G.sky.oops(err) end
    return r
  end
  if r ~= nil then return r end
  return G.prev.skyChat(id, name, message)
end

G.prev.skyTick = esModTick
function esModTick()
  G.prev.skyTick()
  local ok, err = pcall(G.sky.tick, os.time())
  if not ok then G.sky.oops(err) end
end

G.prev.skyHello = esToolsHello
function esToolsHello(id)
  G.prev.skyHello(id)
  local ok, err = pcall(G.sky.hello, id)
  if not ok then G.sky.oops(err) end
end

G.prev.skyLeft = esMsgLeft
function esMsgLeft(id)
  local ok, err = pcall(G.sky.left, id)       -- before the older layers: the player's name is still known
  if not ok then G.sky.oops(err) end
  G.prev.skyLeft(id)
end

G.prev.skySug = sug.list
function sug.list(id)
  local out = G.prev.skySug(id)
  local ok, err = pcall(G.sky.sug, id, out)
  if not ok then G.sky.oops(err) end
  return out
end

-- ------------------------------------------------------------------ AFK kick
-- Dashboard: Config -> AFK kick. A player whose cars didn't move 5 m and who didn't chat for "minutes" gets a warning,
-- then is dropped (not banned), only while the server is full unless when=always. Admins, people with a reserved
-- place (reserved=on) and players in a game or delivery job are never dropped. Off (no file): nothing happens.
G.afk = { c = { on = false, minutes = 10, when = "full", reserved = true }, at = -100, sampT = 0,
          p = {},        -- pid -> { at = last time active, warnAt = time of the warning or nil, dropT = last drop try,
                         --          gone = true once the event/public line for this stretch was written }
          anc = {},      -- "pid:vid" -> { x, y, z } where the car stood when it last counted as moving
          boot = false,  -- the players online when the feature came on have their clocks
          lastDrop = -1000,  -- the last first-try drop on this server (one every GAP seconds)
          noLive = false, failed = false, MOVE = 5, LOOK = 5, GAP = 30, STALE = 300 }

-- afk.txt: on=on|off, minutes=3..60 (anything else there = off), when=full|always (anything else = full),
-- reserved=on|off (anything else = on). Read again at most every 10 seconds.
function G.afk.read(t)
  local a = G.afk
  if math.abs(t - a.at) < 10 then return end
  a.at = t
  local text = lap.capped(DIR .. "afk.txt", lap.CAP.cfg)
  local c, bad = { on = false, minutes = 10, when = "full", reserved = true }, false
  for line in (text or ""):gmatch("[^\n]+") do
    local k, v = trim(line):match("^(%a+)=(.*)$")
    if k == "on" then c.on = v == "on"
    elseif k == "minutes" then
      local m = v:match("^%d%d?$") and tonumber(v)
      if m and m >= 3 and m <= 60 then c.minutes = m else bad = true end
    elseif k == "when" then c.when = v == "always" and "always" or "full"
    elseif k == "reserved" then c.reserved = v ~= "off"
    end
  end
  if bad then c.on = false end
  a.c = c
  if not c.on then a.p, a.anc, a.boot = {}, {}, false end
end

-- the player moved a car or chatted: a fresh clock, and a warned player hears they stay
function G.afk.active(pid, now)
  local p = G.afk.p[pid]
  if not p then return end
  p.at, p.gone = now, nil
  if p.warnAt then
    p.warnAt = nil
    say(pid, "Welcome back - you stay on the server.")
  end
end

-- never away: in-game admins and people with a reserved place (accounts only), players in a game or a delivery job,
-- and a player whose cars strict server rules refuse while the rules reminders still run for them (the clock starts
-- after /accept, or after the last reminder, so someone who never agrees can't hold a place for ever)
function G.afk.exempt(pid, lname)
  local a = G.afk
  if not G.isGuest(pid) and (isAdmin(lname) or (a.c.reserved and G.res.names[lname])) then return true end
  if G.inGame(pid) or G.job.run[pid] then return true end
  local ok, held = pcall(function() return G.rules.due[pid] ~= nil and G.rules.blocked(pid) end)
  return (ok and held) and true or false
end

-- true = drops may happen now, false = not full, nil = can't tell (no live player limit): do nothing
function G.afk.full()
  local a = G.afk
  if a.c.when == "always" then return true end
  local max = G.reserveMax()
  if max < 1 then
    if not a.noLive then a.noLive = true; event("afkoff", ',"why":"nolimit"') end
    return nil
  end
  local n = MP.GetPlayerCount()
  n = (type(n) == "number" and n >= 0 and n < 1e6) and math.floor(n) or 0
  return math.max(0, n - esRpBgN()) >= max - G.rp.bgSlot()   -- without the roleplay traffic game and its place
end

function G.afk.drop(pid, now)
  local a = G.afk
  local p = a.p[pid]
  p.dropT = now
  local name = G.pname(pid)
  local mins = math.max(1, math.floor((now - p.at) / 60))
  if not p.gone then                         -- the first try in this away stretch: the line for the dashboard and everyone
    p.gone, a.lastDrop = true, now
    event("afkkick", string.format(',"name":"%s","mins":%d,"when":"%s"', jsonEscape(name), mins, a.c.when))
    say(-1, string.format("%s was away for %d minutes and left the server.", name, mins))
  end
  MP.DropPlayer(pid, string.format("You were away for %d minutes, so you left the server. This is not a ban - you can join again right away.", mins))
end

function G.afk.look(now)
  local a = G.afk
  readMod(now)
  if a.c.reserved then G.readReserved(now) end
  if not a.boot then
    for pid in pairs(players()) do a.p[pid] = a.p[pid] or { at = now } end
    a.boot = true
  end
  -- movement: one anchor per car; 5 m away from it = the player is there
  local anc = {}
  for _, c in ipairs(G.cars) do
    if a.p[c.pid] then
      local o = a.anc[c.key]
      if o and G.dist(o, c) >= a.MOVE then G.afk.active(c.pid, now); o = nil end
      anc[c.key] = o or { x = c.x, y = c.y, z = c.z }
    end
  end
  a.anc = anc
  if now < a.lastDrop then a.lastDrop = now end            -- the clock went back
  local full = G.afk.full()
  if full == nil then return end
  local limit, worst, wpid = a.c.minutes * 60, -1, nil
  for pid, p in pairs(a.p) do
    local name = G.pname(pid)
    if name == "" then a.p[pid] = nil                        -- gone without a leave event
    else
      if now < p.at then p.at = now end                      -- the clock went back: a fresh clock, and
      if p.warnAt and now < p.warnAt then p.warnAt, p.gone = nil, nil end -- a warning "from the future" counts as none
      if p.dropT and now < p.dropT then p.dropT = now end
      if G.afk.exempt(pid, name:lower()) then p.at, p.warnAt, p.gone = now, nil, nil
      elseif full then
        local idle = now - p.at
        if idle >= limit - 60 and not p.gone and (not p.warnAt or now - p.warnAt > a.STALE) then
          p.warnAt = now                                     -- a new or a stale warning: warn (again) first
          local m = math.max(1, math.floor(idle / 60))
          if a.c.when == "full" then
            say(pid, string.format("You have been away for %d minutes and the server is full. Move your car or type in chat, or you leave the server in 1 minute.", m))
          else
            say(pid, string.format("You have been away for %d minutes. Move your car or type in chat, or you leave the server in 1 minute.", m))
          end
        elseif idle >= limit and p.warnAt and now - p.warnAt >= 60 and now - (p.dropT or -1000) >= 60
               and idle > worst then
          worst, wpid = idle, pid
        end
      end
    end
  end
  if wpid and (a.p[wpid].gone or now - a.lastDrop >= a.GAP) then G.afk.drop(wpid, now) end
end

G.prev.afkTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end            -- sent by a player, not by the server's timer
  local a, now = G.afk, os.time()
  local ok, err = pcall(G.afk.read, now)
  local look = ok and a.c.on and math.abs(now - a.sampT) >= a.LOOK
  if look then a.sampT, G.needCars = now, true end
  local cars = G.cars
  G.tickInside("afk", G.prev.afkTick, fromPlayer)
  if look and G.cars == cars then look = false end    -- no fresh look at the cars (an error before it): no look now
  if look then ok, err = pcall(G.afk.look, now) end
  if not ok and not a.failed then a.failed = true; print("EasyServerStats: AFK kick failed: " .. tostring(err)) end
end

G.prev.afkChat = esOnChat
function esOnChat(id, name, message)
  if G.afk.c.on and G.afk.p[id] then G.afk.active(id, os.time()) end
  return G.prev.afkChat(id, name, message)
end

G.prev.afkJoined = esOnJoined
function esOnJoined(id)
  G.prev.afkJoined(id)
  if G.afk.c.on then G.afk.p[id] = { at = os.time() } end
end
G.afkJoined = esOnJoined                           -- for the test, like G.reserveJoined

G.prev.afkLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.afkLeft(id)
  G.afk.p[id] = nil                                -- anchors of its cars go at the next look (rebuilt from G.cars)
end

-- ------------------------------------------------------------------ high-ping kick (1.27.0)
-- Dashboard: Config -> High-ping kick. The ping is the one each car's position packet carries (the player's own
-- launcher ping plus one frame, in seconds; the number BeamMP's own player list shows). Every 5 seconds each player
-- with a MOVING car (over 1 m/s) that sent a fresh packet gives one sample: the lowest ping of those cars (a standing
-- or tabbed-out game can run so slowly that its frame time alone looks like lag). A warning (and after the last
-- warning the drop, not a ban) needs a whole window of "secs" seconds of samples (all from the last 2 x secs) with at
-- least 80% of them high; the window then starts empty again. BeamMP sends no ping above 800 ms (the launcher
-- then gives a small number), so the limit stops at 700. Never judged: players without a car, the first 120 seconds after joining,
-- in-game admins and reserved places (reserved=on), the roleplay traffic game and AI cars. Paused (window emptied)
-- in a game, a delivery job or a police stop. When most players lag at once (3 or more), nobody is judged: that is
-- the server's own line. At most one drop every 30 seconds. Off (no file, on=off, a bad value): nothing happens.
G.ping = { c = { on = false, limit = 300, secs = 60, warns = 2, reserved = true }, at = -100, sampT = 0,
           p = {},           -- pid -> { join = time, win = { { t =, ms = } }, tim = { vid -> car clock },
                             --          warns = warnings given, gone = true once the pingkick event was written }
           boot = false,     -- the players online when the feature came on have their start time
           lastDrop = -1000, -- the last first-try drop on this server (one every GAP seconds)
           offAt = -1000,    -- the last "pingoff" event (one every 10 minutes)
           lastLook = -1000, -- the last look: a gap of over a minute (clock jump, server freeze) starts every wait again
           failed = false, LOOK = 5, GAP = 30, GRACE = 120 }

-- ping.txt: on=on|off, limit=150..700 (701..9999 is read as 700), secs=30..300, warns=1..3 (a number out of range or
-- not a whole number = off),
-- reserved=on|off (anything else = on). A missing line keeps its default. Read again at most every 10 seconds.
function G.ping.read(t)
  local P = G.ping
  if math.abs(t - P.at) < 10 then return end
  P.at = t
  local text = lap.capped(DIR .. "ping.txt", lap.CAP.cfg)
  local c, bad = { on = false, limit = 300, secs = 60, warns = 2, reserved = true }, false
  local RANGE = { limit = { 150, 700 }, secs = { 30, 300 }, warns = { 1, 3 } }
  for line in (text or ""):gmatch("[^\n]+") do
    local k, v = trim(line):match("^(%a+)=(.*)$")
    if k == "on" then c.on = v == "on"
    elseif RANGE[k] then
      local m = v:match("^[1-9]%d?%d?%d?$") and tonumber(v)
      -- BeamMP reports no ping above 800 ms, so the limit stops at 700; a higher one (from a 1.27 test build) is 700
      if k == "limit" and m and m > 700 then m = 700 end
      if m and m >= RANGE[k][1] and m <= RANGE[k][2] then c[k] = m else bad = true end
    elseif k == "reserved" then c.reserved = v ~= "off"
    end
  end
  if bad then c.on = false end
  P.c = c
  if not c.on then P.p, P.boot = {}, false end
end

function G.ping.new(now) return { join = now, win = {}, tim = {}, warns = 0 } end

-- never judged: in-game admins and people with a reserved place (accounts only), and the roleplay traffic game
function G.ping.exempt(pid, lname)
  if not G.isGuest(pid) and (isAdmin(lname) or (G.ping.c.reserved and G.res.names[lname])) then return true end
  local ok, bg = pcall(G.rp.isBg, pid)
  return (ok and bg) and true or false
end

-- paused: a race, cops and robbers, a party game, a delivery job, a roleplay police stop (leaving during a stop
-- would make the driver wanted)
function G.ping.paused(pid)
  if G.inGame(pid) or G.job.run[pid] then return true end
  local ok, stop = pcall(G.rp.inStop, pid)
  return (ok and stop) and true or false
end

function G.ping.drop(pid, now)
  local P = G.ping
  local p = P.p[pid]
  local name = G.pname(pid)
  if not p.gone then                         -- the first try: the line for the dashboard (nobody else is told)
    p.gone, P.lastDrop = true, now
    event("pingkick", string.format(',"name":"%s","ms":%d,"limit":%d', jsonEscape(name), p.ms or 0, P.c.limit))
  end
  p.win = {}
  i18n.read(now)
  MP.DropPlayer(pid, i18n.tr(string.format("Your ping was over %d ms for too long, so you left the server. This is not a ban - you can join again any time.", P.c.limit), 0))
end

function G.ping.look(now)
  local P = G.ping
  local c = P.c
  readMod(now)
  if c.reserved then G.readReserved(now) end
  if not P.boot then
    for pid in pairs(players()) do P.p[pid] = P.p[pid] or G.ping.new(now) end
    P.boot = true
  end
  -- the clock jumped (either way) or the server stood still for over a minute: everyone waits 120 s again, so a
  -- jump never cuts the wait after joining short and the pings right after a freeze never count
  if math.abs(now - P.lastLook) > 60 then
    for _, p in pairs(P.p) do p.join = now end
  end
  P.lastLook = now
  if now < P.lastDrop then P.lastDrop = now end            -- the clock went back
  if now < P.offAt then P.offAt = now end
  -- the fresh samples: per player the lowest ping of the cars whose own clock changed since the last look (low, for
  -- the lag guard: standing cars too), and the lowest of those that are also moving (mlow: the only ones judged)
  local low, mlow, seen = {}, {}, {}
  for _, car in ipairs(G.cars) do
    local p = P.p[car.pid]
    if p and not esRpAI(car.pid, car.vid) then
      seen[car.pid] = seen[car.pid] or {}
      seen[car.pid][car.vid] = car.tim
      local old = p.tim[car.vid]
      if old ~= nil and old ~= car.tim and car.ping then
        if low[car.pid] == nil or car.ping < low[car.pid] then low[car.pid] = car.ping end
        if car.moving and (mlow[car.pid] == nil or car.ping < mlow[car.pid]) then mlow[car.pid] = car.ping end
      end
    end
  end
  local judge, n, over = {}, 0, 0
  for pid, p in pairs(P.p) do
    p.tim = seen[pid] or {}                                  -- a car that is gone is forgotten
    local name = G.pname(pid)
    if name == "" then P.p[pid] = nil                        -- gone without a leave event
    else
      if now < p.join then p.join = now end                  -- the clock went back: a fresh wait
      local bg = false
      if G.ping.exempt(pid, name:lower()) then
        p.win = {}
        local ok, isBg = pcall(G.rp.isBg, pid)
        bg = ok and isBg
      elseif G.ping.paused(pid) then p.win = {}
      elseif now - p.join >= P.GRACE and mlow[pid] then judge[#judge + 1] = pid   -- only a look with a moving sample
      end
      -- the lag guard counts every real player with a fresh sample (admins and new players too)
      if low[pid] and not bg then
        n = n + 1
        if low[pid] > c.limit then over = over + 1 end
      end
    end
  end
  -- most players lag at once: the server's own line. No samples, every window emptied, nobody judged.
  if n >= 3 and over * 2 > n then
    for _, p in pairs(P.p) do p.win = {} end
    if now - P.offAt >= 600 then P.offAt = now; event("pingoff", ',"why":"server"') end
    return
  end
  local size = math.ceil(c.secs / P.LOOK)
  local worst, wpid = -1, nil
  for _, pid in ipairs(judge) do
    local p = P.p[pid]
    local win = {}
    for _, s in ipairs(p.win) do
      if s.t <= now and now - s.t <= 2 * c.secs then win[#win + 1] = s end   -- too old, or "from the future": out
    end
    -- only moving samples go in (a standing car, no car or no fresh packet adds nothing), and none older than
    -- 2 x secs: a whole window is "secs" seconds of driving within at most twice that time, so a player who drives
    -- less than half the time is never judged, and a stop at a red light only makes the window a little longer
    win[#win + 1] = { t = now, ms = mlow[pid] }
    while #win > size do table.remove(win, 1) end
    p.win = win
    if #win >= size then
      local high, good, sum = 0, 0, 0
      for _, s in ipairs(win) do
        sum = sum + s.ms
        if s.ms > c.limit then high = high + 1 else good = good + 1 end   -- against today's limit
      end
      local ms = math.floor(sum / #win + 0.5)
      if high * 5 >= #win * 4 then                           -- 80% or more of a whole window of samples over the limit
        if p.warns < c.warns then
          p.warns, p.win = p.warns + 1, {}
          if p.warns < c.warns then
            say(pid, string.format("Your ping is high (about %d ms, the limit here is %d ms). If it stays this high, you leave the server soon. Pausing downloads or streams can help.", ms, c.limit))
          else
            say(pid, string.format("Last warning: your ping is still about %d ms (the limit here is %d ms). If it stays this high, you leave the server in about %d seconds.", ms, c.limit, c.secs))
          end
        elseif ms > worst and (p.gone or now - P.lastDrop >= P.GAP) then
          worst, wpid, p.ms = ms, pid, ms
        end
      elseif good * 5 >= #win * 4 and (p.warns > 0 or p.gone) then   -- 80% of the samples under it: fine again
        local said = p.warns > 0
        p.warns, p.gone = 0, nil
        if said then say(pid, "Your ping is fine again - you stay on the server.") end
      end
    end
  end
  if wpid then G.ping.drop(wpid, now) end
end

G.prev.pingTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end            -- sent by a player, not by the server's timer
  local P, now = G.ping, os.time()
  local ok, err = pcall(G.ping.read, now)
  local look = ok and P.c.on and math.abs(now - P.sampT) >= P.LOOK
  if look then P.sampT, G.needCars = now, true end
  local cars = G.cars
  G.tickInside("ping", G.prev.pingTick, fromPlayer)
  if look and G.cars == cars then look = false end    -- no fresh look at the cars (an error before it): no look now
  if look then ok, err = pcall(G.ping.look, now) end
  if not ok and not P.failed then P.failed = true; print("EasyServerStats: high-ping kick failed: " .. tostring(err)) end
end

G.prev.pingJoined = esOnJoined
function esOnJoined(id)
  G.prev.pingJoined(id)
  if G.ping.c.on then G.ping.p[id] = G.ping.new(os.time()) end   -- the 120 seconds start now
end
G.pingJoined = esOnJoined                          -- for the test, like G.afkJoined

G.prev.pingLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.pingLeft(id)
  G.ping.p[id] = nil
end

-- ------------------------------------------------------------------ roleplay (1.25.0)
-- Off until the owner switches it on (dashboard: Games -> Roleplay). Players on the police list (and admins) go on
-- duty with /duty; admins make speed zones with /zone new where their car is. The server is the judge: it clocks
-- speed in the zones (G.trapSpeed: the game's speed capped by what the car really moved, over the limit plus the
-- grace on two looks in a row), counts resets an hour (a reset, a spawn or an edit, /repair and /tp once each, and a
-- position jump while wanted), raises a wanted level and takes fines out of credits (G.eco.charge: never below 0,
-- at most fine_hour an hour; credits off or a guest: a warning). Wanted levels, duty and counts are kept in memory
-- only, by lower-case name, for 30 minutes after a leave. Players in a race, a game or a delivery job are paused
-- from roleplay; players who still have to pass the bot check or agree to strict server rules are left out too.
-- Guests never go on duty and never pay, but the rules still apply to them as warnings.
--   roleplay.txt  written by the dashboard: on=, duty=list|anyone, cop=, copd= (names), the numbers below, the
--                 words ram=, ai=, ai_ghost=, ticket_free=, ai_police=, zone=<id TAB name TAB map TAB x TAB y TAB z
--                 TAB radius TAB limit TAB on|off> (made on the dashboard), over=<id TAB name TAB limit TAB on|off> and
--                 del=<id> (the owner's changes to zones made in the game)
--   rpzones.tsv   written here only (/zone new, /zone delete, an applied del=): #v, then z TAB id, name, map, x, y,
--                 z, radius, limit, made (unix), made by, then #end. Not there until the first /zone new. Damaged
--                 (no #end, too big, too many rows): every speed zone pauses until it is fixed.
-- On-duty police pull drivers over (/pullover or /po, then /ticket credits or /release) and arrest wanted drivers
-- (close and slow for a few seconds, as in cops and robbers); the panel on screen (esHud "rp") and the COP and
-- WANTED tags come from here too; an arrest tells the driver's helper mod to hold the car (esRpFz).
-- Off (no file, on=off): /duty, /pullover, /po, /ticket, /release, /zone, /zones and /rp are passed on untouched,
-- nothing but roleplay.txt is read (every 10 seconds) and nothing is written; a helper mod that says hello gets
-- esRp with all zeros once.
-- Crash reports (G.rp.ram), AI traffic (G.rp.ai, experimental, ai=on: see "AI traffic" below) and AI patrol
-- (experimental, ai_police=nocops: see "AI patrol" below) hang on the seams here; the background game's start and stop
-- are on the dashboard. Nothing in this section is a top-level local (Lua's limit).
G.F.rpcfg, G.F.rpzones = DIR .. "roleplay.txt", DIR .. "rpzones.tsv"
G.rp = { c = { on = false, file = false }, cfgAt = -1000, ready = false, paused = false,
         duty = {}, want = {}, stop = {}, resets = {}, fines = {}, owe = {}, ram = {}, gone = {},
         ai = { share = {}, win = {}, pend = {}, mark = {}, hosts = 0, calmT = 0 }, zones = {}, here = {},
         stamp = {}, said = {}, upAt = {}, sent = {} }

-- the tables with many entries are built here, inside a function (the main chunk is near Lua's register limit)
function G.rp.init()
  local R = G.rp
  -- key = { default, lowest, highest }; limit_all (0 or 30..250) and resets_block (0 or 4..20) are read apart
  R.KEYS = { cops_max = { 0, 0, 50 }, grace = { 10, 0, 40 }, fine_speed = { 20, 0, 1000 }, fine_per10 = { 10, 0, 500 },
             wanted_over = { 40, 10, 150 }, wanted_mins = { 5, 1, 60 }, stop_radius = { 80, 20, 300 },
             stop_secs = { 20, 5, 60 }, catch = { 10, 4, 30 }, hold = { 3, 1, 10 }, jail = { 10, 0, 30 },
             fine_arrest = { 50, 0, 1000 }, ticket_max = { 50, 0, 1000 }, cop_reward = { 20, 0, 200 },
             fine_hour = { 300, 0, 10000 }, resets_free = { 3, 0, 30 }, reset_cost = { 25, 0, 1000 },
             fine_ram = { 50, 0, 1000 }, ai_each = { 1, 1, 3 }, ai_total = { 6, 1, 12 }, own_cars = { 2, 1, 5 },
             maxcars_was = { 0, 0, 50 }, maxplayers_was = { 0, 0, 1000 } }
  -- AI traffic (experimental): the models the game's simplified traffic cars have, as the server reads them (U.car).
  -- Only these can ever be AI cars: a player's own car or trailer spawned while the AI window is open stays their own.
  R.AIMOD = { simple_traffic = true }
  -- AI patrol (experimental, ai_police=nocops, "each" mode only): the one police car a host's game adds is always the
  -- game's own plain patrol car, model fullsize with config "police" (the helper mod spawns only this one). A police
  -- car counts as AI only as exactly this model and config, named in the spawn - no fast or special police car, so a
  -- player who spawns this car by hand in the AI window gains nothing worth having (and it goes as "late").
  R.POLMOD, R.POLCFG = { fullsize = true }, { ["fullsize/police"] = true }
  -- the game police's offence words (esRpUp "pur" kind "off"; only logged)
  R.OFFENCE = { speeding = true, racing = true, hitPolice = true, hitTraffic = true, reckless = true, wrongWay = true,
                intersection = true }
  -- lower-case name -> the last AI police arrest (at most one in 2 minutes), the last "got away" line (and, under
  -- name .. TAB .. "off", the last offence log line)
  R.aiArr, R.evAt = {}, {}
  R.MAX = { cfg = 65536, zbytes = 256 * 1024, perMap = 100, game = 500, dash = 300, over = 500, del = 500, names = 200,
            keep = 1000, resets = 50, list = 20 }
  -- pid -> when: on duty since (duty), last /duty switch, helper mod hello; pid -> first car seen, no car since,
  -- a /repair or /tp waiting for its reset; "pid:vid" -> last reset/spawn/edit, last jump counted, last look over
  -- the limit; lower-case name -> ticket stamps, wanted-for-speed stamp, last offence, keys blocked, cap told
  R.dutyAt, R.hello, R.seen, R.noneAt, R.rep, R.resetAt, R.jumpAt, R.look = {}, {}, {}, {}, {}, {}, {}, {}
  R.tkt, R.wsAt, R.offAt, R.blk, R.capAt, R.zgame = {}, {}, {}, {}, {}, {}
  R.zbad, R.failed, R.secT, R.pruneT = false, false, -1000, -1000
  -- police stops and arrests: suspect pid -> the officer holding them for an arrest { cop, since (car clock) } and
  -- the arrest freeze { at, till }; pid -> when the driver fled (the panel says so for 10 s), the officer's last
  -- /pullover; "officer<TAB>driver" (lower-case names) -> stop times this hour, the end of the last released or
  -- ticketed stop, the last arrest reward; officer's lower-case name -> times of tickets with credits this hour
  R.hold, R.jail, R.fledAt, R.poAt, R.pairs, R.pairT, R.paid, R.tix = {}, {}, {}, {}, {}, {}, {}, {}
  -- ramming (experimental, ram=on): "pid:vid|pid:vid" -> a crash report waiting 3 s for the other game's report;
  -- "pid:vid|pid:vid" (sorted) -> when that pair was last judged; the last 8 s of looks at the cars (positions and
  -- speeds); pid -> the last "too many esRpUp" log line
  R.hits, R.hitDone, R.hist, R.upLog = {}, {}, {}, {}
  R.drive = {}                                   -- pid -> the vid of the car they drive (G.rp.driveTick)
  R.dutySaid = {}                                -- lower-case name -> the last "is now on police duty" line
  R.cfgFail = 0                                  -- roleplay.txt reads in a row that failed with the file there
end
G.rp.init()

function G.rp.oops(err)
  if G.rp.failed then return end
  G.rp.failed = true
  print("EasyServerStats: roleplay failed: " .. tostring(err))
end

-- a zone id as both files keep it
function G.rp.okId(id) return type(id) == "string" and #id >= 6 and #id <= 16 and id:match("^[0-9a-z]+$") ~= nil end

-- one zone from the columns of a file, or nil when anything is wrong with it. Radius 20-300 m, limit 20-250 km/h
-- (clamped); the id, name, map and position as delivery places check them.
function G.rp.parseZone(id, name, map, x, y, z, r, lim)
  local pl = G.job.parse(id, name, map, tostring(x or "") .. "," .. tostring(y or "") .. "," .. tostring(z or ""))
  r, lim = G.chal.int(r, 20, 300), G.chal.int(lim, 20, 250)
  if not pl or not r or not lim then return nil end
  pl.r, pl.lim = r, lim
  return pl
end

-- roleplay.txt at most every 10 seconds; while on, rpzones.tsv with it
function G.rp.readCfg(now)
  local R = G.rp
  if math.abs(now - R.cfgAt) < 10 then return end
  R.cfgAt = now
  local c = { on = false, file = false, duty = "list", cop = {}, copd = {}, ram = false, ai = false, ai_ghost = false,
              ticket_free = false, ai_police = "off", limit_all = 0, resets_block = 0, zone = {}, over = {}, del = {},
              ai_mode = "host", hosts = {}, bg_name = "", host_fallback = "none" }
  for k, d in pairs(R.KEYS) do c[k] = d[1] end
  local f, _, code = U.open(G.F.rpcfg)
  -- a file that is there but can't be opened right now (a virus scanner's or a backup's lock): the last settings
  -- stay for up to 3 reads in a row, so a moment's lock never switches roleplay off and wipes every wanted level
  -- (only a file that says on=off, or no file - "No such file", 2 - does that at once)
  if not f and code ~= 2 and R.c.on and R.cfgFail < 3 then
    R.cfgFail = R.cfgFail + 1
    return
  end
  R.cfgFail = 0
  if f then
    c.file = true
    local text = f:read(R.MAX.cfg) or ""
    f:close()
    if #text >= R.MAX.cfg then text = text:match("^(.*)\n[^\n]*$") or "" end   -- cut off: the last line may be half a line
    local n, seen, hseen, bgline = { cop = 0, copd = 0, zone = 0, over = 0, del = 0 }, {}, {}, false
    for line in text:gmatch("[^\r\n]+") do
      local k, v = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
      if k == "on" then c.on = v:lower() == "on"
      elseif k == "duty" then c.duty = v:lower() == "anyone" and "anyone" or "list"
      elseif k == "ram" or k == "ai" or k == "ai_ghost" or k == "ticket_free" then c[k] = v:lower() == "on"
      elseif k == "ai_police" then c.ai_police = v:lower() == "nocops" and "nocops" or "off"
      elseif k == "ai_mode" then c.ai_mode = v:lower() == "each" and "each" or "host"
      elseif k == "host_fallback" then c.host_fallback = v:lower() == "each" and "each" or "none"
      elseif k == "host" then                   -- (at most 4, in the file's order: the first one online drives)
        local nm = G.eco.name(v)
        if nm and #nm <= 32 and #c.hosts < 4 and not hseen[nm:lower()] then
          hseen[nm:lower()] = true
          c.hosts[#c.hosts + 1] = nm:lower()
        end
      elseif k == "bg_name" then                -- only the first bg_name= line counts, also when its name is no good
        if not bgline then
          bgline = true
          local nm = G.eco.name(v)
          c.bg_name = (nm and #nm <= 32) and nm:lower() or ""
        end
      elseif k == "limit_all" then
        local x = G.chal.int(v, 0, 250) or 0
        c.limit_all = x > 0 and math.max(30, x) or 0
      elseif k == "resets_block" then
        local x = G.chal.int(v, 0, 20) or 0
        c.resets_block = x > 0 and math.max(4, x) or 0
      elseif R.KEYS[k] then
        local d = R.KEYS[k]
        c[k] = G.chal.int(v, d[2], d[3]) or d[1]
      elseif k == "cop" or k == "copd" then
        local nm = G.eco.name(v)
        if nm and #nm <= 32 and not c[k][nm:lower()] and n[k] < R.MAX.names then
          c[k][nm:lower()], n[k] = true, n[k] + 1
        end
      elseif k == "zone" then
        local p = G.eco.split(v)
        local z = R.parseZone(p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8])
        if z and not seen[z.id] and n.zone < R.MAX.dash then
          seen[z.id], n.zone = true, n.zone + 1
          z.on, z.src = (p[9] or ""):lower() ~= "off", "dash"     -- the 9th column: the card's Turn off
          c.zone[#c.zone + 1] = z
        end
      elseif k == "over" then
        local p = G.eco.split(v)
        if R.okId(p[1]) and not c.over[p[1]] and n.over < R.MAX.over then
          n.over = n.over + 1
          c.over[p[1]] = { name = G.job.cleanName(p[2]), lim = G.chal.int(p[3], 20, 250), on = (p[4] or ""):lower() ~= "off" }
        end
      elseif k == "del" then
        if R.okId(v) and not c.del[v] and n.del < R.MAX.del then c.del[v], n.del = true, n.del + 1 end
      end
    end
  end
  if c.bg_name ~= "" then                      -- a name on both lists is only the background game
    local keep = {}
    for _, l in ipairs(c.hosts) do if l ~= c.bg_name then keep[#keep + 1] = l end end
    c.hosts = keep
  end
  local was = R.c.on
  R.c = c
  if not c.on then
    if was then R.clear() end            -- switched off: stops end silently; duty, wanted levels and counts go
    R.zgame, R.zbad, R.zones = {}, false, {}
    return
  end
  R.loadZones()
  R.applyDel()
  R.build()
end

function G.rp.on()
  local R = G.rp
  R.readCfg(os.time())
  return R.c.on and true or false
end

-- everything in memory, when roleplay is switched off (the hellos stay: the helper mods then get all zeros)
function G.rp.clear()
  local R = G.rp
  R.duty, R.want, R.stop, R.resets, R.fines, R.owe, R.ram, R.gone = {}, {}, {}, {}, {}, {}, {}, {}
  R.ai = R.aiNew()
  R.dutyAt, R.seen, R.noneAt, R.rep, R.resetAt, R.jumpAt, R.look = {}, {}, {}, {}, {}, {}, {}
  R.tkt, R.wsAt, R.offAt, R.blk, R.capAt, R.stamp, R.said = {}, {}, {}, {}, {}, {}, {}
  R.hold, R.jail, R.fledAt, R.poAt, R.pairs, R.pairT, R.paid, R.tix, R.map = {}, {}, {}, {}, {}, {}, {}, {}, nil
  R.hits, R.hitDone, R.hist, R.upAt, R.upLog = {}, {}, {}, {}, {}
  R.aiArr, R.evAt, R.drive, R.dutySaid = {}, {}, {}, {}
end

-- rpzones.tsv into G.rp.zgame. Damaged: no zones at all (also the dashboard's), one rperror event per damaged spell.
function G.rp.loadZones()
  local R = G.rp
  local text = G.job.open(G.F.rpzones, R.MAX.zbytes)
  local rows, bad, n, per, seen = {}, text == nil, 0, {}, {}
  for line in (text or ""):gmatch("[^\r\n]+") do
    local p = G.eco.split(line)
    if p[1] == "z" then
      n = n + 1
      local z = R.parseZone(p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9])
      if z and not seen[z.id] then
        seen[z.id] = true
        per[z.map] = (per[z.map] or 0) + 1
        z.t, z.by, z.src = G.chal.int(p[10], 0, 1e11) or 0, G.job.cut(p[11], 60), "game"
        rows[#rows + 1] = z
      end
    end
  end
  if n > R.MAX.game then bad = true end
  for _, k in pairs(per) do if k > R.MAX.perMap then bad = true end end
  if bad and not R.zbad then
    event("rperror", ',"file":"rpzones.tsv"')
    print("EasyServerStats: rpzones.tsv is damaged - speed zones are paused until it is fixed or started again")
  end
  R.zbad, R.zgame = bad, bad and {} or rows
end

-- rpzones.tsv from these rows (sorted by id). True when written.
function G.rp.saveZones(rows)
  local out = { "#v\t1" }
  local list = {}
  for i, z in ipairs(rows) do list[i] = z end
  table.sort(list, function(a, b) return a.id < b.id end)
  for _, z in ipairs(list) do
    out[#out + 1] = string.format("z\t%s\t%s\t%s\t%.2f\t%.2f\t%.2f\t%d\t%d\t%d\t%s", z.id, z.name, z.map, z.x, z.y, z.z, z.r,
      z.lim, z.t or 0, z.by or "")
  end
  out[#out + 1] = "#end"
  local text = table.concat(out, "\n") .. "\n"
  if #text > G.rp.MAX.zbytes then return false end
  if not G.eco.put(G.F.rpzones, text) then return false end
  G.rp.zgame = list
  return true
end

-- del= lines from the dashboard: those game-made zones leave rpzones.tsv (tried again at the next read on a failure)
function G.rp.applyDel()
  local R = G.rp
  if R.zbad or not next(R.c.del) then return end
  local keep, gone = {}, false
  for _, z in ipairs(R.zgame) do
    if R.c.del[z.id] then gone = true else keep[#keep + 1] = z end
  end
  if gone then R.saveZones(keep) end
end

-- the zones of THIS map (both files, the owner's over= lines applied; on and off). Damaged file: none.
function G.rp.build()
  local R, map = G.rp, currentMap()
  local list, ids = {}, {}
  if not R.zbad and G.job.okMap(map) then
    for _, z in ipairs(R.c.zone) do
      if z.map == map and not ids[z.id] then
        ids[z.id] = true
        list[#list + 1] = { id = z.id, name = z.name, x = z.x, y = z.y, z = z.z, r = z.r, lim = z.lim, on = z.on, src = "dash" }
      end
    end
    for _, z in ipairs(R.zgame) do
      local o = R.c.over[z.id]
      if z.map == map and not ids[z.id] and not R.c.del[z.id] then
        ids[z.id] = true
        list[#list + 1] = { id = z.id, name = (o and o.name) or z.name, x = z.x, y = z.y, z = z.z, r = z.r,
                            lim = (o and o.lim) or z.lim, on = not (o and not o.on), src = "game" }
      end
    end
  end
  R.zones = list
end

-- the zone a car is in (the smallest limit when zones overlap), or nil. Circles on the ground (x and y).
function G.rp.zoneAt(car)
  local best
  for _, z in ipairs(G.rp.zones) do
    if z.on and G.job.flat(z, car) <= z.r and (not best or z.lim < best.lim) then best = z end
  end
  return best
end

-- ---- who is who
function G.rp.lvl(lname) local w = G.rp.want[lname] return w and w.lvl or 0 end

-- an offence the server saw (kept 15 minutes for tickets); a wanted level's clock starts again
function G.rp.offence(lname, now)
  G.rp.offAt[lname] = now
  local w = G.rp.want[lname]
  if w then w.idle = 0 end
end

-- a running police stop with this player as the driver
function G.rp.inStop(pid) return G.rp.stop[pid] ~= nil end

-- held by the arrest freeze right now (a reset, a spawn or a jump in this time is fleeing again)
function G.rp.jailed(pid)
  local j, now = G.rp.jail[pid], os.time()
  return j ~= nil and now >= j.at and now < j.till
end

-- an AI traffic car: reported by its host's helper mod (mark) or spawned in the host's window and not reported yet
function G.rp.isAI(pid, vid)
  local k = tostring(pid) .. ":" .. tostring(vid)
  return (G.rp.ai.mark[k] ~= nil or G.rp.ai.pend[k] ~= nil)
end

-- in a race, a game or a delivery job: paused from roleplay (wanted levels stay, their clock waits)
function G.rp.busy(pid) return (G.inGame(pid) or G.job.run[pid]) and true or false end

-- a round or a delivery job is no way out of the police: joining or starting one (or taking a job) is refused, with
-- one line, during a police stop, the arrest freeze or while wanted. true = refused.
function G.rp.noRound(id)
  local R = G.rp
  local ok, held = pcall(function()
    return R.on() and not R.isBg(id) and (R.inStop(id) or R.jailed(id) or R.lvl(G.pname(id):lower()) > 0)
  end)
  if not (ok and held) then return false end
  say(id, "You can't join a game or take a job while you're wanted or stopped by the police.")
  return true
end

-- a player the rules apply to right now: online, past the bot check, not held by strict server rules, not busy
function G.rp.ok(pid)
  if pendingV[pid] or G.pname(pid) == "" or G.rp.busy(pid) then return false end
  local ok, held = pcall(G.rules.blocked, pid)
  return not (ok and held)
end

-- may go on police duty: never a guest; an in-game admin, a name on either list, or everyone (duty=anyone)
function G.rp.allowed(pid)
  if G.isGuest(pid) then return false end
  readMod(os.time())
  local l, c = G.pname(pid):lower(), G.rp.c
  return (isAdmin(l) or c.cop[l] or c.copd[l] or c.duty == "anyone") and true or false
end

-- vehicles the player has besides vid (AI cars don't count)
function G.rp.others(pid, vid)
  local ok, vs = pcall(MP.GetPlayerVehicles, pid)
  if not ok or type(vs) ~= "table" then return 0 end
  local n = 0
  for v in pairs(vs) do
    if tostring(v) ~= tostring(vid) and not G.rp.isAI(pid, v) then n = n + 1 end
  end
  return n
end

function G.rp.copsOn()
  local n = 0
  for pid in pairs(G.rp.duty) do if G.pname(pid) ~= "" then n = n + 1 end end
  return n
end

-- ---- duty and wanted levels
function G.rp.offDuty(pid)
  local R = G.rp
  if not R.duty[pid] then return end
  R.duty[pid] = nil
  for sp, s in pairs(R.stop) do                    -- every stop this officer runs ends
    if s.cop == pid then R.stop[sp] = nil say(sp, "The stop ended.") end
  end
  for sp, h in pairs(R.hold) do if h.cop == pid then R.hold[sp] = nil end end
  say(pid, "You're off police duty.")
end

-- +1 (at most 3) for an offence the server saw; an officer on duty goes off duty first. The new level.
function G.rp.wantUp(pid, why)
  local R, now = G.rp, os.time()
  local name = G.pname(pid)
  if name == "" or R.isBg(pid) then return 0 end   -- the background traffic game is never wanted
  local l = name:lower()
  if R.duty[pid] then R.offDuty(pid) end
  local w = R.want[l] or { lvl = 0, idle = 0 }
  local was = w.lvl
  w.lvl, w.idle = math.min(3, w.lvl + 1), 0
  R.want[l], R.offAt[l] = w, now
  if w.lvl == was then return w.lvl end          -- already at the top: no new line or event (a reset spam stays quiet)
  if why == "speed" then
    say(pid, string.format("You're now wanted (level %d) for heavy speeding.", w.lvl))
  elseif why == "reset" then
    if R.inStop(pid) then say(pid, string.format("You're now wanted (level %d) for resetting during a police stop.", w.lvl))
    else say(pid, string.format("You're now wanted (level %d) for resetting while wanted.", w.lvl)) end
  elseif why == "flee" then
    say(pid, string.format("You didn't stop - you're now wanted (level %d).", w.lvl))
  elseif why == "ram" then
    say(pid, string.format("You're now wanted (level %d) for ramming.", w.lvl))
  elseif why == "aipol" then
    say(pid, string.format("You're now wanted (level %d) - the AI police saw you.", w.lvl))
  end
  event("rpwanted", string.format(',"name":"%s","lvl":%d,"why":"%s"', jsonEscape(name), w.lvl, jsonEscape(tostring(why or ""))))
  return w.lvl
end

-- every second: wanted levels drop by one after wanted_mins without a new offence (the clock runs only while the
-- player is online and in roleplay, and has a car the police can reach: deleting it and waiting is no way out)
function G.rp.wantTick(dt)
  local R = G.rp
  for pid in pairs(players()) do
    local l = G.pname(pid):lower()
    local w = R.want[l]
    if w and w.lvl > 0 and R.ok(pid) and R.car(pid) then
      w.idle = w.idle + dt
      if w.idle >= R.c.wanted_mins * 60 then
        w.lvl, w.idle = w.lvl - 1, 0
        if w.lvl > 0 then say(pid, string.format("Wanted level down to %d.", w.lvl))
        else R.want[l] = nil say(pid, "You're no longer wanted.") end
      end
    end
  end
end

-- /duty: on or off (at most one switch every 10 seconds)
function G.rp.dutyCmd(id)
  local R, now = G.rp, os.time()
  if G.isGuest(id) then say(id, "Guests can't go on police duty - join with a BeamMP account.") return 1 end
  if R.dutyAt[id] and math.abs(now - R.dutyAt[id]) < 10 then say(id, "Wait a few seconds before asking again.") return 1 end
  if R.duty[id] then
    R.dutyAt[id] = now
    R.offDuty(id)
    return 1
  end
  if not R.allowed(id) then say(id, "Only the server's police can go on duty.") return 1 end
  local name = G.pname(id)
  if R.lvl(name:lower()) > 0 then say(id, "You can't go on duty while you're wanted.") return 1 end
  if R.inStop(id) or R.jailed(id) then say(id, "You can't go on duty during a police stop.") return 1 end
  if R.busy(id) then say(id, "Finish your game first.") return 1 end
  local ok, held = pcall(G.rules.blocked, id)
  if ok and held then say(id, "Please type /accept to agree to the server rules. /rules shows them.") return 1 end
  if R.others(id, nil) == 0 then say(id, "Spawn a car first.") return 1 end
  if R.c.cops_max > 0 and R.copsOn() >= R.c.cops_max then
    say(id, string.format("There are already %d police on duty.", R.c.cops_max))
    return 1
  end
  R.dutyAt[id], R.duty[id] = now, now
  say(id, "You're on police duty. Type /duty again to go off duty.")
  -- the line to everyone and the dashboard's rpduty event: at most once in 5 minutes per officer, so switching duty
  -- on and off fills neither the chat nor the "Last 24 hours" list
  local l = name:lower()
  local t = R.dutySaid[l]
  if not (t and now >= t and now - t < 300) then
    R.dutySaid[l] = now
    say(-1, string.format("%s is now on police duty.", name))
    event("rpduty", string.format(',"name":"%s"', jsonEscape(name)))
  end
  return 1
end

-- ---- fines
-- A fine with the hourly cap (fine_hour): what was taken, or nil when it is only a warning (credits off or paused,
-- a guest, or the cap reached - said once an hour).
function G.rp.charge(pid, n, why, by)
  local R, now = G.rp, os.time()
  if not G.eco.on() or G.isGuest(pid) or R.isBg(pid) then return nil end
  local l = G.pname(pid):lower()
  local keep, sum = {}, 0
  for _, x in ipairs(R.fines[l] or {}) do
    if now >= x.t and now - x.t < 3600 then keep[#keep + 1] = x sum = sum + x.n end
  end
  R.fines[l] = keep
  local room = R.c.fine_hour - sum
  if room <= 0 then
    local t = R.capAt[l]
    if not (t and now >= t and now - t < 3600) then
      R.capAt[l] = now
      say(pid, "No more fines for you this hour - but the police can still stop you.")
    end
    return nil
  end
  local taken = G.eco.charge(G.pname(pid), math.min(math.max(0, math.floor(n)), room), why, by)
  if taken and taken > 0 then keep[#keep + 1] = { t = now, n = taken } end
  return taken
end

-- ---- speeding
-- an officer on duty is let off only while running a stop or near a wanted player (a chase)
function G.rp.exempt(pid, car)
  local R = G.rp
  if not R.duty[pid] then return false end
  for _, s in pairs(R.stop) do if s.cop == pid then return true end end
  for _, o in ipairs(G.cars) do
    if o.pid ~= pid and R.lvl(G.pname(o.pid):lower()) > 0 and G.dist(o, car) <= 300 then return true end
  end
  return false
end

function G.rp.speeding(car, z, lim, speed, now)
  local R, c, pid = G.rp, G.rp.c, car.pid
  local name = G.pname(pid)
  local l = name:lower()
  local tk = l .. "@" .. (z and z.id or "*")
  local t = R.tkt[tk]
  if t and now >= t and now - t < 60 then return end   -- one ticket per player per zone a minute
  R.tkt[tk] = now
  R.offence(l, now)
  local kmh = math.floor(speed + 0.5)
  local fine = math.min(c.fine_speed * 5, c.fine_speed + c.fine_per10 * math.floor((speed - lim - c.grace) / 10))
  local taken = fine > 0 and R.charge(pid, fine, "speeding") or nil
  if z then
    if taken and taken > 0 then say(pid, string.format("Speeding: %d km/h in a %d zone (%s). Fine: %d credits.", kmh, lim, z.name, taken))
    else say(pid, string.format("Speeding: %d km/h in a %d zone (%s). This is a warning.", kmh, lim, z.name)) end
  else
    if taken and taken > 0 then say(pid, string.format("Speeding: %d km/h where the limit is %d. Fine: %d credits.", kmh, lim, taken))
    else say(pid, string.format("Speeding: %d km/h where the limit is %d. This is a warning.", kmh, lim)) end
  end
  if speed - lim >= c.wanted_over then
    local w = R.wsAt[l]
    if not (w and now >= w and now - w < 60) then
      R.wsAt[l] = now
      R.wantUp(pid, "speed")
    end
  end
end

-- each fresh look at the cars: over limit + grace on two looks in a row (different car clocks, same zone) is a ticket
function G.rp.speedTick(now)
  local R, c = G.rp, G.rp.c
  local look = {}
  for _, car in ipairs(G.cars) do
    local prev = R.look[car.key]
    if prev and prev.tim == car.tim then
      look[car.key] = prev                         -- the same packet looked at again: no new look
    elseif not R.isAI(car.pid, car.vid) then
      local z = R.zoneAt(car)
      local lim = z and z.lim or (c.limit_all > 0 and c.limit_all or nil)
      local speed = lim and G.trapSpeed(car)
      if speed and speed > lim + c.grace and R.ok(car.pid) and not R.exempt(car.pid, car) then
        local zk = z and z.id or "*"
        if prev and prev.z == zk then R.speeding(car, z, lim, speed, now) end
        look[car.key] = { z = zk, tim = car.tim }
      end
    end
  end
  R.look = look
end

-- ---- resets
-- the times of this name's resets in the last hour (at most 50 kept)
function G.rp.recent(l, now)
  local keep = {}
  for _, t in ipairs(G.rp.resets[l] or {}) do if now >= t and now - t < 3600 then keep[#keep + 1] = t end end
  while #keep > G.rp.MAX.resets do table.remove(keep, 1) end
  G.rp.resets[l] = keep
  return keep
end

-- One reset of a roleplay player: a reset, a spawn or edit (not the first car), /repair or /tp (once), or a position
-- jump while wanted. While wanted or in a stop it is an offence (wanted +1 and fine_arrest); otherwise the ones over
-- resets_free cost reset_cost. The count of this hour, or nil when it didn't count.
function G.rp.countReset(pid, vid, why)
  local R, c, now = G.rp, G.rp.c, os.time()
  if not R.on() or not R.ok(pid) or R.isBg(pid) then return nil end
  local l = G.pname(pid):lower()
  local list = R.recent(l, now)
  list[#list + 1] = now
  while #list > R.MAX.resets do table.remove(list, 1) end
  local n = #list
  if R.jailed(pid) then                          -- breaking out of the arrest freeze: fleeing again (no extra fine)
    R.jail[pid] = nil
    R.fledAt[pid] = now
    R.wantUp(pid, "flee")
  elseif R.lvl(l) > 0 or R.inStop(pid) then
    R.wantUp(pid, "reset")
    local taken = c.fine_arrest > 0 and R.charge(pid, c.fine_arrest, "reset") or nil
    if taken and taken > 0 then say(pid, string.format("Fine: %d credits.", taken)) end
    local s = R.stop[pid]                        -- a reset during a stop is fleeing: the stop ends, the arrest check runs
    if s then
      R.stop[pid], R.fledAt[pid] = nil, now
      say(s.cop, string.format("%s didn't stop - they're wanted now.", G.pname(pid)))
    end
  elseif n > c.resets_free then
    R.offence(l, now)
    if c.reset_cost > 0 then
      local taken = R.charge(pid, c.reset_cost, "reset")
      if taken and taken > 0 then say(pid, string.format("Reset: %d credits (over %d free resets this hour).", taken, c.resets_free))
      else say(pid, string.format("Reset: over %d free resets this hour. This is a warning.", c.resets_free)) end
    end
  elseif n == c.resets_free then
    say(pid, "That was your last free reset this hour.")
  end
  if c.resets_block > 0 and n >= c.resets_block and not R.blk[l] then
    R.blk[l] = true
    say(pid, "Too many resets this hour - resetting is off for you for now.")
    R.send(pid)
  end
  return n
end

-- a reset event of a car (not an AI car): counted once - a /repair or /tp waiting for it is this reset
function G.rp.reset(pid, vid)
  local R, now = G.rp, os.time()
  local key = tostring(pid) .. ":" .. tostring(vid)
  if not R.on() then return end
  local j = R.jumpAt[key]
  R.resetAt[key] = now
  local p = R.rep[pid]                           -- a /repair or /tp waiting for its reset: this is it
  if p then
    p.n = (p.n or 1) - 1
    if p.n <= 0 then R.rep[pid] = nil end
  end
  if j and now >= j and now - j <= 2 then return end   -- the jump the sampler saw just before was this reset
  R.countReset(pid, vid, "reset")
end

-- an accepted spawn: the first car after joining (or after 5 minutes with no car) is free, every other one counts
-- a prop or a trailer by the vehicle rules' kind lists (only model names the server reads for certain): placing one
-- is not a reset of the player's car
function G.rp.propOnly(data)
  readVeh(os.time())
  local ms, sure = U.car(data)
  if not sure or #ms == 0 then return false end
  for _, m in ipairs(ms) do if not veh.kind[tostring(m):lower()] then return false end end
  return true
end

function G.rp.spawned(pid, vid, data)
  local R, now = G.rp, os.time()
  if not R.on() then return end
  R.resetAt[tostring(pid) .. ":" .. tostring(vid)] = now
  if R.propOnly(data) then return end
  local none = R.noneAt[pid]
  local first = R.others(pid, vid) == 0 and (not R.seen[pid] or (none and now >= none and now - none >= 300))
  R.seen[pid], R.noneAt[pid] = true, nil
  if not first then R.countReset(pid, vid, "spawn") end
end

-- an accepted edit respawns the car (repaired): it counts
function G.rp.edited(pid, vid, data)
  local R = G.rp
  if not R.on() then return end
  R.resetAt[tostring(pid) .. ":" .. tostring(vid)] = os.time()
  if R.propOnly(data) then return end
  R.countReset(pid, vid, "edit")
end

function G.rp.deleted(pid, vid)
  local R = G.rp
  local key = tostring(pid) .. ":" .. tostring(vid)
  R.ai.mark[key], R.ai.pend[key], R.ai.still[key], R.ai.fast[key], R.ai.prev[key] = nil, nil, nil, nil, nil
  R.ai.isPol[key], R.ai.polGone[key] = nil, nil
  R.resetAt[key], R.jumpAt[key], R.look[key] = nil, nil, nil
  if R.c.on and R.others(pid, vid) == 0 then R.noneAt[pid] = os.time() end
end

-- After each look at the cars: a car whose clock moved on by at most 2 s while it moved more than 30 + 70 m a second
-- jumped (recovery, a teleport). It counts as a reset only while the driver is wanted, in a stop or held by the
-- arrest freeze: a lagging packet
-- must never fine an innocent driver. A reset, spawn or edit of that car in the last 2 s is not a jump.
function G.rp.jumps(old)
  local R, now = G.rp, os.time()
  for _, car in ipairs(G.cars) do
    local o = old[car.key]
    if o and not R.isAI(car.pid, car.vid) then
      local dt = car.tim - o.tim
      local r = R.resetAt[car.key]
      if dt >= 0 and dt <= 2 and G.dist(o, car) > 30 + 70 * dt and not (r and now >= r and now - r <= 2) then
        local l = G.pname(car.pid):lower()
        if R.lvl(l) > 0 or R.inStop(car.pid) or R.jailed(car.pid) then
          R.jumpAt[car.key], R.resetAt[car.key] = now, now
          R.countReset(car.pid, car.vid, "jump")
        end
      end
    end
  end
end

-- AI cars never reach the games, credits, traps or the live map: out of G.cars and G.last. They are kept apart in
-- G.rp.ai.cars (this look) and G.rp.ai.prev (their last positions, put back before the next look so the sampler can
-- clock them for the 140 km/h rule).
function G.rp.dropAI()
  local A = G.rp.ai
  A.cars, A.prev = {}, {}
  if not next(A.mark) and not next(A.pend) then return end
  local keep = {}
  for _, car in ipairs(G.cars) do
    if A.mark[car.key] or A.pend[car.key] then
      A.cars[#A.cars + 1], A.prev[car.key], G.last[car.key] = car, G.last[car.key], nil
    else
      keep[#keep + 1] = car
    end
  end
  G.cars = keep
end

-- ---- AI traffic (experimental, ai=on). Who drives the AI cars (ai_mode): "host" = one shared traffic game (the
-- background game named bg_name first, else the first host= name online) drives ai_total cars and the server moves
-- its traffic between the players (esRpSrc); "each" = every player's own game drives a few ([spec] 5.10). With no
-- shared host online: no AI cars (host_fallback=none) or the "each" shares after 180 s (host_fallback=each).
-- G.rp.ai: share (pid -> cars asked), hold (pid -> when 0 was sent for a refill), win (pid -> end of the window for
-- new AI cars), pend ("pid:vid" -> { pid, at }: spawned in the window, not reported yet), mark ("pid:vid" -> pid:
-- reported AI), still/fast (car clock and 140 km/h looks of each AI car), jt (pid -> { t = joined, n = order }),
-- el (pid -> eligible since), lost (name -> lost the role to busy/AFK), off (pid -> /rp ai off), active (the shared
-- host), mode ("host" | "each" | "none"), changeT/noneAt/free (the hand-over rules), src (pid -> last esRpSrc).
function G.rp.aiNew()
  return { share = {}, hold = {}, win = {}, pend = {}, mark = {}, still = {}, fast = {}, prev = {}, cars = {},
           jt = {}, seq = 0, el = {}, lost = {}, off = {}, told = {}, spawnT = {}, zeroAt = {}, low = {}, refT = {},
           bgSeen = {}, src = {}, active = nil, mode = "none", changeT = -1000, noneAt = nil, free = false,
           eachW = nil, shT = -1000, calmT = 0, movedT = 0, hosts = 0,
           -- AI patrol: isPol ("pid:vid" -> pid: the host's police car, pending or marked), polGone ("pid:vid" -> since
           -- when its host may have no police car), pol (pid -> the pol last worked out), polRef (pid -> the last
           -- refill for a missing police car)
           isPol = {}, polGone = {}, pol = {}, polRef = {} }
end
G.rp.ai = G.rp.aiNew()

function G.rp.aiKey(pid, vid) return tostring(pid) .. ":" .. tostring(vid) end

-- shared mode is on (roleplay on, ai=on, ai_mode=host)
function G.rp.shared()
  local c = G.rp.c
  return (c.on and c.ai and c.ai_mode ~= "each") and true or false
end

-- the background traffic game: a connected non-guest whose name is bg_name, in shared mode (A4.1)
function G.rp.isBg(pid)
  local c = G.rp.c
  if pid == nil or not G.rp.shared() or (c.bg_name or "") == "" then return false end
  local name = G.pname(pid)
  return name ~= "" and name:lower() == c.bg_name and not G.isGuest(pid)
end

-- the same for a name at login (not connected yet), or for a wallet name (never paid)
function G.rp.bgName(name, isGuest)
  local ok, r = pcall(function()
    local c = G.rp.c
    if isGuest or type(name) ~= "string" or not G.rp.on() or not G.rp.shared() or (c.bg_name or "") == "" then return false end
    return name:lower() == c.bg_name
  end)
  return (ok and r) and true or false
end
function G.rp.isBgName(name)
  local c = G.rp.c
  return type(name) == "string" and G.rp.shared() and (c.bg_name or "") ~= "" and name:lower() == c.bg_name
end

function G.rp.bgPid()
  local c = G.rp.c
  if not G.rp.shared() or (c.bg_name or "") == "" then return nil end
  for pid in pairs(players()) do if G.rp.isBg(pid) then return pid end end
  return nil
end

-- 1 while the player limit was raised for the background game (maxplayers_was) and the running server really uses
-- the raised limit (on Windows the raise counts only after a restart): that place is kept for it
function G.rp.bgSlot()
  local ok, r = pcall(function()
    local c = G.rp.c
    local was = c.maxplayers_was or 0
    return G.rp.on() and G.rp.shared() and (c.bg_name or "") ~= "" and was > 0 and G.reserveMax() > was
  end)
  return (ok and r) and 1 or 0
end

-- online, cars marked AI now, last time one of their clocks moved (online.json "bg")
function G.rp.bgInfo()
  local R = G.rp
  if not R.on() then return 0, 0, 0 end
  local pid = R.bgPid()
  if pid == nil then return 0, 0, 0 end
  local cars = 0
  for _, p in pairs(R.ai.mark) do if p == pid then cars = cars + 1 end end
  return 1, cars, R.ai.movedT
end

-- AI traffic cars (marked or pending) of one player; the AI patrol's police car is counted apart (polCount)
function G.rp.aiCount(pid)
  local A, n = G.rp.ai, 0
  for k, p in pairs(A.mark) do if p == pid and not A.isPol[k] then n = n + 1 end end
  for k, p in pairs(A.pend) do if p.pid == pid and not A.isPol[k] then n = n + 1 end end
  return n
end
function G.rp.aiMarks(pid)
  local A, n = G.rp.ai, 0
  for k, p in pairs(A.mark) do if p == pid and not A.isPol[k] then n = n + 1 end end
  return n
end
-- the police cars of one host: pending and marked, or marked only
function G.rp.polCount(pid, marked)
  local A, n = G.rp.ai, 0
  for k, p in pairs(A.isPol) do
    if p == pid and (A.mark[k] or (not marked and A.pend[k])) then n = n + 1 end
  end
  return n
end

-- ---- AI patrol (experimental, ai_police=nocops; [spec] 5.11, addendum A12). Only in "each" mode (the shared traffic
-- game has no car of its own to be chased, and the game's police chase only cars in their own game's traffic), only
-- while nobody is on police duty: then each host's own game adds ONE police car (fullsize "police", R.POLCFG) to
-- its AI cars, and that car chases only its own player. The helper mod reports only pursuits of its own player car
-- (esRpUp "pur"): start -> wanted at least 1 (no fine); arrest -> as a police arrest without a reward, only when the
-- server saw the car at most 20 km/h, at most once in 2 minutes; evade -> a line, nothing else (the level drops by
-- itself); offences are only logged. A false report only harms the one who sends it (it is about their own car).
-- When the first player goes on duty, pol goes to 0 at once: the helper deletes and sets up its traffic again without
-- police, and a police car still there 15 s later is removed by the server.
function G.rp.polOf(pid)
  local R, c = G.rp, G.rp.c
  if not (c.on and c.ai and c.ai_police == "nocops" and c.ai_mode == "each") then return 0 end
  if R.aiEff(pid) < 1 or R.copsOn() > 0 or R.isBg(pid) or G.isGuest(pid) then return 0 end
  return 1
end

-- what a spawn or edit is as an AI car: "civ" (a simplified traffic car), "pol" (a game police car) or nil
function G.rp.aiKind(data)
  local R = G.rp
  local ms, sure = U.car(data)
  if not sure or #ms == 0 then return nil end
  local civ, pol = true, #ms == 1
  for _, m in ipairs(ms) do
    local l = tostring(m):lower()
    if not R.AIMOD[l] then civ = false end
    if not R.POLMOD[l] then pol = false end
  end
  if civ then return "civ" end
  if not pol then return nil end
  -- the config file the spawn names (every time the same one) must be one of that model's police configs: a spawn
  -- that names none is never the police car (else any car of a police model would pass)
  local cfg
  for p in tostring(data):gmatch('"partConfigFilename"%s*:%s*"([^"]*)"') do
    local f = (p:lower():gsub("\\/", "/")):match("([^/]+)%.pc$") or "?"
    if cfg and cfg ~= f then return nil end
    cfg = f
  end
  if not cfg or not R.POLCFG[tostring(ms[1]):lower() .. "/" .. cfg] then return nil end
  return "pol"
end

-- the game's police arrested this host's own car (esRpUp "pur" "arrest"): fine_arrest x the level (at least 1), no
-- reward, wanted 0, the car held jail seconds; only when the server saw the car at most 20 km/h, once in 2 minutes
function G.rp.aiArrest(pid, now)
  local R, c = G.rp, G.rp.c
  local name = G.pname(pid)
  local l = name:lower()
  local t = R.aiArr[l]
  if t and now >= t and now - t < 120 then return end
  local car = R.car(pid)
  if not car or R.kmh(car) > G.CNR_SLOW then return end
  R.aiArr[l] = now
  local lvl = math.max(1, R.lvl(l))
  R.hold[pid], R.stop[pid], R.want[l] = nil, nil, nil
  local fine = c.fine_arrest * lvl
  local taken = fine > 0 and R.charge(pid, fine, "arrest") or nil
  if c.jail > 0 then
    -- (the game's own police let the car go after about 5 s - autoRelease - so the server's arrest window and the
    -- helper's freeze both last at most 5 s: a reset counts as fleeing only while the car is really held)
    local secs = math.min(c.jail, 5)
    R.jail[pid] = { at = now, till = now + secs }
    if MP.TriggerClientEvent then MP.TriggerClientEvent(pid, "esRpFz", string.format("%d", secs)) end
  end
  if taken and taken > 0 then
    say(pid, string.format("The AI police stopped you: %d credits fine.", taken))
  else
    say(pid, "The AI police stopped you. This is a warning.")
  end
  event("rparrest", string.format(',"cop":"","ai":1,"name":"%s","lvl":%d,"n":%d,"r":0', jsonEscape(name), lvl, taken or 0))
end

-- esRpUp kind "pur": {"k":"pur","a":"start"|"arrest"|"evade"} or {"k":"pur","a":"off","o":"<offence>"}; only from a
-- host whose game was told pol 1 (AI patrol on, "each" mode, nobody on duty)
function G.rp.purUp(pid, data)
  local R, now = G.rp, os.time()
  if R.polOf(pid) ~= 1 then return end
  local a = data:match('^{"k":"pur","a":"(%a+)"}$')
  local l = G.pname(pid):lower()
  if a == "start" then
    if R.lvl(l) == 0 then R.wantUp(pid, "aipol") end
  elseif a == "arrest" then
    R.aiArrest(pid, now)
  elseif a == "evade" then
    local t = R.evAt[l]
    if not (t and now >= t and now - t < 60) then
      R.evAt[l] = now
      say(pid, "You got away from the AI police.")
    end
  elseif a == nil then
    local o = data:match('^{"k":"pur","a":"off","o":"(%a+)"}$')
    local t = R.evAt[l .. "\toff"]                -- (one log line in 10 s per player, whatever a game sends)
    if o and R.OFFENCE[o] and not (t and now >= t and now - t < 10) then
      R.evAt[l .. "\toff"] = now
      print("EasyServerStats: roleplay AI police saw an offence by player " .. pid .. ": " .. o)
    end
  end
end

-- once a second: a pol that changed opens a new window (the helper sets its traffic up again); a police car whose host
-- has had no pol for 15 s is removed
function G.rp.polTick(now)
  local R, A = G.rp, G.rp.ai
  for pid in pairs(A.pol) do if not A.share[pid] then A.pol[pid] = nil end end
  for pid in pairs(A.share) do
    local p = R.polOf(pid)
    if (A.pol[pid] or 0) ~= p then
      A.pol[pid] = p
      if not A.hold[pid] then A.win[pid] = now + 60 end
    end
  end
  for k, pid in pairs(A.isPol) do
    if not (A.mark[k] or A.pend[k]) then
      A.isPol[k], A.polGone[k] = nil, nil
    elseif R.polOf(pid) == 1 then
      A.polGone[k] = nil
    else
      local t = A.polGone[k] or now
      A.polGone[k] = t
      if now < t or now - t >= 15 then R.aiRemove(k, "off") end
    end
  end
end

-- the number this player's helper mod is told (esRp "ai"): 0 while a refill waits
function G.rp.aiEff(pid)
  local A = G.rp.ai
  if not G.rp.c.on or not G.rp.c.ai or A.hold[pid] then return 0 end
  return A.share[pid] or 0
end

-- away by the AFK kick (warned): no AI for them
function G.rp.afkNow(pid)
  local a = G.afk
  local p = a and a.c and a.c.on and a.p and a.p[pid]
  return (p and (p.warnAt or p.gone)) and true or false
end

-- [spec] 5.10 "who drives AI", for a host= player and in "each" mode: not a guest, not busy, helper mod said hello,
-- has a car, no /rp ai off, 30 s in the server, not AFK, not in a police stop
function G.rp.canHost(pid, now)
  local R, A = G.rp, G.rp.ai
  if G.isGuest(pid) or not R.hello[pid] or A.off[pid] or not R.ok(pid) then return false end
  if R.afkNow(pid) or R.inStop(pid) or not R.car(pid) then return false end
  local j = A.jt[pid]
  return j ~= nil and now >= j.t and now - j.t >= 30
end

-- the background game: hello and 30 s in the server (never busy or AFK, has no car of its own)
function G.rp.bgReady(pid, now)
  local R, j = G.rp, G.rp.ai.jt[pid]
  return R.hello[pid] ~= nil and j ~= nil and now >= j.t and now - j.t >= 30
end

function G.rp.aiLostLine(pid)
  local R = G.rp
  if pid ~= nil and not R.isBg(pid) and not R.ai.off[pid] and G.pname(pid) ~= "" then
    say(pid, "Your game no longer drives the shared AI traffic.")
  end
end

-- "each" shares: min(ai_each, floor(ai_total / hosts)), else the ai_total hosts who joined first get 1; worked out
-- every 15 s, but a player who stops being a host gets 0 at once
function G.rp.aiEach(now)
  local R, c, A = G.rp, G.rp.c, G.rp.ai
  local hosts, yes = {}, {}
  for pid in pairs(players()) do
    if not R.isBg(pid) and R.canHost(pid, now) then hosts[#hosts + 1], yes[pid] = pid, true end
  end
  if not A.eachW or now < A.shT or now - A.shT >= 15 then
    A.shT = now
    table.sort(hosts, function(a, b) return A.jt[a].n < A.jt[b].n end)
    local each = math.min(c.ai_each, math.floor(c.ai_total / math.max(1, #hosts)))
    local w = {}
    for i, pid in ipairs(hosts) do
      if each > 0 then w[pid] = each elseif i <= c.ai_total then w[pid] = 1 end
    end
    A.eachW = w
  end
  local out = {}
  for pid, n in pairs(A.eachW) do if yes[pid] then out[pid] = n end end
  return out
end

-- the shared host (A3): the background game first, then host= in file order. 60 s eligible before taking over
-- (120 s after losing the role to busy/AFK); the next one 60 s after none; at most one change per 5 minutes unless
-- the host left; the "each" fallback after 180 s with none
function G.rp.aiHost(now)
  local R, c, A = G.rp, G.rp.c, G.rp.ai
  local order, ok = {}, {}
  local bg = R.bgPid()
  if bg ~= nil then order[1], ok[bg] = bg, R.bgReady(bg, now) end
  for _, l in ipairs(c.hosts or {}) do
    local pid = G.pidOf(l)
    if pid ~= nil and ok[pid] == nil then order[#order + 1], ok[pid] = pid, R.canHost(pid, now) end
  end
  for pid, yes in pairs(ok) do if yes then A.el[pid] = A.el[pid] or now else A.el[pid] = nil end end
  for pid in pairs(A.el) do if ok[pid] == nil then A.el[pid] = nil end end
  local cur = A.active
  if cur ~= nil and G.pname(cur) == "" then          -- left the server
    A.active, A.noneAt, A.free, cur = nil, now, true, nil
  elseif cur ~= nil and not ok[cur] then             -- busy, AFK, /rp ai off, no car, off the list
    A.lost[G.pname(cur):lower()] = now
    R.aiLostLine(cur)
    A.active, A.noneAt, cur = nil, now, nil
  end
  local gap = A.free or now < A.changeT or now - A.changeT >= 300
  local pick
  for _, pid in ipairs(order) do
    if pid == cur then break end                     -- nobody before the active host is ready: it stays
    local e, lt = A.el[pid], A.lost[G.pname(pid):lower()]
    local need = (lt and now >= lt and now - lt < 3600) and 120 or 60
    if e and now >= e and now - e >= need then pick = pid break end
  end
  if pick ~= nil and gap and (cur ~= nil or A.noneAt == nil or now < A.noneAt or now - A.noneAt >= 60) then
    if cur ~= nil then R.aiLostLine(cur) end
    A.active, A.changeT, A.free, A.noneAt, A.mode, A.eachW = pick, now, false, nil, "host", nil
    A.lost[G.pname(pick):lower()] = nil
    return
  end
  if A.active ~= nil then A.mode = "host" return end
  A.noneAt = A.noneAt or now
  if c.host_fallback == "each" then
    if A.mode == "each" then return end
    if (now < A.noneAt or now - A.noneAt >= 180) and gap then
      A.mode, A.changeT, A.free, A.eachW = "each", now, false, nil
      return
    end
  end
  A.mode = "none"
end

-- a raise waits (calm): 60 s after a player joined (not the background game's own join; in shared mode only the
-- first set-up after a hand-over) and 30 s after the host spawned a car of their own
function G.rp.aiCalm(pid, cur, now)
  local R, A = G.rp, G.rp.ai
  if now < A.calmT and (cur == 0 or not R.shared()) then return true end
  local s = A.spawnT[pid]
  return not R.isBg(pid) and s ~= nil and now >= s and now - s < 30
end

function G.rp.aiApply(want, now)
  local R, A = G.rp, G.rp.ai
  local all = {}
  for pid in pairs(A.share) do all[pid] = true end
  for pid in pairs(want) do all[pid] = true end
  for pid in pairs(all) do
    local cur, w = A.share[pid] or 0, math.max(0, math.min(12, math.floor(want[pid] or 0)))
    if w < cur then
      A.share[pid] = w > 0 and w or nil
      if w == 0 then A.told[pid], A.hold[pid], A.low[pid] = nil, nil, nil end
    elseif w > cur and not R.aiCalm(pid, cur, now) then
      A.share[pid], A.win[pid] = w, now + 60
      if cur == 0 and not A.told[pid] then
        A.told[pid] = true
        if not R.isBg(pid) then
          if R.shared() and A.mode == "host" then
            say(pid, string.format("Your game drives the shared AI traffic now: %d cars. Type /rp ai off to stop.", w))
          else
            say(pid, string.format("Your game drives %d AI cars near you. Type /rp ai off to stop.", w))
          end
        end
      end
    end
  end
end

-- an AI car goes (MP.RemoveVehicle; one server log line). why: "late" (never reported), "still" (its clock stood
-- 20 s), "rule" (140 km/h: the host hears it), "stop" (kept slow next to a car in a police stop), "off" (no AI
-- asked of its host for 30 s)
function G.rp.aiRemove(k, why)
  local R, A = G.rp, G.rp.ai
  local p, v = k:match("^(%d+):(%d+)$")
  local pid, vid = tonumber(p), tonumber(v)
  A.mark[k], A.pend[k], A.still[k], A.fast[k], A.prev[k], A.isPol[k], A.polGone[k] = nil, nil, nil, nil, nil, nil, nil
  if pid == nil or vid == nil then return end
  pcall(MP.RemoveVehicle, pid, vid)
  print("EasyServerStats: roleplay removed AI car " .. pid .. "-" .. vid .. " (" .. why .. ")")
  if why == "rule" and not R.isBg(pid) and G.pname(pid) ~= "" then
    say(pid, "The AI car was driven like a player's car and was removed.")
  end
end

-- on each fresh look: 140 km/h on two looks, or within 10 m of a car in a police stop and under 20 km/h on 3 looks in
-- a row (someone hiding in an AI car next to a stop; traffic that just drives past stays) -> removed; the car clocks
function G.rp.aiLook(now)
  local R, A = G.rp, G.rp.ai
  local was, near3 = A.near or {}, {}
  A.near = near3
  if not A.cars[1] then return end
  local stops = {}
  for sp in pairs(R.stop) do
    local sc = R.car(sp)
    if sc then stops[#stops + 1] = sc end
  end
  local bg = R.bgPid()
  for _, c in ipairs(A.cars) do
    local k = c.key
    if A.mark[k] or A.pend[k] then
      local s = A.still[k]
      if s and s.tim ~= c.tim then
        if s.tim ~= nil and c.pid == bg then A.movedT = now end
        s.tim, s.at = c.tim, now
      end
      local kmh = G.trapSpeed(c)
      if kmh and kmh > 140 then A.fast[k] = (A.fast[k] or 0) + 1
      elseif kmh then A.fast[k] = nil end
      local near = false
      if R.kmh(c) < 20 then
        for _, sc in ipairs(stops) do if G.dist(c, sc) <= 10 then near = true break end end
      end
      if near then near3[k] = (was[k] or 0) + 1 end
      if (A.fast[k] or 0) >= 2 then R.aiRemove(k, "rule")
      elseif (near3[k] or 0) >= 3 then R.aiRemove(k, "stop") end
    end
  end
end

-- once a second: late pending cars, still clocks, leftovers of a host told 0, the background game's own cars, refills
function G.rp.aiChecks(now)
  local R, A = G.rp, G.rp.ai
  -- 45 s: more than the helper's 30 s between reports, so a car that got its server id just after one report is
  -- still pending when the next one comes
  for k, p in pairs(A.pend) do if now < p.at or now - p.at >= 45 then R.aiRemove(k, "late") end end
  for k, s in pairs(A.still) do
    if not A.mark[k] then A.still[k] = nil
    elseif now < s.at then s.at = now
    elseif now - s.at >= 20 then R.aiRemove(k, "still") end
  end
  local owners = {}
  for _, p in pairs(A.mark) do owners[p] = true end
  for _, p in pairs(A.pend) do owners[p.pid] = true end
  for pid in pairs(A.zeroAt) do if not owners[pid] then A.zeroAt[pid] = nil end end
  for pid in pairs(owners) do
    if R.aiEff(pid) > 0 or A.hold[pid] then A.zeroAt[pid] = nil
    else
      local z = A.zeroAt[pid] or now
      A.zeroAt[pid] = z
      if now < z or now - z >= 30 then
        A.zeroAt[pid] = nil
        local ks = {}
        for k, p in pairs(A.mark) do if p == pid then ks[#ks + 1] = k end end
        for k, p in pairs(A.pend) do if p.pid == pid then ks[#ks + 1] = k end end
        for _, k in ipairs(ks) do R.aiRemove(k, "off") end
      end
    end
  end
  -- the background game keeps no car of its own: one that is neither AI nor pending goes after 10 s (A4.5)
  local bg, seen = R.bgPid(), {}
  if bg ~= nil then
    local okv, vs = pcall(MP.GetPlayerVehicles, bg)
    if okv and type(vs) == "table" then
      for vid in pairs(vs) do
        local k = R.aiKey(bg, vid)
        if not R.isAI(bg, vid) then
          local t = A.bgSeen[k] or now
          seen[k] = t
          if now < t or now - t >= 10 then
            seen[k] = nil
            pcall(MP.RemoveVehicle, bg, vid)
            print("EasyServerStats: roleplay removed a car of the traffic game that was not AI (" .. tostring(vid) .. ")")
          end
        end
      end
    end
  end
  A.bgSeen = seen
  -- refill (A3): marks below the share for 30 s after the window with nothing pending -> 0, then the share again
  -- 10 s later (a new window); at most once per 2 minutes per host
  -- (AI patrol: a missing police car asks for a refill too, at most once in 10 minutes, as the game may not give one)
  for pid, n in pairs(A.share) do
    local h = A.hold[pid]
    local pr = A.polRef[pid]
    local polShort = R.polOf(pid) == 1 and R.polCount(pid) == 0 and (pr == nil or now < pr or now - pr >= 600)
    if h then
      if now < h or now - h >= 10 then A.hold[pid], A.win[pid], A.low[pid] = nil, now + 60, nil end
    elseif now >= (A.win[pid] or 0) and R.aiCount(pid) == R.aiMarks(pid) and (R.aiMarks(pid) < n or polShort) then
      local l = A.low[pid] or now
      A.low[pid] = l
      local rt = A.refT[pid]
      if (now < l or now - l >= 30) and (rt == nil or now < rt or now - rt >= 120) then
        A.hold[pid], A.refT[pid], A.low[pid] = now, now, nil
        if polShort then A.polRef[pid] = now end
      end
    else
      A.low[pid] = nil
    end
  end
end

-- esRpSrc to the active shared host: the first non-AI car of each covered player (16 who joined first), when the
-- list changed and 5 s passed, and again after the host's hello. Never in "each" mode, while off, or to anyone else.
function G.rp.aiSrc(now)
  local R, A = G.rp, G.rp.ai
  local h = (R.shared() and A.mode == "host") and A.active or nil
  for pid in pairs(A.src) do if pid ~= h then A.src[pid] = nil end end
  -- while the host is told 0 (a refill) its helper forgets the list: it is sent again once the cars come back
  if h ~= nil and R.aiEff(h) == 0 then A.src[h] = nil end
  if h == nil or R.aiEff(h) == 0 or not R.hello[h] or not MP.TriggerClientEvent then return end
  local list = {}
  for pid in pairs(players()) do
    local j = A.jt[pid]
    if pid ~= h and j and not R.isBg(pid) and R.ok(pid) and not R.afkNow(pid) then
      local car = R.car(pid)
      if car and math.type(car.pid) == "integer" and math.type(car.vid) == "integer" then
        list[#list + 1] = { n = j.n, s = string.format("%d-%d", car.pid, car.vid) }
      end
    end
  end
  table.sort(list, function(a, b) return a.n < b.n end)
  local items = {}
  for i = 1, math.min(16, #list) do items[i] = '"' .. list[i].s .. '"' end
  local s = '{"s":[' .. table.concat(items, ",") .. ']}'
  local last = A.src[h]
  if last and last.s == s and last.hi == R.hello[h] then return end
  if last and last.hi == R.hello[h] and now >= last.at and now - last.at < 5 then return end   -- (a hello: at once)
  A.src[h] = { s = s, at = now, hi = R.hello[h] }
  MP.TriggerClientEvent(h, "esRpSrc", s)
end

function G.rp.aiTick(now)
  local R, c, A = G.rp, G.rp.c, G.rp.ai
  for pid in pairs(players()) do                 -- join order (players online when the plugin started: from now)
    if not A.jt[pid] and G.pname(pid) ~= "" then A.seq = A.seq + 1 A.jt[pid] = { t = now, n = A.seq } end
  end
  local want = {}
  if not c.ai then
    A.active, A.mode, A.eachW, A.noneAt = nil, "none", nil, nil
  elseif c.ai_mode == "each" then
    A.active, A.mode = nil, "each"
    want = R.aiEach(now)
  else
    local was = A.mode
    R.aiHost(now)
    if A.mode ~= was then A.eachW = nil end
    if A.mode == "host" then want[A.active] = c.ai_total
    elseif A.mode == "each" then want = R.aiEach(now) end
  end
  R.aiApply(want, now)
  for _, f in ipairs({ R.polTick, R.aiChecks, R.aiSrc }) do
    local ok, err = pcall(f, now)
    if not ok then R.oops(err) end
  end
end

-- a spawn, before the inner layers: 0 = pending AI (the inner layers never see it), 1 = refused by the own-cars cap
-- (while the dashboard has raised MaxCars for AI: maxcars_was > 0, also while ai=off), nil = go on
function G.rp.spawnFirst(pid, vid, data)
  local R, c, A, now = G.rp, G.rp.c, G.rp.ai, os.time()
  pid = tonumber(pid)
  if pid == nil or not R.on() then return nil end
  local kind = c.ai and R.aiTake(pid, vid, data, now)
  if kind then
    local k = R.aiKey(pid, vid)
    A.pend[k] = { pid = pid, at = now }
    if kind == "pol" then A.isPol[k] = pid end
    return 0
  end
  if (c.maxcars_was or 0) > 0 and R.others(pid, vid) >= c.own_cars then
    say(pid, string.format("Too many cars - you can have %d of your own while AI traffic is on.", c.own_cars))
    return 1
  end
  if c.ai then A.spawnT[pid] = now end
  return nil
end

-- inside the host's window, a simplified traffic model (all of the car's models on the list, read for certain),
-- up to the share ("civ"); with AI patrol on for this host, also one game police car ("pol"); a host= player or
-- "each" host keeps at least one car of their own. false = not an AI car.
function G.rp.aiTake(pid, vid, data, now)
  local R, A = G.rp, G.rp.ai
  local n, w = R.aiEff(pid), A.win[pid]
  if n == 0 or not w or now >= w then return false end
  if not R.isBg(pid) and R.others(pid, vid) == 0 then return false end
  local kind = R.aiKind(data)
  if kind == "civ" and R.aiCount(pid) < n then return "civ" end
  if kind == "pol" and R.polOf(pid) == 1 and R.polCount(pid) < 1 then return "pol" end
  return false
end

-- an edit of an AI car: still a listed model of its kind -> nil for the inner layers (0); another model -> the
-- host's own car
function G.rp.editFirst(pid, vid, data)
  local R, A = G.rp, G.rp.ai
  if not R.isAI(pid, vid) then return nil end
  local k = R.aiKey(pid, vid)
  local kind = R.aiKind(data)
  if kind ~= nil and (kind == "pol") == (A.isPol[k] ~= nil) then return 0 end
  A.mark[k], A.pend[k], A.still[k], A.fast[k], A.isPol[k], A.polGone[k] = nil, nil, nil, nil, nil, nil
  -- it counts as an own car now: over the own-cars cap (while MaxCars is raised for AI) it goes (1 = refused)
  local c = R.c
  if R.on() and (c.maxcars_was or 0) > 0 and R.others(pid, vid) >= c.own_cars then
    pcall(MP.RemoveVehicle, pid, vid)
    print("EasyServerStats: roleplay removed AI car " .. tostring(pid) .. "-" .. tostring(vid) .. " (edited past the own-cars cap)")
    if not R.isBg(pid) then
      say(pid, string.format("Too many cars - you can have %d of your own while AI traffic is on.", c.own_cars))
    end
    return 1
  end
  return nil
end

-- esRpUp kind "ai": {"k":"ai","v":["3-5","3-6"]}, at most 12 items (a 13th drops the report); only the sender's
-- own pending cars that are still there, up to the share
function G.rp.aiUp(pid, data)
  local R, A = G.rp, G.rp.ai
  if not R.c.ai then return end
  local inner = data:match('^{"k":"ai","v":%[(.-)%]}$')
  if not inner then return end
  local items = {}
  if inner ~= "" then
    for part in (inner .. ","):gmatch("([^,]*),") do
      local p, v = part:match('^"(%d+)%-(%d+)"$')
      if not p or #items >= 12 then return end
      items[#items + 1] = { tonumber(p), tonumber(v) }
    end
  end
  local okv, vs = pcall(MP.GetPlayerVehicles, pid)
  if not okv or type(vs) ~= "table" then return end
  local has = {}
  for v in pairs(vs) do has[tostring(v)] = true end
  local n, now = R.aiEff(pid), os.time()
  for _, it in ipairs(items) do
    local k = R.aiKey(pid, it[2])
    if it[1] == pid and has[tostring(it[2])] and A.pend[k] then
      if (A.isPol[k] and R.polCount(pid, true) < 1) or (not A.isPol[k] and R.aiMarks(pid) < n) then
        A.pend[k], A.mark[k], A.still[k] = nil, pid, { at = now }
      end
    end
  end
end

-- /rp ai off | /rp ai on
function G.rp.aiCmd(id, arg)
  local w = trim(arg or ""):lower():match("^ai%s+(%a+)$")
  if w == "off" then
    G.rp.ai.off[id] = true
    say(id, "Your game won't drive AI traffic.")
    return 1
  elseif w == "on" then
    G.rp.ai.off[id] = nil
    say(id, "Your game can drive AI traffic again.")
    return 1
  end
  return nil
end

-- the player's own leave: everything AI about them goes
function G.rp.aiLeft(id)
  local A, now = G.rp.ai, os.time()
  if A.active == id then A.active, A.noneAt, A.free = nil, now, true end
  local l = G.pname(id):lower()
  if l ~= "" then A.lost[l] = nil end
  for _, tbl in ipairs({ A.share, A.hold, A.win, A.jt, A.el, A.off, A.told, A.spawnT, A.zeroAt, A.low, A.refT, A.src,
                         A.pol, A.polRef }) do
    tbl[id] = nil
  end
  local pre = tostring(id) .. ":"
  for _, tbl in ipairs({ A.mark, A.pend, A.still, A.fast, A.prev, A.bgSeen, A.isPol, A.polGone }) do
    for k in pairs(tbl) do if k:sub(1, #pre) == pre then tbl[k] = nil end end
  end
end

-- a join: its order, and the calm for new AI (not for the background game's own join)
function G.rp.aiBack(id)
  local A, now = G.rp.ai, os.time()
  A.seq = A.seq + 1
  A.jt[id] = { t = now, n = A.seq }
  if not G.rp.isBg(id) then A.calmT = now + 60 end
end

-- a player limit raised for the background game keeps its place for it: a normal player is refused at the old limit
function G.rp.authFull(name, isGuest)
  local R = G.rp
  if R.bgSlot() ~= 1 or R.bgName(name, isGuest) then return nil end
  local max = G.reserveMax()
  if max < 2 then return nil end
  local n = MP.GetPlayerCount()
  n = (type(n) == "number" and n >= 0 and n < 1e6) and math.floor(n) or 0
  if n - esRpBgN() >= max - 1 then
    return string.format("The server is full (%d players). Try again in a few minutes.", max - 1)
  end
  return nil
end

-- globals for the code above G (writeOnline, joins, votes, the bot check): pure reads, never throw
function esRpBg(pid)
  local ok, r = pcall(function() return G.rp.on() and G.rp.isBg(tonumber(pid)) end)
  return (ok and r) and true or false
end
function esRpBgN()
  local ok, n, cars, moved = pcall(G.rp.bgInfo)
  if not ok or n ~= 1 then return 0, 0, 0 end
  return 1, math.floor(tonumber(cars) or 0), math.floor(tonumber(moved) or 0)
end
-- an AI traffic car (marked or pending), for the old driving records and idle-car removal above G
function esRpAI(pid, vid)
  local ok, r = pcall(function() return G.rp.c.on and G.rp.isAI(tonumber(pid), tonumber(vid)) end)
  return (ok and r) and true or false
end

-- ---- police stops and arrests
-- /pullover (alias /po) starts a stop of a driver within stop_radius: the driver has stop_secs to stop (5 km/h or
-- less with the officer within 30 m: "held"); then /ticket credits or /release ends it, and a wanted driver can be
-- arrested. Not stopping in time, getting 150 m away or driving off over 20 km/h is fleeing (wanted +1) - only when
-- the driver's helper mod said hello this visit (so the countdown was on screen) and the car's own clock moved
-- during the stop; a car whose clock stands still (paused game, alt-tab, loading) gets the deadline moved on.
-- Arrest (any wanted driver, stop or not; the cops-and-robbers rule): an officer on duty within catch m, the driver
-- at most 20 km/h, held hold seconds by the driver's car clock. Speeds here are what the car really moved
-- (G.moved), the game's own word only when the same packet is looked at twice.
-- R.stop[driver pid] = { cop, st = "stop"|"held", at, dl (deadline), act (held since), tim0/tim/secTim (the car
-- clock at the start, the highest seen, at the last second), moved, ext (seconds the deadline moved on), p0/c0 (where
-- the driver's and the officer's cars were when the stop began) }

-- the car the rules look at for a player: the one they drive (the last of their cars seen moving over 5 km/h), else
-- the first one in the last look (AI cars are never in G.cars). A parked second car is never the one watched.
function G.rp.car(pid)
  local d = G.rp.drive[pid]
  return (d ~= nil and G.carOf(pid, d)) or G.carOf(pid)
end

-- each fresh look, first: the car each player drives (their fastest car over 5 km/h; a stopped car stays theirs)
function G.rp.driveTick()
  local R, best = G.rp, {}
  for _, c in ipairs(G.cars) do
    local v = R.kmh(c)
    if v > 5 and (not best[c.pid] or v > best[c.pid].v) then best[c.pid] = { vid = c.vid, v = v } end
  end
  for pid, b in pairs(best) do R.drive[pid] = b.vid end
end

-- how fast a car goes: what it really moved by its own clock; the game's word only for a packet seen twice
function G.rp.kmh(c) return G.moved(c) or c.kmh or 0 end

function G.rp.pairKey(cop, sp) return G.pname(cop):lower() .. "\t" .. G.pname(sp):lower() end

-- the stop this officer runs (a held one first, then the nearest), as driver pid and the stop; nil when none
function G.rp.copStop(cop, heldOnly)
  local R = G.rp
  local cc = R.car(cop)
  local bp, bs, br
  for sp, s in pairs(R.stop) do
    if s.cop == cop and (not heldOnly or s.st == "held") then
      local sc = R.car(sp)
      local rank = (s.st == "held" and 0 or 1e9) + ((cc and sc) and G.dist(cc, sc) or 1e8)
      if not br or rank < br then bp, bs, br = sp, s, rank end
    end
  end
  return bp, bs
end

-- a released or ticketed stop: the officer waits 120 s before stopping this driver again
function G.rp.endFree(sp)
  local R = G.rp
  local s = R.stop[sp]
  if not s then return end
  R.stop[sp] = nil
  R.pairT[R.pairKey(s.cop, sp)] = os.time()
end

-- not stopping: wanted +1 with proof the driver could know (hello and a moving car clock), else the stop just ends
function G.rp.flee(sp, s)
  local R = G.rp
  R.stop[sp] = nil
  if R.hello[sp] and s.moved then
    R.fledAt[sp] = os.time()
    R.wantUp(sp, "flee")
    say(s.cop, string.format("%s didn't stop - they're wanted now.", G.pname(sp)))
  else
    say(sp, "The stop ended.")
    say(s.cop, "The stop ended.")
  end
end

-- /pullover [name]: the named driver, else the nearest roleplay driver within stop_radius
function G.rp.pullCmd(id, arg)
  local R, c, now = G.rp, G.rp.c, os.time()
  if not R.duty[id] then say(id, "Only police on duty can pull drivers over.") return 1 end
  local cc = R.car(id)
  if not cc then say(id, "Spawn a car first.") return 1 end
  local t = R.poAt[id]
  if t and now >= t and now - t < 30 then say(id, string.format("Wait %d seconds before the next stop.", 30 - (now - t))) return 1 end
  local mine = 0
  for _, s in pairs(R.stop) do if s.cop == id then mine = mine + 1 end end
  if mine >= 2 then say(id, "You're already running two stops.") return 1 end
  local tp, tc, d
  local q = trim(arg or "")
  if q ~= "" then
    local shown = U.plain(G.job.cut(q, 32))
    local pid, err = findPlayer(q)
    if err then say(id, string.format("More than one player matches %s - type more of the name.", shown)) return 1 end
    if pid == nil then say(id, string.format("No player called %s is online.", shown)) return 1 end
    if pid == id or R.duty[pid] then say(id, "You can't pull over police on duty.") return 1 end
    if R.isBg(pid) then say(id, string.format("%s can't be stopped right now.", G.pname(pid))) return 1 end
    if R.stop[pid] then say(id, string.format("%s is already being stopped.", G.pname(pid))) return 1 end
    tc = R.car(pid)
    if not tc or not R.ok(pid) or R.jailed(pid) then say(id, string.format("%s can't be stopped right now.", G.pname(pid))) return 1 end
    d = G.dist(cc, tc)
    if d > c.stop_radius then
      say(id, string.format("%s is too far away (%d m) - get within %d m.", G.pname(pid), math.floor(d), c.stop_radius))
      return 1
    end
    tp = pid
  else
    for pid in pairs(players()) do
      if pid ~= id and not R.duty[pid] and not R.stop[pid] and not R.jailed(pid) and R.ok(pid) and not R.isBg(pid) then
        local x = R.car(pid)
        local dx = x and G.dist(cc, x)
        if dx and dx <= c.stop_radius and (not d or dx < d) then tp, tc, d = pid, x, dx end
      end
    end
    if not tp then say(id, string.format("Nobody to pull over within %d m.", c.stop_radius)) return 1 end
  end
  local tname = G.pname(tp)
  local key = R.pairKey(id, tp)
  local pt = R.pairT[key]
  if pt and now >= pt and now - pt < 120 then say(id, string.format("Wait %d seconds before the next stop.", 120 - (now - pt))) return 1 end
  local list = {}
  for _, x in ipairs(R.pairs[key] or {}) do if now >= x and now - x < 3600 then list[#list + 1] = x end end
  R.pairs[key] = list
  if #list >= 3 and R.lvl(tname:lower()) == 0 then say(id, string.format("You've stopped %s enough this hour.", tname)) return 1 end
  list[#list + 1] = now
  R.poAt[id] = now
  R.stop[tp] = { cop = id, st = "stop", at = now, dl = now + c.stop_secs, act = now, tim0 = tc.tim, tim = tc.tim, moved = false, ext = 0,
                 p0 = { x = tc.x, y = tc.y, z = tc.z }, c0 = { x = cc.x, y = cc.y, z = cc.z } }
  say(tp, string.format("Police! %s is pulling you over - stop within %d seconds.", G.pname(id), c.stop_secs))
  say(id, string.format("You're pulling %s over. Stay close.", tname))
  event("rpstop", string.format(',"cop":"%s","name":"%s"', jsonEscape(G.pname(id)), jsonEscape(tname)))
  return 1
end

-- /ticket credits: only for a held stop. With credits only after an offence the server saw in the last 15 minutes
-- (or a wanted driver, or ticket_free=on), at most 4 an hour per officer; else a warning. Nobody receives it.
function G.rp.ticketCmd(id, arg)
  local R, c, now = G.rp, G.rp.c, os.time()
  local sp = R.copStop(id, true)
  if not sp then say(id, "You have no stopped driver.") return 1 end
  local top = math.max(1, c.ticket_max)
  local n = tonumber(tostring(arg or ""):match("^%s*(%d+)%s*$") or "")
  if not n or n < 1 or n > top then say(id, string.format("Use /ticket and a number of credits, up to %d.", top)) return 1 end
  local cname, sname = G.pname(id), G.pname(sp)
  local l, cl = sname:lower(), cname:lower()
  local o = R.offAt[l]
  local onRecord = c.ticket_free or R.lvl(l) > 0 or (o ~= nil and now >= o and now - o <= 900)
  local money = c.ticket_max > 0 and onRecord and G.eco.on() and not G.isGuest(sp)
  local list = {}
  for _, x in ipairs(R.tix[cl] or {}) do if now >= x and now - x < 3600 then list[#list + 1] = x end end
  R.tix[cl] = list
  if money and #list >= 4 then say(id, "You've given the most tickets for this hour.") return 1 end
  R.endFree(sp)
  if not onRecord then
    say(id, "No offence on record - this is a warning.")
    say(sp, string.format("%s gave you a warning.", cname))
    return 1
  end
  local taken = money and R.charge(sp, n, "ticket", cname) or nil
  if taken and taken > 0 then                    -- only credits really taken count as a ticket (a broke driver: a warning)
    list[#list + 1] = now
    say(sp, string.format("%s gave you a ticket of %d credits.", cname, taken))
  else
    say(sp, string.format("%s gave you a warning.", cname))
  end
  say(id, "Ticket given.")
  return 1
end

function G.rp.releaseCmd(id)
  local R = G.rp
  local sp = R.copStop(id)
  if not sp then say(id, "You have no stopped driver.") return 1 end
  R.endFree(sp)
  say(id, string.format("Released %s.", G.pname(sp)))
  say(sp, "You're free to go.")
  return 1
end

-- each fresh look: stopped, fled, drove off, or nothing done for 120 s (released)
function G.rp.stopTick(now)
  local R = G.rp
  for sp, s in pairs(R.stop) do
    local sc, cc = R.car(sp), R.car(s.cop)
    if sc then
      if sc.tim > s.tim then s.tim = sc.tim end
      if sc.tim > s.tim0 then s.moved = true end
    end
    local d = (sc and cc) and G.dist(sc, cc) or nil
    local v = sc and R.kmh(sc)
    if s.st == "stop" then
      if v and v <= 5 and d and d <= 30 then
        s.st, s.act = "held", now
        say(s.cop, string.format("%s stopped. Use /ticket credits, /arrest waits for a wanted driver, or /release.", G.pname(sp)))
        say(sp, "You stopped. Wait for the officer.")
      elseif now >= s.dl or (d and d > 150) then
        -- only a driver who is still moving fled; one who stopped where the officer never came close (or an
        -- officer with no car) is not made wanted: the stop just ends. Over 150 m apart counts only when the
        -- driver's own car opened the gap (it moved further from where the stop began than the officer's did): an
        -- officer who drives off never makes a braking driver wanted.
        local own = not (d and d > 150) or not (s.p0 and s.c0) or G.dist(sc, s.p0) > G.dist(cc, s.c0)
        if v and v > 5 and cc and own then
          R.flee(sp, s)
        else
          R.stop[sp] = nil
          say(sp, "The stop ended.")
          say(s.cop, "The stop ended.")
        end
      end
    elseif v and v > G.CNR_SLOW then
      R.flee(sp, s)
    elseif now < s.act or now - s.act >= 120 then
      R.endFree(sp)
      say(s.cop, string.format("Released %s.", G.pname(sp)))
      say(sp, "You're free to go.")
    end
  end
end

-- once a second: a busy or lost player or an officer off duty ends the stop; a new map ends every stop; while the
-- driver's car clock stands still (or there is no car) the deadline moves on, for at most 2 minutes
function G.rp.stopSecond(now, dt)
  local R = G.rp
  local map = currentMap()
  if R.map ~= nil and R.map ~= map then R.stop, R.hold = {}, {} end
  R.map = map
  for sp, s in pairs(R.stop) do
    if G.pname(sp) == "" or G.pname(s.cop) == "" or not R.duty[s.cop] or R.busy(sp) or R.busy(s.cop) then
      R.stop[sp] = nil
      say(sp, "The stop ended.")
      say(s.cop, "The stop ended.")
    elseif s.st == "stop" then
      local sc = R.car(sp)
      local t = sc and sc.tim
      if s.secTim and (not t or t <= s.secTim) then s.dl, s.ext = s.dl + dt, s.ext + dt end
      s.secTim = t or s.secTim or -1
      if s.ext > 120 then
        R.stop[sp] = nil
        say(sp, "The stop ended.")
        say(s.cop, "The stop ended.")
      end
    end
  end
end

-- each fresh look: a wanted driver (not busy) held slow next to an officer on duty for hold seconds is arrested
function G.rp.arrestTick(now)
  local R, c = G.rp, G.rp.c
  local cops = {}
  for cp in pairs(R.duty) do
    local cc = R.ok(cp) and R.car(cp)
    if cc then cops[#cops + 1] = { pid = cp, c = cc } end
  end
  for pid in pairs(players()) do
    local sc = R.lvl(G.pname(pid):lower()) > 0 and not R.duty[pid] and R.ok(pid) and R.car(pid)
    local h, holder = R.hold[pid], nil
    if sc and R.kmh(sc) <= G.CNR_SLOW then
      for _, cp in ipairs(cops) do
        if cp.pid ~= pid and G.dist(sc, cp.c) <= c.catch and (not holder or (h and cp.pid == h.cop)) then holder = cp end
      end
    end
    if not holder then
      R.hold[pid] = nil
    elseif not h or h.cop ~= holder.pid or sc.tim < h.since then
      R.hold[pid] = { cop = holder.pid, since = sc.tim }
    elseif sc.tim - h.since >= c.hold then
      R.arrest(holder.pid, pid, now)
    end
  end
end

-- the arrest: fine_arrest x level (G.eco.charge, the hourly cap), wanted 0, the driver's own game holds the car
-- jail seconds (esRpFz), the officer gets cop_reward out of what was really taken (0 taken: nothing), at most once
-- per officer and driver in 30 minutes, never for a guest; the daily games limit applies (G.eco.pay "games").
-- The arrest is an rparrest event (one row in the dashboard's "Last 24 hours" list). Nothing counts arrests per
-- officer: there is no G.bump "arrests" (stats.tsv keeps its 7 columns; the spec's count is left for a later version).
function G.rp.arrest(cop, sp, now)
  local R, c = G.rp, G.rp.c
  local cname, sname = G.pname(cop), G.pname(sp)
  local l = sname:lower()
  local lvl = R.lvl(l)
  R.hold[sp], R.stop[sp], R.want[l] = nil, nil, nil
  local fine = c.fine_arrest * lvl
  local taken = fine > 0 and R.charge(sp, fine, "arrest", cname) or nil
  if c.jail > 0 then
    R.jail[sp] = { at = now, till = now + c.jail }
    if MP.TriggerClientEvent then MP.TriggerClientEvent(sp, "esRpFz", string.format("%d", c.jail)) end
  end
  say(-1, string.format("%s arrested %s!", cname, sname))
  if taken and taken > 0 then
    say(sp, string.format("You're under arrest: %d credits fine. Your car is held for %d seconds.", taken, c.jail))
  else
    say(sp, string.format("You're under arrest. Your car is held for %d seconds.", c.jail))
  end
  local paid = 0
  if taken and taken > 0 and c.cop_reward > 0 and not G.isGuest(sp) then
    local key = cname:lower() .. "\t" .. l
    local t = R.paid[key]
    if not (t and now >= t and now - t < 1800) then
      R.paid[key] = now
      paid = G.eco.pay(cname, math.min(c.cop_reward, taken), "games", "arrest")
    end
  end
  event("rparrest", string.format(',"cop":"%s","name":"%s","lvl":%d,"n":%d,"r":%d', jsonEscape(cname), jsonEscape(sname),
    lvl, taken or 0, paid or 0))
end

-- ---- ramming (experimental, ram=on). Each player's helper mod reports a crash of its OWN car with another player's
-- car (esRpUp kind "hit"). One report is never enough: only when both games name each other within 3 s, both cars
-- are on the server's look, neither is an AI car, neither player is busy, and the server's own positions put the
-- two cars within 12 m of each other in the last 8 s, is it a ram. At fault: the car that was clearly faster in
-- those seconds (the server's speed, G.trapSpeed: at least 25 km/h and 1.5 times the other); else it was only
-- contact (logged, no fine). An officer on duty hitting the driver of their own stop or a wanted driver is a PIT
-- (no fine). The first ram in 10 minutes is a warning; the next ones cost fine_ram and raise the wanted level.
-- R.hist: the last 8 s of looks, each { t, cars = { "pid:vid" = { x, y, z, v } } } (only while ram=on)
function G.rp.ramLook(now)
  local R = G.rp
  local look = { t = now, cars = {} }
  for _, car in ipairs(G.cars) do
    if not R.isAI(car.pid, car.vid) then
      look.cars[car.key] = { x = car.x, y = car.y, z = car.z, v = G.trapSpeed(car) or 0 }
    end
  end
  local keep = {}
  for _, h in ipairs(R.hist) do if now >= h.t and now - h.t <= 8 then keep[#keep + 1] = h end end
  keep[#keep + 1] = look
  while #keep > 64 do table.remove(keep, 1) end
  R.hist = keep
end

-- a car the player has right now (MP.GetPlayerVehicles), not an AI car
function G.rp.hasCar(pid, vid)
  local ok, vs = pcall(MP.GetPlayerVehicles, pid)
  if not ok or type(vs) ~= "table" or G.rp.isAI(pid, vid) then return false end
  for v in pairs(vs) do if tostring(v) == tostring(vid) then return true end end
  return false
end

-- one game's report: its own car (pid, ov) hit another player's car (tp, tv) at s km/h (its own word, only kept)
function G.rp.hit(pid, data)
  local R, now = G.rp, os.time()
  if not R.c.ram then return end
  local op, ov, tp, tv, s = data:match('^{"k":"hit","o":"(%d+)%-(%d+)","v":"(%d+)%-(%d+)","s":(%d+)}$')
  op, ov, tp, tv, s = tonumber(op), tonumber(ov), tonumber(tp), tonumber(tv), tonumber(s)
  if not s or s > 400 or op ~= pid or tp == pid then return end
  if G.pname(tp) == "" or not R.ok(tp) or not R.hasCar(pid, ov) or not R.hasCar(tp, tv) then return end
  local mine, theirs = pid .. ":" .. ov, tp .. ":" .. tv
  local pk = mine < theirs and (mine .. "|" .. theirs) or (theirs .. "|" .. mine)
  local done = R.hitDone[pk]
  if done and now >= done and now - done <= 10 then return end      -- this crash was judged already
  local other = R.hits[theirs .. "|" .. mine]
  if other and now >= other.t and now - other.t <= 3 then
    R.hits[theirs .. "|" .. mine], R.hitDone[pk] = nil, now
    R.ram2(pid, ov, tp, tv, now)
    return
  end
  local n = 0
  for _ in pairs(R.hits) do n = n + 1 end
  if n < 200 then R.hits[mine .. "|" .. theirs] = { t = now, a = pid, b = tp, ka = mine, kb = theirs } end
end

-- the cars of two players within 12 m of each other on the same look (the last 8 s), and each one's speed when they
-- first came that close (the top of that look and the looks just before and after it: the speeds of the impact, not
-- of driving seconds earlier and not of the standstill after it; a car's first look has no speed yet)
function G.rp.ramSeen(ka, kb)
  local both = {}
  for _, h in ipairs(G.rp.hist) do
    local a, b = h.cars[ka], h.cars[kb]
    if a and b then both[#both + 1] = { a, b } end
  end
  for i, x in ipairs(both) do
    if G.dist(x[1], x[2]) <= 12 then
      local va, vb = 0, 0
      for j = math.max(1, i - 1), math.min(#both, i + 1) do
        va, vb = math.max(va, both[j][1].v), math.max(vb, both[j][2].v)
      end
      return true, va, vb
    end
  end
  return false, 0, 0
end

-- both games reported the same crash
function G.rp.ram2(a, av, b, bv, now)
  local R = G.rp
  local ka, kb = a .. ":" .. av, b .. ":" .. bv
  if not (R.ok(a) and R.ok(b) and G.carOf(a, av) and G.carOf(b, bv)) then return end
  local close, va, vb = R.ramSeen(ka, kb)
  if not close then return end                     -- the server never saw the two cars together: not confirmed
  local rammer, victim
  if va >= 25 and va >= 1.5 * vb then rammer, victim = a, b
  elseif vb >= 25 and vb >= 1.5 * va then rammer, victim = b, a end
  if rammer and R.duty[rammer] then                -- a PIT by an officer: the own stop's driver or a wanted driver
    local s = R.stop[victim]
    if (s and s.cop == rammer) or R.lvl(G.pname(victim):lower()) > 0 then rammer = nil end
  end
  if not rammer then
    event("rpcontact", string.format(',"a":"%s","b":"%s","sides":2', jsonEscape(G.pname(a)), jsonEscape(G.pname(b))))
    return
  end
  R.ramFault(rammer, victim, now)
end

function G.rp.ramFault(pid, victim, now)
  local R, c = G.rp, G.rp.c
  local name, vname = G.pname(pid), G.pname(victim)
  local l = name:lower()
  R.offence(l, now)
  local w = R.ram[l]
  R.ram[l] = now
  if not (w and now >= w and now - w < 600) then   -- the first one in 10 minutes: a warning
    say(pid, string.format("Contact with %s - drive carefully. Next time it's a fine.", vname))
    event("rpram", string.format(',"name":"%s","other":"%s","n":0,"warn":1', jsonEscape(name), jsonEscape(vname)))
    return
  end
  local taken = c.fine_ram > 0 and R.charge(pid, c.fine_ram, "ramming") or nil
  if taken and taken > 0 then say(pid, string.format("Ramming %s: %d credits fine.", vname, taken))
  else say(pid, string.format("Ramming %s: this is a warning.", vname)) end
  R.wantUp(pid, "ram")
  event("rpram", string.format(',"name":"%s","other":"%s","n":%d,"warn":0', jsonEscape(name), jsonEscape(vname), taken or 0))
end

-- once a second: a report the other game never matched in 3 s is logged as one-sided contact (never a fine)
function G.rp.hitsTick(now)
  local R = G.rp
  for k, h in pairs(R.hits) do
    if now < h.t or now - h.t > 3 then
      R.hits[k] = nil
      -- (only when the server saw the two cars close: a made-up report about a car far away fills no log)
      if G.pname(h.a) ~= "" and G.pname(h.b) ~= "" and h.ka and R.ramSeen(h.ka, h.kb) then
        event("rpcontact", string.format(',"a":"%s","b":"%s","sides":1', jsonEscape(G.pname(h.a)), jsonEscape(G.pname(h.b))))
      end
    end
  end
  for k, t in pairs(R.hitDone) do if now < t or now - t > 10 then R.hitDone[k] = nil end end
end

-- esRpUp: what a player's helper mod reports. Kinds: "hit" (ramming), "ai" (its AI cars, G.rp.aiUp), "pur" (the AI
-- patrol's pursuit of its own car, G.rp.purUp). Anything odd is dropped without a word: too long (300 bytes), roleplay off,
-- a player still in the bot check, busy or held by the server rules, more than 5 in 10 s (one log line a minute).
function G.rp.up(pid, data)
  local R, now = G.rp, os.time()
  pid = tonumber(pid)
  if not pid or type(data) ~= "string" or #data > 300 then return end
  if pendingV[pid] or G.pname(pid) == "" or not R.on() then return end
  local list = {}
  for _, t in ipairs(R.upAt[pid] or {}) do if now >= t and now - t < 10 then list[#list + 1] = t end end
  R.upAt[pid] = list
  if #list >= 5 then
    local t = R.upLog[pid]
    if not (t and now >= t and now - t < 60) then
      R.upLog[pid] = now
      print("EasyServerStats: too many roleplay reports from player " .. pid .. " - dropped")
    end
    return
  end
  list[#list + 1] = now
  if not R.ok(pid) then return end
  if data:sub(1, 13) == '{"k":"hit","o' then R.hit(pid, data)
  elseif data:sub(1, 13) == '{"k":"ai","v"' then R.aiUp(pid, data)
  elseif data:sub(1, 13) == '{"k":"pur","a' then R.purUp(pid, data) end
end

-- ---- on screen: the roleplay panel (esHud kind "rp", the lowest priority) and the tags over the cars
-- role "cop" or "civ"; st: duty (an officer with no stop), stop/held (both sides of a stop; who = the other one,
-- left = seconds to stop), fled (10 s after fleeing), jail (left = seconds held), free; lvl = the own wanted level
-- (an officer: the level of the driver in who); lim = the speed limit where the car is (0 none); rl = resets left
-- this hour (99: no limit to show); cops = police on duty. An officer's who is the driver of the stop, else the
-- nearest wanted driver, with n = the distance (m, in steps of 10) and lead = the direction (north, north-east..).
-- held/need: an arrest being held (seconds of the driver's car clock / needed).
function G.rp.hud(pid)
  local R, c, now = G.rp, G.rp.c, os.time()
  if not c.on or not R.ok(pid) then return nil end
  local l = G.pname(pid):lower()
  local car = R.car(pid)
  local z = car and R.zoneAt(car)
  local p = { k = "rp", role = R.duty[pid] and "cop" or "civ", cops = R.copsOn(),
              lim = math.min(300, z and z.lim or c.limit_all) }
  local used = 0                                 -- this hour's resets (counted, the list is left as it is)
  for _, t in ipairs(R.resets[l] or {}) do if now >= t and now - t < 3600 then used = used + 1 end end
  p.rl = (c.reset_cost == 0 and c.resets_block == 0) and 99 or math.max(0, math.min(99, c.resets_free - used))
  if R.duty[pid] then
    local target, s = R.copStop(pid)
    p.st = s and s.st or "duty"
    if s and s.st == "stop" then p.left = math.max(0, s.dl - now) end
    if not s then
      local bd
      for o in pairs(players()) do
        local oc = o ~= pid and car and R.lvl(G.pname(o):lower()) > 0 and R.ok(o) and R.car(o)
        local d = oc and G.dist(car, oc)
        if d and (not bd or d < bd) then target, bd = o, d end
      end
    end
    p.lvl = 0
    if target then
      local tc = R.car(target)
      p.who, p.lvl = G.pname(target), R.lvl(G.pname(target):lower())
      if car and tc then p.n, p.lead = math.min(999, math.floor(G.dist(car, tc) / 10 + 0.5) * 10), G.compass(car, tc) end
    end
    for sp, h in pairs(R.hold) do
      local sc = h.cop == pid and R.car(sp)
      if sc then p.who, p.lvl, p.held, p.need = G.pname(sp), R.lvl(G.pname(sp):lower()), math.max(0, sc.tim - h.since), c.hold break end
    end
    return p
  end
  p.lvl = R.lvl(l)
  local s, f = R.stop[pid], R.fledAt[pid]
  if R.jailed(pid) then
    p.st, p.left = "jail", math.max(0, R.jail[pid].till - now)
  elseif s then
    p.st, p.who = s.st, G.pname(s.cop)
    if s.st == "stop" then p.left = math.max(0, s.dl - now) end
  elseif f and now >= f and now - f < 10 then
    p.st = "fled"
  else
    p.st = "free"
  end
  local h = R.hold[pid]
  if h and car then p.held, p.need, p.who = math.max(0, car.tim - h.since), c.hold, G.pname(h.cop) end
  return p
end

-- "cop" over the cars of officers on duty, "wanted" over wanted drivers; players in a round keep the round's tags
function G.rp.tagList()
  local R = G.rp
  local list = {}
  for _, car in ipairs(G.cars) do
    if R.ok(car.pid) then
      local r = R.duty[car.pid] and "cop" or (R.lvl(G.pname(car.pid):lower()) > 0 and "wanted") or nil
      if r then list[#list + 1] = { v = car.pid .. "-" .. car.vid, r = r } end
    end
  end
  for _, car in ipairs(R.ai.cars) do                -- "AI" over the reported AI cars (they are not in G.cars)
    if R.ai.mark[car.key] then list[#list + 1] = { v = car.pid .. "-" .. car.vid, r = "ai" } end
  end
  table.sort(list, function(a, b) return a.v < b.v end)
  local out = {}
  for i, x in ipairs(list) do out[i] = G.json(x) end
  return table.concat(out, ",")
end

-- ---- the helper mod: esRp, the full object every time, sent on hello and when it changed (never the same twice).
-- b = this player's reset keys blocked (resets_block); hw = watch the own car for crashes (ram=on); ai = AI cars this
-- player's game drives (0..12); pol = one of them is a police car that chases this player (AI patrol, G.rp.polOf;
-- 0 unless ai >= 1); gh (ghosting) is not built and stays 0.
function G.rp.state(pid)
  local R = G.rp
  local b = (R.c.on and R.c.resets_block > 0 and R.blk[G.pname(pid):lower()]) and 1 or 0
  local hw = (R.c.on and R.c.ram) and 1 or 0
  local ai = math.max(0, math.min(12, math.floor(R.aiEff(pid))))
  local pol = (ai >= 1 and R.polOf(pid) == 1) and 1 or 0
  return string.format('{"b":%d,"ai":%d,"pol":%d,"hw":%d,"gh":%d}', b, ai, pol, hw, 0)
end

function G.rp.send(pid)
  local R = G.rp
  if not MP.TriggerClientEvent or not R.hello[pid] then return end
  local s = R.state(pid)
  if R.sent[pid] == s then return end
  R.sent[pid] = s
  MP.TriggerClientEvent(pid, "esRp", s)
end

function G.rp.hi(id)
  if type(id) ~= "number" or not MP.GetPlayerName(id) then return end
  local R, t = G.rp, os.time()
  if R.hello[id] and math.abs(t - R.hello[id]) < 5 then return end   -- at most every 5 s per player
  R.hello[id], R.sent[id] = t, nil
  R.send(id)
end

-- ---- the timer
function G.rp.second(now, dt)
  local R, c = G.rp, G.rp.c
  R.wantTick(dt)
  for pid in pairs(R.duty) do                    -- a game, a job or a lost name ends duty
    if G.pname(pid) == "" then R.duty[pid] = nil elseif R.busy(pid) then R.offDuty(pid) end
  end
  R.stopSecond(now, dt)
  R.hitsTick(now)
  local okAi, errAi = pcall(R.aiTick, now)
  if not okAi then R.oops(errAi) end
  for pid, p in pairs(R.rep) do                  -- a /repair or /tp whose reset never came: counted by the command
    if now < p.t or now - p.t > 3 then
      R.rep[pid] = nil
      if G.pname(pid) ~= "" then
        for _ = 1, (p.n or 1) do R.countReset(pid, p.vid, p.why) end
      end
    end
  end
  for l in pairs(R.blk) do                       -- the keys come back once the hour's count is under the limit
    if c.resets_block == 0 or #R.recent(l, now) < c.resets_block then
      R.blk[l] = nil
      local pid = G.pidOf(l)
      if pid ~= nil then say(pid, "Resetting is back on for you.") R.send(pid) end
    end
  end
  if math.abs(now - R.pruneT) >= 60 then R.pruneT = now R.prune(now) end
end

-- a name nobody has used for 30 minutes is forgotten; never more than 1000 names kept
function G.rp.forget(l)
  local R = G.rp
  R.gone[l], R.want[l], R.resets[l], R.fines[l], R.offAt[l], R.blk[l], R.capAt[l], R.wsAt[l] = nil, nil, nil, nil, nil, nil, nil, nil
  R.owe[l], R.ram[l] = nil, nil                  -- (an officer's tickets of the hour stay: prune keeps only this hour's)
end

function G.rp.prune(now)
  local R = G.rp
  local online, list = {}, {}
  for pid in pairs(players()) do online[G.pname(pid):lower()] = true end
  for l, t in pairs(R.gone) do
    if online[l] then R.gone[l] = nil
    elseif now < t or now - t > 1800 then R.forget(l)
    else list[#list + 1] = { l, t } end
  end
  if #list > R.MAX.keep then
    table.sort(list, function(a, b) return a[2] < b[2] end)
    for i = 1, #list - R.MAX.keep do R.forget(list[i][1]) end
  end
  for _, tbl in ipairs({ R.want, R.resets, R.fines }) do       -- rows of names that were never online here (safety)
    for l in pairs(tbl) do if not online[l] and not R.gone[l] then R.forget(l) end end
  end
  for k, t in pairs(R.tkt) do if now < t or now - t >= 60 then R.tkt[k] = nil end end
  for k, t in pairs(R.wsAt) do if now < t or now - t >= 60 then R.wsAt[k] = nil end end
  for k, t in pairs(R.capAt) do if now < t or now - t >= 3600 then R.capAt[k] = nil end end
  for k, t in pairs(R.offAt) do if now < t or now - t > 900 then R.offAt[k] = nil end end
  for k, t in pairs(R.resetAt) do if now < t or now - t > 10 then R.resetAt[k] = nil end end
  for k, t in pairs(R.jumpAt) do if now < t or now - t > 10 then R.jumpAt[k] = nil end end
  for k, t in pairs(R.fledAt) do if now < t or now - t > 60 then R.fledAt[k] = nil end end
  for k, t in pairs(R.poAt) do if now < t or now - t >= 30 then R.poAt[k] = nil end end
  for k, t in pairs(R.pairT) do if now < t or now - t >= 120 then R.pairT[k] = nil end end
  for k, t in pairs(R.paid) do if now < t or now - t >= 1800 then R.paid[k] = nil end end
  for k, t in pairs(R.ram) do if now < t or now - t >= 600 then R.ram[k] = nil end end
  for k, t in pairs(R.aiArr) do if now < t or now - t >= 120 then R.aiArr[k] = nil end end
  for k, t in pairs(R.evAt) do if now < t or now - t >= 60 then R.evAt[k] = nil end end
  for k, t in pairs(R.dutySaid) do if now < t or now - t >= 300 then R.dutySaid[k] = nil end end
  for k, list in pairs(R.upAt) do if G.pname(k) == "" or #list == 0 then R.upAt[k], R.upLog[k] = nil, nil end end
  for k, j in pairs(R.jail) do if now < j.at or now >= j.till then R.jail[k] = nil end end
  for _, tbl in ipairs({ R.pairs, R.tix }) do                  -- lists of times: only this hour's
    for k, list in pairs(tbl) do
      local keep = {}
      for _, t in ipairs(list) do if now >= t and now - t < 3600 then keep[#keep + 1] = t end end
      tbl[k] = #keep > 0 and keep or nil
    end
  end
end

-- ---- leaving and joining
function G.rp.left(id)
  local R, now = G.rp, os.time()
  local l = G.pname(id):lower()
  if R.c.on and l ~= "" then R.gone[l] = now end
  -- a driver who leaves during a stop pays nothing (a game crash must not cost credits that can't come back): the
  -- wanted level goes up by one instead, kept by name like every wanted level and said when they come back. Only
  -- when the driver's helper mod said hello (it showed the stop on screen), as for not stopping. A driver the AFK
  -- kick dropped (they stood still, as told) is not made wanted either.
  local s = R.stop[id]
  if s and R.c.on and l ~= "" then
    say(s.cop, string.format("%s left during the stop.", G.pname(id)))
    local afk = G.afk and G.afk.p and G.afk.p[id]
    if R.hello[id] and not (afk and afk.gone) then
      R.stop[id] = nil
      R.wantUp(id, "left")
      R.owe[l] = true
    end
  end
  R.duty[id], R.dutyAt[id], R.hello[id], R.sent[id], R.seen[id], R.noneAt[id], R.rep[id], R.stamp[id] = nil, nil, nil, nil, nil, nil, nil, nil
  R.hold[id], R.jail[id], R.fledAt[id], R.poAt[id], R.upAt[id], R.upLog[id], R.drive[id] = nil, nil, nil, nil, nil, nil, nil
  for sp, h in pairs(R.hold) do if h.cop == id then R.hold[sp] = nil end end
  for sp, x in pairs(R.stop) do                  -- an officer's stops end; a driver's stop goes
    if x.cop == id then R.stop[sp] = nil say(sp, "The stop ended.") end
  end
  R.stop[id] = nil
  local pre = tostring(id) .. ":"
  for _, tbl in ipairs({ R.look, R.resetAt, R.jumpAt }) do
    for k in pairs(tbl) do if k:sub(1, #pre) == pre then tbl[k] = nil end end
  end
  R.aiLeft(id)
end

function G.rp.back(id)
  local R = G.rp
  R.seen[id], R.noneAt[id] = nil, nil        -- the first car after joining is free
  R.aiBack(id)
  local l = G.pname(id):lower()
  if l ~= "" then R.gone[l] = nil end          -- wanted levels and counts were kept by name
  if l ~= "" and R.owe[l] then                 -- left during a police stop last time
    R.owe[l] = nil
    if R.c.on and R.lvl(l) > 0 then say(id, string.format("You left during a police stop - you're wanted (level %d).", R.lvl(l))) end
  end
end

-- ---- chat: /duty, /zone, /zones, /rp. nil (not ours) while roleplay is off, so another plugin's command still works.
function G.rp.zonesCmd(id)
  local R = G.rp
  if R.zbad then say(id, "Speed zones are paused: the zone file is damaged.") return 1 end
  local names = {}
  for _, z in ipairs(R.zones) do if z.on then names[#names + 1] = z end end
  if #names == 0 then say(id, "No speed zones on this map.") return 1 end
  table.sort(names, function(a, b) return a.name:lower() < b.name:lower() end)
  local out = {}
  for i = 1, math.min(R.MAX.list, #names) do out[i] = names[i].name .. " " .. names[i].lim .. " km/h" end
  say(id, string.format("Speed zones here: %s", table.concat(out, ", ")))
  return 1
end

-- /zone new <name> <km/h> [radius] where the admin's car is; /zone delete <name> (zones made in the game)
function G.rp.zoneCmd(id, arg)
  local R = G.rp
  local name = G.pname(id)
  if not isAdmin(name:lower()) then say(id, "Only admins can make speed zones.") return 1 end
  local sub, rest = tostring(arg or ""):match("^(%S*)%s*(.-)$")
  sub = (sub or ""):lower()
  if sub == "delete" or sub == "remove" then
    if R.zbad then say(id, "Speed zones are paused: the zone file is damaged.") return 1 end
    local q, hit = G.job.cut(rest, 32), nil
    for _, z in ipairs(R.zones) do if z.src == "game" and q ~= "" and z.name:lower() == q:lower() then hit = z break end end
    if not hit then say(id, string.format("No zone called %s on this map.", q)) return 1 end
    local keep = {}
    for _, z in ipairs(R.zgame) do if z.id ~= hit.id then keep[#keep + 1] = z end end
    if not R.saveZones(keep) then say(id, "The zone file can't be saved right now.") return 1 end
    R.build()
    say(id, string.format("Deleted the zone %s.", hit.name))
    return 1
  end
  if sub ~= "new" then say(id, "Use /zone new name kmh, or /zone new name kmh radius (20-300 m).") return 1 end
  local zn, kmh, r = rest:match("^(.-)%s+(%d+)%s+(%d+)$")
  if not zn then zn, kmh = rest:match("^(.-)%s+(%d+)$") end
  kmh, r = U.num(kmh, 20, 250), r and U.num(r, 20, 300) or (r == nil and 60 or nil)
  zn = zn and G.job.cleanName(G.job.cut((U.plain(zn):gsub("[;,]", "")), 32))
  if not zn or not kmh or not r then say(id, "Use /zone new name kmh, or /zone new name kmh radius (20-300 m).") return 1 end
  if R.zbad then say(id, "Speed zones are paused: the zone file is damaged.") return 1 end
  local map = currentMap()
  if not G.job.okMap(map) then say(id, "The server's map isn't known, so speed zones can't be made.") return 1 end
  local p = carPos(id)
  if not p then say(id, "Spawn a car first.") return 1 end
  if esModText(id, name, zn) then return 1 end
  R.loadZones()
  if R.zbad then R.build() say(id, "Speed zones are paused: the zone file is damaged.") return 1 end
  R.build()
  local here = { x = p[1], y = p[2] }
  for _, z in ipairs(R.zones) do
    local need = math.max(r, z.r)
    if G.job.flat(z, here) < need then say(id, string.format("A zone is already within %d m of here.", need)) return 1 end
  end
  local onMap = 0
  for _, z in ipairs(R.zgame) do if z.map == map then onMap = onMap + 1 end end
  if onMap >= R.MAX.perMap or #R.zgame >= R.MAX.game then
    say(id, string.format("This map has the most zones it can take (%d).", R.MAX.perMap))
    return 1
  end
  local used = {}
  for _, z in ipairs(R.zgame) do used[z.id] = true end
  for _, z in ipairs(R.c.zone) do used[z.id] = true end
  local zid
  repeat zid = string.format("%x%04x", os.time(), math.random(0, 65535)) until not used[zid]
  local function r2(v) return tonumber(string.format("%.2f", v)) end
  local rows = {}
  for i, z in ipairs(R.zgame) do rows[i] = z end
  rows[#rows + 1] = { id = zid, name = zn, map = map, x = r2(p[1]), y = r2(p[2]), z = r2(p[3]), r = r, lim = kmh,
                      t = os.time(), by = G.job.cut(name, 60), src = "game" }
  if not R.saveZones(rows) then say(id, "The zone file can't be saved right now.") return 1 end
  R.build()
  say(id, string.format("Zone %s made here: %d km/h, %d m.", zn, kmh, r))
  return 1
end

function G.rp.status(id)
  local R = G.rp
  if R.duty[id] then
    local wanted = 0
    for pid in pairs(players()) do if R.lvl(G.pname(pid):lower()) > 0 then wanted = wanted + 1 end end
    say(id, string.format("Roleplay: you're on police duty. Police on duty: %d. Wanted drivers: %d.", R.copsOn(), wanted))
    return 1
  end
  local l = G.pname(id):lower()
  local left = math.max(0, R.c.resets_free - #R.recent(l, os.time()))
  say(id, string.format("Roleplay: wanted level %d. Resets left this hour: %d. Police on duty: %d.", R.lvl(l), left, R.copsOn()))
  return 1
end

function G.rp.cmd(id, c, arg)
  if c == "po" then c = "pullover" end
  if c ~= "duty" and c ~= "zone" and c ~= "zones" and c ~= "rp" and c ~= "pullover" and c ~= "ticket" and c ~= "release" then
    return nil
  end
  local R = G.rp
  if not R.on() then return nil end
  if c == "duty" then return R.dutyCmd(id) end
  local now = os.time()
  if R.stamp[id] and math.abs(now - R.stamp[id]) < 2 then return 1 end   -- handled: the line stays out of the chat
  R.stamp[id] = now
  if c == "zone" then return R.zoneCmd(id, arg) end
  if c == "zones" then return R.zonesCmd(id) end
  if c == "pullover" then return R.pullCmd(id, arg) end
  if c == "ticket" then return R.ticketCmd(id, arg) end
  if c == "release" then return R.releaseCmd(id) end
  if R.aiCmd(id, arg) then return 1 end
  return R.status(id)
end

-- /tp and /tpaccept: never while the police want the one who would move; otherwise the move counts as a reset.
-- /repair: counted once (by its reset when one comes within 3 s, else by the command); refused while the reset keys
-- are blocked. The car tools answer as always; this only looks at what they did.
-- (before: 1 = refused here, else the player who would move and what the tools had before; after: the move seen)
function G.rp.toolsBefore(id, c)
  local R = G.rp
  local mover = id
  if c == "tpaccept" then mover = tpReq[id] and tpReq[id].from end
  if mover == nil or not R.ok(mover) then return nil end
  local ml = G.pname(mover):lower()
  if (c == "tp" or c == "tpaccept") and (R.lvl(ml) > 0 or R.inStop(mover) or R.jailed(mover)) then
    say(mover, "You can't teleport while the police want you.")
    if c == "tpaccept" then tpReq[id] = nil end
    return 1
  end
  if (c == "repair" or c == "fix") and R.c.resets_block > 0 and R.blk[ml] then
    say(id, "Too many resets this hour - resetting is off for you for now.")
    return 1
  end
  return mover, (c == "repair" or c == "fix") and repLast[mover] or tpLast[mover]
end

function G.rp.toolsAfter(c, mover, was)
  local R = G.rp
  local now = (c == "repair" or c == "fix") and repLast[mover] or tpLast[mover]
  if c ~= "tp" and now ~= nil and now ~= was then
    local p = R.rep[mover]                       -- another one still waiting for its reset: both wait (n)
    R.rep[mover] = { t = os.time(), vid = firstVehicle(mover), why = (c == "tpaccept") and "tp" or "repair",
                     n = math.min(10, (p and p.n or 0) + 1) }
  end
end

function G.rp.tools(id, name, message, c, cmd, arg)
  local ok, mover, was = pcall(G.rp.toolsBefore, id, c)
  if not ok then G.rp.oops(mover) mover = nil end
  if mover == 1 then return 1 end
  local r = G.prev.rpChat(id, name, message, cmd, arg)
  if mover ~= nil then
    local fine, err = pcall(G.rp.toolsAfter, c, mover, was)
    if not fine then G.rp.oops(err) end
  end
  return r
end

-- ---- hooked into the handlers above (the chat after mute, the bot check and the anti-spam). The chat hook goes in
-- just inside the titles' esExtraChat (which calls G.prev.looksChat by name), so that one stays the outermost chat
-- layer; the server rules section below goes in the same way, outside this one.
G.prev.rpChat = G.prev.looksChat
function G.prev.looksChat(id, name, message, cmd, arg)
  if cmd then
    local c = cmd:lower()
    local ok, r = pcall(G.rp.cmd, id, c, arg)
    if not ok then G.rp.oops(r) r = nil end
    if r then return r end
    if (c == "tp" or c == "tpaccept" or c == "repair" or c == "fix") and G.rp.c.on then
      return G.rp.tools(id, name, message, c, cmd, arg)
    end
  end
  return G.prev.rpChat(id, name, message, cmd, arg)
end

function G.rp.sug(id, out)
  if not G.rp.on() then return end
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  if G.rp.allowed(id) then
    add("duty", "", "Go on or off police duty")
    add("pullover", "", "Pull over the nearest driver")
    add("ticket", "credits", "Fine a stopped driver")
    add("release", "", "Let a stopped driver go")
  end
  add("rp", "", "Your wanted level and resets left")
  add("zones", "", "Speed zones on this map")
  if isAdmin(G.pname(id):lower()) then add("zone", "new name kmh", "Admin: make a speed zone where you are") end
end
G.prev.rpSug = sug.list
function sug.list(id)
  local out = G.prev.rpSug(id)
  local ok, err = pcall(G.rp.sug, id, out)
  if not ok then G.rp.oops(err) end
  return out
end

G.prev.rpLeft = esMsgLeft
function esMsgLeft(id)
  local ok, err = pcall(G.rp.left, id)        -- before the older layers: the player's name is still known
  if not ok then G.rp.oops(err) end
  G.prev.rpLeft(id)
end

-- the join hook goes in just inside the reserved places' esOnJoined (which calls G.joinedBeforeReserved by name), so
-- the guard keeps capturing the AFK kick's join layer as the outermost one (like the server rules below)
G.prev.rpJoined = G.joinedBeforeReserved
function G.joinedBeforeReserved(id)
  G.prev.rpJoined(id)
  local ok, err = pcall(G.rp.back, id)
  if not ok then G.rp.oops(err) end
end

G.prev.rpHello = esToolsHello
function esToolsHello(id)
  G.prev.rpHello(id)
  local ok, err = pcall(G.rp.hi, id)
  if not ok then G.rp.oops(err) end
end

-- spawns and edits: a pending AI car returns before the inner layers (the vehicle rules, the credits lock, prop
-- limits, laps never see it), and the own-cars cap refuses before them; then the inner layers first (a refused car
-- never counts). The strict server rules gate stays outside this layer.
G.prev.rpSpawn = esVehSpawn
function esVehSpawn(pid, vid, data, ...)
  local okF, f = pcall(G.rp.spawnFirst, pid, vid, data)
  if not okF then G.rp.oops(f) f = nil end
  if f == 0 then return nil end
  if f == 1 then return 1 end
  local r = G.prev.rpSpawn(pid, vid, data, ...)
  if r ~= 1 then
    local ok, err = pcall(G.rp.spawned, pid, vid, data)
    if not ok then G.rp.oops(err) end
  end
  return r
end

G.prev.rpEdited = esVehEdited
function esVehEdited(pid, vid, data, ...)
  local okF, f = pcall(G.rp.editFirst, pid, vid, data)
  if not okF then G.rp.oops(f) f = nil end
  if f == 0 then return nil end
  if f == 1 then return 1 end
  local r = G.prev.rpEdited(pid, vid, data, ...)
  if r ~= 1 then
    local ok, err = pcall(G.rp.edited, pid, vid, data)
    if not ok then G.rp.oops(err) end
  end
  return r
end

-- the outermost reset layer (the server rules don't wrap resets): an AI car's reset never reaches the streaks, laps
-- or the derby
G.prev.rpReset = esOnReset
function esOnReset(pid, vid, ...)
  if G.rp.isAI(pid, vid) then return end
  local r = G.prev.rpReset(pid, vid, ...)
  local ok, err = pcall(G.rp.reset, pid, vid)
  if not ok then G.rp.oops(err) end
  return r
end

G.prev.rpDeleted = esOnDeleted
function esOnDeleted(pid, vid, ...)
  local r = G.prev.rpDeleted(pid, vid, ...)
  local ok, err = pcall(G.rp.deleted, pid, vid)
  if not ok then G.rp.oops(err) end
  return r
end

-- the look at the cars (esGameTick finds G.sample by name): AI cars out, position jumps seen. The AI cars' last
-- positions are put back for the sampler first, so it can clock them (they are never in G.last otherwise).
G.prev.rpSample = G.sample
function G.sample()
  if not G.rp.c.on then return G.prev.rpSample() end
  local old = G.last
  if next(G.rp.ai.prev) then
    local all = {}
    for k, v in pairs(old) do all[k] = v end
    for k, v in pairs(G.rp.ai.prev) do all[k] = v end
    G.last = all
  end
  G.prev.rpSample()
  local ok, err = pcall(G.rp.dropAI)
  if ok then ok, err = pcall(G.rp.jumps, old) end
  if not ok then G.rp.oops(err) end
  return G.cars
end

-- the panel on screen: a race, a game, a delivery job or lap timing still win (G.hudTick asks them first)
G.prev.rpHudLap = G.hudLap
function G.hudLap(pid)
  local p = G.prev.rpHudLap(pid)
  if p or not G.rp.c.on then return p end
  local ok, r = pcall(G.rp.hud, pid)
  if not ok then G.rp.oops(r) return nil end
  return r
end

-- the tags over the cars: the round's tags (cops and robbers, a party game) plus cop and wanted while roleplay is on
G.prev.rpTags = G.tagsJson
function G.tagsJson()
  local prev = G.prev.rpTags()
  if not G.rp.c.on then return prev end
  local ok, mine = pcall(G.rp.tagList)
  if not ok then G.rp.oops(mine) return prev end
  if mine == "" then return prev end
  if prev == "[]" then return "[" .. mine .. "]" end
  return prev:sub(1, -2) .. "," .. mine .. "]"
end

-- the timer: while roleplay is on (and anyone is online) the cars are looked at every tick; speeding, police stops
-- and arrests on each fresh look, the rest once a second. Off: roleplay.txt every 10 seconds and nothing else (an esRp change still goes out).
G.prev.rpTick = esGameTick
function esGameTick(fromPlayer)
  if fromPlayer ~= nil then return end
  local R, now = G.rp, os.time()
  local ok, on = pcall(R.on)
  if not ok then R.oops(on) on = false end
  if on and next(players()) then G.needCars = true end
  local cars = G.cars
  G.tickInside("rp", G.prev.rpTick, fromPlayer)
  if on and G.cars ~= cars then
    for _, f in ipairs({ R.driveTick, R.speedTick, R.arrestTick, R.stopTick, R.aiLook }) do
      local fine, err = pcall(f, now)
      if not fine then R.oops(err) end
    end
    if R.c.ram then
      local fine, err = pcall(R.ramLook, now)
      if not fine then R.oops(err) end
    elseif R.hist[1] then R.hist = {} end
  end
  if math.abs(now - R.secT) >= 1 then
    local dt = math.max(0, math.min(5, now - R.secT))
    R.secT = now
    if on then
      local fine, err = pcall(R.second, now, dt)
      if not fine then R.oops(err) end
    end
    for pid in pairs(R.hello) do
      local fine, err = pcall(R.send, pid)
      if not fine then R.oops(err) end
    end
  end
end

-- the background traffic game is never dropped by the AFK kick (G.afk calls G.afk.exempt at call time)
G.prev.rpAfkEx = G.afk.exempt
function G.afk.exempt(pid, lname)
  local ok, bg = pcall(G.rp.isBg, pid)
  if ok and bg then return true end
  return G.prev.rpAfkEx(pid, lname)
end

-- a report from a player's helper mod (registered at the bottom, next to esDrift); BeamMP passes the sender's id
function esRpUp(pid, data)
  local ok, err = pcall(G.rp.up, pid, data)
  if not ok then G.rp.oops(err) end
end

-- ------------------------------------------------------------------ server rules (1.24.0 rules and ban appeals)
-- Off until the owner switches it on (dashboard: Config -> Server rules). A player who hasn't agreed gets the
-- owner's rules 6 s after joining (3 s after the welcome), then a short reminder every 2 minutes, 3 times a visit.
-- /accept agrees (one row in rulesok.tsv; a guest only for this visit, nothing written), /rules shows them again.
-- "strict": no new car until /accept (admins never blocked; a car already spawned stays). Never kicks anyone.
-- Off (no file, or anything odd in it): /rules and /accept are passed on untouched and nothing is written.
G.F.rules, G.F.rulesok = DIR .. "rules.txt", DIR .. "rulesok.tsv"
G.rules = { at = -100, on = false, v = 0, strict = false, lines = {}, sig = "", failed = false,
            ok = {}, guest = {}, due = {}, said = {}, shown = {}, loaded = false }

-- a text cut to n bytes; a letter cut in half at the end is dropped
function G.rules.cut(s, n)
  if #s <= n then return s end
  s = s:sub(1, n)
  local lead = s:find("[\192-\255][\128-\191]*$")
  if lead then
    local b = s:byte(lead)
    if #s - lead + 1 < (b >= 0xF0 and 4 or (b >= 0xE0 and 3 or 2)) then s = s:sub(1, lead - 1) end
  end
  return s
end

-- rules.txt, at most every 10 s. When the rules (on, version, strict) changed, every online player who hasn't
-- agreed is shown them again 2 s later.
function G.rules.read(t)
  local R = G.rules
  if math.abs(t - R.at) < 10 then return end
  R.at = t
  local on, v, strict, lines = false, nil, false, {}
  for line in (lap.capped(G.F.rules, lap.CAP.cfg) or ""):gmatch("[^\n]+") do
    local k, x = trim(line):match("^(%a+)=(.*)$")
    if k == "on" then on = trim(x) == "on"
    elseif k == "v" then v = U.num(trim(x), 1, 1000000)
    elseif k == "strict" then strict = trim(x) == "on"
    elseif k == "line" and #lines < 8 then
      x = trim(R.cut(trim(U.clean(x)), 600))       -- the dashboard's 150 characters, at up to 4 bytes each
      if x ~= "" then lines[#lines + 1] = x end
    end
  end
  local oldV = R.on and R.v or 0
  R.on = on and v ~= nil and #lines > 0
  R.v, R.strict, R.lines = R.on and v or 0, R.on and strict, R.on and lines or {}
  local sig = R.on and (R.v .. ":" .. tostring(R.strict)) or "off"
  if sig == R.sig then return end
  R.sig = sig
  if not R.on then return end
  for pid in pairs(players()) do
    if not R.agreed(pid) then R.due[pid] = { at = t + 2, full = true, left = 3, changed = oldV > 0 and R.v > oldV } end
  end
end

-- rulesok.tsv: the newest version each name agreed to. Read once; a file of 1 MB or more is rewritten with one row
-- per name, only while the rules are on. Read from the end when it is over 2 MB (the newest rows count).
function G.rules.load()
  local R, cap = G.rules, 2 * 1024 * 1024
  R.ok, R.loaded = {}, true
  local f = io.open(G.F.rulesok, "rb")
  if not f then return end
  local size = f:seek("end") or 0
  f:seek("set", math.max(0, size - cap))
  local text = f:read(cap) or ""
  f:close()
  if size > cap then text = text:gsub("^[^\n]*\n", "", 1) end
  local at, n = {}, 0
  for line in text:gmatch("[^\n]+") do
    local nm, v, tm = line:gsub("\r$", ""):match("^([^\t]+)\t(%d+)\t(%d+)$")
    v = nm and U.num(v, 1, 1000000)
    if v and #tm <= 12 then
      nm = nm:lower()
      if not at[nm] then n = n + 1 end
      R.ok[nm], at[nm] = v, tonumber(tm)
    end
  end
  if n > 20000 then              -- the oldest go
    local all = {}
    for nm, tm in pairs(at) do all[#all + 1] = { nm, tm } end
    table.sort(all, function(a, b) return a[2] > b[2] end)
    for i = 20001, #all do R.ok[all[i][1]], at[all[i][1]] = nil, nil end
  end
  if #text < 1024 * 1024 or not R.on then return end
  local rows = {}
  for nm, v in pairs(R.ok) do rows[#rows + 1] = nm .. "\t" .. v .. "\t" .. at[nm] .. "\n" end
  local tmp = G.F.rulesok .. ".tmp"
  local w = io.open(tmp, "wb")
  if not w then return end
  w:write(table.concat(rows))
  w:close()
  if os.rename(tmp, G.F.rulesok) then return end
  os.remove(G.F.rulesok)
  os.rename(tmp, G.F.rulesok)
end

function G.rules.agreed(pid)
  local R = G.rules
  if G.isGuest(pid) then return R.guest[pid] == R.v end
  return R.ok[G.pname(pid):lower()] == R.v
end

-- the owner's lines go out as written (never translated); the plugin's own lines through say()
function G.rules.show(id, changed)
  local R = G.rules
  say(id, changed and "The server rules changed:" or "Server rules:")
  for _, line in ipairs(R.lines) do MP.SendChatMessage(id, line) end
  if R.agreed(id) then return end
  say(id, "Type /accept to agree to the rules. /rules shows them again.")
  if R.strict then say(id, "You can spawn a car after you type /accept.") end
end

function G.rules.accept(id)
  local R = G.rules
  if R.agreed(id) then say(id, "You already agreed to the rules.") return end
  if G.isGuest(id) then
    R.guest[id] = R.v                        -- this visit only, nothing written for a guest
  else
    local lname = G.pname(id):lower()
    if lname == "" then return end
    R.ok[lname] = R.v
    local f = io.open(G.F.rulesok, "a")      -- like verified.txt; if it can't be written it still counts until a restart
    if f then f:write(lname, "\t", R.v, "\t", os.time(), "\n") f:close() end
  end
  R.due[id] = nil
  say(id, "Thanks for agreeing to the rules - have fun!")
  if R.strict then say(id, "You can spawn a car now.") end
end

-- true = answered here; false = the rules are off, the command belongs to the next layer
function G.rules.cmd(id, c)
  local R, t = G.rules, os.time()
  R.read(t)
  if not R.on then return false end
  if c == "accept" then R.accept(id) return true end
  if R.shown[id] and math.abs(t - R.shown[id]) < 10 then return true end
  R.shown[id] = t
  R.show(id, false)
  return true
end

function G.rules.joined(id)
  if G.rp.isBg(id) then return end          -- the roleplay background traffic game gets no rules lines
  local R, t = G.rules, os.time()
  R.read(t)
  if R.on and not R.agreed(id) then R.due[id] = { at = t + 6, full = true, left = 3 } end
end

-- every second: the rules and the reminders that are due (they wait while the anti-bot check runs)
function G.rules.tick(t)
  local R = G.rules
  R.read(t)
  if not R.on then
    if next(R.due) then R.due = {} end
    return
  end
  for pid, d in pairs(R.due) do
    if t >= d.at then
      local n = MP.GetPlayerName(pid)
      if n == nil or n == "" or R.agreed(pid) then R.due[pid] = nil
      elseif pendingV[pid] then d.at = t + 5
      elseif d.full then
        R.show(pid, d.changed)
        d.full, d.at = false, t + 120
      elseif d.left > 0 then
        say(pid, "Please type /accept to agree to the server rules. /rules shows them.")
        d.left, d.at = d.left - 1, t + 120
      else R.due[pid] = nil end
    end
  end
end

-- strict: may this player's new car be refused? (admins never; a guest using an admin's name is no admin)
function G.rules.blocked(pid)
  if G.rp.isBg(pid) then return false end   -- the roleplay background traffic game (it can't keep a car of its own)
  local R = G.rules
  R.read(os.time())
  return R.on and R.strict and not R.agreed(pid) and not isAdmin(G.pname(pid):lower())
end

-- ---- hooked into the handlers above. All of these are captured by the guard below (G.guarded).
-- The join hook goes in just inside the reserved places' esOnJoined (which calls G.joinedBeforeReserved by name), so
-- the guard keeps capturing that one as the outermost join layer.
G.prev.rulesJoined = G.joinedBeforeReserved
function G.joinedBeforeReserved(id)
  G.prev.rulesJoined(id)
  local ok, err = pcall(G.rules.joined, id)
  if not ok and not G.rules.failed then G.rules.failed = true print("EasyServerStats: server rules failed: " .. tostring(err)) end
end

-- esTick calls esModTick by its global name every second (not an event a player's game can call)
G.prev.rulesTick = esModTick
function esModTick()
  G.prev.rulesTick()
  local ok, err = pcall(G.rules.tick, os.time())
  if not ok and not G.rules.failed then G.rules.failed = true print("EasyServerStats: server rules failed: " .. tostring(err)) end
end

-- only /rules and /accept, and only while the rules are on; every other line (cmd is nil for one that isn't a
-- command) goes on unchanged, with whatever the layers inside answer. The hook goes in just inside the titles'
-- esExtraChat (which calls G.prev.looksChat by name), so that one stays the outermost chat layer.
G.prev.rulesChat = G.prev.looksChat
function G.prev.looksChat(id, name, message, cmd, arg)
  if cmd then
    local c = cmd:lower()
    if c == "rules" or c == "accept" then
      local ok, r = pcall(G.rules.cmd, id, c)
      if ok and r then return 1 end
    end
  end
  return G.prev.rulesChat(id, name, message, cmd, arg)
end

G.prev.rulesSug = sug.list
function sug.list(id)
  local out = G.prev.rulesSug(id)
  local function add(c, a, d) out[#out + 1] = { c = c, a = a, d = d } end
  local R = G.rules
  local ok, agreed = pcall(function() R.read(os.time()) return R.on and R.agreed(id) end)
  if ok and R.on then
    add("rules", "", "Show the server rules")
    if not agreed then add("accept", "", "Agree to the server rules") end
  end
  return out
end

G.prev.rulesLeft = esMsgLeft
function esMsgLeft(id)
  G.prev.rulesLeft(id)
  local R = G.rules
  R.due[id], R.guest[id], R.said[id], R.shown[id] = nil, nil, nil, nil
end

-- strict: the outermost spawn layer inside the guard, so a refused car never reaches the vehicle rules, the
-- credits, the laps or the jobs (no spawn counted, nothing charged). Any error lets the car through.
G.prev.rulesSpawn = esVehSpawn
function esVehSpawn(pid, vid, data, ...)
  local ok, block = pcall(G.rules.blocked, pid)
  if ok and block then
    local t = os.time()
    if math.abs(t - (G.rules.said[pid] or 0)) >= 10 then
      G.rules.said[pid] = t
      say(pid, "Type /accept to agree to the server rules first, then spawn your car. /rules shows them.")
    end
    return 1
  end
  return G.prev.rulesSpawn(pid, vid, data, ...)
end

G.rules.read(os.time())
G.rules.load()                 -- after read: the file is only rewritten while the rules are on

-- ------------------------------------------------------------------ ban appeals (1.24.0 rules and ban appeals)
-- The dashboard makes the appeal codes (Players -> Ban appeals) and writes them with the answers to appeals.txt.
-- The ban refusal (esModAuth, above G) adds the code or the answer through U.banNote. Never for a guest, never
-- written by the plugin. Off (no file, or anything odd in it): the refusal is exactly as without this.
G.ap = { at = -100, on = false, how = "hand", contact = "", codes = {} }
G.AP_STATES = { none = true, open = true, refused = true, shortened = true }

function G.ap.read(t)
  local A = G.ap
  if math.abs(t - A.at) < 10 then return end
  A.at = t
  local on, how, contact, codes, n = false, "hand", "", {}, 0
  for line in (lap.capped(DIR .. "appeals.txt", lap.CAP.list) or ""):gmatch("[^\n]+") do
    local k, x = trim(line):match("^(%a+)=(.*)$")
    if k == "on" then on = trim(x) == "on"
    elseif k == "how" then how = trim(x) == "discord" and "discord" or "hand"
    elseif k == "contact" then contact = trim(G.rules.cut(trim(U.plain(x)), 320))   -- 80 characters, up to 4 bytes each
    elseif k == "code" and n < 5000 then
      local nm, code, st, ans = x:match("^([^\t]+)\t([A-HJ-NP-Z2-9]+)\t(%a+)\t?(.*)$")
      nm = nm and trim(nm):lower()
      if nm and nm ~= "" and #code == 8 and G.AP_STATES[st] then
        if not codes[nm] then n = n + 1 end
        codes[nm] = { code = code, state = st, answer = trim(G.rules.cut(trim(U.plain(ans)), 480)) }
      end
    end
  end
  A.on, A.how, A.contact, A.codes = on, how, on and contact or "", on and codes or {}
end

-- what the ban refusal adds for this (lower-case) name: "" when appeals are off or the ban has no code.
-- Fixed English like every login refusal.
function U.banNote(lname)
  G.ap.read(os.time())
  local A = G.ap
  local c = A.on and A.codes[lname]
  if not c then return "" end
  if c.state == "open" then return string.format(" Your appeal (code %s) is waiting for an answer.", c.code) end
  if c.state == "refused" then
    return c.answer ~= "" and string.format(" Your appeal was refused: %s", c.answer) or " Your appeal was refused."
  end
  if c.state == "shortened" then
    return c.answer ~= "" and string.format(" Your ban was made shorter after your appeal: %s", c.answer)
        or " Your ban was made shorter after your appeal."
  end
  if A.how == "discord" then
    return A.contact ~= "" and string.format(" Appeal code: %s - use /appeal in the server's Discord (%s).", c.code, A.contact)
        or string.format(" Appeal code: %s - use /appeal in the server's Discord.", c.code)
  end
  return A.contact ~= "" and string.format(" Appeal code: %s - send it to the server's team (%s).", c.code, A.contact)
      or string.format(" Appeal code: %s - send it to the server's team.", c.code)
end

-- ------------------------------------------------------------------ calls that come from a player's game
-- A player's game can send the server an event with any name, and BeamMP then runs the handler
-- registered for that name with (player id, the text the game sent) - also for the server's own
-- events below. The timers already ignore that (fromPlayer); these are the outermost handlers of the
-- others, and they drop such a call before any layer above sees it. Otherwise a modified game could
-- "leave" while staying connected (which forgets the anti-bot check, the vote-kick wait and a vote
-- against the player) or "chat" without the mute and the filter looking at the text.
-- The real events never look like that: join/leave have nothing after the id, chat has a name and
-- a message, the vehicle events have a vehicle number, and the login has a name instead of an id.
G.CHAT_MAX = 500          -- bytes. The commands' patterns get very slow on long text, and one Lua state runs everything
G.guarded = { chat = esOnChat, join = esOnJoin, joined = esOnJoined, leave = esOnLeave, reset = esOnReset,
              deleted = esOnDeleted, spawn = esVehSpawn, edited = esVehEdited, auth = esOnAuth }

function esOnChat(id, name, message)
  if type(name) ~= "string" or type(message) ~= "string" then return 1 end
  local real = MP.GetPlayerName(id)
  if type(real) == "string" and real ~= name then return 1 end
  if esRpBg(id) then return 1 end      -- the roleplay background traffic game: everything it sends is dropped
  if #message > G.CHAT_MAX then        -- before any pattern looks at it
    say(id, "That message is too long.")
    return 1
  end
  -- A mute, the anti-spam, the "are you a bot" check and the kick words come before every layer, for every line
  -- and every command (the layers further in answer their own commands and never get to the moderation in the
  -- innermost one). A line that stops here is still kept for the chat history, as a hidden one.
  if esModGate(id, name, message) then
    chatLog(os.time(), name, message, not message:match("^%s*/%a"))
    return 1
  end
  -- The layers inside return 2 for a line the plugin re-sent itself (titles, /tag). BeamMP only knows 1
  -- ("don't show the player's own line") and nil, so the guard is the one place that turns 2 into 1.
  local r = G.guarded.chat(id, name, message)
  if r == 2 then return 1 end
  return r
end

function esOnJoin(id, extra)
  if extra ~= nil then return end
  return G.guarded.join(id)
end
function esOnJoined(id, extra)
  if extra ~= nil then return end
  return G.guarded.joined(id)
end
function esOnLeave(id, extra)
  if extra ~= nil then return end
  return G.guarded.leave(id)
end

function esOnReset(pid, vid, ...)
  if math.type(vid) == nil then return end
  return G.guarded.reset(pid, vid, ...)
end
function esOnDeleted(pid, vid, ...)
  if math.type(vid) == nil then return end
  return G.guarded.deleted(pid, vid, ...)
end
function esVehSpawn(pid, vid, data, ...)
  if math.type(vid) == nil then return end
  return G.guarded.spawn(pid, vid, data, ...)
end
function esVehEdited(pid, vid, data, ...)
  if math.type(vid) == nil then return end
  return G.guarded.edited(pid, vid, data, ...)
end

-- the login: a real one has the player's name first, a call from a game has a player id there
function esOnAuth(name, ...)
  if type(name) ~= "string" then return end
  return G.guarded.auth(name, ...)
end

G.stats = G.readStats(G.F.stats)
G.sstats = G.readStats(G.F.sstats)
G.readBadges()
G.readCfg(os.time())

MP.RegisterEvent("onPlayerAuth", "esOnAuth")
MP.RegisterEvent("onPlayerJoining", "esOnJoin")
MP.RegisterEvent("onPlayerJoin", "esOnJoined")
MP.RegisterEvent("onChatMessage", "esOnChat")
MP.RegisterEvent("onPlayerDisconnect", "esOnLeave")
MP.RegisterEvent("esMinute", "esMinute")
MP.RegisterEvent("esHalfMinute", "esHalfMinute")
MP.CreateEventTimer("esMinute", 60000)
MP.CreateEventTimer("esHalfMinute", 30000)
MP.RegisterEvent("esTick", "esTick")
MP.RegisterEvent("onVehicleReset", "esOnReset")
MP.RegisterEvent("onVehicleDeleted", "esOnDeleted")
MP.RegisterEvent("onVehicleSpawn", "esVehSpawn")
MP.RegisterEvent("onVehicleEdited", "esVehEdited")
MP.CreateEventTimer("esTick", 1000)
MP.RegisterEvent("esToolsHello", "esToolsHello")
MP.RegisterEvent("esToolsTick", "esToolsTick")
MP.CreateEventTimer("esToolsTick", 15000)
MP.RegisterEvent("esLapTick", "esLapTick")
MP.CreateEventTimer("esLapTick", 250)
MP.RegisterEvent("esGameTick", "esGameTick")
MP.RegisterEvent("esDrift", "esDrift")
MP.RegisterEvent("esRpUp", "esRpUp")
MP.CreateEventTimer("esGameTick", 250)

event("start")
writeOnline()
print("EasyServerStats: recording player statistics for the dashboard")
if readAllowList() then print("EasyServerStats: allow-list is ON - only listed players can join") end
