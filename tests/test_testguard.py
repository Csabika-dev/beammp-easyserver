"""The test guard itself (tests/testguard.py): a test run can't touch a real install on the PC it runs on.

Only made-up commands, made-up process rows and made-up addresses are used. Under every program start and every
connection the real Windows call is replaced by a recorder first, so even a broken guard could start, end or reach
nothing: the recorder would only write it down (and the test would fail).
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import ast
import os
import shutil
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
PENDING = set()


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

    @unittest.skipUnless(WIN, "Windows")
    def test_no_proxy_is_used(self):
        """With a proxy on this PC, a request for an outside address would look like a connection to 127.0.0.1."""
        import urllib.request
        self.assertEqual([k for k in os.environ if k.upper().endswith("_PROXY") and k.upper() != "NO_PROXY"], [])
        self.assertEqual(urllib.request.getproxies(), {"no": "*"})
        self.assertTrue(urllib.request.proxy_bypass("backend.beammp.com"))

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
        # (the sceptic's round) project code in a Python that does not load the guard, however the switch is written
        [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, 'made-up'); import dashboard as D"],
        [sys.executable, "-S", "-c", "import selfupdate"],
        [sys.executable, "-E", "-c", "from control import main"],
        [sys.executable, "-Ic", "import dashboard"],
        [sys.executable, "-Im", "made_up_module"],
        [sys.executable, "-I", "-c", "import runpy; runpy.run_path('made-up.py')"],
        [sys.executable, "-I", "-c", "open(r'%s').read()" % os.path.join(ROOT, "dashboard", "dashboard.py")],
        [sys.executable, "-I", "-", "made-up"],
        [sys.executable, "-E", os.path.join(ROOT, "tools", "i18n.py"), "server", "de"],
        # PowerShell: text from standard input, and the short names and .NET ways of the refused commands
        ["powershell.exe", "-NoProfile", "-Command", "-"],
        ["powershell.exe", "-NoProfile", "-Command", "kill -Id %d -Force" % MADE_UP_PID],
        ["powershell.exe", "-NoProfile", "-Command", "spps -Id %d" % MADE_UP_PID],
        ["powershell.exe", "-NoProfile", "-Command", "[Diagnostics.Process]::GetProcessById(%d).Kill()" % MADE_UP_PID],
        ["powershell.exe", "-NoProfile", "-Command", "Get-CimInstance CIM_Process"],
        ["powershell.exe", "-NoProfile", "-Command", "irm http://example.invalid/"],
        ["powershell.exe", "-NoProfile", "-Command", "[Net.Sockets.TcpClient]::new('192.0.2.1', 80)"],
        ["powershell.exe", "-NoProfile", "-Command", "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"],
        ["powershell.exe", "-NoProfile", "-Command", "iex ('Stop' + '-Process -Id %d')" % MADE_UP_PID],
        ["powershell.exe", "-NoProfile", "-Command",
         "Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'made-up.lnk')"],
        ["powershell.exe", "-NoProfile", "-Command", "(New-Object -ComObject WScript.Shell).Run('made-up.exe')"],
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
        allowed = [[sys.executable, "-c", "pass"], [sys.executable, "-", "x"],
                   [sys.executable, "-I", "-c", "import time; time.sleep(1)"],      # no project code: fine without the guard
                   [sys.executable, "-I", os.path.join(ROOT, "dashboard", "selfupdate.py"), "--help"],
                   [sys.executable, "-c", "import sys; sys.path.insert(0, 'made-up'); import dashboard as D"],   # loads the guard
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

    @unittest.skipUnless(WIN, "Windows")
    def test_a_python_without_the_guard_runs_no_project_code(self):
        """The guard reaches a second Python through PYTHONPATH. An environment without it switches the guard off
        like -I does: then only text of the test's own that loads no project module may run."""
        bare = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        self.assertTrue(G._guard_reaches(None))
        self.assertTrue(G._guard_reaches(dict(os.environ)))
        self.assertFalse(G._guard_reaches(bare))
        tmp = tempfile.mkdtemp()
        plain, loads = os.path.join(tmp, "plain.py"), os.path.join(tmp, "loads.py")
        with open(plain, "w", encoding="ascii") as f:
            f.write("import json, os, sys, time\ntime.sleep(1)\n")
        with open(loads, "w", encoding="ascii") as f:
            f.write("import sys\nsys.path.insert(0, sys.argv[1])\nimport dashboard\n")
        G.check_command([sys.executable, "-c", "import time"], env=bare)
        G.check_command([sys.executable, plain], env=bare)
        G.check_command([sys.executable, loads, "made-up"], env=dict(os.environ))      # with the guard inside: fine
        for cmd in ([sys.executable, "-c", "import dashboard"], [sys.executable, loads, "made-up"],
                    [sys.executable, "-", "made-up"], [sys.executable, os.path.join(ROOT, "tools", "i18n.py")]):
            with self.subTest(cmd=cmd[1:2]), G.expect_refused() as why:
                G.check_command(cmd, env=bare)
            self.assertIn("does not load the test guard", why[0])

    @unittest.skipUnless(WIN, "Windows")
    def test_a_child_pointed_at_a_real_install_is_refused(self):
        with G.expect_refused() as why:
            G.check_command([sys.executable, "-c", "pass"], env=dict(os.environ, BEAMMP_DIR=r"C:\BeamMP-Server"))
        self.assertIn("BEAMMP_DIR", why[0])

    @unittest.skipUnless(WIN, "batch files are Windows")
    def test_a_batch_file_is_read_and_so_is_the_script_next_to_it(self):
        tmp = tempfile.mkdtemp()
        bad = os.path.join(tmp, "Made-Up-Stop.bat")
        with open(bad, "w", encoding="ascii") as f:
            f.write("@echo off\r\ntaskkill /IM made-up.exe /F\r\n")
        with G.expect_refused() as why:
            G.check_command(["cmd", "/c", bad])
        self.assertIn("taskkill", why[0])
        # the installer's own batch file next to a stand-in script: fine. Next to the real installer: refused
        # (the real one would ask for admin rights and work on the default folder, a real install)
        bat = os.path.join(tmp, "Install-BeamMP-Server.bat")
        shutil.copy(os.path.join(ROOT, "windows", "Install-BeamMP-Server.bat"), bat)
        script = os.path.join(tmp, "install.ps1")
        with open(script, "w", encoding="ascii") as f:
            f.write("[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'got.txt'), 'ran')\n")
        G.check_command('cmd.exe /c ""%s" made-up"' % bat)
        shutil.copy(os.path.join(ROOT, "windows", "install.ps1"), script)
        with G.expect_refused():
            G.check_command('cmd.exe /c ""%s" made-up"' % bat)

    @unittest.skipUnless(WIN, "PowerShell")
    def test_installer_code_loaded_while_the_script_runs_needs_fakes(self):
        """The check of a test's PowerShell text can't see what the script loads later. So the functions it names
        (loaded through the parser), or the whole script it gets as an argument, are read too."""
        tmp = tempfile.mkdtemp()
        install = os.path.join(ROOT, "windows", "install.ps1")
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
        loader = ("param($Install)\n$ast = [System.Management.Automation.Language.Parser]::ParseFile($Install, [ref]$null, [ref]$null)\n"
                  "foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {\n"
                  "    if ('Stop-Dashboard', 'Get-InstallDir' -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)) } }\n")
        fakes = ("function Get-CimInstance { }\nfunction Stop-Process { }\nfunction Stop-ScheduledTask { }\n")

        def script(name, text):
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="ascii") as f:
                f.write(text)
            return path
        with G.expect_refused() as why:                         # Stop-Dashboard would end every dashboard on the PC
            G.check_command(cmd + [script("a.ps1", loader + "Stop-Dashboard\n"), install])
        self.assertIn("Stop-Dashboard", why[0])
        with G.expect_refused():                                # one fake missing (the scheduled task)
            G.check_command(cmd + [script("b.ps1", "function Get-CimInstance { }\nfunction Stop-Process { }\n" + loader), install])
        G.check_command(cmd + [script("c.ps1", fakes + loader + "Stop-Dashboard\n"), install])
        G.check_command(cmd + [script("d.ps1", loader.replace("'Stop-Dashboard', ", "'Get-EsTrusted', ")), install])   # harmless functions
        # a whole script given as an argument (as the firewall task's script is): every command needs its fake
        guard = os.path.join(tmp, "guard.ps1")
        shutil.copy(os.path.join(ROOT, "windows", "guard.ps1"), guard)
        with G.expect_refused():
            G.check_command(cmd + [script("e.ps1", "param($Guard)\n& $Guard -DataDir 'made-up'\n"), guard])
        with G.expect_refused():
            G.check_command(cmd + [script("f.ps1", "param($Guard)\nfunction Get-Process { }\n& $Guard\n"), guard])
        G.check_command(cmd + [script("g.ps1", "param($Guard)\nfunction Get-Process { }\nfunction Get-NetFirewallRule { }\n"
                                               "function Remove-NetFirewallRule { }\nfunction New-NetFirewallRule { }\n& $Guard\n"), guard])
        # ... or the test replaces the whole function that uses the command
        common = os.path.join(ROOT, "windows", "easyserver-common.ps1")
        with G.expect_refused():
            G.check_command(cmd + [script("h.ps1", "param($Common)\n. $Common\n"), common])
        G.check_command(cmd + [script("i.ps1", "param($Common)\n. $Common\nfunction Invoke-EsVtRequest { throw 'no' }\n"
                                               "function Invoke-EsVirusTotalCheck { throw 'no' }\n"), common])
        # a script that only has the start script's name is checked like any script
        other = os.path.join(tmp, "srv", "EasyServer")
        os.makedirs(other)
        with open(os.path.join(other, START), "w", encoding="ascii") as f:
            f.write("Stop-Process -Id %d\n" % MADE_UP_PID)
        with G.expect_refused():
            G.check_command(cmd + [os.path.join(other, START), "-Server", "t1"], env=dict(os.environ, LOCALAPPDATA=tmp))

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


class ShellText(unittest.TestCase):
    """Linux and Mac: os.system and shell=True hand a text to sh, so the guard reads that text."""

    def test_a_never_program_as_a_command_is_found(self):
        for body in ("shutdown -h now", "/sbin/shutdown -h now", "sudo reboot", "cd /tmp && pkill python",
                     "true; killall node", "echo x | exec poweroff", "$(halt)", "(shutdown now)", "a\nreboot"):
            self.assertIsNotNone(G.sh_never(body), body)

    def test_the_same_word_inside_a_text_is_left_alone(self):
        for body in ("echo reboot needed", "grep -c shutdown /tmp/x.log", "ls /tmp/halt.d", "python3 my-shutdown.py",
                     "echo 'a reg file'", "./pkill-test.sh", "cat x.reg"):
            self.assertIsNone(G.sh_never(body), body)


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
        # other ways to write the same folder
        for path in (r"\\?\C:\BeamMP-Server\ServerConfig.toml", r"\\localhost\C$\BeamMP-Server\x", r"\\127.0.0.1\c$\beammp-server",
                     r"C:\BeamMP-Server:made-up", "C:/Windows/../BeamMP-Server/x", r"C:\BeamMP-Server.\x"):
            with self.subTest(path=path), G.expect_refused():
                sys.audit("open", path, "r", 0)
        sys.audit("open", r"\\.\pipe\made-up-pipe", "r", 0)                    # a pipe name is not a folder
        sys.audit("open", r"C:\BeamMP-Server-made-up\x", "r", 0)                # another folder that starts the same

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


@unittest.skipUnless(WIN, "the Windows calls")
class WindowsCalls(unittest.TestCase):
    """The product ends, limits and starts processes and puts the PC to sleep through ctypes too. The guard replaces
    those functions by name; this backstop does not depend on names. Only the NAME of a Windows call is looked up
    here (that calls nothing): with a broken guard the look-up would simply work and the test would fail."""

    def test_ending_limiting_and_sleeping_through_ctypes_is_refused(self):
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        for name in ("TerminateProcess", "AssignProcessToJobObject", "CreateProcessW", "TerminateJobObject"):
            with self.subTest(name=name), G.expect_refused() as why:
                getattr(k, name)
            self.assertIn(name, why[0])
        with G.expect_refused():
            ctypes.WinDLL("powrprof", use_last_error=True).SetSuspendState
        with G.expect_refused():
            ctypes.WinDLL("shell32").ShellExecuteW
        with G.expect_refused():
            ctypes.WinDLL("user32").ExitWindowsEx
        self.assertTrue(k.GetTickCount, "other calls still work")
        self.assertTrue(k.OpenProcess)

    def test_the_guards_own_wrappers_may_end_this_runs_programs(self):
        import ctypes
        with G._may_end():
            self.assertTrue(ctypes.WinDLL("kernel32").TerminateProcess)           # looked up, never called
            with G.expect_refused():
                ctypes.WinDLL("powrprof").SetSuspendState                           # sleep stays refused
        with G.expect_refused():
            ctypes.WinDLL("kernel32").TerminateProcess
        self.assertFalse(D.win_proc_alive(MADE_UP_PID, r"D:\made-up.exe"), "the look (not the end) still works")

    def test_winapi_is_checked_too(self):
        with G.expect_refused():
            sys.audit("_winapi.OpenProcess", MADE_UP_PID, 0x0001)
        with G.expect_refused():
            sys.audit("_winapi.OpenProcess", MADE_UP_PID, 0x1F0FFF)
        sys.audit("_winapi.OpenProcess", MADE_UP_PID, 0x1000)                       # only looking
        with G.expect_refused():
            sys.audit("_winapi.CreateProcess", None, NOWHERE + r"\taskkill.exe /PID %d /F" % MADE_UP_PID, None)
        with G.expect_refused():
            sys.audit("_winapi.CreateJunction", r"C:\BeamMP-Server", os.path.join(harness.TMP, "made-up-link"))


class FailsLoudly(unittest.TestCase):
    @unittest.skipUnless(WIN, "second Pythons load the guard on Windows")
    def test_a_refusal_in_a_second_python_fails_the_test_that_started_it(self):
        """The second Python only calls the guard's refuse() with a made-up text: nothing else happens in it."""
        code = ("import sys\nG = sys.modules.get('testguard')\nif G is None or not G.installed():\n    sys.exit(3)\n"
                "try:\n    G.refuse('a made-up refusal in a second Python')\nexcept Exception:\n    pass\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 70, r.stderr[-1000:])
        got = G._take()
        self.assertEqual(len(got), 1, got)
        self.assertIn("in a Python program this run started", got[0])
        self.assertIn("a made-up refusal in a second Python", got[0])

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
