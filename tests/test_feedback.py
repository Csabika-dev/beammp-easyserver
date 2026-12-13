"""1.27 Send feedback: the short report (feedback_report) and its scrub (feedback_scrub).

Text posted in a public GitHub issue can't be taken back, so every made-up canary below (a fake AuthKey, a fake
webhook, a fake password hash, private and public IPv4 and IPv6, MAC, e-mail, a Windows user path, the computer's
name, player names with tags and odd characters, a DuckDNS name...) must be gone after the scrub, while the text
around it stays readable. The report must never connect out: every network function fails the test if called.
All values are made up."""
import inspect
import json
import os
import shutil
import socket
import tempfile
import unittest
import urllib.request
from unittest import mock

import harness
from harness import D

# made up at run time from parts, so secret scanners don't take them for real ones
FAKE_JWT = ".".join(["MTA5ODc2NTQzMjEwOTg3NjU0", "GhIjKl", "aBcDeFgHiJkLmNoPqRsTuVwXyZ012345"])
FAKE_TG = "123456789:" + "AAFakeTelegramCanary" + "_abcdefghijklmnop"
FAKE_HASH = "pbkdf2-sha256$600000$" + "ab" * 16 + "$" + "cd" * 32
FAKE_HEX = "deadbeef" * 5
FAKE_UUID_KEY = "1b2c3d4e-aaaa-4bbb-8ccc-0123456789ab"
FAKE_HOOK = "https://discord.com/api/webhooks/123456789/" + "WebhookCanary" + "XyzXyz"
SECRET_CACHE_VALUE = "CacheCanaryValue42"
PLAYERS = ["Ghost_Rider77", "[TAG]Bobster", "Rally_", "Ünal.Şahin", "x(Drift)x", "Al"]


def no_net(*a, **kw):
    raise AssertionError("the feedback report must not connect out")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()
        cls.inst = D.INSTANCES["main"]
        cls.stats = cls.inst.STATS_DIR

    def keep_file(self, path):
        """Put the file back as it was after the test (other test files share the harness server folder)."""
        before = None
        if os.path.exists(path):
            with open(path, "rb") as f:
                before = f.read()

        def back():
            if before is None:
                try:
                    os.remove(path)
                except OSError:
                    pass
            else:
                with open(path, "wb") as f:
                    f.write(before)
        self.addCleanup(back)

    def write_events(self, names):
        path = os.path.join(self.stats, "events.log")
        self.keep_file(path)
        with open(path, "w", encoding="utf-8") as f:
            for n in names:
                f.write(json.dumps({"t": D.now() - 3600, "ev": "join", "name": n}) + "\n")

    def write_log(self, lines):
        self.keep_file(self.inst.SERVER_LOG)
        with open(self.inst.SERVER_LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-feedback-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"USERNAME": "Bob Smithers", "USER": "Bob Smithers", "COMPUTERNAME": "BOBS-GAMING-PC",
               "USERPROFILE": r"C:\Users\Bob Smithers"}
        for p in (mock.patch.dict(os.environ, env),
                  mock.patch.object(socket, "gethostname", lambda: "BOBS-GAMING-PC"),
                  mock.patch.object(D, "load_users", lambda: [{"name": "modfriend", "role": "moderator"}]),
                  mock.patch.object(D, "tunnel_hosts", lambda: {"lucky-cat.gl.at.ply.gg"}),
                  mock.patch.dict(D.APP.secrets.cache, {"FAKE_CANARY": SECRET_CACHE_VALUE, "FAKE_SET": "(set)"})):
            p.start()
            self.addCleanup(p.stop)
        old = {k: D.APP.settings.get(k) for k in ("duckdns_domain", "smtp_user", "relay_host")}
        D.APP.settings.data.update({"duckdns_domain": "bobshome", "smtp_user": "owner.mail@example.net",
                                    "relay_host": "relay.bobsvps.example"})
        self.addCleanup(D.APP.settings.data.update, old)
        self.write_events(PLAYERS)

    def scrub(self, text):
        return D.feedback_scrub(text, self.inst)


class Scrub(Base):
    def assertGone(self, text, *canaries):
        out = self.scrub(text)
        for c in canaries:
            self.assertNotIn(c.lower(), out.lower(), "%r survived in %r" % (c, out))
        return out

    def test_authkey_every_toml_form(self):
        import test_units
        for line in test_units.Redaction.FORMS:
            self.assertGone(line, "SECRET")
        self.assertGone("heartbeat uuid=0f0f0f0fSECRETKEY&x=1", "0f0f0f0fSECRETKEY")
        self.assertGone("AuthKey %s was refused" % FAKE_UUID_KEY, FAKE_UUID_KEY)

    def test_authkey_rejected_stays_readable(self):
        self.assertIn("AuthKey rejected", self.scrub("[ERROR] AuthKey rejected by the backend"))

    def test_tokens_and_webhooks(self):
        out = self.assertGone("hook %s token %s tg %s" % (FAKE_HOOK, FAKE_JWT, FAKE_TG),
                              "WebhookCanary", "aBcDeFgHiJ", "AAFakeTelegramCanary")
        self.assertIn("hook", out)

    def test_password_hash_and_long_hex(self):
        out = self.assertGone("stored %s and %s end" % (FAKE_HASH, FAKE_HEX), "cdcdcdcd", "abababab", "deadbeefdeadbeef", "600000")
        self.assertIn("[hash]", out)
        self.assertIn("[hidden]", out)
        self.assertTrue(out.startswith("stored ") and out.endswith(" end"))

    def test_ipv4_public_private_loopback(self):
        out = self.assertGone("from 203.0.113.77, lan 192.168.1.23, here 127.0.0.1, game 10.0.0.5:30814",
                              "203.0.113", "192.168.1.23", "127.0.0.1", "10.0.0.5")
        self.assertIn(":30814", out)
        self.assertNotIn(".", out.replace("[public ip]", "").replace("[ip]", ""))

    def test_ipv6_full_and_short(self):
        for ip in ("2001:db8:85a3::8a2e:370:7334", "fe80::1ff:fe23:4567:890a", "::1",
                   "2001:0db8:0000:0000:0000:ff00:0042:8329", "::ffff:198.51.100.9"):
            out = self.assertGone("peer %s left." % ip, ip)
            self.assertEqual(out, "peer [ip] left.")
        self.assertGone("[2001:db8::7]:30814 and ip:2001:db8::99", "2001:db8")

    def test_mac(self):
        out = self.assertGone("wake a4:5e:60:c1:22:9f or A4-5E-60-C1-22-9F", "a4:5e", "a4-5e")
        self.assertEqual(out.count("[mac]"), 2)

    def test_clock_times_and_versions_stay(self):
        line = "[12/12/26 10:22:33] [ERROR] EasyServer 1.27.0 needs BeamMP 3.4.1 at 10:22:33.123"
        self.assertEqual(self.scrub(line), line)

    def test_computer_name_and_home_hosts(self):
        out = self.assertGone("on BOBS-GAMING-PC (bobs-gaming-pc.local) via bob.duckdns.org and lucky-cat.gl.at.ply.gg:12345"
                              " or other.joinmc.link", "BOBS-GAMING", "bob.duckdns", "lucky-cat", "other.joinmc")
        self.assertIn("[computer]", out)
        self.assertIn("[host]", out)
        self.assertIn("The playit.gg program runs.", self.scrub("The playit.gg program runs."))

    def test_email(self):
        out = self.assertGone("mail bob.smith+es@example.org now", "bob.smith", "example.org")
        self.assertEqual(out, "mail [e-mail] now")

    def test_user_paths(self):
        for p in (r"C:\Users\Bob Smithers\AppData\Local\x.log", "C:/Users/Bob Smithers/AppData/x.log",
                  r"D:\\Users\\Bob Smithers\\Desktop", "/home/bobby/beammp/x", "/Users/bobby/Library/x",
                  r"C:\Users\Kovacs\Desktop\a.zip"):
            out = self.assertGone('File "%s", line 3' % p, "Bob Smithers", "bobby", "Kovacs")
            self.assertIn("[user]", out)
        self.assertIn("AppData", self.scrub(r"C:\Users\Bob Smithers\AppData"))

    def test_user_name_alone(self):
        self.assertGone("started by Bob Smithers today", "Bob Smithers")

    def test_player_names_any_case_and_signs(self):
        text = "[LUA ERROR] ghost_rider77 hit [TAG]Bobster; rally_ and ÜNAL.ŞAHIN and x(Drift)x left"
        out = self.assertGone(text, "ghost_rider", "Bobster", "rally_", "Ünal", "x(Drift)x")
        self.assertEqual(out.count("[player]"), 5)
        self.assertIn("Al", self.scrub("Al is too short to hide"))       # 1 or 2 letters: not replaced
        self.assertNotIn("Ghost", self.scrub("online: Ghost_Rider77."))

    def test_names_never_eat_tokens(self):
        with mock.patch.object(D, "online_names", lambda: ["user", "hidden", "player"]):
            out = self.scrub("C:\\Users\\Bob Smithers\\x " + FAKE_HEX + " user said")
        self.assertIn("[user]", out)
        self.assertIn("[hidden]", out)
        self.assertNotIn("[[", out)

    def test_banned_and_online_names(self):
        with mock.patch.object(D, "online_names", lambda: ["OnlineOtto"]), \
                mock.patch.object(D, "read_bans", lambda inst=None: [{"name": "BannedBerta", "until": 0}]):
            self.assertGone("OnlineOtto and BannedBerta", "Otto", "Berta")

    def test_account_server_and_private_values(self):
        out = self.assertGone("modfriend changed it on Test server; user=owner; secret %s; duck bobshome; "
                              "mail owner.mail@example.net relay.bobsvps.example" % SECRET_CACHE_VALUE,
                              "modfriend", "Test server", "CacheCanary", "bobshome", "owner.mail", "bobsvps")
        self.assertIn("[account]", out)
        self.assertIn("[server name]", out)
        self.assertIn("user=[account]", out)
        self.assertIn("Ask the owner", self.scrub("Ask the owner"))       # "owner" as a word stays
        self.assertNotIn("(set)", self.scrub("(set)").replace("(set)", "")) # the placeholder is not a secret

    def test_scrub_is_idempotent(self):
        t = "x 192.168.1.2 Ghost_Rider77 " + FAKE_HASH
        once = self.scrub(t)
        self.assertEqual(self.scrub(once), once)


class ReviewScrub(Base):
    """Cases the review found getting through (all made up)."""
    assertGone = Scrub.assertGone

    def test_ipv4_at_a_sentence_end_after_dots_and_with_leading_zeros(self):
        for t, ip in (("from 203.0.113.9.", "203.0.113.9"), ("lan 192.168.1.5. ok", "192.168.1.5"),
                      ("see ...10.0.0.7 here", "10.0.0.7"), ("odd 192.168.001.010 here", "192.168.001.010")):
            out = self.assertGone(t, ip)
            self.assertIn("[ip]", out)
        self.assertEqual(self.scrub("from 10.0.0.5."), "from [ip].")
        self.assertEqual(self.scrub("not 1.2.3.4.5 or 999.1.1.1"), "not 1.2.3.4.5 or 999.1.1.1")

    def test_ipv6_with_a_port_or_after_dots(self):
        self.assertEqual(self.scrub("peer 2001:db8:1:2:3:4:5:6:30814 left"), "peer [ip]:30814 left")
        self.assertEqual(self.scrub("see ...2001:db8::5 here"), "see ...[ip] here")
        self.assertEqual(self.scrub("mapped ::ffff:192.0.2.1:30814"), "mapped [ip]:30814")
        line = "[12/12/26 10:22:33] Lua error at line 12:34: 10:22:33:44"
        self.assertEqual(self.scrub(line), line)

    def test_unicode_email(self):
        self.assertEqual(self.scrub("mail bálint.kovács@példa.hu now"), "mail [e-mail] now")

    def test_paths_inside_longer_paths_and_at_the_end(self):
        for p in ("/mnt/c/Users/Kovacs/AppData", "/var/home/bobby/x", 'File "/home/bob smith/x.py"', "/Users/Bob Smith/Library",
                  "saved to C:\\Users\\Bob Smithers", 'open "C:\\Users\\Anna Maria"'):
            out = self.assertGone(p, "Kovacs", "bobby", "bob smith", "Smithers", "Anna", "Maria")
            self.assertIn("[user]", out)

    def test_link_values_tokens_and_discord_ids(self):
        tok = "Zx9_kQ2pL0mN8vB7cX6zA5sD4fG3hJ2kL1qW0eR9tY8"       # looks like a session id or invite token
        out = self.assertGone("open http://192.168.1.2:30815/#invite=%s and https://x.example/a?code=12345&state=abc ok" % tok,
                              tok, "12345", "state=abc")
        self.assertIn("code=[hidden]", out)
        self.assertIn(" ok", out)
        self.assertGone("session %s" % tok, tok)
        self.assertGone("totp JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "JBSWY3DP")
        self.assertGone("join https://discord.gg/AbCdEf12 now", "AbCdEf12")
        self.assertGone("guild 123456789012345678 user 987654321098765432", "123456789012345678", "987654321098765432")
        line = "[12/12/26 10:22:33] [ERROR] EasyServer 1.27.0 needs BeamMP 3.4.1 at 10:22:33.123"
        self.assertEqual(self.scrub(line), line)

    def test_more_saved_values(self):
        keys = ("statuspage_title", "statuspage_discord", "discord_bot_guild", "discord_bot_users", "gdrive_folder", "ntfy_server")
        old = {k: D.APP.settings.get(k) for k in keys}
        self.addCleanup(D.APP.settings.data.update, old)
        D.APP.settings.data.update({"statuspage_title": "Kati's Drift Night", "statuspage_discord": "https://discord.gg/katidrift",
                                    "discord_bot_guild": "4455", "discord_bot_users": [778899], "gdrive_folder": "KatiBackups",
                                    "ntfy_server": "https://push.katihome.example/"})
        self.assertGone("title Kati's Drift Night, folder KatiBackups, guild 4455 user 778899, push.katihome.example down",
                        "Kati", "4455", "778899", "katihome")

    def test_linked_discord_name_and_tag_free_player_name(self):
        with mock.patch.object(D, "load_users", lambda: [{"name": "modfriend", "role": "moderator",
                                                          "discord": {"id": "1", "name": "DiscoDan"}}]):
            self.assertGone("DiscoDan pressed it", "DiscoDan")
        self.assertGone("Bobster crashed", "Bobster")          # the events have "[TAG]Bobster"

    def test_a_busy_server_keeps_every_name_out(self):
        self.write_events(["Racer_%05d" % i for i in range(6000)])
        self.assertGone("Racer_00007 and Racer_05999 crashed", "Racer_")


class Report(Base):
    def net_blocked(self):
        ps = [mock.patch.object(D, n, no_net) for n in ("tcp_open", "public_ip", "internet_ok", "beammp_backend_ok",
                                                         "health_report", "game_address", "server_list_lookup")]
        ps += [mock.patch.object(urllib.request, "urlopen", no_net), mock.patch.object(socket, "create_connection", no_net)]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)

    def setUp(self):
        super().setUp()
        self.net_blocked()
        self.addCleanup(D.HEALTH_LAST.pop, "main", None)

    def report(self):
        secs = D.feedback_report(self.inst)
        return secs, {s["id"]: s["text"] for s in secs}

    def test_sections_in_order_and_no_config(self):
        self.write_log(["[12/12/26 10:22:33] [INFO] started", "[12/12/26 10:22:34] [ERROR] Ghost_Rider77 broke 192.168.0.9",
                        "[12/12/26 10:22:35] [CHAT] (0) <Eve> [ERROR] fake chat error", "no level here [ERROR]",
                        "[12/12/26 10:22:36] [LUA ERROR] boom in C:\\Users\\Bob Smithers\\x.lua"])
        secs, by = self.report()
        self.assertEqual([s["id"] for s in secs], ["about", "features", "health", "errors"])
        self.assertTrue(all(set(s) == {"id", "text"} for s in secs))
        e = by["errors"]
        self.assertIn("[ERROR] [player] broke [ip]", e)
        self.assertIn("[LUA ERROR] boom", e)
        self.assertNotIn("fake chat error", e)
        self.assertNotIn("[CHAT]", e)
        self.assertNotIn("no level here", e)
        self.assertNotIn("[INFO]", e)
        whole = "\n".join(by.values())
        for bad in ("AllowGuests", "MaxCars", "gridmap", "Test server", "Ghost_Rider", "Bob Smithers", "BOBS-GAMING"):
            self.assertNotIn(bad, whole)
        self.assertIn("EasyServer %s" % D.EASY_VERSION, by["about"])
        self.assertIn("Servers: ", by["about"])

    def test_limit_with_a_2mb_log(self):
        lines = ["[12/12/26 10:%02d:%02d] [ERROR] %s" % (i // 60 % 60, i % 60, "x" * 280) for i in range(7000)]
        self.write_log(lines)
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [{"state": "fail", "title": "T%d" % i, "detail": "d" * 400}
                                                         for i in range(30)]}
        secs, by = self.report()
        self.assertGreater(os.path.getsize(self.inst.SERVER_LOG), 2 * 1024 * 1024)
        self.assertLessEqual(sum(len(s["text"]) for s in secs), D.FEEDBACK_LIMIT)
        self.assertEqual([s["id"] for s in secs], ["about", "features", "health", "errors"])

    def test_planted_lines_are_cut_and_fast_with_many_names(self):
        import time
        self.write_events(["Racer_%05d" % i for i in range(20000)])
        planted = "[12/12/26 10:22:33] [LUA ERROR] @everyone [click](https://evil.example/?u=Racer_00001) ```" + "A" * 5000
        self.write_log([planted] + ["[12/12/26 10:22:%02d] [ERROR] Racer_%05d broke" % (i % 60, i) for i in range(3000)])
        t = time.time()
        e = self.report()[1]["errors"]
        self.assertLess(time.time() - t, 5)
        self.assertNotIn("Racer_", e)
        self.assertTrue(all(len(x) <= 300 for x in e.split("\n")))

    def test_health_uses_the_last_result_only(self):
        _, by = self.report()
        self.assertEqual(by["health"], "No health check in the last 2 hours.")
        D.HEALTH_LAST["main"] = {"t": D.now() - 3 * 3600, "checks": [{"state": "fail", "title": "Old", "detail": "x"}]}
        self.assertEqual(self.report()[1]["health"], "No health check in the last 2 hours.")
        D.HEALTH_LAST["main"] = {"t": D.now() - 60, "checks": [
            {"state": "fail", "title": "AuthKey", "detail": "Missing at 203.0.113.5"},
            {"state": "warn", "title": "Backups", "detail": "Off.\nReally."}, {"state": "pass", "title": "Disk", "detail": "ok"}]}
        h = self.report()[1]["health"]
        self.assertRegex(h, r"\[FAIL\] AuthKey: Missing at \[(public )?ip\]")      # 203.0.113.x is a test range
        self.assertIn("[WARN] Backups: Off. Really.", h)
        self.assertNotIn("Disk", h)
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [{"state": "fail", "title": "Long", "detail": "y" * 900}]}
        self.assertLessEqual(len(self.report()[1]["health"]), 200)

    def test_features_names_only_true_switches(self):
        old = {k: D.APP.settings.get(k) for k in ("backup_on", "port", "sleep_idle")}
        self.addCleanup(D.APP.settings.data.update, old)
        D.APP.settings.data.update({"backup_on": True, "port": 8080, "sleep_idle": 30})
        f = self.report()[1]["features"]
        self.assertIn("backup_on", f)
        self.assertNotIn("port", f.split("\n")[0])
        self.assertNotIn("8080", f)
        self.assertIn("Tunnel: ", f)

    def test_dashboard_log_windows_only(self):
        log = os.path.join(self.tmp, "dashboard.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("2026-12-12 10:00:00 log started\n127.0.0.1 - GET /\nerror: could not bind 192.168.1.4\n"
                    "2026-12-12 10:01:00 dashboard crashed:\nTraceback (most recent call last):\n"
                    '  File "C:\\Users\\Bob Smithers\\es\\dashboard.py", line 1, in <module>\n    main()\n'
                    '  File "C:\\Users\\Bob Smithers\\es\\dashboard.py", line 9, in main\n    boom()\n'
                    "ValueError: bad value from BOBS-GAMING-PC\n")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "DATA_DIR", self.tmp):
            e = self.report()[1]["errors"]
        self.assertIn("Dashboard log:", e)
        self.assertIn("error: could not bind [ip]", e)
        self.assertIn("dashboard crashed", e)
        self.assertIn('File "C:\\Users\\[user]\\es\\dashboard.py", line 9, in main', e)
        self.assertNotIn("line 1, in <module>", e)
        self.assertIn("ValueError: bad value from [computer]", e)
        self.assertNotIn("GET /", e)
        with mock.patch.object(D, "IS_WIN", False):
            self.assertIn("Dashboard log: not available on this system.", self.report()[1]["errors"])

    def test_every_canary_gone_from_the_whole_report(self):
        canaries = {"key": FAKE_UUID_KEY, "hook": FAKE_HOOK, "hash": FAKE_HASH, "ip4": "203.0.113.77", "lan": "192.168.7.7",
                    "ip6": "2001:db8:85a3::8a2e:370:7334", "mail": "bob.smith@example.org", "path": r"C:\Users\Bob Smithers\x",
                    "pc": "BOBS-GAMING-PC", "player": "[TAG]Bobster", "duck": "bob.duckdns.org", "secret": SECRET_CACHE_VALUE}
        self.write_log(["[12/12/26 10:22:%02d] [ERROR] %s" % (i, v) for i, v in enumerate(canaries.values())])
        whole = "\n".join(self.report()[1].values()).lower()
        for k, v in canaries.items():
            self.assertNotIn(v.lower(), whole, k)
        for part in ("8a2e", "bobster", "smithers", "duckdns", "cachecanary", "webhookcanary", "cdcdcdcd"):
            self.assertNotIn(part, whole)


class SecFix(Base):
    """The fixes after the 1.27 security read (final-security-A.md). All values and markers are made up."""
    assertGone = Scrub.assertGone
    net_blocked = Report.net_blocked
    report = Report.report

    def setUp(self):
        super().setUp()
        self.net_blocked()
        self.addCleanup(D.HEALTH_LAST.pop, "main", None)

    def test_plain_lua_lines_only_from_our_plugin(self):
        # feedback-1: a plain [LUA] line is any plugin's print(), so also a chat echo
        self.write_log(["[12/12/26 10:22:30] [LUA] [ChatLog] <Racer_1> hello MARKER-ONE",
                        "[12/12/26 10:22:31] [LUA] [Chat] Racer_1: I got an error lol MARKER-TWO",
                        "[12/12/26 10:22:32] [LUA] Chat: x wrote [LUA] EasyServerStats: MARKER-THREE",
                        "[12/12/26 10:22:33] [LUA] EasyServerStats: titles failed: boom",
                        "[12/12/26 10:22:34] [LUA ERROR] main.lua:3: attempt to index a nil value",
                        "[12/12/26 10:22:35] [WARN] Some warning of BeamMP"])
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [
            {"id": "plugin", "state": "warn", "title": "Plugin loading",
             "detail": "2 Lua errors in the log, e.g.: [12/12/26 10:22:31] [LUA] [Chat] Racer_1: I got an error lol MARKER-TWO"}]}
        by = self.report()[1]
        whole = "\n".join(by.values())
        for m in ("MARKER-ONE", "MARKER-TWO", "MARKER-THREE", "ChatLog"):
            self.assertNotIn(m, whole)
        self.assertIn("[LUA] EasyServerStats: titles failed: boom", by["errors"])
        self.assertIn("[LUA ERROR] main.lua:3: attempt to index a nil value", by["errors"])
        self.assertIn("[WARN] Some warning of BeamMP", by["errors"])
        self.assertEqual(by["health"], "[WARN] Plugin loading: 2 Lua errors in the log")

    def test_visit_lines_of_the_dashboard_log_are_skipped(self):
        # new-1: anyone who reaches the port chooses the path of a visit line, without logging in
        log = os.path.join(self.tmp, "dashboard.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("203.0.113.77 GET /error:MARKER-FOUR/@everyone 404\n203.0.113.78 POST /crashed-MARKER-FIVE 403\n"
                    "203.0.113.79 HEAD /x/error:MARKER-SIX 401\nmonitor main: ValueError: bad thing\n")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "DATA_DIR", self.tmp):
            e = self.report()[1]["errors"]
        for m in ("MARKER-FOUR", "MARKER-FIVE", "MARKER-SIX", "@everyone"):
            self.assertNotIn(m, e)
        self.assertIn("Dashboard log:\nmonitor main: ValueError: bad thing", e)

    def test_scrub_first_then_cut(self):
        # feedback-5: an address, an IPv6 address and an e-mail address across character 300 (health: 200)
        head = "[12/12/26 10:22:33] [ERROR] "

        def at(pos, value):
            return head + "y" * (pos - len(head) - 1) + " " + value + " end"
        self.write_log([at(291, "203.0.113.77"), at(282, "2001:db8:85a3:1234:5678:9abc:def0:1234"),
                        at(286, "bob.smith@example.org")])
        pre = "[FAIL] Long: "
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [
            {"id": "x", "state": "fail", "title": "Long", "detail": "z" * (191 - len(pre) - 1) + " 198.51.100.23 end"}]}
        by = self.report()[1]
        whole = "\n".join(by.values())
        for piece in ("203.0.113", "85a3", "bob.smith", "198.51"):
            self.assertNotIn(piece, whole)
        self.assertTrue(all(len(x) <= 300 for x in by["errors"].split("\n")))
        self.assertLessEqual(len(by["health"]), 200)

    def test_discord_id_next_to_a_dot(self):
        # feedback-3
        self.assertEqual(self.scrub("not found: 123456789012345678."), "not found: [hidden].")
        self.assertEqual(self.scrub("after ...123456789012345678 here"), "after ...[hidden] here")
        self.assertEqual(self.scrub("pi 0.12345678901234567890 here"), "pi 0.12345678901234567890 here")

    def test_a_saved_number_inside_a_longer_number(self):
        # a saved value of digits only (the Discord server id) is taken out as a whole number only: inside another
        # id it used to be cut out, and the rest of that id stayed in the report
        before = D.APP.settings.get("discord_bot_guild")
        self.addCleanup(lambda: D.APP.settings.update({"discord_bot_guild": before}))
        D.APP.settings.update({"discord_bot_guild": "123456"})
        self.assertEqual(self.scrub("not found: 123456789012345678."), "not found: [hidden].")
        self.assertEqual(self.scrub("server 123456, port 30814"), "server [hidden], port 30814")
        self.assertEqual(self.scrub("id=123456;"), "id=[hidden];")

    def test_discord_invites_in_every_form(self):
        # feedback-4
        for t in ("discord.gg/abcDEF12", "http://discord.gg/abcDEF12", "https://discordapp.com/invite/abcDEF12",
                  "https://www.discord.gg/abcDEF12", "https://dsc.gg/mycrew", "discord.gg/invite/abcDEF12",
                  "https://ptb.discord.com/invite/abcDEF12", "DISCORD.GG/abcDEF12", "discord.com/invite/abcDEF12"):
            self.assertGone("join %s now" % t, "abcDEF12", "mycrew")
        self.assertEqual(self.scrub("see https://discord.com/developers/docs"), "see https://discord.com/developers/docs")

    def test_mod_and_map_names_out_of_the_health_line(self):
        # feedback-6: the detail shapes are those health_report writes
        with open(D.__file__, encoding="utf-8") as f:         # health_report itself is blocked in these tests
            src = f.read().split("\ndef health_report(", 1)[1].split("\ndef ", 1)[0]
        for shape in ('"Blocked by the virus check: %s."', '"Damaged zip files: %s."',
                      "\"The map \\\"%s\\\" isn't built in and no enabled mod contains it.\"", '"%d mod%s may be broken: %s."',
                      '" %d mods, %s to download before joining - slow connections may time out."'):
            self.assertIn(shape, src)
        why = D.modwarn_reasons({"log_n": 3}, ["zip", "log"])
        fail = ("Blocked by the virus check: BobsCrew_private_pack.zip, Kati's [VIP] pack+1.zip.\n"
                "Damaged zip files: Bobs Crew (Gold), v2.zip.\n"
                "The map \"bobs_secret_track\" isn't built in and no enabled mod contains it.")
        warn = ("2 mods may be broken: Bobs Crew (Gold), v2.zip (%s), KatiPack.zip (removed from beamng.com)."
                " 12 mods, 2.5 GB to download before joining - slow connections may time out." % why)
        for state, detail in (("fail", fail), ("warn", warn)):
            D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [
                {"id": "mods", "state": state, "title": "Mod configuration", "detail": detail}]}
            h = self.report()[1]["health"]
            for bad in ("BobsCrew", "Kati", "VIP", "Bobs Crew", "Gold", "bobs_secret"):
                self.assertNotIn(bad, h)
            if state == "fail":
                self.assertEqual(h, "[FAIL] Mod configuration: Blocked by the virus check: [mod]. Damaged zip files: [mod]. "
                                    "The map \"[map]\" isn't built in and no enabled mod contains it.")
            else:
                self.assertEqual(h[:200], ("[WARN] Mod configuration: 2 mods may be broken: [mod] (%s), [mod] (removed from "
                                           "beamng.com). 12 mods, 2.5 GB to download before joining - slow connections may "
                                           "time out." % why)[:200])

    def test_paired_computer_names(self):
        # new-3
        with mock.patch.object(D, "pi_saved", lambda: [{"ip": "192.168.1.50", "host": "BOBS-PI", "user": "bobadmin"}]), \
                mock.patch.dict(self.inst.meta, {"moved_to": {"ip": "192.168.1.60", "host": "KATIS-NAS.local", "t": 1}}):
            out = self.assertGone("Test server was moved to KATIS-NAS.local (192.168.1.60); copy to bobs-pi failed for "
                                  "bobadmin; katis-nas too", "BOBS-PI", "KATIS-NAS", "bobadmin", "192.168")
        self.assertIn("[computer]", out)

    def test_control_and_direction_characters(self):
        # hardening: a NUL can break the link, U+202E shows text backwards
        self.assertEqual(self.scrub("a\x00b‮c\x1b[31m d⁦e\tf"), "abc[31m de\tf")
        self.assertEqual(self.scrub("from 203.0.\x00113.77 x"), "from [ip] x")

    def test_a_normal_report_still_helps(self):
        self.write_log(["[12/12/26 10:22:33] [INFO] started", "[12/12/26 10:22:34] [ERROR] Couldn't bind port 30814",
                        "[12/12/26 10:22:35] [LUA] EasyServerStats: online.json write failed: disk full"])
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [{"id": "backups", "state": "warn", "title": "Backups",
                                                          "detail": "Nightly backups are off."}]}
        log = os.path.join(self.tmp, "dashboard.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("127.0.0.1 GET /api/status 200\nerror: tunnel watcher stopped\n")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "DATA_DIR", self.tmp):
            by = self.report()[1]
        self.assertIn("EasyServer %s" % D.EASY_VERSION, by["about"])
        self.assertIn("System: ", by["about"])
        self.assertIn("BeamMP-Server ", by["about"])
        self.assertTrue(by["features"].startswith("On: "))
        self.assertEqual(by["health"], "[WARN] Backups: Nightly backups are off.")
        self.assertIn("[ERROR] Couldn't bind port 30814", by["errors"])
        self.assertIn("[LUA] EasyServerStats: online.json write failed: disk full", by["errors"])
        self.assertIn("Dashboard log:\nerror: tunnel watcher stopped", by["errors"])
        self.assertNotIn("/api/status", by["errors"])


class SecFixCheck(Base):
    """Ways around the fixes above that the check of the fixes found (secfix-check.md). All values are made up."""
    assertGone = Scrub.assertGone
    net_blocked = Report.net_blocked
    report = Report.report
    TS = "[12/12/26 10:22:30] "

    def setUp(self):
        super().setUp()
        self.net_blocked()
        self.addCleanup(D.HEALTH_LAST.pop, "main", None)

    def test_cut_first_line_of_a_long_log(self):
        # feedback-1: only the last 256 KB of the log is read. That part can start in the middle of a chat line,
        # right before an "[ERROR]" the player typed: without its start it looked like a line of the server.
        chat = self.TS + "[CHAT] (0) <Eve> hi [ERROR] MARKER-CUT typed by a player"
        rest = chat[chat.index("[ERROR]"):] + "\n"
        real = self.TS + "[ERROR] a real error line\n"
        fill = self.TS + "[INFO] " + "f" * 200 + "\n"
        room = 256 * 1024 - len(rest) - len(real)
        n = (room - 40) // len(fill)
        pad = self.TS + "[INFO] " + "g" * (room - n * len(fill) - len(self.TS + "[INFO] ") - 1) + "\n"
        part = rest + fill * n + pad + real
        self.assertEqual(len(part.encode("utf-8")), 256 * 1024)           # the part that is read starts at "[ERROR]"
        self.keep_file(self.inst.SERVER_LOG)
        with open(self.inst.SERVER_LOG, "w", encoding="utf-8", newline="\n") as f:
            f.write((self.TS + "[INFO] start\n") * 50 + chat[:chat.index("[ERROR]")] + part)
        self.assertNotIn("MARKER-CUT", "\n".join(D.tail_log(2000)[0]))
        e = self.report()[1]["errors"]
        self.assertNotIn("MARKER-CUT", e)
        self.assertIn("[ERROR] a real error line", e)
        # a log that is read whole keeps its first line
        self.write_log([self.TS + "[ERROR] first line of a short log", self.TS + "[INFO] fine"])
        self.assertIn("[ERROR] first line of a short log", self.report()[1]["errors"])

    def test_file_name_a_game_asked_for(self):
        # feedback-1 and feedback-6: BeamMP's own warning repeats the file name a player's game asked for. That name
        # is the player's text (any text, with a changed game) or the name of a mod.
        self.write_log([self.TS + "[WARN] File /BobsCrew_private_pack.zip could not be accessed!",
                        self.TS + "[WARN] File MARKER-A @everyone [x](https://e.invalid) could not be accessed!",
                        self.TS + "[WARN] File MARKER-B could not be accessed! MARKER-C is not a file! MARKER-D could not be accessed!",
                        self.TS + "[WARN] File MARKER-E/ is not a file!",
                        self.TS + "[WARN] File " + "MARKER-F " * 400 + "could not be accessed!",
                        self.TS + "[WARN] File MARKER-G and no ending",
                        self.TS + "[ERROR] 3 files could not be accessed! Check the folder",
                        self.TS + "[LUA ERROR] File Resources/Server/Some/main.lua:3: boom could not be accessed!"])
        e = self.report()[1]["errors"].split("\n")
        for m in ("BobsCrew", "MARKER", "@everyone", "e.invalid"):
            self.assertNotIn(m, "\n".join(e))
        self.assertEqual(e.count(self.TS + "[WARN] File [mod] could not be accessed!"), 4)
        self.assertEqual(e.count(self.TS + "[WARN] File [mod] is not a file!"), 1)
        self.assertEqual(e.count(self.TS + "[WARN] File [mod]"), 1)
        self.assertIn(self.TS + "[ERROR] 3 files could not be accessed! Check the folder", e)     # another line: as it is
        # a plugin's own Lua error is not BeamMP's file warning: a helper needs its text
        self.assertIn(self.TS + "[LUA ERROR] File Resources/Server/Some/main.lua:3: boom could not be accessed!", e)

    def test_mod_file_names_in_log_lines(self):
        # feedback-6: Health no longer names the mod, so the log line Health counted must not name it either
        for folder, name in ((self.inst.CLIENT_DIR, "KatiPack v2 (private).zip"), (self.inst.CLIENT_DIR, "car.zip"),
                             (self.inst.DISABLED_DIR, "BobsCrew_private_pack.zip")):
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, name)
            with open(path, "wb") as f:
                f.write(b"not a real zip")
            self.addCleanup(os.remove, path)
        self.write_log([self.TS + "[ERROR] Failed to load mod KatiPack v2 (private).zip: bad header",
                        self.TS + "[WARN] Resources/Client-disabled/bobscrew_private_pack.zip is odd",
                        self.TS + "[ERROR] racecar.zip is no mod of this server, car.zip is"])
        e = self.report()[1]["errors"]
        for bad in ("KatiPack", "private", "obscrew"):
            self.assertNotIn(bad, e)
        self.assertIn("[ERROR] Failed to load mod [mod]: bad header", e)
        self.assertIn("[WARN] Resources/Client-disabled/[mod] is odd", e)
        self.assertIn("[ERROR] racecar.zip is no mod of this server, [mod] is", e)      # only the whole file name
        self.assertEqual(self.scrub("the mod KatiPack v2 (private).zip"), "the mod [mod]")

    def test_a_value_across_the_cut_of_a_very_long_line(self):
        # feedback-5: a line over 2000 characters is still cut before the scrub. The scrub can make such a line
        # short (a long run of hex digits becomes "[hidden]"), and then the piece at the cut showed in the report.
        head = self.TS + "[ERROR] dump "

        def across(start, value, at=2000):
            line = start + ("ab" * at)[:at - len(value) // 2 - len(start) - 1] + " " + value + " end"
            self.assertTrue(line[:at].endswith(value[:len(value) // 2]) and line[at:].startswith(value[len(value) // 2:]))
            return line
        values = ("203.0.113.77", "2001:db8:85a3:1234:5678:9abc:def0:1234", "bob.smith@example.org", "Ghost_Rider77",
                  "Bob Smithers", "123456789012345678")
        self.write_log([across(head, v) for v in values] + [head + "x" * 5000, head + "cd" * 1500])
        log = os.path.join(self.tmp, "dashboard.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write(across("error: dump ", "198.51.100.23") + "\n")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "DATA_DIR", self.tmp):
            e = self.report()[1]["errors"]
        for piece in ("203.0", "2001", "85a3", "bob", "smith", "Ghost", "Bob", "12345", "198.51"):
            self.assertNotIn(piece, e)
        lines = e.split("\n")
        self.assertEqual(sum(1 for x in lines if x.rstrip() == head + "[hidden]"), len(values) + 1)   # the start stays
        self.assertIn((head + "x" * 5000)[:300], lines)                  # a long line with nothing to hide: as before
        self.assertIn("error: dump [hidden]", [x.rstrip() for x in lines])
        self.assertTrue(all(len(x) <= 300 for x in lines))

    def test_a_visit_line_between_the_lines_of_a_traceback(self):
        # new-1: the line after a traceback was taken whatever it was, also a visit line written in between
        log = os.path.join(self.tmp, "dashboard.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write('Exception in thread X:\nTraceback (most recent call last):\n  File "a.py", line 1, in x\n'
                    "203.0.113.77 GET /error:MARKER-SEVEN/@everyone 404\n    boom()\nValueError: a real one\n"
                    "Traceback (most recent call last):\n203.0.113.78 POST /MARKER-EIGHT 403\n::1 GET /crashed-MARKER-NINE 404\n")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "DATA_DIR", self.tmp):
            e = self.report()[1]["errors"]
        for m in ("MARKER", "@everyone", " GET ", " POST "):
            self.assertNotIn(m, e)
        self.assertIn('Dashboard log:\nFile "a.py", line 1, in x\nValueError: a real one', e)

    def test_paired_computers_with_names_that_name_nobody(self):
        # new-3: the paired computers' names and logins are hidden now. One called SERVER with the login "server"
        # names nobody, and hiding it would take the report's own words away ("BeamMP-Server", "Server plugins")
        import platform
        import sys
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [{"id": "plugin", "state": "warn", "title": "Plugin loading",
                                                          "detail": "The server answered, the user list is fine."}]}
        self.write_log([self.TS + "[ERROR] admin command failed on the server, see the Python docs"])
        pairs = [{"ip": "192.168.1.50", "host": "SERVER", "user": "server"}, {"ip": "192.168.1.51", "host": "KATIS-PI", "user": "admin"},
                 {"ip": "192.168.1.52", "host": "beammp-server.local", "user": "easyserver"},
                 {"ip": "192.168.1.53", "host": platform.system().upper(), "user": "python"},
                 {"ip": "192.168.1.54", "host": "docker", "user": "User"}, {"ip": "192.168.1.55", "host": "nas", "user": "Administrator"}]
        with mock.patch.object(D, "pi_saved", lambda: pairs):
            by = self.report()[1]
            self.assertEqual(self.scrub("copy to KATIS-PI failed, the server is fine"), "copy to [computer] failed, the server is fine")
        about = by["about"].split("\n")
        self.assertEqual(about[0], "EasyServer %s" % D.EASY_VERSION)
        self.assertTrue(about[1].startswith("System: %s " % platform.system()), about[1])
        self.assertEqual(about[2], "Python %s" % sys.version.split()[0])
        self.assertTrue(about[3].startswith("BeamMP-Server "), about[3])
        self.assertTrue(about[6].startswith("Server plugins: "), about[6])
        self.assertEqual(by["health"], "[WARN] Plugin loading: The server answered, the user list is fine.")
        self.assertIn("[ERROR] admin command failed on the server, see the Python docs", by["errors"])
        for token in ("[user]", "[computer]"):
            self.assertNotIn(token, "\n".join(by.values()))

    def test_more_invite_sites(self):
        # feedback-4: short link sites for Discord servers
        for t in ("discord.me/mycrew", "https://discord.me/mycrew", "invite.gg/mycrew", "https://www.invite.gg/mycrew",
                  "discord.io/mycrew"):
            self.assertGone("join %s now" % t, "mycrew")

    def test_backup_folder(self):
        # new-3: the folder the backups are copied to can name another computer or a person
        old = {k: D.APP.settings.get(k) for k in ("backup_copy", "backup_copy_path")}
        self.addCleanup(D.APP.settings.data.update, old)
        D.APP.settings.data.update({"backup_copy": "folder", "backup_copy_path": "\\\\KATIS-NAS\\backups\\Bobs Crew\\"})
        D.HEALTH_LAST["main"] = {"t": D.now(), "checks": [{"id": "backups", "state": "warn", "title": "Backups", "detail": (
            "The last copy of the backups failed: \\\\KATIS-NAS\\backups\\Bobs Crew\\ isn't there - is the USB drive plugged in?")}]}
        self.assertEqual(self.report()[1]["health"], "[WARN] Backups: The last copy of the backups failed: [hidden]\\ isn't there - "
                                                     "is the USB drive plugged in?")
        # the same folder the way Python writes it in an error text (every \ twice), and a longer name that only starts so
        self.assertEqual(self.scrub("PermissionError: [Errno 13] Permission denied: "
                                    "'\\\\\\\\KATIS-NAS\\\\backups\\\\Bobs Crew\\\\EasyServer-backups\\\\x.zip.tmp'"),
                         "PermissionError: [Errno 13] Permission denied: '[hidden]\\\\EasyServer-backups\\\\x.zip.tmp'")
        self.assertEqual(self.scrub("\\\\KATIS-NAS\\backups\\Bobs Crewcut"), "\\\\KATIS-NAS\\backups\\Bobs Crewcut")
        # a folder with an address in it: another rule changes the address first, the rest must not stay
        D.APP.settings.data.update({"backup_copy_path": "\\\\192.168.1.20\\share\\Katis backups"})
        self.assertEqual(self.scrub("\\\\192.168.1.20\\share\\Katis backups isn't there"), "[hidden] isn't there")
        self.assertEqual(self.scrub("\\\\192.168.1.20\\other"), "\\\\[ip]\\other")
        # a bare drive stays; a folder like C:\Users must not stop the user folder rule
        D.APP.settings.data.update({"backup_copy_path": "E:\\"})
        self.assertEqual(self.scrub("E:\\ isn't there"), "E:\\ isn't there")
        D.APP.settings.data.update({"backup_copy_path": "C:\\Users"})
        self.assertGone("File C:\\Users\\Kovacs\\x.py and C:\\Users\\Anna Maria", "Kovacs", "Anna", "Maria")
        D.APP.settings.data.update({"backup_copy_path": "/home"})
        self.assertGone("File /home/kovacs/x.py", "kovacs")


class HealthLast(Base):
    def test_health_report_fills_health_last(self):
        self.addCleanup(D.HEALTH_LAST.pop, "main", None)
        D.HEALTH_LAST.pop("main", None)
        with mock.patch.object(D, "internet_ok", lambda: False), mock.patch.object(D, "public_ip", lambda: ""), \
                mock.patch.object(D, "tcp_open", lambda *a, **k: False):
            r = D.health_report()
        self.assertIs(D.HEALTH_LAST["main"], r)
        self.assertIsInstance(r["t"], int)

    def test_diag_setting_keys_shared(self):
        self.assertEqual(D.DIAG_SETTING_KEYS, (
            "port", "https", "remote_enabled", "relay_enabled", "flood_protect", "auto_restart", "auto_update",
            "discord_bot", "discord_bridge", "discord_status_msg", "backup_on", "sleep_on", "sleep_idle", "ntfy_enabled",
            "easy_auto_update", "easy_auto_hour", "tunnel_on"))
        self.assertIn("DIAG_SETTING_KEYS", inspect.getsource(D.diagnostic_report))
        self.assertIn("DIAG_SETTING_KEYS", inspect.getsource(D.feedback_report))
        with mock.patch.object(D, "internet_ok", lambda: False), mock.patch.object(D, "public_ip", lambda: ""), \
                mock.patch.object(D, "tcp_open", lambda *a, **k: False), \
                mock.patch.object(D, "network_check", mock.Mock(side_effect=RuntimeError("offline"))):
            text = D.diagnostic_report()
        lines = text.split("\n")
        i = lines.index("== Dashboard settings ==")
        self.assertEqual(sorted(json.loads(lines[i + 1])), sorted(list(D.DIAG_SETTING_KEYS) + ["tunnel_state"]))
        self.assertIn("== ServerConfig.toml ==", text)      # the diagnostic file keeps its wider content


if __name__ == "__main__":
    unittest.main()
