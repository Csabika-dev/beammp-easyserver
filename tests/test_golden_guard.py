"""The golden tests' guard (M1 step R0): nobody changes a golden value quietly, and the frame itself works.

The five checks of golden-plan.md 3.5 on tests/golden/:
1. every golden file's canonical hash (json.dumps(json.load(f), sort_keys=True)) and case count is in SUMS.json;
2. every SUMS.json entry has a CHANGES.md line with the same group and hash;
3. every group a tests/test_golden_*.py file declares has a golden file with at least its min_cases cases;
4. no test file writes into tests/golden (a text search; only tests/golden_record.py writes there);
5. on the owner's PC: every golden file equals the one at the local tag m1-golden-base, unless CHANGES.md names the
   group after that tag (skipped when the tag is missing, as on GitHub).
And the frame's own checks, with a throw-away sample group in a temp folder OUTSIDE the repository (never recorded
into tests/golden): record and pass, a changed value fails, a missing or extra case fails, CR LF is fine, the
recorder's refusals, the host marks, norm(), and that world() puts everything back.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (first: see tests/testguard.py)
import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

import harness  # noqa: E402
import golden  # noqa: E402
import golden_record  # noqa: E402
from harness import D  # noqa: E402

HERE = golden.HERE
GD = golden.GOLDEN_DIR
TAG = "m1-golden-base"
WRITE_RE = re.compile(r""",\s*(?:mode\s*=\s*)?['"][wax]b?\+?['"]|write_text|write_bytes|json\.dump\(|"""
                      r"""os\.replace|os\.rename|shutil\.(?:move|rmtree)|os\.remove|os\.unlink|\.unlink\(|"""
                      r"""os\.makedirs|os\.mkdir|write_lf""")
COPY_RE = re.compile(r"shutil\.copy(?:2|file|tree|fileobj)?\(")
# what a line must name to point at the golden folder (a case writes its own files with w.write into w.dir)
GOLDEN_PLACES = ("GOLDEN_DIR", "tests/golden", "tests\\\\golden", "golden_path", "input_path", "golden_dir", '"golden"',
                 "'golden'")


def writes_golden(line):
    """The text search of check 4, for one line. The real fence is golden.py's audit hook, at run time."""
    if "golden_record" in line.lower():
        return True
    if not any(m in line for m in GOLDEN_PLACES):
        return False
    if WRITE_RE.search(line):
        return True
    m = COPY_RE.search(line)
    if not m:
        return False
    depth, rest = 0, line[m.end():]                 # a copy writes its second argument; the first is only read
    for i, ch in enumerate(rest):
        depth += (ch in "([{") - (ch in ")]}")
        if ch == "," and depth == 0:
            return any(p in rest[i:] for p in GOLDEN_PLACES)
    return False


def golden_files(folder=GD):
    if not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder) if f.endswith(".json") and f != "SUMS.json"
                  and os.path.isfile(os.path.join(folder, f)))


def sums(folder=GD):
    doc = golden.load_golden(os.path.join(folder, "SUMS.json"))
    return doc.get("files", []) if isinstance(doc, dict) else None


def changes_lines(text):
    return [m.groups() for m in (golden_record.CHANGES_RE.match(l) for l in text.replace("\r\n", "\n").split("\n")) if m]


def golden_test_files():
    return sorted(f for f in os.listdir(HERE) if f.startswith("test_golden_") and f.endswith(".py")
                  and f != "test_golden_guard.py")


def git_show(spec):
    """(ok, text) of git show <spec> in the work folder; ok False when git or the tag is missing."""
    try:
        out = subprocess.run(["git", "-C", golden.REPO, "show", spec], capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    if out.returncode != 0:
        return False, ""
    return True, out.stdout.decode("utf-8", "replace")


# ----------------------------------------------------------------------------- the five checks
class GoldenFiles(unittest.TestCase):
    def test_0_the_frame_is_where_the_builders_expect_it(self):
        self.assertEqual(os.path.normcase(os.path.abspath(golden.__file__)),
                         os.path.normcase(os.path.join(HERE, "golden.py")))
        self.assertFalse(os.path.exists(os.path.join(GD, "__init__.py")), "tests/golden must not be a package")
        self.assertIsInstance(sums(), list, "tests/golden/SUMS.json must hold {\"files\": [...]}")
        with open(os.path.join(GD, "CHANGES.md"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# Golden file changes"))

    def test_1_every_golden_file_is_in_sums_with_its_hash(self):
        entries = {e.get("file"): e for e in sums()}
        for f in golden_files():
            with self.subTest(file=f):
                self.assertIn(f, entries, "%s is not in SUMS.json: only tests/golden_record.py writes golden files" % f)
                sha = golden.canonical_sha256(os.path.join(GD, f))
                self.assertEqual(entries[f].get("sha256"), sha,
                                 "%s was changed by hand or by a stray write (its hash is not the recorded one)" % f)
                doc = golden.load_golden(os.path.join(GD, f))
                self.assertEqual(entries[f].get("cases"), len(doc.get("cases", {})))
        for f in entries:
            with self.subTest(entry=f):
                self.assertTrue(os.path.isfile(os.path.join(GD, f)), "SUMS.json names %s, which is missing" % f)

    def test_2_every_sums_entry_has_its_change_line(self):
        with open(os.path.join(GD, "CHANGES.md"), encoding="utf-8") as f:
            lines = changes_lines(f.read())
        for e in sums():
            with self.subTest(file=e.get("file")):
                self.assertIn((e.get("group"), e.get("file"), e.get("sha256")), lines,
                              "CHANGES.md has no line for %s with its hash" % e.get("file"))

    def test_3_each_group_keeps_at_least_its_r0_number_of_cases(self):
        seen = {}
        for f in golden_test_files():
            for name, least in golden_record.declared_groups(os.path.join(HERE, f)).items():
                with self.subTest(file=f, group=name):
                    self.assertNotIn(name, seen, "group %s is declared in %s and %s" % (name, seen.get(name), f))
                    seen[name] = f
                    self.assertIsInstance(least, int, "write min_cases as a plain number in %s" % f)
                    doc = golden.load_golden(os.path.join(GD, name + ".json"))
                    self.assertIsNotNone(doc, "group %s (%s) has no golden file yet: record it" % (name, f))
                    self.assertGreaterEqual(len(doc.get("cases", {})), least,
                                            "tests/golden/%s.json holds fewer cases than min_cases=%d" % (name, least))

    def test_4_no_test_file_writes_into_tests_golden(self):
        bad = []
        for f in sorted(os.listdir(HERE)):
            if not (f.startswith("test_") and f.endswith(".py")) or f == "test_golden_guard.py":
                continue
            with open(os.path.join(HERE, f), encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    if writes_golden(line):
                        bad.append("%s:%d: %s" % (f, n, line.strip()[:120]))
        self.assertEqual(bad, [], "tests only read golden files; only tests/golden_record.py writes them")

    def test_5_golden_files_equal_the_tag_unless_changes_names_them(self):
        ok, base_sums = git_show("%s:tests/golden/SUMS.json" % TAG)
        if not ok:
            self.skipTest("the local tag %s is missing (it is never pushed; GitHub's checkout has no tag)" % TAG)
        ok, base_changes = git_show("%s:tests/golden/CHANGES.md" % TAG)
        with open(os.path.join(GD, "CHANGES.md"), encoding="utf-8") as f:
            now = f.read().replace("\r\n", "\n").split("\n")
        old = set(base_changes.replace("\r\n", "\n").split("\n")) if ok else set()
        after = {m.group(2) for m in (golden_record.CHANGES_RE.match(l) for l in now if l not in old) if m}
        for f in golden_files():
            with self.subTest(file=f):
                ok, text = git_show("%s:tests/golden/%s" % (TAG, f))
                if f in after:
                    continue
                self.assertTrue(ok, "%s is new since %s and CHANGES.md names it nowhere after the tag" % (f, TAG))
                with open(os.path.join(GD, f), encoding="utf-8") as fh:
                    self.assertEqual(golden.canonical(json.load(fh)), golden.canonical(json.loads(text)),
                                     "%s differs from %s and CHANGES.md names it nowhere after the tag" % (f, TAG))


# ----------------------------------------------------------------------------- the frame, with a sample group
SAMPLE = golden.Group("sample", min_cases=3, about="throw-away sample group of test_golden_guard.py")
OTHER = "linux" if golden.HOST == "win" else "win"
SAMPLE_HOST = golden.Group("sample-host", min_cases=1, about="a case for the other host only")


@SAMPLE.case("S-1")
def _s1(w):
    inst = w.inst("s2")
    return {"config": inst.CONFIG, "exe": D.EXE, "port": inst.port(), "t": D.now(), "version": D.EASY_VERSION,
            "names": [i.name for i in D.INSTANCES.values()]}


@SAMPLE.case("S-2")
def _s2(w):
    w.on_run(["made-up-tool"], stdout="fine\n")
    r = D.subprocess.run(["made-up-tool", "--x"], capture_output=True, text=True, timeout=5)
    D.time.sleep(1.5)
    return {"out": r.stdout, "run": w.calls["run"], "sleep": w.calls["sleep"]}


@SAMPLE.case("S-3")
def _s3(w):
    return w.read_input("sample", "log.txt")


@SAMPLE_HOST.case("S-H", host=OTHER, reason="sample: only on the other host")
def _sh(w):
    return {"host": golden.HOST}


def _run_inner(group, golden_dir):
    class Inner(unittest.TestCase):
        def test_group(self):
            golden.run_cases(self, group, golden_dir=golden_dir)
    res = unittest.TestResult()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        Inner("test_group").run(res)
    return res, buf.getvalue()


def _messages(res):
    return "\n".join(t for _, t in res.failures + res.errors)


class Frame(unittest.TestCase):
    def setUp(self):
        self.gd = tempfile.mkdtemp(prefix="golden-sample-")
        self.addCleanup(shutil.rmtree, self.gd, True)
        self.assertFalse(golden_record._inside(self.gd, golden.REPO))
        os.makedirs(os.path.join(self.gd, "in", "sample"))
        with open(os.path.join(self.gd, "in", "sample", "log.txt"), "wb") as f:
            f.write(b"line one\r\nline two\r\n")            # a CR LF checkout: read back with LF

    def record(self, group=SAMPLE, why="sample: first recording"):
        return golden_record.record(group.name, why, golden_dir=self.gd, group=group)

    def path(self, name="sample.json"):
        return os.path.join(self.gd, name)

    def edit(self, fn):
        with open(self.path(), encoding="utf-8") as f:
            doc = json.load(f)
        fn(doc["cases"])
        with open(self.path(), "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=1, sort_keys=True)

    def test_record_then_the_test_passes(self):
        self.record()
        doc = golden.load_golden(self.path())
        self.assertEqual(sorted(doc["cases"]), ["S-1", "S-2", "S-3"])
        s1 = doc["cases"]["S-1"]
        self.assertEqual(s1["config"], "<SRV>/servers/s2/ServerConfig.toml")
        self.assertEqual(s1["version"], "<EASY_VERSION>")
        self.assertEqual(s1["t"], "@+0")
        self.assertEqual(s1["port"], 31000)
        self.assertEqual(s1["names"], ["Golden main", "Golden two", "Golden three", "Golden four"])
        self.assertEqual(doc["cases"]["S-2"]["sleep"], [1.5])
        self.assertEqual(doc["cases"]["S-3"], "line one\nline two\n")
        entry = sums(self.gd)[0]
        self.assertEqual((entry["file"], entry["cases"], entry["sha256"]),
                         ("sample.json", 3, golden.canonical_sha256(self.path())))
        with open(self.path("CHANGES.md"), encoding="utf-8") as f:
            self.assertIn(("sample", "sample.json", entry["sha256"]), changes_lines(f.read()))
        with open(self.path(), "rb") as f:
            self.assertNotIn(b"\r\n", f.read())
        res, _ = _run_inner(SAMPLE, self.gd)
        self.assertEqual((len(res.failures), len(res.errors)), (0, 0), _messages(res))
        self.assertEqual(self.record(), "group sample: no case changed, nothing written")

    def test_a_changed_value_fails_with_a_readable_message(self):
        self.record()
        self.edit(lambda c: c["S-1"].update(port=31001))
        res, _ = _run_inner(SAMPLE, self.gd)
        msg = _messages(res)
        self.assertEqual(len(res.failures), 1, msg)
        self.assertIn("golden case S-1 of group sample differs", msg)
        self.assertIn('- "port": 31001', msg)
        self.assertIn('+ "port": 31000', msg)
        self.assertIn("undo the step", msg)

    def test_a_case_without_golden_value_fails_and_is_not_recorded(self):
        self.record()
        self.edit(lambda c: c.pop("S-2"))
        with open(self.path(), "rb") as f:
            before = f.read()
        res, _ = _run_inner(SAMPLE, self.gd)
        msg = _messages(res)
        self.assertEqual(len(res.failures), 1, msg)
        self.assertIn("case S-2 ran but has no golden value", msg)
        self.assertIn("Tests never record", msg)
        with open(self.path(), "rb") as f:
            self.assertEqual(f.read(), before, "the test wrote the golden file")

    def test_a_golden_case_the_test_did_not_run_fails(self):
        self.record()
        self.edit(lambda c: c.update({"S-9": 1}))
        res, _ = _run_inner(SAMPLE, self.gd)
        msg = _messages(res)
        self.assertEqual(len(res.failures), 1, msg)
        self.assertIn("S-9 are in", msg)
        self.assertIn("A case not run fails", msg)

    def test_a_golden_file_with_cr_lf_is_the_same(self):
        self.record()
        with open(self.path(), "rb") as f:
            data = f.read()
        with open(self.path(), "wb") as f:
            f.write(data.replace(b"\n", b"\r\n"))
        self.assertEqual(golden.canonical_sha256(self.path()), sums(self.gd)[0]["sha256"])
        res, _ = _run_inner(SAMPLE, self.gd)
        self.assertEqual((len(res.failures), len(res.errors)), (0, 0), _messages(res))

    def test_the_recorder_refuses(self):
        def cli(*args):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = golden_record.main(list(args))
            return code, err.getvalue()
        code, err = cli("--why", "x y z", "--golden-dir", self.gd)
        self.assertEqual(code, 2)
        self.assertIn("name one group", err)
        code, err = cli("sample", "--golden-dir", self.gd)
        self.assertEqual(code, 2)
        self.assertIn("--why", err)
        code, err = cli("all", "--why", "everything", "--golden-dir", self.gd)
        self.assertEqual(code, 2)
        code, err = cli("sample", "--why", "a reason", "--golden-dir", os.path.join(golden.REPO, "docs"))
        self.assertEqual(code, 2)
        self.assertIn("inside the repository", err)
        code, err = cli("no-such-group", "--why", "a reason", "--golden-dir", self.gd)
        self.assertEqual(code, 2)
        self.assertIn("no tests/test_golden_*.py file declares", err)
        self.assertEqual(os.listdir(self.gd), ["in"], "a refused recording wrote something")

    def test_a_case_marked_for_the_other_host(self):
        res, out = _run_inner(SAMPLE_HOST, self.gd)
        self.assertEqual((len(res.failures), len(res.errors)), (0, 0), _messages(res))
        self.assertEqual([r for _, r in res.skipped], ["sample: only on the other host"])
        lines = [l for l in out.splitlines() if l.startswith("GOLDEN-PENDING ")]
        self.assertEqual(lines, ['GOLDEN-PENDING sample-host S-H {"host": "%s"}' % golden.HOST])
        with self.assertRaises(golden_record.Refused) as cm:
            self.record(SAMPLE_HOST)
        self.assertIn("marked for the other host", str(cm.exception))
        self.assertFalse(os.path.exists(self.path("sample-host.json")))

    def test_fewer_cases_than_min_cases_fails(self):
        small = golden.Group("sample-small", min_cases=2)
        small.case("X-1")(lambda w: 1)
        res, _ = _run_inner(small, self.gd)
        self.assertIn("fewer than its min_cases=2", _messages(res))
        with self.assertRaises(golden_record.Refused):
            golden_record.record("sample-small", "a reason", golden_dir=self.gd, group=small)

    def test_an_unknown_program_fails_the_case(self):
        g = golden.Group("sample-unknown", min_cases=1)

        @g.case("U-1")
        def u1(w):
            try:
                D.subprocess.run(["not-expected"], capture_output=True)
            except OSError:
                pass                                # the product caught it: the world still fails the case
            return 1
        with self.assertRaises(golden_record.Refused) as cm:
            golden_record.record("sample-unknown", "a reason", golden_dir=self.gd, group=g)
        self.assertIn("unknown command ['not-expected']", str(cm.exception))


    def run_case(self, fn, recorded):
        """The result of a test with one case that returns fn(w), against a golden value written by hand."""
        g = golden.Group("sample", min_cases=1)
        g.case("V-1")(fn)
        with open(self.path(), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"cases": {"V-1": recorded}}, f)
        return _run_inner(g, self.gd)[0]

    def test_a_changed_type_fails(self):
        self.assertTrue(self.run_case(lambda w: {"a": True, "b": 1}, {"a": True, "b": 1}).wasSuccessful())
        for now in ({"a": 1, "b": 1}, {"a": True, "b": 1.0}, {"a": True, "b": True}):
            self.assertEqual(len(self.run_case(lambda w: now, {"a": True, "b": 1}).failures), 1, now)
        g, box = golden.Group("sample", min_cases=1), [True]
        g.case("V-1")(lambda w: box[0])
        os.remove(self.path())
        self.record(g)
        box[0] = 1
        self.assertIn("changed V-1", self.record(g))

    def test_the_recorder_refuses_facts_of_this_pc(self):
        import socket
        import time
        leaks = {"day": lambda: time.strftime("%Y-%m-%d"), "stamp": lambda: "x-%s.zip" % time.strftime("%Y%m%d-%H%M"),
                 "ctime": time.ctime, "python": lambda: sys.version, "t": lambda: int(time.time()),
                 "ms": lambda: int(time.time() * 1000), "text": lambda: "at %d" % time.time()}
        if len(socket.gethostname()) >= 3 and socket.gethostname().lower() not in golden.PLAIN_USERS | {"localhost"}:
            leaks["host"] = socket.gethostname
        for key, fn in leaks.items():
            g = golden.Group("sample", min_cases=1)
            g.case("L-1")(lambda w: {key: fn()})
            with self.subTest(key=key), self.assertRaises(golden_record.Refused) as cm:
                self.record(g)
            self.assertIn("a fact of this PC", str(cm.exception))
            self.assertIn(repr(key), str(cm.exception))
        self.assertFalse(os.path.exists(self.path()))

    def test_a_refusal_in_a_case_of_the_other_host_stays_there(self):
        g = golden.Group("sample", min_cases=2)

        @g.case("R-1", host=OTHER)
        def r1(w):
            try:
                testguard.refuse("made-up refusal")
            except testguard.GuardRefused:
                return 1
        g.case("R-2")(lambda w: 2)
        with open(self.path(), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"cases": {"R-2": 2}}, f)
        res, out = _run_inner(g, self.gd)
        self.assertTrue(res.wasSuccessful(), _messages(res))
        self.assertIn("made-up refusal", out)

    def test_only_the_recorder_writes_under_tests_golden(self):
        p = os.path.join(GD, "never.json")
        for write in (lambda: open(p, "w"), lambda: os.open(p, os.O_CREAT | os.O_WRONLY), lambda: os.mkdir(p),
                      lambda: os.replace(self.gd, p), lambda: os.remove(os.path.join(GD, "SUMS.json"))):
            with self.assertRaises(golden.GoldenWrite):
                write()
        self.assertEqual(golden._FENCE["open"], 0)
        self.assertIsInstance(sums(), list)
        self.assertFalse(os.path.exists(p))

    def test_the_text_search_of_check_4(self):
        for line in ('open(os.path.join(golden.GOLDEN_DIR, "x.json"), "w")', "open(golden.golden_path(G), mode='wb')",
                     'shutil.copy(src, golden.golden_path(G))', "shutil.rmtree(GOLDEN_DIR)", "# see golden_record.py"):
            self.assertTrue(writes_golden(line), line)
        for line in ('shutil.copy(golden.input_path("files", "mod.zip"), dst)', 'open(golden.input_path("a", "b"), "rb")',
                     'shutil.copy(golden.input_path("files", "mod.zip"), os.path.join(w.dir, "a.zip"))',
                     'w.write(os.path.join(w.dir, "x"), w.read_input("a", "b"))', 'open(p, "w")'):
            self.assertFalse(writes_golden(line), line)


class WorldPutsBack(unittest.TestCase):
    def snapshot(self):
        app = D.APP
        main = D.SERVER_DIR
        files = {}
        for top, dirs, names in os.walk(main):
            if os.path.abspath(top).startswith(os.path.abspath(D.SERVERS_DIR)) or os.path.abspath(top).startswith(
                    os.path.abspath(D.ES_DIR)):
                continue
            for n in names:
                with open(os.path.join(top, n), "rb") as f:
                    files[os.path.relpath(os.path.join(top, n), main)] = f.read()
        kept = {}
        for p in (D.SERVERS_FILE, D.SETTINGS_FILE, D.NOTIF_FILE, D.STATE_FILE, D.EXE):
            kept[p] = open(p, "rb").read() if os.path.isfile(p) else None
        return {
            "instances": [(k, id(v)) for k, v in D.INSTANCES.items()],
            "selected": id(getattr(D._TL, "inst", None)), "selected_set": hasattr(D._TL, "inst"),
            "cache": dict(app.secrets.cache), "settings": json.dumps(app.settings.data, sort_keys=True),
            "settings_id": id(app.settings.data), "updates_id": id(app.updates), "items_id": id(app.notifier.items),
            "health": json.dumps(D.HEALTH_LAST, sort_keys=True, default=str), "pids": repr(D._WIN_PIDS),
            "versions": [(k, v._server.version_cache) for k, v in D.INSTANCES.items()
                         if getattr(v, "_server", None) is not None],
            "time": D.time, "now": D.now, "socket": D.socket, "tlsgen": D.tlsgen, "subprocess": D.subprocess, "shutil": D.shutil, "urllib": D.urllib,
            "is_win": D.IS_WIN, "container": D.CONTAINER,
            "sm": [D.ServerManager.__dict__[n] for n in ("status", "action", "_win_start", "update")],
            "fakes": [getattr(D, n) for n in ("tcp_open", "listening", "public_ip", "tg_server_stopping",
                                              "win_apply_limits_later", "container_status")],
            "environ": dict(os.environ), "servers": sorted(os.listdir(D.SERVERS_DIR)) if os.path.isdir(D.SERVERS_DIR) else None,
            "files": files, "kept": kept, "tree": golden._tree(main),
            "app": {k: (id(v), repr(v) if type(v) in (dict, list, set, int, float, bool, str) else "")
                    for k, v in vars(app).items()}, "damaged": list(D.DAMAGED_JSON), "log_seen": dict(D.LOG_SEEN),
        }

    def test_everything_is_put_back_even_after_a_failed_case(self):
        harness.start()
        golden.write_lf(os.path.join(D.DATA_DIR, "golden-sample.json"), "before\n")
        self.addCleanup(os.remove, os.path.join(D.DATA_DIR, "golden-sample.json"))
        before = self.snapshot()
        with self.assertRaises(ZeroDivisionError):
            with golden.world() as w:
                w.windows()
                w.real_status()
                w.record_actions()
                w.setting("upnp_on", True)
                w.secret("BEAMMP_AUTH_KEY", "made-up")
                D.HEALTH_LAST["x"] = 1
                D._WIN_PIDS["t"] = 99
                D.use_server("s3")
                os.environ["GOLDEN_SAMPLE"] = "1"
                D.INSTANCES["main"].server.version_cache = (1, "9.9.9")
                D.save_servers()
                golden.write_lf(os.path.join(D.DATA_DIR, "golden-sample.json"), "other\n")
                with open(D.EXE, "wb") as f:
                    f.write(b"MZ made-up")
                with open(os.path.join(D.SERVER_DIR, "Resources", "Server", "EasyServerStats", "bans.txt"), "w") as f:
                    f.write("made-up\n")
                os.makedirs(os.path.join(D.SERVERS_DIR, "s5", "Resources"))
                golden.write_lf(os.path.join(D.DATA_DIR, "made-up.json"), "{}\n")
                D.APP.last_use, D.APP.made_up = 5, 1
                D.APP.state["made-up"] = 1
                D.APP.fails["made-up"] = [1]
                D.DAMAGED_JSON.append(("a", "b"))
                1 / 0
        self.assertEqual(self.snapshot(), before)

    def test_inside_the_world(self):
        harness.start()
        with golden.world() as w:
            self.assertEqual(list(D.INSTANCES), ["main", "s2", "s3", "s4"])
            self.assertIs(D.I(), D.INSTANCES["main"])
            self.assertEqual(D.now(), golden.T0)
            self.assertEqual([D.INSTANCES[i].port() for i in D.INSTANCES], [30814, 31000, None, 31010])
            self.assertEqual(D.subprocess.CREATE_NEW_CONSOLE, 0x10)
            self.assertFalse(D.tcp_open("127.0.0.1", 30814))
            self.assertEqual(w.calls["tcp_open"], [["127.0.0.1", 30814]])
            self.assertEqual(D.shutil.disk_usage(D.SERVER_DIR).free, 300 * 1024 ** 3)
            D.time.sleep(40)
            self.assertEqual(w.calls["sleep"], [40])
            w.on_url("https://example.invalid/", body=b"MZ")
            with D.urllib.request.urlopen(D.urllib.request.Request("https://example.invalid/x"), timeout=5) as r:
                self.assertEqual(r.read(), b"MZ")
            self.assertEqual(os.environ["LOCALAPPDATA"], w.localappdata)
            self.assertEqual((D.APP.idle_since, D.APP.last_use), (golden.T0, 0))
            self.assertEqual(w.rel(os.path.join("Resources", "Server")), "Resources/Server")
            self.assertEqual(w.rel(D.INSTANCES["s2"].CONFIG, D.SERVER_DIR), "servers/s2/ServerConfig.toml")

    def test_the_clock_and_the_names_are_the_worlds(self):
        with golden.world() as w:
            T = D.time
            self.assertEqual(D.socket.gethostname(), golden.HOST_NAME)
            self.assertEqual(D.tlsgen.local_ips(), ["127.0.0.1", "192.168.1.50"])
            self.assertEqual(T.strftime("%Y-%m-%d %H:%M:%S %z %Z %%z"), "2026-01-01 00:00:00 +0000 UTC %z")
            self.assertEqual((T.ctime(), T.asctime()), ("Thu Jan  1 00:00:00 2026",) * 2)
            self.assertEqual(T.localtime()[:6], (2026, 1, 1, 0, 0, 0))
            self.assertEqual(T.localtime(86400 * 31)[:3], (1970, 2, 1))
            self.assertEqual(T.mktime(T.localtime()), golden.T0)
            self.assertEqual(T.mktime((2025, 13, 1, 0, 0, 0, 0, 0, -1)), golden.T0)
            self.assertEqual(T.mktime((2025, 12, 31, 24, 0, 0, 0, 0, -1)), golden.T0)
            w.t += 86400
            self.assertEqual(T.strftime("%d"), "02")

    def test_an_error_status_raises_as_urlopen_does(self):
        with golden.world() as w:
            w.on_url("https://example.invalid/", status=404, body=b"no", headers={"X-A": "b"})
            with self.assertRaises(D.urllib.error.HTTPError) as cm:
                D.urllib.request.urlopen("https://example.invalid/x", timeout=5)
            self.assertEqual((cm.exception.code, cm.exception.read(), cm.exception.headers["X-A"]), (404, b"no", "b"))
            cm.exception.close()

    def test_threads(self):
        import threading
        go, done = threading.Event(), []

        def old_thread():
            go.wait(5)
            D.time.sleep(0.01)
            done.append(1)
        harness.start()
        t = threading.Thread(target=old_thread)
        t.start()
        with golden.world() as w:
            go.set()
            t.join(5)
            new = threading.Thread(target=lambda: D.time.sleep(7))
            new.start()
            new.join(5)
            self.assertEqual((done, w.calls["sleep"]), ([1], [7]))
        stop = threading.Event()
        self.addCleanup(stop.set)
        with self.assertRaises(AssertionError) as cm:
            with golden.world():
                threading.Thread(target=stop.wait, args=(10,), name="made-up-thread", daemon=True).start()
        self.assertIn("made-up-thread", str(cm.exception))

    def test_a_thread_of_an_earlier_file_gets_the_real_functions(self):
        # (the "real" functions are made-up ones here: nothing is started, asked or opened)
        import threading
        import urllib.request
        from unittest import mock
        harness.start()
        real, got = [], []

        def stand_in(name):
            return lambda *a, **k: real.append([name, list(a), k]) or name
        url = "https://example.invalid/x"
        asks = (("run", lambda: D.subprocess.run(["made-up-tool"], timeout=5)),
                ("Popen", lambda: D.subprocess.Popen(["made-up-tool"])),
                ("check_output", lambda: D.subprocess.check_output(["made-up-tool"], text=True)),
                ("check_call", lambda: D.subprocess.check_call(["made-up-tool"])),
                ("urlopen", lambda: D.urllib.request.urlopen(url, timeout=5)),
                ("build_opener", lambda: D.urllib.request.build_opener("made-up-handler")),
                ("disk_usage", lambda: D.shutil.disk_usage("made-up-folder")),
                ("tcp_open", lambda: D.tcp_open("192.0.2.1", 80)),
                ("public_addr", lambda: D.public_addr("example.invalid")))
        go = threading.Event()

        def old_thread():
            go.wait(10)
            for name, ask in asks:
                try:
                    got.append(ask())
                except Exception as e:              # noqa: BLE001 - said in the comparison below
                    got.append("%s: %s" % (name, e))
        t = threading.Thread(target=old_thread)
        with contextlib.ExitStack() as es:
            es.callback(go.set)
            for mod, names in ((subprocess, ("run", "Popen", "check_output", "check_call")),
                               (urllib.request, ("urlopen", "build_opener")), (shutil, ("disk_usage",)),
                               (D, ("tcp_open", "public_addr"))):
                for n in names:
                    es.enter_context(mock.patch.object(mod, n, stand_in(n)))
            t.start()
            with golden.world() as w:               # (an unknown program or URL would fail it at its end)
                go.set()
                t.join(10)
                self.assertEqual(got, [name for name, _ in asks])
                self.assertEqual(dict(w.calls), {}, "a call of an old thread landed in the case")
                self.assertEqual(w.errors, [])
                # the case's own thread still gets the world's answers
                self.assertFalse(D.tcp_open("192.0.2.1", 80))
                self.assertEqual(w.calls["tcp_open"], [["192.0.2.1", 80]])
                self.assertEqual(len(real), len(asks))
        self.assertEqual(real[0], ["run", [["made-up-tool"]], {"timeout": 5}])
        self.assertEqual(real[4], ["urlopen", [url, None], {"timeout": 5}])
        self.assertEqual(real[5], ["build_opener", ["made-up-handler"], {}])

    def test_no_name_is_looked_up_in_the_internet(self):
        with golden.world() as w:
            self.assertEqual(D.public_addr("example.invalid"), "198.51.100.20")
            self.assertTrue(D.public_host("example.invalid"))          # (asks public_addr)
            self.assertEqual(w.calls["public_addr"], [["example.invalid"]] * 2)
            w.fake("public_addr", None)
            self.assertIsNone(D.public_addr("example.invalid"))

    def test_other_ways_out_are_refused(self):
        # (the hook is asked directly, with a made-up event: nothing is started and nothing is sent)
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for event, args in (("subprocess.Popen", ("x", ["x"], None, None)), ("os.system", ("x",)),
                                ("socket.connect", (s, ("192.0.2.1", 80))), ("socket.getaddrinfo", ("example.invalid", 80))):
                with self.subTest(event=event), self.assertRaises(AssertionError) as cm:
                    with golden.world():
                        try:
                            golden._audit(event, args)
                        except OSError:
                            pass                    # the product caught it: the world still fails the case
                self.assertIn("went past the world's fakes", str(cm.exception))
                golden._audit(event, args)          # no world: not this hook's business
            with golden.world():
                golden._audit("socket.connect", (s, ("127.0.0.1", 80)))


class Norm(unittest.TestCase):
    def real_roots(self):
        env = testguard.REAL_ENV or {}
        out = [env.get("USERPROFILE") or os.path.expanduser("~"), testguard._ORIG.get("tempdir") or tempfile.gettempdir(),
               tempfile.gettempdir(), golden.REPO, D.ES_DIR, D.DATA_DIR, D.SERVER_DIR, harness.TMP]
        return [r for r in out if r]

    def test_no_real_root_is_left(self):
        roots = self.real_roots()
        value = {"paths": [os.path.join(r, "made-up", "file.txt") for r in roots],
                 "slash": [r.replace("\\", "/") + "/x" for r in roots],
                 "text": "see %s and %s." % (roots[0], roots[-1]),
                 os.path.join(roots[1], "k"): 1}
        normed = golden.norm(value)
        texts = []

        def walk(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    texts.append(k)
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
            elif isinstance(v, str):
                texts.append(v)
        walk(normed)
        for r in roots:
            for form in {r, r.replace("\\", "/"), r.replace("\\", "\\\\")}:
                for t in texts:
                    self.assertNotIn(form.lower(), t.lower(), "a real root is left in: %s" % t)
        self.assertIn("<REPO>/made-up/file.txt", normed["paths"])
        self.assertIn("<SRV>/made-up/file.txt", normed["paths"])

    def test_different_product_paths_stay_different(self):
        paths = [D.EXE, D.SERVER_DIR, os.path.join(D.SERVERS_DIR, "s2"), os.path.join(D.SERVERS_DIR, "s3"),
                 os.path.join(D.SERVER_DIR, "ServerConfig.toml"), os.path.join(D.SERVERS_DIR, "s2", "ServerConfig.toml"),
                 os.path.join(D.ES_DIR, "start-server.ps1"), harness.TMP, os.path.join(harness.TMP, "x")]
        out = golden.norm(paths)
        self.assertEqual(len(set(out)), len(paths), out)
        self.assertEqual(out[0], "<EXE>")
        self.assertEqual(out[2], "<SRV>/servers/s2")

    def test_times_secrets_and_the_version(self):
        out = golden.norm({"t": golden.T0 + 60, "until": golden.T0 - 5, "port": 30814, "pid": 4242,
                           "csrf": "abc", "token": "", "name": "v" + D.EASY_VERSION, "other": D.EASY_VERSION + "1",
                           "size": golden.T0, "items": [{"created": golden.T0}]})
        self.assertEqual(out, {"t": "@+60", "until": "@-5", "port": 30814, "pid": 4242, "csrf": "<SECRET len=3>", "token": "",
                               "name": "v<EASY_VERSION>", "other": D.EASY_VERSION + "1", "size": golden.T0,
                               "items": [{"created": "@+0"}]})
        self.assertEqual(golden.norm([(1, 2), {3}]), [[1, 2], [3]])
        with self.assertRaises(TypeError):
            golden.norm(b"bytes")
        # a time far from T0 is still counted from T0, and a stored password or key is never hidden
        self.assertEqual(golden.norm({"until": golden.T0 + 365 * 86400}), {"until": "@+31536000"})
        keys = {"AuthKey": "made-up-key", "password": "made-up", "api_key": "x", "client_secret": "y"}
        self.assertEqual(golden.norm(keys), keys)
        self.assertNotEqual(golden.norm({"bot_token": "(set)"}), golden.norm({"bot_token": "made-up-token"}))
        with self.assertRaises(ValueError):
            golden.norm({1: "a", "1": "b"})
        self.assertEqual(golden.norm(sys.executable), "<PYTHON>")


if __name__ == "__main__":
    unittest.main()
