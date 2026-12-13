"""Discord members only: players link their BeamMP name with a code the game shows them."""
import json
import os
import unittest
import urllib.error
from unittest import mock

import harness
from harness import D


class DiscordMembersOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = harness.owner()
        cls.before = {k: D.APP.settings.get(k) for k in ("discord_bot", "discord_bot_guild")}
        D.APP.settings.update({"discord_bot": True, "discord_bot_guild": "123456"})
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        D.write_json(D.DLINKS_FILE, {})

    def gate_file(self):
        with open(os.path.join(self.inst.STATS_DIR, "discord.txt"), encoding="utf-8") as f:
            return f.read()

    def code(self, name, code):
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        harness.pool_code(code)
        with open(os.path.join(self.inst.STATS_DIR, "events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": D.now(), "ev": "linkcode", "name": name, "code": code}) + "\n")

    def save(self, **b):
        st, r, _ = self.c.call("/api/discordgate", dict({"on": True, "role": ""}, **b))
        self.assertEqual(st, 200, r)

    def test_link_with_the_code_from_the_game(self):
        self.save()
        self.assertIn("on=on", self.gate_file())
        self.code("Alice", "K7QM4Z")
        with mock.patch.object(D, "activity", lambda *a, **k: None):
            self.assertIn("isn't known", D.APP.bot.do_link("42", "alice_dc", [], "ZZZZZZ"))
            self.assertIn("Linked **Alice**", D.APP.bot.do_link("42", "alice_dc", [], "k7qm4z"))
        self.assertIn("name=alice", self.gate_file())
        st, r, _ = self.c.call("/api/discordgate")
        self.assertEqual([(x["name"], x["user"], x["allowed"]) for x in r["links"]], [("Alice", "alice_dc", True)])
        # one BeamMP name per Discord account: linking another name replaces it
        self.code("Alice2", "PQRS23")
        with mock.patch.object(D, "activity", lambda *a, **k: None):
            D.APP.bot.do_link("42", "alice_dc", [], "PQRS23")
        self.assertEqual(sorted(D.dlinks()), ["alice2"])

    def test_role_needed(self):
        self.save(role="99999")
        self.code("Bob", "BBBB22")
        with mock.patch.object(D, "activity", lambda *a, **k: None):
            self.assertIn("don't have the role", D.APP.bot.do_link("7", "bob_dc", ["11111"], "BBBB22"))
        self.assertNotIn("name=bob", self.gate_file())
        self.code("Cara", "CCCC33")
        with mock.patch.object(D, "activity", lambda *a, **k: None):
            D.APP.bot.do_link("8", "cara_dc", ["99999"], "CCCC33")
        self.assertIn("name=cara", self.gate_file())
        self.assertEqual(self.c.call("/api/discordgate", {"on": True, "role": "drop table"})[0], 400)

    def test_left_the_discord_or_lost_the_role(self):
        self.save(role="99999")
        D.write_json(D.DLINKS_FILE, {
            "dana": {"name": "Dana", "uid": "1", "member": True, "roles": ["99999"]},
            "eve": {"name": "Eve", "uid": "2", "member": True, "roles": ["99999"]}})
        D.write_dgate(self.inst)
        self.assertIn("name=dana", self.gate_file())

        def api(method, path, token=None, body=None, timeout=20):
            if path.endswith("/1"):
                raise urllib.error.HTTPError(path, 404, "Unknown Member", {}, None)
            return {"roles": []}
        with mock.patch.object(D, "discord_api", api), mock.patch.object(D.time, "sleep", lambda s: None):
            D.APP.bot.recheck_links("token")
        g = self.gate_file()
        self.assertNotIn("name=dana", g)
        self.assertNotIn("name=eve", g)
        self.assertFalse(D.dlinks()["dana"]["member"])

    def test_owner_can_unlink(self):
        self.save()
        D.write_json(D.DLINKS_FILE, {"fay": {"name": "Fay", "uid": "3", "member": True, "roles": []}})
        D.write_dgate(self.inst)
        st, r, _ = self.c.call("/api/discordgate/unlink", {"name": "Fay"})
        self.assertEqual(st, 200, r)
        self.assertNotIn("name=fay", self.gate_file())
        self.assertEqual(self.c.call("/api/discordgate/unlink", {"name": "Fay"})[0], 404)

    def test_needs_the_bot(self):
        D.APP.settings.update({"discord_bot": False})
        try:
            self.assertEqual(self.c.call("/api/discordgate", {"on": True})[0], 400)
        finally:
            D.APP.settings.update({"discord_bot": True})

    @classmethod
    def tearDownClass(cls):
        D.APP.settings.update(cls.before)       # other test files share this dashboard: hand its settings back
        cls.inst.meta.pop("discord_gate", None)
        try:
            os.remove(os.path.join(cls.inst.STATS_DIR, "discord.txt"))
        except OSError:
            pass


if __name__ == "__main__":
    unittest.main()
