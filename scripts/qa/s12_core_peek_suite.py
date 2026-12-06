#!/usr/bin/env python3
"""Run the product's peek tests with their Chrome checks on (qa-s12-board-core,
peek-follow-ups: "the peek's Chrome checks run in the PM_BROWSER_TESTS
suite").

    python3 scripts/qa/s12_core_peek_suite.py [--keep-home] [LOGFILE [MODULE]]

Runs ``python3 -m unittest -v tests.test_board_peek`` from this checkout's
root with ``PM_BROWSER_TESTS=1`` and a temp ``HOME`` / ``PM_HOME`` /
``PM_DB`` (the tests make their own temp DBs and servers too). Prints the
unittest summary and returns its exit code; the whole output goes to
LOGFILE when given.
"""

import os
import subprocess
import sys
import tempfile

import proc_guard

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(log=None, module="tests.test_board_peek", timeout=1200, temp_home=True):
    with tempfile.TemporaryDirectory(prefix="pm-qa-s12-peek-") as tmp:
        env = dict(os.environ, PM_BROWSER_TESTS="1",
                   PM_HOME=os.path.join(tmp, "pmhome"), PM_DB=os.path.join(tmp, "pm.db"))
        if temp_home:
            env["HOME"] = tmp
        p = proc_guard.run(
            [sys.executable, "-m", "unittest", "-v", module], cwd=ROOT,
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout)
    out = p.stdout.decode("utf-8", "replace")
    if log:
        with open(log, "w") as f:
            f.write(out)
    return p.returncode, out


def main(argv):
    keep = "--keep-home" in argv
    argv = [a for a in argv if a != "--keep-home"]
    rc, out = run(argv[0] if argv else None, module=argv[1] if len(argv) > 1 else "tests.test_board_peek",
                  temp_home=not keep)
    tail = [line for line in out.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
    print("\n".join(tail))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
