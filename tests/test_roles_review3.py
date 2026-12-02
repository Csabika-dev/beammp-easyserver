"""Discord role rewards (1.23.0), work package 3: the review's additions. A save without a reward list is refused
(never "no rewards" by accident), "off" while role rewards were never on touches nothing (no discord.txt, no command
sync, no wake), and a server without discord.txt gets one from the monitor only while role rewards are on."""
import os
import unittest

from harness import D
from test_roles_worker import BADGE
from test_roles_routes import Routes


class SaveNeedsAList(Routes):
    def test_missing_or_wrong_reward_list(self):
        for body in ({"action": "save"}, {"action": "save", "rewards": None}, {"action": "save", "rewards": "x"},
                     {"action": "save", "rewards": {"0": dict(BADGE)}}):
            self.assertEqual(self.post(body), (400, "Pick what the reward is for."), body)
        self.assertFalse(os.path.exists(D.RW_FILE))
        self.assertEqual(self.api.calls, [])


class OffWhileNeverOn(Routes):
    def test_off_touches_nothing(self):
        for take_back in (True, False):
            self.bot.rw_wake.clear()
            st, r = self.post({"action": "off", "take_back": take_back})
            self.assertEqual(st, 200, r)
            self.assertEqual(self.synced, [], "commands synced while role rewards were never on")
            self.assertFalse(self.bot.rw_wake.is_set())
            self.assertIsNone(self.dtxt())
            self.assertFalse(os.path.exists(D.RW_FILE))
        # saved but never on: the same
        self.assertEqual(self.save(BADGE)[0], 200)
        self.bot.rw_wake.clear()
        st, r = self.post({"action": "off"})
        self.assertEqual(st, 200, r)
        self.assertEqual(self.synced, [])
        self.assertFalse(self.bot.rw_wake.is_set())
        self.assertIsNone(self.dtxt())

    def test_off_after_on_rewrites_and_syncs(self):
        self.badges(("Alice", "champ_win"))
        self.save(BADGE)
        self.turn_on()
        self.synced[:] = []
        self.bot.rw_wake.clear()
        st, r = self.post({"action": "off"})
        self.assertEqual(st, 200, r)
        self.assertEqual(len(self.synced), 1)
        self.assertTrue(self.bot.rw_wake.is_set())
        self.assertIn("link=off", self.dtxt().splitlines())


class NewServerGetsDiscordTxt(Routes):
    def test_only_while_on(self):
        os.makedirs(self.inst.STATS_DIR, exist_ok=True)
        self.assertFalse(D.rw_dgate_missing(self.inst))
        self.assertIsNone(self.dtxt(), "discord.txt made while role rewards are off")
        self.save(BADGE)
        self.assertFalse(D.rw_dgate_missing(self.inst))
        self.assertIsNone(self.dtxt())
        self.turn_on()
        os.remove(self.path("discord.txt"))                # a server added after role rewards were turned on
        self.assertTrue(D.rw_dgate_missing(self.inst))
        lines = self.dtxt().splitlines()
        self.assertIn("link=on", lines)
        self.assertFalse([x for x in lines if x.startswith("name=")], lines)
        self.assertFalse(D.rw_dgate_missing(self.inst), "an existing file is written again")


if __name__ == "__main__":
    unittest.main()
