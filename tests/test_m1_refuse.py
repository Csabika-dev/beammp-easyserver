"""Tests for the refusal of a server whose game this version does not know (M1 step B1).

Such a server is never started or restarted, and its settings file is never written. The dashboard says why
(GAME_UNKNOWN). A stop stays allowed. The three places are at the bottom, so every caller meets them:
ServerManager.action, ServerManager._win_start and App.write_config_text.

Always the REAL action, _win_start and update (the harness and the test guard replace them: see Pc and linux). Below
them everything is made up (tests/golden.py): a list of processes, a taskkill that takes a process away, a start that
is written down, a root helper that only notes what it was asked. Nothing is started.

The server S5 has a profile that names a game no version knows. It is put into servers.json as another version would
have done it. The BeamMP servers next to it must go on as before. Most tests show both, because a test in which
nothing runs at all would prove nothing.

Second part (step B2a, the classes MonitorGate, GateOnWindows and GateOnLinux): the background monitor leaves such a
server alone. App._monitor_one returns at its first line. "Nothing starts" proves nothing there, because the three
refusals hold it already. So those tests ask for what only the gate holds: files, notices, alerts, log lines, a stop.

Third part (step B2b, the class DoorWorld and those below it): six routes where the three refusals at the bottom come
too late, or not at all: import, copy, delete, move to another computer, the background traffic game ("on" and "setup")
and the settings page (a pasted AuthKey). Each answers 400 with GAME_UNKNOWN before it has changed anything. The two
restores (a nightly backup, Google Drive) ask by themselves before they come to the import, because they make a backup
of the server first.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import ast  # noqa: E402
import collections  # noqa: E402
import copy  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402
from unittest import mock  # noqa: E402

import golden  # noqa: E402
import harness  # noqa: E402
from harness import D  # noqa: E402
from test_golden_commands import (EXE_URL, Windows, flags, linux, program, program_now,  # noqa: E402
                                  server_row)
from test_m1_game import NEWER, UNKNOWN_GAMES  # noqa: E402

S5 = "unk5"                 # the server of an unknown game (not "s5": another test file may have left a folder s5)
PIDS = {"main": 4242, "s2": 4243, "s3": 4244, "s4": 4245, S5: 4250}
TEXT = "This server was made by a newer version of EasyServer. Update EasyServer to use it."
REFUSED = {"ok": False, "msg": TEXT}
DONE = {"ok": True, "msg": "done"}
SPELLINGS = ({}, {"game": None}, {"game": ""}, {"game": "beammp"})          # four ways to say BeamMP


def short(value):
    return repr(value)[:40]


class Pc(Windows):
    """The made-up Windows of test_golden_commands.py, in which a started server also shows up in the process list.
    did: what really happened, in short words ("stop s2", "start main")."""

    def __init__(self, w):
        self.did = []
        super().__init__(w)
        w.popen_rules[:] = []
        w.on_popen(["powershell.exe"], fn=self._start)

    def _taskkill(self, argv, kw):
        pid = int(argv[argv.index("/PID") + 1])
        self.did.append("stop " + next(i for i, p in PIDS.items() if p == pid))
        return super()._taskkill(argv, kw)

    def _start(self, argv, kw):
        iid = argv[argv.index("-Server") + 1]
        self.did.append("start " + iid)
        self.rows.append(server_row(PIDS[iid], iid))
        return golden.FakePopen(self.w, argv, kw, 5001)

    def fresh(self, iid, rows=(), markers=(), **meta):
        srv = super().fresh(iid, rows, markers, **meta)
        del self.did[:]
        return srv

    def everybody(self, *running, **metas):
        """A new situation for all servers: these run, with these profiles. S5 always has its unknown game."""
        for iid in list(D.INSTANCES):
            meta = dict(metas.get(iid, {}))
            if iid == S5:
                meta["game"] = NEWER
            self.fresh(iid, [server_row(PIDS[i], i) for i in running], **meta)

    def running(self):
        return [iid for iid, pid in PIDS.items() if any(r.split("|")[0] == str(pid) for r in self.rows)]


class InWorld(unittest.TestCase):
    """The golden world (main, s2, s3 and s4 are BeamMP servers) and S5."""

    def setUp(self):
        world = golden.world()
        self.w = world.__enter__()
        self.addCleanup(world.__exit__, None, None, None)
        harness.make_server(S5, port=31050)
        metas = D.read_json(D.SERVERS_FILE, {})["servers"]
        for m in metas:
            if m["id"] == S5:
                m["game"] = NEWER
        D.write_json(D.SERVERS_FILE, {"servers": metas})
        D.load_servers()
        self.s5 = D.INSTANCES[S5]
        self.assertEqual(D.game_of(self.s5), "unknown")
        self.assertEqual(list(D.INSTANCES), ["main", "s2", "s3", "s4", S5])

    def second_game(self):
        """A game that IS registered, but is not BeamMP: the three places must not take it for BeamMP either."""
        return mock.patch.dict(D.GAMES, {NEWER: D.GameAdapter()})


# ----------------------------------------------------------------------------- start, restart and stop on Windows
class OnWindows(InWorld):
    def setUp(self):
        super().setUp()
        self.pc = Pc(self.w)

    def refused(self, what, rows=(), **meta):
        """action(what) on S5: the text, no step at all (not even a look at the processes), and every flag as before."""
        srv = self.pc.fresh(S5, rows, **meta)
        srv.expected_stop = what == "start"                 # the opposite of what this word would set
        srv.started_at = 77
        before = flags(srv)
        self.assertEqual(before["restart_needed"], True)    # (fresh sets it: action would clear it)
        self.assertEqual(srv.action(what), REFUSED)
        self.assertEqual(self.pc.steps, [])
        self.assertEqual(flags(srv), before)
        self.assertEqual(self.pc.rows, list(rows))
        self.assertEqual(self.pc.limits(), [])

    def test_start_and_restart_are_refused(self):
        rows = [server_row(PIDS[S5], S5), server_row(PIDS["main"], "main")]
        for value in UNKNOWN_GAMES:
            for what in ("start", "restart"):
                for name, now_running in (("off", []), ("it runs", rows)):
                    with self.subTest(game=short(value), what=what, state=name):
                        self.refused(what, now_running, game=value, limits={"ram_mb": 2048})

    def test_a_second_game_is_refused_too(self):
        with self.second_game():
            for what in ("start", "restart"):
                with self.subTest(what):
                    self.refused(what, [server_row(PIDS[S5], S5)], game=NEWER)
            self.assertEqual(D.game_of(self.s5), NEWER)                 # known, and still not BeamMP
            self.assertIs(self.pc.fresh(S5, game=NEWER)._win_start(), False)
            self.assertEqual(self.pc.steps, [])

    def test_stop_stays_allowed(self):
        for iid, meta in ((S5, {"game": NEWER}), (S5, {"game": 7}), ("s2", {})):
            with self.subTest(server=iid, profile=meta):
                srv = self.pc.fresh(iid, [server_row(PIDS[i], i) for i in ("main", "s2", S5)], **meta)
                self.assertEqual(srv.action("stop"), DONE)
                self.assertEqual(self.pc.did, ["stop " + iid])
                self.assertEqual(self.pc.running(), [i for i in ("main", "s2", S5) if i != iid])
                self.assertEqual([s["step"] for s in self.pc.steps],
                                 ["look at the processes", "run", "sleep", "stop the traffic game"])
                self.assertEqual((srv.expected_stop, srv.restart_needed), (True, False))

    def test_a_wrong_word_is_still_an_error(self):
        srv = self.pc.fresh(S5, game=NEWER)
        for word in ("bogus", "", None, "START"):
            with self.subTest(word), self.assertRaisesRegex(ValueError, "^bad action$"):
                srv.action(word)

    def test_win_start_is_refused(self):
        """_win_start has four callers that do not go through action. False means "refused" to them already."""
        for value in UNKNOWN_GAMES:
            with self.subTest(game=short(value)):
                srv = self.pc.fresh(S5, game=value, limits={"ram_mb": 2048})
                srv.expected_stop = True
                before = flags(srv)
                self.assertIs(srv._win_start(), False)
                self.assertEqual(self.pc.steps, [])
                self.assertEqual(flags(srv), before)
                self.assertEqual(srv._launched, 0)          # else the page shows "starting" for 15 seconds
                self.assertEqual(srv.status()["state"], "stopped")
                self.assertEqual(self.pc.limits(), [])

    def test_main_starts_whatever_its_profile_says(self):
        run = [server_row(PIDS["main"], "main")]
        for value in UNKNOWN_GAMES:
            with self.subTest(game=short(value)):
                self.assertEqual(self.pc.fresh("main", game=value).action("start"), DONE)
                self.assertEqual(self.pc.did, ["start main"])
                self.assertEqual(self.pc.fresh("main", run, game=value).action("restart"), DONE)
                self.assertEqual(self.pc.did, ["stop main", "start main"])
                self.assertIsNot(self.pc.fresh("main", game=value)._win_start(), False)
                self.assertEqual(self.pc.did, ["start main"])

    def test_a_beammp_server_starts(self):
        for meta in SPELLINGS:
            with self.subTest(profile=meta):
                srv = self.pc.fresh("s2", **meta)
                self.assertEqual(srv.action("start"), DONE)
                self.assertEqual((srv.expected_stop, srv.restart_needed), (False, False))
                srv = self.pc.fresh("s2", [server_row(PIDS["s2"], "s2")], **meta)
                self.assertEqual(srv.action("restart"), DONE)
                self.assertEqual(self.pc.did, ["stop s2", "start s2"])

    def test_made_up_servers_start(self):
        """Older tests hand over objects that are no Instance. They count as BeamMP servers."""
        folder = self.w.inst("s2").SERVER_DIR
        for name, inst in (("SimpleNamespace", types.SimpleNamespace(id="s2", meta={}, SERVER_DIR=folder)),
                           ("Mock", mock.Mock(id="s2", meta={}, SERVER_DIR=folder))):
            with self.subTest(name):
                self.pc.fresh("s2")
                self.assertEqual(D.ServerManager(inst).action("start"), DONE)
                self.assertEqual(self.pc.did, ["start s2"])
        with mock.patch.object(D.ServerManager, "_win_start") as started:       # (the real one needs an id)
            self.assertEqual(D.ServerManager(None).action("start"), DONE)
        started.assert_called_once_with()


# ----------------------------------------------------------------------------- the same on Linux and in Docker
class OnLinux(InWorld):
    def test_start_and_restart_are_refused(self):
        for kind in ("linux", "docker"):
            steps = linux(self.w, kind)
            for value in UNKNOWN_GAMES:
                for what in ("start", "restart"):
                    with self.subTest(system=kind, game=short(value), what=what):
                        self.s5.meta, self.s5._server = {"game": value}, None
                        srv = self.s5.server
                        srv.expected_stop, srv.restart_needed = what == "start", True
                        before = flags(srv)
                        self.assertEqual(srv.action(what), REFUSED)
                        self.assertEqual(steps, [])                     # the root helper was not asked
                        self.assertEqual(flags(srv), before)

    def test_a_second_game_is_refused_too(self):
        steps = linux(self.w)
        with self.second_game():
            for what in ("start", "restart"):
                self.assertEqual(self.s5.server.action(what), REFUSED)
        self.assertEqual(steps, [])

    def test_stop_stays_allowed(self):
        for kind in ("linux", "docker"):
            with self.subTest(kind):
                steps = linux(self.w, kind, {"ok": True, "msg": "made up"})
                srv = self.s5.server
                srv.expected_stop, srv.restart_needed = False, True
                self.assertEqual(srv.action("stop"), {"ok": True, "msg": "made up"})
                self.assertEqual(steps, [{"step": "control", "action": "stop", "with": {"server": S5, "timeout": 60}},
                                         {"step": "stop the traffic game", "server": S5}])
                self.assertEqual((srv.expected_stop, srv.restart_needed), (True, False))

    def test_beammp_servers_start(self):
        steps = linux(self.w)
        made_up = (types.SimpleNamespace(id="s2"), mock.Mock(id="s2"), types.SimpleNamespace(id="s2", meta=None))
        managers = [("made-up server %d" % n, D.ServerManager(inst)) for n, inst in enumerate(made_up)]
        for value in UNKNOWN_GAMES:
            managers.append(("main, " + short(value), D.ServerManager(D.Instance("main", {"game": value}))))
        for meta in SPELLINGS:
            managers.append(("s2, %s" % meta, D.ServerManager(D.Instance("s2", meta))))
        for name, srv in managers:
            for what in ("start", "restart"):
                with self.subTest(name, what=what):
                    del steps[:]
                    self.assertTrue(srv.action(what)["ok"])
                    self.assertEqual([(s["action"], s["with"]["server"]) for s in steps if s["step"] == "control"],
                                     [(what, srv.inst.id)])


# ----------------------------------------------------------------------------- who starts servers by itself
class LoopBegins(Exception):
    """Ends App.monitor() at the first sleep of its endless loop."""


class ByItself(InWorld):
    def setUp(self):
        super().setUp()
        self.pc = Pc(self.w)

    def test_start_with_the_dashboard(self):
        self.pc.everybody(s2={"autostart": True}, **{S5: {"autostart": True}})
        D.INSTANCES["s2"] = D.INSTANCES.pop("s2")           # S5 comes first: it must not be in the way of s2
        w = self.w

        def sleep(s):
            if not w._mine():                               # (a thread of an earlier test file)
                return w._sleep(s)
            raise LoopBegins()
        w.patch(D.time, "sleep", sleep)
        with self.assertRaises(LoopBegins):
            D.APP.monitor()
        self.assertEqual(self.pc.did, ["start s2"])
        self.assertEqual(self.s5.server._launched, 0)

    def test_a_crash(self):
        """Both closed by themselves. s2 is started again, S5 is not."""
        self.w.setting("auto_restart", True)
        self.pc.everybody("s2", S5)
        states = {}
        for iid in (S5, "s2"):
            self.w.use(iid)
            states[iid] = D.APP._monitor_init(self.w.inst(iid))
            states[iid]["maint_next"] = self.w.t + 600      # not the five-minute upkeep: that is step B2a
            self.assertEqual(states[iid]["last"]["state"], "running")
        self.pc.rows[:] = []
        self.pc.clock.advance(10)
        for iid, S in states.items():
            self.w.use(iid)
            D.APP._monitor_one(self.w.inst(iid), S)
        self.assertEqual(self.pc.did, ["start s2"])
        self.assertEqual(self.s5.server._launched, 0)

    def test_the_beammp_update(self):
        """S5 really runs the BeamMP program (somebody went back to an older version for a while). Windows does not
        replace the file of a running program. So S5 must be stopped with the others. If it were left out, the file
        would not be swapped and main and s2 would stay off. Only its start is refused."""
        w, pc = self.w, self.pc
        w.real_update()
        w.on_url(EXE_URL, body=b"MZ new program")

        def swap(src, dst):
            if dst == D.EXE:
                pc.did.append("swap the program")
                if pc.rows:
                    raise PermissionError(13, "made up: the program is still running")
            os.replace(src, dst)
        w.patch(D, "os", golden._Proxy(os, replace=swap))
        for through in ("main", S5):
            with self.subTest(asked_through=through):
                pc.everybody("main", "s2", S5)
                program("MZ old program", -86400)
                self.assertEqual(w.inst(through).server.update(), {"ok": True, "msg": "updated"})
                self.assertEqual(pc.did, ["stop main", "stop s2", "stop " + S5, "swap the program", "start main",
                                          "start s2"])
                self.assertEqual(program_now(), "MZ new program")
                pc.clock.advance(60)                        # (by now no start is on its way any more)
                self.assertEqual({iid: i.server.status()["state"] for iid, i in D.INSTANCES.items()},
                                 {"main": "running", "s2": "running", "s3": "stopped", "s4": "stopped", S5: "stopped"})

    def test_the_restart_after_an_easyserver_update(self):
        self.pc.everybody("main", "s2", S5)
        D.APP.easy_auto()["restart_servers"] = True
        D.APP.easy_restart_servers()
        self.assertEqual(self.pc.did, ["stop main", "start main", "stop s2", "start s2"])
        self.assertEqual(self.pc.running(), ["main", "s2", S5])         # S5 was not touched
        self.assertIs(D.APP.easy_auto()["restart_servers"], False)


class ByItselfOnLinux(InWorld):
    def test_the_restart_after_an_easyserver_update(self):
        steps = linux(self.w)
        self.w.fake_status()
        self.w.states.update({iid: {"state": "running", "pid": 1} for iid in ("main", "s2", S5)})
        D.APP.easy_auto()["restart_servers"] = True
        D.APP.easy_restart_servers()
        self.assertEqual([(s["action"], s["with"]["server"]) for s in steps if s["step"] == "control"],
                         [("restart", "main"), ("restart", "s2")])


# ----------------------------------------------------------------------------- the buttons
class Buttons(InWorld):
    def press(self, iid, what):
        page = D._Capture()
        page.body_json = lambda *a: {"action": what}
        self.w.inst(iid).meta["reviewed"] = True
        self.w.use(iid)
        D.Handler.post_server_action(page, {})
        return page.result

    def check(self):
        self.w.patch(D.APP.tgame, "server_started_by_hand", lambda sid: None)
        for what in ("start", "restart"):
            with self.subTest(what):
                code, answer = self.press(S5, what)
                self.assertGreaterEqual(code, 400)
                self.assertEqual((answer["ok"], answer["error"]), (False, TEXT))
        for iid, what in ((S5, "stop"), ("s2", "start")):
            with self.subTest(what, server=iid):
                self.assertEqual(self.press(iid, what), (200, {"ok": True}))

    def test_on_windows(self):
        pc = Pc(self.w)
        pc.everybody()
        self.check()
        self.assertEqual(pc.did, ["start s2"])

    def test_on_linux(self):
        steps = linux(self.w)
        self.check()
        self.assertEqual([(s["action"], s["with"]["server"]) for s in steps if s["step"] == "control"],
                         [("stop", S5), ("start", "s2")])


# ----------------------------------------------------------------------------- the settings file
def kept(inst):
    """Everything in the server's folder, the old versions of its settings and the history of its maps."""
    out = {"maps": D.map_timeline(inst)}
    for top in (inst.SERVER_DIR, D._hist_dir(inst)):
        for here, _folders, files in os.walk(top):
            for name in files:
                with open(os.path.join(here, name), "rb") as f:
                    out[os.path.join(here, name)] = f.read()
    return out


class SettingsFile(InWorld):
    def with_map(self, iid, name):
        with open(self.w.inst(iid).CONFIG, encoding="utf-8") as f:
            return D.toml_set(f.read(), "General", "Map", "/levels/%s/info.json" % name)

    def both_systems(self):
        for system in ("windows", "linux"):
            getattr(self.w, system)()
            self.w.fake_status()
            self.w.states.update({iid: {"state": "running", "pid": 1} for iid in ("main", "s2", S5)})
            yield system

    def refused(self, text):
        self.w.use(S5)
        before = kept(self.s5)
        self.s5.server.restart_needed = False
        with self.assertRaises(ValueError) as e:
            D.APP.write_config_text(text, why="a test")
        self.assertEqual(str(e.exception), TEXT)
        self.assertEqual(kept(self.s5), before)             # the file, its history, the maps, and no .tmp file
        self.assertIs(self.s5.server.restart_needed, False)

    def test_it_is_refused(self):
        text = self.with_map(S5, "utah")
        for system in self.both_systems():
            for value in UNKNOWN_GAMES:
                with self.subTest(system=system, game=short(value)):
                    self.s5.meta = {"game": value}
                    self.refused(text)
            with self.subTest(system=system, game="a second game"), self.second_game():
                self.s5.meta = {"game": NEWER}
                self.refused(text)

    def test_a_file_that_is_not_there_is_not_made(self):
        """The Windows branch would make it. With it the start script could start BeamMP in that folder."""
        text = self.with_map(S5, "utah")
        os.remove(self.s5.CONFIG)
        for system in self.both_systems():
            with self.subTest(system):
                self.refused(text)
                self.assertFalse(os.path.exists(self.s5.CONFIG))

    def test_beammp_servers_are_written(self):
        """The same call on s2 in the four spellings, and on main with any game: file, history and maps change."""
        rows = [("s2", m) for m in SPELLINGS] + [("main", {"game": v}) for v in UNKNOWN_GAMES]
        for system in self.both_systems():
            for iid, meta in rows:
                with self.subTest(system=system, server=iid, profile=short(meta)):
                    inst = self.w.inst(iid)
                    inst.meta = dict(meta)
                    with open(inst.CONFIG, encoding="utf-8") as f:
                        level = "italy" if "/levels/utah/" in f.read() else "utah"      # always another map
                    self.w.use(iid)
                    versions = len(D.config_versions(inst))
                    D.APP.write_config_text(self.with_map(iid, level), why="a test")
                    with open(inst.CONFIG, encoding="utf-8") as f:
                        self.assertIn("/levels/%s/info.json" % level, f.read())
                    self.assertGreater(len(D.config_versions(inst)), min(versions, D.HIST_KEEP - 1))
                    self.assertEqual(D.map_timeline(inst)[-1][1], level)

    def test_the_settings_page(self):
        """Over HTTP, on this host's own branch: answer 400 with the text."""
        c = harness.owner()
        body = {"fields": [{"section": "General", "key": "Map", "value": "utah"}]}
        before = kept(self.s5)
        code, answer, _ = c.call("/api/config/save", body, headers={"X-ES-Server": S5})
        self.assertEqual((code, answer["ok"], answer["error"]), (400, False, TEXT))
        self.assertEqual(kept(self.s5), before)
        s2 = self.w.inst("s2")
        code, answer, _ = c.call("/api/config/save", body, headers={"X-ES-Server": "s2"})
        self.assertEqual((code, answer["ok"]), (200, True))
        self.assertEqual(D.map_timeline(s2)[-1][1], "utah")
        with open(s2.CONFIG, encoding="utf-8") as f:
            self.assertIn("/levels/utah/info.json", f.read())


# ----------------------------------------------------------------------------- the text
class Text(unittest.TestCase):
    def test_the_english_text(self):
        self.assertEqual(D.GAME_UNKNOWN, TEXT)

    def test_every_language_has_it(self):
        folder = os.path.join(golden.REPO, "dashboard", "lang")
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
        self.assertGreaterEqual(len(names), 10)
        for name in names:
            with self.subTest(name):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    said = json.load(f)["strings"].get(TEXT) or ""
                self.assertGreaterEqual(said.count("EasyServer"), 2)    # whose version, and what to update
                self.assertNotEqual(said, TEXT)
                self.assertNotIn("{", said)


# ----------------------------------------------------------------------------- one bottom
class OneBottom(unittest.TestCase):
    """Every start of a server goes through ServerManager.action or ServerManager._win_start: that is what the three
    refusals rest on. Read from the syntax tree of dashboard.py. The numbers are those of 14 December 2026. If a step
    adds a start path, this must turn red: then the new path needs the question too."""

    @classmethod
    def setUpClass(cls):
        with open(D.__file__, encoding="utf-8") as f:
            todo = [(ast.parse(f.read()), "")]
        cls.calls, cls.names, cls.texts, cls.attrs = [], [], [], []
        called = set()                                      # the function parts of all calls
        while todo:
            node, where = todo.pop()
            if isinstance(node, ast.Call):
                cls.calls.append((where, node))
                called.add(id(node.func))
            elif isinstance(node, ast.Name):
                cls.names.append((where, node))
            elif isinstance(node, ast.Attribute):
                cls.attrs.append((where, node))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                cls.texts.append((where, node.value))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                where = (where + "." + node.name).lstrip(".")
            todo += [(child, where) for child in ast.iter_child_nodes(node)]
        cls.only_named = [(where, n) for where, n in cls.names + cls.attrs if id(n) not in called]

    @classmethod
    def tearDownClass(cls):
        del cls.calls, cls.names, cls.texts, cls.attrs, cls.only_named          # (a big tree: not for the whole run)

    def control_calls(self, name="control"):
        """[(function, first argument)] of every call of the root helper's door."""
        return [(where, c.args[0] if c.args else None) for where, c in self.calls
                if isinstance(c.func, ast.Name) and c.func.id == name]

    @staticmethod
    def plain(arg):
        return arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None

    def test_one_place_starts_the_program(self):
        """Windows: the start script and its word for the server stand in _win_start only."""
        for text in ("-Server", "start-server.ps1"):
            with self.subTest(text):
                self.assertEqual([where for where, t in self.texts if t == text], ["ServerManager._win_start"])

    def test_the_root_helper_is_asked_with_a_plain_word(self):
        """Linux and Docker: three calls have no plain word. One saves a key, one is for looks, one is action."""
        calls = self.control_calls()
        self.assertEqual(sorted(where for where, arg in calls if self.plain(arg) is None),
                         ["Secrets.set", "ServerManager.action", "control_cached"])
        words = collections.Counter(self.plain(arg) for _where, arg in calls)
        for word in ("start", "stop", "restart"):
            self.assertNotIn(word, words)
        self.assertEqual(words["update-server"], 1)         # (the search does find the plain words)
        key = next(arg for where, arg in calls if where == "Secrets.set")
        self.assertEqual({n.value for n in ast.walk(key) if isinstance(n, ast.Constant)},
                         {"set-secret", "unset-secret"})

    def test_the_kept_answers_are_looks(self):
        words = [self.plain(arg) for _where, arg in self.control_calls("control_cached")]
        self.assertGreaterEqual(len(words), 2)
        for word in words:
            self.assertRegex(word or "(no plain word)", "-status$")

    def test_a_new_server_is_made_in_one_place(self):
        """create-server can start the server too. A new server is always a BeamMP server."""
        self.assertEqual([where for where, arg in self.control_calls() if self.plain(arg) == "create-server"],
                         ["create_instance"])

    def test_nobody_goes_around_control(self):
        # "" is the top of the file, where it is set
        self.assertEqual({where for where, n in self.names if n.id == "CTL_IN"}, {"", "control"})
        self.assertEqual([where for where, n in self.only_named if isinstance(n, ast.Name) and n.id in
                          ("control", "control_cached")], [])                   # (handed to a thread, for example)

    def test_the_callers(self):
        """22 lines call action, 4 callers (and action itself) call _win_start, 3 call update."""
        def on_server(name):
            return sorted(where for where, c in self.calls if isinstance(c.func, ast.Attribute) and c.func.attr == name
                          and isinstance(c.func.value, ast.Attribute) and c.func.value.attr == "server")
        self.assertEqual(len(on_server("action")), 22)
        self.assertEqual(on_server("update"), ["App._restart_tick", "BeamMPAdapter.update_program",
                                               "Handler.post_updates_install"])
        starts = sorted(where for where, c in self.calls
                        if isinstance(c.func, ast.Attribute) and c.func.attr == "_win_start")
        self.assertEqual(starts, ["App._monitor_one", "App.monitor", "Handler.post_servers_create",
                                  "ServerManager.action", "_migrate_start"])
        self.assertEqual([where for where, n in self.only_named if isinstance(n, ast.Attribute)
                          and n.attr == "_win_start"], [])


# ----------------------------------------------------------------------------- step B2a: the monitor leaves it alone
UPKEEP = {"chat_lang": "hu", "event_signup": {"on": True}}      # with these the monitor writes more files by itself


class WindowsSide(Pc):
    """The made-up Windows, with the few words the tests of the monitor need on both systems."""
    restarted = ["stop s2", "start s2"]                 # did, after s2 was restarted
    crashed = (["start s2"], ["Server crashed"])        # did and the notices, after s2 closed by itself

    def later(self, seconds):
        self.clock.advance(seconds)

    def ends(self, iid):
        self.rows[:] = [r for r in self.rows if r.split("|")[0] != str(PIDS[iid])]


class LinuxSide:
    """The Linux branch with the same words. The state of a server is made up; the root helper only notes questions."""
    restarted = ["restart s2"]
    crashed = ([], ["Server crashed and is down"])      # (systemd starts a server again, not the dashboard)

    def __init__(self, w):
        self.w, self.steps = w, linux(w)
        w.fake_status()

    @property
    def did(self):
        return ["%s %s" % (s["action"], s["with"].get("server")) for s in self.steps if s["step"] == "control"]

    def everybody(self, *running, **metas):
        for iid, inst in D.INSTANCES.items():
            inst.meta = dict(metas.get(iid, {}))
            if iid == S5:
                inst.meta["game"] = NEWER
            inst._server = None
            self.w.states[iid] = {"state": "running", "pid": PIDS[iid]} if iid in running else {"state": "stopped"}
        self.w.t = golden.T0
        del self.steps[:]

    def later(self, seconds):
        self.w.t += seconds

    def ends(self, iid):
        self.w.states[iid] = {"state": "failed"}


def upkeep_files(inst):
    """Files the first pass of the monitor makes for a BeamMP server with the profile UPKEEP: three for the plugin, the
    mod for the players and the history of its maps. bridge.txt and signup.txt come after the five-minute upkeep."""
    return [inst.BRIDGE_FILE, os.path.join(inst.STATS_DIR, "chatlang.tsv"), os.path.join(inst.STATS_DIR, "signup.txt"),
            os.path.join(inst.CLIENT_DIR, D.TOOLS_MOD), D._maplog_path(inst)]


def there(inst):
    return [os.path.basename(p) for p in upkeep_files(inst) if os.path.exists(p)]


def everything(inst):
    """What the monitor could change about a server: its files, its profile, what its manager remembers."""
    return {"files": kept(inst), "profile": copy.deepcopy(inst.meta), "manager": flags(inst.server)}


class RoundIsOver(BaseException):
    """Ends App.monitor() after the servers of one round. No Exception: the loop catches those and goes on."""


class MonitorGate:
    """The tests of the gate, for both systems (GateOnWindows and GateOnLinux below). S5 always comes before s2."""
    system = None

    def setUp(self):
        super().setUp()
        self.pc = self.system(self.w)
        # The upkeep puts the dashboard's own mod in place and has it checked for viruses: on a real Windows that
        # starts Microsoft Defender. Only this check is replaced.
        self.w.patch(D.modscan, "scan", lambda path, *a, **k: {"verdict": "clean"})
        self.w.patch(D.APP.notifier, "_deliver", lambda *a, **k: None)      # notices are kept, not sent
        self.w.patch(D.APP.alerts, "items", [])
        self.w.setting("auto_restart", True)
        self.written, write = [], D.App.write_config_text

        def noted(app, text, why=""):
            self.written.append(D.I().id)               # (also when it refuses: B1 does that for S5)
            return write(app, text, why)
        self.w.patch(D.App, "write_config_text", noted)

    def begin(self, iid):
        """The monitor's memory of a server as App.monitor makes it. maint_next stays unset on purpose: so the first
        pass does the five-minute upkeep too, which writes most of the files."""
        path = D._maplog_path(self.w.inst(iid))
        if os.path.exists(path):                        # (of an earlier test file; the world puts it back)
            os.remove(path)
        self.w.use(iid)
        S = D.APP._monitor_init(self.w.inst(iid))
        self.assertNotIn("maint_next", S)
        return S

    def one_pass(self, iid, S):
        self.w.use(iid)
        D.APP._monitor_one(self.w.inst(iid), S)

    def left_alone(self, before):
        """S5 is as before, and nothing was done, said or logged for it."""
        self.assertEqual(everything(self.s5), before)
        self.assertEqual([x for x in self.pc.did if x.endswith(" " + S5)], [])
        self.assertEqual([n["title"] for n in D.APP.notifier.items if n["server"] == S5], [])
        self.assertEqual([a["key"] for a in D.APP.alerts.items if S5 in a["key"] or a["server"] == S5], [])
        self.assertNotIn(S5, self.written)
        self.assertEqual([str(line) for line in D.LOG_SEEN if S5 in str(line)], [])     # ("map rotation unk5: ...")

    def story(self, profile, waits, prepare=None):
        """S5 and s2 both run and have the same profile, and the same happens to both (prepare). After each wait
        (seconds) the monitor looks at S5 and then at s2. S5 must be left alone.
        Answers for s2: what was done, the notices in order, how often its settings file was written."""
        self.pc.everybody("s2", S5, **{iid: copy.deepcopy(profile) for iid in ("s2", S5)})
        states = {iid: self.begin(iid) for iid in (S5, "s2")}
        for iid in states:
            if prepare:
                prepare(self.w.inst(iid))
        before = everything(self.s5)
        for seconds in waits:
            self.pc.later(seconds)
            for iid, S in states.items():
                self.one_pass(iid, S)
        self.left_alone(before)
        told = [re.sub(r"^\[[^]]*\] ", "", n["title"]) for n in reversed(D.APP.notifier.items)]
        return list(self.pc.did), told, len(self.written)

    # ---- files
    def test_no_file_is_written(self):
        self.pc.everybody("s2", S5, s2=UPKEEP, **{S5: UPKEEP})
        for value in UNKNOWN_GAMES:
            with self.subTest(game=short(value)):
                self.s5.meta = dict(UPKEEP, game=value)
                S, before = self.begin(S5), everything(self.s5)
                self.one_pass(S5, S)
                self.left_alone(before)
                self.assertEqual(there(self.s5), [])
        self.s5.meta = dict(UPKEEP, game=NEWER)
        with self.subTest(game="a second game"), self.second_game():
            self.assertEqual(D.game_of(self.s5), NEWER)     # known, and still not BeamMP
            S, before = self.begin(S5), everything(self.s5)
            self.one_pass(S5, S)
            self.left_alone(before)
            self.assertEqual(there(self.s5), [])
        # the same pass for s2, or the lines above would prove nothing
        s2 = self.w.inst("s2")
        S = self.begin("s2")
        self.assertEqual(there(s2), [])
        self.one_pass("s2", S)
        self.assertEqual(there(s2), [os.path.basename(p) for p in upkeep_files(s2)], list(D.LOG_SEEN))
        self.assertEqual(D.map_timeline(s2)[-1][1], "gridmap_v2")

    def test_every_beammp_server_is_looked_after(self):
        """s2 in the four spellings, and main whatever its profile says (main is always BeamMP)."""
        for iid, meta in [("s2", m) for m in SPELLINGS] + [("main", {"game": v}) for v in (NEWER, 7)]:
            with self.subTest(server=iid, profile=meta):
                self.pc.everybody(iid, **{iid: dict(UPKEEP, **meta)})
                inst = self.w.inst(iid)
                for path in upkeep_files(inst):             # (of the round before)
                    if os.path.exists(path):
                        os.remove(path)
                S = self.begin(iid)
                self.assertEqual(there(inst), [])
                self.one_pass(iid, S)
                self.assertEqual(there(inst), [os.path.basename(p) for p in upkeep_files(inst)], list(D.LOG_SEEN))

    # ---- what is due, one thing per test
    def test_a_scheduled_restart(self):
        """Without the gate the refused restart of S5 would still be told as done."""
        self.assertEqual(self.story({"restart": {"on": True, "at": "05:00"}}, (0, 5 * 3600 + 5, 10, 10)),
                         (self.pc.restarted, ["Scheduled restart: Golden two restarted"], 0))

    def test_a_map_rotation(self):
        """Without the gate the rotation of S5 would be tried again every 10 seconds, with a line in the log."""
        rotation = {"on": True, "maps": ["gridmap_v2", "italy"], "every": 4, "at": "00:00"}
        self.assertEqual(self.story({"rotation": rotation}, (0, 4 * 3600 + 5, 10, 10)),
                         (self.pc.restarted, ["Map rotation: italy"], 1))

    def test_an_event(self):
        """Due in the first pass. (Without the gate S5 would get "event_active" in its profile.)"""
        event = {"id": "e1", "name": "Race night", "map": "italy", "at": "00:00", "minutes": 60,
                 "days": [0, 1, 2, 3, 4, 5, 6]}
        self.assertEqual(self.story({"events": [event]}, (0, 10, 10)),
                         (self.pc.restarted, ["Event started: Race night"], 1))
        self.assertEqual(self.w.inst("s2").meta["event_active"]["id"], "e1")

    def test_a_passed_map_vote(self):
        """The plugin's line about the vote; the map changes about 30 seconds later."""
        def vote(inst):
            self.w.write(inst.VOTE_FILE, "mode=on\nitaly\n")
            self.w.write(os.path.join(inst.STATS_DIR, "events.log"),
                         json.dumps({"t": D.now(), "ev": "mapvote", "map": "italy", "by": "Driver1"}) + "\n")
        self.assertEqual(self.story({}, (0, 35, 10), vote), (self.pc.restarted, ["Map vote: italy"], 1))

    def test_a_crash(self):
        """Without the gate the dashboard would say "Restarting it..." about S5 and then not start it."""
        did, told = self.pc.crashed
        self.assertEqual(self.story({}, (10, 10), lambda inst: self.pc.ends(inst.id)), (did, told, 0))

    def test_a_server_that_moved_away(self):
        """The monitor stops such a server when it runs. A stop is allowed (B1), so only the gate keeps S5 out of it."""
        moved = {"moved_to": {"ip": "192.168.0.61", "host": "pi5"}}
        self.assertEqual(self.story(moved, (10,)), (["stop s2"], ["Server kept off"], 0))

    def test_files_that_were_tampered_with(self):
        """A folder where the settings file should be: the first thing the monitor looks for."""
        def plant(inst):
            os.remove(inst.CONFIG)
            os.mkdir(inst.CONFIG)
        did, told, written = self.story({}, (10,), plant)
        self.assertEqual((did, written), ([], 0))
        self.assertEqual(len(told), 1)
        self.assertIn("Files of the game server were tampered with", told[0])
        self.assertEqual([a["key"] for a in D.APP.alerts.items], ["tamper:s2"])

    # ---- the loop itself
    def test_one_round_of_the_monitor(self):
        """S5 comes before s2 in the list: it must not end the round."""
        self.pc.everybody(**{iid: copy.deepcopy(UPKEEP) for iid in ("s2", S5)})
        D.INSTANCES["s2"] = D.INSTANCES.pop("s2")
        D.save_servers()                                    # (the loop reads the profiles again)
        for iid in ("s2", S5):
            self.begin(iid)
        s2, before = self.w.inst("s2"), kept(self.s5)
        self.assertEqual(there(s2), [])

        def over():
            raise RoundIsOver()
        self.w.patch(D.APP.alerts, "tick", over)            # the first step after the servers
        with self.assertRaises(RoundIsOver):
            D.APP.monitor()
        self.assertEqual(list(D.INSTANCES)[-2:], [S5, "s2"])
        self.assertEqual(D.game_of(self.s5), "unknown")
        self.assertEqual(there(s2), [os.path.basename(p) for p in upkeep_files(s2)], list(D.LOG_SEEN))
        self.assertEqual(kept(self.s5), before)
        self.assertEqual(there(self.s5), [])
        self.assertEqual([n["title"] for n in D.APP.notifier.items], [])


class GateOnWindows(MonitorGate, InWorld):
    system = WindowsSide


class GateOnLinux(MonitorGate, InWorld):
    system = LinuxSide


# ----------------------------------------------------------------------------- step B2b: the doors
REFUSAL = (400, {"ok": False, "error": TEXT})
KEY = "0a1b2c3d-1111-2222-3333-444455556666"                # made up
BANS = "Rude\t0\tspam\tDriver1\t5\n"
OTHER_PC = {"ip": "192.168.0.61", "host": "pi5", "os": "linux", "user": "pi", "sudo": True, "version": "1.27.0"}


class DoorPage(D._Capture):
    """A made-up request of the owner. The routes are called as plain functions: so both systems are tried on every
    host, and the route has ended completely when the test looks. answers: everything the route sent (one is right)."""
    _import_zip = D.Handler._import_zip
    _map_change_ok, _resource_folder_ok = D.Handler._map_change_ok, D.Handler._resource_folder_ok
    _may_do = D.Handler._may_do

    def __init__(self, body=None, raw=b""):
        super().__init__()
        self.body, self.raw, self.answers = dict(body or {}), raw, []
        self.sess = {"role": "owner", "user": "owner"}

    def body_json(self, *a):
        return self.body

    def body_to_file(self, path, limit):
        with open(path, "wb") as f:
            f.write(self.raw)

    def send(self, code, obj=None):
        self.answers.append((code, obj))

    def fail(self, code, msg):
        self.send(code, {"ok": False, "error": msg})


class DoorWorld(InWorld):
    """What the tests of the six doors share. S5 "runs", so a door that comes too late also stops or starts it."""
    http = False

    def setUp(self):
        super().setUp()
        self.client = harness.owner() if self.http else None       # (first: below, a saved password is only noted)
        w = self.w
        w.fake_status()
        w.record_actions()
        w.record_win_start()
        w.states[S5] = {"state": "running", "pid": PIDS[S5]}
        self.stored, self.asked, self.moved, self.sent, helper = [], [], [], [], D.control
        self.started, self.stopped, self.wrote, self.saved = [], [], [], []

        def control(action, timeout=240, **kw):
            self.asked.append([action, kw.get("server")])
            return helper(action, timeout=timeout, **kw)        # (the harness's root helper: makes and deletes folders)
        w.patch(D, "control", control)
        w.patch(D.APP.secrets, "set", lambda name, value, start=True: self.stored.append((name, value)))
        w.patch(D.APP.notifier, "_deliver", lambda *a, **k: None)
        w.patch(D.modscan, "scan", lambda path, *a, **k: {"verdict": "clean", "reasons": [], "sha256": "0" * 8})
        w.patch(D.modscan, "remember", lambda path, sha: None)
        w.patch(D._TL, "user", "owner", create=True)                # (Handler.dispatch sets it for a real request)
        os.makedirs(D.UPLOAD_TMP, exist_ok=True)

    def forget(self):
        """Forget what was done up to here."""
        for done in (self.stored, self.asked, self.moved, self.sent, self.started, self.stopped, self.wrote,
                     self.saved, self.w.calls["action"], self.w.calls["win_start"]):
            del done[:]

    def done(self):
        return {name: list(done) for name, done in (
            ("keys stored", self.stored), ("root helper", self.asked), ("moved", self.moved), ("sent", self.sent),
            ("traffic game started", self.started), ("traffic game stopped", self.stopped), ("its files", self.wrote),
            ("before a restore", self.saved), ("action", self.w.calls["action"]),
            ("_win_start", self.w.calls["win_start"])) if done}

    def whole(self):
        """What a refused request must leave as it was."""
        with open(D.SERVERS_FILE, "rb") as f:
            listed = f.read()
        return {"servers": {iid: everything(D.INSTANCES[iid]) for iid in (S5, "s2")}, "ids": list(D.INSTANCES),
                "servers.json": listed, "server folders": sorted(os.listdir(D.SERVERS_DIR)),
                "settings": copy.deepcopy(D.APP.settings.data), "notices": [n["title"] for n in D.APP.notifier.items],
                "job": D._PI["job"], "temporary files": sorted(n for n in os.listdir(D.DATA_DIR) if n.endswith(".zip"))}

    def ask(self, route, body, server, **page):
        """One request with this server selected. Answers everything the route sent."""
        self.w.use(server)
        p = DoorPage(body, **page)
        route(p, {})
        return p.answers

    def refused(self, route, body, server=S5, **page):
        """400 with the text, one answer, and nothing done or changed."""
        self.forget()
        before = self.whole()
        self.assertEqual(self.ask(route, body, server, **page), [REFUSAL])
        self.assertEqual(self.whole(), before)
        self.assertEqual(self.done(), {})

    def accepted(self, answers):
        """The one good answer of the route."""
        self.assertEqual([code for code, _obj in answers], [200], answers)
        self.assertIs(answers[0][1]["ok"], True)
        return answers[0][1]

    def for_unknown(self, check):
        """check() on both systems: every value of "game" that is no known game, and a game that is registered but is
        not BeamMP."""
        for system in ("windows", "linux"):
            getattr(self.w, system)()
            for value in UNKNOWN_GAMES:
                with self.subTest(system=system, game=short(value)):
                    self.s5.meta = {"game": value}
                    self.assertEqual(D.game_of(self.s5), "unknown")
                    check()
            with self.subTest(system=system, game="a second game"), self.second_game():
                self.s5.meta = {"game": NEWER}
                self.assertEqual(D.game_of(self.s5), NEWER)
                check()
        self.s5.meta = {"game": NEWER}

    def for_beammp(self, check):
        """check(id) on both systems: s2 in the four spellings, and main whatever its profile says."""
        for system in ("windows", "linux"):
            getattr(self.w, system)()
            for iid, meta in [("s2", m) for m in SPELLINGS] + [("main", {"game": v}) for v in (NEWER, 7)]:
                with self.subTest(system=system, server=iid, profile=meta):
                    self.w.inst(iid).meta = dict(meta)
                    self.w.write(self.w.inst(iid).CONFIG, golden.CONFIGS[iid])
                    self.forget()
                    check(iid)

    # ---- the world outside two of the doors
    def other_computer(self):
        """A paired computer that is there and could take the server. The job itself is only noted."""
        self.w.patch(D, "_PI", {"scan": None, "scanning": False, "job": None})
        self.w.patch(D, "pi_saved", lambda: [dict(OTHER_PC)])
        self.w.patch(D, "pi_overview", lambda: [dict(OTHER_PC, remote={"servers": []})])
        self.w.patch(D, "pi_move_job", lambda pi, iid, stop_here: self.moved.append([pi["ip"], iid, stop_here]))
        self.w.patch(D, "pi_remote_send", lambda pi, act: self.sent.append([pi["ip"], act]))

    def traffic_game(self, platform="windows"):
        """A PC on which every check for the background traffic game passes. Its start and stop are only noted."""
        w, tg = self.w, D.TrafficGame(D.APP)

        def start(inst, setup=False):
            self.started.append([inst.id, setup])
            return ""
        tg.start, tg.stop = start, lambda why="": self.stopped.append(why)
        folder = os.path.join(w.dir, "traffic")
        w.patch(D.APP, "tgame", tg)
        w.patch(D, "tg_platform", lambda: platform)
        w.patch(D, "tg_paths", lambda: {k: os.path.join(folder, k) for k in ("B", "L", "U", "run")})
        w.patch(D, "tg_checks", lambda inst, *a, **k: [
            {"id": x, "ok": True, "text": ""} for x in ["steam"] + ["r%d" % n for n in range(1, 13)]])
        w.patch(D, "tg_version_folder", lambda u: u)
        w.patch(D, "tg_write_join", lambda u, v, port: self.wrote.append(["join file", port]))
        w.patch(D, "tg_write_launcher_cfg", lambda folder: self.wrote.append(["launcher file"]))
        return tg


def zip_bytes(*entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in entries:
            z.writestr(zipfile.ZipInfo(name), text)
    return buf.getvalue()


def export_of(inst):
    """An export file of this server. Everything in it differs from what the server has."""
    with open(inst.CONFIG, encoding="utf-8") as f:
        text = D.toml_set(f.read(), "General", "MaxPlayers", 9)
    settings = json.dumps({"settings": {"auto_restart": False}})
    return zip_bytes(("ServerConfig.toml", text), ("easyserver-export.json", settings),
                     ("allowlist.txt", "mode=on\nDriver1\n"), ("bans.txt", BANS), ("games/laptimes.tsv", "made up\n"),
                     ("mods/car.zip", "made up"))


class ImportDoor(DoorWorld):
    """Handler._import_zip. The settings file comes last there: without the door the dashboard's settings, bans, game
    data and mods would be written before App.write_config_text refuses."""

    def setUp(self):
        super().setUp()
        self.w.setting("auto_restart", True)
        self.path = os.path.join(self.w.dir, "import.zip")

    def put(self, data):
        with open(self.path, "wb") as f:
            f.write(data)
        return lambda page, _q: D.Handler._import_zip(page, self.path, {"settings": "1", "mods": "1", "games": "1"})

    def test_it_is_refused(self):
        route = self.put(export_of(self.s5))
        self.for_unknown(lambda: self.refused(route, {}))

    def test_a_mod_pack_is_refused_too(self):
        """A file without settings never comes to App.write_config_text: only the door can refuse it."""
        route = self.put(zip_bytes(("modpack.json", "{}"), ("mods/car.zip", "made up")))
        self.for_unknown(lambda: self.refused(route, {}))
        self.assertTrue(self.accepted(self.ask(route, {}, "s2"))["report"]["modpack"])
        self.assertEqual(os.listdir(self.w.inst("s2").CLIENT_DIR), ["car.zip"])

    def taken(self, iid, answers):
        """The import went in: the settings file, bans, game data and the mod."""
        report = self.accepted(answers)["report"]
        self.assertEqual((report["config"], report["settings"], report["mods_added"], report["games"]),
                         (True, True, ["car.zip"], ["laptimes.tsv"]))
        inst = self.w.inst(iid)
        with open(inst.CONFIG, encoding="utf-8") as f:
            self.assertEqual(D.toml_parse(f.read())[0]["General"]["MaxPlayers"], 9)
        self.assertEqual([b["name"] for b in D.read_bans(inst)], ["Rude"])
        self.assertIs(D.APP.settings.get("auto_restart"), False)

    def clean(self, iid):
        inst = self.w.inst(iid)
        self.w.write(inst.CONFIG, golden.CONFIGS[iid])
        for path in (inst.BANS_FILE, os.path.join(inst.CLIENT_DIR, "car.zip"),
                     os.path.join(inst.STATS_DIR, "laptimes.tsv")):
            if os.path.exists(path):
                os.remove(path)
        self.w.setting("auto_restart", True)

    def test_a_beammp_server_takes_it(self):
        def check(iid):
            self.clean(iid)
            self.taken(iid, self.ask(self.put(export_of(self.w.inst(iid))), {}, iid))
        self.for_beammp(check)

    def test_every_way_to_an_import(self):
        """An upload, a nightly backup and a backup from Google Drive. (The fourth way, a server that moves in, is
        always for main.) Each restore first saves how things are now, and that backup can push out the oldest one of
        the server. So a refused restore must not come that far: nothing is fetched, and no backup is made."""
        w, data = self.w, {iid: export_of(self.w.inst(iid)) for iid in (S5, "s2", "main")}
        os.makedirs(D.BACKUP_DIR, exist_ok=True)
        for iid in data:
            path = os.path.join(D.BACKUP_DIR, iid + "-20260101-0000.zip")
            with open(path, "wb") as f:
                f.write(data[iid])
            self.addCleanup(os.remove, path)

        def make_backup(inst, mods):
            self.saved.append(["backup", inst.id, mods])
            return "made-up.zip"

        def download(fid, path):
            self.saved.append(["fetch", fid])
            with open(path, "wb") as f:
                f.write(data[fid])
        w.patch(D, "make_backup", make_backup)
        w.patch(D, "gdrive_connected", lambda: True)
        w.patch(D, "gdrive_list", lambda: [{"id": iid} for iid in data])
        w.patch(D, "gdrive_download", download)
        ways = (("upload", D.Handler.put_import, lambda iid: {"body": {}, "raw": data[iid]}, lambda iid: []),
                ("backup", D.Handler.post_backups_restore,
                 lambda iid: {"body": {"file": iid + "-20260101-0000.zip", "mods": True}},
                 lambda iid: [["backup", iid, False]]),
                ("drive", D.Handler.post_gdrive, lambda iid: {"body": {"action": "restore", "id": iid, "mods": True}},
                 lambda iid: [["fetch", iid], ["backup", iid, False]]))

        def taken(iid, route, request, saved):
            self.clean(iid)
            before = self.whole()["temporary files"]
            self.taken(iid, self.ask(route, server=iid, **request(iid)))
            self.assertEqual(self.saved, saved(iid))
            self.assertEqual(self.whole()["temporary files"], before)
        for name, route, request, saved in ways:
            with self.subTest(way=name):
                self.for_unknown(lambda: self.refused(route, **request(S5)))
                self.for_beammp(lambda iid: taken(iid, route, request, saved))


class CopyDoor(DoorWorld):
    """Handler.post_servers_create with clone_from. A copy takes over no "game": it would become a BeamMP server."""

    def body(self, src=None):
        body = {"name": "Copy", "port": 31200, "map": "utah", "start": True}
        return dict(body, clone_from=src) if src else body

    def test_it_is_refused(self):
        def check():
            for selected in ("s2", S5):                 # the door asks the server to copy, not the selected one
                self.refused(D.Handler.post_servers_create, self.body(S5), selected)
        self.for_unknown(check)

    def made(self, answers):
        """The new server: a BeamMP one, without a word about a game in its profile. Taken away again."""
        new = D.INSTANCES[self.accepted(answers)["id"]]
        self.assertEqual((D.game_of(new), "game" in new.meta, new.name, new.port()), ("beammp", False, "Copy", 31200))
        bans = [b["name"] for b in D.read_bans(new)]
        D.INSTANCES.pop(new.id)
        D.shutil.rmtree(new.SERVER_DIR)
        D.save_servers()
        return bans

    def test_a_beammp_server_is_copied(self):
        """Also while S5 is the selected server."""
        def check(iid):
            self.w.write(self.w.inst(iid).BANS_FILE, BANS)
            self.assertEqual(self.made(self.ask(D.Handler.post_servers_create, self.body(iid), S5)), ["Rude"])
        self.for_beammp(check)

    def test_a_new_server_is_made_while_the_unknown_one_is_selected(self):
        for system in ("windows", "linux"):
            with self.subTest(system):
                getattr(self.w, system)()
                self.assertEqual(self.made(self.ask(D.Handler.post_servers_create, self.body(), S5)), [])


class DeleteDoor(DoorWorld):
    """Handler.post_servers_delete. The dashboard finds only the BeamMP program, so it can't see if the program of
    another game still runs, and it would delete the world under it."""

    def batch(self, iid):
        """Mods are being added to this server right now. (Without a batch a delete would stop nothing.)"""
        job = {"job": "j1", "id": 1001, "server": iid, "t": self.w.t, "alive": self.w.t, "finished": False,
               "batch": "b1"}
        b = {"id": "b1", "server": iid, "kind": "pack", "t": self.w.t, "seen": self.w.t, "cancel": False, "halted": "",
             "finished": False, "ended": 0, "items": [{"id": 1001, "title": "Mod 1001", "job": "j1", "state": "running",
                                                       "error": ""}]}
        self.w.stack.enter_context(mock.patch.dict(D.MODB_JOBS, {"j1": job}, clear=True))
        self.w.stack.enter_context(mock.patch.dict(D.MODB_BATCHES, {"b1": b}, clear=True))
        return job, b

    def test_it_is_refused(self):
        """With the right name, with a wrong one and with none: nobody should type a name for nothing."""
        mods = self.batch(S5)
        before = copy.deepcopy(mods)

        def check():
            for confirm in (self.s5.name, "another name", None):
                for selected in ("s2", S5):             # the door asks the server to delete, not the selected one
                    self.refused(D.Handler.post_servers_delete, {"id": S5, "confirm": confirm}, selected)
            self.assertEqual(mods, before)              # the batch goes on
            self.assertTrue(os.path.isfile(self.s5.CONFIG))
        self.for_unknown(check)

    def test_a_beammp_server_is_deleted(self):
        """In the four spellings, also while S5 is the selected server."""
        for system, done in (("windows", {"keys stored": [("BEAMMP_AUTH_KEY_DOOR1", "")],
                                          "action": [["door1", "stop"]]}),
                             ("linux", {"root helper": [["delete-server", "door1"]]})):
            getattr(self.w, system)()
            for meta in SPELLINGS:
                with self.subTest(system=system, profile=meta):
                    inst = harness.make_server("door1")
                    inst.meta.update(meta)
                    job, b = self.batch("door1")
                    self.forget()
                    answers = self.ask(D.Handler.post_servers_delete, {"id": "door1", "confirm": inst.name}, S5)
                    self.assertEqual(self.accepted(answers)["note"], "Test server door1 was deleted.")
                    self.assertEqual(self.done(), done)
                    self.assertEqual((b["halted"], job.get("stop")), ("gone", True))
                    self.assertNotIn("door1", D.INSTANCES)
                    self.assertFalse(os.path.exists(inst.SERVER_DIR))


class MoveDoor(DoorWorld):
    """Handler.post_machines, "move": the server would take the place of the other computer's BeamMP server."""

    def setUp(self):
        super().setUp()
        self.other_computer()

    def test_it_is_refused(self):
        def check():
            for stop_here in (True, False):
                self.refused(D.Handler.post_machines, {"action": "move", "ip": OTHER_PC["ip"], "stop_here": stop_here})
        self.for_unknown(check)

    def test_a_beammp_server_moves(self):
        def check(iid):
            answers = self.ask(D.Handler.post_machines, {"action": "move", "ip": OTHER_PC["ip"]}, iid)
            self.assertEqual(answers, [(200, {"ok": True})])
            self.assertEqual(self.done(), {"moved": [[OTHER_PC["ip"], iid, True]]})
        self.for_beammp(check)

    def test_the_buttons_of_the_other_computer_still_work(self):
        """They are for that computer's main server, so the selected server here does not matter."""
        for act in ("start", "stop", "restart"):
            with self.subTest(act):
                self.forget()
                self.accepted(self.ask(D.Handler.post_machines, {"action": act, "ip": OTHER_PC["ip"]}, S5))
                self.assertEqual(self.done(), {"sent": [[OTHER_PC["ip"], act]]})


class TrafficDoor(DoorWorld):
    """Handler.post_roleplay_bg: "on" and "setup" would start BeamNG.drive for the server of another game. The other
    words stay: somebody who comes back from a newer version must be able to switch the traffic game off."""

    def test_on_and_setup_are_refused(self):
        for platform in ("windows", "linux"):       # (elsewhere the answer was a refusal already, for another reason)
            self.traffic_game(platform)

            def check():
                for act in ("on", "setup"):
                    self.refused(D.Handler.post_roleplay_bg, {"action": act})
            self.for_unknown(check)

    def test_a_beammp_server_gets_both(self):
        def check(iid):
            self.traffic_game()
            for act, done, named in (("setup", {"traffic game started": [[iid, True]]}, ""),
                                     ("on", {"its files": [["launcher file"]]}, iid)):
                D.APP.settings.update({"traffic_bg": ""})
                self.forget()
                self.accepted(self.ask(D.Handler.post_roleplay_bg, {"action": act}, iid))
                self.assertEqual((self.done(), D.APP.settings.get("traffic_bg")), (done, named))
        self.for_beammp(check)

    def test_the_other_words_stay_as_they_are(self):
        """The traffic game was switched on for this server, gave up once, and (for "off" and "stop") runs."""
        for iid in (S5, "s2"):
            port = self.w.inst(iid).port()
            want = {"off": ("The background traffic game is off.", {"traffic game stopped": ["off"]}, "", False),
                    "stop": ("Stopped the traffic game.", {"traffic game stopped": ["owner"]}, iid, True),
                    "retry": ("Saved - the traffic game starts again when the server runs.", {}, iid, False),
                    "check": ("The set-up looks right.", {"its files": [["join file", port]]}, iid, True),
                    "minimise": ("Saved.", {}, iid, True)}
            for act, (note, done, named, gave_up) in want.items():
                with self.subTest(server=iid, action=act):
                    tg = self.traffic_game()
                    tg.gave_up = True
                    if act in ("off", "stop"):
                        tg.run = {"sid": iid, "setup": False}
                    D.APP.settings.update({"traffic_bg": iid, "traffic_bg_min": False})
                    self.forget()
                    answers = self.ask(D.Handler.post_roleplay_bg, {"action": act, "minimise": True}, iid)
                    self.assertEqual(answers, [(200, {"ok": True, "note": note})])
                    self.assertEqual((self.done(), D.APP.settings.get("traffic_bg"), tg.gave_up),
                                     (done, named, gave_up))
                    self.assertIs(D.APP.settings.get("traffic_bg_min"), act == "minimise")
            with self.subTest(server=iid, action="a wrong word"):
                answers = self.ask(D.Handler.post_roleplay_bg, {"action": "fly"}, iid)
                self.assertEqual(answers, [(400, {"ok": False, "error": "Unknown action"})])


class SettingsDoor(DoorWorld):
    """Handler.post_config_save: an AuthKey that the owner pasted into the text is stored before the settings file is
    written. App.write_config_text refuses too late for that."""

    def pasted(self, iid):
        with open(self.w.inst(iid).CONFIG, encoding="utf-8") as f:
            text = D.toml_set(f.read(), "General", "Map", "/levels/utah/info.json")
        return {"raw": D.toml_set(text, "General", "AuthKey", KEY)}

    def test_a_pasted_key_is_not_stored(self):
        body = self.pasted(S5)
        self.assertIn(KEY, body["raw"])
        self.for_unknown(lambda: self.refused(D.Handler.post_config_save, body))

    def test_a_beammp_server_is_saved(self):
        """The key goes to the key store and leaves the text, and the rest is written."""
        def check(iid):
            inst = self.w.inst(iid)
            self.accepted(self.ask(D.Handler.post_config_save, self.pasted(iid), iid))
            self.assertEqual(self.done(), {"keys stored": [(inst.authkey_name, KEY)]})
            with open(inst.CONFIG, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("/levels/utah/info.json", text)
            self.assertNotIn(KEY, text)
        self.for_beammp(check)


class ChangeDoors(DoorWorld):
    """The pages that change things before they come to the settings file (review B): the AuthKey, the template, the
    preset and the style are refused at once, and a BeamMP server still gets all of them."""

    def setUp(self):
        super().setUp()
        self.w.patch(D.APP, "flood_tick", lambda *a: self.wrote.append(["flood tick"]))

    def test_the_authkey_is_not_stored(self):
        self.for_unknown(lambda: self.refused(D.Handler.post_authkey, {"key": KEY}))

    def test_a_beammp_server_takes_a_key(self):
        def check(iid):
            self.accepted(self.ask(D.Handler.post_authkey, {"key": KEY}, iid))
            self.assertEqual(self.stored, [(self.w.inst(iid).authkey_name, KEY)])
        self.for_beammp(check)

    def test_a_template_is_refused(self):
        self.for_unknown(lambda: self.refused(D.Handler.post_template, {"id": "drift"}))

    def test_a_beammp_server_takes_a_template(self):
        self.for_beammp(lambda iid: self.accepted(self.ask(D.Handler.post_template, {"id": "drift"}, iid)))

    def test_a_preset_is_refused(self):
        """"Most secure" also turns on flood protection, a setting of the whole computer (not on Windows)."""
        self.w.setting("flood_protect", False)
        self.for_unknown(lambda: self.refused(D.Handler.post_preset, {"id": "most_secure"}))
        self.assertIs(D.APP.settings.get("flood_protect"), False)

    def test_a_beammp_server_takes_a_preset(self):
        self.for_beammp(lambda iid: self.accepted(self.ask(D.Handler.post_preset, {"id": "low_end"}, iid)))

    def test_a_style_is_refused(self):
        body = {"id": D.load_styles()["styles"][0]["id"], "ids": [], "plan": "made up"}
        self.for_unknown(lambda: self.refused(D.Handler.post_styles_apply, body))


class ImporterDoor(DoorWorld):
    """migrate_check_opts: the Import of an old BeamMP server into an existing server of an unknown game is refused
    with the choices. Later (phase B) it would have made a backup first, and that backup pushes out the oldest one."""
    AGAIN = "The preview was made for another server - look at it again."     # (the next question after the door)

    def choices(self, target):
        with self.assertRaises(ValueError) as e:
            D.migrate_check_opts({"preview": {}}, {"target": target})
        return str(e.exception)

    def test_it_is_refused(self):
        self.for_unknown(lambda: self.assertEqual(self.choices(S5), TEXT))

    def test_a_beammp_server_is_asked_the_next_question(self):
        self.for_beammp(lambda iid: self.assertEqual(self.choices(iid), self.AGAIN))

    def test_a_new_server_is_not_refused(self):
        self.for_unknown(lambda: self.assertNotEqual(self.choices("new"), TEXT))


class DoorsOverHttp(DoorWorld):
    """The doors through the web server, on this host's own branch: the page gets 400 with the text. The last five are
    the pages of review B (the AuthKey, the template, the preset, the style and the restore of an old settings file):
    the first four write files, keys or a setting of the whole computer before they come to the settings file, and
    the restore comes to it by itself and must answer with the same text, not with a 500."""
    http = True

    def test_every_door(self):
        self.other_computer()
        self.traffic_game()
        self.w.patch(D.APP, "flood_tick", lambda *a: self.wrote.append(["flood tick"]))     # (a preset starts it)
        with open(self.s5.CONFIG, encoding="utf-8") as f:
            current = f.read()
        raw = D.toml_set(current, "General", "AuthKey", KEY)
        os.makedirs(D._hist_dir(self.s5), exist_ok=True)
        D.write_json(os.path.join(D._hist_dir(self.s5), "1-aaaaaa.json"),
                     {"t": 1, "who": "owner", "why": "a test", "text": D.redact_key(current)})
        style = D.load_styles()["styles"][0]["id"]
        for path, body in (
                ("/api/import", None),
                ("/api/servers/create", {"name": "Copy", "port": 31200, "clone_from": S5}),
                ("/api/servers/delete", {"id": S5, "confirm": self.s5.name}),
                ("/api/machines", {"action": "move", "ip": OTHER_PC["ip"]}),
                ("/api/roleplay/bg", {"action": "on"}),
                ("/api/roleplay/bg", {"action": "setup"}),
                ("/api/config/save", {"raw": raw}),
                ("/api/authkey", {"key": KEY}),
                ("/api/template", {"id": "drift"}),
                ("/api/preset", {"id": "most_secure"}),
                ("/api/styles/apply", {"id": style, "ids": [], "plan": "made up"}),
                ("/api/config/restore", {"v": "1-aaaaaa"})):
            with self.subTest(path, action=(body or {}).get("action")):
                self.forget()
                before = self.whole()
                if body is None:
                    code, answer, _ = self.client.call(path, method="PUT", raw=export_of(self.s5), headers={
                        "X-ES-Server": S5, "Content-Type": "application/zip"})
                else:
                    code, answer, _ = self.client.call(path, body, headers={"X-ES-Server": S5})
                self.assertEqual((code, answer), REFUSAL)
                # (the uploaded file is removed only after the answer)
                self.w.wait(lambda: self.whole()["temporary files"] == before["temporary files"], 10)
                self.assertEqual(self.whole(), before)
                self.assertEqual(self.done(), {})


if __name__ == "__main__":
    unittest.main()
