"""Ready-made mod packs (1.21.0): the data file dashboard/modpacks.json, its loader and how the file
reaches every install (release ZIPs, self-update, installers, Docker). Plain function tests: Windows and Linux."""
import io
import json
import os
import re
import shutil
import tempfile
import time
import types
import unittest
from unittest import mock
from contextlib import redirect_stderr

import harness
from harness import D
import selfupdate as S

ROOT = harness.ROOT
ERR = "The list of ready-made packs is missing or damaged. Update or reinstall EasyServer."
RLO, LRI, PDI, LRM, RLM = "‮", "⁦", "⁩", "‎", "‏"


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def esc(hex4):
    """A JSON \\uXXXX escape as text (so no surrogate ever sits in this file)."""
    return "\\" + "u" + hex4


def mod(i, **kw):
    return dict({"id": i, "title": "Car %s" % i, "author": "Someone"}, **kw)


def pack(pid="oem-plus", name="OEM+", mods=None, **kw):
    return dict({"id": pid, "name": name, "desc": "Factory-look cars.", "theme": "OEM+",
                 "mods": mods if mods is not None else [mod(13061), mod(29318)]}, **kw)


def data(packs=None, **kw):
    return dict({"format": "easyserver-modpacks", "version": 1, "updated": "2026-12-01",
                 "packs": packs if packs is not None else [pack()]}, **kw)


class Loader(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-packs-")
        self.path = os.path.join(self.dir, "modpacks.json")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def load(self, d, raw=None):
        with open(self.path, "wb") as f:
            f.write(raw if raw is not None else json.dumps(d, ensure_ascii=False).encode("utf-8"))
        D._MODPACKS_CACHE.clear()     # two writes of the same size can share an mtime on a coarse clock
        err = io.StringIO()
        with redirect_stderr(err):
            r = D.load_modpacks(self.path)
        self.log = err.getvalue()
        return r

    def test_good_sample(self):
        d = data([pack(mods=[mod(13061, note="106 configs, very customisable", rating=4.9, kind="Land"),
                             mod(29318, author="")])], about="for people", extra={"x": 1})
        r = self.load(d)
        self.assertEqual((r["error"], r["dropped"], r["updated"]), ("", 0, "2026-12-01"))
        self.assertEqual(r["packs"], [{"id": "oem-plus", "name": "OEM+", "desc": "Factory-look cars.", "theme": "OEM+",
                                       "kind": "cars", "mods": [{"id": 13061, "title": "Car 13061", "author": "Someone",
                                                 "note": "106 configs, very customisable"},
                                                {"id": 29318, "title": "Car 29318", "author": "", "note": ""}]}])
        self.assertEqual(self.log, "")

    def test_broken_files_give_the_error(self):
        cases = {"not a dict": [data()], "wrong format": data(format="other"), "wrong version": data(version=2),
                 "version true": data(version=True), "packs not a list": data(packs={"a": 1}),
                 "no packs": data(packs=[]), "no usable pack": data(packs=[pack(mods=[mod(0)])])}
        for why, d in cases.items():
            r = self.load(d)
            self.assertEqual((r["packs"], r["error"]), ([], ERR), why)
        for why, raw in (("not json", b"{nope"), ("not utf-8", b'{"format": "\xff"}'), ("empty", b""),
                         ("too big", json.dumps(data()).encode() + b" " * (2 * 1024 * 1024))):
            r = self.load(None, raw)
            self.assertEqual((r["packs"], r["error"]), ([], ERR), why)
        r = D.load_modpacks(os.path.join(self.dir, "missing.json"))
        self.assertEqual((r["packs"], r["error"]), ([], ERR))

    def test_text_is_cleaned(self):
        m = mod(5, title="<b>Fast</b>" + RLO + " car\x00\x07 " + LRI + "x" + PDI, author="a\tb\n  c", note="x" * 300)
        r = self.load(data([pack(desc="One\nline <script>", theme="T" * 50, mods=[m])]))
        p = r["packs"][0]
        self.assertEqual(p["mods"][0]["title"], "bFast/b car x")
        self.assertEqual(p["mods"][0]["author"], "ab c")     # control characters go (spec 1.2)
        self.assertEqual(p["mods"][0]["note"], "x" * 140)
        self.assertEqual(p["desc"], "Oneline script")
        self.assertEqual(p["theme"], "T" * 32)
        self.assertEqual(r["dropped"], 0)

    def test_pack_text(self):
        self.assertEqual(D.pack_text(None, 10), "")
        self.assertEqual(D.pack_text(5, 10), "")
        self.assertEqual(D.pack_text("Cherrier Émoussé & Hikari Speed 光 'x'", 99),
                         "Cherrier Émoussé & Hikari Speed 光 'x'")
        self.assertEqual(D.pack_text("  a  " + LRM + RLM + " b ", 99), "a b")
        self.assertEqual(D.pack_text("abc def", 4), "abc")
        self.assertEqual(len(D.pack_text("y" * 500, 120)), 120)

    def test_lone_surrogates_are_removed(self):
        # a JSON "\ud800"-style escape gives a str that can't be written as UTF-8 (activity log, notifications)
        raw = ('{"format": "easyserver-modpacks", "version": 1, "packs": [{"id": "ab", "name": "AB", '
               '"desc": "x%sy", "mods": [{"id": 5, "title": "T%s", "author": "%s%s ok"}]}]}'
               % (esc("d83d"), esc("dc00"), esc("d83d"), esc("de00")))
        p = self.load(None, raw.encode("ascii"))["packs"][0]
        self.assertEqual((p["desc"], p["mods"][0]["title"]), ("xy", "T"))
        self.assertEqual(p["mods"][0]["author"], chr(0x1F600) + " ok")      # a real pair is one character: kept
        for v in (p["desc"], p["mods"][0]["title"], p["mods"][0]["author"]):
            v.encode("utf-8")
        only = raw.replace('"T' + esc("dc00") + '"', '"' + esc("dc00") + '"')
        self.assertEqual(self.load(None, only.encode("ascii"))["error"], ERR)    # its only mod has no title left

    def test_bad_mods_are_dropped_one_by_one(self):
        mods = [mod(1), mod(True), mod("2"), mod(0), mod(10 ** 7), mod(-3), mod(2.0), mod(1), mod(3, title=""),
                mod(4, title="<>"), "not a dict", mod(9999999)]
        r = self.load(data([pack(mods=mods)]))
        self.assertEqual([m["id"] for m in r["packs"][0]["mods"]], [1, 9999999])
        self.assertEqual(r["dropped"], 10)
        self.assertEqual(self.log.strip(), "modpacks.json: left out 10 entries that did not pass the checks")

    def test_limits(self):
        r = self.load(data([pack(mods=[mod(i) for i in range(1, 62)])]))
        self.assertEqual([m["id"] for m in r["packs"][0]["mods"]], list(range(1, 61)))
        self.assertEqual(r["dropped"], 1)
        r = self.load(data([pack("p%02d" % i, "Pack %d" % i) for i in range(13)]))
        self.assertEqual([p["id"] for p in r["packs"]], ["p%02d" % i for i in range(12)])
        self.assertEqual(r["dropped"], 1)

    def test_bad_packs_are_dropped(self):
        packs = [pack("good", "Good"), pack("good", "Same id"), pack("Bad-Id", "Upper"), pack("x", "Too short id"),
                 pack("a" * 33, "Long id"), pack(7, "Number id"), pack("name-bad", "Bad/name"), pack("no-name", ""),
                 pack("empty", "Empty", mods=[]), pack("all-bad", "All bad", mods=[mod(0)]),
                 pack("no-list", "No list", mods={"a": 1}), "not a dict", pack("good-2", "Good two")]
        r = self.load(data(packs))
        self.assertEqual([p["id"] for p in r["packs"]], ["good", "good-2"])
        self.assertEqual(r["dropped"], 12)     # 10 packs + "not a dict" + the bad mod of "all-bad"

    def test_names_can_be_saved_as_a_mod_pack(self):
        r = self.load(data([pack("long", "N" * 60), pack("spaces", "  Drift   night  "), pack("accent", "Émoussé & co.")]))
        names = [p["name"] for p in r["packs"]]
        self.assertEqual(names, ["N" * 40, "Drift night", "Émoussé & co."])
        for n in names:
            self.assertEqual(D.clean_set_name(n), n)

    def test_same_mod_in_two_packs(self):
        r = self.load(data([pack("a-1", "A"), pack("b-2", "B")]))
        self.assertEqual(r["dropped"], 0)
        self.assertEqual(len(r["packs"]), 2)

    def test_updated(self):
        self.assertEqual(self.load(data(updated="1 Dec"))["updated"], "")
        self.assertEqual(self.load(data(updated=20261201))["updated"], "")
        d = data()
        del d["updated"]
        self.assertEqual(self.load(d)["updated"], "")
        # only a real day in ASCII digits (Python's \d would take fullwidth digits; the UI could not show them)
        for bad in ("２０２６-12-01", "2026-13-01", "2026-02-30", "2026-00-10", "0000-01-01",
                    "2026-12-01\n", ["2026-12-01"]):
            self.assertEqual(self.load(data(updated=bad))["updated"], "", bad)
        self.assertEqual(self.load(data(updated="2028-02-29"))["updated"], "2028-02-29")

    def test_cache_reads_again_after_a_change(self):
        r = self.load(data())
        self.assertEqual(len(r["packs"][0]["mods"]), 2)
        st = os.stat(self.path)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("x" * st.st_size)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(D.load_modpacks(self.path)["packs"][0]["id"], "oem-plus")    # cached (same mtime and size)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
        self.assertEqual(D.load_modpacks(self.path)["error"], ERR)
        self.load(data([pack(mods=[mod(1), mod(2), mod(3)])]))
        os.utime(self.path, ns=(st.st_atime_ns, int(time.time() * 1e9) + 5 * 10 ** 9))
        self.assertEqual(len(D.load_modpacks(self.path)["packs"][0]["mods"]), 3)

    def test_sizes(self):
        mods = [mod(1, mb=237), mod(2, mb=1), mod(3, mb=20000), mod(4), mod(5, mb=0), mod(6, mb=20001),
                mod(7, mb=True), mod(8, mb="50"), mod(9, mb=12.5), mod(10, mb=-4), mod(11, mb=None), mod(12, mb=[5])]
        r = self.load(data([pack(mods=mods)]))
        got = r["packs"][0]["mods"]
        self.assertEqual([m["id"] for m in got], list(range(1, 13)))      # a bad size never drops the mod
        self.assertEqual(r["dropped"], 0)
        self.assertEqual([m.get("mb") for m in got], [237, 1, 20000] + [None] * 9)
        self.assertEqual([("mb" in m) for m in got], [True] * 3 + [False] * 9)
        self.assertEqual(D.modpack_size(got), (20238, False))
        self.assertEqual(D.modpack_size(got[:3]), (20238, True))
        self.assertEqual(D.modpack_size(got[3:]), (0, False))

    def test_callers_cannot_change_the_cache(self):
        r = self.load(data())
        r["packs"][0]["mods"][0]["state"] = "on"
        r["packs"][0]["name"] = "changed"
        again = D.load_modpacks(self.path)
        self.assertNotIn("state", again["packs"][0]["mods"][0])
        self.assertEqual(again["packs"][0]["name"], "OEM+")


def mappack(pid="tracks", name="Race tracks", mods=None, **kw):
    return dict({"id": pid, "kind": "maps", "name": name, "desc": "Circuits.", "theme": "Tracks",
                 "mods": mods if mods is not None else [mod(21834, mb=362), mod(285, mb=47)]}, **kw)


def day(offset):
    """The UTC day `offset` days from now, as the strict check counts it."""
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + offset * 86400))


class MorePacks(unittest.TestCase):
    """1.22: "more_packs" with "kind" (map packs), "rev" and the strict mode for fetched files (spec map-packs 1.4)."""
    setUp = Loader.setUp
    load = Loader.load

    def test_map_packs_are_read_with_their_kind(self):
        r = self.load(data(more_packs=[mappack(), dict(pack("more-cars", "More cars"), kind="cars")]))
        self.assertEqual((r["error"], r["dropped"], r["ignored"]), ("", 0, 0))
        self.assertEqual([(p["id"], p["kind"]) for p in r["packs"]],
                         [("oem-plus", "cars"), ("tracks", "maps"), ("more-cars", "cars")])
        self.assertEqual(r["packs"][1]["mods"][0], {"id": 21834, "title": "Car 21834", "author": "Someone", "note": "",
                                                    "mb": 362})
        self.assertEqual(self.log, "")

    def test_other_kinds_inside_packs_are_dropped(self):
        for kind in ("maps", "skins", None, 5):
            r = self.load(data([pack(), dict(pack("other", "Other"), kind=kind)]))
            self.assertEqual(([p["id"] for p in r["packs"]], r["dropped"], r["ignored"]), (["oem-plus"], 1, 0), kind)
        r = self.load(data([dict(pack(), kind="cars")]))
        self.assertEqual((r["packs"][0]["kind"], r["dropped"]), ("cars", 0))

    def test_unknown_or_missing_kind_in_more_packs_is_ignored_not_damage(self):
        missing = mappack("no-kind", "No kind")
        del missing["kind"]
        for p in (mappack("skins", "Skins", kind="skins"), missing, mappack("odd", "Odd", kind=["maps"]),
                  mappack("upper", "Upper", kind="Maps")):
            r = self.load(data(more_packs=[p, mappack()]))
            self.assertEqual(([x["id"] for x in r["packs"]], r["dropped"], r["ignored"]),
                             (["oem-plus", "tracks"], 0, 1), p["id"])
            self.assertEqual(self.log, "")
        # strict mode only rejects damage, so a list made for a later EasyServer still works
        d = data(more_packs=[mappack("skins", "Skins", kind="skins"), mappack()])
        self.assertIsNotNone(D._modpacks_parse(d, strict=True))

    def test_more_packs_not_a_list_or_not_a_dict(self):
        r = self.load(data(more_packs={"a": 1}))
        self.assertEqual(([p["id"] for p in r["packs"]], r["dropped"]), (["oem-plus"], 1))
        r = self.load(data(more_packs=["x", 5, mappack()]))
        self.assertEqual(([p["id"] for p in r["packs"]], r["dropped"], r["ignored"]), (["oem-plus", "tracks"], 2, 0))
        r = self.load(data(more_packs=[]))
        self.assertEqual((len(r["packs"]), r["dropped"]), (1, 0))

    def test_map_limits(self):
        r = self.load(data(more_packs=[mappack(mods=[mod(i, mb=100) for i in range(1, 22)])]))
        self.assertEqual([m["id"] for m in r["packs"][1]["mods"]], list(range(1, 21)))     # 21 maps -> 20
        self.assertEqual(r["dropped"], 1)
        r = self.load(data(more_packs=[mappack(mods=[mod(1, mb=4000), mod(2, mb=4001), mod(3), mod(4, mb=0),
                                                     mod(5, mb="50"), mod(6, mb=20000)])]))
        got = r["packs"][1]["mods"]
        self.assertEqual([m["id"] for m in got], [1, 3, 4, 5])      # a map over 4000 MB can never be added: left out
        self.assertEqual([m.get("mb") for m in got], [4000, None, None, None])   # without a size it is kept
        self.assertEqual(r["dropped"], 2)
        # a car pack in more_packs keeps the car limits
        r = self.load(data(more_packs=[dict(pack("big", "Big", mods=[mod(i, mb=5000) for i in range(1, 62)]),
                                            kind="cars")]))
        self.assertEqual((len(r["packs"][1]["mods"]), r["packs"][1]["mods"][0]["mb"], r["dropped"]), (60, 5000, 1))

    def test_twelve_more_packs_and_ids_unique_across_both_lists(self):
        r = self.load(data([pack("p%02d" % i, "Pack %d" % i) for i in range(12)],
                           more_packs=[mappack("m%02d" % i, "Maps %d" % i) for i in range(13)]))
        self.assertEqual(len(r["packs"]), 24)
        self.assertEqual([p["id"] for p in r["packs"][12:]], ["m%02d" % i for i in range(12)])
        self.assertEqual(r["dropped"], 1)
        r = self.load(data(more_packs=[mappack("oem-plus", "Same id"), mappack()]))
        self.assertEqual(([p["id"] for p in r["packs"]], r["dropped"]), (["oem-plus", "tracks"], 1))

    def test_rev(self):
        self.assertEqual(self.load(data())["rev"], 0)
        for good in (1, 3, 10 ** 6):
            self.assertEqual(self.load(data(rev=good))["rev"], good)
        for bad in (0, -1, 10 ** 6 + 1, True, 2.0, "3", None, [1]):
            r = self.load(data(rev=bad))
            self.assertEqual((r["rev"], r["dropped"]), (0, 0), bad)
        self.assertEqual(D.load_modpacks(os.path.join(self.dir, "missing.json"))["rev"], 0)

    def test_strict(self):
        good = data(updated=day(0), more_packs=[mappack()])
        self.assertIsNotNone(D._modpacks_parse(good, strict=True))
        self.assertIsNotNone(D._modpacks_parse(dict(good, updated=day(2)), strict=True))
        self.assertIsNone(D._modpacks_parse(dict(good, updated=day(3)), strict=True))
        self.assertIsNotNone(D._modpacks_parse(dict(good, updated=day(3))))           # normal mode doesn't care
        self.assertIsNotNone(D._modpacks_parse(dict(good, updated="2020-01-01"), strict=True))
        no_date = dict(good)
        del no_date["updated"]
        for bad in (no_date, dict(good, updated="2026-02-30"), dict(good, updated="soon"),
                    dict(good, more_packs=[mappack(mods=[mod(1, mb=4001), mod(2, mb=5)])]),
                    dict(good, packs=[pack(), dict(pack("x-maps", "X"), kind="maps")]),
                    dict(good, packs=[pack(mods=[mod(1), mod(0)])]), dict(good, more_packs="x")):
            self.assertIsNone(D._modpacks_parse(bad, strict=True))
            self.assertIsNotNone(D._modpacks_parse(bad))

    def test_what_a_121_dashboard_sees(self):
        # 1.21.0 reads only "packs": a file with map packs in "more_packs" gives it car packs only
        d = data(more_packs=[mappack()])
        old = D._modpacks_parse({k: v for k, v in d.items() if k != "more_packs"})
        self.assertEqual([(p["id"], p["kind"]) for p in old["packs"]], [("oem-plus", "cars")])


class ShippedFile(unittest.TestCase):
    def test_the_shipped_file_is_clean(self):
        err = io.StringIO()
        with redirect_stderr(err):
            r = D.load_modpacks()
        self.assertEqual(D.MODPACKS_FILE, os.path.join(ROOT, "dashboard", "modpacks.json"))
        self.assertEqual((r["error"], r["dropped"]), ("", 0))
        self.assertEqual(err.getvalue(), "")
        self.assertRegex(r["updated"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(r["ignored"], 0)
        self.assertEqual(len([p for p in r["packs"] if p["kind"] == "cars"]), 10)   # README and changelog say "ten"
        with open(D.MODPACKS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(len(raw["packs"]) + len(raw.get("more_packs", [])), len(r["packs"]))   # nothing was left out
        for p, rp in zip(r["packs"], raw["packs"] + raw.get("more_packs", [])):
            self.assertTrue(1 <= len(p["mods"]) <= (D.MAPPACK_MODS_MAX if p["kind"] == "maps" else D.MODPACK_MODS_MAX),
                            p["id"])
            self.assertEqual(len(p["mods"]), len(rp["mods"]), p["id"])
            self.assertEqual(D.clean_set_name(p["name"]), p["name"])
            self.assertEqual(p["name"], rp["name"])
            self.assertEqual((p["desc"], p["theme"]), (rp.get("desc", ""), rp.get("theme", "")), p["id"])   # not cut
            ids = [m["id"] for m in p["mods"]]
            self.assertEqual(len(ids), len(set(ids)), p["id"])
            for m, rm in zip(p["mods"], rp["mods"]):
                self.assertEqual((m["title"], m["author"], m["note"]),
                                 (rm["title"], rm.get("author", ""), rm.get("note", "")), m["id"])  # nothing cut
                self.assertEqual(m.get("mb"), rm.get("mb"), m["id"])       # every size passes the checks
                self.assertIsInstance(m.get("mb"), int, m["id"])            # the shipped file has a size for each mod

    def test_map_packs_only_in_more_packs(self):
        with open(D.MODPACKS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertTrue(all(p.get("kind", "cars") == "cars" for p in raw["packs"]))
        self.assertTrue(type(raw.get("rev")) is int and 1 <= raw["rev"] <= 10 ** 6)
        maps = [p for p in raw.get("more_packs", []) if p.get("kind") == "maps"]
        self.assertTrue(3 <= len(maps) <= D.MOREPACKS_MAX)
        for p in maps:
            self.assertTrue(1 <= len(p["mods"]) <= D.MAPPACK_MODS_MAX, p["id"])
            for m in p["mods"]:
                self.assertTrue(type(m.get("mb")) is int and 1 <= m["mb"] <= 3500, (p["id"], m["id"]))   # data rule
        r = D.load_modpacks()
        self.assertEqual(sorted(p["id"] for p in r["packs"] if p["kind"] == "maps"), sorted(p["id"] for p in maps))
        # what a 1.21.0 dashboard sees in this file: the car packs only
        old = D._modpacks_parse({k: v for k, v in raw.items() if k != "more_packs"})
        self.assertEqual([p["id"] for p in old["packs"]], [p["id"] for p in raw["packs"]])
        self.assertTrue(all(p["kind"] == "cars" for p in old["packs"]))
        self.assertIsNotNone(D._modpacks_parse(raw, strict=True))      # it could also be published as it is

    def test_an_add_on_names_its_base_and_the_base_is_in_the_pack(self):
        # final pass: an add-on for a mod car must say "(needs <title>)", and that mod must be in the same pack
        r = D.load_modpacks()
        for p in r["packs"]:
            titles = {m["title"] for m in p["mods"]}
            for m in p["mods"]:
                need = re.search(r"\(needs (.+)\)$", m.get("note", ""))
                if need:
                    self.assertIn(need.group(1), titles, (p["id"], m["id"]))
        notes = {(p["id"], m["id"]): m.get("note", "") for p in r["packs"] for m in p["mods"]}
        for key in (("everyday", 24907), ("oem-plus", 24907), ("oem-plus", 28332), ("oem-plus", 29484),
                    ("oem-plus", 28509), ("euro", 36681)):
            self.assertIn("(needs ", notes[key], key)
        self.assertNotIn(("euro", 28822), notes)            # its base car (CVP) is marked outdated, so it is in no pack

    def test_the_file_holds_no_links_or_files(self):
        raw = _read("dashboard", "modpacks.json")
        self.assertNotRegex(raw.lower(), r"https?://")      # page links are built from the id, never stored
        self.assertFalse(raw.startswith("﻿"))


class Packaging(unittest.TestCase):
    """The file must reach every install: ZIP + self-update (allowlist), Linux/Mac (ES_FILES), Windows
    installer (Copy-EsDashboard copies only .py/.html, so an extra line), Docker (.dockerignore + COPY)."""

    def test_updater_allowlist(self):
        for plat in ("windows", "linux"):
            self.assertTrue(any(p.fullmatch("dashboard/modpacks.json") for p in S.allowlist(plat)), plat)

    def test_linux_es_files(self):
        m = re.search(r"^ES_FILES=\(([^)]*)\)", _read("linux", "install.sh"), re.M)
        self.assertIn("modpacks.json", m.group(1).split())

    def test_windows_installer_copies_it(self):
        ps = _read("windows", "install.ps1")
        self.assertRegex(ps, r"\$packs = Join-Path \$src 'modpacks\.json'")
        self.assertRegex(ps, r"Copy-Item -Force \$packs \(Join-Path \$dst 'modpacks\.json'\)")

    def test_docker(self):
        lines = [x.strip() for x in _read(".dockerignore").splitlines()]
        self.assertIn("!dashboard/modpacks.json", lines)
        df = _read("docker", "Dockerfile").replace("\\\n", " ")
        copy = [x for x in df.splitlines() if x.startswith("COPY ") and "dashboard/dashboard.py" in x]
        self.assertEqual(len(copy), 1)
        self.assertIn("dashboard/modpacks.json", copy[0].split())
        self.assertEqual(copy[0].split()[-1], "/opt/easyserver/dashboard/")
        self.assertIn('"dashboard/modpacks.json"', _read("tests", "docker_smoke.sh"))


def stored_code(ids):
    """A Python port of the website's fallback writer (site/src/packcode.js zlibStored): zlib header 78 01,
    stored deflate blocks, Adler-32. Deterministic, so the code is known exactly."""
    import base64
    import struct
    import zlib
    data = json.dumps({"v": 1, "ids": ids}, separators=(",", ":")).encode()
    out = bytearray(b"\x78\x01")
    for i in range(0, max(len(data), 1), 65535):
        part = data[i:i + 65535]
        n = len(part)
        out += bytes([1 if i + 65535 >= len(data) else 0, n & 255, n >> 8, ~n & 255, (~n >> 8) & 255]) + part
    out += struct.pack(">I", zlib.adler32(data))
    return "ES1-" + base64.urlsafe_b64encode(bytes(out)).decode().rstrip("=")


class ShareCode(unittest.TestCase):
    """decode_modpack_code: the decode part of POST /api/modpack/code, with the vectors of spec 5.4."""

    def test_stored_vectors(self):
        self.assertEqual(stored_code([1]), "ES1-eAEBEQDu_3sidiI6MSwiaWRzIjpbMV19KrIE8Q")
        self.assertEqual(stored_code([12345, 678]), "ES1-eAEBGQDm_3sidiI6MSwiaWRzIjpbMTIzNDUsNjc4XX1V1gaQ")
        self.assertEqual(D.decode_modpack_code("ES1-eAEBEQDu_3sidiI6MSwiaWRzIjpbMV19KrIE8Q"), [1])
        self.assertEqual(D.decode_modpack_code("ES1-eAEBGQDm_3sidiI6MSwiaWRzIjpbMTIzNDUsNjc4XX1V1gaQ"), [12345, 678])

    def test_compression_stream_vectors(self):
        self.assertEqual(D.decode_modpack_code("ES1-eJyrVipTsjLUUcpMKVayijaMrQUAKrIE8Q"), [1])
        self.assertEqual(D.decode_modpack_code("ES1-eJyrVipTsjLUUcpMKVayijY0MjYx1TEzt4itBQBV1gaQ"), [12345, 678])

    def test_sixty_ids(self):
        ids = [20000 + 37 * i for i in range(60)]
        code = stored_code(ids)
        self.assertEqual(len(code), 519)
        self.assertTrue(code.startswith("ES1-eAEBdwGI_nsidiI6MSwiaWRzIjpbMjAwMDAsMjAwMzcs"))
        self.assertTrue(code.endswith("MjIxNDYsMjIxODNdfVBDSt4"))
        self.assertEqual(D.decode_modpack_code(code), ids)
        self.assertEqual(D.decode_modpack_code(" " + code[:100] + "\n" + code[100:]), ids)     # spaces and breaks ignored
        longest = stored_code([9999999 - i for i in range(60)])
        self.assertEqual(len(longest), 679)
        self.assertEqual(len(D.decode_modpack_code(longest)), 60)

    def test_at_most_sixty(self):
        self.assertEqual(D.decode_modpack_code(stored_code(list(range(1, 62)))), list(range(1, 61)))

    def test_bad_codes(self):
        import base64
        import zlib
        bomb = "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'{"ids":[' + b"1," * 2000000 + b'1]}', 9)).decode().rstrip("=")
        for bad in ("", None, "hello", "ES1-", "ES1-!!!", "ES1-" + "A" * 20001, bomb, stored_code([1])[:-14],
                    "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'[1,2]')).decode(),
                    "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'{"ids":5}')).decode()):
            with self.assertRaises(ValueError, msg=repr(bad)[:40]):
                D.decode_modpack_code(bad)
        odd = "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'{"v":1,"ids":[4242,99,"x",-1,0,10000000]}')).decode()
        self.assertEqual(D.decode_modpack_code(odd), [4242, 99])

    def test_deeply_nested_json_is_a_bad_code(self):
        # review: 30000 "[" fit in the 64 KB and made json.loads raise RecursionError (a 500, not a 400)
        import base64
        import zlib
        deep = "ES1-" + base64.urlsafe_b64encode(zlib.compress(b"[" * 30000 + b"]" * 30000, 9)).decode().rstrip("=")
        with self.assertRaises(ValueError):
            D.decode_modpack_code(deep)


class BatchView(unittest.TestCase):
    def test_a_code_batch_shows_the_real_name_of_the_mod_that_runs(self):
        # integration review: a code's items start as "Mod 123"; the Mods page's "Now: ..." line reads the item's
        # title, so the running item takes the name modb_install found on the mod page (spec 2.4)
        t = D.now()
        jobs = {"jr": {"title": "Real Car", "done": 5, "total": 10}, "jw": {"title": "Mod 2"}}
        items = [{"id": 1, "title": "Mod 1", "job": "jr", "state": "running", "error": ""},
                 {"id": 2, "title": "Mod 2", "job": "jw", "state": "waiting", "error": ""},
                 {"id": 3, "title": "Pack title", "job": "jp", "state": "running", "error": ""}]
        jobs["jp"] = {"title": "Other name", "done": 1, "total": 2}
        b = {"id": "b", "server": "main", "kind": "code", "pack": "", "name": "", "t": t, "seen": t, "items": items,
             "enable": [], "cancel": False, "halted": "", "finished": False, "ended": 0, "turned_on": 0,
             "already": 0, "note": ""}
        with mock.patch.dict(D.MODB_JOBS, jobs):
            v = D.modb_batch_view(b)
        self.assertEqual([i["title"] for i in v["items"]], ["Real Car", "Mod 2", "Pack title"])
        self.assertEqual((v["items"][0]["done"], v["items"][0]["total"]), (5, 10))
        self.assertEqual(items[0]["title"], "Mod 1")         # the batch itself is not changed by a view

# ----------------------------------------------------------------------------- lists from the website (1.22)
def webdata(updated=None, rev=None, **kw):
    d = data(updated=updated or day(0), more_packs=[mappack()], **kw)
    if rev is not None:
        d["rev"] = rev
    return d


class WebBase(unittest.TestCase):
    """A temp shipped file, a temp web copy and an App stub with the "Get new mod pack lists" switch."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-packs-web-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bundled = os.path.join(self.dir, "modpacks.json")
        self.web = os.path.join(self.dir, "modpacks-web.json")
        self.saves = []
        self.app = types.SimpleNamespace(settings={"packs_web": True}, state={}, save_state=lambda: self.saves.append(1))
        for p in (mock.patch.object(D, "MODPACKS_FILE", self.bundled), mock.patch.object(D, "MODPACKS_WEB_FILE", self.web),
                  mock.patch.object(D, "APP", self.app)):
            p.start()
            self.addCleanup(p.stop)
        D._MODPACKS_CACHE.clear()
        self.addCleanup(D._MODPACKS_CACHE.clear)
        self.tick = 10 ** 18

    def put(self, path, d):
        raw = d if isinstance(d, bytes) else json.dumps(d).encode("utf-8")
        with open(path, "wb") as f:
            f.write(raw)
        self.tick += 10 ** 9            # a new mtime for every write, whatever the file system's clock
        os.utime(path, ns=(self.tick, self.tick))
        return raw

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()


class WebSelection(WebBase):
    def load(self):
        err = io.StringIO()
        with redirect_stderr(err):
            r = D.load_modpacks()
        self.log = err.getvalue()
        return r

    def test_newer_web_copy_is_used(self):
        self.put(self.bundled, data(updated="2026-12-01"))
        self.put(self.web, webdata("2026-12-01", 1))
        r = self.load()
        self.assertEqual((r["source"], r["updated"], [p["id"] for p in r["packs"]]), ("web", "2026-12-01", ["oem-plus", "tracks"]))

    def test_equal_or_older_web_copy_is_not_used(self):
        self.put(self.bundled, data(updated="2026-12-01", rev=2))
        for upd, rev in (("2026-12-01", 2), ("2026-12-01", 1), ("2026-11-30", 9)):
            self.put(self.web, webdata(upd, rev))
            r = self.load()
            self.assertEqual((r["source"], r["updated"], r["rev"]), ("bundled", "2026-12-01", 2), (upd, rev))

    def test_same_day_higher_rev_wins(self):
        self.put(self.bundled, data(updated="2026-11-20", rev=2))
        self.put(self.web, webdata("2026-11-20", 3))
        self.assertEqual(self.load()["source"], "web")

    def test_switch_off_or_no_app_uses_the_shipped_lists(self):
        self.put(self.bundled, data(updated="2026-11-01"))
        self.put(self.web, webdata(day(0)))
        self.app.settings["packs_web"] = False
        self.assertEqual(self.load()["source"], "bundled")
        with mock.patch.object(D, "APP", None):
            self.assertEqual(self.load()["source"], "bundled")

    def test_broken_shipped_file_falls_back_to_a_good_web_copy(self):
        self.put(self.bundled, b"{not json")
        self.put(self.web, webdata("2026-11-01"))
        r = self.load()
        self.assertEqual((r["source"], r["error"]), ("web", ""))

    def test_both_broken_gives_the_error_sentence(self):
        self.put(self.bundled, b"{not json")
        self.put(self.web, b"[]")
        r = self.load()
        self.assertEqual((r["source"], r["packs"], r["error"]), ("bundled", [], ERR))

    def test_web_copy_is_read_strictly(self):
        self.put(self.bundled, data(updated="2026-11-01"))
        bad = webdata(day(0))
        bad["packs"].append(pack("x", "X", mods=[]))         # one left-out entry: the whole web copy is refused
        self.put(self.web, bad)
        r = self.load()
        self.assertEqual(r["source"], "bundled")
        self.assertEqual(self.log, "")                      # the "left out" line is for the shipped file only
        self.put(self.web, webdata(day(3)))                 # more than 2 days ahead
        self.assertEqual(self.load()["source"], "bundled")
        self.put(self.web, webdata(day(2)))
        self.assertEqual(self.load()["source"], "web")

    def test_alternating_reads_parse_each_file_once(self):
        self.put(self.bundled, data(updated="2026-11-01"))
        self.put(self.web, webdata(day(0)))
        real = D._modpacks_parse
        with mock.patch.object(D, "_modpacks_parse", side_effect=real) as m:
            for _ in range(4):
                self.assertEqual(self.load()["source"], "web")
                D.load_modpacks(self.web)          # the same file read in the normal mode is a separate entry
        self.assertEqual(m.call_count, 3)

    def test_results_are_copies(self):
        self.put(self.bundled, data(updated="2026-11-01"))
        self.put(self.web, webdata(day(0)))
        self.load()["packs"][0]["mods"][0]["title"] = "changed"
        self.assertEqual(self.load()["packs"][0]["mods"][0]["title"], "Car 13061")


class FakeResp:
    def __init__(self, body=b"", status=200, headers=None, slow=0):
        self.body, self.status, self.headers, self.slow = body, status, dict(headers or {}), slow

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read1(self, n):
        if self.slow:
            time.sleep(self.slow)
            n = min(n, 1)
        out, self.body = self.body[:n], self.body[n:]
        return out


class WebFetch(WebBase):
    def setUp(self):
        super().setUp()
        self.put(self.bundled, data(updated="2026-11-01"))
        self.reqs = []

    def answer(self, *answers):
        """Each request gets the next answer: a FakeResp, an exception, or a function of the request."""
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
            why = D.modpacks_web_fetch(ws if ws is not None else self.app.state.setdefault("packs_web", {}))
        self.log = err.getvalue()
        return why

    def http_error(self, code, headers=None):
        import email.message
        h = email.message.Message()
        for k, v in (headers or {}).items():
            h[k] = v
        return D.urllib.error.HTTPError(D.MODPACKS_WEB_URL, code, "x", h, io.BytesIO(b""))

    def body(self, *a, **kw):
        return FakeResp(json.dumps(webdata(*a, **kw)).encode("utf-8"))

    def test_newer_list_is_saved_as_sent(self):
        raw = json.dumps(webdata(day(0), 4), indent=1).encode("utf-8")
        self.answer(FakeResp(raw, headers={"ETag": '"abc"\x01', "Last-Modified": "Sat, 05 Dec 2026 10:00:00 GMT"}))
        self.assertEqual(self.fetch(), "new")
        self.assertEqual(self.read(self.web), raw)
        self.assertFalse(os.path.exists(self.web + ".tmp"))
        ws = self.app.state["packs_web"]
        self.assertEqual((ws["etag"], ws["lm"]), ('"abc"', "Sat, 05 Dec 2026 10:00:00 GMT"))
        self.assertEqual(self.log, "")
        self.assertEqual(D.load_modpacks()["source"], "web")

    def test_request_carries_nothing_but_the_user_agent(self):
        self.answer(self.http_error(304), self.http_error(304))
        ws = {"etag": '"abc"', "lm": "Sat, 05 Dec 2026 10:00:00 GMT"}
        self.assertEqual(self.fetch(ws), "same")
        req = self.reqs[0]
        self.assertEqual(req.full_url, D.SITE_URL + "modpacks-v1.json")
        self.assertEqual(D.urllib.parse.urlsplit(req.full_url).query, "")
        self.assertEqual(req.get_method(), "GET")
        self.assertIsNone(req.data)
        # no copy on disk: no If-None-Match / If-Modified-Since (a 304 would leave no copy at all)
        self.assertEqual(dict(req.header_items()), {"User-agent": "BeamMP-EasyServer/" + D.EASY_VERSION})
        self.put(self.web, webdata(day(0)))
        self.assertEqual(self.fetch(ws), "same")
        self.assertEqual(dict(self.reqs[1].header_items()),
                         {"User-agent": "BeamMP-EasyServer/" + D.EASY_VERSION, "If-none-match": '"abc"',
                          "If-modified-since": "Sat, 05 Dec 2026 10:00:00 GMT"})

    def test_odd_characters_in_the_saved_validators_never_break_the_request(self):
        # (review) a hand-edited state.json: a header value that isn't Latin-1 made every request fail "offline"
        self.put(self.web, webdata(day(0)))
        self.answer(self.http_error(304))
        ws = {"etag": '"aő‮"\r\nX-Evil: 1', "lm": "Saté, 05 Dec 2026"}
        self.assertEqual(self.fetch(ws), "same")
        h = dict(self.reqs[0].header_items())
        self.assertEqual((h["If-none-match"], h["If-modified-since"]), ('"a"X-Evil: 1', "Sat, 05 Dec 2026"))
        self.assertEqual(self.log, "")

    def test_errors_keep_what_is_there(self):
        saved = self.put(self.web, webdata("2026-11-20"))
        big = json.dumps(webdata(day(0))).encode() + b" " * (300 * 1024)
        dropped = webdata(day(0))
        dropped["more_packs"].append(mappack("big", "Big", mods=[mod(5, mb=4001)]))
        cases = [(self.http_error(404), "http_404"), (self.http_error(500), "http_500"),
                 (D.urllib.error.URLError("no route"), "offline"), (TimeoutError("timed out"), "offline"),
                 (ConnectionResetError(), "offline"), (FakeResp(big), "bad"), (FakeResp(b"{nope"), "bad"),
                 (FakeResp(b"\xff\xfe\xff"), "bad"), (FakeResp(b"[" * 100000 + b"]" * 100000), "bad"),
                 (FakeResp(json.dumps(dropped).encode()), "bad"),
                 (self.body(day(3)), "bad"),
                 (FakeResp(json.dumps(dict(webdata(day(0)), updated=None)).encode()), "bad"),
                 (FakeResp(json.dumps(dict(webdata(day(0)), version=2)).encode()), "bad"),
                 (FakeResp(b"", status=204), "http_204"),
                 (self.http_error(301, {"Location": "https://example.invalid/x"}), "moved"),
                 (self.http_error(302), "moved"), (self.http_error(307), "moved"), (self.http_error(308), "moved")]
        self.answer(*[c[0] for c in cases])
        for _, want in cases:
            self.assertEqual(self.fetch(), want)
            self.assertEqual(self.log, "mod pack lists: the website's copy was not used (%s)\n" % want)
            self.assertEqual(self.read(self.web), saved, want)
            self.assertFalse(os.path.exists(self.web + ".tmp"), want)
        self.assertNotIn("etag", self.app.state["packs_web"])

    def test_older_than_the_shipped_lists_is_not_saved(self):
        self.put(self.bundled, data(updated="2026-11-01", rev=5))
        self.answer(self.body("2026-11-01", 5), self.body("2026-10-20", 9))
        self.assertEqual((self.fetch(), self.fetch()), ("older", "older"))
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(self.log, "")

    def test_a_stale_copy_never_replaces_a_newer_saved_one(self):
        saved = self.put(self.web, webdata("2026-11-08", 2))
        self.answer(self.body("2026-11-05"), self.body("2026-11-08", 2))     # newer than shipped, not than saved
        self.assertEqual((self.fetch(), self.fetch()), ("older", "older"))
        self.assertEqual(self.read(self.web), saved)

    def test_switch_turned_off_during_the_request_writes_nothing(self):
        def late(req):
            self.app.settings["packs_web"] = False
            D.packs_web_switched(False)
            return self.body(day(0))
        self.answer(late)
        self.fetch()
        self.assertFalse(os.path.exists(self.web))
        self.assertFalse(os.path.exists(self.web + ".tmp"))
        self.assertNotIn("etag", self.app.state["packs_web"])

    def test_a_write_that_fails_leaves_no_file(self):
        self.answer(self.body(day(0)))
        with mock.patch.object(D.os, "replace", side_effect=PermissionError(13, "read-only")):
            self.assertEqual(self.fetch(), "nowrite")
        self.assertEqual(self.log, "mod pack lists: the website's copy was not used (nowrite)\n")
        self.assertEqual(os.listdir(self.dir), ["modpacks.json"])
        self.assertEqual(D.load_modpacks()["source"], "bundled")

    def test_a_slow_answer_is_cut_off(self):
        self.answer(FakeResp(json.dumps(webdata(day(0))).encode(), slow=0.02))
        with mock.patch.object(D, "MODPACKS_WEB_DEADLINE", 0.1):
            self.assertEqual(self.fetch(), "offline")
        self.assertFalse(os.path.exists(self.web))

    def test_switch_off_deletes_the_copy_and_forgets_the_plan(self):
        self.put(self.web, webdata(day(0)))
        self.app.state["packs_web"] = {"etag": "x", "lm": "y", "next": 5, "t": 4, "why": "new"}
        D.packs_web_switched(False)
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(self.app.state["packs_web"], {"t": 4, "why": "new"})
        self.app.state["packs_web"]["next"] = 9
        D.packs_web_switched(True)
        self.assertEqual(self.app.state["packs_web"], {"t": 4, "why": "new"})


class WebRedirect(WebBase):
    """The real opener on two local servers: a redirect is not followed, so the second one gets no request."""

    def test_redirect_is_not_followed(self):
        import http.server
        import threading
        hits = {"a": [], "b": []}

        def handler(name, code, loc=None):
            class H(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    hits[name].append(self.path)
                    self.send_response(code)
                    if loc:
                        self.send_header("Location", loc)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def log_message(self, *a):
                    pass
            return H
        b = http.server.HTTPServer(("127.0.0.1", 0), handler("b", 200))
        a = http.server.HTTPServer(("127.0.0.1", 0), handler("a", 302, "http://127.0.0.1:%d/modpacks-v1.json" % b.server_port))
        for s in (a, b):
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
        with mock.patch.object(D, "MODPACKS_WEB_URL", "http://127.0.0.1:%d/modpacks-v1.json" % a.server_port), \
                mock.patch.dict(os.environ, {"no_proxy": "*", "NO_PROXY": "*"}), redirect_stderr(io.StringIO()):
            why = D.modpacks_web_fetch({})
        self.assertEqual(why, "moved")
        self.assertEqual((hits["a"], hits["b"]), (["/modpacks-v1.json"], []))
        self.assertFalse(os.path.exists(self.web))

    def test_the_opener_keeps_the_default_certificate_checks(self):
        # no custom SSL context: the default HTTPSHandler (and so the same certificate checks as urlopen) stays
        hs = [h for h in D._MODPACKS_WEB_OPENER.handlers if isinstance(h, D.urllib.request.HTTPSHandler)]
        self.assertEqual(len(hs), 1)
        ctx = getattr(hs[0], "_context", None)
        if ctx is not None:             # (newer Pythons make the default context when the handler is made)
            import ssl
            self.assertEqual((ctx.verify_mode, ctx.check_hostname), (ssl.CERT_REQUIRED, True))
        self.assertTrue(any(isinstance(h, D._PacksNoRedirect) for h in D._MODPACKS_WEB_OPENER.handlers))


class WebTick(WebBase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.result = "offline"
        self.app.packs_web_seen = True          # (not the first look after a start; see the test for that)

        def fetch(ws):
            self.calls.append(dict(ws))
            return self.result
        p = mock.patch.object(D, "modpacks_web_fetch", fetch)
        p.start()
        self.addCleanup(p.stop)

    def run_tick(self):
        D.App.packs_web_tick(self.app)
        th = D._MODPACKS_WEB["thread"]
        if th is not None:
            th.join(5)
            D._MODPACKS_WEB["thread"] = None
        return self.app.state.get("packs_web")

    def test_switch_off_means_no_request(self):
        self.app.settings["packs_web"] = False
        self.app.state["packs_web"] = {"next": 0}
        self.run_tick()
        self.assertEqual((self.calls, self.app.state["packs_web"], self.saves), ([], {"next": 0}, []))

    def test_first_run_plans_a_request_10_to_120_minutes_ahead(self):
        t = D.now()
        ws = self.run_tick()
        self.assertEqual(self.calls, [])
        self.assertTrue(t + 600 <= ws["next"] <= t + 7200 + 5, ws)
        self.assertEqual(self.saves, [1])
        self.run_tick()                         # not due yet: nothing, not even a save
        self.assertEqual((self.calls, self.saves), ([], [1]))

    def test_due_one_request_and_the_next_one_a_day_later_even_when_it_failed(self):
        t = D.now()
        self.app.state["packs_web"] = {"next": t - 1}
        ws = self.run_tick()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(t + 24 * 3600 <= ws["next"] <= t + 25 * 3600 + 5, ws)
        self.assertEqual(ws["why"], "offline")
        self.assertNotIn("ok", ws)
        self.assertTrue(t <= ws["t"] <= t + 5)
        self.run_tick()
        self.assertEqual(len(self.calls), 1)
        self.result = "same"
        ws["next"] = D.now() - 1
        ws = self.run_tick()
        self.assertEqual((len(self.calls), ws["why"]), (2, "same"))
        self.assertIn("ok", ws)

    def test_a_restart_with_a_saved_plan_that_is_due_waits_10_to_120_minutes(self):
        # (review) the plan is kept in state.json: after a few days off, the first tick asked at once
        del self.app.packs_web_seen
        t = D.now()
        self.app.state["packs_web"] = {"next": t - 3 * 86400}
        ws = self.run_tick()
        self.assertEqual(self.calls, [])
        self.assertTrue(t + 600 <= ws["next"] <= t + 7200 + 5, ws)
        ws["next"] = D.now() - 1                # later ticks of the same start keep the plan
        self.run_tick()
        self.assertEqual(len(self.calls), 1)
        # a plan that is still far enough ahead is kept on the first look
        app = types.SimpleNamespace(settings={"packs_web": True}, state={"packs_web": {"next": t + 3600}},
                                    save_state=lambda: None)
        D.App.packs_web_tick(app)
        self.assertEqual(app.state["packs_web"], {"next": t + 3600})

    def test_a_request_still_running_is_not_started_twice(self):
        self.app.state["packs_web"] = {"next": D.now() - 1}
        self.assertTrue(D._MODPACKS_WEB["run"].acquire(blocking=False))
        try:
            self.run_tick()
        finally:
            D._MODPACKS_WEB["run"].release()
        self.assertEqual(self.calls, [])

    def test_clock_far_behind_resets_the_plan(self):
        t = D.now()
        self.app.state["packs_web"] = {"next": t + 5 * 86400}
        ws = self.run_tick()
        self.assertTrue(t + 600 <= ws["next"] <= t + 7200 + 5, ws)
        self.assertEqual(self.calls, [])
        for junk in ("soon", True, None, [1]):
            self.app.state["packs_web"] = {"next": junk}
            self.assertTrue(t + 600 <= self.run_tick()["next"] <= t + 7200 + 5, junk)
        self.app.state["packs_web"] = "junk"
        self.assertTrue(t + 600 <= self.run_tick()["next"] <= t + 7200 + 5)

    def test_monitor_lists_the_tick_and_skips_it_during_a_self_update(self):
        import inspect
        src = inspect.getsource(D.App.monitor)
        self.assertIn('("mod pack lists", self.packs_web_tick)', src)
        self.assertIn('if name == "mod pack lists" and self.easy_auto()["pending"]:', src)

    def test_switch_is_on_by_default_and_cleaned_as_a_boolean(self):
        self.assertIs(D.DEFAULT_SETTINGS["packs_web"], True)
        self.assertEqual(D.clean_settings({"packs_web": 0}), {"packs_web": False})


if __name__ == "__main__":
    unittest.main()
