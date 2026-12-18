# =============================================================================
#  BeamMP EasyServer - Windows installer
#  Double-click "Install-BeamMP-Server.bat" instead of running this directly.
#
#  install.ps1             -> setup window
#  install.ps1 -Update     -> download newest server version
#  install.ps1 -Uninstall  -> remove firewall rules, shortcuts, autostart
#  install.ps1 -Unattended [-ServerName "..."] [-Update]
#                          -> no windows or questions: used by another computer's
#                             dashboard (Servers -> Other computers) over SSH
#
#  Not affiliated with the BeamMP team. BeamMP: https://beammp.com
# =============================================================================
param(
    [switch]$Update,
    [switch]$Uninstall,
    [switch]$ResetLogin,
    [switch]$Unattended,
    [string]$ServerName = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'   # makes downloads much faster
$EasyVersion  = '1.27.1'
$DefaultDir   = 'C:\BeamMP-Server'
$StateFile    = Join-Path $env:ProgramData 'BeamMP-EasyServer\install-dir.txt'
$ServerUrl    = 'https://github.com/BeamMP/BeamMP-Server/releases/latest/download/BeamMP-Server.exe'
$VcRedistUrl  = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$KeymasterUrl = 'https://keymaster.beammp.com'
$TaskName     = 'BeamMP Server (EasyServer)'
$FwPrefix     = 'BeamMP Server (EasyServer)'
$DashTask     = 'BeamMP Dashboard (EasyServer)'
$DashPort     = 30815
$GuardTask    = 'BeamMP Guard (EasyServer)'
$PythonUrl    = 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip'

# ---- run as administrator ----------------------------------------------------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    if ($Unattended) { Write-Host '  [ERROR] This needs a Windows administrator account.'; exit 1 }
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($Update)    { $argList += '-Update' }
    if ($Uninstall) { $argList += '-Uninstall' }
    if ($ResetLogin) { $argList += '-ResetLogin' }
    try {
        Start-Process powershell.exe -ArgumentList $argList -Verb RunAs
    } catch {
        Write-Host 'Administrator permission is needed (click "Yes" on the Windows prompt).' -ForegroundColor Red
        Read-Host 'Press Enter to close'
    }
    exit
}

[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
. (Join-Path $PSScriptRoot 'easyserver-common.ps1')
try { $Host.UI.RawUI.WindowTitle = "BeamMP EasyServer v$EasyVersion" } catch { }
$script:EsFailed = $false

function Step($t) { Write-Host ''; Write-Host "==> $t" -ForegroundColor Cyan }
function Ok($t)   { Write-Host "  [OK] $t" -ForegroundColor Green }
function Warn($t) { Write-Host "  [!]  $t" -ForegroundColor Yellow }
function Finish {
    if ($Unattended) { if ($script:EsFailed) { exit 1 } else { exit 0 } }
    Write-Host ''; Read-Host 'Press Enter to close'; exit
}

# Where the server is: from install-dir.txt in the ProgramData folder. Any user of the PC can make
# that folder before the first install, so the file is only believed when SYSTEM, administrators
# or you wrote it. It is read through the same opened file whose owner was checked (see
# Initialize-EsFs): a file swapped in after the check is never read.
function Get-InstallDir {
    try {
        $h = [EsFs]::Open($StateFile, $false, 4)
        try {
            if (-not [EsFs]::IsDir($h) -and -not [EsFs]::IsLink($h) -and (Get-EsTrusted) -contains [EsFs]::Owner($h)) {
                $d = [Text.Encoding]::Default.GetString([EsFs]::Read($h, 4096)).Trim()
                if ($d -and (Test-Path $d)) { return $d }
            }
        } finally { $h.Dispose() }
    } catch { }
    return $DefaultDir
}

# Stops only the BeamMP servers EasyServer runs from $dir (main and the extra servers all use its exe).
# A plain BeamMP server the user still runs from another folder keeps running.
function Stop-OwnServer($dir) {
    # Path comes from the process itself and can be empty (another account's or a 64-bit process seen from a
    # 32-bit PowerShell); then Windows' process list (CIM) is asked, so EasyServer's own server is still stopped
    # before its exe is replaced.
    $exe = Join-Path $dir 'BeamMP-Server.exe'
    Get-Process -Name 'BeamMP-Server' -ErrorAction SilentlyContinue | Where-Object {
        $p = $_.Path
        if (-not $p) { try { $p = (Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)" -ErrorAction Stop).ExecutablePath } catch { } }
        $p -and ($p -ieq $exe)
    } | Stop-Process -Force
}

# "Join without port forwarding": the playit.gg program the dashboard started (EasyServer\data\tunnel\playit-<version>.exe).
# Matched by its exact folder and name, never by process name alone, so another copy of playit on this PC is left alone.
function Stop-Tunnel($dir) {
    $tdir = [IO.Path]::GetFullPath((Join-Path $dir 'EasyServer\data\tunnel')).TrimEnd('\')
    # Windows reports a program by its real path: with the folder reached through a junction or a folder
    # link (moved to another drive), its real path has to match too
    $real = ''
    try { Initialize-EsFs; $real = [EsFs]::RealPath($tdir).TrimEnd('\') } catch { }
    Get-CimInstance Win32_Process -Filter "Name LIKE 'playit-%'" -ErrorAction SilentlyContinue | Where-Object {
        $p = $_.ExecutablePath
        $p -and (((Split-Path -Parent $p) -ieq $tdir) -or ($real -and (Split-Path -Parent $p) -ieq $real)) -and
            ((Split-Path -Leaf $p) -match '^playit-[0-9.]+\.exe$')
    } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Download-Server($dir) {
    Step 'Downloading the latest BeamMP server'
    $tmp = Join-Path $env:TEMP 'BeamMP-Server.exe.download'
    Invoke-WebRequest -Uri $ServerUrl -OutFile $tmp -UseBasicParsing
    Stop-OwnServer $dir
    Start-Sleep -Milliseconds 500
    Move-Item -Force $tmp (Join-Path $dir 'BeamMP-Server.exe')
    Ok 'Server downloaded'
}

# The installer runs as administrator in folders that other accounts (or programs running as
# you) may have prepared. Asking Windows by NAME ("is C:\x\y a link?" ... "now change C:\x\y")
# is not safe there: the folder can be swapped for a link between the question and the change,
# and the change then lands wherever the link points. So everything below works on the opened
# file or folder itself (a handle): opened without following a link, checked, then changed or
# listed through that same handle. PowerShell has no commands for that, hence this small helper.
function Initialize-EsFs {
    if ('EsFs' -as [type]) { return }
    $source = @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class EsFs
{
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr sa, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandleEx(SafeFileHandle h, int infoClass, IntPtr buffer, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle h, int infoClass, IntPtr buffer, uint size);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern uint GetFinalPathNameByHandleW(SafeFileHandle h, StringBuilder buffer, uint size, uint flags);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool GetVolumeInformationByHandleW(SafeFileHandle h, StringBuilder name, uint nameSize, IntPtr serial, IntPtr maxLen, out uint flags, StringBuilder fs, uint fsSize);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool ReadFile(SafeFileHandle h, byte[] buffer, uint size, out uint read, IntPtr overlapped);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool GetKernelObjectSecurity(SafeFileHandle h, uint info, byte[] sd, uint size, out uint needed);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool SetKernelObjectSecurity(SafeFileHandle h, uint info, byte[] sd);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool LookupPrivilegeValueW(string system, string name, out long luid);
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool AdjustTokenPrivileges(IntPtr token, bool disableAll, ref TokenPrivilege state, uint size, IntPtr previous, IntPtr returned);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr h);
    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    struct TokenPrivilege { public uint Count; public long Luid; public uint Attributes; }

    static Win32Exception Last() { return new Win32Exception(Marshal.GetLastWin32Error()); }

    // An administrator may take over and list any file, whatever its permissions say - but only
    // after switching these rights on. Without them a folder that shuts administrators out
    // could not be taken back. They are switched off again afterwards: programs the installer
    // starts later (the Visual C++ setup, your browser) would otherwise start with them on.
    public static void Privileges(bool on)
    {
        IntPtr token;
        if (!OpenProcessToken(GetCurrentProcess(), 0x28, out token)) return;
        try
        {
            foreach (string name in new string[] { "SeBackupPrivilege", "SeRestorePrivilege", "SeTakeOwnershipPrivilege" })
            {
                TokenPrivilege p = new TokenPrivilege();
                p.Count = 1; p.Attributes = on ? 2u : 0u;
                if (LookupPrivilegeValueW(null, name, out p.Luid)) AdjustTokenPrivileges(token, false, ref p, 0, IntPtr.Zero, IntPtr.Zero);
            }
        }
        finally { CloseHandle(token); }
    }

    // Opens the file or folder that has this name - never what a link with this name points to.
    // what: 0 = look, 1 = change owner and permissions, 2 = delete, 4 = read the contents
    public static SafeFileHandle Open(string path, bool dir, int what)
    {
        string p = path.StartsWith(@"\\?\") ? path : (path.StartsWith(@"\\") ? @"\\?\UNC\" + path.Substring(2) : @"\\?\" + path);
        uint access = 0x00020000 | 0x80 | 0x00100000;                  // read the permissions and the attributes
        if (dir || what == 4) access |= 0x1;                           // list a folder / read a file
        uint[] extra = new uint[] { 0 };
        if (what == 1) extra = new uint[] { 0x000C0000, 0x00040000 };  // set owner + permissions; permissions alone when that's all we may
        if (what == 2) extra = new uint[] { 0x00010100, 0x00010000 };  // delete (+ clear "read-only" on old Windows)
        int err = 0;
        foreach (uint x in extra)
        {
            // 0x02000000 = folders too, 0x00200000 = do not follow a link
            SafeFileHandle h = CreateFileW(p, access | x, 7, IntPtr.Zero, 3, 0x02000000 | 0x00200000, IntPtr.Zero);
            err = Marshal.GetLastWin32Error();
            if (!h.IsInvalid) return h;
            h.Dispose();
            if (err != 5) break;
        }
        throw new Win32Exception(err);
    }

    static void Tag(SafeFileHandle h, out uint attributes, out uint tag)
    {
        IntPtr b = Marshal.AllocHGlobal(8);
        try
        {
            if (!GetFileInformationByHandleEx(h, 9, b, 8)) throw Last();
            attributes = (uint)Marshal.ReadInt32(b, 0); tag = (uint)Marshal.ReadInt32(b, 4);
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    public static bool IsDir(SafeFileHandle h) { uint a, t; Tag(h, out a, out t); return (a & 0x10) != 0; }

    // A junction or symbolic link (a name for another place), or a file that has a second name
    // somewhere else (hard link): changing it would change something outside the folder.
    // Cloud-drive placeholders carry the same "special" flag but lead nowhere else.
    public static bool IsLink(SafeFileHandle h)
    {
        uint a, t; Tag(h, out a, out t);
        if ((a & 0x400) != 0 && (t & 0x20000000) != 0) return true;
        if ((a & 0x10) != 0) return false;
        IntPtr b = Marshal.AllocHGlobal(24);
        try
        {
            if (!GetFileInformationByHandleEx(h, 1, b, 24)) throw Last();
            return Marshal.ReadInt32(b, 16) > 1;
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    // Can this drive protect files at all (NTFS can, FAT/exFAT can't)?
    public static bool HasAcls(SafeFileHandle h)
    {
        uint flags;
        return GetVolumeInformationByHandleW(h, null, 0, IntPtr.Zero, IntPtr.Zero, out flags, null, 0) && (flags & 0x8) != 0;
    }

    static string Final(SafeFileHandle h)
    {
        StringBuilder b = new StringBuilder(600);
        uint n = GetFinalPathNameByHandleW(h, b, (uint)b.Capacity, 2);
        if (n >= b.Capacity) { b = new StringBuilder((int)n + 2); n = GetFinalPathNameByHandleW(h, b, (uint)b.Capacity, 2); }
        if (n == 0 || n >= b.Capacity) throw Last();
        return b.ToString();
    }

    // The real path of a folder or file, with every junction and link on the way followed ("" when it
    // can't be opened). Windows reports a running program by this path.
    public static string RealPath(string path)
    {
        string p = path.StartsWith(@"\\?\") ? path : (path.StartsWith(@"\\") ? @"\\?\UNC\" + path.Substring(2) : @"\\?\" + path);
        using (SafeFileHandle h = CreateFileW(p, 0x80, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero))
        {
            if (h.IsInvalid) return "";
            StringBuilder b = new StringBuilder(600);
            uint n = GetFinalPathNameByHandleW(h, b, (uint)b.Capacity, 0);
            if (n >= b.Capacity) { b = new StringBuilder((int)n + 2); n = GetFinalPathNameByHandleW(h, b, (uint)b.Capacity, 0); }
            if (n == 0 || n >= b.Capacity) return "";
            string r = b.ToString();
            if (r.StartsWith(@"\\?\UNC\")) return @"\\" + r.Substring(8);
            return r.StartsWith(@"\\?\") ? r.Substring(4) : r;
        }
    }

    // Opens "name" inside an opened folder, and makes sure that what was opened really sits in
    // that folder: had a folder on the way been swapped for a link, it would sit somewhere else.
    public static SafeFileHandle OpenIn(SafeFileHandle parent, string parentPath, string name, bool dir, int what)
    {
        SafeFileHandle h = Open(parentPath + "\\" + name, dir, what);
        try
        {
            if (!string.Equals(Final(h), Final(parent) + "\\" + name, StringComparison.Ordinal))
                throw new InvalidOperationException(parentPath + "\\" + name + " is not where it should be (a link was put in the way)");
            if (!dir && IsDir(h) && !IsLink(h)) throw new InvalidOperationException(parentPath + "\\" + name + " changed while it was being checked");
        }
        catch { h.Dispose(); throw; }
        return h;
    }

    // The names in an opened folder; folders end with a backslash.
    public static string[] List(SafeFileHandle h)
    {
        List<string> names = new List<string>();
        const int size = 65536;
        IntPtr buf = Marshal.AllocHGlobal(size);
        try
        {
            int cls = 11;                                   // from the start, then 10 = go on
            while (true)
            {
                if (!GetFileInformationByHandleEx(h, cls, buf, size))
                {
                    int err = Marshal.GetLastWin32Error();
                    if (err == 18) break;                   // no more files
                    throw new Win32Exception(err);
                }
                cls = 10;
                int off = 0;
                while (true)
                {
                    int next = Marshal.ReadInt32(buf, off);
                    uint attributes = (uint)Marshal.ReadInt32(buf, off + 56);
                    int len = Marshal.ReadInt32(buf, off + 60);
                    string name = Marshal.PtrToStringUni(IntPtr.Add(buf, off + 104), len / 2);
                    if (name != "." && name != "..") names.Add((attributes & 0x10) != 0 ? name + "\\" : name);
                    if (next == 0) break;
                    off += next;
                }
            }
        }
        finally { Marshal.FreeHGlobal(buf); }
        return names.ToArray();
    }

    // Who owns it (SID text).
    public static string Owner(SafeFileHandle h)
    {
        uint need;
        GetKernelObjectSecurity(h, 1, null, 0, out need);
        if (need == 0) throw Last();
        byte[] b = new byte[need];
        if (!GetKernelObjectSecurity(h, 1, b, need, out need)) throw Last();
        SecurityIdentifier owner = new RawSecurityDescriptor(b, 0).Owner;
        if (owner == null) throw new InvalidOperationException("no owner");
        return owner.Value;
    }

    // Replaces the whole permission list (and the owner, when one is given).
    // kind 0: the top folder - its own list, nothing inherited from the drive.
    // kind 1 / 2: a folder / a file inside - exactly what the top folder hands down, nothing of its own.
    // Written straight onto the opened object: Windows does not walk the folder tree by name for it.
    public static void Secure(SafeFileHandle h, string owner, string[] sids, int[] rights, int kind)
    {
        AceFlags flags = kind == 2 ? AceFlags.Inherited
            : kind == 1 ? AceFlags.Inherited | AceFlags.ContainerInherit | AceFlags.ObjectInherit
            : AceFlags.ContainerInherit | AceFlags.ObjectInherit;
        RawAcl acl = new RawAcl(2, sids.Length);
        for (int i = 0; i < sids.Length; i++)
            acl.InsertAce(i, new CommonAce(flags, AceQualifier.AccessAllowed, rights[i], new SecurityIdentifier(sids[i]), false, null));
        ControlFlags control = ControlFlags.SelfRelative | ControlFlags.DiscretionaryAclPresent |
            ControlFlags.DiscretionaryAclAutoInherited | ControlFlags.DiscretionaryAclAutoInheritRequired;
        uint info = 4 | (kind == 0 ? 0x80000000u : 0x20000000u);        // permission list; protected / not protected from inheriting
        if (kind == 0) control |= ControlFlags.DiscretionaryAclProtected;
        SecurityIdentifier o = null;
        if (!string.IsNullOrEmpty(owner)) { o = new SecurityIdentifier(owner); info |= 1; }
        RawSecurityDescriptor sd = new RawSecurityDescriptor(control, o, null, null, acl);
        byte[] b = new byte[sd.BinaryLength];
        sd.GetBinaryForm(b, 0);
        if (!SetKernelObjectSecurity(h, info, b)) throw Last();
    }

    public static byte[] Read(SafeFileHandle h, int max)
    {
        byte[] b = new byte[max];
        uint n;
        if (!ReadFile(h, b, (uint)max, out n, IntPtr.Zero)) throw Last();
        Array.Resize(ref b, (int)n);
        return b;
    }

    // Deletes the opened file, empty folder or link (a link: only the link, never what it points to).
    public static void Delete(SafeFileHandle h)
    {
        IntPtr b = Marshal.AllocHGlobal(40);
        try
        {
            // gone at once, even if somebody still has it open, also when read-only (Windows 10 1809 and later)
            Marshal.WriteInt32(b, 0, 0x1 | 0x2 | 0x10);
            if (SetFileInformationByHandle(h, 21, b, 4)) return;
            for (int i = 0; i < 40; i++) Marshal.WriteByte(b, i, 0);
            Marshal.WriteInt32(b, 32, 0x80);
            SetFileInformationByHandle(h, 0, b, 40);        // clear "read-only" (if it can't, the delete below says so)
            Marshal.WriteByte(b, 0, 1);
            if (!SetFileInformationByHandle(h, 4, b, 1)) throw Last();
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    // Deletes an opened folder with everything in it, never leaving it through a link.
    // Returns how many things could not be deleted.
    public static int DeleteTree(SafeFileHandle h, string path)
    {
        int failed = 0;
        if (IsDir(h) && !IsLink(h))
        {
            foreach (string n in List(h))
            {
                string name = n.TrimEnd('\\');
                try
                {
                    using (SafeFileHandle c = OpenIn(h, path, name, n.EndsWith("\\"), 2)) failed += DeleteTree(c, path + "\\" + name);
                }
                catch { failed++; }
            }
        }
        try { Delete(h); } catch { failed++; }
        return failed;
    }
}
'@
    try { Add-Type -TypeDefinition $source; return } catch { }
    # Windows builds the helper in your temporary folder, and that fails when the folder's name
    # has letters the PC's language setting can't write (a Cyrillic or Chinese user name on an
    # English Windows). So once more, in a new folder of our own in the Windows temp folder:
    # other users can't list that folder or guess the name, and can't change what is made in it.
    $old = $env:TEMP, $env:TMP
    $tmp = Join-Path $env:SystemRoot ('Temp\es-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Path $tmp | Out-Null        # fails if it is already there: never somebody else's folder
        $env:TEMP = $tmp; $env:TMP = $tmp
        Add-Type -TypeDefinition $source
    } finally {
        $env:TEMP = $old[0]; $env:TMP = $old[1]
        if ('EsFs' -as [type]) { Remove-EsTree $tmp } else { try { [IO.Directory]::Delete($tmp) } catch { } }
    }
}

# Delete a folder with everything in it, without following links (Windows PowerShell's own
# "Remove-Item -Recurse" walks into a junction and empties the folder it points to).
# A link is removed as a link. What can't be deleted stays.
function Remove-EsTree([string]$path) {
    $full = [IO.Path]::GetFullPath($path).TrimEnd('\')
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($full, $true, 2)
        try { [void][EsFs]::DeleteTree($h, $full) } finally { $h.Dispose() }
    } catch { } finally { [EsFs]::Privileges($false) }
}

# The accounts whose files the installer trusts: SYSTEM, administrators and (unless -AdminOnly) you.
function Get-EsTrusted([switch]$AdminOnly) {
    $t = @('S-1-5-18', 'S-1-5-32-544')
    if (-not $AdminOnly) { $t += [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }
    return $t
}

# Folders created in C:\ can be changed by EVERY user of the PC by default.
# The server folder holds programs that run as you (and the installer runs
# as administrator), so only you, administrators and SYSTEM may change it.
#
# A folder that was already there may have been prepared by somebody else, so this does not
# just add rights: it takes over the ownership and REPLACES the permission list (adding to it
# would keep a "full control" entry that another user put there for himself), on the folder and
# on everything inside. The owner matters: an owner can always give himself full rights again.
#
# Server folder: you, administrators and SYSTEM - other users of the PC can't even read it (it
#   holds the dashboard's HTTPS key, the SSH key for your other computers, logs and backups).
#   Everything that uses it runs as you; the firewall task runs as SYSTEM.
# -AdminOnly (the ProgramData folder with the script that runs as SYSTEM): only administrators
#   and SYSTEM can change it. Other users may read it: the start shortcut and the dashboard run
#   without admin rights and read install-dir.txt and guard-status.txt there. Nothing in it is secret.
# -Must: stop (throw) instead of only warning when it can't be locked down.
#
# What ANOTHER account put there is not all kept. Taking a file over does not help against a
# program that already has it open: it can go on writing into it, also after the installer has
# put its own contents in. So where the installer itself puts programs, and everywhere in the
# -AdminOnly folder, another account's files are deleted (the installer then writes new ones).
# Elsewhere (your mods, settings, statistics) they are taken over and reported.
#
# Links are never followed. Where programs go a link is refused: they would land where it points.
$script:EsForeign = New-Object System.Collections.Generic.List[string]   # what another account had put in the server folder
function Protect-EsFolder([string]$dir, [switch]$AdminOnly, [switch]$Must) {
    $stop = ''
    $open = New-Object System.Collections.Stack           # opened folders still to go through
    try {
        [EsFs]::Privileges($true)
        $full = [IO.Path]::GetFullPath($dir).TrimEnd('\')
        $bad = @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:USERPROFILE, $env:ProgramData, $env:PUBLIC) |
            Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
        if ($full -match '^[A-Za-z]:$' -or $bad -contains $full) { Warn "Not changing permissions of $full"; return }
        $admins = 'S-1-5-32-544'
        $trusted = @(Get-EsTrusted -AdminOnly:$AdminOnly)     # may own things here
        $known = @(Get-EsTrusted)                             # anybody else is "another account"
        $sids = @('S-1-5-18', $admins)
        $rights = @(0x1F01FF, 0x1F01FF)                       # full control
        if ($AdminOnly) { $sids += 'S-1-5-32-545'; $rights += 0x1200A9 }                                           # other users: read
        else { $sids += [Security.Principal.WindowsIdentity]::GetCurrent().User.Value; $rights += 0x1301BF }       # you: modify
        # $mine: programs the installer writes itself, and the folder the dashboard updates itself from
        # (data\selfupdate: the copy of the updater that it runs, the unpacked new version, the backup).
        # $code: places a link must not be in.
        $mine = '^(BeamMP-Server\.exe$|EasyServer\\(python|dashboard|data\\selfupdate)(\\|$)|EasyServer\\(easyserver-common|start-server|add-mods)\.ps1$|(servers\\[^\\]+\\)?Resources\\Server\\EasyServerStats(\\|$))'
        $code = '^(EasyServer(\\|$)|Resources$|Resources\\Server(\\|$)|servers$|servers\\[^\\]+$|servers\\[^\\]+\\Resources$|servers\\[^\\]+\\Resources\\Server(\\|$))'

        try { $root = [EsFs]::Open($full, $true, 1) } catch { throw "can't open it: $($_.Exception.GetBaseException().Message)" }
        $open.Push(@($root, $full, ''))
        if ([EsFs]::IsLink($root) -or -not [EsFs]::IsDir($root)) {
            [void]$open.Pop(); $root.Dispose()
            $stop = "$full is a link to another folder, not a real folder. Delete the link or choose the real folder."
        } else {
            if (-not [EsFs]::HasAcls($root)) { throw 'this drive cannot protect files (it is not an NTFS drive)' }
            $owner = [EsFs]::Owner($root)
            $rootForeign = $known -notcontains $owner
            # -AdminOnly: a folder that another account made is never taken over. That account can have kept
            # the folder open from before, and through that it could later move the folder away and put its
            # own under the same name - with its own script for the SYSTEM task. A new owner and new
            # permissions do not take that away from it. (Clear-EsForeignState deletes such a folder at the
            # start; this is for one that was made again since.)
            if ($rootForeign -and $AdminOnly) { throw 'another Windows account made this folder again while the installer was running - run the installer again' }
            [EsFs]::Secure($root, $(if ($trusted -notcontains $owner) { $admins } else { '' }), $sids, $rights, 0)
            if ($rootForeign) { $script:EsForeign.Add($full) }

            $failed = 0; $links = 0
            while ($open.Count) {
                $cur = $open.Pop(); $h = $cur[0]; $path = $cur[1]; $rel = $cur[2]
                try {
                    try { $names = [EsFs]::List($h) } catch { $failed++; continue }
                    foreach ($n in $names) {
                        $name = $n.TrimEnd('\'); $p = "$path\$name"
                        $r = if ($rel) { "$rel\$name" } else { $name }
                        $c = $null
                        try {
                            $c = [EsFs]::OpenIn($h, $path, $name, $n.EndsWith('\'), 1)
                            $owner = [EsFs]::Owner($c)
                            $foreign = $known -notcontains $owner
                            if ($foreign -and ($AdminOnly -or $r -match $mine)) {
                                # not adopted: deleted (opened again for deleting - whatever has that name in this folder goes)
                                $c.Dispose(); $c = $null
                                $c = [EsFs]::OpenIn($h, $path, $name, $n.EndsWith('\'), 2)
                                $failed += [EsFs]::DeleteTree($c, $p)
                                if (-not $AdminOnly) { $script:EsForeign.Add($p) }
                                continue
                            }
                            if ([EsFs]::IsLink($c)) {
                                if ($AdminOnly -or $r -match $code) {
                                    if (-not $stop) { $stop = "$p is a link to another place. Programs would be installed through it - delete the link and run this again." }
                                } else {
                                    $links++
                                    if ($foreign) { $script:EsForeign.Add($p) }
                                }
                                continue
                            }
                            $isDir = [EsFs]::IsDir($c)
                            [EsFs]::Secure($c, $(if ($trusted -notcontains $owner) { $admins } else { '' }), $sids, $rights, $(if ($isDir) { 1 } else { 2 }))
                            if ($foreign -and -not $AdminOnly) { $script:EsForeign.Add($p) }
                            if ($isDir) { $open.Push(@($c, $p, $r)); $c = $null }
                        } catch {
                            # In the server folder a file that is gone since the folder was listed is no failure:
                            # the running dashboard saves through .tmp files that live a moment. There is nothing
                            # left to protect, and what replaced it was made under the new permissions.
                            $e = $_.Exception.GetBaseException()
                            if ($AdminOnly -or -not ($e -is [ComponentModel.Win32Exception] -and $e.NativeErrorCode -eq 2)) { $failed++ }
                        } finally { if ($c) { $c.Dispose() } }
                    }
                } finally { $h.Dispose() }
            }
            if ($links) { Warn "$links link(s) inside $full were left alone (their permissions are not managed here)." }
            if ($failed) { throw "$failed file(s) or folder(s) could not be changed" }
        }
    } catch {
        if ($Must) { throw "Could not lock down the permissions of ${dir}: $($_.Exception.GetBaseException().Message)" }
        Warn "Could not lock down the permissions of ${dir}: $($_.Exception.GetBaseException().Message)"
    } finally {
        foreach ($o in $open) { $o[0].Dispose() }
        [EsFs]::Privileges($false)
    }
    if ($stop) { throw $stop }
}

# The ProgramData folder says where the server is and holds the script that runs as SYSTEM.
# Any user of the PC may create folders in ProgramData, so one that somebody else made before
# us is thrown away, never adopted. (Made by you, administrators or SYSTEM = an earlier install.)
# This is the tidy-up with a message. What really keeps a planted folder from being used is
# Get-InstallDir (believes only a trusted account's file) and Protect-EsFolder -AdminOnly
# (refuses a folder another account made, deletes what another account put into ours):
# somebody could make the folder again right after this.
function Clear-EsForeignState {
    $g = Split-Path $StateFile
    $ok = $false
    try {
        $h = [EsFs]::Open($g, $true, 0)
        try { $ok = [EsFs]::IsDir($h) -and -not [EsFs]::IsLink($h) -and (Get-EsTrusted) -contains [EsFs]::Owner($h) } finally { $h.Dispose() }
    } catch {
        $e = $_.Exception.GetBaseException()
        if ($e -is [ComponentModel.Win32Exception] -and ($e.NativeErrorCode -eq 2 -or $e.NativeErrorCode -eq 3)) { return }    # not there
    }
    if ($ok) { return }
    Warn "$g was made by another Windows account - not using it, starting clean."
    Remove-EsTree $g
    $left = $true
    try { ([EsFs]::Open($g, $true, 0)).Dispose() } catch { $left = $false }
    if ($left) { throw "$g was made by another Windows account and can't be removed. Delete it by hand and run this again." }
}

# Say so when another account's files were found in the server folder (they now belong to
# administrators and that account can't change them any more, but they are still there).
function Show-EsForeign {
    if (-not $script:EsForeign.Count) { return }
    Warn "$($script:EsForeign.Count) file(s)/folder(s) in the server folder were put there by ANOTHER Windows account, for example:"
    $script:EsForeign | Select-Object -First 5 | ForEach-Object { Write-Host "       $_" -ForegroundColor Yellow }
    Warn 'Programs among them were deleted and are installed fresh; the rest (mods, plugins, settings) was kept.'
    Warn 'If that was not you: look through the folder, or uninstall, delete it and install again.'
}

function Copy-EsScripts($dir) {
    $esDir = Join-Path $dir 'EasyServer'
    New-Item -ItemType Directory -Force -Path $esDir | Out-Null
    foreach ($f in 'easyserver-common.ps1', 'start-server.ps1', 'add-mods.ps1') {
        Copy-Item -Force (Join-Path $PSScriptRoot $f) (Join-Path $esDir $f)
    }
    return $esDir
}

# ---- web dashboard (portable Python, runs as you at logon) ----------------------
function Find-DashboardSource {
    foreach ($c in (Join-Path $PSScriptRoot 'dashboard'), (Join-Path (Split-Path $PSScriptRoot -Parent) 'dashboard')) {
        if (Test-Path (Join-Path $c 'dashboard.py')) { return $c }
    }
    throw 'The dashboard files are missing - download the full ZIP again.'
}

# The dashboard's programs and its page: every .py and .html of the source folder, so a file
# that a later version adds (selfupdate.py) is installed without a change here.
# selfupdate.json says which release these files are (it lies next to the dashboard folder in
# the ZIP). The dashboard reads it before it updates itself. A copy taken straight from the
# source code has none: then an older one must not stay behind and describe other files.
function Copy-EsDashboard([string]$src, [string]$dst) {
    if (-not (Test-Path -LiteralPath (Join-Path $src 'webui.html'))) { throw 'The dashboard files are missing - download the full ZIP again.' }
    Get-ChildItem -LiteralPath $src -File | Where-Object { '.py', '.html' -contains $_.Extension } |
        ForEach-Object { Copy-Item -Force -LiteralPath $_.FullName -Destination (Join-Path $dst $_.Name) }
    $to = Join-Path $dst 'selfupdate.json'
    $from = (Join-Path (Split-Path $src -Parent) 'selfupdate.json'), (Join-Path $src 'selfupdate.json') |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($from) { Copy-Item -Force -LiteralPath $from -Destination $to }
    elseif (Test-Path -LiteralPath $to) { Remove-Item -Force -LiteralPath $to }
}

# An update the dashboard started by itself (it runs EasyServer\data\selfupdate\runner.py) must not
# go on swapping files under an install - or, when it then finds another version than it expected,
# put its backup of the OLD files back over the new ones. What it had not finished no longer
# counts: the installer puts a complete version in place.
function Stop-EsSelfUpdate([string]$esDir) {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*EasyServer\data\selfupdate\runner.py*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath (Join-Path $esDir 'data\selfupdate\run.json') -Force -ErrorAction SilentlyContinue
}

function Stop-Dashboard {
    Stop-ScheduledTask -TaskName $DashTask -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*EasyServer\dashboard\dashboard.py*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

# BeamMP-only guard: the dashboard (running as you) decides who to block, this
# task (running as SYSTEM, once a minute) puts that list into Windows Firewall.
# Its script lives in a folder only administrators can change.
function Install-Guard($esDir) {
    try {
        $gDir = Split-Path $StateFile
        New-Item -ItemType Directory -Force -Path $gDir | Out-Null
        # lock the folder down BEFORE the script goes in, and no task when that fails:
        # a script somebody else can edit must never run as SYSTEM
        Protect-EsFolder $gDir -AdminOnly -Must
        Copy-Item -Force (Join-Path $PSScriptRoot 'guard.ps1') (Join-Path $gDir 'guard.ps1')
        Unregister-ScheduledTask -TaskName $GuardTask -Confirm:$false -ErrorAction SilentlyContinue
        $arg = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $gDir 'guard.ps1')`" -DataDir `"$(Join-Path $esDir 'data')`""
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
        $t1 = New-ScheduledTaskTrigger -AtStartup
        $t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
        $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
        $who = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
        Register-ScheduledTask -TaskName $GuardTask -Action $action -Trigger $t1, $t2 -Settings $set -Principal $who | Out-Null
        Ok 'BeamMP-only guard ready (switch it on in the dashboard: Settings)'
    } catch {
        # also removes a task left by an earlier install: it would go on running from the folder that failed the check
        Unregister-ScheduledTask -TaskName $GuardTask -Confirm:$false -ErrorAction SilentlyContinue
        Warn "The BeamMP-only guard couldn't be set up: $($_.Exception.Message)"
    }
}

# Wait until the dashboard really answers. If it doesn't, say so and show why
# (the dashboard writes its errors to EasyServer\data\dashboard.log).
function Test-Dashboard([string]$esDir) {
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        # Any program accepting connections on the port counts. (An HTTP check fails
        # when HTTPS is on: Windows PowerShell does not trust the self-signed certificate.)
        $c = New-Object System.Net.Sockets.TcpClient
        try {
            if ($c.ConnectAsync('127.0.0.1', $DashPort).Wait(2000) -and $c.Connected) {
                Ok "Dashboard is running on port $DashPort"; return $true
            }
        } catch { } finally { $c.Dispose() }
    }
    Warn "The dashboard did not start (nothing answers on port $DashPort)."
    $log = Join-Path $esDir 'data\dashboard.log'
    if (Test-Path $log) {
        Warn "Last lines of ${log}:"
        Get-Content $log -Tail 12 | ForEach-Object { Write-Host "       $_" -ForegroundColor Yellow }
    } else {
        $task = Get-ScheduledTaskInfo -TaskName $DashTask -ErrorAction SilentlyContinue
        if ($task) { Warn ("The start task's last result: 0x{0:X} at {1}" -f $task.LastTaskResult, $task.LastRunTime) }
    }
    Warn 'Please send this window to the BeamMP EasyServer issue page on GitHub.'
    return $false
}

# Downloaded programs must carry a valid digital signature from the expected company before they run.
# Stops a tampered download (or a file swapped in the temp folder) from running with admin rights.
function Assert-Signed([string]$Path, [string]$Company) {
    $sig = Get-AuthenticodeSignature -LiteralPath $Path
    $subject = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }
    if ($sig.Status -ne 'Valid' -or $subject -notmatch [regex]::Escape("O=$Company")) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "$(Split-Path $Path -Leaf) is not correctly signed by $Company (status: $($sig.Status)). The download was deleted - check your internet connection and try again."
    }
}

# Change a few dashboard settings in data\dashboard.json (keeps everything else).
function Set-DashSettings([string]$esDir, [hashtable]$values) {
    $j = Join-Path $esDir 'data\dashboard.json'
    New-Item -ItemType Directory -Force -Path (Split-Path $j) | Out-Null
    $d = [ordered]@{}
    if (Test-Path $j) {
        try { (Get-Content $j -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $d[$_.Name] = $_.Value } } catch { }
    }
    foreach ($k in $values.Keys) { $d[$k] = $values[$k] }
    [IO.File]::WriteAllText($j, ($d | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))
}

# Ask how friends outside the home should get in, in plain words.
# Returns 'auto' (dashboard asks the router), 'manual' (user does it) or 'later'.
function Show-PortChoice([int]$port, [bool]$dashboard, [string]$current) {
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'Letting friends join from anywhere'
    $f.Size = New-Object System.Drawing.Size(600, 560)
    $f.StartPosition = 'CenterScreen'; $f.FormBorderStyle = 'FixedDialog'
    $f.MaximizeBox = $false; $f.MinimizeBox = $false
    $f.Font = New-Object System.Drawing.Font('Segoe UI', 10)
    $y = 15
    $add = {
        param($text, $x, $w, $bold, $grey)
        $l = New-Object System.Windows.Forms.Label
        $l.Text = $text; $l.Location = New-Object System.Drawing.Point($x, $script:py)
        $l.MaximumSize = New-Object System.Drawing.Size($w, 0); $l.AutoSize = $true
        if ($bold) { $l.Font = New-Object System.Drawing.Font('Segoe UI', 12, [System.Drawing.FontStyle]::Bold) }
        if ($grey) { $l.ForeColor = [System.Drawing.Color]::DimGray }
        $f.Controls.Add($l); $script:py += $l.Height + 6
    }
    $script:py = $y
    & $add 'How should friends outside your home get in?' 20 540 $true $false
    & $add ("Friends on your Wi-Fi can join straight away. Friends somewhere else need your router to let them through to this computer on port $port " +
            "(this is called port forwarding). Pick one - you can change it later on the dashboard's Health page.") 20 540 $false $false
    $script:py += 6
    $radio = {
        param($text, $desc)
        $r = New-Object System.Windows.Forms.RadioButton
        $r.Text = $text; $r.AutoSize = $true
        $r.Font = New-Object System.Drawing.Font('Segoe UI', 10, [System.Drawing.FontStyle]::Bold)
        $r.Location = New-Object System.Drawing.Point(20, $script:py)
        $f.Controls.Add($r); $script:py += 26
        & $add $desc 40 520 $false $true
        $script:py += 8
        return $r
    }
    $autoDesc = if ($dashboard) {
        "The dashboard asks your router to open port $port for this computer - no router settings page needed. Most home routers allow this (it's called UPnP).`n" +
        "- It only opens when you invite friends (Copy invite in the dashboard, or /join in your Discord) and closes by itself 30 minutes after the last player leaves.`n" +
        "- Only this one game port is touched. Nothing else on your router changes.`n" +
        "- If your router says no, the Health page tells you and shows how to do it by hand."
    } else { 'Needs the web dashboard - tick "Install the web dashboard" on the first screen to use this.' }
    $rAuto = & $radio 'Do it for me (recommended)' $autoDesc
    $rAuto.Enabled = $dashboard
    $rMan = & $radio "I'll do it myself" ("You open your router's settings page and add the forward yourself. When the install is finished, " +
                                          "this window shows exactly what to type in, and the help page opens.")
    $rLater = & $radio 'Not now' 'Only people on your Wi-Fi can join for now. Nothing is changed on your router.'
    if ($current -eq 'manual') { $rMan.Checked = $true } elseif ($current -eq 'later' -or -not $dashboard) { $rLater.Checked = $true } else { $rAuto.Checked = $true }
    $script:py += 6
    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = 'Continue'; $ok.Width = 140; $ok.Height = 36
    $ok.Font = New-Object System.Drawing.Font('Segoe UI', 10, [System.Drawing.FontStyle]::Bold)
    $ok.Location = New-Object System.Drawing.Point(420, $script:py)
    $ok.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $f.AcceptButton = $ok; $f.Controls.Add($ok)
    $f.ClientSize = New-Object System.Drawing.Size(580, ($script:py + 50))
    [void]$f.ShowDialog()
    if ($rAuto.Checked) { return 'auto' } elseif ($rMan.Checked) { return 'manual' } else { return 'later' }
}

function Install-Dashboard($dir, [hashtable]$preset = $null) {
    Step 'Installing the web dashboard'
    $esDir = Join-Path $dir 'EasyServer'
    $pyDir = Join-Path $esDir 'python'
    $pyw = Join-Path $pyDir 'pythonw.exe'
    # A Python that another Windows account put there (in a folder made before the install) is not
    # reused: it would run as you at every logon. It is deleted and downloaded fresh.
    $ci = [StringComparison]::OrdinalIgnoreCase
    if ($script:EsForeign | Where-Object { ($_ + '\').StartsWith($pyDir + '\', $ci) -or ($pyDir + '\').StartsWith($_ + '\', $ci) }) {
        Warn 'The Python in this folder came from another Windows account - downloading a fresh one.'
        Remove-EsTree $pyDir
        if (Test-Path $pyDir) { throw "Could not remove $pyDir" }
    }
    # A Python of another version than this release is made for (3.12 when it wants 3.13) is replaced
    # too. A release that needs a newer Python does not install itself from the dashboard: it says
    # "run the installer", so the installer has to be what brings it.
    $pyVer = [regex]::Match($PythonUrl, '/python-(\d+)\.(\d+)\.')
    if ($pyVer.Success -and (Test-Path $pyw) -and -not (Test-Path (Join-Path $pyDir "python$($pyVer.Groups[1].Value)$($pyVer.Groups[2].Value).dll"))) {
        Write-Host '  The Python in this folder is another version - replacing it.'
        Stop-EsSelfUpdate $esDir; Stop-Dashboard        # both run with it, and a running program can't be deleted
        Start-Sleep -Milliseconds 500
        Remove-EsTree $pyDir
        if (Test-Path $pyDir) { throw "Could not remove $pyDir" }
    }
    if (-not (Test-Path $pyw)) {
        Write-Host '  Downloading portable Python (about 10 MB)...'
        $zip = Join-Path $env:TEMP ('easyserver-python-' + [guid]::NewGuid().ToString('N') + '.zip')
        Invoke-WebRequest -Uri $PythonUrl -OutFile $zip -UseBasicParsing
        New-Item -ItemType Directory -Force -Path $pyDir | Out-Null
        Expand-Archive -Path $zip -DestinationPath $pyDir -Force
        Remove-Item $zip -ErrorAction SilentlyContinue
        if (-not (Test-Path $pyw)) { throw 'Portable Python could not be unpacked' }
    }
    # checked every time, also for a Python that was already there (not only right after the download)
    try {
        foreach ($exe in 'python.exe', 'pythonw.exe') { Assert-Signed (Join-Path $pyDir $exe) 'Python Software Foundation' }
    } catch {
        Remove-EsTree $pyDir
        throw
    }
    Ok 'Portable Python ready'
    Stop-EsSelfUpdate $esDir
    Stop-Dashboard
    if ($preset) { Set-DashSettings $esDir $preset }
    $src = Find-DashboardSource
    $dst = Join-Path $esDir 'dashboard'
    New-Item -ItemType Directory -Force -Path $dst, (Join-Path $esDir 'data') | Out-Null
    Copy-EsDashboard $src $dst
    # dashboard translations (a missing one just means that language shows English)
    $langSrc = Join-Path $src 'lang'
    if (Test-Path $langSrc) {
        New-Item -ItemType Directory -Force -Path (Join-Path $dst 'lang') | Out-Null
        Copy-Item -Force (Join-Path $langSrc '*.json') (Join-Path $dst 'lang')
    }
    # the "New in" cards on the Overview after an update
    $news = Join-Path $src 'whatsnew.json'
    if (Test-Path $news) { Copy-Item -Force $news (Join-Path $dst 'whatsnew.json') }
    # the ready-made mod packs (Mods page)
    $packs = Join-Path $src 'modpacks.json'
    if (Test-Path $packs) { Copy-Item -Force $packs (Join-Path $dst 'modpacks.json') }
    # the server styles (Config page)
    $styles = Join-Path $src 'styles.json'
    if (Test-Path $styles) { Copy-Item -Force $styles (Join-Path $dst 'styles.json') }
    # player statistics plugin, runs inside the BeamMP server
    $plug = Join-Path $dir 'Resources\Server\EasyServerStats'
    New-Item -ItemType Directory -Force -Path $plug | Out-Null
    Copy-Item -Force (Join-Path $src 'EasyServerStats\main.lua') (Join-Path $plug 'main.lua')
    # extra servers made in the dashboard get the same plugin
    Get-ChildItem -Path (Join-Path $dir 'servers') -Directory -ErrorAction SilentlyContinue | ForEach-Object {
        $p = Join-Path $_.FullName 'Resources\Server\EasyServerStats'
        New-Item -ItemType Directory -Force -Path $p | Out-Null
        Copy-Item -Force (Join-Path $src 'EasyServerStats\main.lua') (Join-Path $p 'main.lua')
    }
    Ok 'Dashboard files installed'

    # firewall: the dashboard itself only lets in your home network unless you allow more
    Get-NetFirewallRule -DisplayName "$FwPrefix Dashboard" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName "$FwPrefix Dashboard" -Direction Inbound -Protocol TCP -LocalPort $DashPort -Action Allow -Profile Any | Out-Null

    # start at logon, hidden, as you (not as admin)
    Unregister-ScheduledTask -TaskName $DashTask -Confirm:$false -ErrorAction SilentlyContinue
    $action  = New-ScheduledTaskAction -Execute $pyw -Argument "`"$(Join-Path $dst 'dashboard.py')`"" -WorkingDirectory $dst
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $DashTask -Action $action -Trigger $trigger -Settings $set -RunLevel Limited | Out-Null
    Start-ScheduledTask -TaskName $DashTask
    Ok 'Dashboard starts automatically when you log in'
    Install-Guard $esDir
    [void](Test-Dashboard $esDir)

    $url = Join-Path ([Environment]::GetFolderPath('Desktop')) 'BeamMP Dashboard.url'
    [IO.File]::WriteAllText($url, "[InternetShortcut]`r`nURL=http://localhost:$DashPort/`r`nIconFile=$env:SystemRoot\System32\shell32.dll`r`nIconIndex=13`r`n")
    Ok '"BeamMP Dashboard" shortcut is on your desktop'
}

function Remove-Firewall {
    Get-NetFirewallRule -DisplayName "$FwPrefix*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
}

function Get-Shortcuts {
    $desk = [Environment]::GetFolderPath('Desktop')
    return @{
        Start  = Join-Path $desk 'Start BeamMP Server.lnk'
        Folder = Join-Path $desk 'BeamMP Server Folder.lnk'
        Mods   = Join-Path $desk 'Drop BeamMP Mods Here.lnk'
        Dash   = Join-Path $desk 'BeamMP Dashboard.url'
    }
}

# =============================================================================
#  UNINSTALL
# =============================================================================
# the helper for opening files safely; without it nothing below may touch a folder
try { Initialize-EsFs } catch { Warn "Windows did not let the installer load its file helper: $($_.Exception.Message)"; $script:EsFailed = $true; Finish }
# before anything below reads where the server is
try { Clear-EsForeignState } catch { Warn $_.Exception.Message; $script:EsFailed = $true; Finish }

if ($Uninstall) {
    $dir = Get-InstallDir
    Step 'Removing BeamMP EasyServer'
    Stop-OwnServer $dir
    Stop-Dashboard
    Stop-Tunnel $dir
    # the playit.gg program and the key file it was started with go even when the server folder stays
    Remove-EsTree (Join-Path $dir 'EasyServer\data\tunnel')
    Unregister-ScheduledTask -TaskName $DashTask -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $GuardTask -Confirm:$false -ErrorAction SilentlyContinue
    Remove-Firewall; Ok 'Firewall rules removed'
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue; Ok 'Autostart removed'
    $sc = Get-Shortcuts
    Remove-Item $sc.Start, $sc.Folder, $sc.Mods, $sc.Dash -ErrorAction SilentlyContinue; Ok 'Shortcuts removed'
    $a = Read-Host "Also delete the server folder with your settings and mods ($dir)? (y/N)"
    if ($a -match '^[Yy]') {
        # mods on another drive: only the links to them go with the server folder
        $linked = @(Get-Item -Force -Path (Join-Path $dir 'Resources\Client'), (Join-Path $dir 'Resources\Client-disabled'),
            (Join-Path $dir 'servers\*\Resources\Client'), (Join-Path $dir 'servers\*\Resources\Client-disabled') -ErrorAction SilentlyContinue |
            Where-Object { $_.LinkType } | ForEach-Object { "$($_.Target)" -replace '\\Client(-disabled)?$', '' } | Where-Object { $_ } | Sort-Object -Unique)
        Remove-EsTree $dir; Ok 'Folder deleted'
        foreach ($x in $linked) { Warn "This folder with mods is still there. Delete it yourself if you don't need it: $x" }
    }
    Remove-EsTree (Split-Path $StateFile)
    Write-Host ''; Write-Host 'BeamMP EasyServer removed.' -ForegroundColor Green
    Finish
}

# =============================================================================
#  RESET DASHBOARD LOGIN (forgot password / lost the two-step phone)
# =============================================================================
if ($ResetLogin) {
    $dir = Get-InstallDir
    Step 'Resetting the dashboard login'
    Set-EsSecret $dir 'TOTP_SECRET' ''
    Set-EsSecret $dir 'MODS_PASSWORD' ''
    # the dashboard stops first: while it runs it writes dashboard.json again from its memory, and could put
    # back what is switched off below
    Stop-Dashboard
    Stop-Tunnel $dir
    $j = Join-Path $dir 'EasyServer\data\dashboard.json'
    try {
        if (Test-Path $j) {
            $d = Get-Content $j -Raw | ConvertFrom-Json
            $d.remote_enabled = $false
            # while "Join without port forwarding" is on, this computer's own browser isn't trusted to make the new
            # password (the tunnel arrives from 127.0.0.1 too): switch it off, or nobody could log in again
            if ($d.PSObject.Properties['tunnel_on']) { $d.tunnel_on = $false }
            [IO.File]::WriteAllText($j, ($d | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
        }
    } finally {
        # whatever happened above, the dashboard comes back
        Start-ScheduledTask -TaskName $DashTask -ErrorAction SilentlyContinue
    }
    Ok 'Password and two-step login removed, internet access and "Join without port forwarding" turned off'
    Write-Host '  Open http://localhost:30815 on THIS computer to create a new password.'
    Start-Sleep -Seconds 2
    Start-Process 'http://localhost:30815/'
    Finish
}

# =============================================================================
#  UPDATE
# =============================================================================
if ($Update) {
    $dir = Get-InstallDir
    Write-Host "  BeamMP EasyServer v$EasyVersion - updating $dir"
    if (-not (Test-Path (Join-Path $dir 'BeamMP-Server.exe'))) {
        Warn "No server found in $dir - run Install-BeamMP-Server.bat first."; $script:EsFailed = $true; Finish
    }
    # asked now: Protect-EsFolder deletes program files that another Windows account put there
    $hadDash = Test-Path (Join-Path $dir 'EasyServer\python\pythonw.exe')
    try {
        Protect-EsFolder $dir
        if (Test-Path (Split-Path $StateFile)) { Protect-EsFolder (Split-Path $StateFile) -AdminOnly }
    } catch { Warn $_.Exception.Message; $script:EsFailed = $true; Finish }
    Show-EsForeign
    try { Download-Server $dir } catch { Warn "The server download failed: $($_.Exception.Message)"; $script:EsFailed = $true; Finish }
    [void](Copy-EsScripts $dir)
    if ($hadDash) {
        try { Install-Dashboard $dir } catch { Warn "Dashboard update failed: $($_.Exception.Message)"; $script:EsFailed = $true }
    }
    if ($Unattended) { Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }
    Ok 'Updated. Start it again with the "Start BeamMP Server" shortcut (or from the dashboard).'
    Finish
}

# =============================================================================
#  INSTALL - setup window
# =============================================================================
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$maps = @('gridmap_v2','west_coast_usa','east_coast_usa','utah','italy','jungle_rock_island',
          'industrial','small_island','automation_test_track','hirochi_raceway',
          'johnson_valley','derby','driver_training')

# Pre-fill from an existing install
$prevDir = Get-InstallDir
$prev = @{ Name = "$env:COMPUTERNAME BeamMP Server"; AuthKey = ''; Map = 'gridmap_v2'; MaxPlayers = 8; MaxCars = 1; Port = 30814; Private = $false }
$prevCfg = Join-Path $prevDir 'ServerConfig.toml'
if (Test-Path $prevCfg) {
    $txt = [IO.File]::ReadAllText($prevCfg)
    if ($txt -match '(?m)^\s*Name\s*=\s*"(.*)"')        { $prev.Name = $matches[1] -replace '\\"','"' -replace '\\\\','\' }
    if ($txt -match '(?m)^\s*AuthKey\s*=\s*"([^"]+)"')   { $prev.AuthKey = $matches[1] }   # old plain-text key: will be moved to encrypted storage
    if ($txt -match '(?m)^\s*Map\s*=\s*"/levels/([^/]+)/') { $prev.Map = $matches[1] }
    if ($txt -match '(?m)^\s*MaxPlayers\s*=\s*(\d+)')   { $prev.MaxPlayers = [int]$matches[1] }
    if ($txt -match '(?m)^\s*MaxCars\s*=\s*(\d+)')      { $prev.MaxCars = [int]$matches[1] }
    if ($txt -match '(?m)^\s*Port\s*=\s*(\d+)')         { $prev.Port = [int]$matches[1] }
    if ($txt -match '(?m)^\s*Private\s*=\s*true')       { $prev.Private = $true }
}

if ($Unattended) {
    # The same answers as pressing Install straight away (an earlier install's settings are kept)
    $prevPorts = 'auto'
    $prevJson = Join-Path $prevDir 'EasyServer\data\dashboard.json'
    if (Test-Path $prevJson) {
        try { if (-not (Get-Content $prevJson -Raw | ConvertFrom-Json).upnp_on) { $prevPorts = 'manual' } } catch { }
    }
    $nm = ($ServerName -replace '[\x00-\x1f"]', '').Trim()
    $cfg = @{
        Name = $(if ($nm) { $nm.Substring(0, [Math]::Min(60, $nm.Length)) } else { $prev.Name })
        Key = ''; VtKey = ''; Map = $prev.Map; Players = $prev.MaxPlayers; Cars = $prev.MaxCars; Port = $prev.Port
        Dir = $prevDir; Private = $prev.Private; Auto = $true; StartNow = $true; Dash = $true; Ports = $prevPorts
    }
} else {
$font = New-Object System.Drawing.Font('Segoe UI', 10)
$form = New-Object System.Windows.Forms.Form
$form.Text = "BeamMP EasyServer v$EasyVersion"
$form.Size = New-Object System.Drawing.Size(560, 640)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.Font = $font

$y = 15
function Add-Label($text, $bold = $false) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $text; $l.AutoSize = $true
    $l.Location = New-Object System.Drawing.Point(20, $script:y)
    if ($bold) { $l.Font = New-Object System.Drawing.Font('Segoe UI', 13, [System.Drawing.FontStyle]::Bold) }
    $form.Controls.Add($l); return $l
}
function Add-Row($label, $control, $width = 300) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $label; $l.AutoSize = $true
    $l.Location = New-Object System.Drawing.Point(20, ($script:y + 3))
    $form.Controls.Add($l)
    $control.Location = New-Object System.Drawing.Point(190, $script:y)
    $control.Width = $width
    $form.Controls.Add($control)
    $script:y += 36
}

[void](Add-Label 'Set up your BeamMP server' $true); $y += 38

$tbName = New-Object System.Windows.Forms.TextBox; $tbName.Text = $prev.Name
Add-Row 'Server name' $tbName

$haveKey = [bool](Read-EsSecretsRaw $prevDir).ContainsKey('BEAMMP_AUTH_KEY')
$haveVt  = [bool](Read-EsSecretsRaw $prevDir).ContainsKey('VT_API_KEY')
$tbKey = New-Object System.Windows.Forms.TextBox; $tbKey.UseSystemPasswordChar = $true; $tbKey.Text = $prev.AuthKey
Add-Row 'AuthKey' $tbKey 230
# 1.26.0 (F-10): a pasted key shows only dots, so "Show" lets people check that the paste worked
$chkShowKey = New-Object System.Windows.Forms.CheckBox
$chkShowKey.Text = 'Show'; $chkShowKey.AutoSize = $true
$chkShowKey.Location = New-Object System.Drawing.Point(430, ($y - 34))
$chkShowKey.add_CheckedChanged({ $tbKey.UseSystemPasswordChar = -not $chkShowKey.Checked })
$form.Controls.Add($chkShowKey)

$link = New-Object System.Windows.Forms.LinkLabel
$link.Text = 'Get a free AuthKey (log in with Discord, Keys -> +)'
if ($haveKey) { $link.Text = 'Saved encrypted - leave empty to keep it. Get a new key' }
$link.AutoSize = $true
$link.Location = New-Object System.Drawing.Point(187, ($y - 8))
$link.add_LinkClicked({ Start-Process $KeymasterUrl })
$form.Controls.Add($link); $y += 20

$keyNote = New-Object System.Windows.Forms.Label
$keyNote.Text = 'Your keys are saved encrypted.'
$keyNote.AutoSize = $true; $keyNote.ForeColor = [System.Drawing.Color]::DimGray
$keyNote.Location = New-Object System.Drawing.Point(190, $y); $form.Controls.Add($keyNote); $y += 30

$cbMap = New-Object System.Windows.Forms.ComboBox
$cbMap.DropDownStyle = 'DropDown'   # allows typing a mod map name
[void]$cbMap.Items.AddRange($maps); $cbMap.Text = $prev.Map
Add-Row 'Map' $cbMap

$nPlayers = New-Object System.Windows.Forms.NumericUpDown
$nPlayers.Minimum = 1; $nPlayers.Maximum = 100; $nPlayers.Value = $prev.MaxPlayers
Add-Row 'Max players' $nPlayers 80

$chkPublic = New-Object System.Windows.Forms.CheckBox
$chkPublic.Text = 'Show in the public BeamMP server list'; $chkPublic.AutoSize = $true
$chkPublic.Checked = -not $prev.Private
$chkPublic.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($chkPublic); $y += 30

$chkAuto = New-Object System.Windows.Forms.CheckBox
$chkAuto.Text = 'Start the server automatically when I log in'; $chkAuto.AutoSize = $true
$chkAuto.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($chkAuto); $y += 30

$chkStart = New-Object System.Windows.Forms.CheckBox
$chkStart.Text = 'Start the server when setup is done'; $chkStart.AutoSize = $true; $chkStart.Checked = $true
$chkStart.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($chkStart); $y += 30

$chkDash = New-Object System.Windows.Forms.CheckBox
$chkDash.Text = 'Install the web dashboard (manage the server from any PC or phone)'; $chkDash.AutoSize = $true; $chkDash.Checked = $true
$chkDash.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($chkDash); $y += 34

# 1.26.0 (F-10): what most people never change sits under "More options", closed at first
# (open at once when an earlier install changed one of them). All of it is in the dashboard too.
$moreLink = New-Object System.Windows.Forms.LinkLabel
$moreLink.Text = 'More options (cars per player, port, folder, virus check)'; $moreLink.AutoSize = $true
$moreLink.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($moreLink); $y += 30

$more = New-Object System.Windows.Forms.Panel
$more.Location = New-Object System.Drawing.Point(0, $y); $more.Width = 540
$form.Controls.Add($more)
$py = 0
function Add-MoreRow($label, $control, $width = 300) {
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $label; $l.AutoSize = $true
    $l.Location = New-Object System.Drawing.Point(20, ($script:py + 3))
    $more.Controls.Add($l)
    $control.Location = New-Object System.Drawing.Point(190, $script:py)
    $control.Width = $width
    $more.Controls.Add($control)
    $script:py += 36
}

$nCars = New-Object System.Windows.Forms.NumericUpDown
$nCars.Minimum = 1; $nCars.Maximum = 20; $nCars.Value = $prev.MaxCars
Add-MoreRow 'Cars per player' $nCars 80

$nPort = New-Object System.Windows.Forms.NumericUpDown
$nPort.Minimum = 1024; $nPort.Maximum = 65535; $nPort.Value = $prev.Port
Add-MoreRow 'Port' $nPort 100

$tbDir = New-Object System.Windows.Forms.TextBox; $tbDir.Text = $prevDir
Add-MoreRow 'Install folder' $tbDir

$tbVt = New-Object System.Windows.Forms.TextBox; $tbVt.UseSystemPasswordChar = $true
Add-MoreRow 'VirusTotal key' $tbVt
$vtLink = New-Object System.Windows.Forms.LinkLabel
$vtLink.Text = 'Optional extra virus check for mods - get a free key'
if ($haveVt) { $vtLink.Text = 'Saved encrypted - leave empty to keep it ("off" removes it)' }
$vtLink.AutoSize = $true
$vtLink.Location = New-Object System.Drawing.Point(187, ($py - 8))
$vtLink.add_LinkClicked({ Start-Process 'https://www.virustotal.com/gui/join-us' })
$more.Controls.Add($vtLink); $py += 30
$more.Height = $py
$more.Visible = $false
$y += 6

$btn = New-Object System.Windows.Forms.Button
$btn.Text = 'Install'; $btn.Width = 140; $btn.Height = 38
$btn.Font = New-Object System.Drawing.Font('Segoe UI', 11, [System.Drawing.FontStyle]::Bold)
$btn.Location = New-Object System.Drawing.Point(190, $y)
$btn.DialogResult = [System.Windows.Forms.DialogResult]::OK
$form.AcceptButton = $btn
$form.Controls.Add($btn)

$btnCancel = New-Object System.Windows.Forms.Button
$btnCancel.Text = 'Cancel'; $btnCancel.Width = 100; $btnCancel.Height = 38
$btnCancel.Location = New-Object System.Drawing.Point(340, $y)
$btnCancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
$form.CancelButton = $btnCancel
$form.Controls.Add($btnCancel)
$form.ClientSize = New-Object System.Drawing.Size($form.ClientSize.Width, ($y + 58))

# (open/closed is kept in $script:moreOpen: $more.Visible reads False until the window is on screen)
$script:moreOpen = $false
function Set-MoreOpen([bool]$open) {
    if ($open -eq $script:moreOpen) { return }
    $script:moreOpen = $open
    $d = if ($open) { $more.Height } else { -$more.Height }
    $more.Visible = $open
    foreach ($b in $btn, $btnCancel) { $b.Top += $d }
    $form.ClientSize = New-Object System.Drawing.Size($form.ClientSize.Width, ($form.ClientSize.Height + $d))
}
$moreLink.add_LinkClicked({ Set-MoreOpen (-not $script:moreOpen) })
if ($prev.Port -ne 30814 -or $prev.MaxCars -ne 1 -or $prevDir.TrimEnd('\') -ne $DefaultDir) { Set-MoreOpen $true }

# 1.26.0 (F-9): Install with no AuthKey asks once, because the server can't start without one
$form.add_FormClosing({
    param($s, $e)
    if ($form.DialogResult -ne [System.Windows.Forms.DialogResult]::OK -or ($tbKey.Text -replace '\s', '')) { return }
    # a key saved before counts only if it is in the folder this install goes to (More options can change it)
    $kd = $tbDir.Text.Trim().TrimEnd('\'); if (-not $kd) { $kd = $DefaultDir }
    try { if ((Read-EsSecretsRaw $kd).ContainsKey('BEAMMP_AUTH_KEY')) { return } } catch { if ($haveKey) { return } }
    $a = [System.Windows.Forms.MessageBox]::Show($form,
        "You didn't add an AuthKey. The server can't start without one.`r`n`r`nInstall anyway? You can add the key later in the dashboard (the Add AuthKey button), or by running this installer again.",
        'No AuthKey', [System.Windows.Forms.MessageBoxButtons]::YesNo, [System.Windows.Forms.MessageBoxIcon]::Question)
    if ($a -ne [System.Windows.Forms.DialogResult]::Yes) { $e.Cancel = $true; $form.DialogResult = [System.Windows.Forms.DialogResult]::None; $tbKey.Focus() | Out-Null }
})

if ($form.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Write-Host 'Cancelled.'; exit }

$cfg = @{
    Name     = $tbName.Text.Trim()
    Key      = ($tbKey.Text -replace '\s', '')
    VtKey    = ($tbVt.Text -replace '\s', '')
    Map      = ($cbMap.Text.Trim() -replace '[\\/"]', '')
    Players  = [int]$nPlayers.Value
    Cars     = [int]$nCars.Value
    Port     = [int]$nPort.Value
    Dir      = $tbDir.Text.Trim().TrimEnd('\')
    Private  = (-not $chkPublic.Checked)
    Auto     = $chkAuto.Checked
    StartNow = $chkStart.Checked
    Dash     = $chkDash.Checked
}
if (-not $cfg.Name) { $cfg.Name = "$env:COMPUTERNAME BeamMP Server" }
if (-not $cfg.Map)  { $cfg.Map = 'gridmap_v2' }
if (-not $cfg.Dir)  { $cfg.Dir = $DefaultDir }

# How friends outside the home get in (pre-select what this computer used last time)
$prevPorts = 'auto'
$prevJson = Join-Path $cfg.Dir 'EasyServer\data\dashboard.json'
if (Test-Path $prevJson) {
    try { if (-not (Get-Content $prevJson -Raw | ConvertFrom-Json).upnp_on) { $prevPorts = 'manual' } } catch { }
}
$cfg.Ports = Show-PortChoice $cfg.Port $cfg.Dash $prevPorts
}

try {
    Write-Host ''
    Write-Host "  BeamMP EasyServer v$EasyVersion - installing to $($cfg.Dir)" -ForegroundColor White

    # ---- folders ----
    Step 'Creating the server folder'
    New-Item -ItemType Directory -Force -Path $cfg.Dir, (Join-Path $cfg.Dir 'Resources\Server') | Out-Null
    # the mods folder can be a link to another drive that isn't there now: then it stays as it is
    $trouble = Get-EsModsTrouble $cfg.Dir
    if ($trouble) { Warn $trouble } else { New-Item -ItemType Directory -Force -Path (Join-Path $cfg.Dir 'Resources\Client') | Out-Null }
    New-Item -ItemType Directory -Force -Path (Split-Path $StateFile) | Out-Null
    Protect-EsFolder $cfg.Dir
    Show-EsForeign
    Protect-EsFolder (Split-Path $StateFile) -AdminOnly -Must
    Set-Content -Path $StateFile -Value $cfg.Dir
    Ok $cfg.Dir

    # ---- Visual C++ runtime ----
    Step 'Checking Microsoft Visual C++ Runtime'
    $vc = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue
    if (-not $vc) { $vc = Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64' -ErrorAction SilentlyContinue }
    if ($vc -and $vc.Installed -eq 1) {
        Ok 'Already installed'
    } else {
        Write-Host '  Installing it (takes a minute)...'
        # downloaded into the admin-only folder (locked down just above), not into TEMP: there a program
        # running as you could swap the file between the signature check and the start
        $vcTmp = Join-Path (Split-Path $StateFile) ('vc_redist-' + [guid]::NewGuid().ToString('N') + '.exe')
        Invoke-WebRequest -Uri $VcRedistUrl -OutFile $vcTmp -UseBasicParsing
        Assert-Signed $vcTmp 'Microsoft Corporation'
        $p = Start-Process -FilePath $vcTmp -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
        Remove-Item $vcTmp -ErrorAction SilentlyContinue
        if ($p.ExitCode -in 0, 1638, 3010) { Ok 'Installed' } else { Warn "Installer returned code $($p.ExitCode) - the server may still work." }
    }

    # ---- server ----
    Download-Server $cfg.Dir
    $exe = Join-Path $cfg.Dir 'BeamMP-Server.exe'

    # ---- config ----
    Step 'Saving server settings'
    function Esc($s) { return ($s -replace '\\', '\\' -replace '"', '\"') }
    $priv = if ($cfg.Private) { 'true' } else { 'false' }
    $toml = @"
# BeamMP server settings - created by BeamMP EasyServer
# Change anything here, then restart the server.
# The AuthKey is NOT stored here: it is kept encrypted (Windows DPAPI).

[General]
Name = "$(Esc $cfg.Name)"
Port = $($cfg.Port)
AuthKey = "" # stored encrypted - run Install-BeamMP-Server.bat to change it
AllowGuests = true
LogChat = true
Debug = false
IP = "::"
Private = $priv
InformationPacket = true
Map = "/levels/$($cfg.Map)/info.json"
Description = "Hosted with BeamMP EasyServer"
MaxCars = $($cfg.Cars)
MaxPlayers = $($cfg.Players)
ResourceFolder = "Resources"
Tags = "Freeroam"

[Misc]
ImScaredOfUpdates = false
UpdateReminderTime = "30s"
"@
    [IO.File]::WriteAllText((Join-Path $cfg.Dir 'ServerConfig.toml'), ($toml -replace "`r?`n", "`r`n"), (New-Object Text.UTF8Encoding $false))
    Ok 'ServerConfig.toml written'

    # ---- encrypted keys ----
    Step 'Saving your keys encrypted'
    if ($cfg.Key) {
        if ($cfg.Key -match '^[A-Za-z0-9-]+$') { Set-EsSecret $cfg.Dir 'BEAMMP_AUTH_KEY' $cfg.Key; Ok "AuthKey saved encrypted ($(Hide-EsKey $cfg.Key))" }
        else { Warn 'That AuthKey has unexpected characters - not saved.' }
    }
    if ($cfg.VtKey -eq 'off') { Set-EsSecret $cfg.Dir 'VT_API_KEY' ''; Ok 'VirusTotal check turned off' }
    elseif ($cfg.VtKey) {
        if ($cfg.VtKey -match '^[a-fA-F0-9]{64}$') { Set-EsSecret $cfg.Dir 'VT_API_KEY' $cfg.VtKey.ToLowerInvariant(); Ok "VirusTotal key saved encrypted ($(Hide-EsKey $cfg.VtKey))" }
        else { Warn "That doesn't look like a VirusTotal key (64 letters/numbers) - not saved." }
    }
    $hasAuthKey = [bool](Read-EsSecretsRaw $cfg.Dir).ContainsKey('BEAMMP_AUTH_KEY')
    if (-not $hasAuthKey) { Warn 'No AuthKey yet - the server can''t start without one.' }

    # ---- firewall ----
    Step "Opening port $($cfg.Port) in Windows Firewall"
    Remove-Firewall
    New-NetFirewallRule -DisplayName "$FwPrefix TCP" -Direction Inbound -Protocol TCP -LocalPort $cfg.Port -Action Allow -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName "$FwPrefix UDP" -Direction Inbound -Protocol UDP -LocalPort $cfg.Port -Action Allow -Profile Any | Out-Null
    New-NetFirewallRule -DisplayName "$FwPrefix App" -Direction Inbound -Program $exe -Action Allow -Profile Any | Out-Null
    Ok 'Firewall rules added'

    # ---- shortcuts ----
    Step 'Creating desktop shortcuts'
    $sc = Get-Shortcuts
    $shell = New-Object -ComObject WScript.Shell
    $esDir = Copy-EsScripts $cfg.Dir
    $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $startPs = Join-Path $esDir 'start-server.ps1'
    $l = $shell.CreateShortcut($sc.Start)
    $l.TargetPath = $psExe
    $l.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$startPs`""
    $l.WorkingDirectory = $cfg.Dir; $l.IconLocation = "$exe,0"
    $l.Description = 'Check mods for viruses and start the BeamMP server'
    $l.Save()
    $l = $shell.CreateShortcut($sc.Folder)
    $l.TargetPath = $cfg.Dir; $l.Description = 'Server settings and mods'
    $l.Save()
    # drag & drop mod helper
    $addMods = Join-Path $esDir 'add-mods.ps1'
    $l = $shell.CreateShortcut($sc.Mods)
    $l.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $l.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$addMods`""
    $l.WorkingDirectory = $cfg.Dir
    $l.IconLocation = "$env:SystemRoot\System32\shell32.dll,45"
    $l.Description = 'Drag mod .zip files onto this icon. Double-click to open the mods folder.'
    $l.Save()
    Ok '"Start BeamMP Server", "BeamMP Server Folder" and "Drop BeamMP Mods Here" are on your desktop'

    # ---- autostart ----
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if ($cfg.Auto) {
        Step 'Setting up autostart'
        $action  = New-ScheduledTaskAction -Execute $psExe -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$startPs`"" -WorkingDirectory $cfg.Dir
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $set -RunLevel Limited | Out-Null
        Ok 'Server will start when you log in'
    }

    # ---- dashboard ----
    $dashOk = $false
    $newPw = ''
    if ($Unattended -and $cfg.Dash -and -not (Read-EsSecretsRaw $cfg.Dir).ContainsKey('MODS_PASSWORD')) {
        $abc = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        $buf = New-Object byte[] 16
        $rng.GetBytes($buf)
        $newPw = -join ($buf | ForEach-Object { $abc[$_ % $abc.Length] })
        Set-EsSecret $cfg.Dir 'MODS_PASSWORD' $newPw
    }
    if ($cfg.Dash) {
        $preset = if ($cfg.Ports -eq 'auto') { @{ upnp_on = $true; upnp_mode = 'needed' } } else { @{ upnp_on = $false } }
        try { Install-Dashboard $cfg.Dir $preset; $dashOk = $true }
        catch { Warn "The dashboard couldn't be installed: $($_.Exception.Message). The server itself works fine." }
    }

    # ---- addresses ----
    $lan = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
            Select-Object -First 1).IPAddress
    # start through the shortcut via Explorer so it runs as you (not as admin);
    # that way the mod tool can restart it later.
    # 1.26.0 (F-9): not without an AuthKey - the BeamMP server would stop by itself after a few seconds.
    if ($cfg.StartNow -and $hasAuthKey) {
        if ($Unattended) { Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }   # no desktop to start it from
        else { Start-Process explorer.exe -ArgumentList "`"$($sc.Start)`"" }
    }

    Write-Host ''
    Write-Host '  All done!' -ForegroundColor Green
    Write-Host ''
    if (-not $hasAuthKey) {
        Write-Host '  Your server needs an AuthKey before it can start, so it was not started.' -ForegroundColor Yellow
        if ($dashOk) { Write-Host '  Add it in the dashboard (the Add AuthKey button), or run this installer again.' -ForegroundColor Yellow }
        else { Write-Host '  Run this installer again and paste the key into the AuthKey box.' -ForegroundColor Yellow }
        Write-Host "  Get a free key here: $KeymasterUrl"
        Write-Host ''
    }
    # 1.26.0 (F-8): no "friends over the internet" address here: it doesn't work until the port is open,
    # and people share screenshots of this window. Copy invite on the dashboard gives the right one.
    Write-Host "  Friends on the same Wi-Fi connect to:   $($lan):$($cfg.Port)"
    if ($dashOk) { Write-Host '  Friends from outside your home: open the dashboard and press Copy invite.' }
    if ($cfg.Ports -eq 'auto' -and $dashOk) {
        Write-Host "    -> The dashboard opens port $($cfg.Port) on your router when you invite friends" -ForegroundColor Cyan
        Write-Host '       (Copy invite, or /join in Discord) and closes it 30 minutes after the last player leaves.'
        Write-Host "       Check that your router said yes: dashboard -> Health -> Automatic port forwarding."
    } elseif ($cfg.Ports -eq 'manual' -or $cfg.Ports -eq 'auto') {
        $gw = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1).NextHop
        Write-Host ''
        Write-Host '  Set up port forwarding on your router:' -ForegroundColor Cyan
        Write-Host "    1. Open your router's settings page: http://$(if ($gw) { $gw } else { '192.168.0.1' })  (the login is often on a sticker on the router)"
        Write-Host '    2. Find "Port forwarding" (sometimes called "Virtual server" or "NAT").'
        Write-Host "    3. Add a rule:  port $($cfg.Port)  -  protocol TCP and UDP (or Both)  -  to $lan"
        Write-Host '    4. Save. Test it on the dashboard''s Health page.'
        Write-Host '    Stuck? Search "<your router model> port forwarding".'
        if (-not $Unattended) { try { Start-Process 'https://csabika-dev.github.io/beammp-easyserver/help.html#friends-cant-join' } catch { } }
    } else {
        Write-Host "    -> Not set up yet. When you want it: dashboard -> Health -> Automatic port forwarding."
    }
    Write-Host ''
    if ($dashOk) {
        Write-Host '  Dashboard:           ' -NoNewline; Write-Host "http://localhost:$DashPort  (double-click 'BeamMP Dashboard' on your desktop)" -ForegroundColor Cyan
        Write-Host "                       other devices at home: http://$($lan):$DashPort"
        if ($newPw) {
            Write-Host "    Password:  $newPw"
            Write-Host '                       (change it in the dashboard: click your name -> My account)'
        } elseif ($Unattended) {
            Write-Host '                       Log in with the password it already had.'
        } else {
            Write-Host '                       The first time you open it, create a password.'
            Start-Sleep -Seconds 2
            Start-Process "http://localhost:$DashPort/"
        }
    }
    Write-Host '  Add mods:            drag .zip files onto "Drop BeamMP Mods Here" on your desktop'
    Write-Host '  Mods folder:         ' -NoNewline; Write-Host (Join-Path $cfg.Dir 'Resources\Client')
    Write-Host '  Update later:        Update-BeamMP-Server.bat'
    Write-Host '  Already run a BeamMP server on this PC? Dashboard -> Servers -> Import a BeamMP server.'
    Write-Host '  Remove:              Uninstall-BeamMP-Server.bat'
} catch {
    Write-Host ''
    Write-Host "  [ERROR] $($_.Exception.Message)" -ForegroundColor Red
    $script:EsFailed = $true
    Write-Host '  If this keeps happening, open an issue on GitHub with this message.'
}
Finish
