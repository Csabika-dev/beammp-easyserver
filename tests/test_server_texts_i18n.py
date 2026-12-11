"""Server texts (dashboard.py) are translated in the browser like UI texts, but tools/i18n.py only reads
the UI source, so it never lists them as missing. 1.26 found ~800 of them by hand. This small check keeps a
few of them in every language file, so a lost or renamed server text shows up here.
Run:  python -m unittest tests/test_server_texts_i18n.py
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANG = ROOT / "dashboard" / "lang"

# plain literals in dashboard.py (health check, log explainer, activity log, connection doctor)
TEXTS = [
    "No AuthKey yet. The server can't start without one.",
    "Get a free key at keymaster.beammp.com and add it under Config → AuthKey.",
    "Your router didn't answer - UPnP is off or not supported.",
    "Unban them under Players → Banned players.",
    "The AuthKey was refused",
    "Only worth a look if it repeats a lot.",
]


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
