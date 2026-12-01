"""BeamMP EasyServer - the container's main process (Docker and Pterodactyl).

In a container there is no systemd and no root helper. This one program does their jobs:
  - starts the BeamMP game server and the EasyServer dashboard, restarts them when they crash,
  - keeps the dashboard's saved keys (one file in the data folder, readable only by this user),
  - answers the dashboard's control requests (the same request/answer files as linux/control.py,
    but only start/stop/restart, keys, dashboard restart and the BeamMP update),
  - restarts the game server when mods or ServerConfig.toml change (like apply.sh on Linux),
  - writes status.json for the dashboard, and stops everything cleanly within a few seconds.

Python standard library only. Run as:  python3 -I -B /opt/easyserver/supervisor.py
Nothing runs at import time (the tests import this file on Windows too): all work starts in main().
It never prints a key or a password.
"""
import base64
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

# ---------------------------------------------------------------- constants (tests read these with ast)
READY_LINE = "EasyServer is ready"           # the egg's startup.done string, exact
SECRET_NAMES = ("MODS_PASSWORD", "VT_API_KEY", "DISCORD_WEBHOOK", "SMTP_PASSWORD", "TOTP_SECRET",
                "BEAMMP_AUTH_KEY", "DISCORD_BOT_TOKEN", "DUCKDNS_TOKEN", "NTFY_TOPIC", "WAKE_TOPIC", "USERS_KEY",
                "TELEGRAM_TOKEN", "CUSTOM_WEBHOOK", "SUPPORTER_KEY", "GDRIVE_SECRET", "GDRIVE_REFRESH")
ASSET_RE = r"BeamMP-Server\.[a-z]+\.\d+(\.\d+)?\.(x86_64|arm64)"   # same as control.py update_server
VERSION_RE = r"v?\d{1,3}\.\d{1,3}\.\d{1,3}"
KEY_RE = r"[A-Za-z0-9-]+"                    # an AuthKey, as launch.sh accepts it
PLAIN_KEY_RE = r"[A-Za-z0-9-]{8,128}"        # a key found in ServerConfig.toml that is moved into the store
RELEASES = "https://github.com/BeamMP/BeamMP-Server/releases"
HOME = "/home/container"                     # from env BEAMMP_DIR, falls back to this
RUN_DIR = "/tmp/easyserver"                  # tmpfs: control files, runtime config with the key, status.json
APP_DIR = "/opt/easyserver"
DASH_DIR = "/opt/easyserver/dashboard"
ASSET_FILE = "/opt/easyserver/asset"         # written by the Dockerfile per CPU type
MAX_BIN = 200 * 1024 * 1024                  # download cap
MAX_CFG = 256 * 1024                         # ServerConfig.toml is read up to this size
MAX_SECRETS = 64 * 1024                      # secrets.container is read up to this size
MAX_REQ = 64 * 1024                          # one control request
MAX_STATUS = 4096
CRASH_LIMIT = (5, 600)                       # 5 unexpected exits in 10 min -> "failed", no more restarts
RESTART_DELAY = 5                            # seconds before a crashed program is started again (systemd RestartSec=5)
STOP_GRACE = 7                               # seconds after SIGINT before SIGKILL (server and dashboard together)
STATUS_EVERY = 10                            # status.json is rewritten at least this often (heartbeat)
WATCH_EVERY = 5                              # mods/config fingerprint is checked this often
SETTLE = 15                                  # a change must stay the same this long before the server restarts
SWEEP_LIMIT = 3600                           # the mod check before a start may take at most this long
ANSWER_AGE = 600                             # control answers older than this are deleted
TICK = 0.5
SECRETS_FILE = "secrets.container"           # in DATA_DIR
IMPORT_DIR = "migrate"                       # in DATA_DIR: a server zip that waits to be imported (dashboard.py
#                                              MIGRATE_DIR). It holds the old ServerConfig.toml, AuthKey included.
RESET_MARKER = "login-reset.done"            # in DATA_DIR
DEVICES_FILE = "devices.json"                # in DATA_DIR: the dashboard's remembered devices (a login reset removes it)
VERSION_STAMP = "beammp-version"             # in DATA_DIR: which BeamMP version the last download asked for
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# Every environment variable this program reads (the egg's variables must be in this list).
KNOWN_ENV = ("EASY_CONTAINER", "P_SERVER_UUID", "EASY_BEAMMP_ASSET", "SERVER_PORT", "DASHBOARD_PORT",
             "BEAMMP_AUTH_KEY", "EASY_OWNER_PASSWORD", "EASY_RESET_LOGIN", "BEAMMP_SERVER_VERSION",
             "TZ", "HOME", "BEAMMP_DIR", "PATH", "LANG")
# Control actions that take time: they run in a worker thread so the main loop keeps going.
SLOW_ACTIONS = ("start", "stop", "restart", "update-server")
MAX_JOBS = 16                                # slow jobs queued at once; more requests are answered "busy"

# ---------------------------------------------------------------- console lines (English only, like installer output)
MSG_DOWNLOADING = "Downloading the BeamMP server (%s)..."
MSG_DOWNLOADED = "BeamMP server downloaded."
MSG_DOWNLOAD_FAILED = "Could not download the BeamMP server. Check the internet connection, then restart."
MSG_NO_KEY = "No AuthKey yet: set BEAMMP_AUTH_KEY in your hosting panel, or add it on the dashboard."
MSG_PW_SET = "Owner password set from EASY_OWNER_PASSWORD."
MSG_PW_RESET = "Owner login was reset from EASY_OWNER_PASSWORD. Set EASY_RESET_LOGIN back to 0."
MSG_RESET_AGAIN = "Set EASY_RESET_LOGIN back to 0."
MSG_PW_BAD = ("EASY_OWNER_PASSWORD must be at least 12 characters, with no space at the start or end. "
              "The dashboard stays locked until it is set.")
MSG_KEY_MOVED = "Moved the AuthKey out of ServerConfig.toml into the dashboard's key store."
MSG_KEY_PANEL = "Removed the AuthKey from ServerConfig.toml: the one from your hosting panel (BEAMMP_AUTH_KEY) is used."
MSG_KEY_BAD = ("Removed the AuthKey line from ServerConfig.toml: it does not look like an AuthKey. "
               "Set the key in your hosting panel or on the dashboard.")
MSG_PIN_CHANGE = "BEAMMP_SERVER_VERSION is %s: getting that BeamMP server."
MSG_PIN_KEPT = "The BeamMP server that is already installed stays in use."
MSG_IGNORE_ADD = "Add this line to .pteroignore, so panel backups leave the dashboard's keys out: %s"
MSG_SAME_PORT = "DASHBOARD_PORT is the same as the game port. Pick another port; the dashboard stays off until then."
MSG_DASH_URL = "Dashboard: https://<server address>:%d (this port must be one of the server's allocations)"
MSG_APPLIED = "Mods or settings changed - server restarted."
MSG_NOT_RUNNING = "The BeamMP server is not running."
MSG_CRASHING = "The BeamMP server keeps crashing - it stays off until you start it on the dashboard."
MSG_DASH_CRASHING = "The dashboard keeps crashing - restart the container to try again."
MSG_NOT_WRITABLE = "The data folder %s is not writable by this user (uid %s). Fix its owner, then start again."
MSG_BAD_PORT = "%s must be a number from 1024 to 65535."
MSG_BAD_VERSION = "BEAMMP_SERVER_VERSION must be latest or a version like 3.9.3."
MSG_STOPPING = "Stopping..."
MSG_STOPPED = "Stopped."

# ---------------------------------------------------------------- answers to the dashboard (server notes/errors)
ANS_NOT_AVAILABLE = "Not available in the Docker version."
ANS_ONE_SERVER = "Only one server runs in the Docker version."
ANS_KEY_IN_PANEL = "Your AuthKey is set in the hosting panel. Change it there."
ANS_NO_KEY = "Add your AuthKey first."
ANS_PINNED = "The BeamMP version is fixed in your hosting panel (BEAMMP_SERVER_VERSION). Change it there."

STATES = ("running", "stopped", "starting", "stopping", "restarting", "failed")


def say(line):
    """One console line (the panel console shows it). Never call this with a key or a password."""
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- small file helpers
def _nofollow():
    return getattr(os, "O_NOFOLLOW", 0)


def read_capped(path, cap):
    """Bytes of a regular file (not a link), at most `cap`. None when missing, a link or unreadable."""
    try:
        fd = os.open(path, os.O_RDONLY | _nofollow() | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        out = b""
        while len(out) < cap:
            chunk = os.read(fd, min(65536, cap - len(out)))
            if not chunk:
                break
            out += chunk
        return out
    except OSError:
        return None
    finally:
        os.close(fd)


def read_text(path, cap=MAX_CFG):
    b = read_capped(path, cap)
    return None if b is None else b.decode("utf-8", "replace")


def write_atomic(path, data, mode=0o600):
    """tmp + rename in the same folder. The rename replaces a link, it never writes through one."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + os.path.basename(path) + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def is_link(path):
    try:
        return stat.S_ISLNK(os.lstat(path).st_mode)
    except OSError:
        return False


def _nl(text):
    return "\r\n" if "\r\n" in text else "\n"


# ---------------------------------------------------------------- environment
def check_env(env, asset_file=ASSET_FILE):
    """Reads and checks the environment. Returns a dict; `error` is set when the container can't start."""
    out = {"error": "", "warnings": [], "server_port": 0, "dash_port": 0, "dash_off": False,
           "container": "docker", "version": "latest", "asset": ""}
    for name, key, default in (("SERVER_PORT", "server_port", "30814"), ("DASHBOARD_PORT", "dash_port", "30815")):
        raw = (env.get(name) or default).strip()
        if not re.fullmatch(r"\d{1,5}", raw) or not 1024 <= int(raw) <= 65535:
            out["error"] = MSG_BAD_PORT % name
            return out
        out[key] = int(raw)
    if out["dash_port"] == out["server_port"]:
        out["dash_off"] = True
        out["warnings"].append(MSG_SAME_PORT)
    out["container"] = "pterodactyl" if env.get("P_SERVER_UUID") else "docker"
    ver = (env.get("BEAMMP_SERVER_VERSION") or "latest").strip()
    if ver != "latest" and not re.fullmatch(VERSION_RE, ver):
        out["warnings"].append(MSG_BAD_VERSION)
        ver = None                            # no download possible until it is fixed
    out["version"] = ver
    asset = (env.get("EASY_BEAMMP_ASSET") or "").strip()
    if not re.fullmatch(ASSET_RE, asset):
        b = read_capped(asset_file, 128)
        asset = (b or b"").decode("ascii", "replace").strip()
        if not re.fullmatch(ASSET_RE, asset):
            asset = ""
    out["asset"] = asset
    return out


class Child:
    """One program the supervisor runs (the game server or the dashboard)."""

    def __init__(self, name):
        self.name = name
        self.proc = None
        self.state = "stopped"
        self.why = ""
        self.started = 0
        self.restarts = 0
        self.crashes = []          # times of unexpected exits
        self.restart_at = None
        self.stop_requested = False
        self.stop_seq = 0          # goes up with every stop or restart request (see start_server's seq)

    def running(self):
        return self.proc is not None and self.proc.poll() is None


class State:
    """Everything the supervisor knows. Tests build one with a temp folder and a fake environment."""

    def __init__(self, env=None, home=None, run=None, dash_dir=None, asset_file=ASSET_FILE):
        self.env = dict(os.environ if env is None else env)
        self.home = home or self.env.get("BEAMMP_DIR") or HOME
        self.run = run or RUN_DIR
        self.dash_dir = dash_dir or DASH_DIR
        self.data = os.path.join(self.home, ".easyserver")
        self.cfg = check_env(self.env, asset_file)
        self.secrets = {}
        self.server = Child("server")
        self.dash = Child("dashboard")
        self.login_reset = False       # passed to the dashboard once after a reset
        self.dash_restart_at = None
        self.shutting_down = False
        self.signals = 0
        self.lock = threading.RLock()  # guards the children's fields
        self.op_lock = threading.Lock()  # one slow job (start/stop/update/apply) at a time
        self.busy = 0                  # slow jobs queued or running
        self.sweep_proc = None
        self.sweep_cancelled = False
        self.fp_applied = None
        self.fp_pending = None
        self.fp_since = 0
        self.next_watch = 0
        self.status_last = None
        self.status_at = 0
        self.clock = time.time         # wall clock (status file)
        self.mono = time.monotonic     # timers
        self.sleep = time.sleep

    # paths
    def p(self, *parts):
        return os.path.join(self.home, *parts)

    @property
    def secrets_file(self):
        return os.path.join(self.data, SECRETS_FILE)

    @property
    def runtime_cfg(self):
        return os.path.join(self.run, "main", "ServerConfig.toml")

    @property
    def ctl_in(self):
        return os.path.join(self.run, "ctl-in")

    @property
    def ctl_out(self):
        return os.path.join(self.run, "ctl-out")

    @property
    def binary(self):
        return self.p("BeamMP-Server")

    # keys
    def env_key(self):
        k = (self.env.get("BEAMMP_AUTH_KEY") or "").strip()
        return k

    def auth_key(self):
        """The AuthKey to use: the panel's wins over the stored one. "" = none."""
        k = self.env_key() or self.secrets.get("BEAMMP_AUTH_KEY", "")
        return k if re.fullmatch(KEY_RE, k or "") else ""


# ---------------------------------------------------------------- volume
def _safe_dir(path, mode=None):
    """Makes a real folder (never through a link). False when a link or a file is in the way."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            os.mkdir(path, 0o700 if mode is None else mode)
        except FileExistsError:
            pass
        st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        return False
    if mode is not None and hasattr(os, "getuid"):
        if st.st_uid != os.getuid():
            return False
        os.chmod(path, mode)
    return True


def prepare_volume(st):
    """Checks that the volume is writable and makes the folders. False (after a console line) = stop."""
    uid = os.getuid() if hasattr(os, "getuid") else "?"
    if not os.path.isdir(st.home) or not os.access(st.home, os.W_OK):
        say(MSG_NOT_WRITABLE % (st.home, uid))
        return False
    try:
        for sub in ("Resources", "Resources/Client", "Resources/Server", ".easyserver"):
            if not _safe_dir(st.p(*sub.split("/"))):
                say("The folder %s is a link or a file. Remove it, then start again." % st.p(*sub.split("/")))
                return False
    except PermissionError:
        say(MSG_NOT_WRITABLE % (st.home, uid))
        return False
    try:
        os.makedirs(os.path.dirname(st.run) or "/", exist_ok=True)
        for d in (st.run, st.ctl_in, st.ctl_out, os.path.dirname(st.runtime_cfg)):
            if not _safe_dir(d, 0o700):
                say("The folder %s is not safe to use. Restart the container." % d)
                return False
    except OSError as e:
        say("Could not prepare %s (%s)." % (st.run, e.__class__.__name__))
        return False
    return True


# ---------------------------------------------------------------- BeamMP program
def easy_version(st):
    b = read_capped(os.path.join(st.dash_dir, "dashboard.py"), 8192) or b""
    m = re.search(rb'^EASY_VERSION = "(\d+\.\d+\.\d+)"', b, re.M)
    return m.group(1).decode() if m else "docker"


def download_url(asset, version):
    if not re.fullmatch(ASSET_RE, asset or ""):
        return None
    if version == "latest":
        return RELEASES + "/latest/download/" + asset
    if version and re.fullmatch(VERSION_RE, version):
        return RELEASES + "/download/v" + version.lstrip("v") + "/" + asset
    return None


def download_server(st, opener=None):
    """Downloads BeamMP-Server into the volume. Returns (ok, message)."""
    asset = st.cfg.get("asset", "")
    url = download_url(asset, st.cfg.get("version"))
    if not url:
        say(MSG_DOWNLOAD_FAILED)
        return False, "update failed: no valid BeamMP build or version"
    say(MSG_DOWNLOADING % asset)
    opener = opener or urllib.request.urlopen
    fd, tmp = tempfile.mkstemp(dir=st.home, prefix=".update-")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "BeamMP-EasyServer/" + easy_version(st)})
        size = 0
        with opener(req, timeout=300) as r, os.fdopen(fd, "wb", closefd=False) as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BIN:
                    raise ValueError("too big")
                f.write(chunk)
            f.flush()
        os.lseek(fd, 0, 0)
        if os.read(fd, 4) != b"\x7fELF":
            raise ValueError("not a Linux program")
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o755)
        os.close(fd)
        fd = None
        os.replace(tmp, st.binary)
        write_version_stamp(st)
        say(MSG_DOWNLOADED)
        return True, "updated"
    except Exception as e:
        say(MSG_DOWNLOAD_FAILED)
        return False, "update failed: %s" % e.__class__.__name__
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.lexists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def has_binary(st):
    try:
        s = os.stat(st.binary)
        return stat.S_ISREG(s.st_mode) and s.st_size > 0
    except OSError:
        return False


def write_version_stamp(st):
    """Notes which version the download asked for, and which file it gave (size and time), next to the keys."""
    try:
        s = os.stat(st.binary)
        ver = (st.cfg.get("version") or "").lstrip("v")
        write_atomic(os.path.join(st.data, VERSION_STAMP), "%s %d %d\n" % (ver, s.st_size, s.st_mtime_ns), 0o600)
    except OSError:
        pass


def installed_version(st):
    """The version the installed BeamMP-Server was downloaded as ("latest" or "3.9.3"). "" when not known: no
    stamp, or the file is not the one the stamp was written for (the panel's install script or a person put
    another one there)."""
    parts = (read_capped(os.path.join(st.data, VERSION_STAMP), 128) or b"").decode("ascii", "replace").split()
    try:
        s = os.stat(st.binary)
    except OSError:
        return ""
    if len(parts) != 3 or parts[1:] != [str(s.st_size), str(s.st_mtime_ns)]:
        return ""
    return parts[0]


def apply_pinned_version(st, opener=None):
    """A fixed BEAMMP_SERVER_VERSION is downloaded at the start when the installed server is another version (or
    an unknown one). Without this a changed version did nothing: the dashboard's Update button refuses while the
    version is fixed, and a download only happened when the program was missing. With "latest" nothing is
    downloaded here: the dashboard's Update button does that."""
    want = st.cfg.get("version")
    if not want or want == "latest" or not has_binary(st):
        return False
    want = want.lstrip("v")
    if installed_version(st) == want:
        return False
    say(MSG_PIN_CHANGE % want)
    ok, _ = download_server(st, opener)
    if not ok:
        say(MSG_PIN_KEPT)                     # a failed download never replaces the program
    return ok


def ensure_server_binary(st, opener=None):
    if has_binary(st):
        return True
    ok, _ = download_server(st, opener)
    if not ok:
        with st.lock:
            st.server.state, st.server.why = "stopped", "no_binary"
    return ok


# ---------------------------------------------------------------- ServerConfig.toml
DEFAULT_CONFIG = """# BeamMP server settings - created by BeamMP EasyServer
# Change them on the dashboard. The game port comes from your hosting panel (SERVER_PORT).
# The AuthKey is NOT stored here: set it in your hosting panel or on the dashboard.

[General]
Name = "BeamMP EasyServer"
Port = {port}
AuthKey = ""
AllowGuests = true
LogChat = true
Debug = false
IP = "0.0.0.0"
Private = true
InformationPacket = true
Map = "/levels/gridmap_v2/info.json"
Description = "Hosted with BeamMP EasyServer"
MaxCars = 1
MaxPlayers = 8
ResourceFolder = "Resources"
Tags = "Freeroam"

[Misc]
ImScaredOfUpdates = false
UpdateReminderTime = "30s"
"""

_SECTION = re.compile(r"^\s*\[([^\]]*)\]\s*(#.*)?$")
_PORT = re.compile(r"^\s*Port\s*=\s*([^#]*?)\s*(#.*)?$")
_AUTHKEY = re.compile(r"^\s*AuthKey\s*=")
_AUTHKEY_VAL = re.compile(r"""^\s*AuthKey\s*=\s*(?:"([^"]*)"|'([^']*)')\s*(#.*)?$""")
_AUTHKEY_EMPTY = re.compile(r"""^\s*AuthKey\s*=\s*(?:""|'')\s*(#.*)?$""")
_IP = re.compile(r"^\s*IP\s*=")
KEY_LINE = 'AuthKey = "" # not stored here: set it in your hosting panel or on the dashboard'


def ensure_config(st):
    """Writes the default ServerConfig.toml when there is none."""
    path = st.p("ServerConfig.toml")
    if os.path.lexists(path):
        return False
    write_atomic(path, DEFAULT_CONFIG.format(port=st.cfg["server_port"]), 0o640)
    return True


def sync_port(text, port):
    """The config text with [General] Port = port. Only that one line changes (or is added)."""
    nl = _nl(text)
    lines = text.split(nl)
    general = None
    section = None
    for i, line in enumerate(lines):
        m = _SECTION.match(line.lstrip("﻿"))
        if m:
            section = m.group(1).strip()
            if section == "General" and general is None:
                general = i
            continue
        if section == "General":
            pm = _PORT.match(line)
            if pm:
                if pm.group(1) == str(port):
                    return text
                lines[i] = "Port = %d" % port
                return nl.join(lines)
    if general is None:
        bom = "﻿" if text.startswith("﻿") else ""
        return bom + "[General]" + nl + "Port = %d" % port + nl + text[len(bom):]
    lines.insert(general + 1, "Port = %d" % port)
    return nl.join(lines)


def read_whole_config(path):
    """ServerConfig.toml if it fits in MAX_CFG; None when missing, a link or bigger (never written back cut)."""
    b = read_capped(path, MAX_CFG + 1)
    if b is None or len(b) > MAX_CFG:
        return None
    return b.decode("utf-8", "replace")


def sync_port_file(st):
    path = st.p("ServerConfig.toml")
    text = read_whole_config(path)
    if text is None:
        return False
    new = sync_port(text, st.cfg["server_port"])
    if new == text:
        return False
    write_atomic(path, new, 0o640)
    return True


def migrate_plain_key(text, env_key):
    """A key pasted into ServerConfig.toml. Returns (new text, key to store or None).
    The line is always blanked. The key is stored when it looks like a key, also in place of an older stored one
    (pasting a new key here is how panel users replace it); never when the panel sets the key (that one wins)."""
    nl = _nl(text)
    lines = text.split(nl)
    found = None
    changed = False
    for i, line in enumerate(lines):
        if not _AUTHKEY.match(line) or _AUTHKEY_EMPTY.match(line):
            continue
        # anything but an empty string is blanked (triple quotes, no quotes...); only a plain
        # "value" or 'value' can be kept as the key
        m = _AUTHKEY_VAL.match(line)
        val = (m.group(1) if m.group(1) is not None else m.group(2)) if m else ""
        if found is None:
            found = val
        lines[i] = KEY_LINE
        changed = True
    if not changed:
        return text, None
    key = found if (found and re.fullmatch(PLAIN_KEY_RE, found) and not env_key) else None
    return nl.join(lines), key


def migrate_key_file(st):
    path = st.p("ServerConfig.toml")
    if is_link(path):
        return False
    text = read_whole_config(path)
    if text is None:
        return False
    new, key = migrate_plain_key(text, st.env_key())
    if new == text:
        return False
    stored = bool(key)
    if stored:
        st.secrets["BEAMMP_AUTH_KEY"] = key
        save_secrets(st)
    write_atomic(path, new, 0o640)
    # says what really happened: "moved" only when the key was stored
    say(MSG_KEY_MOVED if stored else MSG_KEY_PANEL if st.env_key() else MSG_KEY_BAD)
    return True


def runtime_config(text, key, ipv6):
    """The copy the BeamMP server gets: the AuthKey filled in, IP 0.0.0.0 when there is no IPv6."""
    key = key if re.fullmatch(KEY_RE, key or "") else ""
    nl = _nl(text)
    out = []
    for line in text.split(nl):
        if _AUTHKEY.match(line):
            line = 'AuthKey = "%s"' % key
        elif not ipv6 and _IP.match(line):
            line = 'IP = "0.0.0.0"'
        out.append(line)
    return nl.join(out)


# ---------------------------------------------------------------- game plugin and panel backups
def install_plugin(st):
    """Copies the image's EasyServerStats plugin into the volume when it differs. Refuses links."""
    src = read_capped(os.path.join(st.dash_dir, "EasyServerStats", "main.lua"), 16 * 1024 * 1024)
    if src is None:
        return False
    folder = st.p("Resources", "Server", "EasyServerStats")
    if is_link(st.p("Resources", "Server")) or is_link(folder):
        return False
    if not os.path.lexists(folder):
        os.mkdir(folder, 0o755)
    if not os.path.isdir(folder):
        return False
    dst = os.path.join(folder, "main.lua")
    if is_link(dst):
        return False
    if read_capped(dst, len(src) + 1) == src:
        return False
    write_atomic(dst, src, 0o644)
    return True


def write_pteroignore(st):
    """Pterodactyl only: keep the key file, and a server zip that waits to be imported (the old server's AuthKey
    is in it), out of panel backups. A missing .pteroignore is made; one that is already there (an owner's own,
    or from a server that used another egg before) gets the lines it doesn't have added at the end. Nothing else
    in the file changes. The egg's file_denylist names the same two, for the panel's file manager and SFTP."""
    if st.cfg.get("container") != "pterodactyl":
        return False
    path = st.p(".pteroignore")
    lines = [(".easyserver/" + n).encode("ascii") for n in (SECRETS_FILE, IMPORT_DIR)]
    if not os.path.lexists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _nofollow(), 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(b"".join(line + b"\n" for line in lines))
        return True
    raw = None if is_link(path) else read_capped(path, MAX_CFG + 1)
    have = {x.strip().strip(b"/") for x in raw.splitlines()} if raw is not None else set()
    missing = [line for line in lines if line not in have]
    if raw is not None and not missing:
        return False
    try:
        if raw is None or len(raw) > MAX_CFG:         # a link, not a file, unreadable or huge: not ours to rewrite
            raise OSError("not a plain file")
        nl = b"\r\n" if b"\r\n" in raw else b"\n"
        sep = b"" if not raw or raw.endswith((b"\n", b"\r")) else nl
        write_atomic(path, raw + sep + b"".join(line + nl for line in missing),
                     stat.S_IMODE(os.lstat(path).st_mode) or 0o644)
    except OSError:
        for line in missing:
            say(MSG_IGNORE_ADD % line.decode("ascii"))
        return False
    return True


# ---------------------------------------------------------------- key store
def parse_secrets(raw):
    out = {}
    for line in raw[:MAX_SECRETS].decode("utf-8", "replace").splitlines():
        name, sep, val = line.strip().partition("=")
        if not sep or name not in SECRET_NAMES:
            continue
        try:
            v = base64.b64decode(val.strip(), validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if v and "\n" not in v and "\r" not in v and "\0" not in v and len(v) <= 2048:
            out[name] = v
    return out


def load_secrets(st):
    raw = read_capped(st.secrets_file, MAX_SECRETS)
    st.secrets = parse_secrets(raw) if raw else {}
    return st.secrets


def save_secrets(st):
    lines = ["%s=%s" % (n, base64.b64encode(v.encode("utf-8")).decode("ascii"))
             for n, v in sorted(st.secrets.items()) if n in SECRET_NAMES and v]
    if is_link(st.data):
        raise OSError("data folder is a link")
    write_atomic(st.secrets_file, "\n".join(lines) + ("\n" if lines else ""), 0o600)


def check_secret(name, value=""):
    """Same rules as the dashboard's Secrets.set. Returns an error text or ""."""
    if name not in SECRET_NAMES:
        return "unknown secret"
    if not isinstance(value, str) or "\n" in value or "\r" in value or "\0" in value or len(value) > 2048:
        return "invalid value"
    try:
        value.encode("utf-8")      # a lone surrogate can't be saved or put in an environment
    except UnicodeEncodeError:
        return "invalid value"
    return ""


# ---------------------------------------------------------------- first password and login reset
def password_ok(pw):
    return isinstance(pw, str) and 12 <= len(pw) <= 128 and "\n" not in pw and "\r" not in pw and pw == pw.strip()


def forget_devices(st):
    """A login reset logs out every remembered device. Done here, where the reset happens: the dashboard does it
    too when it starts with EASY_LOGIN_RESET=1, but it may not start in this run (a stop during the start, the
    dashboard port equal to the game port), and the reset only happens once. No file = no remembered device."""
    try:
        os.remove(os.path.join(st.data, DEVICES_FILE))
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def first_password(st):
    """Sets the owner password from EASY_OWNER_PASSWORD (first start, or EASY_RESET_LOGIN=1 once).
    Returns what happened: "set", "reset", "bad", "kept" or "again" (reset already done)."""
    marker = os.path.join(st.data, RESET_MARKER)
    want_reset = (st.env.get("EASY_RESET_LOGIN") or "").strip() == "1"
    result = "kept"
    if not want_reset:
        if os.path.lexists(marker):
            os.remove(marker)
        do_reset = False
    elif os.path.lexists(marker):
        say(MSG_RESET_AGAIN)
        result = "again"
        do_reset = False
    else:
        do_reset = True
    if not do_reset and st.secrets.get("MODS_PASSWORD"):
        return result
    pw = st.env.get("EASY_OWNER_PASSWORD") or ""
    if not password_ok(pw):
        say(MSG_PW_BAD)
        return "bad"
    st.secrets["MODS_PASSWORD"] = pw
    if do_reset:
        st.secrets.pop("TOTP_SECRET", None)
    save_secrets(st)
    if do_reset:
        forget_devices(st)
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _nofollow(), 0o600)
        os.close(fd)
        st.login_reset = True
        say(MSG_PW_RESET)
        return "reset"
    say(MSG_PW_SET)
    return "set"


# ---------------------------------------------------------------- environments of the children
def clean_env(st):
    """The game server's environment: no key, no password, no panel variable (Lua plugins can read it)."""
    e = {"PATH": st.env.get("PATH") or DEFAULT_PATH, "HOME": st.home, "LANG": st.env.get("LANG") or "C.UTF-8",
         "BEAMMP_DIR": st.home}
    if st.env.get("TZ"):
        e["TZ"] = st.env["TZ"]
    return e


def dash_env(st):
    e = clean_env(st)
    e.update({
        "EASY_CONTAINER": st.cfg.get("container") or "docker",
        "DASHBOARD_PORT": str(st.cfg["dash_port"]),
        "SERVER_PORT": str(st.cfg["server_port"]),
        "EASY_CTL_IN": st.ctl_in,
        "EASY_CTL_OUT": st.ctl_out,
        "EASY_RUN": st.run,
        "MODSCAN_CACHE": os.path.join(st.data, "scancache.json"),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    for n, v in st.secrets.items():
        if n in SECRET_NAMES and n != "BEAMMP_AUTH_KEY" and v:
            e[n] = v
    if st.auth_key():
        e["HAS_AUTH_KEY"] = "1"
    if st.env_key():
        e["EASY_AUTHKEY_FROM_PANEL"] = "1"
    if st.login_reset:
        e["EASY_LOGIN_RESET"] = "1"
    return e


def sweep_env(st):
    e = clean_env(st)
    e["MODSCAN_CACHE"] = os.path.join(st.data, "scancache.json")
    e["PYTHONNOUSERSITE"] = "1"
    if st.secrets.get("VT_API_KEY"):
        e["VT_API_KEY"] = st.secrets["VT_API_KEY"]
    return e


# ---------------------------------------------------------------- processes
def _popen(args, **kw):
    if os.name != "nt":
        kw.setdefault("umask", 0o002)
    return subprocess.Popen(args, **kw)


def _signal(proc, sig, group=False):
    """Sends a signal; group=True = the whole process group (the server runs in its own session)."""
    try:
        if group and hasattr(os, "killpg"):
            os.killpg(proc.pid, sig)
        else:
            proc.send_signal(sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


SIGKILL = getattr(signal, "SIGKILL", 9)


def run_sweep(st):
    """The mod check before a start (modscan.py --sweep), with a time limit."""
    args = ["python3", "-I", "-B", os.path.join(st.dash_dir, "modscan.py"), "--sweep",
            st.p("Resources", "Client"), st.p("Resources", "Quarantine")]
    try:
        p = _popen(args, cwd=st.home, env=sweep_env(st), stdin=subprocess.DEVNULL, start_new_session=True)
    except (OSError, ValueError):
        return False
    with st.lock:
        st.sweep_proc, st.sweep_cancelled = p, False
    try:
        p.wait(timeout=SWEEP_LIMIT)
    except subprocess.TimeoutExpired:
        say("The mod check took more than an hour and was stopped.")
        _signal(p, SIGKILL, group=True)
        p.wait()
    finally:
        with st.lock:
            st.sweep_proc = None
    return not st.sweep_cancelled


def cancel_sweep(st):
    """A stop or restart request: ends a running mod check at once. Slow jobs run one at a time, so without
    this a stop would wait behind a start's mod check (up to an hour) and the dashboard would time out."""
    with st.lock:
        sp = st.sweep_proc
        if sp is None or sp.poll() is not None:
            return False
        st.sweep_cancelled = True
        if st.server.state == "starting":
            st.server.stop_requested = True       # the start then ends before it launches the server
    _signal(sp, SIGKILL, group=True)
    return True


def start_server(st, sweep=True, seq=None):
    """Starts the BeamMP server. Returns an answer dict for the dashboard.
    seq: for a start nobody asked for just now (after a crash, or when a key arrived): the server's stop_seq when
    it was queued. Slow jobs wait for each other, so a Stop can come in while such a start still waits; the start
    is then skipped, whichever of the two runs first."""
    with st.lock:
        if st.shutting_down or (seq is not None and st.server.stop_seq != seq):
            return {"ok": False, "msg": "stopping"}
        if st.server.running() or st.server.state == "starting":
            return {"ok": True, "msg": "done"}
        if not st.auth_key():
            st.server.state, st.server.why = "stopped", "no_key"
            return {"ok": False, "msg": ANS_NO_KEY}
        st.server.state, st.server.why = "starting", ""
        st.server.stop_requested = False
    try:
        return _start_server(st, sweep)
    except Exception as e:
        with st.lock:
            if st.server.state == "starting":
                st.server.state, st.server.why = "failed", ""
        return {"ok": False, "msg": "could not start the server (%s)" % e.__class__.__name__}


def _start_server(st, sweep):
    if not ensure_server_binary(st):
        return {"ok": False, "msg": MSG_DOWNLOAD_FAILED}
    if sweep:
        run_sweep(st)
    text = read_text(st.p("ServerConfig.toml"))
    if text is None:
        with st.lock:
            st.server.state, st.server.why = "failed", ""
        return {"ok": False, "msg": "cannot read ServerConfig.toml"}
    cfg = runtime_config(text, st.auth_key(), os.path.exists("/proc/net/if_inet6"))
    try:
        write_atomic(st.runtime_cfg, cfg, 0o600)
    except OSError as e:
        with st.lock:
            st.server.state = "failed"
        return {"ok": False, "msg": "cannot write the runtime config (%s)" % e.__class__.__name__}
    del cfg, text
    with st.lock:
        if st.shutting_down or st.server.stop_requested:
            st.server.state = "stopped"
            return {"ok": False, "msg": "stopping"}
        try:
            st.server.proc = _popen([st.binary, "--config=" + st.runtime_cfg], cwd=st.home, stdin=subprocess.PIPE,
                                    env=clean_env(st), start_new_session=True)
        except (OSError, ValueError) as e:
            st.server.state, st.server.why = "failed", ""
            return {"ok": False, "msg": "could not start the server (%s)" % e.__class__.__name__}
        st.server.state, st.server.why = "running", ""
        st.server.started = int(st.clock())
        st.server.restart_at = None
    st.fp_applied = fingerprint(st.home)
    st.fp_pending = None
    return {"ok": True, "msg": "done"}


def _stop_child(st, child, sig, group):
    with st.lock:
        child.stop_requested = True
        child.restart_at = None
        p = child.proc
        if p is None or p.poll() is not None:
            if child is st.server:
                child.state, child.why = "stopped", ""     # stopped on purpose: no auto-start when a key arrives
            elif child.state != "failed":
                child.state = "stopped"
            return
        child.state = "stopping"
    _signal(p, sig, group)
    end = st.mono() + STOP_GRACE
    while p.poll() is None and st.mono() < end:
        st.sleep(0.1)
    if p.poll() is None:
        _signal(p, SIGKILL, group)
        try:
            p.wait(timeout=5)
        except Exception:
            pass
    with st.lock:
        child.state, child.why = "stopped", ""


def stop_server(st):
    sp = st.sweep_proc
    if sp is not None and sp.poll() is None:
        with st.lock:
            st.server.stop_requested = True
        _signal(sp, SIGKILL, group=True)
    _stop_child(st, st.server, signal.SIGINT, True)
    return {"ok": True, "msg": "done"}


def start_dashboard(st):
    with st.lock:
        if st.shutting_down or st.cfg.get("dash_off") or st.dash.running():
            return False
        try:
            st.dash.proc = _popen(["python3", "-I", "-B", os.path.join(st.dash_dir, "dashboard.py")], cwd=st.home,
                                  env=dash_env(st), stdin=subprocess.DEVNULL, start_new_session=True)
        except (OSError, ValueError):
            st.dash.state = "failed"
            return False
        st.login_reset = False          # the dashboard handles a reset once
        st.dash.stop_requested = False
        st.dash.state, st.dash.started, st.dash.restart_at = "running", int(st.clock()), None
    return True


def restart_dashboard(st):
    _stop_child(st, st.dash, signal.SIGTERM, False)
    return start_dashboard(st)


def _crashed(st, child):
    """An unexpected exit: restart after a pause, or give up after CRASH_LIMIT."""
    now = st.mono()
    child.crashes = [t for t in child.crashes if now - t < CRASH_LIMIT[1]] + [now]
    if len(child.crashes) >= CRASH_LIMIT[0]:
        child.state, child.why, child.restart_at = "failed", "crashed", None
        say(MSG_CRASHING if child is st.server else MSG_DASH_CRASHING)
    else:
        child.state, child.restart_at = "restarting", now + RESTART_DELAY
        child.restarts += 1


def reap(st):
    with st.lock:
        for child in (st.server, st.dash):
            p = child.proc
            if p is None or child.stop_requested or child.state in ("stopping", "starting"):
                continue
            rc = p.poll()
            if rc is None:
                continue
            child.proc = None
            if child is st.server and rc == 0:
                child.state, child.why = "stopped", ""       # systemd Restart=on-failure
            else:
                _crashed(st, child)


def restart_crashed(st):
    now = st.mono()
    with st.lock:
        srv = st.server.state == "restarting" and st.server.restart_at is not None and now >= st.server.restart_at
        dsh = st.dash.state == "restarting" and st.dash.restart_at is not None and now >= st.dash.restart_at
        if srv:
            st.server.restart_at = None
            st.server.state = "stopped"
            seq = st.server.stop_seq
    if dsh:
        start_dashboard(st)
    if srv:
        run_job(st, lambda: start_server(st, seq=seq))


# ---------------------------------------------------------------- slow jobs
def run_job(st, fn, done=None, exclusive=True):
    """Runs fn in a worker thread; exclusive jobs run one at a time. done(result) is called afterwards."""
    with st.lock:
        st.busy += 1

    def work():
        res = None
        try:
            if exclusive:
                with st.op_lock:
                    res = fn()
            else:
                res = fn()
        except Exception as e:
            res = {"ok": False, "msg": "failed (%s)" % e.__class__.__name__}
        finally:
            with st.lock:
                st.busy -= 1
        if done:
            done(res)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------- control requests
def handle(st, req):
    """One control request from the dashboard (or from anything else with our uid: untrusted)."""
    if not isinstance(req, dict):
        return {"ok": False, "msg": "bad request"}
    a = req.get("action")
    if a in ("start", "stop", "restart"):
        if req.get("server", "main") != "main":
            return {"ok": False, "msg": ANS_ONE_SERVER}
        if a in ("stop", "restart"):
            with st.lock:
                st.server.stop_seq += 1
            stop_server(st)
            with st.lock:
                st.server.crashes = []
            if a == "stop":
                return {"ok": True, "msg": "done"}
        with st.lock:
            st.server.crashes = []
        return start_server(st)
    if a in ("set-secret", "unset-secret"):
        name = req.get("name")
        value = req.get("value", "") if a == "set-secret" else ""
        err = check_secret(name, value)
        if err:
            return {"ok": False, "msg": err}
        if name == "BEAMMP_AUTH_KEY" and st.env_key():
            return {"ok": False, "msg": ANS_KEY_IN_PANEL}
        value = value.strip()
        with st.lock:                       # worker threads read st.secrets while they build environments
            old = dict(st.secrets)
            if value:
                st.secrets[name] = value
            else:
                st.secrets.pop(name, None)
            try:
                save_secrets(st)
            except OSError as e:
                st.secrets = old            # memory and file stay the same
                return {"ok": False, "msg": "could not save (%s)" % e.__class__.__name__}
        if name == "BEAMMP_AUTH_KEY" and value:
            with st.lock:
                waiting = st.server.state == "stopped" and st.server.why == "no_key"
                seq = st.server.stop_seq
                if waiting and req.get("autostart") is False:
                    # an import brought the key: the dashboard starts the server itself when everything is in
                    # place, and only if the owner asked for it (the old server may still run with this key)
                    st.server.why = ""
                    waiting = False
            if waiting:
                run_job(st, lambda: start_server(st, seq=seq))
        return {"ok": True, "msg": "saved"}
    if a == "restart-dashboard":
        with st.lock:
            st.dash_restart_at = st.mono() + 1
        return {"ok": True, "msg": "restarting"}
    if a == "update-server":
        if st.cfg.get("version") != "latest":
            return {"ok": False, "msg": ANS_PINNED}
        was = st.server.running()
        ok, msg = download_server(st)
        if not ok:
            return {"ok": False, "msg": msg}
        if was:
            stop_server(st)
            start_server(st)
        return {"ok": True, "msg": "updated"}
    return {"ok": False, "msg": ANS_NOT_AVAILABLE}


def _answer(st, rid, res):
    try:
        write_atomic(os.path.join(st.ctl_out, rid + ".json"), json.dumps(res), 0o600)
    except OSError:
        pass


def serve_control(st):
    """Reads waiting requests from ctl-in and answers in ctl-out (same files as control.py)."""
    try:
        names = sorted(n for n in os.listdir(st.ctl_in) if n.endswith(".req"))[:200]
    except OSError:
        return 0
    uid = os.getuid() if hasattr(os, "getuid") else None
    n_done = 0
    for n in names:
        path = os.path.join(st.ctl_in, n)
        rid = n[:-4]
        try:
            fd = os.open(path, os.O_RDONLY | _nofollow() | getattr(os, "O_NONBLOCK", 0))
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass
            continue
        try:
            fst = os.fstat(fd)
            ok_file = (stat.S_ISREG(fst.st_mode) and (uid is None or fst.st_uid == uid)
                       and fst.st_size <= MAX_REQ)
            raw = os.read(fd, MAX_REQ + 1) if ok_file else b""
        finally:
            os.close(fd)
            try:
                os.unlink(path)
            except OSError:
                pass
        if not ok_file or not re.fullmatch(r"[a-f0-9]{32}", rid):
            continue
        n_done += 1
        try:
            req = json.loads(raw)
            if not isinstance(req, dict) or req.get("id") != rid:
                raise ValueError
        except (ValueError, RecursionError):        # deeply nested JSON raises RecursionError, not ValueError
            _answer(st, rid, {"ok": False, "msg": "bad request"})
            continue
        if req.get("action") in ("stop", "restart"):
            with st.lock:
                st.server.stop_seq += 1             # counted when it arrives: starts queued before it are skipped
            cancel_sweep(st)                        # a stop must not wait up to an hour behind a mod check
        if req.get("action") in SLOW_ACTIONS:
            if st.busy >= MAX_JOBS:
                _answer(st, rid, {"ok": False, "msg": "busy"})
                continue
            run_job(st, lambda req=req: handle(st, req), lambda res, rid=rid: _answer(st, rid, res))
        else:
            try:
                res = handle(st, req)
            except Exception as e:
                res = {"ok": False, "msg": "failed (%s)" % e.__class__.__name__}
            _answer(st, rid, res)
    # tidy up old answers
    try:
        now = time.time()
        for n in os.listdir(st.ctl_out):
            p = os.path.join(st.ctl_out, n)
            try:
                if now - os.lstat(p).st_mtime > ANSWER_AGE:
                    os.unlink(p)
            except OSError:
                pass
    except OSError:
        pass
    return n_done


# ---------------------------------------------------------------- mods and config changes (apply.sh)
def fingerprint(home):
    """Changes when a mod zip or ServerConfig.toml changes, not for other files."""
    h = hashlib.sha256()
    folder = os.path.join(home, "Resources", "Client")
    items = []
    try:
        for n in os.listdir(folder):
            if n.lower().endswith(".zip"):
                try:
                    s = os.lstat(os.path.join(folder, n))
                except OSError:
                    continue
                items.append((n, s.st_size, s.st_mtime_ns))
    except OSError:
        pass
    for n, size, mt in sorted(items):
        h.update(("%s\0%d\0%d\n" % (n, size, mt)).encode("utf-8", "replace"))
    h.update(b"--config--\n")
    h.update(read_capped(os.path.join(home, "ServerConfig.toml"), MAX_CFG) or b"")
    return h.hexdigest()


def watch_changes(st):
    """Restarts a running server 15 s after mods or the config changed (and stayed the same)."""
    fp = fingerprint(st.home)
    now = st.mono()
    if st.fp_applied is None:
        st.fp_applied = fp
        return False
    if fp == st.fp_applied:
        st.fp_pending = None
        return False
    if fp != st.fp_pending:
        st.fp_pending, st.fp_since = fp, now
        return False
    if now - st.fp_since < SETTLE or st.busy:
        return False
    st.fp_applied, st.fp_pending = fp, None

    def apply():
        if not run_sweep(st):                     # cancelled by a stop or restart request: that one decides
            return None
        if not st.server.running():
            return None
        stop_server(st)
        res = start_server(st, sweep=False)       # just checked above
        if res.get("ok"):
            say(MSG_APPLIED)
        return res

    run_job(st, apply)
    return True


# ---------------------------------------------------------------- status.json
def status_doc(st):
    s = st.server
    with st.lock:
        pid = s.proc.pid if (s.proc is not None and s.state == "running") else 0
        state = s.state if s.state in STATES else "stopped"
        return {"main": {"state": state, "pid": pid, "started": s.started if state == "running" else 0,
                         "restarts": s.restarts, "why": s.why}}


def write_status(st, force=False):
    """Rewritten when something changed and at least every STATUS_EVERY seconds (heartbeat)."""
    servers = status_doc(st)
    now = st.clock()
    if not force and servers == st.status_last and now - st.status_at < STATUS_EVERY:
        return False
    data = json.dumps({"v": 1, "t": int(now), "servers": servers})
    if len(data) > MAX_STATUS:
        return False
    try:
        write_atomic(os.path.join(st.run, "status.json"), data, 0o600)
    except OSError:
        return False
    st.status_last, st.status_at = servers, now
    return True


# ---------------------------------------------------------------- console input
def forward_stdin(st, stream=None):
    """Panel console -> BeamMP's console. Ends quietly on EOF."""
    stream = stream or getattr(sys.stdin, "buffer", None)
    if stream is None:
        return
    while True:
        try:
            line = stream.readline(4096)
        except (OSError, ValueError):
            return
        if not line:
            return
        if not line.endswith(b"\n"):
            # longer than a line may be: skip the rest of it
            while line and not line.endswith(b"\n"):
                line = stream.readline(4096)
            continue
        if len(line) > 1025:
            continue
        p = st.server.proc
        if p is None or p.poll() is not None or p.stdin is None:
            say(MSG_NOT_RUNNING)
            continue
        try:
            p.stdin.write(line)
            p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass


# ---------------------------------------------------------------- stopping
def shutdown(st):
    """Stops the server (SIGINT) and the dashboard (SIGTERM) at the same time; SIGKILL after STOP_GRACE."""
    with st.lock:
        st.shutting_down = True
        st.server.stop_requested = st.dash.stop_requested = True
    say(MSG_STOPPING)
    sp = st.sweep_proc
    if sp is not None and sp.poll() is None:
        _signal(sp, SIGKILL, True)
    procs = []
    for child, sig, group in ((st.server, signal.SIGINT, True), (st.dash, signal.SIGTERM, False)):
        p = child.proc
        if p is not None and p.poll() is None:
            _signal(p, sig, group)
            procs.append((child, p, group))
    end = st.mono() + STOP_GRACE
    while any(p.poll() is None for _, p, _ in procs) and st.mono() < end:
        st.sleep(0.1)
    for child, p, group in procs:
        if p.poll() is None:
            _signal(p, SIGKILL, group)
    for child, p, group in procs:
        try:
            p.wait(timeout=1)
        except Exception:
            pass
    with st.lock:
        for child in (st.server, st.dash):
            child.state, child.why = "stopped", ""
    write_status(st, force=True)
    say(MSG_STOPPED)
    return 0


def kill_all(st):
    for child, group in ((st.server, True), (st.dash, False)):
        p = child.proc
        if p is not None and p.poll() is None:
            _signal(p, SIGKILL, group)
    sp = st.sweep_proc
    if sp is not None:
        _signal(sp, SIGKILL, True)


# ---------------------------------------------------------------- main
def boot(st):
    """Start sequence (spec 5.2 steps 3-10). False = the container can't run."""
    if not prepare_volume(st):
        return False
    ensure_server_binary(st)
    apply_pinned_version(st)
    ensure_config(st)
    load_secrets(st)
    migrate_key_file(st)
    sync_port_file(st)
    try:
        install_plugin(st)
    except OSError:
        pass
    try:
        write_pteroignore(st)
    except OSError:
        pass
    first_password(st)
    return True


def main():
    os.umask(0o077)
    st = State()
    for w in st.cfg["warnings"]:
        say(w)
    if st.cfg["error"]:
        say(st.cfg["error"])
        return 1

    def on_signal(signum, frame):
        st.signals += 1
        if st.shutting_down:
            kill_all(st)
            os._exit(1)

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    if not boot(st):
        return 1
    if st.signals:
        return shutdown(st)
    start_dashboard(st)
    ready = threading.Event()
    if not has_binary(st):
        with st.lock:
            st.server.state, st.server.why = "stopped", "no_binary"
        ready.set()
    elif not st.auth_key():
        say(MSG_NO_KEY)
        with st.lock:
            st.server.state, st.server.why = "stopped", "no_key"
        ready.set()
    else:
        run_job(st, lambda: start_server(st), lambda res: ready.set())
    threading.Thread(target=forward_stdin, args=(st,), daemon=True).start()
    announced = False
    while not st.signals:
        if not announced and ready.is_set():
            say(READY_LINE)
            if st.cfg["container"] == "pterodactyl" and not st.cfg["dash_off"]:
                say(MSG_DASH_URL % st.cfg["dash_port"])
            announced = True
        reap(st)
        restart_crashed(st)
        serve_control(st)
        if st.dash_restart_at is not None and st.mono() >= st.dash_restart_at:
            st.dash_restart_at = None
            run_job(st, lambda: restart_dashboard(st), exclusive=False)
        if st.mono() >= st.next_watch:
            st.next_watch = st.mono() + WATCH_EVERY
            if st.server.state == "running":
                watch_changes(st)
        write_status(st)
        st.sleep(TICK)
    return shutdown(st)


if __name__ == "__main__":
    sys.exit(main())
