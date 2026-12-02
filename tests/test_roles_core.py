"""Discord role rewards (1.23.0), work package 1 "rewards-core": the settings and ledger files, the role checks
(the allow-list RW_SAFE, channel overwrites), who should have which role (rw_wanted, with the holds that keep a bad
read from taking roles back) and what to change (rw_plan: two-recount takes, re-give wait, absent members).
Plain logic only: nothing here talks to Discord (urlopen is blocked in every test)."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import harness
from harness import D

GID = "100000000000000001"
BOT_ROLE = "200000000000000001"
R1, R2, R3 = "300000000000000001", "300000000000000002", "300000000000000003"
UID = {"Alice": "400000000000000001", "Bob": "400000000000000002", "Carol": "400000000000000003",
       "Dave": "400000000000000004", "Erin": "400000000000000005"}
VIEW_SEND = str((1 << 10) | (1 << 11))
SRC_FILES = ("badges.tsv", "seasons.tsv", "champs.tsv", "champfinal.tsv", "champ.tsv", "games.txt")


def role(rid, pos=1, perms=VIEW_SEND, managed=False, tags=None, name="Role"):
    r = {"id": rid, "name": name, "position": pos, "permissions": perms, "managed": managed}
    if tags is not None:
        r["tags"] = tags
    return r


def guild_roles(*extra):
    return [role(GID, 0, VIEW_SEND, name="@everyone"), role(BOT_ROLE, 10, str(D.PERM_MANAGE_ROLES), name="Bot"),
            role(R1, 2, name="Racer"), role(R2, 3, name="Winner"), role(R3, 4, "0", name="Plain")] + list(extra)


def _no_net(*a, **k):
    raise AssertionError("role rewards core must not use the network")


class Base(unittest.TestCase):
    def setUp(self):
        harness.start()
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        self.tmp = tempfile.mkdtemp(prefix="es-roles-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        for n in SRC_FILES:
            p = self.path(n)
            if os.path.exists(p):
                keep = os.path.join(self.tmp, "keep-" + n)
                shutil.move(p, keep)
                self.addCleanup(shutil.move, keep, p)
            self.addCleanup(self.rm, n)
        self.t = 1764700000
        self.top = []
        for p in (mock.patch.object(D, "RW_FILE", os.path.join(self.tmp, "discord_rewards.json")),
                  mock.patch.object(D, "RW_GIVEN_FILE", os.path.join(self.tmp, "discord_rewards_given.json")),
                  mock.patch.object(D, "DLINKS_FILE", os.path.join(self.tmp, "discord_links.json")),
                  mock.patch.object(D, "now", lambda: self.t),
                  mock.patch.object(D, "playtime_top", lambda inst, days=30, n=10: [{"name": x} for x in self.top[:n]]),
                  mock.patch.object(D.urllib.request, "urlopen", _no_net)):
            p.start()
            self.addCleanup(p.stop)
        self.links = {}
        for n in ("Alice", "Bob", "Carol"):
            self.link(n)
        self.mem = D.rw_mem()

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

    def cfg(self, *rewards, on=True):
        D.rw_save_cfg({"on": on, "per_min": 10, "gid": GID, "rewards": list(rewards)})
        return D.rw_cfg()

    def problems(self, roles=(R1, R2, R3), **over):
        d = {r: None for r in roles}
        d.update(over)
        return d

    def step(self, cfg=None, problems=None, dt=0, recount=True):
        """One worker pass done by hand: recount (want_at = now), plan, and apply the plan to the ledger."""
        self.t += dt
        cfg = cfg or D.rw_cfg()
        led = D.rw_ledger()
        if recount or not hasattr(self, "_want"):
            self._want, self._stats, self._want_at = D.rw_wanted(cfg, led, self.mem, t=self.t) + (self.t,)
        plan = D.rw_plan(self._want, led, problems or self.problems(), cfg, mem=self.mem, t=self.t, want_at=self._want_at)
        t = self.t

        def change(led):
            for x in plan["drop"] + plan["drop_had"] + plan["drop_hand"]:
                D.rw_led_remove(led, x["uid"], x["role"])
            for x in plan["take"]:
                D.rw_led_remove(led, x["uid"], x["role"])
                self.mem["taken"][(x["uid"], x["role"])] = t
            for x in plan["give"]:
                D.rw_led_put(led, "given", {"uid": x["uid"], "role": x["role"], "name": x["name"], "why": x["why"],
                                            "t": t, "chk": t}, GID)
            for uid, role_, why in plan["rewhy"]:
                k, row = D.rw_led_find(led, uid, role_)
                row["why"] = why
        D.rw_ledger_edit(change)
        self.mem["missing"] = plan["missing"]
        return plan

    def gives(self, plan):
        return sorted((x["name"], x["role"]) for x in plan["give"])

    def takes(self, plan):
        return sorted((x["name"], x["role"], x["reason"]) for x in plan["take"])

    def given(self):
        return sorted((r["name"], r["role"]) for r in D.rw_ledger()["given"])


BADGE = {"id": "b0000001", "kind": "badge", "server": "main", "badge": "champ_win", "role": R1}
CHAMP = {"id": "c0000001", "kind": "champ", "server": "main", "role": R2}
SEASON = {"id": "d0000001", "kind": "season", "server": "main", "cat": "any", "role": R3}
SEASON_LAP = {"id": "d0000002", "kind": "season", "server": "main", "cat": "lap", "role": R1}
TOP_TIME = {"id": "e0000001", "kind": "board", "server": "main", "board": "time", "top": 3, "role": R1}
TOP_CHAMP = {"id": "e0000002", "kind": "board", "server": "main", "board": "champ", "top": 2, "role": R2}


def champs_line(name, winner, ended, cid):
    return "%s\t%s\t50\t5\t%d\t%d\t%s\tleague\n" % (name, winner, ended - 1000, ended, cid)


def season_lines(month, rows):
    return "".join("%s\t%s\tRing\t%s\t%s\n" % (month, cat, name, val) for cat, name, val in rows)


# ============================================================================= settings and ledger files
class Files(Base):
    def test_defaults_and_nothing_written(self):
        self.assertEqual(D.rw_cfg(), {"on": False, "per_min": 10, "gid": "", "rewards": []})
        self.assertEqual(D.rw_ledger(), {"gid": "", "given": [], "had": [], "hand": []})
        D.rw_wanted(D.rw_cfg(), mem=self.mem)
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        with open(D.RW_FILE, "w") as f:
            f.write("{damaged")
        self.assertEqual(D.rw_cfg()["rewards"], [])

    def test_bad_rewards_are_left_out(self):
        good = [BADGE, CHAMP, SEASON, SEASON_LAP, TOP_TIME, TOP_CHAMP]
        bad = [dict(BADGE, id="b0000002", kind="event"), dict(BADGE, id="b0000003", badge="nope"),
               dict(TOP_TIME, id="e0000003", top=0), dict(TOP_TIME, id="e0000004", top=11),
               dict(TOP_TIME, id="e0000005", top=True), dict(TOP_TIME, id="e0000006", board="drift"),
               dict(SEASON, id="d0000003", cat="money"), dict(BADGE, id="b0000004", role="12"),
               dict(BADGE, id="B0000005"), dict(BADGE, id="b0000006", server="../x"), dict(BADGE), "x", None]
        D.write_json(D.RW_FILE, {"on": "yes", "per_min": 31, "gid": "abc", "rewards": good + bad})
        c = D.rw_cfg()
        self.assertEqual([r["id"] for r in c["rewards"]], [r["id"] for r in good])
        self.assertEqual((c["on"], c["per_min"], c["gid"]), (False, 10, ""))
        D.write_json(D.RW_FILE, {"on": True, "per_min": 30, "rewards": [dict(BADGE, id="%08x" % i) for i in range(25)]})
        self.assertEqual((len(D.rw_cfg()["rewards"]), D.rw_cfg()["per_min"], D.rw_cfg()["on"]), (D.RW_MAX, 30, True))
        D.rw_save_cfg({"on": True, "per_min": 0, "gid": GID, "rewards": [BADGE, {"kind": "x"}], "extra": 1})
        self.assertEqual(D.read_json(D.RW_FILE, {}), {"v": 1, "on": True, "per_min": 10, "gid": GID, "rewards": [BADGE]})
        self.assertRegex(D.rw_new_id(), r"^[a-f0-9]{8}$")

    def test_ledger_rows_and_writes(self):
        self.cfg(BADGE)
        row = {"uid": UID["Alice"], "role": R1, "name": "Alice", "why": [BADGE["id"], "bad"], "t": 5, "chk": 6}
        D.write_json(D.RW_GIVEN_FILE, {"gid": GID, "given": [row, dict(row), {"uid": "x", "role": R1}],
                                       "had": [dict(row, uid=UID["Bob"]), {"uid": UID["Alice"], "role": R1, "t": 1}],
                                       "hand": [{"uid": UID["Carol"], "role": R2, "t": 3, "token": "fake-token"}]})
        led = D.rw_ledger()
        self.assertEqual(led["given"], [dict(row, why=[BADGE["id"]])])
        self.assertEqual(led["had"], [{"uid": UID["Bob"], "role": R1, "t": 5, "chk": 6}])
        self.assertEqual(led["hand"], [{"uid": UID["Carol"], "role": R2, "t": 3}])
        self.assertTrue(D.rw_ledger_edit(lambda l: D.rw_led_remove(l, UID["Bob"], R1)))
        with open(D.RW_GIVEN_FILE, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("token", text)
        self.assertNotIn(UID["Bob"], text)
        # no rows: the file goes
        self.assertTrue(D.rw_ledger_edit(lambda l: [l[k].clear() for k in ("given", "had", "hand")]))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        # off and nothing given: the file goes too
        self.cfg(BADGE, on=False)
        D.rw_ledger_edit(lambda l: D.rw_led_put(l, "had", {"uid": UID["Bob"], "role": R1, "t": 1, "chk": 1}, GID))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))

    def test_ledger_cap(self):
        with mock.patch.object(D, "RW_GIVEN_MAX", 3):
            D.write_json(D.RW_GIVEN_FILE, {"given": [{"uid": "4%017d" % i, "role": R1, "name": "n", "why": [], "t": i}
                                                     for i in range(5)]})
            self.assertEqual(len(D.rw_ledger()["given"]), 3)

    def test_generation_stops_a_stale_write(self):
        """Critic's race: "Turn off and keep roles" deletes the ledger while a pass is between two changes; the
        pass's next write must not bring the old rows back."""
        self.cfg(BADGE)
        put = lambda uid: (lambda l: D.rw_led_put(l, "given", {"uid": uid, "role": R1, "name": "A", "why": [], "t": 1, "chk": 1}, GID))
        gen = D.rw_gen()
        self.assertTrue(D.rw_ledger_edit(put(UID["Alice"]), gen))
        D.rw_ledger_forget()
        self.assertFalse(D.rw_ledger_edit(put(UID["Bob"]), gen))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertTrue(D.rw_ledger_edit(put(UID["Bob"]), D.rw_gen()))
        self.assertEqual([r["uid"] for r in D.rw_ledger()["given"]], [UID["Bob"]])
        gen = D.rw_gen()
        D.rw_gen_bump()
        self.assertFalse(D.rw_ledger_edit(put(UID["Carol"]), gen))

    def test_labels(self):
        with mock.patch.dict(D.INSTANCES, {"main": self.inst}, clear=True):
            self.assertEqual(D.rw_label(CHAMP), "Last championship winner")
            self.assertEqual(D.rw_label(SEASON), "Season winner")
            self.assertEqual(D.rw_label(SEASON_LAP), "Season winner: Fastest lap")
            self.assertEqual(D.rw_label(BADGE), "Badge: Trophy winner")
            self.assertEqual(D.rw_label(TOP_TIME), "Top 3: Most played (last 30 days)")
            self.assertEqual(D.rw_label(TOP_CHAMP), "Top 2: Championship standings (now)")
        self.assertEqual(D.rw_label(CHAMP, multi=True), "Last championship winner (%s)" % D.clean_msg(self.inst.name))
        self.assertEqual(D.rw_label(dict(CHAMP, server="gone1"), multi=True), "Last championship winner (gone1)")


# ============================================================================= role safety
class Roles(Base):
    def setUp(self):
        super().setUp()
        self.roles = D.rw_parse_roles(guild_roles(), GID)
        self.can, self.btop = D.rw_bot_perms(self.roles, [BOT_ROLE], GID)

    def why(self, rid, roles=None, gate=frozenset()):
        return D.rw_role_problem(rid, GID, roles or self.roles, self.btop, gate)

    def with_role(self, r, channels=None):
        return D.rw_parse_roles(guild_roles(r), GID, channels)

    def test_bot_permissions(self):
        self.assertEqual((self.can, self.btop), (True, 10))
        roles = D.rw_parse_roles(guild_roles(role("200000000000000002", 12, str(1 << 3))), GID)
        self.assertEqual(D.rw_bot_perms(roles, ["200000000000000002"], GID), (True, 12))
        roles = D.rw_parse_roles([role(GID, 0, VIEW_SEND), role(BOT_ROLE, 5, VIEW_SEND)], GID)
        self.assertEqual(D.rw_bot_perms(roles, [BOT_ROLE], GID), (False, 5))
        roles = D.rw_parse_roles([role(GID, 0, str(D.PERM_MANAGE_ROLES))], GID)
        self.assertEqual(D.rw_bot_perms(roles, [], GID), (True, 0))      # through @everyone (no role to give, though)

    def test_plain_roles_pass(self):
        for rid in (R1, R2, R3):
            self.assertIsNone(self.why(rid), rid)

    def test_each_problem(self):
        X = "300000000000000009"
        cases = [(role(X, 2, str(1 << 3)), "danger"),                          # Administrator
                 (role(X, 2, str(D.PERM_MANAGE_ROLES)), "danger"),
                 (role(X, 2, str((1 << 10) | (1 << 2))), "danger"),            # Ban Members
                 (role(X, 2, managed=True), "managed"),
                 (role(X, 2, tags={"premium_subscriber": None}), "managed"),
                 (role(X, 2, perms=3), "danger"),                              # not a digit string
                 (role(X, 2, perms="12abc"), "danger"),
                 (role(X, 10), "above"), (role(X, 11), "above")]
        for r, key in cases:
            self.assertEqual(self.why(X, self.with_role(r)), key, r)
        r = role(X, 2)
        del r["managed"]                                                       # unsure: refused
        self.assertEqual(self.why(X, self.with_role(r)), "managed")
        self.assertEqual(self.why(GID), "everyone")
        self.assertEqual(self.why("300000000000000099"), "gone")
        self.assertEqual(self.why(R1, gate={R1}), "gate")
        old = self.inst.meta.get("discord_gate")
        self.addCleanup(lambda: self.inst.meta.__setitem__("discord_gate", old) if old is not None else self.inst.meta.pop("discord_gate", None))
        self.inst.meta["discord_gate"] = {"on": False, "role": R2}             # any server's gate role, on or off
        self.assertEqual(D.rw_role_problem(R2, GID, self.roles, self.btop), "gate")
        self.assertIsNone(D.rw_role_problem(R1, GID, self.roles, self.btop))
        self.assertIn("Administrator, Ban Members or Manage Roles", D.RW_WHY["danger"])
        self.assertEqual(set(D.RW_WHY), {"gone", "everyone", "managed", "danger", "channel", "above", "gate", "reserved"})

    def test_allow_list(self):
        """Critic's test 24: only bits on the allow-list pass; any other bit, also ones Discord may add later, is
        "danger"."""
        X = "300000000000000009"
        self.assertIsNone(self.why(X, self.with_role(role(X, 2, VIEW_SEND))))
        for bit in (1, 2, 3, 4, 5, 7, 13, 17, 19, 22, 23, 24, 27, 28, 29, 30, 33, 34, 40, 41, 43, 44, 47, 48, 51, 52, 55, 62):
            self.assertEqual(self.why(X, self.with_role(role(X, 2, str((1 << bit) | (1 << 10))))), "danger", bit)
            self.assertFalse(D.RW_SAFE & (1 << bit), bit)
        for bit in (0, 6, 8, 9, 10, 11, 12, 14, 15, 16, 18, 20, 21, 25, 26, 31, 32, 35, 36, 37, 38, 39, 42, 45, 46, 49, 50):
            self.assertIsNone(self.why(X, self.with_role(role(X, 2, str(1 << bit)))), bit)
        self.assertEqual(D.RW_INVITE_PERMS, D.INVITE_PERMS | (1 << 28))

    def test_channel_overwrites(self):
        X = "300000000000000009"
        ch = lambda allow, typ=0, rid=X: [{"id": "1", "permission_overwrites": [{"id": rid, "type": typ, "allow": allow, "deny": "0"}]},
                                          {"id": "2"}, "junk"]
        self.assertEqual(self.why(X, self.with_role(role(X, 2), ch(str(1 << 13)))), "channel")       # Manage Messages
        self.assertEqual(self.why(X, self.with_role(role(X, 2), ch(str(1 << 4)))), "channel")        # Manage Channel
        self.assertEqual(self.why(X, self.with_role(role(X, 2), ch("weird"))), "channel")
        self.assertIsNone(self.why(X, self.with_role(role(X, 2), ch(str(1 << 10)))))                 # only View Channel
        self.assertIsNone(self.why(X, self.with_role(role(X, 2), ch(str(1 << 13), typ=1))))          # a member overwrite
        self.assertIsNone(self.why(X, self.with_role(role(X, 2), ch(str(1 << 13), rid=R1))))         # another role
        self.assertEqual(self.why(R1, self.with_role(role(X, 2), ch(str(1 << 13), rid=R1))), "channel")
        self.assertIsNone(self.why(X, self.with_role(role(X, 2), {"not": "a list"})))

    def test_bad_role_lists_are_errors(self):
        for bad in ({"roles": []}, None, "x", [role(R1, 2)], []):
            with self.assertRaises(ValueError):
                D.rw_parse_roles(bad, GID)
        roles = D.rw_parse_roles([role(GID, 0), role(R1, 2, name="Bad\x00name" + "x" * 300), "junk", {"id": "1"}], GID)
        self.assertEqual(set(roles), {GID, R1})
        self.assertEqual(len(roles[R1]["name"]), 100)
        self.assertNotIn("\x00", roles[R1]["name"])


# ============================================================================= who gets which role
class Giving(Base):
    def test_badge_holders_only_linked_exact_names(self):
        self.link("Dave", member=False)
        self.link("Kevin", uid="400000000000000009")         # a look-alike name (Kelvin sign)
        self.link("Guest123", uid="400000000000000008")
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"), ("Carol", "km_100"), ("Dave", "champ_win"),
                    ("Zed", "champ_win"), ("Guest123", "champ_win"), ("Kevin", "champ_win"))
        cfg = self.cfg(BADGE)
        plan = self.step(cfg)
        self.assertEqual(self.gives(plan), [("Alice", R1), ("Bob", R1)])
        st = self._stats[BADGE["id"]]
        self.assertEqual((st["state"], st["linked"], st["unlinked"]), ("ok", 2, 2))      # Dave (left) and Zed
        self.assertEqual(plan["give"][0]["why"], [BADGE["id"]])
        self.assertEqual(plan["waiting"], 2)

    def test_exact_name(self):
        """Critic's test 21: a badge holder "alice" is not the Discord account that linked "Alice"."""
        self.badges(("alice", "champ_win"))
        plan = self.step(self.cfg(BADGE))
        self.assertEqual(plan["give"], [])
        self.assertEqual((self._stats[BADGE["id"]]["linked"], self._stats[BADGE["id"]]["unlinked"]), (0, 1))

    def test_champion(self):
        self.write("champs.tsv", champs_line("Autumn cup", "Bob", 1764000000, "aaaa000001") +
                   champs_line("Winter cup", "Alice", 1764500000, "aaaa000002"))
        plan = self.step(self.cfg(CHAMP))
        self.assertEqual(self.gives(plan), [("Alice", R2)])

    def test_season_any_and_one_category(self):
        self.write("seasons.tsv", season_lines("2026-10", [("lap", "Carol", "61000")]) +
                   season_lines("2026-11", [("lap", "Alice", "60000"), ("wins", "Bob", "12"), ("trap", "Zed", "250")]))
        plan = self.step(self.cfg(SEASON, SEASON_LAP))
        self.assertEqual(self.gives(plan), [("Alice", R1), ("Alice", R3), ("Bob", R3)])

    def test_top_most_played(self):
        self.top = ["Carol", "Zed", "Alice", "Bob"]
        plan = self.step(self.cfg(TOP_TIME))
        self.assertEqual(self.gives(plan), [("Alice", R1), ("Carol", R1)])
        # counted again only every 6 hours
        self.top = ["Bob"]
        self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(sorted(n for (u, r), w in self._want.items() for n in [w["name"]]), ["Alice", "Carol"])
        self.step(dt=D.RW_BOARD_EVERY)
        self.assertEqual([w["name"] for w in self._want.values()], ["Bob"])

    def test_top_championship_standings(self):
        g = D.read_games_cfg()
        D.write_champ_file([{"name": n, "points": p, "races": 3, "wins": 0, "podiums": 0}
                            for n, p in (("Bob", 30), ("Zed", 20), ("Alice", 10))], 3, g.get("champ_id") or "")
        plan = self.step(self.cfg(TOP_CHAMP))
        self.assertEqual(self.gives(plan), [("Bob", R2)])
        self.assertEqual(self._stats[TOP_CHAMP["id"]]["unlinked"], 1)
        D.write_champ_file([], 0, g.get("champ_id") or "")                    # no round yet: nobody
        self.step(dt=D.RW_BOARD_EVERY)
        self.assertEqual(self._want, {})

    def test_two_rewards_one_role_one_pair(self):
        """Test 13: one role in rewards of two servers is one pair; it stays while any reward wants it."""
        two = D.Instance("rwtwo", {"name": "Second"})
        os.makedirs(two.STATS_DIR, exist_ok=True)
        self.addCleanup(shutil.rmtree, two.SERVER_DIR, True)
        with mock.patch.dict(D.INSTANCES, {"rwtwo": two}):
            other = dict(BADGE, id="b0000009", server="rwtwo")
            self.badges(("Alice", "champ_win"))
            self.badges(("Alice", "champ_win"), inst=two)
            cfg = self.cfg(BADGE, other)
            plan = self.step(cfg)
            self.assertEqual(len(plan["give"]), 1)
            self.assertEqual(sorted(plan["give"][0]["why"]), sorted([BADGE["id"], other["id"]]))
            self.badges(("Bob", "champ_win"))                                    # main's reason ends for Alice
            for _ in range(4):
                plan = self.step(dt=D.RW_WANT_EVERY)
                self.assertNotIn(("Alice", R1), [(x["name"], x["role"]) for x in plan["take"]])
            self.assertIn(("Alice", R1), self.given())
            self.badges(("Bob", "champ_win"), inst=two)                          # both end
            took = []
            for _ in range(5):
                took += self.takes(self.step(dt=D.RW_WANT_EVERY))
            self.assertEqual(took, [("Alice", R1, "nolonger")])

    def test_cap(self):
        """Test 14: more than 300 linked holders: the reward gives nobody (no half-given reward)."""
        links = {}
        for i in range(301):
            n = "P%03d" % i
            links[n.lower()] = {"name": n, "uid": "5%017d" % i, "member": True}
        D.write_json(D.DLINKS_FILE, links)
        self.badges(*[("P%03d" % i, "champ_win") for i in range(301)])
        plan = self.step(self.cfg(BADGE))
        self.assertEqual(plan["give"], [])
        self.assertEqual(self._stats[BADGE["id"]]["state"], "too_many")
        self.assertEqual(self._stats[BADGE["id"]]["why"], "More than 300 linked players have this. Pick a rarer badge.")

    def test_ledger_full(self):
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"), ("Carol", "champ_win"))
        self.cfg(BADGE)
        D.rw_ledger_edit(lambda l: D.rw_led_put(l, "had", {"uid": UID["Erin"], "role": R2, "t": 1, "chk": 1}, GID))
        with mock.patch.object(D, "RW_GIVEN_MAX", 2):
            led = D.rw_ledger()
            want, _ = D.rw_wanted(D.rw_cfg(), led, self.mem, t=self.t)
            want[(UID["Erin"], R2)] = {"name": "Erin", "why": ["x"]}
            plan = D.rw_plan(want, led, self.problems(), D.rw_cfg(), mem=self.mem, t=self.t, want_at=self.t)
        self.assertTrue(plan["full"])
        self.assertEqual(len(plan["give"]), 1)


# ============================================================================= taking back (plan results)
class Taking(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))

    def test_new_champion(self):
        self.write("champs.tsv", champs_line("Autumn cup", "Alice", 1764000000, "aaaa000001"))
        self.step(self.cfg(CHAMP))
        self.assertEqual(self.given(), [("Alice", R2)])
        self.write("champs.tsv", champs_line("Autumn cup", "Alice", 1764000000, "aaaa000001") +
                   champs_line("Winter cup", "Bob", 1764500000, "aaaa000002"))
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual((self.gives(plan), self.takes(plan)), ([("Bob", R2)], []))    # the take waits one recount
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(self.takes(plan), [("Alice", R2, "nolonger")])
        self.assertEqual(plan["take"][0]["reward"], CHAMP["id"])
        # the newest one is deleted: the next newest that is left has it again (after the re-give wait)
        self.write("champs.tsv", champs_line("Autumn cup", "Alice", 1764000000, "aaaa000001"))
        plan = self.step(dt=D.RW_REGIVE_WAIT)
        self.assertEqual(self.gives(plan), [("Alice", R2)])

    def test_new_season(self):
        self.write("seasons.tsv", season_lines("2026-10", [("lap", "Alice", "60000")]))
        self.step(self.cfg(SEASON))
        self.write("seasons.tsv", season_lines("2026-10", [("lap", "Alice", "60000")]) +
                   season_lines("2026-11", [("lap", "Carol", "59000")]))
        self.step(dt=D.RW_WANT_EVERY)
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(self.takes(plan), [("Alice", R3, "nolonger")])
        self.assertEqual(self.given(), [("Carol", R3)])

    def test_unlink_takes_at_once(self):
        self.step(self.cfg(BADGE))
        self.unlink("Alice")
        plan = self.step(dt=5)
        self.assertEqual(self.takes(plan), [("Alice", R1, "link")])
        self.link("Alice")
        self.assertEqual(self.step(dt=D.RW_WANT_EVERY - 10)["give"], [])            # the re-give wait (10 minutes)
        self.assertEqual(self.gives(self.step(dt=D.RW_REGIVE_WAIT)), [("Alice", R1)])

    def test_owner_unlink_and_other_name_and_left(self):
        self.step(self.cfg(BADGE))
        self.links["bob"]["member"] = False                                        # left the Discord
        self.link("Alice", uid=UID["Erin"])                                         # Alice's name now another account
        D.write_json(D.DLINKS_FILE, self.links)
        plan = self.step(dt=5)
        self.assertEqual(self.takes(plan), [("Alice", R1, "link"), ("Bob", R1, "link")])
        self.assertEqual(self.gives(plan), [("Alice", R1)])                         # to the account linked now
        self.assertEqual(plan["give"][0]["uid"], UID["Erin"])

    def test_badge_line_removed_two_recounts(self):
        """Critic's test 20."""
        self.step(self.cfg(BADGE))
        self.badges(("Alice", "champ_win"))
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual((plan["take"], [r["name"] for r in plan["wait"]]), ([], ["Bob"]))
        self.assertEqual(plan["waiting"], 0)
        # a pass without a new recount, however late, doesn't count as the second recount
        self.assertEqual(self.step(dt=D.RW_WANT_EVERY, recount=False)["take"], [])
        plan = self.step(dt=1)
        self.assertEqual(self.takes(plan), [("Bob", R1, "nolonger")])

    def test_line_comes_back_between_recounts(self):
        self.step(self.cfg(BADGE))
        self.badges(("Alice", "champ_win"))
        self.step(dt=D.RW_WANT_EVERY)
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(self.mem["missing"], {})
        self.badges(("Alice", "champ_win"))
        self.assertEqual(self.step(dt=D.RW_WANT_EVERY)["take"], [])                # counting starts again

    def test_reward_deleted(self):
        self.step(self.cfg(BADGE, CHAMP))
        plan = self.step(self.cfg(CHAMP), dt=5)
        self.assertEqual(self.takes(plan), [("Alice", R1, "removed"), ("Bob", R1, "removed")])

    def test_role_changed(self):
        self.step(self.cfg(BADGE))
        plan = self.step(self.cfg(dict(BADGE, role=R2)), dt=5)
        self.assertEqual(self.takes(plan), [("Alice", R1, "removed"), ("Bob", R1, "removed")])
        self.assertEqual(self.gives(plan), [("Alice", R2), ("Bob", R2)])

    def test_server_deleted(self):
        two = D.Instance("rwtwo", {"name": "Second"})
        os.makedirs(two.STATS_DIR, exist_ok=True)
        self.addCleanup(shutil.rmtree, two.SERVER_DIR, True)
        other = dict(BADGE, id="b0000009", server="rwtwo", role=R2)
        with mock.patch.dict(D.INSTANCES, {"rwtwo": two}):
            self.badges(("Carol", "champ_win"), inst=two)
            self.step(self.cfg(other))
            self.assertEqual(self.given(), [("Carol", R2)])
        plan = self.step(dt=5)
        self.assertEqual(self.takes(plan), [("Carol", R2, "removed")])
        self.assertEqual(self._stats[other["id"]], {"state": "server_gone", "linked": 0, "unlinked": 0,
                                                    "why": "This server was deleted. Remove the reward."})

    def test_turned_off(self):
        self.step(self.cfg(BADGE))
        cfg = self.cfg(BADGE, on=False)
        led = D.rw_ledger()
        plan = D.rw_plan({}, led, self.problems(), cfg, mem=self.mem, t=self.t)     # the worker wants nobody while off
        self.assertEqual(self.takes(plan), [("Alice", R1, "off"), ("Bob", R1, "off")])

    def test_paused_and_gone_roles(self):
        """Test 10's plan half: a role with a problem pauses its reward (no give, no take); a gone role's rows are
        dropped without a call."""
        self.step(self.cfg(BADGE, dict(CHAMP, role=R2)))
        self.write("champs.tsv", champs_line("Cup", "Carol", 1764000000, "aaaa000001"))
        self.badges(("Alice", "champ_win"))
        self.step(dt=D.RW_WANT_EVERY, problems=self.problems(**{R1: "danger", R2: "danger"}))
        plan = self.step(dt=D.RW_WANT_EVERY, problems=self.problems(**{R1: "danger", R2: "danger"}))
        self.assertEqual((plan["take"], plan["give"]), ([], []))
        self.assertEqual([r["name"] for r in plan["paused"]], ["Bob"])
        plan = self.step(dt=5, problems=self.problems(**{R1: "gone"}))
        self.assertEqual(plan["take"], [])
        self.assertEqual(sorted(r["name"] for r in plan["drop"]), ["Alice", "Bob"])
        self.assertEqual(self.gives(plan), [("Carol", R2)])
        # a role missing from the problems list is never "gone"
        led = D.rw_ledger()
        plan = D.rw_plan({}, led, {}, D.rw_cfg(), mem=self.mem, t=self.t)
        self.assertEqual((plan["drop"], plan["take"], len(plan["paused"])), ([], [], 1))

    def test_had_and_hand_rows(self):
        """Test 7's plan half: a role someone already had is never given or taken; one removed by hand isn't given
        again until the reason ends and comes back."""
        cfg = self.cfg(BADGE)
        D.rw_ledger_edit(lambda l: (D.rw_led_put(l, "had", {"uid": UID["Alice"], "role": R1, "t": 1, "chk": 1}, GID),
                                    D.rw_led_put(l, "hand", {"uid": UID["Bob"], "role": R1, "t": 1}, GID)))
        plan = self.step(cfg)
        self.assertEqual((plan["give"], plan["take"], plan["drop_had"], plan["drop_hand"]), ([], [], [], []))
        self.badges(("Carol", "champ_win"))
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(plan["take"], [])
        self.assertEqual(([r["uid"] for r in plan["drop_had"]], [r["uid"] for r in plan["drop_hand"]]), ([UID["Alice"]], [UID["Bob"]]))
        self.badges(("Bob", "champ_win"))
        plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertIn(("Bob", R1), self.gives(plan))

    def test_absent_member_and_regive_wait(self):
        self.cfg(BADGE)
        self.mem["absent"][UID["Alice"]] = self.t
        self.mem["taken"][(UID["Bob"], R1)] = self.t - 60
        self.assertEqual(self.step()["give"], [])
        self.assertEqual(self.gives(self.step(dt=D.RW_REGIVE_WAIT)), [("Bob", R1)])
        self.assertEqual(self.gives(self.step(dt=D.RW_ABSENT_WAIT)), [("Alice", R1)])

    def test_takes_come_oldest_first(self):
        cfg = self.cfg(BADGE)
        D.rw_ledger_edit(lambda l: [D.rw_led_put(l, "given", {"uid": UID[n], "role": R1, "name": n, "why": [BADGE["id"]],
                                                              "t": t, "chk": t}, GID) for n, t in (("Bob", 9), ("Alice", 5), ("Carol", 7))])
        plan = D.rw_plan({}, D.rw_ledger(), self.problems(), dict(cfg, on=False), mem=self.mem, t=self.t)
        self.assertEqual([x["name"] for x in plan["take"]], ["Alice", "Carol", "Bob"])


# ============================================================================= a bad read never takes a role back
class Holds(Base):
    def setUp(self):
        super().setUp()
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.step(self.cfg(BADGE))
        self.assertEqual(self.given(), [("Alice", R1), ("Bob", R1)])

    def run_recounts(self, n):
        out = []
        for _ in range(n):
            out += self.takes(self.step(dt=D.RW_WANT_EVERY))
        return out

    def test_read_raises(self):
        """Test 15: a reader that fails keeps the holders."""
        self.write("seasons.tsv", season_lines("2026-11", [("lap", "Carol", "60000")]))
        self.step(self.cfg(BADGE, SEASON))
        with mock.patch.object(D, "read_seasons", mock.Mock(side_effect=OSError("locked"))):
            self.assertEqual(self.run_recounts(5), [])
            st = self._stats[SEASON["id"]]
            self.assertEqual(st["state"], "error")
            self.assertTrue(st["why"].startswith("Couldn't read the results: OSError"))
        self.assertIn(("Carol", R3), self.given())

    def test_empty_read_once(self):
        """Critic's test 19: shared_read gives "" for badges.tsv once (locked): no take, state "error"."""
        real = D.shared_read
        calls = []

        def once(path, limit=1024 * 1024):
            if path.endswith("badges.tsv") and not calls:
                calls.append(path)
                return ""
            return real(path, limit)
        with mock.patch.object(D, "shared_read", once):
            plan = self.step(dt=D.RW_WANT_EVERY)
        self.assertEqual(calls and plan["take"], [])
        self.assertEqual(self._stats[BADGE["id"]], {"state": "error", "linked": 2, "unlinked": 0,
                                                    "why": "Couldn't read the results: badges.tsv"})
        self.assertEqual(self.run_recounts(3), [])
        self.assertEqual(self._stats[BADGE["id"]]["state"], "ok")

    def test_file_gone(self):
        os.rename(self.path("badges.tsv"), self.path("badges.tsv.away"))
        self.addCleanup(self.rm, "badges.tsv.away")
        self.assertEqual(self.run_recounts(2), [])                                  # held twice
        self.assertEqual(self._stats[BADGE["id"]]["state"], "error")
        os.rename(self.path("badges.tsv.away"), self.path("badges.tsv"))           # back: nothing happened
        self.assertEqual(self.run_recounts(3), [])
        self.assertEqual(self.mem["holds"], {})
        os.remove(self.path("badges.tsv"))                                          # really gone
        self.assertEqual(self.run_recounts(3), [])                                  # 2 holds, then believed (wait)
        self.assertEqual(self._stats[BADGE["id"]]["state"], "ok")
        self.assertEqual(self.run_recounts(1), [("Alice", R1, "nolonger"), ("Bob", R1, "nolonger")])

    def test_sudden_nobody_is_believed_after_three(self):
        self.badges(("Zed", "km_100"))
        self.assertEqual(self.run_recounts(3), [])
        self.assertEqual(len(self.run_recounts(1)), 2)

    def test_file_at_cap_holds(self):
        line = "Zed\tkm_100\t1764000000\n"
        self.write("badges.tsv", "Alice\tchamp_win\t1764000000\n" + line * (2 * 1024 * 1024 // len(line) + 1))
        self.assertEqual(self.run_recounts(6), [])
        self.assertEqual(self._stats[BADGE["id"]]["why"], "Couldn't read the results: badges.tsv")

    def test_damaged_standings_hold(self):
        self.top = []
        g = D.read_games_cfg()
        D.write_champ_file([{"name": "Alice", "points": 10, "races": 1, "wins": 1, "podiums": 1}], 1, g.get("champ_id") or "")
        self.step(self.cfg(TOP_CHAMP))
        self.assertIn(("Alice", R2), self.given())
        self.write("champ.tsv", "garbage line that is no row\n")
        took = []
        for _ in range(4):
            took += self.takes(self.step(dt=D.RW_BOARD_EVERY))
        self.assertEqual(took, [])
        self.assertEqual(self._stats[TOP_CHAMP["id"]]["why"], "Couldn't read the results: champ.tsv")

    def test_preview_copy_leaves_worker_memory(self):
        before = repr(self.mem)
        import copy
        D.rw_wanted(D.rw_cfg(), D.rw_ledger(), copy.deepcopy(self.mem), t=self.t + 99999)
        self.assertEqual(repr(self.mem), before)


# ============================================================================= review: damaged input, bursts, memory
class Review(Base):
    def test_damaged_settings_with_lists_dont_crash(self):
        D.write_json(D.RW_FILE, {"on": True, "rewards": [dict(BADGE, badge=[]), dict(SEASON, cat={}),
                                                         dict(TOP_TIME, board=["time"]), CHAMP]})
        self.assertEqual([r["id"] for r in D.rw_cfg()["rewards"]], [CHAMP["id"]])

    def test_overwrites_that_arent_a_list(self):
        X = "300000000000000009"
        for ows in (5, "x", {"id": X}, None):
            roles = D.rw_parse_roles(guild_roles(role(X, 2)), GID, [{"id": "1", "permission_overwrites": ows}])
            self.assertEqual(roles[X]["chan"], 0)

    def test_damaged_ledger_is_kept_aside(self):
        self.cfg(BADGE)
        with open(D.RW_GIVEN_FILE, "w") as f:
            f.write("{damaged")
        kept = os.path.splitext(D.RW_GIVEN_FILE)[0] + ".damaged.json"
        self.addCleanup(lambda: os.path.exists(kept) and os.remove(kept))
        noted = list(D.DAMAGED_JSON)
        self.addCleanup(lambda: D.DAMAGED_JSON.__setitem__(slice(None), noted))
        self.assertEqual(D.rw_ledger()["given"], [])                 # a read alone moves nothing
        self.assertFalse(os.path.exists(kept))
        D.rw_ledger_edit(lambda l: D.rw_led_put(l, "given", {"uid": UID["Bob"], "role": R1, "name": "Bob", "why": [],
                                                             "t": 1, "chk": 1}, GID))
        with open(kept) as f:
            self.assertEqual(f.read(), "{damaged")

    def test_burst_of_recounts_doesnt_believe_a_hold(self):
        """Wakes (/link) can start recounts 5 s apart: three of them must not make a missing file believed."""
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.step(self.cfg(BADGE))
        self.rm("badges.tsv")
        for _ in range(6):
            self.step(dt=5)
            self.assertEqual(self._stats[BADGE["id"]]["state"], "error")
        took = []
        for _ in range(3):
            took += self.takes(self.step(dt=D.RW_WANT_EVERY))
        self.assertEqual(sorted(took), [("Alice", R1, "nolonger"), ("Bob", R1, "nolonger")])

    def test_empty_leaderboard_is_read_again(self):
        """A leaderboard that suddenly reads empty isn't kept for 6 hours: the second recount reads again."""
        self.top = ["Alice", "Bob"]
        self.step(self.cfg(TOP_TIME))
        self.assertEqual(self.given(), [("Alice", R1), ("Bob", R1)])
        self.top = []
        self.step(dt=D.RW_BOARD_EVERY)                                    # one bad read: nobody
        self.top = ["Alice", "Bob"]
        self.assertEqual(self.step(dt=D.RW_WANT_EVERY)["take"], [])       # read again, not the cached "nobody"
        self.assertEqual(self.mem["missing"], {})

    def test_memory_of_deleted_rewards_goes(self):
        self.top = ["Alice"]
        self.step(self.cfg(TOP_TIME))
        self.assertIn(TOP_TIME["id"], self.mem["boards"])
        self.step(self.cfg(BADGE), dt=5)
        self.assertNotIn(TOP_TIME["id"], self.mem["boards"])
        self.assertNotIn(TOP_TIME["id"], self.mem["last"])


if __name__ == "__main__":
    unittest.main()
