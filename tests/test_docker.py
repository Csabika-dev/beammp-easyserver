"""The Docker version: docker/supervisor.py (the container's main process).

Runs everywhere, Windows included: no Docker, no HTTP. The supervisor is imported as a module and its
functions are driven with temp folders, a fake environment and fake processes. Tests that need real
POSIX behaviour (file modes, process groups, signals) are skipped on Windows; the Linux CI runs them.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import ast
import base64
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SUP_PATH = os.path.join(ROOT, "docker", "supervisor.py")
IS_WIN = os.name == "nt"


def load_supervisor():
    spec = importlib.util.spec_from_file_location("easy_supervisor", SUP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


with mock.patch("subprocess.Popen", side_effect=AssertionError("Popen at import")), \
        mock.patch("threading.Thread.start", side_effect=AssertionError("thread at import")):
    S = load_supervisor()

with open(SUP_PATH, encoding="utf-8") as _f:
    SUP_SRC = _f.read()
SUP_AST = ast.parse(SUP_SRC)


def module_literal(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise KeyError(name)


CONFIG = ('# test\n[General]\nName = "Test"\nPort = 30814\nAuthKey = ""\nIP = "::"\nPrivate = true\n\n'
          '[Misc]\nImScaredOfUpdates = false\n')
KEY = "abcd1234-ef56-7890-abcd-1234567890ab"


class FakeProc:
    """A child that ignores SIGINT/SIGTERM unless told otherwise; SIGKILL always ends it."""

    def __init__(self, pid=4242, obeys=()):
        self.pid = pid
        self.rc = None
        self.obeys = obeys
        self.got = []
        self.stdin = io.BytesIO()

    def poll(self):
        return self.rc

    def wait(self, timeout=None):
        return self.rc

    def send_signal(self, sig):
        self.got.append(sig)
        if sig == S.SIGKILL:
            self.rc = -9
        elif sig in self.obeys:
            self.rc = 0


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-docker-")
        self.home = os.path.join(self.tmp, "home")
        self.run = os.path.join(self.tmp, "run")
        self.dash = os.path.join(self.tmp, "dash")
        os.makedirs(self.home)
        os.makedirs(os.path.join(self.dash, "EasyServerStats"))
        with open(os.path.join(self.dash, "EasyServerStats", "main.lua"), "w", newline="") as f:
            f.write("-- plugin v2\n")
        with open(os.path.join(self.dash, "dashboard.py"), "w") as f:
            f.write('EASY_VERSION = "9.9.9"\n')
        self.asset = os.path.join(self.tmp, "asset")
        with open(self.asset, "w") as f:
            f.write("BeamMP-Server.debian.12.x86_64\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self, env=None, prepare=True):
        e = {"PATH": "/usr/bin", "SERVER_PORT": "30814", "DASHBOARD_PORT": "30815"}
        e.update(env or {})
        st = S.State(env=e, home=self.home, run=self.run, dash_dir=self.dash, asset_file=self.asset)
        if prepare:
            with mock.patch.object(S, "say"):
                self.assertTrue(S.prepare_volume(st))
        return st

    def write(self, rel, text):
        p = os.path.join(self.home, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return p

    def read(self, rel):
        with open(os.path.join(self.home, *rel.split("/")), encoding="utf-8", newline="") as f:
            return f.read()


# ---------------------------------------------------------------- static
class Static(unittest.TestCase):
    def test_04_secret_names_match_the_dashboard(self):
        with open(os.path.join(ROOT, "dashboard", "dashboard.py"), encoding="utf-8") as f:
            dash = ast.parse(f.read())
        self.assertEqual(module_literal(SUP_AST, "SECRET_NAMES"), module_literal(dash, "SECRET_NAMES"))

    def test_constants_are_literals(self):
        for name in ("READY_LINE", "SECRET_NAMES", "ASSET_RE", "VERSION_RE", "RELEASES", "HOME", "CRASH_LIMIT",
                     "STOP_GRACE", "STATUS_EVERY", "KNOWN_ENV"):
            module_literal(SUP_AST, name)
        self.assertEqual(module_literal(SUP_AST, "READY_LINE"), "EasyServer is ready")
        self.assertEqual(module_literal(SUP_AST, "STOP_GRACE"), 7)
        self.assertEqual(module_literal(SUP_AST, "STATUS_EVERY"), 10)
        self.assertEqual(module_literal(SUP_AST, "CRASH_LIMIT"), (5, 600))
        self.assertEqual(module_literal(SUP_AST, "ASSET_RE"), r"BeamMP-Server\.[a-z]+\.\d+(\.\d+)?\.(x86_64|arm64)")

    def test_asset_regex_is_the_root_helpers(self):
        with open(os.path.join(ROOT, "linux", "control.py"), encoding="utf-8") as f:
            self.assertIn('r"%s"' % S.ASSET_RE, f.read())

    def test_13a_import_is_safe(self):
        # module level: imports, constant assignments, functions, classes and the __main__ guard only
        for node in SUP_AST.body:
            ok = isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef, ast.Assign))
            ok = ok or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))      # docstring
            ok = ok or (isinstance(node, ast.If) and "__name__" in ast.unparse(node.test))
            self.assertTrue(ok, "module-level statement: %s" % ast.unparse(node)[:80])
            if isinstance(node, ast.Assign):
                for call in [n for n in ast.walk(node.value) if isinstance(n, ast.Call)]:
                    self.assertIn(ast.unparse(call.func), ("getattr", "re.compile"), ast.unparse(node)[:80])
        for bad in ("import fcntl", "import pwd", "import grp", "import termios"):
            self.assertNotIn(bad, SUP_SRC)
        # importing it again starts nothing
        with mock.patch("subprocess.Popen", side_effect=AssertionError), \
                mock.patch("os.umask", side_effect=AssertionError), \
                mock.patch("signal.signal", side_effect=AssertionError):
            load_supervisor()

    def test_nothing_secret_is_printed(self):
        """No say()/print() call gets a key, a password or a secrets value."""
        bad_names = {"pw", "key", "value", "val", "found", "raw", "text", "cfg", "new"}
        for node in ast.walk(SUP_AST):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("say", "print"):
                for a in node.args:
                    for n in ast.walk(a):
                        if isinstance(n, ast.Name):
                            self.assertNotIn(n.id, bad_names, ast.unparse(node))
                        if isinstance(n, ast.Attribute):
                            self.assertNotIn(n.attr, ("secrets", "env"), ast.unparse(node))
        self.assertIsNone(re.search(r"(?<![\w.])print\(", SUP_SRC))      # everything goes through say()


# ---------------------------------------------------------------- the image files (WP3): Dockerfile, .dockerignore,
# compose, smoke test. Static checks only: Docker itself runs in the Linux "docker" CI job (tests/docker_smoke.sh).
def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def dockerfile_instructions():
    """[(INSTRUCTION, arguments)] with comments dropped and continuation lines joined."""
    out, cur = [], ""
    for line in _read("docker", "Dockerfile").splitlines():
        if not cur and (not line.strip() or line.lstrip().startswith("#")):
            continue
        if line.rstrip().endswith("\\"):
            cur += line.rstrip()[:-1] + " "
            continue
        cur += line
        word, _, rest = cur.strip().partition(" ")
        out.append((word.upper(), rest.strip()))
        cur = ""
    return out


def es_files():
    m = re.search(r"^ES_FILES=\(([^)]*)\)", _read("linux", "install.sh"), re.M)
    return m.group(1).split()


class Image(unittest.TestCase):
    def setUp(self):
        self.ins = dockerfile_instructions()

    def args(self, word):
        return [a for w, a in self.ins if w == word]

    def copies(self):
        """[(sources, destination)] of every COPY."""
        out = []
        for a in self.args("COPY"):
            parts = a.split()
            self.assertFalse(parts[0].startswith("--"), "COPY flags are not expected: " + a)
            out.append((parts[:-1], parts[-1]))
        return out

    # 13.1.2
    def test_02_dockerfile(self):
        frm = self.args("FROM")
        self.assertEqual(len(frm), 1)
        self.assertRegex(frm[0], r"^debian:12-slim@sha256:[0-9a-f]{64}$")       # pinned by digest (D10)
        # Docker user split (1.24.0): no USER; it starts as root and runs the server (1000) and dashboard (1001)
        self.assertEqual(self.args("USER"), [])
        self.assertEqual(self.args("STOPSIGNAL"), ["SIGINT"])
        self.assertEqual(self.args("ADD"), [])                                   # no ADD at all (no ADD http...)
        ep = json.loads(self.args("ENTRYPOINT")[0])
        self.assertEqual(ep, ["/usr/bin/tini", "--", "python3", "-I", "-B", "/opt/easyserver/supervisor.py"])
        self.assertEqual(self.args("VOLUME"), [])                                # compose declares the volume
        run = " ".join(self.args("RUN"))
        # the BeamMP server is never downloaded into the image (AGPL, BeamMP's terms; it updates on its own)
        for bad in ("curl", "wget", "github.com", "releases/", "urllib", "pip "):
            self.assertNotIn(bad, run)
        self.assertIn("tini", run)
        self.assertIn("--no-install-recommends", run)
        self.assertIn("rm -rf /var/lib/apt/lists/*", run)
        self.assertIn("python3 -m compileall -q /opt/easyserver", run)             # bytecode at build (read-only root)
        self.assertIn("chmod -R a+rX,go-w /opt/easyserver", run)
        self.assertIn("useradd --uid 1000", run)
        # Docker user split (1.24.0): the dashboard's own user, in the game server's group
        self.assertIn("groupadd --gid 1001 easydash", run)
        self.assertIn("useradd --uid 1001 --gid 1001 --no-create-home", run)
        self.assertIn("usermod -aG container easydash", run)
        self.assertNotIn("\\n", run)                       # line continuations are real ones, not a typed "\n"
        self.assertEqual(module_literal(SUP_AST, "SERVER_UID"), 1000)
        self.assertEqual(module_literal(SUP_AST, "DASH_UID"), 1001)
        self.assertEqual(module_literal(SUP_AST, "DASH_GID"), 1001)
        self.assertNotIn("TARGETARCH", " ".join(w + " " + a for w, a in self.ins))   # works without BuildKit
        self.assertIn('org.opencontainers.image.version="$EASY_VERSION"', " ".join(self.args("LABEL")))
        self.assertEqual(self.args("ARG"), ["EASY_VERSION"])

    def test_program_files_stay_read_only(self):
        """The code is root's and the container users can't change it (spec 4.1): no chown, one chmod that only
        takes write rights away, after every COPY and after the bytecode is written (Docker user split: there is no
        USER line any more, so the chmod must come after the last COPY)."""
        run = " ".join(self.args("RUN"))
        self.assertNotIn("chown", run)
        chmods = [c for a in self.args("RUN") for c in re.findall(r"chmod\s+[^&]*?(?=\s*(?:&&|$))", a)]
        self.assertEqual(chmods, ["chmod -R a+rX,go-w /opt/easyserver"])
        words = [w for w, _ in self.ins]
        chmod_at = [i for i, (w, a) in enumerate(self.ins) if w == "RUN" and "chmod" in a][0]
        self.assertLess(max(i for i, w in enumerate(words) if w == "COPY"), chmod_at)
        self.assertIn("compileall", self.ins[chmod_at][1])
        self.assertNotIn("USER", words)

    def test_02_every_program_file_is_copied(self):
        copied = {}
        for srcs, dest in self.copies():
            for s in srcs:
                copied[s] = dest
        files = es_files()
        self.assertIn("dashboard.py", files)
        for name in files:
            self.assertEqual(copied.get("dashboard/" + name), "/opt/easyserver/dashboard/", name)
        self.assertEqual(copied.get("dashboard/whatsnew.json"), "/opt/easyserver/dashboard/")
        self.assertEqual(copied.get("dashboard/lang/"), "/opt/easyserver/dashboard/lang/")
        self.assertEqual(copied.get("dashboard/EasyServerStats/main.lua"),
                         "/opt/easyserver/dashboard/EasyServerStats/main.lua")
        self.assertEqual(copied.get("docker/supervisor.py"), "/opt/easyserver/supervisor.py")
        for src in copied:
            self.assertTrue(os.path.exists(os.path.join(ROOT, *src.rstrip("/").split("/"))), src)
        # nothing from the build tools, the tests or the UI sources
        self.assertFalse([s for s in copied if s.startswith(("dashboard/ui", "tests", "tools", "linux", "windows"))])

    def test_paths_match_the_supervisor(self):
        """The supervisor finds what the Dockerfile puts in the image, under the names it expects."""
        run = " ".join(self.args("RUN"))
        m = re.search(r'echo "(BeamMP-Server\.debian\.12)\.\$a" > (\S+)', run)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(2), module_literal(SUP_AST, "ASSET_FILE"))
        self.assertIn("amd64) a=x86_64;;", run)
        self.assertIn("arm64) a=arm64;;", run)
        for arch in ("x86_64", "arm64"):
            self.assertRegex(m.group(1) + "." + arch, "^%s$" % S.ASSET_RE)
        dests = [d for _, d in self.copies()]
        self.assertIn(module_literal(SUP_AST, "DASH_DIR") + "/", dests)
        self.assertTrue(module_literal(SUP_AST, "DASH_DIR").startswith(module_literal(SUP_AST, "APP_DIR") + "/"))
        self.assertIn(module_literal(SUP_AST, "APP_DIR") + "/supervisor.py", dests)
        self.assertEqual(self.args("WORKDIR"), [module_literal(SUP_AST, "HOME")])

    def test_environment(self):
        env = {}
        for a in self.args("ENV"):
            for k, v in re.findall(r"(\w+)=(\S+)", a):
                env[k] = v
        self.assertEqual(env["EASY_CONTAINER"], "docker")
        self.assertEqual(env["HOME"], module_literal(SUP_AST, "HOME"))
        self.assertEqual(env["BEAMMP_DIR"], module_literal(SUP_AST, "HOME"))
        self.assertEqual((env["SERVER_PORT"], env["DASHBOARD_PORT"]), ("30814", "30815"))
        self.assertEqual(env["BEAMMP_SERVER_VERSION"], "latest")
        for k in ("PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE"):
            self.assertEqual(env[k], "1")
        # nothing secret is baked into the image, and every other variable is one the supervisor reads
        for name in list(S.SECRET_NAMES) + ["EASY_OWNER_PASSWORD", "EASY_RESET_LOGIN"]:
            self.assertNotIn(name, env)
        known = set(module_literal(SUP_AST, "KNOWN_ENV"))
        self.assertEqual(set(env) - known, {"PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE"})
        expose = " ".join(self.args("EXPOSE")).split()
        self.assertEqual(sorted(expose), ["30814/tcp", "30814/udp", "30815/tcp"])
        # the defaults the supervisor falls back to are the same numbers
        cfg = S.check_env({}, asset_file=os.path.join(HERE, "no-such-asset-file"))
        self.assertEqual((cfg["server_port"], cfg["dash_port"]), (30814, 30815))

    # 13.1.3
    def test_03_dockerignore(self):
        lines = [x.strip() for x in _read(".dockerignore").splitlines() if x.strip() and not x.startswith("#")]
        self.assertEqual(lines[0], "*")                       # an allow-list: nothing else reaches the build
        incl = [x[1:] for x in lines if x.startswith("!")]
        for p in incl:
            self.assertTrue(os.path.exists(os.path.join(ROOT, *p.rstrip("/").split("/"))), p)
            self.assertFalse(p.startswith(".") or "*" in p, p)
        self.assertIn("**/__pycache__", lines)
        # every COPY source is let in (else the build fails), and nothing is let in that isn't copied
        srcs = {s for ss, _ in self.copies() for s in ss}
        self.assertEqual(set(incl), srcs)
        for bad in (".claude", "android", "node_modules", "Work-in-progress", ".env", "tests", "site"):
            self.assertFalse([p for p in incl if bad in p], bad)

    def test_compose_file(self):
        c = _read("docker", "docker-compose.yml")
        self.assertIn("image: ghcr.io/csabika-dev/beammp-easyserver:latest", c)
        for line in ("read_only: true", "cap_drop: [ALL]", 'security_opt: ["no-new-privileges:true"]',
                     "stdin_open: true", "stop_grace_period: 40s", "restart: unless-stopped",
                     "- /tmp:size=64m,mode=1777", "- beammp-data:/home/container"):
            self.assertIn(line, c)
        # both ports are the same number inside and outside, and match the environment
        ports = re.findall(r'^\s*- "(\d+):(\d+)/(tcp|udp)"', c, re.M)
        self.assertEqual(sorted(ports), [("30814", "30814", "tcp"), ("30814", "30814", "udp"),
                                         ("30815", "30815", "tcp")])
        self.assertIn('SERVER_PORT: "30814"', c)
        self.assertIn('DASHBOARD_PORT: "30815"', c)
        self.assertIn('EASY_RESET_LOGIN: "${EASY_RESET_LOGIN:-0}"', c)    # the reset works from .env (final pass)
        # secrets only come from .env, never written into the file
        self.assertIn("BEAMMP_AUTH_KEY: ${BEAMMP_AUTH_KEY:-}", c)
        self.assertIn("EASY_OWNER_PASSWORD: ${EASY_OWNER_PASSWORD:-}", c)
        envs = re.findall(r"^      (\w+):", c, re.M)
        self.assertTrue(envs and set(envs) <= set(module_literal(SUP_AST, "KNOWN_ENV")), envs)
        self.assertNotIn("privileged", c)
        self.assertNotIn("user: root", c)
        # nothing that widens what the container can do or see on the host
        for bad in ("user:", "network_mode", "pid:", "ipc:", "devices:", "userns_mode", "docker.sock",
                    "seccomp", "apparmor"):
            self.assertNotIn(bad, c)
        # Docker user split (1.24.0): exactly these six rights come back, right after cap_drop, nothing else
        self.assertEqual(c.count("cap_add"), 1)
        self.assertIn("    cap_drop: [ALL]\n", c)
        lines = c.splitlines()
        drop_at = lines.index("    cap_drop: [ALL]")
        add_at = lines.index("    cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, KILL, SETGID, SETUID]")
        self.assertTrue(drop_at < add_at and all(x.lstrip().startswith("#") for x in lines[drop_at + 1:add_at]))
        self.assertNotIn("SYS_", c)
        self.assertNotIn("NET_", c)
        self.assertEqual(re.findall(r'^\s*- ([^"\s#]+:/[^\s#]*)', c, re.M), ["beammp-data:/home/container"])

    def test_smoke_script(self):
        s = _read("tests", "docker_smoke.sh")
        self.assertTrue(s.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("set -euo pipefail", s)
        self.assertIsNone(re.search(r"^\s*set -[a-z]*x", s, re.M))              # never trace (secrets)
        # secrets reach docker through the environment only, never as -e NAME=value on a command line
        self.assertIn("-e EASY_OWNER_PASSWORD ", s)
        self.assertNotRegex(s, r"-e (EASY_OWNER_PASSWORD|BEAMMP_AUTH_KEY)=")
        self.assertNotRegex(s, r'echo[^\n]*\$\{?(EASY_OWNER_PASSWORD|FAKE_KEY)')
        for need in ("--read-only", "--tmpfs /tmp:mode=1777", "--cap-drop ALL",
                     "--security-opt no-new-privileges:true", "PANEL_UID=988", "P_SERVER_UUID=",
                     "EASY_RESET_LOGIN=1", "docker kill -s INT", "docker stop", "docker diff", "--real-download",
                     "--entrypoint ldd", "/environ", ".pteroignore", "secrets.container", "login-reset.done",
                     "Port = 30814", 'READY="%s"' % S.READY_LINE, "Stopped."):
            self.assertIn(need, s)
        # the console lines it waits for are the supervisor's own
        for msg in ("MSG_KEY_MOVED", "MSG_PW_SET", "MSG_PW_RESET", "MSG_RESET_AGAIN", "MSG_STOPPED", "MSG_DOWNLOADED"):
            self.assertIn(module_literal(SUP_AST, msg), s, msg)
        self.assertIn(module_literal(SUP_AST, "MSG_NO_KEY").split(":")[0], s)
        self.assertIn((module_literal(SUP_AST, "MSG_DASH_URL") % 30815).split(" (")[0], s)
        # Docker user split (1.24.0): the split sections wait for the supervisor's own lines and answers
        for msg in ("MSG_USERS_SPLIT", "MSG_MIGRATED", "MSG_NO_HUNT", "MSG_NO_RIGHTS", "ANS_NOT_AVAILABLE"):
            self.assertIn('="%s"' % module_literal(SUP_AST, msg), s, msg)
        self.assertIn('="%s"' % (module_literal(SUP_AST, "MSG_USERS_ONE") % 1000), s)
        self.assertIn('="%s"' % (module_literal(SUP_AST, "MSG_USERS_PANEL") % 988), s)
        self.assertIn('="%s"' % (module_literal(SUP_AST, "MSG_LINKS_REMOVED") % 1), s)
        for need in ("{{.Config.User}}", "nosy_server", "check_nosy", "protected_regular", "O_TRUNC", "sleep 600",
                     "--user 1000:1000", "sudo ln ","Resources/Client 2770 1000 1000",
                     ". 1770 0 1000", ".easyserver 750 1001 1001", ".easyserver/secrets.container 600 0 0",
                     "ServerConfig.toml 660 1000 1000", "BeamMP-Server 755 0 0",
                     "dashboard 1001,1001,1001,1001/1000", "server 1000,1000,1000,1000/"):
            self.assertIn(need, s)

    def test_smoke_script_checks_cannot_be_dropped_quietly(self):
        s = _read("tests", "docker_smoke.sh")

        def body(fn):
            m = re.search(r"^%s\(\) \{(.*?)^\}" % fn, s, re.M | re.S)
            self.assertIsNotNone(m, fn)
            return m.group(1)

        # every container runs hardened, as the panel uid; nothing runs privileged or as root
        rb = body("run_box")
        for need in ('--user "$PANEL_UID:$PANEL_UID"', "--read-only", "--tmpfs /tmp:mode=1777", "--cap-drop ALL",
                     "--security-opt no-new-privileges:true", "-e EASY_OWNER_PASSWORD "):
            self.assertIn(need, rb)
        logical = re.sub(r"\\\n\s*", " ", s).splitlines()
        runs = [ln for ln in logical if re.search(r"^[^#]*\bdocker run\b", ln)]
        self.assertGreaterEqual(len(runs), 3)
        for ln in runs:
            for need in ("--read-only", "--cap-drop ALL", "--security-opt no-new-privileges:true"):
                self.assertIn(need, ln)
        for bad in ("--privileged", "--user 0", "--user root", "docker.sock", "--network host", "--pid", "--init",
                    "--userns"):
            self.assertNotIn(bad, re.sub(r"(?m)^MSG_\w+=.*$", "", s))      # (console texts may name them)
        # Docker user split (1.24.0): rights come back only inside run_split, exactly the six of the compose file;
        # run_split itself starts as root (no --user of its own) like docker-compose.yml, with no panel variable
        rs = body("run_split")
        self.assertEqual(sorted(re.findall(r"--cap-add (\w+)", rs)),
                         ["CHOWN", "DAC_OVERRIDE", "FOWNER", "KILL", "SETGID", "SETUID"])
        self.assertNotIn("--cap-add", s.replace(rs, ""))
        for need in ("--read-only", "--tmpfs /tmp:mode=1777", "--cap-drop ALL",
                     "--security-opt no-new-privileges:true", "-e EASY_OWNER_PASSWORD "):
            self.assertIn(need, rs)
        for bad in ("--user", "P_SERVER_UUID"):
            self.assertNotIn(bad, rs)
        # every container is stopped through stop_box, which checks the exit code and the whole console for leaks
        sb = body("stop_box")
        for need in ('[[ "$code" == 0 ]] || fail', 'log_leaks "$n"', "log_has \"$n\" 'AuthKey = \"'", "Stopped."):
            self.assertIn(need, sb)
        started = set(re.findall(r"^\s*run_(?:box|split) (smoke-[\w-]+)", s, re.M))
        stopped = set(re.findall(r"^\s*stop_box (smoke-[\w-]+)", s, re.M))
        self.assertEqual(started, {"smoke-real", "smoke-1", "smoke-2", "smoke-3", "smoke-4",
                                   "smoke-5a", "smoke-5", "smoke-6"})
        self.assertEqual(started, stopped)
        # Docker user split (1.24.0): the container without the rights stops by itself; its own block checks that
        for need in ("NAMES+=(smoke-norights)", 'code="$(timeout 30 docker wait smoke-norights)"',
                     '[[ "$code" == 1 ]] || fail', 'log_has smoke-norights "$MSG_NO_RIGHTS" || fail',
                     "if log_leaks smoke-norights; then fail",
                     'cmp -s "$WORK/v8.before" "$WORK/v8.after" || fail'):
            self.assertIn(need, s)
        # ... and the split checks are really there
        cn = body("check_nosy")
        for need in ("^probe [a-z0-9-]+: ok$", 'if file_leaks "$f"; then fail', "PRIVATE KEY",
                     "list-data secrets tls-key settings hardlinked-key ctl-in mv-data mv-binary", "environ-"):
            self.assertIn(need, cn)
        self.assertEqual(re.findall(r"^\s*check_nosy (smoke-[\w-]+)", s, re.M), ["smoke-5", "smoke-6"])
        for need in ('if log_has smoke-5 "$MSG_NO_HUNT"; then fail', 'if log_has smoke-6 "$MSG_MIGRATED"; then fail',
                     "[[ -z \"$left\" ]] || fail", 'grep -q "sleep 600" <<<"$left" || fail',
                     'grep -qx "dashboard 1001,1001,1001,1001/1000"',
                     '[[ -z "$(docker image inspect -f \'{{.Config.User}}\' "$IMAGE")" ]] || fail'):
            self.assertIn(need, s)
        self.assertIn('grep -qaF -f "$SECRETS_FILE" <<<"$l"', body("log_leaks"))
        # the leak and environment checks are really there
        for need in ('if file_leaks "$WORK/env1"; then fail', 'if file_leaks "$V1/ServerConfig.toml"; then fail',
                     'sudo grep -qaF -f "$KEY_FILE" "$WORK/denv1"', '[[ -z "$changes" ]] || fail',
                     "EASY_OWNER_PASSWORD|BEAMMP_AUTH_KEY|P_SERVER_", 'grep -q "not found"',
                     "fail \"the BeamMP server's environment has panel or secret variables",
                     "fail \"the dashboard's environment has panel variables"):
            self.assertIn(need, s)
        # a secret is only ever written into the pattern files, never to the console
        for ln in s.splitlines():
            if re.search(r"\b(echo|printf|cat)\b", ln) and re.search(r"\$\{?(EASY_OWNER_PASSWORD|FAKE_KEY)\b", ln):
                self.assertRegex(ln, r'> "\$(SECRETS_FILE|KEY_FILE)"\s*$', ln)

    @unittest.skipIf(IS_WIN or not shutil.which("bash"), "bash syntax check runs on Linux")
    def test_smoke_script_parses(self):
        r = subprocess.run(["bash", "-n", os.path.join(ROOT, "tests", "docker_smoke.sh")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_ci_runs_the_smoke_test(self):
        y = _read(".github", "workflows", "tests.yml")
        m = re.search(r"^  docker:\n(.*?)(?=^  \w|\Z)", y, re.M | re.S)
        self.assertIsNotNone(m, "no docker job in tests.yml")
        job = m.group(1)
        self.assertIn("runs-on: ubuntu-latest", job)
        self.assertIn("docker build -f docker/Dockerfile", job)
        self.assertIn("bash tests/docker_smoke.sh easy:test", job)
        self.assertNotIn("--real-download", job)                  # no download from BeamMP on every push
        self.assertEqual(re.findall(r"uses: (\S+)", job), ["actions/checkout@v4"])
        for bad in ("docker push", "docker login", "packages: write", "secrets.", "continue-on-error", "|| true",
                    "if:", "--push"):
            self.assertNotIn(bad, job)
        self.assertIsNone(re.search(r"\bpush\b", job), "the test job never pushes an image")
        self.assertIn('test -n "$v"', job)                        # the image gets a real version label
        self.assertIn("python -m py_compile docker/supervisor.py", y)


# ---------------------------------------------------------------- pure text functions
class ConfigText(unittest.TestCase):
    def test_07_runtime_config(self):
        out = S.runtime_config(CONFIG, KEY, ipv6=True)
        self.assertIn('AuthKey = "%s"' % KEY, out)
        self.assertIn('IP = "::"', out)
        self.assertEqual(out.replace('AuthKey = "%s"' % KEY, 'AuthKey = ""'), CONFIG)
        # a bad key is dropped
        for bad in ('abc"; rm', "a b", "x\ny", ""):
            out = S.runtime_config(CONFIG, bad, ipv6=True)
            self.assertIn('AuthKey = ""', out)
            self.assertEqual(out, CONFIG)
        # no IPv6 -> listen on IPv4
        out = S.runtime_config(CONFIG, KEY, ipv6=False)
        self.assertIn('IP = "0.0.0.0"', out)
        self.assertNotIn('IP = "::"', out)
        self.assertEqual(len(out.splitlines()), len(CONFIG.splitlines()))
        # CRLF kept
        crlf = CONFIG.replace("\n", "\r\n")
        self.assertEqual(S.runtime_config(crlf, KEY, True).count("\r\n"), crlf.count("\r\n"))

    def test_08_sync_port(self):
        self.assertIs(S.sync_port(CONFIG, 30814), CONFIG)
        out = S.sync_port(CONFIG, 40000)
        self.assertEqual(out, CONFIG.replace("Port = 30814", "Port = 40000"))
        # missing: inserted right after [General]
        no = CONFIG.replace("Port = 30814\n", "")
        out = S.sync_port(no, 40000)
        self.assertIn("[General]\nPort = 40000\n", out)
        self.assertEqual(out.replace("Port = 40000\n", ""), no)
        # a Port in another section is not ours
        other = '[General]\nName = "x"\n[Other]\nPort = 1\n'
        out = S.sync_port(other, 40000)
        self.assertIn("[Other]\nPort = 1", out)
        self.assertIn("[General]\nPort = 40000\n", out)
        # no [General] at all
        self.assertTrue(S.sync_port('[Misc]\nA = 1\n', 40000).startswith("[General]\nPort = 40000\n"))
        # comment after the value, CRLF
        crlf = '[General]\r\nPort = 30814 # game port\r\nName = "x"\r\n'
        self.assertIs(S.sync_port(crlf, 30814), crlf)
        self.assertEqual(S.sync_port(crlf, 40000), '[General]\r\nPort = 40000\r\nName = "x"\r\n')
        # the default config already has the right port
        dflt = S.DEFAULT_CONFIG.format(port=30814)
        self.assertIs(S.sync_port(dflt, 30814), dflt)

    def test_13b_migrate_plain_key(self):
        text = CONFIG.replace('AuthKey = ""', 'AuthKey = "%s"' % KEY)
        new, key = S.migrate_plain_key(text, "")
        self.assertEqual(key, KEY)
        self.assertNotIn(KEY, new)
        self.assertIn(S.KEY_LINE, new)
        self.assertEqual(new.replace(S.KEY_LINE, 'AuthKey = ""'), CONFIG)
        # key in the panel: blanked, not stored
        new, key = S.migrate_plain_key(text, "panelkey123")
        self.assertIsNone(key)
        self.assertNotIn(KEY, new)
        # (a key that is already stored is replaced: FinalPassSupervisor.test_new_key_in_the_config_...)
        # bad keys: blanked but never stored
        for bad in ("abc; rm", " " + KEY, "short", "a" * 129):
            new, key = S.migrate_plain_key(CONFIG.replace('AuthKey = ""', 'AuthKey = "%s"' % bad), "")
            self.assertIsNone(key, bad)
            self.assertNotIn(bad, new)
            self.assertIn(S.KEY_LINE, new)
        # single quotes too
        new, key = S.migrate_plain_key(CONFIG.replace('AuthKey = ""', "AuthKey = '%s'" % KEY), "")
        self.assertEqual(key, KEY)
        # nothing to do
        self.assertEqual(S.migrate_plain_key(CONFIG, ""), (CONFIG, None))
        no = CONFIG.replace('AuthKey = ""\n', "")
        self.assertEqual(S.migrate_plain_key(no, ""), (no, None))
        done = CONFIG.replace('AuthKey = ""', S.KEY_LINE)
        self.assertEqual(S.migrate_plain_key(done, ""), (done, None))


# ---------------------------------------------------------------- environment
class Env(Base):
    def test_13_check_env(self):
        ok = S.check_env({"SERVER_PORT": "30814", "DASHBOARD_PORT": "30815"}, self.asset)
        self.assertEqual((ok["error"], ok["server_port"], ok["dash_port"], ok["dash_off"]), ("", 30814, 30815, False))
        self.assertEqual(ok["container"], "docker")
        self.assertEqual(ok["asset"], "BeamMP-Server.debian.12.x86_64")
        self.assertEqual(S.check_env({}, self.asset)["server_port"], 30814)
        same = S.check_env({"SERVER_PORT": "30814", "DASHBOARD_PORT": "30814"}, self.asset)
        self.assertEqual(same["error"], "")
        self.assertTrue(same["dash_off"])
        self.assertIn(S.MSG_SAME_PORT, same["warnings"])
        for bad in ("80", "1023", "65536", "abc", "30814x", "-1", "3.5", "99999999"):
            self.assertTrue(S.check_env({"SERVER_PORT": bad}, self.asset)["error"], bad)
            self.assertTrue(S.check_env({"DASHBOARD_PORT": bad}, self.asset)["error"], bad)
        self.assertEqual(S.check_env({"P_SERVER_UUID": "abc"}, self.asset)["container"], "pterodactyl")
        for v in ("latest", "3.9.3", "v3.9.3", ""):
            self.assertIsNotNone(S.check_env({"BEAMMP_SERVER_VERSION": v}, self.asset)["version"], v)
        for v in ("3.9", "3.9.3.1", "../x", "v3.9.3; rm", "1234.1.1"):
            r = S.check_env({"BEAMMP_SERVER_VERSION": v}, self.asset)
            self.assertIsNone(r["version"], v)
            self.assertIn(S.MSG_BAD_VERSION, r["warnings"])
        # asset: env override when valid, otherwise the image's file
        self.assertEqual(S.check_env({"EASY_BEAMMP_ASSET": "BeamMP-Server.debian.12.arm64"}, self.asset)["asset"],
                         "BeamMP-Server.debian.12.arm64")
        self.assertEqual(S.check_env({"EASY_BEAMMP_ASSET": "../../etc/passwd"}, self.asset)["asset"],
                         "BeamMP-Server.debian.12.x86_64")
        self.assertEqual(S.check_env({}, os.path.join(self.tmp, "missing"))["asset"], "")

    def test_download_url(self):
        a = "BeamMP-Server.debian.12.x86_64"
        self.assertEqual(S.download_url(a, "latest"), S.RELEASES + "/latest/download/" + a)
        self.assertEqual(S.download_url(a, "v3.9.3"), S.RELEASES + "/download/v3.9.3/" + a)
        self.assertEqual(S.download_url(a, "3.9.3"), S.RELEASES + "/download/v3.9.3/" + a)
        self.assertIsNone(S.download_url(a, None))
        self.assertIsNone(S.download_url("evil", "latest"))

    def test_10_clean_env_has_no_secret(self):
        env = {"BEAMMP_AUTH_KEY": KEY, "EASY_OWNER_PASSWORD": "owner-password-123", "P_SERVER_UUID": "u",
               "P_SERVER_LOCATION": "x", "TZ": "Europe/Budapest", "MODS_PASSWORD": "leak", "VT_API_KEY": "leak2"}
        st = self.state(env)
        st.secrets = {"MODS_PASSWORD": "pw-stored-1234", "VT_API_KEY": "vt", "TOTP_SECRET": "totp",
                      "BEAMMP_AUTH_KEY": "stored-key-1"}
        ce = S.clean_env(st)
        self.assertEqual(set(ce), {"PATH", "HOME", "LANG", "TZ", "BEAMMP_DIR"})
        for n in list(S.SECRET_NAMES) + ["EASY_OWNER_PASSWORD"]:
            self.assertNotIn(n, ce)
        self.assertFalse([k for k in ce if k.startswith("P_SERVER")])
        for v in list(env.values()) + list(st.secrets.values()):
            if v not in ("Europe/Budapest",):
                self.assertNotIn(v, ce.values())
        # the dashboard gets the stored keys, but never the AuthKey or the panel password
        de = S.dash_env(st)
        self.assertEqual(de["MODS_PASSWORD"], "pw-stored-1234")
        self.assertEqual(de["TOTP_SECRET"], "totp")
        self.assertNotIn("BEAMMP_AUTH_KEY", de)
        self.assertNotIn(KEY, de.values())
        self.assertNotIn("stored-key-1", de.values())
        self.assertNotIn("EASY_OWNER_PASSWORD", de)
        self.assertNotIn("owner-password-123", de.values())
        self.assertFalse([k for k in de if k.startswith("P_SERVER")])
        self.assertEqual(de["HAS_AUTH_KEY"], "1")
        self.assertEqual(de["EASY_AUTHKEY_FROM_PANEL"], "1")
        self.assertEqual(de["EASY_CONTAINER"], "pterodactyl")
        self.assertEqual((de["DASHBOARD_PORT"], de["SERVER_PORT"]), ("30815", "30814"))
        self.assertEqual(de["EASY_CTL_IN"], os.path.join(self.run, "ctl-in"))
        self.assertEqual(de["EASY_RUN"], self.run)
        self.assertNotIn("EASY_LOGIN_RESET", de)
        # no key at all
        st2 = self.state()
        de2 = S.dash_env(st2)
        self.assertNotIn("HAS_AUTH_KEY", de2)
        self.assertNotIn("EASY_AUTHKEY_FROM_PANEL", de2)
        self.assertEqual(de2["EASY_CONTAINER"], "docker")

    def test_auth_key_panel_wins(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        st.secrets["BEAMMP_AUTH_KEY"] = "stored-key-1"
        self.assertEqual(st.auth_key(), KEY)
        st = self.state()
        st.secrets["BEAMMP_AUTH_KEY"] = "stored-key-1"
        self.assertEqual(st.auth_key(), "stored-key-1")
        st.secrets["BEAMMP_AUTH_KEY"] = 'bad"key'
        self.assertEqual(st.auth_key(), "")


# ---------------------------------------------------------------- volume, files
class Volume(Base):
    def test_prepare_volume(self):
        st = self.state()
        for sub in ("Resources/Client", "Resources/Server", ".easyserver"):
            self.assertTrue(os.path.isdir(os.path.join(self.home, *sub.split("/"))))
        for d in ("ctl-in", "ctl-out", "main"):
            self.assertTrue(os.path.isdir(os.path.join(self.run, d)))
            if not IS_WIN:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.run, d)).st_mode), 0o700)
        # missing home: refused with the plain line
        st = S.State(env={}, home=os.path.join(self.tmp, "nope"), run=self.run, dash_dir=self.dash)
        with mock.patch.object(S, "say") as say:
            self.assertFalse(S.prepare_volume(st))
        self.assertIn("is not writable by this user", say.call_args[0][0])

    @unittest.skipIf(IS_WIN, "links and modes are POSIX")
    def test_prepare_volume_refuses_links(self):
        os.symlink(self.tmp, os.path.join(self.home, ".easyserver"))
        st = S.State(env={}, home=self.home, run=self.run, dash_dir=self.dash)
        with mock.patch.object(S, "say"):
            self.assertFalse(S.prepare_volume(st))

    def test_ensure_config_and_sync(self):
        st = self.state({"SERVER_PORT": "40000"})
        self.assertTrue(S.ensure_config(st))
        text = self.read("ServerConfig.toml")
        self.assertIn("Port = 40000", text)
        self.assertIn('AuthKey = ""', text)
        self.assertIn('IP = "0.0.0.0"', text)
        self.assertIn("Private = true", text)
        self.assertIn('Name = "BeamMP EasyServer"', text)
        self.assertIn("# The AuthKey is NOT stored here: set it in your hosting panel or on the dashboard.", text)
        self.assertFalse(S.ensure_config(st))        # never overwritten
        self.assertFalse(S.sync_port_file(st))       # already right
        self.write("ServerConfig.toml", CONFIG)
        st.cfg["server_port"] = 40001
        self.assertTrue(S.sync_port_file(st))
        self.assertEqual(self.read("ServerConfig.toml"), CONFIG.replace("Port = 30814", "Port = 40001"))

    def test_migrate_key_file(self):
        st = self.state()
        self.write("ServerConfig.toml", CONFIG.replace('AuthKey = ""', 'AuthKey = "%s"' % KEY))
        with mock.patch.object(S, "say") as say:
            self.assertTrue(S.migrate_key_file(st))
        self.assertEqual(say.call_args[0][0], S.MSG_KEY_MOVED)
        self.assertNotIn(KEY, self.read("ServerConfig.toml"))
        self.assertEqual(S.load_secrets(st)["BEAMMP_AUTH_KEY"], KEY)
        with mock.patch.object(S, "say"):
            self.assertFalse(S.migrate_key_file(st))

    def test_install_plugin(self):
        st = self.state()
        self.assertTrue(S.install_plugin(st))
        self.assertEqual(self.read("Resources/Server/EasyServerStats/main.lua"), "-- plugin v2\n")
        self.assertFalse(S.install_plugin(st))       # same bytes: not written again
        self.write("Resources/Server/EasyServerStats/main.lua", "-- old\n")
        self.assertTrue(S.install_plugin(st))
        self.assertEqual(self.read("Resources/Server/EasyServerStats/main.lua"), "-- plugin v2\n")

    @unittest.skipIf(IS_WIN, "links are POSIX")
    def test_install_plugin_refuses_links(self):
        st = self.state()
        os.makedirs(os.path.join(self.home, "Resources", "Server"), exist_ok=True)
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        os.symlink(target, os.path.join(self.home, "Resources", "Server", "EasyServerStats"))
        self.assertFalse(S.install_plugin(st))
        self.assertEqual(os.listdir(target), [])

    def test_pteroignore(self):
        st = self.state()
        self.assertFalse(S.write_pteroignore(st))    # plain Docker: nothing
        self.assertFalse(os.path.exists(os.path.join(self.home, ".pteroignore")))
        st = self.state({"P_SERVER_UUID": "x"})
        self.assertTrue(S.write_pteroignore(st))
        self.assertEqual(self.read(".pteroignore"), ".easyserver/secrets.container\n.easyserver/migrate\n")
        # (an existing file gets the line added: FinalPassSupervisor.test_existing_pteroignore_...)

    def test_download_server(self):
        st = self.state()

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        seen = []

        def opener(body):
            def op(req, timeout=None):
                seen.append((req.full_url, req.get_header("User-agent"), timeout))
                return Resp(body)
            return op

        with mock.patch.object(S, "say"):
            ok, msg = S.download_server(st, opener(b"\x7fELF" + b"x" * 100))
        self.assertTrue(ok, msg)
        self.assertEqual(seen[0], (S.RELEASES + "/latest/download/BeamMP-Server.debian.12.x86_64",
                                   "BeamMP-EasyServer/9.9.9", 300))
        with open(st.binary, "rb") as f:
            self.assertEqual(f.read(4), b"\x7fELF")
        if not IS_WIN:
            self.assertEqual(stat.S_IMODE(os.stat(st.binary).st_mode), 0o755)
        # not a Linux program: refused, the old one stays, no temp file left
        with mock.patch.object(S, "say") as say:
            ok, msg = S.download_server(st, opener(b"<html>"))
        self.assertFalse(ok)
        self.assertIn(S.MSG_DOWNLOAD_FAILED, [c[0][0] for c in say.call_args_list])
        with open(st.binary, "rb") as f:
            self.assertEqual(f.read(4), b"\x7fELF")
        self.assertEqual([n for n in os.listdir(self.home) if n.startswith(".update-")], [])
        # too big
        with mock.patch.object(S, "MAX_BIN", 50), mock.patch.object(S, "say"):
            ok, msg = S.download_server(st, opener(b"\x7fELF" + b"y" * 100))
        self.assertFalse(ok)
        self.assertEqual([n for n in os.listdir(self.home) if n.startswith(".update-")], [])
        # pinned version
        st.cfg["version"] = "3.9.3"
        seen.clear()
        with mock.patch.object(S, "say"):
            S.download_server(st, opener(b"\x7fELF"))
        self.assertEqual(seen[0][0], S.RELEASES + "/download/v3.9.3/BeamMP-Server.debian.12.x86_64")


# ---------------------------------------------------------------- key store
class Secrets(Base):
    def test_09_round_trip(self):
        st = self.state()
        st.secrets = {"MODS_PASSWORD": "pässword with = signs", "TOTP_SECRET": "ABC", "BEAMMP_AUTH_KEY": KEY}
        S.save_secrets(st)
        st2 = self.state(prepare=False)
        self.assertEqual(S.load_secrets(st2), st.secrets)
        with open(st.secrets_file, encoding="ascii") as f:
            raw = f.read()
        self.assertNotIn(KEY, raw)            # base64, not readable at a glance (not encryption)
        if not IS_WIN:
            self.assertEqual(stat.S_IMODE(os.stat(st.secrets_file).st_mode), 0o600)

    def test_09_bad_lines_and_unknown_names(self):
        st = self.state()
        b64 = lambda s: base64.b64encode(s.encode()).decode()
        lines = ["MODS_PASSWORD=" + b64("good-password-1"), "garbage", "VT_API_KEY=!!!notbase64",
                 "UNKNOWN=" + b64("x"), "BEAMMP_AUTH_KEY_AB12=" + b64("k"), "TOTP_SECRET=" + b64("a\nb"),
                 "SMTP_PASSWORD=" + b64("x" * 2049), "=" + b64("x"), "DISCORD_WEBHOOK=" + b64("")]
        with open(st.secrets_file, "w") as f:
            f.write("\n".join(lines) + "\n")
        self.assertEqual(S.load_secrets(st), {"MODS_PASSWORD": "good-password-1"})

    def test_09_size_cap(self):
        st = self.state()
        b64 = base64.b64encode(b"late-password-123").decode()
        with open(st.secrets_file, "w") as f:
            f.write("# " + "x" * (64 * 1024) + "\nMODS_PASSWORD=" + b64 + "\n")
        self.assertEqual(S.load_secrets(st), {})

    def test_check_secret(self):
        self.assertEqual(S.check_secret("MODS_PASSWORD", "x"), "")
        self.assertTrue(S.check_secret("NOPE", "x"))
        self.assertTrue(S.check_secret("BEAMMP_AUTH_KEY_AB", "x"))
        self.assertTrue(S.check_secret("MODS_PASSWORD", "a\nb"))
        self.assertTrue(S.check_secret("MODS_PASSWORD", "x" * 2049))
        self.assertTrue(S.check_secret("MODS_PASSWORD", 5))


# ---------------------------------------------------------------- first password
class FirstPassword(Base):
    def run_fp(self, st):
        with mock.patch.object(S, "say") as say:
            r = S.first_password(st)
        return r, [c[0][0] for c in say.call_args_list]

    def test_13c_length_and_edge_spaces(self):
        for bad in ("short-11chr", " twelve chars ok", "twelve chars ok ", "", "x" * 129, "twelve\nchars-ok"):
            st = self.state({"EASY_OWNER_PASSWORD": bad})
            r, lines = self.run_fp(st)
            self.assertEqual(r, "bad", repr(bad))
            self.assertEqual(lines, [S.MSG_PW_BAD])
            self.assertNotIn("MODS_PASSWORD", S.load_secrets(st))
        st = self.state({"EASY_OWNER_PASSWORD": "twelve chars"})
        r, lines = self.run_fp(st)
        self.assertEqual((r, lines), ("set", [S.MSG_PW_SET]))
        self.assertEqual(S.load_secrets(st)["MODS_PASSWORD"], "twelve chars")
        # a stored password is never replaced without a reset
        st = self.state({"EASY_OWNER_PASSWORD": "another password"})
        S.load_secrets(st)
        self.assertEqual(self.run_fp(st), ("kept", []))
        self.assertEqual(S.load_secrets(st)["MODS_PASSWORD"], "twelve chars")

    def test_13c_reset_is_one_shot(self):
        st = self.state()
        st.secrets = {"MODS_PASSWORD": "old password!", "TOTP_SECRET": "T"}
        S.save_secrets(st)
        marker = os.path.join(st.data, S.RESET_MARKER)
        env = {"EASY_OWNER_PASSWORD": "new password!", "EASY_RESET_LOGIN": "1"}
        st = self.state(env)
        S.load_secrets(st)
        r, lines = self.run_fp(st)
        self.assertEqual((r, lines), ("reset", [S.MSG_PW_RESET]))
        self.assertTrue(st.login_reset)
        self.assertEqual(S.load_secrets(st), {"MODS_PASSWORD": "new password!"})
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(S.dash_env(st)["EASY_LOGIN_RESET"], "1")
        if not IS_WIN:
            self.assertEqual(stat.S_IMODE(os.stat(marker).st_mode), 0o600)
        # restarted with the switch still on: no second reset, only the reminder
        st.secrets["TOTP_SECRET"] = "T2"
        S.save_secrets(st)
        st = self.state(dict(env, EASY_OWNER_PASSWORD="third password"))
        S.load_secrets(st)
        r, lines = self.run_fp(st)
        self.assertEqual((r, lines), ("again", [S.MSG_RESET_AGAIN]))
        self.assertFalse(st.login_reset)
        self.assertEqual(S.load_secrets(st), {"MODS_PASSWORD": "new password!", "TOTP_SECRET": "T2"})
        # switched back to 0: the marker goes away
        st = self.state({"EASY_RESET_LOGIN": "0"})
        S.load_secrets(st)
        self.assertEqual(self.run_fp(st), ("kept", []))
        self.assertFalse(os.path.exists(marker))

    def test_reset_with_a_bad_password_changes_nothing(self):
        st = self.state()
        st.secrets = {"MODS_PASSWORD": "old password!", "TOTP_SECRET": "T"}
        S.save_secrets(st)
        st = self.state({"EASY_OWNER_PASSWORD": "short", "EASY_RESET_LOGIN": "1"})
        S.load_secrets(st)
        self.assertEqual(self.run_fp(st), ("bad", [S.MSG_PW_BAD]))
        self.assertEqual(S.load_secrets(st), {"MODS_PASSWORD": "old password!", "TOTP_SECRET": "T"})
        self.assertFalse(os.path.exists(os.path.join(st.data, S.RESET_MARKER)))

    def test_dashboard_gets_the_reset_once(self):
        st = self.state({"EASY_OWNER_PASSWORD": "new password!", "EASY_RESET_LOGIN": "1"})
        self.run_fp(st)
        with mock.patch.object(S, "_popen", return_value=FakeProc()) as po:
            self.assertTrue(S.start_dashboard(st))
        self.assertEqual(po.call_args[1]["env"]["EASY_LOGIN_RESET"], "1")
        self.assertNotIn("EASY_LOGIN_RESET", S.dash_env(st))


# ---------------------------------------------------------------- control requests
class Handle(Base):
    def test_11_refusals(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        self.assertEqual(S.handle(st, {"action": "firewall-game"}), {"ok": False, "msg": S.ANS_NOT_AVAILABLE})
        self.assertEqual(S.handle(st, {"action": "self-update"})["msg"], S.ANS_NOT_AVAILABLE)
        self.assertEqual(S.handle(st, {"action": "create-server"})["msg"], S.ANS_NOT_AVAILABLE)
        self.assertEqual(S.handle(st, {})["msg"], S.ANS_NOT_AVAILABLE)
        self.assertFalse(S.handle(st, ["start"])["ok"])
        for a in ("start", "stop", "restart"):
            self.assertEqual(S.handle(st, {"action": a, "server": "abc"}), {"ok": False, "msg": S.ANS_ONE_SERVER})
            self.assertEqual(S.handle(st, {"action": a, "server": None})["msg"], S.ANS_ONE_SERVER)
        self.assertEqual(S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": "x" * 10}),
                         {"ok": False, "msg": S.ANS_KEY_IN_PANEL})
        self.assertEqual(S.handle(st, {"action": "unset-secret", "name": "BEAMMP_AUTH_KEY"})["msg"], S.ANS_KEY_IN_PANEL)
        for name in ("NOPE", "BEAMMP_AUTH_KEY_AB", "../x", None, 3):
            self.assertFalse(S.handle(st, {"action": "set-secret", "name": name, "value": "v"})["ok"])
        self.assertFalse(S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": "a\nb"})["ok"])
        self.assertFalse(S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": {"x": 1}})["ok"])
        self.assertEqual(S.load_secrets(st), {})

    def test_set_and_unset_secret(self):
        st = self.state()
        self.assertEqual(S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": " vt-key "}),
                         {"ok": True, "msg": "saved"})
        self.assertEqual(S.load_secrets(st), {"VT_API_KEY": "vt-key"})
        self.assertEqual(S.handle(st, {"action": "unset-secret", "name": "VT_API_KEY"}), {"ok": True, "msg": "saved"})
        self.assertEqual(S.load_secrets(st), {})

    def test_13d_no_key_and_pinned_version(self):
        st = self.state()
        with mock.patch.object(S, "_popen", side_effect=AssertionError("started")):
            self.assertEqual(S.handle(st, {"action": "start", "server": "main"}), {"ok": False, "msg": S.ANS_NO_KEY})
            self.assertEqual(S.handle(st, {"action": "restart", "server": "main"})["msg"], S.ANS_NO_KEY)
        self.assertEqual((st.server.state, st.server.why), ("stopped", "no_key"))
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3"})
        with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded")):
            self.assertEqual(S.handle(st, {"action": "update-server"}), {"ok": False, "msg": S.ANS_PINNED})
        st = self.state({"BEAMMP_SERVER_VERSION": "nonsense"})
        with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded")):
            self.assertEqual(S.handle(st, {"action": "update-server"})["msg"], S.ANS_PINNED)

    def test_update_server_latest(self):
        st = self.state()
        with mock.patch.object(S, "download_server", return_value=(True, "updated")) as dl:
            self.assertEqual(S.handle(st, {"action": "update-server"}), {"ok": True, "msg": "updated"})
        dl.assert_called_once()
        with mock.patch.object(S, "download_server", return_value=(False, "update failed: URLError")):
            self.assertEqual(S.handle(st, {"action": "update-server"}),
                             {"ok": False, "msg": "update failed: URLError"})

    def test_key_arrives_starts_a_waiting_server(self):
        st = self.state()
        S.handle(st, {"action": "start", "server": "main"})
        self.assertEqual(st.server.why, "no_key")
        with mock.patch.object(S, "run_job") as job:
            self.assertEqual(S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY}),
                             {"ok": True, "msg": "saved"})
        job.assert_called_once()
        self.assertEqual(S.load_secrets(st)["BEAMMP_AUTH_KEY"], KEY)
        # a server stopped on purpose is not started by a new key
        st.server.why = ""
        with mock.patch.object(S, "run_job") as job:
            S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY})
        job.assert_not_called()

    def test_key_from_an_import_does_not_start_a_waiting_server(self):
        # (final pass) the importer stores the old server's key before the mods are in place, and the owner may
        # have unticked "Start it when the import is done": its key says autostart=False and nothing starts
        st = self.state()
        S.handle(st, {"action": "start", "server": "main"})
        self.assertEqual((st.server.state, st.server.why), ("stopped", "no_key"))
        with mock.patch.object(S, "run_job") as job, mock.patch.object(S, "_popen", side_effect=AssertionError("started")):
            self.assertEqual(S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY, "autostart": False}),
                             {"ok": True, "msg": "saved"})
        job.assert_not_called()
        self.assertEqual(S.load_secrets(st)["BEAMMP_AUTH_KEY"], KEY)
        self.assertEqual((st.server.state, st.server.why), ("stopped", ""))     # no longer "off: no AuthKey"
        # only False means that: anything else a request could carry keeps the normal behaviour
        for flag in (None, 0, "false", True):
            st = self.state()
            S.handle(st, {"action": "start", "server": "main"})
            with mock.patch.object(S, "run_job") as job:
                S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY, "autostart": flag})
            job.assert_called_once()
        # the Start that the importer sends afterwards (phase C) is an ordinary one
        st = self.state()
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        S.handle(st, {"action": "start", "server": "main"})
        S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY, "autostart": False})
        with mock.patch.object(S, "_popen", return_value=FakeProc()) as po, mock.patch.object(S, "run_sweep"):
            self.assertTrue(S.handle(st, {"action": "start", "server": "main"})["ok"])
        po.assert_called_once()
        self.assertEqual(st.server.state, "running")

    def test_start_builds_the_runtime_config(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        fake = FakeProc()
        with mock.patch.object(S, "_popen", return_value=fake) as po, mock.patch.object(S, "run_sweep") as sw:
            self.assertEqual(S.handle(st, {"action": "start", "server": "main"}), {"ok": True, "msg": "done"})
        sw.assert_called_once()
        args, kw = po.call_args
        self.assertEqual(args[0], [st.binary, "--config=" + st.runtime_cfg])
        self.assertEqual(kw["cwd"], self.home)
        self.assertTrue(kw["start_new_session"])
        self.assertNotIn(KEY, kw["env"].values())
        with open(st.runtime_cfg, encoding="utf-8") as f:
            self.assertIn('AuthKey = "%s"' % KEY, f.read())
        if not IS_WIN:
            self.assertEqual(stat.S_IMODE(os.stat(st.runtime_cfg).st_mode), 0o600)
        self.assertNotIn(KEY, self.read("ServerConfig.toml"))
        self.assertEqual(st.server.state, "running")
        # a second start does not start a second server
        with mock.patch.object(S, "_popen", side_effect=AssertionError("second")):
            self.assertTrue(S.handle(st, {"action": "start", "server": "main"})["ok"])

    def test_a_failed_start_does_not_stay_starting(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        with mock.patch.object(S, "run_sweep", side_effect=RuntimeError):
            self.assertFalse(S.start_server(st)["ok"])
        self.assertEqual(st.server.state, "failed")
        # no binary and no download: stopped with the reason
        os.remove(st.binary)
        with mock.patch.object(S, "download_server", return_value=(False, "x")):
            self.assertEqual(S.start_server(st)["msg"], S.MSG_DOWNLOAD_FAILED)
        self.assertEqual((st.server.state, st.server.why), ("stopped", "no_binary"))

    def test_restart_dashboard_is_deferred(self):
        st = self.state()
        self.assertEqual(S.handle(st, {"action": "restart-dashboard"}), {"ok": True, "msg": "restarting"})
        self.assertIsNotNone(st.dash_restart_at)

    @unittest.skipIf(IS_WIN, "file owner checks are POSIX")
    def test_serve_control_files(self):
        st = self.state()
        rid = "a" * 32

        def req(name, body):
            with open(os.path.join(st.ctl_in, name), "w") as f:
                f.write(body)

        req(rid + ".req", json.dumps({"id": rid, "action": "set-secret", "name": "VT_API_KEY", "value": "v"}))
        req("b" * 32 + ".req", json.dumps({"id": "c" * 32, "action": "set-secret", "name": "VT_API_KEY", "value": "x"}))
        req("not-hex.req", json.dumps({"id": "not-hex", "action": "unset-secret", "name": "VT_API_KEY"}))
        req("d" * 32 + ".req", "x" * (S.MAX_REQ + 10))
        os.symlink(st.secrets_file, os.path.join(st.ctl_in, "e" * 32 + ".req"))
        S.serve_control(st)
        self.assertEqual(os.listdir(st.ctl_in), [])
        with open(os.path.join(st.ctl_out, rid + ".json")) as f:
            self.assertEqual(json.load(f), {"ok": True, "msg": "saved"})
        with open(os.path.join(st.ctl_out, "b" * 32 + ".json")) as f:
            self.assertEqual(json.load(f)["ok"], False)          # id mismatch
        self.assertEqual(sorted(os.listdir(st.ctl_out)), sorted([rid + ".json", "b" * 32 + ".json"]))
        self.assertEqual(S.load_secrets(st), {"VT_API_KEY": "v"})
        # old answers are tidied up
        old = os.path.join(st.ctl_out, rid + ".json")
        os.utime(old, (time.time() - 700, time.time() - 700))
        S.serve_control(st)
        self.assertFalse(os.path.exists(old))


# ---------------------------------------------------------------- mods watch
class Watch(Base):
    def test_12_fingerprint(self):
        st = self.state()
        self.write("ServerConfig.toml", CONFIG)
        a = S.fingerprint(self.home)
        self.assertEqual(a, S.fingerprint(self.home))
        self.write("Resources/Client/notes.txt", "x")
        self.write("Resources/Server/other.lua", "x")
        self.write("Server.log", "x")
        self.assertEqual(a, S.fingerprint(self.home))
        self.write("Resources/Client/car.zip", "zip")
        b = S.fingerprint(self.home)
        self.assertNotEqual(a, b)
        self.write("ServerConfig.toml", CONFIG.replace("Test", "Test2"))
        self.assertNotEqual(b, S.fingerprint(self.home))

    def test_watch_waits_until_it_settles(self):
        st = self.state()
        self.write("ServerConfig.toml", CONFIG)
        now = [1000.0]
        st.mono = lambda: now[0]
        self.assertFalse(S.watch_changes(st))         # first look: just records
        self.write("Resources/Client/car.zip", "zip")
        with mock.patch.object(S, "run_job") as job:
            self.assertFalse(S.watch_changes(st))     # change seen
            now[0] += 10
            self.assertFalse(S.watch_changes(st))     # not settled yet
            self.write("Resources/Client/car2.zip", "zip")
            now[0] += 10
            self.assertFalse(S.watch_changes(st))     # changed again: wait again
            now[0] += 16
            self.assertTrue(S.watch_changes(st))
            job.assert_called_once()
            now[0] += 30
            self.assertFalse(S.watch_changes(st))     # nothing new
            job.assert_called_once()


# ---------------------------------------------------------------- status and stopping
class StatusAndStop(Base):
    def test_13e_status_heartbeat(self):
        st = self.state()
        now = [1764600000.0]
        st.clock = lambda: now[0]
        path = os.path.join(self.run, "status.json")
        self.assertTrue(S.write_status(st))
        with open(path) as f:
            doc = json.load(f)
        self.assertEqual(doc["v"], 1)
        self.assertEqual(doc["t"], 1764600000)
        self.assertEqual(set(doc["servers"]["main"]), {"state", "pid", "started", "restarts", "why"})
        now[0] += 3
        self.assertFalse(S.write_status(st))          # nothing changed, not due yet
        now[0] += S.STATUS_EVERY
        self.assertTrue(S.write_status(st))           # heartbeat
        with open(path) as f:
            self.assertEqual(json.load(f)["t"], 1764600013)
        st.server.why = "no_key"
        now[0] += 1
        self.assertTrue(S.write_status(st))           # change: written at once
        with open(path) as f:
            self.assertEqual(json.load(f)["servers"]["main"]["why"], "no_key")
        self.assertLessEqual(os.path.getsize(path), S.MAX_STATUS)

    def test_status_shows_a_running_server(self):
        st = self.state()
        st.server.proc, st.server.state, st.server.started = FakeProc(pid=77), "running", 123
        m = S.status_doc(st)["main"]
        self.assertEqual((m["state"], m["pid"], m["started"]), ("running", 77, 123))

    def fake_clock(self, st):
        now = [0.0]
        st.mono = lambda: now[0]
        st.sleep = lambda s: now.__setitem__(0, now[0] + s)
        return now

    def test_13f_shutdown_kills_after_grace(self):
        st = self.state()
        now = self.fake_clock(st)
        srv, dash = FakeProc(1), FakeProc(2)
        st.server.proc, st.server.state = srv, "running"
        st.dash.proc, st.dash.state = dash, "running"
        sent = []

        def sig(p, s, group=False):
            sent.append((p.pid, s, group))
            p.send_signal(s)

        with mock.patch.object(S, "_signal", side_effect=sig), mock.patch.object(S, "say") as say:
            self.assertEqual(S.shutdown(st), 0)
        self.assertEqual(sent[:2], [(1, signal.SIGINT, True), (2, signal.SIGTERM, False)])   # same moment
        self.assertIn((1, S.SIGKILL, True), sent)
        self.assertIn((2, S.SIGKILL, False), sent)
        self.assertGreaterEqual(now[0], S.STOP_GRACE)
        self.assertLess(now[0], 9)
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_STOPPING, S.MSG_STOPPED])
        with open(os.path.join(self.run, "status.json")) as f:
            self.assertEqual(json.load(f)["servers"]["main"]["state"], "stopped")
        # nothing starts after that
        st.env["BEAMMP_AUTH_KEY"] = KEY
        with mock.patch.object(S, "_popen", side_effect=AssertionError):
            self.assertFalse(S.start_server(st)["ok"])
            self.assertFalse(S.start_dashboard(st))

    def test_shutdown_is_quick_when_children_obey(self):
        st = self.state()
        now = self.fake_clock(st)
        st.server.proc = FakeProc(1, obeys=(signal.SIGINT,))
        st.dash.proc = FakeProc(2, obeys=(signal.SIGTERM,))
        with mock.patch.object(S, "_signal", side_effect=lambda p, s, group=False: p.send_signal(s)), \
                mock.patch.object(S, "say"):
            S.shutdown(st)
        self.assertLess(now[0], 1)
        self.assertNotIn(S.SIGKILL, st.server.proc.got + st.dash.proc.got)

    def test_crash_limit(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        now = self.fake_clock(st)
        with mock.patch.object(S, "say") as say:
            for i in range(S.CRASH_LIMIT[0]):
                p = FakeProc()
                p.rc = 1
                st.server.proc, st.server.state = p, "running"
                S.reap(st)
                now[0] += 10
            self.assertEqual((st.server.state, st.server.why), ("failed", "crashed"))
            self.assertIn(S.MSG_CRASHING, [c[0][0] for c in say.call_args_list])
        self.assertEqual(st.server.restarts, S.CRASH_LIMIT[0] - 1)
        # a clean exit (code 0) is not a crash
        st2 = self.state()
        p = FakeProc()
        p.rc = 0
        st2.server.proc, st2.server.state = p, "running"
        S.reap(st2)
        self.assertEqual(st2.server.state, "stopped")
        # crashes spread over more than 10 minutes never add up
        st3 = self.state()
        now3 = self.fake_clock(st3)
        for i in range(10):
            p = FakeProc()
            p.rc = -11
            st3.server.proc, st3.server.state = p, "running"
            S.reap(st3)
            self.assertEqual(st3.server.state, "restarting")
            now3[0] += 200

    def test_restart_after_delay(self):
        st = self.state()
        now = self.fake_clock(st)
        p = FakeProc()
        p.rc = 1
        st.server.proc, st.server.state = p, "running"
        S.reap(st)
        with mock.patch.object(S, "run_job") as job:
            S.restart_crashed(st)
            job.assert_not_called()
            now[0] += S.RESTART_DELAY
            S.restart_crashed(st)
            job.assert_called_once()

    def test_dashboard_restarts_after_a_crash(self):
        st = self.state()
        now = self.fake_clock(st)
        p = FakeProc()
        p.rc = 0                    # even a clean exit of the dashboard is restarted
        st.dash.proc, st.dash.state = p, "running"
        S.reap(st)
        self.assertEqual(st.dash.state, "restarting")
        now[0] += S.RESTART_DELAY
        with mock.patch.object(S, "_popen", return_value=FakeProc()) as po:
            S.restart_crashed(st)
        po.assert_called_once()
        self.assertEqual(po.call_args[0][0][-1], os.path.join(self.dash, "dashboard.py"))

    def test_no_dashboard_on_the_game_port(self):
        st = self.state({"DASHBOARD_PORT": "30814"})
        with mock.patch.object(S, "_popen", side_effect=AssertionError):
            self.assertFalse(S.start_dashboard(st))


class Console(Base):
    def test_stdin_forwarding(self):
        st = self.state()
        p = FakeProc()
        st.server.proc = p
        long_line = b"y" * 5000 + b"\n"
        stream = io.BytesIO(b"status\n" + long_line + b"kick bob\n" + b"partial-no-newline")
        S.forward_stdin(st, stream)                   # returns on EOF
        self.assertEqual(p.stdin.getvalue(), b"status\nkick bob\n")
        # server not running
        st.server.proc = None
        with mock.patch.object(S, "say") as say:
            S.forward_stdin(st, io.BytesIO(b"status\n"))
        say.assert_called_once_with(S.MSG_NOT_RUNNING)
        # a server that just went away
        p = FakeProc()
        p.stdin = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))
        st.server.proc = p
        S.forward_stdin(st, io.BytesIO(b"status\n"))
        S.forward_stdin(st, io.BytesIO(b""))          # EOF at once: no spin


@unittest.skipIf(IS_WIN, "real processes, signals and process groups are POSIX")
class RealProcesses(Base):
    """Drives the supervisor with a fake BeamMP server (a shell script) and a fake modscan."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.dash, "modscan.py"), "w") as f:
            f.write("import sys\nsys.exit(0)\n")
        self.sh = shutil.which("sh")
        if not self.sh or not shutil.which("python3"):
            self.skipTest("needs sh and python3")

    def fake_server(self, st, body):
        with open(st.binary, "w") as f:
            f.write("#!%s\n%s\n" % (self.sh, body))
        os.chmod(st.binary, 0o755)

    def test_start_stop_and_environment(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY, "EASY_OWNER_PASSWORD": "owner-password-123"})
        self.write("ServerConfig.toml", CONFIG)
        out = os.path.join(self.tmp, "env.txt")
        self.fake_server(st, 'env > "%s"\ntrap "exit 0" INT\nwhile :; do sleep 0.1; done' % out)
        res = S.start_server(st)
        self.assertEqual(res, {"ok": True, "msg": "done"})
        for _ in range(50):
            if os.path.exists(out) and os.path.getsize(out):
                break
            time.sleep(0.1)
        with open(out) as f:
            env = f.read()
        self.assertNotIn(KEY, env)
        self.assertNotIn("owner-password-123", env)
        self.assertNotIn("EASY_OWNER_PASSWORD", env)
        t = time.monotonic()
        S.stop_server(st)
        self.assertLess(time.monotonic() - t, S.STOP_GRACE)
        self.assertEqual(st.server.state, "stopped")
        S.reap(st)
        self.assertEqual(st.server.state, "stopped")        # a stop is not a crash

    def test_stubborn_server_is_killed(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        self.write("ServerConfig.toml", CONFIG)
        self.fake_server(st, 'trap "" INT\nwhile :; do sleep 0.1; done')
        S.start_server(st)
        time.sleep(0.3)
        with mock.patch.object(S, "STOP_GRACE", 1):
            S.stop_server(st)
        self.assertIsNotNone(st.server.proc.poll())

    def test_control_round_trip_with_the_dashboard_protocol(self):
        """Writes a request the way dashboard.control() does and waits for the answer."""
        st = self.state()
        rid = "f" * 32
        path = os.path.join(st.ctl_in, rid)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"id": rid, "action": "start", "server": "main"}, f)
        os.replace(path + ".tmp", path + ".req")
        S.serve_control(st)                         # start is slow: answered from a worker thread
        ans = os.path.join(st.ctl_out, rid + ".json")
        for _ in range(50):
            if os.path.exists(ans):
                break
            time.sleep(0.1)
        with open(ans) as f:
            self.assertEqual(json.load(f), {"ok": False, "msg": S.ANS_NO_KEY})


class ReviewFixes(Base):
    """Regression tests for what the WP1 review found."""

    def ctl_request(self, st, rid, body):
        with open(os.path.join(st.ctl_in, rid + ".req"), "w") as f:
            f.write(body)

    def answer(self, st, rid):
        with open(os.path.join(st.ctl_out, rid + ".json")) as f:
            return json.load(f)

    def test_deeply_nested_request_is_a_bad_request(self):
        # json.loads raises RecursionError (not ValueError) here; it used to end the supervisor's main loop
        st = self.state()
        rid = "1" * 32
        self.ctl_request(st, rid, "[" * 60000)
        self.assertEqual(S.serve_control(st), 1)
        self.assertEqual(self.answer(st, rid), {"ok": False, "msg": "bad request"})
        # an id that is not the file's name: refused, nothing done (this also runs on Windows)
        rid2 = "4" * 32
        self.ctl_request(st, rid2, json.dumps({"id": "5" * 32, "action": "set-secret", "name": "VT_API_KEY",
                                               "value": "v"}))
        S.serve_control(st)
        self.assertEqual(self.answer(st, rid2), {"ok": False, "msg": "bad request"})
        self.assertEqual(S.load_secrets(st), {})

    def test_console_line_over_1024_characters_is_dropped(self):
        st = self.state()
        p = FakeProc()
        st.server.proc = p
        S.forward_stdin(st, io.BytesIO(b"x" * 1024 + b"\n" + b"y" * 2000 + b"\n" + b"status\n"))
        self.assertEqual(p.stdin.getvalue(), b"x" * 1024 + b"\n" + b"status\n")

    def test_too_many_slow_requests_are_answered_busy(self):
        st = self.state()
        rid = "2" * 32
        self.ctl_request(st, rid, json.dumps({"id": rid, "action": "start", "server": "main"}))
        st.busy = S.MAX_JOBS
        with mock.patch.object(S, "run_job") as job:
            S.serve_control(st)
        job.assert_not_called()
        self.assertEqual(self.answer(st, rid), {"ok": False, "msg": "busy"})

    def test_nul_or_surrogate_never_reaches_an_environment(self):
        # a NUL in a stored key made every later Popen raise ValueError: the dashboard never came back
        st = self.state()
        for bad in ("a\0b", "a\ud800b"):
            self.assertTrue(S.check_secret("VT_API_KEY", bad), repr(bad))
            self.assertFalse(S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": bad})["ok"])
        self.assertEqual(S.load_secrets(st), {})
        with open(st.secrets_file, "w") as f:
            f.write("VT_API_KEY=" + base64.b64encode(b"a\0b").decode() + "\n")
        self.assertEqual(S.load_secrets(st), {})
        # and a Popen that refuses its environment is a failed start, not an exception
        with mock.patch.object(S, "_popen", side_effect=ValueError("embedded null byte")):
            self.assertFalse(S.start_dashboard(st))
        self.assertEqual(st.dash.state, "failed")

    def test_failed_save_keeps_memory_and_file_the_same(self):
        st = self.state()
        st.secrets = {"VT_API_KEY": "old"}
        with mock.patch.object(S, "save_secrets", side_effect=OSError):
            r = S.handle(st, {"action": "set-secret", "name": "VT_API_KEY", "value": "new"})
        self.assertFalse(r["ok"])
        self.assertEqual(st.secrets, {"VT_API_KEY": "old"})

    def test_stop_cancels_a_running_mod_check(self):
        # slow jobs run one at a time: without this, a stop waited behind a start's mod check (up to 1 h)
        st = self.state()
        sweep = FakeProc(pid=55)
        st.sweep_proc = sweep
        st.server.state = "starting"
        rid = "3" * 32
        self.ctl_request(st, rid, json.dumps({"id": rid, "action": "stop", "server": "main"}))
        with mock.patch.object(S, "run_job") as job, \
                mock.patch.object(S, "_signal", side_effect=lambda p, s, group=False: p.send_signal(s)):
            S.serve_control(st)
        job.assert_called_once()                       # the stop itself is still queued
        self.assertEqual(sweep.got, [S.SIGKILL])
        self.assertTrue(st.server.stop_requested)      # the start ends before it launches the server
        self.assertTrue(st.sweep_cancelled)
        # nothing to cancel: no signal, nothing changes
        st2 = self.state()
        self.assertFalse(S.cancel_sweep(st2))
        self.assertFalse(st2.server.stop_requested)

    def test_cancelled_start_does_not_launch_the_server(self):
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")

        def sweep(st_):
            st_.server.stop_requested = True           # what cancel_sweep does meanwhile
            return False
        with mock.patch.object(S, "run_sweep", side_effect=sweep), \
                mock.patch.object(S, "_popen", side_effect=AssertionError("started")):
            self.assertFalse(S.start_server(st)["ok"])
        self.assertEqual(st.server.state, "stopped")

    def test_cancelled_mod_check_does_not_restart_after_a_change(self):
        st = self.state()
        self.write("ServerConfig.toml", CONFIG)
        now = [0.0]
        st.mono = lambda: now[0]
        S.watch_changes(st)
        self.write("Resources/Client/car.zip", "zip")
        jobs = []
        with mock.patch.object(S, "run_job", side_effect=lambda st_, fn, *a, **k: jobs.append(fn)):
            S.watch_changes(st)
            now[0] += S.SETTLE + 1
            self.assertTrue(S.watch_changes(st))
        st.server.proc = FakeProc()
        with mock.patch.object(S, "run_sweep", return_value=False), \
                mock.patch.object(S, "stop_server", side_effect=AssertionError("restarted")):
            self.assertIsNone(jobs[0]())

    def test_big_config_is_never_written_back_cut(self):
        st = self.state({"SERVER_PORT": "40000"})
        text = CONFIG.replace('AuthKey = ""', 'AuthKey = "%s"' % KEY) + "# " + "x" * S.MAX_CFG + "\n"
        self.write("ServerConfig.toml", text)
        with mock.patch.object(S, "say"):
            self.assertFalse(S.migrate_key_file(st))
            self.assertFalse(S.sync_port_file(st))
        self.assertEqual(self.read("ServerConfig.toml"), text)

    def test_authkey_with_other_quoting_is_blanked(self):
        for line in ('AuthKey = """%s"""' % KEY, "AuthKey = '''%s'''" % KEY, "AuthKey = %s" % KEY,
                     'AuthKey = "%s"x' % KEY, 'AuthKey="%s"' % KEY):
            new, key = S.migrate_plain_key(CONFIG.replace('AuthKey = ""', line), "")
            self.assertNotIn(KEY, new, line)
            self.assertIn(S.KEY_LINE, new, line)
            if line != 'AuthKey="%s"' % KEY:
                self.assertIsNone(key, line)            # only a plain quoted value is kept
        self.assertEqual(S.migrate_plain_key(CONFIG.replace('AuthKey = ""', 'AuthKey="%s"' % KEY), "")[1], KEY)
        # an empty value, with or without a comment, is left alone
        for line in ('AuthKey = ""', "AuthKey = ''", 'AuthKey = "" # mine', S.KEY_LINE):
            text = CONFIG.replace('AuthKey = ""', line)
            self.assertEqual(S.migrate_plain_key(text, ""), (text, None), line)

    def test_crash_restart_does_not_hide_a_running_server(self):
        st = self.state()
        t = [0.0]
        st.mono = lambda: t[0]
        st.server.state, st.server.restart_at = "restarting", 0
        with mock.patch.object(S, "run_job") as job:
            S.restart_crashed(st)
        job.assert_called_once()
        self.assertEqual((st.server.state, st.server.restart_at), ("stopped", None))


# ============================================================================ dashboard.py in container mode (WP2)
# No HTTP here (that is tests/test_container_http.py, Linux only): these run on Windows CI too.
sys.path.insert(0, HERE)
import harness  # noqa: E402  (sets BEAMMP_DIR before dashboard.py is imported)
D = harness.D


class DashContainer(unittest.TestCase):
    def setUp(self):
        self._was = D.CONTAINER
        D.CONTAINER = "docker"

    def tearDown(self):
        D.CONTAINER = self._was

    # 13.1.6
    def test_06_every_container_off_route_has_a_handler(self):
        for p in sorted(D.CONTAINER_OFF | D.CONTAINER_SETUP_API):
            names = [D.api_handler_name(m, p) for m in ("GET", "POST")]
            self.assertTrue(any(n and hasattr(D.Handler, n) for n in names), p)
        # the settings refused in post_settings are real settings
        for k in D.CONTAINER_OFF_SETTINGS:
            self.assertIn(k, D.DEFAULT_SETTINGS, k)

    # 13.1.14
    def test_14_nobody_is_home_or_at_the_server(self):
        for ip in ("192.168.1.5", "10.0.0.2", "172.17.0.1", "127.0.0.1", "::1", "fe80::1", "::ffff:192.168.1.5"):
            self.assertFalse(D.ip_is_lan(ip), ip)
            self.assertTrue(D.ip_is_remote(ip), ip)
        self.assertFalse(D.at_server("127.0.0.1"))
        self.assertFalse(D.at_server("::1"))
        D.CONTAINER = ""
        self.assertTrue(D.ip_is_lan("192.168.1.5"))
        self.assertTrue(D.at_server("127.0.0.1"))

    # 13.1.15
    def test_15_no_self_update(self):
        self.assertEqual(D.selfupdate_support(), "container")
        self.assertEqual(D.selfupdate_support("9.9.9"), "container")
        self.assertTrue(D.in_container())
        self.assertEqual(D.host_info(), {})         # host.json is never trusted in a container
        self.assertFalse(D.on_mac())
        # ...not even when the game server (same user in a container) writes one
        harness.start()
        had = os.path.exists(D.HOST_FILE)
        if not had:
            self.addCleanup(lambda: os.path.exists(D.HOST_FILE) and os.remove(D.HOST_FILE))
            with open(D.HOST_FILE, "w", encoding="utf-8") as f:
                json.dump({"platform": "mac", "lan_ip": "192.168.1.9"}, f)
            D._HOST["t"] = 0
            self.addCleanup(D._HOST.update, {"t": 0.0, "v": {}})
            self.assertEqual(D.host_info(), {})
            self.assertFalse(D.on_mac())
            self.assertEqual(D.selfupdate_support(), "container")
            D.CONTAINER = ""
            self.assertTrue(D.on_mac())             # (a normal install does read it)
            self.assertEqual(D.selfupdate_support(), "mac")

    # 13.1.16
    def test_16_status_from_the_supervisor(self):
        run = tempfile.mkdtemp(prefix="es-run-")
        self.addCleanup(shutil.rmtree, run, True)
        path = os.path.join(run, "status.json")
        mgr = D.ServerManager(D.INSTANCES.get("main") or D.Instance("main"))

        def status():
            return D.ServerManager.real_status(mgr)

        def put(doc):
            with open(path, "w", encoding="utf-8") as f:
                f.write(doc if isinstance(doc, str) else json.dumps(doc))
        t = int(time.time())
        with mock.patch.dict(os.environ, {"EASY_RUN": run}), mock.patch.object(D, "IS_WIN", False):
            self.assertEqual(status()["state"], "unknown")            # no file yet
            put({"v": 1, "t": t, "servers": {"main": {"state": "running", "pid": 123, "started": t - 100,
                                                      "restarts": 2, "why": ""}}})
            s = status()
            self.assertEqual((s["state"], s["pid"], s["restarts"]), ("running", 123, 2))
            self.assertTrue(99 <= s["uptime"] <= 105, s)
            put({"v": 1, "t": t, "servers": {"main": {"state": "stopped", "pid": 5, "started": 0, "restarts": 0,
                                                      "why": "no_key"}}})
            s = status()
            self.assertEqual((s["state"], s["pid"], s["uptime"]), ("stopped", 0, 0))
            put({"v": 1, "t": t - 31, "servers": {"main": {"state": "running", "pid": 1, "started": t}}})
            self.assertEqual(status()["state"], "unknown")            # supervisor gone
            put('{"v": 1, "t": %d, "servers": {"main": {"state": "running"}}, "pad": "%s"}' % (t, "x" * 5000))
            self.assertEqual(status()["state"], "unknown")            # oversized
            put("not json")
            self.assertEqual(status()["state"], "unknown")
            put({"v": 1, "t": t, "servers": {"main": {"state": "rm -rf", "pid": True, "started": "x"}}})
            self.assertEqual(status(), {"state": "unknown", "pid": 0, "uptime": 0, "restarts": 0})
            put({"v": 1, "t": t, "servers": {"other": {"state": "running"}}})
            self.assertEqual(status()["state"], "unknown")            # only this server's own entry counts
            put({"v": 1, "t": t, "servers": []})
            self.assertEqual(status()["state"], "unknown")

    # 13.1.17
    def test_17_normal_install_is_unchanged(self):
        harness.start()
        D.CONTAINER = ""
        self.assertTrue(D.ip_is_lan("192.168.1.5"))
        self.assertFalse(D.ip_is_lan("8.8.8.8"))
        self.assertTrue(D.at_server("127.0.0.1"))
        self.assertNotEqual(D.selfupdate_support(), "container")
        self.assertFalse(D.in_container())
        self.assertEqual(D.authkey_note(True), "AuthKey saved encrypted. The server was restarted.")
        self.assertEqual(D.authkey_note(False), "AuthKey saved encrypted. The server was restarted.")
        # the EASY_CTL_* override works only in container mode (read once, at import)
        code = ("import sys; sys.path.insert(0, %r); import dashboard as D; "
                "print(D.CONTAINER + '|' + D.CTL_IN + '|' + D.CTL_OUT)" % os.path.join(ROOT, "dashboard"))
        tmp = tempfile.mkdtemp(prefix="es-ctl-")
        self.addCleanup(shutil.rmtree, tmp, True)

        def run(**env):
            e = {k: v for k, v in os.environ.items() if not k.startswith(("EASY_", "MODSCAN_"))}
            e.update(BEAMMP_DIR=tmp, EASY_CTL_IN="/tmp/x-in", EASY_CTL_OUT="/tmp/x-out", **env)
            if IS_WIN:
                e["LOCALAPPDATA"] = e["APPDATA"] = e["USERPROFILE"] = tmp
            # Windows: without -I, so this second Python loads the test guard too (tests/testguard.py refuses project
            # code in a program that does not load it)
            r = subprocess.run([sys.executable] + ([] if IS_WIN else ["-I"]) + ["-c", code], env=e, cwd=tmp,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            return r.stdout.strip().splitlines()[-1]
        default = "|/run/beammp-easyserver-ctl|/run/beammp-easyserver-ctl-out"
        self.assertEqual(run(), default)
        self.assertEqual(run(EASY_CONTAINER="something"), default)
        if not IS_WIN:
            self.assertEqual(run(EASY_CONTAINER="docker"), "docker|/tmp/x-in|/tmp/x-out")
            self.assertEqual(run(EASY_CONTAINER="pterodactyl"), "pterodactyl|/tmp/x-in|/tmp/x-out")
        else:   # Windows never runs in container mode
            self.assertEqual(run(EASY_CONTAINER="docker"), default)

    # 13.1.18
    def test_18_proc_parser(self):
        tail = " S 1 2 3 4 5 6 7 8 9 10 %d %d 0 0 20 0 1 0 100 1000 50" % (300, 200)
        ticks = 1000000000 // (os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100)
        for name in ("BeamMP-Server", "Beam MP) (x", "a) b) c", ")"):
            cpu, mem = D._proc_cpu_mem("123 (%s)%s" % (name, tail), "Name:\tx\nVmRSS:\t  2048 kB\n")
            self.assertEqual(cpu, 500 * ticks, name)
            self.assertEqual(mem, 2048 * 1024, name)
        self.assertEqual(D._proc_cpu_mem("garbage", ""), (None, None))
        self.assertEqual(D._proc_cpu_mem("1 (x) S 1 2", "VmRSS: nope"), (None, None))

    # 13.1.19
    def test_19_remembered_devices_skip_only_the_global_pause(self):
        harness.start()
        app = D.APP
        ip = "1.2.3.77"                   # (203.0.113.0/24 counts as private in Python)
        saved = (list(app.global_fails), dict(app.locked))

        def restore():
            app.global_fails, app.locked = saved
        self.addCleanup(restore)
        with mock.patch.object(app.alerts, "raise_"):
            app.global_fails = [D.now()] * 30
            self.assertTrue(app.is_locked(ip))            # password logins still pause (api_login)
            self.assertFalse(app.device_locked(ip))       # a remembered device still gets in
            app.locked[D.fail_key(ip)] = D.now() + 900
            self.assertTrue(app.device_locked(ip))        # ...but not past its own address's lock
            del app.locked[D.fail_key(ip)]
            D.CONTAINER = ""
            self.assertTrue(app.is_locked(ip))
            self.assertTrue(app.device_locked(ip))        # normal install: the device path uses is_locked()

    # 13.1.20
    def test_20_authkey_notes(self):
        self.assertEqual(D.authkey_note(True), "AuthKey saved. The server was restarted.")
        self.assertEqual(D.authkey_note(False), "AuthKey saved. The server is starting.")
        self.assertEqual(D.authkey_note(False, False), "AuthKey removed.")

    def test_game_port_from_the_panel(self):
        for val, want in (("40123", 40123), ("x", 30814), ("0", 30814), ("70000", 30814), (None, 30814)):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SERVER_PORT", None)
                if val is not None:
                    os.environ["SERVER_PORT"] = val
                self.assertEqual(D.container_game_port(), want, val)

    def test_one_server_only(self):
        harness.start()
        data = D.read_json(D.SERVERS_FILE, None)
        extra = os.path.join(D.SERVERS_DIR, "dockx")
        existed = os.path.isdir(extra)

        def restore():
            if data is None:
                try:
                    os.remove(D.SERVERS_FILE)
                except OSError:
                    pass
            else:
                D.write_json(D.SERVERS_FILE, data)
            if not existed:
                shutil.rmtree(extra, True)
            D.CONTAINER = ""
            D.load_servers()
        self.addCleanup(restore)
        os.makedirs(extra, exist_ok=True)
        D.write_json(D.SERVERS_FILE, {"servers": [{"id": "main"}, {"id": "dockx"}]})
        D.load_servers()
        self.assertEqual(sorted(D.INSTANCES), ["main"])
        D.CONTAINER = ""
        D.load_servers()
        self.assertIn("dockx", D.INSTANCES)

    def test_home_features_do_nothing(self):
        harness.start()
        app = D.APP
        keys = ("relay_enabled", "relay_host", "guard_on", "upnp_on", "sleep_on")
        old = {k: app.settings.get(k) for k in keys}
        applied = app.guard_applied
        self.addCleanup(app.settings.update, old)
        self.addCleanup(setattr, app, "guard_applied", applied)
        app.settings.update({"relay_enabled": True, "relay_host": "relay.example.com", "guard_on": True,
                             "upnp_on": True, "sleep_on": True})
        self.assertFalse(D.relay_on())
        calls = []

        def ctl(action, **kw):
            calls.append(action)
            return {"ok": True}
        with mock.patch.object(D, "control", side_effect=ctl), mock.patch.object(D, "IS_WIN", False):
            app.guard_applied = None
            app.guard_apply()
            app.flood_tick()
            app.upnp_tick()
            self.assertFalse(D.power_status(force=True).get("can_sleep"))
            self.assertEqual(D.set_wake_timer(D.now() + 3600), "Not available in the Docker version.")
            with mock.patch.object(app, "go_sleep") as sleep:
                app.idle_since = 0
                app.sleep_tick()
                sleep.assert_not_called()
            self.assertEqual(app.sleep_busy_why, "auto-sleep is off")
        self.assertEqual(calls, [])                  # nothing reaches the supervisor for these
        D.CONTAINER = ""
        self.assertTrue(D.relay_on())
        D._POWER["t"] = 0                            # don't leave the container answer cached

    def test_cgroup_memory_limit(self):
        real_open = open

        def fake_open(path, *a, **kw):
            if path == "/proc/meminfo":
                return io.StringIO("MemTotal:       16384000 kB\n")
            if path == "/sys/fs/cgroup/memory.max":
                return io.StringIO(fake_open.limit)
            return real_open(path, *a, **kw)
        with mock.patch.object(D, "IS_WIN", False), mock.patch("builtins.open", fake_open):
            fake_open.limit = "2147483648\n"
            self.assertEqual(D.system_info()["ram_mb"], 2048)
            fake_open.limit = "max\n"
            self.assertEqual(D.system_info()["ram_mb"], 16000)
            D.CONTAINER = ""
            fake_open.limit = "2147483648\n"
            self.assertEqual(D.system_info()["ram_mb"], 16000)


class GateLogic(unittest.TestCase):
    """gate() without a socket (runs on Windows too). Pins the normal install's rules (D13: only a container-only
    branch was added) and the container's own ones."""
    class FakeHandler(D.Handler):
        def __init__(self, ip, https, host):        # no socket: only what gate() reads
            self._ip, self._https, self.headers, self.sent = ip, https, {"Host": host}, []
        ip = property(lambda self: self._ip)
        https = property(lambda self: self._https)

        def send(self, code, obj=None, ctype="application/json", extra=None):
            self.sent.append((code, obj if isinstance(obj, str) else (obj or {}).get("error")))

        def route(self):
            return "/api/overview", {}

    def setUp(self):
        harness.start()
        app = D.APP
        self._was = D.CONTAINER
        self._cache = dict(app.secrets.cache)
        self._remote = app.settings.get("remote_enabled")
        self.addCleanup(self.restore)
        p = mock.patch.object(app.alerts, "seen")
        p.start()
        self.addCleanup(p.stop)

    def restore(self):
        D.CONTAINER = self._was
        with D.LOCK:
            D.APP.secrets.cache.clear()
            D.APP.secrets.cache.update(self._cache)
        D.APP.settings.update({"remote_enabled": self._remote})

    def gate(self, ip, https, remote=False, totp=False, host="192.168.1.20:30815", password=True):
        D.APP.settings.update({"remote_enabled": remote})
        with D.LOCK:
            for name, on in (("TOTP_SECRET", totp), ("MODS_PASSWORD", password)):
                if on:
                    D.APP.secrets.cache[name] = "x" * 16
                else:
                    D.APP.secrets.cache.pop(name, None)
        h = self.FakeHandler(ip, https, host)
        return h.gate(), h.sent

    def test_normal_install_rules_are_unchanged(self):
        D.CONTAINER = ""
        off = [(403, "Access from the internet to this dashboard is turned off.")]
        self.assertEqual(self.gate("8.8.8.8", True), (False, off))
        self.assertEqual(self.gate("8.8.8.8", True, remote=True), (False, off))                 # no two-step login
        self.assertEqual(self.gate("8.8.8.8", False, remote=True, totp=True), (False, off))     # no HTTPS
        self.assertEqual(self.gate("8.8.8.8", True, remote=True, totp=True, host="me.example.com"), (True, []))
        self.assertEqual(self.gate("192.168.1.5", False), (True, []))                           # home network
        self.assertEqual(self.gate("192.168.1.5", False, host="evil.example.com")[1][0][0], 421)   # DNS rebinding
        self.assertEqual(self.gate("192.168.1.5", False, password=False)[1][0][0], 403)          # first password
        self.assertEqual(self.gate("127.0.0.1", False, password=False), (True, []))              # ...at the server

    def test_container_rules(self):
        D.CONTAINER = "docker"
        https_only = [(403, "This dashboard only works over HTTPS. Open it with https://")]
        self.assertEqual(self.gate("192.168.1.5", False), (False, https_only))
        self.assertEqual(self.gate("127.0.0.1", False, remote=True, totp=True), (False, https_only))
        # HTTPS from anywhere passes the gate (login and the two-step rule come after it, in dispatch)
        self.assertEqual(self.gate("8.8.8.8", True, remote=True, host="play.example.com"), (True, []))
        # no password yet: nothing but /api/session, not even from 127.0.0.1
        self.assertEqual(self.gate("127.0.0.1", True, remote=True, password=False)[1][0][0], 403)


class Ui(unittest.TestCase):
    """WP4 (spec 6.4, 12.1): the Docker version's screens in dashboard/ui/src, read as text (no browser here)."""
    SRC = os.path.join(ROOT, "dashboard", "ui", "src")
    STRINGS = [
        "Set a password in your hosting panel",
        "Put a password of at least 12 characters in EASY_OWNER_PASSWORD (Pterodactyl: the \"Dashboard password\" "
        "field on the Startup tab), then restart the server.",
        "Set up two-step login",
        "In the Docker version two-step login is required before you can use the dashboard.",
        "In the Docker version the dashboard always uses HTTPS and always needs two-step login.",
        "Ports are handled by your hosting panel or Docker.",
        "Players join on port {}.",
        "Set by your hosting panel.",
        "Your AuthKey is set in the hosting panel.",
        "Update the image to get it.",
        "How to update the Docker version",
        "In the Docker version the game server and the dashboard run as the same user. Only install server plugins you trust.",
        "Not available in the Docker version. Update the image instead.",
    ]

    def src(self, name):
        with open(os.path.join(self.SRC, name), encoding="utf-8") as f:
            return f.read()

    def test_strings_reach_the_translation_list(self):
        """Every new text is one whole sentence the translation tool finds (tools/i18n.py), so the release's
        translation step gets it."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import i18n
        self.assertEqual([t for t in self.STRINGS if t not in i18n.keys], [])

    def test_webui_is_built(self):
        """webui.html was rebuilt after the UI change (node build.mjs)."""
        with open(os.path.join(ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for t in self.STRINGS:
            self.assertIn(t.split("{")[0].split("(")[0].split('"')[0], page, t)

    def test_auto_update_reason(self):
        self.assertIn('\n  container: "Not available in the Docker version. Update the image instead.",', self.src("pages.jsx"))

    def test_container_off_screens_are_hidden(self):
        """Each card that calls a route the Docker version refuses (dashboard.CONTAINER_OFF) is drawn only outside it."""
        need = {
            "pages.jsx": [r"!S\(\)\.SESSION\.container && <AddServer", r"!S\(\)\.SESSION\.container && <AllComputers",
                          r"!S\(\)\.SESSION\.container && <RaspberryPi", r"!S\(\)\.SESSION\.container && <button[^\n]*Limits",
                          r"esNew && !canInstall && [^\n]*!S\(\)\.SESSION\.container"],
            "settings.jsx": [r"!SESSION\.container && <Power />", r"!SESSION\.container && <Relay ",
                             r"!SESSION\.container && <div[^\n]*Access from the internet",
                             r"!S\(\)\.SESSION\.container && <button[^\n]*Turn off"],
            "health.jsx": [r"SESSION\.container \? <PanelPorts[^\n]*: <PortForward"],
            "settings-cards.jsx": [r"!S\(\)\.SESSION\.container && <div[^\n]*DuckDNS",
                                   r"!S\(\)\.SESSION\.container && <option value=\"computer\">"],
            "app.jsx": [r"!S\(\)\.SESSION\.container && <><span className=\"spacer\" />"],
        }
        for name, pats in need.items():
            text = self.src(name)
            for p in pats:
                self.assertRegex(text, p, name)

    def test_two_step_first(self):
        """After the first login only the two-step screen shows: decided before the app asks for anything the
        dashboard refuses until two-step login is set up (/api/servers, the prefetch list)."""
        app = self.src("app.jsx")
        i = app.index('if (ses.container && !ses.totp) return setScreen({ kind: "twostep" });')
        self.assertLess(i, app.index('L.api("/api/servers")'))
        self.assertGreater(i, app.index('if (!ses.logged_in) return setScreen({ kind: "login" });'))
        self.assertIn('case "twostep": return <TwoStepFirst', app)
        self.assertIn("<TwoStep s={{ totp: false }}", app)       # no GET /api/settings (refused before two-step)
        self.assertIn("export function TwoStep(", self.src("settings.jsx"))
        setup = app[app.index("function Setup("):app.index("function Login(")]
        self.assertLess(setup.index("SESSION.container"), setup.index("SESSION.setup_allowed"))

    def test_search_leaves_out_hidden_cards(self):
        text = self.src("search-places.js")
        names = re.findall(r'"([^"]+)"', text[text.index("NOT_IN_CONTAINER = new Set("):text.index("export const placeShown")])
        places = re.findall(r'\["\w+", "([^"]+)"', text)
        self.assertEqual(len(names), 5)
        for n in names:
            self.assertIn(n, places)
        self.assertIn("placeShown(p, S().SESSION.container)", self.src("extras.jsx"))

    def test_config_port_and_authkey(self):
        """Config page: the game port is read-only and the AuthKey input is gone when the panel sets the key; the
        saved-key line doesn't say "encrypted" in the Docker version (the key file there is plain, spec 7.3)."""
        c = self.src("config.jsx")
        self.assertRegex(c, r'f\.key === "Port" && S\(\)\.SESSION\.container\) return <label[^\n]*readOnly[^\n]*Set by your hosting panel\.')
        self.assertRegex(c, r'S\(\)\.SESSION\.authkey_from_panel \? <div className="card"><h2>AuthKey</h2><p[^\n]*Your AuthKey is set in the hosting panel\.</p></div>\r?\n')
        self.assertIn('S().SESSION.container ? "✓ An AuthKey is saved. Paste a new one to replace it."', c)

    def test_container_off_call_sites_are_known(self):
        """Every place in the UI that calls a route the Docker version refuses (dashboard.CONTAINER_OFF). A new
        call site fails this test until someone checks it is hidden (or silent) in the Docker version and adds
        it here."""
        known = {
            "health.jsx": {"/api/upnp",                                     # PortForward, replaced by PanelPorts
                           # Tunnel: in Docker it never asks (a "Not available here" card instead)
                           "/api/tunnel", "/api/tunnel/switch", "/api/tunnel/download", "/api/tunnel/key",
                           "/api/tunnel/address", "/api/tunnel/test", "/api/tunnel/remove"},
            "legacy.js": {"/api/upnp", "/api/power/sleep"},                 # invite (skipped in Docker), Sleep PC
            # 1.25 roleplay background traffic game: RpBgOffered is rendered only when GET /api/roleplay says it is
            # offered, which it never is in Docker (RpBackground shows one line instead)
            "games.jsx": {"/api/roleplay/bg"},
            "pages.jsx": {"/api/servers/create", "/api/servers/delete", "/api/servers/limits", "/api/updates/easyinstall"},
            "pi.jsx": {"/api/pi", "/api/machines"},
            "power.jsx": {"/api/power", "/api/power/offline", "/api/power/wol", "/api/power/helper"},
            "settings-cards.jsx": {"/api/duckdns"},
            "settings.jsx": {"/api/relay-check", "/api/flood-status", "/api/remote"},
        }
        found = {}
        for name in sorted(os.listdir(self.SRC)):
            if not name.endswith((".js", ".jsx")):
                continue
            for p in re.findall(r'["`](/api/[a-z0-9/_-]+)', self.src(name)):
                if p in D.CONTAINER_OFF:
                    found.setdefault(name, set()).add(p)
        self.assertEqual(found, known)
        self.assertIn('if (view === "net" && !(SESSION && SESSION.container)) api("/api/upnp"', self.src("legacy.js"))


# ---------------------------------------------------------------- WP5: the Pterodactyl egg, the image workflow and the
# README section. Static checks; the egg's install script also runs here with a fake curl (Linux only).
IMAGE_REPO = "ghcr.io/csabika-dev/beammp-easyserver"
EGG_PATH = os.path.join(ROOT, "docker", "pterodactyl", "egg-beammp-easyserver.json")


def load_egg():
    with open(EGG_PATH, encoding="utf-8") as f:
        return json.load(f)


class Egg(unittest.TestCase):
    def setUp(self):
        self.egg = load_egg()
        self.vars = {v["env_variable"]: v for v in self.egg["variables"]}
        self.script = self.egg["scripts"]["installation"]["script"]

    # 13.1.1
    def test_01_shape(self):
        e = self.egg
        self.assertEqual(e["meta"], {"version": "PTDL_v2", "update_url": None})
        self.assertEqual(e["name"], "BeamMP EasyServer")
        for k in ("_comment", "exported_at", "author", "description", "features", "docker_images", "file_denylist",
                  "startup", "config", "scripts", "variables"):
            self.assertIn(k, e)
        # the panel checks the author as an e-mail address; this one is a placeholder until the owner picks one (D9)
        self.assertRegex(e["author"], r"^[^@\s]+@[^@\s]+\.[a-z]+$")
        cfg = e["config"]
        for k in ("files", "startup", "logs", "stop"):
            self.assertIsInstance(cfg[k], str, k)              # PTDL_v2 keeps these as JSON text
        self.assertEqual(json.loads(cfg["startup"])["done"], module_literal(SUP_AST, "READY_LINE"))
        self.assertEqual(cfg["stop"], "^C")                    # SIGINT: the supervisor's clean shutdown
        self.assertEqual(cfg["files"], "{}")                   # the supervisor is the one writer of ServerConfig.toml
        self.assertEqual(json.loads(cfg["logs"]), {})
        self.assertEqual(e["startup"], "python3 -I -B " + module_literal(SUP_AST, "APP_DIR") + "/supervisor.py")
        inst = e["scripts"]["installation"]
        self.assertEqual((inst["container"], inst["entrypoint"]), ("ghcr.io/pterodactyl/installers:debian", "bash"))

    def test_01_images(self):
        imgs = self.egg["docker_images"]
        self.assertEqual(imgs["EasyServer (Stable)"], IMAGE_REPO + ":latest")
        for name, ref in imgs.items():
            self.assertRegex(ref, r"^%s:(latest|\d+\.\d+)$" % re.escape(IMAGE_REPO), name)
        # the same image the compose file and the workflow use
        self.assertIn("image: %s:latest" % IMAGE_REPO, _read("docker", "docker-compose.yml"))
        self.assertIn('img="%s"' % IMAGE_REPO, _read(".github", "workflows", "docker.yml"))

    def test_01_denylist(self):
        self.assertIn(".easyserver/" + module_literal(SUP_AST, "SECRETS_FILE"), self.egg["file_denylist"])
        # (final pass) a server zip that waits to be imported holds the old ServerConfig.toml with its AuthKey:
        # the folder it waits in is hidden from the panel's file manager and SFTP like the key file
        staged = ".easyserver/" + module_literal(SUP_AST, "IMPORT_DIR")
        self.assertIn(staged, self.egg["file_denylist"])
        self.assertEqual(os.path.join(D.DATA_DIR, module_literal(SUP_AST, "IMPORT_DIR")), D.MIGRATE_DIR)
        self.assertEqual(os.path.dirname(D.MIGRATE_INBOX), D.MIGRATE_DIR)       # the inbox is inside it

    def test_01_variables(self):
        known = set(module_literal(SUP_AST, "KNOWN_ENV"))
        self.assertEqual(set(self.vars), {"BEAMMP_AUTH_KEY", "EASY_OWNER_PASSWORD", "EASY_RESET_LOGIN",
                                          "DASHBOARD_PORT", "BEAMMP_SERVER_VERSION"})
        for name, v in self.vars.items():
            self.assertIn(name, known)
            self.assertEqual(set(v), {"name", "description", "env_variable", "default_value", "user_viewable",
                                      "user_editable", "rules", "field_type"}, name)
            self.assertEqual(v["field_type"], "text")
            self.assertIsInstance(v["default_value"], str)
            # Laravel splits rules on "|": a regex rule must be one whole /.../ piece with no "|" inside
            pieces = v["rules"].split("|")
            for piece in pieces:
                if "regex:" in piece:
                    self.assertRegex(piece, r"^regex:/[^/|]+/[a-z]*$", name)
                elif piece.startswith("/") or piece.endswith("/"):
                    self.fail("%s: a regex was cut at a '|': %s" % (name, v["rules"]))
        # secrets are empty until the user types them; nothing in the egg file is a real key or password
        self.assertEqual(self.vars["BEAMMP_AUTH_KEY"]["default_value"], "")
        self.assertEqual(self.vars["EASY_OWNER_PASSWORD"]["default_value"], "")
        self.assertEqual(self.vars["EASY_RESET_LOGIN"]["default_value"], "0")
        self.assertEqual(self.vars["BEAMMP_SERVER_VERSION"]["default_value"], "latest")
        self.assertEqual(self.vars["DASHBOARD_PORT"]["default_value"], "30815")
        self.assertIn("min:12", self.vars["EASY_OWNER_PASSWORD"]["rules"].split("|"))
        self.assertIn("max:128", self.vars["EASY_OWNER_PASSWORD"]["rules"].split("|"))
        self.assertIn("in:0,1", self.vars["EASY_RESET_LOGIN"]["rules"].split("|"))
        self.assertIn("between:1024,65535", self.vars["DASHBOARD_PORT"]["rules"].split("|"))

    def test_01_what_the_panel_allows_the_supervisor_accepts(self):
        nope = os.path.join(HERE, "no-such-asset-file")
        env = {k: v["default_value"] for k, v in self.vars.items()}
        cfg = S.check_env(dict(env, SERVER_PORT="30814"), asset_file=nope)
        self.assertEqual(cfg["error"], "")
        self.assertEqual((cfg["dash_port"], cfg["version"]), (30815, "latest"))
        for edge in ("1024", "65535"):
            self.assertEqual(S.check_env({"DASHBOARD_PORT": edge, "SERVER_PORT": "30814"}, asset_file=nope)["error"], "")
        self.assertTrue(S.check_env({"DASHBOARD_PORT": "1023"}, asset_file=nope)["error"])
        # Laravel's "integer" (PHP FILTER_VALIDATE_INT) also takes a sign and spaces around the number: "+30815"
        # passed the panel and then stopped the container with "bad port". The panel's regex closes that.
        rules = self.vars["DASHBOARD_PORT"]["rules"].split("|")

        def panel_ok(v):
            t = v.strip(" \t\n\r\v")
            if not re.fullmatch(r"[+-]?(0|[1-9][0-9]*)", t) or not 1024 <= int(t) <= 65535:
                return False
            for piece in rules:
                if piece.startswith("regex:"):
                    if not re.search(piece[len("regex:/"):piece.rindex("/")], v):   # PHP's $ = Python's $ here
                        return False
            return True
        for v in ("30815", "+30815", " 30815", "30815 ", "30815\n", "\t1024", "+1024", "65535", "065535", "1e4",
                  "30815.0", "-30815", "0x7800"):
            if panel_ok(v):
                self.assertEqual(S.check_env({"DASHBOARD_PORT": v, "SERVER_PORT": "30814"}, asset_file=nope)["error"],
                                 "", repr(v))
        self.assertFalse(panel_ok("+30815"))
        rx = re.search(r"regex:/\^(.*)\$/", self.vars["BEAMMP_AUTH_KEY"]["rules"]).group(1)
        self.assertEqual(rx.replace("]*", "]+"), module_literal(SUP_AST, "KEY_RE"))
        self.assertTrue(S.password_ok("x" * 12))
        self.assertTrue(S.password_ok("x" * 128))
        self.assertFalse(S.password_ok("x" * 11))

    def test_01_install_script_keeps_secrets(self):
        s = self.script
        self.assertTrue(s.startswith("#!/bin/bash\n"))
        self.assertIn("set -euo pipefail", s)
        self.assertIsNone(re.search(r"^\s*set -[a-z]*x", s, re.M))
        self.assertNotIn("xtrace", s)
        for name in ("BEAMMP_AUTH_KEY", "EASY_OWNER_PASSWORD", "EASY_RESET_LOGIN", "P_SERVER_"):
            self.assertIsNone(re.search(r"\b" + name, s), name)
        self.assertNotIn("\r", s)
        self.assertIsNone(re.search(r"\b(printenv|env|declare -p|export -p)\s*($|\|)", s, re.M))

    def test_01_install_script_downloads_like_the_supervisor(self):
        s = self.script
        self.assertIn('B="%s"' % module_literal(SUP_AST, "RELEASES"), s)
        self.assertIn('URL="$B/latest/download/BeamMP-Server.debian.12.$A"', s)
        self.assertIn('URL="$B/download/v${V#v}/BeamMP-Server.debian.12.$A"', s)
        self.assertIn("--max-filesize %d" % S.MAX_BIN, s)
        self.assertIn("--proto =https", s)
        self.assertIn("7f454c46", s)                           # the ELF check
        # a leftover BeamMP-Server.tmp (maybe a link the game server's user left in the volume) goes before curl -o
        self.assertLess(s.index("\nrm -f BeamMP-Server.tmp\n"), s.index("\ncurl "))
        self.assertIn("cd /mnt/server", s)
        for arch in ("x86_64", "arm64"):
            self.assertRegex("BeamMP-Server.debian.12." + arch, "^%s$" % S.ASSET_RE)
        # the version rule is the supervisor's VERSION_RE
        m = re.search(r'\[\[ "\$V" =~ \^(.*)\$ \]\]', s)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1).replace("[0-9]", r"\d"), module_literal(SUP_AST, "VERSION_RE"))

    def run_install(self, version, arch="x86_64", body=b"\x7fELF-fake-program"):
        """Runs the install script against a temp folder with a fake curl and uname. Returns (result, folder, url)."""
        tmp = tempfile.mkdtemp(prefix="es-egg-")
        self.addCleanup(shutil.rmtree, tmp, True)
        srv, fake = os.path.join(tmp, "server"), os.path.join(tmp, "bin")
        os.makedirs(srv)
        os.makedirs(fake)
        with open(os.path.join(tmp, "body"), "wb") as f:
            f.write(body)
        with open(os.path.join(fake, "curl"), "w", newline="\n") as f:
            f.write('#!/bin/sh\nout=""; last=""\nwhile [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; esac; '
                    'last="$1"; shift; done\necho "$last" > "%s/url"\ncp "%s/body" "$out"\n' % (tmp, tmp))
        with open(os.path.join(fake, "uname"), "w", newline="\n") as f:
            f.write("#!/bin/sh\necho %s\n" % arch)
        for n in ("curl", "uname"):
            os.chmod(os.path.join(fake, n), 0o755)
        script = self.script.replace("cd /mnt/server", 'cd "%s"' % srv)
        env = {"PATH": fake + ":/usr/bin:/bin", "BEAMMP_SERVER_VERSION": version,
               "BEAMMP_AUTH_KEY": KEY, "EASY_OWNER_PASSWORD": "Secret-password-123"}
        r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60)
        u = os.path.join(tmp, "url")
        url = open(u).read().strip() if os.path.exists(u) else None
        return r, srv, url

    @unittest.skipIf(IS_WIN or not shutil.which("bash"), "the install script runs on Linux")
    def test_install_script_runs(self):
        r, srv, url = self.run_install("latest")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(url, S.download_url("BeamMP-Server.debian.12.x86_64", "latest"))
        self.assertTrue(os.path.isdir(os.path.join(srv, "Resources", "Client")))
        self.assertTrue(os.path.isdir(os.path.join(srv, "Resources", "Server")))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(srv, "BeamMP-Server")).st_mode), 0o755)
        self.assertFalse(os.path.exists(os.path.join(srv, "BeamMP-Server.tmp")))
        self.assertNotIn(KEY, r.stdout + r.stderr)
        self.assertNotIn("Secret-password-123", r.stdout + r.stderr)
        for ver in ("3.9.3", "v3.9.3"):
            r, srv, url = self.run_install(ver, arch="aarch64")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(url, S.download_url("BeamMP-Server.debian.12.arm64", ver))

    @unittest.skipIf(IS_WIN or not shutil.which("bash"), "the install script runs on Linux")
    def test_install_script_refuses(self):
        for ver in ("3.9", "3.9.3;id", "../x", "1.2.3.4", "1234.1.1"):
            r, srv, url = self.run_install(ver)
            self.assertNotEqual(r.returncode, 0, ver)
            self.assertIsNone(url, ver)
            self.assertFalse(os.path.exists(os.path.join(srv, "BeamMP-Server")), ver)
        r, srv, url = self.run_install("latest", arch="riscv64")
        self.assertNotEqual(r.returncode, 0)
        self.assertIsNone(url)
        # a download that is not a Linux program is not kept, and no half file is left
        r, srv, url = self.run_install("latest", body=b"<html>not found</html>")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not a Linux program", r.stdout)
        self.assertEqual(sorted(os.listdir(srv)), ["Resources"])


def workflow_jobs(text):
    """{job name: job text} of a GitHub workflow (the top-level 'jobs:' block, two-space job keys)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def workflow_steps(job):
    return re.split(r"^      - ", job.split("\n    steps:\n", 1)[1], flags=re.M)[1:]


class Workflow(unittest.TestCase):
    """.github/workflows/docker.yml (spec section 10)."""

    def setUp(self):
        self.y = _read(".github", "workflows", "docker.yml")
        self.jobs = workflow_jobs(self.y)
        self.head = self.y.split("\njobs:\n", 1)[0]

    # 13.1.5
    def test_05_only_githubs_checkout_by_commit(self):
        uses = re.findall(r"uses:\s*(\S+)", self.y)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"^actions/checkout@[0-9a-f]{40}$")
        rel = re.findall(r"uses:\s*(actions/checkout@\S+)", _read(".github", "workflows", "release.yml"))
        self.assertEqual(set(uses), set(rel))                  # the same commit as release.yml
        self.assertIn("persist-credentials: false", self.y)
        self.assertIn("fetch-depth: 0", self.y)

    def test_05_triggers_and_permissions(self):
        self.assertRegex(self.head, r'\non:\n  push:\n    tags: \["v\*"\]\n  workflow_dispatch:\n')
        for bad in ("pull_request", "schedule", "workflow_run", "branches"):
            self.assertNotIn(bad, self.head)
        self.assertRegex(self.head, r"\npermissions:\n  contents: read\n")
        self.assertNotIn("packages", self.head)                # never for the whole workflow
        self.assertEqual(set(self.jobs), {"build", "manifest"})
        for name, job in self.jobs.items():
            # packages: write only inside a job's own permissions block
            self.assertRegex(job, r"\n    permissions:\n      contents: read\n      packages: write\n(?!      )", name)
        self.assertEqual(len(re.findall(r"^\s*permissions:", self.y, re.M)), 3)
        self.assertEqual(len(re.findall(r"^\s+\S+: (write|read)\s*$", self.y, re.M)), 5)   # nothing like id-token
        self.assertEqual(len(re.findall(r"packages: write", self.y)), 2)
        for bad in ("secrets.", "continue-on-error", "|| true", "--push", "pull_request_target"):
            self.assertNotIn(bad, self.y)

    def test_05_publishing_is_gated(self):
        gate = "vars.DOCKER_PUBLISH == '1' && github.event_name == 'push'"
        build, manifest = self.jobs["build"], self.jobs["manifest"]
        self.assertIn("    if: ${{ %s && !contains(github.ref_name, '-') }}\n" % gate, manifest)
        self.assertTrue(manifest.startswith("    needs: build\n"))
        pushing = 0
        for step in workflow_steps(build):
            if re.search(r"docker (push|login|tag)|imagetools|GH_TOKEN|github\.token", step):
                pushing += 1
                self.assertIn("\n        if: ${{ %s }}\n" % gate, step)
        self.assertEqual(pushing, 1)
        for step in workflow_steps(manifest):
            self.assertIsNone(re.search(r"docker build\b", step))
            self.assertNotIn("checkout", step)                # nothing from the repo runs next to the token
        for ln in self.y.splitlines():
            if "docker login" in ln:                           # the token only goes in on stdin
                self.assertTrue(ln.strip().startswith("printf '%s' \"$GH_TOKEN\" | docker login ghcr.io"), ln)
                self.assertTrue(ln.rstrip().endswith("--password-stdin"), ln)
        self.assertEqual(len(re.findall(r"\bdocker push\b", self.y)), 1)
        self.assertEqual(len(re.findall(r"github\.token", self.y)), 2)

    def test_05_experimental_tags_are_never_built(self):
        build = self.jobs["build"]
        m = re.search(r"^    if: (.*)$", build, re.M)
        self.assertEqual(m.group(1), "${{ github.event_name == 'workflow_dispatch' || !contains(github.ref_name, '-') }}")
        steps = workflow_steps(build)
        check = [s for s in steps if s.startswith("name: Check the tag")][0]
        # a tag push needs a vX.Y.Z tag; a run started by hand (any branch) builds and smoke-tests without pushing
        self.assertIn(r'[[ "$GITHUB_REF_NAME" =~ ^v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || '
                      r'{ [[ "$GITHUB_EVENT_NAME" == workflow_dispatch ]] || exit 1; }', check)
        self.assertIn('"${GITHUB_REF_NAME#v}" == "$v"', check)
        lines = [ln.strip() for ln in check.splitlines()]
        i = lines.index('if [[ "$GITHUB_EVENT_NAME" == push ]]; then')
        self.assertEqual(lines[i + 1], 'git merge-base --is-ancestor "$GITHUB_SHA" origin/stable || '
                                       '{ echo "$GITHUB_REF_NAME is not on the stable branch"; exit 1; }')
        self.assertIn("no EASY_VERSION", check)
        for ln in lines:
            self.assertFalse(ln.startswith(("true", ":")) or "|| true" in ln or "set +e" in ln, ln)
        # the checks come first, the smoke test (with the real BeamMP download) before the push
        names = [s.splitlines()[0] for s in steps]
        order = []
        for want in ("name: Check the tag", "name: Build", "name: Smoke test", "name: Push"):
            order += [i for i, n in enumerate(names) if n.startswith(want)]
        self.assertEqual(len(order), 4)
        self.assertEqual(order, sorted(order))
        self.assertIn('bash tests/docker_smoke.sh "easy:$V-${{ matrix.arch }}" --real-download', self.y)
        self.assertIn('docker build -f docker/Dockerfile --build-arg EASY_VERSION="$V"', self.y)

    def test_05_both_cpus_and_three_tags(self):
        self.assertIn("{arch: amd64, runner: ubuntu-24.04}", self.y)
        self.assertIn("{arch: arm64, runner: ubuntu-24.04-arm}", self.y)
        # three tags, but "X.Y" and "latest" only for the newest version (FinalPassFiles.test_latest_tag_...)
        for tag in ('-t "$img:$v"', '-t "$img:${v%.*}"', '-t "$img:latest"'):
            self.assertEqual(self.y.count(tag), 1, tag)
        self.assertIn('imagetools create "${tags[@]}" "$img:$v-amd64" "$img:$v-arm64"', self.y)
        self.assertNotIn("buildx build", self.y)               # plain docker build on native runners, no QEMU
        self.assertNotIn("qemu", self.y.lower())

    def test_tests_yml_checks_the_egg(self):
        y = _read(".github", "workflows", "tests.yml")
        self.assertIn("json.load(open('docker/pterodactyl/egg-beammp-easyserver.json'))", y)


class Readme(unittest.TestCase):
    """README.md: the Docker and Pterodactyl section (spec section 11)."""

    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), "rb") as f:
            self.raw = f.read()
        self.text = self.raw.decode("utf-8")
        m = re.search(r"^### Docker and Pterodactyl\r?\n(.*?)(?=^## )", self.text, re.M | re.S)
        self.assertIsNotNone(m, "no Docker section in README.md")
        self.sec = m.group(1)

    @unittest.skipUnless(b"\r\n" in open(os.path.join(ROOT, "README.md"), "rb").read(), "checked out with LF endings")
    def test_crlf_kept(self):
        self.assertEqual(self.raw.count(b"\n"), self.raw.count(b"\r\n"))

    def test_section_place_and_links(self):
        t = self.text.replace("\r\n", "\n")
        self.assertLess(t.index("\n### Mac\n"), t.index("\n### Docker and Pterodactyl\n"))
        self.assertLess(t.index("\n### Docker and Pterodactyl\n"), t.index("\n## 📖 Guides\n"))
        contents = t.split("\n## Contents\n", 1)[1].split("\n---", 1)[0]
        self.assertIn("(#docker-and-pterodactyl)", contents)
        # the dashboard's Updates page links to this anchor
        self.assertIn("#docker-and-pterodactyl", _read("dashboard", "ui", "src", "pages.jsx"))
        for path in ("docker/docker-compose.yml", "docker/pterodactyl/egg-beammp-easyserver.json"):
            self.assertIn("](%s)" % path, self.sec)
            self.assertTrue(os.path.exists(os.path.join(ROOT, *path.split("/"))))
        keys = t.split("\n## 🔐 Your keys are encrypted\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Except in the Docker version", keys)

    def test_what_it_says(self):
        s = self.sec
        for need in ("please report problems",                                        # Pterodactyl is new (WP5)
                     "AGPL-3.0", "it is not part of this image",                      # D12
                     "docker compose up -d", "docker compose pull && docker compose up -d",
                     "BEAMMP_AUTH_KEY=", "EASY_OWNER_PASSWORD=", "at least 12 characters", "two-step login",
                     "warns about the certificate", "**two** allocations", "Import Egg",
                     "EASY_RESET_LOGIN=1", "once per switch-on", "Stay logged in on this device",
                     "unencrypted", "panel backups don't include them",
                     # Docker user split (1.24): "same user" became the two cases and the way back
                     "run as one user (uid 1000) and the dashboard as another (uid 1001)", "everything runs as one user",
                     "**Health → Server plugins**", "listed under `cap_add`", "delete the folder `.easyserver/tls`",
                     "-R 1000:1000 /home/container", "only the container's main program can read that file",
                     "Only give that access to people you trust", "same number inside and outside",
                     "sudo chown -R 1000:1000 ./data", "not supported", "→ Export settings**",
                     "Not in the Docker version", "UPnP", "DuckDNS", "Raspberry Pi", "CPU/RAM limits",
                     '"Hide my IP"', "sleep and wake", "flood protection", "Extra servers"):
            self.assertIn(need, s)
        self.assertIn(module_literal(SUP_AST, "READY_LINE"), s)
        self.assertIn(IMAGE_REPO, s)
        # (final pass) the dashboard has two importers; the move steps name the one that takes an EasyServer export
        # (Servers -> Import a BeamMP server refuses it), and point a plain BeamMP server to the other
        self.assertIn("**Settings → Backup / move to another computer → Import…** and pick the ZIP", s)
        self.assertIn("Backup / move to another computer</h2>", _read("dashboard", "ui", "src", "settings.jsx"))
        self.assertIn(">Import…</button>", _read("dashboard", "ui", "src", "settings.jsx"))
        self.assertIn("**Servers → Import a BeamMP server** instead - see [Move an existing BeamMP server into "
                      "EasyServer](#move-an-existing-beammp-server-into-easyserver)", s)
        self.assertIn('id="move-an-existing-beammp-server-into-easyserver"', self.text)
        # every variable the README names is one the supervisor reads
        for name in set(re.findall(r"\b(?:EASY|BEAMMP|SERVER|DASHBOARD)_[A-Z_]+\b", s)):
            self.assertIn(name, module_literal(SUP_AST, "KNOWN_ENV"), name)
        # the panel field names it mentions are the egg's
        names = {v["name"] for v in load_egg()["variables"]}
        for field in re.findall(r"\*\*(BeamMP AuthKey|Dashboard password|Dashboard port|Reset dashboard login)\*\*", s):
            self.assertIn(field, names)
        self.assertEqual(len(set(re.findall(r"\*\*(BeamMP AuthKey|Dashboard password|Dashboard port|Reset dashboard login)\*\*", s))), 4)

# ============================================================================ final pass (1.20.0 review findings)
class FinalPassSupervisor(Base):
    """Regression tests for what the last review of the Docker version found in the supervisor."""

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(self, seen, body=b"\x7fELF" + b"x" * 64):
        def op(req, timeout=None):
            seen.append(req.full_url)
            return self.Resp(body)
        return op

    # ---- a fixed BEAMMP_SERVER_VERSION
    def test_pinned_version_is_downloaded_at_the_start(self):
        """The server ran on "latest"; the owner sets BEAMMP_SERVER_VERSION=3.9.3 and restarts. It used to keep the
        old program (a download only happened when it was missing) while the Update button refused."""
        seen = []
        st = self.state()
        with mock.patch.object(S, "say"):
            self.assertTrue(S.ensure_server_binary(st, self.opener(seen)))
            self.assertEqual(S.installed_version(st), "latest")
            self.assertFalse(S.apply_pinned_version(st, self.opener(seen)))      # "latest": the Update button's job
        self.assertEqual(len(seen), 1)
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3"})
        with mock.patch.object(S, "say") as say:
            self.assertTrue(S.apply_pinned_version(st, self.opener(seen, b"\x7fELF" + b"y" * 99)))
        self.assertEqual(seen[-1], S.RELEASES + "/download/v3.9.3/BeamMP-Server.debian.12.x86_64")
        self.assertEqual(say.call_args_list[0][0][0], S.MSG_PIN_CHANGE % "3.9.3")
        self.assertEqual(S.installed_version(st), "3.9.3")
        with open(st.binary, "rb") as f:
            self.assertEqual(len(f.read()), 103)
        # the next starts download nothing (also when the panel value is written "v3.9.3")
        for ver in ("3.9.3", "v3.9.3"):
            st = self.state({"BEAMMP_SERVER_VERSION": ver})
            with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded again")):
                self.assertFalse(S.apply_pinned_version(st))
        # another version: downloaded
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.4"})
        with mock.patch.object(S, "say"):
            self.assertTrue(S.apply_pinned_version(st, self.opener(seen)))
        self.assertTrue(seen[-1].endswith("/download/v3.9.4/BeamMP-Server.debian.12.x86_64"))
        self.assertEqual(S.installed_version(st), "3.9.4")

    def test_pinned_version_and_a_program_from_somewhere_else(self):
        """The panel's install script (or a person) put another BeamMP-Server there: the stamp is not about that
        file, so the fixed version is downloaded once."""
        seen = []
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3"})
        with mock.patch.object(S, "say"):
            S.ensure_server_binary(st, self.opener(seen))
            self.assertEqual(S.installed_version(st), "3.9.3")
            with open(st.binary, "wb") as f:
                f.write(b"\x7fELF-from-the-install-script")
            self.assertEqual(S.installed_version(st), "")
            self.assertTrue(S.apply_pinned_version(st, self.opener(seen)))
        self.assertEqual(len(seen), 2)
        # no stamp at all (a volume from before this version)
        os.remove(os.path.join(st.data, S.VERSION_STAMP))
        with mock.patch.object(S, "say"):
            self.assertTrue(S.apply_pinned_version(st, self.opener(seen)))
        self.assertEqual(len(seen), 3)

    def test_pinned_version_failed_download_keeps_the_program(self):
        st = self.state()
        with mock.patch.object(S, "say"):
            S.ensure_server_binary(st, self.opener([]))
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3"})
        with mock.patch.object(S, "say") as say:
            self.assertFalse(S.apply_pinned_version(st, self.opener([], b"<html>404</html>")))
        self.assertEqual([c[0][0] for c in say.call_args_list][-1], S.MSG_PIN_KEPT)
        with open(st.binary, "rb") as f:
            self.assertEqual(f.read(4), b"\x7fELF")
        self.assertEqual(S.installed_version(st), "latest")              # still the old one, so the next start tries again
        # nothing to do: no program yet (the normal first download gets the fixed version), or a bad value
        for env in ({"BEAMMP_SERVER_VERSION": "nonsense"}, {"BEAMMP_SERVER_VERSION": "latest"}, {}):
            st = self.state(env)
            with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded")):
                self.assertFalse(S.apply_pinned_version(st), env)
        os.remove(st.binary)
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3"})
        with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded")):
            self.assertFalse(S.apply_pinned_version(st))

    def test_the_start_sequence_applies_the_pinned_version(self):
        st = self.state({"BEAMMP_SERVER_VERSION": "3.9.3", "EASY_OWNER_PASSWORD": "owner-password-123"})
        order = []
        with mock.patch.object(S, "ensure_server_binary", side_effect=lambda st_: order.append("ensure")), \
                mock.patch.object(S, "apply_pinned_version", side_effect=lambda st_: order.append("pin")), \
                mock.patch.object(S, "say"):
            self.assertTrue(S.boot(st))
        self.assertEqual(order, ["ensure", "pin"])
        # the Update button still refuses while the version is fixed (D16): the panel is where it is changed
        with mock.patch.object(S, "download_server", side_effect=AssertionError("downloaded")):
            self.assertEqual(S.handle(st, {"action": "update-server"}), {"ok": False, "msg": S.ANS_PINNED})

    # ---- EASY_RESET_LOGIN and remembered devices
    def test_login_reset_forgets_remembered_devices_itself(self):
        """The reset happens once, but the dashboard (which forgets the devices) may not start in that run: a
        stop signal during the start, or the dashboard port equal to the game port. The devices then survived."""
        st = self.state()
        st.secrets = {"MODS_PASSWORD": "old password!", "TOTP_SECRET": "T"}
        S.save_secrets(st)
        devices = os.path.join(st.data, S.DEVICES_FILE)
        with open(devices, "w") as f:
            f.write('{"devices": [{"id": "a"}], "sig": "x"}')
        env = {"EASY_OWNER_PASSWORD": "new password!", "EASY_RESET_LOGIN": "1", "DASHBOARD_PORT": "30814"}
        st = self.state(env)                               # (same port: this run never starts a dashboard)
        S.load_secrets(st)
        with mock.patch.object(S, "say"):
            self.assertEqual(S.first_password(st), "reset")
        self.assertFalse(os.path.exists(devices))
        with mock.patch.object(S, "_popen", side_effect=AssertionError("dashboard")):
            self.assertFalse(S.start_dashboard(st))
        # run 2 (still 1) and run 3 (back to 0): no second reset, and devices made since then are kept
        with open(devices, "w") as f:
            f.write("{}")
        for e, want in ((env, "again"), ({"EASY_RESET_LOGIN": "0"}, "kept")):
            st = self.state(e)
            S.load_secrets(st)
            with mock.patch.object(S, "say"):
                self.assertEqual(S.first_password(st), want)
            self.assertTrue(os.path.exists(devices))
        # a first password (no reset) never touches them; a reset with no devices file is fine
        self.assertTrue(S.forget_devices(st))
        self.assertTrue(S.forget_devices(st))
        self.assertFalse(os.path.exists(devices))

    def test_devices_file_name_is_the_dashboards(self):
        self.assertEqual(os.path.basename(D.DEVICES_FILE), S.DEVICES_FILE)
        self.assertEqual(os.path.dirname(D.DEVICES_FILE), D.DATA_DIR)

    # ---- .pteroignore
    def test_existing_pteroignore_gets_the_key_file_line(self):
        """A server that already had a .pteroignore (its owner's, or from another egg) was left alone, so every
        panel backup held the key file although the README says backups leave it out."""
        st = self.state({"P_SERVER_UUID": "x"})
        line, staged = ".easyserver/secrets.container", ".easyserver/migrate"
        for before, after in (("mine\n", "mine\n" + line + "\n" + staged + "\n"),
                              ("mods/*.zip", "mods/*.zip\n" + line + "\n" + staged + "\n"),
                              ("a\r\nb\r\n", "a\r\nb\r\n" + line + "\r\n" + staged + "\r\n"),
                              ("", line + "\n" + staged + "\n"),
                              # (final pass) from 1.20.0 before this line existed: only the new one is added
                              (line + "\n", line + "\n" + staged + "\n"),
                              ("/" + staged + "/\nx\n", "/" + staged + "/\nx\n" + line + "\n")):
            self.write(".pteroignore", before)
            with mock.patch.object(S, "say", side_effect=AssertionError("said")):
                self.assertTrue(S.write_pteroignore(st), repr(before))
                self.assertEqual(self.read(".pteroignore"), after)
                self.assertFalse(S.write_pteroignore(st))                # once: not added again at every start
            self.assertEqual(self.read(".pteroignore"), after)
        # already there in the owner's own spelling: untouched
        for have in ("  " + line + "  \nx\n" + staged + "/\n", "/" + line + "\n/" + staged + "\n"):
            self.write(".pteroignore", have)
            self.assertFalse(S.write_pteroignore(st))
            self.assertEqual(self.read(".pteroignore"), have)
        # too big to rewrite safely: left alone, and the console says what to add
        big = "# " + "x" * S.MAX_CFG + "\n"
        self.write(".pteroignore", big)
        with mock.patch.object(S, "say") as say:
            self.assertFalse(S.write_pteroignore(st))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_IGNORE_ADD % line, S.MSG_IGNORE_ADD % staged])
        self.assertEqual(self.read(".pteroignore"), big)
        # plain Docker has no panel backups: never touched
        self.write(".pteroignore", "mine\n")
        self.assertFalse(S.write_pteroignore(self.state()))
        self.assertEqual(self.read(".pteroignore"), "mine\n")

    @unittest.skipIf(IS_WIN, "links are POSIX")
    def test_pteroignore_link_is_never_written_through(self):
        st = self.state({"P_SERVER_UUID": "x"})
        target = os.path.join(self.tmp, "elsewhere.txt")
        with open(target, "w") as f:
            f.write("other\n")
        os.symlink(target, os.path.join(self.home, ".pteroignore"))
        with mock.patch.object(S, "say") as say:
            self.assertFalse(S.write_pteroignore(st))
        self.assertEqual(say.call_count, 2)                 # one line for each thing to add by hand
        with open(target) as f:
            self.assertEqual(f.read(), "other\n")

    # ---- a key pasted into ServerConfig.toml
    def test_new_key_in_the_config_replaces_the_stored_one(self):
        """The stored key was old or revoked and the owner pasted the new one into ServerConfig.toml: the line was
        blanked, the new key stored nowhere, and the console still said it was moved."""
        new_key = "NEWKEY-1111-2222-3333"
        st = self.state()
        st.secrets = {"BEAMMP_AUTH_KEY": "OLDKEY-STORED-0000", "VT_API_KEY": "vt"}
        S.save_secrets(st)
        self.write("ServerConfig.toml", CONFIG.replace('AuthKey = ""', 'AuthKey = "%s"' % new_key))
        with mock.patch.object(S, "say") as say:
            self.assertTrue(S.migrate_key_file(st))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_KEY_MOVED])
        self.assertEqual(S.load_secrets(st), {"BEAMMP_AUTH_KEY": new_key, "VT_API_KEY": "vt"})
        self.assertEqual(st.auth_key(), new_key)
        self.assertNotIn(new_key, self.read("ServerConfig.toml"))

    def test_key_in_the_config_that_is_not_stored_is_not_called_moved(self):
        # the panel sets the key: the line is blanked, the store is untouched, and the console says which key is used
        st = self.state({"BEAMMP_AUTH_KEY": KEY})
        st.secrets = {"BEAMMP_AUTH_KEY": "OLDKEY-STORED-0000"}
        S.save_secrets(st)
        self.write("ServerConfig.toml", CONFIG.replace('AuthKey = ""', 'AuthKey = "NEWKEY-1111-2222-3333"'))
        with mock.patch.object(S, "say") as say:
            self.assertTrue(S.migrate_key_file(st))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_KEY_PANEL])
        self.assertEqual(S.load_secrets(st), {"BEAMMP_AUTH_KEY": "OLDKEY-STORED-0000"})
        self.assertNotIn("NEWKEY", self.read("ServerConfig.toml"))
        # not a key: blanked, nothing stored, and the console says so
        st = self.state()
        S.load_secrets(st)
        self.write("ServerConfig.toml", CONFIG.replace('AuthKey = ""', 'AuthKey = "abc; rm"'))
        with mock.patch.object(S, "say") as say:
            self.assertTrue(S.migrate_key_file(st))
        self.assertEqual([c[0][0] for c in say.call_args_list], [S.MSG_KEY_BAD])
        self.assertEqual(S.load_secrets(st), {"BEAMMP_AUTH_KEY": "OLDKEY-STORED-0000"})
        for msg in (S.MSG_KEY_MOVED, S.MSG_KEY_PANEL, S.MSG_KEY_BAD):
            self.assertNotIn("%", msg)                     # never a place for the key itself

    # ---- Stop against a start that still waits
    def ready(self, env=None):
        st = self.state(dict({"BEAMMP_AUTH_KEY": KEY}, **(env or {})))
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        now = [100.0]                                      # a clock that only moves when something waits
        st.mono = lambda: now[0]
        st.sleep = lambda s: now.__setitem__(0, now[0] + s)
        return st

    def queue(self, st, rid, action):
        with open(os.path.join(st.ctl_in, rid + ".req"), "w") as f:
            f.write(json.dumps({"id": rid, "action": action, "server": "main"}))
        S.serve_control(st)

    def test_stop_wins_over_a_queued_crash_restart(self):
        """A long job (a BeamMP update) holds the one slow-job slot; the server crashes and its restart waits; the
        owner presses Stop, which waits too. Whichever runs first, the server must stay off."""
        for stop_first in (True, False):
            st = self.ready()
            st.server.state, st.server.restart_at = "restarting", 0
            jobs = []
            with mock.patch.object(S, "run_job", side_effect=lambda st_, fn, *a, **k: jobs.append(fn)):
                S.restart_crashed(st)                          # queued behind the long job
                self.queue(st, "a" * 32, "stop")               # ...then the owner presses Stop
            self.assertEqual(len(jobs), 2)
            order = [jobs[1], jobs[0]] if stop_first else jobs
            with mock.patch.object(S, "_popen", side_effect=AssertionError("started after Stop")), \
                    mock.patch.object(S, "run_sweep"):
                for fn in order:
                    fn()
            self.assertEqual(st.server.state, "stopped", stop_first)
            self.assertIsNone(st.server.proc)

    def test_a_crash_restart_with_no_stop_still_starts(self):
        st = self.ready()
        st.server.state, st.server.restart_at = "restarting", 0
        jobs = []
        with mock.patch.object(S, "run_job", side_effect=lambda st_, fn, *a, **k: jobs.append(fn)):
            S.restart_crashed(st)
        with mock.patch.object(S, "_popen", return_value=FakeProc()) as po, mock.patch.object(S, "run_sweep"):
            self.assertEqual(jobs[0](), {"ok": True, "msg": "done"})
        po.assert_called_once()
        self.assertEqual(st.server.state, "running")
        # a Restart request that came in meanwhile starts the server itself (once)
        st = self.ready()
        st.server.state, st.server.restart_at = "restarting", 0
        jobs = []
        with mock.patch.object(S, "run_job", side_effect=lambda st_, fn, *a, **k: jobs.append(fn)):
            S.restart_crashed(st)
            self.queue(st, "b" * 32, "restart")
        with mock.patch.object(S, "_popen", return_value=FakeProc()) as po, mock.patch.object(S, "run_sweep"):
            for fn in jobs:
                fn()
        po.assert_called_once()
        self.assertEqual(st.server.state, "running")

    def test_stop_wins_over_a_start_queued_for_a_new_key(self):
        st = self.state()
        self.write("ServerConfig.toml", CONFIG)
        with open(st.binary, "wb") as f:
            f.write(b"\x7fELF")
        S.handle(st, {"action": "start", "server": "main"})
        self.assertEqual(st.server.why, "no_key")
        jobs = []
        with mock.patch.object(S, "run_job", side_effect=lambda st_, fn, *a, **k: jobs.append(fn)):
            S.handle(st, {"action": "set-secret", "name": "BEAMMP_AUTH_KEY", "value": KEY})
            self.queue(st, "c" * 32, "stop")
        self.assertEqual(len(jobs), 2)
        with mock.patch.object(S, "_popen", side_effect=AssertionError("started after Stop")), \
                mock.patch.object(S, "run_sweep"):
            for fn in jobs:
                fn()
        self.assertEqual(st.server.state, "stopped")
        # the Start button itself is never skipped
        with mock.patch.object(S, "_popen", return_value=FakeProc()), mock.patch.object(S, "run_sweep"):
            self.assertTrue(S.handle(st, {"action": "start", "server": "main"})["ok"])
        self.assertEqual(st.server.state, "running")


class FinalPassDash(unittest.TestCase):
    """The same review's findings in dashboard.py, without HTTP (the HTTP side is in test_container_http.py)."""

    def setUp(self):
        harness.start()
        self._was = D.CONTAINER
        D.CONTAINER = "docker"
        self.addCleanup(setattr, D, "CONTAINER", self._was)

    def test_first_look_and_internet_rule(self):
        inst = D.INSTANCES["main"]
        meta = dict(inst.meta)
        self.addCleanup(setattr, inst, "meta", meta)
        inst.meta = dict(meta, reviewed=False)
        self.assertTrue(D.first_look_done(inst))           # the container started the server long ago
        self.assertTrue(D.user_remote_ok({}))              # no home network: every account is an internet one
        D.CONTAINER = ""
        self.assertFalse(D.first_look_done(inst))
        self.assertFalse(D.user_remote_ok({}))
        self.assertTrue(D.user_remote_ok({"remote": True}))
        inst.meta = dict(meta, reviewed=True)
        self.assertTrue(D.first_look_done(inst))

    def net(self, **kw):
        cfg = {"General": {"Port": 30814, "Private": True}}
        with mock.patch.object(D, "lan_ip", return_value="172.17.0.2"), \
                mock.patch.object(D, "public_ip", return_value="198.51.100.7"), \
                mock.patch.object(D, "listening", return_value=(True, True)), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D, "control", side_effect=AssertionError("control")):
            return D.network_check(cfg, {"state": "running"}, False)

    def test_network_check_never_shows_the_containers_own_address(self):
        r = self.net()
        self.assertEqual(r["lan_ip"], "")
        self.assertNotIn("172.17.0.2", json.dumps(r))
        self.assertNotIn("Reachable on your home network", [c["name"] for c in r["checks"]])
        self.assertEqual(r["tips"], [D.CONTAINER_PORT_TIP % 30814])
        self.assertNotIn("router", " ".join(r["tips"]))
        D.CONTAINER = ""                                    # a normal install: as before
        with mock.patch.object(D, "IS_WIN", True):
            r = self.net()
        self.assertEqual(r["lan_ip"], "172.17.0.2")
        self.assertIn("Reachable on your home network", [c["name"] for c in r["checks"]])
        self.assertIn("on your router to 172.17.0.2", r["tips"][0])

    def doctor(self):
        with mock.patch.object(D, "lan_ip", return_value="172.17.0.2"), \
                mock.patch.object(D, "public_ip", return_value="198.51.100.7"), \
                mock.patch.object(D, "tcp_open", return_value=False), \
                mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}):
            return D.connection_doctor("")["findings"]

    def test_cant_join_advice_fits_docker(self):
        f = {x["title"]: x["text"] for x in self.doctor()}
        self.assertEqual(f["The address to give friends"], "198.51.100.7:30814.")
        self.assertEqual(f["Port forwarding not confirmed"], D.CONTAINER_PORT_TIP % 30814)
        self.assertNotIn("172.17.0.2", json.dumps(f))
        D.CONTAINER = ""
        f = {x["title"]: x["text"] for x in self.doctor()}
        self.assertIn("Friends at your home use 172.17.0.2:30814 instead.", f["The address to give friends"])
        self.assertIn("on your router to 172.17.0.2", f["Port forwarding not confirmed"])

    def test_health_report_advice_fits_docker(self):
        cfg = D.APP.read_config_text().replace("Private = true", "Private = false")

        def report():
            with mock.patch.object(D, "lan_ip", return_value="172.17.0.2"), \
                    mock.patch.object(D, "public_ip", return_value="198.51.100.7"), \
                    mock.patch.object(D, "internet_ok", return_value=True), \
                    mock.patch.object(D, "beammp_backend_ok", return_value=True), \
                    mock.patch.object(D, "listening", return_value=(True, True)), \
                    mock.patch.object(D, "tcp_open", return_value=False), \
                    mock.patch.object(D, "server_list_lookup", return_value={"listed": False}), \
                    mock.patch.object(D.APP, "read_config_text", return_value=cfg), \
                    mock.patch.object(D.ServerManager, "status", lambda self: {"state": "running", "pid": 1, "uptime": 1, "restarts": 0}):
                return json.dumps(D.health_report(deep=True))
        text = report()
        self.assertIn(D.CONTAINER_LIST_TIP % 30814, text)
        self.assertNotIn("172.17.0.2", text)
        D.CONTAINER = ""
        self.assertIn("Check the port forward (TCP and UDP 30814 to 172.17.0.2)", report())

    def test_authkey_note_says_what_really_happens(self):
        # 13.1.20 and: a server that is off on purpose (or kept crashing) is not started by a new key
        self.assertEqual(D.authkey_note(False, True, True), "AuthKey saved. The server is starting.")
        self.assertEqual(D.authkey_note(False, True, False), "AuthKey saved. Start the server on the Overview page.")
        self.assertEqual(D.authkey_note(True, True, False), "AuthKey saved. The server was restarted.")
        self.assertEqual(D.authkey_note(False, False, False), "AuthKey removed.")
        D.CONTAINER = ""
        self.assertEqual(D.authkey_note(False, True, False), "AuthKey saved encrypted. The server was restarted.")

    def test_ui_has_no_home_network_parts_in_docker(self):
        src = lambda n: open(os.path.join(ROOT, "dashboard", "ui", "src", n), encoding="utf-8").read()
        cards = src("settings-cards.jsx")
        for pat in (r"!S\(\)\.SESSION\.container && <label[^\n]*> From the internet</label>\}",
                    r"u\.totp && !S\(\)\.SESSION\.container && <button[^\n]*Reset two-step",
                    r"!S\(\)\.SESSION\.container && <label[^\n]*id=\"iv_remote\"",
                    r"!S\(\)\.SESSION\.container && <details[^\n]*Or add an account yourself",
                    r"remote: S\(\)\.SESSION\.container \? true : chk\(\"iv_remote\"\)",
                    r"d\.lan_url && <>On your network: "):
            self.assertRegex(cards, pat)
        self.assertIn('{d.lan_ip && <Stat label="Home network address"', src("health.jsx"))
        self.assertIn('{d.lan_ip && <><Ip>{d.lan_ip + ":" + d.port}</Ip>', src("app.jsx"))
        self.assertIn('SESSION && SESSION.container ? "" : `<button class="btn sm" data-v="lan">Same Wi-Fi</button>`', src("legacy.js"))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import i18n
        text = ("In the Docker version everyone logs in over the internet, so every account needs two-step login. "
                "They set it up when they open the invite link. If someone loses their phone, delete the account "
                "and invite them again.")
        self.assertIn(text, i18n.keys)
        with open(os.path.join(ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
            self.assertIn(text, f.read())                  # the page was rebuilt


class FinalPassFiles(unittest.TestCase):
    """The same review's findings in the compose file, the image workflow and the README."""

    def test_compose_takes_the_reset_and_the_version_from_env(self):
        """EASY_RESET_LOGIN was the literal "0" in the compose file, so the README's "set EASY_RESET_LOGIN=1" did
        nothing for a Compose user who put it in .env."""
        c = _read("docker", "docker-compose.yml")
        self.assertIn('      EASY_RESET_LOGIN: "${EASY_RESET_LOGIN:-0}"\n', c)
        self.assertIn('      BEAMMP_SERVER_VERSION: "${BEAMMP_SERVER_VERSION:-latest}"\n', c)
        self.assertNotIn('EASY_RESET_LOGIN: "0"', c)
        # the defaults are the supervisor's own
        self.assertEqual(S.check_env({"SERVER_PORT": "30814"}, asset_file=os.path.join(HERE, "nope"))["version"], "latest")
        self.assertIn("docker compose up -d again", c)
        self.assertIn("single quotes", c)

    def test_readme_compose_steps(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            t = f.read().replace("\r\n", "\n")
        sec = t.split("\n### Docker and Pterodactyl\n", 1)[1].split("\n## ", 1)[0]
        for need in ("EASY_OWNER_PASSWORD='a-password-of-at-least-12-characters'", "single quotes", "has a `$` in it",
                     "run `docker compose up -d` again", "`docker compose restart` keeps the old ones",
                     "add the line `EASY_RESET_LOGIN=1` to `.env`", "Every remembered device is logged out",
                     "downloads that version at its next start", "**BeamMP server version**",
                     "made with an invite link", "delete the account and invite them again",
                     "`EasyServerStats` files by hand", "credits, cars, titles, challenge progress",
                     "is not changed by an import"):          # 1.22: the export carries the game data and events
            self.assertIn(need, sec)
        self.assertIn("BeamMP server version", {v["name"] for v in load_egg()["variables"]})
        self.assertIn("downloaded at the next start", {v["env_variable"]: v for v in load_egg()["variables"]}
                      ["BEAMMP_SERVER_VERSION"]["description"])

    def manifest_script(self):
        y = _read(".github", "workflows", "docker.yml")
        step = workflow_steps(workflow_jobs(y)["manifest"])[0]
        body = step.split("run: |\n", 1)[1]
        return textwrap.dedent(body)

    def test_latest_tag_only_moves_forward(self):
        s = self.manifest_script()
        self.assertIn('git ls-remote --tags --refs "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"', s)
        self.assertIn('tags=(-t "$img:$v")', s)
        self.assertIn('then tags+=(-t "$img:latest"); fi', s)
        self.assertIn('then tags+=(-t "$img:${v%.*}"); fi', s)
        self.assertIn('docker buildx imagetools create "${tags[@]}" "$img:$v-amd64" "$img:$v-arm64"', s)
        self.assertNotRegex(s, r'create[^\n]*-t "\$img:latest"')       # never unconditionally
        self.assertIn("exit 1", s)                                      # no tag list = no publish, not a guess

    @unittest.skipIf(IS_WIN or not shutil.which("bash"), "the workflow step runs in bash on Linux")
    def test_latest_tag_script_runs(self):
        tmp = tempfile.mkdtemp(prefix="es-wf-")
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = os.path.join(tmp, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "git"), "w", newline="\n") as f:
            f.write('#!/bin/sh\n[ -n "$FAKE_GIT_FAIL" ] && exit 128\nfor t in $FAKE_TAGS; do printf "abc123\\trefs/tags/%s\\n" "$t"; done\n')
        with open(os.path.join(fake, "docker"), "w", newline="\n") as f:
            f.write('#!/bin/sh\nif [ "$1" = login ]; then cat > /dev/null; exit 0; fi\necho "$@" >> "%s/calls"\n' % tmp)
        for n in ("git", "docker"):
            os.chmod(os.path.join(fake, n), 0o755)
        img = IMAGE_REPO

        def run(ref, tags, fail=""):
            calls = os.path.join(tmp, "calls")
            if os.path.exists(calls):
                os.remove(calls)
            env = {"PATH": fake + ":/usr/bin:/bin", "GITHUB_REF_NAME": ref, "GH_TOKEN": "t", "GITHUB_ACTOR": "a",
                   "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r", "FAKE_TAGS": tags,
                   "FAKE_GIT_FAIL": fail}
            r = subprocess.run(["bash", "-e", "-c", self.manifest_script()], env=env, capture_output=True, text=True,
                               timeout=60)
            made = open(calls).read().split() if os.path.exists(calls) else []
            return r.returncode, sorted(x.split(":")[-1] for x in made if x.startswith(img + ":") and "-a" not in x)
        # the newest version gets all three tags
        self.assertEqual(run("v1.21.0", "v1.19.0 v1.20.0 v1.20.1 v1.21.0 v1.21.0-beta v1.9.9"), (0, ["1.21", "1.21.0", "latest"]))
        self.assertEqual(run("v1.20.0", "v1.20.0"), (0, ["1.20", "1.20.0", "latest"]))
        self.assertEqual(run("v1.10.0", "v1.9.0 v1.10.0"), (0, ["1.10", "1.10.0", "latest"]))      # 1.10 is after 1.9
        # a fix for an older line, tagged later: its own tags only, "latest" stays where it is
        self.assertEqual(run("v1.20.2", "v1.20.0 v1.20.1 v1.20.2 v1.21.0"), (0, ["1.20", "1.20.2"]))
        # an older patch of the same line: not even "X.Y"
        self.assertEqual(run("v1.20.1", "v1.20.1 v1.20.2 v1.21.0"), (0, ["1.20.1"]))
        # the tag list can't be read: nothing is published
        self.assertEqual(run("v1.21.0", "", fail="1"), (1, []))
        self.assertEqual(run("v1.21.0", "v1.20.0"), (1, []))


# ---------------------------------------------------------------- 1.24.0 owner password hashing
class OwnerPasswordSwap(Base):
    """set-secret with expect_sha256 (the dashboard's one-time move of a plain owner password to a hash): written only
    while the store still holds the value the dashboard read, then read back from the file. MODS_PASSWORD only."""
    OLD = "made-up-plain-pw-1"
    NEW = "pbkdf2-sha256$600000$" + "ab" * 16 + "$" + "cd" * 32      # a made-up hash

    def setUp(self):
        super().setUp()
        self.st = self.state()
        self.assertTrue(S.handle(self.st, {"action": "set-secret", "name": "MODS_PASSWORD", "value": self.OLD})["ok"])
        self.sha = lambda v: __import__("hashlib").sha256(v.encode("utf-8")).hexdigest()

    def file(self):
        with open(self.st.secrets_file, "rb") as f:
            return f.read()

    def req(self, **kw):
        return S.handle(self.st, dict({"action": "set-secret", "name": "MODS_PASSWORD", "value": self.NEW}, **kw))

    def test_mismatch_writes_nothing(self):
        before = self.file()
        for expect in (self.sha("another-pw-1"), self.sha("")):
            self.assertEqual(self.req(expect_sha256=expect), {"ok": False, "msg": "changed"})
            self.assertEqual(self.file(), before)
            self.assertEqual(self.st.secrets, {"MODS_PASSWORD": self.OLD})
        for kw in ({"expect_sha256": "x" * 64}, {"expect_sha256": self.sha(self.OLD).upper()}, {"expect_sha256": 5},
                   {"name": "VT_API_KEY", "expect_sha256": self.sha("")}, {"value": "", "expect_sha256": self.sha(self.OLD)},
                   {"action": "unset-secret", "expect_sha256": self.sha(self.OLD)}):
            self.assertEqual(self.req(**kw), {"ok": False, "msg": "invalid value"}, kw)
            self.assertEqual(self.file(), before)

    def test_match_writes(self):
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": True, "msg": "saved"})
        self.assertEqual(S.load_secrets(self.state(prepare=False)), {"MODS_PASSWORD": self.NEW})

    def test_already_holds_this_value_is_saved(self):
        # 1.24.0 final pass: an earlier try was written but answered too late; the dashboard sends the same hash again
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": True, "msg": "saved"})
        before = self.file()
        self.assertEqual(self.req(expect_sha256=self.sha(self.OLD)), {"ok": True, "msg": "saved"})
        self.assertEqual(self.file(), before)
        self.assertEqual(self.req(value=self.NEW + "x", expect_sha256=self.sha(self.OLD)), {"ok": False, "msg": "changed"})
        self.assertEqual(self.st.secrets, {"MODS_PASSWORD": self.NEW})

    def test_read_back_differs_puts_the_old_value_back(self):
        for got in (b"", None, b"MODS_PASSWORD=" + __import__("base64").b64encode(b"other") + b"\n"):
            with mock.patch.object(S, "read_capped", return_value=got):
                r = self.req(expect_sha256=self.sha(self.OLD))
            self.assertEqual(r, {"ok": False, "msg": "saved, but reading it back gave something else"})
            self.assertEqual(self.st.secrets, {"MODS_PASSWORD": self.OLD})
            self.assertEqual(S.load_secrets(self.state(prepare=False)), {"MODS_PASSWORD": self.OLD})

    def test_other_names_are_not_read_back(self):
        with mock.patch.object(S, "read_capped", side_effect=AssertionError("no read-back")):
            self.assertEqual(S.handle(self.st, {"action": "set-secret", "name": "VT_API_KEY", "value": "made-up-vt"}),
                             {"ok": True, "msg": "saved"})


if __name__ == "__main__":
    unittest.main()
