"""Mod updates from the BeamNG repository: "Update all" and installing updates by themselves while nobody plays.
beamng.com is never asked: the download is replaced by a fake."""
import types
import unittest
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D


def fake_apply(results):
    def apply(name, u):
        st = results[name]
        if st == 200:
            u.update(update=False, have="2.0")
            return 200, {"version": "2.0"}
        return st, {"error": "%s broke" % name}
    return apply


class FakeServer:
    def __init__(self, state):
        self.state, self.actions = state, []

    def status(self):
        return {"state": self.state}

    def action(self, what):
        self.actions.append(what)


class UpdateMods(unittest.TestCase):
    def setUp(self):
        self.ups = {"a.zip": {"update": True}, "b.zip": {"update": True}, "c.zip": {"update": False}}
        patches = [mock.patch.object(D.time, "sleep", lambda s: None),
                   mock.patch.object(D, "refresh_mod_desc", lambda: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_old_one_by_one_updater_is_gone(self):
        # 1.22: every update is a batch of the paced runner (modb_update_start); the old direct updater is removed
        self.assertFalse(hasattr(D, "update_mods") or hasattr(D, "apply_mod_update"))

    def app(self, players, state="running"):
        # 1.22: mod_auto_update starts an update batch (test_mod_updates122 runs the batch itself)
        server = FakeServer(state)
        inst = types.SimpleNamespace(id="main", name="Test server", server=server)
        notes, started = [], []
        app = types.SimpleNamespace(mod_updates={inst.id: self.ups}, config_changed=lambda: notes.append(("config",)),
                                    notifier=types.SimpleNamespace(add=lambda *a: notes.append(a)),
                                    settings={"mod_auto_update": True})
        p1 = mock.patch.object(D, "online_names", lambda: list(players))
        p2 = mock.patch.dict(D.INSTANCES, {"main": inst}, clear=True)
        p3 = mock.patch.object(D, "modb_update_start", lambda iid, names, ups, mode="manual": started.append((iid, names, mode)) or {"id": "b"})
        p4 = mock.patch.object(D, "modb_batch_running", lambda: None)
        p5 = mock.patch.object(D, "modb_hour_error", lambda: None)
        before = getattr(D._TL, "inst", None)       # mod_auto_update switches the current server: put it back
        self.addCleanup(lambda: setattr(D._TL, "inst", before) if before is not None else D._TL.__dict__.pop("inst", None))
        for p in (p1, p2, p3, p4, p5):
            p.start()
            self.addCleanup(p.stop)
        return app, server, notes, started

    def test_nothing_happens_while_someone_plays(self):
        app, server, notes, started = self.app(["Bob"])
        D.App.mod_auto_update(app)
        self.assertEqual((notes, server.actions, started), ([], [], []))
        self.assertTrue(self.ups["a.zip"]["update"])

    def test_an_empty_server_gets_an_update_batch(self):
        app, server, notes, started = self.app([])
        self.assertEqual(D.App.mod_auto_update(app), {"id": "b"})
        self.assertEqual(started, [("main", ["a.zip", "b.zip"], "empty")])
        self.assertEqual(server.actions, [])            # the batch restarts at its end, not this tick


if __name__ == "__main__":
    unittest.main()
