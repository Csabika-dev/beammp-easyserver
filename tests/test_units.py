"""Unit tests: small functions that protect the server. Each security fix has a test here so it can't
silently come back."""
import os
import socket
import sys
import time
import unittest
from unittest import mock

import harness  # noqa: F401  (sets up a throw-away server folder first)
import testguard
from harness import D


class Redaction(unittest.TestCase):
    """The AuthKey must never end up in config history, comparisons or diagnostic reports."""

    FORMS = ('AuthKey = "abc-SECRET-123"', "AuthKey = 'abc-SECRET-123'", "AuthKey='abc-SECRET-123'",
             'AuthKey = """abc-SECRET-123"""', "AuthKey = '''abc-SECRET-123'''", '  authkey = "abc-SECRET-123"',
             "AUTHKEY = abc-SECRET-123", 'AuthKey="abc-SECRET-123" # comment')

    def test_history_redaction_every_toml_form(self):
        for line in self.FORMS:
            self.assertNotIn("SECRET", D.redact_key(line), line)

    def test_report_redaction_every_toml_form(self):
        for line in self.FORMS:
            self.assertNotIn("SECRET", D.redact(line), line)

    def test_redacted_config_still_parses(self):
        cfg = "[General]\nName = \"x\"\nAuthKey = 'abc-SECRET-123'\nPort = 30814\n"
        g = D.toml_parse(D.redact_key(cfg))[0]["General"]
        self.assertEqual(g["AuthKey"], "")
        self.assertEqual(g["Port"], 30814)

    def test_report_hides_webhooks_and_tokens(self):
        # A made-up token, put together at run time so secret scanners
        # don't mistake it for a real one.
        fake = ".".join(["MTA5ODc2NTQzMjEwOTg3NjU0", "GhIjKl",
                         "aBcDeFgHiJkLmNoPqRsTuVwXyZ012345"])
        t = D.redact("hook https://discord.com/api/webhooks/123/abcDEF token " + fake)
        self.assertNotIn("abcDEF", t)
        self.assertNotIn("aBcDeFgHiJ", t)


class RedactPublicIp(unittest.TestCase):
    """1.27: a public IPv4 is hidden in the diagnostic report also at the end of a sentence, after dots and with
    leading zeros. Private addresses look the same as before. Made-up documentation addresses only: Python counts
    192.0.2.x, 198.51.100.x and 203.0.113.x as private, so here they count as public (like a real home address)."""

    def setUp(self):
        import ipaddress
        nets = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
        real = ipaddress.IPv4Address.is_private
        p = mock.patch.object(ipaddress.IPv4Address, "is_private",
                              property(lambda a: False if any(a in n for n in nets) else real.fget(a)))
        p.start()
        self.addCleanup(p.stop)

    def test_public_ip_hidden_everywhere(self):
        for text in ("connection from 203.0.113.9.", "from 198.51.100.7. Then it stopped", "...203.0.113.44",
                     "at 203.0.113.9", "203.0.113.9:30814 refused", "(198.51.100.20)", "ip=203.000.113.009",
                     "peer 198.51.100.7, 203.0.113.8."):
            out = D.redact(text)
            self.assertNotIn("203.", out, text)
            self.assertNotIn("198.", out, text)
            self.assertIn("[public ip]", out, text)
        self.assertEqual(D.redact("connection from 203.0.113.9."), "connection from [public ip].")
        self.assertEqual(D.redact("...203.0.113.44"), "...[public ip]")

    def test_private_addresses_unchanged(self):
        for text in ("lan 192.168.1.5. ok", "bind 0.0.0.0:30814", "local 127.0.0.1.", "10.0.0.7",
                     "router 192.168.001.010 up", "172.16.0.3:8080"):
            self.assertEqual(D.redact(text), text)

    def test_no_address_stays(self):
        for text in ("1.2.3.4.5", "999.1.1.1", "203.0.113.256", "version 1.26.0", "v2.3.4", "12.203.0.113.9"):
            self.assertEqual(D.redact(text), text)


class Names(unittest.TestCase):
    def test_upload_names_stay_in_the_mods_folder(self):
        for bad, want in (("../../evil.zip", "evil.zip"), ("/etc/evil.zip", "evil.zip"), ("a/../../b.zip", "b.zip")):
            self.assertEqual(D.safe_zip_name(bad), want)
        for bad in ("evil.exe", ".zip", "ok.zip\x00.txt", "x" * 300 + ".zip", None, 5):
            self.assertIsNone(D.safe_zip_name(bad), repr(bad))

    def test_reserved_windows_names_refused(self):
        for bad in ("CON.zip", "con.ZIP", "nul.zip", "lpt1.zip", "COM3.zip", "aux.tar.zip"):
            self.assertIsNone(D.safe_zip_name(bad), bad)
        for ok in ("console.zip", "NULmap.zip", "map (v2).zip"):
            self.assertEqual(D.safe_zip_name(ok), ok)

    def test_player_names_lose_formatting(self):
        self.assertEqual(D.clean_player_name("@everyone **x** <@123> [a](b)"), "everyone x 123 ab")

    def test_discord_escape_blocks_pings_formatting_and_masked_links(self):
        t = D.discord_escape("[Free mods](https://evil.example) @everyone **bold** <@1>")
        self.assertNotIn("[Free mods](", t)
        self.assertNotIn("@everyone", t.replace("\\@", ""))
        self.assertIn("\\[", t)
        self.assertIn("\\*\\*", t)


class Webhook(unittest.TestCase):
    """The custom alert webhook may only reach the internet, never the home network."""

    def _resolve(self, mapping):
        real = socket.getaddrinfo

        def fake(host, *a, **k):
            if host in mapping:
                fam = socket.AF_INET6 if ":" in mapping[host][0] else socket.AF_INET
                return [(fam, 1, 6, "", (ip, 443)) for ip in mapping[host]]
            return real(host, *a, **k)
        return mock.patch("socket.getaddrinfo", fake)

    def test_internal_targets_refused(self):
        for h in ("127.0.0.1", "localhost", "169.254.169.254", "192.168.1.1", "10.0.0.1", "::1",
                  "100.64.0.1", "::ffff:127.0.0.1", "0.0.0.0"):
            self.assertFalse(D.public_host(h), h)
        # a number written in hex is this computer too (what the C library makes of it; no DNS in tests)
        with self._resolve({"0x7f000001": ["127.0.0.1"]}):
            self.assertFalse(D.public_host("0x7f000001"))

    def test_public_targets_allowed(self):
        with self._resolve({"hooks.example": ["34.236.124.18"], "v6.example": ["2606:4700::1111"]}):
            self.assertTrue(D.public_host("hooks.example"))
            self.assertTrue(D.public_host("v6.example"))

    def test_name_with_any_private_address_refused(self):
        with self._resolve({"rebind.example": ["8.8.8.8", "10.0.0.5"]}):
            self.assertFalse(D.public_host("rebind.example"))

    def test_url_shape(self):
        self.assertTrue(D.valid_custom_webhook("https://hooks.slack.com/services/x"))
        for bad in ("http://hooks.slack.com/x", "https://10.0.0.1@evil.com/", "https://x.com:99999/", "https://a b.com/", "", None):
            self.assertFalse(D.valid_custom_webhook(bad), repr(bad))


class LogExplainer(unittest.TestCase):
    def test_hostile_log_is_fast(self):
        """Player chat ends up in the log: crafted lines must not freeze the dashboard."""
        t = time.perf_counter()
        D.explain_log(("[CHAT] x: " + "backend proxy authkey attempt to " * 200 + "\n") * 2000)
        self.assertLess(time.perf_counter() - t, 3.0)

    def test_huge_log_stops_in_time(self):
        t = time.perf_counter()
        g = D.explain_log(("[ERROR] backend " * 40 + "\n") * 400000, budget=1.0)
        self.assertLess(time.perf_counter() - t, 3.0)
        self.assertTrue(any(x["id"] == "_partial" for x in g))

    def test_known_errors_recognised(self):
        cases = {"[ERROR] bind() failed: Address already in use": "port_busy",
                 "[LUA ERROR] main.lua:12: attempt to index a nil value": "lua_error",
                 "[ERROR] POST to https://backend.beammp.com/heartbeat failed": "backend_down",
                 "[WARN] Failed to unset IP_V6ONLY on TCP": "ipv6",
                 "[ERROR] something nobody knows": "unknown_error"}
        for line, rid in cases.items():
            self.assertEqual(D.explain_line(line)["id"], rid, line)
        self.assertIsNone(D.explain_line("[INFO] all good"))


class Roles(unittest.TestCase):
    def test_role_matrix(self):
        r = D.required_role
        self.assertEqual(r("POST", "/api/users"), "owner")
        self.assertEqual(r("POST", "/api/integrations"), "admin")   # like the Discord webhook and email
        self.assertEqual(r("POST", "/api/statuspage"), "owner")
        self.assertEqual(r("POST", "/api/password"), "owner")
        self.assertEqual(r("POST", "/api/settings"), "admin")
        self.assertEqual(r("POST", "/api/preset"), "admin")
        self.assertEqual(r("POST", "/api/config/restore"), "admin")
        self.assertEqual(r("POST", "/api/tools"), "admin")
        self.assertEqual(r("POST", "/api/players/act"), "moderator")
        self.assertEqual(r("POST", "/api/maintenance"), "moderator")
        self.assertEqual(r("POST", "/api/logout"), "viewer")
        self.assertEqual(r("GET", "/api/modpack"), "admin")
        self.assertEqual(r("GET", "/api/export"), "admin")
        self.assertEqual(r("GET", "/api/overview"), "viewer")

    def test_unknown_write_defaults_to_admin(self):
        """A new endpoint someone forgets to classify must not be open to moderators."""
        self.assertEqual(D.required_role("POST", "/api/some/new/thing"), "admin")

    def test_password_hashing(self):
        h = D.hash_password("correct horse")
        self.assertTrue(D.check_password("correct horse", h))
        self.assertFalse(D.check_password("wrong", h))
        self.assertNotIn("correct", h)


class Config(unittest.TestCase):
    def test_diff_finds_changes_and_hides_key(self):
        a = '[General]\nName = "A"\nMaxPlayers = 8\nAuthKey = "abc-SECRET-1"\n'
        b = '[General]\nName = "B"\nMaxPlayers = 8\nAuthKey = "abc-SECRET-2"\n'
        d = D.config_diff(a, b)
        self.assertEqual([c["key"] for c in d["changes"]], ["General.Name"])
        self.assertNotIn("SECRET", repr(d))

    def test_toml_set_round_trip(self):
        t = D.toml_set('[General]\nName = "x"\n', "General", "MaxPlayers", 12)
        self.assertEqual(D.toml_parse(t)[0]["General"]["MaxPlayers"], 12)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsSleep(unittest.TestCase):
    """The real Windows calls up to the last one (64-bit handles used to crash here); only the sleep itself is faked."""

    def test_reaches_windows_sleep_call(self):
        import ctypes
        real = ctypes.WinDLL
        asked = []

        class FakeFn:
            argtypes = restype = None

            def __init__(self, result):
                self.result = result

            def __call__(self, *a):
                asked.append(a)
                return self.result

        class FakePowrprof:
            def __init__(self, result):
                self.SetSuspendState = FakeFn(result)

        # the guard's win_sleep refuses; the real one runs only while ctypes.WinDLL is replaced (tests/testguard.py)
        win_sleep = testguard.real("dashboard.win_sleep")
        for result, ok in ((1, True), (0, False)):
            asked.clear()
            with mock.patch.object(ctypes, "WinDLL", lambda name, **kw: FakePowrprof(result) if name == "powrprof" else real(name, **kw)):
                if ok:
                    win_sleep()
                else:
                    with self.assertRaises(OSError):
                        win_sleep()
            self.assertEqual(asked, [(False, False, False)])


class WindowsStartOnce(unittest.TestCase):
    """While start-server.ps1 is still virus-checking the mods, the server isn't running yet. The
    dashboard used to see that as a crash and start a second copy."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "BeamMP-EasyServer"))
        self.procs = []                     # (pid, name, command line) that Windows "has" right now
        self.started = []
        # the real look-up and start (the guard's refuse, or answer only made-up rows): every call below goes
        # through run_patched, which replaces subprocess.run and Popen with made-up ones (tests/testguard.py)
        for obj, name, real in ((D, "win_server_pids", "dashboard.win_server_pids"),
                                (D.ServerManager, "_win_start", "dashboard.ServerManager._win_start")):
            p = mock.patch.object(obj, name, testguard.real(real))
            p.start()
            self.addCleanup(p.stop)
        self.srv = D.ServerManager(mock.Mock(id="main", meta={}, SERVER_DIR=self.tmp, CLIENT_DIR=os.path.join(self.tmp, "Client"),
                                          DISABLED_DIR=os.path.join(self.tmp, "Client-disabled")))

    def cim(self, *a, **k):
        out = "".join("%d|0|0|%s||%s\n" % p for p in self.procs)      # no exe path: Windows hid it (stays main)
        return mock.Mock(stdout=out, returncode=0)

    def mark(self, pid, iid="main"):
        with open(os.path.join(self.tmp, "BeamMP-EasyServer", "starting." + iid), "w") as f:
            f.write(str(pid))

    def run_patched(self, fn):
        with mock.patch.object(D, "IS_WIN", True), mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}), \
                mock.patch.object(D.subprocess, "run", self.cim), \
                mock.patch.object(D.subprocess, "Popen", lambda *a, **k: self.started.append(a[0])):
            D._WIN_PIDS["t"] = 0
            return fn()

    LAUNCH = r'powershell.exe -NoProfile -File C:\BeamMP-Server\EasyServer\start-server.ps1 -Auto -Server main'

    def test_which_server_a_start_script_is_for(self):
        self.assertEqual(D.launcher_server(self.LAUNCH), "main")
        self.assertEqual(D.launcher_server(r'powershell -File "C:\x\start-server.ps1"'), "main")
        self.assertEqual(D.launcher_server(r'powershell -File C:\x\start-server.ps1 -Auto -Server "Drift2"'), "drift2")
        self.assertIsNone(D.launcher_server(r'powershell -File C:\x\add-mods.ps1'))

    def test_checking_mods_counts_as_starting_and_is_not_started_again(self):
        self.procs = [(900, "powershell.exe", self.LAUNCH)]
        self.mark(900)
        self.assertEqual(self.run_patched(lambda: self.srv.real_status())["state"], "starting")
        self.assertIs(self.run_patched(self.srv._win_start), False)
        self.assertEqual(self.started, [])

    def test_left_over_marker_does_not_block_a_start(self):
        self.mark(900)                       # that script is gone (killed, PC restarted)
        self.assertEqual(self.run_patched(lambda: self.srv.real_status())["state"], "stopped")
        self.run_patched(self.srv._win_start)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.run_patched(lambda: self.srv.real_status())["state"], "starting")    # just launched

    def test_crash_still_shows_as_stopped(self):
        # the server ran, then crashed; its start script is only closing its window now
        self.procs = [(900, "powershell.exe", self.LAUNCH)]
        self.assertEqual(self.run_patched(lambda: self.srv.real_status())["state"], "stopped")
        self.run_patched(self.srv._win_start)
        self.assertEqual(len(self.started), 1)

    def test_running_server_is_not_started_twice(self):
        self.procs = [(901, "BeamMP-Server.exe", r'BeamMP-Server.exe --config="C:\x\ServerConfig.run.toml"')]
        self.assertEqual(self.run_patched(lambda: self.srv.real_status())["state"], "running")
        self.assertIs(self.run_patched(self.srv._win_start), False)
        self.assertEqual(self.started, [])

    def test_stop_while_checking_mods_stops_the_start_script(self):
        self.procs = [(900, "powershell.exe", self.LAUNCH)]
        self.mark(900)
        killed = []
        real = self.cim

        def run(cmd, *a, **k):
            if cmd[0] == "taskkill":
                killed.append(cmd[2])
                return mock.Mock(stdout="", returncode=0)
            return real(cmd, *a, **k)
        with mock.patch.object(D.time, "sleep", lambda s: None):
            with mock.patch.object(D, "IS_WIN", True), mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}), \
                    mock.patch.object(D.subprocess, "run", run):
                D._WIN_PIDS["t"] = 0
                self.srv.real_action("stop")
        self.assertEqual(killed, ["900"])


class ExpiredCertificates(unittest.TestCase):
    """Windows keeps expired copies of some roots; Python used to trust them and refused ntfy.sh."""

    @unittest.skipUnless(sys.platform == "win32", "reads the Windows certificate store")
    def test_reads_the_end_date_like_python_does(self):
        import ssl
        import tempfile
        checked = 0
        for der, enc, _ in ssl.enum_certificates("ROOT")[:25]:
            if enc != "x509_asn":
                continue
            with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
                f.write(ssl.DER_cert_to_PEM_cert(der))
            want = ssl.cert_time_to_seconds(ssl._ssl._test_decode_cert(f.name)["notAfter"])
            os.remove(f.name)
            self.assertEqual(D.der_not_after(der), want)
            checked += 1
        self.assertGreater(checked, 5)

    def test_broken_certificate_gives_none(self):
        self.assertIsNone(D.der_not_after(b"\x30\x03\x02\x01"))

    def test_expired_ones_are_left_out(self):
        import ssl
        good, old = b"good", b"old"
        loaded = []

        class Ctx:
            def load_verify_locations(self, cadata):
                loaded.append(cadata)

        with mock.patch.object(D, "IS_WIN", True), \
                mock.patch.object(ssl, "enum_certificates", lambda s: [(good, "x509_asn", True), (old, "x509_asn", True)], create=True), \
                mock.patch.object(D, "der_not_after", lambda d: time.time() + (86400 if d == good else -86400)), \
                mock.patch.object(ssl, "SSLContext", lambda proto: Ctx()):
            D._TRUST["data"] = None
            D.tls_context()
        D._TRUST["data"] = None
        self.assertEqual(loaded, [good + good])          # ROOT and CA both list it here


class JoinWaits(unittest.TestCase):
    """The Mods page shows how long joining really took, measured by the game plugin."""

    def test_typical_slowest_and_gave_up(self):
        t = D.now()
        evs = [{"t": t - 60, "ev": "loaded", "secs": s} for s in (30, 40, 50, 60, 70, 80, 90, 100, 110, 400)]
        evs += [{"t": t - 60, "ev": "gaveup", "secs": 200}, {"t": t - 60, "ev": "gaveup", "secs": 2},   # 2 s = misclick
                {"t": t - 9 * 86400, "ev": "loaded", "secs": 9999},                                       # too old
                {"t": t - 60, "ev": "loaded", "secs": "x"}, {"t": t - 60, "ev": "loaded", "secs": -5}]
        w = D.join_waits(7, evs)
        self.assertEqual((w["joins"], w["typical"], w["slowest"], w["gave_up"], w["gave_up_after"]), (10, 80, 400, 1, 200))

    def test_nothing_measured_yet(self):
        self.assertEqual(D.join_waits(7, []), {"days": 7, "joins": 0, "gave_up": 0})
