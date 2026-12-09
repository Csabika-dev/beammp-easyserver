"""1.26.0 polish, server side: gzip and browser caching for the public files that only change with an update (S-1,
S-2), "no-store" kept on every /api answer and the page, and the GPL-3.0 licence note not shown on a new install (F-5).
No network: the dashboard runs in-process (harness)."""
import gzip
import json
import os
import re
import shutil
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

import harness
from harness import D, Client

GZ = {"Accept-Encoding": "gzip, deflate, br"}


def raw_get(base, path, headers=None, method="GET"):
    """A plain request (no cookies): (status, raw body bytes, headers). urllib never decompresses by itself."""
    req = urllib.request.Request(base + path, headers=dict(headers or {}), method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def expected_page(nonce):
    return D.APP.page.replace("__NONCE__", nonce).replace("__VERSION__", D.EASY_VERSION).encode("utf-8")


def nonce_of(h):
    return re.search(r"'nonce-([^']+)'", h.get("Content-Security-Policy")).group(1)


class Helpers(unittest.TestCase):
    def test_accepts_gzip(self):
        for v in ("gzip", "GZIP", "gzip, deflate, br", "br;q=1.0, gzip;q=0.8", "x-gzip", "deflate, gzip ;q=0.5"):
            self.assertTrue(D.accepts_gzip(v), v)
        for v in (None, "", "identity", "br", "deflate", "gzip;q=0", "gzip; q=0.0", "gzip;q=nonsense", "gzipped"):
            self.assertFalse(D.accepts_gzip(v), v)

    def test_etag_matches(self):
        self.assertTrue(D.etag_matches('"abc"', '"abc"'))
        self.assertTrue(D.etag_matches('"x", W/"abc"', '"abc"'))
        self.assertTrue(D.etag_matches("*", '"abc"'))
        self.assertFalse(D.etag_matches(None, '"abc"'))
        self.assertFalse(D.etag_matches('"abd"', '"abc"'))
        self.assertFalse(D.etag_matches('"abc-gz"', '"abc"'))

    def test_page_gzip_any_nonce_and_pieces(self):
        for src in ("a__NONCE__b__NONCE__c" * 300, "__NONCE____NONCE__", "no nonce at all " * 500, "x__NONCE__",
                    "<p>__VERSION__ é ü 中</p>__NONCE__" + "z" * 70000):
            for nonce in ("abc", D.secrets.token_urlsafe(16)):
                want = src.replace("__VERSION__", "9.9.9").replace("__NONCE__", nonce).encode("utf-8")
                self.assertEqual(gzip.decompress(D.page_gzip(src, "9.9.9", nonce)), want, src[:30])

    def test_page_gzip_keeps_the_compressed_parts(self):
        src = "start __NONCE__ " + "lorem ipsum " * 5000
        a = D.page_gzip(src, "1", "n1")
        kept = D._PAGE_GZ[0]
        b = D.page_gzip(src, "1", "n2")
        self.assertIs(D._PAGE_GZ[0], kept, "the same page: nothing compressed again")
        self.assertNotEqual(a, b)
        self.assertLess(len(b), len(src) // 5)
        D.page_gzip(src, "2", "n2")
        self.assertIsNot(D._PAGE_GZ[0], kept, "another version: made again")


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.o = harness.owner()

    # ---------- S-1: the page
    def test_page_gzip_when_asked(self):
        st, body, h = raw_get(self.base, "/", GZ)
        self.assertEqual(st, 200)
        self.assertEqual(h.get("Content-Encoding"), "gzip")
        self.assertIn("Accept-Encoding", h.get("Vary"))
        self.assertEqual(int(h.get("Content-Length")), len(body))
        self.assertEqual(h.get_all("Cache-Control"), ["no-store"], "the page itself is never kept")
        self.assertIsNone(h.get("ETag"))
        self.assertEqual(gzip.decompress(body), expected_page(nonce_of(h)))
        self.assertLess(len(body), len(D.APP.page) // 2)

    def test_page_plain_without_accept_encoding(self):
        st, body, h = raw_get(self.base, "/")
        self.assertEqual(st, 200)
        self.assertIsNone(h.get("Content-Encoding"))
        self.assertEqual(h.get_all("Cache-Control"), ["no-store"])
        self.assertEqual(body, expected_page(nonce_of(h)))
        st, body, h = raw_get(self.base, "/", {"Accept-Encoding": "gzip;q=0, br"})
        self.assertIsNone(h.get("Content-Encoding"))
        self.assertEqual(body, expected_page(nonce_of(h)))

    def test_each_page_has_its_own_nonce(self):
        n = set()
        for _ in range(3):
            st, body, h = raw_get(self.base, "/", GZ)
            self.assertEqual(gzip.decompress(body), expected_page(nonce_of(h)))
            n.add(nonce_of(h))
        self.assertEqual(len(n), 3)

    def test_head_of_the_page(self):
        st, body, h = raw_get(self.base, "/", GZ, method="HEAD")
        self.assertEqual((st, body), (200, b""))
        self.assertEqual(h.get("Content-Encoding"), "gzip")

    # ---------- S-1 + S-2: language files
    def lang_bytes(self, code):
        with open(os.path.join(D.LANG_DIR, code + ".json"), "rb") as f:
            return f.read()

    def test_lang_file_gzip_etag_and_304(self):
        st, body, h = raw_get(self.base, "/lang/hu.json", GZ)
        self.assertEqual(st, 200)
        self.assertEqual(h.get("Content-Encoding"), "gzip")
        self.assertEqual(gzip.decompress(body), self.lang_bytes("hu"))
        self.assertEqual(h.get("Vary"), "Accept-Encoding")
        self.assertEqual(h.get_all("Cache-Control"), ["no-cache"], "kept by the browser, asked again every time")
        tag = h.get("ETag")
        self.assertRegex(tag, r'^"[0-9a-f]{32}-gz"$')
        st, body2, h2 = raw_get(self.base, "/lang/hu.json", dict(GZ, **{"If-None-Match": tag}))
        self.assertEqual((st, body2), (304, b""))
        self.assertEqual(h2.get("ETag"), tag)
        self.assertEqual(h2.get_all("Cache-Control"), ["no-cache"])
        self.assertIsNone(h2.get("Content-Encoding"))
        st, _, _ = raw_get(self.base, "/lang/hu.json", dict(GZ, **{"If-None-Match": '"something-else"'}))
        self.assertEqual(st, 200)

    def test_lang_file_plain(self):
        st, body, h = raw_get(self.base, "/lang/de.json")
        self.assertEqual(st, 200)
        self.assertIsNone(h.get("Content-Encoding"))
        self.assertEqual(body, self.lang_bytes("de"))
        self.assertEqual(int(h.get("Content-Length")), len(body))
        tag = h.get("ETag")
        self.assertRegex(tag, r'^"[0-9a-f]{32}"$')
        self.assertEqual(raw_get(self.base, "/lang/de.json", {"If-None-Match": tag})[0], 304)
        # the plain tag is not the compressed one: a gzip browser with the plain copy gets the file again
        self.assertEqual(raw_get(self.base, "/lang/de.json", dict(GZ, **{"If-None-Match": tag}))[0], 200)

    def test_head_of_a_lang_file(self):
        st, body, h = raw_get(self.base, "/lang/hu.json", GZ, method="HEAD")
        self.assertEqual((st, body), (200, b""))
        self.assertEqual(h.get("Content-Encoding"), "gzip")
        self.assertTrue(h.get("ETag"))

    def test_a_changed_file_gets_a_new_etag(self):
        d = tempfile.mkdtemp(prefix="es-lang126-")
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "de.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"language": "Deutsch", "strings": {"Save": "Speichern " * 400}}, f)
        with mock.patch.object(D, "LANG_DIR", d):
            st, body, h = raw_get(self.base, "/lang/de.json", GZ)
            one = h.get("ETag")
            st, _, h = raw_get(self.base, "/lang/index.json")
            idx = h.get("ETag")
            self.assertEqual(json.loads(_)["languages"], [{"code": "de", "name": "Deutsch"}])
            time.sleep(0.05)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"language": "Deutsch!", "strings": {"Save": "Sichern " * 400}}, f)
            os.utime(path, None)
            st, body, h = raw_get(self.base, "/lang/de.json", dict(GZ, **{"If-None-Match": one}))
            self.assertEqual(st, 200, "the file changed: no 304 for the old copy")
            self.assertNotEqual(h.get("ETag"), one)
            self.assertIn(b"Sichern", gzip.decompress(body))
            st, body, h = raw_get(self.base, "/lang/index.json", {"If-None-Match": idx})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["languages"], [{"code": "de", "name": "Deutsch!"}])

    def test_lang_index_etag_and_304(self):
        st, body, h = raw_get(self.base, "/lang/index.json", GZ)
        self.assertEqual(st, 200)
        self.assertIn({"code": "hu", "name": "Magyar"}, json.loads(body)["languages"])     # small: not compressed
        self.assertIsNone(h.get("Content-Encoding"))
        self.assertEqual(h.get_all("Cache-Control"), ["no-cache"])
        self.assertEqual(raw_get(self.base, "/lang/index.json", dict(GZ, **{"If-None-Match": h.get("ETag")}))[0], 304)

    def test_only_language_files(self):
        for p in ("/lang/xx.json", "/lang/../dashboard.py", "/lang/de.json.bak", "/lang/README.md"):
            st, _, h = raw_get(self.base, p, GZ)
            self.assertNotEqual(st, 200, p)
            self.assertIsNone(h.get("ETag"), p)

    def test_whatsnew_manifest_sw_and_icons(self):
        for path, zipped in (("/whatsnew.json", True), ("/manifest.webmanifest", False), ("/sw.js", True),
                             ("/icon-192.png", False), ("/apple-touch-icon.png", False)):
            st, body, h = raw_get(self.base, path, GZ)
            self.assertEqual(st, 200, path)
            self.assertEqual(h.get_all("Cache-Control"), ["no-cache"], path)
            self.assertEqual(h.get("Content-Encoding") == "gzip", zipped, path)
            if zipped:
                body = gzip.decompress(body)
            self.assertTrue(body, path)
            self.assertEqual(raw_get(self.base, path, dict(GZ, **{"If-None-Match": h.get("ETag")}))[0], 304, path)
        self.assertEqual(raw_get(self.base, "/sw.js")[2].get("Service-Worker-Allowed"), "/")
        self.assertEqual(raw_get(self.base, "/icon-192.png")[1][:4], b"\x89PNG")

    # ---------- every /api answer: "no-store", never compressed, no ETag
    def test_api_answers_stay_no_store_and_plain(self):
        for c, path in ((Client(self.base), "/api/session"), (self.o, "/api/session"), (self.o, "/api/overview"),
                        (self.o, "/api/settings"), (Client(self.base), "/api/overview")):
            st, d, h = c.call(path, headers=dict(GZ, **{"If-None-Match": "*"}))
            self.assertIn(st, (200, 401), path)
            self.assertEqual(h.get_all("Cache-Control"), ["no-store"], path)
            self.assertIsNone(h.get("Content-Encoding"), path)
            self.assertIsNone(h.get("ETag"), path)
            self.assertIsInstance(d, dict, path)

    def test_refusals_stay_no_store(self):
        st, _, h = raw_get(self.base, "/api/overview", GZ)
        self.assertEqual(st, 401)
        self.assertEqual(h.get_all("Cache-Control"), ["no-store"])
        st, _, h = raw_get(self.base, "/nothing-here", GZ)
        self.assertEqual(h.get_all("Cache-Control"), ["no-store"])


class Licence(unittest.TestCase):
    """F-5: an install that began at 1.26.0 or later doesn't show "now under the GPL-3.0 license"; an update from an
    older version still shows it once."""

    @classmethod
    def setUpClass(cls):
        cls.o = harness.owner()

    def setUp(self):
        old_seen, old_first = D.APP.settings.get("license_seen"), D.APP.state.get("first_version")
        self.addCleanup(D.APP.settings.update, {"license_seen": old_seen})
        self.addCleanup(D.APP.state.__setitem__, "first_version", old_first)
        D.APP.settings.update({"license_seen": {}})

    def test_the_test_install_counts_as_new(self):
        self.assertEqual(D.APP.state.get("first_version"), D.EASY_VERSION, "a new data folder: began at this version")

    def test_new_install_never_shows_it(self):
        D.APP.state["first_version"] = D.EASY_VERSION
        s = self.o.call("/api/session")[1]
        self.assertTrue(s["license_ok"])
        self.assertEqual(s["first_version"], D.EASY_VERSION)

    def test_an_update_from_an_older_version_still_shows_it(self):
        D.APP.state["first_version"] = ""
        s = self.o.call("/api/session")[1]
        self.assertFalse(s["license_ok"])
        self.assertIsNone(s["first_version"])
        self.assertEqual(self.o.call("/api/license/ok", {})[0], 200)
        self.assertTrue(self.o.call("/api/session")[1]["license_ok"])

    def test_not_logged_in_gets_nothing(self):
        D.APP.state["first_version"] = D.EASY_VERSION
        s = Client(harness.start()).call("/api/session")[1]
        self.assertFalse(s["license_ok"])
        self.assertIsNone(s["first_version"])

    def setup_once(self):
        """/api/setup as on a computer with no password yet (the real store is left alone)."""
        has = D.APP.secrets.has
        c = Client(harness.start())
        c.refresh()
        with mock.patch.object(D.APP.secrets, "has", lambda n: False if n == "MODS_PASSWORD" else has(n)), \
                mock.patch.object(D, "owner_pw_store", lambda pw, first=False: True):
            st, d, _ = c.call("/api/setup", {"password": "a-new-owner-password"})
        self.assertEqual(st, 200, d)

    def test_setup_on_a_new_install_marks_the_owner(self):
        D.APP.state["first_version"] = D.EASY_VERSION
        self.setup_once()
        self.assertTrue(D.license_seen("owner"))

    def test_setup_after_a_login_reset_on_an_older_install_does_not(self):
        D.APP.state["first_version"] = ""
        self.setup_once()
        self.assertFalse(D.license_seen("owner"))

    def test_first_version_is_saved(self):
        D.APP.save_state()
        with open(D.STATE_FILE, encoding="utf-8") as f:
            self.assertIn("first_version", json.load(f))


class HealthAddressLine(unittest.TestCase):
    """F-8 (dashboard part): the Health page only says "Friends over the internet connect to" the address when the
    quick test finds something answering there (or when the test doesn't run)."""

    RUNNING = {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}

    @classmethod
    def setUpClass(cls):
        harness.start()

    def line(self, reachable, status=None):
        D.use_server("main")
        old = D.APP.upnp_state
        self.addCleanup(setattr, D.APP, "upnp_state", old)
        D.APP.upnp_state = None
        with mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", lambda h, p, timeout=3.0: reachable), \
                mock.patch.object(D, "public_ip", return_value="198.51.100.7"), \
                mock.patch.object(D, "public_addr", return_value="198.51.100.7"):
            r = D.network_check({"General": {"Port": 30814, "Private": True}}, status or self.RUNNING, False)
        return {c["name"]: c for c in r["checks"]}

    def test_open_port(self):
        c = self.line(True)
        self.assertEqual(c["Public IP address"]["detail"], "Friends over the internet connect to 198.51.100.7:30814")
        self.assertEqual(c["Reachable from the internet (quick test)"]["state"], "ok")

    def test_closed_port(self):
        c = self.line(False)
        self.assertEqual(c["Public IP address"]["detail"], "Your internet address is 198.51.100.7:30814. Friends can "
                                                           "join here when the port is open (see the next line).")
        self.assertEqual(c["Reachable from the internet (quick test)"]["state"], "warn")

    def test_server_off(self):
        c = self.line(False, {"state": "stopped"})
        self.assertEqual(c["Public IP address"]["detail"], "Friends over the internet connect to 198.51.100.7:30814")
        self.assertNotIn("Reachable from the internet (quick test)", c)


if __name__ == "__main__":
    unittest.main()
