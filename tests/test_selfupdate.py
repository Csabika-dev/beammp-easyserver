"""EasyServer updating itself (dashboard/selfupdate.py): which releases it accepts, the download and
ZIP checks, the Windows file swap with rollback, and the Linux root side.

Nothing here touches the network, a scheduled task, systemd or a running dashboard: GitHub is a
fake urlopen, and every update runs in a throw-away folder with a pretend dashboard and a pretend clock.
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import hashlib
import io
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import selfupdate as S  # noqa: E402

OLD, NEW = "1.17.0", "1.18.0"
GUARD = b"# the firewall task\n"
NOW = 1800000000


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def read(path):
    with open(path, "rb") as f:
        return f.read()


def snapshot(folder, skip=()):
    """{relative path: bytes} of every file below folder, except the folders in skip."""
    out = {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if os.path.join(root, d) not in skip]
        for f in files:
            p = os.path.join(root, f)
            out[os.path.relpath(p, folder).replace(os.sep, "/")] = read(p)
    return out


def dash_py(version, note=""):
    return '"""pretend dashboard"""\nEASY_VERSION = "%s"\n# test: %s\n' % (version, note or "ok")


def manifest(platform, version=NEW, **over):
    m = {"format": 1, "version": version, "platform": platform, "auto": True}
    if platform == "windows":
        m.update(python="%d.%d" % sys.version_info[:2], guard_sha256=hashlib.sha256(GUARD).hexdigest())
    m.update(over)
    return m


def release_files(platform, version=NEW, note="", **over):
    """What a release ZIP holds: the files a self-update installs, and some it must leave alone."""
    f = {"dashboard/dashboard.py": dash_py(version, note), "dashboard/selfupdate.py": "# new updater\n",
         "dashboard/webui.html": "<html>%s</html>" % version, "dashboard/whatsnew.json": "{}",
         "dashboard/lang/de.json": '{"v": "%s"}' % version, "dashboard/lang/pt-br.json": "{}",
         "dashboard/EasyServerStats/main.lua": "-- plugin %s\n" % version,
         "dashboard/lang/README.md": "not installed", "README.md": "not installed", "LICENSE": "GPL",
         S.MANIFEST: json.dumps(manifest(platform, version, **over))}
    if platform == "windows":
        f.update({"easyserver-common.ps1": "# common %s" % version, "start-server.ps1": "# start %s" % version,
                  "add-mods.ps1": "# mods %s" % version, "install.ps1": "# installer", "guard.ps1": GUARD,
                  "Update-BeamMP-Server.bat": "@echo off"})
    else:
        f.update({"install.sh": "#!/usr/bin/env bash\n%s\necho %s\n" % (S.SELFUPDATE_MARK, version),
                  "control.py": "# helper %s\n" % version, "Install BeamMP Server.desktop": "[Desktop Entry]"})
    return f


def make_zip(files, links=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            i = zipfile.ZipInfo("x")
            i.filename = i.orig_filename = name          # exactly this name, also a "\\" on Windows
            i.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(i, data)
        for name in links:
            i = zipfile.ZipInfo(name)
            i.external_attr = 0o120777 << 16
            z.writestr(i, "/etc/passwd")
    return buf.getvalue()


def release(platform="windows", version=NEW, body=b"zip", **over):
    """What api.github.com says about a release."""
    tag = "v" + version
    asset = {"name": S.ASSETS[platform], "size": len(body), "digest": "sha256:" + hashlib.sha256(body).hexdigest(),
             "browser_download_url": "https://github.com/Csabika-dev/beammp-easyserver/releases/download/%s/%s"
                                     % (tag, S.ASSETS[platform])}
    asset.update(over.pop("asset", {}))
    meta = {"tag_name": tag, "draft": False, "prerelease": False, "published_at": "2026-11-01T12:00:00Z",
            "assets": [{"name": "BeamMP-EasyServer-WakeHelper.zip", "size": 1, "digest": None,
                        "browser_download_url": "https://example.invalid/x"}, asset]}
    meta.update(over)
    return meta


class FakeNet:
    """Stands in for selfupdate.urlopen: {url: bytes or an exception}."""

    def __init__(self, pages=None):
        self.pages, self.seen = dict(pages or {}), []

    def __call__(self, req, timeout=0):
        self.seen.append(req)
        page = self.pages.get(req.full_url, OSError("no route to " + req.full_url))
        if isinstance(page, Exception):
            raise page
        return Response(page)


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def code_of(test, fn, *a, **kw):
    with test.assertRaises(S.UpdateError) as c:
        fn(*a, **kw)
    return c.exception.code


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es-selfupdate-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


# ----------------------------------------------------------------------------- which release is acceptable
class CheckRelease(unittest.TestCase):
    def code(self, meta, installed=OLD, platform="windows", **kw):
        return code_of(self, S.check_release, meta, installed, platform, **kw)

    def test_a_normal_stable_release_is_accepted(self):
        a = S.check_release(release(body=b"hello"), OLD, "windows")
        self.assertEqual((a["version"], a["tag"], a["name"], a["size"]), (NEW, "v" + NEW, S.ASSETS["windows"], 5))
        self.assertEqual(a["sha256"], hashlib.sha256(b"hello").hexdigest())
        self.assertEqual(a["url"], S.DOWNLOAD_BASE + "v1.18.0/BeamMP-EasyServer-Windows.zip")
        self.assertEqual(a["published"], 1793534400)
        self.assertEqual(S.check_release(release("linux"), OLD, "linux")["name"], S.ASSETS["linux"])

    def test_only_plain_version_tags(self):
        for tag in ("v1.18.0-experimental.1", "1.18.0", "v1.18", "v1.18.0.1", "v1.18.0\n", "rolling", None, 5):
            self.assertEqual(self.code(release(tag_name=tag)), "bad_tag", tag)

    def test_no_prerelease_no_draft(self):
        self.assertEqual(self.code(release(prerelease=True)), "prerelease")
        self.assertEqual(self.code(release(draft=True)), "draft")
        self.assertEqual(self.code(release(draft=None)), "draft", "a missing answer is not a no")

    def test_must_be_newer_than_what_is_installed(self):
        self.assertEqual(self.code(release(), installed=NEW), "not_newer")
        self.assertEqual(self.code(release(), installed="1.19.0"), "not_newer")
        self.assertEqual(self.code(release(), installed=None), "not_newer")
        self.assertEqual(self.code(release(version="1.9.9"), installed="1.10.0"), "not_newer", "compared as numbers")

    def test_the_checksum_must_be_there_and_well_formed(self):
        self.assertEqual(self.code(release(asset={"digest": None})), "no_digest")
        m = release()
        del m["assets"][1]["digest"]
        self.assertEqual(self.code(m), "no_digest")
        good = hashlib.sha256(b"zip").hexdigest()
        for bad in ("sha256:" + good.upper(), good, "sha512:" + good, "sha256:" + good[:-1], "sha256:" + good + "\n", 7):
            self.assertEqual(self.code(release(asset={"digest": bad})), "bad_digest", bad)

    def test_the_asset_must_have_the_exact_name(self):
        for name in ("BeamMP-EasyServer-Linux.zip", "beammp-easyserver-windows.zip", "BeamMP-EasyServer-Windows.zip.exe"):
            self.assertEqual(self.code(release(asset={"name": name})), "no_asset", name)
        self.assertEqual(self.code(release(assets=None)), "no_asset")
        m = release()
        m["assets"].append(dict(m["assets"][1]))
        self.assertEqual(self.code(m), "no_asset", "two files with the name: which one?")

    def test_size_limit(self):
        self.assertEqual(self.code(release(asset={"size": S.MAX_ZIP + 1})), "too_big")
        self.assertEqual(S.check_release(release(asset={"size": S.MAX_ZIP}), OLD, "windows")["size"], S.MAX_ZIP)
        for bad in (0, -1, "12", None, True, 1.5):
            self.assertEqual(self.code(release(asset={"size": bad})), "bad_size", bad)

    def test_the_download_must_be_on_the_official_releases_page(self):
        ok = release()["assets"][1]["browser_download_url"]
        for url in ("https://evil.example/BeamMP-EasyServer-Windows.zip",
                    ok.replace("https://", "http://"),
                    ok.replace("Csabika-dev", "someone-else"),
                    ok.replace("github.com", "github.com.evil.example"),
                    ok.replace("/v1.18.0/", "/v1.17.0/"),
                    ok.replace("/v1.18.0/", "/v1.18.0/../../../../evil/evil/releases/download/v1.18.0/"),
                    ok + "?x=1", None):
            self.assertEqual(self.code(release(asset={"browser_download_url": url})), "bad_url", url)

    def test_a_young_release_waits_two_days_unless_it_is_required(self):
        m, born = release(), 1793534400
        self.assertEqual(self.code(m, soak=S.SOAK, now=born + S.SOAK - 1), "soak")
        self.assertEqual(S.check_release(m, OLD, "windows", soak=S.SOAK, now=born + S.SOAK)["version"], NEW)
        # a required update (a security fix) doesn't wait
        self.assertEqual(S.check_release(m, OLD, "windows", soak=S.SOAK, now=born + 60, required=NEW)["version"], NEW)
        self.assertEqual(S.check_release(m, OLD, "windows", soak=S.SOAK, now=born + 60, required="1.19.0")["version"], NEW)
        self.assertEqual(self.code(m, soak=S.SOAK, now=born + 60, required=OLD), "soak", "an older requirement")
        self.assertEqual(self.code(release(published_at="yesterday"), soak=S.SOAK, now=born + 10 * S.SOAK), "soak",
                         "no readable date: not installed automatically")
        self.assertEqual(S.check_release(m, OLD, "windows", now=born + 60)["version"], NEW, "Install now doesn't wait")

    def test_a_requirement_that_is_not_a_plain_version_does_not_skip_the_wait(self):
        m, born = release(), 1793534400
        for junk in ("garbage", "1.x", "v1.18.0", "1.18", "1.18.0 ", "", 5, True, ["1.18.0"], ("1.18.0",),
                     {"version": NEW, "why": "security"}, {"version": "1.19.0"}, b"1.18.0", "\u0661.\u0661\u0668.\u0660"):
            self.assertEqual(self.code(m, soak=S.SOAK, now=born + 60, required=junk), "soak", repr(junk))
            self.assertEqual(S.check_release(m, OLD, "windows", soak=S.SOAK, now=born + S.SOAK, required=junk)["version"],
                             NEW, "after the wait it installs as usual")

    def test_versions_are_plain_ascii_digits(self):
        arabic = "\u0661.\u0661\u0668.\u0660"                      # reads as 1.18.0, but is not those bytes
        self.assertEqual(self.code(release(tag_name="v" + arabic)), "bad_tag")
        self.assertEqual(self.code(release(tag_name="v1.18.\uff10")), "bad_tag")
        self.assertFalse(S.newer(arabic, OLD))
        self.assertFalse(S.newer(NEW, "\u0661.\u0661\u0667.\u0660"))
        self.assertTrue(S.newer(NEW, OLD))
        for junk in (None, 5, "1.18", "1.18.0.1", " 1.18.0", "1.18.0\n"):
            self.assertFalse(S.newer(junk, OLD), junk)
            self.assertFalse(S.newer(NEW, junk), junk)
        self.assertIsNone(S.parse_boot("version=%s pid=1\n" % arabic))
        self.assertIsNone(S.parse_boot("version=1.18.0 pid=\u0661\n"))
        self.assertIsNone(S.VERSION_RE.fullmatch(arabic))
        self.assertIsNone(S.TAG_RE.fullmatch("v" + arabic))

    def test_garbage_is_refused_not_crashed_on(self):
        for junk in (None, [], "x", {}, {"tag_name": "v1.18.0"}):
            with self.assertRaises(S.UpdateError):
                S.check_release(junk, OLD, "windows")
        self.assertEqual(self.code(release(), platform="mac"), "bad_platform")


class FetchRelease(unittest.TestCase):
    def test_asks_the_official_project_over_https(self):
        net = FakeNet({S.API_URL: json.dumps(release()).encode()})
        with mock.patch.object(S, "urlopen", net):
            self.assertEqual(S.fetch_release()["tag_name"], "v" + NEW)
        self.assertEqual(net.seen[0].full_url, "https://api.github.com/repos/Csabika-dev/beammp-easyserver/releases/latest")
        self.assertEqual(net.seen[0].get_header("User-agent"), "BeamMP-EasyServer")

    def test_offline_and_nonsense(self):
        with mock.patch.object(S, "urlopen", FakeNet()):
            self.assertEqual(code_of(self, S.fetch_release), "network")
        for page in (b"<html>rate limited</html>", b"[1, 2]", b"\xff\xfe"):
            with mock.patch.object(S, "urlopen", FakeNet({S.API_URL: page})):
                self.assertEqual(code_of(self, S.fetch_release), "bad_release", page)
        with mock.patch.object(S, "MAX_META", 10), mock.patch.object(S, "urlopen", FakeNet({S.API_URL: b"{" + b" " * 20 + b"}"})):
            self.assertEqual(code_of(self, S.fetch_release), "bad_release")

    def test_a_redirect_may_not_leave_https(self):
        import urllib.request
        h, req = S._HttpsOnly(), urllib.request.Request("https://github.com/x")
        for bad in ("http://github.com/x", "ftp://x/y", "file:///etc/passwd"):
            with self.assertRaises(S.UpdateError) as c:
                h.redirect_request(req, None, 302, "Found", {}, bad)
            self.assertEqual(c.exception.code, "bad_redirect")
        self.assertEqual(h.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/a").full_url,
                         "https://objects.githubusercontent.com/a")


# ----------------------------------------------------------------------------- the download
class Download(Tmp):
    def asset(self, body, **over):
        a = S.check_release(release(body=body), OLD, "windows")
        a.update(over)
        return a

    def get(self, asset, served):
        with mock.patch.object(S, "urlopen", FakeNet({asset["url"]: served})):
            return S.download_verified(asset, self.path("stage"))

    def test_a_matching_download_is_kept(self):
        body = os.urandom(200000)
        p = self.get(self.asset(body), body)
        self.assertEqual(read(p), body)
        self.assertEqual(os.path.dirname(p), self.path("stage"))

    def test_wrong_bytes_are_thrown_away(self):
        body = b"A" * 5000
        with self.assertRaises(S.UpdateError) as c:
            self.get(self.asset(body), b"B" * 5000)
        self.assertEqual(c.exception.code, "bad_hash")
        self.assertEqual(os.listdir(self.path("stage")), [], "nothing left behind")

    def test_wrong_length_is_thrown_away(self):
        body = b"A" * 5000
        for served in (body + b"x", body[:-1], b"", body * 40):
            with self.assertRaises(S.UpdateError) as c:
                self.get(self.asset(body), served)
            self.assertEqual(c.exception.code, "bad_size")
            self.assertEqual(os.listdir(self.path("stage")), [])

    def test_a_broken_connection_leaves_nothing(self):
        a = self.asset(b"A" * 5000)
        with mock.patch.object(S, "urlopen", FakeNet()):
            self.assertEqual(code_of(self, S.download_verified, a, self.path("stage")), "network")
        self.assertEqual(os.listdir(self.path("stage")), [])

    def test_it_only_downloads_from_the_official_page(self):
        net = FakeNet()
        with mock.patch.object(S, "urlopen", net):
            self.assertEqual(code_of(self, S.download_verified, self.asset(b"x", url="https://evil.example/a.zip"), self.tmp), "bad_url")
            self.assertEqual(code_of(self, S.download_verified, self.asset(b"x", size=S.MAX_ZIP + 1), self.tmp), "bad_size")
            self.assertEqual(code_of(self, S.download_verified, self.asset(b"x", sha256="ABC"), self.tmp), "bad_digest")
        self.assertEqual(net.seen, [], "never asked")


# ----------------------------------------------------------------------------- unpacking
class Extract(Tmp):
    def zip(self, files, links=()):
        p = self.path("r.zip")
        write(p, make_zip(files, links))
        return p

    def refuse(self, files, links=(), platform="windows"):
        code = code_of(self, S.safe_extract, self.zip(files, links), self.path("out"), platform)
        self.assertFalse(os.path.exists(self.path("out")), "a refused ZIP leaves nothing unpacked")
        return code

    def test_only_allowlisted_files_come_out(self):
        files = release_files("windows")
        files.update({"dashboard/evil.exe": "x", "dashboard/ui/src/app.jsx": "x", "dashboard/sub/deep.py": "x",
                      "dashboard/lang/english.json": "x", "dashboard/EasyServerStats/other.lua": "x",
                      "evil.ps1": "x", "python/python313.dll": "x", "dashboard/.hidden.py": "x", "install.sh": "x"})
        got = S.safe_extract(self.zip(files), self.path("out"), "windows")
        want = {"dashboard/dashboard.py", "dashboard/selfupdate.py", "dashboard/webui.html", "dashboard/whatsnew.json",
                "dashboard/lang/de.json", "dashboard/lang/pt-br.json", "dashboard/EasyServerStats/main.lua",
                "easyserver-common.ps1", "start-server.ps1", "add-mods.ps1", "selfupdate.json"}
        self.assertEqual(set(got), want)
        self.assertEqual(set(snapshot(self.path("out"))), want)
        self.assertEqual(read(self.path("out", "dashboard", "dashboard.py")), dash_py(NEW).encode())

    def test_linux_takes_the_installer_and_the_helper_instead_of_the_ps1_files(self):
        files = release_files("linux")
        files["start-server.ps1"] = "x"
        got = set(S.safe_extract(self.zip(files), self.path("out"), "linux"))
        self.assertIn("install.sh", got)
        self.assertIn("control.py", got)
        self.assertNotIn("start-server.ps1", got)
        self.assertNotIn("Install BeamMP Server.desktop", got)

    def test_own_patterns_can_be_given(self):
        got = S.safe_extract(self.zip({"a.txt": "1", "b.bin": "2"}), self.path("out"), [r"[a-z]\.txt"])
        self.assertEqual(got, ["a.txt"])

    def test_zip_slip_is_refused(self):
        for name in ("../evil.py", "dashboard/../../evil.py", "dashboard/lang/../../../x.json", "..", "a/./b.py"):
            self.assertEqual(self.refuse(dict(release_files("windows"), **{name: "x"})), "bad_path", name)

    def test_absolute_paths_drive_letters_and_backslashes_are_refused(self):
        for name in ("/etc/cron.d/evil", "C:/Windows/evil.py", "C:evil.py", "dashboard\\evil.py", "..\\evil.py",
                     "\\\\server\\share\\x.py", "dashboard/x.py:stream", "dashboard//x.py", "dashboard/nul.json",
                     "dashboard/CON.py", "dashboard/a\nb.py"):
            self.assertEqual(self.refuse(dict(release_files("windows"), **{name: "x"})), "bad_path", name)

    def test_links_are_refused(self):
        self.assertEqual(self.refuse(release_files("windows"), links=["dashboard/tlsgen.py"]), "symlink")
        self.assertEqual(self.refuse(release_files("windows"), links=["not/on/the/list"]), "symlink", "also off the allowlist")

    def test_too_many_files_are_refused(self):
        files = release_files("windows")
        files.update({"junk/%d.txt" % n: "" for n in range(S.MAX_ENTRIES)})
        self.assertEqual(self.refuse(files), "too_many")

    def test_a_zip_bomb_is_refused(self):
        with mock.patch.object(S, "MAX_UNPACKED", 100000):
            self.assertEqual(self.refuse(dict(release_files("windows"), **{"junk/big.bin": b"\0" * 200000})), "too_large")
            self.assertEqual(self.refuse(dict(release_files("windows"), **{"dashboard/big.py": b"\0" * 200000})), "too_large")

    def test_the_same_name_twice_and_non_zips_are_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z, mock.patch("warnings.warn"):
            z.writestr("dashboard/dashboard.py", "one")
            z.writestr("dashboard/dashboard.py", "two")
        write(self.path("twice.zip"), buf.getvalue())
        self.assertEqual(code_of(self, S.safe_extract, self.path("twice.zip"), self.path("out"), "windows"), "bad_zip")
        write(self.path("no.zip"), b"this is not a zip")
        self.assertEqual(code_of(self, S.safe_extract, self.path("no.zip"), self.path("out"), "windows"), "bad_zip")
        self.assertFalse(os.path.exists(self.path("out")))

    def test_the_files_must_be_the_version_that_was_asked_for(self):
        def staged(files):
            shutil.rmtree(self.path("out"), True)
            S.safe_extract(self.zip(files), self.path("out"), "windows")
            return self.path("out")
        self.assertEqual(S.verify_staged(staged(release_files("windows")), NEW, "windows")["version"], NEW)
        f = release_files("windows")
        f["dashboard/dashboard.py"] = dash_py(OLD)
        self.assertEqual(code_of(self, S.verify_staged, staged(f), NEW, "windows"), "version_mismatch", "an old dashboard.py")
        f["dashboard/dashboard.py"] = "# " + " " * 20000 + "\n" + dash_py(NEW)
        self.assertEqual(code_of(self, S.verify_staged, staged(f), NEW, "windows"), "version_mismatch", "not near the top")
        f["dashboard/dashboard.py"] = '# EASY_VERSION = "%s"\nEASY_VERSION = "9.9.9"\n' % NEW
        self.assertEqual(code_of(self, S.verify_staged, staged(f), NEW, "windows"), "version_mismatch", "only in a comment")
        del f["dashboard/dashboard.py"]
        self.assertEqual(code_of(self, S.verify_staged, staged(f), NEW, "windows"), "version_mismatch")
        self.assertEqual(code_of(self, S.verify_staged, staged(release_files("windows", version="1.18.1")), NEW, "windows"),
                         "version_mismatch")
        self.assertEqual(code_of(self, S.verify_staged, staged(release_files("windows")), NEW, "linux"), "version_mismatch")

    def test_a_missing_or_odd_manifest_is_refused(self):
        f = release_files("windows")
        del f[S.MANIFEST]
        S.safe_extract(self.zip(f), self.path("out"), "windows")
        self.assertEqual(code_of(self, S.read_manifest, self.path("out")), "bad_manifest")
        for bad in ({"format": 2}, {"auto": "yes"}, {"version": "1.18"}, {"platform": "mac"}, {"python": 3.13},
                    {"guard_sha256": "abc"}, {"version": "\u0661.\u0661\u0668.\u0660"}, {"python": "\u0663.\u0661\u0663"}):
            write(self.path("m", S.MANIFEST), json.dumps(dict(manifest("windows"), **bad)))
            self.assertEqual(code_of(self, S.read_manifest, self.path("m")), "bad_manifest", bad)
        write(self.path("m", S.MANIFEST), "[]")
        self.assertEqual(code_of(self, S.read_manifest, self.path("m")), "bad_manifest")
        write(self.path("m", S.MANIFEST), json.dumps(manifest("linux")))
        self.assertEqual(S.read_manifest(self.path("m")), {"format": 1, "version": NEW, "platform": "linux", "auto": True})

    def test_stage_downloads_checks_and_unpacks_in_one_go(self):
        body = make_zip(release_files("windows"))
        a = S.check_release(release(body=body), OLD, "windows")
        with mock.patch.object(S, "urlopen", FakeNet({a["url"]: body})):
            d, m = S.stage(a, self.path("st"), "windows")
        self.assertEqual((d, m["version"]), (self.path("st", "staging-" + NEW), NEW))
        self.assertEqual(os.listdir(self.path("st")), ["staging-" + NEW], "the ZIP itself is gone")
        body = make_zip(release_files("windows", version="1.18.1"))        # the right checksum, the wrong content
        a = S.check_release(release(body=body), OLD, "windows")
        with mock.patch.object(S, "urlopen", FakeNet({a["url"]: body})):
            self.assertEqual(code_of(self, S.stage, a, self.path("st2"), "windows"), "version_mismatch")
        self.assertEqual(os.listdir(self.path("st2")), [])

    def test_stage_clears_what_a_cut_off_download_left(self):
        root = self.path("st")
        write(os.path.join(root, "download-abc123.zip"), b"half a download")
        write(os.path.join(root, "download-zzz.zip"), b"another")
        write(os.path.join(root, "staging-1.17.5", "dashboard", "dashboard.py"), "old try")
        write(os.path.join(root, "staging-" + NEW, "dashboard", "stale.py"), "from an earlier try")
        write(os.path.join(root, "run.json"), "{}")
        write(os.path.join(root, "backup", "index.json"), "{}")
        write(os.path.join(root, "downloads.txt"), "not ours")
        os.makedirs(os.path.join(root, "download-folder"))
        body = make_zip(release_files("windows"))
        a = S.check_release(release(body=body), OLD, "windows")
        with mock.patch.object(S, "urlopen", FakeNet({a["url"]: body})):
            S.stage(a, root, "windows")
        self.assertEqual(sorted(os.listdir(root)), ["backup", "download-folder", "downloads.txt", "run.json", "staging-" + NEW])
        self.assertFalse(os.path.exists(os.path.join(root, "staging-" + NEW, "dashboard", "stale.py")))
        # also when the new download fails
        write(os.path.join(root, "download-abc123.zip"), b"half a download")
        with mock.patch.object(S, "urlopen", FakeNet()):
            self.assertEqual(code_of(self, S.stage, a, root, "windows"), "network")
        self.assertEqual(sorted(os.listdir(root)), ["backup", "download-folder", "downloads.txt", "run.json"])
        self.assertEqual(code_of(self, S.stage, dict(a, version="../x"), root, "windows"), "bad_version")
        S.clear_leftovers(self.path("no-such-folder"))


class NeedsInstaller(Tmp):
    def setUp(self):
        Tmp.setUp(self)
        self.guard = self.path("guard.ps1")
        write(self.guard, GUARD)

    def test_a_plain_release_installs_by_itself(self):
        self.assertIsNone(S.needs_installer(manifest("windows"), guard_path=self.guard))
        self.assertIsNone(S.needs_installer(manifest("linux")))

    def test_the_maintainer_said_no(self):
        self.assertEqual(S.needs_installer(manifest("windows", auto=False), guard_path=self.guard), "auto_off")
        self.assertEqual(S.needs_installer(manifest("linux", auto=False)), "auto_off")
        self.assertEqual(S.needs_installer({"platform": "linux"}), "auto_off", "no answer is a no")

    def test_another_python_needs_the_installer(self):
        self.assertEqual(S.needs_installer(manifest("windows", python="3.99"), guard_path=self.guard), "python")
        self.assertIsNone(S.needs_installer(manifest("windows", python="3.99"), guard_path=self.guard, python="3.99"))

    def test_a_changed_firewall_script_needs_the_installer(self):
        self.assertEqual(S.needs_installer(manifest("windows", guard_sha256="0" * 64), guard_path=self.guard), "guard")
        write(self.guard, GUARD + b"# edited")
        self.assertEqual(S.needs_installer(manifest("windows"), guard_path=self.guard), "guard")
        self.assertEqual(S.needs_installer(manifest("windows"), guard_path=self.path("gone.ps1")), "guard", "not installed")


# ----------------------------------------------------------------------------- Windows: swap, watch, roll back
class World:
    """A pretend computer: a clock that only moves when someone sleeps, and a "dashboard" that is started by
    reading the installed dashboard.py - the line "# test: ..." in it says how that version behaves."""

    def __init__(self, tree):
        self.tree, self.t, self.procs, self.started, self.stopped, self.next_pid = tree, 1000.0, {}, [], [], 5000

    def clock(self):
        return self.t

    def sleep(self, n):
        self.t += n

    def alive(self, pid):
        return pid in self.procs and (self.procs[pid] is None or self.t < self.procs[pid])

    def stop(self, pids):
        self.stopped.append(list(pids))
        for p in list(self.procs):
            self.procs[p] = self.t

    def start(self):
        text = read(os.path.join(self.tree.es, "dashboard", "dashboard.py")).decode()
        version = re.search(r'EASY_VERSION = "([\d.]+)"', text).group(1)
        how = re.search(r"# test: (\w+)", text).group(1)
        self.started.append(version)
        self.next_pid += 1
        self.procs[self.next_pid] = self.t + 10 if how == "dies" else None
        if version != OLD:          # a new version rewrites the settings in its own way
            write(os.path.join(self.tree.es, "data", "settings.json"), '{"migrated_by": "%s"}' % version)
            write(os.path.join(self.tree.es, "data", "brand-new.json"), "{}")
        if how != "silent":
            S.write_boot(self.tree.base, version, self.next_pid)
        return self.next_pid if how == "direct" else None


class WinTree(Tmp):
    """<tmp>/srv is an installed Windows server folder running 1.17.0, with 1.18.0 unpacked and ready."""

    def setUp(self):
        Tmp.setUp(self)
        self.srv = self.path("srv")
        self.es = os.path.join(self.srv, "EasyServer")
        self.base = os.path.join(self.es, "data", "selfupdate")
        for name, data in release_files("windows", OLD).items():
            if name.startswith("dashboard/") and name != S.PLUGIN and not name.endswith(".md"):
                write(os.path.join(self.es, *name.split("/")), data)
            elif name.endswith(".ps1") and name not in ("install.ps1", "guard.ps1"):
                write(os.path.join(self.es, name), data)
        os.remove(os.path.join(self.es, "dashboard", "selfupdate.py"))          # 1.17.0 had none: new in 1.18.0
        os.remove(os.path.join(self.es, "dashboard", "lang", "pt-br.json"))
        write(os.path.join(self.es, "dashboard", "__pycache__", "dashboard.cpython-313.pyc"), b"\0pyc")
        write(os.path.join(self.es, "python", "pythonw.exe"), b"MZ")
        write(os.path.join(self.es, "data", "settings.json"), '{"easy_auto_update": true}')
        write(os.path.join(self.es, "data", "state.json"), '{"players": 0}')
        write(os.path.join(self.es, "data", "secrets.dat"), b"\x01\x02")
        write(os.path.join(self.srv, "Resources", "Server", "EasyServerStats", "main.lua"), "-- plugin %s\n" % OLD)
        write(os.path.join(self.srv, "servers", "two", "Resources", "Server", "EasyServerStats", "main.lua"), "-- plugin %s\n" % OLD)
        write(os.path.join(self.srv, "servers", "two", "ServerConfig.toml"), "[General]")
        os.makedirs(os.path.join(self.srv, "servers", "fresh"))                  # made, never started: no plugin yet
        write(os.path.join(self.srv, "ServerConfig.toml"), "[General]")
        self.stage(release_files("windows", NEW))
        S.write_json(os.path.join(self.base, "run.json"),
                     {"id": "run-1", "from": OLD, "to": NEW, "trigger": "auto", "started": 999, "pid": 4242})
        S.write_boot(self.base, OLD, 4242)
        self.w = World(self)
        self.before = self.snap()

    def stage(self, files):
        shutil.rmtree(os.path.join(self.base, "staging-" + NEW), True)
        write(os.path.join(self.base, "r.zip"), make_zip(files))
        S.safe_extract(os.path.join(self.base, "r.zip"), os.path.join(self.base, "staging-" + NEW), "windows")
        os.remove(os.path.join(self.base, "r.zip"))

    def snap(self):
        return snapshot(self.srv, skip=(self.base,))

    def apply(self, run_id="run-1", **kw):
        w = self.w
        return S.apply_windows(run_id, base=self.base, start=w.start, stop=w.stop, alive=w.alive, sleep=w.sleep,
                               clock=w.clock, **kw)

    def result(self):
        return S.read_json(os.path.join(self.base, "result.json"))


class ApplyWindows(WinTree):
    def test_a_good_update_swaps_the_files_and_keeps_a_backup(self):
        write(os.path.join(self.base, "staging-" + NEW, "dashboard", "planted.exe"), b"MZ")     # not from the ZIP
        self.w.procs[4242] = self.w.t + 3              # the old dashboard needs a moment to exit
        r = self.apply()
        self.assertEqual((r["result"], r["code"], r["id"], r["from"], r["to"]), ("ok", "", "run-1", OLD, NEW))
        self.assertEqual(self.result(), r)
        self.assertEqual(self.w.started, [NEW], "started once, after the swap")
        self.assertEqual(self.w.stopped, [])
        after = self.snap()
        new = release_files("windows", NEW)
        for name in ("dashboard/dashboard.py", "dashboard/selfupdate.py", "dashboard/webui.html", "dashboard/lang/de.json",
                     "dashboard/lang/pt-br.json", "easyserver-common.ps1", "start-server.ps1", "add-mods.ps1"):
            self.assertEqual(after["EasyServer/" + name], new[name].encode(), name)
        self.assertEqual(json.loads(after["EasyServer/dashboard/selfupdate.json"])["version"], NEW)
        for plug in ("Resources/Server/EasyServerStats/main.lua", "servers/two/Resources/Server/EasyServerStats/main.lua",
                     "servers/fresh/Resources/Server/EasyServerStats/main.lua"):
            self.assertEqual(after[plug], b"-- plugin 1.18.0\n", plug)
        self.assertFalse([n for n in after if n.endswith((".new", ".exe")) and "python" not in n], "nothing stray")
        self.assertNotIn("EasyServer/install.ps1", after)
        self.assertNotIn("EasyServer/guard.ps1", after)
        self.assertEqual(after["EasyServer/data/secrets.dat"], b"\x01\x02")
        # the backup holds 1.17.0 as it was
        idx = S.read_json(os.path.join(self.base, "backup", "index.json"), limit=10 ** 7)
        saved = {e["path"]: e["saved"] for e in idx["files"]}
        self.assertEqual(read(os.path.join(self.base, "backup", "files", saved["EasyServer/dashboard/dashboard.py"])),
                         dash_py(OLD).encode())
        self.assertEqual(read(os.path.join(self.base, "backup", "files", saved["EasyServer/data/settings.json"])),
                         b'{"easy_auto_update": true}')
        self.assertIsNone(saved["EasyServer/dashboard/selfupdate.py"], "was not there before")
        self.assertNotIn("EasyServer/data/secrets.dat", saved)
        # tidy: no run.json, no unpacked release
        self.assertEqual(sorted(os.listdir(self.base)), ["backup", "boot.txt", "result.json", "runner.log"])
        self.assertGreaterEqual(self.w.t - 1000, 60, "it watched the new dashboard for a minute")

    def rolled_back(self, how, code):
        self.stage(release_files("windows", NEW, note=how))
        r = self.apply()
        self.assertEqual((r["result"], r["code"], r["from"], r["to"]), ("rolled_back", code, OLD, NEW))
        self.assertEqual(self.result(), r)
        self.assertEqual(self.w.started, [NEW, OLD], "the old dashboard is started again")
        self.assertEqual(len(self.w.stopped), 1, "the new one is stopped first")
        after = self.snap()
        self.assertEqual(sorted(after), sorted(self.before), "no file more, no file less")
        self.assertEqual(after, self.before, "byte for byte as before, settings included")
        self.assertEqual(S.read_boot(self.base)[0], OLD)
        self.assertFalse(os.path.exists(os.path.join(self.base, "run.json")))
        self.assertFalse(os.path.exists(os.path.join(self.base, "staging-" + NEW)))

    def test_a_dashboard_that_never_comes_up_is_rolled_back(self):
        self.rolled_back("silent", "no_boot")
        self.assertLess(self.w.t - 1000, 120)

    def test_a_dashboard_that_exits_after_ten_seconds_is_rolled_back(self):
        self.rolled_back("dies", "died")
        self.assertLess(self.w.t - 1000, 40, "noticed soon, not after the full minute")

    def test_a_directly_started_dashboard_is_stopped_by_its_process_id(self):
        self.stage(release_files("windows", NEW, note="direct"))
        self.w.procs[9] = None

        def no_boot_file():
            pid = World.start(self.w)
            os.remove(os.path.join(self.base, "boot.txt"))
            return pid
        r = S.apply_windows("run-1", base=self.base, start=no_boot_file, stop=self.w.stop, alive=self.w.alive,
                            sleep=self.w.sleep, clock=self.w.clock)
        self.assertEqual((r["result"], r["code"]), ("rolled_back", "no_boot"))
        self.assertEqual(self.w.stopped[0], [5001])

    def test_a_full_disk_before_the_swap_changes_nothing(self):
        real, n = shutil.copyfile, []

        def full(src, dst):                    # the disk fills up while the new files are copied, and stays full
            if dst.endswith(".new"):
                n.append(dst)
                if len(n) >= 4:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(src, dst)
        with mock.patch.object(S.shutil, "copyfile", full):
            r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("failed", "install_failed"), "not a rollback: nothing had changed")
        self.assertEqual(len(n), 4, "no restore was tried (it would need disk space too)")
        self.assertEqual(self.snap(), self.before)
        self.assertEqual(self.w.started, [OLD])
        self.assertEqual(self.w.stopped, [])
        self.assertEqual(self.result(), r)
        self.assertFalse(os.path.exists(os.path.join(self.base, "run.json")))

    def locked(self, when, which, times):
        """os.replace that fails like a locked file: for the `which`-th .new file moved in the phase `when`
        ("swap" or "restore"), `times` times. Returns (patcher, the moves it refused)."""
        real, moved, refused = os.replace, [], []

        def replace(src, dst):
            phase = "restore" if self.w.stopped else "swap"
            if str(src).endswith(".new") and self.base not in str(src) and phase == when:
                if src not in moved:
                    moved.append(src)
                if moved.index(src) == which - 1 and len(refused) < times:
                    refused.append(dst)
                    raise PermissionError(13, "The process cannot access the file because it is being used by another process")
            return real(src, dst)
        return mock.patch.object(S.os, "replace", replace), refused

    def test_a_file_that_is_locked_for_a_moment_does_not_fail_the_update(self):
        patch, refused = self.locked("swap", 4, 2)
        with patch:
            r = self.apply()
        self.assertEqual((r["result"], r["code"], len(refused)), ("ok", "", 2))
        self.assertFalse([n for n in self.snap() if n.endswith(".new")])

    def test_a_crash_half_way_through_the_swap_is_rolled_back(self):
        patch, refused = self.locked("swap", 4, 10 ** 6)             # three files are already 1.18.0, then one stays locked
        with patch:
            r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("rolled_back", "error"))
        self.assertEqual(len(refused), 5, "tried a few times first")
        after = self.snap()
        self.assertEqual(sorted(after), sorted(self.before), "no file more (no .new left), no file less")
        self.assertEqual(after, self.before)
        self.assertEqual(self.w.started, [OLD])
        self.assertEqual(self.result(), r)

    def test_a_rollback_gets_past_a_file_that_is_locked_for_a_moment(self):
        self.stage(release_files("windows", NEW, note="dies"))
        patch, refused = self.locked("restore", 2, 3)
        with patch:
            r = self.apply()
        self.assertEqual((r["result"], r["code"], len(refused)), ("rolled_back", "died", 3))
        self.assertEqual(self.snap(), self.before)
        self.assertEqual(self.w.started, [NEW, OLD])

    def test_a_rollback_that_cannot_restore_one_file_still_restores_all_the_others(self):
        self.stage(release_files("windows", NEW, note="dies"))
        patch, refused = self.locked("restore", 3, 10 ** 6)
        with patch:
            r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("failed", "rollback_failed"))
        self.assertEqual(self.result(), r)
        self.assertEqual(len(set(refused)), 1)
        stuck = os.path.relpath(refused[0], self.srv).replace(os.sep, "/")
        after = self.snap()
        self.assertEqual(sorted(after), sorted(self.before), "no .new file left, the new settings files are gone")
        self.assertEqual([n for n in after if after[n] != self.before[n]], [stuck], "only the locked file is still new")
        self.assertEqual(self.w.started, [NEW, OLD], "the dashboard is started again all the same")
        self.assertFalse(os.path.exists(os.path.join(self.base, "run.json")))
        self.assertFalse(os.path.exists(os.path.join(self.base, "staging-" + NEW)))

    def broken_backup(self, breaker):
        """The new dashboard never comes up, and by then the backup is damaged."""
        self.stage(release_files("windows", NEW, note="silent"))

        def start():
            if not self.w.started:
                breaker()
            return self.w.start()
        r = S.apply_windows("run-1", base=self.base, start=start, stop=self.w.stop, alive=self.w.alive,
                            sleep=self.w.sleep, clock=self.w.clock)
        self.assertEqual((r["result"], r["code"], r["from"], r["to"]), ("failed", "rollback_failed", OLD, NEW))
        self.assertEqual(self.result(), r, "the result is written")
        self.assertFalse(os.path.exists(os.path.join(self.base, "run.json")))
        self.assertFalse(os.path.exists(os.path.join(self.base, "staging-" + NEW)))
        self.assertEqual(len(self.w.started), 2, "a start is tried all the same")
        self.assertEqual(len(self.w.stopped), 1)
        self.assertFalse([n for n in self.snap() if n.endswith(".new")])
        return r

    def test_a_missing_backup_list_is_a_failed_rollback(self):
        self.broken_backup(lambda: os.remove(os.path.join(self.base, "backup", "index.json")))
        self.assertEqual(self.snap()["EasyServer/dashboard/dashboard.py"], dash_py(NEW, "silent").encode(), "nothing to restore from")

    def test_an_unreadable_backup_list_is_a_failed_rollback(self):
        def scribble():
            idx = S.read_json(os.path.join(self.base, "backup", "index.json"), limit=10 ** 7)
            idx["files"].append({"path": "../../outside.txt", "saved": None})
            S.write_json(os.path.join(self.base, "backup", "index.json"), idx)
        write(self.path("outside.txt"), "not ours")
        self.broken_backup(scribble)
        self.assertEqual(read(self.path("outside.txt")), b"not ours")
        self.assertEqual(self.snap()["EasyServer/dashboard/dashboard.py"], dash_py(NEW, "silent").encode(),
                         "a list that can't be trusted is not half used")

    def test_one_missing_backup_file_is_a_failed_rollback_but_the_rest_is_restored(self):
        def lose_one():
            idx = S.read_json(os.path.join(self.base, "backup", "index.json"), limit=10 ** 7)
            saved = {e["path"]: e["saved"] for e in idx["files"]}
            os.remove(os.path.join(self.base, "backup", "files", saved["EasyServer/dashboard/webui.html"]))
        self.broken_backup(lose_one)
        after = self.snap()
        self.assertEqual(sorted(after), sorted(self.before))
        self.assertEqual([n for n in after if after[n] != self.before[n]], ["EasyServer/dashboard/webui.html"])

    def test_a_backup_that_cannot_be_made_means_nothing_is_touched(self):
        real, n = shutil.copyfile, []

        def full(src, dst):
            if "backup.new" in dst:
                n.append(dst)
                if len(n) == 3:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(src, dst)
        write(os.path.join(self.base, "backup", "index.json"), '{"files": [], "from": "1.16.0"}')     # an older backup
        with mock.patch.object(S.shutil, "copyfile", full):
            r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("failed", "backup_failed"))
        self.assertEqual(self.result(), r)
        self.assertEqual(self.snap(), self.before)
        self.assertEqual(self.w.started, [OLD])
        self.assertFalse(os.path.exists(os.path.join(self.base, "backup.new")), "no half backup left")
        self.assertEqual(S.read_json(os.path.join(self.base, "backup", "index.json"))["from"], "1.16.0", "the older one stays")
        # something that is not a plain file where a file belongs
        os.remove(os.path.join(self.es, "add-mods.ps1"))
        os.makedirs(os.path.join(self.es, "add-mods.ps1"))
        S.write_json(os.path.join(self.base, "run.json"), {"id": "run-1", "from": OLD, "to": NEW, "pid": 4242})
        self.stage(release_files("windows", NEW))
        self.assertEqual(self.apply()["code"], "backup_failed")
        self.assertFalse(os.path.exists(os.path.join(self.base, "backup.new")))

    def test_a_result_that_cannot_be_written_keeps_run_json(self):
        real, tries = S.write_json, []

        def locked(path, obj, mode=None):
            if os.path.basename(path) == "result.json":
                tries.append(path)
                write(path + ".tmp", "half")
                raise PermissionError(13, "result.json is locked")
            return real(path, obj, mode)
        with mock.patch.object(S, "write_json", locked):
            r = self.apply()
        self.assertEqual(r["result"], "ok")
        self.assertEqual(len(tries), 3, "tried again first")
        self.assertIsNone(self.result())
        run = S.read_json(os.path.join(self.base, "run.json"))
        self.assertEqual((run["id"], run["pid"]), ("run-1", os.getpid()), "run.json stays, so the run is not forgotten")
        self.assertIsNone(S.boot_report(self.base, alive=lambda pid: True, clock=self.w.clock), "while the updater runs")
        self.assertEqual(S.boot_report(self.base, alive=lambda pid: False, clock=self.w.clock)["result"], "incomplete")

    def test_write_json_leaves_no_tmp_file_when_it_fails(self):
        target = self.path("out.json")
        with mock.patch.object(S.os, "replace", side_effect=PermissionError(13, "locked")):
            self.assertRaises(OSError, S.write_json, target, {"a": 1})
        self.assertEqual(os.listdir(self.tmp), ["srv"])
        self.assertRaises(TypeError, S.write_json, target, {"a": object()})
        self.assertEqual(os.listdir(self.tmp), ["srv"])

    def test_an_old_dashboard_that_will_not_exit_means_nothing_is_touched(self):
        self.w.procs[4242] = None
        r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("failed", "old_running"))
        self.assertEqual(self.snap(), self.before)
        self.assertEqual(self.w.started, [])
        self.assertFalse(os.path.exists(os.path.join(self.base, "backup")))
        self.assertGreaterEqual(self.w.t - 1000, 30)

    def test_unpacked_files_that_changed_since_the_check_are_not_installed(self):
        write(os.path.join(self.base, "staging-" + NEW, "dashboard", "dashboard.py"), dash_py("6.6.6"))
        r = self.apply()
        self.assertEqual((r["result"], r["code"]), ("failed", "version_mismatch"))
        self.assertEqual(self.snap(), self.before)
        self.assertEqual(self.w.started, [OLD], "the dashboard had already exited: it is started again")

    def test_it_only_works_for_its_own_run(self):
        for bad in ("run-2", "../run-1", "", None):
            r = self.apply(bad)
            self.assertEqual((r["result"], r["code"]), ("failed", "bad_run"), bad)
        self.assertEqual(S.read_json(os.path.join(self.base, "run.json"))["pid"], 4242, "run.json is left alone")
        self.assertIsNone(self.result())
        self.assertEqual((self.snap(), self.w.started), (self.before, []))
        S.write_json(os.path.join(self.base, "run.json"), {"id": "run-1", "from": OLD, "to": "../../x", "pid": 4242})
        self.assertEqual(self.apply()["code"], "bad_run")

    def test_it_refuses_to_run_from_anywhere_but_the_data_folder(self):
        other = self.path("elsewhere")
        shutil.copytree(self.base, other)
        r = S.apply_windows("run-1", base=other, start=self.w.start, stop=self.w.stop, alive=self.w.alive,
                            sleep=self.w.sleep, clock=self.w.clock)
        self.assertEqual(r["code"], "bad_place")
        self.assertEqual(self.w.started, [])

    def test_while_it_works_run_json_names_the_updater_itself(self):
        seen = []

        def start():
            seen.append(S.read_json(os.path.join(self.base, "run.json")))
            return self.w.start()
        S.apply_windows("run-1", base=self.base, start=start, stop=self.w.stop, alive=self.w.alive,
                        sleep=self.w.sleep, clock=self.w.clock)
        self.assertEqual((seen[0]["pid"], seen[0]["dashboard_pid"]), (os.getpid(), 4242))
        self.assertEqual(seen[0]["helper_started"], 1000, "and when it began")
        self.assertEqual((seen[0]["id"], seen[0]["from"], seen[0]["to"], seen[0]["trigger"], seen[0]["started"]),
                         ("run-1", OLD, NEW, "auto", 999), "the rest is as the dashboard wrote it")
        # so the new dashboard, starting right now, does not call this update "incomplete"
        S.write_json(os.path.join(self.base, "run.json"), seen[0])
        os.remove(os.path.join(self.base, "result.json"))
        self.assertIsNone(S.boot_report(self.base, clock=lambda: 1000 + 200))


class BootReport(WinTree):
    def test_a_leftover_run_whose_updater_is_gone_is_incomplete(self):
        r = S.boot_report(self.base, alive=lambda pid: False, clock=lambda: 77)
        self.assertEqual(r, {"id": "run-1", "from": OLD, "to": NEW, "result": "incomplete", "code": "incomplete", "at": 77})

    def test_an_updater_that_still_runs_is_not_reported_yet(self):
        self.assertIsNone(S.boot_report(self.base, alive=lambda pid: pid == 4242, clock=lambda: 999 + 60))
        self.assertIsNone(S.boot_report(self.base, alive=lambda pid: pid == 4242, clock=lambda: 999 + S.HELPER_MAX))

    def test_after_a_reboot_the_process_id_may_be_someone_else(self):
        """The power went off during the swap. Days later the updater's process id belongs to another program."""
        everyone = lambda pid: True     # noqa: E731
        r = S.boot_report(self.base, alive=everyone, clock=lambda: 999 + S.HELPER_MAX + 1)
        self.assertEqual((r["id"], r["result"], r["code"]), ("run-1", "incomplete", "incomplete"))
        # the updater's own start time counts, not the dashboard's
        run = S.read_json(os.path.join(self.base, "run.json"))
        run.update(pid=7777, dashboard_pid=4242, helper_started=5000)
        S.write_json(os.path.join(self.base, "run.json"), run)
        self.assertIsNone(S.boot_report(self.base, alive=everyone, clock=lambda: 5000 + S.HELPER_MAX))
        self.assertEqual(S.boot_report(self.base, alive=everyone, clock=lambda: 5000 + S.HELPER_MAX + 1)["result"], "incomplete")
        self.assertGreaterEqual(S.HELPER_MAX, 2 * (30 + 90 + 60 + 10), "longer than any updater runs")
        # no readable time at all: the process id is all there is to go by
        for odd in ("soon", None, True):
            run.update(helper_started=odd, started=odd)
            S.write_json(os.path.join(self.base, "run.json"), run)
            self.assertIsNone(S.boot_report(self.base, alive=everyone, clock=lambda: 10 ** 10), odd)
            self.assertEqual(S.boot_report(self.base, alive=lambda pid: False, clock=lambda: 10 ** 10)["result"], "incomplete")

    def test_a_finished_run_reports_its_result(self):
        self.assertIsNone(S.boot_report(os.path.join(self.base, "staging-" + NEW)), "no update ever: nothing")
        r = self.apply()
        self.assertEqual(S.boot_report(self.base, alive=lambda pid: False), r)
        # the result of an older run doesn't hide a newer run that was cut off
        S.write_json(os.path.join(self.base, "run.json"), {"id": "run-2", "from": NEW, "to": "1.19.0", "pid": 1})
        self.assertEqual(S.boot_report(self.base, alive=lambda pid: False)["id"], "run-2")
        self.assertEqual(S.boot_report(self.base, alive=lambda pid: False)["result"], "incomplete")

    def test_boot_txt_round_trip(self):
        S.write_boot(self.base, "1.18.0", 321)
        self.assertEqual(read(os.path.join(self.base, "boot.txt")), b"version=1.18.0 pid=321\n")
        self.assertEqual(S.read_boot(self.base), ("1.18.0", 321))
        S.write_boot(self.base, "1.18.0")
        self.assertEqual(S.read_boot(self.base), ("1.18.0", os.getpid()))
        for junk in ("", "version=1.18.0", "version=x pid=1", "version=1.18.0 pid=1 extra", "pid=1 version=1.18.0"):
            self.assertIsNone(S.parse_boot(junk), junk)
        self.assertIsNone(S.read_boot(self.path("nowhere")))


class Processes(unittest.TestCase):
    def test_alive_and_kill_on_a_process_of_our_own(self):
        self.assertTrue(S._alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
        try:
            self.assertTrue(S._alive(p.pid))
            S._kill(p.pid)
            p.wait(timeout=20)
            self.assertFalse(S._alive(p.pid))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


class WinStartStop(WinTree):
    """The real start and stop code, with schtasks.exe and the new process replaced: no task is touched."""

    def test_the_scheduled_task_is_tried_first(self):
        with mock.patch.object(S, "_schtasks", return_value=0) as task, mock.patch.object(S.subprocess, "Popen") as popen:
            self.assertIsNone(S._win_start(self.es))
        task.assert_called_once_with("/Run", "/TN", "BeamMP Dashboard (EasyServer)")
        popen.assert_not_called()

    def test_without_the_task_the_dashboard_is_started_directly(self):
        dash = os.path.join(self.es, "dashboard")
        with mock.patch.object(S, "_schtasks", return_value=1), mock.patch.object(S.subprocess, "Popen") as popen:
            popen.return_value.pid = 4711
            self.assertEqual(S._win_start(self.es), 4711)
        popen.assert_called_once()
        args, kw = popen.call_args
        self.assertEqual(args[0], [os.path.join(self.es, "python", "pythonw.exe"), os.path.join(dash, "dashboard.py")])
        self.assertEqual(kw["cwd"], dash)
        self.assertEqual(kw["creationflags"], 0x00000008 | 0x08000000 | 0x01000000, "detached, no window, out of the job")
        self.assertEqual((kw["stdin"], kw["stdout"], kw["stderr"]), (subprocess.DEVNULL,) * 3)

    def test_breaking_out_of_the_job_is_given_up_when_it_is_not_allowed(self):
        calls = []

        def popen(cmd, **kw):
            calls.append((cmd, kw["creationflags"], kw["cwd"]))
            if kw["creationflags"] & 0x01000000:
                raise OSError(5, "Access is denied")
            return mock.Mock(pid=4712)
        with mock.patch.object(S, "_schtasks", return_value=-1), mock.patch.object(S.subprocess, "Popen", popen):
            self.assertEqual(S._win_start(self.es), 4712)
        self.assertEqual([c[1] for c in calls], [0x00000008 | 0x08000000 | 0x01000000, 0x00000008 | 0x08000000])
        self.assertEqual(calls[0][0], calls[1][0])
        self.assertEqual(calls[1][2], os.path.join(self.es, "dashboard"))

    def test_without_the_portable_python_it_uses_its_own(self):
        os.remove(os.path.join(self.es, "python", "pythonw.exe"))
        with mock.patch.object(S, "_schtasks", return_value=1), mock.patch.object(S.subprocess, "Popen") as popen:
            S._win_start(self.es)
        self.assertEqual(popen.call_args[0][0][0], sys.executable)

    def test_stop_ends_the_task_and_the_processes_it_knows(self):
        with mock.patch.object(S, "_schtasks", return_value=0) as task, mock.patch.object(S, "_kill") as kill:
            S._win_stop([11, 22])
        task.assert_called_once_with("/End", "/TN", S.WIN_TASK)
        self.assertEqual(kill.call_args_list, [mock.call(11), mock.call(22)])
        with mock.patch.object(S, "_schtasks", return_value=1), mock.patch.object(S, "_kill") as kill:
            S._win_stop([])
        kill.assert_not_called()

    def test_schtasks_is_called_by_its_full_path_and_never_raises(self):
        with mock.patch.dict(os.environ, {"SystemRoot": "X:\\Win"}), mock.patch.object(S.subprocess, "run") as run:
            run.return_value.returncode = 3
            self.assertEqual(S._schtasks("/Run", "/TN", "a task"), 3)
        args, kw = run.call_args
        self.assertEqual(args[0], [os.path.join("X:\\Win", "System32", "schtasks.exe"), "/Run", "/TN", "a task"])
        self.assertEqual((kw["timeout"], kw["stdin"]), (30, subprocess.DEVNULL))
        for boom in (OSError("no such file"), subprocess.TimeoutExpired("schtasks", 30)):
            with mock.patch.object(S.subprocess, "run", side_effect=boom):
                self.assertEqual(S._schtasks("/Run"), -1)

    def test_the_updater_uses_them_when_nothing_else_is_given(self):
        self.w.procs[4242] = self.w.t + 1
        with mock.patch.object(S, "_win_start", side_effect=lambda es: self.w.start()) as start, \
                mock.patch.object(S, "_win_stop") as stop:
            r = S.apply_windows("run-1", base=self.base, alive=self.w.alive, sleep=self.w.sleep, clock=self.w.clock)
        self.assertEqual(r["result"], "ok")
        start.assert_called_once_with(self.es)
        stop.assert_not_called()


class CommandLine(unittest.TestCase):
    def test_the_two_subcommands(self):
        with mock.patch.object(S, "apply_windows", return_value={"result": "ok"}) as a:
            self.assertEqual(S.main(["apply-windows", "--id", "run-7"]), 0)
        a.assert_called_once_with("run-7")
        with mock.patch.object(S, "linux_root", return_value={"result": "rolled_back"}) as lr:
            self.assertEqual(S.main(["linux-root", "--version", "1.18.0"]), 1)
        lr.assert_called_once_with("1.18.0")

    def test_it_runs_isolated_without_the_dashboard(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "dashboard", "selfupdate.py"), "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("apply-windows", r.stdout)
        self.assertIn("linux-root", r.stdout)
        src = read(os.path.join(ROOT, "dashboard", "selfupdate.py")).decode()
        self.assertFalse(re.search(r"^\s*(import|from)\s+dashboard\b", src, re.M), "must not import dashboard.py")


# ----------------------------------------------------------------------------- Linux: the root side
class RootStat:
    st_uid, st_gid, st_mode = 0, 0, 0o40755


class LinuxTree(Tmp):
    """<tmp> stands for / of a Linux server running 1.17.0; GitHub offers 1.18.0."""

    def setUp(self):
        Tmp.setUp(self)
        self.P = {"es": self.path("usr", "es"), "etc": self.path("etc"), "state": self.path("var", "selfupdate"),
                  "units": self.path("units"), "install": self.path("opt"), "data": self.path("opt", ".easyserver")}
        for name, data in release_files("linux", OLD).items():
            if name.startswith("dashboard/") and name != S.PLUGIN and not name.endswith(".md"):
                write(os.path.join(self.P["es"], *name.split("/")), data)
        os.remove(os.path.join(self.P["es"], "dashboard", "whatsnew.json"))      # 1.17.0 had none: new in 1.18.0
        write(os.path.join(self.P["es"], "control.py"), "# helper %s\n" % OLD)
        write(os.path.join(self.P["es"], "secrets.sh"), "#!/bin/sh\n")
        write(os.path.join(self.P["etc"], "install.env"), "ASSET=BeamMP-Server.ubuntu.22.04.x86_64\nEASY_VERSION=%s\nSELF_UPDATE=1\n" % OLD)
        write(os.path.join(self.P["etc"], "master.key"), b"secret key")
        write(os.path.join(self.P["units"], "beammp-dashboard.service"), "[Service]\n# %s\n" % OLD)
        write(os.path.join(self.P["units"], "beammp-control.path"), "[Path]\n")
        write(os.path.join(self.P["units"], "ssh.service"), "[Service]\n")
        write(os.path.join(self.P["install"], "Resources", "Server", "EasyServerStats", "main.lua"), "-- plugin %s\n" % OLD)
        write(os.path.join(self.P["install"], "servers", "two", "Resources", "Server", "EasyServerStats", "main.lua"), "-- plugin %s\n" % OLD)
        write(os.path.join(self.P["data"], "settings.json"), "{}")
        self.cmds, self.boot_says, self.active, self.restarts, self.installer_rc = [], "new", ["active"], ["0"], 0
        self.main_pid = "4321"
        self.t = 5000.0
        self.offer(release_files("linux"))
        self.before = self.snap()

    def offer(self, files, version=NEW):
        body = make_zip(files)
        meta = release("linux", version, body=body)
        self.net = FakeNet({S.API_URL: json.dumps(meta).encode(), meta["assets"][1]["browser_download_url"]: body})

    def snap(self):
        s = snapshot(self.tmp, skip=(self.P["state"],))
        s.pop("etc/self-update.json", None)
        return s

    def fake_run(self, cmd, timeout=60):
        self.cmds.append(list(cmd))
        out = ""
        if cmd[0] == "env":                       # the installer: does what "install.sh --self-update" would
            self.install_timeout = timeout
            staging = os.path.dirname(cmd[4])
            for name in ("dashboard/dashboard.py", "dashboard/webui.html", "dashboard/whatsnew.json", "control.py"):
                shutil.copyfile(os.path.join(staging, *name.split("/")), os.path.join(self.P["es"], *name.split("/")))
            write(os.path.join(self.P["units"], "beammp-dashboard.service"), "[Service]\n# %s\n" % NEW)
            write(os.path.join(self.P["etc"], "install.env"), "EASY_VERSION=%s\nSELF_UPDATE=1\n" % NEW)
            for d in ("", os.path.join("servers", "two")):
                write(os.path.join(self.P["install"], d, "Resources", "Server", "EasyServerStats", "main.lua"), "-- plugin %s\n" % NEW)
            return mock.Mock(returncode=self.installer_rc, stdout="installing", stderr="")
        if cmd[:2] == ["systemctl", "is-active"]:
            out = self.active.pop(0) if len(self.active) > 1 else self.active[0]
        elif cmd[:2] == ["systemctl", "show"] and "MainPID" in cmd:
            out = self.main_pid
        elif cmd[:2] == ["systemctl", "show"]:
            out = self.restarts.pop(0) if len(self.restarts) > 1 else self.restarts[0]
        return mock.Mock(returncode=0, stdout=out + "\n", stderr="")

    def boot(self):
        if self.boot_says == "new":
            text = read(os.path.join(self.P["es"], "dashboard", "dashboard.py")).decode()
            return re.search(r'EASY_VERSION = "([\d.]+)"', text).group(1), 4321
        return (OLD, 4000) if self.boot_says == "old" else None

    def sleep(self, n):
        self.t += n

    def go(self, version=NEW, **kw):
        args = dict(paths=self.P, run=self.fake_run, euid=lambda: 0, stat=lambda p: RootStat, script=self.path("usr", "es", "selfupdate.py"),
                    boot=self.boot, sleep=self.sleep, clock=lambda: self.t)
        args.update(kw)
        with mock.patch.object(S, "urlopen", self.net), mock.patch("builtins.print"):
            return S.linux_root(version, **args)

    def status(self):
        return S.read_json(os.path.join(self.P["etc"], "self-update.json"))

    def systemctl(self):
        return [" ".join(c[1:]) for c in self.cmds if c[0] == "systemctl" and c[1] not in ("is-active", "show")]


class LinuxRoot(LinuxTree):
    def test_a_good_update_runs_the_checked_installer_and_reports_ok(self):
        r = self.go()
        self.assertEqual((r["result"], r["code"], r["from"], r["to"]), ("ok", "", OLD, NEW))
        self.assertEqual(self.status(), r)
        self.assertEqual(sorted(r), ["at", "code", "from", "id", "result", "to"], "the same fields as on Windows")
        staging = os.path.join(self.P["state"], "staging-" + NEW)
        self.assertEqual(self.cmds[0], ["env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "bash",
                                        os.path.join(staging, "install.sh"), "--self-update"])
        self.assertEqual(self.install_timeout, 600)
        self.assertEqual(self.systemctl(), [], "nothing stopped, nothing restored")
        self.assertEqual(sorted(os.listdir(self.P["state"])), ["backup.tar"], "download and unpacked files are gone")
        self.assertGreaterEqual(self.t - 5000, 60, "it watched the dashboard for a minute")
        self.assertEqual(self.snap()["usr/es/dashboard/dashboard.py"], dash_py(NEW).encode())
        self.assertEqual(self.snap()["opt/.easyserver/settings.json"], b"{}", "root writes nothing into the data folder")
        if os.name == "posix":
            self.assertEqual(os.stat(self.P["state"]).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(os.path.join(self.P["state"], "backup.tar")).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.join(self.P["etc"], "self-update.json")).st_mode & 0o777, 0o644)

    def test_the_backup_never_holds_the_key(self):
        import tarfile
        self.go()
        with tarfile.open(os.path.join(self.P["state"], "backup.tar")) as tar:
            names = tar.getnames()
        self.assertIn("es/dashboard/dashboard.py", names)
        self.assertIn("es/control.py", names)
        self.assertIn("etc/install.env", names)
        self.assertIn("units/beammp-dashboard.service", names)
        self.assertIn("units/beammp-control.path", names)
        self.assertIn("plugin/main/main.lua", names)
        self.assertIn("plugin/servers/two/main.lua", names)
        self.assertNotIn("units/ssh.service", names)
        self.assertFalse([n for n in names if "master" in n or "settings" in n], names)

    def rolled_back(self, code):
        r = self.go()
        self.assertEqual((r["result"], r["code"], r["from"], r["to"]), ("rolled_back", code, OLD, NEW))
        self.assertEqual(self.status(), r)
        self.assertEqual(self.systemctl(), ["stop beammp-dashboard", "daemon-reload", "start beammp-dashboard"])
        after = self.snap()
        self.assertEqual(sorted(after), sorted(self.before), "no file more, no file less")
        self.assertEqual(after, self.before, "scripts, units, install.env and the plugin are 1.17.0 again")
        self.assertFalse(os.path.exists(os.path.join(self.P["state"], "staging-" + NEW)))

    def test_a_dashboard_that_never_comes_up_is_rolled_back(self):
        self.boot_says = "old"
        self.rolled_back("no_boot")
        self.assertLess(self.t - 5000, 120)

    def test_a_dashboard_without_boot_txt_is_rolled_back(self):
        self.boot_says = "nothing"
        self.rolled_back("no_boot")

    def test_a_boot_txt_left_from_an_earlier_try_does_not_count(self):
        """boot.txt says 1.18.0, but it was written by a process that is long gone (root can't delete the file)."""
        self.main_pid = "9999"
        self.rolled_back("no_boot")
        self.assertIn(["systemctl", "show", "beammp-dashboard", "-p", "MainPID", "--value"], self.cmds)
        self.assertGreaterEqual(self.t - 5000, 90, "it waited the full time for the real one")

    def test_boot_txt_counts_once_systemd_runs_that_process(self):
        pids = ["0", "9999", "4321"]             # not started yet, then a first try that died, then the one that wrote boot.txt
        real = self.fake_run

        def run(cmd, timeout=60):
            r = real(cmd, timeout)
            if "MainPID" in cmd:
                r.stdout = (pids.pop(0) if len(pids) > 1 else pids[0]) + "\n"
            return r
        r = self.go(run=run)
        self.assertEqual((r["result"], r["code"]), ("ok", ""))
        self.assertEqual(pids, ["4321"])

    def test_a_dashboard_that_keeps_restarting_is_rolled_back(self):
        self.restarts = ["0", "2"]
        self.rolled_back("died")

    def test_a_dashboard_that_stops_is_rolled_back(self):
        self.active = ["active", "active", "failed"]
        self.rolled_back("died")
        self.assertLess(self.t - 5000, 30, "noticed soon")

    def test_a_failing_installer_is_rolled_back(self):
        self.installer_rc = 1
        self.rolled_back("install_failed")

    def test_an_installer_that_hangs_is_rolled_back(self):
        real = self.fake_run

        def hang(cmd, timeout=60):
            real(cmd, timeout)
            if cmd[0] == "env":
                raise subprocess.TimeoutExpired(cmd, timeout)
            return mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(self, "fake_run", hang):
            self.rolled_back("install_timeout")

    def test_the_real_installer_run_is_in_a_group_of_its_own(self):
        seen = []

        def run(cmd, timeout=60, group=False):
            seen.append((cmd[0], timeout, group))
            return self.fake_run(cmd, timeout)
        with mock.patch.object(S, "_run", run):
            r = self.go(run=None)
        self.assertEqual(r["result"], "ok")
        self.assertEqual(seen[0], ("env", 600, True), "the installer: 10 minutes, then it and its children are killed")
        self.assertEqual(set(s[2] for s in seen[1:]), {False}, "systemctl calls are plain")

    def test_a_timeout_kills_the_whole_group_before_it_is_reported(self):
        order = []
        proc = mock.Mock(pid=31337, returncode=None)

        def wait(timeout=None):
            order.append("wait %s" % (timeout,))
            if timeout is not None:
                raise subprocess.TimeoutExpired("bash", timeout)
            return -9
        proc.wait.side_effect = wait
        with mock.patch.object(S.subprocess, "Popen", return_value=proc) as popen, \
                mock.patch.object(S.os, "killpg", create=True, side_effect=lambda pid, sig: order.append("killpg %d %d" % (pid, sig))):
            with self.assertRaises(subprocess.TimeoutExpired):
                S._run(["bash", "install.sh"], timeout=600, group=True)
        self.assertEqual(order, ["wait 600", "killpg 31337 9", "wait None"], "killed and gone before anyone restores files")
        self.assertIs(popen.call_args[1]["start_new_session"], True)
        self.assertEqual(popen.call_args[1]["stdin"], subprocess.DEVNULL)
        proc.kill.assert_not_called()
        # the group is already gone, or this is not a system with process groups: kill the one we know
        for err in (ProcessLookupError(3, "No such process"), AttributeError("killpg")):
            proc.kill.reset_mock()
            with mock.patch.object(S.subprocess, "Popen", return_value=proc), \
                    mock.patch.object(S.os, "killpg", create=True, side_effect=err):
                self.assertRaises(subprocess.TimeoutExpired, S._run, ["bash"], timeout=1, group=True)
            proc.kill.assert_called_once_with()

    def test_run_gives_back_exit_code_and_output(self):
        code = "import sys; print('to stdout'); print('to stderr', file=sys.stderr); sys.exit(3)"
        for group in (False, True):
            r = S._run([sys.executable, "-I", "-c", code], timeout=60, group=group)
            self.assertEqual(r.returncode, 3, group)
            self.assertIn("to stdout", r.stdout)
            self.assertIn("to stderr", r.stdout + r.stderr)

    @unittest.skipUnless(hasattr(os, "killpg"), "needs process groups (Linux)")
    def test_a_timeout_really_kills_the_children(self):
        mark = self.path("child-was-here")
        script = "(sleep 2; touch '%s') & sleep 30" % mark
        import time
        t = time.time()
        self.assertRaises(subprocess.TimeoutExpired, S._run, ["bash", "-c", script], timeout=1, group=True)
        self.assertLess(time.time() - t, 10)
        time.sleep(3)
        self.assertFalse(os.path.exists(mark), "the background child died with the installer")

    def refused(self, code, written=True, **kw):
        r = self.go(**kw)
        self.assertEqual((r["result"], r["code"]), ("failed", code))
        self.assertEqual(self.cmds, [], "no command was run")
        self.assertEqual(self.snap(), self.before, "nothing was changed")
        self.assertEqual(self.status(), r if written else None)
        return r

    def test_only_root_and_only_from_a_file_nobody_else_can_change(self):
        self.net = FakeNet()
        self.refused("not_root", written=False, euid=lambda: 1000)

        class GroupWritable:
            st_uid, st_gid, st_mode = 0, 1000, 0o40775

        class Stranger:
            st_uid, st_gid, st_mode = 1000, 0, 0o40755
        es = os.path.realpath(self.path("usr", "es"))
        # the dashboard is told why (the result folder is root's own, wherever the script lies)
        r = self.refused("unsafe_path", stat=lambda p: GroupWritable if p == es else RootStat)
        self.assertEqual((r["from"], r["to"]), (None, NEW))
        self.refused("unsafe_path", stat=lambda p: Stranger if p == os.path.dirname(es) else RootStat)
        self.refused("unsafe_path", stat=lambda p: Stranger if p.endswith("selfupdate.py") else RootStat)
        os.remove(os.path.join(self.P["etc"], "self-update.json"))
        # ... unless that folder is not safe either: then nothing is written anywhere
        self.refused("unsafe_path", written=False, stat=lambda p: Stranger)
        etc = os.path.realpath(self.P["etc"])
        self.refused("unsafe_path", written=False, stat=lambda p: GroupWritable if p in (es, etc) else RootStat)
        self.assertEqual(self.net.seen, [], "GitHub was not even asked")
        self.assertFalse(os.path.exists(self.P["state"]))

    def test_debians_usr_local_is_fine(self):
        """Debian ships /usr/local and /usr/local/lib as root:staff, mode 2775. Nobody is in staff."""
        class Staff:
            st_uid, st_gid, st_mode = 0, 50, 0o42775

        class RootGroup:
            st_uid, st_gid, st_mode = 0, 0, 0o40775

        class Users:
            st_uid, st_gid, st_mode = 0, 100, 0o40775

        class Person:
            st_uid, st_gid, st_mode = 0, 1000, 0o40775
        target = self.path("usr", "es", "selfupdate.py")
        usr = os.path.realpath(self.path("usr"))
        asked = []

        def nobody(gid):
            asked.append(gid)
            return []
        with mock.patch.object(S, "_group_members", nobody):
            self.assertTrue(S.root_owned(target, lambda p: Staff if p == usr else RootStat))
            self.assertEqual(asked, [50])
            self.assertTrue(S.root_owned(target, lambda p: RootGroup if p == usr else RootStat), "root's own group")
            self.assertFalse(S.root_owned(target, lambda p: Person if p == usr else RootStat), "a person's group")
            self.assertEqual(asked, [50], "no need to look those up")
            r = self.go(stat=lambda p: Staff if p == usr else RootStat)
            self.assertEqual((r["result"], r["code"]), ("ok", ""), "the update runs on stock Debian")
        with mock.patch.object(S, "_group_members", lambda gid: ["alice"]):
            self.assertFalse(S.root_owned(target, lambda p: Staff if p == usr else RootStat), "someone was added to staff")
            self.assertFalse(S.root_owned(target, lambda p: Users if p == usr else RootStat))
        with mock.patch.object(S, "_group_members", lambda gid: None):
            self.assertFalse(S.root_owned(target, lambda p: Staff if p == usr else RootStat), "can't tell who is in it: no")

    @unittest.skipUnless(os.name == "posix", "needs Linux")
    def test_group_members_reads_the_real_groups(self):
        import grp
        import pwd
        me = pwd.getpwuid(os.getuid())
        if me.pw_uid != 0:
            self.assertIn(me.pw_name, S._group_members(me.pw_gid), "a main group counts too")
        self.assertIsNone(S._group_members(max(g.gr_gid for g in grp.getgrall()) + 12345), "no such group")
        self.assertNotIn("root", S._group_members(0))

    def test_root_owned_checks_every_folder_up_to_the_top(self):
        seen = []

        def st(p):
            seen.append(p)
            return RootStat
        target = self.path("usr", "es", "selfupdate.py")
        self.assertTrue(S.root_owned(target, st))
        self.assertEqual(seen[0], os.path.realpath(target))
        self.assertEqual(seen[-1], os.path.dirname(seen[-1]), "the last one checked is the root folder")
        self.assertGreater(len(seen), 3)

        class OtherWritable:
            st_uid, st_gid, st_mode = 0, 0, 0o40757

        class OnlyOtherWritable:
            st_uid, st_gid, st_mode = 0, 0, 0o40707
        self.assertFalse(S.root_owned(target, lambda p: OtherWritable if p == seen[-2] else RootStat))
        self.assertFalse(S.root_owned(target, lambda p: OnlyOtherWritable if p == seen[0] else RootStat))

        def gone(p):
            raise OSError("no such file")
        self.assertFalse(S.root_owned(target, gone))

    def test_it_installs_only_the_version_it_was_asked_for_and_only_the_newest(self):
        self.refused("wrong_version", version="1.17.5")
        self.offer(release_files("linux", "1.19.0"), "1.19.0")
        self.refused("wrong_version")
        self.net.seen[:] = []
        for junk in ("1.18", "v1.18.0", "1.18.0; rm -rf /", "../1.18.0", None, 1, "\u0661.\u0661\u0668.\u0660", "1.18.\u0660",
                     "1.18.0\n"):
            self.assertEqual(self.go(version=junk)["code"], "bad_version", repr(junk))
        self.assertEqual(self.cmds, [])
        self.assertEqual(self.net.seen, [], "GitHub is not asked about a version that is not one")

    def test_it_judges_the_release_itself(self):
        self.offer(release_files("linux", OLD), OLD)
        self.refused("not_newer", version=OLD)
        body = make_zip(release_files("linux"))
        meta = release("linux", body=body, prerelease=True)
        self.net = FakeNet({S.API_URL: json.dumps(meta).encode(), meta["assets"][1]["browser_download_url"]: body})
        self.refused("prerelease")
        meta = release("linux", body=body, asset={"digest": None})
        self.net = FakeNet({S.API_URL: json.dumps(meta).encode(), meta["assets"][1]["browser_download_url"]: body})
        self.refused("no_digest")
        meta = release("linux", body=body)
        self.net = FakeNet({S.API_URL: json.dumps(meta).encode(), meta["assets"][1]["browser_download_url"]: body + b"x"})
        self.refused("bad_size")
        self.net = FakeNet()
        self.refused("network")
        self.assertEqual(os.listdir(self.P["state"]), [], "nothing left in the staging folder")

    def test_releases_that_need_the_installer_are_left_alone(self):
        self.offer(release_files("linux", auto=False))
        self.refused("needs_installer")
        f = release_files("linux")
        f["install.sh"] = "#!/usr/bin/env bash\n# an installer from before self-update\necho '%s'\n" % S.SELFUPDATE_MARK
        self.offer(f)
        self.refused("needs_installer")
        f = release_files("linux")
        del f["install.sh"]
        self.offer(f)
        self.refused("needs_installer")

    def test_without_a_known_installed_version_nothing_happens(self):
        write(os.path.join(self.P["etc"], "install.env"), "ASSET=x\n")
        self.before = self.snap()
        self.refused("not_installed")

    def test_read_env(self):
        self.assertEqual(S.read_env(os.path.join(self.P["etc"], "install.env")),
                         {"ASSET": "BeamMP-Server.ubuntu.22.04.x86_64", "EASY_VERSION": OLD, "SELF_UPDATE": "1"})
        self.assertEqual(S.read_env(self.path("nope")), {})

    @unittest.skipUnless(S._SAFE_FDS and hasattr(os, "symlink"), "needs Linux")
    def test_root_does_not_follow_links_in_the_game_servers_folders(self):
        secret = self.path("etc", "master.key")
        plug = os.path.join(self.P["install"], "Resources", "Server", "EasyServerStats")
        os.remove(os.path.join(plug, "main.lua"))
        os.symlink(secret, os.path.join(plug, "main.lua"))                       # a planted link instead of the plugin
        self.assertIsNone(S._plugin_read(self.P["install"], list(S.PLUGIN_DIRS)))
        two = os.path.join(self.P["install"], "servers", "two", "Resources")
        shutil.rmtree(two)
        os.symlink(self.path("etc"), two)                                        # a planted link instead of a folder
        self.assertIsNone(S._plugin_read(self.P["install"], ["servers", "two"] + list(S.PLUGIN_DIRS)))
        self.assertFalse(S._plugin_write(self.P["install"], ["servers", "two"] + list(S.PLUGIN_DIRS), b"x", 0o644, os.getuid(), os.getgid()))
        os.remove(os.path.join(plug, "main.lua"))
        os.symlink(secret, os.path.join(plug, "main.lua"))
        self.assertTrue(S._plugin_write(self.P["install"], list(S.PLUGIN_DIRS), b"-- back\n", 0o664, os.getuid(), os.getgid()))
        self.assertEqual(read(secret), b"secret key", "the link was replaced, not written through")
        self.assertFalse(os.path.islink(os.path.join(plug, "main.lua")))
        self.assertEqual(read(os.path.join(plug, "main.lua")), b"-- back\n")
        os.link(secret, os.path.join(plug, "second-name"))
        os.replace(os.path.join(plug, "second-name"), os.path.join(plug, "main.lua"))
        self.assertIsNone(S._plugin_read(self.P["install"], list(S.PLUGIN_DIRS)), "a file with two names is not read")


# ----------------------------------------------------------------------------- the release side
class MakeManifest(Tmp):
    def setUp(self):
        Tmp.setUp(self)
        import make_manifest
        self.M = make_manifest
        for platform in ("windows", "linux"):
            for name, data in release_files(platform).items():
                if name != S.MANIFEST:
                    write(self.path(platform, *name.split("/")), data)
            write(self.path(platform, "dashboard", "ui", "src", "app.jsx"), "not zipped")
            write(self.path(platform, "dashboard", "__pycache__", "dashboard.cpython-313.pyc"), b"\0")
        write(self.path("windows", "install.ps1"),
              "$EasyVersion  = '1.18.0'\n$PythonUrl    = 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip'\n")
        write(self.path("release", "selfupdate-flags.json"), '{"auto": true}')

    def test_windows_and_linux_manifests(self):
        self.assertEqual(self.M.build("windows", self.tmp),
                         {"format": 1, "version": NEW, "platform": "windows", "auto": True, "python": "3.13",
                          "guard_sha256": hashlib.sha256(GUARD).hexdigest()})
        self.assertEqual(self.M.build("linux", self.tmp), {"format": 1, "version": NEW, "platform": "linux", "auto": True})
        write(self.path("release", "selfupdate-flags.json"), '{"auto": false}')
        self.assertIs(self.M.build("linux", self.tmp)["auto"], False)

    def test_a_file_the_updater_would_not_install_stops_the_release(self):
        for stray in ("dashboard/helper.txt", "dashboard/newmodule/x.py", "new-script.ps1", "dashboard/lang/english.json"):
            write(self.path("windows", *stray.split("/")), "x")
            with self.assertRaises(ValueError) as c:
                self.M.build("windows", self.tmp)
            self.assertIn(stray, str(c.exception))
            os.remove(self.path("windows", *stray.split("/")))
        self.M.build("windows", self.tmp)

    def test_other_reasons_to_stop(self):
        write(self.path("release", "selfupdate-flags.json"), '{"auto": "yes"}')
        self.assertRaises(ValueError, self.M.build, "windows", self.tmp)
        write(self.path("release", "selfupdate-flags.json"), '{"auto": true}')
        write(self.path("linux", "install.sh"), "#!/usr/bin/env bash\necho no mark\n")
        self.assertRaises(ValueError, self.M.build, "linux", self.tmp)
        write(self.path("windows", "install.ps1"), "$EasyVersion = '1.18.0'\n")
        self.assertRaises(ValueError, self.M.build, "windows", self.tmp)
        os.remove(self.path("windows", "dashboard", "selfupdate.py"))
        self.assertRaises(ValueError, self.M.build, "windows", self.tmp)
        self.assertRaises(ValueError, self.M.build, "mac", self.tmp)

    def test_the_real_dashboard_folder_is_fully_covered(self):
        """Every file a release ships in dashboard/ is one a self-update installs (or a known installer-only one)."""
        allow = S.allowlist("windows")
        names = ["dashboard/" + n for n in self.M.files_in(os.path.join(ROOT, "dashboard")) if not n.startswith("ui/")]
        stray = [n for n in names if not any(p.fullmatch(n) for p in allow) and n != "dashboard/lang/README.md"]
        self.assertEqual(stray, [])
        self.assertIn("dashboard/selfupdate.py", names)
        self.assertEqual([p.pattern for p in S.allowlist("linux")][:3], [p.pattern for p in allow][:3])

    def test_the_real_flags_file_and_python_line(self):
        with open(os.path.join(ROOT, "release", "selfupdate-flags.json"), encoding="utf-8") as f:
            self.assertIsInstance(json.load(f)["auto"], bool)
        with open(os.path.join(ROOT, "windows", "install.ps1"), encoding="utf-8-sig", errors="replace") as f:
            self.assertTrue(re.search(r"^\$PythonUrl\s*=\s*'[^']*/python-(\d+\.\d+)\.\d+-embed-", f.read(), re.M))

    def test_the_release_workflow_uses_no_code_that_can_change_under_it(self):
        """What the release job uploads is installed by servers on their own, so the job itself is pinned down."""
        with open(os.path.join(ROOT, ".github", "workflows", "release.yml"), encoding="utf-8") as f:
            text = f.read()
        uses = re.findall(r"^\s*(?:-\s+)?uses:\s*(\S+)", text, re.M)
        self.assertTrue(uses)
        for u in uses:
            self.assertTrue(re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", u), "%s: GitHub's own actions only, by commit" % u)
        m = re.search(r'\[\[ "\$GITHUB_REF_NAME" =~ (\S+) \]\]', text)
        self.assertTrue(m, "the tag format is checked")
        tag = re.compile(m.group(1))
        for good in ("v1.18.0", "v0.0.1", "v123.456.789"):
            self.assertTrue(tag.search(good) and S.TAG_RE.fullmatch(good), good)
        for bad in ("v1.18", "v1.18.0.1", "1.18.0", "v1.18.0-", "v1.18.0 ", "v1234.0.0", "vx.y.z", "rolling"):
            self.assertFalse(tag.search(bad), bad)
        self.assertTrue(tag.search("v1.18.0-experimental.1"), "Experimental tags are built too (and never published)")
        self.assertIsNone(S.TAG_RE.fullmatch("v1.18.0-experimental.1"))


if __name__ == "__main__":
    unittest.main()
