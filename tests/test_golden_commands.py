"""Golden tests for the commands that start, stop, look at and update the game server (M1 step R0).

Cases C-1 to C-24: every program the dashboard starts for a server (the whole command line, the folder, the flags),
every question to the Linux root helper, in which order, and what the dashboard answers. The plain functions are asked
on the Windows, the Linux and the Docker branch on every host; only C-15w is for the Windows host (a file that is still
open can't be removed there).

Nothing is started: the programs, the download, the clock and the root helper are recorders (tests/golden.py).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (must be the first project import)
import io  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402
import unittest  # noqa: E402

import golden  # noqa: E402
from harness import D  # noqa: E402

G = golden.Group("commands", min_cases=25,
                 about="commands that start, stop, look at and update the game server, on Windows, Linux and Docker")

IN = "commands"
EXE_URL = "https://github.com/BeamMP/BeamMP-Server/"


# ----------------------------------------------------------------------------- helpers
class Clock:
    """One clock for D.time.time() and D.now(). It stands still but for the product's own sleeps, advance(), and a
    thousandth of a second per question (so "asked at the same moment" never happens, as on a real PC)."""

    def __init__(self, w):
        self.w = w
        self.reset()
        w.patch(D.time, "time", self._ask)
        w.patch(D, "now", lambda: int(self.peek()))

    def reset(self):
        self.at = float(golden.T0)
        self.w._slept = 0.0

    def peek(self):
        return self.at + self.w._slept

    def advance(self, seconds):
        self.at += seconds

    def _ask(self):
        self.at += 1 / 1024
        return self.peek()


class Tape(list):
    """One recorder list of the world that also writes into one common list of steps: so a case pins the ORDER of
    programs, sleeps, helper calls and downloads. look() adds what the product's state was at that moment."""

    def __init__(self, steps, make, look):
        super().__init__()
        self.steps, self.make, self.look = steps, make, look

    def append(self, x):
        super().append(x)
        self.steps.append(dict(self.make(x), **self.look()))


def is_look(argv):
    """The PowerShell question for the server processes (its whole text is pinned in C-10)."""
    return argv[:3] == ["powershell.exe", "-NoProfile", "-Command"] and "Get-CimInstance Win32_Process" in argv[-1]


def run_step(x):
    return {"step": "look at the processes"} if is_look(x["argv"]) else dict(x, step="run")


def server_row(pid, iid, cpu="0", mem="0"):
    """One running server as Windows tells it: the run config names the server."""
    cfg = "ServerConfig.run.toml" if iid == "main" else "ServerConfig.run.%s.toml" % iid
    return '%d|%s|%s|BeamMP-Server.exe|%s|"%s" --config="%s"' % (pid, cpu, mem, D.EXE, D.EXE, cfg)


def launcher_row(pid, iid):
    return ("%d|10|20|powershell.exe|C:\\Windows\\powershell.exe|powershell.exe -NoProfile -File "
            "C:\\Games\\EasyServer\\start-server.ps1 -Auto -Server %s" % (pid, iid))


FOREIGN_ROW = r'7000|1|2|BeamMP-Server.exe|D:\Old server\BeamMP-Server.exe|"D:\Old server\BeamMP-Server.exe"'


def flags(srv):
    """The server's own memory of a start or stop (App._monitor_one and the Overview read it)."""
    return {"expected_stop": srv.expected_stop, "restart_needed": srv.restart_needed, "started_at": srv.started_at,
            "launched_at": int(srv._launched) if srv._launched else 0}


def outcome(fn):
    """What fn() answers, or which error it lets out (the text only where the product wrote it)."""
    try:
        return {"answer": fn()}
    except ValueError as e:
        return {"raised": type(e).__name__, "text": str(e)}
    except OSError as e:
        return {"raised": type(e).__name__, "code": getattr(e, "code", None)}


class Windows:
    """The Windows branch with the REAL status, action, _win_start and process look-up; below them a made-up Windows:
    a list of process rows, a taskkill that takes rows away, a PowerShell start that is only written down."""

    def __init__(self, w):
        self.w, self.rows, self.steps, self.srv = w, [], [], None
        self.look_fails = None          # an error the process look-up raises
        self.kill_works = True
        w.windows()
        w.real_status()
        w.real_action()
        w.real_win_start()
        w.real_win_server_pids()
        self.clock = Clock(w)
        for kind, make in (("run", run_step), ("popen", lambda x: dict(x, step="popen")),
                           ("sleep", lambda s: {"step": "sleep", "seconds": s}),
                           ("tg_server_stopping", lambda sid: {"step": "stop the traffic game", "server": sid})):
            w.calls[kind] = Tape(self.steps, make, self._look)
        w.on_run(is_look, fn=self._processes)
        w.on_run(["taskkill"], fn=self._taskkill)
        w.on_popen(["powershell.exe"], pid=4300)

    def _look(self):
        return {"expected_stop": self.srv.expected_stop} if self.srv else {}

    def _processes(self, argv, kw):
        if self.look_fails:
            raise self.look_fails
        return {"stdout": "".join(r + "\n" for r in self.rows)}

    def _taskkill(self, argv, kw):
        if not self.kill_works:
            return {"returncode": 1, "stderr": "ERROR: Access is denied.\n"}
        pid = argv[argv.index("/PID") + 1]
        self.rows[:] = [r for r in self.rows if r.split("|")[0] != pid]
        return {"stdout": "SUCCESS\n"}

    def marker(self, iid, text):
        """The file in which the start script keeps its process number while it gets the server ready."""
        self.w.write(os.path.join(self.w.localappdata, "BeamMP-EasyServer", "starting." + iid), text)

    def fresh(self, iid, rows=(), markers=(), **meta):
        """A new situation: a new manager for this server, these processes, these start script marks."""
        folder = os.path.join(self.w.localappdata, "BeamMP-EasyServer")
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        for name, text in markers:
            self.marker(name, text)
        self.look_fails, self.kill_works = None, True
        self.rows[:] = rows
        self.forget()
        self.clock.reset()
        inst = self.w.inst(iid)
        inst.meta = meta
        inst._server = None
        self.srv = inst.server
        self.srv.restart_needed = True          # as after a changed setting: who clears it is part of the answer
        self.w.calls["win_apply_limits_later"].clear()
        del self.steps[:]
        return self.srv

    def forget(self):
        D._WIN_PIDS.clear()
        D._WIN_PIDS.update(t=0, data={}, launchers={})

    def limits(self):
        """Servers whose limits were asked for, after every thread of this case ended."""
        for t in threading.enumerate():
            if t is not threading.current_thread() and t not in self.w.old_threads:
                t.join(2)
        return list(self.w.calls["win_apply_limits_later"])

    def told(self, answer):
        """Everything one start, stop or restart did."""
        return {"answer": answer, "steps": list(self.steps), "server": flags(self.srv), "limits_for": self.limits()}


def linux(w, kind=None, answer=None):
    """The Linux (or Docker) branch with the real status and action; the root helper writes down what it was asked."""
    w.docker() if kind == "docker" else w.linux()
    w.real_status()
    w.real_action()
    steps = []
    none = dict
    w.calls["control"] = Tape(steps, lambda x: {"step": "control", "action": x[0], "with": x[1]}, none)
    w.calls["tg_server_stopping"] = Tape(steps, lambda sid: {"step": "stop the traffic game", "server": sid}, none)
    w.calls["run"] = Tape(steps, lambda x: dict(x, step="run"), none)
    w.calls["sleep"] = Tape(steps, lambda s: {"step": "sleep", "seconds": s}, none)

    def control(action, **kw):
        w.calls["control"].append([action, kw])
        return dict(answer) if answer is not None else {"ok": True, "msg": "helper says done"}
    w.patch(D, "control", control)
    return steps


def proc_files(w, files):
    """D.open answers these /proc files (a text, or an error to raise); every other file is the real one."""
    def opener(path, *a, **k):
        if isinstance(path, str) and path.startswith("/proc/"):
            text = files.get(path)
            if text is None:
                raise FileNotFoundError(2, "No such file or directory", path)
            return io.StringIO(text)
        return open(path, *a, **k)
    w.patch(D, "open", opener, create=True)


def program(text, at):
    """The shared game server program: this text, last changed `at` seconds after T0."""
    with open(D.EXE, "wb") as f:
        f.write(text.encode())
    os.utime(D.EXE, (golden.T0 + at, golden.T0 + at))


def program_now():
    if not os.path.exists(D.EXE):
        return None
    with open(D.EXE, "rb") as f:
        return f.read().decode()


# ----------------------------------------------------------------------------- Windows: start
@G.case("C-1")
def c1(w):
    """A start of the main server: the whole PowerShell command, the folder, the flags, what the manager remembers,
    and that the job limits are asked for only with limits. (_win_start does not clear restart_needed; action does.)"""
    win, out = Windows(w), {}
    for name, meta in (("no limits", {}), ("with limits", {"limits": {"cpu_cores": 2, "ram_mb": 4096}}),
                       ("empty limits", {"limits": {}})):
        srv = win.fresh("main", **meta)
        srv.expected_stop = True                # as after a stop
        out[name] = win.told(outcome(srv._win_start))
    srv = win.fresh("main", limits={"ram_mb": 4096})
    srv.expected_stop = True
    w.popen_rules.insert(0, (["powershell.exe"], {"pid": None, "raises": FileNotFoundError(2, "x"), "fn": None}))
    out["powershell is missing"] = win.told(outcome(srv._win_start))
    return out


@G.case("C-2")
def c2(w):
    """The same for extra servers: their own id and their own folder, whichever server is selected, also while
    another server runs."""
    win, out = Windows(w), {}
    srv = win.fresh("s2", limits={"cpu_cores": 1.5})
    out["s2, main is selected"] = win.told(outcome(srv._win_start))
    w.use("s2")
    srv = win.fresh("s4", rows=[server_row(4242, "main"), server_row(4243, "s2")])
    out["s4, s2 is selected, main and s2 run"] = win.told(outcome(srv._win_start))
    return out


@G.case("C-3")
def c3(w):
    """When a start is refused (it answers False and starts nothing) and when it is not."""
    win, out = Windows(w), {}
    own_exe = "4250|0|0|BeamMP-Server.exe|%s|BeamMP-Server.exe" % D.EXE
    for name, iid, rows, markers, ago in (
            ("main runs", "main", [server_row(4242, "main")], (), None),
            ("main runs without a run config", "main", [own_exe], (), None),
            ("s2 runs", "s2", [server_row(4243, "s2")], (), None),
            ("only s2 runs, start main", "main", [server_row(4243, "s2")], (), None),
            ("only main runs, start s2", "s2", [server_row(4242, "main")], (), None),
            ("a foreign server runs", "main", [FOREIGN_ROW], (), None),
            ("launched 14 s ago", "main", [], (), 14),
            ("launched 15 s ago", "main", [], (), 15),
            ("the start script works", "main", [launcher_row(900, "main")], [("main", "900\n")], None),
            ("the start script of s2 works", "s2", [launcher_row(901, "s2")], [("s2", " 901 ")], None),
            ("the start script of s2 works, start main", "main", [launcher_row(901, "s2")], [("s2", "901")], None),
            ("a mark of a script that is gone", "main", [], [("main", "900")], None),
            ("the mark names another script", "main", [launcher_row(902, "main")], [("main", "900")], None),
            ("a script without a mark", "main", [launcher_row(900, "main")], (), None),
            ("an empty mark", "main", [launcher_row(900, "main")], [("main", "")], None),
            ("a damaged mark", "main", [launcher_row(900, "main")], [("main", "abc")], None)):
        srv = win.fresh(iid, rows, markers)
        if ago is not None:
            srv._launched = win.clock.peek() - ago
        answer = outcome(srv._win_start)
        out[name] = {"answer": answer["answer"], "starts": [x["argv"][-2:] for x in win.steps if x["step"] == "popen"],
                     "server": flags(srv)}
    srv = win.fresh("main", [server_row(4242, "main")])
    win.look_fails = subprocess.TimeoutExpired(["powershell.exe"], 20)
    answer = outcome(srv._win_start)
    out["main runs, but Windows does not answer"] = {
        "answer": answer["answer"], "starts": [x["argv"][-2:] for x in win.steps if x["step"] == "popen"],
        "server": flags(srv)}
    return out


# ----------------------------------------------------------------------------- Windows: stop and restart
@G.case("C-4")
def c4(w):
    """A stop of a running server: a fresh look, the whole taskkill command, the pause, the traffic game, and only
    this server's process."""
    win, out = Windows(w), {}
    for iid, pid in (("main", 4242), ("s2", 4243)):
        srv = win.fresh(iid, [server_row(4242, "main"), server_row(4243, "s2"), FOREIGN_ROW], limits={"ram_mb": 2048})
        srv._launched = win.clock.peek() - 5            # it was started a moment ago: no "starting" after a stop
        before = srv.status()
        del win.steps[:]
        told = win.told(outcome(lambda: srv.action("stop")))
        win.forget()
        out["stop %s" % iid] = dict(told, before=before, after=srv.status(), left=[r.split("|")[0] for r in win.rows])
    # the look-up asks Windows again even when an answer is only a moment old
    srv = win.fresh("main", [])
    srv.status()
    win.rows[:] = [server_row(4299, "main")]
    del win.steps[:]
    out["started a moment after the last look"] = win.told(outcome(lambda: srv.action("stop")))
    srv = win.fresh("main", [server_row(4242, "main")])
    win.kill_works = False
    out["Windows refuses to end it"] = dict(win.told(outcome(lambda: srv.action("stop"))), after=srv.status())
    return out


@G.case("C-5")
def c5(w):
    """A stop while only the start script works (it is still checking the mods): the script is ended."""
    win, out = Windows(w), {}
    for name, iid, rows, markers in (
            ("main", "main", [launcher_row(900, "main")], [("main", "900")]),
            ("s2, the script of main works too", "s2", [launcher_row(900, "main"), launcher_row(901, "s2")],
             [("main", "900"), ("s2", "901")]),
            ("the server runs already: the server, not the script", "main",
             [launcher_row(900, "main"), server_row(4242, "main")], [("main", "900")]),
            ("a script without a mark stays", "main", [launcher_row(900, "main")], ())):
        srv = win.fresh(iid, rows, markers)
        told = win.told(outcome(lambda: srv.action("stop")))
        out[name] = dict(told, left=[r.split("|")[0] for r in win.rows])
    return out


@G.case("C-6")
def c6(w):
    """A stop when this server does not run: nothing is ended and there is no pause, but the traffic game stops."""
    win, out = Windows(w), {}
    for name, iid, rows, markers in (
            ("nothing runs", "main", [], ()),
            ("only s2 runs", "main", [server_row(4243, "s2")], ()),
            ("only a foreign server runs", "main", [FOREIGN_ROW], ()),
            ("only an old mark", "s2", [server_row(4242, "main")], [("s2", "901")])):
        srv = win.fresh(iid, rows, markers)
        told = win.told(outcome(lambda: srv.action("stop")))
        out[name] = dict(told, left=[r.split("|")[0] for r in win.rows])
    return out


@G.case("C-7")
def c7(w):
    """Restart and start through action(): the order of everything, and what the manager remembers at each step
    (expected_stop during a restart keeps the crash alert quiet)."""
    win, out = Windows(w), {}
    run_main, run_s2 = server_row(4242, "main"), server_row(4243, "s2")
    for name, iid, what, rows, kill in (
            ("restart main while it runs", "main", "restart", [run_main, run_s2], True),
            ("restart s2 while it runs", "s2", "restart", [run_main, run_s2], True),
            ("restart main while it is stopped", "main", "restart", [run_s2], True),
            ("restart main, Windows refuses to end it", "main", "restart", [run_main], False),
            ("start main while it is stopped", "main", "start", [run_s2], True),
            ("start main while it runs", "main", "start", [run_main], True)):
        srv = win.fresh(iid, rows, limits={"ram_mb": 2048} if iid == "s2" else {})
        srv.expected_stop = what == "start"
        win.kill_works = kill
        told = win.told(outcome(lambda: srv.action(what)))
        out[name] = dict(told, left=[r.split("|")[0] for r in win.rows])
    # a restart right after a start: the 15 seconds of the first start must not stop the second one
    srv = win.fresh("main", [])
    srv.action("start")
    win.clock.advance(5)
    win.rows[:] = [run_main]
    del win.steps[:]
    out["restart 5 s after a start"] = win.told(outcome(lambda: srv.action("restart")))
    # two starts at once: the second one is swallowed, and the answer is the same
    srv = win.fresh("main", [])
    first = win.told(outcome(lambda: srv.action("start")))
    del win.steps[:]
    out["start twice"] = {"first": first, "second": win.told(outcome(lambda: srv.action("start")))}
    return out


@G.case("C-8")
def c8(w):
    """Any other word is an error, on both systems, before anything is done or remembered."""
    words = ("bogus", "", None, "START", "stop ", "kill")
    win, out = Windows(w), {}
    srv = win.fresh("main", [server_row(4242, "main")])
    srv.expected_stop = True
    out["windows"] = {"words": [[x, outcome(lambda: srv.action(x))] for x in words], "steps": list(win.steps),
                      "server": flags(srv)}
    steps = linux(w)
    srv = w.inst("s2").server
    srv.expected_stop = srv.restart_needed = True
    out["linux"] = {"words": [[x, outcome(lambda: srv.action(x))] for x in words], "steps": steps,
                    "server": flags(srv)}
    return out


# ----------------------------------------------------------------------------- Windows: status and look-up
@G.case("C-9")
def c9(w):
    """The state on Windows: stopped, starting, running with its process number and uptime."""
    win, out = Windows(w), {}
    rows = [server_row(4242, "main"), server_row(4243, "s2"), launcher_row(903, "s3"), FOREIGN_ROW]
    win.fresh("main", rows, [("s3", "903"), ("s4", "904")])
    for iid in D.INSTANCES:
        w.inst(iid)._server = None
    out["four servers at once"] = {iid: i.server.status() for iid, i in D.INSTANCES.items()}

    # one server's life: start, the mod check, the server, a crash
    srv, life = win.fresh("main"), []

    def look(what, seconds=0):
        win.clock.advance(seconds)
        life.append({"moment": what, "status": srv.status(), "started_at": srv.started_at})
    look("before")
    srv.action("start")
    look("just started", 4)
    win.rows[:] = [launcher_row(900, "main")]
    win.marker("main", "900")
    look("the start script checks the mods", 60)
    win.rows[:] = [launcher_row(900, "main"), server_row(4242, "main")]
    look("the server is there", 30)
    look("100 s later", 100)
    look("a day later", 86400)
    win.rows[:] = []
    look("it is gone", 10)
    out["one server's life"] = life

    for ago in (14, 15):
        srv = win.fresh("main")
        srv._launched = win.clock.peek() - ago
        out["launched %d s ago" % ago] = srv.status()
    srv = win.fresh("main", [server_row(4242, "main")])
    srv.started_at = golden.T0 - 3600
    out["the dashboard knows the start"] = srv.status()
    srv = win.fresh("main", [server_row(4242, "main")])
    win.look_fails = OSError("no PowerShell")
    out["Windows does not answer"] = srv.status()
    return out


@G.case("C-10")
def c10(w):
    """The look-up itself: the exact PowerShell question, its time limit and flags, the 3 s memory, and nothing at
    all on Linux and Docker."""
    win, out = Windows(w), {}
    win.fresh("main", [server_row(4242, "main", "31250000", "209715200"), server_row(4243, "s2", "100", "4096"),
                       "4250|1|2|BeamMP-Server.exe|%s|BeamMP-Server.exe" % D.EXE, FOREIGN_ROW,
                       launcher_row(900, "main"), launcher_row(901, "main"), launcher_row(903, "s3")])
    runs = w.calls["run"]

    def ask(**kw):
        n = len(runs)
        data = D.win_server_pids(**kw)
        return {"servers": data, "asked Windows": len(runs) - n}
    out["first"] = ask()
    out["question"] = dict(runs[0])
    out["launchers"] = {k: sorted(v) for k, v in D._WIN_PIDS["launchers"].items()}
    win.rows[:] = [server_row(4999, "main")]
    win.clock.advance(2.5)
    out["2.5 s later"] = ask()
    out["2.5 s later, at most 2 s old"] = ask(max_age=2)
    out["at once, at most 0 s old"] = ask(max_age=0)
    win.clock.advance(3.5)
    win.rows[:] = []
    out["3.5 s later"] = ask()
    for name, e in (("no PowerShell", FileNotFoundError(2, "x")),
                    ("no answer in time", subprocess.TimeoutExpired(["powershell.exe"], 20))):
        win.fresh("main", [server_row(4242, "main")])
        win.look_fails = e
        out[name] = ask()
    win.fresh("main", [server_row(4242, "main")])
    w.linux()
    out["linux"] = ask()
    w.docker()
    out["docker"] = ask()
    return out


@G.case("C-11")
def c11(w):
    """How the process list is read: which row is which server, which row is a start script, what is left out. Each
    row alone, and all together (the first row of a server wins)."""
    exe = r"C:\Games\EasyServer\BeamMP-Server.exe"
    text = w.read_input(IN, "process-rows.txt")

    def parse(t):
        data, launchers = D._win_pid_rows(t, exe)
        return {"servers": data, "launchers": {k: sorted(v) for k, v in launchers.items()}}
    script = r"C:\x\start-server.ps1"
    lines = (None, "", "powershell.exe", script, "powershell -File " + script + " -Auto",
             "powershell -File " + script + " -Server s2", "powershell -File " + script + ' -server "Drift2"',
             "powershell -File " + script + " -Server 's3' -Auto", "powershell -File " + script + " -Server",
             "powershell -File " + script.upper() + " -SERVER S4", r"powershell -File C:\x\add-mods.ps1 -Server s2")
    return {"all": parse(text), "nothing": parse(""),
            "each": [[line, parse(line + "\n")] for line in text.split("\n") if line.strip()],
            "windows line ends": parse(text.replace("\n", "\r\n")) == parse(text),
            "launcher_server": [[x, D.launcher_server(x)] for x in lines]}


@G.case("C-12")
def c12(w):
    """CPU (in cores) and memory on Windows, from two looks."""
    win, out = Windows(w), {}

    def use(srv, name, cpu, mem, seconds=10, iid="main"):
        win.clock.advance(seconds)
        win.rows[:] = [server_row(4242, iid, cpu, mem), server_row(4999, "s4", "9", "9")] if cpu is not None else []
        out[name] = srv.usage()
    srv = win.fresh("main")
    use(srv, "first look", "100000000", "209715200")
    use(srv, "half a core", "150000000", "210763776")
    use(srv, "two and a quarter cores", "375000000", "1073741824")
    use(srv, "no work", "375000000", "1073741824")
    use(srv, "restarted: less CPU time than before", "20000000", "104857600")
    use(srv, "after the restart", "30000000", "0")
    use(srv, "Windows hides the numbers", "", "")
    use(srv, "numbers again, 20 s after the last ones", "50000000", "700000")
    use(srv, "not running", None, None)
    win.clock.advance(1)
    win.rows[:] = [server_row(4242, "main", "90000000", "209715200")]
    out["1 s later: the last look still counts"] = srv.usage()
    srv = win.fresh("s2")
    use(srv, "s2, first look", "100000000", "52428800", iid="s2")
    use(srv, "s2, a third of a core", "133333333", "52428800", iid="s2")
    return out


# ----------------------------------------------------------------------------- Windows: version and update
@G.case("C-13")
def c13(w):
    """The installed version on Windows: the program is asked with --version, once per file."""
    win, out = Windows(w), {}
    said = {"stdout": "", "stderr": ""}

    def version(argv, kw):
        if isinstance(said.get("raises"), Exception):
            raise said["raises"]
        return {"stdout": said["stdout"], "stderr": said["stderr"]}
    w.on_run([D.EXE], fn=version)
    asked = w.calls["run"]
    srv = win.fresh("main")
    if os.path.exists(D.EXE):
        os.remove(D.EXE)
    out["no program"] = [srv.installed_version(), len(asked)]
    n = 0
    for name, stdout, stderr, err in (
            ("plain", "BeamMP-Server v3.4.1\n", "", None),
            ("without v", "3.5.0", "", None),
            ("on the error output", "", "BeamMP-Server v3.6.2-rc1\n", None),
            ("the first number wins", "v3.4.1 (needs game 0.37.0)\n", "", None),
            ("two parts only", "BeamMP-Server v3.4\n", "", None),
            ("too far down", "x" * 4096 + " v3.4.1\n", "", None),
            ("says nothing", "", "", None),
            ("can't be started", "", "", OSError(193, "x")),
            ("hangs", "", "", subprocess.TimeoutExpired(["x"], 15))):
        said.update(stdout=stdout, stderr=stderr, raises=err)
        n += 60
        program("MZ" + name, n)
        before = len(asked)
        first = srv.installed_version()
        said.update(stdout="v9.9.9", stderr="", raises=None)
        out[name] = {"version": first, "again": srv.installed_version(), "programs started": len(asked) - before}
    out["command"] = dict(asked[0])
    before = len(asked)
    out["s2 asks for itself"] = [win.fresh("s2").installed_version(), len(asked) - before]
    return out


def updating(w, states):
    """ServerManager.update with a recorded download and recorded stops and starts. Each step also says what the
    program file holds at that moment: stop, swap, start."""
    w.windows()
    w.real_update()
    w.fake_status()
    w.record_actions()
    w.states.update(states)
    program("MZ old program", -86400)
    steps = []

    def look():
        return {"program": program_now(), "download there": os.path.exists(D.EXE + ".download")}
    w.calls["url"] = Tape(steps, lambda x: dict(x, step="download"), look)
    w.calls["action"] = Tape(steps, lambda x: {"step": x[1], "server": x[0]}, look)
    return steps


@G.case("C-14")
def c14(w):
    """The program update: the address, the sender's name, and only the RUNNING servers stop, then the file is
    swapped, then they start again, in the order of the dashboard's list."""
    run, out = {"state": "running", "pid": 1}, {}
    steps = updating(w, {"main": run, "s2": {"state": "starting"}, "s3": run})
    w.on_url(EXE_URL, body=b"MZ new program")

    def update(iid):
        del steps[:]
        program("MZ old program", -86400)
        got = outcome(w.inst(iid).server.update)
        return dict(got, steps=list(steps), program=program_now(), left=os.path.exists(D.EXE + ".download"))
    out["main and s3 run"] = update("main")
    w.states.clear()
    w.states.update(s4=run, s2=run)
    out["s2 and s4 run, asked through s4"] = update("s4")
    w.states.clear()
    out["nothing runs"] = update("main")
    w.states.update(main=run, s2=run)
    w.url_rules.insert(0, (EXE_URL, {"body": b"gone", "status": 404, "headers": None, "raises": None, "fn": None}))
    out["the download is missing"] = update("main")
    return out


NOT_PROGRAMS = (("a web page", b"<!DOCTYPE html><title>Sign in</title>"), ("nothing", b""), ("one letter", b"M"),
                ("small letters", b"mz new program"))


@G.case("C-15")
def c15(w):
    """A download that is no Windows program: the answer, the download is thrown away, no server stops, the program
    stays. os.remove is only written down here: C-15w shows what Windows really does."""
    removed, out = [], {}
    steps = updating(w, {"main": {"state": "running"}, "s2": {"state": "running"}})
    w.patch(D, "os", golden._Proxy(os, remove=removed.append))
    body = {}
    w.on_url(EXE_URL, fn=lambda url, req: golden.FakeResponse(url, body["is"]))
    for name, body["is"] in NOT_PROGRAMS:
        del steps[:], removed[:]
        got = outcome(w.inst("main").server.update)
        out[name] = dict(got, steps=[x["step"] for x in steps], removed=list(removed), program=program_now())
    return out


@G.case("C-15w", host="win", reason="Windows can't remove a file that is still open; Linux can")
def c15w(w):
    """The same on the real Windows: update() removes the download while it still reads it."""
    steps, out = updating(w, {"main": {"state": "running"}, "s2": {"state": "running"}}), {}
    w.on_url(EXE_URL, body=NOT_PROGRAMS[0][1])
    got = outcome(w.inst("main").server.update)
    out["a web page"] = dict(got, steps=[x["step"] for x in steps], program=program_now(),
                             left=os.path.exists(D.EXE + ".download"))
    return out


# ----------------------------------------------------------------------------- Linux
@G.case("C-16")
def c16(w):
    """Start, stop and restart on Linux and Docker: one question to the root helper, its answer is handed on, and the
    traffic game stops after a stop or restart (also when the helper said no)."""
    out = {}
    for kind, iids in (("linux", ("main", "s2")), ("docker", ("main",))):
        for name, answer in (("", None), (", the helper says no", {"ok": False, "msg": "timed out"})):
            steps = linux(w, kind, answer)
            for iid in iids:
                for what in ("start", "stop", "restart"):
                    w.inst(iid)._server = None
                    srv = w.inst(iid).server
                    srv.restart_needed, srv.expected_stop = True, what == "start"
                    del steps[:]
                    got = outcome(lambda: srv.action(what))
                    out["%s: %s %s%s" % (kind, what, iid, name)] = dict(got, steps=list(steps), server=flags(srv))
    return out


def show(active, sub, pid="0", restarts="0", mono="0", load="loaded"):
    return ("MainPID=%s\nNRestarts=%s\nActiveEnterTimestampMonotonic=%s\nLoadState=%s\nActiveState=%s\nSubState=%s\n"
            % (pid, restarts, mono, load, active, sub))


@G.case("C-17")
def c17(w):
    """The state on Linux: the systemctl command and how its answer is read (uptime from /proc/uptime)."""
    steps, out = linux(w), {}
    files = {"/proc/uptime": "500000.75 1900000.00\n"}
    proc_files(w, files)
    said = {}

    def systemctl(argv, kw):
        if isinstance(said["is"], Exception):
            raise said["is"]
        return {"stdout": said["is"], "returncode": 0}
    w.on_run(["systemctl", "show"], fn=systemctl)
    for name, text in (
            ("active", show("active", "running", "4242", "0", "499000250000")),
            ("active after two crashes", show("active", "running", "4250", "2", "499999000000")),
            ("active, started after the uptime was read", show("active", "running", "4242", "0", "500010000000")),
            ("inactive", show("inactive", "dead")),
            ("not installed", show("inactive", "dead", load="not-found")),
            ("failed", show("failed", "failed", "0", "5", "499000000000")),
            ("activating", show("activating", "start-pre", "4300", "0")),
            ("deactivating", show("deactivating", "stop-sigterm", "4242", "1", "499000000000")),
            ("crashed, waits for the next try", show("activating", "auto-restart", "0", "3")),
            ("a word it does not know", show("reloading", "reload", "4242", "0", "499000000000")),
            ("empty numbers", show("active", "running", "", "", "")),
            ("no answer", ""),
            ("noise", "Failed to connect to bus\nsome text\nActiveState=active\nSubState=running=odd\n"),
            ("no systemctl", FileNotFoundError(2, "x")),
            ("systemctl hangs", subprocess.TimeoutExpired(["systemctl"], 10))):
        said["is"] = text
        out[name] = w.inst("main").server.status()
    out["command for main"] = dict(steps[0])
    said["is"] = show("active", "running", "4243", "1", "400000000000")
    del steps[:]
    out["s2"] = {"status": w.inst("s2").server.status(), "command": steps[0]["argv"]}
    files.clear()
    out["no /proc/uptime"] = w.inst("main").server.status()
    return out


@G.case("C-18")
def c18(w):
    """CPU and memory on Linux: the systemctl command and how its answer is read."""
    steps, out = linux(w), {}
    clock, said = Clock(w), {}

    def systemctl(argv, kw):
        if isinstance(said["is"], Exception):
            raise said["is"]
        return {"stdout": said["is"]}
    w.on_run(["systemctl", "show"], fn=systemctl)

    def use(srv, name, text):
        clock.advance(10)
        said["is"] = text
        out[name] = srv.usage()
    srv = w.inst("main").server
    use(srv, "first look", "CPUUsageNSec=10000000000\nMemoryCurrent=209715200\n")
    use(srv, "half a core", "MemoryCurrent=314572800\nCPUUsageNSec=15000000000\n")
    use(srv, "restarted", "CPUUsageNSec=1000000000\nMemoryCurrent=104857600\n")
    use(srv, "one and a half cores", "CPUUsageNSec=16000000000\nMemoryCurrent=104857600\n")
    use(srv, "not running", "CPUUsageNSec=[not set]\nMemoryCurrent=[not set]\n")
    use(srv, "not running, old systemd", "CPUUsageNSec=18446744073709551615\nMemoryCurrent=18446744073709551615\n")
    use(srv, "no answer", "")
    use(srv, "no systemctl", FileNotFoundError(2, "x"))
    use(srv, "systemctl hangs", subprocess.TimeoutExpired(["systemctl"], 10))
    out["command for main"] = dict(steps[0])
    del steps[:]
    use(w.inst("s2").server, "s2, first look", "CPUUsageNSec=10000000000\nMemoryCurrent=52428800\n")
    out["command for s2"] = steps[0]["argv"]
    return out


@G.case("C-19")
def c19(w):
    """The program update on Linux and Docker: the root helper does it, whichever server asks. Nothing is downloaded,
    stopped or started by the dashboard."""
    out = {}
    w.real_update()
    for kind in ("linux", "docker"):
        for name, iid, answer in (("main", "main", {"ok": True, "msg": "updated", "version": "3.4.1"}),
                                  ("s2", "s2", {"ok": False, "msg": "no internet"})):
            steps = linux(w, kind, answer)
            program("ELF old program", 0)
            got = outcome(w.inst(iid).server.update)
            out["%s, %s" % (kind, name)] = dict(got, steps=list(steps), downloads=len(w.calls["url"]),
                                                 program=program_now())
    return out


@G.case("C-20")
def c20(w):
    """The installed version on Linux: read from the server's own log, never by running the program."""
    steps, out = linux(w), {}
    inst = w.inst("main")
    filler = "".join("[03/01/26 18:10:00.000] [INFO] filler line %06d, nothing to see here\n" % i for i in range(7000))
    start = "[03/01/26 18:02:11.123] [INFO] BeamMP-Server v3.4.1\n"

    def version(name, text, log_at=120, exe_at=60, inst=inst):
        program("ELF", exe_at)
        if text is None:
            if os.path.exists(inst.SERVER_LOG):
                os.remove(inst.SERVER_LOG)
        else:
            w.write(inst.SERVER_LOG, text)
            os.utime(inst.SERVER_LOG, (golden.T0 + log_at, golden.T0 + log_at))
        inst._server = None
        out[name] = inst.server.installed_version()
    one = w.read_input(IN, "log-one-start.txt")
    version("one start, chat lines that look like one", one)
    version("two starts in one log: the last one", w.read_input(IN, "log-two-starts.txt"))
    version("a plugin's line that looks like one", w.read_input(IN, "log-lua-line.txt"))
    version("no start line", w.read_input(IN, "log-no-start.txt"))
    version("windows line ends", one.replace("\n", "\r\n"))
    version("an empty log", "")
    version("no log", None)
    version("the log is older than the program", one, log_at=59)
    version("the log is as old as the program", one, log_at=60)
    version("long log, start line at the top", start + filler)
    version("long log, start line at the end", filler + start)
    version("long log, start line in the middle", filler[:100000] + "\n" + start + filler[100000:])
    version("s2 has its own log", one.replace("v3.4.1", "v3.2.0"), inst=w.inst("s2"))

    # the answer is kept until the log or the program gets a new time
    version("kept", one)
    w.write(inst.SERVER_LOG, one.replace("v3.4.1", "v3.9.9"))
    os.utime(inst.SERVER_LOG, (golden.T0 + 120, golden.T0 + 120))
    out["kept, same times"] = inst.server.installed_version()
    os.utime(inst.SERVER_LOG, (golden.T0 + 180, golden.T0 + 180))
    out["kept, newer log"] = inst.server.installed_version()
    program("ELF", 240)
    out["kept, newer program"] = inst.server.installed_version()
    os.remove(D.EXE)
    out["no program"] = inst.server.installed_version()
    out["programs started"] = list(steps)
    return out


class Page:
    """What post_servers_delete needs of a request."""

    def __init__(self, body):
        self.body, self.out = body, None

    def body_json(self, limit=0):
        return self.body

    def send(self, code, obj):
        self.out = [code, obj]

    def fail(self, code, msg):
        self.out = [code, {"error": msg}]


@G.case("C-21")
def c21(w):
    """Deleting a server on Linux: the root helper is asked (and removes the folder); the dashboard forgets the server
    only when the helper said yes."""
    out = {}

    def delete(name, body, answer=None):
        steps = linux(w, answer=answer)
        page = Page(body)
        D.Handler.post_servers_delete(page, {})
        out[name] = {"page": page.out, "steps": list(steps), "servers": list(D.INSTANCES),
                     "servers.json": [m["id"] for m in D.read_json(D.SERVERS_FILE, {})["servers"]],
                     "s2 folder": os.path.isdir(os.path.join(D.SERVERS_DIR, "s2"))}
    delete("wrong name", {"id": "s2", "confirm": "Golden three"})
    delete("no name", {"id": "s2"})
    delete("the main server", {"id": "main", "confirm": "Golden main"})
    delete("no such server", {"id": "s9", "confirm": "Golden two"})
    delete("the helper says no", {"id": "s2", "confirm": "Golden two"}, {"ok": False, "msg": "the folder is busy"})
    delete("the helper says no without a reason", {"id": "s2", "confirm": "Golden two"}, {"ok": False})
    delete("right name", {"id": "s2", "confirm": "  golden TWO "})
    delete("again", {"id": "s2", "confirm": "Golden two"})
    return out


# ----------------------------------------------------------------------------- Docker
@G.case("C-22")
def c22(w):
    """The state and the use of CPU and memory in Docker: from the supervisor's entry for this server."""
    linux(w, "docker")
    clock, entry, out = Clock(w), {}, {}
    w.fake("container_status", lambda iid: entry["is"] if iid == "main" else None)
    srv = w.inst("main").server
    t = golden.T0
    for name, e in (
            ("running", {"state": "running", "pid": 42, "started": t - 3600, "restarts": 1}),
            ("running, clock behind", {"state": "running", "pid": 42, "started": t + 60, "restarts": 0}),
            ("running without a start time", {"state": "running", "pid": 42}),
            ("stopped", {"state": "stopped", "pid": 42, "started": t - 3600, "restarts": 2}),
            ("starting", {"state": "starting", "pid": 43, "started": t - 5}),
            ("stopping", {"state": "stopping", "pid": 43, "started": t - 5}),
            ("restarting", {"state": "restarting", "pid": 0, "restarts": 4}),
            ("failed", {"state": "failed", "pid": 0, "restarts": 5}),
            ("a word it does not know", {"state": "Running", "pid": 42, "started": t - 3600}),
            ("no state", {"pid": 42, "restarts": 3}),
            ("odd numbers", {"state": "running", "pid": -5, "started": t - 60.5, "restarts": True}),
            ("texts for numbers", {"state": "running", "pid": "42", "started": str(t), "restarts": "1"}),
            ("an empty entry", {}),
            ("no entry", None)):
        entry["is"] = e
        out[name] = srv.status()
    entry["is"] = {"state": "running", "pid": 42}
    out["s2, the entry is main's"] = w.inst("s2").server.status()

    files = {}
    proc_files(w, files)

    def use(name, ticks, kb, e=None):
        clock.advance(10)
        entry["is"] = e if e is not None else {"state": "running", "pid": 42}
        files.clear()
        if ticks is not None:
            files["/proc/42/stat"] = ("42 (Beam) MP 1 2) S 1 42 42 0 -1 4194560 900 0 0 0 %d %d 0 0 20 0 8 0 77 1 2\n"
                                      % ticks)
            files["/proc/42/status"] = "Name:\tBeamMP-Server\nVmPeak:\t  999999 kB\nVmRSS:\t  %d kB\nThreads:\t8\n" % kb
        usage[name] = srv.usage()
    usage = out["usage"] = {}
    use("first look", (1000, 200), 204800)
    use("three quarters of a core", (1700, 250), 307200)
    use("the process is gone", None, 0)
    use("not running", (1800, 250), 307200, {"state": "stopped", "pid": 42})
    use("no process number", (1800, 250), 307200, {"state": "running"})
    return out


# ----------------------------------------------------------------------------- Windows: when something goes wrong
@G.case("C-23")
def c23(w):
    """The program update when a step of it breaks, with the real stops and starts: which servers are off at the end.
    (A failed swap leaves the stopped servers off. That is an old fault: recorded as it is.)"""
    win, out = Windows(w), {}
    w.real_update()
    pids, steps, breaks = {"main": 4242, "s2": 4243, "s4": 4245}, [], []
    names = {str(pid): iid for iid, pid in pids.items()}

    def do(step, error):
        steps.append(step)
        if step in breaks:
            raise error

    def download(url, req):
        do("download", OSError("made up"))
        return golden.FakeResponse(url, b"MZ new program")

    def taskkill(argv, kw):
        do("stop " + names[argv[argv.index("/PID") + 1]], FileNotFoundError(2, "x"))
        return win._taskkill(argv, kw)

    def start(argv, kw):
        iid = argv[argv.index("-Server") + 1]
        do("start " + iid, FileNotFoundError(2, "x"))
        win.rows.append(server_row(pids[iid], iid))
        return golden.FakePopen(w, argv, kw, 5001)

    def swap(src, dst):
        if dst == D.EXE:                                    # no other file belongs in the list of steps
            do("swap the program", PermissionError(13, "x"))
        os.replace(src, dst)
    w.run_rules[:] = [r for r in w.run_rules if r[0] != ["taskkill"]]       # ours instead of the ones of Windows
    w.popen_rules[:] = []
    w.on_run(["taskkill"], fn=taskkill)
    w.on_popen(["powershell.exe"], fn=start)
    w.on_url(EXE_URL, fn=download)
    w.patch(D, "os", golden._Proxy(os, replace=swap))

    def update(*broken):
        for iid in golden.SERVER_IDS:                       # main, s2 and s4 run, s3 is off
            win.fresh(iid, [server_row(pid, i) for i, pid in pids.items()])
        program("MZ old program", -86400)
        if os.path.exists(D.EXE + ".download"):
            os.remove(D.EXE + ".download")
        breaks[:] = broken
        del steps[:]
        got = outcome(w.inst("main").server.update)
        told = dict(got, steps=list(steps), program=program_now(), left=os.path.exists(D.EXE + ".download"),
                    servers={iid: flags(i.server) for iid, i in D.INSTANCES.items()})
        win.clock.advance(60)                               # (by now no start is on its way any more)
        told["a minute later"] = {iid: i.server.status()["state"] for iid, i in D.INSTANCES.items()}
        return told
    out["nothing breaks"] = update()
    out["the download breaks"] = update("download")
    out["the swap fails"] = update("swap the program")
    out["the stop of s2 breaks"] = update("stop s2")
    out["the start of s2 breaks"] = update("start s2")
    return out


@G.case("C-24")
def c24(w):
    """Start and restart through action() when PowerShell is missing: the error gets out, and what the manager remembers
    after it. (C-1 has the same for _win_start alone.)"""
    win, out = Windows(w), {}

    def no_powershell(argv, kw):
        raise FileNotFoundError(2, "x")
    w.popen_rules[:] = []
    w.on_popen(["powershell.exe"], fn=no_powershell)
    run_main, run_s2 = server_row(4242, "main"), server_row(4243, "s2")
    for name, iid, what, rows, look_works in (
            ("start main while it is stopped", "main", "start", [run_s2], True),
            ("start main while it runs", "main", "start", [run_main], True),
            ("restart main while it runs", "main", "restart", [run_main, run_s2], True),
            ("restart s2 while it runs", "s2", "restart", [run_main, run_s2], True),
            ("restart main while it is stopped", "main", "restart", [run_s2], True),
            # no PowerShell at all: the look-up gets no answer either
            ("start main, no look", "main", "start", [], False),
            ("restart main while it runs, no look", "main", "restart", [run_main], False)):
        srv = win.fresh(iid, rows, limits={"ram_mb": 2048})
        srv.expected_stop = what == "start"                 # as after a stop; a restart sets it itself
        win.look_fails = None if look_works else FileNotFoundError(2, "x")
        told = win.told(outcome(lambda: srv.action(what)))
        states = []
        for seconds in (4, 15):                             # a start that failed still counts as "starting" for 15 s
            win.clock.advance(seconds)
            states.append(srv.status()["state"])
        out[name] = dict(told, left=[r.split("|")[0] for r in win.rows], states_later=states)
    return out


class GoldenCommands(unittest.TestCase):
    def test_commands(self):
        golden.run_cases(self, G)


if __name__ == "__main__":
    unittest.main()
