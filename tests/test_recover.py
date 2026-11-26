"""Tests for `pm recover`: first run, dirty worktrees, and --apply cleanup."""

import os
import unittest

from pmtool import cli, db
from tests.test_cli import CLITestCase, commit, git


class RecoverTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)

    def start(self, slug, **kw):
        self.ok(*self.G, "task", "add", slug, slug)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--owner", "worker", *sum((["--" + k, v]
                                            for k, v in kw.items()), []))

    def worktree(self, slug, branch=None):
        path = os.path.join(self.tmp, "wt", slug)
        git(self.repo, "worktree", "add", "-q", path, "-b",
            branch or "pm/" + slug, "main")
        return path

    def write(self, path, name, text="x\n"):
        with open(os.path.join(path, name), "w") as f:
            f.write(text)

    def age_runs(self, ts="2020-01-01T00:00:00Z", slug=None):
        """Backdate run_start events (all, or one task's) to ``ts``."""
        conn = db.connect(self.dbfile)
        with conn:
            if slug is None:
                conn.execute("UPDATE events SET ts = ? WHERE kind = "
                             "'run_start'", (ts,))
            else:
                conn.execute("UPDATE events SET ts = ? WHERE kind = "
                             "'run_start' AND task_id = ?",
                             (ts, db.task_id("proj", slug)))
        conn.close()

    def by_slug(self, *extra):
        d = self.j(*self.G, "recover", *extra)
        return d, {t["slug"]: t for t in d["tasks"]}

    def test_unknown_project_is_empty(self):
        d = self.j(*self.G, "recover")
        self.assertEqual(d, {"project": "proj", "base": None, "apply": False,
                             "tasks": []})
        d = self.j(*self.G, "recover", "--apply")
        self.assertTrue(d["apply"])
        self.assertEqual(d["tasks"], [])
        self.assertIn("no in_progress tasks", self.ok(*self.G, "recover"))
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        self.assertIsNone(db.get_project(conn, "proj"))

    def test_dirty_worktree_without_commits_needs_resume(self):
        self.start("wip")
        wt = self.worktree("wip")
        self.write(wt, "README", "changed\n")
        self.write(wt, "new.txt")
        d, by = self.by_slug()
        t = by["wip"]
        self.assertEqual(t["action"], "needs_resume")
        self.assertEqual(t["worktree"], wt)
        self.assertEqual(sorted(t["dirty"]), ["README", "new.txt"])
        self.assertEqual(t["dirty_count"], 2)
        out = self.ok(*self.G, "recover")
        self.assertIn("needs resume: wip (%s: 2 uncommitted file(s))" % wt,
                      out)
        self.assertNotIn("dry run", out)

        d, by = self.by_slug("--apply")
        self.assertEqual(by["wip"]["action"], "needs_resume")
        self.assertFalse(by["wip"]["applied"])
        task = self.j(*self.G, "task", "show", "wip")
        self.assertEqual(task["status"], "in_progress")
        self.assertEqual(task["owner"], "worker")
        with open(os.path.join(wt, "README")) as f:
            self.assertEqual(f.read(), "changed\n")

    def test_untracked_only_needs_resume(self):
        self.start("fresh")
        wt = self.worktree("fresh")
        os.makedirs(os.path.join(wt, "pkg"))
        self.write(os.path.join(wt, "pkg"), "mod.py")
        _, by = self.by_slug()
        self.assertEqual(by["fresh"]["action"], "needs_resume")
        self.assertEqual(by["fresh"]["dirty"], ["pkg/"])

    def test_dirty_list_is_capped(self):
        self.start("many")
        wt = self.worktree("many")
        for i in range(cli.RECOVER_DIRTY_CAP + 5):
            self.write(wt, "f%02d.txt" % i)
        _, by = self.by_slug()
        self.assertEqual(len(by["many"]["dirty"]), cli.RECOVER_DIRTY_CAP)
        self.assertEqual(by["many"]["dirty_count"], cli.RECOVER_DIRTY_CAP + 5)

    def test_commits_plus_dirty_needs_review_with_dirty(self):
        self.start("half")
        wt = self.worktree("half")
        commit(wt, "a.txt", "a\n")
        self.write(wt, "a.txt", "more\n")
        self.start("clean")
        wt2 = self.worktree("clean")
        commit(wt2, "b.txt", "b\n")
        _, by = self.by_slug()
        self.assertEqual(by["half"]["action"], "needs_review")
        self.assertEqual(by["half"]["ahead"], 1)
        self.assertEqual(by["half"]["worktree"], wt)
        self.assertEqual(by["half"]["dirty"], ["a.txt"])
        self.assertEqual(by["clean"]["action"], "needs_review")
        self.assertEqual(by["clean"]["dirty"], [])
        out = self.ok(*self.G, "recover")
        self.assertIn("1 commit(s) ahead of main; %s: 1 uncommitted file(s)"
                      % wt, out)

    def test_clean_worktree_without_commits_is_reset(self):
        self.start("idle")
        wt = self.worktree("idle")
        _, by = self.by_slug()
        self.assertEqual(by["idle"]["action"], "reset")
        self.assertEqual(by["idle"]["worktree"], wt)
        self.assertEqual(by["idle"]["dirty"], [])

    def test_apply_reset_closes_run_and_cleans_up(self):
        self.start("gone", branch="pm/gone-branch")
        self.ok(*self.G, "run", "start", "gone")
        self.start("kept", branch="pm/kept")
        git(self.repo, "branch", "pm/kept")
        self.ok(*self.G, "run", "start", "kept")
        self.start("norun")
        # Runs older than the "starting" window, so no-branch tasks reset.
        self.age_runs()

        d, by = self.by_slug()
        self.assertIsNone(by["gone"]["run_closed"])
        self.assertEqual(by["gone"]["owner"], "worker")
        self.assertFalse(by["gone"]["branch_cleared"])

        d, by = self.by_slug("--apply")
        self.assertEqual(by["gone"]["action"], "reset")
        self.assertTrue(by["gone"]["applied"])
        self.assertEqual(by["gone"]["run_closed"], 1)
        self.assertEqual(by["gone"]["owner"], "pm")
        self.assertTrue(by["gone"]["branch_cleared"])
        self.assertFalse(by["kept"]["branch_cleared"])
        self.assertEqual(by["kept"]["run_closed"], 1)
        self.assertIsNone(by["norun"]["run_closed"])
        self.assertFalse(by["norun"]["branch_cleared"])

        gone = self.j(*self.G, "task", "show", "gone")
        self.assertEqual(gone["status"], "backlog")
        self.assertEqual(gone["owner"], "pm")
        self.assertFalse(gone["branch"])
        kept = self.j(*self.G, "task", "show", "kept")
        self.assertEqual(kept["branch"], "pm/kept")
        self.assertEqual(kept["owner"], "pm")

        runs = self.j(*self.G, "run", "list", "gone")
        last = runs["runs"][-1]
        self.assertEqual(last["outcome"], "abandoned")
        self.assertEqual(last["verdict"], "closed by pm recover")
        # The next worker start needs no --force.
        self.ok(*self.G, "task", "move", "gone", "in_progress")
        self.ok(*self.G, "run", "start", "gone")
        self.age_runs()

        out = self.ok(*self.G, "recover", "--apply")
        self.assertIn("reset: gone (pm/gone: no branch) -> moved to backlog, "
                      "owner pm, run #2 abandoned", out)


if __name__ == "__main__":
    unittest.main()
