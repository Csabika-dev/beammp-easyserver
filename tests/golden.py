"""Golden tests (M1 step R0): record what the product answers TODAY, and fail when a later step answers something else.

A golden case is a small function in a test file (tests/test_golden_<x>.py). The SAME function is used by the test
(golden.run_cases) and by the recording tool (tests/golden_record.py), so there is never a second copy of a case:

    G = golden.Group("ports", min_cases=8, about="ports the dashboard opens, forwards and shows")

    @G.case("P-1")
    def p1(w):                       # w: the golden world (see World below)
        return D.game_ports()

    class GoldenPorts(unittest.TestCase):
        def test_ports(self):
            golden.run_cases(self, G)

Each case runs in its own world(): a fixed set of four servers (main, s2, s3, s4), main's files moved aside, the
clock D.now frozen at T0, every program start, URL and outside question of the product replaced by a recorder or a
fixed answer, and EVERYTHING put back afterwards (also when the case fails). The value a case returns goes through
norm() (temp folders -> tokens, the EasyServer version -> a token, frozen times -> "@+N", random values by key name)
and is then compared with tests/golden/<group>.json. Tests never write golden files: only tests/golden_record.py does
(an audit hook below refuses every other write under tests/golden). The recorder also refuses a value that holds a
fact of this PC (World.leaks: today's date, the real clock, the computer and user name, the Python version).

Only the standard library. Python 3.10 syntax. The guard (tests/testguard.py) is loaded first, through harness.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import calendar
import collections
import contextlib
import copy
import difflib
import email.message
import getpass
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time as _time
import urllib
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import harness
from harness import D

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GOLDEN_DIR = os.path.join(HERE, "golden")       # the repository's golden folder (tests/golden/)
HOST = "win" if os.name == "nt" else "linux"   # the host marks: host="win" or host="linux"
HOSTS = ("win", "linux")
T0 = 1767225600                                  # 1 January 2026, 00:00 UTC: D.now() inside every world
TEN_YEARS = 10 * 366 * 24 * 3600
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)?")   # a group = a golden file name without .json
CASE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}")
DIFF_MAX = 4096

TWO_DAYS = 2 * 24 * 3600
HOST_NAME = "golden-pc"                         # what D.socket.gethostname() answers inside every world

# norm(): keys whose numbers are times, and keys whose text is RANDOM in every run (only by key name, never by "looks
# random"). A stored password or AuthKey is not here: in the world it is a fixed made-up value, and an answer that
# shows it one day must fail.
TIME_KEYS = {"t", "ts", "time", "at", "until", "since", "started", "started_at", "start", "end", "ended", "expires",
             "expiry", "exported_at", "created", "created_at", "updated", "updated_at", "last", "last_seen", "seen",
             "mtime", "modified", "when", "due", "next", "date", "first", "first_seen", "joined", "left", "stamp", "now"}
TIME_SUFFIXES = ("_at", "_t", "_ts", "_time", "_until", "_since", "_seen", "_due", "_next", "_last")
NEVER_TIME = {"port", "pid", "size", "mb", "bytes", "count", "id", "players", "max", "maxplayers"}
SECRET_KEYS = {"csrf", "token", "session", "session_id", "nonce", "cookie"}
SECRET_SUFFIXES = ("_token", "_csrf", "_cookie", "_nonce")
# user names that name no person (GitHub's machines, containers): not looked for in a value, they are normal words
PLAIN_USERS = {"runner", "runneradmin", "root", "user", "admin", "administrator", "ubuntu", "test"}
# secrets that stay in APP.secrets.cache inside a world (the owner login); every other one is removed while it runs
KEEP_SECRETS = ("MODS_PASSWORD", "USERS_KEY")


# ----------------------------------------------------------------------------- groups and cases
class Case:
    def __init__(self, cid, fn, host=None, reason=None, elsewhere=True):
        self.id, self.fn, self.host, self.elsewhere = cid, fn, host, elsewhere
        self.reason = reason or ("runs on the %s host only (its golden value is recorded there)"
                                 % {"win": "Windows", "linux": "Linux"}.get(host, str(host)))


class Group:
    """One golden file: tests/golden/<name>.json. min_cases is the R0 number of cases: the guard test fails when the
    golden file holds fewer (so dropping cases needs a change to the test file, which a reviewer sees).
    Write the name and min_cases as plain literals: test_golden_guard.py and the recorder read them from the text."""

    def __init__(self, name, min_cases, about=""):
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise ValueError("golden: a group name is lower case letters, digits, - and _ (one dot allowed): %r" % (name,))
        if not isinstance(min_cases, int) or isinstance(min_cases, bool) or min_cases < 1:
            raise ValueError("golden: min_cases must be a whole number of at least 1")
        self.name, self.min_cases, self.about = name, min_cases, about
        self.cases = collections.OrderedDict()

    @property
    def file(self):
        return self.name + ".json"

    def case(self, cid, host=None, reason=None, elsewhere=True):
        """Decorator. host="win" or "linux": the case runs (and is compared) on that host only; on the other host it
        is skipped with `reason` and prints one line GOLDEN-PENDING <group> <case> <json> (its would-be value; with
        elsewhere=False it is not even run there and the json says why)."""
        if not isinstance(cid, str) or not CASE_RE.fullmatch(cid):
            raise ValueError("golden: a case id is letters, digits, '.', '-' or '_' (like C-1): %r" % (cid,))
        if host not in (None,) + HOSTS:
            raise ValueError("golden: host must be None, 'win' or 'linux', not %r" % (host,))

        def add(fn):
            if cid in self.cases:
                raise ValueError("golden: case %s is in group %s twice" % (cid, self.name))
            self.cases[cid] = Case(cid, fn, host, reason, elsewhere)
            return fn
        return add

    def other_host_cases(self):
        return [c.id for c in self.cases.values() if c.host and c.host != HOST]


# ----------------------------------------------------------------------------- files
def golden_path(group, golden_dir=None):
    return os.path.join(golden_dir or GOLDEN_DIR, group.file if isinstance(group, Group) else group + ".json")


def canonical(obj):
    """The text the hashes are taken of: line endings, indentation and key order do not count."""
    return json.dumps(obj, sort_keys=True)


def canonical_sha256(path):
    with open(path, encoding="utf-8") as f:
        return hashlib.sha256(canonical(json.load(f)).encode("utf-8")).hexdigest()


def load_golden(path):
    """The parsed golden file, or None when it is missing. CR LF or LF does not matter (json reads both)."""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _safe_part(part, what):
    if not part or part in (".", "..") or "/" in part or "\\" in part or ":" in part:
        raise ValueError("golden: %s must be a plain name inside the inputs folder: %r" % (what, part))


def input_path(folder, name, golden_dir=None):
    """tests/golden/in/<folder>/<name> (name may hold "/" for a sub-folder; never "..")."""
    _safe_part(folder, "the inputs folder")
    parts = name.replace("\\", "/").split("/")
    for p in parts:
        _safe_part(p, "the input name")
    return os.path.join(golden_dir or GOLDEN_DIR, "in", folder, *parts)


def read_input(folder, name, golden_dir=None, binary=False):
    """An input file from tests/golden/in/<folder>/<name>. Text comes back with CR LF turned into LF, so a checkout
    with CR LF line endings gives the same text on every host. binary=True gives the bytes as they are."""
    with open(input_path(folder, name, golden_dir), "rb") as f:
        data = f.read()
    if binary:
        return data
    return data.decode("utf-8").replace("\r\n", "\n")


def write_lf(path, text):
    """Write text with LF line endings on every host (for fixed inputs a case puts into the world)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


# ----------------------------------------------------------------------------- norm()
def _short_long(p):
    out = []
    if os.name != "nt":
        return out
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        for fn in (k32.GetShortPathNameW, k32.GetLongPathNameW):
            buf = ctypes.create_unicode_buffer(1024)
            if fn(p, buf, 1024):
                out.append(buf.value)
    except (AttributeError, OSError, ValueError):
        pass
    return out


def _try_realpath(p):
    try:
        return [os.path.realpath(p)]
    except (OSError, ValueError):
        return []


def _variants(p):
    vs = set()
    for q in [p, os.path.abspath(p), os.path.normpath(p)] + _try_realpath(p) + _short_long(p):
        q = q.rstrip("\\/")
        if not q:
            continue
        vs.add(q)
        if os.name == "nt":
            vs.add(q.replace("\\", "/"))
            vs.add(q.replace("\\", "\\\\"))      # the same path inside JSON text
    return vs


def _too_short(p):
    p = p.rstrip("\\/")
    return len(p) < 4 or os.path.dirname(p) == p or re.fullmatch(r"[A-Za-z]:", p) is not None


def roots(w=None):
    """(path, token) pairs, longest path first. Empty and very short roots are skipped (testguard.ROOT is "" on
    Linux; replacing "" would put a token between every character). ES_DIR and DATA_DIR share one token: on Linux
    they are one folder (dashboard.py 164)."""
    w = w or _ACTIVE.get("world")
    want = [(D.EXE, "<EXE>"), (D.SERVERS_DIR, "<SRV>/servers"), (D.DATA_DIR, "<ES_DIR>"), (D.ES_DIR, "<ES_DIR>"),
            (D.SERVER_DIR, "<SRV>")]
    if w is not None:
        want += [(w.localappdata, "<LOCALAPPDATA>"), (w.dir, "<WORLD>")]
    # only the two program files, not their folder: on Linux that is /usr/bin, and "/usr/bin/systemctl" is the product's
    want += [(sys.executable or "", "<PYTHON>"),
             (os.path.join(os.path.dirname(sys.executable or ""), "pythonw.exe"), "<PYTHONW>")]
    want += [(harness.TMP, "<TMP>"), (getattr(testguard, "ROOT", ""), "<GUARD>"),
             (os.environ.get("LOCALAPPDATA", ""), "<LOCALAPPDATA>"), (tempfile.gettempdir(), "<TEMP>"),
             (REPO, "<REPO>"), (testguard._ORIG.get("tempdir", ""), "<REALTEMP>")]
    real_env = getattr(testguard, "REAL_ENV", {}) or {}
    for var, tok in (("LOCALAPPDATA", "<REAL_LOCALAPPDATA>"), ("APPDATA", "<REAL_APPDATA>"), ("TEMP", "<REALTEMP>"),
                     ("TMP", "<REALTEMP>"), ("USERPROFILE", "<HOME>"), ("HOME", "<HOME>")):
        want.append((real_env.get(var, ""), tok))
    if os.name != "nt":
        want.append((os.environ.get("HOME", ""), "<HOME>"))
    want.append((os.path.expanduser("~"), "<HOME>"))
    pairs, seen = [], set()
    for p, tok in want:
        if not p or not isinstance(p, str) or _too_short(p):
            continue
        for v in _variants(p):
            key = v.lower() if os.name == "nt" else v
            if key in seen or _too_short(v):
                continue
            seen.add(key)
            pairs.append((v, tok))
    pairs.sort(key=lambda x: -len(x[0]))
    return pairs


def _roots_re(pairs):
    if not pairs:
        return None, {}
    flags = re.IGNORECASE if os.name == "nt" else 0
    rx = re.compile(r"(?<![\w.-])(%s)(?![\w-])" % "|".join(re.escape(p) for p, _ in pairs), flags)
    table = {(p.lower() if os.name == "nt" else p): tok for p, tok in pairs}
    return rx, table


def _version_re():
    return re.compile(r"(?<![\d.])%s(?!\d)(?!\.\d)" % re.escape(D.EASY_VERSION))


def _is_time_key(k):
    if not isinstance(k, str):
        return False
    k = k.lower()
    if k in NEVER_TIME:
        return False
    return k in TIME_KEYS or k.endswith(TIME_SUFFIXES)


def _is_secret_key(k, extra=()):
    if not isinstance(k, str):
        return False
    k = k.lower()
    return k in SECRET_KEYS or k in extra or k.endswith(SECRET_SUFFIXES)


def _leak_patterns():
    """(what, pattern) of the facts of this PC a text must not hold. Read at run time, never written anywhere."""
    out = []
    for t in (_time.localtime(), _time.gmtime()):
        for fmt in ("%Y-%m-%d", "%Y%m%d"):
            out.append(("today's date", r"(?<!\d)%s(?!\d)" % _time.strftime(fmt, t)))
        mon, day = _time.strftime("%b", t), t.tm_mday
        out.append(("today's date", r"\b%s +%d \d\d:\d\d:\d\d %d" % (mon, day, t.tm_year)))     # ctime, asctime
        out.append(("today's date", r"(?<!\d)0?%d %s %d" % (day, mon, t.tm_year)))
    out.append(("the Python version", r"(?<![\d.])%d\.%d\.%d(?!\d)" % sys.version_info[:3]))
    names = [("the computer name", n) for n in (socket.gethostname(), os.environ.get("COMPUTERNAME", ""))]
    try:
        names.append(("the user name", getpass.getuser()))
    except (OSError, KeyError, ImportError):
        pass
    for what, n in names:
        if len(n) >= 3 and n.lower() not in PLAIN_USERS and n.lower() != "localhost":
            out.append((what, r"(?i)(?<!\w)%s(?!\w)" % re.escape(n)))
    return [(what, re.compile(rx)) for what, rx in out]


class _Norm:
    def __init__(self, w, time_keys, secret_keys):
        self.rx, self.table = _roots_re(roots(w))
        self.ver = _version_re()
        self.time_keys = {k.lower() for k in time_keys}
        self.secret_keys = {k.lower() for k in secret_keys}
        self.real_now = _time.time()
        self.leaks = [] if w is None else w.leaks
        self.patterns = _leak_patterns()

    def leak(self, what, key):
        msg = "%s%s" % (what, "" if key is None else " (under the key %r)" % (key,))
        if msg not in self.leaks:
            self.leaks.append(msg)

    def look(self, x, key):
        """Note a fact of this PC in a text or number (the recorder refuses it; a test simply compares the value)."""
        if isinstance(x, str):
            for what, rx in self.patterns:
                if rx.search(x):
                    self.leak(what, key)
            for m in re.finditer(r"(?<!\d)\d{10}(?:\d{3})?(?!\d)", x):
                self.look(int(m.group()), key)
        elif abs(x - self.real_now) <= TWO_DAYS or abs(x / 1000.0 - self.real_now) <= TWO_DAYS:
            self.leak("a time of the real clock", key)

    def text(self, s):
        hit = False
        if self.rx is not None:
            def sub(m):
                return self.table[m.group(1).lower() if os.name == "nt" else m.group(1)]
            s2 = self.rx.sub(sub, s)
            hit = s2 != s
            s = s2
        if hit:                                     # after a token, \ becomes / in that string only
            s = s.replace("\\\\", "/").replace("\\", "/")
        return self.ver.sub("<EASY_VERSION>", s)

    def number(self, x):
        """A time from T0. The real clock plays no part, so the same value gives the same text on every day."""
        if abs(x - T0) > TEN_YEARS:
            return x
        n = x - T0
        return ("@%+d" % n) if float(n).is_integer() else ("@%+.3f" % n)

    def value(self, v, key=None):
        if isinstance(v, dict):
            out, was = {}, {}
            for k, x in v.items():
                nk = self.text(k) if isinstance(k, str) else str(k)
                if nk in out:
                    raise ValueError("golden: the keys %r and %r both become %r, one value would be lost. Return them "
                                     "in another shape (a list of pairs)." % (was[nk], k, nk))
                self.look(nk, None)
                out[nk], was[nk] = self.value(x, k), k
            return out
        if isinstance(v, (list, tuple)):
            return [self.value(x, key) for x in v]
        if isinstance(v, (set, frozenset)):
            return sorted((self.value(x, key) for x in v), key=lambda y: json.dumps(y, sort_keys=True))
        if isinstance(v, str):
            if key is not None and _is_secret_key(key, self.secret_keys) and v:
                return "<SECRET len=%d>" % len(v)
            v = self.text(v)
            self.look(v, key)
            return v
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            self.look(v, key)
            if key is not None and (_is_time_key(key) or (isinstance(key, str) and key.lower() in self.time_keys)):
                return self.number(v)
            return v
        if v is None or isinstance(v, bool):
            return v
        raise TypeError("golden: a case returned a %s (%r). Return JSON values only: dict, list, str, int, float, "
                        "bool, None (decode bytes yourself)." % (type(v).__name__, v))


def norm(value, w=None, time_keys=(), secret_keys=()):
    """The value with this PC's folders as tokens (<SRV>, <ES_DIR>, <EXE>, <TMP>, <TEMP>, <GUARD>, <LOCALAPPDATA>,
    <WORLD>, <REPO>, <HOME>, <REALTEMP>...; after a token \\ becomes / in that string), EASY_VERSION as
    <EASY_VERSION>, numbers under time-like keys as "@+N" from T0, texts that are random in every run (by key name) as
    <SECRET len=N>. Tuples become lists, sets sorted lists, dict keys strings."""
    return _Norm(w or _ACTIVE.get("world"), time_keys, secret_keys).value(value)


# ----------------------------------------------------------------------------- the world
class UnknownCommand(OSError):
    """A program or URL the case did not expect. It is an OSError so the product takes its "failed" path; the world
    still fails the case at its end (world.errors), even when the product caught it."""


class FakePopen:
    def __init__(self, w, argv, kw, pid):
        self.w, self.args, self.pid, self.returncode = w, argv, pid, None
        self.stdin = self.stdout = self.stderr = None
        self.kw = kw

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode

    def communicate(self, input=None, timeout=None):
        self.wait()
        return ("", "") if self.kw.get("text") or self.kw.get("universal_newlines") else (b"", b"")

    def kill(self):
        self.w.calls["popen_kill"].append(self.pid)
        self.returncode = -9

    def terminate(self):
        self.w.calls["popen_terminate"].append(self.pid)
        self.returncode = -15

    def send_signal(self, sig):
        self.w.calls["popen_signal"].append([self.pid, int(sig)])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Proxy:
    """A stand-in for a module: the names given are replaced, every other name comes from the real module."""

    def __init__(self, real, **names):
        self.__dict__["_real"] = real
        self.__dict__.update(names)

    def __getattr__(self, name):
        return getattr(self.__dict__["_real"], name)


class FakeResponse(io.BytesIO):
    def __init__(self, url, body=b"", status=200, headers=None):
        super().__init__(body)
        self.url, self.status, self.code = url, status, status
        self.headers = dict(headers or {})
        self.reason = "OK"

    def getcode(self):
        return self.status

    def geturl(self):
        return self.url

    def info(self):
        return self.headers

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


def _url_error(url, status, body, headers):
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(url, status, http.client.responses.get(status, ""), msg, io.BytesIO(body))


class _Clock(_Proxy):
    """The stand-in for D.time: sleep() records, and every date or time text is taken from w.t when the product gives
    no time, always in UTC (this PC and GitHub's machines have different time zones)."""

    def __init__(self, w):
        super().__init__(_time, sleep=w._sleep, timezone=0, altzone=0, daylight=0, tzname=("UTC", "UTC"))
        self.__dict__["_w"] = w

    def time(self):
        return _time.time() + self._w._slept

    def time_ns(self):
        return _time.time_ns() + int(self._w._slept * 1e9)

    def monotonic(self):
        return _time.monotonic() + self._w._slept

    def gmtime(self, secs=None):
        return _time.gmtime(self._w.t if secs is None else secs)

    localtime = gmtime

    def mktime(self, t):
        months = t[0] * 12 + t[1] - 1                       # (month 13 is January of the next year)
        return float(calendar.timegm((months // 12, months % 12 + 1) + tuple(t[2:6])))

    def strftime(self, fmt, t=None):
        fmt = re.sub(r"%(.)", lambda m: {"z": "+0000", "Z": "UTC"}.get(m.group(1), m.group(0)), fmt)
        return _time.strftime(fmt, self.gmtime() if t is None else t)

    def asctime(self, t=None):
        return _time.asctime(self.gmtime() if t is None else t)

    def ctime(self, secs=None):
        return _time.asctime(self.gmtime(secs))


def _simple(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [_simple(x) for x in v]
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    if isinstance(v, dict):
        return {str(k): _simple(x) for k, x in v.items()}
    if isinstance(v, os.PathLike):
        return os.fspath(v)
    return "<%s>" % type(v).__name__


def _argv_list(args):
    if isinstance(args, (str, bytes)):
        return [os.fsdecode(args)]
    return [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else str(a) for a in args]


def _matches(rule, argv):
    if callable(rule):
        return bool(rule(argv))
    rule = [str(x) for x in rule]
    return argv[:len(rule)] == rule


_ACTIVE = {}
_GB = 1024 ** 3
DiskUsage = collections.namedtuple("usage", "total used free")
MAIN_CONFIG = ('[General]\nName = "Golden main"\nPort = 30814\nAuthKey = ""\nAllowGuests = true\nMaxPlayers = 8\n'
               'MaxCars = 1\nMap = "/levels/gridmap_v2/info.json"\nPrivate = true\nDescription = "golden"\n'
               'LogChat = true\nDebug = false\n')
CONFIGS = {
    "main": MAIN_CONFIG,
    "s2": MAIN_CONFIG.replace("Golden main", "Golden two").replace("30814", "31000"),
    "s3": MAIN_CONFIG.replace("Golden main", "Golden three").replace("Port = 30814\n", ""),
    "s4": MAIN_CONFIG.replace("Golden main", "Golden four").replace("30814", "31010"),
}
SERVER_IDS = ("main", "s2", "s3", "s4")
SUBDIRS = ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats")


def _fake_defaults():
    return {
        "container_status": lambda iid: None,
        "system_info": lambda: {"cpu_cores": 4, "ram_mb": 8192},
        "lan_ip": lambda: "192.168.1.50",
        "public_ip": lambda *a, **k: "203.0.113.7",
        "public_addr": lambda host: "198.51.100.20",                # (the real one looks the name up in the DNS)
        "sys_mem": lambda: (8192, 4096),
        "tcp_open": lambda host, port, timeout=3.0: False,
        "listening": lambda port: (False, False),
        "local_ips": lambda: ["127.0.0.1", "192.168.1.50"],         # D.tlsgen.local_ips
        "internet_ok": lambda: True,
        "beammp_backend_ok": lambda: True,
        "server_list_lookup": lambda ip, port: {"listed": False},
    }


class World:
    """What a case gets. Attributes:
    w.t            D.now() answers this (T0 at the start; a case may set it)
    w.calls        dict of lists: "run", "popen", "url", "sleep", "tg_server_stopping", "win_apply_limits_later",
                   "action", "win_start", and one per faked function ("tcp_open", "listening", ...)
    w.errors       unknown programs or URLs, other ways out of this PC, threads that did not end: the case fails at the
                   end when this is not empty
    w.leaks        facts of this PC that norm() saw in the value: the recorder refuses them
    w.dir          the world's own temp folder (token <WORLD>); w.localappdata is LOCALAPPDATA (token <LOCALAPPDATA>)
    w.golden_dir   the golden folder of this run (for w.read_input)
    """

    def __init__(self, golden_dir=None):
        self.golden_dir = golden_dir
        self.t = T0
        self.calls = collections.defaultdict(list)
        self.errors, self.leaks = [], []
        self.old_threads = set(threading.enumerate()) - {threading.current_thread()}
        self.fakes = _fake_defaults()
        self.real = {}                              # name -> the function the fake stands in front of (see _ask)
        self.run_rules, self.popen_rules, self.url_rules = [], [], []
        self.states = {}
        self._slept = 0.0
        self._pid = 5000
        self._lock = threading.Lock()
        self._kept = []
        self.stack = None
        self.dir = self.localappdata = ""

    # ---- what the case may change (every change is undone at the end of the world)
    def inst(self, iid="main"):
        return D.INSTANCES[iid]

    def use(self, iid):
        return D.use_server(iid)

    def patch(self, target, name, value, create=False):
        """mock.patch.object, undone at the end of the world."""
        return self.stack.enter_context(mock.patch.object(target, name, value, create=create))

    def windows(self):
        """Take the Windows branch (D.IS_WIN True, D.CONTAINER "")."""
        self.patch(D, "IS_WIN", True)
        self.patch(D, "CONTAINER", "")

    def linux(self):
        self.patch(D, "IS_WIN", False)
        self.patch(D, "CONTAINER", "")

    def docker(self, kind="docker"):
        self.patch(D, "IS_WIN", False)
        self.patch(D, "CONTAINER", kind)

    def setting(self, key, value):
        D.APP.settings.data[key] = copy.deepcopy(value)

    def secret(self, name, value):
        """Only in memory (APP.secrets.cache); put back at the end."""
        D.APP.secrets.cache[name] = value

    def fake(self, name, fn):
        """Replace one faked outside question: fn is a function, or a value it always answers."""
        if name not in self.fakes:
            raise KeyError("golden: %s is not one of the world's fakes %s" % (name, sorted(self.fakes)))
        self.fakes[name] = fn if callable(fn) else (lambda *a, **k: fn)

    def on_run(self, rule, stdout="", stderr="", returncode=0, raises=None, fn=None):
        """subprocess.run (and check_output, call, check_call) of an argv that starts with `rule` (a list), or for
        which rule(argv) is true. fn(argv, kw) may answer instead (a CompletedProcess or a dict)."""
        self.run_rules.append((rule, dict(stdout=stdout, stderr=stderr, returncode=returncode, raises=raises, fn=fn)))

    def on_popen(self, rule, pid=None, raises=None, fn=None):
        self.popen_rules.append((rule, dict(pid=pid, raises=raises, fn=fn)))

    def on_url(self, prefix, body=b"", status=200, headers=None, raises=None, fn=None):
        """urllib.request.urlopen of a URL that starts with prefix. fn(url, req) may answer (a FakeResponse).
        A status of 400 or more raises urllib.error.HTTPError, as the real urlopen does."""
        self.url_rules.append((prefix, dict(body=body, status=status, headers=headers, raises=raises, fn=fn)))

    def feed(self, server_rows=None, tg_rows=None):
        """Made-up processes for the guard's look-ups on Windows (testguard.fed), until the end of the world."""
        self.stack.enter_context(testguard.fed(server_rows=server_rows, tg_rows=tg_rows))

    def real_status(self):
        """The real ServerManager.status on the class (the harness's fake is put back afterwards)."""
        self.patch(D.ServerManager, "status", D.ServerManager.real_status)

    def real_action(self):
        self.patch(D.ServerManager, "action", D.ServerManager.real_action)

    def real_win_start(self):
        self.patch(D.ServerManager, "_win_start", testguard.real("dashboard.ServerManager._win_start"))

    def real_update(self):
        self.patch(D.ServerManager, "update", testguard.real("dashboard.ServerManager.update"))

    def real_win_server_pids(self):
        self.patch(D, "win_server_pids", testguard.real("dashboard.win_server_pids"))

    def record_actions(self, answer=None):
        """ServerManager.action on the class records [server id, action] in w.calls["action"]."""
        w = self

        def action(srv, what):
            w.calls["action"].append([srv.inst.id, what])
            return dict(answer) if answer else {"ok": True, "msg": "fake"}
        self.patch(D.ServerManager, "action", action)

    def record_win_start(self, answer=None):
        w = self

        def _win_start(srv):
            w.calls["win_start"].append(srv.inst.id)
            return answer
        self.patch(D.ServerManager, "_win_start", _win_start)

    def fake_status(self):
        """ServerManager.status on the class answers w.states[server id] (default: stopped)."""
        w = self

        def status(srv):
            st = {"state": "stopped", "pid": 0, "uptime": 0, "restarts": 0}
            st.update(w.states.get(srv.inst.id, {}))
            return st
        self.patch(D.ServerManager, "status", status)

    def keep(self, path):
        """Put this file or folder back as it is now at the end of the world (for files a case writes outside the
        ones the world already keeps)."""
        self._keep(path)

    def read_input(self, folder, name, binary=False):
        return read_input(folder, name, self.golden_dir, binary)

    def write(self, path, text):
        return write_lf(path, text)

    def rel(self, path, base=None):
        """A relative path with "/" on every host: of `path` seen from the folder `base`, or of a path that is relative
        already (norm() cannot know that "Resources\\Server" is a path: it holds no folder of this PC)."""
        return (path if base is None else os.path.relpath(path, base)).replace(os.sep, "/")

    def norm(self, value, time_keys=(), secret_keys=()):
        return norm(value, self, time_keys, secret_keys)

    def wait(self, cond, timeout=2.0):
        """Wait (real time) until cond() is true, for a recorder that a product thread calls."""
        end = _time.monotonic() + timeout
        while _time.monotonic() < end:
            if cond():
                return True
            _time.sleep(0.01)
        return bool(cond())

    # ---- the recorders. Each one first asks _mine(): a thread that an earlier test file left behind gets the real
    # function, as without a world (the test guard still watches it), and nothing of it is recorded or refused here.
    def _ask(self, name, *a, **k):
        if not self._mine():
            return self.real[name](*a, **k)
        self.calls[name].append(_simple(list(a)))
        return self.fakes[name](*a, **k)

    def _rule(self, rules, argv, what):
        for rule, ans in rules:
            hit = argv.startswith(rule) if what == "url" else _matches(rule, argv)
            if hit:
                return ans
        msg = "golden world: unknown %s %s (add w.on_%s(...) in the case)" % (
            {"run": "command", "popen": "program start", "url": "URL"}[what], argv, what)
        with self._lock:
            self.errors.append(msg)
        raise UnknownCommand(msg)

    def _record(self, kind, argv, kw):
        rec = {"argv": argv}
        rec.update({k: _simple(v) for k, v in kw.items() if k not in ("env", "stdout", "stderr", "stdin")})
        if kw.get("env") is not None:
            rec["env"] = sorted(kw["env"])
        self.calls[kind].append(rec)

    def _run(self, args, **kw):
        if not self._mine():
            return subprocess.run(args, **kw)
        argv = _argv_list(args)
        self._record("run", argv, kw)
        ans = self._rule(self.run_rules, argv, "run")
        if ans["raises"] is not None:
            raise ans["raises"]
        if ans["fn"] is not None:
            r = ans["fn"](argv, kw)
            if isinstance(r, subprocess.CompletedProcess):
                return r
            ans = dict(ans, **(r or {}))
        text = kw.get("text") or kw.get("universal_newlines") or kw.get("encoding")
        out, err = ans["stdout"], ans["stderr"]
        if not text:
            out = out.encode() if isinstance(out, str) else out
            err = err.encode() if isinstance(err, str) else err
        r = subprocess.CompletedProcess(argv, ans["returncode"], out, err)
        if kw.get("check") and r.returncode:
            raise subprocess.CalledProcessError(r.returncode, argv, out, err)
        return r

    def _check_output(self, args, **kw):
        if not self._mine():
            return subprocess.check_output(args, **kw)
        r = self._run(args, **kw)
        if r.returncode:
            raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
        return r.stdout

    def _call(self, args, **kw):
        return self._run(args, **kw).returncode

    def _check_call(self, args, **kw):
        if not self._mine():
            return subprocess.check_call(args, **kw)
        r = self._run(args, **kw)
        if r.returncode:
            raise subprocess.CalledProcessError(r.returncode, r.args)
        return 0

    def _popen(self, args, **kw):
        if not self._mine():
            return subprocess.Popen(args, **kw)
        argv = _argv_list(args)
        self._record("popen", argv, kw)
        ans = self._rule(self.popen_rules, argv, "popen")
        if ans["raises"] is not None:
            raise ans["raises"]
        if ans["fn"] is not None:
            return ans["fn"](argv, kw)
        with self._lock:
            self._pid += 1
            pid = ans["pid"] or self._pid
        return FakePopen(self, argv, kw, pid)

    def _opener(self, *handlers):
        return _Proxy(object(), open=self._urlopen) if self._mine() else urllib.request.build_opener(*handlers)

    def _urlopen(self, req, data=None, timeout=None, **kw):
        if not self._mine():
            return urllib.request.urlopen(req, data, **(kw if timeout is None else dict(kw, timeout=timeout)))
        url = req.full_url if hasattr(req, "full_url") else str(req)
        rec = {"url": url, "timeout": _simple(timeout)}
        if hasattr(req, "header_items"):
            rec["headers"] = {k: v for k, v in sorted(req.header_items())}
            rec["method"] = req.get_method()
        self.calls["url"].append(rec)
        ans = self._rule(self.url_rules, url, "url")
        if ans["raises"] is not None:
            raise ans["raises"]
        if ans["fn"] is not None:
            return ans["fn"](url, req)
        if ans["status"] >= 400:
            raise _url_error(url, ans["status"], ans["body"], ans["headers"])
        return FakeResponse(url, ans["body"], ans["status"], ans["headers"])

    def _mine(self):
        """True in the case's own thread and in threads started while the world runs (HTTP handlers too). False in a
        thread that ran before the world opened: an earlier test file left it behind."""
        return threading.current_thread() not in self.old_threads

    def _sleep(self, s):
        if not self._mine():                        # a thread of an earlier test file: not this case's business
            return _time.sleep(s)
        self.calls["sleep"].append(s)
        try:
            self._slept += max(0.0, float(s))
        except (TypeError, ValueError):
            pass

    # ---- set-up and put-back
    def _keep(self, path):
        if os.path.isdir(path):
            snap = os.path.join(self.dir, "kept", str(len(self._kept)))
            shutil.copytree(path, snap)
            self._kept.append((path, "dir", snap))
        elif os.path.isfile(path):
            with open(path, "rb") as f:
                self._kept.append((path, "file", f.read()))
        else:
            self._kept.append((path, "missing", None))

    def _put_back_kept(self):
        for path, kind, data in reversed(self._kept):
            if kind == "dir":
                shutil.rmtree(path, ignore_errors=True)
                shutil.copytree(data, path)
            elif kind == "file":
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                with open(path, "wb") as f:
                    f.write(data)
            else:
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                elif os.path.exists(path):
                    os.remove(path)


_BYTES = {}      # path -> (size, mtime_ns, bytes): a file is read once, not once per world


def _stat(p):
    st = os.stat(p)
    return st.st_size, st.st_mtime_ns


def _tree(top):
    """(folders, {file: (size, mtime_ns)}) of everything under top; links are named, never followed."""
    dirs, files = set(), {}
    for here, ds, fs in os.walk(top):
        dirs.update(os.path.join(here, d) for d in ds)
        for f in fs:
            p = os.path.join(here, f)
            files[p] = None if os.path.islink(p) else _stat(p)
    return dirs, files


def _snap_tree(top):
    dirs, files = _tree(top)
    data = {}
    for p, st in files.items():
        if st is None:
            continue
        if p not in _BYTES or _BYTES[p][:2] != st:
            with open(p, "rb") as f:
                _BYTES[p] = st + (f.read(),)
        data[p] = _BYTES[p]
    return dirs, files, data


def _restore_tree(top, snap):
    """Remove what is new under top, and write back (byte for byte, with the old time) what changed or is gone."""
    dirs, files, data = snap
    dirs2, files2 = _tree(top)
    for p in files2:
        if p not in files:
            os.remove(p)
    for p in sorted(dirs2 - dirs, key=len, reverse=True):
        if os.path.islink(p):
            os.unlink(p)
        elif os.path.isdir(p):
            shutil.rmtree(p)
    for p in sorted(dirs - dirs2, key=len):
        os.makedirs(p, exist_ok=True)
    for p, (size, mtime, body) in data.items():
        if files2.get(p) != (size, mtime):
            with open(p, "wb") as f:
                f.write(body)
            os.utime(p, ns=(mtime, mtime))


class GoldenWrite(AssertionError):
    """A test tried to write under tests/golden: only tests/golden_record.py may, while it holds its lock."""


_FENCE = {"open": 0}        # more than 0 while the recorder holds the lock of tests/golden
_WRITES = frozenset(("open", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "os.link", "os.symlink",
                     "shutil.rmtree", "shutil.move"))
_STARTS = frozenset(("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile"))
_SENDS = frozenset(("socket.connect", "socket.sendto", "socket.sendmsg"))
_LOOKUPS = frozenset(("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"))
_GOLDEN_KEY = os.path.normcase(os.path.abspath(GOLDEN_DIR))


def _in_golden(p):
    if isinstance(p, int) or not isinstance(p, (str, bytes, os.PathLike)):
        return False
    p = os.path.normcase(os.path.abspath(os.fsdecode(p)))
    return p == _GOLDEN_KEY or p.startswith(_GOLDEN_KEY + os.sep)


def _audit(event, args):
    """Two guards. (1) Always: nothing but the recorder writes under tests/golden. (2) While a world is open: no real
    program start and nothing sent to another computer, whichever module does it (modscan, upnp, http.client, smtplib,
    os.system...). On Linux the test guard lets both through."""
    if event in _WRITES:
        if _FENCE["open"]:
            return
        if event == "open":
            mode, flags = args[1], args[2]
            if not (isinstance(mode, str) and set(mode) & set("wax+")) and not (
                    isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                return
        for a in args[:2] if event in ("os.rename", "os.link", "os.symlink", "shutil.move") else args[:1]:
            if _in_golden(a):
                raise GoldenWrite("golden: %s under tests/golden is refused: tests only read golden files, and only "
                                  "tests/golden_record.py writes them" % event)
        return
    if event not in _STARTS and event not in _SENDS and event not in _LOOKUPS:
        return
    w = _ACTIVE.get("world")
    if w is None or not w._mine():
        return
    if event in _STARTS:
        what = "a real program start (%s)" % event
    else:
        if event in _SENDS:
            if not testguard._inet(args[0]) or not isinstance(args[1], tuple):
                return
            host = args[1][0]
        else:
            host = args[0]
        if host in (None, "", b"") or testguard._is_local(host):
            return
        what = "%s to another computer" % event
    msg = ("golden world: %s went past the world's fakes. Fake the product function that does it (w.patch or w.fake)"
           % what)
    with w._lock:
        w.errors.append(msg)
    raise UnknownCommand(msg)


def _wait_for_threads(w):
    """Threads the case started must end before the world closes: later they would see the real programs and clock."""
    end = _time.monotonic() + 2.0
    for t in threading.enumerate():
        if t is threading.current_thread() or t in w.old_threads:
            continue
        t.join(max(0.0, end - _time.monotonic()))
        if t.is_alive():
            w.errors.append("golden world: the thread %s (%s) the case started still runs 2 s after the case. Replace its "
                            "target, or let it end" % (t.name, getattr(getattr(t, "_target", None), "__name__", "?")))


def _move_aside(src, aside, moved):
    if os.path.lexists(src):
        os.makedirs(os.path.dirname(aside), exist_ok=True)
        os.replace(src, aside)
        moved.append((src, aside))


def _copy(v):
    try:
        return copy.deepcopy(v)
    except Exception:                               # noqa: BLE001 - it holds a lock or an object: the outer one is enough
        return copy.copy(v)


def _asker(w, name, real):
    w.real[name] = real

    def ask(*a, **k):
        return w._ask(name, *a, **k)
    ask.__name__ = name
    return ask


@contextlib.contextmanager
def world(golden_dir=None):
    """The golden world (golden-plan.md 3.4 with the sceptic's fixes). Everything is put back at the end, also when
    the case fails: INSTANCES and their order, the selected server, every attribute of APP, its settings, secrets
    cache and notifications, HEALTH_LAST, D._WIN_PIDS, DAMAGED_JSON, LOG_SEEN, every version_cache, the whole folder
    tree under D.SERVER_DIR (new files go, changed ones come back), D.time, D.now, D.subprocess, D.shutil, D.urllib,
    D.socket, D.tlsgen, the faked functions, os.environ."""
    if _ACTIVE.get("world") is not None:
        raise RuntimeError("golden: world() inside world()")
    harness.start()                                 # one D.APP for the whole run (the harness's own)
    w = World(golden_dir)
    moved = []
    app = D.APP
    old = {"tl": getattr(D._TL, "inst", None), "tl_set": hasattr(D._TL, "inst"),
           "health": copy.deepcopy(D.HEALTH_LAST), "pids": copy.deepcopy(D._WIN_PIDS),
           "versions": [(i._server, i._server.version_cache) for i in list(D.INSTANCES.values())
                        if getattr(i, "_server", None) is not None],
           "app": app, "settings": app.settings.data, "cache": dict(app.secrets.cache), "updates": app.updates,
           "items": app.notifier.items, "fake_secrets": dict(harness.FAKE_SECRETS),
           "servers_dir": os.path.isdir(D.SERVERS_DIR), "app_vars": dict(vars(app)),
           "damaged": list(D.DAMAGED_JSON), "log_seen": dict(D.LOG_SEEN), "tree": _snap_tree(D.SERVER_DIR)}
    with contextlib.ExitStack() as es:
        w.stack = es
        # registered first, so it runs LAST when the stack closes: after every patch below was undone
        es.callback(_put_back, w, old, moved)
        w.dir = tempfile.mkdtemp(prefix="golden-", dir=harness.TMP)
        w.localappdata = os.path.join(w.dir, "localappdata")
        os.makedirs(os.path.join(w.localappdata, "BeamMP-EasyServer"))
        es.enter_context(mock.patch.dict(os.environ, {"LOCALAPPDATA": w.localappdata}))
        # files the product writes in DATA_DIR and next to the program: kept and put back
        for p in (D.SERVERS_FILE, D.SETTINGS_FILE, D.NOTIF_FILE, D.STATE_FILE, os.path.join(D.ES_DIR, "secrets.dat"),
                  D.EXE, D.EXE + ".download"):
            w._keep(p)
        # main's files moved aside (main.lua stays; its bytes are kept)
        main = D.SERVER_DIR
        aside = os.path.join(w.dir, "aside")
        for name in ("ServerConfig.toml", "Server.log"):
            _move_aside(os.path.join(main, name), os.path.join(aside, "main", name), moved)
        for sub in SUBDIRS:
            d = os.path.join(main, *sub.split("/"))
            os.makedirs(d, exist_ok=True)
            for name in sorted(os.listdir(d)):
                if sub.endswith("EasyServerStats") and name == "main.lua":
                    continue
                _move_aside(os.path.join(d, name), os.path.join(aside, "main", sub, name), moved)
        w._keep(os.path.join(main, "Resources", "Server", "EasyServerStats", "main.lua"))
        # s2, s3, s4: real folders under SERVERS_DIR (an old folder of the same name is moved aside)
        for iid in SERVER_IDS[1:]:
            _move_aside(os.path.join(D.SERVERS_DIR, iid), os.path.join(aside, "servers", iid), moved)
        for iid in SERVER_IDS:
            d = main if iid == "main" else os.path.join(D.SERVERS_DIR, iid)
            for sub in SUBDIRS:
                os.makedirs(os.path.join(d, *sub.split("/")), exist_ok=True)
            write_lf(os.path.join(d, "ServerConfig.toml"), CONFIGS[iid])
        insts = collections.OrderedDict((iid, D.Instance(iid, {})) for iid in SERVER_IDS)
        es.enter_context(mock.patch.dict(D.INSTANCES, insts, clear=True))
        os.makedirs(os.path.dirname(D.SERVERS_FILE), exist_ok=True)
        D.write_json(D.SERVERS_FILE, {"servers": [dict(i.meta, id=iid) for iid, i in insts.items()]})
        # APP state: fixed while the world runs, put back afterwards
        app.settings.data = json.loads(json.dumps(D.DEFAULT_SETTINGS))
        app.secrets.cache.clear()
        app.secrets.cache.update({k: v for k, v in old["cache"].items() if k in KEEP_SECRETS})
        for k, v in old["app_vars"].items():        # a case changes copies; the real ones come back at the end
            if type(v) in (dict, list, set):
                setattr(app, k, _copy(v))
        app.updates = {}
        app.notifier.items = []
        app.idle_since, app.last_use = w.t, 0       # (they hold times of the real clock)
        app.fails, app.locked, app.global_fails, app.lan_fails, app.loopback_fails = {}, {}, [], [], []
        del D.DAMAGED_JSON[:]
        D.LOG_SEEN.clear()
        D.HEALTH_LAST.clear()
        D._WIN_PIDS.clear()
        D._WIN_PIDS.update(t=0, data={}, launchers={})
        # the clock, programs, URLs and outside questions
        es.enter_context(mock.patch.object(D, "now", lambda: w.t))
        es.enter_context(mock.patch.object(D, "time", _Clock(w)))
        es.enter_context(mock.patch.object(D, "socket", _Proxy(socket, gethostname=lambda: HOST_NAME,
                                                               getfqdn=lambda name="": name or HOST_NAME)))
        es.enter_context(mock.patch.object(D, "tlsgen", _Proxy(
            D.tlsgen, local_ips=_asker(w, "local_ips", D.tlsgen.local_ips))))
        es.enter_context(mock.patch.object(D, "subprocess", _Proxy(
            subprocess, run=w._run, Popen=w._popen, check_output=w._check_output, call=w._call,
            check_call=w._check_call, CREATE_NEW_CONSOLE=0x00000010, CREATE_NO_WINDOW=0x08000000)))
        fake_req = _Proxy(urllib.request, urlopen=w._urlopen, build_opener=w._opener)
        es.enter_context(mock.patch.object(D, "urllib", _Proxy(urllib, request=fake_req, parse=urllib.parse,
                                                               error=urllib.error)))
        w.fakes["disk_usage"] = lambda p: DiskUsage(500 * _GB, 200 * _GB, 300 * _GB)
        es.enter_context(mock.patch.object(D, "shutil", _Proxy(
            shutil, disk_usage=_asker(w, "disk_usage", shutil.disk_usage))))
        es.enter_context(mock.patch.object(D, "tg_server_stopping",
                                           lambda sid: w.calls["tg_server_stopping"].append(sid)))
        es.enter_context(mock.patch.object(D, "win_apply_limits_later",
                                           lambda inst: w.calls["win_apply_limits_later"].append(inst.id)))
        for name in _fake_defaults():
            if hasattr(D, name):
                es.enter_context(mock.patch.object(D, name, _asker(w, name, getattr(D, name))))
        D.use_server("main")
        _ACTIVE["world"] = w
        try:
            yield w
        finally:
            _wait_for_threads(w)
            _ACTIVE.pop("world", None)
    if w.errors:
        raise AssertionError("golden world: %d unexpected program start(s), URL(s) or other problem(s):\n  %s"
                             % (len(w.errors), "\n  ".join(w.errors)))


def _put_back(w, old, moved):
    """Puts back what the patches do not cover. It runs as the world closes, also after a failed case."""
    errors = []

    def step(fn):
        try:
            fn()
        except Exception as e:                      # noqa: BLE001 - put back as much as possible, then say it
            errors.append("%s: %s" % (type(e).__name__, e))
    app = old["app"]

    def app_back():
        for k in set(vars(app)) - set(old["app_vars"]):
            delattr(app, k)
        for k, v in old["app_vars"].items():
            setattr(app, k, v)
    step(app_back)
    step(lambda: D.DAMAGED_JSON.__setitem__(slice(None), old["damaged"]))
    step(lambda: (D.LOG_SEEN.clear(), D.LOG_SEEN.update(old["log_seen"])))
    step(lambda: setattr(app.settings, "data", old["settings"]))
    step(lambda: (app.secrets.cache.clear(), app.secrets.cache.update(old["cache"])))
    step(lambda: setattr(app, "updates", old["updates"]))
    step(lambda: setattr(app.notifier, "items", old["items"]))
    step(lambda: (harness.FAKE_SECRETS.clear(), harness.FAKE_SECRETS.update(old["fake_secrets"])))
    step(lambda: (D.HEALTH_LAST.clear(), D.HEALTH_LAST.update(old["health"])))
    step(lambda: (D._WIN_PIDS.clear(), D._WIN_PIDS.update(old["pids"])))
    for srv, vc in old["versions"]:
        step(lambda srv=srv, vc=vc: setattr(srv, "version_cache", vc))

    def servers_gone():
        for iid in SERVER_IDS[1:]:
            p = os.path.join(D.SERVERS_DIR, iid)
            if os.path.isdir(p):
                shutil.rmtree(p)
    step(servers_gone)

    def main_clean():
        main = D.SERVER_DIR
        for name in ("ServerConfig.toml", "Server.log"):
            p = os.path.join(main, name)
            if os.path.isfile(p):
                os.remove(p)
        for sub in SUBDIRS:
            d = os.path.join(main, *sub.split("/"))
            if not os.path.isdir(d):
                continue
            for name in os.listdir(d):
                if sub.endswith("EasyServerStats") and name == "main.lua":
                    continue
                p = os.path.join(d, name)
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
    step(main_clean)
    for src, aside in reversed(moved):
        step(lambda src=src, aside=aside: (os.makedirs(os.path.dirname(src), exist_ok=True), os.replace(aside, src)))
    if not old["servers_dir"] and os.path.isdir(D.SERVERS_DIR) and not os.listdir(D.SERVERS_DIR):
        step(lambda: os.rmdir(D.SERVERS_DIR))       # the world made the servers folder: it goes again
    step(w._put_back_kept)
    step(lambda: _restore_tree(D.SERVER_DIR, old["tree"]))
    if old["tl_set"]:
        step(lambda: setattr(D._TL, "inst", old["tl"]))
    elif hasattr(D._TL, "inst"):
        step(lambda: delattr(D._TL, "inst"))
    if w.dir:
        step(lambda: shutil.rmtree(w.dir))
    if errors:
        raise AssertionError("golden world: could not put everything back:\n  " + "\n  ".join(errors))


# ----------------------------------------------------------------------------- running cases
def compute(case, golden_dir=None, refuse_leaks=False):
    """Run one case in a fresh world: its normalised JSON value. Used by run_cases() and by the recorder.
    refuse_leaks: fail when the value holds a fact of this PC. Only where a value is written down (the recorder, the
    GOLDEN-PENDING lines): a test compares with a value that was looked at then, and must not fail on the one day a
    fixed text of the product happens to name today's date."""
    with world(golden_dir) as w:
        value = w.norm(case.fn(w))
    if refuse_leaks and w.leaks:
        raise AssertionError("the value holds a fact of this PC: %s. Fake it at the source, or leave it out"
                             % "; ".join(w.leaks))
    return json.loads(json.dumps(value, sort_keys=True, ensure_ascii=False))


def pretty(v):
    return json.dumps(v, indent=1, sort_keys=True, ensure_ascii=False)


def diff_text(want, got):
    d = "\n".join(difflib.unified_diff(pretty(want).splitlines(), pretty(got).splitlines(), "golden (recorded)",
                                       "now (this run)", lineterm=""))
    return d if len(d) <= DIFF_MAX else d[:DIFF_MAX] + "\n... (cut: the difference is longer than %d characters)" % DIFF_MAX


def pending_line(group, case_id, value):
    return "GOLDEN-PENDING %s %s %s" % (group.name, case_id, json.dumps(value, sort_keys=True, ensure_ascii=True))


def run_cases(test, group, golden_dir=None):
    """Run every case of the group, one subTest per case, and compare with the golden file. golden_dir: a golden
    folder outside the repository (default: tests/golden). It never writes anything."""
    path = golden_path(group, golden_dir)
    doc = load_golden(path)
    recorded = doc.get("cases") if isinstance(doc, dict) else None
    rec_cmd = 'python tests/golden_record.py %s --why "<reason>"' % group.name
    with test.subTest(case="(number of cases)"):
        if len(group.cases) < group.min_cases:
            test.fail("group %s has %d cases in the test, fewer than its min_cases=%d"
                      % (group.name, len(group.cases), group.min_cases))
    for c in group.cases.values():
        with test.subTest(case=c.id):
            if c.host and c.host != HOST:
                if c.elsewhere:
                    try:
                        value = compute(c, golden_dir, refuse_leaks=True)
                        testguard.report("in this case")
                    except Exception as e:          # noqa: BLE001 - only printed, never compared
                        kept = testguard._take()    # its kept refusals belong to this case, not to the next one
                        value = {"_error": " | ".join(["%s: %s" % (type(e).__name__, str(e)[:300])] + kept)}
                else:
                    value = {"_not_run": c.reason}
                print(pending_line(group, c.id, value))
                sys.stdout.flush()
                test.skipTest(c.reason)
            value = compute(c, golden_dir)
            testguard.report("in golden case %s of group %s" % (c.id, group.name))
            if recorded is None:
                test.fail("golden file %s is missing or has no \"cases\". Record it (only the group's own builder or "
                          "the main session): %s" % (path, rec_cmd))
            if c.id not in recorded:
                test.fail("case %s ran but has no golden value in %s. Tests never record: record the group with %s"
                          % (c.id, path, rec_cmd))
            if canonical(value) != canonical(recorded[c.id]):       # (as text: to Python, True == 1 == 1.0)
                test.fail("golden case %s of group %s differs from %s.\nIf this step should change nothing for users: "
                          "undo the step. Never record again to make a test pass.\n%s"
                          % (c.id, group.name, path, diff_text(recorded[c.id], value)))
    with test.subTest(case="(golden file)"):
        if recorded is not None:
            extra = [k for k in sorted(recorded) if k not in group.cases]
            if extra:
                test.fail("case(s) %s are in %s but the test did not run them (a case was removed or renamed). "
                          "A case not run fails." % (", ".join(extra), path))


def find_groups(module):
    """Every Group object in a loaded module (the recorder uses it)."""
    return [v for v in vars(module).values() if isinstance(v, Group)]


sys.addaudithook(_audit)
