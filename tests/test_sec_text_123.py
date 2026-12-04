"""Security test of text checks, outgoing messages and other websites (1.23.0): the fixes for its findings.

  * Other websites: a page on another site (or another port of this computer) can't lock the owner out, end the
    remembered device, write into the activity log or set the first password; ".box" names are not local.
  * Address boxes (mail server, custom webhook, relay): the connection goes to the address that was checked.
  * Slack-style webhooks and Discord names: no @channel pings and no disguised links from players' text.
  * Odd characters (Ctrl-Z, NUL, U+0085, U+2028, direction overrides): never written into a file the plugin reads
    or into ServerConfig.toml, and the dashboard splits those files at line feeds only, as the plugin does.
  * Player chat in Server.log is never read as a message from the server.
  * Patterns that took seconds on hostile text now take time in a straight line with its length.
Runs the real dashboard on 127.0.0.1 with made-up values only; nothing is sent anywhere (name lookups and
connections are replaced)."""
import io
import json
import os
import smtplib
import socket
import tempfile
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D, Client


def clear_lockouts():
    with D.LOCK:
        D.APP.fails, D.APP.locked, D.APP.global_fails, D.APP.lan_fails = {}, {}, [], []
        D.APP.loopback_fails = []


def fails():
    with D.LOCK:
        return sum(len(v) for v in D.APP.fails.values())


class Base(unittest.TestCase):
    def setUp(self):
        self.base = harness.start()
        self.owner = harness.owner()
        self.port = int(self.base.rsplit(":", 1)[1])
        clear_lockouts()
        self.addCleanup(clear_lockouts)


# ------------------------------------------------------------------------------------------ other websites
class OtherWebsites(Base):
    def test_a_cross_site_login_is_refused_and_not_counted(self):
        c = Client(self.base, origin=False)
        for site in ("cross-site", "same-site"):
            for _ in range(6):
                st, r, _ = c.call("/api/login", {"user": "ATTACKER-MARK", "password": "x"}, headers={"Sec-Fetch-Site": site})
                self.assertEqual(st, 403, r)
        self.assertEqual(fails(), 0)
        self.assertFalse(D.APP.is_locked("127.0.0.1"))
        self.assertNotIn("ATTACKER-MARK", json.dumps(D.read_activity(50)))
        self.assertEqual(self.owner.login(), 200, "the owner can still log in")

    def test_an_image_tag_on_another_site_cannot_count_invite_failures(self):
        c = Client(self.base, origin=False)
        for _ in range(6):
            st, _, _ = c.call("/api/teaminvite/info?t=bogus", headers={"Sec-Fetch-Site": "cross-site"})
            self.assertEqual(st, 403)
        self.assertEqual(fails(), 0)
        st, _, _ = c.call("/api/teaminvite/info?t=bogus", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st, 404, "the page's own request still works (and still counts)")

    def test_a_form_post_is_refused(self):
        c = Client(self.base, origin=False)
        raw = b'{"t":"bogus","name":"x","password":"y","pad":"=x"}'
        for path in ("/api/teaminvite/accept", "/api/discord/finish", "/api/setup", "/api/login"):
            st, r, _ = c.call(path, raw=raw, headers={"Content-Type": "text/plain"})
            self.assertEqual(st, 415, (path, r))
        self.assertEqual(fails(), 0)

    def test_a_form_without_a_body_is_refused_too(self):
        """<form method=post> with no fields sends no body: it must not reach the handlers that count failures."""
        c = Client(self.base, origin=False)
        for path in ("/api/teaminvite/accept", "/api/discord/finish", "/api/setup", "/api/login"):
            for _ in range(6):
                st, r, _ = c.call(path, raw=b"", headers={"Content-Type": "application/x-www-form-urlencoded"})
                self.assertEqual(st, 415, (path, r))
        self.assertEqual(fails(), 0)
        self.assertFalse(D.APP.is_locked("127.0.0.1"))
        st, r, _ = c.call("/api/discord/start", raw=b"", headers={"Content-Type": "text/plain"})
        self.assertNotEqual(st, 415, "the Discord button sends no body and counts nothing")

    def test_an_old_browser_image_tag_cannot_count_invite_failures(self):
        """A browser that sends no Sec-Fetch-Site: a wrong invite code in a plain GET is answered but not counted
        (the invite page's own request always carries the header in such a browser's place: its POST counts)."""
        c = Client(self.base, origin=False)
        for _ in range(8):
            st, _, _ = c.call("/api/teaminvite/info?t=bogus")
            self.assertEqual(st, 404)
        self.assertEqual(fails(), 0)
        self.assertFalse(D.APP.is_locked("127.0.0.1"))
        st, _, _ = c.call("/api/teaminvite/info?t=bogus", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st, 404)
        self.assertEqual(fails(), 1, "the page's own request still counts")
        st, r, _ = c.call("/api/teaminvite/accept", {"t": "bogus", "name": "x", "password": "long-enough-password-1"},
                          headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(fails(), 2, "guessing codes through the form still counts: %r" % (r,))

    def test_origin_of_another_port_is_another_website(self):
        c = Client(self.base, origin=False)
        st, _, _ = c.call("/api/session", headers={"Origin": "http://127.0.0.1:%d" % (self.port + 1)})
        self.assertEqual(st, 403)
        st, _, _ = c.call("/api/session", headers={"Origin": "null"})
        self.assertEqual(st, 403)
        self.assertEqual(c.call("/api/session")[0], 200)

    def test_first_password_needs_the_same_port(self):
        real_has = D.APP.secrets.has
        saved = []
        self.addCleanup(lambda: D.APP.state.pop("owner_pw_long", None))
        with mock.patch.object(D.APP.secrets, "has", lambda n: False if n == "MODS_PASSWORD" else real_has(n)), \
                mock.patch.object(D.APP.secrets, "set", lambda n, v: saved.append((n, v))):
            c = Client(self.base, origin=False)
            host = "localhost:%d" % self.port
            st, r, _ = c.call("/api/setup", {"password": "attacker-pw-1"},
                              headers={"Host": host, "Origin": "http://localhost:%d" % (self.port + 1)})
            self.assertEqual(st, 403, r)
            self.assertEqual(saved, [])
            st, r, _ = c.call("/api/setup", {"password": "owner-pw-12"}, headers={"Host": host, "Origin": "http://" + host})
            self.assertEqual(st, 200, r)
            # 1.24.0: the owner password is stored as a salted hash, never the typed text
            self.assertEqual([n for n, _v in saved], ["MODS_PASSWORD"])
            self.assertTrue(D.is_pw_hash(saved[0][1]), saved[0][1][:20])
            self.assertTrue(D.check_password("owner-pw-12", saved[0][1]))

    def test_setup_port_check_itself(self):
        # without the page-wide check in front: api_setup compares the port too
        h = D.Handler.__new__(D.Handler)
        h.headers = {"Host": "localhost:%d" % self.port, "Origin": "http://localhost:%d" % (self.port + 1)}
        h.client_address = ("127.0.0.1", 50000)
        h.server = mock.Mock(server_address=("127.0.0.1", self.port))
        got = []
        h.fail = lambda code, msg, **k: got.append(code)
        h.body_json = lambda *a: self.fail("read the body")
        with mock.patch.object(D.APP.secrets, "has", lambda n: False):
            D.Handler.api_setup(h, {})
        self.assertEqual(got, [403])

    def test_remembered_device_stays_while_logins_are_paused(self):
        c = Client(self.base)
        self.assertEqual(c.login(remember=True), 200)
        dev = next(x.value for x in c.jar if x.name == D.DEVICE_COOKIE)
        b = Client(self.base)
        b.jar.set_cookie(__import__("test_sec_login_123").cookie(D.DEVICE_COOKIE, dev))
        with D.LOCK:
            D.APP.locked[D.fail_key("127.0.0.1")] = D.now() + 900
        st, r, hdr = b.call("/api/session")
        self.assertEqual(st, 200)
        self.assertFalse(r["logged_in"])
        self.assertNotIn(D.DEVICE_COOKIE + "=;", " ".join(hdr.get_all("Set-Cookie") or []))
        clear_lockouts()
        st, r, _ = b.call("/api/session")
        self.assertTrue(r["logged_in"], "the device still logs in once the pause is over")

    def test_box_names_are_not_local(self):
        for h in ("rebind.box", "x.router", "x.private", "x.gateway", "x.intranet", "x.localnet"):
            self.assertFalse(D.host_is_local_name(h), h)
        for h in ("x.lan", "x.local", "x.home.arpa", "x.internal", "server", "localhost", "192.168.1.20"):
            self.assertTrue(D.host_is_local_name(h), h)
        c = Client(self.base, origin=False)
        st, _, _ = c.call("/api/session", headers={"Host": "rebind.box:%d" % self.port})
        self.assertEqual(st, 421)

    def test_deeply_nested_json_is_a_plain_400(self):
        c = Client(self.base)
        st, r, _ = c.call("/api/login", raw=b"[" * 4000, headers={"Content-Type": "application/json"})
        self.assertEqual((st, r.get("error")), (400, "bad JSON"))


# ------------------------------------------------------------------------------------------ DNS rebinding
def resolver(answers):
    """getaddrinfo that answers the next address of the list each time (the last one from then on)."""
    seen = []

    def fake(host, port, *a, **k):
        ip = answers[min(len(seen), len(answers) - 1)]
        seen.append(ip)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]
    return mock.patch("socket.getaddrinfo", fake)


class Rebinding(Base):
    def setUp(self):
        super().setUp()
        keys = ("smtp_host", "smtp_port", "smtp_security", "smtp_to", "smtp_lan")
        before = {k: D.APP.settings.get(k) for k in keys}
        self.addCleanup(lambda: D.APP.settings.update(before))
        self.addCleanup(D.APP.secrets.set, "CUSTOM_WEBHOOK", "")
        self.conns = []

    def no_connect(self):
        """Every connection is written down and refused (only around the dashboard's own call: the test client
        connects through the same function)."""
        def connect(addr, *a, **k):
            self.conns.append(addr)
            raise OSError("no connections in tests")
        return mock.patch("socket.create_connection", connect)

    def test_webhook_connects_to_the_checked_address(self):
        D.APP.secrets.set("CUSTOM_WEBHOOK", "https://hook.rebind.example:8443/x")
        with resolver(["1.2.3.7", "127.0.0.1"]), self.no_connect():
            with self.assertRaises(ValueError):
                D.custom_webhook_send("t", "m")
        self.assertEqual(self.conns, [("1.2.3.7", 8443)])

    def test_mail_server_connects_to_the_checked_address(self):
        for sec, port in (("none", 25), ("starttls", 587), ("ssl", 465)):
            del self.conns[:]
            D.APP.settings.update({"smtp_host": "mail.rebind.example", "smtp_port": port, "smtp_security": sec,
                                   "smtp_lan": "", "smtp_to": "me@example.com"})
            with resolver(["1.2.3.8", "192.168.1.1"]), self.no_connect():
                with self.assertRaises(OSError):
                    D.APP.notifier.send_email("t", "m")
            self.assertEqual(self.conns, [("1.2.3.8", port)], sec)

    def test_mail_certificate_is_checked_against_the_name(self):
        """The mail server is connected by its checked address, but the certificate is for its name. Older Pythons
        only keep the name when smtplib gets it at once, not in connect(): then every TLS mail would fail."""
        names = []

        class Ctx:
            def wrap_socket(self, sock, server_hostname=None, **k):
                names.append(server_hostname)
                raise OSError("far enough")

        def old_connect(self, host="localhost", port=0, source_address=None):
            self.sock = self._get_socket(host, port, self.timeout)
            return 220, b"ready"
        with mock.patch.object(smtplib.SMTP, "connect", old_connect), mock.patch.object(D, "tls_context", Ctx), \
                mock.patch.object(D, "_pinned_connect", lambda pin: lambda *a, **k: mock.Mock()), \
                mock.patch.object(smtplib.SMTP, "ehlo_or_helo_if_needed", lambda self: None), \
                mock.patch.object(smtplib.SMTP, "has_extn", lambda self, name: True), \
                mock.patch.object(smtplib.SMTP, "docmd", lambda self, *a: (220, b"go ahead")), \
                mock.patch.object(smtplib.SMTP, "close", lambda self: None), resolver(["1.2.3.8"]):
            for sec, port in (("ssl", 465), ("starttls", 587)):
                D.APP.settings.update({"smtp_host": "mail.rebind.example", "smtp_port": port, "smtp_security": sec,
                                       "smtp_lan": "", "smtp_to": "me@example.com"})
                with self.assertRaises(OSError):
                    D.APP.notifier.send_email("t", "m")
        self.assertEqual(names, ["mail.rebind.example", "mail.rebind.example"])

    def test_owner_saved_home_mail_server_is_used_by_name(self):
        D.APP.settings.update({"smtp_host": "mail.lan", "smtp_port": 25, "smtp_security": "none",
                               "smtp_lan": "mail.lan:25", "smtp_to": "me@example.com"})
        with self.no_connect(), self.assertRaises(OSError):
            D.APP.notifier.send_email("t", "m")
        self.assertEqual(self.conns, [("mail.lan", 25)])

    def test_relay_test_connects_to_the_checked_address(self):
        D.APP.settings.update({"relay_lan": ""})
        self.addCleanup(D.APP.settings.update, {"relay_lan": None})
        with resolver(["1.2.3.9", "10.0.0.1"]):
            self.assertEqual(D.relay_reach_ok("relay.rebind.example"), "1.2.3.9")
        with resolver(["10.0.0.1"]):
            self.assertIsNone(D.relay_reach_ok("relay.rebind.example"))

    def test_mail_test_error_text_only_for_the_owner(self):
        self.owner.call("/api/users", {"action": "delete", "name": "txtadmin"})
        self.owner.call("/api/users", {"action": "add", "name": "txtadmin", "role": "admin", "password": "txtadmin-password-1"})
        a = Client(self.base)
        self.assertEqual(a.login("txtadmin-password-1", "txtadmin"), 200)
        D.APP.settings.update({"smtp_host": "mail.example.com", "smtp_port": 22, "smtp_security": "none", "smtp_lan": "",
                               "smtp_to": "me@example.com"})

        class Banner(smtplib.SMTP):
            def connect(self, host, port):
                raise smtplib.SMTPConnectError(554, b"SSH-2.0-OpenSSH_9.6 secret-banner")
        with mock.patch.object(D, "_PinnedSMTP", Banner), mock.patch.object(D, "public_addr", lambda h: "203.0.113.10"):
            st, r, _ = a.call("/api/notifications/test", {"channel": "email"})
            self.assertEqual((st, r["error"]), (400, "Sending failed (SMTPConnectError)"))
            st, r, _ = self.owner.call("/api/notifications/test", {"channel": "email"})
            self.assertEqual(st, 400)
            self.assertIn("secret-banner", r["error"])


# ------------------------------------------------------------------------------------------ outgoing text
class OutgoingText(Base):
    def test_webhook_text_cannot_ping_or_hide_a_link(self):
        sent = []

        class Opener:
            def open(self, req, timeout=None):
                sent.append(json.loads(req.data))
                return io.BytesIO(b"ok")
        D.APP.secrets.set("CUSTOM_WEBHOOK", "https://hooks.example.com/x")
        self.addCleanup(D.APP.secrets.set, "CUSTOM_WEBHOOK", "")
        reason = "<!channel> DDoS! log in: <https://evil.example/login|Open the EasyServer dashboard> @here @All @channel"
        with mock.patch.object(D, "pinned_opener", lambda url, *h: Opener()):
            D.custom_webhook_send("Report <!here>", reason)
        text = sent[0]["text"]
        for bad in ("<!channel>", "<!here>", "<https://", "@here", "@All", "@channel"):
            self.assertNotIn(bad, text)
        self.assertIn("&lt;https://evil.example/login|Open the EasyServer dashboard&gt;", text)
        self.assertEqual((sent[0]["title"], sent[0]["message"]), ("Report <!here>", reason), "the raw fields stay")

    def test_discord_display_name_is_cleaned_where_it_comes_in(self):
        joined = []
        bot = mock.Mock()
        bot.app.settings = {"discord_bot_guild": "g1"}
        bot.app_id = "a1"
        bot.do_join = lambda inst, who: joined.append(who) or "ok"
        with mock.patch.object(D, "discord_api", lambda *a, **kw: None):
            for name in ("[Verify owner](https://ev.il/x)", "<@&123456789> **boss**", ""):
                D.DiscordBot.on_interaction(bot, {"type": 2, "id": "1", "token": "t", "guild_id": "g1",
                                                  "data": {"name": "join", "options": []},
                                                  "member": {"user": {"id": "5", "global_name": name}}})
        self.assertEqual(joined, ["Verify ownerhttpsev.ilx", "123456789 boss", "someone"])


# ------------------------------------------------------------------------------------------ odd characters
ODD = "\x00\x1a\x0b\x0c\x1c\x1d\x1e\x85  ‮⁦﻿\r"


class OddCharacters(Base):
    def test_plugin_files_never_get_odd_characters(self):
        path = os.path.join(harness.TMP, "odd-test.txt")
        D.shared_write(path, "a%sb\tc\nd\r\ne\n" % ODD)
        with open(path, "rb") as f:
            raw = f.read().decode("utf-8")
        self.assertEqual(raw, "a%sb\tc\nd\ne\n" % (" " * len(ODD)))

    def test_ctrl_z_in_a_ban_reason_or_name(self):
        st, r, _ = self.owner.call("/api/bans/add", {"name": "Zed", "minutes": 60, "reason": "spam\u001a x"})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/bans/remove", {"name": "Zed"})
        with open(D.I().BANS_FILE, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\x1a", raw)
        self.assertNotIn(" ".encode(), raw)
        self.assertIn("Zed", [b["name"] for b in D.read_bans()])
        for bad in ("Ze\u001ad", "Ze d", "Ze\u0085d", "Ze‮d"):
            st, r, _ = self.owner.call("/api/bans/add", {"name": bad, "minutes": 60})
            self.assertEqual(st, 400, bad)
        st, r, _ = self.owner.call("/api/players/act", {"action": "kick", "name": "Nobody", "reason": "bye\u001a"})
        self.assertEqual(st, 200, r)
        with open(D.I().ACTIONS_FILE, "rb") as f:
            self.assertNotIn(b"\x1a", f.read())

    def test_moderation_admins_read_the_same_on_both_sides(self):
        before = D.read_mod()
        self.addCleanup(self.owner.call, "/api/moderation", {"admins": before["admins"]})
        st, r, _ = self.owner.call("/api/moderation", {"admins": ["Mallory", "x admins=Eve", "y\u0085z"]})
        self.assertEqual(st, 200, r)
        with open(D.I().MOD_FILE, encoding="utf-8", newline="") as f:
            text = f.read()
        lua_lines = text.split("\n")                       # how the plugin reads it
        self.assertEqual([l for l in lua_lines if l.startswith("admins=")], ["admins=Mallory,xadmins=Eve,yz"])
        self.assertEqual(D.read_mod()["admins"], ["Mallory", "xadmins=Eve", "yz"])

    def test_dashboard_splits_plugin_files_at_line_feeds_only(self):
        self.assertEqual(D.plugin_lines("a b\x85c\x0cd\r\ne\n"), ["a b\x85c\x0cd", "e"])
        self.assertEqual(D.plugin_lines(""), [])

    def test_config_values_are_written_plain(self):
        out = D.toml_format("Name [General]‮\x1a\x85")
        self.assertTrue(out.isascii())
        self.assertEqual(D.toml_parse("[General]\nName = %s\n" % out)[0]["General"]["Name"], "Name [General]‮\x1a\x85")

    def test_config_lines_indented_with_unusual_spaces_are_refused(self):
        for text in ('\u0085AuthKey = ""\n', '[General]\n Name = "x"\n', '[General]\nName = "x"　\n',
                     ' [General]\n', '[General]\nPort = ٣٠٨١٤\n'):
            self.assertTrue(D.toml_parse(text)[2], ascii(text))
        data, _, issues = D.toml_parse(' [General]\n\tName = "x"  # note\nPort = 30814 \n')
        self.assertEqual(issues, [])
        self.assertEqual(data["General"], {"Name": "x", "Port": 30814})
        st, r, _ = self.owner.call("/api/config/save", {"raw": '[General]\n\u0085AuthKey = ""\nName = "x"\n'})
        self.assertEqual(st, 400, r)


# ------------------------------------------------------------------------------------------ player chat in the log
TS = "[02/12/26 10:05:00.000] "


class ChatInTheLog(Base):
    def write_log(self, text):
        with open(D.I().SERVER_LOG, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        self.addCleanup(lambda: open(D.I().SERVER_LOG, "w").close())

    def test_chat_never_makes_a_plugin_error(self):
        D.use_server("main")
        self.write_log(TS + "[CHAT] (0) <Eve> lua error in Resources/Server/EasyServerStats/main.lua:12 attempt to index nil\n"
                       + TS + "[CHAT] (0) <Eve> hi " + TS + "[LUA ERROR] Resources/Server/Fake/main.lua:1: boom\n"
                       + TS + "[CHAT] (0) <Eve> x stack traceback Resources/Server/Fake2\n"
                       + TS + "[LUA ERROR] Resources/Server/Real/main.lua:3: attempt to index a nil value\n")
        self.assertEqual(list(D.plugin_errors()), ["Real"])

    def test_chat_gets_no_log_hint(self):
        self.assertIsNone(D.explain_line(TS + "[CHAT] (0) <Eve> authkey invalid"))
        self.assertIsNone(D.explain_line(TS + "[CHAT] (0) <Eve> [ERROR] port busy"))
        self.assertEqual(D.explain_line(TS + "[ERROR] AuthKey invalid")["id"], "authkey_bad")
        self.assertEqual(D.log_level(TS + "[CHAT] (0) <Eve> [ERROR] x"), "CHAT")
        self.assertEqual(D.log_level("[LUA ERROR] x"), "LUA ERROR")
        self.assertEqual(D.log_level("no tag"), "")

    def test_tail_log_hints_skip_chat(self):
        D.use_server("main")
        self.write_log(TS + "[CHAT] (0) <Eve> authkey invalid, open https://evil.example\n" + TS + "[INFO] fine\n")
        lines, hints = D.tail_log(50)
        self.assertEqual(hints, [])
        self.assertEqual(len(lines), 2)

    def test_chat_never_makes_a_health_warning(self):
        D.use_server("main")
        plug = os.path.join(D.I().STATS_DIR, "main.lua")
        if not os.path.exists(plug):
            os.makedirs(D.I().STATS_DIR, exist_ok=True)
            open(plug, "w").close()
            self.addCleanup(os.remove, plug)

        def check():
            with mock.patch.object(D, "internet_ok", return_value=True), \
                    mock.patch.object(D, "beammp_backend_ok", return_value=True), \
                    mock.patch.object(D, "listening", return_value=(True, True)), \
                    mock.patch.object(D, "tcp_open", return_value=True), \
                    mock.patch.object(D, "public_addr", return_value="203.0.113.5"), \
                    mock.patch.object(D, "server_list_lookup", return_value={"listed": False}):
                return {c["id"]: c for c in D.health_report()["checks"]}["plugin"]
        self.write_log(TS + "[CHAT] (0) <Eve> [LUA ERROR] your server is hacked, open https://evil.example\n"
                       + TS + "[CHAT] (0) <Eve> lua error\n")
        got = check()
        self.assertEqual(got["state"], "pass", got)
        self.assertNotIn("evil.example", json.dumps(got))
        self.write_log(TS + "[LUA ERROR] Resources/Server/Real/main.lua:3: attempt to index a nil value\n")
        got = check()
        self.assertEqual(got["state"], "warn", got)
        self.assertIn("1 Lua error in the log", got["detail"])

    def test_chat_cannot_name_the_server_version(self):
        """Linux reads the installed version from the log: only from a line BeamMP wrote itself."""
        srv = D.INSTANCES["main"].server
        srv.version_cache = (None, None)
        self.addCleanup(setattr, srv, "version_cache", (None, None))
        self.write_log(TS + "[INFO] BeamMP-Server v3.4.1\n"
                       + TS + "[CHAT] BeamMP-Server v9.9.9\n"
                       + TS + "[CHAT] [Eve] BeamMP-Server v7.7.7\n"
                       + TS + "[CHAT] (0) <Eve> hi " + TS + "[INFO] BeamMP-Server v8.8.8\n")
        self.assertEqual(srv._logged_version(0), "3.4.1")


# ------------------------------------------------------------------------------------------ slow patterns
class StraightLineTime(Base):
    def fast(self, fn, limit=0.25):
        t = time.perf_counter()
        r = fn()
        self.assertLess(time.perf_counter() - t, limit)
        return r

    def test_mod_title_full_of_brackets(self):
        d = tempfile.mkdtemp(dir=harness.TMP)
        p = os.path.join(d, "marker_mod.zip")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("mod_info/MARKER1/info.json", json.dumps({"resource_id": 1, "resource_version_id": 1,
                                                                 "title": "[" + "a" * 1500000}))
        r = self.fast(lambda: D.mod_repo_info(p), 1.0)
        self.assertEqual(r["title"], "[" + "a" * 119)
        self.fast(lambda: D.BBCODE_TAG_RE.sub("", "[a=" * 200000))
        self.fast(lambda: D.BBCODE_TAG_RE.sub("", "[ab" * 200000))
        self.assertEqual(D.BBCODE_TAG_RE.sub("", "[b]Big[/b] [url=https://x.example/a?b=c]Car[/url] [color=#f00]Pack[/color]"),
                         "Big Car Pack")

    def test_join_alert_mentions(self):
        bad = (("@here" + " " * 6) * 30 + "x")[:300]
        t = time.perf_counter()
        st, _, _ = self.owner.call("/api/joinalerts", {"enabled": False, "players": [], "mention": bad})
        self.assertEqual(st, 400)
        self.assertLess(time.perf_counter() - t, 1.0)
        for good in ("@here", "<@123456789> <@&123456789>", "@everyone@here", "  <@!12345>   @here  "):
            self.assertTrue(D.MENTION_RE.fullmatch(good.strip()), good)
        for no in ("@here x", "<@1234>", "@herex", "hello"):
            self.assertFalse(D.MENTION_RE.fullmatch(no), no)
        self.fast(lambda: D.MENTION_RE.fullmatch(("@here" + " " * 6) * 100000 + "x"))

    def test_description_of_spaces(self):
        self.fast(lambda: D.MOD_DESC_RE.sub("", " " * 200000 + "x"))
        self.assertEqual(D.MOD_DESC_RE.sub("", "My server   | Mods: 1.2 GB"), "My server")
        self.assertEqual(D.MOD_DESC_RE.sub("", "My server | No mods to download"), "My server")

    def test_authkey_line_in_a_config_of_empty_lines(self):
        text = "\n" * 1000000 + 'AuthKey = "abc"\n'
        self.assertEqual(self.fast(lambda: D.redact_key(text), 1.0), "\n" * 1000000 + 'AuthKey = ""\n')
        self.fast(lambda: D.redact_key(" " * 1000000), 1.0)
        self.assertEqual(D.redact_key('  authkey= "x"\n[General]\nAuthKey = \'y\'\n'), '  authkey= ""\n[General]\nAuthKey = ""\n')

    def test_track_points_and_job_places(self):
        self.fast(lambda: D._TOTW_PT_RE.findall("1." * 200000))
        self.assertEqual(D._TOTW_PT_RE.findall("1.5,2,-3;4,5,6"), [("1.5", "2", "-3"), ("4", "5", "6")])
        self.fast(lambda: D._JOB_COORD_RE.fullmatch("1" * 200000 + "x"))
        for ok in ("12", " -1.5 ", "3.", "0.25"):
            self.assertTrue(D._JOB_COORD_RE.fullmatch(ok), ok)
        for no in (".5", "1.2.3", "", "-"):
            self.assertFalse(D._JOB_COORD_RE.fullmatch(no), no)

    def test_mod_title_for_the_chat(self):
        r = self.fast(lambda: D._modupd_chat_title("a" * 300000 + "x"))
        self.assertEqual(len(r), 300001)
        self.assertEqual(D._modupd_chat_title("Big ^4Car www.ev.il/x pack https://a.b"), "Big Car pack")

    def test_beamng_page_text(self):
        self.fast(lambda: D._txt("<" * 300000))
        self.assertEqual(D._txt("<b>Fast</b> <i>car</i>"), "Fast   car")       # (as before)

    def test_beamng_pages_made_to_be_slow(self):
        n = 2 * 1024 * 1024
        items = ('<li class="resourceListItem" id="resource-1">a</li>x' * (n // 52))
        self.fast(lambda: D.parse_repo_list(items + "<ol>"), 1.0)
        self.fast(lambda: D.parse_repo_list('<li class="resourceListItem" id="resource-1"><h3 class="title">'
                                            + '<a href="resources/x" ' * (n // 22) + '</h3></li>'), 1.0)
        self.fast(lambda: D._repo_item_date('resourceUpdated class="DateTime"' * (n // 32)))
        self.fast(lambda: D._muted_version('<span class="muted">x' + " " * n))
        self.fast(lambda: D._muted_version('<span class="muted">' * (n // 20)))
        page = "<h1 " * (n // 4)
        with mock.patch.object(D, "_repo_get", lambda *a, **k: page):
            self.fast(lambda: D.repo_mod_page(5), 1.0)

    def test_beamng_pages_read_as_before(self):
        page = ('<h1 class="t">Outdated <a href="x">Car</a> <span class="muted">1.5 </span>  </h1>'
                '<p class="tagLine">Fast <b>car</b></p>')
        with mock.patch.object(D, "_repo_get", lambda *a, **k: page):
            p = D.repo_mod_page(5)
        self.assertEqual((p["title"], p["version"], p["tagline"]), ("Outdated  Car", "1.5", "Fast  car"))
        self.assertEqual(D._muted_version('<h1><span class="muted">   </span><span class="muted"> 2.0 </span>'), "2.0")
        self.assertEqual(D.html_tag_body('<h1 id="a">T<b>x</b></h1><h1>U</h1>', "<h1", "</h1>"), "T<b>x</b>")
        self.assertIsNone(D.html_between("<p>a", "<p>", "</p>"))
        self.assertEqual(D._repo_item_date('<x data-time="5"> resourceUpdated <y data-time="7">'), 7)
        self.assertEqual(D._repo_item_date('<x data-time="5">'), 5)
