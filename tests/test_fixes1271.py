"""1.27.1: Stop stays a stop. On Windows EasyServer keeps its last look at the programs for 3 seconds. When the monitor
looked in just that time after a Stop, it forgot the stop, told "Server crashed" and started the server again.

Everything here is made up: the program list, taskkill, the clock and the start of the server."""
import io
import os
import time
import types
import unittest
from unittest import mock

import harness
import testguard
from harness import D


class Clock:
    """The time module for the dashboard, with a clock that only moves when the test or a sleep moves it."""

    def __init__(self):
        self.t = time.time()

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def __getattr__(self, name):
        return getattr(time, name)


class Base(unittest.TestCase):
    is_win = True

    @classmethod
    def setUpClass(cls):
        harness.owner()

    def setUp(self):
        self.inst = D.INSTANCES["main"]
        self.srv = self.inst.server
        self.clock, self.alive, self.kill_works, self.while_killing = Clock(), True, True, None
        self.started = []
        with D.LOCK:
            kept = (self.srv.expected_stop, self.srv._stop_asked, self.srv._launched, self.srv.started_at,
                    self.srv.restart_needed, dict(D._WIN_PIDS))
        self.addCleanup(self.put_back, kept)
        self.srv.expected_stop, self.srv._stop_asked, self.srv._launched = False, 0, 0
        D._WIN_PIDS.update(t=0, data={}, launchers={})
        fake = types.SimpleNamespace(run=self.run_program, Popen=self.no_start, TimeoutExpired=D.subprocess.TimeoutExpired)
        get = D.APP.settings.get
        for target, name, new in (
                (D, "IS_WIN", self.is_win), (D, "time", self.clock), (D, "subprocess", fake),
                (D, "win_server_pids", testguard.real("dashboard.win_server_pids")),
                (D, "win_launcher_pid", lambda iid, max_age=3: 0), (D, "tg_server_stopping", lambda iid: None),
                (D, "control", self.control),
                (D.ServerManager, "status", D.ServerManager.real_status if self.is_win else self.linux_status),
                (D.ServerManager, "action", D.ServerManager.real_action),
                (D.ServerManager, "_win_start", lambda srv: self.started.append(srv.inst.id)),
                (D.APP.settings, "get", lambda k, *a: True if k == "auto_restart" else get(k, *a)),
                (D.APP, "save_state", lambda *a, **k: None)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(D.APP.notifier, "add")
        self.add = p.start()
        self.addCleanup(p.stop)
        D.use_server("main")
        self.S = D.APP._monitor_init(self.inst)
        self.S["maint_next"] = self.clock.t + 10 ** 6       # the five-minute upkeep has its own tests
        self.one_pass()
        self.assertEqual(self.S["last"]["state"], "running")

    def put_back(self, kept):
        with D.LOCK:
            (self.srv.expected_stop, self.srv._stop_asked, self.srv._launched, self.srv.started_at,
             self.srv.restart_needed) = kept[:5]
            D._WIN_PIDS.clear()
            D._WIN_PIDS.update(kept[5])

    def run_program(self, argv, **kw):
        out = ""
        if argv[0] == "taskkill":
            self.assertEqual(argv[1:3], ["/PID", "4242"])
            if self.while_killing:
                self.while_killing()
            self.alive = self.alive and not self.kill_works
        else:
            self.assertEqual(argv[0], "powershell.exe")
            self.assertIn("Win32_Process", argv[-1])
            if self.alive:
                out = "4242|10|10|BeamMP-Server.exe|%s|BeamMP-Server.exe\n" % D.EXE
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def no_start(self, *a, **k):
        raise AssertionError("a program was started: %r" % (a,))

    def control(self, what, **kw):
        raise AssertionError("the root helper was asked: %s" % what)

    def linux_status(self):
        raise AssertionError("not used here")

    def one_pass(self, after=0):
        self.clock.t += after
        D.APP._monitor_one(self.inst, self.S)

    def told(self):
        return [c[0][0] for c in self.add.call_args_list if c[0][0] in ("crash", "stopped")]


@unittest.skipUnless(D.IS_WIN, "the Windows branch of the monitor")
class Windows(Base):
    def stop_and_look(self, first):
        self.assertTrue(self.srv.action("stop")["ok"])
        self.assertFalse(self.alive)
        self.one_pass(first)
        for _ in range(8):                                  # more than the minute
            self.one_pass(10)
        self.assertEqual((self.told(), self.started), ([], []), "first look %s s after the stop" % first)
        self.assertEqual(self.S["last"]["state"], "stopped")
        self.assertFalse(self.srv.expected_stop)

    def test_a_stop_is_never_a_crash(self):
        for first in (0, 0.5, 1.4, 1.6, 3, 5, 9.9):
            with self.subTest(first=first):
                self.alive = True
                self.one_pass(100)
                self.assertEqual(self.S["last"]["state"], "running")
                self.stop_and_look(first)

    def test_the_monitor_looks_between_the_press_and_the_kill(self):
        self.while_killing = self.one_pass
        self.stop_and_look(5)

    def test_a_server_that_moved_away_is_stopped_once(self):
        with mock.patch.object(D, "moved_note", lambda inst: "moved to another computer"):
            for _ in range(9):
                self.one_pass(10)
        self.assertFalse(self.alive)
        self.assertEqual((self.told(), self.started), (["stopped"], []))        # (told once: it was moved away)

    def test_a_crash_is_still_a_crash(self):
        self.alive = False
        self.one_pass(10)
        self.one_pass(10)
        self.assertEqual((self.told(), self.started), (["crash"], ["main"]))

    def test_a_crash_long_after_a_stop_that_did_not_work(self):
        self.kill_works = False
        self.srv.action("stop")
        for _ in range(7):
            self.one_pass(10)
        self.assertFalse(self.srv.expected_stop)
        self.alive = False
        self.one_pass(10)
        self.assertEqual((self.told(), self.started), (["crash"], ["main"]))

    def test_a_crash_right_after_stop_and_start(self):
        self.srv.action("stop")
        self.one_pass(5)
        self.srv.action("start")
        self.assertFalse(self.srv.stop_under_way())
        self.alive = True
        self.one_pass(10)
        self.alive = False
        self.one_pass(10)
        self.assertEqual((self.told(), self.started), (["crash"], ["main", "main"]))


    def test_the_start_itself_ends_the_minute(self):
        self.srv.action("stop")
        self.assertTrue(self.srv.stop_under_way())
        self.clock.t += 1
        with mock.patch.object(D.subprocess, "Popen", lambda *a, **k: self.started.append("program")), \
                mock.patch.dict(self.inst.meta, {"limits": {}}):
            testguard.real("dashboard.ServerManager._win_start")(self.srv)
        self.assertEqual(self.started, ["program"])
        self.assertFalse(self.srv.stop_under_way() or self.srv.expected_stop)

    def update(self, swap):
        tmp = D.EXE + ".download"
        self.addCleanup(lambda: os.path.exists(tmp) and os.remove(tmp))
        fake_os = types.SimpleNamespace(replace=swap, path=os.path, remove=os.remove)
        with mock.patch.object(D.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"MZ made up")), \
                mock.patch.object(D, "INSTANCES", {"main": self.inst}), mock.patch.object(D, "os", fake_os):
            return testguard.real("dashboard.ServerManager.update")(self.srv)

    def test_an_update_starts_the_servers_again(self):
        swapped = []
        self.assertTrue(self.update(lambda a, b: swapped.append((a, b)))["ok"])
        self.assertEqual((swapped, self.started, self.alive), ([(D.EXE + ".download", D.EXE)], ["main"], False))

    def test_an_update_that_fails_starts_the_servers_again(self):
        def locked(a, b):
            raise PermissionError("made up: the program is in use")
        with self.assertRaises(PermissionError):
            self.update(locked)
        self.assertEqual((self.started, self.alive), (["main"], False))


class Linux(Base):
    """The same on Linux and in Docker (their look at the server is made up here): the monitor still saw "running" while the server was being stopped, and then told
    "The BeamMP server stopped (not from the dashboard)"."""
    is_win = False

    def control(self, what, **kw):
        if what == "stop":
            self.one_pass()
            self.alive = False
        return {"ok": True, "msg": "done"}

    def linux_status(self):
        return {"state": "running" if self.alive else "stopped", "pid": 0, "uptime": 0, "restarts": 0}

    def test_a_stop_from_the_dashboard(self):
        self.srv.action("stop")
        for _ in range(8):
            self.one_pass(10)
        self.assertEqual(self.told(), [])
        self.assertFalse(self.srv.expected_stop)

    def test_a_stop_from_somewhere_else(self):
        self.alive = False
        self.one_pass(10)
        self.assertEqual(self.told(), ["stopped"])


if __name__ == "__main__":
    unittest.main()
