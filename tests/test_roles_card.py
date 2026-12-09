"""Discord role rewards (1.23.0), work package 4 "rewards-card": the owner's card in Settings (DiscordRewards in
settings-cards.jsx), its place in settings.jsx and the quick search, every text of the design's section 8.2 used as
written (and found by tools/i18n.py for translation), the built page, and the "status" the GET gives the card's pill.
No Discord call: the view tests use the fake Discord of test_roles_worker on 127.0.0.1 and make no call at all."""
import importlib
import os
import re
import sys
import unittest

import harness
from harness import D
from test_roles_worker import BADGE, GID, Base

UI = os.path.join(harness.ROOT, "dashboard", "ui", "src")

# Section 8.2 of the design, as written ({0}, {1} ... are the filled-in values: ${...} in the page, {} for i18n)
TEXTS = [
    "Discord role rewards", "Off", "On", "Needs a permission", "Bot is off", "Problem",
    "Give a role in your Discord to the players who earned it: the last champion, last month's season winners, everyone with a badge, or the top players. The bot also takes the role back when the reason ends.",
    "Only players who linked their Discord get roles: they type /discord in the game, then /link with the code in your Discord. The bot never creates or deletes roles, never gives a role with powerful permissions, and only takes back roles it gave itself.",
    "Privacy: the dashboard keeps a list of which reward role it gave to which Discord account (account numbers and BeamMP names, on this computer only). Nothing is sent anywhere except to your Discord.",
    "Set up the Discord bot above first. The role list comes from your Discord.",
    "The bot can't change roles yet. In Discord:",
    "Open Server Settings → Roles.",
    "Click the bot's role (it has the bot's name) → Permissions → turn on Manage Roles → Save Changes.",
    "Drag the bot's role above every role you want to give as a reward → Save.",
    "Press Check again.", "Check again", "Add the bot again with Manage Roles",
    "Use plain roles made for rewards (a name and a colour). A role that opens a private channel is fine; a role with moderator permissions is refused.",
    "What", "Last championship or tournament winner", "Last season's winners", "Everyone with a badge", "Top players of a leaderboard",
    "Badge", "Category", "Every category", "Leaderboard", "Top places", "Server", "Role", "- pick a role -", "Remove", "Add a reward",
    "Pick badges that are hard to fake, like Trophy winner or Season champion. Lap times and speeds come from the players' own games.",
    "Leaderboards are counted again every 6 hours.",
    "Changes a minute", "Discord allows only a few role changes at a time. Many changes are spread over several minutes.",
    "Given: {0} roles to {1} people. Waiting: {2}.",
    "Save", "Preview", "Turn on", "Turn off and take back roles", "Turn off and keep roles",
    # 1.26: asked in the dashboard's own dialog: a title and a text
    "Take back the roles the bot gave?", "This happens over the next minutes.",
    "Turn off and keep the roles?", "The bot forgets which roles it gave and never takes them back.",
    "Preview: nothing changes in Discord until you turn it on.",
    "{0} roles to give, {1} to take back. About {2} minutes.",
    "Change", "Reward", "Player", "Discord", "give", "take back", "keep", "leave alone",
    "{0} players earned \"{1}\" but didn't link their Discord.",
    "Nothing to change right now.",
    "This server was deleted. Remove the reward.",
    "More than 300 linked players have this. Pick a rarer badge.",
    "Moving to another computer: set this up again there. Roles given here stay in Discord.",
    "Reward roles need no permissions. If a role is refused for its permissions, open it in Discord → Permissions and turn every permission off.",
    "{0} roles can't be taken back right now: {1}",
    "Role names come from your Discord.",
]


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


def card():
    """The DiscordRewards card and its preview pop-up (from the role rewards comment to the next card)."""
    s = src("settings-cards.jsx")
    a = s.index("/* ---------------- Discord role rewards")
    return s[a:s.index("/* ---------------- Telegram, Slack & other apps */", a)]


class CardSource(unittest.TestCase):
    def test_every_text_is_used_as_written(self):
        c = card()
        for t in TEXTS:
            pat = re.escape(t)
            pat = re.sub(r"\\\{\d\\\}", r"\\$\\{[^}]+\\}", pat)       # {0} -> ${...}
            self.assertRegex(c, pat, t)

    def test_texts_are_found_for_translation(self):
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        try:
            i18n = importlib.import_module("i18n")
        finally:
            sys.path.pop(0)
        keys = {x.strip() for x in i18n.keys}
        # one-word lower-case texts look like code to the tool: it never finds those anywhere ("give", "keep")
        for t in TEXTS:
            if re.fullmatch(r"[a-z]+", t):
                continue
            k = re.sub(r"\{\d\}", "{}", t)
            self.assertIn(k, keys, k)

    def test_owner_only_and_after_the_bot_card(self):
        s = src("settings.jsx")
        self.assertIn("{lv >= 1 && owner && <DiscordRewards />}", s)
        self.assertLess(s.index("<DiscordBot />"), s.index("<DiscordRewards />"))
        self.assertIn('owner = SESSION.role === "owner" || !SESSION.role', s)
        self.assertIn("DiscordRewards", s.split("\n")[6])            # the import line
        self.assertIn('["settings", "Discord role rewards", "discord role reward badge champion season top"]',
                      src("search-places.js"))

    def test_buttons_send_what_the_routes_need(self):
        c = card()
        self.assertIn('send({ action: "on", seen: pv.hash })', c)          # Turn on sends the preview's hash
        self.assertIn('send({ action: "off", take_back: take })', c)
        self.assertIn('send({ action: "check" })', c)
        self.assertIn('action: "save", rewards: rows.map(rwOut), per_min: Number(perMin)', c)
        self.assertIn('L.api("/api/discordroles/preview")', c)
        # both "off" buttons ask first; nothing is sent when the answer is no
        self.assertRegex(c, r"if \(!\(await ask\(take \? \{ title: \"Take back the roles")
        # the permission steps show while the bot can't change roles (missing or not checked yet)
        self.assertIn('d.perm !== "ok" && <div className="issue warning">', c)
        # the "Turn on" button of the pop-up only when it was opened for turning on, and not while already on
        self.assertIn("canOn={pv.on && !d.on}", c)
        # unsaved changes are never previewed while on (Preview would show the saved rewards)
        self.assertIn("disabled={busy || (d.on && dirty)}", c)

    def test_check_again_keeps_unsaved_edits(self):
        c = card()
        self.assertIn("keep.current = true; return send({ action: \"check\" })", c)
        self.assertIn("if (keep.current) { keep.current = false; return; }", c)

    def test_names_from_discord_are_text_only(self):
        c = card()
        self.assertNotIn("dangerouslySetInnerHTML", c)
        self.assertNotIn("innerHTML", c)
        # role names, player names and Discord user names are never translated
        for frag in ("<td data-notr>{x.role}</td>", "<td data-notr>{x.name}</td>", "<td data-notr>{x.user}</td>",
                     "value={r.role} data-notr"):
            self.assertIn(frag, c)

    def test_page_is_built(self):
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for t in ("Turn off and keep roles", "/api/discordroles/preview", "Add the bot again with Manage Roles",
                  "Role names come from your Discord."):
            self.assertIn(t, page, "run: cd dashboard/ui && node build.mjs")


class CardStatus(Base):
    """The GET's "status" (the card's pill): the worker's state, "" while unused, never a Discord call."""

    def view(self):
        r = D.rw_view(self.bot)
        self.assertEqual(self.api.calls, [])
        return r

    def test_unused(self):
        r = self.view()
        self.assertEqual((r["status"], r["note"]), ("", ""))

    def test_bot_off(self):
        self.bot.state = "connecting"
        self.assertEqual(self.view()["status"], "botoff")

    def test_states_when_on(self):
        D.rw_save_cfg({"on": True, "per_min": 10, "gid": GID, "rewards": [dict(BADGE)]})
        self.assertEqual(self.view()["status"], "ok")
        self.bot.rw_waiting = 3
        r = self.view()
        self.assertEqual((r["status"], r["note"]), ("waiting", "3 changes waiting (at most 10 a minute)."))
        self.bot.rw_full = True
        self.assertEqual(self.view()["status"], "full")
        self.bot.rw_state, self.bot.rw_err = "error", "HTTP 500"
        self.assertEqual(self.view()["status"], "error")
        self.bot.rw_state = "perm"
        r = self.view()
        self.assertEqual((r["status"], r["perm"]), ("perm", "missing"))

    def test_other_guild(self):
        D.rw_save_cfg({"on": True, "per_min": 10, "gid": "100000000000000009", "rewards": [dict(BADGE)]})
        self.assertEqual(self.view()["status"], "other_guild")

    def test_no_token_in_the_answer(self):
        D.rw_save_cfg({"on": True, "per_min": 10, "gid": GID, "rewards": [dict(BADGE)]})
        self.assertNotIn(D.APP.secrets.get("DISCORD_BOT_TOKEN"), repr(self.view()))


if __name__ == "__main__":
    unittest.main()
