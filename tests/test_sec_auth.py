"""Security review, login and roles: one spelling per API path (so the role tables can't be bypassed with
"_" or "-"), a brake on the owner-password question of "turn off two-step login", "home network only"
checked on every request, one definition of "home network", and no config compare across servers an
account can't see."""
import itertools
import os
import re
import shutil
import unittest
from unittest import mock

import harness
from harness import D, Client

UI_SRC = os.path.join(harness.ROOT, "dashboard", "ui", "src")
METHODS = ("get", "post", "put")


def handlers():
    """(method, tail) for every API handler of the dashboard, e.g. ("post", "plugins_install")."""
    out = []
    for name in dir(D.Handler):
        m, _, tail = name.partition("_")
        if m in METHODS and tail and callable(getattr(D.Handler, name)):
            out.append((m, tail))
    return out


def spellings(tail):
    """Every way to write a handler name as a path: each "_" as "/", "-" or "_"."""
    parts = tail.split("_")
    for seps in itertools.product("/-_", repeat=len(parts) - 1):
        yield "/api/" + parts[0] + "".join(s + p for s, p in zip(seps, parts[1:]))


def role_table_paths():
    return (D.MOD_GET | D.MOD_WRITE | D.VIEWER_WRITE | D.OWNER_WRITE | D.ADMIN_GET | set(D._PG_EXACT) | D.TEAM_ANY_SERVER)


class CanonicalPaths(unittest.TestCase):
    """No server needed: the rule itself."""

    def test_every_handler_has_exactly_one_path(self):
        hs = handlers()
        self.assertGreater(len(hs), 150)
        for m, tail in hs:
            ok = [p for p in spellings(tail) if D.api_handler_name(m.upper(), p) == m + "_" + tail]
            self.assertEqual(len(ok), 1, "%s_%s is reachable as %s" % (m, tail, ok))

    def test_aliases_of_owner_only_routes_are_not_routes(self):
        for p in ("/api/plugins_install", "/api/plugins-install", "/api/plugins_upload", "/api/servers_delete",
                  "/api/servers-delete", "/api/backups_restore", "/api/power_helper", "/api/2fa_disable",
                  "/api/2fa-disable", "/api/backups_download", "/api/health_report", "/api/power-offline",
                  "/api/players_profile", "/api/me_2fa/disable", "/api/Plugins/install", "/api//plugins/install",
                  "/api/plugins/install/", "/api/plugins%2finstall", "/api/plugins/install ", "/api/", "/api",
                  "/api/plugins/install\n", "/api/relay/check", "/api/relay_check", "/api/flood/status",
                  "/api/flood_status", "/api/plugins/__class__", "/api/_json"):
            for m in ("GET", "POST", "PUT"):
                self.assertIsNone(D.api_handler_name(m, p), p)

    def test_real_paths_still_work(self):
        self.assertEqual(D.api_handler_name("POST", "/api/plugins/install"), "post_plugins_install")
        self.assertEqual(D.api_handler_name("POST", "/api/2fa/disable"), "post_2fa_disable")
        self.assertEqual(D.api_handler_name("POST", "/api/me/2fa/begin"), "post_me_2fa_begin")
        self.assertEqual(D.api_handler_name("GET", "/api/relay-check"), "get_relay_check")
        self.assertEqual(D.api_handler_name("GET", "/api/flood-status"), "get_flood_status")
        self.assertEqual(D.api_handler_name("PUT", "/api/mods/upload"), "put_mods_upload")

    def test_every_path_in_the_role_tables_is_a_real_route(self):
        # a typo in a table (or an alias) would leave the real route with the default role
        for p in sorted(role_table_paths()):
            names = [D.api_handler_name(m.upper(), p) for m in METHODS]
            self.assertTrue(all(names), p)
            self.assertTrue(any(hasattr(D.Handler, n) for n in names), "no handler for " + p)

    def test_every_path_the_page_calls_is_a_real_route(self):
        public = {"/api/session", "/api/login", "/api/setup", "/api/teaminvite/info", "/api/teaminvite/accept",
                  "/api/discord/start", "/api/discord/finish"}
        found = set()
        for root, _, files in os.walk(UI_SRC):
            for fn in files:
                with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as f:
                    # a path in quotes; "https://discord.com/api/webhooks/..." is somebody else's API
                    found |= set(re.findall(r"""(?<![\w.])["'`](/api/[A-Za-z0-9_/\-]+)""", f.read()))
        if not found:
            self.skipTest("no page sources here")
        self.assertGreater(len(found), 100)
        for p in sorted(found - public):
            p = p.rstrip("/")                   # "/api/mods/" + action: the prefix alone is no route
            names = [D.api_handler_name(m.upper(), p) for m in METHODS]
            if not any(n and hasattr(D.Handler, n) for n in names):
                # a prefix the page adds a word to ("/api/mods/" + x): some real route must start with it
                self.assertTrue(any(D.api_handler_name(m.upper(), q) == m + "_" + t and q.startswith(p + "/")
                                    for m, t in handlers() for q in spellings(t)), "the page calls %s, which is no route" % p)


class HomeNetwork(unittest.TestCase):
    def test_one_definition(self):
        for ip in ("192.168.1.50", "10.0.0.3", "127.0.0.1", "::1", "::ffff:192.168.1.9", "169.254.3.4", "fe80::1"):
            self.assertTrue(D.ip_is_lan(ip), ip)
            self.assertFalse(D.ip_is_remote(ip), ip)
        # carrier NAT / Tailscale, public addresses and nonsense: the gate treats them as internet, so must logins
        for ip in ("100.64.1.1", "100.127.255.254", "8.8.8.8", "::ffff:8.8.8.8", "2001:4860:4860::8888", "", "nonsense"):
            self.assertFalse(D.ip_is_lan(ip), ip)
            self.assertTrue(D.ip_is_remote(ip), ip)

    def test_nothing_else_decides_it_by_is_global(self):
        with open(os.path.join(harness.ROOT, "dashboard", "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def device_login("):src.index("def forget_devices(")]
        self.assertNotIn("is_global", body)
        self.assertIn("ip_is_remote(ip)", body)

    def test_remembered_device_from_carrier_nat_is_not_home(self):
        harness.owner()
        if not D.APP.secrets.has("USERS_KEY"):      # (a real device list is signed with it; 1.23.0 also stamps devices)
            D.APP.secrets.set("USERS_KEY", "k" * 64)
        user = {"name": "devhome", "role": "viewer", "pw": "x"}
        dev = {"id": "d1", "hash": D._dev_hash("t" * 30), "user": "devhome", "last": D.now(), "ip": "192.168.1.5"}
        with mock.patch.object(D, "load_devices", lambda: [dict(dev)]), mock.patch.object(D, "save_devices", lambda d: None), \
                mock.patch.object(D, "find_user", lambda n: dict(user)):
            self.assertIsNotNone(D.device_login("t" * 30, "192.168.1.5"))
            self.assertIsNone(D.device_login("t" * 30, "100.64.1.1"))
            self.assertIsNone(D.device_login("t" * 30, "8.8.8.8"))


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        d = os.path.join(D.SERVERS_DIR, "sx")
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Hidden one"\nPort = 30999\nDescription = "secret-desc"\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES["sx"] = D.Instance("sx", {"name": "Hidden one"})

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop("sx", None)
        shutil.rmtree(os.path.join(D.SERVERS_DIR, "sx"), ignore_errors=True)

    def setUp(self):
        with D.LOCK:                            # other tests' wrong passwords must not lock this address
            D.APP.fails, D.APP.locked, D.APP.global_fails, D.APP.lan_fails, D.APP.loopback_fails = {}, {}, [], [], []

    tearDown = setUp

    def add(self, name, role="admin", **extra):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", dict({"action": "add", "name": name, "role": role, "password": name + "-password-1"}, **extra))
        self.assertEqual(st, 200, d)
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    # ----- finding 0
    def test_admin_cannot_reach_owner_only_handlers_by_another_spelling(self):
        a = self.add("secadmin", "admin")
        called = []
        names = ("post_plugins_install", "post_plugins_toggle", "post_servers_delete", "post_backups_restore",
                 "post_power_helper", "post_2fa_disable", "put_plugins_upload")
        patches = [mock.patch.object(D.Handler, n, (lambda self, q, n=n: (called.append(n), self.send(200, {"ok": True})))) for n in names]
        for p in patches:
            p.start()
        try:
            for n in names:
                m, _, tail = n.partition("_")
                for path in spellings(tail):
                    st = a.call(path, {}, method=m.upper())[0]
                    self.assertIn(st, (403, 404), path)
            self.assertEqual(called, [], "an owner-only handler ran for an admin")
            # the owner still reaches them, by the real path only
            self.assertEqual(self.owner.call("/api/plugins/install", {})[0], 200)
            self.assertEqual(self.owner.call("/api/plugins_install", {})[0], 404)
            self.assertEqual(self.owner.call("/api/plugins-install", {})[0], 404)
            self.assertEqual(called, ["post_plugins_install"])
        finally:
            for p in patches:
                p.stop()

    def test_viewer_cannot_read_admin_pages_by_another_spelling(self):
        v = self.add("secview", "viewer")
        called = []
        names = ("get_backups_download", "get_health_report", "get_health_saved", "get_power_offline", "get_players_profile")
        patches = [mock.patch.object(D.Handler, n, (lambda self, q, n=n: (called.append(n), self.send(200, {"ok": True})))) for n in names]
        for p in patches:
            p.start()
        try:
            for n in names:
                for path in spellings(n.partition("_")[2]):
                    self.assertIn(v.call(path)[0], (403, 404), path)
            self.assertEqual(called, [])
        finally:
            for p in patches:
                p.stop()

    def test_dashed_routes_and_ordinary_ones_still_answer(self):
        self.assertEqual(self.owner.call("/api/flood-status")[0], 200)
        self.assertEqual(self.owner.call("/api/flood/status")[0], 404)
        self.assertEqual(self.owner.call("/api/flood_status")[0], 404)
        self.assertEqual(self.owner.call("/api/overview")[0], 200)
        self.assertEqual(self.owner.call("/api/overview/")[0], 200)
        self.assertEqual(self.owner.call("/api/config/history")[0], 200)
        anon = Client(self.base)
        self.assertEqual(anon.call("/api/plugins_install")[0], 401)      # not logged in: says nothing about routes

    def test_turning_off_two_step_login_does_not_let_you_guess_the_password(self):
        slept = []
        with mock.patch.object(D.time, "sleep", lambda s: slept.append(s)):
            for _ in range(5):
                st, r, _h = self.owner.call("/api/2fa/disable", {"password": "wrong-guess"})
                self.assertEqual(st, 400, r)
            self.assertEqual(slept, [0.7] * 5, "every wrong password is slowed down")
            self.assertTrue(D.APP.is_locked("127.0.0.1"))
            # locked now: even the right password is not looked at
            with mock.patch.object(D.APP.secrets, "set", side_effect=AssertionError("must not run")):
                self.assertEqual(self.owner.call("/api/2fa/disable", {"password": harness.PASSWORD})[0], 429)
        with D.LOCK:
            D.APP.locked = {}
        st, r, _h = self.owner.call("/api/2fa/disable", {"password": harness.PASSWORD})
        self.assertEqual(st, 200, r)

    # ----- finding 1
    def test_home_only_account_stops_working_from_the_internet(self):
        c = self.add("homeonly", "viewer")
        self.assertEqual(c.call("/api/overview")[0], 200)
        with D.LOCK:                            # it logged in at home ...
            for s in D.APP.sessions.values():
                if s.get("user") == "homeonly":
                    s["ip"] = "192.168.1.20"
        real = D.ip_is_remote                   # ... and the test's own address now counts as the internet
        with mock.patch.object(D, "ip_is_remote", lambda ip: True if ip == "127.0.0.1" else real(ip)):
            # same cookie, but the request now "comes from the internet"
            self.assertEqual(c.call("/api/overview")[0], 401)
            self.assertFalse(c.call("/api/session")[1]["logged_in"])
            # the owner's own session is not an extra account: unchanged
            self.assertEqual(self.owner.call("/api/overview")[0], 200)

    def test_session_checks_the_request_address(self):
        self.add("roamer", "viewer")
        tok = D.APP.new_session("192.168.1.20", "roamer", "viewer")
        self.assertIsNotNone(D.APP.session(tok, "192.168.1.20"))
        self.assertIsNotNone(D.APP.session(tok, "192.168.1.77"))         # another device at home is fine
        self.assertIsNone(D.APP.session(tok, "100.64.1.1"))
        self.assertIsNone(D.APP.session(tok, "192.168.1.20"), "and that session is gone")
        tok = D.APP.new_session("192.168.1.20", "roamer", "viewer")
        self.assertIsNone(D.APP.session(tok, "8.8.8.8"))
        # allowed from the internet (owner's switch + two-step login): keeps working there
        tok = D.APP.new_session("192.168.1.20", "roamer", "viewer")
        with mock.patch.object(D, "find_user", lambda n: {"name": "roamer", "role": "viewer", "remote": True, "totp": "x"}):
            self.assertIsNotNone(D.APP.session(tok, "8.8.8.8"))
        with mock.patch.object(D, "find_user", lambda n: {"name": "roamer", "role": "viewer", "remote": True}):
            self.assertIsNone(D.APP.session(tok, "8.8.8.8"), "the switch alone, without two-step login, is not enough")
        # the owner is not an extra account
        tok = D.APP.new_session("192.168.1.20")
        self.assertIsNotNone(D.APP.session(tok, "8.8.8.8"))

    def test_every_request_passes_its_address(self):
        seen = []
        real = D.App.session

        def spy(app, tok, ip=None):
            seen.append(ip)
            return real(app, tok, ip)
        with mock.patch.object(D.App, "session", spy):
            self.owner.call("/api/overview")
            self.owner.call("/api/session")
            self.owner.call("/api/license/ok", {})
        self.assertTrue(seen)
        self.assertEqual(set(seen), {"127.0.0.1"})

    # ----- findings 2 and 7
    def test_config_compare_does_not_cross_to_a_server_the_account_cannot_see(self):
        c = self.add("mainonly", "viewer", servers={"main": "admin"})
        st, r, _ = c.call("/api/config/diff?other=sx", headers={"X-ES-Server": "main"})
        self.assertEqual(st, 400, r)
        self.assertNotIn("secret-desc", str(r))
        self.assertNotIn("Hidden one", str(r))
        # the same answer as for a server that doesn't exist
        self.assertEqual(c.call("/api/config/diff?other=nope", headers={"X-ES-Server": "main"})[1], r)
        # allowed on both: works. And for the owner, and for an account that isn't limited
        self.owner.call("/api/users", {"action": "servers", "name": "mainonly", "servers": {"main": "viewer", "sx": "viewer"}})
        st, r, _ = c.call("/api/config/diff?other=sx", headers={"X-ES-Server": "main"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["a"], "Hidden one")
        self.assertEqual(self.owner.call("/api/config/diff?other=sx")[0], 200)
        v = self.add("seesall", "viewer")
        self.assertEqual(v.call("/api/config/diff?other=sx")[0], 200)


if __name__ == "__main__":
    unittest.main()
