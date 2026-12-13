"""1.24.0 owner password hashing, part 1: the owner password is stored as a salted hash (PBKDF2, like team accounts)
on setup and change, and every check of it (login, turning two-step login off, the change itself) compares through
owner_pw_ok. A plain stored value (an older install, or one an installer or reset tool wrote) keeps working.

The one thing that must never happen: the owner locked out, or a password accepted that should not be. So wrong,
empty, very long and non-ASCII passwords, a damaged or cut-off hash, another hash format and absurd round counts are
all checked to fail closed without raising.

Uses the shared D.APP only (never a new D.App(): it has no secrets on Linux) and made-up passwords only. Every test
puts the plain harness.PASSWORD back afterwards, so the rest of the suite logs in without the 600,000-round cost."""
import hashlib
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D, Client

SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"      # made up, only for these tests
NEW_PW = "made-up-owner-pw-1"                     # 18 characters
SHORT_PW = "made-up-9"                            # 9 characters


def clear_lockouts():
    with D.LOCK:
        D.APP.fails, D.APP.locked, D.APP.global_fails, D.APP.lan_fails = {}, {}, [], []
        D.APP.loopback_fails = []


def fails_here():
    with D.LOCK:
        return len(D.APP.fails.get(D.fail_key("127.0.0.1"), []))


def stored():
    return D.APP.secrets.get("MODS_PASSWORD")


def put_plain():
    """The suite's normal state: the plain made-up harness password, no long-password flag."""
    D.APP.secrets.set("MODS_PASSWORD", harness.PASSWORD)
    D.APP.state.pop("owner_pw_long", None)


class Base(unittest.TestCase):
    def setUp(self):
        self.base = harness.start()
        self.owner = harness.owner()
        put_plain()             # (harness.owner()'s first setup stored a hash; each test starts from the plain one)
        clear_lockouts()
        self.addCleanup(clear_lockouts)
        self.addCleanup(put_plain)

    def store_hash(self, pw):
        D.owner_pw_store(pw)
        self.assertTrue(D.is_pw_hash(stored()))
        if not D.IS_WIN:            # on Linux the value went to the root helper (here: the harness's fake store)
            self.assertEqual(harness.stored_key("MODS_PASSWORD"), stored())
        return stored()

    def login(self, pw):
        c = Client(self.base)
        c.refresh()
        return c.call("/api/login", {"password": pw})[0]


# ------------------------------------------------------------------------------------------ 1: the hash itself
class TheHash(unittest.TestCase):
    def test_owner_rounds_make_a_well_formed_hash(self):
        h = D.hash_password("made-up-pw-1", rounds=D.OWNER_PW_ROUNDS)
        self.assertTrue(D.is_pw_hash(h))
        self.assertTrue(h.startswith("pbkdf2-sha256$600000$"))
        self.assertTrue(D.check_password("made-up-pw-1", h))
        self.assertFalse(D.check_password("made-up-pw-2", h))
        self.assertFalse(D.check_password("", h))
        self.assertNotEqual(h, D.hash_password("made-up-pw-1", rounds=D.OWNER_PW_ROUNDS), "a new salt every time")

    def test_absurd_round_counts_are_refused_quickly(self):
        h = D.hash_password("made-up-pw-1", rounds=1000)
        _a, _r, salt, dk = h.split("$")
        for rounds in ("99999999", "5000001", "10", "999", "0", "-5", "1e6", " 2000", "２０００"):
            t = time.monotonic()
            self.assertFalse(D.check_password("made-up-pw-1", "pbkdf2-sha256$%s$%s$%s" % (rounds, salt, dk)), rounds)
            self.assertLess(time.monotonic() - t, 1.0, rounds)
        self.assertTrue(D.check_password("made-up-pw-1", h), "1000 is still a valid count")

    def test_damaged_and_foreign_values_never_raise(self):
        h = D.hash_password("made-up-pw-1", rounds=1000)
        bad = [h[:-1], h[:-30], h + "0", h.replace("pbkdf2-sha256", "pbkdf2-sha512"), h.replace("$", "$$", 1),
               h[:30] + "zz" + h[32:], h + "$x", "", "$", "$$$", "scrypt$16384$00ff$" + "0" * 64,
               "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA", None, 5, b"bytes"]
        for v in bad:
            self.assertFalse(D.check_password("made-up-pw-1", v), repr(v)[:40])
        for pw in (None, 5, b"made-up-pw-1", "\ud800" * 10):
            self.assertFalse(D.check_password(pw, h), repr(pw))

    def test_is_pw_hash(self):
        h = D.hash_password("x" * 8, rounds=D.OWNER_PW_ROUNDS)
        self.assertTrue(D.is_pw_hash(h))
        for v in (h[:-1], h.upper(), " " + h, h + "\n", "", None, 7, "made-up-pw-1"):
            self.assertFalse(D.is_pw_hash(v), repr(v)[:40])


# ------------------------------------------------------------------------------- owner_pw_ok fails closed
class OwnerCheck(Base):
    def test_plain_value_of_an_older_install_still_works(self):
        D.APP.secrets.set("MODS_PASSWORD", "old-plain-password-1")
        self.assertTrue(D.owner_pw_ok("old-plain-password-1"))
        self.assertFalse(D.owner_pw_ok("old-plain-password-2"))
        self.assertFalse(D.owner_pw_ok(""))
        self.assertFalse(D.owner_pw_ok("\ud800" * 10))

    def test_hashed_value(self):
        h = self.store_hash(NEW_PW)
        self.assertTrue(D.owner_pw_ok(NEW_PW))
        for pw in ("", " ", NEW_PW + " ", " " + NEW_PW, NEW_PW[:-1], NEW_PW.upper(), h, h[:-1], "x" * 2049,
                   NEW_PW + "x" * 3000, "\ud800" * 10, None, 12345, b"made-up-owner-pw-1"):
            self.assertFalse(D.owner_pw_ok(pw), repr(pw)[:40])

    def test_non_ascii_password(self):
        pw = "jelszó-ÁRVÍZTŰRŐ-tükörfúrógép-🚗"
        self.store_hash(pw)
        self.assertTrue(D.owner_pw_ok(pw))
        self.assertFalse(D.owner_pw_ok(pw.replace("ó", "o")))
        self.assertFalse(D.owner_pw_ok(pw.encode("utf-8").decode("latin-1")))

    def test_longest_allowed_password(self):
        pw = "ű" * 1024
        self.store_hash(pw)
        self.assertTrue(D.owner_pw_ok(pw))
        self.assertFalse(D.owner_pw_ok(pw + "ű"))

    def test_too_long_is_refused_before_any_hashing(self):
        self.store_hash(NEW_PW)
        with mock.patch.object(D, "check_password", side_effect=AssertionError("must not hash")):
            self.assertFalse(D.owner_pw_ok("x" * 2049))
            self.assertFalse(D.owner_pw_ok("x" * 1000000))

    def test_damaged_stored_hash_fails_closed(self):
        h = self.store_hash(NEW_PW)
        for bad in (h[:-1], h[:40], h + "0", h[:20] + "G" + h[21:], h.replace("$600000$", "$99999999$"),
                    h.replace("$600000$", "$10$"), "pbkdf2-sha256$", "pbkdf2-sha256$600000$",
                    "scrypt$16384$" + "ab" * 16 + "$" + "cd" * 32):
            D.APP.secrets.set("MODS_PASSWORD", bad)
            t = time.monotonic()
            self.assertFalse(D.owner_pw_ok(NEW_PW), bad[:30])
            self.assertFalse(D.owner_pw_ok(bad), "typing the stored value itself never works: %s" % bad[:30])
            self.assertFalse(D.owner_pw_ok(""), bad[:30])
            self.assertLess(time.monotonic() - t, 3.0, bad[:30])

    def test_plain_passwords_with_dollar_signs_still_work(self):
        # an old plain password a person typed must never be taken for a damaged hash: that would lock the owner out
        for pw in ("car$2024$$", "pw$1$ab$cd", "my$123$dead$beef", "a-b$99$cafe$", "$plain$pass$1"):
            D.APP.secrets.set("MODS_PASSWORD", pw)
            self.assertTrue(D.owner_pw_ok(pw), pw)
            self.assertFalse(D.owner_pw_ok(pw + "x"), pw)
            self.assertEqual(D.owner_pw_long(), len(pw) >= 12, pw)

    def test_no_password_stored_is_never_right(self):
        with mock.patch.object(D.APP.secrets, "get", lambda n: ""):
            self.assertFalse(D.owner_pw_ok(""))
            self.assertFalse(D.owner_pw_ok(harness.PASSWORD))


# ------------------------------------------------------------------------------------------------ 2: setup
class Setup(Base):
    def setup_call(self, pw):
        real_has = D.APP.secrets.has
        port = int(self.base.rsplit(":", 1)[1])
        host = "localhost:%d" % port
        with mock.patch.object(D.APP.secrets, "has", lambda n: False if n == "MODS_PASSWORD" else real_has(n)):
            c = Client(self.base, origin=False)
            return c.call("/api/setup", {"password": pw}, headers={"Host": host, "Origin": "http://" + host})[:2]

    def test_setup_stores_a_hash(self):
        st, r = self.setup_call("owner-pw-12")
        self.assertEqual(st, 200, r)
        v = stored()
        self.assertTrue(D.is_pw_hash(v), v[:20])
        self.assertTrue(v.startswith("pbkdf2-sha256$%d$" % D.OWNER_PW_ROUNDS))
        self.assertTrue(D.check_password("owner-pw-12", v))
        self.assertNotIn("owner-pw-12", v)
        if not D.IS_WIN:
            self.assertEqual(harness.stored_key("MODS_PASSWORD"), v)
        self.assertNotIn("owner_pw_long", D.APP.state, "11 characters: not long")
        self.assertEqual(self.login("owner-pw-12"), 200)

    def test_setup_long_password_sets_the_flag(self):
        self.assertEqual(self.setup_call(NEW_PW)[0], 200)
        self.assertEqual(D.APP.state.get("owner_pw_long"), D.owner_pw_fp(stored()))
        self.assertTrue(D.owner_pw_long())

    def test_setup_refuses_what_cannot_be_saved(self):
        before = stored()
        st, r = self.setup_call("\ud800" * 10)
        self.assertEqual(st, 400, r)
        self.assertEqual(r["error"], "That password has a character that can't be saved. Use other characters.")
        st, r = self.setup_call("x" * 1025)
        self.assertEqual(st, 400, r)
        self.assertEqual(r["error"], "Use at most 1024 characters")
        st, r = self.setup_call("short")
        self.assertEqual(st, 400, r)
        self.assertEqual(stored(), before, "nothing was written")

    def test_two_setups_at_once_only_one_wins(self):
        # the "no password yet" check is made again under the owner-password lock: a second setup that passed the
        # route's first look while the other one hashed writes nothing
        self.assertFalse(D.owner_pw_store("second-setup-pw-1", first=True), "a password is already stored")
        self.assertEqual(stored(), harness.PASSWORD)
        self.assertTrue(D.owner_pw_ok(harness.PASSWORD))
        # through the route: the looks before the lock say "none yet" (as if the other setup were still hashing), the
        # one under the lock sees the stored password
        real_has = D.APP.secrets.has
        under_lock = []

        def has(n):
            if n != "MODS_PASSWORD":
                return real_has(n)
            if D._OWNER_PW_LOCK.locked():
                under_lock.append(n)
                return real_has(n)
            return False
        port = int(self.base.rsplit(":", 1)[1])
        host = "localhost:%d" % port
        with mock.patch.object(D.APP.secrets, "has", has):
            c = Client(self.base, origin=False)
            st, r, _ = c.call("/api/setup", {"password": "second-setup-pw-1"},
                              headers={"Host": host, "Origin": "http://" + host})
        self.assertEqual(st, 403, r)
        self.assertEqual(under_lock, ["MODS_PASSWORD"])
        self.assertEqual(stored(), harness.PASSWORD, "the stored password stays")

    def test_spaces_and_line_breaks_are_kept_as_typed(self):
        pw = "  spaces at both ends\nand a break  "
        self.assertEqual(self.setup_call(pw)[0], 200)
        self.assertTrue(D.owner_pw_ok(pw))
        self.assertFalse(D.owner_pw_ok(pw.strip()))


# ------------------------------------------------------------------------------------------------ 3: login
class Login(Base):
    def test_plain_stored_value_logs_in(self):
        D.APP.secrets.set("MODS_PASSWORD", "old-plain-password-1")
        self.assertEqual(self.login("old-plain-password-1"), 200)
        self.assertEqual(self.login("old-plain-password-2"), 401)

    def test_hashed_value_logs_in(self):
        h = self.store_hash(NEW_PW)
        self.assertEqual(self.login(NEW_PW), 200)
        clear_lockouts()
        self.assertEqual(self.login("wrong-password-1"), 401)
        self.assertEqual(self.login(h), 401, "the stored hash itself is no password")
        self.assertEqual(self.login(""), 401)
        self.assertEqual(self.login("x" * 3000), 401)

    def test_lone_surrogate_is_a_counted_wrong_password(self):
        for setup in (lambda: None, lambda: self.store_hash(NEW_PW)):    # plain (an old install), then hashed
            setup()
            clear_lockouts()
            self.assertEqual(self.login("\ud800" * 10), 401)
            self.assertEqual(fails_here(), 1, "counted like any wrong password")

    def test_lockout_still_stops_the_check(self):
        self.store_hash(NEW_PW)
        for _ in range(5):
            self.assertEqual(self.login("wrong-password-1"), 401)
        self.assertTrue(D.APP.is_locked("127.0.0.1"))
        # (no body: the refusal comes before the body is read, and on Linux closing with an unread body resets)
        with mock.patch.object(D, "check_password", side_effect=AssertionError("must not hash while locked")):
            c = Client(self.base)
            c.refresh()
            st = c.call("/api/login", method="POST", headers={"Content-Type": "application/json"})[0]
        self.assertEqual(st, 429)

    def test_two_step_code_still_needed(self):
        self.store_hash(NEW_PW)
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        self.addCleanup(lambda: D.APP.secrets.set("TOTP_SECRET", ""))
        c = Client(self.base)
        c.refresh()
        st, r, _ = c.call("/api/login", {"password": NEW_PW})
        self.assertEqual(st, 401, r)
        self.assertTrue(r.get("need_code"))
        st, r, _ = c.call("/api/login", {"password": NEW_PW, "code": D.totp_code(SECRET, D.now() // 30 + 1)})
        self.assertEqual(st, 200, r)


# ----------------------------------------------------------------------------------------------- 4: timing
class Timing(Base):
    def test_right_and_wrong_each_hash_once_and_wait_the_pace(self):
        h = self.store_hash(NEW_PW)
        real = D.check_password
        for pw, want in ((NEW_PW, 200), ("wrong-password-1", 401)):
            seen = []
            with mock.patch.object(D, "check_password", lambda p, s: (seen.append(s), real(p, s))[1]):
                c = Client(self.base)
                c.refresh()
                t = time.monotonic()
                st = c.call("/api/login", {"password": pw})[0]
                took = time.monotonic() - t
            self.assertEqual(st, want)
            self.assertEqual(seen, [h], pw)
            self.assertGreaterEqual(took, D.LOGIN_PACE - 0.02, pw)


# ---------------------------------------------------------------------------------------- 5: change password
class Change(Base):
    def setUp(self):
        super().setUp()
        D.forget_devices()
        self.addCleanup(D.forget_devices)

    def test_change(self):
        c = Client(self.base)
        self.assertEqual(c.login(remember=True), 200)
        dev = next(x.value for x in c.jar if x.name == D.DEVICE_COOKIE)
        st, r, _ = self.owner.call("/api/password", {"current": "wrong-password-1", "new": NEW_PW})
        self.assertEqual(st, 400, r)
        self.assertEqual(stored(), harness.PASSWORD)
        st, r, _ = self.owner.call("/api/password", {"current": harness.PASSWORD, "new": NEW_PW})
        self.assertEqual(st, 200, r)
        v = stored()
        self.assertTrue(D.is_pw_hash(v))
        self.assertTrue(D.check_password(NEW_PW, v))
        if not D.IS_WIN:
            self.assertEqual(harness.stored_key("MODS_PASSWORD"), v)
        self.assertEqual(D.APP.state.get("owner_pw_long"), D.owner_pw_fp(v))
        self.assertTrue(D.owner_pw_long())
        # remembered devices end
        t = Client(self.base)
        t.jar.set_cookie(__import__("test_sec_login_123").cookie(D.DEVICE_COOKIE, dev))
        self.assertFalse(t.call("/api/session")[1]["logged_in"])
        # the new one logs in, the old one doesn't
        self.assertEqual(self.login(NEW_PW), 200)
        self.assertEqual(self.login(harness.PASSWORD), 401)
        # and again, from the hash, to a short one: the flag goes
        st, r, _ = self.owner.call("/api/password", {"current": NEW_PW, "new": SHORT_PW})
        self.assertEqual(st, 200, r)
        self.assertNotIn("owner_pw_long", D.APP.state)
        self.assertFalse(D.owner_pw_long())

    def test_change_refuses_what_cannot_be_saved(self):
        for new, msg in (("\ud800" * 10, "That password has a character that can't be saved. Use other characters."),
                         ("x" * 1025, "Use at most 1024 characters"), ("short", "Use at least 8 characters")):
            st, r, _ = self.owner.call("/api/password", {"current": harness.PASSWORD, "new": new})
            self.assertEqual((st, r.get("error")), (400, msg))
        self.assertEqual(stored(), harness.PASSWORD, "nothing was written")

    def test_current_password_checks_fail_closed(self):
        h = self.store_hash(NEW_PW)
        for cur in (h, "", "x" * 5000, "\ud800" * 10, None, 5):
            st, r, _ = self.owner.call("/api/password", {"current": cur, "new": "another-pw-1"})
            self.assertEqual(st, 400, (repr(cur)[:30], r))
        self.assertEqual(stored(), h)

    def test_flag_is_written_only_after_the_store_took_the_hash(self):
        self.store_hash(SHORT_PW)
        self.assertNotIn("owner_pw_long", D.APP.state)
        with mock.patch.object(D.APP.secrets, "set", side_effect=RuntimeError("store down")):
            with self.assertRaises(RuntimeError):
                D.owner_pw_store(NEW_PW)
        self.assertNotIn("owner_pw_long", D.APP.state, "a failed store write never makes a short password long")
        self.assertTrue(D.owner_pw_ok(SHORT_PW))
        self.assertFalse(D.owner_pw_long())

    def test_store_needs_the_lock(self):
        held = D._OWNER_PW_LOCK.acquire()
        self.assertTrue(held)
        try:
            import threading
            done = threading.Event()
            threading.Thread(target=lambda: (D.owner_pw_store(NEW_PW), done.set()), daemon=True).start()
            self.assertFalse(done.wait(0.5), "waits for whoever holds the owner-password lock")
        finally:
            D._OWNER_PW_LOCK.release()
        self.assertTrue(done.wait(10))
        self.assertTrue(D.owner_pw_ok(NEW_PW))


# --------------------------------------------------------------------------------------- 6: two-step off
class TwoStepOff(Base):
    def test_disable_checks_the_hash(self):
        self.store_hash(NEW_PW)
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        self.addCleanup(lambda: D.APP.secrets.set("TOTP_SECRET", ""))
        with mock.patch.object(D.time, "sleep", lambda s: None):
            for pw in ("wrong-password-1", "\ud800" * 10, "x" * 5000):
                before = fails_here()
                st, r, _ = self.owner.call("/api/2fa/disable", {"password": pw})
                self.assertEqual(st, 400, r)
                self.assertEqual(fails_here(), before + 1)
        self.assertTrue(D.APP.secrets.has("TOTP_SECRET"))
        clear_lockouts()
        st, r, _ = self.owner.call("/api/2fa/disable", {"password": NEW_PW})
        self.assertEqual(st, 200, r)
        self.assertFalse(D.APP.secrets.has("TOTP_SECRET"))


# ------------------------------------------------------------------------------- 7: the 12-character rule
class LongRule(Base):
    def test_owner_pw_long(self):
        D.APP.secrets.set("MODS_PASSWORD", "plain-10ch")
        self.assertFalse(D.owner_pw_long())
        D.APP.secrets.set("MODS_PASSWORD", "plain-12char")
        self.assertTrue(D.owner_pw_long(), "a plain value: its length, as before")
        h = D.hash_password(NEW_PW, rounds=1000)
        D.APP.secrets.set("MODS_PASSWORD", h)
        D.APP.state.pop("owner_pw_long", None)
        self.assertFalse(D.owner_pw_long(), "a hash with no flag counts as short")
        D.APP.state["owner_pw_long"] = D.owner_pw_fp(D.hash_password(NEW_PW, rounds=1000))
        self.assertFalse(D.owner_pw_long(), "a flag for another hash counts as short")
        D.APP.state["owner_pw_long"] = True
        self.assertFalse(D.owner_pw_long(), "a bare 'yes' is no fingerprint")
        self.store_hash("exactly-12ch")
        self.assertTrue(D.owner_pw_long())
        self.store_hash("only-11-chr")
        self.assertFalse(D.owner_pw_long())
        self.store_hash(NEW_PW)
        D.APP.secrets.set("MODS_PASSWORD", stored()[:-1])     # damaged in the store: the flag no longer matches
        self.assertFalse(D.owner_pw_long())

    def remote_on(self):
        restarts = []
        with mock.patch.object(D.tlsgen, "generate", lambda *a, **k: None), \
                mock.patch.object(D, "control", lambda *a, **k: {"ok": True, "msg": ""}), \
                mock.patch.object(D, "restart_dashboard", lambda *a, **k: restarts.append(1)), \
                mock.patch.object(D.APP.notifier, "add", lambda *a, **k: None), \
                mock.patch.object(D, "on_mac", lambda: False), \
                mock.patch.object(D, "public_ip", lambda: None):       # no internet in tests (tests/testguard.py)
            st, r, _ = self.owner.call("/api/remote", {"remote_enabled": True})
            time.sleep(0.2)
        return st, r

    def test_route(self):
        old = {k: D.APP.settings.get(k) for k in ("https", "remote_enabled")}
        self.addCleanup(lambda: D.APP.settings.update(old))
        D.APP.secrets.set("TOTP_SECRET", SECRET)
        self.addCleanup(lambda: D.APP.secrets.set("TOTP_SECRET", ""))
        self.store_hash(SHORT_PW)
        st, r = self.remote_on()
        self.assertEqual((st, r.get("error")), (400, "Change your password to at least 12 characters first"))
        self.assertFalse(D.APP.settings.get("remote_enabled"))
        self.store_hash(NEW_PW)
        st, r = self.remote_on()
        self.assertEqual(st, 200, r)
        self.assertTrue(D.APP.settings.get("remote_enabled"))


# --------------------------------------------------------------------------------------- 12: Pi password
class PiPassword(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        for p in (mock.patch.object(D, "PI_DIR", self.dir), mock.patch.dict(D._PI, {"scan": None, "scanning": False, "job": None})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def ask(self, out, sudo=True):
        D.pi_remember("192.168.0.61", user="pi", sudo=sudo, bits=64)
        with mock.patch.object(D, "pi_ssh", lambda *a, **k: (0, out)):
            return self.owner.call("/api/pi", {"action": "password", "ip": "192.168.0.61"})[:2]

    def test_a_1_24_computer_keeps_a_hash(self):
        h = D.hash_password("made-up-pi-pw", rounds=1000)
        st, r = self.ask(h)
        self.assertEqual(st, 400, r)
        self.assertEqual(r["error"], "That computer keeps only a scrambled copy of its dashboard password, so it can't "
                                     "be shown. Forgot it? On that computer run: sudo beammp reset-login")
        self.assertNotIn(h, str(r))

    def test_an_older_computer_still_shows_it(self):
        st, r = self.ask("abc12345")
        self.assertEqual(st, 200, r)
        self.assertEqual(r["password"], "abc12345")

    def test_without_sudo(self):
        st, r = self.ask("abc12345", sudo=False)
        self.assertEqual(st, 400, r)
        self.assertEqual(r["error"], "Look it up on that computer with: sudo beammp dashboard (EasyServer 1.23 or older). "
                                     "Newer versions can't show it: run sudo beammp reset-login there.")


# ================================================================================ part 2: moving existing installs
# An older install keeps the owner password plain. App.owner_pw_move stores it as a hash, once, 10 minutes after the
# start (App.owner_pw_tick). The owner must never be locked out by it: a crash right after any step leaves a store
# that the plain password still opens.
class Crash(BaseException):
    """The dashboard stops right here (not an Exception: nothing in the move may catch it)."""


class FakeStore:
    """The key store as the move sees it, the same on every platform. win=True: secrets.dat (Secrets._win_read and
    _win_write). win=False: the root helper or the Docker supervisor (control "set-secret", with the compare-and-swap
    and the read-back they do). crash: {"write": ..., "read back": ...} stops the dashboard right after that step."""

    def __init__(self, test, win, value):
        self.v = {"MODS_PASSWORD": value}
        self.win = win
        self.writes = []
        self.reads = 0
        self.crash = set()
        self.read_back = None           # a function giving what the read-back sees (default: the stored value)
        self.answer = None              # win=False: a fixed answer from the helper
        self.sent = []
        if getattr(test, "fake_store", None):      # one fake store at a time
            test.fake_store.stop()
        test.fake_store = self
        patches = [mock.patch.object(D, "IS_WIN", win)]
        if win:
            patches += [mock.patch.object(D.APP.secrets, "_win_read", self.win_read),
                        mock.patch.object(D.APP.secrets, "_win_write", self.win_write)]
        else:
            patches.append(mock.patch.object(D, "control", self.control))
        for p in patches:
            p.start()
        self.patches = patches
        test.addCleanup(self.stop)

    def stop(self):
        """Back to the real store (once)."""
        while self.patches:
            self.patches.pop().stop()

    def win_read(self, name):
        self.reads += 1
        v = self.v.get(name, "")
        if self.writes and self.read_back:
            v = self.read_back()
        if self.writes and "read back" in self.crash:
            raise Crash()
        return v

    def win_write(self, name, value):
        self.writes.append(value)
        self.v[name] = value
        if "write" in self.crash:
            raise Crash()

    def control(self, action, timeout=240, **kw):
        self.sent.append(dict(kw, action=action, timeout=timeout))
        if self.answer is not None:
            return self.answer
        if action != "set-secret":
            return {"ok": True, "msg": "fake"}
        name, value, expect = kw["name"], kw["value"], kw.get("expect_sha256")
        if expect is not None and hashlib.sha256(self.v.get(name, "").encode("utf-8")).hexdigest() != expect:
            if self.v.get(name) == value:       # (both helpers: holds exactly this already = an earlier try's write)
                return {"ok": True, "msg": "saved"}
            return {"ok": False, "msg": "changed"}
        self.writes.append(value)
        self.v[name] = value
        if "write" in self.crash:
            raise Crash()
        seen = self.read_back() if self.read_back else self.v[name]
        if "read back" in self.crash:
            raise Crash()
        if seen != value:
            return {"ok": False, "msg": "saved, but reading it back gave something else"}
        return {"ok": True, "msg": "saved"}


def team_device(stamp="c" * 32, user="helper-1", dev_id="aaaaaaaaaaaa"):
    t = D.now()
    with D._DEV_LOCK:
        devs = D.load_devices()
        d = {"id": dev_id, "hash": hashlib.sha256(dev_id.encode()).hexdigest(), "user": user, "name": "Test",
             "created": t, "last": t, "ip": "127.0.0.1"}
        if stamp is not None:
            d["stamp"] = stamp
        devs.append(d)
        D.save_devices(devs)


def device(dev_id):
    return next((d for d in D.load_devices() if d["id"] == dev_id), None)


class MoveBase(Base):
    def setUp(self):
        super().setUp()
        D.forget_devices()
        self.addCleanup(D.forget_devices)
        old = (D.APP.owner_pw_due, D.APP.owner_pw_moved)
        self.addCleanup(lambda: setattr(D.APP, "owner_pw_due", old[0]) or setattr(D.APP, "owner_pw_moved", old[1]))
        D.APP.owner_pw_moved = False
        D.APP.owner_pw_pending = None
        self.addCleanup(setattr, D.APP, "owner_pw_pending", None)
        self.err = io.StringIO()
        p = mock.patch.object(D.sys, "stderr", self.err)
        p.start()
        self.addCleanup(p.stop)

    def plain(self):
        """Back to the real store, with the plain harness password in it."""
        if getattr(self, "fake_store", None):
            self.fake_store.stop()
        put_plain()

    def owner_device(self):
        return D.remember_device("owner", "127.0.0.1", "Test")

    def restart(self, store):
        """A new dashboard start: the cache comes from the store again."""
        with D.LOCK:
            D.APP.secrets.cache["MODS_PASSWORD"] = store.v["MODS_PASSWORD"]
        D.APP.owner_pw_moved = False

    def log_is_clean(self, *values):
        out = self.err.getvalue()
        for v in (harness.PASSWORD, hashlib.sha256(harness.PASSWORD.encode()).hexdigest()) + values:
            self.assertNotIn(v, out)
        return out


# ------------------------------------------------------------------------------------------------ 8: the move
class Move(MoveBase):
    def test_move_keeps_logins_and_remembered_devices(self):
        c = Client(self.base)
        self.assertEqual(c.login(remember=True), 200)
        dev = next(x.value for x in c.jar if x.name == D.DEVICE_COOKIE)
        team_device()
        team_device(stamp=None, user="owner", dev_id="bbbbbbbbbbbb")    # remembered before 1.23: no stamp yet
        old_stamp = D._device_stamp("owner")
        writes, calls = [], []
        real_write, real_control = D.APP.secrets._win_write, D.control
        with mock.patch.object(D.APP.secrets, "_win_write", lambda n, v: (writes.append(n), real_write(n, v))[1]), \
                mock.patch.object(D, "control", lambda *a, **k: (calls.append(a[0]), real_control(*a, **k))[1]):
            self.assertTrue(D.APP.owner_pw_move())
            self.assertEqual(len(writes) + len(calls), 1, "one store write")
            v = stored()
            self.assertTrue(D.is_pw_hash(v))
            self.assertTrue(v.startswith("pbkdf2-sha256$%d$" % D.OWNER_PW_ROUNDS))
            self.assertTrue(D.check_password(harness.PASSWORD, v))
            if not D.IS_WIN:
                self.assertEqual(harness.stored_key("MODS_PASSWORD"), v)
            else:
                self.assertEqual(D.APP.secrets._win_read("MODS_PASSWORD"), v, "secrets.dat holds the hash")
            self.assertTrue(D.APP.owner_pw_moved)
            # a second call (and a second start) writes nothing
            self.assertTrue(D.APP.owner_pw_move())
            D.APP.owner_pw_moved = False
            self.assertTrue(D.APP.owner_pw_move())
            self.assertEqual(len(writes) + len(calls), 1, "nothing more was written")
        # the long-password flag names this hash (the harness password has 21 characters)
        self.assertEqual(D.APP.state.get("owner_pw_long"), D.owner_pw_fp(v))
        self.assertTrue(D.owner_pw_long())
        # the remembered owner device was re-stamped and still logs in; the others were left alone
        self.assertNotEqual(D._device_stamp("owner"), old_stamp)
        t = Client(self.base)
        t.jar.set_cookie(__import__("test_sec_login_123").cookie(D.DEVICE_COOKIE, dev))
        self.assertTrue(t.call("/api/session")[1]["logged_in"], "the remembered device still logs in")
        self.assertEqual(device("aaaaaaaaaaaa")["stamp"], "c" * 32, "a team account's device keeps its stamp")
        self.assertNotIn("stamp", device("bbbbbbbbbbbb"))
        # password logins: the same password as before, and the stored hash itself is no password
        self.assertEqual(self.login(harness.PASSWORD), 200)
        self.assertEqual(self.login(v), 401)
        out = self.log_is_clean(v)
        self.assertIn("owner password: now stored as a salted hash\n", out)

    def test_short_plain_password_gets_no_flag(self):
        D.APP.secrets.set("MODS_PASSWORD", SHORT_PW)
        D.APP.state["owner_pw_long"] = "0" * 32        # a stale flag from somewhere
        self.assertTrue(D.APP.owner_pw_move())
        self.assertTrue(D.owner_pw_ok(SHORT_PW))
        self.assertNotIn("owner_pw_long", D.APP.state)
        self.assertFalse(D.owner_pw_long())

    def test_nothing_to_do(self):
        h = self.store_hash(NEW_PW)
        for win in (False, True):
            store = FakeStore(self, win, h)
            D.APP.owner_pw_moved = False
            self.assertTrue(D.APP.owner_pw_move())
            self.assertEqual((store.writes, store.sent), ([], []), "a hash already: nothing is written")
        self.assertEqual(stored(), h)
        for v in ("", None):
            with mock.patch.object(D.APP.secrets, "get", lambda n: v if n == "MODS_PASSWORD" else ""):
                store = FakeStore(self, False, "")
                D.APP.owner_pw_moved = False
                self.assertFalse(D.APP.owner_pw_move())
                self.assertTrue(D.APP.owner_pw_moved)
                self.assertEqual(store.sent, [])

    def test_damaged_hash_is_left_alone(self):
        # hashing a damaged stored hash would turn that string itself into a password
        h = D.hash_password(NEW_PW, rounds=1000)
        for bad in (h[:-1], "pbkdf2-sha256$", "scrypt$16384$" + "ab" * 16 + "$" + "cd" * 32):
            D.APP.secrets.cache["MODS_PASSWORD"] = bad
            for win in (False, True):
                store = FakeStore(self, win, bad)
                D.APP.owner_pw_moved = False
                self.assertFalse(D.APP.owner_pw_move())
                self.assertTrue(D.APP.owner_pw_moved)
                self.assertEqual((store.writes, store.sent), ([], []))
                self.assertEqual(stored(), bad)
                self.assertFalse(D.owner_pw_ok(bad))

    @mock.patch.object(D, "OWNER_PW_ROUNDS", 1000)       # (only to keep the test quick; the format is the same)
    def test_unusual_plain_passwords_survive_the_move(self):
        for pw in ("jelszó-ÁRVÍZTŰRŐ-🚗", "car$2024$$", "tab\tinside-1", "x" * 2048, "12345678"):
            for win in (False, True):
                D.APP.secrets.cache["MODS_PASSWORD"] = pw
                store = FakeStore(self, win, pw)
                D.APP.owner_pw_moved = False
                self.assertTrue(D.APP.owner_pw_move(), pw[:20])
                self.assertTrue(D.is_pw_hash(store.v["MODS_PASSWORD"]))
                self.restart(store)
                self.assertTrue(D.owner_pw_ok(pw), pw[:20])
                self.assertFalse(D.owner_pw_ok(pw + "x"), pw[:20])
                self.assertEqual(D.owner_pw_long(), len(pw) >= 12, pw[:20])
                self.log_is_clean(pw, store.v["MODS_PASSWORD"])

    def test_both_kinds_of_store_get_the_same_compare_and_swap(self):
        store = FakeStore(self, False, harness.PASSWORD)
        self.assertTrue(D.APP.owner_pw_move())
        (sent,) = store.sent
        self.assertEqual(sent["action"], "set-secret")
        self.assertEqual(sent["name"], "MODS_PASSWORD")
        self.assertEqual(sent["expect_sha256"], hashlib.sha256(harness.PASSWORD.encode()).hexdigest())
        self.assertEqual(sent["timeout"], 30)
        self.assertTrue(D.check_password(harness.PASSWORD, sent["value"]))
        self.assertEqual(stored(), sent["value"])


# ---------------------------------------------------------------- 8a: the move and a password change at once
class MoveRace(MoveBase):
    def test_a_change_during_the_move_wins(self):
        for move_first in (True, False):
            with self.subTest(move_first=move_first):
                self.plain()
                D.APP.owner_pw_moved = False
                clear_lockouts()
                res = {}
                D._OWNER_PW_LOCK.acquire()
                try:
                    mv = threading.Thread(target=lambda: res.update(move=D.APP.owner_pw_move()), daemon=True)
                    ch = threading.Thread(target=lambda: res.update(change=self.owner.call(
                        "/api/password", {"current": harness.PASSWORD, "new": NEW_PW})[:2]), daemon=True)
                    for th in ((mv, ch) if move_first else (ch, mv)):
                        th.start()
                        time.sleep(0.3)
                    self.assertEqual(res, {}, "both wait for the owner-password lock")
                finally:
                    D._OWNER_PW_LOCK.release()
                mv.join(30)
                ch.join(30)
                self.assertEqual(res["change"][0], 200, res)
                self.assertTrue(D.is_pw_hash(stored()))
                if not D.IS_WIN:
                    self.assertEqual(harness.stored_key("MODS_PASSWORD"), stored())
                else:
                    self.assertEqual(D.APP.secrets._win_read("MODS_PASSWORD"), stored())
                clear_lockouts()
                self.assertEqual(self.login(NEW_PW), 200, "the new password works")
                self.assertEqual(self.login(harness.PASSWORD), 401, "the old one does not")
                self.assertEqual(D.APP.state.get("owner_pw_long"), D.owner_pw_fp(stored()))


# ------------------------------------------------------------------------------------- 9: the move fails
class MoveFails(MoveBase):
    def check_plain_kept(self):
        self.assertEqual(stored(), harness.PASSWORD)
        if not D.IS_WIN:
            self.assertEqual(harness.stored_key("MODS_PASSWORD"), harness.PASSWORD)
        else:
            self.assertEqual(D.APP.secrets._win_read("MODS_PASSWORD"), harness.PASSWORD)
        self.assertFalse(D.APP.owner_pw_moved, "tried again later")
        self.assertAlmostEqual(D.APP.owner_pw_due, time.time() + 600, delta=30)
        self.assertEqual(self.login(harness.PASSWORD), 200)

    def test_store_write_fails_on_this_platform(self):
        D.APP.owner_pw_due = 0
        if D.IS_WIN:
            p = mock.patch.object(D.APP.secrets, "_win_write", side_effect=OSError("disk full"))
        else:
            p = mock.patch.object(D, "control", lambda *a, **k: {"ok": False, "msg": "x"})
        with p:
            D.APP.owner_pw_tick()
        self.check_plain_kept()
        out = self.log_is_clean()
        self.assertIn("owner password: could not store the salted hash yet (", out)
        self.assertIn(") - trying again in 10 minutes\n", out)

    def test_helper_refusals_keep_the_plain_value(self):
        for answer in ({"ok": False, "msg": "x"}, {"ok": False, "msg": "timed out waiting for the server helper"},
                       {"ok": False}, {"ok": False, "msg": "saved, but reading it back gave something else"}, None, "junk"):
            with self.subTest(answer=answer):
                store = FakeStore(self, False, harness.PASSWORD)
                store.answer = answer if answer is not None else {}
                D.APP.owner_pw_moved, D.APP.owner_pw_due = False, 0
                D.APP.owner_pw_tick()
                self.assertEqual(stored(), harness.PASSWORD)
                self.assertFalse(D.APP.owner_pw_moved)
                self.assertTrue(D.owner_pw_ok(harness.PASSWORD))
        self.log_is_clean()

    def test_read_back_differs_puts_the_plain_value_back(self):
        for win in (False, True):
            with self.subTest(win=win):
                self.plain()
                store = FakeStore(self, win, harness.PASSWORD)
                store.read_back = lambda: ""
                D.APP.owner_pw_moved = False
                self.assertFalse(D.APP.owner_pw_move())
                if win:
                    self.assertEqual(len(store.writes), 2)
                    self.assertEqual(store.writes[1], harness.PASSWORD, "written back")
                self.assertEqual(store.v["MODS_PASSWORD"], harness.PASSWORD if win else store.writes[0])
                self.assertEqual(stored(), harness.PASSWORD, "the cache keeps the plain value")
                self.assertTrue(D.owner_pw_ok(harness.PASSWORD))
                self.assertFalse(D.APP.owner_pw_moved)
                self.log_is_clean(*store.writes)


# ----------------------------------------------------------------------------- 10: compare-and-swap
class MoveSwap(MoveBase):
    def test_helper_says_changed(self):
        store = FakeStore(self, False, "a-new-plain-pw-from-reset")     # a reset tool wrote another one meanwhile
        self.assertFalse(D.APP.owner_pw_move())
        self.assertEqual(store.writes, [], "nothing stored")
        self.assertEqual(store.v["MODS_PASSWORD"], "a-new-plain-pw-from-reset")
        self.assertTrue(D.APP.owner_pw_moved)
        self.assertIn("owner password: changed outside the dashboard meanwhile - left alone\n", self.log_is_clean())

    def test_secrets_dat_changed(self):
        for other in ("a-new-plain-pw-from-reset", ""):       # another value, or none (a reset, or DPAPI failed)
            with self.subTest(other=other):
                store = FakeStore(self, True, other)
                D.APP.owner_pw_moved = False
                self.assertFalse(D.APP.owner_pw_move())
                self.assertEqual(store.writes, [], "no write")
                self.assertTrue(D.APP.owner_pw_moved)
                self.assertEqual(stored(), harness.PASSWORD)

    @unittest.skipUnless(D.IS_WIN, "secrets.dat with DPAPI is Windows only")
    def test_real_secrets_dat(self):
        real = D.APP.secrets._win_read
        with mock.patch.object(D.APP.secrets, "_win_read", lambda n: "another-value-1" if n == "MODS_PASSWORD" else real(n)), \
                mock.patch.object(D.APP.secrets, "_win_write", side_effect=AssertionError("no write")):
            self.assertFalse(D.APP.owner_pw_move())
        D.APP.owner_pw_moved = False
        reads = []
        with mock.patch.object(D.APP.secrets, "_win_read", lambda n: (reads.append(n), real(n) if len(reads) == 1 else "")[1]):
            self.assertFalse(D.APP.owner_pw_move())
        self.assertEqual(real("MODS_PASSWORD"), harness.PASSWORD, "the plain value was written back")
        self.assertEqual(stored(), harness.PASSWORD)


# ----------------------------------------------------------------------- crashes right after each step
class MoveCrash(MoveBase):
    """The dashboard stops right after one step of the move; then it starts again. The plain password must still
    log in every time, and the next start finishes the job or leaves a hash alone."""

    def run_until_crash(self, win, where):
        self.plain()
        D.APP.owner_pw_moved = False
        tok = self.owner_device()
        store = FakeStore(self, win, harness.PASSWORD)
        stamps, real_stamp, real_save, real_state = [], D._device_stamp, D.save_devices, D.APP.save_state

        def stamp(user):
            stamps.append(user)
            if where == "before swap" or (where == "after swap" and len(stamps) == 2):
                raise Crash()
            return real_stamp(user)

        def save(devs):
            real_save(devs)
            if where == "after re-stamp":
                raise Crash()

        def state():
            real_state()
            if where == "after flag":
                raise Crash()
        if where in ("write", "read back"):
            store.crash.add(where)
        with mock.patch.object(D, "_device_stamp", stamp), mock.patch.object(D, "save_devices", save), \
                mock.patch.object(D.APP, "save_state", state):
            with self.assertRaises(Crash):
                D.APP.owner_pw_move()
        self.assertFalse(D._OWNER_PW_LOCK.locked() or D._DEV_LOCK.locked(), "no lock left held")
        return store, tok

    @mock.patch.object(D, "OWNER_PW_ROUNDS", 1000)       # (only to keep the test quick; the format is the same)
    def test_crash_after_each_step(self):
        for win in (False, True):
            for where in ("write", "read back", "before swap", "after swap", "after re-stamp", "after flag"):
                with self.subTest(win=win, where=where):
                    store, tok = self.run_until_crash(win, where)
                    h = store.v["MODS_PASSWORD"]
                    self.assertTrue(D.is_pw_hash(h), "the store holds the full hash, never neither")
                    self.assertTrue(D.check_password(harness.PASSWORD, h))
                    # even before the restart, the running dashboard still takes the password
                    self.assertTrue(D.owner_pw_ok(harness.PASSWORD))
                    self.restart(store)
                    self.assertTrue(D.owner_pw_ok(harness.PASSWORD), "not locked out")
                    self.assertFalse(D.owner_pw_ok("wrong-password-1"))
                    self.assertFalse(D.owner_pw_ok(h))
                    # the remembered device: kept once it was re-stamped, else it simply logs in again
                    kept = D.device_login(tok, "127.0.0.1")
                    if where in ("after re-stamp", "after flag"):
                        self.assertIsNotNone(kept, "re-stamped before the crash")
                    else:
                        self.assertIsNone(kept, "dropped: the owner types the password once")
                    # the flag: only when it was written for this hash; else "short" (the safe side)
                    self.assertEqual(D.owner_pw_long(), where == "after flag")
                    # the next start writes nothing more
                    n = len(store.writes)
                    self.assertTrue(D.APP.owner_pw_move())
                    self.assertEqual(len(store.writes), n)
                    self.log_is_clean(h)


# --------------------------------------------------------------------------------------------- 11: the tick
class MoveTick(MoveBase):
    def test_tick(self):
        calls = []
        with mock.patch.object(D.APP, "owner_pw_move", lambda: calls.append(1)):
            D.APP.owner_pw_due = time.time() + 300
            D.APP.owner_pw_tick()
            self.assertEqual(calls, [], "not yet")
            D.APP.owner_pw_due = time.time() - 1
            D.APP.owner_pw_tick()
            self.assertEqual(calls, [1])
            self.assertAlmostEqual(D.APP.owner_pw_due, time.time() + 600, delta=30)
            D.APP.owner_pw_tick()
            self.assertEqual(calls, [1], "the next try is 10 minutes later")
            D.APP.owner_pw_due, D.APP.owner_pw_moved = 0, True
            D.APP.owner_pw_tick()
            self.assertEqual(calls, [1], "done once: never again")

    def test_a_raising_move_does_not_raise_and_waits_10_minutes(self):
        D.APP.owner_pw_due = 0
        with mock.patch.object(D.APP, "owner_pw_move", side_effect=RuntimeError(harness.PASSWORD)):
            D.APP.owner_pw_tick()
            self.assertAlmostEqual(D.APP.owner_pw_due, time.time() + 600, delta=30)
            D.APP.owner_pw_tick()
        out = self.log_is_clean()
        self.assertEqual(out.count("could not store the salted hash yet (RuntimeError)"), 1, out)

    def test_new_app_starts_with_the_wait(self):
        self.assertEqual(D.OWNER_PW_MOVE_AFTER, 600)
        src = open(D.__file__, encoding="utf-8").read()
        self.assertIn('("owner password", self.owner_pw_tick)', src, "the monitor runs the tick")
        self.assertIn("self.owner_pw_due = time.time() + OWNER_PW_MOVE_AFTER", src)

    def test_tick_does_the_move(self):
        store = FakeStore(self, False, harness.PASSWORD)
        D.APP.owner_pw_due = 0
        D.APP.owner_pw_tick()
        self.assertTrue(D.APP.owner_pw_moved)
        self.assertTrue(D.is_pw_hash(store.v["MODS_PASSWORD"]))


# ------------------------------------------------------------------------------------------- 13: imports
class MoveImport(MoveBase):
    def test_export_and_import_leave_the_owner_password_alone(self):
        h = self.store_hash(NEW_PW)
        flag = D.APP.state.get("owner_pw_long")
        self.assertTrue(flag)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "export.zip")
        D.build_export(path, False)
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                data = z.read(n).decode("utf-8", "replace")
                self.assertNotIn(h, data, n)
                self.assertNotIn(flag, data, n)
                self.assertNotIn("owner_pw_long", data, n)
        cfg = D.INSTANCES["main"].CONFIG
        with open(cfg, "rb") as f:
            raw = f.read()

        def put_back():
            with open(cfg, "wb") as f:
                f.write(raw)
        self.addCleanup(put_back)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ServerConfig.toml", raw.decode("utf-8"))
            z.writestr("easyserver-export.json", json.dumps({"settings": {
                "MODS_PASSWORD": "imported-pw-1", "owner_pw_long": "0" * 32}, "state": {"owner_pw_long": "0" * 32}}))
            z.writestr("state.json", json.dumps({"owner_pw_long": "0" * 32}))
        st, j, _ = self.owner.call("/api/import", method="PUT", raw=buf.getvalue(), headers={"Content-Type": "application/zip"})
        self.assertEqual(st, 200, j)
        self.assertEqual(stored(), h)
        self.assertEqual(D.APP.state.get("owner_pw_long"), flag)
        self.assertTrue(D.owner_pw_ok(NEW_PW))
        self.assertFalse(D.owner_pw_ok("imported-pw-1"))


# ------------------------------------------------------------------------- review additions (move, part 2)
class MoveReview(MoveBase):
    def test_secrets_dat_write_fails_on_any_platform(self):
        # spec test 9, Windows half, run on every platform through the fake secrets.dat
        store = FakeStore(self, True, harness.PASSWORD)
        D.APP.owner_pw_due = 0
        with mock.patch.object(D.APP.secrets, "_win_write", side_effect=OSError("disk full")):
            D.APP.owner_pw_tick()
        self.assertEqual(store.v["MODS_PASSWORD"], harness.PASSWORD)
        self.assertEqual(stored(), harness.PASSWORD)
        self.assertFalse(D.APP.owner_pw_moved, "tried again later")
        self.assertAlmostEqual(D.APP.owner_pw_due, time.time() + 600, delta=30)
        self.assertTrue(D.owner_pw_ok(harness.PASSWORD))
        self.assertIn("owner password: could not store the salted hash yet (", self.log_is_clean())

    def test_device_remembered_while_the_move_swaps_keeps_working(self):
        # remember_device makes the stamp under _DEV_LOCK: a move that swaps the stored value (and re-stamps the
        # devices it finds) while a login is remembering a device can't leave that device with a stale stamp
        self.owner_device()                 # (an accounts key exists)
        res = {}
        D._DEV_LOCK.acquire()
        try:
            th = threading.Thread(target=lambda: res.update(tok=D.remember_device("owner", "127.0.0.1", "Test")),
                                  daemon=True)
            th.start()
            time.sleep(0.3)
            self.assertTrue(th.is_alive(), "waits for the device lock")
            with D.LOCK:                    # what the move does under _DEV_LOCK
                D.APP.secrets.cache["MODS_PASSWORD"] = D.hash_password(harness.PASSWORD, rounds=1000)
        finally:
            D._DEV_LOCK.release()
        th.join(10)
        self.assertIsNotNone(D.device_login(res["tok"], "127.0.0.1"), "the new device still logs in")


class SecretsDatLock(unittest.TestCase):
    """secrets.dat is rewritten whole on every write: two writers in the dashboard at once (the move and a settings
    save) must not undo each other's change."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.s = D.Secrets.__new__(D.Secrets)
        self.s.cache = {}
        self.s.file = os.path.join(tmp, "secrets.dat")
        p = mock.patch.object(D, "_dpapi", lambda data, protect: data, create=True)    # (no DPAPI on Linux)
        p.start()
        self.addCleanup(p.stop)

    def test_one_rewrite_at_a_time(self):
        D._WIN_SECRETS_LOCK.acquire()
        try:
            th = threading.Thread(target=self.s._win_write, args=("NTFY_TOPIC", "made-up-topic"), daemon=True)
            th.start()
            time.sleep(0.3)
            self.assertTrue(th.is_alive())
            self.assertFalse(os.path.exists(self.s.file), "nothing written while another write runs")
        finally:
            D._WIN_SECRETS_LOCK.release()
        th.join(10)
        self.assertEqual(self.s._win_read("NTFY_TOPIC"), "made-up-topic")

    def test_two_writers_lose_nothing(self):
        real = D.Secrets._win_lines

        def slow_lines(s, strict=False):
            m = real(s, strict)
            time.sleep(0.01)                # widen the read-modify-write gap
            return m
        names = ("NTFY_TOPIC", "VT_API_KEY", "MODS_PASSWORD", "SMTP_PASSWORD")
        with mock.patch.object(D.Secrets, "_win_lines", slow_lines):
            ths = [threading.Thread(target=self.s._win_write, args=(n, "made-up-%s" % n.lower()), daemon=True)
                   for n in names]
            for th in ths:
                th.start()
            for th in ths:
                th.join(10)
        for n in names:
            self.assertEqual(self.s._win_read(n), "made-up-%s" % n.lower())


# ------------------------------------------------------------- 1.24.0 final pass: the helper's answer came too late
class MoveLateAnswer(MoveBase):
    def owner_stamps(self):
        return [d.get("stamp") for d in D.load_devices() if str(d.get("user", "owner")).lower() == "owner"]

    def test_the_same_hash_goes_again_and_the_move_finishes(self):
        self.plain()
        store = FakeStore(self, False, harness.PASSWORD)
        self.owner_device()
        real = store.control
        late = [True]

        def control(action, timeout=240, **kw):
            r = real(action, timeout=timeout, **kw)      # the helper writes the hash ...
            if late[0]:
                late[0] = False
                return {"ok": False, "msg": "timed out waiting for the server helper"}   # ... but answers too late
            return r
        with mock.patch.object(D, "control", control):
            self.assertFalse(D.APP.owner_pw_move())
            self.assertFalse(D.APP.owner_pw_moved)
            self.assertEqual(stored(), harness.PASSWORD, "no clear answer: the cache keeps the plain value")
            self.assertTrue(D.is_pw_hash(store.v["MODS_PASSWORD"]))
            self.assertTrue(D.APP.owner_pw_move(), "the second try finishes the move")
        self.assertEqual(len({s["value"] for s in store.sent}), 1, "the same hash was sent again")
        self.assertEqual(stored(), store.v["MODS_PASSWORD"], "the cache holds the hash")
        self.assertTrue(D.APP.owner_pw_moved)
        self.assertIsNone(D.APP.owner_pw_pending)
        out = self.log_is_clean(store.v["MODS_PASSWORD"])
        self.assertNotIn("changed outside the dashboard", out)
        self.assertEqual(self.owner_stamps(), [D._device_stamp("owner")], "the owner's device was re-stamped")
        self.restart(store)
        self.assertEqual(self.owner_stamps(), [D._device_stamp("owner")], "and still matches after a restart")
        self.assertEqual(self.login(harness.PASSWORD), 200)

    def test_a_new_plain_value_gets_a_new_hash(self):
        self.plain()
        D.APP.owner_pw_pending = ("some-other-plain-pw", D.hash_password("some-other-plain-pw", rounds=1000))
        store = FakeStore(self, False, harness.PASSWORD)
        self.assertTrue(D.APP.owner_pw_move())
        self.assertTrue(D.check_password(harness.PASSWORD, store.sent[0]["value"]))
        self.assertIsNone(D.APP.owner_pw_pending)

    def test_changed_and_saved_answers_leave_nothing_pending(self):
        for answer in ({"ok": False, "msg": "changed"}, {"ok": False, "msg": "x"}):
            with self.subTest(answer=answer):
                self.plain()
                store = FakeStore(self, False, harness.PASSWORD)
                store.answer = answer
                D.APP.owner_pw_moved, D.APP.owner_pw_pending = False, None
                self.assertFalse(D.APP.owner_pw_move())
                if answer["msg"] == "changed":
                    self.assertIsNone(D.APP.owner_pw_pending)
                else:
                    self.assertEqual(D.APP.owner_pw_pending[0], harness.PASSWORD)
                    self.assertEqual(D.APP.owner_pw_pending[1], store.sent[0]["value"])
        D.APP.owner_pw_pending = None


if __name__ == "__main__":
    unittest.main()
