"""Dashboard translations (dashboard/lang/*.json): well-formed, placeholders kept, served without login."""
import json
import os
import re
import sys
import unittest

import harness
from harness import D, Client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG_DIR = os.path.join(ROOT, "dashboard", "lang")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import i18n  # noqa: E402


def files():
    return {f[:-5]: os.path.join(LANG_DIR, f) for f in sorted(os.listdir(LANG_DIR)) if f.endswith(".json")}


class Files(unittest.TestCase):
    def test_well_formed(self):
        self.assertGreaterEqual(set(files()), {"de", "es", "hu", "pl"})
        for code, path in files().items():
            self.assertRegex(code, r"^[a-z]{2}(-[a-z]{2})?$")
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.assertTrue(str(d.get("language", "")).strip(), code)
            self.assertIsInstance(d.get("strings"), dict, code)
            for k, v in d["strings"].items():
                self.assertIsInstance(v, str, (code, k))

    def test_placeholders_kept(self):
        """{} is filled in at runtime: a translation must use the same number of them (or numbered ones)."""
        bad = []
        for code, path in files().items():
            with open(path, encoding="utf-8") as f:
                strings = json.load(f)["strings"]
            for k, v in strings.items():
                n = k.count("{}")
                nums = [int(x) for x in re.findall(r"\{(\d+)\}", v)]
                if nums:
                    ok = all(1 <= x <= n for x in nums) and "{}" not in v
                else:
                    ok = len(re.findall(r"\{\}", v)) == n
                if not ok:
                    bad.append("%s: %r -> %r" % (code, k, v))
        self.assertEqual(bad, [])

    def test_mostly_translated(self):
        """The rest is commands, product names and examples that stay English on purpose."""
        for code, path in files().items():
            with open(path, encoding="utf-8") as f:
                strings = json.load(f)["strings"]
            self.assertGreater(i18n.coverage(strings), 0.85, code)

    def test_no_html_in_translations(self):
        """Translations are put into the page as text, but keep them free of markup anyway."""
        for code, path in files().items():
            with open(path, encoding="utf-8") as f:
                strings = json.load(f)["strings"]
            for k, v in strings.items():
                self.assertNotRegex(v, r"<\s*[a-zA-Z/!]", (code, k))


def jsx_texts(src):
    """What tools/i18n.py gives the translators for this bit of React source."""
    found = {}
    i18n.read_jsx(src, lambda t, where, text=False: i18n.add(t, where, text, into=found))
    return set(found)


class Extractor(unittest.TestCase):
    """(1.26) tools/i18n.py lists the texts the page really looks up: before, it skipped text right after a tag
    without attributes (<h2>Basics</h2>), so "missing" said 0 while hundreds of texts had no translation."""

    def test_text_after_plain_tags(self):
        got = jsx_texts('const A = () => <div><h2>Basics</h2><p>Hello <b>there</b> friend.</p>'
                        '<label className="f"><span>Max players</span></label>{n} players online {m}<br/>Last line</div>;')
        self.assertLessEqual({"Basics", "Hello", "there", "friend.", "Max players", "players online", "Last line"}, got)

    def test_code_is_not_text(self):
        got = jsx_texts('function f(a, b) { if (a > b && b < 3) return a >0 ? "x" : "y"; }\n'
                        'const B = ({ online }) => ask({ danger: online.length > 0, text: plural(online.length, "One", "{} players") });\n'
                        'const C = () => <p>{x.length > 2 ? "Many cars" : "Few"}</p>;\n'
                        'const D = () => <div className={raw ? "hidden" : ""}>{[...document.querySelectorAll("main h2, main h3")].length}</div>;')
        self.assertNotIn("0, text: online.length ? plural(online.length,", " ".join(got))
        self.assertFalse([t for t in got if re.search(r"[;=]|&&|\bplural\(", t)], got)
        self.assertNotIn("main h2, main h3", got)
        self.assertNotIn("hidden", got)
        self.assertLessEqual({"Many cars", "Few", "One", "{} players"}, got)

    def test_untranslated_parts_and_commands(self):
        """Nothing inside code, pre, .mono or data-notr (or a component that only wraps its children in one) is looked
        up by the page, and shell or chat commands are never translated."""
        got = jsx_texts('const Mono = ({ children }) => <span className="mono">{children}</span>;\n'
                        'const E = () => <div><p>Run <span className="mono">sudo beammp reset-login</span> now</p>'
                        '<pre>{"curl -fsSLO https://example.org/x.sh\\nsudo bash x.sh"}</pre><Mono>/race join</Mono>'
                        '<a data-notr>{"playit.gg ↗"}</a><code>{"Not this"}</code>'
                        '<td className="mono small">{c}</td>{"sudo apt install openssh-server"}</div>;\n'
                        'const HOWTO = [["/race join", "take part in the race"], ["/buy title Drifter", "buy a title"]];')
        self.assertLessEqual({"Run", "now", "take part in the race", "buy a title"}, got)
        for t in ("sudo beammp reset-login", "/race join", "/buy title Drifter", "playit.gg ↗", "Not this",
                  "sudo apt install openssh-server", "sudo bash x.sh"):
            self.assertNotIn(t, got)

    def test_shown_strings_attributes_and_templates(self):
        got = jsx_texts('const F = ({ on, name, x }) => <p title="Last seen" placeholder="e.g. covet">'
                        '{on ? "on" : "off"} {name || "owner"} <input placeholder={"For example D:\\\\BeamMP-Server"} />'
                        '{`First played ${x ? `sent ${x === 1 ? "1 report" : x + " reports"}` : ""}`}'
                        '{href.replace(/^https:\\/\\//, "")}<b>after the pattern</b></p>;')
        self.assertLessEqual({"Last seen", "e.g. covet", "on", "off", "owner", "{} reports",
                              "after the pattern"}, got)
        self.assertNotIn("For example D:BeamMP-Server", got)

    def test_real_texts_seen(self):
        """Texts the 1.26 check found missing from the list (playit.gg card, Wake on LAN help, login pages ...)."""
        for t in ("Basics", "Almost ready", "Tunnel through playit.gg", "Wake on LAN", "Flood protection",
                  "Stay logged in on this device", "AFK kick", "Light mode", ". Pick your login:", "your Mac"):
            self.assertIn(t, i18n.keys, t)
        for junk in ("main h2, main h3, main summary", "sudo beammp reset-login", "/race join",
                     "limactl shell easyserver -- sudo beammp reset-login"):
            self.assertNotIn(junk, i18n.keys)
        self.assertEqual([k for k in i18n.keys if "plural(" in k or "=>" in k], [])


@unittest.skipIf(D.IS_WIN, "live tests run on Linux")
class Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()

    def test_index_and_files_without_login(self):
        c = Client(self.base)
        st, d = c.call("/lang/index.json")[:2]
        self.assertEqual(st, 200)
        codes = {x["code"]: x["name"] for x in d["languages"]}
        self.assertEqual(codes.get("de"), "Deutsch")
        self.assertEqual(codes.get("hu"), "Magyar")
        st, d = c.call("/lang/pl.json")[:2]
        self.assertEqual(st, 200)
        self.assertIn("Zapisz", d["strings"].values())

    def test_only_language_files(self):
        c = Client(self.base)
        for p in ("/lang/xx.json", "/lang/../dashboard.py", "/lang/de.json.bak", "/lang/README.md", "/lang/%2e%2e/data.json"):
            self.assertNotEqual(c.call(p)[0], 200, p)


if __name__ == "__main__":
    unittest.main()
