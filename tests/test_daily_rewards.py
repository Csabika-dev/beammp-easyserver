"""The daily reward with a streak (1.27, spec-127/rewards.md): money.txt's daily=, daily_amount, streak_bonus and
streak_days, the two new wallet.tsv columns (the day of the last reward and its streak), the "daily" lines in the
player profile, the route, and the real plugin paying it. The Lua classes need a Lua interpreter; the HTTP class
runs on Linux (ES_HTTP_TESTS=1 runs it on Windows too). Every name and number here is made up."""
import inspect
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest

import harness
from harness import D
import test_money as TM
import test_sec_plugin as SP

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
wallet_text = TM.wallet_text


def ev_lines(*evs):
    return "".join(json.dumps(e) + "\n" for e in evs)


class Config(TM.Base):
    def test_defaults_without_a_file(self):
        c = D.read_money_cfg()
        self.assertIs(c["daily"], False)
        self.assertEqual((c["daily_amount"], c["streak_bonus"], c["streak_days"]), (50, 10, 7))
        self.assertEqual((D.MONEY_KEYS["daily_amount"], D.MONEY_KEYS["streak_bonus"], D.MONEY_KEYS["streak_days"]),
                         ((50, 1, 1000), (10, 0, 200), (7, 1, 30)))

    def test_a_1_26_file_reads_as_off(self):
        # what 1.26.0 wrote: no daily lines at all
        self.write("money.txt", "# Managed by the dashboard (Games -> Credits and garage)\non=on\nminute=1\ncap_play=240\n"
                                "admins_free=on\n")
        c = D.read_money_cfg()
        self.assertTrue(c["on"])
        self.assertEqual((c["daily"], c["daily_amount"], c["streak_bonus"], c["streak_days"]), (False, 50, 10, 7))

    def test_round_trip(self):
        c = D.read_money_cfg()
        c.update(on=True, daily=True, daily_amount=80, streak_bonus=0, streak_days=30)
        D.write_money_cfg(c)
        text = self.read("money.txt")
        for line in ("daily=on", "daily_amount=80", "streak_bonus=0", "streak_days=30"):
            self.assertIn("\n" + line + "\n", text)
        self.assertLess(text.index("admins_free="), text.index("daily=on"))
        back = D.read_money_cfg()
        self.assertEqual((back["daily"], back["daily_amount"], back["streak_bonus"], back["streak_days"]), (True, 80, 0, 30))
        D.write_money_cfg(dict(back, daily=False))
        self.assertIn("\ndaily=off\n", self.read("money.txt"))
        self.assertIs(D.read_money_cfg()["daily"], False)
        # anything that isn't True is written as off
        D.write_money_cfg(dict(back, daily="on"))
        self.assertIs(D.read_money_cfg()["daily"], False)

    def test_hostile_values_are_clamped_like_the_plugin(self):
        # the same lines as test_sec_plugin.MONEY: the same answers (1, 200, 7, on)
        self.write("money.txt", "on=on\ndaily=ON\ndaily_amount=0\nstreak_bonus=1e999\nstreak_days=nan\n")
        c = D.read_money_cfg()
        self.assertEqual((c["daily"], c["daily_amount"], c["streak_bonus"], c["streak_days"]), (True, 1, 200, 7))
        self.write("money.txt", "daily=yes\ndaily_amount=99999\nstreak_bonus=-5\nstreak_days=7.9\n")
        c = D.read_money_cfg()
        self.assertEqual((c["daily"], c["daily_amount"], c["streak_bonus"], c["streak_days"]), (False, 1000, 0, 7))
        D.write_money_cfg({"on": True, "daily": True, "daily_amount": 5000, "streak_bonus": "x", "streak_days": 0})
        c = D.read_money_cfg()
        self.assertEqual((c["daily_amount"], c["streak_bonus"], c["streak_days"]), (50, 10, 7))   # bad values: the default

    def test_styles_keep_the_daily_settings(self):
        # a style turns credits on with read_money_cfg / write_money_cfg (style_apply's flag); so does its undo
        src = inspect.getsource(D.style_apply)
        self.assertIn('flag("money", _MONEY_LOCK, read_money_cfg, write_money_cfg)', src)
        D.write_money_cfg(dict(D.read_money_cfg(), on=False, daily=True, daily_amount=70, streak_bonus=5, streak_days=3))
        D.write_money_cfg(dict(D.read_money_cfg(), on=True))
        c = D.read_money_cfg()
        self.assertEqual((c["on"], c["daily"], c["daily_amount"], c["streak_bonus"], c["streak_days"]), (True, True, 70, 5, 3))
        # and no style ever turns the daily reward on: the style plan only offers money.on
        self.assertNotIn("money.daily", inspect.getsource(D.style_plan))


class Wallet(TM.Base):
    def test_the_two_new_columns(self):
        self.write("wallet.tsv", wallet_text([("Bob", 120, 30, 70, 20, 0, 5, 10, 1700000000, "2026-12-11", 4),
                                              ("Ann", 5, 5, 0, 0, 0, 5, 0, 1700000001),                  # a 1.26 row
                                              ("Cid", 9, 0, 0, 0, 0, 0, 0, 1, "soon", "x"),
                                              ("Dan", 9, 0, 0, 0, 0, 0, 0, 1, "2026-1-5", 1e30),
                                              ("Eve", 9, 0, 0, 0, 0, 0, 0, 1, "", -3, "more", "columns")]))
        rows, meta = D.read_wallets()
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Bob"], {"name": "Bob", "balance": 120, "from_play": 30, "from_games": 70, "from_owner": 20, "spent": 0,
                                     "day_play": 5, "day_games": 10, "last_seen": 1700000000, "daily_day": "2026-12-11", "streak": 4})
        self.assertEqual((by["Ann"]["daily_day"], by["Ann"]["streak"], by["Ann"]["balance"]), ("", 0, 5))
        self.assertEqual((by["Cid"]["daily_day"], by["Cid"]["streak"]), ("", 0))
        self.assertEqual((by["Dan"]["daily_day"], by["Dan"]["streak"]), ("", D.MONEY_STREAK_MAX))
        self.assertEqual((by["Eve"]["daily_day"], by["Eve"]["streak"], by["Eve"]["balance"]), ("", 0, 9))
        self.assertEqual(meta["day"], "2026-11-30")

    def test_a_1_26_file_loads_the_same(self):
        rows9 = [("Bob", 120, 30, 70, 20, 0, 5, 10, 1700000000), ("Ann", 5, 5, 0, 0, 0, 5, 0, 1700000001)]
        self.write("wallet.tsv", wallet_text(rows9))
        old = [{k: v for k, v in r.items() if k not in ("daily_day", "streak")} for r in D.read_wallets()[0]]
        self.write("wallet.tsv", wallet_text([r + ("2026-11-30", 3) for r in rows9]))
        new = [{k: v for k, v in r.items() if k not in ("daily_day", "streak")} for r in D.read_wallets()[0]]
        self.assertEqual(old, new, "the two columns change nothing else")
        self.assertEqual([(r["name"], r["balance"]) for r in new], [("Bob", 120), ("Ann", 5)])


class Profile(TM.Base):
    def test_daily_lines_and_the_streak(self):
        t = D.now()
        evs = [{"t": t - 5000, "ev": "kick", "name": "Bob", "by": "Boss", "reason": "ramming"},
               {"t": t - 4999, "ev": "ban", "name": "Bob", "by": "Boss", "until": 0, "reason": "again"}]
        evs += [{"t": t - 4000 + i, "ev": "daily", "name": "Bob", "n": 50 + i, "streak": i + 1} for i in range(14)]
        evs += [{"t": t - 100, "ev": "daily", "name": "Bob", "n": 60, "streak": 2, "by": "Boss", "reason": "x", "price": 9,
                 "text": "<b>hi</b>"},
                {"t": t - 90, "ev": "daily", "name": "Bob", "n": "lots", "streak": 1},
                {"t": t - 80, "ev": "daily", "name": "Bob", "n": 50},
                {"t": t - 70, "ev": "daily", "name": "Bob", "n": True, "streak": 1},
                {"t": t - 60, "ev": "daily", "name": "Ann", "n": 50, "streak": 1}]
        self.write("events.log", ev_lines(*evs))
        self.write("wallet.tsv", wallet_text([("Bob", 120, 30, 70, 20, 0, 5, 10, t)]))
        p = D.player_profile("bob")
        hist = p["history"]
        daily = [h for h in hist if h["ev"] == "daily"]
        self.assertEqual(len(daily), D.PROFILE_DAILY_MAX, "only the 10 newest daily lines")
        self.assertEqual(daily[0], {"t": t - 100, "ev": "daily", "n": 60, "streak": 2}, "nothing else is copied")
        self.assertEqual([h["n"] for h in daily[1:]], [63, 62, 61, 60, 59, 58, 57, 56, 55], "newest first")
        self.assertEqual([h["ev"] for h in hist if h["ev"] != "daily"], ["ban", "kick"], "the older kick and ban stay")
        self.assertIn("daily", D.PROFILE_EVENTS)

    def test_streak_only_while_it_is_still_going(self):
        def streak(day, dday, n=4):
            self.write("wallet.tsv", wallet_text([("Bob", 1, 0, 0, 0, 0, 0, 0, 1, dday, n)], day=day))
            return D.money_profile("bob")["streak"]
        self.assertEqual(streak("2026-12-12", "2026-12-12"), 4, "paid today")
        self.assertEqual(streak("2026-12-12", "2026-12-11"), 4, "paid yesterday: still going")
        self.assertEqual(streak("2027-01-01", "2026-12-31"), 4, "over the new year")
        self.assertEqual(streak("2028-03-01", "2028-02-29"), 4, "a leap day")
        self.assertEqual(streak("2026-12-12", "2026-12-10"), 0, "a day missed")
        self.assertEqual(streak("2026-12-12", ""), 0, "never paid")
        self.assertEqual(streak("", "2026-12-12"), 0, "no #day")
        self.assertEqual(streak("2026-13-45", "2026-13-45"), 0, "a day that doesn't exist")
        self.assertEqual(streak("2026-12-12", "2026-12-13"), 0, "a day after the plugin's (clock went back)")
        # review fix: days time.gmtime can't take on Windows (before 1970, far ahead) gave an OSError, so the profile failed
        self.assertEqual(streak("1970-01-01", "1969-12-31"), 4, "the day before 1970")
        self.assertEqual(streak("9999-12-31", "9999-12-30"), 4, "a day far ahead")
        self.assertEqual(streak("0001-01-01", "0001-01-01"), 0, "the first day there is: no day before it, no error")
        self.assertEqual(streak("2026-02-29", "2026-02-28"), 0, "not a leap year")
        self.write("wallet.tsv", wallet_text([("Bob", 1, 0, 0, 0, 0, 0, 0, 1)], day="2026-12-12"))
        self.assertEqual(D.money_profile("bob")["streak"], 0, "a 1.26 row")
        # the day of the reward is never sent to the browser, and the public card has no money at all
        self.write("wallet.tsv", wallet_text([("Bob", 1, 0, 0, 0, 0, 0, 0, 1, "2026-12-12", 3)], day="2026-12-12"))
        p = D.player_profile("bob")
        self.assertNotIn("2026-12-12", json.dumps(p["money"]))
        self.assertNotIn("streak", json.dumps({k: v for k, v in D.player_card("Bob").items() if k != "records"}))


class Page(unittest.TestCase):
    """The Money card and the profile (dashboard/ui/src): the daily reward's boxes and lines are there."""
    UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "ui", "src")

    def src(self, name):
        with open(os.path.join(self.UI, name), encoding="utf-8") as f:
            return f.read()

    def test_card_and_profile(self):
        games, extras = self.src("games.jsx"), self.src("extras.jsx")
        self.assertIn('daily: chk("mo_daily")', games)
        self.assertIn('<Toggle id="mo_daily" on={d.cfg.daily} title="Give a daily reward">', games)
        self.assertIn("{MONEY_DAILY.map(num)}", games)
        self.assertIn("...MONEY_CAPS, ...MONEY_DAILY]", games)
        # inside the admins' settings block (canEdit), before "Admins can drive every car"
        block = games[games.index("{canEdit && <div key={cfgKey}>"):games.index('<Toggle id="mo_free"')]
        self.assertIn('id="mo_daily"', block)
        for text in ("Every player gets ${c.daily_amount} credits a day.",
                     "Day 1 pays ${c.daily_amount} credits. Day ${c.streak_days} in a row and after pays ${top} credits.",
                     "A new day starts at midnight on the game server's clock. Missing a day starts the streak again."):
            self.assertIn(text, games)
        self.assertIn('case "daily": return h.streak >= 2 ? `Daily reward: +${h.n} credits, day ${h.streak} in a row` : '
                      '`Daily reward: +${h.n} credits`;', extras)
        self.assertIn("p.money.streak > 0 &&", extras)
        self.assertIn('"Daily reward streak: 1 day"', extras)
        # review fix: the players' command list on the Games page names /streak, in the credits group
        howto = games[games.index("const HOWTO = ["):]
        credits = howto[howto.index('["Credits and garage"'):howto.index('["Challenges and track of the week"')]
        self.assertIn('["/streak", "your daily reward streak (when the daily reward is on)"]', credits)


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Http(TM.Base):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def user(self, name, role):
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertIn(st, (200, 400), d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_get_and_post(self):
        st, d, _ = self.owner.call("/api/money")
        self.assertEqual(st, 200, d)
        self.assertIs(d["cfg"]["daily"], False)
        self.assertEqual((d["cfg"]["daily_amount"], d["cfg"]["streak_bonus"], d["cfg"]["streak_days"]), (50, 10, 7))
        self.assertEqual((d["limits"]["daily_amount"], d["limits"]["streak_bonus"], d["limits"]["streak_days"]), ([1, 1000], [0, 200], [1, 30]))
        st, r, _ = self.owner.call("/api/money", {"daily": True, "daily_amount": 60, "streak_bonus": "5", "streak_days": 3})
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds."), r)
        text = self.read("money.txt")
        for line in ("daily=on", "daily_amount=60", "streak_bonus=5", "streak_days=3"):
            self.assertIn("\n" + line + "\n", text)
        before = self.read("money.txt")
        for bad in ({"daily": "yes"}, {"daily": 1}, {"daily": None}, {"daily_amount": 0}, {"daily_amount": 1001}, {"streak_bonus": -1},
                    {"streak_bonus": 201}, {"streak_days": 0}, {"streak_days": 31}, {"streak_days": True}, {"daily_amount": "a lot"}):
            st, r, _ = self.owner.call("/api/money", bad)
            self.assertEqual(st, 400, bad)
        self.assertEqual(self.read("money.txt"), before)
        mod, view = self.user("dailymod", "moderator"), self.user("dailyview", "viewer")
        for who in (mod, view):
            self.assertEqual(who.call("/api/money", {"daily": False})[0], 403)
            st, d, _ = who.call("/api/money")
            self.assertEqual((st, d["cfg"]["daily"]), (200, True))
        self.assertEqual(self.read("money.txt"), before)
        # the profile: moderators see the streak and the lines
        t = D.now()
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1, "2026-12-12", 2)], day="2026-12-12"))
        self.write("events.log", ev_lines({"t": t - 10, "ev": "daily", "name": "Bob", "n": 65, "streak": 2}))
        st, p, _ = mod.call("/api/players/profile?name=Bob")
        self.assertEqual(st, 200, p)
        self.assertEqual(p["money"]["streak"], 2)
        self.assertEqual([(h["n"], h["streak"]) for h in p["history"] if h["ev"] == "daily"], [(65, 2)])


# ----------------------------------------------------------------------------- the real plugin
# The prelude of test_sec_plugin, with the command list handed out too (sug is a local in the plugin)
PRELUDE = SP.PRELUDE.replace(r'esTestLap = lap\n"', r'esTestLap = lap\nesTestSug = sug\n"')
assert PRELUDE != SP.PRELUDE

PLUGIN = r'''
local E = esTestG.eco
local function money(text) write("money.txt", text) E.cfgAt = -1e9 end
-- January: no summer-time change for weeks, and noon: a day more is always the next date
clock = realTime({ year = 2027, month = 1, day = 10, hour = 12 })
local function today() return os.date("%Y-%m-%d", clock) end
local function nextDay(n) clock = clock + 86400 * (n or 1) end
local function dailies(name) return count("events.log", '"ev":"daily","name":"' .. name .. '"') end
local function lastDaily(name)
  local n, s
  for a, b in read("events.log"):gmatch('"ev":"daily","name":"' .. name .. '","n":(%d+),"streak":(%d+)') do n, s = tonumber(a), tonumber(b) end
  return n, s
end
local function cmd(id, text) clock = clock + 3 chats = {} esOnChat(id, players[id], text) return to(id) end
local function hasStreak(id) for _, x in ipairs(esTestSug.list(id)) do if x.c == "streak" then return true end end return false end
local X, T = {}, 0
local function sec(movers)
  T = T + 1
  for _, pid in ipairs(movers) do X[pid] = (X[pid] or 0) + 4 car[pid] = pos(X[pid] + pid * 10000, 0, 4, T) end
  second()
end
-- drive until the player's minutes of real driving today went up by n
local function drive(pid, n)
  local l = players[pid]:lower()
  E.day()                                     -- a new day starts the count again
  local want = (E.dmin[l] or 0) + n
  for _ = 1, n * 70 + 30 do
    if (E.dmin[l] or 0) >= want then return end
    sec({ pid })
  end
  error("no driving minutes counted for " .. l .. ": " .. tostring(E.dmin[l]), 2)
end
local function driveSecs(pid, s) for _ = 1, s do sec({ pid }) end end
local function row(name) return read("wallet.tsv"):match("\n(" .. name .. "\t[^\n]*)\n") end

-- the 1.26 wallet (9 columns) loads as it was
eq(E.ready, true, "the wallet was loaded")
eq(E.w.alice.bal, 100) eq(E.w.alice.dday, "") eq(E.w.alice.streak, 0) eq(E.w.zed.bal, 7)

-- (1) off by default: 10 minutes of driving pay credits, no reward
money("on=on\nminute=1\n")
eq(E.on(), true)
eq(E.c.daily, false) eq(E.c.daily_amount, 50) eq(E.c.streak_bonus, 10) eq(E.c.streak_days, 7)
drive(1, 10)
eq(dailies("Alice"), 0, "paid while off") eq(E.w.alice.dday, "", "a day set while off")
assert(E.w.alice.play >= 10, "no driving credits: " .. E.w.alice.play)
eq(cmd(1, "/streak"), "There is no daily reward on this server.")
eq(hasStreak(1), false, "/streak in the command list while off")

-- (12) turned on in the middle of the day: paid at the next paid minute
money("on=on\nminute=1\ndaily=on\n")
eq(hasStreak(1), true, "/streak not in the command list")
local g0, dg0 = E.w.alice.games, E.w.alice.dgames
chats = {}
drive(1, 1)
eq(dailies("Alice"), 1, "turned on after 10 minutes of driving")
assert(to(1):find("+50 credits: daily reward.", 1, true), "no chat line: " .. to(1))
eq(E.w.alice.games, g0 + 50, "counted with games") eq(E.w.alice.dgames, dg0, "inside the games limit")
eq(E.w.alice.dday, today()) eq(E.w.alice.streak, 1)
eq(cmd(1, "/streak"), "You got today's daily reward. Come back tomorrow to start a streak.")

-- (2) nothing before 5 minutes, exactly one after; /streak counts down
drive(2, 3)
eq(dailies("Bob"), 0, "paid before 5 minutes")
eq(cmd(2, "/streak"), "Drive for 2 more minutes today to get your daily reward of 50 credits.")
drive(2, 1)
eq(cmd(2, "/streak"), "Drive for 1 more minute today to get your daily reward of 50 credits.")
drive(2, 1)
eq(dailies("Bob"), 1, "not paid after 5 minutes")
drive(2, 5)
eq(dailies("Bob"), 1, "paid twice in a day")

-- (3) leave and join again the same day (the count of minutes is gone too): no second reward
esOnLeave(2) players[2] = nil second() players[2] = "Bob"
E.dmin = {}
drive(2, 6)
eq(dailies("Bob"), 1, "paid again after joining again")

-- (7) and (14): saved with the day and the streak, loaded again after a restart: no second reward
E.dirty = true E.save(true)
local r = row("Bob")
local cols = {}
for x in (r .. "\t"):gmatch("([^\t]*)\t") do cols[#cols + 1] = x end
eq(#cols, 11, "columns in wallet.tsv: " .. r) eq(cols[10], today()) eq(cols[11], "1")
eq(row("Zed"), "Zed\t7\t0\t0\t7\t0\t0\t0\t1\t\t0", "a wallet nobody touched")
local bal = E.w.bob.bal
E.load()
eq(E.w.bob.dday, today(), "the day after loading") eq(E.w.bob.streak, 1) eq(E.w.bob.bal, bal)
E.dmin = {}
drive(2, 6)
eq(dailies("Bob"), 1, "paid again after a restart")

-- (4) the next day: streak 2 and the bonus; a missed day: streak 1 again
nextDay()
eq(cmd(2, "/streak"), "Drive for 5 more minutes today to get your daily reward of 60 credits.")
chats = {}
drive(2, 5)
eq(dailies("Bob"), 2) eq(select(1, lastDaily("Bob")), 60) eq(select(2, lastDaily("Bob")), 2)
assert(to(2):find("+60 credits: daily reward, day 2 in a row.", 1, true), "no chat line: " .. to(2))
eq(cmd(2, "/streak"), "You got today's daily reward. Your streak: 2 days in a row.")
nextDay()
drive(1, 5)                                                           -- Alice missed yesterday
eq(dailies("Alice"), 2) eq(E.w.alice.streak, 1) eq(select(1, lastDaily("Alice")), 50)
drive(2, 5)
eq(E.w.bob.streak, 3) eq(select(1, lastDaily("Bob")), 70)
nextDay(2)                                                            -- Bob missed a day
drive(2, 5)
eq(E.w.bob.streak, 1, "a missed day") eq(select(1, lastDaily("Bob")), 50)
-- the bonus stops growing at streak_days
money("on=on\nminute=1\ndaily=on\nstreak_days=3\n")
for day = 2, 5 do
  nextDay()
  drive(2, 5)
  eq(E.w.bob.streak, day) eq(select(1, lastDaily("Bob")), day >= 3 and 70 or 60, "day " .. day)
end
nextDay()
eq(cmd(2, "/streak"), "Drive for 5 more minutes today to get your daily reward of 70 credits.")
money("on=on\nminute=1\ndaily=on\n")
drive(2, 5)
eq(E.w.bob.streak, 6) eq(select(1, lastDaily("Bob")), 100, "the streak goes on with a longer limit")

-- (5) a guest and a standing car get nothing
MP.IsPlayerGuest = function(pid) return pid == 4 end
car[3] = pos(500, 500, 0, 1)
drive(4, 6)
driveSecs(4, 1)
eq(E.w.carol, nil, "a wallet for a guest") eq(dailies("Carol"), 0)
eq(E.dmin.boss, nil, "a standing car counted") eq(E.w.boss, nil)
eq(cmd(4, "/streak"), "Guests can't earn credits or buy cars - log in with your BeamMP account.")
MP.IsPlayerGuest = nil
car[3] = nil

-- (15) the roleplay background driver gets nothing and no wallet
local rp, isBg = esTestG.rp, esTestG.rp.isBgName
rp.isBgName = function(n) return type(n) == "string" and n:lower() == "carol" end
drive(4, 6)
eq(E.w.carol, nil, "a wallet for the background driver") eq(dailies("Carol"), 0)
rp.isBgName = isBg

-- (6) the clock set back a day after the reward: no second reward; the real next day pays
local paidDay, n0 = E.w.bob.dday, dailies("Bob")
clock = clock - 86400
drive(2, 6)
eq(dailies("Bob"), n0, "paid again with the clock set back") eq(E.w.bob.dday, paidDay)
clock = clock + 86400
drive(2, 6)
eq(dailies("Bob"), n0, "paid again the same day")
nextDay()
drive(2, 5)
eq(dailies("Bob"), n0 + 1) eq(E.w.bob.streak, 7)

-- (13) the balance at its most: no line, no event, but the day is set
nextDay()
E.w.alice.bal = E.MAX.bal
local a0 = dailies("Alice")
chats = {}
drive(1, 5)
eq(dailies("Alice"), a0, "an event with nothing paid") eq(E.w.alice.dday, today(), "the day is set anyway")
assert(not to(1):find("daily reward", 1, true), "said: " .. to(1))
E.w.alice.bal = 100
drive(2, 5)                                                           -- Bob keeps his streak

-- (11) outside both daily limits: a player at both limits still gets all of it
money("on=on\nminute=1\ndaily=on\ncap_play=1\ncap_games=1\n")
nextDay()
E.day()                                                               -- the new day first: it starts the limits again
E.w.bob.dgames = 1
local b0 = E.w.bob.bal
drive(2, 5)
eq(E.w.bob.dplay, 1, "the driving limit") eq(E.w.bob.dgames, 1, "counted in the games limit")
eq(select(1, lastDaily("Bob")), 110) eq(E.w.bob.bal, b0 + 1 + 110, "one minute of driving and the reward")

-- (10) driving credits at 0: the reward still comes, no driving credits
money("on=on\nminute=0\ndaily=on\n")
nextDay()
local p0, ab0 = E.w.bob.play, E.w.alice.bal
drive(2, 5)
drive(1, 5)
eq(E.w.bob.play, p0, "driving credits with minute=0") eq(E.w.bob.dplay, 0)
eq(E.w.alice.bal, ab0 + 50, "Alice (missed a day)")
players[5] = "Dave"
drive(5, 5)
eq(E.w.dave.bal, 50, "a new player's first reward") eq(E.w.dave.play, 0) eq(E.w.dave.games, 50)

-- (8) moving wallets never pays twice, adds the credits up and keeps the later day with its streak
local A, B = E.w.alice, E.w.bob
local sum, sa, sb, nb = A.bal + B.bal, A.streak, B.streak, dailies("Bob")
write("walletops.tsv", string.format("%d\t1\tmove\tAlice\t0\tBob\tBoss\n", E.seq + 1))
E.opsT = -1e9
second() second()
eq(E.w.alice, nil, "moved away") eq(E.w.bob.bal, sum, "credits lost or doubled") eq(E.w.bob.dday, today())
eq(E.w.bob.streak, math.max(sa, sb), "the streaks were added up")
drive(2, 6)
eq(dailies("Bob"), nb, "paid again after the move")
-- into a wallet paid earlier: it takes the later day and its streak
E.w.dave.dday, E.w.dave.streak = os.date("%Y-%m-%d", clock - 86400), 5
sum = E.w.bob.bal + E.w.dave.bal
local bstreak = E.w.bob.streak
write("walletops.tsv", string.format("%d\t1\tmove\tBob\t0\tDave\tBoss\n", E.seq + 1))
E.opsT = -1e9
second() second()
eq(E.w.bob, nil) eq(E.w.dave.bal, sum) eq(E.w.dave.dday, today()) eq(E.w.dave.streak, bstreak)
-- to a new name: the wallet moves whole
local dbal = E.w.dave.bal
write("walletops.tsv", string.format("%d\t1\tmove\tDave\t0\tErin\tBoss\n", E.seq + 1))
E.opsT = -1e9
second() second()
eq(E.w.dave, nil) eq(E.w.erin.bal, dbal) eq(E.w.erin.dday, today()) eq(E.w.erin.streak, bstreak)
players[5] = nil

-- (9) /streak with credits off
money("on=off\ndaily=on\n")
eq(cmd(1, "/streak"), "Credits are turned off on this server.")
money("on=on\nminute=1\ndaily=on\n")
E.dirty = true E.save(true)
'''


class WithThePlugin(unittest.TestCase):
    """The real plugin pays the reward, keeps the day and the streak in wallet.tsv, and the dashboard reads them."""

    def run_lua(self, body, setup):
        d = tempfile.mkdtemp(prefix="es-daily-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data, CLIENT_DIR=os.path.join(d, "none"))
        setup(data)
        script = os.path.join(d, "daily_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(PRELUDE % body)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        return inst

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_daily_reward_in_the_game(self):
        def setup(data):
            with open(os.path.join(data, "wallet.tsv"), "w", newline="") as f:
                f.write(wallet_text([("Alice", 100, 0, 0, 100, 0, 0, 0, 1), ("Zed", 7, 0, 0, 7, 0, 0, 0, 1)], day="2027-01-09"))
        inst = self.run_lua(PLUGIN, setup)
        rows, meta = D.read_wallets(inst)
        by = {r["name"]: r for r in rows}
        self.assertEqual(set(by), {"Erin", "Zed"})
        self.assertEqual((by["Zed"]["balance"], by["Zed"]["daily_day"], by["Zed"]["streak"]), (7, "", 0))
        self.assertEqual(by["Erin"]["daily_day"], meta["day"])
        self.assertGreaterEqual(by["Erin"]["streak"], 1)
        self.assertEqual(D.money_profile("erin", inst)["streak"], by["Erin"]["streak"])
        self.assertEqual(D.money_profile("zed", inst)["streak"], 0)

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_settings_from_the_dashboard(self):
        body = r'''
local E = esTestG.eco
E.cfgAt = -1e9
eq(E.on(), true)
eq(E.c.daily, true) eq(E.c.daily_amount, 80) eq(E.c.streak_bonus, 0) eq(E.c.streak_days, 30)
'''

        def setup(data):
            inst = types.SimpleNamespace(id="x", meta={}, STATS_DIR=data, CLIENT_DIR=data)
            D.write_money_cfg(dict(D.read_money_cfg(inst), on=True, daily=True, daily_amount=80, streak_bonus=0, streak_days=30), inst)
        self.run_lua(body, setup)


if __name__ == "__main__":
    unittest.main()
