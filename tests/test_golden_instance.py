"""Golden tests for the server objects, the settings and the fixed texts (M1 step R0, builder g-inst).

Three groups, three golden files: instance.json (I-1 to I-5), settings.json (S-1 to S-4), texts.json (T-1 to T-6).
Every case returns what the product answers TODAY (1.27.0, def7d82). The rebuild must not change one value.
Helpers written here (tests/golden.py has no such helper): _attrs, _text, _put, _cfg, _handler, _ui_windows.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import glob  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import unittest  # noqa: E402

import golden  # noqa: E402
from harness import D  # noqa: E402

GI = golden.Group("instance", min_cases=5, about="Instance attributes, name/port/key, load_servers, save_servers")
GS = golden.Group("settings", min_cases=4, about="default settings, secret names, Settings.public, export key lists")
GT = golden.Group("texts", min_cases=6, about="state words, notes and UI words that name BeamMP")

PLAIN_FOUR = ("main", "s2", "s3", "s4")


# ----------------------------------------------------------------------------- helpers
def _attrs(inst):
    """Every attribute of an Instance except the lazily made ServerManager."""
    return {k: v for k, v in vars(inst).items() if k != "_server"}


def _text(path):
    """A file as text, line endings as LF on every host (write_json writes CR LF on Windows)."""
    with open(path, encoding="utf-8") as f:          # (universal newlines)
        return f.read()


def _put(path, data):
    """Write a file (text as UTF-8 without any line ending change, or bytes), making its folder."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def _cfg(inst, data):
    _put(inst.CONFIG, data)


def _names_in(path, prefix):
    return sorted(n for n in os.listdir(path) if n.startswith(prefix))


def _mkdirs(*ids):
    for iid in ids:
        os.makedirs(os.path.join(D.SERVERS_DIR, iid), exist_ok=True)


class _Req:
    """What Handler.post_server_action needs from a request: the body, a send() that records, the real Handler.fail."""
    fail = D.Handler.fail

    def __init__(self, body):
        self.body, self.sent = body, []

    def body_json(self):
        return self.body

    def send(self, code, obj):
        self.sent.append([code, obj])


def _handler(body):
    req = _Req(body)
    D.Handler.post_server_action(req, {})
    return req.sent


# ============================================================================= group instance
@GI.case("I-1")
def i1(w):
    """Instance.__init__ for "main": every attribute, the names and their order, the lazy server, odd meta forms."""
    inst = w.inst("main")
    attrs = _attrs(inst)
    out = {"attrs": attrs, "names_sorted": sorted(attrs), "names_in_order": list(attrs),
           "server_is_none_before_use": inst._server is None}
    srv = inst.server
    out["server_is_cached"] = inst.server is srv
    out["server_points_back"] = srv.inst is inst
    out["server_attrs"] = {k: v for k, v in vars(srv).items() if k != "inst"}
    plain = {k: v for k, v in attrs.items() if k != "meta"}
    forms = []
    for label, meta in (("none", None), ("empty dict", {}), ("zero", 0), ("empty text", ""), ("empty list", []),
                        ("game minecraft", {"game": "minecraft"}), ("game beammp", {"game": "beammp"}),
                        ("game none", {"game": None}), ("name and autostart", {"name": "Boss", "autostart": True}),
                        ("text", "abc"), ("list", [1]), ("number", 5)):
        a = _attrs(D.Instance("main", meta))
        forms.append({"form": label, "meta": a["meta"], "other_attributes_equal_the_plain_ones":
                      {k: v for k, v in a.items() if k != "meta"} == plain, "names_in_order_equal": list(a) == list(attrs)})
    out["meta_forms"] = forms
    return out


@GI.case("I-2")
def i2(w):
    """Instance.__init__ for "s2" and for other ids (a 12-letter id, an upper case one that is not "main")."""
    inst = w.inst("s2")
    attrs = _attrs(inst)
    out = {"attrs": attrs, "names_sorted": sorted(attrs), "names_in_order": list(attrs)}
    plain = {k: v for k, v in attrs.items() if k != "meta"}
    forms = []
    for label, meta in (("none", None), ("game minecraft", {"game": "minecraft"}),
                        ("name and limits", {"name": "Drift", "limits": {"cpu_cores": 1.5}}), ("text", "abc")):
        a = _attrs(D.Instance("s2", meta))
        forms.append({"form": label, "meta": a["meta"], "other_attributes_equal_the_plain_ones":
                      {k: v for k, v in a.items() if k != "meta"} == plain})
    out["meta_forms"] = forms
    others = {}
    for iid in ("s3", "abcdefghijkl", "Main", "x", "a1b2"):
        others[iid] = _attrs(D.Instance(iid, {}))
    out["other_ids"] = others
    out["the_four_of_the_world_in_order"] = list(D.INSTANCES)
    return out


@GI.case("I-3")
def i3(w):
    """Instance.name, .port() and .has_authkey() for configs with and without Name/Port, colour codes, odd values."""
    s2 = w.inst("s2")
    rows = []
    long_name = "L" * 100
    configs = (
        ("good", '[General]\nName = "Alpha Server"\nPort = 31000\n'),
        ("colour codes", '[General]\nName = "^1Red^2Green ^lBold^r Done"\nPort = 31000\n'),
        ("only colour codes", '[General]\nName = "^1^2"\nPort = 31000\n'),
        ("blank name", '[General]\nName = "   "\nPort = 31000\n'),
        ("padded name", '[General]\nName = "  Padded  "\nPort = 31000\n'),
        ("name of 100 letters", '[General]\nName = "%s"\n' % long_name),
        ("name with accents", '[General]\nName = "Árvíztűrő ^4Tükörfúrógép"\n'),
        ("name is a number", "[General]\nName = 5\nPort = 31000\n"),
        ("name is true", "[General]\nName = true\n"),
        ("name twice", '[General]\nName = "First"\nName = "Second"\n'),
        ("no name line", "[General]\nPort = 31000\n"),
        ("name in another section", '[Misc]\nName = "Wrong place"\n[General]\nPort = 31000\n'),
        ("port missing", '[General]\nName = "No port"\n'),
        ("port as text", '[General]\nName = "Text port"\nPort = "30814"\n'),
        ("port is a float", '[General]\nName = "Float port"\nPort = 3.5\n'),
        ("port is true", '[General]\nName = "Bool port"\nPort = true\n'),
        ("port zero", '[General]\nName = "Zero port"\nPort = 0\n'),
        ("port negative", '[General]\nName = "Minus port"\nPort = -1\n'),
        ("port too big", '[General]\nName = "Big port"\nPort = 99999\n'),
        ("port in another section", '[Misc]\nPort = 31000\n[General]\nName = "x"\n'),
        ("port twice", "[General]\nPort = 31000\nPort = 31001\n"),
        ("broken toml", '[General\nName = "Broken"\nPort = 31000\n'),
        ("empty file", ""),
        ("comments only", "# nothing here\n"),
        ("crlf file", b'[General]\r\nName = "Crlf server"\r\nPort = 31002\r\n'),
        ("bom first", b'\xef\xbb\xbf[General]\nName = "Bom server"\nPort = 31003\n'),
        ("bad utf8 in the name", b'[General]\nName = "Bad \xff\xfe name"\nPort = 31004\n'),
        ("name after 262144 bytes", "# padding line\n" * 18000 + '[General]\nName = "Too far down"\nPort = 31005\n'),
    )
    for label, data in configs:
        _cfg(s2, data)
        rows.append({"case": label, "name": s2.name, "port": s2.port()})
    # the file is gone: the fallback names
    for iid in ("main", "s2"):
        inst = w.inst(iid)
        os.remove(inst.CONFIG)
        rows.append({"case": "no file", "id": iid, "name": inst.name, "port": inst.port()})
    _cfg(s2, '[General]\nName = "From the file"\nPort = 31000\n')
    for label, meta in (("meta name wins", {"name": "From meta"}), ("empty meta name", {"name": ""}),
                        ("meta name is a number", {"name": 5}), ("meta without name", {"autostart": True})):
        s2.meta = meta
        rows.append({"case": label, "name": s2.name, "port": s2.port()})
    s2.meta = {}
    out = {"rows": rows}
    # has_authkey: the secret of its own name, or the flag in the meta
    cache = D.APP.secrets.cache
    keys = []
    for iid, flag in (("main", None), ("s2", None), ("s2", True), ("s2", 1), ("s2", False), ("s2", 0), ("s2", "")):
        for secrets in ({}, {"BEAMMP_AUTH_KEY": "(set)"}, {"BEAMMP_AUTH_KEY_S2": "made-up-key-1"},
                        {"BEAMMP_AUTH_KEY_S2": ""}, {"BEAMMP_AUTH_KEY": "(set)", "BEAMMP_AUTH_KEY_S2": "made-up-key-1"}):
            for k in [k for k in cache if k.startswith("BEAMMP_AUTH_KEY")]:
                del cache[k]
            cache.update(secrets)
            inst = w.inst(iid)
            inst.meta = {} if flag is None else {"has_authkey": flag}
            keys.append({"id": iid, "meta_flag": flag, "secrets": dict(secrets),
                         "has_authkey": inst.has_authkey()})
    out["has_authkey"] = keys
    for k in [k for k in cache if k.startswith("BEAMMP_AUTH_KEY")]:
        del cache[k]
    out["has_authkey_of_Main"] = D.Instance("Main", {}).has_authkey()
    return out


@GI.case("I-4")
def i4(w):
    """load_servers: which servers a servers.json gives, in which order, which are left out, what a reload does."""
    out = {}
    text = w.read_input("instance", "servers.json")
    _mkdirs("s2", "s3", "s5", "s6", "s7", "s8", "s9", "sa", "abcdefghijkl", "BAD", "waytoolongidentifier")

    # a) from nothing: main always first, a missing folder and a bad id are left out, the later entry wins
    D.INSTANCES.clear()
    _put(D.SERVERS_FILE, text)
    D.load_servers()
    out["fresh"] = {"order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()},
                    "types": sorted(set(type(v).__name__ for v in D.INSTANCES.values()))}

    # b) a reload over the four servers of the world: same objects, new metas, new folder in, missing out
    D.INSTANCES.clear()
    before = {}
    for iid in PLAIN_FOUR:
        before[iid] = D.INSTANCES[iid] = D.Instance(iid, {"stale": iid})
    _put(D.SERVERS_FILE, '{"servers": [{"id": "s4", "name": "Four renamed"}, {"id": "s2"}, {"id": "s5", "port_note": 1}]}')
    D.load_servers()
    out["reload"] = {"order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()},
                     "same_object_as_before": {k: D.INSTANCES[k] is before[k] for k in D.INSTANCES if k in before},
                     "gone": sorted(set(before) - set(D.INSTANCES))}

    # c) other shapes of the file: no servers key, a list on top, servers that is no list, an empty list, no file
    shapes = {}
    for label, data in (("servers is text", '{"servers": "nope"}'), ("list on top", '[{"id": "s2"}]'),
                        ("empty list", '{"servers": []}'), ("empty object", "{}"), ("json null", "null"),
                        ("with a byte order mark", '﻿{"servers": [{"id": "s2", "name": "Bom"}]}')):
        D.INSTANCES.clear()
        _put(D.SERVERS_FILE, data)
        D.load_servers()
        shapes[label] = {"order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()}}
    D.INSTANCES.clear()
    os.remove(D.SERVERS_FILE)
    D.load_servers()
    shapes["no file"] = {"order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()}}
    out["shapes"] = shapes

    # d) a damaged file: nothing running (main only; the file is kept as servers.damaged.json) and while running
    D.INSTANCES.clear()
    _put(D.SERVERS_FILE, '{"servers": [{"id": "s2", "name": "cut off')
    n = len(D.DAMAGED_JSON)
    D.load_servers()
    out["damaged_at_start"] = {"order": list(D.INSTANCES), "new_damaged_entries": [list(x) for x in D.DAMAGED_JSON[n:]],
                               "files": _names_in(os.path.dirname(D.SERVERS_FILE), "servers")}
    for k in ("main", "s2", "s3"):
        D.INSTANCES.setdefault(k, D.Instance(k, {"kept": k}))
    items0 = len(D.APP.notifier.items)
    _put(D.SERVERS_FILE, "{ this is not json")
    n = len(D.DAMAGED_JSON)
    D.load_servers()
    note = D.APP.notifier.items[0] if len(D.APP.notifier.items) > items0 else {}
    out["damaged_while_running"] = {
        "order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()},
        "new_damaged_entries": [list(x) for x in D.DAMAGED_JSON[n:]],
        "saved_again": _text(D.SERVERS_FILE), "files": _names_in(os.path.dirname(D.SERVERS_FILE), "servers"),
        "notification": {k: note.get(k) for k in ("kind", "title", "message", "level", "server", "server_name")}}

    # e) Docker: one container is one server: only main
    w.docker()
    D.INSTANCES.clear()
    _put(D.SERVERS_FILE, text)
    D.load_servers()
    out["docker"] = {"order": list(D.INSTANCES), "metas": {k: v.meta for k, v in D.INSTANCES.items()}}
    w.linux()

    # f) an id that is a number passes the id test and then fails: the product raises (pinned as it is)
    D.INSTANCES.clear()
    _put(D.SERVERS_FILE, '{"servers": [{"id": 5, "name": "numeric"}]}')
    try:
        D.load_servers()
        raised = None
    except Exception as e:                                          # noqa: BLE001 - only the kind is recorded
        raised = type(e).__name__
    out["numeric_id"] = {"raises": raised, "order_after": list(D.INSTANCES)}
    return out


@GI.case("I-5")
def i5(w):
    """save_servers and set_server_meta: the exact text of servers.json (LF), key order, sorting, no game key."""
    D.INSTANCES.clear()
    for iid, meta in (("s3", {"name": "Third"}), ("main", {}),
                      ("s2", {"id": "s2", "name": "Ünï Second", "autostart": True,
                              "limits": {"cpu_cores": 1.5, "ram_mb": 2048}}),
                      ("s5", {"game": "minecraft", "name": "Another game"}),
                      ("s10", {"reviewed": True, "has_authkey": True})):
        D.INSTANCES[iid] = D.Instance(iid, meta)
    out = {}
    damaged = os.path.join(os.path.dirname(D.SERVERS_FILE), "servers.damaged.json")
    if os.path.exists(damaged):                     # (an earlier test file may have left one)
        os.remove(damaged)
    D.save_servers()
    t1 = _text(D.SERVERS_FILE)
    out["saved"] = t1
    out["ids_in_file"] = [e["id"] for e in json.loads(t1)["servers"]]
    out["entries_with_a_game_key"] = [e["id"] for e in json.loads(t1)["servers"] if "game" in e]
    out["files"] = _names_in(os.path.dirname(D.SERVERS_FILE), "servers")
    D.set_server_meta("s2", name="Renamed", autostart=None, hint=31000)
    t2 = _text(D.SERVERS_FILE)
    out["after_set_server_meta"] = t2
    D.set_server_meta("ghost", x=1)
    out["unknown_id_writes_nothing"] = _text(D.SERVERS_FILE) == t2
    D.set_server_meta("main", reviewed=True)
    t4 = _text(D.SERVERS_FILE)
    out["main_gets_a_key"] = t4
    _mkdirs("s2", "s3", "s5", "s10")
    D.load_servers()
    D.save_servers()
    out["load_then_save_gives_the_same_text"] = _text(D.SERVERS_FILE) == t4
    out["order_after_load"] = list(D.INSTANCES)
    return out


# ============================================================================= group settings
@GS.case("S-1")
def s1(w):
    """DEFAULT_SETTINGS: every key and value."""
    return {"defaults": D.DEFAULT_SETTINGS, "count": len(D.DEFAULT_SETTINGS), "key_order": list(D.DEFAULT_SETTINGS)}


@GS.case("S-2")
def s2(w):
    return {"SECRET_NAMES": list(D.SECRET_NAMES), "WIN_SECRET_NAMES": list(D.WIN_SECRET_NAMES),
            "auth_key_pattern_of_extra_servers": sorted(set(
                D.Instance(i, {}).authkey_name for i in ("s2", "s3", "abcdefghijkl")))}


@GS.case("S-3")
def s3(w):
    """Settings.public() of the default settings (the world's) and what Settings() makes of a saved file."""
    pub = D.APP.settings.public()
    out = {"public_keys": sorted(pub), "public_equals_defaults": pub == D.DEFAULT_SETTINGS,
           "public_is_a_copy": pub is not D.APP.settings.data and pub["notify"] is not D.APP.settings.data["notify"]}
    saved = w.read_input("instance", "settings-file.json")
    w.windows()         # (Settings() reads an old Linux file when the saved one is empty: that file is of the host, not pinned)

    def loaded(text):
        _put(D.SETTINGS_FILE, text)
        n = len(D.DAMAGED_JSON)
        data = D.Settings().data
        return {"changed": {k: v for k, v in data.items() if v != D.DEFAULT_SETTINGS.get(k, "<not a default>")},
                "same_keys_as_defaults": sorted(data) == sorted(D.DEFAULT_SETTINGS),
                "damaged": [list(x) for x in D.DAMAGED_JSON[n:]]}
    out["from_file"] = loaded(saved)
    out["from_file_with_bom"] = loaded("﻿" + saved)
    out["from_damaged_file"] = loaded('{"port": 3199')
    return out


@GS.case("S-4")
def s4(w):
    return {"EXPORT_META_KEYS": list(D.EXPORT_META_KEYS), "EXPORT_SETTINGS_KEYS": list(D.EXPORT_SETTINGS_KEYS),
            "EXPORT_ALERT_KEYS": list(D.EXPORT_ALERT_KEYS),
            "every_export_setting_is_a_default": all(k in D.DEFAULT_SETTINGS for k in D.EXPORT_SETTINGS_KEYS)}


# ============================================================================= group texts
@GT.case("T-1")
def t1(w):
    """The state words ServerManager.status() gives on each branch, with fed process rows, systemctl and supervisor."""
    out = {}
    w.real_status()
    # ---- Windows: pid from the process look-up, "starting" from a recent launch or a launcher process
    w.windows()
    rows = {}
    w.patch(D, "win_server_pids", lambda max_age=3: rows)
    m = w.inst("main").server
    win = []

    def look(label, srv=m):
        st = srv.status()
        win.append({"case": label, "id": srv.inst.id, "status": st})
    look("nothing runs")
    rows["main"] = {"pid": 4242, "cpu_ns": 1, "mem": 2}
    look("running")
    w.t += 125
    look("running 125 s later")
    rows["main"] = {"pid": 4300}
    look("another pid, still counted from the first look")
    del rows["main"]
    m._launched = D.time.time()
    look("gone, but launched a moment ago")
    win.append({"case": "started_at was cleared", "value": m.started_at is None})
    m._launched = D.time.time() - 20
    look("gone, launched 20 s ago")
    launcher = os.path.join(os.environ["LOCALAPPDATA"], "BeamMP-EasyServer", "starting.main")
    for label, content, pids in (("launcher process is alive", "6001\n", {6001}), ("launcher file, process gone", "6001\n", set()),
                                 ("launcher file holds text", "x", {6001}), ("empty launcher file", "", {6001})):
        _put(launcher, content)
        D._WIN_PIDS["launchers"] = {"main": pids}
        look(label)
    os.remove(launcher)
    D._WIN_PIDS["launchers"] = {}
    rows["main"] = {"pid": 4242}
    look("the other server, s2, is not running", w.inst("s2").server)
    rows["s2"] = {}
    look("a row without a pid", w.inst("s2").server)
    out["windows"] = win

    # ---- Linux: systemctl show
    w.linux()
    box = {"out": "", "raises": None}

    def systemctl(argv, kw):
        if box["raises"] is not None:
            raise box["raises"]
        return {"stdout": box["out"]}
    w.on_run(["systemctl", "show"], fn=systemctl)
    props = "ActiveState=%s\nSubState=%s\nNRestarts=%s\nMainPID=%s\nActiveEnterTimestampMonotonic=0\nLoadState=loaded\n"
    lin = []
    for label, text in (
            ("active", props % ("active", "running", "0", "1234")),
            ("active, restarted twice", props % ("active", "running", "2", "1234")),
            ("inactive", props % ("inactive", "dead", "0", "0")),
            ("failed", props % ("failed", "failed", "3", "0")),
            ("activating", props % ("activating", "start", "0", "0")),
            ("deactivating", props % ("deactivating", "stop-sigterm", "0", "1234")),
            ("auto-restart", props % ("activating", "auto-restart", "5", "0")),
            ("auto-restart while active", props % ("active", "auto-restart", "1", "99")),
            ("a state that has no word of its own", props % ("reloading", "reload", "0", "7")),
            ("no output", ""),
            ("unit not found", "ActiveState=inactive\nSubState=dead\nLoadState=not-found\n"),
            ("empty numbers", "ActiveState=active\nSubState=running\nMainPID=\nNRestarts=\n"),
            ("a line with two equal signs", "garbage\nActiveState=failed=x\n")):
        box["out"] = text
        lin.append({"case": label, "status": w.inst("main").server.status()})
    for label, err in (("systemctl cannot start", OSError("no such program")),
                       ("systemctl takes too long", subprocess.TimeoutExpired(["systemctl"], 10))):
        box["raises"] = err
        lin.append({"case": label, "status": w.inst("main").server.status()})
    box["raises"], box["out"] = None, props % ("active", "running", "0", "1234")
    w.inst("s2").server.status()
    argvs = [c["argv"] for c in w.calls["run"]]
    out["linux"] = lin
    out["linux_command_for_main"] = argvs[0]
    out["linux_command_for_s2"] = argvs[-1]
    out["linux_command_count"] = len(argvs)

    # ---- Docker: the supervisor's entry
    w.docker()
    box2 = {"entry": None}
    w.fake("container_status", lambda iid: box2["entry"])
    dock = []
    ago = w.t - 100
    for label, entry in (
            ("no entry", None),
            ("running", {"state": "running", "pid": 4242, "started": ago, "restarts": 3}),
            ("running, started in the future", {"state": "running", "pid": 4242, "started": w.t + 500}),
            ("running without pid or start", {"state": "running"}),
            ("running with a negative pid", {"state": "running", "pid": -4, "started": ago}),
            ("running with a true pid", {"state": "running", "pid": True, "started": ago}),
            ("running with a text pid", {"state": "running", "pid": "4242", "started": ago}),
            ("stopped with a pid", {"state": "stopped", "pid": 4242, "started": ago, "restarts": 1}),
            ("starting", {"state": "starting"}),
            ("stopping", {"state": "stopping"}),
            ("restarting", {"state": "restarting", "restarts": 7}),
            ("failed", {"state": "failed", "restarts": 9}),
            ("a word it does not know", {"state": "sleeping"}),
            ("no state", {"pid": 4242}),
            ("state is a number", {"state": 5}),
            ("state in capitals", {"state": "RUNNING", "pid": 4242})):
        box2["entry"] = entry
        dock.append({"case": label, "entry": entry, "status": w.inst("main").server.status()})
    out["docker"] = dock
    return out


@GT.case("T-2")
def t2(w):
    """App.applied_note: the note after a config save, on each branch."""
    out = {}
    w.fake_status()
    w.windows()
    win = {}
    for state in ("running", "starting", "stopped", "restarting", "unknown"):
        w.states["main"] = {"state": state}
        win[state] = D.APP.applied_note()
    out["windows"] = win
    w.linux()
    lin = {}
    for state in ("running", "stopped", "failed"):
        w.states["main"] = {"state": state}
        lin[state] = D.APP.applied_note()
    out["linux"] = lin
    w.docker()
    w.states["main"] = {"state": "running"}
    out["docker"] = D.APP.applied_note()
    w.use("s2")
    w.windows()
    w.states["s2"] = {"state": "running"}
    out["windows, another server running"] = D.APP.applied_note()
    return out


@GT.case("T-3")
def t3(w):
    """authkey_note(was_running, has_key, waiting): all eight inputs, outside Docker and in Docker."""
    out = []
    for container in ("", "docker", "pterodactyl"):
        w.patch(D, "CONTAINER", container)
        for was in (False, True):
            for has in (False, True):
                for waiting in (False, True):
                    out.append({"container": container, "was_running": was, "has_key": has, "waiting": waiting,
                                "note": D.authkey_note(was, has, waiting)})
    w.patch(D, "CONTAINER", "")
    out.append({"container": "", "default_arguments": D.authkey_note(False)})
    w.patch(D, "CONTAINER", "docker")
    out.append({"container": "docker", "default_arguments": D.authkey_note(False)})
    return out


@GT.case("T-4")
def t4(w):
    """Handler.post_server_action: its answers (409 texts, 500 text) and what it asks ServerManager.action to do."""
    state = {"answer": {"ok": True, "msg": "fake"}}

    def action(srv, what):
        w.calls["action"].append([srv.inst.id, what])
        return dict(state["answer"])
    w.patch(D.ServerManager, "action", action)
    rows = []

    def run(label, body, meta=None, iid="main", answer=None):
        inst = w.use(iid)
        inst.meta.clear()
        inst.meta.update(meta or {})
        state["answer"] = answer or {"ok": True, "msg": "fake"}
        del w.calls["action"][:]
        rows.append({"case": label, "id": iid, "body": body, "meta_before": dict(inst.meta), "sent": _handler(body),
                     "action_calls": [list(c) for c in w.calls["action"]], "meta_after": dict(inst.meta)})
    moved = {"moved_to": {"host": "pi-garage", "ip": "192.0.2.20"}}
    run("start, not reviewed", {"action": "start"})
    run("start, reviewed", {"action": "start"}, {"reviewed": True})
    run("restart, not reviewed", {"action": "restart"})
    run("stop, not reviewed", {"action": "stop"})
    run("start, reviewed, moved away", {"action": "start"}, dict(moved, reviewed=True))
    run("start, reviewed, moved away, anyway", {"action": "start", "anyway": True}, dict(moved, reviewed=True))
    run("restart, moved away", {"action": "restart"}, moved)
    run("restart, moved away, anyway", {"action": "restart", "anyway": 1}, moved)
    run("stop, moved away", {"action": "stop"}, moved)
    run("start, moved away, address only", {"action": "start"}, {"reviewed": True, "moved_to": {"ip": "192.0.2.21"}})
    run("start, moved_to is no dict", {"action": "start"}, {"reviewed": True, "moved_to": "pi"})
    run("start of the second server, not reviewed", {"action": "start"}, iid="s2")
    run("start of the second server, reviewed", {"action": "start"}, {"reviewed": True}, iid="s2")
    run("the server says no, with a text", {"action": "restart"}, answer={"ok": False, "msg": "no key"})
    run("the server says no, without a text", {"action": "stop"}, answer={"ok": False})
    run("the server answer has no ok", {"action": "stop"}, answer={"msg": "x"})
    run("no action in the body", {}, {"reviewed": True})
    run("an action nobody knows", {"action": "explode"}, {"reviewed": True})
    # the real ServerManager.action refuses a word it does not know
    w.real_action()
    w.use("main")
    try:
        D.APP.server.action("explode")
        raised = None
    except Exception as e:                                          # noqa: BLE001
        raised = [type(e).__name__, str(e)]
    return {"rows": rows, "real_action_with_a_bad_word": raised}


UI_WORDS = ("BeamMP", "AuthKey", "keymaster", "EasyServerStats", "30814", "ServerConfig", "gridmap")
UI_AROUND = 60


def _ui_windows(path, word):
    """Every place a word stands in one source file: the text 60 characters around it, on its own line."""
    with open(path, "rb") as f:
        lines = f.read().decode("utf-8").replace("\r\n", "\n").split("\n")
    rx = re.compile(r"(?<!\d)30814(?!\d)" if word == "30814" else re.escape(word))
    out = []
    for line in lines:
        for m in rx.finditer(line):
            out.append(re.sub(r"\s+", " ", line[max(0, m.start() - UI_AROUND):m.end() + UI_AROUND]).strip())
    return out


@GT.case("T-5")
def t5(w):
    """The words of the page that name BeamMP and its files: every place in dashboard/ui/src/*.jsx and *.js."""
    src = os.path.join(golden.REPO, "dashboard", "ui", "src")
    files = sorted(glob.glob(os.path.join(src, "*.jsx")) + glob.glob(os.path.join(src, "*.js")))
    found, counts, per_file = {}, {}, {}
    for word in UI_WORDS:
        found[word] = {}
        for path in files:
            hits = _ui_windows(path, word)
            if hits:
                name = os.path.basename(path)
                found[word][name] = hits
                per_file.setdefault(name, {})[word] = len(hits)
        counts[word] = sum(len(v) for v in found[word].values())
    return {"words": list(UI_WORDS), "files_read": [os.path.basename(p) for p in files], "counts": counts,
            "counts_per_file": per_file, "places": found}


@GT.case("T-6")
def t6(w):
    """The sha256 of dashboard/webui.html with CR LF turned into LF (the page is built; R9 is the only step to change it)."""
    with open(os.path.join(golden.REPO, "dashboard", "webui.html"), "rb") as f:
        data = f.read().replace(b"\r\n", b"\n")
    return {"sha256_with_lf": hashlib.sha256(data).hexdigest(), "bytes_with_lf": len(data),
            "has_a_lone_cr": b"\r" in data}


# ============================================================================= the tests
class GoldenInstance(unittest.TestCase):
    def test_instance(self):
        golden.run_cases(self, GI)

    def test_settings(self):
        golden.run_cases(self, GS)

    def test_texts(self):
        golden.run_cases(self, GT)


if __name__ == "__main__":
    unittest.main()
