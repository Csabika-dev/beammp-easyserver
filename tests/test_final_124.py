"""1.24.0 final pass: the seams between the 1.24 items, found by the last review.

- the Windows key store: a rewrite that can't read secrets.dat stops instead of writing a store with only the one
  new line, and the new file is on disk (fsync) before it replaces the old one (DPAPI is replaced by a made-up
  stand-in, so this runs on Linux too; the values are made up)
- a restore whose wallets come from before the first bounty sets this server's open bounties aside
- an import never lowers the server rules' version
Nothing here talks to the internet."""
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import harness  # noqa: F401  (sets up the throw-away server folder first)
from harness import D

SRV = "fp124"


def make_server(iid):
    d = os.path.join(D.SERVERS_DIR, iid)
    for sub in ("Resources/Client", "Resources/Client-disabled", "Resources/Quarantine", "Resources/Server/EasyServerStats"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "ServerConfig.toml"), "w") as fh:
        fh.write('[General]\nName = "Final pass"\nPort = 30817\nAuthKey = ""\nMap = "/levels/gridmap_v2/info.json"\n'
                 'MaxPlayers = 8\nPrivate = true\n')
    with D.LOCK:
        D.INSTANCES[iid] = D.Instance(iid, {"name": "Final pass"})

    def gone():
        with D.LOCK:
            D.INSTANCES.pop(iid, None)
        shutil.rmtree(d, ignore_errors=True)
        D.use_server("main")
    return gone


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(D.IS_WIN, "Windows: the encrypted secrets file (other systems keep secrets elsewhere)")
class WinStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="es-fp124-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.s = object.__new__(D.Secrets)
        self.s.cache = {}
        self.s.file = os.path.join(self.dir, "secrets.dat")
        p = mock.patch.object(D, "_dpapi", lambda data, protect: data)      # made-up values only
        p.start()
        self.addCleanup(p.stop)
        for k, v in (("MODS_PASSWORD", "made-up-pw"), ("TOTP_SECRET", "MADEUPTOTP"), ("USERS_KEY", "made-up-key")):
            self.s._win_write(k, v)

    def keys(self):
        return sorted(self.s._win_lines())

    def test_a_store_that_cant_be_read_is_never_emptied(self):
        real = open

        def busy(path, *a, **kw):
            if path == self.s.file and (not a or a[0] == "r"):
                raise PermissionError(13, "in use by another program")
            return real(path, *a, **kw)
        with mock.patch("builtins.open", busy):
            with self.assertRaises(PermissionError):
                self.s._win_write("MODS_PASSWORD", "made-up-hash")
            self.assertEqual(self.s._win_lines(), {}, "a plain read still answers empty")
        self.assertEqual(self.keys(), ["MODS_PASSWORD", "TOTP_SECRET", "USERS_KEY"])
        self.assertEqual(self.s._win_read("MODS_PASSWORD"), "made-up-pw")

    def test_a_missing_store_is_an_empty_one(self):
        os.remove(self.s.file)
        self.s._win_write("USERS_KEY", "made-up-key")
        self.assertEqual(self.keys(), ["USERS_KEY"])

    def test_the_new_file_is_on_disk_before_the_rename(self):
        order = []
        real_fsync, real_replace = os.fsync, os.replace
        with mock.patch.object(D.os, "fsync", lambda fd: (order.append("fsync"), real_fsync(fd))[1]), \
                mock.patch.object(D.os, "replace", lambda a, b: (order.append("replace"), real_replace(a, b))[1]):
            self.s._win_write("MODS_PASSWORD", "made-up-hash")
        self.assertEqual(order, ["fsync", "replace"])
        self.assertEqual(self.s._win_read("MODS_PASSWORD"), "made-up-hash")
        self.assertEqual(self.keys(), ["MODS_PASSWORD", "TOTP_SECRET", "USERS_KEY"])


class ImportSeams(unittest.TestCase):
    def setUp(self):
        harness.start()
        self.dir = tempfile.mkdtemp(prefix="es-fp124i-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(make_server(SRV))
        for p in (mock.patch.object(D, "USERS_FILE", os.path.join(self.dir, "users.json")),
                  mock.patch.object(D, "ROLES_FILE", os.path.join(self.dir, "roles.json"))):
            p.start()
            self.addCleanup(p.stop)
        D.use_server(SRV)
        self.inst = D.INSTANCES[SRV]

    def zipfile(self, games=None, meta=None):
        zp = os.path.join(self.dir, "in-%d.zip" % len(os.listdir(self.dir)))
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_STORED) as z:
            z.writestr("ServerConfig.toml", '[General]\nName = "Final pass"\nPort = 30817\nMap = "/levels/italy/info.json"\n')
            for k, v in (games or {}).items():
                z.writestr("games/" + k, v)
            z.writestr(D.EXPORT_DATA, json.dumps({"server_meta": meta or {}}))
        return zp

    def run_import(self, zp, q):
        cap = D._Capture()
        D.use_server(SRV)
        D.Handler._import_zip(cap, zp, q)
        self.assertEqual(cap.result[0], 200, cap.result)
        return cap.result[1]["report"]

    def stats(self, name):
        return os.path.join(self.inst.STATS_DIR, name)

    def test_wallets_from_before_the_first_bounty_set_the_bounties_aside(self):
        held = "o\tb1\talice\tbob\t300\t1700000000\n"
        with open(self.stats("bounties.tsv"), "w", encoding="utf-8") as f:
            f.write(held)
        with open(self.stats("wallet.tsv"), "w", encoding="utf-8") as f:
            f.write("alice\t200\n")
        rep = self.run_import(self.zipfile(games={"wallet.tsv": "alice\t500\n"}), {})
        self.assertIn("wallet.tsv", rep.get("games", []))
        self.assertFalse(os.path.exists(self.stats("bounties.tsv")), "the held credits are back in the wallets")
        self.assertEqual(read(self.stats("bounties.replaced.tsv")), held)

    def test_a_file_with_its_own_bounties_replaces_them_as_before(self):
        with open(self.stats("bounties.tsv"), "w", encoding="utf-8") as f:
            f.write("o\tb1\talice\tbob\t300\t1700000000\n")
        self.run_import(self.zipfile(games={"wallet.tsv": "alice\t200\n", "bounties.tsv": "o\tb2\tcarol\tbob\t50\t1700000000\n"}), {})
        self.assertEqual(read(self.stats("bounties.tsv")), "o\tb2\tcarol\tbob\t50\t1700000000\n")
        self.assertFalse(os.path.exists(self.stats("bounties.replaced.tsv")))

    def test_without_game_data_the_bounties_stay(self):
        with open(self.stats("bounties.tsv"), "w", encoding="utf-8") as f:
            f.write("o\tb1\talice\tbob\t300\t1700000000\n")
        self.run_import(self.zipfile(games={"wallet.tsv": "alice\t500\n"}), {"games": "0"})
        self.assertTrue(os.path.exists(self.stats("bounties.tsv")))

    def test_an_import_never_lowers_the_rules_version(self):
        D.set_server_meta(SRV, rules={"on": True, "strict": True, "lines": ["Be nice"], "v": 3})
        self.run_import(self.zipfile(meta={"rules": {"on": True, "strict": False, "lines": ["Be kind"], "v": 2}}),
                        {"games": "0"})
        cfg = D.rules_cfg(self.inst)
        self.assertEqual((cfg["v"], cfg["lines"], cfg["strict"]), (3, ["Be kind"], False))
        self.run_import(self.zipfile(meta={"rules": {"on": True, "strict": False, "lines": ["Be kind"], "v": 7}}),
                        {"games": "0"})
        self.assertEqual(D.rules_cfg(self.inst)["v"], 7, "a higher version from the file is kept")


if __name__ == "__main__":
    unittest.main()
