"""Golden tests for the CALLERS of start, stop and update (M1 step R0, group "callers").

Who starts, stops or restarts which server, when, in which order, and what the caller does with the answer: the Overview
buttons, a new or deleted server, the AuthKey, a map change, EasyServer's own update, the start with the dashboard, a
server that moved away, an import, the Discord bot, the scheduled restart, a crash and the BeamMP auto-update.

How a case looks at it: Trace (below) puts a recorder in front of ServerManager.action, ._win_start and .update and then
(real=True) lets the REAL action and _win_start run on made-up processes, so the flags the callers read later
(expected_stop, restart_needed) are the product's own. Each step becomes one short line in the order it happened:

    action restart s2                       ServerManager.action("restart") of s2
    taskkill 4243                           the program the Windows branch runs
    helper stop server=s2 timeout=60        what the Linux branch asks the root helper
    background game told s2                 tg_server_stopping("s2")
    win_start s2, program start s2          ServerManager._win_start was called; it really started the program
    update main                             ServerManager.update
    say s2: ...                             a chat line for the players
    sleep 1.5                               D.time.sleep

A line ends with "[current: x]" when the server the dashboard works on (D.I()) is not the one the step is about.
The exact command lines are pinned in the group "commands", not here.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402  (must be the first project import)
import base64  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402

import golden  # noqa: E402
import harness  # noqa: E402
from harness import D  # noqa: E402

G = golden.Group("callers", min_cases=13, about="who starts, stops, restarts or updates which server, and when")
WIN_ONLY = "HTTP on the host's own branch (it saves an AuthKey or takes the Windows path): recorded on Windows only"

WORDS = ("start", "stop", "restart")
PIDS = {"main": 4242, "s2": 4243, "s3": 4244, "s4": 4245, "s5": 4246, "s6": 4247, "s7": 4248, "s8": 4249, "s9": 4250}
LAUNCHER = 1000      # the made-up start script of a server that is "starting" has the pid PIDS[id] + 1000
KEY = "0a1b2c3d-1111-2222-3333-444455556666"          # made up


# ----------------------------------------------------------------------------- helpers of this file
class Trace:
    """The recorder of this file (see the top). real=False: action only records and answers {"ok": True}.
    answers[what]: what ServerManager.action (or "update") answers or raises instead of running.
    comes_up=False: a started server stays "starting"."""

    def __init__(self, w, real=True):
        self.w, self.real, self.rows = w, real, []
        self.answers, self.comes_up = {}, True
        w.fake_status()
        for iid in golden.SERVER_IDS:
            self.state(iid, "stopped")
        old_control, old_queue = D.control, D.queue_action
        tr = self

        def action(srv, what):
            tr.add("action %s" % (what,), srv.inst.id)
            ans = tr.answers.get(what)
            if isinstance(ans, Exception):
                raise ans
            if ans is not None:
                return dict(ans)
            if tr.real or what not in WORDS:            # (a wrong word: the product's own refusal)
                return D.ServerManager.real_action(srv, what)
            tr.state(srv.inst.id, "stopped" if what == "stop" else "running")
            return {"ok": True, "msg": "done"}

        def win_start(srv):
            tr.add("win_start", srv.inst.id)
            return testguard.real("dashboard.ServerManager._win_start")(srv)

        def update(srv):
            tr.add("update", srv.inst.id)
            ans = tr.answers.get("update", {"ok": True, "msg": "updated"})
            if isinstance(ans, Exception):
                raise ans
            return dict(ans)

        def control(what, timeout=240, **kw):
            if what not in WORDS:
                tr.rows.append("helper %s%s" % (what, " server=%s start=%s" % (kw.get("server"), kw.get("start"))
                                                if what == "create-server" else ""))
                return old_control(what, timeout=timeout, **kw)
            tr.rows.append("helper %s %s timeout=%s" % (what, " ".join("%s=%s" % x for x in sorted(kw.items())), timeout))
            tr.state(kw["server"], "stopped" if what == "stop" else "running" if tr.comes_up else "starting")
            return {"ok": True, "msg": "done"}

        def taskkill(argv, kw):
            pid = int(argv[argv.index("/PID") + 1])
            tr.rows.append("taskkill %d" % pid)
            for iid, p in PIDS.items():
                if pid in (p, p + LAUNCHER):
                    tr.state(iid, "stopped")
            return {}

        def program(argv, kw):
            if "-Server" in argv:
                iid = argv[argv.index("-Server") + 1]
                tr.rows.append("program start %s" % iid)
                tr.state(iid, "running" if tr.comes_up else "starting")
                return golden.FakePopen(w, argv, kw, 5001)
            enc = re.search(r"'-EncodedCommand','([A-Za-z0-9+/=]+)'", argv[-1])
            tr.rows.append("asks Windows for: " + (base64.b64decode(enc.group(1)).decode("utf-16-le") if enc else argv[-1]))
            return golden.FakePopen(w, argv, kw, 5002)

        def sleep(s):
            if w._mine():
                tr.rows.append("sleep %s" % s)
            return w._sleep(s)

        def queue(what, name="", num="", text=""):
            tr.rows.append("%s %s: %s" % (what, D.I().id, text))
            return old_queue(what, name=name, num=num, text=text)

        w.patch(D.ServerManager, "action", action)
        w.patch(D.ServerManager, "_win_start", win_start)
        w.patch(D.ServerManager, "update", update)
        w.patch(D, "control", control)
        w.patch(D, "win_server_pids", lambda max_age=3: {i: {"pid": st["pid"]} for i, st in w.states.items()
                                                         if st["state"] == "running"})
        w.patch(D, "tg_server_stopping", lambda iid: tr.add("background game told", iid))
        w.patch(D, "queue_action", queue)
        w.patch(D.time, "sleep", sleep)
        w.on_run(["taskkill"], fn=taskkill)
        w.on_popen(["powershell.exe"], fn=program)

    def add(self, text, iid):
        cur = D.I().id
        self.rows.append("%s %s%s" % (text, iid, "" if cur == iid else " [current: %s]" % cur))

    def state(self, iid, state, restarts=0):
        self.w.states[iid] = {"state": state, "pid": PIDS[iid] if state == "running" else 0,
                              "uptime": 100 if state == "running" else 0, "restarts": restarts}
        # Windows: what win_launcher_pid looks at while the start script is still getting the server ready
        mark = os.path.join(self.w.localappdata, "BeamMP-EasyServer", "starting." + iid)
        if state == "starting":
            self.w.write(mark, "%d\n" % (PIDS[iid] + LAUNCHER))
            D._WIN_PIDS["launchers"][iid] = {PIDS[iid] + LAUNCHER}
        else:
            D._WIN_PIDS["launchers"].pop(iid, None)
            if os.path.exists(mark):
                os.remove(mark)

    def take(self):
        """The lines since the last take(). The same line many times in a row becomes one with "(20 times)"."""
        out = []
        for r in self.rows:
            if out and out[-1][0] == r:
                out[-1][1] += 1
            else:
                out.append([r, 1])
        self.rows = []
        return [r if n == 1 else "%s (%d times)" % (r, n) for r, n in out]


def notes():
    """The notifications since the last call, oldest first."""
    with D.LOCK:
        items, D.APP.notifier.items = D.APP.notifier.items, []
    return [[n["server"], n["kind"], n["level"], n["title"], n["message"]] for n in reversed(items)]


def flags(w, iid):
    srv = w.inst(iid).server
    return {"expected_stop": srv.expected_stop, "restart_needed": srv.restart_needed}


def online(w, iid, names):
    """Who plays on this server now, as the plugin writes it ([] = nobody)."""
    w.write(os.path.join(w.inst(iid).STATS_DIR, "online.json"), json.dumps({"t": w.t, "players": names}))


def activity_rows(since=0):
    """(rows of the activity log after `since` bytes, its size now)."""
    try:
        with open(D.ACTIVITY_FILE, "rb") as f:
            data = f.read()
    except OSError:
        return [], 0
    rows = [json.loads(line) for line in data[since:].decode("utf-8").splitlines()]
    return [[r["who"], r["via"], r["server"], r["action"], r["ok"]] for r in rows], len(data)


@contextlib.contextmanager
def log_lines(out, prefix):
    """What the product writes to the dashboard's log (stderr), only its lines that start with prefix."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            yield
    finally:
        out.extend(x for x in buf.getvalue().splitlines() if x.startswith(prefix))


def both_branches(w, fn):
    """The same scenario on the Windows and the Linux branch (plain function cases only)."""
    out = {}
    for name in ("windows", "linux"):
        getattr(w, name)()
        out[name] = fn()
    return out


def no_other_server_folders():
    """An earlier test file may have left servers/s5: a new server would then get another id. The world puts the
    folders back at its end (its copy of the whole tree was made before this case ran)."""
    for name in os.listdir(D.SERVERS_DIR):
        if name not in golden.SERVER_IDS:
            p = os.path.join(D.SERVERS_DIR, name)
            if os.path.isdir(p):
                D.shutil.rmtree(p)
    if os.path.exists(D.RW_FILE):                   # (a role reward of an earlier test file may name s5 too)
        os.remove(D.RW_FILE)


def server_ids_on_disk():
    with open(D.SERVERS_FILE, encoding="utf-8") as f:
        return [m["id"] for m in json.load(f)["servers"]]


# ----------------------------------------------------------------------------- K-1 to K-4: over HTTP
@G.case("K-1")
def k1(w):
    """POST /api/server/action: the Start, Stop and Restart buttons."""
    tr = Trace(w, real=False)
    w.patch(D.APP.tgame, "server_started_by_hand", lambda sid: tr.add("background game may try again", sid))
    c = harness.owner()
    _, pos = activity_rows()
    out = {}

    def press(name, body, server=None):
        tr.take()
        code, ans, _ = c.call("/api/server/action", body, headers={"X-ES-Server": server} if server else None)
        out[name] = {"code": code, "answer": ans, "steps": tr.take()}

    press("start, settings never looked at", {"action": "start"})
    press("stop, settings never looked at", {"action": "stop"})
    press("restart, settings never looked at", {"action": "restart"})
    w.inst("main").meta["reviewed"] = True
    for what in WORDS:
        press(what, {"action": what})
    press("start s2, only main was looked at", {"action": "start"}, "s2")
    w.inst("s2").meta["reviewed"] = True
    for what in WORDS:
        press(what + " s2", {"action": what}, "s2")
    press("a wrong word", {"action": "bogus"})
    press("no word", {})
    press("a server that is gone", {"action": "stop"}, "s9")
    tr.answers["restart"] = {"ok": False, "msg": "the helper is busy"}
    press("restart fails", {"action": "restart"})
    tr.answers["restart"] = {"ok": False}
    press("restart fails without a reason", {"action": "restart"})
    tr.answers.clear()
    moved = {"ip": "192.168.0.61", "host": "pi5", "t": w.t}
    w.inst("s2").meta["moved_to"] = dict(moved)
    for what in ("stop", "start", "restart"):
        press("moved away: " + what, {"action": what}, "s2")
    press("moved away: start anyway", {"action": "start", "anyway": True}, "s2")
    out["moved_to after anyway"] = w.inst("s2").meta.get("moved_to")
    w.inst("s2").meta["moved_to"] = dict(moved)
    press("moved away: restart anyway", {"action": "restart", "anyway": 1}, "s2")
    out["activity log"] = activity_rows(pos)[0]
    return out


@G.case("K-2", host="win", reason=WIN_ONLY)
def k2(w):
    """POST /api/servers/create: a start of its own, then a restart when the AuthKey arrived after it."""
    no_other_server_folders()
    tr = Trace(w)
    c = harness.owner()
    out = {}

    def create(label, /, **body):
        tr.take()
        before = set(D.INSTANCES)
        code, ans, _ = c.call("/api/servers/create", dict({"max_players": 6, "map": "utah"}, **body))
        steps = tr.take()
        new = sorted(set(D.INSTANCES) - before)
        out[label] = {"code": code, "answer": ans, "steps": steps, "new": [
            {"id": i, "meta": w.inst(i).meta, "key saved": D.APP.secrets.has(w.inst(i).authkey_name),
             "flags": flags(w, i)} for i in new]}

    create("start and a key", name="Drift two", port=31100, start=True, authkey=KEY)
    create("start, no key", name="Race", port=31101, start=True)
    create("no start, a key", name="Parked", port=31102, start=False, authkey=KEY)
    create("start and a wrong key", name="Wrong key", port=31103, start=True, authkey="no!")
    create("the port of s2", name="Twice", port=31000, start=True, authkey=KEY)
    create("no name", name=" ", port=31104, start=True)
    src = w.inst("s2")
    src.meta.update(restart={"on": True, "at": "04:00"}, limits={"cpu_cores": 1}, autostart=False, reviewed=True)
    w.write(src.ALLOW_FILE, "mode=on\nDriver1\n")
    create("a copy of s2, start not said", name="Copy", port=31105, clone_from="s2", authkey=KEY)
    w.wait(lambda: len(w.calls["win_apply_limits_later"]) >= 2)      # (one thread per start: started, then restarted)
    out["limits put on"] = w.calls["win_apply_limits_later"]
    out["servers.json"] = server_ids_on_disk()
    out["states"] = {i: st["state"] for i, st in w.states.items()}
    return out


@G.case("K-3", host="win", reason=WIN_ONLY)
def k3(w):
    """POST /api/servers/delete, Windows path: the server is stopped first, whether it runs or not."""
    tr = Trace(w)
    c = harness.owner()
    for iid in ("main", "s2", "s3"):
        tr.state(iid, "running")
    D.APP.secrets.set("BEAMMP_AUTH_KEY_S2", KEY)
    D.APP.secrets.set("BEAMMP_AUTH_KEY_S4", KEY)
    w.inst("s2").meta["name"] = "Drift park"            # as a server made in the dashboard has it; s3 and s4 have none
    w.inst("s3").meta["limits"] = {"cpu_cores": 2, "upload_kbps": 4000}
    out = {}

    def delete(name, iid, confirm):
        tr.take()
        folder = os.path.join(D.SERVERS_DIR, iid)
        code, ans, _ = c.call("/api/servers/delete", {"id": iid, "confirm": confirm})
        out[name] = {"code": code, "answer": ans, "steps": tr.take(), "left": list(D.INSTANCES),
                     "folder there": os.path.isdir(folder), "servers.json": server_ids_on_disk(),
                     "keys": [i for i in ("s2", "s4") if D.APP.secrets.has("BEAMMP_AUTH_KEY_" + i.upper())]}

    delete("wrong name typed", "s2", "Golden three")
    delete("main", "main", "Golden main")
    delete("no such server", "s9", "x")
    delete("s2, running", "s2", " drift PARK ")
    delete("s3, running, with an upload limit", "s3", "Golden three")
    tr.answers["stop"] = {"ok": False, "msg": "no"}             # (its answer is not looked at)
    delete("s4, off, the stop says no", "s4", "Golden four")
    return out


@G.case("K-4", host="win", reason=WIN_ONLY)
def k4(w):
    """POST /api/authkey: a running server is restarted with the new key, any other is left as it is."""
    tr = Trace(w)
    c = harness.owner()
    out = {}

    def save(name, iid, key, state):
        tr.state(iid, state)
        w.inst(iid).server.restart_needed = True
        tr.take()
        code, ans, _ = c.call("/api/authkey", {"key": key}, headers={"X-ES-Server": iid})
        out[name] = {"code": code, "answer": ans, "steps": tr.take(), "has key": w.inst(iid).has_authkey(),
                     "meta": w.inst(iid).meta.get("has_authkey"), "flags": flags(w, iid)}

    save("main, running", "main", KEY, "running")
    save("s2, running", "s2", " 0a1b2c3d - 9999 ", "running")
    save("s3, off", "s3", KEY, "stopped")
    save("s3, starting", "s3", KEY, "starting")
    save("main, running, a wrong key", "main", "what is this?", "running")
    save("main, running, key taken away", "main", "", "running")
    save("s2, off, key taken away", "s2", "", "stopped")
    save("s4, running, no key before and after", "s4", "", "running")
    return out


# ----------------------------------------------------------------------------- K-5 to K-13: plain functions
@G.case("K-5")
def k5(w):
    """App.switch_map: the config is written, then a restart only when the server is up or coming up."""
    tr = Trace(w)
    for folder, name, level in (("CLIENT_DIR", "track.zip", "ring_road"), ("DISABLED_DIR", "off.zip", "hidden_valley")):
        with zipfile.ZipFile(os.path.join(getattr(w.inst("s2"), folder), name), "w") as z:
            z.writestr("levels/%s/info.json" % level, "{}")

    def switch(iid, name, state, answer=None):
        w.use(iid)
        tr.state(iid, state)
        tr.answers = {} if answer is None else {"restart": answer}
        w.inst(iid).server.expected_stop = w.inst(iid).server.restart_needed = False
        tr.take()
        ok, note = D.APP.switch_map(name)
        with open(w.inst(iid).CONFIG, encoding="utf-8") as f:
            line = [x.strip() for x in f if x.startswith("Map")]
        return {"ok": ok, "note": note, "steps": tr.take(), "config": line, "flags": flags(w, iid),
                "history": D.map_timeline(w.inst(iid))[-1:] and D.map_timeline(w.inst(iid))[-1][1]}

    def run():
        out = {"main " + st: switch("main", m, st) for st, m in (
            ("running", "utah"), ("starting", "italy"), ("restarting", "industrial"), ("stopping", "derby"),
            ("stopped", "small_island"), ("failed", "west_coast_usa"), ("unknown", "johnson_valley"))}
        out["s2, the map of a mod"] = switch("s2", "ring_road", "running")
        out["s2, the map of a mod that is off"] = switch("s2", "hidden_valley", "running")
        out["s2, no map name"] = switch("s2", "../x", "running")
        out["s2, empty"] = switch("s2", None, "running")
        out["s2, the same map again"] = switch("s2", "ring_road", "running")
        out["s2, the restart fails"] = switch("s2", "utah", "running", {"ok": False, "msg": "the helper is busy"})
        out["s2, the restart fails without a reason"] = switch("s2", "italy", "running", {"ok": False})
        return out
    return both_branches(w, run)


@G.case("K-6")
def k6(w):
    """App.easy_restart_servers: once after an update that changed the plugin, when nobody plays anywhere."""
    tr = Trace(w)
    for iid in ("s2", "main"):                      # another order than by name: s3, s4, s2, main
        D.INSTANCES[iid] = D.INSTANCES.pop(iid)

    def ask(want=None):
        if want is not None:
            D.APP.easy_auto()["restart_servers"] = want
        log = []
        tr.take()
        with log_lines(log, "easyserver update"):
            D.APP.easy_restart_servers()
        return {"steps": tr.take(), "still wanted": D.APP.easy_auto()["restart_servers"], "current": D.I().id, "log": log}

    def run():
        tr.answers = {}
        for iid, st in (("main", "running"), ("s2", "running"), ("s3", "starting"), ("s4", "stopped")):
            tr.state(iid, st)
            online(w, iid, [])
        w.use("s4")
        out = {"servers": list(D.INSTANCES), "not asked for": ask(False)}
        online(w, "s4", ["Driver1"])                # somebody is listed on a server that is off: still "someone plays"
        out["someone plays"] = ask(True)
        online(w, "s4", [])
        out["nobody plays"] = ask()
        out["asked again"] = ask()
        tr.answers = {"restart": RuntimeError("made up")}
        out["the first restart fails"] = ask(True)
        return out
    return both_branches(w, run)


class _MonitorStops(Exception):
    """Ends App.monitor() at the first sleep of its endless loop."""


@G.case("K-7")
def k7(w):
    """App.monitor before its loop: extra servers marked "start with the dashboard" (Windows only)."""
    tr = Trace(w)
    metas = {"main": {"autostart": True}, "s2": {"autostart": True}, "s3": {"autostart": True}, "s4": {},
             "s5": {"autostart": False}, "s6": {"autostart": True}, "s7": {"autostart": True}, "s8": {"autostart": None}}
    for iid, meta in metas.items():
        if iid not in D.INSTANCES:
            D.INSTANCES[iid] = D.Instance(iid, {})
            w.write(w.inst(iid).CONFIG, golden.CONFIGS["s4"].replace("31010", "3102" + iid[1:]))
        w.inst(iid).meta.update(meta)

    def sleep(s):
        tr.rows.append("sleep %s" % s)
        raise _MonitorStops()

    def run():
        for iid in metas:
            tr.state(iid, {"s3": "running", "s7": "failed"}.get(iid, "stopped"))
            w.inst(iid).server._launched = 0
        tr.state("s6", "starting")                          # its start script is on its way: no second start
        tr.take()
        w.patch(D.time, "sleep", sleep)
        try:
            D.APP.monitor()
        except _MonitorStops:
            pass
        return tr.take()
    out = both_branches(w, run)
    w.docker()
    out["docker"] = run()
    # what the Servers page shows as "start with the dashboard" for the same servers (a missing key counts as yes
    # there, and as no above)
    w.patch(D.ServerManager, "usage", lambda srv: {"cpu_cores": None, "mem_mb": None})
    sent = []
    D.Handler.get_servers(types.SimpleNamespace(sess={"user": "owner"}, send=lambda code, obj: sent.append(obj)), {})
    out["shown on the Servers page"] = {s["id"]: s["autostart"] for s in sent[0]["servers"]}
    return out


def one_pass(w, tr, inst, S):
    """One pass of the monitor for one server, as App.monitor does it."""
    w.use(inst.id)
    tr.take()
    D.APP._monitor_one(inst, S)
    return {"steps": tr.take(), "notes": notes(), "flags": flags(w, inst.id), "last": S["last"]["state"]}


def monitor_state(w, inst):
    w.use(inst.id)
    S = D.APP._monitor_init(inst)
    S["maint_next"] = w.t + 600                     # not the five-minute upkeep (maps, rules, mods): no case of R4
    return S


@G.case("K-8")
def k8(w):
    """App._monitor_one: a server that moved to another computer is stopped here again when it runs."""
    tr = Trace(w)

    def run():
        out = {}
        for name, iid, state, moved in (
                ("main, moved, runs", "main", "running", {"ip": "192.168.0.61", "host": "pi5", "t": w.t}),
                ("s2, moved, runs, no host name", "s2", "running", {"ip": "192.168.0.62"}),
                ("s3, moved, off", "s3", "stopped", {"ip": "192.168.0.61", "host": "pi5"}),
                ("s3, moved, starting", "s3", "starting", {"ip": "192.168.0.61", "host": "pi5"}),
                ("s4, not moved, runs", "s4", "running", None),
                ("s4, a damaged note, runs", "s4", "running", "pi5")):
            inst = w.inst(iid)
            inst.server.expected_stop = False
            tr.state(iid, state)
            if moved is None:
                inst.meta.pop("moved_to", None)
            else:
                inst.meta["moved_to"] = moved
            S = monitor_state(w, inst)
            notes()
            out[name] = [one_pass(w, tr, inst, S), one_pass(w, tr, inst, S)]
            inst.meta.pop("moved_to", None)
        return out
    return both_branches(w, run)


@G.case("K-9")
def k9(w):
    """import_server_stop: only a running server is stopped for an import; True only when that worked."""
    tr = Trace(w)

    def stop(state, answer=None, iid="s2"):
        w.use(iid)
        tr.state(iid, state)
        tr.answers = {} if answer is None else {"stop": answer}
        tr.take()
        log = []
        with log_lines(log, "import stop"):
            was = D.import_server_stop()
        return {"stopped": was, "steps": tr.take(), "log": log}

    def run():
        out = {st: stop(st) for st in ("running", "starting", "restarting", "stopping", "stopped", "failed", "unknown")}
        out["running main"] = stop("running", iid="main")
        out["running, the stop says no"] = stop("running", {"ok": False, "msg": "busy"})
        out["running, the stop breaks"] = stop("running", RuntimeError("made up"))
        return out
    return both_branches(w, run)


@G.case("K-10")
def k10(w):
    """DiscordBot.do_action: /start, /stop and /restart from Discord."""
    tr = Trace(w)
    bot = D.APP.bot
    w.patch(bot, "busy", set())
    w.write(w.inst("s2").CONFIG, golden.CONFIGS["s2"].replace("Golden two", "Golden *two*"))
    w.setting("relay_host", "relay.example.com")

    def say(iid, what, state, who="Dani_1", players=(), comes_up=True, answer=None):
        tr.state(iid, state)
        w.inst(iid).server._launched = 0            # (the case before was long ago)
        online(w, iid, list(players))
        tr.comes_up, tr.answers = comes_up, ({} if answer is None else {what: answer})
        tr.take()
        notes()
        pos = activity_rows()[1]
        reply = None
        try:
            reply = bot.do_action(w.inst(iid), what, who)
        except RuntimeError as e:
            reply = "raises %s" % type(e).__name__
        return {"reply": reply, "steps": tr.take(), "notes": notes(), "activity": activity_rows(pos)[0],
                "busy": sorted(bot.busy)}

    def run():
        w.setting("relay_enabled", False)
        for iid in golden.SERVER_IDS:
            w.inst(iid).meta.clear()
        out = {"start, settings never looked at": say("s2", "start", "stopped"),
               "restart, settings never looked at": say("s2", "restart", "stopped")}
        for iid in golden.SERVER_IDS:
            w.inst(iid).meta["reviewed"] = True
        for what in WORDS:
            for state in ("running", "stopped", "failed", "starting"):
                out["%s, %s" % (what, state)] = say("s2", what, state)
        out["stop, people play"] = say("main", "stop", "running", "A very long Discord name with more than forty letters",
                                       ["Driver1", "Driver2"])
        out["restart, people play"] = say("main", "restart", "running", players=["Driver1"])
        out["restart, off, an old list of players"] = say("main", "restart", "stopped", players=["Driver1"])
        out["start, it does not come up"] = say("main", "start", "stopped", comes_up=False)
        w.setting("relay_enabled", True)
        out["start, a relay address"] = say("s2", "start", "stopped")
        w.setting("relay_enabled", False)
        w.inst("s3").meta["moved_to"] = {"ip": "192.168.0.61", "host": "pi5"}
        out["start, moved away"] = say("s3", "start", "stopped")
        out["restart, moved away"] = say("s3", "restart", "stopped")
        out["start fails"] = say("s4", "start", "stopped", answer={"ok": False, "msg": "port_in_use"})
        out["stop fails without a reason"] = say("s4", "stop", "running", answer={"ok": False})
        out["stop breaks"] = say("s4", "stop", "running", answer=RuntimeError("made up"))
        bot.busy.add("s4")
        out["s4 is busy"] = say("s4", "stop", "running")
        out["main while s4 is busy"] = say("main", "stop", "running")
        bot.busy.clear()
        return out
    return both_branches(w, run)


def restart_passes(w, tr, iid, S, offs, due):
    """_restart_tick at each time (seconds from the due time): only the passes where something happened."""
    out = []
    for off in offs:
        w.t = due + off
        w.use(iid)
        if w.players is not None:
            online(w, iid, w.players(off) if callable(w.players) else w.players)
        was, raised = (S.get("rs") or {}).get("at"), None
        try:
            D.APP._restart_tick(w.inst(iid), S)
        except OSError as e:
            raised = type(e).__name__
        at = (S.get("rs") or {}).get("at")
        steps, n = tr.take(), notes()
        if steps or n or at != was or raised:
            out.append({"second": off, "steps": steps, "notes": n, "next_at": at, "raises": raised})
    return out


@G.case("K-11")
def k11(w):
    """App._restart_tick: the scheduled restart (countdown, empty server, not running, changed plan)."""
    tr = Trace(w)
    daily = {"on": True, "every": 24, "at": "05:00", "warn": 10, "when": "countdown"}
    due = golden.T0 + 5 * 3600

    def plan(iid, state, players, offs, **change):
        w.t = golden.T0
        w.players = players
        tr.state(iid, state)
        w.inst(iid).meta["restart"] = dict(daily, **change)
        S = {}
        w.use(iid)
        D.APP._restart_tick(w.inst(iid), S)                     # the first pass only makes the plan
        first = dict(S["rs"], key=json.loads(S["rs"]["key"])) if "rs" in S else None
        tr.take()
        notes()
        return {"first pass": first, "then": restart_passes(w, tr, iid, S, offs, due)}

    def run():
        tens = range(-660, 40, 10)
        out = {"nobody plays": plan("s2", "running", [], tens),
               "people play": plan("main", "running", ["Driver1"], tens),
               "people play, 1 minute warning, every 6 hours": plan("s2", "running", ["Driver1"],
                                                                    range(3600 - 100, 3600 + 20, 10), warn=1, every=6,
                                                                    at="00:00"),
               "people play, no warning": plan("s2", "running", ["Driver1"], tens, warn=0),
               "off at that time": plan("s2", "stopped", [], tens),
               "starting at that time": plan("s2", "starting", [], tens),
               "switched off": plan("s2", "running", [], tens, on=False),
               "only when empty, nobody plays": plan("s3", "running", [], tens, when="empty"),
               "only when empty, people play on": plan("s3", "running", ["Driver1"], (-10, 0, 10, 3600, 7190, 7200, 7210),
                                                       when="empty")}
        out["only when empty, the last one leaves after an hour"] = plan(
            "s3", "running", lambda off: ["Driver1"] if off < 3600 else [], (-10, 0, 3590, 3600, 3610), when="empty")
        S = {}
        w.inst("s2").meta["restart"] = dict(daily)
        tr.state("s2", "running")
        w.players, w.t = ["Driver1"], golden.T0
        w.use("s2")
        D.APP._restart_tick(w.inst("s2"), S)
        w.inst("s2").meta["restart"] = dict(daily, at="05:01")     # the owner moves it a minute, 5 seconds before
        moved = restart_passes(w, tr, "s2", S, (-5, 5, 50, 60), due)
        w.inst("s2").meta["restart"] = dict(daily, on=False)
        restart_passes(w, tr, "s2", S, (70,), due)
        out["the plan changes"] = {"then": moved, "after it is switched off": S}
        S = {}
        w.inst("s4").meta["restart"] = dict(daily)
        tr.state("s4", "running")
        w.players, w.t = None, golden.T0
        w.use("s4")
        D.APP._restart_tick(w.inst("s4"), S)
        out["no list of players, the computer slept through it"] = restart_passes(w, tr, "s4", S, (4000, 4010), due)
        return out
    return both_branches(w, run)


@G.case("K-12")
def k12(w):
    """App._monitor_one: a server that stopped by itself (Windows starts it again; Linux only says so)."""
    tr = Trace(w)
    w.setting("weekly_report", {"on": True})

    def look(iid, before, after, expected=False, restarts=(0, 0), again=True, passes=2):
        inst = w.inst(iid)
        w.setting("auto_restart", again)
        tr.comes_up = True
        tr.state(iid, before, restarts[0])
        inst.server._launched = 0
        S = monitor_state(w, inst)
        notes()
        D.APP.state.pop("weekly_crash", None)
        inst.server.expected_stop, inst.server.restart_needed = expected, True
        tr.state(iid, after, restarts[1])
        out = [one_pass(w, tr, inst, S) for _ in range(passes)]
        crashes = (D.APP.state.get("weekly_crash") or {}).get("t")
        return {"passes": out, "crashes counted": {k: len(v) for k, v in (crashes or {}).items()},
                "restarts seen": S["restarts"]}

    def run():
        return {"closed by itself": look("main", "running", "stopped"),
                "closed by itself, s2": look("s2", "running", "stopped"),
                "closed by itself, no automatic restart": look("main", "running", "stopped", again=False),
                "failed": look("main", "running", "failed"),
                "failed, restarted before": look("s2", "running", "failed", restarts=(1, 3)),
                "was failed before": look("main", "failed", "failed"),
                "restarted by systemd": look("main", "running", "running", restarts=(2, 3)),
                "stopped on purpose": look("main", "running", "stopped", expected=True),
                "stopped on purpose, failed": look("main", "running", "failed", expected=True),
                "was off": look("main", "stopped", "stopped", expected=True),
                "was starting": look("main", "starting", "stopped"),
                "going down": look("main", "running", "stopping", passes=1),
                "back after a restart": look("main", "running", "running", expected=True)}
    return both_branches(w, run)


@G.case("K-13")
def k13(w):
    """App._restart_tick with "install BeamMP updates at a scheduled restart": only main, only when there is a newer one."""
    tr = Trace(w)
    due = golden.T0 + 5 * 3600
    web, asked = {"tag": "v3.9.1"}, set()

    def beammp_latest(url, req):
        if web["tag"] is None:
            raise D.urllib.error.URLError("made up: offline")
        return golden.FakeResponse(url, json.dumps({"tag_name": web["tag"]}).encode())
    w.on_url("https://api.github.com/repos/%s/releases/latest" % D.BEAMMP_REPO, fn=beammp_latest)
    w.on_url("https://api.github.com/repos/%s/releases/latest" % D.REPO,
             body=json.dumps({"tag_name": "v" + D.EASY_VERSION}).encode())
    w.on_url("https://raw.githubusercontent.com/%s/stable/" % D.REPO, body=b"# nothing is required\n")
    w.on_run(lambda argv: argv[1:] == ["--version"], stdout="BeamMP-Server v3.8.0\n")
    w.write(D.EXE, "MZ made up")
    os.utime(D.EXE, (w.t - 1000, w.t - 1000))
    for iid in golden.SERVER_IDS:
        log = w.write(w.inst(iid).SERVER_LOG, "[01/01/26 00:00:00.000] [INFO] BeamMP-Server v3.8.0\n")
        os.utime(log, (w.t - 10, w.t - 10))

    def go(iid="main", state="running", players=(), tag="v3.9.1", auto=True, answer=None, passes=(0,)):
        web["tag"] = tag
        w.setting("auto_update", auto)
        tr.state(iid, state)
        tr.answers = {} if answer is None else {"update": answer}
        w.players, w.t = list(players), golden.T0
        w.inst(iid).server.version_cache = ("made up", "0.0.1")
        w.inst(iid).meta["restart"] = {"on": True, "every": 24, "at": "05:00", "warn": 0, "when": "countdown"}
        w.use(iid)
        S = {}
        D.APP._restart_tick(w.inst(iid), S)
        tr.take()
        notes()
        del w.calls["url"][:]
        then = restart_passes(w, tr, iid, S, passes, due)
        asked.update(u["url"] for u in w.calls["url"])
        cache = w.inst(iid).server.version_cache
        return {"then": then, "web addresses asked": len(w.calls["url"]),
                "version cache": "emptied" if cache == (None, None) else [cache[0] == "made up", cache[1]]}

    def run():
        return {"a newer one": go(),
                "a newer one, people play": go(players=["Driver1"]),
                "a newer one, the update fails": go(answer={"ok": False, "msg": "download was not a Windows program"}),
                "a newer one, the update fails without a reason": go(answer={"ok": False}),
                "a newer one, the update breaks": go(players=["Driver1"], answer=OSError("made up"), passes=(0, 10)),
                "the same one": go(tag="v3.8.0"),
                "an older one": go(tag="v3.7.9"),
                "no answer from GitHub": go(tag=None),
                "a tag without a version": go(tag="nightly"),
                "the switch is off": go(auto=False),
                "main is off": go(state="stopped"),
                "s2 never updates": go("s2")}
    out = both_branches(w, run)
    out["web addresses"] = sorted(asked)
    return out


class GoldenCallers(unittest.TestCase):
    def test_callers(self):
        golden.run_cases(self, G)


if __name__ == "__main__":
    unittest.main()
