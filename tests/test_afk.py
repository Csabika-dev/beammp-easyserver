"""AFK kick (1.24), dashboard side: the settings, afk.txt and when it is written, the routes and who may use them,
the plugin's afkkick events (activity log, one notification, the alert box), the player profile and export/import.

The HTTP tests with extra team accounts run on Linux; ES_HTTP_TESTS=1 runs them on Windows too. No network."""
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
SECOND = "afk2"
HEADER = "# Managed by the BeamMP EasyServer dashboard (Config -> AFK kick).\n"


def afile(inst):
    return os.path.join(inst.STATS_DIR, "afk.txt")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def add_events(inst, *evs):
    with open(os.path.join(inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
        for e in evs:
            f.write(json.dumps(e) + "\n")


class AfkBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]
        cls.dir = tempfile.mkdtemp(prefix="es-afk-")
        cls.patches = [mock.patch.object(D, "USERS_FILE", os.path.join(cls.dir, "users.json")),
                       mock.patch.object(D, "ROLES_FILE", os.path.join(cls.dir, "roles.json"))]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        D.use_server("main")
        self.clean(self.inst)
        D.save_users([])
        self.addCleanup(self.clean, self.inst)
        self.addCleanup(D.use_server, "main")
        # each test starts with an empty events.log (the counts and "newest event" checks), the old one comes back
        p = os.path.join(self.inst.STATS_DIR, "events.log")
        had = os.path.exists(p)
        before = read(p) if had else ""
        with open(p, "w", encoding="utf-8"):
            pass
        self.addCleanup(lambda: self._put(p, before) if had else os.remove(p))

    @staticmethod
    def _put(path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    @staticmethod
    def clean(inst):
        D.set_server_meta(inst.id, afk=None)
        try:
            os.remove(afile(inst))
        except OSError:
            pass

    def get(self, client=None, **h):
        return (client or self.c).call("/api/afk", headers=h or None)

    def save(self, client=None, expect=200, **b):
        body = dict({"on": True, "minutes": 10, "when": "full", "reserved": True, "alert": False}, **b)
        st, r, _ = (client or self.c).call("/api/afk", body)
        self.assertEqual(st, expect, r)
        return r


class Settings(AfkBase):
    # 1
    def test_fresh_server_defaults_and_no_file(self):
        notes = len(D.APP.notifier.items)
        st, r, _ = self.get()
        self.assertEqual(st, 200, r)
        self.assertEqual({k: r[k] for k in ("on", "minutes", "when", "reserved", "alert")},
                         {"on": False, "minutes": 10, "when": "full", "reserved": True, "alert": False})
        self.assertEqual(r["max"], D.APP.max_players())
        self.assertIs(r["reserved_on"], False)
        self.assertTrue(r["plugin"])
        self.assertEqual(r["dropped_7d"], 0)
        self.assertIs(r["no_limit"], False)
        self.assertFalse(os.path.exists(afile(self.inst)), "a GET must not write the file")
        self.assertNotIn("afk", self.inst.meta, "a GET must not save settings")
        self.assertEqual(len(D.APP.notifier.items), notes, "a GET must not add a notification")
        self.save(on=False)
        self.assertFalse(os.path.exists(afile(self.inst)), "off and never on: no file")
        self.assertFalse(D.write_afk(self.inst))
        self.assertFalse(os.path.exists(afile(self.inst)))

    # 2
    def test_on_writes_the_file_off_writes_on_off(self):
        r = self.save(minutes=7, when="always", reserved=False, alert=True)
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nminutes=7\nwhen=always\nreserved=off\n")
        self.assertNotIn("alert", read(afile(self.inst)))
        self.assertEqual(self.inst.meta["afk"], {"on": True, "minutes": 7, "when": "always", "reserved": False, "alert": True})
        self.save(on=False, minutes=7, when="always", reserved=False)
        self.assertEqual(read(afile(self.inst)), HEADER + "on=off\nminutes=7\nwhen=always\nreserved=off\n")
        self.save()
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nminutes=10\nwhen=full\nreserved=on\n")
        old = os.path.getmtime(afile(self.inst)) - 100
        os.utime(afile(self.inst), (old, old))
        self.save()
        self.assertEqual(os.path.getmtime(afile(self.inst)), old, "the same save twice: the file is not touched")
        self.assertFalse(D.write_afk(self.inst))

    def test_missing_fields_keep_the_current_value(self):
        self.save(minutes=15, when="always", alert=True)
        st, r, _ = self.c.call("/api/afk", {"reserved": False})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.inst.meta["afk"], {"on": True, "minutes": 15, "when": "always", "reserved": False, "alert": True})

    def test_activity_label_and_route_tables(self):
        self.assertEqual(D.ACTION_LABELS["/api/afk"], "Changed AFK kick")
        self.assertNotIn("/api/afk", D.MOD_GET)
        self.assertNotIn("/api/afk", D.ADMIN_GET)
        self.assertEqual(D._PG_EXACT["/api/afk"], "config")
        self.assertEqual(D.required_role("GET", "/api/afk"), "viewer")
        self.assertEqual(D.required_role("POST", "/api/afk"), "admin")
        self.assertEqual(D.perm_group("POST", "/api/afk"), "config")
        self.assertNotIn("/api/afk", D.CONTAINER_OFF)
        self.assertEqual(D.api_handler_name("GET", "/api/afk"), "get_afk")
        self.assertEqual(D.api_handler_name("POST", "/api/afk"), "post_afk")

    # 3 (the part that needs no extra accounts)
    def test_post_needs_csrf_and_a_login(self):
        good = self.c.csrf
        try:
            self.c.csrf = ""
            self.assertEqual(self.c.call("/api/afk", {"on": True})[0], 403)
        finally:
            self.c.csrf = good
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertNotIn("afk", self.inst.meta)
        self.assertEqual(Client(self.base).call("/api/afk")[0], 401)

    # 4
    def test_validation(self):
        for m in (2, 61, "10", 10.5, True, None, 0, -5):
            r = self.save(expect=400, minutes=m)
            self.assertEqual(r["error"], "Pick between 3 and 60 minutes", m)
        for w in ("x", "", None, 1, "FULL"):
            r = self.save(expect=400, when=w)
            self.assertEqual(r["error"], "Pick when from the list", w)
        self.assertNotIn("afk", self.inst.meta)
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.save(minutes=3, when="always")
        self.save(minutes=60)

    def test_damaged_meta_falls_back(self):
        D.set_server_meta("main", afk={"on": "yes", "minutes": 99, "when": "maybe", "reserved": None, "alert": 1})
        self.assertEqual(D.afk_cfg(self.inst), D.AFK_DEFAULTS)
        D.set_server_meta("main", afk={"on": True, "minutes": True, "when": "always"})
        self.assertEqual(D.afk_cfg(self.inst), dict(D.AFK_DEFAULTS, on=True, when="always"))
        D.set_server_meta("main", afk="nonsense")
        self.assertEqual(D.afk_cfg(self.inst), D.AFK_DEFAULTS)
        self.assertIsNot(D.afk_cfg(self.inst), D.AFK_DEFAULTS)

    # 6
    def test_status(self):
        t = D.now()
        add_events(self.inst, {"t": t - 120, "ev": "afkkick", "name": "Sleepy", "mins": 10, "when": "full"},
                   {"t": t - 60, "ev": "afkkick", "name": "Dozy", "mins": 12, "when": "full"},
                   {"t": t - 8 * 86400, "ev": "afkkick", "name": "Old", "mins": 10, "when": "full"})
        cfg = dict(D.AFK_DEFAULTS, on=True)
        s = D.afk_status(cfg)
        self.assertEqual(s["dropped_7d"], 2)
        n = s["dropped_7d"]
        self.assertFalse(s["no_limit"], "no afkoff yet")
        add_events(self.inst, {"t": t, "ev": "afkoff", "why": "nolimit"})
        s = D.afk_status(cfg)
        self.assertEqual(s["dropped_7d"], n)
        self.assertTrue(s["no_limit"])
        self.assertFalse(D.afk_status(dict(cfg, when="always"))["no_limit"])
        self.assertFalse(D.afk_status(dict(cfg, on=False))["no_limit"])
        self.save()
        r = self.get()[1]
        self.assertTrue(r["no_limit"])
        self.assertEqual(r["dropped_7d"], n)
        # a drop after the afkoff: the limit was readable again
        add_events(self.inst, {"t": t + 1, "ev": "afkkick", "name": "Late", "mins": 10, "when": "full"})
        self.assertFalse(D.afk_status(cfg)["no_limit"])

    # 7
    def test_profile(self):
        self.assertIn("afkkick", D.PROFILE_EVENTS)
        t = D.now()
        add_events(self.inst,
                   {"t": t - 3, "ev": "afkkick", "name": "Afkprof", "mins": 11, "when": "full", "reason": "x", "by": "y"},
                   {"t": t - 2, "ev": "afkkick", "name": "Afkprof", "mins": "x"},
                   {"t": t - 1, "ev": "afkkick", "name": "Afkprof", "mins": True},
                   {"t": t, "ev": "afkkick", "name": "Afkprof", "mins": 100001})
        hist = [h for h in D.player_profile("afkprof")["history"] if h["ev"] == "afkkick"]
        self.assertEqual(len(hist), 4, hist)
        self.assertEqual(sorted(h["mins"] for h in hist), [0, 0, 0, 11])
        for h in hist:
            self.assertIs(type(h["mins"]), int)
            self.assertEqual(set(h), {"t", "ev", "mins"}, "nothing else from the line is copied")

    # 8
    def test_export_import_round_trip(self):
        self.save(minutes=20, when="always", reserved=False, alert=True)
        meta = dict(self.inst.meta["afk"])
        data = D.export_server_data()
        self.assertEqual(data["server_meta"]["afk"], meta)
        self.assertIn("afk", D.EXPORT_META_KEYS)
        self.assertIn("afk.txt", D.GAMES_SKIP)
        self.assertFalse(D.games_name_ok("afk.txt"))

        def imp(sm):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(D.EXPORT_DATA, json.dumps({"format": "beammp-easyserver-data", "version": 1, "server_meta": sm}))
            report = {"skipped": [], "data": []}
            with zipfile.ZipFile(buf) as z:
                D.import_server_data(z, z.namelist(), report)
            return report
        self.clean(self.inst)
        imp(data["server_meta"])
        self.assertEqual(self.inst.meta["afk"], meta)
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nminutes=20\nwhen=always\nreserved=off\n",
                         "the import rebuilds afk.txt")
        # damaged values fall back to the defaults
        imp(dict(data["server_meta"], afk={"on": True, "minutes": 999, "when": "x", "reserved": "no", "alert": "yes"}))
        self.assertEqual(self.inst.meta["afk"], dict(D.AFK_DEFAULTS, on=True))
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nminutes=10\nwhen=full\nreserved=on\n")
        imp(dict(data["server_meta"], afk="garbage"))
        self.assertFalse(D.afk_cfg(self.inst)["on"])
        self.assertIn("on=off", read(afile(self.inst)))
        # an import without AFK settings on a server that never had them: still no file
        self.clean(self.inst)
        imp({k: v for k, v in data["server_meta"].items() if k != "afk"})
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertNotIn("afk", self.inst.meta)
        # an import whose AFK settings are off on a server that never had the file: no file either
        imp(dict(data["server_meta"], afk=dict(meta, on=False)))
        self.assertFalse(os.path.exists(afile(self.inst)))
        # an old export (only restart and rotation) leaves the AFK settings and afk.txt alone
        self.save()
        before = read(afile(self.inst))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("easyserver-export.json", json.dumps({"server_meta": {"restart": {}}}))
        with mock.patch.object(D, "write_afk", wraps=D.write_afk) as w, zipfile.ZipFile(buf) as z:
            D.import_server_data(z, z.namelist(), {"skipped": [], "data": []})
        self.assertEqual(w.call_count, 0, "the setting didn't come back: afk.txt is not rebuilt")
        self.assertEqual(read(afile(self.inst)), before)
        self.assertTrue(D.afk_cfg(self.inst)["on"])
        # a new export without AFK settings replaces them: off, and the file that is there says so
        imp({k: v for k, v in data["server_meta"].items() if k != "afk"})
        self.assertNotIn("afk", self.inst.meta)
        self.assertIn("on=off\n", read(afile(self.inst)))

    # 10
    def test_on_off_notification(self):
        def mine(title):
            return [x for x in D.APP.notifier.items if x["title"].endswith(title)]
        on0, off0 = len(mine("AFK kick turned on")), len(mine("AFK kick turned off"))
        self.save(minutes=5)
        on = mine("AFK kick turned on")
        self.assertEqual(len(on), on0 + 1)
        self.assertIn("Players who are away for 5 minutes now leave ", on[0]["message"])
        self.assertTrue(on[0]["message"].endswith(" when it is full."), on[0]["message"])
        self.assertEqual(on[0]["kind"], "server")
        self.save(minutes=6)                         # still on: no second notification
        self.assertEqual(len(mine("AFK kick turned on")), on0 + 1)
        self.save(on=False)
        off = mine("AFK kick turned off")
        self.assertEqual(len(off), off0 + 1)
        self.assertTrue(off[0]["message"].endswith(" no longer drops players who are away."), off[0]["message"])
        self.save(when="always", minutes=4)
        self.assertTrue(mine("AFK kick turned on")[0]["message"].endswith("leave %s." % self.inst.name))
        for x in mine("AFK kick turned on") + mine("AFK kick turned off"):
            self.assertEqual(x["delivery"], [], "never sent out")
        with mock.patch.object(D.APP.notifier, "add", wraps=D.APP.notifier.add) as add:
            self.save(on=False)
        self.assertEqual(add.call_count, 1)
        self.assertIs(add.call_args.kwargs.get("send"), False)


class Events(AfkBase):
    def activity(self):
        try:
            with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def run_pass(self, *evs):
        S = D.APP._monitor_init(self.inst)
        add_events(self.inst, *evs)
        with mock.patch.object(D.APP.notifier, "add", wraps=D.APP.notifier.add) as add:
            D.APP._monitor_one(self.inst, S)
        return [c for c in add.call_args_list if c.args[0] == "moderation" and "away" in c.args[1]]

    # 5
    def test_drops_become_an_activity_line_and_one_notification(self):
        self.save(alert=False)
        t = D.now()
        calls = self.run_pass({"t": t, "ev": "afkkick", "name": "Sleepy", "mins": 10, "when": "full"},
                              {"t": t, "ev": "afkkick", "name": "Do[z]y\x07", "mins": "x", "when": "full"})
        self.assertEqual(len(calls), 1, calls)
        c = calls[0]
        self.assertEqual(c.args[1], "2 players left after being away")
        self.assertTrue(c.args[2].startswith("Dropped for being away: Sleepy, "), c.args[2])
        self.assertTrue(c.args[2].endswith(". They can join again any time."), c.args[2])
        self.assertNotIn("\x07", c.args[2])
        self.assertEqual(c.args[3], "info")
        self.assertIs(c.kwargs.get("send"), False)
        acts = [a for a in self.activity() if a["who"] == "AFK kick" and a["t"] >= t]
        self.assertIn("Dropped Sleepy after 10 minutes away", [a["action"] for a in acts])
        self.assertTrue(any(a["action"].endswith("after 0 minutes away") for a in acts), acts)
        self.assertTrue(all(a["via"] == "game" and a["server"] == "main" for a in acts))
        self.assertFalse(any(a["action"].startswith("/kick") for a in self.activity() if a["t"] >= t),
                         "an AFK drop is not a moderator's kick")
        # with the alert box ticked the one notification is sent out (Notifier.add checks the Moderation switch)
        self.save(alert=True)
        calls = self.run_pass({"t": D.now(), "ev": "afkkick", "name": "Napper", "mins": 3, "when": "always"})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[1], "Napper left after being away")
        self.assertIs(calls[0].kwargs.get("send"), True)

    def test_many_drops_keep_twenty_names(self):
        t = D.now()
        calls = self.run_pass(*[{"t": t, "ev": "afkkick", "name": "P%d" % i, "mins": 5} for i in range(25)])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[1], "25 players left after being away")
        self.assertIn("P19.", calls[0].args[2])
        self.assertNotIn("P20", calls[0].args[2])

    def test_no_drop_no_notification(self):
        self.assertEqual(self.run_pass({"t": D.now(), "ev": "afkoff", "why": "nolimit"}), [])


class SecondServer(AfkBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = os.path.join(D.SERVERS_DIR, SECOND)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Second"\nPort = 30819\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[SECOND] = D.Instance(SECOND, {"name": "Second"})
        cls.two = D.INSTANCES[SECOND]

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop(SECOND, None)
        shutil.rmtree(os.path.join(D.SERVERS_DIR, SECOND), ignore_errors=True)
        super().tearDownClass()

    # 9
    def test_saving_main_writes_nothing_for_the_other_server(self):
        self.save()
        self.assertTrue(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(afile(self.two)))
        self.assertNotIn("afk", self.two.meta)
        D.use_server(SECOND)
        S = D.APP._monitor_init(self.two)
        S["maint_next"] = 0
        D.APP._monitor_one(self.two, S)
        self.assertFalse(os.path.exists(afile(self.two)), "the upkeep never creates the file")
        st, r, _ = self.get(**{"X-ES-Server": SECOND})
        self.assertEqual((st, r["on"], r["max"]), (200, False, 4))
        self.assertFalse(os.path.exists(afile(self.two)))
        st, r, _ = self.c.call("/api/afk", {"on": True, "minutes": 4}, headers={"X-ES-Server": SECOND})
        self.assertEqual(st, 200, r)
        self.assertEqual(read(afile(self.two)), HEADER + "on=on\nminutes=4\nwhen=full\nreserved=on\n")
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nminutes=10\nwhen=full\nreserved=on\n")
        self.clean(self.two)


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(AfkBase):
    # 3
    def add(self, name, role):
        self.c.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.c.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.c.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_who_may_read_and_save(self):
        viewer = self.add("afkview", "viewer")
        st, r, _ = self.get(viewer)
        self.assertEqual(st, 200, r)
        self.assertEqual(r["on"], False)
        self.save(viewer, expect=403)
        mod = self.add("afkmod", "moderator")
        self.assertEqual(self.get(mod)[0], 200)
        self.save(mod, expect=403)
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertNotIn("afk", self.inst.meta)
        D.save_roles([{"id": "c_afkconf1", "name": "Configer", "perms": ["config"]},
                      {"id": "c_afkplay1", "name": "Marshal", "perms": ["players"]}])
        marshal = self.add("afkmarshal", "c_afkplay1")
        self.assertEqual(self.get(marshal)[0], 200)
        self.save(marshal, expect=403)
        self.assertFalse(os.path.exists(afile(self.inst)))
        conf = self.add("afkconf", "c_afkconf1")
        self.save(conf)
        self.assertIn("on=on", read(afile(self.inst)))
        good = conf.csrf
        conf.csrf = ""
        self.assertEqual(conf.call("/api/afk", {"on": False})[0], 403)
        conf.csrf = good
        self.assertTrue(D.afk_cfg(self.inst)["on"])


if __name__ == "__main__":
    unittest.main()
