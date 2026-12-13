"""Server texts (dashboard.py) are translated in the browser like UI texts. 1.26 found ~800 of them by hand;
since 1.27 tools/i18n.py finds them itself (server_texts()). This checks a few of them in every language file,
that the sweep still finds the texts it must find (recall), that the skip file is not stale and (once switched
on) that every server text has a translation in every language.
Run:  python -m unittest tests/test_server_texts_i18n.py
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import json
import os
import pathlib
import re
import subprocess
import sys
import unittest

# (1.27) The strict check below is switched on in the 1.27 translation step (wave T), after the new texts of
# all 1.27 features are translated. Until then other builders add server texts that have no translation yet.
STRICT_ON = True

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANG = ROOT / "dashboard" / "lang"
sys.path.insert(0, str(ROOT / "tools"))
import i18n  # noqa: E402

# plain literals in dashboard.py (health check, log explainer, activity log, connection doctor)
TEXTS = [
    "No AuthKey yet. The server can't start without one.",
    "Get a free key at keymaster.beammp.com and add it under Config → AuthKey.",
    "Your router didn't answer - UPnP is off or not supported.",
    "Unban them under Players → Banned players.",
    "The AuthKey was refused",
    "Only worth a look if it repeats a lot.",
]


# One text per kind of place the sweep reads (1.27): each must stay in server_texts(). A text that moves or is
# reworded: put its new wording here.
RECALL = TEXTS + [
    "Wrong password or two-step code",                                     # self.fail(...)
    "Backup failed",                                                       # notifier.add title
    "Couldn't back up {}. Check that the disk isn't full.",                # notifier.add message with %s
    "Logged in (remembered device)",                                       # activity(...)
    "Telegram said {}: {}",                                                # raise ... % (a, b)
    "Allow-list turned on", "Allow-list turned off",                       # "..." + ("on" if x else "off")
    "Copy the line into a search engine or the BeamMP forum/Discord. A diagnostic report (Health page) helps "
    "others help you.",                                                    # LOG_RULES what to do
    "The computer is connected to the router with a cable ({}).",          # wol_score why (inner add)
    "Check that the relay (playit.gg / VPN / VPS tunnel) is running - the Health page has details.",   # health_report fix
    "Nobody can join until it's started (Overview → Server control).",     # connection_doctor f(...)
    "ClamAV antivirus: {}",                                                # modscan.py return "blocked", [...]
    "runs system commands (os.execute)",                                   # modscan.py LUA_PATTERNS
    "{} connections in {} minutes, never stayed to play",                  # guard.py "why"
    "Kick, mute, ban, unban, who can join",                                # PERM_GROUPS
    "No limits - every car and prop is allowed.",                          # VEH_PRESETS
    "Race track, countdowns, records, strict anti-spam and no AFK cars on track",   # TEMPLATES about
    "Press Turn on next to the adapter and click Yes on the Windows permission prompt.",   # "%s" % (phrase or "")
    "Lua script {} {}",                                                    # two holes side by side stay two
    "Ordinary sedans, hatchbacks, wagons, SUVs, vans and pickups from the 1960s to today, like a real street.",  # modpacks.json
    # 1.27 high-ping kick (wave T may move them up to TEXTS once they are translated)
    "Pick a ping limit between 150 and 700 ms. BeamMP reports no ping above 800 ms.",   # self.fail(...) in post_pingkick
    "Dropped {} (ping about {} ms, limit {} ms)",                          # activity(...) % (a, b, c) in the event reader
]


class ServerSweep(unittest.TestCase):
    """(1.27) tools/i18n.py lists the texts the server sends to the page."""

    @classmethod
    def setUpClass(cls):
        cls.found = i18n.server_texts()
        cls.wanted = i18n.server_wanted()

    def test_recall(self):
        missed = [t for t in RECALL if t not in self.found]
        self.assertEqual(missed, [], "tools/i18n.py no longer finds these server texts")

    def test_where_is_file_and_line(self):
        for t in RECALL:
            self.assertRegex(self.found[t], r"^(dashboard\.py|modscan\.py|guard\.py|modpacks\.json):\d+$", t)
        self.assertTrue(self.found["{} connections in {} minutes, never stayed to play"].startswith("guard.py:"))
        self.assertTrue(self.found["runs system commands (os.execute)"].startswith("modscan.py:"))

    def test_no_junk(self):
        """Docstrings, log lines, game texts and code are not server texts."""
        for t in self.found:
            self.assertNotRegex(t, r"^(def |import |SELECT |/api/)", t)
        self.assertNotIn("Content-Type", self.found)

    def test_skip_list_not_stale(self):
        """Every text in tools/server_texts_skip.txt is still found, and every @function still exists."""
        texts, funcs = i18n.read_skip()
        self.assertEqual(sorted(t for t in texts if t not in self.found), [],
                         "skip file lines the sweep no longer finds: remove them from tools/server_texts_skip.txt")
        self.assertEqual(sorted(funcs - i18n.server_function_names()), [],
                         "@functions in tools/server_texts_skip.txt that no longer exist")
        for t in texts:
            self.assertNotIn(t, self.wanted)
        self.assertNotIn("bad JSON", self.wanted)

    @unittest.skipUnless(STRICT_ON, "switched on in the 1.27 translation step")
    def test_every_server_text_translated(self):
        """Every server text (minus the skip file) is a non-empty key in every language file."""
        files = sorted(LANG.glob("*.json"))
        self.assertGreaterEqual(len(files), 10)
        bad = []
        for f in files:
            strings = json.loads(f.read_text(encoding="utf-8"))["strings"]
            for t, where in sorted(self.wanted.items(), key=lambda kv: kv[1]):
                v = strings.get(t)
                if not (isinstance(v, str) and v.strip()):
                    bad.append("%s: %s  %s" % (f.stem, where, t))
        if bad:   # (self.fail, not assertEqual: a list diff of 100 000 characters would hide the message)
            self.fail("%d server texts without a translation (python3 tools/i18n.py server <lang>):\n" % len(bad)
                      + "\n".join(bad[:60]) + ("\n... and %d more" % (len(bad) - 60) if len(bad) > 60 else ""))

    def test_server_command_output(self):
        """`i18n.py server de` prints FILE:LINE<TAB>text in UTF-8 (also into a pipe or file on Windows)."""
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "i18n.py"), "server", "de"], capture_output=True,
                           env=env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-2000:])
        out = r.stdout.decode("utf-8")
        de = json.loads((LANG / "de.json").read_text(encoding="utf-8"))["strings"]
        for line in out.splitlines():
            self.assertRegex(line, r"^(dashboard\.py|modscan\.py|guard\.py|modpacks\.json):\d+\t\S")
            self.assertFalse(de.get(line.split("\t", 1)[1]), line)


class ServerTextsTranslated(unittest.TestCase):
    def test_texts_still_in_dashboard_py(self):
        src = (ROOT / "dashboard" / "dashboard.py").read_text(encoding="utf-8")
        for t in TEXTS:
            self.assertIn(json.dumps(t, ensure_ascii=False), src, "no longer a plain literal in dashboard.py: " + t)

    def test_every_language_has_them(self):
        files = sorted(LANG.glob("*.json"))
        self.assertGreaterEqual(len(files), 10)
        for f in files:
            strings = json.loads(f.read_text(encoding="utf-8"))["strings"]
            for t in TEXTS:
                with self.subTest(lang=f.stem, text=t):
                    v = strings.get(t)
                    self.assertTrue(isinstance(v, str) and v.strip(), "%s: missing server text %r" % (f.name, t))
                    self.assertEqual(sorted(re.findall(r"\{\d*\}", v)), sorted(re.findall(r"\{\d*\}", t)))


if __name__ == "__main__":
    unittest.main()
