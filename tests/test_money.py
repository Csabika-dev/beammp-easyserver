"""Credits and garage on the dashboard's side (1.19): money.txt (the settings and car prices), reading the
plugin's wallet.tsv and garage.tsv, the owner's changes in walletops.tsv, the car list, the profile, and the
four routes. The plugin's side is in plugin_test.lua and test_sec_plugin.py; the hand-over between the two
is checked here with the real plugin when Lua is installed. Only the HTTP class needs Linux."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

import harness
from harness import D
import test_sec_plugin as SP

FILES = ("money.txt", "money.txt.tmp", "wallet.tsv", "wallet.tsv.tmp", "garage.tsv", "garage.tsv.tmp", "walletops.tsv",
         "walletops.tsv.tmp", "wallet.damaged.tsv", "garage.damaged.tsv", "vehicles.txt", "events.log", "cosmetics.tsv",
         "cosmetics.tsv.tmp", "cosmetics.damaged.tsv", "moderation.txt")


def wallet_text(rows, ops=0, day="2026-11-30", end=True):
    out = ["#v\t1", "#ops\t%d" % ops, "#day\t%s" % day]
    out += ["\t".join(str(x) for x in r) for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        harness.owner()                     # the dashboard (D.APP) is up
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        self.inst = D.INSTANCES["main"]
        for name in FILES:                  # put back whatever was there
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
            self.addCleanup(self._restore, path, old)
            if os.path.exists(path):
                os.remove(path)
        old = self.inst.meta.get("money_seq")
        self.addCleanup(lambda: D.set_server_meta("main", money_seq=old))
        D.set_server_meta("main", money_seq=None)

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

    def ops(self):
        return [l.split("\t") for l in self.read("walletops.tsv").splitlines()]


class Config(Base):
    def test_defaults_without_a_file(self):
        c = D.read_money_cfg()
        self.assertFalse(c["on"])
        self.assertTrue(c["admins_free"])
        self.assertEqual(c["prices"], {})
        self.assertEqual((c["minute"], c["race_finish"], c["race_win"], c["race_podium"]), (1, 10, 25, 10))
        self.assertEqual((c["cnr_play"], c["cnr_bust"], c["cnr_escape"], c["party_play"], c["party_win"]), (10, 15, 25, 5, 20))
        self.assertEqual((c["badge"], c["start"], c["cap_play"], c["cap_games"]), (20, 0, 240, 500))

    def test_round_trip(self):
        c = D.read_money_cfg()
        c.update(on=True, admins_free=False, minute=3, cap_games=0, start=50, prices={"pickup": 500, "Covet": 20})
        D.write_money_cfg(c)
        text = self.read("money.txt")
        for line in ("on=on", "minute=3", "cap_games=0", "start=50", "admins_free=off", "price=covet\t20", "price=pickup\t500"):
            self.assertIn("\n" + line + "\n", text)
        self.assertNotIn(".tmp", "".join(os.listdir(self.inst.STATS_DIR)))
        back = D.read_money_cfg()
        self.assertEqual(back["prices"], {"pickup": 500, "covet": 20})
        self.assertEqual((back["on"], back["admins_free"], back["minute"], back["start"]), (True, False, 3, 50))

    def test_hostile_file_is_read_like_the_plugin_does(self):
        # the same lines as the plugin's own test (test_sec_plugin.MONEY): the same answers
        prices = "".join("price=car%d\t%d\n" % (i, i) for i in range(1, 401))
        self.write("money.txt", "on=on\nminute=99999999999999999999\nrace_win=-1e999\nbadge=nan\nstart=inf\ncap_play=1e999\n"
                                "cap_games=-0\nparty_win=7.9\nprice=pickup\t1e999\nprice=x y\t5\nprice=%s\t5\nprice=pickup2\t0.5\n"
                                "price=%s\tnan\nprice=PICKUP\t3\n%s" % ("a" * 81, "b" * 80, prices))
        c = D.read_money_cfg()
        self.assertTrue(c["on"])
        self.assertEqual((c["minute"], c["race_win"], c["badge"], c["start"], c["cap_play"], c["cap_games"], c["party_win"]),
                         (20, 0, 20, 0, 100000, 0, 7))
        self.assertEqual(c["prices"]["pickup"], 1000000)                   # the first one counts
        for bad in ("x y", "a" * 81, "pickup2", "b" * 80):
            self.assertNotIn(bad, c["prices"])
        self.assertEqual(len(c["prices"]), 300)
        self.assertTrue(all(type(v) is int for k, v in c.items() if k in D.MONEY_KEYS))

    def test_cut_off_file_drops_the_half_line(self):
        line = "price=%s\t7\n" % ("m" * 70)
        text = "on=on\n" + "".join("price=c%05d\t5\n" % i for i in range(250)) + "minute=3\n"
        text += "#" * (D.MONEY_CFG_MAX - len(text) - 10) + "\n" + line
        self.write("money.txt", text)
        c = D.read_money_cfg()
        self.assertEqual((c["minute"], len(c["prices"])), (3, 250))
        self.assertNotIn("m" * 70, c["prices"])

    def test_write_clamps_what_it_is_given(self):
        D.write_money_cfg({"on": True, "minute": 999, "badge": "x", "prices": {"x y": 5, "ok": 0, "fine": 5000000, "good": 9}})
        c = D.read_money_cfg()
        self.assertEqual((c["minute"], c["badge"]), (1, 20))                 # bad values: the default
        self.assertEqual(c["prices"], {"good": 9})


class Files(Base):
    def test_wallet_and_garage(self):
        self.write("wallet.tsv", wallet_text([("Bob", 120, 30, 70, 20, 0, 5, 10, 1700000000), ("Ann", 5, 5, 0, 0, 0, 5, 0, 1700000001),
                                              ("bob", 999, 0, 0, 0, 0, 0, 0, 0), ("#sneaky", 5, 0, 0, 0, 0, 0, 0, 0),
                                              ("Cid", -5, "x", 1e30, 1.9), ("", 1, 1, 1, 1, 1, 1, 1, 1)], ops=7))
        rows, meta = D.read_wallets()
        self.assertEqual((meta["ops"], meta["day"], meta["missing"]), (7, "2026-11-30", False))
        self.assertEqual([r["name"] for r in rows], ["Bob", "Ann", "Cid"])
        self.assertEqual(rows[0], {"name": "Bob", "balance": 120, "from_play": 30, "from_games": 70, "from_owner": 20, "spent": 0,
                                   "day_play": 5, "day_games": 10, "last_seen": 1700000000, "daily_day": "", "streak": 0})   # 1.27: no columns 10-11
        self.assertEqual((rows[2]["balance"], rows[2]["from_play"], rows[2]["from_games"], rows[2]["from_owner"], rows[2]["spent"]),
                         (0, 0, 10 ** 9, 1, 0))
        self.write("garage.tsv", "Bob\tpickup\t1700000000\t500\tbuy\nbob\tPICKUP\t1\t1\tbuy\nBOB\tcovet\t1\t0\tgift\n"
                                 "Ann\tx y\t1\t1\tbuy\nAnn\tetk800\t1\t1\tsold\n#end\n")
        g = D.read_garage()
        self.assertEqual([(x["name"], x["model"], x["how"]) for x in g],
                         [("Bob", "pickup", "buy"), ("Bob", "covet", "gift"), ("Ann", "etk800", "gift")])

    def test_damaged_and_oversized_files(self):
        self.write("wallet.tsv", wallet_text([("Bob", 1, 0, 0, 0, 0, 0, 0, 0)], end=False))
        self.assertEqual(D.read_wallets()[0], None)
        self.write("wallet.tsv", wallet_text([("Bob", 1, 0, 0, 0, 0, 0, 0, 0)]) + "Ann\t5\n")
        self.assertIsNone(D.read_wallets()[0], "rows after #end: cut short")
        self.write("wallet.tsv", "#v\t1\n" + "x" * D.MONEY_FILE_MAX + "\n#end\n")
        self.assertIsNone(D.read_wallets()[0])
        self.write("garage.tsv", "Bob\tpickup\t1\t1\tbuy\n")
        self.assertIsNone(D.read_garage())
        self.write("garage.tsv", "#end\r\n")
        self.assertEqual(D.read_garage(), [])
        self.assertFalse(D.read_wallets()[1]["missing"])

    def test_missing_files_and_the_tmp_the_plugin_swaps_in(self):
        rows, meta = D.read_wallets()
        self.assertEqual((rows, meta["missing"]), ([], True))
        self.assertEqual(D.read_garage(), [])
        # on Windows the plugin removes wallet.tsv just before it renames wallet.tsv.tmp into its place
        self.write("wallet.tsv.tmp", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 0)], ops=3))
        rows, meta = D.read_wallets()
        self.assertEqual(([r["name"] for r in rows], meta["ops"], meta["missing"]), (["Bob"], 3, False))
        self.write("wallet.tsv.tmp", "#v\t1\nBob\t9\n")                    # still being written: no wallet yet
        t = time.time()
        self.assertTrue(D.read_wallets()[1]["missing"])
        self.assertLess(time.time() - t, 2)

    def test_the_most_wallets_and_cars(self):
        self.write("wallet.tsv", wallet_text([("P%d" % i, 1, 0, 0, 0, 0, 0, 0, 0) for i in range(5003)]))
        self.assertEqual(len(D.read_wallets()[0]), 5000)
        self.write("garage.tsv", "".join("Bob\tcar%d\t1\t1\tbuy\n" % i for i in range(205)) + "Ann\tpickup\t1\t1\tbuy\n#end\n")
        g = D.read_garage()
        self.assertEqual((sum(1 for x in g if x["name"] == "Bob"), g[-1]["name"]), (200, "Ann"))


class Ops(Base):
    def test_numbers_trimming_and_the_limit(self):
        self.assertEqual(D.queue_money_op("give", "Bob", 50, "", "owner"), 1)
        self.assertEqual(D.queue_money_op("car", "Bob", 0, "pickup", "owner"), 2)
        ops = self.ops()
        self.assertEqual([o[0] for o in ops], ["1", "2"])
        self.assertEqual([len(o) for o in ops], [7, 7])                      # always all seven columns
        self.assertEqual((ops[0][2], ops[0][3], ops[0][4], ops[0][5], ops[0][6]), ("give", "Bob", "50", "", "owner"))
        self.assertEqual((ops[1][2], ops[1][4], ops[1][5]), ("car", "", "pickup"))
        self.assertEqual(D.money_pending(), 2)
        # the plugin applied the first one: it is dropped with the next change
        self.write("wallet.tsv", wallet_text([], ops=1))
        self.assertEqual(D.money_pending(), 1)
        self.assertEqual(D.queue_money_op("forget", "Ann", 0, "", "boss"), 2)
        self.assertEqual([o[0] for o in self.ops()], ["2", "3"])
        # all applied: the file only keeps the new one, and the number goes on
        self.write("wallet.tsv", wallet_text([], ops=3))
        D.queue_money_op("reset", "", 0, "all", "owner")
        self.assertEqual([o[0] for o in self.ops()], ["4"])
        # the file emptied by hand and the wallet unreadable: still never a number the plugin passed
        os.remove(self.stats("walletops.tsv"))
        self.write("wallet.tsv", "#v\t1\n#ops\t4\n")
        D.queue_money_op("give", "Bob", 1, "", "owner")
        self.assertEqual(self.ops()[0][0], "5")
        # 500 waiting: no more
        self.write("walletops.tsv", "".join("%d\t1\tgive\tBob\t1\t\towner\n" % i for i in range(10, 510)))
        with self.assertRaises(D.MoneyRefused):
            D.queue_money_op("give", "Bob", 1, "", "owner")
        self.assertEqual(len(self.ops()), 500)
        self.write("wallet.tsv", wallet_text([], ops=20))
        self.assertEqual(D.queue_money_op("give", "Bob", 1, "", "owner"), 490)
        self.assertEqual(self.ops()[-1][0], "510")

    def test_text_cannot_make_rows_or_columns(self):
        D.queue_money_op("move", "Bob\tx", 0, "Al\nice", "own\ter\r\n")
        line = self.read("walletops.tsv")
        self.assertEqual(line.count("\n"), 1)
        self.assertEqual(line.rstrip("\n").split("\t")[2:], ["move", "Bobx", "", "Alice", "owner"])
        self.assertEqual(D.money_name("  #x"), None)
        self.assertEqual(D.money_name("é" * 31), None)                       # 62 bytes: the plugin counts bytes
        self.assertEqual(D.money_name(" Bob "), "Bob")
        self.assertEqual((D.money_model(" PickUp "), D.money_model("x y"), D.money_model("a" * 81)), ("pickup", None, None))

    def test_bad_lines_are_not_counted(self):
        self.write("walletops.tsv", "1\t1\tgive\tBob\t5\t\towner\nshort\tline\n0\t1\tgive\tBob\t5\t\towner\nx\t1\tgive\tBob\t5\t\to\n"
                                    "2\t1\tgive\tBob\t5\t\n")
        self.assertEqual(D.money_pending(), 1)
        D.queue_money_op("give", "Bob", 1, "", "owner")
        self.assertEqual([o[0] for o in self.ops()], ["1", "2"])

    def test_cut_off_file_drops_the_half_line_like_the_plugin(self):
        # the plugin reads no more than MONEY_OPS_MAX bytes and drops the last, half line: so does the count here
        line = "%d\t1\tgive\tBob\t5\t\towner\n"
        text = "".join(line % i for i in range(1, 201))
        pad = D.MONEY_OPS_MAX - len(text) - 26       # the cut falls inside the last column: seven columns, cut short
        text += "#" * pad + "\n" + "999\t1\tcar\tBob\t\tpickup\towner-with-a-long-name\n"
        self.write("walletops.tsv", text)
        self.assertGreater(len(text.encode()), D.MONEY_OPS_MAX)
        self.assertEqual([s for s, _ in D._money_ops()][-1], 200)
        self.assertEqual(D.money_pending(), 200)

    def test_an_unreadable_file_is_never_overwritten(self):
        self.write("walletops.tsv", "1\t1\tgive\tBob\t5\t\towner\n2\t1\tgive\tAnn\t5\t\towner\n")
        before = self.read("walletops.tsv")
        real = D._money_bytes
        fake = lambda path, limit: False if path.endswith("walletops.tsv") else real(path, limit)
        with mock.patch.object(D, "_money_bytes", fake):
            with self.assertRaises(OSError):
                D.queue_money_op("give", "Cid", 1, "", "owner")
        self.assertEqual(self.read("walletops.tsv"), before, "the waiting changes are kept")
        flaky = lambda path, limit: None if path.endswith("walletops.tsv") else real(path, limit)   # Windows: can't open it now
        with mock.patch.object(D, "_money_bytes", flaky), mock.patch.object(D.time, "sleep", lambda s: None):
            with self.assertRaises(OSError):
                D.queue_money_op("give", "Cid", 1, "", "owner")
        self.assertEqual(self.read("walletops.tsv"), before)
        self.assertEqual(D.queue_money_op("give", "Cid", 1, "", "owner"), 3)


class Catalog(Base):
    def test_cars_prices_and_vehicle_rules(self):
        cfg = D.read_money_cfg()
        cfg["prices"] = {"pickup": 500, "mymod": 50}
        cat = {x["jbm"]: x for x in D.money_catalog(cfg)}
        self.assertEqual(cat["pickup"], {"jbm": "pickup", "label": "pickup", "kind": "car", "price": 500, "blocked": False})
        self.assertEqual((cat["covet"]["price"], cat["mymod"]["kind"]), (0, "other"))
        self.assertFalse(any(x["blocked"] for x in cat.values()))
        # rules off: nothing blocked (as in the plugin); on: the blocked car and, with "only", all but the allowed ones
        self.write("vehicles.txt", "on=off\ncar=covet\n")
        self.assertFalse(D.money_blocked()("covet"))
        self.write("vehicles.txt", "on=on\ncar=Covet\n")
        self.assertTrue(D.money_blocked()("covet"))
        self.assertFalse(D.money_blocked()("pickup"))
        self.write("vehicles.txt", "on=on\nonly=on\nallow=pickup\n")
        cat = {x["jbm"]: x for x in D.money_catalog(cfg)}
        self.assertEqual((cat["pickup"]["blocked"], cat["covet"]["blocked"]), (False, True))


class Profile(Base):
    def test_money_on_the_profile_only(self):
        t = D.now()
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in (
            {"t": t - 60, "ev": "join", "id": 1, "name": "Bob"},
            {"t": t - 50, "ev": "buy", "name": "Bob", "jbm": "pickup", "price": 500},
            {"t": t - 40, "ev": "moneyop", "name": "Bob", "op": "give", "amount": 50, "text": "", "by": "owner"},
            {"t": t - 30, "ev": "moneyop", "name": "Ann", "op": "take", "amount": 5, "text": "", "by": "owner"})))
        self.assertIsNone(D.player_profile("Bob")["money"])
        self.write("wallet.tsv", wallet_text([("Bob", 120, 30, 70, 520, 500, 5, 10, t)]))
        self.write("garage.tsv", "Bob\tpickup\t1\t500\tbuy\nBob\tcovet\t1\t0\tgift\nCid\tpickup\t1\t0\tgift\n#end\n")
        p = D.player_profile("bob")
        self.assertEqual(p["money"], {"balance": 120, "cars": 2, "from_play": 30, "from_games": 70, "from_owner": 520, "spent": 500,
                                      "looks": {"title": "", "colour": "", "titles": 0, "colours": 0}, "streak": 0})   # 1.20: titles; 1.27: streak
        hist = {h["ev"]: h for h in p["history"]}
        self.assertEqual((hist["buy"]["jbm"], hist["buy"]["price"]), ("pickup", 500))
        self.assertEqual((hist["moneyop"]["op"], hist["moneyop"]["amount"], hist["moneyop"]["by"]), ("give", 50, "owner"))
        self.assertEqual(sum(1 for h in p["history"] if h["ev"] == "moneyop"), 1)        # Ann's is not Bob's
        self.assertEqual(D.player_profile("Cid")["money"]["cars"], 1)                    # cars, no wallet
        self.assertIsNone(D.player_profile("Nobody")["money"])
        self.write("garage.tsv", "Bob\tpickup\t1\t500\tbuy\n")                           # damaged: nothing to show
        self.assertIsNone(D.player_profile("Bob")["money"])
        # what other servers and the public see has no money in it
        card = D.player_card("Bob")
        self.assertNotIn("money", card)
        for text in (json.dumps(card), json.dumps(D.public_status())):
            for word in ("balance", "money", "from_owner", "credits", "wallet"):
                self.assertNotIn(word, text)


class Roles(unittest.TestCase):
    def test_who_may_use_the_money_routes(self):
        self.assertEqual(D.required_role("GET", "/api/money"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/money"))
        self.assertEqual((D.required_role("POST", "/api/money"), D.perm_group("POST", "/api/money")), ("admin", "config"))
        self.assertEqual((D.required_role("GET", "/api/money/players"), D.perm_group("GET", "/api/money/players")), ("moderator", "players"))
        self.assertEqual((D.required_role("POST", "/api/money/op"), D.perm_group("POST", "/api/money/op")), ("admin", "config"))
        for name in ("get_money", "post_money", "get_money_players", "post_money_op"):
            self.assertTrue(callable(getattr(D.Handler, name, None)), name)
        self.assertEqual(D.describe_action("/api/money", {"on": True}), "Changed credits and garage settings")
        self.assertEqual(D.describe_action("/api/money/op", {"action": "give", "name": "Bob", "amount": 5}), "Credits and garage: give Bob")
        self.assertEqual(D.describe_action("/api/money/op", {"action": "title", "name": "Bob", "item": "drifter"}),
                         "Credits and garage: title Bob")


class WithThePlugin(unittest.TestCase):
    """The dashboard writes money.txt and walletops.tsv, the real plugin reads them and writes wallet.tsv and
    garage.tsv, and the dashboard reads those back."""

    BODY = r'''
local E = esTestG.eco
eq(E.ready, true, "the wallet was loaded")
eq(E.paused, false)
E.cfgAt = -1e9
eq(E.on(), true, "money.txt from the dashboard")
eq(E.c.minute, 3) eq(E.c.start, 7) eq(E.c.admins_free, false) eq(E.c.price.pickup, 500) eq(E.c.price.covet, 20) eq(E.c.nprice, 2)
eq(E.seq, 1, "the cursor in wallet.tsv")
E.opsT = -1e9
second() second() second()
eq(E.seq, 7, "the owner's changes from the dashboard")
eq(E.w.bob, nil, "moved away")
eq(E.w.robert.bal, 150 + 7 - 20, "given, taken and moved")
eq(E.g.robert and E.g.robert.cars.etk800 and E.g.robert.cars.etk800.how, "gift")
eq(E.g.robert.cars.pickup, nil, "the car that was removed")
eq(E.w.ann, nil, "forgotten")
'''

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-money-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data, CLIENT_DIR=os.path.join(d, "none"))
        cfg = D.read_money_cfg(inst)
        cfg.update(on=True, minute=3, start=7, admins_free=False, prices={"pickup": 500, "Covet": 20})
        D.write_money_cfg(cfg, inst)
        with open(os.path.join(data, "wallet.tsv"), "w", newline="") as f:
            f.write(wallet_text([("Bob", 150, 0, 0, 0, 0, 0, 0, 1), ("Ann", 5, 0, 0, 0, 0, 0, 0, 1)], ops=1))
        with open(os.path.join(data, "garage.tsv"), "w", newline="") as f:
            f.write("Bob\tpickup\t1\t500\tbuy\n#end\n")
        with open(os.path.join(data, "walletops.tsv"), "w", newline="") as f:
            f.write("1\t1\tgive\tBob\t1000\t\towner\n")                     # applied before: must not count again
        for op in (("give", "Bob", 7, ""), ("take", "Bob", 20, ""), ("car", "Bob", 0, "etk800"), ("uncar", "Bob", 0, "pickup"),
                   ("move", "Bob", 0, "Robert"), ("forget", "Ann", 0, "")):
            D.queue_money_op(op[0], op[1], op[2], op[3], "owner", inst)
        self.assertEqual(D.money_pending(inst), 6)
        script = os.path.join(d, "money_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % self.BODY)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        rows, meta = D.read_wallets(inst)
        self.assertEqual(meta["ops"], 7)
        self.assertEqual([(x["name"], x["balance"], x["from_owner"]) for x in rows], [("Robert", 137, 0)])
        self.assertEqual([(x["name"], x["model"]) for x in D.read_garage(inst)], [("Robert", "etk800")])
        self.assertEqual(D.money_pending(inst), 0)
        self.assertEqual(D.queue_money_op("give", "Robert", 1, "", "owner", inst), 1)    # the applied ones are dropped
        self.assertEqual(D._money_ops(inst)[0][0], 8)


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class Http(Base):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def user(self, name, role):
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertIn(st, (200, 400), d)
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def test_defaults_and_settings(self):
        st, d, _ = self.owner.call("/api/money")
        self.assertEqual(st, 200, d)
        self.assertFalse(d["on"])
        self.assertEqual((d["top"], d["wallets"], d["pending"], d["damaged"], d["no_wallet"], d["no_free_car"]), ([], 0, 0, False, True, False))
        self.assertEqual(d["limits"]["minute"], [0, 20])
        self.assertEqual(d["cfg"]["cap_play"], 240)
        self.assertIn("pickup", [x["jbm"] for x in d["catalog"]])
        st, r, _ = self.owner.call("/api/money", {"on": True, "minute": 3, "admins_free": False, "prices": {"pickup": 500, "Covet": "20"}})
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds."))
        text = self.read("money.txt")
        for line in ("on=on", "minute=3", "admins_free=off", "price=pickup\t500", "price=covet\t20"):
            self.assertIn(line + "\n", text)
        # one price cleared with 0, another with null
        self.assertEqual(self.owner.call("/api/money", {"prices": {"covet": 0, "etk800": 9}})[0], 200)
        self.assertEqual(self.owner.call("/api/money", {"prices": {"etk800": None}})[0], 200)
        self.assertEqual(D.read_money_cfg()["prices"], {"pickup": 500})
        before = self.read("money.txt")
        for bad in ({"minute": 21}, {"minute": "x"}, {"cap_play": -1}, {"badge": True}, {"on": "yes"}, {"admins_free": 1},
                    {"prices": {"pickup": 1000001}}, {"prices": {"pickup": -1}}, {"prices": {"pickup": "a lot"}},
                    {"prices": {"x y": 5}}, {"prices": ["pickup"]}, {"prices": {"c%d" % i: 5 for i in range(300)}}):
            st, r, _ = self.owner.call("/api/money", bad)
            self.assertEqual(st, 400, bad)
        self.assertEqual(self.read("money.txt"), before)
        # a blocked car can't get a new price; the price it had stays
        self.write("vehicles.txt", "on=on\ncar=pickup\ncar=covet\n")
        st, r, _ = self.owner.call("/api/money", {"prices": {"covet": 5}})
        self.assertEqual((st, r["error"]), (400, "That car is blocked by vehicle rules, so it can't have a price"))
        self.assertEqual(self.owner.call("/api/money", {"prices": {"pickup": 500}})[0], 200)
        d = self.owner.call("/api/money")[1]
        self.assertTrue(next(x for x in d["catalog"] if x["jbm"] == "pickup")["blocked"])

    def test_no_free_car_and_damaged(self):
        no_mods = mock.patch.object(D, "server_mod_vehicles", lambda inst=None: {})    # only the base game's cars
        no_mods.start()
        self.addCleanup(no_mods.stop)
        D.write_money_cfg(dict(D.read_money_cfg(), on=True, prices={j: 5 for j in D.BASE_CARS}))
        self.assertTrue(self.owner.call("/api/money")[1]["no_free_car"])
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1), ("Ann", 50, 0, 0, 0, 0, 0, 0, 1),
                                              ("Cid", 0, 0, 0, 0, 0, 0, 0, 1)]))
        d = self.owner.call("/api/money")[1]
        self.assertEqual((d["top"], d["wallets"], d["no_wallet"]), ([{"name": "Ann", "balance": 50}, {"name": "Bob", "balance": 9}], 3, False))
        self.write("garage.tsv", "Bob\tpickup\t1\t5\tbuy\n")
        self.assertTrue(self.owner.call("/api/money")[1]["damaged"])

    def test_players_and_roles(self):
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 100), ("Ann", 50, 0, 0, 0, 0, 0, 0, 200)]))
        self.write("garage.tsv", "Bob\tpickup\t1\t5\tbuy\nZed\tcovet\t1\t0\tgift\n#end\n")
        self.write("walletops.tsv", "1\t1\tgive\tBob\t5\t\towner\n")
        mod, view = self.user("moneymod", "moderator"), self.user("moneyview", "viewer")
        st, d, _ = mod.call("/api/money/players")
        self.assertEqual(st, 200, d)
        # 1.20: what each one wears (titles and name colours), and the titles they own that left the list
        none = {"title": "", "colour": "", "old_titles": [], "owned_titles": [], "owned_colours": []}
        self.assertEqual(d["players"], [dict({"name": "Ann", "balance": 50, "cars": 0, "last_seen": 200}, **none),
                                        dict({"name": "Bob", "balance": 9, "cars": 1, "last_seen": 100}, **none),
                                        dict({"name": "Zed", "balance": 0, "cars": 1, "last_seen": 0}, **none)])
        self.assertEqual((d["total"], d["pending"]), (3, 1))
        d = mod.call("/api/money/players?q=ZE")[1]
        self.assertEqual(([p["name"] for p in d["players"]], d["total"]), (["Zed"], 1))
        self.assertEqual(view.call("/api/money/players")[0], 403)
        self.assertEqual(view.call("/api/money")[0], 200)
        before = self.read("walletops.tsv")
        for who in (mod, view):
            self.assertEqual(who.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 5})[0], 403)
            self.assertEqual(who.call("/api/money", {"on": True})[0], 403)
        self.assertEqual(self.read("walletops.tsv"), before)
        self.assertEqual(self.read("money.txt"), "")

    def test_owner_changes(self):
        # no wallet.tsv and the server stopped: the plugin would skip the change at its first start
        st, r, _ = self.owner.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 5})
        self.assertEqual(st, 409, r)
        self.assertEqual(self.read("walletops.tsv"), "")
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        want = [({"action": "give", "name": "Bob", "amount": 5}, ["give", "Bob", "5", ""]),
                ({"action": "take", "name": " Bob ", "amount": "1000000"}, ["take", "Bob", "1000000", ""]),
                ({"action": "car", "name": "Bob", "model": "PickUp"}, ["car", "Bob", "", "pickup"]),
                ({"action": "uncar", "name": "Bob", "model": "pickup"}, ["uncar", "Bob", "", "pickup"]),
                ({"action": "move", "name": "Bob", "to": "Robert"}, ["move", "Bob", "", "Robert"]),
                ({"action": "forget", "name": "Ann"}, ["forget", "Ann", "", ""]),
                ({"action": "reset", "what": "cars"}, ["reset", "", "", "cars"])]
        for i, (body, cols) in enumerate(want):
            st, r, _ = self.owner.call("/api/money/op", body)
            self.assertEqual((st, r.get("note"), r.get("pending")), (200, "Saved - it applies when the server next starts.", i + 1), body)
            line = self.ops()[-1]
            self.assertEqual(line[0], str(i + 1))
            self.assertEqual(line[2:6], cols, body)
            self.assertEqual(line[6], "owner")
        for bad in ({"action": "steal", "name": "Bob"}, {"action": "give", "name": "Bob"}, {"action": "give", "name": "Bob", "amount": 0},
                    {"action": "give", "name": "Bob", "amount": 1000001}, {"action": "give", "name": "", "amount": 5},
                    {"action": "give", "name": "#rounds", "amount": 5}, {"action": "car", "name": "Bob", "model": "x y"},
                    {"action": "move", "name": "Bob", "to": "bob"}, {"action": "move", "name": "Bob"}, {"action": "reset", "what": "everything"},
                    {"action": "give", "name": "Bob", "amount": True}, {"action": "give", "name": "guest4821", "amount": 5},
                    {"action": "car", "name": "Guest12", "model": "pickup"}, {"action": "move", "name": "Bob", "to": "guest77"}):
            self.assertEqual(self.owner.call("/api/money/op", bad)[0], 400, bad)
        self.assertEqual(len(self.ops()), len(want))
        with mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 5, "restarts": 0}):
            st, r, _ = self.owner.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 1})
        self.assertEqual((st, r["note"]), (200, "Done - it shows in the game within a few seconds."))
        self.write("walletops.tsv", "".join("%d\t1\tgive\tBob\t1\t\towner\n" % i for i in range(1, 501)))
        st, r, _ = self.owner.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 1})
        self.assertEqual((st, r["error"]), (409, "Too many changes are waiting - start the server first"))

    def test_titles_and_colours(self):
        """1.20: the title list, the colour prices and the four owner's changes go through the same routes."""
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        self.write("moderation.txt", "words=drift\n")
        st, r, _ = self.owner.call("/api/money", {"looks": True, "titles": [{"text": "Racer", "price": 500}, {"text": "Champion", "price": None}],
                                                  "colours": {"6": 300, "c": "50"}})
        self.assertEqual((st, r.get("note")), (200, "Saved - the game picks it up within 10 seconds."), r)
        text = self.read("money.txt")
        for line in ("looks=on", "title=racer\tRacer\t500", "title=champion\tChampion\t0", "colour=6\t300", "colour=c\t50"):
            self.assertIn("\n" + line + "\n", text)
        d = self.owner.call("/api/money")[1]
        self.assertEqual([t["id"] for t in d["cfg"]["titles"]], ["racer", "champion"])
        self.assertEqual((d["cfg"]["colours"], d["damaged_looks"]), ({"6": 300, "c": 50}, False))
        before = self.read("money.txt")
        for bad, err in (({"titles": [{"text": "Adm1n"}]}, "That title looks like a staff title. Pick another."),
                         ({"titles": [{"text": "Drifter"}]}, "That title has a word from your chat filter."),
                         ({"titles": [{"text": "T%d" % i} for i in range(41)]}, "At most 40 titles."),
                         ({"titles": [{"text": "A"}]}, D.LOOK_ERR_TEXT),
                         ({"titles": [{"text": "Racer"}, {"text": "racer"}]}, "Two titles have the same text."),
                         ({"titles": [{"text": "Racer", "price": -1}]}, "The price must be a number from 1 to 1000000"),
                         ({"colours": {"0": 5}}, "Pick a colour from the list."), ({"colours": {"6": "a lot"}}, None),
                         ({"colours": ["6"]}, None), ({"titles": "Racer"}, None), ({"looks": "on"}, None)):
            st, r, _ = self.owner.call("/api/money", bad)
            self.assertEqual(st, 400, bad)
            if err:
                self.assertEqual(r["error"], err, bad)
        self.assertEqual(self.read("money.txt"), before)
        # the owner's changes
        want = [({"action": "title", "name": "Bob", "item": "racer"}, ["title", "Bob", "", "racer"]),
                ({"action": "untitle", "name": "Bob", "item": "champion"}, ["untitle", "Bob", "", "champion"]),
                ({"action": "colour", "name": "Bob", "item": "6"}, ["colour", "Bob", "", "6"]),
                ({"action": "uncolour", "name": "Bob", "item": "f"}, ["uncolour", "Bob", "", "f"]),
                ({"action": "reset", "what": "looks"}, ["reset", "", "", "looks"])]
        # 1.21.1: a title or colour is only taken from a player who has it
        self.write("cosmetics.tsv", "#v\t1\no\tBob\ttitle\tchampion\t1\t0\tgift\no\tBob\tcolour\tf\t1\t0\tgift\n#end\n")
        for body, cols in want:
            st, r, _ = self.owner.call("/api/money/op", body)
            self.assertEqual(st, 200, (body, r))
            self.assertEqual(self.ops()[-1][2:6], cols, body)
        # a title no longer in the list can still be taken from a player who owns it, not given
        self.write("cosmetics.tsv", "#v\t1\no\tBob\ttitle\told-one\t1\t0\tgift\no\tBob\ttitle\tracer\t1\t0\tgift\n#end\n")
        self.assertEqual(self.owner.call("/api/money/op", {"action": "untitle", "name": "Bob", "item": "old-one"})[0], 200)
        # ...and the players list names it, so "Remove a title" can offer it (final pass)
        rows = {p["name"]: p["old_titles"] for p in self.owner.call("/api/money/players")[1]["players"]}
        self.assertEqual(rows, {"Bob": ["old-one"]})
        for bad, err in (({"action": "title", "name": "Bob", "item": "nope"}, "Which title?"),
                         ({"action": "title", "name": "Bob", "item": "old-one"}, "Which title?"),
                         ({"action": "untitle", "name": "Ann", "item": "old-one"}, "Which title?"),
                         ({"action": "untitle", "name": "Bob", "item": "champion"}, "Which title?"),
                         ({"action": "uncolour", "name": "Bob", "item": "6"}, "Which colour?"),
                         ({"action": "title", "name": "Bob"}, "Which title?"), ({"action": "title", "name": "Bob", "item": ["racer"]}, "Which title?"),
                         ({"action": "colour", "name": "Bob", "item": "0"}, "Which colour?"),
                         ({"action": "colour", "name": "Bob", "item": {"6": 1}}, "Which colour?"),
                         ({"action": "title", "name": "", "item": "racer"}, "Which player?")):
            st, r, _ = self.owner.call("/api/money/op", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertEqual(len(self.ops()), len(want) + 1)
        # moderators and viewers: the list and the prices to read, no changes, no names
        mod, view = self.user("lookmod", "moderator"), self.user("lookview", "viewer")
        before = (self.read("money.txt"), self.read("walletops.tsv"))
        for who in (mod, view):
            self.assertEqual(who.call("/api/money", {"titles": []})[0], 403)
            self.assertEqual(who.call("/api/money/op", {"action": "title", "name": "Bob", "item": "racer"})[0], 403)
            st, d, _ = who.call("/api/money")
            self.assertEqual((st, [t["text"] for t in d["cfg"]["titles"]]), (200, ["Racer", "Champion"]))
            self.assertNotIn("Bob", json.dumps(d["looks_owned"]))
        self.assertEqual((self.read("money.txt"), self.read("walletops.tsv")), before)
        self.assertEqual(view.call("/api/money/players")[0], 403)
        self.assertEqual(mod.call("/api/money/players")[1]["players"][0]["title"], "")

    def test_reset_while_a_file_is_damaged(self):
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)], end=False))
        self.write("wallet.tsv.tmp", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        self.write("garage.tsv", "Bob\tpickup\t1\t5\tbuy\n#end\n")
        self.assertEqual(self.owner.call("/api/money/op", {"action": "reset", "what": "cars"})[0], 200)
        self.assertTrue(os.path.exists(self.stats("wallet.tsv")), "a cars reset doesn't touch a damaged wallet")
        self.assertEqual(self.owner.call("/api/money/op", {"action": "reset", "what": "credits"})[0], 200)
        self.assertFalse(os.path.exists(self.stats("wallet.tsv")) or os.path.exists(self.stats("wallet.tsv.tmp")))
        self.assertIn("Bob\t9", self.read("wallet.damaged.tsv"))
        self.assertTrue(os.path.exists(self.stats("garage.tsv")), "the garage was fine")
        self.assertFalse(self.owner.call("/api/money")[1]["damaged"])


def looks_text(rows, end=True):
    out = ["#v\t1"] + ["\t".join(str(x) for x in r) for r in rows]
    return "\n".join(out + (["#end"] if end else [])) + "\n"


class Looks(Base):
    """1.20 titles and name colours on the dashboard's side (spec-120/extras.md section 5): the title rules, the new
    money.txt keys, cosmetics.tsv, the owner's changes, the profile and the routes' answers. No HTTP."""
    MOD = {"words": ["drift", "badword"], "kickwords": ["ass"]}

    def test_title_rules(self):
        P = lambda t: D.look_title_problem(t, self.MOD)
        for good in ("Racer", "Legend", "Night rider", "Modern", "Mr. T", "O.G.", "A B C", "Pop Art", "Hi!", "Rock & Roll",
                     "Class", "Grand-Prix", "Champion 2", "Don't stop", "R2", "Cruiser"):
            self.assertIsNone(P(good), good)
        for bad in ("x", "", "Seventeen chars xx", "Night  rider", "Rider ", " Rider", "-Rider", "Café", "[Admin]", "A^6b",
                    "Bo:b", "12", "Tab\there", None, 5):
            self.assertEqual(P(bad), D.LOOK_ERR_TEXT, bad)
        for staff in ("Admin", "THE MOD", "mods", "Server", "A d m i n", "Adm1n", "M0d", "Admln", "Adrnin", "Moderador", "Moderateur",
                      "Badminton", "BeamMP fan", "Easy Server", "Adm!n", "M o d", "G.M.", "S-t-a-f-f", "Mo d", "St aff", "0 P", "Dev",
                      "Gm", "the 0wner", "5taff", "H0st", "M o d Rider", "G M fan"):
            self.assertEqual(P(staff), D.LOOK_ERR_STAFF, staff)
        for word in ("Drifter", "Mo Drift", "BADWORD x", "Bad ass", "Ass"):
            self.assertEqual(P(word), D.LOOK_ERR_FILTER, word)
        self.assertIsNone(P("Classy"), "a kick word only as a whole word")
        self.assertIsNone(D.look_title_problem("Drifter", self.MOD, fixed=True), "fixed: the filter is not looked at")
        self.assertEqual(D.look_title_problem("M0d", self.MOD, fixed=True), D.LOOK_ERR_STAFF)
        # the chat filter from this server's moderation.txt when none is given (lower-cased like the plugin's)
        self.write("moderation.txt", "words= Drift ,x\nkickwords=ASS\n")
        self.assertEqual(D.look_title_problem("Drifter"), D.LOOK_ERR_FILTER)
        self.assertEqual(D.look_title_problem("Bad ass"), D.LOOK_ERR_FILTER)
        self.assertIsNone(D.look_title_problem("Racer"))
        # two titles with the same text (any case) in one save
        self.assertEqual(D.money_titles([{"text": "Racer", "price": 5}, {"text": "RACER", "price": 5}], [], self.MOD),
                         (None, "Two titles have the same text."))

    def test_staff_lists_match_plugin(self):
        import re
        with open(SP.MAIN, encoding="utf-8") as f:
            src = f.read()
        sec = src[src.index("G.looks = {"):]
        sec = sec[:sec.index("\n}\n")]
        colours = dict(re.findall(r'\["(\w)"\] = "([a-z ]+)"', sec[sec.index("COLOURS"):sec.index("ORDER")]))
        self.assertEqual(colours, D.LOOK_COLOURS)
        staff = re.findall(r"(\w+) = true", sec[sec.index("STAFF = {"):sec.index("STAFF_IN")])
        self.assertEqual(set(staff), set(D.LOOK_STAFF))
        self.assertEqual(len(staff), len(D.LOOK_STAFF))
        staff_in = re.search(r"STAFF_IN = \{([^}]*)\}", sec).group(1)
        self.assertEqual(tuple(re.findall(r'"(\w+)"', staff_in)), D.LOOK_STAFF_IN)
        self.assertIn("MAX = { titles = %d, items = %d, len = 16 }" % (D.LOOK_TITLES_MAX, D.LOOK_ITEMS_MAX), sec)
        order = re.search(r"ORDER = \{([^}]*)\}", sec).group(1)
        self.assertEqual(tuple(re.findall(r'"(\w)"', order)), D.LOOK_ORDER)

    def test_ids(self):
        self.assertEqual(D.look_id("Night rider!"), "night-rider")
        self.assertEqual(D.look_id("Drifter", {"drifter"}), "drifter-2")
        self.assertEqual(D.look_id("Drifter", {"drifter", "drifter-2"}), "drifter-3")
        self.assertEqual(D.look_id("Rock & Roll"), "rock-roll")
        self.assertEqual(D.look_id("a" * 30, {"a" * 24}), "a" * 22 + "-2")
        for text in ("x" * 16, "Ab-" * 5, "--a--"):
            for taken in ((), {D.look_id(text)}):
                self.assertTrue(D.LOOK_ID_RE.fullmatch(D.look_id(text, taken)), (text, taken))
        saved = [{"id": "drifter", "text": "Drifter", "price": 500, "problem": None},
                 {"id": "racer", "text": "Racer", "price": 0, "problem": None}]
        mod = {"words": [], "kickwords": []}
        # the text of an old one changes: its id stays; a new one gets an id from its text; an id the saved list
        # doesn't have is not taken from the request
        titles, err = D.money_titles([{"id": "drifter", "text": "Sideways", "price": "700"}, {"text": "Racer", "price": None},
                                      {"id": "made-up", "text": "Legend", "price": 5000}, {"id": "racer", "text": " Cruiser ", "price": ""}],
                                     saved, mod)
        self.assertIsNone(err)
        self.assertEqual([(t["id"], t["text"], t["price"]) for t in titles],
                         [("drifter", "Sideways", 700), ("racer-2", "Racer", 0), ("legend", "Legend", 5000), ("racer", "Cruiser", 0)])
        # removed, then the same text added back: the same id, so the players who own it have it again
        self.assertEqual(D.money_titles([{"text": "Drifter", "price": 500}], [], mod)[0][0]["id"], "drifter")
        for bad, err in (("x", "Bad request"), ([5], "Bad request"), ([{"text": 5}], D.LOOK_ERR_TEXT),
                         ([{"text": "Racer", "price": 0.5}], "The price must be a number from 1 to 1000000"),
                         ([{"text": "Racer", "price": 1000001}], "The price must be a number from 1 to 1000000"),
                         ([{"text": "Racer", "price": True}], "The price must be a number from 1 to 1000000"),
                         ([{"text": "T%d" % i} for i in range(41)], "At most 40 titles."),
                         ([{"text": "Admin"}], D.LOOK_ERR_STAFF)):
            self.assertEqual(D.money_titles(bad, saved, mod), (None, err), bad)

    def test_cfg_round_trip(self):
        # titles off and nothing in the lists: exactly the 1.19 file
        D.write_money_cfg(D.read_money_cfg())
        before = self.read("money.txt")
        self.assertNotIn("looks", before)
        self.assertNotIn("title", before)
        c = D.read_money_cfg()
        self.assertEqual((c["looks"], c["titles"], c["colours"]), (False, [], {}))
        titles = [{"id": "t%02d" % i, "text": "Title %02d" % i, "price": i * 10} for i in range(41)]
        titles.insert(3, {"id": "BAD", "text": "Fine text", "price": 1})
        titles.insert(4, {"id": "t01", "text": "Again", "price": 1})
        titles.insert(5, {"id": "ok", "text": "Admin", "price": 1})
        c.update(looks=True, titles=titles, colours={"6": 500, "0": 9, "g": 9, "c": 0, "a": "abc", "f": 1000001, "1": "300"})
        D.write_money_cfg(c)
        text = self.read("money.txt")
        self.assertTrue(text.startswith(before), "the 1.19 lines first, unchanged")
        self.assertIn("\nlooks=on\ntitle=t00\tTitle 00\t0\ntitle=t01\tTitle 01\t10\ntitle=t02\tTitle 02\t20\ntitle=t03\t", text)
        self.assertIn("\ncolour=1\t300\ncolour=6\t500\n", text)
        back = D.read_money_cfg()
        self.assertEqual([t["id"] for t in back["titles"]], ["t%02d" % i for i in range(40)], "ids, order, the 41st dropped")
        self.assertEqual(back["titles"][5], {"id": "t05", "text": "Title 05", "price": 50, "problem": None})
        self.assertEqual(back["colours"], {"1": 300, "6": 500})
        self.assertTrue(back["looks"])
        # switched off with lists: the lines stay (looks=off)
        D.write_money_cfg(dict(back, looks=False))
        self.assertIn("\nlooks=off\ntitle=t00\t", self.read("money.txt"))
        self.assertFalse(D.read_money_cfg()["looks"])

    def test_hostile_file_is_read_like_the_plugin_does(self):
        lines = ["on=on", "looks=ON", "title=drifter\tDrifter\t500", "title=drifter\tOther\t5", "title=racer\tDRIFTER\t5",
                 "title=Bad\tCapital id\t5", "title=%s\tToo long id\t5" % ("a" * 25), "title=admin\tAdm1n\t5",
                 "title=two\tTwo  spaces\t5", "title=cheap\tCheap\t-5", "title=rich\tRich\t1e999", "title=nan\tNotanumber\tnan",
                 "title=noprice\tNo price", "title=noall", "title=hidden\tBad ass\t9", "title=last\tLast one\t7.9",
                 "colour=6\t500", "colour=6\t1", "colour=0\t5", "colour=c\t0", "colour=d", "colour=e\t1e999", "colour=A\t5",
                 "colour=5\t-3", "colour=9\tabc"]
        self.write("money.txt", "\n".join(lines) + "\n")
        self.write("moderation.txt", "kickwords=ass\n")
        c = D.read_money_cfg()
        self.assertTrue(c["looks"])
        got = [(t["id"], t["text"], t["price"], bool(t["problem"])) for t in c["titles"]]
        self.assertEqual(got, [("drifter", "Drifter", 500, False), ("cheap", "Cheap", 0, False), ("rich", "Rich", 1000000, False),
                               ("nan", "Notanumber", 0, False), ("noprice", "No price", 0, False), ("hidden", "Bad ass", 9, True),
                               ("last", "Last one", 7, False)])
        self.assertEqual(c["colours"], {"6": 500, "e": 1000000})
        # 40 at most, and a title hidden by the filter counts towards them (as in the plugin)
        self.write("money.txt", "title=x\tAss x\t5\n" + "".join("title=t%d\tTitle %d\t5\n" % (i, i) for i in range(45)))
        c = D.read_money_cfg()
        self.assertEqual((len(c["titles"]), c["titles"][0]["id"], c["titles"][-1]["id"]), (40, "x", "t38"))

    def test_filter_change_keeps_title(self):
        c = D.read_money_cfg()
        c.update(on=True, looks=True, titles=[{"id": "drifter", "text": "Drifter", "price": 500}, {"id": "racer", "text": "Racer", "price": 5}])
        D.write_money_cfg(c)
        self.assertIsNone(D.read_money_cfg()["titles"][0]["problem"])
        self.write("moderation.txt", "filter=off\nwords=drift\n")         # the filter switch doesn't matter
        c = D.read_money_cfg()
        self.assertEqual(c["titles"][0]["problem"], "That title has a word from your chat filter.")
        # the next save of something else (a car price) keeps it
        c["prices"] = {"pickup": 500}
        D.write_money_cfg(c)
        self.assertIn("\ntitle=drifter\tDrifter\t500\n", self.read("money.txt"))
        # a save of the list that leaves its text as it is keeps it too; changing its text checks it again
        titles, err = D.money_titles([{"id": "drifter", "text": "Drifter", "price": 600}, {"id": "racer", "text": "Racer"}], c["titles"])
        self.assertIsNone(err)
        self.assertEqual((titles[0]["price"], titles[0]["problem"]), (600, "That title has a word from your chat filter."))
        self.assertEqual(D.money_titles([{"id": "drifter", "text": "Drifters"}], c["titles"])[1], D.LOOK_ERR_FILTER)
        self.assertEqual(D.money_titles([{"text": "Drifter"}], [])[1], D.LOOK_ERR_FILTER, "a new one with the word")
        # the word leaves the filter: shown again
        self.write("moderation.txt", "words=\n")
        self.assertIsNone(D.read_money_cfg()["titles"][0]["problem"])

    def test_read_looks(self):
        self.assertEqual(D.read_looks(), {})
        rows = [("o", "Bob", "title", "drifter", 1700000000, 500, "buy"), ("o", "bob", "title", "drifter", 1, 1, "buy"),
                ("o", "BOB", "colour", "6", 5, 0, "gift"), ("o", "Bob", "colour", "0", 5, 0, "gift"),
                ("o", "Bob", "title", "Bad", 5, 0, "gift"), ("o", "Bob", "hat", "red", 5, 0, "gift"),
                ("o", "#x", "title", "racer", 5, 0, "gift"), ("o", "", "title", "racer", 5, 0, "gift"),
                ("o", "Ann", "title", "racer", "x", "1e999", "sold"), ("o", "Ann", "colour", "c"),
                ("w", "Bob", "drifter", "c", 77), ("w", "Bob", "-", "-", 88), ("w", "Ann", "legend", "c", "nan"), ("w", "Zed", "x", "1", 1)]
        self.write("cosmetics.tsv", looks_text(rows))
        k = D.read_looks()
        self.assertEqual(sorted(k), ["ann", "bob"])
        self.assertEqual(k["bob"]["name"], "Bob")
        self.assertEqual(k["bob"]["titles"], {"drifter": {"t": 1700000000, "price": 500, "how": "buy"}})
        self.assertEqual(k["bob"]["colours"], {"6": {"t": 5, "price": 0, "how": "gift"}})
        self.assertEqual((k["bob"]["wear_title"], k["bob"]["wear_colour"], k["bob"]["ws"]), ("drifter", None, 77),
                         "an unowned colour is dropped; the second w row doesn't count")
        self.assertEqual(k["ann"]["titles"]["racer"], {"t": 0, "price": 1000000, "how": "gift"})
        self.assertEqual((k["ann"]["wear_title"], k["ann"]["wear_colour"], k["ann"]["ws"]), (None, "c", 0))
        # 60 items at most per player, 5000 players
        many = [("o", "Bob", "title", "t%d" % i, 1, 1, "buy") for i in range(58)] + [("o", "Bob", "colour", c, 1, 1, "buy") for c in "123456"]
        self.write("cosmetics.tsv", looks_text(many))
        b = D.read_looks()["bob"]
        self.assertEqual((len(b["titles"]), len(b["colours"])), (58, 2))
        self.write("cosmetics.tsv", looks_text([("o", "P%d" % i, "colour", "1", 1, 1, "buy") for i in range(5003)]))
        self.assertEqual(len(D.read_looks()), 5000)
        # damaged: no #end, or too big; the .tmp the plugin swaps in
        self.write("cosmetics.tsv", looks_text(rows, end=False))
        self.assertIsNone(D.read_looks())
        self.write("cosmetics.tsv", "#v\t1\n" + "x" * D.MONEY_FILE_MAX + "\n#end\n")
        self.assertIsNone(D.read_looks())
        os.remove(self.stats("cosmetics.tsv"))
        self.write("cosmetics.tsv.tmp", looks_text([("o", "Cid", "colour", "1", 1, 1, "buy")]))
        self.assertEqual(list(D.read_looks()), ["cid"])

    def test_look_alike_spellings_stay_apart(self):
        """(WP3 review) The plugin lower-cases A-Z only, so "Kelly" with a Kelvin sign is another player. Before
        the fix read_looks joined both under Python's "kelly": Kelly, who owns a title but wears nothing, was
        shown wearing the other player's title and colour."""
        kel = "Kelly"
        self.write("cosmetics.tsv", looks_text([("o", "Kelly", "title", "drifter", 1, 500, "buy"), ("o", kel, "title", "clown", 1, 0, "gift"),
                                                ("o", kel, "colour", "6", 1, 0, "gift"), ("w", kel, "clown", "6", 1)]))
        k = D.read_looks()
        self.assertEqual(list(k), ["kelly"])
        self.assertEqual((k["kelly"]["name"], list(k["kelly"]["titles"]), k["kelly"]["colours"]), ("Kelly", ["drifter"], {}))
        self.assertEqual((k["kelly"]["wear_title"], k["kelly"]["wear_colour"]), (None, None))
        # the plugin's order the other way round (only the look-alike is in the file first): its own record, never Kelly's
        self.write("cosmetics.tsv", looks_text([("o", kel, "colour", "6", 1, 0, "gift"), ("w", kel, "-", "6", 1),
                                                ("o", "Kelly", "title", "drifter", 1, 500, "buy"), ("w", "Kelly", "drifter", "-", 1)]))
        k = D.read_looks()
        self.assertEqual((k["kelly"]["name"], k["kelly"]["wear_colour"], k["kelly"]["titles"]), (kel, "6", {}))
        # ASCII case is still one player, as in the plugin
        self.write("cosmetics.tsv", looks_text([("o", "Kelly", "title", "drifter", 1, 500, "buy"), ("o", "KELLY", "colour", "6", 1, 0, "gift"),
                                                ("w", "kelly", "drifter", "6", 1)]))
        k = D.read_looks()
        self.assertEqual((k["kelly"]["name"], sorted(k["kelly"]["colours"]), k["kelly"]["wear_colour"]), ("Kelly", ["6"], "6"))

    def test_filter_words_lower_cased_like_the_plugin(self):
        """(WP3 review) The plugin's splitList lower-cases A-Z only: a chat-filter word with a Kelvin sign never
        matches the K of an ASCII title in the game, so the dashboard must not hide or refuse that title either."""
        mod = {"words": ["Kill", "DRIFT"], "kickwords": ["King"]}
        self.assertIsNone(D.look_title_problem("Killer", mod))
        self.assertIsNone(D.look_title_problem("King", mod))
        self.assertEqual(D.look_title_problem("Drifter", mod), D.LOOK_ERR_FILTER, "A-Z still lower-cased")

    def test_ops_queue(self):
        for op, text in (("title", "drifter"), ("untitle", "drifter"), ("colour", "6"), ("uncolour", "6")):
            D.queue_money_op(op, "Bob", 0, text, "owner")
            self.assertEqual(self.ops()[-1][2:7], [op, "Bob", "", text, "owner"])
        D.queue_money_op("reset", "", 0, "looks", "owner")
        self.assertEqual(self.ops()[-1][2:6], ["reset", "", "", "looks"])
        self.assertEqual(len(self.ops()), 5)
        self.assertTrue({"title", "untitle", "colour", "uncolour"} <= set(D.MONEY_OPS))
        self.assertEqual(D.MONEY_RESET, ("credits", "cars", "looks", "all"))

    def test_set_aside(self):
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        self.write("cosmetics.tsv", looks_text([("o", "Bob", "colour", "6", 1, 0, "gift")], end=False))
        self.assertEqual(D.money_set_aside("cars"), [])
        self.assertEqual(D.money_set_aside("credits"), [])
        self.assertEqual(D.money_set_aside("looks"), ["cosmetics.tsv"])
        self.assertIn("Bob\tcolour", self.read("cosmetics.damaged.tsv"))
        self.assertEqual(D.read_looks(), {})
        # reset all with a damaged wallet: the plugin skips the waiting changes, so a good cosmetics.tsv goes too
        self.write("cosmetics.tsv", looks_text([("o", "Bob", "colour", "6", 1, 0, "gift")]))
        self.write("wallet.tsv", wallet_text([], end=False))
        self.assertEqual(D.money_set_aside("all"), ["wallet.tsv", "cosmetics.tsv"])     # there is no garage.tsv to move
        self.assertFalse(os.path.exists(self.stats("cosmetics.tsv")))

    def test_viewer_gets_no_names(self):
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        self.write("cosmetics.tsv", looks_text([("o", "Bob", "title", "drifter", 1, 500, "buy"), ("o", "Ann", "title", "drifter", 1, 0, "gift"),
                                                ("o", "Ann", "colour", "6", 1, 0, "gift"), ("w", "Ann", "drifter", "6", 1)]))
        D.write_money_cfg(dict(D.read_money_cfg(), on=True, looks=True, titles=[{"id": "drifter", "text": "Drifter", "price": 500}]))
        sent = {}
        h = types.SimpleNamespace(send=lambda st, d: sent.update(st=st, d=d))
        D.Handler.get_money(h, {})
        d = sent["d"]
        self.assertEqual(d["looks_owned"], {"title:drifter": 2, "colour:6": 1})
        self.assertEqual((d["colours"], d["limits"]["titles"], d["limits"]["title_len"]), (D.LOOK_COLOURS, 40, [2, 16]))
        self.assertEqual((d["damaged"], d["damaged_looks"]), (False, False))
        self.assertEqual(d["cfg"]["titles"], [{"id": "drifter", "text": "Drifter", "price": 500, "problem": None}])
        blob = json.dumps(d)
        self.assertNotIn("Ann", blob, "Ann owns titles but has no credits: her name is nowhere")
        self.write("cosmetics.tsv", "o\tBob\tcolour\t6\n")
        D.Handler.get_money(h, {})
        self.assertEqual((sent["d"]["damaged"], sent["d"]["damaged_looks"], sent["d"]["looks_owned"]), (True, True, {}))
        # moderators: who wears what (players who only own looks are listed too)
        self.write("cosmetics.tsv", looks_text([("o", "Ann", "title", "drifter", 1, 0, "gift"), ("o", "Ann", "colour", "6", 1, 0, "gift"),
                                                ("w", "Ann", "drifter", "6", 1)]))
        D.Handler.get_money_players(h, {})
        self.assertEqual(sent["d"]["players"], [
            {"name": "Bob", "balance": 9, "cars": 0, "last_seen": 1, "title": "", "colour": "", "old_titles": [],
             "owned_titles": [], "owned_colours": []},
            {"name": "Ann", "balance": 0, "cars": 0, "last_seen": 0, "title": "Drifter", "colour": "6", "old_titles": [],
             "owned_titles": ["drifter"], "owned_colours": ["6"]}])
        self.assertFalse(sent["d"]["damaged"])
        # (final pass) a title that left the list is still the player's: the list names it, so it can be removed
        self.write("cosmetics.tsv", looks_text([("o", "Ann", "title", "drifter", 1, 0, "gift"), ("o", "Ann", "title", "zeta", 1, 0, "gift"),
                                                ("o", "Ann", "title", "champion", 1, 0, "gift"), ("w", "Ann", "champion", "", 1)]))
        D.Handler.get_money_players(h, {})
        ann = next(p for p in sent["d"]["players"] if p["name"] == "Ann")
        self.assertEqual((ann["old_titles"], ann["title"]), (["champion", "zeta"], ""), "in a fixed order; a worn one that left shows no text")
        self.assertEqual(next(p for p in sent["d"]["players"] if p["name"] == "Bob")["old_titles"], [])

    def test_profile_and_history(self):
        t = D.now()
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in (
            {"t": t - 60, "ev": "join", "id": 1, "name": "Ann"},
            {"t": t - 50, "ev": "buylook", "name": "Ann", "look": "title", "id": "drifter", "text": "Drifter", "price": 500},
            {"t": t - 40, "ev": "moneyop", "name": "Ann", "op": "colour", "text": "6", "by": "owner"})))
        D.write_money_cfg(dict(D.read_money_cfg(), on=True, looks=True, titles=[{"id": "drifter", "text": "Drifter", "price": 500}]))
        self.write("cosmetics.tsv", looks_text([("o", "Ann", "title", "drifter", 1, 500, "buy"), ("o", "Ann", "colour", "6", 1, 0, "gift"),
                                                ("o", "Ann", "colour", "c", 1, 0, "gift"), ("w", "Ann", "drifter", "6", 1)]))
        p = D.player_profile("ann")
        self.assertEqual(p["money"], {"balance": 0, "cars": 0, "from_play": 0, "from_games": 0, "from_owner": 0, "spent": 0,
                                      "looks": {"title": "Drifter", "colour": "6", "titles": 1, "colours": 2}, "streak": 0})
        hist = {h["ev"]: h for h in p["history"]}
        self.assertEqual({k: hist["buylook"][k] for k in ("look", "id", "text", "price")},
                         {"look": "title", "id": "drifter", "text": "Drifter", "price": 500})
        self.assertEqual((hist["moneyop"]["op"], hist["moneyop"]["text"]), ("colour", "6"))
        self.assertIn("buylook", D.PROFILE_EVENTS)
        # a player with credits but no titles has empty looks; a damaged cosmetics.tsv shows no money block
        self.write("wallet.tsv", wallet_text([("Bob", 9, 0, 0, 0, 0, 0, 0, 1)]))
        self.assertEqual(D.player_profile("bob")["money"]["looks"], {"title": "", "colour": "", "titles": 0, "colours": 0})
        self.write("cosmetics.tsv", "o\tAnn\tcolour\t6\n")
        self.assertIsNone(D.player_profile("ann")["money"])


class LooksPage(Base):
    """The title and the name colour on a player's public page (spec section 5: _profile_snapshot and
    render_player_page)."""

    def setUp(self):
        super().setUp()
        import test_profiles as TP
        for name in TP.FILES:
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)
        old = self.inst.meta.get("profiles")
        self.addCleanup(lambda: D.set_server_meta("main", profiles=old))
        D.set_server_meta("main", profiles={"on": True, "board": False, "time": False, "hidden": []})
        D._PROFILE_CACHE.clear()
        self.addCleanup(D._PROFILE_CACHE.clear)
        t = D.now()
        self.write("events.log", json.dumps({"t": t - 7200, "ev": "join", "id": 1, "name": "Alice"}) + "\n" +
                   json.dumps({"t": t - 3600, "ev": "leave", "id": 1, "name": "Alice"}) + "\n")
        self.write("profiles.tsv", "alice\tAlice\talice23456\ton\t%d\n" % (t - 100))

    def page(self):
        D._PROFILE_CACHE.clear()
        card = D.public_profiles(self.inst)["by_slug"]["alice23456"]
        return card, D.render_player_page(card, self.inst)

    def cfg(self, **kw):
        D.write_money_cfg(dict(D.read_money_cfg(), **dict({"on": True, "looks": True,
                                                            "titles": [{"id": "drifter", "text": "Drifter", "price": 500}]}, **kw)))

    def test_profile_and_public_card(self):
        self.write("cosmetics.tsv", looks_text([("o", "Alice", "title", "drifter", 1, 500, "buy"), ("o", "Alice", "colour", "6", 1, 0, "gift"),
                                                ("w", "Alice", "drifter", "6", 1)]))
        card, html_ = self.page()
        self.assertEqual(tuple(card), D.PROFILE_CARD_KEYS)
        self.assertIsNone(card["look"], "no money.txt: credits off")
        self.assertIn("<h1><bdi>Alice</bdi></h1>", html_)
        self.cfg(looks=False)
        self.assertIsNone(self.page()[0]["look"], "titles off")
        self.cfg(on=False)
        self.assertIsNone(self.page()[0]["look"], "credits off, titles on")
        self.cfg()
        card, html_ = self.page()
        self.assertEqual(card["look"], {"title": "Drifter", "colour": "6"})
        self.assertIn('<h1><span class="ttl">[Drifter]</span> <bdi class="nc-6">Alice</bdi></h1>', html_)
        self.assertIn(".nc-6{color:#b86e00}", html_)
        self.assertIn(".nc-6{color:#ffaa00}", html_[html_.index("@media (prefers-color-scheme:dark){.nc-"):])
        # the title leaves the list: the colour stays
        self.cfg(titles=[])
        card, html_ = self.page()
        self.assertEqual(card["look"], {"title": "", "colour": "6"})
        self.assertIn('<h1><bdi class="nc-6">Alice</bdi></h1>', html_)
        # hidden by the chat filter: not shown either
        self.cfg()
        self.write("moderation.txt", "words=drift\n")
        self.assertEqual(self.page()[0]["look"], {"title": "", "colour": "6"})
        self.write("moderation.txt", "")
        # any money file damaged: the plugin is paused, so nothing shows
        self.write("garage.tsv", "Alice\tpickup\t1\t1\tbuy\n")
        self.assertIsNone(self.page()[0]["look"])
        self.write("garage.tsv", "#end\n")
        self.write("wallet.tsv", "#v\t1\n")
        self.assertIsNone(self.page()[0]["look"])
        os.remove(self.stats("wallet.tsv"))
        self.assertEqual(self.page()[0]["look"], {"title": "Drifter", "colour": "6"})
        self.write("cosmetics.tsv", looks_text([("w", "Alice", "drifter", "6", 1)], end=False))
        self.assertIsNone(self.page()[0]["look"])
        # wears nothing: None; a title only
        self.write("cosmetics.tsv", looks_text([("o", "Alice", "title", "drifter", 1, 500, "buy")]))
        self.assertIsNone(self.page()[0]["look"])
        self.write("cosmetics.tsv", looks_text([("o", "Alice", "title", "drifter", 1, 500, "buy"), ("w", "Alice", "drifter", "-", 1)]))
        card, html_ = self.page()
        self.assertEqual(card["look"], {"title": "Drifter", "colour": ""})
        self.assertIn('<h1><span class="ttl">[Drifter]</span> <bdi>Alice</bdi></h1>', html_)

    def test_escaped_and_never_translated(self):
        # whatever a card holds: the title is only escaped, the colour only ever a class name from the table
        card, _ = self.page()
        for look, want, never in (({"title": "<b>x</b>&", "colour": "6\" onclick=\"x"}, "[&lt;b&gt;x&lt;/b&gt;&amp;]", ("onclick", "<b>", "nc-")),
                                  ({"title": "Night owl", "colour": "red"}, "[Night owl]", ("nc-",)),
                                  ({"title": 5, "colour": ["6"]}, "<h1><bdi>Alice", ("ttl", "nc-")),
                                  ("x", "<h1><bdi>Alice", ("ttl",))):
            c = dict(card, look=look)
            with mock.patch.object(D, "public_lang", return_value={"Night owl": "Ejjeli bagoly"}):
                html_ = D.render_player_page(c, self.inst, "hu")
            body = html_[html_.index("<h1>"):html_.index("</h1>")]
            self.assertIn(want, body)
            for n in never:
                self.assertNotIn(n, body, look)
            self.assertNotIn("Ejjeli", body)
        self.assertEqual(set(D.LOOK_CLASS.values()), {"nc-" + c for c in D.LOOK_COLOURS})

    def test_look_alike_name_lends_nothing(self):
        self.cfg()
        k = "Klice"            # a Kelvin sign, not a K: .lower() makes it "klice" - another player for the plugin
        self.write("profiles.tsv", "klice\tKlice\talice23456\ton\t%d\n" % (D.now() - 100))
        self.write("events.log", json.dumps({"t": D.now() - 7200, "ev": "join", "id": 1, "name": "Klice"}) + "\n" +
                   json.dumps({"t": D.now() - 3600, "ev": "leave", "id": 1, "name": "Klice"}) + "\n")
        self.write("cosmetics.tsv", looks_text([("o", k, "colour", "6", 1, 0, "gift"), ("w", k, "-", "6", 1)]))
        self.assertIsNone(self.page()[0]["look"])

    def test_one_read_of_cosmetics_a_snapshot(self):
        self.cfg()
        real = D.read_looks
        with mock.patch.object(D, "read_looks", side_effect=real) as m:
            D._PROFILE_CACHE.clear()
            D.public_profiles(self.inst)
            D.public_profiles(self.inst)
        self.assertEqual(m.call_count, 1)


class LooksWithThePlugin(unittest.TestCase):
    """The dashboard writes money.txt (titles, colours) and walletops.tsv (title, colour, move, uncolour), the real
    plugin applies them and writes cosmetics.tsv, and read_looks reads it back. Then the plugin's own rules and
    readers run on the same hostile texts and files as the dashboard's, and must give the same answers."""

    BODY = r'''
local E, L = esTestG.eco, esTestG.looks
E.cfgAt = -1e9
eq(L.on(), true, "money.txt from the dashboard")
eq(E.c.titles.drifter and E.c.titles.drifter.text, "Drifter")
eq(E.c.titles.legend and E.c.titles.legend.price, 0, "not for sale")
eq(E.c.colours["6"], 300)
E.opsT = -1e9
second() second() second()
eq(E.seq, 6, "the owner's changes from the dashboard")
local r = E.k.robert
eq(r and r.items["title:drifter"] and r.items["title:drifter"].how, "gift", "given, then moved")
eq(r.items["colour:6"], nil, "uncolour")
eq(r.items["colour:c"] and true, true)
eq(E.k.bob, nil, "moved away")
eq(E.k.ann.items["title:legend"] and true, true, "a title that is not for sale, given")
E.save(true)
-- the plugin's own rules on the same texts as the dashboard's (printed, compared in Python)
write("moderation.txt", "words=Drift, badword\nkickwords=ass\n")
clock = clock + 20
for _, t in ipairs(TEXTS) do _print("OK\t" .. t .. "\t" .. tostring(L.okTitle(t))) end
-- money.txt as the plugin reads it
write("money.txt", MONEY)
E.cfgAt = -1e9
E.readCfg(clock)
for _, id in ipairs(E.c.tlist) do _print("T\t" .. id .. "\t" .. E.c.titles[id].text .. "\t" .. E.c.titles[id].price) end
for _, code in ipairs(L.ORDER) do if E.c.colours[code] then _print("C\t" .. code .. "\t" .. E.c.colours[code]) end end
-- cosmetics.tsv as the plugin reads it
local k = L.parse(COSMETICS)
local names = {}
for l in pairs(k) do names[#names + 1] = l end
table.sort(names)
for _, l in ipairs(names) do
  local x = k[l]
  _print("P\t" .. l .. "\t" .. x.name .. "\t" .. tostring(x.wt) .. "\t" .. tostring(x.wc))
  local ks = {}
  for key in pairs(x.items) do ks[#ks + 1] = key end
  table.sort(ks)
  for _, key in ipairs(ks) do local i = x.items[key] _print("I\t" .. l .. "\t" .. key .. "\t" .. i.t .. "\t" .. i.price .. "\t" .. i.how) end
end
'''
    TEXTS = ("Racer", "Night rider", "Modern", "Mr. T", "O.G.", "A B C", "Pop Art", "Hi!", "Rock & Roll", "Class", "Classy",
             "Grand-Prix", "x", "Seventeen chars xx", "Night  rider", "Rider ", "-Rider", "12", "Admin", "THE MOD", "A d m i n",
             "Adm1n", "M0d", "Admln", "Adrnin", "Moderador", "Badminton", "BeamMP fan", "Easy Server", "Adm!n", "M o d", "G.M.",
             "S-t-a-f-f", "Mo d", "St aff", "0 P", "the 0wner", "5taff", "H0st", "Drifter", "Mo Drift", "BADWORD x", "Bad ass",
             "Ass", "Op art", "Dev ops", "Go m8", "Mr Gm", "Pro 1", "I-l-l", "rn", "Hornet", "Turn 7", "Don't", "a.b.c", "Ex-Mod",
             "Superhost", "Opal", "ss", "A&B", "7 7", "Sys tem", "M o d Rider", "G M fan", "A B Cs")
    MONEY = ("on=on\nlooks=on\ntitle=drifter\tDrifter\t500\ntitle=drifter\tOther\t5\ntitle=racer\tRACER\t5\ntitle=racer2\tracer\t5\n"
             "title=Bad\tCapital id\t5\ntitle=aaaaaaaaaaaaaaaaaaaaaaaaa\tToo long id\t5\ntitle=admin\tAdm1n\t5\ntitle=cheap\tCheap\t-5\n"
             "title=rich\tRich\t1e999\ntitle=nan\tNotanumber\tnan\ntitle=noprice\tNo price\ntitle=noall\ntitle=hidden\tBad ass\t9\n"
             "title=last\tLast one\t7.9\ntitle= space\tSpace id\t3\ntitle=sp\t Leading\t3\n" +
             "".join("title=t%d\tTitle %d\t%d\n" % (i, i, i) for i in range(40)) +
             "colour=6\t500\ncolour=6\t1\ncolour=0\t5\ncolour=c\t0\ncolour=d\ncolour=e\t1e999\ncolour=A\t5\ncolour=5\t-3\n"
             "colour=9\tabc\ncolour=1\t 12 \n")
    COSMETICS = looks_text([("o", "Bob", "title", "drifter", 1700000000, 500, "buy"), ("o", "Bob", "title", "drifter", 1, 1, "buy"),
                            ("o", "Bob", "colour", "6", 5, 0, "gift"), ("o", "Bob", "colour", "0", 5, 0, "gift"),
                            ("o", "Bob", "title", "Bad", 5, 0, "gift"), ("o", "Bob", "hat", "red", 5, 0, "gift"),
                            ("o", "#x", "title", "racer", 5, 0, "gift"), ("o", "", "title", "racer", 5, 0, "gift"),
                            ("o", " Cid ", "title", "racer", 5, 0, "gift"), ("o", "Ann", "title", "racer", "x", "1e999", "sold"),
                            ("o", "Ann", "colour", "c"), ("o", "Ann", "title", "aaaaaaaaaaaaaaaaaaaaaaaaa", 1, 1, "buy"),
                            ("w", "Bob", "drifter", "c", 77), ("w", "Bob", "-", "-", 88), ("w", "Ann", "legend", "c", "nan"),
                            ("w", "Zed", "x", "1", 1)] +
                           [("o", "Dee", "title", "t%d" % i, i, i, "buy") for i in range(62)])

    @unittest.skipUnless(SP.LUA, "no Lua interpreter installed")
    def test_the_plugin_reads_what_the_dashboard_writes(self):
        d = tempfile.mkdtemp(prefix="es-looks-")
        self.addCleanup(shutil.rmtree, d, True)
        data = os.path.join(d, "data")
        os.mkdir(data)
        inst = types.SimpleNamespace(id="not-a-server", meta={}, STATS_DIR=data, CLIENT_DIR=os.path.join(d, "none"))
        cfg = D.read_money_cfg(inst)
        titles, err = D.money_titles([{"text": "Drifter", "price": 500}, {"text": "Legend", "price": None}], [],
                                     {"words": [], "kickwords": []})
        self.assertIsNone(err)
        cfg.update(on=True, looks=True, titles=titles, colours={"6": 300})
        D.write_money_cfg(cfg, inst)
        with open(os.path.join(data, "wallet.tsv"), "w", newline="") as f:
            f.write(wallet_text([("Bob", 150, 0, 0, 0, 0, 0, 0, 1)], ops=0))
        with open(os.path.join(data, "garage.tsv"), "w", newline="") as f:
            f.write("#end\n")
        for op in (("title", "Bob", "drifter"), ("colour", "Bob", "6"), ("colour", "Bob", "c"), ("move", "Bob", "Robert"),
                   ("uncolour", "Robert", "6"), ("title", "Ann", "legend")):
            D.queue_money_op(op[0], op[1], 0, op[2], "owner", inst)
        lua = lambda v: "{" + ", ".join(json.dumps(x) for x in v) + "}" if isinstance(v, tuple) else "[==[" + v + "]==]"
        body = "local TEXTS, MONEY, COSMETICS = %s, %s, %s\n%s" % (lua(self.TEXTS), lua(self.MONEY), lua(self.COSMETICS), self.BODY)
        script = os.path.join(d, "looks_test.lua")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SP.PRELUDE % body)
        r = subprocess.run([SP.LUA, script, SP.MAIN, data], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SEC-OK", r.stdout)
        # what the plugin wrote, read back by the dashboard
        k = D.read_looks(inst)
        self.assertEqual(sorted(k), ["ann", "robert"])
        self.assertEqual((sorted(k["robert"]["titles"]), sorted(k["robert"]["colours"])), (["drifter"], ["c"]))
        self.assertEqual(k["robert"]["titles"]["drifter"]["how"], "gift")
        self.assertEqual(list(k["ann"]["titles"]), ["legend"])
        self.assertEqual(D.money_pending(inst), 0)
        out = [l.split("\t") for l in r.stdout.splitlines() if "\t" in l]
        # the rules: the same answer for every text
        mod = {"words": ["drift", "badword"], "kickwords": ["ass"]}
        lua_ok = {p[1]: p[2] == "true" for p in out if p[0] == "OK"}
        self.assertEqual(set(lua_ok), set(self.TEXTS))
        for t in self.TEXTS:
            self.assertEqual(D.look_title_problem(t, mod) is None, lua_ok[t], t)
        # money.txt: the titles the plugin shows are the ones without a problem here, with the same prices
        with open(os.path.join(data, "money.txt"), "w", newline="") as f:
            f.write(self.MONEY)
        with open(os.path.join(data, "moderation.txt"), "w", newline="") as f:
            f.write("words=Drift, badword\nkickwords=ass\n")
        c = D.read_money_cfg(inst)
        self.assertEqual([(p[1], p[2], int(p[3])) for p in out if p[0] == "T"],
                         [(t["id"], t["text"], t["price"]) for t in c["titles"] if not t["problem"]])
        self.assertTrue(any(t["problem"] for t in c["titles"]))
        self.assertEqual({p[1]: int(p[2]) for p in out if p[0] == "C"}, c["colours"])
        # cosmetics.tsv
        with open(os.path.join(data, "cosmetics.tsv"), "w", newline="") as f:
            f.write(self.COSMETICS)
        want = []
        for l, x in sorted(D.read_looks(inst).items()):
            want.append(["P", l, x["name"], x["wear_title"] or "nil", x["wear_colour"] or "nil"])
            for key, v in sorted([("title:" + i, v) for i, v in x["titles"].items()] + [("colour:" + i, v) for i, v in x["colours"].items()]):
                want.append(["I", l, key, str(v["t"]), str(v["price"]), v["how"]])
        self.assertEqual([p for p in out if p[0] in ("P", "I")], want)


class Page(unittest.TestCase):
    """The Games page's Money and garage card and the profile's Money block (dashboard/ui/src, built into
    webui.html): the card offers every setting money.txt has, uses every owner's change the server takes, and its
    texts can be translated. No HTTP, so this runs on Windows too."""
    UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "ui")

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def test_form_has_every_setting(self):
        import re
        games = self.src("games.jsx")
        keys = []
        for const in ("MONEY_EARN", "MONEY_CAPS", "MONEY_DAILY"):          # MONEY_DAILY: the daily reward (1.27)
            m = re.search(r"const %s = \[(.*?)\];" % const, games, re.S)
            self.assertTrue(m, const)
            keys += re.findall(r'\["(\w+)", "', m.group(1))
        self.assertEqual(sorted(keys), sorted(D.MONEY_KEYS), "every key of money.txt has a box, and only those")
        self.assertEqual(len(keys), len(set(keys)))
        for i in ('id="mo_on"', 'id="mo_free"', 'id="mo_looks"', 'id="mo_daily"', 'id={"mo_" + k}', 'id={"mo_p_" + x.jbm}', 'id="mo_q"'):
            self.assertIn(i, games)
        # each box is checked against the range the server sends, and the save sends on, admins_free and every key
        self.assertIn("d.limits[k]", games)
        self.assertIn('{ on: chk("mo_on"), admins_free: chk("mo_free"), looks: chk("mo_looks"), daily: chk("mo_daily") }', games)
        self.assertIn('L.api("/api/money", { json: { prices } })', games)
        # saving the prices must not redraw (and so clear) settings boxes that are being typed in
        # (nor saving the title list or the colour prices, which have their own Save buttons)
        self.assertIn("const { prices: _p, titles: _t, colours: _c, ...settings } = d.cfg;", games)
        self.assertIn("cfgKey = JSON.stringify(settings)", games)

    def test_uses_every_owner_change(self):
        games = self.src("games.jsx")
        for op in D.MONEY_OPS:
            if op in ("title", "untitle", "colour", "uncolour"):     # picked from a list (LookPick), sent as op({ action: act, ... })
                self.assertIn('act: "%s"' % op, games, op)
            elif op != "reset":
                self.assertIn('action: "%s"' % op, games, op)
        self.assertIn("op({ action: act, name: p.name, item })", games)
        for what in D.MONEY_RESET:
            self.assertIn('reset("%s", ' % what, games, what)
        self.assertIn('op({ action: "reset", what })', games)
        self.assertIn('L.api("/api/money/op"', games)
        # the bodies use the names post_money_op reads
        for field in ("amount: Number(v)", "model: v", "to: v"):         # (1.26: a number box, a car list, a name box)
            self.assertIn(field, games)

    def test_card_placement_and_roles(self):
        import re
        games = self.src("games.jsx")
        page = games[games.index("export function Games("):]
        self.assertLess(page.index("<Badges "), page.index("<Money "))
        self.assertLess(page.index("<Seasons "), page.index("<Money "))          # (1.26: Seasons next to Badges)
        money = games[games.index("function Money({ canEdit })"):games.index("function Seasons(")]
        # the player list only for those who may see players; changes only for those who may change the settings
        self.assertIn("{mod && <MoneyPlayers canEdit={canEdit}", money)
        self.assertIn("{canEdit && <div key={cfgKey}>", money)
        players = games[games.index("function MoneyPlayers("):games.index("function Money({ canEdit })")]
        self.assertEqual(len(re.findall(r"canEdit && ", players)), 5, "Manage, its row, the column, the two Give buttons and the resets")
        for cmd in ('["/money", "your credits"]', '["/shop", "cars you can unlock"]', '["/buy pickup", "unlock a car"]', '["/garage", "your cars"]'):
            self.assertIn(cmd, games)
        self.assertIn('["games", "Credits and garage", "money credits coins shop buy unlock cars economy"]', self.src("search-places.js"))

    def test_profile(self):
        extras = self.src("extras.jsx")
        self.assertIn("{p.money && <>", extras)
        for case in ('case "buy":', 'case "moneyop":', 'case "give":', 'case "take":', 'case "car":', 'case "uncar":',
                     'case "move":', 'case "forget":'):
            self.assertIn(case, extras)
        # the profile shows what player_profile sends
        for k in ("balance", "cars", "from_play", "from_games", "from_owner", "spent"):
            self.assertIn("p.money." + k, extras)
        self.assertTrue({"buy", "moneyop"} <= set(D.PROFILE_EVENTS))

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(self.UI), os.pardir, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ("Credits and garage", "Players earn credits and unlock cars",
                  "Players earn credits for driving and for games, and spend them to unlock the cars you put a price on. Off: nothing is earned and no car is locked. Credits are kept.",
                  "How players earn", "Credits per minute of driving", "Race finished", "Race won (extra)",
                  "2nd or 3rd place (extra, 4 or more drivers)", "Cops and robbers played", "Each bust", "Got away",
                  "Party game played", "Party game won", "Badge earned", "Starting credits for a new player", "Daily limits",
                  "Most credits from driving per day", "Most credits from games per day",
                  "0 means no limit. A limit is safer - players with a modified game can fake driving.",
                  "Drift scores, speed traps and solo laps never pay credits, because they are easy to fake or repeat.",
                  "Guests never earn credits and can only drive free cars.", "Car prices",
                  "Leave the price empty to keep a car free for everyone.",
                  "Every car has a price. Leave at least one free, or new players can't drive.", "Blocked by vehicle rules",
                  "Admins can drive every car", "A locked car is a game rule, not a security wall - a modified game may get around it.",
                  "Most credits", "Nobody has credits yet.", "Search by name", "Credits", "Cars", "Last seen", "Give credits", "Take credits",
                  "Give a car", "Remove a car", "Move to another name", "Delete money data", "How many credits should {} get?",
                  "How many credits should {} lose?", "Which car should {} get?", "Which car should {} lose?",
                  "Move the credits and cars of {} to which name?",
                  "Delete the credits and unlocked cars of {}?", "This can't be undone.", "Reset everyone's credits",
                  "Remove everyone's unlocked cars", "Reset everything", "Reset the credits of every player to zero?",
                  "Remove the unlocked cars of every player?", "Reset for all players",
                  "1 change is waiting - it applies when the server is running.",
                  "{} changes are waiting - they apply when the server is running.",
                  "The money file on this server is damaged, so credits are paused. Restore a backup, or start again from zero.",
                  "Money", "{} credits", "1 car unlocked", "{} cars unlocked", "Bought {} for {} credits", "{} gave {} credits",
                  "{} took {} credits", "{} unlocked {}", "{} removed {}", "your credits", "cars you can unlock", "unlock a car",
                  "your cars"):
            self.assertIn(k, i18n.keys, k)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Players earn credits and unlock cars", "/api/money/players?q=", "Delete money data", "mo_p_",
                     "Bought ${", "cars unlocked"):
            self.assertIn(text, page, "run: cd dashboard/ui && npm run build")


class LooksUi(unittest.TestCase):
    """Titles and name colours on the Money and garage card, in the profile and in the search (1.20, WP4): the card
    sends what post_money and post_money_op read, shows viewers counts only, and its texts can be translated.
    No HTTP, so this runs on Windows too."""
    UI = Page.UI

    def src(self, name):
        with open(os.path.join(self.UI, "src", name), encoding="utf-8") as f:
            return f.read()

    def part(self, text, start, end):
        return text[text.index(start):text.index(end, text.index(start))]

    def test_colours_match_the_dashboard(self):
        import re
        extras, games = self.src("extras.jsx"), self.src("games.jsx")
        m = re.search(r"export const LOOK_NAMES = \{(.*?)\};", extras, re.S)
        self.assertTrue(m)
        names = dict(re.findall(r'(\w): "([A-Za-z ]+)"', m.group(1)))
        # the same names, with a capital letter (tools/i18n.py skips a lower-case single word as code)
        self.assertEqual({c: n.lower() for c, n in names.items()}, D.LOOK_COLOURS, "the UI's colour names are the dashboard's and the plugin's")
        self.assertTrue(all(n[0].isupper() for n in names.values()))
        m = re.search(r"const LOOK_ORDER = \[(.*?)\];", games)
        self.assertEqual(tuple(re.findall(r'"(\w)"', m.group(1))), D.LOOK_ORDER)
        # the swatches use the server-list colours of the config page (one table)
        self.assertIn("export const BMP_COLORS = {", self.src("config.jsx"))
        self.assertIn('import { BMP_COLORS } from "./config.jsx";', games)

    def test_saves_send_what_the_server_reads(self):
        import re
        games = self.src("games.jsx")
        looks = self.part(games, "function MoneyLooks(", "function LookPick(")
        # the whole title list (id kept for saved titles, so the server keeps owners), and only the changed colours
        self.assertIn("saveMoneyPart({ titles }, setBusy, again)", looks)
        self.assertIn("{ id: r.id, text: r.text.trim(), price } : { text: r.text.trim(), price }", looks)
        self.assertIn("saveMoneyPart({ colours }, setBusy, again)", looks)
        self.assertIn('L.api("/api/money", { json: body })', looks)  # saveMoneyPart
        # an empty price or 0 = not for sale (null), as post_money reads it
        self.assertIn("if (!t || /^0+$/.test(t)) return null;", games)
        # the switch goes with the main Save (the looks key of post_money)
        self.assertIn('looks: chk("mo_looks")', games)
        # the examples pass the title rules and are not badge names (a title equal to a game string would be
        # translated in private replies, X18)
        ex = re.search(r"const LOOK_EXAMPLES = \[(.*)\];", games).group(1)
        texts = re.findall(r'\["([^"]+)", (\d+)\]', ex)
        self.assertEqual([t for t, _ in texts], ["Drifter", "Racer", "Cruiser", "Night rider", "Legend"])
        for t, _ in texts:
            self.assertIsNone(D.look_title_problem(t, {"words": [], "kickwords": []}), t)
            self.assertNotIn(t, D.PUBLIC_KEYS)
        # the pickers send the ids and codes post_money_op takes (item), never typed text
        pick = self.part(games, "function LookPick(", "function MoneyPlayers(")
        self.assertIn("titles.map(t => [t.id, `[${t.text}]`])", pick)
        self.assertIn("LOOK_ORDER.map(c => [c, LOOK_NAMES[c]])", pick)
        self.assertIn("op({ action: act, name: p.name, item })", pick)
        self.assertNotIn("prompt(", pick)

    def test_nothing_is_for_sale_while_the_switch_is_off(self):
        """(final pass) With a saved list and "Sell titles and name colours" off, the card said "3 titles for sale"
        and showed the prices with no word that the game sells nothing."""
        games = self.src("games.jsx")
        money = self.part(games, "function Money({ canEdit })", "/* ======")
        looks = self.part(games, "function MoneyLooks(", "function LookPick(")
        self.assertIn("const selling = d.on && d.cfg.looks;", money)
        self.assertIn('{selling ? <span className="muted">{" · "}{titlesForSale(tSale)}{" · "}{coloursForSale(cSale)}</span>', money)
        self.assertIn(': <span className="muted">{" · "}{"Off"}</span>}</summary>', money)
        # the note for the admin's editor and for the read-only list; with credits off the older note says it
        self.assertEqual(looks.count("{d.on && !d.cfg.looks && <p "), 2)
        self.assertEqual(looks.count("{LOOKS_OFF}</p>"), 2)
        self.assertLess(looks.index("{d.on && !d.cfg.looks && <p "), looks.index("{shown.map("), "the read-only list has it too")
        self.assertIn('const LOOKS_OFF = "Titles and name colours are switched off, so nobody sees or buys them.";', games)
        # GET /api/money gives every account the switch (cfg is sent whole)
        self.assertIn("looks", D.read_money_cfg())

    def test_a_title_that_left_the_list_can_be_removed(self):
        """(final pass) post_money_op takes it; the picker only had the saved list."""
        games = self.src("games.jsx")
        pick = self.part(games, "function LookPick(", "function MoneyPlayers(")
        self.assertIn('if (act === "untitle") for (const id of p.old_titles || []) if (!items.some(x => x[0] === id)) items.push([id, `[${id}]`]);', pick)
        self.assertLess(pick.index("p.old_titles"), pick.index("useState(items.length"), "added before the first item is chosen")
        with open(os.path.join(os.path.dirname(self.UI), "dashboard.py"), encoding="utf-8") as f:
            src = f.read()
        fn = src[src.index("    def get_money_players(self, q):"):src.index("    def post_money_op(self, q):")]
        self.assertIn('x["old_titles"] = sorted(set(((looks or {}).get(k) or {}).get("titles") or {}) - listed)', fn)

    def test_who_sees_what(self):
        games = self.src("games.jsx")
        money = self.part(games, "function Money({ canEdit })", "/* ======")
        looks = self.part(games, "function MoneyLooks(", "function LookPick(")
        # GET /api/money is viewer-level: the card reads counts from it, never names
        self.assertIn("(d.looks_owned || {})[k]", looks)
        self.assertNotIn("d.players", looks)
        # editing only for admins (the rest get the read-only list)
        self.assertIn("if (!canEdit) {", looks)
        self.assertIn("<MoneyLooks d={d} canEdit={canEdit} again={again} />", money)
        self.assertIn("const showLooks = canEdit || titles.some(t => !t.problem) || cSale > 0;", money)
        # who wears what comes from /api/money/players, moderators and above only
        self.assertIn("{mod && <MoneyPlayers canEdit={canEdit} changed={again} looks=", money)
        players = self.part(games, "function MoneyPlayers(", "function Money({ canEdit })")
        self.assertIn("p.title &&", players)
        self.assertIn("p.colour &&", players)
        # the damaged titles file names its fix
        self.assertIn("{mod && d.damaged_looks && <Warn>", money)
        # placement: after the car prices, before the boards and the players
        self.assertLess(money.index("<MoneyPrices "), money.index("<MoneyLooks "))
        self.assertLess(money.index("<MoneyLooks "), money.index("<MoneyPlayers "))

    def test_review_details(self):
        """WP4 review: the parts the first tests only found by name. Title texts are the owner's words and are never
        translated (a title "Champion" would become the badge's translation); viewers never see a hidden title; removing
        an owned title asks; the summary counts only titles that can be bought; the two editors keep each other's
        unsaved typing (one key each, not one for both)."""
        import re
        games, extras = self.src("games.jsx"), self.src("extras.jsx")
        looks = self.part(games, "function MoneyLooks(", "function LookPick(")
        pick = self.part(games, "function LookPick(", "function MoneyPlayers(")
        players = self.part(games, "function MoneyPlayers(", "function Money({ canEdit })")
        money = self.part(games, "function Money({ canEdit })", "/* ======")
        # every place a title's text is drawn as text is data-notr (the input's value is never translated anyway)
        self.assertIn('<span className="muted" data-notr>{`[${p.title}] `}</span>', players)
        self.assertIn("<td><span data-notr>{`[${t.text}]`}</span>", looks)
        self.assertIn('data-notr={isTitle ? "" : undefined}', pick)
        self.assertIn('onChange={e => set(r.k, "text", e.target.value)} data-notr />', looks)
        # read-only: only titles the game shows
        self.assertIn("const shown = saved.filter(t => !t.problem)", looks)
        # the hidden note only for a saved title whose text is unchanged
        self.assertIn("r.problem && r.id && r.text.trim() === (saved.find(t => t.id === r.id) || {}).text", looks)
        self.assertIn("if (n > 0 && !(await ask({ title: `Remove [${r.text}]?`, text: removeOwnedText(n), ok: \"Remove\" }))) return;", looks)
        self.assertIn("const tSale = titles.filter(t => t.price > 0 && !t.problem).length", money)
        self.assertIn("{titlesForSale(tSale)}", money)
        # the four changes and the reset only once titles are in use
        self.assertIn("const lk = looks.on || looks.titles.length > 0 || looks.used || looks.damaged;", players)
        self.assertIn('{lk && <button className="btn sm danger" onClick={() => reset("looks", ', players)
        # separate editors with separate keys
        self.assertIn("<LookTitles key={JSON.stringify(saved)} ", looks)
        self.assertIn("<LookColours key={JSON.stringify(d.cfg.colours)} ", looks)
        self.assertNotIn("<MoneyLooks key=", money)
        # the profile draws what the player wears; the history names colours, not codes
        self.assertIn("{p.money.looks && (p.money.looks.title || p.money.looks.colour) && <WornLooks lk={p.money.looks} />}", extras)
        hist = self.part(extras, "const evText = h =>", "const evKind")
        self.assertEqual(len(re.findall(r"the name colour \$\{lookName\(h\.(?:text|id)\)\}", hist)), 3, "colour names in the history")

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_price_and_plural_logic(self):
        """lookPrice (games.jsx) and ownsLooks/lookName (extras.jsx) run in node: what a price box means and the
        singular/plural sentences."""
        import re
        games, extras = self.src("games.jsx"), self.src("extras.jsx")
        fn = re.search(r"const lookPrice = \(t, max\) => \{.*?\n\};", games, re.S).group(0)
        owns = re.search(r"const ownsLooks = .*?;\n", extras, re.S).group(0)
        names = re.search(r"export const LOOK_NAMES = .*?;\n", extras, re.S).group(0).replace("export ", "")
        lname = re.search(r"export const lookName = .*?;\n", extras).group(0).replace("export ", "")
        cases = ["", "  ", "0", "000", " 5 ", "1", "1000000", "1000001", "1e3", "-1", "1.5", "abc", "12345678"]
        js = fn + owns + names + lname + "console.log(JSON.stringify({p: %s.map(t => { const v = lookPrice(t, 1000000); " \
            "return v === undefined ? 'bad' : v; }), o: [[1,1],[1,3],[2,1],[2,3]].map(([n,m]) => ownsLooks(n,m)), " \
            "z: [[0,1],[0,2],[1,0],[3,0]].map(([n,m]) => ownsLooks(n,m)), " \
            "n: [lookName('6'), lookName('0'), lookName('')]}))" % json.dumps(cases)
        r = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["p"], [None, None, None, None, 5, 1, 1000000, "bad", "bad", "bad", "bad", "bad", "bad"])
        self.assertEqual(out["o"], ["Owns 1 title and 1 name colour", "Owns 1 title and 3 name colours",
                                    "Owns 2 titles and 1 name colour", "Owns 2 titles and 3 name colours"])
        # (final pass) only titles or only colours: never "Owns 0 titles and 2 name colours"
        self.assertEqual(out["z"], ["Owns 1 name colour", "Owns 2 name colours", "Owns 1 title", "Owns 3 titles"])
        self.assertEqual(out["n"], ["Orange", "0", "?"])

    def test_profile_and_history(self):
        extras = self.src("extras.jsx")
        for k in ("p.money.looks.title", "p.money.looks.colour", "p.money.looks.titles", "p.money.looks.colours"):
            self.assertIn(k, extras)
        hist = self.part(extras, "const evText = h =>", "const evKind")
        self.assertIn('case "buylook":', hist)
        for op in ("title", "untitle", "colour", "uncolour"):
            self.assertIn('case "%s":' % op, hist)
        self.assertTrue({"buylook", "moneyop"} <= set(D.PROFILE_EVENTS))

    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(self.UI), os.pardir, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ("Titles and name colours", "Sell titles and name colours",
                  "Players buy a title shown before their name in the chat, and a colour for their name. Only while credits are on. Guests never get them.",
                  "1 title for sale", "{} titles for sale", "1 colour for sale", "{} colours for sale", "Title", "Not for sale",
                  "Leave the price empty to make a title only admins can give.", "Add a title", "Add some examples",
                  "Save titles", "Save colours", "1 player owns it", "{} players own it", "Name colours",
                  "1 player owns this title. They keep it, but it won't show until you add it back.",
                  "{} players own this title. They keep it, but it won't show until you add it back.",
                  "Credits are off, so nobody sees titles or colours.",
                  "The game chat must show colour codes for name colours to work. Try one on yourself first.",
                  "Titles are 2 to 16 characters: letters, digits, spaces and - ' ! & . Staff words like admin or moderator, and words from your chat filter, aren't allowed.",
                  "Hidden: this title has a word from your chat filter.",
                  "The titles file is damaged, so credits are paused. Remove everyone's titles and colours to start it again.",
                  "Give a title", "Remove a title", "Give a colour", "Remove a colour", "Which title?", "Which colour?",
                  "Remove everyone's titles and colours", "Remove the titles and name colours of every player?",
                  "Reset everything", "Reset the credits, unlocked cars, titles and name colours of every player?",
                  "Title: {}", "Name colour: {}", "Owns 1 title and 1 name colour", "Owns 1 title and {} name colours",
                  "Owns {} titles and 1 name colour", "Owns {} titles and {} name colours",
                  "Owns 1 title", "Owns {} titles", "Owns 1 name colour", "Owns {} name colours",
                  "Titles and name colours are switched off, so nobody sees or buys them.",
                  "Bought the title {} for {} credits", "Bought the name colour {} for {} credits", "{} gave the title {}",
                  "{} removed the title {}", "{} gave the name colour {}", "{} removed the name colour {}",
                  "titles and name colours you can buy", "buy a title", "wear a title", "use a name colour") + tuple(n.capitalize() for n in D.LOOK_COLOURS.values()):
            self.assertIn(k, i18n.keys, k)
        self.assertIn('["games", "Titles and name colours", "title tag name colour color chat cosmetic"]', self.src("search-places.js"))
        games = self.src("games.jsx")
        for cmd in ('["/shop titles", ', '["/buy title Drifter", ', '["/title Drifter", ', '["/colour orange", '):
            self.assertIn(cmd, games)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(self.UI), "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Sell titles and name colours", "mo_looks", "Add some examples", "Remove everyone's titles and colours",
                     "Bought the name colour ", "Dark grey"):
            self.assertIn(text, page, "run: cd dashboard/ui && npm run build")


if __name__ == "__main__":
    unittest.main()
