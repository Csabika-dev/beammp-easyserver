"""Ban appeals (1.24.0 rules and ban appeals), dashboard side: the appeal codes made for long bans, appeals.txt for
the game plugin, the store appeals-<id>.json, the answers (unban, shorten, refuse; the code passed on by hand), the
routes and who may use them, the 5-minute upkeep, the bans.txt lock, export/import and the Discord bot's /appeal
(no network: discord_api is replaced). Nothing is written while off.

The HTTP tests with extra team accounts run on Linux; ES_HTTP_TESTS=1 runs them on Windows too."""
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
SECOND = "apl2"
HEADER = "# Managed by the BeamMP EasyServer dashboard (Players -> Ban appeals). Keep it private.\n"
DAY = 86400


def afile(inst):
    return os.path.join(inst.STATS_DIR, "appeals.txt")


def sfile(inst):
    return os.path.join(D.DATA_DIR, "appeals-%s.json" % inst.id)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def gone(path):
    try:
        os.remove(path)
    except OSError:
        pass


def code_lines(inst):
    """{name: (code, state, answer)} from appeals.txt"""
    out = {}
    for line in read(afile(inst)).split("\n"):
        if line.startswith("code="):
            name, code, state, answer = line[5:].split("\t")
            out[name] = (code, state, answer)
    return out


class AppealsBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]
        cls.dir = tempfile.mkdtemp(prefix="es-appeals-")
        cls.patches = [mock.patch.object(D, "USERS_FILE", os.path.join(cls.dir, "users.json")),
                       mock.patch.object(D, "ROLES_FILE", os.path.join(cls.dir, "roles.json"))]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        D.use_server("main")
        self.clean(self.inst)
        D.save_users([])
        self.addCleanup(self.clean, self.inst)
        self.addCleanup(D.use_server, "main")

    @staticmethod
    def clean(inst):
        D.set_server_meta(inst.id, appeals=None)
        for p in (afile(inst), sfile(inst), inst.BANS_FILE, inst.ACTIONS_FILE):
            gone(p)

    def turn_on(self, contact="", inst=None):
        D.set_server_meta((inst or self.inst).id, appeals={"on": True, "contact": contact})

    def codes(self, inst=None):
        return D.load_appeals(inst or self.inst)["codes"]

    def code_of(self, name, inst=None):
        return next((k for k, c in self.codes(inst).items() if c["name"].lower() == name.lower()), None)

    def answer(self, client=None, expect=200, **b):
        st, r, _ = (client or self.c).call("/api/appeals/answer", b)
        self.assertEqual(st, expect, r)
        return r

    def appeal(self, name, text="I was lagging, I did not ram on purpose.", who="mallory_dc"):
        item = D.add_appeal(self.inst, self.code_of(name), text, who)
        self.assertIsNotNone(item)
        return item


class Codes(AppealsBase):
    # 1
    def test_off_writes_nothing(self):
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        D.ban_player("Dave", D.now() + 7 * DAY, "", "dashboard")
        D.unban_player("Dave")
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(sfile(self.inst)))
        self.assertFalse(D.appeals_sync(self.inst))
        st, r, _ = self.c.call("/api/appeals")
        self.assertEqual(st, 200, r)
        self.assertEqual((r["on"], r["contact"], r["items"], r["open"], r["codes"], r["find"]), (False, "", [], 0, 0, None))
        self.assertEqual(r["discord"], {"ready": False, "online": False})
        self.assertTrue(r["plugin"])
        self.assertNotIn("appeals", self.inst.meta, "a GET saves nothing")
        st, r, _ = self.c.call("/api/appeals", {"on": False, "contact": "discord.gg/x"})
        self.assertEqual((st, r["note"]), (200, "Saved - works right away, no restart needed."))
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(sfile(self.inst)))
        self.assertIsNone(D.add_appeal(self.inst, "K7QM4ZP2", "some text here", "x"))
        self.assertFalse(os.path.exists(sfile(self.inst)))

    # 2
    def test_long_bans_get_codes_and_the_file(self):
        self.turn_on("discord.gg/example")
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        D.ban_player("Dave", D.now() + 7 * DAY, "", "dashboard")
        D.ban_player("Shorty", D.now() + 3600, "", "dashboard")
        codes = self.codes()
        self.assertEqual(sorted(c["name"] for c in codes.values()), ["Dave", "Mallory"])
        for k in codes:
            self.assertEqual(len(k), 8)
            self.assertTrue(set(k) <= set(D.LINK_CODE_CHARS))
            self.assertRegex(k, D.APPEAL_CODE_RE)
        m, dv = self.code_of("Mallory"), self.code_of("Dave")
        self.assertEqual(read(afile(self.inst)), HEADER + "on=on\nhow=hand\ncontact=discord.gg/example\n"
                         "code=Dave\t%s\tnone\t\ncode=Mallory\t%s\tnone\t\n" % (dv, m))
        with mock.patch.object(D, "appeals_discord_ready", return_value=True):
            self.assertTrue(D.appeals_sync(self.inst))
        self.assertIn("\nhow=discord\n", read(afile(self.inst)))
        self.assertFalse(D.appeals_discord_ready(), "no bot set up in the tests")
        # unchanged: not written again
        with mock.patch.object(D, "appeals_discord_ready", return_value=True):
            self.assertFalse(D.appeals_sync(self.inst))
        # turned off: on=off once, codes kept in the store
        D.set_server_meta("main", appeals={"on": False, "contact": ""})
        self.assertTrue(D.appeals_sync(self.inst))
        self.assertEqual(read(afile(self.inst)), HEADER + "on=off\n")
        self.assertFalse(D.appeals_sync(self.inst))

    def test_codes_in_gets_and_never_in_bans(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        code = self.code_of("Mallory")
        st, r, _ = self.c.call("/api/bans")
        self.assertEqual(st, 200)
        self.assertNotIn(code, json.dumps(r))
        st, r, _ = self.c.call("/api/appeals?code=" + code.lower())
        self.assertEqual(r["codes"], 1)
        self.assertEqual({k: r["find"][k] for k in ("name", "until", "reason", "code", "item")},
                         {"name": "Mallory", "until": 0, "reason": "ramming", "code": code, "item": None})
        st, r, _ = self.c.call("/api/appeals?code=ZZZZZZZZ")
        self.assertEqual(r["find"], {"none": True})
        st, r, _ = self.c.call("/api/appeals?code=%3Cb%3E")
        self.assertEqual(r["find"], {"none": True})

    # 3
    def test_unban_drops_the_code_keeps_items_new_ban_new_code(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        first = self.code_of("Mallory")
        self.appeal("Mallory")
        D.unban_player("mallory")
        self.assertEqual(self.codes(), {})
        self.assertEqual(len(D.load_appeals(self.inst)["items"]), 1)
        self.assertNotIn("code=", read(afile(self.inst)))
        time.sleep(1.1)                 # a new ban: a new time it was made
        D.ban_player("Mallory", 0, "again", "dashboard")
        second = self.code_of("Mallory")
        self.assertTrue(second)
        self.assertNotEqual(first, second)
        self.assertEqual(code_lines(self.inst)["Mallory"], (second, "none", ""), "the old appeal is for the old code")

    def test_an_in_game_ban_from_the_monitor_gets_a_code(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "in game: Boss")
        self.assertTrue(self.code_of("Mallory"))

    def test_damaged_settings_and_store(self):
        D.set_server_meta("main", appeals={"on": "yes", "contact": 5})
        self.assertEqual(D.appeals_cfg(self.inst), {"on": False, "contact": ""})
        D.set_server_meta("main", appeals={"on": True, "contact": "a\tb\x00" + "x" * 200})
        self.assertEqual(D.appeals_cfg(self.inst)["contact"], ("a b " + "x" * 200)[:80])
        D.set_server_meta("main", appeals="nonsense")
        self.assertFalse(D.appeals_cfg(self.inst)["on"])
        with open(sfile(self.inst), "w", encoding="utf-8") as f:
            f.write('{"codes": {"bad": {"name": "x", "at": 1}, "K7QM4ZP2": {"name": "M", "at": "1"}}, "items": [5, {"id": 1}]}')
        self.assertEqual(D.load_appeals(self.inst), {"v": 1, "codes": {}, "items": []})
        with open(sfile(self.inst), "w", encoding="utf-8") as f:
            f.write("not json")
        self.assertEqual(D.load_appeals(self.inst), {"v": 1, "codes": {}, "items": []})
        # an item with parts missing or of the wrong type: every field the card uses is there, of the right type
        with open(sfile(self.inst), "w", encoding="utf-8") as f:
            json.dump({"items": [{"id": "a1", "code": "K7QM4ZP2", "name": "M", "t": 5, "state": "refused",
                                  "ban": "x", "answer": 7, "text": ["<b>"], "from": "web", "new_until": "soon"}]}, f)
        it = D.load_appeals(self.inst)["items"][0]
        self.assertEqual(it["ban"], {"until": 0, "reason": "", "by": "", "at": 0})
        self.assertEqual((it["answer"], it["text"], it["from"], it["who"], it["by"], it["new_until"]),
                         ("", "", "discord", "", "", None))


class Answers(AppealsBase):
    # 4
    def test_unban(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        item = self.appeal("Mallory")
        self.assertEqual(code_lines(self.inst)["Mallory"][1], "open")
        st, r, _ = self.c.call("/api/appeals")
        self.assertEqual((r["open"], r["items"][0]["ban_now"]), (1, {"until": 0}))
        r = self.answer(id=item["id"], action="unban", answer="Ok, be nice.")
        self.assertEqual(r["note"], "Mallory can join again.")
        self.assertEqual(D.read_bans(), [])
        self.assertIn("\tunban\tMallory\t", read(self.inst.ACTIONS_FILE))
        it = D.load_appeals(self.inst)["items"][0]
        self.assertEqual((it["state"], it["answer"], it["by"]), ("unbanned", "Ok, be nice.", "owner"))
        self.assertGreater(it["answered_at"], 0)
        self.assertEqual(self.codes(), {})
        st, r, _ = self.c.call("/api/appeals")
        self.assertEqual((r["open"], r["items"][0]["ban_now"]), (0, None))
        r = self.answer(expect=400, id=item["id"], action="refuse")
        self.assertEqual(r["error"], "This appeal was already answered")

    def test_unban_of_a_ban_already_gone(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        item = self.appeal("Mallory")
        with mock.patch.object(D, "appeals_sync"):          # lifted without the store noticing (another writer)
            D.unban_player("Mallory")
        # 1.24.0 final pass: the ban this appeal is about is over, so it is closed, not "unbanned"
        r = self.answer(expect=400, id=item["id"], action="unban")
        self.assertEqual(r["error"], "This ban is already over")
        self.assertEqual(D.load_appeals(self.inst)["items"][0]["state"], "ended")

    def test_shorten(self):
        self.turn_on()
        D.ban_player("Mallory", D.now() + 30 * DAY, "ramming", "dashboard")
        code = self.code_of("Mallory")
        before = D.read_bans()[0]
        item = self.appeal("Mallory")
        r = self.answer(id=item["id"], action="shorten", minutes=60, answer="One more hour.")
        self.assertTrue(r["note"].startswith("The ban of Mallory now ends "), r)
        after = D.read_bans()[0]
        self.assertLessEqual(abs(after["until"] - (D.now() + 3600)), 5)
        self.assertEqual({k: after[k] for k in ("name", "reason", "by", "at")}, {k: before[k] for k in ("name", "reason", "by", "at")})
        self.assertEqual(self.code_of("Mallory"), code, "a shortened ban keeps its code")
        self.assertIn("\tunban\tMallory\t", read(self.inst.ACTIONS_FILE))
        self.assertEqual(code_lines(self.inst)["Mallory"], (code, "shortened", "One more hour."))
        it = D.load_appeals(self.inst)["items"][0]
        self.assertEqual((it["state"], it["new_until"]), ("shortened", after["until"]))

    def test_shorten_must_be_shorter_and_the_ban_there(self):
        self.turn_on()
        D.ban_player("Mallory", D.now() + 2 * DAY, "ramming", "dashboard")
        item = self.appeal("Mallory")
        r = self.answer(expect=400, id=item["id"], action="shorten", minutes=10080)
        self.assertEqual(r["error"], "That isn't shorter than the ban now")
        for bad in (30, "60", None, 60.0, True):
            r = self.answer(expect=400, id=item["id"], action="shorten", minutes=bad)
            self.assertEqual(r["error"], "Pick 1 hour, 1 day or 7 days")
        with mock.patch.object(D, "appeals_sync"):
            D.unban_player("Mallory")
        r = self.answer(expect=400, id=item["id"], action="shorten", minutes=60)
        self.assertEqual(r["error"], "This ban is already over")
        self.assertEqual(D.load_appeals(self.inst)["items"][0]["state"], "ended", "its ban is over: closed (1.24.0 final pass)")

    def test_refuse_and_the_limits(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        item = self.appeal("Mallory")
        r = self.answer(expect=400, id=item["id"], action="refuse", answer="x" * 121)
        self.assertEqual(r["error"], "The answer can have at most 120 characters")
        r = self.answer(expect=400, id=item["id"], action="forgive")
        self.assertEqual(r["error"], "Pick unban, shorten or refuse")
        r = self.answer(expect=404, id="nope", action="refuse")
        self.assertEqual(r["error"], "No such appeal")
        r = self.answer(id=item["id"], action="refuse", answer="Please read\tthe rules first.\n")
        self.assertEqual(r["note"], "Appeal refused. Mallory sees your answer when they try to join.")
        self.assertEqual(code_lines(self.inst)["Mallory"][1:], ("refused", "Please read the rules first."))
        self.assertEqual(len(D.read_bans()), 1, "a refusal leaves the ban")
        r = self.answer(expect=400, id=item["id"], action="unban")
        self.assertEqual(r["error"], "This appeal was already answered")
        self.assertEqual(D.describe_action("/api/appeals/answer", {"action": "refuse", "answer": "secret words"}),
                         "Answered a ban appeal (refuse)")
        self.assertEqual(D.describe_action("/api/appeals", {"on": True}), "Changed ban appeals")

    # 5
    def test_hand_path(self):
        self.turn_on()
        D.ban_player("Dave", 0, "spam", "dashboard")
        code = self.code_of("Dave")
        r = self.answer(expect=400, code="ZZZZZZZZ", action="refuse")
        self.assertEqual(r["error"], "No ban has this code (it may be over)")
        r = self.answer(expect=400, code="abc", action="refuse")
        self.assertEqual(r["error"], "No ban has this code (it may be over)")
        self.assertEqual(D.load_appeals(self.inst)["items"], [], "a failed answer stores nothing")
        r = self.answer(code=" " + code.lower() + " ", action="refuse", answer="No.")
        it = D.load_appeals(self.inst)["items"][0]
        self.assertEqual({k: it[k] for k in ("id", "code", "name", "from", "who", "text", "state", "answer")},
                         {"id": r["id"], "code": code, "name": "Dave", "from": "hand", "who": "", "text": "", "state": "refused", "answer": "No."})
        self.assertEqual(it["ban"]["reason"], "spam")
        self.assertEqual(code_lines(self.inst)["Dave"], (code, "refused", "No."))
        st, f, _ = self.c.call("/api/appeals?code=" + code)
        self.assertEqual(f["find"]["item"], it["id"])
        r = self.answer(expect=400, code=code, action="unban")
        self.assertEqual(r["error"], "This appeal was already answered", "one appeal per ban")

    def test_hand_path_answers_an_open_appeal_of_that_code(self):
        self.turn_on()
        D.ban_player("Dave", 0, "spam", "dashboard")
        item = self.appeal("Dave")
        self.answer(code=self.code_of("Dave"), action="unban")
        items = D.load_appeals(self.inst)["items"]
        self.assertEqual([(x["id"], x["state"]) for x in items], [(item["id"], "unbanned")])

    # 7
    def test_appeal_text_is_cleaned_and_only_json(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        raw = "<script>alert(1)</script>‮evil⁦ [x](http://y)\t\n\x00 " + "a" * 1000
        item = self.appeal("Mallory", raw, who="Mallory <@123>")
        self.assertEqual(item["text"], ("<script>alert(1)</script> evil (x)(http://y) " + "a" * 1000)[:400])
        self.assertEqual(len(item["text"]), 400)
        self.assertEqual(item["who"], "Mallory 123")
        st, r, h = self.c.call("/api/appeals")
        self.assertTrue(h.get("Content-Type", "").startswith("application/json"))
        self.assertEqual(r["items"][0]["text"], item["text"])

    def test_card_shows_the_text_as_text(self):
        """The appeal text is a plain React text node: the Players page never sets HTML (a <b>x</b> appeal shows the tags)."""
        src = read(os.path.join(harness.ROOT, "dashboard", "ui", "src", "players.jsx"))
        card = src[src.index("function Appeals("):src.index("/* ---------------- chat history")]
        self.assertIn("{x.text}", card)
        self.assertNotIn("dangerouslySetInnerHTML", src)
        self.assertNotIn("innerHTML", card)

    # 10c
    def test_text_cleaning_function(self):
        self.assertEqual(len(D.appeal_text("x" * 1000)), 400, "400, not chat_text's 300")
        self.assertEqual(D.appeal_text("a​b‌‍c  ﻿ d"), "abc d")
        self.assertEqual(D.appeal_text(None), "")
        self.assertEqual(D.appeal_text("  [b]  "), "(b)")

    # 8
    def test_store_limits(self):
        self.turn_on()
        t = D.now()
        items = [{"id": "i%03d" % i, "code": "K7QM4ZP2", "name": "M", "t": t - i, "state": "open"} for i in range(250)]
        D.save_appeals(self.inst, {"v": 1, "codes": {}, "items": items})
        self.assertEqual(len(D.load_appeals(self.inst)["items"]), 200)
        self.assertEqual(D.load_appeals(self.inst)["items"][0]["id"], "i000")
        s = D.load_appeals(self.inst)
        s["items"][-1]["t"] = t - 181 * DAY
        s["items"][-2]["t"] = t - 179 * DAY
        D.save_appeals(self.inst, s)
        left = D.load_appeals(self.inst)["items"]
        self.assertEqual(len(left), 199)
        self.assertEqual(left[-1]["t"], t - 179 * DAY)


class Upkeep(AppealsBase):
    def upkeep(self, online=False):
        """One 5-minute upkeep pass; online: with a player in online.json (the steps after "appeals" don't run)."""
        path = os.path.join(self.inst.STATS_DIR, "online.json")
        if online:
            D.write_json(path, {"t": D.now(), "players": ["Alice"]})
            self.addCleanup(gone, path)
            self.assertTrue(D.online_names())
        S = D.APP._monitor_init(self.inst)
        S["maint_next"] = 0
        with mock.patch.object(D, "light_sync") as light, mock.patch.object(D, "ensure_tools_mod") as tools:
            D.APP._monitor_one(self.inst, S)
        if online:
            light.assert_not_called()
            tools.assert_not_called()
            gone(path)

    # 10
    def test_upkeep_follows_bans_with_players_online(self):
        self.turn_on()
        t0 = D.now()
        D.ban_player("Long", t0 + 2 * DAY, "", "dashboard")
        D.ban_player("Ends", t0 + 2 * DAY + 600, "", "dashboard")
        D.ban_player("Short", t0 + 3600, "", "dashboard")
        long_code = self.code_of("Long")
        self.assertTrue(long_code and self.code_of("Ends"))
        self.assertIsNone(self.code_of("Short"), "made with an hour left: never a code")
        # 1.5 days later: under a day left, the codes stay
        with mock.patch.object(D, "now", return_value=t0 + int(1.5 * DAY)):
            self.upkeep(online=True)
            self.assertEqual(self.code_of("Long"), long_code)
            self.assertIsNone(self.code_of("Short"))
        # the Long ban ended (the other one is 10 minutes longer): its code goes
        with mock.patch.object(D, "now", return_value=t0 + 2 * DAY + 60):
            self.upkeep(online=True)
            self.assertIsNone(self.code_of("Long"))
            self.assertTrue(self.code_of("Ends"))
            self.assertNotIn("code=Long\t", read(afile(self.inst)))

    def test_shortened_to_an_hour_keeps_its_answer_line(self):
        self.turn_on()
        D.ban_player("Mallory", D.now() + 7 * DAY, "", "dashboard")
        item = self.appeal("Mallory")
        self.answer(id=item["id"], action="shorten", minutes=60, answer="Calm down.")
        self.upkeep(online=True)
        self.assertEqual(code_lines(self.inst)["Mallory"][1:], ("shortened", "Calm down."))

    def test_upkeep_and_a_lost_file(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "", "dashboard")
        os.remove(afile(self.inst))
        self.upkeep()
        self.assertIn("code=Mallory\t", read(afile(self.inst)))

    def test_upkeep_writes_nothing_while_off(self):
        D.ban_player("Mallory", 0, "", "dashboard")
        self.upkeep()
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(sfile(self.inst)))

    # 10b
    def test_appeal_lock_is_reentrant(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "", "dashboard")
        done = []

        def inside():
            D.use_server("main")
            with D._APPEAL_LOCK:
                D.unban_player("Mallory")           # its appeals_sync takes the lock again
            done.append(True)
        th = threading.Thread(target=inside, daemon=True)
        th.start()
        th.join(5)
        self.assertFalse(th.is_alive(), "the appeals lock must be re-entrant")
        self.assertEqual(done, [True])
        # and through the route
        D.ban_player("Mallory", 0, "", "dashboard")
        item = self.appeal("Mallory")
        out = []
        th = threading.Thread(target=lambda: out.append(self.c.call("/api/appeals/answer", {"id": item["id"], "action": "unban"})[0]),
                              daemon=True)
        th.start()
        th.join(5)
        self.assertFalse(th.is_alive())
        self.assertEqual(out, [200])

    def test_two_bans_at_once_both_stay(self):
        names = ["P%02d" % i for i in range(16)]
        start = threading.Barrier(len(names))

        def ban(n):
            D.use_server("main")
            start.wait(5)
            D.ban_player(n, 0, "", "dashboard")
        ths = [threading.Thread(target=ban, args=(n,), daemon=True) for n in names]
        for th in ths:
            th.start()
        for th in ths:
            th.join(10)
        self.assertEqual(sorted(b["name"] for b in D.read_bans()), names)


class ExportImport(AppealsBase):
    # 11
    def test_round_trip(self):
        self.turn_on("discord.gg/abc")
        D.ban_player("Mallory", 0, "", "dashboard")
        self.appeal("Mallory")
        data = D.export_server_data()
        self.assertEqual(data["server_meta"]["appeals"], {"on": True, "contact": "discord.gg/abc"})
        self.assertIn("appeals", D.EXPORT_META_KEYS)
        self.assertIn("appeals.txt", D.GAMES_SKIP)
        self.assertFalse(D.games_name_ok("appeals.txt"))
        self.assertNotIn("appeals-main", json.dumps(data))
        self.assertNotIn("I was lagging", json.dumps(data))

        def imp(sm):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(D.EXPORT_DATA, json.dumps({"format": "beammp-easyserver-data", "version": 1, "server_meta": sm}))
            report = {"skipped": [], "data": []}
            with zipfile.ZipFile(buf) as z:
                D.import_server_data(z, z.namelist(), report)
            return report
        D.set_server_meta("main", appeals=None)
        gone(afile(self.inst))
        imp(data["server_meta"])
        self.assertEqual(self.inst.meta["appeals"], {"on": True, "contact": "discord.gg/abc"})
        self.assertIn("contact=discord.gg/abc\n", read(afile(self.inst)), "the import rebuilds appeals.txt")
        imp(dict(data["server_meta"], appeals={"on": "yes", "contact": "x\ty" * 50}))
        self.assertEqual(self.inst.meta["appeals"], {"on": False, "contact": ("x y" * 50)[:80].strip()})
        self.assertEqual(read(afile(self.inst)), HEADER + "on=off\n")
        imp(dict(data["server_meta"], appeals=7))
        self.assertNotIn("appeals", self.inst.meta)

    def test_import_without_appeals_writes_nothing(self):
        data = D.export_server_data()
        self.assertNotIn("appeals", data["server_meta"])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(D.EXPORT_DATA, json.dumps({"format": "beammp-easyserver-data", "version": 1, "server_meta": data["server_meta"]}))
        with zipfile.ZipFile(buf) as z:
            D.import_server_data(z, z.namelist(), {"skipped": [], "data": []})
        self.assertFalse(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(sfile(self.inst)))


class SecondServer(AppealsBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = os.path.join(D.SERVERS_DIR, SECOND)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Second"\nPort = 30821\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[SECOND] = D.Instance(SECOND, {"name": "Second"})
        cls.two = D.INSTANCES[SECOND]

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop(SECOND, None)
        gone(sfile(cls.two))
        shutil.rmtree(os.path.join(D.SERVERS_DIR, SECOND), ignore_errors=True)
        super().tearDownClass()

    # 2 (unique across servers)
    def test_codes_unique_and_kept_apart(self):
        self.addCleanup(self.clean, self.two)
        self.turn_on()
        self.turn_on(inst=self.two)
        names = ["N%03d" % i for i in range(40)]
        with open(self.inst.BANS_FILE, "w", encoding="utf-8") as f:
            f.write("".join("%s\t0\t\tdashboard\t%d\n" % (n, 1000 + i) for i, n in enumerate(names)))
        with open(self.two.BANS_FILE, "w", encoding="utf-8") as f:
            f.write("".join("%s\t0\t\tdashboard\t%d\n" % (n, 1000 + i) for i, n in enumerate(names)))
        D.appeals_sync(self.inst)
        D.appeals_sync(self.two)
        a, b = set(self.codes()), set(self.codes(self.two))
        self.assertEqual((len(a), len(b)), (40, 40))
        self.assertFalse(a & b)
        # with a code from main, the second server finds nothing
        code = next(iter(a))
        st, r, _ = self.c.call("/api/appeals?code=" + code, headers={"X-ES-Server": SECOND})
        self.assertEqual(r["find"], {"none": True})
        # the same name, separate stores
        self.answer(code=self.code_of("N000"), action="refuse")
        self.assertEqual(D.load_appeals(self.two)["items"], [])

    # 9 (two servers, the same banned name: /appeal finds the code's server)
    def test_discord_appeal_finds_the_codes_server(self):
        self.addCleanup(self.clean, self.two)
        self.turn_on()
        self.turn_on(inst=self.two)
        D.ban_player("Mallory", 0, "", "dashboard")
        D.use_server(SECOND)
        D.ban_player("Mallory", 0, "", "dashboard")
        D.use_server("main")
        code = self.code_of("Mallory", self.two)
        app = mock.Mock()
        app.settings = {"discord_bot_guild": "g1"}
        bot = D.DiscordBot(app)
        bot.app_id = "a1"
        sent = []
        with mock.patch.object(D, "discord_api", lambda *a, **kw: sent.append(kw["body"])):
            D.DiscordBot.on_interaction(bot, {"type": 2, "id": "1", "token": "t", "guild_id": "g1",
                                              "data": {"name": "appeal", "options": [{"name": "code", "value": code},
                                                                                     {"name": "text", "value": "Please let me back in."}]},
                                              "member": {"user": {"id": "5", "username": "mal"}}})
        self.assertTrue(sent[0]["data"]["content"].startswith("✅"), sent)
        self.assertEqual(D.load_appeals(self.inst)["items"], [])
        self.assertEqual([x["code"] for x in D.load_appeals(self.two)["items"]], [code])
        self.assertEqual(D.I().id, "main", "the thread's server is put back")

    def test_saving_main_writes_nothing_for_the_other(self):
        self.addCleanup(self.clean, self.two)
        self.c.call("/api/appeals", {"on": True, "contact": ""})
        D.ban_player("Mallory", 0, "", "dashboard")
        self.assertTrue(os.path.exists(afile(self.inst)))
        self.assertFalse(os.path.exists(afile(self.two)))
        self.assertFalse(os.path.exists(sfile(self.two)))


class DiscordAppeal(AppealsBase):
    """9: the Discord bot's /appeal. No network: discord_api is replaced, the bot's app is a stand-in with its own
    settings and notifier (a new D.App() has no secrets on Linux, so nothing here needs a real token)."""

    TEXT = "I was lagging, I did not ram on purpose."

    def setUp(self):
        super().setUp()
        self.app = mock.Mock()
        self.app.settings = {"discord_bot_guild": "g1"}
        self.bot = D.DiscordBot(self.app)
        self.bot.app_id = "a1"
        self.sent = []
        p = mock.patch.object(D, "discord_api", lambda *a, **kw: self.sent.append((a, kw)))
        p.start()
        self.addCleanup(p.stop)

    def ask(self, code, text=None, uid="77", username="mallory_dc", global_name=None, guild="g1", user=True):
        opts = [{"name": "code", "value": code}] + ([{"name": "text", "value": text}] if text is not None else [])
        u = {"id": uid, "username": username}
        if global_name:
            u["global_name"] = global_name
        d = {"type": 2, "id": "1", "token": "t", "guild_id": guild, "data": {"name": "appeal", "options": opts},
             "member": {"user": u} if user else {}}
        self.sent.clear()
        D.DiscordBot.on_interaction(self.bot, d)
        self.assertEqual(len(self.sent), 1, self.sent)
        a, kw = self.sent[0]
        self.assertEqual((a[0], a[1]), ("POST", "/interactions/1/t/callback"))
        body = kw["body"]
        self.assertEqual(body["type"], 4, "one direct answer")
        self.assertEqual(body["data"]["flags"], 64, "private to the member who asked")
        if guild == "g1":
            self.assertEqual(body["data"]["allowed_mentions"], {"parse": []})
        return body["data"]["content"]

    def items(self):
        return D.load_appeals(self.inst)["items"]

    def test_command_only_while_on(self):
        self.assertNotIn("appeal", [c["name"] for c in self.bot.commands()])
        self.turn_on()
        cmd = next(c for c in self.bot.commands() if c["name"] == "appeal")
        self.assertEqual(cmd["description"], "Ask the server's team to lift your ban, with the code from the ban message")
        self.assertEqual((cmd["type"], cmd["contexts"]), (1, [0]))
        self.assertNotIn("default_member_permissions", cmd, "any member may use it")
        self.assertEqual(cmd["options"], [
            {"type": 3, "name": "code", "description": "The 8-letter appeal code", "required": True,
             "min_length": 8, "max_length": 8},
            {"type": 3, "name": "text", "description": "Why the ban should end (leave out to see the answer)",
             "required": False, "max_length": 400}])
        D.set_server_meta("main", appeals={"on": False, "contact": ""})
        self.assertNotIn("appeal", [c["name"] for c in self.bot.commands()])

    def test_off_and_no_account(self):
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        self.assertEqual(self.ask("K7QM4ZP2", self.TEXT), "Ban appeals are turned off on this server.")
        self.turn_on()
        code = self.code_of("Mallory")
        self.assertEqual(self.ask(code, self.TEXT, uid=""), "Ban appeals are turned off on this server.")
        self.assertEqual(self.ask(code, self.TEXT, user=False), "Ban appeals are turned off on this server.")
        self.assertEqual(self.items(), [], "never stored without a Discord account")
        self.assertEqual(self.bot.ap_tries, {}, "nor counted")

    def test_wrong_guild_gets_the_old_refusal(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        msg = self.ask(self.code_of("Mallory"), self.TEXT, guild="other")
        self.assertEqual(msg, "This bot isn't set up for this Discord server.")
        self.assertEqual(self.items(), [])

    def test_send_status_and_one_per_ban(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        code = self.code_of("Mallory")
        self.assertEqual(self.ask("abc"), "That doesn't look like an appeal code. It has 8 letters and numbers, like `K7QM4ZP2`.")
        self.assertEqual(self.ask("ZZZZZZZZ", self.TEXT, uid="1"), "❌ That code isn't known. Check it - or the ban may be over already.")
        self.assertEqual(self.ask(code, uid="2"), "This code is for the ban of **Mallory**. To appeal, use /appeal again with "
                                                   "the code and a short text.")
        self.assertEqual(self.ask(code, "too short", uid="2"),
                         "Write a little more about why the ban should end (at least 10 letters).")
        self.assertEqual(self.items(), [])
        with mock.patch.object(D, "activity") as act:
            msg = self.ask(" " + code.lower() + " ", self.TEXT, uid="3", global_name="Boss")
        self.assertEqual(msg, "✅ Your appeal for **Mallory** was sent to the server's team. Try to join again later, or use "
                              "/appeal with your code here to see the answer.")
        it = self.items()[0]
        self.assertEqual({k: it[k] for k in ("code", "name", "text", "from", "who", "state")},
                         {"code": code, "name": "Mallory", "text": self.TEXT, "from": "discord", "who": "mallory_dc", "state": "open"})
        self.assertNotIn("Boss", json.dumps(it), "the display name is never used")
        self.assertNotIn("3", [v for v in it.values() if isinstance(v, str)], "no Discord id stored")
        self.assertEqual(code_lines(self.inst)["Mallory"][1], "open")
        act.assert_called_once_with("mallory_dc", "Sent a ban appeal for Mallory", "discord", server="main")
        self.app.notifier.add.assert_called_once_with("report", "Ban appeal from Mallory",
                                                      "See Players -> Ban appeals in the dashboard.", "warning")
        self.assertNotIn("lagging", json.dumps([list(c) for c in self.app.notifier.add.call_args_list]), "no appeal text")
        # one per ban
        self.assertEqual(self.ask(code, "Another try with more words.", uid="4"),
                         "Your appeal for **Mallory** is waiting for an answer. You can send only one appeal per ban.")
        self.assertEqual(len(self.items()), 1)
        # status for every answer
        self.assertEqual(self.ask(code, uid="4"), "Your appeal for **Mallory** is waiting for an answer.")
        self.answer(id=it["id"], action="refuse", answer="Read the *rules* @everyone")
        self.assertEqual(self.ask(code, uid="5"), "❌ Your appeal for **Mallory** was refused.\nAnswer: Read the \\*rules\\* \\@everyone")
        s = D.load_appeals(self.inst)
        s["items"][0].update(state="refused", answer="")
        D.save_appeals(self.inst, s)
        self.assertEqual(self.ask(code, uid="5"), "❌ Your appeal for **Mallory** was refused.")
        s["items"][0].update(state="shortened", new_until=1764750000, answer="Calm down.")
        D.save_appeals(self.inst, s)
        self.assertEqual(self.ask(code, uid="5"), "Your appeal for **Mallory**: the ban was made shorter. It ends <t:1764750000:R>."
                                                   "\nAnswer: Calm down.")
        s["items"][0].update(state="open", answer="")
        D.save_appeals(self.inst, s)
        self.answer(id=it["id"], action="unban")
        self.assertEqual(self.code_of("Mallory"), None, "the code is gone with the ban")
        self.assertEqual(self.ask(code, uid="6"), "✅ Your appeal for **Mallory** was accepted. You can join again.")
        self.assertEqual(self.ask(code, self.TEXT, uid="6"),
                         "✅ Your appeal for **Mallory** was accepted. You can join again. You can send only one appeal per ban.")

    def test_names_are_escaped(self):
        self.turn_on()
        D.ban_player("Mal_lory-x", 0, "", "dashboard")
        msg = self.ask(self.code_of("Mal_lory-x"))
        self.assertIn("**Mal\\_lory\\-x**", msg)

    def test_one_notification_per_server_in_15_minutes(self):
        self.turn_on()
        for n in ("Mallory", "Dave", "Eve"):
            D.ban_player(n, 0, "", "dashboard")
        self.ask(self.code_of("Mallory"), self.TEXT, uid="1")
        self.ask(self.code_of("Dave"), self.TEXT, uid="2")
        self.assertEqual(self.app.notifier.add.call_count, 1)
        self.assertEqual(len(self.items()), 2, "the second one is in the card")
        self.bot.ap_said["main"] = D.now() - 901
        self.ask(self.code_of("Eve"), self.TEXT, uid="3")
        self.assertEqual(self.app.notifier.add.call_count, 2)
        self.assertEqual(self.app.notifier.add.call_args[0][1], "Ban appeal from Eve")

    def test_tries_per_account(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "", "dashboard")
        for i in range(5):
            self.assertTrue(self.ask("ZZZZZZZ%d" % (i + 2), self.TEXT).startswith("❌ That code isn't known"))
        self.assertEqual(self.ask(self.code_of("Mallory"), self.TEXT), "Too many tries. Try again in an hour.")
        self.assertEqual(self.ask("abc"), "Too many tries. Try again in an hour.", "counted before the code is read")
        self.assertEqual(self.items(), [])
        self.assertEqual(len(self.bot.ap_tries["77"]), 5)
        # another account is not held up; an hour later this one may try again
        self.assertTrue(self.ask(self.code_of("Mallory"), uid="78").startswith("This code is for the ban of"))
        with mock.patch.object(D, "now", return_value=D.now() + 3601):
            self.assertTrue(self.ask(self.code_of("Mallory"), self.TEXT).startswith("✅"))
        # at most 1000 accounts kept
        self.bot.ap_tries = {str(i): [D.now()] for i in range(1000)}
        self.ask("abc", uid="new")
        self.assertEqual(len(self.bot.ap_tries), 1000)
        self.assertNotIn("0", self.bot.ap_tries)
        self.assertIn("new", self.bot.ap_tries)

    def test_busy_after_30_new_appeals_an_hour(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "", "dashboard")
        t = D.now()
        self.bot.ap_all.extend([t - 4000] * 3 + [t - 10] * 30)
        self.assertEqual(self.ask(self.code_of("Mallory"), self.TEXT), "Appeals are busy right now. Try again later.")
        self.assertEqual(self.items(), [])
        self.assertEqual(len(self.bot.ap_all), 30, "older than an hour dropped")
        self.bot.ap_all.popleft()
        self.assertTrue(self.ask(self.code_of("Mallory"), self.TEXT, uid="9").startswith("✅"))
        self.assertEqual(len(self.bot.ap_all), 30)

    def test_text_is_cleaned(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "", "dashboard")
        self.ask(self.code_of("Mallory"), "[free mods](http://x) <@&1> ​" + "a" * 500)
        self.assertEqual(len(self.items()[0]["text"]), 400)
        self.assertTrue(self.items()[0]["text"].startswith("(free mods)(http://x) <@&1> aaa"))


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(AppealsBase):
    def add(self, name, role):
        self.c.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.c.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.c.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_tables(self):
        self.assertEqual(D.required_role("GET", "/api/appeals"), "moderator")
        self.assertEqual(D.required_role("POST", "/api/appeals"), "admin")
        self.assertEqual(D.required_role("POST", "/api/appeals/answer"), "moderator")
        self.assertEqual(D.perm_group("GET", "/api/appeals"), "players")
        self.assertEqual(D.perm_group("POST", "/api/appeals"), "players")
        self.assertEqual(D.perm_group("POST", "/api/appeals/answer"), "players")
        for p in ("/api/appeals", "/api/appeals/answer"):
            self.assertNotIn(p, D.CONTAINER_OFF)

    # 6
    def test_who_may_do_what(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        item = self.appeal("Mallory", "Secret words of the player.")
        viewer = self.add("aplview", "viewer")
        st, r, _ = viewer.call("/api/appeals")
        self.assertEqual(st, 403)
        self.assertNotIn("Secret words", json.dumps(r))
        self.assertEqual(viewer.call("/api/appeals/answer", {"id": item["id"], "action": "refuse"})[0], 403)
        st, r, _ = viewer.call("/api/bans")
        self.assertEqual(st, 200)
        self.assertNotIn(self.code_of("Mallory"), json.dumps(r))
        mod = self.add("aplmod", "moderator")
        st, r, _ = mod.call("/api/appeals")
        self.assertEqual((st, r["items"][0]["text"]), (200, "Secret words of the player."))
        self.assertEqual(mod.call("/api/appeals", {"on": False, "contact": ""})[0], 403)
        self.assertTrue(D.appeals_cfg(self.inst)["on"])
        good = mod.csrf
        mod.csrf = ""
        self.assertEqual(mod.call("/api/appeals/answer", {"id": item["id"], "action": "refuse"})[0], 403)
        mod.csrf = good
        self.answer(mod, id=item["id"], action="refuse")
        self.assertEqual(D.load_appeals(self.inst)["items"][0]["by"], "aplmod")
        D.save_roles([{"id": "c_aplplay1", "name": "Marshal", "perms": ["players"]},
                      {"id": "c_aplconf1", "name": "Configurer", "perms": ["config"]}])
        conf = self.add("aplconf", "c_aplconf1")
        self.assertEqual(conf.call("/api/appeals")[0], 403)
        self.assertEqual(conf.call("/api/appeals", {"on": False})[0], 403)
        marshal = self.add("aplmarshal", "c_aplplay1")
        self.assertEqual(marshal.call("/api/appeals")[0], 200)
        D.ban_player("Dave", 0, "", "dashboard")
        self.answer(marshal, code=self.code_of("Dave"), action="refuse")
        st, r, _ = marshal.call("/api/appeals", {"on": True, "contact": "discord.gg/m"})
        self.assertEqual(st, 200, r)
        self.assertEqual(D.appeals_cfg(self.inst)["contact"], "discord.gg/m")
        st, r, _ = self.c.call("/api/appeals", {"on": True, "contact": "x" * 81})
        self.assertEqual((st, r["error"]), (400, "The contact text can have at most 80 characters"))
        self.assertEqual(Client(self.base).call("/api/appeals")[0], 401)


class FinalPass124(AppealsBase):
    """1.24.0 final pass: an appeal belongs to one ban. Answering it never lifts or shortens a newer ban of that
    name, and an appeal whose ban ended unanswered leaves the open list."""

    def two_bans(self, lift_quietly, name="Mallory"):
        D.ban_player(name, D.now() + 30 * DAY, "ramming", "dashboard")
        item = self.appeal(name)
        if lift_quietly:                # lifted without the store noticing (another writer)
            with mock.patch.object(D, "appeals_sync"):
                D.unban_player(name)
        else:
            D.unban_player(name)
        time.sleep(1.1)                 # a new ban: a new time it was made
        with mock.patch.object(D, "appeals_sync", D.appeals_sync if not lift_quietly else lambda inst: False):
            D.ban_player(name, 0, "cheating", "dashboard")
        return item

    def test_old_appeal_never_lifts_a_newer_ban(self):
        self.turn_on()
        for name, action, extra in (("Mallory", "unban", {}), ("Dave", "shorten", {"minutes": 60})):
            item = self.two_bans(lift_quietly=True, name=name)
            newer = next(b for b in D.read_bans() if b["name"] == name)
            st, r, _ = self.c.call("/api/appeals")
            self.assertIsNone(next(x for x in r["items"] if x["id"] == item["id"])["ban_now"],
                              "the card shows the appeal's own ban only")
            r = self.answer(expect=400, id=item["id"], action=action, **extra)
            self.assertEqual(r["error"], "This ban is already over")
            self.assertIn(newer, D.read_bans(), "the newer ban stays as it was")
            it = next(x for x in D.load_appeals(self.inst)["items"] if x["id"] == item["id"])
            self.assertEqual(it["state"], "ended")
        self.assertEqual(len(D.read_bans()), 2)

    def test_a_ban_that_ends_closes_its_open_appeals(self):
        self.turn_on()
        item = self.two_bans(lift_quietly=False)
        it = D.load_appeals(self.inst)["items"][0]
        self.assertEqual((it["id"], it["state"]), (item["id"], "ended"))
        self.assertGreater(it["answered_at"], 0)
        st, r, _ = self.c.call("/api/appeals")
        self.assertEqual(r["open"], 0)
        r = self.answer(expect=400, id=item["id"], action="unban")
        self.assertEqual(r["error"], "This appeal was already answered")
        self.assertEqual(len(D.read_bans()), 1, "the newer ban stays")
        self.assertEqual(D.DiscordBot.appeal_status(it), "Your appeal for **Mallory** wasn't answered before the ban ended.")

    def test_unban_and_shorten_touch_only_the_ban_made_at_that_time(self):
        D.ban_player("Mallory", D.now() + 30 * DAY, "ramming", "dashboard")
        b = D.read_bans()[0]
        self.assertFalse(D.shorten_ban("Mallory", D.now() + 60, at=b["at"] - 1))
        self.assertIsNone(D.unban_player("Mallory", at=b["at"] - 1))
        self.assertEqual(D.read_bans(), [b])
        self.assertEqual(D.unban_player("mallory", at=b["at"]), "Mallory")
        self.assertEqual(D.read_bans(), [])

    def test_ended_is_a_stored_state(self):
        self.turn_on()
        D.ban_player("Mallory", 0, "ramming", "dashboard")
        item = self.appeal("Mallory")
        D.unban_player("Mallory")
        self.assertEqual([x["id"] for x in D.load_appeals(self.inst)["items"] if x["state"] == "ended"], [item["id"]])


if __name__ == "__main__":
    unittest.main()
