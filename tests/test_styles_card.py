"""Server styles (1.23.0), work package 4: the Server styles card (dashboard/ui/src/serverstyles.jsx, built into
webui.html), its place on the Config page, "Open this pack" (openPackLater in modpacks.jsx) and the search entry.
The card sends what the routes read and reads what they send. Source checks only: Windows and Linux."""
import importlib
import json
import os
import re
import sys
import unittest

import harness
from harness import D

ROOT = harness.ROOT
UI = os.path.join(ROOT, "dashboard", "ui")


def src(name):
    with open(os.path.join(UI, "src", name), encoding="utf-8") as f:
        return f.read()


def i18n():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    return importlib.import_module("i18n")


# Every UI string of spec section 5.1, as the translation tool lists it ({} for each filled-in part).
U = [
    "Server styles",
    "One click sets up a whole server: games, lap boards, credits, vehicle rules, chat messages and a weekly event. You see every change first, and you can undo it for 24 hours. Nothing is downloaded unless you open a pack and tick mods yourself.",
    "Last applied: {}, {} by {}.", "Undo", "Games: {}", "Weekly event: {}, {} at {} ({})", "Suggests: {}", "Preview",
    "What {} changes on this server",
    "Games", "Lap times and car classes", "Credits and challenges", "Vehicle rules", "Cars & chat", "Moderation",
    "Chat messages", "Weekly event",
    "Turn on {}", "Turn off {} (doesn't fit this style)", "Turn on lap times", "Turn on lap boards per car class",
    "Start a league called {}", "Turn on credits", "Turn on daily and weekly challenges", 'Use the vehicle rules "{}"',
    "Turn on race countdowns (/countdown)", "Turn on chat tags (/tag)", "Turn on /top", "Remove cars that stand still (AFK)",
    "AFK time: {} minutes", "Clear abandoned cars every {} hours", "Add chat tags: {}", "Turn on anti-spam",
    'Welcome message: "{}"', 'Replace your welcome message with: "{}"', "Add announcements:", "Turn on announcements",
    'Add the event "{}": {} at {}, {} minutes on {}', 'Add a timed message: "{}"',
    "Races", "Cops and robbers", "Speed traps", "Badges", "Season leaderboards", "Championship", "Drift points",
    "Infection", "Demolition derby", "King of the hill", "Hide and seek",
    "Now: {}",           # spec U18 says "now: {value}"; the tool skips a text that starts "word:" in lower case
    "You changed this yourself, so it starts unticked.", "Suggestion: tick it if you want it.",
    "There's already an event with this name.", "Already full (at most {}).", "Your role can't add events.",
    "A championship is already on, so it stays as it is.", 'It overlaps your event "{}", so it is added switched off.',
    "There's no race track on {} yet, so the race steps are left out. Make one with /track in the game, then add race steps under Events.",
    "Players will earn credits, but no car has a price yet. Set prices under Games → Credits and garage.",
    "These chat lines are in English. Your game chat is set to another language: you can edit them after applying.",
    "Suggested packs (nothing is downloaded now)", "You have {} of {}",
    "Applying this replaces the undo of {}: only the newest style can be undone.", "Open this pack",
    "Apply {} changes", "Apply 1 change",
    "Undo {}?", "Settings it changed go back, and the event, messages and tags it added are removed. Things you changed since stay as they are. Mods you added from packs stay on the server, and credits players earned are kept.",
    "Cancel",
    "For a whole server with games, credits and a weekly event, use Server styles at the top of this page.",
    "Done. Want the cars and maps too? Open a pack, tick the mods you want, and your server downloads them from beamng.com.",
    "This pack isn't in the list any more.", "Couldn't check this event. Make it under Events instead.",
    "At the start the server switches to {} and restarts, so players rejoin. At the end it switches back the same way.",
    "Some cars have a price. With credits on, players must buy them before they can drive them.",
    "It is announced in the game and, if you set up a Discord webhook, in Discord, {} minutes before it starts.",
    "A championship is paused. Turn it back on or end it under Games first.",
]


class Card(unittest.TestCase):
    def setUp(self):
        self.card = src("serverstyles.jsx")

    def test_every_ui_string_is_found_for_translation(self):
        keys = i18n().keys
        with open(os.path.join(ROOT, "dashboard", "styles.json"), encoding="utf-8") as f:
            shipped = json.load(f)["styles"]
        names = [s["name"] for s in shipped] + [s["about"] for s in shipped]
        missing = [k for k in U + names if k not in keys]
        self.assertEqual(missing, [])

    def test_names_of_the_shipped_styles_match_the_file(self):
        """The card's own (translatable) name and about of each shipped style are the file's text, so the page
        says what the file applies."""
        part = self.card[self.card.index("export const STYLE_NAMES = {"):]
        part = part[:part.index("};")]
        got = {m[0]: [m[1], m[2]] for m in re.findall(r'"([a-z0-9-]+)": \["([^"]+)", "([^"]+)"\]', part)}
        shipped = D.load_styles()["styles"]
        self.assertEqual(got, {s["id"]: [s["name"], s["about"]] for s in shipped})

    def test_game_names_cover_every_switch(self):
        part = self.card[self.card.index("export const STYLE_GAMES = {"):]
        part = part[:part.index("};")]
        self.assertEqual(set(re.findall(r'(\w+): "', part)), set(D.GAME_SWITCHES))

    def test_every_line_and_reason_has_a_text(self):
        for lid in ("laps.on", "classes.on", "champ.on", "money.on", "chal.on", "veh.preset", "extras.countdown",
                    "extras.tag", "extras.top", "extras.afk", "extras.afk_minutes", "extras.every", "extras.tags",
                    "mod.spam", "msg.welcome", "msg.add", "msg.announce", "event.add", "timed.add"):
            self.assertIn('case "%s":' % lid, self.card, lid)
        self.assertIn('l.id.startsWith("games.")', self.card)
        for why in ("custom", "suggest", "full", "exists", "role", "overlap", "champ_running", "champ_paused", "prices",
                    "no_track", "no_prices", "bad_event"):
            self.assertIn('case "%s":' % why, self.card, why)
        self.assertIn("p.missing", self.card)            # missing_pack: said on the pack row
        groups = re.findall(r'\["(\w+)", "', self.card[self.card.index("const GROUPS = ["):self.card.index("const STEP_NAMES")])
        self.assertEqual(groups, ["games", "laps", "economy", "vehicles", "extras", "moderation", "chat", "roleplay", "tools",
                                  "event"])      # roleplay and the in-game tools: 1.25.0

    def test_requests_match_the_routes(self):
        """Apply sends the ticked line ids (never a skip list), the token and the id; undo sends the apply's t."""
        self.assertIn('L.api("/api/styles/apply", { json: { id: p.id, plan: p.plan, ids } })', self.card)
        self.assertIn('L.api("/api/styles/undo", { json: { t: last.t } })', self.card)
        self.assertIn('"/api/styles/preview?id=" + encodeURIComponent(id)', self.card)
        self.assertIn('useLoad("/api/styles")', self.card)
        self.assertIsNone(re.search(r"\bskip\s*[:,}]", self.card))
        self.assertIn("if (e.status === 409) load();", self.card)       # S3: the preview is loaded again
        for name in ("get_styles", "get_styles_preview", "post_styles_apply", "post_styles_undo"):
            self.assertTrue(callable(getattr(D.Handler, name, None)), name)

    def test_data_file_texts_are_never_html_and_not_translated(self):
        self.assertNotIn("innerHTML", self.card)
        self.assertNotIn("dangerouslySetInnerHTML", self.card)
        self.assertIn("const Notr = ({ children }) => <span data-notr>{children}</span>;", self.card)
        for frag in ("<ul className=\"small muted\" data-notr", "<div className=\"muted\" data-notr>{i.text}</div>",
                     "<Notr>{s.name}</Notr>", "<Notr>{s.about}</Notr>"):
            self.assertIn(frag, self.card, frag)

    def test_open_this_pack(self):
        packs = src("modpacks.jsx")
        self.assertIn("export function openPackLater(id)", packs)
        self.assertIn("const id = PACK_LATER; PACK_LATER = null;", packs)
        self.assertIn("openPackLater(id); L.bridge.show(\"mods\");", self.card)
        # only the pack opens: the mount effect sets nothing ticked
        mount = packs[packs.index("const id = PACK_LATER;"):]
        mount = mount[:mount.index("}, []);")]
        self.assertNotIn("setTicked", mount)


class Page(unittest.TestCase):
    def test_card_is_first_on_the_config_page(self):
        cfg = src("config.jsx")
        self.assertIn('import { ServerStyles } from "./serverstyles.jsx";', cfg)
        # 1.26: the first card of the first group ("One-click setups"), before templates and presets
        self.assertIn('<Group title="One-click setups" />\n      <ServerStyles reloadPage={reloadPage} />\n      <Templates reloadPage={reloadPage} />', cfg)
        self.assertLess(cfg.index("<ServerStyles reloadPage"), cfg.index("<WhoCanJoin />"))
        tpl = cfg[cfg.index("function Templates("):cfg.index("function Rotation(")]
        self.assertIn("For a whole server with games, credits and a weekly event, use Server styles at the top of this page.", tpl)

    def test_not_prefetched(self):
        """Moderators would get a 403 there."""
        app = src("app.jsx")
        pre = app[app.index("const PREFETCH = ["):]
        self.assertNotIn("/api/styles", pre[:pre.index("];")])

    def test_search(self):
        self.assertIn('["config", "Server styles", "style drift night race league cruise roleplay derby one click setup weekly event"],',
                      src("search-places.js"))

    def test_page_is_built(self):
        with open(os.path.join(ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("/api/styles/apply", "/api/styles/undo", "/api/styles/preview?id=", "Open this pack",
                     "Suggested packs (nothing is downloaded now)", "use Server styles at the top of this page."):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


class EmittedLines(unittest.TestCase):
    """What the server really sends (style_plan on a fresh server, with and without a track and an events role) is
    all handled by the card: a line id or a reason it has no text for would show a raw id on the page."""
    @classmethod
    def setUpClass(cls):
        import test_styles_apply as A
        cls.A = A
        harness.start()
        A.make_server()

    @classmethod
    def tearDownClass(cls):
        cls.A.drop_server()
        D.use_server("main")

    def test_every_emitted_line_and_reason_has_a_card_text(self):
        A = self.A
        card = src("serverstyles.jsx")
        seen_ids, seen_why = set(), set()
        for track in (False, True):
            for may in (True, False):
                for sid in A.IDS:
                    A.reset_server()
                    D.use_server(A.SRV)
                    if track:
                        A.a_track("Ring", "hirochi_raceway")
                    for l in A.plan(sid, may):
                        seen_ids.add(l["id"])
                        if l["why"]:
                            seen_why.add(l["why"])
        for lid in seen_ids:
            if lid.startswith("games."):
                self.assertIn('l.id.startsWith("games.")', card)
            elif lid.startswith("info."):
                continue
            else:
                self.assertIn('case "%s":' % lid, card, lid)
        for why in seen_why:
            self.assertIn('case "%s":' % why, card, why)
        self.assertTrue({"event.add", "timed.add", "champ.on", "money.on"} <= seen_ids)


if __name__ == "__main__":
    unittest.main()
