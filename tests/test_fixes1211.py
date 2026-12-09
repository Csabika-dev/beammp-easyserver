"""1.21.1: the fixes from the testing round of 1 Dec 2026 (data written by hand, edge cases of 1.19-1.21)."""
import json
import os
import tempfile
import unittest
from unittest import mock

import harness
from harness import D


class DamagedJson(unittest.TestCase):
    def setUp(self):
        harness.owner()
        self.dir = tempfile.mkdtemp(prefix="es-json-")

    def path(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_a_bom_is_read(self):
        p = self.path("a.json", b"\xef\xbb\xbf" + json.dumps({"servers": [{"id": "main"}]}).encode())
        self.assertEqual(D.read_json(p, {}, keep=True), {"servers": [{"id": "main"}]})
        self.assertTrue(os.path.exists(p))

    def test_damaged_is_moved_aside_only_with_keep(self):
        p = self.path("b.json", b"\x00\x01garbage{")
        self.assertEqual(D.read_json(p, {}), {})
        self.assertTrue(os.path.exists(p), "a plain read never moves a file")
        n = len(D.DAMAGED_JSON)
        self.assertEqual(D.read_json(p, {"x": 1}, keep=True), {"x": 1})
        self.assertFalse(os.path.exists(p))
        with open(os.path.join(self.dir, "b.damaged.json"), "rb") as f:
            self.assertEqual(f.read(), b"\x00\x01garbage{")
        self.assertEqual(D.DAMAGED_JSON[n:], [("b.json", "b.damaged.json")])

    def test_over_4_mb_is_damaged(self):
        p = self.path("c.json", b'{"a": "' + b"x" * (4 * 1024 * 1024) + b'"}')
        self.assertEqual(D.read_json(p, None, keep=True), None)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "c.damaged.json")))

    def test_servers_json_damaged_while_running_is_saved_again_from_memory(self):
        D.set_server_meta("main", fix1211_probe=7)
        self.addCleanup(D.set_server_meta, "main", fix1211_probe=None)
        with open(D.SERVERS_FILE, "rb") as f:
            good = f.read()
        with open(D.SERVERS_FILE, "wb") as f:
            f.write(good[: len(good) // 2])            # cut in half
        notes = []
        with mock.patch.object(D.APP.notifier, "add", lambda *a, **k: notes.append(a)):
            D.load_servers()
        self.assertEqual(D.INSTANCES["main"].meta.get("fix1211_probe"), 7)
        with open(D.SERVERS_FILE, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["servers"][0].get("fix1211_probe"), 7)
        damaged = os.path.join(os.path.dirname(D.SERVERS_FILE), "servers.damaged.json")
        self.addCleanup(lambda: os.path.exists(damaged) and os.remove(damaged))
        self.assertTrue(os.path.exists(damaged))
        self.assertEqual(notes[0][1], "servers.json couldn't be read")


class SaveErrors(unittest.TestCase):
    def setUp(self):
        harness.owner()
        D.use_server("main")
        self.stats = D.INSTANCES["main"].STATS_DIR
        for name in ("events.log", "challenges.tsv"):
            p = os.path.join(self.stats, name)
            old = open(p, "rb").read() if os.path.exists(p) else None
            self.addCleanup(lambda p=p, old=old: (open(p, "wb").write(old) if old is not None else
                                                  (os.path.exists(p) and os.remove(p))))

    def test_shown_until_the_file_is_saved_again(self):
        t = D.now() - 30
        with open(os.path.join(self.stats, "events.log"), "a", encoding="utf-8") as f:
            f.write('{"t":%d,"ev":"saveerror","file":"challenges.tsv"}\n{"t":%d,"ev":"saveerror","file":"x.tsv"}\n' % (t, t))
        self.assertEqual(D.save_errors(("challenges.tsv", "wallet.tsv")), ["challenges.tsv"])
        p = os.path.join(self.stats, "challenges.tsv")
        with open(p, "w") as f:
            f.write("#v\t1\n")
        os.utime(p, (t + 10, t + 10))
        self.assertEqual(D.save_errors(("challenges.tsv",)), [])


class Guests(unittest.TestCase):
    def test_no_credits_cars_or_titles_for_a_guest_name(self):
        c = harness.owner()
        for body in ({"action": "give", "name": "guest4821", "amount": 50}, {"action": "car", "name": "Guest12", "model": "pickup"},
                     {"action": "move", "name": "Bob", "to": "guest77"}):
            st, r, _ = c.call("/api/money/op", body)
            self.assertEqual((st, r.get("error")), (400, "Guests can't have credits, cars or titles."), body)

    def test_remove_only_what_the_player_has(self):
        c = harness.owner()
        D.use_server("main")
        p = os.path.join(D.INSTANCES["main"].STATS_DIR, "cosmetics.tsv")
        ops = os.path.join(D.INSTANCES["main"].STATS_DIR, "walletops.tsv")
        wallet = os.path.join(D.INSTANCES["main"].STATS_DIR, "wallet.tsv")
        for f in (p, ops, wallet):
            old = open(f, "rb").read() if os.path.exists(f) else None
            self.addCleanup(lambda f=f, old=old: open(f, "wb").write(old) if old is not None else (os.path.exists(f) and os.remove(f)))
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write("#v\t1\no\tBob\ttitle\tchampion\t1\t0\tgift\no\tBob\tcolour\tf\t1\t0\tgift\n#end\n")
        with open(wallet, "w", encoding="utf-8", newline="") as f:
            f.write(chr(10).join(("#v" + chr(9) + "1", "#ops" + chr(9) + "0", "#end", "")))
        rows = {x["name"]: (x["owned_titles"], x["owned_colours"]) for x in c.call("/api/money/players")[1]["players"]}
        self.assertEqual(rows["Bob"], (["champion"], ["f"]))
        self.assertEqual(c.call("/api/money/op", {"action": "untitle", "name": "Ann", "item": "champion"})[:2],
                         (400, {"ok": False, "error": "Which title?"}))
        self.assertEqual(c.call("/api/money/op", {"action": "uncolour", "name": "Bob", "item": "6"})[1].get("error"), "Which colour?")
        self.assertEqual(c.call("/api/money/op", {"action": "untitle", "name": "Bob", "item": "champion"})[0], 200)
        self.assertEqual(c.call("/api/money/op", {"action": "uncolour", "name": "Bob", "item": "f"})[0], 200)


class DeleteRunningEvent(unittest.TestCase):
    def test_deleting_the_running_event_ends_it(self):
        c = harness.owner()
        D.use_server("main")
        old = {k: D.INSTANCES["main"].meta.get(k) for k in ("events", "event_active")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))
        e = {"name": "Keep", "days": [1], "at": "19:00", "minutes": 60, "map": "gridmap_v2", "announce": 30, "on": True}
        st, d = c.call("/api/events", {"events": [e]})[:2]
        self.assertEqual(st, 200, d)
        keep = D.INSTANCES["main"].meta["events"][0]
        D.set_server_meta("main", event_active={"id": keep["id"], "name": "Keep", "end": D.now() + 600})
        st, d = c.call("/api/events", {"events": [keep]})[:2]           # still in the list: runs on
        self.assertEqual((st, D.INSTANCES["main"].meta["event_active"]["end"] > 0), (200, True), d)
        self.assertNotIn("ends now", d["note"])
        D.set_server_meta("main", event_active={"id": "gone12", "name": "Gone", "end": D.now() + 600})
        st, d = c.call("/api/events", {"events": [keep]})[:2]
        self.assertEqual((st, D.INSTANCES["main"].meta["event_active"]["end"]), (200, 0), d)
        self.assertEqual(d["note"], "Saved 1 event. The deleted event that was running ends now.")


class DamagedClassLaps(unittest.TestCase):
    def test_a_damaged_file_is_never_written_over(self):
        harness.owner()
        D.use_server("main")
        p = D.laps_file("classlaps.tsv")
        old = open(p, "rb").read() if os.path.exists(p) else None
        self.addCleanup(lambda: open(p, "wb").write(old) if old is not None else (os.path.exists(p) and os.remove(p)))
        for bad in (bytes(range(256)) * 16, "ring1\tstreet\tAlice\t1000\tcovet\t1\n".encode("utf-16"),
                    b"\x00" * (D.CLASSLAPS_READ + 10)):
            with open(p, "wb") as f:
                f.write(bad)
            self.assertIsNone(D.classlaps_for_change(), bad[:20])
        for fine, want in ((b"", {}), (b"\n", {}), (b"ring1\tstreet\tAlice\t1000\tcovet\t1\n", {"ring1": {"street": [
                {"name": "Alice", "ms": 1000, "car": "covet", "t": 1}]}})):
            with open(p, "wb") as f:
                f.write(fine)
            self.assertEqual(D.classlaps_for_change(), want, fine)


class DeepState(unittest.TestCase):
    def test_a_state_json_that_cant_be_saved_again_is_dropped(self):
        harness.owner()
        deep = "[" * 1000 + "]" * 1000             # written as text: json.dumps itself gives up on this depth on Python 3.10
        keep = open(D.STATE_FILE, "rb").read() if os.path.exists(D.STATE_FILE) else None
        self.addCleanup(lambda: open(D.STATE_FILE, "wb").write(keep) if keep is not None else os.remove(D.STATE_FILE))
        with open(D.STATE_FILE, "w", encoding="utf-8") as f:
            f.write('{"wake_at": %s, "slept_at": %s}' % (deep, deep))
        app = D.App()                              # a second one, only to see what it read (the harness keeps its own)
        # 1.26.0: "first_version" is added after reading ("" = the file was there, so not a new install)
        self.assertEqual(app.state, {"first_version": ""})
        app.save_state()                           # and saving works again


class CantWrite(unittest.TestCase):
    def test_a_folder_in_place_of_a_settings_file_is_named(self):
        c = harness.owner()
        D.use_server("main")
        p = os.path.join(D.INSTANCES["main"].STATS_DIR, "money.txt")
        keep = open(p, "rb").read() if os.path.isfile(p) else None
        if keep is not None:
            os.remove(p)
        os.mkdir(p)
        self.addCleanup(lambda: (os.rmdir(p), keep is not None and open(p, "wb").write(keep)))
        st, d = c.call("/api/money", {"on": False})[:2]
        self.assertEqual((st, d.get("error")), (500, "The file money.txt can't be written - check that it isn't read-only and isn't a folder."))

    def test_a_permission_error_without_a_file_keeps_the_plain_message(self):
        c = harness.owner()
        with mock.patch.object(D.Handler, "post_money", side_effect=PermissionError(1, "Operation not permitted")):
            st, d = c.call("/api/money", {"on": False})[:2]
        self.assertEqual((st, d.get("error")), (500, "Something went wrong: PermissionError"))


if __name__ == "__main__":
    unittest.main()
