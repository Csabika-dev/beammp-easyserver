"""Golden tests for the dashboard's main API routes and for the config functions (M1 step R0).

Two groups, two golden files:

- "routes.win": what the owner's browser gets from the 16 GET routes of the main pages and from the POST routes that
  save, start, kick and ban, with everything such a POST leaves behind (files, program starts, notifications, the
  activity log). Only this host's own branch, through the real HTTP server (harness.owner()). Recorded on Windows; on
  Linux the cases run and print their would-be values (GOLDEN-PENDING) until a file for Linux is recorded.
- "config": the functions that check and write ServerConfig.toml (F-1 to F-7), both branches on every host.

They record what the product answers TODAY (1.27.0). The coming rebuild must give the same answers.

The scene of the route cases: main runs (a rich config, players online, mods, bans), s2 is getting ready (its start
script checks the mods), s3 is off and has no Port line, s4 runs with limits. The real ServerManager.status and
.action answer; only the list of processes and the programs they start are made up. A text input may hold {T-60}: it
becomes the time one minute before the world's "now".

Left out on purpose (golden-plan.md 2.5): the answer of POST /api/servers/create, every "deep" check (it asks the
router and BeamMP's server list) and the routes of pages that only a BeamMP server has.
"""
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import json  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402

import golden  # noqa: E402
import harness  # noqa: E402
from harness import D  # noqa: E402

R = golden.Group("routes.win", min_cases=32, about="answers of the main API routes, and what a POST leaves behind")
F = golden.Group("config", min_cases=8, about="checking and writing ServerConfig.toml, both branches")

LATER = "routes.linux.json not recorded yet"
KEY = "example1-made-upkey-000000000001"           # a made-up key, the same as in the inputs
DAY = 86400


# ----------------------------------------------------------------------------- helpers
def _in(w, name):
    """An input text, with {T-60} turned into the time 60 s before the world's now."""
    return re.sub(r"\{T([+-]\d+)\}", lambda m: str(w.t + int(m.group(1))), w.read_input("routes", name))


def _zip(path, files, when):
    """A zip with the same bytes on every host: nothing packed, fixed dates."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name, text in files:
            z.writestr(zipfile.ZipInfo(name, (2025, 12, 1, 12, 0, 0)), text)
    os.utime(path, (when, when))


def _systemctl(argv, kw):
    """Linux: what "systemctl show" says about the four made-up servers (the same scene as procs.txt)."""
    unit = next((a for a in argv[2:] if a != "-p" and not a.startswith("-") and "=" not in a and "," not in a), "")
    state, sub, pid, cpu, mem = {"s2": ("activating", "start-pre", 0, "", ""), "s3": ("inactive", "dead", 0, "", ""),
                                 "s4": ("active", "running", 4404, "500000000", "104857600")}.get(
        next((i for i in ("s2", "s3", "s4") if i in unit), "main"),
        ("active", "running", 4242, "12300000000", "734003200"))
    return {"stdout": "LoadState=loaded\nActiveState=%s\nSubState=%s\nNRestarts=0\nMainPID=%d\n"
                      "ActiveEnterTimestampMonotonic=0\nCPUUsageNSec=%s\nMemoryCurrent=%s\n" % (state, sub, pid, cpu, mem)}


def _scene(w):
    """The made-up computer of the route cases (see the top of the file). Returns the owner's logged-in client."""
    # what an earlier test file may have left in the data folder (the world puts the whole server folder back)
    keep = {os.path.basename(p) for p in (D.SERVERS_FILE, D.SETTINGS_FILE, D.NOTIF_FILE, D.STATE_FILE)} | {"secrets.dat"}
    for here, _dirs, names in os.walk(D.DATA_DIR):
        for n in names:
            if here != D.DATA_DIR or (n.endswith((".json", ".jsonl", ".1")) and n not in keep):
                os.remove(os.path.join(here, n))
    app = D.APP
    w.patch(D, "_HOST", {"t": -1e9, "v": {}})        # the remembered host.json of an earlier test (Mac)
    app.state = {"first_version": "1.26.0", "reach_ok": {"main": w.t - 4000}, "easy_auto": {}}
    app.upnp_state = {"external_ip": "203.0.113.7", "ok": True}
    app.alerts = D.SecurityAlerts(app.settings, app.notifier)
    app.mod_updates = {"main": {"demo_rally_hatch.zip": {"update": True}, "demo_coastal_roads.zip": {"update": False}}}
    app.updates = {"checked_at": w.t - 1800, "latest": "3.9.2", "installed": "3.9.1", "easy_latest": "99.1.0",
                   "easy_early": {"version": "99.2.0"},
                   "easy_release": {"tag": "v99.1.0", "published": w.t - 3600}, "easy_required": None}
    w.patch(D, "MODWARN_POS", {})
    # main: a rich config, a log, players, lists
    main, s3, s4 = w.inst("main"), w.inst("s3"), w.inst("s4")
    w.write(main.CONFIG, _in(w, "main.toml"))
    w.write(main.SERVER_LOG, _in(w, "Server.log"))
    for name, path in (("events.log", None), ("online.json", None), ("bans.txt", main.BANS_FILE),
                       ("allowlist.txt", main.ALLOW_FILE), ("moderation.txt", main.MOD_FILE),
                       ("extras.txt", main.EXTRAS_FILE), ("records.tsv", main.RECORDS_FILE)):
        w.write(path or os.path.join(main.STATS_DIR, name), _in(w, name))
    w.write(main.VERIFIED_FILE, "Demo_Lena\n\nDemo_Kofi\n")
    info = json.dumps({"Name": "Made up", "Author": "Demo"})
    _zip(os.path.join(main.CLIENT_DIR, "demo_rally_hatch.zip"), [("vehicles/demo_rally_hatch/info.json", info)], w.t - 9 * DAY)
    _zip(os.path.join(main.CLIENT_DIR, "demo_coastal_roads.zip"),
         [("levels/demo_coastal_roads/info.json", info), ("levels/demo_coastal_roads/big.bin", "0" * 3000000)], w.t - 9 * DAY)
    _zip(os.path.join(main.DISABLED_DIR, "Demo Old Trailer.zip"), [("vehicles/demo_trailer/info.json", info)], w.t - 9 * DAY)
    w.write(os.path.join(main.CLIENT_DIR, "readme.txt"), "not a mod\n")
    _zip(os.path.join(main.QUAR_DIR, "demo_bad.zip"), [("a.txt", "x")], w.t - DAY)
    w.write(os.path.join(main.QUAR_DIR, "demo_bad.zip.why.txt"), "A program file is inside: run.exe\n")
    main.meta.update(reviewed=True, has_authkey=True, autostart=True, invited=True, setup_skipped=["alerts"],
                     restart={"on": True, "every": 12, "at": "04:30"},
                     reserved={"on": True, "places": 2, "friends": ["Demo_Kofi", "bad\tname", 7], "admins": True},
                     ping={"on": True, "limit": 250})
    w.inst("s2").meta.update(has_authkey=True, autostart=False, name="Second one")
    # s4: a damaged mod, limits; its config and its key are missing things
    w.write(os.path.join(s4.CLIENT_DIR, "demo_damaged.zip"), "this is no zip file\n")
    os.utime(os.path.join(s4.CLIENT_DIR, "demo_damaged.zip"), (w.t - DAY, w.t - DAY))
    w.write(s4.CONFIG, golden.CONFIGS["s4"].replace("Private = true", "Private = false").replace("gridmap_v2", "no_such_map"))
    s4.meta.update(limits={"cpu_cores": 1.5, "ram_mb": 2048, "upload_kbps": 4000}, setup_hidden=True, reserved="damaged",
                   ping={"on": "yes"})
    w.setting("upload_mbit", 20)
    w.setting("backup_on", True)
    w.setting("invite_note", "Voice chat: ask an admin")
    w.setting("totally_unknown", 1)
    # the programs: the server file answers --version, the process list is made up, a killed one is gone
    w.write(D.EXE, "MZ a made-up program file\n")
    os.utime(D.EXE, (w.t - 5 * DAY, w.t - 5 * DAY))
    os.utime(main.SERVER_LOG, (w.t - 60, w.t - 60))
    rows = _in(w, "procs.txt").replace("{EXE}", D.EXE).replace("{ES_DIR}", D.ES_DIR).splitlines()
    gone = set()

    def kill(argv, kw):
        gone.add(argv[argv.index("/PID") + 1])
        return {}
    w.feed(server_rows=lambda: "\n".join(r for r in rows if r.split("|")[0] not in gone))
    w.write(os.path.join(w.localappdata, "BeamMP-EasyServer", "starting.s2"), "4310\n")
    w.write(os.path.join(w.localappdata, "BeamMP-EasyServer", "starting.s3"), "777\n")      # left over: no such process
    w.on_run(["taskkill"], fn=kill)
    w.on_run([D.EXE, "--version"], stdout="BeamMP-Server v3.9.1\n")
    w.on_run(["systemctl", "show"], fn=_systemctl)
    w.on_popen(["powershell.exe"], pid=6001)
    w.real_status()
    w.real_action()
    w.real_win_start()
    main.server.started_at, s4.server.started_at = w.t - 5400, w.t - 90
    w.fake("listening", lambda port: (port in (30814, 31010), port == 30814))
    w.fake("tcp_open", lambda host, port, timeout=3.0: host == "192.168.1.50")

    def control(action, timeout=240, **kw):         # the Linux root helper: what it was asked, never a key
        w.calls["control"].append(dict({k: v for k, v in kw.items() if k != "value"}, action=action))
        return harness.fake_control(action, timeout, **kw)
    w.patch(D, "control", control)
    # a fresh owner password in every case: the same start whatever ran before, and a quick hash (the real number of
    # rounds only costs time: three hashes per case)
    app.secrets.cache.pop("MODS_PASSWORD", None)
    w.patch(D, "OWNER_PW_ROUNDS", 1000)
    return harness.owner()


def _get(c, path, server=None):
    st, body, _h = c.call(path, headers={"X-ES-Server": server} if server else None)
    return {"http": st, "answer": body}


def _files():
    """{path: hash} of every file in the server folder (the dashboard's own data folder is in it)."""
    out = {}
    for here, _dirs, names in os.walk(D.SERVER_DIR):
        for n in names:
            with open(os.path.join(here, n), "rb") as f:
                out[os.path.join(here, n)] = hashlib.sha256(f.read()).hexdigest()
    return out


def _steady(text):
    """The random six characters of a config history file name are hidden."""
    return re.sub(r"-[0-9a-f]{6}\.json$", "-<HEX6>.json", text)


def _text(path):
    """A file's exact text (line endings as they are), or None when it is missing."""
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8")
    except FileNotFoundError:
        return None


class _Posts:
    """Sends POSTs and returns the answer with all that the request left behind: files written (path, and the text of
    the small plain ones), programs started, sleeps, notifications, activity log lines."""

    def __init__(self, w):
        self.w, self.c = w, _scene(w)

    def __call__(self, path, body, server=None, show=()):
        w = self.w
        before = _files()
        marks = {k: len(w.calls[k]) for k in ("run", "popen", "control", "sleep", "tg_server_stopping")}
        notes, log = len(D.APP.notifier.items), len((_text(D.ACTIVITY_FILE) or "").splitlines())
        st, ans, _h = self.c.call(path, body, headers={"X-ES-Server": server} if server else None)
        after = _files()
        out = {"http": st, "answer": ans,
               "files": sorted(_steady(p) for p in after if before.get(p) != after[p])
               + sorted("GONE " + _steady(p) for p in before if p not in after),
               "did": {k: self._clean(w.calls[k][n:]) for k, n in marks.items() if w.calls[k][n:]},
               "notifications": [{k: v for k, v in x.items() if k != "id"}
                                 for x in D.APP.notifier.items[:len(D.APP.notifier.items) - notes]],
               "activity": [json.loads(x) for x in (_text(D.ACTIVITY_FILE) or "").splitlines()[log:]]}
        for label, p in show:
            out[label] = _text(p)
        return out

    @staticmethod
    def _clean(calls):
        return [{k: v for k, v in x.items() if k != "env"} if isinstance(x, dict) else x for x in calls]


# ----------------------------------------------------------------------------- GET routes
def _win(cid):
    return R.case(cid, host="win", reason=LATER)


def _same(body, first, *keys):
    """The long tables that are the same for every server are kept once (in main's answer)."""
    for k in keys:
        if body["answer"].get(k) == first["answer"].get(k):
            body["answer"][k] = "<as main>"
    return body


@_win("GET-session")
def get_session(w):
    """Logged in, with a new version that installs by itself, and as a stranger."""
    c = _scene(w)
    out = {"owner": _get(c, "/api/session")}
    w.setting("easy_auto_update", True)
    D.APP.updates["easy_required"] = {"version": "99.0.0", "text": "made up"}
    D.APP.state.pop("first_version")
    out["owner, old install, required update"] = _get(c, "/api/session")
    out["stranger"] = _get(harness.Client(c.base), "/api/session")
    return out


@_win("GET-servers")
def get_servers(w):
    c = _scene(w)
    return _get(c, "/api/servers")


@_win("GET-overview")
def get_overview(w):
    c = _scene(w)
    main = _get(c, "/api/overview")
    out = {"main": main}
    for iid in ("s2", "s3", "s4"):
        b = _same(_get(c, "/api/overview", iid), main, "map_titles")
        if b["answer"]["maps"]["builtin"] == main["answer"]["maps"]["builtin"]:
            b["answer"]["maps"]["builtin"] = "<as main>"
        out[iid] = b
    return out


@_win("GET-config")
def get_config(w):
    """main whole; the other servers: each field's value, the text and the problems."""
    c = _scene(w)
    w.write(w.inst("s2").CONFIG, _in(w, "problems.toml"))
    out = {"main": _get(c, "/api/config")}
    for iid in ("s2", "s3", "s4"):
        b = _get(c, "/api/config", iid)
        a = b["answer"]
        out[iid] = {"http": b["http"], "values": ["%s.%s = %r" % (f["section"], f["key"], f["value"]) for f in a["fields"]],
                    "raw": a["raw"], "issues": a["issues"], "has_authkey": a["has_authkey"], "mod maps": a["maps"]["mods"]}
    return out


@_win("GET-players")
def get_players(w):
    c = _scene(w)
    return {"main": _get(c, "/api/players"), "s3, nobody yet": _get(c, "/api/players", "s3")}


@_win("GET-logs")
def get_logs(w):
    c = _scene(w)
    return {"main": _get(c, "/api/logs?lines=300"), "s3, no log": _get(c, "/api/logs?lines=300", "s3")}


@_win("GET-logs-explain")
def get_logs_explain(w):
    c = _scene(w)
    return {"main": _get(c, "/api/logs/explain"), "s3, no log": _get(c, "/api/logs/explain", "s3")}


@_win("GET-updates")
def get_updates(w):
    """With the last check known, and before any check (the version then comes from the program itself)."""
    c = _scene(w)
    out = {"checked": _get(c, "/api/updates")}
    D.APP.updates = {}
    w.setting("rolling", True)
    out["never checked, rolling"] = _get(c, "/api/updates")
    out["asked the program"] = [r["argv"] for r in w.calls["run"] if "--version" in r["argv"]]
    return out


@_win("GET-health")
def get_health(w):
    """The quick check of every server (never "deep": that one asks the router and BeamMP)."""
    c = _scene(w)
    return {iid: _get(c, "/api/health", iid) for iid in golden.SERVER_IDS}


@_win("GET-network")
def get_network(w):
    c = _scene(w)
    return {iid: _get(c, "/api/network", iid) for iid in golden.SERVER_IDS}


@_win("GET-bans")
def get_bans(w):
    c = _scene(w)
    return {"main": _get(c, "/api/bans"), "s4": _get(c, "/api/bans", "s4")}


@_win("GET-allowlist")
def get_allowlist(w):
    c = _scene(w)
    return {"main": _get(c, "/api/allowlist"), "s3": _get(c, "/api/allowlist", "s3")}


@_win("GET-moderation")
def get_moderation(w):
    c = _scene(w)
    return {"main": _get(c, "/api/moderation"), "s3": _get(c, "/api/moderation", "s3")}


@_win("GET-review")
def get_review(w):
    c = _scene(w)
    return {"main": _get(c, "/api/review"), "s3": _get(c, "/api/review", "s3")}


@_win("GET-invite")
def get_invite(w):
    c = _scene(w)
    return {iid: _get(c, "/api/invite", iid) for iid in golden.SERVER_IDS}


@_win("GET-checklist")
def get_checklist(w):
    c = _scene(w)
    return {iid: _get(c, "/api/checklist", iid) for iid in golden.SERVER_IDS}


# ----------------------------------------------------------------------------- POST routes
@_win("POST-config-validate")
def post_config_validate(w):
    post = _Posts(w)
    return {"good": post("/api/config/validate", {"raw": _in(w, "main.toml")}),
            "problems": post("/api/config/validate", {"raw": _in(w, "problems.toml")}),
            "nothing": post("/api/config/validate", {})}


def _config_shows(w, iid="main"):
    inst = w.inst(iid)
    return (("config file", inst.CONFIG),)


def _history(w, iid="main"):
    """The config history of one server: oldest first."""
    d = D._hist_dir(w.inst(iid))
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    out = []
    for n in names:
        v = D.read_json(os.path.join(d, n), None)
        out.append(dict(v, file=_steady(n)))
    return out


@_win("POST-config-save-fields")
def post_config_save_fields(w):
    """The Config page saves single fields: the rest of the file (comments, unknown settings) stays."""
    post = _Posts(w)

    def f(key, value, section="General"):
        return {"section": section, "key": key, "value": value}
    out = {"saved": post("/api/config/save", {"fields": [
        f("Name", "Nächtliche \"Runde\" \\o/"), f("MaxPlayers", "30"), f("Map", "gridmap_v2"), f("Private", 1),
        f("Tags", None), f("InformationPacket", False), f("UpdateReminderTime", "30s", "Misc"), f("Nonsense", "x")]},
        show=_config_shows(w))}
    out["history"] = _history(w)
    out["restart needed"] = w.inst("main").server.restart_needed
    out["map log"] = json.loads(_text(D._maplog_path(w.inst("main"))) or "null")
    out["same again"] = post("/api/config/save", {"fields": []})
    out["not a number"] = post("/api/config/save", {"fields": [f("MaxCars", "many")]})
    out["bad map name"] = post("/api/config/save", {"fields": [f("Map", "../x")]})
    out["out of range"] = post("/api/config/save", {"fields": [f("MaxCars", 0)]})
    return out


@_win("POST-config-save-raw")
def post_config_save_raw(w):
    """The whole text: a key in it goes to the key store and leaves the file; a text with errors is refused."""
    post = _Posts(w)
    raw = _in(w, "main.toml").replace('AuthKey = ""', 'AuthKey = "%s"  # pasted' % KEY).replace("MaxCars = 2", "MaxCars = 3")
    out = {"with a key": post("/api/config/save", {"raw": raw.rstrip("\n")}, show=_config_shows(w))}
    out["stored key"] = harness.stored_key(w.inst("main").authkey_name)
    out["history"] = _history(w)
    out["off server, CR LF"] = post("/api/config/save", {"raw": golden.CONFIGS["s3"].replace("\n", "\r\n")}, "s3",
                                    show=_config_shows(w, "s3"))
    out["restart needed"] = {i: w.inst(i).server.restart_needed for i in ("main", "s3")}
    out["odd key"] = post("/api/config/save", {"raw": raw.replace(KEY, "no good!")})
    out["errors"] = post("/api/config/save", {"raw": _in(w, "problems.toml")})
    out["too large"] = post("/api/config/save", {"raw": "[General]\n" + "#" * 200000})
    return out


@_win("POST-config-save-port")
def post_config_save_port(w):
    """A new port: the firewall note, the router reminder and the notification. Also on a server without a Port line,
    and the two ports that are refused (the dashboard's, another server's)."""
    post = _Posts(w)

    def port(n, iid):
        return post("/api/config/save", {"fields": [{"section": "General", "key": "Port", "value": n}]}, iid,
                    show=_config_shows(w, iid))
    return {"main, running": port(30999, "main"), "s3, no Port line": port(31005, "s3"),
            "the dashboard's": port(30815, "main"), "another server's": port(31010, "main")}


@_win("POST-server-start")
def post_server_start(w):
    post = _Posts(w)
    out = {"not looked over yet": post("/api/server/action", {"action": "start"}, "s3")}
    w.inst("s3").meta["reviewed"] = True
    out["start"] = post("/api/server/action", {"action": "start"}, "s3")
    out["start again"] = post("/api/server/action", {"action": "start"}, "s3")
    out["after it"] = _get(post.c, "/api/servers")["answer"]["servers"][2]["status"]
    out["already running"] = post("/api/server/action", {"action": "start"}, "main")
    out["no such action"] = post("/api/server/action", {"action": "explode"}, "main")
    return out


@_win("POST-server-stop")
def post_server_stop(w):
    """A running server, one that is still getting ready (its start script is ended) and one that is off."""
    post = _Posts(w)
    out = {}
    for iid in ("s4", "s2", "s3"):
        out[iid] = post("/api/server/action", {"action": "stop"}, iid)
        out[iid]["expected"] = w.inst(iid).server.expected_stop
    return out


@_win("POST-server-restart")
def post_server_restart(w):
    post = _Posts(w)
    w.inst("main").server.restart_needed = True
    out = {"main": post("/api/server/action", {"action": "restart"})}
    out["flags"] = [w.inst("main").server.restart_needed, w.inst("main").server.expected_stop]
    return out


@_win("POST-server-start-moved")
def post_server_start_moved(w):
    """A server that was moved to another computer asks first."""
    post = _Posts(w)
    w.inst("s3").meta.update(reviewed=True, moved_to={"t": w.t - DAY, "host": "demo-laptop", "ip": "192.168.1.60"})
    out = {"asks": post("/api/server/action", {"action": "start"}, "s3"),
           "anyway": post("/api/server/action", {"action": "start", "anyway": True}, "s3")}
    out["moved_to after"] = w.inst("s3").meta.get("moved_to")
    return out


@_win("POST-authkey-good")
def post_authkey_good(w):
    """A server that is off, and the running main (it restarts). A key with spaces and line breaks is cleaned."""
    post = _Posts(w)
    out = {"s3, off": post("/api/authkey", {"key": " example1-made-upkey-\n000000000001 "}, "s3")}
    out["stored"] = [harness.stored_key(w.inst("s3").authkey_name), w.inst("s3").authkey_name, w.inst("s3").has_authkey()]
    out["main, running"] = post("/api/authkey", {"key": KEY})
    out["key name"] = w.inst("main").authkey_name
    return out


@_win("POST-authkey-bad")
def post_authkey_bad(w):
    """Refused keys change nothing; an empty key removes the stored one."""
    post = _Posts(w)
    out = {"too short": post("/api/authkey", {"key": "abc"}, "s2"), "odd characters": post("/api/authkey", {"key": "x" * 20 + "!"}, "s2")}
    out["still has a key"] = w.inst("s2").has_authkey()
    out["empty"] = post("/api/authkey", {"key": ""}, "s3")
    out["has a key"] = w.inst("s3").has_authkey()
    return out


@_win("POST-players-kick")
def post_players_kick(w):
    post = _Posts(w)
    show = (("actions.txt", w.inst("main").ACTIONS_FILE),)
    w.write(w.inst("main").ACTIONS_FILE, "41\t%d\tmsg\t\t\told line\nbroken line\n" % (w.t - 5))
    return {"kick with a reason": post("/api/players/act", {"action": "kick", "name": "Demo_Kofi", "reason": "ram\tming\n2x"}, show=show),
            "kick": post("/api/players/act", {"action": "kick", "name": " Démo Ünal "}, show=show),
            "no name": post("/api/players/act", {"action": "kick"}, show=show)}


@_win("POST-players-say")
def post_players_say(w):
    """A chat message (the page sends the name "x" with it: the route refuses one without a name), mute and unmute."""
    post = _Posts(w)
    show = (("actions.txt", w.inst("s4").ACTIONS_FILE),)
    return {"say": post("/api/players/act", {"action": "say", "name": "x", "text": " Race in 5 min!\tÄ ^1red "}, "s4", show=show),
            "empty": post("/api/players/act", {"action": "say", "name": "x", "text": "  "}, "s4", show=show),
            "without a name": post("/api/players/act", {"action": "say", "text": "hello"}, "s4", show=show),
            "mute": post("/api/players/act", {"action": "mute", "name": "Demo_Kofi", "minutes": 15}, "s4", show=show),
            "unmute": post("/api/players/act", {"action": "unmute", "name": "Demo_Kofi"}, "s4", show=show),
            "odd action": post("/api/players/act", {"action": "teleport", "name": "Demo_Kofi"}, "s4")}


@_win("POST-bans-add")
def post_bans_add(w):
    post = _Posts(w)
    inst = w.inst("main")
    show = (("bans.txt", inst.BANS_FILE), ("actions.txt", inst.ACTIONS_FILE))
    return {"forever": post("/api/bans/add", {"name": "Demo_New", "reason": "bad\tlanguage"}, show=show),
            "an hour, known name in other letters": post("/api/bans/add", {"name": "demo_RAMMER", "minutes": 60}, show=show),
            "bad time": post("/api/bans/add", {"name": "Demo_New", "minutes": -1}, show=show)}


@_win("POST-bans-remove")
def post_bans_remove(w):
    post = _Posts(w)
    inst = w.inst("main")
    show = (("bans.txt", inst.BANS_FILE), ("actions.txt", inst.ACTIONS_FILE))
    return {"banned": post("/api/bans/remove", {"name": "demo_spammer"}, show=show),
            "not banned": post("/api/bans/remove", {"name": "Demo_Nobody"}, show=show)}


@_win("POST-logs-explain")
def post_logs_explain(w):
    post = _Posts(w)
    lines = ["[31/12/25 21:30:06] [ERROR] Invalid AuthKey", "[31/12/25 21:30:06] [ERROR] something new",
             "[31/12/25 21:30:06] [INFO] all is well", "[31/12/25 21:32:00] [CHAT] (0) <Demo> address already in use", ""]
    return [dict(post("/api/logs/explain", {"line": x}), line=x) for x in lines]


@_win("POST-without-csrf")
def post_without_csrf(w):
    """A POST without the page's token, and one without a login, change nothing."""
    post = _Posts(w)
    out = {}
    post.c.csrf = ""
    out["no token"] = post("/api/bans/add", {"name": "Demo_New"})
    post.c = harness.Client(post.c.base)
    out["no login"] = post("/api/bans/add", {"name": "Demo_New"})
    return out


# ----------------------------------------------------------------------------- the config functions (F)
NEW_TEXT = ('# a note\r\n[General]\nName = "Ünïcode ^1name"\nPort = 30814\r\nMap = "/levels/utah/info.json"\n'
            'MaxPlayers = 5\nAuthKey = "%s"' % KEY)


def _write_config(w):
    """App.write_config_text on a running server, a stopped one, and one whose file is missing."""
    w.fake_status()
    w.states.update(main={"state": "running", "pid": 1}, s2={"state": "starting"})
    out = {}
    os.remove(w.inst("s4").CONFIG)
    for iid in golden.SERVER_IDS:
        inst = w.use(iid)
        log = D._maplog_path(inst)
        if os.path.exists(log):                      # (an earlier test file's map log of main)
            os.remove(log)
        with D.LOCK:
            inst.server.restart_needed = None
        D.APP.write_config_text(NEW_TEXT, "golden")
        with open(log, encoding="utf-8") as f:
            maps = json.load(f)
        out[iid] = {"file": _text(inst.CONFIG), "restart_needed": inst.server.restart_needed, "map log": maps,
                    "left over": sorted(n for n in os.listdir(inst.SERVER_DIR) if n.endswith(".tmp")),
                    "note": D.APP.applied_note(), "read back": D.APP.read_config_text()}
    w.use("main")
    return out


@F.case("F-1")
def f1(w):
    """Windows: CR LF line endings through a new file; a running server needs a restart."""
    w.windows()
    return _write_config(w)


@F.case("F-2")
def f2(w):
    """Linux: LF, written in place; the server restarts by itself."""
    w.linux()
    return _write_config(w)


def _issues(text, port=30815, key=False):
    return D.validate_config(text, port, key)[1]


@F.case("F-3")
def f3(w):
    """What the dashboard says about a config, as main (30814 is main's own port, s2 to s4 are the others)."""
    good = golden.MAIN_CONFIG
    public = good.replace("Private = true", "Private = false")
    return {
        "good": _issues(good), "good, public, with a key": _issues(public, key=True),
        "public and no key stored": _issues(public),
        "no AuthKey line and no key": _issues(public.replace('AuthKey = ""\n', "")),
        "key in the file": _issues(public.replace('AuthKey = ""', 'AuthKey = "%s"' % KEY)),
        "port of the dashboard": _issues(good.replace("30814", "30815")),
        "port of the dashboard, moved": _issues(good, port=30814),
        "port of another server": _issues(good.replace("30814", "31000")),
        "no port": _issues(good.replace("Port = 30814\n", "")),
        "port as text": _issues(good.replace("30814", '"30814"')),
        "port too small": _issues(good.replace("30814", "80")),
        "0 players": _issues(good.replace("MaxPlayers = 8", "MaxPlayers = 0")),
        "25 players": _issues(good.replace("MaxPlayers = 8", "MaxPlayers = 25")),
        "101 players": _issues(good.replace("MaxPlayers = 8", "MaxPlayers = 101")),
        "unknown settings": _issues(good + "SteerHelp = true\n[Extra]\nPort = 1\n"),
        "unknown map": _issues(good.replace("gridmap_v2", "no_such_map")),
        "map without its path": _issues(good.replace("/levels/gridmap_v2/info.json", "gridmap_v2")),
        "listen address and folder": _issues(good + 'IP = "everywhere"\nResourceFolder = "../x"\n'),
        "reminder": _issues(good + '[Misc]\nUpdateReminderTime = "soon"\nImScaredOfUpdates = "yes"\n'),
        "no name": _issues(good.replace('Name = "Golden main"\n', "")),
        "broken TOML": _issues(good.replace('Name = "Golden main"', 'Name = "Golden main').replace("MaxCars = 1", "MaxCars")
                               + "[Gen\n= 4\nPort = 30814\n"),
        "no [General]": _issues("Port = 30814\n"), "empty": _issues(""),
    }


@F.case("F-4")
def f4(w):
    return {"schema": [list(row) for row in D.CONFIG_SCHEMA], "known": sorted([s, k] for s, k in D.KNOWN_KEYS)}


# every way to write the key line that TOML and the dashboard know (the forms of test_units.Redaction)
KEY_LINES = ['AuthKey = "%s"' % KEY, "AuthKey = '%s'" % KEY, "AuthKey='%s'" % KEY, 'AuthKey = """%s"""' % KEY,
             "AuthKey = '''%s'''" % KEY, '  authkey = "%s"' % KEY, "AUTHKEY = %s" % KEY, 'AuthKey="%s" # comment' % KEY,
             'AuthKey = ""', "", 'AuthKeyOld = "%s"' % KEY, '#AuthKey = "%s"' % KEY]


@F.case("F-5")
def f5(w):
    """The key line: hidden, put back, and moved to the key store."""
    saved = []
    w.patch(D.APP.secrets, "set", lambda name, value, start=True: saved.append([name, value, start]))
    out = []
    page = '[General]\nName = "from the page"\nAuthKey = ""\nPort = 30814\n'
    for line in KEY_LINES:
        text = "[General]\nName = \"x\"\n%s\nPort = 30814\n" % line
        del saved[:]
        try:
            moved = D.App.move_plaintext_authkey(D.APP, text)
        except ValueError as e:
            moved = "ValueError: %s" % e
        out.append({"line": line, "redact_key": D.redact_key(text), "keep_authkey_line": D.keep_authkey_line(page, text),
                    "kept in a text without the line": D.keep_authkey_line("[General]\nPort = 1\n", text),
                    "moved": moved, "stored": [list(x) for x in saved]})
    for bad in ("short", "spaces in a key", "x" * 129):
        del saved[:]
        try:
            moved = D.APP.move_plaintext_authkey('[General]\nAuthKey = "%s"\n' % bad)
        except ValueError as e:
            moved = "ValueError: %s" % e
        out.append({"line": bad, "moved": moved, "stored": [list(x) for x in saved]})
    w.use("s2")
    del saved[:]
    D.APP.move_plaintext_authkey('[General]\nAuthKey = "%s"\n' % KEY)
    out.append({"s2 stores under": [list(x) for x in saved], "s2 has a key": w.inst("s2").has_authkey()})
    out.append({"nothing": [D.redact_key(""), D.redact_key(None), D.keep_authkey_line("", "")]})
    return out


@F.case("F-6")
def f6(w):
    """The history of ServerConfig.toml: the first change also keeps what was there; no key in it; the last 40 stay."""
    inst = w.inst("s2")
    d = D._hist_dir(inst)                            # (an earlier test file may have left a history of an s2)
    for n in os.listdir(d) if os.path.isdir(d) else []:
        os.remove(os.path.join(d, n))
    w.patch(D._TL, "user", None, create=True)
    old = D.APP.read_config_text()
    out = {}
    D.save_config_version(inst, old, old)
    out["nothing changed"] = _history(w, "s2")
    D.save_config_version(inst, old, old.replace('AuthKey = ""', 'AuthKey = "%s"' % KEY), "golden " * 30)
    w.t += 60
    D._TL.user = "Demo_Admin"
    D.save_config_version(inst, old, old.replace("MaxPlayers = 8", "MaxPlayers = 9"), "preset")
    out["two changes"] = _history(w, "s2")
    for i in range(45):
        w.t += 60
        D.save_config_version(inst, old, "[General]\nMaxPlayers = %d\n" % i)
    rows = _history(w, "s2")
    out["after 45 more"] = [len(rows), rows[0], rows[-1]]
    return out


@F.case("F-7")
def f7(w):
    """App.max_players: the number in the file, or 8."""
    out = {}
    for name, v in (("12", "MaxPlayers = 12"), ("no line", ""), ("0", "MaxPlayers = 0"), ("minus", "MaxPlayers = -3"),
                    ("text", 'MaxPlayers = "20"'), ("true", "MaxPlayers = true"), ("6.5", "MaxPlayers = 6.5")):
        w.write(w.inst("main").CONFIG, "[General]\n%s\n" % v)
        out[name] = D.APP.max_players()
    os.remove(w.inst("main").CONFIG)
    out["no file"] = D.APP.max_players()
    # (21: not the 8 of main and of the default, so an answer from the wrong server is seen)
    w.write(w.inst("s4").CONFIG, golden.CONFIGS["s4"].replace("MaxPlayers = 8", "MaxPlayers = 21"))
    w.use("s4")
    out["s4"] = D.APP.max_players()
    return out


@F.case("F-set")
def f_set(w):
    """toml_set, which the Config page saves with: where a new line goes and what stays of an old one."""
    base = '# top\n[General]\nName = "a"  # why\nPort=1\n\n[Misc]\nX = 1\n'
    out = []
    for sec, key, v in (("General", "Name", 'b "q" \\ ^1'), ("General", "Port", 31000), ("General", "Debug", True),
                        ("Misc", "UpdateReminderTime", "30s"), ("Extra", "A", "ä\tb")):
        out.append([sec, key, v, D.toml_set(base, sec, key, v)])
    return out


# ----------------------------------------------------------------------------- the tests
class GoldenRoutes(unittest.TestCase):
    def test_routes(self):
        golden.run_cases(self, R)

    def test_config(self):
        golden.run_cases(self, F)


if __name__ == "__main__":
    unittest.main()
