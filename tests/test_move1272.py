"""1.27.2, Windows installer: choose the folder of the server, and move an existing server to another drive.

The installer can't be run in a test, so its functions are cut out of install.ps1 and run on throw-away folders
(as test_sec_windows.py does). Everything outside those folders is a fake: processes, scheduled tasks, firewall,
shortcuts, the ProgramData folder. The window and the order of the steps are checked by reading the script.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import json
import os
import shutil
import sys
import tempfile
import unittest

import test_sec_windows as sec

INSTALL = sec.INSTALL
WIN = sys.platform == "win32"

LOADER = r'''
$ErrorActionPreference = 'Stop'
$e = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Install, [ref]$null, [ref]$e)
if ($e) { throw "install.ps1 does not parse: $e" }
$want = 'Initialize-EsFs', 'Remove-EsTree', 'Get-EsTrusted', 'Show-EsForeign', 'Get-InstallDir', 'Get-EsFullDir', 'Test-EsInstall', 'Get-EsDrive',
        'Format-EsSize', 'Get-EsFreeText', 'Get-EsPickedDir', 'Convert-EsPath', 'Write-EsFile', 'Save-EsMove', 'Read-EsMove', 'Get-EsMoveProblem', 'Get-EsTree',
        'Get-EsMovePlan', 'Get-EsOwnPrograms', 'Stop-EsForMove', 'New-EsCopyFolder', 'Test-EsHalfCopy', 'Remove-EsHalfCopy', 'Copy-EsServer', 'Repair-EsPaths',
        'Move-EsTask', 'Move-EsFirewall', 'Move-EsShortcuts', 'Set-EsPlace', 'Get-EsPlaceInUse', 'Complete-EsMove', 'Move-EsServer', 'Update-EsConfig', 'Clear-EsOldCopy',
        'Set-EsLinkRights', 'Get-EsUnpluggedProblem'
$real = @{}
foreach ($f in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
    if ($want -contains $f.Name) { . ([scriptblock]::Create($f.Extent.Text)); $real[$f.Name] = (Get-Item "function:$($f.Name)").ScriptBlock }
}
if ($real.Count -ne $want.Count) { throw 'a function of the installer is missing' }

# ---- fakes: nothing below reaches the real PC ----
$script:Log = New-Object System.Collections.Generic.List[string]
$script:Procs = @(); $script:Tasks = @{}; $script:Rules = @(); $script:Links = @{}; $script:Answer = ''; $script:Asked = 0
function Step($t) { }
function Ok($t) { }
function Warn($t) { $script:Log.Add("warn $t") }
function Get-CimInstance { return $script:Procs }
function Stop-Process { $script:Log.Add('stop window') }
function Stop-Dashboard { $script:Log.Add('stop dashboard') }
function Stop-Tunnel($dir) { $script:Log.Add('stop tunnel') }
function Stop-OwnServer($dir) { $script:Log.Add('stop server'); $script:Procs = @() }
function Start-EsStopped { $script:Log.Add('start again') }
function Get-ScheduledTask { param($TaskName, $ErrorAction) return $script:Tasks[$TaskName] }
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory) return [pscustomobject]@{ Execute = $Execute; Arguments = $Argument; WorkingDirectory = $WorkingDirectory } }
function Set-ScheduledTask { param($TaskName, $Action, $ErrorAction) $script:Tasks[$TaskName].Actions = @($Action) }
function Get-NetFirewallRule { param($DisplayName, $ErrorAction) return $script:Rules }
function New-NetFirewallRule { param($DisplayName, $Direction, $Program, $Action, $Profile) $script:Rules += [pscustomobject]@{ Program = $Program } }
function Remove-NetFirewallRule { param([Parameter(ValueFromPipeline = $true)]$Rule) process { $script:Rules = @($script:Rules | Where-Object { $_ -ne $Rule }) } }
function Get-EsShortcutFolders { return @("$Work\desk") }
function Open-EsShortcut($file) { return $script:Links[(Split-Path $file -Leaf)] }
function Read-Host($text) { $script:Asked++; return $script:Answer }
# (the real one is tested in test_sec_windows.py; here it would lock the test user out of the fake ProgramData folder)
function Protect-EsFolder([string]$dir, [switch]$AdminOnly, [switch]$Must) { $script:Log.Add("protect $(Split-Path $dir -Leaf)") }
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
function Get-EsCopySddl { return "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;$me)" }
function Get-EsCopySids { return @('S-1-5-18', 'S-1-5-32-544', $me) }

Initialize-EsFs
$Work = [EsFs]::RealPath($Work)         # the temp folder can be a short 8.3 name
$env:ProgramData = "$Work\pd"; $env:USERPROFILE = "$Work\people\me"; $env:PUBLIC = "$Work\people\public"
$StateFile = "$Work\pd\es\install-dir.txt"; $MoveFile = "$Work\pd\es\move.json"; $MoveSign = 'easyserver-move.txt'
$DefaultDir = "$Work\standard"; $TaskName = 'auto'; $DashTask = 'dash'; $GuardTask = 'guard'; $FwPrefix = 'fw'
New-Item -ItemType Directory -Force -Path "$Work\pd\es", "$Work\desk", "$Work\people\me" | Out-Null
$from = "$Work\old-" + [char]0xE1; $to = "$Work\drive\server"; $mods = "$Work\mods"

function Put($path, $text) {
    New-Item -ItemType Directory -Force -Path (Split-Path $path) | Out-Null
    [IO.File]::WriteAllText($path, $text)
}
function Json-Path($p) { return $p.Replace('\', '\\') }
# a server as EasyServer leaves it, and what Windows knows about it. -Plain: without links
function New-Server([switch]$Plain, [switch]$NoData) {
    Remove-EsTree $from; Remove-EsTree "$Work\drive"
    $script:EsForeign = New-Object System.Collections.Generic.List[string]
    $script:Log.Clear(); $script:Asked = 0; $script:Answer = ''
    Put "$from\ServerConfig.toml" "[General]`r`nName = `"Mine`"`r`nPort = 30814`r`nDescription = `"my own text`"`r`n"
    Put "$from\BeamMP-Server.exe" 'not a program'
    Put "$from\EasyServer\empty.txt" ''
    Put "$from\EasyServer\data\dashboard.json" ('{"copy": "' + (Json-Path "$from\My copies") + '", "text": "see ' + (Json-Path $from) + '", "other": "' + (Json-Path "$from-2\x") + '"}')
    Put "$from\EasyServer\data\py.json" ('{"dir": "' + (Json-Path $from).ToUpperInvariant().Replace([string][char]0xC1, '\u00e1') + '"}')
    $bytes = New-Object byte[] 2100001
    (New-Object Random 5).NextBytes($bytes)
    [IO.File]::WriteAllBytes("$from\EasyServer\secrets.dat", $bytes)
    Put "$from\Resources\Client-disabled\off.zip" 'a mod that is off'
    Put "$from\EasyServer\data\players.db" 'players'
    [IO.File]::SetLastWriteTimeUtc("$from\EasyServer\data\players.db", [DateTime]'2024-02-03 04:05:06')
    [IO.File]::SetAttributes("$from\EasyServer\data\players.db", 'ReadOnly')
    if ($Plain) { Put "$from\Resources\Client\m.zip" 'a mod' }
    else {
        Put "$mods\m.zip" 'a mod on another drive'
        Put "$from\shared\s.zip" 'a mod in the server folder'
        New-Item -ItemType Directory -Force -Path "$from\servers\two\Resources", "$from\Resources\Server" | Out-Null
        [EsFs]::MakeJunction("$from\Resources\Client", $mods)
        [EsFs]::MakeJunction("$from\servers\two\Resources\Client", "$from\shared")
        [EsFs]::MakeJunction("$from\EasyServer\data\elsewhere", $mods)
    }
    if ($NoData) { Remove-EsTree "$from\EasyServer\data" }          # installed without the web dashboard
    [IO.File]::WriteAllText($StateFile, "$from`r`n", [Text.Encoding]::Default)
    Remove-Item -LiteralPath $MoveFile -Force -ErrorAction SilentlyContinue
    $script:Tasks = @{}
    foreach ($t in 'auto', 'dash') {
        $a = [pscustomobject]@{ Execute = "$from\EasyServer\python\p.exe"; Arguments = "`"$from\EasyServer\dashboard\d.py`" -x"; WorkingDirectory = "$from\EasyServer" }
        $script:Tasks[$t] = [pscustomobject]@{ Actions = @($a) }
    }
    $script:Tasks['guard'] = [pscustomobject]@{ Actions = @([pscustomobject]@{ Execute = 'p.exe'; Arguments = "-File `"$Work\pd\g.ps1`" -DataDir `"$from\EasyServer\data`""; WorkingDirectory = $null }) }
    $script:Rules = @([pscustomobject]@{ Program = "$from\BeamMP-Server.exe" })
    Put "$Work\desk\a.lnk" 'x'; Put "$Work\desk\b.lnk" 'x'
    $script:Links = @{}
    foreach ($n in 'a.lnk', 'b.lnk') {
        $l = [pscustomobject]@{ TargetPath = $from; Arguments = ''; WorkingDirectory = ''; IconLocation = "$from\BeamMP-Server.exe,0" }
        $l | Add-Member ScriptMethod Save { $script:Log.Add('shortcut saved') }
        $script:Links[$n] = $l
    }
    $script:Links['b.lnk'].TargetPath = "$from-2\game.exe"; $script:Links['b.lnk'].IconLocation = ',0'
    $script:Procs = @([pscustomobject]@{ Name = 'BeamMP-Server.exe'; ExecutablePath = "$from\BeamMP-Server.exe"; CommandLine = ''; ProcessId = 1 })
}
# does everything outside the folder name this one?
function Test-Place($dir) {
    $d = $script:Tasks['dash'].Actions[0]
    return ((Get-InstallDir) -eq $dir -and $d.Execute -eq "$dir\EasyServer\python\p.exe" -and $d.Arguments -eq "`"$dir\EasyServer\dashboard\d.py`" -x" -and
            $d.WorkingDirectory -eq "$dir\EasyServer" -and $script:Tasks['auto'].Actions[0].Execute -eq $d.Execute -and
            $script:Tasks['guard'].Actions[0].Arguments -eq "-File `"$Work\pd\g.ps1`" -DataDir `"$dir\EasyServer\data`"" -and
            $script:Rules.Count -eq 1 -and $script:Rules[0].Program -eq "$dir\BeamMP-Server.exe" -and
            $script:Links['a.lnk'].TargetPath -eq $dir -and $script:Links['a.lnk'].IconLocation -eq "$dir\BeamMP-Server.exe,0" -and
            $script:Links['b.lnk'].TargetPath -eq "$from-2\game.exe")
}
function Get-Target($link) { $h = [EsFs]::Open($link, $true, 0); try { if ([EsFs]::IsNameLink($h)) { return [EsFs]::Target($h, (Split-Path $link)) } } finally { $h.Dispose() }; return '' }
function Get-Step { $m = Read-EsMove; if ($m) { return $m.step }; return '' }
function Clean($text) { return ("$text".Replace($from, 'FROM').Replace($to, 'TO').Replace($Work, 'WORK') -replace '[^\x20-\x7e]', '?') }
function Reset-Functions { foreach ($n in $real.Keys) { Set-Item "function:script:$n" $real[$n] } }
'''


@unittest.skipUnless(WIN, "Windows only")
class Move(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-move-")
        self.addCleanup(self.cleanup)

    def cleanup(self):
        # junctions first, so nothing is ever deleted through one
        for base, dirs, files in os.walk(self.tmp):
            for d in list(dirs):
                p = os.path.join(base, d)
                try:
                    os.readlink(p)
                except OSError:
                    continue
                os.rmdir(p)
                dirs.remove(d)
            for f in files:
                os.chmod(os.path.join(base, f), 0o600)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_ps(self, body):
        script = os.path.join(self.tmp, "t.ps1")
        with open(script, "w", encoding="ascii") as f:
            f.write("param($Install, $Work)\n" + LOADER + body)
        work = os.path.join(self.tmp, "w")
        os.makedirs(work, exist_ok=True)
        r = sec.ps(script, INSTALL, work, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_folder_checks(self):
        out = self.run_ps(r'''
New-Server
$before = (Get-EsTree $from) -join '|'
Put "$Work\full\x.txt" 'x'
New-Item -ItemType Directory -Force -Path "$Work\nothing" | Out-Null
[EsFs]::MakeJunction("$Work\jump", "$Work\nothing")
function Try-Dir($dir) { return (Clean (Get-EsMoveProblem $from (Get-EsFullDir $dir))) }
$env:OneDrive = "$Work\OneDrive"
$r = [ordered]@{
    new = Try-Dir $to; empty = Try-Dir "$Work\nothing"; slashes = Try-Dir ($to.Replace('\', '/') + '/')
    full = Try-Dir "$Work\full"; inside = Try-Dir "$from\new"; around = Try-Dir $Work; root = Try-Dir ($Work.Substring(0, 3))
    windows = Try-Dir "$env:SystemRoot\x"; programs = Try-Dir "$env:ProgramFiles\x"; pd = Try-Dir "$Work\pd\x"; me = Try-Dir "$Work\people\me"
    profiles = Try-Dir "$Work\people"; in_me = Try-Dir "$Work\people\me\server"; unc = Try-Dir '\\box\share\server'; rel = Try-Dir 'server'; none = Try-Dir ''
    file = Try-Dir "$Work\full\x.txt"; link = Try-Dir "$Work\jump"; below_link = Try-Dir "$Work\jump\server"; marks = Try-Dir "$Work\a[1]"
    onedrive = Try-Dir "$Work\OneDrive\server"; onedrive_self = Try-Dir "$Work\OneDrive"; near = Try-Dir "$Work\OneDrive2\server"
}
foreach ($d in @('network', 'Network', 'NTFS'), @('missing', 'NoRootDirectory', ''), @('cd', 'CDRom', 'NTFS'), @('fat', 'Fixed', 'exFAT'), @('usb', 'Removable', 'NTFS')) {
    $fake = @{ Type = $d[1]; Format = $d[2]; Free = [long]1TB }
    function Get-EsDrive($dir) { return $fake }
    $r[$d[0]] = Try-Dir $to
}
$fake = @{ Type = 'Fixed'; Format = 'NTFS'; Free = [long]1MB }
$tree = Get-EsTree $from -Running
$r.small = Clean (Get-EsMovePlan $tree $from $to).Problem
$fake.Free = [long]1TB
$r.plan = Clean (Get-EsMovePlan $tree $from $to).Problem
$r.long = Clean (Get-EsMovePlan $tree $from ("$Work\" + ('n' * 240))).Problem
$r.share = Clean (Get-EsMovePlan @('L|\\box\mods|Resources\Client') $from $to).Problem
Save-EsMove 'old' $from "$Work\x"
$r.second = Try-Dir $to
$r.same = ($before -eq ((Get-EsTree $from) -join '|') -and -not (Test-Path $to) -and -not $script:Log.Count)
$r | ConvertTo-Json -Compress
''')
        for k in ("new", "empty", "slashes", "in_me", "usb", "plan", "near"):
            self.assertEqual(out[k], "", k)
        for k, word in (("full", "already something"), ("inside", "not inside your server folder"), ("around", "is inside that folder"),
                        ("root", "not the whole drive"), ("windows", "belongs to Windows"), ("programs", "belongs to Windows"),
                        ("pd", "belongs to Windows"), ("me", "folder of a Windows user"), ("profiles", "folder of a Windows user"),
                        ("unc", "network folder"), ("rel", "full path"), ("none", "full path"), ("file", "is a file"),
                        ("link", "is a link to"), ("below_link", "is a link to"), ("marks", "without the characters"),
                        ("onedrive", "OneDrive"), ("onedrive_self", "OneDrive"),
                        ("network", "network drive"), ("missing", "There is no drive"), ("cd", "can't hold the server"), ("fat", "exFAT"),
                        ("small", "Not enough free space"), ("long", "too long"), ("share", "Put the mods back"),
                        ("second", "old copy from your last move")):
            self.assertIn(word, out[k], k)
        self.assertTrue(out["same"], "a check changes nothing")

    def test_good_move(self):
        out = self.run_ps(r'''
New-Server
$tree = (Get-EsTree $from) -join '|'
Move-EsServer $from $to
$bad = @()
foreach ($n in 'ServerConfig.toml', 'BeamMP-Server.exe', 'EasyServer\empty.txt', 'EasyServer\secrets.dat', 'EasyServer\data\players.db', 'Resources\Client-disabled\off.zip', 'shared\s.zip') {
    if ((Get-FileHash "$from\$n").Hash -ne (Get-FileHash "$to\$n").Hash -or (Get-Item "$from\$n").LastWriteTimeUtc -ne (Get-Item "$to\$n").LastWriteTimeUtc) { $bad += $n }
}
$j = [IO.File]::ReadAllText("$to\EasyServer\data\dashboard.json") | ConvertFrom-Json
[ordered]@{
    bad = @($bad); place = (Test-Place $to); step = (Get-Step); old_same = ($tree -eq ((Get-EsTree $from) -join '|'))
    readonly = (Get-Item "$to\EasyServer\data\players.db").IsReadOnly
    client = ((Get-Target "$to\Resources\Client") -eq $mods); two = ((Get-Target "$to\servers\two\Resources\Client") -eq "$to\shared")
    left = (Test-Path "$to\EasyServer\data\elsewhere"); sign = (Test-Path "$to\$MoveSign"); mods = @(Get-ChildItem $mods).Count
    copy = ($j.copy -eq "$to\My copies"); text = ($j.text -eq "see $from"); other = ($j.other -eq "$from-2\x")
    py = (([IO.File]::ReadAllText("$to\EasyServer\data\py.json") | ConvertFrom-Json).dir -eq $to)
    old_json = ([IO.File]::ReadAllText("$from\EasyServer\data\dashboard.json").Contains((Json-Path "$from\My copies")))
    main = $script:EsRan.Main; extra = $script:EsRan.Extra; log = @($script:Log | ForEach-Object { Clean $_ })
} | ConvertTo-Json -Depth 4 -Compress
''')
        self.assertEqual(out["bad"], [], "contents and times")
        for k in ("place", "old_same", "readonly", "client", "two", "copy", "text", "other", "py", "old_json", "main"):
            self.assertTrue(out[k], k)
        for k in ("left", "sign", "extra"):
            self.assertFalse(out[k], k)
        self.assertEqual((out["step"], out["mods"]), ("old", 1))
        log = out["log"]
        self.assertIn("warn Not taken along, because it is a link: EasyServer\\data\\elsewhere", log)
        self.assertLess(log.index("stop dashboard"), log.index("stop server"), "the dashboard would start it again")
        self.assertIn("protect server", log)
        self.assertNotIn("start again", log, "the installer starts the new one")

    def test_a_failure_at_any_step_leaves_the_old_server(self):
        out = self.run_ps(r'''
$cases = [ordered]@{
    full       = { Put "$to\x.txt" 'x' }
    updating   = { $script:Procs = @([pscustomobject]@{ Name = 'p.exe'; ExecutablePath = "$from\EasyServer\python\p.exe"; CommandLine = 'p x\data\selfupdate\runner.py'; ProcessId = 2 }) }
    record     = { function Save-EsMove { throw 'boom' } }
    folder     = { function New-EsCopyFolder { throw 'boom' } }
    copy       = { function Copy-EsServer($a, $b) { [IO.File]::WriteAllText("$b\half.txt", 'x'); [EsFs]::MakeJunction("$b\jump", $mods); throw 'boom' } }
    changed    = { function Get-EsTree { $script:N++; $l = & $real['Get-EsTree'] @args; if ($script:N -eq 2) { $l += 'F|1|1|new.txt' }; return ,$l } }
    repair     = { function Repair-EsPaths { throw 'boom' } }
    started    = { function Repair-EsPaths { $script:Procs = @([pscustomobject]@{ Name = 'BeamMP-Server.exe'; ExecutablePath = "$from\BeamMP-Server.exe"; CommandLine = ''; ProcessId = 3 }) } }
    task       = { function Move-EsTask { $script:N++; if ($script:N -eq 2) { throw 'boom' }; & $real['Move-EsTask'] @args } }
    firewall   = { function Move-EsFirewall { $script:N++; if ($script:N -eq 1) { throw 'boom' }; & $real['Move-EsFirewall'] @args } }
    last       = { function Save-EsMove($a, $b, $c) { if ($a -eq 'old') { throw 'boom' }; & $real['Save-EsMove'] $a $b $c } }
}
$r = [ordered]@{}
foreach ($case in $cases.Keys) {
    New-Server
    $tree = (Get-EsTree $from) -join '|'
    $script:N = 0; $script:EsRan = $null
    . $cases[$case]
    $why = ''
    try { Move-EsServer $from $to } catch { $why = $_.Exception.Message }
    Reset-Functions
    $left = @(); if ([IO.Directory]::Exists($to)) { $left = @([IO.Directory]::GetFileSystemEntries($to) | ForEach-Object { [IO.Path]::GetFileName($_) }) }
    $r[$case] = [ordered]@{ why = (Clean $why); place = (Test-Place $from); same = ($tree -eq ((Get-EsTree $from) -join '|')); step = (Get-Step)
                         to = $left; again = $script:Log.Contains('start again'); mods = (Test-Path "$mods\m.zip") }
}
$r | ConvertTo-Json -Depth 4 -Compress
''')
        self.assertEqual(len(out), 11)
        for name, r in out.items():
            with self.subTest(name):
                self.assertIn("The server was not moved", r["why"])
                self.assertIn("it is still in FROM", r["why"])
                self.assertTrue(r["place"], "tasks, firewall, shortcuts and install-dir.txt name the old folder")
                self.assertTrue(r["same"], "the old folder is untouched")
                self.assertTrue(r["mods"], "nothing was deleted through a link")
                self.assertEqual(r["to"], ["x.txt"] if name == "full" else [], "the half copy is gone")
                self.assertEqual(r["step"], "")
                self.assertTrue(r["again"])
        self.assertIn("already something", out["full"]["why"])
        self.assertIn("updating itself", out["updating"]["why"])
        self.assertIn("Something changed files", out["changed"]["why"])
        self.assertIn("Something was started", out["started"]["why"])

    def test_after_a_power_cut(self):
        out = self.run_ps(r'''
$r = [ordered]@{}
New-Server -Plain
# in the middle of the copy
Save-EsMove 'copy' $from $to
New-EsCopyFolder $to $from
Put "$to\EasyServer\half.txt" 'x'
Complete-EsMove
$r.copy_place = Test-Place $from; $r.copy_ours = Test-EsHalfCopy $to $from; $r.copy_refused = Clean (Get-EsMoveProblem $from "$Work\other")
$r.not_ours = (Test-EsHalfCopy $to "$Work\someone") -or (Test-EsHalfCopy $mods $from)
$r.copy_gone = (Remove-EsHalfCopy $to $from) -and -not (Test-Path $to)
# in the middle of the switch: install-dir.txt is new, the dashboard still starts from the old folder
New-Server -Plain
Save-EsMove 'switch' $from $to
New-EsCopyFolder $to $from
Write-EsFile $StateFile ([Text.Encoding]::Default.GetBytes("$to`r`n"))
Complete-EsMove
$r.back_place = Test-Place $from; $r.back_step = Get-Step
[void](Remove-EsHalfCopy $to $from)
# a moment later: the dashboard starts from the new folder already
New-Server -Plain
Save-EsMove 'switch' $from $to
New-EsCopyFolder $to $from
Write-EsFile $StateFile ([Text.Encoding]::Default.GetBytes("$to`r`n"))
Move-EsTask 'dash' $from $to
Complete-EsMove
$r.on_place = Test-Place $to; $r.on_step = Get-Step; $r.on_sign = Test-Path "$to\$MoveSign"
$r.in_use = Test-EsHalfCopy $to $from
# the new drive is unplugged: never fall back to another folder
Remove-EsTree $to
try { Complete-EsMove; $r.unplugged = '' } catch { $r.unplugged = Clean $_.Exception.Message }
$r | ConvertTo-Json -Compress
''')
        for k in ("copy_place", "copy_ours", "copy_gone", "back_place", "on_place"):
            self.assertTrue(out[k], k)
        for k in ("not_ours", "on_sign", "in_use"):
            self.assertFalse(out[k], k)
        self.assertIn("half copy", out["copy_refused"])
        self.assertEqual((out["back_step"], out["on_step"]), ("copy", "old"))
        self.assertIn("Connect its drive", out["unplugged"])

    def test_old_copy_goes_only_after_a_yes(self):
        out = self.run_ps(r'''
$r = [ordered]@{}
New-Server
Move-EsServer $from $to
$tree = (Get-EsTree $from) -join '|'
$run = @([pscustomobject]@{ Name = 'BeamMP-Server.exe'; ExecutablePath = "$to\BeamMP-Server.exe"; CommandLine = ''; ProcessId = 4 })
$script:Answer = 'y'
Clear-EsOldCopy
$r.not_running = ($script:Asked -eq 0 -and $tree -eq ((Get-EsTree $from) -join '|'))
$script:Procs = $run
foreach ($a in '', 'n', 'maybe') { $script:Answer = $a; Clear-EsOldCopy }
$r.no = ($script:Asked -eq 3 -and $tree -eq ((Get-EsTree $from) -join '|') -and (Get-Step) -eq 'old')
# made or changed since the move: stays, and so does what was not taken along
Put "$from\new\mine.txt" 'new'
[IO.File]::AppendAllText("$from\ServerConfig.toml", '# changed')
$script:Answer = 'y'
Clear-EsOldCopy
$r.stays = @((Get-EsTree $from) | Where-Object { $_ -notlike 'D|*' } | ForEach-Object { $_.Split('|')[-1] } | Sort-Object)
$r.mods = (Test-Path "$mods\m.zip"); $r.new_ok = (Test-Path "$to\EasyServer\secrets.dat") -and (Test-Path "$to\shared\s.zip"); $r.step = Get-Step
# a server without anything special goes completely
New-Server -Plain
Move-EsServer $from $to
$script:Procs = $run; $script:Answer = 'Y'
Clear-EsOldCopy
$r.all = -not (Test-Path $from); $r.after = Test-Place $to
$script:Asked = 0; Clear-EsOldCopy; $r.again = $script:Asked
$r | ConvertTo-Json -Compress
''')
        for k in ("not_running", "no", "mods", "new_ok", "all", "after"):
            self.assertTrue(out[k], k)
        self.assertEqual(out["stays"], ["EasyServer\\data\\elsewhere", "new\\mine.txt", "ServerConfig.toml"])
        self.assertEqual((out["step"], out["again"]), ("", 0))

    def test_a_server_without_the_dashboard_can_be_moved(self):
        # EasyServer\\data is made by the dashboard's part of the installer: without that part the list of copied files has no folder
        out = self.run_ps(r'''
$r = [ordered]@{}
New-Server -Plain -NoData
$r.no_data = -not (Test-Path "$from\EasyServer\data")
Move-EsServer $from $to
$r.step = Get-Step; $r.list = Test-Path "$to\EasyServer\data\moved-files.txt"; $r.place = Test-Place $to
$r.secrets = ((Get-FileHash "$from\EasyServer\secrets.dat").Hash -eq (Get-FileHash "$to\EasyServer\secrets.dat").Hash)
$script:Procs = @([pscustomobject]@{ Name = 'BeamMP-Server.exe'; ExecutablePath = "$to\BeamMP-Server.exe"; CommandLine = ''; ProcessId = 4 })
$script:Answer = 'y'
Clear-EsOldCopy
$r.old_gone = -not (Test-Path $from); $r.after = Get-Step
$r | ConvertTo-Json -Compress
''')
        for k in ("no_data", "list", "place", "secrets", "old_gone"):
            self.assertTrue(out[k], k)
        self.assertEqual((out["step"], out["after"]), ("old", ""))

    def test_an_old_copy_that_could_not_be_deleted_is_offered_again(self):
        out = self.run_ps(r'''
$r = [ordered]@{}
New-Server -Plain
Move-EsServer $from $to
$script:Procs = @([pscustomobject]@{ Name = 'BeamMP-Server.exe'; ExecutablePath = "$to\BeamMP-Server.exe"; CommandLine = ''; ProcessId = 4 })
$script:Answer = 'y'
$fs = [IO.File]::Open("$from\EasyServer\secrets.dat", 'Open', 'Read', 'None')       # something has a file of the old copy open
try { Clear-EsOldCopy } finally { $fs.Dispose() }
$r.kept = (Test-Path "$from\EasyServer\secrets.dat") -and (Test-Path "$from\EasyServer") -and -not (Test-Path "$from\ServerConfig.toml")
$r.record = ((Get-Step) -eq 'old') -and (Test-Path "$to\EasyServer\data\moved-files.txt")
$r.asked_once = $script:Asked
Clear-EsOldCopy
$r.asked_twice = $script:Asked
$r.all = -not (Test-Path $from); $r.step = Get-Step; $r.list = Test-Path "$to\EasyServer\data\moved-files.txt"
$r | ConvertTo-Json -Compress
''')
        for k in ("kept", "record", "all"):
            self.assertTrue(out[k], k)
        self.assertEqual((out["asked_once"], out["asked_twice"], out["step"]), (1, 2, ""))

    def test_your_server_on_a_drive_that_is_not_there_is_not_replaced(self):
        out = self.run_ps(r'''
$r = [ordered]@{}
$free = [char[]]'ZYXWVUTSRQPONMLKJIHGFED' | Where-Object { -not [IO.Directory]::Exists("${_}:\") } | Select-Object -First 1
function Say($dir) { [IO.File]::WriteAllText($StateFile, "$dir`r`n", [Text.Encoding]::Default); return (Clean (Get-EsUnpluggedProblem)) }
$r.drive = Say "${free}:\Server"
$r.folder = Say "$Work\gone"
$r.there = Say $Work
$r.stored = (Get-InstallDir -Stored) -eq $Work
$r.stored_gone = (Say "$Work\gone") -eq '' -and (Get-InstallDir -Stored) -eq "$Work\gone" -and (Get-InstallDir) -eq $DefaultDir
Remove-Item -LiteralPath $StateFile
$r.none = Clean (Get-EsUnpluggedProblem); $r.none_dir = (Get-InstallDir -Stored) -eq ''
$r | ConvertTo-Json -Compress
''')
        self.assertIn("is not connected", out["drive"])
        self.assertIn("Server", out["drive"])
        for k in ("folder", "there", "none"):
            self.assertEqual(out[k], "", k)
        for k in ("stored", "stored_gone", "none_dir"):
            self.assertTrue(out[k], k)

    LINK = r'''
New-Item -ItemType Directory -Force -Path "$Work\lr\real" | Out-Null
Put "$Work\lr\real\a.zip" 'a mod'
[EsFs]::MakeJunction("$Work\lr\link", "$Work\lr\real")
function Count-Aces($p) { return ([regex]::Matches((& icacls.exe $p /L | Out-String), ':\(')).Count }
'''

    def test_a_link_made_again_gets_your_rights(self):
        # the rights of the link itself (icacls /L), not of the folder behind it; the folder behind it is not changed
        out = self.run_ps(self.LINK + r'''
$real = Count-Aces "$Work\lr\real"
Set-EsLinkRights "$Work\lr\link"
[ordered]@{ after = (Count-Aces "$Work\lr\link"); real = ($real -eq (Count-Aces "$Work\lr\real")); link = ((Get-Target "$Work\lr\link") -eq "$Work\lr\real")
            mod = (Test-Path "$Work\lr\real\a.zip") } | ConvertTo-Json -Compress
''')
        self.assertEqual(out["after"], 3, "SYSTEM, administrators and you")
        for k in ("real", "link", "mod"):
            self.assertTrue(out[k], k)

    @unittest.skipUnless(sec.ELEVATED, "needs an administrator: the link is first locked so that only SYSTEM can open it")
    def test_a_link_that_only_system_can_open_gets_your_rights(self):
        out = self.run_ps(self.LINK + r'''
# (not with icacls: a new link can have rights of its own, which /inheritance:r and /grant:r leave there)
[EsFs]::Privileges($true)
try { $h = [EsFs]::Open("$Work\lr\link", $true, 1); try { [EsFs]::Secure($h, '', @('S-1-5-18'), @(0x1F01FF), 1) } finally { $h.Dispose() } } finally { [EsFs]::Privileges($false) }
$before = Count-Aces "$Work\lr\link"
Set-EsLinkRights "$Work\lr\link"
[ordered]@{ before = $before; after = (Count-Aces "$Work\lr\link") } | ConvertTo-Json -Compress
''')
        self.assertEqual((out["before"], out["after"]), (1, 3))

    def test_small_helpers(self):
        out = self.run_ps(r'''
$t = "# Port = 1`r`n[General]`r`nName = `"a \`"b\`"`" # mine`r`nPort = 30814`r`nMap = `"/levels/x/info.json`"`r`n[Misc]`r`n"
Put "$Work\used\x.txt" 'x'
New-Item -ItemType Directory -Force -Path "$Work\nothing" | Out-Null
@{ toml = Update-EsConfig $t @{ Name = '"c$1"'; Port = '30900'; MaxCars = '3' }; same = ((Update-EsConfig $t @{}) -ceq $t)
   path = @('E:\S\a', '"e:\s"', 'E:\S2\a', 'x E:\S\a', 'E:\S' | ForEach-Object { Convert-EsPath $_ 'E:\S' 'D:\$1' })
   used = ((Get-EsPickedDir "$Work\used") -eq "$Work\used\BeamMP-Server"); nothing = ((Get-EsPickedDir "$Work\nothing") -eq "$Work\nothing")
   free = (Get-EsFreeText "$Work\x"); none = (Get-EsFreeText 'x') } | ConvertTo-Json -Compress
''')
        self.assertEqual(out["toml"], '# Port = 1\r\n[General]\r\nMaxCars = 3\r\nName = "c$1" # mine\r\nPort = 30900\r\nMap = "/levels/x/info.json"\r\n[Misc]\r\n')
        self.assertEqual(out["path"], ["D:\\$1\\a", '"D:\\$1"', "E:\\S2\\a", "x E:\\S\\a", "D:\\$1"])
        for k in ("same", "used", "nothing"):
            self.assertTrue(out[k], k)
        self.assertTrue(out["free"].startswith("Free on drive "), out["free"])
        self.assertEqual(out["none"], "")


class Script(unittest.TestCase):
    """What only reading the installer can check."""

    @classmethod
    def setUpClass(cls):
        cls.ps = sec.read(INSTALL)

    def order(self, text, *parts):
        at = [text.find(p) for p in parts]
        self.assertNotIn(-1, at, parts)
        self.assertEqual(at, sorted(at), parts)

    def test_window(self):
        ps = self.ps
        self.order(ps, "Add-Row 'Install folder' $tbDir", "$btnDir.Text = 'Browse...'", "FolderBrowserDialog", "$tbDir.add_TextChanged($showFree)",
                   "$moreLink = New-Object")
        self.assertNotIn("Add-MoreRow 'Install folder'", ps)
        closing = ps[ps.index("$form.add_FormClosing({"):]
        self.order(closing, "if (-not (Confirm-EsDir)) { $e.Cancel = $true", "$kd = $script:moveFrom", "BEAMMP_AUTH_KEY")
        ask = sec.function_text(ps, "Confirm-EsDir")
        self.assertIn("-not (Test-EsInstall $prevDir)", ask, "only a real EasyServer install is moved")
        self.assertIn("{ $tbDir.Text = $prevDir; return $false }", ask, "Keep it where it is")
        question = sec.function_text(ps, "Show-MoveQuestion")
        for text in ("'Move'", "'Keep it where it is'", "can be unplugged", "Nothing is downloaded again"):
            self.assertIn(text, question)

    def test_order_of_the_steps(self):
        ps = self.ps
        self.order(ps[ps.index("try { Clear-EsForeignState }"):], "try { Complete-EsMove }", "if ($Uninstall) {", "$prevDir = Get-InstallDir")
        run = ps[ps.index("installing to $($cfg.Dir)"):]
        self.order(run, "Move-EsServer $cfg.MoveFrom $cfg.Dir", "-not $moved -or -not (Test-Path -LiteralPath $exe)", "Update-EsConfig",
                   "Install-Dashboard $cfg.Dir $preset", "Clear-EsOldCopy -Wait:")
        # unattended: nothing sets MoveFrom, the old folder stays
        silent = ps[ps.index("if ($Unattended) {", ps.index("$prevDir = Get-InstallDir")):ps.index("function Add-Label")]
        self.assertNotIn("MoveFrom", silent)
        move = sec.function_text(ps, "Move-EsServer")
        self.order(move, "Get-EsMoveProblem $from $to", "Stop-EsForMove $from", "Save-EsMove 'copy'", "New-EsCopyFolder $to $from", "Copy-EsServer",
                   "Repair-EsPaths", "Protect-EsFolder $to -Must", "Save-EsMove 'switch'", "Set-EsPlace $from $to", "Save-EsMove 'old'")
        # locked from the first moment, for SYSTEM and administrators only
        self.assertIn("'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)'", sec.function_text(ps, "Get-EsCopySddl"))
        self.assertIn("@('S-1-5-18', 'S-1-5-32-544')", sec.function_text(ps, "Get-EsCopySids"))
        # a folder that was there already is looked at through an opened handle, and given the same rights, before it is believed empty
        self.order(sec.function_text(ps, "New-EsCopyFolder"), "CreateDirectory($to, $sec)", "[EsFs]::Open($to, $true, 1)", "(Get-EsTrusted) -notcontains [EsFs]::Owner($h)",
                   "[EsFs]::Secure($h, '', $sids,", "GetFileSystemEntries($to)")
        # a link that is made again gets rights of its own while the new folder is still locked
        self.order(sec.function_text(ps, "Copy-EsServer"), "[EsFs]::MakeJunction(", "Set-EsLinkRights")
        self.assertIn("[EsFs]::Secure($h, '', $sids, @(0x1F01FF, 0x1F01FF, 0x1301BF), 1)", sec.function_text(ps, "Set-EsLinkRights"))
        # a server without the dashboard has no data folder yet
        self.order(sec.function_text(ps, "Move-EsServer"), "CreateDirectory((Split-Path $listFile))", "WriteAllLines($listFile")
        # the old copy's record goes only when nothing that was copied is left
        old = sec.function_text(ps, "Clear-EsOldCopy")
        self.order(old, "Get-EsTree $old", "else { Remove-Item -LiteralPath $MoveFile, $file")
        self.assertEqual(old.count("Remove-Item -LiteralPath $MoveFile"), 1)
        self.order(ps[ps.index("try { Complete-EsMove }"):], "$gone = Get-EsUnpluggedProblem", "$prevDir = Get-InstallDir")
        self.assertIn("$l.UseMnemonic = $false", sec.function_text(ps, "Show-MoveQuestion"))
        self.order(sec.function_text(ps, "Set-EsPlace"), "$StateFile", "$DashTask, $TaskName, $GuardTask", "Move-EsFirewall", "Move-EsShortcuts")

    def test_secrets_open_after_a_move(self):
        # encrypted for the Windows account, with nothing about the folder in it: the same file opens from any folder
        common = sec.read(sec.COMMON)
        self.assertIn("CurrentUser", common)
        self.assertNotIn("LocalMachine", common)


if __name__ == "__main__":
    unittest.main()
