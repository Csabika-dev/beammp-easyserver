"""The Linux root side: the helper (linux/control.py) must refuse bad requests before it runs any command
as root, and "install.sh --self-update" must renew EasyServer's own files and nothing else.
Runs without root: every command that would be run is caught by a fake."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import json
import os
import re
import shutil
import subprocess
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
except ImportError:          # Windows has no accounts like that: a stand-in, none of these tests needs a real one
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


class RootHelper(unittest.TestCase):
    def setUp(self):
        self.ran = []
        p = mock.patch.object(C, "run", side_effect=lambda cmd, **kw: self.ran.append(cmd) or mock.Mock(returncode=1, stdout="", stderr=""))
        p.start()
        self.addCleanup(p.stop)
        for name in ("open_servers_dir", "_create_server", "_delete_server", "update_server"):
            q = mock.patch.object(C, name, side_effect=AssertionError("touched the real system: " + name))
            q.start()
            self.addCleanup(q.stop)

    def refused(self, req):
        r = C.handle(req)
        self.assertFalse(r.get("ok"), req)
        self.assertEqual(self.ran, [], "ran a command for a bad request: %r" % (req,))
        self.ran.clear()

    def test_unknown_action(self):
        self.refused({"action": "rm -rf /"})
        self.refused({"action": None})

    def test_server_ids(self):
        for bad in ("../etc", "main", "A", "x" * 13, "a/b", "", None, 5, "s1;reboot"):
            self.refused({"action": "create-server", "server": bad, "config": "[General]\nName='x'\n"})
            self.refused({"action": "delete-server", "server": bad})

    def test_server_config_checked(self):
        for bad in (None, "", "x", "no section here" * 3, "[General]" + "x" * 70000, 5):
            self.refused({"action": "create-server", "server": "s9", "config": bad})

    def test_secret_names(self):
        for bad in ("PATH", "LD_PRELOAD", "BEAMMP_AUTH_KEY_../x", "", None):
            self.refused({"action": "set-secret", "name": bad, "value": "x"})
        for bad in ("a\nb", "a\rb", "x" * 3000, 5):
            self.refused({"action": "set-secret", "name": "NTFY_TOPIC", "value": bad})

    def test_ports(self):
        for bad in (0, 22, 80, 70000, "30814; reboot", None, "x"):
            self.refused({"action": "firewall-remote", "state": "on", "port": bad})
            self.refused({"action": "firewall-game", "old": None, "new": bad})
        with mock.patch.object(C.shutil, "which", return_value="/usr/sbin/nft"):
            for bad in ([], [22], ["x"], list(range(2000, 2100)), None):
                r = C.flood_protect("on", bad or [])
                self.assertFalse(r.get("ok"), bad)
            self.ran.clear()

    def test_limits(self):
        with mock.patch.object(C.os.path, "isdir", return_value=True):
            for bad in ((-1, 0, 0), (0, -5, 0), (0, 0, -1), ("x", 0, 0), (1e9, 0, 0)):
                self.refused({"action": "set-limits", "server": "main", "cpu_cores": bad[0], "ram_mb": bad[1], "upload_kbps": bad[2]})

    def test_wake(self):
        for bad in ("eth0; reboot", "../../x", "", None, "a" * 20):
            self.refused({"action": "wol-enable", "iface": bad})
        with mock.patch.object(C.shutil, "which", return_value="/usr/sbin/rtcwake"):
            for bad in ("x", 1, 10 ** 12):
                self.refused({"action": "rtc-wake", "at": bad})


# ----------------------------------------------------------------------------- "self-update" in the root helper
UPDATER = C.SELFUPDATE          # as shipped (the tests point it at a temp file)
T0 = 1800000000.0


class SelfUpdate(unittest.TestCase):
    """The dashboard may name a version and nothing else. The helper starts the root updater, at most
    once an hour, and never takes an address or a file name from the request."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ran = []
        self.active = "inactive"
        self.start_rc = 0
        self.now = T0
        env = os.path.join(self.tmp, "install.env")
        with open(env, "w") as f:
            f.write("ASSET=BeamMP-Server.ubuntu.22.04.x86_64\nEASY_VERSION=1.17.0\nSELF_UPDATE=1\n")
        self.updater = os.path.join(self.tmp, "selfupdate.py")
        with open(self.updater, "w") as f:
            f.write("# the updater\n")
        self.state = os.path.join(self.tmp, "selfupdate", "state.json")

        def run(cmd, **kw):
            self.ran.append(cmd)
            if cmd[:2] == ["systemctl", "is-active"]:
                return mock.Mock(returncode=0 if self.active == "active" else 3, stdout=self.active + "\n", stderr="")
            return mock.Mock(returncode=self.start_rc, stdout="", stderr="Failed to start transient service unit" if self.start_rc else "")
        for name, val in (("run", run), ("INSTALL_ENV", env), ("SELFUPDATE", self.updater), ("SELFUPDATE_STATE", self.state),
                          ("time", mock.Mock(time=lambda: self.now))):
            p = mock.patch.object(C, name, val)
            p.start()
            self.addCleanup(p.stop)

    def argv(self, version="1.18.0"):
        return ["systemd-run", "--no-block", "--collect", "--unit=beammp-selfupdate",
                "-p", "TimeoutStartSec=20min", "-p", "RuntimeMaxSec=20min",
                "/usr/bin/python3", "-I", self.updater, "linux-root", "--version", version]

    def ask(self, version="1.18.0", **more):
        return C.handle(dict({"action": "self-update", "version": version}, **more))

    def started(self):
        return [c for c in self.ran if c[0] == "systemd-run"]

    def test_starts_the_updater_with_exactly_this_command(self):
        self.assertEqual(UPDATER, "/usr/local/lib/beammp-easyserver/selfupdate.py")
        self.assertEqual(self.ask(), {"ok": True, "msg": "started"})
        self.assertEqual(self.ran, [["systemctl", "is-active", "beammp-selfupdate"], self.argv()])
        with open(self.state) as f:
            self.assertEqual(json.load(f), {"last": int(T0), "tried": {"1.18.0": int(T0)}})
        if os.name != "nt":
            self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(self.state)).st_mode & 0o777, 0o700)

    def test_the_updater_and_its_paths_are_the_ones_selfupdate_py_uses(self):
        sys.path.insert(0, os.path.join(HERE, "..", "dashboard"))
        import selfupdate as S
        self.assertEqual(UPDATER, S.LINUX_PATHS["es"] + "/selfupdate.py")
        self.assertEqual(os.path.dirname(re.search(r'(?m)^SELFUPDATE_STATE = "([^"]+)"', PY).group(1)), S.LINUX_PATHS["state"])
        self.assertEqual(re.search(r'(?m)^INSTALL_ENV = "([^"]+)"', PY).group(1), S.LINUX_PATHS["etc"] + "/install.env")
        # the same command line selfupdate.py understands
        with mock.patch.object(S, "linux_root", return_value={"result": "ok"}) as lr:
            self.assertEqual(S.main(self.argv("1.18.0")[-3:]), 0)
        lr.assert_called_once_with("1.18.0")

    def test_only_a_plain_version_is_accepted(self):
        for bad in (None, 5, 1.18, "", "1.18", "1.18.0.1", "v1.18.0", "1.18.0-rc1", "1.18.0 ", " 1.18.0", "1.18.0\n",
                    "1.18.0; reboot", "../1.18.0", "1.1800.0", "1.18.x", "\u0661.\u0661\u0668.\u0660", "--help",
                    ["1.18.0"], {"v": "1.18.0"}, True):
            r = self.ask(bad)
            self.assertEqual((r["ok"], r["code"]), (False, "bad_version"), bad)
        self.assertEqual(self.ran, [], "ran a command for a bad version")
        self.assertFalse(os.path.exists(self.state))

    def test_nothing_else_in_the_request_is_used(self):
        r = self.ask(url="https://evil.example/x.zip", path="/tmp/x.py", file="/tmp/install.sh", tag="v9.9.9",
                     asset="evil.zip", unit="sshd", args=["--version", "9.9.9"], python="/tmp/python3", sha256="0" * 64)
        self.assertTrue(r["ok"])
        self.assertEqual(self.started(), [self.argv()])
        body = PY.split('if a == "self-update":', 1)[1].split("\n    if a ==", 1)[0]
        self.assertEqual(re.findall(r'req\.get\("(\w+)"', body), ["version", "retry"])
        fn = PY.split("def start_self_update(", 1)[1].split("\ndef ", 1)[0]
        for word in ("req", "urlopen", "http"):
            self.assertNotIn(word, fn)

    def test_not_newer_is_refused(self):
        for v in ("1.17.0", "1.16.9", "1.9.9", "0.0.1", "1.2.30"):      # (compared as numbers, not as text)
            r = self.ask(v)
            self.assertEqual((r["ok"], r["code"]), (False, "not_newer"), v)
        self.assertEqual(self.ran, [])
        self.assertFalse(os.path.exists(self.state))
        self.assertTrue(self.ask("1.17.1")["ok"])

    def test_unknown_installed_version_is_refused(self):
        for text in ("ASSET=x\n", "EASY_VERSION=\n", "EASY_VERSION=1.17\n", "EASY_VERSION=1.17.0-beta\n", ""):
            with open(C.INSTALL_ENV, "w") as f:
                f.write(text)
            r = self.ask()
            self.assertEqual((r["ok"], r["code"]), (False, "not_installed"), text)
        os.remove(C.INSTALL_ENV)
        self.assertEqual(self.ask()["code"], "not_installed")
        self.assertEqual(self.ran, [])

    def test_without_the_root_updater_nothing_starts(self):
        os.remove(self.updater)
        r = self.ask()
        self.assertEqual((r["ok"], r["code"]), (False, "old_installer"))
        self.assertEqual(self.ran, [])
        self.assertFalse(os.path.exists(self.state))

    def test_busy_while_an_update_runs(self):
        for state in ("active", "activating", "deactivating"):
            self.active = state
            r = self.ask()
            self.assertEqual((r["ok"], r["code"]), (False, "busy"), state)
        self.assertEqual(self.started(), [])
        self.assertFalse(os.path.exists(self.state), "a refused start must not count as a try")
        self.active = "failed"
        self.assertTrue(self.ask()["ok"])

    def test_one_start_an_hour(self):
        self.assertTrue(self.ask()["ok"])
        for later, version, retry in ((1, "1.18.0", False), (60, "1.18.1", False), (3599, "1.19.0", True), (3599, "1.18.0", True)):
            self.now = T0 + later
            r = self.ask(version, retry=retry)
            self.assertEqual((r["ok"], r["code"]), (False, "too_soon"), (later, version))
            self.assertEqual(r["wait"], 3600 - later)
        self.assertEqual(len(self.started()), 1)
        self.now = T0 + 3600
        self.assertTrue(self.ask("1.18.1")["ok"], "another version, an hour later")
        self.assertEqual(self.started(), [self.argv(), self.argv("1.18.1")])

    def test_a_version_that_was_tried_waits_a_day_unless_the_owner_asks(self):
        self.assertTrue(self.ask()["ok"])
        self.now += 2 * 3600
        r = self.ask()
        self.assertEqual((r["ok"], r["code"], r["wait"]), (False, "tried", 22 * 3600))
        for not_true in ("true", 1, "yes", [1], None):
            self.assertEqual(self.ask(retry=not_true)["code"], "tried", not_true)
        self.assertEqual(len(self.started()), 1)
        self.assertTrue(self.ask(retry=True)["ok"])
        self.assertEqual(self.started(), [self.argv(), self.argv()])
        self.now += 86400                      # a day after the second try
        self.assertTrue(self.ask()["ok"])
        self.assertEqual(len(self.started()), 3)

    def test_the_start_is_written_down_first(self):
        # the note can't be written (something else sits where its folder should be): no start
        with open(os.path.join(self.tmp, "selfupdate"), "w") as f:
            f.write("not a folder")
        r = self.ask()
        self.assertEqual((r["ok"], r["code"]), (False, "error"))
        self.assertEqual(self.started(), [])
        os.remove(os.path.join(self.tmp, "selfupdate"))
        # systemd says no: the dashboard hears it, and it still counts as this hour's start
        self.start_rc = 1
        r = self.ask()
        self.assertEqual((r["ok"], r["code"]), (False, "error"))
        self.assertIn("transient", r["msg"])
        self.start_rc = 0
        self.assertEqual(self.ask()["code"], "too_soon")

    def test_a_broken_note_does_not_block_or_crash(self):
        os.makedirs(os.path.dirname(self.state))
        for text in ("", "{", "[]", '"x"', '{"last": "soon", "tried": [1, 2]}', '{"last": null, "tried": {"1.18.0": "x"}}'):
            with open(self.state, "w") as f:
                f.write(text)
            self.assertTrue(self.ask()["ok"], text)
        # a clock that was set back does not lock updates out for ever
        with open(self.state, "w") as f:
            json.dump({"last": self.now + 10 * 86400, "tried": {"1.18.0": self.now + 10 * 86400}}, f)
        self.assertTrue(self.ask()["ok"])


# ----------------------------------------------------------------------------- install.sh --self-update
def find_bash():
    """A real bash (Linux, or Git Bash on Windows - not the WSL launcher in System32)."""
    if os.name != "nt":
        return shutil.which("bash")
    cands = [os.path.join(os.environ.get(v, ""), "Git", "bin", "bash.exe") for v in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    git = shutil.which("git")
    if git:
        cands.append(os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe"))
    w = shutil.which("bash")
    if w and "system32" not in w.lower():
        cands.insert(0, w)
    return next((c for c in cands if c and os.path.isfile(c)), None)


BASH = find_bash()
LANGS = ("cs", "de", "es", "fr", "hu", "it", "pl", "pt-br", "ru", "tr")
STEPS = ("write_launchers", "write_server_unit", "write_apply_units", "install_es_files", "lock_es_files", "write_dash_units")
# Sourced by the installer's bash before anything else: whatever would touch the system only writes down that it was called.
STUBS = r'''
log() { printf '%s\n' "$*" >> "$ES_TEST_LOG"; }
systemctl() { log "systemctl $*"; }
chown() { :; }
id() { [[ -z "${NO_USERS:-}" ]]; }
stat() { echo "${FAKE_STAT:-0 0 755}"; }       # every file and folder: root's, 755
setpriv() { while [[ "$1" != -- ]]; do shift; done; shift; "$@"; }
for _c in curl wget useradd usermod userdel ufw firewall-cmd apt-get dnf pacman zypper openssl pkill crontab ln ldconfig; do
  eval "$_c() { log \"$_c \$*\"; return 1; }"
done
'''


def body_of(name):
    a = SH.index("\n%s() {" % name)
    return SH[a:SH.index("\n}\n", a)]


class InstallerMode(unittest.TestCase):
    """install.sh --self-update, read as text."""

    def test_the_updater_can_tell_that_this_installer_knows_the_mode(self):
        sys.path.insert(0, os.path.join(HERE, "..", "dashboard"))
        import selfupdate as S
        self.assertEqual(sum(1 for line in SH.splitlines() if line.strip() == S.SELFUPDATE_MARK), 1)
        self.assertIn('--self-update) MODE="selfupdate"; OPT_UNATTENDED=1; shift;;', SH)
        # what the root updater backs up, runs and reads is where the installer puts it
        for name, key in (("ES_DIR", "es"), ("SECRETS_KEY_DIR", "etc"), ("INSTALL_DIR", "install"), ("DASH_USER", "dash_user")):
            self.assertRegex(SH, r'(?m)^%s="%s"' % (name, re.escape(S.LINUX_PATHS[key])))
        self.assertIn("cat >/etc/systemd/system/%s.service <<EOF" % S.LINUX_PATHS["unit"], SH)
        self.assertIn('"$es/selfupdate.py"', body_of("lock_es_files"))

    def test_it_does_only_the_narrow_list(self):
        fn = body_of("self_update")
        steps = [l.strip() for l in fn[fn.index('echo "BeamMP EasyServer: updating itself'):].splitlines()[1:]]
        self.assertEqual(steps, list(STEPS[:5]) + ["write_dash_units", "systemctl daemon-reload", 'write_install_env "$asset"',
                                                   "systemctl try-restart beammp-dashboard",
                                                   'echo "BeamMP EasyServer: files of $EASY_VERSION are in place"'])
        # it runs, and ends, before anything of the normal install can
        tail = SH[SH.index("# ---- uninstall / update shortcuts"):]
        self.assertLess(tail.index('if [[ "$MODE" == "selfupdate" ]]; then\n  self_update\n  exit 0\nfi'), tail.index("# ---- main install"))
        # what those steps are made of: no questions, users, server download, keys, firewall, nothing switched on or off
        for name in STEPS + ("write_install_env", "put_script"):
            body = re.sub(r"<<'?(\w+)'?\n.*?\n\1\n", "\n", body_of(name), flags=re.S)       # text written into files is not run here
            for bad in ("ask", "ask_yn", "ask_secret", "useradd", "usermod", "ufw", "firewall-cmd", "systemctl", "curl", "download_server",
                        "secret_set", "master.key", "$DATA_DIR", "$HELPER", "apt-get", "quiesce_users", "configure", "prep_machine"):
                self.assertNotRegex(body, r"(?<![\w-])%s(?![\w-])" % re.escape(bad), "%s in %s" % (bad, name))

    def test_a_self_update_never_downloads(self):
        for fn, line in (("fetch_file", '[[ "$MODE" != selfupdate ]] || die '), ("fetch_optional", '[[ "$MODE" != selfupdate ]] || return 0')):
            body = body_of(fn)
            self.assertIn(line, body)
            self.assertLess(body.index(line), body.index("curl"))
        self.assertIn('[[ "$MODE" != selfupdate ]] || exit 3', SH[SH.index("# ---- become root"):SH.index("exec sudo bash")])

    def test_install_env_says_that_the_updater_is_there(self):
        self.assertIn("printf 'ASSET=%s\\nEASY_VERSION=%s\\nSELF_UPDATE=1\\n' \"$1\" \"$EASY_VERSION\" >\"$f.new\"", body_of("write_install_env"))
        self.assertIn('write_install_env "$ASSET"', body_of("install_service"))
        self.assertNotRegex(SH, r'>\s*"\$SECRETS_KEY_DIR/install\.env"', "written in one place only")

    def test_all_languages(self):
        have = sorted(f[:-5] for f in os.listdir(os.path.join(HERE, "..", "dashboard", "lang")) if f.endswith(".json"))
        m = re.search(r'\n    for f in ([a-z -]+); do\n      fetch_optional "dashboard/lang/\$f\.json"', body_of("install_es_files"))
        self.assertTrue(m)
        self.assertEqual(sorted(m.group(1).split()), have)
        self.assertEqual(have, sorted(LANGS))

    def test_mod_check_has_a_time_limit(self):
        hits = [l for l in SH.splitlines() if "modscan.py" in l and "--sweep" in l]
        self.assertEqual(len(hits), 2)
        self.assertIn('"${AS_DASH[@]}" timeout -k 10 3600 python3 -I "$ES/dashboard/modscan.py" --sweep', hits[0])
        self.assertIn("--init-groups -- timeout -k 10 3600 \\\n    python3 -I /usr/local/lib/beammp-easyserver/dashboard/modscan.py --sweep", SH)


class MacInstaller(unittest.TestCase):
    """mac/install.sh: the two things the Linux installer was already cured of."""

    def setUp(self):
        with open(os.path.join(HERE, "..", "mac", "install.sh"), encoding="utf-8") as f:
            self.sh = f.read()

    def test_installer_is_not_saved_under_a_fixed_name_in_tmp(self):
        self.assertNotIn("/tmp/", self.sh.replace("never under a fixed name in\n# /tmp,", ""))
        inner = re.search(r'(?m)^INNER="(.*)"$', self.sh).group(1)
        self.assertIn("d=\\$(mktemp -d); trap 'rm -rf \\\"\\$d\\\"' EXIT;", inner)
        self.assertIn("-o \\\"\\$d/install.sh\\\"; sudo env ", inner)
        self.assertTrue(inner.endswith("bash \\\"\\$d/install.sh\\\"$q"))

    def test_root_does_not_read_the_game_servers_config(self):
        fn = self.sh[self.sh.index("game_port() {"):]
        fn = fn[:fn.index("\n}\n")]
        self.assertNotIn("sudo cat", self.sh)
        self.assertIn('-- sudo setpriv --reuid=beammp --regid=beammp --init-groups -- \\\n'
                      "        timeout 10 head -c 262144 /opt/beammp-server/ServerConfig.toml 2>/dev/null </dev/null", fn)
        self.assertIn('echo "${p:-30814}"', fn)

    def test_root_does_not_write_into_the_dashboards_folder(self):
        lines = [l for i, l in enumerate(self.sh.splitlines()) if ".easyserver/" in l]
        self.assertEqual(len(lines), 2)
        self.assertNotRegex(self.sh, r"sudo (tee|cat)\b[^\n]*\.easyserver")
        self.assertIn('| limactl shell --workdir / "$VM" -- sudo setpriv --reuid=beammp-dash --regid=beammp-dash --init-groups -- \\\n'
                      "      tee /opt/beammp-server/.easyserver/host.json >/dev/null 2>&1\n", self.sh)

    @unittest.skipUnless(BASH, "needs bash")
    def test_scripts_parse_and_the_inner_command_is_what_it_should_be(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        r = subprocess.run([BASH, "-n", os.path.join(HERE, "..", "mac", "install.sh").replace("\\", "/")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        agent = re.search(r"<<'AGENT'\n(.*?)\nAGENT\n", self.sh, re.S).group(1)
        p = os.path.join(d, "agent.sh")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(agent + "\n")
        r = subprocess.run([BASH, "-n", p.replace("\\", "/")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        # the command the VM gets, run here with curl and sudo replaced: the file lies in a fresh private folder
        # and the folder is gone afterwards, also when the installer fails
        line = re.search(r'(?m)^INNER=.*$', self.sh).group(0)
        for rc in (0, 7):
            script = ("REPO_RAW=https://example.invalid/x; PORTS=auto; IP=192.168.1.5; q=' --port 30814'\n" + line + "\n"
                      'curl() { echo "echo ran \\$0 \\$*; exit %d" > "${@: -1}"; }\n'
                      'sudo() { shift 4; "$@"; }\nexport -f curl sudo\n'
                      'out=$(bash -c "$INNER") && rc=0 || rc=$?\necho "$out"; echo "rc=$rc"\n'
                      'f=${out#ran }; f=${f%%%% *}; [ -e "$(dirname "$f")" ] && echo left || echo gone\n' % rc)
            r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
            out = r.stdout.strip().splitlines()
            self.assertEqual(len(out), 3, r.stdout + r.stderr)
            self.assertRegex(out[0], r"^ran \S+/tmp\.\w+/install\.sh --port 30814$")
            self.assertEqual(out[1:], ["rc=%d" % rc, "gone"])


@unittest.skipUnless(BASH, "needs bash")
class InstallerRun(unittest.TestCase):
    """install.sh --self-update, run for real against a throw-away folder: its paths are pointed there, the
    "are you root" question is taken out, and the commands that would touch the system are the stubs above."""

    def setUp(self):
        self.t = tempfile.mkdtemp().replace("\\", "/")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.rel, self.es, self.etc, self.opt, self.units = (self.t + "/" + x for x in ("rel", "es", "etc", "opt", "units"))
        sh = SH
        for old, new in (('ES_DIR="/usr/local/lib/beammp-easyserver"', 'ES_DIR="%s"' % self.es),
                         ('SECRETS_KEY_DIR="/etc/beammp-easyserver"', 'SECRETS_KEY_DIR="%s"' % self.etc),
                         ('INSTALL_DIR="/opt/beammp-server"', 'INSTALL_DIR="%s"' % self.opt),
                         ("if [[ $EUID -ne 0 ]]; then", "if false; then")):
            self.assertEqual(sh.count(old), 1, old)
            sh = sh.replace(old, new)
        sh = sh.replace("/etc/systemd/system/", self.units + "/")
        # the release, unpacked the way the ZIP is: install.sh and control.py next to dashboard/
        self.put(self.rel + "/install.sh", sh)
        self.put(self.rel + "/control.py", "# new helper\n")
        for f in ("dashboard.py", "webui.html", "modscan.py", "tlsgen.py", "upnp.py", "guard.py", "selfupdate.py", "whatsnew.json", "modpacks.json", "styles.json", "maps.json"):
            self.put(self.rel + "/dashboard/" + f, "new " + f + "\n")
        for lang in LANGS:
            self.put(self.rel + "/dashboard/lang/%s.json" % lang, "{}\n")
        self.put(self.rel + "/dashboard/lang/README.md", "not a language\n")
        self.put(self.rel + "/dashboard/lang/x;y.json", "{}\n")
        self.put(self.rel + "/dashboard/EasyServerStats/main.lua", "-- new plugin\n")
        # what is installed now
        self.put(self.etc + "/install.env", "ASSET=BeamMP-Server.debian.12.arm64\nEASY_VERSION=1.0.0\n")
        self.put(self.es + "/launch.sh", "#!/usr/bin/env bash\necho old\n")
        os.chmod(self.es + "/launch.sh", 0o700)
        self.put(self.es + "/dashboard/dashboard.py", "old\n")
        self.put(self.es + "/dashboard/lang/de.json", "old\n")
        self.put(self.opt + "/Resources/Server/EasyServerStats/main.lua", "-- old plugin\n")
        self.put(self.opt + "/servers/s1/ServerConfig.toml", "x\n")
        self.put(self.opt + "/.easyserver/dashboard.json", '{"keep": 1}\n')
        self.put(self.opt + "/ServerConfig.toml", "keep\n")
        os.makedirs(self.units)
        self.put(self.t + "/stubs.sh", STUBS)
        self.log = self.t + "/log.txt"

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def run_it(self, piped=False, **env):
        e = {k: v for k, v in os.environ.items() if k not in ("SUDO_UID", "PKEXEC_UID", "EASY_HOST")}
        e.update(BASH_ENV=self.t + "/stubs.sh", ES_TEST_LOG=self.log, **env)
        if piped:
            with open(self.rel + "/install.sh", encoding="utf-8") as f:
                r = subprocess.run([BASH, "-s", "--", "--self-update"], stdin=f, capture_output=True, text=True, timeout=300, env=e, cwd=self.rel)
        else:
            r = subprocess.run([BASH, self.rel + "/install.sh", "--self-update"], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=300, env=e)
        return r, (self.read(self.log).splitlines() if os.path.exists(self.log) else [])

    def tree(self):
        out = {}
        for top in (self.es, self.etc, self.opt, self.units):
            for root, _dirs, files in os.walk(top):
                for f in files:
                    p = os.path.join(root, f)
                    with open(p, "rb") as fh:
                        out[os.path.relpath(p, self.t).replace(os.sep, "/")] = fh.read()
        return out

    def test_renews_easyservers_own_files_and_nothing_else(self):
        r, calls = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # all that is asked of the system: read the unit files again, restart the dashboard if it runs
        self.assertEqual(calls, ["systemctl daemon-reload", "systemctl try-restart beammp-dashboard"])
        es = self.es
        for f in ("dashboard.py", "webui.html", "modscan.py", "tlsgen.py", "upnp.py", "guard.py", "selfupdate.py", "whatsnew.json", "modpacks.json", "styles.json", "maps.json"):
            self.assertEqual(self.read(es + "/dashboard/" + f), "new " + f + "\n")
        self.assertEqual(self.read(es + "/control.py"), "# new helper\n")
        self.assertEqual(self.read(es + "/selfupdate.py"), "new selfupdate.py\n", "root's own copy of the updater")
        self.assertEqual(sorted(os.listdir(es + "/dashboard/lang")), sorted(lang + ".json" for lang in LANGS))
        self.assertEqual(self.read(es + "/dashboard/lang/de.json"), "{}\n")
        self.assertIn("\nexport PYTHONNOUSERSITE=1\n", self.read(es + "/launch.sh"))
        for f in ("secrets.sh", "apply.sh"):
            self.assertTrue(self.read(es + "/" + f).startswith("#!/usr/bin/env bash\n"), f)
        self.assertEqual(sorted(os.listdir(es)), ["apply.sh", "control.py", "dashboard", "launch.sh", "secrets.sh", "selfupdate.py"])
        self.assertEqual(sorted(os.listdir(self.units)), [
            "beammp-control.path", "beammp-control.service", "beammp-dashboard.service", "beammp-mods-apply.path",
            "beammp-mods-apply.service", "beammp-mods-apply@.path", "beammp-mods-apply@.service", "beammp-server.service",
            "beammp-server@.service"])
        self.assertIn("\nExecStart=%s/launch.sh dashboard\n" % es, self.read(self.units + "/beammp-dashboard.service"))
        version = re.search(r'(?m)^EASY_VERSION="([0-9.]+)"$', SH).group(1)
        self.assertEqual(self.read(self.etc + "/install.env"), "ASSET=BeamMP-Server.debian.12.arm64\nEASY_VERSION=%s\nSELF_UPDATE=1\n" % version)
        self.assertEqual(os.listdir(self.etc), ["install.env"], "no key, no settings file made")
        # the plugin, for the main server and for the extra one
        self.assertEqual(self.read(self.opt + "/Resources/Server/EasyServerStats/main.lua"), "-- new plugin\n")
        self.assertEqual(self.read(self.opt + "/servers/s1/Resources/Server/EasyServerStats/main.lua"), "-- new plugin\n")
        # the server's and the dashboard's own things are as they were
        self.assertEqual(os.listdir(self.opt + "/.easyserver"), ["dashboard.json"])
        self.assertEqual(self.read(self.opt + "/.easyserver/dashboard.json"), '{"keep": 1}\n')
        self.assertEqual(self.read(self.opt + "/ServerConfig.toml"), "keep\n")
        self.assertEqual(sorted(os.listdir(self.opt)), [".easyserver", "Resources", "ServerConfig.toml", "servers"])
        if os.name != "nt":
            def mode(p):
                return os.stat(p).st_mode & 0o777
            self.assertEqual([mode(es + "/" + f) for f in ("selfupdate.py", "control.py", "launch.sh", "secrets.sh", "apply.sh")],
                             [0o700, 0o700, 0o700, 0o700, 0o755])
            self.assertEqual([mode(es + "/dashboard/" + f) for f in ("selfupdate.py", "dashboard.py", "lang", "lang/de.json")],
                             [0o644, 0o644, 0o755, 0o644])
            self.assertEqual(mode(self.etc + "/install.env"), 0o644)

    def refused(self, got, before):
        r, calls = got
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(self.tree(), before, "a refused self-update must change nothing")

    def test_refuses_a_release_that_is_not_complete(self):
        for gone in ("control.py", "dashboard/selfupdate.py", "dashboard/webui.html", "dashboard/EasyServerStats/main.lua", "dashboard/dashboard.py"):
            keep = self.read(self.rel + "/" + gone)
            os.remove(self.rel + "/" + gone)
            self.refused(self.run_it(), self.tree())
            self.put(self.rel + "/" + gone, keep)

    def test_refuses_when_easyserver_is_not_installed(self):
        for gone in (self.etc + "/install.env", self.es + "/launch.sh", self.es + "/dashboard/dashboard.py"):
            keep = self.read(gone)
            os.remove(gone)
            self.refused(self.run_it(), self.tree())
            self.put(gone, keep)
            os.chmod(gone, 0o700)
        self.refused(self.run_it(NO_USERS="1"), self.tree())
        self.put(self.etc + "/install.env", "ASSET=$(reboot)\nEASY_VERSION=1.0.0\n")
        self.refused(self.run_it(), self.tree())

    def test_refuses_when_it_is_not_run_from_a_file(self):
        # piped into bash (curl ... | bash -s -- --self-update): no release folder to take the files from
        self.refused(self.run_it(piped=True), self.tree())

    def test_refuses_a_folder_that_somebody_else_could_change(self):
        before = self.tree()
        self.refused(self.run_it(FAKE_STAT="0 0 777"), before)
        self.refused(self.run_it(FAKE_STAT="54321 54321 755"), before)     # not root's, and not the account that started it
        self.refused(self.run_it(FAKE_STAT="0 50 775"), before)            # a shared group may write
        # the account that ran sudo counts for a normal install - never here: the updater is root, in root's own folder
        self.refused(self.run_it(FAKE_STAT="54321 54321 755", SUDO_UID="54321"), before)
        self.refused(self.run_it(FAKE_STAT="54321 54321 755", PKEXEC_UID="54321"), before)

    def test_the_game_server_user_cannot_stop_the_update(self):
        # the plugin folder is that user's. Here it has put a file where the folder should be.
        shutil.rmtree(self.opt + "/Resources/Server/EasyServerStats")
        self.put(self.opt + "/Resources/Server/EasyServerStats", "in the way\n")
        r, calls = self.run_it()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Couldn't update the player statistics plugin", r.stdout)
        self.assertEqual(calls, ["systemctl daemon-reload", "systemctl try-restart beammp-dashboard"])
        self.assertEqual(self.read(self.es + "/dashboard/dashboard.py"), "new dashboard.py\n")
        self.assertEqual(self.read(self.es + "/selfupdate.py"), "new selfupdate.py\n")
        self.assertIn("SELF_UPDATE=1", self.read(self.etc + "/install.env"))
        self.assertEqual(self.read(self.opt + "/Resources/Server/EasyServerStats"), "in the way\n")
        self.assertEqual(self.read(self.opt + "/servers/s1/Resources/Server/EasyServerStats/main.lua"), "-- new plugin\n")
        # a normal install still stops there (it has just made that folder the server user's own)
        self.assertIn('[[ "$MODE" == selfupdate ]] || { rm -f "$luatmp"; die "Could not install the player statistics plugin."; }',
                      body_of("install_es_files"))


# ----------------------------------------------------------------------------- 1.24.0 owner password hashing
class OwnerPasswordSwap(unittest.TestCase):
    """set-secret with expect_sha256 (the dashboard's one-time move of a plain owner password to a hash): written only
    while the store still holds the value the dashboard read, then read back. MODS_PASSWORD only."""
    OLD = "made-up-plain-pw-1"
    NEW = "pbkdf2-sha256$600000$" + "ab" * 16 + "$" + "cd" * 32      # a made-up hash

    def setUp(self):
        import hashlib
        self.sha = lambda v: hashlib.sha256(v.encode("utf-8")).hexdigest()
        self.store = {"MODS_PASSWORD": self.OLD}
        self.ran = []
        self.lie = None             # what "get" answers after a "set" (a store that doesn't keep what it was given)

        def run(cmd, **kw):
            self.assertEqual(cmd[0], C.LIB + "/secrets.sh")
            op, name = cmd[1], cmd[2]
            self.ran.append((op, name))
            if op == "get":
                v = self.lie if (self.lie is not None and ("set", name) in self.ran) else self.store.get(name, "")
                return mock.Mock(returncode=0, stdout=v, stderr="")
            if op == "set":
                self.store[name] = kw["input"][:-1]
            elif op == "unset":
                self.store.pop(name, None)
            return mock.Mock(returncode=0, stdout="", stderr="")
        p = mock.patch.object(C, "run", side_effect=run)
        p.start()
        self.addCleanup(p.stop)

    def req(self, **kw):
        return C.handle(dict({"action": "set-secret", "name": "MODS_PASSWORD", "value": self.NEW}, **kw))

    def test_bad_expect_is_refused_before_anything_runs(self):
        good = self.sha(self.OLD)
        for kw in ({"name": "NTFY_TOPIC"}, {"name": "BEAMMP_AUTH_KEY"}, {"value": ""}, {"expect_sha256": good.upper()},
                   {"expect_sha256": good[:-1]}, {"expect_sha256": good + "0"}, {"expect_sha256": ""},
                   {"expect_sha256": 5}, {"expect_sha256": [good]}, {"expect_sha256": " " + good[1:]}):
            r = self.req(**dict({"expect_sha256": good}, **kw))
            self.assertEqual(r, {"ok": False, "msg": "invalid value"}, kw)
            self.assertEqual(self.ran, [], kw)
        self.assertEqual(self.store, {"MODS_PASSWORD": self.OLD})

    def test_changed_meanwhile_writes_nothing(self):
        for stored in ("a-new-pw-from-reset", "", self.OLD + " "):
            self.store["MODS_PASSWORD"] = stored
            self.ran.clear()
            self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": False, "msg": "changed"})
            self.assertEqual(self.ran, [("get", "MODS_PASSWORD")], "no set")
            self.assertEqual(self.store["MODS_PASSWORD"], stored)

    def test_a_get_that_fails_counts_as_changed(self):
        with mock.patch.object(C, "run", side_effect=lambda cmd, **kw: self.ran.append(cmd[1]) or mock.Mock(returncode=1, stdout="", stderr="")):
            self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": False, "msg": "changed"})
        self.assertEqual(self.ran, ["get"])
        with mock.patch.object(C, "run", side_effect=lambda cmd, **kw: mock.Mock(returncode=0, stdout=None, stderr="")):
            self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": False, "msg": "changed"})

    def test_match_writes_and_reads_back(self):
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("get", "MODS_PASSWORD"), ("set", "MODS_PASSWORD"), ("get", "MODS_PASSWORD")])
        self.assertEqual(self.store["MODS_PASSWORD"], self.NEW)

    def test_already_holds_this_value_is_saved(self):
        # 1.24.0 final pass: an earlier try was written but answered too late; the dashboard sends the same hash again
        self.store["MODS_PASSWORD"] = self.NEW
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("get", "MODS_PASSWORD")], "nothing written again")
        self.ran.clear()
        self.store["MODS_PASSWORD"] = self.NEW + "x"
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": False, "msg": "changed"})

    def test_non_ascii_plain_value(self):
        self.store["MODS_PASSWORD"] = old = "jelszó-ÁRVÍZTŰRŐ-🚗"
        self.assertEqual(self.req(expect_sha256=self.sha(old)), {"ok": True, "msg": "saved"})

    def test_read_back_differs(self):
        for lie in ("", self.NEW[:-1], self.NEW + "\n", "something-else"):
            self.store["MODS_PASSWORD"] = self.OLD
            self.ran.clear()
            self.lie = lie
            r = self.req(expect_sha256=self.sha(self.OLD))
            self.assertEqual(r, {"ok": False, "msg": "saved, but reading it back gave something else"}, repr(lie))
            self.assertNotIn(self.NEW, str(r))

    def test_owner_password_is_read_back_without_expect_too(self):
        self.assertEqual(self.req(), {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("set", "MODS_PASSWORD"), ("get", "MODS_PASSWORD")])
        self.ran.clear()
        self.lie = "x"
        self.assertFalse(self.req()["ok"])

    def test_other_names_as_before(self):
        self.assertEqual(C.handle({"action": "set-secret", "name": "NTFY_TOPIC", "value": "made-up-topic"}),
                         {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("set", "NTFY_TOPIC")], "no extra get")
        self.ran.clear()
        self.assertEqual(C.handle({"action": "unset-secret", "name": "MODS_PASSWORD"}), {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("unset", "MODS_PASSWORD")])
        self.ran.clear()
        # an unset can't carry a compare-and-swap (the dispatcher never passes it)
        self.assertEqual(C.handle({"action": "unset-secret", "name": "MODS_PASSWORD", "expect_sha256": self.sha("")}),
                         {"ok": True, "msg": "saved"})
        self.assertEqual(self.ran, [("unset", "MODS_PASSWORD")])



# ----------------------------------------------------------------------------- 1.24.0 owner password hashing: texts
def _beammp_block(label):
    """One branch of the "beammp" command's case (e.g. "dashboard" or "mods"): from its label to the next label."""
    m = re.search(r"^  " + re.escape(label) + r"\)[^\n]*\n(?:(?!  [a-z][a-z|-]*\) )[^\n]*\n)*", SH, re.M)
    assert m, label
    return m.group(0)


def _pi_password_regex():
    """The pattern the dashboard's Machines card reads an installer's new password with (pi_job's add)."""
    with open(os.path.join(HERE, "..", "dashboard", "dashboard.py"), encoding="utf-8") as f:
        src = f.read()
    m = re.search(r'def add\(line\):\s*m = re\.match\(r"([^"]+)", line\)', src)
    assert m, "pi_job's Password: pattern moved"
    return re.compile(m.group(1))


class OwnerPasswordTexts(unittest.TestCase):
    """The password is stored as a salted hash from 1.24 on: the command line can't print it any more, and the
    installer shows it only when it made it in this very run."""

    def test_dashboard_and_mods_commands_never_read_the_password(self):
        for label in ("dashboard", "mods"):
            block = _beammp_block(label)
            self.assertLess(len(block.splitlines()), 30, label)
            self.assertNotIn("get MODS_PASSWORD", block, label)
            self.assertNotIn("Password:  $(", block, label)
        self.assertIn('echo "Forgot the password? Run: sudo beammp reset-login"', _beammp_block("dashboard"))
        self.assertIn('echo "Installed mods:"', _beammp_block("mods"))
        self.assertIn("(log in with your dashboard password)", _beammp_block("mods"))
        self.assertIn("  beammp mods       list mods + how to add them\n", SH)
        self.assertIn("  beammp dashboard  dashboard address\n", SH)
        self.assertNotIn("dashboard address and password", SH)
        self.assertNotIn("(see it again: beammp dashboard)", SH)

    def test_password_is_read_and_printed_only_when_made_in_this_run(self):
        lines = SH.split("\n")
        # every use of the password variable sits inside a NEW_PW condition
        uses = [i for i, l in enumerate(lines) if re.search(r"\$\{?MODS_PASS\b", l)]
        self.assertEqual(len(uses), 1, [lines[i] for i in uses])
        i = uses[0]
        self.assertTrue(lines[i].lstrip().startswith("Password:  ${C_BOLD}${MODS_PASS}"), lines[i])
        self.assertIn("(write it down - it can't be shown again)", lines[i])
        self.assertEqual(lines[i - 2], 'if [[ "${NEW_PW:-0}" == 1 ]]; then')
        got = [l for l in lines if re.search(r'MODS_PASS=\$\(.*get MODS_PASSWORD', l)]
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].strip().startswith("if [[ $NEW_PW == 1 ]]; then MODS_PASS=$("), got[0])
        self.assertIn('  NEW_PW=0; MODS_PASS=""\n', SH)
        # NEW_PW=1 only right after the installer made the password
        sets = [i for i, l in enumerate(lines) if l.strip() == "NEW_PW=1"]
        self.assertEqual(len(sets), 1)
        self.assertIn("secret_set MODS_PASSWORD \"$(cd / && python3 -I -c 'import secrets,string", lines[sets[0] - 1])
        # no other output line starts with "Password:" (the Machines card would take its next word as the password)
        out = [l for l in lines if re.match(r'\s*(echo\s+"?)?Password:', l)]
        self.assertEqual(out, [lines[i]])

    @unittest.skipUnless(BASH, "needs bash")
    def test_summary_as_printed_and_what_the_machines_card_reads(self):
        m = re.search(r'^if \[\[ "\$MODPAGE_ON" == 1 \]\]; then\n.*?^fi\n(?=cat <<EOF\n\n\$\{C_BOLD\}  Adding mods)', SH, re.S | re.M)
        self.assertTrue(m, "summary block moved")
        rx = _pi_password_regex()
        for new_pw, pw in (("1", "made-up-pw9"), ("0", ""), ("", "")):
            script = ('set -euo pipefail\nC_BOLD=""; C_RESET=""; MODPAGE_ON=1; LAN_IP=192.0.2.7; MODS_PORT=30815\n'
                      + ('NEW_PW=%s\n' % new_pw if new_pw else "") + 'MODS_PASS="%s"\n' % pw + m.group(0))
            r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            found = [rx.match(l).group(1) for l in r.stdout.splitlines() if rx.match(l)]
            self.assertIn("http://192.0.2.7:30815", r.stdout)
            if new_pw == "1":
                self.assertEqual(found, ["made-up-pw9"])
                self.assertIn("(write it down - it can't be shown again)", r.stdout)
                self.assertNotIn("you already have", r.stdout)
            else:
                self.assertEqual(found, [], r.stdout)
                self.assertIn("    Log in with the dashboard password you already have. Forgot it? Run: sudo beammp reset-login\n",
                              r.stdout)
        # the new command-line sentences never look like a password line to the Machines card
        for line in ("Forgot the password? Run: sudo beammp reset-login",
                     "  Dashboard: http://192.0.2.7:30815   (log in with your dashboard password)",
                     "    Log in with the dashboard password you already have. Forgot it? Run: sudo beammp reset-login"):
            self.assertIsNone(rx.match(line), line)

    @unittest.skipUnless(BASH, "needs bash")
    def test_mac_gets_the_command_that_works_there(self):
        # 1.24.0 final pass: a Mac has no beammp command; the reset runs inside its VM through limactl
        m = re.search(r'^if \[\[ "\$MODPAGE_ON" == 1 \]\]; then\n.*?^fi\n(?=cat <<EOF\n\n\$\{C_BOLD\}  Adding mods)', SH, re.S | re.M)
        self.assertTrue(m, "summary block moved")
        for host, want in (("mac", "Forgot it? Run: limactl shell easyserver -- sudo beammp reset-login (in Terminal on the Mac)\n"),
                           ("", "Forgot it? Run: sudo beammp reset-login\n")):
            script = ('set -euo pipefail\nC_BOLD=""; C_RESET=""; MODPAGE_ON=1; LAN_IP=192.0.2.7; MODS_PORT=30815\n'
                      'NEW_PW=0\nMODS_PASS=""\n' + ('EASY_HOST=%s\n' % host if host else "") + m.group(0))
            r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(want, r.stdout)
        with open(os.path.join(HERE, "..", "mac", "install.sh"), encoding="utf-8") as f:
            mac = f.read()
        self.assertNotIn("The password was shown above", mac)
        self.assertIn("Forgot the password? Run: ${B}limactl shell $VM -- sudo beammp reset-login${N}", mac)
        self.assertIn('\nVM="easyserver"\n', mac, "the VM name the Linux installer names")

    @unittest.skipUnless(BASH, "needs bash")
    def test_installer_parses(self):
        r = subprocess.run([BASH, "-n", os.path.join(HERE, "..", "linux", "install.sh").replace("\\", "/")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
