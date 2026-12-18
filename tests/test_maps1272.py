"""Maps (1.27.2): the new built-in map "snowy_mountain" (North Cascades) and new maps found by themselves, from the
game on this PC (content/levels/*.zip) and from the website's small list (maps-v1.json, built from dashboard/maps.json).
Plain function tests with made-up folders and a fake network: Windows and Linux."""
import io
import json
import os
import re
import shutil
import tempfile
import types
import unittest
import urllib.error
import zipfile
from contextlib import redirect_stderr
from unittest import mock

import harness
from harness import D

ROOT = harness.ROOT
OK_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
SNOWY = """{
  // the level of BeamNG 0.41 (comments and a missing comma are allowed in the game's files)
  "title": "levels.snowy_mountain.info.title",
  "previews": ["snowy_mountain_preview.jpg"]
  "isAuxiliary": false,
  "size": [2048, 2048]
}"""


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def level_zip(path, mid, info=None, entry=None):
    """A game level file: levels/<mid>/info.json (info = its text) and a file or two next to it."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(entry or "levels/%s/info.json" % mid, info if info is not None else '{"title": "levels.%s.info.title"}' % mid)
        if entry is None:
            z.writestr("levels/%s/main.level.json" % mid, "{}")


def maps_doc(rev=2, maps=None, **kw):
    d = {"format": "easyserver-maps", "rev": rev, "maps": maps if maps is not None else [{"id": "alpine_pass", "title": "Alpine Pass"}]}
    d.update(kw)
    return d


class FakeResp:
    def __init__(self, body=b"", status=200, headers=None):
        self.body, self.status, self.headers = body, status, dict(headers or {})

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read1(self, n):
        out, self.body = self.body[:n], self.body[n:]
        return out


class Base(unittest.TestCase):
    """A temp shipped list, a temp web copy, an App stub with the switch, and a clean map state."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-maps-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.shipped = os.path.join(self.dir, "maps.json")
        self.web = os.path.join(self.dir, "maps-web.json")
        self.saves = []
        self.app = types.SimpleNamespace(settings={"packs_web": True}, state={}, save_state=lambda: self.saves.append(1))
        self.put(self.shipped, maps_doc(rev=1, maps=[{"id": "gridmap_v2", "title": "Grid Map"}]))
        for p in (mock.patch.object(D, "MAPS_FILE", self.shipped), mock.patch.object(D, "MAPS_WEB_FILE", self.web),
                  mock.patch.object(D, "APP", self.app)):
            p.start()
            self.addCleanup(p.stop)
        self.reset()
        self.addCleanup(self.reset)

    def reset(self):
        D._MAPS.update({"now": None, "web": None, "game": [], "game_key": None, "on": None})

    def put(self, path, d):
        raw = d if isinstance(d, bytes) else json.dumps(d).encode("utf-8")
        with open(path, "wb") as f:
            f.write(raw)
        return raw

    def game(self, files):
        """A made-up BeamNG.drive folder: {file name: (level id, info text) or raw bytes}."""
        g = os.path.join(self.dir, "game")
        lv = os.path.join(g, "content", "levels")
        os.makedirs(lv, exist_ok=True)
        for name, v in files.items():
            if isinstance(v, bytes):
                with open(os.path.join(lv, name), "wb") as f:
                    f.write(v)
            else:
                level_zip(os.path.join(lv, name), *v)
        return g

    def ids(self):
        return D.builtin_maps()


class Shipped(Base):
    def test_snowy_mountain_is_built_in_with_its_name(self):
        self.assertIn("snowy_mountain", D.BUILTIN_MAPS)
        self.assertEqual(D.MAP_TITLES["snowy_mountain"], "North Cascades")
        self.assertEqual(set(D.MAP_TITLES), set(D.BUILTIN_MAPS))
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)
        self.assertEqual(D.map_titles(), D.MAP_TITLES)

    def test_the_functions_give_copies(self):
        self.ids().append("x")
        D.map_titles()["x"] = "X"
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)
        self.assertNotIn("x", D.map_titles())

    def test_the_installers_the_readme_and_maps_json_list_the_same_maps(self):
        shipped = D.maps_load(os.path.join(ROOT, "dashboard", "maps.json"))
        self.assertIsNotNone(shipped, "dashboard/maps.json must pass the strict check")
        self.assertEqual([m["id"] for m in shipped["maps"]], D.BUILTIN_MAPS)
        self.assertEqual({m["id"]: m["title"] for m in shipped["maps"]}, D.MAP_TITLES)
        sh = _read("linux", "install.sh")
        m = re.search(r"^MAPS=\(([^)]*)\)", sh, re.M)
        self.assertEqual(m.group(1).split(), D.BUILTIN_MAPS)
        ps = _read("windows", "install.ps1")
        m = re.search(r"^\$maps = @\(([^)]*)\)", ps, re.M)
        self.assertEqual(re.findall(r"'([^']+)'", m.group(1)), D.BUILTIN_MAPS)
        line = [x for x in _read("README.md").splitlines() if x.startswith("Built-in maps:")][0]
        self.assertEqual(re.findall(r"`([a-z0-9_]+)`", line.split(". Without the dashboard")[0].split(". New maps")[0]), D.BUILTIN_MAPS)

    def test_the_demo_fixtures_know_the_map(self):
        d = json.loads(_read("dashboard", "ui", "demo", "fixtures.base.json"))
        found = []

        def walk(x):
            if isinstance(x, list):
                if "driver_training" in x:
                    found.append(x)
                    self.assertIn("snowy_mountain", x)
                for y in x:
                    walk(y)
            elif isinstance(x, dict):
                if "driver_training" in x:
                    found.append(x)
                    self.assertEqual(x.get("snowy_mountain"), "North Cascades")
                for y in x.values():
                    walk(y)
        walk(d)
        self.assertGreaterEqual(len(found), 5)

    def test_maps_json_reaches_every_install_and_the_website(self):
        self.assertIn("maps.json", re.search(r"^ES_FILES=\(([^)]*)\)", _read("linux", "install.sh"), re.M).group(1).split())
        self.assertIn("'maps.json'", _read("windows", "install.ps1"))
        self.assertIn("dashboard/maps.json", _read("docker", "Dockerfile"))
        self.assertIn("!dashboard/maps.json", _read(".dockerignore"))
        self.assertIn('"dashboard/maps.json"', _read(".github", "workflows", "site.yml"))
        build = _read("site", "build.mjs")
        self.assertIn('"maps-v1.json"', build)
        self.assertIn('"maps.json"', build)

    def test_the_switch_label_names_both_lists_in_every_language(self):
        new = "Get new mod pack and map lists"
        self.assertIn('title="%s"' % new, _read("dashboard", "ui", "src", "settings.jsx"))
        langs = [f for f in os.listdir(os.path.join(ROOT, "dashboard", "lang")) if f.endswith(".json")]
        self.assertEqual(len(langs), 10)
        for f in langs:
            s = json.loads(_read("dashboard", "lang", f))["strings"]
            self.assertTrue(s.get(new), f)
            self.assertNotIn("Get new mod pack lists", s, f)
            help_ = [k for k in s if k.startswith("Once a day from the EasyServer website") and "mod packs and maps" in k]
            self.assertEqual(len(help_), 1, f)
            self.assertTrue(s[help_[0]], f)

    def test_the_website_privacy_text_names_the_new_switch_and_both_lists(self):
        for code, name in (("en", None), ("de", "de.json"), ("es", "es.json"), ("hu", "hu.json"), ("pl", "pl.json")):
            site = _read("site", "src", "lang", code + ".js")
            label = "Get new mod pack and map lists" if name is None else json.loads(_read("dashboard", "lang", name))["strings"]["Get new mod pack and map lists"]
            self.assertIn(label, site, code)
            self.assertNotIn("Get new mod pack lists", site, code)
        en = _read("site", "src", "lang", "en.js")
        self.assertIn("the list of built-in maps", en)
        self.assertIn("reads the game's own map files", en)         # the Windows game folder, said as plainly as in the README
        self.assertIn("maps-v1.json", _read("site", "README.md"))


class Check(Base):
    """The strict check of a list (the website's, and the shipped one)."""

    def bad(self, d):
        self.assertIsNone(D._maps_parse(d), d)

    def test_a_good_list(self):
        r = D._maps_parse(maps_doc(maps=[{"id": "a_b-C9", "title": "A map", "extra": 1}]))
        self.assertEqual(r, {"rev": 2, "maps": [{"id": "a_b-C9", "title": "A map"}]})

    def test_hostile_lists_are_refused(self):
        m = {"id": "ok_map", "title": "Fine"}
        for d in (None, [], "x", maps_doc(format="other"), maps_doc(rev=True), maps_doc(rev="2"), maps_doc(rev=-1),
                  maps_doc(rev=2.5), maps_doc(rev=10 ** 12), maps_doc(maps="x"), maps_doc(maps={"id": "a"}),
                  maps_doc(maps=[m] * 2), maps_doc(maps=[{"id": "A", "title": "x"}, {"id": "a", "title": "y"}]),
                  maps_doc(maps=[{"id": "n%d" % i, "title": "t"} for i in range(101)]), maps_doc(maps=["x"]),
                  maps_doc(maps=[{"id": 5, "title": "x"}]), maps_doc(maps=[{"id": "x"}]),
                  maps_doc(maps=[{"id": "x", "title": 5}])):
            self.bad(d)
        for i in ("", "a" * 65, "a/b", "../x", "a b", 'a"b', "a\nb", "a\n", "x.y", "a\\b", "\u00e4", "a'b", "ab\x00", "a;b", "a=b"):
            self.bad(maps_doc(maps=[{"id": i, "title": "T"}]))
        for t in ("", " ", "x" * 61, "a<b", "a>b", "a\nb", "a\x00b", "a\x7fb", "a\u0085b", "</script>"):
            self.bad(maps_doc(maps=[{"id": "x", "title": t}]))

    def test_limits_that_are_fine(self):
        self.assertTrue(D._maps_parse(maps_doc(maps=[{"id": "a" * 64, "title": "t" * 60}])))
        self.assertTrue(D._maps_parse(maps_doc(maps=[{"id": "n%d" % i, "title": "t"} for i in range(100)])))
        self.assertTrue(D._maps_parse(maps_doc(rev=0, maps=[])))

    def test_files_that_cannot_be_read(self):
        self.assertIsNone(D.maps_load(os.path.join(self.dir, "none.json")))
        for raw in (b"", b"{", b"[" * 200000, b"\xff\xfe\x00", b" " * (D.MAPS_WEB_BYTES + 1), b"null"):
            p = os.path.join(self.dir, "x.json")
            self.put(p, raw)
            self.assertIsNone(D.maps_load(p), raw[:20])
        bom = os.path.join(self.dir, "bom.json")
        self.put(bom, b"\xef\xbb\xbf" + json.dumps(maps_doc()).encode())
        self.assertTrue(D.maps_load(bom))
        deep = os.path.join(self.dir, "deep.json")
        self.put(deep, b"[" * 30000 + b"]" * 30000)             # (small enough to be read; the parser gives up)
        self.assertIsNone(D.maps_load(deep))


class WebList(Base):
    def setUp(self):
        super().setUp()
        self.reqs = []

    def answer(self, *answers):
        todo = list(answers)

        def opener(req, timeout):
            self.reqs.append(req)
            self.assertEqual(timeout, 10)
            a = todo.pop(0)
            a = a(req) if callable(a) and not isinstance(a, BaseException) else a
            if isinstance(a, BaseException):
                raise a
            return a
        p = mock.patch.object(D, "_modpacks_web_open", opener)
        p.start()
        self.addCleanup(p.stop)

    def fetch(self, ws=None):
        err = io.StringIO()
        with redirect_stderr(err):
            why = D.maps_web_fetch(ws if ws is not None else self.app.state.setdefault("maps_web", {}))
        self.log = err.getvalue()
        return why

    def http_error(self, code):
        import email.message
        return urllib.error.HTTPError(D.MAPS_WEB_URL, code, "x", email.message.Message(), io.BytesIO(b""))

    def test_a_newer_list_adds_its_maps_after_the_shipped_ones(self):
        raw = json.dumps(maps_doc(rev=2, maps=[{"id": "alpine_pass", "title": "Alpine Pass"}, {"id": "fjord-1", "title": "Fjord"}]),
                         indent=1).encode()
        self.answer(FakeResp(raw, headers={"ETag": '"abc"\x01'}))
        self.assertEqual(self.fetch(), "new")
        self.assertEqual(open(self.web, "rb").read(), raw)
        self.assertFalse(os.path.exists(self.web + ".tmp"))
        self.assertEqual(self.app.state["maps_web"]["etag"], '"abc"')
        self.assertEqual(self.ids(), D.BUILTIN_MAPS + ["alpine_pass", "fjord-1"])
        self.assertEqual(D.map_titles()["alpine_pass"], "Alpine Pass")
        self.assertEqual({k: v for k, v in D.map_titles().items() if k in D.MAP_TITLES}, D.MAP_TITLES)

    def test_the_request_carries_nothing_but_the_version(self):
        self.answer(self.http_error(304), self.http_error(304))
        ws = {"etag": '"abc"', "lm": "Sat, 05 Dec 2026 10:00:00 GMT"}
        self.assertEqual(self.fetch(ws), "same")
        req = self.reqs[0]
        self.assertEqual(req.full_url, D.SITE_URL + "maps-v1.json")
        self.assertEqual(D.urllib.parse.urlsplit(req.full_url).query, "")
        self.assertEqual((req.get_method(), req.data), ("GET", None))
        self.assertEqual(dict(req.header_items()), {"User-agent": "BeamMP-EasyServer/" + D.EASY_VERSION})
        self.put(self.web, maps_doc())
        self.assertEqual(self.fetch(ws), "same")
        self.assertEqual(dict(self.reqs[1].header_items()),
                         {"User-agent": "BeamMP-EasyServer/" + D.EASY_VERSION, "If-none-match": '"abc"',
                          "If-modified-since": "Sat, 05 Dec 2026 10:00:00 GMT"})

    def test_the_packs_and_the_maps_use_the_same_opener_and_never_follow_a_redirect(self):
        self.assertTrue(any(isinstance(h, D._PacksNoRedirect) for h in D._MODPACKS_WEB_OPENER.handlers))
        self.answer(self.http_error(302), self.http_error(404), OSError("no network"), urllib.error.URLError("down"))
        self.assertEqual([self.fetch() for _ in range(4)], ["moved", "http_404", "offline", "offline"])
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)
        self.assertIn("map lists: the website's copy was not used (offline)", self.log)

    def test_the_answer_is_cut_at_the_size_cap(self):
        big = json.dumps(maps_doc(maps=[{"id": "ok", "title": "x"}])).encode() + b" " * (D.MAPS_WEB_BYTES + 10)
        self.answer(FakeResp(big))
        self.assertEqual(self.fetch(), "bad")
        self.assertFalse(os.path.exists(self.web))

    def test_hostile_answers_are_never_saved(self):
        bodies = [b"<html>", b"[]", b"{}", json.dumps(maps_doc(maps=[{"id": "../../etc/passwd", "title": "x"}])).encode(),
                  json.dumps(maps_doc(maps=[{"id": "a\"\nMap = \"x", "title": "x"}])).encode(),
                  json.dumps(maps_doc(maps=[{"id": "x", "title": "<img src=x>"}])).encode(), b"[" * 100000, b"\xff\xfe",
                  json.dumps(maps_doc(rev="9")).encode()]
        self.answer(*[FakeResp(b) for b in bodies])
        for _ in bodies:
            self.assertEqual(self.fetch(), "bad")
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)

    def test_only_a_newer_rev_counts(self):
        self.answer(FakeResp(json.dumps(maps_doc(rev=1)).encode()), FakeResp(json.dumps(maps_doc(rev=0)).encode()),
                    FakeResp(json.dumps(maps_doc(rev=3)).encode()), FakeResp(json.dumps(maps_doc(rev=3)).encode()),
                    FakeResp(json.dumps(maps_doc(rev=2)).encode()))
        self.assertEqual([self.fetch(), self.fetch()], ["older", "older"])      # shipped rev is 1
        self.assertEqual(self.fetch(), "new")
        self.assertEqual([self.fetch(), self.fetch()], ["older", "older"])      # the saved copy's rev is 3
        self.assertEqual(D.maps_load(self.web)["rev"], 3)

    def test_a_saved_list_that_is_not_newer_than_the_shipped_one_is_ignored(self):
        self.put(self.web, maps_doc(rev=1))          # (an old copy after the program itself got a newer list)
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)
        self.put(self.web, maps_doc(rev=2))
        D._maps_rebuild(load=True)
        self.assertIn("alpine_pass", self.ids())
        self.put(self.web, b"damaged")
        D._maps_rebuild(load=True)
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)

    def test_the_list_only_adds(self):
        # a web list that names shipped maps (other capitals, other titles, even the whole list) changes nothing
        self.put(self.web, maps_doc(rev=5, maps=[{"id": "UTAH", "title": "Hacked"}, {"id": "Snowy_Mountain", "title": "Hacked"},
                                                  {"id": "gridmap_v2", "title": "Hacked"}, {"id": "new_one", "title": "New One"}]))
        D._maps_rebuild(load=True)
        self.assertEqual(self.ids(), D.BUILTIN_MAPS + ["new_one"])
        t = D.map_titles()
        self.assertEqual({k: t[k] for k in D.MAP_TITLES}, D.MAP_TITLES)
        self.assertEqual(len([m for m in self.ids() if m.lower() == "utah"]), 1)

    def test_the_switch_off_means_no_web_maps_and_no_saved_copy(self):
        self.put(self.web, maps_doc(rev=5))
        D._maps_rebuild(load=True)
        self.assertIn("alpine_pass", self.ids())
        self.app.settings["packs_web"] = False
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)            # at once, without any other call
        self.app.settings["packs_web"] = True
        self.assertIn("alpine_pass", self.ids())
        self.app.state["maps_web"] = {"etag": "x", "lm": "y", "next": 5}
        self.app.state["packs_web"] = {"etag": "x", "lm": "y", "next": 5}
        self.app.settings["packs_web"] = False
        D.packs_web_switched(False)
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(self.app.state["maps_web"], {})
        self.assertEqual(self.app.state["packs_web"], {})
        self.assertEqual(self.ids(), D.BUILTIN_MAPS)
        # an answer that arrives after the switch went off is not kept
        self.assertEqual(D._maps_web_take(json.dumps(maps_doc(rev=9)).encode(), {}, {}), "off")
        self.assertFalse(os.path.exists(self.web))

    def test_turning_it_on_keeps_the_plan_of_the_maps_too(self):
        self.app.state["maps_web"] = {"etag": "x", "next": 5}
        D.packs_web_switched(True)
        self.assertEqual(self.app.state["maps_web"], {"etag": "x"})

    def test_nothing_changes_when_the_network_is_down(self):
        self.put(self.web, maps_doc(rev=5))
        D._maps_rebuild(load=True)
        self.answer(OSError("offline"))
        self.assertEqual(self.fetch(), "offline")
        self.assertIn("alpine_pass", self.ids())        # the copy from before stays


class Tick(Base):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.app.maps_web_seen = True
        self.app.packs_web_seen = True

        def fetch(ws):
            self.calls.append(dict(ws))
            return "same"
        p = mock.patch.object(D, "maps_web_fetch", fetch)
        p.start()
        self.addCleanup(p.stop)

    def run_tick(self):
        D.App.maps_web_tick(self.app)
        th = D._MAPS_WEB["thread"]
        if th is not None:
            th.join(5)
            D._MAPS_WEB["thread"] = None
        return self.app.state.get("maps_web")

    def test_switch_off_no_request(self):
        self.app.settings["packs_web"] = False
        self.app.state["maps_web"] = {"next": 0}
        self.run_tick()
        self.assertEqual((self.calls, self.app.state["maps_web"], self.saves), ([], {"next": 0}, []))

    def test_its_own_plan_and_a_request_a_day(self):
        t = D.now()
        ws = self.run_tick()
        self.assertEqual(self.calls, [])
        self.assertTrue(t + 600 <= ws["next"] <= t + 7200 + 5, ws)
        self.assertNotIn("packs_web", self.app.state)
        ws["next"] = t - 1
        ws = self.run_tick()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(t + 24 * 3600 <= ws["next"] <= t + 25 * 3600 + 5, ws)
        self.assertEqual(ws["why"], "same")
        self.run_tick()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(D._MAPS_WEB["run"].acquire(blocking=False))     # released after the request
        D._MAPS_WEB["run"].release()

    def test_the_tick_is_in_the_monitor_list(self):
        src = _read("dashboard", "dashboard.py")
        self.assertIn('("map lists", self.maps_web_tick)', src)
        self.assertIn('("new maps", self.maps_game_tick)', src)


class GameFolder(Base):
    def test_finds_the_new_map_and_reads_its_files_loosely(self):
        g = self.game({"snowy_mountain.zip": ("snowy_mountain", SNOWY),
                       "alpine_pass.zip": ("alpine_pass", '{"title": "Alpine Pass Rally", "isAuxiliary": false}'),
                       "tough_one.zip": ("tough_one", "/* c */ {'title': 1,\n \"title\": \"levels.tough_one.info.title\"\n \"x\": 1 }")})
        found = D.maps_scan_game(g)
        self.assertEqual([m["id"] for m in found], ["alpine_pass", "snowy_mountain", "tough_one"])
        t = {m["id"]: m["title"] for m in found}
        self.assertEqual(t["alpine_pass"], "Alpine Pass Rally")         # a real name is kept
        self.assertEqual(t["snowy_mountain"], "Snowy Mountain")         # a translation key becomes a readable name
        self.assertEqual(t["tough_one"], "Tough One")

    def test_the_shipped_list_knows_its_own_names_and_spelling(self):
        g = self.game({"snowy_mountain.zip": ("snowy_mountain", SNOWY), "Utah.zip": ("Utah", None),
                       "Industrial.zip": ("Industrial", None), "Cliff.zip": ("Cliff", None), "new_map.zip": ("New_Map", None)})
        self.assertTrue(D.maps_game_refresh(g))
        ids = self.ids()
        self.assertEqual(ids, D.BUILTIN_MAPS + ["Cliff", "New_Map"])
        self.assertEqual(len([m for m in ids if m.lower() in ("utah", "industrial", "snowy_mountain")]), 3)
        self.assertEqual([m for m in ids if m.lower() == "utah"], ["utah"])
        t = D.map_titles()
        self.assertEqual((t["utah"], t["snowy_mountain"], t["Cliff"], t["New_Map"]), ("Utah, USA", "North Cascades", "Cliff", "New Map"))

    def test_the_web_list_comes_first_and_decides_the_spelling_and_title(self):
        self.put(self.web, maps_doc(rev=4, maps=[{"id": "alpine_pass", "title": "Alpine Pass"}]))
        D._maps_rebuild(load=True)
        g = self.game({"a.zip": ("Alpine_Pass", None), "b.zip": ("other_map", None)})
        D.maps_game_refresh(g)
        self.assertEqual(self.ids(), D.BUILTIN_MAPS + ["alpine_pass", "other_map"])
        self.assertEqual(D.map_titles()["alpine_pass"], "Alpine Pass")

    def test_auxiliary_template_and_test_levels_are_left_out(self):
        g = self.game({"aux.zip": ("garage_x", '{"isAuxiliary": true}'), "aux2.zip": ("garage_y", '{"title": "T", "isAuxiliary" : TRUE }'),
                       "tpl.zip": ("template", None), "tpl2.zip": ("level_template", None), "t.zip": ("test", None),
                       "t2.zip": ("test_level_3", None), "t3.zip": ("empty", None),
                       "commented.zip": ("commented_out", '{\n // "isAuxiliary": true,\n "title": "Real"\n}'),
                       "real.zip": ("a_test_track", None)})
        self.assertEqual([m["id"] for m in D.maps_scan_game(g)], ["a_test_track", "commented_out"])

    def test_damaged_and_odd_files_mean_nothing_found_not_an_error(self):
        g = self.game({"bad.zip": b"this is not a zip", "empty.zip": b"", "other.txt": b"x", "ok.zip": ("fine_map", None),
                       "noinfo.zip": b""})
        level_zip(os.path.join(g, "content", "levels", "noinfo.zip"), "x", entry="levels/x/main.level.json")
        level_zip(os.path.join(g, "content", "levels", "badid.zip"), "x y", entry="levels/x y/info.json")
        level_zip(os.path.join(g, "content", "levels", "evil.zip"), "x", entry="levels/..%2f..%2fetc/info.json")
        level_zip(os.path.join(g, "content", "levels", "deep.zip"), "x", entry="levels/a/b/info.json")
        level_zip(os.path.join(g, "content", "levels", "hostile.zip"), "x", entry='levels/a"\nMap="x/info.json')
        level_zip(os.path.join(g, "content", "levels", "big.zip"), "big_one", info='{"title": "x"}' + " " * (D.MAPS_INFO_BYTES + 5))
        os.makedirs(os.path.join(g, "content", "levels", "folder.zip"))
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual([m["id"] for m in D.maps_scan_game(g)], ["fine_map"])
            self.assertEqual(D.maps_scan_game(os.path.join(self.dir, "no-such-game")), [])
            self.assertEqual(D.maps_scan_game(self.dir), [])
            self.assertFalse(D.maps_game_refresh(os.path.join(self.dir, "no-such-game")))
        self.assertEqual(err.getvalue(), "")

    def test_a_title_that_is_not_fit_is_made_from_the_id(self):
        g = self.game({"a.zip": ("long_title_map", '{"title": "%s"}' % ("x" * 80)), "b.zip": ("tag_map", '{"title": "<b>Hi</b>"}'),
                       "c.zip": ("ctl_map", '{"title": "A\\u0007B"}'), "d.zip": ("unicode_map", '{"title": "Sch\\u00f6ne Stra\\u00dfe"}'),
                       "e.zip": ("nokey_map", '{"name": "x"}')})
        t = {m["id"]: m["title"] for m in D.maps_scan_game(g)}
        self.assertEqual(t, {"long_title_map": "Long Title Map", "tag_map": "Tag Map", "ctl_map": "Ctl Map",
                             "unicode_map": "Sch\u00f6ne Stra\u00dfe", "nokey_map": "Nokey Map"})

    def test_only_checked_ids_ever_get_in(self):
        g = self.game({"a.zip": ("ok_map", None), "b.zip": ("x.y", None)})
        D.maps_game_refresh(g)
        for m in self.ids():
            self.assertTrue(OK_ID.fullmatch(m), m)
        self.assertNotIn("x.y", self.ids())

    def test_the_folder_listing_is_the_cache(self):
        g = self.game({"a.zip": ("first_map", None)})
        with mock.patch.object(D, "maps_scan_game", wraps=D.maps_scan_game) as scan:
            self.assertTrue(D.maps_game_refresh(g))
            self.assertFalse(D.maps_game_refresh(g))
            self.assertFalse(D.maps_game_refresh(g))
            self.assertEqual(scan.call_count, 1)
            level_zip(os.path.join(g, "content", "levels", "b.zip"), "second_map")
            self.assertTrue(D.maps_game_refresh(g))
            self.assertEqual(scan.call_count, 2)
            # same names, other size (the game updated a level): looked at again, nothing new found
            p = os.path.join(g, "content", "levels", "b.zip")
            level_zip(p, "second_map", info='{"title": "levels.second_map.info.title"}\n' + " ".join(str(i) for i in range(300)))
            self.assertFalse(D.maps_game_refresh(g))
            self.assertEqual(scan.call_count, 3)
        self.assertEqual(self.ids(), D.BUILTIN_MAPS + ["first_map", "second_map"])

    def _locked(self, name):
        """zipfile.ZipFile as it behaves while Steam or the game holds one file: that file cannot be opened."""
        real = zipfile.ZipFile

        def fake(path, *a, **k):
            if str(path).endswith(name):
                raise PermissionError("in use")
            return real(path, *a, **k)
        return mock.patch.object(zipfile, "ZipFile", fake)

    def test_a_file_that_could_not_be_opened_is_tried_again_next_time(self):
        g = self.game({"a.zip": ("first_map", None), "b.zip": ("second_map", None)})
        errs = []
        with self._locked("b.zip"):
            self.assertEqual([m["id"] for m in D.maps_scan_game(g, errs)], ["first_map"])
            self.assertEqual([os.path.basename(x) for x in errs], ["b.zip"])
            self.assertTrue(D.maps_game_refresh(g))
        self.assertIn("first_map", self.ids())
        self.assertNotIn("second_map", self.ids())
        self.assertIsNone(D._MAPS["game_key"])                      # the listing was not remembered
        self.assertTrue(D.maps_game_refresh(g))                     # same names, sizes and times: looked at again anyway
        self.assertIn("second_map", self.ids())
        self.assertFalse(D.maps_game_refresh(g))                    # and now it is the cache again
        self.assertIsNotNone(D._MAPS["game_key"])

    def test_a_file_that_could_not_be_opened_never_drops_a_map_found_before(self):
        g = self.game({"a.zip": ("first_map", None), "b.zip": ("second_map", None)})
        self.assertTrue(D.maps_game_refresh(g))
        level_zip(os.path.join(g, "content", "levels", "c.zip"), "third_map")
        with self._locked("b.zip"):
            self.assertTrue(D.maps_game_refresh(g))
        for m in ("first_map", "second_map", "third_map"):
            self.assertIn(m, self.ids())
        self.assertEqual([m["id"] for m in D._MAPS["game"]], ["first_map", "second_map", "third_map"])

    def test_damaged_files_are_not_errors_to_try_again(self):
        g = self.game({"bad.zip": b"this is not a zip", "empty.zip": b"", "ok.zip": ("fine_map", None)})
        errs = []
        self.assertEqual([m["id"] for m in D.maps_scan_game(g, errs)], ["fine_map"])
        self.assertEqual(errs, [])
        self.assertTrue(D.maps_game_refresh(g))
        self.assertFalse(D.maps_game_refresh(g))                    # damaged files stay cached

    def test_no_game_found_keeps_what_was_found(self):
        D.maps_game_refresh(self.game({"a.zip": ("kept_map", None)}))
        with mock.patch.object(D, "tg_steam_game", lambda: (None, "steam")):
            self.assertFalse(D.maps_game_refresh())
        self.assertIn("kept_map", self.ids())

    def test_the_steam_game_is_used_when_no_folder_is_given(self):
        g = self.game({"a.zip": ("from_steam", None)})
        with mock.patch.object(D, "tg_steam_game", lambda: (g, "")):
            self.assertTrue(D.maps_game_refresh())
        self.assertIn("from_steam", self.ids())
        with mock.patch.object(D, "tg_steam_game", mock.Mock(side_effect=RuntimeError("boom"))), redirect_stderr(io.StringIO()):
            self.assertFalse(D.maps_game_refresh())

    def test_the_work_never_needs_the_big_lock(self):
        class NoLock:
            def __enter__(self):
                raise AssertionError("LOCK taken")

            def __exit__(self, *a):
                return False
        g = self.game({"a.zip": ("lockfree", None)})
        with mock.patch.object(D, "LOCK", NoLock()):
            self.assertTrue(D.maps_game_refresh(g))
            self.assertIn("lockfree", D.builtin_maps())
            D.map_titles()

    def test_many_files_are_capped(self):
        g = self.game({})
        lv = os.path.join(g, "content", "levels")
        for i in range(D.MAPS_ZIPS_MAX + 20):
            with open(os.path.join(lv, "z%04d.zip" % i), "wb") as f:
                f.write(b"x")
        self.assertEqual(len(D._maps_game_zips(g)), D.MAPS_ZIPS_MAX)
        self.assertEqual(D.maps_scan_game(g), [])

    def test_the_tick_only_runs_on_windows_and_never_twice_at_once(self):
        app = types.SimpleNamespace()
        called = []
        with mock.patch.object(D, "_maps_game_job", lambda: (called.append(1), D._MAPS_GAME["run"].release())):
            with mock.patch.object(D, "IS_WIN", False):
                D.App.maps_game_tick(app)
            self.assertEqual(called, [])
            with mock.patch.object(D, "IS_WIN", True):
                D.App.maps_game_tick(app)
                th = D._MAPS_GAME["thread"]
                th.join(5)
                D.App.maps_game_tick(app)       # (15 minutes have not passed)
            self.assertEqual(called, [1])
            app.maps_game_next = 0
            self.assertTrue(D._MAPS_GAME["run"].acquire(blocking=False))
            try:
                with mock.patch.object(D, "IS_WIN", True):
                    D.App.maps_game_tick(app)
            finally:
                D._MAPS_GAME["run"].release()
            self.assertEqual(called, [1])


class UsedWhereMapsAreChecked(Base):
    @classmethod
    def setUpClass(cls):
        harness.owner()         # makes the main server

    def stub(self, state="stopped"):
        self.written = []
        text = '[General]\nName = "t"\nMap = "/levels/gridmap_v2/info.json"\n'
        return types.SimpleNamespace(read_config_text=lambda: text, write_config_text=lambda t, why="": self.written.append(t),
                                     server=types.SimpleNamespace(status=lambda: {"state": state}))

    def test_a_map_switch_to_a_found_map_works_and_to_an_unknown_one_does_not(self):
        app = self.stub()
        ok, note = D.App.switch_map(app, "alpine_pass")
        self.assertFalse(ok)
        self.assertEqual(self.written, [])
        D.maps_game_refresh(self.game({"a.zip": ("alpine_pass", None)}))
        ok, note = D.App.switch_map(app, "alpine_pass")
        self.assertTrue(ok, note)
        self.assertEqual(len(self.written), 1)
        self.assertIn('Map = "/levels/alpine_pass/info.json"', self.written[0])
        self.assertTrue(D.App.switch_map(app, "snowy_mountain")[0])
        self.assertIn('Map = "/levels/snowy_mountain/info.json"', self.written[1])
        for bad in ("../x", 'a"b', "a b", "", None, "x/y"):
            self.assertFalse(D.App.switch_map(app, bad)[0], bad)
        self.assertEqual(len(self.written), 2)

    def test_the_config_check_accepts_a_found_map_and_warns_about_an_unknown_one(self):
        def warns(name):
            text = '[General]\nName = "t"\nPort = 30814\nMaxPlayers = 8\nMaxCars = 1\nMap = "/levels/%s/info.json"\n' % name
            return [i for i in D.validate_config(text, 30815, False)[1] if i["field"] == "Map"]
        self.assertEqual(warns("snowy_mountain"), [])
        self.assertEqual(len(warns("alpine_pass")), 1)
        D.maps_game_refresh(self.game({"a.zip": ("alpine_pass", None)}))
        self.assertEqual(warns("alpine_pass"), [])

    def test_votes_and_events_use_the_same_list(self):
        self.assertNotIn("alpine_pass", D.totw_installed())
        D.maps_game_refresh(self.game({"a.zip": ("alpine_pass", None)}))
        self.assertIn("alpine_pass", D.totw_installed())
        self.assertIn("snowy_mountain", D.totw_installed())

    def test_no_run_time_place_uses_the_shipped_constant_any_more(self):
        src = _read("dashboard", "dashboard.py")
        lines = [(n, l) for n, l in enumerate(src.splitlines(), 1) if re.search(r"\b(BUILTIN_MAPS|MAP_TITLES)\b", l) and not l.lstrip().startswith("#")]
        # the definitions, the rebuild, and the ready-made styles (they ship with the code and may keep the constant)
        allowed = ("BUILTIN_MAPS = [", "MAP_TITLES = {", "ids, titles = list(BUILTIN_MAPS), dict(MAP_TITLES)",
                   'e.get("map") not in BUILTIN_MAPS', "clean_event(e, set(BUILTIN_MAPS), set()")
        for n, l in lines:
            self.assertTrue(any(a in l for a in allowed), "%d: %s" % (n, l.strip()))


if __name__ == "__main__":
    unittest.main()
