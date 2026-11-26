"""auto_push: push the base branch after ``pm merge`` (local bare remotes)."""

import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import db, gitops
from tests.test_cli import CLITestCase, commit, git, init_repo


def make_bare(path):
    git(os.path.dirname(path), "init", "-q", "--bare", "-b", "main", path)
    return path


class PushBranchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.repo = init_repo(os.path.join(self.tmp, "repo"))
        commit(self.repo, "README", "hi\n", "init")
        git(self.repo, "branch", "other")

    def test_no_remote_skips(self):
        p = gitops.push_branch(self.repo, "main")
        self.assertEqual((p["pushed"], p["remote"], p["skipped"]),
                         (False, None, True))
        self.assertIn("no remote", p["output"])

    def test_remote_without_origin_or_upstream_skips(self):
        bare = make_bare(os.path.join(self.tmp, "up.git"))
        git(self.repo, "remote", "add", "up", bare)
        p = gitops.push_branch(self.repo, "main")
        self.assertTrue(p["skipped"])
        self.assertIn("up", p["output"])
        self.assertEqual(git(bare, "for-each-ref"), "")

    def test_origin_without_upstream_pushes_only_branch(self):
        bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", bare)
        p = gitops.push_branch(self.repo, "main")
        self.assertEqual((p["pushed"], p["remote"], p["skipped"]),
                         (True, "origin", False))
        self.assertEqual(git(bare, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/main")
        self.assertEqual(git(bare, "rev-parse", "main"),
                         git(self.repo, "rev-parse", "main"))

    def test_upstream_used(self):
        origin = make_bare(os.path.join(self.tmp, "origin.git"))
        up = make_bare(os.path.join(self.tmp, "up.git"))
        git(self.repo, "remote", "add", "origin", origin)
        git(self.repo, "remote", "add", "up", up)
        git(self.repo, "push", "-q", "up", "main:trunk")
        git(self.repo, "branch", "-q", "--set-upstream-to=up/trunk", "main")
        commit(self.repo, "a.txt", "a\n")
        p = gitops.push_branch(self.repo, "main")
        self.assertEqual((p["pushed"], p["remote"]), (True, "up"))
        self.assertEqual(git(up, "rev-parse", "trunk"),
                         git(self.repo, "rev-parse", "main"))
        self.assertEqual(git(origin, "for-each-ref"), "")

    def test_rejected_non_fast_forward_not_forced(self):
        bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", bare)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        other = os.path.join(self.tmp, "other")
        git(self.tmp, "clone", "-q", bare, other)
        git(other, "config", "user.name", "O")
        git(other, "config", "user.email", "o@example.com")
        commit(other, "theirs.txt", "t\n")
        git(other, "push", "-q", "origin", "main")
        theirs = git(bare, "rev-parse", "main")
        commit(self.repo, "mine.txt", "m\n")
        p = gitops.push_branch(self.repo, "main")
        self.assertFalse(p["pushed"])
        self.assertFalse(p["skipped"])
        self.assertEqual(p["remote"], "origin")
        self.assertIn("rejected", p["output"])
        self.assertNotIn("hint:", p["output"])
        self.assertEqual(git(bare, "rev-parse", "main"), theirs)


class AutoPushMergeTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", self.bare)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.ok(*self.G, "project", "set", "--base", "main",
                "--test-cmd", "true", "--auto-push")
        self.n = 0

    def task(self, slug):
        """A task ``slug`` with a branch carrying one commit, ready to merge."""
        self.ok(*self.G, "task", "add", slug, "Task " + slug)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--branch", "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
            "main")
        commit(wt, slug + ".txt", slug + "\n")
        return wt

    def remote_main(self):
        return git(self.bare, "rev-parse", "main")

    def kinds(self):
        return [e["kind"] for e in self.j(*self.G, "log", "--limit", "200")
                ["events"]]

    def diverge_remote(self):
        other = os.path.join(self.tmp, "other")
        git(self.tmp, "clone", "-q", self.bare, other)
        git(other, "config", "user.name", "O")
        git(other, "config", "user.email", "o@example.com")
        commit(other, "theirs.txt", "t\n")
        git(other, "push", "-q", "origin", "main")
        return self.remote_main()

    def test_project_setting(self):
        p = self.j("-p", "fresh", "project", "set")
        self.assertIs(p["auto_push"], False)
        self.assertIs(self.j(*self.G, "project", "show")["auto_push"], True)
        self.assertIn("auto_push: yes", self.ok(*self.G, "project", "show"))
        p = self.j(*self.G, "project", "set", "--no-auto-push")
        self.assertIs(p["auto_push"], False)
        self.assertIn("auto_push: no", self.ok(*self.G, "project", "show"))

    def test_push_after_merge(self):
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        self.assertEqual(d["push"],
                         {"pushed": True, "remote": "origin", "error": None})
        self.assertEqual(self.remote_main(), d["merge_sha"])
        self.assertEqual(d["warnings"], [])
        # Only the base was pushed, not the task branch.
        self.assertEqual(git(self.bare, "for-each-ref",
                             "--format=%(refname)"), "refs/heads/main")
        self.assertIn("push", self.kinds())
        self.task("b")
        out = self.ok(*self.G, "merge", "b")
        self.assertIn("pushed main to origin", out)
        self.assertEqual(self.remote_main(), git(self.repo, "rev-parse",
                                                 "main"))

    def test_setting_off_no_push(self):
        self.ok(*self.G, "project", "set", "--no-auto-push")
        before = self.remote_main()
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        self.assertIsNone(d["push"])
        self.assertEqual(self.remote_main(), before)
        self.assertNotIn("push", self.kinds())

    def test_no_push_flag(self):
        before = self.remote_main()
        self.task("a")
        d = self.j(*self.G, "merge", "a", "--no-push")
        self.assertIsNone(d["push"])
        self.assertEqual(self.remote_main(), before)
        self.assertNotIn("push", self.kinds())
        self.task("b")
        self.assertTrue(self.j(*self.G, "merge", "b")["push"]["pushed"])

    def test_no_remote_warns(self):
        git(self.repo, "branch", "--unset-upstream", "main")
        git(self.repo, "remote", "remove", "origin")
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        self.assertEqual((d["push"]["pushed"], d["push"]["remote"]),
                         (False, None))
        self.assertIn("no remote", d["push"]["error"])
        self.assertTrue(any("no remote" in w for w in d["warnings"]))
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "done")
        kinds = self.kinds()
        self.assertNotIn("push_failed", kinds)
        self.assertNotIn("push", kinds)
        self.task("b")
        out = self.ok(*self.G, "merge", "b")
        self.assertIn("warning: not pushing main: no remote", out)

    def test_rejected_push_pauses_until_reenabled(self):
        theirs = self.diverge_remote()
        self.task("a")
        d = self.j(*self.G, "merge", "a")
        # The merge stays.
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "done")
        self.assertFalse(d["push"]["pushed"])
        self.assertEqual(d["push"]["remote"], "origin")
        self.assertIn("rejected", d["push"]["error"])
        self.assertTrue(any("rejected" in w and "paused" in w
                            for w in d["warnings"]))
        self.assertEqual(self.remote_main(), theirs)
        failed = [e for e in self.j(*self.G, "log", "--limit", "200")["events"]
                  if e["kind"] == "push_failed"]
        self.assertEqual(len(failed), 1)
        self.assertIn("rejected", failed[0]["data"]["error"])

        # Fix the remote side so a push would now succeed: still paused.
        git(self.repo, "pull", "-q", "--no-rebase", "--no-edit", "origin",
            "main")
        self.task("b")
        d = self.j(*self.G, "merge", "b")
        self.assertFalse(d["push"]["pushed"])
        self.assertIsNone(d["push"]["remote"])
        self.assertIn("paused", d["push"]["error"])
        self.assertEqual(self.remote_main(), theirs)
        self.assertEqual(self.kinds().count("push_failed"), 1)

        # Unrelated project set doesn't resume; --auto-push does.
        self.ok(*self.G, "project", "set", "--goal", "x")
        self.assertIsNotNone(db.push_paused(self.ctx_conn(), "proj"))
        out = self.ok(*self.G, "project", "set", "--auto-push")
        self.assertIn("auto-push resumed", out)
        self.assertIn("push_resumed", self.kinds())
        self.assertIsNone(db.push_paused(self.ctx_conn(), "proj"))
        self.task("c")
        d = self.j(*self.G, "merge", "c")
        self.assertEqual(d["push"],
                         {"pushed": True, "remote": "origin", "error": None})
        self.assertEqual(self.remote_main(), d["merge_sha"])
        # Re-enabling when not paused logs nothing more.
        self.ok(*self.G, "project", "set", "--auto-push")
        self.assertEqual(self.kinds().count("push_resumed"), 1)

    def ctx_conn(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        return conn


class MigrationV5Test(unittest.TestCase):
    def test_v4_db_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v4.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:4]):
                self.assertEqual(db.migrate(old), 4)
            old.execute("INSERT INTO projects (name, goal, auto_merge,"
                        " updated) VALUES ('legacy', 'keep', 0, 'x')")
            old.commit()
            old.close()
            conn = db.connect(path)
            try:
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0],
                    len(db.MIGRATIONS))
                p = db.get_project(conn, "legacy")
                self.assertEqual((p["goal"], p["auto_merge"], p["auto_push"]),
                                 ("keep", 0, 0))
                p = db.upsert_project(conn, "legacy", auto_push=True)
                self.assertEqual(p["auto_push"], 1)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
