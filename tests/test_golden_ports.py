"""Golden tests for the ports (M1 step R0, group "ports", cases P-1 to P-8).

They record what the dashboard answers TODAY (1.27.0) when it is asked for a game port: which ports it lists, opens
on the router, watches with the guard, hands to the tunnel program, shows other servers under, and which address it
gives players. The coming rebuild (one adapter that answers "what are the ports of this server") must give the same
answers. The pairs that differ on purpose today are pinned side by side:

- game_ports (P-1) LEAVES OUT a server with no port and every port under 1024;
- upnp_ports (P-2), guard_ports (P-3) and TunnelRunner.ports (P-5) count "no port" as 30814;
- upnp_ports and guard_ports skip a server only when players really reach it through a working tunnel address
  (switch on, key saved, address that reads), but TunnelRunner.ports takes every server that has any address text.

Every value is the product's own answer, in the golden world (main 30814, s2 31000, s3 with no Port line, s4 31010),
with more made-up servers with odd ports added inside a case. Nothing here opens a port or a connection.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import golden  # noqa: E402
from harness import D  # noqa: E402

G = golden.Group("ports", min_cases=8, about="the game ports the dashboard lists, opens, watches, tunnels and shows")

PLAYIT = "s4.gl.at.ply.gg:12345"          # a made-up tunnel address that reads well

# More servers for the odd values: (id, text after "Port = " or None for "no Port line", the Name line text).
# "s9" gets no config file at all.
ODD = [
    ("s5", "80", "^1Hot ^lRod^r Server "),               # under 1024; colour codes and spaces in the name
    ("s6", "31000", "Same port as two"),                  # the same port as s2
    ("s7", '"30820"', ""),                                # the port is a text; the name is empty
    ("s8", "70000", "Long name " * 7),                    # a whole number over 65535; a name over 60 characters
    ("sa", "0", "Zero"),
    ("sb", "true", "A bool"),                             # True is a whole number to Python
    ("sc", "65535", "Top"),
    ("sd", "1024", "Bottom"),
    ("se", "-5", "Negative"),
    ("sf", "30814.5", "Float"),
    ("sg", None, "No port line"),
    ("s9", "NOFILE", None),                               # a server folder without ServerConfig.toml
]


def _cfg(name, port=None):
    lines = ["[General]", 'Name = "%s"' % name]
    if port is not None:
        lines.append("Port = %s" % port)
    lines += ['AuthKey = ""', "MaxPlayers = 8"]
    return "\n".join(lines) + "\n"


def _add_odd(w):
    """The odd servers, in this order, after the four of the world (undone with the world)."""
    for iid, port, name in ODD:
        inst = D.Instance(iid, {})
        D.INSTANCES[iid] = inst
        if port != "NOFILE":
            os.makedirs(inst.SERVER_DIR, exist_ok=True)
            w.write(inst.CONFIG, _cfg(name, port))


def _state(w, main_port="30814", tunnel_on=False, key=True, addrs=None, relay=False, relay_host="",
           relay_ports=None, duck="", duck_token=False):
    """Every setting these functions read, set from scratch (so one scene never leaks into the next one)."""
    w.write(D.INSTANCES["main"].CONFIG, _cfg("Golden main", main_port))
    w.setting("tunnel_on", tunnel_on)
    w.setting("tunnel_key_set", key)
    w.setting("tunnel_addrs", {} if addrs is None else addrs)
    w.setting("relay_enabled", relay)
    w.setting("relay_host", relay_host)
    w.setting("relay_ports", {} if relay_ports is None else relay_ports)
    w.setting("duckdns_domain", duck)
    if duck_token:
        w.secret("DUCKDNS_TOKEN", "made-up-token")
    else:
        D.APP.secrets.cache.pop("DUCKDNS_TOKEN", None)       # (the world puts the cache back)


def _scene(w, kw, fn):
    kw = dict(kw)
    docker = kw.pop("docker", False)
    _state(w, **kw)
    if docker:
        with mock.patch.object(D, "CONTAINER", "docker"):
            return fn()
    return fn()


T_ON = dict(tunnel_on=True, key=True)
BASE_SCENES = [
    ("plain", {}),
    ("tunnel on s4", dict(T_ON, addrs={"s4": PLAYIT})),
    ("tunnel on main and s3", dict(T_ON, addrs={"main": "m.gl.at.ply.gg:1111", "s3": "t.gl.at.ply.gg:2222"})),
    ("tunnel on all four", dict(T_ON, addrs={"main": "a.gl.at.ply.gg:1", "s2": "b.gl.at.ply.gg:2",
                                              "s3": "c.gl.at.ply.gg:3", "s4": "d.gl.at.ply.gg:4"})),
    ("tunnel on s4, switch off", dict(tunnel_on=False, key=True, addrs={"s4": PLAYIT})),
    ("tunnel on s4, no key saved", dict(tunnel_on=True, key=False, addrs={"s4": PLAYIT})),
    ("tunnel on s4, in Docker", dict(T_ON, addrs={"s4": PLAYIT}, docker=True)),
    ("tunnel: s2 has text that is no address, s4 is good", dict(T_ON, addrs={"s2": "not an address", "s4": PLAYIT})),
    ("tunnel: s2 is an empty text, s4 is good", dict(T_ON, addrs={"s2": "", "s4": PLAYIT})),
    ("tunnel: only an id that is not a server", dict(T_ON, addrs={"zz": PLAYIT})),
    ("tunnel: the address list is a list", dict(T_ON, addrs=["s4", PLAYIT])),
    ("hide-my-IP relay on", dict(relay=True, relay_host="relay.example.org", relay_ports={"s2": 40002})),
    ("s3 alone on 30814 (main is on 30820)", dict(main_port="30820")),
    ("s3 alone on 30814, tunnel on main", dict(T_ON, main_port="30820", addrs={"main": "m.gl.at.ply.gg:1111"})),
]
ODD_SCENES = [
    ("odd servers", {}),
    ("odd servers, tunnel on s5, se and s8", dict(T_ON, addrs={"s5": "a.gl.at.ply.gg:1", "se": "b.gl.at.ply.gg:2",
                                                                "s8": "c.gl.at.ply.gg:3"})),
    ("odd servers, tunnel on sb, sg and s9", dict(T_ON, addrs={"sb": "a.gl.at.ply.gg:1", "sg": "b.gl.at.ply.gg:2",
                                                                "s9": "c.gl.at.ply.gg:3"})),
    ("odd servers, tunnel on every server that is on 30814",
     dict(T_ON, addrs={i: "%s.gl.at.ply.gg:1" % i for i in ("main", "s3", "s7", "sa", "sf", "sg", "s9")})),
]


def _all_scenes(w, fn):
    """fn() under every scene, first with the four servers of the world, then with the odd ones added."""
    out = {}
    for name, kw in BASE_SCENES:
        out["4 servers: " + name] = _scene(w, kw, fn)
    _add_odd(w)
    for name, kw in ODD_SCENES:
        out["16 servers: " + name] = _scene(w, kw, fn)
    return out


@G.case("P-1")
def p1(w):
    """game_ports: sorted whole numbers from 1024 to 65535; a server with no port is LEFT OUT; the tunnel and the
    relay change nothing."""
    return _all_scenes(w, D.game_ports)


@G.case("P-2")
def p2(w):
    """App.upnp_ports: [port, protocol]; no port counts as 30814; a server that is reached through a working tunnel
    address is left out; TCP and UDP for each port."""
    return _all_scenes(w, lambda: D.APP.upnp_ports())


@G.case("P-3")
def p3(w):
    """App.guard_ports: the same rule as P-2, without the protocol."""
    return _all_scenes(w, lambda: D.APP.guard_ports())


@G.case("P-4")
def p4(w):
    """other_ports with each server selected: {port: name of the server that has it}, without the selected one.
    A later server wins when two have the same port; a server with no port is left out."""
    def all_selected():
        out = {}
        for iid in list(D.INSTANCES) + ["nope"]:        # "nope": use_server falls back to main
            w.use(iid)
            out[iid] = D.other_ports()
        w.use("main")
        return out
    _state(w)
    out = {"4 servers": all_selected()}
    w.inst("s2").meta["name"] = "Renamed two"            # a name in servers.json wins over the config's
    out["4 servers, s2 renamed"] = all_selected()
    _add_odd(w)
    out["16 servers"] = all_selected()
    return out


@G.case("P-5")
def p5(w):
    """TunnelRunner.ports: the ports of the servers that have any tunnel address text (no check that the text reads,
    none that the tunnel is on), no port or port 0 counts as 30814. And which servers those are."""
    def both():
        t = D.APP.tunnel
        return {"ports": t.ports(), "servers": [i.id for i in t.tunneled()]}
    scenes = [
        ("none", {}),
        ("s4", dict(addrs={"s4": PLAYIT})),
        ("s3 (no port line)", dict(addrs={"s3": PLAYIT})),
        ("main and s3 (30814 twice)", dict(addrs={"main": PLAYIT, "s3": PLAYIT})),
        ("s2 has text that is no address", dict(addrs={"s2": "not an address"})),
        ("s2 is an empty text", dict(addrs={"s2": ""})),
        ("switch off, no key", dict(tunnel_on=False, key=False, addrs={"s4": PLAYIT})),
        ("an id that is not a server", dict(addrs={"zz": PLAYIT, "s2": PLAYIT})),
        ("the address list is a list", dict(addrs=["s4"])),
        ("all four", dict(addrs={"main": "a", "s2": "b", "s3": "c", "s4": "d"})),
    ]
    out = {}
    for name, kw in scenes:
        out["4 servers: " + name] = _scene(w, kw, both)
    out["4 servers: s4, in Docker"] = _scene(w, dict(addrs={"s4": PLAYIT}, docker=True), both)
    _add_odd(w)
    out["16 servers: none"] = _scene(w, {}, both)
    out["16 servers: all odd ones"] = _scene(w, dict(addrs={i[0]: PLAYIT for i in ODD}), both)
    out["16 servers: sa, sb, s7, s8 and s9"] = _scene(
        w, dict(addrs={"sa": PLAYIT, "sb": PLAYIT, "s7": PLAYIT, "s8": PLAYIT, "s9": PLAYIT}), both)
    return out


@G.case("P-6")
def p6(w):
    """relay_servers (and relay_ports): main first, then by id as text; each with its port as the config has it (or
    None) and the relay port from the settings (any value is passed on as it is)."""
    def both():
        return {"list": D.relay_servers(), "relay_ports": D.relay_ports()}
    scenes = [
        ("no relay ports", {}),
        ("relay ports set", dict(relay_ports={"main": 40000, "s2": 40002, "s4": 40004})),
        ("odd relay port values and an id that is not a server",
         dict(relay_ports={"s2": "x", "s3": 0, "s4": None, "main": True, "zz": 5})),
        ("relay ports is a list", dict(relay_ports=[1, 2])),
        ("relay switched on", dict(relay=True, relay_host="relay.example.org", relay_ports={"s2": 40002})),
    ]
    out = {}
    for name, kw in scenes:
        out["4 servers: " + name] = _scene(w, kw, both)
    inst = D.Instance("a1", {})                 # an id that sorts before "main" (it still comes after it)
    D.INSTANCES["a1"] = inst
    w.write(inst.CONFIG, _cfg("Early id", "31020"))
    out["5 servers (a1 added last): relay ports set"] = _scene(
        w, dict(relay_ports={"main": 40000, "a1": 40001, "s2": 40002}), both)
    _add_odd(w)
    out["17 servers: no relay ports"] = _scene(w, {}, both)
    out["17 servers: relay ports for a few"] = _scene(w, dict(relay_ports={"s5": 1, "sb": 2, "s9": 3, "sg": 4}), both)
    return out


@G.case("P-7")
def p7(w):
    """game_address: (host, port, through a relay or the tunnel) for each server, and as text. Order of the answer:
    tunnel address, then the relay (the relay port, or the server's own), then DuckDNS, then the public IP, then the
    home network address; no port counts as 30814."""
    def addresses():
        out = {}
        for iid in D.INSTANCES:
            host, port, via = D.game_address(D.INSTANCES[iid])
            out[iid] = {"address": [host, port, via], "shown": D.fmt_addr(host, port),
                        "via_relay": D.via_relay(D.INSTANCES[iid]), "via_tunnel": D.via_tunnel(D.INSTANCES[iid])}
        w.use("s3")
        out["(s3 selected, no argument)"] = list(D.game_address())
        w.use("main")
        return out
    relay = dict(relay=True, relay_host="relay.example.org", relay_ports={"main": 40000, "s2": 40002, "s3": "x"})
    scenes = [
        ("plain: the public IP", {}, "203.0.113.7"),
        ("no public IP: the home network address", {}, None),
        ("public IP is an empty text", {}, ""),
        ("DuckDNS name and token", dict(duck="golden", duck_token=True), "203.0.113.7"),
        ("DuckDNS name without a token", dict(duck="golden"), "203.0.113.7"),
        ("relay on", dict(relay), "203.0.113.7"),
        ("relay switch on but no host", dict(relay, relay_host=""), "203.0.113.7"),
        ("relay on, odd relay ports", dict(relay, relay_ports={"main": True, "s2": 0, "s3": 40003.5, "s4": "40004"}),
         "203.0.113.7"),
        ("relay on, in Docker", dict(relay, docker=True), "203.0.113.7"),
        ("relay on and DuckDNS", dict(relay, duck="golden", duck_token=True), "203.0.113.7"),
        ("tunnel on s4", dict(T_ON, addrs={"s4": PLAYIT}), "203.0.113.7"),
        ("tunnel on s4, switch off", dict(tunnel_on=False, addrs={"s4": PLAYIT}), "203.0.113.7"),
        ("tunnel on s3 (no port line)", dict(T_ON, addrs={"s3": "s3.gl.at.ply.gg:2222"}), "203.0.113.7"),
        ("tunnel on s4 and relay on", dict(relay, tunnel_on=True, addrs={"s4": PLAYIT}), "203.0.113.7"),
        ("tunnel address written with a scheme, a path, capitals",
         dict(T_ON, addrs={"s4": "https://S4.GL.AT.PLY.GG:12345/path?x=1"}), "203.0.113.7"),
        ("tunnel address is an IPv6 address", dict(T_ON, addrs={"s4": "[2001:db8::7]:5000"}), "203.0.113.7"),
        ("tunnel address is no address", dict(T_ON, addrs={"s4": "not an address"}), "203.0.113.7"),
        ("tunnel address is an IPv6 address, in Docker",
         dict(T_ON, addrs={"s4": "[2001:db8::7]:5000"}, docker=True), "203.0.113.7"),
    ]
    out = {}
    for name, kw, ip in scenes:
        w.fake("public_ip", ip)
        out[name] = _scene(w, kw, addresses)
    w.fake("lan_ip", "10.0.0.9")
    w.fake("public_ip", None)
    out["no public IP, home address 10.0.0.9"] = _scene(w, {}, addresses)
    return out


@G.case("P-8")
def p8(w):
    """container_game_port (Docker): the panel's port from SERVER_PORT, 30814 when it is missing, empty, not a whole
    number or outside 1 to 65535. (The test guard removes SERVER_PORT, so each value is set here.)"""
    out = {}
    with mock.patch.dict(os.environ):
        os.environ.pop("SERVER_PORT", None)
        out["(missing)"] = D.container_game_port()
    for value in ("31000", "", "x", "70000", "65535", "65536", "1", "0", "-1", "1023", " 31000 ", "+31000", "00080",
                  "31000.5", "3 1000", "0x7918", "1e4"):
        with mock.patch.dict(os.environ, {"SERVER_PORT": value}):
            out[repr(value)] = D.container_game_port()
    return out


class GoldenPorts(unittest.TestCase):
    def test_ports(self):
        golden.run_cases(self, G)


if __name__ == "__main__":
    unittest.main()
