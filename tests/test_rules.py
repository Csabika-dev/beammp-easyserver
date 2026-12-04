"""Vehicle rules (blocked props, heavy mod cars, spawn limits), mod auto-detection and missing-mod warnings."""
import json
import os
import unittest
import zipfile

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"

NODE = '["n%d", 0.1, 0.2, 0.3],\n'
BEAM = '["n%d", "n%d"],\n'


def make_mod(name, files):
    path = os.path.join(harness.SRV, "Resources", "Client", name)
    with zipfile.ZipFile(path, "w") as z:
        for fn, text in files.items():
            z.writestr(fn, text)
    return path


def jbeam(nodes, beams):
    return ('{"part": {"slotType": "main", // comment\n "nodes": [["id", "posX", "posY", "posZ"],\n'
            + "".join(NODE % i for i in range(nodes)) + '],\n "beams": [["id1:", "id2:"],\n'
            + "".join(BEAM % (i, i + 1) for i in range(beams)) + ']}}')


@unittest.skipUnless(not D.IS_WIN, "live tests run on Linux")
class VehicleRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        cls.mods = [
            make_mod("monster.zip", {"vehicles/monster/info.json": '{"Name": "Monster", "Brand": "Big", "Type": "Car",}',
                                     "vehicles/monster/monster.jbeam": jbeam(D.HEAVY_NODES + 10, 50)}),
            make_mod("rampprop.zip", {"vehicles/megaramp/info.json": '{"Name": "Mega ramp", "Type": "Prop"}',
                                      "vehicles/megaramp/ramp.jbeam": jbeam(20, 30)}),
            make_mod("smallcar.zip", {"vehicles/tiny/info_tiny.json": '{"Name": "Tiny", "Type": "Car"}',
                                      "vehicles/tiny/tiny.jbeam": jbeam(300, 900)}),
            make_mod("monster_parts.zip", {"vehicles/someonescar/extra_parts.jbeam": jbeam(5, 5),
                                           "vehicles/etk800/etk_extra.jbeam": jbeam(5, 5)}),
        ]

    @classmethod
    def tearDownClass(cls):
        for p in cls.mods:
            os.remove(p)
        try:
            os.remove(os.path.join(D.I().STATS_DIR, "vehicles.txt"))
        except OSError:
            pass

    def vehfile(self):
        with open(os.path.join(D.I().STATS_DIR, "vehicles.txt"), encoding="utf-8") as f:
            return f.read()

    def test_mod_detection(self):
        vs = {v["jbm"]: v for v in D.server_mod_vehicles().values()}
        self.assertTrue(vs["monster"]["heavy"])
        self.assertEqual(vs["monster"]["kind"], "car")
        self.assertEqual(vs["monster"]["name"], "Big Monster")
        self.assertEqual(vs["megaramp"]["kind"], "prop")
        self.assertFalse(vs["tiny"]["heavy"])
        self.assertEqual(vs["tiny"]["nodes"], 300)
        self.assertEqual(vs["tiny"]["beams"], 900)
        self.assertNotIn("someonescar", vs)                 # only parts, no vehicle

    def test_missing_mod_warning(self):
        mods = {m["name"]: m for m in D.list_mods()}
        self.assertEqual(mods["monster_parts.zip"]["needs"], ["someonescar"])   # etk800 is in the game
        self.assertEqual(mods["monster.zip"]["needs"], [])

    def test_rules_file_and_api(self):
        st, d, _ = self.owner.call("/api/vehicles", {"on": True, "props": True, "heavymods": True, "trailers": False, "heavyprops": False, "cooldown": 7, "spam": 5,
                                                     "cars": "bolide, sbr"})
        self.assertEqual(st, 200, d)
        txt = self.vehfile()
        for line in ("on=on", "cooldown=7", "spam=5", "car=bolide", "block=cones\tprops are turned off",
                     "block=megaramp\tprops are turned off", "block=monster\tthis car is too heavy for the server",
                     "block=bolide\tthe server owner blocked it"):
            self.assertIn(line, txt)
        self.assertNotIn("block=tiny", txt)
        self.assertNotIn("block=flatbed", txt)            # trailers not chosen
        st, d, _ = self.owner.call("/api/vehicles")
        self.assertEqual(st, 200)
        self.assertTrue(d["rules"]["on"])
        self.assertIn("megaramp", [b["jbm"] for b in d["blocked"]])
        self.assertEqual(self.owner.call("/api/vehicles", {"cars": ["bad name!"]})[0], 400)
        self.assertEqual(self.owner.call("/api/vehicles", {"only": True, "allow": []})[0], 400)

    def test_presets_and_quick_block(self):
        st, d, _ = self.owner.call("/api/vehicles/preset", {"preset": "racing"})
        self.assertEqual(st, 200, d)
        self.assertEqual(self.owner.call("/api/vehicles")[1]["preset"], "racing")
        self.assertIn("block=flatbed\ttrailers are turned off", self.vehfile())
        self.owner.call("/api/vehicles/block", {"jbm": "covet"})
        self.assertIn("car=covet", self.vehfile())
        self.owner.call("/api/vehicles/block", {"jbm": "covet", "block": False})
        self.assertNotIn("car=covet", self.vehfile())
        self.assertEqual(self.owner.call("/api/vehicles/preset", {"preset": "nope"})[0], 400)

    def test_new_mod_is_covered_without_saving_again(self):
        self.owner.call("/api/vehicles", {"on": True, "props": True})
        p = make_mod("laterprop.zip", {"vehicles/laterprop/info.json": '{"Type": "Prop"}'})
        try:
            D.refresh_mod_desc()                            # what every mod upload / install / delete calls
            self.assertIn("block=laterprop", self.vehfile())
        finally:
            os.remove(p)

    def test_activity_from_the_plugin_log(self):
        path = os.path.join(D.I().STATS_DIR, "events.log")
        t = D.now()
        with open(path, "a") as f:
            for e in ({"ev": "spawn", "name": "Alice", "jbm": "etk800"}, {"ev": "spawn", "name": "Bob", "jbm": "etk800"},
                      {"ev": "spawn", "name": "Bob", "jbm": "large_crusher"},
                      {"ev": "vehblock", "name": "Bob", "jbm": "cones", "why": "props are turned off"},
                      {"ev": "vehspam", "name": "Eve", "count": 6}):
                f.write(json.dumps(dict(e, t=t)) + "\n")
        d = self.owner.call("/api/vehicles")[1]["activity"]
        seen = {s["jbm"]: s for s in d["seen"]}
        self.assertEqual(seen["etk800"]["count"], 2)
        self.assertEqual(seen["etk800"]["players"], 2)
        self.assertEqual(seen["large_crusher"]["kind"], "heavy prop")
        self.assertEqual(d["blocked"][0]["jbm"], "cones")
        self.assertEqual(d["spam"][0]["name"], "Eve")


# ----------------------------------------------------------------------------- prop and trailer rules (1.24.0)
PTR_SRV = "ptr"
LIMIT_TEXT = "The prop and trailer limits must be whole numbers"
OLD_TEXT = "The cooldown and the spawn limit must be numbers"


def write_veh_123(d, inst):
    """vehicles.txt exactly as 1.23.0's write_veh wrote it (a copy, to prove an unused 1.24 server writes the same)."""
    lines = ["# Managed by the BeamMP EasyServer dashboard (Config -> Vehicle rules).",
             "on=%s" % ("on" if d["on"] else "off"), "cooldown=%d" % d["cooldown"], "spam=%d" % d["spam"],
             "exempt=%s" % ("on" if d["exempt"] else "off"), "only=%s" % ("on" if d["only"] else "off")]
    for k in ("props", "trailers", "heavyprops", "heavymods"):
        lines.append("%s=%s" % (k, "on" if d[k] else "off"))
    lines += ["car=" + j for j in d["cars"]]
    lines += ["allow=" + j for j in d["allow"]]
    lines += ["block=%s\t%s" % (j, why) for j, why in D.veh_blocklist(d, inst)]
    return "\n".join(lines) + "\n"


BODY_123 = {"on": True, "props": True, "heavymods": True, "trailers": False, "heavyprops": True, "exempt": True,
            "only": False, "cooldown": 7, "spam": 5, "cars": ["bolide", "sbr"], "allow": []}


def ptr_mods():
    """A prop mod and a trailer mod that say what they are, and a prop mod that doesn't (counts as a car)."""
    return [make_mod("ptr_ramp.zip", {"vehicles/megaramp/info.json": '{"Name": "Mega ramp", "Type": "Prop"}'}),
            make_mod("ptr_trailer.zip", {"vehicles/longhauler/info.json": '{"Name": "Long hauler", "Type": "Trailer"}'}),
            make_mod("ptr_notype.zip", {"vehicles/mysteryprop/mystery.jbeam": jbeam(5, 5)})]


class PropTrailerFile(unittest.TestCase):
    """Plain function tests (everywhere): vehicles.txt for the prop and trailer rules, on a server of its own."""

    @classmethod
    def setUpClass(cls):
        from test_styles_apply import make_server
        harness.start()
        cls.inst = make_server(PTR_SRV)
        D.use_server(PTR_SRV)

    @classmethod
    def tearDownClass(cls):
        from test_styles_apply import drop_server
        drop_server(PTR_SRV)
        D.use_server("main")

    def setUp(self):
        from test_styles_apply import reset_server
        reset_server(PTR_SRV)
        D.use_server(PTR_SRV)
        for n in os.listdir(self.inst.CLIENT_DIR):
            os.remove(os.path.join(self.inst.CLIENT_DIR, n))
        for p in ptr_mods():                    # make_mod writes into main's Client folder: move them here
            os.replace(p, os.path.join(self.inst.CLIENT_DIR, os.path.basename(p)))

    def tearDown(self):
        D.use_server("main")

    def vehfile(self):
        with open(os.path.join(self.inst.STATS_DIR, "vehicles.txt"), encoding="utf-8") as f:
            return f.read()

    def save(self, **kw):
        d = D.read_veh(self.inst)
        d.update(kw)
        D.write_veh(d, self.inst)
        return d

    # 1
    def test_unused_server_writes_the_123_file(self):
        for body in (BODY_123, dict(BODY_123, on=False), dict(BODY_123, only=True, allow=["covet"], trailers=True), {}):
            d = self.save(**body)
            self.assertEqual(self.vehfile(), write_veh_123(d, self.inst))
            for k in ("maxprops", "maxtrailers", "longtrailers", "kind="):
                self.assertNotIn(k, self.vehfile())
        self.assertEqual({k: D.read_veh(self.inst)[k] for k in ("longtrailers", "maxprops", "maxtrailers")},
                         {"longtrailers": False, "maxprops": 0, "maxtrailers": 0})

    # 2
    def test_limits_and_kind_lines(self):
        self.save(on=True, maxprops=3, maxtrailers=1)
        lines = self.vehfile().splitlines()
        for want in ("maxprops=3", "maxtrailers=1", "kind=cones\tprop", "kind=large_crusher\tprop",
                     "kind=dryvan\ttrailer", "kind=caravan\ttrailer", "kind=megaramp\tprop", "kind=longhauler\ttrailer"):
            self.assertIn(want, lines)
        self.assertFalse([l for l in lines if l.startswith("kind=mysteryprop") or l.startswith("kind=etk800")])
        # honest stock cars: never a kind= line or a block= line from these rules (the 1.23 vehicle rules hold)
        self.save(longtrailers=True)
        lines = self.vehfile().splitlines()
        for j in D.BASE_CARS:
            self.assertFalse([l for l in lines if l.split("=", 1)[0] in ("kind", "block")
                              and l.split("=", 1)[-1].split("\t")[0].lower() == j], j)
        self.save(longtrailers=False)
        lines = self.vehfile().splitlines()
        kinds = [l for l in lines if l.startswith("kind=")]
        self.assertEqual(len(kinds), len(set(D.BASE_PROPS + D.BASE_HEAVY_PROPS + D.BASE_TRAILERS)) + 2)
        self.assertEqual(kinds, sorted(kinds, key=str.lower))
        d = D.read_veh(self.inst)
        self.assertEqual((d["maxprops"], d["maxtrailers"]), (3, 1))
        # rules off: the limits are kept, the kind lines are not written
        self.save(on=False)
        txt = self.vehfile()
        self.assertIn("maxprops=3\n", txt)
        self.assertIn("maxtrailers=1\n", txt)
        self.assertNotIn("kind=", txt)
        # on, but only one limit: kind lines again; no limit at all: none
        self.save(on=True, maxprops=0)
        self.assertIn("kind=cones\tprop", self.vehfile())
        self.save(maxtrailers=0)
        self.assertNotIn("kind=", self.vehfile())
        self.assertNotIn("max", self.vehfile())

    # 3
    def test_long_trailers(self):
        self.save(on=True, longtrailers=True)
        txt = self.vehfile()
        self.assertIn("longtrailers=on\n", txt)
        for j in D.BASE_LONG_TRAILERS:
            self.assertIn("block=%s\tlong trailers are turned off\n" % j, txt)
        for j in ("caravan", "tiltdeck", "boxutility", "cargotrailer", "longhauler"):
            self.assertNotIn("block=" + j, txt)
        self.assertTrue(D.read_veh(self.inst)["longtrailers"])
        self.save(trailers=True)
        txt = self.vehfile()
        self.assertIn("block=dryvan\ttrailers are turned off\n", txt)
        self.assertNotIn("long trailers are turned off", txt)
        self.save(trailers=False, longtrailers=False)
        self.assertNotIn("longtrailers", self.vehfile())
        self.assertNotIn("block=dryvan", self.vehfile())

    # 4b
    def test_settings_come_before_the_long_lists(self):
        cars = ["car%03d" % i for i in range(500)]
        allow = ["ok%03d" % i for i in range(500)]
        self.save(on=True, only=True, cars=cars, allow=allow, maxprops=4, maxtrailers=2, longtrailers=True, props=True)
        lines = self.vehfile().splitlines()
        first_car = next(i for i, l in enumerate(lines) if l.startswith("car="))
        last_block = max(i for i, l in enumerate(lines) if l.startswith("block="))
        for k in ("maxprops=4", "maxtrailers=2", "longtrailers=on"):
            self.assertLess(lines.index(k), first_car, k)
        kinds = [i for i, l in enumerate(lines) if l.startswith("kind=")]
        self.assertTrue(kinds)
        self.assertGreater(min(kinds), last_block)
        self.assertEqual(lines[-1], lines[kinds[-1]])
        d = D.read_veh(self.inst)
        self.assertEqual((d["maxprops"], d["maxtrailers"], d["longtrailers"], len(d["cars"]), len(d["allow"])),
                         (4, 2, True, 500, 500))

    def test_read_veh_ignores_bad_values(self):
        for bad in ("maxprops=21\nmaxtrailers=11\n", "maxprops=x\nmaxtrailers=-1\n", "maxprops=2.5\nmaxtrailers=1e3\n",
                    "maxprops=²\nmaxtrailers=٣\n"):
            with open(os.path.join(self.inst.STATS_DIR, "vehicles.txt"), "w", encoding="utf-8") as f:
                f.write("on=on\n" + bad + "kind=cones\tbanana\n")
            d = D.read_veh(self.inst)
            self.assertEqual((d["maxprops"], d["maxtrailers"]), (0, 0), bad)
            self.assertNotIn("kind", d)
        with open(os.path.join(self.inst.STATS_DIR, "vehicles.txt"), "w", encoding="utf-8") as f:
            f.write("maxprops=20\nmaxtrailers=10\nlongtrailers=ON\n")
        d = D.read_veh(self.inst)
        self.assertEqual((d["maxprops"], d["maxtrailers"], d["longtrailers"]), (20, 10, True))

    # 5
    def test_long_trailers_are_trailers(self):
        self.assertTrue(set(D.BASE_LONG_TRAILERS) <= set(D.BASE_TRAILERS))
        for j in ("caravan", "tiltdeck", "boxutility", "boxutility_large", "cargotrailer"):
            self.assertNotIn(j, D.BASE_LONG_TRAILERS)
        self.assertEqual(D.veh_kind("dryvan", {}), "trailer")

    # 6
    def test_new_prop_mod_gets_its_kind_line(self):
        self.save(on=True, maxprops=2)
        self.assertNotIn("kind=laterprop", self.vehfile())
        with zipfile.ZipFile(os.path.join(self.inst.CLIENT_DIR, "ptr_later.zip"), "w") as z:
            z.writestr("vehicles/laterprop/info.json", '{"Type": "Prop"}')
        D.veh_sync(self.inst)
        self.assertIn("kind=laterprop\tprop\n", self.vehfile())
        self.assertIn("maxprops=2\n", self.vehfile())

    # 7
    def test_presets_and_styles_keep_the_new_keys(self):
        want = {k: (v[2], D.veh_preset_match(dict(D.VEH_DEFAULTS, **v[2]))) for k, v in D.VEH_PRESETS.items()}
        self.assertEqual({k: m for k, (_, m) in want.items()},
                         {"anything": "anything", "chill": "chill", "racing": "racing", "roleplay": "roleplay"})
        for pid, (vals, _) in want.items():
            d = dict(D.VEH_DEFAULTS, maxprops=3, maxtrailers=1, longtrailers=True, **vals)
            self.assertEqual(D.veh_preset_match(d), pid, "a new key changed which preset matches")
            for k in ("maxprops", "maxtrailers", "longtrailers"):
                self.assertNotIn(k, vals)
                self.assertNotIn(k, D.STYLE_VEH_KEYS)
        # a style apply (the "veh" step) keeps them
        self.save(on=True, maxprops=3, maxtrailers=1, longtrailers=True)
        st = D.style_by_id("race-league")
        lines = D.style_plan(st, self.inst, True)
        n, rec, err = D.style_apply(st, D.style_select(lines, ["veh.preset"]), self.inst, "owner")
        self.assertIsNone(err)
        d = D.read_veh(self.inst)
        self.assertEqual(D.veh_preset_match(d), "racing")
        self.assertEqual((d["maxprops"], d["maxtrailers"], d["longtrailers"]), (3, 1, True))
        # and its undo too
        D.style_undo(self.inst, D.INSTANCES[PTR_SRV].meta["style"], True)
        d = D.read_veh(self.inst)
        self.assertEqual((d["maxprops"], d["maxtrailers"], d["longtrailers"]), (3, 1, True))

    # 9
    def test_another_server_is_not_touched(self):
        main = D.INSTANCES["main"]
        path = os.path.join(main.STATS_DIR, "vehicles.txt")
        before = open(path, "rb").read() if os.path.exists(path) else None
        self.save(on=True, maxprops=3, maxtrailers=1, longtrailers=True)
        self.assertEqual(open(path, "rb").read() if os.path.exists(path) else None, before)
        self.assertIn("maxprops=3\n", self.vehfile())


@unittest.skipUnless(HTTP, "live tests run on Linux, or set ES_HTTP_TESTS=1")
class PropTrailerApi(unittest.TestCase):
    """/api/vehicles with the prop and trailer rules (on the main server; vehicles.txt is put back after each test)."""

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        D.use_server("main")
        cls.mods = ptr_mods()

    @classmethod
    def tearDownClass(cls):
        for p in cls.mods:
            os.remove(p)

    def setUp(self):
        D.use_server("main")
        self.path = os.path.join(D.I().STATS_DIR, "vehicles.txt")
        self.before = open(self.path, "rb").read() if os.path.exists(self.path) else None
        if os.path.exists(self.path):
            os.remove(self.path)
        self.addCleanup(self.put_back)

    def put_back(self):
        if self.before is None:
            if os.path.exists(self.path):
                os.remove(self.path)
        else:
            with open(self.path, "wb") as f:
                f.write(self.before)

    def vehfile(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    # 1
    def test_123_body_gives_the_123_file(self):
        st, d, _ = self.owner.call("/api/vehicles", BODY_123)
        self.assertEqual(st, 200, d)
        self.assertEqual(self.vehfile(), write_veh_123(D.read_veh(), D.I()))
        for k in ("maxprops", "maxtrailers", "longtrailers", "kind="):
            self.assertNotIn(k, self.vehfile())

    # 2, 3
    def test_save_limits(self):
        st, d, _ = self.owner.call("/api/vehicles", dict(BODY_123, props=False, maxprops=3, maxtrailers=1, longtrailers=True))
        self.assertEqual(st, 200, d)
        self.assertEqual((d["rules"]["maxprops"], d["rules"]["maxtrailers"], d["rules"]["longtrailers"]), (3, 1, True))
        txt = self.vehfile()
        for want in ("maxprops=3\n", "maxtrailers=1\n", "longtrailers=on\n", "kind=cones\tprop\n", "kind=megaramp\tprop\n",
                     "kind=dolly\ttrailer\n", "kind=longhauler\ttrailer\n", "block=dryvan\tlong trailers are turned off\n"):
            self.assertIn(want, txt)
        self.assertEqual(self.owner.call("/api/vehicles", {"on": False})[0], 200)
        txt = self.vehfile()
        self.assertIn("maxprops=3\n", txt)
        self.assertNotIn("kind=", txt)
        self.assertEqual(self.owner.call("/api/vehicles", {"on": True, "trailers": True})[0], 200)
        self.assertIn("block=dryvan\ttrailers are turned off\n", self.vehfile())

    # 4
    def test_validation(self):
        st, d, _ = self.owner.call("/api/vehicles", {"maxprops": "x"})
        self.assertEqual((st, d.get("error")), (400, LIMIT_TEXT))
        st, d, _ = self.owner.call("/api/vehicles", {"maxtrailers": [1]})
        self.assertEqual((st, d.get("error")), (400, LIMIT_TEXT))
        self.assertFalse(os.path.exists(self.path), "a refused save wrote the file")
        st, d, _ = self.owner.call("/api/vehicles", {"on": True, "maxprops": 99, "maxtrailers": 99})
        self.assertEqual((st, d["rules"]["maxprops"], d["rules"]["maxtrailers"]), (200, 20, 10))
        st, d, _ = self.owner.call("/api/vehicles", {"maxprops": -1, "maxtrailers": None})
        self.assertEqual((st, d["rules"]["maxprops"], d["rules"]["maxtrailers"]), (200, 0, 0))
        json_h = {"Content-Type": "application/json"}
        st, d, _ = self.owner.call("/api/vehicles", raw=b'{"maxprops": 1e400}', headers=json_h)
        self.assertEqual((st, d.get("error")), (400, LIMIT_TEXT))
        st, d, _ = self.owner.call("/api/vehicles", raw=b'{"maxtrailers": -1e400}', headers=json_h)
        self.assertEqual((st, d.get("error")), (400, LIMIT_TEXT))
        st, d, _ = self.owner.call("/api/vehicles", raw=b'{"cooldown": 1e400}', headers=json_h)
        self.assertEqual((st, d.get("error")), (400, OLD_TEXT))

    # 5
    def test_get(self):
        self.owner.call("/api/vehicles", {"on": True, "maxprops": 2})
        st, d, _ = self.owner.call("/api/vehicles")
        self.assertEqual(st, 200)
        self.assertEqual(d["base"]["longtrailers"], list(D.BASE_LONG_TRAILERS))
        self.assertEqual((d["rules"]["maxprops"], d["rules"]["maxtrailers"], d["rules"]["longtrailers"]), (2, 0, False))
        before = self.vehfile()
        self.owner.call("/api/vehicles")
        self.assertEqual(self.vehfile(), before)

    # 7
    def test_preset_keeps_the_limits(self):
        self.owner.call("/api/vehicles", {"on": True, "maxprops": 3, "maxtrailers": 1, "longtrailers": True})
        st, d, _ = self.owner.call("/api/vehicles/preset", {"preset": "chill"})
        self.assertEqual(st, 200, d)
        d = self.owner.call("/api/vehicles")[1]
        self.assertEqual(d["preset"], "chill")
        self.assertEqual((d["rules"]["maxprops"], d["rules"]["maxtrailers"], d["rules"]["longtrailers"]), (3, 1, True))
        self.owner.call("/api/vehicles/block", {"jbm": "covet"})
        self.assertIn("maxprops=3\n", self.vehfile())

    # 8
    def test_roles_and_csrf(self):
        name = "ptrview"
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": "viewer", "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        self.assertEqual(c.call("/api/vehicles", {"on": True, "maxprops": 3})[0], 403)
        good = self.owner.csrf
        try:
            self.owner.csrf = ""
            self.assertEqual(self.owner.call("/api/vehicles", {"on": True, "maxprops": 3})[0], 403)
        finally:
            self.owner.csrf = good
        self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
