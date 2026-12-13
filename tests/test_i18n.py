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


def holes_ok(k, v):
    """The {} rule for "strings" (the same rule is in the wave T helper merge_lang.py). Numbered holes ({1} {2})
    may skip any hole. No hole at all is fine when every hole of the English stands right after a letter: those
    are plural endings ("mod{}" = "mod" or "mods"), which a language that does not build plurals with an ending
    leaves out. Otherwise the translation has as many {} as the English."""
    n = k.count("{}")
    nums = [int(x) for x in re.findall(r"\{(\d+)\}", v)]
    if nums:
        return all(1 <= x <= n for x in nums) and "{}" not in v
    m = len(re.findall(r"\{\}", v))
    if m == 0 and n and all(i > 0 and k[i - 1].isalpha() for i in (x.start() for x in re.finditer(r"\{\}", k))):
        return True
    return m == n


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
                if not holes_ok(k, v):
                    bad.append("%s: %r -> %r" % (code, k, v))
        self.assertEqual(bad, [])

    def test_holes_rule(self):
        """(1.27) The rule itself: a plural ending ("mod{}") may be left out, nothing else gets looser."""
        self.assertTrue(holes_ok("Backed up {} server{}.", "{} Server{} gesichert."))       # same number of {}
        self.assertTrue(holes_ok("Backed up {} server{}.", "{1} Server gesichert."))        # numbered: may skip any
        self.assertTrue(holes_ok("Mod update{} available", "Mod-Updates verfügbar"))        # only hole is the ending
        self.assertTrue(holes_ok("Mod update{} available", "Dostępne aktualizacje modów{1}"))
        self.assertTrue(holes_ok("Mod{} updated by{} itself", "Mods aktualisiert"))         # every hole after a letter
        self.assertFalse(holes_ok("Backed up {} server{}.", "Server gesichert."))           # the number is lost
        self.assertFalse(holes_ok("Backed up {} server{}.", "{} Server gesichert."))        # unnumbered: same count
        self.assertFalse(holes_ok("Server {}", "Server"))                                   # not after a letter
        self.assertFalse(holes_ok("Mod update{} available", "{} {}"))
        self.assertFalse(holes_ok("Port {}", "{1} {2}"))
        self.assertFalse(holes_ok("Port {}", "{0} port"))
        self.assertFalse(holes_ok("Port {}", "{1} {} port"))
        self.assertTrue(holes_ok("Players", "Spieler"))
        self.assertFalse(holes_ok("Players", "Spieler {}"))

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


def server_texts(src):
    """What tools/i18n.py lists as server texts for this bit of made-up Python source."""
    return set(i18n.server_texts(src=src))


class ServerExtractor(unittest.TestCase):
    """(1.27) tools/i18n.py also lists the texts the server sends to the page, written the way tr() matches them."""

    def test_holes(self):
        got = server_texts(
            'def h(self, n, name, e):\n'
            '    self.fail(400, "Only %d of %s are free" % (n, name))\n'
            '    self.fail(400, f"Saved {name} with {n:.1f} MB")\n'
            '    self.fail(400, "Pick {} for {x}".format(n, x=name))\n'
            '    self.fail(400, "Couldn\'t reach " + name + " right now")\n'
            '    self.fail(400, "Disk is 90%% full on %(host)s" % {"host": name})\n'
            '    self.fail(400, "{{Braces}} stay for {}".format(n))\n'
            '    self.fail(400, f"{{literal}} and {name}")\n')
        self.assertLessEqual({"Only {} of {} are free", "Saved {} with {} MB", "Pick {} for {}",
                              "Couldn't reach {} right now", "Disk is 90% full on {}", "{Braces} stay for {}",
                              "{literal} and {}"}, got)

    def test_both_sides_of_a_choice(self):
        got = server_texts(
            'def h(self, ok, w, msg):\n'
            '    self.fail(400, "It worked" if ok else "It did not work")\n'
            '    raise ValueError(msg or "Something went wrong")\n'
            '    APP.notifier.add("x", "Access from the internet turned " + ("on" if w else "off"), "Done.")\n')
        self.assertLessEqual({"It worked", "It did not work", "Something went wrong", "Access from the internet turned on",
                              "Access from the internet turned off", "Done."}, got)
        self.assertNotIn("Access from the internet turned {}", got)

    def test_helpers_and_names(self):
        """A local function whose parameter goes straight into a sink is followed; a name gives the strings
        assigned to it in the same function or at the top of the file."""
        got = server_texts(
            'TOP_MSG = "Set the key first."\n'
            'def report():\n'
            '    out = []\n'
            '    def f(state, title, text):\n'
            '        out.append({"title": title, "text": text})\n'
            '    f("fail", "The server is off", "Start it on the Overview page.")\n'
            '    f("ok", "Key", TOP_MSG)\n'
            '    st = {}\n'
            '    st["error"] = st.get("error") or "The router did not answer."\n'
            '    gw, st["note"] = None, "Nothing found on the network."\n'
            '    msg = "That name is taken"\n'
            '    activity("me", msg)\n'
            '    return out\n')
        self.assertLessEqual({"The server is off", "Start it on the Overview page.", "Set the key first.", "Key",
                              "The router did not answer.", "Nothing found on the network.", "That name is taken"}, got)
        self.assertNotIn("fail", got)

    def test_not_taken(self):
        """A docstring, a log line, a game text ("welcome") and plain code strings are not server texts."""
        got = server_texts(
            'def h(self):\n'
            '    """Checks the server and says what is wrong."""\n'
            '    log("Starting the check now")\n'
            '    sys.stderr.write("Something broke here\\n")\n'
            '    cfg = {"welcome": "Welcome to the server!", "mode": "fast", "messages": ["Have fun driving"]}\n'
            '    x = {"error": "bad_value_id"}\n'
            '    return cfg\n')
        self.assertEqual(got, set())

    def test_tables_and_skip(self):
        got = server_texts(
            'PERM_GROUPS = [("players", "Players", "Kick and ban people")]\n'
            'def discord_card():\n'
            '    return {"title": "Only in Discord"}\n')
        self.assertLessEqual({"Players", "Kick and ban people", "Only in Discord"}, got)
        self.assertNotIn("players", got)
        skipped = set(i18n.server_texts(src='def discord_card():\n    return {"title": "Only in Discord"}\n'
                                            'def page():\n    return {"title": "On the page", "note": "Kept English"}\n',
                                        skip=({"Kept English"}, {"discord_card"})))
        self.assertEqual(skipped, {"On the page"})

    def test_choice_that_can_be_empty_is_written_out(self):
        """(1.27 review) tr() on the page can not match an empty {} hole, so "%s" filled with "" or a phrase gives
        each full text; a plural ending and an `x or ""` fallback stay a hole."""
        got = server_texts(
            'def h(self, win, n, err, name):\n'
            '    self.fail(400, "Press Turn on next to the adapter%s." % (" and click Yes" if win else ""))\n'
            '    self.fail(400, "%d problem%s found" % (n, "" if n == 1 else "s"))\n'
            '    self.fail(400, "Removed %s from %s." % (name, err or ""))\n')
        self.assertLessEqual({"Press Turn on next to the adapter and click Yes.", "Press Turn on next to the adapter.",
                              "{} problem{} found", "Removed {} from {}."}, got)
        self.assertNotIn("Press Turn on next to the adapter{}.", got)
        self.assertNotIn("Removed {} from .", got)

    def test_holes_side_by_side_are_kept(self):
        """(1.27 review) "%s %s" stays "{} {}" (as the 1.26 keys are written), not merged into one hole."""
        got = server_texts('def h(self, a, b):\n    self.fail(400, "Lua script %s %s" % (a, b))\n'
                           '    self.fail(400, "\\\\%s%s is not a character" % (a, b))\n')
        self.assertLessEqual({"Lua script {} {}", "\\{}{} is not a character"}, got)

    def test_skip_file_with_bom(self):
        """(1.27 review) A skip file saved with a BOM (Windows Notepad) still reads its first line."""
        import tempfile
        d = tempfile.mkdtemp(prefix="es-i18n-skip-")
        p = os.path.join(d, "skip.txt")
        with open(p, "w", encoding="utf-8-sig") as f:
            f.write("bad id\r\n# a comment\r\n@discord_card\r\n  Lua script {} {}  \r\n")
        try:
            self.assertEqual(i18n.read_skip(p), ({"bad id", "Lua script {} {}"}, {"discord_card"}))
        finally:
            os.remove(p); os.rmdir(d)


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
