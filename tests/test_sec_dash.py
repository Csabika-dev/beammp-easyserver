"""Security review, the dashboard itself: the config reader agrees with the game server about what a value
says, shared files are never opened through a link, another computer is only talked to after its SSH identity
was confirmed (and stays tied to that identity when its address changes), the email test and the relay test
can't be used to look around the home network, a vote kick's reason can't put a link into the Discord alert,
and a crafted mod can't keep the vehicle reader busy for hours."""
import base64
import hashlib
import inspect
import io
import json
import os
import re
import tempfile
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D, Client

KEY_A = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"A" * 32).decode()
KEY_B = base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"B" * 32).decode()
CONFIG = '[General]\nName = "Test"\nPort = 30814\nMap = "/levels/gridmap_v2/info.json"\n'


def errors(text):
    return [i["message"] for i in D.validate_config(text, 30815, True)[1] if i["level"] == "error"]


class ConfigReader(unittest.TestCase):
    """Finding: \\uXXXX was read as plain letters, so ResourceFolder = "\\u002e\\u002e\\u002f..." passed as a folder name."""

    def test_unicode_escapes_are_read_like_toml_does(self):
        self.assertEqual(D._parse_value(r'"../servers"'), "../servers")
        self.assertEqual(D._parse_value(r'"\U0000002e."'), "..")
        self.assertEqual(D._parse_value(r'"a\tb\nc\\d\"e\rf\bg\fh"'), 'a\tb\nc\\d"e\rf\bg\fh')

    def test_what_toml_refuses_is_refused(self):
        for bad in (r'"\q"', r'"\x41"', r'"\u12"', r'"\u12G4"', r'"\U0011FFFF"', r'"\ud800"', r'"\/"', r'"\ "', '"a\\'):
            with self.assertRaises(ValueError, msg=bad):
                D._parse_value(bad)

    def test_escaped_resource_folder_is_caught(self):
        self.assertEqual(errors(CONFIG + 'ResourceFolder = "Resources"\n'), [])
        for sneaky in (r"../servers/s2/Resources", r"..", r"Res/x",
                       r"\U0000002e\U0000002e", r"\/etc", r"a\b"):
            got = errors(CONFIG + 'ResourceFolder = "%s"\n' % sneaky)
            self.assertTrue(got, sneaky)
        self.assertIn("simple folder name", " ".join(errors(CONFIG + r'ResourceFolder = "../x"' + "\n")))

    def test_lines_are_counted_like_toml_does(self):
        self.assertEqual(D._toml_lines("a b\x0cc\x85d\r\ne\n"), ["a b\x0cc\x85d", "e"])
        data, _, issues = D.toml_parse('[General]\nName = "a b c\x85d"\n')
        self.assertEqual((data["General"]["Name"], issues), ("a b c\x85d", []))
        # what the server reads as one comment line must not be a setting here
        data, _, _ = D.toml_parse('[General]\n# note ResourceFolder = "Resources"\n')
        self.assertNotIn("ResourceFolder", data["General"])

    def test_text_over_several_lines_cannot_hide_settings(self):
        # the server reads ''' ... ''' as ONE text value; read line by line, the lines inside looked like settings
        # here, so a harmless ResourceFolder was shown while the server used the one after the block
        sneaky = (CONFIG + "Description = '''\nResourceFolder = \"Resources\"\n[Misc]\n# '''\n"
                  "ResourceFolder = \"../servers/s2/Resources\"\n")
        self.assertTrue(errors(sneaky))
        try:
            import tomllib
        except ImportError:
            tomllib = None
        if tomllib:                                 # what a real TOML reader makes of it
            self.assertEqual(tomllib.loads(sneaky)["General"]["ResourceFolder"], "../servers/s2/Resources")
        for bad in ("'''", "''''", "'''a'''", "'a'b'", '"""', '"""a"""'):
            with self.assertRaises(ValueError, msg=bad):
                D._parse_value(bad)
        self.assertTrue(errors(CONFIG + "Tags = '\"' # x'\nResourceFolder = \"ok\"\n"))
        self.assertEqual(D._parse_value("'C:\\plain\\text'"), "C:\\plain\\text")     # an ordinary '...' value still works
        self.assertEqual(D._parse_value("''"), "")

    def test_control_characters_are_an_error(self):
        for ch in ("\x00", "\x0b", "\x0c", "\r", "\x1b", "\x7f"):
            got = errors(CONFIG + '# note%sResourceFolder = "x"\n' % ch)
            self.assertTrue(any("control character" in m for m in got), repr(ch))
        self.assertEqual(errors(CONFIG.replace("\n", "\r\n") + 'Tags = "a\tb"\r\n'), [])      # Windows line ends and tabs are fine

    def test_written_values_stay_on_their_line(self):
        for v in ("a\rb", "a\x0cb\x00c\x7f", "plain", 'q"\\\n\t', "  ok"):
            out = D.toml_format(v)
            self.assertIsNone(re.search(r"[\x00-\x1f\x7f]", out), repr(out))
            self.assertEqual(D._parse_value(out), v)
        text = D.toml_set(CONFIG, "General", "Description", 'x\r[General]\rResourceFolder = "../y"')
        data, _, issues = D.toml_parse(text)
        self.assertEqual(issues, [])
        self.assertNotIn("ResourceFolder", data["General"])
        self.assertEqual(D.toml_set(CONFIG, "General", "Name", "New"), CONFIG.replace('"Test"', '"New"'))   # nothing else changes

    def test_save_is_refused(self):
        o = harness.owner()
        before = D.APP.read_config_text()
        st, r, _ = o.call("/api/config/save", {"raw": before + r'ResourceFolder = "../other"' + "\n"})
        self.assertEqual(st, 400, r)
        self.assertEqual(D.APP.read_config_text(), before)


class SharedFiles(unittest.TestCase):
    """Finding: Server.log and the quarantine notes were opened with open(), which follows links the game server makes."""

    def setUp(self):
        self.o = harness.owner()
        self.inst = D.INSTANCES["main"]
        self.secret = os.path.join(tempfile.mkdtemp(), "users.json")
        with open(self.secret, "w") as f:
            f.write("TOP-SECRET-HASH\n")

    def link(self, path):
        try:
            os.remove(path)
        except OSError:
            pass
        try:
            os.symlink(self.secret, path)
        except (OSError, NotImplementedError):
            self.skipTest("this account can't make links")
        self.addCleanup(lambda: os.path.lexists(path) and os.remove(path))

    def test_readers_use_open_shared(self):
        for fn in (D.tail_log, D.Handler.get_logs_explain, D.list_quarantine):
            src = inspect.getsource(fn)
            self.assertIn("open_shared(", src, fn.__name__)
            self.assertIsNone(re.search(r"(?<![\w.])open\(", src), fn.__name__)

    def test_open_shared_refuses_links_without_o_nofollow(self):
        with mock.patch.object(D.os.path, "islink", lambda p: True), mock.patch.object(D.os, "O_NOFOLLOW", 0, create=True):
            delattr(D.os, "O_NOFOLLOW")
            try:
                with self.assertRaises(OSError):
                    D.open_shared(self.secret)
            finally:
                D.os.O_NOFOLLOW = 0             # so that mock can put the real value back (or remove it again)

    def test_log_through_a_link_is_not_shown(self):
        with open(self.inst.SERVER_LOG, "w") as f:
            f.write("[INFO] hello\n")
        self.assertEqual(self.o.call("/api/logs")[1]["lines"], ["[INFO] hello"])      # a real log still works
        self.link(self.inst.SERVER_LOG)
        st, r, _ = self.o.call("/api/logs")
        self.assertNotIn("TOP-SECRET", json.dumps(r))
        self.assertEqual(D.tail_log(), ([], []))
        st, r, _ = self.o.call("/api/logs/explain")
        self.assertNotIn("TOP-SECRET", json.dumps(r))
        self.assertEqual(r["lines"], 0)

    def test_quarantine_note_through_a_link_is_not_shown(self):
        z = os.path.join(self.inst.QUAR_DIR, "bad.zip")
        with open(z, "w") as f:
            f.write("x")
        self.addCleanup(os.remove, z)
        with open(z + ".why.txt", "w") as f:
            f.write("it had a virus")
        self.assertEqual(D.list_quarantine(), [{"name": "bad.zip", "why": "it had a virus"}])
        self.link(z + ".why.txt")
        self.assertEqual(D.list_quarantine(), [{"name": "bad.zip", "why": ""}])


class PiDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for p in (mock.patch.object(D, "PI_DIR", self.dir), mock.patch.dict(D._PI, {"scan": None, "scanning": False, "job": None}),
                  mock.patch.dict(D._PI_TRUST, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def known_hosts(self):
        try:
            with open(os.path.join(self.dir, "known_hosts")) as f:
                return f.read().splitlines()
        except OSError:
            return []


class FakeProc:
    made = []

    def __init__(self, args, env=None, stdin=None, **kw):
        self.args, self.env, self.stdout, self.stdin = args, env, io.BytesIO(b"ok\n"), io.BytesIO()
        FakeProc.made.append(self)

    def wait(self):
        return 0

    def kill(self):
        pass


class SshIdentity(PiDir):
    """Findings: the first login sent the password to whatever answered, and a paired computer was followed to a
    new address by its network chip number alone, where any SSH identity was accepted."""

    def args(self, pi, **kw):
        FakeProc.made = []
        with mock.patch.object(D, "pi_ssh_exe", lambda name="ssh": "/usr/bin/" + name), \
                mock.patch.object(D, "pi_key", lambda: (os.path.join(self.dir, "id"), "ssh-ed25519 AAAA beammp-easyserver")), \
                mock.patch.object(D.subprocess, "Popen", FakeProc):
            D.pi_ssh(dict(pi, ip="192.168.0.77", user="pi"), "true", **kw)
        return FakeProc.made[0].args

    def test_unknown_identities_are_never_accepted_by_default(self):
        for pi, kw in (({}, {}), ({}, {"password": "pw"}), ({"hk": "es-0123456789abcdef"}, {}),
                       ({"hk": "es-0123456789abcdef"}, {"password": "pw"}),
                       ({"hk": "es-0123456789abcdef", "hk_new": True}, {"password": "pw"}),     # never together with a password
                       ({"hk_new": True}, {}), ({"hk": "-oProxyCommand=x", "hk_new": True}, {})):
            a = self.args(pi, **kw)
            self.assertIn("StrictHostKeyChecking=yes", a, (pi, kw))
            self.assertNotIn("accept-new", " ".join(a), (pi, kw))
            self.assertNotIn("ProxyCommand", " ".join(a))

    def test_the_identity_is_tied_to_the_entry_not_the_address(self):
        a = self.args({"hk": "es-0123456789abcdef"})
        self.assertIn("HostKeyAlias=es-0123456789abcdef", a)
        self.assertIn("HashKnownHosts=no", a)
        self.assertNotIn("HostKeyAlias", " ".join(self.args({})))                 # paired by an older version: by address
        self.assertIn("StrictHostKeyChecking=accept-new", self.args({"hk": "es-0123456789abcdef", "hk_new": True}))

    def test_fingerprint_is_what_ssh_keygen_prints(self):
        want = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(KEY_A)).digest()).decode().rstrip("=")
        self.assertEqual(D.pi_fingerprint(KEY_A), want)
        self.assertRegex(want, r"^SHA256:[A-Za-z0-9+/]{43}$")

    def test_hostkey_only_takes_well_formed_answers_for_that_address(self):
        out = ("# 192.168.0.77:22 SSH-2.0-OpenSSH_9.2\n192.168.0.9 ssh-ed25519 %s\n192.168.0.77 ssh-rsa %s\n"
               "192.168.0.77 ssh-ed25519 %s\n192.168.0.77 ssh-ed25519 not/base64!\n" % (KEY_B, KEY_B, KEY_A)).encode()
        run = mock.Mock(return_value=mock.Mock(stdout=out))
        with mock.patch.object(D, "pi_ssh_exe", lambda name="ssh": "/usr/bin/" + name), mock.patch.object(D.subprocess, "run", run):
            self.assertEqual(D.pi_hostkey("192.168.0.77"), ("ssh-ed25519", KEY_A))
        self.assertEqual(run.call_args[0][0][0], "/usr/bin/ssh-keyscan")
        self.assertEqual(run.call_args[0][0][-1], "192.168.0.77")

    def test_trust_asks_first_and_saves_only_after_a_yes(self):
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)):
            with self.assertRaises(D.PiConfirm) as cm:
                D.pi_trust("192.168.0.77")
            self.assertEqual(cm.exception.fingerprint, D.pi_fingerprint(KEY_A))
            self.assertIn(D.pi_fingerprint(KEY_A), str(cm.exception))
            self.assertEqual(self.known_hosts(), [])
            with self.assertRaises(D.PiConfirm):
                D.pi_trust("192.168.0.78")                       # a yes for one address is not a yes for another
            with self.assertRaises(D.PiConfirm):
                D.pi_trust("192.168.0.77")                       # pressing the button again is not a yes
            self.assertEqual(self.known_hosts(), [])
            hk = D.pi_trust("192.168.0.77", said=D.pi_fingerprint(KEY_A))
        self.assertRegex(hk, r"^es-[0-9a-f]{16}$")
        self.assertEqual(self.known_hosts(), ["%s ssh-ed25519 %s" % (hk, KEY_A)])

    def test_trust_with_odd_text_sent_back_is_just_a_no(self):
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)):
            for said in ("SHA256:\u00e9\u4e2d", "\x00", "x" * 5000):
                with mock.patch.dict(D._PI_TRUST, {}, clear=True):
                    with self.assertRaises(D.PiConfirm):
                        D.pi_trust("192.168.0.77", said=said)
        self.assertEqual(self.known_hosts(), [])

    def test_trust_asks_again_when_the_identity_changed_in_between(self):
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)):
            with self.assertRaises(D.PiConfirm):
                D.pi_trust("192.168.0.77")
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_B)):
            with self.assertRaises(D.PiConfirm) as cm:
                D.pi_trust("192.168.0.77")
            self.assertEqual(cm.exception.fingerprint, D.pi_fingerprint(KEY_B))
            self.assertEqual(self.known_hosts(), [])
            with self.assertRaises(D.PiConfirm):
                D.pi_trust("192.168.0.79", said=D.pi_fingerprint(KEY_A))        # the fingerprint sent back must be this one
            hk = D.pi_trust("192.168.0.79", said=D.pi_fingerprint(KEY_B))
        self.assertEqual(self.known_hosts(), ["%s ssh-ed25519 %s" % (hk, KEY_B)])

    def test_a_yes_is_only_good_for_ten_minutes(self):
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)):
            with self.assertRaises(D.PiConfirm):
                D.pi_trust("192.168.0.77")
            with mock.patch.object(D, "now", lambda: int(time.time()) + 601):
                with self.assertRaises(D.PiConfirm):
                    D.pi_trust("192.168.0.77")

    def test_pair_logs_in_under_the_confirmed_identity_and_keeps_it(self):
        calls = []

        def ssh(pi, cmd, password=None, stdin_data=None, timeout=60, on_line=None):
            calls.append((dict(pi), password))
            return 0, "ES_BITS=64 ES_HOST=garage ES_KEY_OK"
        with mock.patch.object(D, "pi_ssh", ssh), mock.patch.object(D, "pi_key", lambda: ("k", "ssh-ed25519 AAAA x")), \
                mock.patch.object(D, "pi_banner", lambda ip: ""), mock.patch.object(D, "pi_neighbors", lambda: {}):
            D.pi_pair("192.168.0.77", "pi", "secret", "es-0123456789abcdef")
        self.assertEqual([c[0].get("hk") for c in calls], ["es-0123456789abcdef"] * 2)
        self.assertFalse(any(c[0].get("hk_new") for c in calls))
        self.assertEqual(D.pi_saved()[0]["hk"], "es-0123456789abcdef")

    def test_unpin(self):
        D.pi_pin("es-aaaaaaaaaaaaaaaa", "ssh-ed25519", KEY_A)
        D.pi_pin("es-bbbbbbbbbbbbbbbb", "ssh-ed25519", KEY_B)
        D.pi_unpin("es-aaaaaaaaaaaaaaaa")
        self.assertEqual(self.known_hosts(), ["es-bbbbbbbbbbbbbbbb ssh-ed25519 " + KEY_B])
        D.pi_unpin("es-cccccccccccccccc")                       # not there: nothing happens
        self.assertEqual(len(self.known_hosts()), 1)

    def test_adopt_an_identity_saved_by_address(self):
        if not D.pi_ssh_exe("ssh-keygen"):
            self.skipTest("no ssh-keygen here")
        self.assertEqual(D.pi_hk_adopt("192.168.0.50"), "")                     # nothing saved: nothing to go by
        with open(os.path.join(self.dir, "known_hosts"), "w") as f:
            f.write("192.168.0.50 ssh-ed25519 %s\n192.168.0.51 ssh-ed25519 %s\n" % (KEY_A, KEY_B))
        hk = D.pi_hk_adopt("192.168.0.50")
        self.assertRegex(hk, r"^es-[0-9a-f]{16}$")
        self.assertIn("%s ssh-ed25519 %s" % (hk, KEY_A), self.known_hosts())
        self.assertNotIn("%s ssh-ed25519 %s" % (hk, KEY_B), self.known_hosts())
        self.assertEqual(D.pi_hk_adopt("192.168.0.99"), "")


class MovedComputer(PiDir):
    MAC = "d8:3a:dd:11:22:33"

    def scan(self, answer, calls):
        def ssh(pi, cmd, password=None, stdin_data=None, timeout=60, on_line=None):
            calls.append(dict(pi))
            return answer
        with mock.patch.object(D, "pi_lan_ip", lambda: "192.168.0.120"), mock.patch.object(D, "pi_banner", lambda ip: ""), \
                mock.patch.object(D, "pi_neighbors", lambda: {"192.168.0.66": self.MAC}), mock.patch.object(D, "pi_ssh", ssh), \
                mock.patch.object(D, "pi_open", lambda ip, port, timeout=0.7: False), \
                mock.patch.object(D, "pi_hostname", lambda ip: ""), \
                mock.patch.object(D.socket, "gethostbyname", side_effect=OSError("no mdns")):
            D.pi_scan()
        return [x["ip"] for x in D.pi_saved()]

    def test_same_chip_number_with_another_identity_is_not_followed(self):
        D.pi_remember("192.168.0.50", user="pi", mac=self.MAC, hk="es-0123456789abcdef")
        calls = []
        self.assertEqual(self.scan((255, "Host key verification failed."), calls), ["192.168.0.50"])
        self.assertEqual((calls[0]["ip"], calls[0]["hk"]), ("192.168.0.66", "es-0123456789abcdef"))
        self.assertEqual(self.scan((255, "ssh: connect to host 192.168.0.66 port 22: Connection timed out"), []), ["192.168.0.50"])

    def test_the_same_computer_is_followed(self):
        D.pi_remember("192.168.0.50", user="pi", mac=self.MAC, hk="es-0123456789abcdef")
        self.assertEqual(self.scan((0, "ES_KEY_OK"), []), ["192.168.0.66"])
        self.assertEqual(D.pi_saved()[0]["hk"], "es-0123456789abcdef")

    def test_a_windows_pc_that_refuses_the_key_is_still_the_same_pc(self):
        D.pi_remember("192.168.0.50", user="me", mac=self.MAC, hk="es-0123456789abcdef")
        self.assertEqual(self.scan((255, "me@192.168.0.66: Permission denied (publickey,password)."), []), ["192.168.0.66"])

    def test_a_copied_identity_that_was_not_used_is_removed_again(self):
        D.pi_remember("192.168.0.50", user="pi", mac=self.MAC)             # from an older version: saved by address

        def adopt(ip):
            D.pi_pin("es-aaaaaaaaaaaaaaaa", "ssh-ed25519", KEY_A)
            return "es-aaaaaaaaaaaaaaaa"
        with mock.patch.object(D, "pi_hk_adopt", adopt):
            calls = []
            self.assertEqual(self.scan((255, "Host key verification failed."), calls), ["192.168.0.50"])
            self.assertEqual(calls[0]["hk"], "es-aaaaaaaaaaaaaaaa")
            self.assertEqual(self.known_hosts(), [])                        # scan after scan would pile them up
            self.assertEqual(self.scan((0, "ES_KEY_OK"), []), ["192.168.0.66"])
        self.assertEqual(D.pi_saved()[0]["hk"], "es-aaaaaaaaaaaaaaaa")
        self.assertEqual(self.known_hosts(), ["es-aaaaaaaaaaaaaaaa ssh-ed25519 " + KEY_A])

    def test_no_saved_identity_means_no_following(self):
        D.pi_remember("192.168.0.50", user="pi", mac=self.MAC)             # from an older version, known_hosts is gone
        calls = []
        self.assertEqual(self.scan((0, "ES_KEY_OK"), calls), ["192.168.0.50"])
        self.assertEqual(calls, [])


class NewCard(PiDir):
    """A device that lets every key in and says ES_KEY_OK used to be taken for the new Raspberry Pi."""

    def wait(self, ssh):
        o = {"host": "beammp-pi-abcd", "user": "beammp", "name": "Pi", "proof": "ab" * 16}
        job = {"state": "waiting"}
        D._PI["job"] = job
        paired = []

        def pair(ip, user, password, hk=""):
            paired.append((ip, password, hk))
            return {"ip": ip, "user": user, "hk": hk}

        def sleep(n):
            D._PI["job"] = None                     # one round is enough
        with mock.patch.object(D, "pi_ssh", ssh), mock.patch.object(D, "pi_pair", pair), \
                mock.patch.object(D, "pi_job", lambda *a, **k: None), mock.patch.object(D, "pi_problem", lambda pi: ""), \
                mock.patch.object(D, "pi_scan", lambda: {"found": []}), mock.patch.object(D.time, "sleep", sleep), \
                mock.patch.object(D.socket, "gethostbyname", lambda h: "192.168.0.88"):
            D.pi_card_wait(o, job, lambda line: None)
        return paired

    def test_a_stand_in_is_not_set_up(self):
        seen = []

        def ssh(pi, cmd, password=None, stdin_data=None, timeout=60, on_line=None):
            seen.append(dict(pi))
            D.pi_pin(pi["hk"], "ssh-ed25519", KEY_B)            # what accept-new does
            return 0, "ES_KEY_OK\n" + "0" * 64 + "  -"
        self.assertEqual(self.wait(ssh), [])
        self.assertTrue(seen and seen[0]["hk_new"])
        self.assertEqual(self.known_hosts(), [])                # its identity is not kept

    def test_the_real_card_is(self):
        def ssh(pi, cmd, password=None, stdin_data=None, timeout=60, on_line=None):
            self.assertIn("authorized_keys", cmd)
            nonce = re.search(r"echo ([0-9a-f]{32});", cmd).group(1)
            D.pi_pin(pi["hk"], "ssh-ed25519", KEY_A)
            return 0, hashlib.sha256(("beammp-easyserver-%s\n%s\n" % ("ab" * 16, nonce)).encode()).hexdigest() + "  -"
        paired = self.wait(ssh)
        self.assertEqual([(p[0], p[1]) for p in paired], [("192.168.0.88", None)])
        self.assertEqual(self.known_hosts(), ["%s ssh-ed25519 %s" % (paired[0][2], KEY_A)])

    def test_the_card_gets_its_own_secret(self):
        src = inspect.getsource(D.pi_card_job)
        self.assertIn('o["proof"] = secrets.token_hex(16)', src)
        files, _ = D.pi_card_files("h", "u", "$6$x", "ssh-ed25519 AAAA beammp-easyserver-" + "ab" * 16)
        self.assertIn("beammp-easyserver-" + "ab" * 16, files["user-data"])


class PairApi(PiDir):
    def setUp(self):
        super().setUp()
        self.o = harness.owner()
        self.addCleanup(lambda: D._TL.__dict__.pop("inst", None))

    def test_password_goes_nowhere_before_the_fingerprint_is_confirmed(self):
        paired, body = [], {"action": "install", "ip": "192.168.0.77", "user": "pi", "password": "hunter2-pw"}

        def pair(ip, user, password, hk=""):
            paired.append((ip, password, hk))
            return D.pi_remember(ip, user=user, sudo=True, bits=64, hk=hk)
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)), mock.patch.object(D, "pi_pair", pair), \
                mock.patch.object(D, "pi_job", lambda *a, **k: None):
            st, r, _ = self.o.call("/api/pi", body)
            self.assertEqual(st, 409, r)
            self.assertTrue(r["confirm"])
            self.assertEqual(r["fingerprint"], D.pi_fingerprint(KEY_A))
            self.assertIn(r["fingerprint"], r["error"])
            self.assertEqual(paired, [])
            st, r, _ = self.o.call("/api/pi", body)                  # pressing again without the fingerprint: still no
            self.assertEqual((st, paired), (409, []), r)
            st, r, _ = self.o.call("/api/pi", dict(body, fingerprint=r["fingerprint"]))
            self.assertEqual(st, 200, r)
            hk = paired[0][2]
            self.assertEqual(paired, [("192.168.0.77", "hunter2-pw", hk)])
            self.assertEqual(self.known_hosts(), ["%s ssh-ed25519 %s" % (hk, KEY_A)])
            # typing the password again later (sudo) goes to the saved identity, without asking and without a new one
            st, r, _ = self.o.call("/api/pi", body)
            self.assertEqual((st, paired[1][2]), (200, hk))
            # forgetting it also forgets the identity
            self.assertEqual(self.o.call("/api/pi", {"action": "forget", "ip": "192.168.0.77"})[0], 200)
            self.assertEqual(self.known_hosts(), [])

    def test_a_failed_login_leaves_no_identity_behind_and_does_not_ask_twice(self):
        body = {"action": "install", "ip": "192.168.0.73", "user": "pi", "password": "wrong-pw"}
        tried = []

        def pair(ip, user, password, hk=""):
            tried.append(hk)
            if password == "wrong-pw":
                raise RuntimeError("It said no")
            return D.pi_remember(ip, user=user, sudo=True, bits=64, hk=hk)
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)), mock.patch.object(D, "pi_pair", pair), \
                mock.patch.object(D, "pi_job", lambda *a, **k: None):
            st, r, _ = self.o.call("/api/pi", body)
            self.assertEqual(st, 409)
            self.assertEqual(self.o.call("/api/pi", dict(body, fingerprint=r["fingerprint"]))[0], 502)
            self.assertEqual(self.known_hosts(), [])
            self.assertEqual(D.pi_saved(), [])
            st, r, _ = self.o.call("/api/pi", dict(body, password="right-pw"))      # same computer, minutes later
            self.assertEqual(st, 200, r)
            self.assertEqual(self.known_hosts(), ["%s ssh-ed25519 %s" % (tried[-1], KEY_A)])
        # ...but another identity at that address is a new question
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_B)), mock.patch.object(D, "pi_pair", pair), \
                mock.patch.object(D, "pi_job", lambda *a, **k: None):
            self.o.call("/api/pi", {"action": "forget", "ip": "192.168.0.73"})
            self.assertEqual(self.o.call("/api/pi", dict(body, password="right-pw"))[0], 409)

    def test_fingerprint_sent_back_confirms_at_once(self):
        paired = []
        with mock.patch.object(D, "pi_hostkey", lambda ip: ("ssh-ed25519", KEY_A)), \
                mock.patch.object(D, "pi_pair", lambda ip, user, pw, hk="": paired.append(hk) or D.pi_remember(ip, user=user, sudo=True, bits=64)), \
                mock.patch.object(D, "pi_job", lambda *a, **k: None):
            st, r, _ = self.o.call("/api/pi", {"action": "install", "ip": "192.168.0.71", "user": "pi", "password": "pw-pw-pw",
                                               "fingerprint": D.pi_fingerprint(KEY_A)})
        self.assertEqual(st, 200, r)
        self.assertEqual(len(paired), 1)


class HomeNetworkProbe(unittest.TestCase):
    """Finding: an admin could set the mail server or relay to any address and port in the home network and read
    from the test's answer whether something listens there."""

    @classmethod
    def setUpClass(cls):
        cls.o = harness.owner()
        cls.o.call("/api/users", {"action": "add", "name": "secadmin", "role": "admin", "password": "secadmin-password-1"})
        cls.a = Client(harness.start())
        assert cls.a.login("secadmin-password-1", "secadmin") == 200

    def setUp(self):
        keys = ("smtp_host", "smtp_port", "smtp_security", "smtp_to", "smtp_lan", "relay_host", "relay_enabled", "relay_lan")
        before = {k: D.APP.settings.get(k) for k in keys}
        self.addCleanup(lambda: D.APP.settings.update(before))
        D.APP.settings.update({"smtp_host": "", "smtp_port": 587, "smtp_lan": None, "relay_host": "", "relay_lan": None,
                               "smtp_to": "me@example.com"})
        # (1.23: public_host asks public_addr, and connections go to the address it gave - one stand-in for both)
        p = mock.patch.object(D, "public_addr", lambda h: None if re.match(r"(192\.168\.|127\.|10\.|localhost|rebind)", str(h))
                              else "203.0.113.9")
        p.start()
        self.addCleanup(p.stop)

    def smtp(self):
        made = []
        self.pins = pins = []

        class Smtp:
            _pin = None

            def __init__(self, **kw):
                pass

            def connect(self, host, port):
                made.append((host, port))
                pins.append(self._pin)

            def close(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def send_message(self, msg):
                pass

            def starttls(self, **kw):
                pass
        return made, mock.patch.object(D, "_PinnedSMTP", Smtp)

    def test_admin_cannot_point_the_mail_server_into_the_home_network(self):
        made, p = self.smtp()
        with p:
            for host, port in (("192.168.1.1", 80), ("127.0.0.1", 22), ("localhost", 8080)):
                st, r, _ = self.a.call("/api/settings", {"smtp_host": host, "smtp_port": port, "smtp_security": "none"})
                self.assertEqual(st, 400, r)
                self.assertIn("Only the owner", r["error"])
                self.assertEqual(D.APP.settings.get("smtp_host"), "")
            st, r, _ = self.a.call("/api/settings", {"smtp_host": "smtp.example.com", "smtp_port": 587})
            self.assertEqual(st, 200, r)
            self.assertEqual(D.APP.settings.get("smtp_lan"), "")
            self.assertEqual(self.a.call("/api/notifications/test", {"channel": "email"})[0], 200)
        self.assertEqual(made, [("smtp.example.com", 587)])
        self.assertEqual(self.pins, ["203.0.113.9"], "the connection goes to the address that was checked")

    def test_owner_can_and_only_that_address_and_port_is_used(self):
        made, p = self.smtp()
        with p:
            st, r, _ = self.o.call("/api/settings", {"smtp_host": "192.168.1.9", "smtp_port": 25, "smtp_security": "none"})
            self.assertEqual(st, 200, r)
            self.assertEqual(D.APP.settings.get("smtp_lan"), "192.168.1.9:25")
            self.assertEqual(self.a.call("/api/notifications/test", {"channel": "email"})[0], 200)   # the owner's choice works for all
            self.assertEqual(self.a.call("/api/settings", {"smtp_host": "192.168.1.9", "smtp_port": 25, "email_enabled": False})[0], 200,
                             "saving the page without changing the server is fine")
            st, r, _ = self.a.call("/api/settings", {"smtp_port": 8080})                               # ...but not another port on it
            self.assertEqual(st, 400, r)
            self.assertEqual(D.APP.settings.get("smtp_port"), 25)
        self.assertEqual(made, [("192.168.1.9", 25)])

    def test_a_name_that_is_pointed_inside_later_is_not_connected_to(self):
        made, p = self.smtp()
        D.APP.settings.update({"smtp_host": "rebind.example.com", "smtp_port": 80, "smtp_security": "none", "smtp_lan": ""})
        with p:
            st, r, _ = self.a.call("/api/notifications/test", {"channel": "email"})
            self.assertEqual(st, 400, r)
            with self.assertRaises(ValueError):
                D.APP.notifier.send_email("t", "m")
            D.APP.settings.update({"smtp_lan": "rebind.example.com:81"})        # another port than the owner saved
            with self.assertRaises(ValueError):
                D.APP.notifier.send_email("t", "m")
        self.assertEqual(made, [])

    def test_a_mail_server_saved_before_the_update_keeps_working(self):
        made, p = self.smtp()
        D.APP.settings.update({"smtp_host": "192.168.1.9", "smtp_port": 25, "smtp_security": "none", "smtp_lan": None})
        with p:
            D.APP.notifier.send_email("t", "m")
        self.assertEqual(made, [("192.168.1.9", 25)])

    def test_marker_cannot_be_set_from_outside(self):
        self.assertNotIn("smtp_lan", D.clean_settings({"smtp_lan": "192.168.1.1:80", "smtp_host": "smtp.example.com"}))

    def test_relay(self):
        opened = []
        with mock.patch.object(D, "tcp_open", lambda host, port, timeout=3.0: opened.append((host, port)) or True):
            st, r, _ = self.a.call("/api/settings", {"relay_host": "192.168.1.1"})
            self.assertEqual(st, 403, r)
            self.assertEqual(D.APP.settings.get("relay_host"), "")
            self.assertEqual(self.a.call("/api/settings", {"relay_host": "name.playit.gg"})[0], 200)
            self.assertEqual(self.a.call("/api/relay-check")[0], 200)
            self.assertTrue(opened and all(h == "203.0.113.9" for h, _ in opened), opened)    # the checked address
            del opened[:]
            self.assertEqual(self.o.call("/api/settings", {"relay_host": "192.168.1.1"})[0], 200)   # the owner may
            st, r, _ = self.a.call("/api/relay-check")
            self.assertEqual(st, 403, r)
            self.assertEqual(opened, [])
            self.assertEqual(self.o.call("/api/relay-check")[0], 200)
            self.assertTrue(opened)
            self.assertEqual(self.a.call("/api/settings", {"relay_host": "192.168.1.1", "relay_enabled": False})[0], 200,
                             "saving the page without changing the address is fine")

    def test_setup_checks_do_not_probe_a_relay_name_pointed_inside_later(self):
        # the setup check and the health check connect to the relay too, for whoever opens the page
        self.assertEqual(self.a.call("/api/settings", {"relay_host": "name.playit.gg"})[0], 200)
        self.assertEqual(D.APP.settings.get("relay_lan"), "")
        self.assertTrue(D.relay_reach_ok("name.playit.gg"))
        D.APP.settings.update({"relay_host": "rebind.example.com"})                 # as if its DNS entry changed
        self.assertFalse(D.relay_reach_ok("rebind.example.com"))
        self.assertEqual(self.o.call("/api/settings", {"relay_host": "192.168.1.1"})[0], 200)
        self.assertEqual(D.APP.settings.get("relay_lan"), "192.168.1.1")
        self.assertTrue(D.relay_reach_ok("192.168.1.1"))                            # the owner's own choice
        self.assertFalse(D.relay_reach_ok("192.168.1.2"))
        self.assertEqual(self.o.call("/api/settings", {"relay_host": ""})[0], 200)
        self.assertEqual(D.APP.settings.get("relay_lan"), "")
        self.assertNotIn("relay_lan", D.clean_settings({"relay_lan": "192.168.1.1", "relay_host": "name.playit.gg"}))
        D.APP.settings.update({"relay_lan": None})                                  # saved before this check existed
        self.assertTrue(D.relay_reach_ok("192.168.1.7"))
        # every connection to the relay address goes to the address one of the two checks gave (never a new lookup)
        src = inspect.getsource(D)
        self.assertEqual(re.findall(r"tcp_open\(rhost, .*", src), [])
        self.assertEqual(len(re.findall(r"rip = relay_reach_ok\(rhost\)\n +ok = bool\(rip\) and tcp_open\(rip, ", src)), 2)
        check = inspect.getsource(D.Handler.get_relay_check)
        self.assertIn("ip = public_addr(host)", check)
        self.assertNotIn("tcp_open(host", check)

    def test_network_check_does_not_connect_to_a_relay_it_may_not_test(self):
        opened = []
        D.APP.settings.update({"relay_host": "rebind.example.com", "relay_enabled": True, "relay_lan": ""})
        with mock.patch.object(D, "tcp_open", lambda host, port, timeout=3.0: opened.append(host) or True), \
                mock.patch.object(D, "public_ip", lambda *a, **k: ""), mock.patch.object(D, "lan_ip", lambda: "192.168.1.20"), \
                mock.patch.object(D, "beammp_backend_ok", lambda: True), \
                mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}):
            D.use_server("main")
            try:                                    # (no internet in tests: tests/testguard.py fails a real request)
                D.health_report()
            except Exception:
                pass                                # other parts of the report need a real server; only the connections matter
        self.assertNotIn("rebind.example.com", opened)


class VoteKickReason(unittest.TestCase):
    """Finding: the reason a player types for /votekick reached the Discord alert as it was."""

    def test_no_clickable_link_in_the_alert(self):
        harness.owner()
        inst = D.INSTANCES["main"]
        D.use_server("main")
        self.addCleanup(lambda: D._TL.__dict__.pop("inst", None))
        S = D.APP._monitor_init(inst)
        t = D.now()
        with open(os.path.join(inst.STATS_DIR, "events.log"), "a") as f:
            f.write(json.dumps({"t": t, "ev": "ban", "name": "Victim", "by": "vote kick", "until": t + 600,
                                "reason": "Vote kick (3 votes, started by X): [appeal here](https://evil.example)\x07"}) + "\n")
        self.addCleanup(D.unban_player, "Victim")
        D.APP._monitor_one(inst, S)
        note = next(n for n in D.APP.notifier.items if n["kind"] == "moderation" and "Victim" in n["title"] + n["message"])
        text = note["title"] + "\n" + note["message"]
        self.assertIn("(appeal here)(https://evil.example)", text)
        self.assertNotIn("](", text)
        self.assertNotIn("[", text)
        self.assertNotIn("\x07", text)
        ban = next(b for b in D.read_bans() if b["name"] == "Victim")
        self.assertNotIn("[", ban["reason"])
        act = json.dumps(D.APP.notifier.items[:3]) + json.dumps(self.activity())
        self.assertNotIn("[appeal", act)

    def activity(self):
        try:
            with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
                return f.read()[-4000:]
        except (OSError, AttributeError):
            return ""


def zip_with(files):
    path = os.path.join(tempfile.mkdtemp(), "mod.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


class VehicleReader(unittest.TestCase):
    """Finding: a mod with an info.json of empty lines, or a .jbeam of "nodes":[ that never close, kept the dashboard busy."""

    JBEAM = ('{"car_body": {"nodes": [["id", "posX", "posY", "posZ"], ["a1", 0, 0, 0], ["a2", 1, 0, 0], {"group":"x"}],\n'
             '"beams": [["id1:", "id2:"], ["a1", "a2"], {"beamSpring": 1}, ["a2", "a1"]]},\n'
             '"car_door": {"nodes": [["id", "posX", "posY", "posZ"], ["d1", 0.5, 1, 2]], "beams": [["id1:", "id2:"], ["d1", "a1"]]}}')

    def timed(self, fn, *a):
        t = time.perf_counter()
        out = fn(*a)
        return out, time.perf_counter() - t

    def test_counts_are_unchanged(self):
        self.assertEqual(D._jbeam_counts(self.JBEAM), (3, 3))
        self.assertEqual(D._jbeam_counts('"nodes": [["a", 1], ["b", 2]'), (2, 0))          # cut off: still counted
        self.assertEqual(D._jbeam_counts("nothing here"), (0, 0))

    def test_unclosed_tables_are_read_once(self):
        text = '"nodes":[' * 150000                 # 1.35 MB; used to need about 10^11 steps
        out, took = self.timed(D._jbeam_counts, text)
        self.assertEqual(out, (0, 0))
        self.assertLess(took, 5)
        out, took = self.timed(D._jbeam_counts, '"beams" : [ [' * 100000 + "]" * 5)
        self.assertLess(took, 5)

    def test_info_file_of_empty_lines(self):
        path = zip_with({"vehicles/slowcar/info.json": "\n" * (250 * 1024), "vehicles/slowcar/a.jbeam": self.JBEAM})
        out, took = self.timed(D.mod_vehicles, path)
        self.assertLess(took, 5)
        self.assertEqual([(v["jbm"], v["nodes"], v["beams"]) for v in out], [("slowcar", 3, 3)])

    def test_comment_lines_in_info_are_still_skipped(self):
        info = '  // made by me\n\t// second note\n{\n  "Name": "Fast", "Brand": "Acme", // not a whole line: stays\n  "Type": "Car",\n}\n'
        path = zip_with({"vehicles/fastcar/info.json": info.replace(" // not a whole line: stays", "")})
        self.assertEqual([(v["name"], v["type"]) for v in D.mod_vehicles(path)], [("Acme Fast", "Car")])

    def test_the_comment_pattern_cannot_cross_lines(self):
        src = inspect.getsource(D.mod_vehicles)
        self.assertIn(r'(?m)^[ \t]*//.*$', src)
        self.assertNotIn(r'^\s*//', src)


if __name__ == "__main__":
    unittest.main()
