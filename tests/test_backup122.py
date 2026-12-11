"""1.22: the hourly cap of repository downloads per server (with a ceiling for the whole dashboard), and complete
exports / backups: the game data (credits, garages, lap times, classes, championship, challenges, sign-ups...)
and the server's dashboard data (events, timed messages, mod sets, public profiles, team access...) go out and
come back. The round trip imports into an empty dashboard in a second process. Nothing here talks to the internet."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def make_server(iid):
    """An extra server on the harness dashboard (folders, config, registered), removed again by the returned call."""
    d = os.path.join(D.SERVERS_DIR, iid)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "ServerConfig.toml"), "w") as fh:
        fh.write('[General]\nName = "Backup test"\nPort = 30819\nAuthKey = ""\nMap = "/levels/gridmap_v2/info.json"\n'
                 'MaxPlayers = 8\nPrivate = true\n')
    with D.LOCK:
        D.INSTANCES[iid] = D.Instance(iid, {"name": "Backup test"})

    def gone():
        with D.LOCK:
            D.INSTANCES.pop(iid, None)
        shutil.rmtree(d, ignore_errors=True)
        D.use_server("main")
    return gone


# ============================================================================= hourly cap per server
class HourCap(unittest.TestCase):
    def setUp(self):
        harness.start()
        self.addCleanup(self.clear)
        self.clear()

    def clear(self):
        with D.LOCK:
            D.MODB_HOUR.clear()
            D.MODB_BATCHES.clear()
            D.MODB_JOBS.clear()
        D.use_server("main")

    def fill(self, iid, n, ago=60):
        t = time.time() - ago
        with D.LOCK:
            D.MODB_HOUR.extend((t, iid) for _ in range(n))

    def test_limits(self):
        self.assertEqual((D.MODB_HOUR_MAX, D.MODB_HOUR_ALL_MAX), (120, 300))

    def test_one_server_cant_use_up_the_others(self):
        self.fill("main", 120)
        self.assertEqual(D.modb_hour_hit("main"), "hour")
        self.assertEqual(D.modb_hour_hit("s2"), "")
        self.assertIsNone(D.modb_hour_error("s2"))
        self.assertEqual(D.modb_hour_error("main"),
                         "That's 120 downloads from beamng.com for this server in the last hour. The limit is 120 an hour "
                         "for each server, to be kind to the site. Try again later.")
        D.use_server("main")                     # no id: the server of this request
        self.assertEqual(D.modb_hour_error(), D.modb_hour_error("main"))

    def test_ceiling_for_all_servers(self):
        for iid in ("a", "b"):
            self.fill(iid, 119)
        self.fill("c", 62)
        self.assertEqual(D.modb_hour_count(), 300)
        self.assertEqual([D.modb_hour_hit(i) for i in ("a", "c", "d")], ["hourall"] * 3)
        self.assertEqual(D.modb_hour_error("d"),
                         "That's 300 downloads from beamng.com for all servers of this dashboard together in the last hour. "
                         "The limit for all servers together is 300 an hour, to be kind to the site. Try again later.")
        self.fill("a", 1)                        # its own limit is named first
        self.assertEqual(D.modb_hour_hit("a"), "hour")

    def test_old_hour_and_old_entries(self):
        self.fill("a", 50, ago=4000)             # older than an hour: dropped
        self.assertEqual(D.modb_hour_count("a"), 0)
        with D.LOCK:
            D.MODB_HOUR.extend([time.time() - 10] * 120)     # saved by 1.21: no server, counts for every server
        self.assertEqual((D.modb_hour_hit("a"), D.modb_hour_hit("zz")), ("hour", "hour"))

    def test_add_counts_for_its_server(self):
        D.modb_hour_add("s7")
        self.assertEqual((D.modb_hour_count("s7"), D.modb_hour_count("main"), D.modb_hour_count()), (1, 0, 1))

    def test_survives_a_restart(self):
        t = time.time()
        with D.LOCK:
            D.MODB_HOUR.extend([(t - 30, "main"), (t - 20, "s2")])
        D.APP.save_state()
        saved = json.loads(json.dumps(D.APP.state["modb_hour"]))         # as state.json gives it back
        self.assertEqual(saved, [[t - 30, "main"], [t - 20, "s2"]])
        D.modb_hour_load(saved + [[t - 4000, "main"], [t - 5, 7], [t - 5, ""], [t - 5, "x" * 65], ["x", "main"],
                                  [True, "main"], [t + 9999, "main"], t - 8, {"t": t}, [t - 1, "main", 3]])
        self.assertEqual(list(D.MODB_HOUR), [(t - 30, "main"), (t - 20, "s2"), t - 8])
        self.assertEqual((D.modb_hour_count("main"), D.modb_hour_count("s2"), D.modb_hour_count("s3")), (2, 2, 1))
        D.modb_hour_load(None)
        self.assertEqual(len(D.MODB_HOUR), 0)

    def test_batch_halts_on_the_ceiling_with_its_own_text(self):
        gone = make_server("cap1")
        self.addCleanup(gone)
        for iid in ("x", "y", "z"):
            self.fill(iid, 100)
        calls = []
        with mock.patch.object(D, "MODB_BATCH_GAP", 0), \
                mock.patch.object(D, "modb_install", lambda job, iid, rid: calls.append(rid)):
            b = D.modb_batch_start("cap1", "pack", [11, 12])
            end = time.time() + 10
            while not b["finished"] and time.time() < end:
                time.sleep(0.02)
        self.assertEqual((b["halted"], calls), ("hourall", []))
        self.assertEqual([it["error"] for it in b["items"]],
                         ["Not started: the limit of 300 downloads an hour for all servers together was reached."] * 2)

    def test_batch_halts_on_its_own_limit_only(self):
        gone = make_server("cap2")
        self.addCleanup(gone)
        self.fill("cap2", 120)
        self.fill("main", 100)
        calls = []
        with mock.patch.object(D, "MODB_BATCH_GAP", 0), \
                mock.patch.object(D, "modb_install", lambda job, iid, rid: (calls.append(rid), job.update(ok=False, finished=True))):
            b = D.modb_batch_start("cap2", "pack", [21])
            end = time.time() + 10
            while not b["finished"] and time.time() < end:
                time.sleep(0.02)
        self.assertEqual((b["halted"], calls), ("hour", []))
        self.assertEqual(b["items"][0]["error"], "Not started: this server's limit of 120 downloads an hour was reached.")
        self.assertEqual(D.modb_hour_hit("main"), "")      # main still may

    def test_busy_text_says_whose_batch(self):
        gone = make_server("cap3")
        self.addCleanup(gone)
        b = {"server": "cap3", "items": [{"state": "waiting"}, {"state": "running", "job": "j"}]}
        D.use_server("cap3")
        self.assertEqual(D.modb_busy_msg(b), "Mods are already being added on this server (2 left). Wait for that to finish, "
                                             "or stop it.")
        D.use_server("main")
        self.assertEqual(D.modb_busy_msg(b), "Mods are being added on another server of this dashboard (2 left). Only one "
                                             "server can add mods at a time: wait for that to finish.")

    def test_auto_update_skips_only_the_server_at_its_limit(self):
        gone = make_server("cap4")
        self.addCleanup(gone)
        self.fill("main", 120)
        started = []
        ups = {"m.zip": {"update": True, "resource_id": 5, "latest_id": 6}}
        with mock.patch.object(D, "mod_update_mode", lambda s: "always"), \
                mock.patch.object(D, "online_names", lambda: []), \
                mock.patch.object(D, "modb_update_start", lambda iid, todo, u, mode: started.append(iid) or {"id": "b"}), \
                mock.patch.object(D.APP, "mod_updates", {"main": ups, "cap4": ups}, create=True):
            self.assertEqual(D.APP.mod_auto_update(), {"id": "b"})
            self.assertEqual(started, ["cap4"])
            self.fill("cap4", 120)
            self.fill("q", 60)                   # 300 together: nothing starts at all
            started.clear()
            self.assertIsNone(D.APP.mod_auto_update())
            self.assertEqual(started, [])


# ============================================================================= complete exports and backups
SRC = "bk1"
GAMES = {     # every game data file of 1.19-1.21 (and the older ones), with made-up rows
    "wallet.tsv": "#v\t1\n#ops\t3\n#day\t2026-12-01\nAnna\t500\t300\t150\t50\t0\t10\t5\t1764500000\n#end\n",
    "garage.tsv": "Anna\tetk800\t1764500000\t200\tbuy\n#end\n",
    "cosmetics.tsv": "Anna\ttitle:rookie\t1764500000\t0\tgift\n#end\n",
    "walletops.tsv": "4\t1764500100\tgive\tAnna\t25\tprize\towner\n",
    "money.txt": "on=on\nminute=2\nprice=etk800\t200\n",
    "champ.tsv": "#rounds\t3\nAnna\t25\n",
    "champs.tsv": "s1\tWinter cup\t3\t1764000000\t1764500000\t1\tAnna\tx\n",
    "champfinal.tsv": "s1\tAnna\t75\n",
    "challenges.txt": "mode=on\ndaily=3\n",
    "challenges.tsv": "#day\t2026-12-01\nAnna\tdrive_km\t12\n",
    "classes.txt": "mode=on\nrev=1764500000000\nclass=a\ton\tFast\n",
    "classlaps.tsv": "t1\ta\tAnna\t61234\tetk800\t1764500000\n",
    "laptimes.tsv": "t1\tAnna\t61234\tetk800\t1764500000\n",
    "tracks.tsv": "t1\tRing\tgridmap_v2\tloop\t0,0,0;10,0,0\n",
    "laps.txt": "mode=on\nradius=15\n",
    "signups.tsv": "ev1@1764540000\tAnna\t1764500000\n",
    "profiles.txt": "mode=on\n",
    "profiles.tsv": "Anna\tpublic\n",
    "records.tsv": "Anna\t210\t12000\t3600\n",
    "gamestats.tsv": "Anna\t3\t1\n",
    "badges.tsv": "Anna\tfirst_win\t1764500000\n",
    "drift.tsv": "Anna\t12000\n",
    "events.log": '{"t":1764500000,"ev":"join","id":0,"name":"Anna"}\n',
    "vehicles.txt": "mode=on\nblock=pigeon\n",
    "tools.txt": "tp=on\n",
    "mapvote.txt": "mode=off\n",
    "verified.txt": "Anna\n",
}
NOT_CARRIED = {"actions.txt": "kick\tAnna\n", "discord.txt": "on=on\nname=stranger\n", "chatlang.tsv": "x\ty\n",
               "online.json": '{"players":["Anna"]}', "signup.txt": "mode=on\n", "bridge.txt": "bridge=on\n"}
SECRETS = ("OVERLAYSECRETKEY123", "PWHASHSECRET456", "TOTPSECRET789")


def source_meta():
    ev, err = D.clean_event({"id": "ev1", "name": "Race night", "days": [5], "at": "20:00", "minutes": 60,
                             "map": "gridmap_v2", "announce": 30, "text": "Bring a fast car"},
                            set(D.BUILTIN_MAPS), set(), [])
    assert not err, err
    return {
        "events": [ev],
        "event_signup": {"on": True, "remind": 30, "max": 20, "interested": False},
        "event_discord": {"on": True},
        "timed_msgs": [{"at": "20:00", "days": [1, 3], "text": "Race at 9", "discord": False, "on": True}],
        "mod_sets": [{"name": "Set A", "mods": ["a.zip", "b.zip"]}],
        "profiles": {"on": True, "board": True, "time": False, "hidden": ["bob"]},
        "recap": {"on": True, "day": 5, "hour": 18},
        "results_post": {"on": True},
        "join_alerts": {"enabled": True, "players": ["Anna"], "mention": "<@123456789>", "address": False},
        "discord_gate": {"on": False, "role": "4242"},
        "chat_lang": "de",
        "player_notes": {"bob": [{"id": "ab12", "t": 1764500000, "by": "owner", "text": "Warned for ramming"}]},
        "maintenance": {"on": False, "message": "Back soon", "allow": ["Anna"], "since": 0, "kick": True},
        "restart": dict(D.RESTART_DEFAULTS, on=True, every=12),
        "rotation": dict(D.ROTATION_DEFAULTS, on=True, maps=["gridmap_v2", "italy"]),
        "desc_modsize": True,
    }


RUNTIME = {"overlay": {"key": SECRETS[0]}, "event_active": {"id": "ev1", "end": 1},
           "dc_events": {"ev1": {"gid": "1", "eid": "2", "st": 1, "state": "sched"}}, "money_seq": 4, "reviewed": True}

# the second process: an empty harness dashboard that imports the file and says what it has afterwards
CHILD = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
import harness
from harness import D
harness.start()
D.use_server("main")
pre = json.loads(sys.argv[3])
if pre.get("users"):
    D.save_users(pre["users"])
cap = D._Capture()
D.Handler._import_zip(cap, sys.argv[2], json.loads(sys.argv[4]))
code, body = cap.result
sd = D.I().STATS_DIR
files = {}
for n in sorted(os.listdir(sd)):
    p = os.path.join(sd, n)
    if os.path.isfile(p) and n != "main.lua":
        with open(p, "rb") as f:
            files[n] = f.read().decode("utf-8", "replace")
out = {"code": code, "body": body, "files": files, "meta": {k: D.I().meta.get(k) for k in D.EXPORT_META_KEYS},
       "other_meta": sorted(k for k in D.I().meta if k not in D.EXPORT_META_KEYS),
       "roles": D.load_roles(), "users": [{k: u.get(k) for k in ("name", "role", "servers")} for u in D.load_users()]}
sys.stdout.write("\n@@RESULT@@" + json.dumps(out))
'''


def run_child(zpath, pre=None, q=None, cwd=None):
    d = tempfile.mkdtemp(prefix="es-bk-child-")
    try:
        script = os.path.join(d, "child.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(CHILD)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        env.pop("BEAMMP_DIR", None)
        r = subprocess.run([sys.executable, script, HERE, zpath, json.dumps(pre or {}), json.dumps(q or {})],
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=180, cwd=d)
        if "@@RESULT@@" not in r.stdout:
            raise AssertionError("child failed: %s %s" % (r.stdout[-2000:], r.stderr[-3000:]))
        return json.loads(r.stdout.split("@@RESULT@@", 1)[1])
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Complete(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.start()

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-bk122-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(make_server(SRC))
        for p in (mock.patch.object(D, "USERS_FILE", os.path.join(self.dir, "users.json")),
                  mock.patch.object(D, "ROLES_FILE", os.path.join(self.dir, "roles.json")),
                  mock.patch.object(D, "BACKUP_DIR", os.path.join(self.dir, "backups"))):
            p.start()
            self.addCleanup(p.stop)
        D.use_server(SRC)
        self.sd = D.I().STATS_DIR
        for n, body in list(GAMES.items()) + list(NOT_CARRIED.items()):
            with open(os.path.join(self.sd, n), "w", encoding="utf-8", newline="") as f:
                f.write(body)
        self.meta = source_meta()
        D.set_server_meta(SRC, **self.meta, **RUNTIME)
        D.save_roles([{"id": "c_abcdef12", "name": "Race marshal", "perms": ["players"]},
                      {"id": "c_unused99", "name": "Unused", "perms": []}])
        D.save_users([{"name": "helper1", "role": "viewer", "servers": {SRC: "c_abcdef12"}, "pw": SECRETS[1],
                       "totp": SECRETS[2]},
                      {"name": "mod2", "role": "moderator", "pw": "x"},
                      {"name": "other3", "role": "viewer", "servers": {"main": "viewer"}, "pw": "x"}])

    def export(self, **kw):
        D.use_server(SRC)
        zp = os.path.join(self.dir, "export-%d.zip" % len(os.listdir(self.dir)))
        D.build_export(zp, False, **kw)
        return zp

    def full_size(self):
        with zipfile.ZipFile(self.export()) as z:
            return z.getinfo(D.EXPORT_DATA).file_size

    def data(self, zp):
        with zipfile.ZipFile(zp) as z:
            return json.loads(z.read(D.EXPORT_DATA))

    # ---------- what goes out
    def test_export_carries_every_feature_and_no_secret(self):
        zp = self.export()
        with zipfile.ZipFile(zp) as z:
            names = set(z.namelist())
            blob = b"".join(z.read(n) for n in names)
            exp = json.loads(z.read("easyserver-export.json"))
        self.assertEqual({n[6:] for n in names if n.startswith("games/")}, set(GAMES))
        self.assertTrue(exp["includes_games"] and exp["includes_data"])
        self.assertLess(len(json.dumps(exp)), 1024 * 1024)      # 1.21 refuses a bigger one
        d = self.data(zp)
        self.assertEqual(d["server_meta"], json.loads(json.dumps(self.meta)))
        self.assertEqual(d["team"], {"users": [{"name": "helper1", "role": "c_abcdef12"}, {"name": "mod2", "role": "moderator"}],
                                     "roles": [{"id": "c_abcdef12", "name": "Race marshal", "perms": ["players"]}]})
        for s in SECRETS:
            self.assertNotIn(s.encode(), blob)
        for n in ("pw", "totp", "overlay", "dc_events", "event_active"):
            self.assertNotIn('"%s"' % n, json.dumps(d))

    def test_nightly_backup_carries_them_too(self):
        name = D.make_backup(D.INSTANCES[SRC], False)
        with zipfile.ZipFile(os.path.join(D.BACKUP_DIR, name)) as z:
            names = z.namelist()
        self.assertIn("games/wallet.tsv", names)
        self.assertIn(D.EXPORT_DATA, names)
        self.assertNotIn("games/actions.txt", names)

    def test_size_caps(self):
        with mock.patch.object(D, "EXPORT_GAMES_TOTAL", 300):
            d = self.data(self.export())
        left = d["games_left_out"]
        self.assertTrue(left)
        sizes = {n: len(GAMES[n].encode()) for n in GAMES}
        kept = [n for n in GAMES if n not in left]
        self.assertLessEqual(sum(sizes[n] for n in kept), 300)
        self.assertLessEqual(max(sizes[n] for n in kept), min(sizes[n] for n in left))    # smallest first
        with mock.patch.object(D, "EXPORT_DATA_MAX", self.full_size() - 1):
            d = self.data(self.export())
        self.assertEqual(d["left_out"], ["player_notes"])
        self.assertNotIn("player_notes", d["server_meta"])

    # ---------- the round trip
    def test_round_trip_into_an_empty_dashboard(self):
        zp = self.export()
        pre = {"users": [{"name": "helper1", "role": "viewer", "servers": {"other": "viewer"}, "pw": "y"}]}
        r = run_child(zp, pre)
        self.assertEqual(r["code"], 200, r["body"])
        for n, body in GAMES.items():
            self.assertEqual(r["files"].get(n), body, n)
        for n in ("actions.txt", "online.json", "bridge.txt"):
            self.assertNotIn(n, r["files"])
        self.assertNotIn("stranger", r["files"].get("discord.txt", ""))        # rebuilt there, not copied
        self.assertNotEqual(r["files"].get("chatlang.tsv", ""), NOT_CARRIED["chatlang.tsv"])
        self.assertIn("mode=on", r["files"].get("signup.txt", ""))               # rebuilt from the sign-up setting
        self.assertEqual({k: v for k, v in r["meta"].items() if v is not None}, json.loads(json.dumps(self.meta)))
        for k in ("overlay", "dc_events", "event_active", "money_seq"):
            self.assertNotIn(k, r["other_meta"])
        self.assertEqual(r["roles"], [{"id": "c_abcdef12", "name": "Race marshal", "perms": ["players"]}])
        # an import never changes who may use this server (final pass): helper1 is listed for the owner instead
        self.assertEqual(r["users"], [{"name": "helper1", "role": "viewer", "servers": {"other": "viewer"}}])
        rep = r["body"]["report"]
        self.assertEqual(rep["team"], {"roles_added": 1, "access_back": 0})
        self.assertIn("team access isn't changed by an import - check these accounts under Settings → Users & roles: helper1",
                      rep["skipped"])
        self.assertIn("team accounts that aren't on this dashboard: mod2 (invite them again under Settings → Users & roles)",
                      rep["skipped"])
        self.assertEqual(sorted(rep["data"]), sorted(self.meta))
        self.assertEqual(sorted(rep["games"]), sorted(GAMES))
        self.assertNotIn("restarted", rep)

    def test_restore_like_the_backups_page_and_settings_import(self):
        zp = self.export()
        # how things are now: newer data, and settings that came later
        with open(os.path.join(self.sd, "wallet.tsv"), "w") as f:
            f.write("#v\t1\n#end\n")
        D.set_server_meta(SRC, events=None, timed_msgs=[], player_notes={"zed": []}, overlay={"key": "kept"})
        for q in ({"settings": "1", "mods": "0"}, {}):          # Backups -> Restore, and Settings -> Import
            cap = D._Capture()
            D.use_server(SRC)
            D.Handler._import_zip(cap, zp, q)
            self.assertEqual(cap.result[0], 200, cap.result)
            with open(os.path.join(self.sd, "wallet.tsv")) as f:
                self.assertEqual(f.read(), GAMES["wallet.tsv"])
            self.assertEqual({k: D.INSTANCES[SRC].meta.get(k) for k in self.meta}, json.loads(json.dumps(self.meta)))
            self.assertEqual(D.INSTANCES[SRC].meta["overlay"], {"key": "kept"})      # never in a file: stays
        # the Mods page's own import (settings=0) leaves the game data and the settings alone
        with open(os.path.join(self.sd, "wallet.tsv"), "w") as f:
            f.write("#v\t1\n#end\n")
        D.set_server_meta(SRC, events=None)
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {"settings": "0"})
        with open(os.path.join(self.sd, "wallet.tsv")) as f:
            self.assertEqual(f.read(), "#v\t1\n#end\n")
        self.assertIsNone(D.INSTANCES[SRC].meta.get("events"))

    def test_a_missing_setting_goes_back_to_its_default(self):
        D.set_server_meta(SRC, recap=None, mod_sets=None)
        zp = self.export()
        D.set_server_meta(SRC, recap={"on": True, "day": 1, "hour": 1}, mod_sets=[{"name": "New", "mods": []}])
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "0"})
        self.assertEqual((D.INSTANCES[SRC].meta.get("recap"), D.INSTANCES[SRC].meta.get("mod_sets")), (None, None))

    def test_notes_left_out_of_a_full_file_stay(self):
        with mock.patch.object(D, "EXPORT_DATA_MAX", self.full_size() - 1):
            zp = self.export()
        D.set_server_meta(SRC, player_notes={"zed": [{"id": "1", "t": 5, "by": "owner", "text": "newer"}]})
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "0"})
        self.assertEqual(list(D.INSTANCES[SRC].meta["player_notes"]), ["zed"])

    def test_running_server_is_stopped_while_the_data_goes_in(self):
        zp = self.export()
        seen = []
        srv = D.INSTANCES[SRC].server

        def act(a):
            with open(os.path.join(self.sd, "wallet.tsv")) as f:
                seen.append((a, f.read() == GAMES["wallet.tsv"]))
            return {"ok": True}
        with open(os.path.join(self.sd, "wallet.tsv"), "w") as f:
            f.write("old")
        with mock.patch.object(srv, "status", lambda: {"state": "running"}, create=True), \
                mock.patch.object(srv, "action", act, create=True):
            cap = D._Capture()
            D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "0"})
        self.assertEqual(seen, [("stop", False), ("start", True)])
        self.assertTrue(cap.result[1]["note"].startswith(
            "The server was stopped while its game data went back in, and started again. "), cap.result)

    # ---------- final pass (1.22): what an import may not do
    def test_a_restore_never_gives_access_back(self):
        zp = self.export()                              # helper1 is c_abcdef12 on this server in the file
        D.save_users([{"name": "helper1", "role": "viewer", "servers": {SRC: "viewer"}, "pw": "x"},
                      {"name": "other3", "role": "viewer", "servers": {"main": "viewer"}, "pw": "x"}])
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "0"})
        self.assertEqual(cap.result[0], 200, cap.result)
        users = {u["name"]: u["servers"] for u in D.load_users()}
        self.assertEqual(users, {"helper1": {SRC: "viewer"}, "other3": {"main": "viewer"}})     # demoted stays demoted
        rep = cap.result[1]["report"]
        self.assertEqual(rep["team"]["access_back"], 0)
        self.assertIn("team access isn't changed by an import - check these accounts under Settings → Users & roles: helper1",
                      rep["skipped"])

    def crafted(self, data, raw=None):
        zp = os.path.join(self.dir, "crafted-%d.zip" % len(os.listdir(self.dir)))
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Crafted"\nPort = 30819\nMap = "/levels/italy/info.json"\n')
            z.writestr("games/wallet.tsv", GAMES["wallet.tsv"])
            z.writestr(D.EXPORT_DATA, json.dumps(data))
        if raw:
            with open(zp, "rb") as f:
                b = f.read()
            with open(zp, "wb") as f:
                f.write(b.replace(raw[0], raw[1], 1))
        return zp

    def test_a_crafted_file_gives_nobody_access(self):
        zp = self.crafted({"server_meta": {}, "team": {"users": [{"name": "other3", "role": "admin"}],
                                                        "roles": [{"id": "c_evil0001", "name": "Evil", "perms": ["settings"]}]}})
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        self.assertEqual(next(u for u in D.load_users() if u["name"] == "other3")["servers"], {"main": "viewer"})

    def test_a_damaged_data_entry_is_skipped_not_a_500(self):
        zp = self.crafted({"server_meta": {"chat_lang": "de"}}, raw=(b'"chat_lang": "de"', b'"chat_lang": "fr"'))
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        rep = cap.result[1]["report"]
        self.assertIn(D.EXPORT_DATA, rep["skipped"])
        self.assertTrue(rep.get("config"))                      # the config still went in

    def test_mod_packs_with_names_the_page_refuses_are_left_out(self):
        sets = [{"name": "bad<%d>" % i, "mods": ["a.zip"]} for i in range(30)] + \
            [{"name": "Good", "mods": ["a.zip"] * 3 + ["b.zip"]}, {"name": "good", "mods": []}]
        zp = self.crafted({"server_meta": {"mod_sets": sets}})
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        self.assertEqual(D.INSTANCES[SRC].meta["mod_sets"], [{"name": "Good", "mods": ["a.zip", "b.zip"]}])
        self.assertIn("mod pack: bad<0>", cap.result[1]["report"]["skipped"])

    def test_a_move_keeps_light_mode_parked_maps_and_their_events(self):
        D.use_server(SRC)
        with zipfile.ZipFile(os.path.join(D.I().DISABLED_DIR, "bigmap.zip"), "w") as z:
            z.writestr("levels/bigmap/info.json", "{}")
        ev, err = D.clean_event({"id": "ev9", "name": "Big map night", "days": [5], "at": "20:00", "minutes": 60,
                                 "map": "bigmap", "announce": 30, "text": ""}, {"bigmap"}, set(), [])
        self.assertFalse(err)
        D.set_server_meta(SRC, light_maps=True, parked_maps=["bigmap.zip"], events=[ev])
        zp = os.path.join(self.dir, "move.zip")
        D.build_export(zp, True)
        with open(os.path.join(D.SERVERS_DIR, SRC, "ServerConfig.toml"), "w") as fh:     # moved away: its port is free
            fh.write('[General]\nName = "Backup test"\nPort = 30821\nAuthKey = ""\n')
        self.addCleanup(make_server("bk2"))
        D.use_server("bk2")
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "1", "games": "1"})
        self.assertEqual(cap.result[0], 200, cap.result)
        meta = D.INSTANCES["bk2"].meta
        self.assertEqual((meta.get("light_maps"), meta.get("parked_maps")), (True, ["bigmap.zip"]))
        self.assertEqual([e["id"] for e in meta.get("events") or []], ["ev9"])
        self.assertFalse([x for x in cap.result[1]["report"]["skipped"] if x.startswith("event:")])

    def test_a_file_cannot_park_a_mod_that_holds_no_map(self):
        # final check: light mode off turns every parked mod on, so a turned-off car must not come in as parked
        D.use_server(SRC)
        with zipfile.ZipFile(os.path.join(D.I().DISABLED_DIR, "offcar.zip"), "w") as z:
            z.writestr("vehicles/offcar/x.jbeam", "{}")
        with zipfile.ZipFile(os.path.join(D.I().DISABLED_DIR, "offmap.zip"), "w") as z:
            z.writestr("levels/offmap/info.json", "{}")
        zp = self.crafted({"server_meta": {"light_maps": True, "parked_maps": ["offcar.zip", "offmap.zip"]}})
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        self.assertEqual(D.INSTANCES[SRC].meta.get("parked_maps"), ["offmap.zip"])
        D.light_off(D.INSTANCES[SRC])
        self.assertTrue(os.path.isfile(os.path.join(D.I().DISABLED_DIR, "offcar.zip")))

    def test_export_needs_players_for_a_custom_role(self):
        class Cap(D._Capture):
            _export_players_ok = D.Handler._export_players_ok
        D.save_roles([{"id": "c_settings1", "name": "Settings only", "perms": ["settings"]},
                      {"id": "c_both0001", "name": "Both", "perms": ["settings", "players"]}])
        D.save_users([{"name": "sett1", "role": "c_settings1", "pw": "x"}, {"name": "both1", "role": "c_both0001", "pw": "x"}])
        D.use_server(SRC)
        for user, role, want in (("sett1", "c_settings1", 403), ("both1", "c_both0001", 200), ("owner", "owner", 200)):
            for fn in (D.Handler.get_export, D.Handler.get_backups_download):
                cap = Cap()
                cap.sess = {"user": user, "role": role}
                if want == 403:
                    fn(cap, {})
                    self.assertEqual(cap.result[0], 403, (user, fn))
                else:
                    self.assertTrue(cap._export_players_ok(), user)

    def test_old_export_still_imports(self):
        """A 1.21 file: no games/, no easyserver-data.json; the restart and rotation it always had come back now."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Old"\nPort = 30819\nMap = "/levels/italy/info.json"\n')
            z.writestr("easyserver-export.json", json.dumps({"format": "beammp-easyserver-export", "version": 1,
                                                             "settings": {}, "server_meta": {"restart": {"on": True, "every": 6},
                                                                                             "rotation": "bad"}}))
            z.writestr("messages.txt", "welcome=Hi\n")
        zp = os.path.join(self.dir, "old.zip")
        with open(zp, "wb") as f:
            f.write(buf.getvalue())
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        m = D.INSTANCES[SRC].meta
        self.assertEqual(m["restart"], dict(D.RESTART_DEFAULTS, on=True, every=6))
        self.assertEqual(m["rotation"], self.meta["rotation"])           # a bad value doesn't change it
        self.assertEqual(m["events"], self.meta["events"])               # nothing about events in the file: kept
        with open(os.path.join(self.sd, "wallet.tsv")) as f:
            self.assertEqual(f.read(), GAMES["wallet.tsv"])

    def test_damaged_or_odd_data_file(self):
        deep = "[" * 100000 + "]" * 100000
        odd = {"server_meta": {"events": [{"name": "x"}, "y", {"id": "e2", "name": "Ok", "days": [1], "at": "9:05",
                                                               "minutes": 30, "map": "italy"}],
                               "timed_msgs": "x", "mod_sets": [{"name": 1}], "profiles": [1], "recap": {"day": 99},
                               "join_alerts": {"players": ["bad\nname"], "mention": "@all <script>"},
                               "chat_lang": "../../x", "player_notes": {"a": "b", "": [{"t": 1, "text": "x"}]},
                               "maintenance": {"on": "yes", "allow": "x", "since": "1", "message": 5},
                               "restart": {"every": "12", "on": True}, "rotation": {"maps": [1, 2]},
                               "desc_modsize": "yes", "event_signup": None, "unknown_key": {"x": 1}},
               "team": {"roles": [{"id": "c_zzzzzzzz", "name": "admin"}, {"id": "bad"}], "users": [{"name": "../x"}, 5]}}
        for body in ("not json", deep, json.dumps([1]), json.dumps({"server_meta": 5}), json.dumps(odd)):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("ServerConfig.toml", '[General]\nName = "Odd"\nPort = 30819\n')
                z.writestr(D.EXPORT_DATA, body)
            zp = os.path.join(self.dir, "odd.zip")
            with open(zp, "wb") as f:
                f.write(buf.getvalue())
            cap = D._Capture()
            D.use_server(SRC)
            D.Handler._import_zip(cap, zp, {})
            self.assertEqual(cap.result[0], 200, (body[:40], cap.result))
        m = D.INSTANCES[SRC].meta
        self.assertEqual([e["id"] for e in m["events"]], ["e2"])
        self.assertEqual(m["events"][0]["at"], "09:05")
        for k in ("timed_msgs", "mod_sets", "chat_lang", "player_notes", "desc_modsize", "unknown_key"):
            self.assertNotIn(k, m)
        self.assertEqual(m["recap"], {"on": False, "day": 6, "hour": 19})
        self.assertEqual(m["join_alerts"], {"enabled": False, "players": [], "mention": "", "address": False})
        self.assertEqual(m["maintenance"], {"on": False, "message": "The server is in maintenance - back soon!", "allow": [],
                                            "since": 0, "kick": True})
        self.assertEqual(m["restart"], dict(D.RESTART_DEFAULTS, on=True))
        self.assertEqual(m["rotation"], D.ROTATION_DEFAULTS)
        self.assertNotIn("event_signup", m)        # not a setting: back to its default (off)
        self.assertEqual([r["id"] for r in D.load_roles()], ["c_abcdef12", "c_unused99"])

    def test_too_big_data_file_is_skipped(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Big"\nPort = 30819\n')
            z.writestr(D.EXPORT_DATA, " " * (D.EXPORT_DATA_MAX + 1))
        zp = os.path.join(self.dir, "big.zip")
        with open(zp, "wb") as f:
            f.write(buf.getvalue())
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200)
        self.assertIn(D.EXPORT_DATA + " (too large)", cap.result[1]["report"]["skipped"])
        self.assertEqual(D.INSTANCES[SRC].meta["events"], self.meta["events"])

    def test_a_move_file_without_the_new_skips(self):
        """A 1.21 move carried actions.txt and discord.txt: they don't go in any more."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Move"\nPort = 30819\n')
            z.writestr("games/actions.txt", "kick\tAnna\n")
            z.writestr("games/laptimes.tsv", "t9\tBo\t1\tx\t1\n")
        zp = os.path.join(self.dir, "move.zip")
        with open(zp, "wb") as f:
            f.write(buf.getvalue())
        os.remove(os.path.join(self.sd, "actions.txt"))
        cap = D._Capture()
        D.Handler._import_zip(cap, zp, {"settings": "1", "mods": "1", "games": "1"})
        self.assertIn("games/actions.txt", cap.result[1]["report"]["skipped"])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "actions.txt")))
        with open(os.path.join(self.sd, "laptimes.tsv")) as f:
            self.assertEqual(f.read(), "t9\tBo\t1\tx\t1\n")

    # ---------- review: values its pages never save, damaged and huge entries, two imports at once
    def zip_of(self, entries, name="x.zip", stored=False):
        zp = os.path.join(self.dir, name)
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED) as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Rv"\nPort = 30819\n')
            for n, body in entries.items():
                z.writestr(n, body)
        return zp

    def test_values_a_page_never_saves_dont_break_the_import(self):
        """int("²") raised, "days": 5 raised, and a restart "every": 0 or "at": "x" stopped the schedule and the page."""
        sm = {"timed_msgs": [{"at": "20:00", "days": ["²", 1], "text": "a"}, {"at": "20:00", "days": 5, "text": "b"}],
              "events": [{"id": "e1", "name": "x", "days": 5, "at": "9:00", "minutes": 30, "map": "italy"}],
              "restart": {"on": True, "every": 0, "at": "x", "warn": 999, "when": "never"},
              "rotation": {"on": True, "every": 7, "at": "7:5", "warn": 15, "maps": ["italy", "x" * 500]}}
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, self.zip_of({D.EXPORT_DATA: json.dumps({"server_meta": sm})}), {})
        self.assertEqual(cap.result[0], 200, cap.result)
        m = D.INSTANCES[SRC].meta
        self.assertEqual(m["timed_msgs"], [{"at": "20:00", "days": [1], "text": "a", "discord": False, "on": True}])
        self.assertEqual(m["events"], [])
        self.assertEqual(m["restart"], dict(D.RESTART_DEFAULTS, on=True))
        self.assertEqual(m["rotation"], dict(D.ROTATION_DEFAULTS, on=True))
        D.next_clear(D.restart_cfg(D.INSTANCES[SRC]))
        old = {"server_meta": {"restart": {"on": True, "every": 6, "at": "5:30", "warn": 15, "when": "empty"}}}
        D.Handler._import_zip(cap, self.zip_of({D.EXPORT_DATA: json.dumps(old)}), {})
        self.assertEqual(D.INSTANCES[SRC].meta["restart"], {"on": True, "every": 6, "at": "05:30", "warn": 15, "when": "empty"})

    def test_damaged_and_too_many_game_files(self):
        zp = self.zip_of({"games/laptimes.tsv": "A" * 4000, "games/records.tsv": "ok\n"}, stored=True)
        with open(zp, "r+b") as f:              # break the first entry's data: its CRC no longer matches
            raw = f.read()
            i = raw.index(b"A" * 4000)
            f.seek(i)
            f.write(b"B")
        cap = D._Capture()
        D.use_server(SRC)
        D.Handler._import_zip(cap, zp, {})
        self.assertEqual(cap.result[0], 200, cap.result)
        rep = cap.result[1]["report"]
        self.assertIn("games/laptimes.tsv", rep["skipped"])
        self.assertEqual(rep["games"], ["records.tsv"])
        self.assertEqual(sorted(n for n in os.listdir(self.sd) if n.endswith(".tmp")), [])
        with open(os.path.join(self.sd, "laptimes.tsv")) as f:
            self.assertEqual(f.read(), GAMES["laptimes.tsv"])          # the one there stays
        many = {"games/f%03d.tsv" % i: "x" * 100 for i in range(30)}
        with mock.patch.object(D, "GAMES_IMPORT_TOTAL", 1000):
            D.Handler._import_zip(cap, self.zip_of(many, "many.zip"), {})
        rep = cap.result[1]["report"]
        self.assertEqual(len(rep["games"]), 10)
        self.assertEqual(len([s for s in rep["skipped"] if s.endswith("(too large)")]), 20)

    def test_two_imports_dont_run_the_game_data_at_once(self):
        zp = self.export()
        D._IMPORT_GAMES_LOCK.acquire()
        done = []

        def run():
            D.use_server(SRC)
            cap = D._Capture()
            D.Handler._import_zip(cap, zp, {})
            done.append(cap.result[0])
        th = threading.Thread(target=run)
        th.start()
        time.sleep(0.5)
        self.assertEqual(done, [])               # waits for the other one
        D._IMPORT_GAMES_LOCK.release()
        th.join(30)
        self.assertEqual(done, [200])


def _git_121():
    try:
        r = subprocess.run(["git", "-C", ROOT, "show", "fa39d3f:dashboard/dashboard.py"], capture_output=True, timeout=60)
        return r.stdout if r.returncode == 0 and len(r.stdout) > 100000 else None
    except (OSError, subprocess.SubprocessError):
        return None


OLD_CHILD = r'''
import json, os, sys, tempfile, shutil
dash, zpath = sys.argv[1], sys.argv[2]
tmp = tempfile.mkdtemp(prefix="es-121-")
srv = os.path.join(tmp, "srv")
for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
    os.makedirs(os.path.join(srv, sub))
with open(os.path.join(srv, "ServerConfig.toml"), "w") as f:
    f.write('[General]\nName = "Old"\nPort = 30814\nAuthKey = ""\nMap = "/levels/gridmap_v2/info.json"\n')
os.environ["BEAMMP_DIR"] = srv
sys.path.insert(0, dash)
import dashboard as D
D.control = lambda action, timeout=240, **kw: {"ok": True, "msg": "fake"}
D.ServerManager.status = lambda self: {"state": "stopped", "pid": 0, "uptime": 0, "restarts": 0}
D.ServerManager.action = lambda self, a: {"ok": True, "msg": "fake"}
D.load_servers()
D.APP = D.App()
D.use_server("main")
out = []
for q in ({}, {"settings": "1", "mods": "0"}, {"settings": "1", "mods": "1", "games": "1"}):
    cap = D._Capture()
    D.Handler._import_zip(cap, zpath, q)
    out.append([cap.result[0], (cap.result[1].get("report") or {}).get("skipped"), sorted((cap.result[1].get("report") or {}).get("games") or [])])
sys.stdout.write("\n@@RESULT@@" + json.dumps({"version": D.EASY_VERSION, "runs": out}))
'''


@unittest.skipUnless(_git_121(), "needs the 1.21.1 commit in git history")
class ImportedBy121(unittest.TestCase):
    """A 1.22 export imported by 1.21.1 (its dashboard.py from git, run on a copy of today's dashboard folder)."""

    def test_121_imports_a_122_export(self):
        tmp = tempfile.mkdtemp(prefix="es-bk121-")
        self.addCleanup(shutil.rmtree, tmp, True)
        gone = make_server(SRC)
        self.addCleanup(gone)
        D.use_server(SRC)
        for n, body in GAMES.items():
            with open(os.path.join(D.I().STATS_DIR, n), "w", encoding="utf-8", newline="") as f:
                f.write(body)
        D.set_server_meta(SRC, **source_meta())
        zp = os.path.join(tmp, "e.zip")
        D.build_export(zp, False)
        dash = os.path.join(tmp, "dashboard")
        shutil.copytree(os.path.join(ROOT, "dashboard"), dash, ignore=shutil.ignore_patterns("__pycache__", "ui"))
        with open(os.path.join(dash, "dashboard.py"), "wb") as f:
            f.write(_git_121())
        script = os.path.join(tmp, "old.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(OLD_CHILD)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        env.pop("BEAMMP_DIR", None)
        r = subprocess.run([sys.executable, script, dash, zp], capture_output=True, text=True, encoding="utf-8",
                           env=env, timeout=180, cwd=tmp)
        self.assertIn("@@RESULT@@", r.stdout, r.stderr[-3000:])
        res = json.loads(r.stdout.split("@@RESULT@@", 1)[1])
        self.assertEqual(res["version"], "1.21.1")
        (c1, sk1, g1), (c2, sk2, g2), (c3, sk3, g3) = res["runs"]
        self.assertEqual((c1, c2, c3), (200, 200, 200))
        # Settings -> Import: the new parts are listed as skipped and left alone
        self.assertIn(D.EXPORT_DATA, sk1)
        self.assertIn("games/wallet.tsv", sk1)
        self.assertEqual(g1, [])
        # Backups -> Restore: not even looked at
        self.assertEqual((sk2, g2), ([], []))
        # a Google Drive restore or a move (games=1): the game files go in, as 1.21 always did with moves
        self.assertEqual(g3, sorted(GAMES))
        self.assertIn(D.EXPORT_DATA, sk3)


if __name__ == "__main__":
    unittest.main()
