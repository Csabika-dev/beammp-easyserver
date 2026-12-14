"""Test harness: runs the real dashboard in-process against a throw-away server folder.

Nothing is installed and nothing needs root. The root helper is replaced by a fake that keeps
"encrypted" keys in memory, and the BeamMP server is never started, so the tests run the same
on a laptop and on GitHub's test machines. Import this module before anything else imports
dashboard.py: it sets BEAMMP_DIR first. Its first line loads the test guard (tests/testguard.py): own user
folders, no program outside the allow-list, no network beyond this PC's loopback, no real process look-ups.
"""
import testguard  # noqa: F401  (must stay the first import: see tests/testguard.py)
import http.cookiejar
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="es-test-")
SRV = os.path.join(TMP, "srv")
for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
    os.makedirs(os.path.join(SRV, sub), exist_ok=True)
with open(os.path.join(SRV, "ServerConfig.toml"), "w") as f:
    f.write('[General]\nName = "Test server"\nPort = 30814\nAuthKey = ""\nAllowGuests = true\n'
            'MaxPlayers = 8\nMaxCars = 1\nMap = "/levels/gridmap_v2/info.json"\nPrivate = true\n'
            'Description = "test"\nLogChat = true\nDebug = false\n')
shutil.copy(os.path.join(ROOT, "dashboard", "EasyServerStats", "main.lua"),
            os.path.join(SRV, "Resources", "Server", "EasyServerStats", "main.lua"))
os.environ["BEAMMP_DIR"] = SRV
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

import dashboard as D  # noqa: E402

FAKE_SECRETS = {}


def stored_key(name):
    """The AuthKey that is really stored under this name. On Linux the dashboard itself only knows "(set)": the
    value goes to the root helper (here: fake_control) and never comes back."""
    return D.APP.secrets.get(name) if D.IS_WIN else FAKE_SECRETS.get(name)


def fake_control(action, timeout=240, **kw):
    """Stands in for linux/control.py (the root helper)."""
    if action == "set-secret":
        FAKE_SECRETS[kw["name"]] = kw["value"]
        return {"ok": True, "msg": "saved"}
    if action == "unset-secret":
        FAKE_SECRETS.pop(kw["name"], None)
        return {"ok": True, "msg": "saved"}
    if action == "create-server":
        d = os.path.join(D.SERVERS_DIR, kw["server"])
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write(kw["config"])
        return {"ok": True, "msg": "created. "}
    if action == "delete-server":
        shutil.rmtree(os.path.join(D.SERVERS_DIR, kw["server"]), ignore_errors=True)
        return {"ok": True, "msg": "deleted"}
    if action == "power-status":
        return {"ok": True, "adapters": [], "can_sleep": False, "rtc": False}
    return {"ok": True, "msg": "fake"}


D.control = fake_control
D.Handler.log_message = lambda self, *a: None           # keep test output readable
D.ServerManager.real_status, D.ServerManager.real_action = D.ServerManager.status, D.ServerManager.action
D.ServerManager.status = lambda self: {"state": "stopped", "pid": 0, "uptime": 0, "restarts": 0}
D.ServerManager.action = lambda self, a: {"ok": True, "msg": "fake"}

_started = {}
PASSWORD = "test-owner-password-1"


def _start_plain():
    """Start the dashboard once (plain HTTP on a free local port). Returns the base URL."""
    if "url" in _started:
        return _started["url"]
    D.load_servers()
    D.APP = D.App()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    httpd = D.Server(("127.0.0.1", port), None)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _started.update(url="http://127.0.0.1:%d" % port, httpd=httpd)
    return _started["url"]


def start(container=False):
    """container=True: a second listener with HTTPS (a test certificate) for the Docker version's tests. It shares
    D.APP with the plain one; the tests themselves switch D.CONTAINER on and off. Returns its base URL."""
    if not container:
        return _start_plain()
    if "tls_url" in _started:
        return _started["tls_url"]
    _start_plain()
    import ssl
    tls_dir = os.path.join(TMP, "tls-container")
    D.tlsgen.generate(tls_dir)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.join(tls_dir, "cert.pem"), os.path.join(tls_dir, "key.pem"))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    httpd = D.Server(("127.0.0.1", port), ctx)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    _started.update(tls_url="https://127.0.0.1:%d" % port, tls_httpd=httpd)
    return _started["tls_url"]


def tls_client(base):
    """A Client for start(container=True): accepts the self-signed test certificate."""
    import ssl
    c = Client(base)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    c.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(c.jar), urllib.request.HTTPSHandler(context=ctx))
    return c


class Client:
    """A browser-like client: keeps the session cookie and sends the CSRF token and Origin."""

    def __init__(self, base, origin=True):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""
        self.origin = origin

    def call(self, path, body=None, method=None, headers=None, raw=None):
        h = {}
        if self.origin:
            h["Origin"] = self.base
        if self.csrf:
            h["X-ES-CSRF"] = self.csrf
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, headers=h,
                                     method=method or ("POST" if data is not None else "GET"))
        try:
            with self.op.open(req, timeout=30) as r:
                return r.status, _parse(r.read()), r.headers
        except urllib.error.HTTPError as e:
            return e.code, _parse(e.read()), e.headers

    def refresh(self):
        self.csrf = self.call("/api/session")[1].get("csrf", "")

    def login(self, password=PASSWORD, user=None, remember=False):
        self.refresh()
        body = {"password": password}
        if user:
            body["user"] = user
        if remember:
            body["remember"] = True
        st = self.call("/api/login", body)[0]
        self.refresh()
        return st


def _parse(b):
    try:
        return json.loads(b or b"{}")
    except ValueError:
        return b


def owner():
    """A logged-in owner session (sets the first password if needed)."""
    base = start()
    c = Client(base)
    c.refresh()
    if not D.APP.secrets.has("MODS_PASSWORD"):
        st = c.call("/api/setup", {"password": PASSWORD})[0]
        assert st == 200, st
    assert c.login() == 200
    return c


def routes():
    """Every API route the dashboard answers: (method, path) from the handler names."""
    out = []
    for name in dir(D.Handler):
        for m in ("get", "post", "put", "delete"):
            if name.startswith(m + "_"):
                out.append((m.upper(), "/api/" + name[len(m) + 1:].replace("_", "/")))
    return out


def pool_code(code, sid="main"):
    """Puts a /link code in that server's pool, as the dashboard does (1.23: only pool codes are taken)."""
    assert D.DLINK_CODE.fullmatch(code), "%s is no code the dashboard makes (no I, O, 0 or 1)" % code
    with D.LINKPOOL_LOCK:
        st = D.linkpool_state()
        st.setdefault(sid, {})[code] = 0
        D.write_json(D.LINKPOOL_FILE, st)


# ----------------------------------------------------------------------------- extra servers for tests (M1 R11)
def _server_folder(iid):
    """The folder of an extra test server, or ValueError. It must be a plain child of this harness's own temp
    SERVERS_DIR (never "main", never a link that leads elsewhere); nothing outside the temp folder is ever named."""
    if not isinstance(iid, str) or not D.ID_RE.fullmatch(iid) or iid == "main":
        raise ValueError("not an id of an extra test server: %r" % (iid,))

    def key(p):
        return os.path.normcase(os.path.realpath(p))

    base, tmp = key(D.SERVERS_DIR), key(TMP)
    if base == tmp or os.path.commonpath([base, tmp]) != tmp:
        raise ValueError("SERVERS_DIR is not inside the harness's temp folder")
    path = os.path.join(D.SERVERS_DIR, iid)
    if key(path) != os.path.join(base, iid):
        raise ValueError("the folder of %s does not lead to a plain child of SERVERS_DIR" % iid)
    return path


def make_server(iid, game="beammp", **opts):
    """An extra test server: the same folders and ServerConfig.toml as fake_control("create-server") makes, a
    profile in servers.json (no "game" key), then D.load_servers(). Returns D.INSTANCES[iid].
    opts: port (default: the first free one from 31000), name, config (the whole settings text), meta (dict)."""
    if game != "beammp":
        raise ValueError("only the game beammp is known to the harness: %r" % (game,))
    bad = sorted(set(opts) - {"port", "name", "config", "meta"})
    if bad:
        raise TypeError("make_server: unknown option %s" % bad[0])
    path = _server_folder(iid)
    with D.LOCK:
        if iid in D.INSTANCES or os.path.lexists(path):
            raise ValueError("test server %s exists already" % iid)
        port = opts.get("port")
        if port is None:
            used = {i.port() for i in D.INSTANCES.values()}
            port = 31000
            while port in used:
                port += 1
        if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
            raise ValueError("port must be a number from 1024 to 65535: %r" % (port,))
        name = str(opts.get("name") or "Test server %s" % iid)
        if any(c in name for c in '"\\\r\n'):
            raise ValueError("name has a quote, a backslash or a line break")
        meta = dict(opts.get("meta") or {})
        if "game" in meta or "id" in meta:
            raise ValueError("meta must not hold a game or an id")
        text = opts.get("config")
        if text is None:
            text = ('[General]\nName = "%s"\nPort = %d\nAuthKey = ""\nAllowGuests = true\nMaxPlayers = 8\nMaxCars = 1\n'
                    'Map = "/levels/gridmap_v2/info.json"\nPrivate = true\nDescription = "test"\nLogChat = true\n'
                    'Debug = false\n' % (name, port))
        profile = dict({"name": name, "autostart": True}, **meta)
        try:
            fake_control("create-server", server=iid, config=text)
            # what is in memory goes into the file too, so load_servers() keeps every server that is there now
            metas = [dict(i.meta, id=k) for k, i in D.INSTANCES.items()]       # main too: load_servers() reads its meta
            os.makedirs(os.path.dirname(D.SERVERS_FILE), exist_ok=True)
            D.write_json(D.SERVERS_FILE, {"servers": metas + [dict(profile, id=iid)]})
            D.load_servers()
            if iid not in D.INSTANCES:
                raise RuntimeError("the dashboard did not take test server %s" % iid)
        except BaseException:
            remove_server(iid)
            raise
        return D.INSTANCES[iid]


def remove_server(iid):
    """Undoes make_server: the instance, its folder, its line in servers.json. Safe to call twice or for an id that
    was never made. Refuses "main", a bad id and any folder that is not a plain child of the temp SERVERS_DIR.
    Returns True when the dashboard knew the server."""
    path = _server_folder(iid)                      # raises before anything is touched
    with D.LOCK:
        inst = D.INSTANCES.pop(iid, None)
        if inst is not None and getattr(D._TL, "inst", None) is inst:
            D.use_server("main")                    # this thread must not keep the removed server as its own
        if inst is not None:
            D.save_servers()
        data = D.read_json(D.SERVERS_FILE, {})
        listed = data.get("servers") if isinstance(data, dict) else None
        if isinstance(listed, list) and any(isinstance(m, dict) and m.get("id") == iid for m in listed):
            data["servers"] = [m for m in listed if not (isinstance(m, dict) and m.get("id") == iid)]
            D.write_json(D.SERVERS_FILE, data)
    if os.path.lexists(path):
        if os.path.islink(path):
            os.unlink(path)
        else:
            shutil.rmtree(path)                     # a file that is still open fails here, in the test that left it open
    return inst is not None
