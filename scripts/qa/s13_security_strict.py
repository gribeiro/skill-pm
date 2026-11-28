#!/usr/bin/env python3
"""Run tests/qa/test_security_s13.py with QA_S13_STRICT=1: the tests of
filed bugs run as plain tests, so their failures show why (or, once a bug
is fixed, that they pass).

Since qa-s14-tidy (Sprint 14) the module has no expected failure left (all 7
bugs fixed in mask-gaps-s13), so a strict run is the same as a plain one;
kept for a future marker.

    python3 scripts/qa/s13_security_strict.py OUTFILE [-k PATTERN]
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))


def main(argv):
    out = os.path.abspath(argv[0])
    env = dict(os.environ, QA_S13_STRICT="1")
    cmd = [sys.executable, "-m", "unittest", "discover", "-s",
           os.path.join(ROOT, "tests", "qa"), "-t", ROOT, "-p",
           "test_security_s13.py", "-v"] + argv[1:]
    with open(out, "w") as f:
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=f,
                           stderr=subprocess.STDOUT)
    print("rc=%d log=%s" % (p.returncode, out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
