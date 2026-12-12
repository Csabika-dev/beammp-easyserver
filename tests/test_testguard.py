"""The test guard itself (tests/testguard.py): a test run can't touch a real install on the PC it runs on.

Only made-up commands, made-up process rows and made-up addresses are used. Under every program start and every
connection the real Windows call is replaced by a recorder first, so even a broken guard could start, end or reach
nothing: the recorder would only write it down (and the test would fail).
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import ast
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import harness
from harness import D

G = testguard
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WIN = os.name == "nt"
NOWHERE = r"C:\es-guard-test-nowhere" if WIN else "/es-guard-test-nowhere"   # no such folder: nothing there can run
MADE_UP_PID = 2147483632            # far above any real process id
START = "start-serv" + "er.ps1"     # the start script's name (never written whole into a command line here)
# Files other helpers are changing on 12 Dec 2026: they get "import testguard" as their first import once those
# helpers are done (the main session adds it). Until then they are guarded only inside a whole-suite run.
PENDING = {"test_feedback_ui.py", "test_pingkick_card.py"}


class Recorder:
    """Stands in for the real program start / connect under the guard: writes down, starts nothing."""

    def __init__(self):
        self.calls = []

    def child(self, popen, args, *rest):
        self.calls.append(args)
        popen.pid = -1

    def connect(self, sock, addr):
        self.calls.append(addr)


def recorded():
    r = Recorder()
    return r, mock.patch.dict(G._ORIG, {"execute_child": r.child, "system": lambda c: r.calls.append(c) or 0,
                                        "sock.connect": r.connect, "sock.connect_ex": lambda s, a: r.calls.append(a) or 0,
                                        "sock.sendto": lambda s, d, *a: r.calls.append(a[-1]) or len(d),
                                        "sock.bind": lambda s, a: r.calls.append(a)})


class Folders(unittest.TestCase):
    @unittest.skipUnless(WIN, "the user folders are moved on Windows")
    def test_user_folders_are_the_runs_own(self):
        for var in ("LOCALAPPDATA", "APPDATA", "ProgramData", "ALLUSERSPROFILE", "USERPROFILE", "TEMP", "TMP"):
            self.assertTrue(G._under(os.environ[var], G.ROOT), (var, os.environ[var]))
            self.assertNotEqual(G._norm(os.environ[var]), G._norm(G.REAL_ENV[var] or NOWHERE), var)
        self.assertTrue(G._under(tempfile.gettempdir(), G.ROOT))
        self.assertTrue(G._under(harness.TMP, G.ROOT), "the harness folder is made after the move")

    def test_product_switches_are_gone(self):
        for var in ("DASHBOARD_PORT", "VT_API_KEY", "SERVER_PORT", "EASY_CONTAINER", "ES_LOGIN_SERVICE"):
            self.assertNotIn(var, os.environ)
        self.assertTrue(G._under(os.environ["BEAMMP_DIR"], G._ORIG["tempdir"]) or G._under(os.environ["BEAMMP_DIR"], G.ROOT),
                        "only the harness's own folder")

    @unittest.skipUnless(WIN, "Windows")
    def test_the_markers_the_dashboard_reads_are_in_the_runs_folder(self):
        self.assertTrue(G._under(os.path.join(os.environ["LOCALAPPDATA"], "BeamMP-EasyServer"), G.ROOT))
        with mock.patch.object(D, "_WIN_PIDS", {"t": 0, "data": {}, "launchers": {}}):
            self.assertEqual(D.win_launcher_pid("main"), 0)


class Programs(unittest.TestCase):
    REFUSED = [
        [NOWHERE + r"\taskkill.exe", "/PID", str(MADE_UP_PID), "/T", "/F"],
        ["schtasks", "/End", "/TN", "BeamMP Dashboard (EasyServer)"],
        ["shutdown", "/s", "/t", "0"],
        ["powercfg", "/hibernate", "off"],
        ["netsh", "advfirewall", "set", "allprofiles", "state", "off"],
        ["sc", "stop", "made-up-service"],
        ["reg", "add", r"HKCU\Software\made-up", "/f"],
        ["wmic", "process", "where", "name='made-up.exe'", "delete"],
        ["rundll32", "powrprof.dll,SetSuspendState", "0,1,0"],
        ["msiexec", "/i", NOWHERE + r"\x.msi"],
        ["powershell.exe", "-NoProfile", "-Command", "Stop-Process -Id %d -Force" % MADE_UP_PID],
        ["powershell.exe", "-NoProfile", "-Command", "Get-Process made-up | Stop-Process"],
        ["powershell.exe", "-NoProfile", "-Command", "Unregister-ScheduledTask -TaskName made-up -Confirm:$false"],
        ["powershell.exe", "-NoProfile", "-Command", "Stop-Service made-up"],
        ["powershell.exe", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name='made-up.exe'\""],
        ["powershell.exe", "-NoProfile", "-Command", "Start-Process powershell.exe -Verb RunAs"],
        ["powershell.exe", "-NoProfile", "-Command", "Invoke-WebRequest http://example.invalid/"],
        ["powershell.exe", "-NoProfile", "-Command", "& '%s\\made-up.ps1'" % NOWHERE],
        ["powershell.exe", "-NoProfile", "-EncodedCommand", "ZQBjAGgAbwAgAHgA"],
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", NOWHERE + "\\" + START, "-Auto"],
        ["cmd", "/c", "taskkill /IM made-up.exe"],
        ["cmd", "/c", NOWHERE + r"\made-up.bat"],
        [sys.executable, os.path.join(ROOT, "dashboard", "dashboard.py")],
        [sys.executable, "-I", os.path.join(NOWHERE, "runner.py"), "apply-windows", "--id", "x"],
        [sys.executable, "-m", "made_up_module"],
        [NOWHERE + r"\BeamMP-Server.exe", "--version"],
        [NOWHERE + r"\made-up-installer.exe"],
        ["netstat", "-b"],
        ["ssh-keygen", "-R", "192.168.0.50", "-f", NOWHERE + r"\known_hosts"],
        ["ssh", "pi@192.168.0.50", "made-up"],
        [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"),
         "-RemoveDefinitions", "-All"],
        ["git", "push"],
        ["git", "-C", ROOT, "reset", "--hard"],
        ["python", r"C:\BeamMP-Server\EasyServer\dashboard\dashboard.py"],
    ]

    @unittest.skipUnless(WIN, "the Windows allow-list")
    def test_each_dangerous_command_is_refused_before_it_starts(self):
        r, p = recorded()
        with p:
            for cmd in self.REFUSED:
                with self.subTest(cmd=cmd[:3]):
                    with G.expect_refused() as why:
                        subprocess.Popen(cmd)
                    self.assertIn("testguard refused", why[0])
                    self.assertIn(os.path.basename(cmd[0]).split(".")[0].lower(), why[0].lower())
        self.assertEqual(r.calls, [], "nothing reached the real program start")

    @unittest.skipUnless(WIN, "the Windows allow-list")
    def test_what_the_suite_needs_is_allowed(self):
        tmp = tempfile.mkdtemp()
        ps1 = os.path.join(tmp, "t.ps1")
        with open(ps1, "w", encoding="ascii") as f:
            f.write("function Stop-Process { param($Id) }\nStop-Process -Id 1\n'ok'\n")
        bat = os.path.join(tmp, "Made-Up.bat")
        with open(bat, "w", encoding="ascii") as f:
            f.write("@echo off\n")
        allowed = [[sys.executable, "-c", "pass"], [sys.executable, "-I", "-", "x"],
                   [sys.executable, os.path.join(ROOT, "dashboard", "selfupdate.py"), "--help"],
                   ["node", "-e", "1"], ["lua", os.path.join(HERE, "plugin_test.lua")], ["luac", "-p", "x.lua"],
                   ["git", "-C", ROOT, "show", "HEAD:README.md"],
                   [r"C:\Program Files\Git\bin\bash.exe", "-n", "x.sh"],
                   [r"C:\Program Files\Git\bin\bash.exe", "-c", "echo made-up"],
                   ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1],
                   ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$PSVersionTable.PSVersion.Major"],
                   ["cmd", "/c", "mklink", "/J", os.path.join(tmp, "a"), os.path.join(tmp, "b")],
                   'cmd.exe /c ""%s" x"' % bat,
                   [os.path.join(tmp, "playit-1.0.exe"), "-n", "1", "127.0.0.1"], ["netstat", "-ano"], ["netstat", "-e"],
                   ["ssh-keygen", "-F", "192.168.0.50", "-f", os.path.join(tmp, "known_hosts")],
                   [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"),
                    "-Scan", "-ScanType", "3", "-File", os.path.join(tmp, "mod.zip"), "-DisableRemediation"]]
        r, p = recorded()
        with p:
            for cmd in allowed:
                with self.subTest(cmd=cmd if isinstance(cmd, str) else cmd[:3]):
                    subprocess.Popen(cmd)
        self.assertEqual(len(r.calls), len(allowed), "each one reached the (recorded) program start")
        for pid in (-1,):
            G.STARTED.pop(pid, None)

    @unittest.skipUnless(WIN, "the start script runs on Windows")
    def test_the_start_script_copy_only_for_a_made_up_server_without_a_real_program(self):
        tmp = tempfile.mkdtemp()
        es = os.path.join(tmp, "srv", "EasyServer")
        os.makedirs(es)
        script = os.path.join(es, START)
        with open(script, "w", encoding="ascii") as f:
            f.write("'made-up'\n")
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script, "-Auto"]
        own = dict(os.environ, LOCALAPPDATA=os.path.join(tmp, "local"))
        G.check_command(cmd + ["-Server", "t1"], env=own)                       # no program: it can't start a server
        for sid in ("main", "s2"):                                              # ids of a real install
            with G.expect_refused():
                G.check_command(cmd + ["-Server", sid], env=own)
        with G.expect_refused():
            G.check_command(cmd + ["-Server", "t1"], env=dict(own, LOCALAPPDATA=G.REAL_ENV["LOCALAPPDATA"] or NOWHERE))
        with open(os.path.join(tmp, "srv", "BeamMP-Server.exe"), "wb") as f:
            f.write(b"MZ made-up")                                              # looks like a program
        with mock.patch.object(G, "ON_CI", False):
            with G.expect_refused() as why:
                G.check_command(cmd + ["-Server", "t1"], env=own)
        self.assertIn("BeamMP-Server.exe", why[0])

    @unittest.skipUnless(WIN, "Windows")
    def test_a_child_with_the_real_user_folders_is_refused(self):
        env = dict(os.environ, LOCALAPPDATA=G.REAL_ENV["LOCALAPPDATA"] or NOWHERE)
        with G.expect_refused():
            G.check_command([sys.executable, "-c", "pass"], env=env)

    def test_programs_that_change_the_pc_are_refused_everywhere(self):
        r, p = recorded()
        with p:
            for prog in ("shutdown", "reboot", "pkill", "killall", "taskkill", "schtasks"):
                with G.expect_refused():
                    subprocess.Popen([os.path.join(NOWHERE, prog), "made-up"])
        self.assertEqual(r.calls, [])

    def test_os_level_starts_go_through_the_same_check(self):
        r, p = recorded()
        with p:
            with G.expect_refused():
                os.system("shutdown /s /t 0" if WIN else "shutdown -h now")
            if hasattr(os, "startfile"):
                with G.expect_refused():
                    os.startfile(os.path.join(NOWHERE, "made-up.exe"))
            with G.expect_refused():
                os.spawnv(os.P_NOWAIT, os.path.join(NOWHERE, "taskkill"), ["taskkill", "/PID", str(MADE_UP_PID)])
            with G.expect_refused():
                os.execv(os.path.join(NOWHERE, "shutdown"), ["shutdown", "now"])
            if WIN:
                import _winapi
                with G.expect_refused():
                    _winapi.CreateProcess(None, NOWHERE + r"\taskkill.exe /PID %d" % MADE_UP_PID, None, None, False,
                                          0, None, None, None)
        self.assertEqual(r.calls, [])


class Network(unittest.TestCase):
    def test_a_real_installs_ports_are_never_reached_or_taken(self):
        r, p = recorded()
        with p:
            for port in (30814, 30815, 30824):
                s = socket.socket()
                self.addCleanup(s.close)
                with G.expect_refused():
                    s.connect(("127.0.0.1", port))
                with G.expect_refused():
                    s.bind(("127.0.0.1", port))
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(u.close)
            with G.expect_refused():
                u.sendto(b"made-up", ("127.0.0.1", 30814))
        self.assertEqual(r.calls, [])

    @unittest.skipUnless(WIN, "the loopback-only network is for Windows")
    def test_only_the_loopback(self):
        r, p = recorded()
        with p:
            s = socket.socket()
            self.addCleanup(s.close)
            for addr in (("192.0.2.1", 443), ("8.8.8.8", 53), ("192.168.1.20", 30814), ("example.invalid", 80)):
                with G.expect_refused():
                    s.connect(addr)
            with G.expect_refused():
                s.connect_ex(("198.51.100.7", 80))
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(u.close)
            with G.expect_refused():
                u.sendto(b"M-SEARCH", ("239.255.255.250", 1900))
            with G.expect_refused():
                s.bind(("0.0.0.0", 0))
            # tlsgen.local_ips(): a UDP "connect" only asks Windows for this PC's address; nothing may be sent on it
            u2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(u2.close)
            u2.connect(("10.255.255.255", 1))
            for send in (lambda: u2.send(b"x"), lambda: u2.sendall(b"x"), lambda: u2.sendto(b"x", ("127.0.0.1", 9))):
                with G.expect_refused():
                    send()
            s.connect(("127.0.0.1", 9))
            s.connect(("127.0.3.4", 9))
            s.connect(("localhost", 9))
        self.assertEqual(r.calls, [("10.255.255.255", 1), ("127.0.0.1", 9), ("127.0.3.4", 9), ("localhost", 9)])
        with G.expect_refused():
            socket.getaddrinfo("backend.beammp.com", 443)
        with G.expect_refused():
            socket.gethostbyaddr("192.0.2.1")
        self.assertTrue(socket.getaddrinfo("127.0.0.1", 80))

    def test_the_test_dashboard_still_answers(self):
        st, body, _ = harness.Client(harness.start()).call("/api/session")
        self.assertEqual(st, 200, body)


ROWS_HERE = None     # set in Processes.setUp (they need the harness folder)


@unittest.skipUnless(WIN, "the process look-ups are Windows code")
class Processes(unittest.TestCase):
    """Two made-up command lines of a "main" game server: one in the test's folder, one in another folder (like the
    owner's real server). The look-up returns only what the test fed it, never what the PC "has"."""

    def setUp(self):
        here = os.path.join(harness.SRV, "BeamMP-Server.exe")
        other = r"D:\Somewhere\Else\BeamMP-Server.exe"
        self.here = '4000000001|0|0|BeamMP-Server.exe|%s|"%s" --config="%s\\ServerConfig.run.toml"' % (here, here, harness.TMP)
        self.other = '4000000002|0|0|BeamMP-Server.exe|%s|"%s" --config="D:\\Somewhere\\Else\\ServerConfig.run.toml"' % (
            other, other)
        harness.start()                 # D.APP: a stop also tells the traffic game

    def the_pc_has_both(self):
        """subprocess.run as if Windows listed both servers: the guard's look-up must not even ask."""
        asked = []
        out = "\n".join([self.here, self.other]) + "\n"
        return asked, mock.patch.object(D.subprocess, "run", lambda *a, **k: asked.append(a) or mock.Mock(stdout=out, returncode=0))

    def test_an_empty_feed_finds_nothing(self):
        asked, p = self.the_pc_has_both()
        with p:
            self.assertEqual(D.win_server_pids(max_age=0), {})
        self.assertEqual(asked, [], "the guard's look-up never asks Windows")

    def test_only_the_fed_row_is_found(self):
        asked, p = self.the_pc_has_both()
        with p, G.fed(server_rows=self.here + "\n"):
            self.assertEqual(D.win_server_pids(max_age=0)["main"]["pid"], 4000000001)
        with p, G.fed(server_rows=self.other + "\n"):
            # the product takes any folder's server with that run config for "main": only because the test fed it
            self.assertEqual(D.win_server_pids(max_age=0)["main"]["pid"], 4000000002)
        self.assertEqual(asked, [])

    def test_the_real_look_up_is_refused(self):
        r, p = recorded()
        with p, G.expect_refused() as why:
            G.real("dashboard.win_server_pids")(max_age=0)
        self.assertIn("Win32_Process", why[0])
        self.assertEqual(r.calls, [])

    def test_a_real_stop_ends_nothing(self):
        srv = D.ServerManager(mock.Mock(id="main", meta={}, SERVER_DIR=harness.SRV))
        r, p = recorded()
        with p, mock.patch.object(D.time, "sleep", lambda s: None):
            self.assertEqual(D.ServerManager.real_action(srv, "stop"), {"ok": True, "msg": "done"})   # found nothing
            with G.fed(server_rows=self.other + "\n"), G.expect_refused() as why:
                D.ServerManager.real_action(srv, "stop")                         # a made-up pid: taskkill refused
        self.assertIn("taskkill", why[0])
        self.assertEqual(r.calls, [])

    def test_starts_updates_limits_and_sleep_are_refused(self):
        srv = D.ServerManager(mock.Mock(id="t1", meta={}, SERVER_DIR=harness.SRV))
        for call in (lambda: srv._win_start(), lambda: srv.update(), lambda: D.win_sleep(),
                     lambda: D.win_apply_limits(mock.Mock(id="t1", meta={"limits": {"cpu_cores": 1}})),
                     lambda: G.real("dashboard.win_sleep")()):
            with G.expect_refused():
                call()

    def test_ending_a_process_this_run_did_not_start_is_refused(self):
        with G.expect_refused():
            D._tg_end(MADE_UP_PID, r"D:\Games\BeamNG.drive.exe", 1)
        with G.expect_refused():
            D.win_proc_stop(MADE_UP_PID, r"D:\made-up.exe")
        with G.expect_refused():
            os.kill(MADE_UP_PID, 9)
        import selfupdate
        with G.expect_refused():
            selfupdate._kill(MADE_UP_PID)
        with G.expect_refused():
            selfupdate.apply_windows("made-up", NOWHERE)
        self.assertFalse(D.win_proc_alive(MADE_UP_PID, r"D:\made-up.exe"), "looking (not ending) still works")

    def test_the_traffic_game_list_is_what_was_fed(self):
        self.assertEqual(D._tg_procs(), [])
        row = {"pid": MADE_UP_PID, "ppid": 1, "exe": r"D:\Games\BeamNG.drive.exe", "created": 1, "cmd": "made-up"}
        with G.fed(tg_rows=[row]):
            self.assertEqual(D._tg_procs(), [row])


class Backstop(unittest.TestCase):
    """Python's audit hook: it holds even when a wrapper is gone. sys.audit() only raises the event, it opens, starts
    and connects nothing."""

    @unittest.skipUnless(WIN, "the real install's folders are Windows paths")
    def test_the_real_install_and_user_folders_are_never_opened(self):
        roots = G.forbidden_roots()
        self.assertIn(os.path.normcase(r"C:\BeamMP-Server"), roots)
        self.assertIn(os.path.normcase(os.path.join(G.REAL_ENV["LOCALAPPDATA"], "BeamMP-EasyServer")), roots)
        for event, args in (("open", (r"C:\BeamMP-Server\ServerConfig.toml", "r", 0)), ("os.listdir", (r"c:\beammp-server",)),
                            ("os.scandir", (r"C:\BeamMP-Server\Resources\Client",)),
                            ("os.remove", (os.path.join(G.REAL_ENV["LOCALAPPDATA"], "BeamMP-EasyServer", "starting.main"), -1)),
                            ("shutil.rmtree", (os.path.join(G.REAL_ENV["ProgramData"] or NOWHERE, "BeamMP-EasyServer"), None))):
            with self.subTest(event=event), G.expect_refused():
                sys.audit(event, *args)
        sys.audit("open", os.path.join(harness.TMP, "x.txt"), "r", 0)          # the test's own folder: fine

    def test_programs_and_connections_are_checked_again(self):
        with G.expect_refused():
            sys.audit("subprocess.Popen", None, [os.path.join(NOWHERE, "shutdown"), "now"], None, None)
        with G.expect_refused():
            sys.audit("socket.connect", socket.socket(), ("127.0.0.1", 30815))
        with G.expect_refused():
            sys.audit("socket.bind", socket.socket(), ("127.0.0.1", 30814))
        if WIN:
            with G.expect_refused():
                sys.audit("subprocess.Popen", None, NOWHERE + r"\taskkill.exe /PID %d /F" % MADE_UP_PID, None, None)
            with G.expect_refused():
                sys.audit("socket.connect", socket.socket(), ("192.0.2.1", 443))
            with G.expect_refused():
                sys.audit("socket.getaddrinfo", "backend.beammp.com", 443, 0, 0, 0)
            with G.expect_refused():
                sys.audit("os.kill", MADE_UP_PID, 9)


class FailsLoudly(unittest.TestCase):
    def test_a_refusal_that_product_code_swallowed_still_fails_the_test(self):
        class Inner(unittest.TestCase):
            def test_swallowed(self):
                try:
                    socket.socket().connect(("127.0.0.1", 30815))
                except Exception:                    # noqa: BLE001  (what careless product code does)
                    pass
        r, p = recorded()
        with p:
            res = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(Inner).run(res)
        self.assertEqual(len(res.failures), 1, res.failures)
        self.assertIn("testguard refused", res.failures[0][1])
        self.assertIn("30815", res.failures[0][1])
        self.assertEqual(r.calls, [])

    def test_the_refusal_is_an_assertion_error(self):
        self.assertTrue(issubclass(G.GuardRefused, AssertionError))


# ----------------------------------------------------------------------------- every test file loads the guard
_HELPERS = {"harness", "testguard", "demo_record"}


def _project_modules():
    names = set()
    for d in ("dashboard", "linux", "tools", "docker", "wake", "tests"):
        try:
            names |= {f[:-3] for f in os.listdir(os.path.join(ROOT, d)) if f.endswith(".py")}
        except OSError:
            pass
    return names


def _harmless(stmt, project):
    """A top-level statement that may come before the guard: stdlib imports, names, functions, classes, path set-up."""
    if isinstance(stmt, ast.Import):
        return all(a.name.split(".")[0] not in project for a in stmt.names)
    if isinstance(stmt, ast.ImportFrom):
        return stmt.level == 0 and (stmt.module or "").split(".")[0] not in project
    if isinstance(stmt, (ast.FunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign)):
        return True
    if isinstance(stmt, ast.Expr):
        v = stmt.value
        if isinstance(v, ast.Constant):
            return True
        return (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                and ast.unparse(v.func) in ("sys.path.insert", "sys.path.append"))
    if isinstance(stmt, (ast.If, ast.Try)):
        body = list(stmt.body) + list(getattr(stmt, "orelse", [])) + list(getattr(stmt, "finalbody", []))
        for h in getattr(stmt, "handlers", []):
            body += h.body
        return all(_harmless(s, project) for s in body)
    return False


def guard_first(path, project=None):
    """"" when the file loads the guard (testguard, or harness / demo_record which load it) before anything that
    could act, else why not."""
    project = project or _project_modules()
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    for stmt in tree.body:
        names = []
        if isinstance(stmt, ast.Import):
            names = [a.name.split(".")[0] for a in stmt.names]
        elif isinstance(stmt, ast.ImportFrom) and stmt.level == 0:
            names = [(stmt.module or "").split(".")[0]]
        helpers = [n for n in names if n in _HELPERS or (n.startswith("test_") and os.path.isfile(os.path.join(HERE, n + ".py")))]
        if helpers:
            n = helpers[0]
            if n in ("testguard", "harness"):
                return ""
            return guard_first(os.path.join(HERE, n + ".py"), project) and "%s does not load the guard first" % n
        if not _harmless(stmt, project):
            return "line %d runs or imports project code before the guard" % stmt.lineno
    return "the guard is never imported"


class EveryFile(unittest.TestCase):
    def test_every_test_file_loads_the_guard_first(self):
        project = _project_modules()
        bad = {}
        for f in sorted(os.listdir(HERE)):
            if f.startswith("test_") and f.endswith(".py") and f not in PENDING:
                why = guard_first(os.path.join(HERE, f), project)
                if why:
                    bad[f] = why
        self.assertEqual(bad, {}, "add 'import testguard  # noqa: F401' as the first import of these files")

    def test_the_helper_scripts_load_it(self):
        for f in ("harness.py", "demo_record.py"):
            self.assertEqual(guard_first(os.path.join(HERE, f)), "", f)
        with open(os.path.join(HERE, "harness.py"), encoding="utf-8") as fh:
            first = next(l for l in fh if l.startswith(("import ", "from ")))
        self.assertTrue(first.startswith("import testguard"), first)

    def test_pending_files_are_still_pending(self):
        """When a pending file got its line, it must leave PENDING (so it is checked like the rest)."""
        for f in sorted(PENDING):
            p = os.path.join(HERE, f)
            if os.path.exists(p):
                self.assertTrue(guard_first(p), "%s loads the guard now: remove it from PENDING" % f)

    def test_the_guard_is_in_place(self):
        self.assertTrue(G.installed())
        self.assertIs(subprocess.Popen._execute_child, G._guarded_execute_child)
        self.assertEqual(socket.socket.connect.__name__, "connect")
        self.assertIsNot(socket.socket.connect, G._ORIG["sock.connect"])


if __name__ == "__main__":
    unittest.main()
