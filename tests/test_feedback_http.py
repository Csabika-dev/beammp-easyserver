"""1.27 Send feedback: GET /api/feedback/report over HTTP. The same accounts as the diagnostic report: the owner and
full admins get it, and a custom role with "Dashboard settings"; moderators, viewers, other custom roles and any
account limited to some servers get 403. It is a GET, so nothing goes into the activity log, and it never
connects out. All passwords here are made up."""
import os
import shutil
import socket
import tempfile
import unittest
import urllib.request
from unittest import mock

import harness
from harness import D

real_create_connection = socket.create_connection
real_urlopen = urllib.request.urlopen


def local_only(address, *a, **kw):
    """The test client talks to the dashboard on 127.0.0.1; anything else is an outgoing connection."""
    if address[0] not in ("127.0.0.1", "localhost", "::1"):
        raise AssertionError("the feedback report must not connect out: %r" % (address,))
    return real_create_connection(address, *a, **kw)


def no_net(*a, **kw):
    raise AssertionError("the feedback report must not connect out")


class FeedbackHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()
        cls.dir = tempfile.mkdtemp(prefix="es-feedback-http-")
        cls.patches = [mock.patch.object(D, "USERS_FILE", os.path.join(cls.dir, "users.json")),
                       mock.patch.object(D, "ROLES_FILE", os.path.join(cls.dir, "roles.json"))]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        shutil.rmtree(cls.dir, True)

    def setUp(self):
        ps = [mock.patch.object(D, n, no_net) for n in ("tcp_open", "public_ip", "internet_ok", "beammp_backend_ok",
                                                         "health_report", "game_address")]
        ps += [mock.patch.object(urllib.request, "urlopen", lambda req, *a, **kw: real_urlopen(req, *a, **kw)
                                 if str(getattr(req, "full_url", req)).startswith(self.base) else no_net()),
               mock.patch.object(socket, "create_connection", local_only)]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)

    def account(self, name, role, servers=None):
        body = {"action": "add", "name": name, "role": role, "password": name + "-password-1"}
        if servers is not None:
            body["servers"] = servers
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, r, _ = self.owner.call("/api/users", body)
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = harness.Client(self.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c

    def role(self, name, perms):
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": name, "perms": perms})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        return r["id"]

    def test_route_lists(self):
        self.assertIn("/api/feedback/report", D.ADMIN_GET)
        self.assertNotIn("/api/feedback/report", D._PG_EXACT)
        self.assertEqual(D.api_handler_name("GET", "/api/feedback/report"), "get_feedback_report")

    def test_owner_gets_the_sections(self):
        st, r, _ = self.owner.call("/api/feedback/report")
        self.assertEqual(st, 200, r)
        self.assertEqual([s["id"] for s in r["sections"]], ["about", "features", "health", "errors"])
        self.assertEqual(r["limit"], D.FEEDBACK_LIMIT)
        self.assertNotIn("title", r["sections"][0])
        self.assertLessEqual(sum(len(s["text"]) for s in r["sections"]), D.FEEDBACK_LIMIT)

    def test_who_may_get_it(self):
        self.assertEqual(self.account("fbadmin", "admin").call("/api/feedback/report")[0], 200)
        self.assertEqual(self.account("fbmod", "moderator").call("/api/feedback/report")[0], 403)
        self.assertEqual(self.account("fbviewer", "viewer").call("/api/feedback/report")[0], 403)
        with_settings = self.role("Feedback settings", ["settings"])
        without = self.role("Feedback mods", ["mods", "config"])
        self.assertEqual(self.account("fbcustom1", with_settings).call("/api/feedback/report")[0], 200)
        self.assertEqual(self.account("fbcustom2", without).call("/api/feedback/report")[0], 403)
        self.assertEqual(self.account("fbsome", "admin", {"main": "admin"}).call("/api/feedback/report")[0], 403)
        # (review) a custom role with "Dashboard settings" but limited to some servers: 403 too
        self.assertEqual(self.account("fbcustom3", with_settings, {"main": with_settings}).call("/api/feedback/report")[0], 403)
        self.assertEqual(harness.Client(self.base).call("/api/feedback/report")[0], 401)

    def test_nothing_in_the_activity_log(self):
        before = self.owner.call("/api/activity")[1]
        st = self.owner.call("/api/feedback/report")[0]
        self.assertEqual(st, 200)
        after = self.owner.call("/api/activity")[1]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
