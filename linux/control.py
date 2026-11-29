#!/usr/bin/env python3
"""BeamMP EasyServer - root helper for the dashboard (Linux).

The dashboard runs as the unprivileged "beammp-dash" user. When it needs
something only root may do (start/stop the server, install an update, save
an encrypted key, open the firewall) it drops a small JSON request into
/run/beammp-easyserver-ctl. systemd starts this script, which:
  * only accepts files owned by beammp-dash (not links, max 64 KB)
  * only performs a fixed list of actions with validated arguments
  * writes a short answer (never a secret) to /run/beammp-easyserver-ctl-out
"""
import ipaddress
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

IN = "/run/beammp-easyserver-ctl"
OUT = "/run/beammp-easyserver-ctl-out"
LIB = "/usr/local/lib/beammp-easyserver"
SERVER_DIR = "/opt/beammp-server"
INSTALL_ENV = "/etc/beammp-easyserver/install.env"
SERVERS = SERVER_DIR + "/servers"              # extra servers: servers/<id>/
LIMITS_DIR = "/etc/beammp-easyserver/limits"   # upload limits, re-applied when a server starts
DATA_DIR = SERVER_DIR + "/.easyserver"         # the dashboard's own folder
DASH_CONF = "/etc/beammp-easyserver/modmanager.conf"       # the installer writes the dashboard port here
FW_PORTS = "/var/lib/beammp-easyserver/fw-ports.json"      # game ports this helper may close again (root only)
SECRET_NAMES = {"MODS_PASSWORD", "VT_API_KEY", "DISCORD_WEBHOOK", "SMTP_PASSWORD", "TOTP_SECRET", "BEAMMP_AUTH_KEY", "DISCORD_BOT_TOKEN", "DUCKDNS_TOKEN", "NTFY_TOPIC", "WAKE_TOPIC", "USERS_KEY", "TELEGRAM_TOKEN", "CUSTOM_WEBHOOK", "SUPPORTER_KEY", "GDRIVE_SECRET", "GDRIVE_REFRESH"}
SELFUPDATE = LIB + "/selfupdate.py"                         # the updater: root's own copy, root runs only this one
SELFUPDATE_UNIT = "beammp-selfupdate"
SELFUPDATE_STATE = "/var/lib/beammp-easyserver/selfupdate/state.json"   # when updates were started (root only)
ID_RE = re.compile(r"[a-z0-9]{1,12}")
VERSION_RE = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
RELEASE_BASE = "https://github.com/BeamMP/BeamMP-Server/releases/latest/download/"


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 120), **kw)


def unit_for(server):
    server = server or "main"
    if server == "main":
        return "beammp-server"
    if not isinstance(server, str) or not ID_RE.fullmatch(server) or not os.path.isdir(os.path.join(SERVERS, server)):
        raise ValueError("unknown server")
    return "beammp-server@%s" % server


def systemctl(action, unit="beammp-server"):
    r = run(["systemctl", action, unit], timeout=90)
    return {"ok": r.returncode == 0, "msg": "done" if r.returncode == 0 else (r.stderr.strip()[-300:] or "failed")}


def read_untrusted(path, limit=262144):
    """Read a file in a folder the game server controls: no links, no FIFOs/devices, size-capped."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(limit).decode("utf-8", "replace")
    finally:
        os.close(fd)


def server_port(server):
    path = os.path.join(SERVER_DIR if server == "main" else os.path.join(SERVERS, server), "ServerConfig.toml")
    try:
        m = re.search(r"(?m)^\s*Port\s*=\s*(\d+)", read_untrusted(path))
        port = int(m.group(1)) if m else None
        return port if port and 1 <= port <= 65535 else None
    except (OSError, ValueError):
        return None


def server_ids():
    ids = ["main"]
    try:
        ids += sorted(x for x in os.listdir(SERVERS) if ID_RE.fullmatch(x) and x != "main")
    except OSError:
        pass
    return ids


def game_ports():
    """The game ports of all servers, as their ServerConfig.toml says right now."""
    return {p for p in (server_port(s) for s in server_ids()) if p and p >= 1024}


# ---------------------------------------------------------------- which ports are ours
# The dashboard asks for firewall changes, and a hacked dashboard could ask for
# any port: open the one a database on this computer listens on, or delete a
# rule the owner made for something else. So the helper only ever touches
#   * the dashboard's own port ("internet access" on/off), and
#   * game ports of servers that exist; and it only closes a game port that it
#     (or the installer) opened before and that no server uses any more.
# And never a port that a program which is not ours is waiting on.
def fw_ports_save(ports):
    try:
        with open(FW_PORTS + ".tmp", "w") as f:
            json.dump(sorted(ports), f)
        os.replace(FW_PORTS + ".tmp", FW_PORTS)
    except OSError:
        pass


def fw_ports():
    """Game ports this helper may close again. The first time (fresh install, or
    just updated from a version without this list) it starts with the ports the
    servers use now - the installer or the older helper opened exactly those."""
    try:
        with open(FW_PORTS) as f:
            return {p for p in json.load(f) if isinstance(p, int) and 1024 <= p <= 65535}
    except (OSError, ValueError, TypeError):
        ports = game_ports()
        fw_ports_save(ports)
        return ports


def open_ports():
    """(port, uid) of everything that waits for connections on this computer
    right now: listening TCP sockets and bound, unconnected UDP sockets."""
    found = set()
    for name in ("tcp", "tcp6", "udp", "udp6"):
        try:
            with open("/proc/net/" + name) as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            c = row.split()
            try:
                if len(c) <= 7:
                    continue
                if name.startswith("tcp"):
                    waiting = c[3] == "0A"                                   # 0A = listening
                else:
                    waiting = int(c[2].rsplit(":", 1)[1], 16) == 0           # no partner = a service, not a client
                if waiting:
                    found.add((int(c[1].rsplit(":", 1)[1], 16), int(c[7])))
            except (ValueError, IndexError):
                continue
    return found


def our_uids():
    uids = set()
    for name in ("beammp", "beammp-dash"):
        try:
            uids.add(pwd.getpwnam(name).pw_uid)
        except KeyError:
            pass
    return uids


def used_by_others(port):
    """Is a program that is not ours waiting on this port? Then opening it would
    show THAT program to the network (and a hacked dashboard could ask for
    exactly that: listen on the IPv6 side of a database's port, or write the
    port into a server's config). Such a port is never touched."""
    ours = our_uids()
    return any(p == port and uid not in ours for p, uid in open_ports())


def dashboard_ports():
    """The dashboard's port: the one the installer wrote down, plus any TCP port
    the dashboard user itself is listening on right now (somebody who changed the
    port by hand). Never a port another program on this computer uses."""
    ports = set()
    try:
        with open(DASH_CONF, encoding="utf-8") as f:
            m = re.search(r"(?m)^\s*port\s*=\s*(\d+)\s*$", f.read())
        if m:
            ports.add(int(m.group(1)))
    except OSError:
        pass
    try:
        uid = pwd.getpwnam("beammp-dash").pw_uid
        for name in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                with open(name) as f:
                    rows = f.read().splitlines()[1:]
            except OSError:
                continue
            for row in rows:
                c = row.split()
                if len(c) > 7 and c[3] == "0A" and c[7] == str(uid):      # 0A = listening
                    ports.add(int(c[1].rsplit(":", 1)[1], 16))
    except (KeyError, ValueError, IndexError):
        pass
    return ports


def data_dir_ok(dash_uid):
    """The dashboard's folder sits in a folder the game server user owns, so that
    user could move it away and put its own there (with its own settings in it).
    A real one belongs to the dashboard user and nobody else can write to it -
    the game server user can't make such a folder. launch.sh checks the same
    thing before it starts the dashboard."""
    try:
        st = os.lstat(DATA_DIR)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == dash_uid and not st.st_mode & 0o022


# ---------------------------------------------------------------- extra servers
def open_servers_dir():
    """Open servers/ safely and return (fd, path-through-fd).

    /opt/beammp-server belongs to the game server user, so it could replace
    "servers" with a link at any moment. We open the real folder once (no
    links allowed), make sure it is root-owned, and from then on only use the
    /proc/self/fd/<n> path, which always points at that exact folder."""
    try:
        os.mkdir(SERVERS, 0o755)
    except FileExistsError:
        pass
    fd = os.open(SERVERS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    os.fchown(fd, 0, 0)
    os.fchmod(fd, 0o755)
    return fd, "/proc/self/fd/%d" % fd


def create_server(server, config, start):
    if not isinstance(server, str) or not ID_RE.fullmatch(server) or server == "main":
        return {"ok": False, "msg": "bad server id"}
    if not isinstance(config, str) or not 10 < len(config) < 60000 or "[General]" not in config:
        return {"ok": False, "msg": "bad config"}
    try:
        sfd, base = open_servers_dir()
    except OSError:
        return {"ok": False, "msg": "the servers folder is not a normal folder"}
    try:
        return _create_server(server, config, start, base)
    finally:
        os.close(sfd)


def _create_server(server, config, start, base):
    d = os.path.join(base, server)
    if os.path.lexists(d):
        return {"ok": False, "msg": "a server with this id already exists"}
    u = pwd.getpwnam("beammp")
    dash = pwd.getpwnam("beammp-dash")
    # Everything is built while the folder is still root-only (0700) and all
    # modes are set before ownership is handed over - so the game server user
    # never gets a chance to swap a path for a link while root works on it.
    os.mkdir(d, 0o700)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "ServerConfig.toml"), "w", encoding="utf-8") as f:
        f.write(config if config.endswith("\n") else config + "\n")
    src = os.path.join(SERVER_DIR, "Resources/Server/EasyServerStats/main.lua")
    try:
        lua = read_untrusted(src, 1024 * 1024)   # same plugin as the main server
    except OSError:
        lua = None
    if lua:
        with open(os.path.join(d, "Resources/Server/EasyServerStats/main.lua"), "w", encoding="utf-8") as f:
            f.write(lua)
    os.chmod(os.path.join(d, "ServerConfig.toml"), 0o660)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Server", "Resources/Server/EasyServerStats",
                "Resources/Quarantine"):
        os.chmod(os.path.join(d, sub), 0o2775)    # Resources/Server: the dashboard installs plugins there
    q = os.path.join(d, "Resources/Quarantine")
    for root, dirs, files in os.walk(d):
        for x in dirs + files:
            os.lchown(os.path.join(root, x), u.pw_uid, u.pw_gid)
    os.lchown(q, dash.pw_uid, u.pw_gid)
    os.chmod(d, 0o2770)            # still root-owned here, so this can't be redirected
    os.lchown(d, u.pw_uid, u.pw_gid)  # hand over last
    run([LIB + "/apply.sh", "--record", server])
    run(["systemctl", "enable", "beammp-mods-apply@%s.path" % server, "beammp-server@%s" % server], timeout=60)
    run(["systemctl", "start", "beammp-mods-apply@%s.path" % server], timeout=60)
    port = server_port(server)
    fw = firewall_game(None, port)["msg"] if port else ""
    res = systemctl("start", "beammp-server@%s" % server) if start else {"ok": True}
    return {"ok": res["ok"], "msg": "created. " + fw if res["ok"] else "created, but it didn't start: " + res["msg"]}


def delete_server(server):
    if not isinstance(server, str) or not ID_RE.fullmatch(server) or server == "main":
        return {"ok": False, "msg": "bad server id"}
    try:
        sfd, base = open_servers_dir()
    except OSError:
        return {"ok": False, "msg": "the servers folder is not a normal folder"}
    try:
        return _delete_server(server, base)
    finally:
        os.close(sfd)


def _delete_server(server, base):
    d = os.path.join(base, server)
    if os.path.islink(d) or not os.path.isdir(d):
        return {"ok": False, "msg": "no such server"}
    port = server_port(server)
    run(["systemctl", "disable", "--now", "beammp-server@%s" % server, "beammp-mods-apply@%s.path" % server], timeout=120)
    set_limits(server, 0, 0, 0)
    try:
        os.remove(os.path.join(LIMITS_DIR, server + ".conf"))
    except OSError:
        pass
    shutil.rmtree("/etc/systemd/system.control/beammp-server@%s.service.d" % server, ignore_errors=True)
    run(["systemctl", "daemon-reload"])
    run([LIB + "/secrets.sh", "unset", "BEAMMP_AUTH_KEY_" + server.upper()])
    try:
        os.remove("/var/lib/beammp-easyserver/applied-%s" % server)
    except OSError:
        pass
    shutil.rmtree(d)
    if port:
        firewall_game(port, None, close_only=True)   # after the folder is gone: "no server uses it any more"
    return {"ok": True, "msg": "deleted"}


# ---------------------------------------------------------------- resource limits
def set_limits(server, cpu_cores, ram_mb, upload_kbps):
    try:
        unit = unit_for(server)
        cpu = float(cpu_cores or 0)
        ram = int(ram_mb or 0)
        up = int(upload_kbps or 0)
        assert 0 <= cpu <= 256 and 0 <= ram <= 1048576 and 0 <= up <= 10000000
    except (TypeError, ValueError, AssertionError):
        return {"ok": False, "msg": "bad limits"}
    props = ["CPUQuota=%d%%" % round(cpu * 100) if cpu else "CPUQuota=",
             "MemoryMax=%dM" % ram if ram else "MemoryMax=infinity"]
    r = run(["systemctl", "set-property", unit + ".service"] + props, timeout=60)
    msgs = []
    if r.returncode != 0:
        msgs.append("CPU/RAM limit failed: " + (r.stderr.strip()[-200:] or "?"))
    os.makedirs(LIMITS_DIR, exist_ok=True)
    conf = os.path.join(LIMITS_DIR, (server or "main") + ".conf")
    if up:
        with open(conf, "w") as f:
            f.write("UPLOAD_KBPS=%d\n" % up)
    elif os.path.exists(conf):
        os.remove(conf)
    msgs.append(shape())
    return {"ok": r.returncode == 0, "msg": "; ".join(m for m in msgs if m)}


SAFE_ROOT_QDISCS = ("fq_codel", "pfifo_fast", "mq", "noqueue", "fq ", "pfifo ")


def shape():
    """Rebuild the upload (mod download) speed limits with tc: one HTB class per
    limited server, matching TCP traffic sent from its port. Everything else goes
    through a 10 Gbit/s default class, i.e. is not slowed down."""
    rules = []
    try:
        names = sorted(os.listdir(LIMITS_DIR))
    except OSError:
        names = []
    for n in names:
        sid = n[:-5]
        if not n.endswith(".conf") or not (sid == "main" or ID_RE.fullmatch(sid)):
            continue
        try:
            with open(os.path.join(LIMITS_DIR, n)) as f:
                m = re.search(r"UPLOAD_KBPS=(\d+)", f.read())
            kbps, port = int(m.group(1)) if m else 0, server_port(sid)
        except OSError:
            continue
        if kbps and port:
            rules.append((port, kbps))
    if not shutil.which("tc") or not shutil.which("ip"):
        return "upload limit needs the 'tc' and 'ip' tools (package iproute2)" if rules else ""
    devs = []
    for fam in ("-4", "-6"):
        for line in run(["ip", fam, "-o", "route", "show", "default"]).stdout.splitlines():
            m = re.search(r"\bdev (\S+)", line)
            if m and m.group(1) not in devs:
                devs.append(m.group(1))
    notes = []
    for dev in devs:
        cur = run(["tc", "qdisc", "show", "dev", dev, "root"]).stdout
        ours = "htb 1: root" in cur and "default 0x270f" in cur
        if ours:
            run(["tc", "qdisc", "del", "dev", dev, "root"])
        elif rules and cur.strip() and not any(q in cur + " " for q in SAFE_ROOT_QDISCS):
            notes.append("%s already has custom traffic shaping - left it alone" % dev)
            continue
        if not rules:
            continue
        cmds = [["qdisc", "replace", "dev", dev, "root", "handle", "1:", "htb", "default", "9999"],
                ["class", "add", "dev", dev, "parent", "1:", "classid", "1:9999", "htb", "rate", "10gbit"],
                ["qdisc", "add", "dev", dev, "parent", "1:9999", "fq_codel"]]
        for i, (port, kbps) in enumerate(rules):
            c = "1:%d" % (10 + i)
            cmds += [["class", "add", "dev", dev, "parent", "1:", "classid", c, "htb", "rate", "%dkbit" % kbps, "ceil", "%dkbit" % kbps],
                     ["qdisc", "add", "dev", dev, "parent", c, "fq_codel"],
                     ["filter", "add", "dev", dev, "parent", "1:", "protocol", "ip", "prio", "1", "u32",
                      "match", "ip", "protocol", "6", "0xff", "match", "ip", "sport", str(port), "0xffff", "flowid", c],
                     ["filter", "add", "dev", dev, "parent", "1:", "protocol", "ipv6", "prio", "2", "u32",
                      "match", "ip6", "protocol", "6", "0xff", "match", "ip6", "sport", str(port), "0xffff", "flowid", c]]
        for c in cmds:
            r = run(["tc"] + c)
            if r.returncode != 0:
                notes.append("tc failed on %s: %s" % (dev, r.stderr.strip()[-160:]))
                run(["tc", "qdisc", "del", "dev", dev, "root"])
                break
    if rules and not notes:
        notes.append("upload limit active on " + ", ".join(devs) if devs else "no network interface found")
    return "; ".join(notes)


def read_env():
    env = {}
    try:
        with open(INSTALL_ENV) as f:
            for line in f:
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    env[k] = v
    except OSError:
        pass
    return env


def update_server():
    asset = read_env().get("ASSET", "")
    if not re.fullmatch(r"BeamMP-Server\.[a-z]+\.\d+(\.\d+)?\.(x86_64|arm64)", asset):
        return {"ok": False, "msg": "unknown server build - re-run the installer"}
    # The server folder belongs to the game server user, so the file is only
    # ever touched through the descriptor mkstemp gave us (never by name).
    fd, tmp = tempfile.mkstemp(dir=SERVER_DIR, prefix=".update-")
    try:
        req = urllib.request.Request(RELEASE_BASE + asset, headers={"User-Agent": "BeamMP-EasyServer"})
        with urllib.request.urlopen(req, timeout=300) as r, os.fdopen(fd, "wb", closefd=False) as f:
            shutil.copyfileobj(r, f)
            f.flush()
        os.lseek(fd, 0, 0)
        if os.read(fd, 4) != b"\x7fELF":
            return {"ok": False, "msg": "download was not a Linux program"}
        u = pwd.getpwnam("beammp")
        os.fchown(fd, u.pw_uid, u.pw_gid)
        os.fchmod(fd, 0o755)
        os.close(fd)
        fd = None
        units = ["beammp-server"] + ["beammp-server@%s" % x for x in sorted(os.listdir(SERVERS))
                                     if ID_RE.fullmatch(x)] if os.path.isdir(SERVERS) else ["beammp-server"]
        active = [u_ for u_ in units if run(["systemctl", "is-active", u_]).stdout.strip() == "active"]
        for u_ in active:
            systemctl("stop", u_)
        os.replace(tmp, os.path.join(SERVER_DIR, "BeamMP-Server"))
        for u_ in active:
            systemctl("start", u_)
        return {"ok": True, "msg": "updated"}
    except Exception as e:
        return {"ok": False, "msg": "update failed: %s" % e.__class__.__name__}
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.lexists(tmp):
            os.remove(tmp)


# ---------------------------------------------------------------- EasyServer updates itself
# The dashboard may only say "install version x.y.z". Where that comes from and
# whether it is genuine is decided by the updater, which runs as root from a
# file only root can change: it asks GitHub for the newest official release
# itself and installs it only if it is exactly this version. So the worst a
# hacked dashboard can do here is start the official update - and not over and
# over: one start an hour, and a version that was tried is not tried again for a
# day unless the owner asks for it ("retry").
def _version(v):
    return tuple(int(x) for x in v.split("."))


def _update_state():
    try:
        with open(SELFUPDATE_STATE) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = None
    if not isinstance(st, dict):
        st = {}
    tried = st.get("tried")
    return {"last": st.get("last") if isinstance(st.get("last"), (int, float)) else 0,
            "tried": {k: t for k, t in tried.items() if isinstance(t, (int, float))} if isinstance(tried, dict) else {}}


def start_self_update(version, retry=False):
    def no(code, msg, **more):
        return dict({"ok": False, "code": code, "msg": msg}, **more)
    if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
        return no("bad_version", "bad version")
    installed = read_env().get("EASY_VERSION", "")
    if not VERSION_RE.fullmatch(installed):
        return no("not_installed", "can't tell which version is installed - run the installer again")
    if _version(version) <= _version(installed):
        return no("not_newer", "version %s is not newer than the installed %s" % (version, installed))
    if not os.path.isfile(SELFUPDATE):
        return no("old_installer", "the updater is not installed - run the installer once more")
    if run(["systemctl", "is-active", SELFUPDATE_UNIT]).stdout.strip() in ("active", "activating", "deactivating", "reloading"):
        return no("busy", "an update is running already")
    now = time.time()
    st = _update_state()
    wait = 3600 - (now - st["last"])
    if 0 < wait <= 3600:
        return no("too_soon", "an update was started less than an hour ago - try again later", wait=int(wait))
    wait = 86400 - (now - st["tried"].get(version, 0))
    if 0 < wait <= 86400 and not retry:
        return no("tried", "version %s was tried less than a day ago" % version, wait=int(wait))
    # written down before the start: a start that is not on record must never happen
    st["tried"] = {k: t for k, t in st["tried"].items() if 0 <= now - t < 86400 and VERSION_RE.fullmatch(k)}
    st["tried"][version] = st["last"] = int(now)
    try:
        os.makedirs(os.path.dirname(SELFUPDATE_STATE), mode=0o700, exist_ok=True)
        fd = os.open(SELFUPDATE_STATE + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(st, f)
        os.replace(SELFUPDATE_STATE + ".tmp", SELFUPDATE_STATE)
    except OSError:
        return no("error", "could not write down the update - nothing started")
    # its own unit: it outlives this helper and the dashboard it restarts. Never longer than 20 minutes.
    r = run(["systemd-run", "--no-block", "--collect", "--unit=" + SELFUPDATE_UNIT,
             "-p", "TimeoutStartSec=20min", "-p", "RuntimeMaxSec=20min",
             "/usr/bin/python3", "-I", SELFUPDATE, "linux-root", "--version", version])
    if r.returncode != 0:
        return no("error", "could not start the update: " + (r.stderr.strip()[-200:] or "systemd-run failed"))
    return {"ok": True, "msg": "started"}


def set_secret(name, value):
    if name not in SECRET_NAMES and not re.fullmatch(r"BEAMMP_AUTH_KEY_[A-Z0-9]{1,12}", str(name)):
        return {"ok": False, "msg": "unknown key name"}
    if not isinstance(value, str) or len(value) > 2048 or "\n" in value or "\r" in value:
        return {"ok": False, "msg": "invalid value"}
    if value:
        r = run([LIB + "/secrets.sh", "set", name], input=value + "\n")
    else:
        r = run([LIB + "/secrets.sh", "unset", name])
    return {"ok": r.returncode == 0, "msg": "saved" if r.returncode == 0 else "could not save"}


def firewall(state, port):
    try:
        port = int(port)
        assert 1024 <= port <= 65535
    except (TypeError, ValueError, AssertionError):
        return {"ok": False, "msg": "bad port"}
    if port not in dashboard_ports():      # see "which ports are ours"
        return {"ok": False, "msg": "port %d is not the dashboard's port - left the firewall alone" % port}
    if used_by_others(port):
        return {"ok": False, "msg": "port %d is used by another program on this computer - left the firewall alone" % port}
    msgs = []
    if shutil.which("ufw") and "Status: active" in run(["ufw", "status"]).stdout:
        if state == "on":
            run(["ufw", "allow", "%d/tcp" % port])
        else:
            run(["ufw", "delete", "allow", "%d/tcp" % port])
        msgs.append("Firewall (ufw): port %d %s" % (port, "opened" if state == "on" else "closed"))
    elif shutil.which("firewall-cmd") and run(["firewall-cmd", "--state"]).returncode == 0:
        flag = "--add-port" if state == "on" else "--remove-port"
        run(["firewall-cmd", "--permanent", "%s=%d/tcp" % (flag, port)])
        run(["firewall-cmd", "--reload"])
        msgs.append("Firewall (firewalld): port %d %s" % (port, "opened" if state == "on" else "closed"))
    return {"ok": True, "msg": ", ".join(msgs) or "No firewall is active on this computer - nothing to change"}


def firewall_game(old, new, close_only=False):
    """The game server port changed: open the new one (TCP + UDP), close the old one.

    Only ports that are ours (see "which ports are ours"): the new one must be
    the port of a server that exists; the old one is closed only if this helper
    opened it and no server uses it any more - otherwise it is left alone."""
    if close_only:
        try:
            old = int(old)
            assert 1024 <= old <= 65535
        except (TypeError, ValueError, AssertionError):
            return {"ok": False, "msg": "bad port"}
        known = fw_ports()
        if old not in known or old in game_ports():
            return {"ok": True, "msg": "left port %d alone" % old}
        fw_ports_save(known - {old})
        if shutil.which("ufw") and "Status: active" in run(["ufw", "status"]).stdout:
            for proto in ("tcp", "udp"):
                run(["ufw", "delete", "allow", "%d/%s" % (old, proto)])
        elif shutil.which("firewall-cmd") and run(["firewall-cmd", "--state"]).returncode == 0:
            for proto in ("tcp", "udp"):
                run(["firewall-cmd", "--permanent", "--remove-port=%d/%s" % (old, proto)])
            run(["firewall-cmd", "--reload"])
        return {"ok": True, "msg": "closed %d" % old}
    try:
        new = int(new)
        assert 1024 <= new <= 65535
        old = int(old) if old not in (None, "") else None
        assert old is None or 1024 <= old <= 65535
    except (TypeError, ValueError, AssertionError):
        return {"ok": False, "msg": "bad port"}
    if old == new:
        return {"ok": True, "msg": "port unchanged"}
    ours = game_ports()
    if new not in ours:
        return {"ok": False, "msg": "port %d is not the port of one of your servers - left the firewall alone" % new}
    if used_by_others(new):
        return {"ok": False, "msg": "port %d is used by another program on this computer - left the firewall alone" % new}
    known = fw_ports()
    if old is not None and (old not in known or old in ours):
        old = None                         # not opened by us, or another server still uses it
    fw_ports_save((known | {new}) - ({old} if old else set()))
    if shutil.which("ufw") and "Status: active" in run(["ufw", "status"]).stdout:
        for proto in ("tcp", "udp"):
            run(["ufw", "allow", "%d/%s" % (new, proto)])
            if old:
                run(["ufw", "delete", "allow", "%d/%s" % (old, proto)])
        return {"ok": True, "msg": "Firewall (ufw): opened port %d%s" % (new, ", closed %d" % old if old else "")}
    if shutil.which("firewall-cmd") and run(["firewall-cmd", "--state"]).returncode == 0:
        for proto in ("tcp", "udp"):
            run(["firewall-cmd", "--permanent", "--add-port=%d/%s" % (new, proto)])
            if old:
                run(["firewall-cmd", "--permanent", "--remove-port=%d/%s" % (old, proto)])
        run(["firewall-cmd", "--reload"])
        return {"ok": True, "msg": "Firewall (firewalld): opened port %d%s" % (new, ", closed %d" % old if old else "")}
    return {"ok": True, "msg": "No firewall is active on this computer - nothing to change"}


def firewall_status():
    if shutil.which("ufw"):
        out = run(["ufw", "status"]).stdout
        if "Status: active" in out:
            rules = [l.strip() for l in out.splitlines() if re.match(r"\s*\d+(/\w+)?\s", l)]
            return {"ok": True, "data": "ufw is on. Rules: " + ("; ".join(rules[:12]) or "none")}
        return {"ok": True, "data": "ufw is installed but off - nothing is blocked"}
    if shutil.which("firewall-cmd") and run(["firewall-cmd", "--state"]).returncode == 0:
        return {"ok": True, "data": "firewalld is on. Open ports: " + run(["firewall-cmd", "--list-ports"]).stdout.strip()}
    return {"ok": True, "data": "No firewall active on this computer"}


FLOOD_TABLE = "beammp_easyserver"


def flood_protect(state, ports):
    """Per-address speed limits on the game ports (nftables): one address can
    open about 20 new connections a minute and send about 1000 UDP packets a
    second. Normal players stay far below that; one computer flooding the server
    gets cut off. Your own network (and a relay running on this computer) is
    never limited. This can't stop a big DDoS - that fills your internet line
    before it reaches this computer - but it stops floods from single addresses."""
    if not shutil.which("nft"):
        return {"ok": False, "msg": "Flood protection needs nftables (sudo apt install nftables)"}
    run(["nft", "delete", "table", "inet", FLOOD_TABLE])
    if state != "on":
        return {"ok": True, "msg": "Flood protection is off"}
    try:
        ports = sorted({int(p) for p in ports})
        assert ports and len(ports) <= 64 and all(1024 <= p <= 65535 for p in ports)
    except (TypeError, ValueError, AssertionError):
        return {"ok": False, "msg": "bad ports"}
    pl = ", ".join(str(p) for p in ports)
    rules = """table inet %(t)s {
  set tcp4 { type ipv4_addr; flags dynamic, timeout; timeout 2m; size 65535; }
  set tcp6 { type ipv6_addr; flags dynamic, timeout; timeout 2m; size 65535; }
  set udp4 { type ipv4_addr; flags dynamic, timeout; timeout 1m; size 65535; }
  set udp6 { type ipv6_addr; flags dynamic, timeout; timeout 1m; size 65535; }
  counter dropped { }
  chain input {
    type filter hook input priority -10; policy accept;
    iif "lo" accept
    ip saddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 } accept
    ip6 saddr { fc00::/7, fe80::/10 } accept
    meta l4proto tcp th dport { %(p)s } ct state new update @tcp4 { ip saddr limit rate over 20/minute burst 30 packets } counter name "dropped" drop
    meta l4proto tcp th dport { %(p)s } ct state new update @tcp6 { ip6 saddr limit rate over 20/minute burst 30 packets } counter name "dropped" drop
    meta l4proto udp th dport { %(p)s } update @udp4 { ip saddr limit rate over 1000/second burst 2000 packets } counter name "dropped" drop
    meta l4proto udp th dport { %(p)s } update @udp6 { ip6 saddr limit rate over 1000/second burst 2000 packets } counter name "dropped" drop
  }
}
""" % {"t": FLOOD_TABLE, "p": pl}
    r = run(["nft", "-f", "-"], input=rules)
    if r.returncode != 0:
        return {"ok": False, "msg": "Couldn't turn on flood protection: " + (r.stderr.strip()[-200:] or "nft failed")}
    return {"ok": True, "msg": "Flood protection is on for port%s %s" % ("s" if len(ports) > 1 else "", pl)}


GUARD_TABLE = "beammp_easyserver_guard"


def guard_block(ports, ips):
    """BeamMP-only guard: drop everything from these addresses to the game ports.
    Called with the whole list each time; an empty list removes the rules."""
    if not shutil.which("nft"):
        return {"ok": False, "msg": "The BeamMP-only guard needs nftables (sudo apt install nftables)"}
    try:
        ports = sorted({int(p) for p in ports or []})
        assert len(ports) <= 64 and all(1024 <= p <= 65535 for p in ports)
        v4, v6 = [], []
        for ip in list(ips or [])[:5000]:
            a = ipaddress.ip_address(str(ip))
            if a.is_private or a.is_loopback or a.is_link_local:
                continue
            (v4 if a.version == 4 else v6).append(str(a))
    except (TypeError, ValueError, AssertionError):
        return {"ok": False, "msg": "bad list"}
    run(["nft", "delete", "table", "inet", GUARD_TABLE])
    if not ports or not (v4 or v6):
        return {"ok": True, "msg": "nothing blocked"}
    pl = ", ".join(str(p) for p in ports)
    sets = ""
    rules = ""
    if v4:
        sets += "  set bad4 { type ipv4_addr; elements = { %s } }\n" % ", ".join(v4)
        rules += "    ip saddr @bad4 th dport { %s } counter drop\n" % pl
    if v6:
        sets += "  set bad6 { type ipv6_addr; elements = { %s } }\n" % ", ".join(v6)
        rules += "    ip6 saddr @bad6 th dport { %s } counter drop\n" % pl
    text = "table inet %s {\n%s  chain input {\n    type filter hook input priority -20; policy accept;\n%s  }\n}\n" % (
        GUARD_TABLE, sets, rules)
    r = run(["nft", "-f", "-"], input=text)
    if r.returncode != 0:
        return {"ok": False, "msg": "Couldn't update the guard: " + (r.stderr.strip()[-200:] or "nft failed")}
    return {"ok": True, "msg": "%d addresses blocked" % (len(v4) + len(v6))}


def flood_status():
    if not shutil.which("nft"):
        return {"ok": True, "active": False, "dropped": 0}
    r = run(["nft", "list", "counter", "inet", FLOOD_TABLE, "dropped"])
    m = re.search(r"packets (\d+)", r.stdout)
    return {"ok": True, "active": r.returncode == 0 and bool(m), "dropped": int(m.group(1)) if m else 0}


# ----------------------------------------------------------------------------- sleep + Wake-on-LAN
SYS_NET = "/sys/class/net"
WOL_UNIT = "/etc/systemd/system/beammp-easyserver-wol.service"
IFACE_RE = re.compile(r"[A-Za-z0-9_.:@-]{1,15}")


def _sysread(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def _ipv4(name):
    """IPv4 address, prefix and broadcast of an adapter (ioctl, no extra programs needed)."""
    import fcntl
    import ipaddress
    import socket
    import struct
    sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        req = struct.pack("256s", name.encode()[:15])
        ip = socket.inet_ntoa(fcntl.ioctl(sk.fileno(), 0x8915, req)[20:24])      # SIOCGIFADDR
        mask = socket.inet_ntoa(fcntl.ioctl(sk.fileno(), 0x891b, req)[20:24])    # SIOCGIFNETMASK
        net = ipaddress.ip_network("%s/%s" % (ip, mask), strict=False)
        return {"ip": ip, "prefix": net.prefixlen, "brd": str(net.broadcast_address)}
    except OSError:
        return {}
    finally:
        sk.close()


def adapters():
    """Network adapters with their MAC, address and Wake-on-LAN state."""
    out = []
    eth = shutil.which("ethtool")
    for name in sorted(os.listdir(SYS_NET)):
        base = os.path.join(SYS_NET, name)
        if name == "lo" or not IFACE_RE.fullmatch(name) or not os.path.exists(os.path.join(base, "device")):
            continue                                   # loopback, bridges, VPNs, docker ...
        wifi = os.path.exists(os.path.join(base, "wireless")) or os.path.exists(os.path.join(base, "phy80211"))
        a = {"name": name, "mac": _sysread(os.path.join(base, "address")).lower(), "wifi": wifi,
             "cable": _sysread(os.path.join(base, "carrier"), "0") == "1", "ip": "", "prefix": 0, "brd": "",
             "wol": "unknown", "wol_modes": ""}
        a.update(_ipv4(name))
        if wifi:
            a["wol"] = "wifi"
        elif eth:
            t = run([eth, name], timeout=10).stdout
            sup = re.search(r"Supports Wake-on:\s*(\w+)", t)
            cur = re.search(r"(?m)^\s*Wake-on:\s*(\w+)", t)
            a["wol_modes"] = sup.group(1) if sup else ""
            if not sup or "g" not in sup.group(1):
                a["wol"] = "unsupported"
            else:
                a["wol"] = "on" if (cur and "g" in cur.group(1)) else "off"
        else:
            a["wol"] = "no-ethtool"
        out.append(a)
    return out


def can_suspend():
    return "mem" in _sysread("/sys/power/state").split() or "freeze" in _sysread("/sys/power/state").split()


def power_supply():
    """Laptop? On mains power? (Wake-on-LAN on laptops usually only works plugged in.)"""
    laptop, ac = False, None
    base = "/sys/class/power_supply"
    for n in (os.listdir(base) if os.path.isdir(base) else []):
        t = _sysread(os.path.join(base, n, "type"))
        if t == "Battery" and _sysread(os.path.join(base, n, "scope"), "System") == "System":
            laptop = True
        elif t == "Mains":
            ac = (ac or False) or _sysread(os.path.join(base, n, "online")) == "1"
    return {"laptop": laptop, "ac": ac}


def power_status():
    rtc = os.path.exists("/sys/class/rtc/rtc0/wakealarm") and bool(shutil.which("rtcwake"))
    ads = adapters()
    for a in ads:
        w = _sysread(os.path.join(SYS_NET, a["name"], "device", "power", "wakeup"))
        a["os_wake"] = w or "unknown"                 # "enabled" = the system lets this card wake it
    mem = _sysread("/sys/power/mem_sleep")             # e.g. "s2idle [deep]"
    return {"ok": True, "adapters": ads, "can_sleep": can_suspend(), "rtc": rtc,
            "persist": os.path.exists(WOL_UNIT), "power": power_supply(),
            "sleep_kind": "deep" if "[deep]" in mem else ("s2idle" if "[s2idle]" in mem else ""),
            "deep_available": "deep" in mem}


def wol_enable(iface):
    if not (isinstance(iface, str) and IFACE_RE.fullmatch(iface) and os.path.isdir(os.path.join(SYS_NET, iface))):
        return {"ok": False, "msg": "unknown network adapter"}
    if os.path.exists(os.path.join(SYS_NET, iface, "wireless")):
        return {"ok": False, "msg": "Wake-on-LAN only works on a network cable adapter, not Wi-Fi"}
    if not shutil.which("ethtool") and shutil.which("apt-get"):
        run(["apt-get", "install", "-y", "-qq", "ethtool"], timeout=300,
            env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))
    eth = shutil.which("ethtool")
    if not eth:
        return {"ok": False, "msg": "The 'ethtool' program is missing and couldn't be installed"}
    r = run([eth, "-s", iface, "wol", "g"], timeout=20)
    if r.returncode != 0:
        return {"ok": False, "msg": "The adapter refused: %s" % (r.stderr.strip()[-200:] or "unknown error")}
    wake = os.path.join(SYS_NET, iface, "device", "power", "wakeup")
    if os.path.exists(wake):
        try:
            with open(wake, "w") as f:
                f.write("enabled")
        except OSError:
            pass
    # keep it on after a reboot ...
    with open(WOL_UNIT + ".tmp", "w") as f:
        f.write("[Unit]\nDescription=Wake-on-LAN for BeamMP EasyServer\nAfter=network.target\n\n"
                "[Service]\nType=oneshot\nExecStart=%s -s %s wol g\n\n[Install]\nWantedBy=multi-user.target\n" % (eth, iface))
    os.chmod(WOL_UNIT + ".tmp", 0o644)
    os.replace(WOL_UNIT + ".tmp", WOL_UNIT)
    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", "beammp-easyserver-wol.service"])
    # ... and stop NetworkManager from switching it off again
    nm = shutil.which("nmcli")
    if nm:
        for line in run([nm, "-t", "-f", "UUID,DEVICE", "connection", "show", "--active"], timeout=20).stdout.splitlines():
            uuid_, _, dev = line.partition(":")
            if dev == iface and re.fullmatch(r"[0-9a-f-]{36}", uuid_):
                run([nm, "connection", "modify", uuid_, "802-3-ethernet.wake-on-lan", "magic"], timeout=20)
    st = next((a for a in adapters() if a["name"] == iface), {})
    return {"ok": st.get("wol") == "on", "msg": "Wake-on-LAN is on" if st.get("wol") == "on"
            else "The adapter didn't switch Wake-on-LAN on - it may need a BIOS setting first"}


SLEEP_TARGETS = ("sleep.target", "suspend.target")


def go_sleep():
    if not can_suspend():
        return {"ok": False, "msg": "This computer doesn't support sleep"}
    masked = [t for t in SLEEP_TARGETS if run(["systemctl", "is-enabled", t]).stdout.strip() == "masked"]
    eth, iface = shutil.which("ethtool"), ""
    if os.path.exists(WOL_UNIT):
        m = re.search(r"-s (\S+) wol g", _sysread(WOL_UNIT))
        iface = m.group(1) if m and IFACE_RE.fullmatch(m.group(1)) else ""
    # The installer blocks sleep so the desktop never sends the server to sleep by itself:
    # unblock it just for this nap and block it again after waking up.
    script = ""
    if eth and iface:
        script += "%s -s %s wol g; " % (eth, iface)
    if masked:
        script += "systemctl unmask %s; " % " ".join(masked)
    script += "sleep 1; systemctl suspend -i; "
    if masked:
        script += "sleep 5; systemctl mask %s; " % " ".join(masked)
    r = run(["systemd-run", "--no-block", "--collect", "--unit=beammp-easyserver-sleep-%d" % int(time.time()),
             "/bin/sh", "-c", script])
    return {"ok": r.returncode == 0, "msg": "going to sleep" if r.returncode == 0 else (r.stderr.strip()[-200:] or "failed")}


def rtc_wake(at):
    """Wake the computer up by itself at a time (seconds since 1970), or cancel it (at=0)."""
    if not shutil.which("rtcwake"):
        return {"ok": False, "msg": "rtcwake missing"}
    try:
        at = int(at or 0)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "bad time"}
    if at and not (time.time() + 60 < at < time.time() + 40 * 86400):
        return {"ok": False, "msg": "time out of range"}
    r = run(["rtcwake", "-m", "no", "-t", str(at)] if at else ["rtcwake", "-m", "disable"], timeout=20)
    return {"ok": r.returncode == 0, "msg": "set" if r.returncode == 0 else (r.stderr.strip()[-200:] or "failed")}


def handle(req):
    a = req.get("action")
    if a == "flood-protect":
        return flood_protect(req.get("state"), req.get("ports") or [])
    if a == "flood-status":
        return flood_status()
    if a == "guard-block":
        return guard_block(req.get("ports"), req.get("ips"))
    if a in ("start", "stop", "restart"):
        return systemctl(a, unit_for(req.get("server")))
    if a == "create-server":
        return create_server(req.get("server"), req.get("config"), bool(req.get("start")))
    if a == "delete-server":
        return delete_server(req.get("server"))
    if a == "set-limits":
        return set_limits(req.get("server"), req.get("cpu_cores"), req.get("ram_mb"), req.get("upload_kbps"))
    if a == "update-server":
        return update_server()
    if a == "set-secret":
        return set_secret(req.get("name"), req.get("value", ""))
    if a == "unset-secret":
        return set_secret(req.get("name"), "")
    if a == "restart-dashboard":
        run(["systemd-run", "--no-block", "--on-active=2", "--unit=beammp-dashboard-restart-%d" % int(time.time()),
             "/bin/systemctl", "restart", "beammp-dashboard.service"])
        return {"ok": True, "msg": "restarting"}
    if a == "self-update":         # nothing but the version is read: no address, no file name
        return start_self_update(req.get("version"), req.get("retry") is True)
    if a == "firewall-remote":
        return firewall(req.get("state"), req.get("port"))
    if a == "firewall-game":
        return firewall_game(req.get("old"), req.get("new"))
    if a == "firewall-status":
        return firewall_status()
    if a == "power-status":
        return power_status()
    if a == "wol-enable":
        return wol_enable(req.get("iface"))
    if a == "sleep":
        return go_sleep()
    if a == "rtc-wake":
        return rtc_wake(req.get("at"))
    return {"ok": False, "msg": "unknown action"}


def main():
    try:
        dash_uid = pwd.getpwnam("beammp-dash").pw_uid
    except KeyError:
        sys.exit("user beammp-dash missing")
    os.makedirs(OUT, exist_ok=True)
    os.chmod(OUT, 0o755)
    # the request folder must belong to the dashboard user and nobody else
    st = os.lstat(IN)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != dash_uid or st.st_mode & 0o077:
        sys.exit("unsafe request folder")
    blocked = None
    if not data_dir_ok(dash_uid):
        # a dashboard that runs on a swapped data folder gets nothing done as root
        blocked = {"ok": False, "msg": "The dashboard's data folder was replaced or has the wrong owner - "
                                       "check %s and run the installer again" % DATA_DIR}
    else:
        fw_ports()                # makes the list of our game ports on the first run
    for _ in range(200):          # handle everything that is waiting
        names = sorted(n for n in os.listdir(IN) if n.endswith(".req"))
        if not names:
            break
        for n in names:
            path = os.path.join(IN, n)
            rid = n[:-4]
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                continue
            try:
                fst = os.fstat(fd)
                ok_file = stat.S_ISREG(fst.st_mode) and fst.st_uid == dash_uid and fst.st_size <= 65536
                raw = os.read(fd, 65537) if ok_file else b""
            finally:
                os.close(fd)
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if not ok_file or not re.fullmatch(r"[a-f0-9]{32}", rid):
                continue
            try:
                req = json.loads(raw)
                if not isinstance(req, dict) or req.get("id") != rid:
                    raise ValueError
                res = blocked or handle(req)
            except Exception as e:
                res = {"ok": False, "msg": "bad request (%s)" % e.__class__.__name__}
            out = os.path.join(OUT, rid + ".json")
            with open(out + ".tmp", "w") as f:
                json.dump(res, f)
            os.chmod(out + ".tmp", 0o644)
            os.replace(out + ".tmp", out)
    # tidy up old answers
    for n in os.listdir(OUT):
        p = os.path.join(OUT, n)
        try:
            if time.time() - os.lstat(p).st_mtime > 600:
                os.unlink(p)
        except OSError:
            pass


if __name__ == "__main__":
    if sys.argv[1:] == ["--shape"]:
        if os.geteuid() == 0:
            fw_ports()            # a server is starting: remember the ports in use (first run only)
            print(shape() or "no upload limits")
        sys.exit(0)
    main()
