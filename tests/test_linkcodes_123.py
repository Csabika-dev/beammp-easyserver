"""1.23 security fix: the /link codes come from the dashboard's pool (secrets module), each works once, and a code never
moves a BeamMP name away from the Discord account that holds it. Made-up names, ids and codes only."""
import json
import os
import unittest
from unittest import mock

import harness
from harness import D


class LinkCodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = harness.owner()
        D.APP.settings.update({"discord_bot": True, "discord_bot_guild": "123456"})
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        D.write_json(D.DLINKS_FILE, {})
        D.write_json(D.LINKPOOL_FILE, {})
        self.inst.meta["discord_gate"] = {"on": True, "role": ""}
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        p = mock.patch.object(D, "activity", lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)

    @classmethod
    def tearDownClass(cls):
        cls.inst.meta.pop("discord_gate", None)
        D.write_json(D.LINKPOOL_FILE, {})
        for n in ("discord.txt", "linkcodes.txt"):
            try:
                os.remove(os.path.join(cls.inst.STATS_DIR, n))
            except OSError:
                pass

    def handed(self, name, code, pool=True, t=None):
        """The plugin gave this code to this name (and it came from the pool, unless pool=False)."""
        if pool:
            harness.pool_code(code)
        with open(os.path.join(self.inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": t or D.now(), "ev": "linkcode", "name": name, "code": code}) + "\n")

    def pool_file(self):
        with open(os.path.join(self.inst.STATS_DIR, "linkcodes.txt"), encoding="utf-8") as f:
            return f.read()

    def test_a_link_held_by_another_discord_account_is_never_replaced(self):
        self.handed("Vic", "VKTM22")
        self.assertIn("Linked **Vic**", D.APP.bot.do_link("111", "vic_dc", [], "VKTM22"))
        # someone else gets hold of a code for the same name (guessed, or the victim's next one)
        self.handed("Vic", "VKTM33")
        msg = D.APP.bot.do_link("666", "mal_dc", [], "VKTM33")
        self.assertEqual(msg, "❌ **Vic** is already linked to another Discord account. That account can /unlink "
                              "first, or ask the server's team.")
        self.assertEqual(D.dlinks()["vic"]["uid"], "111")
        # the holder can still link again, and after /unlink the name is free for the other account
        self.assertIn("Linked **Vic**", D.APP.bot.do_link("111", "vic_dc", [], "VKTM33"))
        D.APP.bot.do_unlink("111")
        self.handed("Vic", "VKTM44")
        self.assertIn("Linked **Vic**", D.APP.bot.do_link("666", "mal_dc", [], "VKTM44"))

    def test_a_code_works_once(self):
        self.handed("Ula", "ULAA22")
        self.assertIn("Linked **Ula**", D.APP.bot.do_link("222", "ula_dc", [], "ULAA22"))
        self.assertIn("isn't known", D.APP.bot.do_link("222", "ula_dc", [], "ULAA22"))
        self.assertNotIn("ULAA22", D.linkpool_state().get("main", {}))

    def test_only_codes_from_the_pool_count(self):
        # an old plugin (or a made-up line in events.log) with its own math.random code
        self.handed("Pat", "PATT22", pool=False)
        self.assertIsNone(D.dlink_find_code("PATT22"))
        self.assertIn("isn't known", D.APP.bot.do_link("333", "pat_dc", [], "PATT22"))
        self.assertEqual(D.dlinks(), {})
        # a code given to two names (a plugin restart before the dashboard saw the first): neither
        self.handed("Rey", "TWNN22")
        self.assertEqual(D.dlink_find_code("TWNN22"), "Rey")
        self.handed("Sam", "TWNN22")
        self.assertIn("TWNN22", D.linkpool_state().get("main", {}))
        self.assertIsNone(D.dlink_find_code("TWNN22"))
        self.assertNotIn("TWNN22", D.linkpool_state().get("main", {}))     # and it goes, so both get a new code
        D.linkpool_tick(self.inst)
        self.assertNotIn("TWNN22", self.pool_file())
        # older than 30 minutes: as before
        self.handed("Tom", "QLDD22", t=D.now() - 1900)
        self.assertIsNone(D.dlink_find_code("QLDD22"))

    def test_the_pool(self):
        calls = []
        real = D.secrets.choice
        with mock.patch.object(D.secrets, "choice", lambda s: calls.append(s) or real(s)):
            self.assertTrue(D.linkpool_tick(self.inst))
        self.assertTrue(calls and all(s == D.LINK_CODE_CHARS for s in calls), "not made with secrets.choice")
        text = self.pool_file()
        self.assertLessEqual(abs(int(text.split("\nt=", 1)[1].split("\n", 1)[0]) - D.now()), 2)
        pool = [ln[5:] for ln in text.splitlines() if ln.startswith("pool=")]
        self.assertEqual(len(pool), D.LINKPOOL_N)
        self.assertEqual(len(set(pool)), D.LINKPOOL_N)
        self.assertTrue(all(D.DLINK_CODE.fullmatch(c) for c in pool))
        # in the order they were made, not sorted: the plugin hands them out from the top, and a sorted list would
        # tell a player that the next player's code comes after his own in the alphabet
        self.assertNotEqual(pool, sorted(pool))
        self.assertEqual(pool, [c for c, v in D.linkpool_state()["main"].items() if not v])
        # the plugin handed one out: it moves to live= and the pool is filled again
        D.linkpool_tick(self.inst, {pool[0]: D.now() - 60})
        text = self.pool_file()
        self.assertIn("live=%s\n" % pool[0], text)
        self.assertNotIn("pool=%s\n" % pool[0], text)
        self.assertEqual(text.count("pool="), D.LINKPOOL_N)
        # 30 minutes after it was handed out it is gone
        st = D.linkpool_state()
        st["main"][pool[0]] = D.now() - 1801
        D.write_json(D.LINKPOOL_FILE, st)
        D.linkpool_tick(self.inst)
        self.assertNotIn(pool[0], self.pool_file())
        # never in Export or the backups (a code there could be used on this computer)
        self.assertFalse(D.games_name_ok("linkcodes.txt"))

    def test_no_pool_where_no_code_can_be_used(self):
        self.inst.meta["discord_gate"] = {"on": False, "role": ""}
        with mock.patch.object(D, "signup_link_on", lambda: False):
            self.assertFalse(D.linkpool_tick(self.inst))
        self.inst.meta["discord_gate"] = {"on": True, "role": ""}
        with mock.patch.object(D, "signup_link_on", lambda: False):
            self.assertTrue(D.linkpool_tick(self.inst))     # "Discord members only" on: a pool


if __name__ == "__main__":
    unittest.main()
