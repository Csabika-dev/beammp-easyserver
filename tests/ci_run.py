"""GitHub's test run (.github/workflows/tests.yml): the whole suite, and what failed again as notes on the run's page, so
nobody has to sign in and search the log for it. Same result code as unittest. Not a test file itself."""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_NOTES, MAX_CHARS = 9, 6000       # GitHub shows ten notes for a step


def notes(text):
    """The failures of a unittest log, cut into at most MAX_NOTES texts."""
    parts = []
    for block in re.split(r"\n={60,}\n", text.replace("\r\n", "\n"))[1:]:
        block = block.split("\n" + "-" * 70 + "\nRan ")[0]
        lines = [x for x in block.split("\n") if x.strip() and not re.match(r"^\s*[\^~]+\s*$|^-{60,}$", x)]
        parts.append("\n".join(x[:300] for x in (lines if len(lines) <= 26 else lines[:8] + ["..."] + lines[-17:])))
    out = []
    for p in parts:
        if out and len(out[-1]) + len(p) < MAX_CHARS:
            out[-1] += "\n\n" + p
        else:
            out.append(p[:MAX_CHARS])
    if len(out) > MAX_NOTES:
        names = [p.split("\n", 1)[0] for p in parts]
        out = ["All that failed:\n" + "\n".join(names)[:MAX_CHARS]] + out[:MAX_NOTES - 1]
    return out


def main():
    p = subprocess.Popen([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    got = []
    for line in p.stdout:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()
        got.append(line)
    code = p.wait()
    if code:
        for n in notes(b"".join(got).decode("utf-8", "replace")) or ["The run ended with code %d" % code]:
            n = n.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            sys.stdout.buffer.write(("::error title=Tests that failed::%s\n" % n).encode("utf-8"))
        sys.stdout.buffer.flush()
    return code if code in (0, 1) else 1


if __name__ == "__main__":
    sys.exit(main())
