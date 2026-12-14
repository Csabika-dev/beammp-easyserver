"""The updater and the Linux installer put the game plugin only into the folders of BeamMP servers (M1 step R10b).

A folder below servers/ is left out only when it carries the mark of another game: a plain file server.properties, and
nothing at all called ServerConfig.toml. Every other folder is treated as in 1.27.0, also a broken one. Three places
ask that question, and they must give the same answer for the same folder: _plugin_folders (Windows) and _plugin_places
(Linux, what to back up) in dashboard/selfupdate.py, and the loop in install_es_files of linux/install.sh.

The second half is a rehearsal: the updater of 1.27.0 installs a made-up release that is built from the files of this
repository, and the updater that came with it installs the next one.

FROZEN_127 and LOOP_127 are what people have on their computers: never bring them "up to date".
Nothing here touches the network, a scheduled task, systemd or a running dashboard. install.sh is never run as a whole:
only its put_plugin function and that one loop, in a throw-away folder.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import functools  # noqa: E402
import hashlib  # noqa: E402
import inspect  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tarfile  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import test_control  # noqa: E402
import test_selfupdate as T  # noqa: E402  (its made-up servers and releases; its test classes stay in there)
from test_selfupdate import ROOT, S, read, snapshot, write  # noqa: E402

BASH = test_control.BASH
V127, NEXT, AFTER = "1.27.0", "1.98.0", "1.99.0"         # what is installed, and two made-up releases
PLUG = "Resources/Server/EasyServerStats/main.lua"

# The parts of selfupdate.py of 1.27.0 that meet a later release: the names and lists it looks for, and the two
# functions as they were.
FROZEN_127 = r'''
REPO = "Csabika-dev/beammp-easyserver"
API_URL = "https://api.github.com/repos/Csabika-dev/beammp-easyserver/releases/latest"
DOWNLOAD_BASE = "https://github.com/Csabika-dev/beammp-easyserver/releases/download/"
ASSETS = {"windows": "BeamMP-EasyServer-Windows.zip", "linux": "BeamMP-EasyServer-Linux.zip"}
MAX_ZIP = 50 * 1024 * 1024
MAX_ENTRIES = 2000
MAX_UNPACKED = 200 * 1024 * 1024
MAX_MANIFEST = 64 * 1024
MANIFEST = "selfupdate.json"
_DASH = (r"dashboard/[A-Za-z0-9_-]+\.(py|html|json)",
         r"dashboard/lang/[a-z]{2}(-[a-z]{2})?\.json",
         r"dashboard/EasyServerStats/main\.lua")
ALLOW = {"windows": _DASH + (r"(easyserver-common|start-server|add-mods)\.ps1",),
         "linux": _DASH + (r"install\.sh", r"control\.py")}
PLUGIN = "dashboard/EasyServerStats/main.lua"
WIN_TASK = "BeamMP Dashboard (EasyServer)"
SELFUPDATE_MARK = "# selfupdate-mode: 1"
LINUX_PATHS = {
    "es": "/usr/local/lib/beammp-easyserver",
    "etc": "/etc/beammp-easyserver",
    "state": "/var/lib/beammp-easyserver/selfupdate",
    "units": "/etc/systemd/system",
    "install": "/opt/beammp-server",
    "data": "/opt/beammp-server/.easyserver",
    "unit": "beammp-dashboard",
    "dash_user": "beammp-dash",
}
PLUGIN_DIRS = ("Resources", "Server", "EasyServerStats")


def _plugin_folders(server_dir):
    out = [os.path.join(server_dir, *PLUGIN_DIRS)]
    servers = os.path.join(server_dir, "servers")
    try:
        names = sorted(os.listdir(servers))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(servers, n)
        if os.path.isdir(d) and not _is_link(d):
            out.append(os.path.join(d, *PLUGIN_DIRS))
    return out


def _plugin_places(P):
    out = [("plugin/main", list(PLUGIN_DIRS))]
    servers = os.path.join(P["install"], "servers")
    try:
        names = sorted(os.listdir(servers))
    except OSError:
        names = []
    for n in names:
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n):
            out.append(("plugin/servers/" + n, ["servers", n] + list(PLUGIN_DIRS)))
    return out
'''
# guard.ps1 of 1.27.0 (with \n). It runs with admin rights, so an update that changes it needs the installer again.
GUARD_127 = "9b2b27e3c1f703c7fd297c7c0a6d59281fd3c6d58889174f921ac990c6459182"
PYTHON_127 = "3.13"

# the loop of install_es_files in 1.27.0
LOOP_127 = r'''
  for sd in "$INSTALL_DIR"/servers/*/; do
    [[ -d "$sd" && ! -L "${sd%/}" ]] || continue
    put_plugin "${sd}Resources/Server/EasyServerStats" || warn "Couldn't update the plugin in $sd"
  done
'''


def updater(path, frozen=""):
    """The selfupdate.py at `path` as a module of its own, the way the copy that really runs is one. With the frozen
    text it is the updater of 1.27.0. It can't start, stop or download anything that a test did not hand to it."""
    m = types.ModuleType("selfupdate_copy")
    m.__file__ = path
    exec(compile(read(path), path, "exec"), m.__dict__)
    exec(compile(frozen, "frozen-127", "exec"), m.__dict__)

    def never(*_a, **_k):
        raise AssertionError("the updater reached for the real system")
    m.urlopen = m._kill = m._schtasks = m._win_start = m._win_stop = m._run = m._linux_boot = never
    return m


def updater_127():
    return updater(os.path.join(ROOT, "dashboard", "selfupdate.py"), FROZEN_127)


def lines_of_loop(text):
    """The loop over the extra servers in install_es_files, as text."""
    a = text.index('  for sd in "$INSTALL_DIR"/servers/*/; do\n')
    return text[a:text.index("\n  done\n", a) + len("\n  done\n")]


def put_plugin_of(text):
    a = text.index("  put_plugin() {")
    return text[a:text.index("\n  }\n", a) + len("\n  }\n")]


def run_bash(script, *args):
    r = subprocess.run([BASH, "-c", "set -euo pipefail\n" + script, "x"] + [a.replace("\\", "/") for a in args],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8", "replace")


def link(target, path, folder=False):
    """Make a link, or skip the test on a Windows that does not let this user make one."""
    try:
        os.symlink(target, path, target_is_directory=folder)
    except OSError as e:
        if os.name != "nt":
            raise
        raise unittest.SkipTest("this Windows user may not make links: %s" % e)


# {name of the folder below servers/: (the files in it, is it another game's server?)}; a name that ends in "/" is a folder
PROP, CONF = "server.properties", "ServerConfig.toml"
FOLDERS = {
    "normal": ((CONF, PLUG), False),
    "noconfig": ((PLUG,), False),                         # broken: its settings file is gone
    "onlyres": (("Resources/",), False),
    "fresh": ((), False),                                 # made, never started
    "both": ((PROP, CONF), False),
    "conf-folder": ((PROP, CONF + "/"), False),           # a folder where the settings file belongs
    "prop-folder": ((PROP + "/",), False),
    "prop-folder-full": ((PROP + "/" + PROP,), False),
    "prop-deeper": (("world/" + PROP,), False),
    "prop-other-name": ((PROP + ".bak", "server.jar"), False),
    "UPPER_2": ((CONF,), False),
    "other": ((PROP, "world/level.dat"), True),
    "other-plug": ((PROP, PLUG), True),                   # an older updater put the plugin there
    "other-conf-deeper": ((PROP, "old/" + CONF), True),
}
# names that a shell would break on when they are not quoted
ODD = {"two words": ((CONF,), False), "other words": ((PROP,), True), "-n": ((), False), "-f": ((PROP,), True),
       "$HOME": ((PLUG,), False), "$(exit 9)": ((PROP,), True), "a;b": ((), False), "[a-z]": ((PROP,), True),
       "it's": ((PROP,), True), "árvíz": ((PROP, CONF), False), "őr": ((PROP,), True)}


class Tree(T.Tmp):
    """<tmp>/srv is a server folder with one folder below servers/ for every case."""
    folders = dict(FOLDERS, **ODD)

    def setUp(self):
        T.Tmp.setUp(self)
        self.srv = self.path("srv")
        self.servers = os.path.join(self.srv, "servers")
        for name, (files, _other) in self.folders.items():
            self.make(name, files)
        write(os.path.join(self.servers, "a-file"), "not a folder")
        write(os.path.join(self.srv, CONF), "[General]")

    def make(self, name, files):
        d = os.path.join(self.servers, name)
        os.makedirs(d, exist_ok=True)
        for f in files:
            if f.endswith("/"):
                os.makedirs(os.path.join(d, *f.strip("/").split("/")))
            else:
                write(os.path.join(d, *f.split("/")), "x")
        return d

    def windows(self, m):
        """The names below servers/ that get the plugin (None = the main server)."""
        out = []
        for d in m._plugin_folders(self.srv):
            rel = os.path.relpath(d, self.srv).replace(os.sep, "/").split("/")
            self.assertEqual(rel[-3:], ["Resources", "Server", "EasyServerStats"])
            out.append(rel[1] if rel[0] == "servers" else None)
        return out

    def linux(self, m):
        out = []
        for name, dirs in m._plugin_places({"install": self.srv}):
            self.assertEqual(dirs[-3:], list(S.PLUGIN_DIRS))
            self.assertEqual(name, "plugin/servers/" + dirs[1] if dirs[0] == "servers" else "plugin/main")
            out.append(dirs[1] if dirs[0] == "servers" else None)
        return out

    def installer(self, loop):
        rc, out, err = run_bash('INSTALL_DIR="$1"\nwarn() { echo "warn $*"; }\nput_plugin() { printf "%s\\n" "$1"; }\n'
                                + loop, self.srv)
        self.assertEqual((rc, err), (0, ""))
        top = self.srv.replace("\\", "/") + "/servers/"
        names = []
        for line in out.splitlines():
            self.assertTrue(line.startswith(top) and line.endswith("/Resources/Server/EasyServerStats"), line)
            names.append(line[len(top):-len("/Resources/Server/EasyServerStats")])
        return names

    def others(self):
        return {n for n, (_f, other) in self.folders.items() if other}

    def minus(self, names, gone):
        return [n for n in names if n not in gone]


class TheMark(Tree):
    def test_windows_leaves_out_only_another_games_server(self):
        before, now = self.windows(updater_127()), self.windows(S)
        self.assertEqual(set(before), {None} | set(self.folders), "1.27.0 took every folder")
        self.assertEqual(now, self.minus(before, self.others()), "the same list in the same order, without those")

    def test_the_linux_backup_leaves_out_only_another_games_server(self):
        before, now = self.linux(updater_127()), self.linux(S)
        self.assertEqual(set(before), {None, "-n", "-f", "a-file"} | set(FOLDERS))
        self.assertEqual(now, self.minus(before, self.others()))

    @unittest.skipUnless(BASH, "needs bash")
    def test_the_installer_leaves_out_only_another_games_server(self):
        before, now = self.installer(LOOP_127), self.installer(lines_of_loop(test_control.SH))
        self.assertEqual(set(before), set(self.folders))
        self.assertEqual(now, self.minus(before, self.others()))

    def test_without_such_a_folder_nothing_is_different(self):
        for n in self.others():
            shutil.rmtree(os.path.join(self.servers, n))
        old = updater_127()
        self.assertEqual(S._plugin_folders(self.srv), old._plugin_folders(self.srv))
        self.assertEqual(S._plugin_places({"install": self.srv}), old._plugin_places({"install": self.srv}))
        shutil.rmtree(self.servers)
        self.assertEqual(S._plugin_folders(self.srv), old._plugin_folders(self.srv))
        self.assertEqual(S._plugin_places({"install": self.srv}), old._plugin_places({"install": self.srv}))

    def test_nothing_is_read(self):
        """The folders belong to the game server's user. Root may look if a name is there, and no more than that."""
        boom = mock.Mock(side_effect=AssertionError("a file was opened"))
        with mock.patch("builtins.open", boom), mock.patch.object(os, "open", boom):
            self.windows(S)
            self.linux(S)


class Odd(Tree):
    """Links and pipes with one of the two names: never the mark of another game."""
    folders = {"normal": ((CONF,), False), "other": ((PROP, PLUG), True)}

    def check(self, names, listed=True):
        """Not one of these folders is taken for another game's. listed: the updater and the installer go there."""
        for n in names:
            self.assertEqual(n in self.windows(S), listed, n)
            self.assertIn(n, self.linux(S), n)
            if BASH:
                self.assertEqual(n in self.installer(lines_of_loop(test_control.SH)), listed, n)
        old = updater_127()
        self.assertEqual(self.windows(S), self.minus(self.windows(old), {"other"}))
        self.assertEqual(self.linux(S), self.minus(self.linux(old), {"other"}))
        if BASH:
            self.assertEqual(self.installer(lines_of_loop(test_control.SH)), self.minus(self.installer(LOOP_127), {"other"}))

    def test_a_link_is_never_the_mark(self):
        write(self.path("real.txt"), "x")
        link(self.path("real.txt"), os.path.join(self.make("prop-link", ()), PROP))
        link(self.path("gone.txt"), os.path.join(self.make("prop-dead-link", ()), PROP))
        self.check(["prop-link", "prop-dead-link"])

    def test_a_link_called_serverconfig_counts_as_there(self):
        write(self.path("real.txt"), "x")
        link(self.path("real.txt"), os.path.join(self.make("conf-link", (PROP,)), CONF))
        link(self.path("gone.txt"), os.path.join(self.make("conf-dead-link", (PROP,)), CONF))
        self.check(["conf-link", "conf-dead-link"])

    def test_a_linked_folder_is_as_in_1_27(self):
        """The installer and Windows skip it. The Linux list names it, and _plugin_read does not go through it."""
        link(os.path.join(self.servers, "other"), os.path.join(self.servers, "linked"), folder=True)
        self.check(["linked"], listed=False)
        if S._SAFE_FDS:                      # the stand-in for Windows looks only at main.lua itself, not at the folders
            self.assertIsNotNone(S._plugin_read(self.srv, ["servers", "other"] + list(S.PLUGIN_DIRS)), "there is one to read")
            self.assertIsNone(S._plugin_read(self.srv, ["servers", "linked"] + list(S.PLUGIN_DIRS)))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs Linux")
    def test_a_pipe_is_never_the_mark(self):
        os.mkfifo(os.path.join(self.make("pipe", ()), PROP))
        self.check(["pipe"])


class InstallerText(unittest.TestCase):
    """The loop in install.sh as text. Root runs it."""
    LOOK = 'LC_ALL=C stat -c %F -- "${sd}server.properties"'

    def test_the_mark_is_checked_after_the_link_and_before_the_plugin(self):
        loop = lines_of_loop(test_control.SH)
        self.assertEqual(test_control.SH.count('"$INSTALL_DIR"/servers/*/; do'), 1)
        self.assertIn(loop, test_control.body_of("install_es_files"))
        order = [loop.index(x) for x in ('! -L "${sd%/}"', self.LOOK, 'stat -- "${sd}ServerConfig.toml"', "put_plugin ")]
        self.assertEqual(order, sorted(order))

    def test_one_look_at_each_name_and_no_link_is_followed(self):
        """[[ -f ]] and [[ -e ]] follow a link, and a -L before them can be out of date by then. stat looks at the name
        itself. The same in selfupdate.py: lstat, not isfile or exists."""
        code = self.code()
        self.assertEqual((code.count("server.properties"), code.count("ServerConfig.toml")), (1, 1))
        self.assertNotRegex(code, r"stat [^|&;]*(-L|--dereference)\b")
        self.assertEqual(re.findall(r"-[a-zA-Z] \"\$\{?sd[^\"]*\"", code), ['-d "$sd"', '-L "${sd%/}"'])
        for f in (S._plugin_folders, S._plugin_places, S._plain_file):
            self.assertNotRegex(inspect.getsource(f), r"path\.(isfile|exists)\(")

    def code(self):
        return "\n".join(l for l in lines_of_loop(test_control.SH).splitlines() if not l.strip().startswith("#"))

    def test_root_reads_nothing_there(self):
        code = self.code()
        self.assertEqual(code.count(self.LOOK), 1)
        self.assertNotRegex(code.replace("$(" + self.LOOK, ""), r"<|\$\(|`|\b(cat|grep|sed|awk|head|python3?|source|jq|read)\b|servers\.json")
        for m in re.finditer(r"\$\{?sd", code):
            self.assertEqual(code[:m.start()].rsplit("\n", 1)[-1].count('"') % 2, 1, "not in quotes: " + code[m.start():][:40])


class UpdateWindows(T.WinTree):
    """A whole update on Windows with another game's server beside the BeamMP ones."""

    def setUp(self):
        T.WinTree.setUp(self)
        self.other = os.path.join(self.srv, "servers", "other")
        write(os.path.join(self.other, PROP), "server-port=25565\n")
        write(os.path.join(self.other, *PLUG.split("/")), "-- from an older updater\n")
        self.before = self.snap()
        self.left = snapshot(self.other)

    def saved(self):
        idx = S.read_json(os.path.join(self.base, "backup", "index.json"), limit=10 ** 7)
        return [e["path"] for e in idx["files"]]

    def test_it_is_not_touched_and_not_in_the_backup(self):
        self.assertEqual(self.apply()["result"], "ok")
        self.assertEqual(snapshot(self.other), self.left)
        self.assertEqual([p for p in self.saved() if p.endswith("main.lua")],
                         [PLUG, "servers/fresh/" + PLUG, "servers/two/" + PLUG])
        for p in (PLUG, "servers/fresh/" + PLUG, "servers/two/" + PLUG):
            self.assertEqual(read(os.path.join(self.srv, *p.split("/"))), b"-- plugin 1.18.0\n", p)

    def test_a_rollback_gives_back_everything(self):
        self.stage(T.release_files("windows", T.NEW, note="dies"))
        self.assertEqual(self.apply()["result"], "rolled_back")
        self.assertEqual(self.snap(), self.before)


class UpdateLinux(T.LinuxTree):
    def setUp(self):
        T.LinuxTree.setUp(self)
        self.other = os.path.join(self.P["install"], "servers", "other")
        write(os.path.join(self.other, PROP), "server-port=25565\n")
        write(os.path.join(self.other, *PLUG.split("/")), "-- from an older installer\n")
        self.before = self.snap()

    def test_it_is_not_in_the_backup_and_a_rollback_gives_back_everything(self):
        self.boot_says = "old"
        self.assertEqual(self.go()["result"], "rolled_back")
        with tarfile.open(os.path.join(self.P["state"], "backup.tar")) as tar:
            names = [n for n in tar.getnames() if n.startswith("plugin/")]
        self.assertEqual(names, ["plugin/main/main.lua", "plugin/servers/two/main.lua"])
        self.assertEqual(self.snap(), self.before)


# ----------------------------------------------------------------------------- the rehearsal
@functools.lru_cache(maxsize=None)
def branch_files(platform, version):
    """{name: bytes} of a release built from the files of this repository, as release.yml builds it, only with a
    made-up version number. The line "# test: ok" is for the pretend computer of test_selfupdate.py."""
    import make_manifest as M
    top = tempfile.mkdtemp(prefix="es-release-")
    try:
        folder = os.path.join(top, platform)

        def put(src, name):
            write(os.path.join(folder, *name.split("/")), read(src).replace(b"\r\n", b"\n"))      # as git has it on Linux
        for f in os.listdir(os.path.join(ROOT, platform)):
            if os.path.isfile(os.path.join(ROOT, platform, f)):
                put(os.path.join(ROOT, platform, f), f)
        for f in ("README.md", "LICENSE"):
            put(os.path.join(ROOT, f), f)
        for n in M.files_in(os.path.join(ROOT, "dashboard")):
            if not n.startswith("ui/"):
                put(os.path.join(ROOT, "dashboard", *n.split("/")), "dashboard/" + n)
        for name, pat, new in (("dashboard/dashboard.py", rb'(?m)^EASY_VERSION = "[0-9.]+"$', b'EASY_VERSION = "%s"\n# test: ok'),
                               ("install.sh", rb'(?m)^EASY_VERSION="[0-9.]+"$', b'EASY_VERSION="%s"')):
            p = os.path.join(folder, *name.split("/"))
            if os.path.exists(p):
                text, n = re.subn(pat, new % version.encode(), read(p))
                assert n == 1, name
                write(p, text)
        write(os.path.join(folder, *S.PLUGIN.split("/")),
              b"-- release %s\n" % version.encode() + read(os.path.join(folder, *S.PLUGIN.split("/"))))
        write(os.path.join(top, "release", "selfupdate-flags.json"), '{"auto": true}')
        write(os.path.join(folder, S.MANIFEST), json.dumps(M.build(platform, top)))
        return {n: read(os.path.join(folder, *n.split("/"))) for n in M.files_in(folder)}
    finally:
        shutil.rmtree(top, True)


def offer(platform, version):
    """GitHub with that release as the newest one."""
    body = T.make_zip(branch_files(platform, version))
    meta = T.release(platform, version, body=body)
    return T.FakeNet({S.API_URL: json.dumps(meta).encode(), meta["assets"][1]["browser_download_url"]: body})


class Accepts(unittest.TestCase):
    """What the updater of 1.27.0 looks for in a release. If one of these fails, people on 1.27.0 no longer get updates."""

    def test_the_names_it_looks_for(self):
        old = updater_127()
        for name in ("REPO", "API_URL", "DOWNLOAD_BASE", "ASSETS", "MANIFEST", "PLUGIN", "PLUGIN_DIRS", "WIN_TASK",
                     "SELFUPDATE_MARK", "LINUX_PATHS"):
            self.assertEqual(getattr(S, name), getattr(old, name), name)

    def test_it_unpacks_every_file_that_is_not_only_for_the_installer(self):
        import make_manifest as M
        old = updater_127()
        for platform in ("windows", "linux"):
            pats = old.allowlist(platform)
            for n in branch_files(platform, NEXT):
                if n != S.MANIFEST and not any(re.fullmatch(p, n) for p in M.INSTALLER_ONLY[platform]):
                    self.assertTrue(any(p.fullmatch(n) for p in pats), "%s: %s" % (platform, n))

    def test_no_admin_rights_needed(self):
        files = branch_files("windows", NEXT)
        self.assertEqual(hashlib.sha256(files["guard.ps1"]).hexdigest(), GUARD_127)
        self.assertEqual(json.loads(files[S.MANIFEST])["python"], PYTHON_127)
        lines = branch_files("linux", NEXT)["install.sh"].decode("utf-8").split("\n")
        self.assertEqual(lines.count(S.SELFUPDATE_MARK), 1)


class RehearsalWindows(T.WinTree):
    def setUp(self):
        T.WinTree.setUp(self)
        shutil.rmtree(os.path.join(self.base, "staging-" + T.NEW))
        write(os.path.join(self.es, "dashboard", "dashboard.py"), T.dash_py(V127))
        self.guard = self.path("guard.ps1")
        write(self.guard, branch_files("windows", NEXT)["guard.ps1"])

    def update(self, m, installed, version):
        """What the dashboard does (look, check, download, unpack) and then what the updater does, all with module m."""
        with mock.patch.object(m, "urlopen", offer("windows", version)):
            asset = m.check_release(m.fetch_release(), installed, "windows", now=T.NOW * 2, soak=m.SOAK)
            self.assertEqual(asset["version"], version)
            _folder, manifest = m.stage(asset, self.base, "windows")
        self.assertIsNone(m.needs_installer(manifest, guard_path=self.guard, python=PYTHON_127))
        S.write_json(os.path.join(self.base, "run.json"), {"id": "run-" + version, "from": installed, "to": version, "pid": 4242})
        w = self.w = T.World(self)
        r = m.apply_windows("run-" + version, base=self.base, start=w.start, stop=w.stop, alive=w.alive, sleep=w.sleep, clock=w.clock)
        self.assertEqual((r["result"], r["code"], r["from"], r["to"]), ("ok", "", installed, version))
        self.assertEqual((w.started, w.stopped), ([version], []))
        self.installed(version)

    def installed(self, version):
        import make_manifest as M
        got = self.snap()
        for n, data in branch_files("windows", version).items():
            if n == S.PLUGIN:
                places = [PLUG, "servers/two/" + PLUG, "servers/fresh/" + PLUG]
            elif n == S.MANIFEST:
                places = ["EasyServer/dashboard/" + n]
            elif any(re.fullmatch(p, n) for p in M.INSTALLER_ONLY["windows"]):
                self.assertNotIn("EasyServer/" + n, got)
                continue
            else:
                places = ["EasyServer/" + n]
            for p in places:
                self.assertTrue(got.get(p) == data, "%s is not the one of %s" % (p, version))

    def test_1_27_installs_this_branch_and_this_branch_installs_the_next_one(self):
        self.update(updater_127(), V127, NEXT)
        # now somebody makes a server of another game. The updater that runs is a copy of the installed one.
        other = os.path.join(self.srv, "servers", "other")
        write(os.path.join(other, PROP), "server-port=25565\n")
        write(os.path.join(other, "world", "level.dat"), b"\x0a\x00")
        left = snapshot(other)
        runner = os.path.join(self.base, "runner.py")
        shutil.copyfile(os.path.join(self.es, "dashboard", "selfupdate.py"), runner)
        self.update(updater(runner), NEXT, AFTER)
        self.assertEqual(snapshot(other), left, "not one file more in the other game's folder")
        self.assertEqual(sorted(os.listdir(other)), ["server.properties", "world"], "no empty folder either")


@unittest.skipUnless(BASH, "needs bash")
class RehearsalLinux(T.LinuxTree):
    def setUp(self):
        T.LinuxTree.setUp(self)
        write(os.path.join(self.P["es"], "dashboard", "dashboard.py"), T.dash_py(V127))
        write(os.path.join(self.P["etc"], "install.env"), "EASY_VERSION=%s\nSELF_UPDATE=1\n" % V127)

    def installer(self, cmd, timeout=60):
        """The pretend root: "installs" by copying, but the plugin is written by the new install.sh's own lines."""
        if cmd[0] != "env":
            return self.fake_run(cmd, timeout)
        self.cmds.append(list(cmd))
        staging = os.path.dirname(cmd[4])
        self.assertEqual(cmd[5:], ["--self-update"])
        sh = read(cmd[4]).decode("utf-8")
        version = re.search(r'(?m)^EASY_VERSION="([0-9.]+)"$', sh).group(1)
        es = self.P["es"]
        for n in snapshot(staging):
            if n.startswith("dashboard/") and n != S.PLUGIN:
                write(os.path.join(es, *n.split("/")), read(os.path.join(staging, *n.split("/"))))
        shutil.copyfile(os.path.join(staging, "control.py"), os.path.join(es, "control.py"))
        shutil.copyfile(os.path.join(es, "dashboard", "selfupdate.py"), os.path.join(es, "selfupdate.py"))
        rc, out, err = run_bash(
            'setpriv() { while [[ "$1" != -- ]]; do shift; done; shift; "$@"; }\nwarn() { echo "warn $*"; }\n'
            'SERVICE_USER=beammp; INSTALL_DIR="$1"; luatmp="$2"\n' + put_plugin_of(sh)
            + 'put_plugin "$INSTALL_DIR/Resources/Server/EasyServerStats"\n' + lines_of_loop(sh),
            self.P["install"], os.path.join(staging, *S.PLUGIN.split("/")))
        self.assertEqual((rc, out), (0, ""), err)
        write(os.path.join(self.P["etc"], "install.env"), "EASY_VERSION=%s\nSELF_UPDATE=1\n" % version)
        return mock.Mock(returncode=0, stdout="installing", stderr="")

    def update(self, m, version):
        self.cmds = []
        self.net = offer("linux", version)
        with mock.patch.object(m, "urlopen", self.net), mock.patch("builtins.print"):
            r = m.linux_root(version, paths=self.P, run=self.installer, euid=lambda: 0, stat=lambda p: T.RootStat,
                             script=self.path("usr", "es", "selfupdate.py"), boot=self.boot, sleep=self.sleep, clock=lambda: self.t)
        self.assertEqual((r["result"], r["code"], r["to"]), ("ok", "", version))
        for n, data in branch_files("linux", version).items():
            if n.startswith("dashboard/") and n not in (S.PLUGIN, "dashboard/lang/README.md"):
                self.assertTrue(read(os.path.join(self.P["es"], *n.split("/"))) == data, n)
        for p in (PLUG, "servers/two/" + PLUG):
            self.assertTrue(read(os.path.join(self.P["install"], *p.split("/"))) == branch_files("linux", version)[S.PLUGIN], p)
        with tarfile.open(os.path.join(self.P["state"], "backup.tar")) as tar:
            return r["from"], [n for n in tar.getnames() if n.startswith("plugin/")]

    def test_1_27_installs_this_branch_and_this_branch_installs_the_next_one(self):
        both = ["plugin/main/main.lua", "plugin/servers/two/main.lua"]
        self.assertEqual(self.update(updater_127(), NEXT), (V127, both))
        other = os.path.join(self.P["install"], "servers", "other")
        write(os.path.join(other, PROP), "server-port=25565\n")
        write(os.path.join(other, "world", "level.dat"), b"\x0a\x00")
        left = snapshot(other)
        self.assertEqual(self.update(updater(os.path.join(self.P["es"], "selfupdate.py")), AFTER), (NEXT, both))
        self.assertEqual(snapshot(other), left)
        self.assertEqual(sorted(os.listdir(other)), ["server.properties", "world"], "no empty folder either")


if __name__ == "__main__":
    unittest.main()
