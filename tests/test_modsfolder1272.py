"""1.27.2: the mods on another drive ("Where the mods are kept" on the Mods page, Windows).

The second "drive" is another temp folder: mods_same_drive, mods_folder_check's look at the drive and, on Linux, the
few Windows calls (a junction, a folder with its own rights) are replaced. On Windows the real junctions and the real
rights are used, only in temp folders. No server runs here, and nothing outside the test folder is touched."""
import io
import itertools
import json
import os
import shutil
import tempfile
import threading
import time
import types
import unittest
import zipfile
from unittest import mock

import harness
from harness import D

_IDS = itertools.count(1)
GB = 1024 ** 3
CLEAN_PATH = D._md_clean_path           # the real one: the Linux tests replace it (their paths have no drive letter)
STEPS = ("_modsdir_save", "_md_mkdir", "_md_copy", "_md_rename", "_md_link", "_md_rmtree", "_md_drop_store")


def plain_path(p):
    """_md_clean_path for paths without a drive letter (Linux)."""
    if not isinstance(p, str) or not os.path.isabs(p):
        raise ValueError("Type the full path of a folder on this computer, like D:\\ or D:\\BeamMP mods.")
    return p


class PowerCut(BaseException):
    """The computer goes off: nothing after this point runs any more."""


def a_zip(text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("vehicles/x/info.json", json.dumps({"n": text}))
    return b.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.client = harness.owner()
        self.top = os.path.realpath(tempfile.mkdtemp(dir=harness.TMP, prefix="md-"))
        self.other, self.third = os.path.join(self.top, "other"), os.path.join(self.top, "third")
        os.mkdir(self.other)
        os.mkdir(self.third)
        self.volume = {"type": 3, "mapped": False, "acls": True}
        change = [(D, "modsdir_ok", lambda: True), (D, "_md_volume", lambda root: dict(self.volume)),
                  (D, "mods_same_drive", self.same_drive), (D, "MODSDIR_TRIES", 1), (D, "MODSDIR_PAUSE", 0),
                  (D, "_md_game_places", lambda: [])]
        if not D.IS_WIN:
            change += [(D, "_md_clean_path", plain_path), (D, "_md_mkdir", os.mkdir), (D, "_md_owned", lambda p: True),
                       (D, "_md_link", os.symlink)]
        for target, name, new in change:
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.told = []
        p = mock.patch.object(D.APP.notifier, "add", lambda *a, **k: self.told.append(a))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(D.use_server, "main")
        self.inst = self.server()

    def same_drive(self, a, b):
        """Each of "other" and "third" is a drive, everything else is the server's drive."""
        def drive(p):
            os.stat(p)
            p = os.path.normcase(os.path.realpath(p))
            return next((d for d in (self.other, self.third)
                         if (p + os.sep).startswith(os.path.normcase(os.path.realpath(d)) + os.sep)), "")
        return drive(a) == drive(b)

    def server(self):
        """A second server with a few mods, and this thread works on it."""
        iid = "md%d" % next(_IDS)
        inst = D.Instance(iid, {"name": "Mods test " + iid})
        for d in (inst.CLIENT_DIR, inst.DISABLED_DIR, inst.QUAR_DIR):
            os.makedirs(d)
        with open(inst.CONFIG, "w", encoding="utf-8") as f:
            f.write('[General]\nName = "x"\nPort = 30899\n')
        with D.LOCK:
            D.INSTANCES[iid] = inst
        self.addCleanup(self.forget, inst)
        D.use_server(iid)
        self.files = {"Client/a.zip": a_zip("a"), "Client/b.zip": a_zip("b" * 5000), "Client/mods.json": b"{}",
                      "Client-disabled/off.zip": a_zip("off"), "Client/notes/read me.txt": b"hello"}
        for rel, data in self.files.items():
            p = os.path.join(inst.RES, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        return inst

    def forget(self, inst):
        with D.LOCK:
            D.INSTANCES.pop(inst.id, None)
        D.MODSDIR_JOBS.pop(inst.id, None)
        D.mods_unlink(inst)
        shutil.rmtree(inst.SERVER_DIR, ignore_errors=True)
        for end in ("", ".tmp"):
            try:
                os.remove(D._modsdir_file(inst.id) + end)
            except OSError:
                pass

    # ---------- looks
    def read(self, inst=None):
        """Every file that can be read in the two mods folders."""
        inst, out = inst or self.inst, {}
        for which in D.MODSDIR_TWO:
            top = os.path.join(inst.RES, which)
            for root, _, names in os.walk(top):
                for n in names:
                    with open(os.path.join(root, n), "rb") as f:
                        out[(which + "/" + os.path.relpath(os.path.join(root, n), top)).replace(os.sep, "/")] = f.read()
        return out

    def tidy(self, inst=None):
        """Nothing half-done is left: the mods are whole, no folder with a helper name, no step in the record."""
        inst = inst or self.inst
        self.assertEqual(self.read(inst), self.files)
        self.assertEqual([n for n in os.listdir(inst.RES) if "easyserver" in n or "kept" in n], [])
        self.assertIsNone(D.modsdir_rec(inst.id)["job"])
        self.assertIsNone(D.mods_start_block(inst))

    def wait(self, inst=None):
        """Until the move (and the tidying up after a start) is over."""
        iid = (inst or self.inst).id
        end = time.time() + 60
        while time.time() < end:
            if not D.mods_moving(iid) and not any(t.name in ("mods-move", "mods-tidy") for t in threading.enumerate()):
                return D.mods_move_view(iid)
            time.sleep(0.01)
        self.fail("the move doesn't end")

    def move(self, to=None, back=False, inst=None):
        D.mods_move_start(inst or self.inst, to, back)
        return self.wait(inst)

    def store(self, inst=None, drive=None):
        return os.path.join(drive or self.other, D.MODSDIR_BASE, (inst or self.inst).id)

    def boot(self):
        """The dashboard starts again."""
        D.MODSDIR_JOBS.clear()
        D.modsdir_boot()
        self.wait()


class GoodWay(Base):
    def test_there_and_on_and_back(self):
        before = [(m["name"], m["enabled"], m["size"]) for m in D.list_mods()]
        r = self.move(self.other)
        self.assertEqual((r["state"], r["left"], r["error"]), ("done", False, ""))
        self.tidy()
        self.assertTrue(D._md_same(D.dir_link(self.inst.CLIENT_DIR), os.path.join(self.store(), "Client")))
        self.assertTrue(D._md_same(D.dir_link(self.inst.DISABLED_DIR), os.path.join(self.store(), "Client-disabled")))
        self.assertEqual([(m["name"], m["enabled"], m["size"]) for m in D.list_mods()], before)
        self.assertEqual((D.mods_place(self.inst)["kind"], D.mods_place(self.inst)["changed"]), ("own", False))
        self.assertEqual(self.told[-1][1], "The mods were moved")
        # on and off, as before
        self.assertTrue(D.set_mod_enabled("off.zip", True))
        self.assertTrue(os.path.isfile(os.path.join(self.store(), "Client", "off.zip")))
        self.assertTrue(D.set_mod_enabled("off.zip", False))
        # to a third drive: the folder on the second one goes
        self.assertEqual(self.move(self.third)["state"], "done")
        self.tidy()
        self.assertEqual(os.listdir(self.other), [])
        self.assertTrue(os.path.isfile(os.path.join(self.store(drive=self.third), "Client", "a.zip")))
        # and home again
        self.assertEqual(self.move(back=True)["state"], "done")
        self.tidy()
        self.assertEqual(D.mods_place(self.inst)["kind"], "home")
        self.assertEqual((os.listdir(self.other), os.listdir(self.third)), ([], []))
        self.assertFalse(os.path.exists(D._modsdir_file(self.inst.id)))
        with self.assertRaisesRegex(ValueError, "in the server folder already"):
            D.mods_move_start(self.inst, None, back=True)

    def test_two_servers_share_the_outer_folder(self):
        first = self.inst
        self.move(self.other)
        second = self.server()
        self.assertEqual(self.move(self.other, inst=second)["state"], "done")
        self.move(back=True, inst=first)
        self.tidy(second)
        self.assertEqual(os.listdir(os.path.join(self.other, D.MODSDIR_BASE)), [second.id])

    def test_another_file_in_our_folder_stays(self):
        self.move(self.other)
        with open(os.path.join(self.store(), "mine.txt"), "w") as f:
            f.write("x")
        self.move(back=True)
        self.tidy()
        self.assertEqual(os.listdir(self.store()), ["mine.txt"])

    def test_cancel(self):
        real = D._md_copy

        def copy(*a, **k):
            self.assertTrue(D.mods_move_cancel(self.inst.id))
            return real(*a, **k)
        with mock.patch.object(D, "_md_copy", copy):
            self.assertEqual(self.move(self.other)["state"], "cancelled")
        self.tidy()
        self.assertEqual(os.listdir(self.other), [])
        self.assertFalse(D.mods_move_cancel(self.inst.id))

    def test_a_mod_that_changes_during_the_copy(self):
        real, seen = D._md_copy, []

        def copy(src, dst, *a, **k):
            sha = real(src, dst, *a, **k)
            if not seen and src.endswith("a.zip"):
                seen.append(src)
                self.files["Client/a.zip"] = a_zip("a newer, longer one")
                with open(src, "wb") as f:
                    f.write(self.files["Client/a.zip"])
                self.files.pop("Client-disabled/off.zip")
                os.remove(os.path.join(self.inst.DISABLED_DIR, "off.zip"))
            return sha
        with mock.patch.object(D, "_md_copy", copy):
            self.assertEqual(self.move(self.other)["state"], "done")
        self.tidy()

    def test_a_bad_copy_is_noticed(self):
        real, n = D._md_hash, itertools.count()
        with mock.patch.object(D, "_md_hash", lambda f, job, w=None: real(f, job, w) + ("x" if next(n) == 1 else "")):
            r = self.move(self.other)
        self.assertEqual(r["state"], "failed")
        self.assertIn("isn't the same as the file", r["error"])
        self.tidy()
        self.assertEqual(os.listdir(self.other), [])


class Refused(Base):
    def no(self, why, path=None):
        with self.assertRaisesRegex(ValueError, why):
            D.mods_move_start(self.inst, self.other if path is None else path)
        self.assertFalse(D.mods_moving(self.inst.id))
        self.assertFalse(D._MODSDIR_BUSY.locked())
        self.tidy()

    def test_the_typed_path(self):
        for bad in ("", "mods", "mods\\x", "D:mods", "\\mods", "/mods", "D:\\a\x00b", "D:\\a\nb", "D:\\a\u202eb", None, 5,
                    "D:\\..\\x", "D:\\a\\.\\b", "D:\\mods.", "D:\\mods \\x", "D:\\a:b", "D:\\a*", "D:\\con", "D:\\NUL.txt",
                    "D:\\" + "x" * 500):
            with self.assertRaisesRegex(ValueError, "Type the full path", msg=repr(bad)):
                CLEAN_PATH(bad)
        for bad in ("\\\\nas\\mods", "//nas/mods", "\\\\?\\D:\\mods", "\\\\.\\D:\\"):
            with self.assertRaisesRegex(ValueError, "network folder", msg=bad):
                CLEAN_PATH(bad)
        with self.assertRaisesRegex(ValueError, "too long"):
            CLEAN_PATH("D:\\" + "x" * 150)
        for typed, good in (("D:", "D:\\"), (" D:\\ ", "D:\\"), ('"D:\\BeamMP mods"', "D:\\BeamMP mods"), ("d:/a//b/", "d:\\a\\b")):
            self.assertEqual(CLEAN_PATH(typed), good)

    def test_the_drive(self):
        for change, why in (({"type": 4}, "network folder"), ({"type": 1}, "isn't there or can't be used"),
                            ({"type": 5}, "isn't there or can't be used"), ({"mapped": True}, "isn't there or can't be used"),
                            ({"acls": False}, "NTFS")):
            with mock.patch.dict(self.volume, change):
                self.no(why)
        with mock.patch.dict(self.volume, {"type": 2}):             # a USB stick: a warning, not a refusal
            self.assertTrue(D.mods_folder_check(self.inst, self.other)["removable"])
        with mock.patch.object(D, "mods_same_drive", lambda a, b: True):
            self.no("same drive")
        with mock.patch.object(D.shutil, "disk_usage", lambda p: types.SimpleNamespace(total=GB, used=0, free=D.UPLOAD_SPARE)):
            self.no("Not enough space there")

    def test_the_folder(self):
        self.no("isn't there", os.path.join(self.other, "missing"))
        a_file = os.path.join(self.other, "file")
        open(a_file, "w").close()
        self.no("isn't there", a_file)
        for name in ("windows", "steamapps", "sub"):
            os.mkdir(os.path.join(self.other, name))
        self.no("inside the server folder", os.path.realpath(D.SERVER_DIR))
        with mock.patch.dict(os.environ, {"SystemRoot": os.path.join(self.other, "windows")}):
            self.no("belongs to Windows", os.path.join(self.other, "windows"))
        self.no("belongs to the game", os.path.join(self.other, "steamapps"))
        with mock.patch.object(D, "_md_game_places", lambda: [os.path.join(self.other, "sub")]):
            self.no("belongs to the game", os.path.join(self.other, "sub"))
        link = os.path.join(self.third, "link")
        D._md_link(self.other, link)
        self.no("goes through a link", link)
        self.no("goes through a link", os.path.join(link, "sub"))
        os.unlink(link)

    def test_the_mods_of_another_server(self):
        first = self.inst
        self.move(self.other)
        mine = self.server()
        for p in (os.path.join(self.other, D.MODSDIR_BASE), self.store(first), os.path.join(self.store(first), "Client")):
            with mock.patch.object(D, "MODSDIR_PATH_MAX", 400), \
                    self.assertRaisesRegex(ValueError, "already holds the mods"):
                D.mods_folder_check(mine, p)

    def test_a_folder_with_our_name_that_is_not_ours(self):
        os.mkdir(os.path.join(self.other, D.MODSDIR_BASE))
        with mock.patch.object(D, "_md_owned", lambda p: False):
            r = self.move(self.other)
        self.assertEqual(r["state"], "failed")
        self.assertIn("EasyServer didn't make", r["error"])
        self.tidy()
        self.assertEqual(os.listdir(os.path.join(self.other, D.MODSDIR_BASE)), [])
        # ours, with a folder of this server's name already in it: that one is never taken over
        os.mkdir(self.store())
        open(os.path.join(self.store(), "theirs.zip"), "w").close()
        self.assertEqual(self.move(self.other)["state"], "done")
        self.tidy()
        self.assertEqual(D.modsdir_rec(self.inst.id)["dir"], self.store() + "-2")
        self.assertEqual(os.listdir(self.store()), ["theirs.zip"])

    def test_a_running_server_and_mods_on_their_way(self):
        for state in ("running", "starting", "unknown"):
            with mock.patch.object(D.ServerManager, "status", lambda s, state=state: {"state": state}):
                self.no("Stop the server first")
        with mock.patch.dict(D.MODB_JOBS, {"x": {"server": self.inst.id, "finished": False}}):
            self.no("being added right now")
        real = D._md_copy
        with mock.patch.object(D.ServerManager, "status", D.ServerManager.status):
            def copy(*a, **k):
                D.ServerManager.status = lambda s: {"state": "running"}     # started with the desktop shortcut meanwhile
                return real(*a, **k)
            with mock.patch.object(D, "_md_copy", copy):
                r = self.move(self.other)
        self.assertIn("was started while the mods were copied", r["error"])
        self.tidy()

    def test_a_link_among_the_mods(self):
        link = os.path.join(self.inst.CLIENT_DIR, "elsewhere")
        D._md_link(self.third, link)
        with self.assertRaisesRegex(ValueError, "link among the mods: elsewhere"):
            D.mods_move_start(self.inst, self.other)
        os.unlink(link)

    def test_not_on_this_system(self):
        with mock.patch.object(D, "modsdir_ok", lambda: False):
            self.no("works on Windows only")


class EveryStep(Base):
    """A failure, or the end of the power, at every single step: no mod is ever lost."""

    def steps(self, at, kind, when):
        """Patches for STEPS. The step number `at` (counted over all of them) fails. kind: an exception class; with
        PowerCut everything after it fails as well. when: before or after the step was done. Gives a counter."""
        seen = types.SimpleNamespace(n=0, hit=False, name="")
        out = []
        for name in STEPS:
            def step(*a, _real=getattr(D, name), _name=name, **k):
                if seen.hit and kind is PowerCut:
                    raise PowerCut()
                i = seen.n
                seen.n += 1
                if i != at or seen.hit:
                    return _real(*a, **k)
                if when == "after":
                    _real(*a, **k)
                elif _name == "_md_copy":                   # half a file is there
                    with open(a[1] + ".es-new", "wb") as f:
                        f.write(b"PK half")
                seen.hit, seen.name = True, _name
                raise kind(*(() if kind is PowerCut else (28, "made up: no space")))
            out.append(mock.patch.object(D, name, step))
        real_un = D._md_unswitch_all

        def unswitch(*a):
            if seen.hit and kind is PowerCut:
                raise PowerCut()
            return real_un(*a)
        out.append(mock.patch.object(D, "_md_unswitch_all", unswitch))
        return seen, out

    def run_move(self, inst, folder, patches):
        for p in patches:
            p.start()
        try:
            return D._md_move(inst, D._md_new_job(), folder)
        finally:
            for p in reversed(patches):
                p.stop()

    def every(self, kind, when, back, gone=False):
        done = False
        hits = set()
        for at in range(400):
            inst = self.server()
            if back:
                self.move(self.other, inst=inst)
            seen, patches = self.steps(at, kind, when)
            what = "%s %s step %d" % (kind.__name__, when, at)
            try:
                self.run_move(inst, "" if back else self.other, patches)
            except (PowerCut, OSError, ValueError):
                self.assertTrue(seen.hit, what)
            done = not seen.hit
            hits.add(seen.name)
            what += " " + seen.name
            if kind is OSError:
                # the same dashboard goes on: the mods are there at once
                self.assertEqual(self.read(inst), self.files, what)
                self.assertIsNone(D.mods_start_block(inst), what)
            if gone:                                        # the drive isn't there at the next start
                os.rename(self.other, self.other + "-away")
            self.boot()
            if gone:
                rec = D.modsdir_rec(inst.id)
                if not D.mods_link_gone(inst):
                    self.assertEqual(self.read(inst), self.files, what)
                else:                                       # already moved: said, and nothing made in its place
                    self.assertTrue(rec["dir"], what)
                    self.assertIn("error", D.mods_start_block(inst) or {}, what)
                os.rename(self.other + "-away", self.other)
                self.boot()
            with self.subTest(what):
                self.tidy(inst)
                if D.mods_place(inst)["kind"] == "home" and kind is PowerCut and not gone:
                    self.assertFalse(os.path.lexists(os.path.join(self.store(inst), "Client")), what)
            self.forget(inst)
            shutil.rmtree(os.path.join(self.other, D.MODSDIR_BASE), ignore_errors=True)
            if done:
                break
        self.assertTrue(done, "the move never came to its end")
        self.assertGreaterEqual(hits, {"_modsdir_save", "_md_copy", "_md_rename", "_md_rmtree"})

    def test_an_error_at_every_step_there(self):
        self.every(OSError, "before", False)

    def test_an_error_after_every_step_there(self):
        self.every(OSError, "after", False)

    def test_an_error_at_every_step_back(self):
        self.every(OSError, "before", True)

    def test_a_power_cut_at_every_step_there(self):
        self.every(PowerCut, "before", False)

    def test_a_power_cut_after_every_step_there(self):
        self.every(PowerCut, "after", False)

    def test_a_power_cut_at_every_step_back(self):
        self.every(PowerCut, "before", True)

    def test_a_power_cut_after_every_step_back(self):
        self.every(PowerCut, "after", True)

    def test_a_power_cut_and_then_the_drive_is_gone(self):
        self.every(PowerCut, "after", False, gone=True)

    def cut_between_the_two_names(self):
        """The old folder has its other name and the link isn't made yet."""
        patches = [mock.patch.object(D, "_md_link", mock.Mock(side_effect=PowerCut)),
                   mock.patch.object(D, "_md_unswitch_all", mock.Mock(side_effect=PowerCut))]
        with self.assertRaises(PowerCut):
            self.run_move(self.inst, self.other, patches)
        self.assertFalse(os.path.lexists(self.inst.CLIENT_DIR))

    def test_nothing_hides_the_mods_meanwhile(self):
        self.cut_between_the_two_names()
        D.ensure_dirs()
        self.assertFalse(os.path.lexists(self.inst.CLIENT_DIR), "an empty folder would hide them")
        self.assertIn("stopped half-way", D.mods_start_block(self.inst)["error"])
        self.assertIn("stopped half-way", D.mods_folder_view(self.inst)["trouble"])
        with self.assertRaisesRegex(ValueError, "stopped half-way"):
            D.mods_move_start(self.inst, self.other)
        self.boot()
        self.tidy()

    def test_a_folder_that_the_server_made_meanwhile(self):
        self.cut_between_the_two_names()
        os.mkdir(self.inst.CLIENT_DIR)
        new = a_zip("new")                              # made once: the zip holds the time, in steps of two seconds
        for name, data in (("mods.json", b"[]"), ("new.zip", new)):
            with open(os.path.join(self.inst.CLIENT_DIR, name), "wb") as f:
                f.write(data)
        self.files["Client/new.zip"] = new
        got = self.boot() or self.read()
        self.assertEqual(sorted(got), sorted(self.files))
        self.tidy()

    def test_two_different_mods_with_one_name_are_both_kept(self):
        self.cut_between_the_two_names()
        os.mkdir(self.inst.CLIENT_DIR)
        with open(os.path.join(self.inst.CLIENT_DIR, "a.zip"), "wb") as f:
            f.write(b"another a.zip")
        self.boot()
        self.assertEqual(self.read(), self.files)
        with open(os.path.join(self.inst.CLIENT_DIR + ".kept", "a.zip"), "rb") as f:
            self.assertEqual(f.read(), b"another a.zip")

    def test_old_files_that_a_program_holds_open(self):
        real = D._md_rmtree
        with mock.patch.object(D, "_md_rmtree", lambda p: False if p.endswith(D.MODSDIR_OLD) else real(p)):
            r = self.move(self.other)
            self.assertEqual((r["state"], r["left"]), ("done", True))
            self.assertEqual(self.read(), self.files)
            self.assertIsNone(D.mods_start_block(self.inst), "the server may start")
            self.assertIn("program has them open", self.move(back=True)["error"])
        self.boot()
        self.tidy()


class OldFilesLeft(Base):
    """A move that couldn't delete the old files yet (a program has them open)."""

    def held(self):
        real = D._md_rmtree
        return mock.patch.object(D, "_md_rmtree", lambda p: False if p.endswith(D.MODSDIR_OLD) else real(p))

    def test_the_tools_mod_still_goes_in(self):
        with self.held(), mock.patch.object(D, "tools_wanted", lambda t: True), \
                mock.patch.object(D, "tools_mod_bytes", lambda: b"PK made up"):
            self.assertTrue(self.move(self.other)["left"])
            self.assertEqual(D.ensure_tools_mod(self.inst), "added")
            self.assertEqual(D.ensure_tools_mod(self.inst), "")

    def test_the_monitor_tries_again(self):
        self.addCleanup(setattr, D.APP, "modsdir_next", 0)
        with self.held():
            self.assertTrue(self.move(self.other)["left"])
            D.APP.modsdir_next = 0
            D.APP.modsdir_tick()
            self.wait()
            self.assertTrue(D._md_old_left(self.inst), "still open")
        D.APP.modsdir_next = 0
        D.APP.modsdir_tick()
        self.wait()
        self.assertFalse(D._md_old_left(self.inst))
        self.assertIsNone(D.modsdir_rec(self.inst.id)["job"])
        self.assertEqual(self.read(), self.files)

    def test_a_new_empty_folder_does_not_leave_the_step_open(self):
        with self.held():
            self.assertTrue(self.move(self.other)["left"])
        os.rename(self.other, self.other + "-away")             # the drive dies
        D.mods_folder_fresh(self.inst)
        rec = D.modsdir_rec(self.inst.id)
        self.assertEqual((rec["dir"], rec["job"]), ("", None))
        self.assertFalse(D._md_old_left(self.inst), "the old files have their name back: they may be the last copies")
        self.assertEqual(self.read(), self.files)
        self.assertIsNone(D.mods_start_block(self.inst))
        self.assertEqual(D.mods_place(self.inst)["kind"], "home")
        self.assertEqual(self.move(self.third)["state"], "done")    # and the next move is not stuck for ever
        self.tidy()


class DriveGone(Base):
    def setUp(self):
        super().setUp()
        self.move(self.other)
        self.away = self.other + "-away"
        os.rename(self.other, self.away)

    def come_back(self):
        os.rename(self.away, self.other)

    def test_it_says_so_and_hides_nothing(self):
        self.assertIn("error", D.mods_gone(self.inst))
        self.assertNotIn(self.top, D.mods_gone(self.inst)["error"], "no folder in a text that every account sees")
        self.assertEqual(D.list_mods(), [])
        self.assertEqual((D.mods_storage(self.inst, [])["free"], D.mods_storage(self.inst, [])["total"]), (None, None))
        D.ensure_dirs()
        self.boot()
        self.assertEqual(D.ensure_tools_mod(self.inst), "")
        with mock.patch.dict(self.inst.meta, {"light_maps": True, "parked_maps": ["off.zip"]}):
            self.assertEqual(D.light_sync(self.inst, "gridmap_v2"), [])
            self.assertEqual(self.inst.meta["parked_maps"], ["off.zip"])
        for t in (None, self.third):
            with self.assertRaisesRegex(ValueError, "isn't there"):
                D.mods_move_start(self.inst, t, back=t is None)
        self.assertFalse(os.path.exists(self.other))
        self.come_back()
        self.tidy()

    def test_start(self):
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.subprocess, "Popen") as popen:
            for what in ("start", "restart"):
                r = D.ServerManager.real_action(self.inst.server, what)
                self.assertFalse(r["ok"])
                self.assertIn("isn't there", r["msg"])
            D.APP.win_autostart(self.inst, 0)
        self.assertFalse(popen.called)
        self.assertEqual(self.told[-1][1], "The server can't start")
        self.come_back()
        started = []
        with mock.patch.object(D.ServerManager, "_win_start", lambda s: started.append(s.inst.id)):
            D.APP.win_autostart(self.inst, 0)
        self.assertEqual(started, [self.inst.id])

    def test_health(self):
        with mock.patch.object(D, "internet_ok", lambda: False), mock.patch.object(D, "public_ip", lambda: ""), \
                mock.patch.object(D, "tcp_open", lambda *a, **k: False):
            checks = {c["id"]: c for c in D.health_report()["checks"]}
            self.assertEqual((checks["mods_folder"]["state"], checks["mods_folder"]["go"]), ("fail", "mods"))
            self.assertNotIn(self.top, json.dumps(checks["mods_folder"]))
            self.come_back()
            checks = {c["id"]: c for c in D.health_report()["checks"]}
        self.assertNotIn("mods_folder", checks)
        self.assertIn("disk_mods", checks)
        D.HEALTH_LAST.pop(self.inst.id, None)

    def test_backups(self):
        with self.assertRaisesRegex(RuntimeError, "isn't there"):
            D.build_export(os.path.join(self.top, "x.zip"), True)
        asked = []
        cut = []
        with mock.patch.object(D, "INSTANCES", {"main": D.INSTANCES["main"], self.inst.id: self.inst}), \
                mock.patch.object(D, "make_backup", lambda inst, mods, **k: asked.append((inst.id, bool(mods), k)) or inst.id), \
                mock.patch.object(D.APP.settings, "get", lambda k, *a: None):
            made, errors = D.APP.run_backups(True, cut)
        self.assertEqual(asked, [("main", True, {}), (self.inst.id, False, {"keep_mods": True})])
        self.assertEqual((len(made), len(errors), cut), (2, 0, [self.inst.name]))
        # a notice of its own, a whole sentence, and not "Backup failed"
        titles = [t[1] for t in self.told]
        self.assertEqual((titles.count("Backup made without the mods"), titles[-1]), (1, "Backup made without the mods"))
        self.assertNotIn("Backup failed", titles)
        self.assertIn(self.inst.name, self.told[-1][2])
        self.assertNotIn("disk", self.told[-1][2])

    def test_back_up_now_says_it_and_does_not_fail(self):
        with mock.patch.object(D, "INSTANCES", {"main": D.INSTANCES["main"], self.inst.id: self.inst}), \
                mock.patch.object(D, "make_backup", lambda inst, mods, **k: inst.id):
            st, d = self.client.call("/api/backups/now", {"mods": True}, headers={"X-ES-Server": self.inst.id})[:2]
        self.assertEqual(st, 200, d)
        self.assertIn("weren't saved", d["note"])
        self.assertIn(self.inst.name, d["note"])

    def test_the_last_copies_of_the_mods_are_not_deleted(self):
        # the drive is gone for a week: seven nights of backups without mods must not push the last one with mods out
        bdir = os.path.join(self.top, "backups")
        os.mkdir(bdir)
        iid, t0 = self.inst.id, int(time.time()) - 30 * 86400
        for i in range(1, 9):
            p = os.path.join(bdir, "%s-2026010%d-0300%s.zip" % (iid, i, "-mods" if i == 1 else ""))
            with open(p, "wb") as f:
                f.write(b"PK")
            os.utime(p, (t0 + i * 86400, t0 + i * 86400))
        def export(path, mods, games=True):
            with open(path, "wb") as f:
                f.write(b"PK")
        with mock.patch.object(D, "BACKUP_DIR", bdir), mock.patch.object(D, "build_export", export):
            D.make_backup(self.inst, False, keep_mods=True)
        left = sorted(os.listdir(bdir))
        self.assertIn("%s-20260101-0300-mods.zip" % iid, left)
        self.assertNotIn("%s-20260102-0300.zip" % iid, left)
        self.assertEqual(len(left), D.BACKUP_KEEP + 1)
        with mock.patch.object(D, "BACKUP_DIR", bdir), mock.patch.object(D, "build_export", export):
            D.make_backup(self.inst, False)                 # as always when the mods can be read
        self.assertNotIn("%s-20260101-0300-mods.zip" % iid, os.listdir(bdir))

    def test_the_web_page(self):
        h = {"X-ES-Server": self.inst.id}
        st, d = self.client.call("/api/mods", headers=h)[:2]
        self.assertEqual((st, d["mods"], d["folder"]["gone"], d["folder"]["kind"]), (200, [], True, "own"))
        self.assertTrue(d["folder"]["trouble"])
        for path, body in (("/api/mods/light", {"on": True}), ("/api/mods/action", {"action": "delete", "name": "a.zip"})):
            self.assertEqual(self.client.call(path, body, headers=h)[0], 409, path)
        st, d = self.client.call("/api/mods/upload?name=z.zip", method="PUT", raw=a_zip("z"),
                                 headers=dict(h, **{"Content-Type": "application/zip"}))[:2]
        self.assertEqual(st, 409, d)
        # a new, empty folder: only when the owner asks for it, and the mods on the other drive stay
        st, d = self.client.call("/api/mods/folder", {"action": "fresh"}, headers=h)[:2]
        self.assertEqual(st, 200, d)
        self.assertEqual((D.mods_place(self.inst)["kind"], self.read()), ("home", {}))
        self.come_back()
        self.assertTrue(os.path.isfile(os.path.join(self.store(), "Client", "a.zip")))
        self.assertEqual(self.client.call("/api/mods/folder", {"action": "fresh"}, headers=h)[0], 400)


class Web(Base):
    def call(self, body=None):
        return self.client.call("/api/mods/folder", body, headers={"X-ES-Server": self.inst.id})[:2]

    def test_move_and_back(self):
        st, d = self.call()
        self.assertEqual((st, d["job"], d["folder"]["kind"], d["folder"]["can"]), (200, None, "home", True))
        st, d = self.call({"action": "move", "path": self.other})
        self.assertEqual(st, 200, d)
        self.wait()
        st, d = self.call()
        self.assertEqual((d["job"]["state"], d["folder"]["kind"], d["folder"]["path"]), ("done", "own", self.store()))
        self.assertEqual(self.call({"action": "cancel"})[0], 409)
        self.assertEqual(self.call({"action": "back"})[0], 200)
        self.wait()
        self.tidy()

    def test_refusals(self):
        with mock.patch.dict(self.volume, {"type": 2}):
            st, d = self.call({"action": "move", "path": self.other})
            self.assertEqual((st, d["removable"]), (409, True))
            self.tidy()
            self.assertEqual(self.call({"action": "move", "path": self.other, "sure": True})[0], 200)
            self.wait()
        self.assertEqual(D.mods_place(self.inst)["kind"], "own")
        for body in ({"action": "move", "path": os.path.join(self.third, "no")}, {"action": "move"}, {"action": "x"}, {}):
            self.assertEqual(self.call(body)[0], 400, body)

    def test_only_the_owner(self):
        self.assertIn("/api/mods/folder", D.OWNER_WRITE)
        self.assertIn("/api/mods/folder", D.OWNER_GET)
        self.assertEqual((D.perm_group("GET", "/api/mods/folder"), D.perm_group("POST", "/api/mods/folder")), ("owner", "owner"))
        self.assertEqual(D.mods_folder_view(self.inst, owner=False)["path"], "")
        self.assertIn("/api/mods/folder", D.ACTION_LABELS)

    def test_nothing_is_changed_during_a_move(self):
        job = D._md_new_job()
        with mock.patch.dict(D.MODSDIR_JOBS, {self.inst.id: job}):
            st, d = self.client.call("/api/mods/light", {"on": True}, headers={"X-ES-Server": self.inst.id})[:2]
            self.assertEqual(st, 409)
            self.assertIn("being moved", d["error"])
            self.assertFalse(D.set_mod_enabled("a.zip", False))
            self.assertIn("being moved", D.mods_start_block(self.inst)["error"])
            job.update(state="switch")
            self.assertFalse(D.mods_move_cancel(self.inst.id))


class Deleting(Base):
    def delete(self, inst):
        """What post_servers_delete does with the mods on Windows."""
        place, rec = D.mods_place(inst), D.modsdir_rec(inst.id)
        D.mods_unlink(inst)
        shutil.rmtree(inst.SERVER_DIR)
        return D.mods_folder_deleted(inst.id, place, rec)

    def test_our_folder_goes_too(self):
        self.move(self.other)
        self.assertEqual(self.delete(self.inst), "")
        self.assertEqual(os.listdir(self.other), [])
        self.assertFalse(os.path.exists(D._modsdir_file(self.inst.id)))

    def test_a_folder_linked_by_hand_stays(self):
        mine = os.path.join(self.other, "mine")
        shutil.move(self.inst.CLIENT_DIR, mine)
        D._md_link(mine, self.inst.CLIENT_DIR)
        self.assertTrue(D._md_same(self.delete(self.inst), mine))
        self.assertTrue(os.path.isfile(os.path.join(mine, "a.zip")))

    def test_a_folder_with_another_word_in_it_stays(self):
        self.move(self.other)
        with open(os.path.join(self.store(), D.MODSDIR_MARK), "w") as f:
            json.dump({"token": "0" * 32}, f)
        self.assertIn("isn't the one EasyServer made", D.mods_start_block(self.inst)["error"])
        self.assertTrue(D._md_same(self.delete(self.inst), self.store()))
        self.assertTrue(os.path.isfile(os.path.join(self.store(), "Client", "a.zip")))

    def test_the_drive_is_not_there(self):
        self.move(self.other)
        os.rename(self.other, self.other + "-away")
        self.assertTrue(D._md_same(self.delete(self.inst), self.store()))
        self.assertTrue(os.path.isfile(os.path.join(self.other + "-away", D.MODSDIR_BASE, self.inst.id, "Client", "a.zip")))

    def test_never_through_a_link(self):
        keep = os.path.join(self.third, "keep.zip")
        open(keep, "w").close()
        self.move(self.other)
        D._md_link(self.third, os.path.join(self.store(), "Client", "out"))
        self.assertEqual(self.delete(self.inst), "")
        self.assertTrue(os.path.isfile(keep))
        self.assertEqual(os.listdir(self.other), [])

    @unittest.skipUnless(D.IS_WIN, "on Linux the root helper deletes the folder")
    def test_the_route(self):
        self.move(self.other)
        st, d = self.client.call("/api/servers/delete", {"id": self.inst.id, "confirm": self.inst.name})[:2]
        self.assertEqual((st, d["note"]), (200, "%s was deleted." % self.inst.name), d)
        self.assertFalse(os.path.exists(self.inst.SERVER_DIR))
        self.assertEqual(os.listdir(self.other), [])


class LinkedByHand(Base):
    def setUp(self):
        super().setUp()
        self.mine = os.path.join(self.other, "mine")
        shutil.move(self.inst.CLIENT_DIR, self.mine)
        D._md_link(self.mine, self.inst.CLIENT_DIR)

    def test_everything_works_across_the_drives(self):
        self.assertEqual(D.mods_place(self.inst)["kind"], "link")
        self.assertIsNone(D.mods_start_block(self.inst))
        self.assertEqual(sorted(m["name"] for m in D.list_mods()), ["a.zip", "b.zip", "off.zip"])
        with mock.patch.object(D.shutil, "move", mock.Mock(side_effect=AssertionError("not safe across drives"))):
            self.assertTrue(D.set_mod_enabled("a.zip", False))
            self.assertTrue(os.path.isfile(os.path.join(self.inst.DISABLED_DIR, "a.zip")))
            self.assertFalse(os.path.exists(os.path.join(self.mine, "a.zip")))
            self.assertTrue(D.set_mod_enabled("a.zip", True))
        self.assertEqual(self.read(), self.files)
        h = {"X-ES-Server": self.inst.id}
        st, d = self.client.call("/api/mods/upload?name=up.zip", method="PUT", raw=a_zip("up"),
                                 headers=dict(h, **{"Content-Type": "application/zip"}))[:2]
        self.assertEqual(st, 200, d)
        self.assertTrue(os.path.isfile(os.path.join(self.mine, "up.zip")))
        self.assertEqual(self.client.call("/api/mods/action", {"action": "toggle", "name": "up.zip"}, headers=h)[0], 200)
        self.assertTrue(os.path.isfile(os.path.join(self.inst.DISABLED_DIR, "up.zip")))
        self.assertEqual(self.client.call("/api/mods/action", {"action": "delete", "name": "up.zip"}, headers=h)[0], 200)
        self.assertEqual(self.read(), self.files)

    def test_an_upload_that_fails_keeps_the_turned_off_copy(self):
        h = {"X-ES-Server": self.inst.id, "Content-Type": "application/zip"}
        with mock.patch.object(D, "mod_move", mock.Mock(side_effect=OSError(28, "made up: no space"))):
            st = self.client.call("/api/mods/upload?name=off.zip", method="PUT", raw=a_zip("new"), headers=h)[0]
        self.assertNotEqual(st, 200)
        self.assertEqual(self.read(), self.files)               # the old copy is still there, nothing half-written
        # and when it works, the new one takes the place of the turned-off one
        st = self.client.call("/api/mods/upload?name=off.zip", method="PUT", raw=a_zip("new"), headers=h)[0]
        self.assertEqual(st, 200)
        self.assertFalse(os.path.exists(os.path.join(self.inst.DISABLED_DIR, "off.zip")))
        self.assertTrue(os.path.isfile(os.path.join(self.mine, "off.zip")))

    def test_the_free_space_of_the_right_drive(self):
        asked = []

        def usage(p):
            asked.append(os.path.normcase(str(p)))
            full = D._md_same(p, self.mine)
            return types.SimpleNamespace(total=100 * GB, used=0, free=GB if full else 50 * GB)
        with mock.patch.object(D.shutil, "disk_usage", usage):
            self.assertEqual(D.mods_storage(self.inst, [])["free"], GB)
            self.assertEqual(D.modb_free(), GB)
            self.assertIn("Not enough space", D.upload_room_error(GB))
            self.assertEqual(D.migrate_free_space(self.inst), GB)
        self.assertIn(os.path.normcase(self.mine), asked)

    def test_moving_them_back_leaves_the_folder(self):
        r = self.move(back=True)
        self.assertEqual((r["state"], D._md_same(r["kept"], self.mine)), ("done", True))
        self.tidy()
        self.assertTrue(os.path.isfile(os.path.join(self.mine, "a.zip")))

    def test_a_copy_that_stops_half_way(self):
        src, dst = os.path.join(self.mine, "a.zip"), os.path.join(self.inst.DISABLED_DIR, "a.zip")

        def half(a, b, **k):
            with open(b, "wb") as f:
                f.write(b"PK half")
            raise OSError(28, "made up: no space")
        with mock.patch.object(D.shutil, "copy2", half), self.assertRaises(OSError):
            D.mod_move(src, dst)
        self.assertEqual(self.read(), self.files)
        # the copy worked, but the old file can't be deleted: never the same mod twice
        real = os.unlink

        def held(p, **k):
            if D._md_same(p, src):
                raise PermissionError(13, "made up: open in a program")
            return real(p, **k)
        with mock.patch.object(D.os, "unlink", held), self.assertRaises(PermissionError):
            D.mod_move(src, dst)
        self.assertEqual(self.read(), self.files)


class NotUsed(Base):
    def test_named_once_with_the_reason(self):
        c = self.inst.CLIENT_DIR
        self.assertEqual(D.mods_unused(self.inst), {"n": 0, "items": []})        # "notes" holds no .zip
        for n in ("map.zip.lnk", "car.rar", "big.7z", "readme.txt"):
            open(os.path.join(c, n), "w").close()
        os.makedirs(os.path.join(c, "pack", "inner"))
        open(os.path.join(c, "pack", "inner", "m.zip"), "w").close()
        open(os.path.join(self.third, "t.zip"), "w").close()
        D._md_link(self.third, os.path.join(c, "linked"))
        got = D.mods_unused(self.inst)
        self.assertEqual({x["name"]: x["kind"] for x in got["items"]},
                         {"map.zip.lnk": "shortcut", "car.rar": "archive", "big.7z": "archive", "pack": "folder", "linked": "link"})
        self.assertEqual(got["n"], 5)
        for i in range(3):
            open(os.path.join(c, "x%d.rar" % i), "w").close()
        got = D.mods_unused(self.inst)
        self.assertEqual((got["n"], len(got["items"])), (8, 5))
        self.assertEqual(sorted(m["name"] for m in D.list_mods()), ["a.zip", "b.zip", "off.zip"], "still not followed")
        st, d = self.client.call("/api/mods", headers={"X-ES-Server": self.inst.id})[:2]
        self.assertEqual((st, d["unused"]["n"]), (200, 8))
        os.unlink(os.path.join(c, "linked"))

    @unittest.skipIf(D.IS_WIN, "links to files need extra rights on Windows")
    def test_a_zip_that_is_a_link(self):
        real = os.path.join(self.third, "real.zip")
        open(real, "w").close()
        os.symlink(real, os.path.join(self.inst.CLIENT_DIR, "car.zip"))
        self.assertEqual(D.mods_unused(self.inst)["items"], [{"name": "car.zip", "kind": "link"}])


@unittest.skipUnless(D.IS_WIN, "Windows only")
class WhileSomethingWrites(Base):
    """An upload, an import or a backup with mods keeps a move from starting; a move that began stops them."""

    def put(self, name, data):
        return self.client.call("/api/mods/upload?name=%s" % name, method="PUT", raw=data,
                                headers={"X-ES-Server": self.inst.id, "Content-Type": "application/zip"})[:2]

    def begins_during_the_scan(self):
        """modscan.scan, and after it the move of the mods begins (as if it began while the file came in)."""
        real = D.modscan.scan

        def scan(p, *a, **k):
            r = real(p, *a, **k)
            D.MODSDIR_JOBS[self.inst.id] = D._md_new_job()
            return r
        return mock.patch.object(D.modscan, "scan", scan)

    def test_a_move_waits_for_a_writer(self):
        with D.mods_busy(self.inst.id):
            with self.assertRaisesRegex(ValueError, "being added or saved"):
                D.mods_move_start(self.inst, self.other)
        self.assertNotIn(self.inst.id, D.MODSDIR_JOBS)
        self.assertFalse(D._MODSDIR_BUSY.locked())
        self.assertNotIn(self.inst.id, D.MODS_USERS)
        self.assertEqual(self.move(self.other)["state"], "done")

    def test_the_count_goes_down_after_an_error_too(self):
        with self.assertRaises(KeyError), D.mods_busy(self.inst.id):
            with D.mods_busy(self.inst.id):
                self.assertEqual(D.MODS_USERS[self.inst.id], 2)
            self.assertEqual(D.MODS_USERS[self.inst.id], 1)
            raise KeyError
        self.assertNotIn(self.inst.id, D.MODS_USERS)

    def test_a_backup_with_mods_counts(self):
        seen = []
        with mock.patch.object(D, "_build_export", lambda *a: seen.append(D.MODS_USERS.get(self.inst.id))):
            D.build_export(os.path.join(self.top, "x.zip"), True)
            D.build_export(os.path.join(self.top, "x.zip"), False)
        self.assertEqual(seen, [1, None])
        self.assertNotIn(self.inst.id, D.MODS_USERS)

    def test_an_upload_while_a_move_begins(self):
        with self.begins_during_the_scan():
            st, d = self.put("off.zip", a_zip("new"))
        self.assertEqual(st, 409, d)
        self.assertIn("being moved", d["error"])
        self.assertEqual(self.read(), self.files)               # nothing written, the turned-off copy is still there
        self.assertNotIn(self.inst.id, D.MODS_USERS)

    def test_an_import_while_a_move_begins(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("modpack.json", "{}")
            z.writestr("mods/n1.zip", a_zip("1"))
            z.writestr("mods/n2.zip", a_zip("2"))
        with self.begins_during_the_scan():
            st, d = self.client.call("/api/import?settings=0", method="PUT", raw=buf.getvalue(),
                                     headers={"X-ES-Server": self.inst.id, "Content-Type": "application/zip"})[:2]
        self.assertEqual(st, 200, d)
        self.assertEqual(d["report"]["mods_added"], [])
        self.assertTrue(any("rest of the mods" in x for x in d["report"]["skipped"]), d)
        self.assertEqual(self.read(), self.files)
        self.assertNotIn(self.inst.id, D.MODS_USERS)


class RealWindows(unittest.TestCase):
    """The Windows calls themselves, in a temp folder."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(dir=harness.TMP, prefix="mw-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_folder_with_its_own_rights(self):
        p = os.path.join(self.tmp, "EasyServer mods")
        D._md_mkdir(p)
        with self.assertRaises(FileExistsError):
            D._md_mkdir(p)
        self.assertTrue(D._md_owned(p))
        with open(os.path.join(p, "x.txt"), "w") as f:
            f.write("x")
        with open(os.path.join(p, "x.txt")) as f:
            self.assertEqual(f.read(), "x")

    def test_a_junction(self):
        target, link = os.path.join(self.tmp, "target"), os.path.join(self.tmp, "link")
        os.mkdir(target)
        open(os.path.join(target, "a.zip"), "w").close()
        D._md_link(target, link)
        self.assertTrue(D._md_same(D.dir_link(link), target))
        self.assertEqual(os.listdir(link), ["a.zip"])
        self.assertTrue(D._md_rmtree(link))
        self.assertEqual(os.listdir(target), ["a.zip"])
        D._md_link(target, link)
        os.rename(target, target + "2")
        self.assertFalse(os.path.isdir(link))
        self.assertTrue(D.dir_link(link))
        with self.assertRaises(OSError):
            os.makedirs(link, exist_ok=True)                # never a new folder in its place
        os.unlink(link)

    def test_the_drive_of_the_temp_folder(self):
        v = D._md_volume(os.path.splitdrive(self.tmp)[0] + "\\")
        self.assertIn(v["type"], (2, 3))
        self.assertTrue(v["acls"])


if __name__ == "__main__":
    unittest.main()
