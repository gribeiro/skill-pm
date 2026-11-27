"""Merge locks per target branch (``pmtool/merge_train.py``,
``merge_lock``): merges into different branches run at the same time,
merges into the same branch exclude each other, ``pm squad integrate``
holds both the squad's and the base's locks, ``--wait [SECONDS]``, and
git's own lock files retried (``gitops.transient_lock_error``)."""

import json
import os
import subprocess
import sys
import threading
import time
from unittest import mock

from pmtool import gitops, merge_train
from tests.test_cli import CLITestCase, commit, git, init_repo
from tests.test_squad_merge import SquadMergeTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LockPathTest(CLITestCase):
    def test_names_and_lookup(self):
        main = merge_train.lock_path("proj", "main")
        self.assertEqual(os.path.dirname(main), self.tmp)
        self.assertEqual(os.path.basename(main), "merge-proj-main.lock")
        self.assertEqual(
            os.path.basename(merge_train.lock_path("proj", "squad/qa")),
            "merge-proj-squad%2Fqa.lock")
        # The ref part never has a "-", so it can't be confused with a
        # project name that has one.
        self.assertEqual(
            os.path.basename(merge_train.lock_path("a", "b-c")),
            "merge-a-b%2Dc.lock")
        names = ["merge-proj.lock", "merge-proj-main.lock",
                 "merge-proj-squad%2Fqa.lock", "merge-proj-x-main.lock",
                 "merge-projx-main.lock", "other.lock"]
        for n in names:
            open(os.path.join(self.tmp, n), "w").close()
        self.assertEqual(
            [os.path.basename(p) for p in merge_train.lock_files("proj")],
            ["merge-proj-main.lock", "merge-proj-squad%2Fqa.lock",
             "merge-proj.lock"])
        # merge-proj-x.lock is project proj-x's old lock, not proj's on x.
        open(os.path.join(self.tmp, "merge-proj-x.lock"), "w").close()
        self.assertNotIn(
            os.path.join(self.tmp, "merge-proj-x.lock"),
            merge_train.lock_files("proj", others=["proj", "proj-x"]))
        self.assertEqual(
            merge_train.renamed_lock_path(main, "proj", "svc"),
            os.path.join(self.tmp, "merge-svc-main.lock"))

    def test_parse_wait(self):
        self.assertEqual(merge_train.parse_wait(None), (0.0, None))
        self.assertEqual(merge_train.parse_wait(""), (600.0, None))
        self.assertEqual(merge_train.parse_wait("2.5"), (2.5, None))
        self.assertEqual(merge_train.parse_wait("my-task"),
                         (600.0, "my-task"))
        with self.assertRaises(ValueError):
            merge_train.parse_wait("-1")

    def test_fixed_order_never_deadlocks(self):
        """Two holders asking for the same refs in opposite orders both
        get them (the locks are taken sorted)."""
        done, errors = [], []

        def take(refs):
            try:
                for _ in range(20):
                    with merge_train.merge_lock("proj", refs, wait=10,
                                                say=lambda t: None):
                        time.sleep(0.005)
                done.append(refs)
            except Exception as e:  # pragma: no cover - reported below
                errors.append(e)

        ts = [threading.Thread(target=take, args=(r,)) for r in
              (["main", "squad/qa"], ["squad/qa", "main"])]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 2)

    def test_task_branch_lock_files_are_removed(self):
        with merge_train.merge_lock("proj", ["main"], branches=["pm/a"]) as p:
            self.assertEqual(sorted(os.path.basename(x) for x in p),
                             ["merge-proj-main.lock", "merge-proj-pm%2Fa.lock"])
            with open(merge_train.lock_path("proj", "main")) as f:
                self.assertRegex(f.read(), r"^pid %d since " % os.getpid())
        self.assertTrue(os.path.exists(merge_train.lock_path("proj", "main")))
        self.assertFalse(os.path.exists(merge_train.lock_path("proj",
                                                              "pm/a")))
        self.assertFalse(merge_train.lock_held(
            merge_train.lock_path("proj", "main")))


class LockedMergeTestCase(SquadMergeTestCase):
    def hold(self, *refs, branches=()):
        return merge_train.merge_lock("proj", list(refs), branches=branches)

    def merge(self, *argv):
        rc, out, err = self.run_pm("--json", *self.G, "merge", *argv)
        return rc, json.loads(out) if out.strip() else None, err


class SameTargetTest(LockedMergeTestCase):
    def test_same_target_excludes_other_targets_do_not(self):
        self.task("a", ["a.txt"], squad=None)
        self.task("b", ["src/api/b.py"])
        before = git(self.repo, "rev-parse", "main")
        with self.hold("main"):
            out, err = self.pm_fail(*self.G, "merge", "a")
            self.assertIn("another `pm merge` into main is running for "
                          "project proj (pid %d since " % os.getpid(), err)
            self.assertIn("pass --wait", err)
            self.assertEqual(git(self.repo, "rev-parse", "main"), before)
            # A merge into a squad branch isn't blocked by the base's lock.
            rc, d, err = self.merge("b", "--into", "squad/api")
            self.assertEqual(rc, 0, err)
            self.assertEqual(d["into"], "squad/api")
        with self.hold("squad/api"):
            rc, d, err = self.merge("a")
            self.assertEqual(rc, 0, err)
            self.assertEqual(d["base"], "main")

    def test_task_branch_lock_excludes_a_second_merge_of_it(self):
        self.task("a", ["a.txt"], squad=None)
        with self.hold(branches=["pm/a"]):
            _, err = self.pm_fail(*self.G, "merge", "a")
            self.assertIn("into pm/a is running", err)

    def test_wait_gives_up_then_waits_for_release(self):
        self.task("a", ["a.txt"], squad=None)
        t0 = time.monotonic()
        with self.hold("main"):
            rc, _, err = self.run_pm(*self.G, "merge", "a", "--wait", "0.6")
        self.assertEqual(rc, 2, err)
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)
        self.assertTrue(err.startswith(
            "pm: waiting for the merge into main to finish (pid %d since "
            % os.getpid()), err)
        self.assertIn("pm: error: gave up after 0.6s waiting for the merge "
                      "into main", err)
        # The holder lets go once the merge has said it is waiting, not
        # after a fixed delay: on a loaded machine the merge can take
        # longer than any delay to reach the lock, then finds it free and
        # never waits (flaky-merge-lock-wait).
        waiting = threading.Event()
        say = merge_train._say

        def say_and_signal(text):
            say(text)
            waiting.set()

        def holder():
            with self.hold("main"):
                ready.set()
                waiting.wait(30)
        ready = threading.Event()
        th = threading.Thread(target=holder)
        th.start()
        ready.wait(10)
        # `--wait SLUG`: a bare --wait before the slug still works.
        with mock.patch.object(merge_train, "_say", say_and_signal):
            rc, d, err = self.merge("--wait", "a")
        waiting.set()
        th.join(10)
        self.assertFalse(th.is_alive())
        self.assertEqual(rc, 0, err)
        self.assertEqual(d["slug"], "a")
        self.assertIn("waiting for the merge into main", err)


class IntegrateLockTest(LockedMergeTestCase):
    def test_integrate_needs_both_locks(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        before = git(self.repo, "rev-parse", "main")
        for ref in ("squad/api", "main"):
            with self.hold(ref):
                _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
                self.assertIn("another `pm merge` into %s is running" % ref,
                              err)
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        # Another squad's lock doesn't matter; --wait before NAME parses.
        with self.hold("squad/ui"):
            d = self.j(*self.G, "squad", "integrate", "--wait", "api")
        self.assertEqual(d["squad"], "api")
        self.assertNotEqual(git(self.repo, "rev-parse", "main"), before)

    def test_squad_merge_waits_for_integrate(self):
        self.task("a", ["src/api/a.py"])
        with self.hold("squad/api", "main"):
            _, err = self.pm_fail(*self.G, "merge", "a", "--into",
                                  "squad/api")
            self.assertIn("into squad/api is running", err)


class ConcurrentMergesTest(SquadMergeTestCase):
    """Two real `pm` processes merging into main and squad/api at once,
    each running a test command that takes a while: both land, and the
    test runs overlapped (no lock and no git lock file serialised them)."""

    def test_two_targets_merge_concurrently(self):
        probe = os.path.join(self.tmp, "probe")
        os.makedirs(probe)
        # Each test run: mark started, sleep, then record how many runs
        # were live (started, not finished) when it ended.
        cmd = ('d=%s; touch "$d/start-$$"; sleep 2; '
               'n=$(ls "$d" | grep -c "^start-"); '
               'f=$(ls "$d" | grep -c "^done-"); '
               'echo $((n - f)) > "$d/live-$$"; touch "$d/done-$$"' % probe)
        self.ok(*self.G, "project", "set", "--test-cmd", cmd)
        self.task("a", ["a.txt"], squad=None)
        self.task("b", ["src/api/b.py"])
        # squad/api and its worktree exist before the race (as they do
        # once a squad has started).
        git(self.repo, "branch", "squad/api", "main")
        git(self.repo, "worktree", "add", "-q", self.integration_wt(),
            "squad/api")
        env = dict(os.environ, PYTHONPATH=ROOT, PM_NO_PLUGINS="1")
        argvs = [["merge", "a", "--no-serve"],
                 ["merge", "b", "--into", "squad/api"]]
        procs = [subprocess.Popen(
            [sys.executable, "-m", "pmtool", "--json", "--repo", self.repo]
            + a, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, cwd=self.tmp) for a in argvs]
        outs = [p.communicate(timeout=120) for p in procs]
        for p, (out, err) in zip(procs, outs):
            self.assertEqual(p.returncode, 0, out + err)
        a, b = (json.loads(o) for o, _ in outs)
        self.assertEqual(a["base"], "main")
        self.assertEqual(b["into"], "squad/api")
        self.assertEqual(git(self.repo, "rev-parse", "main"), a["merge_sha"])
        self.assertEqual(git(self.repo, "rev-parse", "squad/api"),
                         b["merge_sha"])
        live = []
        for n in os.listdir(probe):
            if n.startswith("live-"):
                with open(os.path.join(probe, n)) as f:
                    live.append(int(f.read()))
        self.assertEqual(len(live), 2)
        self.assertEqual(max(live), 2, "the two test runs did not overlap")
        # Nothing left behind: no temporary worktrees, no task branches.
        trees = git(self.repo, "worktree", "list", "--porcelain")
        self.assertNotIn("pm-merge-", trees)
        self.assertNotIn("pm/a", self.branches())
        self.assertNotIn("pm/b", self.branches())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")


class GitLockRetryTest(CLITestCase):
    def test_transient_lock_is_retried(self):
        self.assertTrue(gitops.transient_lock_error(
            "fatal: Unable to create '/r/.git/index.lock': File exists.\n\n"
            "Another git process seems to be running"))
        self.assertTrue(gitops.transient_lock_error(
            "error: cannot lock ref 'refs/heads/x': Unable to create "
            "'/r/.git/refs/heads/x.lock': File exists."))
        self.assertFalse(gitops.transient_lock_error(
            "error: cannot lock ref 'refs/heads/x': is at 1 but expected 2"))
        repo = init_repo(os.path.join(self.tmp, "r"))
        commit(repo, "README", "hi\n", "init")
        with open(os.path.join(repo, "f.txt"), "w") as f:
            f.write("x\n")
        lock = os.path.join(repo, ".git", "index.lock")
        open(lock, "w").close()
        threading.Timer(0.3, os.unlink, (lock,)).start()
        gitops._git(repo, ["add", "f.txt"])  # waits for the lock to go
        self.assertIn("f.txt", git(repo, "diff", "--cached", "--name-only"))
        # A lock that stays still fails, after the retries.
        open(lock, "w").close()
        orig = gitops.LOCK_RETRY_DELAYS
        gitops.LOCK_RETRY_DELAYS = (0.01, 0.01)
        try:
            with self.assertRaises(gitops.GitError) as cm:
                gitops._git(repo, ["commit", "-qm", "x"])
        finally:
            gitops.LOCK_RETRY_DELAYS = orig
            os.unlink(lock)
        self.assertIn("index.lock", str(cm.exception))
