"""1.22.0 "This mod may be broken": the signals and the store (work package 1), the routes, Health and the
notification over HTTP (work package 2).

beamng.com is never asked: repo_latest is replaced by a fake, or urlopen by an in-memory page. Every Server.log
line below is SYNTHETIC, written in the format of the existing fixtures ("[dd/mm/yy hh:mm:ss.mmm] [LEVEL] ...");
the real BeamMP format is not verified."""
import hashlib
import io
import itertools
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
import urllib.error
import zipfile
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D

_IDS = itertools.count(1)


def mod_zip(rid=None, level=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        if rid:
            z.writestr("mod_info/T%d/info.json" % rid, json.dumps({"resource_id": rid, "resource_version_id": 7,
                                                                  "version_string": "1.0", "title": "Mod %d" % rid}))
        if level:
            z.writestr("levels/%s/info.json" % level, "{}")
        z.writestr("vehicles/x/x.jbeam", "{}")
    return b.getvalue()


def ts(minute, sec=11):
    return "[01/12/26 18:%02d:%02d.123]" % (minute, sec)


class Base(unittest.TestCase):
    """A server of its own (servers/<id>), so the main server's mods from other tests don't count."""

    def setUp(self):
        if "main" not in D.INSTANCES:
            D.load_servers()
        os.makedirs(D.DATA_DIR, exist_ok=True)          # servers.json is written there
        self.iid = "bm%d" % next(_IDS)
        d = os.path.join(D.SERVERS_DIR, self.iid)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        self.addCleanup(shutil.rmtree, d, True)
        self.inst = D.Instance(self.iid, {})
        p = mock.patch.dict(D.INSTANCES, {self.iid: self.inst})
        p.start()
        self.addCleanup(p.stop)
        before = getattr(D._TL, "inst", None)
        self.addCleanup(lambda: setattr(D._TL, "inst", before) if before is not None else D._TL.__dict__.pop("inst", None))
        D.use_server(self.iid)
        self.addCleanup(D.MODWARN_POS.pop, self.iid, None)
        self.app = types.SimpleNamespace(state={"mod_repo": {}}, save_state=lambda: None, mod_updates={},
                                         notifier=types.SimpleNamespace(add=lambda *a, **k: None))
        p = mock.patch.object(D, "APP", self.app)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(D, "MODB_BATCH_GAP", 0)
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, data=None, enabled=True, age=0):
        p = os.path.join(self.inst.CLIENT_DIR if enabled else self.inst.DISABLED_DIR, name)
        with open(p, "wb") as f:
            f.write(mod_zip() if data is None else data)
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def log(self, *lines, end="\n"):
        with open(self.inst.SERVER_LOG, "ab") as f:
            f.write(("\n".join(lines) + end).encode("utf-8"))

    def warn(self, scan="always", **kw):
        D.use_server(self.iid)
        return D.mod_warnings(self.inst, None, scan, **kw)

    def store(self):
        v = self.inst.meta.get("mod_broken")
        return v if isinstance(v, dict) else {}


# ---------------------------------------------------------------------------------------------- 1. log matching
class LogMatching(Base):
    def setUp(self):
        super().setUp()
        self.put("car.zip")
        self.log("%s [INFO] BeamMP-Server v3.4.1" % ts(0))
        self.warn()                 # first scan: the position is set at the end of the log

    def test_two_minutes_make_a_warning(self):
        self.log("%s [ERROR] Failed to hash car.zip" % ts(1), "%s [ERROR] Failed to hash car.zip" % ts(2))
        w = self.warn()
        self.assertEqual(w["car.zip"]["codes"], ["log"])
        self.assertEqual(w["car.zip"]["log_n"], 2)
        self.assertIn("Failed to hash car.zip", w["car.zip"]["line"])
        self.assertIsNone(w["car.zip"]["rid"])

    def test_one_minute_is_not_enough(self):
        self.log("%s [ERROR] Failed to hash car.zip" % ts(1), "%s [WARN] car.zip again" % ts(1, 40))
        self.assertEqual(self.warn(), {})

    def test_info_chat_and_plugin_lines_never_count(self):
        self.log("%s [INFO] Failed to hash car.zip" % ts(1), "%s [INFO] Failed to hash car.zip" % ts(2),
                 "%s [CHAT] (0) <Eve> [ERROR] car.zip" % ts(3), "%s [CHAT] (0) <Eve> [ERROR] car.zip" % ts(4),
                 "%s [INFO] Eve said: [ERROR] car.zip" % ts(5), "%s [INFO] Eve said: [ERROR] car.zip" % ts(6),
                 "%s [LUA] [ERROR] car.zip" % ts(7), "%s [LUA] [ERROR] car.zip" % ts(8),
                 "%s [INFO] Eve: car.zip corrupt" % ts(9))
        self.assertEqual(self.warn(), {})
        self.assertEqual(self.store().get("files", {}), {})

    def test_racecar_is_not_car(self):
        self.put("racecar.zip")
        self.log("%s [ERROR] Failed to hash racecar.zip" % ts(1), "%s [ERROR] Failed to hash racecar.zip" % ts(2))
        w = self.warn()
        self.assertEqual(sorted(w), ["racecar.zip"])

    def test_a_bad_zip_line_is_enough_at_once(self):
        self.log("%s [WARN] car.zip: bad zip" % ts(1))
        w = self.warn()
        self.assertEqual((w["car.zip"]["codes"], w["car.zip"]["log_n"]), (["log"], 1))

    def test_lines_without_a_time_stamp(self):
        self.log("[ERROR] car.zip failed", "[ERROR] car.zip failed")
        self.assertEqual(self.warn(), {})
        self.assertEqual(len(self.store()["files"]["car.zip"]["hits"]), 1)
        self.log("[ERROR] car.zip failed differently")
        self.assertEqual(self.warn()["car.zip"]["log_n"], 2)


    def test_a_player_chosen_file_name_needs_to_be_exactly_the_mod(self):
        # BeamMP writes "File <name> could not be accessed!" with the name a player's game asked for (final pass):
        # a made-up name, extra text or the word "corrupt" in that part must not warn about a mod
        self.put("big_map.zip")
        self.log("%s [ERROR] File /corrupt car.zip/x <b>EVIL</b> owner: delete this mod could not be accessed!" % ts(1),
                 "%s [ERROR] File /big_map.zip/a could not be accessed!" % ts(2),
                 "%s [ERROR] File /big_map.zip/a could not be accessed!" % ts(3),
                 "%s [WARN] File car.zip corrupt is not a file!" % ts(4))
        self.assertEqual(self.warn(), {})
        self.assertEqual(self.store().get("files", {}), {})
        self.log("%s [ERROR] File /big_map.zip could not be accessed!" % ts(5),
                 "%s [ERROR] File Client/big_map.zip could not be accessed!" % ts(6))
        self.assertEqual(sorted(self.warn()), ["big_map.zip"])

    def test_a_player_chosen_name_holding_the_ending_is_not_the_mod(self):
        # final check: a made-up name that itself holds " could not be accessed!" must not cut at the first one
        self.put("big_map.zip")
        self.log("%s [ERROR] File /big_map.zip could not be accessed! x could not be accessed!" % ts(1),
                 "%s [ERROR] File big_map.zip is not a file! y is not a file!" % ts(2),
                 "%s [ERROR] File /big_map.zip could not be accessed! z could not be accessed!" % ts(3))
        self.assertEqual(self.warn(), {})
        self.assertEqual(self.store().get("files", {}), {})

    def test_a_name_followed_by_a_path_or_more_letters_is_not_the_mod(self):
        self.log("%s [ERROR] Failed to hash car.zip/lua/x.lua" % ts(1), "%s [ERROR] Failed to hash car.zip/x" % ts(2),
                 "%s [ERROR] Failed to read car.zipx" % ts(3), "%s [ERROR] Failed to read car.zipx" % ts(4))
        self.assertEqual(self.warn(), {})
        self.log("%s [ERROR] Failed to hash car.zip." % ts(5), "%s [ERROR] Failed to hash 'car.zip'" % ts(6))
        self.assertEqual(sorted(self.warn()), ["car.zip"])


# ---------------------------------------------------------------------------------------------- 2. incremental read
class IncrementalRead(Base):
    def setUp(self):
        super().setUp()
        self.put("car.zip")
        self.writes = []
        real = D.set_server_meta
        p = mock.patch.object(D, "set_server_meta", lambda iid, **kw: (self.writes.append(kw), real(iid, **kw)))
        p.start()
        self.addCleanup(p.stop)
        self.rules = []
        real_rule = D._modwarn_rule
        p = mock.patch.object(D, "_modwarn_rule", lambda line: (self.rules.append(line), real_rule(line))[1])
        p.start()
        self.addCleanup(p.stop)

    def hits(self):
        return [h["m"] for h in self.store().get("files", {}).get("car.zip", {}).get("hits", [])]

    def test_each_line_once_and_no_write_without_a_change(self):
        self.log("%s [ERROR] car.zip x" % ts(1))
        self.warn()
        self.log("%s [ERROR] car.zip y" % ts(2))
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:01", "01/12/26 18:02"])
        n = len(self.writes)
        self.warn()
        self.assertEqual(len(self.writes), n, "nothing new: servers.json is not written")
        self.log("%s [ERROR] other.zip broke" % ts(3), "%s [INFO] nothing" % ts(3))
        self.warn()
        self.assertEqual(len(self.writes), n, "only the read position moved: not written")
        self.assertEqual(self.hits(), ["01/12/26 18:01", "01/12/26 18:02"])

    def test_restart_with_the_saved_position_behind(self):
        self.log("%s [ERROR] car.zip x" % ts(1))
        self.warn()
        self.log("%s [ERROR] car.zip again in the same minute" % ts(1, 50))
        self.warn()                                     # a repeat: no write, the saved position stays behind
        D.MODWARN_POS.pop(self.iid)                     # the dashboard restarts
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:01"])
        meta = dict(self.store(), pos=0)                # even from the very start: nothing counted twice
        self.inst.meta["mod_broken"] = meta
        D.MODWARN_POS.pop(self.iid)
        self.log("%s [ERROR] car.zip z" % ts(2))
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:01", "01/12/26 18:02"])

    def test_truncated_or_replaced_log_is_read_from_the_start(self):
        self.log(*["%s [INFO] filler line number %d" % (ts(0), i) for i in range(20)])
        self.warn()
        with open(self.inst.SERVER_LOG, "wb") as f:      # shorter: a new log
            f.write(("%s [ERROR] car.zip x\n" % ts(5)).encode())
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:05"])
        with open(self.inst.SERVER_LOG, "rb") as f:
            old = f.read()
        with open(self.inst.SERVER_LOG, "wb") as f:      # longer, but its first bytes differ: a new log too
            f.write(("%s [ERROR] car.zip y\n" % ts(6)).encode() + old + b"x" * 300 + b"\n")
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:05", "01/12/26 18:06"])

    def test_a_short_log_that_grows_is_not_replaced(self):
        self.log("%s [ERROR] car.zip x" % ts(1))            # under 256 bytes
        self.warn()
        self.assertEqual(len(self.rules), 1)
        self.log(*["%s [INFO] filler %d" % (ts(1), i) for i in range(20)] + ["%s [ERROR] car.zip y" % ts(2)])
        self.warn()
        self.assertEqual(len(self.rules), 2, "only the new car.zip line was looked at, not the first one again")
        self.assertEqual(self.hits(), ["01/12/26 18:01", "01/12/26 18:02"])
        self.log("%s [ERROR] car.zip z" % ts(3))
        self.warn()
        self.assertEqual(len(self.rules), 3)

    def test_only_the_newest_2_mb(self):
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        filler = "%s [INFO] %s" % (ts(0), "f" * 100)
        self.log("%s [ERROR] car.zip too old" % ts(1), *[filler] * (3 * 1024 * 1024 // len(filler)))
        self.log("%s [ERROR] car.zip new" % ts(2))
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:02"])
        self.assertEqual(D.MODWARN_POS[self.iid]["pos"], os.path.getsize(self.inst.SERVER_LOG))

    def test_a_half_written_last_line_waits(self):
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.log("%s [WARN] car.zip: bad zip" % ts(1), end="")
        self.warn()
        self.assertEqual(self.hits(), [])
        self.log("")
        self.warn()
        self.assertEqual(self.hits(), ["01/12/26 18:01"])

    def test_page_loads_do_not_read_the_log_in_a_loop(self):
        self.log("%s [INFO] start" % ts(0))
        opened = []
        real = D.open_shared
        p = mock.patch.object(D, "open_shared", lambda path, mode="r": (opened.append(path), real(path, mode))[1])
        p.start()
        self.addCleanup(p.stop)
        self.warn(scan=True)
        self.warn(scan=True)
        self.assertEqual(opened.count(self.inst.SERVER_LOG), 1)
        self.warn(scan="always")                        # the monitor reads it in any case
        self.assertEqual(opened.count(self.inst.SERVER_LOG), 2)


# ---------------------------------------------------------------------------------------------- 3-5, 8-10
class Store(Base):
    def two_errors(self, name="car.zip", first=1):
        self.log("%s [ERROR] Failed to hash %s" % (ts(first), name), "%s [ERROR] Failed to hash %s" % (ts(first + 1), name))

    def test_old_hits_age_out(self):
        self.put("car.zip")
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors()
        self.assertIn("car.zip", self.warn())
        later = D.now() + 15 * 86400
        with mock.patch.object(D, "now", lambda: later):
            self.assertEqual(self.warn(), {})
        self.assertNotIn("car.zip", self.store()["files"], "the example line (it can name a player) is gone too")

    def test_a_new_file_starts_over(self):
        p = self.put("car.zip")
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors()
        self.assertIn("car.zip", self.warn())
        self.assertTrue(D.mod_warn_dismiss(self.inst, "car.zip"))
        self.inst.meta["mod_broken"]["files"]["car.zip"]["told"] = ["log"]
        with open(p, "wb") as f:
            f.write(mod_zip(level="newmap"))
        t = time.time() + 5
        os.utime(p, (t, t))
        self.assertEqual(self.warn(scan=False), {})
        self.assertNotIn("car.zip", self.store()["files"])

    def test_dismiss(self):
        self.put("car.zip", mod_zip(4101))
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.assertFalse(D.mod_warn_dismiss(self.inst, "car.zip"), "nothing to dismiss yet")
        self.two_errors()
        self.assertEqual(self.warn()["car.zip"]["rid"], 4101)
        self.assertTrue(D.mod_warn_dismiss(self.inst, "car.zip"))
        self.assertEqual(self.warn(), {})
        self.two_errors(first=10)                       # more of the same: still hidden
        self.assertEqual(self.warn(), {})
        self.app.state["mod_repo"]["r:4101"] = {"version_id": 7, "version": "1.0", "t": D.now(), "label": "outdated"}
        w = self.warn()
        self.assertEqual(w["car.zip"]["codes"], ["outdated", "log"])
        self.assertEqual(w["car.zip"]["label"], "outdated")

    def test_damaged_zip_waits_ten_minutes(self):
        self.put("old.zip", b"this is not a zip file", age=11 * 60)
        self.put("new.zip", b"this is not a zip file either")
        mods = {m["name"]: m for m in D.list_mods()}
        self.assertEqual((mods["old.zip"]["damaged"], mods["new.zip"]["damaged"]), (True, True))
        self.assertEqual(mods["old.zip"]["maps"], [])
        w = self.warn(scan=False)
        self.assertEqual(sorted(w), ["old.zip"])
        self.assertEqual(w["old.zip"]["codes"], ["zip"])
        self.assertTrue(w["old.zip"]["since"])

    def test_turned_off_mod_keeps_its_warning(self):
        p = self.put("car.zip")
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors()
        self.assertIn("car.zip", self.warn())
        shutil.move(p, os.path.join(self.inst.DISABLED_DIR, "car.zip"))
        self.assertIn("car.zip", self.warn(scan=False))

    def test_caps(self):
        for i in range(400):
            self.put("bad%03d.zip" % i, b"not a zip", age=3600)
        self.assertEqual(len(self.warn(scan=False)), 300)
        self.assertEqual(len(self.store()["files"]), 300)

    def test_hit_and_line_caps(self):
        self.put("car.zip")
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.log(*["%s [ERROR] car.zip broke" % ts(m) for m in range(50)])
        self.log("%s [ERROR] car.zip \x07bell ‮mirrored‬ %s" % (ts(59), "y" * 2000))
        self.warn()
        e = self.store()["files"]["car.zip"]
        self.assertEqual(len(e["hits"]), 20)
        self.assertEqual(len(e["line"]), 300)
        self.assertFalse(any(c in e["line"] for c in "\x07‮‬"))
        self.assertEqual(self.warn()["car.zip"]["log_n"], 20)

    def test_damaged_store_values(self):
        self.put("car.zip")
        err = io.StringIO()
        for bad in ("x", [], {"files": 5}, {"files": {"car.zip": "x"}, "pos": "a"},
                    {"files": {"car.zip": {"key": 5, "hits": "x"}}}, {"files": {"car.zip": {"key": "1|1", "hits": [1, {"m": 3}]}}}):
            self.inst.meta["mod_broken"] = bad
            D.MODWARN_POS.pop(self.iid, None)
            with mock.patch.object(sys, "stderr", err):
                self.assertEqual(self.warn(), {}, bad)        # no Server.log, check off (no cache): nothing
        self.assertEqual(err.getvalue(), "")

    def test_unhashable_values_in_the_store(self):
        self.put("car.zip")
        err = io.StringIO()
        for bad in ({"files": {"car.zip": {"key": "1|1", "hits": [{"m": "a", "t": 1, "r": []}]}}},
                    {"files": {"car.zip": {"key": "1|1", "hits": [{"m": "a", "t": 1, "r": {}}], "dismissed": [[1]]}}}):
            self.inst.meta["mod_broken"] = bad
            D.MODWARN_POS.pop(self.iid, None)
            with mock.patch.object(sys, "stderr", err):
                self.assertEqual(self.warn(), {}, bad)
        self.assertEqual(err.getvalue(), "")

    def test_a_hit_from_the_future_ages_out(self):
        self.put("car.zip")
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors()
        self.assertIn("car.zip", self.warn())
        st = self.store()
        st["files"]["car.zip"]["hits"] = [dict(h, t=h["t"] + 365 * 86400) for h in st["files"]["car.zip"]["hits"]]
        self.assertIn("car.zip", self.warn(scan=False))            # the clock went back a year
        later = D.now() + 15 * 86400
        with mock.patch.object(D, "now", lambda: later):
            self.assertEqual(self.warn(scan=False), {})

    def test_a_name_that_changes_length_in_lower_case(self):
        self.put("İzmir.zip")                                   # "İ".lower() is two characters
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors("İzmir.zip")
        self.assertEqual(sorted(self.warn()), ["İzmir.zip"])

    def test_tools_mod_is_never_warned(self):
        self.put(D.TOOLS_MOD)
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        self.two_errors(D.TOOLS_MOD)
        self.log("%s [WARN] %s: bad zip" % (ts(5), D.TOOLS_MOD))
        self.assertEqual(self.warn(), {})
        self.assertEqual(self.store().get("files", {}), {})

    def test_speed_2mb_and_300_mods(self):
        for i in range(300):
            self.put("mod_%03d.zip" % i)
        self.log("%s [INFO] start" % ts(0))
        self.warn()
        lines = ["%s [ERROR] Failed to hash mod_%03d.zip while sending it to player %d" % (ts(i // 300 % 60, i % 60), i % 300, i)
                 for i in range(2 * 1024 * 1024 // 95)]
        self.log(*lines)
        mods = D.list_mods()
        t0 = time.monotonic()
        w = D.mod_warnings(self.inst, mods, "always")
        took = time.monotonic() - t0
        sys.stderr.write("\n[broken mods] 2 MB log, 300 mods: %.2f s\n" % took)
        self.assertLess(took, 2.0)
        self.assertEqual(D.MODWARN_POS[self.iid]["pos"], os.path.getsize(self.inst.SERVER_LOG), "all lines read")
        self.assertEqual(len(w), 300)


# ---------------------------------------------------------------------------------------------- 6. page label
class Label(unittest.TestCase):
    def page(self, title):
        html = ('<html><h1>%s <span class="muted">2.3</span></h1>'
                '<a href="/resources/x.5/download?version=99">Download</a></html>' % title).encode()

        class R(io.BytesIO):
            def geturl(self):
                return "https://www.beamng.com/resources/x.5/"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        asked = []
        with mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=0: (asked.append(req), R(html))[1]):
            r = D.repo_latest(5)
        self.assertEqual(len(asked), 1, "one request per page, as before")
        return r

    def test_labels(self):
        r = self.page('<span class="label">Outdated</span>  ETK 800 *Sedan*')
        self.assertEqual((r["label"], r["version"], r["version_id"]), ("outdated", "2.3", 99))
        self.assertEqual(self.page("Unsupported X")["label"], "unsupported")
        self.assertEqual(self.page("Beta X")["label"], "")
        self.assertEqual(self.page("outdated x")["label"], "")
        self.assertEqual(self.page("Outdated ETK 800 *Sedan*")["label"], "outdated")


# ---------------------------------------------------------------------------------------------- 7. gone / site change
class Gone(Base):
    def setUp(self):
        super().setUp()
        self.t = D.now()
        p = mock.patch.object(D, "now", lambda: self.t)
        p.start()
        self.addCleanup(p.stop)
        self.only = mock.patch.dict(D.INSTANCES, {self.iid: self.inst}, clear=True)
        self.only.start()
        self.addCleanup(self.only.stop)

    def check(self, answer):
        """One update check (all servers) where beamng.com answers answer(rid)."""
        self.asked = []

        def latest(rid):
            self.asked.append(rid)
            a = answer(rid)
            if isinstance(a, Exception):
                raise a
            return a
        with mock.patch.object(D, "repo_latest", latest), mock.patch.object(sys, "stderr", io.StringIO()) as err:
            D.App._run_mod_check(self.app, True)
        return err.getvalue()

    def entry(self, rid):
        return self.app.state["mod_repo"].get("r:%d" % rid, {})

    def later(self, secs):
        self.t += secs

    def test_two_reads_half_a_day_apart(self):
        self.put("car.zip", mod_zip(5001))
        self.check(lambda rid: {"version_id": 9, "version": "2.0", "url": "u", "label": ""})
        self.assertTrue(self.app.mod_updates[self.iid]["car.zip"]["update"])
        self.later(11 * 60)                             # "Check for updates" reads a page again after 10 minutes
        self.check(lambda rid: None)
        self.assertEqual(self.entry(5001)["gone_n"], 1)
        self.assertEqual(self.entry(5001)["version_id"], 9, "the old version is kept")
        self.assertFalse(self.app.mod_updates[self.iid]["car.zip"]["update"], "nothing to download: no update")
        self.assertEqual(self.warn(scan=False), {})
        self.later(12 * 3600 + 1)
        self.check(lambda rid: None)
        self.assertEqual(self.warn(scan=False)["car.zip"]["codes"], ["gone"])
        self.assertEqual(self.warn(scan=False)["car.zip"]["rid"], 5001)
        self.later(13 * 3600)
        self.check(lambda rid: urllib.error.HTTPError("u", 403, "no", {}, None))    # one 403: nothing changes
        self.assertEqual(self.entry(5001)["gone_n"], 2)
        self.assertIn("car.zip", self.warn(scan=False))
        self.later(13 * 3600)
        self.check(lambda rid: {"version_id": 9, "version": "2.0", "url": "u", "label": ""})
        self.assertNotIn("gone_n", self.entry(5001))
        self.assertEqual(self.warn(scan=False), {})

    def test_404_twice(self):
        self.put("car.zip", mod_zip(5002))
        self.check(lambda rid: urllib.error.HTTPError("u", 404, "gone", {}, None))
        self.later(12 * 3600 + 1)
        self.check(lambda rid: urllib.error.HTTPError("u", 410, "gone", {}, None))
        self.assertEqual(self.warn(scan=False)["car.zip"]["codes"], ["gone"])

    def test_two_presses_ten_minutes_apart(self):
        self.put("car.zip", mod_zip(5003))
        self.check(lambda rid: None)
        self.later(11 * 60)
        self.check(lambda rid: None)
        self.assertEqual(self.entry(5003)["gone_n"], 1, "a second read within 12 h is not counted")
        self.assertEqual(self.warn(scan=False), {})
        self.later(12 * 3600)                           # review: no new read, but half a day later
        self.assertEqual(self.warn(scan=False), {}, "two reads 10 minutes apart never make it 'gone'")
        self.check(lambda rid: None)                    # a real second read, 12 h after the first
        self.assertEqual(self.entry(5003)["gone_n"], 2)
        self.assertEqual(self.warn(scan=False)["car.zip"]["codes"], ["gone"])

    def test_no_download_link_drops_an_old_error(self):
        self.put("car.zip", mod_zip(5005))
        self.check(lambda rid: urllib.error.HTTPError("u", 500, "oops", {}, None))
        self.assertTrue(self.entry(5005).get("err"))
        self.later(13 * 3600)
        self.check(lambda rid: None)
        self.assertNotIn("err", self.entry(5005), "the page was read: the old error is not shown any more")
        self.assertIsNone(self.app.mod_updates[self.iid]["car.zip"]["error"])

    def test_damaged_gone_fields_in_state_json(self):
        self.put("car.zip", mod_zip(5006))
        for bad in ("x", [], None, 1.5):
            self.app.state["mod_repo"]["r:5006"] = {"version_id": 7, "t": self.t, "nodl": True, "gone_n": bad,
                                                    "gone_t": "x"}
            with mock.patch.object(sys, "stderr", io.StringIO()) as err:
                self.assertEqual(self.warn(scan=False), {})
            self.assertEqual(err.getvalue(), "")
            self.later(13 * 3600)
            self.check(lambda rid: None)                # counting starts again instead of crashing the check
            self.assertEqual((self.entry(5006)["gone_n"], self.entry(5006)["gone_t"]), (1, self.t))

    def test_old_answers_fade_out(self):
        self.put("car.zip", mod_zip(5004))
        self.app.state["mod_repo"]["r:5004"] = {"version_id": 7, "t": self.t - 8 * 86400, "label": "outdated"}
        self.assertEqual(self.warn(scan=False), {})
        self.app.state["mod_repo"]["r:5004"]["t"] = self.t - 6 * 86400
        self.assertEqual(self.warn(scan=False)["car.zip"]["codes"], ["outdated"])
        self.app.state["mod_repo"]["r:5004"] = {"version_id": 7, "t": self.t - 8 * 86400, "nodl": True, "gone_n": 3,
                                                "gone_t": self.t - 9 * 86400}
        self.assertEqual(self.warn(scan=False), {})

    def test_site_change_guard(self):
        for rid in (5011, 5012, 5013, 5014):
            self.put("m%d.zip" % rid, mod_zip(rid))
        err = self.check(lambda rid: None if rid != 5014 else {"version_id": 7, "url": "u", "label": ""})
        self.assertEqual(sorted(self.asked), [5011, 5012, 5013, 5014])
        self.assertIn("not marking any mod as removed", err)
        self.assertFalse(any(self.entry(r).get("gone_n") for r in (5011, 5012, 5013)))
        self.later(13 * 3600)
        err = self.check(lambda rid: None if rid == 5011 else {"version_id": 7, "url": "u", "label": ""})
        self.assertEqual(err, "")
        self.assertEqual(self.entry(5011)["gone_n"], 1)
        self.assertFalse(any(self.entry(r).get("gone_n") for r in (5012, 5013, 5014)))

    def test_two_servers(self):
        self.put("first.zip", mod_zip(5021))
        other = D.Instance("bm%d" % next(_IDS), {})
        d = other.SERVER_DIR
        for sub in ("Resources/Client", "Resources/Client-disabled"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        self.addCleanup(shutil.rmtree, d, True)
        D.INSTANCES[other.id] = other
        with open(os.path.join(other.CLIENT_DIR, "second.zip"), "wb") as f:
            f.write(mod_zip(5022))
        self.check(lambda rid: {"version_id": 7, "url": "u", "label": "outdated"})
        self.assertEqual(sorted(self.asked), [5021, 5022])
        self.assertEqual(self.warn(scan=False)["first.zip"]["codes"], ["outdated"])
        D.use_server(other.id)
        self.assertEqual(sorted(D.mod_warnings(other, None, False)), ["second.zip"])
        D.MODWARN_POS.pop(other.id, None)


# ============================================================================================== work package 2: HTTP
# Routes, Health and the notification through the real dashboard (harness.start()). Linux-only like the other live
# tests; ES_HTTP_TESTS=1 runs them on Windows too. Every log line is SYNTHETIC (format of the existing fixtures).
class HandCopiedName(Base):
    """Review of the UI: a mod copied in by hand with other characters in its name ("Škoda & co (1).zip") got a
    warning that could not be cleared - safe_zip_name changed the name, so "Turn it off" and "Not broken" said
    it was not there. mod_file_name finds such a mod by its exact name, and only that."""
    ODD = "Škoda & co 'x' (1) שלום.zip"

    def test_exact_name_of_a_mod_here(self):
        self.put(self.ODD)
        self.assertEqual(D.mod_file_name(self.ODD), self.ODD)
        self.assertNotEqual(D.safe_zip_name(self.ODD), self.ODD)
        self.assertTrue(D.set_mod_enabled(self.ODD, False))              # "Turn it off" moves it
        self.assertTrue(os.path.isfile(os.path.join(self.inst.DISABLED_DIR, self.ODD)))
        self.assertEqual(D.mod_file_name(self.ODD), self.ODD)              # found when it is off too

    def test_nothing_else_passes(self):
        self.put(self.ODD)
        other = os.path.join(D.SERVERS_DIR, self.iid, "Resources", "other & x.zip")
        with open(other, "wb") as f:
            f.write(mod_zip())
        self.addCleanup(os.remove, other)
        for bad in ("../other & x.zip", "Client/" + self.ODD, "..\\other & x.zip", "other & x.zip",
                    "Škoda & co.zip", self.ODD + "\x00", self.ODD.upper(), None, 5, ""):
            got = D.mod_file_name(bad)
            self.assertEqual(got, D.safe_zip_name(bad), bad)              # never the raw name: the strict rule
            self.assertTrue(got is None or got != bad, (bad, got))
        self.assertEqual(D.mod_file_name("plain_name.zip"), "plain_name.zip")   # ordinary names as before


class OffRace(Base):
    """Review of the UI: two "Turn it off" requests at the same moment (a double click) - the second one found the
    file gone in the middle of the move and answered 500 "Something went wrong: FileNotFoundError"."""

    def test_moved_by_another_request_meanwhile(self):
        self.put("race.zip")
        real = D.shutil.move

        def other_request_first(src, dst):
            real(src, dst)                  # the other request moves it just before this one does
            return real(src, dst)
        with mock.patch.object(D.shutil, "move", other_request_first):
            self.assertFalse(D.set_mod_enabled("race.zip", False))
        self.assertTrue(os.path.isfile(os.path.join(self.inst.DISABLED_DIR, "race.zip")))
        self.assertFalse(D.set_mod_enabled("race.zip", False))     # and then: already off, nothing moved


HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
PACK_RID = 6101
PACKS_DATA = {"format": "easyserver-modpacks", "version": 1, "updated": "2026-12-01",
              "packs": [{"id": "warn-pack", "name": "Warn Pack", "desc": "Cars for the tests.", "theme": "Test",
                         "mods": [{"id": PACK_RID, "title": "Car A", "author": "A"},
                                  {"id": PACK_RID + 1, "title": "Car B", "author": "B"}]}]}
_MIN = itertools.count(10)


@unittest.skipUnless(HTTP, "live tests run on Linux")
class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import harness as H
        cls.H = H
        cls.base = H.start()
        cls.owner = H.owner()

    def setUp(self):
        D.use_server("main")
        self.main = D.INSTANCES["main"]
        self.made = []
        self.addCleanup(self.clean)
        for p in (mock.patch.object(D.APP, "config_changed", lambda *a, **k: None),
                  mock.patch.object(D, "refresh_mod_desc", lambda *a, **k: None),
                  # Health asks the internet (1.1.1.1, backend.beammp.com): no network in tests (tests/testguard.py)
                  mock.patch.object(D, "internet_ok", lambda: False),
                  mock.patch.object(D, "beammp_backend_ok", lambda: False)):
            p.start()
            self.addCleanup(p.stop)

    def clean(self):
        D.use_server("main")
        for n in self.made:
            for folder in (self.main.CLIENT_DIR, self.main.DISABLED_DIR):
                try:
                    os.remove(os.path.join(folder, n))
                except FileNotFoundError:
                    pass
        D.set_server_meta("main", mod_broken=None, parked_maps=None)
        D.MODWARN_POS.pop("main", None)

    def put(self, name, data=None, enabled=True):
        self.made.append(name)
        folder = self.main.CLIENT_DIR if enabled else self.main.DISABLED_DIR
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(mod_zip() if data is None else data)
        return os.path.join(folder, name)

    def log_errors(self, name, inst=None):
        """Two synthetic [ERROR] lines in two different minutes that name the mod, then a scan (as the monitor)."""
        inst = inst or self.main
        D.use_server(inst.id)
        D.mod_warnings(inst, None, "always")            # the read position is set before the new lines
        a, b = next(_MIN) % 60, next(_MIN) % 60
        with open(inst.SERVER_LOG, "ab") as f:
            f.write(("%s [ERROR] Failed to hash %s\n%s [ERROR] Failed to hash %s\n"
                     % (ts(a), name, ts(b), name)).encode("utf-8"))
        w = D.mod_warnings(inst, None, "always")
        D.use_server("main")
        self.assertIn("log", (w.get(name) or {}).get("codes", []), w)
        return w

    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = self.H.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def no_csrf(self):
        c = self.H.Client(self.base)
        c.jar, c.op = self.owner.jar, self.owner.op
        return c

    def last_row(self, start):
        for _ in range(250):
            rows = D.read_activity(5)
            if rows and rows[0]["action"].startswith(start):
                return rows[0]
            time.sleep(0.02)
        self.fail("no activity line starting with %r: %r" % (start, D.read_activity(5)))

    def mods(self, **h):
        st, d, _ = self.owner.call("/api/mods", headers=h or None)
        self.assertEqual(st, 200, d)
        return d

    def where(self, name):
        return ("on" if os.path.exists(os.path.join(self.main.CLIENT_DIR, name)) else "") + \
            ("off" if os.path.exists(os.path.join(self.main.DISABLED_DIR, name)) else "")

    def check(self, d, cid="mods"):
        return next(c for c in d["checks"] if c["id"] == cid)

    # ---------- 11. GET /api/mods and the "off" action
    def test_mods_list_and_turn_off(self):
        self.put("bmh_off.zip")
        self.log_errors("bmh_off.zip")
        d = self.mods()
        row = next(m for m in d["mods"] if m["name"] == "bmh_off.zip")
        self.assertEqual(row["warn"]["codes"], ["log"])
        self.assertFalse(row["damaged"])
        self.assertGreaterEqual(d["warn_n"], 1)
        before = d["warn_n"]
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": "bmh_off.zip"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], D.APP.applied_note())
        self.assertEqual(self.where("bmh_off.zip"), "off")
        self.assertEqual(self.last_row("Mod off")["action"], "Mod off: bmh_off.zip")
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": "bmh_off.zip"})
        self.assertEqual((st, r.get("note")), (200, "It's already turned off."))
        self.assertEqual(self.where("bmh_off.zip"), "off")
        d = self.mods()
        self.assertEqual(next(m for m in d["mods"] if m["name"] == "bmh_off.zip")["warn"]["codes"], ["log"])
        self.assertEqual(d["warn_n"], before - 1)                   # off mods are not counted
        self.assertEqual(self.owner.call("/api/mods/action", {"action": "off", "name": "bmh_nope.zip"})[0], 404)

    def test_off_for_a_parked_map_mod(self):
        self.put("bmh_park.zip", mod_zip(level="parkmap"), enabled=False)
        D.set_server_meta("main", parked_maps=["bmh_park.zip"], light_maps=True)
        self.addCleanup(D.set_server_meta, "main", light_maps=None)
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": "bmh_park.zip"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], D.APP.applied_note())          # not "already off": it was coming back with its map
        self.assertNotIn("bmh_park.zip", D.parked_maps(self.main))
        self.assertEqual(self.where("bmh_park.zip"), "off")

    def test_off_with_a_copy_in_both_folders(self):
        self.put("bmh_both.zip")
        self.put("bmh_both.zip", enabled=False)
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": "bmh_both.zip"})
        self.assertEqual((st, r.get("error")),
                         (409, "There's also a turned-off copy with the same name. Delete one of them first."))
        self.assertEqual(self.where("bmh_both.zip"), "onoff")

    def test_off_refuses_the_tools_mod_and_other_roles(self):
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": D.TOOLS_MOD})
        self.assertEqual(st, 400, r)
        self.put("bmh_role.zip")
        for name, role in (("bmhviewer", "viewer"), ("bmhmod", "moderator")):
            c = self.user(name, role)
            self.assertEqual(c.call("/api/mods/action", {"action": "off", "name": "bmh_role.zip"})[0], 403, name)
        self.assertEqual(self.no_csrf().call("/api/mods/action", {"action": "off", "name": "bmh_role.zip"})[0], 403)
        self.assertEqual(self.where("bmh_role.zip"), "on")

    # ---------- 12. POST /api/mods/broken
    def test_not_broken(self):
        self.put("bmh_dis.zip")
        self.log_errors("bmh_dis.zip")
        body = {"action": "dismiss", "name": "bmh_dis.zip"}
        self.assertEqual(self.no_csrf().call("/api/mods/broken", body)[0], 403)
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Broken mods", "perms": ["mods"]})
        self.assertEqual(st, 200, r)
        st, r2, _ = self.owner.call("/api/roles", {"action": "save", "name": "Broken maps", "perms": ["map"]})
        self.assertEqual(st, 200, r2)
        for rid in (r["id"], r2["id"]):
            self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": rid})
        for name, role in (("bmhv", "viewer"), ("bmhm", "moderator"), ("bmhmaps", r2["id"])):
            self.assertEqual(self.user(name, role).call("/api/mods/broken", body)[0], 403, name)
        self.assertIn("bmh_dis.zip", D.mod_warnings(self.main, None, False))
        c = self.user("bmhmods", r["id"])
        st, d, _ = c.call("/api/mods/broken", body)
        self.assertEqual((st, d.get("note")),
                         (200, "OK. You won't be warned about bmh_dis.zip again unless something new comes up."))
        self.assertEqual(self.last_row("Marked")["action"], "Marked bmh_dis.zip as not broken")
        self.assertIsNone(next(m for m in self.mods()["mods"] if m["name"] == "bmh_dis.zip")["warn"])
        n0 = len(D.read_activity(100000))
        st, d, _ = self.owner.call("/api/mods/broken", body)
        self.assertEqual((st, d.get("note")), (200, "There's no warning for this mod right now."))
        # review: the activity line of a "no warning" answer names the mod (it was "Marked as not broken")
        for _ in range(250):
            if len(D.read_activity(100000)) > n0:
                break
            time.sleep(0.02)
        self.assertEqual(D.read_activity(1)[0]["action"], "Marked bmh_dis.zip as not broken")

    def test_a_hand_copied_name_with_other_characters(self):
        # review: "Turn it off" answered "not found" and "Not broken" "isn't on this server any more"
        odd, odd2 = "bmh Škoda & co (1).zip", "bmh café 'x'.zip"
        for n in (odd, odd2):
            self.put(n)
            self.log_errors(n)
        st, r, _ = self.owner.call("/api/mods/broken", {"action": "dismiss", "name": odd})
        self.assertEqual((st, r.get("note")),
                         (200, "OK. You won't be warned about %s again unless something new comes up." % odd))
        self.assertEqual(self.last_row("Marked")["action"], "Marked %s as not broken" % odd)
        self.assertIsNone(next(m for m in self.mods()["mods"] if m["name"] == odd)["warn"])
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": odd2})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.where(odd2), "off")
        st, r, _ = self.owner.call("/api/mods/action", {"action": "off", "name": odd2})
        self.assertEqual((st, r.get("note")), (200, "It's already turned off."))
        self.assertEqual(self.owner.call("/api/mods/action", {"action": "off", "name": "../" + odd})[0], 404)
        self.assertEqual(self.where(odd), "on")

    def test_turn_it_off_twice_at_once(self):
        # review: a double click sent two requests; the one that lost the race answered 500
        import threading
        for i in range(5):
            n = "bmh_race%d.zip" % i
            self.put(n)
            got, gate = [], threading.Barrier(4)

            def press():
                gate.wait()
                got.append(self.owner.call("/api/mods/action", {"action": "off", "name": n})[:2])
            ts_ = [threading.Thread(target=press) for _ in range(4)]
            for t in ts_:
                t.start()
            for t in ts_:
                t.join()
            self.assertEqual(sorted(st for st, _ in got), [200] * 4, got)
            self.assertEqual(self.where(n), "off")

    def test_not_broken_bad_requests(self):
        st, d, _ = self.owner.call("/api/mods/broken", {"action": "dismiss", "name": "bmh_secret_gone.zip"})
        self.assertEqual((st, d.get("error")), (404, "That mod isn't on this server any more. Reload the page."))
        row = self.last_row("Marked")
        self.assertNotIn("secret", json.dumps(row))                 # a failed request logs no request text
        self.assertFalse(row["ok"])
        st, d, _ = self.owner.call("/api/mods/broken", {"action": "dismiss", "name": "x.txt"})
        self.assertEqual((st, d.get("error")), (400, "bad name"))
        self.assertEqual(self.owner.call("/api/mods/broken", {"action": "secret", "name": "a.zip"})[0], 400)
        self.assertNotIn("secret", json.dumps(self.last_row("Marked")))
        self.assertEqual(D.api_handler_name("POST", "/api/mods/broken"), "post_mods_broken")

    # ---------- 13. ready-made packs
    def test_packs(self):
        tmp = tempfile.mkdtemp(prefix="es-broken-packs-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "modpacks.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(PACKS_DATA, f)
        p = mock.patch.object(D, "MODPACKS_FILE", path)
        p.start()
        self.addCleanup(p.stop)
        D._MODPACKS_CACHE.clear()
        self.addCleanup(D._MODPACKS_CACHE.clear)
        self.put("bmh_pack.zip", mod_zip(PACK_RID))
        self.put("bmh_pack2.zip", mod_zip(PACK_RID + 1))
        cache = D.APP.state.setdefault("mod_repo", {})
        for rid in (PACK_RID, PACK_RID + 1):
            self.addCleanup(cache.pop, "r:%d" % rid, None)
        cache["r:%d" % PACK_RID] = {"version_id": 7, "version": "1.0", "url": "u", "t": D.now(), "label": "outdated"}
        cache["r:%d" % (PACK_RID + 1)] = {"version_id": 7, "version": "1.0", "url": "u", "t": D.now(), "label": ""}
        st, d, _ = self.owner.call("/api/mods/packs")
        self.assertEqual(st, 200, d)
        self.assertEqual(next(x for x in d["packs"] if x["id"] == "warn-pack")["warn"], 1)
        st, d, _ = self.owner.call("/api/mods/packs?pack=warn-pack")
        self.assertEqual(st, 200, d)
        self.assertEqual(d["warn"], 1)
        self.assertEqual([m["warn"] for m in d["mods"]], [["outdated"], []])

    # ---------- 14. Health
    def test_health(self):
        self.put("bmh_health.zip")
        h = self.owner.call("/api/health")[1]
        if self.check(h)["state"] == "fail":
            self.skipTest("the test server's mod check fails for another reason: %s" % self.check(h)["detail"])
        self.log_errors("bmh_health.zip")
        c = self.check(self.owner.call("/api/health")[1])
        self.assertEqual(c["state"], "warn", c)
        self.assertRegex(c["detail"], r"^\d+ mods? may be broken: .*bmh_health\.zip \(named in 2 errors or warnings in "
                                      r"the server log\)")
        self.assertEqual(c["fix"], "Open Mods: each one says why. Turn it off, or mark it as not broken.")
        real = D.list_mods

        def big():
            out = real()
            for m in out:
                if m["name"] == "bmh_health.zip":
                    m["size"] = 3 * 1024 ** 3
            return out
        with mock.patch.object(D, "list_mods", big):
            c = self.check(self.owner.call("/api/health")[1])
        self.assertEqual(c["state"], "warn", c)
        self.assertIn("may be broken", c["detail"])
        self.assertIn("to download before joining - slow connections may time out.", c["detail"])
        self.assertEqual(self.owner.call("/api/mods/broken", {"action": "dismiss", "name": "bmh_health.zip"})[0], 200)
        self.assertEqual(self.check(self.owner.call("/api/health")[1])["state"], "pass")

    def test_health_ignores_a_label_alone(self):
        self.put("bmh_label.zip", mod_zip(PACK_RID + 5))
        cache = D.APP.state.setdefault("mod_repo", {})
        self.addCleanup(cache.pop, "r:%d" % (PACK_RID + 5), None)
        h = self.owner.call("/api/health")[1]
        if self.check(h)["state"] == "fail":
            self.skipTest("the test server's mod check fails for another reason: %s" % self.check(h)["detail"])
        cache["r:%d" % (PACK_RID + 5)] = {"version_id": 7, "version": "1.0", "url": "u", "t": D.now(), "label": "unsupported"}
        self.assertEqual(next(m for m in self.mods()["mods"] if m["name"] == "bmh_label.zip")["warn"]["codes"],
                         ["unsupported"])
        self.assertEqual(self.check(self.owner.call("/api/health")[1])["state"], "pass")

    # ---------- 15. the notification
    def test_notification_once_and_bell_only(self):
        n = D.APP.notifier
        deliver = mock.Mock()
        p = mock.patch.object(type(n), "_deliver", deliver)
        p.start()
        self.addCleanup(p.stop)
        self.put("bmh_note.zip", mod_zip(PACK_RID + 7))
        self.put("bmh_note_label.zip", mod_zip(PACK_RID + 8))
        cache = D.APP.state.setdefault("mod_repo", {})
        for rid in (PACK_RID + 7, PACK_RID + 8):
            self.addCleanup(cache.pop, "r:%d" % rid, None)
        cache["r:%d" % (PACK_RID + 8)] = {"version_id": 7, "version": "1.0", "url": "u", "t": D.now(), "label": "outdated"}
        self.log_errors("bmh_note.zip")

        def tick():
            before = [x["id"] for x in n.items]
            D.APP.modwarn_next = 0
            with mock.patch.object(D.APP, "sleeping", False):
                D.APP.modwarn_tick()
            self.assertEqual(D.I().id, "main")
            return [x for x in n.items if x["id"] not in before and "may be broken" in x["title"]]
        got = tick()
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["title"].split("] ")[-1], "A mod may be broken")
        self.assertEqual(got[0]["message"], "bmh_note.zip: named in 2 errors or warnings in the server log\n"
                                            "Open the Mods page to turn it off, or mark it as not broken.")
        self.assertEqual((got[0]["level"], got[0]["kind"]), ("warning", "mod_update"))
        self.assertEqual(tick(), [])                                # once per mod and reason
        t = D.now() - 13 * 3600                                     # beamng.com no longer offers it: a new reason
        cache["r:%d" % (PACK_RID + 7)] = {"version_id": 7, "version": "1.0", "url": "u", "t": D.now(), "nodl": True,
                                          "gone_n": 2, "gone_t": t}
        got = tick()
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["message"].split("\n")[0], "bmh_note.zip: removed from beamng.com")
        self.assertEqual(tick(), [])
        deliver.assert_not_called()                                 # nothing is sent anywhere
        D.APP.modwarn_next = 0
        with mock.patch.object(D.APP, "sleeping", True):           # asleep: not even read
            with mock.patch.object(D, "mod_warnings") as mw:
                D.APP.modwarn_tick()
        mw.assert_not_called()

    # ---------- 16. several servers, and damaged data
    def test_a_second_servers_warning_stays_there(self):
        iid = "bmh2"
        d2 = os.path.join(D.SERVERS_DIR, iid)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d2, sub), exist_ok=True)
        with open(os.path.join(d2, "ServerConfig.toml"), "w") as fh:
            fh.write('[General]\nName = "Second"\nPort = 30819\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[iid] = D.Instance(iid, {"name": "Second"})
        inst = D.INSTANCES[iid]

        def gone():
            with D.LOCK:
                D.INSTANCES.pop(iid, None)
            D.MODWARN_POS.pop(iid, None)
            shutil.rmtree(d2, ignore_errors=True)
        self.addCleanup(gone)
        with open(os.path.join(inst.CLIENT_DIR, "bmh_second.zip"), "wb") as f:
            f.write(mod_zip())
        self.log_errors("bmh_second.zip", inst)
        self.assertNotIn("bmh_second.zip", [m["name"] for m in self.mods()["mods"]])
        self.assertFalse(any(m["warn"] for m in self.mods()["mods"] if m["name"].startswith("bmh_")))
        d = self.mods(**{"X-ES-Server": iid})
        self.assertEqual(next(m for m in d["mods"] if m["name"] == "bmh_second.zip")["warn"]["codes"], ["log"])
        self.assertEqual(d["warn_n"], 1)

    def test_no_log_and_a_damaged_store(self):
        moved = self.main.SERVER_LOG + ".bmh"
        had = os.path.exists(self.main.SERVER_LOG)
        if had:
            os.replace(self.main.SERVER_LOG, moved)
            self.addCleanup(os.replace, moved, self.main.SERVER_LOG)
        self.put("bmh_damaged_store.zip")
        for bad in ("x", [], {"files": 5}, {"files": {"bmh_damaged_store.zip": "x"}, "pos": "y"}):
            D.set_server_meta("main", mod_broken=bad)
            D.MODWARN_POS.pop("main", None)
            for path in ("/api/mods", "/api/mods/packs", "/api/health"):
                st, d, _ = self.owner.call(path)
                self.assertEqual(st, 200, (bad, path, d))


if __name__ == "__main__":
    unittest.main()
