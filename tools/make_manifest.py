"""Writes selfupdate.json into a platform folder, just before the release ZIP is made from it.

  python3 tools/make_manifest.py windows
  python3 tools/make_manifest.py linux

Run it after the dashboard folder was copied in (windows/dashboard, linux/dashboard), as
.github/workflows/release.yml does. An installed EasyServer reads this file from the ZIP
before it updates itself:

  version, platform   must match what it asked for
  auto                false = this release needs the installer (admin rights), never installed by itself.
                      Comes from release/selfupdate-flags.json. Set it to false for a release that changes
                      scheduled tasks, the firewall, folder permissions, guard.ps1 handling, Python or VC++.
  python              Windows: the portable Python the installer downloads (from $PythonUrl in install.ps1)
  guard_sha256        Windows: checksum of guard.ps1 (it runs with admin rights, so a self-update can't replace it)

It also stops the release when the folder holds a file that a self-update would not deliver:
every file must be on the updater's allowlist (dashboard/selfupdate.py) or on the short list of
installer-only files below. A new kind of file needs a decision, not a silent half update.
"""
import hashlib
import json
import os
import re
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

import selfupdate as S  # noqa: E402

# In the ZIP for a fresh install or for the installer itself; a self-update never touches these.
INSTALLER_ONLY = {
    "windows": (r"install\.ps1", r"guard\.ps1", r"[A-Za-z-]+\.bat", r"README\.md", r"LICENSE", r"dashboard/lang/README\.md"),
    "linux": (r"Install BeamMP Server\.desktop", r"README\.md", r"LICENSE", r"dashboard/lang/README\.md"),
}
# Never zipped (release.yml leaves them out).
NOT_ZIPPED = (r"dashboard/ui/.*", r"(.*/)?__pycache__/.*", r".*\.pyc")
MUST_HAVE = {
    "windows": ("install.ps1", "guard.ps1", "dashboard/dashboard.py", "dashboard/selfupdate.py", "dashboard/webui.html", S.PLUGIN),
    "linux": ("install.sh", "control.py", "dashboard/dashboard.py", "dashboard/selfupdate.py", "dashboard/webui.html", S.PLUGIN),
}


def files_in(folder):
    out = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/"))
    return sorted(n for n in out if not any(re.fullmatch(p, n) for p in NOT_ZIPPED))


def build(platform, root=ROOT):
    """Check the platform folder and return its manifest. Raises ValueError with the reason."""
    if platform not in S.ASSETS:
        raise ValueError("platform must be windows or linux")
    folder = os.path.join(root, platform)
    names = files_in(folder)
    allow = S.allowlist(platform)
    stray = [n for n in names if n != S.MANIFEST and not any(p.fullmatch(n) for p in allow)
             and not any(re.fullmatch(p, n) for p in INSTALLER_ONLY[platform])]
    if stray:
        raise ValueError("a self-update would not install: %s\n(add it to the allowlist in dashboard/selfupdate.py, "
                         "or to INSTALLER_ONLY in tools/make_manifest.py)" % ", ".join(stray))
    missing = [n for n in MUST_HAVE[platform] if n not in names]
    if missing:
        raise ValueError("missing from %s/: %s (copy the dashboard folder in first)" % (platform, ", ".join(missing)))
    with open(os.path.join(folder, "dashboard", "dashboard.py"), "rb") as f:
        m = re.search(r'^EASY_VERSION = "(\d{1,3}\.\d{1,3}\.\d{1,3})"\s*$', f.read(16 * 1024).decode("utf-8", "replace"), re.M)
    if not m:
        raise ValueError('no EASY_VERSION = "x.y.z" line near the top of dashboard.py')
    try:
        with open(os.path.join(root, "release", "selfupdate-flags.json"), encoding="utf-8") as f:
            flags = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("release/selfupdate-flags.json: %s" % e)
    if not isinstance(flags, dict) or not isinstance(flags.get("auto"), bool):
        raise ValueError('release/selfupdate-flags.json must be {"auto": true} or {"auto": false}')
    man = {"format": 1, "version": m.group(1), "platform": platform, "auto": flags["auto"]}
    if platform == "windows":
        with open(os.path.join(folder, "install.ps1"), encoding="utf-8-sig", errors="replace") as f:
            py = re.search(r"^\$PythonUrl\s*=\s*'[^']*/python-(\d+\.\d+)\.\d+-embed-", f.read(), re.M)
        if not py:
            raise ValueError("can't read the Python version from $PythonUrl in install.ps1")
        man["python"] = py.group(1)
        with open(os.path.join(folder, "guard.ps1"), "rb") as f:
            man["guard_sha256"] = hashlib.sha256(f.read()).hexdigest()
    else:
        with open(os.path.join(folder, "install.sh"), encoding="utf-8", errors="replace") as f:
            if not any(line.strip() == S.SELFUPDATE_MARK for line in f):
                raise ValueError('install.sh has no "%s" line: Linux could never update itself' % S.SELFUPDATE_MARK)
    return man


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in S.ASSETS:
        print(__doc__)
        return 2
    try:
        man = build(argv[0])
    except ValueError as e:
        print("make_manifest %s: %s" % (argv[0], e), file=sys.stderr)
        return 1
    path = os.path.join(ROOT, argv[0], S.MANIFEST)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(man, f)
        f.write("\n")
    S.read_manifest(os.path.dirname(path))      # what the updater will make of it
    print("%s: %s" % (os.path.relpath(path, ROOT), json.dumps(man)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
