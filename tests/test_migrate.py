"""Import an existing BeamMP server (spec-120/import.md): the readers, the preview and the helpers (WP1),
the routes, the job and the Import thread (WP2).

The plain classes run on Linux and Windows CI. MigrateHttp talks to a running dashboard: it runs on Linux (R8);
ES_HTTP_TESTS=1 runs it on Windows too.
"""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from unittest import mock

import harness
from harness import D

KEY = "TESTKEY-1234-abcd"
CFG = ('[General]\nName = "Bob\'s Drift ^1Club"\nPort = 30814\nAuthKey = "%s"\nMaxPlayers = 12\n'
       'Map = "/levels/west_coast_usa/info.json"\nPrivate = false\nDescription = "old one"\n'
       'ResourceFolder = "Resources"\n\n[Misc]\nImScaredOfUpdates = true\nSendErrors = true\n\n'
       '[HTTP]\nHTTPServerPort = 8080\n' % KEY)


def zbytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return buf.getvalue()


def client_mod():
    return zbytes({"scripts/x/modScript.lua": "-- client", "lua/ge/extensions/x.lua": "local M = {} return M"})


def no_key(test, *things):
    for t in things:
        text = json.dumps(t, default=str)
        test.assertNotIn("TESTKEY", text)
        test.assertNotIn("1234-abcd", text)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-mig-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(D.UPLOAD_TMP, exist_ok=True)
        if "main" not in D.INSTANCES:
            D.load_servers()                         # run on its own: no dashboard was started
        # the preview asks the system about the port and (Windows) other BeamMP servers: keep that out of the tests
        for name, value in (("listening", lambda port: (False, False)), ("win_server_pids", lambda max_age=3: {}),
                            ("plugin_catalog", lambda: [])):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        D.use_server("main")

    def mkzip(self, files, links=(), encrypted=(), name=None):
        path = os.path.join(self.tmp, name or "src%d.zip" % time.time_ns())
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in files.items():
                zi = zipfile.ZipInfo(n)
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, t)
                if n in encrypted:
                    zi.flag_bits |= 0x1          # in the central directory, which is what the reader looks at
            for n in links:
                zi = zipfile.ZipInfo(n)
                zi.external_attr = 0o120777 << 16
                z.writestr(zi, "/etc/passwd")
        return path

    def mkdir(self, files):
        root = os.path.join(self.tmp, "old%d" % time.time_ns())
        for n, t in files.items():
            p = os.path.join(root, *n.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(t.encode() if isinstance(t, str) else t)
        return root

    def preview(self, files, target="new", **kw):
        with D.MigrateZip(self.mkzip(files, **kw)) as src:
            return D.migrate_preview(src, target)


class MigrateLogic(_Base):
    def test_root_found(self):
        mod = client_mod()
        for files, prefix in (({"ServerConfig.toml": CFG}, ""),
                              ({"BeamMP-Server/ServerConfig.toml": CFG, "BeamMP-Server/Resources/Client/a.zip": mod}, "BeamMP-Server/"),
                              ({"a/b/ServerConfig.toml": CFG}, "a/b/"),
                              ({"srv/ServerConfig.toml": CFG, "__MACOSX/srv/._ServerConfig.toml": "x", "srv/._x": "x",
                                "srv/.DS_Store": "x", "srv/Resources/Client/._a.zip": "x"}, "srv/"),
                              ({"srv/ServerConfig.toml": CFG, "srv/Resources/Server/P/ServerConfig.toml": "x"}, "srv/")):
            with D.MigrateZip(self.mkzip(files)) as src:
                lay = D.migrate_layout(src)
            self.assertEqual((lay["prefix"], lay["res"]), (prefix, "Resources"), files)
            self.assertEqual(lay["skipped"], [], files)
        for files, msg in (
                ({"a/b/c/ServerConfig.toml": CFG}, "No ServerConfig.toml in it. Zip the folder that holds ServerConfig.toml and Resources."),
                ({"readme.txt": "x"}, "No ServerConfig.toml in it. Zip the folder that holds ServerConfig.toml and Resources."),
                ({"a/ServerConfig.toml": CFG, "b/ServerConfig.toml": CFG}, "This file holds more than one server. Zip one server folder at a time."),
                ({"ServerConfig.toml": CFG, "easyserver-export.json": "{}"},
                 "This is an EasyServer backup. Import it under Settings → Backup / move to another computer."),
                ({"ServerConfig.toml": "x" * 200001}, "ServerConfig.toml is too large")):
            with D.MigrateZip(self.mkzip(files)) as src:
                with self.assertRaises(ValueError) as cm:
                    D.migrate_layout(src)
            self.assertEqual(str(cm.exception), msg, files)
        bad = os.path.join(self.tmp, "bad.zip")
        with open(bad, "wb") as f:
            f.write(b"not a zip at all")
        with self.assertRaises(ValueError) as cm:
            D.MigrateZip(bad)
        self.assertEqual(str(cm.exception), "That isn't a .zip file")

    def test_config_mapping(self):
        text = D._migrate_text(b"\xef\xbb\xbf" + CFG.replace("MaxPlayers = 12", "MaxPlayers = 200").replace("\n", "\r\n").encode())
        sets, dropped, ak, bad = D.migrate_config(text)
        got = {(s, k): v for s, k, v in sets}
        self.assertEqual(got, {("General", "Name"): "Bob's Drift ^1Club", ("General", "Port"): 30814,
                               ("General", "Map"): "/levels/west_coast_usa/info.json", ("General", "Private"): False,
                               ("General", "Description"): "old one", ("Misc", "ImScaredOfUpdates"): True})
        self.assertEqual((ak, bad), (True, False))
        self.assertIn({"key": "MaxPlayers", "why": "Max players must be between 1 and 100"}, dropped)
        self.assertIn({"key": "[Misc] SendErrors", "why": "EasyServer doesn't use this setting"}, dropped)
        self.assertIn({"key": "[HTTP] HTTPServerPort", "why": "EasyServer doesn't use this setting"}, dropped)
        self.assertEqual(len(dropped), 3)
        pv, priv = self.preview({"ServerConfig.toml": CFG})
        self.assertEqual((pv["name"], pv["dash_name"]), ("Bob's Drift ^1Club", "Bob's Drift Club"))
        self.assertNotIn(("General", "ResourceFolder"), [(s, k) for s, k, _ in priv["_sets"]])
        self.assertNotIn("Port", [s["key"] for s in pv["settings"]])
        self.assertIn({"key": "MaxPlayers", "value": 12}, pv["settings"])
        self.assertEqual((pv["map"], pv["map_ok"]), ("west_coast_usa", True))
        pv, _ = self.preview({"ServerConfig.toml": CFG.replace('Name = "Bob\'s Drift ^1Club"', 'Name = "  "')})
        self.assertEqual((pv["name"], pv["dash_name"]), ("Imported server", "Imported server"))
        pv, _ = self.preview({"ServerConfig.toml": CFG.replace("west_coast_usa", "my_mod_map")})
        self.assertEqual((pv["map"], pv["map_ok"]), ("my_mod_map", False))

    def test_schema_value_error_matches_validate_config(self):
        for key, value in (("MaxPlayers", 0), ("MaxPlayers", True), ("MaxCars", "3"), ("Private", 1), ("Name", ""),
                           ("Description", "x" * 501), ("IP", "nope"), ("Map", "west_coast"), ("Tags", 5)):
            sec, _k, typ, _l, _h, opt = next(e for e in D.CONFIG_SCHEMA if e[1] == key)
            mine = D.schema_value_error(typ, opt, key, value)
            text = D.toml_set('[General]\nName = "x"\n', sec, key, value)
            theirs = [i["message"] for i in D.validate_config(text, None, True)[1] if i["level"] == "error" and i["field"] == key]
            self.assertEqual([mine], theirs, key)
        self.assertEqual(D.schema_value_error("int", {"min": 1, "max": 100}, "MaxPlayers", 12), "")

    def test_authkey_never_leaves(self):
        pv, priv = self.preview({"ServerConfig.toml": CFG, "Resources/Client/a.zip": client_mod()})
        self.assertIs(pv["authkey"], True)
        self.assertIs(pv["authkey_unreadable"], False)
        job = dict(priv, job="a1b2c3d4e5f6", source="upload", state="preview", preview=pv)
        no_key(self, pv, priv, D.migrate_public(job))
        self.assertEqual(sorted(D.migrate_public(job)), ["job", "preview", "source", "state"])

    def test_authkey_unquoted_never_leaves(self):
        for line in ("AuthKey = %s" % KEY, 'AuthKey = "%s' % KEY, 'AuthKey = "%s\x0c"' % KEY):   # (review) + a control character
            cfg = '[General]\nName = "Old"\n%s\nPort = 30814\n' % line
            if '"' not in line:
                self.assertNotIn("TESTKEY", json.dumps(D.toml_parse(cfg)[2]))   # 1.23.0: not even the plain parser shows it
            pv, priv = self.preview({"ServerConfig.toml": cfg})
            no_key(self, pv, priv)
            self.assertIs(pv["authkey"], False)
            self.assertIs(pv["authkey_unreadable"], True)
            self.assertIn({"key": "AuthKey", "why": "Line 3 couldn't be read"}, pv["dropped"])
            opts = D.migrate_default_opts(pv)
            self.assertIs(opts["authkey"], False)
            self.assertIs(opts["start"], False)              # no AuthKey will be set (D10)

    def test_used_ports_include_main(self):
        D.use_server("main")
        main_port = D.INSTANCES["main"].port()
        self.assertEqual(main_port, 30814)
        self.assertNotIn(main_port, D.other_ports())        # the trap F20 describes
        self.assertIn(main_port, D.migrate_used_ports("new"))
        self.assertNotIn(main_port, D.migrate_used_ports("main"))
        with mock.patch.object(D, "listening", lambda port: (False, True)):
            self.assertIs(D.migrate_port_busy(31999, "new"), True)
        with mock.patch.object(D, "listening", lambda port: (False, False)):
            self.assertIs(D.migrate_port_busy(31999, "new"), False)
        with mock.patch.object(D, "listening", lambda port: (True, True)), \
                mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running"}):
            self.assertIs(D.migrate_port_busy(30814, "main"), False)        # the running target itself
            self.assertIs(D.migrate_port_busy(30814, "new"), True)

    def test_plugin_install_off(self):
        main = D.INSTANCES["main"]
        dests = []
        real_move = D._move_new

        def move(src, dest):
            dests.append(dest)
            return real_move(src, dest)
        path = self.mkzip({"Resources/Server/ImpOffTest/main.lua": "x", "Resources/Server/ImpOffTest/cfg/a.json": "{}",
                           "Resources/Client/impofftest.zip": client_mod()})
        plan = D.plugin_plan(path)
        off_dir, live = D.plugin_off_dir(main), D.plugin_server_dir(main)
        self.addCleanup(lambda: [shutil.rmtree(os.path.join(b, "ImpOffTest"), True) for b in (off_dir, live)])
        self.addCleanup(lambda: [D._migrate_drop(os.path.join(b, "impofftest.zip")) for b in (main.CLIENT_DIR, main.DISABLED_DIR)])
        with mock.patch.object(D, "_move_new", move), \
                mock.patch.object(D.modscan, "scan", lambda p: {"verdict": "clean", "sha256": "0" * 64, "reasons": []}), \
                mock.patch.object(D.modscan, "remember", lambda *a, **k: None), \
                mock.patch.object(D, "refresh_mod_desc", side_effect=AssertionError("nothing live changed")):
            rec = D.plugin_install(path, plan, "import-impofftest", {"name": "ImpOffTest", "version": "imported"},
                                   inst=main, off=True)
        self.addCleanup(self.drop_record, "import-impofftest")
        self.assertIs(rec["on"], False)
        self.assertIs(D.plugin_records(main)["import-impofftest"]["on"], False)
        self.assertTrue(os.path.isfile(os.path.join(off_dir, "ImpOffTest", "main.lua")))
        self.assertFalse(os.path.lexists(os.path.join(live, "ImpOffTest")))
        self.assertTrue(os.path.isfile(os.path.join(main.DISABLED_DIR, "impofftest.zip")))
        self.assertFalse(os.path.lexists(os.path.join(main.CLIENT_DIR, "impofftest.zip")))
        self.assertEqual(dests, [os.path.join(off_dir, "ImpOffTest"), os.path.join(main.DISABLED_DIR, "impofftest.zip")])
        self.assertFalse(any(d.startswith(live) for d in dests))

        # a folder of that name already waits in plugins-off: refused, nothing moved
        path2 = self.mkzip({"Resources/Server/ImpOffTest/main.lua": "other"})
        dests.clear()
        with mock.patch.object(D, "_move_new", move):
            with self.assertRaises(RuntimeError) as cm:
                D.plugin_install(path2, D.plugin_plan(path2), "import-impofftest-2", {"name": "x"}, inst=main, off=True)
        self.assertEqual(str(cm.exception), "A plugin folder named ImpOffTest already exists (turned off)")
        self.assertEqual(dests, [])
        self.assertNotIn("import-impofftest-2", D.plugin_records(main))
        with open(os.path.join(off_dir, "ImpOffTest", "main.lua")) as f:
            self.assertEqual(f.read(), "x")

        # turning it on later is the normal path
        with mock.patch.object(D, "refresh_mod_desc", lambda: None), \
                mock.patch.object(D, "APP", types.SimpleNamespace(config_changed=lambda: None)):
            D.plugin_set_on("import-impofftest", True, inst=main)
        self.assertTrue(os.path.isfile(os.path.join(live, "ImpOffTest", "main.lua")))
        self.assertFalse(os.path.lexists(os.path.join(off_dir, "ImpOffTest")))
        self.assertTrue(os.path.isfile(os.path.join(main.CLIENT_DIR, "impofftest.zip")))

    def drop_record(self, rid):
        d = D._plug_read()
        d.get("main", {}).pop(rid, None)
        D._plug_write(d)

    def test_plugin_install_default_unchanged(self):
        main = D.INSTANCES["main"]
        path = self.mkzip({"Resources/Server/ImpOnTest/main.lua": "x"})
        live = D.plugin_server_dir(main)
        self.addCleanup(shutil.rmtree, os.path.join(live, "ImpOnTest"), True)
        rec = D.plugin_install(path, D.plugin_plan(path), "import-impontest", {"name": "x"}, inst=main)
        self.addCleanup(self.drop_record, "import-impontest")
        self.assertIs(rec["on"], True)
        self.assertTrue(os.path.isfile(os.path.join(live, "ImpOnTest", "main.lua")))

    def test_plugin_rec_ids(self):
        used = {"import-race"}
        ids = []
        for f in ("Race", "race", "x" * 64, "My.Plugin", "x" * 64):
            rid = D.migrate_plugin_rec_id(f, used)
            used.add(rid)
            ids.append(rid)
            self.assertRegex(rid, D.PLUGIN_ID_RE.pattern)
            self.assertTrue(D.PLUGIN_ID_RE.fullmatch(rid), rid)
        self.assertEqual(ids[:2], ["import-race-2", "import-race-3"])
        self.assertEqual(ids[3], "import-my-plugin")
        self.assertEqual(len(set(ids)), 5)

    def test_stamp_config_edit(self):
        root = self.mkdir({"ServerConfig.toml": CFG, "Resources/Client/a.zip": client_mod()})
        with D.MigrateDir(root) as src:
            pv, priv = D.migrate_preview(src, "new")
        D.migrate_reopen(priv).close()                               # nothing changed: fine
        cfg = os.path.join(root, "ServerConfig.toml")
        st = os.stat(cfg)
        with open(cfg, "r+b") as f:                                  # same size, other text, same time
            f.write(b"[Genera1]")
        os.utime(cfg, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(os.stat(cfg).st_size, st.st_size)
        with self.assertRaises(ValueError) as cm:
            D.migrate_reopen(priv)
        self.assertEqual(str(cm.exception), "The files changed since the preview - look again.")
        # a zip: rewritten or gone
        path = self.mkzip({"ServerConfig.toml": CFG})
        with D.MigrateZip(path) as src:
            _, priv = D.migrate_preview(src, "new")
        D.migrate_reopen(priv).close()
        with open(path, "ab") as f:
            f.write(b"\0")
        with self.assertRaises(ValueError):
            D.migrate_reopen(priv)
        os.remove(path)
        with self.assertRaises(ValueError) as cm:
            D.migrate_reopen(priv)
        self.assertEqual(str(cm.exception), "The files changed since the preview - look again.")
        # a mod added to the folder changes the listing
        root = self.mkdir({"ServerConfig.toml": CFG})
        with D.MigrateDir(root) as src:
            _, priv = D.migrate_preview(src, "new")
        os.makedirs(os.path.join(root, "Resources", "Client"))
        with open(os.path.join(root, "Resources", "Client", "new.zip"), "wb") as f:
            f.write(client_mod())
        with self.assertRaises(ValueError):
            D.migrate_reopen(priv)

    def test_custom_resource_folder(self):
        mod = client_mod()
        files = {"ServerConfig.toml": CFG.replace('ResourceFolder = "Resources"', 'ResourceFolder = "MyRes"'),
                 "MyRes/Client/a.zip": mod, "Resources/Client/b.zip": mod, "MyRes/Server/P/main.lua": "x"}
        pv, priv = self.preview(files)
        self.assertEqual([m["name"] for m in pv["mods"]], ["a.zip"])
        self.assertEqual([p["folder"] for p in pv["plugins"]], ["P"])
        self.assertEqual(priv["_res"], "MyRes")
        files["ServerConfig.toml"] = CFG.replace('ResourceFolder = "Resources"', 'ResourceFolder = "../x"')
        pv, priv = self.preview(files)
        self.assertEqual([m["name"] for m in pv["mods"]], ["b.zip"])
        self.assertEqual(priv["_res"], "Resources")
        self.assertNotIn("ResourceFolder", json.dumps(pv["settings"]))

    def test_zip_safety(self):
        files = {"ServerConfig.toml": CFG, "../a.zip": "x", "/abs.zip": "x", "C:x.zip": "x",
                 "Resources/Client/a:b.zip": "x", "Resources/Client/CON.zip": "x",
                 "Resources/Client/secret.zip": "x", "Resources/Client/bomb.zip": b"\0" * (51 * 1024 ** 2),
                 "Resources/Client/good.zip": client_mod()}
        path = self.mkzip(files, links=("Resources/Client/link.zip",), encrypted=("Resources/Client/secret.zip",))
        with D.MigrateZip(path) as src:
            names = [r for r, _ in src.files()]
            why = {s["path"]: s["why"] for s in src.skipped}
            pv, priv = D.migrate_preview(src, "new")
        self.assertEqual(sorted(names), ["Resources/Client/good.zip", "ServerConfig.toml"])
        for n in ("../a.zip", "/abs.zip", "C:x.zip", "Resources/Client/a:b.zip", "Resources/Client/CON.zip",
                  "Resources/Client/link.zip"):
            self.assertEqual(why.get(n), "Unsafe file name or a link", n)
        self.assertEqual(why["Resources/Client/secret.zip"], "Password-protected")
        self.assertEqual(why["Resources/Client/bomb.zip"], "Unpacks to far more than its size (zip bomb?)")
        self.assertEqual([m["name"] for m in pv["mods"]], ["good.zip"])
        # only what is under Resources/Client or Server is reported in the preview
        self.assertEqual(sorted(s["path"] for s in pv["skipped"]),
                         sorted(["Resources/Client/a:b.zip", "Resources/Client/CON.zip", "Resources/Client/link.zip",
                                 "Resources/Client/secret.zip", "Resources/Client/bomb.zip"]))
        self.assertEqual(pv["skipped_count"], 5)
        many = os.path.join(self.tmp, "many.zip")
        with zipfile.ZipFile(many, "w") as z:
            for i in range(20000):
                z.writestr("f%d" % i, "")
        with D.MigrateZip(many) as src:
            self.assertEqual(len(src.files()), 20000)
        with zipfile.ZipFile(many, "a") as z:
            z.writestr("one-more", "")
        with self.assertRaises(ValueError) as cm:
            D.MigrateZip(many)
        self.assertEqual(str(cm.exception), "That zip has more than 20000 files - zip only the server folder.")
        # the count is also taken when the file list is read (a zip whose end record names fewer than it holds)
        with mock.patch.object(D, "_migrate_zip_too_many", lambda path: False):
            with D.MigrateZip(many) as src:
                with self.assertRaises(ValueError) as cm:
                    src.files()
        self.assertEqual(str(cm.exception), "That zip has more than 20000 files - zip only the server folder.")

    def test_zip_with_a_huge_file_list_is_refused_before_it_is_parsed(self):
        # (final pass) zipfile reads and parses a zip's whole list of files when it opens it - about 300 bytes of
        # memory for every 46 in the file. A zip of a few MB whose list holds millions of entries (all pointing at
        # one empty file) could use up the computer's memory before the 20000-file rule was looked at.
        local = struct.pack("<4s5H3L2H", b"PK\x03\x04", 20, 0, 0, 0, 0x21, 0, 0, 0, 1, 0) + b"a"
        entry = struct.pack("<4s6H3L5H2L", b"PK\x01\x02", 20, 20, 0, 0, 0, 0x21, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0) + b"a"

        def bomb(name, entries, said):
            path = os.path.join(self.tmp, name)
            cd = entry * entries
            with open(path, "wb") as f:
                f.write(local + cd + struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, said, said, len(cd), len(local), 0))
            return path
        ok = bomb("ok.zip", 3, 3)
        self.assertFalse(D._migrate_zip_too_many(ok))
        with D.MigrateZip(ok) as src:                   # (the same hand-made zip, small: zipfile reads it)
            self.assertEqual(len(src.z.infolist()), 3)
        # the end record tells the truth, or says "1 file" over a 9 MB list: refused either way, and never opened
        for path in (bomb("many.zip", 200000, 0xFFFF), bomb("liar.zip", 200000, 1)):
            self.assertLess(os.path.getsize(path), 10 * 1024 ** 2)
            self.assertTrue(D._migrate_zip_too_many(path))
            with mock.patch.object(D.zipfile, "ZipFile", side_effect=AssertionError("the list was parsed")):
                with self.assertRaises(ValueError) as cm:
                    D.MigrateZip(path)
                self.assertEqual(str(cm.exception), "That zip has more than 20000 files - zip only the server folder.")
                self.assertEqual(D.migrate_inbox_from(path), "")
        # more than 65535 files: the count is in the zip64 record, and that is the one looked at
        big = os.path.join(self.tmp, "zip64.zip")
        with zipfile.ZipFile(big, "w") as z:
            for i in range(65600):
                z.writestr("f%d" % i, "")
        self.assertTrue(D._migrate_zip_too_many(big))
        # not a zip at all, or no file: zipfile says so, as before
        junk = os.path.join(self.tmp, "junk.zip")
        with open(junk, "wb") as f:
            f.write(b"hello" * 100)
        self.assertFalse(D._migrate_zip_too_many(junk))
        self.assertFalse(D._migrate_zip_too_many(os.path.join(self.tmp, "missing.zip")))
        with self.assertRaises(ValueError) as cm:
            D.MigrateZip(junk)
        self.assertEqual(str(cm.exception), "That isn't a .zip file")

    def test_mod_names(self):
        mod = client_mod()
        long_name = "x" * 181 + ".zip"
        pv, priv = self.preview({"ServerConfig.toml": CFG, "Resources/Client/readme.txt": "x",
                                 "Resources/Client/sub/x.zip": mod, "Resources/Client/easyserver_tools.zip": mod,
                                 "Resources/Client/A.zip": mod, "Resources/Client/a.zip": mod,
                                 "Resources/Client/" + long_name: mod, "Resources/Client/my mod!.zip": mod})
        why = {s["path"]: s["why"] for s in pv["skipped"]}
        self.assertEqual(why, {"Resources/Client/readme.txt": "Not a mod at the top of Resources/Client",
                               "Resources/Client/sub/x.zip": "Not a mod at the top of Resources/Client",
                               "Resources/Client/easyserver_tools.zip": "EasyServer adds its own copy",
                               "Resources/Client/a.zip": "Same name as another mod",
                               ("Resources/Client/" + long_name)[:200]: "Unsafe file name or a link"})
        self.assertEqual([(m["name"], m["note"]) for m in pv["mods"]], [("A.zip", ""), ("my mod_.zip", "renamed to my mod_.zip")])
        self.assertEqual(pv["mods_size"], 2 * len(mod))
        self.assertEqual([n for n, _, _ in priv["_mods"]], ["A.zip", "my mod_.zip"])
        with mock.patch.object(D, "MIGRATE_MOD_MAX", len(mod) - 1):
            pv, _ = self.preview({"ServerConfig.toml": CFG, "Resources/Client/a.zip": mod})
        self.assertEqual(pv["skipped"], [{"path": "Resources/Client/a.zip", "why": "Larger than 4 GB"}])
        with mock.patch.object(D, "MIGRATE_MODS_MAX", len(mod) + 1):
            pv, _ = self.preview({"ServerConfig.toml": CFG, "Resources/Client/a.zip": mod, "Resources/Client/b.zip": mod})
        self.assertEqual(pv["skipped"], [{"path": "Resources/Client/b.zip", "why": "All mods together are larger than 40 GB"}])

    def test_plugins_listed_not_ticked(self):
        note = "It has its own admins, bans and commands."
        cat = [{"folder": "CobaltEssentials", "notes": [note]}, {"folder": "", "notes": ["no"]}]
        with mock.patch.object(D, "plugin_catalog", lambda: cat):
            pv, priv = self.preview({"ServerConfig.toml": CFG, "Resources/Server/EasyServerStats/main.lua": "x",
                                     "Resources/Server/CobaltEssentials/main.lua": "x",
                                     "Resources/Server/CobaltEssentials/lua/db.lua": "y",
                                     "Resources/Server/CobaltEssentials/cfg.json": "{}",
                                     "Resources/Server/loose.lua": "x", "Resources/Server/CON/main.lua": "x",
                                     "Resources/Server/Bad Name/main.lua": "x"})
        self.assertEqual(pv["plugins"], [
            {"folder": "CobaltEssentials", "files": 3, "lua": 2, "size": 4, "note": note, "own": False, "too_big": False},
            {"folder": "EasyServerStats", "files": 1, "lua": 1, "size": 1, "note": "EasyServer's own plugin - not imported",
             "own": True, "too_big": False}])
        self.assertIn({"path": "Resources/Server/loose.lua", "why": "Not inside a plugin folder"}, pv["skipped"])
        self.assertIn({"path": "Resources/Server/CON/main.lua", "why": "Unsafe file name or a link"}, pv["skipped"])
        self.assertIn({"path": "Resources/Server/Bad Name", "why": "Unsafe file name or a link"}, pv["skipped"])
        self.assertEqual(sorted(priv["_plugins"]), ["CobaltEssentials"])
        opts = D.migrate_default_opts(pv)
        self.assertEqual((opts["plugins"], opts["trust"]), ([], False))
        with mock.patch.object(D, "MIGRATE_PLUGIN_FILES", 2):
            pv, priv = self.preview({"ServerConfig.toml": CFG, "Resources/Server/Big/a.lua": "x",
                                     "Resources/Server/Big/b.lua": "x", "Resources/Server/Big/c.lua": "x"})
        self.assertEqual((pv["plugins"][0]["too_big"], pv["plugins"][0]["note"]),
                         (True, "Too large to import (more than 1 GB or 5000 files)"))
        self.assertEqual(priv["_plugins"], {})

    def dash_port(self, port):
        return mock.patch.object(D, "APP", types.SimpleNamespace(settings={"port": port}))

    def test_port_choice(self):
        main = D.INSTANCES["main"]
        only_main = lambda t: {} if t == "main" else {30814: main.name}           # noqa: E731
        with mock.patch.object(D, "on_mac", lambda: False), self.dash_port(30815),                 mock.patch.object(D, "migrate_used_ports", only_main):
            self.assertEqual(D.migrate_pick_port(31337, "new"), (31337, ""))
            self.assertEqual(D.migrate_pick_port(30814, "main"), (30814, ""))           # its own port
            self.assertEqual(D.migrate_pick_port(30814, "new"),
                             (30824, 'Port 30814 was changed to 30824: your server "%s" uses it' % main.name))
            self.assertEqual(D.migrate_pick_port(30815, "new"),
                             (30824, "Port 30815 was changed to 30824: it is EasyServer's dashboard port"))
            self.assertEqual(D.migrate_pick_port(80, "new"), (30824, ""))
            self.assertEqual(D.migrate_pick_port(None, "new"), (30824, ""))
            with mock.patch.object(D, "migrate_used_ports", lambda t: {30814: "a", 30824: "b"}):
                self.assertEqual(D.migrate_pick_port(None, "new")[0], 30834)
        with mock.patch.object(D, "on_mac", lambda: True), self.dash_port(30815),                 mock.patch.object(D, "migrate_used_ports", only_main):
            self.assertEqual(D.migrate_pick_port(31000, "new"),
                             (30816, "Port 31000 was changed to 30816: a Mac only passes ports 30814-30830 to EasyServer"))
            self.assertEqual(D.migrate_pick_port(30820, "new"), (30820, ""))
            with mock.patch.object(D, "migrate_used_ports", lambda t: {p: "s" for p in range(30814, 30831)}):
                with self.assertRaises(ValueError) as cm:
                    D.migrate_pick_port(30814, "new")
            self.assertEqual(str(cm.exception), "All 16 game ports this Mac passes to EasyServer are in use. Delete a server first.")
        with mock.patch.object(D, "listening", lambda port: (True, False)), mock.patch.object(D, "on_mac", lambda: False):
            pv, _ = self.preview({"ServerConfig.toml": CFG}, target="new")
        self.assertIs(pv["port_busy"], True)
        self.assertIs(D.migrate_default_opts(pv)["start"], False)
        with mock.patch.object(D, "on_mac", lambda: False):
            pv, _ = self.preview({"ServerConfig.toml": CFG}, target="new")
        self.assertEqual((pv["port_from_file"], pv["port_busy"]), (30814, False))
        self.assertIs(D.migrate_default_opts(pv)["start"], True)

    def test_name_clash(self):
        main = D.INSTANCES["main"]
        cfg, dash = D.migrate_names(main.name.upper(), "new")
        self.assertEqual((cfg, dash), (main.name.upper(), main.name.upper() + " (imported)"))
        self.assertEqual(D.migrate_names(main.name, "main")[1], main.name)        # into main: no clash with itself
        self.assertEqual(D.migrate_names("^1Red ^lBold\x01", "new"), ("^1Red ^lBold\x01", "Red Bold"))
        self.assertEqual(D.migrate_names("", "new"), ("Imported server", "Imported server"))
        self.assertEqual(D.migrate_names(None, "new"), ("Imported server", "Imported server"))
        self.assertEqual(len(D.migrate_names("y" * 80, "new")[1]), 60)
        with mock.patch.dict(D.INSTANCES, {"s9": D.Instance("s9", {"name": "z" * 60})}):
            self.assertEqual(D.migrate_names("z" * 70, "new")[1], "z" * 49 + " (imported)")

    def test_folder_rules(self):
        net = "Use a folder on this computer's own drives (like D:\\BeamMP-Server), not a network folder."
        fixed = lambda root: 3                    # noqa: E731
        for p in ("\\\\nas\\share\\srv", "\\\\?\\C:\\x", "\\\\.\\C:\\x", "//nas/share", "C:\\a:b", "C:\\x\\y:z",
                  "relative\\x", "C:relative", "C:\\x\x00y", "", "C:", 5, "C:\\" + "x" * 400):
            self.assertEqual(D.migrate_folder_ok(p, win=True, drive_type=fixed), ("", net), repr(p))
        self.assertEqual(D.migrate_folder_ok("Z:\\srv", win=True, drive_type=lambda r: 4), ("", net))   # mapped network drive
        self.assertEqual(D.migrate_folder_ok("Z:\\srv", win=True, drive_type=lambda r: 5), ("", net))   # CD drive
        dt = (lambda r: 3) if D.IS_WIN else None
        self.assertEqual(D.migrate_folder_ok(D.SERVER_DIR, win=D.IS_WIN, drive_type=dt), ("", "That is a server EasyServer already runs."))
        inside = os.path.join(D.SERVER_DIR, "Resources")
        self.assertEqual(D.migrate_folder_ok(inside, win=D.IS_WIN, drive_type=dt)[1], "That is a server EasyServer already runs.")
        good = self.mkdir({"ServerConfig.toml": CFG})
        self.assertEqual(D.migrate_folder_ok(good + os.sep, win=D.IS_WIN, drive_type=dt), (os.path.normpath(good), ""))
        empty = self.mkdir({"x.txt": "x"})
        self.assertEqual(D.migrate_folder_ok(empty, win=D.IS_WIN, drive_type=dt),
                         ("", "There's no ServerConfig.toml in that folder. Pick the folder the BeamMP server runs from."))
        self.assertEqual(D.migrate_folder_ok(os.path.join(empty, "missing"), win=D.IS_WIN, drive_type=dt)[0], "")
        os.makedirs(os.path.join(empty, "ServerConfig.toml", "d"))                      # a folder named like it
        self.assertEqual(D.migrate_folder_ok(empty, win=D.IS_WIN, drive_type=dt)[0], "")

    def test_cleanup(self):
        D.migrate_dirs()
        old = time.time() - 4 * 24 * 3600
        made = {}
        for base, name, age in ((D.MIGRATE_DIR, "aaaaaaaaaaaa.zip", old), (D.MIGRATE_DIR, "bbbbbbbbbbbb.zip", None),
                                (D.MIGRATE_DIR, "cccccccccccc.zip", None), (D.MIGRATE_DIR, "notes.txt", None),
                                (D.MIGRATE_INBOX, "import-20261201-120000.zip", None),
                                (D.MIGRATE_INBOX, "import-20261101-120000.zip", old),
                                (D.MIGRATE_INBOX, ".import-20261201-120000.part", None),
                                (D.MIGRATE_INBOX, ".import-20261101-120000.part", old),
                                (D.MIGRATE_INBOX, "x.zip", None)):
            p = os.path.join(base, name)
            with open(p, "w") as f:
                f.write("x")
            if age:
                os.utime(p, (age, age))
            made[name] = p
        for n in (".mig-live", ".mig-dead"):
            os.makedirs(os.path.join(D.UPLOAD_TMP, n, "sub"), exist_ok=True)
        target = os.path.join(self.tmp, "outside.txt")
        with open(target, "w") as f:
            f.write("keep me")
        link = os.path.join(D.MIGRATE_INBOX, "import-20261201-130000.zip")
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            link = None                          # Windows without the right to make links
        job = {"job": "cccccccccccc", "source": "upload", "state": "preview",
               "_path": made["cccccccccccc.zip"], "_tmp": [os.path.join(D.UPLOAD_TMP, ".mig-live")]}
        try:
            with mock.patch.dict(D.MIGRATE, {"job": job}):
                D.migrate_cleanup()
            left = {n for n in made if os.path.exists(made[n])}
            self.assertEqual(left, {"cccccccccccc.zip", "import-20261201-120000.zip", ".import-20261201-120000.part"})
            self.assertTrue(os.path.isdir(os.path.join(D.UPLOAD_TMP, ".mig-live")))
            self.assertFalse(os.path.exists(os.path.join(D.UPLOAD_TMP, ".mig-dead")))
            self.assertTrue(os.path.isdir(D.MIGRATE_INBOX))
            if link:
                self.assertFalse(os.path.lexists(link))
                with open(target) as f:
                    self.assertEqual(f.read(), "keep me")
            # without a job the uploaded zip goes too
            D.migrate_cleanup()
            self.assertFalse(os.path.exists(made["cccccccccccc.zip"]))
            self.assertFalse(os.path.exists(os.path.join(D.UPLOAD_TMP, ".mig-live")))
            self.assertTrue(os.path.exists(made["import-20261201-120000.zip"]))
        finally:
            for p in list(made.values()) + ([link] if link else []):
                D._migrate_drop(p)
            shutil.rmtree(os.path.join(D.UPLOAD_TMP, ".mig-live"), True)
        if not D.IS_WIN:
            self.assertEqual(os.stat(D.MIGRATE_DIR).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(D.MIGRATE_INBOX).st_mode & 0o777, 0o700)

    def test_win_pids_foreign(self):
        exe = "C:\\ES\\BeamMP-Server.exe"
        text = "\n".join([
            '101|5|100|BeamMP-Server.exe|D:\\Games\\BeamMP-Server\\BeamMP-Server.exe|"D:\\Games\\BeamMP-Server\\BeamMP-Server.exe"',
            "102|7|200|BeamMP-Server.exe|C:\\ES\\BeamMP-Server.exe|C:\\ES\\BeamMP-Server.exe --config=C:\\ES\\ServerConfig.run.s2.toml",
            "103|9|300|BeamMP-Server.exe|c:/es/beammp-server.exe|BeamMP-Server.exe",
            "104|1|1|BeamMP-Server.exe|E:\\Other\\BeamMP-Server.exe|x",
            "200|0|0|powershell.exe||powershell -File C:\\ES\\EasyServer\\start-server.ps1 -Server s3 | more",
            "garbage line", ""])
        data, launchers = D._win_pid_rows(text, exe)
        self.assertEqual(data["_other"], {"pid": 101, "path": "D:\\Games\\BeamMP-Server\\BeamMP-Server.exe"})
        self.assertEqual(data["s2"], {"pid": 102, "cpu_ns": 700, "mem": 200})
        self.assertEqual(data["main"], {"pid": 103, "cpu_ns": 900, "mem": 300})
        self.assertEqual(set(data), {"_other", "s2", "main"})
        self.assertEqual(launchers, {"s3": {200}})
        # Windows hid the path (another account, elevated): main, as before 1.20
        data, _ = D._win_pid_rows("105|1|1|BeamMP-Server.exe||BeamMP-Server.exe", exe)
        self.assertEqual(data, {"main": {"pid": 105, "cpu_ns": 100, "mem": 1}})
        self.assertFalse(D.ID_RE.fullmatch("_other"))         # can't be a server id

    def test_reparse_kinds(self):
        # (review) only a cloud folder (OneDrive Files On-Demand) is walked into; every other reparse point is a link
        st = lambda tag, attr=0x400, mode=0o040755: types.SimpleNamespace(  # noqa: E731
            st_mode=mode, st_file_attributes=attr, st_reparse_tag=tag)
        self.assertIs(D._migrate_is_link(st(0x9000601A), folder=True), False)      # OneDrive folder
        self.assertIs(D._migrate_is_link(st(0x9000001A), folder=True), False)
        for tag in (0xA0000003, 0xA000000C, 0x8000000A, 0xC0000004, 0x8000001E, 0x9000001C):
            self.assertIs(D._migrate_is_link(st(tag), folder=True), True, hex(tag))  # junction, link, DFS, HSM ...
        self.assertIs(D._migrate_is_link(types.SimpleNamespace(st_mode=0o040755, st_file_attributes=0x400), folder=True), True)
        self.assertIs(D._migrate_is_link(st(0x9000601A, mode=0o100644)), True)     # a OneDrive file: never opened
        self.assertIs(D._migrate_is_link(st(0, attr=0x10), folder=True), False)    # a plain folder
        self.assertIs(D._migrate_is_link(st(0, attr=0, mode=0o120777)), True)      # a POSIX link

    def test_into_existing_keeps_its_port(self):
        # (review) the old file's port can't be used: an existing target keeps its own port instead of moving
        s9 = D.Instance("s9", {"name": "nine"})
        s9.port = lambda: 30894
        with mock.patch.dict(D.INSTANCES, {"s9": s9}), mock.patch.object(D, "on_mac", lambda: False), \
                self.dash_port(30815):
            self.assertEqual(D.migrate_pick_port(None, "s9"), (30894, ""))
            port, note = D.migrate_pick_port(30814, "s9")                            # main has it
            self.assertEqual(port, 30894)
            self.assertTrue(note.startswith("Port 30814 was changed to 30894: "), note)
            self.assertEqual(D.migrate_pick_port(None, "new")[0], 30824)           # a new server: the first free one
        with mock.patch.dict(D.INSTANCES, {"s9": s9}), mock.patch.object(D, "on_mac", lambda: True), \
                self.dash_port(30815):
            self.assertEqual(D.migrate_pick_port(None, "s9")[0], 30816)            # outside what a Mac passes on

    def test_plugin_install_off_client_clash(self):
        # (review) off=True: a client mod of that name already in Client-disabled is refused, nothing moved
        main = D.INSTANCES["main"]
        os.makedirs(main.DISABLED_DIR, exist_ok=True)
        parked = os.path.join(main.DISABLED_DIR, "impclash.zip")
        with open(parked, "wb") as f:
            f.write(b"mine")
        self.addCleanup(D._migrate_drop, parked)
        path = self.mkzip({"Resources/Server/ImpClash/main.lua": "x", "Resources/Client/impclash.zip": client_mod()})
        self.addCleanup(lambda: [shutil.rmtree(os.path.join(b, "ImpClash"), True)
                                 for b in (D.plugin_off_dir(main), D.plugin_server_dir(main))])
        with mock.patch.object(D.modscan, "scan", lambda p: {"verdict": "clean", "sha256": "0" * 64, "reasons": []}):
            with self.assertRaises(RuntimeError) as cm:
                D.plugin_install(path, D.plugin_plan(path), "import-impclash", {"name": "x"}, inst=main, off=True)
        self.assertEqual(str(cm.exception), "A mod named impclash.zip already exists (Mods page).")
        self.assertFalse(os.path.lexists(os.path.join(D.plugin_off_dir(main), "ImpClash")))
        self.assertNotIn("import-impclash", D.plugin_records(main))
        with open(parked, "rb") as f:
            self.assertEqual(f.read(), b"mine")

    def test_required_role(self):
        # WP2: the routes, their role entries and their activity labels arrive together (R6); all owner only
        for method, path in (("GET", "/api/migrate"), ("HEAD", "/api/migrate"), ("POST", "/api/migrate"),
                             ("PUT", "/api/migrate/upload")):
            self.assertEqual(D.required_role(method, path), "owner", (method, path))
            self.assertEqual(D.perm_group(method, path), "owner", (method, path))
            name = D.api_handler_name("GET" if method == "HEAD" else method, path)
            self.assertEqual(name, "%s_%s" % (("get" if method == "HEAD" else method.lower()), path[5:].replace("/", "_")))
            self.assertTrue(callable(getattr(D.Handler, name, None)), name)
        self.assertEqual(D.required_role("GET", "/api/overview"), "viewer")          # nothing else became owner-only
        self.assertEqual(D.describe_action("/api/migrate", {"action": "folder", "path": "D:\\Secret\\srv"}), "Server import: folder")
        self.assertEqual(D.describe_action("/api/migrate/upload", {}), "Uploaded a server to import")
        self.assertNotIn("path", D.SAFE_FIELDS)                                      # a folder path is never logged
        u = {"name": "x", "role": "admin"}
        with mock.patch.object(D, "user_role_for", lambda u, s: "admin"):
            for method, path in (("GET", "/api/migrate"), ("POST", "/api/migrate"), ("PUT", "/api/migrate/upload")):
                self.assertEqual(D.team_allows(u, "main", method, path, roles=[]), (False, "Only the owner can do that."))

    def test_build_text(self):
        sets, _, _, _ = D.migrate_config(CFG)
        with open(D.INSTANCES["main"].CONFIG, encoding="utf-8") as f:
            base = f.read()
        text = D.migrate_build_text(base, sets, 30824, "Bob ^2x")
        self.assertNotIn("TESTKEY", text)
        g = D.toml_parse(text)[0]
        self.assertEqual((g["General"]["Name"], g["General"]["Port"], g["General"]["AuthKey"], g["General"]["ResourceFolder"],
                          g["General"]["MaxPlayers"], g["Misc"]["ImScaredOfUpdates"]),
                         ("Bob ^2x", 30824, "", "Resources", 12, True))
        with self.assertRaises(RuntimeError) as cm:
            D.migrate_build_text(base, [("General", "MaxPlayers", 500)], 30824, "x")
        self.assertEqual(str(cm.exception), "Max players must be between 1 and 100")
        with self.assertRaises(RuntimeError) as cm:
            D.migrate_build_text(base + "# " + "x" * 60000 + "\n", sets, 30824, "x")
        self.assertEqual(str(cm.exception), "ServerConfig.toml is too large")
        with self.assertRaises(RuntimeError) as cm:          # a broken key line in the base: no value in the message
            D.migrate_build_text(base.replace('AuthKey = ""', 'AuthKey = ""\nAuthKey = TESTKEY-1234-abcd-zz'), [], 30824, "x")
        self.assertNotIn("TESTKEY", str(cm.exception))
        self.assertRegex(str(cm.exception), r"^Line \d+ couldn't be read$")

    def test_default_target(self):
        tmp_main = D.Instance("main", {})
        tmp_main.CLIENT_DIR = os.path.join(self.tmp, "c")
        tmp_main.DISABLED_DIR = os.path.join(self.tmp, "d")
        os.makedirs(tmp_main.CLIENT_DIR)
        os.makedirs(tmp_main.DISABLED_DIR)
        with mock.patch.dict(D.INSTANCES, {"main": tmp_main}), mock.patch.object(D, "plugin_records", lambda inst=None: {}):
            open(os.path.join(tmp_main.CLIENT_DIR, "easyserver_tools.zip"), "w").close()
            self.assertIs(D.migrate_main_unused(), True)
            open(os.path.join(tmp_main.DISABLED_DIR, "old.zip"), "w").close()
            self.assertIs(D.migrate_main_unused(), False)
        with mock.patch.object(D, "migrate_main_unused", lambda: True):
            pv, _ = self.preview({"ServerConfig.toml": CFG}, target=None)
            self.assertEqual((pv["target"], pv["target_default"]), ("main", "main"))
        with mock.patch.object(D, "migrate_main_unused", lambda: False):
            pv, _ = self.preview({"ServerConfig.toml": CFG}, target=None)
            self.assertEqual((pv["target"], pv["target_default"], pv["can_new"]), ("new", "new", True))
            with mock.patch.dict(D.INSTANCES, {"x%d" % n: D.Instance("x%d" % n, {}) for n in range(20)}):
                pv, _ = self.preview({"ServerConfig.toml": CFG}, target=None)
                self.assertEqual((pv["target"], pv["can_new"]), ("main", False))
                with self.assertRaises(ValueError) as cm:
                    self.preview({"ServerConfig.toml": CFG}, target="new")
                self.assertEqual(str(cm.exception), "You already have 20 servers - that's the limit.")
        with self.assertRaises(ValueError):
            self.preview({"ServerConfig.toml": CFG}, target="zz9")

    def test_into_existing_server(self):
        main = D.INSTANCES["main"]
        mod = client_mod()
        name = "mig-dup-%d.zip" % time.time_ns()
        p = os.path.join(main.CLIENT_DIR, name)
        os.makedirs(main.CLIENT_DIR, exist_ok=True)
        with open(p, "wb") as f:
            f.write(mod)
        self.addCleanup(D._migrate_drop, p)
        with mock.patch.object(D.Instance, "has_authkey", lambda self: True):
            pv, _ = self.preview({"ServerConfig.toml": CFG, "Resources/Client/" + name.upper(): mod,
                                  "Resources/Client/fresh.zip": mod}, target="main")
        self.assertEqual({m["name"]: m["dup"] for m in pv["mods"]}, {name.upper(): True, "fresh.zip": False})
        self.assertIs(pv["authkey_replaces"], True)
        opts = D.migrate_default_opts(pv)
        self.assertIs(opts["authkey"], False)                 # D13: don't replace a key by default
        self.assertIs(opts["start"], True)                    # the server keeps its own key
        self.assertEqual(pv["port"], 30814)
        self.assertGreater(pv["space_free"], 0)
        self.assertEqual(pv["space_needed"], pv["mods_size"] + D.UPLOAD_SPARE)


DIR_FILES = {"ServerConfig.toml": CFG, "Resources/Client/a.zip": None, "Resources/Server/P/main.lua": "x",
             "Resources/Server/P/data/db.json": "{}", "Resources/Server/EasyServerStats/main.lua": "x",
             "Resources/Server/loose.lua": "x", "Resources/Client/readme.txt": "x", "Server.log": "old log",
             "BeamMP-Server.exe": "MZ"}


def dir_files():
    mod = client_mod()
    return {k: (mod if v is None else v) for k, v in DIR_FILES.items()}


class DirSource(_Base):
    """A folder read in place (how Windows imports a folder); the same code runs on Linux here."""

    def files(self):
        return dir_files()

    def compare(self, root, zfiles):
        with D.MigrateDir(root) as src:
            a, pa = D.migrate_preview(src, "new")
        b, pb = self.preview(zfiles)
        for x in (a, b):
            x.pop("space_free")
        self.assertEqual(a, b)
        self.assertEqual((pa["_sets"], pa["_mods"], pa["_plugins"]), (pb["_sets"], pb["_mods"], pb["_plugins"]))
        return a, pa

    def test_same_preview_as_its_zip(self):
        files = self.files()
        root = self.mkdir(files)
        pv, priv = self.compare(root, files)
        self.assertEqual([m["name"] for m in pv["mods"]], ["a.zip"])
        self.assertEqual(priv["_kind"], "dir")
        with D.MigrateDir(root) as src:
            self.assertNotIn("Server.log", [r for r, _ in src.files()])       # only the parts an import needs
            out = os.path.join(self.tmp, "copy.zip")
            self.assertEqual(src.copy("Resources/Client/a.zip", out, 10 ** 6), len(files["Resources/Client/a.zip"]))
            with self.assertRaises(FileExistsError):
                src.copy("Resources/Client/a.zip", out, 10 ** 6)                 # never written through
            self.assertEqual(os.path.getsize(out), len(files["Resources/Client/a.zip"]))   # and not deleted either
            with self.assertRaises(ValueError):
                src.copy("Resources/Server/P/main.lua", os.path.join(self.tmp, "c2"), 0)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "c2")))
        with D.MigrateZip(self.mkzip(files)) as src:
            out = os.path.join(self.tmp, "copy2.zip")
            self.assertEqual(src.copy("Resources/Client/a.zip", out, 10 ** 6), len(files["Resources/Client/a.zip"]))
            with self.assertRaises(FileExistsError):
                src.copy("Resources/Client/a.zip", out, 10 ** 6)
            self.assertTrue(os.path.isfile(out))
            with self.assertRaises(ValueError):
                src.copy("Resources/Client/a.zip", os.path.join(self.tmp, "c3"), 10)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "c3")))

    def test_changed_file_is_refused(self):
        root = self.mkdir(self.files())
        with D.MigrateDir(root) as src:
            src.files()
            real = os.lstat

            def other(p, *a, **k):
                st = real(p, *a, **k)
                if p.endswith("main.lua"):
                    return os.stat_result((st.st_mode, st.st_ino + 1) + tuple(st)[2:])
                return st
            with mock.patch.object(D.os, "lstat", other):
                with self.assertRaises(ValueError) as cm:
                    src.read("Resources/Server/P/main.lua", 1000)
            self.assertEqual(str(cm.exception), "The file changed while it was read")

    def test_reparse_file_never_opened(self):
        # (review) a file that is a reparse point (a link to \\host\share, a OneDrive file) is refused before any open
        root = self.mkdir(self.files())
        real = os.lstat

        def lstat(p, *a, **k):
            st = real(p, *a, **k)
            if str(p).endswith("main.lua"):
                return types.SimpleNamespace(st_mode=st.st_mode, st_file_attributes=0x400, st_reparse_tag=0xA000000C,
                                             st_dev=st.st_dev, st_ino=st.st_ino, st_size=st.st_size)
            return st
        opened = []
        real_open = os.open
        with D.MigrateDir(root) as src, mock.patch.object(D.os, "lstat", lstat), \
                mock.patch.object(D.os, "open", lambda p, *a, **k: opened.append(p) or real_open(p, *a, **k)):
            with self.assertRaises(ValueError) as cm:
                src.read("Resources/Server/P/main.lua", 1000)
        self.assertEqual(str(cm.exception), "A link or a OneDrive file that isn't downloaded")
        self.assertEqual(opened, [])

    def test_reopen_checks_the_folder_again(self):
        # (review) Import re-checks the folder path: a folder on the way that became a link is refused
        root = self.mkdir(self.files())
        with D.MigrateDir(root) as src:
            _, priv = D.migrate_preview(src, "new")
        D.migrate_reopen(priv).close()
        net = "Use a folder on this computer's own drives (like D:\\BeamMP-Server), not a network folder."
        with mock.patch.object(D, "migrate_folder_ok", lambda p: ("", net)), \
                mock.patch.object(D, "MigrateDir", side_effect=AssertionError("opened")):
            with self.assertRaises(ValueError) as cm:
                D.migrate_reopen(priv)
        self.assertEqual(str(cm.exception), "The files changed since the preview - look again.")
        if not D.IS_WIN:                                     # the real thing: the folder swapped for a link
            moved = root + "-real"
            os.rename(root, moved)
            os.symlink(moved, root)
            with self.assertRaises(ValueError):
                D.migrate_reopen(priv)

    @unittest.skipIf(D.IS_WIN, "links need extra rights on Windows (the junction test is in MigrateWindowsFolder)")
    def test_links_are_not_followed(self):
        files = self.files()
        root = self.mkdir(files)
        outside = self.mkdir({"secret/main.lua": "secret", "secret.zip": client_mod()})
        os.symlink(os.path.join(outside, "secret.zip"), os.path.join(root, "Resources", "Client", "link.zip"))
        os.symlink(os.path.join(outside, "secret"), os.path.join(root, "Resources", "Server", "Linked"))
        os.mkfifo(os.path.join(root, "Resources", "Server", "P", "fifo"))
        with D.MigrateDir(root) as src:
            pv, priv = D.migrate_preview(src, "new")
            with self.assertRaises(ValueError):
                src.read("Resources/Client/link.zip", 10 ** 6)
        self.assertEqual([m["name"] for m in pv["mods"]], ["a.zip"])
        self.assertEqual([p["folder"] for p in pv["plugins"]], ["EasyServerStats", "P"])
        why = {s["path"]: s["why"] for s in pv["skipped"]}
        self.assertEqual(why["Resources/Client/link.zip"], "A link or a OneDrive file that isn't downloaded")
        self.assertEqual(why["Resources/Server/Linked"], "A link or a OneDrive file that isn't downloaded")
        self.assertNotIn("Resources/Server/P/fifo", [r for r, _ in priv["_plugins"]["P"]])
        # the config itself a link: refused before it is opened
        os.remove(os.path.join(root, "ServerConfig.toml"))
        os.symlink(os.path.join(outside, "secret", "main.lua"), os.path.join(root, "ServerConfig.toml"))
        self.assertEqual(D.migrate_folder_ok(root, win=False)[0], "")
        with D.MigrateDir(root) as src:
            with self.assertRaises(ValueError):
                D.migrate_layout(src)
        # a folder on the way to it that is a link
        hop = os.path.join(self.tmp, "hop")
        os.symlink(outside, hop)
        self.assertEqual(D.migrate_folder_ok(os.path.join(hop, "secret"), win=False)[1],
                         "Use a folder on this computer's own drives (like D:\\BeamMP-Server), not a network folder.")


@unittest.skipUnless(D.IS_WIN, "Windows only")
class MigrateWindowsFolder(_Base):
    def test_junction_skipped_and_same_preview(self):
        files = dir_files()
        root = self.mkdir(files)
        outside = self.mkdir({"secret/main.lua": "secret", "Client/x.zip": client_mod()})
        r = subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(root, "Resources", "Server", "Linked"),
                            os.path.join(outside, "secret")], capture_output=True)
        self.assertEqual(r.returncode, 0, r)
        with D.MigrateDir(root) as src:
            pv, priv = D.migrate_preview(src, "new")
        self.assertEqual([p["folder"] for p in pv["plugins"]], ["EasyServerStats", "P"])
        self.assertIn({"path": "Resources/Server/Linked", "why": "A link or a OneDrive file that isn't downloaded"}, pv["skipped"])
        # the same preview as a zip of the folder without the junction
        b, _ = self.preview(files)
        b["skipped"] = b["skipped"] + [{"path": "Resources/Server/Linked", "why": "A link or a OneDrive file that isn't downloaded"}]
        b["skipped"].sort(key=lambda s: s["path"])
        pv["skipped"].sort(key=lambda s: s["path"])
        b["skipped_count"] += 1
        for x in (pv, b):
            x.pop("space_free")
        self.assertEqual(pv, b)
        # the junction as the server folder, and as a folder on the way to it
        hop = os.path.join(self.tmp, "hop")
        subprocess.run(["cmd", "/c", "mklink", "/J", hop, root], capture_output=True, check=True)
        net = "Use a folder on this computer's own drives (like D:\\BeamMP-Server), not a network folder."
        self.assertEqual(D.migrate_folder_ok(hop), ("", net))
        self.assertEqual(D.migrate_folder_ok(os.path.join(hop, "Resources")), ("", net))
        self.assertEqual(D.migrate_folder_ok(root), (os.path.normpath(root), ""))
        os.rmdir(hop)
        os.rmdir(os.path.join(root, "Resources", "Server", "Linked"))
        # (review) between preview and Import the server folder is swapped for a junction: refused
        with D.MigrateDir(root) as src:
            _, priv = D.migrate_preview(src, "new")
        moved = root + "-real"
        os.rename(root, moved)
        subprocess.run(["cmd", "/c", "mklink", "/J", root, moved], capture_output=True, check=True)
        try:
            with self.assertRaises(ValueError) as cm:
                D.migrate_reopen(priv)
            self.assertEqual(str(cm.exception), "The files changed since the preview - look again.")
        finally:
            os.rmdir(root)

    def test_real_drive_type(self):
        self.assertEqual(D._win_drive_type(os.environ.get("SystemDrive", "C:") + "\\"), 3)


class MigrateJobLogic(_Base):
    """WP2 helpers without HTTP: finding servers, the inbox rules, the owner's choices."""

    def test_find(self):
        mod = client_mod()
        home = self.mkdir({"Desktop/BeamMP-Server/ServerConfig.toml": CFG, "Desktop/BeamMP-Server/BeamMP-Server.exe": "MZ",
                           "Desktop/BeamMP-Server/Resources/Client/a.zip": mod,
                           "Documents/games/srv2/ServerConfig.toml": '[General]\nName = "^2Two"\nPort = 31000\n',
                           "Documents/games/srv2/Resources/Server/P/main.lua": "x",
                           "Documents/a/b/c/deep/ServerConfig.toml": CFG, "Documents/a/b/c/deep/BeamMP-Server.exe": "MZ",
                           "Downloads/lonely/ServerConfig.toml": CFG,
                           "Downloads/Windows/srv/ServerConfig.toml": CFG, "Downloads/Windows/srv/BeamMP-Server.exe": "MZ"})
        roots = [(os.path.join(home, d), 3) for d in ("Desktop", "Documents", "Downloads", "missing")]
        found = D.migrate_find(roots)
        self.assertEqual(sorted((os.path.basename(f["path"]), f["name"], f["port"]) for f in found),
                         [("BeamMP-Server", "Bob's Drift Club", 30814), ("srv2", "Two", 31000)])
        no_key(self, found)
        self.assertEqual(D.migrate_find(roots, max_dirs=1), [])                 # only the first root was looked at
        self.assertEqual(len(D.migrate_find(roots, max_dirs=2)), 1)
        self.assertEqual(D.migrate_find(roots, limit_s=-1), [])
        # EasyServer's own folder is never offered
        own = [(os.path.dirname(D.SERVER_DIR), 2)]
        self.assertNotIn(os.path.normcase(D.SERVER_DIR), [os.path.normcase(f["path"]) for f in D.migrate_find(own)])
        if not D.IS_WIN:
            os.symlink(os.path.join(home, "Desktop"), os.path.join(home, "Downloads", "link"))
            self.assertEqual(len(D.migrate_find([(os.path.join(home, "Downloads"), 3)])), 0)

    def test_inbox_rules(self):
        D.migrate_dirs()
        good = os.path.join(D.MIGRATE_INBOX, "import-20261201-120000.zip")
        with zipfile.ZipFile(good, "w") as z:
            z.writestr("ServerConfig.toml", CFG)
            z.comment = b"from: /home/bob/beammp\x1b[31m"
        self.addCleanup(D._migrate_drop, good)
        self.assertEqual(D.migrate_inbox_path("import-20261201-120000.zip"), good)
        for bad in ("x.zip", "../import-20261201-120000.zip", "import-20261201-120000.zip/", None, 5,
                    "import-20261201-999999.zip"):
            self.assertIsNone(D.migrate_inbox_path(bad), bad)
        self.assertEqual(D.migrate_inbox_from(good), "/home/bob/beammp[31m")
        self.assertEqual([x["file"] for x in D.migrate_inbox()], ["import-20261201-120000.zip"])
        if not D.IS_WIN:
            link = os.path.join(D.MIGRATE_INBOX, "import-20261201-130000.zip")
            os.symlink(good, link)
            self.addCleanup(D._migrate_drop, link)
            self.assertIsNone(D.migrate_inbox_path("import-20261201-130000.zip"))
            self.assertEqual([x["file"] for x in D.migrate_inbox()], ["import-20261201-120000.zip"])

    def job(self, files=None, target="new"):
        with D.MigrateZip(self.mkzip(files or {"ServerConfig.toml": CFG, "Resources/Server/Race/main.lua": "x"})) as src:
            pv, priv = D.migrate_preview(src, target)
        return dict(priv, preview=pv)

    def test_check_opts(self):
        job = self.job()
        job_main = self.job(target="main")
        with mock.patch.object(D, "APP", types.SimpleNamespace(settings={"port": 30815})), \
                mock.patch.object(D, "on_mac", lambda: False):
            ok = D.migrate_check_opts(job, {"target": "new", "name": "  My   server ", "port": "30834"})
            self.assertEqual(ok, {"target": "new", "name": "My server", "port": 30834, "settings": True, "authkey": False,
                                  "mods": True, "plugins": [], "trust": False, "start": False})
            self.assertEqual(D.migrate_check_opts(job, {"target": "new", "name": "", "port": 30834})["name"], "Bob's Drift Club")
            self.assertIs(D.migrate_check_opts(job, {"target": "new", "port": 30834, "authkey": True})["authkey"], True)
            self.assertEqual(D.migrate_check_opts(job, {"target": "new", "port": 30834, "plugins": ["Race", "Race"],
                                                        "trust": True})["plugins"], ["Race"])
            for body, msg in (({"target": "zz", "port": 30834}, "That server doesn't exist any more"),
                              ({"target": "new", "port": "x"}, "Pick a port between 1024 and 65535"),
                              ({"target": "new", "port": True}, "Pick a port between 1024 and 65535"),
                              ({"target": "new", "port": 80}, "Pick a port between 1024 and 65535"),
                              ({"target": "new", "port": 30815}, "Port 30815 is already used - every server needs its own port"),
                              ({"target": "new", "port": 30814}, "Port 30814 is already used - every server needs its own port"),
                              ({"target": "new", "port": 30834, "plugins": ["Race"]}, "Tick that you trust the plugins' authors first"),
                              ({"target": "new", "port": 30834, "plugins": ["Race"], "trust": "yes"},
                               "Tick that you trust the plugins' authors first"),
                              ({"target": "new", "port": 30834, "plugins": ["EasyServerStats"], "trust": True}, "Unknown plugin folder"),
                              ({"target": "new", "port": 30834, "plugins": "Race", "trust": True}, "Unknown plugin folder"),
                              ({"target": "new", "port": 30834, "plugins": [["Race"]], "trust": True}, "Unknown plugin folder")):
                with self.assertRaises(ValueError) as cm:
                    D.migrate_check_opts(job, body)
                self.assertEqual(str(cm.exception), msg, body)
            # into main: its own port is fine
            self.assertEqual(D.migrate_check_opts(job_main, {"target": "main", "port": 30814})["port"], 30814)
            # (review) a preview made for another target is refused: "replaces the AuthKey" and the mods already
            # there were shown for that one (D13)
            with self.assertRaises(ValueError) as cm:
                D.migrate_check_opts(job, {"target": "main", "port": 30814, "authkey": True})
            self.assertEqual(str(cm.exception), "The preview was made for another server - look at it again.")
        with mock.patch.object(D, "APP", types.SimpleNamespace(settings={"port": 30815})), \
                mock.patch.object(D, "on_mac", lambda: True):
            with self.assertRaises(ValueError) as cm:
                D.migrate_check_opts(job, {"target": "new", "port": 31000})
            self.assertEqual(str(cm.exception), "A Mac only passes ports 30814-30830 to EasyServer - pick one of those (not 30815).")
        with mock.patch.object(D, "CONTAINER", "docker"), mock.patch.object(D, "APP", types.SimpleNamespace(settings={})):
            with self.assertRaises(ValueError):
                D.migrate_check_opts(job, {"target": "new", "port": 30834})
            with self.assertRaises(ValueError) as cm:
                D.migrate_check_opts(job_main, {"target": "main", "port": 30834})
            self.assertEqual(str(cm.exception), "The port is set by your hosting panel.")

    def test_cleanup_spares_work_in_progress(self):
        # an upload still being written, and the temp folder of a job that is working, are never taken
        D.migrate_dirs()
        up = os.path.join(D.MIGRATE_DIR, "dddddddddddd.zip")
        with open(up, "wb") as f:
            f.write(b"half")
        self.addCleanup(D._migrate_drop, up)
        tmp = os.path.join(D.UPLOAD_TMP, ".mig-working")
        os.makedirs(tmp, exist_ok=True)
        self.addCleanup(shutil.rmtree, tmp, True)
        job = {"job": "eeeeeeeeeeee", "source": "upload", "state": "checking", "_path": "", "_tmp": [tmp]}
        with mock.patch.dict(D.MIGRATE, {"job": job}), mock.patch.object(D, "MIGRATE_UPLOADS", {"dddddddddddd.zip"}):
            D.migrate_cleanup()
            self.assertTrue(os.path.exists(up))
            self.assertTrue(os.path.isdir(tmp))
        with mock.patch.dict(D.MIGRATE, {"job": None}):
            D.migrate_cleanup()
        self.assertFalse(os.path.exists(up))
        self.assertFalse(os.path.exists(tmp))

    def test_job_replaced_and_busy(self):
        old = {"job": "aaaaaaaaaaaa", "source": "upload", "state": "preview", "_path": os.path.join(D.MIGRATE_DIR, "aaaaaaaaaaaa.zip"),
               "_tmp": []}
        D.migrate_dirs()
        with open(old["_path"], "wb") as f:
            f.write(b"x")
        self.addCleanup(D._migrate_drop, old["_path"])
        with mock.patch.dict(D.MIGRATE, {"job": old}):
            with D.MigrateZip(self.mkzip({"ServerConfig.toml": CFG})) as src:
                job = D.migrate_new_job("upload", "b.zip", src, "owner")
            self.assertIs(D.MIGRATE["job"], job)
            self.assertFalse(os.path.exists(old["_path"]))               # the replaced upload is gone
            no_key(self, D.migrate_job_public())
            self.assertEqual(D.migrate_job_public()["defaults"]["plugins"], [])
            job["state"] = "checking"
            with D.MigrateZip(self.mkzip({"ServerConfig.toml": CFG})) as src:
                with self.assertRaises(D.MigrateBusy):
                    D.migrate_new_job("upload", "c.zip", src, "owner")
            self.assertIs(D.MIGRATE["job"], job)
            with self.assertRaises(D.MigrateBusy):
                D.migrate_start_apply(job["job"], {})
            job["state"] = "done"
            with self.assertRaises(LookupError):
                D.migrate_start_apply(job["job"], {})                      # a finished job can't be imported twice
            with self.assertRaises(LookupError):
                D.migrate_start_apply("nope", {})

    def test_authkey_step(self):
        # step 7 reads the key again and checks it; no text that comes back can hold it
        inst = types.SimpleNamespace(set_authkey=mock.Mock())
        for cfg, note, saved in ((CFG, "", KEY),
                                 (CFG.replace(KEY, "short"), "The AuthKey in the old file looked wrong, so it wasn't saved.", None),
                                 (CFG.replace(KEY, KEY + ";rm"), "The AuthKey in the old file looked wrong, so it wasn't saved.", None)):
            inst.set_authkey.reset_mock()
            path = self.mkzip({"ServerConfig.toml": cfg})
            with D.MigrateZip(path) as src:
                _, priv = D.migrate_preview(src, "new")
                self.assertEqual(D._migrate_authkey(src, priv, inst), note)
            if saved:
                inst.set_authkey.assert_called_once_with(saved, start=False)     # Docker: the key alone starts nothing
            else:
                inst.set_authkey.assert_not_called()
        with D.MigrateZip(self.mkzip({"ServerConfig.toml": CFG})) as src:
            _, priv = D.migrate_preview(src, "new")
            inst.set_authkey = mock.Mock(side_effect=RuntimeError("could not save " + KEY))
            self.assertEqual(D._migrate_authkey(src, priv, inst), "Couldn't save the AuthKey")
            self.assertEqual(D._migrate_authkey(src, dict(priv, _cfg_sha="0" * 64), inst), "Couldn't save the AuthKey")
            with mock.patch.object(D, "CONTAINER", "docker"), mock.patch.object(D, "AUTHKEY_FROM_PANEL", True):
                self.assertEqual(D._migrate_authkey(src, priv, inst), "Your AuthKey is set in the hosting panel. Change it there.")
        # (review) a ServerConfig.toml that changed since the preview: nothing is saved (also with a working store)
        with D.MigrateZip(self.mkzip({"ServerConfig.toml": CFG})) as src:
            _, priv = D.migrate_preview(src, "new")
            inst.set_authkey = mock.Mock()
            self.assertEqual(D._migrate_authkey(src, dict(priv, _cfg_sha="0" * 64), inst), "Couldn't save the AuthKey")
            inst.set_authkey.assert_not_called()

    def test_cancel_after_phase_a_last_check(self):
        # (review) a Cancel that arrives after phase A's last look at the flag, but before phase B starts, must
        # still stop the import: the owner was told "Import cancelled."
        class Late:
            n = 0

            def is_set(self):
                self.n += 1
                return self.n > 1                        # not set at phase A's last check, set right after it

            def set(self):
                pass
        job = dict(self.job({"ServerConfig.toml": CFG}, target="main"), job="ffffffffffff", label="t.zip", state="checking",
                   _tmp=[], _cancel=Late())
        opts = {"target": "main", "name": "x", "port": 30814, "settings": True, "authkey": False, "mods": True,
                "plugins": [], "trust": False, "start": False}
        with open(D.INSTANCES["main"].CONFIG, "rb") as f:
            before = f.read()
        with mock.patch.object(D, "make_backup", mock.Mock(side_effect=AssertionError("phase B started"))):
            D.migrate_apply(job, opts)
        self.assertEqual(job["state"], "cancelled", job.get("error"))
        with open(D.INSTANCES["main"].CONFIG, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_job_busy_while_the_preview_was_read(self):
        # (review) an Import that started while the new source was being read is not replaced afterwards
        old = {"job": "aaaaaaaaaaaa", "source": "inbox", "state": "preview", "_path": "", "_tmp": []}
        real = D.migrate_preview

        def preview(src, target=None):
            old["state"] = "checking"                    # the other tab pressed Import meanwhile
            return real(src, target)
        with mock.patch.dict(D.MIGRATE, {"job": old}), mock.patch.object(D, "migrate_preview", preview):
            with D.MigrateZip(self.mkzip({"ServerConfig.toml": CFG})) as src:
                with self.assertRaises(D.MigrateBusy):
                    D.migrate_new_job("upload", "b.zip", src, "owner")
            self.assertIs(D.MIGRATE["job"], old)

    def test_cleanup_keeps_a_working_inbox_zip(self):
        # (review) an inbox zip older than 3 days is not taken away from an import that is working on it
        D.migrate_dirs()
        old = os.path.join(D.MIGRATE_INBOX, "import-20201201-120000.zip")
        with open(old, "wb") as f:
            f.write(b"x")
        self.addCleanup(D._migrate_drop, old)
        t = time.time() - 4 * 24 * 3600
        os.utime(old, (t, t))
        job = {"job": "eeeeeeeeeeee", "source": "inbox", "state": "checking", "_path": old, "_tmp": []}
        with mock.patch.dict(D.MIGRATE, {"job": job}):
            D.migrate_cleanup()
            self.assertTrue(os.path.exists(old))
            job["state"] = "preview"
            D.migrate_cleanup()                          # not working any more: 3 days is the rule (D7)
        self.assertFalse(os.path.exists(old))

    def test_start_step(self):
        # (final pass) phase C. Windows changes nothing in a server that runs, so "Start it" restarts a running
        # target. It used to answer "Start it on the Overview page when your old server is stopped" and leave the
        # server running with its old settings, key and mods.
        def run(state, start, win=True, container="", target="main", win_start=None):
            calls, job = [], {}
            srv = types.SimpleNamespace(status=lambda: {"state": state},
                                        action=lambda what: calls.append(what) or {"ok": True},
                                        _win_start=lambda: calls.append("win_start") or win_start)
            with mock.patch.object(D, "IS_WIN", win), mock.patch.object(D, "CONTAINER", container):
                out = D._migrate_start(job, types.SimpleNamespace(server=srv), target, start)
            return out, calls, job.get("state")
        starting, restarting = "Imported. The server is starting.", "Imported. The server is restarting."
        later = "Imported. Start it on the Overview page when your old server is stopped."
        for state in ("running", "starting"):
            self.assertEqual(run(state, True), ((True, restarting), ["restart"], "starting"))
            self.assertEqual(run(state, False), ((False, "Imported. Restart the server to use what was imported."), [], None))
        self.assertEqual(run("stopped", True), ((True, starting), ["win_start"], "starting"))
        self.assertEqual(run("stopped", True, win_start=False), ((False, later), ["win_start"], "starting"))
        self.assertEqual(run("stopped", False), ((False, later), [], None))
        self.assertEqual(run("running", True, target="new"), ((True, starting), ["win_start"], "starting"))
        # Linux and Docker restart a running server by themselves when its files change: a plain start, as before
        for container in ("", "docker"):
            self.assertEqual(run("running", True, win=False, container=container), ((True, starting), ["start"], "starting"))
            self.assertEqual(run("running", False, win=False, container=container), ((False, later), [], None))
        self.assertEqual(run("running", True, container="docker"), ((True, starting), ["start"], "starting"))
        # a status that can't be read counts as stopped
        srv = types.SimpleNamespace(status=mock.Mock(side_effect=OSError("x")), _win_start=lambda: None)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "CONTAINER", ""):
            self.assertEqual(D._migrate_start({}, types.SimpleNamespace(server=srv), "main", True), (True, starting))

    def test_imported_key_does_not_start_a_docker_server(self):
        # (final pass) Docker: the supervisor starts a server that waited for its AuthKey when a key arrives. The
        # importer's key says "no start": the mods are not in place yet, and the owner may have unticked "Start it"
        sent = []
        sec = D.Secrets.__new__(D.Secrets)
        sec.cache = {}
        with mock.patch.object(D, "IS_WIN", False), \
                mock.patch.object(D, "control", lambda action, timeout=240, **kw: sent.append((action, kw)) or {"ok": True}):
            sec.set("BEAMMP_AUTH_KEY", KEY, start=False)
            sec.set("BEAMMP_AUTH_KEY", KEY)
            sec.set("BEAMMP_AUTH_KEY", "")
        self.assertEqual(sent, [("set-secret", {"name": "BEAMMP_AUTH_KEY", "value": KEY, "autostart": False}),
                                ("set-secret", {"name": "BEAMMP_AUTH_KEY", "value": KEY}),
                                ("unset-secret", {"name": "BEAMMP_AUTH_KEY", "value": ""})])
        app = types.SimpleNamespace(secrets=mock.Mock())
        with mock.patch.object(D, "APP", app), mock.patch.object(D, "set_server_meta"):
            D.INSTANCES["main"].set_authkey(KEY, start=False)
            D.INSTANCES["main"].set_authkey(KEY)
        self.assertEqual(app.secrets.set.call_args_list, [mock.call("BEAMMP_AUTH_KEY", KEY, start=False),
                                                          mock.call("BEAMMP_AUTH_KEY", KEY, start=True)])

    def test_plugin_zip(self):
        files = {"srv/ServerConfig.toml": CFG, "srv/Resources/Server/Race/main.lua": "race", "srv/Resources/Server/Race/d/x.json": "{}",
                 "srv/Resources/Server/Racer/main.lua": "other"}
        with D.MigrateZip(self.mkzip(files)) as src:
            _, priv = D.migrate_preview(src, "new")
            job = dict(priv, _cancel=types.SimpleNamespace(is_set=lambda: False))
            out = os.path.join(self.tmp, "p.zip")
            D._migrate_plugin_zip(src, job, "Race", out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(sorted(z.namelist()), ["Resources/Server/Race/d/x.json", "Resources/Server/Race/main.lua"])
            self.assertEqual(z.read("Resources/Server/Race/main.lua"), b"race")
        plan = D.plugin_plan(out)
        self.assertEqual((sorted(plan["server"]), plan["client"]), (["Race"], []))


HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"


def wait_job(test, c, states=("done", "failed", "cancelled"), secs=30):
    end = time.time() + secs
    while time.time() < end:
        st, r, _ = c.call("/api/migrate")
        test.assertEqual(st, 200, r)
        if r["job"] and r["job"]["state"] in states:
            return r["job"]
        time.sleep(0.05)
    test.fail("the import did not finish: %r" % (r,))


def fake_scan(path, *a, **k):
    with open(path, "rb") as f:
        data = f.read()
    if b"EVIL" in data:
        return {"verdict": "blocked", "sha256": "1" * 64, "reasons": ["Test: it says EVIL"], "checks": []}
    return {"verdict": "clean", "sha256": hashlib.sha256(data).hexdigest(), "reasons": [], "checks": []}


@unittest.skipUnless(HTTP, "live tests run on Linux")
class MigrateHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        with open(D.INSTANCES["main"].CONFIG, encoding="utf-8") as f:
            cls.main_cfg = f.read()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-mig-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name, value in (("listening", lambda port: (False, False)), ("win_server_pids", lambda max_age=3: {}),
                            ("plugin_catalog", lambda: [])):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        for obj, name, value in ((D.modscan, "scan", fake_scan), (D.modscan, "remember", lambda *a, **k: None),
                                 (D.ServerManager, "_win_start", lambda self: None)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.calls = []
        real = D.control

        def control(action, timeout=240, **kw):
            self.calls.append((action, kw.get("old"), kw.get("new")))
            return real(action, timeout=timeout, **kw)
        D.control = control
        self.addCleanup(setattr, D, "control", real)
        self.addCleanup(self.reset)

    def reset(self):
        with D._MIGRATE_LOCK:
            job = D.MIGRATE["job"]
            D.MIGRATE["job"] = None
        if job and job.get("state") in D.MIGRATE_WORKING:
            job["_cancel"].set()
        D._migrate_drop_staging(job)
        with open(D.INSTANCES["main"].CONFIG, "w", encoding="utf-8") as f:
            f.write(self.main_cfg)
        for iid in [i for i in D.INSTANCES if i != "main"]:
            with D.LOCK:
                D.INSTANCES.pop(iid, None)
            shutil.rmtree(os.path.join(D.SERVERS_DIR, iid), ignore_errors=True)
            harness.FAKE_SECRETS.pop("BEAMMP_AUTH_KEY_" + iid.upper(), None)
        D.save_servers()
        d = D._plug_read()
        for iid in list(d):
            for rid in [r for r in d[iid] if r.startswith("import-")]:
                d[iid].pop(rid)
        D._plug_write(d)
        shutil.rmtree(os.path.join(D.DATA_DIR, "plugins-off"), ignore_errors=True)

    def upload(self, files, name="old-server.zip", c=None):
        return (c or self.owner).call("/api/migrate/upload?name=" + name, method="PUT", raw=zbytes(files),
                                      headers={"Content-Type": "application/zip"})

    def as_new(self, job):
        """Where to = As a new server: the page asks for the preview of that target first (action=target)."""
        st, r, _ = self.owner.call("/api/migrate", {"action": "target", "job": job["job"], "target": "new"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["job"]["preview"]["target"], "new")
        return r["job"]

    def files(self):
        return {"BeamMP-Server/ServerConfig.toml": CFG, "BeamMP-Server/Resources/Client/good.zip": client_mod(),
                "BeamMP-Server/Resources/Client/bad.zip": zbytes({"x.lua": "EVIL"}),
                "BeamMP-Server/Resources/Server/Race/main.lua": "-- race", "BeamMP-Server/Resources/Server/Race/data/db.json": "{}",
                "BeamMP-Server/Resources/Server/Other/main.lua": "-- other",
                "BeamMP-Server/Resources/Server/EasyServerStats/main.lua": "-- old copy"}

    def key_of(self, iid):
        name = "BEAMMP_AUTH_KEY" if iid == "main" else "BEAMMP_AUTH_KEY_" + iid.upper()
        return D.APP.secrets.get(name) if D.IS_WIN else harness.FAKE_SECRETS.get(name)

    def grep_key(self):
        hits = []
        for root, _dirs, names in os.walk(harness.TMP):
            for n in names:
                p = os.path.join(root, n)
                try:
                    with open(p, "rb") as f:
                        if KEY.encode() in f.read():
                            hits.append(p)
                except OSError:
                    pass
        return hits

    def test_only_the_owner(self):
        o = self.owner
        st, r, _ = o.call("/api/roles", {"action": "save", "name": "Everything", "perms": [g for g in D.PERM_IDS]})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        self.addCleanup(o.call, "/api/roles", {"action": "delete", "id": rid})
        clients = []
        for name, role in (("migadmin", "admin"), ("migcustom", rid)):
            o.call("/api/users", {"action": "delete", "name": name})
            st, r, _ = o.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
            self.assertEqual(st, 200, r)
            self.addCleanup(o.call, "/api/users", {"action": "delete", "name": name})
            c = harness.Client(self.base)
            self.assertEqual(c.login(name + "-password-1", name), 200)
            clients.append(c)
        for c in clients:
            self.assertEqual(c.call("/api/migrate")[0], 403)
            self.assertEqual(c.call("/api/migrate", method="HEAD")[0], 403)
            self.assertEqual(self.upload(self.files(), c=c)[0], 403)
            for act in ("folder", "find", "inbox", "delete_inbox", "apply", "cancel", "target"):
                self.assertEqual(c.call("/api/migrate", {"action": act, "path": "C:\\x", "file": "import-20261201-120000.zip"})[0],
                                 403, act)
        self.assertIsNone(D.MIGRATE["job"])
        # the owner without the CSRF header
        nocsrf = harness.Client(self.base)
        nocsrf.jar = o.jar
        nocsrf.op = o.op
        self.assertEqual(nocsrf.call("/api/migrate", {"action": "find"})[0], 403)
        self.assertEqual(self.upload(self.files(), c=nocsrf)[0], 403)
        self.assertIsNone(D.MIGRATE["job"])
        st, r, _ = o.call("/api/migrate")
        self.assertEqual(st, 200, r)
        self.assertEqual((r["platform"], r["max_servers"], r["job"]), (D.migrate_platform(), 20, None))

    def test_upload_and_import_as_new_server(self):
        dests = []
        real_move = D._move_new

        def move(src, dest):
            dests.append(dest)
            return real_move(src, dest)
        p = mock.patch.object(D, "_move_new", move)
        p.start()
        self.addCleanup(p.stop)
        err = io.StringIO()
        p = mock.patch.object(D.sys, "stderr", err)              # what the dashboard writes to its log
        p.start()
        self.addCleanup(p.stop)
        st, r, _ = self.upload(self.files(), name="..%2F..%2Fold%0Aserver.zip")
        self.assertEqual(st, 200, r)
        job = r["job"]
        self.assertEqual((job["state"], job["source"], job["label"]), ("preview", "upload", "oldserver.zip"))
        pv = job["preview"]
        self.assertIs(pv["authkey"], True)
        self.assertEqual(sorted(m["name"] for m in pv["mods"]), ["bad.zip", "good.zip"])
        self.assertEqual([x["folder"] for x in pv["plugins"]], ["EasyServerStats", "Other", "Race"])
        self.assertEqual(job["defaults"]["plugins"], [])
        staged = [n for n in os.listdir(D.MIGRATE_DIR) if D.MIGRATE_UPLOAD_RE.fullmatch(n)]
        self.assertEqual(len(staged), 1)
        bodies = [r]
        if pv["target"] != "new":
            # (review) Import refuses a target the preview wasn't made for (D13)
            st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "new", "port": 30834,
                                                        "authkey": True})
            self.assertEqual((st, r.get("error")), (400, "The preview was made for another server - look at it again."))
            job = self.as_new(job)
            pv = job["preview"]
            bodies.append(job)
        # Import with a plugin, the AuthKey, without starting
        st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "new", "name": pv["dash_name"],
                                                    "port": 30834, "authkey": True, "plugins": ["Race"], "trust": True,
                                                    "start": False})
        self.assertEqual(st, 200, r)
        bodies.append(r)
        done = wait_job(self, self.owner)
        bodies.append(done)
        self.assertEqual(done["state"], "done", done)
        res = done["result"]
        iid = res["server"]
        self.assertRegex(iid, r"^s\d+$")
        inst = D.INSTANCES[iid]
        self.assertEqual(res["mods_added"], ["good.zip"])
        self.assertEqual([b["name"] for b in res["mods_blocked"]], ["bad.zip"])
        self.assertEqual(res["plugins"], [{"folder": "Race", "ok": True, "note": "Installed, turned off"}])
        self.assertIs(res["authkey"], True)
        self.assertIs(res["started"], False)
        self.assertEqual(self.key_of(iid), KEY)
        g = D.toml_parse(open(inst.CONFIG, encoding="utf-8").read())[0]["General"]
        self.assertEqual((g["AuthKey"], g["Port"], g["Name"], g["MaxPlayers"], g["ResourceFolder"]),
                         ("", 30834, "Bob's Drift ^1Club", 12, "Resources"))
        good = os.path.join(inst.CLIENT_DIR, "good.zip")
        self.assertTrue(os.path.isfile(good))
        if not D.IS_WIN:
            self.assertEqual(os.stat(good).st_mode & 0o777, 0o664)
        self.assertFalse(os.path.exists(os.path.join(inst.CLIENT_DIR, "bad.zip")))
        off = os.path.join(D.plugin_off_dir(inst), "Race")
        self.assertTrue(os.path.isfile(os.path.join(off, "main.lua")))
        self.assertTrue(os.path.isfile(os.path.join(off, "data", "db.json")))
        live = D.plugin_server_dir(inst)
        for f in ("Race", "Other"):
            self.assertFalse(os.path.lexists(os.path.join(live, f)), f)
        self.assertFalse(any(d.startswith(live) for d in dests), dests)
        rec = D.plugin_records(inst)["import-race"]
        self.assertEqual((rec["on"], rec["version"], rec["server"]), (False, "imported", ["Race"]))
        self.assertIs(inst.meta.get("reviewed"), True)
        self.assertIs(inst.meta.get("autostart"), False)
        self.assertEqual(inst.meta.get("name"), "Bob's Drift Club")
        self.assertEqual([n for n in os.listdir(D.MIGRATE_DIR) if n != "inbox"], [])     # the staging zip is gone
        self.assertEqual([n for n in os.listdir(D.UPLOAD_TMP) if n.startswith(".mig-")], [])
        if not D.IS_WIN:
            self.assertIn("It also starts when this computer starts - stop your old server before then.", res["notes"])
            self.assertEqual([c for c in self.calls if c[0] == "create-server"], [("create-server", None, None)])
        # the key is nowhere: no answer, no log, no notification, no file in the test folder
        bodies.append(self.owner.call("/api/activity")[1])
        bodies.append(self.owner.call("/api/notifications")[1])
        no_key(self, *bodies, err.getvalue())
        self.assertEqual(self.grep_key(), [])
        acts = json.dumps(D.read_activity(20))
        self.assertIn("Server import: apply", acts)
        self.assertIn("Uploaded a server to import", acts)
        self.assertIn("A BeamMP server was imported", open(D.NOTIF_FILE, encoding="utf-8").read())
        # a finished job can't be imported again
        st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "new", "port": 30844})
        self.assertEqual(st, 404, r)

    def test_while_staged_the_key_is_only_in_the_zip(self):
        st, r, _ = self.upload({"ServerConfig.toml": CFG})
        self.assertEqual(st, 200, r)
        hits = self.grep_key()
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(os.path.dirname(hits[0]), D.MIGRATE_DIR)
        if not D.IS_WIN:
            self.assertEqual(os.stat(hits[0]).st_mode & 0o777, 0o600)
        st, r, _ = self.owner.call("/api/migrate", {"action": "cancel", "job": r["job"]["job"]})
        self.assertEqual((st, r["job"]), (200, None))
        self.assertEqual(self.grep_key(), [])

    def test_unquoted_key_and_errors(self):
        cfg = '[General]\nName = "Old"\nAuthKey = %s\nPort = 30814\n' % KEY
        st, r, _ = self.upload({"ServerConfig.toml": cfg})
        self.assertEqual(st, 200, r)
        no_key(self, r)
        self.assertIs(r["job"]["preview"]["authkey_unreadable"], True)
        for files, msg in (({"x.txt": "x"}, "No ServerConfig.toml in it. Zip the folder that holds ServerConfig.toml and Resources."),
                           ({"ServerConfig.toml": CFG, "easyserver-export.json": "{}"},
                            "This is an EasyServer backup. Import it under Settings → Backup / move to another computer.")):
            st, r, _ = self.upload(files)
            self.assertEqual((st, r.get("error")), (400, msg))
        st, r, _ = self.owner.call("/api/migrate/upload?name=x.zip", method="PUT", raw=b"not a zip")
        self.assertEqual((st, r.get("error")), (400, "That isn't a .zip file"))
        self.assertEqual([n for n in os.listdir(D.MIGRATE_DIR) if D.MIGRATE_UPLOAD_RE.fullmatch(n)],
                         [os.path.basename(D.MIGRATE["job"]["_path"])])        # failed uploads leave nothing
        with mock.patch.object(D.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=10, total=10, used=0)):
            st, r, _ = self.upload({"ServerConfig.toml": CFG})
        self.assertEqual(st, 400)
        self.assertTrue(r["error"].startswith("Not enough space on this computer for the import: it needs "), r)
        self.assertEqual(self.owner.call("/api/migrate", {"action": "nope"})[0], 400)

    def test_into_main(self):
        main = D.INSTANCES["main"]
        meta = dict(main.meta)
        self.addCleanup(lambda: (setattr(main, "meta", meta), D.save_servers()))
        old = "OLDKEY-0000-main"
        main.set_authkey(old)
        self.addCleanup(main.set_authkey, "")
        before = len(D.list_backups("main"))
        st, r, _ = self.upload({"ServerConfig.toml": CFG})
        self.assertEqual(st, 200, r)
        job = r["job"]
        st, r, _ = self.owner.call("/api/migrate", {"action": "target", "job": job["job"], "target": "main"})
        self.assertEqual(st, 200, r)
        pv = r["job"]["preview"]
        self.assertEqual(pv["target"], "main")
        self.assertIs(pv["authkey_replaces"], True)
        self.assertIs(r["job"]["defaults"]["authkey"], False)
        st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "main", "port": 30899,
                                                    "name": "Main imported"})
        self.assertEqual(st, 200, r)
        done = wait_job(self, self.owner)
        self.assertEqual(done["state"], "done", done)
        res = done["result"]
        self.assertEqual(res["server"], "main")
        self.assertIs(res["authkey"], False)
        self.assertEqual(self.key_of("main"), old)                        # the old key stays
        self.assertEqual(len(D.list_backups("main")), before + 1)
        self.assertEqual(res["undo"], D.list_backups("main")[0]["file"])
        g = D.toml_parse(open(main.CONFIG, encoding="utf-8").read())[0]["General"]
        self.assertEqual((g["Port"], g["MaxPlayers"], g["Name"], g["AuthKey"]), (30899, 12, "Main imported", ""))
        self.assertEqual(main.meta.get("name"), "Main imported")
        if not D.IS_WIN:
            self.assertIn(("firewall-game", 30814, 30899), self.calls)
        no_key(self, done)

    def test_replace_and_busy(self):
        st, r1, _ = self.upload({"ServerConfig.toml": CFG})
        first = D.MIGRATE["job"]["_path"]
        st, r2, _ = self.upload({"ServerConfig.toml": CFG})
        self.assertEqual(st, 200, r2)
        self.assertNotEqual(r1["job"]["job"], r2["job"]["job"])
        self.assertFalse(os.path.exists(first))
        st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": r1["job"]["job"], "target": "new", "port": 30834})
        self.assertEqual((st, r.get("error")), (404, "That import is gone - start again."))
        D.MIGRATE["job"]["state"] = "checking"
        try:
            st, r, _ = self.upload({"ServerConfig.toml": CFG})
            self.assertEqual((st, r.get("error")), (409, "Another import is in progress - finish or cancel it first."))
            st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": r2["job"]["job"], "target": "new", "port": 30834})
            self.assertEqual(st, 409, r)
        finally:
            D.MIGRATE["job"]["state"] = "preview"
        self.assertEqual(len([n for n in os.listdir(D.MIGRATE_DIR) if D.MIGRATE_UPLOAD_RE.fullmatch(n)]), 1)

    def test_choices_refused(self):
        st, r, _ = self.upload(self.files())
        jid = self.as_new(r["job"])["job"]
        for body, code, msg in (({"plugins": ["Race"]}, 400, "Tick that you trust the plugins' authors first"),
                                ({"plugins": ["Nope"], "trust": True}, 400, "Unknown plugin folder"),
                                ({"plugins": ["EasyServerStats"], "trust": True}, 400, "Unknown plugin folder"),
                                ({"port": 30814}, 400, "Port 30814 is already used - every server needs its own port"),
                                ({"target": "zz"}, 400, "That server doesn't exist any more")):
            st, r, _ = self.owner.call("/api/migrate", dict({"action": "apply", "job": jid, "target": "new", "port": 30834}, **body))
            self.assertEqual((st, r.get("error")), (code, msg), body)
        self.assertEqual(D.MIGRATE["job"]["state"], "preview")
        self.assertEqual(sorted(D.INSTANCES), ["main"])

    def test_cancel_while_checking(self):
        gate = threading.Event()

        def slow(path, *a, **k):
            gate.wait(10)
            return fake_scan(path)
        st, r, _ = self.upload(self.files())
        jid = self.as_new(r["job"])["job"]
        with mock.patch.object(D.modscan, "scan", slow):
            st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": jid, "target": "new", "port": 30834})
            self.assertEqual((st, r["job"]["state"]), (200, "checking"), r)
            st, r, _ = self.owner.call("/api/migrate", {"action": "cancel", "job": jid})
            self.assertEqual(st, 200, r)
            gate.set()
            done = wait_job(self, self.owner)
        self.assertEqual(done["state"], "cancelled", done)
        self.assertEqual(done["result"]["note"], "Import cancelled.")
        self.assertEqual(sorted(D.INSTANCES), ["main"])
        self.assertEqual([n for n in os.listdir(D.MIGRATE_DIR) if n != "inbox"], [])
        self.assertEqual([n for n in os.listdir(D.UPLOAD_TMP) if n.startswith(".mig-")], [])

    def test_space_for_zip_and_checked_mods(self):
        # (review) the upload needs room for itself AND the checked mods: 2x its size + 512 MB (F23)
        body = zbytes({"ServerConfig.toml": CFG})
        need = len(body) * 2 + D.UPLOAD_SPARE
        for free, code in ((need - len(body) // 2, 400), (need, 200)):
            with mock.patch.object(D.shutil, "disk_usage", lambda p, f=free: types.SimpleNamespace(free=f, total=f, used=0)):
                st, r, _ = self.owner.call("/api/migrate/upload?name=a.zip", method="PUT", raw=body)
            self.assertEqual(st, code, (free, r))

    def test_mod_map_and_start(self):
        # (review) a map from a mod that didn't come along falls back to gridmap_v2 (step 9); the start tick starts it
        cfg = CFG.replace("/levels/west_coast_usa/info.json", "/levels/my_mod_map/info.json")
        st, r, _ = self.upload({"ServerConfig.toml": cfg, "Resources/Client/good.zip": client_mod()})
        self.assertIs(r["job"]["preview"]["map_ok"], False)
        job = self.as_new(r["job"])
        started = []
        with mock.patch.object(D.ServerManager, "_win_start", lambda self: started.append(self.inst.id)),                 mock.patch.object(D.ServerManager, "action", lambda self, a, *x, **k: started.append((self.inst.id, a)) or {"ok": True}):
            st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "new", "port": 30834,
                                                        "start": True})
            self.assertEqual(st, 200, r)
            done = wait_job(self, self.owner)
        self.assertEqual(done["state"], "done", done)
        res = done["result"]
        inst = D.INSTANCES[res["server"]]
        g = D.toml_parse(open(inst.CONFIG, encoding="utf-8").read())[0]["General"]
        self.assertEqual(g["Map"], "/levels/gridmap_v2/info.json")
        self.assertEqual(res["map_note"], "The map my_mod_map needs a mod that wasn't imported, so the map was set to gridmap_v2.")
        self.assertEqual(started, [inst.id] if D.IS_WIN else [(inst.id, "start")])
        self.assertEqual((res["started"], res["note"]), (True, "Imported. The server is starting."))
        self.assertIs(inst.meta.get("autostart"), True)
        self.assertNotIn("It also starts when this computer starts - stop your old server before then.", res["notes"])

    def test_docker_import_starts_only_in_phase_c(self):
        # (final pass) in Docker the key is stored with "no start", before the mods are moved in; the only start
        # is phase C's, and only with the tick
        main = D.INSTANCES["main"]
        meta = dict(main.meta)
        self.addCleanup(lambda: (setattr(main, "meta", meta), D.save_servers()))
        good = os.path.join(main.CLIENT_DIR, "good.zip")
        self.addCleanup(lambda: os.path.exists(good) and os.remove(good))
        port = main.port()
        for start in (False, True):
            seen = []
            path = os.path.join(self.tmp, "old%d.zip" % start)
            with open(path, "wb") as f:
                f.write(zbytes({"ServerConfig.toml": CFG, "Resources/Client/good.zip": client_mod()}))

            def set_authkey(inst, key, start=True):
                seen.append(("key", start, os.path.exists(good)))

            def action(mgr, what):
                seen.append((what, os.path.exists(good)))
                return {"ok": True}
            with mock.patch.object(D, "CONTAINER", "docker"), mock.patch.object(D, "container_game_port", lambda: port), \
                    mock.patch.object(D.Instance, "set_authkey", set_authkey), mock.patch.object(D.ServerManager, "action", action), \
                    mock.patch.object(D, "make_backup", lambda inst, mods: "main-test.zip"):     # (its names go by the second)
                with D.MigrateZip(path) as src:
                    job = D.migrate_new_job("upload", "old.zip", src, "owner")
                self.assertEqual(job["preview"]["target"], "main")
                opts = D.migrate_check_opts(job, dict(job["defaults"], authkey=True, start=start))
                D.migrate_apply(job, opts)
            self.assertEqual(job["state"], "done", job.get("error"))
            res = job["result"]
            self.assertEqual(seen, [("key", False, False)] + ([("start", True)] if start else []))
            self.assertEqual((res["started"], res["note"]),
                             (True, "Imported. The server is starting.") if start else
                             (False, "Imported. Start it on the Overview page when your old server is stopped."))
            os.remove(good)

    def test_one_bad_part_does_not_stop_the_rest(self):
        # (review) a mod that can't be moved in, or a plugin that fails with an OSError, is reported; the rest of
        # phase B still runs (name, reviewed, notification, staging removed)
        real_move = D._move_new

        def move(src, dest):
            if os.path.basename(dest) == "good.zip":
                raise RuntimeError("good.zip appeared while installing - not overwritten. Try again.")
            return real_move(src, dest)
        files = dict(self.files(), **{"BeamMP-Server/Resources/Client/fine.zip": client_mod()})
        st, r, _ = self.upload(files)
        job = self.as_new(r["job"])
        with mock.patch.object(D, "_move_new", move),                 mock.patch.object(D, "plugin_install", mock.Mock(side_effect=OSError(28, "No space left on device"))):
            st, r, _ = self.owner.call("/api/migrate", {"action": "apply", "job": job["job"], "target": "new", "port": 30834,
                                                        "plugins": ["Race"], "trust": True})
            self.assertEqual(st, 200, r)
            done = wait_job(self, self.owner)
        self.assertEqual(done["state"], "done", done)
        res = done["result"]
        self.assertEqual(res["mods_added"], ["fine.zip"])
        self.assertEqual([m["name"] for m in res["mods_skipped"]], ["good.zip"])
        self.assertEqual([(p["folder"], p["ok"]) for p in res["plugins"]], [("Race", False)])
        self.assertIs(D.INSTANCES[res["server"]].meta.get("reviewed"), True)
        self.assertEqual([n for n in os.listdir(D.MIGRATE_DIR) if n != "inbox"], [])

    def test_inbox(self):
        D.migrate_dirs()
        good = os.path.join(D.MIGRATE_INBOX, "import-20261201-120000.zip")
        with zipfile.ZipFile(good, "w") as z:
            z.writestr("ServerConfig.toml", CFG)
            z.comment = b"from: /home/bob/beammp"
        self.addCleanup(D._migrate_drop, good)
        other = os.path.join(D.MIGRATE_INBOX, "x.zip")
        with open(other, "wb") as f:
            f.write(zbytes({"ServerConfig.toml": CFG}))
        self.addCleanup(D._migrate_drop, other)
        st, r, _ = self.owner.call("/api/migrate")
        want = [] if D.IS_WIN else [("import-20261201-120000.zip", "/home/bob/beammp")]
        self.assertEqual([(x["file"], x["from"]) for x in r["inbox"]], want)
        self.assertFalse(os.path.exists(other))                         # not a name the inbox uses: cleaned up
        if not D.IS_WIN:
            outside = os.path.join(self.tmp, "secret.zip")
            with open(outside, "wb") as f:
                f.write(zbytes({"ServerConfig.toml": CFG}))
            link = os.path.join(D.MIGRATE_INBOX, "import-20261201-130000.zip")
            os.symlink(outside, link)
            self.addCleanup(D._migrate_drop, link)
            with mock.patch.object(D, "migrate_cleanup", lambda: None):
                st, r, _ = self.owner.call("/api/migrate", {"action": "inbox", "file": "import-20261201-130000.zip"})
            self.assertEqual((st, r.get("error")), (404, "No such file"))
            self.assertTrue(os.path.exists(outside))
        st, r, _ = self.owner.call("/api/migrate", {"action": "inbox", "file": "../import-20261201-120000.zip"})
        self.assertEqual(st, 404)
        st, r, _ = self.owner.call("/api/migrate", {"action": "inbox", "file": "import-20261201-120000.zip"})
        self.assertEqual(st, 200, r)
        self.assertEqual((r["job"]["source"], r["job"]["label"]), ("inbox", "Sent with beammp import from /home/bob/beammp"))
        st, r, _ = self.owner.call("/api/migrate", {"action": "cancel", "job": r["job"]["job"]})
        self.assertTrue(os.path.exists(good))                           # cancel keeps an inbox zip ...
        st, r, _ = self.owner.call("/api/migrate", {"action": "delete_inbox", "file": "import-20261201-120000.zip"})
        self.assertEqual(st, 200, r)
        self.assertFalse(os.path.exists(good))                          # ... deleting it is a choice of its own

    def test_folder(self):
        # a made-up folder that does not exist: never the real install's C:\BeamMP-Server (tests/testguard.py)
        st, r, _ = self.owner.call("/api/migrate", {"action": "folder", "path": "C:\\EsTest-NotThere\\BeamMP-Server"})
        if not D.IS_WIN:
            self.assertEqual((st, r.get("error")), (400, "Importing from a folder only works on Windows. On Linux run: "
                                                         "sudo beammp import FOLDER. On a Mac, upload a .zip."))
            self.assertEqual(self.owner.call("/api/migrate", {"action": "find"})[0], 400)
            return
        files = dir_files()
        root = os.path.join(self.tmp, "old")
        for n, t in files.items():
            p = os.path.join(root, *n.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(t.encode() if isinstance(t, str) else t)
        st, r, _ = self.owner.call("/api/migrate", {"action": "folder", "path": root})
        self.assertEqual(st, 200, r)
        self.assertEqual((r["job"]["source"], [m["name"] for m in r["job"]["preview"]["mods"]]), ("folder", ["a.zip"]))
        with mock.patch.object(D, "migrate_from_home", lambda ip: False):
            st, r, _ = self.owner.call("/api/migrate", {"action": "folder", "path": root})
        self.assertEqual((st, r.get("error")), (400, "Importing from a folder only works from your home network. Upload a .zip instead."))
        st, r, _ = self.owner.call("/api/migrate", {"action": "folder", "path": "\\\\nas\\share\\srv"})
        self.assertEqual(st, 400)



# --- WP3: "sudo beammp import" (linux/install.sh), the installer's --import, the Windows installer's Stop-OwnServer
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL_SH = os.path.join(REPO, "linux", "install.sh")
INSTALL_PS1 = os.path.join(REPO, "windows", "install.ps1")


def _read_lf(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8").replace("\r\n", "\n")


def helper_text():
    """The "beammp" command as install.sh writes it (the HELPER heredoc)."""
    sh = _read_lf(INSTALL_SH)
    start = sh.index("cat >\"$HELPER\" <<'HELPER_EOF'\n") + len("cat >\"$HELPER\" <<'HELPER_EOF'\n")
    return sh[start:sh.index("\nHELPER_EOF\n", start) + 1]


def pack_text():
    """The packer that "beammp import" feeds to python3 (the PACK_PY heredoc inside the helper)."""
    h = helper_text()
    start = h.index("<<'PACK_PY'\n") + len("<<'PACK_PY'\n")
    return h[start:h.index("\nPACK_PY\n", start) + 1]


def import_branch():
    h = helper_text()
    return h[h.index("\n  import)") + 1:h.index("\n  map)")]


def find_bash():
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
POSIX_FD = os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW")


def old_server(root, res="Resources"):
    """A plain BeamMP server folder (what "beammp import" is pointed at)."""
    files = {
        "ServerConfig.toml": CFG.replace('ResourceFolder = "Resources"', 'ResourceFolder = "%s"' % res),
        "BeamMP-Server": "ELF...",
        "Server.log": "old log",
        res + "/Client/a.zip": client_mod(),
        res + "/Client/notes.txt": "not a mod",
        res + "/Client/nested/b.zip": client_mod(),
        res + "/Server/Race/main.lua": "print('race')",
        res + "/Server/Race/lua/util.lua": "return {}",
        res + "/Server/EasyServerStats/main.lua": "-- an old copy of ours",
        res + "/Server/loose.lua": "print(1)",
    }
    for n, t in files.items():
        p = os.path.join(root, *n.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(t.encode() if isinstance(t, str) else t)
    return root


def tree_state(root):
    """(rel, size, mtime_ns, sha256) of everything under root, links not followed: "the old folder is not changed"."""
    out = []
    for d, dirs, files in os.walk(root):
        for n in sorted(dirs + files):
            p = os.path.join(d, n)
            st = os.lstat(p)
            h = ""
            if stat.S_ISREG(st.st_mode):                             # never a link's target, never a FIFO
                with open(p, "rb") as f:
                    h = hashlib.sha256(f.read()).hexdigest()
            out.append((os.path.relpath(p, root), st.st_size, st.st_mtime_ns, h))
    return sorted(out)


class PackerText(unittest.TestCase):
    """The text of "beammp import" and the installer flag (both CIs: the packer itself needs POSIX, see Packer)."""

    def test_packer_compiles_and_its_end_line_is_at_column_0(self):
        text = pack_text()
        compile(text, "PACK_PY", "exec")
        h = helper_text()
        self.assertEqual(h.count("<<'PACK_PY'\n"), 1)               # quoted: the shell expands nothing in it
        self.assertEqual(h.count("\nPACK_PY\n"), 1, "the end line must be at column 0, or bash never finds it")
        # Python 3.8 (Ubuntu 20.04): no walrus-free check needed beyond compiling, but no 3.9+ names either
        for newer in ("removeprefix", "removesuffix", "match ", "| None", "zipfile.Path"):
            self.assertNotIn(newer, text)

    def test_packer_reads_only_through_no_follow_opens(self):
        text = pack_text()
        self.assertIn('NOF = getattr(os, "O_NOFOLLOW", 0)', text)
        self.assertIn("DIRF = os.O_RDONLY | getattr(os, \"O_DIRECTORY\", 0) | NOF", text)
        self.assertIn("FILEF = os.O_RDONLY | NOF | getattr(os, \"O_NONBLOCK\", 0)", text)
        self.assertIn("os.open(name, DIRF, dir_fd=parent)", text)
        self.assertIn("os.open(name, FILEF, dir_fd=parent)", text)
        self.assertIn("if not stat.S_ISREG(st.st_mode): os.close(fd); return None, None", text)
        # (final pass) as root, a hard link to a file the folder's owner could not read himself is not packed
        self.assertIn('ROOT = getattr(os, "geteuid", lambda: 1)() == 0', text)
        self.assertIn("if ROOT and st.st_nlink > 1 and not st.st_mode & stat.S_IROTH and st.st_uid != os.fstat(parent).st_uid:\n"
                      "        os.close(fd); return None, st", text)
        # every open names a dir_fd except the folder itself (already resolved by readlink -f)
        opens = [l for l in text.splitlines() if "os.open(" in l]
        self.assertEqual(len(opens), 3, opens)
        self.assertEqual(sum("dir_fd=" in l for l in opens), 2)
        # (review) the folder itself is reached from "/" one no-follow step at a time: a parent swapped for a link
        # between readlink -f and the open can't send a root packer elsewhere
        self.assertIn('fd = os.open("/", DIRF)', text)
        self.assertIn("root = openroot(src)", text)
        for bad in ("os.walk(", "os.path.join(", "shutil", "follow_symlinks=True", "os.stat(", "os.lstat(", "print(cfg", "print(b"):
            self.assertNotIn(bad, text, bad)
        self.assertNotRegex(text, r"(?<![\w.])open\(", "no open() by name")
        self.assertIn('zipfile.ZipFile(Out(sys.stdout.buffer), "w", allowZip64=True)', text)   # never seeks back

    def test_packer_reads_the_resource_folder_like_the_dashboard(self):
        # (final pass) ResourceFolder = 'MyRes' (single quotes) was read by the dashboard and not by the packer: it
        # packed Resources/ and the preview then looked in MyRes/ and showed no mods and no plugins
        m = re.search(r'm = re\.search\(r"""(.+?)""", cfg\)', pack_text())
        self.assertTrue(m)

        def packer(cfg):
            got = re.search(m.group(1), cfg)
            return got.group(2) if got else "Resources"
        for line in ('ResourceFolder = "MyRes"', "ResourceFolder = 'MyRes'", "ResourceFolder='My-Res_2'", '  ResourceFolder  =  "MyRes"  # mine',
                     'ResourceFolder = "MyRes\'', "ResourceFolder = '../etc'", 'ResourceFolder = "a/b"', "ResourceFolder = MyRes",
                     'ResourceFolder = ""', "ResourceFolder = '%s'" % ("x" * 65), "#ResourceFolder = 'MyRes'", "Name = 'x'"):
            cfg = "[General]\n%s\nPort = 30814\n" % line
            self.assertEqual(packer(cfg), D.migrate_res_folder(cfg), line)
        self.assertEqual(packer("[General]\nResourceFolder = 'MyRes'\n"), "MyRes")

    def test_packer_caps_match_the_dashboard(self):
        text = pack_text()
        m = re.search(r"FILE_CAP, FILES_CAP, TOTAL_CAP, CFG_CAP, DEPTH = (.+)", text)
        caps = eval(m.group(1), {})                                  # numbers only
        self.assertEqual(caps[0], D.MIGRATE_MOD_MAX)
        self.assertEqual(caps[1], D.MIGRATE_MAX_FILES)
        self.assertEqual(caps[2], D.MIGRATE_UPLOAD_MAX)
        self.assertEqual(caps[3], 256 * 1024)
        self.assertGreaterEqual(caps[3], D.MIGRATE_CFG_MAX)          # a config the dashboard takes always gets through
        self.assertEqual(caps[4], D.MIGRATE_MAX_DEPTH)
        self.assertIn("21474836480", import_branch())                # head -c: the same 20 GB
        self.assertEqual(21474836480, D.MIGRATE_UPLOAD_MAX)

    def test_import_branch(self):
        b = import_branch()
        self.assertIn('[[ $# -eq 1 ]] || { echo "Usage: sudo beammp import /path/to/your/old/server"; exit 1; }', b)
        self.assertIn('[[ $EUID -eq 0 ]] || exec sudo "$0" import "$@"', b)
        self.assertIn('src=$(readlink -f -- "$1")', b)
        self.assertIn('case "$src/" in "$DIR"/*) echo "That\'s the server EasyServer already runs."; exit 1;; esac', b)
        # set -euo pipefail (F22): the failure path is an "if !", and an empty reader list is safe under set -u
        self.assertIn("set -euo pipefail", helper_text())
        self.assertIn('if ! ( cd / && ${reader[@]+"${reader[@]}"} python3 -I - "$src" <<\'PACK_PY\'', b)
        self.assertIn('"${AS_DASH[@]}" rm -f "$part"; echo "Nothing was imported."; exit 1', b)
        self.assertNotIn("PIPESTATUS", b)
        # the zip is written by the dashboard user, private (0600), and only gets its real name when complete
        self.assertIn('"${AS_DASH[@]}" sh -c \'umask 077; mkdir -p "$1/migrate/inbox"\' sh "$DIR/.easyserver"', b)
        self.assertIn('| "${AS_DASH[@]}" sh -c \'umask 077; head -c 21474836480 > "$1"\' sh "$part"; then', b)
        self.assertIn('"${AS_DASH[@]}" mv -f "$part" "${part%/*}/import-$stamp.zip"', b)
        # read as the sudo user; as root only when that user can't
        self.assertIn('ug=(setpriv --reuid="$u" --regid="$(id -g "$u")" --init-groups --)', b)
        self.assertIn("Your account ($u) can't read that folder, so it is read as root (links are not followed).", b)
        self.assertNotIn("sudo -u", b)
        self.assertIn("  beammp import DIR  bring in a BeamMP server you already run\n", helper_text())
        # (final pass) the README's list of beammp commands has it too
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        cmds = readme[readme.index("#### Managing the server"):]
        cmds = cmds[:cmds.index("beammp uninstall")]
        self.assertIn("\nbeammp import DIR  bring in a BeamMP server you already run\n", cmds)

    def test_names_are_the_ones_the_dashboard_reads(self):
        b = import_branch()
        self.assertIn('stamp=$(date +%Y%m%d-%H%M%S); part="$DIR/.easyserver/migrate/inbox/.import-$stamp.part"', b)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.assertTrue(D.MIGRATE_PART_RE.fullmatch(".import-%s.part" % stamp))
        self.assertTrue(D.MIGRATE_INBOX_RE.fullmatch("import-%s.zip" % stamp))
        self.assertEqual(os.path.relpath(D.MIGRATE_INBOX, D.DATA_DIR).replace("\\", "/"), "migrate/inbox")
        sh = _read_lf(INSTALL_SH)
        self.assertIn('INSTALL_DIR="/opt/beammp-server"', sh)
        self.assertIn('DATA_DIR="$INSTALL_DIR/.easyserver"', sh)
        self.assertIn('DIR="/opt/beammp-server"; SVC="beammp-server"', helper_text())

    def test_installer_flag(self):
        sh = _read_lf(INSTALL_SH)
        parser = sh[sh.index("# ---- parse flags"):sh.index("# ---- become root")]
        self.assertIn('    --import) [[ -n "${2:-}" ]] || { echo "--import needs the folder of your old BeamMP server"; exit 1; }\n'
                      '              OPT_IMPORT=$(readlink -f -- "$2") || { echo "No such folder: $2"; exit 1; }; shift 2;;', parser)
        self.assertIn('OPT_IMPORT=""', sh[:sh.index("usage() {")])
        self.assertIn("  --import DIR       Bring in a BeamMP server you already run (see the dashboard after install)\n", sh)
        start = sh.index('step "Starting the server"')
        run = sh.index('"$HELPER" import "$OPT_IMPORT" || warn "The import didn\'t work - try again later with: sudo beammp import DIR"')
        self.assertLess(start, run)
        self.assertLess(run, sh.index("All done!"))
        self.assertIn('if [[ -n "$OPT_IMPORT" ]]; then', sh[start:run])
        self.assertIn("    Already run a BeamMP server here? sudo beammp import /path/to/it\n", sh[sh.index("All done!"):])
        self.assertNotIn("OPT_IMPORT", sh[sh.index("configure() {"):sh.index("has_battery()")])

    @unittest.skipUnless(BASH, "needs bash")
    def test_helper_parses(self):
        # bash -n linux/install.sh does not look inside the quoted heredoc: check the command it writes too
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "beammp")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(helper_text())
        for f in (p, INSTALL_SH):
            if f == INSTALL_SH:
                f = os.path.join(d, "install.sh")
                with open(f, "w", encoding="utf-8", newline="\n") as o:
                    o.write(_read_lf(INSTALL_SH))
            r = subprocess.run([BASH, "-n", f.replace("\\", "/")], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)


class _Pack(unittest.TestCase):
    # Put in front of the packer: it now runs "as root", and the files whose numbers are in ES_THEIRS belong to
    # another account (ES_THEIRS: only that account can read them; ES_THEIRS_PUBLIC: everybody can).
    AS_ROOT = r'''
import os
os.geteuid = lambda: 0
_fstat, _dirs = os.fstat, globals().get("V", {})
_theirs = {int(x) for x in os.environ.get("ES_THEIRS", "").split(",") if x}
_public = {int(x) for x in os.environ.get("ES_THEIRS_PUBLIC", "").split(",") if x}
class _St:
    def __init__(self, st, mode): self._st, self.st_uid, self.st_mode = st, st.st_uid + 4242, mode
    def __getattr__(self, k): return getattr(self._st, k)
def _fake_fstat(fd):
    st = os.stat(_dirs[fd]) if fd in _dirs else _fstat(fd)
    if st.st_ino in _theirs: return _St(st, st.st_mode & ~0o004)
    if st.st_ino in _public: return _St(st, st.st_mode | 0o004)
    return st
os.fstat = _fake_fstat
'''

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="es-pack-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def hard_links(self, pack):
        """(final pass) pack(root, pre, env) runs the packer. A hard link is a regular file, and O_NOFOLLOW does not
        stop it: read as root, a second name for a file of another account that the folder's owner could not
        read himself is left out. His own hard-linked files (two servers sharing their mods) still come along."""
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        ino = {}
        for n, text in (("secret.bin", "SECRET-CONTENT-ONE"), ("secret2.bin", "SECRET-CONTENT-TWO"), ("public.lua", "-- for everybody")):
            with open(os.path.join(outside, n), "w") as f:
                f.write(text)
            ino[n] = str(os.stat(os.path.join(outside, n)).st_ino)
        root = old_server(os.path.join(self.tmp, "old"))
        os.link(os.path.join(outside, "secret.bin"), os.path.join(root, "Resources", "Client", "pack.zip"))
        os.link(os.path.join(outside, "secret2.bin"), os.path.join(root, "Resources", "Server", "Race", "data.bin"))
        os.link(os.path.join(outside, "public.lua"), os.path.join(root, "Resources", "Server", "Race", "shared.lua"))
        os.link(os.path.join(root, "Resources", "Client", "a.zip"), os.path.join(outside, "a-in-my-other-server.zip"))
        env = dict(os.environ, ES_THEIRS=ino["secret.bin"] + "," + ino["secret2.bin"], ES_THEIRS_PUBLIC=ino["public.lua"])
        before = tree_state(root)
        r = pack(root, self.AS_ROOT, env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"SECRET-CONTENT", r.stdout)
        self.assertNotIn(b"SECRET-CONTENT", r.stderr)
        self.assertIn(b"Skipped (a hard link to another account's file): Resources/Client/pack.zip", r.stderr)
        self.assertIn(b"Skipped (a hard link to another account's file): Resources/Server/Race/data.bin", r.stderr)
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(r.stdout)).namelist()),
                         sorted(self.expected() + ["Resources/Server/Race/shared.lua"]))
        self.assertEqual(tree_state(root), before)
        # as root with nothing of another account in the folder: every hard-linked file is packed
        r = pack(root, self.AS_ROOT, dict(os.environ, ES_THEIRS="", ES_THEIRS_PUBLIC=""))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"Skipped (a hard link", r.stderr)
        self.assertIn("Resources/Client/pack.zip", zipfile.ZipFile(io.BytesIO(r.stdout)).namelist())
        # not root (the account that typed sudo reads with its own rights): the system already decided what it may read
        r = pack(root, "", env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"Skipped (a hard link", r.stderr)
        # the same for ServerConfig.toml itself
        cfg = os.path.join(root, "ServerConfig.toml")
        os.remove(cfg)
        os.link(os.path.join(outside, "secret.bin"), cfg)
        r = pack(root, self.AS_ROOT, env)
        self.assertEqual((r.returncode, r.stdout), (1, b""), r.stderr)
        self.assertIn(b"ServerConfig.toml is a hard link to another account's file.", r.stderr)
        self.assertNotIn(b"SECRET-CONTENT", r.stderr)

    def check_zip(self, data, res="Resources"):
        """What a packed zip holds, and that the dashboard's importer reads it as the right server."""
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertIsNone(z.testzip())
        self.assertTrue(z.comment.startswith(b"from: "), z.comment)
        path = os.path.join(self.tmp, "import-20261201-120000.zip")
        with open(path, "wb") as f:
            f.write(data)
        if "main" not in D.INSTANCES:
            D.load_servers()
        D.use_server("main")
        with mock.patch.object(D, "listening", lambda port: (False, False)), \
                mock.patch.object(D, "win_server_pids", lambda max_age=3: {}), \
                mock.patch.object(D, "plugin_catalog", lambda: []):
            with D.MigrateZip(path) as src:
                pv, _ = D.migrate_preview(src, "new")
        self.assertEqual([m["name"] for m in pv["mods"]], ["a.zip"])
        self.assertEqual(sorted(p["folder"] for p in pv["plugins"]), ["EasyServerStats", "Race"] if any(
            n.startswith(res + "/Server/EasyServerStats/") for n in z.namelist()) else ["Race"])
        self.assertIs(pv["authkey"], True)
        no_key(self, pv)
        self.assertEqual(D.migrate_inbox_from(path), z.comment.decode()[6:].strip()[:200])
        return sorted(z.namelist())

    def expected(self, res="Resources"):
        return sorted(["ServerConfig.toml", res + "/Client/a.zip", res + "/Server/Race/main.lua",
                       res + "/Server/Race/lua/util.lua", res + "/Server/loose.lua"])


@unittest.skipUnless(POSIX_FD and not D.IS_WIN, "the packer runs on Linux (it needs dir_fd and O_NOFOLLOW)")
class Packer(_Pack):
    """The packer for real, on a folder with links, a FIFO and a custom ResourceFolder (spec 12, WP3)."""

    def run_pack(self, folder, timeout=60, pre="", env=None):
        r = subprocess.run([sys.executable, "-I", "-", folder], input=(pre + pack_text()).encode(), capture_output=True,
                           timeout=timeout, cwd="/", env=env)
        return r

    def test_hard_links_as_root(self):
        self.hard_links(lambda root, pre, env: self.run_pack(root, pre=pre, env=env))

    def test_single_quoted_resource_folder(self):
        root = old_server(os.path.join(self.tmp, "old"), res="Resources")
        old_server(root, res="MyRes")
        cfg = os.path.join(root, "ServerConfig.toml")
        with open(cfg) as f:
            t = f.read()
        with open(cfg, "w") as f:
            f.write(t.replace('ResourceFolder = "MyRes"', "ResourceFolder = 'MyRes'"))
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check_zip(r.stdout, res="MyRes"), self.expected("MyRes"))

    def test_only_the_allowed_parts_no_links_no_fifo(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(os.path.join(outside, "dir"))
        with open(os.path.join(outside, "secret.txt"), "w") as f:
            f.write("SECRET-CONTENT-OUTSIDE")
        with open(os.path.join(outside, "dir", "x.lua"), "w") as f:
            f.write("SECRET-CONTENT-DIR")
        root = old_server(os.path.join(self.tmp, "old"), res="Resources")    # not the ResourceFolder: not packed
        old_server(root, res="MyRes")                                # (its ServerConfig.toml says MyRes)
        os.symlink(os.path.join(outside, "secret.txt"), os.path.join(root, "MyRes", "Client", "link.zip"))
        os.symlink(os.path.join(outside, "dir"), os.path.join(root, "MyRes", "Server", "Race", "data"))
        os.symlink(os.path.join(outside, "dir"), os.path.join(root, "MyRes", "Server", "Linked"))
        os.symlink("/etc/shadow", os.path.join(root, "MyRes", "Server", "Race", "shadow.lua"))
        os.mkfifo(os.path.join(root, "MyRes", "Server", "Race", "pipe.lua"))
        os.mkfifo(os.path.join(root, "MyRes", "Client", "pipe.zip"))
        before = tree_state(root)
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"SECRET-CONTENT", r.stdout)
        self.assertNotIn(b"SECRET-CONTENT", r.stderr)
        self.assertNotIn(b"TESTKEY", r.stderr)                       # progress lines never show file contents
        self.assertIn(b"Packing 1 mods, 1 plugins...", r.stderr)
        names = self.check_zip(r.stdout, res="MyRes")
        self.assertEqual(names, self.expected("MyRes"))
        self.assertEqual(zipfile.ZipFile(io.BytesIO(r.stdout)).comment, ("from: " + root).encode())
        self.assertEqual(tree_state(root), before, "the old folder is only read")

    def test_a_config_that_is_a_link_or_too_big(self):
        root = old_server(os.path.join(self.tmp, "old"))
        cfg = os.path.join(root, "ServerConfig.toml")
        os.rename(cfg, os.path.join(self.tmp, "real.toml"))
        os.symlink(os.path.join(self.tmp, "real.toml"), cfg)
        r = self.run_pack(root)
        self.assertEqual((r.returncode, r.stdout), (1, b""))
        os.remove(cfg)
        with open(cfg, "w") as f:
            f.write("#" * (256 * 1024 + 1))
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"ServerConfig.toml is too large", r.stderr)

    def test_resources_folder_is_a_link(self):
        outside = old_server(os.path.join(self.tmp, "elsewhere"))
        root = os.path.join(self.tmp, "old")
        os.makedirs(root)
        shutil.copy(os.path.join(outside, "ServerConfig.toml"), root)
        os.symlink(os.path.join(outside, "Resources"), os.path.join(root, "Resources"))
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(r.stdout)).namelist(), ["ServerConfig.toml"])

    def test_a_parent_that_is_a_link_is_not_followed(self):
        # (review) readlink -f gave a link-free path; a parent swapped for a link before the open is refused
        real = old_server(os.path.join(self.tmp, "real", "old"))
        os.symlink(os.path.join(self.tmp, "real"), os.path.join(self.tmp, "swapped"))
        r = self.run_pack(os.path.join(self.tmp, "swapped", "old"))
        self.assertEqual((r.returncode, r.stdout), (1, b""), r.stderr)
        self.assertEqual(self.run_pack(real).returncode, 0)

    def test_odd_names_and_dates_do_not_stop_it(self):
        root = old_server(os.path.join(self.tmp, "old"))
        with open(os.path.join(root, "Resources", "Client").encode() + b"/bad\xff.zip", "wb") as f:
            f.write(client_mod())
        os.utime(os.path.join(root, "Resources", "Server", "Race", "main.lua"), (7258118400, 7258118400))
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"Skipped (unreadable name): Resources/Client/bad", r.stderr)
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(r.stdout)).namelist()), self.expected())

    def test_bad_resource_folder_falls_back(self):
        root = old_server(os.path.join(self.tmp, "old"))
        cfg = os.path.join(root, "ServerConfig.toml")
        with open(cfg) as f:
            t = f.read()
        with open(cfg, "w") as f:
            f.write(t.replace('ResourceFolder = "Resources"', 'ResourceFolder = "../etc"'))
        r = self.run_pack(root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(zipfile.ZipFile(io.BytesIO(r.stdout)).namelist()), self.expected())


@unittest.skipUnless(D.IS_WIN and not POSIX_FD, "the packer's choices, on Windows CI (Linux runs the real thing: Packer)")
class PackerOnWindows(_Pack):
    """Windows has no dir_fd: folders are stood in for by numbers, so what the packer picks and the zip it writes
    (to a pipe) are still checked here. Links and FIFOs are only checked by Packer on Linux.
    The packer runs without -I here (install.sh uses -I): so this second Python loads the test guard too, which
    refuses text from standard input in a program that does not load it (tests/testguard.py)."""

    SHIM = r'''
import os, sys
real_open, real_close, real_scandir = os.open, os.close, os.scandir
V = {}
def fopen(path, flags, mode=0o777, *, dir_fd=None):
    if dir_fd is None and path == "/" and os.environ.get("ES_FAKE_ROOT"):
        path = os.environ["ES_FAKE_ROOT"]
    if dir_fd is not None:
        path = os.path.join(V[dir_fd], path)
    if os.path.islink(path):
        raise OSError(40, "Too many levels of symbolic links", path)
    if os.path.isdir(path):
        n = 100000 + len(V) * 7 + 1
        while n in V: n += 1
        V[n] = path
        return n
    return real_open(path, os.O_RDONLY | os.O_BINARY)
def fclose(fd):
    if fd in V: V.pop(fd)
    else: real_close(fd)
os.open, os.close = fopen, fclose
os.scandir = lambda p=".": real_scandir(V[p] if isinstance(p, int) else p)
'''

    def test_what_is_packed(self):
        root = old_server(os.path.join(self.tmp, "old"), res="Resources")
        old_server(root, res="MyRes")
        before = tree_state(root)
        r = subprocess.run([sys.executable, "-", root], input=(self.SHIM + pack_text()).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"Packing 1 mods, 1 plugins...", r.stderr)
        self.assertNotIn(b"TESTKEY", r.stderr)
        self.assertEqual(self.check_zip(r.stdout, res="MyRes"), self.expected("MyRes"))
        self.assertEqual(tree_state(root), before)
        info = zipfile.ZipFile(io.BytesIO(r.stdout)).getinfo("MyRes/Client/a.zip")
        self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        self.assertTrue(info.flag_bits & 0x08, "written to a pipe: sizes after the data")

    def test_hard_links_as_root(self):
        self.hard_links(lambda root, pre, env: subprocess.run(
            [sys.executable, "-", root], input=(self.SHIM + pre + pack_text()).encode(), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=60, env=env))

    def test_single_quoted_resource_folder(self):
        root = old_server(os.path.join(self.tmp, "old"), res="Resources")
        old_server(root, res="MyRes")
        cfg = os.path.join(root, "ServerConfig.toml")
        with open(cfg) as f:
            t = f.read()
        with open(cfg, "w") as f:
            f.write(t.replace('ResourceFolder = "MyRes"', "ResourceFolder = 'MyRes'"))
        r = subprocess.run([sys.executable, "-", root], input=(self.SHIM + pack_text()).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check_zip(r.stdout, res="MyRes"), self.expected("MyRes"))

    def test_from_root_and_odd_dates(self):
        # (review) the folder is opened from "/" step by step ("/" stands for the test folder here), and a file
        # dated after 2107 (zip dates end there) or before 1980 no longer stops the whole pack
        root = old_server(os.path.join(self.tmp, "old"))
        os.utime(os.path.join(root, "Resources", "Server", "Race", "main.lua"), (7258118400, 7258118400))   # 2200
        os.utime(os.path.join(root, "Resources", "Client", "a.zip"), (86400, 86400))                       # 1970
        r = subprocess.run([sys.executable, "-", "/old"], input=(self.SHIM + pack_text()).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                           env=dict(os.environ, ES_FAKE_ROOT=self.tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check_zip(r.stdout), self.expected())
        z = zipfile.ZipFile(io.BytesIO(r.stdout))
        self.assertEqual(z.comment, b"from: /old")
        self.assertLessEqual(z.getinfo("Resources/Server/Race/main.lua").date_time[0], 2100)
        self.assertEqual(z.getinfo("Resources/Client/a.zip").date_time[0], 1980)


@unittest.skipUnless(BASH, "needs bash")
class ImportCommand(unittest.TestCase):
    """The "import)" branch of the beammp command, run with stand-ins for setpriv and sudo (spec 12, F22)."""

    FAKE_SETPRIV = ('#!/usr/bin/env bash\n'
                    'while [[ $# -gt 0 && "$1" != -- ]]; do shift; done; shift\n'
                    '[[ -n "${FAKE_UNREADABLE:-}" && "$1" == test ]] && exit 1\n'
                    'exec "$@"\n')

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="es-imp-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.fake("setpriv", self.FAKE_SETPRIV)
        self.fake("sudo", "#!/usr/bin/env bash\necho SUDO-CALLED; exit 99\n")
        b = helper_text()
        for old, new in (('DIR="/opt/beammp-server"; SVC=', 'DIR="$ES_TEST_DIR"; SVC='),
                         ('[[ $EUID -eq 0 ]] || exec sudo "$0" import "$@"', '[[ 0 -eq 0 ]] || exec sudo "$0" import "$@"'),
                         # the helper's fixed program folders would hide the fakes in self.bin
                         ("\nexport PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n", "\n")):
            self.assertEqual(b.count(old), 1, old)
            b = b.replace(old, new)
        self.helper = os.path.join(self.tmp, "beammp")
        with open(self.helper, "w", encoding="utf-8", newline="\n") as f:
            f.write(b)
        self.es = os.path.join(self.tmp, "es")
        os.makedirs(os.path.join(self.es, ".easyserver"))
        self.old = old_server(os.path.join(self.tmp, "old"))

    def fake(self, name, text):
        p = os.path.join(self.bin, name)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(p, 0o755)

    def run_import(self, *args, env=None, python=None):
        if python:
            # a stand-in python3 for the packer: the real one is only used where it can run (Linux)
            self.fake("python3", python)
        e = {k: v for k, v in os.environ.items() if k not in ("SUDO_USER", "FAKE_UNREADABLE")}
        e.update(env or {})
        script = ('export PATH="$(cd "$1" && pwd):$PATH"; export ES_TEST_DIR="$(readlink -f -- "$2")"; shift 2\n'
                  'bash "$0" "$@"')
        posix = lambda p: p.replace("\\", "/")
        r = subprocess.run([BASH, "-c", script, posix(self.helper), posix(self.bin), posix(self.es)] + [posix(a) for a in args],
                           capture_output=True, text=True, timeout=120, env=e)
        return r

    def inbox(self):
        d = os.path.join(self.es, ".easyserver", "migrate", "inbox")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_a_failing_packer_leaves_nothing(self):
        before = tree_state(self.old)
        r = self.run_import("import", self.old, python="#!/usr/bin/env bash\ncat >/dev/null; echo packer-broke >&2; exit 1\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Nothing was imported.", r.stdout)
        self.assertNotIn("Ready.", r.stdout)
        self.assertNotIn("SUDO-CALLED", r.stdout)
        self.assertEqual(self.inbox(), [], "no .part and no zip left")
        self.assertEqual(tree_state(self.old), before)

    def test_wrong_folders(self):
        r = self.run_import("import")
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "Usage: sudo beammp import /path/to/your/old/server"))
        r = self.run_import("import", self.old, self.old)
        self.assertEqual(r.returncode, 1)
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        r = self.run_import("import", empty)
        self.assertEqual(r.returncode, 1)
        self.assertIn("No ServerConfig.toml in", r.stdout)
        inside = old_server(os.path.join(self.es, "servers", "s2"))
        r = self.run_import("import", inside)
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "That's the server EasyServer already runs."))
        with open(os.path.join(self.es, "ServerConfig.toml"), "w") as f:
            f.write(CFG)
        r = self.run_import("import", self.es)
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "That's the server EasyServer already runs."))
        self.assertEqual(self.inbox(), [])

    @unittest.skipUnless(POSIX_FD and not D.IS_WIN, "the real packer runs on Linux")
    def test_packed_into_the_inbox(self):
        import getpass
        os.symlink("/etc/shadow", os.path.join(self.old, "Resources", "Server", "Race", "shadow.lua"))
        before = tree_state(self.old)
        me = getpass.getuser()
        cases = [({"SUDO_USER": me}, False), ({}, False)]
        if me != "root":                                             # SUDO_USER=root is read as root without a note
            cases.append(({"SUDO_USER": me, "FAKE_UNREADABLE": "1"}, True))
        for env, root_note in cases:
            for n in self.inbox():
                os.remove(os.path.join(self.es, ".easyserver", "migrate", "inbox", n))
            r = self.run_import("import", self.old, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Ready. Open the dashboard -> Servers -> Import a BeamMP server", r.stdout)
            self.assertEqual("can't read that folder, so it is read as root" in r.stdout, root_note)
            names = self.inbox()
            self.assertEqual(len(names), 1, names)
            self.assertTrue(D.MIGRATE_INBOX_RE.fullmatch(names[0]), names)
            p = os.path.join(self.es, ".easyserver", "migrate", "inbox", names[0])
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(p)).st_mode & 0o777, 0o700)
            with zipfile.ZipFile(p) as z:
                self.assertNotIn("Resources/Server/Race/shadow.lua", z.namelist())
                self.assertEqual(sorted(z.namelist()), _Pack.expected(self))
            self.assertEqual(D.migrate_inbox_from(p), os.path.realpath(self.old))
            self.assertEqual(tree_state(self.old), before)
            time.sleep(1.1)                                          # the next zip gets another second in its name


class WindowsInstallerStop(unittest.TestCase):
    """Updating or removing EasyServer stops only its own BeamMP servers (D9, F9, F24)."""

    def setUp(self):
        self.src = _read_lf(INSTALL_PS1)

    def function_text(self, name):
        m = re.search(r"(?m)^function %s\b[^\n]*\{" % re.escape(name), self.src)
        self.assertTrue(m, name)
        depth, i = 0, m.end() - 1
        while True:
            if self.src[i] == "{":
                depth += 1
            elif self.src[i] == "}":
                depth -= 1
                if depth == 0:
                    return self.src[m.start():i + 1]
            i += 1

    def test_text(self):
        f = self.function_text("Stop-OwnServer")
        self.assertIn("$exe = Join-Path $dir 'BeamMP-Server.exe'", f)
        self.assertIn("$p = $_.Path", f)
        self.assertIn("ExecutablePath", f)                          # (review) Path can be empty: CIM is asked then
        self.assertIn("$p -and ($p -ieq $exe)", f)
        self.assertIn("} | Stop-Process -Force", f)
        code = "\n".join(l for l in self.src.splitlines() if not l.lstrip().startswith("#"))
        # no other line stops BeamMP servers by name alone
        self.assertEqual(code.count("Get-Process -Name 'BeamMP-Server'"), 1)
        self.assertIn("Stop-OwnServer $dir", self.function_text("Download-Server"))
        un = code[code.index("if ($Uninstall) {\n    $dir = Get-InstallDir"):code.index("\nif ($ResetLogin) {")]
        self.assertIn("    $dir = Get-InstallDir\n    Step 'Removing BeamMP EasyServer'\n    Stop-OwnServer $dir\n", un)
        self.assertIn("Write-Host '  Already run a BeamMP server on this PC? Dashboard -> Servers -> Import a BeamMP server.'", code)
        with open(INSTALL_PS1, "rb") as fh:
            fh.read().decode("ascii")                                # Windows PowerShell 5.1 reads it in the local code page

    @unittest.skipUnless(D.IS_WIN and shutil.which("powershell.exe"), "Windows PowerShell")
    def test_only_our_exe_is_stopped(self):
        d = tempfile.mkdtemp(prefix="es-stop-")
        self.addCleanup(shutil.rmtree, d, True)
        script = os.path.join(d, "t.ps1")
        body = self.function_text("Stop-OwnServer") + r'''
$ErrorActionPreference = 'Stop'                                 # as in install.ps1
$script:Stopped = @()
function Get-Process { param($Name, $ErrorAction)
    [pscustomobject]@{ Id = 1; Path = 'C:\EsTest-NotThere\BeamMP-Server.exe' }
    [pscustomobject]@{ Id = 2; Path = 'D:\Games\Old\BeamMP-Server.exe' }
    [pscustomobject]@{ Id = 3; Path = 'c:\estest-notthere\beammp-server.EXE' }
    [pscustomobject]@{ Id = 4; Path = $null }
    [pscustomobject]@{ Id = 5; Path = 'C:\EsTest-NotThere\servers\s2\BeamMP-Server.exe' }
    [pscustomobject]@{ Id = 6; Path = $null }
    [pscustomobject]@{ Id = 7; Path = $null }
    [pscustomobject]@{ Id = 8; Path = $null } }
function Get-CimInstance { param([Parameter(Position = 0)]$ClassName, $Filter)
    if ($Filter -eq 'ProcessId=8') { throw 'no CIM' }
    if ($Filter -eq 'ProcessId=6') { [pscustomobject]@{ ExecutablePath = 'C:\EsTest-NotThere\BeamMP-Server.exe' } }
    elseif ($Filter -eq 'ProcessId=7') { [pscustomobject]@{ ExecutablePath = 'D:\Games\Old\BeamMP-Server.exe' } } }
function Stop-Process { param([Parameter(ValueFromPipeline = $true)]$InputObject, [switch]$Force)
    process { $script:Stopped += $InputObject.Id } }
Stop-OwnServer 'C:\EsTest-NotThere'
@{ stopped = @($script:Stopped) } | ConvertTo-Json -Compress
'''
        with open(script, "w", encoding="ascii") as f:
            f.write(body)
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script],
                           capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1])["stopped"], [1, 3, 6])



class ImportCard(unittest.TestCase):
    """The page side (WP4, spec 8): the card on the Servers page, built into webui.html. Static checks - the
    card itself was clicked through by hand on Windows (folder -> preview -> Import -> result)."""
    UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "ui")
    STRINGS = [
        "Import a BeamMP server",
        "Already run a BeamMP server? Bring it into EasyServer. You see everything that will be imported before anything "
        "changes. Your old server folder is not changed.",
        "Folder of your old server", "Look at this folder", "Find servers on this computer", "Looking for BeamMP servers…",
        "No BeamMP server folders found. Type the path of the folder that holds ServerConfig.toml.", "Use this one",
        "Upload a .zip instead", "Upload a .zip of the server folder",
        "Importing from a folder only works from your home network. Upload a .zip instead.",
        "On the server computer, run this command, then press Check again:", "Check again",
        "On your Mac, right-click your server folder in Finder and choose Compress. Then upload the .zip here.",
        "Waiting to be imported", "Sent with beammp import", "Uploading…", "Reading the server…",
        "This is what will be imported", "Where to", "As a new server",
        "Into the selected server (its settings are replaced - a backup is made first)",
        "You already have 20 servers - that's the limit.", "Settings that will be taken over", "Not taken over",
        "Found - it will be saved encrypted.", "Not found in ServerConfig.toml - add it later under Config → AuthKey.",
        "Take over the AuthKey",
        "Don't run your old server with the same AuthKey at the same time - BeamMP refuses one of them.",
        "Take over the mods", "Every mod is virus-checked before it is added.", "already there - yours is kept",
        "Server plugins run their own code on this computer. Only tick the ones you trust.",
        "I trust the authors of the plugins I ticked",
        "Imported plugins arrive turned off. Turn them on under Mods → Server plugins.", "Skipped", "Space needed",
        "There isn't enough free space on this computer for this import.", "Start it when the import is done",
        "Your old server folder is not changed.", "Importing…", "Checking mods for viruses…",
        "Putting everything in place…", "Starting the server…", "Import finished.", "The import stopped.",
        "Manage this server", "How things were before is saved as a backup:",
        "Your Mac's EasyServer has a 20 GB disk, so it can import a server with up to a few GB of mods.",
        "There is an AuthKey line, but it couldn't be read (it needs \"quotes\").",
        "This replaces the AuthKey this server has now. The backup can't bring the old key back.",
        "{} mod, {}", "{} mods, {}", "{} file skipped", "{} files skipped", "{} files, {} Lua files, {}",
        "Import \"{}\" as a new server on port {}?",
        "Import into \"{}\"?", "Its settings are replaced. A backup of how it is now is made first.",
        "Imported {} mod.", "Imported {} mods.", "{} mod was blocked by the virus check.",
        "{} mods were blocked by the virus check.",
        # (final pass) these three never reached the translation list: a heading right after a plain <h3>, and a
        # placeholder whose backslash the tool dropped (it listed "For example D:BeamMP-Server", which is never shown)
        "Server plugins", "For example D:\\BeamMP-Server",
        # (final pass) the Docker version: its key store is not encrypted, and a key from the hosting panel stays
        "Found - it will be saved.", "Your AuthKey is set in the hosting panel.",
    ]

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def card(self):
        p = self.src("pages.jsx")
        return p[p.index("function ImportServer("):p.index("export function Servers(")]

    def test_strings_found_by_the_translation_tool(self):
        """Every text of spec 11.1 is one whole sentence tools/i18n.py finds (R7), so the release's translation
        step gets it."""
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(self.UI)), "tools"))
        import i18n
        self.assertEqual([t for t in self.STRINGS if t not in i18n.keys], [])

    def test_webui_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for t in ("Import a BeamMP server", "Look at this folder", "I trust the authors of the plugins I ticked",
                  "/api/migrate/upload?name=", "sudo beammp import /path/to/your/old/server"):
            self.assertIn(t, page)

    def test_owner_only_under_add_server(self):
        """D1: right after Add a server, only for the owner (a moderator or admin never gets the card; the
        routes answer them 403 anyway)."""
        p = self.src("pages.jsx")
        servers = p[p.index("export function Servers("):]
        # 1.26: in a folded card of its own
        line = re.search(r'\n\s*\{\(S\(\)\.SESSION\.role === "owner" \|\| !S\(\)\.SESSION\.role\) && <Fold id="servers-import"[^\n]*<ImportServer [^\n]*\n', servers)
        self.assertIsNotNone(line)
        self.assertLess(servers.index("<AddServer "), line.start())
        self.assertLess(line.start(), servers.index("<AllComputers "))

    def test_calls_match_the_routes(self):
        """The card calls only the import routes, with actions the server knows; the poll is a GET (no activity
        log lines) and runs only while Import works."""
        c = self.card()
        self.assertEqual(sorted(set(re.findall(r'"(/api/[a-z/]+[?=a-z]*)', c))), ["/api/migrate", "/api/migrate/upload?name="])
        acts = set(re.findall(r'action: "([a-z_]+)"', c))
        self.assertEqual(acts, {"folder", "find", "inbox", "delete_inbox", "apply", "target", "cancel"})
        consts = D.Handler.post_migrate.__code__.co_consts
        for a in acts:
            self.assertTrue(any(a == k or (isinstance(k, tuple) and a in k) for k in consts), a)
        self.assertIn('fetch("/api/migrate/upload?name=" + encodeURIComponent(f.name), { method: "PUT", headers: '
                      '{ "X-ES-CSRF": CSRF, "X-ES-Server": SERVER }, body: f })', c)
        # 1.26: the poll rests while the tab is hidden
        self.assertIn("useEveryVisible(load, MIG_WORKING.includes(state) ? 2000 : 0, [state]);", c)
        working = re.search(r"const MIG_WORKING = (\[[^\]]*\]);", self.src("pages.jsx")).group(1)
        self.assertEqual(tuple(json.loads(working)), D.MIGRATE_WORKING)

    def test_apply_sends_what_the_check_reads(self):
        """Import posts every choice migrate_check_opts reads, with the preview's own target (the server refuses a
        target the preview wasn't made for)."""
        c = self.card()
        m = re.search(r'post\(\{ action: "apply", ([^}]*)\}', c)
        self.assertIsNotNone(m)
        keys = set(re.findall(r"(\w+):", m.group(1))) | set(re.findall(r"(?:^|,)\s*(\w+)\s*(?=,|$)", m.group(1)))
        self.assertEqual(keys, {"job", "target", "name", "port", "settings", "authkey", "mods", "plugins", "trust", "start"})
        self.assertIn("target: pv.target", m.group(1))
        job = {"preview": {"target": "main", "dash_name": "X", "authkey": True}, "_plugins": {"Race": []}}
        with mock.patch.object(D, "migrate_used_ports", return_value=set()), mock.patch.object(D, "CONTAINER", False), \
                mock.patch.object(D, "on_mac", return_value=False), mock.patch.dict(D.INSTANCES, {"main": mock.Mock()}):
            opts = D.migrate_check_opts(job, {"job": "j", "target": "main", "name": "X", "port": 30900, "settings": True,
                                              "authkey": True, "mods": True, "plugins": ["Race"], "trust": True,
                                              "start": False})
        self.assertEqual(set(opts), keys - {"job"})

    def test_preview_defaults_and_guards(self):
        """The ticks start from the server's suggestion (no plugin ticked, D10/D13), Import waits for the trust tick
        and for enough space, and the AuthKey is never an input on this card - only found / not found."""
        c = self.card()
        self.assertIn('setO(job && state === "preview" ? { ...job.defaults } : null)', c)
        self.assertIn("disabled={!!busy || noRoom || (o.plugins.length > 0 && !o.trust)}", c)
        self.assertIn("disabled={p.own || p.too_big}", c)
        self.assertNotIn('type="password"', c)
        self.assertIn('{!d.container && <label className="toggle"', c)       # Docker: only into main (no new servers)
        self.assertIn('disabled={!!d.container} onChange={set("port")}', c)  # Docker: the panel's port

    def test_no_text_the_translation_tool_misses(self):
        """(final pass) tools/i18n.py does not see text right after a tag without attributes (<h3>Text</h3>), and it
        drops the backslash of a "..." attribute. The card writes such texts as {"..."}; the few plain headings
        left are words other pages already give the tool."""
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(self.UI)), "tools"))
        import i18n
        c = self.card()
        plain = set(re.findall(r"<(?:h2|h3|b|p|span|small|button|td|div)>([^<>{}]*[A-Za-z]{2}[^<>{}]*)<", c))
        self.assertEqual(sorted(t for t in plain if t.strip() not in i18n.keys), [])
        self.assertEqual(re.findall(r'(?:placeholder|title|aria-label|alt)="[^"]*\\[^"]*"', c), [])
        self.assertIn('placeholder={"For example D:\\\\BeamMP-Server"}', c)
        self.assertNotIn("For example D:BeamMP-Server", i18n.keys)
        self.assertEqual(c.count('<h3>{"Server plugins"}</h3>'), 2)

    def test_docker_authkey(self):
        """(final pass) with BEAMMP_AUTH_KEY set in the hosting panel the import never takes the old key
        (_migrate_authkey), so the preview shows no tick and no "this replaces the AuthKey" warning; and the Docker
        version's own key store is not encrypted, so it doesn't say "saved encrypted"."""
        c = self.card()
        self.assertIn("const panelKey = !!S().SESSION.authkey_from_panel;", c)
        key = c[c.index("<h3>AuthKey</h3>"):c.index("<h3>Mods</h3>")]
        self.assertTrue(key.split("\n")[1].strip().startswith(
            '{panelKey ? <p className="small">{"Your AuthKey is set in the hosting panel."}</p>'), key)
        self.assertIn(': pv.authkey ? <><p className="small">{d.container ? "Found - it will be saved." : '
                      '"Found - it will be saved encrypted."}</p>', key)
        self.assertLess(key.index("panelKey ?"), key.index('onChange={set("authkey")}'))
        self.assertLess(key.index("panelKey ?"), key.index("pv.authkey_replaces &&"))
        self.assertIn("authkey: !!o.authkey && !panelKey,", c)
        # what the page reads is what the server sends
        with open(os.path.join(os.path.dirname(self.UI), "dashboard.py"), encoding="utf-8") as f:
            py = f.read()
        self.assertIn('"authkey_from_panel": bool(sess) and AUTHKEY_FROM_PANEL', py)
        self.assertIn('"container": bool(CONTAINER), "lan": migrate_from_home(self.ip)', py)
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("Found - it will be saved.", page)

    def test_names_and_paths_not_translated(self):
        """R7: server, folder, mod names and paths are .mono, never run through the translator."""
        c = self.card()
        for expr in ("{x.file}", "{x.path}", "{job.label}", "{m.name}", "{p.folder}", "{s.path}", "{r.undo}", "{cmd}"):
            i = c.index(">" + expr)
            tag = c[c.rindex("<", 0, i):i]
            self.assertIn('className="mono', tag, expr)

    def test_search_place(self):
        self.assertIn('["servers", "Import a BeamMP server", "import existing old server move migrate folder bring in"]',
                      self.src("search-places.js"))

    def test_enter_waits_like_the_button(self):
        # (review) Enter in the folder box sent a second "folder" while the first one was still being read
        self.assertIn('if (e.key === "Enter" && path.trim() && !busy) post({ action: "folder"', self.card())


class ImportCardContract(_Base):
    """(review, WP4) Every field the card reads is one the dashboard really sends. The static checks above pass
    even when a field is misspelt on either side; the card then silently shows nothing (a port warning, a
    plugin's note, the undo backup name)."""

    def card(self):
        return ImportCard().card()

    def fields(self, var, text):
        return set(re.findall(r"(?<![\w.])%s\.(\w+)" % var, text))

    def between(self, text, start, end):
        i = text.index(start)
        return text[i:text.index(end, i)]

    def new_job(self, target="new"):
        files = {"srv/ServerConfig.toml": CFG, "srv/Resources/Client/a.zip": client_mod(),
                 "srv/Resources/Client/x/b.zip": client_mod(), "srv/Resources/Server/Race/main.lua": "x",
                 "srv/Resources/Server/EasyServerStats/main.lua": "x"}
        D.migrate_dirs()
        with D.MigrateZip(self.mkzip(files)) as src:
            return D.migrate_new_job("upload", "a.zip", src, "owner", target=target)

    def test_preview_and_choices(self):
        c = self.card()
        with mock.patch.dict(D.MIGRATE, {"job": None}):
            self.new_job()
            job = D.migrate_job_public()
        pv = job["preview"]
        self.assertTrue(pv["mods"] and pv["plugins"] and pv["skipped"] and pv["settings"] and pv["dropped"])
        self.assertEqual(self.fields("pv", c) - set(pv), set())
        self.assertEqual(self.fields("o", c) - set(job["defaults"]), set())
        self.assertEqual(self.fields("job", c) - set(job), set())
        preview = c[c.index("// 2. the preview"):]
        for var, rows in (("m", pv["mods"]), ("p", pv["plugins"])):
            self.assertEqual(self.fields(var, preview) - set(rows[0]), set(), var)
        self.assertEqual(self.fields("s", self.between(c, "pv.skipped.map(", "</details>")) - set(pv["skipped"][0]), set())
        self.assertEqual(self.fields("s", self.between(c, "pv.settings.map(", "</table>")) - set(pv["settings"][0]), set())
        self.assertEqual(self.fields("x", self.between(c, "pv.dropped.map(", "</details>")) - set(pv["dropped"][0]), set())

    def test_start_screen(self):
        c = self.card()
        h = types.SimpleNamespace(ip="127.0.0.1", sent=None)
        h.send = lambda code, body: setattr(h, "sent", body)
        with mock.patch.dict(D.MIGRATE, {"job": None}):
            D.Handler.get_migrate(h, {})
        self.assertEqual(self.fields("d", c) - set(h.sent), set())
        D.migrate_dirs()
        p = os.path.join(D.MIGRATE_INBOX, "import-20261201-120000.zip")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("ServerConfig.toml", CFG)
        self.addCleanup(D._migrate_drop, p)
        row = D.migrate_inbox()[0]
        self.assertEqual(self.fields("x", self.between(c, "inbox.map(", "</div>)}</div>}")) - set(row), set())
        home = self.mkdir({"Desktop/BeamMP-Server/ServerConfig.toml": CFG, "Desktop/BeamMP-Server/BeamMP-Server.exe": "MZ"})
        found = D.migrate_find([(os.path.join(home, "Desktop"), 3)])
        self.assertEqual(len(found), 1)
        self.assertEqual(self.fields("x", self.between(c, "found.map(", "</div>)}</div>")) - set(found[0]), set())

    def test_result(self):
        c = self.card()
        done = self.between(c, "// 4. finished", "// 2. the preview")
        with mock.patch.dict(D.MIGRATE, {"job": None}):
            job = self.new_job(target="main")
            job.update(state="checking", _cancel=types.SimpleNamespace(is_set=lambda: True, set=lambda: None))
            D.migrate_apply(job, {"target": "main", "name": "x", "port": 30814, "settings": True, "authkey": False,
                                  "mods": True, "plugins": [], "trust": False, "start": False})
        self.assertEqual(job["state"], "cancelled", job.get("error"))
        self.assertEqual(self.fields("r", done) - set(job["result"]), set())
        self.assertEqual(self.fields("b", done) - {"name", "reasons"}, set())          # mods_blocked rows
        self.assertEqual(self.fields("s", done) - {"name", "why"}, set())              # mods_skipped rows
        self.assertEqual(self.fields("p", done) - {"folder", "ok", "note"}, set())     # plugins rows
        with open(D.__file__, encoding="utf-8") as f:
            src = f.read()
        for row in ('res["mods_blocked"].append({"name": name, "reasons": ', 'res["mods_skipped"].append({"name": name, "why": ',
                    'res["plugins"].append({"folder": folder, "ok": True, "note": '):
            self.assertIn(row, src)

    def test_cancelled_says_it_once(self):
        # (review) a cancelled import showed "Import cancelled. Import cancelled." (the title and the result's note)
        done = self.between(self.card(), "// 4. finished", "// 2. the preview")
        self.assertIn('{" "}{state === "failed" ? (job.error !== "The import stopped." && job.error) : ok && r.note}', done)


if __name__ == "__main__":
    unittest.main()
