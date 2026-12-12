"""Phone app: a tapped easyserver://connect link may not swap the server the app trusts by itself.

The app can't be built or run here (no Android tools), so these tests read MainActivity.java:
  - readLink() only reads and checks the link; it never writes the saved settings,
  - a link without a full 64-hex certificate fingerprint is refused,
  - the settings are written only in the "Connect" button of a dialog that names the host,
  - the manual setup screen still saves straight away (the user typed the address).
"""
import testguard  # noqa: F401  (first: see tests/testguard.py)
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA = os.path.join(ROOT, "android", "app", "src", "main", "java", "com", "beammp", "easyserver", "MainActivity.java")
MANIFEST = os.path.join(ROOT, "android", "app", "src", "main", "AndroidManifest.xml")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def method(src, signature):
    """The body of one Java method, found by its signature, up to its matching closing brace."""
    start = src.index(signature)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError("no end for " + signature)


class LinkNeedsConfirmation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read(JAVA)

    def test_the_link_is_still_browsable(self):
        # the dashboard's QR code keeps working: the fix is in the app, not by hiding the link
        self.assertIn('android:scheme="easyserver"', read(MANIFEST))

    def test_readlink_saves_nothing(self):
        body = method(self.src, "private Link readLink(Intent intent)")
        self.assertNotIn("save(", body)
        self.assertNotIn("prefs.edit()", body)
        self.assertNotIn(".putString(", body)

    def test_readlink_needs_a_full_fingerprint(self):
        body = method(self.src, "private Link readLink(Intent intent)")
        self.assertRegex(body, r"\.length\(\)\s*!=\s*64\)")
        # the refusal comes before the link object is made
        self.assertLess(body.index("!= 64"), body.index("new Link()"))

    def test_link_callers_ask_first(self):
        for sig in ("protected void onCreate(Bundle state)", "protected void onNewIntent(Intent intent)"):
            body = method(self.src, sig)
            self.assertIn("askLink(", body, sig)
            self.assertNotIn("save(", body, sig)
            self.assertNotIn("prefs.edit()", body, sig)

    def test_saving_happens_only_in_the_dialog_button(self):
        body = method(self.src, "private void askLink(Link l)")
        dialog = body.index("new AlertDialog.Builder(this)")
        positive = body.index(".setPositiveButton(")
        negative = body.index(".setNegativeButton(")
        self.assertLess(dialog, positive)
        for write in ("save(l.url, l.fp)", 'putString("wt", l.wt)', 'putString("ns", l.ns)',
                      'putString("mac", l.mac)', 'putString("bc", l.bc)'):
            at = body.index(write)
            self.assertTrue(positive < at < negative, write + " must be inside the Connect button")
        # nothing is written before the dialog
        self.assertNotIn("prefs.edit()", body[:dialog])
        self.assertNotIn("save(", body[:dialog])
        # Cancel changes nothing
        self.assertIn('.setNegativeButton("Cancel", null)', body)

    def test_dialog_names_the_host_and_the_old_server(self):
        body = method(self.src, "private void askLink(Link l)")
        self.assertIn('"Connect this app to " + shownHost(l.url)', body)
        self.assertIn('"\\n\\nThis replaces "', body)
        host = method(self.src, "private static String shownHost(String url)")
        self.assertIn("IDN.toASCII", host)       # look-alike letters are shown as xn--

    def test_save_is_called_only_from_the_dialog_and_the_setup_screen(self):
        calls = [m.start() for m in re.finditer(r"(?<![\w.])save\(", self.src)]
        definition = self.src.index("private void save(String url, String fp)")
        ask = self.src.index("private void askLink(Link l)")
        setup = self.src.index("private void showSetup(String problem)")
        allowed = []
        for start, end in ((ask, ask + len(method(self.src, "private void askLink(Link l)"))),
                           (setup, setup + len(method(self.src, "private void showSetup(String problem)")))):
            allowed.append((start, end))
        for c in calls:
            if definition <= c < definition + 40:
                continue
            self.assertTrue(any(s <= c < e for s, e in allowed), "save() called outside the dialog/setup at %d" % c)

    def test_manual_setup_still_saves_directly(self):
        body = method(self.src, "private void showSetup(String problem)")
        self.assertIn("save(u, fp.getText().toString());", body)


if __name__ == "__main__":
    unittest.main()
