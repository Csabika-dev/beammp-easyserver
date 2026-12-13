"""Docker user split (1.24.0), package "users and processes": docker/supervisor.py.

In plain Docker the container starts as root and runs the game server (uid 1000) and the dashboard (uid 1001) as
separate users; panels and --user keep one user. Nothing here calls the real setuid, setgroups, chown to another
uid or kill: the functions take euid / kill / proc_dir parameters, or the os calls are mocked.
Runs on Windows and Linux. POSIX-only tests (file modes) are skipped on Windows. GitHub's runner user may be uid
1001 (= DASH_UID): every test that compares owners patches the uids, never relies on the runner's own.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import ast
import importlib.util
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SUP_PATH = os.path.join(ROOT, "docker", "supervisor.py")
IS_WIN = os.name == "nt"


def load_supervisor():
    spec = importlib.util.spec_from_file_location("easy_supervisor_split", SUP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


with mock.patch("subprocess.Popen", side_effect=AssertionError("Popen at import")):
    S = load_supervisor()

with open(SUP_PATH, encoding="utf-8") as _f:
    SUP_SRC = _f.read()
SUP_AST = ast.parse(SUP_SRC)


def module_literal(name):
    for node in SUP_AST.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise KeyError(name)


CONFIG = '[General]\nName = "Test"\nPort = 30814\nAuthKey = ""\n'
KEY = "abcd1234-ef56-7890-abcd-1234567890ab"
STATUS = ("Name:\tpython3\nUmask:\t0077\nState:\tR (running)\nUid:\t0\t0\t0\t0\nGid:\t0\t0\t0\t0\n"
          "CapInh:\t0000000000000000\nCapPrm:\t00000000000000eb\nCapEff:\t%s\nCapBnd:\t00000000000000eb\n")


def fake_stat(mode, uid=0, gid=0, nlink=1, size=0, ino=1):
    return os.stat_result((mode, ino, 1, nlink, uid, gid, size, 0, 0, 0))


class FakeProc:
    def __init__(self, pid=4242):
        self.pid = pid
        self.rc = None
        self.stdin = io.BytesIO()

    def poll(self):
        return self.rc

    def wait(self, timeout=None):
        self.rc = 0 if self.rc is None else self.rc
        return self.rc

    def send_signal(self, sig):
        self.rc = -9


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-split-")
        self.home = os.path.join(self.tmp, "home")
        self.run = os.path.join(self.tmp, "run")
        self.dash = os.path.join(self.tmp, "dash")
        os.makedirs(self.home)
        os.makedirs(os.path.join(self.dash, "EasyServerStats"))
        self.asset = os.path.join(self.tmp, "asset")
        with open(self.asset, "w") as f:
            f.write("BeamMP-Server.debian.12.x86_64\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self, env=None, users="one", prepare=True):
        e = {"PATH": "/usr/bin", "SERVER_PORT": "30814", "DASHBOARD_PORT": "30815"}
        e.update(env or {})
        st = S.State(env=e, home=self.home, run=self.run, dash_dir=self.dash, asset_file=self.asset)
        if prepare:
            with mock.patch.object(S, "say"):
                self.assertTrue(S.prepare_volume(st))      # one-user folders (the test runs as a normal user)
        st.users = users
        return st

    def lstat_for(self, path, fake):
        """os.lstat that answers `fake` for one path and the real thing for every other."""
        real = os.lstat

        def f(p, *a, **kw):
            if os.path.normpath(str(p)) == os.path.normpath(path):
                if isinstance(fake, BaseException):
                    raise fake
                return fake
            return real(p, *a, **kw)
        return f


# ---------------------------------------------------------------- constants and texts
class Constants(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(module_literal("SERVER_UID"), 1000)
        self.assertEqual(module_literal("SERVER_GID"), 1000)
        self.assertEqual(module_literal("DASH_UID"), 1001)
        self.assertEqual(module_literal("DASH_GID"), 1001)
        self.assertEqual(module_literal("NEED_CAPS"), 0xEB)
        self.assertEqual(module_literal("NEED_CAPS"), sum(1 << b for b in (0, 1, 3, 5, 6, 7)))
        self.assertEqual(module_literal("MAX_FIX"), 200000)
        self.assertEqual(module_literal("SUP_FILES"), (module_literal("SECRETS_FILE"), module_literal("VERSION_STAMP"),
                                                       module_literal("RESET_MARKER")))
        self.assertEqual(module_literal("USER_MODES"), ("split", "panel", "user"))
        self.assertEqual(module_literal("HUNT_PASSES"), 5)
        for name in ("MSG_USERS_SPLIT", "MSG_USERS_PANEL", "MSG_USERS_ONE", "MSG_NO_HUNT", "MSG_NO_RIGHTS",
                     "MSG_SPLIT_VOLUME", "MSG_DATA_BAD", "ANS_DATA_BAD"):
            self.assertIsInstance(module_literal(name), str)

    def test_texts_take_only_what_they_say(self):
        self.assertIn("uid 988", S.MSG_USERS_PANEL % 988)
        self.assertIn("uid 1000", S.MSG_USERS_ONE % 1000)
        self.assertIn("/x/.easyserver", S.MSG_SPLIT_VOLUME % ("/x/.easyserver", 1001, 1000))
        self.assertIn("/x/.easyserver", S.MSG_DATA_BAD % "/x/.easyserver")
        self.assertNotIn("%", S.MSG_USERS_SPLIT + S.MSG_NO_HUNT + S.MSG_NO_RIGHTS + S.ANS_DATA_BAD)
        self.assertIn("cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, KILL, SETGID, SETUID]", S.MSG_NO_RIGHTS)

    def test_no_new_packages(self):
        for bad in ("import pwd", "import grp", "import ctypes", "setpriv"):
            self.assertNotIn(bad, SUP_SRC)


# ---------------------------------------------------------------- which users
class Modes(unittest.TestCase):
    def test_parse_capeff(self):
        self.assertEqual(S.parse_capeff(STATUS % "00000000000000eb"), 0xEB)
        self.assertEqual(S.parse_capeff(STATUS % "000001ffffffffff"), 0x1FFFFFFFFFF)
        self.assertEqual(S.parse_capeff(STATUS % "0000000000000000"), 0)
        self.assertIsNone(S.parse_capeff("Name:\tx\nUid:\t0\t0\t0\t0\n"))
        self.assertIsNone(S.parse_capeff(STATUS % "zz-not-hex"))
        self.assertIsNone(S.parse_capeff(STATUS % ""))
        self.assertIsNone(S.parse_capeff(""))
        self.assertIsNone(S.parse_capeff(None))

    def test_decide_users(self):
        docker, panel = {"container": "docker"}, {"container": "pterodactyl"}
        self.assertEqual(S.decide_users(docker, 0, 0xEB), ("split", 0))
        self.assertEqual(S.decide_users(docker, 0, 0x1FFFFFFFFFF), ("split", 0))     # every right: still split
        self.assertEqual(S.decide_users(panel, 0, 0xEB), ("split", 0))               # never BeamMP as root
        for bit in (0, 1, 3, 5, 6, 7):
            self.assertEqual(S.decide_users(docker, 0, 0xEB & ~(1 << bit)), ("no-rights", 0), bit)
            # 1.24.0 final pass: a panel that starts as root without the rights keeps one user, as before 1.24
            self.assertEqual(S.decide_users(panel, 0, 0xEB & ~(1 << bit)), ("panel", 0), bit)
        self.assertEqual(S.decide_users(panel, 0, 0xa80425f1), ("panel", 0))        # Docker's rights minus two
        self.assertEqual(S.decide_users(panel, 0, None), ("panel", 0))
        self.assertEqual(S.decide_users(docker, 0, 0xa80425f1), ("no-rights", 0))
        # root on a panel with the rights, but the volume belongs to the panel's own uid: one user as well
        self.assertEqual(S.decide_users(panel, 0, 0xEB, 988), ("panel", 0))
        for top in (0, 1000, None):
            self.assertEqual(S.decide_users(panel, 0, 0xEB, top), ("split", 0), top)
        self.assertEqual(S.decide_users(docker, 0, 0xEB, 988), ("split", 0))      # plain Docker: MSG_FOREIGN says it
        self.assertEqual(S.decide_users(docker, 0, 0), ("no-rights", 0))             # the 1.23 compose file
        self.assertEqual(S.decide_users(docker, 0, None), ("no-rights", 0))          # no CapEff line
        self.assertEqual(S.decide_users(panel, 988, 0), ("panel", 988))
        self.assertEqual(S.decide_users(panel, 988, 0xEB), ("panel", 988))
        self.assertEqual(S.decide_users(docker, 1000, 0), ("user", 1000))
        self.assertEqual(S.decide_users(docker, 1000, None), ("user", 1000))
        self.assertEqual(S.decide_users({}, 1234, 0), ("user", 1234))

    def test_decide_users_reads_the_panel_from_the_environment(self):
        cfg = S.check_env({"P_SERVER_UUID": "x"}, asset_file=os.path.join(HERE, "no-such-asset-file"))
        self.assertEqual(S.decide_users(cfg, 988, 0)[0], "panel")
        cfg = S.check_env({}, asset_file=os.path.join(HERE, "no-such-asset-file"))
        self.assertEqual(S.decide_users(cfg, 988, 0)[0], "user")

    def test_own_pid_ns(self):
        self.assertTrue(S.own_pid_ns(1))
        for ppid in (0, 2, 7, 4242):
            self.assertFalse(S.own_pid_ns(ppid))

    def test_state_defaults_to_today(self):
        st = S.State(env={}, home="/h", run="/r", dash_dir="/d", asset_file=os.path.join(HERE, "no-such-file"))
        self.assertEqual(st.users, "one")
        self.assertFalse(st.split)
        self.assertFalse(st.kill_ok)
        self.assertFalse(st.booted)
        st.users = "split"
        self.assertTrue(st.split)


# ---------------------------------------------------------------- main(): the order of the start
class Main(Base):
    def run_main(self, euid, capeff="00000000000000eb", ppid=1, env=None, boot_ok=False):
        e = {"PATH": "/usr/bin", "SERVER_PORT": "30814", "DASHBOARD_PORT": "30815"}
        e.update(env or {})
        real_state = S.State
        seen = {}
        calls = []

        def boot(st):
            seen["st"] = st
            calls.append("boot")
            return boot_ok

        def read_text(path, cap=None):
            self.assertEqual(path, "/proc/self/status")
            return STATUS % capeff

        with mock.patch.object(S, "State", lambda: real_state(env=e, home=self.home, run=self.run,
                                                                 dash_dir=self.dash, asset_file=self.asset)), \
                mock.patch.object(S, "boot", side_effect=boot), \
                mock.patch.object(S, "read_text", side_effect=read_text), \
                mock.patch.object(S, "say") as say, \
                mock.patch("os.geteuid", create=True, return_value=euid), \
                mock.patch("os.getppid", return_value=ppid), \
                mock.patch("os.umask", side_effect=lambda m: calls.append(("umask", m))), \
                mock.patch("os.setgroups", create=True, side_effect=lambda g: calls.append(("setgroups", g))), \
                mock.patch("signal.signal", side_effect=lambda *a: calls.append("signal")):
            rc = S.main()
        return rc, [c[0][0] for c in say.call_args_list], calls, seen.get("st")

    def test_root_without_rights_stops_before_anything(self):
        for capeff in ("0000000000000000", "00000000000000e9", "00000000000000ab", "nonsense"):
            rc, lines, calls, st = self.run_main(0, capeff)
            self.assertEqual(rc, 1)
            self.assertEqual(lines, [S.MSG_NO_RIGHTS])
            self.assertEqual(calls, [])                  # no umask, no groups, no signals, no boot
            self.assertIsNone(st)
        self.assertEqual(os.listdir(self.home), [])      # nothing in the volume was touched

    def test_split_order(self):
        rc, lines, calls, st = self.run_main(0, ppid=1)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, [S.MSG_USERS_SPLIT])
        self.assertEqual(calls[:3], [("umask", 0o077), ("setgroups", [S.SERVER_GID]), "signal"])
        self.assertEqual(calls[-1], "boot")
        self.assertEqual(st.users, "split")
        self.assertTrue(st.kill_ok)
        self.assertFalse(st.booted)                      # boot failed

    def test_split_with_a_shared_process_list(self):
        rc, lines, calls, st = self.run_main(0, ppid=37)
        self.assertEqual(lines, [S.MSG_USERS_SPLIT, S.MSG_NO_HUNT])
        self.assertFalse(st.kill_ok)

    def test_root_on_a_panel_splits(self):
        with mock.patch.object(S, "volume_uid", return_value=0):
            rc, lines, calls, st = self.run_main(0, env={"P_SERVER_UUID": "abc"})
        self.assertEqual(st.users, "split")
        self.assertIn(("setgroups", [S.SERVER_GID]), calls)

    def test_root_on_a_panel_without_rights_keeps_one_user(self):
        # 1.24.0 final pass: e.g. rootless Wings (uid 0 without DAC_OVERRIDE and FOWNER) ran with 1.23
        rc, lines, calls, st = self.run_main(0, "00000000a80425f1", ppid=7, env={"P_SERVER_UUID": "abc"})
        self.assertEqual(lines, [S.MSG_USERS_PANEL % 0])
        self.assertEqual(st.users, "panel")
        self.assertIn("boot", calls)
        self.assertNotIn(("setgroups", [S.SERVER_GID]), [c for c in calls if isinstance(c, tuple)])
        with mock.patch.object(S, "volume_uid", return_value=988):
            rc, lines, calls, st = self.run_main(0, env={"P_SERVER_UUID": "abc"})
        self.assertEqual((st.users, lines), ("panel", [S.MSG_USERS_PANEL % 0]))

    def test_panel_and_user_keep_one_user(self):
        rc, lines, calls, st = self.run_main(988, "0000000000000000", ppid=7, env={"P_SERVER_UUID": "abc"})
        self.assertEqual(lines, [S.MSG_USERS_PANEL % 988])
        self.assertEqual(st.users, "panel")
        self.assertFalse(st.kill_ok)
        self.assertNotIn(("setgroups", [S.SERVER_GID]), [c for c in calls if isinstance(c, tuple)])
        self.assertIn(("umask", 0o077), calls)
        rc, lines, calls, st = self.run_main(1000, "0000000000000000", ppid=7)
        self.assertEqual(lines, [S.MSG_USERS_ONE % 1000])
        self.assertEqual(st.users, "user")
        self.assertFalse([c for c in calls if isinstance(c, tuple) and c[0] == "setgroups"])


# ---------------------------------------------------------------- children
class Children(Base):
    def test_child_ids(self):
        st = self.state(prepare=False)
        for users in ("one", "panel", "user"):
            st.users = users
            for who in ("server", "dashboard", "sweep"):
                self.assertEqual(S.child_ids(st, who), {})
        st.users = "split"
        self.assertEqual(S.child_ids(st, "server"), {"user": 1000, "group": 1000, "extra_groups": []})
        self.assertEqual(S.child_ids(st, "dashboard"), {"user": 1001, "group": 1001, "extra_groups": [1000]})
        self.assertEqual(S.child_ids(st, "sweep"), {"user": 1001, "group": 1001, "extra_groups": [1000]})
        with self.assertRaises(ValueError):
            S.child_ids(st, "other")

    def ready_server(self, users):
        st = self.state({"BEAMMP_AUTH_KEY": KEY}, users=users)
        with open(os.path.join(self.home, "ServerConfig.toml"), "w") as f:
            f.write(CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        return st

    def test_server_gets_its_user(self):
        for users, want in (("one", None), ("split", (1000, 1000, []))):
            st = self.ready_server(users)
            with mock.patch.object(S, "_popen", return_value=FakeProc()) as po, \
                    mock.patch.object(S, "run_sweep"), \
                    mock.patch("os.fchown", create=True) as fchown:
                self.assertEqual(S.start_server(st), {"ok": True, "msg": "done"})
            kw = po.call_args[1]
            if want is None:
                self.assertNotIn("user", kw)
                fchown.assert_not_called()
            else:
                self.assertEqual((kw["user"], kw["group"], kw["extra_groups"]), want)
                # the runtime config with the key belongs to the server user
                self.assertEqual(fchown.call_args[0][1:], (S.SERVER_UID, S.SERVER_GID))
            self.assertFalse(kw["env"].get("EASY_USER_SPLIT"))       # the server's environment is unchanged
            st.server.proc.rc = 0
            os.remove(st.binary)

    def test_dashboard_and_sweep_get_theirs(self):
        for users in ("one", "split"):
            st = self.state(users=users)
            with mock.patch.object(S, "_popen", return_value=FakeProc()) as po, \
                    mock.patch.object(S, "data_dir_ok", return_value=True):
                self.assertTrue(S.start_dashboard(st))
                self.assertTrue(S.run_sweep(st))
            dash_kw, sweep_kw = po.call_args_list[0][1], po.call_args_list[1][1]
            for kw in (dash_kw, sweep_kw):
                if users == "one":
                    self.assertNotIn("user", kw)
                else:
                    self.assertEqual((kw["user"], kw["group"], kw["extra_groups"]), (1001, 1001, [1000]))
            self.assertEqual(dash_kw["env"].get("EASY_USER_SPLIT"), "split" if users == "split" else None)

    def test_dash_env_says_the_mode(self):
        st = self.state(prepare=False)
        self.assertNotIn("EASY_USER_SPLIT", S.dash_env(st))
        for users in ("split", "panel", "user"):
            st.users = users
            self.assertEqual(S.dash_env(st)["EASY_USER_SPLIT"], users)
            self.assertNotIn("EASY_USER_SPLIT", S.clean_env(st))
            self.assertNotIn("EASY_USER_SPLIT", S.sweep_env(st))
        st.users = "no-rights"
        self.assertNotIn("EASY_USER_SPLIT", S.dash_env(st))


# ---------------------------------------------------------------- leftover server processes
class KillUid(Base):
    REAL_KILL_ALL = staticmethod(S.kill_as_server_user)

    def setUp(self):
        super().setUp()
        p = mock.patch.object(S, "kill_as_server_user", return_value=True)     # never a real kill(-1) in a test
        self.kill_all = p.start()
        self.addCleanup(p.stop)

    def test_kill_as_server_user(self):
        # 1.24.0 final pass: one kill(-1) as uid 1000, so a process that forks in a loop can't outlive the hunt
        calls = []
        self.assertTrue(self.REAL_KILL_ALL(run=lambda *a, **k: calls.append((a, k))))
        (args, kw), = calls
        self.assertEqual(args[0][:4], [S.sys.executable, "-I", "-S", "-c"])
        self.assertEqual(kw["user"], S.SERVER_UID)
        self.assertEqual(kw["group"], S.SERVER_GID)
        self.assertEqual(kw["extra_groups"], [])
        self.assertEqual(kw["env"], {})
        code = args[0][4]
        self.assertIn("os.kill(-1,signal.SIGKILL)", code)
        compile(code, "kill", "exec")
        for exc in (PermissionError(1, "x"), ValueError("not POSIX"), S.subprocess.TimeoutExpired("x", 30)):
            def boom(*a, _e=exc, **k):
                raise _e
            self.assertFalse(self.REAL_KILL_ALL(run=boom))

    def test_hunt_kills_by_user_first(self):
        st = self.state(prepare=False)
        order = []
        self.kill_all.side_effect = lambda: order.append("kill -1") or True
        with mock.patch.object(S, "kill_uid", side_effect=lambda *a, **k: order.append("pass") or 0):
            st.users, st.kill_ok = "split", False
            S.hunt_leftovers(st)
            self.assertEqual(order, [])
            st.users, st.kill_ok = "panel", True
            S.hunt_leftovers(st)
            self.assertEqual(order, [])
            st.users, st.kill_ok = "split", True
            S.hunt_leftovers(st)
        self.assertEqual(order, ["kill -1", "pass"])

    def proc_tree(self, entries):
        d = os.path.join(self.tmp, "proc")
        os.makedirs(d)
        for name, status in entries.items():
            os.makedirs(os.path.join(d, name))
            if status is not None:
                with open(os.path.join(d, name, "status"), "w") as f:
                    f.write(status)
        return d

    def test_kills_only_the_server_user(self):
        me = str(os.getpid())
        u = "Name:\tx\nUid:\t%s\t%s\t%s\t%s\nGid:\t0\t0\t0\t0\n"
        d = self.proc_tree({
            "1": u % (1000, 1000, 1000, 1000),           # never PID 1
            me: u % (1000, 1000, 1000, 1000),            # never itself
            "100": u % (0, 0, 0, 0),
            "101": u % (0, 1000, 0, 0),                  # effective uid matches
            "102": u % (1000, 0, 0, 0),                  # real uid matches
            "103": "Name:\tx\nUid:\tgarbage\n",
            "104": None,                                 # no status file (unreadable)
            "105": u % (1001, 1001, 1001, 1001),         # the dashboard: not hunted
            "106": u % (1000, 1000, 1000, 1000),         # gone before the kill
            "107": "Name:\tx\nState:\tZ (zombie)\nUid:\t1000\t1000\t1000\t1000\n",    # dead already
            "108": "Name:\tx\nState:\tS (sleeping)\nUid:\t1000\t1000\t1000\t1000\n",  # real layout
            "self": u % (1000, 1000, 1000, 1000),
            "abc": u % (1000, 1000, 1000, 1000),
        })
        killed = []

        def kill(pid, sig):
            if pid == 106:
                raise ProcessLookupError
            killed.append((pid, sig))

        self.assertEqual(S.kill_uid(1000, proc_dir=d, kill=kill, own_ns=True), 3)
        self.assertEqual(sorted(killed), [(101, S.SIGKILL), (102, S.SIGKILL), (108, S.SIGKILL)])
        killed.clear()
        self.assertEqual(S.kill_uid(1000, proc_dir=d, kill=kill), 0)              # own_ns defaults to off
        self.assertEqual(S.kill_uid(1000, proc_dir=d, kill=kill, own_ns=False), 0)
        self.assertEqual(killed, [])
        self.assertEqual(S.kill_uid(1000, proc_dir=os.path.join(d, "missing"), kill=kill, own_ns=True), 0)

    def test_hunt_only_in_split_with_own_namespace(self):
        st = self.state(prepare=False)
        with mock.patch.object(S, "kill_uid", return_value=0) as ku:
            for users, ok in (("one", True), ("panel", True), ("user", True), ("split", False)):
                st.users, st.kill_ok = users, ok
                S.hunt_leftovers(st)
            ku.assert_not_called()
            st.users, st.kill_ok = "split", True
            S.hunt_leftovers(st)
            ku.assert_called_once_with(S.SERVER_UID, own_ns=True)

    def test_hunt_repeats_until_nothing_is_left(self):
        st = self.state(prepare=False)
        st.users, st.kill_ok = "split", True
        # a process that forks in a loop: each pass finds the child the last one could not see
        with mock.patch.object(S, "kill_uid", side_effect=[2, 1, 0, 5]) as ku:
            self.assertEqual(S.hunt_leftovers(st), 3)
        self.assertEqual(ku.call_count, 3)
        # never more than HUNT_PASSES passes
        with mock.patch.object(S, "kill_uid", return_value=1) as ku:
            self.assertEqual(S.hunt_leftovers(st), S.HUNT_PASSES)
        self.assertEqual(ku.call_count, S.HUNT_PASSES)

    def test_hunt_after_stop_and_before_start(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY}, users="split")
        st.kill_ok = True
        with open(os.path.join(self.home, "ServerConfig.toml"), "w") as f:
            f.write(CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        order = []
        with mock.patch.object(S, "kill_uid", side_effect=lambda *a, **k: order.append("hunt") or 0), \
                mock.patch.object(S, "write_atomic", side_effect=lambda *a, **k: order.append("runtime config")), \
                mock.patch.object(S, "_popen", side_effect=lambda *a, **k: order.append("popen") or FakeProc()), \
                mock.patch.object(S, "run_sweep"):
            S.start_server(st)
            self.assertEqual(order, ["hunt", "runtime config", "popen"])
            order.clear()
            st.server.proc.rc = None

            def sig(p, s, group=False):                 # never a real signal: the fake pid may exist
                order.append("signal")
                p.rc = 0
            with mock.patch.object(S, "_signal", side_effect=sig):
                S.stop_server(st)
            self.assertEqual(order, ["signal", "hunt"])


# ---------------------------------------------------------------- the data folder
class DataDir(Base):
    def test_data_dir_ok(self):
        st = self.state(prepare=False)
        with mock.patch.object(S, "DASH_UID", 4711):
            for fake, ok in ((fake_stat(stat.S_IFDIR | 0o750, uid=4711), True),
                             (fake_stat(stat.S_IFDIR | 0o700, uid=4711), True),
                             (fake_stat(stat.S_IFDIR | 0o750, uid=4712), False),    # wrong owner
                             (fake_stat(stat.S_IFDIR | 0o750, uid=0), False),
                             (fake_stat(stat.S_IFDIR | 0o770, uid=4711), False),    # group may write
                             (fake_stat(stat.S_IFDIR | 0o757, uid=4711), False),    # others may write
                             (fake_stat(stat.S_IFLNK | 0o777, uid=4711), False),    # a link
                             (fake_stat(stat.S_IFREG | 0o600, uid=4711), False),
                             (FileNotFoundError(), False)):
                with mock.patch("os.lstat", side_effect=self.lstat_for(st.data, fake)):
                    self.assertEqual(S.data_dir_ok(st), ok, fake)

    def test_dashboard_stays_off_on_a_bad_data_folder(self):
        st = self.state(users="split")
        with mock.patch.object(S, "data_dir_ok", return_value=False), \
                mock.patch.object(S, "_popen", side_effect=AssertionError("started")), \
                mock.patch.object(S, "say") as say:
            self.assertFalse(S.start_dashboard(st))
            self.assertFalse(S.start_dashboard(st))           # a retry says nothing new
        self.assertEqual((st.dash.state, st.dash.why), ("failed", "data_bad"))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_DATA_BAD % st.data])
        # one-user modes never ask
        st.users = "user"
        with mock.patch.object(S, "data_dir_ok", side_effect=AssertionError("asked")), \
                mock.patch.object(S, "_popen", return_value=FakeProc()):
            self.assertTrue(S.start_dashboard(st))

    def test_late_writes_need_a_safe_folder(self):
        st = self.state(users="split")
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        st.secrets = {"VT_API_KEY": "made-up-value"}
        stamp = os.path.join(st.data, S.VERSION_STAMP)
        # during boot (nothing else runs yet) root writes without asking
        with mock.patch.object(S, "data_dir_ok", side_effect=AssertionError("asked")):
            S.save_secrets(st)
            S.write_version_stamp(st)
        self.assertTrue(os.path.exists(st.secrets_file))
        self.assertTrue(os.path.exists(stamp))
        os.remove(st.secrets_file)
        os.remove(stamp)
        st.booted = True
        with mock.patch.object(S, "data_dir_ok", return_value=False):
            with self.assertRaises(OSError):
                S.save_secrets(st)
            S.write_version_stamp(st)                         # silent
            res = S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": "other-made-up"})
        self.assertEqual(res, {"ok": False, "msg": "could not save (OSError)"})
        self.assertEqual(st.secrets, {"VT_API_KEY": "made-up-value"})
        self.assertFalse(os.path.exists(st.secrets_file))
        self.assertFalse(os.path.exists(stamp))
        with mock.patch.object(S, "data_dir_ok", return_value=True):
            S.save_secrets(st)
            S.write_version_stamp(st)
        self.assertTrue(os.path.exists(st.secrets_file))
        self.assertTrue(os.path.exists(stamp))
        # one-user modes never ask, before or after boot
        st.users = "user"
        with mock.patch.object(S, "data_dir_ok", side_effect=AssertionError("asked")):
            S.save_secrets(st)
            S.write_version_stamp(st)


class OneUserVolume(Base):
    def test_converted_volume_with_one_user_stops(self):
        st = self.state(users="user", prepare=False)
        os.makedirs(st.data)
        with mock.patch("os.getuid", create=True, return_value=4711), \
                mock.patch("os.lstat", side_effect=self.lstat_for(st.data, fake_stat(stat.S_IFDIR | 0o750,
                                                                                    uid=4712))), \
                mock.patch.object(S, "prepare_volume", side_effect=AssertionError("went on")), \
                mock.patch.object(S, "say") as say:
            self.assertFalse(S.boot(st))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_SPLIT_VOLUME % (st.data, 4712, 4711)])

    def test_own_or_missing_folder_goes_on(self):
        st = self.state(users="panel", prepare=False)
        with mock.patch("os.getuid", create=True, return_value=4711), mock.patch.object(S, "say") as say:
            self.assertTrue(S.one_user_volume_ok(st))                    # no .easyserver yet
            for fake in (fake_stat(stat.S_IFDIR | 0o750, uid=4711),      # its own
                         fake_stat(stat.S_IFLNK | 0o777, uid=4712)):     # a link: prepare_volume refuses it
                with mock.patch("os.lstat", side_effect=self.lstat_for(st.data, fake)):
                    self.assertTrue(S.one_user_volume_ok(st))
            st.users = "split"                                           # split: the owner fix handles it
            with mock.patch("os.lstat", side_effect=AssertionError("asked")):
                self.assertTrue(S.one_user_volume_ok(st))
        say.assert_not_called()


# ---------------------------------------------------------------- files the supervisor writes
class Files(Base):
    def test_write_atomic_owner_before_rename(self):
        order = []
        real_replace = os.replace
        path = os.path.join(self.tmp, "x.toml")
        with mock.patch("os.fchown", create=True, side_effect=lambda fd, u, g: order.append(("fchown", u, g))), \
                mock.patch("os.replace", side_effect=lambda a, b: order.append("replace") or real_replace(a, b)):
            S.write_atomic(path, "data", 0o600, owner=(4711, 4712))
            self.assertEqual(order, [("fchown", 4711, 4712), "replace"])
            order.clear()
            S.write_atomic(path, "data", 0o600)
            self.assertEqual(order, ["replace"])
        with open(path) as f:
            self.assertEqual(f.read(), "data")
        # a failed fchown leaves no temp file and no new file
        os.remove(path)
        with mock.patch("os.fchown", create=True, side_effect=OSError(22, "Invalid argument")):
            with self.assertRaises(OSError):
                S.write_atomic(path, "data", 0o600, owner=(4711, 4712))
        self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith(".x.toml")], [])
        self.assertFalse(os.path.exists(path))

    @unittest.skipIf(IS_WIN, "file modes are POSIX")
    def test_status_and_answer_modes(self):
        for users, mode in (("one", 0o600), ("panel", 0o600), ("user", 0o600), ("split", 0o644)):
            st = self.state(users=users)
            self.assertTrue(S.write_status(st, force=True))
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(st.run, "status.json")).st_mode), mode, users)
            S._answer(st, "a" * 32, {"ok": True, "msg": "done"})
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(st.ctl_out, "a" * 32 + ".json")).st_mode), mode)
            shutil.rmtree(self.run)

    @unittest.skipIf(IS_WIN, "folder modes and links are POSIX")
    def test_prepare_run(self):
        st = self.state(users="split", prepare=False)
        os.makedirs(os.path.join(self.home, ".easyserver"))
        # a link at the run folder's place is removed, never followed
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        with open(os.path.join(target, "keep"), "w") as f:
            f.write("x")
        os.symlink(target, self.run)
        with mock.patch("os.chown") as chown, mock.patch.object(S, "say"):
            self.assertTrue(S.prepare_volume(st))
        self.assertTrue(os.path.exists(os.path.join(target, "keep")))
        self.assertFalse(os.path.islink(self.run))
        self.check_run(st, chown)
        # a folder left from the last run (a server process may have made it) is wiped
        with open(os.path.join(st.ctl_in, "planted.req"), "w") as f:
            f.write("{}")
        os.makedirs(os.path.join(self.run, "extra"))
        with mock.patch("os.chown") as chown:
            self.assertTrue(S.prepare_run(st))
        self.assertEqual(os.listdir(st.ctl_in), [])
        self.assertFalse(os.path.exists(os.path.join(self.run, "extra")))
        self.check_run(st, chown)
        # a file in the way is removed too
        shutil.rmtree(self.run)
        with open(self.run, "w") as f:
            f.write("x")
        with mock.patch("os.chown") as chown:
            self.assertTrue(S.prepare_run(st))
        self.check_run(st, chown)
        # without a safe rmtree it stops
        with mock.patch.object(S.shutil.rmtree, "avoids_symlink_attacks", False), \
                mock.patch("os.chown"), mock.patch.object(S, "say") as say:
            self.assertFalse(S.prepare_run(st))
        self.assertIn("not safe", say.call_args[0][0])

    def check_run(self, st, chown):
        mode = lambda p: stat.S_IMODE(os.lstat(p).st_mode)
        main = os.path.dirname(st.runtime_cfg)
        self.assertEqual(sorted(os.listdir(self.run)), ["ctl-in", "ctl-out", "main"])
        self.assertEqual((mode(self.run), mode(st.ctl_in), mode(st.ctl_out), mode(main)),
                         (0o755, 0o700, 0o755, 0o700))
        self.assertEqual(sorted(c[0] for c in chown.call_args_list),
                         sorted([(st.ctl_in, S.DASH_UID, S.DASH_GID), (main, S.SERVER_UID, S.SERVER_GID)]))

    def test_one_user_run_folder_is_unchanged(self):
        st = self.state(users="user", prepare=False)
        with mock.patch.object(S, "prepare_run", side_effect=AssertionError("split code")), \
                mock.patch.object(S, "say"):
            self.assertTrue(S.prepare_volume(st))
        for d in (st.run, st.ctl_in, st.ctl_out, os.path.dirname(st.runtime_cfg)):
            self.assertTrue(os.path.isdir(d))
            if not IS_WIN:
                self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)


# ---------------------------------------------------------------- control requests in split mode
@unittest.skipIf(IS_WIN, "file owner checks are POSIX")
class ControlSplit(Base):
    def req(self, st, rid, mode=0o600, body=None):
        p = os.path.join(st.ctl_in, rid + ".req")
        with open(p, "w") as f:
            f.write(json.dumps(body or {"id": rid, "action": "nothing"}))
        os.chmod(p, mode)
        return p

    def answer(self, st, rid):
        p = os.path.join(st.ctl_out, rid + ".json")
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return json.load(f), stat.S_IMODE(os.stat(p).st_mode)

    def test_split_rules(self):
        st = self.state(users="split")
        good, open_, linked, other = "a" * 32, "b" * 32, "c" * 32, "d" * 32
        with mock.patch.object(S, "DASH_UID", os.getuid()), mock.patch.object(S, "data_dir_ok", return_value=True):
            self.req(st, good)
            self.req(st, open_, 0o644)                      # others could read it: not how control() writes
            p = self.req(st, linked)
            os.link(p, os.path.join(self.tmp, "second-name"))
            S.serve_control(st)
            self.assertEqual(os.listdir(st.ctl_in), [])
            self.assertEqual(self.answer(st, good), ({"ok": False, "msg": S.ANS_NOT_AVAILABLE}, 0o644))
            self.assertIsNone(self.answer(st, open_))
            self.assertIsNone(self.answer(st, linked))
        # a request of another user (the runner's uid is not the dashboard's here)
        with mock.patch.object(S, "DASH_UID", os.getuid() + 1), mock.patch.object(S, "data_dir_ok", return_value=True):
            self.req(st, other)
            S.serve_control(st)
            self.assertIsNone(self.answer(st, other))
            self.assertEqual(os.listdir(st.ctl_in), [])

    def test_bad_data_folder_blocks_everything(self):
        st = self.state(users="split")
        rid = "e" * 32
        with mock.patch.object(S, "DASH_UID", os.getuid()), \
                mock.patch.object(S, "data_dir_ok", return_value=False), \
                mock.patch.object(S, "handle", side_effect=AssertionError("ran")), \
                mock.patch.object(S, "run_job", side_effect=AssertionError("ran")):
            self.req(st, rid, body={"id": rid, "action": "stop"})
            S.serve_control(st)
        self.assertEqual(self.answer(st, rid), ({"ok": False, "msg": S.ANS_DATA_BAD}, 0o644))
        self.assertEqual(st.server.stop_seq, 0)

    def test_one_user_mode_keeps_todays_rules(self):
        st = self.state(users="user")
        rid = "f" * 32
        with mock.patch.object(S, "data_dir_ok", side_effect=AssertionError("asked")):
            self.req(st, rid, 0o644)                        # today's check: own uid, any mode
            S.serve_control(st)
        self.assertEqual(self.answer(st, rid), ({"ok": False, "msg": S.ANS_NOT_AVAILABLE}, 0o600))


# ================================================================ package "volume owners"
# plan_fix / top_owner_ok are pure and run everywhere. apply_fix walks a real temp tree (POSIX) with a recording
# `ops` that never changes an owner: it remembers what it was asked and answers fstat with it, so a second run and
# the check after the fix see the "fixed" volume. The uids are patched to differ from the runner's own (which may
# be 1001 = DASH_UID on GitHub) and from each other.
REG, DIR, LNK, FIFO = stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK, stat.S_IFIFO


class VolumeConstants(unittest.TestCase):
    def test_texts(self):
        for name in ("MSG_LINKS_REMOVED", "MSG_FOREIGN", "MSG_MIGRATED", "MSG_FIX_FAILED", "MSG_FIX_LIMIT"):
            self.assertIsInstance(module_literal(name), str)
        self.assertIn("Removed 2 links", S.MSG_LINKS_REMOVED % 2)
        self.assertEqual(S.MSG_FOREIGN % ("/home/container", 988, 988, 988),
                         "The data folder /home/container belongs to uid 988. Give it to uid 1000 (sudo chown -R "
                         "1000:1000 <folder>), or start with --user 988:988.")
        self.assertIn("/x (EINVAL)", S.MSG_FIX_FAILED % ("/x", "EINVAL"))
        self.assertNotIn("%", S.MSG_MIGRATED + S.MSG_FIX_LIMIT)
        self.assertIn(str(module_literal("MAX_FIX")), S.MSG_FIX_LIMIT)
        self.assertEqual(module_literal("TOP_FILES"), ("BeamMP-Server", "ServerConfig.toml", "Server.log"))
        self.assertEqual(module_literal("TEMP_PREFIXES"), tuple("." + n + "." for n in (module_literal("SECRETS_FILE"),
                                                                                       module_literal("VERSION_STAMP"))))

    def test_walk_never_follows_or_changes_by_path(self):
        """Review rule of the package: no chown/chmod by path, no following links, no os.walk in the fix code."""
        names = {"plan_fix", "FixOps", "_fix_fd", "_open_regular", "_walk_fix", "_fixed_ok", "apply_fix",
                 "fix_owners", "volume_owner_ok"}
        found = set()
        for node in SUP_AST.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names:
                found.add(node.name)
                src = ast.unparse(node)
                for bad in ("os.chown(", "os.chmod(", "os.lchown(", "follow_symlinks=True", "os.walk(",
                            "os.path.realpath", "shutil."):
                    self.assertNotIn(bad, src, node.name)
                for call in [n for n in ast.walk(node) if isinstance(n, ast.Call)]:
                    if ast.unparse(call.func) == "os.fwalk":
                        kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
                        self.assertEqual(kw.get("follow_symlinks"), "False")
                        self.assertIn("dir_fd", kw)
        self.assertEqual(found, names)

    def test_fix_is_the_last_boot_step(self):
        boot = next(n for n in SUP_AST.body if isinstance(n, ast.FunctionDef) and n.name == "boot")
        self.assertEqual(ast.unparse(boot.body[-1]), "return fix_owners(st)")


class PlanFix(unittest.TestCase):
    def setUp(self):
        p = mock.patch.multiple(S, SERVER_UID=1000, SERVER_GID=1000, DASH_UID=1001, DASH_GID=1001)
        p.start()
        self.addCleanup(p.stop)

    def test_top_owner_ok(self):
        self.assertTrue(S.top_owner_ok(0))
        self.assertTrue(S.top_owner_ok(1000))
        self.assertFalse(S.top_owner_ok(988))
        self.assertFalse(S.top_owner_ok(1001))

    def test_every_row(self):
        P = S.plan_fix
        # the top folder: root's, group 1000, sticky
        self.assertEqual(P("top", "", DIR | 0o755, 1000, 1000, 2), ("fix", 0, 1000, 0o1770))
        self.assertEqual(P("top", "", DIR | 0o755, 0, 0, 2), ("fix", 0, 1000, 0o1770))
        # top-level files
        self.assertEqual(P("topfile", "BeamMP-Server", REG | 0o4755, 1000, 1000, 1), ("fix", 0, 0, 0o755))
        self.assertEqual(P("topfile", "ServerConfig.toml", REG | 0o600, 0, 0, 1), ("fix", 1000, 1000, 0o660))
        self.assertEqual(P("topfile", "Server.log", REG | 0o600, 1000, 1000, 1), ("fix", 1000, 1000, 0o640))
        self.assertEqual(P("topfile", "Server.log", REG | 0o2644, 1000, 1000, 1), ("fix", 1000, 1000, 0o644))
        self.assertIsNone(P("topfile", "Server.log", REG | 0o640, 1000, 1000, 1))
        self.assertIsNone(P("topfile", ".pteroignore", REG | 0o600, 0, 0, 1))          # other files: left alone
        # Resources: owner kept (root's -> 1000), group 1000, folders setgid 2770, files +660, set-id removed
        self.assertEqual(P("res", "", DIR | 0o700, 0, 0, 2), ("fix", 1000, 1000, 0o2770))
        self.assertEqual(P("res", "Client", DIR | 0o755, 1000, 1000, 2), ("fix", 1000, 1000, 0o2775))
        self.assertEqual(P("res", "Client/a.zip", REG | 0o644, 0, 0, 1), ("fix", 1000, 1000, 0o664))
        self.assertEqual(P("res", "Client/b.zip", REG | 0o644, 1001, 1000, 1), ("fix", 1001, 1000, 0o664))
        self.assertEqual(P("res", "Server/x/s", REG | 0o6755, 1000, 1000, 1), ("fix", 1000, 1000, 0o775))
        self.assertEqual(P("res", "Server/x/o", REG | 0o600, 988, 988, 1), ("fix", 988, 1000, 0o660))
        # .easyserver: the dashboard's alone, 0750
        self.assertEqual(P("datatop", "", DIR | 0o755, 1000, 1000, 3), ("fix", 1001, 1001, 0o750))
        self.assertEqual(P("datatop", "", DIR | 0o700, 0, 0, 3), ("fix", 1001, 1001, 0o750))
        # below it: dashboard's, mode kept, set-id removed on files
        self.assertEqual(P("data", "tls", DIR | 0o700, 1000, 1000, 2), ("fix", 1001, 1001, 0o700))
        self.assertEqual(P("data", "tls/key.pem", REG | 0o600, 1000, 1000, 1), ("fix", 1001, 1001, 0o600))
        self.assertEqual(P("data", "users.json", REG | 0o6644, 1000, 1000, 1), ("fix", 1001, 1001, 0o644))
        # a hard-linked file below .easyserver is locked to its owner
        self.assertEqual(P("data", "tls/key.pem", REG | 0o664, 1000, 1000, 2), ("fix", 1001, 1001, 0o600))
        self.assertEqual(P("data", "secrets.container", REG | 0o644, 1000, 1000, 3), ("fix", 0, 0, 0o600))
        # review: a second name of the key store (root's after its own name was fixed) stays root's, whatever the
        # order of the walk, so the check after the fix can't fail on every start
        self.assertIsNone(P("data", "tls/key.pem", REG | 0o600, 0, 0, 2))
        self.assertEqual(P("data", "tls/key.pem", REG | 0o664, 0, 0, 2), ("fix", 0, 0, 0o600))
        self.assertEqual(P("data", "users.json", REG | 0o644, 0, 0, 1), ("fix", 1001, 1001, 0o644))
        # the supervisor's own files: root 0600 (only directly in .easyserver)
        for n in ("secrets.container", "beammp-version", "login-reset.done"):
            self.assertEqual(P("data", n, REG | 0o644, 1000, 1000, 1), ("fix", 0, 0, 0o600), n)
            self.assertEqual(P("data", "tls/" + n, REG | 0o644, 1000, 1000, 1), ("fix", 1001, 1001, 0o644), n)
        # write_atomic leftovers that may hold keys: deleted
        for n in (".secrets.container.abc123", ".beammp-version.x_9"):
            self.assertEqual(P("data", n, REG | 0o600, 0, 0, 1), ("delete",), n)
            self.assertEqual(P("data", n, REG | 0o600, 1000, 1000, 2), ("delete",), n)
        self.assertEqual(P("data", "tls/.secrets.container.abc", REG | 0o600, 1000, 1000, 1), ("fix", 1001, 1001, 0o600))
        self.assertEqual(P("data", ".secrets.container.abc", FIFO | 0o600, 1000, 1000, 1), ("delete",))

    def test_links_and_special_files(self):
        P = S.plan_fix
        for kind in ("data", "datatop"):
            self.assertEqual(P(kind, "tls", LNK | 0o777, 1000, 1000, 1), ("delete",))
        for kind in ("top", "topfile", "res"):
            self.assertIsNone(P(kind, "x", LNK | 0o777, 1000, 1000, 1), kind)
        for kind in ("top", "topfile", "res", "data", "datatop"):
            for t in (FIFO, stat.S_IFSOCK, stat.S_IFCHR, stat.S_IFBLK):
                # 1.24.0 final pass: below .easyserver deleted by name (a FIFO at state.json.tmp would hang the
                # dashboard); everywhere else never touched
                want = ("delete",) if kind == "data" else None
                self.assertEqual(P(kind, "state.json.tmp", t | 0o666, 1000, 1000, 1), want, (kind, t))
        # hard links outside .easyserver: never made shared
        self.assertIsNone(P("res", "Server/x/key.pem", REG | 0o600, 1000, 1000, 2))
        self.assertIsNone(P("topfile", "BeamMP-Server", REG | 0o755, 1000, 1000, 2))
        self.assertIsNone(P("topfile", "ServerConfig.toml", REG | 0o600, 1000, 1000, 2))
        # a file where a folder belongs (and the other way round) is left alone
        self.assertIsNone(P("top", "", REG | 0o644, 1000, 1000, 1))
        self.assertIsNone(P("datatop", "", REG | 0o644, 1000, 1000, 1))
        self.assertIsNone(P("topfile", "BeamMP-Server", DIR | 0o755, 1000, 1000, 2))

    def test_second_plan_changes_nothing(self):
        P = S.plan_fix
        cases = [("top", "", DIR | 0o755, 1000, 1000, 2), ("topfile", "BeamMP-Server", REG | 0o4755, 1000, 1000, 1),
                 ("topfile", "ServerConfig.toml", REG | 0o600, 0, 0, 1),
                 ("topfile", "Server.log", REG | 0o600, 1000, 1000, 1),
                 ("res", "", DIR | 0o700, 0, 0, 2), ("res", "Client/a.zip", REG | 0o6644, 0, 0, 1),
                 ("datatop", "", DIR | 0o755, 1000, 1000, 3), ("data", "tls", DIR | 0o2700, 1000, 1000, 2),
                 ("data", "tls/key.pem", REG | 0o4664, 1000, 1000, 2), ("data", "users.json", REG | 0o644, 0, 0, 1),
                 ("data", "beammp-version", REG | 0o644, 1000, 1000, 1)]
        for kind, rel, mode, uid, gid, nlink in cases:
            plan = P(kind, rel, mode, uid, gid, nlink)
            self.assertEqual(plan[0], "fix", (kind, rel))
            fixed = (mode & ~0o7777) | plan[3]
            self.assertIsNone(P(kind, rel, fixed, plan[1], plan[2], nlink), (kind, rel))


class Recorder:
    """ops for apply_fix: records every change by inode and answers fstat as if it had been made."""

    def __init__(self, simulate=True, fail_chown=None):
        self.calls = []
        self.over = {}
        self.simulate = simulate
        self.fail_chown = fail_chown
        self.acl_tries = []         # (inode, is_dir) of every remove_acls
        self.acls = {}              # inode -> set of planted ACL names (remove_acls takes them away when simulate)
        self.fail_acl = None

    def remove_acls(self, fd, is_dir):
        if self.fail_acl is not None:
            raise self.fail_acl
        ino = self.key(fd)[1]
        self.acl_tries.append((ino, is_dir))
        if ino in self.acls and self.simulate:
            self.calls.append(("acl", ino))
            self.acls[ino] -= set(S.ACL_NAMES[:2 if is_dir else 1])

    def acl_names(self, fd):
        return sorted(self.acls.get(self.key(fd)[1], ()))

    @staticmethod
    def key(fd):
        s = os.fstat(fd)
        return (s.st_dev, s.st_ino)

    def fchown(self, fd, uid, gid):
        if self.fail_chown is not None:
            raise self.fail_chown
        self.calls.append(("chown", self.key(fd)[1], uid, gid))
        self.over.setdefault(self.key(fd), {}).update(uid=uid, gid=gid)

    def fchmod(self, fd, mode):
        self.calls.append(("chmod", self.key(fd)[1], mode))
        self.over.setdefault(self.key(fd), {})["mode"] = mode

    def unlink(self, name, dir_fd=None):
        self.calls.append(("unlink", name))
        os.unlink(name, dir_fd=dir_fd)

    def fstat(self, fd):
        s = os.fstat(fd)
        o = self.over.get((s.st_dev, s.st_ino), {}) if self.simulate else {}
        mode = (s.st_mode & ~0o7777) | o["mode"] if "mode" in o else s.st_mode
        return os.stat_result((mode, s.st_ino, s.st_dev, s.st_nlink, o.get("uid", s.st_uid), o.get("gid", s.st_gid),
                               s.st_size, 0, 0, 0))

    def inodes(self, kind=None):
        return [c[1] for c in self.calls if kind is None or c[0] == kind]


@unittest.skipIf(IS_WIN or not hasattr(os, "fwalk"), "the fd-based walk is POSIX")
class ApplyFix(Base):
    def setUp(self):
        super().setUp()
        uid, gid = os.getuid(), os.getgid()
        p = mock.patch.multiple(S, SERVER_UID=uid + 1, SERVER_GID=gid + 1, DASH_UID=uid + 2, DASH_GID=gid + 2)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(S, "top_owner_ok", return_value=True)     # the runner's own temp folder
        p.start()
        self.addCleanup(p.stop)
        self.outside = os.path.join(self.tmp, "outside")
        os.makedirs(self.outside)
        self.write(self.outside, "secret.txt")

    def write(self, *parts, mode=0o644):
        p = os.path.join(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("x")
        os.chmod(p, mode)
        return p

    def ino(self, *parts):
        return os.lstat(os.path.join(self.home, *parts)).st_ino

    def tree(self):
        h = self.home
        self.write(h, "BeamMP-Server", mode=0o755)
        self.write(h, "ServerConfig.toml", mode=0o600)
        self.write(h, "Server.log", mode=0o600)
        self.write(h, ".pteroignore", mode=0o600)
        self.write(h, "Resources", "Client", "mod.zip")
        self.write(h, "Resources", "Server", "EasyServerStats", "main.lua")
        os.makedirs(os.path.join(h, "Resources", "Server", "x"))
        os.symlink(os.path.join(self.outside, "secret.txt"), os.path.join(h, "Resources", "Server", "x", "lnk"))
        os.symlink(self.outside, os.path.join(h, "Resources", "Server", "x", "lnkdir"))
        os.mkfifo(os.path.join(h, "Resources", "Server", "x", "pipe"))
        a = self.write(h, "Resources", "Server", "x", "a.txt")
        os.link(a, os.path.join(h, "Resources", "Server", "x", "b.txt"))
        self.write(h, ".easyserver", "settings.json", mode=0o600)
        self.write(h, ".easyserver", "secrets.container", mode=0o600)
        self.write(h, ".easyserver", ".secrets.container.k3y", mode=0o600)
        key = self.write(h, ".easyserver", "tls", "key.pem", mode=0o664)
        os.link(key, os.path.join(h, "Resources", "Server", "x", "key.pem"))       # planted by a 1.23 plugin
        os.symlink(os.path.join(self.outside, "secret.txt"), os.path.join(h, ".easyserver", "planted"))
        os.symlink("../Resources", os.path.join(h, ".easyserver", "planteddir"))
        os.mkfifo(os.path.join(h, ".easyserver", "pipe"))

    def fix(self, ops, users="split"):
        st = self.state(users=users, prepare=False)
        with mock.patch.object(S, "say") as say:
            res = S.apply_fix(st, ops)
        return st, res, [c[0][0] for c in say.call_args_list]

    def test_first_run(self):
        self.tree()
        x = ("Resources", "Server", "x")
        skipped = {self.ino(*x, n) for n in ("lnk", "lnkdir", "pipe", "a.txt")}
        key_ino = self.ino(".easyserver", "tls", "key.pem")
        opened = []
        real_open = os.open

        def watch_open(path, *a, **kw):
            opened.append(os.path.basename(str(path)))
            return real_open(path, *a, **kw)

        rec = Recorder()
        with mock.patch("os.open", side_effect=watch_open):
            st, res, said = self.fix(rec)
        self.assertEqual(said, [])
        self.assertEqual(res, {"data_moved": True, "links": 2, "special": 1, "read_only": None})
        self.assertNotIn("pipe", opened)                                  # a FIFO is never opened
        self.assertNotIn("secret.txt", opened)
        # links, the FIFO and the Resources-only hard link never reach ops
        self.assertEqual(skipped & set(rec.inodes()), set())
        # links below .easyserver: the link itself is deleted, its target stays
        self.assertEqual(sorted(c[1] for c in rec.calls if c[0] == "unlink"),
                         [".secrets.container.k3y", "pipe", "planted", "planteddir"])
        for n in ("planted", "planteddir", ".secrets.container.k3y", "pipe"):     # (the FIFO: 1.24.0 final pass)
            self.assertFalse(os.path.lexists(os.path.join(self.home, ".easyserver", n)))
        self.assertTrue(os.path.exists(os.path.join(self.outside, "secret.txt")))
        self.assertTrue(os.path.isdir(os.path.join(self.home, "Resources")))
        # the hard-linked key is locked to the dashboard (owner and & 0o700), once, by the .easyserver walk
        self.assertIn(("chown", key_ino, S.DASH_UID, S.DASH_GID), rec.calls)
        self.assertIn(("chmod", key_ino, 0o600), rec.calls)
        self.assertEqual(rec.inodes().count(key_ino), 2)
        # every other entry got its owner
        want = {
            (): (0, S.SERVER_GID, 0o1770),
            ("BeamMP-Server",): (0, 0, 0o755),
            ("ServerConfig.toml",): (S.SERVER_UID, S.SERVER_GID, 0o660),
            ("Server.log",): (os.getuid(), S.SERVER_GID, 0o640),
            ("Resources",): (os.getuid(), S.SERVER_GID, None),
            ("Resources", "Client", "mod.zip"): (os.getuid(), S.SERVER_GID, 0o664),
            ("Resources", "Server", "EasyServerStats", "main.lua"): (os.getuid(), S.SERVER_GID, 0o664),
            ("Resources", "Server", "x"): (os.getuid(), S.SERVER_GID, None),
            (".easyserver",): (S.DASH_UID, S.DASH_GID, 0o750),
            (".easyserver", "settings.json"): (S.DASH_UID, S.DASH_GID, 0o600),
            (".easyserver", "secrets.container"): (0, 0, 0o600),
            (".easyserver", "tls"): (S.DASH_UID, S.DASH_GID,           # folders below it keep their mode
                                     stat.S_IMODE(os.lstat(os.path.join(self.home, ".easyserver", "tls")).st_mode)),
        }
        for parts, (uid, gid, mode) in want.items():
            ino = self.ino(*parts)
            self.assertIn(("chown", ino, uid, gid), rec.calls, parts)
            if mode is not None:
                self.assertIn(("chmod", ino, mode), rec.calls, parts)
            else:                                                       # Resources folders: setgid 2770 or more
                real = stat.S_IMODE(os.lstat(os.path.join(self.home, *parts)).st_mode)
                self.assertIn(("chmod", ino, (real & 0o777) | 0o2770), rec.calls, parts)
        self.assertNotIn(self.ino(".pteroignore"), rec.inodes())         # other top-level files: left alone
        # chown before chmod on every entry (chown may clear set-id bits)
        for ino in set(rec.inodes("chown")):
            kinds = [c[0] for c in rec.calls if c[1] == ino]
            self.assertEqual(kinds[0], "chown", ino)
        # .easyserver is walked before Resources
        data = {self.ino(".easyserver"), self.ino(".easyserver", "settings.json")}
        res_ = {self.ino("Resources"), self.ino("Resources", "Client", "mod.zip")}
        order = rec.inodes()
        self.assertLess(max(order.index(i) for i in data), min(order.index(i) for i in res_))
        # the second start changes nothing and says nothing
        rec.calls.clear()
        st, res, said = self.fix(rec)
        self.assertEqual(rec.calls, [])
        self.assertEqual(res, {"data_moved": False, "links": 0, "special": 0, "read_only": None})
        self.assertEqual(said, [])

    def test_check_after_the_fix(self):
        """A volume that takes chown and changes nothing (simulate=False: fstat shows the old owners) stops."""
        self.tree()
        st, res, said = self.fix(Recorder(simulate=False))
        self.assertIsNone(res)
        self.assertEqual(said, [S.MSG_FIX_FAILED % (st.home, "not applied")])
        # only the key store left wrong
        rec = Recorder()
        real = rec.fstat

        def fstat(fd):
            s = real(fd)
            return os.stat_result((s.st_mode | 0o044,) + tuple(s)[1:]) if S.stat.S_ISREG(s.st_mode) and \
                s.st_ino == self.ino(".easyserver", "secrets.container") else s
        rec.fstat = fstat
        st, res, said = self.fix(rec)
        self.assertIsNone(res)
        self.assertEqual(said, [S.MSG_FIX_FAILED % (st.secrets_file, "not applied")])

    def test_chown_refused(self):
        import errno
        self.tree()
        st, res, said = self.fix(Recorder(fail_chown=OSError(errno.EINVAL, "Invalid argument")))
        self.assertIsNone(res)
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Could not change the owner of " + st.home), said)
        self.assertTrue(said[0].endswith("(EINVAL). Nothing was started. See the README (Docker Compose)."), said)

    def test_limit_is_for_resources_only(self):
        self.tree()
        for i in range(5):
            self.write(self.home, "Resources", "Client", "m%d.zip" % i)
        with mock.patch.object(S, "MAX_FIX", 1):
            rec = Recorder()
            st, res, said = self.fix(rec)
        self.assertEqual(said, [S.MSG_FIX_LIMIT])
        self.assertIsNotNone(res)
        # every .easyserver entry is still fixed
        for parts in ((".easyserver",), (".easyserver", "settings.json"), (".easyserver", "secrets.container"),
                      (".easyserver", "tls"), (".easyserver", "tls", "key.pem")):
            self.assertIn(self.ino(*parts), rec.inodes("chown"), parts)
        self.assertEqual(res["links"], 2)
        # only the first Resources entry (the folder itself) was done
        self.assertIn(self.ino("Resources"), rec.inodes())
        for i in range(5):
            self.assertNotIn(self.ino("Resources", "Client", "m%d.zip" % i), rec.inodes())

    def test_data_moved_only_when_an_owner_changed(self):
        self.write(self.home, ".easyserver", "settings.json", mode=0o600)
        self.write(self.home, "Resources", "Client", "mod.zip")
        os.chmod(os.path.join(self.home, ".easyserver"), 0o700)
        # the dashboard's files already belong to its user (here: the runner): only modes and Resources change
        with mock.patch.multiple(S, DASH_UID=os.getuid(), DASH_GID=os.getgid()):
            rec = Recorder()
            st, res, said = self.fix(rec)
        self.assertEqual(res, {"data_moved": False, "links": 0, "special": 0, "read_only": None})
        self.assertIn(("chmod", self.ino(".easyserver"), 0o750), rec.calls)
        self.assertNotIn(self.ino(".easyserver"), rec.inodes("chown"))
        self.assertIn(self.ino("Resources", "Client", "mod.zip"), rec.inodes("chown"))
        self.assertEqual(said, [])

    def test_deep_folders_are_left_alone(self):
        """Review: Python 3.11's fwalk recurses; a plugin's very deep folders must not make every start fail."""
        import sys
        deep = [self.home, "Resources", "Server"] + ["d%d" % i for i in range(6)]
        self.write(*(deep + ["f.txt"]))
        self.write(self.home, ".easyserver", "a", "b", "c", "x.json")
        with mock.patch.object(S, "FIX_DEPTH", 2):
            rec = Recorder()
            st, res, said = self.fix(rec)
        self.assertIsNotNone(res)
        self.assertEqual(said, [])
        done = set(rec.inodes())
        self.assertIn(self.ino("Resources", "Server", "d0"), done)          # depth 2: the folder itself is fixed
        self.assertNotIn(self.ino("Resources", "Server", "d0", "d1"), done)  # below it: left alone
        self.assertNotIn(self.ino(*(deep[1:] + ["f.txt"])), done)
        self.assertIn(self.ino(".easyserver", "a", "b"), done)
        self.assertNotIn(self.ino(".easyserver", "a", "b", "c"), done)
        # the real limit is far below Python's recursion limit
        self.assertLess(S.FIX_DEPTH * 4, sys.getrecursionlimit())

    def test_foreign_top_folder(self):
        self.tree()
        with mock.patch.object(S, "top_owner_ok", return_value=False):
            rec = Recorder()
            st, res, said = self.fix(rec)
        self.assertIsNone(res)
        self.assertEqual(rec.calls, [])
        u = os.getuid()
        self.assertEqual(said, [S.MSG_FOREIGN % (st.home, u, u, u)])

    # ------------------------------------------------------------ 1.24.0 final pass
    def test_planted_acls_are_removed(self):
        """A 1.23 plugin owned .easyserver and may have planted ACLs: chmod would keep them in force."""
        self.tree()
        rec = Recorder()
        planted = {n: self.ino(*n) for n in ((), (".easyserver",), (".easyserver", "settings.json"),
                                              (".easyserver", "tls"), ("ServerConfig.toml",),
                                              ("Resources", "Client", "mod.zip"))}
        for ino in planted.values():
            rec.acls[ino] = set(S.ACL_NAMES)
        st, res, said = self.fix(rec)
        self.assertIsNotNone(res, said)
        self.assertEqual(said, [])
        tries = dict(rec.acl_tries)
        for parts in ((), (".easyserver",), (".easyserver", "tls")):
            self.assertIs(tries[planted[parts]], True, parts)              # folders: access and default ACL
            self.assertEqual(rec.acls[planted[parts]], set(), parts)
        for parts in ((".easyserver", "settings.json"), ("ServerConfig.toml",)):
            self.assertIs(tries[planted[parts]], False, parts)             # files: only the access ACL
            self.assertEqual(rec.acls[planted[parts]], {"system.posix_acl_default"}, parts)
        self.assertIn(self.ino(".easyserver", "secrets.container"), tries)
        self.assertIn(self.ino(".easyserver", "tls", "key.pem"), tries)
        # Resources is the game server's own: its ACLs are left alone
        self.assertNotIn(planted[("Resources", "Client", "mod.zip")], tries)
        self.assertNotIn(self.ino("Resources"), tries)
        # the ACL goes before the owner and mode change of the same entry
        ino = planted[(".easyserver",)]
        kinds = [c[0] for c in rec.calls if c[1] == ino]
        self.assertEqual(kinds[0], "acl", kinds)

    def test_check_after_the_fix_sees_an_acl_left(self):
        self.tree()
        for parts, where in (((".easyserver",), "data"), ((), "home")):
            rec = Recorder()
            rec.acls[self.ino(*parts)] = {"system.posix_acl_access"}
            rec.remove_acls = lambda fd, is_dir: None              # a file system that keeps it
            st, res, said = self.fix(rec)
            self.assertIsNone(res)
            self.assertEqual(said, [S.MSG_FIX_FAILED % (getattr(st, where), "not applied")])

    def test_acl_removal_refused_stops(self):
        import errno
        self.tree()
        rec = Recorder()
        rec.fail_acl = OSError(errno.EPERM, "Operation not permitted")
        st, res, said = self.fix(rec)
        self.assertIsNone(res)
        self.assertEqual(said, [S.MSG_FIX_FAILED % (st.home, "EPERM")])

    def test_fifo_in_easyserver_is_deleted_never_opened(self):
        os.makedirs(os.path.join(self.home, ".easyserver", "tls"))
        os.mkfifo(os.path.join(self.home, ".easyserver", "state.json.tmp"), 0o666)
        os.mkfifo(os.path.join(self.home, ".easyserver", "tls", "x.tmp"), 0o600)
        os.mkfifo(os.path.join(self.home, "p"))                     # outside .easyserver: never touched
        opened = []
        real_open = os.open
        rec = Recorder()
        with mock.patch("os.open", side_effect=lambda p, *a, **k: opened.append(os.path.basename(str(p)))
                        or real_open(p, *a, **k)):
            st, res, said = self.fix(rec)
        self.assertEqual(res["special"], 2)
        self.assertNotIn("state.json.tmp", opened)
        self.assertNotIn("x.tmp", opened)
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".easyserver", "state.json.tmp")))
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".easyserver", "tls", "x.tmp")))
        self.assertIn(("unlink", "state.json.tmp"), rec.calls)
        self.assertTrue(stat.S_ISFIFO(os.lstat(os.path.join(self.home, "p")).st_mode))

    def test_read_only_mount_inside_resources_is_left_alone(self):
        import errno
        self.tree()
        shared = self.write(self.home, "Resources", "Server", "Shared", "plugin.lua")
        ro_dir = self.ino("Resources", "Server", "Shared")
        ro_file = os.lstat(shared).st_ino

        class RO(Recorder):
            def fchown(self, fd, uid, gid):
                if self.key(fd)[1] in (ro_dir, ro_file):
                    raise OSError(errno.EROFS, "Read-only file system")
                Recorder.fchown(self, fd, uid, gid)
        rec = RO()
        st, res, said = self.fix(rec)
        self.assertIsNotNone(res, said)
        self.assertEqual(said, [])
        self.assertEqual(res["read_only"], os.path.join(st.home, "Resources", "Server", "Shared"))
        self.assertNotIn(ro_file, rec.inodes())                     # not walked below the read-only folder
        self.assertIn(self.ino("Resources", "Client", "mod.zip"), rec.inodes("chown"))
        # EROFS in the dashboard's folder still stops the start
        rec2 = RO()
        ro_dir = self.ino(".easyserver")
        rec2.calls.clear()
        st, res, said = self.fix(rec2)
        self.assertIsNone(res)
        self.assertEqual(said, [S.MSG_FIX_FAILED % (st.data, "EROFS")])


class ResourcesRepair(Base):
    """1.24.0 final pass: in split mode the game server user owns Resources and could put a link or a file in its
    place to stop every start; root moves it aside at boot instead. One-user modes stop as before."""

    def prep(self, users):
        st = self.state(users=users, prepare=False)
        with mock.patch.object(S, "prepare_run", return_value=True), mock.patch.object(S, "say") as say:
            ok = S.prepare_volume(st)
        return st, ok, [c[0][0] for c in say.call_args_list]

    def test_a_file_in_place_of_resources(self):
        res = os.path.join(self.home, "Resources")
        with open(res, "w") as f:
            f.write("x")
        st, ok, said = self.prep("split")
        self.assertTrue(ok, said)
        self.assertTrue(os.path.isdir(res) and not os.path.islink(res))
        for sub in ("Client", "Server"):
            self.assertTrue(os.path.isdir(os.path.join(res, sub)))
        aside = [n for n in os.listdir(self.home) if n.startswith("Resources.moved-")]
        self.assertEqual(len(aside), 1)
        self.assertRegex(aside[0], r"^Resources\.moved-[0-9a-f]{8}$")
        self.assertTrue(os.path.isfile(os.path.join(self.home, aside[0])))
        self.assertEqual(said, [S.MSG_RES_MOVED % (res, os.path.join(self.home, aside[0]))])

    @unittest.skipIf(IS_WIN, "links are POSIX here")
    def test_a_link_in_place_of_client(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(os.path.join(self.home, "Resources"))
        client = os.path.join(self.home, "Resources", "Client")
        os.symlink(outside, client)
        st, ok, said = self.prep("split")
        self.assertTrue(ok, said)
        self.assertFalse(os.path.islink(client))
        self.assertTrue(os.path.isdir(client))
        self.assertEqual(os.listdir(outside), [], "nothing made through the link")
        self.assertEqual(len(said), 1)

    def test_one_user_modes_and_the_dashboards_folder_still_stop(self):
        for users, name in (("user", "Resources"), ("panel", "Resources"), ("split", ".easyserver")):
            with self.subTest(users=users, name=name):
                p = os.path.join(self.home, name)
                shutil.rmtree(self.home)
                os.makedirs(self.home)
                with open(p, "w") as f:
                    f.write("x")
                st, ok, said = self.prep(users)
                self.assertFalse(ok)
                self.assertEqual(said, ["The folder %s is a link or a file. Remove it, then start again." % p])
                self.assertTrue(os.path.isfile(p))

    def test_text(self):
        self.assertEqual(S.MSG_RES_MOVED % ("/h/Resources", "/h/Resources.moved-0a1b2c3d"),
                         "/h/Resources was a link or a file, not a folder. It was moved to /h/Resources.moved-0a1b2c3d "
                         "and a new, empty folder was made.")
        self.assertIn("Removed 3 pipes or sockets", S.MSG_SPECIAL_REMOVED % 3)
        self.assertTrue((S.MSG_READ_ONLY % "/h/Resources/Server/S").startswith("/h/Resources/Server/S is read-only"))


class AclOps(unittest.TestCase):
    """1.24.0 final pass: the real FixOps ACL calls (os mocked: runs everywhere)."""

    def test_remove_acls(self):
        import errno
        seen = []

        def rm(fd, name):
            seen.append((fd, name))
            raise OSError(errno.ENODATA if hasattr(errno, "ENODATA") else errno.EOPNOTSUPP, "none")
        with mock.patch("os.removexattr", create=True, side_effect=rm):
            S.FixOps().remove_acls(7, True)
            S.FixOps().remove_acls(8, False)
        self.assertEqual(seen, [(7, "system.posix_acl_access"), (7, "system.posix_acl_default"),
                                (8, "system.posix_acl_access")])
        for code in (errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)):
            with mock.patch("os.removexattr", create=True, side_effect=OSError(code, "no ACLs here")):
                S.FixOps().remove_acls(7, True)
        with mock.patch("os.removexattr", create=True, side_effect=OSError(errno.EPERM, "no")):
            with self.assertRaises(OSError):
                S.FixOps().remove_acls(7, True)
        with mock.patch("os.removexattr", create=True, return_value=None) as rx:
            S.FixOps().remove_acls(9, True)
        self.assertEqual(rx.call_count, 2)

    def test_acl_names(self):
        import errno
        with mock.patch("os.listxattr", create=True,
                        return_value=["user.x", "system.posix_acl_access", "security.selinux"]):
            self.assertEqual(S.FixOps().acl_names(3), ["system.posix_acl_access"])
        with mock.patch("os.listxattr", create=True, side_effect=OSError(errno.EOPNOTSUPP, "x")):
            self.assertEqual(S.FixOps().acl_names(3), [])
        with mock.patch("os.listxattr", create=True, side_effect=OSError(errno.EBADF, "x")):
            with self.assertRaises(OSError):
                S.FixOps().acl_names(3)


class FixOwners(Base):
    def test_one_user_modes_change_nothing(self):
        for users in ("one", "panel", "user"):
            st = self.state(users=users, prepare=False)
            with mock.patch.object(S, "apply_fix", side_effect=AssertionError("walked")), \
                    mock.patch.object(S, "say") as say:
                self.assertTrue(S.fix_owners(st))
                self.assertTrue(S.volume_owner_ok(st))
            say.assert_not_called()

    def test_split_says_what_it_did(self):
        st = self.state(users="split", prepare=False)
        for res, lines in (({"data_moved": True, "links": 3}, [S.MSG_MIGRATED, S.MSG_LINKS_REMOVED % 3]),
                           ({"data_moved": False, "links": 0}, []),
                           ({"data_moved": False, "links": 0, "special": 2, "read_only": "/h/Resources/Server/S"},
                            [S.MSG_SPECIAL_REMOVED % 2, S.MSG_READ_ONLY % "/h/Resources/Server/S"]),
                           (None, None)):
            with mock.patch.object(S, "apply_fix", return_value=res) as af, mock.patch.object(S, "say") as say:
                self.assertEqual(S.fix_owners(st), res is not None)
            af.assert_called_once()
            if lines is not None:
                self.assertEqual([c[0][0] for c in say.call_args_list], lines)

    def test_only_before_the_first_child(self):
        st = self.state(users="split", prepare=False)
        st.dash.proc = FakeProc()
        with mock.patch.object(S, "apply_fix", side_effect=AssertionError("walked")):
            self.assertFalse(S.fix_owners(st))
        st.dash.proc, st.booted = None, True
        with mock.patch.object(S, "apply_fix", side_effect=AssertionError("walked")):
            self.assertFalse(S.fix_owners(st))

    def boot_steps(self):
        names = ("one_user_volume_ok", "volume_owner_ok", "prepare_volume", "ensure_server_binary",
                 "apply_pinned_version", "ensure_config", "load_secrets", "migrate_key_file", "sync_port_file",
                 "install_plugin", "write_pteroignore", "first_password", "fix_owners")
        order = []
        patches = [mock.patch.object(S, n, side_effect=(lambda n: lambda *a, **k: order.append(n) or True)(n))
                   for n in names]
        return order, names, patches

    def test_boot_order_and_result(self):
        st = self.state(users="split", prepare=False)
        order, names, patches = self.boot_steps()
        for p in patches:
            p.start()
        try:
            self.assertTrue(S.boot(st))
            self.assertEqual(tuple(order), names)
            S.fix_owners.side_effect = lambda *a, **k: False
            self.assertFalse(S.boot(st))
        finally:
            for p in patches:
                p.stop()

    def test_foreign_volume_stops_before_anything_is_written(self):
        st = self.state(users="split", prepare=False)
        with mock.patch.object(S, "top_owner_ok", return_value=False), \
                mock.patch.object(S, "prepare_volume", side_effect=AssertionError("wrote")), \
                mock.patch.object(S, "say") as say:
            self.assertFalse(S.boot(st))
        uid = os.stat(self.home).st_uid
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_FOREIGN % (self.home, uid, uid, uid)])
        with mock.patch.object(S, "top_owner_ok", return_value=True), mock.patch.object(S, "say") as say:
            self.assertTrue(S.volume_owner_ok(st))
        say.assert_not_called()


# ---------------------------------------------------------------- WP4: the dashboard side (Health check, config writes)
import harness  # noqa: E402  (sets BEAMMP_DIR before dashboard.py is imported)
D = harness.D

SPLIT_TEXTS = {
    "split": ("pass", "Server plugins run as their own user. They can't read the dashboard's files or your login.", ""),
    "panel": ("info", "Your hosting panel runs everything as one user, so server plugins can read the dashboard's saved "
                      "keys and your login.",
              "Only install server plugins you trust, and only give file access in the panel to people you trust."),
    "user": ("warn", "The container was started as one fixed user (for example with --user), so server plugins can read "
                     "the dashboard's saved keys and your login.",
             "Start the container without --user (as in docker-compose.yml) so server plugins get their own user."),
}


class DashUsersCheck(unittest.TestCase):
    def setUp(self):
        self._was = (D.CONTAINER, D.CONTAINER_USERS)
        self.addCleanup(self.restore)

    def restore(self):
        D.CONTAINER, D.CONTAINER_USERS = self._was

    def test_each_mode(self):
        for kind in ("docker", "pterodactyl"):
            D.CONTAINER = kind
            for mode, want in SPLIT_TEXTS.items():
                D.CONTAINER_USERS = mode
                self.assertEqual(D.container_users_check(), want, (kind, mode))
            D.CONTAINER_USERS = ""
            self.assertIsNone(D.container_users_check())      # an older supervisor said nothing

    def test_none_outside_a_container(self):
        D.CONTAINER = ""
        for mode in ("split", "panel", "user", ""):
            D.CONTAINER_USERS = mode
            self.assertIsNone(D.container_users_check())

    def test_health_wiring(self):
        self.assertIn("plugins_user", D.HEALTH_GO)
        self.assertEqual(D.HEALTH_GO["plugins_user"], "")
        import inspect
        src = inspect.getsource(D.health_report)
        self.assertIn("cu = container_users_check()", src)
        self.assertIn('c("plugins_user", "Server plugins", *cu)', src)
        # right after the "4. our plugin" block, before the mods
        self.assertLess(src.index("# 4. our plugin"), src.index("container_users_check()"))
        self.assertLess(src.index("container_users_check()"), src.index("# 5. mods"))

    def test_env_is_read_only_in_a_container(self):
        """CONTAINER_USERS is read once at import: only the three real modes, and only in a container."""
        code = ("import sys; sys.path.insert(0, %r); import dashboard as D; print('<' + D.CONTAINER_USERS + '>')"
                % os.path.join(ROOT, "dashboard"))
        tmp = tempfile.mkdtemp(prefix="es-users-")
        self.addCleanup(shutil.rmtree, tmp, True)
        import subprocess
        import sys

        def run(**env):
            e = {k: v for k, v in os.environ.items() if not k.startswith(("EASY_", "MODSCAN_"))}
            e.update(BEAMMP_DIR=tmp, **env)
            if IS_WIN:
                e["LOCALAPPDATA"] = e["APPDATA"] = e["USERPROFILE"] = tmp
            # Windows: without -I, so this second Python loads the test guard too (tests/testguard.py refuses project
            # code in a program that does not load it)
            r = subprocess.run([sys.executable] + ([] if IS_WIN else ["-I"]) + ["-c", code], env=e, cwd=tmp,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            return r.stdout.strip().splitlines()[-1]
        self.assertEqual(run(EASY_USER_SPLIT="split"), "<>")                 # not a container
        if IS_WIN:
            self.assertEqual(run(EASY_CONTAINER="docker", EASY_USER_SPLIT="split"), "<>")   # never on Windows
            return
        self.assertEqual(run(EASY_CONTAINER="docker", EASY_USER_SPLIT="split"), "<split>")
        self.assertEqual(run(EASY_CONTAINER="pterodactyl", EASY_USER_SPLIT="panel"), "<panel>")
        self.assertEqual(run(EASY_CONTAINER="docker", EASY_USER_SPLIT="user"), "<user>")
        self.assertEqual(run(EASY_CONTAINER="docker", EASY_USER_SPLIT="one"), "<>")
        self.assertEqual(run(EASY_CONTAINER="docker", EASY_USER_SPLIT="root"), "<>")


class DashHealthFilter(unittest.TestCase):
    """get_health shows "Server plugins" to the owner only (the advice is about installing plugins)."""
    class FakeHandler(D.Handler):
        def __init__(self, sess):                       # no socket: only what get_health reads
            self.sess, self.sent = sess, []

        def send(self, code, obj=None, ctype="application/json", extra=None):
            self.sent.append((code, obj))

    def setUp(self):
        harness.start()

    def checks(self, sess):
        rep = {"checks": [{"id": "plugin", "state": "pass"}, {"id": "plugins_user", "state": "warn"},
                          {"id": "mods", "state": "pass"}]}
        h = self.FakeHandler(sess)
        with mock.patch.object(D, "health_report", return_value=rep), \
                mock.patch.object(D, "nat_probe", side_effect=AssertionError("deep")):
            h.get_health({})
        self.assertEqual(h.sent[0][0], 200)
        return [c["id"] for c in h.sent[0][1]["checks"]]

    def test_owner_sees_it(self):
        self.assertIn("plugins_user", self.checks({"user": "owner", "role": "owner"}))

    def test_others_do_not(self):
        for role in ("admin", "moderator", "viewer"):
            with mock.patch.object(D, "find_user", return_value={"name": "bob", "role": role}):
                ids = self.checks({"user": "bob", "role": role})
            self.assertNotIn("plugins_user", ids, role)
            self.assertIn("plugin", ids, role)
            self.assertIn("mods", ids, role)

    def test_hidden_warning_does_not_colour_the_page(self):
        rep = {"overall": "warn", "warned": 1, "failed": 0,
               "checks": [{"id": "plugins_user", "state": "warn"}, {"id": "mods", "state": "info"},
                          {"id": "plugin", "state": "pass"}]}
        for who, want in (({"user": "owner", "role": "owner"}, "warn"), ({"user": "bob", "role": "admin"}, "info")):
            h = self.FakeHandler(who)
            with mock.patch.object(D, "health_report", return_value=json.loads(json.dumps(rep))),                     mock.patch.object(D, "find_user", return_value={"name": "bob", "role": "admin"}):
                h.get_health({})
            self.assertEqual(h.sent[0][1]["overall"], want)
        self.assertEqual(h.sent[0][1]["warned"], 0)

    def test_owner_rule_is_the_plugin_install_route(self):
        self.assertIn("/api/plugins/install", D.OWNER_WRITE)


class DashOpenShared(unittest.TestCase):
    """open_shared(create=False): an existing file is opened without O_CREAT (fs.protected_regular=2 hosts with the
    sticky volume top); only a missing one is made with O_CREAT | O_EXCL."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-open-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "ServerConfig.toml")

    def recorded(self, fail_first):
        real = os.open
        calls = []

        def fake(path, flags, mode=0o777, *a, **kw):
            calls.append(flags)
            if fail_first and len(calls) == 1:
                raise FileNotFoundError(2, "No such file", path)
            return real(path, flags, mode, *a, **kw)
        return calls, fake

    def test_existing_file_no_o_creat(self):
        with open(self.path, "w") as f:
            f.write("old text that is longer\n")
        calls, fake = self.recorded(False)
        with mock.patch.object(D.os, "open", side_effect=fake):
            with D.open_shared(self.path, "w", create=False) as f:
                f.write("new\n")
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0] & os.O_CREAT)
        self.assertTrue(calls[0] & os.O_TRUNC)
        self.assertTrue(calls[0] & os.O_WRONLY)
        self.assertEqual(calls[0] & getattr(os, "O_NOFOLLOW", 0), getattr(os, "O_NOFOLLOW", 0))
        with open(self.path) as f:
            self.assertEqual(f.read(), "new\n")

    def test_missing_file_made_with_excl(self):
        calls, fake = self.recorded(True)
        with mock.patch.object(D.os, "open", side_effect=fake):
            with D.open_shared(self.path, "wb", create=False) as f:
                f.write(b"x")
        self.assertEqual(len(calls), 2)
        self.assertFalse(calls[0] & os.O_CREAT)
        self.assertEqual(calls[1] & (os.O_CREAT | os.O_EXCL), os.O_CREAT | os.O_EXCL)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"x")

    def test_missing_file_real(self):
        with D.open_shared(self.path, "w", create=False) as f:
            f.write("a\n")
        with open(self.path) as f:
            self.assertEqual(f.read(), "a\n")

    def test_default_is_unchanged(self):
        calls, fake = self.recorded(False)
        with mock.patch.object(D.os, "open", side_effect=fake):
            with D.open_shared(self.path, "w") as f:
                f.write("a")
            with D.open_shared(self.path, "a") as f:
                f.write("b")
            with D.open_shared(self.path, "r") as f:
                self.assertEqual(f.read(), "ab")
        self.assertTrue(calls[0] & os.O_CREAT)
        self.assertTrue(calls[1] & os.O_CREAT)
        self.assertFalse(calls[2] & os.O_CREAT)
        self.assertEqual(len(calls), 3)

    def test_create_false_does_not_touch_appends(self):
        with open(self.path, "w") as f:
            f.write("a")
        calls, fake = self.recorded(False)
        with mock.patch.object(D.os, "open", side_effect=fake):
            with D.open_shared(self.path, "a", create=False) as f:
                f.write("b")
        self.assertTrue(calls[0] & os.O_CREAT)

    @unittest.skipIf(IS_WIN, "POSIX: links")
    def test_create_false_refuses_a_link(self):
        target = os.path.join(self.tmp, "target")
        with open(target, "w") as f:
            f.write("keep")
        os.symlink(target, self.path)
        with self.assertRaises(OSError):
            D.open_shared(self.path, "w", create=False)
        with open(target) as f:
            self.assertEqual(f.read(), "keep")

    @unittest.skipIf(IS_WIN, "POSIX: in-place write")
    def test_in_place_keeps_the_inode(self):
        with open(self.path, "w") as f:
            f.write("old\n")
        ino = os.stat(self.path).st_ino
        with D.open_shared(self.path, "w", create=False) as f:
            f.write("new\n")
        self.assertEqual(os.stat(self.path).st_ino, ino)

    def test_write_config_text_uses_it(self):
        import inspect
        src = inspect.getsource(D.App.write_config_text)
        self.assertIn('open_shared(I().CONFIG, "w", create=False)', src)

    @unittest.skipIf(IS_WIN, "POSIX: Windows saves the config with a temp file and a rename")
    def test_write_config_text_passes_create_false(self):
        harness.start()
        text = D.APP.read_config_text()
        with mock.patch.object(D, "open_shared", wraps=D.open_shared) as m:
            D.APP.write_config_text(text)
        # the config is also read on the way (config history): only the writes count here
        cfg = [c for c in m.call_args_list if c[0][0] == D.I().CONFIG and len(c[0]) > 1 and c[0][1] != "r"]
        self.assertTrue(cfg)
        for c in cfg:
            self.assertEqual(c[0][1], "w")
            self.assertIs(c[1].get("create"), False)


if __name__ == "__main__":
    unittest.main()
