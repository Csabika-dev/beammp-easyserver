"""1.22.1: the tidy-up of what the 1.21.1 testing round left open (damaged champ.tsv, wrong-typed server meta,
repeated log lines, health and activity texts that couldn't be translated)."""
import io
import os
import sys
import time
import unittest
from unittest import mock

import harness
from harness import D
from test_champ import Base as ChampBase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DamagedChamp(ChampBase):
    def handler(self):
        h = D.Handler.__new__(D.Handler)
        out = []
        h.send = lambda code, body=None, **k: out.append((code, body))
        h.fail = lambda code, msg, **k: out.append((code, msg))
        return h, out

    def kept(self):
        p = self.stats("champ.damaged.tsv")
        self.addCleanup(lambda: os.path.exists(p) and os.remove(p))
        if not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return f.read()

    def write_bytes(self, data):
        with open(self.stats("champ.tsv"), "wb") as f:
            f.write(data)

    def test_damaged_is_told_apart_from_empty_and_fine(self):
        for data, damaged in ((b"", False), (b"\n\n", False), (b"#rounds\t0\n", False), (b"#rounds\t0\n#id\tabcdef1234\n", False),
                              (b"Ann\t25\t1\t1\t1\n", False), (bytes(range(256)) * 16, True),
                              ("Ann\t25\t1\t1\t1\n".encode("utf-16"), True), (b"\x00" * (D.CHAMP_FILE_MAX + 10), True)):
            self.write_bytes(data)
            self.assertEqual(D.read_champ_file()["damaged"], damaged, data[:20])

    def test_ending_over_a_damaged_file_keeps_it_aside(self):
        h, out = self.handler()
        D.Handler._champ_action(h, "champ_new", {"name": "Spring", "format": "league"})
        self.assertEqual(out[-1][0], 200)
        bad = bytes(range(256)) * 16
        self.write_bytes(bad)
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            D.Handler._champ_action(h, "champ_end", {})
        self.assertEqual(out[-1][0], 200, out[-1])
        self.assertEqual(out[-1][1]["note"], "Championship ended. The standings file couldn't be read, so it was kept as "
                                             "champ.damaged.tsv.")
        self.assertEqual(self.kept(), bad)
        self.assertEqual(self.read("champ.tsv"), "")
        self.assertIn("champ.tsv can't be read: kept as champ.damaged.tsv", err.getvalue())
        self.assertFalse(D.read_games_cfg()["champ"])

    def test_a_new_championship_over_a_damaged_file_keeps_it_aside(self):
        h, out = self.handler()
        D.Handler._champ_action(h, "champ_new", {"name": "Spring", "format": "league"})
        bad = b"\x00" * (D.CHAMP_FILE_MAX + 10)
        self.write_bytes(bad)
        with mock.patch.object(sys, "stderr", io.StringIO()):
            D.Handler._champ_action(h, "champ_new", {"name": "Summer", "format": "league"})
        self.assertEqual(out[-1][0], 200, out[-1])
        self.assertTrue(out[-1][1]["note"].startswith("The standings file couldn't be read, so it was kept as champ.damaged.tsv. "
                                                      "Summer has started"), out[-1][1]["note"])
        self.assertEqual(self.kept(), bad)

    def test_adding_a_player_over_a_damaged_file_keeps_it_aside(self):
        h, out = self.handler()
        D.Handler._champ_action(h, "champ_new", {"name": "Spring", "format": "league"})
        bad = "Ann\t25\t1\t1\t1\n".encode("utf-16")
        self.write_bytes(bad)
        with mock.patch.object(sys, "stderr", io.StringIO()):
            D.Handler._champ_action(h, "champ_add", {"name": "Bob"})
        self.assertEqual(out[-1][1]["note"], "Player added. The standings file couldn't be read, so it was kept as champ.damaged.tsv.")
        self.assertEqual(self.kept(), bad)
        self.assertEqual([r["name"] for r in D.read_champ_file()["rows"]], ["Bob"])

    def test_a_damaged_file_that_cant_be_moved_is_copied(self):
        # review: os.replace fails while another program has the file open (Windows); a copy still keeps it
        h, out = self.handler()
        D.Handler._champ_action(h, "champ_new", {"name": "Spring", "format": "league"})
        bad = bytes(range(256)) * 16
        self.write_bytes(bad)
        real = os.replace

        def replace(a, b):
            if os.path.basename(a) == "champ.tsv":
                raise PermissionError(13, "in use")
            return real(a, b)
        with mock.patch.object(D.os, "replace", replace), mock.patch.object(sys, "stderr", io.StringIO()):
            D.Handler._champ_action(h, "champ_end", {})
        self.assertIn("kept as champ.damaged.tsv", out[-1][1]["note"])
        self.assertEqual(self.kept(), bad)

    def test_a_readable_file_is_never_moved(self):
        h, out = self.handler()
        D.Handler._champ_action(h, "champ_new", {"name": "Spring", "format": "league"})
        cid = D.read_games_cfg()["champ_id"]
        self.write("champ.tsv", "#rounds\t2\n#id\t%s\nAnn\t25\t2\t1\t2\n" % cid)
        D.Handler._champ_action(h, "champ_end", {})
        self.assertEqual(out[-1][1]["note"], "Ann won Spring. Ended. The game server is off, so no badge was given.")
        self.assertIsNone(self.kept())


class LogThrottled(unittest.TestCase):
    def test_the_same_line_once_an_hour(self):
        D.LOG_SEEN.clear()
        t = [1000.0]
        with mock.patch.object(sys, "stderr", io.StringIO()) as err, mock.patch.object(D.time, "time", lambda: t[0]):
            self.assertTrue(D.log_throttled("x main: PermissionError"))
            self.assertFalse(D.log_throttled("x main: PermissionError"))
            self.assertTrue(D.log_throttled("x main: another error"))
            t[0] += D.LOG_REPEAT - 1
            self.assertFalse(D.log_throttled("x main: PermissionError"))
            t[0] += 2
            self.assertTrue(D.log_throttled("x main: PermissionError"))
        self.assertEqual(err.getvalue(), "x main: PermissionError\nx main: another error\nx main: PermissionError\n")

    def test_the_monitor_tells_an_unwritable_file_once(self):
        harness.owner()
        inst = D.INSTANCES["main"]
        D.use_server("main")
        D.LOG_SEEN.clear()
        S = D.APP._monitor_init(inst)
        with mock.patch.object(D, "write_profiles_txt", side_effect=PermissionError(13, "Permission denied")), \
                mock.patch.object(sys, "stderr", io.StringIO()) as err:
            for _ in range(3):
                D.APP._monitor_one(inst, S)
        self.assertEqual(err.getvalue().count("public player pages main: PermissionError"), 1, err.getvalue())


class WrongTypedMeta(unittest.TestCase):
    def setUp(self):
        harness.owner()
        D.use_server("main")
        self.inst = D.INSTANCES["main"]
        keys = ("events", "event_active", "rotation", "chat_lang", "light_maps", "parked_maps", "join_alerts", "signup_removed")
        old = {k: self.inst.meta.get(k) for k in keys}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        D.LOG_SEEN.clear()

    def good_event(self):
        lt = time.localtime(D.now() + 600)
        return {"id": "good1", "name": "Good", "days": [lt.tm_wday], "at": "%02d:%02d" % (lt.tm_hour, lt.tm_min),
                "minutes": 60, "map": "gridmap_v2", "announce": 30, "on": True}

    def test_an_event_of_the_wrong_shape_is_left_out_and_the_others_run(self):
        bad = [{"id": "b1", "name": "Bad at", "days": [1], "at": 5, "minutes": 60, "map": "x"},
               {"id": "b2", "name": "Bad length", "days": [1], "at": "20:00", "minutes": "zz", "map": "x"},
               {"id": "b3", "name": "Bad days", "days": "1", "at": "20:00", "minutes": 60, "map": "x"},
               {"id": "b4", "name": ["x"], "days": [1], "at": "20:00", "minutes": 60, "map": "x"},
               {"id": "b5", "name": "Bad skip", "days": [1], "at": "20:00", "minutes": 60, "map": "x", "skip": 3},
               {"id": "b6", "name": "Bad game", "days": [1], "at": "20:00", "minutes": 60, "map": "x", "game": ["race"]}]
        D.set_server_meta("main", events=bad + [self.good_event()], event_active=None)
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertEqual([e["id"] for e in D.events_cfg(self.inst)], ["good1"])
            self.assertEqual(len(D.events_cfg(self.inst, True)), 7, "the stored list is kept whole")
            S = {}
            with mock.patch.object(D, "online_names", lambda: []):
                D.APP._event_tick(self.inst, S)
            self.assertTrue(any(k.startswith("good1@") for k in S.get("ev_warned", {})), S)
            D.events_cfg(self.inst)
        log = err.getvalue()
        self.assertEqual(log.count("the event Bad at is left out - its start time in servers.json can't be read"), 1, log)
        for what in ("Bad length is left out - its length", "Bad days is left out - its days", "Bad skip is left out - its skipped days",
                     "Bad game is left out - its game", "the event b4 is left out - its name"):
            self.assertIn(what, log)

    def test_config_events_still_lists_an_event_the_clock_leaves_out(self):
        # review: the page must keep showing it, or the next save from the page would drop it without a word
        bad = {"id": "b1", "name": "Bad at", "days": [1], "at": 5, "minutes": 60, "map": "x"}
        D.set_server_meta("main", events=[bad, self.good_event()], event_active=None)
        sent = {}
        h = type("H", (), {"send": lambda self, code, body: sent.update(code=code, body=body)})()
        with mock.patch.object(sys, "stderr", io.StringIO()):
            D.Handler.get_events(h, {})
        self.assertEqual(sent["code"], 200)
        self.assertEqual([e["id"] for e in sent["body"]["events"]], ["b1", "good1"])

    def test_what_config_events_saves_always_passes(self):
        avail = {"gridmap_v2"}
        for e in (self.good_event(), dict(self.good_event(), date="2030-01-02", days=[]),
                  dict(self.good_event(), skip=["2030-01-02"], game="race", text="hi", mods=[])):
            ev, err = D.clean_event(e, avail, set(), [])
            self.assertIsNone(err)
            self.assertEqual(D.event_shape_problem(ev), "", ev)
        # an event saved by 1.18 (no announce, no date, no game)
        self.assertEqual(D.event_shape_problem({"name": "Old", "days": [5], "at": "20:00", "minutes": 90, "map": "utah"}), "")

    def test_a_running_event_with_an_unreadable_end_ends(self):
        D.set_server_meta("main", events=[], event_active={"id": "x1", "name": "Broken", "end": "soon", "mods": 5, "on_games": 3,
                                                           "prev_map": ["a"], "steps": "x"})
        notes = []
        with mock.patch.object(sys, "stderr", io.StringIO()) as err, mock.patch.object(D, "online_names", lambda: []), \
                mock.patch.object(D.APP.notifier, "add", lambda *a, **k: notes.append(a)):
            D.APP._event_tick(self.inst, {})
        self.assertIsNone(self.inst.meta.get("event_active"))
        self.assertIn("the running event's end time in servers.json can't be read - it ends now", err.getvalue())
        self.assertEqual(notes[-1][1], "Event ended: Broken")

    def test_a_damaged_step_doesnt_stop_the_running_event(self):
        D.set_server_meta("main", events=[], event_active={"id": "x2", "name": "Steps", "end": D.now() + 600, "start": "zz",
                                                           "steps": [{"do": "say", "after": "x"}], "done": []})
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            D.APP._event_tick(self.inst, {})
            D.APP._event_tick(self.inst, {})
        self.assertEqual(err.getvalue().count("events main: event steps:"), 1, err.getvalue())
        self.assertEqual(self.inst.meta["event_active"]["id"], "x2")

    def test_rotation_skips_only_the_wrong_value(self):
        D.set_server_meta("main", rotation={"on": True, "maps": 5, "every": "4", "at": "06:00", "warn": True, "empty_only": True})
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            r = D.rotation_cfg(self.inst)
            D.rotation_cfg(self.inst)
        self.assertEqual(r, {"on": True, "maps": [], "every": 4, "at": "06:00", "warn": 5, "empty_only": True})
        self.assertEqual(err.getvalue().count("map rotation main: the setting maps in servers.json can't be read - left out"), 1)
        D.set_server_meta("main", rotation={"on": True, "maps": ["a", "b"], "every": 2, "at": "00:00", "warn": 0, "empty_only": False})
        self.assertEqual(D.rotation_cfg(self.inst)["maps"], ["a", "b"])
        with mock.patch.object(D, "online_names", lambda: []):
            D.set_server_meta("main", rotation={"on": True, "maps": 5})
            D.APP._rotation_tick(self.inst, {})          # no TypeError

    def test_upkeep_values_of_the_wrong_type(self):
        D.set_server_meta("main", chat_lang=["de"], light_maps=True, parked_maps=5, join_alerts="yes")
        with mock.patch.object(sys, "stderr", io.StringIO()):
            D.ensure_chat_lang(self.inst)
            self.assertEqual(D.light_sync(self.inst, "gridmap_v2"), [])
            self.assertIsNone(D.APP.join_alert(self.inst, ["Alice"]))
        D.set_server_meta("main", signup_removed=3.5)
        self.assertEqual(D.signup_removed(self.inst), set())
        D.set_server_meta("main", parked_maps=["a.zip", 7, ["x"]], light_maps=False)
        self.assertEqual(D.parked_maps(self.inst), [])

    def test_one_failing_upkeep_step_doesnt_stop_the_others(self):
        inst = self.inst
        S = D.APP._monitor_init(inst)
        tools = mock.Mock(return_value="")
        with mock.patch.object(D, "ensure_chat_lang", side_effect=TypeError("expected string")), \
                mock.patch.object(D, "ensure_tools_mod", tools), mock.patch.object(D, "online_names", lambda: []), \
                mock.patch.object(sys, "stderr", io.StringIO()) as err:
            D.APP._monitor_one(inst, S)
            S["maint_next"] = 0
            D.APP._monitor_one(inst, S)
        self.assertEqual(tools.call_count, 2, "the tools mod was skipped")
        self.assertEqual(err.getvalue().count("map/tools upkeep main: TypeError: expected string"), 1, err.getvalue())


class ModConfigurationText(unittest.TestCase):
    def test_one_sentence_per_problem_and_names_keep_their_case(self):
        harness.owner()
        D.use_server("main")
        mods = [{"name": "Big_Map.zip", "enabled": True, "safety": "blocked", "size": 10},
                {"name": "Old_Car.zip", "enabled": True, "safety": "ok", "size": 10}]
        with mock.patch.object(D, "list_mods", lambda *a, **k: mods), mock.patch.object(D, "internet_ok", lambda: False):
            checks = {c["id"]: c for c in D.health_report()["checks"]}
        self.assertEqual(checks["mods"]["state"], "fail")
        lines = checks["mods"]["detail"].split("\n")
        self.assertEqual(lines[0], "Blocked by the virus check: Big_Map.zip.")
        self.assertEqual(lines[1], "Damaged zip files: Big_Map.zip, Old_Car.zip.")
        # each is a key the language files already have
        import json
        with open(os.path.join(ROOT, "dashboard", "lang", "de.json"), encoding="utf-8") as f:
            de = json.load(f)["strings"]
        for k in ("Blocked by the virus check: {}.", "Damaged zip files: {}.",
                  "The map \"{}\" isn't built in and no enabled mod contains it."):
            self.assertIn(k, de)
        with open(os.path.join(ROOT, "dashboard", "ui", "src", "health.jsx"), encoding="utf-8") as f:
            self.assertIn('String(c.detail ?? "").split("\\n").map(', f.read())

    def test_the_virus_check_names_are_translated_one_by_one(self):
        with open(os.path.join(ROOT, "dashboard", "ui", "src", "mods.jsx"), encoding="utf-8") as f:
            self.assertIn('${d.checks.map(x => L.tr(x)).join(" + ")}', f.read())


class ActivityLabels(unittest.TestCase):
    def test_every_label_is_an_english_text_of_the_dashboard(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import i18n
        labels = i18n.activity_labels()
        self.assertEqual(len(labels), len(D.ACTION_LABELS))
        for want in ("Server: {}", "Changed the server settings", "Mod {}: {}", "Turned a server plugin on/off",
                     "Users: {}", "Started updating every mod that has an update"):
            self.assertIn(want, i18n.ENGLISH)
        # the page's {} matches what the log stores
        self.assertEqual(D.describe_action("/api/server/action", {"action": "start"}), "Server: start")
        self.assertEqual(D.describe_action("/api/plugins/toggle", {"id": "x"}), "Turned a server plugin on/off")


if __name__ == "__main__":
    unittest.main()
