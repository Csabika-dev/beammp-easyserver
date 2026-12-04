"""Server styles (1.23.0), work package 2 "Style preview and apply": style_plan (the preview's lines and its token),
style_select, style_apply, and the routes GET /api/styles, GET /api/styles/preview and POST /api/styles/apply.

Most tests work on a server of their own ("sty", emptied before each test), so the rest of the suite keeps its
state. Nothing is downloaded: a style only names packs, and modb_install is replaced by a fake that fails the test.
The plain function tests run everywhere; the HTTP tests run on Linux (ES_HTTP_TESTS=1 runs them on Windows too)."""
import hashlib
import json
import os
import shutil
import time
import unittest
from unittest import mock

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
SRV = "sty"
IDS = ["drift-night", "race-league", "cruise-roleplay", "derby"]
S2 = "There's no server style called that. Reload the page."
S3 = "Something changed since the preview. Look at the preview again."
S4 = "A style is being applied right now. Try again in a moment."
S5 = "Bad request"
S6 = "Tick at least one change."
STYLE_META = ("events", "timed_msgs", "style", "event_signup", "chat_lang", "event_active")


def make_server(iid=SRV):
    """A second server of the test dashboard (as test_team does), its stats folder emptied."""
    d = os.path.join(D.SERVERS_DIR, iid)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
        f.write('[General]\nName = "Styles"\nPort = 30818\nMap = "/levels/gridmap_v2/info.json"\n')
    with D.LOCK:
        if iid not in D.INSTANCES:
            D.INSTANCES[iid] = D.Instance(iid, {"name": "Styles"})
    reset_server(iid)
    return D.INSTANCES[iid]


def reset_server(iid=SRV):
    inst = D.INSTANCES[iid]
    stats = inst.STATS_DIR
    shutil.rmtree(stats, ignore_errors=True)
    os.makedirs(stats, exist_ok=True)
    D.set_server_meta(iid, **{k: None for k in STYLE_META})


def drop_server(iid=SRV):
    with D.LOCK:
        D.INSTANCES.pop(iid, None)
    D.save_servers()
    shutil.rmtree(os.path.join(D.SERVERS_DIR, iid), ignore_errors=True)


def tree_hash(*roots):
    """{path: sha256} of every file under the folders (and of single files) given."""
    out = {}
    for r in roots:
        if os.path.isfile(r):
            with open(r, "rb") as f:
                out[r] = hashlib.sha256(f.read()).hexdigest()
            continue
        for base, _, files in os.walk(r):
            for n in files:
                p = os.path.join(base, n)
                try:
                    with open(p, "rb") as f:
                        out[p] = hashlib.sha256(f.read()).hexdigest()
                except OSError:
                    pass
    return out


def style(sid):
    return D.style_by_id(sid)


def plan(sid, may_events=True, iid=SRV):
    D.use_server(iid)
    return D.style_plan(style(sid), D.I(), may_events)


def line(lines, lid):
    return next((l for l in lines if l["id"] == lid), None)


def a_track(name="Ring", mp="hirochi_raceway"):
    """One race track as the plugin writes tracks.tsv."""
    with open(os.path.join(D.I().STATS_DIR, "tracks.tsv"), "a") as f:
        f.write("t%s\t%s\t/levels/%s/info.json\tloop\t0,0,0;10,0,0;20,0,0\n"
                % (hashlib.sha256(name.encode()).hexdigest()[:6], name, mp))


# ----------------------------------------------------------------------------- plain function tests (everywhere)
class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()
        make_server()

    @classmethod
    def tearDownClass(cls):
        drop_server()
        D.use_server("main")

    def setUp(self):
        reset_server()
        D.use_server(SRV)

    def test_6b_token_is_stable_for_every_style(self):
        a_track("Ring", "johnson_valley")
        for sid in IDS:
            for may in (True, False):
                a, b = plan(sid, may), plan(sid, may)
                self.assertEqual(D.style_token(a), D.style_token(b), sid)
                self.assertRegex(D.style_token(a), r"^[0-9a-f]{16}$")
                ev = line(a, "event.add")
                if may:
                    self.assertTrue(ev["can"], (sid, ev))
                    self.assertNotIn("id", ev["to"])        # random on every call: never in the plan
                json.dumps(a, sort_keys=True)              # JSON-stable (no sets)

    def test_token_changes_with_what_the_owner_sees(self):
        a = D.style_token(plan("drift-night"))
        D.write_extras(dict(D.read_extras(), every=6))
        self.assertNotEqual(D.style_token(plan("drift-night")), a)

    def test_shipped_styles_plan_cleanly_on_a_fresh_server(self):
        for sid in IDS:
            lines = plan(sid)
            self.assertFalse([l for l in lines if l["why"] == "bad_event"], sid)
            ids = [l["id"] for l in lines]
            self.assertEqual(len(ids), len(set(ids)), sid)
            for l in lines:
                self.assertIn(l["group"], ("games", "laps", "economy", "vehicles", "extras", "moderation", "chat", "event",
                                           "roleplay", "tools"))      # roleplay (1.25.0)
                if l["kind"] == "info":
                    self.assertEqual((l["can"], l["tick"]), (False, False))
            ev = line(lines, "event.add")["to"]
            self.assertEqual((ev["discord"], ev["results"], ev["ping"], ev["on"]), (False, False, False, True))
            self.assertEqual(line(lines, "timed.add")["to"]["discord"], False)

    def test_default_ticks_on_a_fresh_server(self):
        lines = plan("drift-night")
        self.assertTrue(line(lines, "games.drift")["tick"])
        cnr = line(lines, "games.cnr")
        self.assertEqual((cnr["kind"], cnr["tick"], cnr["can"], cnr["why"]), ("off", False, True, "suggest"))
        self.assertIsNone(line(lines, "games.badges"))         # on already: nothing to do, not shown
        self.assertEqual(line(lines, "extras.tags")["to"], ["TANDEM", "LEAD", "CHASE"])      # DRIFT is there
        self.assertTrue(line(lines, "veh.preset")["tick"])
        self.assertTrue(line(lines, "msg.welcome")["tick"])
        self.assertEqual(line(lines, "timed.add")["to"]["text"], "Drift night every Friday at 21:00 (server time). See you there!")
        self.assertIsNone(line(lines, "money.on"))               # Drift night has no credits (D8)

    def test_8_race_steps_take_the_first_track_on_the_map(self):
        a_track("Other map", "italy")
        lines = plan("race-league")
        ev = line(lines, "event.add")
        self.assertFalse([s for s in ev["to"]["steps"] if s["do"] == "race"])
        self.assertEqual([s["do"] for s in ev["to"]["steps"]], ["say", "say"])
        self.assertEqual(ev["to"]["game"], "race")                # races still count
        nt = line(lines, "info.no_track")
        self.assertEqual((nt["can"], nt["why"], nt["info"]["map"]), (False, "no_track", "hirochi_raceway"))
        a_track("Main loop")
        lines = plan("race-league")
        ev = line(lines, "event.add")
        races = [s for s in ev["to"]["steps"] if s["do"] == "race"]
        self.assertEqual([(s["track"], s["laps"], s["after"]) for s in races],
                         [("Main loop", 5, 5), ("Main loop", 5, 25), ("Main loop", 5, 45)])
        self.assertIsNone(line(lines, "info.no_track"))

    def test_overlap_counts_over_the_week(self):
        new = {"days": [6], "at": "23:30", "minutes": 120}
        self.assertEqual(D.style_overlap(new, [{"name": "Monday", "days": [0], "at": "00:30", "minutes": 30}]), "Monday")
        self.assertIsNone(D.style_overlap(new, [{"name": "Later", "days": [0], "at": "01:30", "minutes": 30}]))
        self.assertIsNone(D.style_overlap(new, [{"name": "Off", "days": [6], "at": "23:00", "minutes": 60, "on": False}]))
        self.assertIsNone(D.style_overlap(new, [{"name": "Once", "date": "2026-12-06", "days": [], "at": "23:00", "minutes": 60}]))
        sat = {"days": [5], "at": "21:00", "minutes": 60}
        self.assertEqual(D.style_overlap(sat, [{"name": "Race league night", "days": [5], "at": "20:00", "minutes": 120}]),
                         "Race league night")
        self.assertIsNone(D.style_overlap(sat, [{"name": "Before", "days": [5], "at": "20:00", "minutes": 60}]))

    def test_select_follows_the_needs(self):
        lines = plan("race-league")
        sel = D.style_select(lines, ["classes.on", "timed.add", "msg.announce", "info.no_prices"])
        self.assertEqual(sel, [])             # no lap times, no event, nothing to announce, info lines never
        sel = D.style_select(lines, ["laps.on", "classes.on", "event.add", "timed.add", "msg.add", "msg.announce"])
        self.assertEqual([l["id"] for l in sel], ["laps.on", "classes.on", "msg.add", "msg.announce", "event.add", "timed.add"])

    def test_role_without_events(self):
        lines = plan("derby", may_events=False)
        for lid in ("event.add", "timed.add"):
            l = line(lines, lid)
            self.assertEqual((l["can"], l["tick"], l["why"]), (False, False, "role"), lid)


# ----------------------------------------------------------------------------- over HTTP
class NoDownloads(AssertionError):
    pass


@unittest.skipUnless(HTTP, "live tests run on Linux")
class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        make_server()

    @classmethod
    def tearDownClass(cls):
        drop_server()
        D.use_server("main")

    def setUp(self):
        reset_server()
        D.use_server(SRV)
        for p in (mock.patch.object(D, "modb_install", mock.Mock(side_effect=NoDownloads("a style must never download"))),):
            p.start()
            self.addCleanup(p.stop)
        self.batches = dict(D.MODB_BATCHES)

    def tearDown(self):
        self.assertEqual(dict(D.MODB_BATCHES), self.batches)        # no batch was started
        D.use_server(SRV)

    # helpers
    def call(self, path, body=None, c=None, srv=SRV):
        return (c or self.owner).call(path, body, headers={"X-ES-Server": srv})

    def preview(self, sid, c=None, srv=SRV):
        st, j, _ = self.call("/api/styles/preview?id=" + sid, c=c, srv=srv)
        self.assertEqual(st, 200, j)
        return j

    def apply(self, sid, ids=None, extra=(), c=None, srv=SRV, pv=None):
        """Apply with the default-ticked ids of a fresh preview (or ids), plus extra ids."""
        pv = pv or self.preview(sid, c=c, srv=srv)
        if ids is None:
            ids = [l["id"] for l in pv["lines"] if l["tick"]]
        st, j, _ = self.call("/api/styles/apply", {"id": sid, "plan": pv["plan"], "ids": list(ids) + list(extra)}, c=c, srv=srv)
        return st, j

    def files(self, iid=SRV):
        D.use_server(iid)
        return tree_hash(D.I().SERVER_DIR, D.SERVERS_FILE)

    def user(self, name, role, **extra):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", dict({"action": "add", "name": name, "role": role,
                                                       "password": name + "-password-1"}, **extra))
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def activity_lines(self):
        try:
            with open(D.ACTIVITY_FILE, encoding="utf-8") as f:
                return f.read().splitlines()
        except OSError:
            return []

    def last_activity(self, had):
        """The newest activity line once there are more than had (the server logs it just after it answered)."""
        end = time.time() + 5
        while len(self.activity_lines()) <= had and time.time() < end:
            time.sleep(0.02)
        return json.loads(self.activity_lines()[-1])

    # 3
    def test_03_looking_writes_nothing(self):
        time.sleep(0.3)                     # an activity line of an earlier test is in
        D.use_server("main")
        before = tree_hash(D.I().SERVER_DIR, harness.SRV, D.SERVERS_FILE, D.ACTIVITY_FILE, D.SERVERS_DIR)
        st, j, _ = self.call("/api/styles")
        self.assertEqual(st, 200, j)
        self.assertEqual([s["id"] for s in j["styles"]], IDS)
        self.assertEqual((j["error"], j["last"]), ("", None))
        self.assertEqual(j["styles"][0]["games_on"], ["drift", "badges", "traps"])
        self.assertEqual(j["styles"][0]["event"], {"name": "Drift night", "days": [4], "at": "21:00", "minutes": 90,
                                                   "map": "johnson_valley"})
        self.assertEqual([p["id"] for p in j["styles"][0]["packs"]], ["jdm", "drift-touge"])
        self.assertEqual(set(j["styles"][0]["packs"][0]), {"id", "name", "kind", "count", "mb", "mb_all"})
        for sid in IDS:
            self.preview(sid)
        self.assertEqual(tree_hash(D.I().SERVER_DIR, harness.SRV, D.SERVERS_FILE, D.ACTIVITY_FILE, D.SERVERS_DIR), before)
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    def test_preview_shape(self):
        j = self.preview("drift-night")
        self.assertEqual((j["id"], j["name"], j["chat_lang"], j["replaces_undo"], j["packs_error"]),
                         ("drift-night", "Drift night", "", None, ""))
        self.assertRegex(j["plan"], r"^[0-9a-f]{16}$")
        self.assertTrue(j["can_add_packs"])
        self.assertRegex(j["tz"], r"^UTC")
        self.assertEqual([(p["id"], p["kind"], p["have"], p["missing"]) for p in j["packs"]],
                         [("jdm", "cars", 0, False), ("drift-touge", "maps", 0, False)])
        self.assertTrue(all(p["count"] > 0 and p["mb"] > 0 for p in j["packs"]))
        ev = line(j["lines"], "event.add")
        self.assertTrue(ev["info"]["restart"])                      # johnson_valley is not the map being played
        self.assertEqual(ev["info"]["announce"], 30)
        D.set_server_meta(SRV, chat_lang="de")
        self.assertEqual(self.preview("drift-night")["chat_lang"], "de")
        self.assertEqual(self.call("/api/styles/preview?id=nope")[0:2], (404, {"ok": False, "error": S2}))

    def test_missing_pack_is_shown_without_a_button(self):
        data = D.load_modpacks()
        only = dict(data, packs=[p for p in data["packs"] if p["id"] == "jdm"])
        with mock.patch.object(D, "load_modpacks", lambda *a, **k: json.loads(json.dumps(only))):
            j = self.preview("drift-night")
            self.assertEqual([(p["id"], p["missing"]) for p in j["packs"]], [("jdm", False), ("drift-touge", True)])
            g = self.call("/api/styles")[1]
            self.assertEqual([p["id"] for p in g["styles"][0]["packs"]], ["jdm"])
        broken = {"packs": [], "updated": "", "dropped": 0, "error": D.MODPACKS_ERROR}
        with mock.patch.object(D, "load_modpacks", lambda *a, **k: dict(broken)):
            j = self.preview("drift-night")
            self.assertEqual((j["packs"], j["packs_error"]), ([], D.MODPACKS_ERROR))
            self.assertTrue(line(j["lines"], "event.add")["can"])       # the rest of the style works

    # 4
    def test_04_race_league_on_a_fresh_server(self):
        pv = self.preview("race-league")
        had = len(self.activity_lines())
        st, j = self.apply("race-league", pv=pv)
        self.assertEqual(st, 200, j)
        n = len([l for l in pv["lines"] if l["tick"]])
        self.assertEqual(j["note"], "Applied Race league: %d changes. It works within 10 seconds, no restart." % n)
        self.assertEqual([p["id"] for p in j["packs"]], ["track", "tracks"])
        D.use_server(SRV)
        g = D.read_games_cfg()
        self.assertTrue(g["race"] and g["champ"] and g["badges"] and g["traps"])
        self.assertTrue(g["cnr"] and g["tag"] and g["hide"])              # suggestions were not ticked
        self.assertEqual((g["champ_name"], g["champ_guests"], g["champ_format"], g["champ_state"]),
                         ("Race league", False, "league", "running"))
        self.assertRegex(g["champ_id"], r"^[0-9a-f]{10}$")
        self.assertGreater(g["champ_started"], 0)
        for name, want in (("games.txt", "champ_guests=off"), ("laps.txt", "mode=on")):
            with open(os.path.join(D.I().STATS_DIR, name), encoding="utf-8") as f:
                self.assertIn(want, f.read().splitlines())
        self.assertTrue(D.read_laps_cfg()["on"])
        self.assertTrue(D.read_classes_cfg()["on"])
        self.assertTrue(D.read_money_cfg()["on"])
        self.assertTrue(D.read_chal_cfg()["on"])
        self.assertEqual(D.veh_preset_match(D.read_veh()), "racing")
        ex = D.read_extras()
        self.assertEqual({k: ex[k] for k in ("countdown", "tag", "top", "afk", "afk_minutes", "every")},
                         {"countdown": True, "tag": True, "top": True, "afk": True, "afk_minutes": 3, "every": 2})
        self.assertEqual(ex["tags"], ["DRIFT", "COP", "CRUISE", "RACE", "CHILL", "AFK", "QUALI", "PIT", "SPECTATE"])
        self.assertTrue(D.read_mod()["spam"])
        msg = D.read_messages()
        self.assertEqual((msg["welcome"], msg["announce"], msg["every"]), (True, True, 15))
        self.assertEqual(msg["welcome_text"], [style("race-league")["welcome"]])
        self.assertEqual(msg["messages"], style("race-league")["messages"])
        meta = D.INSTANCES[SRV].meta
        self.assertEqual(len(meta["events"]), 1)
        e = meta["events"][0]
        self.assertEqual((e["name"], e["discord"], e["results"], e["ping"], e["on"], e["days"], e["at"], e["map"]),
                         ("Race league night", False, False, False, True, [5], "20:00", "hirochi_raceway"))
        self.assertRegex(e["id"], r"^[0-9a-f]{8}$")
        self.assertEqual(dict(e, id=None), dict(line(pv["lines"], "event.add")["to"], id=None))
        self.assertEqual(meta["timed_msgs"], [{"at": "18:00", "days": [3, 5], "discord": False, "on": True,
                                               "text": "Race league night every Saturday at 20:00 (server time). See you there!"}])
        rec = meta["style"]
        self.assertEqual((rec["v"], rec["id"], rec["name"], rec["who"]), (1, "race-league", "Race league", "owner"))
        self.assertLessEqual(abs(rec["t"] - D.now()), 5)
        u = rec["undo"]
        self.assertEqual(u["champ"]["id"], g["champ_id"])
        self.assertEqual(u["champ"]["was"]["champ"], False)
        self.assertEqual(sorted(u["champ"]["was"]), sorted(D.STYLE_CHAMP_KEYS))
        self.assertEqual(u["added"]["tags"], ["QUALI", "PIT", "SPECTATE"])
        self.assertEqual(u["added"]["messages"], style("race-league")["messages"])
        self.assertEqual(u["added"]["events"][0]["id"], e["id"])
        self.assertEqual(u["added"]["events"][0]["sig"], hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()[:16])
        self.assertEqual(u["added"]["timed"], [{"at": "18:00", "days": [3, 5], "text": meta["timed_msgs"][0]["text"]}])
        sets = {(s["f"], s["k"]): (s["was"], s["now"]) for s in u["set"]}
        self.assertEqual(sets[("extras", "every")], (24, 2))
        self.assertEqual(sets[("laps", "on")], (False, True))
        self.assertEqual(sets[("money", "on")], (False, True))
        self.assertEqual(sets[("veh", "cooldown")], (0, 10))
        self.assertEqual(sets[("msg", "welcome")], (False, True))
        self.assertTrue(all(s["f"] in ("games", "laps", "classes", "money", "chal", "veh", "extras", "mod", "msg") for s in u["set"]))
        self.assertLess(len(json.dumps(rec)), 8192)
        act = self.last_activity(had)
        self.assertEqual((act["action"], act["server"], act["ok"]), ("Applied the server style Race league", SRV, True))
        last = self.call("/api/styles")[1]["last"]
        self.assertEqual((last["id"], last["name"], last["who"], last["undo_until"]),
                         ("race-league", "Race league", "owner", rec["t"] + D.STYLE_UNDO_SECS))     # (work package 3)
        # the same style again: almost nothing to do, and the undo of the first one is named
        again = self.preview("race-league")
        self.assertEqual(again["replaces_undo"], {"name": "Race league"})
        self.assertEqual(line(again["lines"], "event.add")["why"], "exists")
        self.assertEqual(line(again["lines"], "champ.on")["why"], "champ_running")
        self.assertEqual([l["id"] for l in again["lines"] if l["tick"]], [])

    def test_every_style_applies_on_a_fresh_server(self):
        for sid in IDS:
            reset_server()
            st, j = self.apply(sid)
            self.assertEqual(st, 200, (sid, j))
            self.assertTrue(j["note"].startswith("Applied %s: " % style(sid)["name"]), j)
            meta = D.INSTANCES[SRV].meta
            self.assertEqual([e["name"] for e in meta["events"]], [style(sid)["event"]["name"]])
            self.assertEqual(meta["style"]["id"], sid)

    def test_event_id_is_new_and_unique(self):
        old = {"id": "a1b2c3d4", "name": "Old one", "days": [0], "at": "10:00", "minutes": 30, "map": "italy", "on": True}
        D.set_server_meta(SRV, events=[old])
        pv = self.preview("drift-night")
        u = lambda h: mock.Mock(hex=h + "0" * 24)
        # the plan's own clean_event call takes one, then the new id: first one that is taken, then a free one
        with mock.patch.object(D.uuid, "uuid4", side_effect=[u("11111111"), u("a1b2c3d4"), u("ffff0000")]):
            st, j = self.apply("drift-night", pv=pv)
        self.assertEqual(st, 200, j)
        ids = [e["id"] for e in D.INSTANCES[SRV].meta["events"]]
        self.assertEqual(ids, ["a1b2c3d4", "ffff0000"])
        self.assertNotIn("id", line(pv["lines"], "event.add")["to"])

    # 5
    def test_05_owner_settings_start_unticked_and_stay(self):
        D.use_server(SRV)
        D.write_messages(dict(D.read_messages(), welcome=True, welcome_text=["Hi {name}", "Line two"]))
        D.write_extras(dict(D.read_extras(), every=6))
        D.write_veh(dict(D.read_veh(), on=True, cooldown=7))
        j = self.preview("drift-night")
        for lid in ("msg.welcome", "extras.every", "veh.preset"):
            l = line(j["lines"], lid)
            self.assertEqual((l["tick"], l["can"], l["why"]), (False, True, "custom"), lid)
        self.assertTrue(line(j["lines"], "msg.welcome")["info"]["replace"])
        self.assertTrue(line(j["lines"], "extras.afk_minutes")["tick"])          # still the default 5
        st, r = self.apply("drift-night", pv=j)
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        self.assertEqual(D.read_messages()["welcome_text"], ["Hi {name}", "Line two"])
        self.assertEqual(D.read_extras()["every"], 6)
        self.assertEqual(D.read_extras()["afk_minutes"], 10)
        self.assertEqual((D.read_veh()["cooldown"], D.veh_preset_match(D.read_veh())), (7, None))
        # ticked by the owner: replaced
        reset_server()
        D.write_messages(dict(D.read_messages(), welcome=True, welcome_text=["Hi {name}", "Line two"]))
        st, r = self.apply("drift-night", extra=["msg.welcome"])
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        self.assertEqual(D.read_messages()["welcome_text"], [style("drift-night")["welcome"]])

    def test_05_event_with_the_same_name(self):
        own = {"id": "own00001", "name": "drift NIGHT", "days": [1], "at": "18:00", "minutes": 60, "map": "italy", "on": True}
        D.set_server_meta(SRV, events=[own])
        j = self.preview("drift-night")
        for lid in ("event.add", "timed.add"):
            l = line(j["lines"], lid)
            self.assertEqual((l["tick"], l["can"], l["why"]), (False, False, "exists"), lid)
        st, r = self.apply("drift-night", pv=j, extra=["event.add", "timed.add"])
        self.assertEqual(st, 200, r)
        self.assertEqual(D.INSTANCES[SRV].meta["events"], [own])
        self.assertNotIn("timed_msgs", D.INSTANCES[SRV].meta)

    def test_05_full_lists(self):
        D.use_server(SRV)
        D.write_messages(dict(D.read_messages(), messages=["Line %d" % i for i in range(30)]))
        D.write_extras(dict(D.read_extras(), tags=["T%d" % i for i in range(20)]))
        D.set_server_meta(SRV, events=[{"id": "e%07d" % i, "name": "E%d" % i, "days": [0], "at": "01:00", "minutes": 15,
                                        "map": "italy", "on": False} for i in range(20)],
                          timed_msgs=[{"at": "01:00", "days": [1], "text": "T%d" % i, "discord": False, "on": True} for i in range(20)])
        j = self.preview("drift-night")
        for lid in ("msg.add", "extras.tags", "event.add", "timed.add"):
            l = line(j["lines"], lid)
            self.assertEqual((l["can"], l["why"]), (False, "full"), lid)
        self.assertTrue(line(j["lines"], "msg.announce")["tick"])      # 30 lines there: announcing them is possible
        st, r = self.apply("drift-night", pv=j)
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        self.assertEqual(len(D.read_messages()["messages"]), 30)
        self.assertEqual(len(D.read_extras()["tags"]), 20)
        self.assertEqual(len(D.INSTANCES[SRV].meta["events"]), 20)
        # room for one announcement and two tags: those are added, the line says the rest did not fit
        reset_server()
        D.write_messages(dict(D.read_messages(), messages=["Line %d" % i for i in range(29)]))
        D.write_extras(dict(D.read_extras(), tags=["T%d" % i for i in range(18)]))
        j = self.preview("drift-night")
        l = line(j["lines"], "msg.add")
        self.assertEqual((l["can"], l["why"], len(l["to"])), (True, "full", 1))
        l = line(j["lines"], "extras.tags")
        self.assertEqual((l["can"], l["why"], l["to"], l["info"]["left_out"]), (True, "full", ["DRIFT", "TANDEM"], ["LEAD", "CHASE"]))
        self.assertEqual(self.apply("drift-night", pv=j)[0], 200)
        D.use_server(SRV)
        self.assertEqual(len(D.read_messages()["messages"]), 30)
        self.assertEqual(D.read_extras()["tags"][-2:], ["DRIFT", "TANDEM"])

    def test_05_car_prices_keep_credits_off(self):
        D.use_server(SRV)
        D.write_money_cfg(dict(D.read_money_cfg(), prices={"pickup": 500}))
        j = self.preview("race-league")
        l = line(j["lines"], "money.on")
        self.assertEqual((l["tick"], l["can"], l["why"], l["info"]["prices"]), (False, True, "prices", 1))
        self.assertIsNone(line(j["lines"], "info.no_prices"))
        self.assertEqual(self.apply("race-league", pv=j)[0], 200)
        D.use_server(SRV)
        self.assertFalse(D.read_money_cfg()["on"])
        self.assertEqual(D.read_money_cfg()["prices"], {"pickup": 500})
        self.assertTrue(D.read_chal_cfg()["on"])

    def test_05_a_paused_or_running_championship_is_never_touched(self):
        D.use_server(SRV)
        D.write_games_cfg(dict(D.read_games_cfg(), champ=False, champ_started=123, champ_id="abcdef0123",
                               champ_name="Old cup", champ_format="cup"))
        j = self.preview("race-league")
        l = line(j["lines"], "champ.on")
        self.assertEqual((l["tick"], l["can"], l["why"]), (False, False, "champ_paused"))
        st, r = self.apply("race-league", pv=j, extra=["champ.on"])
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        g = D.read_games_cfg()
        self.assertEqual((g["champ"], g["champ_started"], g["champ_id"], g["champ_name"], g["champ_format"]),
                         (False, 123, "abcdef0123", "Old cup", "cup"))
        self.assertIsNone(D.INSTANCES[SRV].meta["style"]["undo"]["champ"])
        D.write_games_cfg(dict(D.read_games_cfg(), champ=True))
        l = line(self.preview("race-league")["lines"], "champ.on")
        self.assertEqual((l["can"], l["why"]), (False, "champ_running"))

    def test_05_nothing_ticked(self):
        before = self.files()
        self.assertEqual(self.apply("drift-night", ids=[]), (400, {"ok": False, "error": S6}))
        # only lines that can't run: the same
        D.set_server_meta(SRV, events=[{"id": "own00001", "name": "Drift night", "days": [1], "at": "18:00",
                                        "minutes": 60, "map": "italy"}])
        before = self.files()
        self.assertEqual(self.apply("drift-night", ids=["event.add", "timed.add"]), (400, {"ok": False, "error": S6}))
        self.assertEqual(self.files(), before)
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    # 6
    def test_06_only_ticked_ids_are_applied(self):
        st, r = self.apply("drift-night")
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        self.assertTrue(D.read_games_cfg()["cnr"] and D.read_games_cfg()["derby"])
        reset_server()
        st, r = self.apply("drift-night", ids=["games.cnr"])
        self.assertEqual((st, r["note"]), (200, "Applied Drift night: 1 change. It works within 10 seconds, no restart."))
        D.use_server(SRV)
        g = D.read_games_cfg()
        self.assertEqual((g["cnr"], g["drift"], g["derby"]), (False, False, True))
        self.assertFalse(D.read_extras()["countdown"])
        self.assertNotIn("events", D.INSTANCES[SRV].meta)
        self.assertEqual(D.INSTANCES[SRV].meta["style"]["undo"]["set"], [{"f": "games", "k": "cnr", "was": True, "now": False}])

    def test_06_unknown_id_is_refused(self):
        pv = self.preview("drift-night")
        before = self.files()
        for extra in (["games.nonsense"], ["laps.on"], ["info.made.up"]):       # laps.on is not a line of Drift night
            self.assertEqual(self.apply("drift-night", pv=pv, extra=extra), (409, {"ok": False, "error": S3}))
        self.assertEqual(self.files(), before)

    def test_bad_requests(self):
        pv = self.preview("drift-night")
        for body in ({"id": "drift-night", "plan": pv["plan"]}, {"id": "drift-night", "plan": pv["plan"], "ids": "games.drift"},
                     {"id": "drift-night", "plan": pv["plan"], "ids": [1]},
                     {"id": "drift-night", "plan": pv["plan"], "ids": ["games.drift"] * 61}):
            self.assertEqual(self.call("/api/styles/apply", body)[0:2], (400, {"ok": False, "error": S5}), body)
        for sid in ("nope", None, ["drift-night"]):
            self.assertEqual(self.call("/api/styles/apply", {"id": sid, "plan": pv["plan"], "ids": []})[0:2],
                             (404, {"ok": False, "error": S2}))
        self.assertEqual(self.call("/api/styles/apply", {"id": "drift-night", "plan": None, "ids": ["games.drift"]})[0:2],
                         (409, {"ok": False, "error": S3}))
        # the activity log carries the style's own name only, never text from the request
        time.sleep(0.3)                     # the lines of the calls above are in
        had = len(self.activity_lines())
        self.call("/api/styles/apply", {"id": "drift-night", "plan": pv["plan"], "ids": [], "name": "<b>evil</b>"})
        act = self.last_activity(had)
        self.assertEqual((act["action"], act["ok"]), ("Applied the server style Drift night", False))

    # 6c
    def test_06c_a_malformed_stored_event_survives(self):
        bad = {"id": "bad00001", "name": "Broken", "days": "Fri", "at": "20:00", "minutes": 60, "map": "italy"}
        D.set_server_meta(SRV, events=[bad])
        st, r = self.apply("drift-night")
        self.assertEqual(st, 200, r)
        ev = D.INSTANCES[SRV].meta["events"]
        self.assertEqual(ev[0], bad)
        self.assertEqual([e["name"] for e in ev], ["Broken", "Drift night"])

    # 7
    def test_07_a_change_after_the_preview(self):
        pv = self.preview("drift-night")
        D.use_server(SRV)
        D.write_extras(dict(D.read_extras(), every=6))
        before = self.files()
        self.assertEqual(self.apply("drift-night", pv=pv), (409, {"ok": False, "error": S3}))
        self.assertEqual(self.files(), before)
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    # 9
    def test_09_overlapping_event_is_added_switched_off(self):
        self.assertEqual(self.apply("race-league")[0], 200)
        j = self.preview("derby")
        ev = line(j["lines"], "event.add")
        self.assertEqual((ev["can"], ev["tick"], ev["why"], ev["to"]["on"], ev["info"]["overlap"]),
                         (True, True, "overlap", False, "Race league night"))
        ov = line(j["lines"], "info.overlap")
        self.assertEqual((ov["can"], ov["why"], ov["info"]), (False, "overlap", {"name": "Race league night"}))
        self.assertFalse(line(j["lines"], "timed.add")["to"]["on"])
        self.assertEqual(self.apply("derby", pv=j)[0], 200)
        meta = D.INSTANCES[SRV].meta
        self.assertEqual([(e["name"], e["on"]) for e in meta["events"]], [("Race league night", True), ("Derby night", False)])
        self.assertEqual([t["on"] for t in meta["timed_msgs"]], [True, False])
        self.assertEqual(meta["style"]["id"], "derby")

    def test_signup_file_is_written_for_the_new_event(self):
        D.set_server_meta(SRV, event_signup={"on": True, "remind": 0, "max": 50, "interested": False})
        with mock.patch.object(D, "write_signup_txt") as w:
            self.assertEqual(self.apply("cruise-roleplay")[0], 200)
        w.assert_called_once()
        self.assertEqual(w.call_args[0][0].id, SRV)
        D.set_server_meta(SRV, event_signup=None)
        reset_server()
        with mock.patch.object(D, "write_signup_txt") as w:
            self.assertEqual(self.apply("cruise-roleplay")[0], 200)
        w.assert_not_called()

    def test_no_post_to_discord_or_anywhere(self):
        with mock.patch.object(D.urllib.request, "urlopen", side_effect=AssertionError("no requests")) as u, \
                mock.patch.object(D.APP.notifier, "add") as note:
            self.assertEqual(self.apply("race-league")[0], 200)
        u.assert_not_called()
        note.assert_not_called()

    def test_a_write_error_part_way_keeps_the_record(self):
        with mock.patch.object(D, "write_veh", side_effect=PermissionError(13, "Access is denied", "vehicles.txt")):
            # a PermissionError is an OSError: the apply stops there and says so
            st, r = self.apply("drift-night")
        self.assertEqual(st, 500, r)
        self.assertTrue(r["error"].startswith("Couldn't save everything: "), r)
        self.assertTrue(r["error"].endswith(". Undo puts back what did change."), r)
        D.use_server(SRV)
        self.assertTrue(D.read_games_cfg()["drift"])                  # written before the error
        self.assertFalse(D.read_extras()["countdown"])                # after it: not
        rec = D.INSTANCES[SRV].meta["style"]
        self.assertEqual([(s["f"], s["k"]) for s in rec["undo"]["set"]], [("games", "drift")])
        self.assertNotIn("events", D.INSTANCES[SRV].meta)

    # 11
    def test_11_moderators_and_viewers_get_nothing(self):
        pv = self.preview("drift-night")
        for role in ("moderator", "viewer"):
            c = self.user("st" + role[:3], role)
            self.assertEqual(c.call("/api/styles")[0], 403, role)
            self.assertEqual(c.call("/api/styles/preview?id=drift-night")[0], 403, role)
            self.assertEqual(c.call("/api/styles/apply", {"id": "drift-night", "plan": pv["plan"], "ids": ["games.drift"]})[0], 403)
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    def test_11_custom_role_without_events(self):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Config only", "perms": ["config"]})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        c = self.user("styconf", rid)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": rid})
        j = self.preview("drift-night", c=c)
        for lid in ("event.add", "timed.add"):
            l = line(j["lines"], lid)
            self.assertEqual((l["can"], l["tick"], l["why"]), (False, False, "role"), lid)
        self.assertFalse(j["can_add_packs"])
        st, r = self.apply("drift-night", c=c, pv=j, extra=["event.add"])
        self.assertEqual(st, 200, r)
        D.use_server(SRV)
        self.assertNotIn("events", D.INSTANCES[SRV].meta)
        self.assertTrue(D.read_games_cfg()["drift"])
        self.assertEqual(D.INSTANCES[SRV].meta["style"]["who"], "styconf")
        # with "Maps & events" too: the event is added
        self.owner.call("/api/roles", {"action": "save", "id": rid, "name": "Config only", "perms": ["config", "map"]})
        reset_server()
        self.assertTrue(line(self.preview("drift-night", c=c)["lines"], "event.add")["can"])
        self.assertEqual(self.apply("drift-night", c=c)[0], 200)
        self.assertEqual(len(D.INSTANCES[SRV].meta["events"]), 1)

    def test_11_an_account_limited_to_another_server(self):
        c = self.user("stymain", "viewer", servers={"main": "admin"})
        pv = self.preview("drift-night")
        self.assertEqual(c.call("/api/styles", headers={"X-ES-Server": SRV})[0], 403)
        self.assertEqual(c.call("/api/styles/preview?id=drift-night", headers={"X-ES-Server": SRV})[0], 403)
        self.assertEqual(c.call("/api/styles/apply", {"id": "drift-night", "plan": pv["plan"], "ids": ["games.drift"]},
                                headers={"X-ES-Server": SRV})[0], 403)
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    def test_routes_and_groups(self):
        for m, p in (("GET", "/api/styles"), ("GET", "/api/styles/preview"), ("POST", "/api/styles/apply")):
            self.assertEqual(D.required_role(m, p), "admin", p)
            self.assertEqual(D.perm_group(m, p), "config", p)
        self.assertEqual(D.api_handler_name("GET", "/api/styles/preview"), "get_styles_preview")
        self.assertEqual(D.describe_action("/api/styles/apply", {"name": "Derby"}), "Applied the server style Derby")

    # 12
    def test_12_csrf(self):
        pv = self.preview("drift-night")
        c = self.owner
        good = c.csrf
        try:
            c.csrf = ""
            st, _ = self.apply("drift-night", pv=pv)
            self.assertEqual(st, 403)
        finally:
            c.csrf = good
        self.assertNotIn("style", D.INSTANCES[SRV].meta)

    # 13
    def test_13_another_server_is_not_touched(self):
        D.use_server("main")
        main = tree_hash(D.I().STATS_DIR)
        meta = json.dumps(D.INSTANCES["main"].meta, sort_keys=True)
        self.assertEqual(self.apply("race-league")[0], 200)
        D.use_server("main")
        self.assertEqual(tree_hash(D.I().STATS_DIR), main)
        self.assertEqual(json.dumps(D.INSTANCES["main"].meta, sort_keys=True), meta)

    # 15
    def test_15_one_apply_at_a_time(self):
        pv = self.preview("drift-night")
        self.assertTrue(D.STYLE_LOCK.acquire(blocking=False))
        try:
            before = self.files()
            self.assertEqual(self.apply("drift-night", pv=pv), (409, {"ok": False, "error": S4}))
            self.assertEqual(self.files(), before)
        finally:
            D.STYLE_LOCK.release()
        self.assertEqual(self.apply("drift-night", pv=pv)[0], 200)


# 14
@unittest.skipUnless(HTTP, "live tests run on Linux")
class Container(unittest.TestCase):
    """The Docker version: one server ("main"), HTTPS, two-step login. Main's stats files and meta are put back."""

    @classmethod
    def setUpClass(cls):
        harness.owner()
        cls.base = harness.start(container=True)

    def setUp(self):
        app = D.APP
        self._was = D.CONTAINER
        self._cache = dict(app.secrets.cache)
        self._fails = (dict(app.fails), dict(app.locked), list(app.global_fails))
        D.use_server("main")
        self.stats = D.I().STATS_DIR
        self.keep = self.stats + ".styles-keep"
        shutil.rmtree(self.keep, ignore_errors=True)
        shutil.copytree(self.stats, self.keep)
        self.meta = json.loads(json.dumps(D.INSTANCES["main"].meta))
        D.CONTAINER = "docker"
        with D.LOCK:
            app.secrets.cache.pop("TOTP_SECRET", None)

    def tearDown(self):
        app = D.APP
        D.CONTAINER = self._was
        with D.LOCK:
            app.secrets.cache.clear()
            app.secrets.cache.update(self._cache)
        app.fails, app.locked, app.global_fails = self._fails
        shutil.rmtree(self.stats, ignore_errors=True)
        shutil.copytree(self.keep, self.stats)
        shutil.rmtree(self.keep, ignore_errors=True)
        with D.LOCK:
            D.INSTANCES["main"].meta = self.meta
        D.save_servers()

    def test_14_preview_and_apply_in_docker(self):
        c = harness.tls_client(self.base)
        self.assertEqual(c.login(), 200)
        st, j, _ = c.call("/api/2fa/begin", method="POST")
        self.assertEqual(st, 200, j)
        st, j, _ = c.call("/api/2fa/confirm", {"code": D.totp_code(j["secret"].replace(" ", ""), D.now() // 30)})
        self.assertEqual(st, 200, j)
        D.use_server("main")
        D.set_server_meta("main", **{k: None for k in STYLE_META})
        for n in os.listdir(self.stats):
            if n in ("games.txt", "extras.txt", "messages.txt", "moderation.txt", "vehicles.txt", "laps.txt"):
                os.remove(os.path.join(self.stats, n))
        st, pv, _ = c.call("/api/styles/preview?id=derby")
        self.assertEqual(st, 200, pv)
        ids = [l["id"] for l in pv["lines"] if l["tick"]]
        with mock.patch.object(D, "modb_install", side_effect=AssertionError("no downloads")):
            st, r, _ = c.call("/api/styles/apply", {"id": "derby", "plan": pv["plan"], "ids": ids})
        self.assertEqual(st, 200, r)
        D.use_server("main")
        self.assertEqual([e["name"] for e in D.INSTANCES["main"].meta["events"]], ["Derby night"])
        self.assertTrue(D.read_extras()["countdown"])


if __name__ == "__main__":
    unittest.main()
