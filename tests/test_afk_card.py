"""AFK kick (1.24), the card and the profile line: the UI source and the built dashboard/webui.html carry every text,
the card sits between Moderation and Cars & chat, every role sees it, and an afkkick event is plain information in
the player's profile. (The routes are tested in test_afk.py; the card was also looked at by hand with sample data.)"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


CARD_TEXTS = [
    "AFK kick", "On · ${d.minutes} min, when full", "On · ${d.minutes} min",
    "Players who don't move their car and don't chat for a while get a warning in the chat, then leave the server, so the "
    "places on a full server go to people who want to play. It's not a ban: they can join again right away. Works right "
    "away, no restart.",
    "The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once.",
    "AFK kick waits for a full server, but this BeamMP-Server doesn't tell the plugin its player limit, so nobody is "
    "dropped. Choose \\\"Always\\\" or update BeamMP-Server on the Updates page.",
    "Drop players who are away", "Off by default. They get a warning in the chat 1 minute before.",
    "Away for (minutes)", "No car movement and no chat for this long. 3 to 60 minutes.",
    "When", "Only when the server is full", "Always",
    "Only while all ${d.max} places are taken, so a new player can get in. On a server with free places nobody is dropped.",
    "Also when there are free places. Then away players don't keep the computer awake or hold up a restart that waits "
    "for an empty server.",
    "Keep people with a reserved place",
    "Everyone who has a reserved place under Config → Reserved places (friends, your team, a Discord role) is never "
    "dropped. In-game admins are never dropped either.",
    "Reserved places are off right now, so only the in-game admins are kept.",
    "Send an alert when someone is dropped",
    "Uses the \\\"Moderation\\\" switch under Settings → Notify me about. Every drop is in the activity log either way.",
    "Players in a race, cops and robbers, a party game or a delivery job are never dropped while it runs. A player with "
    "no car counts as away too, unless they chat.",
    "Not the same as \\\"Remove abandoned cars\\\" under Cars & chat, which only removes the car.",
    "Someone with a cheat or a changed game can fake movement and stay. Nobody can use this to drop another player.",
    "Nobody was dropped in the last 7 days.", "Dropped 1 player in the last 7 days.",
    "Dropped ${n} players in the last 7 days.",
]


def card():
    src = read("dashboard", "ui", "src", "config.jsx")
    return src[src.index("function AfkKick()"):src.index("/* ---------------- cars & chat")]


class AfkCard(unittest.TestCase):
    def test_source_and_build_have_every_text(self):
        src, built = card(), read("dashboard", "webui.html")
        for t in CARD_TEXTS:
            self.assertIn(t, src, t)
            plain = t.replace('\\"', '"')
            # the build may write a "..." string with the quotes escaped, or as a template literal
            js = plain.replace("${d.minutes}", "${").replace("${d.max}", "${").replace("${n}", "${")
            head = js.split("${")[0]
            self.assertTrue(head in built or head.replace('"', '\\"') in built, t)

    def test_placed_between_moderation_and_cars_chat_for_every_role(self):
        src = read("dashboard", "ui", "src", "config.jsx")
        # 1.26: the cards are in groups; AFK kick ends "Rules and moderation", Cars & chat starts "Cars"
        # 1.27: High-ping kick sits right after AFK kick
        self.assertRegex(src, r"<Moderation />\s*<AfkKick />\{/\* AFK kick \(1\.24\) \*/\}\s*<PingKick />\{/\* high-ping kick \(1\.27\) \*/\}"
                              r"\s*<Group title=\"Cars\" />\s*<CarsChat />")
        self.assertEqual(src.count('useLoad("/api/afk")'), 1)
        self.assertNotIn("canModerate", card())          # viewers see it too (no names in it)

    def test_save_posts_every_field_and_confirms_turning_on(self):
        body = card()
        self.assertIn('post("/api/afk", { on, minutes: m, when: wh, reserved: chk("afk_res"), alert: chk("afk_alert") }', body)
        # 1.26: the dashboard's own dialog, red (it drops players), with the same three lines
        self.assertIn('if (on && !d.on && !(await ask({ title: wh === "full" ? `Drop players who are away for ${m} minutes while the server is full?` '
                      ': `Drop players who are away for ${m} minutes?`,', body)
        self.assertIn('text: "• They get a warning in the chat 1 minute before\\n• In-game admins are never dropped\\n'
                      '• It\'s not a ban - they can join again right away", ok: "Turn it on", danger: true }))) return;', body)
        self.assertNotIn("confirm(", body)
        for i in ("afk_on", "afk_min", "afk_when", "afk_res", "afk_alert"):
            self.assertIn('id="%s"' % i, body)
        self.assertIn("min={3} max={60}", body)
        # the help under "When" follows the select, the warnings follow the answer
        self.assertIn("onChange={e => setWhen(e.target.value)}", body)
        self.assertIn('w === "full" ?', body)
        self.assertIn("{!d.plugin && <Warn>", body)
        self.assertIn("{d.on && d.no_limit && <Warn>", body)
        self.assertIn("{!d.reserved_on && <>", body)

    def test_profile_line_is_plain_information(self):
        ex = read("dashboard", "ui", "src", "extras.jsx")
        self.assertIn('case "afkkick": return `Left the server after ${h.mins} minutes away (AFK kick)`;', ex)
        kind = ex[ex.index("const evKind"):ex.index("export function ProfileHost")]
        self.assertNotIn("afkkick", kind)                 # in none of the red/amber lists: shown as info
        self.assertIn("minutes away (AFK kick)", read("dashboard", "webui.html"))

    def test_no_horizontal_overflow_styles_in_the_card(self):
        self.assertNotRegex(card(), r"[^x-]width: ?\d{3,}")


if __name__ == "__main__":
    unittest.main()
