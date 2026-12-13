"""Security fixes in the Linux installer (linux/install.sh) and the root helper (linux/control.py).

Nothing here needs root or Linux: the root helper runs with every command caught by a fake, the
installer is checked by reading it, and its small pieces are run in bash with fake file owners."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
LINUX = os.path.join(HERE, "..", "linux")
with open(os.path.join(LINUX, "install.sh"), encoding="utf-8") as _f:
    SH = _f.read()


def load_control():
    """linux/control.py under its own name (so tests/test_control.py is not affected). On Windows
    there is no "pwd" module, so a stand-in is used: none of these tests need real accounts."""
    fake = None
    if "pwd" not in sys.modules:
        try:
            import pwd  # noqa: F401
        except ImportError:
            fake = types.ModuleType("pwd")
            fake.getpwnam = lambda name: types.SimpleNamespace(pw_uid=998, pw_gid=998)
            sys.modules["pwd"] = fake
    try:
        spec = importlib.util.spec_from_file_location("control_sec", os.path.join(LINUX, "control.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if fake is not None:
            del sys.modules["pwd"]


C = load_control()
REAL_OPEN_PORTS = C.open_ports


def find_bash():
    """A real bash (Linux, or Git Bash on Windows - not the WSL launcher in System32)."""
    if os.name != "nt":
        return shutil.which("bash")
    cands = [os.path.join(os.environ.get(v, ""), "Git", "bin", "bash.exe") for v in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    git = shutil.which("git")
    if git:
        cands.append(os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe"))
    w = shutil.which("bash")
    if w and "system32" not in w.lower():
        cands.insert(0, w)
    return next((c for c in cands if c and os.path.isfile(c)), None)


BASH = find_bash()


def heredoc(tag):
    """The text of the here-document that ends with TAG in install.sh."""
    m = re.search(r"<<-?'?%s'?[^\n]*\n(.*?)\n%s\n" % (tag, tag), SH, re.S)
    assert m, tag
    return m.group(1)


def section(start, end):
    a = SH.index(start)
    return SH[a:SH.index(end, a)]


# ----------------------------------------------------------------------------- root helper: firewall ports
class FirewallPorts(unittest.TestCase):
    """Finding 20: the dashboard user could open or close any port from 1024 up."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ran = []
        self.ports = {"main": 30814}

        def run(cmd, **kw):
            self.ran.append(cmd)
            return mock.Mock(returncode=0, stdout="Status: active", stderr="")
        conf = os.path.join(self.tmp, "modmanager.conf")
        with open(conf, "w") as f:
            f.write("port = 30815\nuser = admin\n")
        self.listening = set()                         # (port, uid) of what waits for connections
        for name, val in (("run", run), ("DASH_CONF", conf), ("FW_PORTS", os.path.join(self.tmp, "fw-ports.json")),
                          ("server_ids", lambda: sorted(self.ports)), ("server_port", lambda s: self.ports.get(s)),
                          ("open_ports", lambda: set(self.listening)), ("our_uids", lambda: {997, 998})):
            p = mock.patch.object(C, name, val)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(C.shutil, "which", side_effect=lambda n: "/usr/sbin/ufw" if n == "ufw" else None)
        p.start()
        self.addCleanup(p.stop)

    def changes(self):
        return [c for c in self.ran if c[:2] != ["ufw", "status"]]

    def test_remote_only_for_the_dashboard_port(self):
        for port in (5432, 8080, 30814, 3306):
            r = C.handle({"action": "firewall-remote", "state": "on", "port": port})
            self.assertFalse(r["ok"], port)
            r = C.handle({"action": "firewall-remote", "state": "off", "port": port})
            self.assertFalse(r["ok"], port)
        self.assertEqual(self.ran, [], "touched the firewall for a port that is not the dashboard's")
        self.assertTrue(C.handle({"action": "firewall-remote", "state": "on", "port": 30815})["ok"])
        self.assertEqual(self.changes(), [["ufw", "allow", "30815/tcp"]])
        self.ran.clear()
        self.assertTrue(C.handle({"action": "firewall-remote", "state": "off", "port": 30815})["ok"])
        self.assertEqual(self.changes(), [["ufw", "delete", "allow", "30815/tcp"]])

    def test_a_port_the_dashboard_itself_listens_on_counts(self):
        # somebody changed the dashboard port by hand: the port its own user listens on is fine,
        # a port another account listens on (a database) is not
        proc = ("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                "   0: 00000000:7922 00000000:0000 0A 00000000:00000000 00:00000000 00000000   %d        0 111 1\n"
                "   1: 0100007F:1538 00000000:0000 0A 00000000:00000000 00:00000000 00000000   113        0 222 1\n"
                "   2: 0100007F:9999 0100007F:8888 01 00000000:00000000 00:00000000 00000000   %d        0 333 1\n")
        try:
            uid = C.pwd.getpwnam("beammp-dash").pw_uid
        except (AttributeError, KeyError):     # not installed here (a developer's PC, the test runner)
            uid = 998
        real_open = open

        def fake_open(name, *a, **kw):
            if name == "/proc/net/tcp":
                return real_open(os.path.join(self.tmp, "tcp"), *a, **kw)
            if name == "/proc/net/tcp6":
                raise OSError
            return real_open(name, *a, **kw)
        with open(os.path.join(self.tmp, "tcp"), "w") as f:
            f.write(proc % (uid, uid))
        with mock.patch.object(C.pwd, "getpwnam", return_value=mock.Mock(pw_uid=uid)), \
                mock.patch("builtins.open", fake_open):
            self.assertEqual(C.dashboard_ports(), {30815, 0x7922})
            self.assertFalse(C.firewall("on", 5432)["ok"], "5432 belongs to another account")
            self.assertFalse(C.firewall("on", 0x9999)["ok"], "a connection is not a listening port")

    def test_port_another_program_listens_on_is_never_touched(self):
        # A hacked dashboard listens on the IPv6 side of the database's port (so "the dashboard
        # user listens there" is true) and asks for it to be opened - or closed.
        self.listening = {(5432, 998), (5432, 113)}
        with mock.patch.object(C, "dashboard_ports", return_value={30815, 5432}):
            for state in ("on", "off"):
                r = C.handle({"action": "firewall-remote", "state": state, "port": 5432})
                self.assertFalse(r["ok"], state)
                self.assertIn("another program", r["msg"])
        self.assertEqual(self.ran, [])
        # ... or it writes the port into a server's config and asks for the "game port"
        self.ports["main"] = 5432
        r = C.handle({"action": "firewall-game", "old": 30814, "new": 5432})
        self.assertFalse(r["ok"])
        self.assertEqual(self.ran, [])
        self.assertFalse(os.path.exists(C.FW_PORTS) and 5432 in json.load(open(C.FW_PORTS)),
                         "a refused port must not get on the list of ports we may close")
        # root's own programs count as "another program" too
        self.listening = {(8080, 0)}
        self.ports["main"] = 8080
        self.assertFalse(C.handle({"action": "firewall-game", "old": None, "new": 8080})["ok"])
        self.assertEqual(self.ran, [])

    def test_our_own_listeners_do_not_block(self):
        self.listening = {(30815, 998), (30900, 997), (30900, 998)}    # dashboard, game server
        self.assertTrue(C.handle({"action": "firewall-remote", "state": "on", "port": 30815})["ok"])
        self.ports["main"] = 30900
        self.assertTrue(C.handle({"action": "firewall-game", "old": None, "new": 30900})["ok"])
        self.assertIn(["ufw", "allow", "30900/udp"], self.ran)

    def test_reading_who_listens(self):
        tcp = ("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
               "   0: 00000000:1538 00000000:0000 0A 00000000:00000000 00:00000000 00000000   113        0 1 1\n"
               "   1: 0100007F:9999 0100007F:8888 01 00000000:00000000 00:00000000 00000000   113        0 2 1\n"
               "   2: broken line\n")
        tcp6 = ("  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                "   0: 00000000000000000000000000000000:1538 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000   998        0 3 1\n")
        udp = ("   sk       local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode ref pointer drops\n"
               "  100: 00000000:2BCB 00000000:0000 07 00000000:00000000 00:00000000 00000000   114        0 4 2 0 0\n"
               "  101: 0A000005:C350 08080808:0035 01 00000000:00000000 00:00000000 00000000   115        0 5 2 0 0\n")
        files = {"/proc/net/tcp": tcp, "/proc/net/tcp6": tcp6, "/proc/net/udp": udp}
        real_open = open

        def fake_open(name, *a, **kw):
            if isinstance(name, str) and name.startswith("/proc/net/"):
                if name not in files:
                    raise OSError
                path = os.path.join(self.tmp, name.rsplit("/", 1)[1])
                with real_open(path, "w") as f:
                    f.write(files[name])
                return real_open(path, *a, **kw)
            return real_open(name, *a, **kw)
        with mock.patch("builtins.open", fake_open), mock.patch.object(C, "open_ports", REAL_OPEN_PORTS):
            got = C.open_ports()
            self.assertEqual(got, {(5432, 113), (5432, 998), (11211, 114)},
                             "listening TCP and bound UDP only - not connections, not a client's UDP socket")
            with mock.patch.object(C, "our_uids", return_value={997, 998}):
                self.assertTrue(C.used_by_others(5432))
                self.assertTrue(C.used_by_others(11211))
                self.assertFalse(C.used_by_others(0x9999))
                self.assertFalse(C.used_by_others(30814))

    def test_game_port_must_belong_to_a_server(self):
        for new in (5432, 8080, 30815, 2049):
            r = C.handle({"action": "firewall-game", "old": None, "new": new})
            self.assertFalse(r["ok"], new)
        self.assertEqual(self.ran, [])
        self.ports["main"] = 30900                     # the dashboard saved the new port first, then asks
        r = C.handle({"action": "firewall-game", "old": None, "new": 30900})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.changes(), [["ufw", "allow", "30900/tcp"], ["ufw", "allow", "30900/udp"]])

    def test_old_port_closed_only_if_we_opened_it(self):
        C.fw_ports()                                    # first run: remembers 30814
        self.ports["main"] = 30900
        r = C.handle({"action": "firewall-game", "old": 5432, "new": 30900})   # 5432: the owner's own rule
        self.assertTrue(r["ok"], r)
        self.assertNotIn("5432", json.dumps(self.ran), "deleted a firewall rule that was never ours")
        self.ran.clear()
        self.ports["main"] = 30901
        r = C.handle({"action": "firewall-game", "old": 30900, "new": 30901})  # the real thing: ours, closed
        self.assertIn(["ufw", "delete", "allow", "30900/tcp"], self.ran)
        self.assertIn(["ufw", "delete", "allow", "30900/udp"], self.ran)
        self.assertIn("closed 30900", r["msg"])
        with open(C.FW_PORTS) as f:
            self.assertEqual(json.load(f), [30814, 30901])

    def test_port_another_server_still_uses_stays_open(self):
        self.ports.update(main=30814, abc=30814)
        C.fw_ports()
        self.ports["abc"] = 30820
        C.handle({"action": "firewall-game", "old": 30814, "new": 30820})
        self.assertNotIn(["ufw", "delete", "allow", "30814/tcp"], self.ran)

    def test_deleting_a_server_closes_only_our_port(self):
        self.ports.update(abc=30820)
        C.fw_ports()
        del self.ports["abc"]                           # its folder is gone by the time the port is closed
        C.firewall_game(30820, None, close_only=True)
        self.assertIn(["ufw", "delete", "allow", "30820/tcp"], self.ran)
        self.ran.clear()
        C.firewall_game(5432, None, close_only=True)    # e.g. the config was edited to point at 5432 first
        C.firewall_game(30814, None, close_only=True)   # still the main server's port
        self.assertEqual(self.changes(), [])

    def test_delete_server_closes_the_port_after_the_folder_is_gone(self):
        with open(os.path.join(LINUX, "control.py"), encoding="utf-8") as f:
            body = f.read().split("def _delete_server", 1)[1].split("\ndef ", 1)[0]
        self.assertLess(body.index("shutil.rmtree(d)"), body.index("close_only=True"))

    def test_first_run_remembers_current_ports(self):
        self.ports.update(abc=30820, low=80)
        self.assertEqual(C.fw_ports(), {30814, 30820})
        self.ports.clear()
        self.assertEqual(C.fw_ports(), {30814, 30820}, "the list is kept, not rebuilt")


class DataFolder(unittest.TestCase):
    """Finding 5: the game server user can swap the dashboard's data folder for its own."""

    def st(self, mode, uid):
        return mock.Mock(st_mode=mode, st_uid=uid)

    def test_helper_only_accepts_the_real_folder(self):
        cases = [(0o040750, 998, True), (0o042750, 998, True), (0o040700, 998, True),
                 (0o040750, 997, False),        # made by the game server user
                 (0o040777, 998, False),        # anybody can write
                 (0o042775, 998, False),        # e.g. the Quarantine folder moved here (group-writable)
                 (0o120777, 998, False),        # a link
                 (0o100640, 998, False)]        # a file
        for mode, uid, want in cases:
            with mock.patch.object(C.os, "lstat", return_value=self.st(mode, uid)):
                self.assertEqual(C.data_dir_ok(998), want, oct(mode))
        with mock.patch.object(C.os, "lstat", side_effect=OSError):
            self.assertFalse(C.data_dir_ok(998))

    def test_helper_does_nothing_for_a_dashboard_on_a_swapped_folder(self):
        with open(os.path.join(LINUX, "control.py"), encoding="utf-8") as f:
            main = f.read().split("def main():", 1)[1]
        self.assertIn("if not data_dir_ok(dash_uid):", main)
        self.assertIn("res = blocked or handle(req)", main)

    def test_launch_refuses_a_swapped_folder(self):
        launch = heredoc("LAUNCH_EOF")
        dash = launch[launch.index("dashboard|mods)"):]
        check = dash.index('DATA="$DIR/.easyserver"')
        self.assertLess(check, dash.index('exec "${AS_DASH[@]}" python3'))
        line = dash[check:dash.index("fi\n", check)]
        for need in ('-L "$DATA"', '! -d "$DATA"', "!= beammp-dash", "8#022", "exit 1"):
            self.assertIn(need, line)

    @unittest.skipUnless(BASH, "needs bash")
    def test_launch_check_in_bash(self):
        launch = heredoc("LAUNCH_EOF")
        a = launch.index('DATA="$DIR/.easyserver"')
        snippet = launch[a:launch.index("fi\n", a) + 3]
        for owner, mode, want in (("beammp-dash", "750", 0), ("beammp", "750", 1), ("beammp-dash", "2775", 1),
                                  ("beammp-dash", "777", 1), ("beammp-dash", "2750", 0)):
            script = ('stat() { case "$2" in %%U) echo %s;; %%a) echo %s;; esac; }\nDIR="$1"\n' % (owner, mode)) + snippet + "\nexit 0\n"
            d = tempfile.mkdtemp()
            try:
                os.mkdir(os.path.join(d, ".easyserver"))
                r = subprocess.run([BASH, "-c", script, "x", d.replace("\\", "/")], capture_output=True, text=True, timeout=60)
            finally:
                shutil.rmtree(d, True)
            self.assertEqual(r.returncode, want, (owner, mode, r.stderr))
        r = subprocess.run([BASH, "-c", 'DIR="$1"\n' + snippet + "\nexit 0\n", "x", "/nonexistent-folder"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1, "a missing folder must not start the dashboard")


# ----------------------------------------------------------------------------- installer: no root writes into the dashboard's folder
class RootWrites(unittest.TestCase):
    """Finding 13: root wrote dashboard.json.tmp / host.json in a folder the service users control."""

    def test_settings_are_edited_as_the_dashboard_user(self):
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts")
        self.assertIn('local AS_DASH_USER=(setpriv --reuid="$DASH_USER" --regid="$DASH_USER" --init-groups --)', mods)
        calls = [l.strip() for l in mods.splitlines() if re.search(r"python3 (-I )?- ", l)]
        self.assertEqual(len(calls), 2, calls)
        for l in calls:
            self.assertTrue(l.startswith('( cd / && "${AS_DASH_USER[@]}" python3 -I - '), l)
        # and nothing else in the whole script lets root's python open a file in that folder
        for l in SH.splitlines():
            if re.search(r'python3 (-I )?- "\$(DATA_DIR|dj)"', l):
                self.assertRegex(l, r'"\$\{AS_DASH(_USER)?\[@\]\}" python3', l)

    def test_dashboard_user_can_read_its_files_by_then(self):
        # the big "chown -R beammp" at the start also hits the dashboard's folder; it must be
        # handed back completely before the settings are edited as the dashboard user
        sec = section("setup_secrets() {", "\n}\n")
        self.assertIn('chown -R "$DASH_USER:$DASH_USER" "$DATA_DIR"', sec)
        tail = SH[SH.index("# ---- main install"):]
        self.assertLess(tail.index("\nsetup_secrets\n"), tail.index("\ninstall_mods\n"))

    def test_the_settings_snippets_still_work(self):
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts")
        snippets = re.findall(r"<<'PY' \|\| SNIP_RC=\$\?\n(.*?)\nPY\n", mods, re.S)
        self.assertEqual(len(snippets), 2)
        for code in snippets:
            compile(code, "install.sh", "exec")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        dj = os.path.join(d, "dashboard.json")
        with open(dj, "w") as f:
            json.dump({"https": True, "upnp_on": False}, f)
        r = subprocess.run([sys.executable, "-", d, "manual", "192.168.1.5"], input=snippets[0], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run([sys.executable, "-", dj, "auto"], input=snippets[1], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(dj) as f:
            got = json.load(f)
        self.assertEqual((got["https"], got["upnp_on"], got["upnp_mode"], got["guard_on"]), (True, True, "needed", False))
        with open(os.path.join(d, "host.json")) as f:
            self.assertEqual(json.load(f)["lan_ip"], "192.168.1.5")


    def test_a_snippet_that_fails_does_not_stop_the_install(self):
        # as the dashboard user the write can fail (a planted link it may not write through);
        # the installer runs with "set -e", so that must be caught
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts")
        self.assertEqual(len(re.findall(r'"\$\{AS_DASH_USER\[@\]\}" python3 -I - [^\n]*<<\'PY\' \|\| SNIP_RC=\$\?\n', mods)), 2)
        self.assertEqual(len(re.findall(r'\nPY\n\s*\[\[ \$SNIP_RC -eq 0 \]\] \|\| warn ', mods)), 2)


class NoCodeFromTheServerFolder(unittest.TestCase):
    """Found while re-checking finding 5: launch.sh runs with HOME=/opt/beammp-server, and Python
    loads usercustomize.py / *.pth from $HOME/.local/lib/python*/site-packages - a folder the game
    server user can make. That reached the dashboard, the mod check and the root helper (--shape)."""

    def test_launch_switches_the_user_folder_off_before_any_python(self):
        launch = heredoc("LAUNCH_EOF")
        self.assertRegex(launch, r"(?m)^export PYTHONNOUSERSITE=1$")
        self.assertLess(launch.index("export PYTHONNOUSERSITE=1"), launch.index("python3"))
        self.assertLess(launch.index("export PYTHONNOUSERSITE=1"), launch.index("case "))
        self.assertNotIn("unset PYTHONNOUSERSITE", SH)
        self.assertIn('python3 -I "$ES/control.py" --shape', launch, "the root helper runs isolated")

    def test_every_python_started_with_the_server_folder_as_home(self):
        apply_sh, helper = heredoc("APPLY_EOF"), heredoc("HELPER_EOF")
        self.assertRegex(apply_sh, r"(?m)^\s*export [^\n]*HOME=\$DIR[^\n]* PYTHONNOUSERSITE=1$")
        self.assertLess(apply_sh.index("PYTHONNOUSERSITE=1"), apply_sh.index("python3"))
        hits = [l for l in helper.splitlines() if 'HOME="$DIR"' in l]
        self.assertEqual(len(hits), 2)
        for l in hits:
            self.assertIn('HOME="$DIR" PYTHONNOUSERSITE=1 setpriv', l)

    @unittest.skipIf(os.name == "nt", "Python on Windows keeps its user folder somewhere else")
    def test_python_really_ignores_the_folder(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        site = os.path.join(home, ".local", "lib", "python%d.%d" % sys.version_info[:2], "site-packages")
        os.makedirs(site)
        with open(os.path.join(site, "usercustomize.py"), "w") as f:
            f.write("print('PLANTED')\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env["HOME"] = home
        r = subprocess.run([sys.executable, "-c", "pass"], capture_output=True, text=True, env=env, timeout=60)
        if "PLANTED" not in r.stdout:
            self.skipTest("this Python has no per-user folder (virtualenv?)")
        r = subprocess.run([sys.executable, "-c", "pass"], capture_output=True, text=True, timeout=60,
                           env=dict(env, PYTHONNOUSERSITE="1"))
        self.assertNotIn("PLANTED", r.stdout)
        r = subprocess.run([sys.executable, "-I", "-c", "pass"], capture_output=True, text=True, env=env, timeout=60)
        self.assertNotIn("PLANTED", r.stdout)

    def test_helper_needs_nothing_from_its_own_folder(self):
        # "python3 -I" leaves the script's folder off the search path: control.py may only use the standard library
        with open(os.path.join(LINUX, "control.py"), encoding="utf-8") as f:
            src = f.read()
        std = set(getattr(sys, "stdlib_module_names", ())) or None
        for m in re.findall(r"(?m)^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", src):
            if std is not None:
                self.assertIn(m, std, m)
            self.assertFalse(os.path.exists(os.path.join(LINUX, m + ".py")), m)


# ----------------------------------------------------------------------------- installer: files next to the script
BLOCK = SH[SH.index('TRUST_UID="${SUDO_UID'):SH.index("fetch_file() {")]
STUBS = r'''
declare -A ST
stat() { local p="${@: -1}"; echo "${ST[$p]:-0 0 755}"; }      # everything not listed: root's, 755
id() { case "$1" in -nu) [[ "$2" == 1000 ]] && echo sam || echo other;; -g) [[ "$2" == 1000 ]] && echo 1000 || echo 50;; esac; }
getent() {
  if [[ "$1" == passwd ]]; then printf 'root:x:0:0::/root:/bin/sh\nsam:x:1000:1000::/home/sam:/bin/sh\n%s' "${MORE_PASSWD:-}"; return; fi
  case "$2" in 1000) echo "sam:x:1000:${SAM_GROUP:-}";; *) echo "staff:x:$2:sam,eve";; esac
}
R=$(cd "$1" && pwd -P)
'''


@unittest.skipUnless(BASH, "needs bash")
class LocalFiles(unittest.TestCase):
    """Finding 14: fetch_file used whatever lay next to the installer (control.py in /tmp -> root)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        for rel in ("dashboard/dashboard.py", "dashboard/lang/de.json", "linux/control.py", "linux/install.sh", "control.py"):
            p = os.path.join(self.d, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("x")

    def sh(self, setup, cmd, script_dir="$R/linux", env=None):
        script = "set -euo pipefail\nMODE=install\n" + STUBS + setup + '\nSCRIPT_DIR="%s"\n' % script_dir + BLOCK + "\n" + cmd + "\n"
        e = dict(os.environ, SUDO_UID="1000")
        e.pop("PKEXEC_UID", None)
        e.update(env or {})
        r = subprocess.run([BASH, "-c", script, "x", self.d.replace("\\", "/")], capture_output=True, text=True, timeout=120, env=e)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip().splitlines()

    MINE = ('for p in "$R" "$R/dashboard" "$R/dashboard/dashboard.py" "$R/dashboard/lang" "$R/dashboard/lang/de.json" '
            '"$R/linux" "$R/linux/control.py"; do ST[$p]="1000 1000 755"; done\n')
    ASK = ('echo "root=${LOCAL_ROOT:+yes}"; for f in linux/control.py dashboard/dashboard.py dashboard/lang/de.json; do '
           'if local_file "$f" >/dev/null; then echo "$f=local"; else echo "$f=download"; fi; done')

    def test_the_downloaded_folder_of_the_sudo_user_is_used(self):
        out = self.sh(self.MINE, self.ASK)
        self.assertEqual(out, ["root=yes", "linux/control.py=local", "dashboard/dashboard.py=local", "dashboard/lang/de.json=local"])
        out = self.sh(self.MINE, 'local_file linux/control.py; echo "$R/linux/control.py"')
        self.assertEqual(out[0], out[1])

    def test_root_owned_folder_is_used_too(self):
        self.assertEqual(self.sh("", self.ASK)[0], "root=yes")

    def test_loose_files_next_to_the_script_are_ignored(self):
        # the Mac flow saves the installer as /tmp/es-install.sh: a control.py lying in the same folder is not ours
        os.remove(os.path.join(self.d, "dashboard", "dashboard.py"))
        out = self.sh(self.MINE, self.ASK + '; local_file control.py >/dev/null && echo loose=local || echo loose=download', script_dir="$R")
        self.assertEqual(out[0], "root=")
        self.assertTrue(all(l.endswith("=download") for l in out[1:]), out)

    def test_folder_everyone_can_write_is_ignored(self):
        for mode in ("1777", "777", "757"):
            out = self.sh(self.MINE + 'ST[$R]="1000 1000 %s"\n' % mode, self.ASK)
            self.assertEqual(out[0], "root=", mode)
        out = self.sh(self.MINE + 'ST[$R]="0 0 1777"\n', self.ASK, script_dir="$R")
        self.assertEqual(out[0], "root=", "the folder itself may not be a shared one like /tmp")

    def test_folder_above_must_be_safe_too(self):
        up = 'ST[$(dirname "$R")]='
        self.assertEqual(self.sh(self.MINE + up + '"0 0 1777"\n', self.ASK)[0], "root=yes", "inside /tmp (sticky) is fine")
        self.assertEqual(self.sh(self.MINE + up + '"0 0 777"\n', self.ASK)[0], "root=", "not sticky: anyone can swap the folder")
        self.assertEqual(self.sh(self.MINE + up + '"999 999 755"\n', self.ASK)[0], "root=", "belongs to a service account")

    def test_file_or_folder_of_another_account_is_ignored(self):
        out = self.sh(self.MINE + 'ST[$R/linux/control.py]="999 999 644"\n', self.ASK)
        self.assertEqual(out, ["root=yes", "linux/control.py=download", "dashboard/dashboard.py=local", "dashboard/lang/de.json=local"])
        out = self.sh(self.MINE + 'ST[$R/dashboard]="999 999 755"\n', self.ASK)
        self.assertEqual(out[1:], ["linux/control.py=local", "dashboard/dashboard.py=download", "dashboard/lang/de.json=download"])
        out = self.sh(self.MINE + 'ST[$R/linux/control.py]="1000 1000 666"\n', self.ASK)
        self.assertEqual(out[1], "linux/control.py=download")
        out = self.sh(self.MINE + 'ST[$R]="999 999 755"\n', self.ASK)
        self.assertEqual(out[0], "root=")

    def test_group_writable_only_for_a_personal_group(self):
        gw = self.MINE + 'ST[$R]="1000 1000 775"\n'
        self.assertEqual(self.sh(gw, self.ASK)[0], "root=yes", "the user's own group with nobody else in it")
        self.assertEqual(self.sh(gw, self.ASK, env={"SAM_GROUP": "sam,eve"})[0], "root=", "somebody else is in the group")
        self.assertEqual(self.sh(self.MINE + 'ST[$R]="1000 50 775"\n', self.ASK)[0], "root=", "a shared group")
        # an account whose MAIN group it is does not show up in the group's member list
        self.assertEqual(self.sh(gw, self.ASK, env={"MORE_PASSWD": "svc:x:999:1000::/nonexistent:/usr/sbin/nologin\n"})[0], "root=")

    def test_without_sudo_only_roots_files_count(self):
        out = self.sh(self.MINE, self.ASK, env={"SUDO_UID": "", "PKEXEC_UID": "junk; id"})
        self.assertIn(out[0], ("root=", "root=yes"))       # "yes" only where the login account really is uid 1000
        out = self.sh(self.MINE.replace("1000 1000", "1234 1234"), self.ASK, env={"SUDO_UID": "0"})
        self.assertEqual(out[0], "root=")

    def test_paths_cannot_leave_the_folder(self):
        out = self.sh(self.MINE, 'for f in ../x linux/../../x /etc/passwd; do local_file "$f" >/dev/null && echo bad || echo ok; done')
        self.assertEqual(out, ["ok", "ok", "ok"])


class FetchFile(unittest.TestCase):
    def test_no_other_local_candidates_left(self):
        for fn in ("fetch_file() {", "fetch_optional() {"):
            body = section(fn, "\n}\n")
            self.assertIn('if c=$(local_file "$rel"); then install -m 0644 "$c" "$2"; return 0; fi', body)
            self.assertNotIn("SCRIPT_DIR", body)
            self.assertNotIn("basename", body)
        self.assertEqual(len(re.findall(r'\$SCRIPT_DIR/', SH)), 1, "only local_root may look next to the script")


# ----------------------------------------------------------------------------- installer: links and leftover processes
class LinksAndLeftovers(unittest.TestCase):
    """Finding 17: root's chmod/chown followed links a leftover job could plant during the install."""

    def test_dashboard_service_has_no_new_privileges(self):
        units = re.findall(r"cat >/etc/systemd/system/(beammp-dashboard\.service) <<EOF\n(.*?)\nEOF\n", SH, re.S)
        self.assertEqual(len(units), 1)
        self.assertRegex(units[0][1], r"(?m)^NoNewPrivileges=true$")
        # the game servers keep it
        self.assertEqual(len(re.findall(r"(?m)^NoNewPrivileges=true$", SH)), 3)

    def test_leftover_jobs_and_processes_are_removed_first(self):
        tail = SH[SH.index("# ---- main install"):]
        stop, quiet, links, chown = (tail.index(x) for x in ('systemctl stop "$SERVICE_NAME" beammp-dashboard', "\nquiesce_users\n",
                                                             "\ndrop_links\n", 'chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"'))
        self.assertTrue(stop < quiet < links < chown)
        fn = section("quiesce_users() {", "\n}\n")
        for need in ('for u in "$SERVICE_USER" "$DASH_USER"', 'crontab -r -u "$u"', "atrm", 'pkill -KILL -u "$u"'):
            self.assertIn(need, fn)

    def test_plugin_is_written_as_the_game_server_user(self):
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts")
        self.assertNotRegex(mods, r'fetch_(file|optional) "[^"]+" "\$INSTALL_DIR', "root must not fetch straight into the server folder")
        self.assertNotIn('chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR/Resources/Server/EasyServerStats"', mods)
        self.assertIn('put_plugin "$INSTALL_DIR/Resources/Server/EasyServerStats"', mods)
        put = mods[mods.index("put_plugin() {"):mods.index("\n  }\n", mods.index("put_plugin() {"))]
        self.assertIn('setpriv --reuid="$SERVICE_USER" --regid="$SERVICE_USER" --init-groups --', put)
        self.assertIn('[ ! -L "$1" ] && mkdir -p "$1"', put, "never through a link (chmod would follow it)")
        self.assertIn("umask 022;", put, "the dashboard must be able to read the plugin whatever root's umask is")
        # the folder is the game server user's: a pipe left there as main.lua.tmp must not make root's installer wait for ever
        self.assertIn("--init-groups -- timeout -k 5 60 \\\n", put)
        self.assertIn('rm -f "$1/main.lua.tmp" && cat > "$1/main.lua.tmp"', put)
        # root does not create that folder either (it would then belong to root)
        self.assertNotRegex(mods, r'(?m)^\s*mkdir -p[^\n]*(\\\n[^\n]*)*EasyServerStats')

    @unittest.skipUnless(BASH, "needs bash")
    def test_put_plugin_writes_the_file(self):
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts")
        a = mods.index("put_plugin() {")
        fn = mods[a:mods.index("\n  }\n", a) + 5]
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        src = os.path.join(d, "src.lua")
        with open(src, "w", newline="\n") as f:
            f.write("-- plugin\n")
        script = ('set -euo pipefail\nsetpriv() { while [[ "$1" != -- ]]; do shift; done; shift; "$@"; }\n'
                  'SERVICE_USER=beammp; luatmp="$2"\n' + fn + '\numask 077\nput_plugin "$1/Resources/Server/EasyServerStats"\n'
                  'put_plugin "$1/Resources/Server/EasyServerStats"\n')
        r = subprocess.run([BASH, "-c", script, "x", d.replace("\\", "/"), src.replace("\\", "/")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = os.path.join(d, "Resources", "Server", "EasyServerStats")
        self.assertEqual(os.listdir(out), ["main.lua"])
        with open(os.path.join(out, "main.lua")) as f:
            self.assertEqual(f.read(), "-- plugin\n")
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(out, "main.lua")).st_mode & 0o777, 0o644)
            os.mkfifo(os.path.join(out, "main.lua.tmp"))          # nobody reads it: writing into it would never end
            r = subprocess.run([BASH, "-c", script, "x", d, src], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(out), ["main.lua"])
            os.remove(os.path.join(out, "main.lua"))
            os.rmdir(out)
            os.symlink(d, out)
            r = subprocess.run([BASH, "-c", script, "x", d, src], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0, "a link in place of the plugin folder must be refused")
            self.assertFalse(os.path.exists(os.path.join(d, "main.lua")))

    def test_root_chmods_in_the_server_folder_are_checked_right_before(self):
        mods = section("install_mods() {", "\n# ---- uninstall / update shortcuts").splitlines()
        hits = [i for i, l in enumerate(mods) if re.match(r'\s*chmod 2775 "\$INSTALL_DIR/', l)]
        self.assertEqual(len(hits), 3)
        for i in hits:
            before = "\n".join(mods[max(0, i - 8):i])
            self.assertIn("drop_links", before, mods[i])
        for l in mods:
            if re.match(r'\s*(chgrp|chown) "?\$?[A-Z_:"$]*"? "\$INSTALL_DIR/Resources', l):
                self.fail("follows a link: " + l.strip())

    @unittest.skipUnless(BASH, "needs bash")
    def test_embedded_scripts_parse(self):
        for tag in ("HELPER_EOF", "LAUNCH_EOF", "APPLY_EOF", "SECRETS_EOF"):
            d = tempfile.mkdtemp()
            try:
                p = os.path.join(d, "s.sh")
                with open(p, "w", encoding="utf-8", newline="\n") as f:
                    f.write(heredoc(tag) + "\n")
                r = subprocess.run([BASH, "-n", p.replace("\\", "/")], capture_output=True, text=True, timeout=60)
            finally:
                shutil.rmtree(d, True)
            self.assertEqual(r.returncode, 0, tag + ": " + r.stderr)
        r = subprocess.run([BASH, "-n", os.path.join(LINUX, "install.sh").replace("\\", "/")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


# ----------------------------------------------------------------------------- "beammp config"
class ConfigEditor(unittest.TestCase):
    """Finding 19: the editor ran with HOME=/tmp, so anyone's /tmp/.nanorc was obeyed."""

    def branch(self):
        helper = heredoc("HELPER_EOF")
        a = helper.index("  config)")
        return helper[a:helper.index(";;", a)]

    def test_private_home(self):
        b = self.branch()
        self.assertNotIn("HOME=/tmp", SH)
        self.assertIn("eh=$(mktemp -d); chown beammp:beammp \"$eh\"", b)
        self.assertIn('env HOME="$eh" XDG_CONFIG_HOME="$eh/.config"', b)
        self.assertIn('rm -rf --one-file-system "$eh"', b)
        self.assertLess(b.index("mktemp -d"), b.index("${EDITOR:-nano}"))
        self.assertIn('"${AS_SERVER[@]}" env HOME=', b, "still runs as the game server user, not root")

    @unittest.skipUnless(BASH, "needs bash")
    def test_editor_sees_an_empty_private_home_and_failure_stops_the_restart(self):
        b = self.branch().replace("  config)  need_root \"$@\"", "", 1)
        pre = ('set -euo pipefail\nAS_SERVER=(); DIR="$1"; SVC=x\nchown() { :; }\n'
               'systemctl() { echo "restart"; }\nexport EDITOR="$2"\n')
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ed = os.path.join(d, "ed.sh")
        with open(ed, "w", newline="\n") as f:
            f.write('#!/bin/sh\necho "home=$HOME"\n[ "$HOME" != /tmp ] && [ -d "$HOME" ] && [ -z "$(ls -A "$HOME")" ] && echo empty\n'
                    'echo "xdg=$XDG_CONFIG_HOME"\nexit ${ED_RC:-0}\n')
        os.chmod(ed, 0o755)
        args = [BASH, "-c", pre + b, "x", d.replace("\\", "/"), ed.replace("\\", "/")]
        r = subprocess.run(args, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        home = out[0].split("=", 1)[1]
        self.assertIn("empty", out)
        self.assertEqual(out[2], "xdg=%s/.config" % home)
        self.assertIn("restart", out)
        r = subprocess.run(args, capture_output=True, text=True, timeout=60, env=dict(os.environ, ED_RC="3"))
        self.assertEqual(r.returncode, 3)
        self.assertNotIn("restart", r.stdout, "a failed edit must not restart the server")


class HonestText(unittest.TestCase):
    """Finding 20: the comment said "home network only" for a rule that is wider on firewalld."""

    def test_firewalld_rule_is_described_as_it_is(self):
        self.assertNotIn("# open the port for the home network only", SH)
        a = SH.index("# Never forward this port on the router!")
        self.assertIn("firewalld: the port is opened for the whole zone", SH[a:a + 400])
        # LAN users keep their access: the rules themselves are unchanged
        self.assertIn('ufw allow from "$net" to any port "$MODS_PORT" proto tcp', SH)
        self.assertIn('firewall-cmd --permanent --add-port="$MODS_PORT"/tcp', SH)


if __name__ == "__main__":
    unittest.main()
