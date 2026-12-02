"""Join without port forwarding (tunnel), part 1: the guardrails in the dashboard.

The playit.gg program forwards internet visitors to this computer. A tunnel pointed at the dashboard's port by
mistake (30815 sits next to 30814), or by someone who took over the owner's playit.gg account, would bring them in
from this computer's own address. So:
  * while the owner's switch is on, 127.0.0.1 gets no lockout exemption (spec 7.2, test 13), and
  * on Windows gate() refuses every connection the playit.gg program opened (spec 5.4, test 15).
No program is started and nothing is sent anywhere."""
import os
import socket
import threading
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

import harness
from harness import D

S16 = "The tunnel sent this request to the dashboard. On playit.gg, point the tunnel at the game port only."


class TunnelSwitch:
    """Turns the (not yet existing) setting on for one test and puts everything back."""

    def __init__(self, on=True, pid=0):
        self.on, self.pid = on, pid

    def __enter__(self):
        self.had = "tunnel_on" in D.APP.settings.data
        self.old = D.APP.settings.data.get("tunnel_on")
        D.APP.settings.data["tunnel_on"] = self.on
        self.old_pid = D.TUNNEL_PROC["pid"]
        D.TUNNEL_PROC["pid"] = self.pid
        return self

    def __exit__(self, *a):
        if self.had:
            D.APP.settings.data["tunnel_on"] = self.old
        else:
            D.APP.settings.data.pop("tunnel_on", None)
        D.TUNNEL_PROC["pid"] = self.old_pid


def clear_lockouts():
    D.APP.fails, D.APP.locked, D.APP.global_fails, D.APP.lan_fails, D.APP.loopback_fails = {}, {}, [], [], []


class LoopbackTrust(unittest.TestCase):
    """Test 13."""

    def setUp(self):
        harness.start()
        clear_lockouts()
        self.addCleanup(clear_lockouts)

    def test_switch_off_is_as_before(self):
        self.assertFalse(D.tunnel_may_run())
        self.assertTrue(D.at_server("127.0.0.1"))
        self.assertTrue(D.at_server("::1"))
        self.assertFalse(D.at_server("192.168.1.5"))
        with TunnelSwitch(on=False):
            self.assertTrue(D.at_server("127.0.0.1"))
        # (on a Mac and in a container it was never trusted - unchanged)
        with mock.patch.object(D, "on_mac", return_value=True):
            self.assertFalse(D.at_server("127.0.0.1"))

    def test_switch_on_takes_the_trust_away(self):
        with TunnelSwitch():
            self.assertTrue(D.tunnel_may_run())
            self.assertFalse(D.at_server("127.0.0.1"))
            self.assertFalse(D.at_server("::1"))
            self.assertFalse(D.at_server("::ffff:127.0.0.1"))
            # the public pages' rate limit no longer waves 127.0.0.1 through either
            with mock.patch.dict(D._PUBLIC_RATE, t=D.time.time(), keys={}, all=0):
                answers = [D.public_rate_ok("127.0.0.1") for _ in range(D.PUBLIC_RATE_PER + 1)]
            self.assertFalse(answers[-1])

    def test_five_wrong_logins_from_127_0_0_1_lock_it_while_the_switch_is_on(self):
        with TunnelSwitch():
            for _ in range(5):
                self.assertFalse(D.APP.is_locked("127.0.0.1"))
                D.APP.login_failed("127.0.0.1")
            self.assertTrue(D.APP.is_locked("127.0.0.1"))
            # and a login through HTTP is refused, even with the right password
            c = harness.Client(harness.start())
            c.refresh()
            self.assertNotEqual(c.login(), 200)

    def test_with_the_switch_off_the_server_computer_is_never_locked(self):
        for _ in range(6):
            D.APP.login_failed("127.0.0.1")
        D.APP.locked = {}          # (the counter still locks; is_locked lets the server computer through)
        self.assertFalse(D.APP.is_locked("127.0.0.1"))


def fake_handler(ip, port):
    sent = []
    h = types.SimpleNamespace(ip=ip, client_address=(ip, port), https=False,
                              headers={"Host": "127.0.0.1:30815"},
                              send=lambda code, body, ctype=None, **kw: sent.append((code, body)),
                              route=lambda: ("/api/session", {}))
    return h, sent


class WindowsGate(unittest.TestCase):
    """Test 15: the pure part, with a made-up connection table (Linux CI can't call iphlpapi)."""

    AGENT = 4242

    def setUp(self):
        harness.owner()                     # a password exists, as it always does once the switch is on
        clear_lockouts()
        D.TUNNEL_REFUSED.update(act=0.0, note=0.0)
        self.notes = []
        self.acts = []
        p = mock.patch.object(D.APP.notifier, "add", side_effect=lambda *a, **kw: self.notes.append(a))
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(D, "activity", side_effect=lambda *a, **kw: self.acts.append((a, kw)))
        q.start()
        self.addCleanup(q.stop)
        w = mock.patch.object(D, "IS_WIN", True)
        w.start()
        self.addCleanup(w.stop)
        self.rows = [("127.0.0.1", 50001, "127.0.0.1", 30815, self.AGENT),     # the agent's side of a connection
                     ("127.0.0.1", 30815, "127.0.0.1", 50001, os.getpid()),    # the dashboard's side of it
                     ("127.0.0.1", 50002, "127.0.0.1", 30815, 777),            # the owner's browser
                     ("::1", 50003, "::1", 30815, self.AGENT),
                     ("192.168.1.20", 50004, "192.168.1.20", 30815, self.AGENT)]
        r = mock.patch.object(D, "win_tcp_rows", side_effect=lambda: list(self.rows))
        r.start()
        self.addCleanup(r.stop)

    def verdict(self, ip, port):
        return D.tunnel_peer_verdict(ip, port, self.AGENT)

    def test_pure_lookup(self):
        self.assertEqual(self.verdict("127.0.0.1", 50001), "agent")
        self.assertEqual(self.verdict("::ffff:127.0.0.1", 50001), "agent")
        self.assertEqual(self.verdict("::1", 50003), "agent")
        self.assertEqual(self.verdict("192.168.1.20", 50004), "agent", "the PC's own LAN address counts too")
        self.assertEqual(self.verdict("127.0.0.1", 50002), "ok", "another program")
        self.assertEqual(self.verdict("127.0.0.1", 30815), "ok", "the dashboard's own side is not a peer row")
        self.assertEqual(self.verdict("203.0.113.9", 50001), "ok", "a visitor from another computer")
        self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50001, 0), "ok", "no agent running: nothing to check")

    def test_table_error_refuses_local_peers_only(self):
        broken = mock.Mock(side_effect=OSError("boom"))
        with mock.patch.object(D.tlsgen, "local_ips", return_value=["127.0.0.1", "192.168.1.20"]):
            self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 1, self.AGENT, broken), "error")
            self.assertEqual(D.tunnel_peer_verdict("::1", 1, self.AGENT, broken), "error")
            self.assertEqual(D.tunnel_peer_verdict("192.168.1.20", 1, self.AGENT, broken), "error")
            self.assertEqual(D.tunnel_peer_verdict("192.168.1.77", 1, self.AGENT, broken), "ok")
            self.assertEqual(D.tunnel_peer_verdict("203.0.113.9", 1, self.AGENT, broken), "ok")
            self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 1, 0, broken), "ok", "not while the agent is off")
            # another network adapter of this PC (not in local_ips): the peer has the dashboard's own address
            self.assertEqual(D.tunnel_peer_verdict("172.30.1.1", 1, self.AGENT, broken, own_ip="172.30.1.1"), "error")
            self.assertEqual(D.tunnel_peer_verdict("172.30.1.9", 1, self.AGENT, broken, own_ip="172.30.1.1"), "ok")

    def test_a_local_peer_without_a_row_is_refused(self):
        # the program reset its side between the request and the table read: its rows are gone
        with mock.patch.object(D.tlsgen, "local_ips", return_value=["127.0.0.1", "192.168.1.20"]):
            self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50009, self.AGENT, lambda: []), "error")
            self.assertEqual(D.tunnel_peer_verdict("::1", 50009, self.AGENT, lambda: []), "error")
            self.assertEqual(D.tunnel_peer_verdict("192.168.1.20", 50009, self.AGENT, lambda: []), "error")
            self.assertEqual(D.tunnel_peer_verdict("172.30.1.1", 50009, self.AGENT, lambda: [], own_ip="172.30.1.1"),
                             "error")
            # another computer never has a row: let in, as before
            self.assertEqual(D.tunnel_peer_verdict("192.168.1.77", 50009, self.AGENT, lambda: []), "ok")
            self.assertEqual(D.tunnel_peer_verdict("203.0.113.9", 50009, self.AGENT, lambda: []), "ok")
        with mock.patch.object(D.tlsgen, "local_ips", side_effect=OSError("boom")):
            self.assertEqual(D.tunnel_peer_verdict("192.168.1.77", 50009, self.AGENT, lambda: []), "ok",
                             "a readable table with no row: only a known local address is refused")

    def test_any_row_of_the_program_decides_and_stale_rows_dont_count(self):
        rows = [("127.0.0.1", 50001, "127.0.0.1", 30900, 0),              # a stale row of an older connection
                ("127.0.0.1", 50001, "127.0.0.1", 30815, 777),            # another PID listed first
                ("127.0.0.1", 50001, "127.0.0.1", 30815, self.AGENT)]
        self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50001, self.AGENT, lambda: rows), "agent")
        self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50001, self.AGENT, lambda: rows, "127.0.0.1", 30815), "agent")
        # with the dashboard's own side known, a stale row to another port doesn't count as the peer's row
        stale = [("127.0.0.1", 50001, "127.0.0.1", 30900, 777)]
        self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50001, self.AGENT, lambda: stale, "127.0.0.1", 30815), "error")
        self.assertEqual(D.tunnel_peer_verdict("127.0.0.1", 50001, self.AGENT, lambda: stale), "ok")
        mine = [("127.0.0.1", 50001, "127.0.0.1", 30815, 777)]
        self.assertEqual(D.tunnel_peer_verdict("::ffff:127.0.0.1", 50001, self.AGENT, lambda: mine,
                                               "::ffff:127.0.0.1", 30815), "ok", "the owner's browser")

    def test_gate_refuses_the_agent_with_s16_and_notifies_once(self):
        with TunnelSwitch(pid=self.AGENT):
            for _ in range(3):
                h, sent = fake_handler("127.0.0.1", 50001)
                self.assertFalse(D.Handler.gate(h))
                self.assertEqual(sent, [(403, S16)])
        self.assertEqual(len(self.notes), 1, "N4 once per 6 hours")
        kind, title, text = self.notes[0][:3]
        self.assertEqual(kind, "network")
        self.assertEqual(title, "The tunnel points at the dashboard")
        self.assertEqual(text, "Someone came in through the playit.gg tunnel and reached the dashboard. It was refused. "
                               "On playit.gg, change the tunnel's local port to your game port (30814).")
        self.assertEqual(len(self.acts), 1, "one activity line a minute")
        self.assertEqual(self.acts[0][0][:2], ("tunnel", "Refused a request that came through the playit.gg tunnel"))
        self.assertIs(self.acts[0][1]["ok"], False)
        # six hours later: once more
        D.TUNNEL_REFUSED["note"] -= 6 * 3600
        D.TUNNEL_REFUSED["act"] -= 60
        with TunnelSwitch(pid=self.AGENT):
            h, sent = fake_handler("127.0.0.1", 50001)
            self.assertFalse(D.Handler.gate(h))
        self.assertEqual((len(self.notes), len(self.acts)), (2, 2))

    def test_gate_lets_other_programs_and_other_computers_through(self):
        with TunnelSwitch(pid=self.AGENT):
            h, sent = fake_handler("127.0.0.1", 50002)
            self.assertTrue(D.Handler.gate(h), sent)
            self.assertEqual(sent, [])
        self.assertEqual(self.notes, [])

    def test_gate_fails_closed_for_local_peers_when_the_table_cant_be_read(self):
        self.rows = None
        with mock.patch.object(D, "win_tcp_rows", side_effect=OSError("boom")), TunnelSwitch(pid=self.AGENT):
            h, sent = fake_handler("127.0.0.1", 50002)
            self.assertFalse(D.Handler.gate(h))
            self.assertEqual(sent, [(403, S16)])
        self.assertEqual(self.notes, [], "no 'points at the dashboard' alarm for a table error")

    def test_nothing_is_checked_while_the_switch_or_the_agent_is_off(self):
        with mock.patch.object(D, "win_tcp_rows", side_effect=AssertionError("table read while off")):
            for on, pid in ((False, 0), (True, 0)):
                with TunnelSwitch(on=on, pid=pid):
                    self.assertEqual(D.tunnel_agent_pid(), 0)
                    h, sent = fake_handler("127.0.0.1", 50001)
                    self.assertTrue(D.Handler.gate(h), sent)
        # (tunnel-agent review) switched off, but a program of ours that couldn't be stopped still runs: still checked
        with TunnelSwitch(on=False, pid=self.AGENT):
            self.assertEqual(D.tunnel_agent_pid(), self.AGENT)

    def test_only_windows_checks(self):
        with mock.patch.object(D, "IS_WIN", False), TunnelSwitch(pid=self.AGENT):
            self.assertEqual(D.tunnel_agent_pid(), 0)

    def test_the_answer_is_kept_for_the_connection(self):
        calls = []
        with mock.patch.object(D, "win_tcp_rows", side_effect=lambda: calls.append(1) or list(self.rows)), \
                TunnelSwitch(pid=self.AGENT):
            h, sent = fake_handler("127.0.0.1", 50002)
            for _ in range(4):
                self.assertTrue(D.Handler.gate(h))
        self.assertEqual(len(calls), 1)


@unittest.skipUnless(os.name == "nt", "reads the real Windows connection table")
class WindowsGateForReal(unittest.TestCase):
    """The real table on this PC: this test process plays the playit.gg program (its own PID), so its
    own request to the dashboard must be refused - and let through when another PID is the agent."""

    def setUp(self):
        self.base = harness.start()
        harness.owner()
        D.TUNNEL_REFUSED.update(act=0.0, note=0.0)
        p = mock.patch.object(D.APP.notifier, "add")
        self.note = p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(D, "activity")
        q.start()
        self.addCleanup(q.stop)

    def get(self):
        try:
            with urllib.request.urlopen(self.base + "/api/session", timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_the_tables_own_rows_are_read(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        c = socket.create_connection(srv.getsockname())
        try:
            ip, port = c.getsockname()
            rows = D.win_tcp_rows()
            self.assertIn(os.getpid(), [r[4] for r in rows if r[0] == ip and r[1] == port])
            self.assertEqual(D.tunnel_peer_verdict(ip, port, os.getpid()), "agent")
        finally:
            c.close()
            srv.close()

    def test_a_request_from_the_agent_process_is_refused(self):
        with TunnelSwitch(pid=os.getpid()):
            self.assertEqual(self.get(), (403, S16))
        self.assertEqual(self.note.call_count, 1)
        with TunnelSwitch(pid=os.getpid() + 100000):
            self.assertEqual(self.get()[0], 200)
        self.assertEqual(self.get()[0], 200)



class ResetLogin(unittest.TestCase):
    """Windows "Reset-Dashboard-Login" removes the password and sends the owner to http://localhost:30815 to make
    a new one. While the switch is on, 127.0.0.1 isn't trusted to do that, so the reset turns the switch off and
    stops the program too - otherwise nobody could ever log in again."""

    def test_the_reset_turns_the_tunnel_off(self):
        with open(os.path.join(harness.ROOT, "windows", "install.ps1"), encoding="utf-8-sig") as f:
            src = f.read()
        reset = src[src.rindex("if ($ResetLogin) {"):src.rindex("if ($Update) {")]
        self.assertIn("$d.tunnel_on = $false", reset)
        self.assertIn("Stop-Tunnel $dir", reset)
        self.assertLess(reset.index("$d.tunnel_on = $false"), reset.index("Start-ScheduledTask -TaskName $DashTask"))
        self.assertLess(reset.index("Stop-Tunnel $dir"), reset.index("Start-ScheduledTask -TaskName $DashTask"))
        # the dashboard is stopped before its settings are edited: while it runs it writes the file again from
        # memory and could switch the tunnel back on
        self.assertLess(reset.index("Stop-Dashboard"), reset.index("$d = Get-Content $j -Raw"))
        self.assertLess(reset.index("Stop-Tunnel $dir"), reset.index("$d = Get-Content $j -Raw"))
        self.assertLess(reset.index("} finally {"), reset.index("Start-ScheduledTask -TaskName $DashTask"))

    def test_why_new_password_needs_the_switch_off(self):
        harness.start()
        with TunnelSwitch():
            self.assertFalse(D.at_server("127.0.0.1"), "no setup from 127.0.0.1 while the switch is on")
        with TunnelSwitch(on=False):
            self.assertTrue(D.at_server("127.0.0.1"), "setup works again once the reset turned it off")


if __name__ == "__main__":
    unittest.main()
