"""``pm merge`` refuses tasks the user is holding (owner ``you``), blocked,
in backlog or already done, unless ``--force``, saying which; a successful
merge closes the task's open worker run."""

import json

from tests.test_cli import git
from tests.test_squad_merge import SquadMergeTestCase


class MergeGuardTest(SquadMergeTestCase):
    def state(self):
        """Everything a refused merge must leave alone."""
        return (git(self.repo, "rev-parse", "main"), self.branches(),
                len(self.j(*self.G, "log", "--limit", "500")["events"]))

    def refused(self, slug, *extra):
        before = self.state()
        t_before = self.j(*self.G, "task", "show", slug)
        out, err = self.pm_fail("--json", *self.G, "merge", slug, *extra)
        msg = json.loads(out)["error"]
        self.assertEqual(self.state(), before)
        t = self.j(*self.G, "task", "show", slug)
        self.assertEqual((t["status"], t["owner"]),
                         (t_before["status"], t_before["owner"]))
        return msg

    def test_owner_you_refused(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "task", "move", "a", "review", "--owner", "you")
        msg = self.refused("a")
        self.assertIn("task a is owned by you", msg)
        self.assertIn("--force", msg)

    def test_backlog_refused(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "task", "move", "a", "backlog", "--owner", "pm")
        msg = self.refused("a")
        self.assertIn("task a is in backlog", msg)
        self.assertIn("--force", msg)

    def test_blocked_refused(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "task", "move", "a", "blocked")
        msg = self.refused("a")
        self.assertIn("task a is blocked", msg)
        self.assertNotIn("holding", msg)

    def test_done_refused(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "merge", "a")
        msg = self.refused("a")
        self.assertIn("already done", msg)

    def test_force_merges_held_task(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "task", "move", "a", "backlog", "--owner", "you")
        d = self.j(*self.G, "merge", "a", "--force")
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        self.assertEqual(self.j(*self.G, "task", "show", "a")["status"],
                         "done")

    def test_force_keeps_other_checks(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "task", "move", "a", "blocked")
        with open(self.repo + "/README", "w") as f:
            f.write("dirty\n")
        out, err = self.pm_fail("--json", *self.G, "merge", "a", "--force")
        self.assertIn("uncommitted changes", json.loads(out)["error"])
        self.assertIn("pm/a", self.branches())

    def test_guard_on_into(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "task", "move", "a", "review", "--owner", "you")
        msg = self.refused("a", "--into", "squad/api")
        self.assertIn("owned by you", msg)
        self.assertNotIn("squad/api", self.branches())
        d = self.j(*self.G, "merge", "a", "--into", "squad/api", "--force")
        self.assertEqual(git(self.repo, "rev-parse", "squad/api"),
                         d["merge_sha"])

    def test_normal_merges_still_work(self):
        for slug, status in (("a", "in_progress"), ("b", "review")):
            self.task(slug, [slug + ".txt"], squad=None)
            self.ok(*self.G, "task", "move", slug, status, "--owner", "pm")
            d = self.j(*self.G, "merge", slug)
            self.assertEqual(git(self.repo, "rev-parse", "main"),
                             d["merge_sha"])
            self.assertIsNone(d["run_closed"])
            self.assertEqual(self.j(*self.G, "task", "show", slug)["status"],
                             "done")

    def test_open_run_closed_by_merge(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "run", "start", "a")
        d = self.j(*self.G, "merge", "a")
        self.assertEqual(d["run_closed"]["run"], 1)
        self.assertEqual(d["run_closed"]["outcome"], "ok")
        self.assertEqual(d["run_closed"]["verdict"], "closed by pm merge")
        rs = self.j(*self.G, "run", "list", "a")
        rs = rs["runs"] if isinstance(rs, dict) else rs
        self.assertEqual([(r["outcome"], r["verdict"]) for r in rs],
                         [("ok", "closed by pm merge")])
        # Text output reports it too.
        self.task("b", ["b.txt"], squad=None)
        self.ok(*self.G, "run", "start", "b")
        out = self.ok(*self.G, "merge", "b")
        self.assertIn("closed open run #1 of b", out)

    def test_open_run_closed_by_merge_into(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "run", "start", "a")
        d = self.j(*self.G, "merge", "a", "--into", "squad/api")
        self.assertEqual(d["run_closed"]["verdict"], "closed by pm merge")
        self.assertIn("run_finish", self.kinds())

    def test_finished_run_left_alone(self):
        self.task("a", ["a.txt"], squad=None)
        self.ok(*self.G, "run", "start", "a")
        self.ok(*self.G, "run", "finish", "a", "--outcome", "ok")
        d = self.j(*self.G, "merge", "a")
        self.assertIsNone(d["run_closed"])
        self.assertEqual(self.kinds().count("run_finish"), 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
