"""Discord role rewards (1.23.0), work package 3 "rewards-routes-and-linking": the owner-only routes
(/api/discordroles, /api/discordroles/preview), linking for servers without the gate or sign-up (/link and /unlink
registered, the link replies, discord.txt "link=" and no "name=" lines while the gate is off), and the wakes.
Everything runs against the fake Discord of test_roles_worker on 127.0.0.1; the bot token is "fake-token". The
command sync (sync_commands) is replaced by a recorder, so no thread can reach Discord after a test."""
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

import harness
from harness import D
from test_roles_worker import (BADGE, BOT_ROLE, CHAMP, GID, GID2, R1, R2, R3, SEASON, TOKEN, TOP_TIME, UID, VIEW_SEND,
                               Base, role)

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
APP_ID = "700000000000000001"
RA, RM, RMAN, RTAG, RHIGH, RGATE, RCHAN, RCHAN_OK, RGONE = (
    "310000000000000001", "310000000000000002", "310000000000000003", "310000000000000004", "310000000000000005",
    "310000000000000006", "310000000000000007", "310000000000000008", "310000000000000099")


class Routes(Base):
    def setUp(self):
        super().setUp()
        self.synced = []
        for p in (mock.patch.object(self.bot, "sync_commands", lambda token: self.synced.append(token)),
                  mock.patch.object(self.bot, "app_id", APP_ID),
                  mock.patch.dict(self.inst.meta, {"discord_gate": {"on": False, "role": ""}})):
            p.start()
            self.addCleanup(p.stop)
        dt = self.path("discord.txt")
        if os.path.exists(dt):
            keep = os.path.join(self.tmp, "keep-discord.txt")
            shutil.move(dt, keep)
            self.addCleanup(shutil.move, keep, dt)
        self.addCleanup(self.rm, "discord.txt")
        self.bot.rw_wake.clear()

    # ---------- helpers
    def call(self, fn, body=None):
        """(status, answer) of one route, called on a Handler with this JSON body."""
        h = D.Handler.__new__(D.Handler)
        h._json = dict(body or {})
        out = []
        h.send = lambda code, obj=None, **k: out.append((code, obj))
        h.fail = lambda code, msg, **k: out.append((code, msg))
        getattr(h, fn)({})
        self.assertEqual(len(out), 1, out)
        return out[0]

    def post(self, body):
        return self.call("post_discordroles", body)

    def save(self, *rewards, per_min=10):
        return self.post({"action": "save", "rewards": [dict(r) for r in rewards], "per_min": per_min})

    def turn_on(self):
        st, pv = self.call("get_discordroles_preview")
        self.assertEqual(st, 200, pv)
        st, r = self.post({"action": "on", "seen": pv["hash"]})
        self.assertEqual(st, 200, r)
        return r

    def dtxt(self, inst=None):
        p = self.path("discord.txt", inst)
        if not os.path.exists(p):
            return None
        with open(p, encoding="utf-8") as f:
            return f.read()


# ============================================================================= 1. off writes nothing
class Off(Routes):
    def test_get_writes_nothing_and_calls_nothing(self):
        st, r = self.call("get_discordroles")
        self.assertEqual(st, 200)
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertEqual(self.api.calls, [])
        self.assertEqual((r["on"], r["per_min"], r["rewards"], r["roles"], r["given"], r["max"]), (False, 10, [], [], 0, 20))
        self.assertEqual(r["bot"], "online")
        self.assertEqual(r["perm"], "unknown")
        self.assertEqual(r["note"], "")
        self.assertIn("permissions=%d" % D.RW_INVITE_PERMS, r["invite"])
        self.assertEqual({b["id"] for b in r["badges"]}, {b[0] for b in D.BADGES})
        self.assertEqual([b["id"] for b in r["boards"]], ["time", "champ"])
        self.assertEqual({c["id"] for c in r["season_cats"]}, set(D.SEASON_CATS))
        self.assertEqual(r["servers"][0]["id"], "main")

    def test_off_route_never_makes_the_settings_file(self):
        st, r = self.post({"action": "off", "take_back": False})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Role rewards are off. The roles the bot gave stay in Discord.")
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertIsNone(self.dtxt(), "discord.txt made while everything is off")
        self.assertEqual(self.api.calls, [])

    def test_off_with_take_back_and_nothing_given_doesnt_say_the_roles_stay(self):
        st, r = self.post({"action": "off"})                        # take back is the default
        self.assertEqual((st, r["note"]), (200, "Role rewards are off. No roles are left to take back."))
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertEqual(self.api.calls, [])

    def test_no_discord_txt_and_no_link_command_while_everything_is_off(self):
        D.write_dgate_all()
        self.assertIsNone(self.dtxt())
        names = [c["name"] for c in self.bot.commands()]
        self.assertNotIn("link", names)
        self.assertNotIn("unlink", names)

    def test_link_changes_wake_nothing_while_off(self):
        self.bot.do_unlink("400000000000000077")                 # anyone can send /unlink: no link, no wake
        self.assertFalse(self.bot.rw_wake.is_set())
        self.bot.do_unlink(UID["Alice"])                          # a real unlink, but role rewards are off
        self.assertFalse(self.bot.rw_wake.is_set())
        self.assertFalse(os.path.exists(D.RW_FILE))

    def test_bot_not_ready(self):
        self.bot.state = "connecting"
        st, r = self.call("get_discordroles")
        self.assertEqual((r["bot"], r["note"], r["roles"]), ("off", "Role rewards are paused while the bot is off.", []))
        self.assertEqual(self.save(BADGE), (400, "The bot is offline. Turn it on and wait until it says Online - "
                                                 "the role list comes from your Discord."))
        self.assertEqual(self.call("get_discordroles_preview")[0], 400)
        with mock.patch.dict(D.APP.settings.data, {"discord_bot_guild": ""}):
            self.assertEqual(self.save(BADGE), (400, "Set up the Discord bot first (Settings → Discord bot)."))
            self.assertEqual(self.post({"action": "on", "seen": "x"}),
                             (400, "Set up the Discord bot first (Settings → Discord bot)."))
            self.assertEqual(self.post({"action": "check"}), (400, "Set up the Discord bot first (Settings → Discord bot)."))
        self.assertEqual(self.api.calls, [])
        self.assertFalse(os.path.exists(D.RW_FILE))


# ============================================================================= 2. owner only
class OwnerOnlyTables(unittest.TestCase):
    def test_tables(self):
        for m, p in (("GET", "/api/discordroles"), ("GET", "/api/discordroles/preview"), ("HEAD", "/api/discordroles"),
                     ("POST", "/api/discordroles")):
            self.assertEqual(D.required_role(m, p), "owner", (m, p))
            self.assertEqual(D.perm_group(m, p), "owner", (m, p))
        self.assertEqual(D.api_handler_name("GET", "/api/discordroles/preview"), "get_discordroles_preview")
        for bad in ("/api/discord_roles", "/api/discordroles/", "/api/DiscordRoles", "/api/discordroles-preview",
                    "/api/discordroles_preview", "/api//discordroles"):
            self.assertIsNone(D.api_handler_name("GET", bad), bad)
        self.assertEqual(D.ACTION_LABELS["/api/discordroles"], "Discord role rewards: {action}")
        self.assertIn("action", D.SAFE_FIELDS)
        self.assertNotIn("discord_rewards", json.dumps(D.EXPORT_META_KEYS))


@unittest.skipUnless(HTTP, "live tests run on Linux")
class OwnerOnlyHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        tmp = os.path.join(harness.TMP, "roles-routes-http")
        os.makedirs(tmp, exist_ok=True)
        self.addCleanup(shutil.rmtree, tmp, True)
        for p in (mock.patch.object(D, "RW_FILE", os.path.join(tmp, "discord_rewards.json")),
                  mock.patch.object(D, "RW_GIVEN_FILE", os.path.join(tmp, "discord_rewards_given.json"))):
            p.start()
            self.addCleanup(p.stop)

    def test_only_the_owner(self):
        o = self.owner
        st, r, _ = o.call("/api/roles", {"action": "save", "name": "Everything", "perms": list(D.PERM_IDS)})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        self.addCleanup(o.call, "/api/roles", {"action": "delete", "id": rid})
        clients = []
        for name, rl in (("rwadmin", "admin"), ("rwmod", "moderator"), ("rwviewer", "viewer"), ("rwcustom", rid)):
            o.call("/api/users", {"action": "delete", "name": name})
            st, r, _ = o.call("/api/users", {"action": "add", "name": name, "role": rl, "password": name + "-password-1"})
            self.assertEqual(st, 200, r)
            self.addCleanup(o.call, "/api/users", {"action": "delete", "name": name})
            c = harness.Client(self.base)
            self.assertEqual(c.login(name + "-password-1", name), 200)
            clients.append((name, c))
        for name, c in clients:
            self.assertEqual(c.call("/api/discordroles")[0], 403, name)
            self.assertEqual(c.call("/api/discordroles/preview")[0], 403, name)
            self.assertEqual(c.call("/api/discordroles", method="HEAD")[0], 403, name)
            for act in ("save", "on", "off", "check"):
                self.assertEqual(c.call("/api/discordroles", {"action": act, "rewards": [], "take_back": False})[0], 403,
                                 (name, act))
        self.assertFalse(os.path.exists(D.RW_FILE))
        # the owner: GET works; a POST without the CSRF header doesn't
        st, r, _ = o.call("/api/discordroles")
        self.assertEqual(st, 200, r)
        self.assertNotIn(TOKEN, json.dumps(r))
        nocsrf = harness.Client(self.base)
        nocsrf.jar, nocsrf.op = o.jar, o.op
        self.assertEqual(nocsrf.call("/api/discordroles", {"action": "off", "take_back": False})[0], 403)
        # other spellings never reach the routes; a trailing "/" is the same route (paths are normalised first)
        admin = clients[0][1]
        for bad in ("/api/discord_roles", "/api/DiscordRoles", "/api/discordroles-preview", "/api/discordroles_preview",
                    "/api/discordroles/preview/", "/api/discordroles/", "/api/discordroles//preview"):
            self.assertIn(admin.call(bad)[0], (403, 404), bad)
            self.assertIn(admin.call(bad, {"action": "off", "take_back": False})[0], (403, 404), bad)
        for bad in ("/api/discord_roles", "/api/DiscordRoles", "/api/discordroles-preview", "/api/discordroles_preview"):
            self.assertIn(o.call(bad)[0], (403, 404), bad)
        st, r, _ = o.call("/api/discordroles", {"action": "nope"})
        self.assertEqual(st, 400)
        self.assertFalse(os.path.exists(D.RW_FILE))


# ============================================================================= 3. Save checks every value
class Save(Routes):
    def setUp(self):
        super().setUp()
        self.api.roles[GID] += [role(RA, 5, "8", name="Admin"), role(RM, 5, str(D.PERM_MANAGE_ROLES), name="Mods"),
                                role(RMAN, 5, managed=True, name="Booster"),
                                dict(role(RTAG, 5, name="Tagged"), tags={"premium_subscriber": None}),
                                role(RHIGH, 10, name="Same as the bot"), role(RGATE, 5, name="Members"),
                                role(RCHAN, 6, name="Helper"), role(RCHAN_OK, 7, name="VIP")]
        self.api.channels[GID] = [{"id": "1", "permission_overwrites": [
            {"id": RCHAN, "type": 0, "allow": str(1 << 13), "deny": "0"},          # manage messages in one channel
            {"id": RCHAN_OK, "type": 0, "allow": str(1 << 10), "deny": "0"}]}]      # sees a private channel: fine

    def test_every_fail_sentence(self):
        cases = [
            ([dict(BADGE)] * 21, 10, "At most 20 rewards."),
            ([dict(BADGE, kind="party")], 10, "Pick what the reward is for."),
            ([dict(BADGE, badge="nope")], 10, "Pick a badge from the list."),
            ([dict(BADGE, badge=["race_5"])], 10, "Pick a badge from the list."),
            ([dict(TOP_TIME, board="drift")], 10, "Pick a leaderboard from the list."),
            ([dict(SEASON, cat="laps")], 10, "Pick a category from the list."),
            ([dict(TOP_TIME, top=0)], 10, "Top places: pick a number from 1 to 10."),
            ([dict(TOP_TIME, top=11)], 10, "Top places: pick a number from 1 to 10."),
            ([dict(TOP_TIME, top="3")], 10, "Top places: pick a number from 1 to 10."),
            ([dict(BADGE, server="nope")], 10, "Pick a server from the list."),
            ([dict(BADGE, role="12345")], 10, "Pick a role from the list."),
            ([dict(BADGE, role="<@&300000000000000001>")], 10, "Pick a role from the list."),
            ([dict(BADGE)], 0, "Changes a minute: pick a number from 1 to 30."),
            ([dict(BADGE)], 31, "Changes a minute: pick a number from 1 to 30."),
            ([dict(BADGE)], True, "Changes a minute: pick a number from 1 to 30."),
        ]
        for rewards, per_min, want in cases:
            self.assertEqual(self.save(*rewards, per_min=per_min), (400, want), want)
        self.assertEqual(self.post({"action": "nope"}), (400, "Unknown action"))
        self.assertEqual(self.post({}), (400, "Unknown action"))
        self.assertFalse(os.path.exists(D.RW_FILE))

    def test_every_role_problem(self):
        cases = [
            (RA, "Admin", D.RW_WHY["danger"]), (RM, "Mods", D.RW_WHY["danger"]), (RMAN, "Booster", D.RW_WHY["managed"]),
            (RTAG, "Tagged", D.RW_WHY["managed"]), (GID, "@everyone", D.RW_WHY["everyone"]),
            (RHIGH, "Same as the bot", D.RW_WHY["above"]), (RGATE, "Members", D.RW_WHY["gate"]),
            (RCHAN, "Helper", D.RW_WHY["channel"]), (RGONE, RGONE, D.RW_WHY["gone"]),
        ]
        with mock.patch.dict(self.inst.meta, {"discord_gate": {"on": False, "role": RGATE}}):
            for rid, name, why in cases:
                st, msg = self.save(dict(BADGE, role=rid))
                self.assertEqual((st, msg), (400, 'The role "%s" can\'t be a reward: %s' % (name, why)), rid)
        self.assertEqual(D.RW_WHY["danger"], "This role has permissions a reward role shouldn't have, like Administrator, "
                                             "Ban Members or Manage Roles.")
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertEqual(self.api.writes(), [])
        # a role that only lets people see a private channel is fine
        st, r = self.save(dict(BADGE, role=RCHAN_OK))
        self.assertEqual(st, 200, r)

    def test_the_reserved_places_role_cant_be_a_reward(self):
        """The six features together: a reward that gives the role of Config → Reserved places would hand out
        reserved places. Refused on save while reserved places are on, and an existing reward waits."""
        res = {"on": True, "places": 2, "admins": True, "team": True, "friends": [], "role": RCHAN_OK}
        with mock.patch.dict(self.inst.meta, {"reserved": res}):
            st, msg = self.save(dict(BADGE, role=RCHAN_OK))
            self.assertEqual((st, msg), (400, 'The role "VIP" can\'t be a reward: %s' % D.RW_WHY["reserved"]))
            self.assertEqual(D.RW_WHY["reserved"], "This role gives reserved places on a server (Config → Reserved places).")
            by = {x["id"]: x for x in self.call("get_discordroles")[1]["roles"]}
            self.assertEqual((by[RCHAN_OK]["ok"], by[RCHAN_OK]["why"]), (False, D.RW_WHY["reserved"]))
        self.assertFalse(os.path.exists(D.RW_FILE))
        with mock.patch.dict(self.inst.meta, {"reserved": dict(res, on=False)}):     # reserved places off: allowed
            st, r = self.save(dict(BADGE, role=RCHAN_OK))
            self.assertEqual(st, 200, r)
        # the owner picks that role on the reserved card later: the reward gives nothing while that lasts
        self.badges(("Alice", "champ_win"))
        self.turn_on()
        with mock.patch.dict(self.inst.meta, {"reserved": res}):
            self.go(woken=True)
            self.assertEqual(self.api.puts(), [])
            rw = self.call("get_discordroles")[1]["rewards"][0]
            self.assertEqual(rw["why"], D.RW_WHY["reserved"], rw)
        self.go(dt=D.RW_WANT_EVERY + 1, woken=True)
        self.assertEqual(self.api.puts(), [(UID["Alice"], RCHAN_OK)], "given once the role is free again")

    def test_save_keeps_ids_and_makes_new_ones(self):
        st, r = self.save(BADGE, dict(CHAMP, id="not-an-id"), dict(SEASON, id=BADGE["id"]),
                          {"kind": "board", "board": "time", "top": 3, "role": R1}, per_min=7)
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Saved. Nothing changes in Discord while role rewards are off.")
        cfg = D.rw_cfg()
        ids = [x["id"] for x in cfg["rewards"]]
        self.assertEqual(ids[0], BADGE["id"])
        self.assertEqual(len(set(ids)), 4)
        self.assertTrue(all(D.RW_ID_RE.fullmatch(i) for i in ids))
        self.assertEqual(cfg["rewards"][3]["server"], "main")    # one server: the card sends no server
        self.assertEqual((cfg["on"], cfg["per_min"], cfg["gid"]), (False, 7, GID))
        self.assertEqual([x["id"] for x in r["rewards"]], ids)
        self.assertEqual(r["rewards"][0]["label"], "Badge: Trophy winner")
        self.assertEqual(r["rewards"][0]["state"], "ok")
        self.assertEqual(self.api.writes(), [])
        self.assertIsNone(self.dtxt(), "discord.txt made while role rewards are off")
        # the role list for the card: highest first, no @everyone, refused ones say why
        st, g = self.call("get_discordroles")
        self.assertEqual([x["id"] for x in g["roles"]][:2], [BOT_ROLE, RHIGH] if g["roles"][0]["id"] == BOT_ROLE
                         else [RHIGH, BOT_ROLE])
        self.assertNotIn(GID, [x["id"] for x in g["roles"]])
        by = {x["id"]: x for x in g["roles"]}
        self.assertEqual((by[R1]["ok"], by[R1]["why"]), (True, ""))
        self.assertEqual((by[RA]["ok"], by[RA]["why"]), (False, D.RW_WHY["danger"]))
        self.assertEqual(g["perm"], "ok")
        # saving nothing is fine (no Discord call needed)
        self.api.calls[:] = []
        self.bot.rw_roles_at = 0
        self.assertEqual(self.save()[0], 200)
        self.assertEqual(self.api.calls, [])

    def test_save_while_the_ledger_belongs_to_another_guild(self):
        """Test 23 (route half): Save refuses while the ledger has rows of the earlier Discord."""
        D.write_json(D.RW_GIVEN_FILE, {"v": 1, "gid": GID2, "given": [{"uid": UID["Alice"], "role": R1, "name": "Alice",
                                                                       "why": [BADGE["id"]], "t": 1, "chk": 1}],
                                       "had": [], "hand": []})
        msg = ("Role rewards still have roles in your earlier Discord server. Turn role rewards off first (take back or "
               "keep the roles), then set them up again.")
        self.assertEqual(self.save(BADGE), (400, msg))
        self.assertEqual(self.call("get_discordroles_preview"), (400, msg))
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertEqual(self.api.calls, [])

    def test_discord_unreachable(self):
        self.api.fail.append(("GET", "/roles", 500, {"code": 0, "message": "boom"}))
        self.assertEqual(self.save(BADGE), (400, "Discord couldn't be reached: HTTP 500"))
        self.api.fail.append(("GET", "/roles", 403, {"code": 50001, "message": "Missing Access"}))
        self.assertEqual(self.save(BADGE), (400, "The bot can't change roles yet. Follow the steps on this card, then "
                                                 "press Check again."))
        self.assertFalse(os.path.exists(D.RW_FILE))


# ============================================================================= 4. preview and turning on
class PreviewAndOn(Routes):
    def test_preview_changes_nothing_then_on(self):
        self.link("ERIN", uid=UID["Erin"])                       # linked as "ERIN": "Erin" is another name
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"), ("Zed", "champ_win"), ("Erin", "champ_win"))
        self.write("champs.tsv", "Autumn cup\tCarol\t50\t5\t1763999000\t1764000000\taaaa000001\tleague\n")
        st, r = self.save(BADGE, CHAMP, per_min=2)
        self.assertEqual(st, 200, r)
        D.write_json(D.RW_GIVEN_FILE, {"v": 1, "gid": GID, "given": [
            {"uid": UID["Carol"], "role": R2, "name": "Carol", "why": [CHAMP["id"]], "t": 1, "chk": self.t}],
            "had": [{"uid": UID["Bob"], "role": R1, "t": 1, "chk": self.t}], "hand": []})
        with open(D.RW_FILE, "rb") as f:
            before = f.read()
        with open(D.RW_GIVEN_FILE, "rb") as f:
            led_before = f.read()
        self.api.calls[:] = []
        self.bot.rw_roles_at = 0                                  # old: the preview reads the roles again
        st, pv = self.call("get_discordroles_preview")
        self.assertEqual(st, 200, pv)
        self.assertEqual(self.api.writes(), [])
        self.assertTrue(self.api.calls, "the role list was not read again")
        self.assertTrue(all(c["m"] == "GET" for c in self.api.calls))
        with open(D.RW_FILE, "rb") as f:
            self.assertEqual(f.read(), before)
        with open(D.RW_GIVEN_FILE, "rb") as f:
            self.assertEqual(f.read(), led_before)
        self.assertFalse(D.rw_cfg()["on"])
        rows = {(x["do"], x["name"], x["role"]) for x in pv["rows"]}
        self.assertEqual(rows, {("give", "Alice", "Racer"), ("skip", "Bob", "Racer"), ("keep", "Carol", "Winner")})
        give = [x for x in pv["rows"] if x["do"] == "give"][0]
        self.assertEqual((give["reward"], give["user"]), ("Badge: Trophy winner", "alice_dc"))
        self.assertEqual((pv["give"], pv["take"], pv["minutes"]), (1, 0, 1))
        self.assertEqual(pv["unlinked"], [{"reward": "Badge: Trophy winner", "n": 2}])   # Zed, and "Erin" (exact names)
        self.assertEqual(pv["problems"], [])
        self.assertEqual(self.bot.rw_stats, {}, "the preview changed the worker's memory")
        self.assertEqual(self.bot.rw_want, {})
        # turning on: an old hash, no reward, no Manage Roles are refused
        self.assertEqual(self.post({"action": "on", "seen": "0" * 16}),
                         (400, "The rewards changed since the preview. Look at the preview again."))
        self.assertEqual(self.post({"action": "on"}), (400, "The rewards changed since the preview. Look at the preview again."))
        self.assertFalse(D.rw_cfg()["on"])
        self.assertIsNone(self.dtxt())
        # correct: on, discord.txt link=on, /link registered, the worker woken
        self.bot.rw_wake.clear()
        st, r = self.post({"action": "on", "seen": pv["hash"]})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Role rewards are on. 1 roles to give - at most 2 changes a minute.")
        self.assertTrue(r["on"])
        self.assertTrue(D.rw_cfg()["on"])
        self.assertTrue(self.bot.rw_wake.is_set())
        self.assertIn("link=on", self.dtxt().splitlines())
        self.assertEqual([c["name"] for c in self.bot.commands() if c["name"] in ("link", "unlink")], ["link", "unlink"])
        self.assertEqual(self.synced, [TOKEN])
        self.assertEqual(self.api.writes(), [])                   # the route itself changes no role

    def test_on_needs_a_reward_and_manage_roles(self):
        self.assertEqual(self.post({"action": "on", "seen": "x"}), (400, "Add a reward first."))
        self.assertEqual(self.save()[0], 200)
        self.assertEqual(self.post({"action": "on", "seen": "x"}), (400, "Add a reward first."))
        self.assertEqual(self.save(BADGE)[0], 200)
        hash_ = self.call("get_discordroles_preview")[1]["hash"]
        self.api.roles[GID][1]["permissions"] = VIEW_SEND               # the bot's role lost Manage Roles
        self.bot.rw_roles_at = 0
        self.assertEqual(self.post({"action": "on", "seen": hash_}),
                         (400, "The bot can't change roles yet. Follow the steps on this card, then press Check again."))
        self.assertFalse(D.rw_cfg()["on"])
        self.assertIsNone(self.dtxt())
        st, g = self.call("get_discordroles")
        self.assertEqual(g["perm"], "missing")

    def test_save_while_on_counts_the_changes(self):
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.save(BADGE)
        self.turn_on()
        st, r = self.save(BADGE, per_min=5)
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Saved. 2 roles to give and 0 to take back - at most 5 changes a minute.")
        self.assertTrue(self.bot.rw_wake.is_set())
        self.assertEqual(self.api.writes(), [])

    def test_preview_shows_takes_and_problems(self):
        self.badges(("Alice", "champ_win"))
        self.save(BADGE, CHAMP)
        D.write_json(D.RW_GIVEN_FILE, {"v": 1, "gid": GID, "given": [
            {"uid": UID["Bob"], "role": R1, "name": "Bob", "why": ["f0000001"], "t": 1, "chk": self.t}],
            "had": [], "hand": []})
        self.api.roles[GID] = [r for r in self.api.roles[GID] if r["id"] != R2]       # the champion's role is gone
        self.bot.rw_roles_at = 0
        st, pv = self.call("get_discordroles_preview")
        self.assertEqual(st, 200, pv)
        self.assertIn(("take", "Bob", "Racer"), {(x["do"], x["name"], x["role"]) for x in pv["rows"]})
        self.assertIn({"reward": "Last championship winner", "why": D.RW_WHY["gone"]}, pv["problems"])
        self.assertEqual((pv["give"], pv["take"]), (1, 1))
        self.assertEqual(self.api.writes(), [])


# ============================================================================= off, check
class OffAndCheck(Routes):
    def test_off_take_back_then_keep(self):
        self.badges(("Alice", "champ_win"), ("Bob", "champ_win"))
        self.save(BADGE)
        self.turn_on()
        self.go(woken=True)
        self.assertEqual(len(D.rw_ledger()["given"]), 2)
        st, r = self.post({"action": "off"})                        # take back is the default
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "Role rewards are off. The bot takes back the 2 roles it gave, at most 10 a minute.")
        self.assertFalse(D.rw_cfg()["on"])
        self.assertIn("link=off", self.dtxt().splitlines())
        self.assertNotIn("link", [c["name"] for c in self.bot.commands()])
        self.go(dt=61)
        self.assertEqual(len(self.api.deletes()), 2)
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        # on again, given again, then "Turn off and keep roles": the ledger goes at once, no call
        self.bot.rw_mem["taken"].clear()
        self.turn_on()
        self.go(dt=61, woken=True)
        self.assertEqual(len(D.rw_ledger()["given"]), 2)
        self.api.calls[:] = []
        st, r = self.post({"action": "off", "take_back": False})
        self.assertEqual((st, r["note"]), (200, "Role rewards are off. The roles the bot gave stay in Discord."))
        self.assertFalse(os.path.exists(D.RW_GIVEN_FILE))
        self.assertEqual(self.api.calls, [])
        self.go(dt=61, woken=True)
        self.assertEqual(self.api.calls, [])
        self.assertIn(R1, self.roles_of("Alice"))

    def test_check_again_and_its_cooldown(self):
        self.api.roles[GID][1]["permissions"] = VIEW_SEND               # no Manage Roles yet
        st, r = self.post({"action": "check"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["note"], "The bot can't change roles yet. Follow the steps on this card, then press Check again.")
        self.assertEqual(r["perm"], "missing")
        self.assertEqual(self.bot.rw_state, "perm")
        self.assertEqual(len([n for n in self.notes if n[0][1] == "Discord role rewards need a permission"]), 1)
        # the owner gives the permission and clicks at once: the last result, no Discord call
        self.api.roles[GID][1]["permissions"] = str(D.PERM_MANAGE_ROLES)
        self.api.calls[:] = []
        self.t += 3
        st, r = self.post({"action": "check"})
        self.assertEqual(self.api.calls, [])
        self.assertEqual(r["note"], "The bot can't change roles yet. Follow the steps on this card, then press Check again.")
        self.t += D.RW_CHECK_GAP
        st, r = self.post({"action": "check"})
        self.assertEqual((st, r["note"], r["perm"]), (200, "Checked. The bot can change roles.", "ok"))
        self.assertTrue(self.api.calls)
        self.assertEqual(self.bot.rw_state, "")
        self.assertEqual(self.bot.rw_perm_retry, 0)
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertEqual(self.api.writes(), [])
        self.api.fail.append(("GET", "/roles", 500, {"code": 0}))
        self.t += D.RW_CHECK_GAP
        self.assertEqual(self.post({"action": "check"}), (400, "Discord couldn't be reached: HTTP 500"))


# ============================================================================= linking (section 6)
class Linking(Routes):
    def setUp(self):
        super().setUp()
        self.events = mock.patch.object(D, "read_events", lambda since=0: self.ev)
        self.events.start()
        self.addCleanup(self.events.stop)
        self.ev = []

    def give_code(self, name, code):
        harness.pool_code(code)
        self.ev.append({"t": self.t, "ev": "linkcode", "name": name, "code": code})

    def test_link_replies_and_wakes(self):
        self.save(BADGE)
        self.give_code("Erin", "ABC234")
        # off: the old reply, no wake
        with mock.patch.dict(self.inst.meta, {"event_signup": {"on": True}}):
            msg = self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234")
        self.assertEqual(msg, "✅ Linked **Erin** to your Discord. You'll get a ping for the events you sign up for.")
        self.assertFalse(self.bot.rw_wake.is_set())
        self.turn_on()
        self.bot.rw_wake.clear()
        # 1.23: a code works once (each later link here gets the code back in the pool, as a new one would be)
        self.assertIn("isn't known", self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234"))
        self.give_code("Erin", "ABC234")
        msg = self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234")
        self.assertEqual(msg, "✅ Linked **Erin** to your Discord. Your reward roles come within a few minutes.")
        self.assertTrue(self.bot.rw_wake.is_set())
        self.give_code("Erin", "ABC234")
        with mock.patch.dict(self.inst.meta, {"event_signup": {"on": True}}):
            msg = self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234")
        self.assertEqual(msg, "✅ Linked **Erin** to your Discord. You'll get a ping for the events you sign up for. "
                              "Reward roles come within a few minutes.")
        self.give_code("Erin", "ABC234")
        with mock.patch.dict(self.inst.meta, {"discord_gate": {"on": True, "role": ""}}):
            msg = self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234")
            self.assertEqual(msg, "✅ Linked **Erin** to your Discord. Join the server again - you're in. "
                                  "Reward roles come within a few minutes.")
        self.give_code("Erin", "ABC234")
        with mock.patch.dict(self.inst.meta, {"discord_gate": {"on": True, "role": R3}}):
            msg = self.bot.do_link(UID["Erin"], "erin_dc", [], "ABC234")
            self.assertTrue(msg.startswith("🔗 Linked **Erin**") and msg.endswith(" Reward roles come within a few minutes."), msg)
        # /unlink: a real one wakes, one without a link doesn't
        self.bot.rw_wake.clear()
        self.assertEqual(self.bot.do_unlink("400000000000000077"), "Your Discord isn't linked to a BeamMP name.")
        self.assertFalse(self.bot.rw_wake.is_set())
        self.bot.do_unlink(UID["Erin"])
        self.assertTrue(self.bot.rw_wake.is_set())
        # the owner's unlink on the "Discord members only" card
        self.bot.rw_wake.clear()
        self.assertEqual(self.call("post_discordgate_unlink", {"name": "alice"})[0], 200)
        self.assertTrue(self.bot.rw_wake.is_set())

    def test_discordbot_save_wakes_and_retries(self):
        self.save(BADGE)
        self.turn_on()
        self.bot.rw_wake.clear()
        self.bot.rw_perm_retry = 10 ** 10
        with mock.patch.object(D.APP.settings, "update", lambda upd: D.APP.settings.data.update(upd)):
            st, r = self.call("post_discordbot", {"guild": GID})
        self.assertEqual(st, 200)
        self.assertNotIn(TOKEN, json.dumps(r))
        self.assertTrue(self.bot.rw_wake.is_set())
        self.assertEqual(self.bot.rw_perm_retry, 0)

    def test_discord_txt_without_names_while_the_gate_is_off(self):
        """Test 27 (file half): rewards on, gate off -> on=off, link=on, no name= lines."""
        self.save(BADGE)
        self.turn_on()
        lines = self.dtxt().splitlines()
        self.assertIn("on=off", lines)
        self.assertIn("link=on", lines)
        self.assertFalse([x for x in lines if x.startswith("name=")], lines)
        # the gate on: the names are back (and link stays on)
        with mock.patch.dict(self.inst.meta, {"discord_gate": {"on": True, "role": ""}}):
            D.write_dgate_all()
            lines = self.dtxt().splitlines()
        self.assertIn("on=on", lines)
        self.assertIn("name=alice", lines)
        self.assertIn("link=on", lines)
        # rewards on but the bot not set up: link=off (the code couldn't be used)
        with mock.patch.dict(D.APP.settings.data, {"discord_bot": False}):
            D.write_dgate_all()
        self.assertIn("link=off", self.dtxt().splitlines())


# ============================================================================= 17. no secrets
class NoSecrets(Routes):
    def test_token_never_written_or_answered(self):
        err = io.StringIO()
        answers = []
        with mock.patch.object(sys, "stderr", err):
            self.badges(("Alice", "champ_win"))
            answers.append(self.save(BADGE, CHAMP))
            answers.append(self.call("get_discordroles"))
            answers.append(self.call("get_discordroles_preview"))
            answers.append(self.turn_on())
            self.go(woken=True)
            answers.append(self.call("get_discordroles"))
            answers.append(self.post({"action": "check"}))
            answers.append(self.post({"action": "off", "take_back": True}))
            self.go(dt=61)
            answers.append(self.post({"action": "off", "take_back": False}))
        text = json.dumps(answers, ensure_ascii=False)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("DISCORD_BOT_TOKEN", text)
        self.assertNotIn(TOKEN, err.getvalue())
        for p in (D.RW_FILE, D.RW_GIVEN_FILE, D.ACTIVITY_FILE, self.path("discord.txt")):
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    self.assertNotIn(TOKEN, f.read(), p)
        self.assertTrue(any("Gave the Discord role" in a["action"] for a in self.acts()))


if __name__ == "__main__":
    unittest.main()
