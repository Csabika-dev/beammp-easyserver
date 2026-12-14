"""Golden tests for the log hints (group "logs", G-1 to G-7) and the health checks (group "health", H-1 to H-7).
M1 step R0: they record what the product answers TODAY (EasyServer 1.27.0, BeamMP only), so that the coming rebuild
can prove that nothing changed for BeamMP users.

Every case gets a fresh golden world (tests/golden.py): four servers (main, s2, s3, s4), a frozen clock, no real
program, URL or network. The log is a fixed input (tests/golden/in/logs/Server.log, one line for each rule of
LOG_RULES, chat lines that hold rule words, unknown errors and warnings, keys and tokens that were made up).

The helpers below are only used in this file:
  _fixture, _put, _status, _zip, _quiet_log, _modwarn_state, _isolate, _events, _online, _health_answer, _keyed,
  _base, _two_mods."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import json  # noqa: E402
import platform  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402
from unittest import mock  # noqa: E402

import golden  # noqa: E402
from harness import D  # noqa: E402

GL = golden.Group("logs", min_cases=7, about="what the dashboard says about a Server.log: hints, groups, level tags, rules")
GH = golden.Group("health", min_cases=7, about="health_report, network_check, connection_doctor, diagnostic_report")


# ----------------------------------------------------------------------------- helpers (only in this file)
def _fixture(w):
    """The fixed Server.log (LF, one string)."""
    return w.read_input("logs", "Server.log")


def _put(w, inst, rel, text):
    """A text file in a server's folder (LF on every host)."""
    return w.write(os.path.join(inst.SERVER_DIR, *rel.split("/")), text)


def _status(w, **states):
    """ServerManager.status on the class answers these (server id -> state dict); servers not named are stopped."""
    w.fake_status()
    for iid, st in states.items():
        w.states[iid] = dict(st) if isinstance(st, dict) else {"state": st}


def _zip(path, files, mtime=None):
    """A zip file with the same bytes on every host (fixed time stamps, no compression). files: {name: text}."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name, text in sorted(files.items()):
            zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            z.writestr(zi, text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


QUIET_LOG = ("[2026/12/13 10:00:00.001] [INFO] BeamMP Server v3.4.1 starting\n"
             "[2026/12/13 10:00:00.002] [INFO] Reading ServerConfig.toml\n"
             "[2026/12/13 10:00:01.000] [INFO] Player Zed connected\n")


def _quiet_log(w, inst):
    _put(w, inst, "Server.log", QUIET_LOG)


def _modwarn_state(w):
    """A fresh read position of the broken-mod scan (a module global that earlier test files may have used)."""
    w.patch(D, "MODWARN_POS", {})


def _isolate(w):
    """State that the world does not reset and that an earlier test file may have left behind: the dashboard's notes
    (backup results, the beamng.com cache), what UPnP last told about the router, the Mac installer's host.json, the
    read position of the broken-mod scan. Every case that asks the health checks starts without them."""
    w.patch(D.APP, "state", {})
    w.patch(D.APP, "upnp_state", None)
    w.patch(D, "on_mac", lambda: False)
    _modwarn_state(w)


def _events(w, inst, rows):
    """events.log of the plugin: one JSON object per line."""
    _put(w, inst, "Resources/Server/EasyServerStats/events.log", "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))


def _online(w, inst, players):
    _put(w, inst, "Resources/Server/EasyServerStats/online.json", json.dumps({"t": w.t, "players": players}))


def _health_answer(r):
    """The checks of a health_report answer: the same keys the page reads."""
    return {"server": r["server"], "overall": r["overall"], "deep": r["deep"], "failed": r["failed"],
            "warned": r["warned"], "t": r["t"],
            "checks": [[c["id"], c["state"], c["title"], c["detail"], c["fix"], c["go"]] for c in r["checks"]]}


def _keyed(w, name="BEAMMP_AUTH_KEY"):
    w.secret(name, "(set)")


# ============================================================================= group logs
@GL.case("G-1")
def g1(w):
    """explain_line for every line of the fixed log, and for odd lines."""
    lines = D.plugin_lines(_fixture(w))
    per_line = [[i + 1, line, D.explain_line(line)] for i, line in enumerate(lines)]
    long_pad = "x" * 400
    odd = [
        "",
        "   ",
        "no tag at all but a segmentation fault",
        "[ERROR] a bare error with no time stamp",
        "[FATAL] a bare fatal line",
        "[WARNING] spelled out",
        "[WARN] a bare warning",
        "[INFO] NO AUTHKEY IN CAPITAL LETTERS",
        "[chat] (1) <Eve> segmentation fault in lower case chat tag",
        "[2026/12/13 10:00:00.000] [CHAT] (1) <Eve> [WARN] I typed a warning",
        "[2026/12/13 10:00:00.000] [INFO] " + long_pad + " no authkey after the 400th character",
        "[2026/12/13 10:00:00.000] [INFO] no authkey at the start " + long_pad,
        "[2026/12/13 10:00:00.000] [ERROR] proxy and ssl and authkey invalid in one line (first rule wins)",
        "[2026/12/13 10:00:00.000] [INFO] Player Bessl joined (the word ssl inside a name)",
        "[2026/12/13 10:00:00.000] [INFO] disk is full on the other computer",
        "[2026/12/13 10:00:00.000] [INFO] the server is full and a timed out connection",
        "[2026/12/13 10:00:00.000] [INFO] maxplayers reached",
        "[2026/12/13 10:00:00.000] [WARN] heartbeat failed",
        "[2026/12/13 10:00:00.000] [WARN] failed to send the heartbeat",
        "[2026/12/13 10:00:00.000] [INFO] too many vehicles for Carl",
        "[2026/12/13 10:00:00.000] [INFO] update available",
        "[2026/12/13 10:00:00.000] [INFO] outdated server",
        "[2026/12/13 10:00:00.000] [ERROR] 7zip crc check failed in a mod",
        "[2026/12/13 10:00:00.000] [ERROR] failed to read levels/x/info.json from car.zip",
        "[2026/12/13 10:00:00.000] [LUA] [WARN] a plugin said stack traceback",
    ]
    return {"fixture_lines": per_line, "odd_lines": [[line, D.explain_line(line)] for line in odd]}


@GL.case("G-2")
def g2(w):
    """explain_log: the groups of the fixed log (counts, first and last time, example line), and the limits."""
    text = _fixture(w)
    out = {"fixture": D.explain_log(text)}
    out["fixture_twice"] = [[g["id"], g["count"], g["first"], g["last"], g["line_no"]] for g in D.explain_log(text + text)]
    out["fixture_crlf"] = D.explain_log(text.replace("\n", "\r\n")) == out["fixture"]
    out["empty"] = D.explain_log("")
    out["only_chat"] = D.explain_log("[2026/12/13 10:00:00.000] [CHAT] (3) <Eve> no authkey\n")
    out["no_final_newline"] = [[g["id"], g["count"], g["line_no"]] for g in D.explain_log("[ERROR] No AuthKey\n[WARN] odd")]
    out["no_time_stamp"] = [[g["id"], g["first"], g["last"]] for g in D.explain_log("[ERROR] No AuthKey\n[ERROR] No AuthKey")]
    out["example_is_redacted"] = D.explain_log(
        "[2026/12/13 10:00:00.000] [ERROR] AuthKey invalid: 0f8fad5b-d9cb-469f-a165-70867728950e\n")[0]["example"]
    out["example_is_cut"] = len(D.explain_log("[ERROR] No AuthKey " + "y" * 600)[0]["example"])
    # budget: below zero the clock is always over at line 0, so the first line already stops the reading
    out["budget_over_at_once"] = D.explain_log(text, budget=-1)
    # a clock that moves one second at every look: lines are checked at 0, 256, 512 ... so it stops at line 1024
    ticks = iter(range(1, 1000))
    w.patch(D, "time", types.SimpleNamespace(monotonic=lambda: float(next(ticks))))
    many = "".join("[2026/12/13 10:00:00.000] [WARN] Something small and odd %d\n" % i for i in range(1500))
    part = D.explain_log(many, budget=4.0)
    out["budget_runs_out_at_1024"] = [[g["id"], g["count"], g["line_no"]] for g in part]
    return out


@GL.case("G-3")
def g3(w):
    """tail_log: the redacted lines and the hints, for the selected server only."""
    main, s2 = w.inst("main"), w.inst("s2")
    text = _fixture(w)
    out = {"missing_log": D.tail_log()}
    w.write(main.SERVER_LOG, "")
    out["empty_log"] = D.tail_log()
    w.write(main.SERVER_LOG, text)
    lines, hints = D.tail_log()
    out["main_all"] = {"lines": lines, "hints": hints}
    out["main_last_10"] = D.tail_log(10)
    out["main_last_1"] = D.tail_log(1)
    z_lines, z_hints = D.tail_log(0)
    out["last_0_gives_everything"] = {"same_lines": z_lines == lines, "same_hints": z_hints == hints, "count": len(z_lines)}
    # the same text with CR LF line ends (a log written on Windows): the same answer
    with open(main.SERVER_LOG, "wb") as f:
        f.write(text.replace("\n", "\r\n").encode("utf-8"))
    crlf = D.tail_log()
    out["crlf_same_as_lf"] = [crlf[0] == lines, crlf[1] == hints]
    # no final line feed, odd bytes (a broken UTF-8 byte is shown as the replacement character)
    with open(main.SERVER_LOG, "wb") as f:
        f.write(b"[2026/12/13 10:00:00.000] [ERROR] No AuthKey\n[2026/12/13 10:00:01.000] [INFO] bad byte \xff\xfe here")
    out["odd_bytes_no_final_newline"] = D.tail_log()
    # another server: its own log
    _put(w, s2, "Server.log", "[2026/12/13 11:00:00.000] [FATAL] Segmentation fault (core dumped)\n"
                              "[2026/12/13 11:00:01.000] [INFO] Player Kim left from 8.8.4.4\n")
    w.use("s2")
    out["s2"] = D.tail_log()
    w.use("s3")
    out["s3_no_log"] = D.tail_log()
    w.use("main")
    # a log over 256 KB: only the newest 256 KB is read and the cut first line is dropped
    head = b"[2026/12/13 10:00:00.000] [CHAT] (3) <Eve> [ERROR] No AuthKey"
    fixed = text.encode("utf-8")
    pad_len = 80 + (262144 - len(fixed) - 45) % 80        # so the 256 KB window cuts a filler line after 35 bytes
    pad = b"[2026/12/13 10:00:00.000] [INFO] " + b"p" * (pad_len - 34) + b"\n"
    filler = b"".join(head.ljust(74) + b" %04d\n" % (i % 10000) for i in range(4000))
    with open(main.SERVER_LOG, "wb") as f:
        f.write(filler + pad + fixed)
    big_lines, big_hints = D.tail_log(100000)
    out["over_256kb"] = {"pad_length": len(pad), "file_size": len(filler) + len(pad) + len(fixed),
                         "line_count": len(big_lines), "first_3": big_lines[:3], "last_2": big_lines[-2:],
                         "hint_ids": [h["title"] for h in big_hints], "hint_count": len(big_hints),
                         "first_hint_line": big_hints[0]["line"]}
    out["over_256kb_last_60"] = [len(D.tail_log(60)[0]), D.tail_log(60)[0][:2]]
    # exactly 256 KB: nothing is cut, the first line stays
    exact = (b"[2026/12/13 10:00:00.000] [ERROR] No AuthKey\n").ljust(262144 - 1, b"q") + b"\n"
    with open(main.SERVER_LOG, "wb") as f:
        f.write(exact)
    e_lines, e_hints = D.tail_log(5)
    out["exactly_256kb"] = {"size": len(exact), "count": len(e_lines), "first": e_lines[0][:60], "hints": len(e_hints)}
    return out


@GL.case("G-4")
def g4(w):
    """log_level for many tags, and the mod-warning rule (_modwarn_rule) that reads the same tag."""
    lines = [
        "[2026/12/13 10:00:00.001] [INFO] normal",
        "[2026/12/13 10:00:00.001] [WARN] warning",
        "[2026/12/13 10:00:00.001] [WARNING] warning, spelled out",
        "[2026/12/13 10:00:00.001] [ERROR] error",
        "[2026/12/13 10:00:00.001] [FATAL] fatal",
        "[2026/12/13 10:00:00.001] [DEBUG] debug",
        "[2026/12/13 10:00:00.001] [LUA] [ERROR] a plugin's error: first tag is LUA",
        "[2026/12/13 10:00:00.001] [LUA ERROR] one tag with a space",
        "[2026/12/13 10:00:00.001] [LUA_ERROR] with an underscore",
        "[2026/12/13 10:00:00.001] [CHAT] (0) <Eve> [ERROR] typed by a player",
        "[13/12/26 10:00:00.001] [error] lower case and another time format",
        "[ERROR] no time stamp at all",
        "[info]no space after the tag",
        "[ERROR]",
        "[]",
        "[] [ERROR] an empty first tag",
        "[2026/12/13 10:00:00.001]",
        "[10:00:00] [ERROR] a time with a colon only",
        "[12/13] [WARN] a date with a slash only",
        "[v3] [INFO] a digit but no colon or slash",
        "[1:2] [2:3] [ERROR] two time-like tags: only the first is skipped",
        "[" + "x" * 41 + "] [ERROR] a first tag over 40 characters",
        "[" + "y" * 40 + "] [ERROR] a first tag of exactly 40 characters",
        "[a] [b] [c] [d] [ERROR] the fifth tag is never read",
        "[2026/12/13 10:00:00.001] [a] [b] [c] [ERROR] four tags after the time",
        "  [ERROR] leading spaces",
        "plain text [ERROR] with the tag later",
        "",
        "[ Error ] spaces inside the tag",
        "[2026/12/13 10:00:00.001] [ÁRVÍZ] [ERROR] unicode in a tag",
    ]
    out = {"levels": [[line, D.log_level(line)] for line in lines]}
    mod_lines = [
        "[13/12/26 10:00:00.001] [ERROR] Client mod broken.zip failed to open",
        "[13/12/26 10:00:00.001] [ERROR] not a valid zip: broken.zip",
        "[13/12/26 10:00:00.001] [WARN] broken.zip is odd",
        "[13/12/26 10:00:00.001] [WARNING] broken.zip is odd",
        "[13/12/26 10:00:00.001] [FATAL] corrupt broken.zip",
        "[13/12/26 10:00:00.001] [INFO] corrupt broken.zip",
        "[13/12/26 10:00:00.001] [LUA] [ERROR] corrupt broken.zip",
        "[13/12/26 10:00:00.001] [CHAT] (1) <Eve> [ERROR] corrupt broken.zip",
        "[13/12/26 10:00:00.001] [DEBUG] corrupt broken.zip",
        "no tag, corrupt broken.zip",
    ]
    out["modwarn_rule"] = [[line, D._modwarn_rule(line)] for line in mod_lines]
    out["constants"] = {"LUA_ERROR_LEVELS": list(D.LUA_ERROR_LEVELS), "LOG_LINE_MAX": D.LOG_LINE_MAX,
                        "MODWARN_LOG_MIN": D.MODWARN_LOG_MIN}
    return out


@GL.case("G-5")
def g5(w):
    """LOG_RULES and MODLOG_RULES: the whole lists, in order (a later rule never wins over an earlier one)."""
    rules = [list(r) for r in D.LOG_RULES]
    mod_rules = [[r[0], list(r[1]), r[2].pattern if r[2] is not None else None, r[3]] for r in D.MODLOG_RULES]
    return {"count": len(rules), "ids": [r[0] for r in rules], "titles": [r[3] for r in rules],
            "levels": sorted({r[2] for r in rules}), "rules": rules, "modlog_rules": mod_rules,
            "rule_regex_keys": sorted(D._LOG_RULE_RX)}


# real texts of BeamMP-Server 3.9 (read from its public source), one for each kind of line; names, files and reasons made up
REAL_TEXTS = (
    "[INFO] BeamMP Server v3.9.3",
    "[INFO] ALL SYSTEMS STARTED SUCCESSFULLY, EVERYTHING IS OKAY",
    "[INFO] Eve is now synced!",
    "[INFO] Eve Connection Terminated",
    "[INFO] Client kicked: Server full!",
    "[INFO] Client kicked: Outdated version, launcher version >=99.7.0 required to join!",
    "[ERROR] Backend REFUSED the auth key. Reason: made up",
    "[ERROR] bind() failed: made up",
    "[ERROR] POST to backend.example.com failed: made up",
    "[ERROR] Curl error: made up",
    "[ERROR] Client tried to connect with version '1.0', but only versions >= 2.0 are allowed",
    "[ERROR] Invalid code got in Identify: 'G'",
    "[ERROR] Sha256 hashing of 'car.zip' failed: made up",
    "[WARN] Backend failed to respond to a heartbeat. made up",
    "[WARN] \x1b[33;1mNEW VERSION IS OUT! made up\x1b[0m",
    "[WARN] 'car.zip' is not a ZIP file and will be ignored",
    "[WARN] File /car.zip could not be accessed!",
    # what a player typed: the rules must not read it as a message of the server
    "[CHAT] (0) <Eve>  no authkey",
    "[CHAT] (0) <Eve>  [ERROR] hi",
    "[CHAT] <Server> (to everyone) [Racer] Eve: [ERROR] hi",
    # plugins: print, Lua's own errors and warnings, and Util.LogInfo, LogWarn and LogError (the plugin's name comes first)
    "[LUA] EasyServerStats: recording player statistics for the dashboard\t",
    "[LUA] [Cobalt] Error: made up\t",
    "[LUA ERROR] onInit: made up",
    "[LUA WARN] made up",
    "[MyPlugin] [INFO] attempt to index a nil value",
    "[MyPlugin] [WARN] made up",
    "[MyPlugin] [ERROR] made up",
)
# lines that only Debug writes, and lines without a time stamp
MORE_LINES = (
    "[14/12/26 20:05:03.123] [INFO] BeamMP Server v3.9.3",
    "[14/12/26 20:05:03.123] TCPServer [DEBUG] Name -> Eve, Guest -> 0, Roles -> USER",
    "[14/12/26 20:05:03.123] LuaEngine [EVENT] onPlayerJoin",
    "[14/12/26 20:05:03.123] Lua:MyPlugin [LUA ERROR] onInit: made up",
    "[14/12/26 20:05:03.123] Lua:MyPlugin [MyPlugin] [DEBUG] made up",
    '[14/12/26 20:05:03.123] (0) "Eve" [INFO] Eve Connection Terminated',
    '[14/12/26 20:05:03.123] (0) "[ERROR]" [INFO] a player\'s name that looks like a tag',
    "[14/12/26 20:05:03.123] Main(Waiting) [WARN] made up",
    "> say no authkey",
    "Error: Unknown command: 'x'. Type 'help' to see a list of valid commands.",
    "\tno file 'Resources/Server/MyPlugin/x.lua'",
)


@GL.case("G-6")
def g6(w):
    """log_level and explain_line for lines as BeamMP really writes them: with Debug off, with Debug on (a word stands
    between the time stamp and the tag) and from plugins. Today's answers, also the wrong ones: with Debug on a chat
    line is not known as chat, and some real errors have no rule of their own."""
    def said(line):
        x = D.explain_line(line)
        return {"line": line, "level": D.log_level(line), "explained": x and [x["id"], x["level"], x["title"]]}
    return {"debug_off": [said("[14/12/26 20:05:03] " + x) for x in REAL_TEXTS],
            "debug_on": [said("[14/12/26 20:05:03.123] TCPServer " + x) for x in REAL_TEXTS],
            "more": [said(x) for x in MORE_LINES]}


@GL.case("G-7")
def g7(w):
    """The two routes of the Logs page, called as plain functions: how many lines get_logs gives (50 to 2000, else 300),
    and get_logs_explain with no log, with a small one and with one over 4 MB (only the newest 4 MB are read)."""
    main, out = w.inst("main"), {}
    w.patch(D.time, "monotonic", lambda: 0.0)               # explain_log's 4 seconds never end, also on a slow computer

    def ask(route, **q):
        page = D._Capture()
        route(page, q)
        return page.result

    def logs(**q):
        code, body = ask(D.Handler.get_logs, **q)
        lines = body["lines"]
        return {"code": code, "keys": sorted(body), "count": len(lines), "first": lines[:1], "last": lines[-1:],
                "hints": [h["title"] for h in body["hints"]]}
    out["no_log"] = {"logs": logs(lines="10"), "explain": ask(D.Handler.get_logs_explain)}
    # 2600 short lines (under the 256 KB that tail_log reads); four of them give a hint, each for one more limit
    lines = ["[14/12/26 20:05:03] [INFO] line %04d" % i for i in range(1, 2601)]
    for back, text in ((2400, "[LUA ERROR] onInit: made up"), (1500, "[ERROR] bind() failed: made up"),
                       (200, "[WARN] Curl error: made up"), (30, "[ERROR] no space left on device")):
        lines[-back] = "[14/12/26 20:05:03] " + text
    w.write(main.SERVER_LOG, "\n".join(lines) + "\n")
    for n in ("10", "120", "99999", "abc", "", "-5"):
        out["lines=" + n] = logs(lines=n)
    out["lines not said"] = logs()
    out["explain, a small log"] = ask(D.Handler.get_logs_explain)
    # over 4 MB: the window begins in the middle of a chat line. What is left of that line counts as a line (an old
    # fault, tail_log drops it), so this pins the place to the byte
    window = 4 * 1024 * 1024
    early = b"[14/12/26 20:05:03] [FATAL] Segmentation fault (core dumped)\n[14/12/26 20:05:03] [CHAT] (0) <Eve>  "
    cut = b"[ERROR] No AuthKey\n"
    end = b"[14/12/26 20:05:05] [WARN] made up\n"
    head = b"[14/12/26 20:05:04] [INFO] "
    count, rest = divmod(window - len(cut) - len(end), 4096)
    filler = (head.ljust(4095, b"p") + b"\n") * (count - 1) + head.ljust(4095 + rest, b"p") + b"\n"
    with open(main.SERVER_LOG, "wb") as f:
        f.write(early + cut + filler + end)
    out["explain, over 4 MB"] = {"in the window": len(cut + filler + end) == window, "file": len(early) + window,
                                 "answer": ask(D.Handler.get_logs_explain)}
    return out


# ============================================================================= group health
def _base(w, running=True, key=True, uptime=3725, log=QUIET_LOG, players=("Alice", "Bob"), inst=None):
    """The usual scene for the selected server: status, key, plugin report, log."""
    _isolate(w)
    inst = inst or w.inst("main")
    _status(w, **{inst.id: {"state": "running" if running else "stopped", "pid": 4242 if running else 0,
                            "uptime": uptime if running else 0}})
    if key:
        _keyed(w, inst.authkey_name)
    if log is not None:
        _put(w, inst, "Server.log", log)
    if players is not None:
        _online(w, inst, list(players))
    w.use(inst.id)
    return inst


def _two_mods(w, inst):
    """Two enabled mods (a map and a car) and one switched off, the same bytes on every host."""
    t = w.t - 86400
    _zip(os.path.join(inst.CLIENT_DIR, "mymap.zip"), {"levels/mymap/info.json": "{}", "levels/mymap/main.level.json": "{}"}, t)
    _zip(os.path.join(inst.CLIENT_DIR, "mycar.zip"), {"vehicles/mycar/info.json": "{}"}, t)
    _zip(os.path.join(inst.DISABLED_DIR, "old.zip"), {"vehicles/old/info.json": "{}"}, t)


@GH.case("H-1")
def h1(w):
    """health_report for a running server with a key: the checks (id, state, title, detail, fix, go)."""
    out = {}
    main = _base(w)
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    w.setting("backup_on", True)
    w.setting("backup_copy", "a copy kept elsewhere")
    w.setting("upload_mbit", 20)
    _two_mods(w, main)
    out["everything_fine"] = _health_answer(D.health_report())
    out["calls_in_a_fine_run"] = {"tcp_open": len(w.calls["tcp_open"]), "listening": list(w.calls["listening"]),
                                  "public_ip": len(w.calls["public_ip"])}
    out["stored_for_feedback"] = sorted(D.HEALTH_LAST)
    out["same_answer_stored"] = D.HEALTH_LAST["main"]["overall"]
    # the port is open, but the router test fails: the page asks for a Full check
    w.fake("tcp_open", False)
    out["not_confirmed_from_outside"] = _health_answer(D.health_report())
    # Full check: the server list says it is there (a public server needs Private = false)
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("Private = true", "Private = false"))
    w.fake("server_list_lookup", {"listed": True, "players": 2, "maxplayers": 8, "name": "Golden main"})
    out["deep_listed"] = _health_answer(D.health_report(deep=True))
    w.fake("server_list_lookup", {"listed": False})
    out["deep_not_listed"] = _health_answer(D.health_report(deep=True))
    w.fake("server_list_lookup", lambda ip, port: (_ for _ in ()).throw(OSError("no list")))
    out["deep_lookup_fails"] = _health_answer(D.health_report(deep=True))
    out["server_list_asked"] = list(w.calls["server_list_lookup"])
    # Full check without a public address: nothing to look up
    w.fake("public_ip", None)
    out["deep_without_public_ip"] = _health_answer(D.health_report(deep=True))
    # the log of the fixed input: two Lua errors make the plugin check yellow
    w.fake("public_ip", "203.0.113.7")
    w.fake("tcp_open", True)
    _put(w, main, "Server.log", _fixture(w))
    out["lua_errors_in_the_log"] = _health_answer(D.health_report())
    # the plugin is loaded but the server reports nothing
    _quiet_log(w, main)
    os.remove(os.path.join(main.STATS_DIR, "online.json"))
    out["plugin_silent"] = _health_answer(D.health_report())
    # a report two minutes old is still fresh, three minutes is not
    _put(w, main, "Resources/Server/EasyServerStats/online.json", json.dumps({"t": w.t - 119, "players": []}))
    out["plugin_report_119_s_old"] = [c[1] for c in _health_answer(D.health_report())["checks"] if c[0] == "plugin"]
    _put(w, main, "Resources/Server/EasyServerStats/online.json", json.dumps({"t": w.t - 120, "players": []}))
    out["plugin_report_120_s_old"] = [c[1] for c in _health_answer(D.health_report())["checks"] if c[0] == "plugin"]
    # a time in the future is not trusted
    _put(w, main, "Resources/Server/EasyServerStats/online.json", json.dumps({"t": w.t + 500, "players": []}))
    out["plugin_report_from_the_future"] = [c[1] for c in _health_answer(D.health_report())["checks"] if c[0] == "plugin"]
    # uptime shown in words; a running server with no uptime
    for name, up in (("uptime_none", 0), ("uptime_59_s", 59), ("uptime_1_day", 90000)):
        _status(w, main={"state": "running", "pid": 4242, "uptime": up})
        out[name] = [c[3] for c in _health_answer(D.health_report())["checks"] if c[0] == "process"]
    return out


@GH.case("H-2")
def h2(w):
    """health_report for a stopped server without a key, and the other states and servers."""
    out = {}
    main = _base(w, running=False, key=False, log=None, players=None)
    out["stopped_no_key"] = _health_answer(D.health_report())
    out["calls_when_stopped"] = {"listening": len(w.calls["listening"]), "tcp_open": len(w.calls["tcp_open"]),
                                 "public_ip": len(w.calls["public_ip"]), "sys_mem": len(w.calls["sys_mem"])}
    out["authkey_texts"] = [D.AUTHKEY_MISSING, D.AUTHKEY_GET]
    for state in ("failed", "unknown", "starting", "restarting", "stopping"):
        _status(w, main={"state": state, "pid": 0, "uptime": 0})
        out["state_" + state] = [[c[0], c[1], c[3]] for c in _health_answer(D.health_report())["checks"] if c[0] in ("process", "plugin")]
    # the key is only in servers.json's meta (a server moved here): it counts as set
    _status(w, main="stopped")
    main.meta["has_authkey"] = True
    out["key_known_from_meta"] = [c[1:4] for c in _health_answer(D.health_report())["checks"] if c[0] == "authkey"]
    main.meta.pop("has_authkey")
    # no internet: no BeamMP services line; the backend is down
    w.fake("internet_ok", False)
    out["no_internet"] = _health_answer(D.health_report())
    w.fake("internet_ok", True)
    w.fake("beammp_backend_ok", False)
    out["backend_down"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ("internet", "backend")]
    w.fake("beammp_backend_ok", True)
    # the plugin file is gone
    os.remove(os.path.join(main.STATS_DIR, "main.lua"))       # (the world puts the plugin file back)
    out["plugin_missing"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "plugin"]
    # a broken ServerConfig.toml: four problems, the answer names three of them
    _put(w, main, "ServerConfig.toml", '[General]\nName = 5\nPort = "x"\nMaxPlayers = 100000\nMaxCars = -1\nMap = "nowhere"\n'
                                       'AuthKey = "not-a-real-key"\n')
    out["broken_config"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "config"]
    _put(w, main, "ServerConfig.toml", '[General]\nPort = 31000\n')
    out["config_port_of_s2"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ("config", "port")]
    os.remove(main.CONFIG)
    out["config_file_missing"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "config"]
    # the other servers: their own name, port (s3 has none: 30814 is used) and checks
    for iid in ("s2", "s3", "s4"):
        inst = w.inst(iid)
        _status(w, **{iid: {"state": "running", "pid": 4300, "uptime": 120}})
        if iid == "s2":
            _keyed(w, inst.authkey_name)
        w.use(iid)
        w.fake("listening", (True, False))
        r = D.health_report()
        out["server_" + iid] = _health_answer(r)
    out["stored_for_feedback"] = sorted(D.HEALTH_LAST)
    w.use("main")
    return out


@GH.case("H-3")
def h3(w):
    """network_check: open and closed ports, running and stopped, the public list, and both branches of the firewall line."""
    out = {}
    main = w.inst("main")
    w.windows()                 # the same branch on every host; the Linux and Docker branches come below
    _isolate(w)
    cfg = lambda: D.toml_parse(D.APP.read_config_text())[0]          # noqa: E731
    w.patch(D, "control_cached", lambda action, ttl, timeout=20: {"ok": True, "data": "Status: active\n22/tcp ALLOW\n30814 ALLOW"}
            if action == "firewall-status" else {"ok": True})

    def run(status, deep=False, tag=None):
        st = status if isinstance(status, dict) else {"state": status}
        return D.network_check(cfg(), st, deep)

    out["running_open"] = None
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    out["running_open"] = run("running")
    w.fake("tcp_open", False)
    out["running_open_not_reachable"] = run("running")
    w.fake("listening", (True, False))
    out["running_tcp_only"] = run("running")
    w.fake("listening", (False, False))
    out["running_but_not_listening"] = run("running")
    out["stopped_port_free"] = run("stopped")
    w.fake("listening", (False, True))
    out["stopped_port_taken_udp"] = run("stopped")
    w.fake("listening", (True, True))
    out["unknown_state_but_answers"] = run("unknown")
    w.fake("listening", (False, False))
    out["unknown_state_silent"] = run("unknown")
    # no public IP
    w.fake("public_ip", None)
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    out["no_public_ip"] = run("running")
    w.fake("public_ip", "203.0.113.7")
    # the public server list, Full check
    w.fake("tcp_open", True)
    w.fake("server_list_lookup", {"listed": True, "players": 3, "maxplayers": 8, "name": "Golden main"})
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("Private = true", "Private = false"))
    out["deep_listed"] = run("running", True)
    w.fake("server_list_lookup", {"listed": False})
    out["deep_not_listed"] = run("running", True)
    w.fake("server_list_lookup", lambda ip, port: (_ for _ in ()).throw(OSError("no list")))
    out["deep_list_broken"] = run("running", True)
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"])
    out["deep_private"] = run("running", True)
    # CGNAT address of the provider, router views (UPnP state) and the tips
    w.fake("public_ip", "100.64.3.4")
    out["public_ip_in_cgnat_range"] = run("running")
    # (the fake public address 203.0.113.7 is a documentation address, so the "same" and "different" cases use
    # two ordinary public ones; nothing connects there)
    w.fake("public_ip", "93.184.216.34")
    for name, wan in (("router_cgnat", "100.64.1.2"), ("router_double_nat", "192.168.0.2"), ("router_mismatch", "8.8.4.4"),
                      ("router_same", "93.184.216.34"), ("router_unconnected", "0.0.0.0"), ("router_no_address", "")):
        w.patch(D.APP, "upnp_state", {"external_ip": wan, "error": None})
        out[name] = run("running")
    w.fake("public_ip", "203.0.113.7")
    w.patch(D.APP, "upnp_state", None)
    # reach_ok: a good quick test is noted for this server
    out["reach_ok_noted"] = sorted((D.APP.state.get("reach_ok") or {}))
    # the branches: Linux (firewall line), Windows (none), Docker (no home address, the container tip)
    w.linux()
    out["linux_branch"] = run("running")
    w.windows()
    out["windows_branch"] = run("running")
    w.docker()
    out["docker_branch_open"] = run("running")
    w.fake("tcp_open", False)
    out["docker_branch_closed"] = run("running")
    # a tunnel and a relay: the home address is never shown
    w.linux()
    w.fake("tcp_open", True)
    w.patch(D, "public_addr", lambda host: "198.51.100.20")
    w.setting("tunnel_on", True)
    w.setting("tunnel_key_set", True)
    w.setting("tunnel_addrs", {"main": "abc.gl.at.ply.gg:12345"})
    out["tunnel"] = run("running")
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("Private = true", "Private = false"))
    w.fake("server_list_lookup", {"listed": True, "players": 1, "maxplayers": 8, "name": "Golden main"})
    out["tunnel_public_server_leaks_home_address"] = run("running", True)
    w.fake("server_list_lookup", {"listed": False})
    out["tunnel_public_server_not_listed"] = run("running", True)
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"])
    w.setting("tunnel_on", False)
    w.setting("relay_enabled", True)
    w.setting("relay_host", "relay.example.net")
    w.setting("relay_ports", {"main": 31234})
    out["relay"] = run("running")
    w.fake("tcp_open", lambda host, port, timeout=3.0: port == 31234)
    out["relay_answers_home_closed"] = run("running")
    w.fake("listening", (False, False))
    out["relay_stopped"] = run("stopped")
    w.fake("listening", (True, True))
    # another server (s4 on 31010) and an IPv6 relay host
    w.setting("relay_host", "2001:db8::5")
    out["relay_ipv6"] = run("running")
    w.use("s4")
    out["s4_relay_without_own_port"] = D.network_check(D.toml_parse(D.APP.read_config_text())[0], {"state": "running"}, False)
    return out


@GH.case("H-4")
def h4(w):
    """connection_doctor for a made-up player: every finding (state, title, text)."""
    out = {}
    main = _base(w, log=_fixture(w), players=("Alice",))
    w.fake("tcp_open", False)

    def doctor(name="Zed", **kw):
        r = D.connection_doctor(name)
        return [[f["state"], f["title"], f["text"]] for f in r["findings"]]

    t = w.t
    out["no_name"] = doctor("")
    out["nobody_saw_zed"] = doctor("Zed")
    _events(w, main, [{"t": t - 7200, "ev": "join", "name": "Zed"}, {"t": t - 600, "ev": "leave", "name": "Zed"}])
    out["zed_joined_before"] = doctor("zed")
    for why in ("banned", "name", "guest", "per_ip", "maintenance", "joinflood", "full", "reserved_full", "something_new", ""):
        _events(w, main, [{"t": t - 3000, "ev": "refused", "name": "Zed", "why": why}])
        out["refused_" + (why or "empty")] = doctor("Zed")[0]
    _events(w, main, [{"t": t - 90000, "ev": "denied", "name": "Zed"}])
    out["denied_not_on_allowlist"] = doctor("ZED")[0]
    _events(w, main, [{"t": t - 9 * 86400, "ev": "refused", "name": "Zed", "why": "banned"}])
    out["refused_8_days_ago_is_forgotten"] = doctor("Zed")[0]
    # lines of the log that name the player; a name with odd characters is cleaned
    out["player_in_the_log"] = doctor("Eve")
    out["odd_name_is_cleaned"] = doctor("<@everyone> Eve\n[x]")
    out["long_name_is_cut"] = doctor("A" * 60)[0]
    # the server is stopped, full, and in maintenance
    _status(w, main="stopped")
    out["stopped"] = doctor("Zed")[0]
    _status(w, main={"state": "running", "pid": 1, "uptime": 1})
    names = ["P%d" % i for i in range(8)]
    _online(w, main, names)
    out["full"] = doctor("Zed")
    D.set_server_meta("main", maintenance={"on": True})
    out["maintenance"] = doctor("Zed")
    # reserved places: full, but this player has a place, and the places are used up too
    D.set_server_meta("main", maintenance=None, reserved={"on": True, "places": 2, "admins": False, "team": False,
                                                          "friends": ["Zed"], "role": ""})
    out["full_reserved_free"] = doctor("zed")
    _online(w, main, ["P%d" % i for i in range(10)])
    out["full_reserved_used"] = doctor("zed")
    out["full_reserved_not_listed"] = doctor("Yan")
    D.set_server_meta("main", reserved=None)
    _online(w, main, ["Alice"])
    # the address to give friends: public IP, DuckDNS name, tunnel, relay, Docker
    out["address_public_ip"] = doctor("Zed")[-3:]
    w.setting("duckdns_domain", "goldenpc")
    w.secret("DUCKDNS_TOKEN", "made-up-token")
    out["address_duckdns"] = doctor("Zed")[-3:]
    w.setting("duckdns_domain", "")
    w.fake("public_ip", "100.64.9.9")
    out["public_ip_cgnat"] = doctor("Zed")[-3:]
    w.fake("public_ip", None)
    out["no_public_ip"] = doctor("Zed")[-3:]
    w.fake("public_ip", "203.0.113.7")
    w.patch(D.APP, "upnp_state", {"external_ip": "100.64.1.2"})
    out["router_cgnat"] = doctor("Zed")[-4:]
    w.patch(D.APP, "upnp_state", {"external_ip": "192.168.0.2"})
    out["router_double"] = doctor("Zed")[-4:]
    w.fake("public_ip", "93.184.216.34")          # an ordinary public address (nothing connects there)
    w.patch(D.APP, "upnp_state", {"external_ip": "8.8.4.4"})
    out["router_mismatch"] = doctor("Zed")[-4:]
    w.patch(D.APP, "upnp_state", {"external_ip": "93.184.216.34"})
    out["router_same_address"] = doctor("Zed")[-4:]
    w.patch(D.APP, "upnp_state", None)
    w.fake("public_ip", "203.0.113.7")
    w.fake("tcp_open", True)
    out["port_reachable"] = doctor("Zed")[-3:]
    w.fake("tcp_open", False)
    w.setting("relay_enabled", True)
    w.setting("relay_host", "relay.example.net")
    out["relay"] = doctor("Zed")[-3:]
    w.setting("relay_enabled", False)
    w.setting("tunnel_on", True)
    w.setting("tunnel_key_set", True)
    w.setting("tunnel_addrs", {"main": "abc.gl.at.ply.gg:12345"})
    out["tunnel"] = doctor("Zed")[-3:]
    w.setting("tunnel_on", False)
    w.docker()
    out["docker"] = doctor("Zed")[-3:]
    w.linux()
    # a big mod download
    _zip(os.path.join(main.CLIENT_DIR, "big.zip"), {"vehicles/big/info.json": "{}"}, w.t - 86400)
    real = D.list_mods
    w.patch(D, "list_mods", lambda: [dict(m, size=3 * 1024 ** 3) for m in real()])
    out["big_mods"] = doctor("Zed")[-3:]
    # another server
    w.use("s2")
    _status(w, s2={"state": "running", "pid": 4300, "uptime": 5})
    out["s2_other_port"] = doctor("Zed")[-3:]
    return out


@GH.case("H-5")
def h5(w):
    """diagnostic_report: the section titles, and the body of the sections that hold no fact of this computer."""
    main = _base(w, log=_fixture(w), players=("Alice", "Bob"))
    w.windows()                 # the same branch on every host (the Linux branch asks the root helper for the firewall)
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    # the machine's own words (system name, program version) are replaced; the dashboard only prints them
    w.patch(platform, "system", lambda: "TestOS")
    w.patch(platform, "release", lambda: "1")
    w.patch(platform, "machine", lambda: "testcpu")
    w.patch(D, "EXE", os.path.join(w.dir, "no-such-server-program"))
    w.setting("auto_restart", True)
    D.APP.notifier.items = [{"t": w.t - 3600, "level": "warning", "title": "A made-up title", "message": "A made-up message"}]
    _two_mods(w, main)
    text = D.diagnostic_report()
    lines = text.split("\n")
    titles = [x for x in lines if x.startswith("== ") and x.endswith(" ==")]
    # the line with the versions (Python and platform) is a fact of this computer: left out
    kept = [x for x in lines if not x.startswith("EasyServer %s, Python" % D.EASY_VERSION)]
    sections, cur = {}, "start"
    for x in kept:
        if x.startswith("== ") and x.endswith(" =="):
            cur = x
            sections[cur] = []
        else:
            sections.setdefault(cur, []).append(x)
    return {"titles": titles, "ends_with_newline": text.endswith("\n"), "line_count": len(lines),
            "sections": sections}


@GH.case("H-6")
def h6(w):
    """health_report on the other branches: tunnel, relay, Docker (with the plugin user split) and the router's view."""
    out = {}
    main = _base(w)
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    w.patch(D, "public_addr", lambda host: "198.51.100.20")
    # the tunnel: the program's own state words, and servers that have no address
    w.setting("tunnel_on", True)
    w.setting("tunnel_key_set", True)
    w.setting("tunnel_addrs", {"main": "abc.gl.at.ply.gg:12345"})
    states = ("running", "starting", "waiting", "stopped", "crashing", "changed", "failed", "no_key", "no_address", "off")
    _status(w, main={"state": "running", "pid": 4242, "uptime": 100})
    for state in states:                # only main runs, and main has an address
        w.patch(D.APP.tunnel, "state", lambda s=state: s)
        out["tunnel_" + state] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ("tunnel", "external")]
    _status(w, main={"state": "running", "pid": 4242, "uptime": 100}, s2={"state": "running", "pid": 4300, "uptime": 50},
            s4={"state": "starting", "pid": 4301, "uptime": 0})
    for state in states:                # s2 runs too, and has no address
        w.patch(D.APP.tunnel, "state", lambda s=state: s)
        out["tunnel_" + state + "_and_s2_without_address"] = [
            c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ("tunnel", "external")]
    w.patch(D.APP.tunnel, "state", lambda: "running")
    w.fake("tcp_open", False)
    out["tunnel_not_answering"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    _status(w, main="stopped", s2={"state": "running", "pid": 4300, "uptime": 50})
    out["tunnel_server_stopped"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ("tunnel", "external")]
    w.setting("tunnel_on", False)
    # the relay ("Hide my IP")
    _status(w, main={"state": "running", "pid": 4242, "uptime": 100})
    w.setting("relay_enabled", True)
    w.setting("relay_host", "relay.example.net")
    w.setting("relay_ports", {"main": 31234})
    w.fake("tcp_open", True)
    out["relay_answers"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    w.fake("tcp_open", False)
    out["relay_silent"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    w.setting("relay_lan", "10.0.0.7")
    w.setting("relay_host", "10.0.0.7")
    w.fake("tcp_open", True)
    out["relay_inside_the_home_network"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    w.patch(D, "public_addr", lambda host: None)
    w.setting("relay_host", "relay.example.net")
    out["relay_name_not_on_the_internet"] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    w.setting("relay_enabled", False)
    # the router's own view: CGNAT and others add words to the fix of a failing external check
    w.fake("tcp_open", False)
    w.fake("public_ip", "93.184.216.34")          # an ordinary public address (nothing connects there)
    for name, wan in (("cgnat", "100.64.1.2"), ("double", "192.168.0.2"), ("mismatch", "8.8.4.4"), ("same", "93.184.216.34")):
        w.patch(D.APP, "upnp_state", {"external_ip": wan})
        out["router_" + name] = [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] == "external"]
    w.patch(D.APP, "upnp_state", None)
    w.fake("public_ip", "203.0.113.7")
    # Docker: the user split of the server plugins, and the container's tip when the server list does not show it
    w.docker()
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("Private = true", "Private = false"))
    w.fake("server_list_lookup", {"listed": False})
    for kind in ("split", "panel", "user", ""):
        w.patch(D, "CONTAINER_USERS", kind)
        got = _health_answer(D.health_report(deep=True))["checks"]
        out["docker_users_" + (kind or "unknown")] = [c[1:5] for c in got if c[0] in ("plugins_user", "external")]
    w.patch(D, "CONTAINER", "pterodactyl")
    w.patch(D, "CONTAINER_USERS", "panel")
    out["pterodactyl"] = [c[1:5] for c in _health_answer(D.health_report(deep=True))["checks"] if c[0] in ("plugins_user", "external")]
    return out


@GH.case("H-7")
def h7(w):
    """health_report: mods, backups, joining time, memory, disk, moved servers and reserved places."""
    out = {}
    main = _base(w)
    w.fake("listening", (True, True))
    w.fake("tcp_open", True)
    _modwarn_state(w)

    def pick(*ids):
        return [c[1:5] for c in _health_answer(D.health_report())["checks"] if c[0] in ids]

    # mods
    out["no_mods"] = pick("mods", "join")
    _two_mods(w, main)
    out["two_mods_map_ok"] = pick("mods", "join")
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("gridmap_v2", "mymap"))
    out["map_from_an_enabled_mod"] = pick("mods")
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"].replace("gridmap_v2", "nowhere"))
    out["map_nowhere"] = pick("mods", "config")
    _put(w, main, "ServerConfig.toml", golden.CONFIGS["main"])
    # a file that is no zip, and a mod the virus check blocked
    t_old = w.t - 7200
    with open(os.path.join(main.CLIENT_DIR, "broken.zip"), "wb") as f:
        f.write(b"this is not a zip file")
    os.utime(os.path.join(main.CLIENT_DIR, "broken.zip"), (t_old, t_old))
    out["damaged_zip"] = pick("mods")
    os.remove(os.path.join(main.CLIENT_DIR, "broken.zip"))
    real_cached = D.modscan.cached_result
    blocked = {"verdict": "blocked", "reasons": ["Contains a program file (.exe)"]}
    w.patch(D.modscan, "cached_result", lambda p: dict(blocked) if os.path.basename(p) == "mycar.zip" else real_cached(p))
    out["blocked_by_the_virus_check"] = pick("mods")
    w.patch(D.modscan, "cached_result", real_cached)
    # mods named in errors of the server log in two different minutes
    _modwarn_state(w)
    _put(w, main, "Server.log", "".join(
        "[13/12/26 10:0%d:00.000] [ERROR] Client mod mycar.zip failed to load a part (%d)\n" % (m, m) for m in (1, 2)))
    out["mod_named_in_two_errors"] = pick("mods")
    # many mods, big download, slow upload
    real = D.list_mods
    w.patch(D, "list_mods", lambda: [dict(m, size=3 * 1024 ** 3) for m in real()])
    _put(w, main, "Server.log", QUIET_LOG)
    D.set_server_meta("main", mod_broken=None)
    _modwarn_state(w)
    out["three_gb_of_mods"] = pick("mods", "join")
    w.setting("upload_mbit", 20)
    out["three_gb_and_20_mbit"] = pick("mods", "join")
    w.setting("upload_mbit", 0.05)
    out["three_gb_and_slow_upload"] = pick("join")
    D.set_server_meta("main", limits={"upload_kbps": 2000})
    w.setting("upload_mbit", 20)
    out["limit_is_the_smaller"] = pick("join")
    w.setting("upload_mbit", 0.05)
    out["upload_is_the_smaller"] = pick("join")
    w.setting("upload_mbit", 0)
    out["limit_only"] = pick("join")
    D.set_server_meta("main", limits=None)
    w.patch(D, "list_mods", real)
    # backups
    w.setting("upload_mbit", 20)
    w.setting("backup_on", False)
    out["backups_off"] = pick("backups")
    w.setting("backup_on", True)
    out["backups_only_here"] = pick("backups")
    w.setting("backup_copy", "a copy kept elsewhere")
    out["backups_with_copy"] = pick("backups")
    D.APP.state["backup_copy"] = {"ok": False, "note": "the drive is missing"}
    out["backup_copy_failed"] = pick("backups")
    D.APP.state["backup_copy"] = {"ok": True, "note": ""}
    w.setting("backup_copy", "")
    w.setting("gdrive_on", True)
    w.secret("GDRIVE_REFRESH", "made-up-token")
    out["gdrive_connected"] = pick("backups")
    D.APP.state["gdrive_last"] = {"ok": False, "note": "token expired"}
    out["gdrive_failed"] = pick("backups")
    D.APP.state["gdrive_last"] = {"ok": True}
    out["gdrive_ok"] = pick("backups")
    # the computer
    w.fake("disk_usage", lambda p: golden.DiskUsage(500 * 1024 ** 3, 499 * 1024 ** 3, 512 * 1024 ** 2))
    out["disk_nearly_full"] = pick("disk")
    w.fake("disk_usage", lambda p: golden.DiskUsage(500 * 1024 ** 3, 496 * 1024 ** 3, 4 * 1024 ** 3))
    out["disk_4_gb_free"] = pick("disk")
    w.fake("disk_usage", lambda p: (_ for _ in ()).throw(OSError("gone")))
    out["disk_unreadable"] = pick("disk")
    w.fake("sys_mem", (8192, 400))
    out["memory_low"] = pick("memory")
    w.fake("sys_mem", (8192, 819))
    out["memory_just_under_10_percent"] = pick("memory")
    w.fake("sys_mem", (8192, 820))
    out["memory_just_over_10_percent"] = pick("memory")
    w.fake("sys_mem", (None, None))
    out["memory_unknown"] = pick("memory")
    w.fake("sys_mem", (0, 0))
    out["memory_zero"] = pick("memory")
    # moved away
    main.meta["moved_to"] = {"host": "friends-pc", "ip": "192.168.1.77"}
    out["moved_away"] = pick("moved")
    main.meta["moved_to"] = {"ip": "192.168.1.78"}
    out["moved_without_host"] = pick("moved")
    main.meta.pop("moved_to")
    # reserved places
    t = w.t
    out["reserved_off"] = pick("reserved")
    D.set_server_meta("main", reserved={"on": True, "places": 2, "admins": False, "team": False, "friends": [], "role": ""})
    out["reserved_nobody_listed"] = pick("reserved")
    D.set_server_meta("main", reserved={"on": True, "places": 3, "admins": False, "team": False,
                                        "friends": ["Alice", "Bob", "bad name!", "Alice"], "role": ""})
    out["reserved_ok_never_used"] = pick("reserved")
    _events(w, main, [{"t": t - 3000, "ev": "reserved", "name": "Alice"}, {"t": t - 2900, "ev": "join", "name": "Alice"},
                      {"t": t - 100, "ev": "reserved", "name": "Bob"}])
    out["reserved_used_twice"] = pick("reserved")
    _events(w, main, [{"t": t - 3000, "ev": "reserved", "name": "Alice"}, {"t": t - 1800, "ev": "reservedoff", "why": "nolimit"}])
    out["reserved_plugin_cannot_read_the_limit"] = pick("reserved")
    _events(w, main, [{"t": t - 5000, "ev": "reserved", "name": "Alice"}, {"t": t - 4000, "ev": "reserved", "name": "Bob"}])
    out["reserved_let_past_but_never_joined"] = pick("reserved")
    _events(w, main, [{"t": t - 5000, "ev": "reserved", "name": "Alice"}, {"t": t - 4000, "ev": "reserved", "name": "Bob"},
                      {"t": t - 3900, "ev": "join", "name": "Bob"}])
    out["reserved_one_confirmed"] = pick("reserved")
    _put(w, main, "Resources/Server/EasyServerStats/moderation.txt", "admins=Root,Ann\n")
    D.set_server_meta("main", reserved={"on": True, "places": 1, "admins": True, "team": False, "friends": [], "role": ""})
    out["reserved_admins_count"] = pick("reserved")
    # everything on the same checks list: order of the whole answer (failures first, then warnings)
    out["whole_order"] = [[c[0], c[1]] for c in _health_answer(D.health_report())["checks"]]
    return out


class GoldenLogs(unittest.TestCase):
    def test_logs(self):
        golden.run_cases(self, GL)

    def test_health(self):
        golden.run_cases(self, GH)


if __name__ == "__main__":
    unittest.main()
