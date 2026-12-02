"""Reserved places (1.23), join doctor and Health: "Someone can't join?" with the feature on, the "reserved" Health
check, the self-check (does this BeamMP let a reserved player past the limit?) and the GET fields that report them
(bypass_miss, no_limit). With the feature off both answer exactly as before.

No network: the address checks of connection_doctor and the internet checks of health_report are mocked."""
import json
import os
import unittest
from unittest import mock

import test_reserved_settings as base
from harness import D

FIX_FULL = "Wait for a free place, raise Max players under Config, or add them under Config → Reserved places."
FIX_RFULL = "Raise the number of reserved places under Config → Reserved places, or wait for a free place."


class ReservedHealth(base.ReservedBase):
    def setUp(self):
        super().setUp()
        self.events = os.path.join(self.inst.STATS_DIR, "events.log")
        # every test starts with an EMPTY events.log (other test files leave lines behind, and the counts here
        # are exact); what was there is put back afterwards
        before = None
        if os.path.exists(self.events):
            with open(self.events, "rb") as f:
                before = f.read()
            with open(self.events, "wb"):
                pass
        self.addCleanup(self.put_events_back, before)

    def put_events_back(self, before):
        if before is None:
            try:
                os.remove(self.events)
            except OSError:
                pass
        else:
            with open(self.events, "wb") as f:
                f.write(before)

    def ev(self, ago, kind, **kw):
        with open(self.events, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict({"t": D.now() - ago, "ev": kind}, **kw)) + "\n")

    def full(self, extra=0):
        return ["P%d" % i for i in range(D.APP.max_players() + extra)]

    def doctor(self, player, online):
        with mock.patch.object(D, "online_names", lambda: list(online)), \
                mock.patch.object(D, "public_ip", return_value=""), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}):
            return D.connection_doctor(player)["findings"]

    def health(self):
        with mock.patch.object(D, "internet_ok", lambda: False):
            r = D.health_report()
        return r, {c["id"]: c for c in r["checks"]}

    def meta_on(self, **kw):
        cfg = dict({"on": True, "places": 2, "admins": True, "team": True, "friends": [], "role": ""}, **kw)
        D.set_server_meta(self.inst.id, reserved=cfg)

    def with_admins(self, names):
        had = os.path.exists(self.inst.MOD_FILE)
        before = D.shared_read(self.inst.MOD_FILE)
        self.addCleanup(lambda: D.shared_write(self.inst.MOD_FILE, before) if had else os.remove(self.inst.MOD_FILE))
        D.shared_write(self.inst.MOD_FILE, before + "\nadmins=%s\n" % ",".join(names))


class Doctor(ReservedHealth):
    # 10
    def test_full_and_a_reserved_player_gets_the_info_finding(self):
        self.save(friends=["Bazsi"], places=2, admins=False)
        maxp = D.APP.max_players()
        f = self.doctor("bazsi", self.full())
        mine = [x for x in f if x["title"] == "Public places are full, but bazsi has a reserved place"]
        self.assertEqual(len(mine), 1, f)
        self.assertEqual(mine[0]["state"], "info")
        self.assertEqual(mine[0]["text"], "%d of %d players are online. 2 of 2 reserved places are free." % (maxp, maxp))
        self.assertNotIn("The server is full", [x["title"] for x in f])
        # one reserved place used
        mine = [x for x in self.doctor("Bazsi", self.full(1)) if x["title"].startswith("Public places are full")][0]
        self.assertEqual(mine["text"], "%d of %d players are online. 1 of 2 reserved places are free." % (maxp + 1, maxp))
        # every reserved place taken: they can't get in now, so it is not just "info"
        mine = [x for x in self.doctor("Bazsi", self.full(3)) if x["title"].startswith("Public places are full")][0]
        self.assertEqual(mine["state"], "warn")
        self.assertIn(". 0 of 2 reserved places are free.", mine["text"])

    def test_in_game_admins_count_only_when_ticked(self):
        self.with_admins(["Boss"])
        self.save(friends=["Bazsi"], admins=True)
        titles = [x["title"] for x in self.doctor("boss", self.full())]
        self.assertIn("Public places are full, but boss has a reserved place", titles)
        self.save(friends=["Bazsi"], admins=False)
        titles = [x["title"] for x in self.doctor("boss", self.full())]
        self.assertNotIn("Public places are full, but boss has a reserved place", titles)
        self.assertIn("The server is full", titles)

    def test_full_and_someone_else_gets_the_new_full_text(self):
        self.save(friends=["Bazsi"], places=3)
        maxp = D.APP.max_players()
        for who in ("Other", ""):
            f = [x for x in self.doctor(who, self.full()) if x["title"] == "The server is full"]
            self.assertEqual(len(f), 1)
            self.assertEqual(f[0]["state"], "fail")
            self.assertEqual(f[0]["text"], "%d of %d players are online, and 3 more places are kept for reserved players. "
                                           "Raise Max players under Config, wait for a free place, or add them under "
                                           "Config → Reserved places." % (maxp, maxp))

    def test_not_full_says_nothing_about_places(self):
        self.save(friends=["Bazsi"])
        f = self.doctor("Bazsi", self.full()[1:])
        self.assertFalse([x for x in f if "full" in x["title"].lower()], f)

    def test_refused_events_have_their_own_titles(self):
        self.save(friends=["Bazsi"])
        self.ev(30, "refused", name="Fullguy", why="full")
        self.ev(20, "refused", name="Bazsi", why="reserved_full")
        f = {x["title"]: x for x in self.doctor("fullguy", [])}
        self.assertIn("The server was full", f)
        self.assertEqual(f["The server was full"]["state"], "fail")
        self.assertTrue(f["The server was full"]["text"].endswith(". " + FIX_FULL), f["The server was full"])
        f = {x["title"]: x for x in self.doctor("Bazsi", [])}
        self.assertIn("The server and its reserved places were full", f)
        self.assertTrue(f["The server and its reserved places were full"]["text"].endswith(". " + FIX_RFULL))

    def test_off_answers_exactly_as_before(self):
        maxp = D.APP.max_players()
        old = "%d of %d players are online. Raise Max players under Config or wait for a free slot." % (maxp, maxp)
        never = self.doctor("Bazsi", self.full())
        self.assertIn({"state": "fail", "title": "The server is full", "text": old}, never)
        # turned off again (settings and file still there), and a friend listed: the same answer
        self.save(friends=["Bazsi"])
        self.save(on=False, friends=["Bazsi"])
        self.assertTrue(os.path.exists(base.rfile(self.inst)))
        self.assertEqual(self.doctor("Bazsi", self.full()), never)
        self.assertFalse([x for x in self.doctor("Bazsi", []) if "reserved" in (x["title"] + x["text"]).lower()])


class Health(ReservedHealth):
    def test_go_page(self):
        self.assertEqual(D.HEALTH_GO["reserved"], "config")

    def test_off_no_check_and_the_same_report(self):
        r1, c1 = self.health()
        self.assertNotIn("reserved", c1)
        self.save(friends=["Bazsi"])
        self.save(on=False, friends=["Bazsi"])
        self.ev(10, "reserved", name="Bazsi", n=8, max=8)
        self.ev(5, "reservedoff", why="nolimit")
        r2, c2 = self.health()
        self.assertNotIn("reserved", c2)
        for r in (r1, r2):              # free disk space and memory move on their own
            r.pop("t")
            r["checks"] = [x for x in r["checks"] if x["id"] not in ("disk", "memory")]
        self.assertEqual(r1, r2)

    # 11
    def test_nobody_on_the_list(self):
        self.meta_on(admins=False, team=False, friends=[])
        _, c = self.health()
        self.assertEqual(c["reserved"]["state"], "warn")
        self.assertEqual(c["reserved"]["title"], "Reserved places")
        self.assertEqual(c["reserved"]["detail"], "Reserved places are on, but nobody is on the reserved list.")
        self.assertEqual(c["reserved"]["fix"], "Tick the admins, add friends or pick a Discord role under Config → Reserved places.")
        self.assertEqual(c["reserved"]["go"], "config")

    def test_pass_line(self):
        self.save(friends=["Bazsi", "Dani"], places=3, admins=False)
        self.ev(600, "reserved", name="Bazsi", n=8, max=8)
        self.ev(590, "join", id=4, name="bazsi")
        _, c = self.health()
        self.assertEqual(c["reserved"]["state"], "pass")
        self.assertEqual(c["reserved"]["detail"], "3 places for 2 people. Used 1 times in the last 7 days.")

    def test_self_check_warns_after_two_misses_and_clears_on_a_confirmed_grant(self):
        self.save(friends=["Bazsi", "Dani"], admins=False)
        # one clock for the whole test: ev() and the code under test must see the same second, or the exact
        # comparisons below fail when a second passes in between
        T = D.now()
        with mock.patch.object(D, "now", return_value=T):
            self.ev(3000, "reserved", name="Bazsi", n=8, max=8)
            _, c = self.health()
            self.assertEqual(c["reserved"]["state"], "pass", "one miss alone can be a player who gave up")
            self.ev(2500, "reserved", name="Dani", n=8, max=8)
            self.ev(2400, "join", id=5, name="Someone")         # someone else's join confirms nothing
            _, c = self.health()
            self.assertEqual(c["reserved"]["state"], "warn")
            self.assertEqual(c["reserved"]["detail"], "A reserved player was let past the limit but didn't get in (%s)." % D.ago_text(T - 2500))
            self.assertEqual(c["reserved"]["fix"], "Your BeamMP-Server may be too old for reserved places. Update it on the Updates page, then try again.")
            r = self.get()[1]
            self.assertEqual(r["bypass_miss"]["name"], "Dani")
            self.assertEqual(r["bypass_miss"]["t"], T - 2500)
            self.assertEqual(r["used_7d"], 2)
            # a grant still waiting (under 20 minutes: the mod download) changes nothing yet
            self.ev(30, "reserved", name="Bazsi", n=8, max=8)
            self.assertEqual(self.health()[1]["reserved"]["state"], "warn")
            # ... and once it is confirmed by a join, the warning is gone
            self.ev(20, "join", id=6, name="BAZSI")
            self.assertEqual(self.health()[1]["reserved"]["state"], "pass")
            self.assertIsNone(self.get()[1]["bypass_miss"])

    # 8b
    def test_no_limit(self):
        self.save(friends=["Bazsi"])
        r = self.get()[1]
        self.assertIs(r["no_limit"], False)
        self.assertIsNone(r["bypass_miss"])
        self.ev(300, "reserved", name="Bazsi", n=8, max=8)
        self.ev(295, "join", id=4, name="Bazsi")
        self.ev(100, "reservedoff", why="nolimit")
        self.assertIs(self.get()[1]["no_limit"], True)
        _, c = self.health()
        self.assertEqual(c["reserved"]["state"], "warn")
        self.assertEqual(c["reserved"]["detail"], "Reserved places are on, but this BeamMP-Server doesn't tell the plugin "
                                                  "its player limit, so they do nothing.")
        self.assertEqual(c["reserved"]["fix"], "Update BeamMP-Server on the Updates page.")
        self.ev(50, "reserved", name="Bazsi", n=8, max=8)
        self.assertIs(self.get()[1]["no_limit"], False)
        self.assertEqual(self.health()[1]["reserved"]["state"], "pass")

    def test_old_no_limit_and_other_reasons_do_not_count(self):
        self.save(friends=["Bazsi"])
        self.ev(8 * 86400, "reservedoff", why="nolimit")
        self.ev(60, "reservedoff", why="something")
        self.assertIs(self.get()[1]["no_limit"], False)

    def test_reads_only(self):
        self.ev(5, "reservedoff", why="nolimit")
        self.get()
        self.health()
        self.assertFalse(os.path.exists(base.rfile(self.inst)))
        self.assertNotIn("reserved", self.inst.meta)


class SelfCheck(unittest.TestCase):
    T = 1_000_000

    def run_it(self, evs):
        return D.reserved_selfcheck(sorted(evs, key=lambda e: e["t"]), self.T)

    def g(self, ago, name="A"):
        return {"t": self.T - ago, "ev": "reserved", "name": name}

    def j(self, ago, name="A"):
        return {"t": self.T - ago, "ev": "join", "name": name}

    def test_rules(self):
        W = D.RESERVED_CONFIRM_SECS
        self.assertGreaterEqual(W, 15 * 60, "the join comes after the mod download, which can take minutes")
        self.assertIsNone(self.run_it([]))
        self.assertIsNone(self.run_it([self.g(W + 380)]), "one miss")
        self.assertEqual(self.run_it([self.g(W + 380), self.g(W + 280, "B")]), {"t": self.T - W - 280, "name": "B"})
        # a join later than the window after the grant doesn't confirm it
        self.assertIsNotNone(self.run_it([self.g(W + 380), self.g(W + 280), self.j(279)]))
        # a join within the window does (any case)
        self.assertIsNone(self.run_it([self.g(W + 380), self.g(W + 280), self.j(281, "a")]))
        # a join 5 minutes after the grant (a few GB of mods to download) confirms it
        self.assertIsNone(self.run_it([self.g(W + 380), self.g(W + 280), self.j(W + 280 - 300)]))
        # a join before the grant doesn't
        self.assertIsNotNone(self.run_it([self.j(W + 480), self.g(W + 380), self.g(W + 280)]))
        # undecided grants (inside the window, no join yet) are skipped
        self.assertIsNotNone(self.run_it([self.g(W + 380), self.g(W + 280), self.g(60)]))
        self.assertIsNone(self.run_it([self.g(W - 60), self.g(W - 100)]), "still waiting for the download")
        # a confirmed grant after two misses clears it
        self.assertIsNone(self.run_it([self.g(W + 780), self.g(W + 680), self.g(W + 380), self.j(W + 370)]))
        # two misses after a confirmed one warn again
        self.assertEqual(self.run_it([self.g(W + 780), self.j(W + 770), self.g(W + 680), self.g(W + 380)])["t"],
                         self.T - W - 380)
        # junk is ignored
        self.assertIsNone(self.run_it([{"t": self.T - 900, "ev": "reserved"}, {"t": self.T - 800, "ev": "reserved", "name": 5}]))

    def test_a_player_who_tried_again(self):
        W = D.RESERVED_CONFIRM_SECS
        # A was let past the limit, gave up twice during the download and got in the third time: the join confirms
        # the newest grant, and the newest grants decide
        evs = [self.g(W + 900), self.g(W + 840), self.g(W + 780), self.j(W + 600)]
        self.assertIsNone(self.run_it(evs))
        # ... and two newer misses of other players warn again
        self.assertEqual(self.run_it(evs + [self.g(W + 500, "B"), self.g(W + 400, "C")])["name"], "C")


if __name__ == "__main__":
    unittest.main()
