"""Join without port forwarding (tunnel), part 4: the dashboard card, the docs and the Docker snippet.

String checks on the UI source and the built dashboard/webui.html (spec 9.1 texts exactly as written), the two small
answers the card reads (/api/network "nat_tip", /api/upnp "tunnel"), and the promises the docs must keep: the privacy
text word for word, no price as a number, links only to playit.gg or GitHub, and a fixed playit.gg image version that
matches the dashboard's pin. Nothing here leaves this computer."""
import os
import re
import unittest
from unittest import mock

import harness
from harness import D
from test_tunnel_address import Base, RUNNING, T_N3, T_N4, reset

ROOT = harness.ROOT
UI = os.path.join(ROOT, "dashboard", "ui", "src")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# spec 9.1, exactly as written (the ones with a value are checked up to and after the value)
UI_TEXTS = [
    "Join without port forwarding",
    "Your router can't forward ports, or your internet provider shares one address between many homes? A tunnel gives "
    "your server an internet address of its own. Friends join it like any other address and install nothing.",
    "Before you turn it on",
    "What to know about playit.gg",
    "The tunnel is run by playit.gg, a company that isn't part of EasyServer. Their program runs on this computer and "
    "keeps a connection open to their servers.",
    "All game traffic goes through playit.gg. They can see who connects and when, and could read what is sent.",
    "BeamMP needs TCP and UDP. playit.gg only offers that with playit Premium, a paid plan - see their website for the "
    "price. EasyServer gets no money from it.",
    "You make the playit.gg account yourself, on their website. The dashboard never sees your playit.gg password.",
    "Players get a little more lag, because the game traffic takes a detour through playit.gg's servers.",
    "On Windows the program runs with your account's rights, like any program you install. It could read your files "
    "and the keys the dashboard saved, and a tunnel made on playit.gg could reach other programs on this PC and devices "
    "on your home network. Keep your playit.gg account safe.",
    "It runs in a locked-down account that can't read your server or dashboard files. On this computer it can only "
    "reach your game ports, and on your home network only devices that have a public address of their own (and name "
    "lookups).",
    "If playit.gg changes its plans or is down, friends can't join through the tunnel until it's back - or until you "
    "turn this off and use port forwarding.",
    "I understand that the playit.gg program will run on this computer and that the game traffic goes through playit.gg.",
    "Turn on and download",
    " from github.com/playit-cloud/playit-agent. Before it runs - every time - the dashboard checks that the file is "
    "exactly the one EasyServer was tested with.",
    "Downloading the playit.gg program… ",
    "Connect it to your playit.gg account",
    "1. Open playit.gg, log in or make an account, and get playit Premium.",
    "2. Add an agent for a server without a screen (playit.gg calls it Docker or manual setup). It shows a secret key - "
    "copy it.",
    "3. Paste the secret key here. It's stored encrypted and never shown again.",
    "Agent secret key", "Save key", "Key saved.", "Change the key",
    "Make a tunnel for each server",
    "On playit.gg, add a tunnel to this agent: type TCP+UDP (or BeamMP), 1 port, local address 127.0.0.1, local port ",
    ". Then copy the address playit.gg shows and paste it here.",
    "Use the game port ", " only. Never make a tunnel to the dashboard's port (",
    ") or to anything else on this computer.",
    "Address for ", "e.g. name.gl.at.ply.gg:12345",
    "Paste it with the port. Leave empty if this server doesn't use the tunnel.",
    "Save addresses",
    "playit.gg program: running",
    "playit.gg program: stopped - it starts when a server starts",
    "playit.gg program: keeps stopping - check the secret key on playit.gg",
    "playit.gg program: the file was changed, so it wasn't started - press Download again",
    "playit.gg program: not downloaded yet",
    "Test now", "Testing…",
    " ms). UDP can't be tested from here - join once to be sure.",
    "Nothing answers. Is the server running, and does the tunnel on playit.gg point to local port ",
    "No tunnel address - friends need port forwarding for this server.",
    " is on the public BeamMP list. The list shows your home address, which players can't reach without port "
    "forwarding, and shows your home IP to everyone. Make it private and share the tunnel address instead.",
    "Open Config",
    "Turn off", "Remove the playit.gg program", "Download again",
    "Turn off the tunnel?", "Friends then need your home address and port forwarding again (if Automatic port forwarding "
    "is on, it opens the port by itself). Your playit.gg account and tunnels stay - delete them on playit.gg if you don't need them.",
    "Remove the playit.gg program and its key from this computer?", "To use the tunnel again you'll need a new secret key "
    "from playit.gg.",
    " on your router, so your home address can still be reached. To stop that, run the Mac installer again and don't "
    "let it open the port.",
    "Not available on this computer: playit.gg has no program for it.",
    "Not available here - see the README (Docker → Join without port forwarding).",
    "The tunnel is on (Health → Join without port forwarding). For servers with a tunnel address it takes over "
    "from the relay settings here.",
    "Friends can't reach you and you can't open ports? You can run playit.gg's own container next to this one - see "
    "the README (Docker → Join without port forwarding).",
    "Use a tunnel instead",
    "Only the owner can change this.",
    "Tunnel turned on - downloading the playit.gg program", "Tunnel turned off", "Addresses saved", "Removed",
    "Off", "On", "Problem", "Setting up", "Not available",
]

# 1.23.0: "Port forwarding or tunnel?", the two ways side by side (tunnel-choice.md C1-C16, exactly as written)
COMPARE_TEXTS = [
    "Two ways to let friends in",
    "Open a port on your router",
    "Free. EasyServer can open it for you if your router allows it (UPnP); otherwise you set it up once in the router.",
    "Won't work if your internet provider shares one address between many homes, or if you can't change your router's "
    "settings.",
    "Players connect to your home address and can see it. A public server shows it in the BeamMP list too.",
    "Nothing extra runs on this computer. EasyServer opens only the game port, never the dashboard.",
    "Tunnel through playit.gg",
    "Works without your router, even when your provider shares one address between many homes.",
    "Needs playit Premium, a paid plan from playit.gg. If it ends or playit.gg is down, friends can't join this way.",
    "Invites, the status page and Discord give the tunnel address instead of your home address. A public server's list "
    "entry still shows your home address.",
    "playit.gg sees every player's IP address and all game traffic.",
    "Their program runs on this computer with your account's rights. EasyServer checks the file before every start and "
    "keeps it away from the dashboard.",
    "Their program runs on this computer in a locked-down account. EasyServer checks the file before every start and "
    "keeps it away from the dashboard.",
    'All players arrive from one address, so "Max players from one internet connection" and the BeamMP-only guard '
    "can't tell them apart. Bans and the join check work by name and keep working.",
    "A little more lag, because the game traffic takes a detour through playit.gg's servers.",
    "Port forwarding or tunnel?",
    "Which should I pick?",
    " If you can change your router's settings, start with port forwarding: it's free and direct. Use the tunnel when "
    "port forwarding can't work for you. You can switch back at any time.",
    "Can't open a port? A tunnel is the other way in.",
    "Compare",
]
UI_TEXTS += COMPARE_TEXTS

PRIVACY = ("EasyServer doesn't run any tunnel or relay, and your game traffic never goes through the EasyServer project. "
           "If you turn on Join without port forwarding, the game traffic goes through playit.gg, a separate company: "
           "they see your players' IP addresses and when they connect, and could read what is sent. Your playit.gg "
           "password is only ever typed on playit.gg. The agent's secret key is stored encrypted on your computer and "
           "is never exported or backed up.")
PRICE = re.compile(r"[$€£]\s?\d|\d\s?(?:[$€£]|USD|EUR|dollars?|euros?)|/\s?month|per month|a month", re.I)


def tunnel_card_source():
    src = read("dashboard", "ui", "src", "health.jsx")
    a = src.index("function Tunnel()")
    return src[a:src.index("/* ---------------- server health report")]


def readme_tunnel_parts():
    r = read("README.md")
    guide = r[r.index('<summary id="join-without-port-forwarding">'):]
    guide = guide[:guide.index("</details>")]
    dock = r[r.index("#### Docker: Join without port forwarding"):r.index("#### Pterodactyl")]
    return guide, dock


class UiTexts(unittest.TestCase):
    def test_every_text_in_the_source_and_the_build(self):
        src = "\n".join(read("dashboard", "ui", "src", f) for f in ("health.jsx", "settings.jsx"))
        built = read("dashboard", "webui.html")
        for t in UI_TEXTS:
            self.assertIn(t, src, t)
            self.assertIn(t, built, "the build is older than the source: " + t)

    def test_search_entry(self):
        from_js = read("dashboard", "ui", "src", "search-places.js")
        self.assertRegex(from_js, r'\["network", "Join without port forwarding", "[^"]*tunnel[^"]*playit\.gg[^"]*cgnat')

    def test_the_card(self):
        c = tunnel_card_source()
        # the key field: a password field the browser doesn't fill or remember, emptied after saving
        self.assertRegex(c, r'<input type="password" autoComplete="off"[^>]*value=\{key\}')
        self.assertIn('setKey("")', c)
        # the checkbox gates the button
        self.assertIn("disabled={!agree ||", c)
        self.assertIn('{ on: true, accept: "playit" }', c)
        # the dashboard's own port in the warning, from the server's answer
        self.assertIn("${d.dashport}", c)
        # admins read only, lower roles see nothing (and never ask)
        self.assertIn('if (!who || err === "hide") return null;', c)
        self.assertIn("useEffect(() => { if (who && !container) load(); }, []);", c)
        # never a price, link only to playit.gg
        self.assertIsNone(PRICE.search(c), PRICE.search(c))
        self.assertEqual(set(re.findall(r'href="([^"]+)"', c)), {"https://playit.gg"})

    def test_roles_in_the_ui_helper(self):
        src = read("dashboard", "ui", "src", "health.jsx")
        self.assertIn('if (r && r.perms) return "";', src)
        # the role on THIS server decides (an extra account can be admin on one server and viewer on another)
        self.assertIn('const role = r ? r.role : ses.role || "owner";', src)
        self.assertIn('return role === "owner" ? "owner" : role === "admin" ? "admin" : "";', src)


class CardAnswers(Base):
    def test_network_check_sends_the_tip_for_the_port_forwarding_card(self):
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": "100.70.1.2", "local_ip": None}
        D.use_server("main")
        with mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", return_value=False):
            r = D.network_check({"General": {"Port": 30814, "Private": True}}, RUNNING, False)
            self.assertEqual(r["nat_tip"], T_N3 % "100.70.1.2")
            D.APP.upnp_state["external_ip"] = "10.0.0.2"
            self.assertEqual(D.network_check({"General": {"Port": 30814}}, RUNNING, False)["nat_tip"], T_N4 % "10.0.0.2")
            D.APP.upnp_state["external_ip"] = "198.51.100.7"
            self.assertEqual(D.network_check({"General": {"Port": 30814}}, RUNNING, False)["nat_tip"], "")

    def test_no_home_address_in_the_tip_when_this_server_uses_a_relay(self):
        """"mismatch" names the address the internet sees (the home IP): not on a page about the relay."""
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": "203.0.113.9", "local_ip": None}
        D.use_server("main")
        D.APP.settings.update({"relay_enabled": True, "relay_host": "relay.example.net"})
        with mock.patch.object(D, "listening", return_value=(True, True)),                 mock.patch.object(D, "tcp_open", return_value=True),                 mock.patch.object(D, "public_ip", return_value="198.51.100.7"), \
                mock.patch.object(D, "public_addr", return_value=None):     # the made-up relay name finds no address (no DNS in tests)
            r = D.network_check({"General": {"Port": 30814, "Private": True}}, RUNNING, False)
        self.assertEqual(r["nat_tip"], "")
        self.assertIsNone(r["public_ip"])
        self.assertNotIn("internet sees", repr(r["tips"]))
        self.assertNotIn("None", repr(r["tips"]))

    def test_upnp_says_when_the_tunnel_makes_it_unneeded(self):
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": None, "local_ip": None}
        st, j, _ = self.owner.call("/api/upnp")
        self.assertEqual(st, 200, j)
        self.assertFalse(j["tunnel"])
        self.active({"main": "abc.gl.at.ply.gg:12345", self.B.id: "def.gl.at.ply.gg:2345"})
        st, j, _ = self.owner.call("/api/upnp")
        self.assertTrue(j["relay"] and j["tunnel"], j)
        self.active({"main": "abc.gl.at.ply.gg:12345"})          # B still needs the router
        st, j, _ = self.owner.call("/api/upnp")
        self.assertFalse(j["relay"] or j["tunnel"], j)
        reset()
        D.APP.settings.update({"relay_enabled": True, "relay_host": "relay.example.net"})
        st, j, _ = self.owner.call("/api/upnp")
        self.assertTrue(j["relay"])
        self.assertFalse(j["tunnel"], "the manual relay keeps its own words")


class Docs(unittest.TestCase):
    def test_privacy_text_word_for_word(self):
        self.assertIn(PRIVACY, read("README.md"))
        self.assertIn(PRIVACY, read("PROTECT-YOUR-IP.md"))

    def test_the_old_promise_stays(self):
        g = read("PROTECT-YOUR-IP.md")
        self.assertIn("The project doesn't run any relay, and your game traffic never goes through the project or its author.", g)
        self.assertIn("## Only a few friends? A free mesh VPN also works", g)
        self.assertIn("Health → Join without port forwarding", g)

    def test_what_we_cant_promise_has_all_eight(self):
        guide, _ = readme_tunnel_parts()
        part = guide[guide.index("**What we can't promise:**"):]
        for n in range(1, 9):
            self.assertIn("\n%d. " % n, part)
        self.assertIn("Only a few friends?", guide)

    def test_no_price_no_free_and_only_known_links(self):
        guide, dock = readme_tunnel_parts()
        changelog = os.path.join(os.path.dirname(ROOT), "BEAMMP_EASYSERVER", "Work-in-progress", "changelog-draft", "tunnel.md")
        site = read("site", "src", "lang", "en.js")
        row = site[site.index('["Join without port forwarding"'):]
        row = row[:row.index("]],")]
        for name, text in (("README guide", guide), ("README Docker", dock), ("site", row)):
            self.assertIsNone(PRICE.search(text), (name, PRICE.search(text)))
            self.assertNotRegex(text.lower(), r"\bfree tunnel|tunnel is free|for free\b", name)
            for url in re.findall(r"\]\((https?://[^)\s]+)\)|(https?://[^\s)`\"]+)", text):
                u = url[0] or url[1]
                self.assertRegex(u, r"^https://(playit\.gg|github\.com)(/|$)", (name, u))
        self.assertIn("paid plan", guide)
        self.assertIn("paid plan", dock)
        if os.path.exists(changelog):                   # kept outside the repository, next to the other drafts
            with open(changelog, encoding="utf-8") as f:
                self.assertIsNone(PRICE.search(f.read()))

    def test_playit_compose_file_is_separate_and_pinned(self):
        """Spec 5.7 / WP4 wanted a commented service in docker-compose.yml. An older security test forbids
        network_mode anywhere in that file, so the snippet is its own override file that runs only when named."""
        main = read("docker", "docker-compose.yml")
        self.assertNotIn("playit", main)
        extra = read("docker", "docker-compose.playit.yml")
        img = re.findall(r"^\s*image: ghcr\.io/playit-cloud/playit-agent:(\S+)$", extra, re.M)
        self.assertEqual(img, [D.TUNNEL_AGENT["version"]], "one image, the same version as the dashboard's pin")
        self.assertNotIn("latest", extra)
        self.assertNotIn("@sha256", extra)
        self.assertIn('network_mode: "service:beammp"', extra)
        self.assertIn("SECRET_KEY_FILE: /run/secrets/playit", extra)
        self.assertIn("- ./playit-secret:/run/secrets/playit:ro", extra)
        for bad in ("privileged", "cap_add", "ports:", "docker.sock", "user: root", "SECRET_KEY:"):
            self.assertNotIn(bad, extra)
        self.assertIsNone(PRICE.search(extra))
        _, dock = readme_tunnel_parts()
        self.assertIn("ghcr.io/playit-cloud/playit-agent:%s" % D.TUNNEL_AGENT["version"], dock)
        self.assertIn("](docker/docker-compose.playit.yml)", dock)
        self.assertNotIn(":latest", dock)

    def test_compose_files_parse(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        doc = yaml.safe_load(read("docker", "docker-compose.playit.yml"))
        self.assertEqual(set(doc["services"]), {"playit"})
        self.assertEqual(doc["services"]["playit"]["network_mode"], "service:beammp")
        self.assertEqual(set(yaml.safe_load(read("docker", "docker-compose.yml"))["services"]), {"beammp"})


class PortOrTunnel(unittest.TestCase):
    """1.23.0: the owner chooses between port forwarding and the tunnel, with the differences side by side."""

    def test_texts_in_the_source_and_the_build(self):
        src, built = read("dashboard", "ui", "src", "health.jsx"), read("dashboard", "webui.html")
        for t in COMPARE_TEXTS:
            self.assertIn(t, src, t)
            self.assertTrue(t in built or t.replace('"', '\\"') in built, "the build is older than the source: " + t)

    def test_no_unmeasured_lag_number(self):
        self.assertNotIn("10-40", read("dashboard", "ui", "src", "health.jsx"))
        guide, _ = readme_tunnel_parts()
        self.assertIn("\n5. A little more lag: one detour through playit.gg's servers. It isn't measured, and it depends "
                      "on where you and your players are.", guide)
        self.assertNotIn("10-40", guide)

    def test_where_the_comparison_sits(self):
        c = tunnel_card_source()
        self.assertEqual(c.count("Two ways to let friends in"), 1, "built once, used in both states")
        self.assertIn('className="grid g2"', c)
        off = c[c.index("if (!d.on) return ("):]
        off = off[:off.index("</div>);")]
        self.assertLess(off.index("{compare}"), off.index("Before you turn it on"))
        self.assertLess(off.index("{compare}"), off.index('<input type="checkbox"'))
        self.assertLess(off.index('<input type="checkbox"'), off.index("Turn on and download"))
        on = c[c.index("const [scls, stext] = tunnelStatus(d.state);"):]
        self.assertIn('<summary className="small"><b>Port forwarding or tunnel?</b></summary>{compare}</details>', on)
        self.assertLess(on.index("Port forwarding or tunnel?"), on.index("What to know about playit.gg"))
        # not on the Docker card or the "not available" card
        self.assertNotIn("{compare}", c[:c.index("if (!d.on) return (")])

    def test_port_forwarding_line_is_gated(self):
        src = read("dashboard", "ui", "src", "health.jsx")
        pf = src[src.index("function PortForward("):src.index("/* ---------------- network check")]
        self.assertRegex(pf, r"\{tunnelRole\(\) && !d\.relay && !natLine && <div[^\n]*"
                             r"Can't open a port\? A tunnel is the other way in\.")
        mac = pf[pf.index("if (d.mac) {"):pf.index("const s = d.state || {}")]
        self.assertNotIn("Can't open a port?", mac)
        self.assertEqual(pf.count("onClick={toTunnel}"), 2, "the Compare button and Use a tunnel instead, never both shown")

    def test_no_price_in_the_new_texts(self):
        for t in COMPARE_TEXTS:
            self.assertIsNone(PRICE.search(t), t)
        site = read("site", "src", "lang", "en.js")
        row = site[site.index('["port-or-tunnel"'):]
        row = row[:row.index("]],")]
        self.assertIsNone(PRICE.search(row))
        self.assertNotRegex(row.lower(), r"\bfree tunnel|tunnel is free|for free\b")
        r = read("README.md")
        para = r[r.index("**Port forwarding or tunnel?**"):]
        para = para[:para.index("\n")]
        self.assertIsNone(PRICE.search(para))

    def test_readme_and_site(self):
        r = read("README.md")
        join = r[r.index('<summary id="let-friends-join-over-the-internet">'):]
        join = join[:join.index("</details>")]
        self.assertIn("**Port forwarding or tunnel?** There are two ways to let friends in", join)
        self.assertLess(join.index("**Port forwarding or tunnel?**"), join.index("Port forwarding impossible (the Health page"))
        site = read("site", "src", "lang", "en.js")
        self.assertIn('["port-or-tunnel", "join", "Port forwarding or a tunnel: which should I use?", [', site)
        self.assertLess(site.index('["friends-cant-join"'), site.index('["port-or-tunnel"'))
        self.assertIn("switch on a tunnel (**Health → Join without port forwarding**), or use your own relay "
                      "(**Settings → Hide my IP**).", site)


class PortOrTunnelRoutes(Base):
    """Nothing new below the owner: the same routes, the same answers, the same refusals."""
    TUNNEL_KEYS = {"available", "company", "dashport", "error", "installed", "job", "key", "mac_ports_open", "nat", "ok",
                   "on", "platform", "repo", "servers", "service", "state", "version", "why"}
    UPNP_KEYS = {"idle", "is_open", "mode", "nat", "on", "open_until", "players", "ports", "relay", "state", "tunnel"}

    def test_lower_roles_still_refused_and_answers_unchanged(self):
        for role in ("viewer", "moderator"):
            c = self.user("pot" + role[:3], role)
            self.assertEqual(c.call("/api/tunnel")[0], 403, role)
        st, j, _ = self.owner.call("/api/tunnel")
        self.assertEqual(st, 200, j)
        self.assertEqual(set(j), self.TUNNEL_KEYS)
        D.APP.upnp_state = {"t": D.now(), "ports": [], "error": None, "router": "R", "external_ip": None, "local_ip": None}
        st, u, _ = self.owner.call("/api/upnp")
        self.assertEqual(st, 200, u)
        self.assertEqual(set(u), self.UPNP_KEYS)


if __name__ == "__main__":
    unittest.main()
