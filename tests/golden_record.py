"""Record ONE golden group: python tests/golden_record.py <group> --why "<reason>"

It runs the group's cases (the same functions the test runs, found in tests/test_golden_*.py) and writes
tests/golden/<group>.json, then tests/golden/SUMS.json (canonical hash and case count per file) and one line in
tests/golden/CHANGES.md (date, group, cases changed, the reason). Tests never write golden files; only this tool does.

Refuses: no group, no --why, a group that is in no test file (or in two), a group with a case marked for the other
host, a guard refusal or an unknown program/URL while a case ran, a value that holds a fact of this PC (today's date, a
time of the real clock, the computer or user name, the Python version), a golden folder inside the repository other than
tests/golden. There is no "record everything" switch, and no environment switch (the guard drops EASY_*).

    --golden-dir DIR   a golden folder OUTSIDE the repository (for a dry run or a throw-away sample group)
    --cases FILE       the Python file that holds the group (default: the tests/test_golden_*.py that names it);
                       a file outside tests/ needs --golden-dir outside the repository
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testguard  # noqa: E402,F401  (first project import: see tests/testguard.py)
import argparse  # noqa: E402
import ast  # noqa: E402
import datetime  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402

import golden  # noqa: E402

LOCK_WAIT = 30.0
CHANGES_HEAD = "# Golden file changes\n"
CHANGES_RE = re.compile(r"^- \S+ \| group (\S+) \| file (\S+\.json) \| sha256 ([0-9a-f]{64}) \|")


class Refused(Exception):
    """The tool refuses: nothing was written."""


def _inside(path, root):
    p, r = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def golden_files_declaring(name):
    """The tests/test_golden_*.py files that declare golden.Group("<name>", ...) (read as text, nothing imported).
    test_golden_guard.py is left out: its sample group is never recorded into the repository."""
    out = []
    for f in sorted(os.listdir(golden.HERE)):
        if not (f.startswith("test_golden_") and f.endswith(".py")) or f == "test_golden_guard.py":
            continue
        path = os.path.join(golden.HERE, f)
        if name in declared_groups(path):
            out.append(path)
    return out


def declared_groups(path):
    """{group name: min_cases} of every Group("<name>", <int>) / Group(name=..., min_cases=...) call in a file."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        fname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
        if fname != "Group":
            continue
        args = {}
        for i, a in enumerate(node.args[:2]):
            args[("name", "min_cases")[i]] = a
        for k in node.keywords:
            if k.arg in ("name", "min_cases"):
                args[k.arg] = k.value
        n, m = args.get("name"), args.get("min_cases")
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            found[n.value] = m.value if isinstance(m, ast.Constant) and isinstance(m.value, int) else None
    return found


def load_group(name, cases_file=None):
    if cases_file:
        files = [os.path.abspath(cases_file)]
    else:
        files = golden_files_declaring(name)
        if not files:
            raise Refused("no tests/test_golden_*.py file declares golden.Group(%r, ...)" % name)
        if len(files) > 1:
            raise Refused("group %s is declared in more than one file: %s" % (name, ", ".join(files)))
    path = files[0]
    mod_name = os.path.splitext(os.path.basename(path))[0]
    mod = sys.modules.get(mod_name)
    if mod is None or os.path.normcase(os.path.abspath(getattr(mod, "__file__", ""))) != os.path.normcase(path):
        spec = importlib.util.spec_from_file_location(mod_name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
    groups = [g for g in golden.find_groups(mod) if g.name == name]
    if len(groups) != 1:
        raise Refused("%s holds %d groups named %s (need exactly one)" % (path, len(groups), name))
    return groups[0], path


def _commit():
    """The work folder's commit (git show is the only git command the guard lets a test run start)."""
    try:
        out = subprocess.run(["git", "-C", golden.REPO, "show", "-s", "--format=%H", "HEAD"], capture_output=True,
                             text=True, timeout=20)
        sha = out.stdout.strip()
        return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


class _Lock:
    def __init__(self, folder):
        self.path = os.path.join(folder, ".lock")
        self.fd = None

    def __enter__(self):
        golden._FENCE["open"] += 1                  # only now may this process write under tests/golden
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            return self._take()
        except BaseException:
            golden._FENCE["open"] -= 1
            raise

    def _take(self):
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode())
                return self
            except FileExistsError:
                if time.monotonic() > end:
                    raise Refused("another recording holds %s for more than %d s. If no recording runs, delete that "
                                  "file by hand." % (self.path, LOCK_WAIT))
                time.sleep(0.2)

    def __exit__(self, *a):
        try:
            os.close(self.fd)
        finally:
            try:
                os.remove(self.path)
            except OSError:
                pass
            golden._FENCE["open"] -= 1
        return False


def _write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _check_folder(golden_dir, cases_file):
    if golden_dir is None:
        if cases_file and not _inside(cases_file, golden.HERE):
            raise Refused("--cases %s is outside tests/: give --golden-dir outside the repository" % cases_file)
        return golden.GOLDEN_DIR
    gd = os.path.abspath(golden_dir)
    if _inside(gd, golden.REPO) and os.path.normcase(gd) != os.path.normcase(golden.GOLDEN_DIR):
        raise Refused("--golden-dir %s is inside the repository: only tests/golden or a folder outside it" % gd)
    if os.path.normcase(gd) == os.path.normcase(golden.GOLDEN_DIR):
        return golden.GOLDEN_DIR
    return gd


def record(name, why, golden_dir=None, cases_file=None, group=None, out=None):
    """Record one group. Returns a short report text. Raises Refused (nothing written) when it refuses.
    group: a Group object instead of looking the name up (test_golden_guard.py's sample group)."""
    out = out or sys.stdout
    if not name or not isinstance(name, str):
        raise Refused("name one group (there is no 'record everything')")
    if not golden.NAME_RE.fullmatch(name) or name in ("all", "everything"):
        raise Refused("%r is not a group name (there is no 'record everything')" % name)
    if not why or not isinstance(why, str) or len(why.strip()) < 3:
        raise Refused('give the reason: --why "<reason>" (it goes into CHANGES.md)')
    why = " ".join(why.split())
    folder = _check_folder(golden_dir, cases_file)
    if group is None:
        group, _ = load_group(name, cases_file)
    elif group.name != name:
        raise Refused("the group object is %s, not %s" % (group.name, name))
    other = group.other_host_cases()
    if other:
        raise Refused("group %s has case(s) %s marked for the other host; this host is %s. They are recorded only "
                      "on their own host (keep win and linux cases in separate groups)." % (name, ", ".join(other), golden.HOST))
    if len(group.cases) < group.min_cases:
        raise Refused("group %s has %d cases, fewer than its min_cases=%d" % (name, len(group.cases), group.min_cases))
    testguard.report("before recording")
    values = {}
    for c in group.cases.values():
        try:
            values[c.id] = golden.compute(c, None if folder == golden.GOLDEN_DIR else folder, refuse_leaks=True)
            testguard.report("while case %s ran" % c.id)
        except Exception as e:                      # noqa: BLE001 - any failure: write nothing
            more = ""
            try:
                testguard.report("while case %s ran" % c.id)     # (takes the kept refusals, so they are said here)
            except testguard.GuardRefused as g:
                more = "\n%s" % g
            raise Refused("case %s failed, nothing was written: %s: %s%s" % (c.id, type(e).__name__, e, more))
    path = golden.golden_path(group, folder)
    doc = {"_about": group.about, "_recorded": {"from_commit": _commit(), "host": golden.HOST,
                                                 "tool": "tests/golden_record.py"}, "cases": values}
    with _Lock(folder):
        old = golden.load_golden(path)
        old_cases = old.get("cases", {}) if isinstance(old, dict) else {}
        new = [k for k in values if k not in old_cases]
        changed = [k for k in values if k in old_cases
                   and golden.canonical(old_cases[k]) != golden.canonical(values[k])]
        removed = [k for k in old_cases if k not in values]
        if old is not None and not (new or changed or removed):
            return "group %s: no case changed, nothing written" % name
        _write_text(path, json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        sha = golden.canonical_sha256(path)
        sums_path = os.path.join(folder, "SUMS.json")
        sums = golden.load_golden(sums_path) or {"files": []}
        files = [e for e in sums.get("files", []) if e.get("file") != group.file]
        files.append({"cases": len(values), "file": group.file, "group": name, "sha256": sha})
        files.sort(key=lambda e: e["file"])
        _write_text(sums_path, json.dumps({"files": files}, indent=1, sort_keys=True) + "\n")
        parts = []
        for label, ids in (("new", new), ("changed", changed), ("removed", removed)):
            if ids:
                parts.append("%s %s" % (label, ", ".join(ids)))
        line = "- %s | group %s | file %s | sha256 %s | %d cases | %s | why: %s\n" % (
            datetime.date.today().isoformat(), name, group.file, sha, len(values), "; ".join(parts), why)
        changes = os.path.join(folder, "CHANGES.md")
        if os.path.exists(changes):
            with open(changes, encoding="utf-8") as f:
                text = f.read().replace("\r\n", "\n")
        else:
            text = CHANGES_HEAD
        if not text.endswith("\n"):
            text += "\n"
        _write_text(changes, text + line)
    return "group %s: wrote %s (%d cases; %s)" % (name, path, len(values), "; ".join(parts))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="golden_record.py", description="Record ONE golden group (see the file's top).")
    ap.add_argument("group", nargs="?", help="the group name (the golden file name without .json)")
    ap.add_argument("--why", default="", help="the reason, written into CHANGES.md (required)")
    ap.add_argument("--golden-dir", default=None, help="a golden folder outside the repository")
    ap.add_argument("--cases", default=None, help="the Python file that holds the group")
    a = ap.parse_args(argv)
    try:
        if not a.group:
            raise Refused("name one group: python tests/golden_record.py <group> --why \"<reason>\" "
                          "(there is no 'record everything')")
        print(record(a.group, a.why, a.golden_dir, a.cases))
        return 0
    except Refused as e:
        print("golden_record.py refused: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
