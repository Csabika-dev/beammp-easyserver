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
$MoveFile     = Join-Path $env:ProgramData 'BeamMP-EasyServer\move.json'     # a move to another folder: what is under way, or where the old copy is
$MoveSign     = 'easyserver-move.txt'                                        # lies in a copy that is not finished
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
function Get-InstallDir([switch]$Stored) {      # -Stored: what the file says, also when that folder is not there ('' = nothing believed)
    try {
        $h = [EsFs]::Open($StateFile, $false, 4)
        try {
            if (-not [EsFs]::IsDir($h) -and -not [EsFs]::IsLink($h) -and (Get-EsTrusted) -contains [EsFs]::Owner($h)) {
                $d = [Text.Encoding]::Default.GetString([EsFs]::Read($h, 4096)).Trim()
                if ($d -and ($Stored -or (Test-Path $d))) { return $d }
            }
        } finally { $h.Dispose() }
    } catch { }
    if ($Stored) { return '' }
    return $DefaultDir
}

# Your server is in a folder on a drive that is not connected right now: the installer must not make a second,
# empty server in the standard folder and point everything at it. '' = go on. (A folder that is gone from a drive that is there is as before.)
function Get-EsUnpluggedProblem {
    try {
        $d = Get-InstallDir -Stored
        if (-not $d -or (Test-Path -LiteralPath $d)) { return '' }
        $root = [IO.Path]::GetPathRoot($d)
        if ($root -and -not [IO.Directory]::Exists($root)) {
            return "Your server is in $d, but drive $($root.TrimEnd('\')) is not connected. Connect it and run this installer again. If that drive is gone for good, delete the file $StateFile and run this again to make a new server."
        }
    } catch { }
    return ''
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
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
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
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool ReadFile(SafeFileHandle h, IntPtr buffer, uint size, out uint read, IntPtr overlapped);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool WriteFile(SafeFileHandle h, byte[] buffer, uint size, out uint written, IntPtr overlapped);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool FlushFileBuffers(SafeFileHandle h);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool CreateDirectoryW(string name, IntPtr sa);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DeviceIoControl(SafeFileHandle h, uint code, byte[] input, uint inputSize, byte[] output, uint outputSize, out uint returned, IntPtr overlapped);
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
        if (IsNameLink(h)) return true;
        if ((a & 0x10) != 0) return false;
        IntPtr b = Marshal.AllocHGlobal(24);
        try
        {
            if (!GetFileInformationByHandleEx(h, 1, b, 24)) throw Last();
            return Marshal.ReadInt32(b, 16) > 1;
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    // Only the junction or symbolic link. (What is in a file with a second name is its own.)
    public static bool IsNameLink(SafeFileHandle h) { uint a, t; Tag(h, out a, out t); return (a & 0x400) != 0 && (t & 0x20000000) != 0; }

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

    // ---- moving the server to another folder (Move-EsServer) ----
    static string Long(string path) { return path.StartsWith(@"\\") ? path : @"\\?\" + path; }

    // Opens a folder so that nobody can rename, move or delete it, or a folder it lies in, while it stays open.
    public static SafeFileHandle Hold(string path)
    {
        SafeFileHandle h = CreateFileW(Long(path), 0x00120081u, 3, IntPtr.Zero, 3, 0x02000000 | 0x00200000, IntPtr.Zero);
        int err = Marshal.GetLastWin32Error();
        if (h.IsInvalid) throw new Win32Exception(err);
        return h;
    }

    // { size, last change, made, attributes }
    static long[] Info(SafeFileHandle h)
    {
        IntPtr b = Marshal.AllocHGlobal(40);
        try
        {
            if (!GetFileInformationByHandleEx(h, 0, b, 40)) throw Last();
            long made = Marshal.ReadInt64(b, 0), changed = Marshal.ReadInt64(b, 16), attributes = Marshal.ReadInt32(b, 32);
            if (!GetFileInformationByHandleEx(h, 1, b, 24)) throw Last();
            return new long[] { Marshal.ReadInt64(b, 8), changed, made, attributes };
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    // Where a junction or symbolic link leads ("" when it is another kind of link).
    public static string Target(SafeFileHandle h, string folder)
    {
        byte[] b = new byte[16384];
        uint n;
        if (!DeviceIoControl(h, 0x900A8, null, 0, b, (uint)b.Length, out n, IntPtr.Zero)) throw Last();
        uint tag = BitConverter.ToUInt32(b, 0);
        int start = tag == 0xA0000003 ? 16 : tag == 0xA000000C ? 20 : 0;
        if (start == 0) return "";
        string t = Encoding.Unicode.GetString(b, start + BitConverter.ToUInt16(b, 8), BitConverter.ToUInt16(b, 10));
        if (t.StartsWith(@"\??\UNC\")) return @"\\" + t.Substring(8);
        if (t.StartsWith(@"\??\")) return t.Substring(4);
        return Path.GetFullPath(Path.Combine(folder, t));
    }

    // Makes a new junction. The folder it leads to does not have to be there (its drive can be unplugged).
    public static void MakeJunction(string path, string target)
    {
        byte[] name = Encoding.Unicode.GetBytes(@"\??\" + target), shown = Encoding.Unicode.GetBytes(target);
        byte[] b = new byte[16 + name.Length + 2 + shown.Length + 2];
        BitConverter.GetBytes(0xA0000003u).CopyTo(b, 0);
        BitConverter.GetBytes((ushort)(b.Length - 8)).CopyTo(b, 4);
        BitConverter.GetBytes((ushort)name.Length).CopyTo(b, 10);
        BitConverter.GetBytes((ushort)(name.Length + 2)).CopyTo(b, 12);
        BitConverter.GetBytes((ushort)shown.Length).CopyTo(b, 14);
        name.CopyTo(b, 16);
        shown.CopyTo(b, 18 + name.Length);
        if (!CreateDirectoryW(Long(path), IntPtr.Zero)) throw Last();
        using (SafeFileHandle h = CreateFileW(Long(path), 0x40000000u, 0, IntPtr.Zero, 3, 0x02000000 | 0x00200000, IntPtr.Zero))
        {
            int err = Marshal.GetLastWin32Error();
            if (h.IsInvalid) throw new Win32Exception(err);
            uint n;
            if (!DeviceIoControl(h, 0x900A4, b, (uint)b.Length, null, 0, out n, IntPtr.Zero)) throw Last();
        }
    }

    // One line for each thing: "D|folder", "F|size|last change|file" or "L|where it leads|link" (none of these can hold a "|").
    static string Line(SafeFileHandle h, string folder, string rel)
    {
        if (IsNameLink(h)) return "L|" + Target(h, folder) + "|" + rel;
        if (IsDir(h)) return "D|" + rel;
        long[] i = Info(h);
        return "F|" + i[0] + "|" + i[1] + "|" + rel;
    }

    // Lists an opened folder with everything in it, without following links. skip: a name in the top folder to leave out.
    // running: only a first look while the server may be running: what can't be opened (gone a moment later) is left out.
    public static void Walk(SafeFileHandle h, string path, string rel, string skip, bool running, List<string> list)
    {
        foreach (string n in List(h))
        {
            string name = n.TrimEnd('\\');
            if (rel == "" && string.Equals(name, skip, StringComparison.OrdinalIgnoreCase)) continue;
            try
            {
                using (SafeFileHandle c = OpenIn(h, path, name, n.EndsWith("\\"), 0))
                {
                    list.Add(Line(c, path, rel + name));
                    if (IsDir(c) && !IsNameLink(c)) Walk(c, path + "\\" + name, rel + name + "\\", skip, running, list);
                }
            }
            catch (Win32Exception e) { if (!running) throw new InvalidOperationException(path + "\\" + name + ": " + e.Message); }
        }
    }

    // Copies an opened folder with everything in it into "to", a folder that is there and that only administrators can write to.
    // Each thing is added to the list (as in Walk). Links are only listed.
    public static void CopyTree(SafeFileHandle h, string path, string to, string rel, string skip, List<string> list, HashAlgorithm sha, Action<long> progress)
    {
        foreach (string n in List(h))
        {
            string name = n.TrimEnd('\\'), p = path + "\\" + name, q = to + "\\" + name;
            if (rel == "" && string.Equals(name, skip, StringComparison.OrdinalIgnoreCase)) continue;
            bool dir = n.EndsWith("\\");
            try
            {
                using (SafeFileHandle c = OpenIn(h, path, name, dir, dir ? 0 : 4))
                {
                    list.Add(Line(c, path, rel + name));
                    if (IsNameLink(c)) continue;
                    if (!IsDir(c)) CopyFile(c, p, q, sha, progress);
                    else
                    {
                        if (!CreateDirectoryW(Long(q), IntPtr.Zero)) throw Last();
                        CopyTree(c, p, q, rel + name + "\\", skip, list, sha, progress);
                    }
                }
            }
            catch (Win32Exception e) { throw new InvalidOperationException(p + ": " + e.Message); }
        }
    }

    static void CopyFile(SafeFileHandle from, string path, string to, HashAlgorithm sha, Action<long> progress)
    {
        long[] info = Info(from);
        // a file that OneDrive keeps in the cloud, or that Windows Server stores packed: what is read here is not its contents
        if ((info[3] & 0x401400) != 0) throw new InvalidOperationException(path + " is not stored on this drive as a normal file (OneDrive?)");
        byte[] data = new byte[1048576];
        string want;
        using (SafeFileHandle o = CreateFileW(Long(to), 0xC0000000u, 1, IntPtr.Zero, 1, 0x00200000, IntPtr.Zero))     // 1 = a new file, never over another one
        {
            int err = Marshal.GetLastWin32Error();
            if (o.IsInvalid) throw new Win32Exception(err);
            long total = 0;
            uint n, w;
            sha.Initialize();
            while (true)
            {
                if (!ReadFile(from, data, (uint)data.Length, out n, IntPtr.Zero)) throw Last();
                if (n == 0) break;
                if (!WriteFile(o, data, n, out w, IntPtr.Zero)) throw Last();
                if (w != n) throw new InvalidOperationException(to + " could not be written");
                sha.TransformBlock(data, 0, (int)n, null, 0);
                total += n;
                progress(n);
            }
            sha.TransformFinalBlock(data, 0, 0);
            want = BitConverter.ToString(sha.Hash);
            if (total != info[0]) throw new InvalidOperationException(path + " changed while it was copied");
            SetTimes(o, info);
            if (!FlushFileBuffers(o)) throw Last();
        }
        if (HashDisk(to, data, sha) != want) throw new InvalidOperationException(to + " is not the same as the original. Check that drive.");
    }

    // The times of the original, and its read-only, hidden, system and archive marks.
    static void SetTimes(SafeFileHandle h, long[] info)
    {
        IntPtr b = Marshal.AllocHGlobal(40);
        try
        {
            for (int i = 0; i < 40; i++) Marshal.WriteByte(b, i, 0);
            Marshal.WriteInt64(b, 0, info[2]);
            Marshal.WriteInt64(b, 16, info[1]);
            int marks = (int)(info[3] & 0x27);
            Marshal.WriteInt32(b, 32, marks == 0 ? 0x80 : marks);
            if (!SetFileInformationByHandle(h, 0, b, 40)) throw Last();
        }
        finally { Marshal.FreeHGlobal(b); }
    }

    // SHA-256 of a file as it is on the drive: read past Windows' memory, which still holds what was just written.
    static string HashDisk(string path, byte[] data, HashAlgorithm sha)
    {
        IntPtr raw = Marshal.AllocHGlobal(data.Length + 4096);
        try
        {
            IntPtr buffer = new IntPtr((raw.ToInt64() + 4095) & ~4095L);
            foreach (uint direct in new uint[] { 0x20000000u, 0u })          // 0 = the ordinary way, for a drive that can't do it
            {
                using (SafeFileHandle h = CreateFileW(Long(path), 0x80000000u, 1, IntPtr.Zero, 3, 0x00200000u | direct, IntPtr.Zero))
                {
                    int err = Marshal.GetLastWin32Error();
                    if (!h.IsInvalid)
                    {
                        uint n;
                        sha.Initialize();
                        do
                        {
                            err = ReadFile(h, buffer, (uint)data.Length, out n, IntPtr.Zero) ? 0 : Marshal.GetLastWin32Error();
                            if (err == 38) err = 0;                          // "end of the file", with n = 0
                            if (err != 0) break;
                            Marshal.Copy(buffer, data, 0, (int)n);
                            sha.TransformBlock(data, 0, (int)n, null, 0);
                        } while (n == data.Length);                          // a short read is the end of the file
                        sha.TransformFinalBlock(data, 0, 0);
                        if (err == 0) return BitConverter.ToString(sha.Hash);
                    }
                    if (direct == 0 || err != 87) throw new Win32Exception(err);
                }
            }
            return "";
        }
        finally { Marshal.FreeHGlobal(raw); }
    }

    // Deletes in an opened folder only what is in the list and has not changed since (the same line as in Walk), and the
    // folders that are empty then. A link: only the link. Returns how many things stay.
    public static int DeleteKnown(SafeFileHandle h, string path, string[] list)
    {
        Dictionary<string, bool> known = new Dictionary<string, bool>(StringComparer.Ordinal);
        foreach (string line in list) known[line] = true;
        return DeleteKnown(h, path, "", known);
    }

    static int DeleteKnown(SafeFileHandle h, string path, string rel, Dictionary<string, bool> known)
    {
        int left = 0;
        foreach (string n in List(h))
        {
            string name = n.TrimEnd('\\'), p = path + "\\" + name;
            try
            {
                using (SafeFileHandle c = OpenIn(h, path, name, n.EndsWith("\\"), 2))
                {
                    int inside = 0;
                    if (IsDir(c) && !IsNameLink(c)) inside = DeleteKnown(c, p, rel + name + "\\", known);
                    if (inside == 0 && !known.ContainsKey(Line(c, path, rel + name))) inside = 1;
                    if (inside == 0) Delete(c); else left += inside;
                }
            }
            catch { left++; }
        }
        return left;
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
    # the built-in map list (new maps from the website are compared with it)
    $mapList = Join-Path $src 'maps.json'
    if (Test-Path $mapList) { Copy-Item -Force $mapList (Join-Path $dst 'maps.json') }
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
#  MOVE THE SERVER TO ANOTHER FOLDER (1.27.2)
#
#  The old folder stays the server until the copy is complete and checked. move.json (in the ProgramData folder, only
#  administrators can write it) says how far a move is:
#    copy    the new folder is a half copy (easyserver-move.txt lies in it). The old server is the server.
#    switch  the copy is complete; tasks, firewall and shortcuts are being pointed at it (see Complete-EsMove)
#    old     done. The old folder is still there: Clear-EsOldCopy asks about it once the new server runs.
# =============================================================================

# "E:/x/" -> "E:\x". '' when it isn't the full path of a folder on a drive.
function Get-EsFullDir([string]$dir) {
    $dir = $dir.Trim()
    if ($dir -notmatch '^[A-Za-z]:[\\/]') { return '' }
    try { $full = [IO.Path]::GetFullPath($dir).TrimEnd('\') } catch { return '' }
    if ($full -match '^[A-Za-z]:') { return $full }         # ("E:\con" is a device, not a folder)
    return ''
}

# Is there a server that EasyServer made in this folder?
function Test-EsInstall([string]$dir) {
    return ((Test-Path -LiteralPath (Join-Path $dir 'EasyServer') -PathType Container) -and (Test-Path -LiteralPath (Join-Path $dir 'ServerConfig.toml')))
}

function Get-EsDrive([string]$dir) {
    $d = New-Object IO.DriveInfo ($dir.Substring(0, 1))
    $r = @{ Type = "$($d.DriveType)"; Format = ''; Free = [long]0 }
    if ($d.IsReady) { $r.Format = $d.DriveFormat; $r.Free = $d.AvailableFreeSpace }
    return $r
}

function Format-EsSize([long]$bytes) {
    if ($bytes -ge 1GB) { return ('{0:N1} GB' -f ($bytes / 1GB)) }
    return ('{0:N0} MB' -f [Math]::Ceiling($bytes / 1MB))
}

# The line under the folder in the setup window.
function Get-EsFreeText([string]$dir) {
    $full = Get-EsFullDir $dir
    if (-not $full) { return '' }
    $name = $full.Substring(0, 2)
    try { $d = Get-EsDrive $full } catch { return '' }
    if (-not $d.Format) { return "There is no drive $name here" }
    $t = "Free on drive ${name} $(Format-EsSize $d.Free)"
    if ('NTFS', 'ReFS' -notcontains $d.Format) { $t += " - but it is $($d.Format), it can't protect your keys" }
    return $t
}

# What "Browse..." picked, as the install folder: in a drive or a folder with other things in it, the server gets a folder of its own.
function Get-EsPickedDir([string]$picked) {
    if (Test-EsInstall $picked) { return $picked }
    $used = $true
    try { $used = [IO.Directory]::GetFileSystemEntries($picked).Length -gt 0 } catch { }
    if ($used -or $picked -match '^[A-Za-z]:\\?$') { return (Join-Path $picked 'BeamMP-Server') }
    return $picked
}

# Replaces the old folder at the start of a path, also of one in "quotes" in a command line.
function Convert-EsPath([string]$text, [string]$from, [string]$to) {
    return [regex]::Replace($text, '(?i)(?<=^|")' + [regex]::Escape($from) + '(?=\\|"|$)', $to.Replace('$', '$$'))
}

# Writes a small file so that after a power cut the old or the new one is there, never half of it.
function Write-EsFile([string]$path, [byte[]]$bytes) {
    $tmp = "$path.new"
    $s = New-Object IO.FileStream($tmp, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $s.Write($bytes, 0, $bytes.Length); $s.Flush($true) } finally { $s.Dispose() }
    if ([IO.File]::Exists($path)) { [IO.File]::Replace($tmp, $path, [NullString]::Value) } else { [IO.File]::Move($tmp, $path) }
}

function Save-EsMove([string]$step, [string]$from, [string]$to) {
    Write-EsFile $MoveFile ([Text.Encoding]::UTF8.GetBytes((@{ step = $step; from = $from; to = $to } | ConvertTo-Json)))
}

# Read like install-dir.txt (Get-InstallDir): only a file that a trusted account wrote.
function Read-EsMove {
    try {
        $h = [EsFs]::Open($MoveFile, $false, 4)
        try {
            if ([EsFs]::IsDir($h) -or [EsFs]::IsLink($h) -or (Get-EsTrusted) -notcontains [EsFs]::Owner($h)) { return $null }
            $m = [Text.Encoding]::UTF8.GetString([EsFs]::Read($h, 16384)) | ConvertFrom-Json
        } finally { $h.Dispose() }
        if ('copy', 'switch', 'old' -contains $m.step -and $m.from -and $m.to -and $m.from -ne $m.to -and
            (Get-EsFullDir $m.from) -eq $m.from -and (Get-EsFullDir $m.to) -eq $m.to) { return $m }
    } catch { }
    return $null
}

# Why the server can't go into this folder ('' = it can). Changes nothing. Both are from Get-EsFullDir.
function Get-EsMoveProblem([string]$from, [string]$to) {
    if (-not $from) { return 'Your server is not in a normal folder on a drive of this computer, so it can''t be moved from here.' }
    if (-not $to) { return 'Type the full path of a folder on a drive of this computer, for example E:\BeamMP-Server. A network folder (\\...) can''t hold the server.' }
    if ($to -match '^[A-Za-z]:$') { return "Choose a folder, not the whole drive. For example: $to\BeamMP-Server" }
    if ($to -match '[\[\]%`*?]') { return 'Choose a folder name without the characters [ ] % ` * ?' }
    if ([Text.Encoding]::Default.GetString([Text.Encoding]::Default.GetBytes($to)) -cne $to) {
        return 'The folder name has letters that some Windows programs on this computer can''t read. Choose a name with plain letters.'
    }
    $m = Read-EsMove
    if ($m -and $m.step -eq 'old' -and [IO.Directory]::Exists($m.from)) {
        return "The old copy from your last move is still in $($m.from). Run this installer once without changing the folder and say yes when it asks to delete that copy. Then you can move the server again."
    }
    if ($m -and $m.step -eq 'copy' -and (Test-EsHalfCopy $m.to $m.from)) {
        return "A half copy from a move that stopped is still in $($m.to). Run this installer again and say yes when it asks to delete it."
    }
    $ci = [StringComparison]::OrdinalIgnoreCase
    if ("$to\".StartsWith("$from\", $ci)) { return "Choose a folder that is not inside your server folder ($from)." }
    if ("$from\".StartsWith("$to\", $ci)) { return "Your server folder ($from) is inside that folder. Choose another one." }
    foreach ($w in $env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramW6432, $env:ProgramData) {
        if ($w -and "$to\".StartsWith($w.TrimEnd('\') + '\', $ci)) { return "$w belongs to Windows. Choose a folder somewhere else." }
    }
    foreach ($w in $env:USERPROFILE, $env:PUBLIC) {
        if ($w -and ($to -eq $w.TrimEnd('\') -or $to -eq (Split-Path $w))) { return 'That is the folder of a Windows user. Choose a new folder in it, or somewhere else.' }
    }
    foreach ($w in $env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial) {
        if ($w -and "$to\".StartsWith($w.TrimEnd('\') + '\', $ci)) { return "$w is kept in the cloud by OneDrive. It would copy your keys and passwords to the internet. Choose a folder somewhere else." }
    }
    $name = $to.Substring(0, 2)
    $d = Get-EsDrive $to
    if ($d.Type -eq 'Network') { return "$name is a network drive. The server needs a drive in this computer." }
    if ($d.Type -eq 'NoRootDirectory' -or ('Fixed', 'Removable' -contains $d.Type -and -not $d.Format)) {
        return "There is no drive $name that can be used. (Network drives don't work: the server needs a drive in this computer.)"
    }
    if ('Fixed', 'Removable' -notcontains $d.Type) { return "Drive $name can't hold the server." }
    if ('NTFS', 'ReFS' -notcontains $d.Format) {
        return "Drive $name is formatted as $($d.Format). Windows can't protect your keys and passwords there: the server needs a drive formatted as NTFS."
    }
    # no junction or link on the way: what is checked here must be the place that is written to
    foreach ($w in $from, $to) {
        $p = $w
        while (-not (Test-Path -LiteralPath $p)) { $p = Split-Path $p }
        $real = [EsFs]::RealPath($p).TrimEnd('\')
        if (-not $real) { return "Windows can't open $p." }
        if ($real -ne $p.TrimEnd('\')) { return "$p is a link to $real. Use the real folder." }
        if (-not [IO.Directory]::Exists($p)) { return "$p is a file, not a folder." }
    }
    if ([IO.Directory]::Exists($to)) {
        try { $used = [IO.Directory]::GetFileSystemEntries($to).Length -gt 0 } catch { return "Windows can't open $to." }
        if ($used) { return "There is already something in $to. Choose an empty folder or a new one." }
    }
    return ''
}

# The server folder as a list of lines (see [EsFs]::Walk). -Running: a first look while the server may be running.
function Get-EsTree([string]$dir, [switch]$Running) {
    $list = New-Object 'System.Collections.Generic.List[string]'
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($dir, $true, 0)
        try { [EsFs]::Walk($h, $dir, '', $MoveSign, [bool]$Running, $list) } finally { $h.Dispose() }
    } finally { [EsFs]::Privileges($false) }
    return ,$list.ToArray()
}

# What a copy of that list needs, and what happens to its links. Problem: why it can't be copied to $to ('' = it can).
function Get-EsMovePlan([string[]]$tree, [string]$from, [string]$to) {
    $r = @{ Size = [long]0; Links = @(); Left = @(); Problem = '' }
    $files = 0; $longest = ''
    foreach ($line in $tree) {
        $x = $line.Split('|')
        $rel = $x[$x.Length - 1]
        if ($rel.Length -gt $longest.Length) { $longest = $rel }
        if ($x[0] -eq 'F') { $r.Size += [long]$x[1]; $files++ }
        if ($x[0] -ne 'L') { continue }
        # the mods folders may be on another drive (a junction): the link is made again, the mods stay where they are
        if ($rel -notmatch '^(servers\\[^\\]+\\)?Resources\\(Client|Client-disabled)$') { $r.Left += $rel }
        elseif ($x[1] -match '^[A-Za-z]:\\') { $r.Links += @{ Rel = $rel; Target = (Convert-EsPath $x[1] $from $to) } }
        else { $r.Problem = "The mods folder $from\$rel is a link to a place that EasyServer can't link to again ($($x[1])). Put the mods back into the server folder first." }
    }
    # every file takes a little more than its size; and some room has to stay free for the server to work
    $need = $r.Size + $files * 4KB + 1GB
    $free = (Get-EsDrive $to).Free
    if ($free -lt $need) { $r.Problem = "Not enough free space: drive $($to.Substring(0, 2)) has $(Format-EsSize $free), the server needs $(Format-EsSize $need)." }
    if ("$to\$longest".Length -ge 260 -and $to.Length -gt $from.Length) { $r.Problem = 'That folder name is too long for the files in your server. Choose a shorter one, for example E:\BeamMP-Server.' }
    return $r
}

# Every program that runs from the server folder, and the PowerShell windows with a script from it.
function Get-EsOwnPrograms([string]$dir) {
    $script = [regex]::Escape("$dir\EasyServer\") + '[^\\"]+\.ps1'            # (the firewall task only names the data folder: not ours to stop)
    return @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith("$dir\", [StringComparison]::OrdinalIgnoreCase)) -or
        ($_.Name -eq 'powershell.exe' -and $_.CommandLine -match $script) })
}

# Stops what EasyServer runs from the folder, and notes in $script:EsRan what has to be started again when the move fails.
function Stop-EsForMove([string]$dir) {
    $runs = Get-EsOwnPrograms $dir
    if ($runs | Where-Object { $_.CommandLine -like '*\data\selfupdate\runner.py*' }) { throw 'EasyServer is updating itself right now. Wait 5 minutes and try again.' }
    if ($runs | Where-Object { $_.CommandLine -like '*\add-mods.ps1*' }) { throw 'A window that adds mods is open. Close it and try again.' }
    $servers = @($runs | Where-Object { $_.Name -eq 'BeamMP-Server.exe' })
    # an extra server runs with a config named ...run.<id>.toml
    $extra = @($servers | Where-Object { $_.CommandLine -match 'run\.[a-z0-9]{1,12}\.toml' })
    $script:EsRan = @{ Main = ($servers.Count -gt $extra.Count); Extra = ($extra.Count -gt 0) }
    Stop-Dashboard                  # first: it would start a server that stops
    Stop-Tunnel $dir
    # a start window that is still checking the mods would start its server later
    $runs | Where-Object { $_.Name -eq 'powershell.exe' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Stop-OwnServer $dir
    for ($i = 0; $i -lt 20; $i++) {
        $left = @(Get-EsOwnPrograms $dir)
        if (-not $left.Count) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "$($left[0].Name) is still running from $dir. Close it and try again."
}

# Starts again what Stop-EsForMove stopped, from where the task and the shortcut point now.
function Start-EsStopped {
    if (-not $script:EsRan) { return }                  # nothing was stopped
    Start-ScheduledTask -TaskName $DashTask -ErrorAction SilentlyContinue
    if ($script:EsRan.Main) { Start-Process explorer.exe -ArgumentList "`"$((Get-Shortcuts).Start)`"" }
    if ($script:EsRan.Extra) { Warn 'Look at the Servers page in the dashboard: extra servers may have to be started again.' }
}

# Who may open the new folder while it is being filled. Not even you: a program running as you could put a link in it,
# and the copy (made as administrator) would go wherever that leads.
function Get-EsCopySddl { return 'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)' }
function Get-EsCopySids { return @('S-1-5-18', 'S-1-5-32-544') }       # the same two, for a folder that was there already

# Makes the new folder, locked from its first moment, with the sign that it is a half copy of ours.
function New-EsCopyFolder([string]$to, [string]$from) {
    if ([IO.Directory]::Exists($to)) { [IO.Directory]::Delete($to) }         # it is empty; a new one is nobody else's. (Fails when something is in it now.)
    New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
    $sec = New-Object Security.AccessControl.DirectorySecurity
    $sec.SetSecurityDescriptorSddlForm((Get-EsCopySddl))
    [void][IO.Directory]::CreateDirectory($to, $sec)
    # CreateDirectory does nothing to a folder that is there already (somebody may have made it a moment ago): look at it
    # through an opened handle, take it only when a trusted account owns it, and set the rights on that handle
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($to, $true, 1)
        try {
            if ([EsFs]::IsLink($h) -or -not [EsFs]::IsDir($h) -or (Get-EsTrusted) -notcontains [EsFs]::Owner($h)) { throw "Something else is using $to." }
            $sids = @(Get-EsCopySids)
            [EsFs]::Secure($h, '', $sids, @($sids | ForEach-Object { 0x1F01FF }), 0)
        } finally { $h.Dispose() }
    } finally { [EsFs]::Privileges($false) }
    if ([IO.Directory]::GetFileSystemEntries($to).Length -or [EsFs]::RealPath($to) -ne $to) { throw "Something else is using $to." }
    $text = "BeamMP EasyServer: a copy that is not finished`r`n$from`r`nThe installer makes this copy when it moves your server. If this file stays, the move stopped and the folder can be deleted.`r`n"
    try { Write-EsFile (Join-Path $to $MoveSign) ([Text.Encoding]::UTF8.GetBytes($text)) } catch { Remove-EsTree $to; throw }
}

# Is this a half copy of the server in $from, made by us, that nothing uses?
function Test-EsHalfCopy([string]$dir, [string]$from) {
    try {
        $h = [EsFs]::Open((Join-Path $dir $MoveSign), $false, 4)
        try {
            if ([EsFs]::IsDir($h) -or [EsFs]::IsLink($h) -or (Get-EsTrusted) -notcontains [EsFs]::Owner($h)) { return $false }
            $t = [Text.Encoding]::UTF8.GetString([EsFs]::Read($h, 4096)) -split "`r?`n"
        } finally { $h.Dispose() }
        return ($t[0] -like 'BeamMP EasyServer*' -and $t[1] -eq $from -and (Get-InstallDir) -ne $dir)
    } catch { return $false }
}

# Deletes a half copy. $false: it is not ours, or something in it can't be deleted now (then the sign is put back).
function Remove-EsHalfCopy([string]$dir, [string]$from) {
    if (-not (Test-EsHalfCopy $dir $from)) { return $false }
    $sign = Join-Path $dir $MoveSign
    $text = [IO.File]::ReadAllBytes($sign)
    Remove-EsTree $dir
    if (-not [IO.Directory]::Exists($dir)) { return $true }
    try { [IO.File]::WriteAllBytes($sign, $text) } catch { }
    return $false
}

# A new link has the rights of the folder it lies in: here only SYSTEM and administrators. Windows checks the link itself too, so the
# server and the dashboard (which run as you) could not list the mods behind it, and Protect-EsFolder leaves links alone.
# The folder it leads to is not changed. Same list as Protect-EsFolder gives the server folder.
function Set-EsLinkRights([string]$path) {
    $sids = @('S-1-5-18', 'S-1-5-32-544', [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($path, $true, 1)
        try {
            if (-not [EsFs]::IsNameLink($h)) { throw "$path is not the link that was just made." }
            [EsFs]::Secure($h, '', $sids, @(0x1F01FF, 0x1F01FF, 0x1301BF), 1)
        } finally { $h.Dispose() }
    } finally { [EsFs]::Privileges($false) }
}

# Copies the server and checks every file (see [EsFs]::CopyTree). Anything that is not exactly right stops it.
function Copy-EsServer([string]$from, [string]$to, [string[]]$tree, $plan) {
    $list = New-Object 'System.Collections.Generic.List[string]'
    $sha = New-Object Security.Cryptography.SHA256CryptoServiceProvider
    $at = @{ Done = [long]0; Next = [DateTime]::MinValue; All = (Format-EsSize $plan.Size) }
    $tell = [Action[long]] {
        param($n)
        $at.Done += $n
        if ([DateTime]::UtcNow -lt $at.Next) { return }
        $at.Next = [DateTime]::UtcNow.AddSeconds(1)
        Write-Host "`r  Copied and checked: $(Format-EsSize $at.Done) of $($at.All)     " -NoNewline
    }
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($from, $true, 0)
        try { [EsFs]::CopyTree($h, $from, $to, '', $MoveSign, $list, $sha, $tell) } finally { $h.Dispose() }
    } finally { [EsFs]::Privileges($false); $sha.Dispose(); Write-Host '' }
    # the old folder is still what it was, and the new one has the same folders and files with the same sizes and times
    $ord = [StringComparison]::Ordinal
    $want = $tree -join "`n"
    if (-not [string]::Equals($want, ($list.ToArray() -join "`n"), $ord) -or -not [string]::Equals($want, ((Get-EsTree $from) -join "`n"), $ord)) {
        throw "Something changed files in $from while they were copied."
    }
    $a = [string[]]@($tree | Where-Object { $_ -notmatch '^L\|' }); $b = [string[]](Get-EsTree $to)
    [Array]::Sort($a, [StringComparer]::Ordinal); [Array]::Sort($b, [StringComparer]::Ordinal)
    if (-not [string]::Equals(($a -join "`n"), ($b -join "`n"), $ord)) { throw "The copy in $to is not complete." }
    foreach ($l in $plan.Links) { [EsFs]::MakeJunction("$to\$($l.Rel)", $l.Target); Set-EsLinkRights "$to\$($l.Rel)" }
    Ok "Copied and checked: $($a.Length) files and folders, $($at.All)"
    foreach ($l in $plan.Links) { Ok "$($l.Rel) is a link to $($l.Target): made again, the mods stay there" }
    foreach ($l in $plan.Left) { Warn "Not taken along, because it is a link: $l" }
}

# Full paths in the dashboard's settings that lie in the old folder (the folder for copies of the backups, for example).
# Changed in the text of the file, so that everything else in it stays exactly as it was. A path is a text of its own
# there ("C:\\x"), and letters outside plain English can be written as \u00e1.
function Repair-EsPaths([string]$from, [string]$to) {
    $u = { param($c) '\u{0:x4}' -f [int][char]$c }
    $find = -join ($from.ToCharArray() | ForEach-Object {
        if ($_ -eq '\') { '(?:\\\\|/)' }
        elseif ([int]$_ -lt 128) { [regex]::Escape("$_") }
        else { '(?:' + $_ + '|' + [regex]::Escape((& $u ([char]::ToLowerInvariant($_)))) + '|' + [regex]::Escape((& $u ([char]::ToUpperInvariant($_)))) + ')' }
    })
    $put = -join ($to.ToCharArray() | ForEach-Object { if ($_ -eq '\') { '\\' } elseif ([int]$_ -lt 128) { "$_" } else { & $u $_ } })
    foreach ($f in @(Get-ChildItem -LiteralPath (Join-Path $to 'EasyServer\data') -Filter *.json -File -ErrorAction SilentlyContinue)) {
        $old = [IO.File]::ReadAllText($f.FullName)
        $new = [regex]::Replace($old, '(?i)(?<=")' + $find + '(?=\\\\|/|")', $put.Replace('$', '$$'))
        if (-not [string]::Equals($old, $new, [StringComparison]::Ordinal)) { Write-EsFile $f.FullName ([Text.Encoding]::UTF8.GetBytes($new)) }
    }
}

# A scheduled task that starts something in the old folder starts the same in the new one. Everything else in it stays.
function Move-EsTask([string]$name, [string]$from, [string]$to) {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if (-not $t) { return }
    $acts = @(foreach ($a in @($t.Actions)) {
        $p = @{ Execute = (Convert-EsPath $a.Execute $from $to) }
        if ($a.Arguments) { $p.Argument = Convert-EsPath $a.Arguments $from $to }
        if ($a.WorkingDirectory) { $p.WorkingDirectory = Convert-EsPath $a.WorkingDirectory $from $to }
        New-ScheduledTaskAction @p
    })
    Set-ScheduledTask -TaskName $name -Action $acts -ErrorAction Stop | Out-Null
}

function Move-EsFirewall([string]$to) {
    $r = @(Get-NetFirewallRule -DisplayName "$FwPrefix App" -ErrorAction SilentlyContinue)
    if (-not $r.Count) { return }
    New-NetFirewallRule -DisplayName "$FwPrefix App" -Direction Inbound -Program (Join-Path $to 'BeamMP-Server.exe') -Action Allow -Profile Any | Out-Null
    $r | Remove-NetFirewallRule
}

# desktop, start menu and the icons pinned to the taskbar
function Get-EsShortcutFolders {
    $f = @('Desktop', 'Programs' | ForEach-Object { [Environment]::GetFolderPath($_) })
    if ($env:APPDATA) { $f += Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar' }
    return @($f | Where-Object { $_ -and (Test-Path -LiteralPath $_) })
}
function Open-EsShortcut([string]$file) { return (New-Object -ComObject WScript.Shell).CreateShortcut($file) }

# A shortcut that can't be changed does not stop a move: the installer makes its own ones again right after it.
function Move-EsShortcuts([string]$from, [string]$to) {
    foreach ($f in @(Get-EsShortcutFolders | ForEach-Object { Get-ChildItem -LiteralPath $_ -Filter *.lnk -File -ErrorAction SilentlyContinue })) {
        try {
            $l = Open-EsShortcut $f.FullName
            $changed = $false
            foreach ($k in 'TargetPath', 'Arguments', 'WorkingDirectory', 'IconLocation') {
                $new = Convert-EsPath $l.$k $from $to
                if ($new -cne "$($l.$k)") { $l.$k = $new; $changed = $true }
            }
            if ($changed) { $l.Save() }
        } catch { Warn "The shortcut $($f.Name) still opens the old folder." }
    }
}

# Makes everything outside the server folder that names $from name $to. Can be run again, and back.
# The dashboard's task comes right after install-dir.txt: Get-EsPlaceInUse decides by it.
function Set-EsPlace([string]$from, [string]$to) {
    Write-EsFile $StateFile ([Text.Encoding]::Default.GetBytes("$to`r`n"))
    foreach ($t in $DashTask, $TaskName, $GuardTask) { Move-EsTask $t $from $to }
    Move-EsFirewall $to
    Move-EsShortcuts $from $to
}

# After a power cut in Set-EsPlace: the folder the dashboard starts from. The old one = the new one was never used.
function Get-EsPlaceInUse($move) {
    $t = Get-ScheduledTask -TaskName $DashTask -ErrorAction SilentlyContinue
    $dir = if ($t) { "$(@($t.Actions)[0].Execute)" } else { "$(Get-InstallDir)\" }
    if ($dir.StartsWith("$($move.to)\", [StringComparison]::OrdinalIgnoreCase)) { return $move.to }
    return $move.from
}

# At every start of the installer: finishes or takes back a move that a power cut stopped while it was switching over.
# In the other steps only one folder is in use and there is nothing to repair.
function Complete-EsMove {
    $m = Read-EsMove
    if (-not $m) { return }
    $switch = $m.step -eq 'switch'
    if ($m.step -eq 'old' -or ($switch -and (Get-EsPlaceInUse $m) -eq $m.to)) {
        if (-not [IO.Directory]::Exists($m.to)) {
            # (without this the installer would go back to the standard folder, where the old copy may be)
            throw "Your server was moved to $($m.to), but that folder isn't there now. Connect its drive and run this again. If it is gone for good and you want to go on with an old copy in $($m.from), delete the file $MoveFile first."
        }
        if ($switch) { Set-EsPlace $m.from $m.to; Save-EsMove 'old' $m.from $m.to; Ok "The move of your server to $($m.to) is finished now" }
        Remove-Item -LiteralPath (Join-Path $m.to $MoveSign) -Force -ErrorAction SilentlyContinue
        if (-not [IO.Directory]::Exists($m.from) -and [IO.Directory]::Exists([IO.Path]::GetPathRoot($m.from))) { Remove-Item -LiteralPath $MoveFile -Force -ErrorAction SilentlyContinue }
    } elseif ($switch) {
        Set-EsPlace $m.to $m.from
        Save-EsMove 'copy' $m.from $m.to
        Warn "The move of your server was stopped. It is still in $($m.from)."
    }
}

# Moves the server. On any error everything is as before (the old folder was only read) and it throws.
function Move-EsServer([string]$from, [string]$to) {
    Step "Moving your server to $to"
    $script:EsRan = $null
    $noted = $false; $made = $false; $switched = $false; $hold = $null
    try {
        $why = Get-EsMoveProblem $from $to          # again: the window may have been open for a long time
        if ($why) { throw $why }
        Protect-EsFolder $from
        New-Item -ItemType Directory -Force -Path (Split-Path $StateFile) | Out-Null
        Protect-EsFolder (Split-Path $StateFile) -AdminOnly -Must
        Write-Host '  Stopping the server and the dashboard...'
        Stop-EsForMove $from
        $tree = Get-EsTree $from
        $plan = Get-EsMovePlan $tree $from $to
        if ($plan.Problem) { throw $plan.Problem }

        Save-EsMove 'copy' $from $to
        $noted = $true
        New-EsCopyFolder $to $from
        $made = $true
        $hold = [EsFs]::Hold($to)
        Copy-EsServer $from $to $tree $plan
        Repair-EsPaths $from $to
        # for Clear-EsOldCopy: exactly what was taken along
        $taken = [string[]]@($tree | Where-Object { $_ -notmatch '^L\|' -or $plan.Left -notcontains $_.Split('|')[-1] })
        $listFile = Join-Path $to 'EasyServer\data\moved-files.txt'
        [void][IO.Directory]::CreateDirectory((Split-Path $listFile))       # (a server without the dashboard has no data folder)
        [IO.File]::WriteAllLines($listFile, $taken)
        Protect-EsFolder $to -Must                  # from now on you may open it too
        if (@(Get-EsOwnPrograms $from).Count) { throw "Something was started in $from while it was copied." }

        Save-EsMove 'switch' $from $to
        $switched = $true
        Set-EsPlace $from $to
        Save-EsMove 'old' $from $to
        Remove-Item -LiteralPath (Join-Path $to $MoveSign) -Force -ErrorAction SilentlyContinue
    } catch {
        $why = $_.Exception.GetBaseException().Message.Trim().TrimEnd('.') + '.'
        if ($hold) { $hold.Dispose(); $hold = $null }
        Show-EsForeign
        $back = $true
        if ($switched) { try { Set-EsPlace $to $from } catch { $back = $false } }
        if (-not $back) { throw "The move stopped half-way: $why Run this installer again, it puts everything right." }
        if ($noted) {
            if (-not $made -or (Remove-EsHalfCopy $to $from) -or -not [IO.Directory]::Exists($to)) { Remove-Item -LiteralPath $MoveFile -Force -ErrorAction SilentlyContinue }
            else { try { Save-EsMove 'copy' $from $to } catch { }; Warn "The half copy in $to could not be deleted. The installer asks about it the next time." }
        }
        Start-EsStopped
        throw "The server was not moved: $why Nothing has changed, it is still in $from."
    } finally { if ($hold) { $hold.Dispose() } }
    # what another account had put into the old folder (Install-Dashboard looks for it in the new one)
    for ($i = 0; $i -lt $script:EsForeign.Count; $i++) { $script:EsForeign[$i] = Convert-EsPath $script:EsForeign[$i] $from $to }
    Ok "Your server is in $to now"
}

# Changes single values in the [General] part of ServerConfig.toml; everything else stays. $set: name -> the value as it is written.
function Update-EsConfig([string]$text, [hashtable]$set) {
    foreach ($k in $set.Keys) {
        $rx = New-Object regex ('(?m)^([ \t]*' + $k + '[ \t]*=[ \t]*)("(?:[^"\\\r\n]|\\.)*"|[^\s#]+)')
        $put = $set[$k].Replace('$', '$$')
        if ($rx.IsMatch($text)) { $text = $rx.Replace($text, '${1}' + $put, 1) }
        else { $text = (New-Object regex '(?m)^[ \t]*\[General\][^\r\n]*').Replace($text, '$0' + "`r`n$k = $put", 1) }
    }
    return $text
}

# After a move: asks once whether the old copy can go. Only when the new server runs, and only what was copied is deleted.
function Clear-EsOldCopy([switch]$Wait) {
    $m = Read-EsMove
    if (-not $m -or $m.step -ne 'old' -or (Get-InstallDir) -ne $m.to) { return }
    $old = $m.from
    $keys = 'Until then your keys, passwords and backups are in it too (only you and administrators can open it).'
    $on = $false
    for ($i = 0; $i -lt $(if ($Wait) { 45 } else { 1 }) -and -not $on; $i++) {
        if ($i) { Start-Sleep -Seconds 2 }
        $on = [bool](Get-EsOwnPrograms $m.to | Where-Object { $_.Name -eq 'BeamMP-Server.exe' })
    }
    Write-Host ''
    $file = Join-Path $m.to 'EasyServer\data\moved-files.txt'
    if (-not $on -or -not (Test-Path -LiteralPath $file)) {
        Warn "The old copy of your server is still in $old. Run this installer again when the server in $($m.to) works: it asks if it may delete the old copy."
        Warn $keys
        return
    }
    $list = [IO.File]::ReadAllLines($file)
    $size = [long]0
    foreach ($line in $list) { if ($line.StartsWith('F|')) { $size += [long]$line.Split('|')[1] } }
    Write-Host "  The server runs from $($m.to) now. The old copy is still in $old. Deleting it frees $(Format-EsSize $size)."
    Write-Host "  $keys"
    if ((Read-Host '  Delete the old copy now? It can''t be undone (y/N)') -notmatch '^[Yy]') {
        Write-Host '  It stays. This installer asks again the next time you run it.'
        return
    }
    if (@(Get-EsOwnPrograms $old).Count) { Warn "Something still runs from $old. Close it and run this installer again."; return }
    $left = 1
    [EsFs]::Privileges($true)
    try {
        $h = [EsFs]::Open($old, $true, 2)
        try {
            if ([EsFs]::IsDir($h) -and -not [EsFs]::IsNameLink($h)) {
                $left = [EsFs]::DeleteKnown($h, $old, $list)
                if (-not $left) { [EsFs]::Delete($h) }
            }
        } finally { $h.Dispose() }
    } catch { Warn "The old copy could not be deleted: $($_.Exception.GetBaseException().Message)"; return } finally { [EsFs]::Privileges($false) }
    if ($left -and [IO.Directory]::Exists($old)) {
        Warn "$left thing(s) are still in $old, because they are new, changed, a link or in use. Look through that folder and delete it yourself."
    } else { Ok 'The old copy is deleted' }
    # the record and the list stay as long as something that was copied is still there (in use, for example): the next run asks again
    $more = $false
    if ([IO.Directory]::Exists($old)) {
        $more = $true
        try {
            $known = @{}
            foreach ($x in $list) { $known[$x] = 1 }
            $more = [bool]@((Get-EsTree $old) | Where-Object { $_.StartsWith('F|') -and $known.ContainsKey($_) }).Count
        } catch { }
    }
    if ($more) { Warn "Some of the files that were copied are still in $old. This installer asks about the old copy again the next time you run it." }
    else { Remove-Item -LiteralPath $MoveFile, $file -Force -ErrorAction SilentlyContinue }
}

# =============================================================================
#  UNINSTALL
# =============================================================================
# the helper for opening files safely; without it nothing below may touch a folder
try { Initialize-EsFs } catch { Warn "Windows did not let the installer load its file helper: $($_.Exception.Message)"; $script:EsFailed = $true; Finish }
# before anything below reads where the server is
try { Clear-EsForeignState } catch { Warn $_.Exception.Message; $script:EsFailed = $true; Finish }
try { Complete-EsMove } catch { Warn $_.Exception.GetBaseException().Message; $script:EsFailed = $true; Finish }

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
    $m = Read-EsMove
    if ($m) {
        $a = if ($m.step -eq 'old') { $m.from } else { $m.to }
        if ([IO.Directory]::Exists($a)) { Warn "There is also a copy of the server, with your keys in it, in $a (from a move). Delete that folder yourself if you don't need it." }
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
          'johnson_valley','derby','driver_training','snowy_mountain')

# Your server may be on a drive that is not connected
$gone = Get-EsUnpluggedProblem
if ($gone) { Warn $gone; $script:EsFailed = $true; Finish }

# Pre-fill from an existing install
$prevDir = Get-InstallDir
if (-not $Unattended) {
    $half = Read-EsMove
    if ($half -and $half.step -eq 'copy' -and (Test-EsHalfCopy $half.to $half.from)) {
        $a = [System.Windows.Forms.MessageBox]::Show(
            "Moving your server to another folder stopped half-way the last time. Your server is still in $($half.from), nothing is lost.`r`n`r`nDelete the half copy in $($half.to)?",
            "BeamMP EasyServer v$EasyVersion", [System.Windows.Forms.MessageBoxButtons]::YesNo, [System.Windows.Forms.MessageBoxIcon]::Question)
        if ($a -eq [System.Windows.Forms.DialogResult]::Yes) {
            if (Remove-EsHalfCopy $half.to $half.from) { Remove-Item -LiteralPath $MoveFile -Force -ErrorAction SilentlyContinue; Ok 'The half copy is deleted' }
            else { Warn "Something in $($half.to) could not be deleted. Close what uses it and run this installer again." }
        }
    }
}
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

$tbDir = New-Object System.Windows.Forms.TextBox; $tbDir.Text = $prevDir
Add-Row 'Install folder' $tbDir 210
$btnDir = New-Object System.Windows.Forms.Button
$btnDir.Text = 'Browse...'; $btnDir.Width = 84; $btnDir.Height = 28
$btnDir.Location = New-Object System.Drawing.Point(406, ($y - 37))
$btnDir.add_Click({
    $d = New-Object System.Windows.Forms.FolderBrowserDialog
    $d.Description = 'Choose the drive or folder for the server, its mods and its backups.'
    $t = Get-EsFullDir $tbDir.Text
    if ($t -and [IO.Directory]::Exists($t)) { $d.SelectedPath = $t }
    if ($d.ShowDialog($form) -eq [System.Windows.Forms.DialogResult]::OK) { $tbDir.Text = Get-EsPickedDir $d.SelectedPath }
    $d.Dispose()
})
$form.Controls.Add($btnDir)
$dirNote = New-Object System.Windows.Forms.Label
$dirNote.AutoSize = $true; $dirNote.ForeColor = [System.Drawing.Color]::DimGray
$dirNote.Location = New-Object System.Drawing.Point(187, ($y - 6)); $form.Controls.Add($dirNote); $y += 22
$showFree = { $dirNote.Text = Get-EsFreeText $tbDir.Text }
$tbDir.add_TextChanged($showFree); & $showFree

$chkPublic = New-Object System.Windows.Forms.CheckBox
$chkPublic.Text = 'Show in the public BeamMP server list'; $chkPublic.AutoSize = $true
$chkPublic.Checked = -not $prev.Private
$chkPublic.Location = New-Object System.Drawing.Point(20, $y); $form.Controls.Add($chkPublic); $y += 30

$chkAuto = New-Object System.Windows.Forms.CheckBox
$chkAuto.Text = 'Start the server automatically when I log in'; $chkAuto.AutoSize = $true
$chkAuto.Checked = [bool](Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)      # as it is now: a move must not turn it off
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
$moreLink.Text = 'More options (cars per player, port, virus check)'; $moreLink.AutoSize = $true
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
if ($prev.Port -ne 30814 -or $prev.MaxCars -ne 1) { Set-MoreOpen $true }

# 1.27.2: another folder than the one the server is in = move it there, or leave everything as it is.
# (Before, that made a second, empty server and left the real one behind.) $false = back to the setup window.
$script:moveFrom = ''
function Confirm-EsDir {
    $script:moveFrom = ''
    $to = Get-EsFullDir $(if ($tbDir.Text.Trim()) { $tbDir.Text } else { $DefaultDir })
    $from = Get-EsFullDir $prevDir
    if (-not (Test-EsInstall $prevDir) -or ($to -and $to -eq $from) -or $tbDir.Text.Trim().TrimEnd('\') -eq $prevDir.TrimEnd('\')) { return $true }
    $form.UseWaitCursor = $true
    try {
        $why = Get-EsMoveProblem $from $to
        if (-not $why) { $plan = Get-EsMovePlan (Get-EsTree $from -Running) $from $to; $why = $plan.Problem }
    } catch { $why = $_.Exception.GetBaseException().Message } finally { $form.UseWaitCursor = $false }
    if ($why) {
        [void][System.Windows.Forms.MessageBox]::Show($form, "Your server can't be moved there.`r`n`r`n$why", 'Install folder',
            [System.Windows.Forms.MessageBoxButtons]::OK, [System.Windows.Forms.MessageBoxIcon]::Warning)
        $tbDir.Focus() | Out-Null
        return $false
    }
    if (-not (Show-MoveQuestion $from $to $plan)) { $tbDir.Text = $prevDir; return $false }
    $script:moveFrom = $from
    return $true
}

# "Move your server there?" $true = Move, $false = keep it where it is.
function Show-MoveQuestion([string]$from, [string]$to, $plan) {
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'Move your server there?'
    $f.StartPosition = 'CenterParent'; $f.FormBorderStyle = 'FixedDialog'
    $f.MaximizeBox = $false; $f.MinimizeBox = $false; $f.ShowInTaskbar = $false; $f.Font = $font
    $t = "From:  $from`r`nTo:  $to`r`n`r`nSettings, mods, players, backups and passwords go along ($(Format-EsSize $plan.Size)). Nothing is downloaded again.`r`n`r`n" +
         'The server and the dashboard are off while the files are copied and checked. Your old folder is not deleted: you are asked about it when the new one works.'
    foreach ($l in $plan.Links) { $t += "`r`n`r`n$($l.Rel) is a link to $($l.Target). The link goes along, the mods stay there." }
    if ($plan.Left.Count) { $t += "`r`n`r`nNot taken along, because they are links: $(@($plan.Left | Select-Object -First 5) -join ', ')" }
    if ((Get-EsDrive $to).Type -eq 'Removable') { $t += "`r`n`r`nCareful: drive $($to.Substring(0, 2)) can be unplugged. Your server can't run without it." }
    $l = New-Object System.Windows.Forms.Label
    $l.Text = $t; $l.UseMnemonic = $false; $l.MaximumSize = New-Object System.Drawing.Size(500, 0); $l.AutoSize = $true
    $l.Location = New-Object System.Drawing.Point(20, 15); $f.Controls.Add($l)
    $h = $l.GetPreferredSize($l.MaximumSize).Height + 30
    $x = 225
    foreach ($b in @('Move', 100, 'OK'), @('Keep it where it is', 180, 'Cancel')) {
        $k = New-Object System.Windows.Forms.Button
        $k.Text = $b[0]; $k.Width = $b[1]; $k.Height = 36; $k.DialogResult = $b[2]
        $k.Location = New-Object System.Drawing.Point($x, $h); $x += $b[1] + 10
        $f.Controls.Add($k)
        if ($b[2] -eq 'OK') { $f.AcceptButton = $k } else { $f.CancelButton = $k }
    }
    $f.ClientSize = New-Object System.Drawing.Size(540, ($h + 50))
    $r = $f.ShowDialog($form)
    $f.Dispose()
    return ($r -eq [System.Windows.Forms.DialogResult]::OK)
}

# 1.26.0 (F-9): Install with no AuthKey asks once, because the server can't start without one
$form.add_FormClosing({
    param($s, $e)
    if ($form.DialogResult -ne [System.Windows.Forms.DialogResult]::OK) { return }
    if (-not (Confirm-EsDir)) { $e.Cancel = $true; $form.DialogResult = [System.Windows.Forms.DialogResult]::None; return }
    if ($tbKey.Text -replace '\s', '') { return }
    # a key saved before counts only if it is in the folder this install goes to, or comes along with the move
    $kd = $tbDir.Text.Trim().TrimEnd('\'); if (-not $kd) { $kd = $DefaultDir }
    if ($script:moveFrom) { $kd = $script:moveFrom }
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
$cfg.MoveFrom = $script:moveFrom
if ($cfg.MoveFrom) { $cfg.Dir = Get-EsFullDir $cfg.Dir }

# How friends outside the home get in (pre-select what this computer used last time)
$prevPorts = 'auto'
$prevJson = Join-Path $cfg.Dir 'EasyServer\data\dashboard.json'
if (Test-Path $prevJson) {
    try { if (-not (Get-Content $prevJson -Raw | ConvertFrom-Json).upnp_on) { $prevPorts = 'manual' } } catch { }
}
# (a moved server keeps what it has: same computer, same address)
$cfg.Ports = if ($cfg.MoveFrom) { 'same' } else { Show-PortChoice $cfg.Port $cfg.Dash $prevPorts }
}

try {
    Write-Host ''
    Write-Host "  BeamMP EasyServer v$EasyVersion - installing to $($cfg.Dir)" -ForegroundColor White

    # ---- move it there first; from here on it is an install over an existing server, that keeps what is there ----
    $moved = [bool]$cfg.MoveFrom
    $moveDone = $false
    if ($moved) { Move-EsServer $cfg.MoveFrom $cfg.Dir; $moveDone = $true }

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
    $exe = Join-Path $cfg.Dir 'BeamMP-Server.exe'
    if (-not $moved -or -not (Test-Path -LiteralPath $exe)) { Download-Server $cfg.Dir }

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
    if ($moved) {
        # only what was changed in the setup window
        $set = @{}
        if ($cfg.Name -cne $prev.Name) { $set.Name = "`"$(Esc $cfg.Name)`"" }
        if ($cfg.Map -cne $prev.Map) { $set.Map = "`"/levels/$($cfg.Map)/info.json`"" }
        if ($cfg.Port -ne $prev.Port) { $set.Port = "$($cfg.Port)" }
        if ($cfg.Players -ne $prev.MaxPlayers) { $set.MaxPlayers = "$($cfg.Players)" }
        if ($cfg.Cars -ne $prev.MaxCars) { $set.MaxCars = "$($cfg.Cars)" }
        if ($cfg.Private -ne $prev.Private) { $set.Private = $priv }
        if ($prev.AuthKey) { $set.AuthKey = '""' }              # an old plain-text key: saved encrypted below
        $toml = Update-EsConfig ([IO.File]::ReadAllText((Join-Path $cfg.Dir 'ServerConfig.toml'))) $set
    }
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
        $preset = if ($moved) { $null } elseif ($cfg.Ports -eq 'auto') { @{ upnp_on = $true; upnp_mode = 'needed' } } else { @{ upnp_on = $false } }
        try { Install-Dashboard $cfg.Dir $preset; $dashOk = $true }
        catch { Warn "The dashboard couldn't be installed: $($_.Exception.Message). The server itself works fine." }
    } elseif ($moved) {
        Start-ScheduledTask -TaskName $DashTask -ErrorAction SilentlyContinue       # it was only stopped for the move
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
    if ($moved) {
        Write-Host '    -> How friends get in from outside stays as it was.'
    } elseif ($cfg.Ports -eq 'auto' -and $dashOk) {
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
    if (-not $Unattended) {
        try { Clear-EsOldCopy -Wait:($cfg.StartNow -and $hasAuthKey) } catch { Warn "The old copy of your server was not looked at: $($_.Exception.Message)" }
    }
} catch {
    Write-Host ''
    Write-Host "  [ERROR] $($_.Exception.Message)" -ForegroundColor Red
    $script:EsFailed = $true
    if ($moveDone) {
        Warn "Your server is in $($cfg.Dir) now, complete. Only a step after the move failed: run this installer again."
        Start-EsStopped
    }
    Write-Host '  If this keeps happening, open an issue on GitHub with this message.'
}
Finish
