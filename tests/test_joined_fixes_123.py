"""1.23.0, the six features seen together: fixes on the dashboard side that belong to no single feature's test file.
The guard's ports and "only when needed" UPnP following the tunnel, the status page card and the join doctor naming
the tunnel, role rewards and the reserved-places role, and how a player gets a new link code. (The reward routes'
own part is in test_roles_routes.py.)

Nothing leaves this computer (test_tunnel_address.Base replaces the public IP, the router and the root helper)."""
import os
import threading
import unittest
from unittest import mock

import harness
import test_tunnel_address as ta
from harness import D

T_CGNAT = ("Port forwarding can't work on this connection - use a tunnel (Health page → Join without port forwarding) "
           "or ask your provider for a public IPv4 address.")
ROLE = "400000000000000001"


class GuardAndRouter(ta.Base):
    def one_guard_pass(self):
        """guard_loop() until its second sleep (only this thread's sleep is cut short)."""
        me, n, real = threading.get_ident(), [0], D.time.sleep

        def sleep(secs):
            if threading.get_ident() != me:
                return real(secs)
            n[0] += 1
            if n[0] > 1:
                raise KeyboardInterrupt
        with mock.patch.object(D.time, "sleep", sleep), mock.patch.object(D.guard, "connections", return_value=[]), \
                mock.patch.object(D, "on_mac", return_value=False), mock.patch.object(D.APP, "guard_apply") as apply:
            with self.assertRaises(KeyboardInterrupt):
                D.APP.guard_loop()
        return apply.call_count

    def test_the_guards_ports_follow_a_tunnel_that_stopped_counting_by_itself(self):
        app = D.APP
        self.addCleanup(setattr, app, "guard_applied", app.guard_applied)
        self.addCleanup(app.settings.update, {"guard_on": app.settings.get("guard_on")})
        app.settings.update({"guard_on": True})
        self.active()
        ips = tuple(app.guard.block_list())
        self.assertEqual(app.guard_ports(), [30819], "the tunneled server's port is left out")
        app.guard_applied = ((30819,), ips)
        self.assertFalse(app.guard_stale(app.guard_ports()))
        self.assertEqual(self.one_guard_pass(), 0, "nothing changed: the firewall is left alone")
        # the runner found no key (win_start, helper_facts): no route ran, tunnel_active() just flipped
        app.settings.update({"tunnel_key_set": False})
        self.assertEqual(app.guard_ports(), [30814, 30819])
        self.assertTrue(app.guard_stale(app.guard_ports()))
        self.assertEqual(self.one_guard_pass(), 1, "the port that is reached directly again is watched again")
        # ... and the block list alone still counts, as before
        app.guard_applied = ((30814, 30819), ips + ("203.0.113.9",))
        self.assertTrue(app.guard_stale([30814, 30819]))
        app.guard_applied = None
        self.assertEqual(app.guard_stale([]), bool(ips))

    def test_only_when_needed_doesnt_run_every_tick_while_every_server_is_tunneled(self):
        app = D.APP
        keys = ("upnp_on", "upnp_mode", "upnp_mapped", "upnp_open_until")
        self.addCleanup(app.settings.update, {k: app.settings.get(k) for k in keys})
        app.settings.update({"upnp_on": True, "upnp_mode": "needed", "upnp_mapped": [], "upnp_open_until": 0})
        self.active({"main": ta.A_ADDR, self.B.id: "b.gl.at.ply.gg:2"})
        app.upnp_state = {"t": D.now(), "ports": [], "error": None}          # just applied: no periodic run either
        with mock.patch.object(app, "upnp_players", return_value=2), mock.patch.object(app, "upnp_apply") as apply:
            app.upnp_tick()
            app.upnp_tick()
            self.assertEqual(apply.call_count, 0, "players are on, but no port would be forwarded")
            # a forward left open from before the tunnel: closed once, then quiet
            app.settings.update({"upnp_mapped": [[30814, "TCP"]]})
            apply.side_effect = lambda *a, **k: app.settings.update({"upnp_mapped": []})
            app.upnp_tick()
            app.upnp_tick()
            self.assertEqual(apply.call_count, 1)
        # one server without a tunnel address: opened for the players, as before
        self.active()
        with mock.patch.object(app, "upnp_players", return_value=2), mock.patch.object(app, "upnp_apply") as apply:
            app.upnp_tick()
            self.assertEqual(apply.call_count, 1)


class StatusPageCard(ta.Base):
    def test_the_card_knows_when_the_tunnels_address_is_shown(self):
        st, j, _ = self.owner.call("/api/statuspage")
        self.assertEqual((st, j["relay"], j["tunnel"], j["tunnel_all"]), (200, False, False, False))
        self.active()                                       # main has a tunnel address, server B has none
        j = self.owner.call("/api/statuspage")[1]
        self.assertEqual((j["relay"], j["tunnel"], j["tunnel_all"]), (False, True, False))
        self.active({"main": ta.A_ADDR, self.B.id: "b.gl.at.ply.gg:2"})
        j = self.owner.call("/api/statuspage")[1]
        self.assertEqual((j["relay"], j["tunnel"], j["tunnel_all"]), (False, True, True))
        D.APP.settings.update({"tunnel_on": False})         # saved addresses alone don't count
        j = self.owner.call("/api/statuspage")[1]
        self.assertEqual((j["tunnel"], j["tunnel_all"]), (False, False))

    def test_the_card_says_so(self):
        with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", "settings-cards.jsx"), encoding="utf-8") as f:
            src = f.read()
        with open(os.path.join(harness.ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            built = f.read()
        self.assertIn('d.relay ? "Your relay\'s address - your home IP stays hidden" : d.tunnel_all ? '
                      '"The tunnel\'s address - your home IP stays hidden" : d.tunnel ? ', src)
        for text in ("The tunnel's address - your home IP stays hidden",
                     "Servers with a tunnel address show that address. Your other servers show your home IP to anyone "
                     "with the link - give them a tunnel address or turn on Hide my IP first if that matters to you"):
            self.assertIn(text, src)
            self.assertIn(text, built)


class Cgnat(ta.Base):
    def test_the_join_doctor_names_the_tunnel_when_only_the_public_address_shows_cgnat(self):
        D.use_server("main")
        with mock.patch.object(D, "nat_now", return_value=("", None, None)), \
                mock.patch.object(D, "public_ip", return_value="100.64.1.2"), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda s: dict(ta.RUNNING)):
            f = [x for x in D.connection_doctor("")["findings"] if x["title"] == "Your internet uses CGNAT"]
        self.assertEqual(len(f), 1)
        self.assertEqual((f[0]["state"], f[0]["text"]), ("fail", T_CGNAT))
        self.assertIn("Join without port forwarding", f[0]["text"])
        self.assertNotIn("Hide your IP", f[0]["text"])

    def test_the_network_check_tip(self):
        src = ta.read_source()
        self.assertIn("port forwarding won't work. Use a tunnel (Health page → Join \"\n", src)
        self.assertEqual(src.count("or use a relay (Settings → Hide your IP)"), 0)


class RewardRoles(unittest.TestCase):
    """A reward must not give the role that hands out reserved places (as it must not give the role that decides who
    can join)."""

    def setUp(self):
        harness.start()
        self.inst = D.INSTANCES["main"]
        old = {k: self.inst.meta.get(k) for k in ("reserved", "discord_gate")}

        def back():
            for k, v in old.items():
                if v is None:
                    self.inst.meta.pop(k, None)
                else:
                    self.inst.meta[k] = v
        self.addCleanup(back)
        self.inst.meta.pop("discord_gate", None)
        self.roles = {"100": {"name": "@everyone", "position": 0, "perms": 0, "managed": False, "tags": False, "chan": 0},
                      ROLE: {"name": "VIP", "position": 3, "perms": 0, "managed": False, "tags": False, "chan": 0}}

    def reserved(self, on, role=ROLE):
        self.inst.meta["reserved"] = {"on": on, "places": 2, "admins": True, "team": True, "friends": [], "role": role}

    def test_the_reserved_role_of_a_server_with_reserved_places_on(self):
        self.reserved(True)
        self.assertEqual(D.rw_gate_roles(), {ROLE: "reserved"})
        self.assertEqual(D.rw_role_problem(ROLE, "100", self.roles, 9), "reserved")
        self.assertEqual(D.rw_role_problem(ROLE, "100", self.roles, 9, D.rw_gate_roles()), "reserved")
        self.assertEqual(D.RW_WHY["reserved"], "This role gives reserved places on a server (Config → Reserved places).")
        # every place that shows or acts on a problem reads RW_WHY[problem]
        self.assertEqual(set(D.RW_WHY), {"gone", "everyone", "managed", "danger", "channel", "above", "gate", "reserved"})

    def test_off_or_no_role_is_fine(self):
        self.reserved(False)
        self.assertEqual(D.rw_gate_roles(), {})
        self.assertIsNone(D.rw_role_problem(ROLE, "100", self.roles, 9))
        self.reserved(True, role="")
        self.assertEqual(D.rw_gate_roles(), {})

    def test_the_join_role_wins_and_a_plain_set_still_means_gate(self):
        self.reserved(True)
        self.inst.meta["discord_gate"] = {"on": False, "role": ROLE}
        self.assertEqual(D.rw_role_problem(ROLE, "100", self.roles, 9), "gate")
        self.assertEqual(D.rw_role_problem(ROLE, "100", self.roles, 9, {ROLE}), "gate")
        self.assertIsNone(D.rw_role_problem(ROLE, "100", self.roles, 9, set()))


class NewLinkCode(unittest.TestCase):
    """The texts that tell a player how to get a new link code name a way that works: joining again gives a code
    only while "Discord members only" is on."""

    def setUp(self):
        harness.start()
        self.c = harness.owner()
        self.inst = D.INSTANCES["main"]
        old_meta = {k: self.inst.meta.get(k) for k in ("discord_gate", "event_signup")}
        old_set = {k: D.APP.settings.get(k) for k in ("discord_bot", "discord_bot_guild")}
        old_links = D.read_json(D.DLINKS_FILE, {})

        def back():
            for k, v in old_meta.items():
                if v is None:
                    self.inst.meta.pop(k, None)
                else:
                    self.inst.meta[k] = v
            D.APP.settings.update(old_set)
            D.write_json(D.DLINKS_FILE, old_links)
        self.addCleanup(back)
        D.APP.settings.update({"discord_bot": True, "discord_bot_guild": "123456"})
        for k in ("discord_gate", "event_signup"):
            self.inst.meta.pop(k, None)
        for target, attr, kw in ((D, "signup_link_on", {"return_value": True}),
                                 (D, "rw_wake_if_used", {}), (D, "write_dgate_all", {})):
            p = mock.patch.object(target, attr, **kw)
            p.start()
            self.addCleanup(p.stop)
        self.rewards = False
        p = mock.patch.object(D, "rw_cfg", lambda: {"on": self.rewards, "per_min": 10, "gid": "", "rewards": []})
        p.start()
        self.addCleanup(p.stop)

    def texts(self):
        D.write_json(D.DLINKS_FILE, {"fay": {"name": "Fay", "uid": "3", "member": True, "roles": []}})
        st, r, _ = self.c.call("/api/discordgate/unlink", {"name": "Fay"})
        self.assertEqual(st, 200, r)
        return D.APP.bot.do_link("42", "alice_dc", [], "ZZZZZZ"), r["note"]

    def test_each_way(self):
        known = "❌ That code isn't known (or is older than 30 minutes). "
        self.assertEqual(D.dlink_new_code_how(), ("", []))
        self.assertEqual(self.texts(), (known + "Get a new one in the game.", "Unlinked Fay."))
        self.rewards = True
        self.assertEqual(self.texts(), (known + "Type /discord in the game for a new one.",
                                        "Unlinked Fay. They get a new code by typing /discord in the game."))
        self.inst.meta["event_signup"] = {"on": True}
        self.assertEqual(self.texts(), (known + "Type /discord or /event link in the game for a new one.",
                                        "Unlinked Fay. They get a new code by typing /discord or /event link in the game."))
        self.rewards = False
        self.assertEqual(self.texts()[1], "Unlinked Fay. They get a new code by typing /event link in the game.")
        # "Discord members only" on: joining again is what gives a code, as these texts always said
        self.inst.meta["discord_gate"] = {"on": True, "role": ""}
        self.assertEqual(self.texts(), (known + "Try to join the server again for a new one.",
                                        "Unlinked Fay. They get a new code the next time they try to join."))

    def test_without_the_bot_no_command_gives_a_code(self):
        self.rewards = True
        self.inst.meta["event_signup"] = {"on": True}
        with mock.patch.object(D, "signup_link_on", return_value=False):
            self.assertEqual(D.dlink_new_code_how(), ("", []))

    def test_the_unlink_question_on_the_card(self):
        with open(os.path.join(harness.ROOT, "dashboard", "ui", "src", "config.jsx"), encoding="utf-8") as f:
            src = f.read()
        # 1.26: the dashboard's own dialog (title + text) in place of confirm()
        self.assertIn('ask({ title: `Unlink ${name}?`, text: g.on ? "They get a new code the next time they try to join." : '
                      '"They need a new code to link again.", ok: "Unlink" })', src)


if __name__ == "__main__":
    unittest.main()
