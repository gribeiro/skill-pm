#!/usr/bin/env python3
"""Run tests/qa/test_security_s12.py with QA_S12_STRICT=1: the tests of
filed bugs run as plain tests, so their failures show why (or, once a bug
is fixed, that they pass).

Since mask-gaps-s12 (a699f72) fixed all 7 bugs, QA of Sprint 13 removed
every expectedFailure from the module: a strict run is now the same as a
plain run (kept so older reports' commands still work).

    python3 scripts/qa/s12_security_strict.py OUTFILE [-k PATTERN]
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))


def main(argv):
    out = os.path.abspath(argv[0])
    env = dict(os.environ, QA_S12_STRICT="1")
    cmd = [sys.executable, "-m", "unittest", "discover", "-s",
           os.path.join(ROOT, "tests", "qa"), "-t", ROOT, "-p",
           "test_security_s12.py", "-v"] + argv[1:]
    with open(out, "w") as f:
        p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=f,
                           stderr=subprocess.STDOUT)
    print("rc=%d log=%s" % (p.returncode, out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
