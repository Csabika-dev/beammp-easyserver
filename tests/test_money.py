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
         "walletops.tsv.tmp", "wallet.damaged.tsv", "garage.damaged.tsv", "vehicles.txt", "events.log")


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
                                   "day_play": 5, "day_games": 10, "last_seen": 1700000000})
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
        self.assertEqual(p["money"], {"balance": 120, "cars": 2, "from_play": 30, "from_games": 70, "from_owner": 520, "spent": 500})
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
        self.assertEqual(D.describe_action("/api/money", {"on": True}), "Changed money and garage settings")
        self.assertEqual(D.describe_action("/api/money/op", {"action": "give", "name": "Bob", "amount": 5}), "Money and garage: give Bob")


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
        self.assertEqual(d["players"], [{"name": "Ann", "balance": 50, "cars": 0, "last_seen": 200},
                                        {"name": "Bob", "balance": 9, "cars": 1, "last_seen": 100},
                                        {"name": "Zed", "balance": 0, "cars": 1, "last_seen": 0}])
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
                    {"action": "give", "name": "Bob", "amount": True}):
            self.assertEqual(self.owner.call("/api/money/op", bad)[0], 400, bad)
        self.assertEqual(len(self.ops()), len(want))
        with mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 5, "restarts": 0}):
            st, r, _ = self.owner.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 1})
        self.assertEqual((st, r["note"]), (200, "Done - it shows in the game within a few seconds."))
        self.write("walletops.tsv", "".join("%d\t1\tgive\tBob\t1\t\towner\n" % i for i in range(1, 501)))
        st, r, _ = self.owner.call("/api/money/op", {"action": "give", "name": "Bob", "amount": 1})
        self.assertEqual((st, r["error"]), (409, "Too many changes are waiting - start the server first"))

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
        for const in ("MONEY_EARN", "MONEY_CAPS"):
            m = re.search(r"const %s = \[(.*?)\];" % const, games, re.S)
            self.assertTrue(m, const)
            keys += re.findall(r'\["(\w+)", "', m.group(1))
        self.assertEqual(sorted(keys), sorted(D.MONEY_KEYS), "every key of money.txt has a box, and only those")
        self.assertEqual(len(keys), len(set(keys)))
        for i in ('id="mo_on"', 'id="mo_free"', 'id={"mo_" + k}', 'id={"mo_p_" + x.jbm}', 'id="mo_q"'):
            self.assertIn(i, games)
        # each box is checked against the range the server sends, and the save sends on, admins_free and every key
        self.assertIn("d.limits[k]", games)
        self.assertIn('{ on: chk("mo_on"), admins_free: chk("mo_free") }', games)
        self.assertIn('L.api("/api/money", { json: { prices } })', games)
        # saving the prices must not redraw (and so clear) settings boxes that are being typed in
        self.assertIn("const { prices: _p, ...settings } = d.cfg;", games)
        self.assertIn("cfgKey = JSON.stringify(settings)", games)

    def test_uses_every_owner_change(self):
        games = self.src("games.jsx")
        for op in D.MONEY_OPS:
            if op != "reset":
                self.assertIn('action: "%s"' % op, games, op)
        for what in D.MONEY_RESET:
            self.assertIn('reset("%s", ' % what, games, what)
        self.assertIn('op({ action: "reset", what })', games)
        self.assertIn('L.api("/api/money/op"', games)
        # the bodies use the names post_money_op reads
        for field in ("amount: num(v)", "model: v", "to: v"):
            self.assertIn(field, games)

    def test_card_placement_and_roles(self):
        import re
        games = self.src("games.jsx")
        page = games[games.index("export function Games("):]
        self.assertLess(page.index("<Badges "), page.index("<Money "))
        self.assertLess(page.index("<Money "), page.index("<Seasons "))
        money = games[games.index("function Money({ canEdit })"):games.index("function Seasons(")]
        # the player list only for those who may see players; changes only for those who may change the settings
        self.assertIn("{mod && <MoneyPlayers canEdit={canEdit}", money)
        self.assertIn("{canEdit && <div key={cfgKey}>", money)
        players = games[games.index("function MoneyPlayers("):games.index("function Money({ canEdit })")]
        self.assertEqual(len(re.findall(r"canEdit && ", players)), 4, "Manage, its row, the column and the resets")
        for cmd in ('["/money", "your credits"]', '["/shop", "cars you can unlock"]', '["/buy pickup", "unlock a car"]', '["/garage", "your cars"]'):
            self.assertIn(cmd, games)
        self.assertIn('["games", "Money and garage", "credits coins shop buy unlock cars economy"]', self.src("search-places.js"))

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
        for k in ("Money and garage", "Players earn credits and unlock cars",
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
                  "Most credits", "Nobody has credits yet", "Search by name", "Credits", "Cars", "Last seen", "Give", "Take",
                  "Give a car", "Remove a car", "Move to another name", "Delete money data", "How many credits should {} get?",
                  "How many credits should {} lose?", "Which car should {} get?", "Which car should {} lose?",
                  "Move the credits and cars of {} to which name?",
                  "Delete the credits and unlocked cars of {}? This cannot be undone.", "Reset everyone's credits",
                  "Remove everyone's unlocked cars", "Reset both", "Reset the credits of every player to zero? This cannot be undone.",
                  "Remove the unlocked cars of every player? This cannot be undone.",
                  "1 change is waiting - it applies when the server is running.",
                  "{} changes are waiting - they apply when the server is running.",
                  "The money file on this server is damaged, so credits are paused. Restore a backup or reset.",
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


if __name__ == "__main__":
    unittest.main()
