"""Delivery jobs (1.23.0), the last part: the on-screen panel in the helper mod, the two delivery challenges, the
Courier badge, the moderators' profile dialog and the public player pages. The plugin's side is in
plugin_test.lua ("delivery jobs 16" to "18")."""
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest
import zipfile
from unittest import mock

import harness
from harness import D
import test_profiles as TP
import test_sec_plugin as SP

LUA = next((shutil.which(x) for x in ("lua5.3", "lua5.4", "lua", "texlua") if shutil.which(x)), None)
UI = os.path.join(harness.ROOT, "dashboard", "ui", "src")
KELVIN = "Kevin"                      # lower-cases to "kevin" in Python, not in Lua


def src(name):
    with open(os.path.join(UI, name), encoding="utf-8") as f:
        return f.read()


def totals(rows, end=True):
    out = ["#v\t1"] + ["\t".join(str(x) for x in r) for r in rows]
    if end:
        out.append("#end")
    return "\n".join(out) + "\n"


class Base(TP.Base):
    """The public pages' test set-up, plus jobs.txt and jobs.tsv put back afterwards."""
    def setUp(self):
        super().setUp()
        for name in ("jobs.txt", "jobs.tsv", "jobs.tsv.tmp", "jobplaces.tsv"):
            path = self.stats(name)
            old = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = f.read()
                os.remove(path)
            self.addCleanup(self._restore, path, old)


class PublicPage(Base):
    LINE = "Deliveries made: "

    def page(self, slug):
        card = self.snap()["by_slug"][slug]
        return card, D.render_player_page(card, self.inst)

    def test_the_line_only_when_one_was_made(self):
        t = D.now()
        self.played(("Alice", 1), ("Bob", 1))
        self.pages("Alice", "Bob")
        self.on()
        for slug in (TP.SLUGS["alice"], TP.SLUGS["bob"]):          # no jobs.tsv: 0 for everyone, no line
            card, html_ = self.page(slug)
            self.assertEqual(card["jobs"], 0)
            self.assertNotIn(self.LINE, html_)
        # Alice made 3 (her row with another case: the plugin keeps the name it last saw), Bob's row says 0
        self.write("jobs.tsv", totals([("ALICE", 3, 7200, 180, t), ("Bob", 0, 0, 0, t)]))
        card, html_ = self.page(TP.SLUGS["alice"])
        self.assertEqual(card["jobs"], 3)
        self.assertIn('<p style="margin:0">Deliveries made: 3</p>', html_)      # the Games section with only this line
        self.assertIn("<h2>Games</h2>", html_)
        self.assertNotIn("Nothing here yet.", html_)
        card, html_ = self.page(TP.SLUGS["bob"])
        self.assertEqual(card["jobs"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertNotIn("<h2>Games</h2>", html_)
        # under the challenges line when there is one
        self.write("challenges.tsv", "#v\t1\n#day\t2026-12-01\td_km:20:30\n#week\t2026-11-30\tw_wins:2:150\nAlice\tt\tall\t7\t%d\n#end\n" % t)
        _, html_ = self.page(TP.SLUGS["alice"])
        self.assertIn('Challenges completed: 7</p><p style="margin:8px 0 0">Deliveries made: 3</p>', html_)
        self.assertEqual(html_.count(self.LINE), 1)

    def test_a_damaged_file_shows_no_line(self):
        t = D.now()
        self.played(("Alice", 1))
        self.pages("Alice")
        self.on()
        for text in (totals([("Alice", 3, 7200, 180, t)], end=False),
                     totals([("Alice", 3, 7200, 180, t)] + [("P%d" % i, 1, 1, 1, 1) for i in range(D.JOB_ROWS_MAX)])):
            self.write("jobs.tsv", text)
            card, html_ = self.page(TP.SLUGS["alice"])
            self.assertEqual(card["jobs"], 0)
            self.assertNotIn(self.LINE, html_)
            self.assertIn("<h1><bdi>Alice</bdi></h1>", html_)
        for n, want in (("1e999", D.JOB_N_MAX), ("nan", 0), ("-5", 0), ("7.5", 7)):
            self.write("jobs.tsv", totals([("Alice", n, 1, 1, t)]))
            card, html_ = self.page(TP.SLUGS["alice"])
            self.assertIs(type(card["jobs"]), int, n)
            self.assertEqual(card["jobs"], want, n)
            self.assertEqual(self.LINE in html_, want > 0, n)

    def test_a_look_alike_spelling_never_lends_its_count(self):
        t = D.now()
        self.played(("Alice", 1), ("Kevin", 1))
        self.write("profiles.tsv", "alice\tAlice\t%s\ton\t5\nkevin\tKevin\tkevin23456\ton\t5\n" % TP.SLUGS["alice"])
        self.write("jobs.tsv", totals([(KELVIN, 99, 1, 1, t), ("Alice", 2, 1, 1, t)]))
        self.on()
        card, html_ = self.page("kevin23456")
        self.assertEqual(card["jobs"], 0)
        self.assertNotIn(self.LINE, html_)
        self.assertEqual(self.page(TP.SLUGS["alice"])[0]["jobs"], 2)
        self.write("jobs.tsv", totals([(KELVIN, 99, 1, 1, t), ("Kevin", 4, 1, 1, t)]))
        self.assertEqual(self.page("kevin23456")[0]["jobs"], 4)
        # a hidden page shows nothing at all
        self.on(hidden=["kevin"])
        self.assertNotIn("kevin23456", self.snap()["by_slug"])

    def test_two_spellings_python_joins_never_lend_each_other(self):
        t = D.now()
        big, small = "Émile", "émile"
        self.played((big, 1))
        self.write("profiles.tsv", small + "\t" + big + "\temile23456\ton\t5\n")
        # Lua keeps the two names apart (it lower-cases A-Z only), Python joins them: neither count is lent
        self.write("jobs.tsv", totals([(big, 7, 1, 1, t), (small, 9, 1, 1, t)]))
        self.on()
        self.assertEqual(self.page("emile23456")[0]["jobs"], 0)
        self.write("jobs.tsv", totals([(big, 7, 1, 1, t)]))
        self.assertEqual(self.page("emile23456")[0]["jobs"], 7)

    def test_the_card_and_the_texts(self):
        self.assertIn("jobs", D.PROFILE_CARD_KEYS)
        self.assertIn("Deliveries made: {}", D.PUBLIC_KEYS)
        self.assertIn("Courier", D.PUBLIC_KEYS)
        # every badge's name can be translated on a player's page
        for _, title, _ in D.BADGES:
            self.assertIn(title, D.PUBLIC_KEYS, title)


class Profile(Base):
    def test_history_and_the_count(self):
        t = D.now()
        evs = [{"t": t - 90, "ev": "join", "id": 1, "name": "Bob"},
               {"t": t - 80, "ev": "job", "name": "Bob", "from": "Harbor", "to": "Airfield", "cargo": "timber", "m": 2400,
                "secs": 221, "paid": 60, "ok": True},
               {"t": t - 70, "ev": "job", "name": "Bob", "from": "Harbor", "to": "Depot", "cargo": "tyres", "m": 900,
                "secs": 80, "paid": 0, "ok": True},
               {"t": t - 60, "ev": "job", "name": "Bob", "from": "Depot", "to": "Harbor", "cargo": "tyres", "m": 900,
                "secs": 9, "paid": 0, "ok": False, "why": "fast"},
               {"t": t - 50, "ev": "job", "name": "Bob", "from": "Depot", "to": "Harbor", "m": 900, "paid": 5, "ok": False,
                "why": "<b>made up</b>"},
               # skipped: no place, a place that is no place name, a number that isn't one
               {"t": t - 40, "ev": "job", "name": "Bob", "to": "Harbor", "m": 900, "ok": True},
               {"t": t - 39, "ev": "job", "name": "Bob", "from": "#x", "to": "Harbor", "m": 900, "ok": True},
               {"t": t - 38, "ev": "job", "name": "Bob", "from": "A", "to": "B", "m": "far", "ok": True},
               {"t": t - 37, "ev": "job", "name": "Bob", "from": "A", "to": "B", "m": True, "ok": True},
               {"t": t - 30, "ev": "job", "name": "Ann", "from": "A", "to": "B", "m": 500, "ok": True},
               {"t": t - 20, "ev": "job", "name": "Bob", "from": "A" * 50, "to": "B", "m": 1e12, "paid": 1e12, "ok": True,
                "cargo": "secret", "by": "x"}]
        self.write("events.log", "".join(json.dumps(e) + "\n" for e in evs))
        self.write("jobs.tsv", totals([("BOB", 3, 4200, 60, t)]))
        p = D.player_profile("Bob")
        jobs = [h for h in p["history"] if h["ev"] == "job"]
        self.assertEqual(jobs, [
            {"t": t - 20, "ev": "job", "from": "A" * 32, "to": "B", "m": D.JOB_N_MAX, "paid": D.JOB_N_MAX, "ok": True, "why": ""},
            {"t": t - 50, "ev": "job", "from": "Depot", "to": "Harbor", "m": 900, "paid": 0, "ok": False, "why": ""},
            {"t": t - 60, "ev": "job", "from": "Depot", "to": "Harbor", "m": 900, "paid": 0, "ok": False, "why": "fast"},
            {"t": t - 70, "ev": "job", "from": "Harbor", "to": "Depot", "m": 900, "paid": 0, "ok": True, "why": ""},
            {"t": t - 80, "ev": "job", "from": "Harbor", "to": "Airfield", "m": 2400, "paid": 60, "ok": True, "why": ""}])
        self.assertEqual(p["jobs"], {"n": 3})
        self.assertIn("job", D.PROFILE_EVENTS)
        # none made, a row with 0, or a damaged file: no line
        self.assertIsNone(D.player_profile("Ann")["jobs"])
        self.write("jobs.tsv", totals([("Bob", 0, 0, 0, t)]))
        self.assertIsNone(D.player_profile("Bob")["jobs"])
        self.write("jobs.tsv", totals([("Bob", 3, 4200, 60, t)], end=False))
        self.assertIsNone(D.player_profile("Bob")["jobs"])
        # the Kelvin-sign spelling is its own row in jobs.tsv (Lua lower-cases A-Z only)
        self.write("jobs.tsv", totals([(KELVIN, 9, 1, 1, t), ("Kevin", 2, 1, 1, t)]))
        self.assertEqual(D.player_profile("Kevin")["jobs"], {"n": 2})

    def test_the_dialog(self):
        extras = src("extras.jsx")
        self.assertIn('case "job": return jobHist(h);', extras)
        fn = extras[extras.index("const jobHist = h => {"):]
        fn = fn[:fn.index("\n};")]
        for t in ("`A delivery from ${h.from} to ${h.to} didn't count`",
                  "`Delivered from ${h.from} to ${h.to} (${km} km, +${h.paid} credits)`",
                  "`Delivered from ${h.from} to ${h.to} (${km} km)`", "((h.m || 0) / 1000).toFixed(1)", "h.paid > 0", "!h.ok"):
            self.assertIn(t, fn)
        self.assertIn("|| p.jobs || p.champ || p.challenges) && <><h3 className=\"ph\">Games</h3>", extras)
        self.assertIn("{p.jobs && <div>{`Deliveries: ${p.jobs.n}`}</div>}", extras)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_the_history_lines(self):
        fn = re.search(r"const jobHist = h => \{.*?\n\};", src("extras.jsx"), re.S).group(0)
        cases = [{"from": "Harbor", "to": "Airfield", "m": 2400, "paid": 60, "ok": True},
                 {"from": "Harbor", "to": "Depot", "m": 950, "paid": 0, "ok": True},
                 {"from": "Depot", "to": "Harbor", "m": 900, "paid": 0, "ok": False, "why": "fast"}]
        js = fn + "console.log(JSON.stringify(%s.map(jobHist)))" % json.dumps(cases)
        r = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["Delivered from Harbor to Airfield (2.4 km, +60 credits)",
                                                "Delivered from Harbor to Depot (0.9 km)",
                                                "A delivery from Depot to Harbor didn't count"])


class Challenges(Base):
    def test_the_two_rows_match_the_plugin(self):
        rows = {r[0]: r for r in D.CHAL_CAT}
        self.assertEqual(rows["d_jobs"], ("d_jobs", "d", "jobs", "jobs", 2, 1, 20, 30))
        self.assertEqual(rows["w_jobs"], ("w_jobs", "w", "jobs", "jobs", 10, 1, 100, 120))
        with open(SP.MAIN, encoding="utf-8") as f:
            lua = f.read()
        self.assertIn('{ "d_jobs", "d", "jobs", "jobs", 2, 1, 20, 30 },', lua)
        self.assertIn('{ "w_jobs", "w", "jobs", "jobs", 10, 1, 100, 120 },', lua)
        self.assertIn('jobs = { "Make a delivery", "Make %d deliveries" },', lua)
        self.assertIn('if what == "jobs" then return (G.job and G.job.on()) and true or false end', lua)
        self.assertIn('G.BADGES[#G.BADGES + 1] = { "courier", "Courier", "make 25 deliveries" }', lua)
        self.assertIn(("courier", "Courier", "Make 25 deliveries"), D.BADGES)
        self.assertIn('case "jobs": return n === 1 ? "Make a delivery" : `Make ${n} deliveries`;', src("extras.jsx"))

    def test_eligible_only_while_jobs_are_on(self):
        cfg = D.read_chal_cfg()
        every = {k: True for k in ("race", "cnr", "tag", "derby", "koth", "hide")}
        ids = lambda: [r[0] for r in D.chal_eligible(cfg, every)]
        self.assertNotIn("d_jobs", ids())
        self.assertNotIn("w_jobs", ids())
        n_off = len(ids())
        self.write("jobs.txt", "on=off\n")
        self.assertNotIn("d_jobs", ids())
        self.write("jobs.txt", "on=on\n")
        self.assertIn("d_jobs", ids())
        self.assertIn("w_jobs", ids())
        self.assertEqual(len(ids()), n_off + 2)
        cfg["items"]["d_jobs"]["on"] = False
        self.assertNotIn("d_jobs", ids())
        # the weekly maximum counts them only while jobs are on
        cfg["items"]["d_jobs"]["on"] = True
        on_max = D.chal_week_max(cfg, every)
        self.write("jobs.txt", "on=off\n")
        self.assertLessEqual(D.chal_week_max(cfg, every), on_max)

    def test_the_settings_sentence(self):
        games = src("games.jsx")
        self.assertIn('{"Distance and deliveries always count."}', games)
        self.assertNotIn("Distance always counts.", games)


class HelperMod(unittest.TestCase):
    def lua(self):
        with zipfile.ZipFile(io.BytesIO(D.tools_mod_bytes())) as z:
            return z.read("lua/ge/extensions/easyserverTools.lua").decode()

    def test_the_words_and_the_panel(self):
        self.assertIn("Delivery to {}", D.GAME_HUD_TEXT)
        self.assertIn("DROP-OFF", D.GAME_HUD_TEXT)
        lua = self.lua()
        self.assertIn('d.k ~= "job"', lua)
        self.assertIn('local HUD_LABELS = { HILL = true, ["DROP-OFF"] = true }', lua)
        js = re.search(r"local HUD_JS = \[==\[(.*?)\]==\]", lua, re.S).group(1)
        branch = js[js.index('} else if (s.k === "job") {'):js.index('} else if (s.k === "lap") {')]
        for t in ('H.row("t", H.clock(left));', 'H.row("l", H.t("Delivery to {}", s.track));',
                  'if (H.dist >= 0) H.row("s", Math.round(H.dist) + " m");'):
            self.assertIn(t, branch)
        # drifting during a job is fine: only a race or cops and robbers stop the drift score
        self.assertIn('if not v or (hud and (hud.k == "race" or hud.k == "cnr")) then', lua)

    @unittest.skipUnless(LUA, "no Lua interpreter installed")
    def test_on_hud_keeps_a_job(self):
        """The mod's esHud handler with a fake game: a job's panel passes with its column word, a word it doesn't
        know is dropped, and an unknown kind clears the panel."""
        sim = r"""
local js, handlers = {}, {}
be = { getPlayerVehicle = function() return nil end, queueJS = function(_, s) js[#js + 1] = s end }
AddEventHandler = function(ev, fn) handlers[ev] = fn end
log = function(_, _, msg) error(msg) end
local NEXT
jsonDecode = function() return NEXT end
local function enc(v)
  if type(v) == "table" then
    if v[1] ~= nil then local o = {} for i, x in ipairs(v) do o[i] = enc(x) end return "[" .. table.concat(o, ",") .. "]" end
    local keys, o = {}, {}
    for k in pairs(v) do keys[#keys + 1] = k end
    table.sort(keys)
    for _, k in ipairs(keys) do o[#o + 1] = '"' .. k .. '":' .. enc(v[k]) end
    return "{" .. table.concat(o, ",") .. "}"
  end
  if type(v) == "string" then return '"' .. v .. '"' end
  return tostring(v)
end
jsonEncode = enc
local M = assert(load(io.read("a")))()
M.onExtensionLoaded()
local function last() return js[#js]:match(".*%}%)%((.*)%)$") end
NEXT = { k = "job", st = "on", track = "Airfield", cp = { 2400, 0, 1 }, rad = 20, left = 377, lbl = "DROP-OFF" }
handlers.esHud("x")
print(last())
NEXT = { k = "job", st = "on", track = "Airfield", cp = { 2400, 0, 1 }, lbl = "<b>" }
handlers.esHud("x")
print(last())
NEXT = { k = "taxi", st = "on" }
handlers.esHud("x")
print(last())
"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sim.lua")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sim)
            r = subprocess.run([LUA, path], input=self.lua(), capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.strip().splitlines()
        self.assertEqual(len(out), 3, r.stdout)
        for t in ('"k":"job"', '"lbl":"DROP-OFF"', '"track":"Airfield"', '"cp":[2400,0,1]', '"rad":20', '"left":377'):
            self.assertIn(t, out[0])
        self.assertIn('"k":"job"', out[1])
        self.assertNotIn("lbl", out[1])
        self.assertEqual(out[2], "null")

    def test_the_mod_is_updated_once(self):
        """The zip changes with the job's panel: a server that has the older mod gets "updated" once, then nothing,
        and jobs alone make the dashboard hand the mod out."""
        with tempfile.TemporaryDirectory() as d:
            stats, client = os.path.join(d, "stats"), os.path.join(d, "client")
            os.makedirs(stats)
            os.makedirs(client)
            inst = types.SimpleNamespace(id="main", STATS_DIR=stats, CLIENT_DIR=client, DISABLED_DIR=client + "-disabled", TOOLS_FILE=os.path.join(stats, "tools.txt"))
            with open(inst.TOOLS_FILE, "w") as f:
                f.write("tp=off\nrepair=free\nsuggest=off\n")
            with open(os.path.join(stats, "games.txt"), "w") as f:
                f.write("race=off\ncnr=off\ndrift=off\n")
            self.assertEqual(D.ensure_tools_mod(inst), "")
            with open(os.path.join(stats, "jobs.txt"), "w") as f:
                f.write("on=on\n")
            # the mod as it was before the job's panel
            old_lua = D.TOOLS_CLIENT_LUA.replace(' and d.k ~= "job"', "")
            self.assertNotEqual(old_lua, D.TOOLS_CLIENT_LUA)
            with mock.patch.object(D, "TOOLS_CLIENT_LUA", old_lua):
                old = D.tools_mod_bytes()
            with open(os.path.join(client, D.TOOLS_MOD), "wb") as f:
                f.write(old)
            self.assertEqual(D.ensure_tools_mod(inst), "updated")
            self.assertEqual(D.ensure_tools_mod(inst), "")
            with open(os.path.join(client, D.TOOLS_MOD), "rb") as f:
                self.assertEqual(f.read(), D.tools_mod_bytes())
            with open(os.path.join(stats, "jobs.txt"), "w") as f:
                f.write("on=off\n")
            self.assertEqual(D.ensure_tools_mod(inst), "removed")


class Page(unittest.TestCase):
    def test_texts_are_found_for_translation(self):
        import importlib
        import sys
        sys.path.insert(0, os.path.join(harness.ROOT, "tools"))
        i18n = importlib.import_module("i18n")
        for k in ("Make a delivery", "Make {} deliveries", "Distance and deliveries always count.",
                  "Delivered from {} to {} ({} km)", "Delivered from {} to {} ({} km, +{} credits)",
                  "A delivery from {} to {} didn't count", "Deliveries: {}"):
            self.assertIn(k, i18n.keys, k)

    def test_page_is_built(self):
        with open(os.path.join(os.path.dirname(UI), "..", "webui.html"), encoding="utf-8") as f:
            page = f.read()
        for text in ("Distance and deliveries always count.", "Make ${", "didn't count", "Deliveries: ${"):
            self.assertIn(text, page, "run: cd dashboard/ui && node build.mjs")


if __name__ == "__main__":
    unittest.main()
