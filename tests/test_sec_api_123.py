"""Security test 1.23.0, "what the dashboard hands out": the AuthKey in ServerConfig.toml stays the owner's (GET and
save of the config), keys and tokens in Server.log are hidden in every log view, the owner's addresses and accounts
in /api/settings and the home IP in /api/network go only to who may change the settings, player-page and alert links
never carry the home IP while it is hidden, only the owner sets the ntfy server (and only an internet one), and an
import zip is deleted as soon as the import has ended.

All values are made up. The HTTP classes need Linux, or ES_HTTP_TESTS=1 on Windows."""
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import harness
from harness import D

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
KEY = "1a2b3c4d-0000-4bad-9cab-CANARYKEY777"          # AuthKey-shaped, made up
HOME = "198.51.100.77"                                # a documentation address standing in for the home IP


class Users:
    """Extra accounts for the HTTP tests (deleted again after each test)."""

    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        return c

    def role(self, perms):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Sec " + "+".join(perms), "perms": perms})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        return r["id"]


# ----------------------------------------------------------------------------- the AuthKey in ServerConfig.toml
class AuthKeyText(unittest.TestCase):
    def test_parse_error_never_holds_the_key(self):
        for line in ("AuthKey = %s" % KEY, "authkey = %s" % KEY):
            issues = D.toml_parse("[General]\n%s\n" % line)[2]
            self.assertTrue(issues)
            self.assertNotIn("CANARY", repr(issues), line)
            self.assertIn("can't read the value", issues[0]["message"])
        # other settings still say what they couldn't read
        self.assertIn("'oops'", D.toml_parse("[General]\nName = oops\n")[2][0]["message"])

    def test_diff_and_export_hide_every_spelling(self):
        a = '[General]\nName = "x"\nauthkey = "%s"\n' % KEY
        self.assertNotIn("CANARY", repr(D.config_diff(a, '[General]\nName = "y"\n')))
        self.assertNotIn("CANARY", D.redact_key("[General]\nAUTHKEY = '%s'\n" % KEY))

    def test_keep_authkey_line(self):
        for cur in ("[General]\nAuthKey = %s\nPort = 1\n" % KEY, "[General]\nAuthKey = '%s'\n" % KEY,
                    '[General]\nAuthKey = """%s"""\n' % KEY):
            out = D.keep_authkey_line(D.redact_key(cur), cur)
            self.assertEqual(out, cur if cur.endswith("\n") else cur + "\n")
            # a text without the line gets it back
            self.assertIn(KEY, D.keep_authkey_line('[General]\nName = "x"\n', cur))
        self.assertEqual(D.keep_authkey_line('[General]\nAuthKey = ""\n', '[General]\nAuthKey = ""\n'), '[General]\nAuthKey = ""\n')


@unittest.skipUnless(HTTP, "live tests run on Linux")
class ConfigHttp(Users, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        D.use_server("main")
        self.inst = D.INSTANCES["main"]
        with open(self.inst.CONFIG, encoding="utf-8") as f:
            self.before = f.read()
        self.addCleanup(self.restore)
        self.key_before = D.APP.secrets.get(self.inst.authkey_name)
        D.APP.secrets.set(self.inst.authkey_name, "stored-owner-key-1", start=False)

    def restore(self):
        with open(self.inst.CONFIG, "w", encoding="utf-8") as f:
            f.write(self.before)
        D.APP.secrets.set(self.inst.authkey_name, self.key_before or "", start=False)

    def paste(self, line):
        with open(self.inst.CONFIG, "w", encoding="utf-8") as f:
            f.write(self.before.replace('AuthKey = ""', line))

    def file(self):
        with open(self.inst.CONFIG, encoding="utf-8") as f:
            return f.read()

    def test_team_never_reads_the_key(self):
        cfgrole = self.role(["config"])
        team = [self.user("secview", "viewer"), self.user("secmod", "moderator"), self.user("secadmin", "admin"),
                self.user("seccfg", cfgrole)]
        for line in ('AuthKey = "%s"' % KEY, "AuthKey = %s" % KEY, "authkey = '%s'" % KEY):
            self.paste(line)
            for c in team:
                st, d, _ = c.call("/api/config")
                self.assertEqual(st, 200, d)
                self.assertNotIn("CANARY", repr(d), line)
            st, d, _ = self.owner.call("/api/config")
            self.assertIn(KEY, d["raw"])                    # the owner still sees what is in the file

    def test_saving_the_blanked_text_keeps_the_pasted_key(self):
        admin = self.user("secadmin2", "admin")
        for line in ('AuthKey = "%s"' % KEY, "AuthKey = %s" % KEY):
            self.paste(line)
            raw = admin.call("/api/config")[1]["raw"]
            st, d, _ = admin.call("/api/config/save", {"raw": raw.replace('Name = "Test server"', 'Name = "Renamed"')})
            self.assertEqual(st, 200, d)
            self.assertNotIn("CANARY", repr(d))
            text = self.file()
            self.assertIn(line, text)                       # still in the file, as pasted
            self.assertIn('Name = "Renamed"', text)
            self.assertEqual(harness.stored_key(self.inst.authkey_name), "stored-owner-key-1")
            st, d, _ = admin.call("/api/config/save", {"fields": [{"section": "General", "key": "MaxPlayers", "value": 9}]})
            self.assertEqual(st, 200, d)
            self.assertIn(line, self.file())

    def test_below_owner_cannot_set_or_replace_the_key(self):
        cfgrole = self.role(["config"])
        for c in (self.user("secadmin3", "admin"), self.user("seccfg3", cfgrole)):
            raw = c.call("/api/config")[1]["raw"]
            st, d, _ = c.call("/api/config/save", {"raw": raw.replace('AuthKey = ""', 'AuthKey = "attacker-key-123"')})
            self.assertEqual((st, d.get("error")), (403, "Only the owner can change the AuthKey."))
            self.assertEqual(harness.stored_key(self.inst.authkey_name), "stored-owner-key-1")
            self.assertNotIn("attacker", self.file())
        # the owner still moves a key from the text into the store
        raw = self.owner.call("/api/config")[1]["raw"]
        st, d, _ = self.owner.call("/api/config/save", {"raw": raw.replace('AuthKey = ""', 'AuthKey = "owner-new-key-9"')})
        self.assertEqual(st, 200, d)
        self.assertEqual(harness.stored_key(self.inst.authkey_name), "owner-new-key-9")
        self.assertNotIn("owner-new-key-9", self.file())

    def test_restore_keeps_a_key_in_any_quoting(self):
        D.APP.write_config_text(self.before.replace('Name = "Test server"', 'Name = "Old one"'), why="test")
        D.APP.write_config_text(self.before, why="test")
        self.paste("AuthKey = '%s'" % KEY)
        v = next(x["id"] for x in D.config_versions(self.inst) if 'Name = "Old one"' in x["text"])
        st, d, _ = self.owner.call("/api/config/restore", {"v": v})
        self.assertEqual(st, 200, d)
        self.assertIn("AuthKey = '%s'" % KEY, self.file())
        self.assertIn('Name = "Old one"', self.file())


# ----------------------------------------------------------------------------- keys and tokens in Server.log
TOKEN = ".".join(["MTA5ODc2NTQzMjEwOTg3NjU0", "GhIjKl", "aBcDeFgHiJkLmNoPqRsTuVwXyZ012345"])
LOG_LINES = ["[01/12/26 10:00:00.000] [DEBUG] heartbeat body: uuid=%s&players=0&maxplayers=8" % KEY,
             "[01/12/26 10:00:01.000] [ERROR] AuthKey %s invalid" % KEY,
             "[01/12/26 10:00:02.000] [ERROR] AuthKey 9f8e7d6cCANARY2 is not valid",
             "[01/12/26 10:00:03.000] [LUA] bot token=%s" % TOKEN,
             "[01/12/26 10:00:04.000] [LUA] telegram 123456789:AAHcanaryCANARYcanaryCANARYcanary_xyz",
             "[01/12/26 10:00:05.000] [LUA] config password: CANARYpass99 api_key=CANARYapi12345",
             "[01/12/26 10:00:06.000] [INFO] Player joined from 203.0.113.9"]


class LogRedaction(unittest.TestCase):
    def setUp(self):
        D.use_server("main")
        self.inst = D.INSTANCES["main"]
        self.addCleanup(lambda: os.path.lexists(self.inst.SERVER_LOG) and os.remove(self.inst.SERVER_LOG))
        for name, value in (("public_ip", lambda: HOME), ("tcp_open", lambda *a, **k: False)):   # no traffic
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        with open(self.inst.SERVER_LOG, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(LOG_LINES) + "\n")

    def test_tail_log_and_hints(self):
        lines, hints = D.tail_log(300)
        self.assertEqual(len(lines), len(LOG_LINES))
        for x in (lines, hints):
            self.assertNotIn("CANARY", repr(x))
            self.assertNotIn("aBcDeFgHiJ", repr(x))
        self.assertIn("203.0.113.9", lines[-1])                     # addresses stay for the people who run it
        self.assertIn("The AuthKey was refused", [h["title"] for h in hints])    # still explained, line or not

    def test_explain_and_doctor(self):
        with open(self.inst.SERVER_LOG, encoding="utf-8") as f:
            groups = D.explain_log(f.read())
        self.assertTrue(groups)
        self.assertNotIn("CANARY", repr(groups))
        with mock.patch.object(D, "tail_log", wraps=D.tail_log) as tl:
            self.assertNotIn("CANARY", repr(D.connection_doctor("heartbeat")))
        self.assertTrue(tl.called)

    def test_report_patterns(self):
        for line in LOG_LINES:
            self.assertNotIn("CANARY", D.redact(line), line)
        self.assertNotIn("aBcDeFgHiJ", D.redact(LOG_LINES[3]))
        self.assertIn("AuthKey rejected", D.redact("[ERROR] AuthKey rejected by the backend"))   # words stay


@unittest.skipUnless(HTTP, "live tests run on Linux")
class LogHttp(Users, LogRedaction):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def test_viewer_routes(self):
        v = self.user("seclogv", "viewer")
        for path in ("/api/logs?lines=2000", "/api/logs/explain", "/api/health/join?player=heartbeat"):
            st, d, _ = v.call(path)
            self.assertEqual(st, 200, path)
            self.assertNotIn("CANARY", repr(d), path)


# ----------------------------------------------------------------------------- /api/settings, /api/network, /api/upnp
@unittest.skipUnless(HTTP, "live tests run on Linux")
class PrivateSettingsHttp(Users, unittest.TestCase):
    PLANT = {"smtp_user": "smtpuser@canary.example", "smtp_from": "from@canary.example", "smtp_to": "to@canary.example",
             "smtp_host": "smtp.canary.example", "gdrive_account": "gd@canary.example", "gdrive_client_id": "canary-client",
             "telegram_chat": "-100canary", "duckdns_domain": "canaryhome", "relay_host": "relay.canary.example"}

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        before = {k: D.APP.settings.get(k) for k in self.PLANT}
        self.addCleanup(D.APP.settings.update, before)
        D.APP.settings.update(self.PLANT)
        for name, value in (("public_ip", lambda: HOME), ("listening", lambda port: (False, False)), ("tcp_open", lambda *a, **k: False)):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        up = D.APP.upnp_state
        self.addCleanup(setattr, D.APP, "upnp_state", up)
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "Box", "external_ip": HOME, "local_ip": None}

    def test_settings_and_network(self):
        setrole, cfgrole = self.role(["settings"]), self.role(["config"])
        low = [self.user("secsv", "viewer"), self.user("secsm", "moderator"), self.user("secsc", cfgrole)]
        high = [self.owner, self.user("secsa", "admin"), self.user("secss", setrole)]
        for c in low + high:
            st, s, _ = c.call("/api/settings")
            self.assertEqual(st, 200, s)
            st, n, _ = c.call("/api/network")
            self.assertEqual(st, 200, n)
            st, u, _ = c.call("/api/upnp")
            self.assertEqual(st, 200, u)
            if c in low:
                self.assertNotIn("canary", repr(s).lower())
                self.assertNotIn(HOME, repr(n))
                self.assertNotIn(HOME, repr(u))
                self.assertTrue(n["ip_hidden"])                     # the card says "Hidden", not "unknown"
                self.assertIn("(hidden)", repr(n["checks"]))
            else:
                self.assertEqual({k: s.get(k) for k in self.PLANT}, self.PLANT)
                self.assertEqual(n["public_ip"], HOME)
                self.assertEqual(u["state"]["external_ip"], HOME)


# ----------------------------------------------------------------------------- the home IP in links
class HomeIpLinks(unittest.TestCase):
    KEYS = ("remote_enabled", "relay_enabled", "relay_host", "tunnel_on", "tunnel_key_set", "tunnel_addrs", "https", "port")

    def setUp(self):
        D.use_server("main")
        self.inst = D.INSTANCES["main"]
        before = {k: D.APP.settings.get(k) for k in self.KEYS}
        self.addCleanup(D.APP.settings.update, before)
        D.APP.settings.update({"remote_enabled": True, "relay_enabled": False, "relay_host": "", "tunnel_on": False,
                               "tunnel_key_set": False, "tunnel_addrs": {}})
        for name, value in (("public_ip", lambda: HOME), ("duck_host", lambda: None), ("lan_ip", lambda: "192.168.1.20")):
            p = mock.patch.object(D, name, value)
            p.start()
            self.addCleanup(p.stop)
        meta = dict(self.inst.meta.get("profiles") or {})
        self.addCleanup(D.set_server_meta, self.inst.id, profiles=meta)
        D.set_server_meta(self.inst.id, profiles=dict(D.profiles_cfg(self.inst), on=True))
        self.txt = os.path.join(self.inst.STATS_DIR, "profiles.txt")
        self.addCleanup(lambda: os.path.exists(self.txt) and os.remove(self.txt))
        self.addCleanup(D._PROFILE_CACHE.clear)

    def url_line(self):
        D.write_profiles_txt(self.inst)
        with open(self.txt, encoding="utf-8") as f:
            return next(x for x in f.read().splitlines() if x.startswith("url="))

    def relay(self):
        D.APP.settings.update({"relay_enabled": True, "relay_host": "relay.example.net"})

    def tunnel(self):
        D.APP.settings.update({"tunnel_on": True, "tunnel_key_set": True, "tunnel_addrs": {"main": "abc.gl.at.ply.gg:12345"}})

    def test_player_links(self):
        self.assertIn(HOME, self.url_line())                 # no hiding: the link works from the internet
        for hide in (self.relay, self.tunnel):
            self.setUp_plain()
            hide()
            self.assertEqual(self.url_line(), "url=")
            D._PROFILE_CACHE.clear()
            self.assertNotIn(HOME, repr(D.public_profiles(self.inst)))

    def setUp_plain(self):
        D.APP.settings.update({"relay_enabled": False, "relay_host": "", "tunnel_on": False, "tunnel_key_set": False,
                               "tunnel_addrs": {}})

    def test_alert_links(self):
        self.assertIn(HOME, D.dashboard_url(notify=True))
        for hide in (self.relay, self.tunnel):
            self.setUp_plain()
            hide()
            self.assertNotIn(HOME, D.dashboard_url("main", notify=True))
            self.assertNotIn(HOME, D.approve_url(self.inst))
            self.assertIn(HOME, D.dashboard_url())          # pages for the owner inside the dashboard keep it
            clicks, sent = [], []
            with mock.patch.object(D, "ntfy_send", lambda t, m, lv="info", click=None: clicks.append(click)), \
                    mock.patch.object(D.APP.secrets, "has", lambda k: k == "NTFY_TOPIC"):
                D.APP.notifier._deliver({"title": "t", "message": "m", "level": "info", "server": "main",
                                         "server_name": "x", "kind": "crash", "delivery": []}, everywhere=True)
            self.assertTrue(clicks)
            self.assertNotIn(HOME, repr(clicks))
            with mock.patch.object(D.APP.notifier, "add", lambda *a, **k: sent.append(a)):
                D.APP.alerts._send({"id": "abc", "server": "main", "title": "x", "message": "y", "count": 1, "last": 0}, True)
            self.assertTrue(sent)
            self.assertNotIn(HOME, repr(sent))


# ----------------------------------------------------------------------------- the ntfy server
@unittest.skipUnless(HTTP, "live tests run on Linux")
class NtfyServerHttp(Users, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        before = D.APP.settings.get("ntfy_server")
        self.addCleanup(D.APP.settings.update, {"ntfy_server": before})
        D.APP.settings.update({"ntfy_server": "https://ntfy.sh"})

    def test_only_the_owner_changes_the_server(self):
        setrole = self.role(["settings"])
        topic = D.APP.secrets.get("NTFY_TOPIC")
        self.addCleanup(lambda: D.APP.secrets.set("NTFY_TOPIC", topic or ""))
        sent = []
        with mock.patch.object(D, "ntfy_send", lambda *a, **k: sent.append(a)):
            for c in (self.user("secntfy", "admin"), self.user("secntfy2", setrole)):
                # a home-network host with "test" (the probe of the finding), a host of their own, and both
                # together with other fields: nothing is saved, nothing is sent, no topic is made
                D.APP.secrets.set("NTFY_TOPIC", "")
                for body in ({"server": "https://192.168.1.1", "test": True}, {"server": "https://push.example.org"},
                             {"server": "https://10.0.0.5:8443", "enabled": True, "new_topic": True, "test": True}):
                    st, d, _ = c.call("/api/ntfy", body)
                    self.assertEqual((st, d.get("error")), (403, "Only the owner can change the ntfy server."), body)
                self.assertEqual(D.APP.settings.get("ntfy_server"), "https://ntfy.sh")
                self.assertFalse(D.APP.secrets.has("NTFY_TOPIC"))
                self.assertEqual(sent, [])
                # the server as it is (the page sends the field along) with another change: fine, as before
                for same in ("https://ntfy.sh", "https://ntfy.sh/", ""):
                    self.assertEqual(c.call("/api/ntfy", {"server": same, "enabled": False})[0], 200, same)
        # the owner picks any https server, one at home too (ntfy is often self-hosted)
        for srv in ("https://push.example.org", "https://192.168.1.50:8443"):
            st, d, _ = self.owner.call("/api/ntfy", {"server": srv})
            self.assertEqual(st, 200, d)
            self.assertEqual(D.APP.settings.get("ntfy_server"), srv)
            self.assertEqual(D.ntfy_server(), srv)
        st, d, _ = self.owner.call("/api/ntfy", {"server": "http://192.168.1.50"})
        self.assertEqual(st, 400, d)                        # https only, as before


# ----------------------------------------------------------------------------- the import zip
class MigrateZipGoes(unittest.TestCase):
    def setUp(self):
        D.migrate_dirs()
        self.tmp = tempfile.mkdtemp(prefix="es-migzip-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def zip_at(self, path):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("ServerConfig.toml", '[General]\nAuthKey = "%s"\n' % KEY)
        self.addCleanup(D._migrate_drop, path)
        return path

    def run_failing(self, job):
        with mock.patch.object(D, "migrate_reopen", side_effect=ValueError("made-up failure")):
            D.migrate_apply(job, {"name": "x", "target": "new"})
        self.assertEqual(job["state"], "failed")

    def test_failed_upload_and_inbox_zip_are_deleted(self):
        up = self.zip_at(os.path.join(D.MIGRATE_DIR, "dddddddddddd.zip"))
        self.run_failing({"job": "dddddddddddd", "source": "upload", "_path": up, "_tmp": []})
        self.assertFalse(os.path.exists(up))
        inbox = self.zip_at(os.path.join(D.MIGRATE_INBOX, "import-20261202-101010.zip"))
        self.run_failing({"job": "eeeeeeeeeeee", "source": "inbox", "_path": inbox, "_tmp": []})
        self.assertFalse(os.path.exists(inbox))

    def test_cleanup_keeps_only_a_waiting_preview(self):
        up = self.zip_at(os.path.join(D.MIGRATE_DIR, "ffffffffffff.zip"))
        job = {"job": "ffffffffffff", "source": "upload", "_path": up, "_tmp": [], "state": "preview"}
        with mock.patch.dict(D.MIGRATE, {"job": job}):
            D.migrate_cleanup()
            self.assertTrue(os.path.exists(up))             # the page still waits for "Import"
            for state in ("done", "failed", "cancelled"):
                self.zip_at(up)
                job["state"] = state
                D.migrate_cleanup()
                self.assertFalse(os.path.exists(up), state)
        # a waiting inbox zip ("sudo beammp import") stays at start-up
        inbox = self.zip_at(os.path.join(D.MIGRATE_INBOX, "import-20261202-111111.zip"))
        with mock.patch.dict(D.MIGRATE, {"job": None}):
            D.migrate_cleanup()
        self.assertTrue(os.path.exists(inbox))


if __name__ == "__main__":
    unittest.main()
