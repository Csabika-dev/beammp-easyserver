"""Planned events in 1.20 (Config -> Events), work package 1: skip once, every day, the next starts, steps that
start games and send chat lines by themselves, "If nobody is around" and "If the server is off". The plugin side
(the "game" action line) runs with the real plugin when Lua is installed. Only the Http class needs Linux.
Work package 2: sign-up in the game (/event), signup.txt and signups.tsv, the look-alike fix in Discord linking,
the sign-up routes. The Http and SignupHttp classes need Linux; everything else runs on Windows too.
Work package 3: the pings at the start and the reminder, the "won't happen" post, and Discord's Events list (the
worker runs against a local stand-in for Discord's API, never the real one).
Work package 4: the sign-up count in the announcements, /events in Discord and the public status page (counts
only), and the Events card's sign-up and Discord settings, sign-up lists, HOWTO and search entries (UI sources,
their plain logic run in node when it is installed)."""
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import harness
from harness import D
import test_sec_plugin as SP


def lt(y, mo, d, h=12, mi=0):
    return int(time.mktime((y, mo, d, h, mi, 0, 0, 0, -1)))


def fmt(st):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(st))


def old_next_start(e, t):
    """event_next_start as 1.19.0 had it: every event shape from before must give the same answer."""
    h, m = (int(x) for x in e["at"].split(":"))
    if e.get("date"):
        try:
            y, mo, d = (int(x) for x in e["date"].split("-"))
            st = int(time.mktime((y, mo, d, h, m, 0, 0, 0, -1)))
        except (ValueError, OverflowError):
            return None
        return st if st >= t - 60 else None
    lt_ = time.localtime(t)
    for add in range(0, 8):
        day = time.localtime(time.mktime((lt_.tm_year, lt_.tm_mon, lt_.tm_mday + add, 0, 0, 0, 0, 0, -1)))
        if day.tm_wday not in e["days"]:
            continue
        st = int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday, h, m, 0, 0, 0, -1)))
        if st >= t - 60:
            return st
    return None


TUE = {"id": "tue", "name": "Tuesday night", "days": [1], "at": "19:00", "minutes": 60, "map": "gridmap_v2", "on": True}


class Schedule(unittest.TestCase):
    def test_old_shapes_are_unchanged(self):
        rnd = random.Random(120)
        t0 = lt(2026, 12, 1, 0, 0)
        for _ in range(400):
            days = sorted(rnd.sample(range(7), rnd.randint(1, 7)))
            at = "%02d:%02d" % (rnd.randint(0, 23), rnd.choice((0, 15, 30, 59)))
            e = {"days": days, "at": at}
            if rnd.random() < 0.2:
                e = {"days": [], "at": at, "date": time.strftime("%Y-%m-%d", time.localtime(t0 + rnd.randint(-5, 30) * 86400))}
            t = t0 + rnd.randint(0, 60 * 86400)
            self.assertEqual(D.event_next_start(e, t), old_next_start(e, t), (e, t))
            self.assertEqual(D.event_next_start(dict(e, skip=[]), t), old_next_start(e, t), (e, t))

    def test_the_card_example(self):
        """WP1 acceptance: every Tuesday 19:00 seen on Wed 2 Dec 2026 is Tue 8 Dec, then 15 and 22 Dec."""
        t = lt(2026, 12, 2)
        starts = D.event_starts(TUE, t, 3)
        self.assertEqual([fmt(s) for s in starts], ["2026-12-08 19:00", "2026-12-15 19:00", "2026-12-22 19:00"])
        self.assertEqual(D.occ_date(starts[0]), "2026-12-08")
        e = dict(TUE, skip=["2026-12-08"])                 # Skip next
        self.assertEqual(fmt(D.event_next_start(e, t)), "2026-12-15 19:00")
        self.assertEqual([fmt(s) for s in D.event_starts(e, t, 3)], ["2026-12-15 19:00", "2026-12-22 19:00", "2026-12-29 19:00"])
        # a skipped day stays skipped when the time changes (critic: dates, not unix starts)
        self.assertEqual(fmt(D.event_next_start(dict(e, at="20:00"), t)), "2026-12-15 20:00")

    def test_many_skipped_weeks_still_have_a_start(self):
        t = lt(2026, 12, 2)
        skip = [time.strftime("%Y-%m-%d", time.localtime(lt(2026, 12, 8) + w * 7 * 86400)) for w in range(12)]
        st = D.event_next_start(dict(TUE, skip=skip), t)
        self.assertIsNotNone(st)
        self.assertEqual(fmt(st), time.strftime("%Y-%m-%d", time.localtime(lt(2026, 12, 8) + 12 * 7 * 86400)) + " 19:00")

    def test_every_day(self):
        e = dict(TUE, days=list(range(7)), at="18:00")
        t = lt(2026, 12, 2, 12)
        self.assertEqual([fmt(s) for s in D.event_starts(e, t, 3)], ["2026-12-02 18:00", "2026-12-03 18:00", "2026-12-04 18:00"])
        self.assertEqual(fmt(D.event_next_start(e, lt(2026, 12, 2, 19))), "2026-12-03 18:00")
        self.assertEqual(fmt(D.event_next_start(dict(e, skip=["2026-12-02", "2026-12-03"]), t)), "2026-12-04 18:00")

    def test_one_off(self):
        e = dict(TUE, days=[], date="2026-12-10")
        t = lt(2026, 12, 2)
        self.assertEqual([fmt(s) for s in D.event_starts(e, t, 3)], ["2026-12-10 19:00"])
        self.assertIsNone(D.event_next_start(dict(e, skip=["2026-12-10"]), t))
        self.assertEqual(D.event_starts(dict(e, skip=["2026-12-10"]), t), [])

    def test_still_open_for_a_minute_after_the_start(self):
        st = lt(2026, 12, 8, 19)
        self.assertEqual(D.event_next_start(TUE, st + 59), st)
        self.assertEqual(fmt(D.event_next_start(TUE, st + 61)), "2026-12-15 19:00")

    def test_time_zone_text(self):
        self.assertRegex(D.event_tz(), r"^UTC([+-]\d\d:\d\d)?$")

    @unittest.skipUnless(hasattr(time, "tzset"), "time.tzset is missing (Windows)")
    def test_dst_days(self):
        old = os.environ.get("TZ")

        def back():
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()
        self.addCleanup(back)
        os.environ["TZ"] = "Europe/Budapest"
        time.tzset()
        e = dict(TUE, days=[6], at="02:30")              # Sundays 02:30
        # spring forward: Sunday 29 March 2026 has no 02:30 - one start, never two, never none
        t = lt(2026, 3, 28, 12)
        st = D.event_next_start(e, t)
        self.assertEqual(time.strftime("%Y-%m-%d", time.localtime(st)), "2026-03-29")
        self.assertEqual(time.strftime("%Y-%m-%d", time.localtime(D.event_next_start(e, st + 61))), "2026-04-05")
        # fall back: Sunday 25 October 2026 has 02:30 twice - it runs once
        t = lt(2026, 10, 24, 12)
        st = D.event_next_start(e, t)
        self.assertEqual(time.strftime("%Y-%m-%d", time.localtime(st)), "2026-10-25")
        self.assertEqual(time.strftime("%Y-%m-%d", time.localtime(D.event_next_start(e, st + 61))), "2026-11-01")


TRACKS = [{"name": "Hill climb", "map": "gridmap_v2", "kind": "sprint"}, {"name": "Ring", "map": "", "kind": "loop"},
          {"name": "Coast", "map": "west_coast_usa", "kind": "loop"}]
AVAIL = {"gridmap_v2", "west_coast_usa"}


def ev(**kw):
    e = {"name": "Derby night", "days": [1], "at": "19:00", "minutes": 60, "map": "gridmap_v2", "announce": 30, "on": True}
    e.update(kw)
    return e


class Validation(unittest.TestCase):
    def clean(self, e):
        return D.clean_event(e, AVAIL, {"cars.zip"}, TRACKS)

    def err(self, e):
        return self.clean(e)[1]

    def test_old_event_shape_is_stored_as_before(self):
        e, err = self.clean(ev(id="abc"))
        self.assertIsNone(err)
        self.assertEqual(set(e), {"id", "name", "days", "at", "minutes", "map", "mods", "announce", "ping", "text", "on",
                                  "date", "game", "results"})

    def test_steps_are_cleaned_and_sorted(self):
        e, err = self.clean(ev(steps=[{"after": 20, "do": "race", "track": "Hill climb", "laps": 3},
                                      {"after": 5, "do": "derby", "minutes": 10, "junk": 1},
                                      {"after": 0, "do": "say", "text": " Welcome\nto derby night! "}],
                               empty="skip", power="start"))
        self.assertIsNone(err)
        self.assertEqual(e["steps"], [{"after": 0, "do": "say", "text": "Welcome to derby night!"},
                                      {"after": 5, "do": "derby", "minutes": 10},
                                      {"after": 20, "do": "race", "track": "Hill climb", "laps": 3}])
        self.assertEqual((e["empty"], e["power"]), ("skip", "start"))
        e = self.clean(ev(steps=[], empty="run", power="leave"))[0]
        self.assertNotIn("steps", e)
        self.assertNotIn("empty", e)
        self.assertNotIn("power", e)

    def test_every_rule_of_4_2(self):
        self.assertEqual(self.err(ev(every=2, **{"from": "2026-12-08"})), "bad repeat")
        self.assertIsNone(self.err(ev(every=1)))
        self.assertEqual(self.err(ev(steps=[{"after": 1, "do": "say", "text": "x"}] * 7)), "At most 6 steps in Derby night")
        self.assertEqual(self.err(ev(steps="derby")), "bad step")
        self.assertEqual(self.err(ev(steps=["derby"])), "bad step")
        self.assertEqual(self.err(ev(steps=[{"after": 60, "do": "say", "text": "x"}])), "Step 1 of Derby night must start before the event ends")
        self.assertEqual(self.err(ev(steps=[{"after": -1, "do": "say", "text": "x"}])), "Step 1 of Derby night must start before the event ends")
        self.assertEqual(self.err(ev(steps=[{"after": "soon", "do": "say", "text": "x"}])), "Step 1 of Derby night must start before the event ends")
        self.assertEqual(self.err(ev(steps=[{"after": 1, "do": "koth", "minutes": 5}])), "bad step")
        self.assertEqual(self.err(ev(steps=[{"after": 1, "do": "restart"}])), "bad step")
        self.assertEqual(self.err(ev(steps=[{"after": 0, "do": "say", "text": "ok"}, {"after": 1, "do": "say", "text": " \n "}])),
                         "Write the message for step 2 of Derby night")
        self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Coast"}])),
                         "There's no race track called Coast on the map of Derby night")
        self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Hill"}])),
                         "There's no race track called Hill on the map of Derby night")      # exact names only
        self.assertIsNone(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Ring"}])))   # a track for every map
        self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Ring", "laps": 21}])), "bad step")
        self.assertEqual(self.clean(ev(steps=[{"after": 5, "do": "race", "track": "Ring"}]))[0]["steps"][0]["laps"], 3)
        for m in (2, 31, None, "x"):
            self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "tag", "minutes": m}])), "Game steps last 3 to 30 minutes")
        self.assertIsNone(self.err(ev(steps=[{"after": 5, "do": "hide", "minutes": 30}])))
        # a game must not start before the one before has ended (+2 minutes; a race counts as 10)
        self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "derby", "minutes": 10}, {"after": 16, "do": "tag", "minutes": 5}])),
                         "Step 2 of Derby night starts before the game before it ends")
        self.assertIsNone(self.err(ev(steps=[{"after": 5, "do": "derby", "minutes": 10}, {"after": 17, "do": "tag", "minutes": 5}])))
        self.assertEqual(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Ring"}, {"after": 16, "do": "derby", "minutes": 5}])),
                         "Step 2 of Derby night starts before the game before it ends")
        self.assertIsNone(self.err(ev(steps=[{"after": 5, "do": "race", "track": "Ring"}, {"after": 6, "do": "say", "text": "Go!"},
                                             {"after": 17, "do": "derby", "minutes": 5}])))       # messages don't count
        self.assertEqual(self.err(ev(empty="never")), "bad setting")
        self.assertEqual(self.err(ev(power="on")), "bad setting")

    def test_skip_dates(self):
        today = time.strftime("%Y-%m-%d")
        later = [time.strftime("%Y-%m-%d", time.localtime(D.now() + n * 86400)) for n in range(1, 20)]
        e = self.clean(ev(skip=["2020-01-01", today, later[0], later[0], "2099-02-31", "tomorrow", 5] + later))[0]
        self.assertEqual(e["skip"], sorted({today} | set(later))[:12])
        self.assertNotIn("skip", self.clean(ev(skip=["2020-01-01"]))[0])

    def test_bad_announce_is_a_400_not_a_crash(self):
        self.assertEqual(self.err(ev(announce="soon")), "bad announce time")

    def test_hidden_from_discord_is_kept(self):
        self.assertIs(self.clean(ev(discord=False))[0]["discord"], False)
        self.assertNotIn("discord", self.clean(ev(discord=True))[0])


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        old = {k: self.inst.meta.get(k) for k in ("events", "event_active", "event_last", "reviewed")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.set_server_meta("main", reviewed=True)           # the owner has looked over the settings and started it once
        cfg = D.read_games_cfg()
        self.addCleanup(D.write_games_cfg, dict(cfg))
        self.notes, self.said, self.actions, self.started = [], [], [], []
        self.state = "running"
        self.online = ["Alice", "Bob"]
        for p in (mock.patch.object(D, "chat_say", lambda text: self.said.append(text)),
                  mock.patch.object(D, "queue_action", lambda a, name="", num="", text="": self.actions.append((a, name, num, text))),
                  mock.patch.object(D, "online_names", lambda: list(self.online)),
                  mock.patch.object(D, "webhook_parts", lambda: ("", "")),
                  mock.patch.object(D.APP.notifier, "add", lambda kind, title, msg, level="info", **k: self.notes.append((title, msg))),
                  mock.patch.object(self.inst.server, "status", lambda *a, **k: {"state": self.state, "restarts": 0}),
                  mock.patch.object(self.inst.server, "action", lambda a, *x, **k: (self.started.append(a), {"ok": True})[1]),
                  mock.patch.object(D.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)


STEPS = [{"after": 0, "do": "say", "text": "Welcome!"}, {"after": 5, "do": "derby", "minutes": 10},
         {"after": 20, "do": "race", "track": "Ring", "laps": 3}]


class Steps(Base):
    def active(self, start, **kw):
        a = {"id": "dn", "name": "Derby night", "end": start + 3600, "prev_map": None, "mods": [], "start": start, "st": start,
             "game": "", "game_prev": None, "results": False, "once": False, "online": [], "steps": STEPS, "done": [],
             "moved": False, "on_games": [], "off": False}
        a.update(kw)
        D.set_server_meta("main", event_active=a)
        return a

    def tick(self, t):
        with mock.patch.object(D, "now", lambda: t):
            D.APP._event_tick(self.inst, {})

    def test_in_order_one_per_call_marked_first(self):
        t0 = D.now() - 10
        self.active(t0)
        self.tick(t0 + 30)
        self.assertEqual(self.said, ["Welcome!"])
        self.assertEqual(self.inst.meta["event_active"]["done"], [0])
        self.tick(t0 + 40)                                 # the derby isn't due yet
        self.assertEqual(self.actions, [])
        self.tick(t0 + 5 * 60 + 1)
        self.assertEqual(self.actions, [("game", "derby", "10", "")])
        self.tick(t0 + 5 * 60 + 3)                         # never twice
        self.assertEqual(len(self.actions), 1)
        self.tick(t0 + 25 * 60)
        self.assertEqual(self.actions[-1], ("game", "race", "3", "Ring"))
        self.assertEqual(self.inst.meta["event_active"]["done"], [0, 1, 2])
        self.assertEqual(self.notes, [])

    def test_a_restart_never_runs_a_step_twice(self):
        t0 = D.now() - 10
        self.active(t0, done=[0, 1])
        self.tick(t0 + 6 * 60)
        self.assertEqual((self.said, self.actions), ([], []))

    def test_three_minutes_after_a_map_switch(self):
        t0 = D.now() - 10
        self.active(t0, moved=True, steps=[{"after": 0, "do": "say", "text": "Hi"}, {"after": 1, "do": "tag", "minutes": 5}])
        self.tick(t0 + 61)
        self.tick(t0 + 62)
        self.assertEqual(self.said, ["Hi"])               # a message isn't held back
        self.assertEqual(self.actions, [])
        self.tick(t0 + 181)
        self.assertEqual(self.actions, [("game", "tag", "5", "")])

    def test_skipped_steps(self):
        t0 = D.now() - 10
        self.active(t0)
        self.state = "stopped"
        self.tick(t0 + 30)
        self.assertEqual(self.said, [])
        self.assertEqual(self.notes, [("Event step skipped: Derby night", "the server isn't running")])
        self.state, self.online = "running", []
        self.tick(t0 + 5 * 60 + 1)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.notes[-1], ("Event step skipped: Derby night", "nobody is online"))
        self.assertEqual(self.inst.meta["event_active"]["done"], [0, 1])     # skipped, not retried
        self.online = ["Alice"]
        self.tick(t0 + 26 * 60)                            # the dashboard was down: never late
        self.assertEqual(self.actions, [])
        self.assertEqual(self.notes[-1], ("Event step skipped: Derby night", "the dashboard wasn't running"))

    def test_a_replaced_event_runs_nothing(self):
        """(review) the copy read at the top of the tick belongs to an event that has since ended and been replaced by
        the next one (same id, a new start): none of the old copy's steps run or get marked on the new one."""
        t0 = D.now() - 10
        act = self.active(t0)
        new = self.active(t0 + 5)
        D.APP._event_steps(self.inst, act, t0 + 30)
        self.assertEqual((self.said, self.inst.meta["event_active"]["done"]), ([], []))
        D.APP._event_steps(self.inst, new, t0 + 30)
        self.assertEqual(self.said, ["Welcome!"])

    def test_waits_while_the_map_switch_restarts_the_server(self):
        """(review) the spec's own example, a welcome message at +0 on an event that switches the map: the server is
        still restarting when the step is due. It waits for "running" (up to 5 minutes) instead of being skipped."""
        t0 = D.now() - 10
        self.active(t0, moved=True)
        for state in ("restarting", "starting"):
            self.state = state
            self.tick(t0 + 20)
            self.assertEqual((self.said, self.notes), ([], []), state)
            self.assertEqual(self.inst.meta["event_active"]["done"], [], state)    # not marked: it runs later
        self.state = "running"
        self.tick(t0 + 40)
        self.assertEqual(self.said, ["Welcome!"])
        # still restarting 5 minutes after the step was due: skipped, as before
        self.said = []
        self.active(t0, moved=True)
        self.state = "restarting"
        self.tick(t0 + 301)
        self.assertEqual(self.said, [])
        self.assertEqual(self.notes, [("Event step skipped: Derby night", "the server isn't running")])
        self.assertEqual(self.inst.meta["event_active"]["done"], [0])

    def test_end_now_is_never_undone(self):
        t0 = D.now() - 10
        act = self.active(t0)
        D.set_server_meta("main", event_active=dict(act, end=0))          # End now, from a request thread
        D.APP._event_steps(self.inst, act, t0 + 30)                      # with the copy read before
        self.assertEqual(self.inst.meta["event_active"]["end"], 0)
        self.assertEqual(self.inst.meta["event_active"]["done"], [])
        self.assertEqual((self.said, self.actions), ([], []))

    def test_end_on_the_same_map_names_no_map(self):               # 1.21.1: it said "Switching back to None."
        t0 = D.now() - 3600
        self.active(t0, end=D.now() - 5, done=[0, 1, 2])
        self.tick(D.now())
        self.assertIn("Derby night is over - thanks for joining!", self.said)
        self.assertFalse(any("None" in s for s in self.said), self.said)
        self.said.clear()
        self.active(t0, end=D.now() - 5, done=[0, 1, 2], prev_map="/levels/italy/info.json")
        with mock.patch.object(D.APP, "switch_map", lambda m: (True, "")):
            self.tick(D.now())
        self.assertIn("Derby night is over - thanks for joining! Switching back to /levels/italy/info.json.", self.said)

    def test_event_active_from_1_19_still_ends(self):
        D.write_games_cfg(dict(D.read_games_cfg(), race=True))
        t0 = D.now() - 3600
        D.set_server_meta("main", event_active={"id": "rn1", "name": "Race night", "end": D.now() - 5, "prev_map": None,
                                                "mods": [], "start": t0, "game": "race", "game_prev": False,
                                                "results": False, "once": False, "online": []})
        D.set_server_meta("main", events=[])
        self.online = []
        self.tick(D.now())
        self.assertNotIn("event_active", self.inst.meta)
        self.assertFalse(D.read_games_cfg()["race"])


def due_event(t, **kw):
    e = {"id": "dn", "name": "Derby night", "date": time.strftime("%Y-%m-%d", time.localtime(t)),
         "at": time.strftime("%H:%M", time.localtime(t)), "days": [], "minutes": 60, "map": D.current_map(), "mods": [],
         "announce": 0, "on": True}
    e.update(kw)
    return e


class Start(Base):
    def test_games_of_the_steps_switched_on_and_back_off(self):
        D.write_games_cfg(dict(D.read_games_cfg(), derby=False, race=True, tag=False, drift=False))
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, game="drift", steps=STEPS + [{"after": 40, "do": "tag", "minutes": 5}])],
                          event_active=None)
        self.online = []
        D.APP._event_tick(self.inst, {})
        act = self.inst.meta["event_active"]
        self.assertEqual(sorted(act["on_games"]), ["derby", "drift", "tag"])        # race was on already
        self.assertEqual((act["steps"][1]["do"], act["done"], act["moved"], act["off"], act["game_prev"]),
                         ("derby", [], False, False, False))
        self.assertLessEqual(abs(act["st"] - act["start"]), 60)
        cfg = D.read_games_cfg()
        self.assertTrue(cfg["derby"] and cfg["tag"] and cfg["drift"] and cfg["race"])
        D.set_server_meta("main", event_active=dict(act, end=0))
        D.APP._event_tick(self.inst, {})
        cfg = D.read_games_cfg()
        self.assertFalse(cfg["derby"] or cfg["tag"] or cfg["drift"])
        self.assertTrue(cfg["race"])                       # left as it was

    def test_skip_when_nobody_is_around(self):
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, empty="skip")], event_active=None)
        self.online = []
        S = {}
        D.APP._event_tick(self.inst, S)
        D.APP._event_tick(self.inst, S)
        self.assertNotIn("event_active", self.inst.meta)
        self.assertEqual(self.notes, [("Event skipped: Derby night", "Nobody was on the server and nobody signed up.")])
        self.assertFalse(self.inst.meta["events"][0]["on"])                         # a one-off event is done
        self.assertEqual(len(S["ev_skipped"]), 1)

    def test_a_weekly_skip_is_noted_once(self):
        t = D.now()
        e = due_event(t, empty="skip", date="", days=[time.localtime(t).tm_wday])
        D.set_server_meta("main", events=[e], event_active=None)
        self.online = []
        S = {}
        for _ in range(3):
            D.APP._event_tick(self.inst, S)
        self.assertEqual(len(self.notes), 1)
        self.assertTrue(self.inst.meta["events"][0]["on"])                          # a weekly one stays on
        self.assertNotIn("event_active", self.inst.meta)

    def test_skip_needs_nobody_online_and_nobody_signed_up(self):
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, empty="skip")], event_active=None)
        D.APP._event_tick(self.inst, {})                   # Alice and Bob are on
        self.assertIn("event_active", self.inst.meta)
        D.set_server_meta("main", events=[due_event(t, empty="skip", id="dn2")], event_active=None)
        self.online = []
        with mock.patch.object(D, "event_signup_count", lambda inst, e, st: 1):
            D.APP._event_tick(self.inst, {})
        self.assertEqual(self.inst.meta["event_active"]["id"], "dn2")

    def test_power_start(self):
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, power="start")], event_active=None)
        self.state, self.online = "stopped", []
        D.APP._event_tick(self.inst, {})
        self.assertEqual(self.started, ["start"])
        self.assertFalse(self.inst.meta["event_active"]["off"])
        self.assertEqual(self.notes[0][0], "Event started the server: Derby night")

    def test_power_start_only_when_stopped_and_allowed(self):
        t = D.now()
        self.online = []
        old = self.inst.meta.get("maintenance")
        self.addCleanup(lambda: D.set_server_meta("main", maintenance=old))
        for state, moved, maint in (("running", "", False), ("starting", "", False), ("failed", "", False),
                                    ("stopped", "Moved to another computer", False), ("stopped", "", True)):
            self.started, self.notes, self.state = [], [], state
            D.set_server_meta("main", events=[due_event(t, power="start")], event_active=None,
                              maintenance={"on": maint})
            with mock.patch.object(D, "moved_note", lambda inst: moved):
                D.APP._event_tick(self.inst, {})
            self.assertEqual(self.started, [], state)
            self.assertEqual(self.inst.meta["event_active"]["off"], state in ("stopped", "failed"), state)
            if state == "stopped":
                self.assertEqual(self.notes[0][0], "Event started with the server off: Derby night")

    def test_power_start_never_makes_the_first_start(self):
        """(review) the Start button, Discord and another computer all refuse to start a server whose settings the
        owner never looked over; an event planned by an admin must not get round that."""
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, power="start")], event_active=None, reviewed=False)
        self.state, self.online = "stopped", []
        D.APP._event_tick(self.inst, {})
        self.assertEqual(self.started, [])
        self.assertTrue(self.inst.meta["event_active"]["off"])
        self.assertEqual(self.notes[0], ("Event started with the server off: Derby night",
                                         "The server was never started from the dashboard, so the event didn't start it."))

    def test_power_start_in_docker_needs_no_first_look(self):
        """(final pass) In the Docker version the container starts the BeamMP server by itself, so nobody ever
        presses the first Start on the dashboard and "reviewed" stays unset. A "start the server" event and
        Discord's /start refused a server that had been running for weeks."""
        t = D.now()
        D.set_server_meta("main", events=[due_event(t, power="start")], event_active=None, reviewed=False)
        self.state, self.online = "stopped", []
        bot = object.__new__(D.DiscordBot)
        bot.app, bot.busy = D.APP, set()
        with mock.patch.object(D, "CONTAINER", "docker"):
            D.APP._event_tick(self.inst, {})
            self.assertEqual(self.started, ["start"])
            self.assertFalse(self.inst.meta["event_active"]["off"])
            self.assertEqual(self.notes[0][0], "Event started the server: Derby night")
            self.started = []
            self.assertNotIn("never been started", bot.do_action(self.inst, "start", "Dani"))
            self.assertEqual(self.started, ["start"])
        # a normal install still waits for the owner's first look
        self.started = []
        self.assertIn("has never been started", bot.do_action(self.inst, "start", "Dani"))
        self.assertEqual(self.started, [])

    def test_a_failed_start_counts_as_off(self):
        """(review) "off" decides the start text in Discord (WP3): a start that failed must not read as online."""
        t = D.now()
        for fail in ({"ok": False, "msg": "port in use"}, RuntimeError("timed out")):
            D.set_server_meta("main", events=[due_event(t, power="start")], event_active=None)
            self.state, self.online, self.notes = "stopped", [], []

            def action(a, *x, **k):
                if isinstance(fail, Exception):
                    raise fail
                return fail
            with mock.patch.object(self.inst.server, "action", action):
                D.APP._event_tick(self.inst, {})
            self.assertTrue(self.inst.meta["event_active"]["off"], fail)
            self.assertEqual(self.notes[0][0], "Event started with the server off: Derby night")

    def test_power_leave_is_as_before(self):
        t = D.now()
        D.set_server_meta("main", events=[due_event(t)], event_active=None)
        self.state, self.online = "stopped", []
        D.APP._event_tick(self.inst, {})
        self.assertEqual(self.started, [])
        self.assertTrue(self.inst.meta["event_active"]["off"])
        self.assertEqual([n[0] for n in self.notes], ["Event started: Derby night"])

    def test_power_start_switches_the_map_first(self):
        t = D.now()
        other = "west_coast_usa" if D.current_map() != "west_coast_usa" else "gridmap_v2"
        D.set_server_meta("main", events=[due_event(t, power="start", map=other)], event_active=None)
        self.state, self.online = "stopped", []
        order = []
        with mock.patch.object(D.APP, "switch_map", lambda name: (order.append("map " + name), (True, ""))[1]), \
                mock.patch.object(self.inst.server, "action", lambda a, *x, **k: (order.append(a), {"ok": True})[1]):
            D.APP._event_tick(self.inst, {})
        self.assertEqual(order, ["map " + other, "start"])
        self.assertTrue(self.inst.meta["event_active"]["moved"])


class GetEvents(Base):
    def test_preview_keys(self):
        D.set_server_meta("main", events=[dict(TUE, mods=[], announce=30, text="", date="", game="", results=False, ping=False)])
        sent = {}
        h = type("H", (), {"send": lambda self, code, body: sent.update(code=code, body=body)})()
        D.Handler.get_events(h, {})
        b = sent["body"]
        self.assertEqual(sent["code"], 200)
        e = b["events"][0]
        self.assertEqual(len(e["next3"]), 3)
        self.assertEqual(e["next"], e["next3"][0])
        self.assertTrue(e["next3"][0] < e["next3"][1] < e["next3"][2])
        self.assertEqual(e["next_date"], D.occ_date(e["next"]))
        self.assertRegex(b["tz"], r"^UTC")
        self.assertIsInstance(b["tracks"], list)


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class Http(unittest.TestCase):
    def setUp(self):
        self.c = harness.owner()
        D.use_server("main")
        old = D.INSTANCES["main"].meta.get("events")
        self.addCleanup(lambda: D.set_server_meta("main", events=old))

    def test_post_events_steps(self):
        e = ev(steps=[{"after": 0, "do": "say", "text": "Hello"}, {"after": 5, "do": "derby", "minutes": 10}], empty="skip",
               skip=[time.strftime("%Y-%m-%d", time.localtime(D.now() + 7 * 86400))])
        st, d = self.c.call("/api/events", {"events": [e]})[:2]
        self.assertEqual(st, 200, d)
        st, d = self.c.call("/api/events")[:2]
        got = d["events"][0]
        self.assertEqual([s["do"] for s in got["steps"]], ["say", "derby"])
        self.assertEqual(got["empty"], "skip")
        self.assertEqual(len(got["next3"]), 3)
        st, d = self.c.call("/api/events", {"events": [ev(steps=[{"after": 1, "do": "say", "text": "x"}] * 7)]})[:2]
        self.assertEqual(st, 400)


class WithThePlugin(unittest.TestCase):
    """runActions' "game" line with the real plugin: the event starts races and party games by itself."""

    BODY = r'''
local G, Lp = esTestG, esTestLap
write("tracks.tsv", "ring1\tRing\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n" ..
                    "ring2\tRing Long\t\tloop\t0.00,0.00,0.00;300.00,0.00,0.00;300.00,300.00,0.00\n" ..
                    "sp1\tSport\t\tsprint\t0.00,500.00,0.00;300.00,500.00,0.00\n")
write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=on\nseasons=off\ndrift=off\ntag=on\nderby=on\nkoth=on\nhide=off\n")
Lp.read = -1000 esLapTick()
second()                                    -- the first look at actions.txt: lines already there are never run
local seq = 0
local function act(line, age)
  seq = seq + 1
  local f = assert(io.open(DIR .. "actions.txt", "a"))
  f:write(seq .. "\t" .. (clock - (age or 0)) .. "\t" .. line .. "\n")
  f:close()
  chats = {}
  second()
end

-- a race on an exact track: started by "the event", nobody joined, admin-started, 60 s to join
act("game\trace\t5\tRing")
assert(G.race, "no race: " .. to(-1))
eq(G.race.track.name, "Ring") eq(G.race.laps, 5) eq(G.race.by, nil) eq(G.race.byAdmin, true)
eq(G.race.byName, "", "an event race names no starter (the Races card would show: started by The event)")
eq(next(G.race.ent), nil, "somebody was put in the race")
eq(G.race.untilT - clock, 60, "join window")
assert(to(-1):find("Event race on Ring, 5 laps! Type /race join in the next 60 seconds", 1, true), to(-1))
-- only an admin can cancel it
chats = {}
esOnChat(1, "Alice", "/race cancel")
assert(G.race, "a player cancelled the event's race")
assert(to(1):find("Only an admin can cancel an event race.", 1, true), to(1))
assert(not to(1):find("The event", 1, true), to(1))
-- another game while the race is on: skipped with a line
act("game\tderby\t8\t")
eq(G.party, nil)
assert(to(-1):find("A race is still on, so the event skipped the next game.", 1, true), to(-1))
chats = {}
esOnChat(3, "Boss", "/race cancel")
eq(G.race, nil, "the admin couldn't cancel it")

-- a sprint is always 1 lap
act("game\trace\t4\tSport")
eq(G.race.laps, 1)
assert(to(-1):find("Event race on Sport, 1 lap! Type /race join", 1, true), to(-1))
G.race = nil
-- a name that only starts like a track is not that track
act("game\trace\t3\tRing L")
eq(G.race, nil)
assert(to(-1):find("The event's race track isn't on this map, so the race was skipped.", 1, true), to(-1))

-- party games
act("game\tderby\t8\t")
assert(G.party, "no derby: " .. to(-1))
eq(G.party.mode, "derby") eq(G.party.minutes, 8) eq(G.party.by, nil) eq(G.party.byAdmin, true)
eq(next(G.party.join), nil)
eq(G.party.untilT - clock, 60)
assert(to(-1):find("Event game: Demolition derby (8 minutes)! Type /derby join in the next 60 seconds.", 1, true), to(-1))
chats = {}
esOnChat(2, "Bob", "/derby stop")
assert(G.party, "a player stopped the event's game")
assert(to(2):find("Only an admin can stop an event game.", 1, true), to(2))
eq(G.party.byName, "")
G.party = nil
-- a player's own game still names the player
chats = {}
esOnChat(1, "Alice", "/derby start")
assert(G.party and G.party.by == 1, "no derby: " .. to(1))
esOnChat(2, "Bob", "/derby stop")
assert(to(2):find("Only Alice or an admin can stop this game.", 1, true), to(2))
G.party = nil
act("game\ttag\t99\t")
eq(G.party.mode, "tag") eq(G.party.minutes, 30)
G.party = nil
act("game\ttag\t\t")
eq(G.party.minutes, 5, "the server's own length")
G.party = nil
-- turned off in games.txt, king of the hill, unknown: nothing
act("game\thide\t5\t")
eq(G.party, nil)
act("game\tkoth\t5\t")
eq(G.party, nil)
act("game\tpoker\t5\t")
eq(G.party, nil) eq(G.race, nil)
-- the plugin reads games.txt fresh: the dashboard switched hide and seek on a second ago
write("games.txt", "race=on\ncnr=off\ntraps=off\nbadges=on\nseasons=off\ndrift=off\ntag=on\nderby=on\nkoth=on\nhide=on\n")
act("game\thide\t6\t")
eq(G.party and G.party.mode, "hide", "an old copy of games.txt")
G.party = nil
-- an old line (the dashboard queued it more than 2 minutes ago) does nothing
act("game\tderby\t5\t", 200)
eq(G.party, nil)
-- nobody joined: the usual line
act("game\tderby\t5\t")
for _ = 1, 62 do second() end
eq(G.party, nil)
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_game_action(self):
        d = tempfile.mkdtemp(prefix="es-ev-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "ev_test.lua")
        data = os.path.join(d, "data")
        os.mkdir(data)
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)

    def test_the_branch_is_in_place(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        self.assertRegex(src, r'elseif act == "game" then\n(\s+--[^\n]*\n)*\s+if esEventGame then esEventGame\(who, tonumber\(num\), text\) end')
        sec = src[src.index("G.ev = { JOIN = 60 }"):src.index("calls that come from a player's game")]
        self.assertIsNone(re.search(r"^local ", sec, re.M))
        # the hand-over global is never an event a player's game could trigger
        self.assertNotIn("esEventGame", "".join(re.findall(r"MP\.RegisterEvent\([^)]*\)", src)))


# ----------------------------------------------------------------------------- work package 2: sign-up
UID = "123456789012345678"
SU_ON = {"on": True, "remind": 0, "max": 50, "interested": False}


def one_off(eid, name, days_ahead, at="19:00", **kw):
    e = {"id": eid, "name": name, "date": time.strftime("%Y-%m-%d", time.localtime(D.now() + days_ahead * 86400)), "at": at,
         "days": [], "minutes": 60, "map": "gridmap_v2", "mods": [], "announce": 0, "on": True}
    e.update(kw)
    return e


def weekly(eid, name, start_after_days, at="19:00", **kw):
    """A weekly event whose next start is on the day start_after_days from now (2-6: never today)."""
    wd = time.localtime(D.now() + start_after_days * 86400).tm_wday
    e = {"id": eid, "name": name, "date": "", "days": [wd], "at": at, "minutes": 90, "map": "utah", "mods": [],
         "announce": 0, "on": True}
    e.update(kw)
    return e


class Fake:
    """Enough of the request handler to call a route's method without HTTP."""
    def __init__(self, body=None):
        self.b, self.out = body or {}, None

    def body_json(self):
        return self.b

    def send(self, code, body):
        self.out = (code, body)

    def fail(self, code, msg):
        self.out = (code, {"error": msg})


class SignupBase(Base):
    def setUp(self):
        super().setUp()
        old = {k: self.inst.meta.get(k) for k in ("event_signup", "signup_removed", "discord_gate")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.set_server_meta("main", event_signup=None, signup_removed=None, discord_gate=None)
        self.inst.meta.pop("event_signup", None)
        self.inst.meta.pop("signup_removed", None)
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        for n in ("signup.txt", "signups.tsv"):
            self.rm(n)
            self.addCleanup(self.rm, n)
        links = D.read_json(D.DLINKS_FILE, {})
        self.addCleanup(D.write_json, D.DLINKS_FILE, links)
        D.write_json(D.DLINKS_FILE, {})
        p = mock.patch.object(D, "read_bans", lambda: [{"name": "Eve", "until": 0, "reason": "", "by": "", "at": 0}])
        p.start()
        self.addCleanup(p.stop)

    def path(self, n):
        return os.path.join(self.inst.STATS_DIR, n)

    def rm(self, n):
        try:
            os.remove(self.path(n))
        except OSError:
            pass

    def read(self, n):
        try:
            with open(self.path(n), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    def tsv(self, rows, end=True):
        with open(self.path("signups.tsv"), "w", encoding="utf-8", newline="\n") as f:
            f.write("#v\t1\n" + "".join("%s\t%d\t%s\t%s\t%d\n" % r for r in rows) + ("#end\n" if end else ""))

    def events(self, *evs, su=SU_ON, **meta):
        D.set_server_meta("main", events=list(evs), event_signup=su, **meta)
        return [D.event_next_start(e, D.now()) for e in evs]


class Linking(SignupBase):
    def code(self, name, code):
        harness.pool_code(code)
        with open(self.path("events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": D.now(), "ev": "linkcode", "name": name, "code": code}) + "\n")

    def test_lookalike_name(self):
        self.assertTrue(D.lookalike_name("Kevin"))
        self.assertFalse(D.lookalike_name("Kevin"))
        self.assertFalse(D.lookalike_name("Bálint"))

    def test_find_code_refuses_names_that_only_look_like_another(self):
        for name, code in ((" Kevin", "SPKV22"), ("Kevin", "KELV33"), ("Kevin!", "BANG44"), ("[TAG]Bob", "TAGB55"),
                           ("?", "QQQQ66"), ("Kevin", "GKVN77"), ("Bálint", "BALT88")):
            self.code(name, code)
        for code in ("SPKV22", "KELV33", "BANG44", "TAGB55", "QQQQ66"):
            self.assertIsNone(D.dlink_find_code(code), code)
        self.assertEqual(D.dlink_find_code("GKVN77"), "Kevin")
        self.assertEqual(D.dlink_find_code("BALT88"), "Bálint")

    def test_link_and_unlink_are_there_while_sign_up_is_on(self):
        off = {"on": False, "role": ""}
        with mock.patch.object(D, "dgate_cfg", lambda i: off):
            names = lambda: [c["name"] for c in D.APP.bot.commands()]
            self.assertNotIn("link", names())
            D.set_server_meta("main", event_signup=SU_ON)
            self.assertIn("link", names())
            self.assertIn("unlink", names())

    def test_do_link_without_the_gate(self):
        D.set_server_meta("main", events=[one_off("dn", "Derby night", 2)], event_signup=SU_ON)
        self.code("Lena", "LENA23")
        with mock.patch.object(D, "dgate_cfg", lambda i: {"on": False, "role": ""}), \
                mock.patch.object(D, "activity", lambda *a, **k: None), \
                mock.patch.object(D, "write_dgate_all", lambda *a, **k: None):
            msg = D.APP.bot.do_link(UID, "lena_dc", [], "LENA23")
            self.assertEqual(msg, "✅ Linked **Lena** to your Discord. You'll get a ping for the events you sign up for.")
            self.assertIn("linked=lena\n", self.read("signup.txt"))         # written at once, not on the next pass
            D.APP.bot.do_unlink(UID)
            self.assertNotIn("linked=lena", self.read("signup.txt"))


class ReviewWP2(SignupBase):
    """Found in the review of work package 2."""

    def code(self, name, code):
        harness.pool_code(code)
        with open(self.path("events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": D.now(), "ev": "linkcode", "name": name, "code": code}) + "\n")

    def test_more_lookalikes(self):
        # a second code for a letter (NFC changes it) or a lower() that doesn't come back: same key as a real name
        for n in ("Åsa", "Ωmega", "ǅane", "ẞTRASSE"):
            self.assertTrue(D.lookalike_name(n), ascii(n))
        for n in ("Åsa", "Ωmega", "Bálint", "İlker", "ΝΙΚΟΣ", "Straße",
                  "Женя", "Kevin"):
            self.assertFalse(D.lookalike_name(n), ascii(n))
        self.code("Åsa", "ANGS22")
        self.assertIsNone(D.dlink_find_code("ANGS22"))

    def test_a_link_is_never_taken_by_a_name_with_the_same_python_key(self):
        real, other = "οδος", "ΟΔΟΣ"      # "οδος" and "ΟΔΟΣ": one lower()
        self.assertEqual(real.lower(), other.lower())
        D.write_json(D.DLINKS_FILE, {real: {"name": real, "uid": UID, "member": True}})
        self.code(other, "SKMA22")
        self.code(real, "SKMA33")
        with mock.patch.object(D, "dgate_cfg", lambda i: {"on": False, "role": ""}),                 mock.patch.object(D, "activity", lambda *a, **k: None),                 mock.patch.object(D, "write_dgate_all", lambda *a, **k: None):
            msg = D.APP.bot.do_link("923456789012345678", "other_dc", [], "SKMA22")
            self.assertIn("can't be linked", msg)
            self.assertEqual(D.dlinks()[real.lower()]["uid"], UID, "the real player's link was replaced")
            self.assertEqual(D.dlinks()[real.lower()]["name"], real)
            # the same Discord account linking again is fine
            self.assertTrue(D.APP.bot.do_link(UID, "real_dc", [], "SKMA33").startswith("✅"))

    def test_one_row_per_name_as_the_plugin_keys_it(self):
        st, = self.events(one_off("dn", "Derby night", 2))
        self.tsv([("dn", st, "bob", "Bob", 1), ("dn", st, "bob", "bob", 2), ("dn", st, "al", "Al", 3)])
        rows = D.read_signups(self.inst)[0]["dn@%d" % st]
        self.assertEqual([r["name"] for r in rows], ["Bob", "Al"])

    def test_removing_a_row_the_plugin_hasnt_moved_yet(self):
        e = one_off("dn", "Derby night", 2)
        st, = self.events(e)
        self.tsv([("dn", st + 1800, "bob", "Bob", 1), ("dn", st, "al", "Al", 2)])     # Bob signed up before the time changed
        occ = "dn@%d" % st
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0][occ]], ["Bob", "Al"])
        h = Fake({"action": occ, "name": "Bob"})
        D.Handler.post_events_signups_remove(h, {})
        self.assertEqual(h.out[0], 200, h.out)
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0][occ]], ["Al"])
        # removed before the time changed: the row the plugin hasn't moved yet stays off (as the plugin's prune does)
        D.set_server_meta("main", signup_removed=[["dn@%d" % (st + 1800), "bob"]])
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0][occ]], ["Al"])

    def test_a_banned_name_is_dropped_with_places_left(self):
        st, = self.events(one_off("dn", "Derby night", 2))
        self.tsv([("dn", st, "eve", "Eve", 1), ("dn", st, "al", "Al", 2)])
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0]["dn@%d" % st]], ["Al"])


class SignupFiles(SignupBase):
    def test_signup_cfg(self):
        self.assertEqual(D.signup_cfg(self.inst), {"on": False, "remind": 0, "max": 50, "interested": False})
        for raw, want in (({"on": True, "remind": 30, "max": 500, "interested": True}, (True, 30, 200, True)),
                          ({"on": "yes", "remind": 7, "max": 1}, (False, 0, 2, False)),
                          ({"on": 1, "remind": True, "max": True}, (False, 0, 50, False)),
                          ("junk", (False, 0, 50, False))):
            D.set_server_meta("main", event_signup=raw)
            c = D.signup_cfg(self.inst)
            self.assertEqual((c["on"], c["remind"], c["max"], c["interested"]), want, raw)

    def test_nothing_while_off(self):
        D.set_server_meta("main", events=[one_off("dn", "Derby night", 2)])
        self.assertFalse(D.write_signup_txt(self.inst))
        self.assertIsNone(self.read("signup.txt"))
        self.assertEqual(D.read_signups(self.inst), ({}, {}, False))
        self.assertEqual(D.event_signup_count(self.inst, one_off("dn", "Derby night", 2), 1), 0)
        self.assertEqual(sorted(k for k in self.inst.meta if k.startswith("signup")), [])

    def test_signup_txt(self):
        tue = weekly("tue", "Tuesday\trace", 3)
        st_tue = D.event_next_start(tue, D.now())
        skip_day = D.occ_date(st_tue + 7 * 86400)
        tue["skip"] = [skip_day]
        dn = one_off("dn", "Derby night", 2)
        st_dn = D.event_next_start(dn, D.now())
        self.events(tue, dn, one_off("zz", "Paused", 2, on=False),
                    signup_removed=[["dn@%d" % st_dn, "fay"], ["dn@1000000000", "old"]])
        self.assertEqual(D.event_next_start(tue, D.now()), st_tue)
        D.write_json(D.DLINKS_FILE, {
            "kevin": {"name": "Kevin", "uid": UID, "member": True},                      # linked, not signed up: listed
            "bigbob": {"name": "BigBob", "uid": "223456789012345678"},
            "lo": {"name": "Lo", "uid": "1"},                                             # not a Discord user id
            "gone": {"name": "Gone", "uid": "323456789012345678", "member": False},       # left the Discord
            "kate": {"name": "Kate", "uid": "423456789012345678"},                   # a look-alike
            "zed": {"name": "Zed2", "uid": "523456789012345678"},                         # stored under another name
            "tag": {"name": "[TAG]", "uid": "623456789012345678"}})
        with mock.patch.object(D, "signup_link_on", lambda: True):
            self.assertTrue(D.write_signup_txt(self.inst))
            self.assertFalse(D.write_signup_txt(self.inst), "written again without a change")
        text = self.read("signup.txt")
        lines = text.splitlines()
        self.assertEqual(lines[1:4], ["mode=on", "link=on", "max=50"])
        ev = [l for l in lines if l.startswith("event=")]
        self.assertEqual(ev, ["event=dn\t%d\t60\tgridmap_v2\tDerby night" % st_dn,
                              "event=tue\t%d\t90\tutah\tTuesday race" % st_tue] if st_dn < st_tue else
                             ["event=tue\t%d\t90\tutah\tTuesday race" % st_tue,
                              "event=dn\t%d\t60\tgridmap_v2\tDerby night" % st_dn])
        self.assertIn("skip=tue\t%d" % int(time.mktime(time.strptime(skip_day + " 19:00", "%Y-%m-%d %H:%M"))), lines)
        self.assertNotIn("zz", "".join(ev), "a paused event is not open")
        self.assertIn("removed=dn@%d\tfay" % st_dn, lines)
        self.assertNotIn("removed=dn@1000000000\told", lines)
        self.assertEqual([l for l in lines if l.startswith("linked=")], ["linked=bigbob", "linked=kevin"])
        self.assertIsNone(re.search(r"\d{15,21}", text))
        # off again: one mode=off file, then nothing
        D.set_server_meta("main", event_signup=dict(SU_ON, on=False))
        self.assertTrue(D.write_signup_txt(self.inst))
        self.assertEqual(self.read("signup.txt").splitlines()[1:], ["mode=off"])
        self.assertFalse(D.write_signup_txt(self.inst))

    def test_read_signups(self):
        tue = weekly("tue", "Tuesday race", 3)
        st_tue = D.event_next_start(tue, D.now())
        skipped = st_tue + 7 * 86400
        tue["skip"] = [D.occ_date(skipped)]
        st_dn, st_tue2 = self.events(one_off("dn", "Derby night", 2), tue, su=dict(SU_ON, max=3))
        self.assertEqual(st_tue2, st_tue)
        D.set_server_meta("main", signup_removed=[["dn@%d" % st_dn, "fay"]])
        t = D.now()
        self.tsv([("dn", st_dn, "alice", "Alice", t - 50),
                  ("dn", st_dn, "alice", "Alice", t - 49),                 # a second row for the same name
                  ("dn", st_dn, " bob", " Bob", t - 48),                   # names the dashboard can't use: counted
                  ("dn", st_dn, "Kevin", "Kevin", t - 47),
                  ("dn", st_dn, "[tag]bob", "[TAG]Bob", t - 46),
                  ("dn", st_dn, "carol", "Carol", t - 45),
                  ("dn", st_dn, "dave", "Dave", t - 44),
                  ("dn", st_dn, "eve", "Eve", t - 43),                     # banned
                  ("dn", st_dn, "fay", "Fay", t - 42),                     # removed by a moderator
                  ("dn", st_dn, "gus", "Gus", t - 41),                     # over the 3 places
                  ("dn", st_dn, "Hal", "Hal", t - 40),                     # column 3 isn't the plugin's lower()
                  ("ZZ", st_dn, "ivy", "Ivy", t - 39),
                  ("old", st_dn, "jo", "Jo", t - 38),                      # an event that is gone
                  ("tue", st_tue + 3600, "kim", "Kim", t - 37),            # the time changed: moved to the open start
                  ("tue", skipped, "lee", "Lee", t - 36),                  # a skipped day: never moved
                  ("tue", t - 3600, "max", "Max", t - 35)])                # over, and not the one running now
        rows, bad, damaged = D.read_signups(self.inst)
        self.assertFalse(damaged)
        self.assertEqual([r["name"] for r in rows["dn@%d" % st_dn]], ["Alice", "Carol", "Dave"])
        self.assertEqual(rows["dn@%d" % st_dn][0]["t"], t - 50)
        self.assertEqual(bad, {"dn@%d" % st_dn: 3})
        self.assertEqual([r["name"] for r in rows["tue@%d" % st_tue]], ["Kim"])
        self.assertEqual(sorted(rows), ["dn@%d" % st_dn, "tue@%d" % st_tue])
        # the one running now stays after its start (the start ping needs it)
        rows = D.read_signups(self.inst, keep={"tue@%d" % (t - 3600)})[0]
        self.assertEqual([r["name"] for r in rows["tue@%d" % (t - 3600)]], ["Max"])
        self.assertEqual(D.event_signup_count(self.inst, {"id": "dn"}, st_dn), 3)
        # bad shapes and a broken line are skipped; the counts don't change
        with open(self.path("signups.tsv"), "w", encoding="utf-8") as f:
            f.write("#v\t1\nnonsense\ndn\tx\tal\tAl\t1\ndn\t%d\tamy\tAmy\n#end\n" % st_dn)
        self.assertEqual(D.read_signups(self.inst), ({}, {}, False))

    def test_damaged(self):
        st, = self.events(one_off("dn", "Derby night", 2))
        self.tsv([("dn", st, "alice", "Alice", 1)], end=False)
        self.assertEqual(D.read_signups(self.inst), ({}, {}, True))
        with open(self.path("signups.tsv"), "w", encoding="utf-8") as f:
            f.write("#v\t1\n" + ("dn\t%d\talice\tAlice\t1\n" % st) * 20000 + "#end\n")    # over 512 KB
        self.assertEqual(D.read_signups(self.inst), ({}, {}, True))

    def test_signup_uid(self):
        links = {"kevin": {"name": "Kevin", "uid": UID}, "bob": {"name": "Bob", "uid": "223456789012345678", "member": False},
                 "kate": {"name": "Kate", "uid": "323456789012345678"}, "lo": {"name": "Lo", "uid": "12345"}}
        self.assertEqual(D.signup_uid("Kevin", links), UID)
        self.assertIsNone(D.signup_uid("kevin", links), "only the exact name")
        self.assertIsNone(D.signup_uid("KEVIN", links))
        self.assertIsNone(D.signup_uid("Bob", links))
        self.assertIsNone(D.signup_uid("Lo", links))
        self.assertIsNone(D.signup_uid("Kevin", links), "a Kelvin sign is not Kevin")
        self.assertEqual(D.uid_names(links), {UID: "Kevin"})

    def test_the_monitor_and_moves(self):
        import inspect
        self.assertIn("write_signup_txt(inst)", inspect.getsource(D.App._monitor_one))
        self.assertIn("signup.txt", D.GAMES_SKIP)          # rebuilt by the dashboard: a move takes signups.tsv only
        self.assertTrue(D.GAMES_RE.fullmatch("signups.tsv"))


class SignupRoutes(SignupBase):
    def test_tables(self):
        self.assertEqual((D.required_role("GET", "/api/events/signups"), D.perm_group("GET", "/api/events/signups")),
                         ("moderator", "players"))
        self.assertEqual((D.required_role("POST", "/api/events/signups/remove"),
                          D.perm_group("POST", "/api/events/signups/remove")), ("moderator", "players"))
        for n in ("get_events_signups", "post_events_signups_remove"):
            self.assertTrue(callable(getattr(D.Handler, n, None)), n)
        self.assertEqual(D.describe_action("/api/events/signups/remove", {"action": "dn@1", "name": "Bob"}),
                         "Took a player off an event's sign-up list")

    def test_get_events_counts_only(self):
        st, = self.events(one_off("dn", "Derby night", 2))
        self.tsv([("dn", st, "alice", "Alice", 1), ("dn", st, "[tag]x", "[TAG]X", 2)])
        D.write_json(D.DLINKS_FILE, {"alice": {"name": "Alice", "uid": UID}})
        h = Fake()
        D.Handler.get_events(h, {})
        code, b = h.out
        self.assertEqual(code, 200)
        e = b["events"][0]
        self.assertEqual((e["signed"], e["bad_names"]), (1, 1))
        self.assertTrue(b["signup"]["on"])
        self.assertFalse(b["signup"]["damaged"])
        self.assertIn("has_bot", b)
        dump = json.dumps(b)
        self.assertNotIn("Alice", dump)
        self.assertIsNone(re.search(r"\d{15,21}", dump))

    def test_list_and_remove(self):
        st, = self.events(one_off("dn", "Derby night", 2))
        self.tsv([("dn", st, "alice", "Alice", 1), ("dn", st, "bob", "Bob", 2)])
        D.write_json(D.DLINKS_FILE, {"alice": {"name": "Alice", "uid": UID}})
        h = Fake()
        D.Handler.get_events_signups(h, {})
        code, b = h.out
        self.assertEqual(code, 200)
        self.assertEqual(b["events"][0]["players"], [{"name": "Alice", "t": 1, "linked": True, "discord": False},
                                                    {"name": "Bob", "t": 2, "linked": False, "discord": False}])
        self.assertIsNone(re.search(r"\d{15,21}", json.dumps(b)))
        occ = "dn@%d" % st
        for body, err in (({"action": "dn@1", "name": "Bob"}, "No such event"), ({"action": "x", "name": "Bob"}, "No such event"),
                          ({"action": occ, "name": "Carol"}, "That player isn't signed up"),
                          ({"action": occ, "name": "bob"}, "That player isn't signed up"),
                          ({"action": occ, "name": ["Bob"]}, "That player isn't signed up")):
            h = Fake(body)
            D.Handler.post_events_signups_remove(h, {})
            self.assertEqual(h.out, (400, {"error": err}), body)
        h = Fake({"action": occ, "name": "Bob"})
        D.Handler.post_events_signups_remove(h, {})
        self.assertEqual(h.out, (200, {"ok": True, "note": "Removed Bob from Derby night."}))
        self.assertEqual(self.inst.meta["signup_removed"], [[occ, "bob"]])
        self.assertIn("removed=%s\tbob" % occ, self.read("signup.txt"))
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0][occ]], ["Alice"])
        # off: nothing to remove, and the list says so
        D.set_server_meta("main", event_signup=dict(SU_ON, on=False))
        h = Fake({"action": occ, "name": "Alice"})
        D.Handler.post_events_signups_remove(h, {})
        self.assertEqual(h.out[0], 400)
        h = Fake()
        D.Handler.get_events_signups(h, {})
        self.assertEqual(h.out, (200, {"on": False, "damaged": False, "events": []}))

    def test_post_events_signup(self):
        e = one_off("dn", "Derby night", 2)
        def post(**su):
            h = Fake({"events": [e], **({"signup": su} if su else {})})
            D.Handler.post_events(h, {})
            return h.out
        self.assertEqual(post()[0], 200)
        self.assertNotIn("event_signup", self.inst.meta, "nothing stored while off")
        self.assertEqual(post(on=False, remind=0, max=50)[0], 200)
        self.assertNotIn("event_signup", self.inst.meta)
        self.assertEqual(post(on=True, remind=0, max=50), (400, {"error": "Add your Discord webhook under Settings → Discord first"}))
        with mock.patch.object(D, "webhook_parts", lambda: ("https://example.invalid/hook", "")), \
                mock.patch.object(D.APP.secrets, "has", lambda n: False):
            self.assertEqual(post(on=True, remind=7, max=50), (400, {"error": "bad reminder time"}))
            self.assertEqual(post(on=True, remind=0, max="50"), (400, {"error": "bad setting"}))
            self.assertEqual(post(on=True, remind=30, max=999, interested=True)[0], 200)
            self.assertEqual(self.inst.meta["event_signup"], {"on": True, "remind": 30, "max": 200, "interested": True})
            self.assertTrue(self.read("signup.txt").startswith("# Managed"))
            self.assertIn("mode=on", self.read("signup.txt"))
            self.assertEqual(post(on=False, remind=30, max=20)[0], 200)
        self.assertEqual(self.inst.meta["event_signup"]["on"], False)
        self.assertIn("mode=off", self.read("signup.txt"))


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class SignupHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owner = harness.owner()
        cls.base = harness.start()

    def setUp(self):
        D.use_server("main")
        inst = D.INSTANCES["main"]
        old = {k: inst.meta.get(k) for k in ("events", "event_signup", "signup_removed")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        e = one_off("dn", "Derby night", 2)
        D.set_server_meta("main", events=[e], event_signup=SU_ON, signup_removed=None)
        self.st = D.event_next_start(e, D.now())
        os.makedirs(inst.STATS_DIR, exist_ok=True)
        path = os.path.join(inst.STATS_DIR, "signups.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("#v\t1\ndn\t%d\tbob\tBob\t1\ndn\t%d\talice\tAlice\t2\n#end\n" % (self.st, self.st))
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

    def user(self, name, role):
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertIn(st, (200, 400), d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_who_may_see_and_remove(self):
        viewer, mod = self.user("suview", "viewer"), self.user("sumod", "moderator")
        self.assertEqual(viewer.call("/api/events/signups")[0], 403)
        st, d, _ = mod.call("/api/events/signups")
        self.assertEqual(st, 200, d)
        self.assertEqual([p["name"] for p in d["events"][0]["players"]], ["Bob", "Alice"])
        rids = []
        for perms in (["players"], ["map"]):
            st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Su " + perms[0], "perms": perms})
            self.assertEqual(st, 200, r)
            rids.append(r["id"])
            self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        pl, mp = self.user("suplayers", rids[0]), self.user("sumap", rids[1])
        self.assertEqual(pl.call("/api/events/signups")[0], 200)
        self.assertEqual(mp.call("/api/events/signups")[0], 403)
        body = {"action": "dn@%d" % self.st, "name": "Bob"}
        nocsrf = harness.Client(self.base)
        nocsrf.login()
        nocsrf.csrf = ""
        self.assertEqual(nocsrf.call("/api/events/signups/remove", body)[0], 403)
        self.assertEqual(viewer.call("/api/events/signups/remove", body)[0], 403)
        st, d, _ = mod.call("/api/events/signups/remove", body)
        self.assertEqual((st, d.get("note")), (200, "Removed Bob from Derby night."), d)
        with open(os.path.join(D.INSTANCES["main"].STATS_DIR, "signup.txt"), encoding="utf-8") as f:
            self.assertIn("removed=dn@%d\tbob" % self.st, f.read())
        # the dashboard writes the activity line right AFTER it has sent the answer, so give it a moment
        for _ in range(40):
            acts = [a for a in D.read_activity(20) if a.get("who") == "sumod"]
            if acts and acts[0]["action"] != "Logged in":
                break
            time.sleep(0.05)
        self.assertEqual(acts[0]["action"], "Took a player off an event's sign-up list")

    def test_events_page(self):
        st, d, _ = self.owner.call("/api/events", {"events": [one_off("dn", "Derby night", 2)],
                                                   "signup": {"on": True, "remind": 0, "max": 50}})
        if not D.webhook_parts()[0]:
            self.assertEqual(st, 400, d)
        st, d, _ = self.owner.call("/api/events")
        self.assertEqual(st, 200)
        self.assertEqual(d["events"][0]["signed"], 2)
        raw = json.dumps(d)
        self.assertNotIn("Alice", raw)
        self.assertIsNone(re.search(r"\d{15,21}", raw))

    def test_discord_events_need_the_bot(self):
        with mock.patch.object(D.APP.bot, "state", "off"):
            st, d, _ = self.owner.call("/api/events", {"events": [one_off("dn", "Derby night", 2)], "discord": {"on": True}})
        self.assertEqual((st, d.get("error")), (400, "Set up the Discord bot first"))
        self.assertNotIn("event_discord", D.INSTANCES["main"].meta)


class SignupPlugin(unittest.TestCase):
    """/event with the real plugin."""

    BODY = r'''
local G = esTestG
local base = clock
local DN, TUE = base + 7200, base + 2 * 86400 + 3600
local function cfg(head, extra)
  write("signup.txt", (head or "mode=on\nlink=on\nmax=3\n") ..
    string.format("event=dn\t%d\t60\tgridmap_v2\tDerby night\nevent=tue\t%d\t90\tutah\tTuesday race\n", DN, TUE) .. (extra or ""))
  G.su.cfgAt = -1000
end
local function cmd(id, text) chats = {} clock = clock + 11 esOnChat(id, players[id], text) return to(id) end
local function has(s, want) assert(s:find(want, 1, true), "missing [" .. want .. "] in: " .. s) end

-- off (no signup.txt): one line, nothing written
has(cmd(1, "/event join"), "Event sign-up is turned off on this server.")
eq(read("signups.tsv"), "")
assert(not cmd(1, "/help"):find("/event join number", 1, true), "suggested while off")
write("signup.txt", "mode=off\n")
G.su.cfgAt = -1000
has(cmd(1, "/event join 1"), "Event sign-up is turned off on this server.")
eq(read("signups.tsv"), "")

eq(G.su.left(7167), "2h 0m") eq(G.su.left(45 * 60), "45m") eq(G.su.left(5), "1m")
eq(G.su.left(2 * 86400 + 4 * 3600), "2d 4h") eq(G.su.left(3 * 3600 + 20 * 60), "3h 20m")
cfg()
has(cmd(1, "/help"), "/event join number  -  Sign up for an event")
local out = cmd(1, "/event")
has(out, "1) Derby night - in 2h 0m - 0 signed up")             -- 7200 s less the 33 s of the commands above
has(out, "2) Tuesday race - in 2d 1h - 0 signed up")
has(out, "/event join 1 - sign up. /event leave 1 - take your name off. /event who 1 - who is in.")
has(cmd(1, "/event help"), "/event join 1 - sign up.")

-- join the next one
out = cmd(1, "/event join")
has(out, "You're signed up for Derby night (in ")
has(out, "To get a ping on Discord, type /event link.")
has(read("signups.tsv"), string.format("dn\t%d\talice\tAlice\t", DN))
assert(read("signups.tsv"):match("^#v\t1\n.*#end\n$"), read("signups.tsv"))
has(cmd(1, "/event join 1"), "You're already signed up for Derby night.")
has(cmd(1, "/events"), "1) Derby night - in ")
has(to(1), "1 signed up (you're in)")
has(cmd(2, "/event join 2 Bob"), "You can only sign yourself up.")
has(cmd(2, "/event join 9"), "There's no event 9. Type /event to see the list.")
has(cmd(2, "/event join x"), "There's no event x. Type /event to see the list.")
has(cmd(2, "/event who 1"), "Signed up for Derby night: Alice")
has(cmd(2, "/event who 2"), "Nobody has signed up for Tuesday race yet.")
has(cmd(2, "/event dance"), "/event join 1 - sign up.")

-- a linked player is told about the ping
cfg(nil, "linked=bob\n")
has(cmd(2, "/event join 1"), "You'll get a ping on Discord when it starts.")
-- link=off: no hint
cfg("mode=on\nlink=off\nmax=3\n")
out = cmd(4, "/event join")
has(out, "You're signed up for Derby night")
assert(not out:find("/event link", 1, true), out)
-- full (3 places)
players[5] = "Dave"
has(cmd(5, "/event join 1"), "Derby night is full.")
-- the 2-second stamp: a second command at once gets no answer
chats = {} clock = clock + 11
esOnChat(5, "Dave", "/event")
local n = #chats
assert(n > 0, "no answer")
esOnChat(5, "Dave", "/event")
eq(#chats, n, "answered twice within 2 seconds")

-- leave; the 10-second wait; leave again
out = cmd(1, "/event leave")
has(out, "You're off the list for Derby night.")
assert(not read("signups.tsv"):find("alice", 1, true), read("signups.tsv"))
chats = {} clock = clock + 3 esOnChat(1, "Alice", "/event join 1")
has(to(1), "Wait a moment before changing this again.")
has(cmd(1, "/event leave"), "You're not signed up for Derby night.")

-- names: guests and names the dashboard can't use; a non-ASCII name is fine
players[6], players[7], players[8], players[9] = "[TAG]Bob", "Bob  Smith", " Ann", "B\195\161lint"
for _, id in ipairs({ 6, 7, 8 }) do
  local out = cmd(id, "/event join 2")
  has(out, "Sign-up doesn't work with your name. It can only have letters, numbers, single spaces and . _ -")
  assert(not out:find("Log in", 1, true), "a logged-in player was told to log in: " .. out)
end
players[6] = string.rep("Maximilian_", 4) .. "xx"            -- 46 characters: the length is the reason (1.21.1)
has(cmd(6, "/event join 2"), "Sign-up doesn't work with your name. It can have at most 40 characters.")
players[6] = "[TAG]Bob"
assert(not read("signups.tsv"):find("TAG", 1, true), read("signups.tsv"))
has(cmd(9, "/event join 2"), "You're signed up for Tuesday race")
esOnAuth("guest77", "", true, { ip = "5.6.7.8" })
players[10] = "guest77"
has(cmd(10, "/event join 2"), "Log in with a BeamMP account to sign up.")
has(cmd(10, "/event who 2"), "Signed up for Tuesday race: B\195\161lint")   -- looking is fine for anyone

-- removed by a moderator: can't sign up again; the row goes at the next write
cfg(nil, string.format("removed=dn@%d\tbob\nremoved=tue@%d\tdave\n", DN, TUE))
has(cmd(5, "/event join 2"), "You can't sign up for Tuesday race. Ask the server's team.")
has(cmd(5, "/event join 1"), "You're signed up for Derby night")
assert(not read("signups.tsv"):find("\tbob\t", 1, true), "a removed row was kept: " .. read("signups.tsv"))

-- at most 5 at once
local six = ""
for i = 1, 6 do six = six .. string.format("event=e%d\t%d\t60\tutah\tEvent %d\n", i, base + 86400 * 3 + i * 3600, i) end
write("signup.txt", "mode=on\nlink=on\nmax=50\n" .. six)
G.su.cfgAt = -1000
for i = 1, 5 do has(cmd(3, "/event join " .. i), "You're signed up for Event " .. i) end
has(cmd(3, "/event join 6"), "You can sign up for at most 5 events at once.")

-- prune: an event that moved, a skipped day, a deleted event, one 13 hours over, one that started an hour ago
write("signups.tsv", "#v\t1\n" ..
  string.format("dn\t%d\tamy\tAmy\t1\n", DN - 1800) ..             -- moved: follows the event to its new start
  string.format("dn\t%d\tamy\tAmy\t2\n", DN) ..                    -- and the newer duplicate goes
  string.format("tue\t%d\tben\tBen\t3\n", TUE + 7 * 86400) ..      -- skipped day
  string.format("gone\t%d\tcy\tCy\t4\n", DN) ..                    -- deleted or paused
  string.format("dn\t%d\tdi\tDi\t5\n", base - 13 * 3600) ..        -- over long ago
  string.format("old\t%d\ted\tEd\t6\n", base - 3600) ..            -- started an hour ago: kept for the ping
  "#end\n")
cfg("mode=on\nlink=on\nmax=50\n", string.format("skip=tue\t%d\n", TUE + 7 * 86400))
has(cmd(1, "/event join 2"), "You're signed up for Tuesday race")
local f = read("signups.tsv")
has(f, string.format("dn\t%d\tamy\tAmy\t1\n", DN))
eq(select(2, f:gsub("\tamy\t", "")), 1, "two rows for Amy")
for _, gone in ipairs({ "\tben\t", "\tcy\t", "\tdi\t" }) do assert(not f:find(gone, 1, true), gone .. " kept: " .. f) end
has(f, "old\t")

-- Interested in Discord: counted in the list, named in who
cfg(nil, string.format("dc=dn@%d\t2\ndname=dn@%d\tZed\n", DN, DN))
has(cmd(2, "/event"), "1) Derby night - in ")
has(to(2), "signed up - 2 on Discord")
has(cmd(2, "/event who 1"), "Zed (Discord)")

-- /event link: one code, kept; already linked; linking not set up
cfg()
write("linkcodes.txt", "t=" .. clock .. "\npool=EVLK23\npool=EVLK45\n")
out = cmd(1, "/event link")
local code = out:match("In our Discord, type /link (%w%w%w%w%w%w) within 25 minutes%.")
assert(code, out)
has(cmd(1, "/event link"), "/link " .. code .. " ")
eq(count("events.log", '"ev":"linkcode","name":"Alice"'), 1)
has(cmd(6, "/event link"), "Sign-up doesn't work with your name.")
eq(count("events.log", '"ev":"linkcode"'), 1, "a link code for a name the dashboard can't use")
cfg(nil, "linked=alice\n")
has(cmd(1, "/event link"), "Your Discord is already linked.")
cfg("mode=on\nlink=off\nmax=3\n")
has(cmd(1, "/event link"), "Linking with Discord isn't set up on this server.")

-- a damaged signups.tsv: sign-up pauses, the file is left alone
write("signups.tsv", "#v\t1\ndn\t1\tx\tX\t1\n")
cfg()
has(cmd(4, "/event join 2"), "Sign-up isn't working right now. Tell the server's team.")
eq(read("signups.tsv"), "#v\t1\ndn\t1\tx\tX\t1\n")
-- no events open
write("signup.txt", "mode=on\n")
G.su.cfgAt = -1000
has(cmd(4, "/event"), "No events are planned right now.")
'''

    REVIEW = r'''
local G = esTestG
local DN = clock + 7200
local function cmd(id, text) chats = {} clock = clock + 11 esOnChat(id, players[id], text) return to(id) end
local function has(s, want) assert(s:find(want, 1, true), "missing [" .. want .. "] in: " .. s) end
local head = "mode=on\nlink=on\nmax=50\n" .. string.format("event=dn\t%d\t60\tgridmap_v2\tDerby night\n", DN)
-- a guest never gets a link code, whatever the name looks like
esOnAuth("guest42", "", true, { ip = "5.6.7.9" })
players[11] = "guest42"
write("signup.txt", head)
G.su.cfgAt = -1000
has(cmd(11, "/event link"), "Log in with a BeamMP account to sign up.")
eq(count("events.log", '"ev":"linkcode"'), 0)
-- 2000 linked names are more than 64 KB: the last one is still known; a line cut at the read limit is not used
local big = {}
for i = 1, 1999 do big[#big + 1] = string.format("linked=player%04d_with_a_long_name_xxxxxxxxxx\n", i) end
write("signup.txt", head .. table.concat(big) .. "linked=alice\n")
G.su.cfgAt = -1000
has(cmd(1, "/event link"), "Your Discord is already linked.")
local pad = string.rep("x", 262144 - #head - #"linked=" - 1 - #"linked=al")
write("signup.txt", head .. "linked=" .. pad .. "\nlinked=al" .. "ice\n")
G.su.cfgAt = -1000
G.su.readCfg(clock + 100)
for k in pairs(G.su.c.linked) do assert(k:sub(1, 2) ~= "al", "a line cut at the read limit was used: " .. k) end
eq(#G.su.c.ev, 1)
-- an event name of 60 letters with two-byte letters is not cut in the middle of one
local long = string.rep("\195\169", 60)
write("signup.txt", "mode=on\nlink=on\nmax=50\n" .. string.format("event=dn\t%d\t60\tutah\t%s\n", DN, long))
G.su.cfgAt = -1000
has(cmd(2, "/event"), long)
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_review_fixes(self):
        d = tempfile.mkdtemp(prefix="es-su2-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "su_test.lua")
        data = os.path.join(d, "data")
        os.mkdir(data)
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.REVIEW)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_event_command(self):
        d = tempfile.mkdtemp(prefix="es-su-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "su_test.lua")
        data = os.path.join(d, "data")
        os.mkdir(data)
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)

    def test_no_new_local(self):
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        sec = src[src.index("planned events: sign-up (/event)"):src.index("------ titles and name colours")]
        self.assertIn("G.prev.suChat = esExtraChat", sec)
        self.assertIsNone(re.search(r"^local ", sec, re.M))
        # the titles layer stays the outermost chat layer (it re-sends decorated lines): /event sits inside it
        self.assertLess(src.index("G.prev.suChat = esExtraChat"), src.index("G.prev.looksChat = esExtraChat"))


# ----------------------------------------------------------------------------- work package 3: pings, Discord's Events list
import http.server
import inspect
import threading

UID2, UID3, UID4 = "223456789012345678", "323456789012345678", "423456789012345678"
GID, GID_OLD = "111111111111111111", "999999999999999999"
BOT_UID = "777777777777777777"


def seen(key):
    """The events worker looked at this Interested list just now (pings only use a list it checked lately)."""
    D.APP.bot.ev_seen[key] = time.time()


class Threads:
    """Records the threads a block starts, so a test can wait for a post made "in the background"."""
    def __init__(self):
        self.started = []
        self.real = threading.Thread

    def __enter__(self):
        def mk(*a, **k):
            th = self.real(*a, **k)
            self.started.append(th)
            return th
        self.p = mock.patch.object(D.threading, "Thread", mk)
        self.p.start()
        return self

    def __exit__(self, *a):
        self.p.stop()
        for th in self.started:
            th.join(10)


def mentions(content):
    return re.findall(r"<@!?&?(\d+)>", content)


class Messages(unittest.TestCase):
    EV = {"name": "Derby night", "map": "utah", "st": 1765216800}

    def check(self, msgs, names=()):
        for content, uids in msgs:
            self.assertLessEqual(len(content), 1900)
            self.assertLessEqual(len(uids), 40)
            self.assertEqual(sorted(mentions(content)), sorted(uids), content)   # every mention is one of its own ids
            self.assertNotIn("<@&", content)
            self.assertIsNone(re.search(r"(?<!\\)@(everyone|here)", content), content)
            for line in content.split("\n"):
                if "<@" in line:
                    for n in names:
                        self.assertNotIn(n, line, "a name next to a mention")
        self.assertLessEqual(len(msgs), 5)

    def test_texts(self):
        m = D.signup_messages("start", self.EV, "", [UID], ["Bob"])
        self.assertEqual(m, [("🏁 **Derby night** starts now on the server - map utah!\n<@%s>\n"
                              "Also signed up (no Discord link): Bob" % UID, [UID])])
        m = D.signup_messages("start", self.EV, "Second", [UID], [])
        self.assertEqual(m[0][0], "🏁 **Derby night** starts now on Second - map utah!\n<@%s>" % UID)
        m = D.signup_messages("remind", self.EV, "", [], ["Bob"])
        self.assertEqual(m, [("⏰ **Derby night** starts <t:1765216800:R> on the server - map utah. You signed up!\n"
                              "Also signed up (no Discord link): Bob", [])])
        m = D.signup_messages("offline", self.EV, "", [UID], ["Bob"])
        self.assertEqual(m, [("🏁 **Derby night** should start now, but the server is offline. The team has been told.", [])])
        m = D.signup_messages("offline", self.EV, "Second", [UID], [])
        self.assertIn("but Second is offline", m[0][0])
        self.assertEqual(D.signup_messages("start", self.EV, "", [], []), [])
        self.assertEqual(D.signup_messages("start", self.EV, "", ["12", "not-an-id"], []), [], "only real user ids")

    def test_mass_ping_names(self):
        ev = dict(self.EV, name="@everyone <@&123> <@456789012345678901>", map="@here")
        names = ["everyone", "@everyone", "<@&77>", "<@456789012345678902>", "Bob"]
        msgs = D.signup_messages("start", ev, "@here <#1>", [UID, UID2], names)
        self.check(msgs, ["Bob"])
        self.assertEqual(msgs[0][1], [UID, UID2])
        self.assertEqual(sorted(mentions(msgs[0][0])), sorted([UID, UID2]))

    def test_limits_and_dedupe(self):
        uids = [str(10 ** 17 + i) for i in range(250)]
        names = ["Player%03d_%s" % (i, "x" * 25) for i in range(60)]
        msgs = D.signup_messages("start", self.EV, "", uids + uids[:5], names)
        self.check(msgs, names)
        self.assertEqual(len(msgs), 5)
        self.assertEqual(sum(len(u) for _, u in msgs), 200)
        self.assertEqual(len({u for _, x in msgs for u in x}), 200)
        self.assertTrue(msgs[-1][0].endswith("\nand 50 more."))
        self.assertTrue(msgs[1][0].startswith("More players for **Derby night**: <@"))
        self.assertRegex(msgs[0][0], r"Also signed up \(no Discord link\): Player000.* and \d+ more\.$")
        long = ["N" * 40 + str(i) for i in range(30)]
        msgs = D.signup_messages("start", dict(self.EV, name="E" * 60), "", uids[:40], long)
        self.check(msgs, long)
        self.assertRegex(msgs[0][0], r"and \d+ more\.$")


class People(SignupBase):
    def test_who_gets_the_ping(self):
        st, = self.events(weekly("dn", "Derby night", 2))
        occ = "dn@%d" % st
        D.write_json(D.DLINKS_FILE, {
            "alice": {"name": "Alice", "uid": UID}, "carol": {"name": "Carol", "uid": UID2},
            "dave": {"name": "dave", "uid": UID3},                     # linked as "dave", signed up as "Dave"
            "kevin": {"name": "\u212aevin", "uid": UID4},               # the Kelvin sign: not the same name as "Kevin"
            "eve": {"name": "Eve", "uid": "523456789012345678"},
            "gone": {"name": "Gone", "uid": "623456789012345678", "member": False}})
        rows = [{"name": n, "t": 1} for n in ("Alice", "Bob", "Carol", "Dave", "Kevin", "Gone", "Alice")]
        uids, names = D.signup_people(self.inst, occ, "dn", st, rows, online=["Carol"])
        self.assertEqual(uids, [UID])
        self.assertEqual(names, ["Bob", "Dave", "Kevin", "Gone"])
        # Interested in Discord: only while Discord's Events list and "Also ping people who clicked Interested" are on
        D.APP.bot.ev_uids[("main", "dn", st)] = [UID, "523456789012345678", "723456789012345678", UID2, "bad"]
        self.addCleanup(D.APP.bot.ev_uids.clear)
        self.addCleanup(D.APP.bot.ev_seen.clear)
        seen(("main", "dn", st))
        self.assertEqual(D.signup_people(self.inst, occ, "dn", st, rows, online=["Carol"])[0], [UID])
        old = self.inst.meta.get("event_discord")
        self.addCleanup(D.set_server_meta, "main", event_discord=old)
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True), event_discord={"on": True})
        uids, _ = D.signup_people(self.inst, occ, "dn", st, rows, online=["Carol"])
        # Alice once, Eve (banned) and Carol (online) left out, the unlinked Discord user is pinged
        self.assertEqual(uids, [UID, "723456789012345678"])
        # (final pass) the worker hasn't checked that list for a while (bot off, rate limited, an error wait): someone
        # who un-clicked Interested since would still be in it, so nobody from it is pinged
        D.APP.bot.ev_seen[("main", "dn", st)] = time.time() - D.DC_UIDS_FRESH - 5
        self.assertEqual(D.signup_people(self.inst, occ, "dn", st, rows, online=["Carol"])[0], [UID])
        D.APP.bot.ev_seen.clear()                              # never checked (a list from before a restart can't exist)
        self.assertEqual(D.signup_people(self.inst, occ, "dn", st, rows, online=["Carol"])[0], [UID])
        self.assertEqual(D.APP.bot.interested("main", "dn", st), [UID, "523456789012345678", "723456789012345678", UID2, "bad"],
                         "the card and /event who still show what is known")


class TickBase(SignupBase):
    def setUp(self):
        super().setUp()
        self.posts = []
        old = {k: self.inst.meta.get(k) for k in ("signup_sent", "event_discord", "dc_events")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.set_server_meta("main", signup_sent=None, event_discord=None, dc_events=None)
        for p in (mock.patch.object(D, "webhook_parts", lambda: ("1", "tok")),
                  mock.patch.object(D, "webhook_call", lambda m, suffix="", body=None, query="": self.posts.append(body))):
            p.start()
            self.addCleanup(p.stop)
        D.write_json(D.DLINKS_FILE, {"alice": {"name": "Alice", "uid": UID}})
        self.e = weekly("dn", "Derby night", 2)
        self.st, = self.events(self.e, su=dict(SU_ON, remind=30))
        self.tsv([("dn", self.st, "alice", "Alice", 1), ("dn", self.st, "bob", "Bob", 2), ("dn", self.st, "carol", "Carol", 3)])
        self.online = ["Carol"]

    def tick(self, t):
        with Threads(), mock.patch.object(D, "now", lambda: t):
            D.APP._signup_tick(self.inst)

    def start(self, start, **kw):
        a = {"id": "dn", "name": "Derby night", "end": self.st + 5400, "start": start, "st": self.st, "off": False}
        a.update(kw)
        D.set_server_meta("main", event_active=a)


class Tick(TickBase):
    def test_reminder_once(self):
        self.tick(self.st - 3600)                            # not yet: 30 minutes before
        self.assertEqual(self.posts, [])
        self.tick(self.st - 600)
        self.assertEqual(len(self.posts), 1)
        b = self.posts[0]
        self.assertEqual(b["allowed_mentions"], {"parse": [], "users": [UID]})
        self.assertEqual(b["username"], "BeamMP events")
        self.assertTrue(b["content"].startswith("⏰ **Derby night** starts <t:%d:R> on the server - map utah." % self.st))
        self.assertIn("Also signed up (no Discord link): Bob", b["content"])
        self.assertNotIn("Carol", b["content"], "players on the server aren't pinged or listed")
        self.tick(self.st - 500)
        self.assertEqual(len(self.posts), 1, "once")
        self.assertIn("dn@%d:r" % self.st, self.inst.meta["signup_sent"])

    def test_start_once_and_the_keep_rule(self):
        self.start(self.st + 2)
        t = self.st + 300                                    # a slow restart: next week is the open occurrence now
        with mock.patch.object(D, "now", lambda: t):
            self.assertNotIn("dn@%d" % self.st, D.read_signups(self.inst)[0], "without keep the rows are gone")
        self.tick(t)
        self.assertEqual(len(self.posts), 1)
        self.assertTrue(self.posts[0]["content"].startswith("🏁 **Derby night** starts now on the server - map utah!"))
        self.assertEqual(self.posts[0]["allowed_mentions"]["users"], [UID])
        D.set_server_meta("main", signup_sent=json.loads(json.dumps(self.inst.meta["signup_sent"])))   # as after a reload
        self.tick(t + 20)
        self.assertEqual(len(self.posts), 1)

    def test_no_start_ping(self):
        self.start(self.st + 2, st=None)
        self.tick(self.st + 30)                              # no planned start: an event_active from 1.19
        self.start(self.st - 601)
        self.tick(self.st)                                   # more than 10 minutes after the start
        D.set_server_meta("main", event_active=None)
        self.tick(self.st + 30)                              # never started (overlap, skipped, dashboard down)
        self.assertEqual(self.posts, [])

    def test_offline_start(self):
        self.start(self.st + 2, off=True)
        self.tick(self.st + 10)
        self.assertEqual(len(self.posts), 1)
        b = self.posts[0]
        self.assertEqual(b["content"], "🏁 **Derby night** should start now, but the server is offline. The team has been told.")
        self.assertEqual(b["allowed_mentions"], {"parse": [], "users": []})
        self.assertIn(("Event started with the server off: Derby night", "3 players had signed up. They weren't pinged."), self.notes)

    def test_restarting_is_not_offline(self):
        self.state = "restarting"                            # the event's own map switch
        self.start(self.st + 2, off=False)
        self.tick(self.st + 10)
        self.assertIn("starts now", self.posts[0]["content"])

    def test_nothing_while_off(self):
        self.rm("signup.txt")
        D.set_server_meta("main", event_signup=None)
        self.start(self.st + 2)
        self.tick(self.st + 10)
        self.tick(self.st - 600)
        self.assertEqual(self.posts, [])
        self.assertNotIn("signup_sent", self.inst.meta)
        self.assertIsNone(self.read("signup.txt"))

    def test_nobody_signed_up_is_not_marked(self):
        self.rm("signups.tsv")
        self.start(self.st + 2)
        with mock.patch.object(D, "set_server_meta", lambda *a, **k: self.fail("servers.json rewritten for nothing")):
            self.tick(self.st + 10)
        self.assertEqual(self.posts, [])
        self.assertNotIn("signup_sent", self.inst.meta)
        self.tsv([("dn", self.st, "alice", "Alice", 1)])     # a late sign-up within the 10 minutes still gets it
        self.tick(self.st + 60)
        self.assertEqual(len(self.posts), 1)

    def test_interested_merged(self):
        D.set_server_meta("main", event_signup=dict(SU_ON, remind=30, interested=True), event_discord={"on": True})
        D.APP.bot.ev_uids[("main", "dn", self.st)] = [UID, UID2]
        self.addCleanup(D.APP.bot.ev_uids.clear)
        self.addCleanup(D.APP.bot.ev_seen.clear)
        seen(("main", "dn", self.st))
        self.start(self.st + 2)
        self.tick(self.st + 10)
        self.assertEqual(self.posts[0]["allowed_mentions"]["users"], [UID, UID2])

    def test_posted_from_a_thread(self):
        self.assertIn("self._signup_tick(inst)", inspect.getsource(D.App._monitor_one))
        src = inspect.getsource(D.App._signup_tick)
        self.assertIn("threading.Thread(target=self._signup_post", src)
        self.assertNotIn("webhook_call", src)
        for f in (D.App._signup_post, D.Handler.post_events):
            body = inspect.getsource(f)
            for m in re.finditer(r"webhook_call\(.*", body):
                self.assertIn('"parse": []', body[m.start():m.start() + 300], f.__name__)
        self.assertNotIn("everyone", inspect.getsource(D.App._signup_post))


class Cancelled(TickBase):
    def save(self, e):
        h = Fake({"events": [e]})
        with Threads():
            D.Handler.post_events(h, {})
        self.assertEqual(h.out[0], 200, h.out)

    def test_skip_pause_delete(self):
        nxt = D.event_next_start(self.e, self.st + 61)
        self.save(dict(self.e, skip=[D.occ_date(self.st)]))
        self.assertEqual(self.posts, [{"username": "BeamMP events", "allowed_mentions": {"parse": []},
                                       "content": "📅 **Derby night** on <t:%d:F> won't happen. Next: <t:%d:F>." % (self.st, nxt)}])
        self.save(self.e)                                    # undo: the old rows count again; nothing posted
        self.assertEqual(len(self.posts), 1)
        self.save(dict(self.e, at="20:00"))                  # moved, not cancelled
        self.assertEqual(len(self.posts), 1)
        self.tsv([("dn", D.event_next_start(dict(self.e, at="20:00"), D.now()), "alice", "Alice", 1)])
        self.save(dict(self.e, at="20:00", on=False))
        self.assertTrue(self.posts[-1]["content"].endswith("won't happen."))
        self.assertEqual(len(self.posts), 2)


# ---------- a stand-in for Discord's REST API (ES_DISCORD_API)
class FakeDiscord:
    def __init__(self):
        self.calls, self.events, self.users, self.fail = [], {}, {}, []
        self.next_id = 800000000000000001
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                code, out = fake.handle(self.command, self.path[len("/api"):], body)
                raw = json.dumps(out).encode() if out is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PATCH = do_DELETE = go

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/api" % self.srv.server_address[1]

    def handle(self, method, path, body):
        self.calls.append((method, path, body))
        for i, (m, p, code, out) in enumerate(self.fail):
            if m == method and p in path:
                del self.fail[i]
                return code, out
        m = re.fullmatch(r"/guilds/(\d+)/scheduled-events(?:/(\d+))?(/users)?(\?.*)?", path)
        if not m:
            return 404, {"code": 0}
        eid, users, q = m.group(2), m.group(3), m.group(4) or ""
        if users:
            after = re.search(r"after=(\d+)", q)
            lst = sorted(self.users.get(eid, []), key=lambda u: int(u["user"]["id"]))
            if after:
                lst = [u for u in lst if int(u["user"]["id"]) > int(after.group(1))]
            return 200, lst[:100]
        if method == "GET" and not eid:
            return 200, [dict(e, user_count=len(self.users.get(k, []))) for k, e in self.events.items()
                         if e.get("guild_id") == m.group(1)]
        if method == "POST" and not eid:
            k = str(self.next_id)
            self.next_id += 1
            self.events[k] = dict(body, id=k, guild_id=m.group(1), status=1, creator_id=BOT_UID)
            return 200, self.events[k]
        if eid not in self.events:
            return 404, {"code": 10070, "message": "Unknown Guild Scheduled Event"}
        if method == "DELETE":
            del self.events[eid]
            return 204, None
        self.events[eid].update(body)
        return 200, self.events[eid]

    def writes(self):
        return [(m, p, b) for m, p, b in self.calls if m != "GET"]


class WorkerBase(SignupBase):
    @classmethod
    def setUpClass(cls):
        cls.api = FakeDiscord()

    @classmethod
    def tearDownClass(cls):
        cls.api.srv.shutdown()

    def setUp(self):
        super().setUp()
        api = self.api
        api.calls[:], api.fail[:] = [], []
        api.events.clear()
        api.users.clear()
        bot = self.bot = D.APP.bot
        keep = {k: getattr(bot, k) for k in ("state", "ev_state", "ev_err", "ev_wait_until", "ev_perm_retry", "ev_list_at",
                                             "ev_uids", "ev_fetch", "ev_seen", "ev_400", "app_id", "user_id")}
        self.addCleanup(lambda: [setattr(bot, k, v) for k, v in keep.items()])
        bot.state, bot.ev_state, bot.ev_err, bot.ev_wait_until, bot.ev_perm_retry, bot.ev_list_at = "online", "", "", 0, 0, 0
        bot.ev_uids, bot.ev_fetch, bot.ev_seen, bot.ev_400, bot.user_id = {}, {}, {}, {}, BOT_UID
        orphans = D.APP.state.pop("dc_orphans", None)
        self.addCleanup(lambda: D.APP.state.update(dc_orphans=orphans) if orphans else D.APP.state.pop("dc_orphans", None))
        old = {k: self.inst.meta.get(k) for k in ("event_discord", "dc_events", "signup_sent")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.set_server_meta("main", event_discord={"on": True}, dc_events=None)
        self.t = D.now()
        for p in (mock.patch.object(D, "DISCORD_API", api.url),
                  mock.patch.dict(D.APP.settings.data, {"discord_bot": True, "discord_bot_guild": GID}),
                  mock.patch.dict(D.APP.secrets.cache, {"DISCORD_BOT_TOKEN": "fake-token"}),
                  mock.patch.object(D, "now", lambda: self.t)):
            p.start()
            self.addCleanup(p.stop)
        self.e = weekly("dn", "Derby night", 3, steps=[{"after": 5, "do": "derby", "minutes": 10},
                                                       {"after": 20, "do": "race", "track": "Ring", "laps": 3}])
        self.st, = self.events(self.e, event_discord={"on": True})

    def go(self, t=None, list_=True):
        if t is not None:
            self.t = t
        if list_:
            self.bot.ev_list_at = 0
        self.api.calls[:] = []
        self.bot.events_pass()
        return self.api.writes()

    def ent(self, eid="dn"):
        return D.dc_entries(self.inst).get(eid)


class Worker(WorkerBase):
    def test_body(self):
        b = D.dc_event_body(self.inst, dict(self.e, name="N" * 150, text="T" * 1500), self.st)
        self.assertEqual(len(b["name"]), 100)
        self.assertLessEqual(len(b["description"]), 1000)
        self.assertLessEqual(len(b["entity_metadata"]["location"]), 100)
        b = D.dc_event_body(self.inst, dict(self.e, text="Bring a tank."), self.st)
        self.assertEqual((b["privacy_level"], b["entity_type"]), (2, 3))
        self.assertRegex(b["scheduled_start_time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertEqual(b["scheduled_start_time"], time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(self.st)))
        self.assertEqual(b["scheduled_end_time"], time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(self.st + 90 * 60)))
        self.assertEqual(b["entity_metadata"]["location"], "BeamMP: Test server")
        self.assertEqual(b["description"], "Bring a tank.\nMap: utah.\nThen: derby at +5 min, race on Ring at +20 min.\n"
                                           "Join in BeamMP: find \"Test server\" in the server list.\n"
                                           "In the game: type /event join to sign up.")
        self.assertNotIn("30814", json.dumps(b), "never the server's address")
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True))
        self.assertIn("Click Interested to get a ping here when it starts.", D.dc_event_body(self.inst, self.e, self.st)["description"])

    def test_create_edit_move_start_end(self):
        w = self.go()
        self.assertEqual([(m, p) for m, p, _ in w], [("POST", "/guilds/%s/scheduled-events" % GID)])
        ent = self.ent()
        self.assertEqual((ent["state"], ent["st"], ent["gid"]), ("sched", self.st, GID))
        eid = ent["eid"]
        self.assertEqual(self.go(), [], "nothing changed: nothing sent")
        self.assertEqual(self.bot.ev_state, "ok")
        self.assertEqual(self.bot.info()["events_perm"], "ok")
        # edited name: PATCH, Interested stays (same Discord event)
        self.e["name"] = "Derby night XL"
        self.events(self.e, event_discord={"on": True})
        w = self.go()
        self.assertEqual([(m, p) for m, p, _ in w], [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid))])
        self.assertEqual(w[0][2]["name"], "Derby night XL")
        self.assertNotIn("entity_type", w[0][2])
        # moved to 20:00: PATCH, same event
        self.e["at"] = "20:00"
        st2, = self.events(self.e, event_discord={"on": True})
        w = self.go()
        self.assertEqual(w[0][2]["scheduled_start_time"], D.dc_iso(st2))
        self.assertEqual((self.ent()["eid"], self.ent()["st"]), (eid, st2))
        # it starts: ACTIVE
        D.set_server_meta("main", event_active={"id": "dn", "name": "x", "st": st2, "start": st2 + 1, "end": st2 + 5400})
        w = self.go(st2 + 5)
        self.assertEqual(w, [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid), {"status": 2})])
        self.assertEqual(self.ent()["state"], "active")
        self.assertEqual(self.go(st2 + 600), [], "running: nothing else")
        # it ends: COMPLETED, and next week's is created on the same pass
        D.set_server_meta("main", event_active=None)
        w = self.go(st2 + 5410)
        self.assertEqual(w[0], ("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid), {"status": 3}))
        self.assertEqual(w[1][0], "POST")
        nxt = D.event_next_start(self.e, st2 + 5410)
        self.assertEqual((self.ent()["st"], self.ent()["state"]), (nxt, "sched"))
        self.assertNotEqual(self.ent()["eid"], eid)

    def test_delete_pause_skip_missed(self):
        self.go()
        eid = self.ent()["eid"]
        # skipped once: deleted, the next occurrence created
        self.events(dict(self.e, skip=[D.occ_date(self.st)]), event_discord={"on": True})
        w = self.go()
        self.assertEqual([m for m, _, _ in w], ["DELETE", "POST"])
        self.assertIn(eid, w[0][1])
        self.assertEqual(self.ent()["st"], D.event_next_start(self.e, self.st + 61))
        # paused: deleted, forgotten
        self.events(dict(self.e, on=False), event_discord={"on": True})
        self.assertEqual([m for m, _, _ in self.go()], ["DELETE"])
        self.assertIsNone(self.ent())
        # hidden from Discord: the same
        self.events(self.e, event_discord={"on": True})
        self.go()
        self.events(dict(self.e, discord=False), event_discord={"on": True})
        self.assertEqual([m for m, _, _ in self.go()], ["DELETE"])
        # missed (never started): deleted once its end passed, then the next one
        self.events(self.e, event_discord={"on": True})
        self.go()
        self.assertEqual(self.go(self.st + 600), [], "started late or not at all: wait for its end")
        w = self.go(self.st + 90 * 60 + 1)
        self.assertEqual([m for m, _, _ in w], ["DELETE", "POST"])
        # deleted from the list
        self.events(event_discord={"on": True})
        self.assertEqual([m for m, _, _ in self.go()], ["DELETE"])
        self.assertIsNone(self.inst.meta.get("dc_events"))

    def test_deleted_by_hand_is_not_made_again(self):
        self.go()
        self.api.events.clear()                              # someone deleted it in Discord
        self.e["name"] = "Renamed"
        self.events(self.e, event_discord={"on": True})
        self.go(list_=False)
        self.assertEqual((self.ent()["state"], self.ent()["st"]), ("gone", self.st))
        self.assertEqual(self.go(), [], "not again for this start")
        # missing from the guild's list also counts as gone
        D.set_server_meta("main", dc_events=None)
        self.go()
        self.api.events.clear()
        self.assertEqual(self.go(), [])
        self.assertEqual(self.ent()["state"], "gone")

    def test_a_status_400_ends_the_entry(self):
        self.go()
        self.api.fail.append(("PATCH", "/scheduled-events/", 400, {"code": 0, "message": "Invalid status"}))
        D.set_server_meta("main", event_active={"id": "dn", "name": "x", "st": self.st, "start": self.st, "end": self.st + 5400})
        self.go(self.st + 5)
        self.assertEqual(self.ent()["state"], "done")
        self.assertEqual(self.go(self.st + 60), [], "never retried")

    def test_two_400s_give_up(self):
        for _ in range(2):
            self.api.fail.append(("POST", "/scheduled-events", 400, {"code": 50035, "message": "Invalid Form Body"}))
        self.go()
        self.assertIsNone(self.ent())
        self.go()
        self.assertEqual(self.ent()["state"], "gone")
        self.assertEqual(self.go(), [])

    def test_missing_permission(self):
        self.api.fail.append(("POST", "/scheduled-events", 403, {"code": 50013, "message": "Missing Permissions"}))
        self.events(self.e, weekly("tw", "Two", 4), event_discord={"on": True})
        w = self.go()
        self.assertEqual(len(w), 1, "no more writes that pass")
        self.assertEqual(self.bot.ev_state, "perm")
        self.assertEqual(self.bot.info()["events_perm"], "missing")
        self.assertEqual(D.discord_events_view(self.inst)["state"], "perm")
        self.assertIn("Create Events", D.discord_events_view(self.inst)["note"])
        self.assertEqual(self.go(), [], "waits 30 minutes")
        self.assertEqual(self.api.calls, [])
        self.bot.ev_perm_retry = 0                           # what Save events does
        self.assertEqual(len(self.go()), 2)
        self.assertEqual(self.bot.ev_state, "ok")

    def test_rate_limited(self):
        self.api.fail.append(("GET", "/scheduled-events", 429, {"retry_after": 7.5, "global": False}))
        self.assertEqual(self.go(), [])
        self.assertAlmostEqual(self.bot.ev_wait_until, time.time() + 7.5, delta=2)
        self.assertEqual(self.go(), [])
        self.assertEqual(self.api.calls, [], "waits what Discord asked")
        self.bot.ev_wait_until = 0
        self.assertEqual(len(self.go()), 1)

    def test_too_many_events(self):
        self.api.fail.append(("POST", "/scheduled-events", 400, {"code": 30038, "message": "Maximum number of guild events reached (100)"}))
        self.go()
        self.assertEqual(D.discord_events_view(self.inst), {"on": True, "state": "error", "note": D.DC_FULL_NOTE})

    def test_switch_off_and_guild_change(self):
        self.go()
        eid = self.ent()["eid"]
        D.set_server_meta("main", event_discord={"on": False})
        w = self.go()
        self.assertEqual(w, [("DELETE", "/guilds/%s/scheduled-events/%s" % (GID, eid), None)])
        self.assertNotIn("dc_events", self.inst.meta)
        self.assertEqual(self.go(), [])
        # another Discord server picked: deleted in the old one, made in the new one
        D.set_server_meta("main", event_discord={"on": True})
        self.go()
        old = self.ent()["eid"]
        with mock.patch.dict(D.APP.settings.data, {"discord_bot_guild": GID_OLD}):
            w = self.go()
        self.assertEqual([(m, p.split("/scheduled")[0]) for m, p, _ in w],
                         [("DELETE", "/guilds/%s" % GID), ("POST", "/guilds/%s" % GID_OLD)])
        self.assertIn(old, w[0][1])

    def test_bot_off(self):
        self.bot.state = "connecting"
        self.assertEqual(self.go(), [])
        self.assertEqual(self.api.calls, [])
        self.assertEqual(D.discord_events_view(self.inst)["state"], "botoff")

    def interested(self):
        self.go()
        eid = self.ent()["eid"]
        self.api.users[eid] = [{"user": {"id": UID}}, {"user": {"id": UID2}}, {"user": {"id": UID3, "bot": True}}]
        return eid

    def test_interested_off_reads_no_users(self):
        self.interested()
        self.go()
        self.go(self.st - 60)
        self.assertEqual(self.ent()["n"], 3)
        self.assertFalse([c for c in self.api.calls if "/users" in c[1]])
        self.assertEqual(self.bot.interested("main", "dn", self.st), [])

    def test_interested_users(self):
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True))
        D.write_json(D.DLINKS_FILE, {"alice": {"name": "Alice", "uid": UID}})
        eid = self.interested()
        self.go()
        self.assertEqual(self.ent()["n"], 3)
        self.assertEqual(len([c for c in self.api.calls if "/users" in c[1]]), 1)
        self.assertEqual(self.bot.interested("main", "dn", self.st), [UID, UID2], "bots left out")
        self.go()
        self.assertFalse([c for c in self.api.calls if "/users" in c[1]], "same count, far from the start: not again")
        self.go(self.st - 120)
        self.assertFalse([c for c in self.api.calls if "/users" in c[1]], "read less than a minute ago")
        k = ("main", "dn", self.st)
        self.bot.ev_fetch[k] = (3, time.time() - 61)
        self.go(self.st - 120)
        self.assertEqual(len([c for c in self.api.calls if "/users" in c[1]]), 1, "close to the start")
        self.api.users[eid].append({"user": {"id": UID4}})
        self.go(self.st - 7200)
        self.assertEqual(self.bot.interested("main", "dn", self.st), [UID, UID2, UID4], "count changed")
        # what is written down: counts and BeamMP names, never a Discord id
        D.write_signup_txt(self.inst)
        txt = self.read("signup.txt")
        self.assertIn("dc=dn@%d\t4\n" % self.st, txt)
        self.assertIn("dname=dn@%d\tAlice\n" % self.st, txt)
        with open(D.SERVERS_FILE, encoding="utf-8") as f:
            raw = f.read()
        for u in (UID, UID2, UID3, UID4):
            self.assertNotIn(u, raw)
            self.assertNotIn(u, txt)
        self.assertEqual(D.event_signup_count(self.inst, self.e, self.st), 4)
        h = Fake()
        D.Handler.get_events(h, {})
        dump = json.dumps(h.out[1])
        self.assertIsNone(re.search(r"\d{15,21}", dump))
        self.assertEqual(h.out[1]["events"][0]["interested"], 4)
        self.assertEqual(h.out[1]["discord"], {"on": True, "state": "ok", "note": "Up to date."})
        h = Fake()
        D.Handler.get_events_signups(h, {})
        ev = h.out[1]["events"][0]
        self.assertEqual((ev["interested"], ev["interested_unlinked"]), (4, 2))
        self.assertIn({"name": "Alice", "t": 0, "linked": True, "discord": True}, ev["players"])
        self.assertIsNone(re.search(r"\d{15,21}", json.dumps(h.out[1])))
        # turned off: the ids are forgotten
        D.set_server_meta("main", event_signup=SU_ON)
        self.go()
        self.assertEqual(self.bot.ev_uids, {})
        D.write_signup_txt(self.inst)
        self.assertNotIn("dname=", self.read("signup.txt"))

    def test_post_events_discord(self):
        def post(dc, state="online"):
            self.bot.state = state
            h = Fake({"events": [dict(self.e, steps=[])], "discord": dc})
            D.Handler.post_events(h, {})
            return h.out
        D.set_server_meta("main", event_discord=None)
        self.assertEqual(post({"on": True}, "connecting"), (400, {"error": "Set up the Discord bot first"}))
        self.assertEqual(post({"on": False}, "connecting")[0], 200)
        self.assertNotIn("event_discord", self.inst.meta, "nothing stored while never on")
        self.bot.ev_wake.clear()
        self.bot.ev_perm_retry = time.time() + 999
        self.assertEqual(post({"on": True})[0], 200)
        self.assertEqual(self.inst.meta["event_discord"], {"on": True})
        self.assertTrue(self.bot.ev_wake.is_set())
        self.assertEqual(self.bot.ev_perm_retry, 0)
        self.assertEqual(post("yes"), (400, {"error": "bad setting"}))
        self.assertEqual(post({"on": False})[0], 200)
        self.assertEqual(self.inst.meta["event_discord"], {"on": False})

    def test_invite_and_ready(self):
        self.bot.app_id = "555555555555555555"
        self.assertIn("permissions=17592186113024", self.bot.info()["invite"])
        self.assertEqual(D.INVITE_PERMS, 68608 + (1 << 44))
        self.assertIn('self.user_id = str(u.get("id") or "")', inspect.getsource(D.DiscordBot.session))
        self.assertIn("self.events_loop", inspect.getsource(D.DiscordBot.run))


class ReviewWP3(WorkerBase):
    """Found in the review of work package 3."""
    def test_no_create_two_minutes_before_the_start(self):
        e = weekly("sn", "Soon", 3)
        st = D.event_next_start(e, D.now())
        self.events(e, event_discord={"on": True})
        self.assertEqual(self.go(st - 90), [], "Discord refuses a start in the past: no create this close to it")
        self.assertIsNone(self.ent("sn"))
        self.assertEqual([m for m, _, _ in self.go(st - 200)], ["POST"])

    def test_switch_off_completes_a_running_one(self):
        self.go()
        eid = self.ent()["eid"]
        D.set_server_meta("main", event_active={"id": "dn", "name": "x", "st": self.st, "start": self.st, "end": self.st + 5400})
        self.go(self.st + 5)
        self.assertEqual(self.ent()["state"], "active")
        D.set_server_meta("main", event_discord={"on": False})
        self.assertEqual(self.go(self.st + 60), [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid), {"status": 3})])
        self.assertNotIn("dc_events", self.inst.meta)

    def test_signup_txt_discord_lines_only_while_on(self):
        D.write_json(D.DLINKS_FILE, {"alice": {"name": "Alice", "uid": UID}})
        self.go()
        D.set_server_meta("main", dc_events={"dn": dict(self.ent(), n=3)})
        self.bot.ev_uids[("main", "dn", self.st)] = [UID]
        D.write_signup_txt(self.inst)
        txt = self.read("signup.txt")
        self.assertIn("dc=dn@%d\t3\n" % self.st, txt)
        self.assertNotIn("dname=", txt, "names of Interested people only while they are pinged too")
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True))
        D.write_signup_txt(self.inst)
        self.assertIn("dname=dn@%d\tAlice\n" % self.st, self.read("signup.txt"))
        D.set_server_meta("main", event_discord={"on": False})
        D.write_signup_txt(self.inst)
        txt = self.read("signup.txt")
        self.assertNotIn("dc=", txt)
        self.assertNotIn("dname=", txt)
        self.assertEqual(D.discord_interested_count(self.inst, "dn", self.st), 0)

    def test_users_budget_goes_to_the_soonest_start(self):
        # 450 people clicked Interested on the sooner event: its 5 pages use the whole users budget of a pass. Before,
        # the later event (first by id) took one call, the sooner one ran out on its last page and its list was never
        # kept, so none of them was pinged; and the pass ended early for every other event and server.
        su = dict(SU_ON, interested=True)
        soon = weekly("zz", "Soon", 2)
        self.events(self.e, soon, su=su, event_discord={"on": True})
        self.go()
        ez, ed = self.ent("zz")["eid"], self.ent("dn")["eid"]
        self.api.users[ez] = [{"user": {"id": str(10 ** 17 + i)}} for i in range(450)]
        self.api.users[ed] = [{"user": {"id": UID}}]
        self.bot.ev_state = ""
        self.go()
        self.assertEqual(len(self.bot.interested("main", "zz", self.ent("zz")["st"])), 450)
        self.assertEqual(self.bot.ev_state, "ok", "the pass went on")
        self.go()                                            # the next pass: the other event gets its turn
        self.assertEqual(self.bot.interested("main", "dn", self.st), [UID])

    def test_not_more_than_31_days_ahead(self):
        far = one_off("far", "Far away", 40)
        self.events(far, event_discord={"on": True})
        self.assertEqual(self.go(), [])
        self.assertIsNone(self.ent("far"))
        self.assertEqual([m for m, _, _ in self.go(D.now() + 10 * 86400)], ["POST"])

    def test_users_404_is_gone(self):
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True))
        self.go()
        eid = self.ent()["eid"]
        self.api.users[eid] = [{"user": {"id": UID}}]
        self.api.fail.append(("GET", "/%s/users" % eid, 404, {"code": 10070, "message": "Unknown Guild Scheduled Event"}))
        self.go()
        self.assertEqual(self.ent()["state"], "gone")
        self.assertEqual(self.bot.interested("main", "dn", self.st), [])

    def test_after_giving_up_the_next_start_counts_again(self):
        bad = ("POST", "/scheduled-events", 400, {"code": 50035, "message": "Invalid Form Body"})
        self.api.fail += [bad, bad]
        self.go()
        self.go()
        self.assertEqual(self.ent()["state"], "gone")
        nxt = D.event_next_start(self.e, self.st + 5401)
        self.api.fail.append(bad)
        self.go(self.st + 5401)                              # next week's start is wanted now: one 400 isn't two
        self.assertEqual((self.ent()["state"], self.ent()["st"]), ("gone", self.st))
        self.go()
        self.assertEqual((self.ent()["state"], self.ent()["st"]), ("sched", nxt))


class Extras(TickBase):
    """WP4, spec 11: the sign-up count in the announcements, /events in Discord and on the public status page.
    A count only, never a name; nothing changes while sign-up is off."""

    def announce(self, su=SU_ON, rows=True, **kw):
        e = dict(self.e, announce=30, **kw)
        self.events(e, su=su)
        if not rows:
            self.rm("signups.tsv")
        t = self.st - 600
        with mock.patch.object(D, "now", lambda: t):
            D.APP._event_tick(self.inst, {})
        self.assertEqual(len(self.posts), 1)
        return self.posts[0], self.said[-1]

    def test_announcement_with_sign_up(self):
        post, said = self.announce()
        self.assertEqual(post["content"], "📅 **Derby night** starts <t:%d:R> on %s - map utah. Type /event join in the game to sign up - 3 already did."
                         % (self.st, D.discord_escape(self.inst.name)))
        self.assertEqual(post["allowed_mentions"], {"parse": []})
        self.assertTrue(said.endswith("on map utah! 3 signed up - type /event join."), said)
        for n in ("Alice", "Bob", "Carol"):
            self.assertNotIn(n, post["content"] + said)

    def test_announcement_with_nobody_signed_up(self):
        post, said = self.announce(rows=False)
        self.assertTrue(post["content"].endswith("map utah. Type /event join in the game to sign up."), post["content"])
        self.assertTrue(said.endswith("on map utah! Type /event join to sign up."), said)

    def test_announcement_without_sign_up_is_unchanged(self):
        post, said = self.announce(su=dict(SU_ON, on=False), text="Bring a car!")
        self.assertEqual(post["content"], "📅 **Derby night** starts <t:%d:R> on %s - map utah. Bring a car!"
                         % (self.st, D.discord_escape(self.inst.name)))
        self.assertTrue(said.endswith("on map utah!"), said)
        self.assertNotIn("/event", said)

    def test_ping_everyone_stays_as_it_was(self):
        post, _ = self.announce(ping=True)
        self.assertTrue(post["content"].startswith("@everyone 📅 **Derby night**"))
        self.assertEqual(post["allowed_mentions"], {"parse": ["everyone"]})
        self.assertIn("3 already did.", post["content"])

    def test_a_count_that_cannot_be_read_never_costs_the_announcement(self):
        with mock.patch.object(D, "read_signups", mock.Mock(side_effect=OSError("disk"))):
            post, said = self.announce()
        self.assertTrue(post["content"].endswith("Type /event join in the game to sign up."))
        self.assertTrue(said.endswith("Type /event join to sign up."), said)

    def test_events_in_discord(self):
        with mock.patch.object(D, "now", lambda: self.st - 3600):
            self.assertTrue(D.upcoming_events_text().endswith(", map utah - 3 signed up"), D.upcoming_events_text())
            self.rm("signups.tsv")
            self.assertTrue(D.upcoming_events_text().endswith(", map utah"))
            self.tsv([("dn", self.st, "alice", "Alice", 1)])
            self.events(self.e, su=dict(SU_ON, on=False))
            self.assertTrue(D.upcoming_events_text().endswith(", map utah"), "sign-up off: as in 1.19")
            self.assertNotIn("Alice", D.upcoming_events_text())

    def test_public_status_page(self):
        D._STATUS_CACHE["t"] = 0
        self.addCleanup(D._STATUS_CACHE.update, t=0)
        d = D.public_status()
        ev = next(x for x in d["servers"][0]["events"] if x["name"] == "Derby night")
        self.assertEqual(ev["signed"], 3)
        html = D.render_status_page(d)
        self.assertIn(" · 3 signed up", html)
        for n in ("Alice", "Bob", "Carol"):
            self.assertNotIn(n, html)
            self.assertNotIn(n, json.dumps(d))
        # sign-up off: no count, the page as in 1.19
        self.events(self.e, su=dict(SU_ON, on=False))
        D._STATUS_CACHE["t"] = 0
        d = D.public_status()
        ev = next(x for x in d["servers"][0]["events"] if x["name"] == "Derby night")
        self.assertEqual(ev["signed"], 0)
        self.assertNotIn("signed up", D.render_status_page(d))

    def test_count_is_game_plus_discord(self):
        old = {k: self.inst.meta.get(k) for k in ("event_discord", "dc_events")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.set_server_meta("main", event_discord={"on": True},
                          dc_events={"dn": {"gid": "1", "eid": "2", "st": self.st, "h": "x", "state": "sched", "n": 4, "seen": 0}})
        rows = D.read_signups(self.inst)[0]
        self.assertEqual(D.event_signup_count(self.inst, self.e, self.st, rows), 7)
        self.assertEqual(D.event_signup_count(self.inst, self.e, None, rows), 0)
        self.assertEqual(D.signup_announce_text(0), " Type /event join in the game to sign up.")
        self.assertEqual(D.signup_announce_text(7), " Type /event join in the game to sign up - 7 already did.")


class Card(SignupBase):
    """WP4, spec 10.1/10.3: the Events card's sign-up and Discord settings and the sign-up lists, the Discord bot
    card's Create Events line, HOWTO, search. The card sends what post_events reads and reads what get_events and
    get_events_signups send. No HTTP, so this runs on Windows too."""
    UI = os.path.join(harness.ROOT, "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def card(self):
        s = self.src("config.jsx")
        return s[s.index("/* ---------------- scheduled events */"):s.index("/* ---------------- moderation & anti-bot */")]

    def plain(self, js):
        card = self.card()
        block = card[card.index("// ---- plain logic (event sign-up)"):card.index("// ---- end of the plain logic (event sign-up)")]
        self.assertNotRegex(block, r"<[A-Za-z/>]", "no JSX in the plain logic")
        code = block.replace("export const ", "const ") + "\nconst out = x => console.log(JSON.stringify(x));\n" + js
        r = subprocess.run([shutil.which("node"), "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [json.loads(x) for x in r.stdout.splitlines()]

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_plain_logic_in_node(self):
        res = self.plain("""
out(signupBody({ on: 1, remind: "30", max: "500", interested: 0, extra: 1 }));
out(signupBody({ on: false, remind: 0, max: "", interested: true }));
out(signupBody({ on: true, remind: 10, max: 1.4 }));
out(untickPings([{ name: "a", ping: true }, { name: "b" }, { name: "c", ping: false }]));
out([0, 1, 2].map(n => signedText(n, 0)).concat([signedText(2, 1), signedText(0, 3)]));
out([badNamesText(1), badNamesText(4)]);
out(SU_REMIND.map(([n]) => n));
""")
        self.assertEqual(res[0], {"on": True, "remind": 30, "max": 200, "interested": False})
        self.assertEqual(res[1], {"on": False, "remind": 0, "max": 50, "interested": True})
        self.assertEqual(res[2]["max"], 2)
        self.assertEqual(res[3], [[{"name": "a", "ping": False}, {"name": "b"}, {"name": "c", "ping": False}], 1])
        self.assertEqual(res[4], [["Nobody signed up yet.", ""], ["1 signed up", ""], ["2 signed up", ""],
                                  ["2 signed up", " · 1 interested in Discord"], ["Nobody signed up yet.", " · 3 interested in Discord"]])
        self.assertEqual(res[5], ["1 sign-up has a name the dashboard can't use.", "4 sign-ups have names the dashboard can't use."])
        self.assertEqual(tuple(res[6]), D.SIGNUP_REMIND)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_review_counts_state_and_translation(self):
        """Review of WP4: each part of the count line is one whole text for translation (the joined line matched no
        key, so it stayed English); a removal refreshes only the counts (it reloaded the card and threw away unsaved
        changes); the Discord state line per state."""
        res = self.plain("""
out([signedText(2, 3), signedText(1, 1), signedText(0, 0)]);
out(patchCounts([{ id: "dn", name: "edited", signed: 5, interested: 1, bad_names: 2 }, { name: "new one" }, { id: "x", signed: 1 }],
  [{ id: "dn", name: "saved", signed: 4 }, { id: "zz", signed: 9 }]));
out(["botoff", "perm", "error", "full", "ok"].map(s => dcStateText(s === "full" ? { state: "error" } : { state: s, err: "HTTP 500" })));
""")
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        keys = {x.strip() for x in importlib.import_module("i18n").keys}
        for a, b in res[0]:
            for part in (a, b):
                if part:
                    self.assertIn(re.sub(r"\b[2-9]\b", "{}", part.strip()), keys, part)
        self.assertEqual(res[1], [{"id": "dn", "name": "edited", "signed": 4, "interested": 0, "bad_names": 0},
                                  {"name": "new one"}, {"id": "x", "signed": 1}])
        self.assertEqual(res[2], ["Discord events are paused while the bot is off.",
                                  "The bot can't make Discord events. Give its role \"Create Events\" (Discord: Server Settings → Roles), or invite it again from Settings → Discord bot.",
                                  "Discord events couldn't be updated: HTTP 500. Trying again in a few minutes.",
                                  "Your Discord has too many events. Remove some old ones in Discord.", "Up to date."])
        card = self.card()
        self.assertIn("<span>{sa}</span>{sb ? <span>{sb}</span> : null}", card)
        self.assertIn("<EventSignups e={e} d={d} mayList={mayList} after={recount} />", card)
        self.assertIn('setList(xs => patchCounts(xs, r.events || []))', card)
        self.assertNotIn("after={again}", card)
        self.assertIn("const txt = dcStateText(dc);", card)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_what_the_card_sends_is_accepted(self):
        """The body Save events builds (signupBody + discord) goes through post_events as it is."""
        body = self.plain('out({ signup: signupBody({ on: true, remind: 15, max: "30", interested: true }), discord: { on: false } });')[0]
        body["events"] = [dict(weekly("dn", "Derby night", 2), next=1, next3=[1], next_date="x", signed=2, interested=0, bad_names=0)]
        old = self.inst.meta.get("event_discord")
        self.addCleanup(lambda: D.set_server_meta("main", event_discord=old))
        D.set_server_meta("main", event_discord=None)
        self.inst.meta.pop("event_discord", None)
        h = Fake(body)
        with mock.patch.object(D, "webhook_parts", lambda: ("https://example.invalid/hook", "")), \
                mock.patch.object(D.APP.secrets, "has", lambda n: False):
            D.Handler.post_events(h, {})
        self.assertEqual(h.out[0], 200, h.out)
        self.assertEqual(self.inst.meta["event_signup"], {"on": True, "remind": 15, "max": 30, "interested": True})
        self.assertNotIn("event_discord", self.inst.meta, "never on: nothing stored")

    def test_the_card_sends_what_the_server_reads(self):
        card = self.card()
        self.assertIn("signup: signupBody(su), discord: { on: !!dc.on }", card)
        self.assertIn('L.api("/api/events/signups/remove", { json: { action: occ, name } })', card)
        self.assertIn("const occ = `${e.id}@${e.next}`;", card)
        self.assertTrue(D.SIGNUP_OCC_RE.fullmatch("dn@1765216800"))
        self.assertIn('L.api("/api/events/signups")', card)
        # per event: shown in Discord's Events list unless unticked (only false is stored)
        self.assertIn("checked={e.discord !== false} onChange={x => set(i, { discord: x.target.checked })}", card)
        ev, err = D.clean_event(dict(weekly("dn", "Derby night", 2), discord=False), {"utah"}, set(), [])
        self.assertIsNone(err)
        self.assertIs(ev["discord"], False)
        ev, err = D.clean_event(dict(weekly("dn", "Derby night", 2), discord=True), {"utah"}, set(), [])
        self.assertNotIn("discord", ev)

    def test_the_card_uses_what_the_server_sends(self):
        card = self.card()
        e = weekly("dn", "Derby night", 2)
        st, = self.events(e)
        self.tsv([("dn", st, "alice", "Alice", 1)])
        h = Fake()
        D.Handler.get_events(h, {})
        got = h.out[1]
        for k in ("signup", "discord", "has_bot", "has_webhook", "tz", "events"):
            self.assertIn(k, got)
            self.assertIn("d." + k, card, k)
        self.assertEqual(set(got["signup"]), {"on", "remind", "max", "interested", "damaged"})
        self.assertIn("d.signup.damaged", card)
        self.assertTrue({"on", "state", "note"} <= set(got["discord"]))
        for k in ("signed", "interested", "bad_names", "next", "id"):
            self.assertIn(k, got["events"][0])
            self.assertIn("e." + k, card, k)
        for st_ in ('"botoff"', '"perm"', '"error"', "dc.err"):
            self.assertIn(st_, card)
        h = Fake()
        D.Handler.get_events_signups(h, {})
        ev = h.out[1]["events"][0]
        self.assertEqual((ev["id"], ev["st"]), ("dn", st))
        self.assertIn("x.id === e.id && x.st === e.next", card)
        self.assertEqual(set(ev["players"][0]), {"name", "t", "linked", "discord"})
        for k in ("p.name", "p.linked", "p.discord", "rows.players"):
            self.assertIn(k, card)

    def test_error_view(self):
        bot = D.APP.bot
        with mock.patch.object(bot, "state", "online"), mock.patch.object(bot, "ev_state", "error"), \
                mock.patch.object(bot, "ev_err", "HTTP 500"), \
                mock.patch.object(D.APP, "settings", {"discord_bot": True, "discord_bot_guild": "1"}), \
                mock.patch.object(D.APP.secrets, "has", lambda n: True):
            v = D.discord_events_view(self.inst)
            self.assertEqual((v["state"], v["err"]), ("error", "HTTP 500"))
            self.assertEqual(v["note"], "Discord events couldn't be updated: HTTP 500. Trying again in a few minutes.")
            with mock.patch.object(bot, "ev_state", "full"):
                self.assertNotIn("err", D.discord_events_view(self.inst), "the card shows the too-many-events text")

    def test_who_sees_what(self):
        card = self.card()
        # the names come only from the moderators' route, and only when the user may see them; viewers see counts
        self.assertIn("const mayList = canModerate();", card)
        self.assertIn("{mayList && (", card)
        self.assertIn('import { canModerate } from "./players.jsx";', self.src("config.jsx"))
        self.assertIn('<span className="mono" data-notr>{p.name}</span>', card)
        self.assertIn("{!p.discord && <button", card, "Interested users can't be removed")
        self.assertNotIn("dangerouslySetInnerHTML", card)
        self.assertIn("/api/events/signups", D.MOD_GET)
        self.assertEqual(D.perm_group("GET", "/api/events/signups"), "players")

    def test_sign_up_on_unticks_ping_everyone(self):
        card = self.card()
        self.assertIn("if (next.on && !su.on) {", card)
        self.assertIn("const [l, n] = untickPings(list);", card)
        self.assertIn("if (n) { setList(l); setNotice(true); }", card)
        # the switch needs the webhook; Discord's list needs the bot (both can still be turned off)
        self.assertIn("disabled={!d.has_webhook && !su.on}", card)
        self.assertIn("disabled={!botReady && !dc.on}", card)
        self.assertIn('const botReady = d.discord && d.discord.state !== "botoff";', card)
        # Interested pings only with both switches on
        self.assertIn("{su.on && dc.on && <label", card)

    def test_other_places(self):
        g = self.src("games.jsx")
        for c in ('["/event", ', '["/event join 1", ', '["/event link", '):
            self.assertIn(c, g)
        self.assertIn("sign up signup ping discord events steps automatic weekly", self.src("search-places.js"))
        bot = self.src("settings-cards.jsx")
        self.assertIn('b.events_perm !== "ok"', bot)
        self.assertIn("The bot needs \"Create Events\" to show your events in Discord's Events list.", bot)
        self.assertIn("events_perm", D.APP.bot.info())

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        keys = {x.strip() for x in i18n.keys}
        for k in ["Let players sign up in the game",
                  "Players type /event in the game to see what's coming and /event join 1 to sign up. When the event starts, everyone who signed up gets a ping in your Discord.",
                  "Add your Discord webhook under Settings → Discord first.",
                  "Players can sign up, but they need the Discord bot to link their account and get a ping. Set it up in Settings → Discord bot.",
                  "Pinged players must be able to see the webhook's channel.", "Remind them before it starts", "Don't remind",
                  "10 minutes before", "15 minutes before", "30 minutes before", "1 hour before", "Places per event",
                  "Also ping people who clicked Interested in Discord", "Show events in Discord's Events list",
                  "Set up the Discord bot first (Settings → Discord bot).",
                  "The bot can't make Discord events. Give its role \"Create Events\" (Discord: Server Settings → Roles), or invite it again from Settings → Discord bot.",
                  "Discord events couldn't be updated: {}. Trying again in a few minutes.",
                  "Discord events are paused while the bot is off.",
                  "Your Discord has too many events. Remove some old ones in Discord.", "Up to date.",
                  "Show in Discord's Events list", "{} signed up", "1 signed up", "Nobody signed up yet.",
                  "· {} interested in Discord", "· 1 interested in Discord", "Show", "Hide", "no Discord link", "(Discord)",
                  "The sign-up list can't be read. Delete signups.tsv in the server's stats folder to start a new one.",
                  "The bot needs \"Create Events\" to show your events in Discord's Events list.",
                  "Only players who signed up get a ping now. \"Ping @everyone\" was turned off on your events - turn it on again if you still want it.",
                  "{} sign-ups have names the dashboard can't use.", "1 sign-up has a name the dashboard can't use.",
                  "the events that are coming up", "sign up for an event and get a ping on Discord when it starts",
                  "link your Discord for event pings"]:
            self.assertIn(k, keys, k)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Let players sign up in the game", "/api/events/signups/remove", "Show in Discord's Events list",
                     "link your Discord for event pings", "Create Events"):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


# ----------------------------------------------------------------------------- final pass (found by the reviewers)
import types


class FinalSteps(Base):
    """A game step is never sent while the game before it is still on (the plugin would skip it for good)."""
    active, tick = Steps.active, Steps.tick

    def test_hide_and_seek_needs_a_minute_more(self):
        # 60 s to join + 60 s head start + its minutes: a game 2 minutes after its length would land on its last second
        clean = lambda steps: D.clean_event(ev(steps=steps), AVAIL, {"cars.zip"}, TRACKS)[1]
        late = "Step 2 of Derby night starts before the game before it ends"
        self.assertEqual(clean([{"after": 5, "do": "hide", "minutes": 10}, {"after": 17, "do": "tag", "minutes": 5}]), late)
        self.assertIsNone(clean([{"after": 5, "do": "hide", "minutes": 10}, {"after": 18, "do": "tag", "minutes": 5}]))
        self.assertIsNone(clean([{"after": 5, "do": "tag", "minutes": 10}, {"after": 17, "do": "hide", "minutes": 5}]))
        self.assertEqual([D.event_step_room({"do": d, "minutes": 10}) for d in ("derby", "tag", "hide", "race")], [12, 12, 13, 12])

    def test_step_times(self):
        steps = [{"after": 0, "do": "say", "text": "Hi"}, {"after": 0, "do": "derby", "minutes": 10},
                 {"after": 12, "do": "say", "text": "Next: infection"}, {"after": 12, "do": "tag", "minutes": 5}, "junk",
                 {"after": 40, "do": "race", "track": "Ring", "laps": 3}]
        self.assertEqual(D.event_step_times(steps, False), [0, 0, 12, 12, None, 40])
        # after a map switch the derby starts 3 minutes in - and the game after it moves back with it
        self.assertEqual(D.event_step_times(steps, True), [0, 3, 12, 15, None, 40])
        # an event saved before hide and seek counted its head start: the next game waits the minute it needs
        old = [{"after": 5, "do": "hide", "minutes": 10}, {"after": 17, "do": "tag", "minutes": 5}]
        self.assertEqual(D.event_step_times(old, False), [5, 18])
        self.assertEqual(D.event_step_times([{"after": "x", "do": "tag", "minutes": "y"}], False), [0])

    def test_the_game_after_a_moved_game_waits_for_it(self):
        """A derby at +0 for 10 minutes and infection at +12 pass the check. After a map switch the derby starts at +3
        and is on until about +14:10: infection sent at +12 was answered with "Demolition derby is still on, so the
        event skipped the next game." and never ran."""
        steps = [{"after": 0, "do": "derby", "minutes": 10}, {"after": 12, "do": "tag", "minutes": 5}]
        self.assertIsNone(D.clean_event(ev(steps=steps), AVAIL, set(), TRACKS)[1])
        t0 = D.now() - 10
        self.active(t0, moved=True, steps=steps)
        self.tick(t0 + 181)
        self.assertEqual(self.actions, [("game", "derby", "10", "")])
        self.tick(t0 + 12 * 60 + 5)                        # the derby is still on: nothing is sent, nothing is marked
        self.assertEqual(len(self.actions), 1)
        self.assertEqual(self.inst.meta["event_active"]["done"], [0])
        self.tick(t0 + 15 * 60 + 1)
        self.assertEqual(self.actions[-1], ("game", "tag", "5", ""))
        self.assertEqual(self.notes, [])
        # without a map switch nothing moves
        self.actions = []
        self.active(t0, steps=steps)
        self.tick(t0 + 5)
        self.tick(t0 + 12 * 60 + 5)
        self.assertEqual(self.actions, [("game", "derby", "10", ""), ("game", "tag", "5", "")])


class FinalSkip(SignupBase):
    """Skip an occurrence, then change the event's time: the sign-ups of the skipped day sit under the old time."""

    BODY = r'''
local G = esTestG
write("signup.txt", [==[
%s]==])
write("signups.tsv", [==[
%s]==])
G.su.cfgAt = -1000
chats = {} clock = clock + 11
esOnChat(2, "Bob", "/event join 1")
assert(to(2):find("You're signed up for Tuesday race", 1, true), to(2))
local f = read("signups.tsv")
assert(f:find("\tbob\t", 1, true), f)
assert(not f:find("\talice\t", 1, true), "a sign-up for the skipped day was moved to the next start: " .. f)
assert(f:find("\tcarol\t", 1, true), "a sign-up that only follows the changed time was dropped: " .. f)
'''

    def setup(self):
        tue = weekly("tue", "Tuesday race", 3)
        st = D.event_next_start(tue, D.now())              # 19:00 on the day that gets skipped
        tue = dict(tue, skip=[D.occ_date(st)], at="20:00")  # skipped, and then moved to 20:00
        nxt, = self.events(tue)
        self.assertEqual(D.occ_date(nxt), D.occ_date(st + 7 * 86400))
        return st, nxt

    def test_skip_lines_name_the_starts_the_rows_use(self):
        st, nxt = self.setup()
        self.assertTrue(D.write_signup_txt(self.inst))
        lines = self.read("signup.txt").splitlines()
        self.assertEqual([l for l in lines if l.startswith("skip=")], ["skip=tue\t%d" % (st + 3600)], "no rows: only the new time")
        # Alice signed up for the skipped day while it was at 19:00; Carol for next week at its old time (she is moved)
        self.tsv([("tue", st, "alice", "Alice", 1), ("tue", nxt - 3600, "carol", "Carol", 2),
                  ("zz", st, "dave", "Dave", 3), ("tue", 99999999999, "eve", "Eve", 4)])
        self.assertTrue(D.write_signup_txt(self.inst))
        lines = self.read("signup.txt").splitlines()
        self.assertEqual([l for l in lines if l.startswith("skip=")], ["skip=tue\t%d" % (st + 3600), "skip=tue\t%d" % st])
        self.assertFalse(D.write_signup_txt(self.inst), "written again without a change")
        # the dashboard never counted them either
        self.tsv([("tue", st, "alice", "Alice", 1), ("tue", nxt - 3600, "carol", "Carol", 2), ("zz", st, "dave", "Dave", 3)])
        self.assertEqual([r["name"] for r in D.read_signups(self.inst)[0]["tue@%d" % nxt]], ["Carol"])

    def test_a_start_far_in_the_future_is_no_error(self):
        # a hand-edited signups.tsv: Windows can't turn a time after the year 3000 into a date (OSError there)
        self.assertEqual(D.occ_date(99999999999), "" if os.name == "nt" else D.occ_date(99999999999))
        st, nxt = self.setup()
        self.tsv([("tue", nxt - 3600, "carol", "Carol", 2), ("tue", 99999999999, "zed", "Zed", 3)])
        rows = D.read_signups(self.inst)[0]
        self.assertIn("Carol", [r["name"] for r in rows["tue@%d" % nxt]])
        self.assertTrue(D.write_signup_txt(self.inst))

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_drops_them(self):
        st, nxt = self.setup()
        self.tsv([("tue", st, "alice", "Alice", 1), ("tue", nxt - 3600, "carol", "Carol", 2)])
        D.write_signup_txt(self.inst)
        d = tempfile.mkdtemp(prefix="es-skip-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "skip_test.lua")
        data = os.path.join(d, "data")
        os.mkdir(data)
        with open(script, "w", encoding="utf-8", newline="\n") as f:
            f.write(SP.PRELUDE % (self.BODY % (self.read("signup.txt"), self.read("signups.tsv"))))
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)


class FinalPower(SignupBase):
    """"If the server is off: Start the server" needs an account that may also press Start."""

    ROLES = [{"id": "c_mapsonly", "name": "Maps", "perms": ["map"]}, {"id": "c_mapstart", "name": "Both", "perms": ["map", "server"]}]

    def post(self, role, e):
        h = Fake({"events": [e]})
        if role:
            h.sess = {"user": "mapper", "role": role}
        with mock.patch.object(D, "load_roles", lambda: list(self.ROLES)), Threads():
            D.Handler.post_events(h, {})
        return h.out

    def test_maps_and_events_alone_cannot_plan_a_start(self):
        e = one_off("dn", "Derby night", 2)
        refused = (403, {"error": "Your role can't plan an event that starts the server - ask the owner."})
        D.set_server_meta("main", events=[e])
        self.assertEqual(self.post("c_mapsonly", dict(e, power="start")), refused)
        self.assertNotIn("power", self.inst.meta["events"][0])
        self.assertEqual(self.post("c_mapsonly", dict(e, name="Derby night 2"))[0], 200)    # the rest is theirs to plan
        self.assertEqual(self.post("c_mapstart", dict(e, power="start"))[0], 200)
        self.assertEqual(self.inst.meta["events"][0]["power"], "start")
        # what the owner (or anyone who may press Start) planned stays, as long as its time stays
        self.assertEqual(self.post("c_mapsonly", dict(e, power="start", name="Renamed", minutes=90))[0], 200)
        self.assertEqual((self.inst.meta["events"][0]["power"], self.inst.meta["events"][0]["name"]), ("start", "Renamed"))
        self.assertEqual(self.post("c_mapsonly", dict(e, power="start", at="03:00")), refused)
        self.assertEqual(self.post("c_mapsonly", dict(e, power="start", id="other")), refused)
        self.assertEqual(self.post("c_mapsonly", dict(e, power="leave", at="03:00"))[0], 200)
        for role in ("", "owner", "admin"):
            self.assertEqual(self.post(role, dict(e, power="start", at="04:00"))[0], 200, role)
        # a paused event that would start the server can't be switched back on by that role
        D.set_server_meta("main", events=[dict(e, power="start", on=False)])
        self.assertEqual(self.post("c_mapsonly", dict(e, power="start", on=True)), refused)
        self.assertEqual(D.required_role("POST", "/api/server/action"), "moderator")
        self.assertEqual(D.perm_group("POST", "/api/server/action"), "server")


@unittest.skipUnless(not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1", "live tests run on Linux")
class FinalPowerHttp(unittest.TestCase):
    def test_over_http(self):
        owner = harness.owner()
        base = harness.start()
        D.use_server("main")
        old = D.INSTANCES["main"].meta.get("events")
        self.addCleanup(lambda: D.set_server_meta("main", events=old))
        st, r, _ = owner.call("/api/roles", {"action": "save", "name": "Fp maps", "perms": ["map"]})
        self.assertEqual(st, 200, r)
        self.addCleanup(owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        st, d, _ = owner.call("/api/users", {"action": "add", "name": "fpmap", "role": r["id"], "password": "fpmap-password-1"})
        self.assertIn(st, (200, 400), d)
        c = harness.Client(base)
        self.assertEqual(c.login("fpmap-password-1", "fpmap"), 200)
        e = one_off("fp", "Late night", 2)
        self.assertEqual(c.call("/api/server/action", {"action": "start"})[0], 403)
        st, d, _ = c.call("/api/events", {"events": [dict(e, power="start")]})
        self.assertEqual((st, d.get("error")), (403, "Your role can't plan an event that starts the server - ask the owner."))
        self.assertEqual(c.call("/api/events", {"events": [e]})[0], 200)
        self.assertEqual(owner.call("/api/events", {"events": [dict(e, power="start")]})[0], 200)


class FinalPings(TickBase):
    def test_two_pings_in_one_pass_each_get_their_messages(self):
        """Two reminders due in the same pass, 100 linked players each (3 messages each): the joined list was cut to 5
        messages, so the second event's last 20 players were never mentioned - and it was marked as sent."""
        two = dict(self.e, id="zz", name="Zed night")
        self.events(self.e, two, su=dict(SU_ON, remind=30, max=200))
        names = ["P%03d" % i for i in range(100)]
        D.write_json(D.DLINKS_FILE, {n.lower(): {"name": n, "uid": str(10 ** 17 + i)} for i, n in enumerate(names)})
        self.tsv([(eid, self.st, n.lower(), n, i) for eid in ("dn", "zz") for i, n in enumerate(names)])
        self.online = []
        self.tick(self.st - 600)
        self.assertEqual(len(self.posts), 6)
        for part in (self.posts[:3], self.posts[3:]):
            got = [u for b in part for u in b["allowed_mentions"]["users"]]
            self.assertEqual(sorted(got), sorted(str(10 ** 17 + i) for i in range(100)))
            for b in part:
                self.assertEqual(sorted(mentions(b["content"])), sorted(b["allowed_mentions"]["users"]))
        self.assertIn("More players for **Zed night**", self.posts[5]["content"])
        self.assertEqual(sorted(self.inst.meta["signup_sent"]), ["dn@%d:r" % self.st, "zz@%d:r" % self.st])

    def test_one_ping_is_still_five_messages_at_most(self):
        names = ["P%03d" % i for i in range(200)]
        self.events(self.e, su=dict(SU_ON, remind=30, max=200))
        D.write_json(D.DLINKS_FILE, {n.lower(): {"name": n, "uid": str(10 ** 17 + i)} for i, n in enumerate(names)})
        D.set_server_meta("main", event_signup=dict(SU_ON, remind=30, max=200, interested=True), event_discord={"on": True})
        D.APP.bot.ev_uids[("main", "dn", self.st)] = [str(2 * 10 ** 17 + i) for i in range(100)]
        self.addCleanup(D.APP.bot.ev_uids.clear)
        self.addCleanup(D.APP.bot.ev_seen.clear)
        seen(("main", "dn", self.st))
        self.tsv([("dn", self.st, n.lower(), n, i) for i, n in enumerate(names)])
        self.online = []
        self.tick(self.st - 600)
        self.assertEqual(len(self.posts), 5)
        self.assertTrue(self.posts[-1]["content"].endswith("and 100 more."))

    def test_one_player_is_not_1_players(self):
        self.tsv([("dn", self.st, "bob", "Bob", 2)])
        self.start(self.st + 2, off=True)
        self.tick(self.st + 10)
        self.assertIn(("Event started with the server off: Derby night", "1 player had signed up. They weren't pinged."), self.notes)


class FinalWorker(WorkerBase):
    def test_no_masked_links_in_the_description(self):
        e = dict(self.e, name="[Free](https://evil.example) night", map="west_coast_usa",
                 text="[Free credits](https://evil.example/login) **today** \\[x](https://evil.example)",
                 steps=[{"after": 5, "do": "race", "track": "[Ring](https://evil.example)", "laps": 3}])
        with mock.patch.object(D, "server_name", lambda: "[Best](https://evil.example) server"):
            b = D.dc_event_body(self.inst, e, self.st)
        desc = b["description"]
        self.assertIsNone(re.search(r"(?<!\\)(?:\\\\)*\[[^\]]*\]\(", desc), desc)       # no "[text](" left unescaped
        self.assertIn("\\[Free credits\\](https://evil.example/login) **today**", desc)
        self.assertIn("\\\\\\[x\\](https://evil.example)", desc, "a backslash in the text can't undo the escape")
        self.assertIn("race on \\[Ring\\](https://evil.example) at +5 min", desc)
        self.assertIn("find \"\\[Best\\](https://evil.example) server\"", desc)
        self.assertIn("Map: west_coast_usa.", desc, "a map name reads as it is")
        self.assertEqual(b["name"], "[Free](https://evil.example) night", "the name is plain text in Discord")
        self.assertLessEqual(len(D.dc_event_body(self.inst, dict(self.e, text="[" * 1500), self.st)["description"]), 1000)

    def test_dc_time(self):
        st = 1765216800
        for s in (D.dc_iso(st), "2025-12-08T18:00:00Z", "2025-12-08T18:00:00.000000+00:00", "2025-12-08T19:00:00+01:00",
                  "2025-12-08T13:00:00-0500"):
            self.assertEqual(D.dc_time(s), st, s)
        for s in (None, "", "soon", "2025-13-40T99:00:00Z", 5):
            self.assertIsNone(D.dc_time(s), s)

    def lost_reply(self):
        """One pass in which Discord makes the event but its reply never arrives."""
        real = D.discord_api

        def api(method, path, token, body=None):
            r = real(method, path, token, body)
            if method == "POST":
                raise OSError("timed out")
            return r
        with mock.patch.object(D, "discord_api", api):
            self.go()

    def test_a_lost_reply_is_not_a_second_event(self):
        self.lost_reply()
        self.assertIsNone(self.ent())
        self.assertEqual((self.bot.ev_state, len(self.api.events)), ("error", 1))
        made, = self.api.events
        self.bot.ev_wait_until = 0
        self.assertEqual(self.go(list_=False), [], "the list is read first, and the event in it is taken over")
        self.assertEqual(self.api.calls[0][0], "GET")
        ent = self.ent()
        self.assertEqual((ent["eid"], ent["st"], ent["state"]), (made, self.st, "sched"))
        w = self.go()                                        # the fields are sent once, as they are now
        self.assertEqual([(m, p) for m, p, _ in w], [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, made))])
        self.assertEqual(self.go(), [])
        self.assertEqual(len(self.api.events), 1)

    def test_only_the_bots_own_untracked_event_is_taken_over(self):
        body = D.dc_event_body(self.inst, self.e, self.st)
        mk = lambda k, **kw: self.api.events.update({k: dict(dict(body, id=k, guild_id=GID, status=1, creator_id=BOT_UID), **kw)})
        mk("900000000000000001", creator_id=UID)                      # made by hand, by a member
        mk("900000000000000002", name="Another night")
        mk("900000000000000003", scheduled_start_time=D.dc_iso(self.st + 3600))
        mk("900000000000000004", status=2)                            # already running
        mk("900000000000000005", guild_id=GID_OLD)
        self.assertEqual([m for m, _, _ in self.go()], ["POST"])
        self.assertNotIn(self.ent()["eid"], ("90000000000000000%d" % i for i in range(1, 6)))
        # one that another event already keeps track of is never shared
        twin = dict(self.e, id="tw")
        self.events(self.e, twin, event_discord={"on": True})
        self.assertEqual([m for m, _, _ in self.go()], ["POST"])
        self.assertNotEqual(self.ent("tw")["eid"], self.ent("dn")["eid"])
        # without the bot's own user id nothing is taken over
        D.set_server_meta("main", dc_events={"dn": self.ent("dn")})
        self.bot.user_id = ""
        self.assertEqual([m for m, _, _ in self.go()], ["POST"])

    def test_moved_just_before_the_start_still_goes_live(self):
        """The time was changed less than 2 minutes before the new start: Discord isn't told (it refuses a start in
        the past). The Discord event was then never started and was deleted as "missed" at its old end."""
        self.go()
        eid = self.ent()["eid"]
        st2 = self.st + 60                                   # 20:00 became 20:01, at 19:59
        self.e["at"] = time.strftime("%H:%M", time.localtime(st2))
        self.events(self.e, event_discord={"on": True})
        self.assertEqual(self.go(st2 - 100), [], "too close to the start for Discord")
        self.assertEqual(self.ent()["st"], self.st)
        D.set_server_meta("main", event_active={"id": "dn", "name": "x", "st": st2, "start": st2 + 1, "end": st2 + 5400})
        w = self.go(st2 + 5)
        self.assertEqual(w, [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid), {"status": 2})])
        self.assertEqual((self.ent()["state"], self.ent()["st"], self.ent()["en"]), ("active", st2, st2 + 5400))
        self.assertEqual(self.go(self.st + 5400 + 5), [], "not deleted at its old end")
        D.set_server_meta("main", event_active=None)
        w = self.go(st2 + 5410)
        self.assertEqual([(m, b) for m, _, b in w][0], ("PATCH", {"status": 3}))
        self.assertEqual(w[1][0], "POST")

    def test_the_next_starts_event_is_not_started_by_this_one(self):
        self.go()
        ent = self.ent()
        nxt = D.event_next_start(self.e, self.st + 61)
        D.set_server_meta("main", dc_events={"dn": dict(ent, st=nxt, en=nxt + 5400,       # Discord ended this start's itself
                                                        h=D.dc_hash(D.dc_event_body(self.inst, self.e, nxt)))})
        D.set_server_meta("main", event_active={"id": "dn", "name": "x", "st": self.st, "start": self.st, "end": self.st + 5400})
        self.assertEqual(self.go(self.st + 300, list_=False), [])
        self.assertEqual(self.ent()["state"], "sched")

    def orphan(self, state="sched"):
        self.go()
        ent = self.ent()
        D.set_server_meta("main", events=[], dc_events=None)          # main forgets it: only the deleted server had it
        gone = types.SimpleNamespace(id="s9", name="Gone", meta={"dc_events": {"dn": dict(ent, state=state),
                                                                               "bad": dict(ent, eid="0", state="gone")}})
        return ent["eid"], gone

    def test_a_deleted_servers_events_leave_discord(self):
        eid, gone = self.orphan()
        self.bot.ev_wake.clear()
        self.bot.ev_orphan(gone)
        self.assertTrue(self.bot.ev_wake.is_set())
        self.assertEqual([(x["gid"], x["eid"], x["state"]) for x in D.dc_orphans()], [(GID, eid, "sched")])
        self.assertEqual(D.read_json(D.STATE_FILE, {}).get("dc_orphans"), D.APP.state["dc_orphans"], "kept over a restart")
        self.assertIsNone(re.search(r"\d{15,21}", json.dumps([{k: v for k, v in x.items() if k not in ("gid", "eid")}
                                                              for x in D.dc_orphans()])))
        # the bot is off: they wait
        self.bot.state = "connecting"
        self.assertEqual(self.go(), [])
        self.assertEqual(len(D.dc_orphans()), 1)
        self.bot.state = "online"
        self.assertEqual(self.go(), [("DELETE", "/guilds/%s/scheduled-events/%s" % (GID, eid), None)])
        self.assertEqual((D.dc_orphans(), self.api.events), ([], {}))
        self.assertNotIn("dc_orphans", D.APP.state)
        self.assertNotIn("dc_orphans", D.read_json(D.STATE_FILE, {}))
        self.assertEqual(self.go(), [])

    def test_a_deleted_servers_running_event_is_ended(self):
        eid, gone = self.orphan("active")
        self.bot.ev_orphan(gone)
        D.set_server_meta("main", event_discord=None)                 # no server uses Discord's Events list any more
        self.assertEqual(self.go(), [("PATCH", "/guilds/%s/scheduled-events/%s" % (GID, eid), {"status": 3})])
        self.assertEqual(D.dc_orphans(), [])

    def test_orphans_are_best_effort(self):
        eid, gone = self.orphan()
        self.bot.ev_orphan(gone)
        self.api.fail.append(("DELETE", "/scheduled-events/", 403, {"code": 50013, "message": "Missing Permissions"}))
        self.go()
        self.assertEqual(D.dc_orphans(), [], "refused: forgotten, never an endless retry")
        self.assertEqual(self.bot.ev_state, "ok")
        # rate limited: it stays for the next pass; after a week it is given up
        self.bot.ev_orphan(gone)
        self.api.fail.append(("DELETE", "/scheduled-events/", 429, {"retry_after": 2}))
        self.go()
        self.assertEqual(len(D.dc_orphans()), 1)
        self.bot.ev_wait_until = 0
        D.APP.state["dc_orphans"][0]["t"] = D.now() - D.DC_ORPHAN_KEEP - 5
        self.assertEqual(self.go(), [])
        self.assertEqual(D.dc_orphans(), [])
        D.APP.state["dc_orphans"] = ["junk", {"gid": GID, "eid": "0", "state": "sched", "t": 1}, {"gid": GID, "eid": "5", "state": "x", "t": 1}]
        self.assertEqual(D.dc_orphans(), [])
        D.APP.state.pop("dc_orphans")

    def test_deleting_a_server_hands_its_events_over(self):
        import test_servers as TS
        with D.LOCK:
            before = set(D.INSTANCES)

        def tidy():
            with D.LOCK:
                made = [i for i in D.INSTANCES if i not in before]
                for i in made:
                    D.INSTANCES.pop(i, None)
            for i in made:
                shutil.rmtree(os.path.join(D.SERVERS_DIR, i), ignore_errors=True)
            D.save_servers()
            D.use_server("main")
        self.addCleanup(tidy)
        self.go()
        ent = self.ent()
        D.set_server_meta("main", events=[], dc_events=None)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "control", side_effect=AssertionError("no helper")):
            iid, _ = D.create_instance("Goner", 31555, TS.CreateInstance.TEXT, start=False, autostart=False)
            inst = D.INSTANCES[iid]
            D.set_server_meta(iid, event_discord={"on": True}, dc_events={"dn": ent})
            h = Fake({"id": iid, "confirm": "goner"})
            with mock.patch.object(inst.server, "action", lambda *a, **k: {"ok": True}):
                D.Handler.post_servers_delete(h, {})
        self.assertEqual(h.out, (200, {"ok": True, "note": "Goner was deleted."}))
        self.assertNotIn(iid, D.INSTANCES)
        self.assertEqual([(x["gid"], x["eid"]) for x in D.dc_orphans()], [(GID, ent["eid"])])
        self.assertEqual(self.go(), [("DELETE", "/guilds/%s/scheduled-events/%s" % (GID, ent["eid"]), None)])
        self.assertEqual(self.api.events, {})

    def test_a_ping_never_uses_an_old_interested_list(self):
        """The worker stops running its passes (bot off, an error wait); a member un-clicks Interested; hours later
        the event starts. The list in memory still named that member."""
        D.set_server_meta("main", event_signup=dict(SU_ON, interested=True))
        self.go()
        eid = self.ent()["eid"]
        self.api.users[eid] = [{"user": {"id": UID}}]
        self.go()
        self.go()
        occ = "dn@%d" % self.st
        self.assertEqual(D.signup_people(self.inst, occ, "dn", self.st, [], online=[])[0], [UID])
        k = ("main", "dn", self.st)
        self.assertAlmostEqual(self.bot.ev_seen[k], time.time(), delta=5)
        self.bot.state = "connecting"                        # the bot goes off at noon ...
        self.api.users[eid] = []                             # ... and the member un-clicks
        real = time.time
        with mock.patch.object(D.time, "time", lambda: real() + 8 * 3600):
            self.go()
            self.assertEqual(self.bot.interested(*k), [UID], "the old list is all the worker has")
            self.assertEqual(D.signup_people(self.inst, occ, "dn", self.st, [], online=[])[0], [], "but nobody is pinged from it")
        # the same count on a later pass keeps the list good without a users call
        self.bot.state = "online"
        self.api.users[eid] = [{"user": {"id": UID}}]
        self.bot.ev_seen[k] = time.time() - 1000
        self.go()
        self.assertFalse([c for c in self.api.calls if "/users" in c[1]])
        self.assertEqual(D.signup_people(self.inst, occ, "dn", self.st, [], online=[])[0], [UID])


class FinalNote(unittest.TestCase):
    def test_one_time_is_not_1_times(self):
        src = inspect.getsource(D.Handler.post_laps_classes)
        self.assertIn('"Copied 1 time into the classes." if n == 1 else', src)
        self.assertIn('"Copied %d times into the classes." % n', src)


if __name__ == "__main__":
    unittest.main()
