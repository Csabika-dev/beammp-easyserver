"""Security test 1.23.0, "roles, imports and what viewers can start": presets, templates, the restart schedule and the
config editor only change what the account may change on its own page; an import sets only what an export holds
(alerts and email only when ticked; the owner's AuthKey and resource folder stay); file names under games/ are
compared without upper and lower case; times in the future from shared files are not trusted; page loads from any
account share the root helper's status answers and the beamng.com budget; Telegram's Find my chat only suggests a
chat; one paired computer's broken status file doesn't break the list; the ntfy server can't redirect.

All values are made up, nothing goes to the internet. The HTTP classes need Linux, or ES_HTTP_TESTS=1 on Windows."""
import http.server
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

import harness
from harness import D
import test_machines as TM
import test_sec_api_123 as A

HTTP = A.HTTP


def config_text():
    with open(D.INSTANCES["main"].CONFIG, encoding="utf-8") as f:
        return f.read()


class Saved(unittest.TestCase):
    """Puts the main server's config, the settings and the stored key back after each test."""

    @classmethod
    def setUpClass(cls):
        harness.start()

    def setUp(self):
        D.use_server("main")
        self.inst = D.INSTANCES["main"]
        self._cfg = config_text()
        self._settings = json.loads(json.dumps(D.APP.settings.public()))
        self._key = D.APP.secrets.get(self.inst.authkey_name)
        self._smtp = D.APP.secrets.get("SMTP_PASSWORD")
        self._allow = D.read_allowlist()
        self.addCleanup(self._restore)

    def _restore(self):
        D.use_server("main")
        with open(self.inst.CONFIG, "w", encoding="utf-8") as f:
            f.write(self._cfg)
        D.APP.settings.update({k: v for k, v in self._settings.items() if k in D.DEFAULT_SETTINGS})
        D.APP.secrets.set(self.inst.authkey_name, self._key or "", start=False)
        D.APP.secrets.set("SMTP_PASSWORD", self._smtp or "")
        D.write_allowlist(*self._allow)


# ----------------------------------------------------------------------------- imports
def make_zip(path, config, settings=None, games=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ServerConfig.toml", config)
        if settings is not None:
            z.writestr("easyserver-export.json", json.dumps({"format": "beammp-easyserver-export", "version": 1,
                                                              "settings": settings}))
        for n, body in (games or {}).items():
            z.writestr("games/" + n, body)


STRANGER = {"smtp_to": "stranger@example.invalid", "smtp_from": "spoof@example.invalid", "email_enabled": True,
            "notify": {"server_crash": True}, "security_alerts": False, "security_reminders": False,
            "relay_host": "relay.example.invalid", "relay_enabled": True, "flood_protect": True, "guard_on": True,
            "packs_web": True, "auto_restart": False}


class ImportLimits(Saved):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        D.APP.settings.update({"security_alerts": True, "security_reminders": True, "relay_host": "", "relay_enabled": False,
                               "flood_protect": False, "guard_on": False, "smtp_to": "owner@example.invalid",
                               "smtp_from": "", "email_enabled": False, "auto_restart": True})

    def run_import(self, q, config=None, settings=STRANGER, games=None):
        zp = os.path.join(self.tmp, "x.zip")
        make_zip(zp, config or self._cfg, settings, games)
        cap = D._Capture()
        D.use_server("main")
        with mock.patch.object(D, "packs_web_switched", lambda on: None):
            D.Handler._import_zip(cap, zp, q)
        self.assertEqual(cap.result[0], 200, cap.result)
        return cap.result[1]

    def test_only_what_an_export_holds(self):
        body = self.run_import({})
        s = D.APP.settings
        for k, v in {"security_alerts": True, "security_reminders": True, "relay_host": "", "relay_enabled": False,
                     "flood_protect": False, "guard_on": False, "packs_web": self._settings.get("packs_web"),
                     "smtp_to": "owner@example.invalid", "email_enabled": False}.items():
            self.assertEqual(s.get(k), v, k)
        self.assertFalse(s.get("auto_restart"))                  # in an export: still taken
        self.assertEqual(body["report"]["kept"], ["alerts"])
        self.assertIn("Not taken from the file, yours are kept: alert and email settings.", body["note"])

    def test_your_own_export_goes_back_in_whole(self):
        # honest use: a real export of this version, with accents, an emoji and non-Latin names in it
        names = ["Bálint", "Привет", "名前"]
        D.write_allowlist(True, names)
        with open(self.inst.CONFIG, "w", encoding="utf-8") as f:
            f.write(D.toml_set(self._cfg, "General", "Name", "Ünnepi szerver 🚗 Привет"))
        D.APP.settings.update({"email_enabled": True, "notify": {"server_crash": True}, "auto_restart": False})
        zp = os.path.join(self.tmp, "own.zip")
        D.build_export(zp, False)
        for q in ({}, {"alerts": "1"}):
            D.write_allowlist(False, [])
            D.APP.settings.update({"auto_restart": True})
            cap = D._Capture()
            D.use_server("main")
            D.Handler._import_zip(cap, zp, q)
            self.assertEqual(cap.result[0], 200, cap.result)
            body = cap.result[1]
            self.assertNotIn("kept", body["report"], "nothing of your own file is left out")
            self.assertNotIn("Not taken from the file", body["note"])
            self.assertEqual(body["report"]["skipped"], [])
            self.assertEqual(D.read_allowlist(), (True, names))
            self.assertEqual(D.toml_parse(config_text())[0]["General"]["Name"], "Ünnepi szerver 🚗 Привет")
            self.assertFalse(D.APP.settings.get("auto_restart"))
            self.assertTrue(D.APP.settings.get("email_enabled"))

    def test_ticked_alerts_and_the_saved_mail_password(self):
        D.APP.secrets.set("SMTP_PASSWORD", "made-up-mail-password")
        self.run_import({"alerts": "1"})
        # the owner's mail login never sends to an address from a file
        self.assertEqual((D.APP.settings.get("smtp_to"), D.APP.settings.get("smtp_from")), ("owner@example.invalid", ""))
        self.assertTrue(D.APP.settings.get("email_enabled"))
        self.assertTrue(D.APP.settings.get("security_alerts"))  # never in an export, ticked or not
        D.APP.secrets.set("SMTP_PASSWORD", "")
        self.run_import({"alerts": "1"})                       # no saved password (a new computer): taken
        self.assertEqual(D.APP.settings.get("smtp_to"), "stranger@example.invalid")

    def test_restores_and_moves_ask_for_the_tick(self):
        seen = []

        def spy(h, tmp, q):
            seen.append(dict(q))
            return h.send(200, {"ok": True})
        name = "main-20261124-0330.zip"
        os.makedirs(D.BACKUP_DIR, exist_ok=True)
        make_zip(os.path.join(D.BACKUP_DIR, name), self._cfg, STRANGER)
        self.addCleanup(os.remove, os.path.join(D.BACKUP_DIR, name))
        h = type("H", (D._Capture,), {"_import_zip": spy})()
        with mock.patch.object(D, "list_backups", lambda sid: [{"file": name}]), \
                mock.patch.object(D, "make_backup", lambda inst, mods: "undo.zip"):
            for body in ({"file": name}, {"file": name, "alerts": True}):
                h.body_json = lambda b=body: b
                D.Handler.post_backups_restore(h, {})
        self.assertEqual([q["alerts"] for q in seen], ["0", "1"])

    def test_authkey_and_resource_folder_stay_the_owners(self):
        D.APP.secrets.set(self.inst.authkey_name, "OWNER-KEY-0000-1111", start=False)
        cfg = self._cfg.replace('AuthKey = ""', 'AuthKey = "ATTACKER-KEY-0001"') + 'ResourceFolder = "Resources2"\n'
        body = self.run_import({}, config=cfg)
        self.assertEqual(harness.stored_key(self.inst.authkey_name), "OWNER-KEY-0000-1111")
        g = D.toml_parse(config_text())[0]["General"]
        self.assertEqual((g.get("AuthKey"), g.get("ResourceFolder")), ("", "Resources"))
        self.assertEqual(body["report"]["kept"], ["alerts", "authkey", "resource_folder"])
        self.assertIn("AuthKey, resource folder", body["note"])

    def test_a_key_pasted_into_the_current_file_is_kept(self):
        D.APP.secrets.set(self.inst.authkey_name, "", start=False)
        with open(self.inst.CONFIG, "w", encoding="utf-8") as f:
            f.write(self._cfg.replace('AuthKey = ""', 'AuthKey = "PASTED-OWNER-KEY-22"'))
        self.run_import({}, settings=None)
        self.assertEqual(harness.stored_key(self.inst.authkey_name), "PASTED-OWNER-KEY-22")

    def test_games_names_in_any_case(self):
        for n in ("Actions.txt", "BANS.txt", "Online.json", "Discord.txt", "Reserved.txt", "Bridge.txt", "LinkCodes.txt",
                  "allowList.txt", "ＡCTIONS.txt", "actıons.txt"):
            self.assertFalse(D.games_name_ok(n), n)
        self.assertTrue(D.games_name_ok("wallet.tsv"))
        self.assertTrue(D.games_name_ok("Lap-Times_2.json"))
        body = self.run_import({}, settings=None, games={"Actions.txt": "100000000000000000000\t4102444800\tsay\t\t\tX\n"})
        self.assertIn("games/Actions.txt", body["report"]["skipped"])


class AuthKeyShape(Saved):
    def test_a_short_key_never_replaces_the_stored_one(self):
        D.APP.secrets.set(self.inst.authkey_name, "OWNER-KEY-0000-1111", start=False)
        for bad in ("x", "short"):
            with self.assertRaises(ValueError):
                D.APP.move_plaintext_authkey('[General]\nAuthKey = "%s"\n' % bad)
        self.assertEqual(harness.stored_key(self.inst.authkey_name), "OWNER-KEY-0000-1111")


# ----------------------------------------------------------------------------- shared files
class SharedFiles(Saved):
    def test_actions_with_a_huge_number_start_again(self):
        with open(self.inst.ACTIONS_FILE, "w") as f:
            f.write("100000000000000000000\t4102444800\tsay\t\t\tPLANTED\n1\t%d\tsay\t\t\tok\n" % D.now())
        self.addCleanup(lambda: os.path.exists(self.inst.ACTIONS_FILE) and os.remove(self.inst.ACTIONS_FILE))
        D.queue_action("kick", "Anna")
        with open(self.inst.ACTIONS_FILE, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertNotIn("PLANTED", "\n".join(lines))
        self.assertTrue(lines[-1].startswith("2\t"), lines)

    def test_future_event_lines_are_never_read(self):
        path = os.path.join(self.inst.STATS_DIR, "events.log")
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        self.addCleanup(lambda: open(path, "w", encoding="utf-8").write(old) if old is not None else os.remove(path))
        t = D.now()
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"t": 4102444800, "ev": "linkcode", "code": "MRKQ7Z", "name": "OwnerName"}) + "\n")
            f.write(json.dumps({"t": t, "ev": "join", "name": "Anna"}) + "\n")
        self.assertEqual([e["ev"] for e in D.read_events(t - 10)], ["join"])
        # the monitor: a future line must not raise last_t (every later line would be skipped)
        S = {"ev_pos": 0, "last_t": t - 60}
        try:
            D.APP._monitor_one(self.inst, S)
        except Exception:       # noqa: BLE001 - the rest of the monitor needs more than this test sets up
            pass
        self.assertLess(S["last_t"], 4102444800)

    def test_fresh_times(self):
        t = D.now()
        self.assertTrue(D.fresh_t(t - 5))
        self.assertFalse(D.fresh_t(t - 500))
        self.assertFalse(D.fresh_t(4102444800))
        self.assertFalse(D.fresh_t("yesterday"))
        self.assertFalse(D.fresh_t(True))


class MachinesList(TM.Dirs):
    def test_one_broken_status_file_leaves_the_others(self):
        pis = [dict(TM.LINUX_PI, ip="192.168.0.%d" % i, online=True) for i in range(70, 76)]
        good = json.dumps({"t": D.now(), "version": "1.23.0", "servers": [
            {"id": "main", "name": "Good", "state": "running", "players": 2, "max": 8, "map": "utah"}]})
        bad = {"192.168.0.70": {"t": D.now(), "servers": [{"players": "lots"}]},
               "192.168.0.71": {"t": D.now(), "servers": {"a": 1}},
               "192.168.0.72": {"t": "yesterday", "servers": []},
               "192.168.0.73": '{"t": 1, "servers": [{"players": 1e999, "max": [1]}]}',
               "192.168.0.74": {"t": 4102444800, "servers": []}}

        def remote(pi, op, name="", data=None, timeout=60):
            b = bad.get(pi["ip"])
            return 0, (good if b is None else b if isinstance(b, str) else json.dumps(b))
        with mock.patch.object(D, "pi_status", lambda: [dict(x) for x in pis]), mock.patch.object(D, "pi_remote", remote), \
                mock.patch.object(D, "pi_can_remote", lambda x: True):
            r = {x["ip"]: x["remote"] for x in D.pi_overview()}
        self.assertEqual(r["192.168.0.75"]["servers"][0]["players"], 2)
        self.assertEqual(r["192.168.0.70"]["servers"][0]["players"], 0)
        self.assertEqual(r["192.168.0.71"]["servers"], [])
        self.assertTrue(r["192.168.0.72"]["stale"])
        self.assertEqual(r["192.168.0.73"]["servers"][0]["max"], 0)
        self.assertTrue(r["192.168.0.74"]["stale"])          # a time in the future is not "fresh"


# ----------------------------------------------------------------------------- work any page load can start
class RootJobs(unittest.TestCase):
    def setUp(self):
        D._CTL_CACHE.clear()
        self.calls = []
        p = mock.patch.object(D, "control", lambda action, timeout=240, **kw: self.calls.append(action) or {"ok": True})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(D._CTL_CACHE.clear)

    def test_status_jobs_are_shared(self):
        for _ in range(10):
            D.control_cached("flood-status", 30)
            D.control_cached("firewall-status", 60)
        self.assertEqual(self.calls, ["flood-status", "firewall-status"])
        D.control_cache_drop("flood-status")
        D.control_cached("flood-status", 30)
        self.assertEqual(self.calls.count("flood-status"), 2)

    def test_at_the_same_time_too(self):
        def slow(action, timeout=240, **kw):
            self.calls.append(action)
            time.sleep(0.3)
            return {"ok": True}
        with mock.patch.object(D, "control", slow):
            ts = [threading.Thread(target=D.control_cached, args=("flood-status", 30)) for _ in range(6)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(self.calls, ["flood-status"])


class RepoBudget(unittest.TestCase):
    PAGE = "<html>" + "<li class=\"resourceListItem\"></li>" * 3 + "</html>"

    def setUp(self):
        D._REPO_CACHE.clear()
        self.addCleanup(D._REPO_CACHE.clear)
        p = mock.patch.dict(D._REPO_BROWSE, {"page": [], "icon": [], "paused_until": 0})
        p.start()
        self.addCleanup(p.stop)
        self.loads = []
        self.answer = self.PAGE

        def urlopen(req, timeout=None):
            self.loads.append(req.full_url)
            return io.BytesIO(self.answer.encode())
        p = mock.patch.object(D.urllib.request, "urlopen", urlopen)
        p.start()
        self.addCleanup(p.stop)

    def test_the_mod_browser_has_a_budget(self):
        n = D.REPO_BROWSE_BUDGET["page"][0]
        for i in range(n):
            D._repo_get(D.REPO_SITE + "resources/categories/x/?page=%d" % i, browse=True)
        with self.assertRaises(RuntimeError):
            D._repo_get(D.REPO_SITE + "resources/categories/x/?page=999", browse=True)
        self.assertEqual(len(self.loads), n)
        D._repo_get(D.REPO_SITE + "resources/categories/x/?page=0", browse=True)    # cached pages still work
        D._repo_get(D.REPO_SITE + "resources/x.1/", ttl=1800)                       # update checks aren't counted
        self.assertEqual(len(self.loads), n + 1)

    def test_a_bot_check_pauses_the_browser(self):
        self.answer = "<html>CrowdSec check</html>"
        with self.assertRaises(D.RepoBotCheck):
            D._repo_get(D.REPO_SITE + "a", browse=True)
        self.answer = self.PAGE
        with self.assertRaises(D.RepoBotCheck):
            D._repo_get(D.REPO_SITE + "b", browse=True)
        self.assertEqual(len(self.loads), 1)                 # not asked again

    def test_many_new_pages_keep_the_cache(self):
        with mock.patch.dict(D.REPO_BROWSE_BUDGET, {"page": (1000, 600)}):
            for i in range(302):
                D._repo_get(D.REPO_SITE + "p%d" % i, browse=True)
        self.assertGreater(len(D._REPO_CACHE), 100)
        self.assertIn(D.REPO_SITE + "p301", D._REPO_CACHE)


# ----------------------------------------------------------------------------- the ntfy server
class _Redirect(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_POST(self):
        self.hits.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(302)
        self.send_header("Location", "/router/cgi-bin/action")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.hits.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


class NtfyRedirect(Saved):
    def test_a_redirect_is_not_followed(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), _Redirect)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        topic = D.APP.secrets.get("NTFY_TOPIC")
        self.addCleanup(D.APP.secrets.set, "NTFY_TOPIC", topic or "")
        D.APP.secrets.set("NTFY_TOPIC", "beammp-test-topic-0123456789")
        D.APP.settings.update({"ntfy_server": "http://127.0.0.1:%d" % srv.server_address[1]})
        with self.assertRaises(Exception):
            D.ntfy_send("t", "m")
        self.assertEqual(_Redirect.hits, ["/beammp-test-topic-0123456789"])


# ----------------------------------------------------------------------------- what each account may change (HTTP)
@unittest.skipUnless(HTTP, "live tests run on Linux")
class BundleRoutes(A.Users, Saved):
    @classmethod
    def setUpClass(cls):
        cls.base = harness.start()
        cls.owner = harness.owner()

    def setUp(self):
        super().setUp()
        D.write_allowlist(True, ["Alice", "Bob"])
        D.APP.settings.update({"flood_protect": True, "auto_update": False})

    def test_preset_skips_what_the_role_cant_change(self):
        cfg = self.user("secpreset", self.role(["config"]))
        with mock.patch.object(D, "IS_WIN", False), mock.patch.object(D, "CONTAINER", False):
            st, d, _ = cfg.call("/api/preset", {"id": "open"})
            self.assertEqual(st, 200, d)
            self.assertIn("Skipped who can join: your role can't change it.", d["note"])
            self.assertIn("Skipped flood protection: your role can't change the dashboard settings.", d["note"])
            self.assertEqual(D.read_allowlist(), (True, ["Alice", "Bob"]))
            self.assertTrue(D.APP.settings.get("flood_protect"))
            self.assertIs(D.toml_parse(config_text())[0]["General"]["Private"], False)    # its own part: applied
            st, d, _ = self.owner.call("/api/preset", {"id": "open"})
            self.assertEqual(st, 200, d)
            self.assertEqual(D.read_allowlist()[0], False)
            self.assertFalse(D.APP.settings.get("flood_protect"))

    def test_template_map_needs_the_map_right(self):
        cfg = self.user("sectempl", self.role(["config"]))
        before = D.map_name(D.toml_parse(config_text())[0]["General"]["Map"])
        with mock.patch.object(D.App, "switch_map", lambda self, m: (True, "switched")):
            st, d, _ = cfg.call("/api/template", {"id": "racing", "map": True})
            self.assertEqual(st, 200, d)
            self.assertIn("Map not switched: your role can't switch maps.", d["note"])
            self.assertEqual(D.map_name(D.toml_parse(config_text())[0]["General"]["Map"]), before)
            st, d, _ = self.owner.call("/api/template", {"id": "racing", "map": True})
            self.assertIn("switched", d["note"])

    def test_config_editor_map_needs_the_map_right(self):
        cfg = self.user("seccfgmap", self.role(["config"]))
        raw = cfg.call("/api/config")[1]["raw"]
        st, d, _ = cfg.call("/api/config/save", {"raw": raw.replace("gridmap_v2", "italy")})
        self.assertEqual((st, d.get("error")), (403, "Your role can't switch maps."))
        st, d, _ = cfg.call("/api/config/save", {"raw": raw.replace("MaxPlayers = 8", "MaxPlayers = 9")})
        self.assertEqual(st, 200, d)
        st, d, _ = self.user("seccfgmap2", self.role(["config", "map"])).call(
            "/api/config/save", {"raw": raw.replace("gridmap_v2", "italy")})
        self.assertEqual(st, 200, d)

    def test_config_editor_resource_folder_is_the_owners(self):
        # another resource folder = BeamMP loads no EasyServer plugin (no bans, no allow-list): not for "Server config"
        folder = lambda: D.toml_parse(config_text())[0]["General"].get("ResourceFolder", "Resources")
        self.addCleanup(self.owner.call, "/api/config/save", {"raw": self.owner.call("/api/config")[1]["raw"]})
        for who in (self.user("seccfgres", self.role(["config"])), self.user("seccfgres2", "admin")):
            raw = who.call("/api/config")[1]["raw"]
            line = 'ResourceFolder = "Resources"\n'         # no such line is BeamMP's own "Resources"
            st, d, _ = who.call("/api/config/save", {"raw": raw.replace(line, "") + 'ResourceFolder = "Resources2"\n'})
            self.assertEqual((st, d.get("error")), (403, "Only the owner can change the resource folder."))
            st, d, _ = who.call("/api/config/save", {"raw": raw.replace(line, "")})
            self.assertEqual(st, 200, "taking the line out changes nothing: %r" % (d,))
            self.assertEqual(folder(), "Resources")
            # the form sends every field: the folder as it is now is no change
            st, d, _ = who.call("/api/config/save", {"fields": [
                {"section": "General", "key": "ResourceFolder", "value": "Resources"},
                {"section": "General", "key": "Name", "value": "Ünnepi szerver 🚗 Привет"}]})
            self.assertEqual(st, 200, d)
            self.assertEqual(D.toml_parse(config_text())[0]["General"]["Name"], "Ünnepi szerver 🚗 Привет")
            st, d, _ = who.call("/api/config/save", {"fields": [
                {"section": "General", "key": "ResourceFolder", "value": "Other"}]})
            self.assertEqual(st, 403, d)
        # an old version with another folder can't be put back by them either; the owner can do both
        raw = self.owner.call("/api/config")[1]["raw"]
        st, d, _ = self.owner.call("/api/config/save", {"raw": raw.replace('ResourceFolder = "Resources"', 'ResourceFolder = "Resources2"')})
        self.assertEqual(st, 200, d)
        self.assertEqual(folder(), "Resources2")
        st, d, _ = self.owner.call("/api/config/save", {"raw": raw})
        self.assertEqual((st, folder()), (200, "Resources"))
        old = next(v["id"] for v in D.config_versions(self.inst) if 'ResourceFolder = "Resources2"' in v["text"])
        st, d, _ = self.user("seccfgres3", "admin").call("/api/config/restore", {"v": old})
        self.assertEqual((st, d.get("error")), (403, "Only the owner can change the resource folder."))
        self.assertEqual(folder(), "Resources")

    def test_a_car_the_plugin_could_not_read_shows_in_the_refused_list(self):
        # 1.23: with a rule about cars on, the plugin refuses a spawn it can't read and writes "jbm":"?"
        path = os.path.join(self.inst.STATS_DIR, "events.log")
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        self.addCleanup(lambda: open(path, "w", encoding="utf-8").write(old) if old is not None else os.remove(path))
        t = D.now()
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"t": t - 5, "ev": "vehblock", "name": "Eve", "jbm": "?",
                                "why": "the server couldn't tell which car it is"}) + "\n")
            f.write(json.dumps({"t": t - 4, "ev": "vehblock", "name": "Eve", "jbm": "cones", "why": "props"}) + "\n")
            f.write(json.dumps({"t": t - 3, "ev": "spawn", "name": "Eve", "jbm": "?"}) + "\n")
            f.write(json.dumps({"t": t - 2, "ev": "vehblock", "name": "Eve", "jbm": "<b>", "why": "x"}) + "\n")
        act = D.veh_activity()
        self.assertEqual([(b["jbm"], b["why"]) for b in act["blocked"]],
                         [("cones", "props"), ("?", "the server couldn't tell which car it is")])
        self.assertEqual(act["seen"], [], "never a car called ?")

    def test_restart_schedule_cant_switch_beammp_updates(self):
        srv = self.user("secrestart", self.role(["server"]))
        st, d, _ = srv.call("/api/restarts", {"auto_update": True})
        self.assertEqual(st, 403, d)
        self.assertFalse(D.APP.settings.get("auto_update"))
        st, d, _ = srv.call("/api/restarts", {"auto_update": False, "at": "05:00"})       # unchanged: fine
        self.assertEqual(st, 200, d)
        st, d, _ = self.user("secrestart2", "admin").call("/api/restarts", {"auto_update": True})
        self.assertEqual(st, 200, d)
        self.assertTrue(D.APP.settings.get("auto_update"))

    def test_viewer_refresh_reads_the_cached_power_state(self):
        calls = []

        def fetch():
            calls.append(1)
            d = {"ok": True, "adapters": [], "can_sleep": False, "rtc": False}
            D._POWER.update(t=time.time(), data=d)
            return d
        viewer = self.user("secpower", "viewer")
        with mock.patch.object(D, "_power_status_fetch", fetch), \
                mock.patch.dict(D._POWER, {"t": time.time() - 20, "data": {"ok": True, "adapters": []}}):
            for _ in range(5):
                self.assertEqual(viewer.call("/api/power?refresh=1")[0], 200)
            self.assertEqual(calls, [])
            self.assertEqual(self.owner.call("/api/power?refresh=1")[0], 200)
            self.assertEqual(calls, [1])
            self.owner.call("/api/power?refresh=1")             # again at once: the answer just made is used
            self.assertEqual(calls, [1])

    def test_telegram_find_only_suggests(self):
        tok = D.APP.secrets.get("TELEGRAM_TOKEN")
        self.addCleanup(D.APP.secrets.set, "TELEGRAM_TOKEN", tok or "")
        D.APP.secrets.set("TELEGRAM_TOKEN", "123456789:" + "A" * 35)
        D.APP.settings.update({"telegram_chat": "111"})
        ups = {"ok": True, "result": [
            {"update_id": 1, "message": {"chat": {"id": 111, "type": "private", "first_name": "Owner"},
                                         "from": {"username": "owner_real"}, "text": "hi"}},
            {"update_id": 2, "my_chat_member": {"chat": {"id": -100999, "type": "supergroup", "title": "Owner"},
                                                "from": {"username": "stranger_x"}}}]}
        with mock.patch.object(D.urllib.request, "urlopen", lambda req, timeout=None: io.BytesIO(json.dumps(ups).encode())):
            st, d, _ = self.owner.call("/api/integrations", {"telegram_find": True})
        self.assertEqual(st, 200, d)
        self.assertEqual(d["found"], {"id": "-100999", "title": "Owner", "kind": "group", "sender": "@stranger_x"})
        self.assertIn("@stranger_x", d["note"])
        self.assertEqual(D.APP.settings.get("telegram_chat"), "111")      # nothing saved until the owner says so


if __name__ == "__main__":
    unittest.main()
