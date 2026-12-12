"""EasyServer updating itself, the dashboard side: who may turn it on, when it starts, what it hands to the
updater and what the owner is told. (The updater itself - download, checks, swap, roll-back - is
tested in test_selfupdate.py.) Nothing here talks to the network or starts a process."""
import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import harness
from harness import D

NEW = "9.9.9"
ADMIN_PW, VIEWER_PW = "auto-admin-password-1", "auto-viewer-password-1"
# every test runs with these three replaced (see Base.setUp); the few that test them use the real ones
REAL_HANDOFF, REAL_RESULT, REAL_CHECK = D.easy_handoff, D.easy_result, D.App.check_updates


def no_network(*a, **kw):
    raise AssertionError("a test tried to use the network")


def release(version=NEW, platform="linux", age=3 * 86400):
    """A release description as GitHub gives it."""
    name = D.SU.ASSETS[platform]
    return {"tag_name": "v" + version, "draft": False, "prerelease": False,
            "published_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age)),
            "assets": [{"name": name, "digest": "sha256:" + "ab" * 32, "size": 1000,
                        "browser_download_url": D.SU.DOWNLOAD_BASE + "v" + version + "/" + name}]}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = harness.owner()
        cls.tmp = tempfile.mkdtemp(prefix="es-auto-")
        cls.env = os.path.join(cls.tmp, "install.env")
        cls.saved_updates = D.APP.updates

    @classmethod
    def tearDownClass(cls):
        D.APP.updates = cls.saved_updates
        D.APP.state.pop("easy_auto", None)
        D.APP.settings.update({"easy_auto_update": False, "easy_auto_hour": 4, "easy_auto_ack": 0, "rolling": False})
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        with open(self.env, "w") as f:
            f.write("ASSET=x\nEASY_VERSION=%s\nSELF_UPDATE=1\n" % D.EASY_VERSION)
        self.no_host_file()
        D.APP.settings.update({"easy_auto_update": False, "easy_auto_hour": 4, "easy_auto_ack": 0, "rolling": False})
        D.APP.state["easy_auto"] = {}
        D.APP.updates = {"easy_latest": NEW, "easy_required": None,
                         "easy_release": {"tag": "v" + NEW, "published": D.now() - 3 * 86400, "digest": True}}
        D.APP.easy_next, D.APP.easy_rel_next, D.APP.easy_empty_since = 0, 0, D.now() - 3600
        self.sudir = os.path.join(self.tmp, "data", "selfupdate")
        shutil.rmtree(os.path.dirname(self.sudir), ignore_errors=True)
        # a Linux install made by the 1.18.0 installer, nobody online, nothing reported by an updater,
        # and no way to reach the network, start the updater or leave the process
        for target, name, value in ((D, "IS_WIN", False), (D, "INSTALL_ENV", self.env), (D, "SELFUPDATE_DIR", self.sudir),
                                    (D, "easy_result", lambda: None), (D, "easy_handoff", mock.Mock()),
                                    (D.SU, "urlopen", no_network), (D.urllib.request, "urlopen", no_network),
                                    (D.APP, "upnp_players", lambda: 0), (D.APP, "check_updates", mock.Mock())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.no_host_file)

    def no_host_file(self):
        if os.path.exists(D.HOST_FILE):
            os.remove(D.HOST_FILE)
        D._HOST.update(t=0.0, v={})

    @contextlib.contextmanager
    def added(self):
        """The notifications added inside the block (marker technique: the newest come first)."""
        mark = {"id": "auto-mark", "title": "", "kind": "test"}
        D.APP.notifier.items.insert(0, mark)
        out = []
        try:
            yield out
        finally:
            out.extend(D.APP.notifier.items[:D.APP.notifier.items.index(mark)])
            D.APP.notifier.items.remove(mark)

    def ea(self):
        return D.APP.easy_auto()


class Permissions(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for name, role, pw in (("autoadmin", "admin", ADMIN_PW), ("autoview", "viewer", VIEWER_PW)):
            cls.o.call("/api/users", {"action": "add", "name": name, "role": role, "password": pw})
        cls.admin, cls.viewer = harness.Client(harness.start()), harness.Client(harness.start())
        assert cls.admin.login(ADMIN_PW, "autoadmin") == 200
        assert cls.viewer.login(VIEWER_PW, "autoview") == 200

    def test_only_the_owner_turns_automatic_updates_on(self):
        for who in (self.admin, self.viewer):
            st, r, _ = who.call("/api/updates/auto", {"on": True, "ack": True, "hour": 7})
            self.assertEqual(st, 403, r)
            self.assertFalse(D.APP.settings.get("easy_auto_update"))
            self.assertEqual(D.APP.settings.get("easy_auto_hour"), 4)
        st, r, _ = self.o.call("/api/updates/auto", {"on": True, "ack": True, "hour": 7})
        self.assertEqual(st, 200, r)
        self.assertTrue(D.APP.settings.get("easy_auto_update"))
        # ...and an admin can't turn it off or move the hour either
        self.assertEqual(self.admin.call("/api/updates/auto", {"on": False})[0], 403)
        self.assertEqual(self.admin.call("/api/updates/auto", {"hour": 1})[0], 403)
        self.assertTrue(D.APP.settings.get("easy_auto_update"))
        self.assertEqual(D.APP.settings.get("easy_auto_hour"), 7)

    def test_only_the_owner_starts_an_update(self):
        with mock.patch.object(D.APP, "easy_start") as start:
            for who in (self.admin, self.viewer):
                self.assertEqual(who.call("/api/updates/easyinstall", {"version": NEW})[0], 403)
                self.assertEqual(who.call("/api/updates/easyinstall", {"version": NEW, "retry": True})[0], 403)
            start.assert_not_called()
            start.return_value = {"id": "x", "version": NEW, "at": 1, "trigger": "manual"}
            st, r, _ = self.o.call("/api/updates/easyinstall", {"version": NEW})
            self.assertEqual(st, 200, r)
            start.assert_called_once_with(NEW, "manual", False)

    def test_not_logged_in_gets_nothing(self):
        anon = harness.Client(harness.start())
        anon.refresh()
        with mock.patch.object(D.APP, "easy_start") as start:
            self.assertEqual(anon.call("/api/updates/auto", {"on": True, "ack": True})[0], 401)
            self.assertEqual(anon.call("/api/updates/easyinstall", {"version": NEW})[0], 401)
            start.assert_not_called()
        self.assertEqual(anon.call("/api/updates")[0], 401)
        self.assertIsNone(anon.call("/api/session")[1]["easy_auto"])
        self.assertFalse(D.APP.settings.get("easy_auto_update"))

    def test_the_two_paths_are_owner_only_in_the_role_table_and_have_one_spelling(self):
        for path in ("/api/updates/auto", "/api/updates/easyinstall"):
            self.assertEqual(D.required_role("POST", path), "owner")
            self.assertEqual(D.perm_group("POST", path), "owner")
            self.assertIn(path, D.ACTION_LABELS)
        with mock.patch.object(D.APP, "easy_start") as start:
            for path in ("/api/updates/easy-install", "/api/updates/easy_install", "/api/updates/easy/install",
                         "/api/updates_auto", "/api/updates-auto", "/api/updates_easyinstall"):
                for who in (self.o, self.admin):
                    st = who.call(path, {"version": NEW, "on": True, "ack": True})[0]
                    self.assertIn(st, (403, 404), path)
            start.assert_not_called()
        self.assertFalse(D.APP.settings.get("easy_auto_update"))

    def test_everyone_logged_in_sees_the_state_but_only_the_owner_is_marked_owner(self):
        want = {"on", "hour", "supported", "reason", "owner", "pending", "next_window", "soak_until", "last"}
        a = self.o.call("/api/updates")[1]["auto"]
        self.assertEqual(set(a), want)
        self.assertEqual((a["on"], a["hour"], a["supported"], a["reason"], a["owner"]), (False, 4, True, None, True))
        self.assertIsNone(a["next_window"], "off: no window")
        for who in (self.admin, self.viewer):
            a = who.call("/api/updates")[1]["auto"]
            self.assertEqual(set(a), want)
            self.assertFalse(a["owner"])


class Switch(Base):
    def test_turning_it_on_needs_the_tick_box(self):
        for body in ({"on": True}, {"on": True, "ack": False}, {"on": True, "ack": "yes"}, {"on": True, "ack": 1}):
            st, r, _ = self.o.call("/api/updates/auto", body)
            self.assertEqual((st, r.get("code")), (400, "ack_required"), body)
        self.assertFalse(D.APP.settings.get("easy_auto_update"))
        self.assertEqual(D.APP.settings.get("easy_auto_ack"), 0)
        st, r, _ = self.o.call("/api/updates/auto", {"on": True, "ack": True})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["auto"]["on"])
        self.assertTrue(r["auto"]["owner"])
        self.assertGreaterEqual(D.APP.settings.get("easy_auto_ack"), D.now() - 5)
        self.assertIsInstance(r["auto"]["next_window"], int)
        s = self.o.call("/api/session")[1]["easy_auto"]
        self.assertEqual(s, {"on": True, "next_window": r["auto"]["next_window"], "last_result": None})

    def refused(self, reason):
        st, r, _ = self.o.call("/api/updates/auto", {"on": True, "ack": True})
        self.assertEqual((st, r.get("code")), (409, reason), r)
        self.assertFalse(D.APP.settings.get("easy_auto_update"))
        a = self.o.call("/api/updates")[1]["auto"]
        self.assertEqual((a["supported"], a["reason"]), (False, reason))

    def test_not_on_a_mac(self):
        with open(D.HOST_FILE, "w") as f:
            json.dump({"platform": "mac"}, f)
        self.refused("mac")

    def test_not_on_the_rolling_release(self):
        D.APP.settings.update({"rolling": True})
        self.refused("rolling")

    def test_not_before_the_installer_was_run_once_more(self):
        with open(self.env, "w") as f:
            f.write("ASSET=x\nEASY_VERSION=%s\n" % D.EASY_VERSION)
        self.refused("old_installer")
        os.remove(self.env)
        self.refused("old_installer")
        with mock.patch.object(D, "SU", None):          # selfupdate.py is not there at all
            self.refused("old_installer")

    def test_windows_only_from_the_installed_place(self):
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "ES_DIR", os.path.join(self.tmp, "elsewhere")):
            self.assertEqual(D.selfupdate_support(), "old_installer")
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "ES_DIR", os.path.dirname(D.HERE)):
            self.assertIsNone(D.selfupdate_support())

    def test_a_version_that_needs_admin_rights(self):
        self.ea()["needs_installer"] = NEW
        self.refused("needs_installer")
        self.ea()["needs_installer"] = "9.9.8"           # an older one doesn't count any more
        self.assertIsNone(self.o.call("/api/updates")[1]["auto"]["reason"])

    def test_turning_it_off_always_works(self):
        D.APP.settings.update({"easy_auto_update": True, "rolling": True})
        st, r, _ = self.o.call("/api/updates/auto", {"on": False})
        self.assertEqual(st, 200, r)
        self.assertFalse(D.APP.settings.get("easy_auto_update"))

    def test_the_hour_must_be_a_whole_hour_of_the_day(self):
        for bad in (24, -1, "4", 4.5, True, None, [4]):
            st, r, _ = self.o.call("/api/updates/auto", {"hour": bad})
            self.assertEqual((st, r.get("code")), (400, "bad_hour"), bad)
            st, r, _ = self.o.call("/api/updates/auto", {"on": True, "ack": True, "hour": bad})
            self.assertEqual(st, 400, bad)
            self.assertFalse(D.APP.settings.get("easy_auto_update"), "nothing is saved from a bad request")
        self.assertEqual(D.APP.settings.get("easy_auto_hour"), 4)
        for good in (0, 23):
            st, r, _ = self.o.call("/api/updates/auto", {"hour": good})
            self.assertEqual((st, r["auto"]["hour"]), (200, good))
        self.assertEqual(self.o.call("/api/updates/auto", {"on": "yes", "ack": True})[0], 400)
        self.assertEqual(self.o.call("/api/updates/auto", {})[0], 400)

    def test_the_settings_page_cannot_change_it(self):
        st, r, _ = self.o.call("/api/settings", {"easy_auto_update": True, "easy_auto_hour": 7, "easy_auto_ack": 1,
                                                 "auto_restart": True})
        self.assertEqual(st, 200, r)
        s = D.APP.settings
        self.assertEqual((s.get("easy_auto_update"), s.get("easy_auto_hour"), s.get("easy_auto_ack")), (False, 4, 0))
        self.assertEqual(D.clean_settings({"easy_auto_update": True, "easy_auto_hour": 7, "easy_auto_ack": 1}), {})

    def test_the_window(self):
        day = time.mktime((2026, 6, 10, 0, 0, 0, 0, 0, -1))
        at = lambda h, m=0: int(day + h * 3600 + m * 60)
        self.assertEqual(D.easy_window(4, at(3, 59)), at(4))            # not yet: the next one
        self.assertEqual(D.easy_window(4, at(4)), at(4))                # open
        self.assertEqual(D.easy_window(4, at(6, 59)), at(4))
        self.assertEqual(D.easy_window(4, at(7)), at(4) + 86400)        # over: tomorrow's
        self.assertEqual(D.easy_window(23, at(1, 30)), at(23) - 86400)  # opened yesterday evening
        self.assertEqual(D.easy_window(23, at(2)), at(23))


class Tick(Base):
    def setUp(self):
        super().setUp()
        D.APP.settings.update({"easy_auto_update": True, "easy_auto_hour": time.localtime().tm_hour})
        p = mock.patch.object(D.APP, "easy_start")
        self.start = p.start()
        self.addCleanup(p.stop)

    def tick(self):
        D.APP.easy_next = 0
        D.APP.easy_update_tick()

    def test_it_starts_in_a_quiet_hour_with_nobody_online(self):
        self.tick()
        self.start.assert_called_once_with(NEW, "auto")

    def test_only_once_a_minute(self):
        D.APP.easy_update_tick()
        D.APP.easy_update_tick()
        D.APP.easy_update_tick()
        self.assertEqual(self.start.call_count, 1)

    def test_not_when_it_is_off(self):
        D.APP.settings.update({"easy_auto_update": False})
        self.tick()
        self.start.assert_not_called()

    def test_not_while_players_are_online(self):
        with mock.patch.object(D.APP, "upnp_players", lambda: 2):
            self.tick()
        self.start.assert_not_called()
        self.assertIsNone(D.APP.easy_empty_since)
        self.tick()                                     # they left a moment ago: the ten minutes start again
        self.start.assert_not_called()
        self.assertGreaterEqual(D.APP.easy_empty_since, D.now() - 5)

    def test_not_before_ten_empty_minutes(self):
        D.APP.easy_empty_since = D.now() - 9 * 60
        self.tick()
        self.start.assert_not_called()
        D.APP.easy_empty_since = D.now() - 10 * 60
        self.tick()
        self.start.assert_called_once()

    def test_not_outside_the_window(self):
        for off in (3, 12, 20):
            D.APP.settings.update({"easy_auto_hour": (time.localtime().tm_hour + off) % 24})
            self.tick()
        self.start.assert_not_called()
        D.APP.settings.update({"easy_auto_hour": (time.localtime().tm_hour - 2) % 24})    # opened two hours ago
        self.tick()
        self.start.assert_called_once()

    def test_not_in_the_first_two_days_after_the_release(self):
        D.APP.updates["easy_release"]["published"] = D.now() - 47 * 3600
        self.tick()
        self.start.assert_not_called()
        a = self.o.call("/api/updates")[1]["auto"]
        self.assertEqual(a["soak_until"], D.APP.updates["easy_release"]["published"] + 48 * 3600)
        D.APP.updates["easy_release"]["published"] = D.now() - 49 * 3600
        self.tick()
        self.start.assert_called_once()

    def test_a_required_update_does_not_wait_two_days(self):
        D.APP.updates["easy_release"]["published"] = D.now() - 3600
        D.APP.updates["easy_required"] = {"version": NEW, "why": "Security fix."}
        self.tick()
        self.start.assert_called_once_with(NEW, "auto")

    def test_an_older_required_version_or_a_broken_one_still_waits(self):
        D.APP.updates["easy_release"]["published"] = D.now() - 3600
        for need in ({"version": "9.9.8", "why": ""}, {"version": "garbage", "why": ""}, {"version": None}, "9.9.9"):
            D.APP.updates["easy_required"] = need if isinstance(need, dict) else None
            self.tick()
        self.start.assert_not_called()

    def test_without_the_release_date_it_asks_github_once_an_hour_and_waits(self):
        D.APP.updates.pop("easy_release")
        with mock.patch.object(D, "easy_release_info", side_effect=OSError("offline")) as info:
            self.tick()
            self.tick()
        self.assertEqual(info.call_count, 1)
        self.start.assert_not_called()
        D.APP.easy_rel_next = 0
        old = {"tag": "v" + NEW, "published": D.now() - 3 * 86400, "digest": True}
        with mock.patch.object(D, "easy_release_info", return_value=old):
            self.tick()
        self.start.assert_called_once()

    def test_the_release_date_of_another_version_does_not_count(self):
        D.APP.updates["easy_release"]["tag"] = "v9.9.8"
        D.APP.easy_rel_next = D.now() + 3600
        self.tick()
        self.start.assert_not_called()

    def test_a_version_is_tried_only_once(self):
        for how in ({"result": "rolled_back", "code": "no_boot"}, {"result": "started", "code": ""},
                    {"result": "failed", "code": "needs_installer"}, {"result": "failed", "code": "bad_hash"}):
            self.ea()["tried"] = {NEW: dict(how, at=D.now() - 30 * 86400)}
            self.tick()
        self.start.assert_not_called()

    def test_a_try_that_touched_nothing_is_repeated_another_night(self):
        self.ea()["tried"] = {NEW: {"result": "failed", "code": "network", "at": D.now() - 3600}}
        self.tick()
        self.start.assert_not_called()
        self.ea()["tried"] = {NEW: {"result": "failed", "code": "network", "at": D.now() - 21 * 3600}}
        self.tick()
        self.start.assert_called_once()

    def test_not_while_something_else_runs(self):
        stop = threading.Event()
        t = threading.Thread(target=stop.wait, name="backup-copy", daemon=True)
        t.start()
        try:
            self.assertTrue(D.APP.easy_busy())
            self.tick()
            self.start.assert_not_called()
        finally:
            stop.set()
            t.join()
        self.assertFalse(D.APP.easy_busy())
        D.APP.bot.busy.add("main")
        try:
            self.tick()
            self.start.assert_not_called()
        finally:
            D.APP.bot.busy.discard("main")

    def test_not_while_an_update_is_pending(self):
        self.ea()["pending"] = {"id": "p1", "version": NEW, "at": D.now() - 60, "trigger": "auto"}
        self.tick()
        self.start.assert_not_called()

    def test_not_when_there_is_nothing_newer_or_it_is_not_supported(self):
        for latest in (D.EASY_VERSION, "0.0.1", None, "garbage", 7):
            D.APP.updates["easy_latest"] = latest
            self.tick()
        D.APP.updates["easy_latest"] = NEW
        D.APP.settings.update({"rolling": True})
        self.tick()
        D.APP.settings.update({"rolling": False})
        self.ea()["needs_installer"] = NEW
        self.tick()
        self.start.assert_not_called()

    def test_after_seven_days_without_a_quiet_hour_the_owner_is_told_once(self):
        D.APP.settings.update({"easy_auto_hour": (time.localtime().tm_hour + 12) % 24})
        with self.added() as new:
            self.tick()
            self.assertEqual(set(self.ea()["wait_since"]), {NEW})
            self.ea()["wait_since"][NEW] = D.now() - 8 * 86400
            self.tick()
            self.tick()
        notes = [n for n in new if "waited 7 days" in n["message"]]
        self.assertEqual(len(notes), 1, new)
        self.assertEqual(notes[0]["level"], "warning")
        self.assertIn(NEW, notes[0]["message"])
        self.start.assert_not_called()

    def test_it_runs_in_the_monitor_loop(self):
        with open(os.path.join(os.path.dirname(D.__file__), "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        loop = src[src.index("    def monitor(self):"):src.index("    # ---------- automatic port forwarding (UPnP)")]
        self.assertIn("self.easy_update_tick", loop)


class Start(Base):
    """What happens once it starts."""

    def test_it_is_written_down_as_tried_before_anything_starts(self):
        seen, done = {}, threading.Event()

        def run(ver, trigger, retry=False):
            ea = D.APP.easy_auto()
            disk = (D.read_json(D.STATE_FILE, {}) or {}).get("easy_auto") or {}
            seen.update(args=(ver, trigger, retry), tried=dict(ea["tried"]), pending=dict(ea["pending"] or {}),
                        disk_tried=disk.get("tried"), disk_pending=disk.get("pending"))
            done.set()
        D.APP.settings.update({"easy_auto_update": True, "easy_auto_hour": time.localtime().tm_hour})
        with mock.patch.object(D.APP, "easy_update_run", run):
            D.APP.easy_update_tick()
            self.assertTrue(done.wait(10))
        self.assertEqual(seen["args"], (NEW, "auto", False))
        self.assertEqual(seen["tried"][NEW]["result"], "started")
        self.assertEqual(seen["disk_tried"][NEW]["result"], "started", "saved to disk before the start")
        self.assertEqual(seen["pending"]["version"], NEW)
        self.assertEqual(seen["disk_pending"]["id"], seen["pending"]["id"])
        self.assertRegex(seen["pending"]["id"], r"\A[A-Za-z0-9_.-]{1,64}\Z")
        self.assertEqual(seen["pending"]["from"], D.EASY_VERSION)
        # and a second start while that one is pending does nothing
        with mock.patch.object(D.APP, "easy_update_run", run):
            self.assertIsNone(D.APP.easy_start(NEW, "manual"))

    def pending(self, trigger="manual"):
        p = {"id": "run-1", "version": NEW, "from": D.EASY_VERSION, "at": D.now(), "trigger": trigger, "plugin": ""}
        self.ea()["pending"] = p
        self.ea()["tried"][NEW] = {"at": D.now(), "result": "started", "code": ""}
        return p

    def test_linux_the_root_helper_gets_the_version_and_nothing_else(self):
        calls = []

        def control(action, timeout=240, **kw):
            calls.append((action, kw))
            return {"ok": True, "msg": "started"}
        self.pending()
        with mock.patch.object(D, "control", control), mock.patch.object(D.SU, "fetch_release", lambda: release()), \
                self.added() as new:
            D.APP.easy_update_run(NEW, "manual")
            self.assertEqual(calls, [("self-update", {"version": NEW})])
            D.APP.easy_update_run(NEW, "manual", True)
            self.assertEqual(calls[1], ("self-update", {"version": NEW, "retry": True}))
        self.assertEqual(self.ea()["pending"]["id"], "run-1", "it waits for root's result")
        self.assertTrue(any("Installing EasyServer %s." % NEW == n["message"] and n["level"] == "info" for n in new), new)
        D.easy_handoff.assert_not_called()

    def test_linux_a_refusal_of_the_helper_is_the_result(self):
        self.pending()
        no = {"ok": False, "code": "too_soon", "msg": "an update was started less than an hour ago", "wait": 100}
        with mock.patch.object(D, "control", lambda *a, **kw: no), \
                mock.patch.object(D.SU, "fetch_release", lambda: release()), self.added() as new:
            D.APP.easy_update_run(NEW, "manual")
        ea = self.ea()
        self.assertIsNone(ea["pending"])
        self.assertEqual((ea["last"]["result"], ea["last"]["code"], ea["last"]["to"]), ("failed", "too_soon", NEW))
        self.assertEqual(ea["tried"][NEW]["code"], "too_soon")
        self.assertEqual(len([n for n in new if n["level"] == "error" and "too_soon" in n["message"]]), 1, new)

    def test_the_release_is_checked_before_anything_is_asked_for(self):
        bad = {"another version": release("9.9.10"), "a pre-release": dict(release(), prerelease=True),
               "no checksum": dict(release(), assets=[dict(release()["assets"][0], digest=None)]),
               "a foreign download": dict(release(), assets=[dict(release()["assets"][0],
                                                                  browser_download_url="https://example.com/x.zip")])}
        for what, meta in bad.items():
            self.pending()
            D.APP.state["easy_auto"]["notified"] = []
            control = mock.Mock(return_value={"ok": True})
            with mock.patch.object(D, "control", control), mock.patch.object(D.SU, "fetch_release", lambda: meta):
                D.APP.easy_update_run(NEW, "manual")
            control.assert_not_called()
            self.assertEqual(self.ea()["last"]["result"], "failed", what)
            self.assertIsNone(self.ea()["pending"], what)
        self.assertEqual(self.ea()["last"]["code"], "bad_url")

    def test_by_itself_it_checks_the_two_days_again_with_github(self):
        control = mock.Mock(return_value={"ok": True})
        for required, called in ((None, False), ({"version": NEW, "why": ""}, True)):
            self.pending("auto")
            D.APP.state["easy_auto"]["notified"] = []
            D.APP.updates["easy_required"] = required
            with mock.patch.object(D, "control", control), \
                    mock.patch.object(D.SU, "fetch_release", lambda: release(age=3600)):
                D.APP.easy_update_run(NEW, "auto")
            self.assertEqual(control.called, called)
        self.pending("manual")                          # "Install now" does not wait
        D.APP.updates["easy_required"] = None
        with mock.patch.object(D, "control", control), mock.patch.object(D.SU, "fetch_release", lambda: release(age=3600)):
            D.APP.easy_update_run(NEW, "manual")
        self.assertEqual(control.call_count, 2)

    def test_offline_by_itself_is_quiet_and_tried_again_later(self):
        self.pending("auto")

        def down():
            raise D.SU.UpdateError("network", "offline")
        with mock.patch.object(D.SU, "fetch_release", down), self.added() as new:
            D.APP.easy_update_run(NEW, "auto")
        self.assertEqual(self.ea()["tried"][NEW]["code"], "network")
        self.assertEqual([n for n in new if n["level"] == "error"], [])

    def windows(self, needs=None, players=0):
        staging = os.path.join(self.sudir, "staging-" + NEW)

        def stage(asset, root, platform):
            self.assertEqual((asset["version"], root, platform), (NEW, self.sudir, "windows"))
            os.makedirs(staging)
            return staging, {"format": 1, "version": NEW, "platform": "windows", "auto": True}
        patches = [mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.SU, "stage", stage),
                   mock.patch.object(D.SU, "needs_installer", lambda m: needs),
                   mock.patch.object(D.SU, "fetch_release", lambda: release(platform="windows")),
                   mock.patch.object(D.APP, "upnp_players", lambda: players),
                   mock.patch.object(D, "ES_DIR", os.path.dirname(D.HERE))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return staging

    def test_windows_it_stages_the_release_and_hands_over_to_a_copy_of_the_updater(self):
        staging = self.windows()
        self.pending("auto")
        with self.added() as new:
            D.APP.easy_update_run(NEW, "auto")
        D.easy_handoff.assert_called_once_with("run-1")
        run = D.SU.read_json(os.path.join(self.sudir, "run.json"))
        self.assertEqual({k: run[k] for k in ("id", "from", "to", "trigger", "pid")},
                         {"id": "run-1", "from": D.EASY_VERSION, "to": NEW, "trigger": "auto", "pid": os.getpid()})
        self.assertLessEqual(abs(run["started"] - time.time()), 10)
        with open(os.path.join(self.sudir, "runner.py"), "rb") as a, open(os.path.join(D.HERE, "selfupdate.py"), "rb") as b:
            self.assertEqual(a.read(), b.read(), "the updater runs as a copy, never from a file it replaces")
        self.assertTrue(os.path.isdir(staging))
        self.assertEqual(self.ea()["pending"]["id"], "run-1")
        self.assertEqual([n["message"] for n in new if n["level"] == "info"],
                         ["Installing EasyServer %s automatically." % NEW])

    def test_windows_a_release_that_needs_admin_rights_only_sends_a_message(self):
        staging = self.windows(needs="guard")
        with self.added() as new:
            for _ in range(2):
                self.pending("auto")
                D.APP.state["easy_auto"]["notified"] = [k for k in self.ea()["notified"] if k.startswith("admin-")]
                D.APP.easy_update_run(NEW, "auto")
        D.easy_handoff.assert_not_called()
        self.assertFalse(os.path.exists(staging))
        self.assertFalse(os.path.exists(os.path.join(self.sudir, "run.json")))
        ea = self.ea()
        self.assertEqual((ea["last"]["result"], ea["last"]["code"], ea["needs_installer"]), ("failed", "needs_installer", NEW))
        self.assertIsNone(ea["pending"])
        warn = [n for n in new if "needs admin rights" in n["message"]]
        self.assertEqual(len(warn), 1, "once per version")
        self.assertEqual(warn[0]["level"], "warning")
        self.assertEqual([n for n in new if n["level"] == "error"], [])
        self.assertEqual(D.selfupdate_support(NEW), "needs_installer")

    def test_windows_someone_joining_during_the_download_stops_it(self):
        staging = self.windows(players=1)
        self.pending("auto")
        D.APP.easy_update_run(NEW, "auto")
        D.easy_handoff.assert_not_called()
        self.assertFalse(os.path.exists(staging))
        self.assertEqual(self.ea()["last"]["code"], "players_online")

    def test_windows_an_updater_that_will_not_start_leaves_nothing_behind(self):
        staging = self.windows()
        self.pending()
        D.easy_handoff.side_effect = OSError("no")
        D.APP.easy_update_run(NEW, "manual")
        self.assertFalse(os.path.exists(staging))
        self.assertFalse(os.path.exists(os.path.join(self.sudir, "run.json")))
        self.assertEqual(self.ea()["last"]["code"], "spawn_failed")

    def test_the_handoff_starts_the_copy_outside_the_task_and_leaves(self):
        calls, left = [], []

        def popen(cmd, **kw):
            calls.append((cmd, kw))
            if len(calls) == 1:
                raise OSError("the job does not allow breaking away")
        with mock.patch.object(D.time, "sleep", lambda s: None):
            REAL_HANDOFF("run-1", popen=popen, leave=left.append)
        self.assertEqual(left, [0])
        self.assertEqual(len(calls), 2)
        cmd, kw = calls[1]
        self.assertEqual(cmd[1:], ["-I", os.path.join(self.sudir, "runner.py"), "apply-windows", "--id", "run-1"])
        self.assertEqual(calls[0][0], cmd)
        breakaway = getattr(D.subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
        self.assertTrue(calls[0][1]["creationflags"] & breakaway)
        self.assertFalse(kw["creationflags"] & breakaway)


class InstallNow(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(D.APP, "easy_start", return_value={"id": "m1", "version": NEW, "at": 5, "trigger": "manual"})
        self.start = p.start()
        self.addCleanup(p.stop)

    def post(self, **body):
        st, r, _ = self.o.call("/api/updates/easyinstall", body)
        return st, r.get("code"), r

    def test_it_starts_even_when_automatic_updates_are_off_and_the_release_is_new(self):
        D.APP.updates["easy_release"]["published"] = D.now() - 60
        D.APP.settings.update({"easy_auto_hour": (time.localtime().tm_hour + 12) % 24})
        st, _, r = self.post(version=NEW)
        self.assertEqual((st, r), (200, {"ok": True, "pending": {"id": "m1", "version": NEW, "at": 5, "trigger": "manual"}}))
        self.start.assert_called_once_with(NEW, "manual", False)

    def test_not_while_players_are_online(self):
        with mock.patch.object(D.APP, "upnp_players", lambda: 1):
            self.assertEqual(self.post(version=NEW)[:2], (409, "players_online"))
            self.assertEqual(self.post(version=NEW, retry=True)[:2], (409, "players_online"))
        self.start.assert_not_called()

    def test_only_the_newest_version(self):
        for v in ("9.9.8", D.EASY_VERSION, "", None, 9, ["9.9.9"], "v9.9.9", "9.9.9 "):
            self.assertEqual(self.post(version=v)[:2], (400, "not_latest"), v)
        self.assertEqual(self.post()[:2], (400, "not_latest"))
        D.APP.updates["easy_latest"] = D.EASY_VERSION          # nothing newer is out
        self.assertEqual(self.post(version=D.EASY_VERSION)[:2], (400, "not_latest"))
        D.APP.updates["easy_latest"] = None
        self.assertEqual(self.post(version=NEW)[:2], (400, "not_latest"))
        self.start.assert_not_called()

    def test_not_where_it_is_not_supported_and_not_twice_at_once(self):
        D.APP.settings.update({"rolling": True})
        self.assertEqual(self.post(version=NEW)[:2], (409, "rolling"))
        D.APP.settings.update({"rolling": False})
        self.ea()["pending"] = {"id": "p1", "version": NEW, "at": D.now(), "trigger": "auto"}
        self.assertEqual(self.post(version=NEW)[:2], (409, "busy"))
        self.ea()["pending"] = None
        with mock.patch.object(D.APP, "easy_busy", lambda: True):
            self.assertEqual(self.post(version=NEW)[:2], (409, "busy"))
        self.start.assert_not_called()

    def test_try_again_also_looks_again_at_a_version_that_needed_admin_rights(self):
        self.ea()["needs_installer"] = NEW
        self.ea()["tried"][NEW] = {"at": 1, "result": "failed", "code": "needs_installer"}
        self.assertEqual(self.post(version=NEW)[:2], (409, "needs_installer"))
        self.start.assert_not_called()
        self.assertEqual(self.post(version=NEW, retry=True)[0], 200)
        self.start.assert_called_once_with(NEW, "manual", True)

    def test_a_real_start_replaces_what_was_tried(self):
        self.ea()["tried"][NEW] = {"at": 1, "result": "rolled_back", "code": "no_boot"}
        ran = threading.Event()
        with mock.patch.object(D.APP, "easy_start", D.App.easy_start.__get__(D.APP)), \
                mock.patch.object(D.APP, "easy_update_run", lambda *a: ran.set()):
            st, _, r = self.post(version=NEW, retry=True)
            self.assertTrue(ran.wait(10))
        self.assertEqual(st, 200, r)
        self.assertEqual(self.ea()["tried"][NEW]["result"], "started")
        self.assertEqual(self.o.call("/api/updates")[1]["auto"]["pending"], r["pending"])
        self.assertEqual(set(r["pending"]), {"id", "version", "at", "trigger"})


class Results(Base):
    def result(self, **kw):
        return dict({"id": "run-1", "from": D.EASY_VERSION, "to": NEW, "result": "ok", "code": "", "at": D.now()}, **kw)

    def collect(self, res, times=3):
        with mock.patch.object(D, "easy_result", lambda: res), self.added() as new:
            for _ in range(times):
                D.APP.easy_collect()
            D.APP.easy_next = 0
            with mock.patch.object(D.APP, "easy_start"):
                D.APP.easy_update_tick()                # the monitor loop sees the same result again
        return [n for n in new if n["kind"] == "update"]

    def test_a_good_update_is_told_once(self):
        self.ea()["pending"] = {"id": "run-1", "version": NEW, "from": D.EASY_VERSION, "at": D.now() - 200, "trigger": "auto"}
        new = self.collect(self.result())
        self.assertEqual([(n["level"], n["message"]) for n in new],
                         [("success", "EasyServer updated automatically: %s → %s." % (D.EASY_VERSION, NEW))])
        ea = self.ea()
        self.assertIsNone(ea["pending"])
        self.assertEqual(ea["last"], {"id": "run-1", "from": D.EASY_VERSION, "to": NEW, "result": "ok", "code": "",
                                      "at": ea["last"]["at"], "trigger": "auto"})
        self.assertEqual(ea["tried"][NEW]["result"], "ok")
        self.assertEqual(self.o.call("/api/session")[1]["easy_auto"]["last_result"], "ok")
        self.assertEqual(self.o.call("/api/updates")[1]["auto"]["last"], ea["last"])
        self.assertEqual((D.read_json(D.STATE_FILE, {}).get("easy_auto") or {}).get("last"), ea["last"], "kept over a restart")

    def test_a_rolled_back_update_is_told_once_and_skipped_from_then_on(self):
        self.ea()["pending"] = {"id": "run-1", "version": NEW, "from": D.EASY_VERSION, "at": D.now() - 200, "trigger": "auto"}
        new = self.collect(self.result(result="rolled_back", code="no_boot"))
        self.assertEqual([(n["level"], n["message"]) for n in new],
                         [("error", "EasyServer %s didn't start, so %s was put back. Automatic updates will skip %s."
                           % (NEW, D.EASY_VERSION, NEW))])
        D.APP.settings.update({"easy_auto_update": True, "easy_auto_hour": time.localtime().tm_hour})
        D.APP.easy_next = 0
        with mock.patch.object(D.APP, "easy_start") as start:
            D.APP.easy_update_tick()
        start.assert_not_called()

    def test_a_failed_and_an_interrupted_update(self):
        new = self.collect(self.result(result="failed", code="bad_hash"))
        self.assertEqual([(n["level"], n["message"]) for n in new],
                         [("error", "Automatic update to %s failed (bad_hash). Your server still runs %s." % (NEW, D.EASY_VERSION))])
        for i, res in enumerate((self.result(id="run-2", result="incomplete", code="incomplete"),
                                 self.result(id="run-3", result="failed", code="rollback_failed"))):
            new = self.collect(res)
            self.assertEqual(len(new), 1, new)
            self.assertEqual(new[0]["level"], "error")
            self.assertIn("was interrupted. Run Update-BeamMP-Server.bat (Linux: the install command) to repair it.",
                          new[0]["message"])
        self.assertEqual(len(self.collect(self.result(id="run-4", result="failed", code="died"))), 1, "another id: another message")

    def test_linux_roots_result_has_its_own_id_and_still_ends_the_pending_update(self):
        t = D.now()
        self.ea()["pending"] = {"id": "mine", "version": NEW, "from": D.EASY_VERSION, "at": t - 300, "trigger": "manual"}
        old = self.result(id=NEW + "-1", **{"from": None, "at": t - 5000, "result": "failed", "code": "install_failed"})
        self.assertEqual(len(self.collect(old)), 1)
        self.assertIsNotNone(self.ea()["pending"], "an older result of the same version is not this run")
        new = self.collect(self.result(id="%s-%d" % (NEW, t - 100), **{"from": None, "at": t - 100}))
        self.assertEqual([n["message"] for n in new], ["EasyServer updated: %s → %s." % (D.EASY_VERSION, NEW)])
        self.assertIsNone(self.ea()["pending"])

    def test_a_result_with_odd_content_does_no_harm(self):
        for i, res in enumerate(({"id": "x" * 500, "to": ["a"], "from": {"b": 1}, "result": "weird", "code": "<b>\n", "at": "soon"},
                                 {"id": 5}, {"id": "../../etc", "to": "1.2.3; rm", "result": None})):
            self.collect(res, times=1)
            last = self.ea()["last"]
            self.assertRegex(last["id"], r"\A[A-Za-z0-9_.-]{1,64}\Z")
            self.assertEqual((last["to"], last["result"]), ("", "failed"))
            self.assertRegex(last["code"], r"\A[a-z0-9_]{0,40}\Z")
        for res in (None, [], "ok", {}, {"id": ""}):
            self.assertEqual(self.collect(res, times=1), [])
        D.APP.state["easy_auto"] = {"pending": "x", "tried": [], "notified": {}, "wait_since": 3, "last": 1,
                                    "restart_servers": "yes", "needs_installer": 4}
        self.assertEqual(self.ea(), {"pending": None, "tried": {}, "notified": [], "wait_since": {}, "last": None,
                                     "restart_servers": False, "needs_installer": ""})

    def test_an_update_that_never_reports_back_fails_after_an_hour(self):
        self.ea()["pending"] = {"id": "run-9", "version": NEW, "from": D.EASY_VERSION, "at": D.now() - 3500, "trigger": "auto"}
        self.assertEqual(self.collect(None), [])
        self.assertIsNotNone(self.ea()["pending"])
        self.ea()["pending"]["at"] = D.now() - 3700
        new = self.collect(None)
        self.assertEqual(len(new), 1, new)
        self.assertIn("failed (timeout)", new[0]["message"])
        self.assertIsNone(self.ea()["pending"])
        self.assertEqual(self.ea()["tried"][NEW]["code"], "timeout")

    def test_starting_leaves_the_proof_for_the_updater_and_reports_a_cut_off_update(self):
        os.makedirs(self.sudir)
        D.SU.write_json(os.path.join(self.sudir, "run.json"), {"id": "run-7", "from": D.EASY_VERSION, "to": NEW,
                                                               "trigger": "auto", "started": D.now() - 7200, "pid": 999999})
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "easy_result", REAL_RESULT), self.added() as new:
            D.APP.easy_boot()
            D.APP.easy_boot()
        self.assertEqual(D.SU.read_boot(self.sudir), (D.EASY_VERSION, os.getpid()))
        self.assertEqual(len([n for n in new if "was interrupted" in n["message"]]), 1, new)
        self.assertEqual((self.ea()["last"]["id"], self.ea()["last"]["result"]), ("run-7", "incomplete"))

    def test_the_main_function_calls_it_right_after_the_port_is_open(self):
        with open(os.path.join(os.path.dirname(D.__file__), "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        main = src[src.index("\ndef main():"):src.index("\nclass RollingLog")]
        self.assertLess(main.index("httpd = Server("), main.index("APP.easy_boot()"))
        self.assertLess(main.index("APP.easy_boot()"), main.index("target=APP.monitor"))

    def test_a_changed_plugin_restarts_the_running_servers_once_when_nobody_plays(self):
        self.ea()["pending"] = {"id": "run-1", "version": NEW, "from": D.EASY_VERSION, "at": D.now() - 200,
                                "trigger": "auto", "plugin": "0" * 64}
        acts, players = [], [1]
        with mock.patch.object(D.ServerManager, "status", lambda s: {"state": "running", "pid": 1, "uptime": 0, "restarts": 0}), \
                mock.patch.object(D.ServerManager, "action", lambda s, a: acts.append((s.inst.id, a)) or {"ok": True}), \
                mock.patch.object(D.APP, "upnp_players", lambda: players[0]):
            self.collect(self.result())
            self.assertTrue(self.ea()["restart_servers"])
            self.assertEqual(acts, [], "not while someone plays")
            players[0] = 0
            for _ in range(2):
                D.APP.easy_next = 0
                D.APP.easy_update_tick()
        self.assertEqual(acts, [(i, "restart") for i in D.INSTANCES])
        self.assertFalse(self.ea()["restart_servers"])

    def test_the_same_plugin_restarts_nothing(self):
        self.ea()["pending"] = {"id": "run-1", "version": NEW, "from": D.EASY_VERSION, "at": D.now() - 200,
                                "trigger": "auto", "plugin": D.easy_plugin_mark()}
        self.assertTrue(D.easy_plugin_mark())
        self.collect(self.result())
        self.assertFalse(self.ea()["restart_servers"])


class UpdateCheck(Base):
    def check(self, need=None, latest=NEW):
        with mock.patch.object(D, "github_latest", lambda repo: latest), \
                mock.patch.object(D, "required_version", lambda repo: need):
            return REAL_CHECK(D.APP, notify=True)

    def test_the_required_update_warning_has_a_level_the_dashboard_knows(self):
        D.APP.updates = {}
        with self.added() as new:
            self.check(("9.9.0", "Security fix."))
        warns = [n for n in new if "Required update" in n["title"]]
        self.assertEqual(len(warns), 1, new)
        self.assertEqual(warns[0]["level"], "warning")
        self.assertIn(warns[0]["level"], D.Notifier.COLORS)

    def test_the_release_date_is_only_asked_for_when_automatic_updates_are_on(self):
        meta = release(age=5 * 3600)
        with mock.patch.object(D.SU, "fetch_release", mock.Mock(return_value=meta)) as fetch:
            D.APP.updates = {}
            self.assertIsNone(self.check().get("easy_release"))
            fetch.assert_not_called()
            D.APP.settings.update({"easy_auto_update": True})
            r = self.check()["easy_release"]
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual((r["tag"], r["published_at"], r["digest"]), ("v" + NEW, meta["published_at"], True))
            self.assertLessEqual(abs(r["published"] - (time.time() - 5 * 3600)), 5)
            self.check(latest=D.EASY_VERSION)           # nothing newer: nothing to ask
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect = D.SU.UpdateError("network")
            self.assertEqual(self.check()["easy_release"], r, "offline: keep what we knew")

    def test_the_settings_are_off_by_default_and_in_the_diagnostic_report(self):
        d = D.DEFAULT_SETTINGS
        self.assertEqual((d["easy_auto_update"], d["easy_auto_hour"], d["easy_auto_ack"]), (False, 4, 0))
        with open(os.path.join(os.path.dirname(D.__file__), "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        report = src[src.index("def diagnostic_report():"):]
        # 1.27: the list moved into DIAG_SETTING_KEYS (shared with the feedback report)
        keep = report[report.index("keep = "):report.index("== Dashboard settings ==")]
        self.assertIn("DIAG_SETTING_KEYS", keep)
        self.assertIn("easy_auto_update", D.DIAG_SETTING_KEYS)
        self.assertIn("easy_auto_hour", D.DIAG_SETTING_KEYS)


class Review(Base):
    """Found by the review of 1.18.0."""

    def test_a_newer_release_or_a_younger_one_by_itself_is_quiet_and_tried_again_later(self):
        # the tick works from saved data; when GitHub then says something else, nothing was touched
        for meta, code in ((release("9.9.10"), "wrong_version"), (release(age=3600), "soak")):
            D.APP.state["easy_auto"] = {}
            t = D.now()
            self.ea()["pending"] = {"id": "run-" + code, "version": NEW, "from": D.EASY_VERSION, "at": t, "trigger": "auto"}
            control = mock.Mock(return_value={"ok": True})
            with mock.patch.object(D, "control", control), mock.patch.object(D.SU, "fetch_release", lambda: meta), \
                    self.added() as new:
                D.APP.easy_update_run(NEW, "auto")
            control.assert_not_called()
            self.assertEqual(self.ea()["tried"][NEW]["code"], code)
            self.assertEqual([n for n in new if n["level"] == "error"], [], code)
            D.APP.settings.update({"easy_auto_update": True, "easy_auto_hour": time.localtime().tm_hour})
            with mock.patch.object(D.APP, "easy_start") as start:
                D.APP.easy_next = 0
                D.APP.easy_update_tick()
                start.assert_not_called()               # not the same night...
                self.ea()["tried"][NEW]["at"] = t - D.EASY_AUTO_RETRY - 60
                D.APP.easy_next = 0
                D.APP.easy_update_tick()
                start.assert_called_once_with(NEW, "auto")
            D.APP.settings.update({"easy_auto_update": False})

    def test_by_hand_the_owner_is_told_about_a_newer_release(self):
        self.ea()["pending"] = {"id": "run-m", "version": NEW, "from": D.EASY_VERSION, "at": D.now(), "trigger": "manual"}
        with mock.patch.object(D.SU, "fetch_release", lambda: release("9.9.10")), self.added() as new:
            D.APP.easy_update_run(NEW, "manual")
        self.assertEqual(len([n for n in new if n["level"] == "error" and "wrong_version" in n["message"]]), 1, new)

    def test_an_old_result_on_disk_never_comes_back_as_news(self):
        res = {"id": "run-old", "from": D.EASY_VERSION, "to": NEW, "result": "ok", "code": "", "at": D.now() - 50}
        with mock.patch.object(D, "easy_result", lambda: res):
            with self.added() as new:
                D.APP.easy_collect()
            self.assertEqual(len([n for n in new if n["kind"] == "update"]), 1)
            # many other messages later the short list of what was told no longer has this one
            for i in range(80):
                D.APP.easy_note("other-%d" % i)
            self.assertNotIn("run-old", self.ea()["notified"])
            self.ea()["last"] = None
            with self.added() as new:
                D.APP.easy_collect()
                D.APP.easy_collect()
            self.assertEqual([n for n in new if n["kind"] == "update"], [])
            self.assertIsNone(self.ea()["last"])
        self.assertEqual((D.read_json(D.STATE_FILE, {}).get("easy_auto") or {}).get("seen"), "run-old", "kept over a restart")
        # the next update's result is news again
        res2 = dict(res, id="run-new", at=D.now())
        with mock.patch.object(D, "easy_result", lambda: res2), self.added() as new:
            D.APP.easy_collect()
        self.assertEqual(len([n for n in new if n["kind"] == "update"]), 1)

    def test_the_bar_only_promises_what_will_happen(self):
        D.APP.settings.update({"easy_auto_update": True})
        s = self.o.call("/api/session")[1]["easy_auto"]
        self.assertTrue(s["on"])
        self.assertIsInstance(s["next_window"], int)
        self.assertIsNone(s["last_result"])
        # an older version's failure says nothing about the newest one; the newest one's does
        self.ea()["last"] = {"id": "a", "from": "", "to": "9.9.8", "result": "failed", "code": "died", "at": 1, "trigger": "auto"}
        self.assertIsNone(self.o.call("/api/session")[1]["easy_auto"]["last_result"])
        self.ea()["last"]["to"] = NEW
        self.assertEqual(self.o.call("/api/session")[1]["easy_auto"]["last_result"], "failed")
        # switched on, but it can't install here (any more): no "installs automatically"
        D.APP.settings.update({"rolling": True})
        s = self.o.call("/api/session")[1]["easy_auto"]
        self.assertEqual((s["on"], s["next_window"]), (False, None))
        self.assertTrue(self.o.call("/api/updates")[1]["auto"]["on"], "the Updates page still shows the switch as it is")

    def test_not_in_the_middle_of_a_backup_or_a_mod_update(self):
        for job in ("backup", "mod updates"):
            with mock.patch.object(D.APP, "monitor_job", job):
                self.assertTrue(D.APP.easy_busy(), job)
                st, r, _ = self.o.call("/api/updates/easyinstall", {"version": NEW})
                self.assertEqual((st, r.get("code")), (409, "busy"), r)
        with mock.patch.object(D.APP, "monitor_job", "easyserver update"):
            self.assertFalse(D.APP.easy_busy(), "the tick itself is not in its own way")
        self.assertIsNone(self.ea()["pending"])

    def test_no_backup_or_mod_update_begins_while_an_update_is_pending(self):
        with open(os.path.join(os.path.dirname(D.__file__), "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        loop = src[src.index("    def monitor(self):"):src.index("    # ---------- automatic port forwarding (UPnP)")]
        hold = loop.index('if name in ("backup", "mod updates") and self.easy_auto()["pending"]:')
        self.assertLess(hold, loop.index("self.monitor_job = name"))
        self.assertLess(loop.index("self.monitor_job = name"), loop.index("                    fn()"))
        self.assertIn('("backup", self.backup_tick)', loop)
        self.assertIn('("mod updates", self.mod_update_tick)', loop)
        # a backup that was held catches up: it runs any time after its hour, once a day
        D.APP.settings.update({"backup_on": True, "backup_at": "00:00"})
        saved = D.APP.state.pop("backup_day", None)
        try:
            with mock.patch.object(D.APP, "run_backups") as run:
                D.APP.backup_tick()
                run.assert_called_once()
        finally:
            D.APP.settings.update({"backup_on": False})
            D.APP.state["backup_day"] = saved

    def test_the_computer_does_not_go_to_sleep_in_the_middle_of_an_update(self):
        D.APP.last_use = 0
        with mock.patch.object(D, "online_names", lambda *a, **kw: []):
            self.assertEqual(D.APP.sleep_blockers(), "")
            self.ea()["pending"] = {"id": "p1", "version": NEW, "at": D.now() - 60, "trigger": "auto"}
            self.assertEqual(D.APP.sleep_blockers(), "EasyServer is updating itself")

    def test_nothing_that_only_looks_like_a_yes_turns_it_on(self):
        # "on" must be exactly true with "ack" exactly true
        for body in ({"on": 1, "ack": True}, {"on": "true", "ack": True}, {"on": True, "ack": 1}, {"on": True, "ack": "true"},
                     {"on": True, "ack": [True]}, {"on": True}, {"on": True, "ack": None, "hour": 5}):
            st, r, _ = self.o.call("/api/updates/auto", body)
            self.assertEqual(st, 400, body)
            self.assertFalse(D.APP.settings.get("easy_auto_update"), body)
            self.assertEqual(D.APP.settings.get("easy_auto_ack"), 0, body)
            self.assertEqual(D.APP.settings.get("easy_auto_hour"), 4, "a refused request changes nothing at all")
        # another page's request can't carry the switch along
        self.o.call("/api/updates/check", {"channel": "stable", "easy_auto_update": True, "on": True, "ack": True})
        self.assertFalse(D.APP.settings.get("easy_auto_update"))


if __name__ == "__main__":
    unittest.main()
