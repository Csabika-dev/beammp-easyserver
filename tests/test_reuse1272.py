"""1.27.2: (1) the owner's own link of a whole mods folder is asked about once and gives no "tampered" alarm; (2) a mod
that another server of this dashboard has already is taken from there instead of being downloaded again.

beamng.com is never asked: the mod page and the download are fakes. Another "drive" is only another answer of
mods_same_drive. No server runs here, and nothing outside the test folder is touched."""
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D

_IDS = itertools.count(1)
RID = 4711


def mod_zip(rid=RID, vid=1, extra="", stored=False):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED) as z:
        z.writestr("mod_info/T%d/info.json" % rid, json.dumps({"resource_id": rid, "resource_version_id": vid,
                                                                "version_string": "v%d" % vid, "title": "Car"}))
        z.writestr("vehicles/car%d/info.txt" % rid, "car " + extra)
    return b.getvalue()


def data_of(path):
    with open(path, "rb") as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.client = harness.owner()
        self.addCleanup(D.use_server, "main")
        self.downloads, self.newest = [], 1
        for target, name, new in ((D.urllib.request, "urlopen", self.web), (D, "repo_mod_page", self.page),
                                  (D, "MODB_BATCH_GAP", 0)):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.told = []
        p = mock.patch.object(D.APP.notifier, "add", lambda *a, **k: self.told.append(a))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.clear)
        self.a, self.b = self.server(), self.server()

    def clear(self):
        with D.LOCK:
            D.MODB_BATCHES.clear()
            D.MODB_JOBS.clear()
            D.MODB_HOUR.clear()
        if os.path.exists(D.MOD_FILES_FILE):
            os.remove(D.MOD_FILES_FILE)

    def server(self):
        iid = "ru%d" % next(_IDS)
        inst = D.Instance(iid, {"name": "Reuse test " + iid})
        for d in (inst.CLIENT_DIR, inst.DISABLED_DIR, inst.QUAR_DIR, inst.STATS_DIR):
            os.makedirs(d)
        with open(inst.CONFIG, "w", encoding="utf-8") as f:
            f.write('[General]\nName = "x"\nPort = 30899\n')
        with D.LOCK:
            D.INSTANCES[iid] = inst
        self.addCleanup(self.forget, inst)
        return inst

    def forget(self, inst):
        with D.LOCK:
            D.INSTANCES.pop(inst.id, None)
        D.mods_unlink(inst)
        shutil.rmtree(inst.SERVER_DIR, ignore_errors=True)
        D.save_servers()

    # ---------- a made-up beamng.com
    def page(self, rid, browse=False):
        return {"id": rid, "title": "Car %d" % rid, "version": "v%d" % self.newest, "version_id": self.newest, "page": "p"}

    def web(self, req, timeout=0):
        self.downloads.append(req.full_url)
        rid, vid = (int(x) for x in re.search(r"/resources/(\d+)/download\?version=(\d+)", req.full_url).groups())
        body = mod_zip(rid, vid)

        class R(io.BytesIO):
            headers = {"Content-Length": str(len(body))}
            if not getattr(self, "no_disposition", False):
                headers["Content-Disposition"] = 'attachment; filename="car_%d.zip"' % rid

            def geturl(self):
                return "https://www.beamng.com/x/car.zip"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return R(body)

    # ---------- steps
    def install(self, inst, rid=RID):
        job = {"job": "j%d" % next(_IDS), "id": rid, "server": inst.id, "t": D.now()}
        D.modb_install(job, inst.id, rid)
        self.assertTrue(job.get("ok"), job)
        return job

    def update(self, inst, vid, name="car_%d.zip" % RID):
        ups = {name: {"title": "Car", "latest_id": vid, "update": True, "resource_id": RID, "enabled": True, "page": "p"}}
        b = D.modb_update_start(inst.id, [name], ups)
        self.assertIsNotNone(b)
        end = time.time() + 20
        while not b["finished"] and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(b["finished"])
        self.assertEqual([x["state"] for x in b["items"]], ["installed"], b["items"])
        return b

    def upload(self, inst, name, data):
        st, d = self.client.call("/api/mods/upload?name=" + name, method="PUT", raw=data,
                                 headers={"X-ES-Server": inst.id, "Content-Type": "application/zip"})[:2]
        self.assertEqual(st, 200, d)
        return d

    def action(self, inst, action, name):
        st, d = self.client.call("/api/mods/action", {"action": action, "name": name}, headers={"X-ES-Server": inst.id})[:2]
        self.assertEqual(st, 200, d)

    def car(self, inst, off=False):
        return os.path.join(inst.DISABLED_DIR if off else inst.CLIENT_DIR, "car_%d.zip" % RID)

    def checked(self, path):
        r = D.modscan.cached_result(path)
        return bool(r) and r["verdict"] != "blocked"

    def drives(self, *insts):
        """The mods folders of these servers are on a second drive."""
        tops = [os.path.realpath(i.RES) + os.sep for i in insts]

        def same(a, b):
            def far(p):
                os.stat(p)
                return any((os.path.realpath(p) + os.sep).startswith(t) for t in tops)
            return far(a) == far(b)
        p = mock.patch.object(D, "mods_same_drive", same)
        p.start()
        self.addCleanup(p.stop)


# ---------------------------------------------------------------------------------------------- taking a mod
class Reuse(Base):
    def test_the_second_server_downloads_nothing(self):
        first = self.install(self.a)
        self.assertNotIn("reused", first)
        second = self.install(self.b)
        self.assertEqual(len(self.downloads), 1)
        self.assertEqual(second["reused"]["from"], self.a.id)
        self.assertTrue(os.path.samefile(self.car(self.a), self.car(self.b)))
        for i in (self.a, self.b):
            self.assertEqual(data_of(self.car(i)), mod_zip())
            self.assertTrue(self.checked(self.car(i)), "the virus check's answer is kept for both names")
        third = self.server()
        self.install(third)                         # the second one is a source like the first
        self.assertEqual(len(self.downloads), 1)

    def test_a_turned_off_mod_is_a_source_too(self):
        self.install(self.a)
        D.use_server(self.a.id)
        self.assertTrue(D.set_mod_enabled("car_%d.zip" % RID, False))
        self.install(self.b)
        self.assertEqual(len(self.downloads), 1)
        self.assertTrue(os.path.samefile(self.car(self.a, off=True), self.car(self.b)))

    def test_a_changed_file_is_not_taken(self):
        self.install(self.a)
        p, good = self.car(self.a), mod_zip()
        st = os.stat(p)
        with open(p, "r+b") as f:                   # same size, same time, other content
            f.seek(len(good) // 2)
            f.write(bytes([good[len(good) // 2] ^ 1]))
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        job = self.install(self.b)
        self.assertEqual(len(self.downloads), 2)
        self.assertNotIn("reused", job)
        self.assertEqual(data_of(self.car(self.b)), good)
        self.assertEqual(os.listdir(self.b.DISABLED_DIR), [])

    def test_another_version_is_downloaded(self):
        self.install(self.a)
        self.newest = 2
        self.install(self.b)
        self.assertEqual(len(self.downloads), 2)
        self.assertEqual(D.mod_repo_info(self.car(self.b))["version_id"], 2)

    def test_a_file_that_easyserver_did_not_download_is_not_taken(self):
        with open(self.car(self.a), "wb") as f:
            f.write(mod_zip())
        self.install(self.b)
        self.assertEqual(len(self.downloads), 1)
        # an upload under the name of a downloaded mod: the note is gone
        self.upload(self.b, "car_%d.zip" % RID, mod_zip(extra="mine"))
        self.assertEqual(D.mod_files().get(self.b.id), None)

    def test_another_drive_gets_a_copy(self):
        self.install(self.a)
        self.drives(self.a)
        job = self.install(self.b)
        self.assertEqual((len(self.downloads), job["reused"]["from"]), (1, self.a.id))
        self.assertFalse(os.path.samefile(self.car(self.a), self.car(self.b)))
        self.assertEqual(data_of(self.car(self.b)), mod_zip())

    def test_both_mods_folders_on_the_other_drive(self):
        self.drives(self.a, self.b)                 # the upload folder is on the first one
        self.install(self.a)
        left = os.path.join(self.b.DISABLED_DIR, D.MODS_SHARE + "old")
        open(left, "w").close()                     # from a power cut
        self.install(self.b)
        self.assertEqual(len(self.downloads), 1)
        self.assertTrue(os.path.samefile(self.car(self.a), self.car(self.b)))
        self.assertEqual(os.listdir(self.b.DISABLED_DIR), [])
        self.assertEqual(D._MODS_SHARING, set())

    def test_a_drive_without_hard_links(self):
        self.install(self.a)
        with mock.patch.object(D.os, "link", mock.Mock(side_effect=OSError(1, "made up"))):
            self.install(self.b)
        self.assertEqual(len(self.downloads), 1)
        self.assertFalse(os.path.samefile(self.car(self.a), self.car(self.b)))
        # and no room for a copy: the download says so as before
        c = self.server()
        with mock.patch.object(D.os, "link", mock.Mock(side_effect=OSError(1, "made up"))), \
                mock.patch.object(D, "upload_room_error", lambda n: "Not enough space"):
            job = {"job": "x", "id": RID, "server": c.id, "t": D.now()}
            D.modb_install(job, c.id, RID)
        self.assertEqual((job["ok"], job["halt"], len(self.downloads)), (False, "space", 2))

    def test_the_virus_check_decides_here_too(self):
        self.install(self.a)
        with mock.patch.object(D.modscan, "scan", lambda p, **k: {"verdict": "blocked", "reasons": ["bad"], "sha256": "s"}), \
                mock.patch.object(D.APP.alerts, "raise_", lambda *a, **k: None):
            job = {"job": "x", "id": RID, "server": self.b.id, "t": D.now()}
            D.modb_install(job, self.b.id, RID)
        self.assertFalse(job["ok"])
        self.assertEqual(os.listdir(self.b.CLIENT_DIR), [])
        self.assertTrue(os.path.isfile(self.car(self.a)))
        self.assertTrue(self.checked(self.car(self.a)))

    def test_a_source_that_is_being_moved_is_left_alone(self):
        self.install(self.a)
        real = D.mods_write_block
        with mock.patch.object(D, "mods_write_block", lambda i: {"error": "moved"} if i is self.a else real(i)):
            self.install(self.b)
        self.assertEqual(len(self.downloads), 2)

    def test_a_damaged_record(self):
        for text in ("", "[]", '{"x": 5}', '{"%s": {"car_4711.zip": {"id": "4711", "v": 1}}}' % self.a.id):
            with open(D.MOD_FILES_FILE, "w") as f:
                f.write(text)
            self.assertEqual(D.mod_files(), {}, text)
        self.install(self.a)
        self.assertEqual(list(D.mod_files()[self.a.id]), ["car_%d.zip" % RID])


# ---------------------------------------------------------------------------------------------- one copy never changes the other
class Separate(Base):
    def setUp(self):
        super().setUp()
        self.install(self.a)
        self.install(self.b)
        self.assertTrue(os.path.samefile(self.car(self.a), self.car(self.b)))

    def same_as_before(self, inst):
        self.assertEqual(data_of(self.car(inst)), mod_zip())
        self.assertTrue(self.checked(self.car(inst)), "still shown as checked")

    def test_an_update(self):
        b = self.update(self.a, 2)
        self.assertEqual(D.modb_batch_reused(b), [])
        self.assertEqual(D.mod_repo_info(self.car(self.a))["version_id"], 2)
        self.same_as_before(self.b)
        n = len(self.downloads)
        hour = len(D.MODB_HOUR)
        b = self.update(self.b, 2)                  # the new version is here now
        self.assertEqual(len(self.downloads), n)
        self.assertEqual(len(D.MODB_HOUR), hour, "nothing was downloaded, nothing counts")
        self.assertEqual(len(D.modb_batch_reused(b)), 1)
        self.assertTrue(os.path.samefile(self.car(self.a), self.car(self.b)))
        self.assertTrue(self.checked(self.car(self.a)) and self.checked(self.car(self.b)))
        for i in (self.a, self.b):
            self.assertEqual(os.listdir(i.CLIENT_DIR), ["car_%d.zip" % RID])

    def test_an_upload_with_the_same_name(self):
        self.upload(self.b, "car_%d.zip" % RID, mod_zip(extra="my own version"))
        self.assertEqual(data_of(self.car(self.b)), mod_zip(extra="my own version"))
        self.same_as_before(self.a)

    def test_off_on_and_delete(self):
        self.action(self.b, "toggle", "car_%d.zip" % RID)
        self.assertTrue(os.path.isfile(self.car(self.b, off=True)))
        self.same_as_before(self.a)
        self.action(self.b, "toggle", "car_%d.zip" % RID)
        self.same_as_before(self.a)
        self.same_as_before(self.b)
        self.action(self.b, "delete", "car_%d.zip" % RID)
        self.assertEqual(os.listdir(self.b.CLIENT_DIR), [])
        self.same_as_before(self.a)

    def test_a_move_never_writes_into_the_shared_file(self):
        new = os.path.join(self.b.DISABLED_DIR, "new.part")
        with open(new, "wb") as f:
            f.write(b"new")
        busy = mock.Mock(side_effect=PermissionError(13, "made up: open in a program"))
        with mock.patch.object(D.os, "replace", busy), mock.patch.object(D.time, "sleep", lambda s: None), \
                self.assertRaises(PermissionError):
            D.mod_move(new, self.car(self.b))       # (shutil.move would copy into it)
        self.assertTrue(os.path.isfile(new))
        self.same_as_before(self.a)
        D.mod_move(new, self.car(self.b))
        self.assertEqual((data_of(self.car(self.b)), os.path.exists(new)), (b"new", False))
        self.same_as_before(self.a)

    def test_a_move_onto_the_same_file(self):
        second = os.path.join(self.b.DISABLED_DIR, "x.zip")
        with D.mods_twins_kept(self.car(self.b), alone=True):
            os.link(self.car(self.b), second)
        D.mod_move(second, self.car(self.b))
        self.assertFalse(os.path.lexists(second))
        self.same_as_before(self.a)
        self.same_as_before(self.b)


# ---------------------------------------------------------------------------------------------- uploads
class Uploads(Base):
    def test_the_same_file_is_kept_once(self):
        data = mod_zip(extra="by hand")
        self.upload(self.a, "one.zip", data)
        self.upload(self.b, "two.zip", data)
        one, two = os.path.join(self.a.CLIENT_DIR, "one.zip"), os.path.join(self.b.CLIENT_DIR, "two.zip")
        self.assertTrue(os.path.samefile(one, two))
        self.assertTrue(self.checked(one) and self.checked(two))
        self.assertEqual(os.listdir(self.b.CLIENT_DIR), ["two.zip"])

    def test_the_same_size_is_not_enough(self):
        x, y = mod_zip(extra="aaaa", stored=True), mod_zip(extra="bbbb", stored=True)
        self.assertEqual(len(x), len(y))
        self.upload(self.a, "one.zip", x)
        self.upload(self.b, "two.zip", y)
        self.assertEqual(data_of(os.path.join(self.a.CLIENT_DIR, "one.zip")), x)
        self.assertEqual(data_of(os.path.join(self.b.CLIENT_DIR, "two.zip")), y)

    def test_not_across_drives(self):
        data = mod_zip(extra="by hand")
        self.upload(self.a, "one.zip", data)
        self.drives(self.a)
        self.upload(self.b, "two.zip", data)
        self.assertFalse(os.path.samefile(os.path.join(self.a.CLIENT_DIR, "one.zip"), os.path.join(self.b.CLIENT_DIR, "two.zip")))


# ---------------------------------------------------------------------------------------------- who is told
class Told(Base):
    def handler(self, sess):
        h = D.Handler.__new__(D.Handler)
        h.sess = sess
        return h

    def test_only_who_sees_the_other_server(self):
        self.install(self.a)
        job = self.install(self.b)
        owner = self.handler({"user": "owner", "role": "owner"})
        limited = self.handler({"user": "bob", "role": "admin"})
        users = [{"name": "bob", "role": "viewer", "servers": {self.b.id: "admin"}}]
        with mock.patch.object(D, "load_users", lambda: users):
            self.assertIn("didn't have to be downloaded", owner._modb_job(job)["reused"])
            seen = limited._modb_job(job)
            self.assertNotIn("reused", seen)
            self.assertNotIn(self.a.id, json.dumps(seen))
            batch = {"items": [{"id": RID, "title": "Car", "job": "j", "state": "installed", "error": ""}],
                     "reused": {"j": job["reused"]}, "id": "b", "kind": "pack", "pack": "", "name": "", "t": D.now(),
                     "seen": D.now(), "cancel": False, "halted": "", "finished": True, "ended": D.now(), "turned_on": 1,
                     "already": 0, "note": ""}
            self.assertTrue(D.modb_batch_view(batch, owner._sees_server)["reused"].startswith("1 mod was already on this computer"))
            view = D.modb_batch_view(batch, limited._sees_server)
            self.assertEqual(view["reused"], "")
            self.assertNotIn(self.a.id, json.dumps(view))

    def test_the_words(self):
        self.assertEqual(D.mods_reused_note([]), "")
        self.assertTrue(D.mods_reused_note([{"size": 10}, {"size": 20}]).startswith("2 mods were already on this computer"))

    def test_a_batch_counts_them(self):
        self.install(self.a)
        b = D.modb_batch_start(self.b.id, "code", [RID, RID + 1])
        end = time.time() + 20
        while not b["finished"] and time.time() < end:
            time.sleep(0.02)
        self.assertEqual([x["state"] for x in b["items"]], ["installed"] * 2, b["items"])
        self.assertEqual(len(self.downloads), 2)            # one for the first server, one for the second mod
        self.assertEqual(len(D.modb_batch_reused(b)), 1)
        st, d = self.client.call("/api/mods/packs/batch", headers={"X-ES-Server": self.b.id})[:2]
        self.assertEqual(st, 200)
        self.assertTrue(d["batch"]["reused"].startswith("1 mod was already"), d)


# ---------------------------------------------------------------------------------------------- the scripts
class Scripts(unittest.TestCase):
    def text(self, *path):
        with open(os.path.join(harness.ROOT, *path), encoding="utf-8") as f:
            return f.read()

    def test_two_names_for_two_things(self):
        self.assertEqual(D.mods_hold("x").__class__.__name__, "_GeneratorContextManager")
        self.assertEqual(D.mods_in_use.__code__.co_varnames[:2], ("mods", "inst"))

    def test_add_mods_never_copies_into_the_old_file(self):
        ps = self.text("windows", "add-mods.ps1")
        self.assertIn('Copy-Item -LiteralPath $f -Destination "$to.es-new" -Force', ps)
        self.assertLess(ps.index('-Destination "$to.es-new"'), ps.index('Move-Item -LiteralPath "$to.es-new"'))

    @unittest.skipIf(D.IS_WIN or sys.platform == "darwin", "GNU ls and sed (apply.sh is for Linux)")
    def test_a_second_name_does_not_restart_the_first_server(self):
        cmd = re.search(r"^  '(ls -l .*?; head -c .*?)' sh", self.text("linux", "install.sh"), re.M).group(1)
        d = tempfile.mkdtemp(dir=harness.TMP, prefix="ap-")
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "Resources", "Client"))
        p = os.path.join(d, "Resources", "Client", "a.zip")
        with open(p, "wb") as f:
            f.write(b"x")

        def now():
            return subprocess.run(["sh", "-c", cmd, "sh", d], stdout=subprocess.PIPE).stdout
        before = now()
        self.assertIn(b"a.zip", before)
        os.link(p, os.path.join(d, "second"))
        self.assertEqual(now(), before)
        with open(p, "ab") as f:
            f.write(b"y")
        self.assertNotEqual(now(), before)


# ---------------------------------------------------------------------------------------------- the review's findings
class Hardening(Base):
    def folder(self):
        d = tempfile.mkdtemp(dir=harness.TMP, prefix="hd-")
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def test_a_copy_that_does_not_fit_is_left_to_the_download(self):
        self.install(self.a)
        self.drives(self.b)                         # the file is next to the upload folder, b's mods are not
        tdir = self.folder()
        with mock.patch.object(D, "upload_room_error", lambda n: "Not enough space"):
            self.assertIsNone(D.mod_reuse(self.b, RID, 1, tdir))
        self.assertEqual(os.listdir(tdir), [])
        self.assertTrue(os.path.isfile(self.car(self.a)))
        got = D.mod_reuse(self.b, RID, 1, tdir)     # with room it is taken
        self.assertEqual(got["from"], self.a.id)
        self.assertTrue(os.path.samefile(got["path"], self.car(self.a)))
        D._mod_unstage(got["path"])
        self.assertTrue(os.path.isfile(self.car(self.a)))

    def test_the_link_is_made_without_following_a_symbolic_link(self):
        self.install(self.a)
        seen, real = [], os.link

        def spy(src, dst, **k):
            seen.append(k)
            return real(src, dst, **k)
        with mock.patch.object(D.os, "link", spy):
            self.install(self.b)
        self.assertTrue(seen)
        self.assertTrue(all(k.get("follow_symlinks", True) == D.IS_WIN for k in seen), seen)

    @unittest.skipIf(D.IS_WIN, "symbolic links need a right on Windows; the flag is tested above")
    def test_a_source_that_became_a_symbolic_link_is_not_taken(self):
        self.install(self.a)
        secret = os.path.join(self.folder(), "secret.zip")
        shutil.copyfile(self.car(self.a), secret)   # the same bytes: only the link tells
        os.remove(self.car(self.a))
        os.symlink(secret, self.car(self.a))
        r = D.mod_files()[self.a.id]["car_%d.zip" % RID]
        tdir = self.folder()
        try:
            got = D._mod_stage(self.car(self.a), r, self.b, tdir, "x.zip")
        except OSError:                             # (no hard link to a link here: the copy refuses it)
            got = ""
        self.assertEqual(got, "")
        self.assertEqual(os.listdir(tdir), [])
        self.assertTrue(os.path.isfile(secret))
        self.assertIsNone(D.mod_reuse(self.b, RID, 1, tdir))

    @unittest.skipIf(D.IS_WIN, "owners and groups")
    def test_only_a_file_of_ours_that_nobody_else_can_write(self):
        d = self.folder()
        p = os.path.join(d, "m.zip")
        with open(p, "wb") as f:
            f.write(b"12345")
        os.chmod(p, 0o644)
        self.assertTrue(D._mod_plain(p, 5))
        self.assertFalse(D._mod_plain(p, 6))
        with mock.patch.object(D.os, "getuid", lambda: os.stat(p).st_uid + 1):
            self.assertFalse(D._mod_plain(p, 5), "somebody else's file")
        os.chmod(p, 0o664)                          # group write: fine for our own group
        with mock.patch.object(D.os, "getegid", lambda: os.stat(p).st_gid):
            self.assertTrue(D._mod_plain(p, 5))
        with mock.patch.object(D.os, "getegid", lambda: os.stat(p).st_gid + 1):
            self.assertFalse(D._mod_plain(p, 5), "another group can write (a copy made in the game's folder)")
            os.chmod(p, 0o644)
            self.assertTrue(D._mod_plain(p, 5))
        os.chmod(p, 0o666)
        self.assertFalse(D._mod_plain(p, 5), "everybody can write")

    def test_an_update_that_waits_in_the_other_folder(self):
        self.install(self.a)
        self.install(self.b)
        self.update(self.a, 2)
        self.drives(self.a, self.b)                 # both mods folders on the second drive, the upload folder not
        n = len(self.downloads)
        b = self.update(self.b, 2)
        self.assertEqual(len(self.downloads), n)
        self.assertEqual(len(D.modb_batch_reused(b)), 1)
        self.assertTrue(os.path.samefile(self.car(self.a), self.car(self.b)))
        self.assertEqual(D.mod_repo_info(self.car(self.b))["version_id"], 2)
        self.assertEqual(os.listdir(self.b.DISABLED_DIR), [])
        self.assertEqual(D._MODS_SHARING, set())
        self.assertTrue(self.checked(self.car(self.a)) and self.checked(self.car(self.b)))

    def test_the_file_name_is_noted_when_beamng_sends_none(self):
        self.install(self.a)
        self.no_disposition = True
        self.update(self.a, 2)
        name = "car_%d.zip" % RID
        self.assertEqual(D.mod_files()[self.a.id][name]["dl"], name)
        third = self.server()                       # a new install later gets the same name, not mod_<id>.zip
        got = D.mod_reuse(third, RID, 2, self.folder())
        self.assertEqual(got["name"], name)
        D._mod_unstage(got["path"])


# ---------------------------------------------------------------------------------------------- the owner's own link
class OwnLink(Base):
    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(tempfile.mkdtemp(dir=harness.TMP, prefix="rl-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.alarms = []
        p = mock.patch.object(D.APP.alerts, "raise_", lambda *a, **k: self.alarms.append(a))
        p.start()
        self.addCleanup(p.stop)

    def link(self, name, inst=None):
        """Client becomes a symbolic link to a folder of this name."""
        inst, target = inst or self.a, os.path.join(self.top, name)
        os.makedirs(target, exist_ok=True)
        if os.path.islink(inst.CLIENT_DIR):
            os.unlink(inst.CLIENT_DIR)
        else:
            os.rmdir(inst.CLIENT_DIR)
        self.symlink(target, inst.CLIENT_DIR, True)
        return target

    def symlink(self, target, link, isdir=False):
        try:
            os.symlink(target, link, target_is_directory=isdir)
        except (OSError, NotImplementedError):
            self.skipTest("this account may not make symbolic links")

    def look(self, inst=None):
        D.APP._check_tampering(inst or self.a, {})

    def asked(self):
        return D.mods_folder_view(self.a)["ask"]

    def answer(self, ask, want=200):
        st, d = self.client.call("/api/mods/folder", dict(ask, action="link"), headers={"X-ES-Server": self.a.id})[:2]
        self.assertEqual(st, want, d)

    def test_asked_once_and_remembered(self):
        target = self.link("mine")
        self.look()
        self.look()
        self.assertEqual(self.alarms, [])
        self.assertEqual([t[1] for t in self.told], ["The mods folder is a link"])
        self.assertNotIn(self.top, self.told[0][2], "no path: everybody reads the notifications")
        ask = self.asked()
        self.assertEqual([x["which"] for x in ask], ["Client"])
        self.assertTrue(D._md_same(ask[0]["target"], target))
        self.assertEqual(D.mods_folder_view(self.a, owner=False)["ask"], [])
        self.answer(dict(ask[0], target=ask[0]["target"] + "x"), 409)
        self.answer(ask[0])
        self.assertEqual(self.asked(), [])
        kept = {m["id"]: m for m in json.loads(data_of(D.SERVERS_FILE))["servers"]}
        self.assertEqual(kept[self.a.id]["mods_link_ok"], {"Client": ask[0]["target"]})
        # another target asks again, and an answer for the old one doesn't count
        self.link("other")
        self.look()
        self.assertEqual((len(self.told), len(self.asked()), self.alarms), (2, 1, []))
        self.answer(ask[0], 409)

    def test_only_the_owner_answers(self):
        self.assertEqual(D.perm_group("POST", "/api/mods/folder"), "owner")

    def test_the_mods_work_through_it(self):
        target = self.link("mine")
        self.answer(self.asked()[0])
        self.install(self.b)
        self.install(self.a)                            # taken from the other server, through the link
        self.assertEqual(len(self.downloads), 1)
        self.assertTrue(os.path.isfile(os.path.join(target, "car_%d.zip" % RID)))
        self.action(self.a, "toggle", "car_%d.zip" % RID)
        self.assertTrue(os.path.isfile(self.car(self.a, off=True)))
        self.action(self.a, "toggle", "car_%d.zip" % RID)
        D.use_server(self.a.id)
        self.assertEqual([m["name"] for m in D.list_mods()], ["car_%d.zip" % RID])
        self.assertEqual(D.mods_unused(self.a), {"n": 0, "items": []})
        self.assertEqual(D.mods_place(self.a)["kind"], "link")
        self.look()
        self.assertEqual((self.alarms, [t for t in self.told if "link" in t[1]]), ([], []))

    def test_a_link_to_a_file_stays_an_alarm(self):
        self.link("mine")
        self.answer(self.asked()[0])
        secret = os.path.join(self.top, "secret.zip")
        with open(secret, "wb") as f:
            f.write(b"x")
        self.symlink(secret, os.path.join(self.a.CLIENT_DIR, "car.zip"))
        self.look()
        self.assertEqual(len(self.alarms), 1)
        self.assertIn("car.zip", self.alarms[0][2])

    def test_a_link_into_easyservers_own_folder_stays_an_alarm(self):
        os.rmdir(self.a.CLIENT_DIR)
        self.symlink(D.UPLOAD_TMP, self.a.CLIENT_DIR, True)
        self.look()
        self.assertEqual((len(self.alarms), self.asked(), self.told), (1, [], []))
        self.answer({"which": "Client", "target": os.path.realpath(D.UPLOAD_TMP)}, 409)

    def test_the_old_alarm_is_closed(self):
        target = self.link("mine")
        line = "%s -> %s" % (self.a.CLIENT_DIR, target)
        config = "%s -> /etc/passwd" % self.a.CONFIG
        mine = {"id": "r1", "key": "tamper:" + self.a.id, "sig": line, "count": 1}
        both = {"id": "r2", "key": "tamper:" + self.a.id, "sig": "\n".join(sorted((line, config))), "count": 1}
        with mock.patch.object(D.APP.alerts, "items", [mine, both]), mock.patch.object(D.APP.alerts, "_save", lambda: None):
            self.look()
        self.assertTrue(mine.get("acked"))
        self.assertFalse(both.get("acked"), "it was about another file too")


if __name__ == "__main__":
    unittest.main()
