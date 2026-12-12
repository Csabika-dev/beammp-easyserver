"""Records dashboard/ui/demo/fixtures.base.json for the website demo (1.27, spec-127/demo.md). A tool, not a test:
a builder runs it by hand after a GET route changed, then reads the git diff of the file once before committing.

    cd tests
    PYTHONIOENCODING=utf-8 python -W ignore demo_record.py

What it does:
1. Blocks the internet for this process (only 127.0.0.1 and ::1 can be reached), so no answer holds this PC's
   public address and nothing is asked of any outside service.
2. Starts the test dashboard (tests/harness.py, a throw-away folder in the temp folder) and seeds it with made-up
   players (all "Demo_..."), bans, chat, a report, laps, notifications, activity, log lines, credits with the daily
   reward, a daily reward streak and a high-ping kick line. Every name, address and number here is made up.
3. Makes a GET to every route the page calls (read from dashboard/ui/src, as test_demo_fixtures.py does), except
   the ones in RECORD_SKIP, and cleans each answer (clean()): addresses, MAC addresses, paths, the computer name,
   the Windows user name, browser texts, the test password; times become "@-N" (N seconds before the recording)
   and dates "@day-N". This PC's own facts (system, Python version, memory, free disk, cores, drives, virus
   checker, games found) become the made-up computer of fixtures.demo.json (made_up_computer()).
4. Writes fixtures.base.json. Hand-made content lives in fixtures.demo.json, so recording again never loses it.

test_demo_fixtures.py imports this module for the route list, the seeding and the internet block.
"""
import getpass
import ipaddress
import json
import os
import platform
import re
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# The test guard (tests/testguard.py) before the socket functions are kept below: unblock() then puts the guard's
# versions back, never the unguarded ones
import testguard  # noqa: E402,F401

# ----------------------------------------------------------------------------- 1. no internet
_LOCAL = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_sendto = socket.socket.sendto
_real_create = socket.create_connection
_real_gai = socket.getaddrinfo


def _local(addr):
    host = addr[0] if isinstance(addr, tuple) else addr
    return isinstance(host, str) and (host in _LOCAL or host.startswith("127."))


def _refuse(addr):
    raise ConnectionRefusedError("demo_record: no internet while recording (%s)" % (addr[0] if isinstance(addr, tuple) else "?"))


def _connect(self, addr):
    if self.family == getattr(socket, "AF_UNIX", None) or _local(addr):
        return _real_connect(self, addr)
    _refuse(addr)


def _connect_ex(self, addr):
    if self.family == getattr(socket, "AF_UNIX", None) or _local(addr):
        return _real_connect_ex(self, addr)
    return 111


def _sendto(self, data, *args):
    addr = args[-1]
    if _local(addr):
        return _real_sendto(self, data, *args)
    _refuse(addr)


def _create(addr, *a, **kw):
    if _local(addr):
        return _real_create(addr, *a, **kw)
    _refuse(addr)


def _gai(host, *a, **kw):
    if host is None or _local(host if isinstance(host, str) else str(host)):
        return _real_gai(host, *a, **kw)
    raise socket.gaierror("demo_record: no name lookups while recording (%s)" % host)


def block_internet():
    """Only 127.0.0.1 / ::1 can be reached from this process (standard library only). Returns a function that
    lets the internet in again (the test suite shares the process)."""
    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.socket.sendto = _sendto
    socket.create_connection = _create
    socket.getaddrinfo = _gai

    def unblock():
        socket.socket.connect = _real_connect
        socket.socket.connect_ex = _real_connect_ex
        socket.socket.sendto = _real_sendto
        socket.create_connection = _real_create
        socket.getaddrinfo = _real_gai
    return unblock


if __name__ == "__main__":
    block_internet()            # before anything else runs (the test file blocks it in its own setUpClass)

import harness  # noqa: E402  (sets BEAMMP_DIR before dashboard.py is imported)
from harness import D  # noqa: E402

ROOT = harness.ROOT
UI_SRC = os.path.join(ROOT, "dashboard", "ui", "src")
DEMO_DIR = os.path.join(ROOT, "dashboard", "ui", "demo")
BASE_FILE = os.path.join(DEMO_DIR, "fixtures.base.json")
DEMO_FILE = os.path.join(DEMO_DIR, "fixtures.demo.json")

# The guard's status file is outside the test folder (ProgramData): never read the real one
D.GUARD_STATUS_FILE = os.path.join(harness.TMP, "guard-status.txt")

# ----------------------------------------------------------------------------- the routes
# Links that mock.js stops (files or pages of the visitor's own server): they need no fixture
LINK_ROUTES = {"/api/export", "/api/backups/download", "/api/modpack", "/api/health/report", "/api/health/saved",
               "/api/modbrowser/icon"}
# Not recorded (none today: the answers that look at the real machine are recorded with made-up stand-ins, see
# machine_fakes(), and the ones that ask the internet get its "could not check" answer)
RECORD_SKIP = set()
# Calls with a query that the recorder makes as well (the page asks with these)
# (The made-up names are below, in NAMES.)
RECORD_QUERIES = None           # set after NAMES
# Routes that need a query to answer at all: recorded with it, kept under the plain route (any query finds it)
RECORD_EXTRA = ["/api/resources?range=day", "/api/resources?range=week"]
RECORD_AS = {"/api/config/diff": "/api/config/diff?v=1000000001-demo", "/api/styles/preview": "/api/styles/preview?id=drift-night"}


def ui_paths():
    """Every /api/ path in the page's source (the regex of test_sec_auth), without a trailing "/"."""
    found = set()
    for root, _, files in os.walk(UI_SRC):
        for fn in files:
            with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as f:
                found |= set(re.findall(r"""(?<![\w.])["'`](/api/[A-Za-z0-9_/\-]+)""", f.read()))
    return {p.rstrip("/") for p in found}


def ui_get_routes():
    """The GET routes the page calls: paths with a get_ handler, plus /api/session. Sorted."""
    out = {p for p in ui_paths() if (lambda n: n and hasattr(D.Handler, n))(D.api_handler_name("GET", p))}
    out.add("/api/session")
    return sorted(out)


def slow_get():
    """legacy.js SLOW_GET as a Python regex: the routes that may take long (they ask the internet or the router)."""
    with open(os.path.join(UI_SRC, "legacy.js"), encoding="utf-8") as f:
        m = re.search(r"const SLOW_GET = /(.*)/;", f.read())
    return re.compile(m.group(1).replace("\\/", "/"))


# ----------------------------------------------------------------------------- 2. made-up data
NAMES = ["Demo_Lena", "Demo_Kofi", "Demo_Mateo", "Demo_Aiko", "Demo_Ravi", "Demo_Sofia", "Demo_Jonas", "Demo_Priya",
         "Demo_Tomas", "Demo_Nora"]
DAY = 86400
BANNED = ["Demo_Spammer", "Demo_Rammer"]
RECORD_QUERIES = RECORD_EXTRA + ["/api/players/profile?name=" + n for n in NAMES + BANNED]


class Seeded:
    """Keeps what seed() changed, so undo() puts the test dashboard back as it was (the whole test suite shares it)."""

    def __init__(self):
        self.files = {}
        self.before = self.listing()                # files made while seeded (by the GETs too) are removed again
        self.state = json.loads(json.dumps(D.APP.state))

    @staticmethod
    def listing():
        out = set()
        for root, _, files in os.walk(harness.SRV):
            out |= {os.path.join(root, f) for f in files}
        return out

    def write(self, path, text):
        if path not in self.files:
            try:
                with open(path, "rb") as f:
                    self.files[path] = f.read()
            except OSError:
                self.files[path] = None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def undo(self):
        for path, old in self.files.items():
            if old is None:
                try:
                    os.remove(path)
                except OSError:
                    pass
            else:
                with open(path, "wb") as f:
                    f.write(old)
        self.files = {}
        for path in self.listing() - self.before:
            try:
                os.remove(path)
            except OSError:
                pass
        with D.LOCK:
            D.APP.notifier.items[:] = self.notes
            D.APP.state.clear()
            D.APP.state.update(self.state)
        D.APP.save_state()
        D.ServerManager.status = self.status
        app = D.APP
        for k, v in zip(("res_hist", "res"), self.res):
            if v is None:
                app.__dict__.pop(k, None)
            else:
                setattr(app, k, v)
        D.set_server_meta("main", has_authkey=self.authkey, events=self.events)


def machine_fakes():
    """Made-up stand-ins for the parts that look at this PC itself: its network adapters (MAC addresses), its Wi-Fi
    name and country, its home address and the router. Returns a function that puts the real ones back."""
    ad = {"name": "Ethernet", "desc": "Demo network adapter", "mac": FAKE_MAC, "wifi": False, "cable": True, "ip": FAKE_LAN,
          "prefix": 24, "brd": "192.168.1.255", "wol": "on", "os_wake": "enabled"}
    fakes = {
        "win_power_status": lambda: {"ok": True, "adapters": [dict(ad)], "can_sleep": True, "rtc": True, "persist": True,
                                     "sleep_kind": "deep", "deep_available": True, "power": {"laptop": False, "ac": None}},
        "pi_here": lambda: {"wifi": "Demo-WiFi", "country": "GB"},
        "lan_ip": lambda: FAKE_LAN,
        "pi_lan_ip": lambda: FAKE_LAN,
    }
    old = {k: getattr(D, k) for k in fakes}
    for k, v in fakes.items():
        setattr(D, k, v)
    app = D.APP
    had = "upnp_gateway" in vars(app)
    old_gw = vars(app).get("upnp_gateway")
    app.upnp_gateway = lambda fresh=False: None          # "Your router didn't answer"
    with D.LOCK:
        D._POWER.update(t=0, data=None)

    def undo():
        for k, v in old.items():
            setattr(D, k, v)
        if had:
            app.upnp_gateway = old_gw
        else:
            vars(app).pop("upnp_gateway", None)
        with D.LOCK:
            D._POWER.update(t=0, data=None)
    return undo


RUNNING = {"state": "running", "pid": 4242, "uptime": 5400, "restarts": 0}


def seed(t=None):
    """Fills the test dashboard's main server with made-up data: the same data every time (times count from t).
    Returns a Seeded; its undo() puts everything back."""
    t = t or D.now()
    D.use_server("main")
    inst = D.INSTANCES["main"]
    st = inst.STATS_DIR
    s = Seeded()
    with D.LOCK:
        s.notes = list(D.APP.notifier.items)
    s.status, s.authkey = D.ServerManager.status, bool(inst.meta.get("has_authkey"))
    D.ServerManager.status = lambda self: dict(RUNNING)
    D.set_server_meta("main", has_authkey=True)      # only the "has a key" mark: no key is stored anywhere
    s.write(inst.CONFIG, '[General]\nName = "Demo server"\nPort = 30814\nAuthKey = ""\nAllowGuests = true\n'
            'MaxPlayers = 10\nMaxCars = 2\nMap = "/levels/west_coast_usa/info.json"\nPrivate = false\n'
            'Description = "Relaxed driving and races every evening. Made-up server for the EasyServer demo."\n'
            'LogChat = true\nDebug = false\n')
    lines = []
    # 14 days of play: each player some evenings, plus count samples
    midnight = int(time.mktime(time.localtime(t)[:3] + (0, 0, 0, 0, 0, -1)))
    for d in range(14, 0, -1):
        base = midnight - d * DAY
        for i, n in enumerate(NAMES):
            if (d + i) % 3 == 0:
                continue
            a = base + 18 * 3600 + i * 600
            lines.append({"t": a, "ev": "join", "name": n})
            lines.append({"t": a + 3600 + i * 120, "ev": "leave", "name": n})
        for h in range(24):                  # every hour, so the week heat map has no empty hours
            lines.append({"t": base + h * 3600, "ev": "count", "n": max(0, 6 - abs(19 - h) // 2)})
    # today: three players on now
    for i, n in enumerate(NAMES[:3]):
        lines.append({"t": t - 5400 + i * 300, "ev": "join", "name": n})
    lines += [
        {"t": t - 2 * DAY + 100, "ev": "lap", "name": "Demo_Lena", "track": "Harbour loop", "ms": 83412, "car": "Covet", "record": True},
        {"t": t - DAY + 200, "ev": "lap", "name": "Demo_Kofi", "track": "Harbour loop", "ms": 84950, "car": "Pessima"},
        {"t": t - 3 * DAY, "ev": "daily", "name": "Demo_Lena", "n": 50, "streak": 1},
        {"t": t - 2 * DAY, "ev": "daily", "name": "Demo_Lena", "n": 60, "streak": 2},
        {"t": t - DAY, "ev": "daily", "name": "Demo_Lena", "n": 70, "streak": 3},
        {"t": t - 3000, "ev": "daily", "name": "Demo_Lena", "n": 80, "streak": 4},
        {"t": t - 2 * DAY + 4000, "ev": "pingkick", "name": "Demo_Ravi", "ms": 428, "limit": 300},
        {"t": t - 4 * DAY, "ev": "kick", "name": "Demo_Tomas", "by": "owner", "reason": "Please drive on the right side of the road"},
        {"t": t - 6 * DAY, "ev": "afkkick", "name": "Demo_Nora", "mins": 10},
        {"t": t - DAY + 900, "ev": "race", "track": "Harbour loop", "laps": 3, "by": "Demo_Lena", "dnf": ["Demo_Mateo"],
         "results": [{"name": "Demo_Lena", "ms": 252300}, {"name": "Demo_Kofi", "ms": 254870}, {"name": "Demo_Aiko", "ms": 259010}]},
        {"t": t - 2 * DAY + 900, "ev": "race", "track": "Harbour loop", "laps": 2, "by": "Demo_Kofi",
         "results": [{"name": "Demo_Kofi", "ms": 169420}, {"name": "Demo_Lena", "ms": 169980}]},
        {"t": t - DAY + 2400, "ev": "cnr", "winner": "cops", "seconds": 600, "cops": ["Demo_Sofia", "Demo_Jonas"],
         "robbers": ["Demo_Kofi", "Demo_Priya", "Demo_Tomas"], "escaped": ["Demo_Priya"],
         "busts": [{"cop": "Demo_Sofia", "robber": "Demo_Kofi"}, {"cop": "Demo_Jonas", "robber": "Demo_Tomas"}]},
        # the plugin writes the badge's title too (main.lua, event("badge", ...)); the profile shows it
        {"t": t - 2 * DAY + 100, "ev": "badge", "name": "Demo_Lena", "badge": "record", "title": "Record breaker"},
        {"t": t - DAY + 950, "ev": "badge", "name": "Demo_Lena", "badge": "race_win", "title": "Race winner"},
    ]
    lines.sort(key=lambda e: e["t"])
    hist = D._hist_dir(inst)
    old_cfg = '[General]\nName = "My server"\nPort = 30814\nMaxPlayers = 8\nMap = "/levels/gridmap_v2/info.json"\nPrivate = true\n'
    s.write(os.path.join(hist, "1000000001-demo.json"), json.dumps({"t": t - 3 * DAY, "who": "before", "why": "original", "text": old_cfg}))
    s.write(os.path.join(hist, "1000000002-demo.json"), json.dumps({"t": t - 2 * DAY, "who": "owner", "why": "",
                                                                    "text": old_cfg.replace("My server", "Demo server")}))
    s.write(os.path.join(st, "events.log"), "".join(json.dumps(e) + "\n" for e in lines))
    s.write(os.path.join(st, "online.json"), json.dumps({"t": t, "players": NAMES[:3],
                                                         "pings": {"Demo_Lena": 48, "Demo_Kofi": 95, "Demo_Mateo": 212}}))
    chat = [(t - 4000, "Demo_Lena", "Hi all, race at the harbour in 5 minutes?"),
            (t - 3950, "Demo_Kofi", "Count me in"),
            (t - 3900, "Demo_Mateo", "Which car class?"),
            (t - 3880, "Demo_Lena", "Anything under 300 hp"),
            (t - 600, "Demo_Kofi", "gg, that last corner was close")]
    s.write(os.path.join(st, "chat.log"), "".join(json.dumps({"t": a, "name": n, "msg": m}) + "\n" for a, n, m in chat))
    s.write(inst.BANS_FILE, "Demo_Spammer\t0\tSpam in the chat\towner\t%d\nDemo_Rammer\t%d\tCrashing into others on purpose\towner\t%d\n"
            % (t - 5 * DAY, t + 2 * DAY, t - DAY))
    s.write(D._reports_path(inst), json.dumps([
        {"id": "demo0report1", "t": t - 7200, "by": "Demo_Sofia", "target": "Demo_Rammer", "reason": "keeps ramming at the start",
         "chat": [{"t": t - 7260, "name": "Demo_Sofia", "msg": "stop ramming please", "hid": False}], "open": True}]))
    s.write(os.path.join(st, "tracks.tsv"), "t1\tHarbour loop\t/levels/west_coast_usa/info.json\tloop\t0,0,0;120,0,0;120,80,0;0,80,0\n")
    s.write(os.path.join(st, "laptimes.tsv"), "t1\tDemo_Lena\t83412\tCovet\t%d\nt1\tDemo_Kofi\t84950\tPessima\t%d\n"
            "t1\tDemo_Aiko\t86100\tSunburst\t%d\n" % (t - 2 * DAY, t - DAY, t - 3 * DAY))
    s.write(os.path.join(st, "gamestats.tsv"), "Demo_Lena\t9\t5\t3\t1\t0\t4\nDemo_Kofi\t7\t2\t2\t0\t1\t3\nDemo_Aiko\t4\t1\t1\t0\t0\t1\n")
    s.write(os.path.join(st, "money.txt"), "# Managed by the dashboard (Games -> Credits and garage)\non=on\nminute=1\ncap_play=240\n"
            "daily=on\ndaily_amount=50\nstreak_bonus=10\nstreak_days=7\n")
    today = time.strftime("%Y-%m-%d", time.localtime(t))
    s.write(os.path.join(st, "wallet.tsv"), "#v\t1\n#ops\t0\n#day\t%s\n" % today
            + "Demo_Lena\t1240\t900\t260\t80\t0\t0\t0\t%d\t%s\t4\n" % (t - 3000, today)
            + "Demo_Kofi\t610\t540\t70\t0\t0\t0\t0\t%d\n" % (t - DAY)
            + "#end\n")
    s.write(inst.SERVER_LOG, "".join("[%s] %s\n" % (time.strftime("%H:%M:00", time.localtime(a - a % 60)), m) for a, m in [
        (t - 5500, "[INFO] BeamMP Server v3.9.0"),
        (t - 5499, "[INFO] Loaded 4 mods"),
        (t - 5498, "[INFO] Vehicle data network online on port 30814 with a Max of 10 Clients"),
        (t - 5400, "[INFO] Identifying new ClientConnection..."),
        (t - 5399, "[INFO] Client connected: Demo_Lena"),
        (t - 5100, "[INFO] Client connected: Demo_Kofi"),
        (t - 4800, "[INFO] Client connected: Demo_Mateo")]))
    # the live map: three cars of the players online (live.js in the demo moves them round the track)
    s.write(D.laps_file("livemap.json"), json.dumps({"t": t, "cars": [
        {"n": "Demo_Lena", "x": 10.0, "y": 2.0, "v": 74, "car": "Covet", "role": ""},
        {"n": "Demo_Kofi", "x": 118.0, "y": 30.0, "v": 68, "car": "Pessima", "role": ""},
        {"n": "Demo_Mateo", "x": 60.0, "y": 80.0, "v": 55, "car": "Bluebuck", "role": ""}]}))
    # one weekly event
    s.events = inst.meta.get("events")
    D.set_server_meta("main", events=[{"id": "demo1", "name": "Friday race night", "days": [4], "at": "20:00", "minutes": 90,
                                       "map": "hirochi_raceway", "on": True, "game": "race",
                                       "text": "Races on Hirochi Raceway every Friday. Everyone is welcome!"}])
    # three made-up mods: tiny zip files with only an info file each (no real mod is copied)
    import zipfile
    for fn, inner in (("demo_rally_hatch.zip", "vehicles/demo_rally_hatch/info.json"),
                      ("demo_coastal_roads.zip", "levels/demo_coastal_roads/info.json"),
                      ("demo_police_skins.zip", "vehicles/demo_police_skins/info.json")):
        path = os.path.join(inst.CLIENT_DIR, fn)
        if path not in s.files:
            s.files[path] = None
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(inner, json.dumps({"Name": fn[:-4].replace("_", " ").title(), "Author": "Demo"}))
    s.write(os.path.join(inst.DISABLED_DIR, "demo_old_trailer.zip.keep"), "")
    os.remove(os.path.join(inst.DISABLED_DIR, "demo_old_trailer.zip.keep"))
    # a week of CPU, memory and upload samples (every 5 minutes), for the charts
    app = D.APP
    s.res = (app.__dict__.get("res_hist"), app.__dict__.get("res"))
    hist = []
    for i in range(7 * 288, 0, -1):            # i: five-minute steps before now; evenings busy, now 3 players
        a = t - i * 300
        h = (i * 5 / 60.0) % 24                    # hours before now, within a day
        busy = 3 if h < 1.5 else max(0, 5 - int(abs(h - 22) * 1.5)) if 18 <= h <= 26 else 0
        hist.append({"t": a, "cpu": 6 + busy * 5 + (i * 7) % 5, "mem_total": 16 * 1024, "mem_free": 9800 - busy * 350 - (i * 13) % 200,
                     "up_kbps": busy * 240 + (i * 11) % 40, "players": busy, "ping": 42 + busy * 4 + (i % 7) if busy else None})
    app.res_hist = hist
    app.res = hist[-1]
    for kind, title, msg, level in (("server", "Server started", "The game server is running again.", "info"),
                                    ("moderation", "Demo_Ravi left because of high ping",
                                     "Dropped for high ping: Demo_Ravi. They can join again any time.", "info")):
        D.APP.notifier.add(kind, title, msg, level, send=False)
    return s


# ----------------------------------------------------------------------------- 3. cleaning
FAKE_LAN = "192.168.1.20"
FAKE_PUBLIC = "203.0.113.10"
FAKE_MAC = "02:00:00:00:00:01"
FAKE_V6 = "2001:db8::20"
FAKE_HOST = "DEMO-PC"
FAKE_USER = "demo"
FAKE_SERVER_DIR = "C:\\Demo\\BeamMP-Server"
FAKE_DIR = "C:\\Demo\\EasyServer"
_IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
_IPV6 = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![0-9A-Za-z:])")
_MAC = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_UA = re.compile(r"Mozilla/|AppleWebKit|Python-urllib|curl/|Gecko/", re.I)
_DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/][^\"'<>|\n]*")
_SIZE_KEY = re.compile(r"size|bytes|_mb$|_kb$|^mb$|^kb$|free|total|used|mem|disk|speed|mbit|port|pid|count|max|limit", re.I)
DOC_V4 = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]


def _secret_words():
    """This PC's own names and paths (replaced by made-up ones), longest first."""
    words = {}
    for p, fake in ((os.path.join(harness.TMP, "srv"), FAKE_SERVER_DIR), (harness.TMP, FAKE_DIR + "\\data"),
                    (os.path.join(ROOT, "dashboard"), FAKE_DIR), (ROOT, FAKE_DIR), (os.path.dirname(sys.executable), "C:\\Demo\\Python"),
                    (os.path.expanduser("~"), "C:\\Users\\" + FAKE_USER), (os.environ.get("TEMP", ""), "C:\\Demo\\Temp")):
        if p and len(p) > 3:
            words[p] = fake
            words[p.replace("\\", "/")] = fake.replace("\\", "/")
    for n in (socket.gethostname(), platform.node(), os.environ.get("COMPUTERNAME", ""), os.environ.get("HOSTNAME", "")):
        if n and len(n) >= 3 and n.lower() not in ("localhost",):
            words[n] = FAKE_HOST
            words[n.split(".")[0]] = FAKE_HOST
    for n in (getpass.getuser(), os.environ.get("USERNAME", ""), os.environ.get("USER", "")):
        if n and len(n) >= 3:
            words[n] = FAKE_USER
    words[harness.PASSWORD] = ""
    return sorted(words.items(), key=lambda kv: -len(kv[0]))


_WORDS = None


def _v4(m):
    s = m.group(0)
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return s
    if s in ("0.0.0.0", "255.255.255.255", FAKE_LAN) or any(ip in n for n in DOC_V4):
        return s
    if s.startswith("255.") or (s.endswith(".0") or s.endswith(".255")) and ip.is_private:
        return s                                   # a netmask or a network, not an address of a machine
    # (127.0.0.1 too: the test dashboard listens there, the demo shows a home address)
    return FAKE_LAN if ip.is_private or ip.is_link_local or ip.is_loopback else FAKE_PUBLIC


def _v6(m):
    s = m.group(0)
    if s.count(":") < 2:
        return s
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return s
    if s in ("::1", "::") or ip in ipaddress.ip_network("2001:db8::/32"):
        return s
    return "fe80::20" if ip.is_link_local else FAKE_V6


def clean_text(s):
    global _WORDS
    if _WORDS is None:
        _WORDS = _secret_words()
    if _UA.search(s):
        return "Firefox on Windows"
    for w, fake in _WORDS:
        if w and w in s:
            s = s.replace(w, fake)
        elif w and len(w) >= 3 and w.lower() in s.lower():
            s = re.sub(re.escape(w), fake.replace("\\", "\\\\"), s, flags=re.I)
    s = _MAC.sub(FAKE_MAC, s)
    s = _IPV4.sub(_v4, s)
    s = _IPV6.sub(_v6, s)
    # a path that still points into a user folder, the temp folder or a project: a made-up one
    s = _DRIVE_PATH.sub(lambda m: FAKE_DIR + "\\file" if re.search(r"Users|AppData|Projects|es-test-|Temp", m.group(0), re.I) else m.group(0), s)
    s = re.sub(r"/(home|tmp)/[^\s\"']*", "/opt/beammp-server", s)
    return s


# (1.27 security fix demo-2) This PC's own facts: the system, the Python version, memory, free disk space, the number
# of processor cores, its drives, its virus checker and the games and programs it has. The public page holds the
# whole base file, so the recorder writes one made-up computer instead, the same one fixtures.demo.json shows.
# tests/test_demo_fixtures.py (MadeUpComputer) holds the same values as a fixed list.
FAKE_SYSTEM = "Windows 11 (AMD64)"
FAKE_PYTHON = "3.12.7"
FAKE_CPUS = 8
FAKE_RAM_MB = 16384
FAKE_DISK_TEXT = "240.0 GB free."
FAKE_MEMORY_TEXT = "53% free (8.5 GB of 16.0 GB)."
FAKE_DRIVES = [{"path": "E:\\", "usb": True}]
FAKE_SCANNERS = ["built-in checks"]
# The roleplay traffic game's checks that look at this PC (Steam, the game, the launcher, the graphics card, the
# memory, the ports): all "ok", as on the made-up computer
FAKE_RP_CHECKS = {
    "steam": {"ok": True, "text": "BeamNG.drive from Steam: found", "warn": "", "code": "steam.ok", "arg": ""},
    "r1": {"ok": True, "text": "Windows, with the dashboard running as you", "warn": "", "code": "r1.ok", "arg": ""},
    "r2": {"ok": True, "text": "BeamNG.drive found", "warn": "", "code": "r2.ok", "arg": ""},
    "r3": {"ok": True, "text": "BeamMP launcher found", "warn": "", "code": "r3.ok", "arg": ""},
    "r4": {"ok": True, "text": "A graphics card", "warn": "", "code": "r4.ok", "arg": ""},
    "r5": {"ok": True, "text": "Memory: 16 GB", "warn": "16 GB is tight for two games.", "code": "r5.ok", "arg": 16},
    "r7": {"ok": True, "text": "Launcher ports 4450 and 4451 free", "warn": "", "code": "r7.ok", "arg": ""},
}


def machine_text(s):
    """The made-up computer's facts in a text (the feedback report, the health checks)."""
    s = re.sub(r"(?m)^System: .*$", "System: " + FAKE_SYSTEM, s)
    s = re.sub(r"\bPython \d+\.\d+\.\d+", "Python " + FAKE_PYTHON, s)
    s = re.sub(r"\b\d+(?:\.\d+)? (?:[KMGT]?B) free\.", FAKE_DISK_TEXT, s)
    s = re.sub(r"\b\d+% free \([^()]* of [^()]*\)\.", FAKE_MEMORY_TEXT, s)
    s = re.sub(r"\bMemory: \d+ GB\b", "Memory: %d GB" % (FAKE_RAM_MB // 1024), s)
    return s


def made_up_computer(x, key=""):
    """A copy of one (cleaned) answer with the made-up computer's facts instead of this PC's. Running it twice
    changes nothing more."""
    if key == "drives" and isinstance(x, list):
        return [dict(d) for d in FAKE_DRIVES]              # always one made-up USB drive, whatever this PC has
    if key == "checks" and isinstance(x, list) and x and all(isinstance(v, str) for v in x):
        return list(FAKE_SCANNERS)                          # the mod checks: no virus checker of this PC
    if key == "cpus" and isinstance(x, int) and not isinstance(x, bool):
        return FAKE_CPUS
    if key == "system" and isinstance(x, dict) and "ram_mb" in x:
        return dict(x, cpu_cores=FAKE_CPUS, ram_mb=FAKE_RAM_MB)
    if isinstance(x, str):
        return machine_text(x)
    if isinstance(x, list):
        return [made_up_computer(v, key) for v in x]
    if isinstance(x, dict):
        if x.get("id") in FAKE_RP_CHECKS and "code" in x and "ok" in x:
            return dict(x, **FAKE_RP_CHECKS[x["id"]])
        return {k: made_up_computer(v, k if isinstance(k, str) else "") for k, v in x.items()}
    return x


SECRET_KEYS = {"csrf", "token", "secret", "password", "totp_secret", "cookie"}
_TOKEN = re.compile(r"^[A-Za-z0-9_\-+/=]{24,}$")


def clean(x, t0, key=""):
    """A cleaned copy of one answer: nothing from this PC, times relative to t0."""
    if key == "drives" and isinstance(x, list):
        return [dict(d) for d in FAKE_DRIVES]      # this PC's own drives: a made-up USB drive (made_up_computer)
    if key in SECRET_KEYS and isinstance(x, str) and x:
        return "demo"
    if key == "tz" and isinstance(x, str):
        return "UTC+00:00"                         # this PC's time zone
    if isinstance(x, str) and _TOKEN.match(x) and re.search(r"\d", x) and re.search(r"[A-Za-z]", x) and "/" not in x:
        return "demo"                              # anything that looks like a key or a token
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, (int, float)):
        if key in ("free", "total") and x > 10 ** 9:          # this PC's disk: a made-up 1 TB disk with 240 GB free
            return 240 * 1024 ** 3 if key == "free" else 1024 ** 4
        if t0 - 5 * 365 * DAY <= x <= t0 + 2 * 365 * DAY and not _SIZE_KEY.search(key):
            n = int(round(x - t0))
            return "@%+d" % n
        return x
    if isinstance(x, str):
        m = _DATE.match(x)
        if m:
            try:
                d = time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, 0, 0, 0, 0, -1))
                today = time.mktime(time.localtime(t0)[:3] + (12, 0, 0, 0, 0, -1))
                n = int(round((d - today) / DAY))
                if abs(n) <= 3 * 365:
                    return "@day%+d" % n
            except (OverflowError, ValueError):
                pass
        return clean_text(x)
    if isinstance(x, list):
        return [clean(v, t0, key) for v in x]
    if isinstance(x, dict):
        return {clean_text(k) if isinstance(k, str) else k: clean(v, t0, k if isinstance(k, str) else "") for k, v in x.items()}
    return x


# ----------------------------------------------------------------------------- 4. record
def record(out=BASE_FILE, quiet=False):
    c = harness.owner()
    t0 = D.now()
    seeded = seed(t0)
    unfake = machine_fakes()
    routes = [p for p in ui_get_routes() if p not in LINK_ROUTES and p not in RECORD_SKIP]
    calls = [RECORD_AS.get(p, p) for p in routes] + RECORD_QUERIES
    back = {v: k for k, v in RECORD_AS.items()}
    data = {"_note": "Recorded by tests/demo_record.py from the test dashboard with made-up data, then cleaned. Do not edit by "
                     "hand: put made-up content in fixtures.demo.json. Format: dashboard/ui/README.md, The website demo."}
    bad = []
    for p in calls:
        st, body, _ = c.call(p)
        if st != 200 or not isinstance(body, (dict, list)):
            bad.append((p, st, body if isinstance(body, dict) else str(body)[:80]))
            if not isinstance(body, (dict, list)):
                continue
        ans = made_up_computer(clean(body, t0))
        if st != 200 and isinstance(ans, dict):
            ans = dict(ans, _status=st)
        if p == "/api/notifications" and isinstance(ans, dict):
            for i, n in enumerate(ans.get("items") or []):
                n["id"] = "demonote%04d" % i            # (random ids: the same file every time)
        data[back.get(p, p)] = ans
    unfake()
    seeded.undo()
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if not quiet:
        print("wrote %s: %d routes, %d KB" % (os.path.relpath(out, ROOT), len(data) - 1, len(text.encode()) // 1024))
        for p, st, b in bad:
            print("  not 200: %s %s %s" % (p, st, b))
        print("skipped (hand-made in fixtures.demo.json): " + ", ".join(sorted(RECORD_SKIP)))
    return data, bad


if __name__ == "__main__":
    record(sys.argv[1] if len(sys.argv) > 1 else BASE_FILE)     # another file name: to look at it first
    sys.stdout.flush()
    os._exit(0)          # the test dashboard's threads would keep the process up
