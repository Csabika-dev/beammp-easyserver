"""1.26 polish, Games page (games.jsx): checks of the review (wave 2).

The browser's confirm()/prompt() are gone, every question is awaited (a forgotten await would turn a question into
"always yes"), and the fixes of the review stay in place."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dashboard", "ui", "src")


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


class GamesPolish(unittest.TestCase):
    def setUp(self):
        self.games = src("games.jsx")

    def test_no_browser_popups(self):
        self.assertIsNone(re.search(r"(?<![\w.])(confirm|prompt|alert)\(", self.games))

    def test_every_question_is_awaited(self):
        # each call of a dialog helper is awaited, returned, or is the helper's own definition
        for m in re.finditer(r"(?<![\w.])(ask|askText|askChoice|askDanger|amount|whichCar)\(", self.games):
            before = self.games[max(0, m.start() - 40):m.start()]
            ok = re.search(r"(await\s*|return\s+|=>\s*)$", before)      # never "if (ask(": that is always yes
            self.assertTrue(ok, "not awaited: ..." + self.games[m.start() - 60:m.end() + 40])
        # the definitions that hand the promise on are only these
        self.assertIn("const askDanger = (title, text, ok) => ask({ title, text, ok, danger: true });", self.games)
        self.assertIn('const amount = (p, title, ok) => askText({', self.games)

    def test_a_car_not_in_the_list_can_still_be_given_or_removed(self):
        players = self.games[self.games.index("function MoneyPlayers("):self.games.index("function Money({ canEdit })")]
        self.assertIn('[OTHER, "Another car - type its model name"]', players)
        self.assertIn("if (v !== OTHER) return v;", players)
        # the sentinel can never be a model name (JBM_RE: letters, digits, _ . -)
        self.assertIn('const OTHER = "*other";', players)
        self.assertIn('op({ action: "uncar", name: p.name, model: v })', players)
        self.assertIn('op({ action: "car", name: p.name, model: v })', players)

    def test_credits_box_uses_the_server_limit(self):
        self.assertIn("max: amountMax", self.games)
        self.assertIn("d.limits.amount[1]", self.games)

    def test_one_wording_for_cant_be_undone(self):
        self.assertNotIn("This cannot be undone.", self.games)

    def test_quick_search_finds_a_card_drawn_later(self):
        later = self.games[self.games.index("function Later("):self.games.index("/* ======")]
        self.assertIn('querySelector("[data-place].found")', later)
        self.assertIn("revealIn(el);", later)

    def test_bounty_limits_say_credits(self):
        self.assertIn('["min", "Least bounty (credits)"], ["max", "Most bounty (credits)"]', self.games)


if __name__ == "__main__":
    unittest.main()
