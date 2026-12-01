"""Ready-made mod packs (1.21.0): the data file dashboard/modpacks.json, its loader and how the file
reaches every install (release ZIPs, self-update, installers, Docker). Plain function tests: Windows and Linux."""
import io
import json
import os
import re
import shutil
import tempfile
import time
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
                                       "mods": [{"id": 13061, "title": "Car 13061", "author": "Someone",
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


class ShippedFile(unittest.TestCase):
    def test_the_shipped_file_is_clean(self):
        err = io.StringIO()
        with redirect_stderr(err):
            r = D.load_modpacks()
        self.assertEqual(D.MODPACKS_FILE, os.path.join(ROOT, "dashboard", "modpacks.json"))
        self.assertEqual((r["error"], r["dropped"]), ("", 0))
        self.assertEqual(err.getvalue(), "")
        self.assertRegex(r["updated"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(len(r["packs"]), 10)        # the website, README and changelog say "ten"
        with open(D.MODPACKS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(len(raw["packs"]), len(r["packs"]))       # nothing was left out
        for p, rp in zip(r["packs"], raw["packs"]):
            self.assertTrue(1 <= len(p["mods"]) <= D.MODPACK_MODS_MAX, p["id"])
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


if __name__ == "__main__":
    unittest.main()
