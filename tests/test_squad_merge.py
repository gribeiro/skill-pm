"""Squad integration branches: ``pm merge --into``, ``pm squad integrate``,
and the scope flag in ``pm review``."""

import os
from unittest import mock

from tests.test_auto_push import make_bare
from tests.test_cli import CLITestCase, commit, git


class SquadMergeTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = mock.patch.dict(os.environ, {"HOME": home})
        env.start()
        self.addCleanup(env.stop)
        self.home = home
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main",
                "--test-cmd", "true")
        self.ok(*self.G, "squad", "add", "api", "--scope", "src/api/**")
        self.ok(*self.G, "squad", "add", "ui", "--scope", "src/ui/**")

    def task(self, slug, files, squad="api"):
        """Task ``slug`` in ``squad`` whose branch commits ``files``."""
        extra = ("--squad", squad) if squad else ()
        self.ok(*self.G, "task", "add", slug, "Task " + slug, *extra)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--branch", "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
            "main")
        for f in files:
            os.makedirs(os.path.dirname(os.path.join(wt, f)) or wt,
                        exist_ok=True)
            commit(wt, f, slug + "\n")
        return wt

    def integration_wt(self, name="api"):
        return os.path.join(self.home, "projects", ".pm-worktrees", "proj",
                            "_squad-" + name)

    def kinds(self):
        return [e["kind"] for e in self.j(*self.G, "log", "--limit", "200")
                ["events"]]

    def branches(self):
        return git(self.repo, "branch", "--format=%(refname:short)").split()


class MergeIntoSquadTest(SquadMergeTestCase):
    def test_creates_branch_and_worktree_then_merges(self):
        main_before = git(self.repo, "rev-parse", "main")
        wt = self.task("a", ["src/api/a.py"])
        d = self.j(*self.G, "merge", "a", "--into", "squad/api")
        self.assertEqual((d["into"], d["squad"], d["base"]),
                         ("squad/api", "api", "main"))
        self.assertTrue(d["created_branch"])
        self.assertTrue(d["created_worktree"])
        self.assertIsNone(d["push"])
        iwt = self.integration_wt()
        self.assertEqual(os.path.realpath(d["integration_worktree"]),
                         os.path.realpath(iwt))
        self.assertEqual(git(iwt, "rev-parse", "--abbrev-ref", "HEAD"),
                         "squad/api")
        self.assertEqual(git(self.repo, "rev-parse", "squad/api"),
                         d["merge_sha"])
        self.assertTrue(os.path.exists(os.path.join(iwt, "src/api/a.py")))
        # Base and main checkout untouched; worker branch/worktree gone.
        self.assertEqual(git(self.repo, "rev-parse", "main"), main_before)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"),
                         "main")
        self.assertFalse(os.path.exists(wt))
        self.assertNotIn("pm/a", self.branches())
        t = self.j(*self.G, "task", "show", "a")
        self.assertEqual(t["status"], "done")
        self.assertIn("squad/api", t["notes"])
        ev = [e for e in self.j(*self.G, "log", "--limit", "50")["events"]
              if e["kind"] == "merge"][0]
        self.assertEqual(ev["data"]["into"], "squad/api")

        # A second merge reuses the branch and worktree.
        self.task("b", ["src/api/b.py"])
        out = self.ok(*self.G, "merge", "b", "--into", "squad/api")
        self.assertNotIn("created", out)
        self.assertIn("merged pm/b into squad/api", out)
        self.assertEqual(git(self.repo, "rev-list", "--count",
                             "main..squad/api"), "4")

    def test_never_pushes_squad_branch(self):
        bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", bare)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.ok(*self.G, "project", "set", "--auto-push")
        before = git(bare, "rev-parse", "main")
        self.task("a", ["src/api/a.py"])
        d = self.j(*self.G, "merge", "a", "--into", "squad/api")
        self.assertIsNone(d["push"])
        self.assertEqual(git(bare, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/main")
        self.assertEqual(git(bare, "rev-parse", "main"), before)
        self.assertNotIn("push", self.kinds())

    def test_test_failure_rolls_back_squad_branch(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        head = git(self.repo, "rev-parse", "squad/api")
        self.ok(*self.G, "project", "set", "--test-cmd", "false")
        self.task("b", ["src/api/b.py"])
        _, err = self.pm_fail(*self.G, "merge", "b", "--into", "squad/api")
        self.assertIn("tests failed", err)
        self.assertEqual(git(self.repo, "rev-parse", "squad/api"), head)
        self.assertIn("pm/b", self.branches())
        self.assertEqual(self.j(*self.G, "task", "show", "b")["status"],
                         "in_progress")

    def test_dirty_integration_worktree_refused(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        with open(os.path.join(self.integration_wt(), "README"), "w") as f:
            f.write("dirty\n")
        self.task("b", ["src/api/b.py"])
        _, err = self.pm_fail(*self.G, "merge", "b", "--into", "squad/api")
        self.assertIn("uncommitted changes", err)
        self.assertIn("pm/b", self.branches())

    def test_errors(self):
        self.task("a", ["src/api/a.py"])
        _, err = self.pm_fail(*self.G, "merge", "a", "--into", "api")
        self.assertIn("squad/NAME", err)
        _, err = self.pm_fail(*self.G, "merge", "a", "--into", "squad/nope")
        self.assertIn("no squad", err)
        _, err = self.pm_fail(*self.G, "merge", "a", "--into", "squad/ui")
        self.assertIn("belongs to squad api", err)
        self.assertNotIn("squad/ui", self.branches())
        self.assertNotIn("squad/api", self.branches())

    def test_task_without_squad_allowed(self):
        self.task("a", ["docs/a.md"], squad=None)
        d = self.j(*self.G, "merge", "a", "--into", "squad/ui")
        self.assertEqual(d["into"], "squad/ui")


class SquadIntegrateTest(SquadMergeTestCase):
    def fill(self, *slugs):
        for s in slugs:
            self.task(s, ["src/api/%s.py" % s])
            self.ok(*self.G, "merge", s, "--into", "squad/api")

    def test_integrate_merges_into_base_and_keeps_branch(self):
        self.fill("a", "b")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual((d["squad"], d["branch"], d["base"]),
                         ("api", "squad/api", "main"))
        self.assertEqual(d["review"]["commits"], 4)
        self.assertEqual(d["review"]["files"], 2)
        self.assertEqual(d["tests"]["returncode"], 0)
        self.assertIsNone(d["push"])
        self.assertEqual(git(self.repo, "rev-parse", "main"), d["merge_sha"])
        self.assertTrue(os.path.exists(
            os.path.join(self.repo, "src/api/a.py")))
        self.assertIn("squad/api", self.branches())
        self.assertEqual(git(self.repo, "rev-list", "--count",
                             "main..squad/api"), "0")
        self.assertIn("squad_integrate", self.kinds())
        # Nothing new: refused.
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertIn("nothing to integrate", err)
        # The squad keeps working on the same branch afterwards.
        self.fill("c")
        out = self.ok(*self.G, "squad", "integrate", "api")
        self.assertIn("integrated squad/api into main", out)

    def test_pushes_base_via_auto_push(self):
        bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", bare)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.ok(*self.G, "project", "set", "--auto-push")
        self.fill("a")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertTrue(d["push"]["pushed"])
        self.assertEqual(git(bare, "rev-parse", "main"), d["merge_sha"])
        self.assertEqual(git(bare, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/main")
        self.fill("b")
        d = self.j(*self.G, "squad", "integrate", "api", "--no-push")
        self.assertIsNone(d["push"])
        self.assertNotEqual(git(bare, "rev-parse", "main"), d["merge_sha"])

    def test_test_failure_refuses(self):
        self.fill("a")
        before = git(self.repo, "rev-parse", "main")
        self.ok(*self.G, "project", "set", "--test-cmd", "false")
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertIn("tests failed", err)
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        self.assertNotIn("squad_integrate", self.kinds())

    def test_conflict_refuses(self):
        self.task("a", ["README"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        commit(self.repo, "README", "base change\n")
        before = git(self.repo, "rev-parse", "main")
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertIn("conflict", err)
        self.assertIn("README", err)
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)

    def test_errors(self):
        _, err = self.pm_fail(*self.G, "squad", "integrate", "nope")
        self.assertIn("no squad", err)
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertIn("does not exist", err)


class ReviewScopeTest(SquadMergeTestCase):
    def test_out_of_scope_files_flagged(self):
        self.task("a", ["src/api/a.py", "src/ui/x.js", "docs/n.md"])
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["scope"]["squad"], "api")
        owners = {x["path"]: x["owner"] for x in d["scope"]["out_of_scope"]}
        self.assertEqual(owners, {"src/ui/x.js": "squad ui",
                                  "docs/n.md": "no squad"})
        self.assertEqual(sorted(d["summary"]["out_of_scope"]),
                         ["docs/n.md", "src/ui/x.js"])
        out = self.ok(*self.G, "review", "a")
        self.assertIn("warning: 2 file(s) outside squad api's scope", out)
        self.assertIn("src/ui/x.js (squad ui)", out)

    def test_in_scope_not_flagged(self):
        self.task("a", ["src/api/a.py"])
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["scope"]["out_of_scope"], [])
        self.assertNotIn("outside squad",
                         self.ok(*self.G, "review", "a"))

    def test_no_squad_no_check(self):
        self.task("a", ["src/ui/x.js"], squad=None)
        d = self.j(*self.G, "review", "a")
        self.assertIsNone(d["scope"])
        self.assertNotIn("out_of_scope", d["summary"])

    def test_empty_scope_noted(self):
        self.ok(*self.G, "squad", "add", "misc")
        self.task("a", ["src/ui/x.js"], squad="misc")
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["scope"]["out_of_scope"], [])
        self.assertIn("no scope", d["scope"]["note"])
