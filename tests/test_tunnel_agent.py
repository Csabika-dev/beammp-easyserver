"""Join without port forwarding (tunnel), part 2: downloading, checking, storing the key and running the playit.gg
program (spec tests 1-7, 10, 12 and 14).

No request leaves this computer: the one function that would download (_tunnel_open_raw) is replaced in every test,
the root helper is the harness's fake, and "the playit.gg program" is a few bytes made here (Windows: also a small
Python script started in its place). Both runners are tested on any computer through tunnel_os()."""
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

import harness
from harness import D

HERE = os.path.dirname(os.path.abspath(__file__))
TUNNEL_KEYS = ("tunnel_on", "tunnel_ok", "tunnel_addrs", "tunnel_key_set", "tunnel_version")
PLAT = {"linux": "linux-x86_64", "windows": "windows-x86_64"}
V = D.TUNNEL_AGENT["version"]
KEY = "0123456789abcdef" * 4          # a made-up hex key (playit's keys are hex)

S1 = "Turn on \"Join without port forwarding\" first."
S2 = "Tick the box to confirm you've read what playit.gg does."
S3 = "Not available on this computer: playit.gg has no program for it."
S4 = "A download is already running."
S5 = "The download was sent to an unexpected website - stopped."
S6 = "The download is bigger than expected - stopped."
S7 = ("The downloaded file isn't the one EasyServer expects (its fingerprint doesn't match), so it was deleted and not "
      "run. Try again later; if it keeps happening, tell us on GitHub.")
S8_START = "Couldn't download the playit.gg program ("
S9 = "The secret key looks wrong - copy it again from playit.gg (no spaces)."
S14 = "The server helper didn't answer - try again in a minute."
N1 = "The tunnel keeps stopping"
N2 = "The playit.gg program file was changed"
N3 = "playit.gg program updated"


class FakeResp:
    def __init__(self, data, url=None, length=True):
        self.data, self.pos = data, 0
        self.url = url or "https://release-assets.githubusercontent.com/github-production-release-asset/x"
        self.headers = {"Content-Length": str(len(data))} if length else {}

    def read(self, n=-1):
        b = self.data[self.pos:] if n < 0 else self.data[self.pos:self.pos + n]
        self.pos += len(b)
        return b

    def geturl(self):
        return self.url

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeProc:
    """Stands in for the Windows program: alive until terminate() (or until told to die)."""
    n = 70000

    def __init__(self):
        FakeProc.n += 1
        self.pid, self.rc = FakeProc.n, None

    def poll(self):
        return self.rc

    def terminate(self):
        self.rc = 1

    def wait(self, timeout=None):
        return self.rc


def unchanged_defaults(tc):
    for k in TUNNEL_KEYS:
        tc.assertEqual(D.APP.settings.get(k), D.DEFAULT_SETTINGS[k], k)
    saved = D.read_json(D.SETTINGS_FILE, {})
    for k in TUNNEL_KEYS:
        if k in saved:
            tc.assertEqual(saved[k], D.DEFAULT_SETTINGS[k], "dashboard.json: " + k)


def reset_tunnel():
    j = D.TUNNEL_JOB["job"]
    for _ in range(300):
        if not j or j.get("finished"):
            break
        time.sleep(0.02)
    D.TUNNEL_JOB["job"] = None
    rt = getattr(D.APP, "tunnel", None)
    if rt and rt.proc is not None and isinstance(rt.proc, subprocess.Popen) and rt.proc.poll() is None:
        rt.proc.kill()
        rt.proc.wait(10)
    D.APP.tunnel = D.TunnelRunner(D.APP)
    D.TUNNEL_PROC["pid"] = 0
    D.APP.settings.update({k: copy.deepcopy(D.DEFAULT_SETTINGS[k]) for k in TUNNEL_KEYS})
    with D.LOCK:
        D.APP.state.pop("tunnel_dl", None)
    D.APP.secrets.cache.pop("PLAYIT_SECRET", None)
    harness.FAKE_SECRETS.pop("PLAYIT_SECRET", None)
    if D.IS_WIN:
        D.APP.secrets._win_write("PLAYIT_SECRET", "")
    shutil.rmtree(D.TUNNEL_DIR, ignore_errors=True)


class Base(unittest.TestCase):
    MODE = "linux"

    def setUp(self):
        self.owner = harness.owner()
        reset_tunnel()
        self.addCleanup(reset_tunnel)
        self.fake = b"#!fake playit program\n" + bytes(range(256)) * 40
        self.name = "playit-linux-amd64" if self.MODE == "linux" else "playitd-windows-x86_64-signed.exe"
        self.calls, self.answers, self.opened, self.notes, self.spawned = [], {}, [], [], []
        self.serve = lambda url: FakeResp(self.fake)
        self.unit = {"ActiveState": "inactive"}
        self.running = set()
        self.t = [1800000000]
        tmp = tempfile.mkdtemp(prefix="es-tunnel-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = tmp

        def ctl(action, timeout=240, **kw):
            self.calls.append((action, dict(kw)))
            a = self.answers.get(action)
            if a is not None:
                return a(kw) if callable(a) else dict(a)
            return harness.fake_control(action, timeout, **kw)

        def opener(url):
            self.opened.append(url)
            return self.serve(url)

        def status(mgr):
            return {"state": "running" if mgr.inst.id in self.running else "stopped", "pid": 0, "uptime": 0, "restarts": 0}

        def spawn(cmd, cwd, env):
            with open(cmd[cmd.index("--secret-path") + 1], encoding="ascii") as f:
                secret = f.read()
            p = FakeProc()
            self.spawned.append({"cmd": cmd, "cwd": cwd, "env": env, "secret": secret, "proc": p})
            return p

        for target, attr, kw in ((D, "control", {"side_effect": ctl}),
                                 (D, "tunnel_os", {"return_value": self.MODE}),
                                 (D, "tunnel_platform", {"return_value": PLAT[self.MODE]}),
                                 (D, "_tunnel_open_raw", {"side_effect": opener}),
                                 (D, "tunnel_unit_show", {"side_effect": lambda: dict(self.unit)}),
                                 (D, "TUNNEL_UNIT_FILE", {"new": os.path.join(tmp, "beammp-tunnel.service")}),
                                 (D, "tunnel_win_spawn", {"side_effect": spawn}),
                                 (D, "tunnel_clock", {"side_effect": lambda: self.t[0]}),
                                 (D.ServerManager, "status", {"new": status}),
                                 (D.APP.notifier, "add", {"side_effect": lambda *a, **kw: self.notes.append(a)})):
            p = mock.patch.object(target, attr, **kw)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(D.TUNNEL_AGENT["assets"], {PLAT[self.MODE]: (self.name, hashlib.sha256(self.fake).hexdigest())})
        p.start()
        self.addCleanup(p.stop)

    # ---------- helpers
    def tunnel_calls(self, status=False):
        """The root helper calls; the read-only "tunnel-status" (the tick's fence check) only when asked."""
        return [c for c in self.calls if c[0].startswith("tunnel-") and (status or c[0] != "tunnel-status")]

    def wait_job(self):
        for _ in range(500):
            j = D.TUNNEL_JOB["job"]
            if j and j.get("finished"):
                return j
            time.sleep(0.02)
        self.fail("the download didn't finish")

    def note_titles(self):
        return [a[1] for a in self.notes]

    def last_activity(self, want=None):
        """The newest activity line (written right after the answer went out, so it may take a moment)."""
        got = None
        for _ in range(100):
            rows = D.read_activity(1)
            got = rows[0]["action"] if rows else None
            if want is None or got == want:
                break
            time.sleep(0.02)
        return got

    def switch_on(self):
        st, j, _ = self.owner.call("/api/tunnel/switch", {"on": True, "accept": "playit"})
        self.assertEqual(st, 200, j)
        return j

    def ready(self, key=True, addrs=None, version=True):
        """On, the pinned program installed (Windows: the fake file in place) and a key saved."""
        upd = {"tunnel_on": True, "tunnel_ok": "playit", "tunnel_key_set": key,
               "tunnel_addrs": {"main": "abc.gl.at.ply.gg:12345"} if addrs is None else addrs,
               "tunnel_version": V if version else ""}
        D.APP.settings.update(upd)
        if self.MODE == "windows" and version:
            os.makedirs(D.TUNNEL_DIR, exist_ok=True)
            with open(D.tunnel_exe(), "wb") as f:
                f.write(self.fake)
        if self.MODE == "windows" and key:
            D.APP.secrets.set("PLAYIT_SECRET", KEY)

    def tick(self, dt=10):
        self.t[0] += dt
        D.APP.tunnel_tick()


# ----------------------------------------------------------------------------- test 1
class OffIsNothing(Base):
    def check_off(self):
        self.opened.clear()
        for _ in range(3):
            self.tick()
        self.assertFalse(os.path.exists(D.TUNNEL_DIR))
        unchanged_defaults(self)
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(self.opened, [])
        self.assertEqual(self.spawned, [])
        self.assertEqual(D.TUNNEL_PROC["pid"], 0)
        self.assertNotIn("tunnel_dl", D.APP.state)
        self.assertEqual(D.APP.tunnel.state(), "off")

    def test_linux(self):
        self.running.add("main")                  # even with a server running
        with mock.patch.object(D, "tunnel_unit_show", side_effect=AssertionError("asked systemd while off")):
            self.check_off()

    def test_windows(self):
        with mock.patch.object(D, "tunnel_os", return_value="windows"), \
                mock.patch.object(D, "tunnel_platform", return_value="windows-x86_64"), \
                mock.patch.object(D, "win_proc_alive", side_effect=AssertionError("looked for a process while off")):
            self.running.add("main")
            self.check_off()

    def test_other_settings_saved_keep_the_defaults(self):
        st, j, _ = self.owner.call("/api/settings", {"auto_restart": True})
        self.assertEqual(st, 200, j)
        unchanged_defaults(self)
        self.assertFalse(os.path.exists(D.TUNNEL_DIR))

    def test_resume_and_start_look_too_but_do_nothing(self):
        D.APP.tunnel.booted = False
        with mock.patch.object(D.APP, "save_state"), mock.patch.object(D.APP.bot, "reconnect"), \
                mock.patch.object(D, "set_wake_timer"):
            D.APP.on_resume(600)
        self.assertTrue(D.APP.tunnel.booted)
        self.assertEqual(self.tunnel_calls(), [])
        self.assertFalse(os.path.exists(D.TUNNEL_DIR))

    def test_wired_into_the_monitor_and_the_start(self):
        with open(D.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('("upnp", self.upnp_tick), ("tunnel", self.tunnel_tick)', src)
        main = src[src.index("\ndef main():"):]
        self.assertLess(main.index("APP.tunnel.boot()"), main.index("httpd = Server("), "adopted before answering anyone")
        self.assertIn("threading.Thread(target=APP.tunnel_tick", main)

    def test_container_does_nothing(self):
        D.APP.settings.update({"tunnel_on": True})
        with mock.patch.object(D, "CONTAINER", "docker"):
            self.tick()
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(self.opened, [])
        for r in ("/api/tunnel", "/api/tunnel/switch", "/api/tunnel/download", "/api/tunnel/key", "/api/tunnel/remove"):
            self.assertIn(r, D.CONTAINER_OFF)
        self.assertIn("tunnel_on", D.CONTAINER_OFF_SETTINGS)


# ----------------------------------------------------------------------------- test 2
class Roles(Base):
    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = harness.Client(self.owner.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    POSTS = (("/api/tunnel/switch", {"on": True, "accept": "playit"}), ("/api/tunnel/download", {}),
             ("/api/tunnel/key", {"key": KEY}), ("/api/tunnel/remove", {}))

    def test_viewers_and_moderators_see_nothing(self):
        for role in ("viewer", "moderator"):
            c = self.user("tun" + role[:3], role)
            self.assertEqual(c.call("/api/tunnel")[0], 403, role)
            for path, body in self.POSTS:
                self.assertEqual(c.call(path, body)[0], 403, (role, path))
        unchanged_defaults(self)

    def test_admins_read_but_never_change(self):
        self.ready()
        a = self.user("tunadmin", "admin")
        st, j, _ = a.call("/api/tunnel")
        self.assertEqual(st, 200, j)
        self.assertIs(j["key"], True)
        self.assertNotIn(KEY, json.dumps(j))
        self.assertEqual(j["company"], "playit.gg")
        self.assertEqual(j["version"], V)
        for path, body in self.POSTS:
            st, r, _ = a.call(path, body)
            self.assertEqual(st, 403, (path, r))
        self.assertEqual(self.tunnel_calls(status=True), [("tunnel-status", {})], "reading asks the helper for facts, nothing else")
        self.assertTrue(D.APP.settings.get("tunnel_on"))

    def test_custom_role_with_every_group_cant_change_it(self):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Everything", "perms": list(D.PERM_IDS)})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        c = self.user("tuncustom", r["id"])
        for path, body in self.POSTS:
            self.assertEqual(c.call(path, body)[0], 403, path)
        for path in ("/api/tunnel/switch", "/api/tunnel/download", "/api/tunnel/key", "/api/tunnel/remove"):
            self.assertEqual(D.perm_group("POST", path), "owner")
            self.assertNotIn(path, D._PG_EXACT)
        unchanged_defaults(self)

    def test_owner_needs_the_csrf_token(self):
        c = harness.Client(self.owner.base)
        c.jar, c.op = self.owner.jar, self.owner.op           # logged in, but no X-ES-CSRF header
        st, _, _ = c.call("/api/tunnel/switch", {"on": True, "accept": "playit"})
        self.assertEqual(st, 403)
        unchanged_defaults(self)
        self.assertEqual(self.opened, [])


# ----------------------------------------------------------------------------- test 4
class Switch(Base):
    def test_without_the_tick_nothing_happens(self):
        for body in ({"on": True}, {"on": True, "accept": "yes"}, {"on": True, "accept": True}):
            st, j, _ = self.owner.call("/api/tunnel/switch", body)
            self.assertEqual((st, j.get("error")), (400, S2))
        unchanged_defaults(self)
        self.assertFalse(os.path.exists(D.TUNNEL_DIR))
        self.assertEqual(self.opened, [])

    def test_no_program_for_this_computer(self):
        with mock.patch.object(D, "tunnel_platform", return_value=None):
            st, j, _ = self.owner.call("/api/tunnel/switch", {"on": True, "accept": "playit"})
            self.assertEqual((st, j.get("error")), (400, S3))
            self.assertEqual(self.owner.call("/api/tunnel")[1]["why"], S3)
        unchanged_defaults(self)

    def test_on_downloads_from_the_pin_table_only(self):
        st, j, _ = self.owner.call("/api/tunnel/switch", {"on": True, "accept": "playit", "url": "https://evil.example/x",
                                                          "version": "9.9.9", "asset": "evil", "repo": "a/b"})
        self.assertEqual(st, 200, j)
        self.wait_job()
        self.assertTrue(D.APP.settings.get("tunnel_on"))
        self.assertEqual(D.APP.settings.get("tunnel_ok"), "playit")
        self.assertEqual(self.opened, ["https://github.com/playit-cloud/playit-agent/releases/download/v%s/%s" % (V, self.name)])
        self.assertEqual(D.APP.settings.get("tunnel_version"), V)

    def test_off_keeps_program_key_and_addresses(self):
        self.ready()
        self.running.add("main")
        self.answers["tunnel-start"] = lambda kw: (self.unit.update(ActiveState="active"), {"ok": True})[1]
        self.tick()
        st, j, _ = self.owner.call("/api/tunnel/switch", {"on": False})
        self.assertEqual((st, j.get("note")), (200, "Tunnel turned off."))
        self.assertEqual(self.tunnel_calls()[-1][0], "tunnel-stop")
        self.assertFalse(D.APP.settings.get("tunnel_on"))
        self.assertEqual(D.APP.settings.get("tunnel_version"), V)
        self.assertTrue(D.APP.settings.get("tunnel_key_set"))
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": "abc.gl.at.ply.gg:12345"})
        self.assertEqual(j["tunnel"]["state"], "off")

    def test_activity_log_line(self):
        self.switch_on()
        self.wait_job()
        self.assertEqual(self.last_activity(), "Join without port forwarding: True")


# ----------------------------------------------------------------------------- test 5
class DownloadLinux(Base):
    def test_good_file_goes_to_the_root_helper_with_only_the_version(self):
        seen = {}

        def install(kw):
            ok = os.path.join(D.TUNNEL_DIR, "playit-%s.ok" % V)
            with open(ok, "rb") as f:
                seen["sha"] = hashlib.sha256(f.read()).hexdigest()
            return {"ok": True, "msg": "installed"}
        self.answers["tunnel-install"] = install
        self.switch_on()
        j = self.wait_job()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["note"], "Downloaded and checked playit.gg %s." % V)
        self.assertEqual(self.tunnel_calls(), [("tunnel-install", {"version": V})])
        self.assertEqual(seen["sha"], hashlib.sha256(self.fake).hexdigest())
        self.assertEqual(os.listdir(D.TUNNEL_DIR), [], "the .ok file is deleted after the helper answered")
        self.assertEqual(D.APP.settings.get("tunnel_version"), V)
        self.assertEqual(self.owner.call("/api/tunnel")[1]["installed"], V)

    def test_helper_refuses_or_doesnt_answer(self):
        for answer, text in (({"ok": False, "msg": "timed out waiting for the server helper"}, S14),
                             ({"ok": False, "code": "not_file", "msg": "not a regular file"},
                              "Couldn't install the playit.gg program - press Download again."),
                             ({"ok": False, "code": "hash", "msg": "x"}, S7)):
            self.answers["tunnel-install"] = answer
            D.TUNNEL_JOB["job"] = None
            D.APP.settings.update({"tunnel_on": True})
            st, j, _ = self.owner.call("/api/tunnel/download", {})
            self.assertEqual(st, 200, j)
            j = self.wait_job()
            self.assertEqual((j["ok"], j["error"]), (False, text))
            self.assertEqual(os.listdir(D.TUNNEL_DIR), [])
            self.assertEqual(D.APP.settings.get("tunnel_version"), "")

    def test_wrong_fingerprint(self):
        self.fake_served = self.fake[:-1] + b"X"
        self.serve = lambda url: FakeResp(self.fake_served)
        self.switch_on()
        j = self.wait_job()
        self.assertEqual((j["ok"], j["error"]), (False, S7))
        self.assertEqual(os.listdir(D.TUNNEL_DIR), [], "deleted, not run")
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(D.APP.settings.get("tunnel_version"), "")
        self.assertEqual(D.APP.tunnel.state(), "not_installed")

    def test_too_big(self):
        for length in (True, False):
            with mock.patch.dict(D.TUNNEL_AGENT, {"max_bytes": 1000}):
                self.serve = lambda url, length=length: FakeResp(self.fake, length=length)
                D.TUNNEL_JOB["job"] = None
                D.APP.settings.update({"tunnel_on": True})
                self.owner.call("/api/tunnel/download", {})
                j = self.wait_job()
            self.assertEqual((j["ok"], j["error"]), (False, S6), length)
            self.assertEqual(os.listdir(D.TUNNEL_DIR), [])

    def test_sent_to_another_website(self):
        self.serve = lambda url: FakeResp(self.fake, url="https://evil.example/playit")
        self.switch_on()
        j = self.wait_job()
        self.assertEqual((j["ok"], j["error"]), (False, S5))
        self.assertEqual(os.listdir(D.TUNNEL_DIR), [])
        self.assertEqual(self.tunnel_calls(), [])

    def test_every_redirect_step_is_checked(self):
        h = D._TunnelRedirect()
        req = urllib.request.Request("https://github.com/playit-cloud/playit-agent/releases/download/v1/x")
        for bad in ("https://evil.example/x", "http://objects.githubusercontent.com/x", "//evil.example/x",
                    "https://github.com.evil.example/x"):
            with self.assertRaises(D.TunnelError) as e:
                h.redirect_request(req, None, 302, "Found", {}, bad)
            self.assertEqual(str(e.exception), S5)
        ok = h.redirect_request(req, None, 302, "Found", {}, "https://release-assets.githubusercontent.com/a?b=c")
        self.assertEqual(ok.full_url, "https://release-assets.githubusercontent.com/a?b=c")
        with self.assertRaises(D.TunnelError):
            D.tunnel_get("https://evil.example/x")                 # never even asked

    def test_no_internet(self):
        def down(url):
            raise urllib.error.URLError("no route")
        self.serve = down
        self.switch_on()
        j = self.wait_job()
        self.assertFalse(j["ok"])
        self.assertTrue(j["error"].startswith(S8_START), j["error"])
        self.assertTrue(j["error"].endswith("). Check the internet connection and try again."), j["error"])
        self.assertEqual(D.APP.tunnel.state(), "not_installed")

    def test_download_needs_the_switch_and_one_at_a_time(self):
        st, j, _ = self.owner.call("/api/tunnel/download", {})
        self.assertEqual((st, j.get("error")), (400, S1))
        self.assertEqual(self.opened, [])
        unchanged_defaults(self)
        gate = threading.Event()

        def slow(url):
            gate.wait(10)
            return FakeResp(self.fake)
        self.serve = slow
        self.switch_on()
        st, j, _ = self.owner.call("/api/tunnel/download", {})
        self.assertEqual((st, j.get("error")), (429, S4))
        self.assertEqual(self.owner.call("/api/tunnel")[1]["state"], "downloading")
        gate.set()
        self.wait_job()

    def test_turned_off_during_the_download(self):
        gate = threading.Event()

        def slow(url):
            gate.wait(10)
            return FakeResp(self.fake)
        self.serve = slow
        self.switch_on()
        self.owner.call("/api/tunnel/switch", {"on": False})
        gate.set()
        j = self.wait_job()
        self.assertFalse(j["ok"])
        self.assertEqual(os.listdir(D.TUNNEL_DIR), [])
        self.assertEqual([c for c in self.tunnel_calls() if c[0] == "tunnel-install"], [])
        self.assertEqual(D.APP.settings.get("tunnel_version"), "")


class DownloadWindows(Base):
    MODE = "windows"

    def test_good_file_is_put_in_place(self):
        self.switch_on()
        j = self.wait_job()
        self.assertTrue(j["ok"], j)
        with open(D.tunnel_exe(), "rb") as f:
            self.assertEqual(f.read(), self.fake)
        self.assertEqual(sorted(os.listdir(D.TUNNEL_DIR)), ["playit-%s.exe" % V])
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(D.APP.settings.get("tunnel_version"), V)

    def test_older_versions_are_deleted(self):
        os.makedirs(D.TUNNEL_DIR)
        for n in ("playit-1.9.0.exe", "playit-2.0.1.exe", "playit-2.0.1.part", "keep.txt"):
            with open(os.path.join(D.TUNNEL_DIR, n), "wb") as f:
                f.write(b"old")
        self.switch_on()
        self.assertTrue(self.wait_job()["ok"])
        self.assertEqual(sorted(os.listdir(D.TUNNEL_DIR)), ["keep.txt", "playit-%s.exe" % V])

    def test_wrong_fingerprint(self):
        self.serve = lambda url: FakeResp(b"something else")
        self.switch_on()
        j = self.wait_job()
        self.assertEqual((j["ok"], j["error"]), (False, S7))
        self.assertEqual(os.listdir(D.TUNNEL_DIR), [])


# ----------------------------------------------------------------------------- test 6
class HashAtStart(Base):
    MODE = "windows"

    def test_one_changed_byte_stops_the_start(self):
        self.ready()
        with open(D.tunnel_exe(), "r+b") as f:
            f.seek(100)
            f.write(b"\x00" if self.fake[100:101] != b"\x00" else b"\x01")
        self.running.add("main")
        for _ in range(4):
            self.tick()
        self.assertEqual(self.spawned, [])
        self.assertEqual(D.APP.tunnel.state(), "changed")
        self.assertEqual(self.note_titles().count(N2), 1)
        self.assertEqual(self.owner.call("/api/tunnel")[1]["state"], "changed")
        self.assertFalse(os.path.exists(D.tunnel_path("secret")))
        # "Download again" puts the right file back and it starts
        self.owner.call("/api/tunnel/download", {})
        self.assertTrue(self.wait_job()["ok"])
        self.tick()
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(D.APP.tunnel.state(), "starting")

    def test_missing_file_means_download_again(self):
        self.ready()
        os.remove(D.tunnel_exe())
        self.running.add("main")
        self.tick()
        self.assertEqual(self.spawned, [])
        self.assertEqual(D.APP.settings.get("tunnel_version"), "")


class HashAtStartLinux(Base):
    def test_root_helper_says_changed(self):
        self.ready()
        self.running.add("main")
        self.answers["tunnel-start"] = {"ok": False, "code": "changed", "msg": "the program file was changed"}
        for _ in range(5):
            self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start"])
        self.assertEqual(D.APP.tunnel.state(), "changed")
        self.assertEqual(self.note_titles().count(N2), 1)

    def test_nft_missing(self):
        self.ready()
        self.running.add("main")
        self.answers["tunnel-start"] = {"ok": False, "code": "no_nft", "msg": "x"}
        for _ in range(5):
            self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start"], "not every 10 seconds")
        info = self.owner.call("/api/tunnel")[1]
        self.assertEqual(info["state"], "failed")
        self.assertEqual(info["error"], D.TUNNEL_T_NO_NFT)


# ----------------------------------------------------------------------------- test 7
class KeyLinux(Base):
    def everywhere_but_not_the_key(self, key):
        seen = []
        for path in ("/api/tunnel", "/api/settings", "/api/activity", "/api/notifications", "/api/servers"):
            st, j, _ = self.owner.call(path)
            seen.append(json.dumps(j))
        zp = os.path.join(self.tmp, "export.zip")
        D.build_export(zp, False)
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                seen.append(z.read(n).decode("utf-8", "replace"))
        with mock.patch.object(D, "health_report", return_value={"checks": []}), \
                mock.patch.object(D, "network_check", return_value={"checks": [], "tips": []}):
            report = D.diagnostic_report()
        seen.append(report)
        self.assertIn('"tunnel_on": true', report)
        self.assertIn('"tunnel_state": ', report)
        with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
            seen.append(f.read())
        with open(D.SETTINGS_FILE, encoding="utf-8") as f:
            seen.append(f.read())
        for text in seen:
            self.assertNotIn(key, text)

    def test_saved_through_the_root_helper_only(self):
        self.switch_on()
        self.wait_job()
        st, j, _ = self.owner.call("/api/tunnel/key", {"key": "  " + KEY + " "})
        self.assertEqual((st, j.get("note")), (200, "Key saved."))
        self.assertIn(("tunnel-key", {"value": KEY}), self.calls)
        self.assertNotIn("set-secret", [c[0] for c in self.calls])
        self.assertNotIn("PLAYIT_SECRET", harness.FAKE_SECRETS)
        self.assertNotIn("PLAYIT_SECRET", D.APP.secrets.cache)
        self.assertTrue(D.APP.settings.get("tunnel_key_set"))
        self.assertEqual(self.last_activity("Saved the playit.gg secret key"), "Saved the playit.gg secret key")
        self.everywhere_but_not_the_key(KEY)
        # an empty key deletes it
        st, j, _ = self.owner.call("/api/tunnel/key", {"key": ""})
        self.assertEqual((st, j.get("note")), (200, "Saved."))
        self.assertIn(("tunnel-key", {"value": ""}), self.calls)
        self.assertFalse(D.APP.settings.get("tunnel_key_set"))

    def test_wrong_keys(self):
        self.switch_on()
        self.wait_job()
        for bad in ("abc", KEY + " x", "zz" * 20, '"' + KEY + '"', KEY + "\n" + KEY, None, 5, ["x"]):
            st, j, _ = self.owner.call("/api/tunnel/key", {"key": bad})
            self.assertEqual((st, j.get("error")), (400, S9), bad)
        self.assertEqual([c for c in self.calls if c[0] == "tunnel-key"], [])
        if self.MODE != "linux":
            return
        self.answers["tunnel-key"] = {"ok": False, "code": "bad_key", "msg": "invalid key"}
        self.assertEqual(self.owner.call("/api/tunnel/key", {"key": KEY})[1].get("error"), S9)
        self.answers["tunnel-key"] = {"ok": False, "msg": "timed out waiting for the server helper"}
        st, j, _ = self.owner.call("/api/tunnel/key", {"key": KEY})
        self.assertEqual((st, j.get("error")), (503, S14))
        self.assertFalse(D.APP.settings.get("tunnel_key_set"))

    def test_needs_the_switch(self):
        st, j, _ = self.owner.call("/api/tunnel/key", {"key": KEY})
        self.assertEqual((st, j.get("error")), (400, S1))
        self.assertEqual(self.tunnel_calls(), [])
        unchanged_defaults(self)

    def test_remove(self):
        self.ready()
        self.answers["tunnel-remove"] = {"ok": False, "msg": "timed out waiting for the server helper"}
        st, j, _ = self.owner.call("/api/tunnel/remove", {})
        self.assertEqual((st, j.get("error")), (503, S14))
        self.assertTrue(D.APP.settings.get("tunnel_on"))
        del self.answers["tunnel-remove"]
        st, j, _ = self.owner.call("/api/tunnel/remove", {})
        self.assertEqual((st, j.get("note")), (200, "Removed the playit.gg program and its key from this computer."))
        self.assertEqual(self.tunnel_calls()[-1], ("tunnel-remove", {}))
        for k, want in (("tunnel_on", False), ("tunnel_ok", ""), ("tunnel_key_set", False), ("tunnel_version", "")):
            self.assertEqual(D.APP.settings.get(k), want, k)
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": "abc.gl.at.ply.gg:12345"}, "kept")

    def test_status_from_the_helper_only_when_the_card_is_open(self):
        self.ready()
        self.answers["tunnel-status"] = {"ok": True, "installed": "", "key": True, "nft": False}
        for _ in range(3):
            self.tick()
        self.assertNotIn("tunnel-status", [c[0] for c in self.calls])
        self.owner.call("/api/tunnel")
        self.owner.call("/api/tunnel")
        self.assertEqual([c[0] for c in self.calls].count("tunnel-status"), 1, "at most once a minute")
        self.assertEqual(D.APP.settings.get("tunnel_version"), "", "the helper's word counts")


class KeyWindows(KeyLinux):
    MODE = "windows"

    def test_saved_through_the_root_helper_only(self):
        pass

    def test_status_from_the_helper_only_when_the_card_is_open(self):
        pass

    def test_remove(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.assertEqual(len(self.spawned), 1)
        st, j, _ = self.owner.call("/api/tunnel/remove", {})
        self.assertEqual(st, 200, j)
        self.assertEqual(self.spawned[0]["proc"].rc, 1, "stopped")
        self.assertFalse(os.path.exists(D.TUNNEL_DIR))
        self.assertFalse(D.APP.secrets.has("PLAYIT_SECRET"))
        self.assertEqual(D.TUNNEL_PROC["pid"], 0)
        self.assertEqual(self.tunnel_calls(), [])

    def test_saved_encrypted_and_never_shown(self):
        self.switch_on()
        self.wait_job()
        st, j, _ = self.owner.call("/api/tunnel/key", {"key": KEY})
        self.assertEqual((st, j.get("note")), (200, "Key saved."))
        self.assertEqual(D.APP.secrets.get("PLAYIT_SECRET"), KEY)
        if D.IS_WIN:
            with open(D.APP.secrets.file, encoding="utf-8") as f:
                self.assertNotIn(KEY, f.read(), "DPAPI-encrypted")
        self.assertFalse(os.path.exists(D.tunnel_path("secret")), "no key file while the program doesn't run")
        self.everywhere_but_not_the_key(KEY)
        self.assertEqual(self.tunnel_calls(), [])


# ----------------------------------------------------------------------------- test 10
class TickLinux(Base):
    def setUp(self):
        super().setUp()
        self.answers["tunnel-start"] = lambda kw: (self.unit.update(ActiveState="active"), {"ok": True, "msg": "started"})[1]
        self.answers["tunnel-stop"] = lambda kw: (self.unit.update(ActiveState="inactive"), {"ok": True, "msg": "stopped"})[1]

    def test_start_once_stop_after_five_minutes(self):
        self.ready()
        self.tick()
        self.assertEqual(self.tunnel_calls(), [], "no server runs")
        self.assertEqual(D.APP.tunnel.state(), "waiting")
        self.running.add("main")
        self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-start", {"ports": [30814]})])
        for _ in range(5):
            self.tick()
        self.assertEqual(len(self.tunnel_calls()), 1, "nothing more while nothing changes")
        self.assertEqual(D.APP.tunnel.state(), "running")
        self.running.clear()
        self.tick(290)
        self.assertEqual(len(self.tunnel_calls()), 1, "5 minutes' grace")
        self.tick(20)
        self.assertEqual(self.tunnel_calls()[-1], ("tunnel-stop", {}))
        for _ in range(3):
            self.tick()
        self.assertEqual(len(self.tunnel_calls()), 2)
        self.assertEqual(D.APP.tunnel.state(), "waiting")

    def test_a_server_without_an_address_doesnt_start_it(self):
        self.ready(addrs={})
        self.running.add("main")
        self.tick()
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(D.APP.tunnel.state(), "no_address")
        D.APP.settings.update({"tunnel_addrs": {"main": "a.b.c:1"}, "tunnel_key_set": False})
        self.tick()
        self.assertEqual(self.tunnel_calls(), [])
        self.assertEqual(D.APP.tunnel.state(), "no_key")

    def test_game_port_changed(self):
        self.ready()
        self.running.add("main")
        self.tick()
        with mock.patch.object(D.TunnelRunner, "ports", return_value=[30900]):
            self.tick()
            self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-start", {"ports": [30814]}), ("tunnel-start", {"ports": [30900]})])

    def test_crashing(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.unit["ActiveState"] = "failed"               # systemd gave up after 3 tries (StartLimitBurst)
        for _ in range(5):
            self.tick()
        self.assertEqual(self.note_titles().count(N1), 1)
        self.assertEqual(D.APP.tunnel.state(), "crashing")
        self.assertEqual(len(self.tunnel_calls()), 1)
        self.tick(14 * 60)
        self.assertEqual(len(self.tunnel_calls()), 1, "quiet for 15 minutes")
        self.tick(70)
        self.assertEqual(self.tunnel_calls()[-1][0], "tunnel-start")
        self.assertEqual(self.note_titles().count(N1), 1)

    def test_three_quick_ends_count_as_crashing_too(self):
        self.ready()
        self.running.add("main")
        self.answers["tunnel-start"] = {"ok": True}       # starts, but ends again at once (inactive)
        for _ in range(6):
            self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start"] * 3)
        self.assertEqual(self.note_titles().count(N1), 1)

    def test_new_key_restarts_it(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.owner.call("/api/tunnel/key", {"key": KEY})
        self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start", "tunnel-key", "tunnel-stop", "tunnel-start"])

    def test_dashboard_restart_sends_the_fence_once(self):
        self.ready()
        self.unit["ActiveState"] = "active"
        self.running.add("main")
        self.tick()
        self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-start", {"ports": [30814]})])

    def test_a_flushed_fence_is_put_back(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-start", {"ports": [30814]})])
        fence = {"nft": True}
        self.answers["tunnel-status"] = lambda kw: {"ok": True, "installed": V, "key": True, "nft": fence["nft"]}
        for _ in range(12):                               # 2 minutes, fence there: asked at most once a minute
            self.tick()
        st = [c for c in self.calls if c[0] == "tunnel-status"]
        self.assertTrue(1 <= len(st) <= 2, st)
        self.assertEqual(len(self.tunnel_calls()), 1, "nothing written while the fence is there")
        starts = list(D.APP.tunnel.starts)
        fence["nft"] = False                              # "nft flush ruleset" - the program keeps running
        self.answers["tunnel-start"] = lambda kw: (fence.update(nft=True), {"ok": True, "msg": "started"})[1]
        for _ in range(7):
            self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-start", {"ports": [30814]})] * 2)
        self.assertEqual(self.note_titles().count("The tunnel's safety rule was removed"), 1)
        self.assertEqual(D.APP.tunnel.starts, starts, "not counted as a start (no crash notice from flushes)")
        fence["nft"] = False                              # again within 6 hours: put back, no second notice
        for _ in range(7):
            self.tick()
        self.assertEqual(len(self.tunnel_calls()), 3)
        self.assertEqual(self.note_titles().count("The tunnel's safety rule was removed"), 1)

    def test_a_fence_that_cant_be_put_back_stops_the_program(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.answers["tunnel-status"] = {"ok": True, "installed": V, "key": True, "nft": False}
        self.answers["tunnel-start"] = {"ok": False, "code": "nft_failed"}
        for _ in range(7):
            self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start", "tunnel-start", "tunnel-stop"])
        self.assertEqual(self.unit["ActiveState"], "inactive")
        # the card says why, as after a start that failed
        self.assertEqual(D.APP.tunnel.error, D.TUNNEL_T_START % "nft_failed")

    def test_a_fence_lost_with_nftables_gone_says_so(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.answers["tunnel-status"] = {"ok": True, "installed": V, "key": True, "nft": False}
        self.answers["tunnel-start"] = {"ok": False, "code": "no_nft"}
        for _ in range(7):
            self.tick()
        self.assertEqual(D.APP.tunnel.error, D.TUNNEL_T_NO_NFT)
        self.assertIsNone(D.APP.tunnel.sent)

    def test_a_helper_that_doesnt_answer_the_fence_check_is_asked_less_often(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.answers["tunnel-status"] = {"ok": False, "msg": "timed out waiting for the server helper"}
        for _ in range(30):                               # 5 minutes
            self.tick()
        st = [c for c in self.calls if c[0] == "tunnel-status"]
        self.assertEqual(len(st), 1, "each try waits up to 15 s with the runner's lock held")
        self.assertEqual(len(self.tunnel_calls()), 1, "nothing is stopped or started on a guess")

    def test_off_stops_a_unit_that_still_runs(self):
        with open(D.TUNNEL_UNIT_FILE, "w") as f:
            f.write("[Unit]\n")
        self.unit["ActiveState"] = "active"
        self.tick()
        self.assertEqual(self.tunnel_calls(), [("tunnel-stop", {})])
        self.tick()
        self.assertEqual(len(self.tunnel_calls()), 1)


class TickWindows(Base):
    MODE = "windows"

    def test_start_with_a_clean_environment_and_stop(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.assertEqual(len(self.spawned), 1)
        sp = self.spawned[0]
        exe = D.tunnel_exe()
        self.assertEqual(sp["cmd"][0], exe)
        self.assertEqual(sp["cmd"][1:], ["--secret-path", D.tunnel_path("secret"), "--socket-path", sp["cmd"][4],
                                         "--cert-dir", os.path.join(D.tunnel_path("state"), "certs")])
        self.assertRegex(sp["cmd"][4], r"^\\\\\.\\pipe\\beammp-easyserver-playitd-[0-9a-f]{16}$")
        self.assertEqual(sp["secret"].strip(), KEY)
        self.assertEqual(set(sp["env"]), {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "APPDATA", "LOCALAPPDATA",
                                          "PROGRAMDATA"})
        self.assertNotIn(KEY, json.dumps(sp["env"]) + " ".join(sp["cmd"]), "never on the command line")
        self.assertTrue(sp["env"]["APPDATA"].startswith(D.TUNNEL_DIR))
        self.assertEqual(D.TUNNEL_PROC["pid"], sp["proc"].pid, "gate() knows it from the start")
        pidfile = D.read_json(D.tunnel_path("agent.pid"), {})
        self.assertEqual((pidfile["pid"], pidfile["exe"]), (sp["proc"].pid, exe))
        for _ in range(3):
            self.tick()
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(D.APP.tunnel.state(), "running")
        self.running.clear()
        self.tick(400)
        self.assertEqual(sp["proc"].rc, 1)
        self.assertEqual(D.TUNNEL_PROC["pid"], 0)
        self.assertFalse(os.path.exists(D.tunnel_path("secret")), "the key file goes when the program stops")
        self.assertFalse(os.path.exists(D.tunnel_path("agent.pid")))
        self.assertEqual(self.tunnel_calls(), [])

    def test_three_fast_failures(self):
        self.ready()
        self.running.add("main")

        def dying(cmd, cwd, env):
            p = FakeProc()
            p.rc = 1
            self.spawned.append({"proc": p})
            return p
        with mock.patch.object(D, "tunnel_win_spawn", side_effect=dying):
            for _ in range(8):
                self.tick()
            self.assertEqual(len(self.spawned), 3)
            self.assertEqual(self.note_titles().count(N1), 1)
            self.assertEqual(D.APP.tunnel.state(), "crashing")
            self.assertFalse(os.path.exists(D.tunnel_path("secret")))
            self.tick(14 * 60)
            self.assertEqual(len(self.spawned), 3, "quiet for 15 minutes")
            self.tick(70)
            self.assertEqual(len(self.spawned), 4)

    def test_adopted_after_a_dashboard_restart_or_stopped_when_off(self):
        self.ready()
        exe = D.tunnel_exe()
        D.write_json(D.tunnel_path("agent.pid"), {"pid": 4321, "exe": exe, "started": 1})
        with open(D.tunnel_path("secret"), "w") as f:
            f.write(KEY)
        alive = {4321: exe}
        with mock.patch.object(D, "win_proc_alive", side_effect=lambda pid, e: alive.get(pid) == e), \
                mock.patch.object(D, "win_proc_stop", side_effect=lambda pid, e: alive.pop(pid, None) == e):
            r = D.TunnelRunner(D.APP)
            r.boot()
            self.assertEqual((r.pid, D.TUNNEL_PROC["pid"]), (4321, 4321), "adopted while on")
            self.assertTrue(os.path.exists(D.tunnel_path("secret")))
            D.APP.tunnel = r
            r.booted = True
            self.running.add("main")
            self.tick()
            self.assertEqual(self.spawned, [], "not started twice")
            # the switch is off when the dashboard starts: stopped, by its exact path only
            D.APP.settings.update({"tunnel_on": False})
            D.TUNNEL_PROC["pid"] = 0
            r2 = D.TunnelRunner(D.APP)
            r2.boot()
            self.assertNotIn(4321, alive)
            self.assertFalse(os.path.exists(D.tunnel_path("agent.pid")))
            self.assertFalse(os.path.exists(D.tunnel_path("secret")), "a key file left by a crash is deleted")
            # a pid file naming another program: never stopped
            alive[999] = r"C:\Windows\System32\notepad.exe"
            D.write_json(D.tunnel_path("agent.pid"), {"pid": 999, "exe": r"C:\Windows\System32\notepad.exe"})
            D.TunnelRunner(D.APP).boot()
            self.assertIn(999, alive)
            self.assertFalse(os.path.exists(D.tunnel_path("agent.pid")))


@unittest.skipUnless(os.name == "nt", "starts a real (fake) program on Windows")
class TickWindowsForReal(Base):
    """The real Windows runner with a small Python script in the program's place: clean environment, hidden, the key
    file only while it runs, and the ctypes check/stop by exact program path."""
    MODE = "windows"

    def setUp(self):
        super().setUp()
        self.script = os.path.join(self.tmp, "fake_agent.py")
        with open(self.script, "w", encoding="utf-8") as f:
            f.write("import json, os, sys, time\n"
                    "a = sys.argv[1:]\n"
                    "certs = a[a.index('--cert-dir') + 1]\n"
                    "secret = open(a[a.index('--secret-path') + 1]).read().strip()\n"
                    "json.dump({'argv': a, 'env': sorted(os.environ), 'secret_ok': len(secret) == 64},\n"
                    "          open(os.path.join(os.path.dirname(certs), 'seen.json'), 'w'))\n"
                    "time.sleep(60)\n")
        self.procs = []

        def spawn(cmd, cwd, env):
            p = REAL_SPAWN([sys.executable, self.script] + cmd[1:], cwd, env)
            self.procs.append(p)
            return p
        p = mock.patch.object(D, "tunnel_win_spawn", side_effect=spawn)
        p.start()
        self.addCleanup(p.stop)

    def test_runs_and_stops(self):
        self.ready()
        self.running.add("main")
        self.tick()
        self.assertEqual(len(self.procs), 1)
        proc = self.procs[0]
        seen_path = os.path.join(D.tunnel_path("state"), "seen.json")
        for _ in range(200):
            if os.path.exists(seen_path):
                break
            time.sleep(0.05)
        time.sleep(0.2)
        seen = D.read_json(seen_path, {})
        self.assertTrue(seen.get("secret_ok"), seen)
        self.assertNotIn("USERPROFILE", seen["env"])
        self.assertNotIn("BEAMMP_DIR", seen["env"])
        self.assertIsNone(proc.poll())
        self.assertEqual(D.TUNNEL_PROC["pid"], proc.pid)
        image = D.win_proc_image(proc.pid)
        self.assertTrue(image.lower().endswith(".exe"), image)
        self.assertTrue(D.win_proc_alive(proc.pid, image))
        self.assertFalse(D.win_proc_alive(proc.pid, D.tunnel_exe()), "not our program's path")
        self.assertFalse(D.win_proc_stop(proc.pid, D.tunnel_exe()), "never stopped by PID alone")
        self.assertIsNone(proc.poll())
        D.APP.settings.update({"tunnel_on": False})
        self.tick()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(os.path.exists(D.tunnel_path("secret")))
        self.assertEqual(D.TUNNEL_PROC["pid"], 0)

    def test_ctypes_stop_by_exact_path(self):
        p = REAL_SPAWN([sys.executable, "-c", "import time; time.sleep(60)"], self.tmp, D.tunnel_win_env())
        self.addCleanup(lambda: p.poll() is None and p.kill())
        image = D.win_proc_image(p.pid)
        self.assertTrue(D.win_proc_stop(p.pid, image))
        p.wait(10)
        self.assertFalse(D.win_proc_alive(p.pid, image))
        self.assertEqual(D.win_proc_image(p.pid), "")

    def test_found_through_a_junction(self):
        """A server folder reached through a junction (moved to another drive): Windows reports the program's real
        path, and the program must still be found and stopped by the path it was started with."""
        import _winapi
        real, link = os.path.join(self.tmp, "real"), os.path.join(self.tmp, "link")
        os.makedirs(os.path.join(real, "tunnel"))
        _winapi.CreateJunction(real, link)
        self.addCleanup(lambda: os.path.isdir(link) and os.rmdir(link))
        ping = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "PING.EXE")
        shutil.copy(ping, os.path.join(real, "tunnel", "playit-1.0.exe"))
        exe = os.path.join(link, "tunnel", "playit-1.0.exe")
        p = subprocess.Popen([exe, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertTrue(D.win_proc_alive(p.pid, exe))
        self.assertTrue(D.win_proc_stop(p.pid, exe))
        p.wait(10)


REAL_SPAWN = D.tunnel_win_spawn


# ----------------------------------------------------------------------------- download backoff (test 10) and D6
class Backoff(Base):
    def test_automatic_downloads_once_an_hour_five_times(self):
        def down(url):
            raise urllib.error.URLError("down")
        self.serve = down
        self.ready(version=False)
        for _ in range(3):
            self.tick()
            self.wait_job()
        self.assertEqual(len(self.opened), 1)
        for i in range(8):
            self.tick(TUNNEL_HOUR + 1)
            self.wait_job()
        self.assertEqual(len(self.opened), 5, "5 per pinned version")
        self.assertEqual(self.tunnel_calls(), [])
        # the owner's "Download again" always works
        self.serve = lambda url: FakeResp(self.fake)
        st, j, _ = self.owner.call("/api/tunnel/download", {})
        self.assertEqual(st, 200, j)
        self.assertTrue(self.wait_job()["ok"])
        self.assertEqual(len(self.opened), 6)
        self.assertNotIn("tunnel_dl", D.APP.state)

    def test_new_pin_after_an_update_is_fetched_and_notified(self):
        self.ready()
        D.APP.settings.update({"tunnel_version": "2.0.1"})
        self.tick()
        j = self.wait_job()
        self.assertTrue(j["ok"], j)
        self.assertEqual(D.APP.settings.get("tunnel_version"), V)
        self.assertEqual(self.note_titles(), [N3])
        self.assertEqual(self.notes[0][2], "EasyServer downloaded and checked playit.gg %s." % V)

    def test_no_automatic_download_while_off(self):
        D.APP.settings.update({"tunnel_version": "2.0.1"})
        for _ in range(3):
            self.tick(TUNNEL_HOUR)
        self.assertEqual(self.opened, [])


TUNNEL_HOUR = 3600


# ----------------------------------------------------------------------------- test 12
class Pins(unittest.TestCase):
    def test_the_key_name_is_windows_only(self):
        harness.start()
        self.assertNotIn("PLAYIT_SECRET", D.SECRET_NAMES)
        self.assertIn("PLAYIT_SECRET", D.WIN_SECRET_NAMES)
        with mock.patch.object(D, "tunnel_os", return_value="linux"), mock.patch.object(D, "control") as ctl:
            with self.assertRaises(ValueError):
                D.APP.secrets.set("PLAYIT_SECRET", KEY)
            ctl.assert_not_called()

    def test_same_as_the_root_helper(self):
        sys.path.insert(0, os.path.join(HERE, "..", "linux"))
        try:
            fake_pwd = None
            try:
                import pwd  # noqa: F401
            except ImportError:
                fake_pwd = types.ModuleType("pwd")
                fake_pwd.getpwnam = lambda name: types.SimpleNamespace(pw_uid=998, pw_gid=998)
                sys.modules["pwd"] = fake_pwd
            try:
                import control as C
            finally:
                if fake_pwd is not None:
                    del sys.modules["pwd"]
        finally:
            sys.path.pop(0)
        self.assertEqual(D.TUNNEL_AGENT, C.TUNNEL_AGENT)

    def test_table(self):
        t = D.TUNNEL_AGENT
        self.assertEqual(set(t["assets"]), {"windows-x86_64", "linux-x86_64", "linux-aarch64"}, "no armv7")
        for k, (name, sha) in t["assets"].items():
            self.assertRegex(sha, r"^[0-9a-f]{64}$", k)
        self.assertNotIn("latest", json.dumps(t))
        self.assertNotIn("armv7", json.dumps(t))
        self.assertEqual(D.tunnel_url("x"), "https://github.com/playit-cloud/playit-agent/releases/download/v%s/x" % t["version"])

    def test_platforms(self):
        with mock.patch.object(D, "tunnel_os", return_value="windows"):
            for m, want in (("AMD64", "windows-x86_64"), ("ARM64", None), ("x86", None)):
                with mock.patch("platform.machine", return_value=m):
                    self.assertEqual(D.tunnel_platform(), want, m)
        with mock.patch.object(D, "tunnel_os", return_value="linux"):
            for m, want in (("x86_64", "linux-x86_64"), ("aarch64", "linux-aarch64"), ("armv7l", None), ("i686", None)):
                with mock.patch("platform.machine", return_value=m):
                    self.assertEqual(D.tunnel_platform(), want, m)
            with mock.patch.object(D, "CONTAINER", "docker"):
                self.assertIsNone(D.tunnel_platform())


# ----------------------------------------------------------------------------- test 14
class SettingsRoute(Base):
    def test_every_role_sees_only_tunnel_active(self):
        self.ready()
        c = Roles.user(self, "tunview", "viewer")
        for who in (c, self.owner):
            st, s, _ = who.call("/api/settings")
            self.assertEqual(st, 200)
            self.assertEqual([k for k in s if k.startswith("tunnel_")], ["tunnel_active"])
            self.assertIs(s["tunnel_active"], True)
        D.APP.settings.update({"tunnel_addrs": {}})
        self.assertIs(self.owner.call("/api/settings")[1]["tunnel_active"], False)
        with mock.patch.object(D, "CONTAINER", "docker"):
            self.assertFalse(D.tunnel_active())

    def test_post_settings_cant_touch_it(self):
        st, j, _ = self.owner.call("/api/settings", {"tunnel_on": True, "tunnel_ok": "playit", "tunnel_version": V,
                                                     "tunnel_addrs": {"main": "x.y:1"}, "tunnel_key_set": True})
        self.assertEqual(st, 200, j)
        unchanged_defaults(self)

    def test_import_cant_touch_it(self):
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
            z.writestr("easyserver-export.json", json.dumps({"settings": {
                "tunnel_on": True, "tunnel_ok": "playit", "tunnel_addrs": {"main": "evil.example:1"},
                "tunnel_key_set": True, "tunnel_version": V}}))
        st, j, _ = self.owner.call("/api/import", method="PUT", raw=buf.getvalue(), headers={"Content-Type": "application/zip"})
        self.assertEqual(st, 200, j)
        unchanged_defaults(self)
        self.assertEqual(self.opened, [])


# ----------------------------------------------------------------------------- review additions
class StuckProgram(Base):
    """Windows: a program of ours that couldn't be stopped stays known, so gate() keeps refusing it and 127.0.0.1
    keeps getting no special trust, even though the switch is off."""
    MODE = "windows"

    def test_off_at_start_but_it_wont_stop(self):
        self.ready()
        exe = D.tunnel_exe()
        D.write_json(D.tunnel_path("agent.pid"), {"pid": 4321, "exe": exe, "started": 1})
        D.APP.settings.update({"tunnel_on": False})
        stops = []
        with mock.patch.object(D, "win_proc_alive", side_effect=lambda pid, e: pid == 4321 and e == exe), \
                mock.patch.object(D, "win_proc_stop", side_effect=lambda pid, e: stops.append(pid) or False), \
                mock.patch.object(D, "IS_WIN", True), mock.patch.object(D, "on_mac", return_value=False):
            r = D.TunnelRunner(D.APP)
            r.boot()
            self.assertEqual(D.TUNNEL_PROC["pid"], 4321)
            self.assertTrue(D.tunnel_may_run())
            self.assertEqual(D.tunnel_agent_pid(), 4321, "gate() still refuses what it sends")
            self.assertFalse(D.at_server("127.0.0.1"))
            D.APP.tunnel, r.booted = r, True
            self.tick()
            self.assertEqual(stops, [4321, 4321], "the tick tries again")
        D.TUNNEL_PROC["pid"] = 0
        with mock.patch.object(D, "on_mac", return_value=False):
            self.assertTrue(D.at_server("127.0.0.1"), "as before once nothing of ours runs")

    def test_download_again_while_it_runs(self):
        self.ready()
        real = os.replace

        def locked(src, dst, *a, **kw):
            if os.path.normcase(os.path.abspath(dst)) == os.path.normcase(os.path.abspath(D.tunnel_exe())):
                raise PermissionError("in use")
            return real(src, dst, *a, **kw)
        with mock.patch.object(D.os, "replace", side_effect=locked):
            self.owner.call("/api/tunnel/download", {})
            j = self.wait_job()
            self.assertTrue(j["ok"], j)
            self.assertEqual(sorted(os.listdir(D.TUNNEL_DIR)), ["playit-%s.exe" % V], "no .part left")
            # a changed file in place is not taken for the right one
            with open(D.tunnel_exe(), "ab") as f:
                f.write(b"x")
            self.owner.call("/api/tunnel/download", {})
            j = self.wait_job()
            self.assertFalse(j["ok"])
            self.assertEqual(sorted(os.listdir(D.TUNNEL_DIR)), ["playit-%s.exe" % V])


class OldPinStillRunning(Base):
    def test_stops_when_no_server_needs_it_while_downloads_fail(self):
        self.ready()
        self.running.add("main")
        self.answers["tunnel-start"] = lambda kw: (self.unit.update(ActiveState="active"), {"ok": True})[1]
        self.answers["tunnel-stop"] = lambda kw: (self.unit.update(ActiveState="inactive"), {"ok": True})[1]
        self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start"])
        D.APP.settings.update({"tunnel_version": "2.0.1"})        # an EasyServer update brought a new pin

        def down(url):
            raise urllib.error.URLError("down")
        self.serve = down
        self.tick()
        self.wait_job()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start"], "keeps serving players meanwhile")
        self.running.clear()
        self.tick(D.TUNNEL_GRACE + 10)
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-start", "tunnel-stop"])
        self.tick()
        self.assertEqual(len(self.tunnel_calls()), 2)

    def unit_from_before_the_restart(self):
        """A self-update restarted the dashboard: the unit of the old pin still runs, this runner never sent a start."""
        with open(D.TUNNEL_UNIT_FILE, "w") as f:
            f.write("[Unit]\n")
        self.unit["ActiveState"] = "active"
        self.answers["tunnel-stop"] = lambda kw: (self.unit.update(ActiveState="inactive"), {"ok": True})[1]
        self.answers["tunnel-start"] = lambda kw: (self.unit.update(ActiveState="active"), {"ok": True})[1]

    def test_the_new_pin_replaces_the_old_program_after_a_restart(self):
        self.ready()
        self.running.add("main")
        self.unit_from_before_the_restart()
        self.assertIsNone(D.APP.tunnel.sent)
        with D.APP.tunnel.lock:
            D.APP.tunnel.installed_now()          # the download of the new pin finished
        self.tick()
        self.assertEqual([c[0] for c in self.tunnel_calls()], ["tunnel-stop", "tunnel-start"],
                         "systemctl start on a running unit does nothing: the old program must be stopped first")

    def test_an_old_unit_stops_when_no_server_needs_it_after_a_restart(self):
        self.ready(version=False)                 # the new pin isn't in yet
        self.unit_from_before_the_restart()

        def down(url):
            raise urllib.error.URLError("down")
        self.serve = down
        self.tick()
        self.wait_job()
        self.tick(D.TUNNEL_GRACE + 10)
        self.assertIn("tunnel-stop", [c[0] for c in self.tunnel_calls()])


if __name__ == "__main__":
    unittest.main()
