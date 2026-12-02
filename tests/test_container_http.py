"""The Docker version's dashboard over HTTP (spec-120/docker.md 13.2): HTTPS only, every visitor counts as internet,
the first login can only set up two-step login, home-only features are refused, and the panel owns the ports
and (optionally) the AuthKey.

Linux only, like the other HTTP tests (R8). The harness runs a second listener with a test certificate and the
tests switch D.CONTAINER on for themselves; everything is put back afterwards, so the rest of the suite keeps
running against the normal (non-container) dashboard (13.2.8). ES_HTTP_TESTS=1 runs them on Windows too.
"""
import os
import re
import unittest
from unittest import mock

import harness
from harness import D

ON = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
STEP_OFF = "Set up two-step login first."
OFF = "Not available in the Docker version."


@unittest.skipUnless(ON, "HTTP tests run on Linux")
class ContainerHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.owner()                         # the first password exists (set the normal way)
        cls.base = harness.start(container=True)
        cls.plain = harness.start()

    def setUp(self):
        app = D.APP
        self._was = D.CONTAINER
        self._panel = D.AUTHKEY_FROM_PANEL
        self._cache = dict(app.secrets.cache)
        self._settings = {k: app.settings.get(k) for k in ("https", "remote_enabled", "port", "upnp_on", "guard_on",
                                                          "flood_protect", "relay_enabled", "backup_copy")}
        self._fails = (dict(app.fails), dict(app.locked), list(app.global_fails))
        D.CONTAINER = "docker"
        self.secret_off("TOTP_SECRET")

    def tearDown(self):
        app = D.APP
        D.CONTAINER = self._was
        D.AUTHKEY_FROM_PANEL = self._panel
        with D.LOCK:
            app.secrets.cache.clear()
            app.secrets.cache.update(self._cache)
        app.settings.update(self._settings)
        app.fails, app.locked, app.global_fails = self._fails

    def secret_off(self, name):
        with D.LOCK:
            D.APP.secrets.cache.pop(name, None)

    def client(self, login=True):
        c = harness.tls_client(self.base)
        if login:
            self.assertEqual(c.login(), 200)
        return c

    def two_step(self, c):
        """Sets up two-step login the way the full-page screen does."""
        st, j, _ = c.call("/api/2fa/begin", method="POST")
        self.assertEqual(st, 200, j)
        secret = j["secret"].replace(" ", "")
        st, j, _ = c.call("/api/2fa/confirm", {"code": D.totp_code(secret, D.now() // 30)})
        self.assertEqual(st, 200, j)

    # 13.2.1
    def test_01_plain_http_is_refused(self):
        c = harness.Client(self.plain)
        st, body, _ = c.call("/api/session")
        self.assertEqual(st, 403)
        self.assertIn(b"only works over HTTPS", body if isinstance(body, bytes) else str(body).encode())
        st, body, _ = c.call("/")
        self.assertEqual(st, 403)

    # 13.2.2
    def test_02_no_password_means_locked(self):
        self.secret_off("MODS_PASSWORD")
        c = self.client(login=False)
        st, j, _ = c.call("/api/session")
        self.assertEqual(st, 200)
        self.assertTrue(j["needs_setup"])
        self.assertFalse(j["setup_allowed"])
        self.assertEqual(j["container"], "docker")
        c.refresh()
        # (refusals that come before the body is read close the connection, so these send no body)
        st, j, _ = c.call("/api/setup", method="POST")
        self.assertEqual(st, 403)
        self.assertFalse(D.APP.secrets.has("MODS_PASSWORD"))
        # with Host: localhost too (the normal install's local first-run path)
        st, _, _ = c.call("/api/setup", method="POST", headers={"Host": "localhost"})
        self.assertEqual(st, 403)
        self.assertFalse(D.APP.secrets.has("MODS_PASSWORD"))

    # 13.2.3 and 13.2.11
    def test_03_first_login_can_only_set_up_two_step(self):
        c = self.client()
        st, j, _ = c.call("/api/session")
        self.assertTrue(j["logged_in"])
        self.assertFalse(j["totp"])
        for path in ("/api/overview", "/api/settings", "/api/servers", "/api/security", "/api/updates", "/api/mods"):
            st, j, _ = c.call(path)
            self.assertEqual((st, j.get("error")), (403, STEP_OFF), path)
        st, j, _ = c.call("/api/settings", method="POST")
        self.assertEqual((st, j.get("error")), (403, STEP_OFF))
        self.two_step(c)
        self.assertTrue(D.APP.secrets.has("TOTP_SECRET"))
        st, j, _ = c.call("/api/overview")
        self.assertEqual(st, 200, j)

    # 13.2.4
    def test_04_container_off_routes(self):
        c = self.client()
        self.two_step(c)
        for path in sorted(D.CONTAINER_OFF):
            for m in ("GET", "POST"):
                name = D.api_handler_name(m, path)
                if not (name and hasattr(D.Handler, name)):
                    continue
                st, j, _ = c.call(path, method=m)
                self.assertEqual((st, j.get("error")), (400, OFF), (m, path))

    # 13.2.5
    def test_05_home_only_settings_are_refused(self):
        c = self.client()
        self.two_step(c)
        for k in D.CONTAINER_OFF_SETTINGS:
            st, j, _ = c.call("/api/settings", {k: True})
            self.assertEqual((st, j.get("error")), (400, OFF), k)
            self.assertFalse(D.APP.settings.get(k) and not self._settings.get(k), k)
        st, j, _ = c.call("/api/settings", {"port": 1234})
        self.assertEqual((st, j.get("error")), (400, "The port is set by your hosting panel."))
        st, j, _ = c.call("/api/backups", {"copy": "computer", "copy_ip": "192.168.1.9"})
        self.assertEqual((st, j.get("error")), (400, OFF))
        # nothing is saved by a refused request (it runs before any key is stored)
        with mock.patch.object(D.APP.secrets, "set") as put:
            st, _, _ = c.call("/api/settings", {"upnp_on": True, "vt_key": "a" * 64})
        self.assertEqual(st, 400)
        put.assert_not_called()
        # switching them off is fine
        st, j, _ = c.call("/api/settings", {"guard_on": False, "flood_protect": False})
        self.assertEqual(st, 200, j)

    # 13.2.6
    def test_06_game_port_belongs_to_the_panel(self):
        c = self.client()
        self.two_step(c)
        with mock.patch.dict(os.environ, {"SERVER_PORT": "30814"}):
            st, j, _ = c.call("/api/config/save", {"fields": [{"section": "General", "key": "Port", "value": 40000}]})
            self.assertEqual((st, j.get("error")), (400, "The port is set by your hosting panel."))
            raw = D.APP.read_config_text()
            st, j, _ = c.call("/api/config/save", {"raw": re.sub(r"(?m)^Port = \d+", "Port = 31000", raw)})
            self.assertEqual((st, j.get("error")), (400, "The port is set by your hosting panel."))
            self.assertEqual(D.APP.read_config_text(), raw)
            # the same port is fine, and no firewall call is made in a container
            with mock.patch.object(D, "control", side_effect=AssertionError("control")):
                st, j, _ = c.call("/api/config/save", {"fields": [{"section": "General", "key": "MaxPlayers", "value": 8}]})
            self.assertEqual(st, 200, j)

    # 13.2.7
    def test_07_two_step_cannot_be_turned_off(self):
        c = self.client()
        self.two_step(c)
        st, j, _ = c.call("/api/2fa/disable", method="POST")
        self.assertEqual((st, j.get("error")), (400, "Two-step login can't be turned off in the Docker version."))
        self.assertTrue(D.APP.secrets.has("TOTP_SECRET"))

    # 13.2.9
    def test_09_authkey(self):
        inst = D.INSTANCES["main"]
        meta = dict(inst.meta)
        self.addCleanup(lambda: setattr(inst, "meta", meta))
        c = self.client()
        self.two_step(c)
        key = "abcd1234-ef56-7890-abcd-1234567890ab"
        with self.run_dir("stopped", "no_key"):            # the supervisor says: off because there is no key
            st, j, _ = c.call("/api/authkey", {"key": key})
        self.assertEqual(st, 200, j)
        self.assertEqual(j["note"], "AuthKey saved. The server is starting.")     # harness: server stopped
        with mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}):
            st, j, _ = c.call("/api/authkey", {"key": key})
        self.assertEqual(j["note"], "AuthKey saved. The server was restarted.")
        D.AUTHKEY_FROM_PANEL = True
        with mock.patch.object(D.Instance, "set_authkey", side_effect=AssertionError("set_authkey")):
            st, j, _ = c.call("/api/authkey", {"key": key})
        self.assertEqual((st, j.get("error")), (400, "Your AuthKey is set in the hosting panel. Change it there."))
        st, j, _ = c.call("/api/session")
        self.assertTrue(j["authkey_from_panel"])

    # 13.2.10
    def test_10_forced_settings_come_back_on_every_start(self):
        app = D.APP
        app.settings.update({"https": False, "remote_enabled": False, "port": 1234})
        with mock.patch.dict(os.environ, {"DASHBOARD_PORT": "30999"}), mock.patch.object(D, "public_ip", return_value=None), \
                mock.patch.object(D.tlsgen, "generate"):
            self.assertTrue(D.container_settings())
            self.assertEqual((app.settings.get("https"), app.settings.get("remote_enabled"), app.settings.get("port")),
                             (True, True, 30999))
            self.assertFalse(D.container_settings())          # written only when something differs
        D.CONTAINER = ""
        app.settings.update({"https": False})
        self.assertFalse(D.container_settings())              # a normal install is never touched
        self.assertFalse(app.settings.get("https"))

    def test_10b_imported_settings_cannot_switch_https_off(self):
        # clean_settings() (used by the import) drops https, remote_enabled and port
        upd = D.clean_settings({"https": False, "remote_enabled": False, "port": 1234, "discord_enabled": True})
        self.assertNotIn("https", upd)
        self.assertNotIn("remote_enabled", upd)
        self.assertNotIn("port", upd)

    def test_12_remembered_device_during_the_global_pause(self):
        c = harness.tls_client(self.base)
        self.assertEqual(c.login(remember=True), 200)
        c2 = harness.tls_client(self.base)
        c2.jar.set_cookie(next(x for x in c.jar if x.name == D.DEVICE_COOKIE))
        D.APP.global_fails = [D.now()] * 40
        with mock.patch.object(D.APP.alerts, "raise_"):
            st, j, _ = c2.call("/api/session")
            self.assertTrue(j["logged_in"], j)             # the remembered device gets in
            # (as the login page sends it: since 1.23 a POST without a JSON body is no login at all, 415)
            st, j, _ = harness.tls_client(self.base).call("/api/login", {"user": "", "password": "not-the-password"})
            self.assertEqual(st, 429)                      # a password login is paused

    def test_13_login_reset_from_the_panel(self):
        app = D.APP
        sessions = dict(app.sessions)
        self.addCleanup(lambda: setattr(app, "sessions", sessions))
        with mock.patch.object(D, "forget_devices") as forget, mock.patch.object(app.notifier, "add") as note:
            app.login_reset()
        forget.assert_called_once_with()
        self.assertEqual(app.sessions, {})
        self.assertEqual(note.call_args[0][1], "Login was reset from the hosting panel")

    # ---- found in the WP2 review: other ways to change what the panel owns
    def keep_config(self):
        path = D.INSTANCES["main"].CONFIG
        with open(path, "rb") as f:
            raw = f.read()

        def put_back():
            with open(path, "wb") as f:
                f.write(raw)
        self.addCleanup(put_back)
        return raw.decode("utf-8")

    @staticmethod
    def port_and_key(text):
        g = D.toml_parse(text)[0].get("General") or {}
        return g.get("Port"), g.get("AuthKey")

    def test_14_config_restore_keeps_the_panel_port(self):
        raw = self.keep_config()
        old = re.sub(r"(?m)^Port = \d+", "Port = 31555", raw)
        c = self.client()
        self.two_step(c)
        with mock.patch.dict(os.environ, {"SERVER_PORT": "30814"}), \
                mock.patch.object(D, "config_versions", return_value=[{"id": "v1", "t": D.now() - 60, "who": "owner",
                                                                       "why": "", "text": old}]):
            st, j, _ = c.call("/api/config/restore", {"v": "v1"})
        self.assertEqual(st, 200, j)
        self.assertEqual(self.port_and_key(D.APP.read_config_text())[0], 30814)

    def test_15_import_keeps_the_panel_port_and_key(self):
        import io
        import zipfile
        raw = self.keep_config()
        text = re.sub(r'(?m)^AuthKey = ".*"', 'AuthKey = "abcd1234-ef56-7890-abcd-1234567890ab"',
                      re.sub(r"(?m)^Port = \d+", "Port = 31000", raw))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ServerConfig.toml", text)
        c = self.client()
        self.two_step(c)
        D.AUTHKEY_FROM_PANEL = True
        with mock.patch.dict(os.environ, {"SERVER_PORT": "30814"}), \
                mock.patch.object(D.Instance, "set_authkey", side_effect=AssertionError("set_authkey")), \
                mock.patch.object(D, "control", side_effect=AssertionError("control")):
            st, j, _ = c.call("/api/import", method="PUT", raw=buf.getvalue(),
                              headers={"Content-Type": "application/zip"})
        self.assertEqual(st, 200, j)
        self.assertTrue(j["report"].get("port_kept"))
        self.assertEqual(self.port_and_key(D.APP.read_config_text()), (30814, ""))

    def test_16_presets_do_not_switch_flood_protection_on(self):
        self.keep_config()
        mod, allow = D.read_mod(), D.read_allowlist()
        self.addCleanup(lambda: (D.write_mod(mod), D.write_allowlist(*allow)))
        D.APP.settings.update({"flood_protect": False})
        c = self.client()
        self.two_step(c)
        # (IS_WIN off: on Windows the preset never touches flood protection anyway)
        with mock.patch.object(D, "control", side_effect=AssertionError("control")), mock.patch.object(D, "IS_WIN", False):
            st, j, _ = c.call("/api/preset", {"id": "most_secure"})
        self.assertEqual(st, 200, j)
        self.assertFalse(D.APP.settings.get("flood_protect"))

    # ---- final pass (the last review of the Docker version)
    def run_dir(self, state="stopped", why=""):
        """A supervisor status.json for post_authkey's question "is the server waiting for a key?"."""
        import json
        import shutil
        import tempfile
        run = tempfile.mkdtemp(prefix="es-run-")
        self.addCleanup(shutil.rmtree, run, True)
        with open(os.path.join(run, "status.json"), "w") as f:
            json.dump({"v": 1, "t": D.now(), "servers": {"main": {"state": state, "pid": 0, "started": 0,
                                                                  "restarts": 0, "why": why}}}, f)
        return mock.patch.dict(os.environ, {"EASY_RUN": run})

    def test_17_authkey_note_when_the_server_is_off_on_purpose(self):
        inst = D.INSTANCES["main"]
        meta = dict(inst.meta)
        self.addCleanup(lambda: setattr(inst, "meta", meta))
        c = self.client()
        self.two_step(c)
        key = "abcd1234-ef56-7890-abcd-1234567890ab"
        # stopped with the Stop button, or it kept crashing: the supervisor starts nothing, so the note says so
        for state, why in (("stopped", ""), ("failed", "crashed")):
            with self.run_dir(state, why):
                st, j, _ = c.call("/api/authkey", {"key": key})
            self.assertEqual((st, j.get("note")), (200, "AuthKey saved. Start the server on the Overview page."), state)
        with self.run_dir("stopped", "no_key"):
            st, j, _ = c.call("/api/authkey", {"key": key})
        self.assertEqual(j["note"], "AuthKey saved. The server is starting.")

    def test_18_two_step_setup_logs_out_what_came_before(self):
        """Someone who knows only the panel password logs in before two-step login exists, with "Remember this
        device". After the owner set up two-step login, that session and that device kept full owner access."""
        early = harness.tls_client(self.base)
        self.assertEqual(early.login(remember=True), 200)
        early_dev = next(x for x in early.jar if x.name == D.DEVICE_COOKIE)
        owner = harness.tls_client(self.base)
        self.assertEqual(owner.login(remember=True), 200)
        owner_dev = next(x for x in owner.jar if x.name == D.DEVICE_COOKIE).value
        self.two_step(owner)
        st, j, _ = early.call("/api/overview")
        self.assertEqual(st, 401, j)
        st, j, _ = early.call("/api/2fa/begin", method="POST")
        self.assertEqual(st, 401, j)
        c2 = harness.tls_client(self.base)
        c2.jar.set_cookie(early_dev)
        st, j, _ = c2.call("/api/session")
        self.assertFalse(j["logged_in"], j)                 # the device made before two-step login opens nothing
        # the owner's own session goes on, and this browser's "Remember this device" still works (a new token)
        st, j, _ = owner.call("/api/overview")
        self.assertEqual(st, 200, j)
        new_dev = next(x for x in owner.jar if x.name == D.DEVICE_COOKIE)
        self.assertNotEqual(new_dev.value, owner_dev)
        c3 = harness.tls_client(self.base)
        c3.jar.set_cookie(new_dev)
        st, j, _ = c3.call("/api/session")
        self.assertTrue(j["logged_in"], j)
        # setting it up again later (two-step login already on) logs nobody out
        other = harness.tls_client(self.base)
        other.refresh()
        st, j, _ = owner.call("/api/2fa/begin", method="POST")
        secret = j["secret"].replace(" ", "")
        st, j, _ = owner.call("/api/2fa/confirm", {"code": D.totp_code(secret, D.now() // 30)})
        self.assertEqual(st, 200, j)
        st, j, _ = c3.call("/api/overview")
        self.assertEqual(st, 200, j)

    def test_19_team_invites_are_internet_ones(self):
        """The invite link used the container's own bridge address and only worked "on the home network"."""
        import json
        c = self.client()
        self.two_step(c)
        invites = D.load_invites()
        users = D.load_users()
        self.addCleanup(D.save_invites, invites)
        self.addCleanup(D.save_users, users)
        port = D.APP.settings.get("port")
        with mock.patch.object(D, "public_ip", return_value="198.51.100.7"), mock.patch.object(D, "lan_ip", return_value="172.17.0.2"):
            st, j, _ = c.call("/api/teaminvite", {"role": "viewer", "servers": "all", "remote": False})
            self.assertEqual(st, 200, j)
            self.assertTrue(j["link"].startswith("https://198.51.100.7:%s/#team=" % port), j["link"])
            self.assertEqual((j["lan_link"], j["internet_link"]), ("", j["link"]))
            self.assertNotIn("172.17.0.2", json.dumps(j))
            self.assertTrue(D.load_invites()[-1]["remote"])
        # the public address can't be found: the address the owner's browser is using
        with mock.patch.object(D, "public_ip", return_value=None), mock.patch.object(D, "lan_ip", return_value="172.17.0.2"):
            st, j, _ = c.call("/api/teaminvite", {"role": "viewer", "servers": "all"})
        self.assertTrue(j["link"].startswith(self.base + "/#team="), j["link"])
        # the invited person opens it from anywhere, sets up two-step login there, and can log in
        tok = j["link"].split("#team=")[1]
        m = harness.tls_client(self.base)
        st, info, _ = m.call("/api/teaminvite/info?t=" + tok)
        self.assertEqual(st, 200, info)
        self.assertTrue(info["remote"])
        secret = info["totp"]["secret"].replace(" ", "")
        st, r, _ = m.call("/api/teaminvite/accept", {"t": tok, "name": "dockmem", "password": "member-password-1",
                                                     "code": D.totp_code(secret, D.now() // 30)})
        self.assertEqual(st, 200, r)
        m.refresh()
        st, r, _ = m.call("/api/login", {"user": "dockmem", "password": "member-password-1",
                                         "code": D.totp_code(secret, D.now() // 30)})
        self.assertEqual(st, 200, r)
        m.refresh()
        st, r, _ = m.call("/api/me")
        self.assertEqual((st, r.get("remote"), r.get("totp")), (200, True, True), r)
        # ...and can't switch two-step login off again (there is no home network to log in from without it)
        # (a refusal that comes before the body is read closes the connection, so this sends no body)
        st, r, _ = m.call("/api/me/2fa/disable", method="POST")
        self.assertEqual((st, r.get("error")), (400, "Two-step login can't be turned off in the Docker version."))
        # the "From the internet" tick does not exist in Docker: an account without it still gets in
        saved = D.load_users()
        for u in saved:
            if u["name"] == "dockmem":
                u["remote"] = False
        D.save_users(saved)
        st, r, _ = m.call("/api/me")
        self.assertEqual(st, 200, r)
        # (a normal install still needs the tick for a visitor from the internet)
        D.CONTAINER = ""
        self.assertIsNone(D.APP.session(next(x for x in m.jar if x.name == "es_session").value, "8.8.8.8"))

    def test_20_accounts_without_an_invite_are_refused(self):
        c = self.client()
        self.two_step(c)
        users = D.load_users()
        self.addCleanup(D.save_users, users)
        st, j, _ = c.call("/api/users", {"action": "add", "name": "dockadd", "role": "viewer", "password": "long-password-1"})
        self.assertEqual((st, j.get("error")), (400, "In the Docker version, invite people with a link instead."))
        self.assertIsNone(D.find_user("dockadd"))
        D.save_users(users + [{"name": "dockold", "role": "viewer", "pw": D.hash_password("member-password-1"),
                               "created": D.now(), "last_login": 0, "totp": "v1:00:00:00"}])
        st, j, _ = c.call("/api/users", {"action": "reset_2fa", "name": "dockold"})
        self.assertEqual((st, j.get("error")),
                         (400, "In the Docker version, delete this account and send a new invite instead."))
        st, j, _ = c.call("/api/users", {"action": "remote", "name": "dockold", "remote": False})
        self.assertEqual((st, j.get("error")), (400, OFF))
        self.assertTrue(D.find_user("dockold").get("totp"))
        # an account that has no two-step login (from a moved users file) is told what to do
        saved = [dict(u) for u in D.load_users()]
        for u in saved:
            if u["name"] == "dockold":
                u.pop("totp")
        D.save_users(saved)
        m = harness.tls_client(self.base)
        m.refresh()
        st, j, _ = m.call("/api/login", {"user": "dockold", "password": "member-password-1"})
        self.assertEqual((st, j.get("error")), (403, "This account needs two-step login. Ask the owner for a new invite."))
        # the other actions still work
        st, j, _ = c.call("/api/users", {"action": "delete", "name": "dockold"})
        self.assertEqual(st, 200, j)

    def test_21_no_home_network_address_on_the_pages(self):
        import json
        c = self.client()
        self.two_step(c)
        D.APP.settings.update({"https": True, "remote_enabled": True})     # as container_settings() does at every start
        with mock.patch.object(D, "lan_ip", return_value="172.17.0.2"), mock.patch.object(D, "public_ip", return_value="198.51.100.7"):
            st, j, _ = c.call("/api/overview")
            self.assertEqual((st, j.get("lan_ip")), (200, ""), j)
            st, j, _ = c.call("/api/statuspage")
            self.assertEqual((st, j.get("lan_url")), (200, ""), j)
            self.assertNotIn("172.17.0.2", json.dumps(j))
            st, j, _ = c.call("/api/phoneapp")
            self.assertEqual(st, 200, j)
            self.assertTrue(j["url"].startswith("https://198.51.100.7:"), j["url"])


if __name__ == "__main__":
    unittest.main()
