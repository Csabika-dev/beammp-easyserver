"""Day and night votes (1.24.0), dashboard side: sky.txt (written only by /api/sky, never for a server that never had
the feature on), what the plugin last set (sky_now, from events.log), the two routes and who may use them, the helper
mod being added and removed, a second server, and the card in the UI source and the built page. The plugin's side is in
plugin_test.lua, the helper mod's in test_hud.py.

The HTTP tests with extra team accounts run on Linux; ES_HTTP_TESTS=1 runs them on Windows too. No network."""
import json
import os
import shutil
import unittest

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECOND = "sky2"
FILES = ("sky.txt", "events.log", "events.log.1", "games.txt", "tools.txt", "laps.txt", "jobs.txt")
FULL = ("# Managed by the BeamMP EasyServer dashboard (Config -> Day and night).\n"
        "on=on\nvotes=on\nadmin=off\nday=off\nnight=on\nfixed=off\nminutes=30\ncooldown=5\nmin=1\n")


def read(path, exact=True):
    with open(path, encoding="utf-8", newline="" if exact else None) as f:     # sources may be checked out with CRLF
        return f.read()


class SkyBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.c = harness.owner()
        cls.inst = D.INSTANCES["main"]

    def setUp(self):
        D.use_server("main")
        self.addCleanup(D.use_server, "main")
        paths = [os.path.join(self.inst.STATS_DIR, n) for n in FILES] + [os.path.join(self.inst.CLIENT_DIR, D.TOOLS_MOD)]
        for path in paths:                  # put back whatever was there
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)

    @staticmethod
    def _restore(path, old):
        if old is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "wb") as f:
                f.write(old)

    def sky(self, inst=None):
        return os.path.join((inst or self.inst).STATS_DIR, "sky.txt")

    def write(self, name, text):
        with open(os.path.join(self.inst.STATS_DIR, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def events(self, *evs):
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in evs))

    def save(self, client=None, expect=200, **b):
        st, r, _ = (client or self.c).call("/api/sky", b)
        self.assertEqual(st, expect, r)
        return r


class Settings(SkyBase):
    # 20
    def test_fresh_server_defaults_and_no_file(self):
        st, r, _ = self.c.call("/api/sky")
        self.assertEqual(st, 200, r)
        self.assertEqual(r, {"on": False, "votes": False, "admin": False, "day": False, "night": False, "fixed": "off",
                             "minutes": 30, "cooldown": 5, "min": 1, "minutes_choices": [15, 30, 60, 0],
                             "cooldown_choices": [2, 5, 10, 15], "now": None, "plugin": r["plugin"], "mod": r["mod"]})
        self.assertIsInstance(r["plugin"], bool)
        self.assertIs(r["mod"], False)
        self.assertFalse(os.path.exists(self.sky()), "a GET must not write the file")
        r = self.save(on=False)
        self.assertTrue(r["note"].startswith("Saved - day and night votes are off."), r)   # (+ the helper mod's own note)
        self.save(on=False, votes=True, night=True, minutes=60)
        self.assertFalse(os.path.exists(self.sky()), "off and never on: no file")
        self.assertFalse(D.write_sky(dict(D.SKY_DEFAULTS)))
        self.assertFalse(os.path.exists(self.sky()))

    # 21
    def test_on_writes_the_file_off_writes_on_off(self):
        r = self.save(on=True, votes=True, night=True)
        self.assertTrue(r["note"].startswith("Saved - the game picks it up within 10 seconds."), r)
        self.assertEqual(read(self.sky()), FULL)
        self.assertEqual(D.read_sky(), dict(D.SKY_DEFAULTS, on=True, votes=True, night=True))
        r = self.save(on=False)
        self.assertTrue(r["note"].startswith("Saved - day and night votes are off."), r)
        self.assertEqual(read(self.sky()), FULL.replace("on=on\nvotes", "on=off\nvotes"))
        # every field, and a key that isn't sent keeps its value
        self.save(on=True, admin=True, day=True, fixed="night", minutes=0, cooldown=15, min=20)
        self.assertEqual(read(self.sky()), "# Managed by the BeamMP EasyServer dashboard (Config -> Day and night).\n"
                         "on=on\nvotes=on\nadmin=on\nday=on\nnight=on\nfixed=night\nminutes=0\ncooldown=15\nmin=20\n")
        st, g, _ = self.c.call("/api/sky")
        self.assertEqual({k: g[k] for k in D.SKY_DEFAULTS}, {"on": True, "votes": True, "admin": True, "day": True,
                                                             "night": True, "fixed": "night", "minutes": 0,
                                                             "cooldown": 15, "min": 20})

    # 22
    def test_validation(self):
        for bad, err in (({"on": True}, "Turn on votes, the admin command or a fixed setting first"),
                         ({"on": True, "votes": True}, "Tick day, night or both"),
                         ({"on": True, "admin": True, "day": False, "night": False}, "Tick day, night or both"),
                         ({"minutes": 7}, "Pick a value from the list"), ({"minutes": False}, "Pick a value from the list"),
                         ({"minutes": "30"}, "Pick a value from the list"), ({"minutes": 30.0}, "Pick a value from the list"),
                         ({"cooldown": 3}, "Pick a value from the list"), ({"cooldown": None}, "Pick a value from the list"),
                         ({"fixed": "storm"}, "Pick a value from the list"), ({"fixed": 0}, "Pick a value from the list"),
                         ({"min": 0}, "Pick between 1 and 20 players"), ({"min": 21}, "Pick between 1 and 20 players"),
                         ({"min": "x"}, "Pick between 1 and 20 players"), ({"min": True}, "Pick between 1 and 20 players"),
                         ({"min": 2.0}, "Pick between 1 and 20 players"),
                         ({"on": "yes"}, "Pick a value from the list"), ({"votes": 1}, "Pick a value from the list"),
                         ({"night": None}, "Pick a value from the list")):
            st, r, _ = self.c.call("/api/sky", bad)
            self.assertEqual((st, r.get("error")), (400, err), bad)
        self.assertFalse(os.path.exists(self.sky()), "a refused save writes nothing")
        # a fixed setting alone is enough, without ticking day or night
        self.save(on=True, fixed="night")
        self.assertIn("fixed=night\n", read(self.sky()))
        before = read(self.sky())
        st, r, _ = self.c.call("/api/sky", {"votes": True})          # still on: votes need a choice
        self.assertEqual((st, r.get("error")), (400, "Tick day, night or both"))
        self.assertEqual(read(self.sky()), before)
        # turning off always saves, whatever the boxes say
        self.save(on=False, votes=False, day=False, night=False)
        self.save(on=False, votes=True, admin=True, day=False, night=False, fixed="off")
        self.assertTrue(read(self.sky()).startswith(
            "# Managed by the BeamMP EasyServer dashboard (Config -> Day and night).\non=off\nvotes=on\nadmin=on\n"))

    def test_write_clamps_what_it_is_given(self):
        D.write_sky({"on": True, "votes": "yes", "admin": 1, "day": True, "night": None, "fixed": "storm",
                     "minutes": 7, "cooldown": True, "min": 99})
        self.assertEqual(read(self.sky()), "# Managed by the BeamMP EasyServer dashboard (Config -> Day and night).\n"
                         "on=on\nvotes=off\nadmin=off\nday=on\nnight=off\nfixed=off\nminutes=30\ncooldown=5\nmin=1\n")

    def test_route_tables(self):
        self.assertEqual(D.required_role("GET", "/api/sky"), "viewer")
        self.assertIsNone(D.perm_group("GET", "/api/sky"))
        self.assertEqual((D.required_role("POST", "/api/sky"), D.perm_group("POST", "/api/sky")), ("admin", "config"))
        self.assertEqual(D.ACTION_LABELS["/api/sky"], "Changed day and night votes")
        self.assertEqual((D.api_handler_name("GET", "/api/sky"), D.api_handler_name("POST", "/api/sky")),
                         ("get_sky", "post_sky"))
        self.assertTrue(D.GAMES_RE.fullmatch("sky.txt") and "sky.txt" not in D.GAMES_SKIP, "travels with the games files")

    # 24
    def test_turning_on_adds_the_helper_mod_and_off_removes_it(self):
        # only day and night wants the mod: no races or cops and robbers, no tool, no lap times, no delivery jobs
        self.write("games.txt", "race=off\ncnr=off\n")
        D.write_tools(dict(D.TOOLS_DEFAULTS, tp=False, repair="free", suggest=False))
        zp = os.path.join(self.inst.CLIENT_DIR, D.TOOLS_MOD)
        self.assertFalse(D.games_want_mod(self.inst) or D.tools_wanted(D.read_tools()))
        r = self.save(on=True, admin=True, night=True)
        self.assertIn("helper mod", r["note"])
        self.assertTrue(os.path.exists(zp))
        self.assertIs(self.c.call("/api/sky")[1]["mod"], True)
        r = self.save(on=False)
        self.assertIn("The helper mod was removed.", r["note"])
        self.assertFalse(os.path.exists(zp))

    # 25
    def test_sky_now(self):
        t = D.now()
        self.assertIsNone(D.sky_now())
        self.events({"t": t - 100, "ev": "start"}, {"t": t - 50, "ev": "sky", "set": "night", "by": "vote", "until": t + 600})
        self.assertEqual(D.sky_now(), {"set": "night", "by": "vote", "until": t + 600})
        self.events({"t": t - 100, "ev": "start"}, {"t": t - 50, "ev": "sky", "set": "day", "by": "admin", "until": 0})
        self.assertEqual(D.sky_now(), {"set": "day", "by": "admin", "until": 0})
        # run out
        self.events({"t": t - 100, "ev": "start"}, {"t": t - 50, "ev": "sky", "set": "night", "by": "vote", "until": t - 1})
        self.assertIsNone(D.sky_now())
        # before the newest start: an earlier run of the plugin
        self.events({"t": t - 100, "ev": "sky", "set": "night", "by": "admin", "until": 0}, {"t": t - 50, "ev": "start"})
        self.assertIsNone(D.sky_now())
        # back to normal (by an admin, or the time ran out)
        for by in ("admin", "time"):
            self.events({"t": t - 100, "ev": "start"}, {"t": t - 60, "ev": "sky", "set": "night", "by": "vote", "until": t + 600},
                        {"t": t - 50, "ev": "sky", "set": "normal", "by": by})
            self.assertIsNone(D.sky_now())
        # hand-written junk is never shown
        for junk in ({"set": "rain", "by": "vote", "until": 0}, {"set": "night", "by": "x", "until": 0},
                     {"set": "night", "by": "vote", "until": "0"}, {"set": "night", "by": "vote", "until": True},
                     {"set": "night", "by": "vote", "until": -5}, {"set": "night", "by": "vote"}):
            self.events({"t": t - 100, "ev": "start"}, dict(junk, t=t - 50, ev="sky"))
            self.assertIsNone(D.sky_now(), junk)
        # the GET carries it
        self.events({"t": t - 100, "ev": "start"}, {"t": t - 50, "ev": "sky", "set": "night", "by": "vote", "until": t + 600})
        self.assertEqual(self.c.call("/api/sky")[1]["now"], {"set": "night", "by": "vote", "until": t + 600})
        self.assertFalse(os.path.exists(self.sky()))


class SecondServer(SkyBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = os.path.join(D.SERVERS_DIR, SECOND)
        for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        with open(os.path.join(d, "ServerConfig.toml"), "w") as f:
            f.write('[General]\nName = "Second"\nPort = 30819\nMaxPlayers = 4\nMap = "/levels/gridmap_v2/info.json"\n')
        with D.LOCK:
            D.INSTANCES[SECOND] = D.Instance(SECOND, {"name": "Second"})
        cls.two = D.INSTANCES[SECOND]

    @classmethod
    def tearDownClass(cls):
        with D.LOCK:
            D.INSTANCES.pop(SECOND, None)
        shutil.rmtree(os.path.join(D.SERVERS_DIR, SECOND), ignore_errors=True)

    # 26
    def test_saving_on_main_writes_nothing_for_the_other_server(self):
        before = sorted(os.listdir(self.two.STATS_DIR)) if os.path.isdir(self.two.STATS_DIR) else []
        self.save(on=True, votes=True, day=True, night=True)
        self.assertTrue(os.path.exists(self.sky()))
        self.assertFalse(os.path.exists(self.sky(self.two)))
        after = sorted(os.listdir(self.two.STATS_DIR)) if os.path.isdir(self.two.STATS_DIR) else []
        self.assertEqual(after, before, "saving on main wrote in the other server's folder")
        st, r, _ = self.c.call("/api/sky", headers={"X-ES-Server": SECOND})
        self.assertEqual((st, r["on"], r["votes"]), (200, False, False))
        self.assertFalse(os.path.exists(self.sky(self.two)), "a GET on the other server writes nothing")
        self.assertEqual(self.c.call("/api/sky", {"on": False}, headers={"X-ES-Server": SECOND})[0], 200)
        self.assertFalse(os.path.exists(self.sky(self.two)), "off and never on there: no file")
        self.assertTrue(D.read_sky(self.inst)["on"], "main is unchanged")


@unittest.skipUnless(HTTP, "team logins: run on Linux, or set ES_HTTP_TESTS=1")
class Roles(SkyBase):
    def add(self, name, role):
        self.c.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.c.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.c.call, "/api/users", {"action": "delete", "name": name})
        c = Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    # 23
    def test_who_may_read_and_save(self):
        body = {"on": True, "votes": True, "night": True}
        viewer = self.add("skyview", "viewer")
        self.assertEqual(viewer.call("/api/sky")[0], 200)
        self.assertEqual(viewer.call("/api/sky", body)[0], 403)
        mod = self.add("skymod", "moderator")
        self.assertEqual(mod.call("/api/sky")[0], 200)
        self.assertEqual(mod.call("/api/sky", body)[0], 403)
        self.assertFalse(os.path.exists(self.sky()))
        rids = []
        for perms in (["config"], ["players", "map"]):
            st, r, _ = self.c.call("/api/roles", {"action": "save", "name": "Sky " + perms[0], "perms": perms})
            self.assertEqual(st, 200, r)
            rids.append(r["id"])
            self.addCleanup(self.c.call, "/api/roles", {"action": "delete", "id": r["id"]})
        cfg, other = self.add("skyconfig", rids[0]), self.add("skyother", rids[1])
        self.assertEqual(other.call("/api/sky")[0], 200, "the GET needs no group")
        self.assertEqual(other.call("/api/sky", body)[0], 403)
        self.assertFalse(os.path.exists(self.sky()))
        self.assertEqual(cfg.call("/api/sky", body)[0], 200)
        self.assertTrue(D.read_sky()["on"])
        good = cfg.csrf
        cfg.csrf = ""
        self.assertEqual(cfg.call("/api/sky", {"on": False})[0], 403)
        cfg.csrf = good
        nocsrf = Client(self.base)
        nocsrf.jar, nocsrf.op = self.c.jar, self.c.op
        self.assertEqual(nocsrf.call("/api/sky", {"on": False})[0], 403)
        self.assertTrue(D.read_sky()["on"], "a POST without the CSRF header changes nothing")


# 27
CARD_TEXTS = [
    "Day and night", "Players can vote for day or night, or you can fix one for the whole server. The time stands still "
    "while it's set, so everyone sees the same light. Only the time of day changes - cars, physics and positions are never touched.",
    "Uses the small helper mod players already download for the in-game tools and games", "Let players vote",
    "Players type /vote night or /vote day, others type /yes. More than half of the players online must agree.",
    "Choices", "Day (noon)", "Night (midnight)", "Votes and the admin command can only pick what's ticked.",
    "How long it lasts", "1 hour", "Until the server restarts", "Wait between votes", "Fewest players for a vote",
    "Logged-in players online. Guests can't vote.", "Admin command",
    "In-game admins type /sky night, /sky day or /sky normal - no vote needed.", "Fixed setting",
    "None - the map's own time", "Always day", "Always night", "Votes and admins can change it for a while, then it comes back.",
    ", set by a vote, until ", ", set by an admin, until ", ", until the server restarts.", "Right now: always ",
    "Right now: the map's own time.",
    "Rain and fog aren't offered: the game can only make them on some maps, and the server can't tell if it worked.",
    "The server can't see each player's screen. A player whose game didn't load the helper mod sees the map's normal time.",
    "The helper mod isn't in place yet. Restart the server so players get it.",
    "The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once.",
    "Turn on day and night?",
]


class Card(unittest.TestCase):
    def src(self):
        return read(os.path.join(ROOT, "dashboard", "ui", "src", "config.jsx"), exact=False)

    def test_card_comes_right_after_the_map_vote(self):
        src = self.src()
        # 1.26: in the group "Maps and time of day": map vote, map rotation, then day and night
        self.assertIn("<MapVote />\n      <Rotation />\n      <DayNight />", src)
        self.assertEqual(src.count('useLoad("/api/sky")'), 1)

    def test_source_and_build_have_every_text(self):
        src, built = self.src(), read(os.path.join(ROOT, "dashboard", "webui.html"), exact=False)
        for t in CARD_TEXTS:
            self.assertIn(t, src, t)
            self.assertIn(t, built, t)
        card = src[src.index("function DayNight"):src.index("/* ---------------- restarts")]
        self.assertNotIn("weather", card.lower())
        self.assertNotRegex(card, r"[^x-]width: ?\d{3,}")       # nothing wider than a phone

    def test_save_posts_every_field_and_confirms_only_when_turning_on(self):
        src = self.src()
        body = src[src.index("function DayNight"):src.index("/* ---------------- restarts")]
        body = body[body.index("const save = async () =>"):body.index("return (<Fold")]
        for k in ("votes", "admin", "day", "night", "fixed", "minutes", "cooldown", "min"):
            self.assertRegex(body, r"\b%s:" % k)
        self.assertIn("{ on,", body)
        # 1.26: the dashboard's own dialog in place of confirm()
        self.assertIn('if (on && !d.on && !(await ask({ title: "Turn on day and night?"', body)
        self.assertEqual(body.count("ask("), 1)
        self.assertNotIn("confirm(", body)


if __name__ == "__main__":
    unittest.main()
