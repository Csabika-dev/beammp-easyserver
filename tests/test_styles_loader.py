"""Server styles (1.23.0), work package 1: the data file dashboard/styles.json, its loader (load_styles,
_styles_parse) and how the file reaches every install. Plain function tests: Windows and Linux. No route yet."""
import copy
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr

import harness
from harness import D
import selfupdate as S

ROOT = harness.ROOT
ERR = "The list of server styles is missing or damaged. Update or reinstall EasyServer."
LOG = "styles.json: left out %d styles that did not pass the checks"


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


SHIPPED = json.loads(_read("dashboard", "styles.json"))


def style(sid="drift-night", **kw):
    """A copy of a shipped style from the raw file, with some keys changed (None value = key removed)."""
    s = copy.deepcopy(next(x for x in SHIPPED["styles"] if x["id"] == sid))
    for k, v in kw.items():
        if v is None:
            s.pop(k, None)
        else:
            s[k] = v
    return s


def data(styles=None, **kw):
    return dict({"format": "easyserver-styles", "version": 1, "updated": "2026-12-02",
                 "styles": styles if styles is not None else [style()]}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-styles-")
        self.path = os.path.join(self.dir, "styles.json")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def load(self, d, raw=None):
        with open(self.path, "wb") as f:
            f.write(raw if raw is not None else json.dumps(d, ensure_ascii=False).encode("utf-8"))
        D._STYLES_CACHE.clear()     # two writes of the same size can share an mtime on a coarse clock
        err = io.StringIO()
        with redirect_stderr(err):
            r = D.load_styles(self.path)
        self.log = err.getvalue()
        return r


class ShippedFile(Base):
    """Test 1: the file EasyServer ships."""

    def setUp(self):
        super().setUp()
        D._STYLES_CACHE.clear()
        err = io.StringIO()
        with redirect_stderr(err):
            self.r = D.load_styles()
        self.log = err.getvalue()

    def test_loads_whole_with_the_four_styles(self):
        r = self.r
        self.assertEqual((r["error"], r["dropped"], self.log), ("", 0, ""))
        self.assertEqual([s["id"] for s in r["styles"]], ["drift-night", "race-league", "cruise-roleplay", "derby"])
        self.assertEqual([s["name"] for s in r["styles"]], ["Drift night", "Race league", "Cruise and roleplay", "Derby"])
        self.assertRegex(r["updated"], r"^2026-12-\d\d$")
        self.assertEqual(len(r["styles"]), len(SHIPPED["styles"]))

    def test_every_pack_exists_in_the_shipped_pack_lists(self):
        packs = {p["id"]: p for p in D.load_modpacks(D.MODPACKS_FILE)["packs"]}
        want = {"drift-night": [("jdm", "cars"), ("drift-touge", "maps")],
                "race-league": [("track", "cars"), ("tracks", "maps")],
                "cruise-roleplay": [("everyday", "cars"), ("work", "cars"), ("open-roads", "maps")],
                "derby": [("fun", "cars"), ("crash-stunt", "maps")]}
        for s in self.r["styles"]:
            self.assertEqual([(p, packs[p]["kind"]) for p in s["packs"]], want[s["id"]], s["id"])

    def test_events_pass_clean_event_and_the_step_rooms_hold(self):
        for s in self.r["styles"]:
            ev = s["event"]
            self.assertNotIn("id", ev, "the id is made at apply (it is random)")
            self.assertIn(ev["map"], D.BUILTIN_MAPS)
            raw = next(x for x in SHIPPED["styles"] if x["id"] == s["id"])["event"]
            out, err = D.clean_event(raw, set(D.BUILTIN_MAPS), set(), [{"name": "*", "map": raw["map"]}])
            self.assertIsNone(err, s["id"])
            out.pop("id")
            self.assertEqual(out, ev)
            self.assertEqual((ev["on"], ev["ping"], ev["results"], ev["mods"], ev["date"]), (True, False, False, [], ""))
            free = None
            for st in ev.get("steps", []):
                self.assertLess(st["after"], ev["minutes"])
                if st["do"] == "say":
                    continue
                if free is not None:
                    self.assertGreaterEqual(st["after"], free, s["id"])
                free = st["after"] + D.event_step_room(st)

    def test_the_events_of_section_1(self):
        ev = {s["id"]: s["event"] for s in self.r["styles"]}
        self.assertEqual({k: (e["name"], e["days"], e["at"], e["minutes"], e["map"], e["game"], e["announce"])
                          for k, e in ev.items()},
                         {"drift-night": ("Drift night", [4], "21:00", 90, "johnson_valley", "drift", 30),
                          "race-league": ("Race league night", [5], "20:00", 120, "hirochi_raceway", "race", 30),
                          "cruise-roleplay": ("Sunday cruise", [6], "19:00", 90, "west_coast_usa", "", 30),
                          "derby": ("Derby night", [5], "21:00", 60, "derby", "", 30)})
        race = [st for st in ev["race-league"]["steps"] if st["do"] == "race"]
        self.assertEqual([(st["after"], st["track"], st["laps"]) for st in race], [(5, "*", 5), (25, "*", 5), (45, "*", 5)])
        derby = [st for st in ev["derby"]["steps"] if st["do"] == "derby"]
        self.assertEqual([(st["after"], st["minutes"]) for st in derby], [(2, 5), (12, 5), (22, 10)])

    def test_settings_of_section_1(self):
        st = {s["id"]: s for s in self.r["styles"]}
        self.assertEqual(st["race-league"]["champ"], {"name": "Race league"})
        self.assertIn("champ", st["race-league"]["games"]["on"])
        for sid in ("drift-night", "cruise-roleplay", "derby"):
            self.assertIsNone(st[sid]["champ"], sid)
        self.assertEqual({k: s["vehicles"] for k, s in st.items()},
                         {"drift-night": "chill", "race-league": "racing", "cruise-roleplay": "roleplay", "derby": None})
        self.assertEqual({k: (s["money"], s["challenges"]) for k, s in st.items()},
                         {"drift-night": (False, False), "race-league": (True, True),
                          "cruise-roleplay": (True, True), "derby": (True, True)})
        self.assertEqual({k: (s["laps"], s["classes"], s["spam"]) for k, s in st.items()},
                         {"drift-night": (False, False, False), "race-league": (True, True, True),
                          "cruise-roleplay": (False, False, True), "derby": (False, False, True)})
        for s in st.values():
            self.assertFalse(set(s["games"]["on"]) & set(s["games"]["off"]))
            self.assertTrue(set(s["games"]["on"] + s["games"]["off"]) <= set(D.GAME_SWITCHES))

    def test_every_chat_text_is_clean(self):
        for s in self.r["styles"]:
            texts = [s["welcome"]] + s["messages"] + [s["event"]["name"], s["event"]["text"], s["timed"]["text"]] \
                + [st["text"] for st in s["event"].get("steps", []) if st["do"] == "say"]
            for t in texts:
                self.assertEqual(D.clean_msg(t), t)
                self.assertNotRegex(t, r"[<>\x00-\x1f\x7f]")
                self.assertTrue(t.isascii(), t)
            self.assertEqual(D.clean_tags(s["extras"]["tags"]), s["extras"]["tags"])

    def test_timed_texts_fill_to_at_most_600(self):
        got = [D.style_timed_text(s) for s in self.r["styles"]]
        self.assertEqual(got, ["Drift night every Friday at 21:00 (server time). See you there!",
                               "Race league night every Saturday at 20:00 (server time). See you there!",
                               "Sunday cruise every Sunday at 19:00 (server time). See you there!",
                               "Derby night every Saturday at 21:00 (server time). See you there!"])
        self.assertTrue(all(0 < len(t) <= 600 for t in got))

    def test_the_file_holds_no_links_or_files(self):
        raw = _read("dashboard", "styles.json")
        self.assertNotRegex(raw.lower(), r"https?:|www\.|\.zip|\.exe|<")
        self.assertLessEqual(len(raw.encode("utf-8")), D.STYLES_BYTES)


class Loader(Base):
    """Test 2: bad files and bad styles."""

    def assert_dropped(self, bad, why):
        """The bad style is left out whole; the good style next to it stays."""
        r = self.load(data([bad, style("race-league")]))
        self.assertEqual((r["error"], r["dropped"], [s["id"] for s in r["styles"]]), ("", 1, ["race-league"]), why)
        self.assertEqual(self.log.strip(), LOG % 1, why)

    def test_good_sample(self):
        r = self.load(data())
        self.assertEqual((r["error"], r["dropped"], self.log), ("", 0, ""))
        self.assertEqual(set(r["styles"][0]), {"id", "name", "about", "games", "laps", "classes", "champ", "money",
                                               "challenges", "vehicles", "extras", "spam", "welcome", "messages",
                                               "event", "timed", "packs", "roleplay", "tools"})     # roleplay, tools: 1.25.0

    def test_broken_files_give_the_error(self):
        cases = {"not a dict": [data()], "wrong format": data(format="easyserver-modpacks"),
                 "version 2": data(version=2), "version true": data(version=True), "version 1.0": data(version=1.0),
                 "styles not a list": data(styles={"a": style()}), "no styles": data(styles=[]),
                 "no usable style": data(styles=[style(id="X")])}
        for why, d in cases.items():
            r = self.load(d)
            self.assertEqual((r["styles"], r["error"]), ([], ERR), why)
        for why, raw in {"not json": b"{", "not utf-8": b"\xff\xfe{", "empty": b"",
                         "too deep": b"[" * 100000 + b"]" * 100000}.items():
            r = self.load(None, raw=raw)
            self.assertEqual((r["styles"], r["error"]), ([], ERR), why)

    def test_missing_file(self):
        D._STYLES_CACHE.clear()
        r = D.load_styles(os.path.join(self.dir, "nothing.json"))
        self.assertEqual((r["styles"], r["error"], r["dropped"]), ([], ERR, 0))

    def test_over_64_kb(self):
        d = data(pad="x" * (64 * 1024))
        r = self.load(d)
        self.assertEqual((r["styles"], r["error"]), ([], ERR))
        # just under the cap is read
        raw = json.dumps(data(), ensure_ascii=False)
        raw = raw[:-1] + ', "pad": "' + "x" * (D.STYLES_BYTES - len(raw.encode()) - 12) + '"}'
        self.assertLessEqual(len(raw.encode()), D.STYLES_BYTES)
        self.assertEqual(self.load(None, raw=raw.encode())["error"], "")

    def test_duplicate_id(self):
        r = self.load(data([style(), style(name="Other drift"), style("derby")]))
        self.assertEqual(([s["name"] for s in r["styles"]], r["dropped"]), (["Drift night", "Derby"], 1))

    def test_at_most_8_styles(self):
        many = [style(id="style-%d" % i) for i in range(9)]
        r = self.load(data(many))
        self.assertEqual(([s["id"] for s in r["styles"]], r["dropped"]), (["style-%d" % i for i in range(8)], 1))
        self.assertEqual(self.log.strip(), LOG % 1)

    def test_bad_ids_and_names(self):
        for v in ("Drift", "-drift", "d", "a" * 33, "drift night", 5, None):
            self.assert_dropped(style(id=v) if v is not None else style(id=None), "id %r" % v)
        self.assert_dropped(style(name=""), "empty name")
        self.assert_dropped(style(name="<>"), "name only < >")
        r = self.load(data([style(name="  Drift <b>night</b>  " + "x" * 60)]))
        self.assertEqual(r["styles"][0]["name"], ("Drift bnight/b " + "x" * 60)[:40].rstrip())

    def test_games(self):
        self.assert_dropped(style(games={"on": ["drift", "deliver"], "off": []}), "unknown game")
        self.assert_dropped(style(games={"on": ["drift"], "off": ["drift"]}), "in both lists")
        self.assert_dropped(style(games={"on": ["drift", "drift"]}), "twice")
        self.assert_dropped(style(games={"on": "drift"}), "not a list")
        self.assert_dropped(style(games={"on": ["drift"], "maybe": ["cnr"]}), "other key")
        self.assert_dropped(style(games=["drift"]), "not a dict")
        r = self.load(data([style(games=None)]))
        self.assertEqual(r["styles"][0]["games"], {"on": [], "off": []})

    def test_vehicles(self):
        self.assert_dropped(style(vehicles="anything"), "a style never turns the rules off")
        self.assert_dropped(style(vehicles="fast"), "unknown preset")
        self.assert_dropped(style(vehicles=["chill"]), "not a string")

    def test_bools_and_champ(self):
        for k in ("laps", "classes", "money", "challenges", "spam"):
            self.assert_dropped(style(**{k: 1}), k + " not a bool")
        self.assert_dropped(style(laps=False, classes=True), "classes need laps")
        g = {"on": ["race", "champ"], "off": []}
        self.assert_dropped(style(champ={"name": "League"}), "champ needs the champ game")
        self.assert_dropped(style(games=g, champ={"name": ""}), "empty champ name")
        self.assert_dropped(style(games=g, champ={"name": "League <b>"}), "champ name with <")
        self.assert_dropped(style(games=g, champ={"name": "League", "total": 5}), "other champ key")
        self.assert_dropped(style(games=g, champ="League"), "champ not an object")
        r = self.load(data([style(games=g, champ={"name": "League"})]))
        self.assertEqual(r["styles"][0]["champ"], {"name": "League"})

    def test_extras(self):
        ex = style()["extras"]
        self.assert_dropped(style(extras=dict(ex, clear=False)), "extras key not allowed")
        self.assert_dropped(style(extras=dict(ex, at="05:00")), "extras key not allowed")
        self.assert_dropped(style(extras=dict(ex, every=5)), "every 5")
        self.assert_dropped(style(extras=dict(ex, every=True)), "every true")
        self.assert_dropped(style(extras=dict(ex, afk_minutes=1)), "afk 1")
        self.assert_dropped(style(extras=dict(ex, afk_minutes=121)), "afk 121")
        self.assert_dropped(style(extras=dict(ex, afk_minutes="10")), "afk text")
        self.assert_dropped(style(extras=dict(ex, countdown="on")), "countdown not a bool")
        self.assert_dropped(style(extras=dict(ex, tags=["drift"])), "tag not clean (lower case)")
        self.assert_dropped(style(extras=dict(ex, tags=["DRI FT"])), "tag not clean (space)")
        self.assert_dropped(style(extras=dict(ex, tags=["A" * 13])), "tag over 12")
        self.assert_dropped(style(extras=dict(ex, tags=["A", "A"])), "tag twice")
        self.assert_dropped(style(extras=dict(ex, tags=["T%d" % i for i in range(9)])), "9 tags")
        self.assert_dropped(style(extras=dict(ex, tags="DRIFT")), "tags not a list")
        self.assert_dropped(style(extras=["countdown"]), "extras not a dict")

    def test_welcome_and_messages(self):
        for bad in ("Hi\x07there", "Hi\nthere", "Hi <b>there</b>", " Hi", "", "x" * 201, "Hi ‮there", 5):
            self.assert_dropped(style(welcome=bad), "welcome %r" % bad)
        self.assert_dropped(style(messages=["ok", "bad\x00"]), "message with a control character")
        self.assert_dropped(style(messages=["ok", "<script>"]), "message with <")
        self.assert_dropped(style(messages=["m%d" % i for i in range(6)]), "6 messages")
        self.assert_dropped(style(messages=["same", "same"]), "message twice")
        self.assert_dropped(style(messages="one"), "messages not a list")
        r = self.load(data([style(welcome=None, messages=None)]))
        self.assertEqual((r["styles"][0]["welcome"], r["styles"][0]["messages"]), (None, []))

    def test_event(self):
        ev = style("race-league")["event"]
        self.assert_dropped(style(event=dict(ev, map="my_mod_map")), "mod map")
        for k, v in (("power", "start"), ("date", "2027-01-01"), ("mods", ["x.zip"]), ("id", "abc"),
                     ("ping", True), ("discord", True), ("results", True), ("on", False), ("every", 1),
                     ("empty", "skip"), ("skip", ["2027-01-01"])):
            self.assert_dropped(style(event=dict(ev, **{k: v})), "event with " + k)
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 5, "do": "race", "track": "main", "laps": 5}])),
                            "race step with a real track name")
        self.assert_dropped(style(event=dict(ev, days=[])), "no day")
        self.assert_dropped(style(event=dict(ev, days=[5, 5])), "day twice")
        self.assert_dropped(style(event=dict(ev, days=[7])), "day 7")
        self.assert_dropped(style(event=dict(ev, days=["5"])), "day as text")
        self.assert_dropped(style(event=dict(ev, game="derby")), "game not an event game")
        self.assert_dropped(style(event=dict(ev, minutes=10)), "too short")
        self.assert_dropped(style(event=dict(ev, minutes="120")), "minutes as text")
        self.assert_dropped(style(event=dict(ev, announce=15)), "announce 15")
        self.assert_dropped(style(event=dict(ev, at="25:00")), "bad time")
        self.assert_dropped(style(event=dict(ev, name="Night <b>")), "name with <")
        self.assert_dropped(style(event=dict(ev, name="x" * 61)), "name cut by clean_event")
        self.assert_dropped(style(event=dict(ev, text="x" * 201)), "text cut by clean_event")
        say = {"after": 0, "do": "say", "text": "x" * 151}
        self.assert_dropped(style(event=dict(ev, steps=[say])), "step cut by clean_event")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 0, "do": "say", "text": "Hi", "x": 1}])), "step key")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 120, "do": "say", "text": "Hi"}])), "after the end")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 5, "do": "race", "track": "*", "laps": 5},
                                                        {"after": 10, "do": "race", "track": "*", "laps": 5}])),
                            "second race before the first ends")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 5, "do": "derby", "minutes": 40}])), "derby 40 min")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": 5, "do": "fly"}])), "unknown step")
        self.assert_dropped(style(event=dict(ev, steps=[{"after": i, "do": "say", "text": "Hi"} for i in range(7)])),
                            "7 steps")
        self.assert_dropped(style(event="Drift night"), "event not an object")

    def test_event_without_steps_or_game(self):
        ev = dict(style("cruise-roleplay")["event"])
        ev.pop("steps")
        ev.pop("game")
        ev.pop("text")
        r = self.load(data([style(event=ev)]))
        out = r["styles"][0]["event"]
        self.assertEqual((out["game"], out["text"], "steps" in out), ("", "", False))

    def test_timed(self):
        t = style()["timed"]
        self.assert_dropped(style(timed=dict(t, text="{event} on {other}")), "unknown placeholder")
        self.assert_dropped(style(timed=dict(t, text="{event} {")), "lone brace")
        self.assert_dropped(style(timed=dict(t, text="{Event} soon")), "placeholder in the wrong case")
        self.assert_dropped(style(timed=dict(t, days=[])), "no day")
        self.assert_dropped(style(timed=dict(t, days=[8])), "day 8")
        self.assert_dropped(style(timed=dict(t, at="8:00")), "time not HH:MM")
        self.assert_dropped(style(timed=dict(t, discord=True)), "other key")
        self.assert_dropped(style(timed=dict(t, text="Hi <b>")), "text with <")
        self.assert_dropped(style(event=None, timed=t), "timed message without an event")
        # filled text over 600 characters: 7 day names and a long text with every placeholder many times
        ev = dict(style()["event"], days=list(range(7)))
        long = ("{event} {day} " * 20)[:200].rstrip()
        long = long[:long.rfind("}") + 1]
        self.assertGreater(len(D.style_timed_text({"event": dict(ev, name="Drift night"), "timed": {"text": long}})), 600)
        self.assert_dropped(style(event=ev, timed=dict(t, text=long)), "filled text over 600")
        r = self.load(data([style(timed=None)]))
        self.assertIsNone(r["styles"][0]["timed"])
        self.assertEqual(D.style_timed_text(r["styles"][0]), "")

    def test_packs(self):
        self.assert_dropped(style(packs=["a", "b", "c", "d"]), "4 packs")
        self.assert_dropped(style(packs=["JDM"]), "bad id")
        self.assert_dropped(style(packs=["jdm", "jdm"]), "pack twice")
        self.assert_dropped(style(packs="jdm"), "not a list")
        # a pack the lists don't know is not checked here (the lists can change from the website)
        r = self.load(data([style(packs=["not-a-pack-yet"])]))
        self.assertEqual(r["styles"][0]["packs"], ["not-a-pack-yet"])

    def test_wrong_types_drop_the_style_and_never_crash(self):
        """Values of a type nobody expects (a list where a name is, an unhashable item) leave the style out."""
        junk = [[1], {"a": 1}, 5, True, None]
        for j in junk:
            for k in ("games",):
                self.assert_dropped(style(games={"on": [j], "off": []}), "games.on %r" % (j,))
                self.assert_dropped(style(games={"on": [], "off": [j, j]}), "games.off %r" % (j,))
            self.assert_dropped(style(extras={"tags": [j]}), "tag %r" % (j,))
            self.assert_dropped(style(messages=[j]), "message %r" % (j,))
            self.assert_dropped(style(packs=[j]), "pack %r" % (j,))
        ev = style()["event"]
        for key, bad in (("map", ["a"]), ("days", [[1]]), ("steps", [[1], [2]]), ("game", [1]), ("name", [1]),
                         ("at", [1]), ("text", [1]), ("announce", 30.0), ("minutes", [90])):
            self.assert_dropped(style(event=dict(ev, **{key: bad})), "event.%s %r" % (key, bad))
        for key, bad in (("after", [1]), ("do", [1]), ("text", [1])):
            steps = [dict(ev["steps"][0], **{key: bad})]
            self.assert_dropped(style(event=dict(ev, steps=steps)), "step.%s %r" % (key, bad))
        self.assert_dropped(style(vehicles=["chill"]), "vehicles list")
        self.assert_dropped(style(id=["drift-night"]), "id list")
        self.assert_dropped(style(timed={"days": [[1]], "at": "18:00", "text": "{event}"}), "timed days")
        # a damaged entry between good ones, and entries that are not objects at all
        r = self.load(data([5, None, "x", [1], style()]))
        self.assertEqual((r["error"], r["dropped"], [s["id"] for s in r["styles"]]), ("", 4, ["drift-night"]))

    def test_invisible_and_odd_characters_are_refused(self):
        for bad in ("Hi\\u2028there", "Hi\\u0085there", "Hi\\u200bthere", "Hi\\u202ethere"):
            bad = bad.encode("ascii").decode("unicode_escape")
            self.assert_dropped(style(welcome=bad), "welcome %r" % bad)
        # a lone surrogate (JSON "\ud800" escape) can't be written to the game later
        raw = json.dumps(data([style(), style("derby")]))
        r = self.load(None, raw=raw.replace("Drift server", "Drift\\ud800 server", 1).encode("utf-8"))
        self.assertEqual([s["id"] for s in r["styles"]], ["derby"])

    def test_timed_text_is_filled_in_one_pass(self):
        s = style()
        s["event"]["name"] = "Night {day}"          # braces in a name are plain text, not a second placeholder
        self.assertEqual(D.style_timed_text(s), "Night {day} every Friday at 21:00 (server time). See you there!")
        s["event"]["days"] = [4, 5]
        self.assertIn(" every Friday and Saturday at 21:00", D.style_timed_text(s))
        self.assertEqual(D.style_timed_text(dict(s, timed=None)), "")
        self.assertEqual(D.style_timed_text(dict(s, event=None)), "")

    def test_unknown_style_keys_are_ignored(self):
        r = self.load(data([style(texts={"de": {}}, note="later versions may add keys")]))
        self.assertEqual((r["dropped"], "texts" in r["styles"][0]), (0, False))

    def test_cache_and_copies(self):
        r = self.load(data([style(), style("derby")]))
        r["styles"][0]["messages"].append("changed")
        r["styles"][1]["event"]["steps"].clear()
        again = D.load_styles(self.path)
        self.assertEqual(len(again["styles"][0]["messages"]), 2)
        self.assertEqual(len(again["styles"][1]["event"]["steps"]), 5)
        # a changed file is read again
        r = self.load(data([style("derby")]))
        self.assertEqual([s["id"] for s in r["styles"]], ["derby"])
        self.assertEqual(len([k for k in D._STYLES_CACHE if k[0] == self.path]), 1)

    def test_load_writes_nothing(self):
        self.load(data())
        snap = lambda: {d: sorted(os.listdir(d)) if os.path.isdir(d) else None for d in (self.dir, D.DATA_DIR, D.HERE)}   # noqa: E731
        before = snap()
        D._STYLES_CACHE.clear()
        with redirect_stderr(io.StringIO()):
            D.load_styles(self.path)
            D.load_styles()
            D.load_styles(os.path.join(self.dir, "nothing.json"))
        self.assertEqual(snap(), before)


class Packaging(unittest.TestCase):
    """styles.json is wherever modpacks.json is: ZIP + self-update (allowlist), Linux/Mac (ES_FILES), Windows
    installer, Docker (.dockerignore + COPY + smoke test), the installer tests."""

    def test_updater_allowlist(self):
        for plat in ("windows", "linux"):
            self.assertTrue(any(p.fullmatch("dashboard/styles.json") for p in S.allowlist(plat)), plat)

    def test_linux_es_files(self):
        m = re.search(r"^ES_FILES=\(([^)]*)\)", _read("linux", "install.sh"), re.M)
        self.assertIn("styles.json", m.group(1).split())

    def test_windows_installer_copies_it(self):
        ps = _read("windows", "install.ps1")
        self.assertRegex(ps, r"\$styles = Join-Path \$src 'styles\.json'")
        self.assertRegex(ps, r"Copy-Item -Force \$styles \(Join-Path \$dst 'styles\.json'\)")

    def test_docker(self):
        lines = [x.strip() for x in _read(".dockerignore").splitlines()]
        self.assertIn("!dashboard/styles.json", lines)
        df = _read("docker", "Dockerfile").replace("\\\n", " ")
        copy_ = [x for x in df.splitlines() if x.startswith("COPY ") and "dashboard/dashboard.py" in x]
        self.assertEqual(len(copy_), 1)
        self.assertIn("dashboard/styles.json", copy_[0].split())
        self.assertEqual(copy_[0].split()[-1], "/opt/easyserver/dashboard/")
        self.assertIn('"dashboard/styles.json"', _read("tests", "docker_smoke.sh"))

    def test_installer_tests_list_it(self):
        self.assertEqual(_read("tests", "test_control.py").count('"modpacks.json", "styles.json"'), 2)


if __name__ == "__main__":
    unittest.main()
