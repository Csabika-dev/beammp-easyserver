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
