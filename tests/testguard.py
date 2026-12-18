"""The test guard: a test run must never touch a real BeamMP EasyServer install on the PC it runs on.

Every test process imports this module before anything else: tests/harness.py on its first line, every test file
that does not use the harness as its first import, and the helper scripts in tests/ that start a dashboard
(demo_record.py). test_testguard.py fails when a test file forgets it. Python programs that a test starts get it
too (Windows: through a sitecustomize.py on PYTHONPATH). Nothing here changes the product.

What it does (W = Windows only; the GitHub Linux jobs keep today's behaviour except the parts marked "everywhere"):
1. Folders (W): LOCALAPPDATA, APPDATA, ProgramData, ALLUSERSPROFILE, USERPROFILE, HOME (when set), TEMP and TMP
   point into a new folder of this run, before any project code is imported. Product switches that could point
   at a real install (BEAMMP_DIR, DASHBOARD_PORT, VT_API_KEY, EASY_*...) are removed (everywhere).
2. Programs: every program start (subprocess, os.system, os.startfile, os.spawn*, os.exec*, os.posix_spawn*,
   _winapi.CreateProcess) goes through check_command(). W: only the short allow-list in check_command() may start.
   Everywhere: a few programs that change the PC (shutdown, reboot, pkill, killall, the Windows tools) never start.
3. Network: everywhere, nothing connects to, sends to or binds the ports of a real install (30814-30899) on this
   PC's loopback. W: connections, UDP sends and name look-ups only for the loopback (127.0.0.0/8, ::1,
   "localhost"), and no listening on other addresses.
4. Processes (W): after dashboard.py and selfupdate.py are imported, the look-ups of servers and game processes by
   name answer only what a test put in FEED, and ending a process works only for a process this test run started
   itself and that still runs. Starting a server, updating the game server, job limits and sleep are refused.
5. A refusal raises GuardRefused (an AssertionError) AND is kept: the running test fails at its next step even
   when product code caught the error. A refusal outside a test ends the process with exit code 70.
6. The backstop: a Python audit hook (it can't be removed) checks program starts, connections, binds and kills
   again, so a test that put an original function back is still caught. W: it also refuses opening, listing,
   changing or removing anything under C:\\BeamMP-Server and the real user folders' BeamMP parts.

A test that needs a guarded function on purpose takes it with real("dashboard.<name>") and replaces what is
below it (as test_units.py does). A test that needs made-up processes puts them in FEED (see fed()).

Added by the sceptic's check (13 Dec 2026):
7. A second Python must load the guard too. -I, -E, -S or an environment without the guard's PYTHONPATH switch it
   off: such a program may only run text of the test's own that loads no project code (W).
8. PowerShell and batch files are read further: a batch file's own text, the script next to it that it starts, and
   project code a test's script loads while it runs (as an argument, or from its own folder) need fakes for every
   stop/start/task/network command, in the test's own text, before anything starts (W).
9. The backstop also refuses the Windows calls that end, limit or start a process or stop the PC when they are
   looked up through ctypes (whatever the Python function around them is called), and _winapi's (W).
10. No proxy is used (W), and a refusal inside a second Python fails the test that started it.

What the guard can NOT do (see harness-guard-check.md): it reads PowerShell, batch and bash text, it does not run
it in a cage. A script that hides a command (builds its name from pieces, runs a program by its full path that
this file does not know) gets past the reading. Node and Lua programs are not checked inside at all.
"""
import atexit
import contextlib
import importlib.abc
import importlib.util
import ipaddress
import ntpath
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

IS_WIN = os.name == "nt"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
# The ports of a real install: the game server (30814), the dashboard (30815) and the extra servers after them
REAL_PORTS = range(30814, 30900)
# GitHub's test machines: the only place where the start script may start a stand-in server program
ON_CI = os.environ.get("GITHUB_ACTIONS") == "true" and bool(os.environ.get("RUNNER_TEMP"))
# Product switches that could point a test at a real install or a real outside service
DROP_VARS = ("BEAMMP_DIR", "DASHBOARD_PORT", "SERVER_PORT", "VT_API_KEY", "VT_UPLOAD_MAX_MB", "MODSCAN_CACHE",
             "ES_DISCORD_API", "ES_DISCORD_GATEWAY", "ES_LOGIN_SERVICE")
DROP_PREFIX = ("EASY_",)

# Made-up processes a test may feed to the look-ups (W). server_rows: lines in win_server_pids' PowerShell format
# "pid|cpu|mem|name|exe path|command line" (or a function that returns them); tg_rows: rows as _tg_procs returns.
FEED = {"server_rows": "", "tg_rows": []}


class GuardRefused(AssertionError):
    """The test guard refused something a test run must never do on a developer's PC."""


_LOCK = threading.Lock()
_REFUSALS = []          # refusals not yet reported to a test
_TLS = threading.local()
STARTED = {}            # pid -> Popen of every program this run started through subprocess
REAL = {}               # "module.name" -> the real function, before the guard replaced it
REAL_ENV = {}           # the folder variables as they were (only for refusing commands that name them)
ROOT = ""               # this run's own folder
_ORIG = {}


_CHILD = False          # True in a Python program a test started (it shares the test's folders)
_CHILD_LOG = "child-refusals.txt"


def refuse(what):
    msg = "testguard refused: %s" % what
    with _LOCK:
        _REFUSALS.append(msg)
    if _CHILD and ROOT:
        # the test that started this program must fail too, even when it never looks at the exit code
        try:
            with open(os.path.join(ROOT, _CHILD_LOG), "a", encoding="utf-8") as f:
                f.write(msg.replace("\r", " ").replace("\n", " ") + "\n")
        except OSError:
            pass
    raise GuardRefused(msg)


def _from_children():
    """Refusals that happened inside Python programs this run started (they write them into the run's folder)."""
    if _CHILD or not ROOT:
        return []
    path = os.path.join(ROOT, _CHILD_LOG)
    try:
        if not os.path.exists(path):
            return []
        mine = "%s.%d" % (path, time.time_ns())
        os.replace(path, mine)
        with open(mine, encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f if line.strip()]
        os.remove(mine)
    except OSError:
        return []
    return ["in a Python program this run started: " + line for line in lines]


def _take():
    more = _from_children()
    with _LOCK:
        out = list(_REFUSALS) + more
        del _REFUSALS[:]
    return out


def report(where):
    """Raise the refusals kept since the last report (product code may have caught them)."""
    got = _take()
    if got:
        raise GuardRefused("%d refusal(s) %s:\n  %s" % (len(got), where, "\n  ".join(got)))


class expect_refused:
    """For the guard's own tests: the block must be refused at least once; the refusals are not reported."""

    def __enter__(self):
        with _LOCK:
            self.start = len(_REFUSALS)
        self.messages = []
        return self.messages

    def __exit__(self, kind, value, tb):
        with _LOCK:
            self.messages.extend(_REFUSALS[self.start:])
            del _REFUSALS[self.start:]
        if not self.messages:
            raise AssertionError("the guard did not refuse this")
        return kind is not None and issubclass(kind, GuardRefused)


@contextlib.contextmanager
def fed(server_rows=None, tg_rows=None):
    """Made-up processes for the look-ups while the block runs."""
    old = dict(FEED)
    if server_rows is not None:
        FEED["server_rows"] = server_rows
    if tg_rows is not None:
        FEED["tg_rows"] = tg_rows
    try:
        yield
    finally:
        FEED.update(old)


def real(name):
    """The real function behind a guarded one ("dashboard.win_sleep", "dashboard.ServerManager._win_start"...),
    for a test that replaces what is below it. win_sleep and win_apply_limits run only while ctypes.WinDLL is
    replaced by the test (they call Windows directly, not through a program)."""
    if name not in REAL:
        raise KeyError("testguard: %s is not guarded (or its module is not imported yet)" % name)
    fn = REAL[name]
    if name in ("dashboard.win_sleep", "dashboard.win_apply_limits"):
        def checked(*a, **k):
            import ctypes
            if ctypes.WinDLL is _ORIG.get("WinDLL", ctypes.WinDLL):
                refuse("%s with the real Windows calls (replace ctypes.WinDLL first)" % name)
            return fn(*a, **k)
        return checked
    return fn


# ----------------------------------------------------------------------------- paths
def _norm(path):
    try:
        p = os.path.realpath(os.fspath(path))
    except (OSError, ValueError, TypeError):
        p = os.path.abspath(str(path))
    return os.path.normcase(p).rstrip("\\/")


def _under(path, root):
    if not root:
        return False
    p, r = _norm(path), _norm(root)
    return p == r or p.startswith(r + os.sep)


def inside_temp(path):
    """A path in this run's folder or in the temp folder (where the tests make their own folders)."""
    return any(_under(path, r) for r in (ROOT, _ORIG.get("tempdir")))


def inside_repo(path):
    return _under(path, REPO)


def _real_markers():
    """Texts that name a real install, its tasks or the real user folders: never in a command a test starts."""
    m = [r"c:\beammp-server", "c:/beammp-server", "serverconfig.run.toml", "beammp dashboard (easyserver)",
         "beammp easyserver wake-up"]
    for var, sub in (("LOCALAPPDATA", "BeamMP-EasyServer"), ("LOCALAPPDATA", "BeamNG"), ("APPDATA", "BeamMP-Launcher"),
                     ("ProgramData", "BeamMP-EasyServer")):
        if REAL_ENV.get(var):
            p = os.path.join(REAL_ENV[var], sub).lower()
            m += [p, p.replace("\\", "/")]
    return m


# ----------------------------------------------------------------------------- 1. folders and switches
def _move_folders():
    global ROOT, _CHILD
    parent = os.environ.get("TESTGUARD_PARENT", "")
    if IS_WIN and parent:
        # a Python program a test started: it keeps the folders and switches the test gave it (the test's own
        # process already checked them, see _check_env), and knows the real folders only to refuse them
        import json
        ROOT = parent
        _CHILD = True
        _ORIG["tempdir"] = tempfile.gettempdir()
        try:
            REAL_ENV.update(json.loads(os.environ.get("TESTGUARD_REAL", "{}")))
        except ValueError:
            pass
        return
    for k in list(os.environ):
        if k.upper() in DROP_VARS or k.upper().startswith(DROP_PREFIX):
            del os.environ[k]
    _ORIG["tempdir"] = tempfile.gettempdir()
    if not IS_WIN:
        return
    import json
    import site
    ROOT = tempfile.mkdtemp(prefix="es-guard-")
    for var in ("LOCALAPPDATA", "APPDATA", "ProgramData", "ALLUSERSPROFILE", "USERPROFILE", "HOME", "TEMP", "TMP"):
        REAL_ENV[var] = os.environ.get(var, "")
    os.environ["TESTGUARD_PARENT"] = ROOT
    os.environ["TESTGUARD_REAL"] = json.dumps({k: REAL_ENV[k] for k in ("LOCALAPPDATA", "APPDATA", "ProgramData")})
    places = {"LOCALAPPDATA": "local", "APPDATA": "roaming", "ProgramData": "programdata", "ALLUSERSPROFILE": "programdata",
              "USERPROFILE": "profile", "HOME": "profile", "TEMP": "temp", "TMP": "temp"}
    # Python's own user packages (if this PC has any) keep working in the programs a test starts
    try:
        if site.ENABLE_USER_SITE and os.path.isdir(site.getusersitepackages()) and "PYTHONUSERBASE" not in os.environ:
            os.environ["PYTHONUSERBASE"] = site.getuserbase()
    except (AttributeError, OSError):
        pass
    for var, sub in places.items():
        if var == "HOME" and not REAL_ENV["HOME"]:
            continue
        d = os.path.join(ROOT, sub)
        os.makedirs(d, exist_ok=True)
        os.environ[var] = d
    # No proxy: with a proxy on this PC (a variable, or Windows' own setting) a request for an outside address
    # would be a connection to 127.0.0.1 for the network rule below, and the proxy would send it on.
    for k in list(os.environ):
        if k.upper().endswith("_PROXY"):
            del os.environ[k]
    os.environ["NO_PROXY"] = "*"
    tempfile.tempdir = None
    # Python programs a test starts load this guard too (python -I and -E ignore PYTHONPATH: see check_command)
    pg = os.path.join(ROOT, "pyguard")
    os.makedirs(pg, exist_ok=True)
    with open(os.path.join(pg, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write("import importlib.util as _u, sys as _s\n"
                "if 'testguard' not in _s.modules:\n"
                "    _p = _u.spec_from_file_location('testguard', %r)\n"
                "    _m = _u.module_from_spec(_p)\n"
                "    _s.modules['testguard'] = _m\n"
                "    _p.loader.exec_module(_m)\n" % os.path.abspath(__file__))
    old = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = pg + (os.pathsep + old if old else "")


# ----------------------------------------------------------------------------- 2. programs
_PS_DANGER = [r"Stop-Process", r"Start-Process", r"Get-Process", r"Win32_Process", r"tasklist", r"Get-WmiObject",
              r"Invoke-CimMethod", r"Invoke-WmiMethod", r"Terminate", r"taskkill", r"tskill", r"schtasks",
              r"(Register|Unregister|Start|Stop|Enable|Disable|Set)-ScheduledTask", r"New-ScheduledTask\w*",
              r"(Stop|Start|Restart|Suspend|Resume|Set|New|Remove)-Service", r"sc(\.exe)?\s+(stop|start|delete|create|config)",
              r"net(\.exe)?\s+(stop|start|user|localgroup)", r"shutdown(\.exe)?", r"(Stop|Restart|Suspend)-Computer",
              r"powercfg", r"netsh", r"\w+-NetFirewall\w*", r"\w+-NetQosPolicy", r"reg(\.exe)?\s+(add|delete|import|load|restore|copy|unload)",
              r"regedit", r"(Set|New|Remove)-ItemProperty", r"wmic", r"rundll32", r"-Verb\s+RunAs", r"msiexec",
              r"Invoke-WebRequest", r"Invoke-RestMethod", r"Start-BitsTransfer", r"WebClient", r"curl(\.exe)?", r"wget(\.exe)?",
              r"bcdedit", r"diskpart", r"Format-Volume", r"Clear-Disk", r"Initialize-Disk", r"(Set|Add|Remove)-MpPreference",
              r"Set-ExecutionPolicy", r"Enable-PSRemoting",
              # the short names and the .NET ways of the same things
              r"kill", r"spps", r"gps", r"saps", r"iwr", r"irm", r"CIM_Process", r"Diagnostics\.Process", r"GetProcess\w*",
              r"HttpClient", r"HttpWebRequest", r"Net\.WebRequest", r"TcpClient", r"UdpClient", r"Net\.Sockets",
              r"Test-NetConnection", r"Test-Connection", r"Resolve-DnsName", r"Send-MailMessage", r"SetSuspendState",
              r"Schedule\.Service", r"HNetCfg\.\w+", r"logoff", r"TerminateProcess",
              # text made while the script runs (the check can't read it), and Windows' own answer to "where are the
              # user's folders" (the real ones: the moved variables do not change it), shortcuts and "run this"
              r"Invoke-Expression", r"iex", r"Invoke-Command", r"icm", r"GetFolderPath", r"WScript\.Shell",
              r"Shell\.Application"]
_PS_RE = re.compile(r"(?<![\w$-])(%s)(?![\w-])" % "|".join(_PS_DANGER), re.I)
_WIN_TOOLS_RE = re.compile(r"(?<![\w$-])(taskkill|tskill|schtasks|wmic|netsh|powercfg|rundll32|msiexec|bcdedit|diskpart|"
                           r"shutdown\.exe|sc\.exe|reg\.exe|regedit|powershell|pwsh|Stop-Process)(?![\w-])", re.I)
_PY_REFUSED = ("dashboard.py", "runner.py", "selfupdate.py", "control.py", "supervisor.py")
_LUA = ("lua", "lua5.3", "lua5.4", "lua53", "lua54", "texlua")
_LUAC = ("luac", "luac5.3", "luac5.4", "luac53", "luac54")
# Everywhere: programs that change the PC (stop it, end processes by name). The Windows ones never exist on Linux.
_NEVER = ("shutdown", "reboot", "poweroff", "halt", "pkill", "killall", "taskkill", "tskill", "schtasks", "powercfg",
          "netsh", "sc", "reg", "regedit", "wmic", "rundll32", "msiexec", "bcdedit", "diskpart")


_SH_NEVER_RE = re.compile(r"(?:^|[;&|(`\n]|\$\(|\b(?:sudo|exec|nohup|env)\s+)\s*(?:[^\s;&|]*/)?(%s)(?![\w.-])" % "|".join(_NEVER))


def sh_never(body):
    """The first never-program a shell text runs as a command (not as a word in a text), or None."""
    m = _SH_NEVER_RE.search(body)
    return m.group(1) if m else None


def _win_split(cmdline):
    """A Windows command line split like Windows does it (CommandLineToArgvW: a parser, it starts nothing)."""
    import ctypes
    from ctypes import wintypes
    f = ctypes.windll.shell32.CommandLineToArgvW
    f.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    f.restype = ctypes.POINTER(wintypes.LPWSTR)
    n = ctypes.c_int(0)
    p = f(cmdline, ctypes.byref(n))
    if not p:
        return [cmdline]
    try:
        return [p[i] for i in range(n.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(p)


def _argv(args, shell):
    if isinstance(args, (str, bytes, os.PathLike)):
        args = os.fsdecode(args) if isinstance(args, (bytes, os.PathLike)) else args
        if shell:
            return ["cmd.exe", "/c", args] if IS_WIN else ["/bin/sh", "-c", args]
        return _win_split(args) if IS_WIN else shlex.split(args)
    out = [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else str(a) for a in args]
    if shell:
        return (["cmd.exe", "/c"] if IS_WIN else ["/bin/sh", "-c"]) + [" ".join(out) if IS_WIN else (out[0] if out else "")]
    return out


def _stem(prog):
    base = (ntpath.basename(prog) if IS_WIN else os.path.basename(prog)).lower()
    return base[:-4] if base.endswith((".exe", ".com", ".bat", ".cmd")) else base


def _read(path, limit=4 * 1024 * 1024):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8-sig", "replace")
    except OSError:
        return ""


def _danger(text, allowed=(), fakes=None):
    """The first stop/start/task/service/network/look-up word in PowerShell or cmd text, or "". A word is fine when
    the same text defines a function of that name (the tests' fakes, e.g. "function Stop-Process { ... }").
    fakes: the text that holds the fakes when it is not `text` itself (code the test's script loads while it runs)."""
    where = text if fakes is None else fakes
    for m in _PS_RE.finditer(text):
        word = m.group(0)
        if any(word.lower() == a.lower() for a in allowed):
            continue
        # a class or method name counts as faked when the command that takes it is faked
        names = [word] + list(_CARRIERS.get(word.lower(), ()))
        if any(re.search(r"(?im)\bfunction\s+(global:|script:)?%s(?![\w-])" % re.escape(n), where) for n in names):
            continue
        return word
    return ""


_CARRIERS = {"win32_process": ("Get-CimInstance", "Get-WmiObject"), "cim_process": ("Get-CimInstance", "Get-WmiObject"),
             "terminate": ("Invoke-CimMethod", "Invoke-WmiMethod")}
_PS_FUNC_RE = re.compile(r"(?im)^[ \t]*function\s+(?:global:|script:)?([\w-]+)")


def _ps_function(src, name):
    """The text of one PowerShell function of a script (brace counting, as the tests do it), or ""."""
    m = re.search(r"(?im)^[ \t]*function\s+(?:global:|script:)?%s(?![\w-])[^\n{]*\{" % re.escape(name), src)
    if not m:
        return ""
    depth, i = 0, m.end() - 1
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():i + 1]
        i += 1
    return src[m.start():]


def _named_next_to(text, folder, skip=""):
    """The .ps1 files in `folder` whose names stand in `text` (a script loads or starts them from its own folder)."""
    low, out = text.lower(), []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in sorted(names):
        if n.lower().endswith(".ps1") and n.lower() != skip.lower() and n.lower() in low:
            out.append(os.path.join(folder, n))
    return out


def _check_ps_loaded(top, path, rest, show):
    """Project code a test's PowerShell script loads while it runs: a script it gets as an argument, or one that lies
    next to it and is named in it. The check of the test's own text can't see that code. So before anything starts:
    every stop/start/task/network word in a function of that code needs a fake in the test's own text (a function
    of the same name as the command), or the test's text replaces that whole function. A test that picks single
    functions through the PowerShell parser (ParseFile) needs this only for the functions it names."""
    files = [a for a in rest if a.lower().endswith(".ps1") and os.path.isfile(a)]
    files += _named_next_to(top, os.path.dirname(os.path.abspath(path)), os.path.basename(path))
    # a name in a comment loads nothing, and a fake in a comment fakes nothing
    top = re.sub(r"(?s)<#.*?#>", " ", top)
    top = re.sub(r"(?m)(^|\s)#.*$", r"\1", top)
    by_name = "parsefile" in top.lower()
    for f in files:
        if not (inside_temp(f) or inside_repo(f)):
            refuse("a PowerShell script from outside the test's folders and the work copy (%s): %s" % (f, show))
        src = _read(f)
        names = sorted(set(_PS_FUNC_RE.findall(src)))
        if by_name:
            parts = [(n, _ps_function(src, n)) for n in names if re.search(r"(?i)(?<![\w-])%s(?![\w-])" % re.escape(n), top)]
        else:
            parts, outside = [], src
            for n in names:
                text = _ps_function(src, n)
                parts.append((n, text))
                outside = outside.replace(text, "\n")
            parts.append(("", outside))
        for name, text in parts:
            word = _danger(text, fakes=top)
            if not word:
                continue
            if name and re.search(r"(?im)\bfunction\s+(global:|script:)?%s(?![\w-])" % re.escape(name), top):
                continue                    # the test's text replaces this whole function
            refuse("a PowerShell script that loads %s (%s), which uses %s, without a fake for it in the test's own text: %s"
                   % (os.path.basename(f), "function " + name if name else "its own lines", word, show))


def check_command(args, executable=None, cwd=None, env=None, shell=False):
    """Refuse (GuardRefused) a program start that could change this PC or act outside the test's folders."""
    argv = _argv(args, shell)
    if not argv:
        refuse("an empty command")
    prog = os.fsdecode(executable) if executable else argv[0]
    stem = _stem(prog)
    text = " ".join(argv)
    show = text if len(text) < 400 else text[:400] + "..."
    if stem in _NEVER:
        refuse("starting %s (it changes the PC): %s" % (stem, show))
    if not IS_WIN:
        # Linux and Mac: a shell is not on the list, so read what it is told to run (os.system, shell=True, sh -c)
        if stem in ("sh", "bash", "dash", "zsh") and "-c" in argv[1:]:
            bad = sh_never(" ".join(argv[argv.index("-c", 1) + 1:]))
            if bad:
                refuse("a shell command that runs %s (it changes the PC): %s" % (bad, show))
        return
    low = text.lower()
    for mk in _real_markers():
        if mk in low:
            refuse("a command that names a real install or real user folder (%s): %s" % (mk, show))
    if stem == "beammp-server":
        refuse("starting a program named BeamMP-Server.exe (a real dashboard would take it for its server): %s" % show)
    _check_env(env, show)
    if stem in ("python", "pythonw") or _norm(prog) == _norm(sys.executable):
        return _check_python(prog, argv, env, show)
    if stem == "node":
        return
    if stem in _LUA or stem in _LUAC:
        return
    if stem == "git":
        return _check_git(argv, show)
    if stem in ("bash", "sh"):
        return _check_bash(prog, argv, show)
    if stem in ("powershell", "pwsh"):
        return _check_powershell(argv, env, show)
    if stem == "cmd":
        return _check_cmd(argv, text, show)
    if stem == "ssh-keygen" and len(argv) == 5 and argv[1] == "-F" and argv[3] == "-f" and inside_temp(argv[4]):
        return          # pi_hk_adopt(): looks up one address in a known_hosts file of the test's own (read only)
    if stem == "netstat" and argv[1:] in (["-ano"], ["-e"]):
        return          # listening() and the resource card: read-only lists of ports and byte counters
    if stem.startswith("playit") and inside_temp(prog):
        return          # test_tunnel_agent.py: a copy of PING.EXE named like the tunnel program, in a temp folder
    if stem == "mpcmdrun" and _norm(prog) == _norm(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                                                 "Windows Defender", "MpCmdRun.exe")) \
            and len(argv) == 7 and argv[1:5] == ["-Scan", "-ScanType", "3", "-File"] and argv[6] == "-DisableRemediation" \
            and inside_temp(argv[5]):
        return          # modscan.py: Microsoft Defender reads one uploaded test mod in a temp folder, never removes it
    refuse("starting a program that is not on the test allow-list (testguard.check_command): %s" % show)


def _check_env(env, show):
    if env is None:
        return
    markers = _real_markers()
    for k, v in env.items():
        if str(k).upper() in ("LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "ALLUSERSPROFILE", "USERPROFILE") and v \
                and not inside_temp(v):
            refuse("a program started with the real %s (%s): %s" % (k, v, show))
        if str(k).upper() in ("PATH", "PATHEXT", "PSMODULEPATH", "TESTGUARD_REAL"):
            continue
        low = str(v).lower()
        for mk in markers:
            if mk in low:
                refuse("a program started with %s pointing at a real install or real user folder (%s): %s" % (k, mk, show))


def _guard_reaches(env):
    """True when a Python program started with this environment loads the guard at its start (sitecustomize.py on
    PYTHONPATH, see _move_folders)."""
    if not ROOT:
        return False
    src = os.environ if env is None else env
    paths = ""
    for k, v in src.items():
        if str(k).upper() == "PYTHONPATH":
            paths = str(v)
    want = _norm(os.path.join(ROOT, "pyguard"))
    return any(_norm(p) == want for p in paths.split(os.pathsep) if p)


def _project_import_re():
    names = set()
    for d in ("dashboard", "linux", "tools", "docker", "wake"):
        try:
            names |= {f[:-3] for f in os.listdir(os.path.join(REPO, d)) if f.endswith(".py")}
        except OSError:
            pass
    names |= {"runner", "easy_supervisor"}
    return re.compile(r"\b(?:import|from)\s+(?:[\w.]+\s*,\s*)*(?:%s)\b|\b(?:runpy|importlib|__import__)\b|"
                      r"\bexec\s*\(" % "|".join(sorted(re.escape(n) for n in names)))


_PROJECT_IMPORT = None


def _runs_project_code(code):
    """True when Python text loads a project module (dashboard, selfupdate, control, supervisor...), names the
    work copy, or loads code in a way this check can't follow."""
    global _PROJECT_IMPORT
    if _PROJECT_IMPORT is None:
        _PROJECT_IMPORT = _project_import_re()
    low = code.lower().replace("\\\\", "\\").replace("/", "\\")
    return (bool(_PROJECT_IMPORT.search(code)) or os.path.normcase(REPO).replace("/", "\\") in low
            or "easyserver" in low or "beammp" in low)


def _check_python(prog, argv, env, show):
    """This Python only, never "-m", never a real dashboard/updater/root helper. And the program must load the
    guard itself: -I, -E and -S (or an environment without the guard's PYTHONPATH) switch that off, so such a
    program may only run text the test wrote that loads no project code."""
    if _norm(prog) != _norm(sys.executable):
        refuse("a Python that is not this one (%s): %s" % (prog, show))
    guarded = _guard_reaches(env)
    i, mode, value = 1, "", ""
    while i < len(argv) and not mode:
        a = argv[i]
        if a == "-":
            mode = "-"
        elif a.startswith("--"):
            i += 1
        elif a.startswith("-"):
            j = 1
            while j < len(a):                   # a group of one-letter switches, as Python reads it (-Ic, -IB, -Wd)
                ch = a[j]
                if ch in "cm":
                    mode = ch
                    value = a[j + 1:] or (argv[i + 1] if i + 1 < len(argv) else "")
                    break
                if ch in "WX":
                    if not a[j + 1:]:
                        i += 1
                    break
                if ch in "IES":
                    guarded = False
                j += 1
            i += 1
        else:
            mode, value = "script", a
    if mode == "m":
        refuse("python -m in a test (start a script from the test's folder instead): %s" % show)
    if mode == "c":
        if not guarded and _runs_project_code(value):
            refuse("project code in a Python program that does not load the test guard (-I, -E, -S, or an environment "
                   "without the guard's PYTHONPATH): %s" % show)
        return                                  # code written by the test itself
    if mode == "-":
        if not guarded:
            refuse("Python text from standard input in a program that does not load the test guard (-I, -E, -S, or an "
                   "environment without the guard's PYTHONPATH): the guard can't read it: %s" % show)
        return
    if mode == "script":
        name = os.path.basename(value).lower()
        help_only = name == "selfupdate.py" and argv[i + 1:] == ["--help"]
        if name in _PY_REFUSED and not help_only:
            refuse("starting %s (a real dashboard, updater or root helper): %s" % (name, show))
        if not (inside_temp(value) or inside_repo(value)):
            refuse("a Python script outside the test's folders and the work copy: %s" % show)
        if not guarded and not help_only and (inside_repo(value) or _runs_project_code(_read(value))):
            refuse("a project script in a Python program that does not load the test guard (-I, -E, -S, or an "
                   "environment without the guard's PYTHONPATH): %s" % show)
        return
    refuse("python without a script (it would wait for input): %s" % show)


def _check_git(argv, show):
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] == "-C" else 1
    if i >= len(argv) or argv[i] != "show":
        refuse("git other than 'git show' (read only) in a test: %s" % show)


def _check_bash(prog, argv, show):
    if "system32" in _norm(prog):
        refuse("the WSL bash (it reaches the whole PC through /mnt): %s" % show)
    if "-n" in argv[1:3]:
        return                              # a syntax check: runs nothing
    texts = []
    for i, a in enumerate(argv[1:], 1):
        if a == "-c" and i + 1 < len(argv):
            texts.append(argv[i + 1])
            break
        if not a.startswith("-"):
            texts.append(_read(a))
            break
    for t in texts:
        m = _WIN_TOOLS_RE.search(t)
        if m:
            refuse("a bash script that runs the Windows tool %s: %s" % (m.group(0), show))


def _check_powershell(argv, env, show):
    i = 1
    while i < len(argv):
        a = argv[i].lower()
        if a in ("-noprofile", "-noninteractive", "-nologo"):
            i += 1
        elif a in ("-executionpolicy", "-ep"):
            i += 2
        elif a in ("-file", "-f"):
            return _check_ps_file(argv[i + 1] if i + 1 < len(argv) else "", argv[i + 2:], env, show)
        elif a in ("-command", "-c"):
            text = " ".join(argv[i + 1:])
            break
        elif a == "-ec" or (len(a) >= 2 and "-encodedcommand".startswith(a)):
            refuse("PowerShell -EncodedCommand (hidden text): %s" % show)
        else:
            refuse("a PowerShell switch the tests do not use (%s): %s" % (argv[i], show))
    else:
        refuse("PowerShell without -File or -Command: %s" % show)
    if text.strip() in ("", "-"):
        refuse("PowerShell that reads its commands from standard input (hidden text): %s" % show)
    word = _danger(text)
    if word:
        refuse("PowerShell text that stops, starts, changes or lists processes, tasks, services or the network (%s): %s"
               % (word, show))
    for script in re.findall(r"[^\s'\"&;|()]+\.ps1\b", text, re.I):
        if not inside_temp(script):
            refuse("PowerShell text that runs a script outside the test's folders (%s): %s" % (script, show))


def _check_ps_file(path, rest, env, show):
    if not path or not inside_temp(path):
        refuse("a PowerShell script outside the test's temp folders: %s" % show)
    body = _read(path)
    name = os.path.basename(path).lower()
    if name == "start-server.ps1" and _same_text(body, _read(os.path.join(REPO, "windows", name))):
        # an unchanged copy of the real start script: its own rules. Any other script of that name is checked
        # like every script (below) and then by the same rules.
        _check_start_script(path, rest, env, show)
        return _check_ps_loaded(body, path, rest, show)
    low = body.lower()
    for mk in _real_markers():
        if mk in low:
            refuse("a PowerShell script that names a real install or real user folder (%s): %s" % (mk, show))
    word = _danger(body)
    if word:
        refuse("a PowerShell script that stops, starts, changes or lists processes, tasks, services or the network "
               "without a fake of its own (%s): %s" % (word, show))
    if name == "start-server.ps1":
        _check_start_script(path, rest, env, show)
    _check_ps_loaded(body, path, rest, show)


def _same_text(a, b):
    return bool(a) and a.replace("\r\n", "\n").strip() == b.replace("\r\n", "\n").strip()


def _check_start_script(path, rest, env, show):
    """A copy of the real start script in a temp folder (test_sec_windows.py StartScriptKey)."""
    low = [a.lower() for a in rest]
    sid = rest[low.index("-server") + 1].lower() if "-server" in low and low.index("-server") + 1 < len(rest) else "main"
    if sid == "main" or re.fullmatch(r"s\d+", sid):
        refuse("the start script for server %r (a real install uses that id): %s" % (sid, show))
    local = (env if env is not None else os.environ).get("LOCALAPPDATA", "")
    if not local or not inside_temp(local):
        refuse("the start script without its own LOCALAPPDATA (it would use the real marker files): %s" % show)
    exe = os.path.join(os.path.dirname(os.path.dirname(path)), "BeamMP-Server.exe")
    try:
        with open(exe, "rb") as f:
            program = f.read(2) == b"MZ"
    except OSError:
        program = False
    if program and not may_start_stand_in_server():
        refuse("the start script with a real program as BeamMP-Server.exe: it would run a process of that name "
               "(only on GitHub's test machines): %s" % show)


def may_start_stand_in_server():
    """True only on GitHub's test machines: a stand-in program named BeamMP-Server.exe may run there."""
    return ON_CI


def _check_cmd(argv, text, show):
    m = re.search(r"(?i)(?:^|\s)/[ck]\s+(.*)$", text, re.S)
    rest = (m.group(1) if m else "").strip()
    if not rest:
        refuse("cmd without /c: %s" % show)
    w = _WIN_TOOLS_RE.search(rest)
    if w:
        refuse("cmd text that runs the Windows tool %s: %s" % (w.group(0), show))
    low = [a.lower() for a in argv]
    toks = argv[low.index("/c") + 1:] if "/c" in low else []
    if toks and toks[0].lower() == "mklink":
        paths = [t for t in toks[1:] if not t.startswith("/")]
        if len(paths) == 2 and all(inside_temp(p) for p in paths):
            return
        refuse("mklink outside the test's temp folders: %s" % show)
    bat = re.match(r'"*([^"]+?\.(?:bat|cmd))"?', rest, re.I)
    if bat and inside_temp(bat.group(1)):
        return _check_batch(bat.group(1), show)
    refuse("cmd that runs something other than mklink or a batch file in a temp folder: %s" % show)


_BAT_TOOLS_RE = re.compile(r"(?<![\w$-])(taskkill|tskill|schtasks|wmic|netsh|powercfg|rundll32|msiexec|bcdedit|diskpart|shutdown|"
                           r"sc(\.exe)?\s+(stop|start|delete|create|config)|net(\.exe)?\s+(stop|start|user|localgroup)|"
                           r"reg(\.exe)?\s+(add|delete|import|load|restore|copy|unload)|regedit|Stop-Process|logoff|"
                           r"BeamMP-Server(\.exe)?|start-server\.ps1|curl(\.exe)?|wget(\.exe)?|bitsadmin|certutil)(?![\w-])", re.I)


def _check_batch(path, show):
    """A batch file in a temp folder: its own text may run none of the Windows tools, and a PowerShell script it
    names that lies next to it is checked like a script the test starts itself (the installer's batch files start
    install.ps1 or add-mods.ps1 from their own folder)."""
    body = _read(path)
    m = _BAT_TOOLS_RE.search(body)
    if m:
        refuse("a batch file that runs %s: %s" % (m.group(0), show))
    for script in _named_next_to(body, os.path.dirname(os.path.abspath(path))):
        _check_ps_file(script, [], None, show)


def _guarded_execute_child(self, args, executable, preexec_fn, close_fds, pass_fds, cwd, env, *rest):
    shell = rest[2] if len(rest) > 2 else False
    check_command(args, executable, cwd, env, shell)
    _TLS.checked = True
    try:
        _ORIG["execute_child"](self, args, executable, preexec_fn, close_fds, pass_fds, cwd, env, *rest)
    finally:
        _TLS.checked = False
    with _LOCK:
        STARTED[self.pid] = self


def _wrap_os():
    def system(command):
        check_command(command, shell=True)
        return _ORIG["system"](command)
    _ORIG["system"] = os.system
    os.system = system
    if hasattr(os, "startfile"):
        def startfile(path, *a, **k):
            refuse("os.startfile(%r): it opens a program the test can't see" % (path,))
        _ORIG["startfile"] = os.startfile
        os.startfile = startfile
    for name in ("spawnv", "spawnve", "spawnvp", "spawnvpe", "execv", "execve", "posix_spawn", "posix_spawnp"):
        if not hasattr(os, name):
            continue
        orig = getattr(os, name)
        _ORIG[name] = orig

        def make(name):
            def wrapper(*a, **k):
                if not getattr(_TLS, "checked", False):
                    if name.startswith("spawn"):
                        file, args = a[1], a[2]
                    else:
                        file, args = a[0], a[1]
                    check_command([file] + list(args)[1:])
                return _ORIG[name](*a, **k)
            wrapper.__name__ = name
            return wrapper
        setattr(os, name, make(name))
    if IS_WIN:
        import _winapi
        _ORIG["CreateProcess"] = _winapi.CreateProcess

        def create_process(app, cmdline, *a):
            if not getattr(_TLS, "checked", False):
                check_command(cmdline if cmdline else app, executable=app)
            return _ORIG["CreateProcess"](app, cmdline, *a)
        _winapi.CreateProcess = create_process
        _ORIG["os.kill"] = os.kill

        def kill(pid, sig):
            own_or_refuse(pid, "os.kill(%s, %s)" % (pid, sig))
            return _ORIG["os.kill"](pid, sig)
        os.kill = kill


@contextlib.contextmanager
def _may_end():
    """While the guard's own wrappers run the product's "end a process" code (after own_or_refuse), the ctypes
    backstop lets TerminateProcess through."""
    _TLS.may_end = getattr(_TLS, "may_end", 0) + 1
    try:
        yield
    finally:
        _TLS.may_end -= 1


def own_or_refuse(pid, what):
    """Ending a process is allowed only for one this run started itself and that still runs (its open handle keeps
    the process id from being given to another program)."""
    try:
        p = STARTED.get(int(pid))
    except (TypeError, ValueError):
        p = None
    if p is None or p.poll() is not None:
        refuse("%s: not a program this test run started (and still runs)" % what)


# ----------------------------------------------------------------------------- 3. network
def _is_local(host):
    if host is None:
        return False
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    h = str(host).strip().strip("[]").split("%")[0].lower()
    if h == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or bool(mapped and mapped.is_loopback)


import weakref  # noqa: E402
_OUTWARD = weakref.WeakSet()    # UDP sockets "connected" to another address (no packet sent): they may send nothing


def _peer(sock):
    try:
        return sock.getpeername()
    except OSError:
        return "?"


def _inet(sock):
    return sock.family in (socket.AF_INET, getattr(socket, "AF_INET6", -1))


def _check_addr(sock, addr, verb):
    if not _inet(sock):
        if IS_WIN and sock.family != getattr(socket, "AF_UNIX", None):
            refuse("%s on an unusual socket family %r" % (verb, sock.family))
        return
    if not isinstance(addr, tuple) or len(addr) < 2:
        refuse("%s to %r" % (verb, addr))
    host, port = addr[0], addr[1]
    local = _is_local(host)
    if isinstance(port, int) and port in REAL_PORTS and (local or IS_WIN or host in ("", "0.0.0.0", "::")):
        refuse("%s to port %d (a real install's port on this PC)" % (verb, port))
    if IS_WIN and not local:
        if verb == "a connection" and sock.type == socket.SOCK_DGRAM:
            # tlsgen.local_ips(): a UDP "connect" sends no packet, it only asks Windows which address is this PC's
            # own. Anything sent on that socket later is refused (send, sendall, sendto, sendmsg).
            _OUTWARD.add(sock)
            return
        refuse("%s to %s:%s (only 127.0.0.1 and ::1 in tests)" % (verb, host, port))


def _check_bind(sock, addr):
    if _inet(sock) and isinstance(addr, tuple) and len(addr) >= 2:
        host, port = addr[0], addr[1]
        if isinstance(port, int) and port in REAL_PORTS:
            refuse("listening on port %d (a real install's port on this PC)" % port)
        if IS_WIN and not _is_local(host):
            refuse("listening on %r (only 127.0.0.1 and ::1 in tests; other addresses ask the firewall)" % (host,))


_OWN_NAMES = set()      # this PC's own name: looking it up asks no DNS server


def _name_ok(host):
    if host is None:
        return True
    h = (host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)).strip().strip("[]").lower()
    if h in _OWN_NAMES or _is_local(h):
        return True
    try:
        ipaddress.ip_address(h.split("%")[0])
        return True                     # a written address: no name look-up
    except ValueError:
        return False


def _wrap_socket():
    S = socket.socket
    for name in ("connect", "connect_ex", "sendto", "sendmsg", "bind", "send", "sendall"):
        if hasattr(S, name):
            _ORIG["sock." + name] = getattr(S, name)

    def send(self, data, *rest):
        if self in _OUTWARD:
            refuse("a UDP send to %r (only 127.0.0.1 and ::1 in tests)" % (_peer(self),))
        return _ORIG["sock.send"](self, data, *rest)

    def sendall(self, data, *rest):
        if self in _OUTWARD:
            refuse("a UDP send to %r (only 127.0.0.1 and ::1 in tests)" % (_peer(self),))
        return _ORIG["sock.sendall"](self, data, *rest)

    def connect(self, addr):
        _check_addr(self, addr, "a connection")
        return _ORIG["sock.connect"](self, addr)

    def connect_ex(self, addr):
        _check_addr(self, addr, "a connection")
        return _ORIG["sock.connect_ex"](self, addr)

    def sendto(self, data, *rest):
        if self in _OUTWARD:
            refuse("a UDP send on a socket pointed at %r" % (_peer(self),))
        _check_addr(self, rest[-1], "a UDP send")
        return _ORIG["sock.sendto"](self, data, *rest)

    def sendmsg(self, buffers, *rest):
        if self in _OUTWARD:
            refuse("a send on a socket pointed at %r" % (_peer(self),))
        if len(rest) >= 3 and rest[2] is not None:
            _check_addr(self, rest[2], "a send")
        return _ORIG["sock.sendmsg"](self, buffers, *rest)

    def bind(self, addr):
        _check_bind(self, addr)
        return _ORIG["sock.bind"](self, addr)

    S.connect, S.connect_ex, S.sendto, S.bind = connect, connect_ex, sendto, bind
    if "sock.sendmsg" in _ORIG:
        S.sendmsg = sendmsg
    if not IS_WIN:
        return
    S.send, S.sendall = send, sendall
    _OWN_NAMES.update({socket.gethostname().lower(), ""})
    own = _OWN_NAMES

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        _ORIG[name] = getattr(socket, name)

        def make(name):
            def wrapper(host, *a, **k):
                if not _name_ok(host):
                    refuse("a name look-up of %r (no DNS in tests)" % (host,))
                return _ORIG[name](host, *a, **k)
            return wrapper
        setattr(socket, name, make(name))
    for name in ("gethostbyaddr", "getnameinfo"):
        _ORIG[name] = getattr(socket, name)

        def make2(name):
            def wrapper(addr, *a, **k):
                host = addr[0] if isinstance(addr, tuple) else addr
                if not (_is_local(host) or str(host).lower() in own):
                    refuse("a reverse look-up of %r (no DNS in tests)" % (host,))
                return _ORIG[name](addr, *a, **k)
            return wrapper
        setattr(socket, name, make2(name))


# ----------------------------------------------------------------------------- 4. the product's own process code
def _save(mod, prefix, *names):
    for n in names:
        if hasattr(mod, n):
            REAL["%s.%s" % (prefix, n)] = getattr(mod, n)


def _after_dashboard(D):
    _save(D, "dashboard", "win_server_pids", "_tg_procs", "_win_proc", "_tg_end", "win_apply_limits", "win_sleep")
    _save(D.ServerManager, "dashboard.ServerManager", "_win_start", "update")
    if not IS_WIN:
        return

    def win_server_pids(max_age=3):
        """testguard: only the made-up rows a test fed (testguard.FEED["server_rows"]), never this PC's processes."""
        rows = FEED["server_rows"]
        text = rows() if callable(rows) else rows
        if not hasattr(D, "_win_pid_rows"):
            return {}
        data, launchers = D._win_pid_rows(text or "", D.EXE)
        with D.LOCK:
            D._WIN_PIDS.update(t=time.time(), data=data, launchers=launchers)
        return data

    def _tg_procs():
        """testguard: only the made-up rows a test fed (testguard.FEED["tg_rows"])."""
        return [dict(r) for r in FEED["tg_rows"]]

    real_win_proc, real_tg_end = getattr(D, "_win_proc", None), getattr(D, "_tg_end", None)

    def _win_proc(pid, exe, kill):
        if kill:
            own_or_refuse(pid, "ending process %s (%s)" % (pid, exe))
        with _may_end():
            return real_win_proc(pid, exe, kill)

    def _tg_end(pid, exe, created):
        if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
            own_or_refuse(pid, "ending traffic game process %s (%s)" % (pid, exe))
            with _may_end():
                return real_tg_end(pid, exe, created)
        return real_tg_end(pid, exe, created)

    def refused(what):
        def stub(*a, **k):
            refuse("%s (replace it in the test, or take testguard.real(...) and replace what is below it)" % what)
        stub.__name__ = what.split()[0].split(".")[-1]
        return stub

    # (an older dashboard.py, as test_backup122.py loads one, lacks some of these: only what exists is replaced)
    for name, value in (("win_server_pids", win_server_pids), ("_tg_procs", _tg_procs), ("_win_proc", _win_proc),
                        ("_tg_end", _tg_end),
                        ("win_apply_limits", refused("win_apply_limits (a job limit on a server process)")),
                        ("win_sleep", refused("win_sleep (puts the PC to sleep)"))):
        if hasattr(D, name):
            setattr(D, name, value)
    if hasattr(D, "ServerManager"):
        D.ServerManager._win_start = refused("ServerManager._win_start (starts a game server)")
        D.ServerManager.update = refused("ServerManager.update (downloads and swaps the game server, stops every server)")


def _after_selfupdate(S):
    _save(S, "selfupdate", "_kill", "apply_windows")
    if not IS_WIN:
        return
    real_kill, real_apply = S._kill, S.apply_windows

    def _kill(pid):
        own_or_refuse(pid, "selfupdate._kill(%s)" % pid)
        with _may_end():
            return real_kill(pid)

    def apply_windows(run_id, base=None, *a, **k):
        if not base or not inside_temp(base):
            refuse("selfupdate.apply_windows on %r (only on a folder of the test's own)" % (base,))
        return real_apply(run_id, base, *a, **k)
    S._kill, S.apply_windows = _kill, apply_windows


_AFTER = {"dashboard": _after_dashboard, "selfupdate": _after_selfupdate}


class _Loader(importlib.abc.Loader):
    def __init__(self, inner, after):
        self.inner, self.after = inner, after

    def create_module(self, spec):
        return self.inner.create_module(spec)

    def exec_module(self, module):
        self.inner.exec_module(module)
        self.after(module)

    def __getattr__(self, name):
        return getattr(self.inner, name)


class _Finder(importlib.abc.MetaPathFinder):
    busy = set()

    def find_spec(self, name, path=None, target=None):
        if name not in _AFTER or name in self.busy:
            return None
        self.busy.add(name)
        try:
            spec = importlib.util.find_spec(name)
        finally:
            self.busy.discard(name)
        if spec is None or spec.loader is None:
            return None
        spec.loader = _Loader(spec.loader, _AFTER[name])
        return spec


# ----------------------------------------------------------------------------- 6. the backstop: Python's audit hook
# An audit hook can't be removed or replaced by a test. It sees file access, program starts and connections inside
# Python itself, so it still holds when a test (or a mistake) put the original of a function above back.
_FS_EVENTS = frozenset((
    "open", "os.listdir", "os.scandir", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod",
    "os.chown", "os.utime", "os.symlink", "os.link", "os.truncate", "os.chdir", "shutil.copyfile",
    "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.rmtree", "shutil.move",
    "shutil.make_archive", "shutil.unpack_archive", "glob.glob", "os.startfile", "_winapi.CreateJunction",
    "_winapi.CreateFile", "sqlite3.connect"))
# Windows calls that end, limit or start a process, or stop the PC: never through ctypes in a test run. The product
# reaches them in win_apply_limits, win_sleep, _win_proc, _tg_end and selfupdate._kill. The guard replaces those
# five, but only by name: a copy of the dashboard loaded under another name, or new product code, would get past
# that. This list does not depend on names. TerminateProcess passes only inside the guard's own wrappers.
_DLL_NEVER = frozenset((
    "TerminateProcess", "NtTerminateProcess", "ZwTerminateProcess", "TerminateJobObject", "AssignProcessToJobObject",
    "SetSuspendState", "SetSystemPowerState", "NtInitiatePowerAction", "NtSetSystemPowerState", "ExitWindowsEx",
    "InitiateSystemShutdownW", "InitiateSystemShutdownA", "InitiateSystemShutdownExW", "InitiateSystemShutdownExA",
    "InitiateShutdownW", "InitiateShutdownA", "NtShutdownSystem", "LockWorkStation", "CreateProcessW", "CreateProcessA",
    "CreateProcessAsUserW", "CreateProcessAsUserA", "CreateProcessWithLogonW", "CreateProcessWithTokenW",
    "ShellExecuteW", "ShellExecuteA", "ShellExecuteExW", "ShellExecuteExA", "WinExec", "DebugActiveProcess",
    "NtSuspendProcess", "CreateRemoteThread"))


def forbidden_roots():
    """Folders of a real install that no test may read or write (W): the install and the real user folders' parts."""
    roots = [r"C:\BeamMP-Server"]
    for var, sub in (("LOCALAPPDATA", "BeamMP-EasyServer"), ("LOCALAPPDATA", "BeamNG"), ("APPDATA", "BeamMP-Launcher"),
                     ("ProgramData", "BeamMP-EasyServer")):
        if REAL_ENV.get(var):
            roots.append(os.path.join(REAL_ENV[var], sub))
    return [os.path.normcase(os.path.abspath(r)).rstrip("\\/") for r in roots]


_FORBIDDEN = []


_LOCAL_SHARE_RE = re.compile(r"\\\\(?:localhost|127\.0\.0\.1|\.|[^\\]+)\\([a-z])\$(\\.*)?$")


def _plain_path(s):
    """A (lower case) Windows path without the device prefix and without the share form of a local drive:
    \\\\?\\C:\\x and \\\\localhost\\C$\\x are C:\\x."""
    for pre in ("\\\\?\\unc\\", "\\\\.\\unc\\"):
        if s.startswith(pre):
            s = "\\\\" + s[len(pre):]
    for pre in ("\\\\?\\", "\\\\.\\"):
        if s.startswith(pre):
            s = s[len(pre):]
    m = _LOCAL_SHARE_RE.match(s)
    if m:
        s = m.group(1) + ":" + (m.group(2) or "\\")
    return s


def _path_forbidden(p):
    if isinstance(p, int) or p is None:
        return False
    try:
        s = os.path.normcase(os.path.abspath(os.fsdecode(p)))
    except (TypeError, ValueError):
        return False
    if s.startswith("\\\\"):
        s = os.path.normcase(os.path.abspath(_plain_path(s)))
    # (r + ":" is a named stream of the folder itself)
    return any(s == r or s.startswith(r + os.sep) or s.startswith(r + ":") for r in _FORBIDDEN)


def _audit(event, args):
    if event in _FS_EVENTS:
        if IS_WIN:
            for a in args[:2]:
                if isinstance(a, (str, bytes, os.PathLike)) and _path_forbidden(a):
                    refuse("%s of %s (a real install's folder or user folder)" % (event, os.fsdecode(a)))
        return
    if getattr(_TLS, "checked", False):
        return
    if event == "subprocess.Popen":
        executable, cmd, cwd, env = args
        check_command(cmd, executable, cwd, env)
    elif event == "os.system":
        check_command(args[0], shell=True)
    elif event in ("os.spawn", "os.exec", "os.posix_spawn"):
        check_command([args[1 if event == "os.spawn" else 0]] + list(args[2 if event == "os.spawn" else 1])[1:])
    elif event == "socket.connect":
        _check_addr(args[0], args[1], "a connection")
    elif event == "socket.sendto":
        _check_addr(args[0], args[1], "a UDP send")
    elif event == "socket.bind":
        _check_bind(args[0], args[1])
    elif IS_WIN and event == "os.kill":
        own_or_refuse(args[0], "os.kill(%s, %s)" % tuple(args[:2]))
    elif IS_WIN and event == "ctypes.dlsym":
        name = args[1] if len(args) > 1 else None
        if isinstance(name, str) and name in _DLL_NEVER and not (name == "TerminateProcess" and getattr(_TLS, "may_end", 0)):
            refuse("the Windows call %s through ctypes (it ends, limits or starts a process, or stops the PC): replace "
                   "ctypes.WinDLL in the test" % name)
    elif IS_WIN and event == "_winapi.OpenProcess":
        if len(args) > 1 and isinstance(args[1], int) and args[1] & 0x0001:           # PROCESS_TERMINATE
            own_or_refuse(args[0], "_winapi.OpenProcess(%s) with the right to end it" % (args[0],))
    elif IS_WIN and event == "_winapi.CreateProcess":
        check_command(args[1] if args[1] else args[0], executable=args[0])
    elif IS_WIN and event in ("socket.getaddrinfo", "socket.gethostbyname"):
        if not _name_ok(args[0]):
            refuse("a name look-up of %r (no DNS in tests)" % (args[0],))


# ----------------------------------------------------------------------------- 5. failing loudly (see 6 above)
def _hook_unittest():
    TC = unittest.TestCase
    orig_setup, orig_method, orig_teardown = TC._callSetUp, TC._callTestMethod, TC._callTearDown

    def _callSetUp(self):
        report("before this test started (class set-up, an import, or a thread of an earlier test)")
        orig_setup(self)
        report("in setUp")

    def _callTestMethod(self, method):
        orig_method(self, method)
        report("in this test")

    def _callTearDown(self):
        orig_teardown(self)
        report("in tearDown")
    TC._callSetUp, TC._callTestMethod, TC._callTearDown = _callSetUp, _callTestMethod, _callTearDown


def _at_exit():
    left = _take()
    if left:
        sys.stderr.write("\ntestguard: %d refusal(s) that no test reported:\n  %s\n" % (len(left), "\n  ".join(left)))
        sys.stderr.flush()
        os._exit(70)


def installed():
    """True when the guard is in place in this process (test_testguard.py checks the details)."""
    return getattr(sys, "_es_testguard", None) is not None


def _install():
    _move_folders()
    platform.uname()        # Python keeps the answer. On a busy PC it runs "cmd /c ver" for it, which the guard would refuse
    import ctypes
    _ORIG["WinDLL"] = getattr(ctypes, "WinDLL", None)
    _ORIG["execute_child"] = subprocess.Popen._execute_child
    subprocess.Popen._execute_child = _guarded_execute_child
    _wrap_os()
    _wrap_socket()
    sys.meta_path.insert(0, _Finder())
    for name, after in _AFTER.items():         # imported before the guard (should not happen): guard them now
        if name in sys.modules:
            after(sys.modules[name])
    _hook_unittest()
    _FORBIDDEN[:] = forbidden_roots() if IS_WIN else []
    sys.addaudithook(_audit)
    atexit.register(_at_exit)
    sys._es_testguard = sys.modules.get(__name__)


_first = getattr(sys, "_es_testguard", None)
if _first is not None and _first is not sys.modules.get(__name__):
    # imported a second time under another name: use the first copy's state, never install twice
    globals().update({k: v for k, v in vars(_first).items() if not k.startswith("__")})
else:
    _install()
