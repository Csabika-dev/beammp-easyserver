"""Championships and tournaments on the dashboard's side (1.19): reading and writing champ.tsv, the hand-over
with the plugin (App._champ_tick), past championships with their final standings, the final results card and
the player's place on the profile. No HTTP here, so these run on Windows too."""
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D

FILES = ("games.txt", "champ.tsv", "champs.tsv", "champfinal.tsv", "events.log")


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()                     # the dashboard (D.APP) is up
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        for name in FILES:                  # put back whatever was there
            path = self.stats(name)
            old = open(path, "rb").read() if os.path.exists(path) else None
            self.addCleanup(self._restore, path, old)
            if os.path.exists(path):
                os.remove(path)
        meta = self.inst.meta
        old = {k: meta.get(k) for k in ("results_post", "results_seen")}
        self.addCleanup(lambda: D.set_server_meta("main", **old))

    @staticmethod
    def _restore(path, old):
        if old is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "wb") as f:
                f.write(old)

    def stats(self, name):
        return os.path.join(D.INSTANCES["main"].STATS_DIR, name)

    def read(self, name):
        if not os.path.exists(self.stats(name)):
            return ""
        with open(self.stats(name), encoding="utf-8", newline="") as f:
            return f.read()

    def write(self, name, text):
        with open(self.stats(name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def start(self, **kw):
        """games.txt with a running championship."""
        cfg = D.read_games_cfg()
        cfg.update(dict(champ=True, champ_name="Spring Cup", champ_started=D.now() - 3600), **kw)
        D.write_games_cfg(cfg)
        return D.read_games_cfg()

    def tick(self):
        D.APP._champ_tick(self.inst)


class ChampFile(Base):
    def test_headers_are_never_players(self):
        self.write("champ.tsv", "#rounds\t3\n#id\tABCDEF1234\n#done\t1700000000\tasked\n#weird\t5\t5\t5\t5\n"
                                "Bob\t50\t3\t1\t3\nbad line\nAnn\t50\t3\t1\t2\nbob\t99\t1\t1\t1\nCid\t-1\t1\t1\t1\n\t1\t1\t1\t1\n")
        f = D.read_champ_file()
        self.assertEqual((f["rounds"], f["id"], f["done"], f["why"]), (3, "abcdef1234", 1700000000, "asked"))
        self.assertEqual([(r["name"], r["points"]) for r in f["rows"]], [("Bob", 50), ("Ann", 50)])   # podiums break the tie
        self.assertEqual(D.read_champ(), ([], 0))                                  # games.txt has no id: another one's file
        self.start(champ_id="abcdef1234")
        self.assertEqual(D.read_champ(), (f["rows"], 3))                          # the status page and Discord use this
        self.write("champ.tsv", "#rounds\t1\n#id\tnot-an-id\nAnn\t5\t1\t0\t1\n")
        self.assertEqual(D.read_champ_file()["id"], "?")                         # nobody's id: counts as another one
        self.assertEqual(D.champ_open({"champ_id": "abcdef1234"})["rows"], [])
        self.write("champ.tsv", "#rounds\t1\nAnn\t5\t1\t0\t1\n")                  # no id yet: this championship's
        self.assertEqual(len(D.champ_open({"champ_id": "abcdef1234"})["rows"]), 1)

    def test_oversized_file_is_read_like_the_plugin_does(self):
        row = "Player%05d\t1\t1\t0\t0\n"
        self.write("champ.tsv", "#rounds\t1\n" + "".join(row % i for i in range(5000)))
        f = D.read_champ_file()
        self.assertEqual(len(f["rows"]), D.CHAMP_ROWS["league"])                  # never more than the plugin keeps
        self.write("champ.tsv", "#rounds\t1\n" + "x" * (D.CHAMP_FILE_MAX + 100) + "\t1\t1\t1\t1\n#id\tabcdef1234\n")
        f = D.read_champ_file()
        self.assertEqual((f["rows"], f["id"]), ([], ""))                          # past 64 kB: not read at all

    def test_waits_while_the_plugin_swaps_the_file(self):
        """On Windows the plugin removes champ.tsv and then renames champ.tsv.tmp; a read in between must not
        see empty standings (champ_add would then write a file with only the new player)."""
        self.addCleanup(lambda: os.path.exists(self.stats("champ.tsv.tmp")) and os.remove(self.stats("champ.tsv.tmp")))
        self.write("champ.tsv.tmp", "#rounds\t2\nAnn\t43\t2\t1\t2\n")
        real_sleep, slept = time.sleep, []

        def swap(sec):                                   # the plugin finishes its rename while we wait
            slept.append(sec)
            os.replace(self.stats("champ.tsv.tmp"), self.stats("champ.tsv"))
        with mock.patch.object(D.time, "sleep", swap):
            f = D.read_champ_file()
        self.assertEqual((len(slept), f["rounds"], [r["name"] for r in f["rows"]]), (1, 2, ["Ann"]))
        os.remove(self.stats("champ.tsv"))
        self.write("champ.tsv.tmp", "left over")         # no champ.tsv for good: gives up after half a second
        t0 = time.time()
        self.assertEqual(D.read_champ_file()["rows"], [])
        self.assertLess(time.time() - t0, 3)
        self.assertIs(time.sleep, real_sleep)

    def test_write_keeps_the_plugin_tmp_name_free(self):
        self.write("champ.tsv.tmp", "the plugin is writing this")
        self.addCleanup(lambda: os.remove(self.stats("champ.tsv.tmp")))
        D.write_champ_file([{"name": "B\tob", "points": 3, "races": 1, "wins": 0, "podiums": 1},
                            {"name": "Ann", "points": 9, "races": 1, "wins": 1, "podiums": 1}], 1, "abcdef1234")
        self.assertEqual(self.read("champ.tsv"), "#rounds\t1\n#id\tabcdef1234\nAnn\t9\t1\t1\t1\nBob\t3\t1\t0\t1\n")
        self.assertEqual(self.read("champ.tsv.tmp"), "the plugin is writing this")


class Games(Base):
    def test_old_games_txt_and_bad_values(self):
        self.write("games.txt", "champ=on\nchamp_name=Old\n")
        cfg = D.read_games_cfg()
        self.assertEqual((cfg["champ_id"], cfg["champ_format"], cfg["champ_total"], cfg["champ_games"], cfg["champ_min"],
                          cfg["champ_count"], cfg["champ_guests"], cfg["champ_state"], cfg["champ_finish"]),
                         ("", "league", 0, ["race"], 2, "all", True, "running", 0))
        self.write("games.txt", "champ_id=XYZ\nchamp_format=cup\nchamp_total=99\nchamp_games=cnr,koth,,race\nchamp_min=1\n"
                                "champ_count=mods\nchamp_guests=off\nchamp_state=signup\nchamp_finish=12x\n")
        cfg = D.read_games_cfg()
        self.assertEqual((cfg["champ_id"], cfg["champ_format"], cfg["champ_total"], cfg["champ_games"], cfg["champ_min"],
                          cfg["champ_count"], cfg["champ_guests"], cfg["champ_state"], cfg["champ_finish"]),
                         ("", "cup", 20, ["race", "koth"], 2, "all", False, "signup", 0))
        self.write("games.txt", "champ_format=league\nchamp_state=signup\nchamp_total=1\nchamp_games=cnr\n")
        cfg = D.read_games_cfg()
        self.assertEqual((cfg["champ_state"], cfg["champ_total"], cfg["champ_games"]), ("running", 0, ["race"]))
        D.write_games_cfg(cfg)
        self.assertEqual(D.read_games_cfg(), cfg)                                 # what is written is read back the same

    def test_long_games_txt_is_read_to_the_end(self):
        self.write("games.txt", "# " + "x" * 5000 + "\nchamp=on\nchamp_format=cup\n")
        self.assertEqual(D.read_games_cfg()["champ_format"], "cup")

    def test_summary_rounds_and_profile(self):
        cfg = self.start(champ_id="abcdef1234", champ_format="cup", champ_total=3)
        t = D.now()
        evs = [{"t": t - 50, "ev": "champround", "id": "abcdef1234", "name": "Spring Cup", "round": 1, "of": 3, "kind": "derby", "what": "",
                "rows": [{"name": "Ann", "place": 1, "pts": 25}, {"name": "Bob", "place": 0, "pts": 0}, "junk"], "top": []},
               {"t": t - 40, "ev": "champround", "id": "0000000000", "round": 1, "of": 0, "kind": "race", "rows": []},
               {"t": t - 30, "ev": "champround", "id": "abcdef1234", "round": 2, "of": 3, "kind": "poker", "what": "Ring",
                "rows": [{"name": "Bob", "place": True, "pts": 99999}]}]
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in evs))
        self.write("champ.tsv", "#rounds\t2\n#id\tabcdef1234\nAnn\t25\t2\t1\t1\nBob\t25\t2\t0\t1\n")
        d = D.games_summary()
        self.assertEqual((d["champ_rounds"], d["champ_done"], d["champ_total"]), (2, False, 3))
        self.assertEqual([(r["round"], r["kind"], r["what"]) for r in d["champ_round_list"]], [(2, "race", "Ring"), (1, "derby", "")])
        self.assertEqual(d["champ_round_list"][0]["rows"], [{"name": "Bob", "place": 0, "pts": 9999}])
        self.assertEqual(d["champ_round_list"][1]["rows"], [{"name": "Ann", "place": 1, "pts": 25}, {"name": "Bob", "place": 0, "pts": 0}])
        self.assertEqual(D.player_profile("bob")["champ"], {"pos": 2, "of": 2, "points": 25, "name": "Spring Cup"})
        self.assertIsNone(D.player_profile("Nobody")["champ"])
        D.write_games_cfg(dict(cfg, champ=False))
        self.assertIsNone(D.player_profile("bob")["champ"])
        self.write("champ.tsv", "#rounds\t2\n#id\t1111111111\nAnn\t25\t2\t1\t1\n")    # another championship's file
        D.write_games_cfg(cfg)
        self.assertEqual(D.games_summary()["champ_table"], [])
        self.assertIsNone(D.player_profile("Ann")["champ"])


class Tick(Base):
    def test_old_championship_gets_an_id(self):
        self.write("games.txt", "champ=on\nchamp_name=From 1.18\n")
        self.write("champ.tsv", "#rounds\t2\nAnn\t43\t2\t1\t2\n")
        self.tick()
        cid = D.read_games_cfg()["champ_id"]
        self.assertRegex(cid, r"^[0-9a-f]{8,12}$")
        self.assertEqual(self.read("champ.tsv"), "#rounds\t2\nAnn\t43\t2\t1\t2\n")  # the plugin adopts it
        self.tick()
        self.assertEqual(D.read_games_cfg()["champ_id"], cid)
        self.write("games.txt", "champ=off\n")
        self.tick()
        self.assertEqual(D.read_games_cfg()["champ_id"], "")                    # nothing running: nothing to do

    def test_done_is_archived_once(self):
        cfg = self.start(champ_id="abcdef1234", champ_format="cup", champ_total=2)
        self.write("champ.tsv", "#rounds\t2\n#id\tabcdef1234\n#done\t%d\trounds\nAnn\t43\t2\t1\t2\nBob\t36\t2\t1\t2\nCid\t0\t2\t0\t0\n" % D.now())
        self.tick()
        after = D.read_games_cfg()
        self.assertEqual((after["champ"], after["champ_id"], after["champ_finish"]), (False, "", 0))
        self.assertEqual(self.read("champ.tsv"), "")
        lines = self.read("champs.tsv").splitlines()
        self.assertEqual(len(lines), 1)
        p = lines[0].split("\t")
        self.assertEqual((p[0], p[1], p[2], p[3], p[6], p[7]), ("Spring Cup", "Ann", "43", "2", "abcdef1234", "cup"))
        self.assertEqual(self.read("champfinal.tsv").count("abcdef1234\t"), 3)
        # the same championship again (the plugin wrote its file once more, or it was switched on by hand): kept once
        D.write_games_cfg(cfg)
        self.write("champ.tsv", "#rounds\t2\n#id\tabcdef1234\n#done\t%d\trounds\nAnn\t43\t2\t1\t2\n" % D.now())
        self.tick()
        self.tick()
        self.assertEqual(len(self.read("champs.tsv").splitlines()), 1)
        self.assertEqual(self.read("champfinal.tsv").count("abcdef1234\t"), 3)
        h = D.read_champ_history()
        self.assertEqual((h[0]["id"], h[0]["format"], [r["name"] for r in h[0]["rows"]]), ("abcdef1234", "cup", ["Ann", "Bob", "Cid"]))

    def test_a_file_the_plugin_is_reading_is_written_a_moment_later(self):
        # Windows: a file another program has open can't be replaced. The plugin opens games.txt and walletops.tsv
        # for a moment every few seconds; a finished tournament must not be archived but left switched on (it would
        # then start again from round 0 under the same id, and never be archived a second time).
        self.start(champ_id="abcdef1234", champ_format="cup", champ_total=2)
        self.write("champ.tsv", "#rounds\t2\n#id\tabcdef1234\n#done\t%d\trounds\nAnn\t43\t2\t1\t2\n" % D.now())
        real, busy = os.replace, {"n": 0}

        def replace(a, b):
            if b.endswith("games.txt") and busy["n"] < 3:
                busy["n"] += 1
                raise PermissionError(13, "Access is denied")
            return real(a, b)
        with mock.patch.object(D, "IS_WIN", True), mock.patch.object(D.os, "replace", replace):
            self.tick()
        self.assertEqual(busy["n"], 3)
        self.assertEqual((D.read_games_cfg()["champ"], len(self.read("champs.tsv").splitlines())), (False, 1))
        # elsewhere (or still busy after half a second) the error is not hidden
        with mock.patch.object(D, "IS_WIN", False), mock.patch.object(D.os, "replace", mock.Mock(side_effect=PermissionError)):
            self.assertRaises(PermissionError, D.shared_write, self.stats("games.txt"), "x\n")

    def test_done_of_another_championship_is_left_alone(self):
        self.start(champ_id="abcdef1234")
        self.write("champ.tsv", "#rounds\t2\n#id\t1111111111\n#done\t%d\trounds\nAnn\t43\t2\t1\t2\n" % D.now())
        self.tick()
        self.assertTrue(D.read_games_cfg()["champ"])
        self.assertEqual(self.read("champs.tsv"), "")

    def test_end_it_falls_back_after_90_seconds(self):
        self.start(champ_id="abcdef1234", champ_finish=D.now() - 30)
        self.write("champ.tsv", "#rounds\t1\n#id\tabcdef1234\nAnn\t25\t1\t1\t1\n")
        self.tick()
        self.assertTrue(D.read_games_cfg()["champ"])                            # the plugin still has time
        self.start(champ_id="abcdef1234", champ_finish=D.now() - 91)
        self.tick()
        self.assertFalse(D.read_games_cfg()["champ"])
        self.assertIn("\tAnn\t25\t1\t", self.read("champs.tsv"))
        self.assertEqual(self.read("champ.tsv"), "")

    def test_switched_on_again_without_the_start_form_is_a_league(self):
        """A server template (Racing) or POST /api/games {"champ": true} switches the championship on after a tournament
        ended: that is a league like in 1.18, not the ended tournament's settings - a "running" tournament nobody had
        signed up for, where no round could count and nobody could sign up."""
        h = D.Handler.__new__(D.Handler)
        out = []
        h.send = lambda code, body=None, **k: out.append((code, body))
        h.fail = lambda code, msg, **k: out.append((code, msg))
        D.Handler._champ_action(h, "champ_new", {"name": "Cup", "format": "cup", "total": 3, "games": ["derby"], "min": 4,
                                                 "count": "admins", "guests": False})
        D.Handler._champ_action(h, "champ_state", {"state": "running"})
        D.Handler._champ_action(h, "champ_end", {})
        self.assertEqual(out[-1][0], 200)
        D.Handler._games_save(h, {"champ": True})
        cfg = D.read_games_cfg()
        self.assertEqual({k: cfg[k] for k in ("champ", "champ_format", "champ_total", "champ_games", "champ_min", "champ_count",
                                              "champ_guests", "champ_state", "champ_finish")},
                         {"champ": True, "champ_format": "league", "champ_total": 0, "champ_games": ["race"], "champ_min": 2,
                          "champ_count": "all", "champ_guests": True, "champ_state": "running", "champ_finish": 0})
        self.assertGreater(cfg["champ_started"], 0)
        # one that is running is left as it is by any other save
        D.Handler._champ_action(h, "champ_new", {"name": "Cup 2", "format": "cup", "total": 4})
        D.Handler._games_save(h, {"champ": True, "race": True})
        cfg = D.read_games_cfg()
        self.assertEqual((cfg["champ_format"], cfg["champ_total"], cfg["champ_state"], cfg["champ_min"]), ("cup", 4, "signup", 3))
        # the template applies the same rule
        import inspect
        self.assertIn("champ_switched_on(cfg)", inspect.getsource(D.Handler.post_template))

    def test_a_whole_tournament_with_files_only(self):
        """The owner starts a tournament, players sign up, it runs, the plugin plays its rounds and marks it done,
        and the dashboard keeps it with its final standings."""
        h = D.Handler.__new__(D.Handler)
        out = []
        h.send = lambda code, body=None, **k: out.append((code, body))
        h.fail = lambda code, msg, **k: out.append((code, {"ok": False, "error": msg}))
        call = lambda b: (D.Handler._champ_action(h, b["action"], b), out[-1])[1]
        self.assertEqual(call({"action": "champ_new", "name": "Cup", "format": "cup", "total": 2, "games": ["race", "koth"]})[0], 200)
        cid = D.read_games_cfg()["champ_id"]
        for n in ("Ann", "Bob", "Cid"):
            self.assertEqual(call({"action": "champ_add", "name": n})[0], 200)
        self.assertEqual(call({"action": "champ_state", "state": "running"})[0], 200)
        cfg = D.read_games_cfg()
        self.assertEqual((cfg["champ_state"], cfg["champ_total"], cfg["champ_games"]), ("running", 2, ["race", "koth"]))
        # the plugin: two rounds, then done
        self.write("champ.tsv", "#rounds\t2\n#id\t%s\n#done\t%d\trounds\nBob\t50\t2\t2\t2\nAnn\t36\t2\t0\t2\nCid\t30\t2\t0\t2\n" % (cid, D.now()))
        self.write("events.log", json.dumps({"t": D.now(), "ev": "champ", "id": cid, "name": "Cup", "format": "cup", "rounds": 2,
                                             "why": "rounds", "winner": "Bob", "badge": True,
                                             "top": [{"name": "Bob", "pts": 50, "wins": 2}]}) + "\n")
        self.tick()
        self.assertFalse(D.read_games_cfg()["champ"])
        h0 = D.read_champ_history()[0]
        self.assertEqual((h0["name"], h0["winner"], h0["points"], h0["races"], h0["id"], h0["format"]), ("Cup", "Bob", 50, 2, cid, "cup"))
        self.assertEqual([(r["name"], r["points"]) for r in h0["rows"]], [("Bob", 50), ("Ann", 36), ("Cid", 30)])
        self.assertEqual(D.recent_result_cards(0)[-1]["headline"], "Bob wins!")
        self.assertEqual(call({"action": "champ_delete", "id": cid})[0], 200)
        self.assertEqual(D.read_champ_history(), [])

    def test_only_the_newest_20_final_standings_are_kept(self):
        for i in range(22):
            cid = "%010x" % (i + 1)
            self.start(champ_id=cid, champ_name="C%d" % i)
            self.write("champ.tsv", "#rounds\t1\n" + "".join("P%d\t%d\t1\t0\t0\n" % (j, 300 - j) for j in range(250)))
            self.assertEqual(D.end_champ(D.read_games_cfg()), "P0")
        final = D.read_champ_final()
        self.assertEqual(len(final), D.CHAMP_FINAL_KEEP)
        self.assertNotIn("%010x" % 1, final)
        self.assertEqual(len(final["%010x" % 22]), D.CHAMP_FINAL_ROWS)
        self.assertEqual(len(D.read_champ_history()), 20)


class History(Base):
    def test_six_seven_and_eight_columns(self):
        self.write("champs.tsv", "Old\tZed\t40\t2\t100\t200\n"
                                 "Seven\tYan\t30\t3\t300\t400\tabcdef1234\n"
                                 "Eight\tXi\t20\t4\t500\t600\t1234567890\tcup\n"
                                 "Bad\tW\tx\t1\t1\t1\n"
                                 "Nine\tV\t1\t1\t1\t1\tabcdef1234\tcup\textra\n"
                                 "Odd\tU\t1\t1\t1\t1\tnot-hex\tpoker\n")
        self.write("champfinal.tsv", "1234567890\tXi\t20\t4\t2\t3\n1234567890\tWu\t10\t4\t1\t2\nabcdef1234\tYan\t30\t3\t1\t3\nzzz\tA\t1\t1\t1\t1\n")
        h = D.read_champ_history()
        self.assertEqual([x["name"] for x in h], ["Odd", "Eight", "Seven", "Old"])
        self.assertEqual([x["format"] for x in h], ["league", "cup", "league", "league"])
        self.assertEqual([x["id"] for x in h[1:3]], ["1234567890", "abcdef1234"])
        self.assertRegex(h[0]["id"], r"^[0-9a-f]{12}$")
        self.assertEqual([r["name"] for r in h[1]["rows"]], ["Xi", "Wu"])
        self.assertEqual(h[3]["rows"], [])


class Cards(Base):
    def test_final_card_is_posted_once_and_escaped(self):
        t = D.now()
        e = {"t": t - 5, "ev": "champ", "id": "abcdef1234", "name": "Spring Cup", "format": "league", "rounds": 4, "why": "asked",
             "winner": "@everyone", "badge": True,
             "top": [{"name": "@everyone", "pts": 61, "wins": 2}, {"name": "**Bob**", "pts": 1, "wins": 0}, {"pts": 3}, "x"]}
        self.write("events.log", json.dumps(e) + "\n")
        card = D.result_card(e)
        self.assertEqual((card["kind"], card["title"], card["headline"], card["note"]), ("champ", "Spring Cup", "@everyone wins!", "4 rounds"))
        self.assertEqual([(r["place"], r["name"], r["value"]) for r in card["rows"]], [(1, "@everyone", "61 points"), (2, "**Bob**", "1 point")])
        self.assertEqual(D.result_card(dict(e, winner="", name="", top=None))["headline"], "Final standings")
        self.assertEqual(D.result_card(dict(e, winner="", name=""))["title"], "Championship")
        posts = []
        D.set_server_meta("main", results_post={"on": True}, results_seen=t - 60)
        with mock.patch.object(D, "webhook_parts", lambda: ("1", "x")), \
                mock.patch.object(D, "webhook_call", lambda m, body=None, **k: posts.append(body)):
            D.APP._results_tick(self.inst)
            D.APP._results_tick(self.inst)
        self.assertEqual(len(posts), 1)
        emb = posts[0]["embeds"][0]
        self.assertEqual(posts[0]["allowed_mentions"], {"parse": []})
        self.assertTrue(emb["title"].startswith("🏆 "))
        self.assertEqual(emb["color"], D.RESULT_COLORS["champ"])
        self.assertNotIn("@everyone", emb["description"].replace("\\@everyone", ""))
        self.assertIn("\\*\\*Bob\\*\\*", emb["description"])


class Roles(unittest.TestCase):
    def test_games_needs_an_admin_with_the_config_tick(self):
        self.assertEqual(D.required_role("POST", "/api/games"), "admin")
        self.assertEqual(D.perm_group("POST", "/api/games"), "config")
        self.assertEqual(D.required_role("GET", "/api/games"), "viewer")
        self.assertIn("/api/games", D.ACTION_LABELS)


class Page(unittest.TestCase):
    """The Games page's side (dashboard/ui/src, built into webui.html): it knows every badge and card the
    dashboard sends, its start form sends what post_games accepts, and its texts can be translated."""
    UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def js_keys(self, src, const):
        m = re.search(r"const %s = \{([^}]*)\}" % const, src)
        self.assertTrue(m, const)
        return set(re.findall(r"(\w+):", m.group(1)))

    def test_every_badge_and_card_has_an_icon_and_colour(self):
        games = self.src("games.jsx")
        self.assertEqual({b[0] for b in D.BADGES} - self.js_keys(games, "BADGE_ICON"), set())
        self.assertEqual(set(D.RESULT_COLORS) - self.js_keys(games, "CARD_COLORS"), set())
        self.assertIn('["/champ join", "sign up for the tournament that\'s open"]', games)

    def test_start_form_matches_the_server(self):
        games = self.src("games.jsx")
        for i in ("ch_name", "ch_type", "ch_total", "ch_count", "ch_min", "ch_guests"):
            self.assertRegex(games, r'id="%s"' % i)
        self.assertIn('id={"ch_g_" + g}', games)
        # the choices it offers are the ones post_games takes
        m = re.search(r"const CHAMP_GAMES = \[(.*?)\];", games)
        self.assertEqual(tuple(re.findall(r'\["(\w+)", ', m.group(1))), D.CHAMP_GAMES)
        self.assertEqual(set(re.findall(r'<option value="(\w+)">\{"(?:League|Tournament)', games)), set(D.CHAMP_FORMATS))
        self.assertEqual(set(re.findall(r'<option value="(\w+)">\{"(?:Every game|Only games)', games)), set(D.CHAMP_COUNT))
        # a new championship defaults to: a league, races, 3 players, every game, no guests (spec 4.1)
        self.assertIn('{ name: "", format: "league", total: 5, games: ["race"], count: "all", min: 3, guests: false }', games)
        for act in ("champ_new", "champ_state", "champ_add", "champ_remove", "champ_fix", "champ_end", "champ_delete"):
            self.assertIn('action: "%s"' % act, games, act)
        # starting a new one asks first when the old one has rounds, and also when it only has players signed up
        self.assertIn("d.champ && d.champ_rounds > 0 && !(await askDanger(", games)
        self.assertIn("d.champ && !d.champ_rounds && d.champ_table.length > 0 && !(await askDanger(", games)

    def test_texts_are_found_for_translation(self):
        import importlib
        sys.path.insert(0, os.path.join(os.path.dirname(self.UI), os.pardir, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ("League - everyone can score, runs until you end it", "Tournament - players sign up, fixed number of rounds",
                  "Type", "Which games give points", "Races", "Demolition derby", "King of the hill", "Who can make a round count",
                  "Every game", "Only games started by an admin", "Players needed for a round to count", "Number of rounds",
                  "Guests can score", "Sign-up open", "Close sign-up and start", "Round {} of {}", "1 round", "{} rounds", "Rounds",
                  "Add a player", "Which player should be added?", "Correct points", "New points for {}", "Final standings",
                  "Delete", "Delete this championship from the list?", "This can't be undone.", "Create championship",
                  "End the championship",
                  "Positions come from each player's game, so a modified game can cheat. Remove a player or correct the points here if that happens.",
                  "Championship: place {} of {}, {} points", "sign up for the tournament that's open"):
            self.assertIn(k, i18n.keys, k)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Close sign-up and start", "Championship: place ", "Delete this championship from the list?", "ch_g_"):
            self.assertIn(text, page, "run: cd dashboard/ui && npm run build")


if __name__ == "__main__":
    unittest.main()
