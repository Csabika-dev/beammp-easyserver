"""Tests for Instance.game, game_of and the registry GAMES (M1 step R1).

A server without a "game" in its profile is a BeamMP server, whatever else the profile holds; an unknown game is
never taken for BeamMP; reading the game never raises, never writes and never waits for the lock.
Extra servers are made with harness.make_server, inside the harness's own temp folder only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import json  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import harness  # noqa: E402
from harness import D  # noqa: E402

NEWER = "zz-newer-game"                                  # a game no version will ever know

# profiles that mean BeamMP for every server
BEAMMP_METAS = (
    ("no profile", None), ("empty profile", {}), ("zero", 0), ("empty text", ""), ("empty list", []),
    ("a text instead of a profile", "abc"), ("a list instead of a profile", [1]), ("a number", 5), ("true", True),
    ("other keys only", {"name": "Drift", "autostart": True, "limits": {"cpu_cores": 1.5}}),
    ("game is None", {"game": None}), ("game is empty", {"game": ""}), ("game is beammp", {"game": "beammp"}),
)
# values of "game" that are not a known game
UNKNOWN_GAMES = (NEWER, "unknown", "BeamMP", "beammp ", " ", "main", "\ud800", "x" * 100000, 0, 1, 2.5, float("nan"),
                 True, False, [], ["beammp"], {}, {"beammp": 1}, {"id": "beammp"}, ("beammp",), b"beammp")


class NoLock:
    """Stands in for LOCK: whoever takes it fails the test."""

    def __enter__(self):
        raise AssertionError("LOCK was taken")

    acquire = __enter__

    def __exit__(self, *a):
        return False


def servers_json():
    with open(D.SERVERS_FILE, encoding="utf-8") as f:
        return json.load(f)["servers"]


class Profiles(unittest.TestCase):
    """game_of and Instance.game for every form a profile can have (nothing is written to disk)."""

    def beammp(self, inst):
        self.assertEqual(D.game_of(inst), "beammp")
        self.assertIs(inst.game, D.GAMES["beammp"])

    def unknown(self, inst):
        self.assertEqual(D.game_of(inst), "unknown")
        self.assertIsInstance(inst.game, D.UnknownGame)
        self.assertIs(inst.game.known, False)
        self.assertEqual(inst.game.id, "")

    def test_profiles_that_mean_beammp(self):
        for iid in ("main", "s2", "abcdefghijkl"):
            for label, meta in BEAMMP_METAS:
                with self.subTest(iid=iid, profile=label):
                    self.beammp(D.Instance(iid, meta))

    def test_unknown_games_are_not_beammp(self):
        for value in UNKNOWN_GAMES:
            with self.subTest(game=repr(value)[:40]):
                self.unknown(D.Instance("s2", {"game": value, "name": "Two"}))

    def test_main_is_beammp_whatever_its_profile_says(self):
        for value in ("minecraft",) + UNKNOWN_GAMES:
            with self.subTest(game=repr(value)[:40]):
                self.beammp(D.Instance("main", {"game": value}))

    def test_only_the_exact_id_main_is_special(self):
        for iid in ("Main", "main2", "mai", ""):
            with self.subTest(iid=iid):
                self.unknown(D.Instance(iid, {"game": NEWER}))

    def test_a_game_whose_adapter_is_missing_is_unknown(self):
        only_beammp = {"beammp": D.GAMES["beammp"]}
        with mock.patch.dict(D.GAMES, only_beammp, clear=True):
            self.unknown(D.Instance("s2", {"game": "minecraft"}))

    def test_a_registered_game_is_found_when_asked_not_at_import(self):
        other = D.GameAdapter()
        inst = D.Instance("s2", {"game": NEWER})
        self.unknown(inst)
        with mock.patch.dict(D.GAMES, {NEWER: other}):
            self.assertEqual(D.game_of(inst), NEWER)
            self.assertIs(inst.game, other)
            self.beammp(D.Instance("s3", {}))
            self.beammp(D.Instance("main", {"game": NEWER}))
        self.unknown(inst)

    def test_the_game_follows_the_profile(self):
        inst = D.Instance("s2", {})
        self.beammp(inst)
        inst.meta["game"] = NEWER
        self.unknown(inst)
        inst.meta = {"name": "Two"}                      # load_servers puts a new profile in the same way
        self.beammp(inst)

    def test_instance_game_goes_through_game_of(self):
        inst = D.Instance("s2", {})
        with mock.patch.object(D, "game_of", return_value="unknown") as asked:
            self.assertIsInstance(inst.game, D.UnknownGame)
        asked.assert_called_once_with(inst)

    def test_reading_changes_nothing(self):
        for meta in ({}, {"name": "Two"}, {"game": NEWER}, {"game": ["x"]}):
            inst = D.Instance("s2", dict(meta))
            before = list(vars(inst).items())
            inst.game, D.game_of(inst)
            self.assertEqual(list(vars(inst).items()), before)          # no new attribute, no ServerManager made
            self.assertEqual(inst.meta, meta)

    def test_the_game_cannot_be_set_on_a_server(self):
        with self.assertRaises(AttributeError):
            D.Instance("s2", {}).game = "beammp"

    def test_the_lock_is_not_taken(self):
        with mock.patch.object(D, "LOCK", NoLock()):
            self.beammp(D.Instance("s2", {}))
            self.unknown(D.Instance("s2", {"game": NEWER}))

    def test_no_file_is_read(self):
        boom = AssertionError("a file was opened")
        with mock.patch("builtins.open", side_effect=boom), mock.patch.object(D, "open_shared", side_effect=boom), \
                mock.patch.object(os, "open", side_effect=boom):
            self.beammp(D.Instance("s2", {}))
            self.unknown(D.Instance("s2", {"game": NEWER}))


class MadeUpServers(unittest.TestCase):
    """Older tests hand over objects that are no Instance. They are BeamMP servers, without an error."""

    def test_objects_without_a_profile(self):
        NS = types.SimpleNamespace
        for label, obj in (("only a server", NS(server=object())), ("id, name, server", NS(id="main", name="M", server=1)),
                           ("extra id", NS(id="s2", name="Two", server=1)), ("Mock", mock.Mock()),
                           ("MagicMock", mock.MagicMock()), ("Mock with an id", mock.Mock(id="s2")),
                           ("Mock with a profile", mock.Mock(id="s2", meta={}, SERVER_DIR="x")),
                           ("ServerManager(None)", D.ServerManager(None)), ("None", None), ("a plain object", object()),
                           ("profile is None", NS(id="s2", meta=None)), ("profile is a text", NS(id="s2", meta="game")),
                           ("profile is a list", NS(id="s2", meta=["game"]))):
            with self.subTest(label):
                self.assertEqual(D.game_of(obj), "beammp")

    def test_a_profile_counts_on_a_made_up_server_too(self):
        NS = types.SimpleNamespace
        self.assertEqual(D.game_of(NS(meta={"game": NEWER})), "unknown")        # no id at all
        self.assertEqual(D.game_of(NS(id="s2", meta={"game": NEWER})), "unknown")
        self.assertEqual(D.game_of(mock.Mock(id="s2", meta={"game": NEWER})), "unknown")
        self.assertEqual(D.game_of(NS(id="main", meta={"game": NEWER})), "beammp")


class Registry(unittest.TestCase):
    def test_beammp_is_registered(self):
        self.assertIsInstance(D.GAMES["beammp"], D.BeamMPAdapter)
        self.assertEqual(D.GAMES["beammp"].stop_style, "kill")

    def test_every_entry_is_an_adapter_under_its_own_id(self):
        for key, adapter in D.GAMES.items():
            with self.subTest(key):
                self.assertIsInstance(adapter, D.GameAdapter)            # an object, not a class or a function
                self.assertEqual(adapter.id, key)
                self.assertIs(adapter.known, True)
                self.assertNotIn(key, ("", "unknown"))                   # both words have another meaning

    def test_the_adapter_keeps_nothing_about_a_server(self):
        D.Instance("s2", {}).game, D.Instance("s3", {"game": "beammp"}).game
        self.assertEqual(vars(D.GAMES["beammp"]), {})

    def test_the_unknown_game_is_no_adapter(self):
        game = D.Instance("s2", {"game": NEWER}).game
        self.assertNotIsInstance(game, D.GameAdapter)
        self.assertFalse(hasattr(game, "stop_style"))                    # nobody can stop it "as BeamMP" by accident

    def test_two_unknown_games_are_not_the_same_game(self):
        a, b = D.Instance("s2", {"game": NEWER}), D.Instance("s3", {"game": "zz-another-game"})
        self.assertIsNot(a.game, b.game)
        self.assertNotEqual(a.game, b.game)
        self.assertNotIn(a.game, list(D.GAMES.values()))
        self.assertIs(D.Instance("s2", {}).game, D.Instance("s3", {}).game)      # two BeamMP servers are


class OnDisk(unittest.TestCase):
    """servers.json: no "game" for a BeamMP server, and a "game" that is there is never lost."""

    def setUp(self):
        if "main" not in D.INSTANCES:
            D.load_servers()                             # run on its own: no dashboard was started
        self.before = sorted(D.INSTANCES)
        self.main_meta = D.INSTANCES["main"].meta
        D.INSTANCES["main"].meta = dict(self.main_meta)
        self.had_dir = os.path.isdir(D.SERVERS_DIR)
        try:
            with open(D.SERVERS_FILE, "rb") as f:
                self.file_bytes = f.read()
        except OSError:
            self.file_bytes = None
        self.addCleanup(self._put_back)

    def _put_back(self):
        for iid in ("gma", "gmb"):
            harness.remove_server(iid)
        D.INSTANCES["main"].meta = self.main_meta
        if self.file_bytes is None:
            if os.path.exists(D.SERVERS_FILE):
                os.unlink(D.SERVERS_FILE)
        else:
            with open(D.SERVERS_FILE, "wb") as f:
                f.write(self.file_bytes)
        if not self.had_dir and os.path.isdir(D.SERVERS_DIR):
            os.rmdir(D.SERVERS_DIR)
        self.assertEqual(sorted(D.INSTANCES), self.before)

    def put_game(self, iid, value):
        """Writes "game" into one profile of servers.json, as another version would, and loads the file."""
        metas = servers_json()
        for m in metas:
            if m["id"] == iid:
                m["game"] = value
        D.write_json(D.SERVERS_FILE, {"servers": metas})
        D.load_servers()

    def test_a_beammp_server_never_gets_the_key(self):
        inst = harness.make_server("gma")
        self.assertEqual(D.game_of(inst), "beammp")
        self.assertIs(inst.game, D.GAMES["beammp"])
        self.assertIs(D.INSTANCES["main"].game, D.GAMES["beammp"])
        D.save_servers()
        D.set_server_meta("gma", name="Renamed")
        D.load_servers()
        D.save_servers()
        self.assertEqual([m["id"] for m in servers_json()][0], "main")
        for m in servers_json():
            self.assertNotIn("game", m)

    def test_an_unknown_game_is_kept_on_save(self):
        harness.make_server("gma")
        harness.make_server("gmb")
        for value in (NEWER, 7, False, ["a", "b"], {"deep": {"er": 1}}):
            with self.subTest(game=value):
                self.put_game("gma", value)
                inst = D.INSTANCES["gma"]
                self.assertEqual(D.game_of(inst), "unknown")
                self.assertIs(inst.game.known, False)
                self.assertEqual(D.game_of(D.INSTANCES["gmb"]), "beammp")       # its neighbour stays what it is
                D.save_servers()
                D.set_server_meta("gma", name="Renamed")
                mine = {m["id"]: m for m in servers_json()}
                self.assertEqual(mine["gma"]["game"], value)
                self.assertEqual(mine["gma"]["name"], "Renamed")
                self.assertNotIn("game", mine["gmb"])
                self.assertNotIn("game", mine["main"])

    def test_a_game_written_for_main_changes_nothing(self):
        harness.make_server("gma")
        self.put_game("main", "minecraft")
        self.assertEqual(D.INSTANCES["main"].meta["game"], "minecraft")
        self.assertEqual(D.game_of(D.INSTANCES["main"]), "beammp")
        self.assertIs(D.INSTANCES["main"].game, D.GAMES["beammp"])
        D.save_servers()
        self.assertEqual(servers_json()[0]["game"], "minecraft")                 # kept as it was, like any other key

    def test_a_server_loaded_for_the_first_time(self):
        harness.make_server("gma")
        self.put_game("gma", NEWER)
        with D.LOCK:
            D.INSTANCES.pop("gma")                       # as at the start of the dashboard: the object is made new
        D.load_servers()
        self.assertEqual(D.game_of(D.INSTANCES["gma"]), "unknown")
        self.assertEqual(sorted(D.INSTANCES), sorted(self.before + ["gma"]))


if __name__ == "__main__":
    unittest.main()
