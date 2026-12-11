"""Track of the week (1.23), what people see: the Games card "Track of the week" (dashboard/ui/src/games.jsx, built
into webui.html), the profile dialog's lines (extras.jsx), the public leaderboard's section and the line on a
player's public page. The card is checked against its source and against what get_totw sends and post_totw reads
(no HTTP, so this runs on Windows too); the public pages are built from real files as test_profiles.py does."""
import importlib
import inspect
import os
import re
import sys
import unittest
from unittest import mock

import harness
from harness import D
import test_profiles as TP
import test_totw_dashboard as TD

UI = os.path.join(harness.ROOT, "dashboard", "ui")
TOTW_FILES = ("totw.txt", "totw.tsv", "totwpast.tsv", "classes.txt", "laps.txt", "money.txt")


def src(name):
    with open(os.path.join(UI, "src", name), encoding="utf-8") as f:
        return f.read()


def i18n_keys():
    sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
    return {k.strip() for k in importlib.import_module("i18n").keys}


class Page(unittest.TestCase):
    def card(self):
        games = src("games.jsx")
        return games[games.index("/* ================================================================== track of the week */"):
                     games.index("/* ================================================================== daily and weekly challenges */")]

    def test_the_settings_send_exactly_what_post_totw_reads(self):
        card = self.card()
        # what the Save button puts in the body
        sent = set(re.findall(r"(\w+): chk\(\"tw_\w+\"\)", card))
        loop = re.search(r'for \(const \[k, lo, hi\] of \[(.*?)\]\) \{', card).group(1)
        sent |= set(re.findall(r'\["(\w+)", \d+, \d+\]', loop))
        sent |= set(re.findall(r"body\.(\w+) = ", card))
        # what the server reads
        code = inspect.getsource(next(v for v in vars(D).values() if inspect.isclass(v) and hasattr(v, "post_totw")).post_totw)
        read = set(re.findall(r'\("(\w+)", (?:0|2), (?:TOTW_PRIZE_MAX|20)\)', code))
        read |= set(re.findall(r'"(\w+)"', re.search(r'for k in \(([^)]*)\):\n\s+if k in b:\n\s+if not isinstance\(b\[k\], bool\)', code).group(1)))
        read |= set(re.findall(r'if "(\w+)" in b:', code))
        self.assertEqual(sent, read)
        self.assertEqual(sent, {"on", "discord", "public", "first", "second", "third", "min", "maps", "remind"})
        # the ranges the card checks are the server's
        self.assertIn('[["first", 0, 1000], ["second", 0, 1000], ["third", 0, 1000], ["min", 2, 20]]', card)
        self.assertEqual(D.TOTW_PRIZE_MAX, 1000)
        # the choices of the two lists are the server's
        self.assertEqual(re.findall(r'\["(\w+)", "[^"]+"\]', card[card.index("const TOTW_MAPS"):card.index("const TOTW_REMIND")]),
                         list(D.TOTW_MAPS))
        self.assertEqual([int(x) for x in re.findall(r"\[(\d+), \"", card[card.index("const TOTW_REMIND"):card.index("const TOTW_PRIZES")])],
                         list(D.TOTW_REMIND))
        self.assertIn('L.api("/api/totw", { json: body })', card)
        for t in ('id="tw_on"', 'id={"tw_" + k}', 'id="tw_min"', 'id="tw_maps"', 'id="tw_remind"', 'id="tw_discord"', 'id="tw_public"'):
            self.assertIn(t, card)
        self.assertNotIn("dangerouslySetInnerHTML", card)

    def test_the_actions_go_to_their_routes(self):
        card = self.card()
        # 1.26: the questions are the dashboard's own dialog (a title and a text), red: they can't be undone
        for t in ('send("/api/totw/reset", {}, { title: "Start the track of the week again from zero?", text: "This week\'s laps on this server are lost."',
                  'send("/api/totw/remove", { name }, { title: `Take ${name}\'s laps off this week\'s board?`, text: "Their new laps this week won\'t count either."',
                  'send("/api/map", { map: t.map }, { title: "Switch the map now?", text: "The server restarts and everyone has to rejoin."',
                  'send("/api/totw/pick", { action: "again" }, { title: "Pick another track for this week?", text: "The laps set on this week\'s track so far are lost."',
                  'id ? { action: "next", id } : { action: "unpin" }', '{ action: on ? "never" : "allow", id: x.id }'):
            self.assertIn(t, card)
        # every action asks first, except choosing in the lists (pin, never) which is undone the same way
        self.assertIn("if (q && !(await ask({ ...q, danger: true }))) return;", card)
        # the actions are the ones post_totw_pick takes
        code = inspect.getsource(next(v for v in vars(D).values() if inspect.isclass(v) and hasattr(v, "post_totw_pick")).post_totw_pick)
        self.assertIn('if act not in ("again", "next", "unpin", "never", "allow"):', code)

    def test_who_sees_what(self):
        card = self.card()
        # a viewer: nothing while it was never used (the Money and Challenges rule)
        self.assertIn("if (!canEdit && !mod && !d.on && !d.history.length) return null;", card)
        self.assertIn("const mod = canModerate();", card)
        # moderators and up: the warnings; admins: Start again, settings, Pick another, Remove, Next week select, Tracks
        for t in ("{mod && d.damaged && <Warn>", "{mod && (d.unsaved || []).length > 0 && <NoSave", "{mod && !d.plugin && ",
                  "{mod && (d.on || canEdit) && !d.laps_on && <Warn>", "{mod && (d.on || canEdit) && noTracks && <Warn>",
                  "{mod && (d.on || canEdit) && !noTracks && !playable.length && <Warn>"):
            self.assertIn(t, card)
        self.assertIn('{canEdit && <>{" "}<button className="btn sm danger" disabled={busy} onClick={startAgain}>', card)
        self.assertIn("{canEdit && <TotwSettings key={cfgKey} d={d} again={again} />}", card)
        self.assertIn("{canEdit && d.on && w.current && <button", card)
        self.assertIn("remove={canEdit && d.on ? remove : null}", card)
        self.assertIn("{canEdit && <label className=\"small row\"", card)
        self.assertIn("{canEdit && !noTracks && <details", card)
        # the map button: whoever may switch the map (the server says so), and only to a map that is installed
        self.assertIn("{d.can_map && d.tracks.some(x => x.id === t.id && x.installed) && ", card)
        # no tracks: the warning, and no Next week or Tracks tables
        self.assertIn("{d.on && !noTracks && <>", card)
        self.assertIn("const noTracks = d.tracks.length === 0;", card)
        # placement: right after Challenges, redrawn with the page
        page = src("games.jsx")[src("games.jsx").index("export function Games("):]
        # (1.26: each card further down is drawn when it comes near the screen, in a Later)
        self.assertIn('<Challenges key={"c" + reload} canEdit={canEdit} /></Later>}\n    {show("totw") && <Later h={260} places={["Track of the week"]}><TrackOfWeek key={"w" + reload} canEdit={canEdit} />', page)

    def test_the_card_uses_what_the_server_sends(self):
        card = self.card()
        for t in ("d.cfg.on", "d.cfg[k]", "d.cfg.min", "d.cfg.maps", "d.cfg.remind", "d.cfg.discord", "d.cfg.public", "d.cfg.pin",
                  "d.webhook", "d.credits", "d.week_max", "d.damaged", "d.unsaved", "d.plugin", "d.laps_on", "d.tracks", "d.can_map",
                  "w.track", "w.started", "w.current", "w.key", "w.ends", "w.map_now", "w.boards", "b.drivers", "b.rows", "r.place",
                  "r.time", "r.car", "d.next.name", "d.next.map", "x.installed", "x.long_enough", "x.never", "d.history", "h.week",
                  "h.name", "h.late", "r.reward", "d.wins_top"):
            self.assertIn(t, card, t)
        # get_totw's keys, so a renamed key on either side shows up here
        code = inspect.getsource(next(v for v in vars(D).values() if inspect.isclass(v) and hasattr(v, "get_totw")).get_totw)
        for k in ("week_max", "wins_top", "can_map", "laps_on", "webhook", "unsaved", "damaged", "plugin", "credits", "history",
                  "map_now", "started", "long_enough", "installed", "boards", "drivers", "ends", "current"):
            self.assertIn('"%s"' % k, code, k)
        # track, class and car names are never translated by the page (they are what an admin or the game named them)
        self.assertIn('<b className="mono" data-notr>{t.name}</b>', card)
        self.assertIn('<span className="mono" data-notr>{x.name}</span>', card)
        self.assertIn('<td className="small mono" data-notr>{r.car}</td>', card)
        self.assertIn('<ClassName id={b.cls} name={b.name} />', card)
        # every component the card uses is imported (esbuild would build a page that breaks when the card is drawn)
        head = src("games.jsx").split("/* ====", 1)[0]
        for name in ("ClassName", "Who", "canModerate", "useLoad", "CardWait", "Head", "Toggle", "Warn", "chk"):
            self.assertRegex(head, r"import \{[^}]*\b%s\b[^}]*\}" % name, name)
        # phone width: the boards, the track list and the past weeks scroll inside their cards
        self.assertEqual(card.count('overflowX: "auto"'), 3)

    def test_money_card_howto_and_search(self):
        games = src("games.jsx")
        self.assertIn('{"Drift scores, speed traps and solo laps never pay credits, because they are easy to fake or repeat."}{" "}'
                      '{"The one exception is the track of the week\'s weekly prizes, when it is on."}', games)
        self.assertIn('["/totw", "the track of the week and who leads"], ["/totw sport", "the track of the week board of one car class"]', games)
        self.assertIn('["games", "Track of the week", "track of the week weekly lap time prize totw /totw rotation"]', src("search-places.js"))

    def test_profile_dialog(self):
        extras = src("extras.jsx")
        self.assertIn('{(p.totw_wins > 0 || (p.games && ', extras)
        self.assertIn("{p.totw_wins > 0 && <div>{`Track of the week wins: ${p.totw_wins}`}</div>}", extras)
        self.assertIn('case "totwwin": return totwHist(h);', extras)
        self.assertIn("totwwin", D.PROFILE_EVENTS)
        for t in ("h.place === 1", "h.reward > 0", "${h.track}", "${h.place}"):
            self.assertIn(t, extras)

    def test_texts_are_found_for_translation(self):
        keys = i18n_keys()
        for k in [
                "Track of the week",
                "Every Monday the server picks one of your race tracks. The best lap by Sunday night wins credits and a badge - one winner per car class when car classes are on. Off: nothing is picked, counted or saved.",
                "Pick a track of the week", "Guests never take part.", "Prize for 1st place (credits)", "Prize for 2nd place (credits)",
                "Prize for 3rd place (credits)", "Fewest drivers for prizes", "Which maps",
                "The map the server is on (any installed map when it has no track)", "Only the map the server is on",
                "Any installed map", "Remind players in the chat", "Never", "Every 30 minutes", "Every hour", "Every 2 hours",
                "Post the start, the halfway standings and the results to Discord", "Set up the Discord webhook first (Settings → Discord)",
                "Show it on the public leaderboard", "Only players with a public page are named.",
                "Prizes are paid in credits, outside the daily limits.",
                "Credits are off, so the track of the week pays nothing. Winners still get the badge.",
                "At most {} credits a week from the track of the week.",
                "Lap times come from the players' own games. Laps where the car's clock ran slow, or that are faster than any car, don't count - but a modified game can still fake a time.",
                "Lap times are off, so no lap can count. Switch them on in Lap times above.",
                "There are no race tracks on this server yet. Admins make one in the game with /track new and a name.",
                "None of your tracks is on a map this server can play.",
                "The track of the week file on this server is damaged, so the track of the week is paused.",
                "EasyServer can't save the track of the week right now: laps set now are lost when the server restarts.",
                "This week", "Map: {}", "Ends {}", "Not the map the server is on now.", "Switch to this map",
                "Switch the map now?", "The server restarts and everyone has to rejoin.", "Pick another track",
                "Pick another track for this week?", "The laps set on this week's track so far are lost.",
                "The game starts this week's board while the server is running.",
                "No track this week: none of your tracks is on a map this server can play.",
                "Nothing is picked yet. The track is picked on Monday.", "All cars", "Place", "Driver", "Time", "Car",
                "No laps yet.", "1 driver", "{} drivers", "Prizes need at least {} drivers.", "Remove",
                "Remove {}'s laps from this week",
                "Take {}'s laps off this week's board?", "Their new laps this week won't count either.", "Next week",
                "Use next week", "Picked by the server", "Tracks", "Track", "Map", "Never pick", "Not installed", "Too short",
                "A track on a map that isn't installed, or shorter than 200 m, is never picked.", "Past weeks", "Week of {}",
                "Too few drivers for prizes.", "No prizes: the server was off when the week ended.", "Most weekly wins",
                "Nobody has won a week yet.", "{} credits", "Track of the week wins: {}",
                "Won the track of the week on {}", "Won the track of the week on {} (+{} credits)",
                "Place {} in the track of the week on {}", "Place {} in the track of the week on {} (+{} credits)",
                "the track of the week and who leads", "the track of the week board of one car class", "Start again",
                "Start the track of the week again from zero?", "This week's laps on this server are lost.", "Save",
                "The one exception is the track of the week's weekly prizes, when it is on."]:
            self.assertIn(k, keys, k)

    def test_page_is_built(self):
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("/api/totw/remove", "Pick a track of the week", "Most weekly wins", "Won the track of the week on ",
                     "the track of the week board of one car class", "The one exception is the track of the week"):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


class Public(TP.Base):
    """/leaderboard's "Track of the week" card and the line on a player's page."""

    def setUp(self):
        super().setUp()
        for name in TOTW_FILES:
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)
        self.write("tracks.tsv", TD.TRACKS)
        self.wk = TD.week_key()

    def totw(self, **kw):
        cfg = D.read_totw_cfg()
        cfg.update(dict(on=True, week=self.wk, track="ring1", seq=1), **kw)
        D.write_totw_cfg(cfg)
        D._PROFILE_CACHE.clear()

    def board(self, snap=None):
        s = snap or self.snap()
        return D.render_board_page([{"server": "Test", "boards": s["board"], "totw": s.get("totw")}])

    def running(self, rows):
        self.write("totw.tsv", TD.totw_text(rows, week=self.wk))

    def test_nothing_while_off_or_not_public(self):
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on(board=True)
        before = D.render_board_page([{"server": "Test", "boards": self.snap()["board"]}])
        self.running([("all", "Alice", 61000, "covet", 5)])
        self.write("totwpast.tsv", TD.past_text([(TD.week_key(-7), "hill", "Hill sprint", "italy", "all", False,
                                                  [("all", 1, "Bob", 60000, "covet", 250, 3)])]))
        cfg = D.read_totw_cfg()
        cfg.update(week=self.wk, track="ring1", seq=1)       # every setting there, but off
        D.write_totw_cfg(cfg)
        with mock.patch.object(D, "read_totw", side_effect=AssertionError("read while off")):
            s = self.snap()
        self.assertIsNone(s["totw"])
        self.assertEqual(self.board(s), before, "the page doesn't change while the feature is off")
        self.totw(public=False)
        s = self.snap()
        self.assertIsNone(s["totw"])
        self.assertEqual(self.board(s), before)
        self.assertEqual(s["by_slug"][TP.SLUGS["bob"]]["totw"], 0, "no wins count on the page while it isn't public")
        # on and public: the section is there
        self.totw(public=True)
        self.assertIn("Track of the week", self.board())
        # the leaderboard switched off: no section (the page itself is not shown then)
        self.on(board=False)
        self.assertIsNone(self.snap()["totw"])

    def test_leaders_with_a_page_keep_their_place(self):
        self.played(("Alice", 1), ("Bob", 1), ("Carol", 1))
        self.pages("Alice", "Carol")                         # Bob and Zed have no page
        self.on(board=True)
        self.totw(drop=[[self.wk, "Dave"]])
        self.running([("all", "Bob", 59000, "covet", 5), ("all", "Alice", 61000, "pessima", 6), ("all", "Zed", 60000, "covet", 7),
                      ("all", "Carol", 62000, "covet", 8), ("all", "Dave", 50000, "covet", 9)])
        tw = self.snap()["totw"]
        self.assertEqual((tw["track"], tw["map"], tw["ends"]), ("Ring", "utah", D.totw_ends(self.wk)))
        self.assertEqual(tw["boards"], [{"cls": "all", "name": "All cars", "rows": [
            {"place": 3, "name": "Alice", "time": "1:01.000", "car": "pessima", "slug": TP.SLUGS["alice"]}]}],
            "top 3 counted over everyone (Dave taken off by an admin), Bob and Zed left out")
        self.assertIsNone(tw["last"])
        page = self.board()
        self.assertIn('<a href="/player/%s"><bdi>Alice</bdi></a>' % TP.SLUGS["alice"], page)
        for name in ("Bob", "Zed", "Dave", "Carol"):
            self.assertNotIn(name, page)
        self.assertIn("Ends %s" % D.time.strftime("%Y-%m-%d", D.time.localtime(D.totw_ends(self.wk) - 1)), page)

    def test_last_week_and_a_pick_the_game_has_not_started(self):
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on(board=True)
        self.totw(track="hill")                              # picked; totw.tsv still has no board
        self.write("totwpast.tsv", TD.past_text([
            (TD.week_key(-14), "grid", "Old run", "gridmap_v2", "all", False, [("all", 1, "Alice", 60000, "covet", 250, 3)]),
            (TD.week_key(-7), "ring1", "Ring", "utah", "class", False,
             [("street", 1, "Bob", 60000, "covet", 250, 4), ("street", 2, "Zed", 61000, "covet", 100, 4),
              ("street", 3, "Alice", 62000, "covet", 50, 4), ("super", 0, "", 0, "", 0, 2)])]))
        tw = self.snap()["totw"]
        self.assertEqual((tw["track"], tw["map"], tw["boards"]), ("Hill sprint", "italy", []))
        self.assertEqual(tw["last"]["track"], "Ring")
        self.assertEqual([(b["cls"], b["few"], [(r["place"], r["name"]) for r in b["rows"]]) for b in tw["last"]["boards"]],
                         [("street", False, [(1, "Bob"), (3, "Alice")]), ("super", True, [])])
        page = self.board()
        self.assertIn("Last week", page)
        self.assertIn("Everyday cars", page)
        self.assertIn("Too few drivers for prizes.", page)
        self.assertNotIn("Old run", page, "only last week's winners")
        self.assertNotIn("Zed", page)
        # nothing this week and nothing last week: no section
        self.write("totwpast.tsv", TD.past_text([(TD.week_key(-14), "grid", "Old run", "gridmap_v2", "all", False,
                                                  [("all", 1, "Alice", 60000, "covet", 250, 3)])]))
        self.totw(week=TD.week_key(-7))
        self.assertIsNone(self.snap()["totw"])
        self.assertNotIn("Track of the week", self.board())

    def test_everything_is_escaped(self):
        evil = "<b>x"
        track = "<script>alert(1)</script>"
        self.played((evil, 1), ("Alice", 1))
        self.write("profiles.tsv", "%s\t%s\tevilb23456\ton\t%d\nalice\tAlice\t%s\ton\t%d\n"
                   % (evil.lower(), evil, D.now() - 100, TP.SLUGS["alice"], D.now() - 100))
        self.on(board=True)
        self.totw()
        self.write("totw.tsv", TD.totw_text([("all", evil, 61000, "<img src=x onerror=alert(1)>", 5)], week=self.wk, name=track))
        self.write("totwpast.tsv", TD.past_text([(TD.week_key(-7), "ring1", track, "utah", "all", False,
                                                  [("all", 1, evil, 60000, "<i>car", 250, 3)])]))
        page = self.board()
        low = page.lower()
        for bad in ("<script", "<img", "<b>x", "<i>"):
            self.assertNotIn(bad, low)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn('<a href="/player/evilb23456"><bdi>&lt;b&gt;x</bdi></a>', page)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
        self.assertIn("&lt;i&gt;car", page)

    def test_wins_on_the_player_page(self):
        kelvin = "\u212aevin"                       # "Kevin" with the Kelvin sign: another player to the plugin
        self.played(("Alice", 1), ("Kevin", 1))
        self.write("profiles.tsv", "alice\tAlice\t%s\ton\t%d\nkevin\tKevin\tkevin23456\ton\t%d\n"
                   % (TP.SLUGS["alice"], D.now() - 100, D.now() - 100))
        self.on()
        self.totw()
        self.write("totwpast.tsv", TD.past_text([
            (TD.week_key(-7), "ring1", "Ring", "utah", "all", False, [("all", 1, "Alice", 60000, "covet", 250, 3)]),
            (TD.week_key(-14), "ring1", "Ring", "utah", "all", False, [("all", 1, kelvin, 60000, "covet", 250, 3)]),
            (TD.week_key(-21), "ring1", "Ring", "utah", "all", False, [("all", 1, "Alice", 60000, "covet", 250, 3)]),
            (TD.week_key(-28), "ring1", "Ring", "utah", "all", True, [("all", 1, "Alice", 60000, "covet", 0, 3)])]))
        s = self.snap()
        alice, kevin = s["by_slug"][TP.SLUGS["alice"]], s["by_slug"]["kevin23456"]
        self.assertEqual((alice["totw"], kevin["totw"]), (2, 0), "a late week doesn't count; a look-alike lends nothing")
        # the real Kevin's own win still counts, whichever of the two spellings came first in the history
        self.write("totwpast.tsv", TD.past_text([
            (TD.week_key(-7), "ring1", "Ring", "utah", "all", False, [("all", 1, kelvin, 60000, "covet", 250, 3)]),
            (TD.week_key(-14), "ring1", "Ring", "utah", "all", False, [("all", 1, "Kevin", 60000, "covet", 250, 3)])]))
        D._PROFILE_CACHE.clear()
        self.assertEqual(self.snap()["by_slug"]["kevin23456"]["totw"], 1)
        self.assertIn("Track of the week wins: 2", D.render_player_page(alice, self.inst))
        self.assertNotIn("Track of the week wins", D.render_player_page(kevin, self.inst))
        self.assertIn("totw", D.PROFILE_CARD_KEYS)

    def test_public_texts(self):
        for k in ("Track of the week", "Ends {}", "Last week", "All cars", "Too few drivers for prizes.",
                  "Track of the week wins: {}", "Weekly winner", "Track master"):
            self.assertIn(k, D.PUBLIC_KEYS)


if __name__ == "__main__":
    unittest.main()
