"""Server rules (1.24.0 rules and ban appeals), dashboard side: the settings, rules.txt and when it is written, the
version ("Ask everyone to agree again"), the counts from the plugin's rulesok.tsv, the routes and who may use them,
the 5-minute upkeep, export/import and a second server. (tests/test_rules.py is the vehicle rules.)

The HTTP tests with extra team accounts run on Linux; ES_HTTP_TESTS=1 runs them on Windows too."""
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
SECOND = "rul2"
HEADER = "# Managed by the BeamMP EasyServer dashboard (Config -> Server rules).\n"


def rfile(inst):
    return os.path.join(inst.STATS_DIR, "rules.txt")


def okfile(inst):
    return os.path.join(inst.STATS_DIR, "rulesok.tsv")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def gone(path):
    try:
        os.remove(path)
    except OSError:
        pass


class RulesBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]
        cls.dir = tempfile.mkdtemp(prefix="es-srules-")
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

    @staticmethod
    def clean(inst):
        D.set_server_meta(inst.id, rules=None)
        gone(rfile(inst))
        gone(okfile(inst))

    def get(self, client=None, **h):
        return (client or self.c).call("/api/rules", headers=h or None)

    def save(self, client=None, expect=200, **b):
        body = dict({"on": True, "strict": False, "lines": ["No ramming.", "Be nice."]}, **b)
        st, r, _ = (client or self.c).call("/api/rules", body)
        self.assertEqual(st, expect, r)
        return r


class Settings(RulesBase):
    # 1
    def test_fresh_server_defaults_and_no_file(self):
        st, r, _ = self.get()
        self.assertEqual(st, 200, r)
        self.assertEqual(r, {"on": False, "strict": False, "lines": [], "v": 0, "agreed": 0, "older": 0, "plugin": True})
        self.assertFalse(os.path.exists(rfile(self.inst)), "a GET must not write the file")
        self.assertNotIn("rules", self.inst.meta, "a GET must not save settings")
        r = self.save(on=False, lines=["No ramming."])
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertFalse(os.path.exists(rfile(self.inst)), "off and never on: no file")
        self.assertEqual(self.inst.meta["rules"], {"on": False, "strict": False, "lines": ["No ramming."], "v": 0})
        self.assertFalse(D.write_rules(self.inst))
        self.assertFalse(os.path.exists(rfile(self.inst)))
        self.assertFalse(os.path.exists(okfile(self.inst)), "the dashboard never writes rulesok.tsv")

    # 2
    def test_on_writes_the_file_off_writes_on_off(self):
        r = self.save(lines="No ramming or blocking the road.\r\n\n  Be nice in the chat.  \n", strict=True)
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertEqual(read(rfile(self.inst)), HEADER + "on=on\nv=1\nstrict=on\n"
                         "line=No ramming or blocking the road.\nline=Be nice in the chat.\n")
        self.assertEqual(self.inst.meta["rules"], {"on": True, "strict": True, "v": 1,
                                                    "lines": ["No ramming or blocking the road.", "Be nice in the chat."]})
        st, g, _ = self.get()
        self.assertEqual((g["on"], g["strict"], g["v"], g["lines"]),
                         (True, True, 1, ["No ramming or blocking the road.", "Be nice in the chat."]))
        self.save(on=False, lines=["No ramming or blocking the road.", "Be nice in the chat."])
        self.assertEqual(read(rfile(self.inst)), HEADER + "on=off\nv=1\nstrict=off\n")
        self.assertEqual(self.get()[1]["lines"], ["No ramming or blocking the road.", "Be nice in the chat."],
                         "the rules are kept in the settings while off")
        self.assertFalse(os.path.exists(okfile(self.inst)))

    def test_odd_characters_never_make_a_line_of_their_own(self):
        self.save(lines=["One\ton=off", "Two v=9", "Three\x00‮"])
        text = read(rfile(self.inst))
        self.assertEqual(text.count("\non="), 1)
        self.assertEqual(text.count("\nv="), 1)
        self.assertIn("line=One on=off\nline=Two v=9\nline=Three\n", text)
        # a rule with a line break inside a list item becomes one line
        self.save(lines=["A\nB"])
        self.assertIn("line=A B\n", read(rfile(self.inst)))

    def test_activity_label_and_route_tables(self):
        self.assertEqual(D.ACTION_LABELS["/api/rules"], "Changed the server rules")
        self.assertEqual(D._PG_EXACT["/api/rules"], "config")
        self.assertEqual(D.required_role("GET", "/api/rules"), "viewer")
        self.assertEqual(D.required_role("POST", "/api/rules"), "admin")
        self.assertIsNone(D.perm_group("GET", "/api/rules"))
        self.assertEqual(D.perm_group("POST", "/api/rules"), "config")
        self.assertNotIn("/api/rules", D.CONTAINER_OFF)
        self.assertEqual(D.api_handler_name("POST", "/api/rules"), "post_rules")

    def test_post_needs_csrf_and_a_login(self):
        good = self.c.csrf
        try:
            self.c.csrf = ""
            self.assertEqual(self.c.call("/api/rules", {"on": True, "lines": ["Be nice."]})[0], 403)
        finally:
            self.c.csrf = good
        self.assertFalse(os.path.exists(rfile(self.inst)))
        self.assertEqual(Client(self.base).call("/api/rules")[0], 401)

    # 3
    def test_validation(self):
        r = self.save(expect=400, lines=["Rule %d" % i for i in range(9)])
        self.assertEqual(r["error"], "Use at most 8 rules")
        r = self.save(expect=400, lines=["x" * 151])
        self.assertEqual(r["error"], "Each rule can have at most 150 characters")
        r = self.save(expect=400, lines=["   ", ""])
        self.assertEqual(r["error"], "Write at least one rule first")
        r = self.save(expect=400, lines=[])
        self.assertEqual(r["error"], "Write at least one rule first")
        self.assertFalse(os.path.exists(rfile(self.inst)))
        self.assertNotIn("rules", self.inst.meta)
        # the limits themselves are fine: 8 rules of 150 characters (any letters)
        self.save(lines=["é" * 150] * 8)
        self.assertEqual(read(rfile(self.inst)).count("line="), 8)
        # off with no rules is fine
        self.save(on=False, lines=[])
        self.assertIn("on=off\n", read(rfile(self.inst)))
        # odd types: not-text rules are dropped, "on" only when it is really true
        self.save(on="yes", lines=["Be nice.", 5, None])
        self.assertEqual(self.inst.meta["rules"]["lines"], ["Be nice."])
        self.assertFalse(self.inst.meta["rules"]["on"])
        # "lines" that is neither a list nor a text is no rule (never the text of a number or an object)
        r = self.save(expect=400, lines={"a": "b"})
        self.assertEqual(r["error"], "Write at least one rule first")
        self.save(on=False, lines=12345)
        self.assertEqual(self.inst.meta["rules"]["lines"], [])

    # 4
    def test_version_only_goes_up_when_asked_and_changed(self):
        self.save(lines=["A."])
        self.assertEqual(self.inst.meta["rules"]["v"], 1)
        r = self.save(lines=["A.", "B."], again=True)
        self.assertEqual(r["note"], "Saved. Everyone is asked to agree to the rules again.")
        self.assertEqual(self.inst.meta["rules"]["v"], 2)
        self.assertIn("v=2\n", read(rfile(self.inst)))
        r = self.save(lines=["A.", "B. (typo fixed)"])
        self.assertEqual(r["note"], "Saved - works right away, no restart needed.")
        self.assertEqual(self.inst.meta["rules"]["v"], 2, "changed without again: same version")
        self.save(lines=["A.", "B. (typo fixed)"], again=True)
        self.assertEqual(self.inst.meta["rules"]["v"], 2, "unchanged with again: same version")
        self.save(lines=["A.", "B. (typo fixed)"], strict=True, again=True)
        self.assertEqual(self.inst.meta["rules"]["v"], 2, "strict alone is no new version")
        self.assertIn("strict=on\n", read(rfile(self.inst)))
        # turning off and on again keeps the version
        self.save(on=False, lines=["A.", "B. (typo fixed)"])
        self.save(lines=["A.", "B. (typo fixed)"])
        self.assertEqual(self.inst.meta["rules"]["v"], 2)
        # a rule list saved while never on, then turned on: version 1
        self.clean(self.inst)
        self.save(on=False, lines=["A."], again=True)
        self.assertEqual(self.inst.meta["rules"]["v"], 0)
        self.save(lines=["A.", "C."], again=True)
        self.assertEqual(self.inst.meta["rules"]["v"], 1)

    def test_damaged_meta_falls_back(self):
        D.set_server_meta("main", rules={"on": "yes", "strict": 1, "lines": ["Ok", 5, "x" * 400, "a\nb"], "v": "3"})
        self.assertEqual(D.rules_cfg(self.inst), {"on": False, "strict": False, "lines": ["Ok", "x" * 150, "a b"], "v": 0})
        D.set_server_meta("main", rules="nonsense")
        self.assertEqual(D.rules_cfg(self.inst), {"on": False, "strict": False, "lines": [], "v": 0})
        D.set_server_meta("main", rules={"on": True, "lines": ["A"] * 20, "v": True})
        self.assertFalse(D.rules_cfg(self.inst)["on"], "on without a version: the plugin couldn't use it")
        self.assertEqual(len(D.rules_cfg(self.inst)["lines"]), 8)
        D.set_server_meta("main", rules={"on": True, "lines": [], "v": 4})
        self.assertFalse(D.rules_cfg(self.inst)["on"], "on with no rule is off")
        self.assertFalse(D.write_rules(self.inst))
        self.assertFalse(os.path.exists(rfile(self.inst)))

    # 5
    def test_counts_from_rulesok(self):
        self.save(lines=["A."])
        self.save(lines=["A.", "B."], again=True)            # v=2
        with open(okfile(self.inst), "w", encoding="utf-8", newline="") as f:
            f.write("bob\t1\t1764750000\n"            # older ...
                    "bob\t2\t1764750100\n"            # ... then agreed to v2: counts once, as agreed
                    "dave\t1\t1764750000\n"           # older only
                    "eve\t2\t1764750000\r\n"          # agreed (a CR before the line feed)
                    "frank\t2\n"                      # bad row (no time)
                    "\t2\t1764750000\n"               # bad row (no name)
                    "gus\tx\t1764750000\n"            # bad row
                    "ÉLAN\t2\t1764750000\n"
                    "Élan\t1\t1764750000\n"           # the same name for Lua (A-Z only): the last row wins: older
                    "hal\t2\t1764750000")             # no line end at the end
        r = self.get()[1]
        self.assertEqual((r["agreed"], r["older"]), (3, 2), r)          # bob, eve, hal / dave, élan
        self.assertEqual(D.rules_counts(self.inst), {"agreed": 3, "older": 2})
        before = read(okfile(self.inst))
        self.save(lines=["A.", "B."], strict=True)
        self.assertEqual(read(okfile(self.inst)), before, "the dashboard only reads rulesok.tsv")

    def test_counts_while_never_on(self):
        with open(okfile(self.inst), "w", encoding="utf-8") as f:
            f.write("bob\t1\t1764750000\n")
        self.assertEqual((self.get()[1]["agreed"], self.get()[1]["older"]), (0, 0))

    # 7
    def test_upkeep_runs_with_players_online_and_skips_an_unchanged_file(self):
        self.save(lines=["A."])
        path = rfile(self.inst)
        old = os.path.getmtime(path) - 100
        os.utime(path, (old, old))
        self.assertFalse(D.write_rules(self.inst))
        self.assertEqual(os.path.getmtime(path), old, "unchanged text: the file is not touched")
        online = os.path.join(self.inst.STATS_DIR, "online.json")
        D.write_json(online, {"t": D.now(), "players": ["Alice", "Bob"]})
        self.addCleanup(lambda: os.path.exists(online) and os.remove(online))
        self.assertTrue(D.online_names())

        def upkeep():
            S = D.APP._monitor_init(self.inst)
            S["maint_next"] = 0
            with mock.patch.object(D, "light_sync") as light, mock.patch.object(D, "ensure_tools_mod") as tools:
                D.APP._monitor_one(self.inst, S)
            light.assert_not_called()
            tools.assert_not_called()
        upkeep()
        self.assertEqual(os.path.getmtime(path), old, "the upkeep leaves an unchanged file alone")
        # a hand-edited (or lost) file is put back by the upkeep, also while players are online
        with open(path, "w", encoding="utf-8") as f:
            f.write("on=on\nv=99\nline=Hacked\n")
        upkeep()
        self.assertEqual(read(path), HEADER + "on=on\nv=1\nstrict=off\nline=A.\n")
        os.remove(path)
        upkeep()
        self.assertTrue(os.path.exists(path))

    def test_upkeep_never_creates_the_file(self):
        self.save(on=False, lines=["A."])
        S = D.APP._monitor_init(self.inst)
        S["maint_next"] = 0
        with mock.patch.object(D, "light_sync"), mock.patch.object(D, "ensure_tools_mod"):
            D.APP._monitor_one(self.inst, S)
        self.assertFalse(os.path.exists(rfile(self.inst)))

    # 8
    def test_export_import_round_trip(self):
        self.save(lines=["A.", "B."], strict=True)
        self.save(lines=["A.", "B.", "C."], strict=True, again=True)
        meta = json.loads(json.dumps(self.inst.meta["rules"]))
        self.assertEqual(meta["v"], 2)
        data = D.export_server_data()
        self.assertEqual(data["server_meta"]["rules"], meta)
        self.assertIn("rules", D.EXPORT_META_KEYS)
        self.assertIn("rules.txt", D.GAMES_SKIP)
        self.assertFalse(D.games_name_ok("rules.txt"))
        self.assertTrue(D.games_name_ok("rulesok.tsv"), "agreements travel with the server")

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
        self.assertEqual(self.inst.meta["rules"], meta)
        self.assertEqual(read(rfile(self.inst)), HEADER + "on=on\nv=2\nstrict=on\nline=A.\nline=B.\nline=C.\n",
                         "the import rebuilds rules.txt")
        # damaged values fall back safely
        imp(dict(data["server_meta"], rules={"on": True, "strict": "yes", "lines": ["ok", 7, "y" * 300, "a\tb"] + ["z"] * 10,
                                              "v": "2"}))
        # (1.24.0 final pass: the version here never goes down, so a damaged one keeps this server's 2)
        self.assertEqual(self.inst.meta["rules"], {"on": False, "strict": False, "v": 2,
                                                    "lines": ["ok", "y" * 150, "a b", "z", "z", "z", "z", "z"]})
        self.assertIn("on=off\n", read(rfile(self.inst)))
        imp(dict(data["server_meta"], rules={"on": True, "lines": ["A."], "v": 10 ** 9}))
        self.assertEqual((self.inst.meta["rules"]["on"], self.inst.meta["rules"]["v"]), (False, 2))
        imp(dict(data["server_meta"], rules="garbage"))
        self.assertFalse(D.rules_cfg(self.inst)["on"])
        # an import without rules settings on a server that never had them: still no file
        self.clean(self.inst)
        imp({k: v for k, v in data["server_meta"].items() if k != "rules"})
        self.assertFalse(os.path.exists(rfile(self.inst)))


class SecondServer(RulesBase):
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
        self.addCleanup(self.clean, self.two)
        self.save(lines=["A."])
        self.assertTrue(os.path.exists(rfile(self.inst)))
        self.assertFalse(os.path.exists(rfile(self.two)))
        D.use_server(SECOND)
        S = D.APP._monitor_init(self.two)
        S["maint_next"] = 0
        with mock.patch.object(D, "light_sync"), mock.patch.object(D, "ensure_tools_mod"):
            D.APP._monitor_one(self.two, S)
        self.assertFalse(os.path.exists(rfile(self.two)), "the upkeep never creates the file either")
        st, r, _ = self.get(**{"X-ES-Server": SECOND})
        self.assertEqual((st, r["on"], r["lines"], r["v"]), (200, False, [], 0))
        self.assertNotIn("rules", self.two.meta)
        # and the other way round: saving the second server leaves main's file alone
        before = read(rfile(self.inst))
        st, r, _ = self.c.call("/api/rules", {"on": True, "lines": ["Second's rule."]}, headers={"X-ES-Server": SECOND})
        self.assertEqual(st, 200, r)
        self.assertIn("line=Second's rule.\n", read(rfile(self.two)))
        self.assertEqual(read(rfile(self.inst)), before)


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(RulesBase):
    # 6
    def add(self, name, role):
        self.c.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.c.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.c.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_who_may_read_and_save(self):
        viewer = self.add("rulview", "viewer")
        st, r, _ = self.get(viewer)
        self.assertEqual((st, r["on"]), (200, False))
        self.save(viewer, expect=403)
        mod = self.add("rulmod", "moderator")
        self.assertEqual(self.get(mod)[0], 200)
        self.save(mod, expect=403)
        self.assertFalse(os.path.exists(rfile(self.inst)))
        self.assertNotIn("rules", self.inst.meta)
        D.save_roles([{"id": "c_rulconf1", "name": "Configurer", "perms": ["config"]},
                      {"id": "c_rulplay1", "name": "Marshal", "perms": ["players", "map"]}])
        marshal = self.add("rulmarshal", "c_rulplay1")
        self.assertEqual(self.get(marshal)[0], 200)
        self.save(marshal, expect=403)
        self.assertFalse(os.path.exists(rfile(self.inst)))
        conf = self.add("rulconf", "c_rulconf1")
        self.save(conf)
        self.assertIn("line=No ramming.\n", read(rfile(self.inst)))
        good = conf.csrf
        conf.csrf = ""
        self.assertEqual(conf.call("/api/rules", {"on": False})[0], 403)
        conf.csrf = good
        self.assertTrue(D.rules_cfg(self.inst)["on"])


if __name__ == "__main__":
    unittest.main()
