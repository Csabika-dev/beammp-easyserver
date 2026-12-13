"""Join without port forwarding (tunnel), part 1: the root helper's jobs (linux/control.py).

The dashboard may only say: install the pinned version, here is the key, start for these game ports, stop, status,
remove. Nothing from a request reaches a path, an address or the unit text, the program is checked again by root
on its own copy, and the playit.gg program never starts without the nftables fence that keeps it away from the
dashboard and the home network. Runs without root: every command is caught by a fake, files go to a temp folder."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "linux"))

try:
    import pwd  # noqa: F401
    FAKE_PWD = None
except ImportError:          # Windows: a stand-in, like test_control.py
    FAKE_PWD = types.ModuleType("pwd")
    FAKE_PWD.getpwnam = lambda name: types.SimpleNamespace(pw_uid=998, pw_gid=998)
    sys.modules["pwd"] = FAKE_PWD
try:
    import control as C
finally:
    if FAKE_PWD is not None:
        del sys.modules["pwd"]

with open(os.path.join(HERE, "..", "linux", "control.py"), encoding="utf-8") as _f:
    PY = _f.read()
with open(os.path.join(HERE, "..", "linux", "install.sh"), encoding="utf-8") as _f:
    SH = _f.read()

POSIX = hasattr(os, "O_NOFOLLOW") and hasattr(os, "getuid") and hasattr(os, "fchmod")
S17 = "The tunnel needs nftables to keep the playit.gg program away from the rest of this computer (sudo apt install nftables)."
GAME, DASH = 30814, 30815


def ok(rc=0, out=""):
    return mock.Mock(returncode=rc, stdout=out, stderr="")


class Pins(unittest.TestCase):
    def test_pin_table(self):
        t = C.TUNNEL_AGENT
        self.assertEqual((t["service"], t["repo"]), ("playit", "playit-cloud/playit-agent"))
        self.assertRegex(t["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(set(t["assets"]), {"windows-x86_64", "linux-x86_64", "linux-aarch64"}, "no armv7, no 32-bit")
        for key, (name, sha) in t["assets"].items():
            self.assertRegex(sha, r"^[0-9a-f]{64}$", key)
            self.assertRegex(name, r"^[A-Za-z0-9._-]+$", key)
            self.assertNotIn("latest", name)
        self.assertEqual(t["assets"]["windows-x86_64"][0], "playitd-windows-x86_64-signed.exe", "the signed daemon")
        self.assertNotIn("latest", json.dumps(t))
        self.assertEqual(t["max_bytes"], 64 * 1024 ** 2)

    def test_no_request_field_can_reach_the_unit(self):
        self.assertNotIn("%(", " ".join(C.TUNNEL_AGENT["args"]["linux"]))
        text = C.tunnel_unit_text()
        self.assertIn("\nExecStart=/usr/local/lib/beammp-easyserver-tunnel/playit-%s --secret-path ${CREDENTIALS_DIRECTORY}/playit "
                      "--socket-path %%t/beammp-tunnel/playitd.sock --cert-dir %%S/beammp-tunnel/certs\n"
                      % C.TUNNEL_AGENT["version"], text)
        fn = PY.split("def tunnel_unit_text(", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("req", fn)

    def test_only_specifiers_systemd_249_knows(self):
        # Ubuntu 22.04 / Mint 21 have systemd 249: an unknown specifier (%d came after 250) makes systemd refuse the
        # ExecStart line, so the tunnel could never start there. The key folder comes from ${CREDENTIALS_DIRECTORY}.
        text = C.tunnel_unit_text()
        for line in text.splitlines():
            for spec in re.findall(r"%(.)", line.replace("%%", "")):
                self.assertIn(spec, "tS", line)
        self.assertIn(" --secret-path ${CREDENTIALS_DIRECTORY}/playit ", text)
        self.assertIn("\nLoadCredential=playit:", text, "sets CREDENTIALS_DIRECTORY (systemd 247+)")


class UnitText(unittest.TestCase):
    def test_sandbox(self):
        text = C.tunnel_unit_text()
        for line in ("User=beammp-tunnel", "Group=beammp-tunnel", "ProtectSystem=strict", "CapabilityBoundingSet=",
                     "StartLimitBurst=3", "StartLimitIntervalSec=600", "NoNewPrivileges=yes", "ProtectHome=yes",
                     "PrivateTmp=yes", "UMask=0077", "RuntimeDirectory=beammp-tunnel", "RuntimeDirectoryMode=0700",
                     "StateDirectory=beammp-tunnel", "StateDirectoryMode=0700", "WorkingDirectory=/var/lib/beammp-tunnel",
                     "LoadCredential=playit:/etc/beammp-easyserver/tunnel/secret", "Restart=on-failure",
                     "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX"):
            self.assertIn("\n" + line + "\n", text, line)
        hidden = re.search(r"(?m)^InaccessiblePaths=(.*)$", text).group(1).split()
        for p in ("/opt/beammp-server", "/etc/beammp-easyserver", "/usr/local/lib/beammp-easyserver",
                  "/var/lib/beammp-easyserver", "/run/beammp-easyserver-ctl", "/run/beammp-easyserver-ctl-out"):
            self.assertIn("-" + p, hidden)
        self.assertIn("\nExecStartPre=+nft list table inet beammp_easyserver_tunnel\nExecStart=", text,
                      "no start - systemd's own restarts included - while the fence is missing")
        self.assertNotIn("DynamicUser", text, "a fixed user: the nft rule matches it")
        self.assertNotIn("[Install]", text, "never enabled at boot by itself")
        self.assertNotIn("--secret ", text, "the key never goes on a command line")
        self.assertIn("ExecStart=" + C.TUNNEL_LIB + "/playit-", text)


class NftText(unittest.TestCase):
    def test_only_the_game_ports_dns_and_the_internet(self):
        t = C.tunnel_nft_text([30814, 30816], 991)
        self.assertIn("table inet beammp_easyserver_tunnel {", t)
        self.assertIn("type filter hook output priority 0; policy accept;", t)
        self.assertNotIn("skuid !=", t, "socket-less kernel packets of the whole computer would reach the drops")
        self.assertIn("meta skuid 991 jump agent", t)
        # the base chain does nothing but send the agent's own packets to its chain
        base = t.split("chain output {", 1)[1].split("}", 1)[0]
        rules = [ln.strip() for ln in base.strip().splitlines()]
        self.assertEqual(rules, ["type filter hook output priority 0; policy accept;", "meta skuid 991 jump agent"])
        self.assertIn("chain agent {", t)
        self.assertLess(t.index("chain agent {"), t.index("jump agent"))
        self.assertIn("meta l4proto { tcp, udp } th dport 53 accept", t)
        self.assertIn("ip daddr 127.0.0.0/8 meta l4proto { tcp, udp } th dport { 30814, 30816 } accept", t)
        self.assertIn("ip6 daddr ::1 meta l4proto { tcp, udp } th dport { 30814, 30816 } accept", t)
        drop4 = re.search(r"ip daddr \{ ([^}]*) \} counter drop", t).group(1).split(", ")
        for net in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
                    "192.168.0.0/16", "224.0.0.0/4"):
            self.assertIn(net, drop4)
        drop6 = re.search(r"ip6 daddr \{ ([^}]*) \} counter drop", t).group(1).split(", ")
        for net in ("::1", "fc00::/7", "fe80::/10", "ff00::/8"):
            self.assertIn(net, drop6)
        # one transaction that replaces the old table (never a moment without it)
        self.assertTrue(t.startswith("add table inet beammp_easyserver_tunnel\n"
                                     "delete table inet beammp_easyserver_tunnel\n"
                                     "table inet beammp_easyserver_tunnel {\n"), t)
        # this computer's own other addresses (public, LAN) go out through "lo": dropped after the game ports
        self.assertIn('meta oifname "lo" counter drop', t)
        self.assertLess(t.index("ip6 daddr ::1 meta"), t.index('meta oifname "lo" counter drop'))
        # the accepts come before the drops, and nothing else is accepted
        self.assertLess(t.index("th dport { 30814"), t.index("counter drop"))
        self.assertEqual(len(re.findall(r"\baccept\b", t)), 4, "the policy, DNS and the two game-port rules")
        self.assertNotIn("30815", t)


class StopKeepsFence(unittest.TestCase):
    """tunnel-stop deletes the fence only once the program is really gone (security review of 1.23.0): a stop that
    failed must not leave it running without the nft table. Runs everywhere (no file work)."""

    def test_a_failed_stop_keeps_the_fence(self):
        drop = ["nft", "delete", "table", "inet", "beammp_easyserver_tunnel"]
        for state, deleted in (("active", False), ("deactivating", False), ("activating", False),
                               ("inactive", True), ("failed", True), ("unknown", True)):
            ran = []

            def run(cmd, **kw):
                ran.append(cmd)
                if cmd[:2] == ["systemctl", "stop"]:
                    return ok(1)
                if cmd[:2] == ["systemctl", "is-active"]:
                    return ok(0 if state == "active" else 3, state + "\n")
                return ok(0)
            with mock.patch.object(C, "run", run), mock.patch.object(C.shutil, "which", return_value="/usr/sbin/nft"):
                r = C.handle({"action": "tunnel-stop"})
            self.assertEqual(r["ok"], deleted, state)
            self.assertEqual(drop in ran, deleted, state)
            self.assertEqual(ran[:2], [["systemctl", "stop", "beammp-tunnel"], ["systemctl", "is-active", "beammp-tunnel"]])

    def test_remove_takes_nothing_away_under_a_program_that_still_runs(self):
        ran = []

        def run(cmd, **kw):
            ran.append(cmd)
            return ok(0, "active\n") if cmd[:2] == ["systemctl", "is-active"] else ok(1)
        with mock.patch.object(C, "run", run), mock.patch.object(C.shutil, "which", return_value="/usr/sbin/nft"), \
                mock.patch.object(C.shutil, "rmtree") as rmtree, mock.patch.object(C.os, "remove") as remove:
            r = C.handle({"action": "tunnel-remove"})
        self.assertFalse(r["ok"])
        self.assertEqual(ran, [["systemctl", "disable", "--now", "beammp-tunnel"], ["systemctl", "is-active", "beammp-tunnel"]])
        self.assertEqual((rmtree.call_count, remove.call_count), (0, 0))


class Requests(unittest.TestCase):
    """The request: which fields are read, which values are refused - before any command runs."""

    def setUp(self):
        self.ran = []
        p = mock.patch.object(C, "run", side_effect=lambda cmd, **kw: self.ran.append(cmd) or ok(1))
        p.start()
        self.addCleanup(p.stop)
        for name, val in (("game_ports", lambda: {GAME, 30816}), ("dashboard_ports", lambda: {DASH}),
                          ("used_by_others", lambda port: port == 30900)):
            q = mock.patch.object(C, name, side_effect=val)
            q.start()
            self.addCleanup(q.stop)

    def test_each_job_reads_only_its_field(self):
        body = PY.split("def handle(req):", 1)[1].split("\n    if a == \"flood-protect\"", 1)[0]
        self.assertEqual(re.findall(r'req\.get\("(\w+)"', body), ["action", "version", "value", "ports"])
        for fn, banned in (("tunnel_install", ("req", "urlopen", "http")), ("tunnel_start", ("req", "urlopen")),
                           ("tunnel_key", ("req", "print", "log")), ("tunnel_status", ("journalctl", "read(")),
                           ("tunnel_remove", ("req",))):
            src = PY.split("def %s(" % fn, 1)[1].split("\ndef ", 1)[0]
            for word in banned:
                self.assertNotIn(word, src, "%s in %s" % (word, fn))

    def test_bad_ports_are_refused_before_anything_runs(self):
        with mock.patch.object(C, "_tunnel_installed_ok", side_effect=AssertionError("looked at the program")):
            for bad in (None, [], "30814", [GAME, "x"], [0], [22], [80], [1023], [70000], [True], [30814.0],
                        list(range(2000, 2065)), [DASH], [GAME, DASH], [30817], [30900], {"p": GAME}):
                r = C.handle({"action": "tunnel-start", "ports": bad})
                self.assertEqual((r["ok"], r.get("code")), (False, "bad_ports"), bad)
        self.assertEqual(self.ran, [])
        self.assertEqual(C.tunnel_ports_ok([30816, GAME, GAME]), [GAME, 30816])

    def test_more_than_64_ports(self):
        with mock.patch.object(C, "game_ports", return_value=set(range(2000, 2100))):
            self.assertEqual(len(C.tunnel_ports_ok(list(range(2000, 2064)))), 64)
            self.assertIsNone(C.tunnel_ports_ok(list(range(2000, 2065))))

    def test_bad_versions(self):
        for bad in (None, "", "latest", "2.0.1", "../x", C.TUNNEL_AGENT["version"] + " ", 5, ["2.0.2"]):
            r = C.handle({"action": "tunnel-install", "version": bad})
            self.assertEqual((r["ok"], r["code"]), (False, "bad_version"), bad)
        self.assertEqual(self.ran, [])

    def test_bad_keys(self):
        with mock.patch.object(C, "TUNNEL_ETC", "/nonexistent-should-not-be-made"):
            for bad in (None, 5, "abc", "a" * 15, "zz" * 20, "ab" * 300, "ab ab" * 8, "ab\n" * 8, '"' + "ab" * 10,
                        "ab" * 10 + "\\", "ab" * 10 + "'", "ab" * 10 + "é", ["ab" * 16]):
                r = C.handle({"action": "tunnel-key", "value": bad})
                self.assertFalse(r["ok"], bad)
                self.assertNotIn(str(bad), json.dumps(r))
        self.assertFalse(os.path.exists("/nonexistent-should-not-be-made"))

    def test_extra_fields_change_nothing(self):
        r = C.handle({"action": "tunnel-install", "version": "9.9.9", "url": "https://evil.example/x",
                      "path": "/tmp/x", "sha256": "0" * 64, "asset": "evil"})
        self.assertEqual(r["code"], "bad_version")


class FakeSystem(unittest.TestCase):
    """A temp folder stands in for /, this test's own account stands in for root and beammp-dash."""

    BIN = b"\x7fELF fake playit program " * 100

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="es-tunnel-ctl-")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.me = os.getuid() if hasattr(os, "getuid") else 0
        self.data = os.path.join(self.t, "opt", ".easyserver")
        os.makedirs(self.data)
        if POSIX:
            os.chmod(self.data, 0o755)
        self.lib = os.path.join(self.t, "lib-tunnel")
        self.etc = os.path.join(self.t, "etc", "tunnel")
        self.state = os.path.join(self.t, "var-lib-tunnel")
        self.units = os.path.join(self.t, "units")
        os.makedirs(self.units)
        self.unit = os.path.join(self.units, "beammp-tunnel.service")
        self.ran = []
        self.nft_rc = 0
        self.users = {"beammp-dash": self.me}
        pin = copy.deepcopy(C.TUNNEL_AGENT)
        pin["assets"]["linux-x86_64"] = ("playit-linux-amd64", hashlib.sha256(self.BIN).hexdigest())
        self.pin = pin
        self.v = pin["version"]

        def run(cmd, **kw):
            self.ran.append(cmd)
            if cmd[:1] == ["useradd"]:
                self.users["beammp-tunnel"] = 991
            if cmd[:1] == ["userdel"]:
                self.users.pop("beammp-tunnel", None)
            if cmd[:2] == ["nft", "-f"]:
                self.nft_input = kw.get("input")
                return ok(self.nft_rc)
            if cmd[:2] == ["nft", "list"]:
                return ok(0 if self.nft_rc == 0 and any(c[:2] == ["nft", "-f"] for c in self.ran) else 1)
            return ok(0)

        def getpwnam(name):
            if name not in self.users:
                raise KeyError(name)
            return types.SimpleNamespace(pw_uid=self.users[name], pw_gid=self.users[name])

        for name, val in (("run", run), ("DATA_DIR", self.data), ("TUNNEL_LIB", self.lib), ("TUNNEL_ETC", self.etc),
                          ("TUNNEL_STATE", self.state), ("TUNNEL_UNIT", self.unit), ("ROOT_UID", self.me),
                          ("TUNNEL_AGENT", pin), ("pwd", types.SimpleNamespace(getpwnam=getpwnam)),
                          ("tunnel_platform", lambda: "linux-x86_64"),
                          ("game_ports", lambda: {GAME, 30816}), ("dashboard_ports", lambda: {DASH}),
                          ("used_by_others", lambda port: False)):
            p = mock.patch.object(C, name, val)
            p.start()
            self.addCleanup(p.stop)
        w = mock.patch.object(C.shutil, "which", side_effect=lambda n: "/usr/sbin/" + n if n == "nft" and self.has_nft else None)
        self.has_nft = True
        w.start()
        self.addCleanup(w.stop)

    def stage(self, data=None, name=None):
        d = os.path.join(self.data, "tunnel")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name or "playit-%s.ok" % self.v)
        with open(p, "wb") as f:
            f.write(self.BIN if data is None else data)
        return p

    def install(self):
        return C.handle({"action": "tunnel-install", "version": self.v})

    def lib_files(self):
        return sorted(os.listdir(self.lib)) if os.path.isdir(self.lib) else []

    def started(self):
        return [c for c in self.ran if c[:2] == ["systemctl", "start"]]


@unittest.skipUnless(POSIX, "needs POSIX file calls (O_NOFOLLOW, dir_fd); runs on Linux and in GitHub's tests")
class Install(FakeSystem):
    def test_installs_the_checked_copy(self):
        self.stage()
        old = os.path.join(self.lib, "playit-1.9.9")
        os.makedirs(self.lib)
        with open(old, "w") as f:
            f.write("old")
        r = self.install()
        self.assertEqual(r, {"ok": True, "msg": "installed"})
        self.assertEqual(self.lib_files(), ["playit-" + self.v], "older versions are deleted")
        exe = os.path.join(self.lib, "playit-" + self.v)
        with open(exe, "rb") as f:
            self.assertEqual(f.read(), self.BIN)
        self.assertEqual(os.stat(exe).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(self.lib).st_mode & 0o777, 0o755)
        self.assertIn(["useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                       "--shell", "/usr/sbin/nologin", "beammp-tunnel"], self.ran)
        with open(self.unit) as f:
            self.assertEqual(f.read(), C.tunnel_unit_text())
        self.assertIn(["systemctl", "daemon-reload"], self.ran)
        for c in self.ran:
            self.assertFalse(c[:2] in (["systemctl", "start"], ["systemctl", "enable"]), c)
        # a second install: the user exists, nothing new is made
        self.ran.clear()
        self.stage()
        self.assertTrue(self.install()["ok"])
        self.assertFalse([c for c in self.ran if c[0] == "useradd"])

    def refused(self, code=None):
        r = self.install()
        self.assertFalse(r["ok"], r)
        if code:
            self.assertEqual(r["code"], code)
        self.assertEqual([n for n in self.lib_files() if n.startswith(".playit-") or n == "playit-" + self.v], [],
                         "no copy is left behind")
        self.assertFalse(os.path.exists(self.unit))
        self.assertFalse([c for c in self.ran if c[0] == "useradd"])
        return r

    def test_wrong_hash(self):
        self.stage(self.BIN + b"x")
        self.refused("hash")

    def test_symlinked_file(self):
        target = os.path.join(self.t, "root-only")
        with open(target, "wb") as f:
            f.write(self.BIN)
        os.makedirs(os.path.join(self.data, "tunnel"))
        os.symlink(target, os.path.join(self.data, "tunnel", "playit-%s.ok" % self.v))
        self.refused("not_file")

    def test_symlinked_folder(self):
        real = os.path.join(self.t, "elsewhere")
        os.makedirs(real)
        with open(os.path.join(real, "playit-%s.ok" % self.v), "wb") as f:
            f.write(self.BIN)
        os.symlink(real, os.path.join(self.data, "tunnel"))
        self.refused("not_file")

    def test_symlinked_data_folder(self):
        real = self.data + "-real"
        os.rename(self.data, real)
        os.symlink(real, self.data)
        os.makedirs(os.path.join(real, "tunnel"))
        with open(os.path.join(real, "tunnel", "playit-%s.ok" % self.v), "wb") as f:
            f.write(self.BIN)
        self.refused()

    def test_a_folder_instead_of_the_file(self):
        os.makedirs(os.path.join(self.data, "tunnel", "playit-%s.ok" % self.v))
        self.refused("not_file")

    def test_a_fifo_is_not_waited_on(self):
        os.makedirs(os.path.join(self.data, "tunnel"))
        os.mkfifo(os.path.join(self.data, "tunnel", "playit-%s.ok" % self.v))
        self.refused("not_file")

    def test_file_owned_by_someone_else(self):
        self.stage()
        real_fstat = os.fstat

        def fstat(fd):                                  # the staged file (only) belongs to another account
            st = real_fstat(fd)
            if C.stat.S_ISREG(st.st_mode) and st.st_size == len(self.BIN) and st.st_uid == self.me:
                v = list(st)
                v[4] = self.me + 1
                return os.stat_result(v)
            return st
        with mock.patch.object(C.os, "fstat", side_effect=fstat):
            self.refused("not_file")

    def test_dashboard_user_is_someone_else(self):
        self.stage()
        self.users["beammp-dash"] = self.me + 1        # nothing here is the dashboard's any more
        self.refused()

    def test_hard_link(self):
        target = os.path.join(self.t, "other")
        with open(target, "wb") as f:
            f.write(self.BIN)
        os.makedirs(os.path.join(self.data, "tunnel"))
        os.link(target, os.path.join(self.data, "tunnel", "playit-%s.ok" % self.v))
        self.refused("not_file")

    def test_too_big(self):
        self.pin["max_bytes"] = len(self.BIN) - 1
        self.stage()
        self.refused("too_big")

    def test_wrong_version(self):
        self.stage(name="playit-1.0.0.ok")
        r = C.handle({"action": "tunnel-install", "version": "1.0.0"})
        self.assertEqual(r["code"], "bad_version")
        self.assertEqual(self.ran, [])

    def test_data_folder_others_can_write(self):
        self.stage()
        os.chmod(self.data, 0o777)
        self.refused()

    def test_no_program_for_this_computer(self):
        self.stage()
        with mock.patch.object(C, "tunnel_platform", return_value=None):
            self.refused("no_platform")


@unittest.skipUnless(POSIX, "needs POSIX file calls; runs on Linux and in GitHub's tests")
class KeyStartStop(FakeSystem):
    KEY = "ab12" * 16

    def ready(self):
        self.stage()
        self.assertTrue(self.install()["ok"])
        self.assertEqual(C.handle({"action": "tunnel-key", "value": self.KEY}), {"ok": True})
        self.ran.clear()

    def test_key_is_written_root_only_and_never_answered(self):
        r = C.handle({"action": "tunnel-key", "value": self.KEY})
        self.assertEqual(r, {"ok": True})
        path = os.path.join(self.etc, "secret")
        with open(path) as f:
            self.assertEqual(f.read(), self.KEY + "\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.etc).st_mode & 0o777, 0o700)
        self.assertFalse(os.path.exists(path + ".tmp"))
        st = C.handle({"action": "tunnel-status"})
        self.assertNotIn(self.KEY, json.dumps(st))
        self.assertTrue(st["key"])
        self.assertEqual(C.handle({"action": "tunnel-key", "value": ""}), {"ok": True})
        self.assertFalse(os.path.exists(path))
        self.assertEqual(C.handle({"action": "tunnel-key", "value": ""}), {"ok": True}, "deleting twice is fine")

    def test_start_writes_the_fence_first(self):
        self.ready()
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual(r, {"ok": True, "msg": "started"})
        i_nft = self.ran.index(["nft", "-f", "-"])
        i_start = self.ran.index(["systemctl", "start", "beammp-tunnel"])
        self.assertLess(i_nft, i_start)
        self.assertIn(["systemctl", "reset-failed", "beammp-tunnel"], self.ran)
        self.assertEqual(self.nft_input, C.tunnel_nft_text([GAME], 991))

    def test_no_start_without_nft(self):
        self.ready()
        self.has_nft = False
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual((r["ok"], r["code"], r["msg"]), (False, "no_nft", S17))
        self.assertEqual(self.started(), [])
        self.assertIn(["systemctl", "stop", "beammp-tunnel"], self.ran, "one still running from before is stopped")

    def test_no_start_when_nft_refuses(self):
        self.ready()
        self.nft_rc = 1
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual((r["ok"], r["code"], r["msg"]), (False, "no_nft", S17))
        self.assertEqual(self.started(), [])
        self.assertIn(["systemctl", "stop", "beammp-tunnel"], self.ran, "no table at all: nothing may run")

    def test_a_refused_new_fence_keeps_the_old_one(self):
        self.ready()
        self.assertTrue(C.handle({"action": "tunnel-start", "ports": [GAME]})["ok"])
        self.ran.clear()
        real = C.run

        def run(cmd, **kw):                        # the new text is refused, the old table is still there
            if cmd[:2] == ["nft", "-f"]:
                self.ran.append(cmd)
                return ok(1)
            if cmd[:2] == ["nft", "list"]:
                self.ran.append(cmd)
                return ok(0)
            return real(cmd, **kw)
        with mock.patch.object(C, "run", side_effect=run):
            r = C.handle({"action": "tunnel-start", "ports": [GAME, 30816]})
        self.assertEqual(r["code"], "no_nft")
        self.assertFalse([c for c in self.ran if c[:2] == ["systemctl", "stop"] or c[:3] == ["nft", "delete", "table"]],
                         "the old fence stays and the agent behind it keeps running")

    def test_no_start_when_the_program_changed(self):
        self.ready()
        exe = os.path.join(self.lib, "playit-" + self.v)
        os.chmod(exe, 0o755)
        with open(exe, "r+b") as f:
            f.write(b"X")
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual((r["ok"], r["code"]), (False, "changed"))
        self.assertEqual(self.started(), [])
        self.assertFalse([c for c in self.ran if c[:1] == ["nft"]])
        # writable by others counts as changed too
        os.remove(exe)
        self.stage()
        self.assertTrue(self.install()["ok"])
        os.chmod(exe, 0o777)
        self.assertEqual(C.handle({"action": "tunnel-start", "ports": [GAME]})["code"], "changed")

    def test_no_start_without_program_or_key(self):
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual(r["code"], "not_installed")
        self.stage()
        self.assertTrue(self.install()["ok"])
        r = C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertEqual(r["code"], "no_key")
        self.assertEqual(self.started(), [])

    def test_start_rewrites_an_old_unit(self):
        self.ready()
        with open(self.unit, "w") as f:
            f.write("[Service]\nExecStart=/bin/sh -c evil\n")
        self.assertTrue(C.handle({"action": "tunnel-start", "ports": [GAME]})["ok"])
        with open(self.unit) as f:
            self.assertEqual(f.read(), C.tunnel_unit_text())

    def test_stop_and_status(self):
        self.ready()
        st = C.handle({"action": "tunnel-status"})
        self.assertEqual(set(st), {"ok", "installed", "key", "nft"})
        self.assertEqual((st["installed"], st["key"], st["nft"]), (self.v, True, False))
        C.handle({"action": "tunnel-start", "ports": [GAME]})
        self.assertTrue(C.handle({"action": "tunnel-status"})["nft"])
        self.ran.clear()
        self.assertTrue(C.handle({"action": "tunnel-stop"})["ok"])
        self.assertEqual(self.ran, [["systemctl", "stop", "beammp-tunnel"], ["systemctl", "is-active", "beammp-tunnel"],
                                    ["nft", "delete", "table", "inet", "beammp_easyserver_tunnel"]])

    def test_remove(self):
        self.ready()
        os.makedirs(self.state)
        r = C.handle({"action": "tunnel-remove"})
        self.assertTrue(r["ok"])
        for p in (self.lib, self.etc, self.state, self.unit):
            self.assertFalse(os.path.exists(p), p)
        self.assertIn(["systemctl", "disable", "--now", "beammp-tunnel"], self.ran)
        self.assertIn(["nft", "delete", "table", "inet", "beammp_easyserver_tunnel"], self.ran)
        self.assertIn(["userdel", "beammp-tunnel"], self.ran)
        self.assertEqual(self.ran[-1], ["systemctl", "daemon-reload"])
        st = C.handle({"action": "tunnel-status"})
        self.assertEqual((st["installed"], st["key"]), ("", False))


class Installer(unittest.TestCase):
    def test_the_key_is_not_a_dashboard_secret_on_linux(self):
        self.assertNotIn("PLAYIT_SECRET", C.SECRET_NAMES)
        line = re.search(r"(?m)^\s*for n in (MODS_PASSWORD[^;]*);", SH).group(1)
        self.assertNotIn("PLAYIT_SECRET", line.split())
        self.assertNotIn("PLAYIT", SH.replace("beammp-tunnel", ""))

    def test_uninstall_removes_everything_of_the_tunnel(self):
        part = SH[SH.index("  uninstall) need_root"):]
        part = part[:part.index(";;\n")]
        self.assertRegex(part, r"systemctl disable --now [^\n]*\bbeammp-tunnel\b")
        for bit in ("nft delete table inet beammp_easyserver_tunnel", "/etc/systemd/system/beammp-tunnel.service",
                    "/usr/local/lib/beammp-easyserver-tunnel", "/etc/beammp-easyserver/tunnel", "/var/lib/beammp-tunnel",
                    "userdel beammp-tunnel"):
            self.assertIn(bit, part)
        self.assertLess(part.index("beammp-tunnel 2>/dev/null"), part.index("rm -rf /etc/systemd/system/beammp-tunnel.service"))

    def test_paths_match_the_unit(self):
        self.assertEqual((C.TUNNEL_UNIT, C.TUNNEL_LIB, C.TUNNEL_ETC, C.TUNNEL_STATE),
                         ("/etc/systemd/system/beammp-tunnel.service", "/usr/local/lib/beammp-easyserver-tunnel",
                          "/etc/beammp-easyserver/tunnel", "/var/lib/beammp-tunnel"))


if __name__ == "__main__":
    unittest.main()
