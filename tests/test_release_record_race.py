"""scripts/release.py records a passing check in ``release-checks.json``
beside the database (qa-bug-release-check-record-shared-tmp). Two release
checks recording at once (two dry runs, or a dry run and the real run)
used to write the same ``release-checks.json.tmp`` and rename it: the
first rename moved the other's file away and the other crashed with
FileNotFoundError, and the read-modify-write could drop another project's
pass. Here several processes, each with a few threads, record at once
many times: none may fail and every project's pass must be kept.

Only a temp folder is used: the record's database path is a temp file
(no pm home, no database is opened)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WRITER = r"""
import os, sys, threading, time
sys.path.insert(0, os.path.join(sys.argv[1], "scripts"))
import release

class D:
    @staticmethod
    def db_path():
        return sys.argv[2]

errors = []

def go(name):
    for n in range(int(sys.argv[4])):
        try:
            release.record_pass(D, name, "tree-%d" % n, "true")
        except Exception as e:
            errors.append(type(e).__name__)

ts = [threading.Thread(target=go, args=("%s-%d" % (sys.argv[3], i),))
      for i in range(3)]
open(sys.argv[2] + "." + sys.argv[3] + ".ready", "w").close()
while not os.path.exists(sys.argv[2] + ".go"):
    time.sleep(0.001)
[t.start() for t in ts]
[t.join() for t in ts]
print(len(errors), sorted(set(errors)))
"""


class RecordPassRace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-release-race-")
        self.addCleanup(self.cleanup)
        self.db = os.path.join(self.tmp, "pm.db")

    def cleanup(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def race(self, procs=3, iterations=60):
        env = dict(os.environ, PM_DB=self.db,
                   PM_HOME=self.tmp, HOME=self.tmp)
        names = ["w%d" % i for i in range(procs)]
        ps = [subprocess.Popen(
            [sys.executable, "-c", WRITER, ROOT, self.db, name,
             str(iterations)], env=env, cwd=self.tmp,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for name in names]
        # Start every writer at the same moment, so they really overlap.
        import time
        deadline = time.monotonic() + 60
        while not all(os.path.exists("%s.%s.ready" % (self.db, n))
                      for n in names):
            if time.monotonic() > deadline:
                [p.kill() for p in ps]
                self.fail("the writers did not start")
            time.sleep(0.01)
        open(self.db + ".go", "w").close()
        outs = [p.communicate(timeout=120) for p in ps]
        return names, ps, outs

    def test_concurrent_writers_never_fail_or_drop_a_pass(self):
        names, ps, outs = self.race()
        for p, (out, err) in zip(ps, outs):
            self.assertEqual(p.returncode, 0, err)
            self.assertTrue(out.startswith("0 "), out)
        with open(os.path.join(self.tmp, "release-checks.json")) as f:
            data = json.load(f)
        want = {"%s-%d" % (n, i) for n in names for i in range(3)}
        self.assertEqual(set(data), want)
        for rec in data.values():
            self.assertEqual(rec["tree"], "tree-59")
        left = [f for f in os.listdir(self.tmp) if f.endswith(".tmp")]
        self.assertEqual(left, [], "temp files left behind")


if __name__ == "__main__":
    unittest.main()
