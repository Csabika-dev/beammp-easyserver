"""Server styles (1.23.0), work package 3 "Style undo": style_undo, POST /api/styles/undo and "undo_until" in
GET /api/styles.

Like test_styles_apply.py, most tests work on a server of their own ("sty", emptied before each test). Nothing is
downloaded. The plain function tests run everywhere; the HTTP tests run on Linux (ES_HTTP_TESTS=1 runs them on
Windows too)."""
import json
import os
import time
import unittest
from unittest import mock

import harness
from harness import D, Client
from test_styles_apply import make_server, reset_server, drop_server, tree_hash, style, line, a_track, NoDownloads, \
    IDS, SRV, STYLE_META

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
S4 = "A style is being applied right now. Try again in a moment."
S9 = "There's nothing to undo."
S10 = "The undo for this style has run out (it lasts 24 hours)."
S11 = "That isn't the newest style any more. Reload the page."
S12 = "Undid %s: put back %d settings and removed %d added things."
S13 = " Kept %d things that were changed after the style."


def snapshot():
    """What every read_* function of the areas a style touches gives now (classes without their rev), plus the
    events and timed messages as stored."""
    inst = D.I()
    cl = D.read_classes_cfg()
    cl.pop("rev")
    return json.loads(json.dumps({
        "games": D.read_games_cfg(), "laps": D.read_laps_cfg(), "classes": cl, "money": D.read_money_cfg(),
        "chal": D.read_chal_cfg(), "veh": D.read_veh(), "extras": D.read_extras(), "mod": D.read_mod(),
        "msg": D.read_messages(), "events": D.events_cfg(inst, True), "timed": D.timed_msgs(inst)}))


def apply_fn(sid, ids=None):
    """Apply a style with the functions (no HTTP): every line that can run, or the ids given."""
    D.use_server(SRV)
    st = style(sid)
    lines = D.style_plan(st, D.I(), True)
    if ids is None:
        ids = [l["id"] for l in lines if l["can"]]
    n, rec, err = D.style_apply(st, D.style_select(lines, ids), D.I(), "owner")
    assert err is None, err
    return n, rec


def undo_fn(may_events=True):
    D.use_server(SRV)
    rec = D.INSTANCES[SRV].meta["style"]
    return D.style_undo(D.I(), rec, may_events)


# ----------------------------------------------------------------------------- plain function tests (everywhere)
class Undo(unittest.TestCase):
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

    def test_10_every_style_comes_back_on_a_fresh_server(self):
        for track in (False, True):
            for sid in IDS:
                reset_server()
                D.use_server(SRV)
                if track:
                    a_track("Ring", "hirochi_raceway")
                before = snapshot()
                n, rec = apply_fn(sid)
                self.assertGreater(n, 0, sid)
                self.assertNotEqual(snapshot(), before, sid)
                back, gone, kept, err = undo_fn()
                self.assertIsNone(err, sid)
                self.assertEqual(kept, [], sid)
                self.assertEqual(snapshot(), before, sid)
                u = rec["undo"]
                added = len(u["added"]["tags"]) + len(u["added"]["messages"]) + len(u["added"]["events"]) + \
                    len(u["added"]["timed"])
                self.assertEqual((back, gone), (len(u["set"]) + (1 if u["champ"] else 0), added), sid)
                meta = D.INSTANCES[SRV].meta
                self.assertNotIn("undo", meta["style"])
                self.assertEqual((meta["style"]["id"], meta["style"]["t"]), (sid, rec["t"]))
                self.assertIsNone(D.style_undo_open(D.I()))
                self.assertIsNone(D.style_last(D.I())["undo_until"])

    def test_10_an_untouched_league_is_switched_off_not_paused(self):
        apply_fn("race-league")
        g = D.read_games_cfg()
        self.assertTrue(g["champ"] and g["champ_started"] and g["champ_id"])
        undo_fn()
        g = D.read_games_cfg()
        self.assertEqual((g["champ"], g["champ_started"], g["champ_id"], g["champ_guests"]), (False, 0, "", True))
        # so the next Race league preview can start a new league again
        self.assertTrue(line(D.style_plan(style("race-league"), D.I(), True), "champ.on")["can"])

    def test_10_a_league_with_a_played_round_is_kept(self):
        apply_fn("race-league")
        cid = D.read_games_cfg()["champ_id"]
        D.write_champ_file([{"name": "Anna", "points": 25, "races": 1, "wins": 1, "podiums": 1}], 1, cid)
        back, gone, kept, err = undo_fn()
        self.assertIsNone(err)
        self.assertIn({"id": "champ.on", "why": "champ_rounds"}, kept)
        g = D.read_games_cfg()
        self.assertEqual((g["champ"], g["champ_id"], g["champ_name"]), (True, cid, "Race league"))
        self.assertFalse(D.read_laps_cfg()["on"])               # the rest went back

    def test_10_a_league_whose_standings_cant_be_read_is_kept(self):
        apply_fn("race-league")
        cid = D.read_games_cfg()["champ_id"]
        path = D.laps_file("champ.tsv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("garbage that is not a header or a row\n")
        self.assertTrue(D.champ_open(D.read_games_cfg())["damaged"])
        kept = undo_fn()[2]
        self.assertIn({"id": "champ.on", "why": "champ_rounds"}, kept)
        g = D.read_games_cfg()
        self.assertEqual((g["champ"], g["champ_id"]), (True, cid))

    def test_10_a_replaced_league_is_left_alone(self):
        apply_fn("race-league")
        D.write_games_cfg(dict(D.read_games_cfg(), champ_id="0123456789", champ_name="Owner's own"))
        back, gone, kept, err = undo_fn()
        self.assertIsNone(err)
        g = D.read_games_cfg()
        self.assertEqual((g["champ"], g["champ_id"], g["champ_name"]), (True, "0123456789", "Owner's own"))
        self.assertNotIn("champ.on", [k["id"] for k in kept])

    def test_10_a_value_changed_after_the_apply_is_kept(self):
        apply_fn("drift-night")
        D.write_extras(dict(D.read_extras(), every=6))
        D.write_messages(dict(D.read_messages(), welcome_text=["My own text"]))
        back, gone, kept, err = undo_fn()
        self.assertIsNone(err)
        self.assertEqual(D.read_extras()["every"], 6)
        self.assertEqual(D.read_extras()["countdown"], False)          # unchanged since: back
        msg = D.read_messages()
        self.assertEqual((msg["welcome"], msg["welcome_text"]), (False, ["My own text"]))
        self.assertEqual(kept, [{"id": "extras.every", "why": "changed"}, {"id": "msg.welcome", "why": "changed"}])

    def test_10_things_the_owner_removed_or_added_since(self):
        apply_fn("drift-night")
        ex = D.read_extras()
        D.write_extras(dict(ex, tags=[t for t in ex["tags"] if t != "LEAD"] + ["MINE"]))
        msg = D.read_messages()
        D.write_messages(dict(msg, messages=msg["messages"][1:] + ["Owner line"]))
        back, gone, kept, err = undo_fn()
        self.assertIsNone(err)
        self.assertEqual(D.read_extras()["tags"], ["DRIFT", "COP", "CRUISE", "RACE", "CHILL", "AFK", "MINE"])
        self.assertEqual(D.read_messages()["messages"], ["Owner line"])
        self.assertTrue(D.read_messages()["announce"] is False)       # turned on by the style: off again

    def test_10_announcements_that_were_on_stay_on(self):
        D.write_messages(dict(D.read_messages(), announce=True, messages=["Owner line"]))
        apply_fn("derby")
        self.assertEqual(len(D.read_messages()["messages"]), 3)
        undo_fn()
        msg = D.read_messages()
        self.assertEqual((msg["announce"], msg["messages"]), (True, ["Owner line"]))

    def test_10_an_edited_event_is_kept(self):
        apply_fn("derby")
        ev = D.INSTANCES[SRV].meta["events"]
        D.set_server_meta(SRV, events=[dict(ev[0], text="Edited by the owner")])
        back, gone, kept, err = undo_fn()
        self.assertIsNone(err)
        self.assertEqual([e["text"] for e in D.INSTANCES[SRV].meta["events"]], ["Edited by the owner"])
        self.assertEqual(kept, [{"id": "event.add", "why": "edited"}])
        self.assertNotIn("timed_msgs", D.INSTANCES[SRV].meta)          # an exact match: removed

    def test_10_an_event_saved_again_unchanged_is_removed(self):
        apply_fn("cruise-roleplay")
        # what the Events page does on save: every event through clean_event again
        ev = D.INSTANCES[SRV].meta["events"][0]
        again, err = D.clean_event(json.loads(json.dumps(ev)), set(D.BUILTIN_MAPS), set(), D.read_tracks())
        self.assertIsNone(err)
        self.assertEqual(D.style_event_sig(again), D.style_event_sig(ev))
        D.set_server_meta(SRV, events=[again])
        self.assertEqual(undo_fn()[2], [])
        self.assertNotIn("events", D.INSTANCES[SRV].meta)

    def test_10_a_running_event_is_kept(self):
        apply_fn("derby")
        ev = D.INSTANCES[SRV].meta["events"][0]
        D.set_server_meta(SRV, event_active={"id": ev["id"], "name": ev["name"], "end": D.now() + 600})
        kept = undo_fn()[2]
        self.assertEqual(kept, [{"id": "event.add", "why": "running"}])
        self.assertEqual(D.INSTANCES[SRV].meta["events"], [ev])

    def test_10_an_event_with_signups_is_kept(self):
        apply_fn("derby")
        ev = D.INSTANCES[SRV].meta["events"][0]
        D.set_server_meta(SRV, event_signup={"on": True, "remind": 0, "max": 50, "interested": False})
        with mock.patch.object(D, "event_signup_count", return_value=2) as cnt, \
                mock.patch.object(D, "write_signup_txt") as w:
            kept = undo_fn()[2]
        self.assertEqual(cnt.call_args[0][1]["id"], ev["id"])
        self.assertEqual(kept, [{"id": "event.add", "why": "signups"}])
        self.assertEqual(D.INSTANCES[SRV].meta["events"], [ev])
        w.assert_not_called()                                  # nothing removed: signup.txt stays as it is
        # nobody signed up: removed, and signup.txt is written again
        reset_server()
        D.set_server_meta(SRV, event_signup={"on": True, "remind": 0, "max": 50, "interested": False})
        with mock.patch.object(D, "write_signup_txt") as w:
            apply_fn("derby")
            w.reset_mock()
            self.assertEqual(undo_fn()[2], [])
        w.assert_called_once()
        self.assertNotIn("events", D.INSTANCES[SRV].meta)

    def test_06c_a_malformed_stored_event_survives_apply_and_undo(self):
        bad = {"id": "bad00001", "name": "Broken", "days": "Fri", "at": "20:00", "minutes": 60, "map": "italy"}
        other = {"at": "10:00", "days": [1], "text": "Owner's timed line", "discord": False, "on": True}
        D.set_server_meta(SRV, events=[bad], timed_msgs=[other])
        apply_fn("drift-night")
        self.assertEqual(len(D.INSTANCES[SRV].meta["events"]), 2)
        undo_fn()
        self.assertEqual(D.INSTANCES[SRV].meta["events"], [bad])
        self.assertEqual(D.INSTANCES[SRV].meta["timed_msgs"], [other])

    def test_an_edited_timed_message_is_kept(self):
        apply_fn("drift-night")
        t = D.INSTANCES[SRV].meta["timed_msgs"][0]
        D.set_server_meta(SRV, timed_msgs=[dict(t, at="19:00")])
        kept = undo_fn()[2]
        self.assertEqual(kept, [{"id": "timed.add", "why": "edited"}])
        self.assertEqual(D.INSTANCES[SRV].meta["timed_msgs"], [dict(t, at="19:00")])

    def test_without_events_rights_the_event_stays(self):
        apply_fn("drift-night")
        ev, tm = D.INSTANCES[SRV].meta["events"], D.INSTANCES[SRV].meta["timed_msgs"]
        back, gone, kept, err = undo_fn(may_events=False)
        self.assertIsNone(err)
        self.assertEqual(kept, [{"id": "event.add", "why": "role"}, {"id": "timed.add", "why": "role"}])
        self.assertEqual((D.INSTANCES[SRV].meta["events"], D.INSTANCES[SRV].meta["timed_msgs"]), (ev, tm))
        self.assertFalse(D.read_games_cfg()["drift"])                 # the settings went back

    def test_a_write_error_part_way_can_be_undone_again(self):
        before = snapshot()
        apply_fn("race-league")
        with mock.patch.object(D, "write_extras", side_effect=PermissionError(13, "Access is denied", "extras.txt")):
            back, gone, kept, err = undo_fn()
        self.assertIsInstance(err, OSError)
        self.assertIn("undo", D.INSTANCES[SRV].meta["style"])           # the record stays
        self.assertFalse(D.read_games_cfg()["champ"])                   # written before the error
        self.assertTrue(D.read_extras()["countdown"])                   # not yet
        back, gone, kept, err = undo_fn()                               # again: goes on where it stopped
        self.assertIsNone(err)
        self.assertEqual(kept, [])
        self.assertEqual(snapshot(), before)

    def test_damaged_records_do_no_harm(self):
        apply_fn("drift-night")
        rec = D.INSTANCES[SRV].meta["style"]
        bad = dict(rec, undo={"set": [{"f": "nope", "k": "x", "was": 1, "now": 2}, "junk", {"f": "games"}],
                              "added": {"tags": "DRIFT", "messages": [1, None], "events": [{"id": 5}, "x"],
                                        "timed": ["x"]},
                              "champ": {"id": "abc", "was": {"champ": True}}})
        D.set_server_meta(SRV, style=bad)
        before = snapshot()
        back, gone, kept, err = undo_fn()
        self.assertEqual((back, gone, kept, err), (0, 0, [], None))
        self.assertEqual(snapshot(), before)


# ----------------------------------------------------------------------------- over HTTP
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
        p = mock.patch.object(D, "modb_install", mock.Mock(side_effect=NoDownloads("a style must never download")))
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        D.use_server(SRV)

    def call(self, path, body=None, c=None, srv=SRV):
        return (c or self.owner).call(path, body, headers={"X-ES-Server": srv})

    def apply(self, sid, c=None, srv=SRV):
        st, pv, _ = self.call("/api/styles/preview?id=" + sid, c=c, srv=srv)
        self.assertEqual(st, 200, pv)
        ids = [l["id"] for l in pv["lines"] if l["tick"]]
        st, j, _ = self.call("/api/styles/apply", {"id": sid, "plan": pv["plan"], "ids": ids}, c=c, srv=srv)
        self.assertEqual(st, 200, j)
        return D.INSTANCES[srv].meta["style"]

    def undo(self, t, c=None, srv=SRV):
        st, j, _ = self.call("/api/styles/undo", {"t": t}, c=c, srv=srv)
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
        end = time.time() + 5
        while len(self.activity_lines()) <= had and time.time() < end:
            time.sleep(0.02)
        return json.loads(self.activity_lines()[-1])

    # 10
    def test_10_undo_race_league(self):
        D.use_server(SRV)
        before = snapshot()
        rec = self.apply("race-league")
        last = self.call("/api/styles")[1]["last"]
        self.assertEqual(last["undo_until"], rec["t"] + D.STYLE_UNDO_SECS)
        time.sleep(0.3)                     # the apply's activity line is in
        had = len(self.activity_lines())
        st, j = self.undo(last["t"])
        self.assertEqual(st, 200, j)
        u = rec["undo"]
        n_set = len(u["set"]) + 1
        n_add = len(u["added"]["tags"]) + len(u["added"]["messages"]) + 2
        self.assertEqual(j, {"ok": True, "note": S12 % ("Race league", n_set, n_add), "kept": []})
        D.use_server(SRV)
        self.assertEqual(snapshot(), before)
        act = self.last_activity(had)
        self.assertEqual((act["action"], act["server"], act["ok"]), ("Undid the server style Race league", SRV, True))
        last = self.call("/api/styles")[1]["last"]
        self.assertEqual((last["id"], last["name"], last["t"], last["undo_until"]),
                         ("race-league", "Race league", rec["t"], None))
        # second undo
        self.assertEqual(self.undo(rec["t"]), (400, {"ok": False, "error": S9}))

    def test_10_kept_things_are_counted_in_the_note(self):
        rec = self.apply("drift-night")
        D.use_server(SRV)
        D.write_extras(dict(D.read_extras(), every=6))
        ev = D.INSTANCES[SRV].meta["events"]
        D.set_server_meta(SRV, events=[dict(ev[0], minutes=60)])
        st, j = self.undo(rec["t"])
        self.assertEqual(st, 200, j)
        self.assertTrue(j["note"].endswith(S13 % 2), j)
        self.assertEqual(j["kept"], [{"id": "extras.every", "why": "changed"}, {"id": "event.add", "why": "edited"}])

    def test_10_run_out_and_wrong_t(self):
        self.assertEqual(self.undo(1), (400, {"ok": False, "error": S9}))
        rec = self.apply("derby")
        before = self.files()
        for t in (rec["t"] - 1, None, str(rec["t"]), True):
            self.assertEqual(self.undo(t), (409, {"ok": False, "error": S11}), t)
        self.assertEqual(self.files(), before)
        # 24 hours later
        old = dict(rec, t=D.now() - D.STYLE_UNDO_SECS - 1)
        D.set_server_meta(SRV, style=old)
        self.assertIsNone(self.call("/api/styles")[1]["last"]["undo_until"])
        self.assertEqual(self.undo(old["t"]), (400, {"ok": False, "error": S10}))
        self.assertEqual(D.INSTANCES[SRV].meta["style"], {k: v for k, v in old.items() if k != "undo"})
        self.assertTrue(D.read_games_cfg()["derby"] and D.read_extras()["countdown"])      # nothing went back
        self.assertEqual(self.undo(old["t"]), (400, {"ok": False, "error": S9}))

    def test_10_a_new_apply_replaces_the_undo(self):
        first = self.apply("drift-night")
        time.sleep(1.1)                    # another second: another t
        second = self.apply("derby")
        self.assertEqual(self.undo(first["t"]), (409, {"ok": False, "error": S11}))
        st, j = self.undo(second["t"])
        self.assertEqual(st, 200, j)
        D.use_server(SRV)
        self.assertTrue(D.read_games_cfg()["drift"])          # Drift night stays
        self.assertEqual([e["name"] for e in D.INSTANCES[SRV].meta["events"]], ["Drift night"])

    # 11
    def test_11_moderators_and_viewers_get_nothing(self):
        rec = self.apply("drift-night")
        for role in ("moderator", "viewer"):
            c = self.user("su" + role[:3], role)
            self.assertEqual(self.undo(rec["t"], c=c)[0], 403, role)
        self.assertIn("undo", D.INSTANCES[SRV].meta["style"])

    def test_11_custom_role_without_events(self):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Config only", "perms": ["config"]})
        self.assertEqual(st, 200, r)
        rid = r["id"]
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": rid})
        c = self.user("suconf", rid)
        rec = self.apply("drift-night")             # by the owner: with the event
        st, j = self.undo(rec["t"], c=c)
        self.assertEqual(st, 200, j)
        self.assertEqual(j["kept"], [{"id": "event.add", "why": "role"}, {"id": "timed.add", "why": "role"}])
        self.assertEqual([e["name"] for e in D.INSTANCES[SRV].meta["events"]], ["Drift night"])
        D.use_server(SRV)
        self.assertFalse(D.read_games_cfg()["drift"])

    def test_11_an_account_limited_to_another_server(self):
        rec = self.apply("drift-night")
        c = self.user("sumain", "viewer", servers={"main": "admin"})
        self.assertEqual(self.undo(rec["t"], c=c)[0], 403)
        self.assertIn("undo", D.INSTANCES[SRV].meta["style"])

    def test_routes_and_groups(self):
        self.assertEqual(D.required_role("POST", "/api/styles/undo"), "admin")
        self.assertEqual(D.perm_group("POST", "/api/styles/undo"), "config")
        self.assertEqual(D.api_handler_name("POST", "/api/styles/undo"), "post_styles_undo")
        self.assertEqual(D.describe_action("/api/styles/undo", {"name": "Derby"}), "Undid the server style Derby")

    # 12
    def test_12_csrf(self):
        rec = self.apply("drift-night")
        before = self.files()
        c = self.owner
        good = c.csrf
        try:
            c.csrf = ""
            self.assertEqual(self.undo(rec["t"])[0], 403)
        finally:
            c.csrf = good
        self.assertEqual(self.files(), before)
        self.assertIn("undo", D.INSTANCES[SRV].meta["style"])

    # 13
    def test_13_another_server_is_not_touched(self):
        rec = self.apply("race-league")
        D.use_server("main")
        main = tree_hash(D.I().STATS_DIR)
        meta = json.dumps(D.INSTANCES["main"].meta, sort_keys=True)
        self.assertEqual(self.undo(rec["t"])[0], 200)
        D.use_server("main")
        self.assertEqual(tree_hash(D.I().STATS_DIR), main)
        self.assertEqual(json.dumps(D.INSTANCES["main"].meta, sort_keys=True), meta)
        # and main has nothing to undo of the other server's style
        self.assertEqual(self.undo(rec["t"], srv="main")[0:2], (400, {"ok": False, "error": S9}))

    # 15
    def test_15_one_at_a_time(self):
        rec = self.apply("drift-night")
        self.assertTrue(D.STYLE_LOCK.acquire(blocking=False))
        try:
            before = self.files()
            self.assertEqual(self.undo(rec["t"]), (409, {"ok": False, "error": S4}))
            self.assertEqual(self.files(), before)
        finally:
            D.STYLE_LOCK.release()
        self.assertEqual(self.undo(rec["t"])[0], 200)


if __name__ == "__main__":
    unittest.main()
