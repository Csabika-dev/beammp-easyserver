"""Windows installer and firewall task: folder permissions, links, and which ports the SYSTEM task may block.

The installer can't be run in a test (it needs admin rights and changes the PC), so:
  - its functions are cut out of install.ps1 and run on throw-away folders (as the normal test user),
  - guard.ps1 runs for real, with the firewall and network commands replaced by fakes,
  - the rest is checked by reading the script.
Nothing here touches the real firewall, scheduled tasks or the installed server.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(ROOT, "windows", "install.ps1")
GUARD = os.path.join(ROOT, "windows", "guard.ps1")
COMMON = os.path.join(ROOT, "windows", "easyserver-common.ps1")
WIN = sys.platform == "win32"
EVERYONE = "S-1-1-0"
USERS = "S-1-5-32-545"
SYSTEM = "S-1-5-18"
ADMINS = "S-1-5-32-544"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def function_text(src, name):
    """The text of one PowerShell function (brace counting; good enough for these scripts)."""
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


def _elevated():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


ELEVATED = WIN and _elevated()


def ps(script, *args, timeout=120):
    # started from PowerShell 7 (GitHub's Windows runner), the module path points at PowerShell 7's modules,
    # which Windows PowerShell 5.1 can't load (Get-Acl fails): let it use its own
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script] + list(args),
                       capture_output=True, text=True, timeout=timeout, env=env)
    return r


# Loads the installer's own functions (by name, through the PowerShell parser) without running the installer.
LOADER = r'''
$ErrorActionPreference = 'Stop'
# Stop-EsSelfUpdate (loaded below) looks for processes on the whole PC and ends them. No test may reach the real
# commands: these two stand in for them until a test puts its own fakes in their place (tests/testguard.py refuses
# to start this script without them).
function Get-CimInstance { throw 'Get-CimInstance: this test has no fake for it' }
function Stop-Process { throw 'Stop-Process: this test has no fake for it' }
$e = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Install, [ref]$null, [ref]$e)
if ($e) { throw "install.ps1 does not parse: $e" }
$want = 'Initialize-EsFs', 'Remove-EsTree', 'Get-EsTrusted', 'Protect-EsFolder', 'Clear-EsForeignState', 'Show-EsForeign', 'Get-InstallDir', 'Copy-EsDashboard',
        'Stop-EsSelfUpdate'
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
    if ($want -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)) }
    if ($f.Name -eq 'Protect-EsFolder') { $script:ProtectText = $f.Extent.Text }
}
$script:Warns = New-Object System.Collections.Generic.List[string]
function Warn($t) { $script:Warns.Add("$t") }
$script:EsForeign = New-Object System.Collections.Generic.List[string]
function Sids($path) {
    $a = Get-Acl -LiteralPath $path
    $rules = @($a.GetAccessRules($true, $false, [Security.Principal.SecurityIdentifier]))     # explicit entries only
    return @{ protected = $a.AreAccessRulesProtected; explicit = @($rules | ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique)
              all = @($a.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique) }
}
function Grant-Everyone($path) { & icacls.exe $path /grant '*S-1-1-0:F' /Q | Out-Null }
function Junction($link, $target) { & cmd.exe /c mklink /J "$link" "$target" | Out-Null }
function Sddl($path) { return (Get-Acl -LiteralPath $path).Sddl }
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
Initialize-EsFs
# The tests run as one normal user, so no file here can really belong to another account.
# This makes the installer see the test user's own files as "another account's": Protect-EsFolder
# asks Get-EsTrusted twice - first who may OWN things (answered with the real list, so it does not
# try to hand files to Administrators, which only an administrator can), then who is KNOWN.
function Use-Stranger {
    $script:EsAsk = 0
    function script:Get-EsTrusted([switch]$AdminOnly) {
        $script:EsAsk++
        if ($script:EsAsk % 2) { return @('S-1-5-18', 'S-1-5-32-544', $me) }
        return @('S-1-5-18', 'S-1-5-32-544')
    }
}
# after -AdminOnly the test user may only read the folder; give it back so the test can clean up
function Unlock($path) { & icacls.exe $path /grant "*${me}:(OI)(CI)F" /Q | Out-Null }
# Use-Stranger makes EVERYTHING look like another account's, the folder itself too - and -AdminOnly
# refuses such a folder. This changes one line of Protect-EsFolder: the folder itself is ours (an
# administrator made it), what is in it is still another account's. Run the new text afterwards.
$Ours = {
    $mark = '$rootForeign = $known -notcontains $owner'
    if (-not $script:ProtectText.Contains($mark)) { throw 'Protect-EsFolder decides differently now whose the folder is' }
    $script:ProtectText = $script:ProtectText.Replace($mark, '$rootForeign = $false')
}
'''


@unittest.skipUnless(WIN, "Windows only")
class FolderPermissions(unittest.TestCase):
    """Findings: a folder somebody prepared keeps no foreign rights; other users can't read the keys; links are not followed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-secwin-")
        self.addCleanup(self.cleanup)

    def cleanup(self):
        # junctions first, so nothing is ever deleted through one
        for base, dirs, _ in os.walk(self.tmp):
            for d in list(dirs):
                p = os.path.join(base, d)
                if os.path.isdir(p) and (os.path.islink(p) or getattr(os.path, "isjunction", lambda x: False)(p)):
                    os.rmdir(p)
                    dirs.remove(d)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ps(self, body, before=""):
        if ELEVATED and "Use-Stranger" in body:
            # an elevated account's new files belong to Administrators, who are always trusted: the
            # "another account" stand-in only works for a normal user (as on a developer's PC)
            self.skipTest("needs a normal (not elevated) account")
        script = os.path.join(self.tmp, "t.ps1")
        with open(script, "w", encoding="ascii") as f:
            f.write("param($Install, $Work)\n" + before + LOADER + body)
        work = os.path.join(self.tmp, "w")
        os.makedirs(work, exist_ok=True)
        r = ps(script, INSTALL, work)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_real_path_follows_a_junction(self):
        # Stop-Tunnel compares with Win32_Process's ExecutablePath, which is the program's real path: a server folder
        # reached through a junction must still match (security review of 1.23.0)
        out = self.run_ps(r'''
$real = Join-Path $Work 'real'; New-Item -ItemType Directory -Force -Path (Join-Path $real 'EasyServer\data\tunnel') | Out-Null
$link = Join-Path $Work 'link'; Junction $link $real
@{ got = [EsFs]::RealPath((Join-Path $link 'EasyServer\data\tunnel')); want = [IO.Path]::GetFullPath((Join-Path $real 'EasyServer\data\tunnel'))
   gone = [EsFs]::RealPath((Join-Path $Work 'missing')) } | ConvertTo-Json -Compress
''')
        self.assertEqual(os.path.normcase(out["got"]), os.path.normcase(os.path.realpath(out["want"])))
        self.assertEqual(out["gone"], "")
        with open(INSTALL, encoding="utf-8-sig") as f:
            st = function_text(f.read(), "Stop-Tunnel")
        self.assertIn("[EsFs]::RealPath($tdir)", st)

    def test_prepared_folder_loses_foreign_rights_and_users_cannot_read(self):
        out = self.run_ps(r'''
$srv = Join-Path $Work 'srv'
New-Item -ItemType Directory -Force -Path (Join-Path $srv 'EasyServer\data\pi'), (Join-Path $srv 'EasyServer\data\tls') | Out-Null
$key = Join-Path $srv 'EasyServer\data\pi\id_ed25519'; Set-Content $key 'k'
$tls = Join-Path $srv 'EasyServer\data\tls\key.pem'; Set-Content $tls 'k'
# what an attacker (or an old install) leaves behind: explicit rights for other accounts, on the folder and inside
Grant-Everyone $srv; Grant-Everyone $key; Grant-Everyone (Join-Path $srv 'EasyServer')
& icacls.exe $srv /grant '*S-1-5-32-545:(OI)(CI)RX' /Q | Out-Null
# a folder that had cut itself off from the server folder's list
& icacls.exe (Join-Path $srv 'EasyServer\data') /inheritance:d /Q | Out-Null
Protect-EsFolder $srv
$new = Join-Path $srv 'EasyServer\data\later.txt'; Set-Content $new 'x'
@{ me = $me; root = (Sids $srv); es = (Sids (Join-Path $srv 'EasyServer')); data = (Sids (Join-Path $srv 'EasyServer\data')); key = (Sids $key); tls = (Sids $tls)
   new = (Sids $new); warns = @($script:Warns) } | ConvertTo-Json -Depth 5 -Compress
''')
        me = out["me"]
        self.assertEqual(out["warns"], [])
        self.assertTrue(out["root"]["protected"], "nothing inherited from the drive")
        self.assertEqual(sorted(out["root"]["explicit"]), sorted([SYSTEM, ADMINS, me]), "the list is replaced, not added to")
        for name in ("es", "data", "key", "tls", "new"):
            self.assertFalse(out[name]["protected"], name + " follows the server folder again")
            self.assertEqual(out[name]["explicit"], [], name + ": entries somebody added are gone")
            self.assertEqual(sorted(out[name]["all"]), sorted([SYSTEM, ADMINS, me]), name)
            self.assertNotIn(USERS, out[name]["all"], "other users of the PC can't read the keys")
            self.assertNotIn(EVERYONE, out[name]["all"])

    def test_links_are_not_followed(self):
        out = self.run_ps(r'''
$srv = Join-Path $Work 'srv'; $out = Join-Path $Work 'outside'
New-Item -ItemType Directory -Force -Path (Join-Path $srv 'Resources'), $out | Out-Null
$victim = Join-Path $out 'victim.txt'; Set-Content $victim 'x'; Grant-Everyone $victim
Junction (Join-Path $srv 'Resources\Client') $out
# a second name for a file outside (hard link): changing it would change the file outside
$other = Join-Path $out 'other.txt'; Set-Content $other 'y'
& cmd.exe /c mklink /H (Join-Path $srv 'second-name.txt') $other | Out-Null
$before = (Sids $victim).explicit; $sd = (Sddl $victim), (Sddl $other), (Sddl $out)
Protect-EsFolder $srv
$after = (Sids $victim).explicit; $sd2 = (Sddl $victim), (Sddl $other), (Sddl $out)
Remove-EsTree $srv
@{ before = $before; after = $after; same = (($sd -join '|') -eq ($sd2 -join '|')); warns = @($script:Warns); victim = (Test-Path $victim)
   other = (Test-Path $other); gone = (-not (Test-Path $srv)) } | ConvertTo-Json -Depth 5 -Compress
''')
        self.assertIn(EVERYONE, out["before"])
        self.assertEqual(out["before"], out["after"], "permissions behind a link are not touched")
        self.assertTrue(out["same"], "owner and permissions outside the folder are exactly as before (junction and hard link)")
        self.assertTrue(any(w.startswith("2 link(s)") for w in out["warns"]), out["warns"])
        self.assertTrue(out["other"], "deleting a second name does not delete the file outside")
        self.assertTrue(out["gone"], "the folder itself is deleted")
        self.assertTrue(out["victim"], "deleting the server folder does not empty the folder a link points to")

    def test_link_where_programs_go_is_refused(self):
        out = self.run_ps(r'''
$res = @{}
foreach ($rel in 'EasyServer', 'EasyServer\python', 'Resources\Server', 'servers\two\Resources\Server\EasyServerStats', '') {
    $srv = Join-Path $Work ('s' + $res.Count); $out = Join-Path $Work ('o' + $res.Count)
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    if ($rel) {
        New-Item -ItemType Directory -Force -Path (Split-Path (Join-Path $srv $rel)) | Out-Null
        Junction (Join-Path $srv $rel) $out
    } else { Junction $srv $out }
    $msg = ''
    try { Protect-EsFolder $srv } catch { $msg = $_.Exception.Message }
    $res["[$rel]"] = $msg
}
$res | ConvertTo-Json -Compress
''')
        self.assertEqual(len(out), 5)
        for rel, msg in out.items():
            self.assertIn("link", msg, rel + " must stop the install")

    def test_is_link(self):
        out = self.run_ps(r'''
$d = Join-Path $Work 'd'; $j = Join-Path $Work 'j'; $f = Join-Path $d 'f.txt'; $f2 = Join-Path $d 'one.txt'
New-Item -ItemType Directory -Force -Path $d | Out-Null; Junction $j $d
Set-Content $f 'x'; Set-Content $f2 'x'; & cmd.exe /c mklink /H (Join-Path $Work 'two.txt') $f2 | Out-Null
$r = @{}
foreach ($x in @('dir', $d, $true), @('junction', $j, $true), @('file', $f, $false), @('hardlink', $f2, $false)) {
    $h = [EsFs]::Open($x[1], $x[2], 0); $r[$x[0]] = [EsFs]::IsLink($h); $h.Dispose()
}
$r | ConvertTo-Json -Compress
''')
        self.assertEqual(out, {"dir": False, "junction": True, "file": False, "hardlink": True})

    def test_folder_swapped_for_a_link_while_working_is_noticed(self):
        # the race: a folder is checked ("no link"), swapped for a link, then changed by name.
        # The installer holds the folder open and refuses anything that is not really inside it.
        out = self.run_ps(r'''
$a = Join-Path $Work 'A'; $t = Join-Path $Work 'T'
New-Item -ItemType Directory -Force -Path $a, $t | Out-Null
Set-Content (Join-Path $a 'x') 'mine'; $victim = Join-Path $t 'x'; Set-Content $victim 'victim'; Grant-Everyone $victim
$h = [EsFs]::Open($a, $true, 1)
$inside = $true
try { ([EsFs]::OpenIn($h, $a, 'x', $false, 1)).Dispose() } catch { $inside = $false }
Rename-Item $a 'A-moved'; Junction $a $t            # the name A now leads to T
$msg = ''; $before = Sddl $victim
try { $c = [EsFs]::OpenIn($h, $a, 'x', $false, 1); [EsFs]::Secure($c, '', @('S-1-5-18'), @(0x1F01FF), 2); $c.Dispose() } catch { $msg = $_.Exception.GetBaseException().Message }
$del = ''
try { $c = [EsFs]::OpenIn($h, $a, 'x', $false, 2); [EsFs]::Delete($c); $c.Dispose() } catch { $del = $_.Exception.GetBaseException().Message }
$names = [EsFs]::List($h)                            # listing goes through the opened folder, not through the name
$h.Dispose()
@{ inside = $inside; msg = $msg; del = $del; same = ((Sddl $victim) -eq $before); victim = (Test-Path $victim); names = @($names) } | ConvertTo-Json -Compress
''')
        self.assertTrue(out["inside"], "the normal case works")
        self.assertIn("link was put in the way", out["msg"])
        self.assertIn("link was put in the way", out["del"])
        self.assertTrue(out["same"], "the file behind the swapped-in link kept its permissions")
        self.assertTrue(out["victim"], "and was not deleted")
        self.assertEqual(out["names"], ["x"])

    def test_own_state_folder_is_kept_and_read(self):
        out = self.run_ps(r'''
$state = Join-Path $Work 'state'; New-Item -ItemType Directory -Force -Path $state | Out-Null
$StateFile = Join-Path $state 'install-dir.txt'; $DefaultDir = 'DEFAULT'; Set-Content $StateFile $Work
Clear-EsForeignState
$missing = Join-Path $Work 'nothing-here\install-dir.txt'
$sf = $StateFile; $StateFile = $missing; Clear-EsForeignState; $none = Get-InstallDir; $StateFile = $sf
@{ state = (Test-Path $StateFile); dir = (Get-InstallDir); work = $Work; none = $none; warns = @($script:Warns) } | ConvertTo-Json -Compress
''')
        self.assertTrue(out["state"], "an earlier install's own folder is kept")
        self.assertEqual(out["dir"], out["work"])
        self.assertEqual(out["none"], "DEFAULT")
        self.assertEqual(out["warns"], [])

    def test_state_folder_of_another_account_is_not_believed(self):
        out = self.run_ps(r'''
$state = Join-Path $Work 'state'; $outside = Join-Path $Work 'outside'
New-Item -ItemType Directory -Force -Path $state, $outside | Out-Null
$victim = Join-Path $outside 'victim.txt'; Set-Content $victim 'x'
Junction (Join-Path $state 'j') $outside
$StateFile = Join-Path $state 'install-dir.txt'; $DefaultDir = 'DEFAULT'; Set-Content $StateFile $outside
Use-Stranger
$script:EsAsk = 1; $dir = Get-InstallDir             # asked as "who is known": the file's owner is not
$script:EsAsk = 1; Clear-EsForeignState
@{ dir = $dir; state = (Test-Path $state); victim = (Test-Path $victim); warns = @($script:Warns) } | ConvertTo-Json -Compress
''')
        self.assertEqual(out["dir"], "DEFAULT", "a planted install-dir.txt does not say where the server is")
        self.assertFalse(out["state"], "the planted folder is thrown away")
        self.assertTrue(out["victim"], "without following the link inside it")
        self.assertTrue(any("another Windows account" in w for w in out["warns"]))

    def test_another_accounts_programs_are_deleted_data_is_kept(self):
        out = self.run_ps(r'''
$srv = Join-Path $Work 'srv'
$gone = 'BeamMP-Server.exe', 'EasyServer\start-server.ps1', 'EasyServer\dashboard\ssl.py', 'EasyServer\dashboard\lang\en.json',
        'EasyServer\python\pythonw.exe', 'Resources\Server\EasyServerStats\main.lua', 'servers\two\Resources\Server\EasyServerStats\main.lua'
$kept = 'ServerConfig.toml', 'EasyServer\secrets.dat', 'EasyServer\data\dashboard.json', 'Resources\Client\mod.zip',
        'Resources\Server\MyPlugin\main.lua', 'servers\two\ServerConfig.toml'
foreach ($f in $gone + $kept) { $p = Join-Path $srv $f; New-Item -ItemType Directory -Force -Path (Split-Path $p) | Out-Null; Set-Content $p 'x' }
Use-Stranger
Protect-EsFolder $srv
$r = @{ gone = @($gone | Where-Object { Test-Path (Join-Path $srv $_) }); kept = @($kept | Where-Object { -not (Test-Path (Join-Path $srv $_)) })
        dirs = @('EasyServer\dashboard', 'EasyServer\python', 'Resources\Server\EasyServerStats' | Where-Object { Test-Path (Join-Path $srv $_) })
        foreign = @($script:EsForeign); warns = @($script:Warns); plugin = (Sids (Join-Path $srv 'Resources\Server\MyPlugin\main.lua')) }
$r | ConvertTo-Json -Depth 5 -Compress
''')
        self.assertEqual(out["warns"], [])
        self.assertEqual(out["gone"], [], "programs another account put where the installer puts its own are deleted")
        self.assertEqual(out["dirs"], [])
        self.assertEqual(out["kept"], [], "settings, keys, mods and the owner's own plugins are not deleted")
        self.assertEqual(out["plugin"]["explicit"], [])
        for rel in ("\\srv", "\\srv\\BeamMP-Server.exe", "\\srv\\EasyServer\\dashboard", "\\srv\\Resources\\Server\\MyPlugin\\main.lua"):
            self.assertTrue(any(f.endswith(rel) for f in out["foreign"]), rel + " is reported to the user")

    def test_system_folder_keeps_nothing_of_another_account(self):
        # the attack that taking a file over does not stop: the other account keeps the planted
        # guard.ps1 OPEN, the installer writes its own script, the other account writes into it afterwards
        out = self.run_ps(r'''
$g = Join-Path $Work 'guard'; $outside = Join-Path $Work 'outside'
New-Item -ItemType Directory -Force -Path (Join-Path $g 'sub'), $outside | Out-Null
$script = Join-Path $g 'guard.ps1'; Set-Content $script 'planted'; Set-Content (Join-Path $g 'sub\x') 'x'
$victim = Join-Path $outside 'victim.txt'; Set-Content $victim 'x'; Junction (Join-Path $g 'j') $outside
$held = New-Object IO.FileStream($script, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, ([IO.FileShare]'ReadWrite, Delete'))
Use-Stranger
. $Ours; . ([scriptblock]::Create($script:ProtectText))
$msg = ''
try { Protect-EsFolder $g -AdminOnly -Must } catch { $msg = $_.Exception.Message }
Unlock $g
$left = @(Get-ChildItem -LiteralPath $g -Force | ForEach-Object { $_.Name })
$good = 'THE-REAL-SCRIPT'; $content = ''
if (-not $left.Count) {
    $src = Join-Path $Work 'real.ps1'; Set-Content $src $good
    Copy-Item -Force $src $script                                   # what Install-Guard does next
    try { $b = [Text.Encoding]::ASCII.GetBytes('EVIL'); $held.Position = 0; $held.Write($b, 0, 4); $held.Flush() } catch { }
    $content = (Get-Content $script -Raw).Trim()
}
$held.Dispose()
@{ msg = $msg; left = $left; content = $content; good = $good; victim = (Test-Path $victim); root = (Sids $g) } | ConvertTo-Json -Depth 5 -Compress
''')
        self.assertEqual(out["msg"], "")
        self.assertEqual(out["left"], [], "nothing another account put into the folder of the SYSTEM task is kept")
        self.assertEqual(out["content"], out["good"], "a file the other account still had open is not the one that runs")
        self.assertTrue(out["victim"], "a link in it is removed, not followed")
        self.assertIn(USERS, out["root"]["explicit"])
        self.assertNotIn(out["root"]["explicit"], [[]])

    def test_system_folder_that_another_account_made_is_refused(self):
        # Taking such a folder over is not enough: whoever made it can have kept it open, and through
        # that move it away later and put a folder of his own (with his own guard.ps1) under the same
        # name. So it is not used at all: no task, and the next run deletes it and makes a new one.
        out = self.run_ps(r"""
$g = Join-Path $Work 'guard'; New-Item -ItemType Directory -Force -Path $g | Out-Null
$planted = Join-Path $g 'guard.ps1'; Set-Content $planted 'planted'
$before = (Sddl $g), (Sddl $planted)
Use-Stranger
$msg = ''
try { Protect-EsFolder $g -AdminOnly -Must } catch { $msg = $_.Exception.Message }
$same = ((Sddl $g), (Sddl $planted) -join '|') -eq ($before -join '|')
# without -Must (the first pass of an update): a warning, and still nothing is taken over
$script:EsAsk = 0; $soft = ''
try { Protect-EsFolder $g -AdminOnly } catch { $soft = $_.Exception.Message }
$softWarns = @($script:Warns); $script:Warns.Clear()
$last = ((Sddl $g), (Sddl $planted) -join '|') -eq ($before -join '|')
# the server folder is different: there it is taken over and reported, as before
$srv = Join-Path $Work 'srv'; New-Item -ItemType Directory -Force -Path $srv | Out-Null
$script:EsAsk = 0; $srvMsg = ''
try { Protect-EsFolder $srv } catch { $srvMsg = $_.Exception.Message }
@{ msg = $msg; same = $same; soft = $soft; softWarns = $softWarns; last = $last; planted = (Get-Content $planted -Raw).Trim()
   srvMsg = $srvMsg; warns = @($script:Warns); foreign = @($script:EsForeign) } | ConvertTo-Json -Depth 5 -Compress
""")
        self.assertIn("Could not lock down", out["msg"])
        self.assertIn("another Windows account made this folder", out["msg"])
        self.assertTrue(out["same"], "nothing of it was taken over")
        self.assertEqual(out["soft"], "")
        self.assertEqual(len(out["softWarns"]), 1, out["softWarns"])
        self.assertIn("another Windows account made this folder", out["softWarns"][0])
        self.assertTrue(out["last"])
        self.assertEqual(out["planted"], "planted")
        self.assertEqual((out["srvMsg"], out["warns"]), ("", []))
        self.assertEqual(len(out["foreign"]), 1, "the server folder: taken over and told to the user")
        self.assertTrue(out["foreign"][0].endswith("\\w\\srv"), out["foreign"])

    def test_helper_loads_when_the_temp_folder_has_foreign_letters(self):
        # Windows builds the helper in the temp folder and can't when its name has letters outside the
        # PC's code page (a Cyrillic or Chinese user name on an English Windows): the installer then
        # stopped at once. No code page has all three letters used here.
        out = self.run_ps(r'''
$h = [EsFs]::Open($Work, $true, 0); $works = [EsFs]::IsDir($h); $h.Dispose()
@{ loaded = [bool]('EsFs' -as [type]); works = $works; made = @($script:Made); left = @($script:Made | Where-Object { Test-Path -LiteralPath $_ })
   back = ($env:TEMP -eq $script:OddTemp -and $env:TMP -eq $script:OddTemp); root = $env:SystemRoot } | ConvertTo-Json -Compress
''', before=r'''
$script:OddTemp = Join-Path $Work ('t' + [char]0x416 + [char]0x670D + [char]0x633)
[void][IO.Directory]::CreateDirectory($script:OddTemp)
$env:TEMP = $script:OddTemp; $env:TMP = $script:OddTemp
$script:Made = @()
function New-Item { param($ItemType, $Path)
    $script:Made += @($Path); Microsoft.PowerShell.Management\New-Item -ItemType $ItemType -Path $Path }
''')
        self.assertTrue(out["loaded"] and out["works"])
        self.assertTrue(out["back"], "the temp folder setting is put back")
        self.assertEqual(len(out["made"]), 1, "this PC's code page has all three letters? then this test shows nothing")
        self.assertTrue(out["made"][0].lower().startswith(out["root"].lower() + "\\temp\\es-"), out["made"])
        self.assertEqual(out["left"], [], "the folder it was built in is removed again")

    def test_names_with_spaces_foreign_letters_and_very_long_paths(self):
        out = self.run_ps(r'''
$srv = Join-Path $Work ('my server ' + [char]0x151 + [char]0x416 + [char]0x670D)
$deep = $srv; 1..12 | ForEach-Object { $deep = Join-Path $deep "a folder with a long name $_" }
[void][IO.Directory]::CreateDirectory('\\?\' + $deep)
$far = '\\?\' + $deep + '\file ' + [char]0x151 + '.txt'; [IO.File]::WriteAllText($far, 'x')
$near = Join-Path $srv ('key ' + [char]0x670D + '.pem'); [IO.File]::WriteAllText($near, 'x'); Grant-Everyone $near
[IO.File]::WriteAllText('\\?\' + $srv + '\ends with a dot.', 'x')
Protect-EsFolder $srv
$h = [EsFs]::Open($far, $false, 0); $owner = [EsFs]::Owner($h); $h.Dispose()
$r = @{ len = $far.Length; warns = @($script:Warns); near = (Sids $near); owner = ($owner -eq $me -or $owner -eq 'S-1-5-32-544') }
Remove-EsTree $srv
$r.gone = -not [IO.Directory]::Exists('\\?\' + $srv)
$r | ConvertTo-Json -Depth 5 -Compress
''')
        self.assertGreater(out["len"], 300)
        self.assertEqual(out["warns"], [])
        self.assertTrue(out["owner"])
        self.assertEqual(out["near"]["explicit"], [])
        self.assertNotIn(EVERYONE, out["near"]["all"])
        self.assertTrue(out["gone"], "and all of it can be deleted again")

    # Runs Protect-EsFolder with one change: right after a folder was listed, the files in $script:Lose are deleted.
    LOSE = r'''
$list = '[EsFs]::List($h)'
if (-not $script:ProtectText.Contains($list)) { throw 'Protect-EsFolder lists folders differently now' }
$script:ProtectText = $script:ProtectText.Replace($list, '(List-ThenLose $h)')
. ([scriptblock]::Create($script:ProtectText))
function List-ThenLose($h) {
    $n = [EsFs]::List($h)
    foreach ($x in $script:Lose) { if (($n -contains (Split-Path $x -Leaf)) -and (Test-Path -LiteralPath $x)) { Remove-Item -LiteralPath $x -Force; $script:Lost++ } }
    return ,$n
}
$script:Lost = 0
'''

    def test_file_that_is_gone_a_moment_later_is_no_failure_in_the_server_folder(self):
        # an update runs while the dashboard is running, and that saves its files through short-lived .tmp files
        out = self.run_ps(self.LOSE + r'''
$srv = Join-Path $Work 'srv'; $data = Join-Path $srv 'EasyServer\data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
$tmp = Join-Path $data 'state.json.tmp'; $keep = Join-Path $data 'state.json'
Set-Content $tmp 'x'; Set-Content $keep 'x'; Grant-Everyone $keep
$script:Lose = @($tmp)
Protect-EsFolder $srv
@{ lost = $script:Lost; warns = @($script:Warns); keep = (Sids $keep) } | ConvertTo-Json -Depth 5 -Compress
''')
        self.assertEqual(out["lost"], 1)
        self.assertEqual(out["warns"], [], "no 'could not lock down' warning for a file that no longer exists")
        self.assertEqual(out["keep"]["explicit"], [], "the files that are there are still protected")
        self.assertNotIn(EVERYONE, out["keep"]["all"])

    def test_file_that_is_gone_a_moment_later_still_stops_the_system_folder(self):
        # nothing comes and goes in the folder of the SYSTEM task, so there it stays a failure
        out = self.run_ps(self.LOSE + r'''
$g = Join-Path $Work 'guard'; New-Item -ItemType Directory -Force -Path $g | Out-Null
$x = Join-Path $g 'x.txt'; Set-Content $x 'x'
$script:Lose = @($x)
Use-Stranger
. $Ours; . ([scriptblock]::Create($script:ProtectText))
$msg = ''
try { Protect-EsFolder $g -AdminOnly -Must } catch { $msg = $_.Exception.Message }
Unlock $g
@{ lost = $script:Lost; msg = $msg } | ConvertTo-Json -Compress
''')
        self.assertEqual(out["lost"], 1)
        self.assertIn("could not be changed", out["msg"])

    def test_dashboard_files_are_copied_by_kind_not_from_a_list(self):
        out = self.run_ps(r'''
$zip = Join-Path $Work ('BeamMP [1] ' + [char]0x151); $src = Join-Path $zip 'dashboard'; $dst = Join-Path $Work 'dst'
foreach ($d in (Join-Path $src 'ui'), (Join-Path $src '__pycache__'), (Join-Path $src 'lang'), $dst) { [void][IO.Directory]::CreateDirectory($d) }
foreach ($f in 'dashboard.py', 'selfupdate.py', 'added-later.py', 'webui.html', 'notes.txt', 'whatsnew.json', 'ui\app.py', '__pycache__\x.pyc', 'lang\de.json') {
    [IO.File]::WriteAllText((Join-Path $src $f), "new $f") }
[IO.File]::WriteAllText((Join-Path $zip 'selfupdate.json'), 'which release')
[IO.File]::WriteAllText((Join-Path $dst 'dashboard.py'), 'old')
Copy-EsDashboard $src $dst
$r = @{ first = @(Get-ChildItem -LiteralPath $dst -Recurse -Force | ForEach-Object { $_.Name } | Sort-Object)
        py = [IO.File]::ReadAllText((Join-Path $dst 'dashboard.py')); man = [IO.File]::ReadAllText((Join-Path $dst 'selfupdate.json')) }
# installed straight from the source code: nothing says which release it is, and the old note must not stay
[IO.File]::Delete((Join-Path $zip 'selfupdate.json'))
Copy-EsDashboard $src $dst
$r.stale = Test-Path -LiteralPath (Join-Path $dst 'selfupdate.json')
[IO.File]::Delete((Join-Path $src 'webui.html')); $r.msg = ''
try { Copy-EsDashboard $src $dst } catch { $r.msg = $_.Exception.Message }
$r | ConvertTo-Json -Compress
''')
        self.assertEqual(out["first"], ["added-later.py", "dashboard.py", "selfupdate.json", "selfupdate.py", "webui.html"])
        self.assertEqual(out["py"], "new dashboard.py")
        self.assertEqual(out["man"], "which release")
        self.assertFalse(out["stale"])
        self.assertIn("download the full ZIP again", out["msg"])

    def test_an_update_the_dashboard_started_is_stopped_by_an_install(self):
        # the dashboard's own updater would go on swapping files under the installer, or put its backup
        # of the old version back over what the installer just wrote
        out = self.run_ps(r"""
$es = Join-Path $Work 'srv\EasyServer'; $d = Join-Path $es 'data\selfupdate'
New-Item -ItemType Directory -Force -Path $d | Out-Null
foreach ($f in 'run.json', 'result.json', 'boot.txt') { Set-Content (Join-Path $d $f) 'x' }
$script:Stopped = @()
function Get-CimInstance { param($ClassName, $Filter, $ErrorAction)
    [pscustomobject]@{ ProcessId = 11; CommandLine = '"C:\S\EasyServer\python\pythonw.exe" -I C:\S\EasyServer\data\selfupdate\runner.py apply-windows --id a1' }
    [pscustomobject]@{ ProcessId = 12; CommandLine = '"C:\S\EasyServer\python\pythonw.exe" "C:\S\EasyServer\dashboard\dashboard.py"' }
    [pscustomobject]@{ ProcessId = 13; CommandLine = 'python.exe C:\other\runner.py' }
    [pscustomobject]@{ ProcessId = 14; CommandLine = $null } }
function Stop-Process { param($Id, [switch]$Force, $ErrorAction) $script:Stopped += $Id }
Stop-EsSelfUpdate $es
Stop-EsSelfUpdate (Join-Path $Work 'no-such-folder')            # a first install: nothing there, no error
@{ stopped = @($script:Stopped); left = @(Get-ChildItem -LiteralPath $d | ForEach-Object { $_.Name } | Sort-Object) } | ConvertTo-Json -Compress
""")
        self.assertEqual(out["stopped"], [11, 11], "only the updater - the dashboard has its own stop, other programs are not ours")
        self.assertEqual(out["left"], ["boot.txt", "result.json"], "the unfinished run is forgotten, the last result is kept")


class InstallerSource(unittest.TestCase):
    """What can only be checked by reading the installer."""

    @classmethod
    def setUpClass(cls):
        cls.src = read(INSTALL)
        cls.protect = function_text(cls.src, "Protect-EsFolder")

    def test_ascii_only(self):
        # Windows PowerShell 5.1 reads a file without a byte-order mark in the local code page
        for p in (INSTALL, GUARD, COMMON):
            with open(p, "rb") as f:
                f.read().decode("ascii")

    def code(self, text=None):
        return "\n".join(l for l in (text or self.src).splitlines() if not l.lstrip().startswith("#"))     # comments may name things

    def test_owner_is_taken_and_list_replaced(self):
        p = self.code(self.protect)
        # owner (when it is not a trusted one) and the complete list, in one go, on the opened folder
        root = "[EsFs]::Secure($root, $(if ($trusted -notcontains $owner) { $admins } else { '' }), $sids, $rights, 0)"
        child = "[EsFs]::Secure($c, $(if ($trusted -notcontains $owner) { $admins } else { '' }), $sids, $rights, $(if ($isDir) { 1 } else { 2 }))"
        self.assertIn(root, p)
        self.assertIn(child, p)
        self.assertLess(p.index(root), p.index("[EsFs]::List($h)"), "the folder is locked before anything inside is looked at")
        self.assertIn("$admins = 'S-1-5-32-544'", p)
        helper = function_text(self.src, "Initialize-EsFs")
        self.assertIn("ControlFlags.DiscretionaryAclProtected", helper)
        self.assertIn("SetKernelObjectSecurity", helper)
        self.assertIn("0x02000000 | 0x00200000", helper, "every open: do not follow a link")
        # nothing that works by NAME (and so can be led through a link) is left in the installer
        code = self.code()
        for by_name in ("icacls", "takeown", "SetAccessControl(", "GetAccessControl(", "Set-Acl", "Get-Acl", "SetNamedSecurityInfo", "GetFileSystemInfos"):
            self.assertNotIn(by_name, code, by_name)

    def test_you_are_not_a_trusted_owner_of_the_system_folder(self):
        # in the ProgramData folder only administrators and SYSTEM may own things, and you get no write access
        p = self.code(self.protect)
        m = re.search(r"if \(\$AdminOnly\) \{([^\n]*?)\}\s*#[^\n]*\n\s*else \{([^\n]*?)\}\s*#", self.protect)
        self.assertTrue(m)
        self.assertIn("'S-1-5-32-545'", m.group(1))
        self.assertIn("0x1200A9", m.group(1), "read and execute, nothing more")
        self.assertNotIn("GetCurrent", m.group(1))
        self.assertIn("GetCurrent().User.Value", m.group(2))
        self.assertIn("0x1301BF", m.group(2), "modify")
        self.assertEqual(p.count("S-1-5-32-545"), 1, "BUILTIN\\Users only reads the ProgramData folder, never the server folder")
        self.assertIn("$trusted = @(Get-EsTrusted -AdminOnly:$AdminOnly)", p)
        t = function_text(self.src, "Get-EsTrusted")
        self.assertIn("if (-not $AdminOnly) { $t += [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }", t)
        self.assertNotIn("S-1-5-32-545", t)
        self.assertNotIn("S-1-1-0", t)

    def test_what_another_account_planted_is_deleted_where_programs_go(self):
        p = self.code(self.protect)
        self.assertIn("if ($foreign -and ($AdminOnly -or $r -match $mine)) {", p)
        # the SYSTEM task's folder itself: one that another account made is refused before anything is changed
        refuse = "if ($rootForeign -and $AdminOnly) { throw "
        self.assertIn(refuse, p)
        self.assertLess(p.index(refuse), p.index("[EsFs]::Secure($root"))
        m = re.search(r"\$mine = '([^']+)'", p)
        rx = re.compile(m.group(1))
        for rel in ("BeamMP-Server.exe", r"EasyServer\python", r"EasyServer\python\python313.dll", r"EasyServer\dashboard\json.py",
                    r"EasyServer\start-server.ps1", r"EasyServer\easyserver-common.ps1", r"EasyServer\add-mods.ps1",
                    r"EasyServer\dashboard\selfupdate.py", r"EasyServer\dashboard\selfupdate.json",
                    r"EasyServer\data\selfupdate", r"EasyServer\data\selfupdate\runner.py", r"EasyServer\data\selfupdate\staging-1.18.0\dashboard\dashboard.py",
                    r"Resources\Server\EasyServerStats", r"Resources\Server\EasyServerStats\main.lua", r"servers\a\Resources\Server\EasyServerStats\main.lua"):
            self.assertTrue(rx.search(rel), rel)
        for rel in ("EasyServer", r"EasyServer\data", r"EasyServer\data\dashboard.json", r"EasyServer\secrets.dat", "ServerConfig.toml",
                    r"EasyServer\data\selfupdate.json", r"EasyServer\data\selfupdates\x", r"EasyServer\data\backups\selfupdate\x.zip",
                    r"Resources\Client\mod.zip", r"Resources\Server\Other\main.lua", r"x\BeamMP-Server.exe", "servers", r"servers\a"):
            self.assertFalse(rx.search(rel), rel + " must never be deleted")
        # an update decides "was the dashboard installed" before that clean-up can remove a planted Python
        self.assertLess(self.src.index("$hadDash = Test-Path"), self.src.index("        Protect-EsFolder $dir\n"))
        self.assertIn("if ($hadDash) {", self.src)

    def test_no_recursive_tools_that_follow_links(self):
        code = self.code()
        self.assertNotRegex(code, r"icacls\.exe[^\n]*/T\b")
        self.assertNotRegex(code, r"(?i)Get-ChildItem[^\n]*-Recurse")
        self.assertNotRegex(code, r"(?i)Remove-Item[^\n]*-Recurse")
        self.assertIn("Remove-EsTree $dir", self.src)
        rm = function_text(self.src, "Remove-EsTree")
        self.assertIn("[EsFs]::DeleteTree($h, $full)", rm)
        helper = function_text(self.src, "Initialize-EsFs")
        tree = helper[helper.index("public static int DeleteTree"):]
        self.assertIn("if (IsDir(h) && !IsLink(h))", tree, "a link is deleted as a link, never emptied")
        self.assertIn("OpenIn(h, path, name", tree, "and what is deleted is checked to be inside the opened folder")

    def test_guard_script_goes_into_a_locked_folder_or_not_at_all(self):
        g = function_text(self.src, "Install-Guard")
        self.assertLess(g.index("Protect-EsFolder $gDir -AdminOnly -Must"), g.index("Copy-Item"))
        self.assertLess(g.index("Protect-EsFolder $gDir -AdminOnly -Must"), g.index("Register-ScheduledTask"))
        tail = g[g.index("} catch {"):]
        self.assertIn("Unregister-ScheduledTask -TaskName $GuardTask", tail)

    def test_foreign_state_folder_is_checked_before_it_is_read(self):
        call = self.src.index("try { Clear-EsForeignState }")
        for mode in ("if ($Uninstall) {", "if ($ResetLogin) {", "if ($Update) {", "$prevDir = Get-InstallDir"):
            self.assertLess(call, self.src.rindex(mode), mode)
        self.assertLess(self.src.index("try { Initialize-EsFs }"), call)
        c = function_text(self.src, "Clear-EsForeignState")
        self.assertIn("Remove-EsTree", c)
        self.assertNotIn("S-1-5-32-545", c)
        # and the file is only believed when a trusted account owns it - read through the file that was checked
        g = function_text(self.src, "Get-InstallDir")
        self.assertIn("(Get-EsTrusted) -contains [EsFs]::Owner($h)", g)
        self.assertIn("[EsFs]::Read($h, 4096)", g)
        self.assertNotIn("Get-Content", g)

    def test_python_is_checked_every_time(self):
        d = function_text(self.src, "Install-Dashboard")
        block = d[d.index("if (-not (Test-Path $pyw)) {"):]
        end = block.index("\n    }\n")                       # end of the "download it" block
        check = block.index("Assert-Signed (Join-Path $pyDir $exe) 'Python Software Foundation'")
        self.assertGreater(check, end, "the signature check is outside the 'only when missing' block")
        self.assertLess(check, block.index("Register-ScheduledTask"))
        self.assertLess(d.index("$script:EsForeign | Where-Object"), d.index("if (-not (Test-Path $pyw)) {"))

    def test_dashboard_programs_are_not_a_fixed_list(self):
        # a fixed list left out every file a later version added (selfupdate.py): the dashboard then started without it
        d = function_text(self.src, "Install-Dashboard")
        self.assertIn("Copy-EsDashboard $src $dst", d)
        self.assertLess(d.index("Stop-Dashboard"), d.index("Copy-EsDashboard $src $dst"))
        self.assertLess(d.index("Copy-EsDashboard $src $dst"), d.index("Register-ScheduledTask"))
        self.assertNotIn("'modscan.py'", self.code())
        c = function_text(self.src, "Copy-EsDashboard")
        self.assertIn("'.py', '.html' -contains $_.Extension", c)
        self.assertIn("'selfupdate.json'", c)
        self.assertNotIn("-Recurse", c)
        # and nothing new runs with admin rights for it: still the same three scheduled tasks, one of them as SYSTEM
        self.assertEqual(self.code().count("Register-ScheduledTask"), 3)
        self.assertEqual(self.code().count("'S-1-5-18' -LogonType ServiceAccount"), 1)

    def test_install_and_the_dashboards_own_update_do_not_run_together(self):
        d = function_text(self.src, "Install-Dashboard")
        stop = "    Stop-EsSelfUpdate $esDir\n    Stop-Dashboard\n"
        self.assertIn(stop, d)
        self.assertLess(d.index(stop), d.index("Copy-EsDashboard $src $dst"))
        s = function_text(self.src, "Stop-EsSelfUpdate")
        self.assertIn(r"-like '*EasyServer\data\selfupdate\runner.py*'", s)
        self.assertIn(r"'data\selfupdate\run.json'", s)
        self.assertNotIn("-Recurse", s)
        # the login reset only restarts the dashboard: an update that is running there is left to finish
        reset = self.src[self.src.rindex("if ($ResetLogin) {"):self.src.rindex("if ($Update) {")]
        self.assertIn("Stop-Dashboard", reset)
        self.assertNotIn("Stop-EsSelfUpdate", reset)

    def test_a_python_of_another_version_is_replaced(self):
        # selfupdate.json names the Python a release is made for; with another one the dashboard does not
        # update itself and sends the owner to the installer - which must then really bring that Python
        d = function_text(self.src, "Install-Dashboard")
        m = re.search(r"\$PythonUrl\s*=\s*'[^']*/python-(\d+)\.(\d+)\.\d+-embed-amd64\.zip'", self.src)
        self.assertTrue(m, "tools/make_manifest.py reads the version from this line too")
        self.assertIn(r"$pyVer = [regex]::Match($PythonUrl, '/python-(\d+)\.(\d+)\.')", d)
        check = d.index('-not (Test-Path (Join-Path $pyDir "python$($pyVer.Groups[1].Value)$($pyVer.Groups[2].Value).dll"))')
        block = d[check:d.index("if (-not (Test-Path $pyw)) {")]
        self.assertIn("Stop-EsSelfUpdate $esDir; Stop-Dashboard", block, "a running Python can't be deleted")
        self.assertIn("Remove-EsTree $pyDir", block)
        self.assertLess(check, d.index("Invoke-WebRequest -Uri $PythonUrl"))
        self.assertLess(check, d.index("Assert-Signed (Join-Path $pyDir $exe)"), "the new one is checked like any other")

    def test_a_vanished_file_is_only_forgiven_in_the_server_folder(self):
        p = self.code(self.protect)
        self.assertIn("if ($AdminOnly -or -not ($e -is [ComponentModel.Win32Exception] -and $e.NativeErrorCode -eq 2)) { $failed++ }", p)

    def test_helper_is_plain_old_csharp(self):
        # Windows PowerShell 5.1 builds it with the C# 5 compiler: nothing newer may be used
        helper = function_text(self.src, "Initialize-EsFs")
        cs = helper[helper.index("@'") + 2:helper.index("\n'@")]
        cs = re.sub(r"//[^\n]*", "", cs)
        for newer in ('$"', "?.", "?[", "nameof(", "out var ", "out _", " is null", "=> ", " when (", "default;", "using static", "{ get; } ="):
            self.assertNotIn(newer, cs, newer)
        # the fallback folder is new and ours, and the temp setting is put back
        self.assertIn("New-Item -ItemType Directory -Path $tmp |", helper)
        self.assertNotIn("New-Item -ItemType Directory -Force -Path $tmp", helper)
        self.assertIn("$env:TEMP = $old[0]; $env:TMP = $old[1]", helper)

    def test_vc_runtime_is_not_run_from_temp(self):
        m = re.search(r"\$vcTmp = ([^\n]+)", self.src)
        self.assertIn("Split-Path $StateFile", m.group(1))
        self.assertNotIn("TEMP", m.group(1))
        self.assertLess(self.src.index("Protect-EsFolder (Split-Path $StateFile) -AdminOnly -Must"), m.start())
        self.assertLess(self.src.index("Assert-Signed $vcTmp"), self.src.index("Start-Process -FilePath $vcTmp"))

    @unittest.skipUnless(WIN, "Windows only")
    def test_scripts_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "p.ps1")
            with open(script, "w", encoding="ascii") as f:
                f.write("param($a, $b, $c)\nforeach ($p in $a, $b, $c) { $e = $null\n"
                        "[void][System.Management.Automation.Language.Parser]::ParseFile($p, [ref]$null, [ref]$e)\n"
                        "if ($e) { Write-Output \"$p : $e\" } }\n")
            r = ps(script, INSTALL, GUARD, COMMON)
        self.assertEqual(r.stdout.strip(), "", r.stdout + r.stderr)


START = os.path.join(ROOT, "windows", "start-server.ps1")
FAKE_COMMON = """function Invoke-EsSweep([string]$Dir, [string]$Base = '') { return 0 }
function Get-EsModsTrouble([string]$Dir, [string]$Base = '', [string]$Id = 'main') { return '' }
function Get-EsSecret([string]$Dir, [string]$Name) { return 'TEST-KEY-not-real-1234' }
"""


@unittest.skipUnless(WIN, "Windows only")
class StartScriptKey(unittest.TestCase):
    """start-server.ps1 puts the decrypted AuthKey into a temporary config in %LOCALAPPDATA%. It must be wiped
    again whichever way the script ends, and a key left there by a start that crashed is wiped at the next start.
    Runs the real script in a throw-away folder, with a made-up key and the key store replaced by a fake."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-startkey-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = os.path.join(self.tmp, "srv")
        os.makedirs(os.path.join(self.base, "EasyServer"))
        os.makedirs(os.path.join(self.base, "servers", "t1"))
        shutil.copy(START, os.path.join(self.base, "EasyServer", "start-server.ps1"))
        with open(os.path.join(self.base, "EasyServer", "easyserver-common.ps1"), "w", encoding="ascii") as f:
            f.write(FAKE_COMMON)
        with open(os.path.join(self.base, "servers", "t1", "ServerConfig.toml"), "w", encoding="ascii") as f:
            f.write('[General]\nName = "Test"\nAuthKey = ""\nPort = 30899\n')
        self.local = os.path.join(self.tmp, "local")
        self.run_cfg = os.path.join(self.local, "BeamMP-EasyServer", "ServerConfig.run.t1.toml")

    def exe(self, data):
        with open(os.path.join(self.base, "BeamMP-Server.exe"), "wb") as f:
            f.write(data)

    def start(self):
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        env["LOCALAPPDATA"] = self.local
        return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                               os.path.join(self.base, "EasyServer", "start-server.ps1"), "-Auto", "-Server", "t1"],
                              capture_output=True, text=True, timeout=120, env=env)

    def run_file(self):
        with open(self.run_cfg, encoding="utf-8") as f:
            return f.read()

    def leftover(self, line='AuthKey = "OLD-KEY-not-real-5678"', eol="\n"):
        os.makedirs(os.path.dirname(self.run_cfg), exist_ok=True)
        with open(self.run_cfg, "w", encoding="ascii", newline="") as f:
            f.write(eol.join(['[General]', 'Name = "Test"', line, 'Port = 30899', '']))

    def test_a_leftover_key_is_wiped_however_it_is_written(self):
        # the server rewrites its config when it starts: whatever quoting it (or a later version) uses, the key goes
        for line, eol in (("AuthKey = 'OLD-KEY-not-real-5678'", "\n"), ("AuthKey = OLD-KEY-not-real-5678", "\r\n"),
                          ('AuthKey="OLD-KEY-not-real-5678"', "\n"), ('AuthKey = """OLD-KEY-not-real-5678"""', "\n"),
                          ('  AuthKey   =   "OLD-KEY-not-real-5678"   # my key', "\r\n")):
            self.leftover(line, eol)
            self.start()
            text = self.run_file()
            self.assertNotIn("OLD-KEY", text, line)
            self.assertRegex(text, r'(?m)^\s*AuthKey\s*= "" # wiped', line)
            self.assertIn("Port = 30899", text)
            self.assertIn('Name = "Test"', text)

    def test_a_config_without_a_key_is_left_alone(self):
        for line in ('AuthKey = ""', "AuthKey = ''", 'AuthKey = "" # wiped by BeamMP EasyServer - key is kept encrypted',
                     "AuthKey =", '# AuthKey = "OLD-KEY-not-real-5678"'):
            self.leftover(line, "\r\n")
            with open(self.run_cfg, "rb") as f:
                before = f.read()
            self.start()
            with open(self.run_cfg, "rb") as f:
                self.assertEqual(f.read(), before, line)

    def test_key_is_wiped_when_the_server_cannot_be_started(self):
        self.exe(b"not a program")      # like an exe that antivirus broke: Start-Process throws
        r = self.start()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        text = self.run_file()
        self.assertNotIn("TEST-KEY", text)
        self.assertRegex(text, r'(?m)^AuthKey = "" # wiped')
        self.assertFalse(os.path.exists(os.path.join(self.local, "BeamMP-EasyServer", "starting.t1")))

    def stand_in_allowed(self):
        """A stand-in program named BeamMP-Server.exe would really run: a real dashboard on this PC could take it for
        a server of its own. Only on GitHub's test machines (tests/testguard.py refuses it everywhere else)."""
        if not testguard.may_start_stand_in_server():
            self.skipTest("runs a program named BeamMP-Server.exe: only on GitHub's test machines")

    def test_key_is_wiped_after_a_normal_start(self):
        # a real Windows program that exits at once (it does not understand --config) stands in for the server
        self.stand_in_allowed()
        with open(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"), "rb") as f:
            self.exe(f.read())
        r = self.start()
        self.assertIn("The server stopped", r.stdout, r.stdout + r.stderr)
        self.assertNotIn("TEST-KEY", self.run_file())

    def test_the_server_gets_the_key_and_then_it_is_wiped(self):
        """The start when everything is fine: a stand-in server (built here from a few lines of C#) keeps a copy of
        the config it was started with, rewrites the config like BeamMP does, and runs on for a moment."""
        self.stand_in_allowed()
        src = os.path.join(self.tmp, "fake.cs")
        with open(src, "w", encoding="ascii") as f:
            f.write('using System; using System.IO;\n'
                    'class P { static int Main(string[] a) { foreach (var x in a) if (x.StartsWith("--config=")) {\n'
                    '  var p = x.Substring(9).Trim((char)34);\n'
                    '  File.Copy(p, Path.Combine(Path.GetDirectoryName(p), "seen.txt"), true);\n'
                    '  File.WriteAllText(p, File.ReadAllText(p) + "# rewritten by the server" + (char)10); }\n'
                    '  System.Threading.Thread.Sleep(4000); return 0; } }\n')
        exe = os.path.join(self.base, "BeamMP-Server.exe")
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "Add-Type -TypeDefinition ([IO.File]::ReadAllText('%s')) -OutputAssembly '%s' "
                            "-OutputType ConsoleApplication" % (src, exe)], capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not os.path.exists(exe):
            self.skipTest("can't build the stand-in server here: " + (r.stderr or r.stdout)[:200])
        r = self.start()
        self.assertIn("The server stopped", r.stdout, r.stdout + r.stderr)
        with open(os.path.join(self.local, "BeamMP-EasyServer", "seen.txt"), encoding="utf-8") as f:
            self.assertIn('AuthKey = "TEST-KEY-not-real-1234"', f.read(), "the server must be started with the key")
        text = self.run_file()
        self.assertNotIn("TEST-KEY", text)
        self.assertRegex(text, r'(?m)^AuthKey = "" # wiped')
        self.assertIn("# rewritten by the server", text, "wiped after the server wrote its config, not before")
        self.assertFalse(os.path.exists(os.path.join(self.local, "BeamMP-EasyServer", "starting.t1")))

    def test_a_key_left_by_an_earlier_crash_is_wiped_when_the_exe_is_missing(self):
        self.leftover()
        self.start()
        text = self.run_file()
        self.assertNotIn("OLD-KEY", text)
        self.assertIn('Port = 30899', text)

    def test_a_key_left_by_an_earlier_crash_is_wiped_when_the_server_is_gone(self):
        self.exe(b"not a program")
        os.remove(os.path.join(self.base, "servers", "t1", "ServerConfig.toml"))
        self.leftover()
        self.start()
        self.assertNotIn("OLD-KEY", self.run_file())

    def test_wipe_runs_in_a_finally_block(self):
        src = read(START)
        self.assertRegex(src, r"(?s)try \{\s*\[IO\.File\]::WriteAllText\(\$runCfg.*Start-Process.*\} finally \{\s*if \(\$hasKey\) \{ Clear-EsRunKey \$runCfg \}")


# The three rules of the Windows mod check as they were before they were made linear-time
# (PowerShell's -match: upper/lower case does not matter). The new ones must find exactly the same.
OLD_LUA_RULES = {
    4: r'''require\s*\(?\s*["']socket''',
    6: r'''(\\x[0-9a-fA-F]{2}){80,}|(\\\d{2,3}){120,}''',
    7: r'''https?://[^\s"']+\.(exe|dll|bat|ps1|scr|msi)\b''',
}

SCANNER = r'''
param($Common, $Work)
$ErrorActionPreference = 'Stop'
. $Common
# only the built-in checks run here: nothing may be sent to VirusTotal (tests/testguard.py refuses to start this
# script without these stand-ins, which come after the line that loads the real functions)
function Invoke-EsVtRequest { throw 'Invoke-EsVtRequest: not in this test' }
function Invoke-EsVirusTotalCheck { throw 'Invoke-EsVirusTotalCheck: not in this test' }
function Check($zip) { $r = New-EsResult; Invoke-EsBuiltinCheck $zip $r; return @{ verdict = $r.Verdict; reasons = @($r.Reasons) } }
'''


@unittest.skipUnless(WIN, "Windows only")
class ModScanner(unittest.TestCase):
    """The Windows copy of the mod check (start-server.ps1, add-mods.ps1): a crafted mod must not make it run for hours."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-secscan-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_ps(self, body, timeout=300):
        script = os.path.join(self.tmp, "t.ps1")
        with open(script, "w", encoding="ascii") as f:
            f.write(SCANNER + body)
        r = ps(script, COMMON, self.tmp, timeout=timeout)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def zip(self, files):
        import zipfile
        path = os.path.join(self.tmp, "mod.zip")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in files.items():
                z.writestr(name, text)
        return path

    def test_rules_find_exactly_what_the_old_ones_found(self):
        with open(os.path.join(self.tmp, "old.json"), "w", encoding="ascii") as f:
            json.dump({str(k): v for k, v in OLD_LUA_RULES.items()}, f)
        out = self.run_ps(r'''
$old = Get-Content (Join-Path $Work 'old.json') -Raw | ConvertFrom-Json
$words = @{
    4 = @('require', 'REQUIRE', ' ', "`n", "`t", '(', '(', '"', "'", 'socket', 'Socket', 'x', '((', '')
    6 = @('\x41', '\X4f', '\x4', '\12', '\123', '\1234', '\1', 'a', '\', '7', ' ', '\x', '\xgg')
    7 = @('http://', 'https://', 'HTTP://', 'http:/', 'a', '.', '.exe', '.EXE', '.dll', '.msi', '.ps1', '.exe2', '.ex', ' ', '"', "'", '/', "`n", '_', '-', '.bat.', 'x.scr')
}
$rnd = New-Object Random 7
$res = @{ diff = @(); hits = @{} }
foreach ($k in 4, 6, 7) {
    $hits = 0
    for ($i = 0; $i -lt 2500; $i++) {
        $sb = New-Object Text.StringBuilder
        for ($j = $rnd.Next(1, 14); $j -gt 0; $j--) {
            $t = $words[$k][$rnd.Next($words[$k].Count)]
            if ($k -eq 6 -and $rnd.Next(4) -eq 0) { $t = $t * $rnd.Next(70, 130) }      # long blocks of bytes, around the limits
            [void]$sb.Append($t)
        }
        $s = $sb.ToString()
        $a = $s -match $old."$k"; $b = $Script:LuaRules[$k][0].IsMatch($s)
        if ($a) { $hits++ }
        if ($a -ne $b -and $res.diff.Count -lt 5) { $res.diff += "rule $k old=$a new=$b : $s" }
    }
    $res.hits["$k"] = $hits
}
$res.kinds = @($Script:LuaRules | ForEach-Object { $_[0].GetType().FullName + '|' + $_[0].Options + '|' + $_[0].MatchTimeout.TotalSeconds } | Sort-Object -Unique)
$res.count = $Script:LuaRules.Count
$res | ConvertTo-Json -Depth 4 -Compress
''')
        self.assertEqual(out["diff"], [])
        for k, n in out["hits"].items():
            self.assertGreater(n, 50, "rule %s: the test texts must also contain real finds" % k)
        self.assertEqual(out["count"], 9)
        self.assertEqual(out["kinds"], ["System.Text.RegularExpressions.Regex|IgnoreCase|5"], "every rule has the time limit")

    def test_crafted_text_is_checked_quickly(self):
        # each of these took the old rules minutes to hours at this size
        out = self.run_ps(r'''
$n = 2MB
$shapes = [ordered]@{
    'require + blanks' = 'require' + (' ' * $n)
    'require( repeated' = 'require(   ' * ($n / 11)
    'http://http://' = 'http://' * ($n / 7)
    'long word then http://' = ('a' * ($n / 2)) + ('http://' * ($n / 14))
    'http://a.exe.exe.' = 'http://a' + ('.exe.' * ($n / 5))
    'http://....' = 'http://' + ('.' * $n)
    'a.exe a.exe' = 'a.exe ' * ($n / 6)
    'hex block one short' = (('\x41' * 79) + 'Z') * ($n / 317)
    'decimal block one short' = (('\123' * 119) + 'Z') * ($n / 477)
    'decimal 2 and 3 digits' = '\12\123' * ($n / 7)
    'load( + blanks' = 'load(' + (' ' * $n)
}
$worst = 0; $where = ''
foreach ($name in $shapes.Keys) {
    for ($k = 0; $k -lt $Script:LuaRules.Count; $k++) {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        [void]$Script:LuaRules[$k][0].IsMatch($shapes[$name])
        if ($sw.Elapsed.TotalSeconds -gt $worst) { $worst = $sw.Elapsed.TotalSeconds; $where = "$name, rule $k" }
    }
}
@{ worst = $worst; where = $where } | ConvertTo-Json -Compress
''')
        self.assertLess(out["worst"], 3, out["where"])

    def test_a_mod_still_gets_its_warnings(self):
        lua = 'local s = REQUIRE ( "socket")\nlocal u = "HTTP://example.com/a/tool.EXE"\nos.execute("x")\n'
        fine = 'local t = require("lua/common/json")\nlocal u = "http://example.com/readme.txt .exe"\n'
        self.zip({"lua/ge/extensions/a.lua": lua, "lua/ge/extensions/fine.lua": fine, "vehicles/x/x.jbeam": "{}"})
        out = self.run_ps(r'''Check (Join-Path $Work 'mod.zip') | ConvertTo-Json -Compress''')
        self.assertEqual(out["verdict"], "warning")
        self.assertEqual(sorted(out["reasons"]), sorted(["Lua script lua/ge/extensions/a.lua " + w for w in (
            "opens network connections (socket)", "links to a program download", "runs system commands (os.execute)")]))

    def test_a_zip_full_of_lua_is_not_read_without_end(self):
        # same limit as the dashboard's own check (modscan.py): 32 MB of Lua per zip
        big = " " * (7 * 1024 * 1024)
        self.zip(dict({"lua/%d.lua" % i: big for i in range(6)}, **{"vehicles/x/x.jbeam": "{}"}))
        out = self.run_ps(r'''
$r = Check (Join-Path $Work 'mod.zip')
$r | ConvertTo-Json -Compress
''')
        self.assertEqual(out["verdict"], "warning")
        self.assertEqual(out["reasons"], ["has more Lua script than can be checked (over 32 MB)"])
        self.zip(dict({"lua/%d.lua" % i: big for i in range(4)}, **{"vehicles/x/x.jbeam": "{}"}))
        out = self.run_ps(r'''Check (Join-Path $Work 'mod.zip') | ConvertTo-Json -Compress''')
        self.assertEqual((out["verdict"], out["reasons"]), ("clean", []), "under the limit nothing changes")

    def test_an_entry_that_unpacks_to_more_than_it_says_is_not_read_whole(self):
        # the "under 8 MB" and "32 MB per zip" limits go by the size written in the zip; this entry says
        # 100 bytes and holds 40 MB (packed: 40 KB). dashboard\modscan.py calls such a file damaged too.
        import struct
        import zipfile
        real = 40 * 1024 * 1024
        path = self.zip({"lua/a.lua": 'require("socket")' + " " * (real - 17), "vehicles/x/x.jbeam": "{}"})
        with open(path, "rb") as f:
            data = f.read()
        self.assertEqual(data.count(struct.pack("<I", real)), 2, "local header and directory")
        with open(path, "wb") as f:
            f.write(data.replace(struct.pack("<I", real), struct.pack("<I", 100)))
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.getinfo("lua/a.lua").file_size, 100)
        out = self.run_ps(r"""
$sw = [Diagnostics.Stopwatch]::StartNew()
$r = Check (Join-Path $Work 'mod.zip')
$r.seconds = $sw.Elapsed.TotalSeconds
$r | ConvertTo-Json -Compress
""")
        self.assertEqual(out["verdict"], "blocked")
        self.assertEqual(out["reasons"], ["damaged or unreadable file inside: lua/a.lua"])
        self.assertLess(out["seconds"], 5)

    def test_a_rule_that_runs_too_long_gives_up_with_a_warning(self):
        # the safety net behind the linear rules: shown with a rule that is slow on purpose
        self.zip({"lua/a.lua": "a" * 40 + "!", "lua/b.lua": 'require("socket")', "vehicles/x/x.jbeam": "{}"})
        out = self.run_ps(r'''
$Script:LuaRules[0][0] = New-Object Text.RegularExpressions.Regex('^(a+)+$', 'IgnoreCase', [TimeSpan]::FromMilliseconds(200))
Check (Join-Path $Work 'mod.zip') | ConvertTo-Json -Compress
''')
        self.assertEqual(out["verdict"], "warning", "not 'blocked': the file is not damaged")
        self.assertEqual(sorted(out["reasons"]), ["Lua script lua/a.lua took too long to check",
                                                  "Lua script lua/b.lua opens network connections (socket)"])

    def test_source_says_so(self):
        src = read(COMMON)
        self.assertNotIn(r"\s*\(?\s*", src.split("$Script:LuaRules = @(")[1], "two runs of blanks next to each other: hours on a crafted file")
        self.assertIn("[TimeSpan]::FromSeconds(5)", src)
        self.assertIn("catch [Text.RegularExpressions.RegexMatchTimeoutException]", src)
        self.assertNotIn("$code -match", src)
        self.assertNotIn("ReadToEnd", src, "reads what the file unpacks to, not what the zip says its size is")


# Fakes for everything guard.ps1 would ask Windows: who listens where, and the firewall.
GUARD_FAKES = r'''
param($Guard, $Data)
$ErrorActionPreference = 'Stop'
$names = @{ 100 = 'BeamMP-Server'; 200 = 'svchost'; 300 = 'python'; 400 = 'wireguard' }
function Get-NetTCPConnection { param($State, $ErrorAction)
    foreach ($x in @(30814, 100), @(30815, 300), @(3389, 200), @(30900, 100), @(30900, 300), @(51820, 100), @(31000, 100)) {
        [pscustomobject]@{ LocalPort = $x[0]; OwningProcess = $x[1]; State = 'Listen' } } }
function Get-NetUDPEndpoint { param($ErrorAction)
    foreach ($x in @(30814, 100), @(3389, 200), @(51820, 400), @(31000, 100), @(40000, 100)) {
        [pscustomobject]@{ LocalPort = $x[0]; OwningProcess = $x[1] } } }
function Get-Process { param($Id, $ErrorAction)
    if (-not $names.ContainsKey([int]$Id)) { throw 'no such process' }
    [pscustomobject]@{ ProcessName = $names[[int]$Id] } }
$global:EsTestRules = @()
function Get-NetFirewallRule { param($DisplayName, $ErrorAction) }
function Remove-NetFirewallRule { param($ErrorAction) }
function New-NetFirewallRule { param($DisplayName, $Description, $Direction, $Action, $Protocol, $LocalPort, $RemoteAddress, $Profile)
    $global:EsTestRules += @{ proto = $Protocol; action = $Action; ports = @($LocalPort); ips = @($RemoteAddress) } }
& $Guard -DataDir $Data
ConvertTo-Json -Depth 4 -Compress @{ rules = @($global:EsTestRules) }
'''


@unittest.skipUnless(WIN, "Windows only")
class GuardPorts(unittest.TestCase):
    """The task that runs as SYSTEM only blocks ports a BeamMP server really listens on."""

    def guard(self, text):
        tmp = tempfile.mkdtemp(prefix="es-secguard-")
        self.addCleanup(shutil.rmtree, tmp, True)
        data = os.path.join(tmp, "data")
        os.makedirs(data)
        copy = os.path.join(tmp, "guard.ps1")           # a copy: the script writes its status file next to itself
        shutil.copy(GUARD, copy)
        with open(os.path.join(data, "guard-block.txt"), "w", encoding="ascii") as f:
            f.write(text)
        wrap = os.path.join(tmp, "wrap.ps1")
        with open(wrap, "w", encoding="ascii") as f:
            f.write(GUARD_FAKES)
        r = ps(wrap, copy, data)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(os.path.join(tmp, "guard-status.txt")), "the task still reports that it ran")
        return json.loads(r.stdout.strip().splitlines()[-1])["rules"]

    def test_game_ports_are_blocked_for_the_listed_addresses(self):
        rules = self.guard("ports=30814,31000\n45.33.32.156\n84.2.40.11\n")
        self.assertEqual(sorted(r["proto"] for r in rules), ["TCP", "UDP"])
        for r in rules:
            self.assertEqual(r["action"], "Block")
            self.assertEqual(r["ports"], [30814, 31000])
            self.assertEqual(sorted(r["ips"]), ["45.33.32.156", "84.2.40.11"])

    def test_other_services_ports_are_dropped(self):
        # 3389 remote desktop, 30815 the dashboard itself, 30900 shared with another program,
        # 51820 another program's UDP service, 40000 nothing on TCP, 5985 nothing at all
        rules = self.guard("ports=3389,5985,30814,30815,30900,40000,51820\n45.33.32.156\n")
        self.assertEqual(len(rules), 2)
        for r in rules:
            self.assertEqual(r["ports"], [30814])

    def test_only_foreign_ports_means_no_rule_at_all(self):
        self.assertEqual(self.guard("ports=3389,5985\n45.33.32.156\n"), [])

    def test_cannot_list_listeners_means_no_rule(self):
        # if Windows gives only the TCP list, a port another program uses on UDP must not pass
        global GUARD_FAKES
        keep = GUARD_FAKES
        GUARD_FAKES = keep.replace("function Get-NetUDPEndpoint { param($ErrorAction)", "function Get-NetUDPEndpoint { param($ErrorAction)\n    throw 'no access'")
        self.assertNotEqual(GUARD_FAKES, keep)
        try:
            self.assertEqual(self.guard("ports=30814,51820\n45.33.32.156\n"), [])
        finally:
            GUARD_FAKES = keep

    def test_udp_only_listener_is_not_a_game_port(self):
        # a UDP row that happens to carry a "State" column must not count as a TCP listener
        global GUARD_FAKES
        keep = GUARD_FAKES
        GUARD_FAKES = keep.replace("[pscustomobject]@{ LocalPort = $x[0]; OwningProcess = $x[1] } } }",
                                   "[pscustomobject]@{ LocalPort = $x[0]; OwningProcess = $x[1]; State = 'x' } } }")
        self.assertNotEqual(GUARD_FAKES, keep)
        try:
            rules = self.guard("ports=30814,40000\n45.33.32.156\n")
        finally:
            GUARD_FAKES = keep
        self.assertEqual(len(rules), 2)
        for r in rules:
            self.assertEqual(r["ports"], [30814])

    def test_source_says_so(self):
        src = read(GUARD)
        self.assertIn("Where-Object { Test-GamePort $_ }", src)
        t = function_text(src, "Test-GamePort")
        self.assertIn("'BeamMP-Server'", t)
        self.assertIn("Get-NetTCPConnection -State Listen -ErrorAction Stop", t)
        self.assertIn("Get-NetUDPEndpoint -ErrorAction Stop", t)


@unittest.skipUnless(WIN, "Windows only")
class ModsFolderStartCheck(unittest.TestCase):
    """Get-EsModsTrouble (easyserver-common.ps1): start-server.ps1 and add-mods.ps1 run without the dashboard, so they
    must refuse a mods folder on another drive that isn't the one EasyServer made (the secret word of the record)."""
    TOKEN = "0123456789abcdef0123456789abcdef"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-modsstart-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.srv = os.path.join(self.tmp, "srv")
        self.store = os.path.join(self.tmp, "drive", "EasyServer mods", "main")

    def layout(self, rec_name="mods-folder-main.json", mark=True, rec=True, folder=None):
        folder = folder or self.srv
        os.makedirs(os.path.join(folder, "Resources"))
        os.makedirs(os.path.join(self.srv, "EasyServer", "data"))
        os.makedirs(os.path.join(self.store, "Client"))
        if mark:
            with open(os.path.join(self.store, "easyserver-mods.json"), "w", encoding="ascii") as f:
                json.dump({"token": self.TOKEN}, f)
        if rec:
            with open(os.path.join(self.srv, "EasyServer", "data", rec_name), "w", encoding="ascii") as f:
                json.dump({"dir": self.store, "token": self.TOKEN, "job": None, "left": []}, f)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(folder, "Resources", "Client"),
                            os.path.join(self.store, "Client")], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def trouble(self, args="(Join-Path $Work 'srv')"):
        script = os.path.join(self.tmp, "t.ps1")
        with open(script, "w", encoding="ascii") as f:
            f.write(SCANNER + "\n@{ trouble = [string](Get-EsModsTrouble %s) } | ConvertTo-Json -Compress\n" % args)
        r = ps(script, COMMON, self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])["trouble"]

    def test_the_folder_that_easyserver_made_passes(self):
        self.layout()
        self.assertEqual(self.trouble(), "")

    def test_another_word_in_the_folder_is_refused(self):
        self.layout()
        with open(os.path.join(self.store, "easyserver-mods.json"), "w", encoding="ascii") as f:
            json.dump({"token": "f" * 32}, f)
        self.assertIn("not the one EasyServer made", self.trouble())

    def test_a_folder_that_somebody_put_in_its_place_is_refused(self):
        # another account renames the folder the owner picked and makes one of the same name with its own mods
        self.layout()
        os.rename(os.path.join(self.tmp, "drive"), os.path.join(self.tmp, "drive-renamed"))
        os.makedirs(os.path.join(self.store, "Client"))
        self.assertIn("not the one EasyServer made", self.trouble())

    def test_a_missing_word_file_is_refused(self):
        self.layout(mark=False)
        self.assertIn("not the one EasyServer made", self.trouble())

    def test_a_link_made_by_hand_is_left_alone(self):
        self.layout(rec=False, mark=False)
        self.assertEqual(self.trouble(), "")

    def test_a_server_that_is_not_the_main_one(self):
        x1 = os.path.join(self.srv, "servers", "x1")
        self.layout(rec_name="mods-folder-x1.json", folder=x1)
        self.assertEqual(self.trouble("(Join-Path $Work 'srv\\servers\\x1') (Join-Path $Work 'srv') 'x1'"), "")
        os.remove(os.path.join(self.store, "easyserver-mods.json"))
        self.assertIn("not the one EasyServer made", self.trouble("(Join-Path $Work 'srv\\servers\\x1') (Join-Path $Work 'srv') 'x1'"))

    def test_a_drive_that_is_gone_is_said_first(self):
        self.layout()
        shutil.rmtree(os.path.join(self.tmp, "drive"))
        self.assertIn("not there now", self.trouble())

    def test_the_scripts_ask_with_their_folders(self):
        self.assertIn("Get-EsModsTrouble $Dir $Base $Server", read(START))
        self.assertIn("Get-EsModsTrouble $Dir", read(os.path.join(ROOT, "windows", "add-mods.ps1")))


if __name__ == "__main__":
    unittest.main()
