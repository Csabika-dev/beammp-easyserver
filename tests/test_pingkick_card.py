"""High-ping kick (1.27), the card, the Players page ping and the profile line: the UI source and the built
dashboard/webui.html carry every text, the card sits right after AFK kick, every role sees it, the save posts every
field and asks before turning it on, the Players page shows each ping (warning colour over the limit), the quick
search finds the card, and a pingkick event is plain information in the player's profile.
(The routes are tested in test_pingkick.py.)"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# (wave 2b) the two honest limits: only moving cars are judged, and BeamMP gives no ping above 800 ms
# (1.27 security fix N1, the check of the fixes) the card said "A player who stands still or has tabbed out is never
# dropped". The plugin judges every moving car (G.ping.look: car.moving), also the car of a player who has tabbed
# out: pushed by someone, rolling downhill. Only a car that stands still is safe, so only that is promised.
LIMITS = ("Only moving cars are judged, and the seconds you pick count only while the car drives. A player whose car "
          "stands still is never dropped. BeamMP reports no ping above 800 ms, so a player with a line that "
          "bad looks fine to this check while it lasts.")
TABBED_OUT_PROMISE = "tabbed out is never dropped"

# (1.27 security fix N1) another player can slow a victim's game, and the number holds one frame time of the
# player's own game (wave2b-ping-facts.md): the card must not promise that nobody can use this against another player
HONEST = ("Someone with a changed game can fake a low ping and stay. The number comes from the player's own game and "
          "connection, so a very slow game also looks like high ping.")
OVER_PROMISE = "Nobody can use this to drop another player."

CARD_TEXTS = [
    "High-ping kick", "On · ${d.limit} ms",
    "Players whose ping stays too high get a warning in the chat, then leave the server, so their jumpy cars don't "
    "spoil the drive for everyone else. It's not a ban: they can join again right away. Works right away, no restart.",
    "The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once.",
    "Kicks were paused recently because many players had high ping at the same time. That usually means this "
    "server's internet is the problem, not theirs. See the Health page.",
    "Drop players whose ping stays too high", "Off by default. They get a warning in the chat first.",
    "Ping limit (ms)", "150 to 700 ms. Most players on the same continent have under 150 ms.",
    "For how long (seconds)",
    "The ping must stay over the limit this long before each warning. One short jump never counts. 30 to 300 seconds.",
    "Warnings before the kick", "Each warning comes after another stretch of high ping.",
    "Keep people with a reserved place",
    "Everyone with a reserved place under Config → Reserved places is never dropped. In-game admins are never "
    "dropped either.",
    "Reserved places are off right now, so only the in-game admins are kept.",
    "Send an alert when someone is dropped",
    "Uses the \\\"Moderation\\\" switch under Settings → Notify me about. Every drop is in the activity log either way.",
    "Nobody was dropped in the last 7 days.", "Dropped 1 player in the last 7 days.",
    "Dropped ${n} players in the last 7 days.",
    "With these settings a player with high ping is dropped after about 1 minute: 1 warning, then the kick.",
    "With these settings a player with high ping is dropped after about ${mins} minutes: 1 warning, then the kick.",
    "With these settings a player with high ping is dropped after about ${mins} minutes: ${wv} warnings, then the kick.",
    "The ping is the one players see in BeamMP's own player list. A player without a car has no ping, so they are "
    "never dropped by this.",
    LIMITS,
    "Nothing is measured in the first 2 minutes after joining: loading the map and the first car makes the ping jump.",
    "Players in a race, cops and robbers, a party game, a delivery job or a police stop are not dropped while it runs. "
    "Their ping is measured again after it.",
    "If many players have high ping at the same time, nobody is dropped: that is the server's internet, not theirs. "
    "With only 1 or 2 players online this can't be told apart.",
    HONEST,
    "Drop players whose ping stays over ${limit} ms?",
    "• They get 1 warning in the chat first\\n• In-game admins are never dropped\\n• It's not a ban - they can join again right away",
    "• They get ${wn} warnings in the chat first\\n• In-game admins are never dropped\\n• It's not a ban - they can join again right away",
]


def card():
    src = read("dashboard", "ui", "src", "config.jsx")
    return src[src.index("function PingKick()"):src.index("/* ---------------- cars & chat")]


def head(t):
    """The part of a text before its first ${...}, as the build writes it."""
    return re.split(r"\$\{", t.replace('\\"', '"'))[0].replace("\\n", "\n").split("\n")[0]


class PingCardSource(unittest.TestCase):
    def test_source_has_every_text(self):
        src = card()
        for t in CARD_TEXTS:
            self.assertIn(t, src, t)

    def test_placed_right_after_afk_kick_for_every_role(self):
        src = read("dashboard", "ui", "src", "config.jsx")
        self.assertRegex(src, r"<AfkKick />\{/\* AFK kick \(1\.24\) \*/\}\s*<PingKick />\{/\* high-ping kick \(1\.27\) \*/\}"
                              r"\s*<Group title=\"Cars\" />")
        self.assertEqual(src.count('useLoad("/api/pingkick")'), 1)
        self.assertNotIn("canModerate", card())          # viewers see it too (no names in it)
        self.assertLess(src.index("function AfkKick()"), src.index("function PingKick()"))

    def test_save_posts_every_field_and_confirms_turning_on(self):
        body = card()
        self.assertIn('post("/api/pingkick", { on, limit, secs: sec, warns: wn, reserved: chk("ping_res"), alert: chk("ping_alert") }', body)
        self.assertIn("if (on && !d.on && !(await ask({ title: `Drop players whose ping stays over ${limit} ms?`,", body)
        self.assertIn('ok: "Turn it on", danger: true }))) return;', body)
        self.assertNotIn("confirm(", body)
        for i in ("ping_on", "ping_limit", "ping_secs", "ping_warns", "ping_res", "ping_alert"):
            self.assertIn('id="%s"' % i, body)
        self.assertIn("min={150} max={700} step={10}", body)     # BeamMP reports no ping above 800 ms
        self.assertNotIn("1000", body)
        self.assertIn("min={30} max={300} step={10}", body)
        self.assertIn('<option value="1">1</option><option value="2">2</option><option value="3">3</option>', body)
        self.assertIn("{!d.plugin && <Warn>", body)
        self.assertIn("{d.on && d.server_lag && <Warn>", body)
        self.assertIn("{!d.reserved_on && <>", body)
        # the sum: (warnings + 1) x seconds / 60, rounded up
        self.assertIn("const mins = Math.ceil((wv + 1) * sv / 60);", body)
        self.assertNotIn("wait", re.sub(r"Wait|await", "", body).lower().replace("waits", ""),
                         "no field for the wait after joining (fixed 120 s)")

    def test_the_limits_are_said_where_the_card_explains_how_it_works(self):
        body = card()
        more = body[body.index("<More>"):body.index("</More>")]
        self.assertEqual(more.count(LIMITS), 1)
        self.assertEqual(body.count(LIMITS), 1)

    def test_the_card_does_not_promise_that_a_tabbed_out_player_stays(self):
        # N1: true only for a car that stands still. The plugin has no other test than "the car moves".
        self.assertNotIn(TABBED_OUT_PROMISE, card())
        self.assertNotIn("tabbed", card().lower())
        lua = read("dashboard", "EasyServerStats", "main.lua")
        look = lua[lua.index("function G.ping.look(now)"):lua.index("G.prev.pingTick = esGameTick")]
        self.assertIn("if car.moving and (mlow[car.pid] == nil or car.ping < mlow[car.pid]) then mlow[car.pid] = car.ping end", look)
        self.assertIn("elseif now - p.join >= P.GRACE and mlow[pid] then judge[#judge + 1] = pid", look)
        self.assertIn("win[#win + 1] = { t = now, ms = mlow[pid] }", look)      # the only place a sample goes in
        self.assertEqual(look.count("win[#win + 1] = {"), 1)

    def test_the_card_does_not_promise_that_nobody_can_drop_another_player(self):
        body = card()
        more = body[body.index("<More>"):body.index("</More>")]
        self.assertEqual(more.count(HONEST), 1)
        self.assertNotIn(OVER_PROMISE, body)
        for f in ("README.md", "CHANGELOG.md", os.path.join("site", "src", "lang", "en.js")):
            text = read(f)
            self.assertNotIn(OVER_PROMISE, text, f)
            self.assertNotIn("nobody can use it to drop another player", text, f)

    def test_players_page_shows_the_ping(self):
        src = read("dashboard", "ui", "src", "players.jsx")
        self.assertIn("<Who name={n} /><PingTag ms={(bn.pings || {})[n]} limit={bn.ping_limit} />", src)
        tag = src[src.index("function PingTag("):src.index("function Moderation(")]
        self.assertIn('if (typeof ms !== "number") return null;', tag)     # no car: nothing shown
        self.assertIn('const over = typeof limit === "number" && ms > limit;', tag)
        # the warning colour for text (--warn-ink, readable in light and dark), not --warning (a yellow fill colour)
        self.assertIn('color: "var(--warn-ink)"', tag)
        self.assertNotIn("var(--warning)", tag)
        self.assertIn("\"Over this server's ping limit\"", tag)
        self.assertIn("`${ms} ms`", tag)

    def test_quick_search_entry(self):
        sp = read("dashboard", "ui", "src", "search-places.js")
        self.assertIn('["config", "High-ping kick", "ping lag latency kick drop slow connection"],', sp)
        self.assertLess(sp.index('"AFK kick"'), sp.index('"High-ping kick"'))

    def test_profile_line_is_plain_information(self):
        ex = read("dashboard", "ui", "src", "extras.jsx")
        self.assertIn('case "pingkick": return `Left the server because of high ping (about ${h.ms} ms, limit ${h.limit} ms)`;', ex)
        kind = ex[ex.index("const evKind"):ex.index("export function ProfileHost")]
        self.assertNotIn("pingkick", kind)                # in none of the red/amber lists: shown as info

    def test_no_horizontal_overflow_styles_in_the_card(self):
        self.assertNotRegex(card(), r"[^x-]width: ?\d{3,}")


class PingCardBuilt(unittest.TestCase):
    """The built page (dashboard/webui.html, made by node build.mjs in dashboard/ui) has the new texts."""

    def test_build_has_every_text(self):
        built = read("dashboard", "webui.html")
        for t in CARD_TEXTS + ["Over this server's ping limit", "Left the server because of high ping (about "]:
            h = head(t)
            self.assertTrue(h in built or h.replace('"', '\\"') in built or h.replace("'", "\\'") in built, t)

    def test_build_has_the_route_and_the_search_entry(self):
        built = read("dashboard", "webui.html")
        self.assertTrue("/api/pingkick" in built)
        self.assertTrue("ping lag latency kick drop slow connection" in built)


if __name__ == "__main__":
    unittest.main()
