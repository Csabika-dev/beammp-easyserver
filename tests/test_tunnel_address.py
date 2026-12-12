"""Join without port forwarding (tunnel), part 3: the addresses players use, the checks, and CGNAT detection
(spec tests 8, 9 and 11, plus the two new routes).

Nothing leaves this computer: name lookups (public_host / public_addr) are replaced, the public IP is made up, the
"test connection" goes to a socket opened here on 127.0.0.1, and the router is only ever a value in upnp_state."""
import copy
import json
import os
import shutil
import socket
import threading
import time
import unittest
from unittest import mock

import harness
from harness import D

TUNNEL_KEYS = ("tunnel_on", "tunnel_ok", "tunnel_addrs", "tunnel_key_set", "tunnel_version")
A_ADDR = "abc.gl.at.ply.gg:12345"

S1 = "Turn on \"Join without port forwarding\" first."
S10 = "The address must look like name.gl.at.ply.gg:12345 - a host name and the port, without http://."
S11 = "The port must be a number from 1 to 65535."
S12 = "%s doesn't point to an internet address. Use the address playit.gg shows."
S13 = "Unknown server."
T_N1 = "On - players join at %s through playit.gg instead of your home address"
T_N2 = ("Nothing answers at %s. Check that the playit.gg program runs (Health → Join without port forwarding) "
        "and that the tunnel on playit.gg points to local port %d.")
T_N3 = ("Your router's internet address (%s) is shared by your provider with other homes (CGNAT). Port forwarding "
        "can't work on this connection - use a tunnel (Health → Join without port forwarding) or ask your "
        "provider for a public IPv4 address.")
T_N4 = ("Your router's internet address (%s) is a private address. Either another router sits in front of it "
        "(forward the port there too, or put one of them in bridge mode), or your provider shares addresses (CGNAT, "
        "then port forwarding can't work). A tunnel works in both cases.")
T_N5 = ("Your router says its internet address is %s, but the internet sees %s. Your provider probably uses CGNAT, "
        "or this computer uses a VPN. Port forwarding may not work - a tunnel does.")
T_H1 = "Players can reach the server through the tunnel."
T_H2 = "Nothing answers at the tunnel address."
T_H2_FIX = ("Check that the playit.gg program runs and that the tunnel points to local port %d - Health → Join "
            "without port forwarding.")
T_H3 = "The playit.gg program keeps stopping."
T_H3_FIX = "Check the secret key and that your playit Premium is active, on playit.gg."
T_H4 = "The playit.gg program file was changed, so it wasn't started."
T_H4_FIX = "Press Download again under Join without port forwarding."
T_H5 = "%s has no tunnel address, so friends need port forwarding for it."
T_H5_FIX = "Add a tunnel for it on playit.gg and paste the address."
T_H6 = "The playit.gg program runs."
T_D1 = "%s (through the playit.gg tunnel)."

RUNNING = {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}
_N = [0]


def make_server(port=30819):
    """A second server (B) on the harness dashboard; removed again by the returned call."""
    _N[0] += 1
    iid = "tunb%d" % _N[0]
    d = os.path.join(D.SERVERS_DIR, iid)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "ServerConfig.toml"), "w") as fh:
        fh.write('[General]\nName = "Server B"\nPort = %d\nAuthKey = ""\nMap = "/levels/gridmap_v2/info.json"\n'
                 'MaxPlayers = 8\nPrivate = true\n' % port)
    with D.LOCK:
        D.INSTANCES[iid] = D.Instance(iid, {"name": "Server B"})

    def gone():
        with D.LOCK:
            D.INSTANCES.pop(iid, None)
        shutil.rmtree(d, ignore_errors=True)
        D._TL.__dict__.pop("inst", None)
    return D.INSTANCES[iid], gone


def read_source():
    with open(D.__file__, encoding="utf-8") as f:
        return f.read()


def reset():
    D.APP.settings.update({k: copy.deepcopy(D.DEFAULT_SETTINGS[k]) for k in TUNNEL_KEYS})
    D.APP.settings.update({"relay_enabled": False, "relay_host": "", "relay_ports": {}, "relay_lan": "",
                           "statuspage_address": False})
    D.TUNNEL_TEST.update(t=-1e9, results={})
    D.APP.tunnel = D.TunnelRunner(D.APP)
    D._TL.__dict__.pop("inst", None)


# ----------------------------------------------------------------------------- test 8
class CleanAddress(unittest.TestCase):
    def test_accepted(self):
        for text, want in (("a.b.c:1", ("a.b.c", 1)),
                           ("[2001:db8::1]:5", ("2001:db8::1", 5)),
                           ("tcp://x.y:9/abc", ("x.y", 9)),
                           ("  https://Name.GL.at.ply.gg:12345/path?q#f ", ("name.gl.at.ply.gg", 12345)),
                           ("203.0.113.9:65535", ("203.0.113.9", 65535))):
            self.assertEqual(D.clean_tunnel_addr(text), want, text)
        self.assertEqual(D.fmt_addr(*D.clean_tunnel_addr("[2001:db8::1]:5")), "[2001:db8::1]:5")

    def test_refused(self):
        for text, err in (("a.b.c", S10), ("a.b.c:", S10), ("", S10), (None, S10), ("2001:db8::1:5", S10),
                          ("[a.b.c]:5", S10), ("[192.0.2.1]:5", S10), ("bad_host!:5", S10), ("user@a.b:5", S10),
                          ("-a.b:5", S10), ("a..b:5", S10), ("x" * 301 + ":5", S10),
                          ("a.b.c:0", S11), ("a.b.c:70000", S11), ("a.b.c:abc", S11), ("a.b.c:-1", S11),
                          ("a.b.c:123456", S11)):
            with self.assertRaises(ValueError, msg=repr(text)) as cm:
                D.clean_tunnel_addr(text)
            self.assertEqual(str(cm.exception), err, text)

    def test_the_texts(self):
        self.assertEqual(D.TUNNEL_T_ADDR, S10)
        self.assertEqual(D.TUNNEL_T_PORT, S11)
        self.assertEqual(D.TUNNEL_T_NOT_PUBLIC, S12)
        self.assertEqual(D.TUNNEL_T_UNKNOWN, S13)
        self.assertEqual(D.TUNNEL_MAX_ADDRS, 16)


class Base(unittest.TestCase):
    def setUp(self):
        self.owner = harness.owner()
        reset()
        self.addCleanup(reset)
        self.B, gone = make_server()
        self.addCleanup(gone)
        old_upnp = D.APP.upnp_state
        self.addCleanup(setattr, D.APP, "upnp_state", old_upnp)
        D.APP.upnp_state = None
        self.calls, self.notes = [], []

        def ctl(action, timeout=240, **kw):
            self.calls.append((action, dict(kw)))
            return harness.fake_control(action, timeout, **kw)
        for target, attr, kw in ((D, "control", {"side_effect": ctl}),
                                 (D.APP.notifier, "add", {"side_effect": lambda *a, **k: self.notes.append(a)}),
                                 (D, "public_ip", {"return_value": "198.51.100.7"}),
                                 (D, "lan_ip", {"return_value": "192.168.1.20"}),
                                 (D, "duck_host", {"return_value": ""}),
                                 (D, "_public_ip", {"side_effect": AssertionError("asked the internet")}),
                                 (D, "upnp_probe_state", {"side_effect": AssertionError("asked the router")})):
            p = mock.patch.object(target, attr, **kw)
            p.start()
            self.addCleanup(p.stop)

    def active(self, addrs=None):
        D.APP.settings.update({"tunnel_on": True, "tunnel_ok": "playit", "tunnel_key_set": True,
                               "tunnel_addrs": {"main": A_ADDR} if addrs is None else addrs})

    def user(self, name, role):
        self.owner.call("/api/users", {"action": "delete", "name": name})
        st, d, _ = self.owner.call("/api/users", {"action": "add", "name": name, "role": role, "password": name + "-password-1"})
        self.assertEqual(st, 200, d)
        self.addCleanup(self.owner.call, "/api/users", {"action": "delete", "name": name})
        c = harness.Client(self.owner.base)
        self.assertEqual(c.login(name + "-password-1", name), 200)
        return c


# ----------------------------------------------------------------------------- test 9
class Integration(Base):
    """Two servers: A (main) with a tunnel address, B without, no manual relay."""

    def test_addresses(self):
        A = D.INSTANCES["main"]
        self.assertIsNone(D.tunnel_addr(A), "not active yet")
        self.assertFalse(D.via_relay(A))
        self.active()
        self.assertEqual(D.game_address(A), ("abc.gl.at.ply.gg", 12345, True))
        self.assertTrue(D.via_relay(A) and D.via_tunnel(A))
        self.assertFalse(D.via_relay(self.B) or D.via_tunnel(self.B))
        self.assertEqual(D.game_address(self.B), ("198.51.100.7", 30819, False))
        self.assertFalse(D.relay_on(), "relay_on() is only the manual Hide my IP")
        for k in ("tunnel_key_set", "tunnel_on"):           # not active: the home address again
            D.APP.settings.update({k: False})
            self.assertEqual(D.game_address(A)[2], False, k)
            D.APP.settings.update({k: True})
        with mock.patch.object(D, "CONTAINER", "docker"):
            self.assertIsNone(D.tunnel_addr(A))
        D.APP.settings.update({"tunnel_addrs": {"main": "garbage"}})
        self.assertIsNone(D.tunnel_addr(A), "a broken saved value is ignored")

    def test_with_a_manual_relay_too(self):
        self.active()
        D.APP.settings.update({"relay_enabled": True, "relay_host": "relay.example.org", "relay_ports": {self.B.id: 40000}})
        self.assertEqual(D.game_address(D.INSTANCES["main"]), ("abc.gl.at.ply.gg", 12345, True), "the tunnel wins")
        self.assertEqual(D.game_address(self.B), ("relay.example.org", 40000, True))

    def test_invite_and_status_page(self):
        self.active()
        st, j, _ = self.owner.call("/api/invite")
        self.assertEqual(st, 200, j)
        self.assertIn("IP `abc.gl.at.ply.gg` port `12345`", j["text"])
        self.assertTrue(j["relay"])
        self.assertNotIn("198.51.100.7", j["text"])
        self.assertNotIn("server list", j["text"], "the list entry holds the home address, whose port is closed")
        self.assertFalse(D.join_info(D.INSTANCES["main"])["listed"], "a tunneled server isn't joined through the list")
        D.APP.settings.update({"statuspage_address": True})
        self.assertEqual(D.join_info(D.INSTANCES["main"])["address"], {"host": "abc.gl.at.ply.gg", "port": 12345})
        self.assertEqual(D.join_info(self.B)["address"], {"host": "198.51.100.7", "port": 30819})

    def test_upnp_and_guard_leave_out_only_the_tunneled_port(self):
        self.assertEqual(D.APP.upnp_ports(), [(30814, "TCP"), (30814, "UDP"), (30819, "TCP"), (30819, "UDP")])
        self.active()
        self.assertEqual(D.APP.upnp_ports(), [(30819, "TCP"), (30819, "UDP")])
        self.assertEqual(D.APP.guard_ports(), [30819])
        self.assertFalse(D.upnp_all_relayed())
        D.APP.settings.update({"tunnel_addrs": {"main": A_ADDR, self.B.id: "b.gl.at.ply.gg:2"}})
        self.assertEqual(D.APP.upnp_ports(), [])
        self.assertEqual(D.APP.guard_ports(), [])
        self.assertTrue(D.upnp_all_relayed())

    def test_upnp_closes_the_forward_when_an_address_arrives(self):
        class Gw:
            name, host, local_ip = "R", "192.168.1.1", "192.168.1.20"

            def __init__(s):
                s.deleted, s.added = [], []

            def external_ip(s):
                return "198.51.100.7"

            def get(s, port, proto):
                return None

            def add(s, port, proto):
                s.added.append((port, proto))
                return 3600

            def delete(s, port, proto):
                s.deleted.append((port, proto))
                return True
        gw = Gw()
        self.addCleanup(D.APP.settings.update, {"upnp_mapped": [], "upnp_on": False,
                                                "upnp_mode": D.APP.settings.get("upnp_mode")})
        D.APP.settings.update({"upnp_mode": "always", "upnp_mapped": [[30814, "TCP"], [30814, "UDP"], [30819, "TCP"], [30819, "UDP"]]})
        self.active()
        with mock.patch.object(D.APP, "upnp_gateway", return_value=gw):
            D.APP.upnp_apply()
        self.assertEqual(sorted(gw.deleted), [(30814, "TCP"), (30814, "UDP")])
        self.assertEqual(sorted(map(tuple, D.APP.settings.get("upnp_mapped"))), [(30819, "TCP"), (30819, "UDP")])

    def net(self, inst, tcp=True, deep=False, **kw):
        D.use_server(inst.id)
        cfg = {"General": {"Port": inst.port(), "Private": True}}
        with mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", lambda h, p, timeout=3.0: tcp), \
                mock.patch.object(D, "public_addr", return_value="203.0.113.5"):
            return D.network_check(cfg, RUNNING, deep)

    def test_network_check(self):
        self.active()
        b = self.net(self.B)
        names = [c["name"] for c in b["checks"]]
        self.assertIn("Public IP address", names)
        self.assertNotIn("Hide my IP", names)
        self.assertNotIn("Tunnel (playit.gg)", names)
        self.assertEqual(b["public_ip"], "198.51.100.7")
        self.assertIsNone(b["relay"])
        self.assertFalse(b["tunnel"])
        a = self.net(D.INSTANCES["main"])
        checks = {c["name"]: c for c in a["checks"]}
        self.assertEqual(checks["Tunnel (playit.gg)"]["detail"], T_N1 % A_ADDR)
        self.assertNotIn("Hide my IP", checks)
        self.assertEqual(checks["Reachable through the relay (quick test)"]["state"], "ok")
        self.assertIsNone(a["public_ip"], "the home address isn't shown on a page about the tunnel")
        self.assertEqual(a["relay"], A_ADDR)
        self.assertTrue(a["tunnel"])
        a = self.net(D.INSTANCES["main"], tcp=False)
        self.assertEqual({c["name"]: c for c in a["checks"]}["Reachable through the relay (quick test)"]["detail"],
                         T_N2 % (A_ADDR, 30814))

    def test_network_check_never_connects_to_a_tunnel_address_at_home(self):
        self.active({"main": "home.example.net:30814"})
        D.APP.settings.update({"relay_lan": None})          # the manual relay's old "anything goes" doesn't count
        opened = []
        D.use_server("main")
        with mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", lambda h, p, timeout=3.0: opened.append(h) or True), \
                mock.patch.object(D, "public_addr", return_value=None):
            D.network_check({"General": {"Port": 30814, "Private": True}}, RUNNING, False)
            self.assertFalse(D.relay_reach_ok("home.example.net"))
            self.assertFalse(D.relay_reach_ok("HOME.example.net"))
        self.assertNotIn("home.example.net", opened)

    def test_discord_start_reply(self):
        self.active()
        with mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)), \
                mock.patch.object(D, "online_names", return_value=[]), \
                mock.patch.object(D, "activity"), mock.patch.object(D.time, "sleep"):
            a = D.APP.bot.do_action(D.INSTANCES["main"], "restart", "tester")
            b = D.APP.bot.do_action(self.B, "restart", "tester")
        self.assertIn("join at `%s`" % A_ADDR, a)
        self.assertNotIn("join at", b)

    def health(self, inst, tcp=True):
        D.use_server(inst.id)
        with mock.patch.object(D, "internet_ok", return_value=True), \
                mock.patch.object(D, "beammp_backend_ok", return_value=True), \
                mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", lambda h, p, timeout=3.0: tcp), \
                mock.patch.object(D, "public_addr", return_value="203.0.113.5"), \
                mock.patch.object(D, "server_list_lookup", return_value={"listed": False}), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)):
            return {c["id"]: c for c in D.health_report()["checks"]}

    def test_health(self):
        self.active()
        ext = self.health(D.INSTANCES["main"])["external"]
        self.assertEqual((ext["state"], ext["detail"]), ("pass", T_H1))
        ext = self.health(D.INSTANCES["main"], tcp=False)["external"]
        self.assertEqual((ext["state"], ext["detail"], ext["fix"]), ("fail", T_H2, T_H2_FIX % 30814))
        self.assertEqual(D.HEALTH_GO["tunnel"], "network")
        tun = self.health(self.B)["tunnel"]               # B runs without an address; A has one
        self.assertEqual((tun["state"], tun["detail"], tun["fix"]), ("warn", T_H5 % "Server B", T_H5_FIX))
        self.assertNotIn("Test server", tun["detail"])
        self.assertNotIn("relay", self.health(self.B)["external"]["detail"])
        D.APP.settings.update({"tunnel_addrs": {"main": A_ADDR, self.B.id: "b.gl.at.ply.gg:2"}})
        for state, want in (("running", ("pass", T_H6, "")), ("crashing", ("warn", T_H3, T_H3_FIX)),
                            ("changed", ("fail", T_H4, T_H4_FIX))):
            with mock.patch.object(D.APP.tunnel, "state", return_value=state):
                tun = self.health(self.B)["tunnel"]
            self.assertEqual((tun["state"], tun["detail"], tun["fix"]), want, state)
        with mock.patch.object(D.APP.tunnel, "state", return_value="waiting"):
            self.assertNotIn("tunnel", self.health(self.B))
        D.APP.settings.update({"tunnel_on": False})
        with mock.patch.object(D.APP.tunnel, "state", return_value="changed"):
            self.assertNotIn("tunnel", self.health(self.B), "only while the switch is on")

    def test_cant_join(self):
        self.active()
        with mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)):
            D.use_server("main")
            a = {x["title"]: x for x in D.connection_doctor("")["findings"]}
            D.use_server(self.B.id)
            b = {x["title"]: x for x in D.connection_doctor("")["findings"]}
        self.assertEqual(a["The address to give friends"]["text"], T_D1 % A_ADDR)
        self.assertNotIn("Port forwarding not confirmed", a)
        self.assertIn("198.51.100.7:30819", b["The address to give friends"]["text"])
        self.assertIn("Port forwarding not confirmed", b)

    def test_overview(self):
        self.active()
        st, j, _ = self.owner.call("/api/overview")
        self.assertEqual(st, 200, j)
        self.assertEqual(j["relay"], A_ADDR)


# ----------------------------------------------------------------------------- test 11
class Nat(Base):
    def test_table(self):
        for wan, pip, want in (("100.64.0.1", None, "cgnat"), ("100.127.255.254", "1.1.1.1", "cgnat"),
                               ("10.1.2.3", None, "double"), ("172.16.5.5", "1.1.1.1", "double"),
                               ("192.168.0.2", None, "double"),
                               ("9.9.9.9", "1.0.0.1", "mismatch"), ("9.9.9.9", "9.9.9.9", "ok"),
                               ("9.9.9.9", None, None), ("9.9.9.9", "192.168.1.1", None), ("9.9.9.9", "2001:4860::1", None),
                               (None, "1.1.1.1", None), ("", None, None), ("0.0.0.0", "1.1.1.1", None),
                               ("169.254.1.1", "1.1.1.1", None), ("nonsense", None, None), ("2001:4860::1", "1.1.1.1", None)):
            self.assertEqual(D.nat_kind(wan, pip), want, (wan, pip))

    def test_tips(self):
        self.assertEqual(D.nat_tip("cgnat", "100.64.0.1"), T_N3 % "100.64.0.1")
        self.assertEqual(D.nat_tip("double", "10.0.0.2"), T_N4 % "10.0.0.2")
        self.assertEqual(D.nat_tip("mismatch", "9.9.9.9", "1.0.0.1"), T_N5 % ("9.9.9.9", "1.0.0.1"))
        self.assertEqual(D.nat_tip("ok", "9.9.9.9", "9.9.9.9"), "")
        self.assertEqual(D.nat_tip(None, None), "")

    def check(self, wan, deep=False, mac=False, pip="198.51.100.7"):
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": wan, "local_ip": None}
        D.use_server("main")
        with mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D, "public_ip", return_value=pip), \
                mock.patch.object(D, "public_addr", return_value=None), \
                mock.patch.object(D, "on_mac", return_value=mac):       # (public_addr: made-up names, no DNS in tests)
            return D.network_check({"General": {"Port": 30814, "Private": True}}, RUNNING, deep)

    def test_network_check_tips(self):
        self.assertIn(T_N3 % "100.70.1.2", self.check("100.70.1.2")["tips"])
        self.assertIn(T_N4 % "10.0.0.2", self.check("10.0.0.2")["tips"])
        self.assertIn(T_N5 % ("9.9.9.9", "1.0.0.1"), self.check("9.9.9.9", pip="1.0.0.1")["tips"])
        r = self.check("9.9.9.9", pip="9.9.9.9")
        self.assertEqual(r["nat"], "ok")
        self.assertFalse([t for t in r["tips"] if "router's internet address" in t or "Your router says" in t])
        r = self.check("100.70.1.2", mac=True)
        self.assertIsNone(r["nat"], "not on a Mac")
        self.assertNotIn(T_N3 % "100.70.1.2", r["tips"])
        with mock.patch.object(D, "CONTAINER", "docker"):
            self.assertNotIn(T_N3 % "100.70.1.2", self.check("100.70.1.2")["tips"])
        self.active()
        self.assertNotIn(T_N3 % "100.70.1.2", self.check("100.70.1.2")["tips"], "not through the tunnel")
        D.APP.upnp_state = None
        self.assertIsNone(D.nat_now()[0], "nothing known, nothing asked")

    def test_health_fix_and_cant_join(self):
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": "100.70.1.2", "local_ip": None}
        D.use_server("main")
        with mock.patch.object(D, "internet_ok", return_value=True), \
                mock.patch.object(D, "beammp_backend_ok", return_value=True), \
                mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)):
            ext = {c["id"]: c for c in D.health_report()["checks"]}["external"]
            f = D.connection_doctor("")["findings"]
        self.assertEqual(ext["state"], "warn")
        self.assertTrue(ext["fix"].endswith(" " + T_N3 % "100.70.1.2"), ext["fix"])
        cg = [x for x in f if x["title"] == "Your internet uses CGNAT"]
        self.assertEqual(len(cg), 1)
        self.assertEqual((cg[0]["state"], cg[0]["text"]), ("fail", T_N3 % "100.70.1.2"))
        self.assertFalse([x for x in f if x["title"] == "Port forwarding not confirmed"])
        D.APP.upnp_state["external_ip"] = "10.0.0.2"
        with mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)):
            f = {x["title"]: x for x in D.connection_doctor("")["findings"]}
        self.assertEqual((f["Two routers in a row"]["state"], f["Two routers in a row"]["text"]), ("warn", T_N4 % "10.0.0.2"))
        self.assertIn("Port forwarding not confirmed", f)

    def test_get_upnp_sends_the_kind(self):
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": "10.0.0.2", "local_ip": None}
        st, j, _ = self.owner.call("/api/upnp")
        self.assertEqual(st, 200, j)
        self.assertEqual(j["nat"], "double")
        self.assertFalse(j["relay"])
        st, j, _ = self.owner.call("/api/tunnel")
        self.assertEqual(j["nat"], "double")

    def test_full_check_asks_the_router_once(self):
        probed = []

        def probe():
            probed.append(1)
            D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": "100.70.1.2",
                                "local_ip": None, "probe": True}
            return D.APP.upnp_state
        with mock.patch.object(D, "upnp_probe_state", side_effect=probe):
            D.nat_probe()
            D.nat_probe()
            self.assertEqual(probed, [1], "only while nobody asked the router yet")
            D.APP.upnp_state = None
            with mock.patch.object(D, "on_mac", return_value=True):
                D.nat_probe()
            self.active({self.B.id: "b.gl.at.ply.gg:2", "main": A_ADDR})
            D.use_server("main")
            D.nat_probe()
            self.assertEqual(probed, [1], "not on a Mac, not through the tunnel")
        src = read_source()
        for route in ("    def get_health(self, q):", "    def get_network(self, q):"):
            body = src[src.index(route):src.index("\n    def ", src.index(route) + 10)]
            self.assertIn('if q.get("deep") == "1":\n            nat_probe()', body, route)
        self.assertIn("return upnp_probe_state()", src[src.index("    def _upnp_probe(self):"):][:200])


# ----------------------------------------------------------------------------- the two routes
class AddressRoute(Base):
    def save(self, addrs, client=None):
        return (client or self.owner).call("/api/tunnel/address", {"addrs": addrs})

    def test_needs_the_switch(self):
        st, j, _ = self.save({"main": A_ADDR})
        self.assertEqual((st, j.get("error")), (400, S1))
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {})
        st, j, _ = self.owner.call("/api/tunnel/test")
        self.assertEqual((st, j.get("error")), (400, S1))

    def test_save_check_and_remove(self):
        D.APP.settings.update({"tunnel_on": True, "tunnel_ok": "playit"})
        with mock.patch.object(D, "public_host", return_value=True) as ph:
            st, j, _ = self.save({"main": " tcp://ABC.gl.at.ply.gg:12345/x ", self.B.id: "[2001:db8::1]:5"})
            self.assertEqual(st, 200, j)
            self.assertEqual(j["note"], "Saved.")
            self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR, self.B.id: "[2001:db8::1]:5"})
            self.assertEqual(sorted(c.args[0] for c in ph.call_args_list), ["2001:db8::1", "abc.gl.at.ply.gg"])
            rows = {r["id"]: r for r in j["tunnel"]["servers"]}
            self.assertEqual((rows["main"]["address"], rows[self.B.id]["address"]), (A_ADDR, "[2001:db8::1]:5"))
            st, j, _ = self.save({self.B.id: ""})               # only the servers named change
            self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR})
            for bad, err in (({"main": "abc"}, S10), ({"main": "a.b:70000"}, S11), ({"nope": A_ADDR}, S13),
                             ({"main": 5}, S10), ("x", "Bad request"), ({"main": "http://"}, S10)):
                st, j, _ = self.save(bad)
                self.assertEqual((st, j.get("error")), (400, err), bad)
            self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR}, "a refused save changes nothing")
        st, j, _ = self.save({"main": "192.168.1.1:30814"})      # a real check: a literal address, no lookup
        self.assertEqual((st, j.get("error")), (400, S12 % "192.168.1.1:30814"))
        with mock.patch.object(D, "public_host", return_value=False):
            st, j, _ = self.save({self.B.id: "home.example.net:5"})
        self.assertEqual((st, j.get("error")), (400, S12 % "home.example.net:5"))
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR})

    def test_too_many_and_deleted_servers(self):
        D.APP.settings.update({"tunnel_on": True, "tunnel_addrs": {"gone": "x.y:1", "main": A_ADDR}})
        with mock.patch.object(D, "public_host", return_value=True):
            st, j, _ = self.save({self.B.id: "b.c:2"})
            self.assertEqual(st, 200, j)
            self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR, self.B.id: "b.c:2"},
                             "a deleted server's address goes at the next save")
            with mock.patch.object(D, "TUNNEL_MAX_ADDRS", 1):
                st, j, _ = self.save({self.B.id: "b.c:3"})
            self.assertEqual((st, j.get("error")), (400, D.TUNNEL_T_TOO_MANY))

    def test_pages_refresh_and_activity(self):
        D.APP.settings.update({"tunnel_on": True})
        D._PUBLIC_IP["t"], D._STATUS_CACHE["t"] = 99, 99
        with mock.patch.object(D, "public_host", return_value=True):
            st, j, _ = self.save({"main": A_ADDR})
        self.assertEqual(st, 200, j)
        self.assertEqual((D._PUBLIC_IP["t"], D._STATUS_CACHE["t"]), (0, 0))
        self.assertEqual(D.ACTION_LABELS["/api/tunnel/address"], "Changed the tunnel addresses")
        got = None
        for _ in range(100):
            rows = D.read_activity(1)
            got = rows[0]["action"] if rows else None
            if got == "Changed the tunnel addresses":
                break
            time.sleep(0.02)
        self.assertEqual(got, "Changed the tunnel addresses")
        self.assertNotIn("abc.gl", json.dumps(D.read_activity(5)))

    def test_roles_and_container(self):
        D.APP.settings.update({"tunnel_on": True, "tunnel_addrs": {"main": A_ADDR}})
        for role in ("viewer", "moderator"):
            c = self.user("tad" + role[:3], role)
            self.assertEqual(c.call("/api/tunnel/test")[0], 403, role)
            self.assertEqual(self.save({"main": "x.y:1"}, c)[0], 403, role)
        a = self.user("tadadm", "admin")
        self.assertEqual(self.save({"main": "x.y:1"}, a)[0], 403)
        with mock.patch.object(D, "public_addr", return_value=None):
            st, j, _ = a.call("/api/tunnel/test")
        self.assertEqual(st, 200, j)
        st, r, _ = self.owner.call("/api/roles", {"action": "save", "name": "Everything", "perms": list(D.PERM_IDS)})
        self.assertEqual(st, 200, r)
        self.addCleanup(self.owner.call, "/api/roles", {"action": "delete", "id": r["id"]})
        c = self.user("tadcustom", r["id"])
        self.assertEqual(self.save({"main": "x.y:1"}, c)[0], 403)
        self.assertEqual(D.perm_group("POST", "/api/tunnel/address"), "owner")
        self.assertNotIn("/api/tunnel/address", D._PG_EXACT)
        self.assertEqual(D.required_role("GET", "/api/tunnel/test"), "admin")
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR})
        for r in ("/api/tunnel/address", "/api/tunnel/test"):
            self.assertIn(r, D.CONTAINER_OFF)
        c = harness.Client(self.owner.base)
        c.jar, c.op = self.owner.jar, self.owner.op               # logged in, but no X-ES-CSRF header
        self.assertEqual(c.call("/api/tunnel/address", {"addrs": {"main": "x.y:1"}})[0], 403)
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {"main": A_ADDR})


class TestRoute(Base):
    def setUp(self):
        super().setUp()
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.addCleanup(self.srv.close)
        self.port = self.srv.getsockname()[1]
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        self.closed = closed.getsockname()[1]
        closed.close()

    def test_side_by_side_once_every_ten_seconds(self):
        self.active({"main": "ok.example.net:%d" % self.port, self.B.id: "dead.example.net:%d" % self.closed})
        asked = []

        def addr(host):
            asked.append(host)
            return "127.0.0.1"
        with mock.patch.object(D, "public_addr", side_effect=addr):
            st, j, _ = self.owner.call("/api/tunnel/test")
            self.assertEqual(st, 200, j)
            rows = {r["id"]: r for r in j["results"]}
            self.assertTrue(rows["main"]["ok"])
            self.assertIsInstance(rows["main"]["ms"], int)
            self.assertEqual(rows["main"]["address"], "ok.example.net:%d" % self.port)
            self.assertEqual(rows["main"]["port"], 30814)
            self.assertFalse(rows[self.B.id]["ok"])
            self.assertIsNone(rows[self.B.id]["ms"])
            self.assertEqual(rows[self.B.id]["port"], 30819)
            self.assertFalse(j["cached"])
            self.assertEqual(sorted(asked), ["dead.example.net", "ok.example.net"], "looked up again before connecting")
            st, j2, _ = self.owner.call("/api/tunnel/test")        # again within 10 s: the same answer, no new test
            self.assertTrue(j2["cached"])
            self.assertEqual(len(asked), 2)
            self.assertEqual({r["id"]: r["ok"] for r in j2["results"]}, {"main": True, self.B.id: False})
            st, info, _ = self.owner.call("/api/tunnel")
            self.assertTrue({r["id"]: r for r in info["servers"]}["main"]["test"]["ok"])
            D.TUNNEL_TEST["t"] -= 11
            st, j3, _ = self.owner.call("/api/tunnel/test")
            self.assertFalse(j3["cached"])
            self.assertEqual(len(asked), 4)

    def test_never_connects_inside_the_home(self):
        self.active({"main": "127.0.0.1:%d" % self.port, self.B.id: "192.168.1.1:30814"})
        with mock.patch.object(D, "tcp_open", side_effect=AssertionError("connected")):
            st, j, _ = self.owner.call("/api/tunnel/test")
        self.assertEqual(st, 200, j)
        self.assertEqual([(r["ok"], r["public"]) for r in j["results"]], [(False, False), (False, False)])
        self.assertIsNone(D.public_addr("10.0.0.1"))
        self.assertEqual(D.public_addr("9.9.9.9"), "9.9.9.9")

    def test_six_second_budget(self):
        self.active({"main": "slow.example.net:1", self.B.id: "slow2.example.net:2"})

        def slow(host, port, timeout=3.0):
            time.sleep(9)
            return True
        t0 = time.time()
        with mock.patch.object(D, "public_addr", return_value="203.0.113.5"), mock.patch.object(D, "tcp_open", side_effect=slow):
            st, j, _ = self.owner.call("/api/tunnel/test")
        self.assertLess(time.time() - t0, 8)
        self.assertEqual(st, 200, j)
        self.assertEqual([r["ok"] for r in j["results"]], [False, False])

    def test_the_route_uses_one_lookup_for_check_and_connection(self):
        src = read_source()
        run = src[src.index("def tunnel_test_run():"):src.index("def tunnel_addresses_changed(")]
        self.assertIn("ip = public_addr(j[\"host\"])", run)
        self.assertIn("tcp_open(ip, j[\"rport\"], timeout=5)", run)
        self.assertNotIn("tcp_open(j[\"host\"]", run)


# ----------------------------------------------------------------------------- review additions
class Review(Base):
    def http_health(self, client):
        with mock.patch.object(D, "internet_ok", return_value=True), \
                mock.patch.object(D, "beammp_backend_ok", return_value=True), \
                mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", return_value=True), \
                mock.patch.object(D, "public_addr", return_value="203.0.113.5"), \
                mock.patch.object(D, "server_list_lookup", return_value={"listed": False}), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(RUNNING)), \
                mock.patch.object(D.APP.tunnel, "state", return_value="crashing"):
            st, j, _ = client.call("/api/health")
        self.assertEqual(st, 200, j)
        return {c["id"]: c for c in j["checks"]}

    def test_health_tunnel_check_only_for_admins_and_the_owner(self):
        self.active()
        self.assertEqual(self.http_health(self.owner)["tunnel"]["detail"], T_H3)
        self.assertEqual(self.http_health(self.user("tarvadm", "admin"))["tunnel"]["detail"], T_H3)
        for role in ("viewer", "moderator"):
            checks = self.http_health(self.user("tarv" + role[:3], role))
            self.assertNotIn("tunnel", checks, role)
            self.assertIn("external", checks, role)

    def wait_follow(self, calls, n):
        for _ in range(200):
            if len(calls) >= n:
                return
            time.sleep(0.01)

    def test_router_and_guard_follow_the_switch(self):
        calls = []
        with mock.patch.object(D, "tunnel_addresses_changed", side_effect=lambda app: calls.append(1)):
            self.active()
            st, j, _ = self.owner.call("/api/tunnel/switch", {"on": False})
            self.assertEqual(st, 200, j)
            self.wait_follow(calls, 1)
            self.assertEqual(calls, [1], "the tunnel stopped counting: the forwards come back at once")
            st, j, _ = self.owner.call("/api/tunnel/switch", {"on": False})      # no change: nothing more
            time.sleep(0.1)
            self.assertEqual(calls, [1])
            D.tunnel_follow(D.tunnel_active())
            time.sleep(0.05)
            self.assertEqual(calls, [1])
            D.tunnel_follow(not D.tunnel_active())
            self.wait_follow(calls, 2)
            self.assertEqual(calls, [1, 1])

    def test_address_save_follows_a_switch_turned_off_meanwhile(self):
        D.APP.settings.update({"tunnel_on": True})
        real = D.public_host

        def off_then_yes(host):
            D.APP.settings.update({"tunnel_on": False})          # the owner turned it off in another tab
            return True
        with mock.patch.object(D, "public_host", side_effect=off_then_yes):
            st, j, _ = self.owner.call("/api/tunnel/address", {"addrs": {"main": A_ADDR}})
        self.assertIs(D.public_host, real)
        self.assertEqual((st, j.get("error")), (400, S1))
        self.assertEqual(D.APP.settings.get("tunnel_addrs"), {})

    def test_no_new_ip_note_for_a_tunneled_main_server(self):
        old = {k: D.APP.state.get(k) for k in ("addr_pub", "addr_lan")}
        self.addCleanup(D.APP.state.update, old)
        self.addCleanup(setattr, D.APP, "addr_next", 0)

        def tick():
            D.APP.state.update({"addr_pub": "203.0.113.1", "addr_lan": None})
            D.APP.addr_next = 0
            del self.notes[:]
            with mock.patch.object(D.tlsgen, "local_ips", return_value=["192.168.1.20"]), \
                    mock.patch.object(D.APP, "save_state"):
                D.APP.addr_tick()
            return [n for n in self.notes if n[1] == "Your public IP address changed"]
        self.assertEqual(len(tick()), 1, "without the tunnel: as in 1.22")
        self.active()
        self.assertEqual(tick(), [], "friends keep the playit.gg address")
        self.active({self.B.id: "b.gl.at.ply.gg:2"})            # only B goes through the tunnel: main still warns
        self.assertEqual(len(tick()), 1)


if __name__ == "__main__":
    unittest.main()
