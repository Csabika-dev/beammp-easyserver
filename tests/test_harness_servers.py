"""Tests for harness.make_server and harness.remove_server (M1 step R11).

They build extra servers inside the harness's own temp folder only. Every test puts everything back afterwards,
also when it fails: the list of servers, servers.json and the folders.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import json  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import harness  # noqa: E402
from harness import D  # noqa: E402

CONFIG = ('[General]\nName = "Twin"\nPort = 31777\nAuthKey = ""\nAllowGuests = true\nMaxPlayers = 8\nMaxCars = 1\n'
          'Map = "/levels/gridmap_v2/info.json"\nPrivate = true\nDescription = "test"\nLogChat = true\nDebug = false\n')


def tree(folder):
    """Every folder and file under it (relative, sorted) and the bytes of every file."""
    out = {}
    for root, dirs, files in os.walk(folder):
        for n in dirs:
            out[os.path.relpath(os.path.join(root, n), folder).replace("\\", "/") + "/"] = None
        for n in files:
            with open(os.path.join(root, n), "rb") as f:
                out[os.path.relpath(os.path.join(root, n), folder).replace("\\", "/")] = f.read()
    return out


def listed_ids():
    """The ids that servers.json lists right now."""
    with open(D.SERVERS_FILE, encoding="utf-8") as f:
        return [m["id"] for m in json.load(f)["servers"]]


class _Base(unittest.TestCase):
    def setUp(self):
        if "main" not in D.INSTANCES:
            D.load_servers()                             # run on its own: no dashboard was started
        self.before = sorted(D.INSTANCES)
        self.main_meta = dict(D.INSTANCES["main"].meta)
        self.had_dir = os.path.isdir(D.SERVERS_DIR)
        try:
            with open(D.SERVERS_FILE, "rb") as f:
                self.file_bytes = f.read()
        except OSError:
            self.file_bytes = None
        self.servers_dir = D.SERVERS_DIR
        self.addCleanup(self._put_back)

    def _put_back(self):
        for iid in sorted(D.INSTANCES):
            if iid not in self.before:
                harness.remove_server(iid)
        for iid in self.ids_made():
            harness.remove_server(iid)
        D.INSTANCES["main"].meta = self.main_meta
        if self.file_bytes is None:
            try:
                os.unlink(D.SERVERS_FILE)
            except OSError:
                pass
        else:
            with open(D.SERVERS_FILE, "wb") as f:
                f.write(self.file_bytes)
        if not self.had_dir:
            try:
                os.rmdir(self.servers_dir)
            except OSError:
                pass
        D.use_server("main")

    def ids_made(self):
        """Folders under SERVERS_DIR that did not exist before the test (the test's own ids)."""
        try:
            return [n for n in os.listdir(self.servers_dir) if D.ID_RE.fullmatch(n) and n not in self.before]
        except OSError:
            return []


class MakeServer(_Base):
    def test_returns_the_instance_and_lists_it(self):
        inst = harness.make_server("tsta")
        self.assertIs(inst, D.INSTANCES["tsta"])
        self.assertEqual(inst.id, "tsta")
        self.assertEqual(sorted(D.INSTANCES), sorted(self.before + ["tsta"]))
        self.assertEqual(inst.SERVER_DIR, os.path.join(D.SERVERS_DIR, "tsta"))
        self.assertEqual(inst.name, "Test server tsta")

    def test_folder_equals_the_fake_control_folder(self):
        harness.make_server("tstb", config=CONFIG)
        harness.fake_control("create-server", server="tstc", config=CONFIG)
        try:
            mine, theirs = tree(os.path.join(D.SERVERS_DIR, "tstb")), tree(os.path.join(D.SERVERS_DIR, "tstc"))
        finally:
            harness.fake_control("delete-server", server="tstc")
        self.assertEqual(sorted(mine), sorted(theirs))
        self.assertEqual(mine, theirs)
        for sub in ("Resources/Client/", "Resources/Client-disabled/", "Resources/Quarantine/",
                    "Resources/Server/EasyServerStats/"):
            self.assertIn(sub, mine)
        self.assertIn("ServerConfig.toml", mine)

    def test_default_settings_file_reads_back(self):
        inst = harness.make_server("tstd", port=31234, name="Drift Club")
        self.assertEqual(inst.port(), 31234)
        self.assertEqual(inst.name, "Drift Club")
        with open(os.path.join(D.SERVERS_DIR, "tstd", "ServerConfig.toml")) as f:
            text = f.read()
        self.assertIn("Port = 31234", text)
        self.assertIn('Name = "Drift Club"', text)

    def test_no_game_key_in_servers_json(self):
        harness.make_server("tste", meta={"restart": {"on": True}})
        with open(D.SERVERS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        mine = [m for m in data["servers"] if m["id"] == "tste"]
        self.assertEqual(len(mine), 1)
        self.assertNotIn("game", mine[0])
        self.assertEqual(mine[0]["name"], "Test server tste")
        self.assertEqual(mine[0]["restart"], {"on": True})
        for m in data["servers"]:
            self.assertNotIn("game", m)
        self.assertIn("main", listed_ids())

    def test_main_and_other_servers_stay(self):
        D.INSTANCES["main"].meta["zz_marker"] = 1
        harness.make_server("tstf")
        harness.make_server("tstg")
        self.assertEqual(D.INSTANCES["main"].meta.get("zz_marker"), 1)
        self.assertEqual(sorted(D.INSTANCES), sorted(self.before + ["tstf", "tstg"]))
        harness.remove_server("tstf")
        self.assertEqual(sorted(D.INSTANCES), sorted(self.before + ["tstg"]))
        self.assertEqual(D.INSTANCES["main"].meta.get("zz_marker"), 1)

    def test_default_ports_are_free_and_outside_the_beammp_range(self):
        a, b = harness.make_server("tsth"), harness.make_server("tsti")
        ports = [a.port(), b.port()]
        self.assertEqual(len(set(ports)), 2)
        for p in ports:
            self.assertFalse(30814 <= p <= 30899, p)
            self.assertNotIn(p, [i.port() for i in D.INSTANCES.values() if i not in (a, b)])

    def test_opens_no_port(self):
        boom = AssertionError("a socket was used")
        with mock.patch.object(socket.socket, "bind", side_effect=boom), \
                mock.patch.object(socket.socket, "listen", side_effect=boom), \
                mock.patch.object(socket.socket, "connect", side_effect=boom):
            harness.make_server("tstj")
            harness.remove_server("tstj")

    def test_another_game_is_refused(self):
        for game in ("minecraft", "", "BeamMP", None):
            with self.assertRaises(ValueError):
                harness.make_server("tstk", game=game)
        self.assertFalse(os.path.lexists(os.path.join(D.SERVERS_DIR, "tstk")))
        self.assertEqual(sorted(D.INSTANCES), self.before)

    def test_bad_input_is_refused_and_leaves_nothing(self):
        for iid in ("main", "", "../x", "a/b", "..", "S2", "a" * 13, "s 2", None, 5):
            with self.assertRaises(ValueError, msg=repr(iid)):
                harness.make_server(iid)
        for opts in ({"port": 80}, {"port": "31000"}, {"port": True}, {"port": 70000}, {"name": 'a"b'},
                     {"name": "a\nb"}, {"meta": {"game": "x"}}, {"meta": {"id": "x"}}):
            with self.assertRaises(ValueError, msg=repr(opts)):
                harness.make_server("tstl", **opts)
        with self.assertRaises(TypeError):
            harness.make_server("tstl", colour="red")
        self.assertFalse(os.path.lexists(os.path.join(D.SERVERS_DIR, "tstl")))
        self.assertEqual(sorted(D.INSTANCES), self.before)

    def test_a_second_make_with_the_same_id_is_refused_and_changes_nothing(self):
        first = harness.make_server("tstm", config=CONFIG)
        before = tree(os.path.join(D.SERVERS_DIR, "tstm"))
        with self.assertRaises(ValueError):
            harness.make_server("tstm", port=31999)
        self.assertIs(D.INSTANCES["tstm"], first)
        self.assertEqual(tree(os.path.join(D.SERVERS_DIR, "tstm")), before)

    def test_an_old_folder_is_not_overwritten(self):
        path = os.path.join(D.SERVERS_DIR, "tstn")
        os.makedirs(path)
        self.addCleanup(shutil.rmtree, path, True)
        with open(os.path.join(path, "mine.txt"), "w") as f:
            f.write("keep")
        with self.assertRaises(ValueError):
            harness.make_server("tstn")
        self.assertTrue(os.path.isfile(os.path.join(path, "mine.txt")))
        self.assertNotIn("tstn", D.INSTANCES)

    def test_a_failure_in_the_middle_is_rolled_back(self):
        with mock.patch.object(D, "load_servers", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                harness.make_server("tsto")
        self.assertFalse(os.path.lexists(os.path.join(D.SERVERS_DIR, "tsto")))
        self.assertEqual(sorted(D.INSTANCES), self.before)
        self.assertNotIn("tsto", listed_ids())


class RemoveServer(_Base):
    def test_removes_everything_and_leaves_the_list_as_before(self):
        harness.make_server("tstp")
        self.assertTrue(harness.remove_server("tstp"))
        self.assertEqual(sorted(D.INSTANCES), self.before)
        self.assertFalse(os.path.lexists(os.path.join(D.SERVERS_DIR, "tstp")))
        self.assertNotIn("tstp", listed_ids())
        self.assertIn("main", listed_ids())

    def test_twice_and_unknown_are_fine(self):
        harness.make_server("tstq")
        self.assertTrue(harness.remove_server("tstq"))
        self.assertFalse(harness.remove_server("tstq"))
        self.assertFalse(harness.remove_server("tstzz"))
        self.assertEqual(sorted(D.INSTANCES), self.before)

    def test_a_folder_without_an_instance_goes_too(self):
        path = os.path.join(D.SERVERS_DIR, "tstr")
        os.makedirs(os.path.join(path, "Resources"))
        with open(os.path.join(path, "x.txt"), "w") as f:
            f.write("x")
        self.assertFalse(harness.remove_server("tstr"))
        self.assertFalse(os.path.lexists(path))

    def test_a_folder_that_cannot_be_removed_is_said(self):
        harness.make_server("tstx")
        path = os.path.join(D.SERVERS_DIR, "tstx")
        with mock.patch.object(os, "unlink", side_effect=PermissionError("a file is open (made up)")):
            with self.assertRaises(PermissionError):
                harness.remove_server("tstx")
        self.assertTrue(os.path.isfile(os.path.join(path, "ServerConfig.toml")))
        self.assertEqual(sorted(D.INSTANCES), self.before)
        self.assertFalse(harness.remove_server("tstx"))      # once more, with nothing in the way: the folder goes
        self.assertFalse(os.path.lexists(path))

    def test_a_line_in_servers_json_without_an_instance_goes_too(self):
        harness.make_server("tsts")
        with D.LOCK:
            D.INSTANCES.pop("tsts")                     # the file still lists it, the dashboard does not
        self.assertIn("tsts", listed_ids())
        self.assertFalse(harness.remove_server("tsts"))
        self.assertNotIn("tsts", listed_ids())
        self.assertFalse(os.path.lexists(os.path.join(D.SERVERS_DIR, "tsts")))

    def test_main_is_refused(self):
        main_dir = D.INSTANCES["main"].SERVER_DIR
        before = tree(main_dir)
        with self.assertRaises(ValueError):
            harness.remove_server("main")
        self.assertIn("main", D.INSTANCES)
        self.assertEqual(tree(main_dir), before)

    def test_bad_ids_are_refused(self):
        for iid in ("", "..", "../x", "a/b", "a\\b", "S2", "x" * 13, "s 2", None, 5, ["s2"]):
            with self.assertRaises(ValueError, msg=repr(iid)):
                harness.remove_server(iid)
        self.assertEqual(sorted(D.INSTANCES), self.before)

    def test_the_thread_does_not_keep_the_removed_server(self):
        harness.make_server("tstt")
        D.use_server("tstt")
        self.assertEqual(D.I().id, "tstt")
        harness.remove_server("tstt")
        self.assertEqual(D.I().id, "main")

    def test_nothing_outside_the_harness_temp_folder_is_deleted(self):
        outside = tempfile.mkdtemp(prefix="es-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        victim = os.path.join(outside, "tstu")
        os.makedirs(victim)
        with open(os.path.join(victim, "precious.txt"), "w") as f:
            f.write("keep")
        with mock.patch.object(D, "SERVERS_DIR", outside):
            with self.assertRaises(ValueError):
                harness.remove_server("tstu")
            with self.assertRaises(ValueError):
                harness.make_server("tstv")
        self.assertTrue(os.path.isfile(os.path.join(victim, "precious.txt")))
        self.assertFalse(os.path.lexists(os.path.join(outside, "tstv")))
        # the temp folder itself is no servers folder either
        with mock.patch.object(D, "SERVERS_DIR", harness.TMP):
            with self.assertRaises(ValueError):
                harness.remove_server("srv")
        self.assertTrue(os.path.isdir(harness.SRV))

    def test_a_link_to_another_place_is_not_followed(self):
        outside = tempfile.mkdtemp(prefix="es-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        with open(os.path.join(outside, "precious.txt"), "w") as f:
            f.write("keep")
        os.makedirs(D.SERVERS_DIR, exist_ok=True)
        link = os.path.join(D.SERVERS_DIR, "tstw")
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this computer does not allow a link here")
        self.addCleanup(lambda: os.path.islink(link) and os.unlink(link))
        with self.assertRaises(ValueError):
            harness.remove_server("tstw")
        with self.assertRaises(ValueError):
            harness.make_server("tstw")
        self.assertTrue(os.path.isfile(os.path.join(outside, "precious.txt")))


class HarnessFile(unittest.TestCase):
    def test_the_guard_import_is_still_the_first_import(self):
        with open(harness.__file__, encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if ln.startswith(("import ", "from "))]
        self.assertTrue(lines[0].startswith("import testguard"), lines[0])


if __name__ == "__main__":
    unittest.main()
