"""1.26 polish, Server config and Mods (plan package 5): the source of config.jsx, serverstyles.jsx, mods.jsx and
modpacks.jsx, and the built dashboard/webui.html. Checked by hand in the browser on a test copy as well."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "dashboard", "ui", "src")
FILES = ("config.jsx", "serverstyles.jsx", "mods.jsx", "modpacks.jsx")


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


def built():
    with open(os.path.join(ROOT, "dashboard", "webui.html"), encoding="utf-8") as f:
        return f.read()


class NoBrowserBoxes(unittest.TestCase):
    def test_no_confirm_or_prompt(self):
        """Every question is the dashboard's own dialog (ask), not the browser's grey box."""
        for name in FILES:
            s = src(name)
            self.assertIsNone(re.search(r"(?<![\w.])(confirm|prompt)\(", s), name)

    def test_the_mods_modal_is_the_shared_dialog(self):
        s = src("mods.jsx")
        self.assertIn("return <Dialog onClose={onClose} width={width}>{children}</Dialog>;", s)
        self.assertNotIn("createPortal", s)
        review = s[s.index("function PluginReview("):s.index("/* ---------------- server plugins")]
        self.assertIn("<Dialog title={`Install ${j.name}?`}", review)
        self.assertIn("<DialogButtons>", review)


class ConfigPage(unittest.TestCase):
    def setUp(self):
        self.s = src("config.jsx")
        self.page = self.s[self.s.index("export function Config("):]

    def test_text_file_comes_before_the_cards_and_hides_them(self):
        """B-1: the editor is right under the switch; the cards are hidden in text mode."""
        p = self.page
        self.assertLess(p.index('<textarea id="raw"'), p.index("<ServerStyles reloadPage"))
        self.assertIn('<div className={raw ? "hidden" : ""} key={"c" + page + ":" + reload}>', p)

    def test_cards_are_grouped_and_fold(self):
        """B-2 / V-5: every card is a Fold with its own id, under a group heading."""
        groups = re.findall(r'<Group title="([^"]+)" />', self.page)
        self.assertEqual(groups, ["One-click setups", "Joining the server", "Rules and moderation", "Cars",
                                  "Maps and time of day", "Chat and Discord", "Schedules", "History"])
        ids = re.findall(r'<Fold level=\{3\} id="(config-[a-z]+)"', self.s + src("serverstyles.jsx"))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 22)                  # 1.27: + config-pingkick (high-ping kick)
        self.assertIn("config-pingkick", ids)
        self.assertNotIn("<Head ", self.s)

    def test_one_save_button(self):
        """B-5 / V-14: every card has the same "Save" (only "Save key" and "Save + send test" do more)."""
        labels = set(re.findall(r">(Save[^<{]*)</button>", self.s))
        self.assertEqual(labels, {"Save", "Save key", "Save + send test"})
        for old in ("Save list", "Save map vote", "Save restarts", "Save rules", "Save rotation", "Save messages",
                    "Save events", "Save moderation", "Save cars &amp; chat", "Save join alerts", "Save changes"):
            self.assertNotIn(">" + old + "<", self.s, old)

    def test_save_error_next_to_the_button(self):
        """B-3: the reason a Save failed is shown under its button (role alert), in both views."""
        p = self.page
        self.assertIn('const saveErrBox = saveErr && <div role="alert"', p)
        self.assertIn("{!raw && saveErrBox}", p)
        self.assertIn("{raw && saveErrBox}", p)

    def test_line_numbers_only_in_the_text_file_view(self):
        """B-4."""
        self.assertIn("{showLine && i.line ?", self.s)
        self.assertIn("<Issues list={issues || d.issues} showLine={raw} />", self.page)

    def test_empty_map_lists_and_events_say_so(self):
        """B-10, B-11."""
        self.assertIn("Only one map is available. Add a map mod on the Mods page to use this.", self.s)
        self.assertIn("No events yet. Press Add event to plan one.", self.s)
        self.assertIn('<MapTicks maps={ro.available} data="rm" ticked={x => ro.maps.includes(x) || !ro.maps.length} />', self.s)

    def test_dangerous_questions_are_red(self):
        """Pattern 6: invite-only, Discord members only, AFK kick and a new port affect everyone."""
        for title in ('"Make the server invite-only?"', '"Only let in members of your Discord?"', '"Change the server port?"'):
            part = self.s[self.s.index("title: " + title):]
            self.assertIn("danger: true", part[:900], title)
        self.assertIn('ok: "Turn it on", danger: true', self.s[self.s.index("function AfkKick("):])

    def test_presets_and_templates_say_how_to_go_back(self):
        """B-8 (text part)."""
        self.assertEqual(self.s.count("go back under What changed? at the bottom of this page"), 2)

    def test_timed_remove_has_a_name(self):
        """B-16."""
        self.assertIn('aria-label="Remove this announcement"', self.s)
        self.assertNotIn(">✕</button>", self.s)


class ModsPage(unittest.TestCase):
    def setUp(self):
        self.s = src("mods.jsx")
        self.page = self.s[self.s.index("export function Mods("):]

    def test_the_list_comes_right_after_the_drop_zone(self):
        """B-19 / V-19 / B-32: the list (with its check buttons) before updates, packs and plugins."""
        p = self.page
        order = [p.index("<Uploads "), p.index('{"Your mods"}'), p.index("Check new mods"), p.index("<ModUpdates "),
                 p.index("<ReadyPacks "), p.index("<YourPacks "), p.index("<Plugins "), p.index('{"Blocked mods"}')]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("quarantine)", p)

    def test_pack_button_says_replace(self):
        """B-18."""
        self.assertIn('onClick={e => open(x.name, "save", e)}>Replace</button>', self.s)

    def test_always_and_use_map_ask_first(self):
        """B-25, B-30."""
        self.assertIn('if (v === "always" && !(await askFirst({', self.s)
        self.assertIn("title: `Switch the server to the map ${map}?`", self.s)
        self.assertIn('role="radiogroup"', self.s)        # V-18: one choice, not three switches

    def test_drop_zone_and_failed_uploads(self):
        """B-21, B-20."""
        self.assertIn('className={"drop" + (over ? " over" : "")} role="button" tabIndex={0}', self.s)
        self.assertIn('if (e.key === "Enter" || e.key === " ")', self.s)
        self.assertIn('{u.msg && <div className="bar">', self.s)
        self.assertIn('x.onerror = () => { set(id, { msg: null, bad: "Upload failed" }); res(); };', self.s)

    def test_one_set_of_badge_words(self):
        """B-29."""
        self.assertIn('clean: ["good", "Checked"], warning: ["warn", "Needs a look"], unchecked: ["", "Not checked yet"], blocked: ["bad", "Blocked"]', self.s)
        for old in ("✓ safe", "⚠ check", "💡", "🛡", "⛔"):
            self.assertNotIn(old, self.s, old)
        self.assertNotIn("May be broken here", src("modpacks.jsx"))


class Packs(unittest.TestCase):
    def test_map_packs_put_the_count_first(self):
        """V-20."""
        s = src("modpacks.jsx")
        self.assertIn("`${n} maps · about ${s}`", s)
        self.assertNotIn("`about ${s} · ${n} maps`", s)

    def test_loading_and_errors_use_the_shared_boxes(self):
        """B-31."""
        s = src("modpacks.jsx")
        self.assertNotIn("Loading the packs…", s)
        self.assertIn("<Oops inline err={pkErr}", s)
        st = src("serverstyles.jsx")
        self.assertIn("<Oops inline err={err} retry={load} />", st)
        self.assertNotIn('{"Loading…"}', st)

    def test_pack_count_says_1_pack(self):
        """Review: the ready-made packs pill counts with plural ("1 pack"), not "1 packs"."""
        s = src("modpacks.jsx")
        self.assertIn('plural(d.packs.length, "1 pack", "{} packs")', s)
        self.assertNotIn("`${(d.packs || []).length} packs`", s)


class PluginReviewBox(unittest.TestCase):
    def test_cannot_close_while_installing(self):
        """Review: Escape, a click outside or Cancel while the install runs would answer "no" although the plugin
        goes in, and the list would not reload. While busy the box waits for the answer."""
        s = src("mods.jsx")
        review = s[s.index("function PluginReview("):s.index("/* ---------------- server plugins")]
        self.assertIn("mustAnswer={busy}", review)
        self.assertIn("onClose={() => { if (!busy) onClose(false); }}", review)
        self.assertIn('data-autofocus="" disabled={busy}', review)


class Built(unittest.TestCase):
    def test_page_is_built(self):
        page = built()
        for t in ("No events yet. Press Add event to plan one.", "Install mod updates even while people play?",
                  "Only one map is available. Add a map mod on the Mods page to use this.", "One-click setups",
                  "Checks the mods for viruses again."):
            self.assertIn(t, page, "run: cd dashboard/ui && node build.mjs")


if __name__ == "__main__":
    unittest.main()
