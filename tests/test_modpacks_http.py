"""Ready-made mod packs (1.21.0) over HTTP: GET /api/mods/packs, POST /api/mods/packs/add, GET /api/mods/packs/batch,
POST /api/mods/packs/cancel, and the batch runner that the share-code route now uses too.

Nothing is downloaded: modb_install is replaced by a fake (as test_plugins.ModpackCode does) that writes a small zip
where the real one would put the mod, and the few tests of the real modb_install fake beamng.com's answers.
Live tests: Linux (R8); ES_HTTP_TESTS=1 runs them on Windows too."""
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import zipfile
from collections import namedtuple
from unittest import mock

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
IDS = [1001, 1002, 1003, 1004, 1005, 1006]
PACK = {"id": "test-pack", "name": "Test Pack", "desc": "Cars for the tests.", "theme": "Test",
        "mods": [dict({"id": i, "title": "Car %d" % i, "author": "Author %d" % i}, **({"mb": i - 900} if i != 1006 else {}))
                 for i in IDS]}      # sizes 101-105 MB; 1006 has none
DATA = {"format": "easyserver-modpacks", "version": 1, "updated": "2026-12-01",
        "packs": [PACK, dict(PACK, id="other-pack", name="Other Pack", mods=PACK["mods"][:2])]}
Usage = namedtuple("Usage", "total used free")


def mod_zip(rid):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mod_info/T%d/info.json" % rid, json.dumps({"resource_id": rid, "resource_version_id": 7}))
        z.writestr("vehicles/car%d/car.jbeam" % rid, "{}")
    return b.getvalue()


def put_mod(rid, folder):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "pk_%d.zip" % rid), "wb") as f:
        f.write(mod_zip(rid))


class FakeInstall:
    """Stands in for modb_install(job, inst_id, rid). plan: rid -> what happens."""

    def __init__(self, plan=None):
        self.plan, self.calls, self.parks, self.release = dict(plan or {}), [], [], threading.Event()
        self.started = threading.Event()

    def __call__(self, job, inst_id, rid):
        D.use_server(inst_id)
        self.calls.append(rid)
        self.parks.append(bool(job.get("park")))
        what = self.plan.get(rid, "ok")
        if what == "block":
            self.started.set()
            for _ in range(500):
                if job.get("stop"):
                    return job.update(stopped=True, ok=False, finished=True, state="Failed", error="Stopped.")
                if self.release.is_set():
                    break
                time.sleep(0.02)
            what = "ok"
        if what == "raise":
            raise Exception("boom")
        if what == "plain":
            return job.update(finished=True)
        if what == "gone":
            return job.update(gone=True, ok=False, finished=True, error="This mod is no longer on beamng.com.")
        if what == "slow":
            return job.update(halt="slow", ok=False, finished=True, error="HTTPError: HTTP Error 429")
        if what == "403":
            return job.update(http403=True, ok=False, finished=True, error="HTTPError: HTTP Error 403")
        if what == "fail":
            return job.update(ok=False, finished=True, error="URLError: timed out")
        if what == "hour":
            D.MODB_HOUR.append(time.time())
        put_mod(rid, D.I().DISABLED_DIR if job.get("park") else D.I().CLIENT_DIR)
        job.update(ok=True, finished=True, name="pk_%d.zip" % rid, title="Real %d" % rid)


@unittest.skipUnless(HTTP, "live tests run on Linux")
class Packs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        cls.dir = tempfile.mkdtemp(prefix="es-packs-http-")
        path = os.path.join(cls.dir, "modpacks.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DATA, f)
        cls.p_file = mock.patch.object(D, "MODPACKS_FILE", path)
        cls.p_file.start()
        D._MODPACKS_CACHE.clear()

    @classmethod
    def tearDownClass(cls):
        cls.p_file.stop()
        D._MODPACKS_CACHE.clear()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        D.use_server("main")
        self.clear()
        self.addCleanup(self.clear)
        for p in (mock.patch.object(D, "MODB_BATCH_GAP", 0), mock.patch.object(D.APP, "config_changed", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.refresh = mock.Mock()
        p = mock.patch.object(D, "refresh_mod_desc", self.refresh)
        p.start()
        self.addCleanup(p.stop)

    def clear(self):
        batches = list(D.MODB_BATCHES.values())
        for b in batches:                           # let a fake that still waits end quickly
            b["cancel"] = True
        end = time.time() + 5                       # a batch a test left running still moves files: let it end first
        while time.time() < end and not all(b.get("finished") for b in batches):
            time.sleep(0.02)
        with D.LOCK:
            D.MODB_BATCHES.clear()
            D.MODB_JOBS.clear()
            D.MODB_HOUR.clear()
        D.use_server("main")
        for folder in (D.I().CLIENT_DIR, D.I().DISABLED_DIR):
            for n in os.listdir(folder):
                if n.startswith("pk_"):
                    try:
                        os.remove(os.path.join(folder, n))
                    except FileNotFoundError:       # moved or removed by a batch that was just ending
                        pass

    def fake(self, plan=None):
        f = FakeInstall(plan)
        p = mock.patch.object(D, "modb_install", f)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(f.release.set)
        return f

    def add(self, ids, pack="test-pack", client=None, **extra):
        return (client or self.owner).call("/api/mods/packs/add", dict({"pack": pack, "ids": ids}, **extra))

    def wait(self, bid, t=15):
        for _ in range(int(t / 0.02)):
            b = D.MODB_BATCHES.get(bid)
            if b and b["finished"]:
                return b
            time.sleep(0.02)
        self.fail("the batch did not finish")

    def last_row(self, start, exact=False):
        """The newest activity line (the dashboard writes it just after it has answered)."""
        for _ in range(250):
            rows = D.read_activity(5)
            if rows and (rows[0]["action"] == start if exact else rows[0]["action"].startswith(start)):
                return rows[0]
            time.sleep(0.02)
        self.fail("no activity line starting with %r: %r" % (start, D.read_activity(5)))

    def where(self, rid):
        n = "pk_%d.zip" % rid
        return "on" if os.path.exists(os.path.join(D.I().CLIENT_DIR, n)) else \
            "off" if os.path.exists(os.path.join(D.I().DISABLED_DIR, n)) else ""

    def states(self, b):
        return [(it["id"], it["state"]) for it in b["items"]]

    # ---------- list and detail
    def test_list(self):
        put_mod(1001, D.I().CLIENT_DIR)
        put_mod(1002, D.I().DISABLED_DIR)
        st, d, _ = self.owner.call("/api/mods/packs")
        self.assertEqual(st, 200, d)
        self.assertEqual([p["id"] for p in d["packs"]], ["test-pack", "other-pack"])
        p = d["packs"][0]
        self.assertEqual((p["name"], p["theme"], p["count"], p["have"]), ("Test Pack", "Test", 6, 2))
        self.assertNotIn("mods", p)
        self.assertEqual((p["mb"], p["mb_all"]), (515, False))      # 1006 has no size: "at least 515 MB"
        self.assertEqual((d["packs"][1]["mb"], d["packs"][1]["mb_all"]), (203, True))
        self.assertEqual((d["updated"], d["error"], d["can_add"], d["max"], d["batch"], d["busy_elsewhere"], d["auto_apply"]),
                         ("2026-12-01", "", True, 60, None, False, not D.IS_WIN))

    def test_detail_with_state(self):
        put_mod(1001, D.I().CLIENT_DIR)
        put_mod(1002, D.I().DISABLED_DIR)
        st, d, _ = self.owner.call("/api/mods/packs?pack=test-pack")
        self.assertEqual(st, 200, d)
        self.assertEqual([(m["id"], m["state"]) for m in d["mods"]][:3], [(1001, "on"), (1002, "off"), (1003, "")])
        self.assertEqual(d["mods"][0]["page"], "https://www.beamng.com/resources/1001/")
        self.assertEqual((d["mods"][0]["title"], d["mods"][0]["author"], d["mods"][0]["note"]), ("Car 1001", "Author 1001", ""))
        self.assertIsInstance(d["free"], int)
        self.assertEqual([m.get("mb") for m in d["mods"]], [101, 102, 103, 104, 105, None])
        self.assertNotIn("mb", d["mods"][5])
        self.assertEqual((d["mb"], d["mb_all"]), (515, False))
        self.assertEqual(self.owner.call("/api/mods/packs?pack=nope")[:2],
                         (404, {"ok": False, "error": "There's no ready-made pack called that. Reload the page."}))

    def test_missing_file_gives_the_error(self):
        with mock.patch.object(D, "MODPACKS_FILE", os.path.join(self.dir, "nothing.json")):
            d = self.owner.call("/api/mods/packs")[1]
        self.assertEqual((d["packs"], d["error"]), ([], D.MODPACKS_ERROR))

    # ---------- refusals
    def test_bad_requests(self):
        f = self.fake()
        self.assertEqual(self.add([1003], pack="nope")[0], 404)
        self.assertEqual(self.add([])[:2], (400, {"ok": False, "error": "Tick at least one mod."}))
        bad = (400, {"ok": False, "error": "Some of those mods aren't in this pack. Reload the page."})
        self.assertEqual(self.add([1003, 99])[:2], bad)
        self.assertEqual(self.add([1003], pack="other-pack")[:2], bad)        # 1003 is only in test-pack
        self.assertEqual(self.add([True])[:2], bad)
        self.assertEqual(self.add(["1003"])[:2], bad)
        self.assertEqual(self.add("1003")[:2], bad)
        self.assertEqual(f.calls, [])
        self.assertEqual(D.MODB_BATCHES, {})

    def test_unknown_pack_logs_no_request_text(self):
        st, _, _ = self.add([1003], pack="nope", name="xyzzy-from-the-request")
        self.assertEqual(st, 404)
        row = self.last_row("Added mods from the ready-made pack", exact=True)    # no name: the pack is unknown
        self.assertNotIn("xyzzy", json.dumps(row))
        self.assertFalse(row["ok"])

    def test_activity_names_the_pack_from_the_file(self):
        self.fake()
        st, d, _ = self.add([1003], name="something else")
        self.assertEqual(st, 200, d)
        self.wait(d["batch"])
        self.assertEqual(self.last_row("Added mods")["action"], "Added mods from the ready-made pack Test Pack")

    def test_no_csrf_is_refused(self):
        c = Client(self.base)
        c.jar, c.op = self.owner.jar, self.owner.op
        self.assertEqual(c.call("/api/mods/packs/add", {"pack": "test-pack", "ids": [1003]})[0], 403)
        self.assertEqual(c.call("/api/mods/packs/cancel", {})[0], 403)

    # ---------- the batch
    def test_order_states_and_one_switch_on_at_the_end(self):
        f = self.fake({1004: "gone"})
        st, d, _ = self.add([1005, 1004, 1003])
        self.assertEqual(st, 200, d)
        self.assertIn("Downloading 3 mods from the BeamNG repository, one after another.", d["note"])
        b = self.wait(d["batch"])
        self.assertEqual(f.calls, [1003, 1004, 1005])                        # the pack's order
        self.assertEqual(f.parks, [True, True, True])
        self.assertEqual(self.states(b), [(1003, "installed"), (1004, "skipped"), (1005, "installed")])
        self.assertEqual(b["items"][1]["error"], "This mod is no longer on beamng.com.")
        self.assertEqual((self.where(1003), self.where(1005)), ("on", "on"))
        self.assertEqual((b["turned_on"], b["halted"], b["cancel"]), (2, "", False))
        self.assertEqual(self.refresh.call_count, 1)
        n = D.APP.notifier.items[0]
        self.assertIn("Mod pack added", n["title"])
        self.assertTrue(n["message"].startswith("Test Pack: 2 added, 0 already there, 1 skipped, 0 didn't work."), n["message"])
        self.assertEqual(n["level"], "success")
        # the page sees it
        v = self.owner.call("/api/mods/packs/batch")[1]["batch"]
        self.assertEqual((v["id"], v["kind"], v["name"], v["finished"], v["left"]), (d["batch"], "pack", "Test Pack", True, 0))
        self.assertEqual(self.owner.call("/api/mods/packs")[1]["batch"]["id"], d["batch"])
        # mods arrive turned off: the fake was asked to park every one (checked above); nothing in Client before the end
        self.assertEqual(n["kind"], "mod_update")

    def test_mods_wait_turned_off_until_the_end(self):
        f = self.fake({1004: "block"})
        st, d, _ = self.add([1003, 1004])
        self.assertTrue(f.started.wait(5))
        self.assertEqual(self.where(1003), "off")                            # parked while the batch runs
        v = self.owner.call("/api/mods/packs/batch")[1]["batch"]
        self.assertEqual([i["state"] for i in v["items"]], ["installed", "running"])
        self.assertFalse(v["finished"])
        f.release.set()
        self.wait(d["batch"])
        self.assertEqual((self.where(1003), self.where(1004)), ("on", "on"))
        self.assertEqual(self.refresh.call_count, 1)

    def test_halt_stops_the_rest(self):
        self.fake({1004: "slow"})
        st, d, _ = self.add([1003, 1004, 1005, 1006])
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "installed"), (1004, "failed"), (1005, "stopped"), (1006, "stopped")])
        self.assertEqual(b["halted"], "slow")
        self.assertEqual(b["items"][2]["error"], "Not started: beamng.com asked us to slow down. Add the rest later.")
        self.assertEqual(self.where(1003), "on")                              # what arrived is turned on after a halt
        self.assertEqual(D.MODB_JOBS[b["items"][3]["job"]]["finished"], True)
        self.assertEqual(D.APP.notifier.items[0]["level"], "warning")

    def test_one_403_goes_on_two_in_a_row_halt(self):
        self.fake({1003: "403", 1005: "403", 1006: "403"})
        st, d, _ = self.add([1003, 1004, 1005, 1006])
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "failed"), (1004, "installed"), (1005, "failed"), (1006, "failed")])
        self.assertEqual(b["halted"], "slow")
        self.clear()
        self.fake({1003: "403", 1004: "403"})
        st, d, _ = self.add([1003, 1004, 1005])
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "failed"), (1004, "failed"), (1005, "stopped")])

    def test_three_failures_in_a_row_halt(self):
        # final pass: timeouts / no answer used to go on through every remaining mod
        self.fake({1003: "fail", 1004: "fail", 1005: "fail"})
        b = self.wait(self.add([1003, 1004, 1005, 1006])[1]["batch"])
        self.assertEqual(self.states(b), [(1003, "failed"), (1004, "failed"), (1005, "failed"), (1006, "stopped")])
        self.assertEqual((b["halted"], b["items"][3]["error"]),
                         ("fails", "Not started: the last 3 mods in a row didn't work. Add the rest later."))
        self.clear()
        f = self.fake({1003: "fail", 1004: "fail", 1005: "gone"})        # a removed mod doesn't count
        b = self.wait(self.add([1003, 1004, 1005, 1006])[1]["batch"])
        self.assertEqual((b["halted"], f.calls), ("", [1003, 1004, 1005, 1006]))

    def test_a_server_deleted_during_the_gap_gets_no_more_mods(self):
        # final pass: the runner only looked at "cancel" after the pause between two mods
        p = mock.patch.object(D, "MODB_BATCH_GAP", 0.6)
        p.start()
        self.addCleanup(p.stop)
        f = self.fake()

        def call(job, inst_id, rid):
            f(job, inst_id, rid)
            if rid == 1003:
                threading.Timer(0.2, D.modb_batch_halt_server, args=("main",)).start()
        p2 = mock.patch.object(D, "modb_install", call)
        p2.start()
        self.addCleanup(p2.stop)
        b = self.wait(self.add([1003, 1004, 1005])[1]["batch"])
        self.assertEqual(f.calls, [1003])
        self.assertEqual((b["halted"], self.states(b)), ("gone", [(1003, "installed"), (1004, "stopped"), (1005, "stopped")]))

    def test_a_server_deleted_as_the_next_mod_starts_stops_that_mod(self):
        # last check: the delete could land between the runner's checks and the item turning "running"; then the
        # job was never told to stop and its mod went into the deleted server's folder. Now it is one locked step.
        f = self.fake({1004: "block"})
        real_use, armed, me = D.use_server, [], []

        def call(job, inst_id, rid):
            me[:] = [threading.current_thread()]
            f(job, inst_id, rid)
            if rid == 1003:
                armed.append(True)

        def use(iid):
            if armed and me and threading.current_thread() is me[0] and len(armed) == 1:
                armed.append(True)
                D.modb_batch_halt_server("main")          # the delete arrives right after the locked step
            return real_use(iid)
        for p in (mock.patch.object(D, "modb_install", call), mock.patch.object(D, "use_server", use)):
            p.start()
            self.addCleanup(p.stop)
        b = self.wait(self.add([1003, 1004, 1005])[1]["batch"])
        self.assertEqual(len(armed), 2)
        self.assertEqual((b["halted"], self.states(b)), ("gone", [(1003, "installed"), (1004, "stopped"), (1005, "stopped")]))
        self.assertEqual(self.where(1004), "")

    def test_a_job_without_a_result_is_failed(self):
        self.fake({1003: "plain"})
        b = self.wait(self.add([1003, 1004])[1]["batch"])
        self.assertEqual(self.states(b), [(1003, "failed"), (1004, "installed")])

    def test_a_runner_that_raises_still_finishes(self):
        self.fake({1004: "raise"})
        b = self.wait(self.add([1003, 1004, 1005])[1]["batch"])
        self.assertTrue(b["finished"])
        self.assertEqual(self.states(b), [(1003, "installed"), (1004, "stopped"), (1005, "stopped")])
        self.assertEqual(self.where(1003), "on")
        for it in b["items"]:
            self.assertTrue(D.MODB_JOBS[it["job"]]["finished"])
        st, d, _ = self.add([1006])                                           # the queue is free again
        self.assertEqual(st, 200)
        self.wait(d["batch"])                                                 # don't leave it running into the next test

    def test_stop(self):
        self.assertEqual(self.owner.call("/api/mods/packs/cancel", {})[:2],
                         (404, {"ok": False, "error": "Nothing is being added right now."}))
        f = self.fake({1004: "block"})
        st, d, _ = self.add([1003, 1004, 1005])
        self.assertTrue(f.started.wait(5))
        st, r, _ = self.owner.call("/api/mods/packs/cancel", {})
        self.assertEqual((st, r), (200, {"ok": True, "note": "Stopping. Mods that are already in stay."}))
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "installed"), (1004, "stopped"), (1005, "stopped")])
        self.assertEqual([it["error"] for it in b["items"]][1:], ["Stopped.", "Not started: you stopped it."])
        self.assertEqual((self.where(1003), self.where(1004)), ("on", ""))
        self.assertEqual(self.last_row("Stopped")["action"], "Stopped adding mods")

    def test_hourly_cap(self):
        with mock.patch.object(D, "MODB_HOUR_MAX", 2):
            f = self.fake({1003: "hour", 1004: "hour"})
            b = self.wait(self.add([1003, 1004, 1005])[1]["batch"])
            self.assertEqual(self.states(b), [(1003, "installed"), (1004, "installed"), (1005, "stopped")])
            self.assertEqual((b["halted"], b["items"][2]["error"]),
                             ("hour", "Not started: this server's limit of 2 downloads an hour was reached."))
            msg = ("That's 2 downloads from beamng.com for this server in the last hour. The limit is 2 an hour for each server, "
                   "to be kind to the site. Try again later.")
            self.assertEqual(self.add([1006])[:2], (429, {"ok": False, "error": msg}))
            self.assertEqual(self.owner.call("/api/modbrowser/install", {"id": 4321})[:2], (429, {"ok": False, "error": msg}))
            self.assertEqual(f.calls, [1003, 1004])

    def test_real_install_counts_against_the_cap(self):
        with mock.patch.object(D, "repo_mod_page", lambda rid: {"title": "X", "version_id": None, "page": "p"}):
            job = {"park": True}
            D.modb_install(job, "main", 1003)
        self.assertEqual(len(D.MODB_HOUR), 1)
        self.assertEqual((job["gone"], job["ok"], job["title"]), (True, False, "X"))

    def test_disk_space(self):
        self.fake()
        spare, guess = D.UPLOAD_SPARE, D.MODPACK_GUESS
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, spare + guess - 1)):
            st, d, _ = self.add([1003, 1004])
        self.assertEqual(st, 507)
        self.assertTrue(d["error"].startswith("Not enough space on this computer: only "), d)
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, spare + guess * 2)):
            st, d, _ = self.add([1003, 1004, 1006])     # 1.22: 1006 has no size, so the smallest is the 50 MB guess
        self.assertEqual(st, 200, d)
        self.assertIn("3 mods may need more. Adding stops by itself if space runs out.", d["note"])
        self.wait(d["batch"])

    def test_a_full_disk_still_turns_on_what_is_here(self):
        self.fake()
        put_mod(1002, D.I().DISABLED_DIR)
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 1)):
            st, d, _ = self.add([1002, 1003])
        self.assertEqual(st, 507)
        self.assertTrue(d["error"].endswith("Turned on 1 mod you already had."), d)
        self.assertEqual(self.where(1002), "on")

    def test_a_copy_that_is_on_wins(self):
        put_mod(1001, D.I().CLIENT_DIR)
        shutil.copy(os.path.join(D.I().CLIENT_DIR, "pk_1001.zip"), os.path.join(D.I().DISABLED_DIR, "pk_1001_old.zip"))
        self.assertEqual(D.repo_mod_states()[1001], {"name": "pk_1001.zip", "on": True})

    def test_turned_off_mods_are_turned_on_without_a_download(self):
        f = self.fake()
        put_mod(1001, D.I().CLIENT_DIR)
        put_mod(1002, D.I().DISABLED_DIR)
        st, d, _ = self.add([1001, 1002])
        self.assertEqual((st, d["batch"]), (200, None))
        self.assertTrue(d["note"].startswith("Turned on 1 mod you already had."), d)
        self.assertEqual(self.where(1002), "on")
        self.assertEqual(self.add([1001, 1002])[1]["note"], "You already have all 2 ticked mods on the server.")
        # with a download: the turned-off one is turned on at the end with the new ones
        D.set_mod_enabled("pk_1002.zip", False)
        self.assertEqual(self.where(1002), "off")
        st, d, _ = self.add([1001, 1002, 1003])
        b = self.wait(d["batch"])
        self.assertEqual(f.calls, [1003])
        self.assertEqual((self.where(1002), self.where(1003), b["turned_on"], b["already"]), ("on", "on", 2, 2))

    def test_one_batch_at_a_time(self):
        f = self.fake({1003: "block"})
        st, d, _ = self.add([1003, 1004])
        self.assertTrue(f.started.wait(5))
        st, r, _ = self.add([1005], pack="test-pack")
        self.assertEqual((st, r["error"]), (409, "Mods are already being added on this server (2 left). Wait for that to finish, or stop it."))
        code = self.owner.call("/api/modpack/code", {"code": "ES1-eJyrVipTsjLUUcpMKVayijaMrQUAKrIE8Q"})   # ids [1]
        self.assertEqual(code[0], 409, code)
        self.assertTrue(self.owner.call("/api/mods/packs")[1]["batch"]["live"])
        self.assertTrue(D.APP.easy_busy())                  # no self-update while mods wait turned off
        st, r, _ = self.owner.call("/api/modbrowser/install", {"id": 1004})     # waiting in the batch
        self.assertEqual((st, r["error"]), (409, "That mod is already waiting to be added from a pack or code"))
        f.release.set()
        self.wait(d["batch"])

    def test_two_adds_at_once_one_wins(self):
        f = self.fake({1003: "block", 1005: "block"})
        other = harness.owner()
        out = []
        ts = [threading.Thread(target=lambda c, i: out.append(self.add([i], client=c)[0]), args=(c, i))
              for c, i in ((self.owner, 1003), (other, 1005))]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        self.assertEqual(sorted(out), [200, 409])
        f.release.set()
        for b in list(D.MODB_BATCHES.values()):
            self.wait(b["id"])

    def test_a_stuck_batch_does_not_block_for_ever(self):
        self.fake()
        t = D.now() - D.MODB_BATCH_STALE - 5
        D.MODB_BATCHES["stuck"] = {"id": "stuck", "server": "main", "kind": "pack", "pack": "", "name": "", "t": t, "seen": t,
                                   "items": [], "enable": [], "cancel": False, "halted": "", "finished": False, "ended": 0,
                                   "turned_on": 0, "already": 0, "note": ""}
        st, d, _ = self.add([1003])
        self.assertEqual(st, 200, d)
        self.wait(d["batch"])

    def test_a_stale_batch_is_told_to_stop_when_a_new_one_starts(self):
        # review: a stale batch whose thread wakes up again must not run next to the new one
        f = self.fake({1003: "block"})
        st, d, _ = self.add([1003, 1004])
        self.assertTrue(f.started.wait(5))
        old = D.MODB_BATCHES[d["batch"]]
        old["seen"] = D.now() - D.MODB_BATCH_STALE - 5
        D.MODB_JOBS[old["items"][0]["job"]]["alive"] = old["seen"]
        st, d2, _ = self.add([1005])
        self.assertEqual(st, 200, d2)
        self.assertTrue(old["cancel"])
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "stopped"), (1004, "stopped")])
        self.wait(d2["batch"])
        self.assertEqual(f.calls, [1003, 1005])

    def test_deleting_the_server_stops_its_batch_at_once(self):
        # review: the delete itself stops the batch (the folder goes away before the server leaves INSTANCES)
        f = self.fake({1003: "block"})
        st, d, _ = self.add([1003, 1004])
        self.assertTrue(f.started.wait(5))
        D.modb_batch_halt_server("other-server")                  # another server's delete: no effect
        self.assertEqual(D.MODB_BATCHES[d["batch"]]["halted"], "")
        D.modb_batch_halt_server("main")
        b = self.wait(d["batch"])
        self.assertEqual((b["halted"], self.states(b)), ("gone", [(1003, "stopped"), (1004, "stopped")]))
        self.assertEqual(b["items"][1]["error"], "Not started: this server was deleted.")
        self.assertEqual(b["turned_on"], 0)
        self.assertEqual(f.calls, [1003])
        import inspect
        self.assertIn("modb_batch_halt_server(iid)", inspect.getsource(D.Handler.post_servers_delete))

    def test_a_code_with_the_same_id_twice_downloads_it_once(self):
        # review: the "already installed" check comes after the download, so repeats meant repeated downloads
        f = self.fake()
        import base64
        import zlib
        code = "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'{"v":1,"ids":[2003,2003,2004,2003]}')).decode().rstrip("=")
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code})
        self.assertEqual(st, 200, r)
        self.assertEqual(len(r["jobs"]), 2)
        self.wait(r["batch"])
        self.assertEqual(f.calls, [2003, 2004])

    def test_single_installs_are_not_blocked_by_queued_batch_mods(self):
        f = self.fake({1003: "block"})
        st, d, _ = self.add([1003, 1004, 1005, 1006])
        self.assertTrue(f.started.wait(5))
        st, r, _ = self.owner.call("/api/modbrowser/install", {"id": 4321})
        self.assertEqual(st, 200, r)
        for _ in range(250):
            if 4321 in f.calls:
                break
            time.sleep(0.02)
        self.assertEqual(f.parks[f.calls.index(4321)], False)                # a single install is not parked
        f.release.set()
        self.wait(d["batch"])

    def test_code_route_runs_as_a_batch(self):
        f = self.fake()
        import base64
        import zlib
        code = "ES1-" + base64.urlsafe_b64encode(zlib.compress(b'{"v":1,"ids":[2002,2001]}')).decode().rstrip("=")
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code})
        self.assertEqual(st, 200, r)
        self.assertEqual(len(r["jobs"]), 2)
        self.assertIn("Downloading 2 mods from the BeamNG repository, one after another (0 you already have).", r["note"])
        b = self.wait(r["batch"])
        self.assertEqual((b["kind"], f.calls, [it["title"] for it in b["items"]]), ("code", [2002, 2001], ["Real 2002", "Real 2001"]))
        self.assertIn("Mods from a code added", D.APP.notifier.items[0]["title"])
        self.assertTrue(D.APP.notifier.items[0]["message"].startswith("Mod pack code: 2 added, 0 already there"))
        self.assertEqual(self.where(2001), "on")

    def test_a_code_turns_on_mods_a_cut_off_batch_left_off(self):
        # final pass: a restart in the middle of a code batch left its mods parked, and the code said "you have all"
        import base64
        import zlib
        f = self.fake()
        put_mod(2005, D.I().DISABLED_DIR)

        def code(ids):
            return "ES1-" + base64.urlsafe_b64encode(zlib.compress(json.dumps({"v": 1, "ids": ids}).encode())).decode().rstrip("=")
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code([2005])})
        self.assertEqual((st, r["jobs"]), (200, []))
        self.assertTrue(r["note"].startswith("Turned on 1 mod you already had."), r)
        self.assertEqual(self.where(2005), "on")
        self.assertEqual(self.owner.call("/api/modpack/code", {"code": code([2005])})[1]["note"],
                         "You already have all 1 mods from that code.")
        D.set_mod_enabled("pk_2005.zip", False)
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code([2005, 2006])})
        b = self.wait(r["batch"])
        self.assertEqual((f.calls, self.where(2005), self.where(2006), b["turned_on"]), ([2006], "on", "on", 2))

    def test_hourly_cap_survives_a_restart(self):
        t = time.time()
        D.MODB_HOUR.extend([t - 30, t - 20])
        D.APP.save_state()
        self.assertEqual(D.APP.state["modb_hour"], [t - 30, t - 20])
        D.modb_hour_load([t - 4000, t - 10, "x", True, t + 9999, t - 5])
        self.assertEqual(list(D.MODB_HOUR), [t - 10, t - 5])
        D.modb_hour_load(None)
        self.assertEqual(len(D.MODB_HOUR), 0)
        import inspect                  # and the dashboard loads them when it starts
        self.assertIn('modb_hour_load(self.state.get("modb_hour"))', inspect.getsource(type(D.APP).__init__))

    def test_deleted_server_halts_its_batch(self):
        d2 = os.path.join(D.SERVERS_DIR, "pk2")
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d2, sub), exist_ok=True)
        with open(os.path.join(d2, "ServerConfig.toml"), "w") as fh:
            fh.write('[General]\nName = "Second"\nPort = 30818\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES["pk2"] = D.Instance("pk2", {"name": "Second"})

        def gone():
            with D.LOCK:
                D.INSTANCES.pop("pk2", None)
            shutil.rmtree(d2, ignore_errors=True)
        self.addCleanup(gone)
        f = self.fake({1003: "block"})
        st, d, _ = self.owner.call("/api/mods/packs/add", {"pack": "test-pack", "ids": [1003, 1004, 1005]},
                                   headers={"X-ES-Server": "pk2"})
        self.assertEqual(st, 200, d)
        self.assertTrue(f.started.wait(5))
        self.assertTrue(self.owner.call("/api/mods/packs")[1]["busy_elsewhere"])       # main sees pk2's batch
        self.assertIsNone(self.owner.call("/api/mods/packs/batch")[1]["batch"])
        self.assertEqual(self.owner.call("/api/mods/packs/cancel", {})[0], 404)          # not main's batch
        with D.LOCK:
            D.INSTANCES.pop("pk2", None)
        f.release.set()
        b = self.wait(d["batch"])
        self.assertEqual(self.states(b), [(1003, "installed"), (1004, "stopped"), (1005, "stopped")])
        self.assertEqual(b["items"][1]["error"], "Not started: this server was deleted.")
        self.assertEqual(f.calls, [1003])
        D.use_server("main")
        self.assertEqual((self.where(1004), self.where(1005)), ("", ""))

    # ---------- the real modb_install: flags and parking
    def real(self, rid, body=b"", status=None, length=None, page=None):
        class R(io.BytesIO):
            headers = {"Content-Disposition": 'attachment; filename="pk_%d.zip"' % rid,
                       "Content-Length": str(len(body) if length is None else length)}

            def geturl(self):
                return "https://www.beamng.com/x"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=0):
            if status:
                raise urllib.error.HTTPError(req.full_url, status, "nope", {}, None)
            return R(body)
        job = {"park": True}
        with mock.patch.object(D, "repo_mod_page", lambda r: page or {"id": r, "title": "Car %d" % r, "version": "1",
                                                                         "version_id": 5, "page": "p"}), \
                mock.patch.object(D.urllib.request, "urlopen", urlopen):
            D.modb_install(job, "main", rid)
        return job

    def test_real_install_parks_and_flags(self):
        j = self.real(1003, mod_zip(1003))
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["note"], "Added Car 1003. It's turned on when the rest are in.")
        self.assertEqual(self.where(1003), "off")
        self.assertEqual(self.refresh.call_count, 0)
        j = self.real(1004, status=404)
        self.assertEqual((j["gone"], j["error"]), (True, "This mod is no longer on beamng.com."))
        self.assertEqual(self.real(1004, status=429)["halt"], "slow")
        self.assertEqual(self.real(1004, status=503)["halt"], "slow")
        j = self.real(1004, status=403)
        self.assertTrue(j["http403"])
        self.assertNotIn("halt", j)
        self.assertEqual(self.real(1004, b"<html>CrowdSec check</html>")["halt"], "slow")
        self.assertNotIn("halt", self.real(1004, b"<html>log in</html>"))

        def bot(r):
            raise D.RepoBotCheck("beamng.com asked for a browser check - try again in a while")
        with mock.patch.object(D, "repo_mod_page", bot):
            j = {}
            D.modb_install(j, "main", 1004)
        self.assertEqual(j["halt"], "slow")
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 1000)):
            j = self.real(1005, mod_zip(1005), length=10 ** 9)
        self.assertEqual(j["halt"], "space")
        self.assertTrue(j["error"].startswith("Not enough space on this computer"), j)
        self.assertEqual(self.where(1005), "")

    def test_real_install_stopped_during_the_virus_check_is_not_put_in(self):
        # final pass: a server deleted during the page lookup or the virus check got the mod in a new folder
        job = {"park": True}

        def scan(p):
            job["stop"] = True
            return {"verdict": "ok", "reasons": [], "sha256": ""}
        with mock.patch.object(D, "repo_mod_page", lambda r: {"id": r, "title": "C", "version": "", "version_id": 5, "page": "p"}), \
                mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=0: self._resp(mod_zip(1003))), \
                mock.patch.object(D.modscan, "scan", scan):
            D.modb_install(job, "main", 1003)
        self.assertEqual((job.get("stopped"), job["error"], job["ok"]), (True, "Stopped.", False))
        self.assertEqual(self.where(1003), "")

    # ---------- the daily check for mod updates
    def update_mods(self, n):
        for rid in range(3001, 3001 + n):
            put_mod(rid, D.I().CLIENT_DIR)
        cache = D.APP.state.setdefault("mod_repo", {})
        old = dict(cache)
        self.addCleanup(lambda: (cache.clear(), cache.update(old)))
        for k in [k for k in cache if k.startswith("r:30")]:
            cache.pop(k)
        p = mock.patch.object(D, "MODB_BATCH_GAP", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_update_check_stops_when_beamng_says_slow_down(self):
        self.update_mods(3)
        D.APP.state["mod_repo"]["r:3002"] = {"version_id": 9, "t": 0}
        asked = []

        def latest(rid):
            asked.append(rid)
            raise urllib.error.HTTPError("u", 429, "slow", {}, None)
        with mock.patch.object(D, "repo_latest", latest):
            run = {}
            out = D.mod_updates_for(D.I(), True, run)
        self.assertEqual((asked, run["halt"]), ([3001], True))
        self.assertEqual(D.APP.state["mod_repo"]["r:3002"], {"version_id": 9, "t": 0})    # the old answer stays
        self.assertEqual(len([n for n in out if n.startswith("pk_30")]), 3)

        def bot(rid):
            asked.append(rid)
            raise D.RepoBotCheck("check")
        asked.clear()
        with mock.patch.object(D, "repo_latest", bot):
            run = {}
            D.mod_updates_for(D.I(), True, run)
        self.assertEqual((asked, run["halt"]), ([3001], True))

    def test_update_check_reuses_fresh_pages_and_runs_once(self):
        self.update_mods(2)
        asked = []

        def latest(rid):
            asked.append(rid)
            return {"version_id": 7, "version": "1", "url": "u"}
        with mock.patch.object(D, "repo_latest", latest):
            D.mod_updates_for(D.I(), True, {})
            D.mod_updates_for(D.I(), True, {})       # a second press right after: no new page reads
        self.assertEqual(sorted(asked), [3001, 3002])
        self.assertTrue(D.MODUPD_LOCK.acquire(blocking=False))
        try:
            self.assertIsNone(D.APP.run_mod_check(True))
            p = mock.patch.object(D.APP, "modupd_manual", 0, create=True)
            p.start()
            self.addCleanup(p.stop)
            st, r, _ = self.owner.call("/api/mods/updates", {})
            self.assertEqual((st, r["error"]), (409, "A check for mod updates is running already. Try again in a few minutes."))
        finally:
            D.MODUPD_LOCK.release()

    def test_real_install_stops(self):
        job = {"park": True, "stop": True}
        with mock.patch.object(D, "repo_mod_page", lambda r: {"id": r, "title": "C", "version": "", "version_id": 5, "page": "p"}), \
                mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=0: self._resp(mod_zip(1003))):
            D.modb_install(job, "main", 1003)
        self.assertEqual((job["stopped"], job["error"], job["ok"]), (True, "Stopped.", False))
        self.assertEqual(self.where(1003), "")

    def _resp(self, body):
        class R(io.BytesIO):
            headers = {"Content-Disposition": 'attachment; filename="pk_1003.zip"', "Content-Length": str(len(body))}

            def geturl(self):
                return "https://www.beamng.com/x"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return R(body)

    # ---------- roles and saving
    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_roles(self):
        f = self.fake()
        put_mod(1001, D.I().CLIENT_DIR)
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Pack mods", "perms": ["mods"]})
        self.assertEqual(st, 200, r)
        st, r2, _ = self.owner.call("/api/roles", {"action": "save", "name": "Pack maps", "perms": ["map"]})
        self.assertEqual(st, 200, r2)
        cases = {"pkadmin": ("admin", True, 200), "pkviewer": ("viewer", False, 403), "pkmod": ("moderator", False, 403),
                 "pkcustom": (r["id"], True, 200), "pkmaps": (r2["id"], False, 403)}
        for name, (role, can, code) in cases.items():
            c = self.user(name, role)
            d = c.call("/api/mods/packs")[1]
            self.assertEqual(d["can_add"], can, name)
            self.assertEqual(len(d["packs"]), 2, name)                       # everyone can look
            self.assertEqual(c.call("/api/mods/packs?pack=test-pack")[0], 200, name)
            self.assertEqual(self.add([1001], client=c)[0], code, name)    # all on already: no download
            st = c.call("/api/mods/packs/cancel", {})[0]
            self.assertEqual(st, 404 if code == 200 else 403, name)
            self.owner.call("/api/users", {"action": "delete", "name": name})
        self.assertTrue(self.owner.call("/api/mods/packs")[1]["can_add"])
        self.assertEqual(f.calls, [])
        for rid in (r["id"], r2["id"]):
            self.owner.call("/api/roles", {"action": "delete", "id": rid})

    def test_save_as_a_mod_pack(self):
        put_mod(1001, D.I().CLIENT_DIR)
        self.addCleanup(lambda: D.set_server_meta("main", mod_sets=None))
        st, r, _ = self.owner.call("/api/mods/sets", {"action": "save", "name": PACK["name"]})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["note"].startswith("Saved the mod pack Test Pack ("), r)
        self.assertIn("pk_1001.zip", next(s for s in D.mod_sets(D.I()) if s["name"] == "Test Pack")["mods"])
        self.assertEqual(self.owner.call("/api/mods/sets", {"action": "apply", "name": "Nope"})[1]["error"],
                         "There's no mod pack called Nope")


# ----------------------------------------------------------------------------- 1.22: map packs
MAP_IDS = [3001, 3002, 3003, 3004]
MAP_PACK = {"id": "test-maps", "kind": "maps", "name": "Test Maps", "desc": "Maps for the tests.", "theme": "Tracks",
            "mods": [{"id": i, "title": "Map %d" % i, "author": "Maker", "mb": 1000 * (i - 3000)} for i in MAP_IDS]}
MAP_DATA = {"format": "easyserver-modpacks", "version": 1, "updated": "2026-12-01", "rev": 1,
            "packs": [PACK], "more_packs": [MAP_PACK]}


def map_zip(rid, level):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mod_info/M%d/info.json" % rid, json.dumps({"resource_id": rid, "resource_version_id": 7}))
        z.writestr("levels/%s/info.json" % level, "{}")
    return b.getvalue()


def put_map(rid, folder, level):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "pk_%d.zip" % rid), "wb") as f:
        f.write(map_zip(rid, level))


class MapInstall(FakeInstall):
    """FakeInstall that puts a map zip (levels/<level>/info.json) where the mod lands. levels: rid -> level."""

    def __init__(self, levels, plan=None):
        super().__init__(plan)
        self.levels = levels

    def __call__(self, job, inst_id, rid):
        super().__call__(job, inst_id, rid)
        if job.get("ok") and rid in self.levels:
            put_map(rid, D.I().DISABLED_DIR if job.get("park") else D.I().CLIENT_DIR, self.levels[rid])


@unittest.skipUnless(HTTP, "live tests run on Linux")
class MapPacks(unittest.TestCase):
    """Map packs (more_packs, kind "maps"), light mode from the Add button, maps that wait for their map."""
    clear, wait, where, add = Packs.clear, Packs.wait, Packs.where, Packs.add

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        cls.dir = tempfile.mkdtemp(prefix="es-mappacks-http-")
        path = os.path.join(cls.dir, "modpacks.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(MAP_DATA, f)
        cls.p_file = mock.patch.object(D, "MODPACKS_FILE", path)
        cls.p_file.start()
        D._MODPACKS_CACHE.clear()

    @classmethod
    def tearDownClass(cls):
        cls.p_file.stop()
        D._MODPACKS_CACHE.clear()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        Packs.setUp(self)
        self.cur = D.current_map()
        self.assertTrue(self.cur)
        # 3001-3003: other maps; 3004: the map being played
        self.levels = {3001: "test_map_one", 3002: "test_map_two", 3003: "test_map_three", 3004: self.cur}
        self.addCleanup(self.light, None)

    def light(self, on):
        D.set_server_meta("main", light_maps=on, parked_maps=None)

    def fake(self, plan=None):
        f = MapInstall(self.levels, plan)
        p = mock.patch.object(D, "modb_install", f)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(f.release.set)
        return f

    def parked(self):
        return list(D.I().meta.get("parked_maps") or [])

    # ---------- list and detail
    def test_list_has_kind_light_and_current_map(self):
        st, d, _ = self.owner.call("/api/mods/packs")
        self.assertEqual(st, 200, d)
        self.assertEqual([(p["id"], p["kind"]) for p in d["packs"]], [("test-pack", "cars"), ("test-maps", "maps")])
        self.assertEqual((d["light"], d["current_map"]), (False, self.cur))
        self.light(True)
        self.assertTrue(self.owner.call("/api/mods/packs")[1]["light"])

    def test_detail_shows_parked_maps(self):
        self.light(True)
        put_map(3001, D.I().DISABLED_DIR, "test_map_one")
        put_map(3002, D.I().DISABLED_DIR, "test_map_two")
        D.parked_add(D.I(), ["pk_3001.zip"])
        st, d, _ = self.owner.call("/api/mods/packs?pack=test-maps")
        self.assertEqual(st, 200, d)
        m = {x["id"]: x for x in d["mods"]}
        self.assertEqual((m[3001]["state"], m[3001].get("parked")), ("on", True))     # parked counts as on
        self.assertEqual((m[3002]["state"], "parked" in m[3002]), ("off", False))
        self.assertEqual((m[3003]["state"], "parked" in m[3003]), ("", False))
        self.assertEqual(D.repo_mod_states()[3001], {"name": "pk_3001.zip", "on": True, "parked": True})

    # ---------- the batch with light mode on
    def test_light_on_new_maps_wait_and_the_current_map_is_on(self):
        self.light(True)
        f = self.fake()
        st, d, _ = self.add([3001, 3002, 3004], pack="test-maps")
        self.assertEqual(st, 200, d)
        self.assertFalse(d["note"].startswith("Light mode is on now"), d)         # it was on already
        b = self.wait(d["batch"])
        self.assertEqual(f.calls, [3001, 3002, 3004])
        self.assertEqual([self.where(i) for i in (3001, 3002, 3004)], ["off", "off", "on"])
        self.assertEqual(sorted(self.parked()), ["pk_3001.zip", "pk_3002.zip"])
        self.assertEqual((b["turned_on"], b["parked"]), (1, 2))
        self.assertEqual(self.owner.call("/api/mods/packs/batch")[1]["batch"]["parked"], 2)
        self.assertEqual(self.refresh.call_count, 1)
        self.assertIn("2 new maps wait for their map (light mode). Pick one on the Overview page.",
                      D.APP.notifier.items[0]["message"])
        self.assertIn(D.map_name("/levels/test_map_one/info.json"), D.enabled_mod_maps())   # still selectable

    def test_light_on_only_parked_means_no_restart(self):
        self.light(True)
        self.fake()
        st, d, _ = self.add([3001], pack="test-maps")
        b = self.wait(d["batch"])
        self.assertEqual((b["turned_on"], b["parked"], b["note"]), (0, 1, ""))
        self.assertEqual(self.refresh.call_count, 0)
        self.assertIn("1 new map waits for its map (light mode). Pick it on the Overview page.",
                      D.APP.notifier.items[0]["message"])

    def test_add_turns_light_mode_on_when_asked(self):
        put_map(3003, D.I().CLIENT_DIR, "test_map_three")          # another map the owner had on: it waits too
        self.fake()
        st, d, _ = self.add([3001, 3004], pack="test-maps", light=True)
        self.assertEqual(st, 200, d)
        self.assertTrue(d["note"].startswith("Light mode is on now: players only download the map being played. "
                                             "Downloading 2 mods"), d)
        self.assertTrue(D.I().meta.get("light_maps"))
        self.assertEqual(self.where(3003), "off")
        b = self.wait(d["batch"])
        self.assertEqual((self.where(3001), self.where(3004), b["parked"]), ("off", "on", 1))
        self.assertEqual(sorted(self.parked()), ["pk_3001.zip", "pk_3003.zip"])

    def test_without_light_maps_are_turned_on(self):
        self.fake()
        st, d, _ = self.add([3001, 3002], pack="test-maps")
        b = self.wait(d["batch"])
        self.assertEqual((self.where(3001), self.where(3002), b["turned_on"], b["parked"]), ("on", "on", 2, 0))
        self.assertFalse(D.I().meta.get("light_maps"))
        self.assertEqual(self.parked(), [])

    def test_light_true_on_a_car_pack_changes_nothing(self):
        self.fake()
        st, d, _ = self.add([1003], light=True)
        self.assertEqual(st, 200, d)
        self.wait(d["batch"])
        self.assertFalse(D.I().meta.get("light_maps"))
        self.assertFalse(d["note"].startswith("Light mode"), d)
        for v in ("yes", 1, None):                     # only true turns it on
            st, d, _ = self.add([3003], pack="test-maps", light=v)
            self.wait(d["batch"])
            self.assertFalse(D.I().meta.get("light_maps"), v)
            D.set_mod_enabled("pk_3003.zip", False)
            os.remove(os.path.join(D.I().DISABLED_DIR, "pk_3003.zip"))

    def test_a_refused_add_leaves_light_mode_off(self):
        f = self.fake({1003: "block"})
        st, d, _ = self.add([1003])
        self.assertTrue(f.started.wait(5))
        self.assertEqual(self.add([3001], pack="test-maps", light=True)[0], 409)
        self.assertFalse(D.I().meta.get("light_maps"))
        f.release.set()
        self.wait(d["batch"])
        with D.LOCK:
            D.MODB_HOUR.extend([time.time()] * D.MODB_HOUR_MAX)
        self.assertEqual(self.add([3001], pack="test-maps", light=True)[0], 429)
        self.assertFalse(D.I().meta.get("light_maps"))
        with D.LOCK:
            D.MODB_HOUR.clear()
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 1)):
            self.assertEqual(self.add([3001], pack="test-maps", light=True)[0], 507)
        self.assertFalse(D.I().meta.get("light_maps"))

    # ---------- maps that were here but off
    def test_maps_you_had_wait_with_the_right_note(self):
        self.light(True)
        put_map(3001, D.I().DISABLED_DIR, "test_map_one")
        put_map(3002, D.I().DISABLED_DIR, "test_map_two")
        st, d, _ = self.add([3001, 3002], pack="test-maps")
        self.assertEqual((st, d["batch"]), (200, None))
        self.assertEqual(d["note"], "2 maps you already had wait for their map (light mode).")
        self.assertEqual(sorted(self.parked()), ["pk_3001.zip", "pk_3002.zip"])
        self.assertEqual(self.refresh.call_count, 0)
        st, d, _ = self.add([3001, 3002], pack="test-maps")      # now they count as on
        self.assertEqual(d["note"], "You already have all 2 ticked mods on the server.")
        put_map(3004, D.I().DISABLED_DIR, self.cur)
        put_map(3003, D.I().DISABLED_DIR, "test_map_three")
        st, d, _ = self.add([3003, 3004], pack="test-maps")
        self.assertTrue(d["note"].startswith("Turned on 1 mod you already had. 1 map you already had waits for its "
                                             "map (light mode)."), d)
        self.assertNotIn("You already have all", d["note"])

    def test_code_route_parks_maps(self):
        import base64
        import zlib

        def code(ids):
            return "ES1-" + base64.urlsafe_b64encode(zlib.compress(json.dumps({"v": 1, "ids": ids}).encode())).decode().rstrip("=")
        self.light(True)
        put_map(3001, D.I().DISABLED_DIR, "test_map_one")
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code([3001])})
        self.assertEqual((st, r["jobs"]), (200, []))
        self.assertEqual(r["note"], "1 map you already had waits for its map (light mode).")
        self.assertEqual(self.owner.call("/api/modpack/code", {"code": code([3001])})[1]["note"],
                         "You already have all 1 mods from that code.")
        self.fake()
        st, r, _ = self.owner.call("/api/modpack/code", {"code": code([3002])})
        b = self.wait(r["batch"])
        self.assertEqual((self.where(3002), b["parked"], b["turned_on"]), ("off", 1, 0))
        self.assertIn("pk_3002.zip", self.parked())

    # ---------- disk check by the sizes of the list
    def test_disk_uses_the_known_sizes(self):
        self.fake()
        mb = 1024 ** 2
        # 3001 is 1000 MB, 3002 2000 MB: the biggest doesn't fit but the smallest does -> added, with a warning
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 1500 * mb)):
            st, d, _ = self.add([3001, 3002], pack="test-maps")
        self.assertEqual(st, 200, d)
        self.assertIn("There's about 1.5 GB free and the ticked mods need about 2.9 GB. Adding stops by itself if "
                      "space runs out.", d["note"])
        self.wait(d["batch"])
        self.clear()
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 900 * mb)):
            st, d, _ = self.add([3001, 3002], pack="test-maps")
        self.assertEqual(st, 507, d)
        self.assertTrue(d["error"].startswith("Not enough space on this computer: only 900.0 MB is free."), d)

    def test_a_full_disk_note_names_maps_that_wait(self):
        self.light(True)
        self.fake()
        put_map(3001, D.I().DISABLED_DIR, "test_map_one")
        with mock.patch.object(D.shutil, "disk_usage", lambda p: Usage(10 ** 12, 0, D.UPLOAD_SPARE + 1)):
            st, d, _ = self.add([3001, 3002], pack="test-maps")
        self.assertEqual(st, 507)
        self.assertTrue(d["error"].endswith("or use a bigger drive. 1 map you already had waits for its map (light mode)."), d)

    # ---------- the helpers
    def test_turn_on_or_park(self):
        inst = D.I()
        put_map(3001, inst.DISABLED_DIR, "test_map_one")
        put_map(3004, inst.DISABLED_DIR, self.cur)
        put_mod(1001, inst.DISABLED_DIR)
        changed = mock.Mock()
        with mock.patch.object(D.APP, "config_changed", changed):
            self.light(True)
            self.assertEqual(D.modb_turn_on_or_park(["pk_3001.zip"], inst), (0, ["pk_3001.zip"]))
            self.assertEqual((self.where(3001), self.parked(), changed.call_count), ("off", ["pk_3001.zip"], 0))
            self.assertEqual(D.modb_turn_on_or_park(["pk_3004.zip", "pk_1001.zip", "nope.zip"], inst), (2, []))
            self.assertEqual((self.where(3004), self.where(1001), changed.call_count), ("on", "on", 1))
            self.light(None)
            D.set_mod_enabled("pk_3001.zip", False)
            self.assertEqual(D.modb_turn_on_or_park(["pk_3001.zip"], inst), (1, []))
            D.set_mod_enabled("pk_1001.zip", False)
            self.assertEqual(D.modb_turn_on(["pk_1001.zip"]), 1)                  # still a count

    def test_light_mode_turned_off_meanwhile_turns_maps_on(self):
        # review 1.22: light mode switched off between the batch end's read of it and the parking -> the map is
        # turned on (not left in Client-disabled marked as parked while light mode is off)
        inst = D.I()
        self.light(True)
        put_map(3001, inst.DISABLED_DIR, "test_map_one")
        real = D.zip_maps

        def zm(path):
            D.light_off(inst)
            return real(path)
        with mock.patch.object(D, "zip_maps", zm), mock.patch.object(D.APP, "config_changed", mock.Mock()):
            self.assertEqual(D.modb_turn_on_or_park(["pk_3001.zip"], inst), (1, []))
        self.assertEqual((self.where(3001), self.parked()), ("on", []))
        self.assertFalse(D.parked_add(inst, ["pk_3001.zip"]))        # light mode off: nothing marked
        self.assertEqual(self.parked(), [])

    def test_light_sync_keeps_names_parked_while_it_ran(self):
        inst = D.I()
        self.light(True)
        put_map(3001, inst.CLIENT_DIR, "test_map_one")           # light_sync parks this one
        put_map(3002, inst.DISABLED_DIR, "test_map_two")         # a batch parks this one meanwhile
        real, done = D.zip_maps, []

        def zm(path):
            if not done:
                done.append(1)
                D.parked_add(inst, ["pk_3002.zip"])
            return real(path)
        with mock.patch.object(D, "zip_maps", zm):
            moved = D.light_sync(inst)
        self.assertEqual(moved, ["-pk_3001.zip"])
        self.assertEqual(sorted(self.parked()), ["pk_3001.zip", "pk_3002.zip"])

@unittest.skipUnless(HTTP, "live tests run on Linux")
class WebLists(unittest.TestCase):
    """Pack lists from the website (1.22): where the card's lists come from, and the "Get new mod pack lists"
    switch. Nothing is fetched here: the web copy is a file the test writes."""
    user = Packs.user

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-packs-web-http-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bundled = os.path.join(self.dir, "modpacks.json")
        self.web = os.path.join(self.dir, "modpacks-web.json")
        with open(self.bundled, "w", encoding="utf-8") as f:
            json.dump(dict(DATA, updated="2026-11-01"), f)
        newer = dict(MAP_DATA, updated=time.strftime("%Y-%m-%d", time.gmtime()), rev=3)
        with open(self.web, "w", encoding="utf-8") as f:
            json.dump(newer, f)
        for p in (mock.patch.object(D, "MODPACKS_FILE", self.bundled), mock.patch.object(D, "MODPACKS_WEB_FILE", self.web)):
            p.start()
            self.addCleanup(p.stop)
        D._MODPACKS_CACHE.clear()
        self.addCleanup(D._MODPACKS_CACHE.clear)
        was, state = D.APP.settings.get("packs_web"), D.APP.state.get("packs_web")
        self.addCleanup(D.APP.settings.update, {"packs_web": was})
        self.addCleanup(lambda: D.APP.state.__setitem__("packs_web", state) if state is not None
                        else D.APP.state.pop("packs_web", None))
        D.APP.settings.update({"packs_web": True})
        D.APP.state["packs_web"] = {"t": 1700000000, "why": "new", "etag": '"e"', "lm": "x", "next": 1800000000}

    def test_newer_web_lists_are_shown_with_where_they_came_from(self):
        st, d, _ = self.owner.call("/api/mods/packs")
        self.assertEqual(st, 200, d)
        self.assertEqual((d["source"], d["web"]), ("web", {"on": True, "t": 1700000000, "why": "new"}))
        self.assertEqual([(p["id"], p["kind"]) for p in d["packs"]], [("test-pack", "cars"), ("test-maps", "maps")])
        self.assertEqual(self.owner.call("/api/mods/packs?pack=test-maps")[0], 200)    # Add finds the web packs too
        self.assertNotIn("etag", json.dumps(d))

    def test_older_or_broken_web_lists_change_nothing(self):
        for text in (json.dumps(dict(MAP_DATA, updated="2026-10-01")), "{broken"):
            with open(self.web, "w", encoding="utf-8") as f:
                f.write(text)
            D._MODPACKS_CACHE.clear()
            d = self.owner.call("/api/mods/packs")[1]
            self.assertEqual((d["source"], d["updated"], [p["id"] for p in d["packs"]]),
                             ("bundled", "2026-11-01", ["test-pack", "other-pack"]), text[:20])

    def test_switch_off_deletes_the_copy_and_on_plans_again(self):
        st, r, _ = self.owner.call("/api/settings", {"packs_web": False})
        self.assertEqual(st, 200, r)
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(D.APP.state["packs_web"], {"t": 1700000000, "why": "new"})
        d = self.owner.call("/api/mods/packs")[1]
        self.assertEqual((d["source"], d["web"]["on"]), ("bundled", False))
        self.assertIs(self.owner.call("/api/settings")[1]["packs_web"], False)
        D.APP.state["packs_web"]["next"] = 5
        self.assertEqual(self.owner.call("/api/settings", {"packs_web": True})[0], 200)
        self.assertNotIn("next", D.APP.state["packs_web"])
        self.assertTrue(self.owner.call("/api/mods/packs")[1]["web"]["on"])

    def test_saving_other_settings_keeps_the_copy(self):
        self.assertEqual(self.owner.call("/api/settings", {"packs_web": True, "update_check": True})[0], 200)
        self.assertTrue(os.path.exists(self.web))
        self.assertIn("next", D.APP.state["packs_web"])

    def test_an_imported_file_that_turns_the_switch_off_deletes_the_copy_too(self):
        # (review) an export file's settings go through clean_settings, which knows "packs_web"
        path = D.INSTANCES["main"].CONFIG
        with open(path, "rb") as f:
            raw = f.read()

        def put_back():
            with open(path, "wb") as f:
                f.write(raw)
        self.addCleanup(put_back)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ServerConfig.toml", raw.decode("utf-8"))
            z.writestr("easyserver-export.json", json.dumps({"settings": {"packs_web": False}}))
        with mock.patch.object(D, "control", return_value=(True, "")):
            st, j, _ = self.owner.call("/api/import", method="PUT", raw=buf.getvalue(),
                                       headers={"Content-Type": "application/zip"})
        self.assertEqual(st, 200, j)
        self.assertFalse(D.APP.settings.get("packs_web"))
        self.assertFalse(os.path.exists(self.web))
        self.assertEqual(D.APP.state["packs_web"], {"t": 1700000000, "why": "new"})

    def test_who_may_change_the_switch(self):
        admin = self.user("pwadmin", "admin")
        self.assertEqual(admin.call("/api/settings", {"packs_web": False})[0], 200)
        self.assertFalse(os.path.exists(self.web))
        viewer = self.user("pwviewer", "viewer")
        self.assertEqual(viewer.call("/api/settings", {"packs_web": True})[0], 403)
        self.assertFalse(D.APP.settings.get("packs_web"))
        c = Client(self.base)
        c.jar, c.op = self.owner.jar, self.owner.op
        self.assertEqual(c.call("/api/settings", {"packs_web": True})[0], 403)          # no CSRF token
        self.assertFalse(D.APP.settings.get("packs_web"))

    def test_a_read_only_copy_folder_keeps_the_card_working(self):
        # the write fails (read-only data folder): logged, the shipped lists stay in use, the card answers
        os.remove(self.web)
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.status = 200
        resp.headers = {}
        body = [json.dumps(dict(MAP_DATA, updated=time.strftime("%Y-%m-%d", time.gmtime()), rev=3)).encode(), b""]
        resp.read1.side_effect = lambda n: body.pop(0)
        err = io.StringIO()
        with mock.patch.object(D, "_modpacks_web_open", lambda req, timeout: resp), \
                mock.patch.object(D.os, "replace", side_effect=PermissionError(13, "read-only")), \
                mock.patch.object(D.sys, "stderr", err):
            self.assertEqual(D.modpacks_web_fetch({}), "nowrite")
        self.assertIn("mod pack lists: the website's copy was not used (nowrite)", err.getvalue())
        d = self.owner.call("/api/mods/packs")[1]
        self.assertEqual((d["source"], d["error"], len(d["packs"])), ("bundled", "", 2))


if __name__ == "__main__":
    unittest.main()
