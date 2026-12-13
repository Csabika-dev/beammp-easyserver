"""The website demo's fixtures (1.27, spec-127/demo.md, "Tests to add"): dashboard/ui/demo/fixtures.base.json (recorded
by tests/demo_record.py) with fixtures.demo.json (hand-made) laid over it, merged as mock-core.js merges them.

1. Every GET route the page calls has an answer (or is a link the demo stops).
2. Each answer still has the shape of the real one: the test dashboard is started with the internet blocked, seeded
   with the same made-up data as the recorder, and asked every route. A fixture that lacks a key fails with
   "fixture for /api/x lacks key y".
3. Nothing real in the data: addresses, MAC addresses, e-mails, keys, paths, this PC's names, the test password,
   and only the made-up player names.
4. The real page (webui.html) has no demo code; the demo page (docs/demo/index.html, if built) is the safe one.
5. The hand-made file only lays answers over routes that exist.

Known limit (demo.md): an empty list in the real answer can't show the shape of its items. Seeding fills the
important ones; the rest is the hand check of every demo page before a release.
"""
import ipaddress
import json
import os
import re
import socket
import getpass
import unittest

import demo_record as R
import harness
from harness import D

ROOT = harness.ROOT
WEBUI = os.path.join(ROOT, "dashboard", "webui.html")
DEMO_PAGE = os.path.join(ROOT, "docs", "demo", "index.html")
MOCK_CORE = os.path.join(ROOT, "dashboard", "ui", "demo", "mock-core.js")
NOTE_KEYS = ("_status", "_free", "_optional", "_extra_ok", "_note")
SAFE_POSTS = ("/api/config/validate", "/api/logs/explain", "/api/notifications/read")   # as in mock-core.js
TIME = re.compile(r"^@[+-]\d+$")
DAY_RE = re.compile(r"^@day[+-]\d+$")
# Dicts whose keys are data (names, map ids), not names of fields: only their values are compared
FREE = {"map_titles", "pings", "relay_ports", "prices", "colours", "over", "odd", "server_roles", "items_by_day"}
# Routes whose answer differs by platform (the tests run on Windows and Linux): a key the fixture (recorded on
# Windows) lacks is not counted against it there
PLATFORM = {"/api/flood-status", "/api/guard", "/api/pi", "/api/power", "/api/roleplay/bg", "/api/tunnel", "/api/settings",
            "/api/mods", "/api/plugins", "/api/migrate", "/api/upnp", "/api/overview", "/api/servers", "/api/preset",
            "/api/mods/packs", "/api/phoneapp", "/api/statuspage", "/api/network", "/api/reserved", "/api/weeklyreport",
            "/api/health", "/api/backups", "/api/feedback/report", "/api/machines"}
# Not compared with the real answer: SLOW_GET (they ask the internet or the router), except the player profile (only
# slow with a huge events.log), and the routes that look at the machine itself
SKIP_SHAPE = {"/api/pi", "/api/power"}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge(a, b):
    """mock-core.js merge(): objects key by key (deep); anything else in b replaces a."""
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return b
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(a[k], v) if k in a else v
    return out


def merged():
    base, demo = load(R.BASE_FILE), load(R.DEMO_FILE)
    out = {}
    for f in (base, demo):
        for k, v in f.items():
            if k.startswith("/") or k.startswith("POST /"):
                out[k] = merge(out[k], v) if k in out else v
    return out


def split(key):
    path, _, query = key.partition("?")
    return path, query


def kind(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "number" if TIME.match(v) else "string"
    return "list" if isinstance(v, list) else "dict"


def shape_errors(route, real, fx, where="", notes=None):
    """Differences in shape: keys the real answer has and the fixture lacks, JSON types, keys only the fixture has."""
    notes = notes or {}
    free = FREE | set(notes.get("_free", ()))
    optional = set(notes.get("_optional", ()))
    extra_ok = set(notes.get("_extra_ok", ()))
    errs = []
    kr, kf = kind(real), kind(fx)
    if "null" in (kr, kf):
        return errs
    if kr != kf:
        # a date written as "@day-2" is a string, like the real date
        if not (kr == "string" and isinstance(fx, str) and DAY_RE.match(fx)):
            errs.append("fixture for %s has %s at %s, the real answer %s" % (route, kf, where or "the top", kr))
        return errs
    if kr == "list":
        if real and fx and all(isinstance(x, dict) and "ev" in x for x in real + fx):
            # a history list mixes kinds of lines ("ev": lap, ban, daily ...), each with its own keys: compare the
            # first line of each kind that both have
            mine = {}
            for x in fx:
                mine.setdefault(x["ev"], x)
            done = set()
            for x in real:
                if x["ev"] in mine and x["ev"] not in done:
                    done.add(x["ev"])
                    errs += shape_errors(route, x, mine[x["ev"]], where + "[ev=%s]" % x["ev"], notes)
        elif real and fx:
            errs += shape_errors(route, real[0], fx[0], where + "[0]", notes)
        return errs
    if kr != "dict":
        return errs
    last = where.rsplit(".", 1)[-1].split("[")[0]
    if last in free:
        vr = next((v for v in real.values() if v is not None), None)
        for k, v in fx.items():
            errs += shape_errors(route, vr, v, where + "." + str(k), notes)
        return errs
    for k, v in real.items():
        if k not in fx:
            if k in optional or (not D.IS_WIN and route in PLATFORM):
                continue
            errs.append("fixture for %s lacks key %s" % (route, (where + "." + k).lstrip(".")))
            continue
        errs += shape_errors(route, v, fx[k], where + "." + k, notes)
    for k in fx:
        if k not in real and k not in NOTE_KEYS and k not in extra_ok and k not in optional and not (route in PLATFORM and not D.IS_WIN):
            errs.append("fixture for %s has key %s, which the real answer lacks" % (route, (where + "." + k).lstrip(".")))
    return errs


class EveryRoute(unittest.TestCase):
    def test_every_get_the_page_calls_has_an_answer(self):
        fx = merged()
        have = {split(k)[0] for k in fx if k.startswith("/")}
        routes = R.ui_get_routes()
        self.assertGreater(len(routes), 100)
        missing = [p for p in routes if p not in have and p not in R.LINK_ROUTES]
        self.assertEqual(missing, [], "no demo fixture for these GET routes (run tests/demo_record.py)")

    def test_the_hand_made_file_only_covers_real_routes(self):
        routes = set(R.ui_get_routes())
        for k in load(R.DEMO_FILE):
            if k.startswith("POST "):
                self.assertIn(k[5:], SAFE_POSTS, k)
            elif k.startswith("/"):
                self.assertIn(split(k)[0], routes, "fixtures.demo.json answers %s, which the page never asks" % k)

    def test_the_values_that_must_hold(self):
        fx = merged()
        s = fx["/api/session"]
        for k, v in (("logged_in", True), ("needs_setup", False), ("license_ok", True), ("totp", False), ("role", "owner"),
                     ("easy_required", None), ("mac", False), ("platform", "windows")):
            self.assertEqual(s.get(k), v, k)
        self.assertEqual(s["first_version"], "1.20.0", "older than the release: the New in card shows once")
        ov = fx["/api/overview"]
        self.assertEqual((ov["status"]["state"], ov["reviewed"], ov["has_authkey"]), ("running", True, True))
        self.assertTrue(all(n.startswith("Demo_") for n in ov["online"]) and ov["online"])
        self.assertIs(fx["/api/updates"]["auto"].get("pending"), None, "a pending update would reload the page")
        self.assertEqual(fx["/api/power/offline"].get("topic"), "")
        mb = fx["/api/modbrowser"]
        self.assertEqual(mb["items"], [])
        self.assertTrue(mb["cats"] and mb["orders"] and mb["cat"] and mb["order"])
        self.assertIn("demo", mb["error"])
        # the 1.27 answers (BUILD-PLAN 2.2)
        self.assertFalse(fx["/api/pingkick"]["on"])
        self.assertTrue(fx["/api/bans"]["pings"])
        self.assertTrue(fx["/api/money"]["cfg"]["daily"])
        prof = [v for k, v in fx.items() if k.startswith("/api/players/profile?")]
        self.assertTrue(any(p.get("money") and p["money"].get("streak", 0) >= 2 and any(h["ev"] == "daily" for h in p["history"])
                            for p in prof), "one profile with a daily line and a streak")
        self.assertTrue(any(any(h["ev"] == "pingkick" for h in p["history"]) for p in prof), "one profile with a pingkick line")
        self.assertTrue(fx["/api/feedback/report"]["sections"])
        self.assertNotIn("/api/installcount", fx, "the install count is not built")


class Shape(unittest.TestCase):
    """2. The fixtures still match the real API."""

    @classmethod
    def setUpClass(cls):
        cls.unblock = R.block_internet()
        cls.c = harness.owner()
        cls.seeded = R.seed()
        cls.unfake = R.machine_fakes()

    @classmethod
    def tearDownClass(cls):
        cls.unfake()
        cls.seeded.undo()
        cls.unblock()

    def test_each_fixture_has_the_shape_of_the_real_answer(self):
        slow = R.slow_get()
        fx = merged()
        errs, asked = [], 0
        for key, want in sorted(fx.items()):
            if not key.startswith("/"):
                continue
            path, query = split(key)
            if path in SKIP_SHAPE or path in R.LINK_ROUTES or (slow.search(key) and path != "/api/players/profile"):
                continue
            call = R.RECORD_AS.get(key, key)
            st, real, _ = self.c.call(call)
            asked += 1
            if not isinstance(real, (dict, list)):
                errs.append("%s: the real answer is no JSON (%s)" % (key, st))
                continue
            notes = want if isinstance(want, dict) else {}
            if st != (notes.get("_status") or 200):
                errs.append("%s: the real answer is %s, the fixture says %s" % (key, st, notes.get("_status") or 200))
            errs += shape_errors(key, real, want, "", notes)
        self.assertGreater(asked, 90)
        self.assertEqual(errs, [], "\n".join(errs))


def strings(x, key=""):
    """(key, text) for every text in an answer, the keys of dicts too."""
    if isinstance(x, str):
        yield key, x
    elif isinstance(x, list):
        for v in x:
            yield from strings(v, key)
    elif isinstance(x, dict):
        for k, v in x.items():
            yield "", str(k)
            yield from strings(v, str(k))


PRIVATE_V4 = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "203.0.113.0/24", "198.51.100.0/24", "192.0.2.0/24")]
IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
IPV6 = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
MAC = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
EMAIL = re.compile(r"[\w.+-]+@([\w-]+\.)+[A-Za-z]{2,}")
# Where the page shows player names (online lists, bans, chat, reports, laps, games results, credits, live map)
PLAYER_KEYS = {"online", "players", "player", "by", "target", "cop", "robber", "dnf", "escaped", "cops", "robbers", "n"}
PLAYER_ROUTES = ("/api/players", "/api/bans", "/api/chat", "/api/reports", "/api/laps", "/api/games", "/api/money/players",
                 "/api/livemap", "/api/overview", "/api/players/profile", "/api/jobs", "/api/roleplay/detail")
ACCOUNTS = {"owner", "dashboard", "before", ""}


class NothingReal(unittest.TestCase):
    """3. Only made-up data: the recorder cleans, this checks the merged result again."""

    @classmethod
    def setUpClass(cls):
        cls.fx = merged()
        cls.texts = [(k, t) for v in cls.fx.values() for k, t in strings(v)]
        cls.names_ok = set(load(R.DEMO_FILE)["_names_ok"])

    def test_only_home_and_documentation_addresses(self):
        for _, t in self.texts:
            for ip in IPV4.findall(t):
                try:
                    a = ipaddress.ip_address(ip)
                except ValueError:
                    continue
                self.assertTrue(any(a in n for n in PRIVATE_V4) or ip in ("0.0.0.0", "255.255.255.255"), "%s in %r" % (ip, t[:80]))
            for m in IPV6.finditer(t):
                try:
                    a = ipaddress.ip_address(m.group(0))
                except ValueError:
                    continue
                self.assertTrue(a in ipaddress.ip_network("2001:db8::/32") or a.is_link_local or str(a) in ("::1", "::"),
                                "%s in %r" % (a, t[:80]))

    def test_no_mac_addresses_emails_or_keys(self):
        for k, t in self.texts:
            for m in MAC.finditer(t):
                self.assertRegex(m.group(0).lower(), r"^02[:-]00[:-]00[:-]00[:-]00[:-]0\d$", t[:80])
            for m in EMAIL.finditer(t):
                self.assertTrue(m.group(0).lower().endswith("@example.com"), m.group(0))
            self.assertNotRegex(t, r"discord(app)?\.com/api/webhooks/", t[:80])
            self.assertNotRegex(t, r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}(?![0-9a-fA-F])", "a long hex string (a key?) at %s" % k)
            for w in re.findall(r"[A-Za-z0-9+_=-]{32,}", t):
                if re.search(r"\d", w) and re.search(r"[a-z]", w) and re.search(r"[A-Z]", w):
                    self.fail("a long base64-like string (a key?) at %s: %s..." % (k, w[:6]))

    def test_no_paths_or_names_of_this_computer(self):
        local = {n for n in (socket.gethostname(), os.environ.get("COMPUTERNAME", ""), getpass.getuser(),
                             os.environ.get("USERNAME", ""), harness.PASSWORD) if n and len(n) >= 3}
        for k, t in self.texts:
            for bad in ("Users\\", "Users/", "/home/", "/tmp/", "AppData", "es-test-", harness.TMP):
                self.assertNotIn(bad, t, "%s at %s" % (bad, k))
            for n in local:
                self.assertNotIn(n.lower(), t.lower(), "a name of this computer at %s" % k)

    def test_only_made_up_player_names(self):
        def walk(x, key=""):
            if isinstance(x, str):
                if key in PLAYER_KEYS and x not in ACCOUNTS:
                    yield x
            elif isinstance(x, list):
                for v in x:
                    yield from walk(v, key)
            elif isinstance(x, dict):
                for k, v in x.items():
                    if k == "name" and isinstance(v, str) and ("ev" in x or "ms" in x or "balance" in x or "until" in x
                                                              or "msg" in x or "seconds" in x):
                        yield v
                    else:
                        yield from walk(v, k)
        seen = set()
        for key, v in self.fx.items():
            if split(key)[0] in PLAYER_ROUTES:
                for n in walk(v):
                    seen.add(n)
                    self.assertIn(n, self.names_ok, "%s in %s is not a made-up name (fixtures.demo.json _names_ok)" % (n, key))
        self.assertGreater(len(seen), 5)
        for _, t in self.texts:                          # and every Demo_ name anywhere is on the list
            for n in re.findall(r"Demo_[A-Za-z]+", t):
                self.assertIn(n, self.names_ok, t[:80])
        self.assertTrue(all(n.startswith("Demo_") for n in self.names_ok))


# (1.27 security fix demo-2) The made-up computer of the demo, as a fixed list. The public page holds the whole base
# file, so none of the recording PC's own facts may be in it.
FAKE_ABOUT = "System: Windows 11 (AMD64)\nPython 3.12.7\n"
FAKE_DISK = "240.0 GB free."
FAKE_MEMORY = "53% free (8.5 GB of 16.0 GB)."
FAKE_DRIVES = [{"path": "E:\\", "usb": True}]
FAKE_SCANNERS = ["built-in checks"]
FAKE_CPUS = 8
FAKE_SYSTEM = {"cpu_cores": 8, "ram_mb": 16384}
FAKE_RP = {"steam": "BeamNG.drive from Steam: found", "r1": "Windows, with the dashboard running as you",
           "r2": "BeamNG.drive found", "r3": "BeamMP launcher found", "r4": "A graphics card", "r5": "Memory: 16 GB",
           "r7": "Launcher ports 4450 and 4451 free"}
MACHINE_ROUTES = ("/api/feedback/report", "/api/health", "/api/servers", "/api/resources", "/api/mods", "/api/backups",
                  "/api/roleplay/bg")


def this_pc_facts():
    """Texts that only this PC's own facts would put into an answer (read without asking anything outside)."""
    import platform
    import shutil
    out = {"Defender", platform.version()}
    py = platform.python_version()
    if py != "3.12.7":
        out.add("Python " + py)
    tot, _ = D.sys_mem()
    if tot and D.fmt_bytes(tot * 1048576) != "16.0 GB":
        out.add(" of %s)" % D.fmt_bytes(tot * 1048576))
    if tot and round(tot / 1024.0) != 16:      # the made-up computer says "Memory: 16 GB" (a GitHub runner has 15.6)
        out.add("Memory: %d GB" % round(tot / 1024.0))
    try:
        free = D.fmt_bytes(shutil.disk_usage(harness.TMP).free) + " free."
        if free != FAKE_DISK:
            out.add(free)
    except OSError:
        pass
    return {t for t in out if t and len(t) >= 4}


def numbers_at(x, keys, path=""):
    """(path, value) of every value under one of these keys."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k in keys:
                yield path + "." + k, v
            yield from numbers_at(v, keys, path + "." + k)
    elif isinstance(x, list):
        for v in x:
            yield from numbers_at(v, keys, path + "[]")


class MadeUpComputer(unittest.TestCase):
    """The recorded base file shows the made-up computer, never the recording PC (system, Python, memory, disk,
    cores, drives, virus checker, games found)."""

    def check(self, base, where):
        about = [s["text"] for s in base["/api/feedback/report"]["sections"] if s["id"] == "about"][0]
        self.assertIn(FAKE_ABOUT, about, where)
        checks = {c["id"]: c for c in base["/api/health"]["checks"]}
        if "disk" in checks:
            self.assertEqual(checks["disk"]["detail"], FAKE_DISK, where)
        if "memory" in checks:
            self.assertEqual(checks["memory"]["detail"], FAKE_MEMORY, where)
        if "drives" in base["/api/backups"]:
            self.assertEqual(base["/api/backups"]["drives"], FAKE_DRIVES, where)
        if base["/api/mods"].get("checks"):
            self.assertEqual(base["/api/mods"]["checks"], FAKE_SCANNERS, where)
        for k, v in base.items():
            for p, n in numbers_at(v, {"cpus"}):
                self.assertEqual(n, FAKE_CPUS, "%s %s%s" % (where, k, p))
        self.assertEqual(base["/api/servers"]["system"], FAKE_SYSTEM, where)
        for c in base["/api/roleplay/bg"].get("checks") or []:
            if c["id"] in FAKE_RP:
                self.assertEqual((c["ok"], c["text"]), (True, FAKE_RP[c["id"]]), where)
                if c["id"] == "r5":
                    self.assertEqual(c["arg"], 16, where)

    def test_the_base_file_shows_the_made_up_computer(self):
        self.check(load(R.BASE_FILE), "fixtures.base.json")

    def test_no_fact_of_this_pc_in_the_base_file(self):
        with open(R.BASE_FILE, encoding="utf-8") as f:
            text = f.read()
        for t in this_pc_facts() | {"Microsoft Defender", "31.1 GB", "Python 3.13.17", "\"D:\\\\\""}:
            self.assertFalse(t in text, "a fact of the recording PC is in fixtures.base.json: %r" % t)

    def test_the_recorder_writes_the_made_up_computer(self):
        # made-up answers of a different PC, as the dashboard would give them
        t0 = D.now()
        real = {
            "/api/feedback/report": {"sections": [{"id": "about", "text": "EasyServer @version\nSystem: Windows 10 (ARM64)\n"
                                                                          "Python 3.11.4\nBeamMP-Server 3.9.0"}]},
            "/api/health": {"checks": [{"id": "disk", "detail": "66.9 GB free."}, {"id": "memory", "detail": "51% free (15.9 GB of 31.1 GB)."}]},
            "/api/backups": {"drives": [{"path": "D:\\", "usb": True}, {"path": "F:\\", "usb": False}]},
            "/api/mods": {"checks": ["built-in checks", "Microsoft Defender"]},
            "/api/resources": {"cpus": 12},
            "/api/servers": {"system": {"cpu_cores": 12, "ram_mb": 31897}, "servers": [{"usage": {"cpu_cores": 0.3}}]},
            "/api/roleplay/bg": {"checks": [
                {"id": "steam", "ok": False, "text": "BeamNG.drive from Steam was not found on this PC.", "warn": "", "hide": False, "code": "steam.no", "arg": ""},
                {"id": "r5", "ok": True, "text": "Memory: 31 GB", "warn": "", "hide": False, "code": "r5.ok", "arg": 31},
                {"id": "r8", "ok": False, "text": "Type the name of the traffic game's BeamMP account.", "warn": "", "hide": False, "code": "r8.no", "arg": ""}]},
        }
        out = {k: R.made_up_computer(R.clean(v, t0)) for k, v in real.items()}
        self.check(out, "the recorder")
        self.assertEqual(out["/api/servers"]["servers"][0]["usage"]["cpu_cores"], 0.3, "the server's own use stays")
        self.assertEqual(out["/api/roleplay/bg"]["checks"][2]["text"], "Type the name of the traffic game's BeamMP account.")
        self.assertEqual({k: R.made_up_computer(v) for k, v in out.items()}, out, "running it twice changes nothing")
        self.assertEqual(R.made_up_computer({"checks": []}), {"checks": []})
        self.assertEqual(R.made_up_computer({"checks": [{"id": "disk", "detail": "x"}]}), {"checks": [{"id": "disk", "detail": "x"}]})
        # the recorder's values are the fixed list above
        self.assertEqual((R.FAKE_DISK_TEXT, R.FAKE_MEMORY_TEXT, R.FAKE_DRIVES, R.FAKE_SCANNERS, R.FAKE_CPUS),
                         (FAKE_DISK, FAKE_MEMORY, FAKE_DRIVES, FAKE_SCANNERS, FAKE_CPUS))

    def test_this_pcs_own_answers_lose_their_facts(self):
        """The test dashboard on this PC: its answers, cleaned as the recorder does, hold none of this PC's facts."""
        unblock = R.block_internet()
        try:
            c = harness.owner()
            unfake = R.machine_fakes()
            try:
                t0 = D.now()
                got = {}
                for p in MACHINE_ROUTES:
                    st, body, _ = c.call(p)
                    self.assertEqual(st, 200, p)
                    got[p] = R.made_up_computer(R.clean(body, t0))
            finally:
                unfake()
        finally:
            unblock()
        text = json.dumps(got, ensure_ascii=False)
        for t in this_pc_facts():
            self.assertFalse(json.dumps(t, ensure_ascii=False)[1:-1] in text, "a fact of this PC is left: %r" % t)
        for k, v in got.items():
            for p, n in numbers_at(v, {"cpus"}):
                self.assertEqual(n, FAKE_CPUS, k + p)
        if "system" in got["/api/servers"]:
            self.assertEqual(got["/api/servers"]["system"], FAKE_SYSTEM)


class Pages(unittest.TestCase):
    """4. The real page has no demo code; 5. the built demo page is the safe one."""

    def test_the_real_page_has_no_demo_code(self):
        if not os.path.exists(WEBUI):
            self.skipTest("webui.html isn't built here")
        with open(MOCK_CORE, encoding="utf-8") as f:
            msg = re.search(r'export const DEMO_MSG = "([^"]+)"', f.read()).group(1)
        with open(WEBUI, encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn(msg, page)
        self.assertNotIn("mock-core", page)
        self.assertNotIn("fixtures.base", page)

    def test_the_demo_page(self):
        if not os.path.exists(DEMO_PAGE):
            self.skipTest("docs/demo isn't built here (cd dashboard/ui && node build.mjs)")
        with open(DEMO_PAGE, encoding="utf-8") as f:
            page = f.read()
        self.assertIn('<meta name="robots" content="noindex, nofollow">', page)
        head = page[:page.index("</head>")]
        first = re.search(r"<meta charset=[^>]*>\s*(<meta[^>]*>)", head).group(1)
        self.assertIn("Content-Security-Policy", first, "the CSP is the first tag after <meta charset>")
        self.assertIn("connect-src 'self' https://easyserver.goatcounter.com", first)
        for bad in ("__NONCE__", "manifest.webmanifest", "apple-touch-icon"):
            self.assertNotIn(bad, page)
        self.assertIn("Demo - BeamMP EasyServer", head)


if __name__ == "__main__":
    unittest.main()
