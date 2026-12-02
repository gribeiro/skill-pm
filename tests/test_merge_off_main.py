"""Merges are tested away from the main checkout: ``pm merge SLUG``,
``pm merge SLUG --into squad/NAME`` and ``pm squad integrate NAME`` build
the merge in a temporary worktree and only fast-forward the real branch
once ``test_cmd`` passes, so the branch never points at an untested or
rejected merge (pmtool/gitops.py ``merge_branch``)."""

import os
import subprocess
import sys

from tests.test_cli import git
from tests.test_squad_merge import SquadMergeTestCase

# Polls `git rev-parse REF` in REPO, appending each new value to OUT,
# until STOP exists. Once START exists it counts the polls and creates
# POLLED after a few, so the test command knows the poller saw its window.
POLLER = r"""
import os, subprocess, sys, time
repo, ref, out, start, polled, stop = sys.argv[1:7]
last, seen_after_start, deadline = None, 0, time.monotonic() + 60
while not os.path.exists(stop) and time.monotonic() < deadline:
    v = subprocess.run(["git", "-C", repo, "rev-parse", ref],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       text=True).stdout.strip()
    if v and v != last:
        with open(out, "a") as f:
            f.write(v + "\n")
        last = v
    if os.path.exists(start):
        seen_after_start += 1
        if seen_after_start >= 5 and not os.path.exists(polled):
            open(polled, "w").close()
    time.sleep(0.01)
"""


class OffMainTestCase(SquadMergeTestCase):
    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.tmp, "poll-%s.txt")
        self.n = 0

    def gated_cmd(self, rc):
        """A test_cmd that records its cwd and what the main repo's refs
        were, waits until the poller has polled while it runs, then exits
        ``rc``."""
        start = os.path.join(self.tmp, "started")
        polled = os.path.join(self.tmp, "polled")
        self.cwd_file = os.path.join(self.tmp, "test-cwd")
        cmd = ("pwd -P > '%s'; touch '%s'; i=0; while [ ! -f '%s' ] && "
               "[ $i -lt 600 ]; do sleep 0.02; i=$((i+1)); done; exit %d"
               % (self.cwd_file, start, polled, rc))
        self.ok(*self.G, "project", "set", "--test-cmd", cmd)
        return start, polled

    def poll(self, ref, fn):
        """Run ``fn()`` while a second process polls ``git rev-parse
        ref`` in the main repo; returns (fn's result, values seen)."""
        self.n += 1
        out = self.out % self.n
        stop = os.path.join(self.tmp, "stop-%d" % self.n)
        start, polled = (os.path.join(self.tmp, "started"),
                         os.path.join(self.tmp, "polled"))
        for p in (start, polled):
            if os.path.exists(p):
                os.remove(p)
        proc = subprocess.Popen([sys.executable, "-c", POLLER, self.repo,
                                 ref, out, start, polled, stop])
        try:
            # Let the poller record the starting value first.
            for _ in range(500):
                if os.path.exists(out):
                    break
                subprocess.run(["sleep", "0.01"])
            res = fn()
        finally:
            open(stop, "w").close()
            proc.wait(timeout=30)
        self.assertTrue(os.path.exists(polled),
                        "the poller never ran while the tests ran")
        with open(out) as f:
            return res, f.read().split()

    def cwd_of_tests(self):
        with open(self.cwd_file) as f:
            return os.path.realpath(f.read().strip())

    def assert_aside(self):
        here = self.cwd_of_tests()
        self.assertNotEqual(here, os.path.realpath(self.repo))
        self.assertNotEqual(here, os.path.realpath(self.integration_wt()))
        self.assertFalse(os.path.exists(here), "temporary worktree left")


class SingleMergeOffMainTest(OffMainTestCase):
    def test_failing_merge_never_moves_base(self):
        self.task("a", ["a.py"], squad=None)
        before = git(self.repo, "rev-parse", "main")
        self.gated_cmd(1)
        (_, err), seen = self.poll(
            "main", lambda: self.pm_fail(*self.G, "merge", "a"))
        self.assertIn("tests failed", err)
        self.assertIn("main not moved", err)
        self.assertEqual(seen, [before])
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertIn("pm/a", self.branches())
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "in_progress")
        self.assertNotIn("merge", self.kinds())
        self.assert_aside()
        self.assertEqual(git(self.repo, "worktree", "list").count("\n"), 1)

    def test_passing_merge_moves_base_once(self):
        self.task("a", ["a.py"], squad=None)
        before = git(self.repo, "rev-parse", "main")
        self.gated_cmd(0)
        d, seen = self.poll("main", lambda: self.j(*self.G, "merge", "a"))
        self.assertEqual(seen, [before, d["merge_sha"]])
        self.assertEqual(git(self.repo, "rev-parse", "main^1"), before)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s", "main"),
                         "Merge pm/a: Task a")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "a.py")))
        self.assertEqual(d["tests"]["returncode"], 0)
        self.assertTrue(d["branch_deleted"])
        self.assertIn("Merged into main (%s)" % d["merge_sha"][:7],
                      self.j(*self.G, "task", "show", "a")["notes"])
        self.assert_aside()

    def test_base_moved_during_tests_refuses(self):
        self.task("a", ["a.py"], squad=None)
        self.ok(*self.G, "project", "set", "--test-cmd",
                "git -C '%s' commit -q --allow-empty -m moved" % self.repo)
        _, err = self.pm_fail(*self.G, "merge", "a")
        self.assertIn("moved from", err)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s", "main"),
                         "moved")
        self.assertIn("pm/a", self.branches())
        self.assertNotIn("merge", self.kinds())

    def test_pref_tests_in_checkout(self):
        self.task("a", ["a.py"], squad=None)
        self.ok(*self.G, "prefs", "set", "merge.test_in_checkout", "true")
        self.ok(*self.G, "project", "set", "--test-cmd",
                "pwd -P > '%s'" % os.path.join(self.tmp, "test-cwd"))
        self.cwd_file = os.path.join(self.tmp, "test-cwd")
        self.j(*self.G, "merge", "a")
        self.assertEqual(self.cwd_of_tests(), os.path.realpath(self.repo))


class SquadOffMainTest(OffMainTestCase):
    def test_failing_merge_into_squad_never_moves_squad_branch(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.task("b", ["src/api/b.py"])
        before = git(self.repo, "rev-parse", "squad/api")
        self.gated_cmd(1)
        (_, err), seen = self.poll("squad/api", lambda: self.pm_fail(
            *self.G, "merge", "b", "--into", "squad/api"))
        self.assertIn("squad/api not moved", err)
        self.assertEqual(seen, [before])
        self.assertEqual(git(self.integration_wt(), "status", "--porcelain"),
                         "")
        self.assert_aside()

    def test_passing_merge_into_squad_moves_once(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.task("b", ["src/api/b.py"])
        before = git(self.repo, "rev-parse", "squad/api")
        self.gated_cmd(0)
        d, seen = self.poll("squad/api", lambda: self.j(
            *self.G, "merge", "b", "--into", "squad/api"))
        self.assertEqual(seen, [before, d["merge_sha"]])
        self.assertTrue(os.path.exists(
            os.path.join(self.integration_wt(), "src/api/b.py")))
        self.assert_aside()

    def test_failing_integrate_never_moves_base(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        before = git(self.repo, "rev-parse", "main")
        self.gated_cmd(1)
        (_, err), seen = self.poll("main", lambda: self.pm_fail(
            *self.G, "squad", "integrate", "api"))
        self.assertIn("tests failed", err)
        self.assertEqual(seen, [before])
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        self.assertFalse(os.path.exists(
            os.path.join(self.repo, "src/api/a.py")))
        self.assertNotIn("squad_integrate", self.kinds())
        self.assert_aside()

    def test_passing_integrate_moves_base_once(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        before = git(self.repo, "rev-parse", "main")
        self.gated_cmd(0)
        d, seen = self.poll("main", lambda: self.j(
            *self.G, "squad", "integrate", "api"))
        self.assertEqual(seen, [before, d["merge_sha"]])
        self.assertEqual(d["head_before"], before)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s", "main"),
                         "Merge squad/api into main")
        self.assertTrue(os.path.exists(
            os.path.join(self.repo, "src/api/a.py")))
        self.assert_aside()


if __name__ == "__main__":
    import unittest
    unittest.main()
