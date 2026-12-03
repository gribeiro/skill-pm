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

    def counter_cmd(self, then="true"):
        path = os.path.join(self.tmp, "test-runs")
        self.ok(*self.G, "project", "set", "--test-cmd",
                "echo run >> '%s' && %s" % (path, then))
        return path

    def runs(self, path):
        if not os.path.exists(path):
            return 0
        with open(path) as f:
            return len(f.read().splitlines())

    def test_runs_tests_once(self):
        self.fill("a")
        counter = self.counter_cmd()
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(d["tests"]["returncode"], 0)
        self.assertEqual(self.runs(counter), 1)
        self.assertNotIn("tests", d["review"])

    def test_failing_tests_run_once_and_roll_back(self):
        self.fill("a")
        before = git(self.repo, "rev-parse", "main")
        counter = self.counter_cmd(then="false")
        _, err = self.pm_fail(*self.G, "squad", "integrate", "api")
        self.assertIn("tests failed", err)
        self.assertEqual(self.runs(counter), 1)
        self.assertEqual(git(self.repo, "rev-parse", "main"), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(
            os.path.join(self.repo, "src/api/a.py")))
        self.assertNotIn("squad_integrate", self.kinds())

    def test_no_tests_skips_tests(self):
        self.fill("a")
        counter = self.counter_cmd(then="false")
        d = self.j(*self.G, "squad", "integrate", "api", "--no-tests")
        self.assertIsNone(d["tests"])
        self.assertEqual(self.runs(counter), 0)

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
        self.assertIn("warning: 2 file(s) outside the scope of squad api", out)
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


class ReviewTargetTest(SquadMergeTestCase):
    def test_squad_task_reviewed_against_squad_branch(self):
        self.task("a", ["src/api/x.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        # b edits the same file differently: fine on main, conflicts on
        # squad/api.
        self.task("b", ["src/api/x.py"])
        d = self.j(*self.G, "review", "b")
        self.assertEqual(d["summary"]["target"], "squad/api")
        self.assertEqual(d["summary"]["base"], "main")
        self.assertEqual(d["review"]["target"], "squad/api")
        self.assertFalse(d["summary"]["merge_clean"])
        self.assertEqual(d["review"]["merge"]["conflicts"], ["src/api/x.py"])
        self.assertEqual(d["review"]["tests"]["target"], "branch")
        self.assertIn("squad/api", d["review"]["tests"]["note"])
        out = self.ok(*self.G, "review", "b", "--no-tests")
        self.assertIn("review pm/b vs squad/api:", out)
        self.assertIn("merge CONFLICTS", out)
        self.assertIn("conflicts: src/api/x.py", out)
        # The base would have said clean.
        d = self.j(*self.G, "review", "b", "--against", "main")
        self.assertEqual(d["summary"]["target"], "main")
        self.assertTrue(d["summary"]["merge_clean"])
        # ...and --into really does refuse.
        _, err = self.pm_fail(*self.G, "merge", "b", "--into", "squad/api")
        self.assertIn("conflict", err)

    def test_commits_relative_to_squad_branch(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        # c starts from squad/api: only its own commit is new there.
        wt = os.path.join(self.tmp, "wt-c")
        self.ok(*self.G, "task", "add", "c", "Task c", "--squad", "api")
        self.ok(*self.G, "task", "move", "c", "in_progress",
                "--branch", "pm/c", "--owner", "worker")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/c",
            "squad/api")
        commit(wt, "src/api/c.py", "c\n")
        d = self.j(*self.G, "review", "c", "--no-tests")
        self.assertEqual(d["summary"]["target"], "squad/api")
        self.assertEqual(d["summary"]["commits"], 1)
        self.assertEqual(d["review"]["files"], ["src/api/c.py"])
        self.assertTrue(d["summary"]["merge_clean"])
        d = self.j(*self.G, "review", "c", "--no-tests", "--against", "main")
        self.assertEqual(d["summary"]["commits"], 3)

    def test_no_squad_branch_yet_uses_base(self):
        self.task("a", ["src/api/a.py"])
        self.assertNotIn("squad/api", self.branches())
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["summary"]["target"], "main")
        self.assertEqual(d["review"]["tests"]["target"], "merge")
        self.assertIn("review pm/a vs main:",
                      self.ok(*self.G, "review", "a"))

    def test_no_squad_uses_base(self):
        self.task("a", ["src/api/x.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.task("b", ["src/api/x.py"], squad=None)
        d = self.j(*self.G, "review", "b")
        self.assertEqual(d["summary"]["target"], "main")
        self.assertTrue(d["summary"]["merge_clean"])

    def test_against_missing_branch(self):
        self.task("a", ["src/api/a.py"])
        _, err = self.pm_fail(*self.G, "review", "a", "--against", "nope")
        self.assertIn("does not exist", err)


class GCSquadWorktreeTest(SquadMergeTestCase):
    def gc(self, *extra):
        d = self.j(*self.G, "gc", *extra)
        return {os.path.basename(i["path"]): i for i in d["worktrees"]}

    def test_integration_worktree_kept_after_integrate(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.ok(*self.G, "squad", "integrate", "api")
        iwt = self.integration_wt()
        # An ordinary merged worker worktree under the same root.
        root = os.path.dirname(iwt)
        wwt = os.path.join(root, "w")
        git(self.repo, "worktree", "add", "-q", wwt, "-b", "pm/w", "main")
        commit(wwt, "w.txt", "w\n")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge pm/w", "pm/w")

        items = self.gc()
        self.assertEqual(items["_squad-api"]["state"], "squad")
        self.assertEqual(items["_squad-api"]["note"],
                         "squad integration worktree")
        self.assertEqual(items["w"]["state"], "merged")
        out = self.ok(*self.G, "gc")
        self.assertIn("squad integration worktree", out)

        items = self.gc("--apply")
        self.assertEqual(items["_squad-api"]["action"], "kept")
        self.assertEqual(items["w"]["action"], "removed")
        self.assertTrue(os.path.isdir(iwt))
        self.assertFalse(os.path.exists(wwt))
        self.assertIn("squad/api", self.branches())
        # The squad keeps merging into the same worktree.
        self.task("b", ["src/api/b.py"])
        d = self.j(*self.G, "merge", "b", "--into", "squad/api")
        self.assertFalse(d["created_worktree"])

    def test_removed_once_squad_is_gone(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.ok(*self.G, "squad", "integrate", "api")
        self.ok(*self.G, "squad", "remove", "api", "--force")
        items = self.gc()
        self.assertEqual(items["_squad-api"]["state"], "merged")
        self.assertNotIn("note", items["_squad-api"])
        items = self.gc("--apply")
        self.assertEqual(items["_squad-api"]["action"], "removed")
        self.assertFalse(os.path.exists(self.integration_wt()))


class GCSquadsFlagTest(SquadMergeTestCase):
    """``pm gc --squads``: retire merged integration worktrees, keep squads."""

    def gc(self, *extra):
        d = self.j(*self.G, "gc", *extra)
        return d, {os.path.basename(i["path"]): i for i in d["worktrees"]}

    def integrated(self, slug="a"):
        self.task(slug, ["src/api/%s.py" % slug])
        self.ok(*self.G, "merge", slug, "--into", "squad/api")
        self.ok(*self.G, "squad", "integrate", "api")
        return self.integration_wt()

    def test_retires_merged_worktree_and_keeps_squad(self):
        iwt = self.integrated()
        proj_dir = os.path.dirname(iwt)
        d, items = self.gc("--squads")
        self.assertTrue(items["_squad-api"]["retire"])
        self.assertIsNone(items["_squad-api"]["reason"])
        self.assertEqual(items["_squad-api"]["action"], "kept")
        self.assertTrue(os.path.isdir(iwt))  # dry run
        self.assertIn("removable", self.ok(*self.G, "gc", "--squads"))

        d, items = self.gc("--apply", "--squads")
        self.assertTrue(d["squads"])
        self.assertEqual(items["_squad-api"]["action"], "removed")
        self.assertEqual(items["_squad-api"]["squad"], "api")
        self.assertFalse(os.path.exists(iwt))
        # Nothing else lived under the project directory: it is removed.
        self.assertTrue(d["removed_root"])
        self.assertFalse(os.path.exists(proj_dir))
        self.assertTrue(os.path.isdir(os.path.dirname(proj_dir)))
        # Squad, its tasks and the squad branch all survive.
        show = self.j(*self.G, "squad", "show", "api")
        self.assertEqual([t["slug"] for t in show["tasks"]], ["a"])
        self.assertIn("squad/api", self.branches())
        ev = [e for e in self.j(*self.G, "log", "--limit", "50")["events"]
              if e["kind"] == "gc"][0]
        self.assertEqual(ev["data"]["removed"], [items["_squad-api"]["path"]])
        self.assertTrue(ev["data"]["removed_root"])

        # squad/api is now behind main (main has the integration merge);
        # the next merge re-creates the worktree from the branch and merges.
        self.assertGreater(int(git(self.repo, "rev-list", "--count",
                                   "squad/api..main")), 0)
        before = git(self.repo, "rev-parse", "squad/api")
        self.task("b", ["src/api/b.py"])
        d = self.j(*self.G, "merge", "b", "--into", "squad/api")
        self.assertFalse(d["created_branch"])
        self.assertTrue(d["created_worktree"])
        self.assertTrue(os.path.isdir(iwt))
        self.assertEqual(git(iwt, "rev-parse", "--abbrev-ref", "HEAD"),
                         "squad/api")
        self.assertEqual(git(self.repo, "rev-parse", "squad/api^1"), before)
        self.assertTrue(os.path.exists(os.path.join(iwt, "src/api/b.py")))
        self.assertTrue(os.path.exists(os.path.join(iwt, "src/api/a.py")))
        # ...and integrating it again works.
        self.ok(*self.G, "squad", "integrate", "api")
        self.assertTrue(os.path.exists(os.path.join(self.repo,
                                                    "src/api/b.py")))

    def test_ahead_of_base_kept(self):
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        d, items = self.gc("--apply", "--squads")
        it = items["_squad-api"]
        self.assertEqual(it["action"], "kept")
        self.assertFalse(it["retire"])
        self.assertEqual(it["reason"], "ahead of main by 2")
        self.assertFalse(d["removed_root"])
        self.assertTrue(os.path.isdir(self.integration_wt()))
        self.assertIn("kept: ahead of main by 2",
                      self.ok(*self.G, "gc", "--squads"))

    def test_dirty_kept(self):
        iwt = self.integrated()
        with open(os.path.join(iwt, "scratch.txt"), "w") as f:
            f.write("wip\n")
        _, items = self.gc("--apply", "--squads")
        self.assertEqual(items["_squad-api"]["action"], "kept")
        self.assertEqual(items["_squad-api"]["reason"], "dirty")
        self.assertTrue(os.path.exists(os.path.join(iwt, "scratch.txt")))

    def test_work_in_progress_kept(self):
        iwt = self.integrated()
        for status in ("in_progress", "review"):
            self.ok(*self.G, "task", "add", "w-" + status, "W",
                    "--squad", "api")
            self.ok(*self.G, "task", "move", "w-" + status, status)
            _, items = self.gc("--apply", "--squads")
            self.assertEqual(items["_squad-api"]["action"], "kept")
            self.assertEqual(items["_squad-api"]["reason"],
                             "squad has work in progress")
            self.assertTrue(os.path.isdir(iwt))
            self.ok(*self.G, "task", "move", "w-" + status, "done")
        # Another squad's work does not hold this one back.
        self.ok(*self.G, "task", "add", "u", "U", "--squad", "ui")
        self.ok(*self.G, "task", "move", "u", "in_progress")
        _, items = self.gc("--apply", "--squads")
        self.assertEqual(items["_squad-api"]["action"], "removed")

    def test_without_flag_unchanged(self):
        iwt = self.integrated()
        d, items = self.gc("--apply")
        self.assertFalse(d["squads"])
        it = items["_squad-api"]
        self.assertEqual((it["state"], it["action"], it["note"]),
                         ("squad", "kept", "squad integration worktree"))
        self.assertNotIn("retire", it)
        self.assertNotIn("reason", it)
        self.assertFalse(d["removed_root"])
        self.assertTrue(os.path.isdir(iwt))
        self.assertIn("--squads", self.ok(*self.G, "gc"))
