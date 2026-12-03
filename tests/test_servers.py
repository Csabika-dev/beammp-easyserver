"""Extra servers: /api/servers/create and /api/servers/delete, and create_instance().

The HTTP tests pin what the routes answered before create_instance() was pulled out of post_servers_create
(1.20 import, spec-120/import.md WP1 step 1): the same bodies must give the same answers, byte for byte.
They run on Linux (R8); ES_HTTP_TESTS=1 runs them on Windows too. The CreateInstance class has no HTTP and
runs everywhere.
"""
import json
import os
import re
import shutil
import threading
import unittest
from unittest import mock

import harness
from harness import D

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
ROUTER = " Remember to forward port %d (TCP + UDP) on your router for internet play."


def next_id():
    n = 2
    while "s%d" % n in D.INSTANCES or os.path.exists(os.path.join(D.SERVERS_DIR, "s%d" % n)):
        n += 1
    return "s%d" % n


def free_port(start=31000):
    used = {i.port() for i in D.INSTANCES.values()} | {D.APP.settings.get("port") if D.APP else None}
    p = start
    while p in used:
        p += 10
    return p


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def saved_servers():
    return json.loads(read_text(D.SERVERS_FILE))["servers"]


def read_cfg(iid):
    with open(os.path.join(D.SERVERS_DIR, iid, "ServerConfig.toml"), "rb") as f:
        return f.read()


class _Servers:
    """Removes every server a test made, so the rest of the suite sees only main."""

    def setUp(self):
        os.makedirs(D.DATA_DIR, exist_ok=True)
        if "main" not in D.INSTANCES:
            D.load_servers()
        with D.LOCK:
            self._before = set(D.INSTANCES)

    def tearDown(self):
        with D.LOCK:
            made = [i for i in D.INSTANCES if i not in self._before]
            for iid in made:
                D.INSTANCES.pop(iid, None)
        for iid in made:
            shutil.rmtree(os.path.join(D.SERVERS_DIR, iid), ignore_errors=True)
            harness.FAKE_SECRETS.pop("BEAMMP_AUTH_KEY_" + iid.upper(), None)
        D.save_servers()
        D.use_server("main")


@unittest.skipUnless(HTTP, "live tests run on Linux")
class CreateHttp(_Servers, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owner = harness.owner()

    def created_note(self):
        return "Server created." if D.IS_WIN else "Server created. "

    def test_create_fresh(self):
        iid, port = next_id(), free_port()
        st, body, _ = self.owner.call("/api/servers/create", {
            "name": "  Second \t  one ", "port": port, "max_players": 12, "map": "utah",
            "description": "about it", "private": False, "start": False})
        self.assertEqual(st, 200, body)
        self.assertEqual(body, {"ok": True, "id": iid, "note": self.created_note().strip() + ROUTER % port})
        data = D.toml_parse(read_cfg(iid).decode("utf-8"))[0]["General"]
        self.assertEqual((data["Name"], data["Port"], data["AuthKey"], data["MaxPlayers"], data["Map"],
                          data["Description"], data["Private"]),
                         ("Second one", port, "", 12, "/levels/utah/info.json", "about it", False))
        self.assertEqual(D.INSTANCES[iid].meta, {"name": "Second one", "autostart": True})
        saved = saved_servers()
        self.assertIn({"name": "Second one", "autostart": True, "id": iid}, saved)
        if D.IS_WIN:
            self.assertIn(b"\r\n", read_cfg(iid))
            self.assertTrue(os.path.isfile(os.path.join(D.SERVERS_DIR, iid, "Resources", "Server",
                                                        "EasyServerStats", "main.lua")))
        for sub in ("Client", "Client-disabled", "Quarantine"):
            self.assertTrue(os.path.isdir(os.path.join(D.SERVERS_DIR, iid, "Resources", sub)))

    def test_create_rules(self):
        main_port = D.INSTANCES["main"].port()
        dash = D.APP.settings.get("port")
        good = {"name": "Rules", "port": free_port(), "start": False}
        for change, code, msg in (
                ({"name": "   "}, 400, "Give the new server a name"),
                ({"port": "x"}, 400, "Port and max players must be numbers"),
                ({"max_players": "many"}, 400, "Port and max players must be numbers"),
                ({"port": 80}, 400, "Pick a port between 1024 and 65535"),
                ({"port": 70000}, 400, "Pick a port between 1024 and 65535"),
                ({"port": main_port}, 400, "Port %d is already used - every server needs its own port" % main_port),
                ({"port": dash}, 400, "Port %d is already used - every server needs its own port" % dash),
                ({"max_players": 101}, 400, "Max players must be between 1 and 100"),
                ({"map": "not_a_map"}, 400, "Pick a built-in map (map mods can be added after the server is created)"),
                ({"clone_from": "zz9"}, 400, "The server to copy doesn't exist any more")):
            st, body, _ = self.owner.call("/api/servers/create", dict(good, **change))
            self.assertEqual((st, body), (code, {"ok": False, "error": msg}), change)
        self.assertEqual(set(D.INSTANCES), self._before)

    def test_limit_20(self):
        fake = {"x%d" % n: D.Instance("x%d" % n, {"name": "x%d" % n}) for n in range(19)}
        with mock.patch.dict(D.INSTANCES, fake):
            st, body, _ = self.owner.call("/api/servers/create", {"name": "One too many", "port": free_port(), "start": False})
        self.assertEqual((st, body), (400, {"ok": False, "error": "That's a lot of servers - 20 is the limit"}))

    def test_create_clone(self):
        main = D.INSTANCES["main"]
        old = dict(main.meta)
        main.meta["limits"] = {"cpu_cores": 1.5}
        main.meta["restart"] = {"daily": "04:00"}
        try:
            iid, port = next_id(), free_port()
            st, body, _ = self.owner.call("/api/servers/create", {"name": "Copy", "port": port, "clone_from": "main",
                                                                  "max_players": 99, "start": False})
        finally:
            main.meta.clear()
            main.meta.update(old)
        self.assertEqual(st, 200, body)
        self.assertEqual(body["id"], iid)
        self.assertRegex(body["note"], r"^Server created\. Copied the settings, moderation, bans and messages from "
                         + re.escape(main.name) + r" \(\d+ files\)\." + re.escape(ROUTER % port) + "$")
        self.assertEqual(D.INSTANCES[iid].meta, {"name": "Copy", "autostart": True, "restart": {"daily": "04:00"},
                                                 "limits": {"cpu_cores": 1.5}})
        g = D.toml_parse(read_cfg(iid).decode("utf-8"))[0]["General"]
        main_g = D.toml_parse(read_text(main.CONFIG))[0]["General"]
        self.assertEqual((g["Name"], g["Port"], g["AuthKey"], g["MaxPlayers"], g["Map"]),
                         ("Copy", port, "", main_g["MaxPlayers"], main_g["Map"]))

    def test_create_authkey(self):
        iid, port = next_id(), free_port()
        st, body, _ = self.owner.call("/api/servers/create", {"name": "Keyed", "port": port, "start": False,
                                                              "authkey": " abcd-1234-efgh-5678 "})
        self.assertEqual((st, body), (200, {"ok": True, "id": iid, "note": self.created_note().strip() + ROUTER % port}))
        self.assertTrue(D.APP.secrets.has("BEAMMP_AUTH_KEY_" + iid.upper()))
        if not D.IS_WIN:
            self.assertEqual(harness.FAKE_SECRETS["BEAMMP_AUTH_KEY_" + iid.upper()], "abcd-1234-efgh-5678")
        self.assertIs(D.INSTANCES[iid].meta.get("has_authkey"), True)
        self.assertNotIn("abcd-1234", read_cfg(iid).decode("utf-8"))

        iid, port = next_id(), free_port()
        st, body, _ = self.owner.call("/api/servers/create", {"name": "Bad key", "port": port, "start": False,
                                                              "authkey": "short"})
        self.assertEqual((st, body), (200, {"ok": True, "id": iid, "note": self.created_note()
                                            + " The AuthKey looked wrong, so it wasn't saved."}))
        self.assertFalse(D.APP.secrets.has("BEAMMP_AUTH_KEY_" + iid.upper()))

    def test_delete(self):
        iid, port = next_id(), free_port()
        self.assertEqual(self.owner.call("/api/servers/create", {"name": "Goner", "port": port, "start": False})[0], 200)
        st, body, _ = self.owner.call("/api/servers/delete", {"id": iid, "confirm": "nope"})
        self.assertEqual((st, body), (400, {"ok": False, "error": "Type the server's name to confirm"}))
        st, body, _ = self.owner.call("/api/servers/delete", {"id": "main", "confirm": "Test server"})
        self.assertEqual((st, body), (400, {"ok": False, "error": "This server can't be deleted here"}))
        st, body, _ = self.owner.call("/api/servers/delete", {"id": iid, "confirm": " goner "})
        self.assertEqual((st, body), (200, {"ok": True, "note": "Goner was deleted."}))
        self.assertNotIn(iid, D.INSTANCES)
        self.assertFalse(os.path.exists(os.path.join(D.SERVERS_DIR, iid)))
        saved = saved_servers()
        self.assertNotIn(iid, [m["id"] for m in saved])

    def test_delete_forgets_the_tunnel_address_and_relay_port(self):
        iid, port = next_id(), free_port()
        self.assertEqual(self.owner.call("/api/servers/create", {"name": "Tunneled", "port": port, "start": False})[0], 200)
        old = {k: D.APP.settings.get(k) for k in ("tunnel_addrs", "relay_ports")}
        self.addCleanup(D.APP.settings.update, old)
        D.APP.settings.update({"tunnel_addrs": {iid: "a.gl.at.ply.gg:1234", "main": "b.gl.at.ply.gg:5"},
                               "relay_ports": {iid: 40001}})
        st, body, _ = self.owner.call("/api/servers/delete", {"id": iid, "confirm": "Tunneled"})
        self.assertEqual(st, 200, body)
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": "b.gl.at.ply.gg:5"})
        self.assertEqual(D.APP.settings.get("relay_ports"), {})
        # the next server may take the id again, and has no address of its own
        st, body, _ = self.owner.call("/api/servers/create", {"name": "Fresh", "port": port, "start": False})
        self.assertEqual(st, 200, body)
        self.assertEqual(next(i for i in D.INSTANCES.values() if i.name == "Fresh").id, iid)
        self.assertIsNone(D.tunnel_addr(D.INSTANCES[iid]))

    def test_delete_removes_its_appeals_and_reports(self):
        # 1.24.0 final pass: a new server that gets the id again must not show the old server's ban appeals or reports
        iid, port = next_id(), free_port()
        self.assertEqual(self.owner.call("/api/servers/create", {"name": "Appealed", "port": port, "start": False})[0], 200)
        paths = [os.path.join(D.DATA_DIR, "%s-%s.json" % (k, iid)) for k in ("appeals", "reports")]
        D.write_json(paths[0], {"v": 1, "codes": {}, "items": [{"id": "a1", "code": "ABCDEFGH", "name": "Mallory",
                                                               "t": D.now(), "state": "open", "who": "mallory_dc"}]})
        D.write_json(paths[1], [{"name": "Mallory", "t": D.now()}])
        st, body, _ = self.owner.call("/api/servers/delete", {"id": iid, "confirm": "Appealed"})
        self.assertEqual(st, 200, body)
        for p in paths:
            self.assertFalse(os.path.exists(p), p)
        st, body, _ = self.owner.call("/api/servers/create", {"name": "Fresh", "port": port, "start": False})
        self.assertEqual(st, 200, body)
        self.assertEqual(D.load_appeals(D.INSTANCES[iid])["items"], [])


class CreateInstance(_Servers, unittest.TestCase):
    """create_instance() on its own: both code paths (the Windows one is plain file work, so it runs on Linux too)."""

    TEXT = '[General]\nName = "Made"\nPort = 31555\nAuthKey = ""\nResourceFolder = "Resources"\n'

    def test_windows_path(self):
        iid = next_id()
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "control", side_effect=AssertionError("no helper")):
            got = D.create_instance("Made", 31555, self.TEXT, start=False, autostart=False)
        self.assertEqual(got, (iid, "Server created."))
        d = os.path.join(D.SERVERS_DIR, iid)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            self.assertTrue(os.path.isdir(os.path.join(d, sub)), sub)
        raw = read_cfg(iid)
        self.assertEqual(raw, self.TEXT.replace("\n", "\r\n").encode("utf-8"))
        main_lua = os.path.join(D.SERVER_DIR, "Resources", "Server", "EasyServerStats", "main.lua")
        with open(main_lua, "rb") as a, open(os.path.join(d, "Resources", "Server", "EasyServerStats", "main.lua"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(D.INSTANCES[iid].meta, {"name": "Made", "autostart": False})
        saved = saved_servers()
        self.assertIn({"name": "Made", "autostart": False, "id": iid}, saved)

    def test_linux_path(self):
        iid = next_id()
        calls = []

        def ctl(action, timeout=240, **kw):
            calls.append((action, kw))
            return harness.fake_control(action, timeout=timeout, **kw)
        with mock.patch.object(D, "IS_WIN", False), mock.patch.object(D, "control", ctl):
            got = D.create_instance("Made", 31555, self.TEXT, start=True, meta_extra={"limits": {"ram_mb": 512}})
        self.assertEqual(got, (iid, "Server created. "))
        self.assertEqual(calls, [("create-server", {"server": iid, "config": self.TEXT, "start": True})])
        self.assertEqual(D.INSTANCES[iid].meta, {"name": "Made", "autostart": True, "limits": {"ram_mb": 512}})

    def test_linux_failure(self):
        with mock.patch.object(D, "IS_WIN", False), \
                mock.patch.object(D, "control", lambda action, timeout=240, **kw: {"ok": False, "msg": "helper said no"}):
            with self.assertRaises(RuntimeError) as cm:
                D.create_instance("Made", 31555, self.TEXT, start=False)
        self.assertEqual(str(cm.exception), "helper said no")
        self.assertEqual(set(D.INSTANCES), self._before)

    def test_ids_that_settings_still_name_are_not_reused(self):
        """A deleted server's id named by a role reward, a tunnel address or a relay port: a new server must not
        inherit what was set up for the old one (security review of 1.23.0)."""
        first = next_id()
        old = {k: D.APP.settings.get(k) for k in ("tunnel_addrs", "relay_ports")}
        self.addCleanup(D.APP.settings.update, old)
        for setting in ({"tunnel_addrs": {first: "a.gl.at.ply.gg:1234"}}, {"relay_ports": {first: 40001}}, "reward"):
            D.APP.settings.update(old)
            rw = {"on": False, "rewards": [{"id": "ab12cd34", "kind": "joined", "server": first, "role": "123456789012345678"}]}
            with mock.patch.object(D, "IS_WIN", True), \
                    mock.patch.object(D, "rw_cfg", return_value=rw if setting == "reward" else {"rewards": []}):
                if setting != "reward":
                    D.APP.settings.update(setting)
                iid = D.create_instance("Made", 31555, self.TEXT, start=False)[0]
            self.assertNotEqual(iid, first, setting)
            with D.LOCK:
                D.INSTANCES.pop(iid, None)
            shutil.rmtree(os.path.join(D.SERVERS_DIR, iid), ignore_errors=True)
        D.APP.settings.update(old)
        with mock.patch.object(D, "IS_WIN", True):
            self.assertEqual(D.create_instance("Made", 31555, self.TEXT, start=False)[0], first, "free again")

    def test_forget_server_addresses(self):
        old = {k: D.APP.settings.get(k) for k in ("tunnel_addrs", "relay_ports")}
        self.addCleanup(D.APP.settings.update, old)
        D.APP.settings.update({"tunnel_addrs": {"s7": "a.gl.at.ply.gg:1", "s8": "b.gl.at.ply.gg:2"}, "relay_ports": {"s7": 1}})
        with mock.patch.object(D, "tunnel_addresses_changed") as changed:
            D.forget_server_addresses("s7")
            D.forget_server_addresses("s9")
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"s8": "b.gl.at.ply.gg:2"})
        self.assertEqual(D.APP.settings.get("relay_ports"), {})

    def test_limit(self):
        fake = {"x%d" % n: D.Instance("x%d" % n, {}) for n in range(20 - len(D.INSTANCES))}
        with mock.patch.dict(D.INSTANCES, fake), mock.patch.object(D, "IS_WIN", True):
            with self.assertRaises(D.CreateLimitError) as cm:
                D.create_instance("Made", 31555, self.TEXT, start=False)
        self.assertEqual(str(cm.exception), "That's a lot of servers - 20 is the limit")
        self.assertIsInstance(cm.exception, RuntimeError)

    def test_parallel_creates_get_their_own_ids(self):
        got, errs = [], []
        real_makedirs = os.makedirs

        def slow_makedirs(*a, **kw):
            threading.Event().wait(0.01)          # widen the window between picking the id and registering it
            return real_makedirs(*a, **kw)

        def one(n):
            try:
                got.append(D.create_instance("P%d" % n, 31600 + n, self.TEXT, start=False)[0])
            except Exception as e:            # noqa: BLE001 - reported below
                errs.append(e)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.os, "makedirs", slow_makedirs):
            ts = [threading.Thread(target=one, args=(n,)) for n in range(4)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(30)
        self.assertEqual(errs, [])
        self.assertEqual(len(set(got)), 4, got)


if __name__ == "__main__":
    unittest.main()
