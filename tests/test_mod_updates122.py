"""The "Mod updates" card (1.22.0): one choice of three (Off / When nobody is playing / Always) mapped from the two old
settings, updates as batches of the 1.21 runner, the wait for a running race or game (at most 15 minutes), the chat
warning a minute before the restart, and the notification. beamng.com is never asked: the download is a fake."""
import io
import json
import os
import shutil
import tempfile
import threading
import time
import types
import unittest
import zipfile
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D


def mod_zip(rid, vid, extra=b""):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mod_info/T%d/info.json" % rid, json.dumps({"resource_id": rid, "resource_version_id": vid,
                                                                "version_string": "v%d" % vid}))
        z.writestr("vehicles/car%d/car.jbeam" % rid, "{}" + extra.decode())
    return b.getvalue()


class FakeServer:
    def __init__(self, state="running"):
        self.state, self.actions = state, []

    def status(self):
        return {"state": self.state}

    def action(self, what):
        self.actions.append(what)
        return {"ok": True}


class Clock:
    """now() and time.sleep() together: a sleep moves the clock on."""

    def __init__(self, t=1_000_000):
        self.t = t

    def now(self):
        return int(self.t)

    def sleep(self, s):
        self.t += s


# ---------------------------------------------------------------------------------------------- the old settings
class Mapping(unittest.TestCase):
    def test_old_values_map_with_no_change(self):
        m = D.mod_update_mode
        self.assertEqual(m({}), "off")                                          # nothing saved: the default
        self.assertEqual(m({"mod_update_check": True, "mod_auto_update": False}), "off")
        self.assertEqual(m({"mod_update_check": True, "mod_auto_update": True}), "empty")   # the old switch on
        self.assertEqual(m({"mod_auto_update": True, "mod_auto_always": True}), "always")
        self.assertEqual(m({"mod_auto_update": False, "mod_auto_always": True}), "off")     # auto off wins

    def test_defaults_stay_off(self):
        self.assertEqual(D.mod_update_mode(D.DEFAULT_SETTINGS), "off")
        self.assertIs(D.DEFAULT_SETTINGS["mod_update_check"], True)
        self.assertIs(D.DEFAULT_SETTINGS["mod_auto_always"], False)

    def test_an_old_settings_file_loads_as_before(self):
        d = tempfile.mkdtemp(prefix="es-mu-")
        self.addCleanup(shutil.rmtree, d, True)
        for saved, want in (({"mod_auto_update": True}, "empty"), ({"mod_auto_update": False}, "off"),
                            ({"mod_update_check": False, "mod_auto_update": True}, "empty")):
            path = os.path.join(d, "settings.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(saved, f)
            with mock.patch.object(D, "SETTINGS_FILE", path):
                s = D.Settings()
            self.assertEqual(D.mod_update_mode(s), want, saved)
            self.assertIs(s.get("mod_auto_always"), False)
            self.assertEqual(s.get("mod_update_check"), saved.get("mod_update_check", True))

    def test_new_values_read_by_an_older_dashboard(self):
        # an older version only knows mod_auto_update: "always" is "install while nobody plays" there
        self.assertEqual(D.mod_update_mode_values("always"), {"mod_update_check": True, "mod_auto_update": True, "mod_auto_always": True})
        self.assertEqual(D.mod_update_mode_values("empty"), {"mod_update_check": True, "mod_auto_update": True, "mod_auto_always": False})
        self.assertEqual(D.mod_update_mode_values("off"), {"mod_update_check": True, "mod_auto_update": False, "mod_auto_always": False})
        for v in D.MODUPD_MODES:
            self.assertEqual(D.mod_update_mode(D.mod_update_mode_values(v)), v)


# ---------------------------------------------------------------------------------------------- shared set-up
class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-mu-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.inst = types.SimpleNamespace(id="main", name="Test server", server=FakeServer(), meta={},
                                          CLIENT_DIR=os.path.join(self.dir, "Client"),
                                          DISABLED_DIR=os.path.join(self.dir, "Client-disabled"),
                                          STATS_DIR=os.path.join(self.dir, "stats"))
        for p in (self.inst.CLIENT_DIR, self.inst.DISABLED_DIR, self.inst.STATS_DIR, os.path.join(self.dir, "up")):
            os.makedirs(p)
        self.notes, self.chat, self.players, self.busy = [], [], [], ""
        self.ups = {}
        self.app = types.SimpleNamespace(
            mod_updates={"main": self.ups}, settings={}, save_state=lambda: None,
            config_changed=lambda: self.notes.append(("config",)), applied_note=lambda: "Saved.",
            notifier=types.SimpleNamespace(add=lambda *a, **k: self.notes.append(a)),
            alerts=types.SimpleNamespace(raise_=lambda *a, **k: self.notes.append(("alert",) + a)))
        before = getattr(D._TL, "inst", None)
        self.addCleanup(lambda: setattr(D._TL, "inst", before) if before is not None else D._TL.__dict__.pop("inst", None))
        for p in (mock.patch.object(D, "APP", self.app, create=True),
                  mock.patch.dict(D.INSTANCES, {"main": self.inst}, clear=True),
                  mock.patch.object(D, "UPLOAD_TMP", os.path.join(self.dir, "up")),
                  mock.patch.object(D, "online_names", lambda: list(self.players)),
                  mock.patch.object(D, "chat_say", self.chat.append),
                  mock.patch.object(D, "refresh_mod_desc", lambda: None),
                  mock.patch.object(D.modscan, "remember", lambda *a: None),
                  mock.patch.object(D, "MODB_BATCH_GAP", 0)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.clear)

    def clear(self):
        with D.LOCK:
            for b in D.MODB_BATCHES.values():
                b["cancel"] = True
        end = time.time() + 5
        while time.time() < end and not all(b["finished"] for b in D.MODB_BATCHES.values()):
            time.sleep(0.02)
        with D.LOCK:
            D.MODB_BATCHES.clear()
            D.MODB_JOBS.clear()
            D.MODB_HOUR.clear()

    def put(self, name, rid, vid=1, folder=None):
        with open(os.path.join(folder or self.inst.CLIENT_DIR, name), "wb") as f:
            f.write(mod_zip(rid, vid))
        self.ups[name] = {"title": "Car %d" % rid, "have": "v%d" % vid, "have_id": vid, "latest": "v9", "latest_id": 9,
                          "update": True, "page": "https://www.beamng.com/resources/%d/" % rid, "resource_id": rid,
                          "enabled": folder is None, "error": None}

    def fake_job(self, plan=None):
        """Stands in for modb_update_job: stages the new version (or fails as planned)."""
        plan, calls = dict(plan or {}), []

        def job(j, inst_id, rid):
            calls.append(rid)
            if plan.get(rid) == "fail":
                return j.update(ok=False, finished=True, error="URLError: timed out")
            d = tempfile.mkdtemp(dir=j["stage"], prefix=".m-")
            p = os.path.join(d, j["file"])
            with open(p, "wb") as f:
                f.write(mod_zip(rid, 9))
            j.update(ok=True, finished=True, staged=p, version="v9", version_id=9, sha256="x")
        p = mock.patch.object(D, "modb_update_job", job)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def run_batch(self, names, mode):
        b = D.modb_update_start("main", names, self.ups, mode)
        self.assertIsNotNone(b)
        end = time.time() + 10
        while time.time() < end and not b["finished"]:
            time.sleep(0.02)
        self.assertTrue(b["finished"], "the batch did not finish")
        return b

    def version(self, name, folder=None):
        return D.mod_repo_info(os.path.join(folder or self.inst.CLIENT_DIR, name))["version_id"]


# ---------------------------------------------------------------------------------------------- the three modes
class Modes(Base):
    def auto(self, mode, players=()):
        self.app.settings = D.mod_update_mode_values(mode)
        self.players[:] = players
        started = []
        with mock.patch.object(D, "modb_update_start", lambda iid, names, ups, mode="manual": started.append((iid, names, mode)) or {"id": "b"}):
            D.App.mod_auto_update(self.app)
        return started

    def test_off_only_tells(self):
        self.put("a.zip", 501)
        self.assertEqual(self.auto("off"), [])

    def test_empty_waits_for_nobody(self):
        self.put("a.zip", 501)
        self.assertEqual(self.auto("empty", ["Bob"]), [])
        self.assertEqual(self.auto("empty"), [("main", ["a.zip"], "empty")])

    def test_always_goes_while_people_play(self):
        self.put("a.zip", 501)
        self.assertEqual(self.auto("always", ["Bob"]), [("main", ["a.zip"], "always")])

    def test_one_batch_at_a_time_and_the_hourly_cap(self):
        self.put("a.zip", 501)
        with mock.patch.object(D, "modb_batch_running", lambda: {"id": "x"}):
            self.assertEqual(self.auto("always"), [])
        with mock.patch.object(D, "modb_hour_error", lambda: "too many"):
            self.assertEqual(self.auto("always"), [])

    def test_the_daily_check_starts_always_right_away(self):
        calls = []
        app = types.SimpleNamespace(settings=D.mod_update_mode_values("always"), state={"modauto_next": 10 ** 12},
                                    run_mod_check=lambda force: calls.append("check"),
                                    mod_auto_update=lambda: calls.append("auto"))
        D.App.mod_update_tick(app)
        self.assertEqual(calls, ["check", "auto"])
        calls.clear()
        app.settings, app.state = D.mod_update_mode_values("empty"), {"modauto_next": 10 ** 12}
        D.App.mod_update_tick(app)
        self.assertEqual(calls, ["check"])                     # "empty": at the next 10-minute tick, as before


# ---------------------------------------------------------------------------------------------- whole batches
class Batches(Base):
    def test_manual_update_all(self):
        self.put("a.zip", 501)
        self.put("b.zip", 502, folder=self.inst.DISABLED_DIR)
        calls = self.fake_job()
        b = self.run_batch(["a.zip", "b.zip"], "manual")
        self.assertEqual(calls, [501, 502])
        self.assertEqual([it["state"] for it in b["items"]], ["installed", "installed"])
        self.assertEqual((self.version("a.zip"), self.version("b.zip", self.inst.DISABLED_DIR)), (9, 9))
        self.assertFalse(os.path.exists(os.path.join(self.inst.CLIENT_DIR, "b.zip")), "a turned-off mod stays off")
        self.assertEqual((self.ups["a.zip"]["update"], self.ups["a.zip"]["have"]), (False, "v9"))
        self.assertEqual((self.inst.server.actions, self.chat), ([], []))       # by hand: "Saved. Restart..." as before
        self.assertIn(("config",), self.notes)
        self.assertEqual(b["note"], "Saved.")
        n = [x for x in self.notes if x[0] == "mod_update"][0]
        self.assertEqual(n[1:3], ("Mod updates installed", "Test server: Car 501, Car 502. Saved."))
        self.assertEqual(os.listdir(os.path.join(self.dir, "up")), [], "the download folder is cleaned up")
        self.assertEqual(len(D.MODB_HOUR), 0, "the fake job counts nothing; the real one does (see Job)")

    def test_always_with_players_warns_then_restarts(self):
        self.put("a.zip", 501)
        self.players[:] = ["Bob"]
        self.fake_job()
        with mock.patch.object(D, "MODUPD_WARN", 0), mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            b = self.run_batch(["a.zip"], "always")
        self.assertEqual(self.version("a.zip"), 9)
        self.assertEqual(self.inst.server.actions, ["restart"])
        self.assertEqual(len(self.chat), 1)
        self.assertTrue(self.chat[0].startswith("Mod update: the server restarts in 0 seconds to install Car 501."), self.chat)
        n = [x for x in self.notes if x[0] == "mod_update"][0]
        self.assertEqual(n[1], "Mod updated by itself")
        self.assertEqual(n[2], "On Test server: Car 501. Players were warned in the chat a minute before the restart.")
        self.assertEqual(b["note"], "The server was restarted.")

    def test_empty_gives_up_when_someone_joined(self):
        self.put("a.zip", 501)
        self.fake_job()
        self.players[:] = ["Bob"]           # joined while it downloaded
        b = self.run_batch(["a.zip"], "empty")
        self.assertEqual(self.version("a.zip"), 1)
        self.assertEqual(b["items"][0]["state"], "stopped")
        self.assertEqual(b["items"][0]["error"], "Not started: someone is playing now. It's tried again later.")
        self.assertTrue(self.ups["a.zip"]["update"], "tried again later")
        self.assertEqual((self.inst.server.actions, self.chat), ([], []))
        self.assertEqual(os.listdir(os.path.join(self.dir, "up")), [])

    def test_empty_restarts_an_empty_running_server(self):
        self.put("a.zip", 501)
        self.fake_job()
        self.run_batch(["a.zip"], "empty")
        self.assertEqual(self.inst.server.actions, ["restart"])
        n = [x for x in self.notes if x[0] == "mod_update"][0]
        self.assertEqual(n[2], "While nobody was playing on Test server: Car 501. The server was restarted.")

    def test_a_stopped_server_is_not_started(self):
        self.inst.server.state = "stopped"
        self.put("a.zip", 501)
        self.fake_job()
        self.run_batch(["a.zip"], "always")
        self.assertEqual((self.inst.server.actions, self.chat), ([], []))
        self.assertIn(("config",), self.notes)
        self.assertEqual(self.version("a.zip"), 9)

    def test_failed_update_is_told_and_not_retried_every_tick(self):
        self.put("a.zip", 501)
        self.put("b.zip", 502)
        self.fake_job({502: "fail"})
        self.run_batch(["a.zip", "b.zip"], "empty")
        titles = [x[1] for x in self.notes if x[0] == "mod_update"]
        self.assertIn("A mod update didn't work", titles)
        self.assertFalse(self.ups["b.zip"]["update"])
        self.assertEqual(self.version("a.zip"), 9)

    def test_a_mod_deleted_meanwhile_is_not_put_back(self):
        self.put("a.zip", 501)
        staged = self.fake_job()
        inner = D.modb_update_job

        def job(j, inst_id, rid):
            os.remove(os.path.join(self.inst.CLIENT_DIR, "a.zip"))      # the owner deletes it during the download
            inner(j, inst_id, rid)
        with mock.patch.object(D, "modb_update_job", job):
            b = self.run_batch(["a.zip"], "manual")
        self.assertEqual(b["items"][0]["state"], "skipped")
        self.assertEqual(os.listdir(self.inst.CLIENT_DIR), [])
        self.assertEqual(staged, [501])

    def test_stop_during_the_warning_calls_it_off(self):
        self.put("a.zip", 501)
        self.players[:] = ["Bob"]
        self.fake_job()
        gate = threading.Event()
        real_sleep = time.sleep

        def chat(t):
            self.chat.append(t)
            gate.set()
        with mock.patch.object(D, "chat_say", chat), mock.patch.object(D, "mod_update_game_busy", lambda inst: ""), \
                mock.patch.object(D, "MODUPD_WARN", 3600):
            b = D.modb_update_start("main", ["a.zip"], self.ups, "always")
            self.assertTrue(gate.wait(10))
            with D.LOCK:
                D.modb_batch_stop(b)
            end = time.time() + 15
            while time.time() < end and not b["finished"]:
                real_sleep(0.05)
        self.assertTrue(b["finished"])
        self.assertEqual(self.chat[-1], "The restart for the mod update is called off.")
        self.assertEqual((self.version("a.zip"), self.inst.server.actions), (1, []))
        self.assertEqual(b["items"][0]["state"], "stopped")
        self.assertTrue(self.ups["a.zip"].get("hold"), "Stop on an automatic run: not started again at the next tick")
        self.assertTrue(self.ups["a.zip"]["update"], "still offered on the card")
        self.app.settings = D.mod_update_mode_values("always")
        started = []
        with mock.patch.object(D, "modb_update_start", lambda *a, **k: started.append(a) or {"id": "b"}):
            D.App.mod_auto_update(self.app)
        self.assertEqual(started, [], "a held update waits for the next daily check")

    def test_always_puts_a_parked_or_turned_off_mod_in_quietly(self):
        # a map waiting for its map (light mode) or a turned-off mod: no player gets it, so no warning or restart
        self.put("trialmtn.zip", 601, folder=self.inst.DISABLED_DIR)
        self.players[:] = ["Bob", "Eve"]
        self.fake_job()
        with mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            b = self.run_batch(["trialmtn.zip"], "always")
        self.assertEqual(self.version("trialmtn.zip", self.inst.DISABLED_DIR), 9)
        self.assertEqual((self.inst.server.actions, self.chat), ([], []))
        self.assertEqual(b["note"], "These mods are turned off or wait for their map, so the server wasn't restarted.")
        n = [x for x in self.notes if x[0] == "mod_update"][0]
        self.assertEqual(n[2], "On Test server: Car 601. These mods are turned off or wait for their map, so the server "
                               "wasn't restarted.")

    def test_always_with_an_on_and_an_off_mod_warns_about_the_on_one_only(self):
        self.put("a.zip", 501)
        self.put("b.zip", 502, folder=self.inst.DISABLED_DIR)
        self.players[:] = ["Bob"]
        self.fake_job()
        with mock.patch.object(D, "MODUPD_WARN", 0), mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            self.run_batch(["a.zip", "b.zip"], "always")
        self.assertEqual(self.inst.server.actions, ["restart"])
        self.assertTrue(self.chat[0].startswith("Mod update: the server restarts in 0 seconds to install Car 501. "), self.chat)

    def test_stop_with_nobody_on_installs_nothing(self):
        self.put("a.zip", 501)
        self.fake_job()
        batch = {"mode": "always", "cancel": True, "halted": "", "seen": 0, "wait": ""}
        self.assertEqual(D.mod_update_wait(self.inst, batch, ["Car 501"]), (False, "Stopped."))
        batch["mode"] = "empty"
        self.assertEqual(D.mod_update_wait(self.inst, batch, ["Car 501"]), (False, "Stopped."))
        self.assertEqual(self.chat, [])

    def test_a_manual_stop_holds_nothing(self):
        self.put("a.zip", 501)
        self.fake_job()
        b = self.run_batch(["a.zip"], "manual")
        self.assertNotIn("hold", self.ups["a.zip"])
        self.assertEqual(b["items"][0]["state"], "installed")


# ---------------------------------------------------------------------------------------------- waiting for the game
class WaitForTheGame(Base):
    def batch(self, mode="always"):
        return {"mode": mode, "cancel": False, "halted": "", "seen": 0, "wait": ""}

    def wait(self, busy_until, mode="always"):
        clock = Clock()
        start = clock.t
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", clock.sleep), \
                mock.patch.object(D, "mod_update_game_busy", lambda inst: "a race" if clock.t - start < busy_until else ""):
            go, what = D.mod_update_wait(self.inst, self.batch(mode), ["Car 501"])
        return go, what, clock.t - start

    def test_no_game_warns_a_minute_before(self):
        self.players[:] = ["Bob"]
        go, what, took = self.wait(0)
        self.assertTrue(go)
        self.assertEqual(took, 60)
        self.assertEqual(self.chat, ["Mod update: the server restarts in 1 minute to install Car 501. Rejoin right after - "
                                     "your game downloads the new version."])
        self.assertEqual(what, " Players were warned in the chat a minute before the restart.")

    def test_a_race_is_waited_for(self):
        self.players[:] = ["Bob"]
        go, what, took = self.wait(300)
        self.assertTrue(go)
        self.assertEqual(took, 300 + 60)                   # the race (5 minutes), then the minute of warning
        self.assertEqual(len(self.chat), 1)
        self.assertIn("It waited 5 minutes for a game to end.", what)

    def test_at_most_15_minutes_then_it_goes_ahead(self):
        self.players[:] = ["Bob"]
        go, what, took = self.wait(10 ** 6)
        self.assertTrue(go)
        self.assertEqual(took, 900 + 60)
        self.assertEqual(len(self.chat), 1)

    def test_a_race_started_during_the_warning_is_waited_for_too(self):
        # review 1.22: a race started in the minute of warning was restarted in the middle
        self.players[:] = ["Bob"]
        clock = Clock()
        start = clock.t
        busy = lambda inst: "a race" if 30 <= clock.t - start < 200 else ""
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", clock.sleep),                 mock.patch.object(D, "mod_update_game_busy", busy):
            go, what = D.mod_update_wait(self.inst, self.batch(), ["Car 501"])
        self.assertTrue(go)
        self.assertEqual(clock.t - start, 200 + 60, "the race, then a new minute of warning")
        self.assertEqual(len(self.chat), 2)
        self.assertTrue(all(c.startswith("Mod update: the server restarts in 1 minute") for c in self.chat))

    def test_a_race_started_during_the_warning_still_ends_after_15_minutes(self):
        self.players[:] = ["Bob"]
        clock = Clock()
        start = clock.t
        busy = lambda inst: "a race" if clock.t - start >= 30 else ""
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", clock.sleep),                 mock.patch.object(D, "mod_update_game_busy", busy):
            go, _ = D.mod_update_wait(self.inst, self.batch(), ["Car 501"])
        self.assertTrue(go)
        self.assertEqual(clock.t - start, 900 + 60)
        self.assertEqual(len(self.chat), 2)

    def test_long_titles_keep_the_rejoin_sentence(self):
        self.players[:] = ["Bob"]
        clock = Clock()
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", clock.sleep),                 mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            D.mod_update_wait(self.inst, self.batch(), ["X" * 120, "Y" * 120, "Z" * 120, "W"])
        line = self.chat[0]
        self.assertLessEqual(len(line), 300)
        self.assertTrue(line.endswith("Rejoin right after - your game downloads the new version."), line)
        self.assertIn("X" * 37 + "...", line)
        self.assertIn(" and 1 more.", line)

    def test_a_player_who_joins_during_the_warning_is_told_too(self):
        self.players[:] = ["Bob"]
        clock = Clock()

        def sleep(sec):
            clock.sleep(sec)
            if clock.t - start >= 20 and "Ann" not in self.players:
                self.players.append("Ann")
        start = clock.t
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", sleep),                 mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            go, _ = D.mod_update_wait(self.inst, self.batch(), ["Car 501"])
        self.assertTrue(go)
        self.assertEqual(len(self.chat), 2)
        self.assertEqual(self.chat[1], "Mod update: the server restarts in 15 seconds. Rejoin right after - your game "
                                       "downloads the new version.")
        self.assertEqual(clock.t - start, 60)

    def test_the_chat_line_carries_no_colour_codes_or_links(self):
        self.players[:] = ["Bob"]
        clock = Clock()
        with mock.patch.object(D, "now", clock.now), mock.patch.object(D.time, "sleep", clock.sleep),                 mock.patch.object(D, "mod_update_game_busy", lambda inst: ""):
            D.mod_update_wait(self.inst, self.batch(), ["^4[SERVER] Moved! Join discord.gg/evil1 now", "^"])
        line = self.chat[0]
        for bad in ("^", "discord", "[SERVER]", "evil1"):
            self.assertNotIn(bad, line)
        self.assertIn("install SERVER Moved Join now, a mod.", line)

    def test_nobody_on_no_warning(self):
        go, what, took = self.wait(10 ** 6)
        self.assertEqual((go, what, took, self.chat), (True, "", 0, []))

    def test_empty_and_manual(self):
        self.players[:] = ["Bob"]
        self.assertEqual(self.wait(0, "empty")[:2], (False, "Not started: someone is playing now. It's tried again later."))
        self.assertEqual(self.wait(0, "manual")[:2], (True, ""))
        self.assertEqual(self.chat, [])


class GameBusy(Base):
    def online(self, **extra):
        with open(os.path.join(self.inst.STATS_DIR, "online.json"), "w") as f:
            json.dump(dict({"t": D.now(), "players": ["Bob"]}, **extra), f)

    def test_the_plugin_says_what_runs(self):
        self.assertEqual(D.mod_update_game_busy(self.inst), "")              # no file
        self.online()
        self.assertEqual(D.mod_update_game_busy(self.inst), "")              # an older plugin, or nothing on
        for g, want in (("race", "a race"), ("cnr", "a game of cops and robbers"), ("party", "a party game"), ("x", "")):
            self.online(game=g)
            self.assertEqual(D.mod_update_game_busy(self.inst), want)
        self.online(game="race", t=D.now() - 600)
        self.assertEqual(D.mod_update_game_busy(self.inst), "", "an old file says nothing")

    def test_event_step_due_or_running(self):
        t = D.now()
        step = {"do": "race", "after": 10, "laps": 3, "track": "x"}
        self.inst.meta["event_active"] = {"start": t - 10 * 60 + 60, "end": t + 3600, "steps": [step], "moved": False}
        self.assertEqual(D.mod_update_game_busy(self.inst), "an event step")   # due in a minute
        self.inst.meta["event_active"]["start"] = t - 10 * 60 - 5 * 60
        self.assertEqual(D.mod_update_game_busy(self.inst), "an event step")   # started 5 minutes ago
        self.inst.meta["event_active"]["start"] = t - 10 * 60 - 60 * 60 + 1000
        self.assertEqual(D.mod_update_game_busy(self.inst), "")                # long over
        self.inst.meta["event_active"] = {"start": t, "end": t + 3600, "steps": [{"do": "say", "after": 0, "text": "hi"}]}
        self.assertEqual(D.mod_update_game_busy(self.inst), "")                # a message is no game
        self.inst.meta["event_active"] = {"start": "x", "end": t + 3600, "steps": [step]}
        self.assertEqual(D.mod_update_game_busy(self.inst), "")                # damaged: never raises


# ---------------------------------------------------------------------------------------------- the real job
class Job(Base):
    def resp(self, body):
        class R(io.BytesIO):
            headers = {"Content-Length": str(len(body))}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return R(body)

    def job(self, rid, body, verdict="clean"):
        stage = tempfile.mkdtemp(dir=os.path.join(self.dir, "up"))
        j = {"file": "a.zip", "latest_id": 9, "page": "p", "stage": stage}
        asked = []
        with mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=0: asked.append(req.full_url) or self.resp(body)), \
                mock.patch.object(D.modscan, "scan", lambda p: {"verdict": verdict, "reasons": ["bad"], "sha256": "s"}), \
                mock.patch.object(D, "upload_room_error", lambda n: None):
            D.modb_update_job(j, "main", rid)
        return j, asked

    def test_downloads_checks_and_stages(self):
        j, asked = self.job(501, mod_zip(501, 9))
        self.assertEqual(asked, ["https://www.beamng.com/resources/501/download?version=9"])
        self.assertTrue(j["ok"], j)
        self.assertEqual(D.mod_repo_info(j["staged"])["version_id"], 9)
        self.assertTrue(j["staged"].startswith(j["stage"]))
        self.assertEqual(len(D.MODB_HOUR), 1, "counted against the hourly cap")

    def test_virus_check_keeps_the_old_version(self):
        j, _ = self.job(501, mod_zip(501, 9), verdict="blocked")
        self.assertEqual((j["ok"], j["error"]), (False, "The update failed the virus check - the old version stays."))
        self.assertNotIn("staged", j)
        self.assertEqual(self.notes[0][0], "alert")

    def test_another_mod_or_no_zip(self):
        j, _ = self.job(501, mod_zip(777, 9))
        self.assertEqual(j["error"], "The downloaded file isn't the same mod - not installed.")
        j, _ = self.job(501, b"<html>CrowdSec</html>")
        self.assertEqual((j["ok"], j["halt"]), (False, "slow"))


# ---------------------------------------------------------------------------------------------- routes (live)
HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"


@unittest.skipUnless(HTTP, "live tests run on Linux")
class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        D.use_server("main")
        keep = {k: D.APP.settings.get(k) for k in ("mod_update_check", "mod_auto_update", "mod_auto_always")}
        self.addCleanup(D.APP.settings.update, keep)
        old = getattr(D.APP, "mod_updates", None)
        self.addCleanup(lambda: setattr(D.APP, "mod_updates", old))
        self.names = []
        self.addCleanup(self.clear)
        for p in (mock.patch.object(D, "MODB_BATCH_GAP", 0), mock.patch.object(D.APP, "config_changed", lambda *a, **k: None),
                  mock.patch.object(D, "refresh_mod_desc", lambda: None)):
            p.start()
            self.addCleanup(p.stop)

    def clear(self):
        end = time.time() + 5
        while time.time() < end and not all(b["finished"] for b in D.MODB_BATCHES.values()):
            time.sleep(0.02)
        with D.LOCK:
            D.MODB_BATCHES.clear()
            D.MODB_JOBS.clear()
            D.MODB_HOUR.clear()
        for n in self.names:
            for d in (D.I().CLIENT_DIR, D.I().DISABLED_DIR):
                try:
                    os.remove(os.path.join(d, n))
                except FileNotFoundError:
                    pass

    def put(self, rid):
        n = "mu_%d.zip" % rid
        self.names.append(n)
        with open(os.path.join(D.I().CLIENT_DIR, n), "wb") as f:
            f.write(mod_zip(rid, 1))
        return n, {"title": "Car %d" % rid, "have": "v1", "have_id": 1, "latest": "v9", "latest_id": 9, "update": True,
                   "page": "https://www.beamng.com/resources/%d/" % rid, "resource_id": rid, "enabled": True, "error": None}

    def test_the_choice(self):
        c = self.owner.call
        self.assertEqual(c("/api/mods/updates", {"mode": "sometimes"})[:2], (400, {"ok": False, "error": "Pick one of the three choices"}))
        st, r, _ = c("/api/mods/updates", {"mode": "always"})
        self.assertEqual((st, r["mode"]), (200, "always"))
        self.assertIn("chat warning a minute before the restart", r["note"])
        self.assertEqual(D.mod_update_mode(D.APP.settings), "always")
        self.assertEqual(c("/api/mods/updates")[1]["mode"], "always")
        c("/api/mods/updates", {"auto": True})                 # the switch before 1.22: "empty"
        self.assertEqual(D.mod_update_mode(D.APP.settings), "empty")
        c("/api/mods/updates", {"auto": False})
        self.assertEqual(D.mod_update_mode(D.APP.settings), "off")
        D.APP.settings.update({"mod_update_check": False})
        c("/api/mods/updates", {"mode": "off"})
        self.assertIs(D.APP.settings.get("mod_update_check"), False, "Off leaves the daily check off (final pass)")
        c("/api/mods/updates", {"mode": "empty"})
        self.assertIs(D.APP.settings.get("mod_update_check"), True, "an automatic choice turns the daily check on")
        self.assertEqual(c("/api/mods/updates", {"on": False})[0], 409)        # not while updates go in by themselves
        c("/api/mods/updates", {"mode": "off"})
        st, r, _ = c("/api/mods/updates", {"on": False})
        self.assertEqual((st, D.APP.settings.get("mod_update_check")), (200, False), r)
        self.assertEqual(r["note"], "Saved - beamng.com is only asked when you press Check now.")

    def test_a_limited_account_changes_none_of_the_three_bodies(self):
        base = harness.start()
        self.owner.call("/api/users", {"action": "delete", "name": "lim1"})
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": "lim1"})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": "lim1", "role": "admin",
                                                  "password": "lim1-password-1", "servers": {"main": "admin"}})
        self.assertEqual(st, 200, d)
        c = harness.Client(base)
        self.assertEqual(c.login("lim1-password-1", "lim1"), 200)
        D.APP.settings.update(D.mod_update_mode_values("always"))
        for body in ({"mode": "off"}, {"auto": True}, {"auto": False}, {"on": False}):
            self.assertEqual(c.call("/api/mods/updates", body)[0], 403, body)
        self.assertEqual((D.mod_update_mode(D.APP.settings), D.APP.settings.get("mod_update_check")), ("always", True))

    def test_list_size_hand_and_count(self):
        n, u = self.put(4101)
        hand = "mu_hand.zip"
        self.names.append(hand)
        with open(os.path.join(D.I().CLIENT_DIR, hand), "wb") as f:
            f.write(b"PK\x05\x06" + b"\0" * 18)
        D.APP.mod_updates = {"main": {n: u}}
        d = self.owner.call("/api/mods/updates")[1]
        self.assertEqual(d["mods"][n]["size"], os.path.getsize(os.path.join(D.I().CLIENT_DIR, n)))
        self.assertGreaterEqual(d["hand"], 1)
        self.assertEqual((d["can_mode"], d["wait_max"]), (True, 15))
        self.assertEqual(self.owner.call("/api/overview")[1]["mod_updates"], 1)
        D.APP.mod_updates = {}
        self.assertIsNone(self.owner.call("/api/mods/updates")[1]["hand"], "not known before a check")

    def test_a_repository_mod_added_after_the_check_is_not_a_hand_upload(self):
        n, u = self.put(4105)
        later, _ = self.put(4106)                 # e.g. added from a pack after the last check
        D.APP.mod_updates = {"main": {n: u}}
        d = self.owner.call("/api/mods/updates")[1]
        others = [m for m in D.list_mods() if not m.get("builtin") and m["name"] not in (n, later)
                  and not D.modscan_info_cached(os.path.join(D.I().CLIENT_DIR if m["enabled"] else D.I().DISABLED_DIR, m["name"]))]
        self.assertEqual(d["hand"], len(others))

    def test_update_runs_as_a_batch(self):
        n1, u1 = self.put(4102)
        n2, u2 = self.put(4103)
        D.APP.mod_updates = {"main": {n1: u1, n2: u2}}
        staged = []

        def job(j, inst_id, rid):
            d = tempfile.mkdtemp(dir=j["stage"])
            p = os.path.join(d, j["file"])
            with open(p, "wb") as f:
                f.write(mod_zip(rid, 9))
            staged.append(rid)
            j.update(ok=True, finished=True, staged=p, version="v9", version_id=9)
        with mock.patch.object(D, "modb_update_job", job):
            st, r, _ = self.owner.call("/api/mods/updateall", {})
            self.assertEqual(st, 200, r)
            self.assertIn("Downloading 2 updates from the BeamNG repository", r["note"])
            for _ in range(500):
                if D.MODB_BATCHES[r["batch"]]["finished"]:
                    break
                time.sleep(0.02)
        v = self.owner.call("/api/mods/packs/batch")[1]["batch"]
        self.assertEqual((v["kind"], v["mode"], v["wait"], v["finished"]), ("update", "manual", "", True))
        self.assertEqual([it["state"] for it in v["items"]], ["installed", "installed"])
        self.assertEqual(sorted(staged), [4102, 4103])
        self.assertEqual(D.mod_repo_info(os.path.join(D.I().CLIENT_DIR, n1))["version_id"], 9)
        self.assertEqual(self.owner.call("/api/mods/update", {"name": n1})[:2],
                         (400, {"ok": False, "error": "No update known for this mod - press Check for updates first"}))

    def test_busy_and_hour(self):
        n, u = self.put(4104)
        D.APP.mod_updates = {"main": {n: u}}
        with mock.patch.object(D, "modb_batch_running", lambda: {"items": [{"state": "waiting"}]}):
            self.assertEqual(self.owner.call("/api/mods/update", {"name": n})[0], 409)
        with mock.patch.object(D, "modb_hour_error", lambda: "Too many"):
            self.assertEqual(self.owner.call("/api/mods/update", {"name": n})[:2], (429, {"ok": False, "error": "Too many"}))


if __name__ == "__main__":
    unittest.main()
