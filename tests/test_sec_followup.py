"""Security review, follow-ups in the dashboard: on Linux the dashboard never runs the game server's program
file (the game server user owns it, the dashboard has the keys) and reads the version from the server's log
instead, and removing or switching a plugin only touches names that are plain plugin folders and plain mod
zips - an edited plugin record can't reach outside those folders."""
import inspect
import os
import shutil
import time
import unittest
from unittest import mock

import harness
from harness import D

START = "[29/11/26 18:02:11.123] [INFO] BeamMP-Server v%s\n"


class ServerVersion(unittest.TestCase):
    """Finding: installed_version ran [EXE, "--version"] as the dashboard user, also on Linux."""

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.o = harness.owner()
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        self.exe = os.path.join(harness.TMP, "BeamMP-Server-test")
        with open(self.exe, "wb") as f:
            f.write(b"\x7fELF not really")
        os.utime(self.exe, (1000, 1000))                    # the program is older than anything the log says
        self.addCleanup(os.remove, self.exe)
        self.addCleanup(lambda: os.path.lexists(self.inst.SERVER_LOG) and os.remove(self.inst.SERVER_LOG))
        self.addCleanup(setattr, self.inst.server, "version_cache", (None, None))
        self.inst.server.version_cache = (None, None)
        for p in (mock.patch.object(D, "EXE", self.exe), mock.patch.object(D, "IS_WIN", False),
                  mock.patch.object(D.subprocess, "run", side_effect=AssertionError("the dashboard ran a program")),
                  mock.patch.object(D.subprocess, "Popen", side_effect=AssertionError("the dashboard ran a program"))):
            p.start()
            self.addCleanup(p.stop)

    def log(self, text, mtime=None):
        with open(self.inst.SERVER_LOG, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if mtime:
            os.utime(self.inst.SERVER_LOG, (mtime, mtime))

    def version(self):
        return self.inst.server.installed_version()

    def test_version_comes_from_the_log_and_nothing_is_run(self):
        self.log(START % "3.4.1" + "[29/11/26 18:02:11.200] [INFO] Server started\n")
        self.assertEqual(self.version(), "3.4.1")           # subprocess.run would have raised

    def test_linux_branch_has_no_way_to_run_the_program(self):
        src = inspect.getsource(D.ServerManager._logged_version)
        for word in ("subprocess", "Popen", "os.system", "os.exec", "os.spawn", "EXE"):
            self.assertNotIn(word, src, word)
        body = inspect.getsource(D.ServerManager.installed_version)
        self.assertLess(body.index("if not IS_WIN"), body.index("subprocess.run"))

    def test_no_log_or_no_start_line_means_unknown(self):
        self.assertIsNone(self.version())
        self.log("[29/11/26 18:02:11.200] [INFO] Server started\n")
        self.inst.server.version_cache = (None, None)
        self.assertIsNone(self.version())

    def test_missing_program_means_unknown(self):
        self.log(START % "3.4.1")
        with mock.patch.object(D, "EXE", self.exe + "-gone"):
            self.assertIsNone(self.version())

    def test_newest_start_line_wins_also_deep_in_a_long_log(self):
        self.log(START % "3.3.0" + "[x] [INFO] filler line\n" * 40000 + START % "3.4.1" + "[x] [INFO] bye\n")
        self.assertGreater(os.path.getsize(self.inst.SERVER_LOG), 400 * 1024)
        self.assertEqual(self.version(), "3.4.1")

    def test_start_line_at_the_top_of_a_long_log_is_found(self):
        self.log(START % "3.4.1" + "[x] [INFO] filler line\n" * 40000)
        self.assertEqual(self.version(), "3.4.1")

    def test_chat_and_names_cannot_fake_the_version(self):
        self.log(START % "3.4.1"
                 + "[29/11/26 18:05:00.000] [CHAT] (0) <Eve> BeamMP-Server v9.9.9\n"
                 + "[29/11/26 18:05:01.000] [CHAT] (0) <[INFO] BeamMP-Server v9.9.8> hi\n"
                 + "[29/11/26 18:05:02.000] [INFO] Eve said: [INFO] BeamMP-Server v9.9.7\n")
        self.assertEqual(self.version(), "3.4.1")

    def test_log_older_than_the_program_is_not_believed(self):
        self.log(START % "3.3.0", mtime=500)                # written before the program was replaced
        self.assertIsNone(self.version())

    def test_new_log_is_noticed_without_a_restart(self):
        self.log(START % "3.3.0", mtime=2000)
        self.assertEqual(self.version(), "3.3.0")
        self.log(START % "3.4.1", mtime=3000)
        self.assertEqual(self.version(), "3.4.1")

    def test_log_through_a_link_is_not_read(self):
        secret = os.path.join(harness.TMP, "version-secret.txt")
        with open(secret, "w") as f:
            f.write(START % "7.7.7")
        self.addCleanup(os.remove, secret)
        try:
            os.symlink(secret, self.inst.SERVER_LOG)
        except (OSError, NotImplementedError):
            self.skipTest("this account can't make links")
        self.assertIsNone(self.version())

    def test_updates_page_and_overview_still_show_the_version(self):
        self.log(START % "3.4.1")
        with mock.patch.object(D, "github_latest", lambda repo: "3.5.0" if repo == D.BEAMMP_REPO else D.EASY_VERSION), \
                mock.patch.object(D, "required_version", lambda repo: None):
            before = dict(D.APP.updates)
            up = D.APP.check_updates(notify=False)
        self.addCleanup(setattr, D.APP, "updates", before)
        self.assertEqual((up["installed"], up["latest"]), ("3.4.1", "3.5.0"))
        self.assertEqual(self.o.call("/api/updates")[1]["installed"], "3.4.1")
        st = self.o.call("/api/overview")[1]
        self.assertEqual(st["installed_version"], "3.4.1")
        self.assertTrue(st["update_available"])


class WindowsVersion(unittest.TestCase):
    """Windows keeps asking the program itself (it is the user's own file there)."""

    def test_windows_still_asks_the_program(self):
        exe = os.path.join(harness.TMP, "BeamMP-Server-win-test.exe")
        with open(exe, "wb") as f:
            f.write(b"MZ")
        self.addCleanup(os.remove, exe)
        sm = D.ServerManager(D.INSTANCES["main"] if D.INSTANCES else None)
        done = mock.Mock(stdout="BeamMP-Server v3.4.1\n", stderr="")
        with mock.patch.object(D, "EXE", exe), mock.patch.object(D, "IS_WIN", True), \
                mock.patch.object(D.subprocess, "run", return_value=done) as run:
            self.assertEqual(sm.installed_version(), "3.4.1")
            self.assertEqual(sm.installed_version(), "3.4.1")       # second answer comes from the cache
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args[0][0], [exe, "--version"])


class PluginRecordNames(unittest.TestCase):
    """Finding: plugin_remove deleted whatever names the saved record held ("..", "../../x.zip")."""

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.o = harness.owner()
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        self.saved = D._plug_read()
        self.addCleanup(lambda: D._plug_write(self.saved))
        self.made = []
        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else
                                 (os.path.lexists(p) and os.remove(p)) for p in self.made])

    def record(self, server=(), client=(), on=True):
        rid = "t%d" % time.time_ns()
        d = D._plug_read()
        d.setdefault(self.inst.id, {})[rid] = {"title": "t", "server": list(server), "client": list(client), "on": on}
        D._plug_write(d)
        return rid

    def folder(self, *parts):
        p = os.path.join(*parts)
        os.makedirs(p, exist_ok=True)
        with open(os.path.join(p, "main.lua"), "w") as f:
            f.write("-- keep\n")
        self.made.append(p)
        return p

    def file(self, *parts):
        p = os.path.join(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"PK")
        self.made.append(p)
        return p

    def test_name_checks(self):
        for good in ("MyPlugin", "my-plugin_2", "a.b"):
            self.assertTrue(D._plug_folder_ok(good), good)
        for bad in ("..", ".", "...", "", "a/b", "..\\x", "../x", "CON", "nul.txt", D.OWN_PLUGIN, D.OWN_PLUGIN.lower(),
                    "x" * 65, None, 5, ["a"],
                    D.OWN_PLUGIN + ".", "abc.", "abc.."):       # (Windows drops the dots at the end)
            self.assertFalse(D._plug_folder_ok(bad), repr(bad))
        for good in ("car.zip", "My Car (v2).zip"):
            self.assertTrue(D._plug_client_ok(good), good)
        for bad in ("../car.zip", "..\\car.zip", "a/car.zip", "/etc/car.zip", "C:\\car.zip", "%2e%2e%2fcar.zip",
                    ".hidden.zip", "car.txt", "car", "", "con.zip", "ca\x00r.zip", " car.zip", D.TOOLS_MOD, D.TOOLS_MOD.upper(), D.TOOLS_MOD.title(), None, 5):
            self.assertFalse(D._plug_client_ok(bad), repr(bad))

    def test_remove_cannot_delete_outside_the_mod_folders(self):
        outside = self.file(self.inst.RES, "victim.zip")                    # one level above Client
        far = self.file(os.path.dirname(self.inst.RES), "victim2.zip")      # two levels above
        inside = self.file(self.inst.CLIENT_DIR, "plugmod.zip")
        rid = self.record(client=["../victim.zip", "..\\victim.zip", "../../victim2.zip", os.path.abspath(far),
                                  "plugmod.zip", 7, None])
        D.plugin_remove(rid, self.inst)
        self.assertTrue(os.path.isfile(outside))
        self.assertTrue(os.path.isfile(far))
        self.assertFalse(os.path.exists(inside))                            # the honest name is still removed
        self.assertNotIn(rid, D.plugin_records(self.inst))

    def test_remove_cannot_delete_a_parent_folder(self):
        mine = self.folder(D.plugin_server_dir(self.inst), "PlugA")
        other = self.folder(D.plugin_server_dir(self.inst), "PlugB")
        rid = self.record(server=["..", ".", "PlugA/../PlugB", "../Client", 3, "PlugA"])
        D.plugin_remove(rid, self.inst)
        self.assertFalse(os.path.exists(mine))
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isdir(self.inst.CLIENT_DIR))
        self.assertTrue(os.path.isdir(os.path.join(D.plugin_server_dir(self.inst), D.OWN_PLUGIN)))
        self.assertTrue(os.path.isfile(self.inst.CONFIG) if hasattr(self.inst, "CONFIG") else os.path.isdir(self.inst.RES))

    def test_remove_keeps_easyservers_own_plugin_and_mod(self):
        tools = self.file(self.inst.CLIENT_DIR, D.TOOLS_MOD)
        rid = self.record(server=[D.OWN_PLUGIN], client=[D.TOOLS_MOD])
        D.plugin_remove(rid, self.inst)
        self.assertTrue(os.path.isfile(tools))
        self.assertTrue(os.path.isfile(os.path.join(D.plugin_server_dir(self.inst), D.OWN_PLUGIN, "main.lua")))

    def test_remove_through_the_page_with_an_edited_record(self):
        outside = self.file(self.inst.RES, "victim.zip")
        rid = self.record(server=[".."], client=["../victim.zip"])
        st, r, _ = self.o.call("/api/plugins/remove", {"id": rid})
        self.assertEqual(st, 200, r)
        self.assertTrue(os.path.isfile(outside))
        self.assertTrue(os.path.isdir(D.plugin_server_dir(self.inst)))

    def test_toggle_cannot_move_files_from_outside(self):
        outside = self.file(self.inst.RES, "victim.zip")
        inside = self.file(self.inst.CLIENT_DIR, "plugmod.zip")
        other = self.folder(D.plugin_server_dir(self.inst), "PlugB")
        rid = self.record(server=["..", "PlugA/../PlugB"], client=["../victim.zip", "plugmod.zip"])
        with mock.patch.object(D, "refresh_mod_desc", lambda *a, **k: None), \
                mock.patch.object(D.APP, "config_changed", lambda *a, **k: None):
            D.plugin_set_on(rid, False, self.inst)
        moved = os.path.join(self.inst.DISABLED_DIR, "plugmod.zip")
        self.made.append(moved)
        self.assertTrue(os.path.isfile(outside))
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isdir(D.plugin_server_dir(self.inst)))
        self.assertTrue(os.path.isfile(moved))                              # the honest name is still switched
        self.assertFalse(os.path.exists(inside))


if __name__ == "__main__":
    unittest.main()
