"""The live map on the public status page: opt-in, and only dots unless player names are public too."""
import json
import os
import unittest
import urllib.request

import harness
from harness import D


class PublicMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = harness.owner()
        cls.base = harness.start()
        cls.inst = D.INSTANCES["main"]
        cls.real_status = D.ServerManager.status
        D.ServerManager.status = lambda self: {"state": "running", "pid": 1, "uptime": 60, "restarts": 0}

    @classmethod
    def tearDownClass(cls):
        D.ServerManager.status = cls.real_status
        D.APP.settings.update({"statuspage_on": False, "statuspage_map": False, "statuspage_players": False})

    def cars(self, t=None):
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        with open(os.path.join(self.inst.STATS_DIR, "online.json"), "w") as f:
            json.dump({"t": D.now(), "players": ["NightDrifter"]}, f)
        with open(os.path.join(self.inst.STATS_DIR, "livemap.json"), "w") as f:
            json.dump({"t": D.now() if t is None else t, "cars": [{"n": "NightDrifter", "x": 120.5, "y": -40, "v": 88, "car": "sunburst"}]}, f)

    def page(self, players):
        st, r, _ = self.c.call("/api/statuspage", {"on": True, "map": True, "players": players})
        self.assertEqual(st, 200, r)
        D._STATUS_CACHE["t"] = 0
        with urllib.request.urlopen(self.base + "/status", timeout=10) as h:
            html = h.read().decode()
        D._STATUS_CACHE["t"] = 0
        with urllib.request.urlopen(self.base + "/status.json", timeout=10) as h:
            data = json.loads(h.read())
        return html, data["servers"][0]["livemap"]

    def test_dots_only_without_names(self):
        self.cars()
        html, m = self.page(players=False)
        self.assertIn("<svg", html)
        self.assertNotIn("NightDrifter", html)
        self.assertEqual(m["cars"], [{"x": 120, "y": -40, "role": ""}])

    def test_names_when_public(self):
        self.cars()
        html, m = self.page(players=True)
        self.assertIn(">NightDrifter</text>", html)
        self.assertEqual(m["cars"][0]["n"], "NightDrifter")

    def test_old_positions_are_not_shown(self):
        self.cars(t=D.now() - 600)
        html, m = self.page(players=False)
        self.assertIsNone(m)
        self.assertNotIn("<svg", html)

    def test_keeps_the_plugin_writing_while_someone_plays(self):
        self.cars()
        D.APP.settings.update({"statuspage_on": True, "statuspage_map": True})
        p = os.path.join(self.inst.STATS_DIR, "livemap.txt")
        if os.path.exists(p):
            os.remove(p)
        D.use_server("main")
        D.APP._pubmap_tick(self.inst)
        with open(p) as f:
            self.assertGreater(int(f.read().split("=")[1]), D.now())


if __name__ == "__main__":
    unittest.main()
