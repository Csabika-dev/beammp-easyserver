"""Tests for the paths of a server: Instance.__init__ takes them from BeamMPAdapter.instance_attrs (M1 step R3).

The names, the values and their order must be those of 1.27.0. Old127 below is the constructor of 1.27.0, written out
by hand: it is the yardstick, so never bring it "up to date" with dashboard.py.
Extra servers are made with harness.make_server, inside the harness's own temp folder only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import ast  # noqa: E402
import contextlib  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import harness  # noqa: E402
from harness import D  # noqa: E402
from test_m1_game import BEAMMP_METAS, UNKNOWN_GAMES  # noqa: E402

EXTRA = "pat"                                            # the extra server of these tests
IDS = ("main", "s2", "abcdefghijkl", "Main", "x", "a1b2", "0", "")
ALL_METAS = BEAMMP_METAS + tuple(("game " + repr(v)[:30], {"game": v, "name": "Two"}) for v in UNKNOWN_GAMES)


class Old127:
    """What Instance.__init__ did in 1.27.0 (tag v1.27.0, dashboard.py line 326)."""

    def __init__(self, iid, meta=None):
        self.id = iid
        self.meta = meta or {}
        self.SERVER_DIR = D.SERVER_DIR if iid == "main" else os.path.join(D.SERVERS_DIR, iid)
        self.RES = os.path.join(self.SERVER_DIR, "Resources")
        self.CLIENT_DIR = os.path.join(self.RES, "Client")
        self.DISABLED_DIR = os.path.join(self.RES, "Client-disabled")
        self.QUAR_DIR = os.path.join(self.RES, "Quarantine")
        self.STATS_DIR = os.path.join(self.RES, "Server", "EasyServerStats")
        self.ALLOW_FILE = os.path.join(self.STATS_DIR, "allowlist.txt")
        self.VOTE_FILE = os.path.join(self.STATS_DIR, "mapvote.txt")
        self.EXTRAS_FILE = os.path.join(self.STATS_DIR, "extras.txt")
        self.RECORDS_FILE = os.path.join(self.STATS_DIR, "records.tsv")
        self.MOD_FILE = os.path.join(self.STATS_DIR, "moderation.txt")
        self.BANS_FILE = os.path.join(self.STATS_DIR, "bans.txt")
        self.ACTIONS_FILE = os.path.join(self.STATS_DIR, "actions.txt")
        self.VERIFIED_FILE = os.path.join(self.STATS_DIR, "verified.txt")
        self.MSG_FILE = os.path.join(self.STATS_DIR, "messages.txt")
        self.BRIDGE_FILE = os.path.join(self.STATS_DIR, "bridge.txt")
        self.MAINT_FILE = os.path.join(self.STATS_DIR, "maintenance.txt")
        self.TOOLS_FILE = os.path.join(self.STATS_DIR, "tools.txt")
        self.CONFIG = os.path.join(self.SERVER_DIR, "ServerConfig.toml")
        self.SERVER_LOG = os.path.join(self.SERVER_DIR, "Server.log")
        self.authkey_name = "BEAMMP_AUTH_KEY" if iid == "main" else "BEAMMP_AUTH_KEY_" + iid.upper()
        self.unit = "beammp-server" if iid == "main" else "beammp-server@%s" % iid
        self._server = None


def rows(obj):
    """Every attribute as (name, value), in the order in which they were set."""
    return list(vars(obj).items())


def paths(obj):
    """The attributes that come from the adapter."""
    return [(k, v) for k, v in rows(obj) if k not in ("id", "meta", "_server")]


@contextlib.contextmanager
def no_disk_no_lock():
    """Looking at the disk or taking LOCK fails the test. Other threads (a running dashboard) are let through."""
    me = threading.get_ident()

    def guarded(real, what):
        def stub(*a, **k):
            if threading.get_ident() == me:
                raise AssertionError("%s was used" % what)
            return real(*a, **k)
        return stub

    class Lock:
        def __init__(self, real):
            self.real = real
            self.acquire = guarded(real.acquire, "LOCK")
            self.release = real.release

        def __enter__(self):
            return self.acquire()

        def __exit__(self, *a):
            self.release()

    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(D, "LOCK", Lock(D.LOCK)))
        st.enter_context(mock.patch("builtins.open", guarded(open, "open")))
        for mod, names in ((os, ("open", "stat", "lstat", "listdir", "scandir", "mkdir", "makedirs")),
                           (os.path, ("exists", "isdir", "isfile", "realpath"))):
            for name in names:
                st.enter_context(mock.patch.object(mod, name, guarded(getattr(mod, name), name)))
        yield


class LikeBefore(unittest.TestCase):
    """The new constructor beside the one of 1.27.0."""

    def test_every_id_with_every_profile(self):
        for iid in IDS:
            for label, meta in ALL_METAS:
                with self.subTest(iid=iid, profile=label):
                    self.assertEqual(rows(D.Instance(iid, meta)), rows(Old127(iid, meta)))

    def test_no_profile_given(self):
        for iid in IDS:
            self.assertEqual(rows(D.Instance(iid)), rows(Old127(iid)))

    def test_the_adapter_gives_exactly_these(self):
        """22 values (the build plan says 20, its own list has 22), and never id, meta or _server."""
        for iid in IDS:
            got = D.GAMES["beammp"].instance_attrs(iid)
            self.assertEqual(list(got.items()), paths(Old127(iid)))
            self.assertEqual(len(got), 22)
            self.assertEqual({type(v) for v in got.values()}, {str})

    def test_the_profile_is_kept_itself(self):
        meta = {"name": "Two"}
        self.assertIs(D.Instance("s2", meta).meta, meta)
        self.assertIsNot(D.Instance("s2").meta, D.Instance("s2").meta)

    def test_an_id_that_is_no_text(self):
        """The same error as before, not a half made server. (load_servers never lets one through.)"""
        for iid in (None, 5, b"s2", ["s2"]):
            with self.subTest(iid=iid):
                with self.assertRaises(Exception) as old:
                    Old127(iid)
                with self.assertRaises(type(old.exception)):
                    D.Instance(iid)

    def test_written_out(self):
        """The values once more as plain text, so a fault in both constructors would be seen."""
        with mock.patch.object(D, "SERVER_DIR", "GAME"), mock.patch.object(D, "SERVERS_DIR", "MORE"):
            main, extra = D.Instance("main"), D.Instance("s2")
        for inst, top in ((main, "GAME/"), (extra, "MORE/s2/")):
            stats = top + "Resources/Server/EasyServerStats"
            for name, want in (("CLIENT_DIR", top + "Resources/Client"), ("CONFIG", top + "ServerConfig.toml"),
                               ("DISABLED_DIR", top + "Resources/Client-disabled"), ("SERVER_LOG", top + "Server.log"),
                               ("QUAR_DIR", top + "Resources/Quarantine"), ("STATS_DIR", stats),
                               ("ALLOW_FILE", stats + "/allowlist.txt"), ("ACTIONS_FILE", stats + "/actions.txt")):
                with self.subTest(iid=inst.id, name=name):
                    self.assertEqual(getattr(inst, name).replace(os.sep, "/"), want)
        self.assertEqual((main.SERVER_DIR, main.authkey_name, main.unit), ("GAME", "BEAMMP_AUTH_KEY", "beammp-server"))
        self.assertEqual((extra.authkey_name, extra.unit), ("BEAMMP_AUTH_KEY_S2", "beammp-server@s2"))

    def test_the_lua_plugin_looks_in_the_same_folder(self):
        """main.lua names its folder below the server folder: the dashboard must read and write right there."""
        lua = os.path.join(os.path.dirname(os.path.abspath(D.__file__)), "EasyServerStats", "main.lua")
        with open(lua, encoding="utf-8") as f:
            told = re.search(r'^local DIR = "([^"]+)/"', f.read(), re.M).group(1)
        for iid in ("main", "s2"):
            inst = D.Instance(iid)
            self.assertEqual(os.path.relpath(inst.STATS_DIR, inst.SERVER_DIR).replace(os.sep, "/"), told)


class WhenAndWhere(unittest.TestCase):
    """The folders are looked up at the moment a server is made: the harness and the test guard replace them."""

    def test_the_folders_are_read_when_the_server_is_made(self):
        before = {iid: D.Instance(iid) for iid in ("main", "s2")}
        kept = {iid: rows(inst) for iid, inst in before.items()}
        for n in ("one", "two"):
            with mock.patch.object(D, "SERVER_DIR", os.path.join("X", n)), \
                    mock.patch.object(D, "SERVERS_DIR", os.path.join("Y", n)):
                for iid in ("main", "s2"):
                    inst = D.Instance(iid)
                    self.assertEqual(rows(inst), rows(Old127(iid)))
                    self.assertIn(n, inst.TOOLS_FILE.split(os.sep))
                    self.assertEqual(rows(before[iid]), kept[iid])       # one that is there already keeps its paths
                    self.assertNotIn(n, before[iid].CONFIG.split(os.sep))

    def test_each_kind_of_server_has_its_own_folder(self):
        """main follows SERVER_DIR only, an extra server SERVERS_DIR only."""
        main, extra = rows(D.Instance("main")), rows(D.Instance("s2"))
        with mock.patch.object(D, "SERVER_DIR", "elsewhere"):
            self.assertEqual(rows(D.Instance("s2")), extra)
            self.assertNotEqual(rows(D.Instance("main")), main)
        with mock.patch.object(D, "SERVERS_DIR", "elsewhere"):
            self.assertEqual(rows(D.Instance("main")), main)
            self.assertNotEqual(rows(D.Instance("s2")), extra)

    def test_the_constructor_asks_the_adapter_once(self):
        asked = []

        def mine(adapter, iid):
            asked.append((adapter, iid))
            return {"CONFIG": "c", "SERVER_DIR": "d"}
        with mock.patch.object(D.BeamMPAdapter, "instance_attrs", mine):
            inst = D.Instance("s2", {"name": "Two"})
        self.assertEqual(asked, [(D.GAMES["beammp"], "s2")])
        self.assertEqual(rows(inst), [("id", "s2"), ("meta", {"name": "Two"}), ("CONFIG", "c"), ("SERVER_DIR", "d"),
                                      ("_server", None)])

    def test_an_answer_belongs_to_the_caller(self):
        game = D.GAMES["beammp"]
        want = rows(D.Instance("s2"))
        game.instance_attrs("s2").clear()
        one, two = D.Instance("s2"), D.Instance("s2")
        one.CONFIG = "changed"
        self.assertEqual(rows(two), want)
        self.assertEqual(rows(D.Instance("s2")), want)
        self.assertEqual(vars(game), {})

    def test_no_disk_and_no_lock(self):
        """A server can be made at any moment, also for a folder that is not there."""
        with no_disk_no_lock():
            made = [D.Instance(iid, meta) for iid in IDS for meta in (None, {}, {"game": "zz-newer-game"})]
        self.assertEqual(len(made), 3 * len(IDS))
        with no_disk_no_lock():
            for use in (lambda: os.path.isdir("x"), lambda: open("x"), lambda: D.LOCK.__enter__()):
                self.assertRaises(AssertionError, use)                   # the stand-ins do bite

    def test_no_server_is_made_before_the_adapters_are_there(self):
        """Instance.__init__ needs GAMES, which stands further down in dashboard.py. Until that line only
        definitions may run: nothing at the top level may make or load a server."""
        with open(D.__file__, encoding="utf-8") as f:
            body = ast.parse(f.read()).body
        names = [n.targets[0].id if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) else
                 getattr(n, "name", "") for n in body]
        first, last = names.index("Instance"), names.index("GAMES")
        self.assertLess(first, last)
        for node in body[first + 1:last]:
            with self.subTest(line=node.lineno):
                if isinstance(node, ast.Assign):                         # INSTANCES = {}
                    self.assertEqual([n for n in ast.walk(node) if isinstance(n, ast.Call)], [])
                else:
                    self.assertIsInstance(node, (ast.FunctionDef, ast.ClassDef))
                    self.assertEqual(node.decorator_list, [])


class OnDisk(unittest.TestCase):
    """The servers the dashboard really uses: made by load_servers from servers.json."""

    def setUp(self):
        if "main" not in D.INSTANCES:
            D.load_servers()                             # run on its own: no dashboard was started
        main, meta, self.before = D.INSTANCES["main"], D.INSTANCES["main"].meta, sorted(D.INSTANCES)
        had_dir = os.path.isdir(D.SERVERS_DIR)
        try:
            with open(D.SERVERS_FILE, "rb") as f:
                data = f.read()
        except OSError:
            data = None

        def put_back():
            harness.remove_server(EXTRA)
            main.meta = meta
            if data is not None:
                with open(D.SERVERS_FILE, "wb") as f:
                    f.write(data)
            elif os.path.exists(D.SERVERS_FILE):
                os.unlink(D.SERVERS_FILE)
            if not had_dir and os.path.isdir(D.SERVERS_DIR):
                os.rmdir(D.SERVERS_DIR)
            self.assertEqual(sorted(D.INSTANCES), self.before)
        self.addCleanup(put_back)

    def test_a_server_from_the_file(self):
        inst = harness.make_server(EXTRA, name="Pat", port=31555)
        self.assertEqual(paths(inst), paths(Old127(EXTRA)))
        self.assertEqual((inst.name, inst.port()), ("Pat", 31555))       # CONFIG leads to the real file
        for folder in (inst.CLIENT_DIR, inst.DISABLED_DIR, inst.QUAR_DIR, inst.STATS_DIR):
            self.assertTrue(os.path.isdir(folder), folder)

    def test_a_second_load_keeps_the_server_and_its_paths(self):
        inst = harness.make_server(EXTRA)
        want = paths(inst)
        D.set_server_meta(EXTRA, name="Renamed")
        D.load_servers()
        self.assertIs(D.INSTANCES[EXTRA], inst)
        self.assertEqual(paths(inst), want)
        self.assertEqual(inst.name, "Renamed")

    def test_the_main_server(self):
        self.assertEqual(paths(D.Instance("main")), paths(Old127("main")))
        self.assertIs(D.Instance("main").SERVER_DIR, D.SERVER_DIR)


if __name__ == "__main__":
    unittest.main()
