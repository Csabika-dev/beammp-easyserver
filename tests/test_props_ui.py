"""1.24.0 prop and trailer rules: the Vehicle rules card (Config page) and its texts.

String checks on the UI source and the built dashboard/webui.html, that tools/i18n.py finds every new text, and the
exact body the card sends (number inputs arrive as text) going through /api/vehicles and coming back on a reload."""
import importlib
import os
import sys
import unittest

import harness
from harness import D, Client

HTTP = not D.IS_WIN or os.environ.get("ES_HTTP_TESTS") == "1"
UI = os.path.join(harness.ROOT, "dashboard", "ui", "src")

TEXTS = (
    "Block long trailers",
    "Semi-trailers: dry vans, tankers, flatbeds, dump trailers and the dolly for double trailers. Small trailers and "
    "caravans stay allowed.",
    "Props per player",
    "0 = no limit. Doesn't matter while \"Block props\" is on.",
    "Trailers per player",
    "0 = no limit. 1 also stops double trailers (the dolly counts as a trailer).",
    "Limits count what each player has spawned. The server can't see which car a trailer is hooked to. To limit all "
    "vehicles together, use \"Cars per player\" under Basics at the top of this page (needs a restart).",
    "Mod props and trailers count only if the mod says what they are. Others count as cars.",
)


def card():
    with open(os.path.join(UI, "config.jsx"), encoding="utf-8") as f:
        s = f.read()
    s = s[s.index("function VehicleRules("):]
    return s[:s.index("\n}\n")]


class Card(unittest.TestCase):
    def test_new_controls_in_the_card(self):
        c = card()
        self.assertIn('<Toggle id="vr_long" on={r.longtrailers} title="Block long trailers">', c)
        self.assertLess(c.index('id="vr_trail"'), c.index('id="vr_long"'))      # right after "Block trailers"
        self.assertLess(c.index('id="vr_long"'), c.index('id="vr_hmods"'))
        self.assertIn('id="vr_mprops" min={0} max={20}', c)
        self.assertIn('id="vr_mtrail" min={0} max={10}', c)
        self.assertLess(c.index('id="vr_spam"'), c.index('id="vr_mprops"'))     # after the cooldown / spam row
        self.assertLess(c.index('id="vr_mtrail"'), c.index('id="vr_cars"'))
        self.assertEqual(c.count('className="grid g2" style={{ gap: 12'), 2)    # the narrow-safe grid, like the cooldown row
        for key in ('longtrailers: chk("vr_long")', 'maxprops: val("vr_mprops")', 'maxtrailers: val("vr_mtrail")'):
            self.assertIn(key, c)
        self.assertIn("pill={r.on ? `${v.blocked.length} blocked` : \"Off\"}", c)   # pill unchanged

    def test_texts_are_in_the_source_and_found_for_translation(self):
        c = card().replace('\\"', '"')
        for t in TEXTS:
            self.assertIn(t, c, t)
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        for t in TEXTS:
            self.assertIn(t, i18n.keys, t)

    def test_page_is_built(self):
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read().replace('\\"', '"')
        for t in TEXTS + ("vr_mprops", "vr_mtrail", "vr_long"):
            self.assertIn(t, page, "run: cd dashboard/ui && node build.mjs")


@unittest.skipUnless(HTTP, "live tests run on Linux, or set ES_HTTP_TESTS=1")
class CardRoundTrip(unittest.TestCase):
    """What the card sends: number inputs are text ("3", or "" when emptied)."""

    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        D.use_server("main")
        self.path = os.path.join(D.I().STATS_DIR, "vehicles.txt")
        self.before = open(self.path, "rb").read() if os.path.exists(self.path) else None
        self.addCleanup(self.put_back)

    def put_back(self):
        if self.before is None:
            if os.path.exists(self.path):
                os.remove(self.path)
        else:
            with open(self.path, "wb") as f:
                f.write(self.before)

    def body(self, **kw):
        b = {"on": True, "props": False, "heavyprops": False, "trailers": False, "heavymods": False, "exempt": True,
             "only": False, "cooldown": "0", "spam": "0", "cars": [], "allow": [],
             "longtrailers": False, "maxprops": "0", "maxtrailers": "0"}
        b.update(kw)
        return b

    def test_save_and_reload(self):
        st, d, _ = self.owner.call("/api/vehicles", self.body(longtrailers=True, maxprops="3", maxtrailers="1"))
        self.assertEqual(st, 200, d)
        r = self.owner.call("/api/vehicles")[1]["rules"]
        self.assertEqual((r["longtrailers"], r["maxprops"], r["maxtrailers"]), (True, 3, 1))
        st, d, _ = self.owner.call("/api/vehicles", self.body(maxprops="", maxtrailers=""))   # emptied inputs
        self.assertEqual(st, 200, d)
        r = self.owner.call("/api/vehicles")[1]["rules"]
        self.assertEqual((r["longtrailers"], r["maxprops"], r["maxtrailers"]), (False, 0, 0))
        st, d, _ = self.owner.call("/api/vehicles", self.body(maxprops="2.5"))
        self.assertEqual(st, 400, d)

    def test_moderator_and_viewer_cannot_save(self):
        for role in ("moderator", "viewer"):
            name = "ptrui" + role[:3]
            self.owner.call("/api/users", {"action": "delete", "name": name})
            st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role,
                                                      "password": name + "-made-up-1"})
            self.assertEqual(st, 200, d)
            self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
            c = Client(self.base)
            self.assertEqual(c.login(name + "-made-up-1", name), 200)
            self.assertEqual(c.call("/api/vehicles")[0], 200)                  # the card still loads (read-only)
            st, d, _ = c.call("/api/vehicles", self.body(maxprops="3"))
            self.assertEqual(st, 403, d)
            self.assertEqual(d.get("error"), "Your account (%s) can't do that - ask an admin or the owner." % role)


if __name__ == "__main__":
    unittest.main()
