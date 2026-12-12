"""1.23.0 security test, part "commands on the computer": the Windows and Linux scripts and the root helper.

  - windows/*.bat: a file dropped on a .bat whose name holds "&" (or "^&") must never run as a command.
  - windows/add-mods.ps1: a map name from inside a mod zip goes into ServerConfig.toml only when it is a plain
    map name, and "$" in it is never a regex substitution token.
  - linux/install.sh: every Python that runs as root or as a service account runs with -I (never code from the
    folder the command is typed in) and, where it can, from "/".
  - linux/control.py: each field of each action has an exact rule; the request file is the dashboard's own.

The Windows tests run cmd.exe and Windows PowerShell on throw-away folders. The root helper runs with every
command caught by a fake. The request-file tests need POSIX file calls and run on Linux only.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import ctypes
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WINDOWS = os.path.join(ROOT, "windows")
LINUX = os.path.join(ROOT, "linux")
WIN = sys.platform == "win32"
POSIX = hasattr(os, "O_NOFOLLOW") and hasattr(os, "getuid") and hasattr(os, "fchmod")
with open(os.path.join(LINUX, "install.sh"), encoding="utf-8") as _f:
    SH = _f.read()
with open(os.path.join(WINDOWS, "add-mods.ps1"), encoding="utf-8") as _f:
    ADDMODS = _f.read()


def load_control():
    """linux/control.py under its own name; on Windows with a stand-in "pwd" (no real accounts needed)."""
    fake = None
    if "pwd" not in sys.modules:
        try:
            import pwd  # noqa: F401
        except ImportError:
            fake = types.ModuleType("pwd")
            fake.getpwnam = lambda name: types.SimpleNamespace(pw_uid=998, pw_gid=998)
            sys.modules["pwd"] = fake
    try:
        spec = importlib.util.spec_from_file_location("control_sec123", os.path.join(LINUX, "control.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if fake is not None:
            del sys.modules["pwd"]


C = load_control()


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


def heredoc(tag):
    m = re.search(r"<<-?'?%s'?[^\n]*\n(.*?)\n%s\n" % (tag, tag), SH, re.S)
    assert m, tag
    return m.group(1)


def short_tmp():
    """A new temp folder by its 8.3 name: Explorer puts quotes around a dropped path only when it has a space."""
    d = tempfile.mkdtemp()
    if WIN:
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(d, buf, 1024):
            d = buf.value
    return d


def ps_function(src, name):
    m = re.search(r"(?m)^function %s\b[^\n]*\{" % re.escape(name), src)
    assert m, name
    depth, i = 0, m.end() - 1
    while True:
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():i + 1]
        i += 1


def run_ps(folder, body, *args, env=None):
    path = os.path.join(folder, "t.ps1")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(body)
    e = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    e.update(env or {})
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", path] + list(args),
                          capture_output=True, text=True, timeout=120, env=e)


# ----------------------------------------------------------------------------- windows/*.bat
STUB_ADDMODS = r'''
$n = 0; [void][int]::TryParse($env:ES_ADDMODS_N, [ref]$n)
$l = @("N=$n") + @(for ($i = 1; $i -le $n; $i++) { [Environment]::GetEnvironmentVariable("ES_ADDMODS_$i") }) + @("ARGS=" + ($args -join '|'))
[IO.File]::WriteAllLines((Join-Path $PSScriptRoot 'got.txt'), [string[]]$l, (New-Object Text.UTF8Encoding $false))
'''
STUB_INSTALL = r'''
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'got.txt'), 'ran ' + ($args -join '|'))
'''


@unittest.skipUnless(WIN, "Windows only")
class DroppedOnABatchFile(unittest.TestCase):
    """Explorer starts a .bat that a file is dropped on as: cmd.exe /c ""<the .bat>" <the file>", with quotes
    around the file only when its path has a space. cmd cuts that line at "&" before the .bat starts, and runs
    the rest when the .bat ends; "^&" reaches the .bat as a plain "&"."""

    def setUp(self):
        self.d = short_tmp()
        self.addCleanup(shutil.rmtree, self.d, True)
        if " " in self.d:
            self.skipTest("no 8.3 name for the temp folder")

    def drop(self, bat, args):
        shutil.copy(os.path.join(WINDOWS, bat), self.d)
        ps1 = "add-mods.ps1" if bat == "Add-Mods.bat" else "install.ps1"
        with open(os.path.join(self.d, ps1), "w", encoding="utf-8-sig") as f:
            f.write(STUB_ADDMODS if ps1 == "add-mods.ps1" else STUB_INSTALL)
        e = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH" and not k.upper().startswith("ES_ADDMODS")}
        line = 'cmd.exe /c ""%s" %s"' % (os.path.join(self.d, bat), args)
        return subprocess.run(line, capture_output=True, cwd=self.d, timeout=120, env=e)

    def got(self):
        with open(os.path.join(self.d, "got.txt"), encoding="utf-8") as f:
            return f.read().splitlines()

    def test_the_rest_of_a_name_never_runs_after_any_batch_file(self):
        bats = sorted(n for n in os.listdir(WINDOWS) if n.lower().endswith(".bat"))
        self.assertEqual(len(bats), 5, bats)
        for bat in bats:
            marker = "MK" + bat.split("-")[0].upper()
            self.drop(bat, r"%s\cool&md=%s&.zip" % (self.d, marker))
            self.assertTrue(os.path.exists(os.path.join(self.d, "got.txt")), bat + " did not start its script")
            self.assertFalse(os.path.exists(os.path.join(self.d, marker)), bat + " ran a command from a dropped name")
            os.remove(os.path.join(self.d, "got.txt"))

    def test_an_escaped_and_sign_does_not_run_inside_add_mods(self):
        self.drop("Add-Mods.bat", r"%s\x^&md=MKCARET^&.zip %s\y^&md=MKTWO" % (self.d, self.d))
        self.assertFalse(os.path.exists(os.path.join(self.d, "MKCARET")))
        self.assertFalse(os.path.exists(os.path.join(self.d, "MKTWO")))
        self.assertEqual(self.got()[-1], "ARGS=", "nothing goes over PowerShell's command line")

    def test_names_arrive_whole(self):
        a = self.d + "\\mod pack\\x&y (1)!^%a ő.zip"
        b = self.d + "\\plain.zip"
        self.drop("Add-Mods.bat", '"%s" %s' % (a, b))
        self.assertEqual(self.got(), ["N=2", a, b, "ARGS="])

    def test_nothing_dropped_opens_the_folder(self):
        self.drop("Add-Mods.bat", "")
        self.assertEqual(self.got(), ["N=0", "ARGS="])


# ----------------------------------------------------------------------------- windows/add-mods.ps1
@unittest.skipUnless(WIN, "Windows only")
class AddModsScript(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def out(self):
        with open(os.path.join(self.d, "out.txt"), encoding="utf-8-sig") as f:
            return f.read()

    def test_only_plain_map_names_are_taken_from_a_zip(self):
        z = os.path.join(self.d, "m.zip")
        with zipfile.ZipFile(z, "w") as f:
            for n in ("levels/italy$'/info.json", "levels/x$_/info.json", "levels/two words/info.json",
                      "levels/good_map-2.v1/info.json", "levels/" + "a" * 81 + "/info.json", "levels/b/c/info.json"):
                f.writestr(n, "{}")
        body = ("Add-Type -AssemblyName System.IO.Compression.FileSystem\n" + ps_function(ADDMODS, "Get-ZipMaps") +
                "\n$r = @(Get-ZipMaps $args[0]) -join '|'\n[IO.File]::WriteAllText($args[1], $r)\n")
        r = run_ps(self.d, body, z, os.path.join(self.d, "out.txt"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out(), "good_map-2.v1")

    def test_the_map_line_is_written_as_text(self):
        # where the name is used: even a name that got past the check can't pull in the rest of the file
        lines = [l for l in ADDMODS.splitlines() if l.strip().startswith(("$line = \"Map = ", "$txt = [regex]::Replace("))]
        self.assertEqual(len(lines), 2, lines)
        cfg = os.path.join(self.d, "ServerConfig.toml")
        with open(cfg, "w", encoding="utf-8", newline="\n") as f:
            f.write('[General]\nName = "x"\nMap = "/levels/gridmap_v2/info.json"\nPort = 30814\n')
        body = ("$m = $args[2]\n$txt = [IO.File]::ReadAllText($args[0])\n" + "\n".join(lines) +
                "\n[IO.File]::WriteAllText($args[1], $txt)\n")
        r = run_ps(self.d, body, cfg, os.path.join(self.d, "out.txt"), "it$'a$_ly")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out(), '[General]\nName = "x"\nMap = "/levels/it$\'a$_ly/info.json"\nPort = 30814\n')

    def test_names_from_the_batch_file_are_read_and_put_back_together(self):
        os.mkdir(os.path.join(self.d, "f"))
        whole = os.path.join(self.d, "f", "car,v2;x=y.zip")
        with open(whole, "w") as f:
            f.write("x")
        other = os.path.join(self.d, "f", "other.zip")
        block = ADDMODS[ADDMODS.index("$files = @($args"):ADDMODS.index("if ($files.Count -eq 0)")]
        body = (ps_function(ADDMODS, "Join-EsDroppedParts") + "\n" + block +
                "\n[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'out.txt'), ($files -join '|'), (New-Object Text.UTF8Encoding $false))\n")
        parts = [os.path.join(self.d, "f", "car"), "v2", "x", "y.zip", other, os.path.join(self.d, "gone"), "a.zip"]
        env = {"ES_ADDMODS_N": str(len(parts))}
        env.update({"ES_ADDMODS_%d" % (i + 1): p for i, p in enumerate(parts)})
        r = run_ps(self.d, body, "ignored-when-started-by-the-batch-file", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out().split("|"), [whole, other, os.path.join(self.d, "gone"), "a.zip"])
        # started by the desktop shortcut (no batch file): the names come as arguments, as before
        r = run_ps(self.d, body, whole, other)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out().split("|"), [whole, other])


# ----------------------------------------------------------------------------- linux/install.sh: Python as root
class PythonIsIsolated(unittest.TestCase):
    """"beammp addmod" ran python3 with its script on stdin as root, in the folder the owner typed it in: a
    zipfile.py there was imported as root."""

    def calls(self):
        out = []
        for i, l in enumerate(SH.splitlines(), 1):
            s = l.strip()
            if s.startswith("#") or re.search(r"\b(apt-get|dnf|pacman|zypper)\b", s):
                continue
            if re.search(r"(^|[\s(\"'])python3(\s|$)", s):
                out.append((i, s))
        return out

    def test_every_python_runs_isolated(self):
        calls = self.calls()
        self.assertGreaterEqual(len(calls), 13, calls)
        for i, s in calls:
            self.assertRegex(s, r"python3 -I ", "line %d: %s" % (i, s))

    def test_inline_python_runs_from_the_root_folder(self):
        inline = [(i, s) for i, s in self.calls() if re.search(r"python3 -I (-c |- )", s)]
        self.assertEqual(len(inline), 6, inline)
        for i, s in inline:
            self.assertRegex(s, r"cd / (&&|\|\| exit 0;) ", "line %d" % i)

    def test_the_helper_uses_fixed_program_folders(self):
        helper = heredoc("HELPER_EOF")
        self.assertRegex(helper, r"(?m)^export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin$")
        self.assertLess(helper.index("export PATH="), helper.index('case "${1:-help}" in'))
        self.assertIn("WorkingDirectory=/\nExecStart=/usr/bin/env python3 -I $ES_DIR/control.py\n", SH)

    @unittest.skipUnless(BASH, "needs bash")
    def test_a_planted_module_next_to_the_mod_is_not_loaded(self):
        helper = heredoc("HELPER_EOF")
        a = helper.index('             fa=$(readlink -f -- "$f")')
        b = helper.index("PYEOF\n)", a) + len("PYEOF\n)")
        snippet = helper[a:b]
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        marker = os.path.join(d, "PLANTED")
        with open(os.path.join(d, "zipfile.py"), "w") as f:
            f.write("open(%r, 'w').close()\nraise SystemExit(0)\n" % marker)
        with zipfile.ZipFile(os.path.join(d, "cars.zip"), "w") as z:
            z.writestr("levels/italy/info.json", "{}")
        script = 'python3() { "$PY" "$@"; }\nf="$1"\n' + snippet + '\necho "MAPS=$maps"\n'
        r = subprocess.run([BASH, "-c", script, "x", "cars.zip"], cwd=d, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PY=sys.executable))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(marker), "root's Python imported zipfile.py from the folder the owner is in")
        self.assertIn("MAPS=italy", r.stdout)


class HelperUnit(unittest.TestCase):
    """Every job of the root helper is one start of beammp-control.service. With systemd's own limit (5 starts in
    10 seconds) a few quick jobs put the unit into "failed" and no root job ran any more until a reboot."""

    def test_a_few_quick_jobs_do_not_stop_the_helper(self):
        a = SH.index("cat >/etc/systemd/system/beammp-control.service <<EOF")
        unit = SH[a:SH.index("\nEOF\n", a)]
        head = unit[unit.index("[Unit]"):unit.index("[Service]")]
        burst = int(re.search(r"(?m)^StartLimitBurst=(\d+)$", head).group(1))
        every = int(re.search(r"(?m)^StartLimitIntervalSec=(\d+)$", head).group(1))
        self.assertGreaterEqual(burst / every, 5, "at least five jobs a second")
        self.assertLessEqual(burst, 200, "a request that can't be taken away must not start root's Python for ever")

    def test_the_installer_wakes_a_stopped_helper(self):
        a = SH.index("  write_dash_units\n  systemctl daemon-reload\n")
        b = SH.index("systemctl enable --now beammp-control.path", a)
        self.assertIn("systemctl reset-failed beammp-control.service beammp-control.path", SH[a:b])


# ----------------------------------------------------------------------------- linux/control.py: every field
class HelperFields(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.inputs = []

        def run(cmd, **kw):
            self.ran.append(cmd)
            self.inputs.append(kw.get("input"))
            return mock.Mock(returncode=0, stdout="", stderr="")
        for name, fake in (("run", run),):
            p = mock.patch.object(C, name, side_effect=fake)
            p.start()
            self.addCleanup(p.stop)
        for name in ("open_servers_dir", "_create_server", "_delete_server", "update_server"):
            q = mock.patch.object(C, name, side_effect=AssertionError("touched the real system: " + name))
            q.start()
            self.addCleanup(q.stop)
        w = mock.patch.object(C.shutil, "which", side_effect=lambda n: "/usr/sbin/" + n)
        w.start()
        self.addCleanup(w.stop)

    def refused(self, req):
        r = C.handle(req)
        self.assertFalse(r.get("ok"), req)
        self.assertEqual(self.ran, [], "ran a command for a bad request: %r" % (req,))

    def test_guard_block_takes_plain_addresses_only(self):
        zone = "2606:4700:4700::1111%x }\n}\nadd table inet es_marker_only_a_test\ntable inet es_marker2 {\n  set bad6 { type ipv6_addr; elements = { ::2"
        for bad in ([zone], ["2606:4700:4700::1111%eth0"], ["1.1.1.1", zone], [16843009], [["1.1.1.1"]], ["1.1.1.1 "]):
            self.refused({"action": "guard-block", "ports": [30814], "ips": bad})

    def test_guard_block_still_blocks(self):
        r = C.handle({"action": "guard-block", "ports": [30814], "ips": ["1.1.1.1", "2606:4700:4700::1111", "192.168.1.5"]})
        self.assertTrue(r["ok"], r)
        text = self.inputs[self.ran.index(["nft", "-f", "-"])]
        self.assertEqual(text, "table inet beammp_easyserver_guard {\n"
                               "  set bad4 { type ipv4_addr; elements = { 1.1.1.1 } }\n"
                               "  set bad6 { type ipv6_addr; elements = { 2606:4700:4700::1111 } }\n"
                               "  chain input {\n    type filter hook input priority -20; policy accept;\n"
                               "    ip saddr @bad4 th dport { 30814 } counter drop\n"
                               "    ip6 saddr @bad6 th dport { 30814 } counter drop\n  }\n}\n")

    def test_secret_name_and_value(self):
        for bad in ([], {}, 5, ["NTFY_TOPIC"]):
            self.refused({"action": "set-secret", "name": bad, "value": "x"})
            self.refused({"action": "unset-secret", "name": bad})
        for bad in ("a\x00b", "a\x1bb", "a\x7fb", "a\x0bb"):
            self.refused({"action": "set-secret", "name": "NTFY_TOPIC", "value": bad})
        r = C.handle({"action": "set-secret", "name": "SMTP_PASSWORD", "value": "p\tä ss\"'$(x)"})
        self.assertTrue(r["ok"], r)

    def test_new_server_config_is_text(self):
        for bad in ("[General]\nName = 'a\x00b'\n", "[General]\nName = '\x1b[2J'\n"):
            self.refused({"action": "create-server", "server": "s9", "config": bad})

    def test_wake_on_lan_adapter_must_be_a_real_one(self):
        net = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, net, True)
        for n in ("eth0", "-s"):
            os.mkdir(os.path.join(net, n))
        unit = os.path.join(net, "wol.service")
        with mock.patch.object(C, "SYS_NET", net), mock.patch.object(C, "WOL_UNIT", unit), \
                mock.patch.object(C, "adapters", return_value=[{"name": "eth0", "wol": "on"}]):
            for bad in (".", "..", "-s", "eth1", "eth0/..", 5, None):
                self.refused({"action": "wol-enable", "iface": bad})
            r = C.handle({"action": "wol-enable", "iface": "eth0"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ran[0], ["/usr/sbin/ethtool", "-s", "eth0", "wol", "g"])
        with open(unit) as f:
            self.assertIn("\nExecStart=/usr/sbin/ethtool -s eth0 wol g\n", f.read())


@unittest.skipUnless(POSIX, "needs POSIX file calls (O_NOFOLLOW, hard links, file modes); runs on Linux")
class RequestFiles(unittest.TestCase):
    """How a request reaches the helper: a file of the dashboard's own, one name, mode 0600, at most 64 KB."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.inn, self.out = os.path.join(self.tmp, "in"), os.path.join(self.tmp, "out")
        os.mkdir(self.inn)
        os.chmod(self.inn, 0o700)
        self.handled = []
        me = types.SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        for target, name, value in ((C, "IN", self.inn), (C, "OUT", self.out)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, fake in (("data_dir_ok", lambda uid: True), ("fw_ports", lambda: set()),
                           ("handle", lambda req: self.handled.append(req["id"]) or {"ok": True, "msg": "done"})):
            p = mock.patch.object(C, name, side_effect=fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(C.pwd, "getpwnam", return_value=me)
        p.start()
        self.addCleanup(p.stop)

    def put(self, rid, mode=0o600, body=None, folder=None):
        path = os.path.join(folder or self.inn, rid + ".req")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(body if body is not None else json.dumps({"id": rid, "action": "flood-status"}))
        os.chmod(path, mode)
        return path

    def answer(self, rid):
        try:
            with open(os.path.join(self.out, rid + ".json")) as f:
                return json.load(f)
        except OSError:
            return None

    def test_only_the_dashboards_own_private_files_are_read(self):
        good, shared, linked, big = "a" * 32, "b" * 32, "c" * 32, "d" * 32
        self.put(good)
        self.put(shared, 0o644)
        elsewhere = self.put(linked, folder=self.tmp)
        os.link(elsewhere, os.path.join(self.inn, linked + ".req"))
        self.put(big, body=json.dumps({"id": big, "action": "flood-status", "x": "y" * 70000}))
        C.main()
        self.assertEqual(self.handled, [good])
        self.assertEqual(self.answer(good), {"ok": True, "msg": "done"})
        for rid in (shared, linked, big):
            self.assertIsNone(self.answer(rid), rid)
        self.assertEqual(os.listdir(self.inn), [], "every request is taken away, read or not")

    def test_a_request_answers_only_for_itself(self):
        one, two = "e" * 32, "f" * 32
        self.put(one, body=json.dumps({"id": two, "action": "flood-status"}))    # names another request's id
        self.put(two)
        C.main()
        self.assertEqual(self.handled, [two])
        self.assertEqual(self.answer(one)["ok"], False)
        self.assertEqual(self.answer(two), {"ok": True, "msg": "done"})


if __name__ == "__main__":
    unittest.main()
