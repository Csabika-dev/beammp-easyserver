"""Tests for the log rules that belong to a game (M1 step B3, R7).

The Logs page ("hints"), the log explainer page and the box "what does this line mean" ask the GAME of the selected
server for the meaning of a line: GameAdapter.explain_line. BeamMP's answer is the old function explain_line of the
module, looked up when it is asked (the tests replace it). A server of a game that is registered gets that game's
answers. A server of a game nobody knows still shows its log lines (secrets hidden), but gets no hints, and the two
explain routes answer 400 with GAME_UNKNOWN: an answer with no groups would say "no errors", and that would be false.

Everything here reads a made-up Server.log inside the harness's own temp folder (tests/golden.py, tests/test_m1_refuse.py
for the world and the made-up request). Nothing is started. No test depends on the clock or on the system.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import ast  # noqa: E402
import inspect  # noqa: E402
import json  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

from harness import D  # noqa: E402
from test_m1_game import NEWER, UNKNOWN_GAMES  # noqa: E402
from test_m1_refuse import (KEY, REFUSAL, S5, DoorPage, DoorWorld, InWorld, short)  # noqa: E402

TS = "[2026/12/13 10:00:00.000] "
LINES = [
    TS + "[INFO] BeamMP Server v3.4.1 starting",
    TS + "[ERROR] AuthKey invalid " + KEY,                  # BeamMP knows it; the key must never be shown
    TS + "[WARN] something odd happened",
    TS + "[CHAT] (3) <Eve> [ERROR] AuthKey invalid",         # a player's chat: never a message of the server
    TS + "[ERROR] a second problem nobody knows",
]
LOG = "\n".join(LINES) + "\n"
BIG = "\n".join(LINES * 40) + "\n"                           # 200 lines: enough to see a look-up done for each line
ASKED = TS + "[ERROR] AuthKey invalid"


def fake_rules():
    """(a replacement for the module's explain_line, the lines it was asked). Each answer is another hint."""
    calls = []

    def fake(line):
        calls.append(line)
        return fake_answer(len(calls))
    return fake, calls


def fake_answer(n):
    return {"id": "fake%d" % n, "level": "error", "title": "Fake %d" % n, "what": "What %d." % n, "fix": "Fix %d." % n}


class Other(D.GameAdapter):
    """A second game that IS registered, with rules of its own. Every [ERROR] line is one and the same problem."""
    id = NEWER

    def __init__(self):
        self.asked = []

    def explain_line(self, line):
        self.asked.append(line)
        if "[ERROR]" in line:
            return {"id": "other_error", "level": "error", "title": "Other error", "what": "Other what.", "fix": "Other fix."}
        return None


class Counting(dict):
    """Stands in for GAMES and counts the look-ups (not the questions "is it in there")."""

    def __init__(self, *a):
        super().__init__(*a)
        self.gets = self.items_asked = 0

    def get(self, key, default=None):
        self.gets += 1
        return super().get(key, default)

    def __getitem__(self, key):
        self.items_asked += 1
        return super().__getitem__(key)


def ids(groups):
    return [g["id"] for g in groups]


class Logs(InWorld):
    """The golden world with main, s2 and S5 (an unknown game), the same made-up log in each, main selected."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.w.use, "main")
        self.put_log(LOG)

    def put_log(self, text, servers=("main", "s2", S5)):
        for iid in servers:
            self.w.write(D.INSTANCES[iid].SERVER_LOG, text)

    def tail(self, iid, lines=300):
        self.w.use(iid)
        return D.tail_log(lines)

    def get_explain(self, iid):
        self.w.use(iid)
        page = DoorPage()
        D.Handler.get_logs_explain(page, {})
        return page.answers

    def post_explain(self, iid, line=ASKED):
        self.w.use(iid)
        page = DoorPage({"line": line})
        D.Handler.post_logs_explain(page, {})
        return page.answers

    def beammp_answers(self):
        """What BeamMP says today, taken before any test replaces anything. It must be something, or a test that
        compares with it could not fail."""
        lines, hints = self.tail("main")
        groups = self.get_explain("main")[0][1]["groups"]
        self.assertTrue(hints)
        self.assertIn("authkey_bad", ids(groups))
        return lines, hints, groups

    def second_game(self, other=None):
        return mock.patch.dict(D.GAMES, {NEWER: other or Other()})


# ----------------------------------------------------------------------------- the adapter and the old function
class TheOldFunctionIsStillAsked(Logs):
    """The module's explain_line is replaced: the adapter, tail_log, explain_log and both routes must use the
    replacement. A method bound when the class was made would go on using the old one."""

    def test_the_adapter_asks_the_function_of_the_module(self):
        before = D.GAMES["beammp"].explain_line(ASKED)
        self.assertEqual(before["id"], "authkey_bad")
        fake, calls = fake_rules()
        with mock.patch.object(D, "explain_line", fake):
            self.assertEqual(D.GAMES["beammp"].explain_line("one line"), fake_answer(1))
            self.assertEqual(D.GAMES["beammp"].explain_line(""), fake_answer(2))
        self.assertEqual(calls, ["one line", ""])
        self.assertEqual(D.GAMES["beammp"].explain_line(ASKED), before)             # (back to the real one)

    def test_tail_log(self):
        fake, calls = fake_rules()
        with mock.patch.object(D, "explain_line", fake):
            lines, hints = self.tail("main")
        self.assertEqual(calls, LINES)                      # as written: only what is shown is hidden
        self.assertEqual([h["title"] for h in hints], ["Fake %d" % n for n in range(1, 6)])
        self.assertEqual(hints[1]["text"], "What 2. Fix 2.")
        self.assertIn("[key]", hints[1]["line"])
        self.assertNotIn(KEY, json.dumps([lines, hints]))

    def test_explain_log(self):
        fake, calls = fake_rules()
        with mock.patch.object(D, "explain_line", fake):
            groups = D.explain_log(LOG)
        self.assertEqual(calls, LINES)
        self.assertEqual(ids(groups), ["fake%d" % n for n in range(1, 6)])
        self.assertEqual([g["count"] for g in groups], [1] * 5)
        self.assertNotIn(KEY, json.dumps(groups))

    def test_both_routes(self):
        fake, calls = fake_rules()
        with mock.patch.object(D, "explain_line", fake):
            answers = self.get_explain("main")
            self.assertEqual(len(answers), 1)
            code, body = answers[0]
            self.assertEqual(code, 200)
            self.assertEqual(ids(body["groups"]), ["fake%d" % n for n in range(1, 6)])
            self.assertEqual(calls, LINES)
            del calls[:]
            self.assertEqual(self.post_explain("main", "any line"), [(200, {"explain": fake_answer(1)})])
            self.assertEqual(calls, ["any line"])

    def test_the_arguments_of_explain_log(self):
        params = inspect.signature(D.explain_log).parameters
        self.assertEqual(list(params), ["text", "budget", "game"])
        self.assertEqual((params["budget"].default, params["game"].default), (4.0, None))
        want = D.explain_log(LOG)
        self.assertTrue(want)
        self.assertEqual(D.explain_log(LOG, 4.0, None), want)
        self.assertEqual(D.explain_log(LOG, budget=4.0, game=D.GAMES["beammp"]), want)
        self.assertEqual(D.explain_log(LOG, 4.0, D.GAMES["beammp"]), want)


# ----------------------------------------------------------------------------- a second game
class TwoGames(Logs):
    def test_each_server_gets_the_answers_of_its_own_game(self):
        lines, hints, groups = self.beammp_answers()
        other = Other()
        with self.second_game(other):
            self.assertEqual(D.game_of(self.s5), NEWER)
            want = {"main": (lines, hints, groups), "s2": (lines, hints, groups)}
            # one after the other, in every order: a game that stays behind from the question before would show here
            for iid in ("main", S5, "main", "main", S5, S5, "s2", "main", S5):
                with self.subTest(server=iid):
                    del other.asked[:]
                    got_lines, got_hints = self.tail(iid)
                    code, body = self.get_explain(iid)[0]
                    self.assertEqual(code, 200)
                    answer = self.post_explain(iid)
                    if iid == S5:
                        self.assertEqual(got_lines, lines)                  # the same lines, as for main
                        self.assertEqual([h["title"] for h in got_hints], ["Other error"])
                        self.assertEqual(got_hints[0]["text"], "Other what. Other fix.")
                        self.assertIn("[key]", got_hints[0]["line"])
                        self.assertNotIn(KEY, json.dumps([got_lines, got_hints, body]))
                        self.assertEqual(ids(body["groups"]), ["other_error"])
                        self.assertEqual(body["groups"][0]["count"], 3)
                        self.assertEqual(answer, [(200, {"explain": {"id": "other_error", "level": "error",
                                                                     "title": "Other error", "what": "Other what.",
                                                                     "fix": "Other fix."}})])
                        self.assertTrue(other.asked)
                    else:
                        self.assertEqual((got_lines, got_hints, body["groups"]), want[iid])
                        self.assertEqual(answer[0][1]["explain"]["id"], "authkey_bad")
                        self.assertEqual(other.asked, [])                   # main never asks the second game

    def test_explain_log_takes_the_game_it_is_given(self):
        want = D.explain_log(LOG)
        self.assertIn("authkey_bad", ids(want))
        other = Other()
        groups = D.explain_log(LOG, game=other)
        self.assertEqual(ids(groups), ["other_error"])
        self.assertEqual(groups[0]["count"], 3)
        self.assertEqual(len(other.asked), len(LINES))
        self.assertEqual(D.explain_log(LOG), want)                          # the next call without a game: BeamMP again
        self.assertEqual(D.explain_log(LOG, game=D.GAMES["beammp"]), want)
        self.assertEqual(len(other.asked), len(LINES))

    def test_the_four_spellings_and_main_stay_beammp(self):
        lines, hints, groups = self.beammp_answers()
        other = Other()
        with self.second_game(other):
            for iid, meta in [("s2", m) for m in ({}, {"game": None}, {"game": ""}, {"game": "beammp"})] + \
                    [("main", {"game": NEWER}), ("main", {"game": 7})]:
                with self.subTest(server=iid, profile=meta):
                    D.INSTANCES[iid].meta = dict(meta)
                    self.assertEqual(self.tail(iid), (lines, hints))
                    self.assertEqual(self.get_explain(iid)[0][1]["groups"], groups)
                    self.assertEqual(self.post_explain(iid)[0][1]["explain"]["id"], "authkey_bad")
            self.assertEqual(other.asked, [])


# ----------------------------------------------------------------------------- a game nobody knows
class UnknownGameLogs(Logs):
    def each(self, check):
        """check() for every value of "game" that is no known game (these cannot all go through servers.json)."""
        for value in UNKNOWN_GAMES:
            with self.subTest(game=short(value)):
                self.s5.meta = {"game": value}
                self.assertEqual(D.game_of(self.s5), "unknown")
                check()

    def test_the_lines_are_shown_and_there_are_no_hints(self):
        lines, hints, _groups = self.beammp_answers()
        fake, calls = fake_rules()

        def check():
            got_lines, got_hints = self.tail(S5)
            self.assertEqual(got_lines, lines)
            self.assertIn("[key]", "\n".join(got_lines))
            self.assertNotIn(KEY, "\n".join(got_lines))
            self.assertEqual(got_hints, [])
            self.assertEqual(self.tail(S5, 2)[0], lines[-2:])
        with mock.patch.object(D, "explain_line", fake):                    # BeamMP's rules must not be asked either
            self.each(check)
        self.assertEqual(calls, [])

    def test_the_explain_routes_refuse(self):
        fake, calls = fake_rules()

        def check():
            self.assertEqual(self.get_explain(S5), [REFUSAL])
            self.assertEqual(self.post_explain(S5), [REFUSAL])
            self.assertEqual(self.post_explain(S5, "[ERROR] no authkey"), [REFUSAL])
        with mock.patch.object(D, "explain_line", fake):
            self.each(check)
        self.assertEqual(calls, [])

    def test_the_refusal_comes_before_the_log_is_read(self):
        os.remove(self.s5.SERVER_LOG)
        self.assertEqual(self.get_explain(S5), [REFUSAL])                   # not "there's no server log yet"
        self.w.write(self.s5.SERVER_LOG, "")
        self.assertEqual(self.get_explain(S5), [REFUSAL])                   # not an empty answer
        self.assertEqual(self.tail(S5), ([], []))

    def test_a_beammp_server_next_to_it_is_served(self):
        lines, hints, groups = self.beammp_answers()
        self.assertEqual(self.get_explain(S5), [REFUSAL])
        self.assertEqual(self.tail("s2"), (lines, hints))
        self.assertEqual(self.get_explain("s2")[0][1]["groups"], groups)
        self.assertEqual(self.post_explain("s2")[0][1]["explain"]["id"], "authkey_bad")
        self.assertEqual(self.tail("main"), (lines, hints))


# ----------------------------------------------------------------------------- one look-up
class OneLookUp(Logs):
    """The game is looked up once for a whole log, not for each line."""

    def setUp(self):
        super().setUp()
        self.put_log(BIG)
        self.games = Counting(D.GAMES)
        patch = mock.patch.object(D, "GAMES", self.games)
        patch.start()
        self.addCleanup(patch.stop)

    def counted(self):
        """(look-ups with get, look-ups with [ ]) since the last time; the counters start again."""
        got = (self.games.gets, self.games.items_asked)
        self.games.gets = self.games.items_asked = 0
        return got

    def test_tail_log(self):
        for iid, want in (("main", 1), ("s2", 1), (S5, 1)):
            with self.subTest(server=iid):
                self.counted()
                lines, hints = self.tail(iid)
                self.assertEqual(len(lines), 200)
                self.assertEqual(bool(hints), iid != S5)
                self.assertEqual(self.counted(), (want, 0))

    def test_explain_log(self):
        self.counted()
        self.assertTrue(D.explain_log(BIG))
        self.assertEqual(self.counted(), (0, 1))                          # none given: BeamMP's, looked up once
        self.assertTrue(D.explain_log(BIG, game=Other()))
        self.assertEqual(self.counted(), (0, 0))

    def test_the_routes(self):
        for iid in ("main", S5):
            with self.subTest(server=iid):
                self.counted()
                self.get_explain(iid)
                self.assertEqual(self.counted(), (1, 0))                  # the game goes on to explain_log
                self.post_explain(iid)
                self.assertEqual(self.counted(), (1, 0))


# ----------------------------------------------------------------------------- where the old function is called
class OnlyTheAdapterCalls(unittest.TestCase):
    """The plain name explain_line is called in one place: BeamMPAdapter.explain_line. Read from the syntax tree of
    dashboard.py, because a text search would also find the calls of game.explain_line."""

    @classmethod
    def setUpClass(cls):
        with open(D.__file__, encoding="utf-8") as f:
            todo = [(ast.parse(f.read()), "")]
        cls.calls, cls.names = [], []
        while todo:
            node, where = todo.pop()
            if isinstance(node, ast.Call):
                cls.calls.append((where, node))
            elif isinstance(node, ast.Name):
                cls.names.append((where, node))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                where = (where + "." + node.name).lstrip(".")
            todo += [(child, where) for child in ast.iter_child_nodes(node)]

    @classmethod
    def tearDownClass(cls):
        del cls.calls, cls.names

    def plain(self, name):
        return sorted(where for where, c in self.calls if isinstance(c.func, ast.Name) and c.func.id == name)

    def methods(self, name):
        return sorted((where, c.func.value.id if isinstance(c.func.value, ast.Name) else "?")
                      for where, c in self.calls if isinstance(c.func, ast.Attribute) and c.func.attr == name)

    def test_the_search_finds_things(self):
        """A search that finds nothing today proves nothing: the same search for the twin of this call."""
        self.assertIn("BeamMPAdapter.log_level", self.plain("log_level"))
        self.assertIn("explain_line", self.plain("log_level"))
        self.assertTrue(self.methods("explain_line"))

    def test_one_plain_call(self):
        self.assertEqual(self.plain("explain_line"), ["BeamMPAdapter.explain_line"])

    def test_nobody_hands_the_function_over(self):
        self.assertEqual([where for where, n in self.names if n.id == "explain_line"], ["BeamMPAdapter.explain_line"])

    def test_the_others_ask_a_game(self):
        self.assertEqual(self.methods("explain_line"), [("Handler.post_logs_explain", "game"), ("explain_log", "game"),
                                                        ("tail_log", "game")])


# ----------------------------------------------------------------------------- through the web server
class OverHttp(DoorWorld):
    """The two pages and the Logs page through the web server, on this host's own branch."""
    http = True

    def setUp(self):
        super().setUp()
        for iid in ("main", S5):
            self.w.write(D.INSTANCES[iid].SERVER_LOG, LOG)

    def test_the_pages(self):
        for server in ("main", S5):
            head = {"X-ES-Server": server}
            code, logs, _ = self.client.call("/api/logs", headers=head)
            self.assertEqual(code, 200)
            self.assertEqual(len(logs["lines"]), len(LINES))
            self.assertNotIn(KEY, json.dumps(logs))
            code, groups, _ = self.client.call("/api/logs/explain", headers=head)
            line = {"line": ASKED}
            answer = self.client.call("/api/logs/explain", line, headers=head)[:2]
            if server == "main":
                self.assertTrue(logs["hints"])
                self.assertEqual(code, 200)
                self.assertIn("authkey_bad", ids(groups["groups"]))
                self.assertEqual(answer[0], 200)
                self.assertEqual(answer[1]["explain"]["id"], "authkey_bad")
            else:
                self.assertEqual(logs["hints"], [])
                self.assertEqual((code, groups), REFUSAL)
                self.assertEqual(tuple(answer), REFUSAL)


if __name__ == "__main__":
    unittest.main()
