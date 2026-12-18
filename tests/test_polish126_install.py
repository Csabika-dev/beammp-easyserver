"""1.26.0 polish, package 1 "First install and the website": the installers, the README and the website text.

F-1  the Windows .bat started from inside the zip says "Unzip the folder first" and waits
F-4  no "Press Enter to close" halfway through the Mac install; the Linux part prints only a short note there
F-8  no "Friends over the internet connect to" address at the end of any installer
F-9  Windows: no AuthKey -> the server is not started, and the user is told where to add it
F-10 Windows: the rarely changed boxes sit under "More options"; the AuthKey can be shown
F-2, F-3, F-14, F-15, F-18, F-19  the README and the website say what the installers really do
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
WIN = os.name == "nt"
SITE_LANGS = ("en", "de", "es", "hu", "pl")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8-sig") as f:
        return f.read()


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


class InstallBatInsideTheZip(unittest.TestCase):
    """F-1: Windows copies only the .bat out of a zip, so install.ps1 is missing next to it."""

    def setUp(self):
        self.bat = _read("windows", "Install-BeamMP-Server.bat")

    def test_checks_for_install_ps1_before_starting_powershell(self):
        lines = [l.strip() for l in self.bat.splitlines()]
        check = lines.index('if exist "%~dp0install.ps1" goto run')
        run = lines.index(":run")
        ps = next(i for i, l in enumerate(lines) if l.startswith("powershell.exe"))
        self.assertLess(check, run)
        self.assertLess(run, ps)
        between = lines[check:run]
        self.assertIn("echo   Unzip the folder first.", between)
        self.assertIn("pause", between)
        self.assertIn("exit 1", between)
        # no ">" or "&" or "|" in the message: cmd would treat them as commands
        for l in between:
            if l.startswith("echo"):
                self.assertNotRegex(l, r"[<>&|]", l)

    def test_crlf_line_endings(self):
        with open(os.path.join(ROOT, "windows", "Install-BeamMP-Server.bat"), "rb") as f:
            raw = f.read()
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))

    @unittest.skipUnless(WIN, "Windows only")
    def test_alone_in_a_folder_it_explains_and_waits(self):
        d = tempfile.mkdtemp(prefix="es126bat")
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy(os.path.join(ROOT, "windows", "Install-BeamMP-Server.bat"), d)   # a copy, with no install.ps1 next to it
        r = subprocess.run('cmd.exe /c ""%s""' % os.path.join(d, "Install-BeamMP-Server.bat"), input=b"x\r\n",
                           capture_output=True, cwd=d, timeout=60)
        out = r.stdout.decode("utf-8", "replace")
        self.assertIn("Unzip the folder first.", out)
        self.assertIn("Extract All", out)
        self.assertNotIn("Starting BeamMP EasyServer setup", out)
        self.assertEqual(r.returncode, 1)


def _summary_tail():
    """linux/install.sh from the 1.26.0 summary to its end (runs on its own with a few stand-ins)."""
    sh = _read("linux", "install.sh")
    i = sh.index("# 1.26.0 (F-4): on a Mac this runs inside the VM")
    return sh[i:]


class LinuxSummary(unittest.TestCase):
    """F-4 and F-8 in linux/install.sh."""

    def test_no_pause_on_a_mac(self):
        sh = _read("linux", "install.sh")
        m = re.search(r"^pause_if_terminal\(\) \{\n(.*?)^\}", sh, re.S | re.M)
        self.assertTrue(m)
        self.assertIn('"${EASY_HOST:-}" != mac', m.group(1))
        self.assertTrue(sh.rstrip().endswith("pause_if_terminal"), "the normal Linux install still waits at its end")

    def test_no_public_address_line(self):
        for f in (("linux", "install.sh"), ("mac", "install.sh"), ("windows", "install.ps1")):
            src = _read(*f)
            self.assertNotIn("Friends over the internet connect to", src, f)
            self.assertIn("Copy invite", src, f)
        self.assertNotIn("PUB_IP", _read("linux", "install.sh"))

    @unittest.skipUnless(BASH, "needs bash")
    def test_summary_as_printed(self):
        stand_ins = ('set -euo pipefail\nC_BOLD=""; C_RESET=""; C_GREEN=""\n'
                     'pause_if_terminal() { echo "PAUSED-HERE"; }\n'
                     'ip() { echo "default via 192.0.2.1"; }\n'
                     'PORT=30814; MODS_PORT=30815; MODPAGE_ON=1; PORTS_CHOICE=auto; NEW_PW=1; MODS_PASS="made-up-pw9"\n')
        for host in ("mac", ""):
            script = stand_ins + ("EASY_HOST=mac; LAN_IP=192.0.2.50\n" if host else "LAN_IP=192.0.2.7\n") + _summary_tail()
            r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = r.stdout
            self.assertIn("made-up-pw9", out, "the first password is shown on both")
            self.assertNotIn("over the internet", out)
            if host:
                self.assertIn("The server is set up inside the VM.", out)
                self.assertIn("http://192.0.2.50:30815", out)
                for gone in ("PAUSED-HERE", "All done!", "Adding mods", "beammp status", "Port forwarding"):
                    self.assertNotIn(gone, out)
            else:
                self.assertIn("All done!", out)
                self.assertIn("Friends from outside your home: open the dashboard and press Copy invite.", out)
                self.assertIn("Adding mods", out)
                self.assertTrue(out.rstrip().endswith("PAUSED-HERE"), out[-200:])

    @unittest.skipUnless(BASH, "needs bash")
    def test_installers_parse(self):
        for f in (("linux", "install.sh"), ("mac", "install.sh")):
            r = subprocess.run([BASH, "-n"], input=_read(*f), capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, (f, r.stderr))


class WindowsInstaller(unittest.TestCase):
    """F-9 and F-10 in windows/install.ps1."""

    def setUp(self):
        self.ps = _read("windows", "install.ps1")

    def test_no_authkey_no_start(self):
        self.assertIn("$hasAuthKey = [bool](Read-EsSecretsRaw $cfg.Dir).ContainsKey('BEAMMP_AUTH_KEY')", self.ps)
        self.assertIn("if ($cfg.StartNow -and $hasAuthKey) {", self.ps)
        self.assertIn("Your server needs an AuthKey before it can start, so it was not started.", self.ps)
        self.assertNotIn("run this installer again to add it before playing online", self.ps)
        # Install with an empty key asks once
        self.assertIn("$form.add_FormClosing({", self.ps)
        self.assertIn("You didn't add an AuthKey. The server can't start without one.", self.ps)
        # review: a key saved before counts only in the folder this install goes to (More options can change it)
        closing = self.ps[self.ps.index("$form.add_FormClosing({"):]
        closing = closing[:closing.index("\n})")]
        self.assertIn("(Read-EsSecretsRaw $kd).ContainsKey('BEAMMP_AUTH_KEY')", closing)
        self.assertIn("$kd = $tbDir.Text.Trim().TrimEnd('\\')", closing)
        self.assertNotIn("-or $haveKey -or", closing)

    def test_more_options(self):
        self.assertIn("More options (cars per player, port, virus check)", self.ps)
        for row in ("Add-MoreRow 'Cars per player' $nCars 80", "Add-MoreRow 'Port' $nPort 100",
                    "Add-MoreRow 'VirusTotal key' $tbVt"):
            self.assertIn(row, self.ps)
        # 1.27.2: the install folder is in the main part, with Browse... and the free space
        self.assertIn("Add-Row 'Install folder' $tbDir", self.ps)
        self.assertIn("$more.Visible = $false", self.ps)
        # review: open/closed is kept in a variable ($more.Visible reads False until the window is shown, so
        # it is not a safe record of the state)
        self.assertIn("$moreLink.add_LinkClicked({ Set-MoreOpen (-not $script:moreOpen) })", self.ps)
        self.assertNotIn("-not $more.Visible", self.ps)
        self.assertIn("'Your keys are saved encrypted.'", self.ps)
        self.assertNotIn("DPAPI), never in plain text", self.ps)
        self.assertIn("$tbKey.UseSystemPasswordChar = -not $chkShowKey.Checked", self.ps)

    @unittest.skipUnless(WIN, "Windows only")
    def test_parses(self):
        cmd = ("$t=$null;$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($env:ES_PS1,[ref]$t,[ref]$e);"
               "if ($e) { $e | ForEach-Object { $_.Message }; exit 1 }")
        env = dict(os.environ, ES_PS1=os.path.join(ROOT, "windows", "install.ps1"))
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=120, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Docs(unittest.TestCase):
    """The README and the website say what the installers do."""

    def test_readme(self):
        md = _read("README.md")
        self.assertIn('"Windows protected your PC"', md)
        self.assertIn("**More info** → **Run anyway**", md)
        self.assertNotIn("green **Code** button → **Download ZIP**", md)
        self.assertIn("Nothing shows while you type", md)
        self.assertIn("the installer makes your first password and shows it **once**", md)
        self.assertIn("pick **Do it for me** in the installer", md)
        for bad in ("turn off SmartScreen", "Turn off SmartScreen", "disable SmartScreen", "Unblock"):
            self.assertNotIn(bad, md)

    def test_site_languages(self):
        for lang in SITE_LANGS:
            js = _read("site", "src", "lang", lang + ".js")
            for key in ("macTab:", "winSmartScreen:", "linuxPassword:", "macInstall:", '["windows-protected", "start",'):
                self.assertIn(key, js, (lang, key))
            self.assertIn("limactl shell easyserver -- sudo beammp reset-login", js, lang)
            self.assertIn("**Do it for me**", js, lang)
        en = _read("site", "src", "lang", "en.js")
        self.assertNotIn("for Windows and Linux", en)
        self.assertNotIn("on Windows and Linux.", en)
        self.assertNotIn("and choose a password. From your phone", en)

    def test_site_mac_tab(self):
        home = _read("site", "src", "Home.jsx")
        self.assertIn('onClick={() => setOs("mac")}>{t.home.macTab}</button>', home)
        self.assertIn("<Command>{MAC_STABLE}</Command>", home.split("function Road")[0])
        css = _read("site", "src", "site.css")
        self.assertIn(".os-mac .os-pill{transform:translateX(200%)}", css)
        self.assertIn('mac: [start, fill(c.setupFor, "Mac")],', _read("site", "src", "shared.jsx"))


if __name__ == "__main__":
    unittest.main()
