"""A probe run as a work item by tests/test_check_faster.py (not a test
module of its own: the name doesn't start with ``test``). It records what
the child process looks like, so a child forked by run_tests.py's fork
server can be compared with one started from scratch."""

import atexit
import json
import os
import sys
import tempfile
import unittest


class Probe(unittest.TestCase):
    def test_record(self):
        out = os.environ["FORK_PROBE_OUT"]
        mine = os.path.join(tempfile.gettempdir(), "written-by-me")
        others = [os.path.exists(p) for p in
                  json.loads(os.environ.get("FORK_PROBE_OTHERS", "[]"))]
        with open(mine, "w") as f:
            f.write("x")
        data = {
            "cwd": os.path.realpath(os.getcwd()),
            "tmpdir_env": os.environ.get("TMPDIR"),
            "gettempdir": os.path.realpath(tempfile.gettempdir()),
            "pm_db": os.environ.get("PM_DB"),
            "pm_home": os.environ.get("PM_HOME"),
            "argv1": sys.argv[1:2],
            "stdin_empty": sys.stdin.read() == "",
            "mine": os.path.realpath(mine),
            "sees_others": any(others),
        }
        with open(out, "w") as f:
            json.dump(data, f)
        print("probe says hello")
        atexit.register(lambda: open(out + ".atexit", "w").close())
