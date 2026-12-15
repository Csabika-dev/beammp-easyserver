"""Security test of the login (1.23.0): the fixes for its five findings.

  * Loopback: every 127.x address is the same computer, so wrong logins from all of them together are capped
    (a pause that ends by itself); the person at the server is not slowed down and keeps a remembered browser.
  * The Name box: what was typed there is only written to the activity log when it is a real account's name,
    and older logs are cleaned once, safely.
  * Two-step codes: the last used time step is kept on disk, for the owner and for team accounts.
  * Timing: every password login answers after the same time; another website can't send logins at all.
  * Remembered devices end when the password is set again outside the dashboard, when two-step login is turned
    on (every platform, not only Docker), and the sessions they started end when they are forgotten.
Runs the real dashboard on 127.0.0.1 with made-up secrets only; nothing is sent anywhere."""
import json
import os
import socket
import time
import unittest
from unittest import mock

import harness
from harness import D, Client

SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"      # made up, only for these tests


def clear_lockouts():
    with D.LOCK:
        D.APP.fails, D.APP.locked, D.APP.global_fails, D.APP.lan_fails = {}, {}, [], []
        D.APP.loopback_fails = []


def device_cookie(c):
    return next((x for x in c.jar if x.name == D.DEVICE_COOKIE), None)


def cookie(name, value):
    import http.cookiejar
    return http.cookiejar.Cookie(0, name, value, None, False, "127.0.0.1", False, False, "/", True, False, None,
                                 True, None, None, {})


class Base(unittest.TestCase):
    def setUp(self):
        self.base = harness.start()
        self.owner = harness.owner()
        clear_lockouts()
        self.addCleanup(clear_lockouts)
        self.addCleanup(lambda: D.APP.secrets.set("TOTP_SECRET", ""))

    def add_user(self, name, pw=None, **extra):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", dict({"action": "add", "name": name, "role": "viewer",
                                                       "password": pw or name + "-password-1"}, **extra))
        self.assertEqual(st, 200, d)


# ---------------------------------------------------------------------------------------------- finding: loopback
class LoopbackBrake(Base):
    def test_all_loopback_addresses_share_one_cap(self):
        self.assertTrue(D.at_server("127.0.0.77"))
        with mock.patch.object(D.APP.alerts, "raise_") as alert:
            n = 0
            for a in range(2, 250):            # a program rotating its source address: 4 tries per address
                for _ in range(4):
                    if n >= D.LOOPBACK_FAIL_CAP:
                        break
                    self.assertFalse(D.APP.is_locked("127.0.0.%d" % a))
                    D.APP.login_failed("127.0.0.%d" % a)
                    n += 1
            self.assertTrue(D.APP.is_locked("127.0.0.250"), "a fresh 127.x address is paused too")
            self.assertTrue(D.APP.is_locked("127.0.0.1"))
            self.assertEqual(alert.call_args[0][0], "login-local")
            # over HTTP: the right password is not even looked at while paused
            st = Client(self.base).login()
            self.assertEqual(st, 429)
        # the owner's own remembered browser on this computer still gets in
        self.assertFalse(D.APP.device_locked("127.0.0.1"))
        # the pause ends by itself
        with D.LOCK:
            D.APP.loopback_fails = [t - 601 for t in D.APP.loopback_fails]
        self.assertFalse(D.APP.is_locked("127.0.0.1"))
        self.assertEqual(Client(self.base).login(), 200)

    def burst(self, body, n=45):
        """n logins from n different 127.x addresses, all held open before their last byte and then let go together.
        Returns the HTTP status codes."""
        port = int(self.base.rsplit(":", 1)[1])
        raw = json.dumps(body).encode()
        head = ("POST /api/login HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\n"
                "Content-Length: %d\r\nConnection: close\r\n\r\n" % (port, len(raw))).encode()
        socks = []
        self.addCleanup(lambda: [s.close() for s in socks])
        for i in range(n):
            s = socket.socket()
            s.settimeout(20)
            try:
                s.bind(("127.0.%d.%d" % (7 + i // 200, 2 + i % 200), 0))
            except OSError:
                s.close()
                self.skipTest("this computer has only one loopback address")
            s.connect(("127.0.0.1", port))
            s.sendall(head + raw[:-1])
            socks.append(s)
        time.sleep(1.0)                    # every one of them is past the first look at the brake by now
        for s in socks:
            s.sendall(raw[-1:])
        codes = []
        for s in socks:
            data = b""
            while True:
                d = s.recv(4096)
                if not d:
                    break
                data += d
            codes.append(int(data.split(b" ", 2)[1]))
        return codes

    def test_logins_sent_side_by_side_cannot_pass_the_cap(self):
        self.add_user("burstacc")
        with mock.patch.object(D.APP.alerts, "raise_"):
            for body in ({"password": "wrong-guess-1"}, {"password": "wrong-guess-2", "user": "burstacc"}):
                clear_lockouts()
                codes = self.burst(body)
                self.assertEqual(sorted(set(codes)), [401, 429], codes)
                self.assertEqual(codes.count(401), D.LOOPBACK_FAIL_CAP, "only as many were checked as the brake allows")
                self.assertEqual(len(D.APP.loopback_fails), D.LOOPBACK_FAIL_CAP)
            # a burst with the right password at its end: it is not looked at once the cap is reached
            clear_lockouts()
            for _ in range(D.LOOPBACK_FAIL_CAP - 2):
                D.APP.login_failed("127.0.9.9")
            with D.LOCK:
                D.APP.locked.clear()
            codes = self.burst({"password": "wrong-guess-3"}, 6) + [Client(self.base).login()]
            self.assertEqual((codes.count(401), codes.count(429), codes.count(200)), (2, 5, 0), codes)

    def test_the_person_at_the_server_is_not_slowed(self):
        for _ in range(4):
            D.APP.login_failed("127.0.0.1")
        self.assertFalse(D.APP.is_locked("127.0.0.1"))
        self.assertEqual(Client(self.base).login(), 200)
        # and nothing from the network side is counted for this computer, or the other way round
        self.assertEqual(D.APP.lan_fails, [])
        D.APP.lan_fails = [D.now()] * 100
        self.assertFalse(D.APP.is_locked("127.0.0.1"))

    def test_tunnel_switch_still_removes_the_loopback_trust(self):
        D.APP.settings.data["tunnel_on"] = True
        self.addCleanup(lambda: D.APP.settings.data.pop("tunnel_on", None))
        self.assertFalse(D.at_server("127.0.0.1"))
        D.APP.login_failed("127.0.0.5")
        self.assertEqual(len(D.APP.lan_fails), 1)        # counted like any address on the network
        self.assertEqual(D.APP.loopback_fails, [])


# ---------------------------------------------------------------------------------------------- finding: Name box
class NameBox(Base):
    def setUp(self):
        super().setUp()
        self.saved = {}
        for p in (D.ACTIVITY_FILE, D.ACTIVITY_FILE + ".1"):
            if os.path.exists(p):
                with open(p, "rb") as f:
                    self.saved[p] = f.read()
        self.addCleanup(self.restore)

    def restore(self):
        for p in (D.ACTIVITY_FILE, D.ACTIVITY_FILE + ".1"):
            if p in self.saved:
                with open(p, "wb") as f:
                    f.write(self.saved[p])
            elif os.path.exists(p):
                os.remove(p)

    def read_log(self):
        with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
            return f.read()

    def test_typed_text_is_never_logged(self):
        canary = "CANARY-pw-7Qx"
        c = Client(self.base)
        self.assertEqual(c.login("wrong-password", canary), 401)
        self.assertNotIn(canary, self.read_log())
        self.assertNotIn(canary, json.dumps(self.owner.call("/api/activity")[1]))
        row = self.owner.call("/api/activity")[1]["rows"][0]
        self.assertEqual((row["who"], row["action"]), (D.UNKNOWN_LOGIN_NAME, "Failed login"))

    def test_a_real_account_is_still_named(self):
        self.add_user("namedacc")
        self.assertEqual(Client(self.base).login("wrong-password", "NamedAcc"), 401)
        row = self.owner.call("/api/activity")[1]["rows"][0]
        self.assertEqual((row["who"], row["action"]), ("namedacc", "Failed login"))

    def rows(self, path):
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def settle(self):
        """Wait until the activity log stands still: the dashboard writes its line just AFTER it has answered, so a
        line of the last request can still come in (on GitHub's Windows runner it came in half way through this test)."""
        last, still = None, 0
        for _ in range(100):
            size = os.path.getsize(D.ACTIVITY_FILE) if os.path.exists(D.ACTIVITY_FILE) else -1
            still = still + 1 if size == last else 0
            if still >= 5:
                return
            last = size
            time.sleep(0.05)

    def write_old_logs(self):
        self.add_user("oldacc")
        self.settle()
        old = [{"t": 1, "who": "my-secret-pass", "action": "Failed login", "ok": False},
               {"t": 2, "who": "owner", "action": "Failed login", "ok": False},
               {"t": 3, "who": "OldAcc", "action": "Failed login", "ok": False},
               {"t": 4, "who": "oldacc", "action": "Logged in", "ok": True}]
        with open(D.ACTIVITY_FILE + ".1", "w", encoding="utf-8") as f:
            f.write(json.dumps(old[0]) + "\n" + "not json\n")
        with open(D.ACTIVITY_FILE, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in old[1:]) + json.dumps(dict(old[0], t=5)) + "\n")

    def test_old_rows_are_cleaned_once(self):
        self.write_old_logs()
        D.APP.state.pop("activity_names_scrubbed", None)
        D.APP.scrub_activity_once()
        for p in (D.ACTIVITY_FILE, D.ACTIVITY_FILE + ".1"):
            with open(p, encoding="utf-8") as f:
                self.assertNotIn("my-secret-pass", f.read())
            self.assertFalse(os.path.exists(p + ".scrub"))
        self.assertEqual([r["who"] for r in self.rows(D.ACTIVITY_FILE)], ["owner", "OldAcc", "oldacc", D.UNKNOWN_LOGIN_NAME])
        with open(D.ACTIVITY_FILE + ".1", encoding="utf-8") as f:
            self.assertIn("not json", f.read())          # lines it can't read stay as they were
        self.assertEqual(D.read_json(D.STATE_FILE, {}).get("activity_names_scrubbed"), 1)
        # once: a second start doesn't go through the files again
        with mock.patch.object(D, "scrub_failed_login_names") as again:
            D.APP.scrub_activity_once()
        again.assert_not_called()

    def test_it_runs_at_start(self):
        import inspect
        src = inspect.getsource(D.main)
        self.assertLess(src.index("APP = App()"), src.index("APP.scrub_activity_once()"))
        self.assertLess(src.index("APP.scrub_activity_once()"), src.index("serve_forever"))

    def test_the_file_is_kept_when_anything_goes_wrong(self):
        self.write_old_logs()
        with open(D.ACTIVITY_FILE, "rb") as f:
            before = f.read()
        D.APP.state.pop("activity_names_scrubbed", None)
        with mock.patch.object(D.os, "replace", side_effect=OSError("disk full")):
            D.APP.scrub_activity_once()
        with open(D.ACTIVITY_FILE, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertFalse(os.path.exists(D.ACTIVITY_FILE + ".scrub"))
        self.assertFalse(D.APP.state.get("activity_names_scrubbed"), "tried again at the next start")
        D.APP.scrub_activity_once()                     # the next start
        with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
            self.assertNotIn("my-secret-pass", f.read())


# ---------------------------------------------------------------------------------------------- finding: TOTP replay
class CodeReplay(Base):
    def code(self):
        return D.totp_code(SECRET, D.now() // 30)

    def test_owner_code_does_not_work_again_after_a_restart(self):
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        with D.LOCK:
            D.APP.totp_last = 0
        code = self.code()
        self.assertTrue(D.APP.verify_totp(code))
        self.assertFalse(D.APP.verify_totp(code))
        saved = D.read_json(D.STATE_FILE, {})
        self.assertGreaterEqual(saved.get("totp_last", 0), D.now() // 30 - 1)
        self.assertNotIn(code, json.dumps(saved))
        self.assertNotIn(SECRET, json.dumps(saved))
        restarted = D.App()                             # a restart reads it back
        restarted.secrets.cache["TOTP_SECRET"] = SECRET   # (Linux: the start script hands the secrets over again)
        self.assertEqual(restarted.totp_last, D.APP.totp_last)
        self.assertFalse(restarted.verify_totp(code))

    def test_team_code_does_not_work_again_after_a_restart(self):
        self.add_user("totpacc")
        users = D.load_users()
        for x in users:
            if x["name"] == "totpacc":
                x["totp"] = D._seal(SECRET)
        D.save_users(users)
        code = self.code()
        self.assertTrue(D.user_totp_ok(D.find_user("totpacc"), code))
        self.assertFalse(D.user_totp_ok(D.find_user("totpacc"), code))
        D._USER_TOTP_LAST.clear()                       # what a restart does to the memory
        self.assertFalse(D.user_totp_ok(D.find_user("totpacc"), code))
        with open(D.USERS_FILE, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn('"%s"' % code, raw)
        self.assertNotIn(SECRET, raw)


# ---------------------------------------------------------------------------------------------- finding: timing
class Timing(Base):
    def timed(self, password, user=None):
        c = Client(self.base)
        c.refresh()
        body = {"password": password}
        if user:
            body["user"] = user
        t = time.monotonic()
        st = c.call("/api/login", body)[0]
        return st, time.monotonic() - t

    def test_right_and_wrong_answer_after_the_same_time(self):
        self.add_user("timeacc")
        runs = [self.timed(harness.PASSWORD), self.timed("wrong-password"),
                self.timed("timeacc-password-1", "timeacc"), self.timed("wrong-password", "timeacc"),
                self.timed("wrong-password", "nobody-by-this-name")]
        self.assertEqual([r[0] for r in runs], [200, 401, 200, 401, 401])
        took = [r[1] for r in runs]
        self.assertTrue(all(x >= D.LOGIN_PACE - 0.02 for x in took), took)
        self.assertLess(max(took) - min(took), 0.25, took)
        self.assertLess(max(took), 1.5, "an honest login stays quick")

    def test_an_unknown_name_is_checked_as_slowly_as_a_known_one(self):
        seen = []
        real = D.check_password
        with mock.patch.object(D, "check_password", lambda pw, stored: (seen.append(stored), real(pw, stored))[1]):
            self.assertEqual(Client(self.base).login("wrong-password", "nobody-by-this-name"), 401)
        self.assertEqual(seen, [D._dummy_hash()])
        self.assertTrue(seen[0].startswith("pbkdf2-sha256$200000$"))

    def test_another_website_cannot_send_a_login(self):
        c = Client(self.base, origin=False)
        c.refresh()
        st, d, h = c.call("/api/login", {"password": harness.PASSWORD}, headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403, d)
        self.assertIsNone(h.get("Set-Cookie"))
        # a "simple" cross-site request (no preflight) sends text/plain
        st, d, h = c.call("/api/login", raw=json.dumps({"password": harness.PASSWORD}).encode(),
                          headers={"Content-Type": "text/plain"})
        self.assertEqual(st, 415, d)
        self.assertIsNone(h.get("Set-Cookie"))
        # ... and so does text/plain that only names JSON in a parameter (still sent without a check first)
        for ctype in ("text/plain; x=application/json", "text/plain;application/json", "application/x-www-form-urlencoded; a=application/json"):
            st, d, h = c.call("/api/login", raw=json.dumps({"password": harness.PASSWORD}).encode(),
                              headers={"Content-Type": ctype})
            self.assertEqual(st, 415, ctype)
            self.assertIsNone(h.get("Set-Cookie"))
        # the dashboard's own page: as before, with or without a charset
        st, d, h = c.call("/api/login", raw=json.dumps({"password": harness.PASSWORD}).encode(),
                          headers={"Content-Type": "Application/JSON; charset=utf-8", "Origin": self.base})
        self.assertEqual(st, 200, d)
        self.assertEqual(c.login(), 200)


# ---------------------------------------------------------------------------------------------- finding: devices
class RememberedDevices(Base):
    def setUp(self):
        super().setUp()
        D.forget_devices()
        self.addCleanup(D.forget_devices)

    def remembered(self, password=harness.PASSWORD, user=None):
        c = Client(self.base)
        self.assertEqual(c.login(password, user, remember=True), 200)
        return c

    def thief(self, c):
        t = Client(self.base)
        t.jar.set_cookie(cookie(D.DEVICE_COOKIE, device_cookie(c).value))
        return t

    def logged_in(self, c):
        return c.call("/api/session")[1]["logged_in"]

    def test_turning_on_two_step_login_ends_devices_remembered_without_it(self):
        self.assertFalse(D.CONTAINER)
        old = self.remembered()
        me = self.remembered()
        stolen = device_cookie(old).value
        begin = me.call("/api/2fa/begin", {})[1]
        secret = begin["secret"].replace(" ", "")
        st, d, _ = me.call("/api/2fa/confirm", {"code": D.totp_code(secret, D.now() // 30)})
        self.assertEqual(st, 200, d)
        t = Client(self.base)
        t.jar.set_cookie(cookie(D.DEVICE_COOKIE, stolen))
        self.assertFalse(self.logged_in(t), "a device remembered with the password alone needs the code now")
        self.assertFalse(self.logged_in(old), "the other owner session ended")
        self.assertTrue(self.logged_in(me), "the browser that turned it on stays logged in")
        fresh = Client(self.base)
        fresh.jar.set_cookie(cookie(D.DEVICE_COOKIE, device_cookie(me).value))
        self.assertTrue(self.logged_in(fresh), "and it was remembered again")

    def test_a_password_set_outside_the_dashboard_ends_devices(self):
        c = self.remembered()
        t = self.thief(c)
        self.assertTrue(self.logged_in(self.thief(c)))
        # the reset-login tools write the new password straight into the secret store, then restart the dashboard
        D.APP.secrets.set("MODS_PASSWORD", "reset-outside-password-1")
        self.addCleanup(lambda: D.APP.secrets.set("MODS_PASSWORD", harness.PASSWORD))
        with D.LOCK:
            D.APP.sessions.clear()
        self.assertFalse(self.logged_in(self.thief(c)))
        self.assertEqual(D.load_devices(), [], "and it was dropped from the list")
        del t

    def test_reset_login_turning_two_step_off_ends_devices(self):
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        c = Client(self.base)
        c.refresh()
        st = c.call("/api/login", {"password": harness.PASSWORD, "remember": True,
                                   "code": D.totp_code(SECRET, D.now() // 30 + 1)})[0]
        self.assertEqual(st, 200)
        D.APP.secrets.set("TOTP_SECRET", "")           # "beammp reset-login" (lost phone): same password, no 2FA
        with D.LOCK:
            D.APP.sessions.clear()
        self.assertFalse(self.logged_in(self.thief(c)))

    def test_forgetting_a_device_ends_the_sessions_it_started(self):
        c = self.remembered()
        t = self.thief(c)
        self.assertTrue(self.logged_in(t))
        t.refresh()
        self.assertEqual(t.call("/api/overview")[0], 200)
        dev = next(x for x in self.owner.call("/api/devices")[1]["devices"])
        self.assertEqual(self.owner.call("/api/devices", {"action": "forget", "id": dev["id"]})[0], 200)
        self.assertEqual(t.call("/api/overview")[0], 401, "the stolen cookie's session ended too")
        self.assertEqual(c.call("/api/overview")[0], 401, "so did the login that remembered it")
        self.assertEqual(self.owner.call("/api/overview")[0], 200, "the owner clicking stays in")

    def test_forget_all_and_logout_end_device_sessions(self):
        c = self.remembered()
        t = self.thief(c)
        self.assertTrue(self.logged_in(t))
        self.assertEqual(self.owner.call("/api/devices", {"action": "forget_all"})[0], 200)
        self.assertFalse(self.logged_in(t))
        c2 = self.remembered()
        t2 = self.thief(c2)
        self.assertTrue(self.logged_in(t2))
        self.assertEqual(c2.call("/api/logout", {})[0], 200)
        self.assertFalse(self.logged_in(t2))

    def test_a_password_change_ends_devices_and_their_sessions(self):
        c = self.remembered()
        t = self.thief(c)
        self.assertTrue(self.logged_in(t))
        st, d, _ = self.owner.call("/api/password", {"current": harness.PASSWORD, "new": "changed-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(lambda: D.APP.secrets.set("MODS_PASSWORD", harness.PASSWORD))
        self.assertFalse(self.logged_in(t))
        self.assertFalse(self.logged_in(self.thief(c)))

    def test_devices_remembered_before_this_version_keep_working_without_two_step(self):
        c = self.remembered()
        with D._DEV_LOCK:
            devs = D.load_devices()
            for d in devs:
                d.pop("stamp", None)
            D.save_devices(devs)
        self.assertTrue(self.logged_in(self.thief(c)))
        self.assertTrue(all(d.get("stamp") for d in D.load_devices()))

    def test_devices_remembered_before_this_version_need_the_code_when_two_step_is_on(self):
        c = self.remembered()
        with D._DEV_LOCK:
            devs = D.load_devices()
            for d in devs:
                d.pop("stamp", None)
            D.save_devices(devs)
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        self.assertFalse(self.logged_in(self.thief(c)))


if __name__ == "__main__":
    unittest.main()
