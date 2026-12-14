"""Golden tests for the plugin files the dashboard writes, and for the export zip (M1 step R0, builder g-file).

Groups (golden files): files.json (L-1 to L-10b) and export.json (E-1 to E-5).
Every case returns what the PRODUCT answers today: the exact text of a file the dashboard wrote into a server's
EasyServerStats folder, or the content of the zip that build_export() made. They protect R3 (Instance paths:
STATS_DIR, CONFIG, ...) and R8 and R10 of the rebuild.

Helpers that are only in this file: _text, _tree, _zip_bytes, _export, _seed_export, _put_mods, _setup_main,
_only_the_four, _DEL (a marker: "remove this meta key"), LINKS and USERS (made-up Discord links and team accounts).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import contextlib  # noqa: E402
import copy  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402
import zipfile  # noqa: E402

import golden  # noqa: E402
from harness import D  # noqa: E402

G = golden.Group("files", min_cases=10, about="exact text of the plugin files the dashboard writes into EasyServerStats")
E = golden.Group("export", min_cases=5, about="what build_export() puts into the export zip")

_DEL = object()         # meta step: take the key out
T0 = golden.T0
STATS = "files"         # tests/golden/in/files/


# ----------------------------------------------------------------------------- helpers
def _text(path):
    """The file as the dashboard left it (bytes decoded as UTF-8), or None when there is no file."""
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8")
    except FileNotFoundError:
        return None


def _tree(root):
    """Every folder (with a trailing /) and file below root, as sorted relative paths with / on every host."""
    out = []
    for here, dirs, files in os.walk(root):
        for d in dirs:
            out.append(os.path.relpath(os.path.join(here, d), root).replace(os.sep, "/") + "/")
        for f in files:
            out.append(os.path.relpath(os.path.join(here, f), root).replace(os.sep, "/"))
    return sorted(out)


def _lines(text):
    return None if text is None else text.split("\n")


def _set_meta(inst, key, value):
    if value is _DEL:
        inst.meta.pop(key, None)
    else:
        inst.meta[key] = copy.deepcopy(value)


LINKS = {       # discord_links.json as the dashboard keeps it: lower-case name -> link (made up)
    "alice": {"name": "Alice", "uid": "111111111111111111", "member": True, "roles": ["555555555555555555"]},
    "bob": {"name": "Bob", "uid": "222222222222222222", "member": True, "roles": []},
    "carol": {"name": "Carol", "uid": "333333333333333333", "member": False, "roles": ["555555555555555555"]},
    "dave": {"name": "Dave", "uid": "not-a-user-id", "member": True, "roles": ["555555555555555555"]},
    "erin": {"name": "Erin", "uid": "444444444444444444", "member": True, "roles": "not a list"},
    "frank": {"name": "Frank", "uid": "555555555555555551", "member": True, "roles": ["555555555555555555", "7"]},
    "mismatch": {"name": "Other", "uid": "666666666666666666", "member": True, "roles": ["555555555555555555"]},
}
USERS = [       # the extra accounts of the team page (made up); only admins and moderators of a server count
    {"name": "alice.admin", "role": "admin", "discord": {"id": "111111111111111111"}},
    {"name": "mod-mike", "role": "moderator", "servers": {"main": "moderator", "s2": "viewer"},
     "discord": {"id": "222222222222222222"}},
    {"name": "viewer_v", "role": "viewer", "servers": {"s3": "admin"}, "discord": {"id": "333333333333333333"}},
    {"name": "gone", "role": "admin", "disabled": True, "discord": {"id": "444444444444444444"}},
    {"name": "no.discord", "role": "admin"},
    {"name": "bob.only.s2", "role": "viewer", "servers": {"s2": "admin"}, "discord": {"id": "222222222222222222"}},
    "this is not an account",
]


# ----------------------------------------------------------------------------- L-1 to L-10b
@G.case("L-1")
def l1(w):
    """queue_action: kick, ban, unban, mute, say (tab and newline in the text), the sequence numbers, the 40-line cut."""
    inst = w.inst()
    out = {"file": w.rel(inst.ACTIONS_FILE, inst.SERVER_DIR), "steps": []}

    def step(label, *a, **k):
        w.t += 5
        D.queue_action(*a, **k)
        out["steps"].append({"step": label, "lines": _lines(_text(inst.ACTIONS_FILE))})
    step("kick with a reason", "kick", name="Alice", text="AFK too long")
    step("ban 60 minutes", "ban", name="Bob", num=60, text="spam")
    step("unban", "unban", name="Bob")
    step("mute for 5 minutes", "mute", name="Carol", num="5")
    step("say with tab, newline, bell and a bidi mark", "say", text="a\tb\nc\x07d‮e")
    step("name with a tab and a newline", "kick", name="Do\tnut\nName", text="")
    step("say longer than 300 characters", "say", text="L" * 301 + "END")
    step("say with unicode", "say", text="Árvíztűrő ✓ 日本語")
    # the same on another server: its own file, main's file stays as it is
    main_text = _text(inst.ACTIONS_FILE)
    w.use("s2")
    D.queue_action("say", text="hello from s2")
    s2 = w.inst("s2")
    out["other_server"] = {"file": w.rel(s2.ACTIONS_FILE, s2.SERVER_DIR), "lines": _lines(_text(s2.ACTIONS_FILE)),
                           "main_unchanged": _text(inst.ACTIONS_FILE) == main_text}
    w.use("main")
    # an old file: 45 lines, one with a bigger number out of order, a 13-digit number, junk, a comment, an empty line
    w.write(inst.ACTIONS_FILE, w.read_input(STATS, "actions-seed.txt"))
    w.t += 5
    D.queue_action("kick", name="Zed", text="after the old file")
    out["old_file"] = _lines(_text(inst.ACTIONS_FILE))
    # a damaged file: not UTF-8, no line feed at the end
    with open(inst.ACTIONS_FILE, "wb") as f:
        f.write(b"\xff\xfe broken start\n3\t1767225000\tsay\t\t\tkept\n4\t1767225001\tkick\tX\t\t\xe9")
    D.queue_action("say", text="after the damaged file")
    out["damaged_file"] = _lines(_text(inst.ACTIONS_FILE))
    return out


@G.case("L-2")
def l2(w):
    """chat_say: one 'say' line (with the texts of a normal chat message and of a broken one)."""
    inst = w.inst()
    out = {"file": w.rel(inst.ACTIONS_FILE, inst.SERVER_DIR), "say": []}
    for label, text in (("plain", "Hello everyone"), ("tab and newline", "a\tb\nc"), ("empty", ""),
                        ("control characters", "x\x00y\x1fz\x7f\x9f!"), ("a number", 12345), ("None", None),
                        ("longer than 300", "S" * 350), ("a very long word then more", "W" * 299 + "XY Z")):
        w.t += 1
        D.chat_say(text)
        out["say"].append({"text": label, "last_line": _lines(_text(inst.ACTIONS_FILE))[-2]})
    out["whole_file"] = _lines(_text(inst.ACTIONS_FILE))
    w.use("s3")
    D.chat_say("to s3")
    s3 = w.inst("s3")
    out["s3"] = {"file": w.rel(s3.ACTIONS_FILE, s3.SERVER_DIR), "lines": _lines(_text(s3.ACTIONS_FILE))}
    return out


@G.case("L-3")
def l3(w):
    """ban_player, unban_player, shorten_ban: bans.txt after each step (expired bans leave, names are cut at 64)."""
    inst = w.inst()
    out = {"file": w.rel(inst.BANS_FILE, inst.SERVER_DIR), "steps": []}

    def log(label, result=None):
        out["steps"].append({"step": label, "result": result, "lines": _lines(_text(inst.BANS_FILE))})
    D.ban_player("Mallory", 0, "cheating", "admin")
    log("ban for ever")
    w.t = T0 + 10
    D.ban_player("eve", w.t + 3600, "spam\tand\nstuff", "owner")
    log("ban 1 hour, tab and newline in the reason")
    w.t += 10
    D.ban_player("MALLORY", w.t + 86400, "again", "moderator")
    log("the same name in other case replaces the old ban and goes to the top")
    D.ban_player("Lena", 0, "R" * 250, "B" * 70)
    log("a reason of 250 and a ban-giver of 70 characters (written whole)")
    D.ban_player("Short", w.t + 5, "ends soon", "owner")
    w.t += 100
    log("a ban that is over by now (still in the file)", D.read_bans())
    D.ban_player("Zed", 0, "", "")
    log("the next ban rewrites the file: the over ban is gone, reason and by are cut at 200 and 64")
    bans = D.read_bans()
    out["read_bans"] = bans
    at = [b["at"] for b in bans if b["name"] == "MALLORY"][0]
    log("unban of a name that is not there", D.unban_player("nobody"))
    log("unban with the wrong 'at' (a newer ban stays)", D.unban_player("mallory", at=at - 1))
    log("unban in other case", D.unban_player("zed"))
    log("shorten of a name that is not there", D.shorten_ban("nobody", w.t + 60))
    log("shorten with the wrong 'at'", D.shorten_ban("eve", w.t + 60, at=1))
    log("shorten eve to 2 hours", D.shorten_ban("EVE", w.t + 7200))
    log("unban with the right 'at' gives the stored name", D.unban_player("mallory", at=at))
    # a file the owner or an old version wrote: expired, malformed and odd lines, a name of 85 characters
    D.shared_write(inst.BANS_FILE, w.read_input(STATS, "bans-seed.txt"))
    out["seed_read"] = D.read_bans()
    D.ban_player("New", 0, "after the old file", "owner")
    log("a ban after an old file")
    w.use("s2")
    D.ban_player("OnlyS2", 0, "s2 only", "owner")
    s2 = w.inst("s2")
    out["other_server"] = {"file": w.rel(s2.BANS_FILE, s2.SERVER_DIR), "lines": _lines(_text(s2.BANS_FILE))}
    return out


@G.case("L-4")
def l4(w):
    """write_allowlist on and off, read it back, and the name check clean_allow_names."""
    inst = w.inst()
    out = {"file": w.rel(inst.ALLOW_FILE, inst.SERVER_DIR), "steps": []}

    def step(label, on, names):
        D.write_allowlist(on, names)
        out["steps"].append({"step": label, "lines": _lines(_text(inst.ALLOW_FILE)), "read_back": D.read_allowlist()})
    step("on, five names (spaces, unicode, a tab, a bell, a newline)", True,
         ["Alice", "bob smith", "Ünï", "tab\tname", "bell\x07x", "line\nbreak"])
    step("off, no names", False, [])
    step("off, names kept in the file", False, ["Kept", "Names"])
    step("on, nobody", True, [])
    w.use("s2")
    D.write_allowlist(True, ["OnlyS2"])
    s2 = w.inst("s2")
    out["other_server"] = {"file": w.rel(s2.ALLOW_FILE, s2.SERVER_DIR), "lines": _lines(_text(s2.ALLOW_FILE))}
    w.use("main")
    checks = {}
    for label, raw in (("list", ["a", "A", " b ", "", "c"]), ("text", "x\ny\nX\n\nz"), ("none", None), ("empty list", []),
                       ("number", 5), ("mode word", ["Mode=on"]), ("hash", ["#x"]), ("41 characters", ["n" * 41]),
                       ("control", ["bad\x01"]), ("tab", ["a\tb"]), ("1001 names", ["n%d" % i for i in range(1001)])):
        try:
            checks[label] = D.clean_allow_names(raw)
        except ValueError as e:
            checks[label] = {"error": str(e)}
    out["clean_allow_names"] = checks
    return out


@G.case("L-5")
def l5(w):
    """write_mod from MOD_DEFAULTS and with changed values; read_mod of a hand-edited file."""
    inst = w.inst()
    out = {"file": w.rel(inst.MOD_FILE, inst.SERVER_DIR), "defaults": D.MOD_DEFAULTS}

    def step(label, d):
        D.write_mod(d)
        out[label] = {"lines": _lines(_text(inst.MOD_FILE)), "read_back": D.read_mod()}
    step("write_defaults", copy.deepcopy(D.MOD_DEFAULTS))
    changed = copy.deepcopy(D.MOD_DEFAULTS)
    changed.update(admins=["Root", "Ann"], filter=True, words=["bad", "worse"], spam=True, spam_limit=9, guests=False,
                   votekick_min=6, chatlog=False, kickwords=["oops"], kickwords_action="ban60", per_ip=1, join_flood=20)
    step("write_changed", changed)
    D.shared_write(inst.MOD_FILE, w.read_input(STATS, "moderation-seed.txt"))
    seed = D.read_mod()
    out["read_hand_edited"] = seed
    step("write_after_hand_edited", seed)
    odd = copy.deepcopy(D.MOD_DEFAULTS)
    odd.update(admins=["Root\nfilter=on"], words=["a\nadmins=Mallory", "tab\tword", "bell\x07"])
    step("write_with_line_feeds_in_names", odd)
    w.use("s2")
    D.write_mod(copy.deepcopy(D.MOD_DEFAULTS))
    s2 = w.inst("s2")
    out["other_server"] = {"file": w.rel(s2.MOD_FILE, s2.SERVER_DIR), "lines": _lines(_text(s2.MOD_FILE))}
    return out


@G.case("L-6")
def l6(w):
    """write_messages: defaults, many and odd messages; read_messages of a hand-edited file with Windows line ends."""
    inst = w.inst()
    out = {"file": w.rel(inst.MSG_FILE, inst.SERVER_DIR), "defaults": D.MSG_DEFAULTS}

    def step(label, d):
        D.write_messages(d)
        out[label] = {"lines": _lines(_text(inst.MSG_FILE)), "read_back": D.read_messages()}
    step("write_defaults", copy.deepcopy(D.MSG_DEFAULTS))
    many = {"welcome": True, "announce": True, "every": 45,
            "welcome_text": ["Hi {name}", "", "   ", "x" * 250, "tab\there", "line\nfeed", "six", "seven"],
            "messages": ["m%d" % i for i in range(35)] + [""]}
    step("write_many", many)
    out["read_with_no_file"] = (os.remove(inst.MSG_FILE), D.read_messages())[1]
    with open(inst.MSG_FILE, "wb") as f:
        f.write(w.read_input(STATS, "messages-seed.txt", binary=True))
    out["read_hand_edited_crlf"] = D.read_messages()
    odd = {"welcome": False, "announce": False, "every": 7, "welcome_text": [], "messages": ["only one"]}
    step("write_every_7_no_welcome_text", odd)
    return out


@G.case("L-7")
def l7(w):
    """write_maintenance_file with maintenance_cfg of a server's meta: off, on with names, an odd message."""
    out = {}
    s2 = w.inst("s2")
    out["file"] = w.rel(s2.MAINT_FILE, s2.SERVER_DIR)
    steps = []
    for label, meta in (("no setting", _DEL), ("on, default message, two allowed names", {"on": True, "allow": ["Alice", "Bob"]}),
                        ("on, odd message", {"on": True, "message": "Back at 5\r\nsee you\nsoon\t!" + "x" * 250,
                                             "allow": ["a\nb"], "since": T0 + 5, "kick": False}),
                        ("off with a message and names", {"on": False, "message": "later", "allow": ["Carl"]}),
                        ("wrong type", "maintenance on please"), ("unknown keys are not read", {"on": True, "extra": 1}),
                        ("a message that is no text", {"on": True, "message": None})):
        _set_meta(s2, "maintenance", meta)
        cfg = D.maintenance_cfg(s2)
        try:
            D.write_maintenance_file(s2, cfg)
            lines = _lines(_text(s2.MAINT_FILE))
        except (TypeError, AttributeError) as e:
            lines = {"error": type(e).__name__}
        steps.append({"step": label, "cfg": cfg, "lines": lines})
    out["steps"] = steps
    main = w.inst()
    D.write_maintenance_file(main, D.maintenance_cfg(main))
    out["main"] = {"file": w.rel(main.MAINT_FILE, main.SERVER_DIR), "lines": _lines(_text(main.MAINT_FILE))}
    return out


def _feature_steps(inst, key, fname, writer, cfg_of, variants):
    path = os.path.join(inst.STATS_DIR, fname)
    out = []
    for label, meta in variants:
        _set_meta(inst, key, meta)
        wrote = writer(inst)
        out.append({"step": label, "wrote": wrote, "cfg": cfg_of(inst), "lines": _lines(_text(path))})
    return out


@G.case("L-8")
def l8(w):
    """reserved.txt, afk.txt, ping.txt, rules.txt and discord.txt from fixed meta: written, unchanged, off, odd values."""
    inst = w.inst()
    out = {"folder": w.rel(inst.STATS_DIR, inst.SERVER_DIR)}
    reserved_on = {"on": True, "places": 3, "admins": False, "team": True, "role": "555555555555555555",
                   "friends": ["Zed", "alice", "ALICE", "bad\x01name", " padded", "x" * 70, "Ünï", 5]}
    out["reserved"] = _feature_steps(
        inst, "reserved", "reserved.txt", lambda i: D.write_reserved(i, LINKS, copy.deepcopy(USERS)), D.reserved_cfg,
        [("off, never saved: no file", _DEL), ("on", reserved_on), ("the same again: not written", reserved_on),
         ("places out of range: default 2", dict(reserved_on, places=9)),
         ("no team, no role", dict(reserved_on, team=False, role="")),
         ("role that is no number", dict(reserved_on, role="admins")),
         ("turned off with the file there", {"on": False}), ("meta is no dict", "yes please")])
    inst.meta["reserved"] = copy.deepcopy(reserved_on)
    out["reserved_names"] = D.reserved_names(inst, D.reserved_cfg(inst), LINKS, copy.deepcopy(USERS))
    out["afk"] = _feature_steps(
        inst, "afk", "afk.txt", D.write_afk, D.afk_cfg,
        [("off, never saved: no file", _DEL), ("on, 15 minutes, always, no reserved",
                                               {"on": True, "minutes": 15, "when": "always", "reserved": False, "alert": True}),
         ("the same again: not written", {"on": True, "minutes": 15, "when": "always", "reserved": False, "alert": True}),
         ("wrong types fall back to the defaults", {"on": "yes", "minutes": 2, "when": "never", "reserved": 1, "alert": None}),
         ("True is no number of minutes", {"on": True, "minutes": True}), ("60 minutes", {"on": True, "minutes": 60}),
         ("turned off with the file there", {"on": False}), ("meta is no dict", [1, 2])])
    out["ping"] = _feature_steps(
        inst, "ping", "ping.txt", D.write_ping, D.ping_cfg,
        [("off, never saved: no file", _DEL),
         ("on with all values", {"on": True, "limit": 250, "secs": 90, "warns": 3, "reserved": False, "alert": True}),
         ("the same again: not written", {"on": True, "limit": 250, "secs": 90, "warns": 3, "reserved": False, "alert": True}),
         ("limit over 700 is read as 700", {"on": True, "limit": 900}), ("limit under 150 is the default", {"on": True, "limit": 100}),
         ("secs and warns out of range", {"on": True, "secs": 29, "warns": 4}),
         ("True is no number", {"on": True, "limit": True}), ("turned off with the file there", {"on": False}),
         ("meta is no dict", 5)])
    rules_on = {"on": True, "strict": True, "v": 3,
                "lines": ["Be nice", "  No ramming\tplease ", "", 5, "x" * 200, "r4", "r5", "r6", "r7", "r8", "r9 is cut"]}
    out["rules"] = _feature_steps(
        inst, "rules", "rules.txt", D.write_rules, D.rules_cfg,
        [("off, never saved: no file", _DEL), ("on, strict, 10 rules (8 are kept), one 200 characters long", rules_on),
         ("the same again: not written", rules_on), ("no version: the rules stay off", dict(rules_on, v=0)),
         ("version over the limit", dict(rules_on, v=1000001)), ("no rules: off", dict(rules_on, lines=["", "  "])),
         ("on is not True", dict(rules_on, on=1)), ("turned off with the file there", {"on": False}),
         ("meta is no dict", "rules")])
    w.write(os.path.join(inst.STATS_DIR, "rulesok.tsv"),
            "alice\t2\t1767225000\nBOB\t3\t1767225001\nalice\t3\t1767225002\ncarol\t1\t1767225003\nbad line\n"
            "dave\t99999999999\t1767225004\nÜNÏ\t3\t1767225005\n")
    inst.meta["rules"] = rules_on
    out["rules_counts"] = D.rules_counts(inst)
    out["rules_counts_other_version"] = D.rules_counts(inst, dict(D.rules_cfg(inst), v=2))
    # discord.txt: the link calls are recorded (they would make random codes)
    pool = []
    w.patch(D, "linkpool_tick", lambda i, handed=None: pool.append(i.id))
    w.setting("statuspage_discord", "https://discord.gg/madeup\r\nsecond line")
    gate = []
    path = os.path.join(inst.STATS_DIR, "discord.txt")
    for label, meta, rewards in (("gate off, no rewards", _DEL, False), ("gate on, any linked member", {"on": True}, False),
                                 ("gate on with a role", {"on": True, "role": "555555555555555555"}, False),
                                 ("gate on, role that nobody has", {"on": True, "role": "999"}, False),
                                 ("gate off, rewards on", {"on": False}, True), ("meta is no dict", "on", False)):
        _set_meta(inst, "discord_gate", meta)
        try:
            D.write_dgate(inst, LINKS, rewards)
            gate.append({"step": label, "cfg": D.dgate_cfg(inst), "lines": _lines(_text(path))})
        except AttributeError as e:             # a gate setting that is no dict (a hand-edited servers.json) is not handled
            gate.append({"step": label, "error": "%s: %s" % (type(e).__name__, e), "lines": _lines(_text(path))})
    w.setting("discord_bot", True)
    w.secret("DISCORD_BOT_TOKEN", "made-up-token")
    w.setting("discord_bot_guild", "777777777777777777")
    _set_meta(inst, "discord_gate", {"on": True})
    D.write_dgate(inst, LINKS, True)
    gate.append({"step": "gate on, rewards on, the Discord bot is set up (link=on)", "lines": _lines(_text(path))})
    D.write_dgate(inst, {}, False)
    gate.append({"step": "gate on, no links, bot set up", "lines": _lines(_text(path))})
    out["discord"] = gate
    out["link_pool_calls"] = pool
    return out


@G.case("L-9")
def l9(w):
    """ensure_chat_lang with no chat language (English): chatlang.tsv is never made, a stale one is emptied."""
    inst = w.inst()
    path = os.path.join(inst.STATS_DIR, "chatlang.tsv")
    out = {"file": w.rel(path, inst.SERVER_DIR), "steps": []}

    def step(label, value, before=None):
        if before is not None:
            w.write(path, before)
        _set_meta(inst, "chat_lang", value)
        out["steps"].append({"step": label, "returns": D.ensure_chat_lang(), "file": _text(path)})
    step("no chat_lang", _DEL)
    step("empty text", "")
    for label, v in (("a number", 5), ("None", None), ("a list", ["de"]), ("a dict", {"a": 1}), ("True", True)):
        step("wrong type: " + label, v)
    step("'en' has no language file", "en")
    step("not a language code", "english")
    step("a code with a path in it", "../x")
    step("upper case is no code", "EN")
    step("English with a stale file: the file is emptied", "", before="old\ttext\n")
    step("English with a stale file, no chat_lang at all", _DEL, before="old\ttext\n")
    # a real language: only the SHAPE is pinned (every translation change would change the text itself)
    _set_meta(inst, "chat_lang", "hu")
    D.ensure_chat_lang()
    hu = _text(path)
    out["hungarian_shape"] = {"written": bool(hu), "ends_with_line_feed": bool(hu) and hu.endswith("\n"),
                              "every_line_has_2_or_3_fields": bool(hu) and all(
                                  len(x.split("\t")) in (2, 3) and x.split("\t")[0] and x.split("\t")[1]
                                  for x in hu.split("\n")[:-1]),
                              "third_field_is_hud_only": bool(hu) and all(
                                  x.split("\t")[2] == "hud" for x in hu.split("\n")[:-1] if len(x.split("\t")) == 3)}
    _set_meta(inst, "chat_lang", _DEL)
    D.ensure_chat_lang()
    out["back_to_English"] = {"file": _text(path)}
    s2 = w.inst("s2")
    out["other_server"] = {"returns": D.ensure_chat_lang(s2), "file_made": os.path.exists(os.path.join(s2.STATS_DIR, "chatlang.tsv"))}
    return out


CREATE_TEXT = '[General]\nName = "Made"\nPort = 31555\nAuthKey = ""\nResourceFolder = "Resources"\n'


def _only_the_four():
    """An earlier test file may have left servers/s5 or a role reward that names s5: a new server would then get
    another id. (The world puts both back at its end.)"""
    for name in os.listdir(D.SERVERS_DIR):
        p = os.path.join(D.SERVERS_DIR, name)
        if name not in golden.SERVER_IDS and os.path.isdir(p):
            D.shutil.rmtree(p)
    if os.path.exists(D.RW_FILE):
        os.remove(D.RW_FILE)


@G.case("L-10")
def l10(w):
    """create_instance on the Windows path: the folders and files made, the answer, the registration, the id choice."""
    _only_the_four()
    w.windows()
    base = D.SERVERS_DIR
    out = {"before": sorted(D.INSTANCES)}
    ids = []
    iid, note = D.create_instance("Made", 31555, CREATE_TEXT, start=False, autostart=False)
    ids.append([iid, note])
    d = os.path.join(base, iid)
    out["first"] = {"id_and_note": [iid, note], "tree": _tree(d),
                    "config": _text(os.path.join(d, "ServerConfig.toml")),
                    "main_lua_is_a_copy": _text(os.path.join(d, "Resources", "Server", "EasyServerStats", "main.lua")) ==
                    _text(os.path.join(D.SERVER_DIR, "Resources", "Server", "EasyServerStats", "main.lua")),
                    "meta": D.INSTANCES[iid].meta}
    # ids that are taken on disk (s6) or still named by a setting (s7) are skipped
    os.makedirs(os.path.join(base, "s6"))
    w.setting("tunnel_addrs", {"s7": "a.gl.at.ply.gg:1"})
    iid2, note2 = D.create_instance("Second", 31556, CREATE_TEXT.replace("31555", "31556"), start=True,
                                    meta_extra={"limits": {"ram_mb": 512}, "color": "red"})
    ids.append([iid2, note2])
    out["second"] = {"id_and_note": [iid2, note2], "meta": D.INSTANCES[iid2].meta,
                     "config_port_line": [x for x in _text(os.path.join(base, iid2, "ServerConfig.toml")).split("\r\n") if "Port" in x]}
    # a config without a line feed at the end, with unicode
    iid3, note3 = D.create_instance("Thírd", 31557, "[General]\nName = \"Ünï\"", start=False)
    ids.append([iid3, note3])
    out["third_config"] = _text(os.path.join(base, iid3, "ServerConfig.toml"))
    out["ids"] = ids
    out["instances_after"] = list(D.INSTANCES)
    saved = D.read_json(D.SERVERS_FILE, {})
    out["servers_json"] = saved
    return out


@G.case("L-10b")
def l10b(w):
    """create_instance on the Linux path (the root helper is a recorder): what is asked, what the note says."""
    _only_the_four()
    w.linux()
    calls = []
    answers = iter([{"ok": True, "msg": "created. "}, {"ok": True, "msg": "created. Started."},
                    {"ok": True, "msg": "created, but not started: no port"}, {"ok": False, "msg": "helper said no"},
                    {"ok": False, "msg": ""}, {"ok": True}])

    def control(action, timeout=240, **kw):
        calls.append({"action": action, "timeout": timeout, "kw": kw})
        return next(answers)
    w.patch(D, "control", control)
    out = {"made": [], "errors": []}
    for name, start in (("One", True), ("Two", False), ("Three", True)):
        iid, note = D.create_instance(name, 31555, CREATE_TEXT, start=start, autostart=start, meta_extra={"x": 1} if start else None)
        out["made"].append({"id": iid, "note": note, "meta": D.INSTANCES[iid].meta})
    for name in ("Four", "Five"):
        try:
            D.create_instance(name, 31555, CREATE_TEXT, start=False)
        except RuntimeError as e:
            out["errors"].append({"type": type(e).__name__, "text": str(e)})
    iid, note = D.create_instance("Six", 31555, CREATE_TEXT, start=False)
    out["made"].append({"id": iid, "note": note})
    out["control_calls"] = calls
    out["instances_after"] = list(D.INSTANCES)
    out["servers_json_ids"] = [s["id"] for s in D.read_json(D.SERVERS_FILE, {})["servers"]]
    return out


# ----------------------------------------------------------------------------- export (E-1 to E-5)
MAIN_FILES = {          # files of a seeded server (names as the plugin writes them)
    "allowlist.txt": "mode=on\nAlice\nBob\n",
    "extras.txt": "clear=on\nevery=4\n",
    "messages.txt": "welcome=on\nwelcome_text=Hi {name}\n",
    "records.tsv": "Alice\tgridmap\t61234\nBob\tgridmap\t60001\n",
    "credits.tsv": "alice\t120\n",
    "laps.txt": "mode=on\n",
    "chat.log": '{"t":1767225000,"name":"Alice","msg":"hi"}\n',
    "events.log": '{"t":1767225001,"ev":"join","name":"Alice"}\n' * 4,
    "stats.json": '{"players":3}',
    "weights.json": "w" * 300,
    "tie-a.txt": "12345",
    "tie-b.txt": "12345",
    "tiny.txt": "x",
    "b" * 64 + ".txt": "the longest name that still counts",
    # never carried (GAMES_SKIP): they are rebuilt or secret
    "actions.txt": "1\t1767225000\tkick\tX\t\t\n",
    "Online.json": '{"t":1767225000,"players":[]}',
    "bridge.txt": "b\n", "livemap.txt": "m\n", "livemap.json": "{}", "signup.txt": "s\n", "discord.txt": "on=off\n",
    "chatlang.tsv": "hi\tszia\n", "reserved.txt": "on=off\n", "linkcodes.txt": "t=1\npool=ABCDEF\n", "afk.txt": "on=off\n",
    "ping.txt": "on=off\n", "rules.txt": "on=off\n", "appeals.txt": "on=off\n",
    # not a game file by its name
    "notes.docx": "x", "Upper.TXT": "x", "a b.txt": "x", "größe.txt": "x", "c" * 65 + ".txt": "x", "noextension": "x",
    "main.lua": "-- a plugin file is no game data\n",
}


def _put_mods(inst):
    entries = {"alpha_map.zip": _zip_bytes([("levels/alpha/info.json", b"{}"), ("levels/alpha/main.level.json", b"{}")]),
               "Bravo-car.zip": _zip_bytes([("vehicles/bravo/info.json", b"{}")]),
               "bad.zip": b"this is not a zip",
               "readme.txt": b"not a mod"}
    for name, data in entries.items():
        with open(os.path.join(inst.CLIENT_DIR, name), "wb") as f:
            f.write(data)
    for name, data in {"parked_map.zip": _zip_bytes([("levels/parked/info.json", b"{}")]), "z-last.zip": _zip_bytes([("a.txt", b"a")])}.items():
        with open(os.path.join(inst.DISABLED_DIR, name), "wb") as f:
            f.write(data)
    os.makedirs(os.path.join(inst.CLIENT_DIR, "folder.zip"), exist_ok=True)       # a folder with a mod's name: no mod
    return entries


def _zip_bytes(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for name, data in entries:
            zi = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            z.writestr(zi, data)
    return buf.getvalue()


def _seed_export(w, inst, files=None, moderation=True):
    stats = inst.STATS_DIR
    files = MAIN_FILES if files is None else files
    for name, text in files.items():
        if name == "main.lua" and inst.id == "main":
            continue                                    # main's own plugin file is there already
        w.write(os.path.join(stats, name), text)
    os.makedirs(os.path.join(stats, "folder.txt"), exist_ok=True)       # a folder with a game file's name
    if moderation:
        w.write(inst.MOD_FILE, w.read_input(STATS, "moderation-seed.txt"))
        w.write(inst.BANS_FILE, w.read_input(STATS, "bans-seed.txt"))


def _setup_main(w, mods=True):
    """Main server: the AuthKey config of the inputs, plugin files, mods, some dashboard settings, some meta."""
    inst = w.inst()
    with open(inst.CONFIG, "wb") as f:
        f.write(w.read_input(STATS, "export-config.toml", binary=True))
    _seed_export(w, inst)
    if mods:
        _put_mods(inst)
    for k, v in (("smtp_host", "mail.example.test"), ("smtp_port", 2525), ("smtp_security", "ssl"), ("smtp_user", "mailer"),
                 ("smtp_from", "dash@example.test"), ("smtp_to", "owner@example.test"), ("auto_restart", False),
                 ("update_check", False), ("discord_enabled", True), ("email_enabled", True),
                 ("smtp_pass", "made-up-mail-password"), ("discord_webhook", "https://example.test/hook")):
        w.setting(k, v)
    inst.meta.update({"name": "Main made up", "autostart": True, "has_authkey": True, "limits": {"ram_mb": 512},
                      "restart": {"on": True, "times": ["04:00"]},
                      "rotation": {"on": True, "maps": ["gridmap_v2", "west_coast_usa"], "every": 4, "at": "00:00", "warn": 5,
                                   "empty_only": False},
                      "overlay_key": "made-up-overlay-key"})
    return inst


def _export(w, label, include_mods, include_games=True):
    """(names in the zip, {name: bytes}) of build_export for the selected server."""
    path = os.path.join(w.dir, label + ".zip")
    D.build_export(path, include_mods, include_games)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        return names, {n: z.read(n) for n in names}


def _json(files, name):
    return json.loads(files[name].decode("utf-8"))


@E.case("E-1")
def e1(w):
    """The names in the zip, in order, for mods or not, games or not, and for another server."""
    _setup_main(w)
    out = {}
    for label, mods, games in (("settings, games", False, True), ("with mods, games", True, True),
                               ("settings only", False, False), ("with mods, no games", True, False)):
        out[label] = _export(w, "m", mods, games)[0]
    s2 = w.inst("s2")
    w.use("s2")
    _seed_export(w, s2, {"allowlist.txt": "mode=off\n", "records.tsv": "x\n", "laps.txt": "mode=off\n"}, moderation=False)
    out["another server (s2), mods asked for but it has none"] = _export(w, "s2", True)[0]
    os.remove(s2.CONFIG)
    out["another server without a config file"] = _export(w, "s2b", False)[0]
    return out


@E.case("E-2")
def e2(w):
    """easyserver-export.json (exported_at frozen, easy_version a token, no 'game' key), for main and for s2."""
    _setup_main(w)
    out = {}
    for label, mods, games in (("settings, games", False, True), ("with mods, no games", True, False)):
        files = _export(w, "m", mods, games)[1]
        out[label] = _json(files, "easyserver-export.json")
        out[label + " (the text)"] = files["easyserver-export.json"].decode("utf-8")
    w.use("s2")
    s2 = w.inst("s2")
    s2.meta.update({"restart": {"on": False}, "rotation": {"on": False}, "name": "Two", "afk": {"on": True}})
    out["s2"] = _json(_export(w, "s2", False)[1], "easyserver-export.json")
    return out


@E.case("E-3")
def e3(w):
    """easyserver-data.json: the server meta that travels, the team (names and roles only), the cut of player notes."""
    inst = _setup_main(w, mods=False)
    inst.meta.update({
        "light_maps": True, "parked_maps": ["old_map.zip"], "events": [{"id": "e1", "name": "Sunday race", "days": [0]}],
        "event_signup": {"on": False}, "event_discord": {"channel": "123"},
        "timed_msgs": [{"at": "20:00", "days": [0, 6], "text": "Happy hour", "discord": False, "on": True}],
        "mod_sets": [{"name": "Drift pack", "mods": ["a.zip"]}], "profiles": {"on": True}, "recap": {"on": False},
        "results_post": {"on": False}, "join_alerts": {"on": True, "mention": "@here"},
        "discord_gate": {"on": True, "role": "555555555555555555"}, "chat_lang": "hu",
        "player_notes": {"Alice": "likes drifting"}, "maintenance": {"on": False, "message": "later"}, "desc_modsize": True,
        "reserved": {"on": True, "places": 2}, "afk": {"on": True, "minutes": 10}, "ping": {"on": False},
        "rules": {"on": True, "v": 2, "lines": ["Be nice"]}, "appeals": {"on": True, "contact": "mail"},
        "discord_msg_id": "123", "last_players": 3})
    D.save_roles([{"id": "c_abc123", "name": "Helper", "perms": ["players", "bogus", "mods"]},
                  {"id": "c_unused99", "name": "Nobody has it", "perms": ["map"]},
                  {"id": "bad id", "name": "Broken", "perms": ["players"]}])
    users = copy.deepcopy(USERS) + [
        {"name": "helper.h", "role": "c_abc123", "hash": "made-up-hash", "totp": "JBSWY3DPEHPK3PXP",
         "discord": {"id": "999999999999999999", "name": "helper#1"}},
        {"name": "bad name!", "role": "admin"}, {"name": "x", "role": "admin"}, {"name": "owner.like", "role": "owner"}]
    users[0].update(hash="made-up-hash", totp="JBSWY3DPEHPK3PXP")
    D.save_users(users)
    out = {"with team": _json(_export(w, "m", False)[1], "easyserver-data.json")}
    w.use("s2")
    out["s2 (no meta, the team sees other roles)"] = _json(_export(w, "s2", False)[1], "easyserver-data.json")
    w.use("main")
    # more than 16 MiB of data: player_notes is left out
    inst.meta["player_notes"] = {"Alice": "n" * (D.EXPORT_DATA_MAX + 10)}
    out["too big: player notes left out"] = _json(_export(w, "big", False)[1], "easyserver-data.json")
    inst.meta["player_notes"] = {"Alice": "short"}
    # the team can not be read: the export is still made, without a team
    err = io.StringIO()
    w.patch(D, "load_users", lambda: (_ for _ in ()).throw(ValueError("boom")))
    with contextlib.redirect_stderr(err):
        out["team can not be read"] = _json(_export(w, "noteam", False)[1], "easyserver-data.json")
    out["team can not be read: stderr"] = err.getvalue()
    return out


@E.case("E-4")
def e4(w):
    """ServerConfig.toml inside the zip: the AuthKey blanked whatever the quoting, line ends, a missing file."""
    inst = w.inst()
    out = {}
    configs = (
        ("the config of the inputs (CRLF, two keys, a Description that says AuthKey)", w.read_input(STATS, "export-config.toml", binary=True)),
        ("already empty", b'[General]\nAuthKey = ""\nName = "x"\n'),
        ("no AuthKey line", b'[General]\nName = "x"\n'),
        ("triple quotes over two lines", b'[General]\nAuthKey = """abc\ndef"""\nName = "x"\n'),
        ("single quotes, upper case name, no spaces", b"[General]\nAUTHKEY='abc'\nName = 'x'\n"),
        ("bare value and a comment", b"[General]\nAuthKey = abc # my key\nName = \"x\"\n"),
        ("indented, tab before the equals sign", b"[General]\n   AuthKey\t= \"abc\"\n"),
        ("a UTF-8 mark and no line feed at the end", b'\xef\xbb\xbf[General]\nAuthKey = "abc"'),
        ("mixed line ends", b'[General]\r\nName = "x"\nAuthKey = "k"\r\n'),
        ("not UTF-8", b'[General]\nName = "caf\xe9"\nAuthKey = "k"\n'),
        ("empty file", b""))
    for label, raw in configs:
        with open(inst.CONFIG, "wb") as f:
            f.write(raw)
        out[label] = _export(w, "m", False, False)[1]["ServerConfig.toml"].decode("utf-8")
    os.remove(inst.CONFIG)
    out["no config file"] = _export(w, "m", False, False)[1]["ServerConfig.toml"].decode("utf-8")
    return out


@E.case("E-5")
def e5(w):
    """Which files travel in games/ (and which not), smallest first, and what a full export leaves out."""
    inst = _setup_main(w, mods=False)
    stats_before = sorted(n for n in os.listdir(inst.STATS_DIR) if os.path.isfile(os.path.join(inst.STATS_DIR, n)))
    names, files = _export(w, "m", False, True)
    games = [n[len("games/"):] for n in names if n.startswith("games/")]
    constants = {"STATS_EXPORT": list(D.STATS_EXPORT), "GAMES_SKIP": sorted(D.GAMES_SKIP), "GAMES_MAX": D.GAMES_MAX,
                 "EXPORT_GAMES_TOTAL": D.EXPORT_GAMES_TOTAL, "EXPORT_DATA_MAX": D.EXPORT_DATA_MAX}

    def same(n):
        with open(os.path.join(inst.STATS_DIR, n), "rb") as f:
            return files["games/" + n] == f.read()
    out = {"constants": constants, "in games/ (in order)": games,
           "plain files in the folder that did not go into games/": sorted(set(stats_before) - set(games)),
           "bytes of games/ files equal the files": all(same(n) for n in games),
           "data json games_left_out": _json(files, "easyserver-data.json").get("games_left_out")}
    out["games_name_ok"] = {n: D.games_name_ok(n) for n in (
        "records.tsv", "a.json", "a.log", "a.txt", "A.TXT", "a.md", "bans.txt", "BANS.txt", "Bans.TXT", "online.json", "Online.JSON",
        "ping.txt", "afk.txt", "rules.txt", "appeals.txt", "actions.txt", "chatlang.tsv", "x" * 64 + ".txt", "x" * 65 + ".txt",
        "a b.txt", "größe.txt", ".txt", "a.tsv.txt", "a..txt", "-.txt", "ｂans.txt", "")}
    # the total of games/ is full: the biggest files are left out, smallest first, ties by name
    sizes = {n: os.path.getsize(os.path.join(inst.STATS_DIR, n)) for n in games}
    out["sizes of the game files"] = sizes
    with mock.patch.object(D, "EXPORT_GAMES_TOTAL", 100):
        names2, files2 = _export(w, "full", False, True)
    out["total of 100 bytes: in games/"] = [n[len("games/"):] for n in names2 if n.startswith("games/")]
    out["total of 100 bytes: left out"] = _json(files2, "easyserver-data.json").get("games_left_out")
    with mock.patch.object(D, "GAMES_MAX", 40):
        names3, files3 = _export(w, "one", False, True)
    out["one file at most 40 bytes: in games/"] = [n[len("games/"):] for n in names3 if n.startswith("games/")]
    out["one file at most 40 bytes: left out"] = _json(files3, "easyserver-data.json").get("games_left_out")
    names4, files4 = _export(w, "nogames", False, False)
    out["without games"] = {"has games/": any(n.startswith("games/") for n in names4),
                            "left out": _json(files4, "easyserver-data.json").get("games_left_out")}
    return out


class GoldenFiles(unittest.TestCase):
    def test_files(self):
        golden.run_cases(self, G)

    def test_export(self):
        golden.run_cases(self, E)


if __name__ == "__main__":
    unittest.main()
