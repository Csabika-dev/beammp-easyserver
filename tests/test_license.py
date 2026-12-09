"""The GPL-3.0 licence screen (everyone presses "I understand" once) and required updates (a red banner)."""
import unittest
from unittest import mock

import harness
from harness import D


class LicenseScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = harness.owner()

    def setUp(self):
        D.APP.settings.update({"license_seen": {}})
        # an install updated from an older version (1.26.0: a new install doesn't show the note at all, see
        # test_polish126_server.Licence)
        self.addCleanup(D.APP.state.__setitem__, "first_version", D.APP.state.get("first_version"))
        D.APP.state["first_version"] = ""

    def test_owner_sees_it_until_they_press_i_understand(self):
        self.assertFalse(self.o.call("/api/session")[1]["license_ok"])
        st, r, _ = self.o.call("/api/license/ok", {})
        self.assertEqual(st, 200, r)
        self.assertTrue(self.o.call("/api/session")[1]["license_ok"])

    def test_each_person_once_also_viewers(self):
        self.o.call("/api/users", {"action": "add", "name": "licview", "role": "viewer", "password": "licview-password-1"})
        v = harness.Client(harness.start())
        self.assertEqual(v.login("licview-password-1", "licview"), 200)
        self.o.call("/api/license/ok", {})
        self.assertFalse(v.call("/api/session")[1]["license_ok"], "the owner's click doesn't count for others")
        self.assertEqual(v.call("/api/license/ok", {})[0], 200, "a read-only viewer can still acknowledge it")
        self.assertTrue(v.call("/api/session")[1]["license_ok"])
        self.assertEqual(set(D.APP.settings.get("license_seen")), {"owner", "licview"})

    def test_a_new_licence_id_asks_again(self):
        self.o.call("/api/license/ok", {})
        with mock.patch.object(D, "LICENSE_ID", "something-newer"):
            self.assertFalse(self.o.call("/api/session")[1]["license_ok"])

    def test_not_logged_in_gets_nothing(self):
        anon = harness.Client(harness.start())
        s = anon.call("/api/session")[1]
        self.assertFalse(s["license_ok"])
        self.assertIsNone(s["easy_required"])
        anon.refresh()
        self.assertEqual(anon.call("/api/license/ok", {})[0], 401)


class RequiredUpdate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = harness.owner()

    def check(self, need, latest="9.9.9"):
        with mock.patch.object(D, "github_latest", lambda repo: latest), \
                mock.patch.object(D, "required_version", need if callable(need) else (lambda repo: need)):
            return D.APP.check_updates(notify=True)

    def test_older_than_required_shows_the_red_banner_and_one_warning(self):
        D.APP.updates = {}
        mark = {"id": "test-mark", "title": "", "kind": "test"}
        D.APP.notifier.items.insert(0, mark)            # newest first: everything added comes before this
        r = self.check(("9.9.0", "Security fix."))
        self.assertEqual(r["easy_required"], {"version": "9.9.0", "why": "Security fix."})
        s = self.o.call("/api/session")[1]
        self.assertEqual(s["easy_required"]["version"], "9.9.0")
        self.check(("9.9.0", "Security fix."))       # a second check doesn't warn again
        self.assertEqual(D.APP.updates["notified_required"], "9.9.0")
        new = D.APP.notifier.items[:D.APP.notifier.items.index(mark)]
        D.APP.notifier.items.remove(mark)
        warns = [x for x in new if "Required update" in str(x.get("title"))]
        self.assertEqual(len(warns), 1, new)
        self.assertEqual(warns[0].get("level", warns[0].get("severity")), "warning", warns[0])

    def test_up_to_date_shows_nothing(self):
        r = self.check((D.EASY_VERSION, ""))
        self.assertIsNone(r["easy_required"])
        self.assertIsNone(self.o.call("/api/session")[1]["easy_required"])

    def test_offline_keeps_what_it_knew(self):
        self.check(("9.9.0", ""))

        def down(repo):
            raise OSError("offline")
        r = self.check(down)
        self.assertEqual(r["easy_required"]["version"], "9.9.0")
        self.check((D.EASY_VERSION, ""))

    def test_reads_the_line_from_the_stable_branch(self):
        head = b'EASY_VERSION = "2.0.0"\nEASY_REQUIRED = "1.20.3"\nEASY_REQUIRED_WHY = "New licence."\n'

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return head
        seen = []
        with mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=0: (seen.append(req.full_url), R())[1]):
            self.assertEqual(D.required_version(D.REPO), ("1.20.3", "New licence."))
        self.assertIn("/stable/dashboard/dashboard.py", seen[0])

    def test_the_real_file_has_the_lines_near_the_top(self):
        import os
        with open(os.path.join(os.path.dirname(D.__file__), "dashboard.py"), "rb") as f:
            head = f.read(16 * 1024).decode("utf-8", "replace")
        self.assertIn('EASY_REQUIRED = "', head)
        self.assertIn('EASY_REQUIRED_WHY = "', head)


if __name__ == "__main__":
    unittest.main()
