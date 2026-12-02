"""Reserved places (1.23), dashboard side: the settings, reserved.txt and when it is written, the routes and who may
use them, the team and Discord-role names, export/import, the Overview field and the analytics clamp.

The HTTP tests with extra team accounts run on Linux; ES_HTTP_TESTS=1 runs them on Windows too. No network: Discord
data is written straight into D.DLINKS_FILE and the Discord API is mocked."""
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
import zipfile
from unittest import mock

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
GUILD = "123456"
SECOND = "rsv2"


def rfile(inst):
    return os.path.join(inst.STATS_DIR, "reserved.txt")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class ReservedBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]
        cls.dir = tempfile.mkdtemp(prefix="es-reserved-")
        cls.patches = [mock.patch.object(D, "USERS_FILE", os.path.join(cls.dir, "users.json")),
                       mock.patch.object(D, "ROLES_FILE", os.path.join(cls.dir, "roles.json"))]
        for p in cls.patches:
            p.start()
        cls.settings_before = {k: D.APP.settings.get(k) for k in ("discord_bot", "discord_bot_guild")}
        D.APP.settings.update({"discord_bot": True, "discord_bot_guild": GUILD})

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        D.APP.settings.update(cls.settings_before)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        D.use_server("main")
        self.clean(self.inst)
        D.write_json(D.DLINKS_FILE, {})
        D.save_users([])
        self.addCleanup(self.clean, self.inst)
        self.addCleanup(D.write_json, D.DLINKS_FILE, {})
        self.addCleanup(D.use_server, "main")

    @staticmethod
    def clean(inst):
        D.set_server_meta(inst.id, reserved=None)
        try:
            os.remove(rfile(inst))
        except OSError:
            pass

    def get(self, client=None, **h):
        return (client or self.c).call("/api/reserved", headers=h or None)

    def save(self, client=None, expect=200, **b):
        body = dict({"on": True, "places": 2, "admins": True, "team": True, "friends": [], "role": ""}, **b)
        st, r, _ = (client or self.c).call("/api/reserved", body)
        self.assertEqual(st, expect, r)
        return r


class Settings(ReservedBase):
    # 1
    def test_fresh_server_defaults_and_no_file(self):
        st, r, _ = self.get()
        self.assertEqual(st, 200, r)
        self.assertEqual({k: r[k] for k in ("on", "places", "admins", "team", "friends", "role")},
                         {"on": False, "places": 2, "admins": True, "team": True, "friends": [], "role": ""})
        self.assertEqual(r["max"], D.APP.max_players())
        self.assertEqual(r["used_7d"], 0)
        self.assertIs(r["container"], False)
        self.assertTrue(r["plugin"])
        for k in ("admins", "team", "friends", "discord", "total"):
            self.assertIn(k, r["counts"])
        self.assertFalse(os.path.exists(rfile(self.inst)), "a GET must not write the file")
        self.assertNotIn("reserved", self.inst.meta, "a GET must not save settings")
        self.save(on=False, friends=["Bazsi"])
        self.assertFalse(os.path.exists(rfile(self.inst)), "off and never on: no file")
        self.assertFalse(D.write_reserved(self.inst))
        D.write_reserved_all()
        self.assertFalse(os.path.exists(rfile(self.inst)))

    # 2
    def test_on_writes_the_file_off_writes_on_off(self):
        r = self.save(friends=["Bazsi", "Dani", "bazsi"], places=2)
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertEqual(read(rfile(self.inst)),
                         "# Managed by the BeamMP EasyServer dashboard (Config -> Reserved places).\n"
                         "on=on\nplaces=2\nadmins=on\nname=Bazsi\nname=Dani\n")
        self.assertNotIn("max=", read(rfile(self.inst)))
        self.assertEqual(self.inst.meta["reserved"], {"on": True, "places": 2, "admins": True, "team": True,
                                                       "friends": ["Bazsi", "Dani"], "role": ""})
        n = [x for x in D.APP.notifier.items if x["title"].endswith("Reserved places turned on")]
        self.assertTrue(n and "2 extra places are kept for" in n[0]["message"], n[:1])
        self.assertEqual(self.get()[1]["counts"]["friends"], 2)
        r = self.save(on=False, friends=["Bazsi", "Dani"], admins=False)
        self.assertEqual(r["note"], "Saved - works right away, no restart needed. Players already online stay connected.")
        self.assertEqual(read(rfile(self.inst)),
                         "# Managed by the BeamMP EasyServer dashboard (Config -> Reserved places).\n"
                         "on=off\nplaces=2\nadmins=off\n")
        self.assertTrue(any(x["title"].endswith("Reserved places turned off") for x in D.APP.notifier.items))
        self.assertTrue(all(not x["delivery"] for x in D.APP.notifier.items if "Reserved places" in x["title"]))

    def test_activity_label_and_route_tables(self):
        self.assertEqual(D.ACTION_LABELS["/api/reserved"], "Changed reserved places")
        self.assertIn("/api/reserved", D.MOD_GET)
        self.assertEqual(D._PG_EXACT["/api/reserved"], "players")
        self.assertEqual(D.required_role("GET", "/api/reserved"), "moderator")
        self.assertEqual(D.required_role("POST", "/api/reserved"), "admin")
        self.assertNotIn("/api/reserved", D.CONTAINER_OFF)

    def test_post_needs_csrf(self):
        good = self.c.csrf
        try:
            self.c.csrf = ""
            self.assertEqual(self.c.call("/api/reserved", {"on": True, "friends": ["Bazsi"]})[0], 403)
        finally:
            self.c.csrf = good
        self.assertFalse(os.path.exists(rfile(self.inst)))
        self.assertEqual(Client(self.base).call("/api/reserved")[0], 401)

    # 4
    def test_validation(self):
        for places in (0, 6, "x", "2", True, None, 2.5):
            r = self.save(expect=400, places=places)
            self.assertEqual(r["error"], "Pick between 1 and 5 places", places)
        r = self.save(expect=400, friends=["P%d" % i for i in range(201)])
        self.assertEqual(r["error"], "The friends list can hold at most 200 names")
        self.save(expect=200, on=False, friends=["P%d" % i for i in range(200)])
        self.clean(self.inst)
        r = self.save(expect=400, friends=["ok", "bad#name"])
        self.assertEqual(r["error"], "\"bad#name\" is not a valid player name")
        r = self.save(expect=400, friends=["bad\nname"])          # a list item with a line break
        self.assertIn("is not a valid player name", r["error"])
        r = self.save(expect=400, friends=["é" * 40])               # 80 bytes: the plugin skips names over 64
        self.assertIn("is not a valid player name", r["error"])
        for role in ("abc", "1234", "1" * 26, GUILD):
            self.assertEqual(self.save(expect=400, role=role)["error"], "Pick a role from the list", role)
        D.APP.settings.update({"discord_bot": False})
        try:
            self.assertEqual(self.save(expect=400, role="99999")["error"],
                             "Set up the Discord bot first (Settings → Discord bot) to use a role")
        finally:
            D.APP.settings.update({"discord_bot": True})
        r = self.save(expect=400, admins=False, team=False, friends=[], role="")
        self.assertEqual(r["error"], "Nobody would get a reserved place - tick a group, add a friend or pick a role first")
        self.save(expect=200, on=False, admins=False, team=False, friends=[], role="")   # off with nobody is fine
        self.assertFalse(os.path.exists(rfile(self.inst)), "nothing valid was ever turned on")
        self.save(expect=200, admins=False, team=False, role="99999")                   # a role alone is somebody

    def test_review_fixes(self):
        # a friend whose name starts with "mode" is a real name here (the allow-list refuses it for its own file format)
        self.save(friends=["Modest", "ModeRacer"])
        self.assertIn("name=Modest\nname=ModeRacer\n", read(rfile(self.inst)))
        # a role saved while the bot was set up doesn't stop turning the feature off once the bot is gone
        self.save(admins=False, team=False, role="99999")
        D.APP.settings.update({"discord_bot": False})
        try:
            self.assertEqual(self.save(expect=400, admins=False, team=False, role="99999")["error"],
                             "Set up the Discord bot first (Settings → Discord bot) to use a role")
            self.save(on=False, admins=False, team=False, role="99999")
            self.assertIn("on=off\n", read(rfile(self.inst)))
            self.assertEqual(self.save(expect=400, on=False, role="88888")["error"],
                             "Set up the Discord bot first (Settings → Discord bot) to use a role")
        finally:
            D.APP.settings.update({"discord_bot": True})
        # names that only differ in non-ASCII case are different names to the plugin (Lua lower-cases A-Z only)
        self.save(friends=["Élan", "élan", "ÉLAN"])
        text = read(rfile(self.inst))
        self.assertIn("name=Élan\n", text)
        self.assertIn("name=élan\n", text)
        self.assertNotIn("name=ÉLAN\n", text)          # same as Élan for Lua: L-A-N lower-case, É stays
        self.assertEqual(self.inst.meta["reserved"]["friends"], ["Élan", "élan"],
                         "the friends list drops case duplicates like the allow-list")

    def test_writers_do_not_collide(self):
        import threading
        self.save(friends=["Bazsi"])
        errs = []

        def run():
            try:
                for _ in range(15):
                    D.write_reserved(self.inst)
                    D.write_reserved_all()
            except Exception as e:      # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=run) for _ in range(4)]
        for th in ts:
            th.start()
        for i in range(10):
            self.save(friends=["Bazsi", "F%d" % i])
        for th in ts:
            th.join()
        self.assertEqual(errs, [])
        self.assertTrue(read(rfile(self.inst)).endswith("name=Bazsi\nname=F9\n"), "the newest save is in the file")

    def test_damaged_meta_falls_back(self):
        D.set_server_meta("main", reserved={"on": "yes", "places": 9, "admins": "x", "team": None,
                                            "friends": ["Ok", 5, "bad\nline", "# no"], "role": "drop table"})
        self.assertEqual(D.reserved_cfg(self.inst), {"on": False, "places": 2, "admins": True, "team": True,
                                                     "friends": ["Ok"], "role": ""})
        D.set_server_meta("main", reserved="nonsense")
        self.assertEqual(D.reserved_cfg(self.inst)["on"], False)
        # a friend saved with a line break straight into servers.json never reaches the file as its own line
        D.set_server_meta("main", reserved={"on": True, "friends": ["A", "B\nplaces=5"]})
        D.write_reserved(self.inst)
        self.assertEqual(read(rfile(self.inst)).count("places="), 1)
        self.assertIn("places=2\n", read(rfile(self.inst)))

    # 5
    def test_discord_role_names(self):
        D.write_json(D.DLINKS_FILE, {
            "dana": {"name": "Dana", "uid": "1", "member": True, "roles": ["99999"]},
            "eve": {"name": "Eve", "uid": "2", "member": True, "roles": ["11111"]},
            "fay": {"name": "Fay", "uid": "3", "member": False, "roles": ["99999"]},
            "gus": {"name": "Gus", "uid": "4", "roles": ["99999"]},                 # never checked: no "member" key
            "hal": {"name": "Hal", "uid": "5", "member": True, "roles": "99999-and-more"}})
        self.save(admins=False, team=False, role="99999")
        text = read(rfile(self.inst))
        self.assertIn("name=Dana\n", text)
        for n in ("Eve", "Fay", "Gus", "Hal"):
            self.assertNotIn("name=%s\n" % n, text)
        self.assertEqual(self.get()[1]["counts"]["discord"], 1)
        # a link that changes (Discord members only's write_dgate_all) rewrites reserved.txt too
        links = D.dlinks()
        links["eve"]["roles"] = ["99999"]
        D.write_json(D.DLINKS_FILE, links)
        D.write_dgate_all()
        self.assertIn("name=Eve\n", read(rfile(self.inst)))

    def test_recheck_runs_for_a_reserved_role_with_the_gate_off(self):
        self.inst.meta.pop("discord_gate", None)
        D.write_json(D.DLINKS_FILE, {"dana": {"name": "Dana", "uid": "1", "member": True, "roles": ["99999"]}})
        calls = []

        def api(method, path, token=None, body=None, timeout=20):
            calls.append(path)
            raise urllib.error.HTTPError(path, 404, "Unknown Member", {}, None)
        with mock.patch.object(D, "discord_api", api), mock.patch.object(D.time, "sleep", lambda s: None):
            D.APP.bot.recheck_links("token")
            self.assertEqual(calls, [], "nothing uses the links: no Discord calls")
            self.save(admins=False, team=False, role="99999")
            self.assertIn("name=Dana", read(rfile(self.inst)))
            D.APP.bot.recheck_links("token")
        self.assertEqual(calls, ["/guilds/%s/members/1" % GUILD])
        self.assertFalse(D.dlinks()["dana"]["member"])
        self.assertNotIn("name=Dana", read(rfile(self.inst)), "left the Discord: no reserved place any more")
        # reserved places on but without a role: no Discord calls either
        calls.clear()
        self.save(admins=True, team=False, role="")
        with mock.patch.object(D, "discord_api", api), mock.patch.object(D.time, "sleep", lambda s: None):
            D.APP.bot.recheck_links("token")
        self.assertEqual(calls, [])

    # 6
    def test_team_names(self):
        D.write_json(D.DLINKS_FILE, {
            "adam": {"name": "Adam", "uid": "900000000000000101", "member": True, "roles": []},
            "mona": {"name": "Mona", "uid": "900000000000000102", "member": True, "roles": []},
            "vic": {"name": "Vic", "uid": "900000000000000103", "member": True, "roles": []},
            "otto": {"name": "Otto", "uid": "900000000000000104", "member": True, "roles": []},
            "cus": {"name": "Cus", "uid": "900000000000000105", "member": True, "roles": []},
            "dis": {"name": "Dis", "uid": "900000000000000106", "member": True, "roles": []}})
        D.save_users([
            {"name": "adam1", "role": "admin", "pw": "x", "discord": {"id": "900000000000000101", "name": "adam_dc"}},
            {"name": "mona1", "role": "moderator", "pw": "x", "discord": {"id": "900000000000000102"}},
            {"name": "vic1", "role": "viewer", "pw": "x", "discord": {"id": "900000000000000103"}},
            {"name": "otto1", "role": "viewer", "servers": {SECOND: "admin"}, "pw": "x", "discord": {"id": "900000000000000104"}},
            {"name": "cus1", "role": "c_abcdef12", "pw": "x", "discord": {"id": "900000000000000105"}},
            {"name": "dis1", "role": "admin", "pw": "x", "disabled": True, "discord": {"id": "900000000000000106"}},
            {"name": "nolink", "role": "admin", "pw": "x"}])
        g = D.reserved_names(self.inst, dict(D.reserved_cfg(self.inst), team=True))
        self.assertEqual(sorted(g["team"]), ["Adam", "Mona"])
        self.save(friends=["adam"])
        text = read(rfile(self.inst))
        self.assertEqual(text.count("name="), 2, text)            # Adam once (case-insensitive), Mona
        self.assertIn("name=adam\n", text)
        self.assertIn("name=Mona\n", text)
        r = self.get()[1]
        self.assertEqual(sorted(r["team_names"]), ["Adam", "Mona"])
        self.assertEqual(r["counts"]["team"], 2)
        self.save(friends=[], team=False)
        self.assertNotIn("name=", read(rfile(self.inst)))
        self.assertEqual(self.get()[1]["counts"]["team"], 2, "the count shows who would come with the box ticked")

    def test_total_counts_admins_once(self):
        had = os.path.exists(self.inst.MOD_FILE)
        before = D.shared_read(self.inst.MOD_FILE)
        self.addCleanup(lambda: D.shared_write(self.inst.MOD_FILE, before) if had else os.remove(self.inst.MOD_FILE))
        D.shared_write(self.inst.MOD_FILE, before + "\nadmins=Boss,Bazsi\n")
        self.save(friends=["bazsi", "Dani"])
        c = self.get()[1]["counts"]
        self.assertEqual((c["admins"], c["friends"], c["total"]), (2, 2, 3))
        self.save(friends=["bazsi", "Dani"], admins=False)
        self.assertEqual(self.get()[1]["counts"]["total"], 2)

    # 7
    def test_config_change_leaves_the_file(self):
        text = D.APP.read_config_text()
        self.addCleanup(D.APP.write_config_text, text)
        D.APP.write_config_text(text.replace("MaxPlayers = 8", "MaxPlayers = 12"))
        self.assertFalse(os.path.exists(rfile(self.inst)), "never on: no file")
        self.save(friends=["Bazsi"])
        before = read(rfile(self.inst))
        D.APP.write_config_text(text.replace("MaxPlayers = 8", "MaxPlayers = 10"))
        self.assertEqual(read(rfile(self.inst)), before)
        self.assertNotIn("max=", before)
        self.assertEqual(self.get()[1]["max"], 10)

    # 8
    def test_upkeep_skips_an_unchanged_file_and_runs_with_players_online(self):
        self.save(friends=["Bazsi"])
        path = rfile(self.inst)
        old = os.path.getmtime(path) - 100
        os.utime(path, (old, old))
        self.assertFalse(D.write_reserved(self.inst))
        self.assertEqual(os.path.getmtime(path), old, "unchanged text: the file is not touched")
        online = os.path.join(self.inst.STATS_DIR, "online.json")
        D.write_json(online, {"t": D.now(), "players": ["Alice", "Bob"]})
        self.addCleanup(lambda: os.path.exists(online) and os.remove(online))
        self.assertTrue(D.online_names())
        cfg = dict(D.reserved_cfg(self.inst), friends=["Bazsi", "Newfriend"])
        self.inst.meta["reserved"] = cfg                     # saved straight into the settings, no route
        S = D.APP._monitor_init(self.inst)
        S["maint_next"] = 0
        with mock.patch.object(D, "light_sync") as light, mock.patch.object(D, "ensure_tools_mod") as tools:
            D.APP._monitor_one(self.inst, S)
        self.assertIn("name=Newfriend\n", read(path))
        light.assert_not_called()
        tools.assert_not_called()
        self.assertGreater(S["maint_next"], D.now())

    # 8c
    def test_full_refusal_in_the_profile(self):
        with open(os.path.join(self.inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": D.now(), "ev": "refused", "name": "Fullguy", "why": "full"}) + "\n")
        hist = D.player_profile("fullguy")["history"]
        self.assertTrue(any(h["ev"] == "refused" and h.get("why") == "full" for h in hist), hist)
        self.assertNotIn("reserved", D.PROFILE_EVENTS)

    def test_used_7d(self):
        p = os.path.join(self.inst.STATS_DIR, "events.log")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": D.now() - 60, "ev": "reserved", "name": "Bazsi", "n": 8, "max": 8}) + "\n")
            f.write(json.dumps({"t": D.now() - 8 * 86400, "ev": "reserved", "name": "Old", "n": 8, "max": 8}) + "\n")
        self.assertGreaterEqual(self.get()[1]["used_7d"], 1)
        self.assertFalse(os.path.exists(rfile(self.inst)))

    # 14
    def test_overview_field(self):
        self.assertEqual(self.c.call("/api/overview")[1]["reserved"], 0)
        self.save(friends=["Bazsi"], places=3)
        self.assertEqual(self.c.call("/api/overview")[1]["reserved"], 3)
        self.save(on=False, friends=["Bazsi"], places=3)
        self.assertEqual(self.c.call("/api/overview")[1]["reserved"], 0)

    # 9
    def test_export_import_round_trip(self):
        self.save(friends=["Bazsi", "Dani"], places=3, admins=False, role="99999")
        meta = json.loads(json.dumps(self.inst.meta["reserved"]))
        data = D.export_server_data()
        self.assertEqual(data["server_meta"]["reserved"], meta)
        self.assertIn("reserved.txt", D.GAMES_SKIP)
        self.assertFalse(D.games_name_ok("reserved.txt"))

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
        self.assertEqual(self.inst.meta["reserved"], meta)
        self.assertIn("name=Bazsi\n", read(rfile(self.inst)), "the import rebuilds reserved.txt")
        # damaged values fall back safely
        imp(dict(data["server_meta"], reserved={"on": True, "places": 99, "admins": "yes", "team": False,
                                                 "friends": ["ok", "bad#"], "role": "x"}))
        r = self.inst.meta["reserved"]
        self.assertEqual((r["on"], r["places"], r["admins"], r["team"], r["friends"], r["role"]), (True, 2, True, False, [], ""))
        imp(dict(data["server_meta"], reserved={"on": True, "admins": False, "team": False, "friends": [], "role": GUILD}))
        self.assertEqual((self.inst.meta["reserved"]["on"], self.inst.meta["reserved"]["role"]), (False, ""),
                         "on with nobody (or @everyone) is never imported as on")
        imp(dict(data["server_meta"], reserved="garbage"))
        self.assertFalse(D.reserved_cfg(self.inst)["on"])
        self.assertIn("on=off", read(rfile(self.inst)))
        # an import that has no reserved settings on a server that never had them: still no file
        self.clean(self.inst)
        imp({k: v for k, v in data["server_meta"].items() if k != "reserved"})
        self.assertFalse(os.path.exists(rfile(self.inst)))


class SecondServer(ReservedBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = os.path.join(D.SERVERS_DIR, SECOND)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Second"\nPort = 30818\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[SECOND] = D.Instance(SECOND, {"name": "Second"})
        cls.two = D.INSTANCES[SECOND]

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop(SECOND, None)
        shutil.rmtree(os.path.join(D.SERVERS_DIR, SECOND), ignore_errors=True)
        super().tearDownClass()

    # 12
    def test_saving_main_writes_nothing_for_the_other_server(self):
        self.save(friends=["Bazsi"])
        self.assertTrue(os.path.exists(rfile(self.inst)))
        self.assertFalse(os.path.exists(rfile(self.two)))
        D.write_dgate_all()
        D.write_reserved_all()
        self.assertFalse(os.path.exists(rfile(self.two)))
        D.use_server(SECOND)
        S = D.APP._monitor_init(self.two)
        S["maint_next"] = 0
        D.APP._monitor_one(self.two, S)
        self.assertFalse(os.path.exists(rfile(self.two)), "the upkeep never creates the file either")
        st, r, _ = self.get(**{"X-ES-Server": SECOND})
        self.assertEqual((st, r["on"], r["max"]), (200, False, 4))
        self.assertEqual(self.c.call("/api/overview", headers={"X-ES-Server": SECOND})[1]["reserved"], 0)

    def test_team_rule_uses_the_role_on_that_server(self):
        D.write_json(D.DLINKS_FILE, {"otto": {"name": "Otto", "uid": "900000000000000104", "member": True, "roles": []}})
        D.save_users([{"name": "otto1", "role": "viewer", "servers": {SECOND: "moderator"}, "pw": "x", "discord": {"id": "900000000000000104"}}])
        self.assertEqual(D.reserved_names(self.two, dict(D.reserved_cfg(self.two), team=True))["team"], ["Otto"])
        self.assertEqual(D.reserved_names(self.inst, dict(D.reserved_cfg(self.inst), team=True))["team"], [])

    # 13
    def test_analytics_utilization_never_above_100(self):
        D.use_server(SECOND)
        os.makedirs(self.two.STATS_DIR, exist_ok=True)
        t = D.now()
        with open(os.path.join(self.two.STATS_DIR, "events.log"), "w", encoding="utf-8") as f:
            for i in range(200):
                f.write(json.dumps({"t": t - 3600 * 24 + i * 300, "ev": "count", "n": 6}) + "\n")
        self.assertLessEqual(D.analytics(4)["summary"]["utilization"], 100)
        self.assertEqual(D.analytics(4)["summary"]["utilization"], 100)
        self.assertLess(D.analytics(12)["summary"]["utilization"], 100)


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(ReservedBase):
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
        viewer = self.add("rsvview", "viewer")
        self.assertEqual(self.get(viewer)[0], 403)
        self.assertEqual(self.save(viewer, expect=403, friends=["Bazsi"]).get("ok"), False)
        mod = self.add("rsvmod", "moderator")
        self.assertEqual(self.get(mod)[0], 200)
        self.save(mod, expect=403, friends=["Bazsi"])
        self.assertFalse(os.path.exists(rfile(self.inst)))
        D.save_roles([{"id": "c_rsvplay1", "name": "Marshal", "perms": ["players"]},
                      {"id": "c_rsvmaps1", "name": "Mapper", "perms": ["map", "config"]}])
        mapper = self.add("rsvmapper", "c_rsvmaps1")
        self.assertEqual(self.get(mapper)[0], 403)
        self.save(mapper, expect=403, friends=["Bazsi"])
        marshal = self.add("rsvmarshal", "c_rsvplay1")
        self.assertEqual(self.get(marshal)[0], 200)
        self.save(marshal, friends=["Bazsi"])
        self.assertIn("name=Bazsi", read(rfile(self.inst)))
        good = marshal.csrf
        marshal.csrf = ""
        self.assertEqual(marshal.call("/api/reserved", {"on": False})[0], 403)
        marshal.csrf = good
        self.assertTrue(D.reserved_cfg(self.inst)["on"])


if __name__ == "__main__":
    unittest.main()
