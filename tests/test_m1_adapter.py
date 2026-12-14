"""Tests for the methods of BeamMPAdapter (M1 step R2).

Each method only hands on what a function or value of today says. So every test asks both: the adapter and today's
function must give the same, for "main" and for an extra server, and the answer must be the one written here (or the
one recorded on the 1.27.0 code in tests/golden). LateBinding puts another function or value under each name after the
import and looks for it in the adapter's answer.

update_program is only ever called with a recorder in the place of ServerManager.update: no download, start or stop.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import inspect  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import harness  # noqa: E402
from harness import D  # noqa: E402

EXTRA = "ada"                                            # the extra server of these tests
T = 1767225600                                           # the time stamps of the made-up program and logs
START = "[03/01/26 18:02:11.123] [INFO] BeamMP-Server v%s\n"


def golden_case(group, case):
    """What the 1.27.0 code answered (tests/golden/<group>.json). Only read here, never written."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", group + ".json"), encoding="utf-8") as f:
        return json.load(f)["cases"][case]


def no_way(what):
    def stub(*a, **k):
        raise AssertionError("%s was called" % what)
    return stub


class Base(unittest.TestCase):
    """main and one extra server; a made-up program file and logs in a temp folder; no program can be started."""

    def setUp(self):
        if "main" not in D.INSTANCES:
            D.load_servers()                             # run on its own: no dashboard was started
        self.addCleanup(setattr, D._TL, "inst", getattr(D._TL, "inst", None))
        self.keep_servers_json()
        self.extra = harness.make_server(EXTRA)
        self.main = D.INSTANCES["main"]
        self.tmp = tempfile.mkdtemp(prefix="adapter-", dir=harness.TMP)
        self.addCleanup(shutil.rmtree, self.tmp)
        self.asked = []                                  # every program the dashboard wanted to run
        self.says = "BeamMP-Server v3.4.1\n"
        self.patch(D, "subprocess", types.SimpleNamespace(run=self.run_program, TimeoutExpired=subprocess.TimeoutExpired,
                                                          CREATE_NO_WINDOW=7))
        self.patch(D, "EXE", os.path.join(self.tmp, "program"))
        for inst in self.both():
            self.patch(inst, "_server", None)            # a new manager, so no version is remembered
            self.patch(inst, "SERVER_LOG", os.path.join(self.tmp, inst.id + ".log"))

    def keep_servers_json(self):
        main, meta, had_dir = D.INSTANCES["main"], D.INSTANCES["main"].meta, os.path.isdir(D.SERVERS_DIR)
        try:
            with open(D.SERVERS_FILE, "rb") as f:
                data = f.read()
        except OSError:
            data = None

        def put_back():
            harness.remove_server(EXTRA)
            main.meta = meta                             # make_server loads servers.json: main got a new profile
            if data is not None:
                with open(D.SERVERS_FILE, "wb") as f:
                    f.write(data)
            elif os.path.exists(D.SERVERS_FILE):
                os.unlink(D.SERVERS_FILE)
            if not had_dir and os.path.isdir(D.SERVERS_DIR):
                os.rmdir(D.SERVERS_DIR)
        self.addCleanup(put_back)

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)
        return value

    def both(self):
        return (self.main, self.extra)

    def run_program(self, argv, **kw):
        self.asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, self.says, "")

    def put(self, path, text, at=T):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.utime(path, (at, at))

    def secrets(self, **stored):
        """The stored keys as the dashboard sees them, without a dashboard."""
        self.patch(D, "APP", types.SimpleNamespace(secrets=types.SimpleNamespace(has=lambda n: bool(stored.get(n)))))


class Program(Base):
    """program_info on both branches. "The old function" is ServerManager.installed_version."""

    def info(self, inst):
        """The adapter's answer. It must be what today's code says, asked through a manager of its own."""
        got = inst.game.program_info(inst)
        self.assertEqual(got, {"installed": os.path.exists(D.EXE), "version": D.ServerManager(inst).installed_version(),
                               "path": D.EXE})
        return got

    def test_no_program(self):
        for win in (True, False):
            self.patch(D, "IS_WIN", win)
            for inst in self.both():
                with self.subTest(windows=win, server=inst.id):
                    self.put(inst.SERVER_LOG, START % "3.4.1")
                    self.assertEqual(self.info(inst), {"installed": False, "version": None, "path": D.EXE})
        self.assertEqual(self.asked, [])

    def test_windows_asks_the_program(self):
        self.patch(D, "IS_WIN", True)
        self.put(D.EXE, "MZ")
        for inst in self.both():
            with self.subTest(server=inst.id):
                self.assertEqual(self.info(inst), {"installed": True, "version": "3.4.1", "path": D.EXE})
        self.assertEqual(self.asked, [[D.EXE, "--version"]] * 4)         # twice per server: info() compares

    def test_windows_program_that_says_nothing(self):
        self.patch(D, "IS_WIN", True)
        self.put(D.EXE, "MZ")
        self.says = ""
        for inst in self.both():
            with self.subTest(server=inst.id):
                self.assertEqual(self.info(inst), {"installed": True, "version": None, "path": D.EXE})

    def test_windows_remembers_the_version_in_the_servers_own_manager(self):
        self.patch(D, "IS_WIN", True)
        self.put(D.EXE, "MZ")
        for n, inst in enumerate(self.both(), 1):
            with self.subTest(server=inst.id):
                inst.game.program_info(inst)
                self.assertEqual(inst.game.program_info(inst)["version"], "3.4.1")
                self.assertEqual(inst.server.installed_version(), "3.4.1")
                self.assertEqual(len(self.asked), n)

    def test_linux_reads_each_servers_own_log(self):
        self.patch(D, "IS_WIN", False)
        self.put(D.EXE, "ELF")
        self.put(self.main.SERVER_LOG, START % "3.4.1" + "[03/01/26 18:03:00.000] [CHAT] (0) <Eve> BeamMP-Server v9.9.9\n")
        self.put(self.extra.SERVER_LOG, START % "3.2.0")
        self.assertEqual(self.info(self.main), {"installed": True, "version": "3.4.1", "path": D.EXE})
        self.assertEqual(self.info(self.extra), {"installed": True, "version": "3.2.0", "path": D.EXE})
        self.assertEqual(self.asked, [])                 # the program is never run there

    def test_linux_without_a_useful_log(self):
        self.patch(D, "IS_WIN", False)
        self.put(D.EXE, "ELF", at=T + 60)
        for label, text in (("older than the program", START % "3.4.1"), ("no log", None)):
            for inst in self.both():
                with self.subTest(label, server=inst.id):
                    if text is None:
                        os.remove(inst.SERVER_LOG)
                    else:
                        self.put(inst.SERVER_LOG, text)
                    self.assertEqual(self.info(inst), {"installed": True, "version": None, "path": D.EXE})


class Update(Base):
    """update_program, only with a recorder on the class (see the top of this file)."""

    def test_it_is_the_servers_own_update(self):
        calls = []
        for answer in ({"ok": True, "msg": "updated"}, {"ok": False, "msg": "no internet"}, None):
            def update(*a, **k):
                calls.append((a, k))
                return answer
            with mock.patch.object(D.ServerManager, "update", update):
                for win in (True, False):
                    for inst in self.both():
                        with self.subTest(answer=answer, windows=win, server=inst.id), \
                                mock.patch.object(D, "IS_WIN", win):
                            del calls[:]
                            self.assertIs(inst.game.update_program(inst), answer)
                            self.assertEqual(calls, [((inst.server,), {})])          # once, and nothing handed over

    def test_an_error_comes_through(self):
        """Today's callers catch the error themselves (the Updates page, the automatic update)."""
        with mock.patch.object(D.ServerManager, "update", side_effect=OSError("no internet")) as update:
            for inst in self.both():
                with self.assertRaisesRegex(OSError, "no internet"):
                    inst.game.update_program(inst)
        self.assertEqual(update.call_count, 2)


class Keys(Base):
    """licence and join_key."""

    def test_no_licence_to_accept(self):
        for inst in self.both():
            self.assertEqual(inst.game.licence(inst), {"needed": False})

    def join(self, inst, is_set):
        got = inst.game.join_key(inst)
        self.assertIs(inst.has_authkey(), is_set)
        self.assertEqual(got, {"needed": True, "set": is_set, "help": D.AUTHKEY_GET})
        self.assertIs(got["set"], is_set)

    def test_join_key(self):
        """Each server has its own key."""
        for inst in self.both():
            self.patch(inst, "meta", {})
        for stored in ((), ("main",), ("extra",), ("main", "extra")):
            with self.subTest(stored=stored):
                names = {"main": self.main.authkey_name, "extra": self.extra.authkey_name}
                self.secrets(**{names[s]: "made-up-key-of-" + s for s in stored})
                self.join(self.main, "main" in stored)
                self.join(self.extra, "extra" in stored)
                self.assertNotIn("made-up", repr([i.game.join_key(i) for i in self.both()]))      # never the key itself

    def test_join_key_known_from_the_profile(self):
        self.secrets()
        for inst in self.both():
            self.patch(inst, "meta", {"has_authkey": True})
            self.join(inst, True)

    def test_join_key_before_the_dashboard_is_up(self):
        self.patch(D, "APP", None)
        for inst in self.both():
            self.join(inst, False)

    def test_join_key_as_recorded(self):
        rows = golden_case("instance", "I-3")["has_authkey"]
        self.assertGreater(len(rows), 20)
        for row in rows:
            with self.subTest(row):
                self.secrets(**row["secrets"])
                inst = D.Instance(row["id"], {} if row["meta_flag"] is None else {"has_authkey": row["meta_flag"]})
                self.join(inst, row["has_authkey"])


class Places(Base):
    """The paths and names of one server."""

    def folder(self, inst):
        return D.SERVER_DIR if inst is self.main else os.path.join(D.SERVERS_DIR, EXTRA)

    def test_config_path(self):
        for inst in self.both():
            self.assertEqual(inst.game.config_path(inst), os.path.join(self.folder(inst), "ServerConfig.toml"))
            self.assertEqual(inst.game.config_path(inst), inst.CONFIG)

    def test_stats_dir(self):
        for inst in self.both():
            self.assertEqual(inst.game.stats_dir(inst),
                             os.path.join(self.folder(inst), "Resources", "Server", "EasyServerStats"))
            self.assertEqual(inst.game.stats_dir(inst), inst.STATS_DIR)

    def test_log_path(self):
        for iid, folder in (("main", D.SERVER_DIR), (EXTRA, os.path.join(D.SERVERS_DIR, EXTRA))):
            inst = D.Instance(iid, {})                   # a new one: setUp gave the two servers other log files
            self.assertEqual(inst.game.log_path(inst), os.path.join(folder, "Server.log"))
        for inst in self.both():
            self.assertEqual(inst.game.log_path(inst), inst.SERVER_LOG)

    def test_mods_info(self):
        for inst in self.both():
            res = os.path.join(self.folder(inst), "Resources")
            self.assertEqual(inst.game.mods_info(inst), {
                "folders": {"enabled": os.path.join(res, "Client"), "disabled": os.path.join(res, "Client-disabled"),
                            "quarantine": os.path.join(res, "Quarantine")}, "scan": True})

    def test_mods_info_names_the_folders_of_the_mod_lists(self):
        folders = self.extra.game.mods_info(self.extra)["folders"]
        for kind in folders:
            self.put(os.path.join(folders[kind], kind + ".zip"), "not a real zip")
        D.use_server(EXTRA)
        self.assertEqual({m["name"]: m["enabled"] for m in D.list_mods()}, {"enabled.zip": True, "disabled.zip": False})
        self.assertIn("quarantine.zip", repr(D.list_quarantine()))

    def test_server_name(self):
        cfg = os.path.join(self.tmp, "cfg.toml")
        self.put(cfg, '[General]\nName = "^1From ^2the file"\n')
        for inst, fallback in ((self.main, "Main server"), (self.extra, "Server " + EXTRA)):
            self.patch(inst, "CONFIG", cfg)
            for meta, path, want in (({"name": "From the profile"}, cfg, "From the profile"), ({}, cfg, "From the file"),
                                     ({}, os.path.join(self.tmp, "missing"), fallback)):
                with self.subTest(server=inst.id, want=want), mock.patch.object(inst, "meta", meta), \
                        mock.patch.object(inst, "CONFIG", path):
                    self.assertEqual(inst.game.server_name(inst), want)
                    self.assertEqual(inst.name, want)

    def test_process_is_the_servers_manager(self):
        for inst in self.both():
            got = inst.game.process(inst)
            self.assertIsInstance(got, D.ServerManager)
            self.assertIs(got, inst.server)
            self.assertIs(got.inst, inst)
            self.assertIs(inst.game.process(inst), got)                  # not a new one for every question

    def test_the_selected_server_does_not_matter(self):
        """I() (the server of the request) plays no part: the adapter answers for the server it is given."""
        self.put(D.EXE, "ELF")
        self.patch(D, "IS_WIN", False)
        self.put(self.main.SERVER_LOG, START % "3.4.1")
        self.put(self.extra.SERVER_LOG, START % "3.2.0")
        self.secrets(**{self.extra.authkey_name: "made-up"})
        self.patch(self.main, "meta", {"name": "One"})
        self.patch(self.extra, "meta", {"name": "Two"})

        def all_of(inst):
            g = inst.game
            return [f(inst) for f in (g.program_info, g.licence, g.join_key, g.process, g.config_path, g.server_name,
                                      g.stats_dir, g.mods_info, g.log_path)]
        seen = {}
        for selected in ("main", EXTRA):
            D.use_server(selected)
            seen[selected] = [all_of(self.main), all_of(self.extra)]
        self.assertEqual(seen["main"], seen[EXTRA])
        same = [a == b for a, b in zip(*seen["main"])]
        self.assertEqual(same, [False, True, False, False, False, False, False, False, False])      # only the licence


class Fixed(Base):
    """What is the same for every BeamMP server."""

    def setUp(self):
        super().setUp()
        self.game = D.GAMES["beammp"]

    def test_start_and_stop(self):
        """Running as soon as the process runs, and ended at once: as today."""
        self.assertIsNone(self.game.ready_rule())
        self.assertEqual((self.game.stop_wait(), self.game.stop_style), (0, "kill"))

    def test_player_id_kind(self):
        self.assertEqual(self.game.player_id_kind(), "name")

    def test_config_schema(self):
        self.assertEqual(self.game.config_schema(), D.CONFIG_SCHEMA)
        self.assertEqual(json.loads(json.dumps(self.game.config_schema())), golden_case("config", "F-4")["schema"])

    def test_log_level(self):
        rows = golden_case("logs", "G-4")["levels"]
        self.assertGreater(len(rows), 25)
        for line, level in rows + [["[03/01/26 18:03:00.000] [CHAT] (0) <Eve> [ERROR] hi", "CHAT"]]:
            with self.subTest(line):
                self.assertEqual(self.game.log_level(line), level)
                self.assertEqual(D.log_level(line), level)

    def test_log_rules(self):
        got, want = self.game.log_rules(), golden_case("logs", "G-5")
        self.assertEqual(got, list(D.LOG_RULES) + list(D.MODLOG_RULES))
        n = want["count"]
        self.assertEqual([list(r) for r in got[:n]], want["rules"])
        self.assertEqual([[r[0], list(r[1]), r[2] and r[2].pattern, r[3]] for r in got[n:]], want["modlog_rules"])

    def test_log_rules_is_a_new_list_each_time(self):
        before = (list(D.LOG_RULES), list(D.MODLOG_RULES))
        self.game.log_rules().clear()
        self.assertEqual((D.LOG_RULES, D.MODLOG_RULES), before)
        self.assertEqual(self.game.log_rules(), before[0] + before[1])


class Contract(Base):
    def test_the_methods_are_those_of_the_docstring(self):
        """The docstring of GameAdapter is the contract: every game has each method in it, under the same
        arguments, and BeamMP has no method that is not in it."""
        told = dict(re.findall(r"^(\w+)\(([\w, ]*)\)  ", inspect.cleandoc(D.GameAdapter.__doc__), re.M))
        self.assertIn("program_info", told)
        for key, game in D.GAMES.items():
            for name, args in told.items():
                with self.subTest(game=key, method=name):
                    self.assertEqual(", ".join(inspect.signature(getattr(game, name)).parameters), args)
        methods = {n for n, v in vars(D.BeamMPAdapter).items() if callable(v) and not n.startswith("_")}
        self.assertEqual(methods - set(told), set())

    def test_asking_changes_nothing(self):
        """Every method but update_program, on both branches: no start, no stop, no helper, no file, nothing kept."""
        for name in ("action", "update", "_win_start"):
            self.patch(D.ServerManager, name, no_way("ServerManager." + name))
        self.patch(D, "control", no_way("control"))
        self.patch(D, "save_servers", no_way("save_servers"))
        self.put(D.EXE, "MZ")
        for inst in self.both():
            self.put(inst.SERVER_LOG, START % "3.4.1")

        def files():
            return sorted(os.path.join(d, f) for top in (harness.TMP, D.DATA_DIR) for d, _s, fs in os.walk(top) for f in fs)

        def state():
            return [{k: v for k, v in vars(i).items() if k != "_server"} for i in self.both()], files()
        before = json.dumps(state())
        for win in (True, False):
            self.patch(D, "IS_WIN", win)
            for inst in self.both():
                g = inst.game
                for name in (n for n, v in vars(D.BeamMPAdapter).items() if callable(v) and not n.startswith("_")):
                    if name != "update_program":
                        args = {"inst": inst, "iid": inst.id, "line": "[INFO] x"}
                        fn = getattr(g, name)
                        fn(*[args[a] for a in inspect.signature(fn).parameters if a in args])
                self.assertEqual(vars(g), {})
        self.assertEqual(json.dumps(state()), before)

    def test_an_answer_can_be_changed_without_harm(self):
        for inst in self.both():
            g = inst.game
            for ask in (g.program_info, g.licence, g.join_key, g.mods_info):
                want = repr(ask(inst))
                got = ask(inst)
                got.get("folders", {}).clear()
                got.clear()
                self.assertEqual(repr(ask(inst)), want)


class LateBinding(Base):
    """The harness and the test guard replace functions and paths after the import: the adapter must see it."""

    def test_installed_version(self):
        for inst in self.both():
            asked = []
            with mock.patch.object(D.ServerManager, "installed_version", lambda srv: asked.append(srv) or "7.7.7"):
                self.assertEqual(inst.game.program_info(inst)["version"], "7.7.7")
            self.assertEqual(asked, [inst.server])

    def test_exe(self):
        here = os.path.join(self.tmp, "another program")
        for inst in self.both():
            with mock.patch.object(D, "EXE", here), mock.patch.object(D, "IS_WIN", True):
                got = inst.game.program_info(inst)
                self.assertEqual(got, {"installed": False, "version": None, "path": here})
                self.put(here, "MZ")
                self.assertEqual(inst.game.program_info(inst), {"installed": True, "version": "3.4.1", "path": here})
                self.assertEqual(self.asked.pop(), [here, "--version"])
            os.remove(here)

    def test_update(self):
        for inst in self.both():
            with mock.patch.object(D.ServerManager, "update", return_value="recorded") as first:
                self.assertEqual(inst.game.update_program(inst), "recorded")
                with mock.patch.object(D.ServerManager, "update", return_value="another") as second:
                    self.assertEqual(inst.game.update_program(inst), "another")
            self.assertEqual((first.call_count, second.call_count), (1, 1))

    def test_authkey_text_and_look_up(self):
        for inst in self.both():
            for answer in (True, False):
                with mock.patch.object(D, "AUTHKEY_GET", "another help"), \
                        mock.patch.object(D.Instance, "has_authkey", lambda i: answer if i is inst else None):
                    self.assertEqual(inst.game.join_key(inst), {"needed": True, "set": answer, "help": "another help"})

    def test_config_schema(self):
        mine = [("General", "Only", "str", "Only", "", {})]
        with mock.patch.object(D, "CONFIG_SCHEMA", mine):
            self.assertEqual(D.GAMES["beammp"].config_schema(), mine)

    def test_log_level(self):
        with mock.patch.object(D, "log_level", side_effect=lambda line: "LEVEL OF " + line) as asked:
            self.assertEqual(D.GAMES["beammp"].log_level("x"), "LEVEL OF x")
        asked.assert_called_once_with("x")

    def test_log_rules(self):
        game = D.GAMES["beammp"]
        with mock.patch.object(D, "LOG_RULES", ["a", "b"]):
            self.assertEqual(game.log_rules(), ["a", "b"] + D.MODLOG_RULES)
            with mock.patch.object(D, "MODLOG_RULES", ["c"]):
                self.assertEqual(game.log_rules(), ["a", "b", "c"])
        with mock.patch.object(D, "MODLOG_RULES", ["c"]):
            self.assertEqual(game.log_rules(), D.LOG_RULES + ["c"])

    def test_the_values_of_the_server(self):
        """A path, the name or the manager that is replaced on one server counts for that server only."""
        ways = (("CONFIG", lambda g, i: g.config_path(i)), ("STATS_DIR", lambda g, i: g.stats_dir(i)),
                ("SERVER_LOG", lambda g, i: g.log_path(i)), ("_server", lambda g, i: g.process(i)),
                ("CLIENT_DIR", lambda g, i: g.mods_info(i)["folders"]["enabled"]),
                ("DISABLED_DIR", lambda g, i: g.mods_info(i)["folders"]["disabled"]),
                ("QUAR_DIR", lambda g, i: g.mods_info(i)["folders"]["quarantine"]),
                ("meta", lambda g, i: {"name": g.server_name(i)}))
        for inst, other in (self.both(), self.both()[::-1]):
            for attr, ask in ways:
                with self.subTest(server=inst.id, attr=attr):
                    new = {"name": "Renamed"} if attr == "meta" else "elsewhere"
                    with mock.patch.object(inst, attr, new):
                        self.assertEqual(ask(inst.game, inst), new)
                        self.assertNotEqual(ask(other.game, other), new)


if __name__ == "__main__":
    unittest.main()
