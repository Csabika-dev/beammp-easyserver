# =============================================================================
#  BeamMP EasyServer - add mods (Windows)
#  Drag mod .zip files onto the "Drop BeamMP Mods Here" desktop shortcut
#  (or onto Add-Mods.bat). Every mod is virus-checked before it is added.
#  Run it without files to open the mods folder.
# =============================================================================
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'easyserver-common.ps1')
$Dir = Get-EsInstallDir
if (Test-Path (Join-Path (Split-Path $PSScriptRoot -Parent) 'BeamMP-Server.exe')) { $Dir = Split-Path $PSScriptRoot -Parent }
$Client = Join-Path $Dir 'Resources\Client'
$Config = Join-Path $Dir 'ServerConfig.toml'
$Exe    = Join-Path $Dir 'BeamMP-Server.exe'
$Host.UI.RawUI.WindowTitle = 'BeamMP EasyServer - Add mods'

if (-not (Test-Path $Exe)) {
    Write-Host "No BeamMP server found in $Dir - run Install-BeamMP-Server.bat first." -ForegroundColor Red
    Read-Host 'Press Enter to close'; exit
}
$trouble = Get-EsModsTrouble $Dir
if ($trouble) { Write-Host $trouble -ForegroundColor Red; Read-Host 'Press Enter to close'; exit }
New-Item -ItemType Directory -Force -Path $Client | Out-Null

# Add-Mods.bat hands the dropped names over through the environment (ES_ADDMODS_N and
# ES_ADDMODS_1, _2, ...), never as text on a command line (cmd would run the part of a name
# after "&"). cmd splits a name at , ; = when its folder path has no spaces: such pieces are
# put back together here when the whole name is a file or folder that exists.
function Join-EsDroppedParts($parts) {
    $out = @(); $i = 0
    while ($i -lt $parts.Count) {
        $found = $null; $cands = @($parts[$i]); $j = $i
        while ($true) {
            $hit = @($cands | Where-Object { try { Test-Path -LiteralPath $_ } catch { $false } }) | Select-Object -First 1
            if ($hit) { $found = $hit; break }
            $j++
            if ($j -ge $parts.Count -or $j -gt $i + 3) { break }
            $cands = @(foreach ($c in $cands) { foreach ($sep in ',', ';', '=') { $c + $sep + $parts[$j] } })
        }
        if ($found) { $out += $found; $i = $j + 1 } else { $out += $parts[$i]; $i++ }
    }
    return $out
}

$files = @($args | Where-Object { $_ })
if ($null -ne $env:ES_ADDMODS_N) {
    $n = 0; [void][int]::TryParse($env:ES_ADDMODS_N, [ref]$n)
    $parts = @(for ($i = 1; $i -le [Math]::Min($n, 1000); $i++) { [Environment]::GetEnvironmentVariable("ES_ADDMODS_$i") })
    $files = @(Join-EsDroppedParts @($parts | Where-Object { $_ }))
}
if ($files.Count -eq 0) {
    Write-Host 'Tip: drag mod .zip files onto the "Drop BeamMP Mods Here" shortcut.'
    Write-Host "Opening the mods folder: $Client"
    Write-Host 'Mods copied in by hand are virus-checked when the server starts.'
    Start-Process explorer.exe $Client
    Start-Sleep -Seconds 3; exit
}

function Get-ZipMaps($path) {
    $maps = @()
    try {
        $z = [IO.Compression.ZipFile]::OpenRead($path)
        # only a name the dashboard also takes as a map name (switch_map): it goes into ServerConfig.toml
        foreach ($e in $z.Entries) {
            if ($e.FullName -match '^levels/([^/]+)/info\.json$') {
                $m = $matches[1]
                if ($m -cmatch '\A[A-Za-z0-9_.\-]{1,80}\z') { $maps += $m }
            }
        }
        $z.Dispose()
    } catch { }
    return ($maps | Sort-Object -Unique)
}

Write-Host 'Checking mods for viruses before adding them...' -ForegroundColor Cyan
$added = 0; $foundMaps = @()
foreach ($f in $files) {
    $name = Split-Path $f -Leaf
    if (Test-Path -LiteralPath $f -PathType Container) { Write-Host "  Skipped folder (zip it first): $name" -ForegroundColor Yellow; continue }
    if ($name -notmatch '\.zip$') { Write-Host "  Skipped (not a .zip): $name" -ForegroundColor Yellow; continue }
    $r = Invoke-EsModScan $f $Dir
    Write-EsResult $name $r
    if ($r.Verdict -eq 'blocked') { Write-Host "      NOT added." -ForegroundColor Red; continue }
    if ($r.Verdict -eq 'warning') {
        $a = Read-Host '      Add it anyway? Only if you trust where it came from (y/N)'
        if ($a -notmatch '^[Yy]') { Write-Host '      Not added.'; continue }
    }
    # a new file that then gets the name, never a copy into the old file: another server may use that one too
    $to = Join-Path $Client $name
    Copy-Item -LiteralPath $f -Destination "$to.es-new" -Force
    Move-Item -LiteralPath "$to.es-new" -Destination $to -Force
    Write-Host "      Added." -ForegroundColor Green
    $added++
    $foundMaps += Get-ZipMaps $f
}

if ($added -eq 0) { Read-Host 'Nothing added. Press Enter to close'; exit }

foreach ($m in ($foundMaps | Sort-Object -Unique)) {
    $a = Read-Host "This mod contains the map '$m'. Use it as the server map now? (y/N)"
    if ($a -match '^[Yy]') {
        $txt = [IO.File]::ReadAllText($Config)
        $line = "Map = `"/levels/$m/info.json`""
        # "$" in a replacement text is a substitution token ("$'" = the rest of the file): write it as text
        $txt = [regex]::Replace($txt, '(?m)^\s*Map\s*=.*$', $line.Replace('$', '$$'))
        [IO.File]::WriteAllText($Config, $txt, (New-Object Text.UTF8Encoding $false))
        Write-Host "  Map set to $m" -ForegroundColor Green
        break
    }
}

$running = Get-Process -Name 'BeamMP-Server' -ErrorAction SilentlyContinue
if ($running) {
    $a = Read-Host 'The server is running. Restart it now to load the mods? (Y/n) - players will be disconnected'
    if ($a -notmatch '^[Nn]') {
        try {
            $running | Stop-Process -Force
            Start-Sleep -Seconds 2
            $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Start BeamMP Server.lnk'
            if (Test-Path $lnk) { Start-Process explorer.exe -ArgumentList "`"$lnk`"" }
            else { Start-Process powershell.exe -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$(Join-Path $PSScriptRoot 'start-server.ps1')`"" }
            Write-Host '  Server restarted.' -ForegroundColor Green
        } catch {
            Write-Host '  Could not restart it from here. Close the server window and start it again' -ForegroundColor Yellow
            Write-Host '  with the "Start BeamMP Server" shortcut.' -ForegroundColor Yellow
        }
    }
} else {
    Write-Host 'Mods will load the next time you start the server.'
}
Read-Host 'Done. Press Enter to close'
