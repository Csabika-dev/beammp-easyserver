"""High-ping kick (1.27), dashboard side: the settings, ping.txt and when it is written, the routes and who may use
them, the plugin's pingkick / pingoff events (activity log, one notification, the alert box, the card's warning), the
player profile (next to the daily reward lines), export/import, and each online player's ping on the Players page
(/api/bans "pings" and "ping_limit").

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
SECOND = "ping2"
HEADER = "# Managed by the BeamMP EasyServer dashboard (Config -> High-ping kick).\n"
KEYS = ("on", "limit", "secs", "warns", "reserved", "alert")


def pfile(inst):
    return os.path.join(inst.STATS_DIR, "ping.txt")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def add_events(inst, *evs):
    with open(os.path.join(inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
        for e in evs:
            f.write(json.dumps(e) + "\n")


def keep_file(test, path):
    """The file comes back as it was after the test (or goes away if it wasn't there)."""
    had = os.path.exists(path)
    before = read(path) if had else ""

    def back():
        if had:
            with open(path, "w", encoding="utf-8") as f:
                f.write(before)
        else:
            try:
                os.remove(path)
            except OSError:
                pass
    test.addCleanup(back)


class PingBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]
        cls.dir = tempfile.mkdtemp(prefix="es-pingkick-")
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
        p = os.path.join(self.inst.STATS_DIR, "events.log")      # each test starts with an empty events.log
        keep_file(self, p)
        with open(p, "w", encoding="utf-8"):
            pass

    @staticmethod
    def clean(inst):
        D.set_server_meta(inst.id, ping=None)
        try:
            os.remove(pfile(inst))
        except OSError:
            pass

    def get(self, client=None, **h):
        return (client or self.c).call("/api/pingkick", headers=h or None)

    def save(self, client=None, expect=200, **b):
        body = dict({"on": True, "limit": 300, "secs": 60, "warns": 2, "reserved": True, "alert": False}, **b)
        st, r, _ = (client or self.c).call("/api/pingkick", body)
        self.assertEqual(st, expect, r)
        return r


class Settings(PingBase):
    def test_fresh_server_defaults_and_no_file(self):
        self.assertEqual(D.PING_DEFAULTS, {"on": False, "limit": 300, "secs": 60, "warns": 2, "reserved": True, "alert": False})
        notes = len(D.APP.notifier.items)
        st, r, _ = self.get()
        self.assertEqual(st, 200, r)
        self.assertEqual({k: r[k] for k in KEYS}, D.PING_DEFAULTS)
        self.assertIs(r["reserved_on"], False)
        self.assertTrue(r["plugin"])
        self.assertEqual(r["dropped_7d"], 0)
        self.assertIs(r["server_lag"], False)
        self.assertEqual(set(r), set(KEYS) | {"reserved_on", "plugin", "dropped_7d", "server_lag"}, "no names, nothing else")
        self.assertFalse(os.path.exists(pfile(self.inst)), "a GET must not write the file")
        self.assertNotIn("ping", self.inst.meta, "a GET must not save settings")
        self.assertEqual(len(D.APP.notifier.items), notes, "a GET must not add a notification")
        self.save(on=False)
        self.assertFalse(os.path.exists(pfile(self.inst)), "off and never on: no file")
        self.assertFalse(D.write_ping(self.inst))
        self.assertFalse(os.path.exists(pfile(self.inst)))

    def test_on_writes_the_file_off_writes_on_off(self):
        r = self.save(limit=450, secs=90, warns=3, reserved=False, alert=True)
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=450\nsecs=90\nwarns=3\nreserved=off\n")
        self.assertNotIn("alert", read(pfile(self.inst)))
        self.assertEqual(self.inst.meta["ping"], {"on": True, "limit": 450, "secs": 90, "warns": 3, "reserved": False, "alert": True})
        self.save(on=False, limit=450, secs=90, warns=3, reserved=False)
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=off\nlimit=450\nsecs=90\nwarns=3\nreserved=off\n")
        self.save()
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=300\nsecs=60\nwarns=2\nreserved=on\n")
        old = os.path.getmtime(pfile(self.inst)) - 100
        os.utime(pfile(self.inst), (old, old))
        self.save()
        self.assertEqual(os.path.getmtime(pfile(self.inst)), old, "the same save twice: the file is not touched")
        self.assertFalse(D.write_ping(self.inst))

    def test_missing_fields_keep_the_current_value(self):
        self.save(limit=500, secs=120, warns=1, alert=True)
        st, r, _ = self.c.call("/api/pingkick", {"reserved": False})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.inst.meta["ping"], {"on": True, "limit": 500, "secs": 120, "warns": 1, "reserved": False, "alert": True})
        st, r, _ = self.c.call("/api/pingkick", {})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.inst.meta["ping"]["limit"], 500)

    def test_booleans_only_count_when_really_true(self):
        for v in ("false", "true", 1, "on", [True], {"x": 1}, None):
            self.clean(self.inst)
            self.save(on=v, reserved=v, alert=v)
            self.assertEqual({k: self.inst.meta["ping"][k] for k in ("on", "reserved", "alert")},
                             {"on": False, "reserved": False, "alert": False}, v)
            self.assertFalse(os.path.exists(pfile(self.inst)), v)

    def test_activity_label_and_route_tables(self):
        self.assertEqual(D.ACTION_LABELS["/api/pingkick"], "Changed high-ping kick")
        self.assertNotIn("/api/pingkick", D.MOD_GET)
        self.assertNotIn("/api/pingkick", D.ADMIN_GET)
        self.assertNotIn("/api/pingkick", D.CONTAINER_OFF)
        self.assertEqual(D._PG_EXACT["/api/pingkick"], "config")
        self.assertEqual(D.required_role("GET", "/api/pingkick"), "viewer")
        self.assertEqual(D.required_role("POST", "/api/pingkick"), "admin")
        self.assertEqual(D.perm_group("POST", "/api/pingkick"), "config")
        self.assertEqual(D.api_handler_name("GET", "/api/pingkick"), "get_pingkick")
        self.assertEqual(D.api_handler_name("POST", "/api/pingkick"), "post_pingkick")

    def test_post_needs_csrf_and_a_login(self):
        good = self.c.csrf
        try:
            self.c.csrf = ""
            self.assertEqual(self.c.call("/api/pingkick", {"on": True})[0], 403)
        finally:
            self.c.csrf = good
        self.assertFalse(os.path.exists(pfile(self.inst)))
        self.assertNotIn("ping", self.inst.meta)
        self.assertEqual(Client(self.base).call("/api/pingkick")[0], 401)
        self.assertEqual(Client(self.base).call("/api/pingkick", {"on": True})[0] in (401, 403), True)
        self.assertNotIn("ping", self.inst.meta)

    def test_validation_at_every_limit(self):
        for v in (149, 701, 800, 1000, 1001, 0, -300, "300", 300.0, 300.5, True, False, None, [300], 10 ** 30):
            r = self.save(expect=400, limit=v)
            self.assertEqual(r["error"], "Pick a ping limit between 150 and 700 ms. BeamMP reports no ping above 800 ms.", v)
        for v in (29, 301, "60", 60.0, True, None):
            r = self.save(expect=400, secs=v)
            self.assertEqual(r["error"], "Pick between 30 and 300 seconds", v)
        for v in (0, 4, "2", 2.0, True, None, -1):
            r = self.save(expect=400, warns=v)
            self.assertEqual(r["error"], "Pick 1, 2 or 3 warnings", v)
        self.assertNotIn("ping", self.inst.meta, "a refused save stores nothing")
        self.assertFalse(os.path.exists(pfile(self.inst)))
        for limit, secs, warns in ((150, 30, 1), (700, 300, 3)):
            self.save(limit=limit, secs=secs, warns=warns)
            self.assertEqual((self.inst.meta["ping"]["limit"], self.inst.meta["ping"]["secs"], self.inst.meta["ping"]["warns"]),
                             (limit, secs, warns))
        # a body that is not an object, or no JSON at all
        st, r, _ = self.c.call("/api/pingkick", [1, 2])
        self.assertEqual(st, 200, r)                  # read as {}: nothing changes
        self.assertEqual(self.inst.meta["ping"]["limit"], 700)

    def test_stored_limit_over_700_is_read_as_700(self):
        """(wave 2b) BeamMP reports no ping above 800 ms, so the limit stops at 700. A limit over 700 stored by a 1.27
        test build is read as 700 (still on, not "never kicks"), the card shows 700 and ping.txt gets 700."""
        for stored in (701, 800, 1000, 5000):
            D.set_server_meta("main", ping={"on": True, "limit": stored, "secs": 60, "warns": 2, "reserved": True, "alert": False})
            self.assertEqual(D.ping_cfg(self.inst), dict(D.PING_DEFAULTS, on=True, limit=700), stored)
        self.assertEqual(D.PING_RANGES["limit"], (150, 700))
        self.assertEqual(self.c.call("/api/pingkick")[1]["limit"], 700)
        if os.path.exists(pfile(self.inst)):
            os.remove(pfile(self.inst))
        D.write_ping(self.inst)
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=700\nsecs=60\nwarns=2\nreserved=on\n")
        # a save without a limit keeps 700 (not refused because of the old stored number)
        st, r, _ = self.c.call("/api/pingkick", {"warns": 3})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.inst.meta["ping"]["limit"], 700)
        # still no number, True or under 150 is read as anything but the default
        for bad in (True, 149, -1, 700.0, "800"):
            D.set_server_meta("main", ping={"on": True, "limit": bad})
            self.assertEqual(D.ping_cfg(self.inst)["limit"], 300, bad)

    def test_damaged_meta_falls_back(self):
        D.set_server_meta("main", ping={"on": "yes", "limit": 99, "secs": 1000, "warns": 9, "reserved": None, "alert": 1})
        self.assertEqual(D.ping_cfg(self.inst), D.PING_DEFAULTS)
        D.set_server_meta("main", ping={"on": True, "limit": True, "secs": 30.0, "warns": 3})
        self.assertEqual(D.ping_cfg(self.inst), dict(D.PING_DEFAULTS, on=True, warns=3))
        D.set_server_meta("main", ping={"on": 1, "limit": "500", "reserved": "false"})
        self.assertEqual(D.ping_cfg(self.inst), D.PING_DEFAULTS)
        D.set_server_meta("main", ping="nonsense")
        self.assertEqual(D.ping_cfg(self.inst), D.PING_DEFAULTS)
        D.set_server_meta("main", ping=[1, 2])
        self.assertEqual(D.ping_cfg(self.inst), D.PING_DEFAULTS)
        self.assertIsNot(D.ping_cfg(self.inst), D.PING_DEFAULTS)

    def test_update_from_1_26_is_off(self):
        """A servers.json from 1.26.0 has no "ping": everything off, and nothing writes ping.txt."""
        self.assertNotIn("ping", self.inst.meta)
        self.assertFalse(D.ping_cfg(self.inst)["on"])
        S = D.APP._monitor_init(self.inst)
        S["maint_next"] = 0
        D.APP._monitor_one(self.inst, S)
        self.assertFalse(os.path.exists(pfile(self.inst)), "the upkeep never creates the file")
        self.assertIsNone(self.c.call("/api/bans")[1]["ping_limit"])

    def test_status(self):
        t = D.now()
        add_events(self.inst, {"t": t - 120, "ev": "pingkick", "name": "Laggy", "ms": 400, "limit": 300},
                   {"t": t - 60, "ev": "pingkick", "name": "Slow", "ms": 900, "limit": 300},
                   {"t": t - 8 * 86400, "ev": "pingkick", "name": "Old", "ms": 500, "limit": 300},
                   {"t": t - 30, "ev": "afkkick", "name": "Away", "mins": 10})
        cfg = dict(D.PING_DEFAULTS, on=True)
        s = D.ping_status(cfg)
        self.assertEqual(s, {"dropped_7d": 2, "server_lag": False})
        add_events(self.inst, {"t": t - 2 * 86400, "ev": "pingoff", "why": "server"},
                   {"t": t - 10, "ev": "pingoff", "why": "other"})
        self.assertFalse(D.ping_status(cfg)["server_lag"], "older than 24 hours, or another reason")
        add_events(self.inst, {"t": t - 3600, "ev": "pingoff", "why": "server"})
        self.assertTrue(D.ping_status(cfg)["server_lag"])
        self.assertFalse(D.ping_status(D.PING_DEFAULTS)["server_lag"], "only while the feature is on")
        self.assertEqual(self.get()[1]["server_lag"], False)
        self.save()
        r = self.get()[1]
        self.assertTrue(r["server_lag"])
        self.assertEqual(r["dropped_7d"], 2)

    def test_profile_keeps_ping_lines_and_the_daily_cut(self):
        self.assertIn("pingkick", D.PROFILE_EVENTS)
        t = D.now()
        evs = [{"t": t - 100 + i, "ev": "daily", "name": "Pingprof", "n": 50, "streak": 1} for i in range(15)]
        evs += [{"t": t - 200, "ev": "pingkick", "name": "Pingprof", "ms": 420, "limit": 300, "reason": "x", "by": "y"},
                {"t": t - 3, "ev": "pingkick", "name": "Pingprof", "ms": "x", "limit": 300.5},
                {"t": t - 2, "ev": "pingkick", "name": "Pingprof", "ms": True, "limit": None},
                {"t": t - 1, "ev": "pingkick", "name": "PINGPROF", "ms": 100001, "limit": -5},
                {"t": t, "ev": "pingkick", "name": "Someone else", "ms": 999, "limit": 300}]
        add_events(self.inst, *evs)
        hist = D.player_profile("pingprof")["history"]
        ping = [h for h in hist if h["ev"] == "pingkick"]
        self.assertEqual(len(ping), 4, ping)
        self.assertEqual(sorted((h["ms"], h["limit"]) for h in ping), [(0, 0), (0, 0), (0, 0), (420, 300)])
        for h in ping:
            self.assertIs(type(h["ms"]), int)
            self.assertIs(type(h["limit"]), int)
            self.assertEqual(set(h), {"t", "ev", "ms", "limit"}, "nothing else from the line is copied")
        self.assertEqual(len([h for h in hist if h["ev"] == "daily"]), D.PROFILE_DAILY_MAX, "the 10 newest daily lines")
        self.assertEqual([h["t"] for h in hist], sorted((h["t"] for h in hist), reverse=True), "newest first")
        self.assertIn(t - 200, [h["t"] for h in ping], "an old ping line stays even with many daily lines after it")

    def test_export_import_round_trip(self):
        self.save(limit=600, secs=150, warns=1, reserved=False, alert=True)
        meta = dict(self.inst.meta["ping"])
        data = D.export_server_data()
        self.assertEqual(data["server_meta"]["ping"], meta)
        self.assertIn("ping", D.EXPORT_META_KEYS)
        self.assertIn("ping.txt", D.GAMES_SKIP)
        self.assertFalse(D.games_name_ok("ping.txt"))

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
        self.assertEqual(self.inst.meta["ping"], meta)
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=600\nsecs=150\nwarns=1\nreserved=off\n",
                         "the import rebuilds ping.txt")
        # damaged values fall back to the defaults
        imp(dict(data["server_meta"], ping={"on": True, "limit": 5, "secs": "x", "warns": True, "reserved": "no", "alert": "yes"}))
        self.assertEqual(self.inst.meta["ping"], dict(D.PING_DEFAULTS, on=True))
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=300\nsecs=60\nwarns=2\nreserved=on\n")
        imp(dict(data["server_meta"], ping="garbage"))
        self.assertFalse(D.ping_cfg(self.inst)["on"])
        self.assertIn("on=off", read(pfile(self.inst)))
        # an import without ping settings on a server that never had them: still no file
        self.clean(self.inst)
        imp({k: v for k, v in data["server_meta"].items() if k != "ping"})
        self.assertFalse(os.path.exists(pfile(self.inst)))
        self.assertNotIn("ping", self.inst.meta)
        # an import whose settings are off on a server that never had the file: no file either
        imp(dict(data["server_meta"], ping=dict(meta, on=False)))
        self.assertFalse(os.path.exists(pfile(self.inst)))
        # an old export (only restart and rotation, before 1.22) leaves the settings and ping.txt alone
        self.save()
        before = read(pfile(self.inst))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("easyserver-export.json", json.dumps({"server_meta": {"restart": {}}}))
        with mock.patch.object(D, "write_ping", wraps=D.write_ping) as w, zipfile.ZipFile(buf) as z:
            D.import_server_data(z, z.namelist(), {"skipped": [], "data": []})
        self.assertEqual(w.call_count, 0, "the setting didn't come back: ping.txt is not rebuilt")
        self.assertEqual(read(pfile(self.inst)), before)
        self.assertTrue(D.ping_cfg(self.inst)["on"])
        # a 1.26 export (no "ping" in it) replaces the settings: off, and the file that is there says so
        imp({k: v for k, v in data["server_meta"].items() if k != "ping"})
        self.assertNotIn("ping", self.inst.meta)
        self.assertIn("on=off\n", read(pfile(self.inst)))

    def test_on_off_notification(self):
        def mine(title):
            return [x for x in D.APP.notifier.items if x["title"].endswith(title)]
        on0, off0 = len(mine("High-ping kick turned on")), len(mine("High-ping kick turned off"))
        self.save(limit=350)
        on = mine("High-ping kick turned on")
        self.assertEqual(len(on), on0 + 1)
        self.assertEqual(on[0]["message"], "Players whose ping stays over 350 ms now leave %s." % self.inst.name)
        self.assertEqual(on[0]["kind"], "server")
        self.save(limit=400)                          # still on: no second notification
        self.assertEqual(len(mine("High-ping kick turned on")), on0 + 1)
        self.save(on=False)
        off = mine("High-ping kick turned off")
        self.assertEqual(len(off), off0 + 1)
        self.assertEqual(off[0]["message"], "%s no longer drops players with high ping." % self.inst.name)
        for x in mine("High-ping kick turned on") + mine("High-ping kick turned off"):
            self.assertEqual(x["delivery"], [], "never sent out")
        with mock.patch.object(D.APP.notifier, "add", wraps=D.APP.notifier.add) as add:
            self.save()
        self.assertEqual(add.call_count, 1)
        self.assertIs(add.call_args.kwargs.get("send"), False)


class Events(PingBase):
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
        return [c for c in add.call_args_list if c.args[0] == "moderation" and "high ping" in c.args[1]]

    def test_drops_become_an_activity_line_and_one_notification(self):
        self.save(alert=False)
        t = D.now()
        calls = self.run_pass({"t": t, "ev": "pingkick", "name": "Laggy", "ms": 420, "limit": 300},
                              {"t": t, "ev": "pingkick", "name": "Sl[o]w\x07", "ms": "x", "limit": 1e999},
                              {"t": t, "ev": "pingoff", "why": "server"})
        self.assertEqual(len(calls), 1, calls)
        c = calls[0]
        self.assertEqual(c.args[1], "2 players left because of high ping")
        self.assertTrue(c.args[2].startswith("Dropped for high ping: Laggy, "), c.args[2])
        self.assertTrue(c.args[2].endswith(". They can join again any time."), c.args[2])
        self.assertNotIn("\x07", c.args[2])
        self.assertEqual(c.args[3], "info")
        self.assertIs(c.kwargs.get("send"), False)
        acts = [a for a in self.activity() if a["who"] == "High-ping kick" and a["t"] >= t]
        self.assertIn("Dropped Laggy (ping about 420 ms, limit 300 ms)", [a["action"] for a in acts])
        self.assertTrue(any(a["action"].endswith("(ping about 0 ms, limit 0 ms)") for a in acts), acts)
        self.assertEqual(len(acts), 2, "one line per drop, none for pingoff")
        self.assertTrue(all(a["via"] == "game" and a["server"] == "main" for a in acts))
        self.assertFalse(any(a["action"].startswith("/kick") for a in self.activity() if a["t"] >= t),
                         "a high-ping drop is not a moderator's kick")
        # with the alert box ticked the one notification is sent out (Notifier.add checks the Moderation switch)
        self.save(alert=True)
        calls = self.run_pass({"t": D.now(), "ev": "pingkick", "name": "Faraway", "ms": 800, "limit": 500})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[1], "Faraway left because of high ping")
        self.assertIs(calls[0].kwargs.get("send"), True)

    def test_each_drop_is_read_once_and_a_hostile_name_stays_plain(self):
        """Review (wave 2): a second pass over the same events.log adds no second line or alert, and a player name
        with HTML, a Discord link or @everyone reaches the log and the alert only as plain cleaned text."""
        self.save(alert=True)
        S = D.APP._monitor_init(self.inst)
        t = D.now()
        add_events(self.inst, {"t": t, "ev": "pingkick", "name": "<b>x</b> [free](http://evil.example) @everyone",
                               "ms": True, "limit": 300})
        with mock.patch.object(D.APP.notifier, "add") as add:
            D.APP._monitor_one(self.inst, S)
            D.APP._monitor_one(self.inst, S)
        calls = [c for c in add.call_args_list if c.args[0] == "moderation" and "high ping" in c.args[1]]
        self.assertEqual(len(calls), 1, calls)
        for text in (calls[0].args[1], calls[0].args[2]):
            for bad in ("<b>", "](", "@everyone"):
                self.assertNotIn(bad, text)
        acts = [a for a in self.activity() if a["who"] == "High-ping kick" and a["t"] >= t and "evil" in a["action"]]
        self.assertEqual(len(acts), 1, acts)
        self.assertEqual(acts[0]["action"], "Dropped bxb freehttpevil.example everyone (ping about 0 ms, limit 300 ms)",
                         "True is no ping")

    def test_many_drops_keep_twenty_names(self):
        t = D.now()
        calls = self.run_pass(*[{"t": t, "ev": "pingkick", "name": "P%d" % i, "ms": 500, "limit": 300} for i in range(25)])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[1], "25 players left because of high ping")
        self.assertIn("P19.", calls[0].args[2])
        self.assertNotIn("P20", calls[0].args[2])

    def test_pingoff_alone_gives_no_notification_and_afk_stays_apart(self):
        t = D.now()
        self.assertEqual(self.run_pass({"t": t, "ev": "pingoff", "why": "server"}), [])
        calls = self.run_pass({"t": D.now(), "ev": "afkkick", "name": "Away", "mins": 10})
        self.assertEqual(calls, [], "an AFK drop is not a high-ping drop")


class PlayersPagePing(PingBase):
    def setUp(self):
        super().setUp()
        self.online = os.path.join(self.inst.STATS_DIR, "online.json")
        keep_file(self, self.online)

    def put(self, obj):
        with open(self.online, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def bans(self, client=None):
        st, r, _ = (client or self.c).call("/api/bans")
        self.assertEqual(st, 200, r)
        return r

    def test_pings_from_a_fresh_file_only(self):
        self.put({"t": D.now(), "players": ["Ann", "Bob", "Cat"], "pings": {"Ann": 85, "Bob": 420}})
        r = self.bans()
        self.assertEqual(r["pings"], {"Ann": 85, "Bob": 420})
        self.assertEqual(r["online"], ["Ann", "Bob", "Cat"], "the players list is read as before")
        self.assertIsNone(r["ping_limit"], "the kick is off: no limit to colour by")
        self.save(limit=400)
        self.assertEqual(self.bans()["ping_limit"], 400)
        self.save(on=False, limit=400)
        self.assertIsNone(self.bans()["ping_limit"])
        self.put({"t": D.now() - 600, "players": ["Ann"], "pings": {"Ann": 85}})
        self.assertEqual(self.bans()["pings"], {}, "a stale file shows no pings")
        self.put({"t": D.now() + 3600, "players": ["Ann"], "pings": {"Ann": 85}})
        self.assertEqual(self.bans()["pings"], {}, "a time in the future is not trusted")
        os.remove(self.online)
        self.assertEqual(self.bans()["pings"], {})

    def test_bad_values_are_dropped(self):
        long = "N" * 100
        self.put('{"t": %d, "players": ["Ann"], "pings": {"Ann": 85, "Txt": "90", "Neg": -1, "Flt": 85.5, '
                 '"Big": 10000, "Inf": 1e999, "Bool": true, "Nul": null, "Lst": [1], "Ok0": 0, "Max": 9999, "": 5, '
                 '"%s": 120}}' % (D.now(), long))
        p = self.bans()["pings"]
        self.assertEqual(p, {"Ann": 85, "Ok0": 0, "Max": 9999, "N" * 64: 120})
        for bad in ([["Ann", 85]], "text", 85, None, {"Ann": {"ms": 85}}):
            self.put({"t": D.now(), "players": ["Ann"], "pings": bad})
            self.assertEqual(self.bans()["pings"], {}, bad)
        self.put([1, 2, 3])
        self.assertEqual(self.bans()["pings"], {})
        self.put("not json at all")
        self.assertEqual(self.bans()["pings"], {})
        self.put({"t": D.now(), "players": [], "pings": {"P%d" % i: i for i in range(500)}})
        self.assertEqual(len(self.bans()["pings"]), 200, "at most 200")
        self.put({"t": D.now(), "players": ["Ann"]})          # an old plugin (1.26) writes no pings
        self.assertEqual(self.bans()["pings"], {})


class SecondServer(PingBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = os.path.join(D.SERVERS_DIR, SECOND)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Second"\nPort = 30821\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[SECOND] = D.Instance(SECOND, {"name": "Second"})
        cls.two = D.INSTANCES[SECOND]

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop(SECOND, None)
        shutil.rmtree(os.path.join(D.SERVERS_DIR, SECOND), ignore_errors=True)
        super().tearDownClass()

    def test_each_server_keeps_its_own_settings_and_file(self):
        self.save()
        self.assertTrue(os.path.exists(pfile(self.inst)))
        self.assertFalse(os.path.exists(pfile(self.two)))
        self.assertNotIn("ping", self.two.meta)
        D.use_server(SECOND)
        S = D.APP._monitor_init(self.two)
        S["maint_next"] = 0
        D.APP._monitor_one(self.two, S)
        self.assertFalse(os.path.exists(pfile(self.two)), "the upkeep never creates the file")
        st, r, _ = self.get(**{"X-ES-Server": SECOND})
        self.assertEqual((st, r["on"], r["plugin"]), (200, False, False))
        self.assertFalse(os.path.exists(pfile(self.two)))
        st, r, _ = self.c.call("/api/pingkick", {"on": True, "limit": 700}, headers={"X-ES-Server": SECOND})
        self.assertEqual(st, 200, r)
        self.assertEqual(read(pfile(self.two)), HEADER + "on=on\nlimit=700\nsecs=60\nwarns=2\nreserved=on\n")
        self.assertEqual(read(pfile(self.inst)), HEADER + "on=on\nlimit=300\nsecs=60\nwarns=2\nreserved=on\n")
        self.assertEqual(self.c.call("/api/bans", headers={"X-ES-Server": SECOND})[1]["ping_limit"], 700)
        D.use_server("main")
        self.assertEqual(self.c.call("/api/bans")[1]["ping_limit"], 300)
        self.clean(self.two)


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(PingBase):
    def add(self, name, role, **extra):
        self.c.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.c.call("/api/users", dict({"action": "add", "name": name, "role": role, "password": name + "-password-1"}, **extra))
        self.assertEqual(st, 200, d)
        self.addCleanup(self.c.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_who_may_read_and_save(self):
        viewer = self.add("pingview", "viewer")
        st, r, _ = self.get(viewer)
        self.assertEqual(st, 200, r)
        self.assertEqual(r["on"], False)
        self.assertIn("pings", viewer.call("/api/bans")[1], "viewers see the pings on the Players page")
        self.save(viewer, expect=403)
        mod = self.add("pingmod", "moderator")
        self.assertEqual(self.get(mod)[0], 200)
        self.save(mod, expect=403)
        self.assertFalse(os.path.exists(pfile(self.inst)))
        self.assertNotIn("ping", self.inst.meta)
        D.save_roles([{"id": "c_pingconf1", "name": "Configer", "perms": ["config"]},
                      {"id": "c_pingplay1", "name": "Marshal", "perms": ["players"]}])
        marshal = self.add("pingmarshal", "c_pingplay1")
        self.assertEqual(self.get(marshal)[0], 200)
        self.save(marshal, expect=403)
        self.assertFalse(os.path.exists(pfile(self.inst)))
        admin = self.add("pingadmin", "admin")
        self.save(admin, limit=250)
        self.assertEqual(self.inst.meta["ping"]["limit"], 250)
        conf = self.add("pingconf", "c_pingconf1")
        self.save(conf)
        self.assertIn("on=on", read(pfile(self.inst)))
        good = conf.csrf
        conf.csrf = ""
        self.assertEqual(conf.call("/api/pingkick", {"on": False})[0], 403)
        conf.csrf = good
        self.assertTrue(D.ping_cfg(self.inst)["on"])

    def test_account_limited_to_another_server(self):
        """An admin of only some servers can't read or change a server it has no access to."""
        two = "ping3"
        d = os.path.join(D.SERVERS_DIR, two)
        os.makedirs(os.path.join(d, "Resources/Server/EasyServerStats"), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Third"\nPort = 30823\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[two] = D.Instance(two, {"name": "Third"})

        def gone():
            with D.LOCK:
                D.INSTANCES.pop(two, None)
            shutil.rmtree(d, ignore_errors=True)
        self.addCleanup(gone)
        c = self.add("pingonly", "viewer", servers={two: "admin"})
        st, r, _ = c.call("/api/pingkick", {"on": True, "limit": 300, "secs": 60, "warns": 2}, headers={"X-ES-Server": two})
        self.assertEqual(st, 200, r)
        self.assertTrue(os.path.exists(os.path.join(D.INSTANCES[two].STATS_DIR, "ping.txt")))
        st, r, _ = c.call("/api/pingkick", {"on": True}, headers={"X-ES-Server": "main"})
        self.assertEqual(st, 403, r)
        self.assertEqual(c.call("/api/pingkick", headers={"X-ES-Server": "main"})[0], 403)
        self.assertNotIn("ping", self.inst.meta)
        self.assertFalse(os.path.exists(pfile(self.inst)))


if __name__ == "__main__":
    unittest.main()
