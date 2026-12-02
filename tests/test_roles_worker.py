"""Discord role rewards (1.23.0), work package 2 "rewards-worker": the REST worker (DiscordBot.rw_pass and its
helpers rw_check, rw_call, rw_loop) against a fake Discord on 127.0.0.1. Nothing here reaches the real Discord:
DISCORD_API points at the fake, and the bot token is "fake-token"."""
import http.server
import io
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

import harness
from harness import D

GID = "100000000000000001"
GID2 = "100000000000000002"
BOT_UID = "900000000000000001"
BOT_ROLE = "200000000000000001"
R1, R2, R3 = "300000000000000001", "300000000000000002", "300000000000000003"
UID = {"Alice": "400000000000000001", "Bob": "400000000000000002", "Carol": "400000000000000003",
       "Dave": "400000000000000004", "Erin": "400000000000000005"}
VIEW_SEND = str((1 << 10) | (1 << 11))
TOKEN = "fake-token"
SRC_FILES = ("badges.tsv", "seasons.tsv", "champs.tsv", "champfinal.tsv", "champ.tsv", "games.txt")

BADGE = {"id": "b0000001", "kind": "badge", "server": "main", "badge": "champ_win", "role": R1}
CHAMP = {"id": "c0000001", "kind": "champ", "server": "main", "role": R2}
SEASON = {"id": "d0000001", "kind": "season", "server": "main", "cat": "any", "role": R3}
SEASON_LAP = {"id": "d0000002", "kind": "season", "server": "main", "cat": "lap", "role": R1}
TOP_TIME = {"id": "e0000001", "kind": "board", "server": "main", "board": "time", "top": 3, "role": R1}
TOP_CHAMP = {"id": "e0000002", "kind": "board", "server": "main", "board": "champ", "top": 2, "role": R2}


def role(rid, pos=1, perms=VIEW_SEND, managed=False, name="Role"):
    return {"id": rid, "name": name, "position": pos, "permissions": perms, "managed": managed}


def guild_roles(gid=GID):
    return [role(gid, 0, VIEW_SEND, name="@everyone"), role(BOT_ROLE, 10, str(D.PERM_MANAGE_ROLES), name="Bot"),
            role(R1, 2, name="Racer"), role(R2, 3, name="Winner"), role(R3, 4, "0", name="Plain")]


def champs_line(name, winner, ended, cid):
    return "%s\t%s\t50\t5\t%d\t%d\t%s\tleague\n" % (name, winner, ended - 1000, ended, cid)


def season_lines(month, rows):
    return "".join("%s\t%s\tRing\t%s\t%s\n" % (month, cat, name, val) for cat, name, val in rows)


class FakeDiscord:
    """Guild roles, members (with their roles), channels, and PUT/DELETE of a member's role. fail: [(method,
    path part, status, body)] answered once instead."""

    def __init__(self):
        self.calls, self.fail = [], []
        self.roles, self.members, self.channels = {}, {}, {}
        self.hook = None
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                code, out = fake.handle(self.command, self.path[len("/api"):], body, dict(self.headers))
                raw = json.dumps(out).encode() if out is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PATCH = do_DELETE = do_PUT = go

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/api" % self.srv.server_address[1]

    def handle(self, method, path, body, headers):
        self.calls.append({"m": method, "p": path, "reason": headers.get("X-Audit-Log-Reason"),
                           "auth": headers.get("Authorization")})
        if self.hook:
            self.hook(method, path)
        for i, (m, p, code, out) in enumerate(self.fail):
            if m == method and p in path:
                del self.fail[i]
                return code, out
        m = re.fullmatch(r"/guilds/(\d+)/(roles|channels)", path)
        if m and method == "GET":
            if m.group(1) not in self.roles:
                return 404, {"code": 10004}
            return 200, (self.roles if m.group(2) == "roles" else self.channels).get(m.group(1), [])
        m = re.fullmatch(r"/guilds/(\d+)/members/(\d+)(?:/roles/(\d+))?", path)
        if not m:
            return 404, {"code": 0}
        gid, uid, rid = m.groups()
        mem = self.members.get((gid, uid))
        if mem is None:
            return 404, {"code": 10007, "message": "Unknown Member"}
        if not rid and method == "GET":
            return 200, {"user": {"id": uid}, "roles": sorted(mem)}
        if rid and rid not in {r["id"] for r in self.roles.get(gid, [])}:
            return 404, {"code": 10011, "message": "Unknown Role"}
        if method == "PUT":
            mem.add(rid)
        elif method == "DELETE":
            mem.discard(rid)
        else:
            return 405, {"code": 0}
        return 204, None

    def writes(self):
        return [(c["m"], c["p"]) for c in self.calls if c["m"] in ("PUT", "DELETE")]

    def puts(self):
        return sorted(re.search(r"members/(\d+)/roles/(\d+)", p).groups() for m, p in self.writes() if m == "PUT")

    def deletes(self):
        return sorted(re.search(r"members/(\d+)/roles/(\d+)", p).groups() for m, p in self.writes() if m == "DELETE")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = FakeDiscord()

    @classmethod
    def tearDownClass(cls):
        cls.api.srv.shutdown()

    def setUp(self):
        harness.start()
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        self.tmp = tempfile.mkdtemp(prefix="es-roles-w-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        for n in SRC_FILES:
            p = self.path(n)
            if os.path.exists(p):
                keep = os.path.join(self.tmp, "keep-" + n)
                shutil.move(p, keep)
                self.addCleanup(shutil.move, keep, p)
            self.addCleanup(self.rm, n)
        api = self.api
        api.calls[:], api.fail[:] = [], []
        api.roles, api.channels, api.hook = {GID: guild_roles()}, {GID: []}, None
        api.members = {(GID, BOT_UID): {BOT_ROLE}}
        for n, u in UID.items():
            api.members[(GID, u)] = set()
        self.t = 1764700000
        self.top = []
        self.notes = []
        bot = self.bot = D.APP.bot
        fresh = D.DiscordBot(D.APP)
        keys = [k for k in vars(fresh) if k.startswith(("rw_", "_rw_"))] + ["state", "user_id"]
        keep = {k: getattr(bot, k) for k in keys}
        self.addCleanup(lambda: [setattr(bot, k, v) for k, v in keep.items()])
        for k in keys:
            setattr(bot, k, getattr(fresh, k))
        bot.state, bot.user_id = "online", BOT_UID
        for p in (mock.patch.object(D, "RW_FILE", os.path.join(self.tmp, "discord_rewards.json")),
                  mock.patch.object(D, "RW_GIVEN_FILE", os.path.join(self.tmp, "discord_rewards_given.json")),
                  mock.patch.object(D, "DLINKS_FILE", os.path.join(self.tmp, "discord_links.json")),
                  mock.patch.object(D, "ACTIVITY_FILE", os.path.join(self.tmp, "activity.jsonl")),
                  mock.patch.object(D, "DISCORD_API", api.url),
                  mock.patch.object(D, "now", lambda: self.t),
                  mock.patch.object(D, "playtime_top", lambda inst, days=30, n=10: [{"name": x} for x in self.top[:n]]),
                  mock.patch.object(D.APP.notifier, "add", lambda *a, **k: self.notes.append((a, k))),
                  mock.patch.dict(D.APP.settings.data, {"discord_bot": True, "discord_bot_guild": GID}),
                  mock.patch.dict(D.APP.secrets.cache, {"DISCORD_BOT_TOKEN": TOKEN})):
            p.start()
            self.addCleanup(p.stop)
        self.links = {}
        for n in ("Alice", "Bob", "Carol"):
            self.link(n)

    # ---------- helpers
    def path(self, n, inst=None):
        return os.path.join((inst or self.inst).STATS_DIR, n)

    def rm(self, n, inst=None):
        try:
            os.remove(self.path(n, inst))
        except OSError:
            pass

    def write(self, n, text, inst=None):
        with open(self.path(n, inst), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def link(self, name, member=True, uid=None):
        self.links[name.lower()] = {"name": name, "uid": uid or UID[name], "user": name.lower() + "_dc", "t": 1,
                                    "member": member, "roles": [], "checked": 1}
        D.write_json(D.DLINKS_FILE, self.links)

    def unlink(self, name):
        self.links.pop(name.lower(), None)
        D.write_json(D.DLINKS_FILE, self.links)

    def badges(self, *rows, inst=None):
        self.write("badges.tsv", "".join("%s\t%s\t1764000000\n" % r for r in rows), inst)

    def cfg(self, *rewards, on=True, per_min=10, gid=GID):
        D.rw_save_cfg({"on": on, "per_min": per_min, "gid": gid, "rewards": list(rewards)})
        return D.rw_cfg()

    def go(self, dt=0, woken=False):
        """One pass; the PUT/DELETE calls it sent."""
        self.t += dt
        self.api.calls[:] = []
        self.bot.rw_pass(woken)
        return self.api.writes()

    def given(self):
        return sorted((r["name"], r["role"]) for r in D.rw_ledger()["given"])

    def roles_of(self, name):
        return self.api.members.get((GID, UID[name]), set()) - {BOT_ROLE}

    def acts(self):
        try:
            with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []


# ============================================================================= off: nothing at all
class Off(Base):
    def test_off_writes_nothing_and_calls_nothing(self):
        """Test 1 (worker half): off with an empty ledger: no call, no file."""
        self.assertEqual(self.go(woken=True), [])
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.cfg(BADGE, on=False)                                 # saved but off
        self.badges(("Alice", "champ_win"))
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_leftover_ledger_of_an_earlier_off_goes_once(self):
        self.cfg(BADGE, on=False)
        D.write_json(D.RW_GIVEN_FILE, {"v": 1, "gid": GID, "given": [],
                                       "had": [{"uid": UID["Alice"], "role": R1, "t": 1, "chk": 1}], "hand": []})
        self.go()
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_bot_off_sends_nothing(self):
        self.cfg(BADGE)
        self.badges(("Alice", "champ_win"))
        for state in ("off", "connecting", "error"):
            self.bot.state = state
            self.go(woken=True)
        self.bot.state = "online"
        with mock.patch.dict(D.APP.secrets.cache, {"DISCORD_BOT_TOKEN": ""}):
            D.APP.secrets.cache.pop("DISCORD_BOT_TOKEN")
            self.go(woken=True)
        self.assertEqual(self.api.calls, [])
        self.bot.state = "off"
        self.assertEqual(self.bot.rw_status()["note"], "Role rewards are paused while the bot is off.")


# ============================================================================= giving
class Giving(Base):
    def test_every_kind_gives_to_linked_names_only(self):
        """Test 5: champion, season (any / one category), badge, top 3 most played, top 2 standings."""
        self.link("Dave", member=False)
        self.link("Kevin", uid="400000000000000009")          # a look-alike name (Kelvin sign)
        self.link("Guest123", uid="400000000000000008")
        for u in ("400000000000000009", "400000000000000008"):
            self.api.members[(GID, u)] = set()
        self.badges(("Alice", "champ_win"), ("Dave", "champ_win"), ("Zed", "champ_win"), ("Guest123", "champ_win"),
                    ("Kevin", "champ_win"))
        self.write("champs.tsv", champs_line("Autumn cup", "Carol", 1764000000, "aaaa000001") +
                   champs_line("Winter cup", "Bob", 1764500000, "aaaa000002"))
        self.write("seasons.tsv", season_lines("2026-11", [("lap", "Carol", "60000"), ("wins", "Alice", "12")]))
        self.cfg(BADGE, CHAMP, SEASON, SEASON_LAP, per_min=30)
        self.go(woken=True)
        self.assertEqual(self.api.puts(), sorted([(UID["Alice"], R1), (UID["Bob"], R2), (UID["Carol"], R3),
                                                 (UID["Alice"], R3), (UID["Carol"], R1)]))
        self.assertEqual(self.roles_of("Dave"), set())             # member False: never even read
        self.assertNotIn(("GET", "/guilds/%s/members/%s" % (GID, UID["Dave"])), [(c["m"], c["p"]) for c in self.api.calls])
        self.assertEqual(self.api.members[(GID, "400000000000000009")], set())
        self.assertEqual(self.api.members[(GID, "400000000000000008")], set())
        # the audit header: URL-encoded, the reward and the BeamMP name, never the token
        put = [c for c in self.api.calls if c["m"] == "PUT" and UID["Bob"] in c["p"]][0]
        self.assertEqual(urllib.parse.unquote(put["reason"]),
                         "BeamMP EasyServer role reward: Last championship winner (BeamMP: Bob)")
        self.assertNotIn(TOKEN, put["reason"])
        self.assertNotIn(" ", put["reason"])
        self.assertEqual(put["auth"], "Bot " + TOKEN)
        acts = [a["action"] for a in self.acts()]
        self.assertIn("Gave the Discord role Winner to Bob (Last championship winner)", acts)
        self.assertEqual({a["who"] for a in self.acts()}, {"Role rewards"})
        self.assertEqual(self.bot.rw_state, "ok")
        self.assertEqual(self.bot.rw_stats[BADGE["id"]]["unlinked"], 2)       # Dave (member False) and Zed
        self.assertEqual(self.bot.rw_status()["note"], "Up to date.")

    def test_leaderboards(self):
        self.top = ["Carol", "Zed", "Alice", "Bob"]
        g = D.read_games_cfg()
        D.write_champ_file([{"name": n, "points": p, "races": 3, "wins": 0, "podiums": 0}
                            for n, p in (("Bob", 30), ("Alice", 20), ("Carol", 10))], 3, g.get("champ_id") or "")
        self.cfg(TOP_TIME, TOP_CHAMP)
        self.go(woken=True)
        self.assertEqual(self.api.puts(), sorted([(UID["Carol"], R1), (UID["Alice"], R1), (UID["Bob"], R2), (UID["Alice"], R2)]))

    def test_role_already_there_is_had_and_never_removed(self):
        """Test 7: a member who already has the role: "had", no PUT, and never a DELETE."""
        self.api.members[(GID, UID["Alice"])].add(R1)
        self.badges(("Alice", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.assertEqual(self.api.writes(), [])
        led = D.rw_ledger()
        self.assertEqual([(r["uid"], r["role"]) for r in led["had"]], [(UID["Alice"], R1)])
        self.assertEqual(self.acts(), [])
        self.badges(("Bob", "champ_win"))
        self.unlink("Bob")
        for _ in range(4):
            self.go(dt=D.RW_WANT_EVERY, woken=True)
            self.assertEqual(self.api.deletes(), [])
        self.assertIn(R1, self.roles_of("Alice"))
        self.assertEqual(D.rw_ledger()["had"], [])                  # forgotten, not taken

    def test_a_failed_ledger_write_after_a_give_is_not_lost(self):
        """Security review of 1.23.0: Discord gave the role but the ledger write failed (on Windows a route reading
        the file at that moment makes the replace fail). The row must stay "given" - not turn into "had", which is
        never taken back."""
        self.badges(("Alice", "champ_win"))
        self.cfg(BADGE)
        real = D.rw_ledger_edit
        fails = [1]

        def flaky(change, gen=None, forgot=None):
            if fails and forgot is not None:
                fails.pop()
                raise PermissionError(13, "Access is denied")
            return real(change, gen, forgot)
        with mock.patch.object(D, "rw_ledger_edit", flaky):
            self.go(woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], R1)])
        self.assertEqual(self.bot.rw_state, "error")
        self.assertEqual(len(self.bot.rw_pending), 1)
        for _ in range(3):
            self.go(dt=D.RW_WANT_EVERY + 300, woken=True)
        led = D.rw_ledger()
        self.assertEqual([(r["uid"], r["role"]) for r in led["given"]], [(UID["Alice"], R1)])
        self.assertEqual(led["had"], [])
        self.assertEqual(self.bot.rw_pending, [])
        self.cfg(BADGE, on=False)                       # turn off with take back: the role goes
        D.rw_gen_bump()
        self.go(dt=60, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Alice"], R1)])

    def test_ledger_write_survives_a_short_lock(self):
        self.badges(("Alice", "champ_win"))
        self.cfg(BADGE)
        real, n = os.replace, [0]

        def busy(a, b):
            if b == D.RW_GIVEN_FILE and n[0] < 2:
                n[0] += 1
                raise PermissionError(13, "Access is denied")
            return real(a, b)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.os, "replace", busy):
            self.go(woken=True)
        self.assertEqual(n[0], 2)
        self.assertEqual(self.given(), [("Alice", R1)])

    def test_daily_check_hand_removed(self):
        """Test 7: removed by hand after the bot gave it -> "hand", no PUT again; when the reason ends the row goes,
        and when it comes again -> PUT."""
        self.badges(("Alice", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], R1)])
        self.api.members[(GID, UID["Alice"])].discard(R1)             # a moderator removes it
        self.go(dt=D.RW_CHECK_EVERY, woken=True)
        self.assertEqual(self.api.writes(), [])
        led = D.rw_ledger()
        self.assertEqual(([r["uid"] for r in led["hand"]], led["given"]), ([UID["Alice"]], []))
        for _ in range(3):
            self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        self.badges(("Bob", "champ_win"))                             # Alice's reason ends ("count" hold isn't hit: Bob)
        self.unlink("Bob")
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(D.rw_ledger()["hand"], [])
        self.badges(("Alice", "champ_win"))                           # and comes again
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], R1)])

    def test_daily_check_updates_chk_and_member_left(self):
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        del self.api.members[(GID, UID["Bob"])]                       # Bob left the Discord
        self.go(dt=D.RW_CHECK_EVERY)
        led = D.rw_ledger()
        self.assertEqual([(r["uid"], r["chk"]) for r in led["given"]], [(UID["Alice"], self.t)])
        self.assertEqual(self.api.writes(), [])


# ============================================================================= taking back
class Taking(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.assertEqual(self.given(), [("Alice", R1), ("Bob", R1)])

    def test_new_champion(self):
        self.write("champs.tsv", champs_line("Autumn cup", "Alice", 1764000000, "aaaa000001"))
        self.cfg(BADGE, CHAMP)
        self.go(woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], R2)])
        self.write("champs.tsv", champs_line("Autumn cup", "Alice", 1764000000, "aaaa000001") +
                   champs_line("Winter cup", "Carol", 1764500000, "aaaa000002"))
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual((self.api.puts(), self.api.deletes()), ([(UID["Carol"], R2)], []))   # first recount: waits
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Alice"], R2)])
        self.assertNotIn(R2, self.roles_of("Alice"))
        acts = [a["action"] for a in self.acts()]
        self.assertIn("Took back the Discord role Winner from Alice (no longer: Last championship winner)", acts)
        dl = [c for c in self.api.calls if c["m"] == "DELETE"][0]
        self.assertEqual(urllib.parse.unquote(dl["reason"]),
                         "BeamMP EasyServer role reward: Last championship winner (BeamMP: Alice)")

    def test_new_season(self):
        self.write("seasons.tsv", season_lines("2026-10", [("lap", "Alice", "60000")]))
        self.cfg(BADGE, SEASON)
        self.go(woken=True)
        self.write("seasons.tsv", season_lines("2026-10", [("lap", "Alice", "60000")]) +
                   season_lines("2026-11", [("lap", "Bob", "59000")]))
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(self.roles_of("Alice"), {R1})
        self.assertEqual(self.roles_of("Bob"), {R1, R3})

    def test_unlink_takes_at_once(self):
        """Tests 6 and 20: /unlink (do_unlink) -> DELETE at the next pass, no second recount needed."""
        self.bot.do_unlink(UID["Alice"])
        self.assertEqual(self.go(dt=D.RW_WAKE_GAP, woken=True), [("DELETE", "/guilds/%s/members/%s/roles/%s" % (GID, UID["Alice"], R1))])
        self.assertIn("Took back the Discord role Racer from Alice (link removed)", [a["action"] for a in self.acts()])

    def test_owner_unlink(self):
        self.unlink("Bob")                       # what post_discordgate_unlink does to the links file
        self.go(dt=D.RW_WAKE_GAP, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Bob"], R1)])

    def test_badge_line_removed_two_recounts(self):
        """Test 20: no DELETE at the first recount, a DELETE after RW_WANT_EVERY at the second; a line that comes
        back in between: no DELETE at all."""
        self.badges(("Alice", "champ_win"))
        self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        self.badges(("Alice", "champ_win"))
        self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Bob"], R1)])

    def test_reward_deleted_and_role_changed(self):
        self.cfg(dict(BADGE, role=R2))                                # role changed: old taken, new given
        self.go(dt=D.RW_WAKE_GAP, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Alice"], R1), (UID["Bob"], R1)])
        self.assertEqual(self.api.puts(), [(UID["Alice"], R2), (UID["Bob"], R2)])
        self.assertIn("Took back the Discord role Racer from Alice (reward removed)", [a["action"] for a in self.acts()])
        self.cfg()                                                    # reward deleted
        self.go(dt=D.RW_WAKE_GAP, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Alice"], R2), (UID["Bob"], R2)])
        self.assertEqual(self.given(), [])

    def test_server_removed(self):
        two = D.Instance("rwtwo", {"name": "Second"})
        os.makedirs(two.STATS_DIR, exist_ok=True)
        self.addCleanup(shutil.rmtree, two.SERVER_DIR, True)
        with mock.patch.dict(D.INSTANCES, {"rwtwo": two}):
            self.badges(("Carol", "champ_win"), inst=two)
            self.cfg(BADGE, dict(BADGE, id="b0000009", server="rwtwo", role=R3))
            self.go(dt=D.RW_WAKE_GAP, woken=True)
            self.assertEqual(self.api.puts(), [(UID["Carol"], R3)])
        self.go(dt=D.RW_WAKE_GAP, woken=True)                         # the server is gone now
        self.assertEqual(self.api.deletes(), [(UID["Carol"], R3)])
        self.assertEqual(self.bot.rw_stats["b0000009"]["state"], "server_gone")

    def test_takes_before_gives_and_pacing(self):
        """Test 8: takes come before gives in a pass; 25 gives at 10 a minute -> 10, 10, 5."""
        links = dict(self.links)
        names = ["P%02d" % i for i in range(25)]
        for i, n in enumerate(names):
            u = "5%017d" % i
            links[n.lower()] = {"name": n, "uid": u, "member": True}
            self.api.members[(GID, u)] = set()
        D.write_json(D.DLINKS_FILE, links)
        self.badges(*[(n, "champ_win") for n in names])                 # Alice and Bob lose it ...
        self.cfg(dict(BADGE, role=R2))                                  # ... at once: the role changed
        seen = []
        for i in range(4):
            w = self.go(dt=60, woken=True)
            seen.append(len(w))
            if i == 0:
                self.assertEqual([m for m, p in w[:2]], ["DELETE", "DELETE"])
                self.assertTrue(all(m == "PUT" for m, p in w[2:]))
        self.assertEqual(seen, [10, 10, 7, 0])
        self.assertEqual(len(self.given()), 25)

    def test_404_on_delete_drops_the_row(self):
        del self.api.members[(GID, UID["Alice"])]                       # left the Discord
        self.unlink("Alice")
        self.go(dt=D.RW_WAKE_GAP, woken=True)
        self.assertEqual(self.given(), [("Bob", R1)])
        self.assertEqual(self.bot.rw_state, "ok")


# ============================================================================= pacing across wakes
class Pacing(Base):
    def test_rolling_limit_across_wakes(self):
        """Test 18: five woken passes within one minute send at most per_min role changes."""
        links = {}
        for i in range(25):
            n, u = "P%02d" % i, "5%017d" % i
            links[n.lower()] = {"name": n, "uid": u, "member": True}
            self.api.members[(GID, u)] = set()
        D.write_json(D.DLINKS_FILE, links)
        self.badges(*[("P%02d" % i, "champ_win") for i in range(25)])
        self.cfg(BADGE)
        n = 0
        for _ in range(5):
            n += len(self.go(dt=D.RW_WAKE_GAP, woken=True))
        self.assertEqual(n, 10)
        self.assertEqual(self.bot.rw_waiting, 15)
        self.assertEqual(self.bot.rw_status()["note"], "15 changes waiting (at most 10 a minute).")
        n = len(self.go(dt=60 - 4 * D.RW_WAKE_GAP + 1))
        self.assertEqual(n, 10)

    def test_member_reads_are_limited_too(self):
        links = {}
        for i in range(40):
            links["p%02d" % i] = {"name": "P%02d" % i, "uid": "5%017d" % i, "member": True}   # not in the Discord
        D.write_json(D.DLINKS_FILE, links)
        self.badges(*[("P%02d" % i, "champ_win") for i in range(40)])
        self.cfg(BADGE, per_min=30)
        self.go(woken=True)
        self.assertEqual(len([c for c in self.api.calls if "/members/5" in c["p"]]), D.RW_READS)

    def test_absent_member_not_read_again_for_a_day(self):
        """Test 25: a 404 member is read once, then not again until a day later."""
        self.link("Dave")
        del self.api.members[(GID, UID["Dave"])]
        self.badges(("Dave", "champ_win"))
        self.cfg(BADGE)
        reads = lambda: [c for c in self.api.calls if c["p"].endswith(UID["Dave"])]
        self.go(woken=True)
        self.assertEqual(len(reads()), 1)
        for _ in range(3):
            self.go(dt=D.RW_WANT_EVERY, woken=True)
            self.assertEqual(reads(), [])
        self.go(dt=D.RW_ABSENT_WAIT, woken=True)
        self.assertEqual(len(reads()), 1)

    def test_regive_wait(self):
        """Test 22: /unlink then /link again within 10 minutes -> one DELETE, no PUT until 10 minutes later."""
        self.badges(("Alice", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.unlink("Alice")
        self.go(dt=D.RW_WAKE_GAP, woken=True)
        self.assertEqual(self.api.deletes(), [(UID["Alice"], R1)])
        self.link("Alice")
        for _ in range(5):
            self.assertEqual(self.go(dt=D.RW_WAKE_GAP, woken=True), [])
        self.go(dt=D.RW_REGIVE_WAIT, woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], R1)])


# ============================================================================= errors
class Errors(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)

    def test_429_waits(self):
        ev = self.bot.ev_wait_until
        self.api.fail.append(("PUT", "/roles/", 429, {"retry_after": 30}))
        self.go(woken=True)
        self.assertEqual(len(self.api.writes()), 1)
        self.assertEqual(self.bot.rw_wait_until, self.t + 30)
        self.assertEqual(self.go(dt=29, woken=True), [])
        self.assertEqual(self.api.calls, [])
        self.go(dt=1, woken=True)
        self.assertEqual(len(self.api.puts()), 2)
        self.assertEqual(self.bot.ev_wait_until, ev)                   # the events worker's wait is its own

    def test_no_manage_roles_is_perm(self):
        self.api.roles[GID][1]["permissions"] = VIEW_SEND               # the bot's role lost Manage Roles
        self.go(woken=True)
        self.assertEqual(self.api.writes(), [])
        self.assertEqual(self.bot.rw_state, "perm")
        st = self.bot.rw_status()
        self.assertEqual(st["note"], "The bot can't change roles. Give its role \"Manage Roles\" and drag it above the "
                                     "reward roles (Discord: Server Settings → Roles), then press Check again.")
        self.assertEqual([a[1] for a, k in self.notes], ["Discord role rewards need a permission"])
        self.go(dt=60, woken=True)                                       # no calls until the retry
        self.assertEqual(self.api.calls, [])
        self.go(dt=D.DC_PERM_RETRY, woken=True)                           # still missing: no second bell note
        self.assertEqual(len(self.notes), 1)
        self.api.roles[GID][1]["permissions"] = str(D.PERM_MANAGE_ROLES)
        self.bot.rw_perm_retry = 0                                       # what Check again / Save do
        self.go(dt=1, woken=True)
        self.assertEqual(len(self.api.puts()), 2)
        self.assertEqual(self.bot.rw_state, "ok")

    def test_403_on_role_read_is_perm(self):
        self.api.fail.append(("GET", "/roles", 403, {"code": 50001, "message": "Missing Access"}))
        self.go(woken=True)
        self.assertEqual(self.bot.rw_state, "perm")

    def test_403_on_one_member_is_hand(self):
        self.api.fail.append(("PUT", "/members/%s/" % UID["Alice"], 403, {"code": 50013, "message": "Missing Permissions"}))
        self.go(woken=True)
        led = D.rw_ledger()
        self.assertEqual([r["uid"] for r in led["hand"]], [UID["Alice"]])
        self.assertEqual([r["uid"] for r in led["given"]], [UID["Bob"]])
        bad = [a for a in self.acts() if not a["ok"]]
        self.assertEqual([a["action"] for a in bad], ["Discord refused the role Racer for Alice"])
        self.assertEqual(self.bot.rw_state, "ok")
        self.go(dt=D.RW_WANT_EVERY, woken=True)                         # no endless retry
        self.assertEqual(self.api.writes(), [])

    def test_403_with_the_permission_gone_is_perm(self):
        def hook(m, p):
            if m == "PUT":
                self.api.roles[GID][1]["permissions"] = VIEW_SEND
        self.api.hook = hook
        self.api.fail.append(("PUT", "/roles/", 403, {"code": 50013, "message": "Missing Permissions"}))
        self.go(woken=True)
        self.assertEqual(self.bot.rw_state, "perm")
        self.assertEqual(D.rw_ledger()["hand"], [])

    def test_500_is_error(self):
        self.api.fail.append(("GET", "/roles", 500, {"message": "oops"}))
        self.go(woken=True)
        self.assertEqual(self.bot.rw_state, "error")
        self.assertEqual(self.bot.rw_status()["note"], "Role rewards couldn't be updated: HTTP 500. Trying again in a few minutes.")
        self.assertEqual(self.go(dt=60, woken=True), [])
        self.assertEqual(self.api.calls, [])
        self.go(dt=300, woken=True)
        self.assertEqual(self.bot.rw_state, "ok")

    def test_role_list_without_everyone_is_an_error(self):
        self.go(woken=True)
        self.api.roles[GID] = [r for r in self.api.roles[GID] if r["id"] != GID]
        self.unlink("Alice")
        self.go(dt=D.RW_ROLES_EVERY, woken=True)
        self.assertEqual(self.bot.rw_state, "error")
        self.assertEqual(self.api.writes(), [])
        self.assertEqual(len(D.rw_ledger()["given"]), 2)

    def test_channels_403_goes_on(self):
        self.api.fail.append(("GET", "/channels", 403, {"code": 50001}))
        self.go(woken=True)
        self.assertEqual(len(self.api.puts()), 2)
        self.assertFalse(self.bot.rw_chan_ok)
        self.assertIn("Channel permissions couldn't be checked. Use roles that don't manage channels.",
                      self.bot.rw_status()["note"])


# ============================================================================= a file there but unreadable
class UnreadableFiles(Base):
    """Final pass of 1.23.0: a settings, links or ledger file that is there but can't be read for a moment must not
    be taken for empty ("turned off", "link removed", nothing given). The pass plans nothing and tries again."""

    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.assertEqual(self.given(), [("Alice", R1), ("Bob", R1)])

    def ledger_bytes(self):
        with open(D.RW_GIVEN_FILE, "rb") as f:
            return f.read()

    def locked(self, path):
        """open_shared fails for this file (a lock, a sharing violation) and works for every other one."""
        real = D.open_shared

        def opener(p, *a, **k):
            if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(path)):
                raise PermissionError(13, "Access is denied")
            return real(p, *a, **k)
        return mock.patch.object(D, "open_shared", opener)

    def assert_error(self, name):
        self.assertEqual(self.bot.rw_state, "error")
        self.assertEqual(self.bot.rw_status()["note"], "Role rewards couldn't be updated: %s can't be read. "
                                                       "Trying again in a few minutes." % name)

    def test_unreadable_settings_take_nothing(self):
        before = self.ledger_bytes()
        with self.locked(D.RW_FILE):
            self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        self.assertEqual(self.ledger_bytes(), before)
        self.assert_error("discord_rewards.json")
        with open(D.RW_FILE, "w", encoding="utf-8") as f:            # a half-saved hand edit
            f.write('{"on": tr')
        self.assertEqual(self.go(dt=300, woken=True), [])
        self.assertEqual(self.ledger_bytes(), before)
        self.assertEqual(self.roles_of("Alice"), {R1})
        self.assert_error("discord_rewards.json")

    def test_unreadable_links_take_nothing(self):
        before = self.ledger_bytes()
        with open(D.DLINKS_FILE, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        with self.locked(D.DLINKS_FILE):
            self.assertEqual(self.go(dt=300, woken=True), [])
        self.assertEqual(self.ledger_bytes(), before)
        self.assertEqual((self.roles_of("Alice"), self.roles_of("Bob")), ({R1}, {R1}))
        self.assert_error("discord_links.json")

    def test_unreadable_ledger_moves_nothing_to_had(self):
        before = self.ledger_bytes()
        with self.locked(D.RW_GIVEN_FILE):
            self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
            self.assertEqual(self.api.calls, [])
        self.assertEqual(self.ledger_bytes(), before)
        led = D.rw_ledger()
        self.assertEqual(len(led["given"]), 2)
        self.assertEqual(led["had"], [])
        self.assert_error("discord_rewards_given.json")

    def test_settings_locked_for_one_read_take_nothing(self):
        """Whichever read of the settings fails for a moment (and the next one works), nothing is taken back."""
        before = self.ledger_bytes()
        real, path = D.open_shared, os.path.normcase(os.path.abspath(D.RW_FILE))
        for n in (1, 2, 3):
            with self.subTest(n=n):
                seen = [0]

                def opener(p, *a, **k):
                    if os.path.normcase(os.path.abspath(p)) == path:
                        seen[0] += 1
                        if seen[0] == n:
                            raise PermissionError(13, "Access is denied")
                    return real(p, *a, **k)
                with mock.patch.object(D, "open_shared", opener):
                    self.assertEqual(self.go(dt=D.RW_WANT_EVERY + 300, woken=True), [])
                self.assertEqual(self.ledger_bytes(), before)
                self.assertEqual((self.roles_of("Alice"), self.roles_of("Bob")), ({R1}, {R1}))

    def test_missing_settings_still_mean_off(self):
        os.remove(D.RW_FILE)
        self.assertEqual(self.go(dt=60, woken=True),
                         [("DELETE", "/guilds/%s/members/%s/roles/%s" % (GID, UID[n], R1)) for n in ("Alice", "Bob")])
        self.assertIn("(role rewards turned off)", self.acts()[-1]["action"])
        self.assertNotEqual(self.bot.rw_state, "error")

    def test_readable_again_works_normally(self):
        with open(D.DLINKS_FILE, "w", encoding="utf-8") as f:
            f.write("{")
        self.go(dt=D.RW_WANT_EVERY, woken=True)
        self.assert_error("discord_links.json")
        self.assertEqual(self.go(dt=60, woken=True), [])            # the normal wait after an error
        self.assertEqual(self.api.calls, [])
        D.write_json(D.DLINKS_FILE, self.links)
        self.unlink("Bob")                                            # a real unlink: taken back at once
        self.assertEqual(self.go(dt=300, woken=True), [("DELETE", "/guilds/%s/members/%s/roles/%s" % (GID, UID["Bob"], R1))])
        self.assertEqual(self.bot.rw_state, "ok")
        self.assertEqual(self.given(), [("Alice", R1)])
        self.assertEqual(D.rw_ledger()["had"], [])


# ============================================================================= roles that become unsafe or go
class UnsafeRoles(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE, SEASON)
        self.go(woken=True)
        self.assertEqual(self.given(), [("Alice", R1), ("Bob", R1)])

    def test_role_becomes_admin_pauses(self):
        """Test 10: the role gets Administrator -> that reward pauses (no PUT, no DELETE)."""
        self.api.roles[GID][2]["permissions"] = str(D.PERM_ADMIN)
        self.badges(("Carol", "champ_win"))
        for _ in range(3):
            self.assertEqual(self.go(dt=D.RW_WANT_EVERY, woken=True), [])
        st = self.bot.rw_stats[BADGE["id"]]
        self.assertEqual(st["state"], "paused")
        self.assertIn("Administrator", st["why"])

    def test_channel_overwrite_pauses(self):
        self.api.channels[GID] = [{"id": "1", "permission_overwrites": [{"id": R1, "type": 0, "allow": str(1 << 13), "deny": "0"}]}]
        self.unlink("Alice")
        self.assertEqual(self.go(dt=D.RW_ROLES_EVERY, woken=True), [])
        self.assertEqual(self.bot.rw_stats[BADGE["id"]]["state"], "paused")

    def test_role_gone_drops_rows_with_one_note(self):
        self.api.roles[GID] = [r for r in self.api.roles[GID] if r["id"] != R1]
        self.go(dt=D.RW_ROLES_EVERY, woken=True)
        self.assertEqual(self.api.writes(), [])
        self.assertEqual(self.given(), [])
        self.assertEqual(self.bot.rw_stats[BADGE["id"]]["state"], "role_gone")
        notes = [(a[1], a[2]) for a, k in self.notes]
        self.assertEqual(notes, [("A reward role is gone", "The role for \"%s\" isn't in your Discord any more. Pick "
                                  "another one under Settings → Discord role rewards." % D.rw_label(BADGE))])
        self.go(dt=D.RW_ROLES_EVERY, woken=True)
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(self.notes[0][1], {"send": False})


# ============================================================================= turning off
class TurnOff(Base):
    def setUp(self):
        super().setUp()
        links = dict(self.links)
        for i in range(12):
            n, u = "P%02d" % i, "5%017d" % i
            links[n.lower()] = {"name": n, "uid": u, "member": True}
            self.api.members[(GID, u)] = set()
        self.links = links
        D.write_json(D.DLINKS_FILE, links)
        self.badges(*[("P%02d" % i, "champ_win") for i in range(12)])
        self.cfg(BADGE, per_min=30)
        self.go(woken=True)
        self.assertEqual(len(self.given()), 12)

    def test_take_back(self):
        """Test 11: off with take back -> DELETE of every given row over the passes, then the file goes."""
        self.cfg(BADGE, on=False, per_min=5)
        D.rw_gen_bump()
        n = []
        for _ in range(4):
            n.append(len(self.go(dt=60, woken=True)))
        self.assertEqual(n, [5, 5, 2, 0])
        self.assertTrue(all(m == "DELETE" for m, p in self.api.writes()))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertIn("(role rewards turned off)", self.acts()[-1]["action"])
        self.assertEqual(self.go(dt=60), [])
        self.assertEqual(self.api.calls, [])

    def test_keep_roles(self):
        self.cfg(BADGE, on=False)
        D.rw_ledger_forget()
        self.go(dt=60, woken=True)
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_take_back_keeps_paused_rows(self):
        self.api.roles[GID][2]["position"] = 20                         # Racer moved above the bot
        self.cfg(BADGE, on=False)
        self.go(dt=D.RW_ROLES_EVERY, woken=True)
        self.assertEqual(self.api.writes(), [])
        self.assertEqual(self.bot.rw_stuck, 12)
        self.assertEqual(len(self.given()), 12)

    def test_ledger_race(self):
        """Test 26: "Turn off and keep roles" while the worker is between two changes -> the file stays deleted."""
        self.cfg(BADGE, on=False)
        real = self.bot.rw_call
        n = [0]

        def call(method, path, kind, *a, **k):
            out = real(method, path, kind, *a, **k)
            if method == "DELETE":
                n[0] += 1
                if n[0] == 2:
                    D.rw_ledger_forget()           # the route, between two changes
            return out
        with mock.patch.object(self.bot, "rw_call", call):
            self.go(dt=60, woken=True)
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertEqual(n[0], 2)                   # the pass ended at once
        self.go(dt=60, woken=True)
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_turned_off_during_a_give_records_it_and_takes_it_back(self):
        """A role Discord already gave while the owner pressed "Turn off and take back roles" is still recorded, so
        the next pass takes it back (it is never left in Discord with no ledger row); no more gives that pass."""
        self.link("Dave")
        self.badges(*[("P%02d" % i, "champ_win") for i in range(12)] + [("Dave", "champ_win"), ("Erin", "champ_win")])
        self.link("Erin")
        real = self.bot.rw_call

        def call(method, path, kind, *a, **k):
            out = real(method, path, kind, *a, **k)
            if method == "PUT":
                self.cfg(BADGE, on=False, per_min=30)
                D.rw_gen_bump()                      # the route "off" with take back, right after the first PUT
            return out
        with mock.patch.object(self.bot, "rw_call", call):
            self.go(dt=60, woken=True)
        self.assertEqual(len(self.api.puts()), 1)               # the second give is not sent
        self.assertEqual(len(self.given()), 13)                 # the one Discord gave is recorded
        n = 0
        for _ in range(3):
            n += len(self.go(dt=60, woken=True))
        self.assertEqual(n, 13)
        self.assertEqual(self.roles_of("Dave") | self.roles_of("Erin"), set())
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_keep_roles_during_a_give_records_nothing(self):
        self.link("Dave")
        self.badges(*[("P%02d" % i, "champ_win") for i in range(12)] + [("Dave", "champ_win")])
        real = self.bot.rw_call

        def call(method, path, kind, *a, **k):
            out = real(method, path, kind, *a, **k)
            if method == "PUT":
                self.cfg(BADGE, on=False)
                D.rw_ledger_forget()                 # the route "off" keeping the roles
            return out
        with mock.patch.object(self.bot, "rw_call", call):
            self.go(dt=60, woken=True)
        self.assertEqual(self.api.puts(), [(UID["Dave"], R1)])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertEqual(self.go(dt=60, woken=True), [])

    def test_off_clears_a_stale_state(self):
        self.bot.rw_state, self.bot.rw_err = "other_guild", ""
        self.cfg(BADGE, on=False)
        D.rw_ledger_forget()
        self.go(dt=60)
        self.assertEqual(self.bot.rw_state, "")
        self.assertEqual(self.bot.rw_status(D.rw_cfg())["state"], "ok")


# ============================================================================= another guild
class OtherGuild(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        self.api.roles[GID2] = guild_roles(GID2)
        self.api.members[(GID2, BOT_UID)] = {BOT_ROLE}

    def test_guild_changed_pauses_with_no_call(self):
        """Tests 12 and 23: the bot answers in another guild: zero calls, rows kept, state "other_guild"."""
        with mock.patch.dict(D.APP.settings.data, {"discord_bot_guild": GID2}):
            self.unlink("Alice")
            for _ in range(3):
                self.go(dt=D.RW_ROLES_EVERY, woken=True)
                self.assertEqual(self.api.calls, [])
            self.assertEqual(len(D.rw_ledger()["given"]), 2)
            self.assertEqual(self.bot.rw_stats[BADGE["id"]]["state"], "other_guild")
            self.assertEqual(self.bot.rw_status()["note"], "Role rewards are paused: the bot now answers in another Discord "
                             "server. Point it back (Settings → Discord bot), or turn role rewards off and set them up again.")
            # the owner turns it off with take back: the DELETEs go to the guild the rows belong to
            self.cfg(BADGE, on=False)
            self.go(dt=60, woken=True)
        self.assertEqual(sorted(p for m, p in self.api.writes()),
                         ["/guilds/%s/members/%s/roles/%s" % (GID, UID[n], R1) for n in ("Alice", "Bob")])
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_take_back_in_a_guild_the_bot_left(self):
        with mock.patch.dict(D.APP.settings.data, {"discord_bot_guild": GID2}):
            self.cfg(BADGE, on=False)
            self.api.fail += [("DELETE", "/roles/", 403, {"code": 50001}), ("DELETE", "/roles/", 404, {"code": 10004})]
            self.go(dt=60, woken=True)
        self.assertEqual(len(self.api.writes()), 2)
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))


# ============================================================================= secrets and the audit header
class Secrets(Base):
    def test_token_never_written_anywhere(self):
        """Test 17 (worker half): not in the ledger, the settings file, the activity log or stderr."""
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.cfg(BADGE)
        err = io.StringIO()
        with mock.patch.object(D.sys, "stderr", err):
            self.go(woken=True)
            self.api.fail.append(("GET", "/roles", 500, {"message": TOKEN}))
            self.unlink("Alice")
            self.go(dt=D.RW_ROLES_EVERY, woken=True)
        for p in (D.RW_FILE, D.RW_GIVEN_FILE, D.ACTIVITY_FILE):
            with open(p, encoding="utf-8") as f:
                self.assertNotIn(TOKEN, f.read())
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertNotIn(TOKEN, json.dumps(self.bot.rw_status()))
        self.assertNotIn(TOKEN, json.dumps(self.bot.rw_stats))
        for c in self.api.calls:
            self.assertNotIn(TOKEN, c["reason"] or "")

    def test_audit_header_is_short_and_has_no_line_breaks(self):
        """Test 28: a 40-letter Cyrillic name and a long label: the encoded header is at most 512 characters."""
        name = "Ж" * 40
        text = D.RW_AUDIT % ("Badge: " + "Ш" * 120 + "\r\nX-Evil: 1", name)
        q = D.discord_audit_reason(text)
        self.assertLessEqual(len(q), 512)
        self.assertNotIn("\r", q)
        self.assertNotIn("\n", q)
        self.assertTrue(urllib.parse.unquote(q).startswith("BeamMP EasyServer role reward: Badge: ШШ"))
        self.assertTrue(text.startswith(urllib.parse.unquote(q)))
        self.assertEqual(D.discord_audit_reason("a b"), "a%20b")
        for n in (1, 2, 3, 4):                                      # 4-byte characters too: never over the limit
            q = D.discord_audit_reason(("😀" * n) * 200)
            self.assertLessEqual(len(q), 512)
            self.assertGreater(len(q), 500)
        # the real header that goes out
        self.link("Dave")
        self.badges(("Dave", "champ_win"))
        self.cfg(BADGE)
        self.go(woken=True)
        put = [c for c in self.api.calls if c["m"] == "PUT"][0]
        self.assertLessEqual(len(put["reason"]), 512)


if __name__ == "__main__":
    unittest.main()
