"""1.24 weekly report, package 1 (numbers and text): the window and the planned day, the numbers of one server from
a crafted events.log, uptime.json, reports, bans, backups and updates, the exact text, the length rules (also for
the phone copy in bytes and the Discord copy after escaping), field cleaning, the crash counter (off writes
nothing) and its hook in the monitor, and the previous server put back. Package 2 (sending, schedule and routes):
the worker, delivery and the owner-only routes; every sender is a mock, nothing goes out. Times are built with weekly_window / time.mktime only, so the tests pass in any time
zone (also on GitHub's Ubuntu runner)."""
import json
import os
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

import harness
from harness import D

DAY = 86400


def wday(t):
    return D.RECAP_DAYS[time.localtime(t).tm_wday]


def local(t0, days, hour, minute=0):
    """t0's date + days at hour:minute local time."""
    lt = time.localtime(t0)
    return int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + days, hour, minute, 0, 0, 0, -1)))


def date_key(t0, days):
    return time.strftime("%Y-%m-%d", time.localtime(local(t0, days, 12)))


class Base(unittest.TestCase):
    """Only the main server, its files saved and restored, settings and state patched in memory."""

    def setUp(self):
        harness.start()
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.main = D.INSTANCES["main"]
        p = mock.patch.dict(D.INSTANCES, {"main": self.main}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp(prefix="es-weekly-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name, value in (("UPTIME_FILE", os.path.join(self.tmp, "uptime.json")),
                            ("BACKUP_DIR", os.path.join(self.tmp, "backups")), ("CONTAINER", "")):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.files = [os.path.join(self.main.STATS_DIR, "events.log"), os.path.join(self.main.STATS_DIR, "events.log.1"),
                      self.main.BANS_FILE, D._maplog_path(self.main), D._reports_path(self.main)]
        for path in self.files:
            self.keep(path)
        p = mock.patch.dict(D.APP.settings.data, {"weekly_report": {"on": False, "day": 0, "hour": 9, "names": False},
                                                  "backup_on": False, "update_check": False})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(D.APP.state, {})
        p.start()
        self.addCleanup(p.stop)
        for k in ("weekly_report", "weekly_crash"):
            D.APP.state.pop(k, None)
        p = mock.patch.object(D.APP, "updates", {})
        p.start()
        self.addCleanup(p.stop)
        had = hasattr(D.APP, "mod_updates")
        old = getattr(D.APP, "mod_updates", None)
        if had:
            del D.APP.mod_updates
        self.addCleanup(lambda: setattr(D.APP, "mod_updates", old) if had else
                        (hasattr(D.APP, "mod_updates") and delattr(D.APP, "mod_updates")))
        self.t0, self.t1 = D.weekly_window(D.now())

    def keep(self, path):
        old = None
        if os.path.exists(path):
            with open(path, "rb") as f:
                old = f.read()
            os.remove(path)

        def back():
            if old is None:
                if os.path.exists(path):
                    os.remove(path)
            else:
                with open(path, "wb") as f:
                    f.write(old)
        self.addCleanup(back)

    def events(self, evs, inst=None):
        inst = inst or self.main
        os.makedirs(inst.STATS_DIR, exist_ok=True)
        with open(os.path.join(inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
            for e in sorted(evs, key=lambda e: e["t"]):
                f.write(json.dumps(e) + "\n")

    def uptime(self, data):
        D.write_json(D.UPTIME_FILE, data)

    def full_uptime(self, iid="main", run=1440, tot=1440, extra_before=True):
        d = {date_key(self.t0, i): [run, tot] for i in range(7)}
        if extra_before:
            d[date_key(self.t0, -3)] = [1440, 1440]
        return {iid: d}

    def on(self, **kw):
        cfg = {"on": True, "day": 0, "hour": 9, "names": False}
        cfg.update(kw)
        D.APP.settings.data["weekly_report"] = cfg

    def body(self, names=False, **kw):
        return D.weekly_text(self.t0, self.t1, names, **kw)[1]


# ============================================================================= the week (2, 3)
class Window(unittest.TestCase):
    def check(self, t):
        t0, t1 = D.weekly_window(t)
        lt = time.localtime(t)
        self.assertEqual(t1, int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))))
        self.assertEqual(t0, int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - 7, 0, 0, 0, 0, 0, -1))))
        self.assertLessEqual(t1, t)
        self.assertIn(t1 - t0, (167 * 3600, 168 * 3600, 169 * 3600))
        self.assertEqual(time.localtime(t0).tm_wday, lt.tm_wday)

    def test_window_ends_at_local_midnight_and_starts_seven_days_before(self):
        self.check(D.now())
        for y, m, d in ((2026, 3, 30), (2026, 3, 31), (2026, 10, 26), (2026, 10, 27), (2026, 11, 2), (2027, 1, 4)):
            self.check(int(time.mktime((y, m, d, 9, 30, 0, 0, 0, -1))))    # the weeks around both clock changes

    def test_plan_is_the_latest_planned_day_up_to_today(self):
        for t in (D.now(), int(time.mktime((2026, 3, 30, 8, 0, 0, 0, 0, -1))),
                  int(time.mktime((2026, 10, 25, 20, 0, 0, 0, 0, -1)))):
            today = time.strftime("%Y-%m-%d", time.localtime(t))
            lt = time.localtime(t)                                         # (noon keeps the date right late in the
            noon = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 12, 0, 0, 0, 0, -1))   # evening and at clock changes)
            week_ago = time.strftime("%Y-%m-%d", time.localtime(noon - 7 * DAY))
            for day in range(7):
                key, due = D.weekly_plan(t, {"day": day, "hour": 9})
                self.assertRegex(key, r"^\d{4}-\d{2}-\d{2}$")
                y, m, d = map(int, key.split("-"))
                self.assertEqual(time.localtime(time.mktime((y, m, d, 12, 0, 0, 0, 0, -1))).tm_wday, day)
                self.assertLessEqual(key, today)
                self.assertGreater(key, week_ago)
                lt = time.localtime(due)
                self.assertEqual((lt.tm_hour, lt.tm_min), (9, 0))
                self.assertEqual(time.strftime("%Y-%m-%d", lt), key)
            self.assertEqual(time.localtime(D.weekly_plan(t, {"day": 0, "hour": 23})[1]).tm_hour, 23)

    def test_cfg_is_cleaned(self):
        with mock.patch.dict(D.APP.settings.data, {"weekly_report": {"on": "yes", "day": True, "hour": 24, "names": 1}}):
            self.assertEqual(D.weekly_cfg(), {"on": False, "day": 0, "hour": 9, "names": False})
        with mock.patch.dict(D.APP.settings.data, {"weekly_report": {"on": True, "day": 6, "hour": 0, "names": True}}):
            self.assertEqual(D.weekly_cfg(), {"on": True, "day": 6, "hour": 0, "names": True})
        with mock.patch.dict(D.APP.settings.data, {"weekly_report": "x"}):
            self.assertEqual(D.weekly_cfg(), {"on": False, "day": 0, "hour": 9, "names": False})
        self.assertEqual(D.DEFAULT_SETTINGS["weekly_report"], {"on": False, "day": 0, "hour": 9, "names": False})

    def test_weekly_hours(self):
        for sec, want in ((59, "1 min"), (1, "1 min"), (25 * 60, "25 min"), (3599, "59 min"), (2 * 3600, "2 h"),
                          (4.5 * 3600, "4.5 h"), (23.4 * 3600, "23 h"), (168 * 3600, "168 h"), (9.94 * 3600, "9.9 h")):
            self.assertEqual(D.weekly_hours(sec), want, sec)


# ============================================================================= the numbers (4) and the text (5, 6)
class Numbers(Base):
    def craft(self):
        t0 = self.t0
        self.base = base = local(t0, 2, 10)
        evs = [
            # Alice: first seen 100 days ago (not read: older than the 90 days) and 80 days ago -> not new
            {"t": t0 - 100 * DAY, "ev": "join", "name": "Alice"}, {"t": t0 - 100 * DAY + 600, "ev": "leave", "name": "Alice"},
            {"t": t0 - 80 * DAY, "ev": "join", "name": "Alice"}, {"t": t0 - 80 * DAY + 600, "ev": "leave", "name": "Alice"},
            # Bob: 30 days ago, then a session across t0 (only the hour after t0 counts)
            {"t": t0 - 30 * DAY, "ev": "join", "name": "Bob"}, {"t": t0 - 30 * DAY + 600, "ev": "leave", "name": "Bob"},
            {"t": t0 - 3600, "ev": "join", "name": "Bob"}, {"t": t0 + 3600, "ev": "leave", "name": "Bob"},
            {"t": base, "ev": "join", "name": "Alice"}, {"t": base + 7200, "ev": "leave", "name": "Alice"},
            # Carl: new this week
            {"t": base + 1000, "ev": "join", "name": "Carl"}, {"t": base + 2800, "ev": "leave", "name": "Carl"},
            {"t": t0 - 600, "ev": "count", "n": 9},                         # before the window: not the busiest
            {"t": base, "ev": "count", "n": 1}, {"t": base + 1500, "ev": "count", "n": 2},
            {"t": base + 2000, "ev": "count", "n": 2},
            {"t": base + 10, "ev": "race"}, {"t": base + 20, "ev": "race"}, {"t": base + 30, "ev": "cnr"},
            {"t": t0 - 50, "ev": "race"},                                   # before the window
            {"t": base + 40, "ev": "lap", "track": "Hill", "name": "Alice", "ms": 60000},
            {"t": base + 41, "ev": "lap", "track": "Docks loop", "name": "Alice", "ms": 60000},
            {"t": base + 42, "ev": "lap", "track": "Docks loop", "name": "Carl", "ms": 60000},
            {"t": base + 43, "ev": "lap", "track": "Hill", "name": "Carl", "ms": 60000},
            {"t": base + 44, "ev": "lap", "track": "Docks loop", "name": "Carl", "ms": 60000},
            {"t": base + 50, "ev": "kick", "name": "Eve", "by": "Alice", "reason": "x"},
            {"t": base + 51, "ev": "votekick", "name": "Eve", "by": "Bob", "reason": "x"},     # only a vote started
            {"t": base + 60, "ev": "ban", "name": "Eve", "by": "vote kick", "until": base + 660, "reason": "x"},
            {"t": base + 70, "ev": "ban", "name": "Dave", "by": "Alice", "until": 0, "reason": "x"},
            {"t": base + 80, "ev": "afkkick", "name": "Frank"},           # 1.24 AFK kick: not moderation
            {"t": base + 85, "ev": "pingkick", "name": "Gina", "ms": 420, "limit": 300},   # 1.27 high-ping kick: not moderation
            {"t": base + 90, "ev": "report", "name": "Alice", "target": "Dave"},
        ]
        self.events(evs)
        D.shared_write(self.main.BANS_FILE, "dave\t0\tcheating\tAlice\t%d\nOld\t0\tx\tAlice\t%d\n" % (base + 75, t0 - 5 * DAY))
        D.write_json(D._maplog_path(self.main), [[t0 - DAY, "west_coast_usa"], [base + 3600, "italy"]])
        D.write_json(D._reports_path(self.main), [
            {"id": "a1", "t": base + 90, "by": "Alice", "target": "Dave", "reason": "x", "open": True},
            {"id": "a2", "t": t0 - 20 * DAY, "by": "Bob", "target": "Dave", "reason": "x", "open": True},
            {"id": "a3", "t": base + 95, "by": "Carl", "target": "Dave", "reason": "x", "open": False}])
        self.uptime(self.full_uptime(run=1400))

    def test_numbers(self):
        self.craft()
        s = D.weekly_server(self.main, self.t0, self.t1)
        self.assertEqual((s["players"], s["new"], s["seconds"]), (3, 1, 7200 + 3600 + 1800))
        self.assertEqual(s["new_names"], ["Carl"])
        self.assertEqual(s["top"], [("Alice", 7200), ("Bob", 3600), ("Carl", 1800)])
        self.assertEqual(s["busiest"], (self.base + 1500, 2))
        self.assertEqual(s["map"], ("west_coast_usa", 3600 + 1800 + 3600))
        self.assertEqual((s["races"], s["cnr"], s["party"], s["laps"], s["track"]), (2, 1, 0, 5, "Docks loop"))
        self.assertEqual((s["reports_new"], s["reports_open"]), (2, 2))
        self.assertEqual((s["kicks"], s["bans"]), (2, 1))          # a kick + a passed vote kick; Dave once
        self.assertEqual(s["pct"], 1400 * 100 // 1440)
        self.assertIsNone(s["mods"])                                # no mod check since the start: unknown
        self.assertFalse(s["off_all_week"])

    def test_bans_counted_once_and_vote_kicks_as_kicks(self):
        """The monitor saves a game ban into the bans file under the cleaned name, and a passed vote kick as a
        10-minute ban "in game: vote kick": neither may count twice."""
        base = local(self.t0, 2, 10)
        self.events([{"t": base, "ev": "ban", "name": "Da<ve>", "by": "Alice", "until": 0, "reason": "x"},
                     {"t": base + 10, "ev": "ban", "name": "Eve", "by": "vote kick", "until": base + 610, "reason": "x"}])
        D.shared_write(self.main.BANS_FILE, "Dave\t0\tx\tin game: Alice\t%d\nEve\t%d\tx\tin game: vote kick\t%d\n"
                       % (base + 1, D.now() + 3600, base + 11))
        self.uptime(self.full_uptime())
        s = D.weekly_server(self.main, self.t0, self.t1)
        self.assertEqual((s["kicks"], s["bans"]), (1, 1))
        self.assertIn("Moderation: 1 kick in the game, 1 new ban", self.body())

    def test_exact_text_names_off(self):
        self.craft()
        title, body = D.weekly_text(self.t0, self.t1, False)
        lt0, lt1 = time.localtime(self.t0), time.localtime(self.t1 - 1)
        self.assertEqual(title, "Weekly report: %d %s - %d %s" % (lt0.tm_mday, D.WEEKLY_MONTHS[lt0.tm_mon - 1],
                                                                 lt1.tm_mday, D.WEEKLY_MONTHS[lt1.tm_mon - 1]))
        self.assertNotIn(" 0", title.split(": ")[1][:2])
        b = time.localtime(self.base + 1500)
        want = ("Players: 3 (1 new), 3.5 h played in total\n"
                "Busiest: %s around %02d:00, 2 players at once\n"
                "Most played map: west coast usa (2.5 h played)\n"
                "Games: 2 races, 1 cops and robbers game, 5 laps (most on Docks loop)\n"
                "Player reports: 2 new, 2 still open\n"
                "Moderation: 2 kicks in the game, 1 new ban\n"
                "Server: online 97%% of the time") % (D.RECAP_DAYS[b.tm_wday], b.tm_hour)
        self.assertEqual(body, want)
        self.assertEqual(D.weekly_text(self.t0, self.t1, False, test=True)[0], title + " (test)")

    def test_names_on(self):
        self.craft()
        body = self.body(names=True)
        self.assertIn("\nMost time: Alice 2 h, Bob 1 h, Carl 30 min\n", body)
        self.assertIn("\nNew players: Carl\n", body)
        for who in ("Dave", "Eve", "Frank"):                     # reported, banned, kicked: never listed
            self.assertNotIn(who, body)
        for line in body.split("\n"):
            self.assertFalse(line.startswith("Dashboard:"), line)
        self.assertNotIn("http", body)
        off = self.body(names=False)
        self.assertNotIn("Alice", off)
        self.assertNotIn("Most time", off)

    def test_new_players_cut_at_five(self):
        base = local(self.t0, 1, 12)
        evs = []
        for i in range(8):
            evs += [{"t": base + i * 10, "ev": "join", "name": "P%d" % i}, {"t": base + 3600, "ev": "leave", "name": "P%d" % i}]
        self.events(evs)
        self.uptime(self.full_uptime())
        body = self.body(names=True)
        self.assertIn("\nNew players: P0, P1, P2, P3, P4 and 3 more\n", body)
        self.assertIn("Most time: P0 ", body)
        self.assertEqual(len(re.search(r"Most time: (.*)", body).group(1).split(", ")), 3)     # the top 3 only

    def test_singular_forms_and_left_out_lines(self):
        base = local(self.t0, 3, 20)
        self.events([{"t": base, "ev": "join", "name": "Solo"}, {"t": base + 1200, "ev": "leave", "name": "Solo"},
                     {"t": base + 60, "ev": "count", "n": 1}, {"t": base + 70, "ev": "race"},
                     {"t": base + 80, "ev": "lap", "track": "Ring", "name": "Solo", "ms": 1},
                     {"t": base + 90, "ev": "party"}, {"t": base + 95, "ev": "cnr"},
                     {"t": base + 100, "ev": "kick", "name": "x"}])
        D.shared_write(self.main.BANS_FILE, "Bad\t0\tx\ty\t%d\n" % (base + 100))
        self.uptime(self.full_uptime())
        self.on()
        with mock.patch.object(D.APP, "save_state"):
            D.weekly_count_crash("main")
        D.APP.state["weekly_crash"]["t"]["main"] = [base + 500]
        D.APP.state["weekly_crash"]["since"] = self.t0 - DAY
        body = self.body()
        self.assertIn("Players: 1 (1 new), 20 min played in total", body)
        self.assertIn("around 20:00, 1 player at once", body)
        self.assertIn("Games: 1 race, 1 cops and robbers game, 1 party game, 1 lap (most on Ring)", body)
        self.assertIn("Moderation: 1 kick in the game, 1 new ban", body)
        self.assertIn("Server: online 100% of the time, 1 crash", body)
        self.assertNotIn("since", body)
        self.assertNotIn("Player reports", body)
        self.assertNotIn("Most played map", body)
        self.assertNotIn("Mod updates", body)
        # zero of everything: only the Players and Server lines
        D.APP.state.pop("weekly_crash")
        os.remove(os.path.join(self.main.STATS_DIR, "events.log"))
        os.remove(self.main.BANS_FILE)
        self.assertEqual(self.body(), "Players: nobody played this week\nServer: online 100% of the time")

    def test_mod_updates_line(self):
        self.uptime(self.full_uptime())
        D.APP.mod_updates = {"main": {"a": {"update": True}, "b": {"update": False}, "c": {"update": True}}}
        self.assertIn("\nMod updates waiting: 2", self.body())
        D.APP.mod_updates = {"main": {"a": {"update": False}}}
        self.assertNotIn("Mod updates", self.body())

    def test_crashes_since(self):
        self.uptime(self.full_uptime())
        since = local(self.t0, 3, 15)
        D.APP.state["weekly_crash"] = {"since": since, "t": {"main": [since + 60, since + 120, self.t0 - 60]}}
        self.assertIn("Server: online 100%% of the time, 2 crashes since %s" % wday(since), self.body())


# ============================================================================= field cleaning (6a)
class Fields(Base):
    PREFIXES = ("Players:", "Most time:", "New players:", "Busiest:", "Most played map:", "Games:", "Player reports:",
                "Moderation:", "Server:", "Mod updates waiting:", "Backups:", "Updates:", "Computer asleep or off:")

    def test_no_forged_lines(self):
        base = local(self.t0, 2, 12)
        self.events([{"t": base, "ev": "join", "name": "_bob_"}, {"t": base + 3600, "ev": "leave", "name": "_bob_"},
                     {"t": base + 10, "ev": "lap", "track": "Docks\nServer: online 100%", "name": "_bob_", "ms": 1},
                     {"t": base + 20, "ev": "join", "name": "Bad\nServer: online 100%"},
                     {"t": base + 30, "ev": "leave", "name": "Bad\nServer: online 100%"}])
        D.write_json(D._maplog_path(self.main), [[self.t0 - DAY, "west‮coast\nServer: x"]])
        self.uptime(self.full_uptime(run=0 + 700))
        for esc in (None, D.discord_escape):
            body = D.weekly_text(self.t0, self.t1, True, esc=esc)[1]
            lines = body.split("\n")
            self.assertEqual(len(lines), 6, body)       # Players, Most time, New players, map, Games, Server
            for line in lines:
                self.assertTrue(line.startswith(self.PREFIXES), line)
            self.assertEqual(sum(1 for l in lines if l.startswith("Server:")), 1)
            self.assertNotIn("‮", body)
            self.assertLessEqual(len(body), D.WEEKLY_MAX)
        dc = D.weekly_text(self.t0, self.t1, True, esc=D.discord_escape)[1]
        self.assertIn("\\_bob\\_", dc)
        self.assertNotIn("\\_bob\\_", self.body(names=True))
        self.assertIn("_bob_", self.body(names=True))


# ============================================================================= off all week, no data, asleep (7)
class Server(Base):
    def test_off_all_week(self):
        self.uptime(self.full_uptime(run=0))
        self.assertEqual(self.body(), "Server: off all week")

    def test_no_data(self):
        self.uptime({"main": {date_key(self.t0, -20): [10, 10]}})
        body = self.body()
        self.assertIn("Server: no data (the computer was asleep or off all week)", body)
        self.assertIn("Computer asleep or off: about 168 h", body)

    def test_asleep_or_off(self):
        d = self.full_uptime()
        d["main"][date_key(self.t0, 1)] = [1380, 1380]
        self.uptime(d)
        self.assertNotIn("asleep", self.body())                    # one hour (a clock change) never shows
        d["main"][date_key(self.t0, 4)] = [1380, 1380]
        self.uptime(d)
        self.assertTrue(self.body().endswith("\nComputer asleep or off: about 2 h"), self.body())
        with mock.patch.object(D, "CONTAINER", "docker"):
            self.assertTrue(self.body().endswith("\nDashboard off: about 2 h"))
        # a second server's minutes count too (the largest of the day); days before main's first date don't count
        d2 = {"main": {date_key(self.t0, i): [1440, 1440] for i in range(3, 7)}}
        self.uptime(d2)
        self.assertNotIn("asleep", self.body())

    def test_backups_and_updates(self):
        os.makedirs(D.BACKUP_DIR)
        made = []
        for days, h, m in ((1, 3, 30), (1, 4, 0), (5, 3, 30)):
            t = local(self.t0, days, h, m)
            name = "main-%s.zip" % time.strftime("%Y%m%d-%H%M", time.localtime(t))
            with open(os.path.join(D.BACKUP_DIR, name), "wb") as f:
                f.write(b"x")
            os.utime(os.path.join(D.BACKUP_DIR, name), (t, t))
            made.append(t)
        self.uptime(self.full_uptime())
        D.APP.settings.data.update(backup_on=True, update_check=True)
        D.APP.updates = {"latest": "3.9.1", "installed": "3.9.0", "easy_latest": "99.0.0"}
        body = self.body()
        self.assertIn("\nBackups: made on 2 of 7 days, newest %s 03:30\n" % wday(made[2]), body)
        self.assertTrue(body.endswith("\nUpdates: BeamMP 3.9.1 is ready to install; EasyServer 99.0.0 is out"), body)
        D.APP.updates = {"latest": "3.9.0", "installed": "3.9.0", "easy_latest": D.EASY_VERSION}
        self.assertNotIn("Updates", self.body())
        D.APP.updates = {"latest": "3.9.1", "installed": "3.9.0"}
        D.APP.settings.data["update_check"] = False
        self.assertNotIn("Updates", self.body())
        for n in os.listdir(D.BACKUP_DIR):
            os.remove(os.path.join(D.BACKUP_DIR, n))
        self.assertIn("Backups: none this week - check Settings → Automatic backups", self.body())
        D.APP.settings.data["backup_on"] = False
        self.assertNotIn("Backups", self.body())


# ============================================================================= several servers, length (8, 14)
def extra_server(iid, name):
    inst = D.Instance(iid, {"name": name})
    return inst


class Several(Base):
    def setUp(self):
        super().setUp()
        self.two = extra_server("wrtwo", "Second")
        os.makedirs(self.two.STATS_DIR, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.two.SERVER_DIR, True)
        D.INSTANCES["wrtwo"] = self.two

    def test_blocks_and_order(self):
        base = local(self.t0, 2, 12)
        self.events([{"t": base, "ev": "join", "name": "A"}, {"t": base + 600, "ev": "leave", "name": "A"}], self.two)
        d = self.full_uptime()
        d["wrtwo"] = {date_key(self.t0, i): [1440, 1440] for i in range(7)}
        self.uptime(d)
        D.APP.settings.data["backup_on"] = True
        title, body = D.weekly_text(self.t0, self.t1, False)
        self.assertNotIn("[", title)
        blocks = body.split("\n\n")
        self.assertEqual(blocks[0], "[%s]\nPlayers: nobody played this week\nServer: online 100%% of the time" % self.main.name)
        self.assertEqual(blocks[1], "[Second]\nPlayers: 1 (1 new), 10 min played in total\nServer: online 100% of the time")
        self.assertEqual(blocks[2], "[This computer]\nBackups: none this week - check Settings → Automatic backups")
        D.APP.settings.data["backup_on"] = False
        self.assertEqual(len(D.weekly_text(self.t0, self.t1, False)[1].split("\n\n")), 2)    # no empty computer block

    def test_off_all_week_block(self):
        d = self.full_uptime()
        d["wrtwo"] = {date_key(self.t0, i): [0, 1440] for i in range(7)}
        self.uptime(d)
        self.assertIn("\n\n[Second]\nServer: off all week", self.body())

    def test_too_long(self):
        base = local(self.t0, 2, 12)
        self.events([{"t": base, "ev": "join", "name": "A"}, {"t": base + 600, "ev": "leave", "name": "A"}], self.two)
        many = {}
        for i in range(60):
            many["wx%d" % i] = extra_server("wx%d" % i, "Szerver ő ű é á ü ö í ó ú number %02d xxxxxxx" % i)
        D.INSTANCES.update(many)
        D.APP.settings.data["backup_on"] = True
        body = self.body()
        self.assertLessEqual(len(body), D.WEEKLY_MAX)
        self.assertTrue(body.startswith("[%s] 0 players, no data\n\n" % self.main.name), body[:200])  # shortened
        self.assertIn("\n\n[Second]\nPlayers: 1 (1 new), 10 min played in total\n", body)  # the busiest keeps its block
        self.assertIn("\n\n[%s] 0 players, no data\n\n" % D._weekly_field(many["wx0"].name), body)
        m = re.search(r"\n\n\.\.\.and (\d+) more servers - see the dashboard\.\n\n\[This computer\]\n", body)
        self.assertTrue(m, body[-400:])
        shown = len(re.findall(r"^\[Szerver", body, re.M))
        self.assertGreater(shown, 10)
        self.assertEqual(shown + int(m.group(1)), 60)
        phone = self.body(max_bytes=3900)
        self.assertLessEqual(len(phone.encode("utf-8")), 3900)
        self.assertLess(len(re.findall(r"^\[Szerver", phone, re.M)), shown)
        self.assertIn("[This computer]", phone)
        dc = self.body(esc=D.discord_escape)
        self.assertLessEqual(len(dc), D.WEEKLY_MAX)
        self.assertIn("more servers", dc)

    def test_a_broken_server_doesnt_stop_the_others(self):
        self.uptime(self.full_uptime())
        real = D.load_reports

        def broken(inst):
            if inst.id == "wrtwo":
                raise ValueError("damaged")
            return real(inst)
        with mock.patch.object(D, "load_reports", broken), mock.patch.object(D, "log_throttled") as log:
            body = self.body()
        self.assertIn("[Second]\nServer: couldn't read this server's data", body)
        self.assertIn("Server: online 100% of the time", body)
        self.assertIn("weekly report wrtwo: ", log.call_args[0][0])

    def test_previous_server_put_back(self):
        D.use_server("wrtwo")
        D.weekly_text(self.t0, self.t1, False)
        self.assertEqual(D.I().id, "wrtwo")
        D.weekly_server(self.main, self.t0, self.t1)
        self.assertEqual(D.I().id, "wrtwo")
        D.use_server("main")
        D.weekly_server(self.two, self.t0, self.t1)
        self.assertEqual(D.I().id, "main")


# ============================================================================= the crash counter (1, 9)
class Crashes(Base):
    def snapshot(self):
        out = {}
        for root, dirs, files in os.walk(harness.TMP):
            for n in files:
                p = os.path.join(root, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[p] = (st.st_size, st.st_mtime_ns)
        return out

    def test_off_writes_nothing(self):
        self.uptime(self.full_uptime())
        before = self.snapshot()
        with mock.patch.object(D.APP, "save_state") as save:
            D.weekly_count_crash("main")
            D.weekly_text(self.t0, self.t1, True)
            D.weekly_text(self.t0, self.t1, False, max_bytes=3900, esc=D.discord_escape)
        save.assert_not_called()
        self.assertNotIn("weekly_crash", D.APP.state)
        self.assertNotIn("weekly_report", D.APP.state)
        after = self.snapshot()
        self.assertEqual(sorted(set(after) - set(before)), [])
        self.assertEqual({p: v for p, v in after.items() if p in before and before[p] != v}, {})

    def test_on_counts_keeps_50_and_10_days(self):
        self.on()
        t = D.now()
        with mock.patch.object(D.APP, "save_state") as save:
            D.weekly_count_crash("main")
            self.assertEqual(save.call_count, 1)
            wc = D.APP.state["weekly_crash"]
            self.assertEqual(len(wc["t"]["main"]), 1)
            self.assertLessEqual(abs(wc["t"]["main"][0] - t), 2)
            self.assertIsInstance(wc["since"], int)
            for _ in range(60):
                D.weekly_count_crash("main")
            self.assertEqual(len(D.APP.state["weekly_crash"]["t"]["main"]), 50)
            D.APP.state["weekly_crash"]["t"] = {"main": [t - 11 * DAY, t - 9 * DAY, t + 5 * DAY, "x"], "gone": [t - 60]}
            D.weekly_count_crash("main")
            ts = D.APP.state["weekly_crash"]["t"]
            self.assertEqual(set(ts), {"main"})                     # a deleted server's entries are dropped
            self.assertEqual(len(ts["main"]), 2)
            self.assertEqual(ts["main"][0], t - 9 * DAY)
            D.APP.settings.data["weekly_report"]["on"] = False
            n = save.call_count
            D.weekly_count_crash("main")
            self.assertEqual(save.call_count, n)
            self.assertEqual(len(D.APP.state["weekly_crash"]["t"]["main"]), 2)

    def test_counter_never_breaks(self):
        self.on()
        D.APP.state["weekly_crash"] = {"since": "x", "t": ["bad"]}
        with mock.patch.object(D.APP, "save_state", side_effect=OSError("disk full")), \
                mock.patch.object(D, "log_throttled") as log:
            D.weekly_count_crash("main")
        self.assertTrue(log.called)

    def test_other_crash_notifications_dont_count(self):
        self.on()
        with mock.patch.object(D.APP.notifier, "_save"), mock.patch.object(D.APP, "save_state"):
            item = D.APP.notifier.add("crash", "Health check failed: the server doesn't answer", "x", "error", send=False)
        try:
            self.assertNotIn("weekly_crash", D.APP.state)
        finally:
            with D.LOCK:
                if item in D.APP.notifier.items:
                    D.APP.notifier.items.remove(item)

    def run_monitor(self, is_win, status, last):
        inst = self.main
        S = D.APP._monitor_init(inst)
        S["last"], S["restarts"] = last, 0
        S["maint_next"] = D.now() + 600
        with mock.patch.object(D, "IS_WIN", is_win), \
                mock.patch.object(D.ServerManager, "status", lambda self: dict(status)), \
                mock.patch.object(D.APP.notifier, "add") as add, \
                mock.patch.object(D.ServerManager, "_win_start", create=True), \
                mock.patch.object(D.APP, "save_state"):
            D.APP._monitor_one(inst, S)
        return add

    def test_monitor_counts_a_crash_once_per_pass(self):
        self.on()
        running = {"state": "running", "pid": 1, "uptime": 5, "restarts": 0}
        add = self.run_monitor(False, {"state": "failed", "pid": 0, "uptime": 0, "restarts": 2}, running)
        self.assertEqual([c[0][0] for c in add.call_args_list if c[0][0] == "crash"], ["crash", "crash"])
        self.assertEqual(len(D.APP.state["weekly_crash"]["t"]["main"]), 1)

    @unittest.skipUnless(D.IS_WIN, "the Windows branch of the monitor (the other branches would run as Windows on Linux)")
    def test_monitor_windows_closed_unexpectedly(self):
        self.on()
        running = {"state": "running", "pid": 1, "uptime": 5, "restarts": 0}
        with D.LOCK:
            self.main.server.expected_stop = False
        self.run_monitor(True, {"state": "stopped", "pid": 0, "uptime": 0, "restarts": 0}, running)
        self.assertEqual(len(D.APP.state["weekly_crash"]["t"]["main"]), 1)

    def test_monitor_off_counts_nothing(self):
        running = {"state": "running", "pid": 1, "uptime": 5, "restarts": 0}
        self.run_monitor(False, {"state": "failed", "pid": 0, "uptime": 0, "restarts": 2}, running)
        self.assertNotIn("weekly_crash", D.APP.state)


# ============================================================================= Notifier.add's prefix keyword
class Prefix(Base):
    def test_prefix(self):
        D.INSTANCES["wrtwo"] = extra_server("wrtwo", "Second")
        with mock.patch.object(D.APP.notifier, "_save"):
            a = D.APP.notifier.add("weekly", "Weekly report: x", "y", send=False)
            b = D.APP.notifier.add("weekly", "Weekly report: x", "y", send=False, prefix=False)
        try:
            self.assertEqual(a["title"], "[%s] Weekly report: x" % self.main.name)       # default unchanged
            self.assertEqual(b["title"], "Weekly report: x")
        finally:
            with D.LOCK:
                for it in (a, b):
                    if it in D.APP.notifier.items:
                        D.APP.notifier.items.remove(it)


# ============================================================================= package 2: sending, schedule, routes
# Every sender is a mock; secrets are answered by a fake has(); the made-up token and webhook below exist only here.
HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
ALL = ("phone", "Discord", "Telegram", "webhook", "email")
SET_UP = {"ntfy_enabled": True, "discord_enabled": True, "telegram_enabled": True, "webhook_enabled": True,
          "email_enabled": True, "telegram_chat": "12345", "smtp_host": "mail.example.invalid",
          "smtp_to": "owner@example.invalid"}
CHANNEL_SECRETS = ("NTFY_TOPIC", "DISCORD_WEBHOOK", "TELEGRAM_TOKEN", "CUSTOM_WEBHOOK")
FAKE_TOKEN = "999999:FAKE-weekly-token-abcdef"
FAKE_HOOK = "https://discord.com/api/webhooks/1/FAKE-weekly-hook-xyz"


def stub_call(fn, body=None):
    """(status, answer) of one route, called on a Handler with this JSON body (no server needed)."""
    h = D.Handler.__new__(D.Handler)
    h._json = dict(body or {})
    out = []
    h.send = lambda code, obj=None, **k: out.append((code, obj))
    h.fail = lambda code, msg, **k: out.append((code, msg))
    getattr(h, fn)({})
    assert len(out) == 1, out
    return out[0]


class Sending(Base):
    """Settings with no channel, every sender a recorder, the Notifications list, state saving and the module's
    test timer and preview cache patched."""

    def setUp(self):
        # (registered first, so it runs last: after the settings are put back, the file holds them again)
        self.addCleanup(lambda: D.APP and D.write_json(D.SETTINGS_FILE, D.APP.settings.public()))
        super().setUp()
        off = {k: (False if k.endswith("_enabled") else "") for k in SET_UP}
        self.secrets = set()
        self.broken = set()
        self.sent = []                    # (label, args, kwargs, the stored key at that moment)
        self.order = []
        real_has = D.APP.secrets.has
        for p in (mock.patch.dict(D.APP.settings.data, off),
                  # the channels' secrets are made up here; every other one (the team's key ...) stays real
                  mock.patch.object(D.APP.secrets, "has", lambda k: k in self.secrets if k in CHANNEL_SECRETS else real_has(k)),
                  mock.patch.object(D, "ntfy_send", mock.MagicMock(side_effect=self.rec("phone"))),
                  mock.patch.object(D.Notifier, "send_discord", mock.MagicMock(side_effect=self.rec("Discord"))),
                  mock.patch.object(D, "telegram_send", mock.MagicMock(side_effect=self.rec("Telegram"))),
                  mock.patch.object(D, "custom_webhook_send", mock.MagicMock(side_effect=self.rec("webhook"))),
                  mock.patch.object(D.Notifier, "send_email", mock.MagicMock(side_effect=self.rec("email"))),
                  mock.patch.object(D.APP.notifier, "items", []),
                  mock.patch.object(D.APP.notifier, "_save"),
                  mock.patch.object(D.APP, "save_state", mock.MagicMock(side_effect=lambda: self.order.append("save"))),
                  mock.patch.object(D, "WEEKLY_TEST_T", [0]),
                  mock.patch.dict(D.WEEKLY_PREVIEW, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.join)
        self.uptime(self.full_uptime())

    def rec(self, label):
        def f(*a, **k):
            st = D.APP.state.get("weekly_report")
            self.order.append(label)
            if label in self.broken:
                raise ValueError("%s is down" % label)
            self.sent.append((label, a, k, st.get("key") if isinstance(st, dict) else None))
        return f

    def channels_on(self):
        D.APP.settings.data.update(SET_UP)
        self.secrets |= {"NTFY_TOPIC", "DISCORD_WEBHOOK", "TELEGRAM_TOKEN", "CUSTOM_WEBHOOK"}

    def labels(self):
        return [s[0] for s in self.sent]

    def join(self):
        th = getattr(D.APP, "weekly_thread", None)
        if th is not None:
            th.join(5)

    def at(self, t):
        p = mock.patch.object(D, "now", lambda: t)
        p.start()
        self.addCleanup(p.stop)
        return p


# ---------- 1. off writes nothing (the whole feature)
class OffWritesNothing(Sending):
    def snapshot(self):
        return Crashes.snapshot(self)

    def test_off_writes_and_sends_nothing(self):
        self.channels_on()
        key, due = D.weekly_plan(D.now(), {"day": time.localtime(D.now()).tm_wday, "hour": 9})
        D.APP.settings.data["weekly_report"] = {"on": False, "day": time.localtime(due).tm_wday, "hour": 9, "names": False}
        before = self.snapshot()
        p = self.at(due + 60)
        D.APP.weekly_report_tick()
        self.join()
        st, r = stub_call("get_weeklyreport")
        self.assertEqual(st, 200)
        D.weekly_count_crash("main")
        p.stop()
        self.assertNotIn("weekly_report", D.APP.state)
        self.assertNotIn("weekly_crash", D.APP.state)
        self.assertEqual(self.sent, [])
        self.assertEqual(D.APP.notifier.items, [])
        D.APP.save_state.assert_not_called()
        after = self.snapshot()
        self.assertEqual(sorted(set(after) - set(before)), [])
        self.assertEqual({k: v for k, v in after.items() if k in before and before[k] != v}, {})


# ---------- 10. the scheduled worker
class Worker(Sending):
    def setUp(self):
        super().setUp()
        self.channels_on()
        real = D.now()
        self.cfg = {"on": True, "day": time.localtime(real).tm_wday, "hour": 9, "names": False}
        D.APP.settings.data["weekly_report"] = dict(self.cfg)
        self.key, self.due = D.weekly_plan(real, self.cfg)

    def tick(self, t):
        with mock.patch.object(D, "now", lambda: t):
            D.APP.weekly_report_tick()
            self.join()

    def test_due_sends_once_key_first(self):
        self.tick(self.due - 60)                                   # not yet
        self.assertEqual(self.sent, [])
        self.assertNotIn("weekly_report", D.APP.state)
        self.tick(self.due + 60)
        self.assertEqual(self.labels(), list(ALL))
        self.assertEqual({s[3] for s in self.sent}, {self.key})    # the key was stored before any sender ran
        self.assertEqual(self.order[0], "save")                    # ... and saved
        st = D.APP.state["weekly_report"]
        self.assertEqual((st["key"], st["t"], st["skipped"], st["where"], st["failed"]),
                         (self.key, self.due + 60, "", list(ALL), []))
        t0, t1 = D.weekly_window(self.due)
        title = D.weekly_text(t0, t1, False)[0]
        self.assertTrue(st["text"].startswith(title + "\n\nPlayers: "), st["text"])
        self.assertNotIn("(test)", st["text"])
        n = len(self.sent)
        for later in (self.due + 70, self.due + 3600, self.due + 20 * 3600):    # again, a restart, the evening
            self.tick(later)
        self.assertEqual(len(self.sent), n)
        # the Notifications page: one short note
        self.assertEqual(len(D.APP.notifier.items), 1)
        self.assertEqual(D.APP.notifier.items[0]["kind"], "weekly")

    def test_late_more_than_a_day_is_skipped(self):
        self.tick(self.due + 25 * 3600)
        self.assertEqual(self.sent, [])
        st = D.APP.state["weekly_report"]
        self.assertEqual((st["key"], st["skipped"], st["t"]), (self.key, "late", None))
        self.assertNotIn("text", st)
        self.tick(self.due + 26 * 3600)
        self.assertEqual(self.sent, [])

    def test_a_day_late_is_still_sent_for_the_planned_days(self):
        self.tick(self.due + 23 * 3600)
        self.assertEqual(self.labels(), list(ALL))
        t0, t1 = D.weekly_window(self.due)
        self.assertEqual(self.sent[0][1][0], D.weekly_text(t0, t1, False)[0])

    def test_sent_less_than_6_days_ago_is_skipped(self):
        last = self.due - 3 * DAY
        D.APP.state["weekly_report"] = {"key": "2000-01-01", "t": last, "skipped": "", "where": ["email"], "failed": []}
        self.tick(self.due + 60)
        self.assertEqual(self.sent, [])
        st = D.APP.state["weekly_report"]
        self.assertEqual((st["key"], st["skipped"], st["t"]), (self.key, "recent", last))
        # a "last" in the future (the clock went back) doesn't block
        D.APP.state["weekly_report"] = {"key": "2000-01-01", "t": self.due + 5 * DAY}
        self.tick(self.due + 60)
        self.assertEqual(self.labels(), list(ALL))

    def test_turned_on_after_the_planned_moment_waits_for_next_week(self):
        D.APP.settings.data["weekly_report"] = dict(self.cfg, on=False)
        with mock.patch.object(D, "now", lambda: self.due + 600):
            st, r = stub_call("post_weeklyreport", {"on": True, "day": self.cfg["day"], "hour": 9})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Saved - the report goes out every %s at 09:00." % D.RECAP_DAYS[self.cfg["day"]])
        s = D.APP.state["weekly_report"]
        self.assertEqual((s["key"], s["t"], s["skipped"]), (self.key, None, ""))
        self.assertEqual(D.APP.state["weekly_crash"], {"since": self.due + 600, "t": {}})
        self.tick(self.due + 700)
        self.assertEqual(self.sent, [])
        key2, due2 = D.weekly_plan(self.due + 7 * DAY + 3600, self.cfg)     # next week: sent
        self.assertNotEqual(key2, self.key)
        self.tick(due2 + 60)
        self.assertEqual(self.labels(), list(ALL))

    def test_turned_on_before_the_planned_moment_stores_nothing(self):
        D.APP.settings.data["weekly_report"] = dict(self.cfg, on=False)
        with mock.patch.object(D, "now", lambda: self.due - 600):
            self.assertEqual(stub_call("post_weeklyreport", {"on": True})[0], 200)
        self.assertNotIn("weekly_report", D.APP.state)
        self.tick(self.due + 60)
        self.assertEqual(self.labels(), list(ALL))

    def test_lock_held_no_send(self):
        self.assertTrue(D.WEEKLY_LOCK.acquire(blocking=False))
        try:
            self.tick(self.due + 60)
        finally:
            D.WEEKLY_LOCK.release()
        self.assertEqual(self.sent, [])
        self.assertNotIn("weekly_report", D.APP.state)
        self.tick(self.due + 80)                                  # 10 s later: sent
        self.assertEqual(self.labels(), list(ALL))

    def test_saving_never_sends(self):
        # an hour earlier today: its planned moment is already past, and nothing was sent this week
        with mock.patch.object(D, "now", lambda: self.due + 3600):
            st, r = stub_call("post_weeklyreport", {"hour": 8})
        self.assertEqual(st, 200, r)
        s = D.APP.state["weekly_report"]
        self.assertEqual((s["key"], s["skipped"]), (self.key, ""))
        self.tick(self.due + 3700)
        self.assertEqual(self.sent, [])
        # a change of day after this week's report: no second report within the week
        D.APP.settings.data["weekly_report"] = dict(self.cfg)
        D.APP.state.pop("weekly_report")
        self.tick(self.due + 60)
        self.assertEqual(len(self.sent), 5)
        tomorrow = (self.cfg["day"] + 1) % 7
        with mock.patch.object(D, "now", lambda: self.due + 3600):
            self.assertEqual(stub_call("post_weeklyreport", {"day": tomorrow})[0], 200)
        key3, due3 = D.weekly_plan(self.due + DAY + 3600, dict(self.cfg, day=tomorrow))
        self.tick(due3 + 60)
        self.assertEqual(len(self.sent), 5)
        self.assertEqual(D.APP.state["weekly_report"]["skipped"], "recent")

    def test_a_save_during_the_send_keeps_the_result(self):
        """The owner saves another day while the report is being sent: the record still gets where it went."""
        real = D.weekly_send
        yesterday = (self.cfg["day"] - 1) % 7

        def slow(*a, **k):
            with mock.patch.object(D, "now", lambda: self.due + 90):
                self.assertEqual(stub_call("post_weeklyreport", {"day": yesterday})[0], 200)
            return real(*a, **k)
        with mock.patch.object(D, "weekly_send", slow):
            self.tick(self.due + 60)
        st = D.APP.state["weekly_report"]
        self.assertNotEqual(st["key"], self.key)                 # the save marked yesterday's period as done
        self.assertEqual((st["t"], st["where"]), (self.due + 60, list(ALL)))
        self.assertIn("text", st)
        self.assertEqual(len(self.sent), 5)

    def test_off_to_on_keeps_the_last_send_time(self):
        """Turned off after a report and on again with another day in the same week: the 6-day rule still holds."""
        self.tick(self.due + 60)
        self.assertEqual(len(self.sent), 5)
        with mock.patch.object(D, "now", lambda: self.due + 120):
            stub_call("post_weeklyreport", {"on": False})
        n = self.order.count("save")
        self.assertEqual(D.APP.state["weekly_report"]["key"], self.key)        # off: nothing written
        tomorrow = (self.cfg["day"] + 1) % 7
        with mock.patch.object(D, "now", lambda: self.due + DAY + 7200):
            stub_call("post_weeklyreport", {"on": True, "day": tomorrow})
        self.assertGreater(self.order.count("save"), n)
        self.assertEqual(D.APP.state["weekly_report"]["t"], self.due + 60)
        key3, due3 = D.weekly_plan(self.due + 2 * DAY, dict(self.cfg, day=tomorrow))
        self.assertLessEqual(due3, self.due + DAY + 7200)                    # tomorrow's moment had passed: done
        self.assertEqual(D.APP.state["weekly_report"]["key"], key3)
        self.tick(self.due + DAY + 7300)
        self.assertEqual(len(self.sent), 5)

    def test_on_to_off_writes_nothing(self):
        before = dict(D.APP.state)
        with mock.patch.object(D, "now", lambda: self.due + 60):
            st, r = stub_call("post_weeklyreport", {"on": False})
        self.assertEqual((st, r["note"]), (200, "Saved - the weekly report is off."))
        self.assertEqual(D.APP.state, before)
        D.APP.save_state.assert_not_called()
        self.tick(self.due + 120)
        self.assertEqual(self.sent, [])


# ---------- 11. delivery
class Delivery(Sending):
    def test_only_channels_switched_on_and_set_up(self):
        t0, t1 = self.t0, self.t1
        self.assertEqual(D.weekly_channels(), [])
        self.channels_on()
        self.assertEqual(D.weekly_channels(), list(ALL))
        for setting, secret, label in (("ntfy_enabled", "NTFY_TOPIC", "phone"),
                                       ("discord_enabled", "DISCORD_WEBHOOK", "Discord"),
                                       ("telegram_enabled", "TELEGRAM_TOKEN", "Telegram"),
                                       ("webhook_enabled", "CUSTOM_WEBHOOK", "webhook")):
            with mock.patch.dict(D.APP.settings.data, {setting: False}):
                self.assertNotIn(label, D.weekly_channels())
            self.secrets.discard(secret)
            self.assertNotIn(label, D.weekly_channels())
            self.secrets.add(secret)
        for k, label in (("telegram_chat", "Telegram"), ("email_enabled", "email"), ("smtp_host", "email"),
                         ("smtp_to", "email")):
            with mock.patch.dict(D.APP.settings.data, {k: ""}):
                self.assertNotIn(label, D.weekly_channels())
        self.assertEqual(D.weekly_channels(), list(ALL))
        with mock.patch.dict(D.APP.settings.data, {"ntfy_enabled": False, "email_enabled": False}):
            r = D.weekly_send(t0, t1, False)
        self.assertEqual(self.labels(), ["Discord", "Telegram", "webhook"])
        self.assertEqual(r["where"], ["Discord", "Telegram", "webhook"])

    def test_a_failing_sender_doesnt_stop_the_others(self):
        self.channels_on()
        self.broken = {"Discord", "email"}
        r = D.weekly_send(self.t0, self.t1, False)
        self.assertEqual(self.labels(), ["phone", "Telegram", "webhook"])
        self.assertEqual(r["where"], ["phone", "Telegram", "webhook"])
        self.assertEqual(r["failed"], ["Discord: ValueError: Discord is down", "email: ValueError: email is down"])
        item = D.APP.notifier.items[0]
        self.assertEqual(item["delivery"], ["phone", "Telegram", "webhook", "Discord failed", "email failed"])
        self.assertEqual(item["message"], "Sent to phone, Telegram and webhook. Read it under Settings → Weekly report. "
                                          "These didn't work: Discord and email.")

    def test_copies_note_and_link(self):
        D.INSTANCES["wrtwo"] = extra_server("wrtwo", "Second")
        base = local(self.t0, 2, 12)
        self.events([{"t": base, "ev": "join", "name": "_bob_"}, {"t": base + 7200, "ev": "leave", "name": "_bob_"},
                     {"t": base + 60, "ev": "count", "n": 3}, {"t": base + 70, "ev": "race"}])
        self.channels_on()
        D.use_server("wrtwo")
        r = D.weekly_send(self.t0, self.t1, True)
        self.assertEqual(D.I().id, "wrtwo")                       # the previous server is put back
        got = {s[0]: s for s in self.sent}
        title = r["title"]
        # phone: the byte-limited copy and the tap link (the only address anywhere)
        ph = got["phone"][1]
        self.assertEqual((ph[0], ph[2], ph[3]), (title, "info", D.dashboard_url(None, notify=True)))
        self.assertEqual(ph[1], D.weekly_text(self.t0, self.t1, True, max_bytes=3900)[1])
        dc = got["Discord"]
        self.assertEqual(dc[1][:3], (title, D.weekly_text(self.t0, self.t1, True, esc=D.discord_escape)[1], "info"))
        self.assertEqual(dc[2], {"footer": "BeamMP EasyServer"})
        self.assertIn("\\_bob\\_", dc[1][1])
        self.assertEqual(got["Telegram"][1][0], "%s\n%s" % (title, r["body"]))
        self.assertIn("_bob_", r["body"])
        self.assertNotIn("\\_bob\\_", got["Telegram"][1][0])
        self.assertEqual(got["webhook"][1], (title, r["body"], "info", "weekly", ""))
        self.assertEqual(got["email"][1], (title, r["body"]))
        for label, a, k, _ in self.sent:
            for x in a[:2]:                                       # (the phone's tap link is its 4th argument)
                self.assertNotIn("http", x, label)
        # the Notifications page: no "[server]" prefix, where it went, no number and no name of the report
        self.assertEqual(len(D.APP.notifier.items), 1)
        item = D.APP.notifier.items[0]
        self.assertEqual(item["title"], title)
        self.assertFalse(item["title"].startswith("["))
        self.assertEqual(item["delivery"], list(ALL))
        self.assertEqual(item["message"], "Sent to phone, Discord, Telegram, webhook and email. "
                                          "Read it under Settings → Weekly report.")
        self.assertIsNone(re.search(r"\d", item["message"]))
        self.assertNotIn("bob", item["message"])
        self.assertEqual(item["server"], "main")
        self.assertEqual(item["level"], "info")

    def test_no_channel(self):
        r = D.weekly_send(self.t0, self.t1, False)
        self.assertEqual((r["where"], r["failed"], self.sent), ([], [], []))
        self.assertEqual(D.APP.notifier.items[0]["message"], "Read it under Settings → Weekly report.")
        self.assertEqual(D.APP.notifier.items[0]["delivery"], [])

    def test_errors_never_hold_a_secret(self):
        """The real Discord and Telegram senders with made-up secrets and a refusing network: neither the token nor
        the webhook address reaches the failed list, the note or the Notifications page."""
        import io
        import urllib.error
        self.channels_on()
        D.APP.settings.data.update(ntfy_enabled=False, webhook_enabled=False, email_enabled=False)
        fake = {"TELEGRAM_TOKEN": FAKE_TOKEN, "DISCORD_WEBHOOK": FAKE_HOOK}

        def refuse(req, *a, **k):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b'{"description": "Unauthorized"}'))
        discord = mock.MagicMock(side_effect=lambda *a, **k: Delivery._orig_discord(D.APP.notifier, *a, **k))
        with mock.patch.object(D.APP.secrets, "get", lambda k, *a: fake.get(k, "")), \
                mock.patch.object(D.Notifier, "send_discord", discord), \
                mock.patch.object(D, "telegram_send", Delivery._orig_telegram), \
                mock.patch.object(D.urllib.request, "urlopen", refuse), \
                mock.patch.object(D, "valid_webhook", lambda u: True):
            r = D.weekly_send(self.t0, self.t1, False)
            ans = stub_call("post_weeklyreport_test")[1]
        self.assertEqual(r["where"], [])
        self.assertEqual([x.split(":")[0] for x in r["failed"]], ["Discord", "Telegram"])
        self.assertEqual(discord.call_count, 2)
        text = json.dumps([r, ans, D.APP.notifier.items])
        for secret in (FAKE_TOKEN, FAKE_HOOK, "FAKE-weekly"):
            self.assertNotIn(secret, text)

    @classmethod
    def setUpClass(cls):
        cls._orig_discord = D.Notifier.send_discord
        cls._orig_telegram = D.telegram_send


# ---------- 12. the routes
class Routes(Sending):
    def test_get_fields(self):
        st, r = stub_call("get_weeklyreport")
        self.assertEqual(st, 200)
        self.assertEqual(set(r), {"on", "day", "hour", "names", "days", "channels", "shared_discord", "names_public",
                                  "now", "container", "preview", "last", "next"})
        self.assertEqual((r["on"], r["day"], r["hour"], r["names"]), (False, 0, 9, False))
        self.assertEqual(r["days"], list(D.RECAP_DAYS))
        self.assertEqual((r["channels"], r["shared_discord"], r["names_public"], r["container"]), ([], False, False, False))
        self.assertIsNone(r["last"])
        self.assertIsNone(r["next"])
        t0, t1 = D.weekly_window(r["now"])
        self.assertEqual(r["preview"], dict(zip(("title", "text"), D.weekly_text(t0, t1, False))))
        self.channels_on()
        self.on()
        D.APP.state["weekly_report"] = {"key": "2026-11-30", "t": 5, "where": ["Discord"], "failed": [], "skipped": "",
                                        "text": "Weekly report: x"}
        with mock.patch.dict(D.APP.settings.data, {"discord_bridge": True}), mock.patch.object(D, "CONTAINER", "docker"):
            st, r = stub_call("get_weeklyreport")
        self.assertEqual((r["channels"], r["shared_discord"], r["names_public"], r["container"]), (list(ALL), True, True, True))
        self.assertEqual(r["last"]["text"], "Weekly report: x")
        self.assertGreater(r["next"], r["now"])
        self.assertEqual(time.localtime(r["next"]).tm_hour, 9)
        self.assertEqual(time.localtime(r["next"]).tm_wday, 0)
        self.assertFalse(stub_call("get_weeklyreport")[1]["shared_discord"])
        self.secrets.discard("DISCORD_WEBHOOK")
        with mock.patch.dict(D.APP.settings.data, {"discord_bridge": True}):
            self.assertFalse(stub_call("get_weeklyreport")[1]["shared_discord"])
        with mock.patch.dict(self.main.meta, {"recap": {"on": True}}):
            self.secrets.add("DISCORD_WEBHOOK")
            self.assertTrue(stub_call("get_weeklyreport")[1]["shared_discord"])
        self.assertEqual(self.sent, [])

    def test_preview_cached_and_with_names(self):
        base = local(self.t0, 2, 12)
        self.events([{"t": base, "ev": "join", "name": "Zed"}, {"t": base + 600, "ev": "leave", "name": "Zed"}])
        self.on(names=True)
        a = stub_call("get_weeklyreport")[1]["preview"]["text"]
        self.assertIn("New players: Zed", a)
        os.remove(os.path.join(self.main.STATS_DIR, "events.log"))
        self.assertEqual(stub_call("get_weeklyreport")[1]["preview"]["text"], a)        # cached
        t = D.now() + 61
        with mock.patch.object(D, "now", lambda: t):
            self.assertNotIn("Zed", stub_call("get_weeklyreport")[1]["preview"]["text"])

    def test_bad_day_and_hour(self):
        for body in ({"day": 7}, {"day": -1}, {"day": "x"}, {"day": True}, {"day": "3"}, {"hour": 24}, {"hour": -1},
                     {"hour": 1.5}, {"on": True, "hour": False}):
            self.assertEqual(stub_call("post_weeklyreport", body), (400, "Pick a day and an hour from the lists"), body)
        self.assertEqual(D.weekly_cfg(), {"on": False, "day": 0, "hour": 9, "names": False})
        self.assertNotIn("weekly_crash", D.APP.state)
        st, r = stub_call("post_weeklyreport", {"on": True, "day": 6, "hour": 0, "names": True})
        self.assertEqual((st, r["note"]), (200, "Saved - the report goes out every Sunday at 00:00."))
        self.assertEqual(D.weekly_cfg(), {"on": True, "day": 6, "hour": 0, "names": True})
        self.assertEqual(D.APP.settings.data["weekly_report"], {"on": True, "day": 6, "hour": 0, "names": True})

    def test_test_route(self):
        D.APP.state["weekly_report"] = {"key": "x", "t": 1, "where": [], "failed": [], "skipped": ""}
        keep = json.dumps(D.APP.state["weekly_report"])
        st, r = stub_call("post_weeklyreport_test")                 # works while off, no channel
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "No alert channel is on, so the test went only to the Notifications page. "
                                    "The preview below shows the text.")
        self.assertEqual(len(D.APP.notifier.items), 1)
        self.assertTrue(D.APP.notifier.items[0]["title"].endswith(" (test)"))
        self.assertEqual(stub_call("post_weeklyreport_test"), (429, "Wait a minute before sending another test"))
        D.WEEKLY_TEST_T[0] = 0
        self.channels_on()
        self.broken = {"email"}
        st, r = stub_call("post_weeklyreport_test")
        self.assertEqual(st, 200)
        self.assertEqual(r["note"], "Test report sent to phone, Discord, Telegram and webhook. "
                                    "These didn't work: email: ValueError: email is down.")
        self.assertEqual((r["where"], r["failed"]), (["phone", "Discord", "Telegram", "webhook"],
                                                     ["email: ValueError: email is down"]))
        self.assertTrue(all(s[1][0].endswith(" (test)") for s in self.sent if s[0] != "Telegram"))
        D.WEEKLY_TEST_T[0] = 0
        self.broken = set(ALL)
        st, r = stub_call("post_weeklyreport_test")
        self.assertTrue(r["note"].startswith("These didn't work: phone: ValueError"), r["note"])
        D.WEEKLY_TEST_T[0] = 0
        self.assertTrue(D.WEEKLY_LOCK.acquire(blocking=False))
        try:
            self.assertEqual(stub_call("post_weeklyreport_test"),
                             (409, "A report is being sent right now - try again in a minute"))
        finally:
            D.WEEKLY_LOCK.release()
        self.assertEqual(json.dumps(D.APP.state["weekly_report"]), keep)     # tests never touch the record
        self.assertNotIn("weekly_crash", D.APP.state)

    def test_tables(self):
        for m, p in (("GET", "/api/weeklyreport"), ("HEAD", "/api/weeklyreport"), ("POST", "/api/weeklyreport"),
                     ("POST", "/api/weeklyreport/test")):
            self.assertEqual(D.required_role(m, p), "owner", (m, p))
            self.assertEqual(D.perm_group(m, p), "owner", (m, p))
        self.assertEqual(D.api_handler_name("POST", "/api/weeklyreport/test"), "post_weeklyreport_test")
        self.assertEqual(D.ACTION_LABELS["/api/weeklyreport"], "Changed the weekly report")
        self.assertEqual(D.ACTION_LABELS["/api/weeklyreport/test"], "Sent a test weekly report")
        self.assertNotIn("/api/weeklyreport", D.CONTAINER_OFF)
        self.assertNotIn("weekly_report", json.dumps(D.EXPORT_SETTINGS_KEYS))

    def test_settings_route_never_touches_it(self):
        """13: clean_settings doesn't know the key, GET /api/settings leaves it out."""
        self.assertNotIn("weekly_report", D.clean_settings({"weekly_report": {"on": True}}))


@unittest.skipUnless(HTTP, "live tests run on Linux")
class RoutesHttp(Sending):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def test_only_the_owner(self):
        o = self.owner
        st, r, _ = o.call("/api/roles", {"action": "save", "name": "Everything", "perms": list(D.PERM_IDS)})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        self.addCleanup(o.call, "/api/roles", {"action": "delete", "id": rid})
        clients = []
        for name, rl in (("wkadmin", "admin"), ("wkmod", "moderator"), ("wkviewer", "viewer"), ("wkcustom", rid)):
            o.call("/api/users", {"action": "delete", "name": name})
            st, r, _ = o.call("/api/users", {"action": "add", "name": name, "role": rl, "password": name + "-password-1"})
            self.assertEqual(st, 200, r)
            self.addCleanup(o.call, "/api/users", {"action": "delete", "name": name})
            c = harness.Client(self.base)
            self.assertEqual(c.login(name + "-password-1", name), 200)
            clients.append((name, c))
        for name, c in clients:
            self.assertEqual(c.call("/api/weeklyreport")[0], 403, name)
            self.assertEqual(c.call("/api/weeklyreport", method="HEAD")[0], 403, name)
            self.assertEqual(c.call("/api/weeklyreport", {"on": True})[0], 403, name)
            self.assertEqual(c.call("/api/weeklyreport/test", {})[0], 403, name)
        self.assertEqual(D.weekly_cfg()["on"], False)
        self.assertEqual(self.sent, [])
        self.assertEqual(D.APP.notifier.items, [])
        # the owner: GET works; a POST without the CSRF header doesn't
        st, r, _ = o.call("/api/weeklyreport")
        self.assertEqual(st, 200, r)
        self.assertIn("preview", r)
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = o.jar, o.op
        self.assertEqual(nocsrf.call("/api/weeklyreport", {"on": True})[0], 403)
        self.assertEqual(nocsrf.call("/api/weeklyreport/test", {})[0], 403)
        self.assertFalse(D.weekly_cfg()["on"])
        st, r, _ = o.call("/api/weeklyreport", {"day": 9})
        self.assertEqual((st, r.get("error")), (400, "Pick a day and an hour from the lists"))
        st, r, _ = o.call("/api/weeklyreport/test", {})
        self.assertEqual(st, 200, r)
        self.assertEqual(o.call("/api/weeklyreport/test", {})[0], 429)
        self.assertNotIn("weekly_report", D.APP.state)

    def test_settings_route(self):
        o = self.owner
        st, r, _ = o.call("/api/settings")
        self.assertEqual(st, 200)
        self.assertNotIn("weekly_report", r)
        o.call("/api/settings", {"weekly_report": {"on": True, "day": 3, "hour": 3, "names": True}})
        self.assertEqual(D.weekly_cfg(), {"on": False, "day": 0, "hour": 9, "names": False})
        self.assertNotIn("weekly_report", D.APP.state)



# ---------------------------------------------------------------- package 3: the settings card (source checks)
def ui_src(name):
    with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", name), encoding="utf-8") as f:
        return f.read()


# Every UI string of spec section 6, as the translation tool lists it ({} for each filled-in part; the tool joins
# "{} {}" into one "{}", so the pill "On · {day} {hour}" is "On · {}")
CARD_TEXTS = [
    "Weekly report", "On · {}", "Off",
    "Once a week, a short summary of your servers goes to the same places as your notifications: how many people played, the busiest time, player reports, crashes, backups and updates.",
    "Send me a weekly report", "Off by default", "Day", "Time", "This computer's clock says {} now.",
    "In the Docker version this is the container's clock (UTC unless your panel sets TZ).", "Show player names",
    "Off: only numbers. On: the 3 players who played most and the names of new players. The report never lists who was reported or banned.",
    "Goes to: {}.",
    "The Notifications page only gets a short note that it was sent, because every team member can read that page.",
    "No alert channel is on, so the report is only kept here on this card. Turn on Discord, email, the phone app or Telegram first.",
    "Your Discord alerts use the same channel as your community posts (chat bridge, events, recap or results). Players there will see this report too, including crashes and waiting updates.",
    "Discord, Telegram and webhook channels can often be read by other people. With names on, they see who played.",
    "Preview (the last 7 full days)", "Last report", "Show the last report", "Last sent {} to {}.", "Last sent {}.",
    "Didn't arrive: {}", "This week's report was skipped: the computer was asleep or off at the planned time.",
    "This week's report was skipped: one was sent less than 6 days before.", "Not sent yet.", "Next report: {}",
    "Save", "Send a test now", "Sending…",
]


class Card(unittest.TestCase):
    def setUp(self):
        s = ui_src("settings-cards.jsx")
        self.card = s[s.index("export function WeeklyReport()"):s.index("/* ---------------- Discord bot */")]

    def test_every_ui_string_is_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        keys = importlib.import_module("i18n").keys
        self.assertEqual([k for k in CARD_TEXTS if k not in keys], [])

    def test_owner_only_and_placed_after_the_notification_save(self):
        page = ui_src("settings.jsx")
        self.assertIn("const { SESSION } = S(), owner = SESSION.role === \"owner\" || !SESSION.role", page)
        i = page.index("{owner && <WeeklyReport />}")
        self.assertLess(page.index("Save notification settings</button>"), i)
        self.assertLess(i, page.index("<Phone />"))
        # drawn only for the owner, so no other role makes the GET (no 403, no error toast)
        self.assertEqual(page.count("<WeeklyReport"), 1)
        self.assertEqual(self.card.count('useLoad("/api/weeklyreport")'), 1)
        self.assertNotIn("/api/weeklyreport", ui_src("app.jsx"))           # not prefetched for every role

    def test_requests_match_the_routes(self):
        save = self.card[self.card.index("const save ="):self.card.index("const test =")]
        self.assertIn('post("/api/weeklyreport", { on: chk("wr_on"), day: sel("wr_day"), hour: sel("wr_hour"), names: chk("wr_names") }', save)
        self.assertIn("again", save)
        self.assertIn('post("/api/weeklyreport/test", {}', self.card)
        self.assertIn('busy ? "Sending…" : "Send a test now"', self.card)
        for f in ("days", "channels", "shared_discord", "names_public", "now", "container", "preview", "last", "next"):
            self.assertRegex(self.card, r"\bd\.%s\b" % f, f)

    def test_report_text_is_plain_text_and_not_translated(self):
        self.assertNotIn("dangerouslySetInnerHTML", self.card)
        box = ui_src("settings-cards.jsx")
        box = box[box.index("const WrBox"):]
        box = box[:box.index("\n")]
        self.assertIn("data-notr", box)
        self.assertIn('whiteSpace: "pre-wrap"', box)
        self.assertIn("<WrBox title={d.preview.title} text={d.preview.text} />", self.card)
        self.assertRegex(self.card, r"<details[^>]*>(?:(?!open)[^\n])*<summary[^>]*>\{\"Show the last report\"\}</summary><WrBox text=\{last\.text\} />")

    def test_warnings_and_lines_follow_the_answer(self):
        c = self.card
        self.assertIn("{!ch.length && <Warn>", c)
        self.assertIn("{d.shared_discord && <Warn>", c)
        self.assertIn("{nm && d.names_public && <Warn>", c)
        self.assertIn("{d.container && ", c)
        self.assertIn('last.skipped === "late"', c)
        self.assertIn('last.skipped === "recent"', c)
        self.assertIn("{d.on && d.next && ", c)

    def test_no_horizontal_overflow_styles_in_the_card(self):
        self.assertNotRegex(self.card, r"[^x-]width: ?\d{3,}")
        self.assertIn('overflowWrap: "anywhere"', self.card)

    def test_search_and_build(self):
        self.assertIn('["settings", "Weekly report", "weekly summary report email discord players week"],', ui_src("search-places.js"))
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for t in ("/api/weeklyreport/test", "Preview (the last 7 full days)", "Show the last report",
                  "The report never lists who was reported or banned."):
            self.assertIn(t, page, "run: cd dashboard/ui && node build.mjs")


if __name__ == "__main__":
    unittest.main()
