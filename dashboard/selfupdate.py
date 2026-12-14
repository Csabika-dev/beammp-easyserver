"""EasyServer updating itself: check a GitHub release, download it, swap the files, roll back if it won't start.

This is optional and off by default. Only Stable releases from the official GitHub
project are ever installed, and only after every check below has passed:

  1. the release is a normal one (not a draft, not a pre-release) with a plain tag like v1.18.0;
  2. the ZIP has a SHA-256 checksum from GitHub, and the download matches it byte for byte;
  3. only the files on a short allowlist are unpacked - anything else in the ZIP is ignored,
     and a ZIP with a suspicious path or a link in it is refused as a whole;
  4. the unpacked files say they are the version and the platform that was asked for.

Windows: the dashboard does steps 1-4 itself, copies this file to data\\selfupdate\\runner.py and
starts it ("apply-windows"). The copy waits for the dashboard to exit, makes a backup, swaps the
files, starts the new dashboard and watches it. If it doesn't start, the backup is put back.
Nothing here needs admin rights.

Linux: the root helper starts this file as root ("linux-root"). It does steps 1-4 again by
itself (it trusts nothing the dashboard says except the version number), makes a backup, runs
the checked installer in its narrow "--self-update" mode and watches the dashboard the same way.

Standard library only, and it never imports dashboard.py: it must keep working while the
dashboard's own files are being replaced. Run with "python -I".
"""
import calendar
import filecmp
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import signal
import ssl
import stat as statmod
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

REPO = "Csabika-dev/beammp-easyserver"
API_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
DOWNLOAD_BASE = "https://github.com/%s/releases/download/" % REPO
USER_AGENT = "BeamMP-EasyServer"
ASSETS = {"windows": "BeamMP-EasyServer-Windows.zip", "linux": "BeamMP-EasyServer-Linux.zip"}

MAX_META = 2 * 1024 * 1024          # the release description from GitHub
MAX_ZIP = 50 * 1024 * 1024          # the download
MAX_ENTRIES = 2000                  # files in the ZIP
MAX_UNPACKED = 200 * 1024 * 1024    # all of them unpacked
MAX_MANIFEST = 64 * 1024
SOAK = 48 * 3600                    # automatic installs wait this long after a release
HELPER_MAX = 15 * 60                # the Windows updater is long done after this (it needs 3-4 minutes at most)

# [0-9], not \d: \d also takes digits of other scripts, and these strings end up in paths and in root's hands
TAG_RE = re.compile(r"v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
VERSION_RE = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
ID_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
BOOT_RE = re.compile(r"version=([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}) pid=([0-9]{1,10})[ \t\r\n]*")

MANIFEST = "selfupdate.json"
_DASH = (r"dashboard/[A-Za-z0-9_-]+\.(py|html|json)",
         r"dashboard/lang/[a-z]{2}(-[a-z]{2})?\.json",
         r"dashboard/EasyServerStats/main\.lua")
ALLOW = {"windows": _DASH + (r"(easyserver-common|start-server|add-mods)\.ps1",),
         "linux": _DASH + (r"install\.sh", r"control\.py")}
PLUGIN = "dashboard/EasyServerStats/main.lua"
WIN_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.I)

WIN_TASK = "BeamMP Dashboard (EasyServer)"
SELFUPDATE_MARK = "# selfupdate-mode: 1"       # an install.sh that knows "--self-update" has this line
LINUX_PATHS = {
    "es": "/usr/local/lib/beammp-easyserver",          # scripts (root)
    "etc": "/etc/beammp-easyserver",                   # install.env, and where the result is written
    "state": "/var/lib/beammp-easyserver/selfupdate",  # download, unpacked files, backup (root, 0700)
    "units": "/etc/systemd/system",
    "install": "/opt/beammp-server",
    "data": "/opt/beammp-server/.easyserver",          # the dashboard's own folder: root only reads boot.txt
    "unit": "beammp-dashboard",
    "dash_user": "beammp-dash",
}
PLUGIN_DIRS = ("Resources", "Server", "EasyServerStats")
PLUGIN_MAX = 4 * 1024 * 1024


class UpdateError(Exception):
    """Something about a release or an update is not right. code is a short word for the dashboard."""

    def __init__(self, code, msg=""):
        Exception.__init__(self, msg or code)
        self.code = code


def newer(a, b):
    """Is version a newer than version b? False for anything that is not a plain x.y.z version."""
    if not (isinstance(a, str) and isinstance(b, str) and VERSION_RE.fullmatch(a) and VERSION_RE.fullmatch(b)):
        return False
    return tuple(map(int, a.split("."))) > tuple(map(int, b.split(".")))


def allowlist(platform):
    """The files a self-update may write, as compiled patterns for the whole name."""
    if platform not in ALLOW:
        raise UpdateError("bad_platform", "unknown platform %r" % (platform,))
    return [re.compile(p) for p in ALLOW[platform]]


def write_json(path, obj, mode=None):
    """Whole file or nothing: written next to the target, then moved over it."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        _remove(tmp)
        raise


def read_json(path, limit=MAX_MANIFEST):
    try:
        with open(path, "rb") as f:
            d = json.loads(f.read(limit + 1).decode("utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _is_link(path):
    return os.path.islink(path) or bool(getattr(os.path, "isjunction", lambda p: False)(path))


def _plain_file(path):
    """Is there a plain file with this name? One look, and it never follows a link."""
    try:
        return statmod.S_ISREG(os.lstat(path).st_mode)
    except (OSError, ValueError):
        return False


def _retry(fn, sleep=time.sleep, tries=5, wait=0.3):
    """A file that a virus scanner or the indexer holds open is free again within a second: try a few times."""
    for n in range(tries):
        try:
            return fn()
        except OSError:
            if n == tries - 1:
                raise
            sleep(wait)


# ----------------------------------------------------------------------------- the release on GitHub
class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """GitHub sends downloads on to its file servers. Following is fine, leaving https is not."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith("https://"):
            raise UpdateError("bad_redirect", "redirect away from https")
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)


def urlopen(req, timeout=30):
    """The only place this file touches the network (tests replace it)."""
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                                         _HttpsOnly())
    return opener.open(req, timeout=timeout)


def fetch_release(timeout=20):
    """What GitHub says about the newest Stable release, as it came (check_release judges it)."""
    req = urllib.request.Request(API_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with urlopen(req, timeout=timeout) as r:
            raw = r.read(MAX_META + 1)
    except UpdateError:
        raise
    except (OSError, ValueError) as e:
        raise UpdateError("network", str(e))
    if len(raw) > MAX_META:
        raise UpdateError("bad_release", "release description too long")
    try:
        meta = json.loads(raw.decode("utf-8"))
    except ValueError:
        meta = None
    if not isinstance(meta, dict):
        raise UpdateError("bad_release", "not a release description")
    return meta


def _published(text):
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def check_release(meta, installed, platform, now=None, soak=0, required=None):
    """Is this release one we may install? Returns what to download, or raises UpdateError.

    soak: refuse a release younger than this many seconds (automatic installs pass SOAK; "Install
    now" and the root side pass nothing). A release at or below `required` skips the wait.
    required: the plain version text ("1.18.0") of the oldest version that may still run, not the
    dashboard's easy_required dict. Anything else (None, a dict, "1.x") means: nothing is required,
    the release waits like any other.
    """
    if platform not in ASSETS:
        raise UpdateError("bad_platform")
    if not isinstance(meta, dict):
        raise UpdateError("bad_release")
    tag = meta.get("tag_name")
    if not isinstance(tag, str) or not TAG_RE.fullmatch(tag):
        raise UpdateError("bad_tag", "not a Stable version tag")
    if meta.get("draft") is not False:
        raise UpdateError("draft")
    if meta.get("prerelease") is not False:
        raise UpdateError("prerelease")
    version = tag[1:]
    if not newer(version, installed):
        raise UpdateError("not_newer", "%s is not newer than %s" % (version, installed))
    assets = meta.get("assets")
    found = [a for a in assets if isinstance(a, dict) and a.get("name") == ASSETS[platform]] \
        if isinstance(assets, list) else []
    if len(found) != 1:
        raise UpdateError("no_asset", "%s is not in the release" % ASSETS[platform])
    a = found[0]
    digest = a.get("digest")
    if digest is None:
        raise UpdateError("no_digest", "GitHub gave no checksum for the download")
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise UpdateError("bad_digest")
    size = a.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise UpdateError("bad_size")
    if size > MAX_ZIP:
        raise UpdateError("too_big")
    url = a.get("browser_download_url")
    if not isinstance(url, str) or url != DOWNLOAD_BASE + tag + "/" + ASSETS[platform]:
        raise UpdateError("bad_url", "the download is not on the official releases page")
    published = _published(meta.get("published_at"))
    urgent = isinstance(required, str) and bool(VERSION_RE.fullmatch(required)) and not newer(version, required)
    if soak and not urgent:
        t = time.time() if now is None else now
        if published is None or t < published + soak:
            raise UpdateError("soak", "too new to install automatically")
    return {"version": version, "tag": tag, "name": a["name"], "url": url, "size": size,
            "sha256": digest[len("sha256:"):], "published": published, "published_at": meta.get("published_at")}


def download_verified(asset, dir, timeout=60):
    """Download what check_release returned into dir. Returns the path, or raises and leaves nothing behind."""
    url, size, want = asset.get("url"), asset.get("size"), asset.get("sha256")
    if not isinstance(url, str) or not url.startswith(DOWNLOAD_BASE):
        raise UpdateError("bad_url")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_ZIP:
        raise UpdateError("bad_size")
    if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
        raise UpdateError("bad_digest")
    os.makedirs(dir, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="download-", suffix=".zip", dir=dir)
    try:
        h, n = hashlib.sha256(), 0
        with os.fdopen(fd, "wb") as out:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            try:
                with urlopen(req, timeout=timeout) as r:
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        n += len(chunk)
                        if n > size:
                            raise UpdateError("bad_size", "the download is longer than GitHub said")
                        h.update(chunk)
                        out.write(chunk)
            except UpdateError:
                raise
            except (OSError, ValueError) as e:
                raise UpdateError("network", str(e))
        if n != size:
            raise UpdateError("bad_size", "the download is shorter than GitHub said")
        if not hmac.compare_digest(h.hexdigest(), want):
            raise UpdateError("bad_hash", "the download does not match GitHub's checksum")
    except BaseException:
        _remove(path)
        raise
    return path


# ----------------------------------------------------------------------------- unpacking
def _bad_name(name):
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        return True
    if any(ord(c) < 32 for c in name):
        return True
    parts = name.rstrip("/").split("/")
    return any(p in ("", ".", "..") or WIN_RESERVED.fullmatch(p) for p in parts)


def safe_extract(zip_path, dest, allow):
    """Unpack the allowlisted files (and selfupdate.json) of the ZIP into dest, a new folder of its own.

    allow: "windows", "linux", or patterns for whole names. One bad path or one link anywhere in
    the ZIP refuses all of it. Returns the names that were unpacked.
    """
    pats = allowlist(allow) if isinstance(allow, str) else [re.compile(p) if isinstance(p, str) else p for p in allow]
    fresh = not os.path.exists(dest)
    try:
        try:
            zf = zipfile.ZipFile(zip_path)
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise UpdateError("bad_zip", str(e))
        with zf:
            infos = zf.infolist()
            if len(infos) > MAX_ENTRIES:
                raise UpdateError("too_many", "too many files in the ZIP")
            total, seen, todo = 0, set(), []
            for i in infos:
                name = i.orig_filename
                if name != i.filename or _bad_name(name):
                    raise UpdateError("bad_path", "suspicious path in the ZIP: %r" % (name,))
                if (i.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UpdateError("symlink", "link in the ZIP: %r" % (name,))
                total += i.file_size
                if total > MAX_UNPACKED:
                    raise UpdateError("too_large", "the ZIP unpacks to too much")
                if name.endswith("/"):
                    continue
                if name.lower() in seen:
                    raise UpdateError("bad_zip", "same file twice in the ZIP: %r" % (name,))
                seen.add(name.lower())
                if name == MANIFEST or any(p.fullmatch(name) for p in pats):
                    todo.append(i)
            done, written = [], 0
            for i in todo:
                target = os.path.join(dest, *i.filename.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                try:
                    with zf.open(i) as src, open(target, "wb") as out:
                        while True:
                            chunk = src.read(65536)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > MAX_UNPACKED:
                                raise UpdateError("too_large", "the ZIP unpacks to too much")
                            out.write(chunk)
                except (zipfile.BadZipFile, EOFError, ValueError, RuntimeError, NotImplementedError) as e:
                    raise UpdateError("bad_zip", str(e))
                done.append(i.filename)
        return done
    except BaseException:
        if fresh:
            shutil.rmtree(dest, ignore_errors=True)
        raise


def read_manifest(dir):
    """selfupdate.json of an unpacked release (or of the installed dashboard). Raises UpdateError("bad_manifest")."""
    m = read_json(os.path.join(dir, MANIFEST))
    ok = m is not None and m.get("format") == 1 and isinstance(m.get("version"), str) \
        and VERSION_RE.fullmatch(m["version"]) and m.get("platform") in ASSETS and isinstance(m.get("auto"), bool)
    if ok and m["platform"] == "windows":
        ok = isinstance(m.get("python"), str) and re.fullmatch(r"[0-9]\.[0-9]{1,2}", m["python"]) \
            and isinstance(m.get("guard_sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", m["guard_sha256"])
    if not ok:
        raise UpdateError("bad_manifest", "selfupdate.json is missing or not understood")
    return m


def verify_staged(dir, version, platform):
    """The unpacked files must say they are this version for this platform. Returns the manifest."""
    m = read_manifest(dir)
    if m["version"] != version or m["platform"] != platform:
        raise UpdateError("version_mismatch", "selfupdate.json is for %s %s" % (m["platform"], m["version"]))
    try:
        with open(os.path.join(dir, "dashboard", "dashboard.py"), "rb") as f:
            head = f.read(16 * 1024).decode("utf-8", "replace")
    except OSError:
        raise UpdateError("version_mismatch", "dashboard.py is not in the ZIP")
    if not re.search(r'^EASY_VERSION = "%s"\s*$' % re.escape(version), head, re.M):
        raise UpdateError("version_mismatch", "dashboard.py is not version %s" % version)
    return m


def needs_installer(manifest, guard_path=None, python=None):
    """Why this release can't be installed without admin rights, or None when it can.

    "auto_off": the maintainer marked it; "python": it wants another Python than the one running;
    "guard": the firewall task's script changed (Windows; a missing guard.ps1 counts as changed).
    """
    if manifest.get("auto") is not True:
        return "auto_off"
    if manifest.get("platform") == "windows":
        if manifest.get("python") != (python or "%d.%d" % sys.version_info[:2]):
            return "python"
        if guard_path is None:
            guard_path = os.path.join(os.environ.get("ProgramData") or "C:\\ProgramData", "BeamMP-EasyServer", "guard.ps1")
        try:
            have = sha256_file(guard_path)
        except OSError:
            return "guard"
        if not hmac.compare_digest(have, str(manifest.get("guard_sha256"))):
            return "guard"
    return None


def clear_leftovers(root):
    """Remove what a cut-off download or update left in root: download-*.zip files and staging-* folders."""
    try:
        names = os.listdir(root)
    except OSError:
        return
    for f in names:
        p = os.path.join(root, f)
        if _is_link(p):
            continue
        if f.startswith("staging-") and os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        elif f.startswith("download-") and os.path.isfile(p):
            _remove(p)


def stage(asset, root, platform):
    """Download, check and unpack a release into root/staging-<version>. Returns (folder, manifest).

    Clears older downloads and unpacked releases in root first, so call it only while no update runs.
    """
    if not isinstance(asset.get("version"), str) or not VERSION_RE.fullmatch(asset["version"]):
        raise UpdateError("bad_version")
    clear_leftovers(root)
    dest = os.path.join(root, "staging-" + asset["version"])
    shutil.rmtree(dest, ignore_errors=True)
    path = download_verified(asset, root)
    try:
        safe_extract(path, dest, platform)
    finally:
        _remove(path)
    try:
        return dest, verify_staged(dest, asset["version"], platform)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise


# ----------------------------------------------------------------------------- boot.txt, run.json, result.json
def write_boot(base, version, pid=None):
    """The dashboard writes this once its port is open: proof for the updater that it started."""
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, "boot.txt")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="ascii", newline="\n") as f:
        f.write("version=%s pid=%d\n" % (version, os.getpid() if pid is None else pid))
    os.replace(tmp, path)


def parse_boot(text):
    m = BOOT_RE.fullmatch(text or "")
    return (m.group(1), int(m.group(2))) if m else None


def read_boot(base):
    """(version, pid) from boot.txt, or None."""
    try:
        with open(os.path.join(base, "boot.txt"), "rb") as f:
            return parse_boot(f.read(257).decode("ascii", "replace"))
    except OSError:
        return None


def _result(run, result, code, clock=time.time):
    return {"id": run.get("id"), "from": run.get("from"), "to": run.get("to"), "result": result, "code": code,
            "at": int(clock())}


def boot_report(base, alive=None, clock=time.time):
    """For the dashboard when it starts: how the last update ended, or None if there was none (or it still runs).

    A run.json without a result.json, whose updater is gone, was cut off half-way: "incomplete".
    After a reboot the updater's process id may belong to some other program, so a run that is
    older than any updater can take (HELPER_MAX) is cut off too, whatever that process id says.
    """
    run = read_json(os.path.join(base, "run.json"))
    res = read_json(os.path.join(base, "result.json"))
    if run is None:
        return res
    if res is not None and res.get("id") == run.get("id"):
        return res
    pid = run.get("pid")
    began = run.get("helper_started", run.get("started"))
    known = isinstance(began, (int, float)) and not isinstance(began, bool)
    stale = known and clock() - began > HELPER_MAX
    if not stale and isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and (alive or _alive)(pid):
        return None
    return _result(run, "incomplete", "incomplete", clock)


# ----------------------------------------------------------------------------- processes
def _alive(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.OpenProcess(0x00100000, False, int(pid))            # SYNCHRONIZE
        if not h:
            return ctypes.get_last_error() == 5                    # exists, but not ours to look at
        try:
            return k.WaitForSingleObject(h, 0) == 0x102            # WAIT_TIMEOUT: still running
        finally:
            k.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _kill(pid):
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.OpenProcess.restype = wintypes.HANDLE
            k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k.OpenProcess(0x0001, False, int(pid))             # PROCESS_TERMINATE
            if h:
                k.TerminateProcess(h, 1)
                k.CloseHandle(h)
        else:
            os.kill(int(pid), 9)
    except OSError:
        pass


def _schtasks(*args):
    exe = os.path.join(os.environ.get("SystemRoot") or "C:\\Windows", "System32", "schtasks.exe")
    try:
        return subprocess.run([exe] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30, creationflags=0x08000000).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


def _win_start(es_dir):
    """Start the dashboard the way Windows does at logon; if that isn't allowed, start it directly.
    Returns the process id when it was started directly."""
    if _schtasks("/Run", "/TN", WIN_TASK) == 0:
        return None
    pyw = os.path.join(es_dir, "python", "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = sys.executable
    dash = os.path.join(es_dir, "dashboard")
    cmd = [pyw, os.path.join(dash, "dashboard.py")]
    kw = dict(cwd=dash, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    flags = 0x00000008 | 0x08000000                                # DETACHED_PROCESS | CREATE_NO_WINDOW
    try:
        return subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw).pid     # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        return subprocess.Popen(cmd, creationflags=flags, **kw).pid


def _win_stop(pids):
    _schtasks("/End", "/TN", WIN_TASK)
    for pid in pids:
        _kill(pid)


# ----------------------------------------------------------------------------- Windows: swap, watch, roll back
def _plugin_folders(server_dir):
    """Where the game plugin lives: the main server and every extra server made in the dashboard."""
    out = [os.path.join(server_dir, *PLUGIN_DIRS)]
    servers = os.path.join(server_dir, "servers")
    try:
        names = sorted(os.listdir(servers))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(servers, n)
        if os.path.isdir(d) and not _is_link(d):
            # the server of another game has a plain file server.properties and nothing at all called ServerConfig.toml:
            # no plugin there. Every other folder gets it, also a broken one. (_plugin_places and install.sh ask the same.)
            if _plain_file(os.path.join(d, "server.properties")) and not os.path.lexists(os.path.join(d, "ServerConfig.toml")):
                continue
            out.append(os.path.join(d, *PLUGIN_DIRS))
    return out


def _win_targets(staging, es_dir, server_dir):
    """[(file in staging, where it goes)] - only allowlisted names, whatever else is in staging."""
    pats, pairs = allowlist("windows"), []
    for root, dirs, files in os.walk(staging):
        dirs.sort()
        for f in sorted(files):
            src = os.path.join(root, f)
            name = os.path.relpath(src, staging).replace(os.sep, "/")
            if _is_link(src):
                continue
            if name == MANIFEST:
                pairs.append((src, os.path.join(es_dir, "dashboard", MANIFEST)))
            elif name == PLUGIN:
                pairs += [(src, os.path.join(d, "main.lua")) for d in _plugin_folders(server_dir)]
            elif not any(p.fullmatch(name) for p in pats):
                continue
            elif name.startswith("dashboard/"):
                pairs.append((src, os.path.join(es_dir, *name.split("/"))))
            else:
                pairs.append((src, os.path.join(es_dir, name)))
    return pairs


def _win_backup(base, es_dir, server_dir, targets, run, clock=time.time):
    """Copy everything an update may touch to base\\backup (only the last backup is kept)."""
    keep = set(os.path.abspath(d) for _s, d in targets)
    dash = os.path.join(es_dir, "dashboard")
    for root, dirs, files in os.walk(dash):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not _is_link(os.path.join(root, d))]
        keep.update(os.path.abspath(os.path.join(root, f)) for f in files)
    keep.update(os.path.abspath(os.path.join(es_dir, f)) for f in ("easyserver-common.ps1", "start-server.ps1", "add-mods.ps1"))
    keep.update(os.path.abspath(os.path.join(d, "main.lua")) for d in _plugin_folders(server_dir))
    data = os.path.join(es_dir, "data")
    try:
        keep.update(os.path.abspath(os.path.join(data, f)) for f in os.listdir(data) if f.lower().endswith(".json"))
    except OSError:
        pass
    new = os.path.join(base, "backup.new")
    shutil.rmtree(new, ignore_errors=True)
    try:
        os.makedirs(os.path.join(new, "files"))
        index = []
        for n, path in enumerate(sorted(keep)):
            rel = os.path.relpath(path, server_dir)
            if rel.startswith("..") or os.path.isabs(rel):
                raise UpdateError("backup_failed", "outside the server folder: %s" % path)
            saved = None
            if os.path.isfile(path) and not _is_link(path):
                saved = "%05d" % n
                shutil.copyfile(path, os.path.join(new, "files", saved))
            elif os.path.lexists(path):
                raise UpdateError("backup_failed", "not a plain file: %s" % path)
            index.append({"path": rel.replace(os.sep, "/"), "saved": saved})
        write_json(os.path.join(new, "index.json"), {"from": run.get("from"), "to": run.get("to"), "at": int(clock()),
                                                     "files": index})
        old = os.path.join(base, "backup")
        shutil.rmtree(old, ignore_errors=True)
        os.rename(new, old)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise


def _win_prepare(targets):
    """Write every new file next to its place as <name>.new. Nothing that is installed changes here,
    and if one copy fails (a full disk) the .new files are removed again. Returns where they go."""
    staged = []
    try:
        for src, dst in targets:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            staged.append(dst)
            shutil.copyfile(src, dst + ".new")
    except BaseException:
        for dst in staged:
            _remove(dst + ".new")
        raise
    return staged


def _win_commit(staged, sleep=time.sleep):
    """Move the prepared .new files in. If one can't be moved, the .new files that are left are removed;
    the files that were already moved stay (the caller puts the backup back)."""
    try:
        for dst in staged:
            _retry(lambda: os.replace(dst + ".new", dst), sleep)
    except BaseException:
        for dst in staged:
            _remove(dst + ".new")
        raise


def _win_restore(base, es_dir, server_dir, sleep=time.sleep):
    """Put the backup back byte for byte: changed files restored, files that are new removed.

    One file that can't be put back does not stop the others: all of them are tried (a locked file
    several times), then UpdateError("rollback_failed") names the ones that are still wrong.
    """
    back = os.path.join(base, "backup")
    idx = read_json(os.path.join(back, "index.json"), limit=8 * 1024 * 1024)
    if idx is None or not isinstance(idx.get("files"), list):
        raise UpdateError("rollback_failed", "the backup can't be read")
    todo = []
    for e in idx["files"]:           # read all of the list before the first file is touched
        rel, saved = (e.get("path"), e.get("saved")) if isinstance(e, dict) else (None, None)
        if not isinstance(rel, str) or not rel or ".." in rel.split("/") or rel.startswith("/") or ":" in rel \
                or "\\" in rel or not (saved is None or (isinstance(saved, str) and re.fullmatch(r"[0-9]{5,}", saved))):
            raise UpdateError("rollback_failed", "the backup can't be read")
        todo.append((rel, os.path.join(server_dir, *rel.split("/")), saved))
    known, failed = set(), []
    for rel, path, saved in todo:
        known.add(os.path.normcase(os.path.abspath(path)))
        try:
            _remove(path + ".new")
            if saved is None:
                if os.path.lexists(path):
                    _retry(lambda: os.remove(path), sleep)
                continue
            src = os.path.join(back, "files", saved)
            if os.path.isfile(path) and not _is_link(path) and filecmp.cmp(src, path, shallow=False):
                continue                 # never changed: nothing to write (and no disk space needed)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(src, path + ".new")
            _retry(lambda: os.replace(path + ".new", path), sleep)
        except OSError as e:
            _remove(path + ".new")
            failed.append(rel)
            _log(base, "could not put back %s: %r" % (rel, e))
    data = os.path.join(es_dir, "data")
    try:
        names = os.listdir(data)
    except OSError:
        names = []
    for f in names:              # settings files the new version made in its few minutes
        p = os.path.join(data, f)
        if f.lower().endswith(".json") and os.path.isfile(p) and os.path.normcase(os.path.abspath(p)) not in known:
            _remove(p)
    if failed:
        raise UpdateError("rollback_failed", "could not put back: " + ", ".join(failed[:20]))


def _log(base, text):
    try:
        path = os.path.join(base, "runner.log")
        if os.path.exists(path) and os.path.getsize(path) > 256 * 1024:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def apply_windows(run_id, base=None, start=None, stop=None, alive=None, sleep=time.sleep, clock=time.time,
                  wait_exit=30, wait_boot=90, wait_alive=60):
    """The Windows updater. Runs as a copy of this file in <server>\\EasyServer\\data\\selfupdate (= base),
    after the dashboard has unpacked the checked release into base\\staging-<version> and written run.json.

    start() starts the dashboard and returns its process id if it knows it; stop(pids) stops it;
    alive(pid) says if a process still runs. Returns what it wrote to result.json.
    """
    base = os.path.abspath(base or os.path.dirname(os.path.abspath(__file__)))
    es_dir = os.path.dirname(os.path.dirname(base))
    server_dir = os.path.dirname(es_dir)
    start = start or (lambda: _win_start(es_dir))
    stop = stop or _win_stop
    alive = alive or _alive
    run_file = os.path.join(base, "run.json")
    run = read_json(run_file)

    def finish(result, code):
        res = _result(run, result, code, clock)
        _log(base, "%s %s -> %s: %s %s" % (run_id, res.get("from"), res.get("to"), result, code))
        try:
            _retry(lambda: write_json(os.path.join(base, "result.json"), res), sleep, tries=3)
            _remove(run_file)
        except OSError as e:
            # without a result, run.json must stay: the dashboard then reports this run as "incomplete"
            # instead of showing the result of an older update, or nothing at all
            _log(base, "could not write result.json: %r" % (e,))
        shutil.rmtree(os.path.join(base, "staging-" + run["to"]), ignore_errors=True)
        return res

    def start_safely():
        try:
            return start()
        except Exception as e:
            _log(base, "could not start the dashboard: %r" % (e,))
            return None

    if os.path.basename(base).lower() != "selfupdate" or os.path.basename(os.path.dirname(base)).lower() != "data":
        return {"id": run_id, "from": None, "to": None, "result": "failed", "code": "bad_place", "at": int(clock())}
    if not isinstance(run_id, str) or not ID_RE.fullmatch(run_id) or run is None or run.get("id") != run_id \
            or not all(isinstance(run.get(k), str) and VERSION_RE.fullmatch(run[k]) for k in ("from", "to")):
        _log(base, "%r: no run.json for this id, nothing done" % (run_id,))      # not ours: leave every file alone
        return {"id": run_id, "from": None, "to": None, "result": "failed", "code": "bad_run", "at": int(clock())}
    new, old_pid = run["to"], run.get("pid")
    run["dashboard_pid"], run["pid"] = old_pid, os.getpid()     # from here on "pid" is this updater
    run["helper_started"] = int(clock())
    try:
        write_json(run_file, run)
    except OSError:
        pass

    # 1. the old dashboard must be gone
    if isinstance(old_pid, int) and not isinstance(old_pid, bool) and old_pid > 0:
        end = clock() + wait_exit
        while alive(old_pid) and clock() < end:
            sleep(0.5)
        if alive(old_pid):
            return finish("failed", "old_running")      # still running and nothing was touched

    # the unpacked release, checked once more (nothing is changed yet; the old dashboard is started again)
    staging = os.path.join(base, "staging-" + new)
    try:
        verify_staged(staging, new, "windows")
        targets = _win_targets(staging, es_dir, server_dir)
        if not any(os.path.basename(d) == "dashboard.py" for _s, d in targets):
            raise UpdateError("bad_staging")
    except (UpdateError, OSError) as e:
        start_safely()
        return finish("failed", getattr(e, "code", "bad_staging"))

    # 2. backup
    try:
        _win_backup(base, es_dir, server_dir, targets, run, clock)
    except Exception as e:
        _log(base, "backup failed: %r" % (e,))
        start_safely()
        return finish("failed", "backup_failed")

    # 3. the new files, next to their places. If this fails (a full disk), nothing has changed yet.
    try:
        staged = _win_prepare(targets)
    except Exception as e:
        _log(base, "could not copy the new files, nothing was changed: %r" % (e,))
        start_safely()
        return finish("failed", "install_failed")

    pids = []
    try:
        # 3. swap   4. start   5. watch
        _remove(os.path.join(base, "boot.txt"))
        _win_commit(staged, sleep)
        p = start()
        if p:
            pids.append(p)
        end = clock() + wait_boot
        while True:
            boot = read_boot(base)
            if boot and boot[0] == new:
                break
            if clock() >= end:
                raise UpdateError("no_boot", "the new dashboard did not start")
            sleep(1)
        pids.append(boot[1])
        end = clock() + wait_alive
        while clock() < end:
            if not alive(boot[1]):
                break
            sleep(min(2, max(0.1, end - clock())))
        if not alive(boot[1]):
            raise UpdateError("died", "the new dashboard stopped again")
    except Exception as e:
        # 6. back to how it was
        code = getattr(e, "code", "error")
        _log(base, "rolling back: %r" % (e,))
        result = "rolled_back"
        try:
            stop(pids)
            end = clock() + 10
            while any(alive(p) for p in pids) and clock() < end:
                sleep(0.5)
        except Exception as e2:
            _log(base, "stop failed: %r" % (e2,))
        try:
            _win_restore(base, es_dir, server_dir, sleep)
        except Exception as e2:
            _log(base, "restore failed: %r" % (e2,))
            result, code = "failed", "rollback_failed"
        _remove(os.path.join(base, "boot.txt"))
        start_safely()
        return finish(result, code)
    return finish("ok", "")


# ----------------------------------------------------------------------------- Linux: the root side
def _group_members(gid):
    """Names of everyone in this group (root left out), or None when that can't be found out."""
    try:
        import grp
        import pwd
        names = set(grp.getgrgid(gid).gr_mem)
        names.update(u.pw_name for u in pwd.getpwall() if u.pw_gid == gid)
        root = set(u.pw_name for u in pwd.getpwall() if u.pw_uid == 0)
    except (ImportError, KeyError, OSError):
        return None
    return sorted(names - root)


def root_owned(path, stat=os.stat):
    """True if the file and every folder above it belong to root and only root can change them.

    Writable for everyone is never fine. Writable for the group is fine when that group is root's,
    or a system group nobody is in: Debian ships /usr/local as root:staff 2775, with staff empty.
    """
    p = os.path.realpath(path)
    while True:
        try:
            st = stat(p)
        except OSError:
            return False
        if st.st_uid != 0 or st.st_mode & 0o002:
            return False
        if st.st_mode & 0o020 and st.st_gid != 0 and (st.st_gid >= 1000 or _group_members(st.st_gid) != []):
            return False
        parent = os.path.dirname(p)
        if parent == p:
            return True
        p = parent


def read_env(path):
    """KEY=value lines of install.env."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f.read(65536).splitlines():
                k, sep, v = line.partition("=")
                if sep and re.fullmatch(r"[A-Z_][A-Z0-9_]*", k.strip()):
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except (OSError, ValueError):
        pass
    return out


def _run(cmd, timeout=60, group=False):
    """Run a command and wait for it. group=True: in a process group of its own, and when the time is
    up the whole group is killed (the installer and everything it started) before TimeoutExpired is raised."""
    if not group:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    with tempfile.TemporaryFile() as log:         # a file, not a pipe: a child that lingers can't make us wait
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
        try:
            p.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(p.pid, getattr(signal, "SIGKILL", 9))
            except (AttributeError, OSError):
                p.kill()
            p.wait()
            raise
        log.seek(0)
        return subprocess.CompletedProcess(cmd, p.returncode, log.read().decode("utf-8", "replace"), "")


_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRFLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW
_SAFE_FDS = bool(_NOFOLLOW) and os.open in getattr(os, "supports_dir_fd", ())


def _walk_fd(root, dirs):
    """Open root/dirs... one folder at a time, never through a link."""
    fd = os.open(root, _DIRFLAGS)
    try:
        for d in dirs:
            nfd = os.open(d, _DIRFLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd


def _plugin_read(root, dirs):
    """main.lua in root/dirs as (bytes, mode, uid, gid), or None. The game server's user owns these
    folders, so root reads without following links, and only a plain file that has one name."""
    if not _SAFE_FDS:                         # not Linux (tests on Windows)
        path = os.path.join(root, *(list(dirs) + ["main.lua"]))
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        st = os.stat(path)
        with open(path, "rb") as f:
            return f.read(PLUGIN_MAX), st.st_mode & 0o777, st.st_uid, st.st_gid
    try:
        dfd = _walk_fd(root, dirs)
    except OSError:
        return None
    try:
        fd = os.open("main.lua", os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
    except OSError:
        return None
    finally:
        os.close(dfd)
    try:
        st = os.fstat(fd)
        if not statmod.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > PLUGIN_MAX:
            return None
        data = b""
        while len(data) <= PLUGIN_MAX:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
        return data[:PLUGIN_MAX], st.st_mode & 0o777, st.st_uid, st.st_gid
    except OSError:
        return None
    finally:
        os.close(fd)


def _plugin_write(root, dirs, data, mode, uid, gid):
    """Put main.lua back in root/dirs, the same careful way. False if the folder is gone or odd."""
    if not _SAFE_FDS:
        d = os.path.join(root, *dirs)
        if not os.path.isdir(d) or os.path.islink(d):
            return False
        with open(os.path.join(d, "main.lua.tmp"), "wb") as f:
            f.write(data)
        os.replace(os.path.join(d, "main.lua.tmp"), os.path.join(d, "main.lua"))
        return True
    try:
        dfd = _walk_fd(root, dirs)
    except OSError:
        return False
    tmp = "main.lua.selfupdate"
    try:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            try:
                os.fchown(fd, uid, gid)
            except OSError:
                pass
            os.fchmod(fd, (mode & 0o777) or 0o644)
        finally:
            os.close(fd)
        os.rename(tmp, "main.lua", src_dir_fd=dfd, dst_dir_fd=dfd)
        return True
    except OSError:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except OSError:
            pass
        return False
    finally:
        os.close(dfd)


def _plugin_places(P):
    """[(name in the backup, folders below the install folder)]"""
    out = [("plugin/main", list(PLUGIN_DIRS))]
    servers = os.path.join(P["install"], "servers")
    try:
        names = sorted(os.listdir(servers))
    except OSError:
        names = []
    for n in names:
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n):
            # another game's server has no plugin: the same question as in _plugin_folders. Root only looks if the
            # names are there. It never reads the files, and it follows no link (a linked folder stays in the list,
            # and _plugin_read refuses it).
            d = os.path.join(servers, n)
            if not _is_link(d) and _plain_file(os.path.join(d, "server.properties")) \
                    and not os.path.lexists(os.path.join(d, "ServerConfig.toml")):
                continue
            out.append(("plugin/servers/" + n, ["servers", n] + list(PLUGIN_DIRS)))
    return out


def _linux_backup(P, tar_path):
    """backup.tar: the scripts, the systemd units, install.env and the game plugin. Never the secrets."""
    tmp = tar_path + ".tmp"
    _remove(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w") as tar:
        def add(path, name):
            st = os.lstat(path)
            if statmod.S_ISDIR(st.st_mode):
                info = tarfile.TarInfo(name)
                info.type, info.mode, info.uid, info.gid, info.mtime = tarfile.DIRTYPE, st.st_mode & 0o7777, st.st_uid, st.st_gid, int(st.st_mtime)
                tar.addfile(info)
            elif statmod.S_ISREG(st.st_mode):
                with open(path, "rb") as f:
                    data = f.read()
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.uid, info.gid, info.mtime = len(data), st.st_mode & 0o7777, st.st_uid, st.st_gid, int(st.st_mtime)
                tar.addfile(info, io.BytesIO(data))

        es = P["es"]
        for root, dirs, files in os.walk(es):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not os.path.islink(os.path.join(root, d)))
            rel = os.path.relpath(root, es).replace(os.sep, "/")
            base = "es" if rel == "." else "es/" + rel
            add(root, base)
            for f in sorted(files):
                add(os.path.join(root, f), base + "/" + f)
        try:
            units = sorted(os.listdir(P["units"]))
        except OSError:
            units = []
        for f in units:
            if f.startswith("beammp-"):
                add(os.path.join(P["units"], f), "units/" + f)
        env = os.path.join(P["etc"], "install.env")
        if os.path.isfile(env):
            add(env, "etc/install.env")
        for name, dirs in _plugin_places(P):
            got = _plugin_read(P["install"], dirs)
            if got:
                info = tarfile.TarInfo(name + "/main.lua")
                info.size, info.mode, info.uid, info.gid = len(got[0]), got[1], got[2], got[3]
                tar.addfile(info, io.BytesIO(got[0]))
    os.replace(tmp, tar_path)


def _linux_restore(P, tar_path):
    """Put backup.tar back. The scripts, units and install.env must all work; the plugin is best effort."""
    places = {"es": P["es"], "units": P["units"], "etc": P["etc"]}
    with tarfile.open(tar_path, "r") as tar:
        had = set(info.name for info in tar.getmembers())
        for root, dirs, files in os.walk(P["es"]):          # scripts the new version added
            dirs[:] = [d for d in dirs if d != "__pycache__" and not os.path.islink(os.path.join(root, d))]
            rel = os.path.relpath(root, P["es"]).replace(os.sep, "/")
            for f in files:
                if ("es/" + f if rel == "." else "es/%s/%s" % (rel, f)) not in had:
                    _remove(os.path.join(root, f))
        for info in tar.getmembers():
            parts = info.name.split("/")
            if any(p in ("", ".", "..") for p in parts):
                raise UpdateError("rollback_failed", "the backup can't be read")
            if parts[0] == "plugin":
                dirs = None
                if info.isreg() and parts[1:] == ["main", "main.lua"]:
                    dirs = list(PLUGIN_DIRS)
                elif info.isreg() and len(parts) == 4 and parts[1] == "servers" and parts[3] == "main.lua":
                    dirs = ["servers", parts[2]] + list(PLUGIN_DIRS)
                if dirs:
                    _plugin_write(P["install"], dirs, tar.extractfile(info).read(), info.mode, info.uid, info.gid)
                continue
            if parts[0] not in places:
                continue
            path = os.path.join(places[parts[0]], *parts[1:])
            if info.isdir():
                os.makedirs(path, exist_ok=True)
            elif info.isreg():
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".rollback", "wb") as f:
                    f.write(tar.extractfile(info).read())
                os.replace(path + ".rollback", path)
            else:
                continue
            os.chmod(path, info.mode & 0o7777)
            if hasattr(os, "chown"):
                try:
                    os.chown(path, info.uid, info.gid)
                except OSError:
                    pass


def _linux_boot(P):
    """(version, pid) from the dashboard's boot.txt, or None. Root reads a folder it doesn't own: no links,
    a plain small file, and it must belong to the dashboard's user."""
    import pwd
    try:
        uid = pwd.getpwnam(P["dash_user"]).pw_uid
        dfd = os.open(os.path.join(P["data"], "selfupdate"), _DIRFLAGS)
    except (KeyError, OSError):
        return None
    try:
        fd = os.open("boot.txt", os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
    except OSError:
        return None
    finally:
        os.close(dfd)
    try:
        st = os.fstat(fd)
        if not statmod.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_size > 256:
            return None
        return parse_boot(os.read(fd, 257).decode("ascii", "replace"))
    except OSError:
        return None
    finally:
        os.close(fd)


def linux_root(version, paths=None, run=None, euid=None, stat=os.stat, script=None, boot=None,
               sleep=time.sleep, clock=time.time, wait_boot=90, wait_alive=60):
    """The Linux updater, as root in its own systemd unit. Trusts only the version number it is given:
    it finds, checks and unpacks the release itself. Returns the result it wrote to self-update.json.

    run(cmd, timeout=...) runs a command; euid() is who we are; stat() and script are for the
    "only root can change this file" check; boot() reads the dashboard's boot.txt.
    """
    P = dict(LINUX_PATHS)
    P.update(paths or {})
    install = run or (lambda cmd, timeout=600: _run(cmd, timeout=timeout, group=True))
    run = run or _run
    boot = boot or (lambda: _linux_boot(P))
    res = {"id": "%s-%d" % (version, int(clock())), "from": None, "to": version}

    def out(result, code):
        return _result(res, result, code, clock)

    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        return out("failed", "bad_version")
    if (euid or getattr(os, "geteuid", lambda: -1))() != 0:
        return out("failed", "not_root")           # (not root: could not write the result anyway)

    state = P["state"]
    staging = os.path.join(state, "staging-" + version)
    tar_path = os.path.join(state, "backup.tar")

    def report(r):
        print("self-update %s -> %s: %s %s" % (r["from"], version, r["result"], r["code"]))
        try:
            write_json(os.path.join(P["etc"], "self-update.json"), r, mode=0o644)
        except OSError as e:
            print("could not write the result: %s" % e)
        return r

    def done(result, code):
        shutil.rmtree(staging, ignore_errors=True)
        return report(out(result, code))

    def active():
        return run(["systemctl", "is-active", P["unit"]]).stdout.strip() == "active"

    def restarts():
        return run(["systemctl", "show", P["unit"], "-p", "NRestarts", "--value"]).stdout.strip()

    def main_pid():
        return run(["systemctl", "show", P["unit"], "-p", "MainPID", "--value"]).stdout.strip()

    if not root_owned(script or os.path.abspath(__file__), stat):
        # the dashboard should hear why; the result folder itself must be root's for that
        r = out("failed", "unsafe_path")
        return report(r) if root_owned(P["etc"], stat) else r

    # 1. find, check, unpack
    try:
        installed = read_env(os.path.join(P["etc"], "install.env")).get("EASY_VERSION") or ""
        if not VERSION_RE.fullmatch(installed):
            raise UpdateError("not_installed")
        res["from"] = installed
        os.makedirs(state, mode=0o700, exist_ok=True)
        if os.path.islink(state) or not root_owned(state, stat):
            raise UpdateError("unsafe_path")
        os.chmod(state, 0o700)
        clear_leftovers(state)                        # whatever an earlier, cut-off run left
        asset = check_release(fetch_release(), installed, "linux")
        if asset["version"] != version:
            raise UpdateError("wrong_version", "the newest release is %s" % asset["version"])
        _dir, manifest = stage(asset, state, "linux")
        installer = os.path.join(staging, "install.sh")
        try:
            with open(installer, encoding="utf-8", errors="replace") as f:
                marked = any(line.strip() == SELFUPDATE_MARK for line in f)
        except OSError:
            marked = False
        if needs_installer(manifest) or not marked:
            raise UpdateError("needs_installer")
    except UpdateError as e:
        return done("failed", e.code)
    except (OSError, ValueError) as e:
        print("self-update: %r" % (e,))
        return done("failed", "error")

    # 2. backup
    try:
        _linux_backup(P, tar_path)
    except Exception as e:
        print("self-update: backup failed: %r" % (e,))
        return done("failed", "backup_failed")

    try:
        # 3. the checked installer, in its narrow mode   4. watch the dashboard
        try:
            r = install(["env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "bash", installer, "--self-update"], timeout=600)
        except subprocess.TimeoutExpired:
            raise UpdateError("install_timeout")
        if r.returncode != 0:
            print("self-update: the installer said %s\n%s" % (r.returncode, (r.stdout or "")[-2000:]))
            raise UpdateError("install_failed")
        end = clock() + wait_boot
        while True:
            b = boot()          # boot.txt must be from the process systemd runs now, not left from an earlier try
            if b and b[0] == version and str(b[1]) == main_pid():
                break
            if clock() >= end:
                raise UpdateError("no_boot", "the new dashboard did not start")
            sleep(2)
        before = restarts()
        end = clock() + wait_alive
        while clock() < end:
            if not active():
                break
            sleep(min(5, max(0.1, end - clock())))
        if not active() or restarts() != before:
            raise UpdateError("died", "the new dashboard stopped again")
    except Exception as e:
        # 5. back to how it was
        code = getattr(e, "code", "error")
        print("self-update: rolling back: %r" % (e,))
        result = "rolled_back"
        try:
            run(["systemctl", "stop", P["unit"]])
            _linux_restore(P, tar_path)
            run(["systemctl", "daemon-reload"])
        except Exception as e2:
            print("self-update: rollback failed: %r" % (e2,))
            result, code = "failed", "rollback_failed"
        try:
            run(["systemctl", "start", P["unit"]])
        except Exception as e2:
            print("self-update: could not start the dashboard: %r" % (e2,))
        return done(result, code)
    return done("ok", "")


# ----------------------------------------------------------------------------- command line
def main(argv=None):
    import argparse
    for name in ("stdout", "stderr"):          # pythonw.exe has neither
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    ap = argparse.ArgumentParser(prog="selfupdate.py", description="EasyServer self-update (started by the dashboard).")
    sub = ap.add_subparsers(dest="cmd")
    w = sub.add_parser("apply-windows", help="swap in the release the dashboard unpacked, roll back if it won't start")
    w.add_argument("--id", required=True)
    lx = sub.add_parser("linux-root", help="as root: download, check and install this version")
    lx.add_argument("--version", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "apply-windows":
        try:
            res = apply_windows(args.id)
        except Exception as e:
            _log(os.path.dirname(os.path.abspath(__file__)), "updater crashed: %r" % (e,))
            return 1
    elif args.cmd == "linux-root":
        res = linux_root(args.version)
    else:
        ap.print_help()
        return 2
    return 0 if res.get("result") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
