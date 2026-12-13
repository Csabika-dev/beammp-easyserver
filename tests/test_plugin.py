"""Runs tests/plugin_test.lua against the game plugin with whichever Lua 5.3+ is installed."""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MAIN = os.path.join(HERE, "..", "dashboard", "EasyServerStats", "main.lua")
LUA = next((shutil.which(x) for x in ("lua5.3", "lua5.4", "lua", "texlua") if shutil.which(x)), None)
LUAC = next((shutil.which(x) for x in ("luac5.3", "luac5.4", "luac") if shutil.which(x)), None)


@unittest.skipUnless(LUA, "no Lua interpreter installed (sudo apt install lua5.3)")
class Plugin(unittest.TestCase):
    def test_plugin(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([LUA, os.path.join(HERE, "plugin_test.lua"), MAIN, d],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)



@unittest.skipUnless(LUAC, "no luac installed (sudo apt install lua5.3)")
class Locals(unittest.TestCase):
    def test_main_chunk_stays_under_luas_limit(self):
        # Lua allows 200 local variables in one function, and the plugin's main part is close to that:
        # one more top-level "local" and the whole plugin stops loading. New code hangs on G instead.
        r = subprocess.run([LUAC, "-l", "-p", MAIN], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        m = re.search(r"(\d+) locals?\b", r.stdout)
        self.assertIsNotNone(m, r.stdout[:500])
        self.assertLessEqual(int(m.group(1)), 196, "main.lua's main chunk has too many top-level locals")


if __name__ == "__main__":
    unittest.main()
