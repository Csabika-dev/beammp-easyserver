"""Security: the mod scanner stays fast on a hostile file, and UPnP only talks to the device that answered."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import random
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dashboard"))
import modscan  # noqa: E402
import upnp  # noqa: E402

# The rules as they were before the fix: the new ones must give the same answers.
OLD_LUA_PATTERNS = [
    (r"\bos\.execute\s*\(", "runs system commands (os.execute)"),
    (r"\bio\.popen\s*\(", "runs system commands (io.popen)"),
    (r"\bffi\.load\s*\(", "loads native code (ffi.load)"),
    (r"\bpackage\.loadlib\s*\(", "loads native code (package.loadlib)"),
    (r"require\s*\(?\s*[\"']socket", "opens network connections (socket)"),
    (r"\b(loadstring|load)\s*\(\s*[\"'][A-Za-z0-9+/=\\]{400,}", "runs hidden encoded code"),
    (r"(\\x[0-9a-fA-F]{2}){80,}|(\\\d{2,3}){120,}", "contains a large block of encoded bytes"),
    (r"https?://[^\s\"']+\.(exe|dll|bat|ps1|scr|msi)\b", "links to a program download"),
    (r"\bos\.remove\s*\(\s*[\"'][A-Za-z]:\\", "deletes files on the PC"),
]


def hits(code, rules=None):
    return [what for pat, what in (rules or modscan.LUA_PATTERNS)
            if (pat(code) if callable(pat) else re.search(pat, code))]


def lua_zip(test, code):
    fd, path = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    test.addCleanup(os.remove, path)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("lua/ge/extensions/x.lua", code)
    return path


class ScannerSpeed(unittest.TestCase):
    """Each of these took minutes to days per file before (one re.search, GIL held)."""
    SIZE = 2 * 1024 * 1024
    LIMIT = 20.0        # seconds for all rules together; they need well under one

    def hostile(self):
        n = self.SIZE
        return {
            "require + spaces": "require" + " " * n,
            "require( + spaces": "require(" + " " * n,
            "require + newlines": "require" + "\n" * n,
            "http:// repeated": "http://" * (n // 7),
            "https:// repeated": "https://x" * (n // 9),
            "one endless url": "http://" + "a.exex" * (n // 6),
            "hex block one short": ("\\x41" * 79 + "z") * (n // 317),
            "decimal block one short": ("\\123" * 119 + "z") * (n // 477),
            "2-digit block one short": ("\\12" * 119 + "z") * (n // 358),
            "load + spaces": "load" + " " * n,
            "load + short base64": ("load('" + "A" * 399 + "' ") * (n // 407),
            "os.execute + spaces": ("os.execute" + " " * 1000) * (n // 1010),
            "backslashes": "\\" * n,
        }

    def test_every_rule_is_fast_on_hostile_text(self):
        for name, code in self.hostile().items():
            t = time.time()
            found = hits(code)
            took = time.time() - t
            self.assertLess(took, self.LIMIT, "%s took %.1fs" % (name, took))
            self.assertEqual(found, [], name)

    def test_the_whole_scan_of_a_hostile_zip_finishes(self):
        path = lua_zip(self, "require" + " " * self.SIZE + "\n" + "http://" * (self.SIZE // 7))
        t = time.time()
        verdict, reasons = modscan.builtin_checks(path)
        self.assertLess(time.time() - t, self.LIMIT)
        self.assertEqual((verdict, reasons), ("clean", []))

    def test_a_zip_full_of_lua_is_not_read_without_end(self):
        # thousands of big Lua files pack down to almost nothing; each one costs about a second to read
        fd, path = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        self.addCleanup(os.remove, path)
        one = " " * (1024 * 1024)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for i in range(6):
                z.writestr("lua/pad%d.lua" % i, one)
            z.writestr("lua/z_last.lua", 'os.execute("x")')
        seen = []
        rule = lambda code: seen.append(len(code)) and False
        with mock.patch.object(modscan, "MAX_LUA_CHECKED", 3 * 1024 * 1024 + 10), \
                mock.patch.object(modscan, "LUA_PATTERNS", [(rule, "x")]):
            verdict, reasons = modscan.builtin_checks(path)
        self.assertEqual(seen, [1024 * 1024] * 3, "only the first 3 MB may reach the rules")
        self.assertEqual(verdict, "warning")
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("more Lua script than can be checked", reasons[0])
        # the real limit leaves every real mod alone and is far below what a zip may hold
        self.assertGreaterEqual(modscan.MAX_LUA_CHECKED, 16 * 1024 ** 2)
        self.assertLessEqual(modscan.MAX_LUA_CHECKED, 64 * 1024 ** 2)
        # under the limit nothing changes
        verdict, reasons = modscan.builtin_checks(path)
        self.assertEqual((verdict, len(reasons)), ("warning", 1))
        self.assertIn("os.execute", reasons[0])

    def test_no_rule_has_two_whitespace_runs_in_a_row(self):
        # the shape of the bug: \s*\(?\s* - both runs can eat the same blanks
        for pat, what in modscan.LUA_PATTERNS:
            if not callable(pat):
                self.assertIsNone(re.search(r"\\s[*+]\s*(\\\(\?)?\s*\\s[*+]", pat), what)


class ScannerStillDetects(unittest.TestCase):
    BAD = {
        "opens network connections (socket)": [
            'local s = require("socket")', "require 'socket.http'", 'require"socket"', "require  (  'socket'",
            'require\n(\n"socket")', "require\t'socket"],
        "links to a program download": [
            'x = "http://evil.example/a.exe"', "https://a.b/c/d.ps1 ", "http://x/y.msi", "http://http://a.dll",
            "see http://a/b.bat.", "http://a/readme.txt.exe", "http://a.scr?x=1", "http://a/b.txtx https://c/d.exe"],
        "contains a large block of encoded bytes": [
            "\\x41" * 80, "z" + "\\x4f" * 200 + "z", "\\065" * 120, "\\65" * 120, "\\65\\066" * 60,
            "\\x41" * 79 + " " + "\\x41" * 80],
        "runs system commands (os.execute)": ['os.execute("calc")', "os.execute  ('x')"],
        "runs system commands (io.popen)": ['io.popen ("x")'],
        "loads native code (ffi.load)": ['ffi.load("x")'],
        "loads native code (package.loadlib)": ['package.loadlib("a", "b")'],
        "runs hidden encoded code": ['loadstring("' + "QUJD" * 100 + '")', "load ( '" + "A" * 400],
        "deletes files on the PC": ["os.remove('C:\\\\Windows')"],
    }
    FINE = [
        "", 'local json = require("json")', "require('socketx') -- still socket*", "-- http://beamng.com/game/",
        'url = "https://example.com/mod.zip"', "http://a/b.executable", "http://a/b.exe_", "http:// a.exe",
        'x = "http://a/" .. "b.exe"', ".exe http://a/b", "http://.exe", "\\x41" * 79, "\\065" * 119,
        "os.executed()", "upload('x')", "load('" + "A" * 399 + "')",
    ]

    def test_bad_code_is_found(self):
        for what, samples in self.BAD.items():
            for code in samples:
                self.assertIn(what, hits(code), code[:60])

    def test_the_new_rules_agree_with_the_old_ones(self):
        samples = [c for v in self.BAD.values() for c in v] + self.FINE
        for code in samples:
            self.assertEqual(hits(code), hits(code, OLD_LUA_PATTERNS), code[:60])
        # http://a/b.exe_ and friends: make sure FINE really is fine apart from the noted socketx
        self.assertEqual(hits("http://a/b.exe_"), [])
        self.assertEqual(hits("http://.exe"), [])

    def test_random_text_gives_the_same_answers_as_before(self):
        rnd = random.Random(20261129)
        bits = ["require", " ", "\t", "\n", "(", "'", '"', "socket", "http://", "https://", "http:/", "a", "/", ".",
                ".exe", ".dll", ".ps1", ".msi", "x", "_", "\\x41", "\\x4", "\\12", "\\123", "\\1234", "\\", "1",
                "os.execute", "io.popen", "load", "loadstring", "os.remove", "C:\\", "QUJD" * 100, "ffi.load",
                "\\x41" * 79, "\\x41" * 80, "\\12" * 119, "\\123" * 60, "\\12" * 60]
        differ = 0
        for _ in range(4000):
            code = "".join(rnd.choice(bits) for _ in range(rnd.randint(1, 14)))
            old, new = hits(code, OLD_LUA_PATTERNS), hits(code)
            self.assertEqual(new, old, repr(code[:200]))
            differ += bool(new)
        self.assertGreater(differ, 200, "the random text should trip the rules often enough to mean something")

    def test_a_real_zip_still_gets_its_warnings(self):
        path = lua_zip(self, 'local s = require ( "socket" )\nlocal u = "http://x.example/get.exe"\n')
        verdict, reasons = modscan.builtin_checks(path)
        self.assertEqual(verdict, "warning")
        self.assertEqual(len(reasons), 2, reasons)
        self.assertTrue(any("socket" in r for r in reasons) and any("program download" in r for r in reasons))


# --------------------------------------------------------------------------- UPnP
class SsdpLiar:
    """Answers the search from 127.0.0.1 with whatever LOCATION it is told to."""

    def __init__(self, location):
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.addr = self.udp.getsockname()
        self.location = location
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                data, addr = self.udp.recvfrom(2048)
            except OSError:
                return
            if b"M-SEARCH" in data:
                self.udp.sendto(("HTTP/1.1 200 OK\r\nST: x\r\nLOCATION: %s\r\n\r\n" % self.location).encode(), addr)

    def close(self):
        self.udp.close()


class Web:
    """A tiny local web server that counts what reaches it."""

    def __init__(self, redirect_to=None):
        web = self
        self.seen = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                web.seen.append((self.command, self.path))
                if redirect_to:
                    self.send_response(307)
                    self.send_header("Location", redirect_to)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = b"<root/>"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer()

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.answer()

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


SVC = "urn:schemas-upnp-org:service:WANIPConnection:1"


def description(control, url_base=None):
    return ('<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0">%s<device>'
            '<friendlyName>R</friendlyName><serviceList><service><serviceType>%s</serviceType>'
            '<controlURL>%s</controlURL></service></serviceList></device></root>'
            % ("<URLBase>%s</URLBase>" % url_base if url_base else "", SVC, control)).encode()


class UPnPDiscovery(unittest.TestCase):
    def liar(self, location):
        s = SsdpLiar(location)
        self.addCleanup(s.close)
        return s

    def test_an_answer_pointing_at_another_host_is_ignored(self):
        for loc in ("http://127.0.0.2:8080/d.xml", "http://192.168.1.1/d.xml", "http://203.0.113.9/d.xml",
                    "http://localhost/d.xml", "http://127.0.0.1@192.168.1.1/d.xml", "http://192.168.1.1\\@127.0.0.1/d.xml",
                    "https://127.0.0.1/d.xml", "file:///etc/passwd", "http://[::1]/d.xml", "http://2130706433/d.xml"):
            s = self.liar(loc)
            self.assertEqual(upnp.discover(timeout=0.8, addr=s.addr), [], loc)
            self.assertIsNone(upnp.find_gateway(timeout=0.8, addr=s.addr), loc)

    def test_an_answer_pointing_at_its_own_sender_is_used(self):
        s = self.liar("http://127.0.0.1:1/d.xml")
        self.assertEqual(upnp.discover(timeout=0.8, addr=s.addr), ["http://127.0.0.1:1/d.xml"])

    def real_search(self, answers):
        """discover() as the dashboard calls it (the real multicast address), with the network replaced."""
        sent = []

        class Net:
            def __init__(self, *a):
                self.left = list(answers)

            def setsockopt(self, *a):
                pass

            def settimeout(self, t):
                pass

            def sendto(self, data, to):
                sent.append(to)

            def recvfrom(self, n):
                if not self.left:
                    raise OSError("done")
                sender, loc = self.left.pop(0)
                return ("HTTP/1.1 200 OK\r\nLOCATION: %s\r\n\r\n" % loc).encode("latin-1"), (sender, 1900)

            def close(self):
                pass

        with mock.patch.object(upnp.socket, "socket", Net):
            found = upnp.discover(timeout=0.5)
        self.assertEqual(set(sent), {upnp.SSDP_ADDR})
        return found

    def test_a_real_search_believes_only_a_home_device_naming_itself(self):
        self.assertEqual(self.real_search([("192.168.1.1", "http://192.168.1.1:5000/rootDesc.xml")]),
                         ["http://192.168.1.1:5000/rootDesc.xml"])
        for sender, loc in (
                ("192.168.1.66", "http://127.0.0.1:8080/d.xml"),      # this computer's own services
                ("127.0.0.1", "http://127.0.0.1:8080/d.xml"),         # ... even "from" this computer
                ("192.168.1.66", "http://192.168.1.1/d.xml"),         # another device
                ("192.168.1.66", "http://192.168.001.066/d.xml"),     # read differently by different code
                ("10.0.0.1", "http://010.0.0.1/d.xml"),
                ("192.168.1.66", "http://192.168.1.66:80@127.0.0.1/d.xml"),
                ("8.8.8.8", "http://8.8.8.8/d.xml"),                   # not on a home network
                ("100.64.0.1", "http://100.64.0.1/d.xml")):
            self.assertEqual(self.real_search([(sender, loc)]), [], (sender, loc))

    def test_who_may_be_the_router(self):
        ok = upnp._may_be_router
        for ip in ("192.168.1.1", "10.0.0.138", "172.16.0.1", "172.31.255.254", "169.254.1.1"):
            self.assertTrue(ok(ip, upnp.SSDP_ADDR), ip)
        for ip in ("8.8.8.8", "203.0.113.7", "172.32.0.1", "100.64.0.1", "0.0.0.0", "224.0.0.1", "239.255.255.250", "nonsense", "::1", ""):
            self.assertFalse(ok(ip, upnp.SSDP_ADDR), ip)
        # this computer is never "the router" for a real search on the network
        self.assertFalse(ok("127.0.0.1", upnp.SSDP_ADDR))
        self.assertTrue(ok("127.0.0.1", ("127.0.0.1", 1900)))

    def test_only_plain_http_ip_urls_count(self):
        self.assertEqual(str(upnp._url_host("http://192.168.1.1:5000/rootDesc.xml")), "192.168.1.1")
        self.assertEqual(str(upnp._url_host("http://192.168.1.1")), "192.168.1.1")
        for bad in ("https://192.168.1.1/", "http://router.lan/", "http://192.168.1.1@10.0.0.1/", "http://999.1.1.1/",
                    "http://192.168.1.1\\@127.0.0.1/", "http://192.168.1.1/a b", "ftp://192.168.1.1/", "file:///x",
                    "http://192.168.1.1:x/", " http://192.168.1.1/", "http://192.168.1.1/\r\nHost: x", "", None,
                    "http://192.168.1.1/\n", "http://192.168.01.1/", "http://010.0.0.1/", "http://0177.0.0.1/",
                    "http://\u0661\u0669\u0662.168.1.1/", "http://192.168.1.1:\u0668\u0660/", "http://192.168.1/",
                    "HTTP://192.168.1.1/", "http://192.168.1.1:80:80/", "http://192.168.1.1?x", "http://192.168.1.1#x"):
            self.assertIsNone(upnp._url_host(bad), bad)


class UPnPControlUrl(unittest.TestCase):
    BASE = "http://192.168.1.1:5000/rootDesc.xml"

    def test_the_usual_shapes_work(self):
        find = upnp._find_service
        self.assertEqual(find(description("/ctl/IPConn"), self.BASE), (SVC, "http://192.168.1.1:5000/ctl/IPConn", "R"))
        self.assertEqual(find(description("ctl"), self.BASE)[1], "http://192.168.1.1:5000/ctl")
        # another port on the same router is normal
        self.assertEqual(find(description("http://192.168.1.1:49152/ctl"), self.BASE)[1], "http://192.168.1.1:49152/ctl")
        self.assertEqual(find(description("/ctl", "http://192.168.1.1:49152/"), self.BASE)[1], "http://192.168.1.1:49152/ctl")

    def test_a_control_url_on_another_host_is_refused(self):
        find = upnp._find_service
        for ctl in ("http://127.0.0.1:8080/x", "http://192.168.1.50/ctl", "//127.0.0.1/x", "https://192.168.1.1/ctl",
                    "file:///etc/passwd", "ftp://192.168.1.1/x", "http://192.168.1.1@127.0.0.1/x",
                    "http://localhost/x", "http://192.168.1.1\\@127.0.0.1/x"):
            self.assertIsNone(find(description(ctl), self.BASE), ctl)
        for base in ("http://127.0.0.1:8080/", "http://192.168.1.50/", "https://192.168.1.1/", "file:///"):
            self.assertIsNone(find(description("/ctl", base), self.BASE), base)

    def test_a_fake_router_cannot_aim_the_commands_at_this_computer(self):
        # the description is served from the "router" (a.port), the control URL names another local service
        victim = Web()
        self.addCleanup(victim.close)

        router = Web()
        self.addCleanup(router.close)
        xml = description("http://127.0.0.2:%d/x" % victim.port)
        self.assertIsNone(upnp._find_service(xml, "http://127.0.0.1:%d/d.xml" % router.port))
        self.assertEqual(victim.seen, [])


class UPnPOpener(unittest.TestCase):
    def test_redirects_are_not_followed(self):
        target = Web()
        self.addCleanup(target.close)
        bouncer = Web(redirect_to="http://127.0.0.1:%d/secret" % target.port)
        self.addCleanup(bouncer.close)
        with self.assertRaises(urllib.error.HTTPError):
            upnp._OPEN("http://127.0.0.1:%d/d.xml" % bouncer.port, timeout=3)
        with self.assertRaises(upnp.UPnPError):
            upnp._soap("http://127.0.0.1:%d/ctl" % bouncer.port, SVC, "GetExternalIPAddress", [])
        self.assertEqual(len(bouncer.seen), 2)
        self.assertEqual(target.seen, [], "the redirect was followed")

    def test_only_http_can_be_opened(self):
        here = "file:///" + os.path.abspath(__file__).replace("\\", "/")
        for url in (here, "https://127.0.0.1:1/", "ftp://127.0.0.1:1/x"):
            with self.assertRaises(urllib.error.URLError, msg=url):
                upnp._OPEN(url, timeout=2)

    def test_no_proxy_is_used(self):
        handlers = [h.__class__.__name__ for h in upnp._OPEN.__self__.handlers]
        self.assertEqual(sorted(handlers), ["HTTPDefaultErrorHandler", "HTTPErrorProcessor", "HTTPHandler", "UnknownHandler"])


if __name__ == "__main__":
    unittest.main()
