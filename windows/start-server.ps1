# =============================================================================
#  BeamMP EasyServer - start the server (used by the "Start BeamMP Server"
#  desktop shortcut and by autostart).
#   1. virus-checks the mods (bad ones go to Resources\Quarantine)
#   2. decrypts your AuthKey (it is never stored in ServerConfig.toml)
#   3. starts the server with a temporary config in your private folder and
#      wipes the key from it again as soon as the server has read it
# =============================================================================
# -Auto:   started by the dashboard, close the window when the server stops
# -Server: which server to start: "main" (default) or the id of an extra server
#          made in the dashboard (it lives in servers\<id>)
param([switch]$Auto, [string]$Server = 'main')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'easyserver-common.ps1')
$Base = Split-Path $PSScriptRoot -Parent
if ($Server -notmatch '^[a-z0-9]{1,12}$') { Write-Host "Unknown server '$Server'" -ForegroundColor Red; Start-Sleep 4; exit 1 }
if ($Server -eq 'main') {
    $Dir = $Base; $KeyName = 'BEAMMP_AUTH_KEY'; $RunName = 'ServerConfig.run.toml'
} else {
    $Dir = Join-Path $Base "servers\$Server"; $KeyName = 'BEAMMP_AUTH_KEY_' + $Server.ToUpper(); $RunName = "ServerConfig.run.$Server.toml"
}
$Exe = Join-Path $Base 'BeamMP-Server.exe'
$Cfg = Join-Path $Dir 'ServerConfig.toml'
$Host.UI.RawUI.WindowTitle = "BeamMP Server ($Server)"
# The temporary config with the key lives in your private AppData folder (see below)
$runDir = Join-Path $env:LOCALAPPDATA 'BeamMP-EasyServer'
$runCfg = Join-Path $runDir $RunName

# Removes the AuthKey from a temporary config (does nothing when there is none).
# Any value goes, however it is written ("..", '..' or bare); only an empty one is left alone.
function Clear-EsRunKey([string]$Path) {
    for ($i = 0; $i -lt 10; $i++) {
        try {
            if (-not (Test-Path -LiteralPath $Path)) { return }
            $t = [IO.File]::ReadAllText($Path)
            $w = [regex]::Replace($t, '(?m)^(\s*AuthKey\s*=)(?!\s*(?:""|'''')?\s*(?:#.*)?$).*$', '$1 "" # wiped by BeamMP EasyServer - key is kept encrypted')
            if ($w -cne $t) { [IO.File]::WriteAllText($Path, $w, (New-Object Text.UTF8Encoding $false)) }
            return
        } catch { Start-Sleep -Milliseconds 500 }
    }
}

if (-not (Test-Path $Exe)) {
    Clear-EsRunKey $runCfg   # a key left behind by an earlier start that crashed
    Write-Host "BeamMP-Server.exe not found in $Base" -ForegroundColor Red; Read-Host 'Press Enter'; exit 1
}
if (-not (Test-Path $Cfg)) { Clear-EsRunKey $runCfg; Write-Host "No server in $Dir" -ForegroundColor Red; Start-Sleep 4; exit 1 }
# already running? (each server runs with its own temporary config file, see below)
$running = Get-CimInstance Win32_Process -Filter "Name='BeamMP-Server.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($RunName) }
if ($running) {
    Write-Host 'This BeamMP server is already running.' -ForegroundColor Yellow; Start-Sleep 4; exit
}
# Another copy of this script still getting the same server ready (the mod check can
# take a minute)? It leaves its process id in starting.<server> until the server runs.
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$mark = Join-Path $runDir "starting.$Server"
$other = 0
if (Test-Path $mark) { [int]::TryParse(([IO.File]::ReadAllText($mark)).Trim(), [ref]$other) | Out-Null }
if ($other -and $other -ne $PID) {
    $o = Get-CimInstance Win32_Process -Filter "ProcessId=$other" -ErrorAction SilentlyContinue
    if ($o -and $o.CommandLine -match 'start-server\.ps1') {
        Write-Host 'This BeamMP server is already starting (checking the mods).' -ForegroundColor Yellow; Start-Sleep 4; exit
    }
}
[IO.File]::WriteAllText($mark, "$PID")
# A key left behind by an earlier start that crashed (or whose window was closed too early)
Clear-EsRunKey $runCfg

# The mods can be on another drive, which may need a moment after the computer started
$trouble = Get-EsModsTrouble $Dir $Base $Server
if ($trouble) { Write-Host 'Waiting for the folder with the mods...' -ForegroundColor Yellow }
for ($i = 0; $trouble -and $i -lt 30; $i++) { Start-Sleep -Seconds 2; $trouble = Get-EsModsTrouble $Dir $Base $Server }
if ($trouble) {
    # not started: without its mods the server would let nobody see that they are missing
    Remove-Item $mark -Force -ErrorAction SilentlyContinue
    Write-Host $trouble -ForegroundColor Red
    if (-not $Auto) { Read-Host 'Press Enter to close' } else { Start-Sleep -Seconds 10 }
    exit 1
}

Write-Host 'Checking mods for viruses...' -ForegroundColor Cyan
try {
    $n = Invoke-EsSweep $Dir $Base
    if ($n -gt 0) { Write-Host "  $n mod(s) were blocked and moved to quarantine." -ForegroundColor Red }
    else { Write-Host '  All mods OK.' -ForegroundColor Green }
} catch { Write-Host "  Mod check failed: $($_.Exception.Message)" -ForegroundColor Yellow }

# Temporary config with the key, in your private AppData folder
$txt = [IO.File]::ReadAllText($Cfg)
$key = Get-EsSecret $Base $KeyName
if ($null -eq $key) {
    Write-Host 'Could not unlock your saved AuthKey (it was saved by a different Windows account).' -ForegroundColor Yellow
    Write-Host 'Run Install-BeamMP-Server.bat again from this account and re-enter the key.' -ForegroundColor Yellow
    $key = ''
}
$hasKey = $key -match '^[A-Za-z0-9-]+$'
if ($hasKey) { $txt = [regex]::Replace($txt, '(?m)^(\s*AuthKey\s*=).*$', ('$1 "' + $key + '"')) }
$key = $null
$p = $null
# Whatever happens from here (the server can't be started, Ctrl+C during the wait),
# the key is wiped from the file again. Only closing the window or killing PowerShell
# skips this; then the next start wipes it (above).
try {
    [IO.File]::WriteAllText($runCfg, $txt, (New-Object Text.UTF8Encoding $false))
    $txt = $null
    $before = (Get-Item $runCfg).LastWriteTimeUtc

    Write-Host 'Starting the BeamMP server... (close this window or press Ctrl+C to stop it)' -ForegroundColor Cyan
    $p = Start-Process -FilePath $Exe -ArgumentList ('--config="' + $runCfg + '"') -WorkingDirectory $Dir -NoNewWindow -PassThru
    Remove-Item $mark -Force -ErrorAction SilentlyContinue

    # The server reads (and rewrites) its config once at startup. Wait for that,
    # then remove the key from the file - the server keeps it in memory only.
    if ($hasKey) {
        $deadline = (Get-Date).AddSeconds(20)
        while ((Get-Date) -lt $deadline -and -not $p.HasExited) {
            Start-Sleep -Milliseconds 500
            if ((Get-Item $runCfg).LastWriteTimeUtc -ne $before) { Start-Sleep -Seconds 1; break }
        }
    }
} finally {
    if ($hasKey) { Clear-EsRunKey $runCfg }
    if (-not $p) { Remove-Item $mark -Force -ErrorAction SilentlyContinue }
}
$p.WaitForExit()
Write-Host ''
Write-Host "The server stopped (exit code $($p.ExitCode))." -ForegroundColor Yellow
if (-not $Auto) { Read-Host 'Press Enter to close' } else { Start-Sleep -Seconds 3 }
