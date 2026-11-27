"""``pm merge SLUG SLUG...`` / ``--ready`` (one tested batch, bisected on
failure), ``pm merge --prepare`` (base merged into each branch,
concurrently) and the merge lock. See ``pmtool/merge_train.py``."""

import json
import os
from unittest import mock

from pmtool import gitops, merge_train
from tests.test_auto_push import make_bare
from tests.test_cli import CLITestCase, commit, git

# Fails (with a recognisable line) once a branch adds broken.txt.
TEST_CMD = ('if [ -e broken.txt ]; then echo "BROKEN: broken.txt is here"; '
            'exit 1; fi; echo all good')


class TrainTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = mock.patch.dict(os.environ, {"HOME": home})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.make_repo("proj")
        commit(self.repo, "shared.txt", "base\n")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main",
                "--test-cmd", TEST_CMD)

    def task(self, slug, files=None, priority="P1", run="ok", **kw):
        """Task ``slug`` in progress whose branch commits ``files`` (a dict
        name -> text, default ``{slug.txt: slug}``), with a finished run."""
        self.ok(*self.G, "task", "add", slug, "Task " + slug,
                "--priority", priority, *kw.get("extra", ()))
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--branch", "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
            "main")
        if files is None:
            files = {slug + ".txt": slug + "\n"}
        for name, text in files.items():
            commit(wt, name, text)
        if run:
            self.ok(*self.G, "run", "start", slug)
            if run != "open":
                self.ok(*self.G, "run", "finish", slug, "--outcome", run)
        return wt

    def main(self):
        return git(self.repo, "rev-parse", "main")

    def branches(self):
        return git(self.repo, "branch", "--format=%(refname:short)").split()

    def worktrees(self):
        return [l for l in git(self.repo, "worktree", "list",
                               "--porcelain").splitlines()
                if l.startswith("worktree ")]

    def show(self, slug):
        return self.j(*self.G, "task", "show", slug)

    def merge(self, *argv, rc=0):
        code, out, err = self.run_pm("--json", *self.G, "merge", *argv)
        self.assertEqual(code, rc, out + err)
        return json.loads(out)

    def assert_no_train(self):
        self.assertFalse([b for b in self.branches()
                          if b.startswith(merge_train.TRAIN_PREFIX)])
        self.assertFalse([w for w in self.worktrees() if "pm-train-" in w])

    def state(self):
        return (self.main(), self.branches(),
                git(self.repo, "status", "--porcelain"))


class BatchTest(TrainTestCase):
    def test_clean_batch_of_three(self):
        bare = make_bare(os.path.join(self.tmp, "origin.git"))
        git(self.repo, "remote", "add", "origin", bare)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.ok(*self.G, "project", "set", "--auto-push")
        before = self.main()
        wts = {s: self.task(s, priority=p)
               for s, p in (("a", "P1"), ("b", "P2"), ("c", "P0"))}
        d = self.merge("a", "b", "c")
        self.assertEqual([m["slug"] for m in d["merged"]], ["c", "a", "b"])
        self.assertEqual(d["dropped"], [])
        self.assertEqual(d["tests"]["runs"], 1)
        self.assertEqual(d["head_before"], before)
        self.assertEqual(self.main(), d["head_after"])
        self.assertEqual(d["merged"][-1]["sha"], d["head_after"])
        # One --no-ff merge commit per task, same message as `pm merge`.
        subjects = git(self.repo, "log", "--first-parent", "--format=%s",
                       "%s..main" % before).splitlines()
        self.assertEqual(subjects, ["Merge pm/b: Task b", "Merge pm/a: Task a",
                                    "Merge pm/c: Task c"])
        for m in d["merged"]:
            self.assertEqual(git(self.repo, "rev-list", "--parents", "-n1",
                                 m["sha"]).count(" "), 2)
            t = self.show(m["slug"])
            self.assertEqual(t["status"], "done")
            self.assertEqual(t["notes"], "Merged into main (%s)"
                             % m["sha"][:7])
            self.assertFalse(os.path.exists(wts[m["slug"]]))
            self.assertNotIn("pm/" + m["slug"], self.branches())
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"),
                         "main")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "c.txt")))
        self.assert_no_train()
        # One push, of the final result.
        self.assertTrue(d["push"]["pushed"])
        self.assertEqual(git(bare, "rev-parse", "main"), d["head_after"])
        events = self.j(*self.G, "log", "--limit", "200")["events"]
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds.count("push"), 1)
        self.assertEqual(kinds.count("merge"), 3)
        self.assertEqual(kinds.count("merge_batch"), 1)
        # The finished runs stay finished; nothing reopened.
        self.assertTrue(all(m["run_closed"] is None for m in d["merged"]))

    def test_conflicting_branch_dropped(self):
        self.task("a", {"shared.txt": "from a\n"}, priority="P0")
        self.task("b", {"shared.txt": "from b\n"})
        self.task("c")
        d = self.merge("a", "b", "c")
        self.assertEqual([m["slug"] for m in d["merged"]], ["a", "c"])
        self.assertEqual(d["dropped"], [{"slug": "b", "branch": "pm/b",
                                         "reason": "conflict",
                                         "files": ["shared.txt"]}])
        self.assertEqual(d["tests"]["runs"], 1)
        self.assertIn("pm/b", self.branches())
        self.assertEqual(self.show("b")["status"], "in_progress")
        with open(os.path.join(self.repo, "shared.txt")) as f:
            self.assertEqual(f.read(), "from a\n")
        self.assert_no_train()
        code, out, err = self.run_pm(*self.G, "merge", "--ready")
        self.assertEqual(code, 1, err)
        self.assertIn("dropped b: conflicts in shared.txt", out)

    def test_test_breaking_branch_found_by_bisect(self):
        before = self.main()
        for s in "abcd":
            self.task(s, {"broken.txt" if s == "c" else s + ".txt": s})
        d = self.merge("a", "b", "c", "d")
        self.assertEqual([m["slug"] for m in d["merged"]], ["a", "b", "d"])
        [drop] = d["dropped"]
        self.assertEqual((drop["slug"], drop["reason"], drop["returncode"]),
                         ("c", "tests_failed", 1))
        self.assertIn("BROKEN: broken.txt is here", drop["output_tail"])
        # full run, prefixes 2 (pass) and 3 (fail), then a,b + d again.
        self.assertEqual(d["tests"]["runs"], 4)
        self.assertLessEqual(d["tests"]["runs"], d["tests"]["max_runs"])
        self.assertFalse(d["tests"]["exhausted"])
        self.assertEqual(self.main(), d["head_after"])
        self.assertFalse(os.path.exists(os.path.join(self.repo,
                                                     "broken.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "d.txt")))
        subjects = git(self.repo, "log", "--first-parent", "--format=%s",
                       "%s..main" % before).splitlines()
        self.assertEqual(subjects, ["Merge pm/d: Task d", "Merge pm/b: Task b",
                                    "Merge pm/a: Task a"])
        self.assertEqual(self.show("c")["status"], "in_progress")
        self.assertIn("pm/c", self.branches())
        self.assert_no_train()

    def test_text_output_reports_runs_and_offender(self):
        self.task("a")
        self.task("b", {"broken.txt": "x"})
        out = self.ok(*self.G, "merge", "a", "b")
        self.assertIn("1 merged, 1 dropped", out)
        self.assertIn("run(s) of at most", out)
        self.assertIn("dropped b: tests failed (rc 1)", out)
        self.assertIn("BROKEN", out)

    def test_budget_exhausted_lands_nothing_untested(self):
        before = self.main()
        self.task("a")
        self.task("b", {"broken.txt": "x"})
        d = self.merge("a", "b", "--max-test-runs", "1", rc=1)
        self.assertEqual(d["merged"], [])
        self.assertEqual([x["reason"] for x in d["dropped"]],
                         ["untested", "untested"])
        self.assertTrue(d["tests"]["exhausted"])
        self.assertEqual(d["tests"]["runs"], 1)
        self.assertEqual(self.main(), before)
        self.assert_no_train()

    def test_dirty_main_checkout_refused(self):
        self.task("a")
        self.task("b")
        with open(os.path.join(self.repo, "shared.txt"), "w") as f:
            f.write("user edit\n")
        before = self.state()
        out, err = self.pm_fail("--json", *self.G, "merge", "a", "b")
        self.assertIn("uncommitted changes", json.loads(out)["error"])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.show("a")["status"], "in_progress")
        self.assert_no_train()

    def test_not_on_base_refused(self):
        self.task("a")
        self.task("b")
        git(self.repo, "checkout", "-q", "-b", "elsewhere")
        out, err = self.pm_fail(*self.G, "merge", "a", "b")
        self.assertIn("not main", err)
        self.assert_no_train()

    def test_held_task_refused_unless_force(self):
        self.task("a")
        self.task("b")
        self.ok(*self.G, "task", "move", "b", "review", "--owner", "you")
        before = self.state()
        out, err = self.pm_fail("--json", *self.G, "merge", "a", "b")
        self.assertIn("task b is owned by you", json.loads(out)["error"])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.show("a")["status"], "in_progress")
        d = self.merge("a", "b", "--force")
        self.assertEqual(sorted(m["slug"] for m in d["merged"]), ["a", "b"])

    def test_lock_contention_fails_fast(self):
        self.task("a")
        self.task("b")
        before = self.state()
        with merge_train.merge_lock("proj", ["main"]):
            out, err = self.pm_fail("--json", *self.G, "merge", "a", "b")
            self.assertIn("another `pm merge` into main is running for "
                          "project proj", json.loads(out)["error"])
            out, err = self.pm_fail(*self.G, "merge", "a")
            self.assertIn("another `pm merge` into main is running", err)
            self.assertIn("--wait", err)
        # --prepare writes task branches only: the base's lock doesn't
        # stop it, the task branch's does.
        with merge_train.merge_lock("proj", [], branches=["pm/a"]):
            out, err = self.pm_fail(*self.G, "merge", "--prepare", "a")
            self.assertIn("another `pm merge` into pm/a is running", err)
        self.assertEqual(self.state(), before)
        d = self.merge("a", "b")
        self.assertEqual(len(d["merged"]), 2)

    def test_base_moved_during_tests_leaves_checkout_alone(self):
        self.task("a")
        self.task("b")
        real = gitops._run_cmd

        def sneaky(cwd, cmd, timeout=900, start=None):
            commit(self.repo, "user.txt", "user\n", "user commit")
            return real(cwd, cmd, timeout, start)

        with mock.patch.object(gitops, "_run_cmd", side_effect=sneaky):
            out, err = self.pm_fail(*self.G, "merge", "a", "b")
        self.assertIn("moved", err)
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"),
                         "user commit")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.show("a")["status"], "in_progress")
        self.assertIn("pm/a", self.branches())
        self.assert_no_train()

    def test_git_error_cleans_up(self):
        self.task("a")
        self.task("b")
        before = self.state()
        with mock.patch.object(gitops, "_run_cmd",
                               side_effect=gitops.GitError(["x"], 1, "boom")):
            out, err = self.pm_fail(*self.G, "merge", "a", "b")
        self.assertIn("boom", err)
        self.assertEqual(self.state(), before)
        self.assert_no_train()

    def test_missing_branch_and_no_commits_dropped(self):
        self.task("a")
        self.ok(*self.G, "task", "add", "nob", "No branch")
        self.ok(*self.G, "task", "move", "nob", "in_progress",
                "--branch", "pm/nob")
        self.task("empty", files={})
        d = self.merge("a", "nob", "empty")
        self.assertEqual([m["slug"] for m in d["merged"]], ["a"])
        self.assertEqual({x["slug"]: x["reason"] for x in d["dropped"]},
                         {"nob": "no_branch", "empty": "no_commits"})

    def test_nothing_merged_exits_1(self):
        self.task("a", {"broken.txt": "x"})
        self.task("b", {"shared.txt": "b\n", "broken.txt": "y"})
        before = self.main()
        d = self.merge("a", "b", rc=1)
        self.assertEqual(d["merged"], [])
        self.assertEqual(self.main(), before)

    def test_into_takes_one_task(self):
        out, err = self.pm_fail(*self.G, "merge", "a", "b", "--into",
                                "squad/x")
        self.assertIn("--into takes a single task", err)

    def test_no_slug_is_an_error(self):
        out, err = self.pm_fail(*self.G, "merge")
        self.assertIn("--ready", err)


class SingleSlugTest(TrainTestCase):
    def test_single_slug_unchanged(self):
        self.task("a")
        d = self.merge("a")
        self.assertEqual(set(d), {"project", "slug", "branch", "base",
                                  "merge_sha", "tests", "worktree_removed",
                                  "branch_deleted", "warnings", "push",
                                  "run_closed", "board", "kb_reminder"})
        self.assertIsNone(d["board"])  # no board server for a temp DB
        self.assertEqual(self.main(), d["merge_sha"])
        # The merge itself happened in the main checkout, as before.
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"),
                         "Merge pm/a: Task a")
        self.assertNotIn("merge_batch", [
            e["kind"] for e in self.j(*self.G, "log")["events"]])


class ReadyTest(TrainTestCase):
    def test_ready_selection(self):
        self.ok(*self.G, "sprint", "add", "s1")
        self.ok(*self.G, "sprint", "add", "s2")
        self.ok(*self.G, "sprint", "start", "s1")
        S1, S2 = ("--sprint", "s1"), ("--sprint", "s2")
        self.task("ok1", extra=S1)
        self.task("ok2", priority="P0", extra=S1)
        self.task("review", extra=S1)
        self.ok(*self.G, "task", "move", "review", "review")
        self.task("open", run="open", extra=S1)
        self.task("failed", run="failed", extra=S1)
        self.task("norun", run=None, extra=S1)
        self.task("held", extra=S1)
        self.ok(*self.G, "task", "move", "held", "review", "--owner", "you")
        self.task("later", extra=S2)
        self.ok(*self.G, "squad", "add", "api", "--scope", "src/**")
        self.task("squadded", extra=S1 + ("--squad", "api"))
        self.task("empty", files={}, extra=S1)
        d = self.merge("--ready")
        self.assertEqual(d["mode"], "ready")
        self.assertEqual(d["candidates"], ["ok2", "ok1", "review"])
        self.assertEqual([m["slug"] for m in d["merged"]],
                         ["ok2", "ok1", "review"])
        # Nothing left: exit 1, "nothing to merge".
        code, out, err = self.run_pm(*self.G, "merge", "--ready")
        self.assertEqual(code, 1)
        self.assertIn("nothing to merge", out)

    def test_ready_and_slugs_exclusive(self):
        self.task("a")
        out, err = self.pm_fail(*self.G, "merge", "a", "--ready")
        self.assertIn("not both", err)


class PrepareTest(TrainTestCase):
    def test_prepare_clean_conflict_failing_dirty(self):
        wt_clean = self.task("clean")
        wt_conf = self.task("conf", {"shared.txt": "from conf\n"})
        wt_fail = self.task("fail", {"broken.txt": "x"})
        wt_dirty = self.task("dirty")
        wt_gone = self.task("gone")
        git(self.repo, "worktree", "remove", wt_gone)
        with open(os.path.join(wt_dirty, "dirty.txt"), "w") as f:
            f.write("uncommitted\n")
        commit(self.repo, "shared.txt", "main moved\n", "main moves")
        main_before = self.state()
        tips = {s: git(self.repo, "rev-parse", "pm/" + s)
                for s in ("clean", "conf", "fail", "dirty", "gone")}
        d = self.merge("--prepare", "clean", "conf", "fail", "dirty", "gone",
                       "--jobs", "3")
        by = {t["slug"]: t for t in d["tasks"]}
        self.assertEqual({s: t["status"] for s, t in by.items()},
                         {"clean": "clean", "conf": "conflict",
                          "fail": "tests_failed", "dirty": "dirty",
                          "gone": "clean"})
        self.assertEqual(by["conf"]["files"], ["shared.txt"])
        self.assertIn("BROKEN", by["fail"]["output_tail"])
        self.assertEqual(by["dirty"]["files"], ["dirty.txt"])
        # Main checkout untouched.
        self.assertEqual(self.state(), main_before)
        # Clean branches now contain main, with git's usual message.
        for s in ("clean", "gone"):
            self.assertTrue(by[s]["merged_base"])
            self.assertEqual(git(self.repo, "rev-parse", "pm/" + s),
                             by[s]["sha"])
            git(self.repo, "merge-base", "--is-ancestor", "main", "pm/" + s)
            self.assertEqual(git(self.repo, "log", "-1", "--format=%s",
                                 "pm/" + s),
                             "Merge branch 'main' into pm/" + s)
        self.assertEqual(git(wt_clean, "status", "--porcelain"), "")
        # The others are exactly as they were, with no merge in progress.
        for s, wt in (("conf", wt_conf), ("fail", wt_fail),
                      ("dirty", wt_dirty)):
            self.assertEqual(git(self.repo, "rev-parse", "pm/" + s), tips[s])
            self.assertNotEqual(gitops._git(wt, ["rev-parse", "-q",
                                                 "--verify", "MERGE_HEAD"],
                                            check=False).returncode, 0)
        self.assertEqual(git(wt_conf, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(wt_gone))
        self.assertFalse([w for w in self.worktrees() if "pm-prepare-" in w])
        kinds = [e["kind"] for e in self.j(*self.G, "log")["events"]]
        self.assertEqual(kinds.count("merge_prepare"), 2)
        # Prepared branches then land in one batch.
        b = self.merge("clean", "gone")
        self.assertEqual(len(b["merged"]), 2)

    def test_prepare_up_to_date_and_none_clean(self):
        self.task("a")
        d = self.merge("--prepare", "a")
        [t] = d["tasks"]
        self.assertEqual(t["status"], "clean")
        self.assertFalse(t["merged_base"])
        self.task("bad", {"broken.txt": "x"})
        d = self.merge("--prepare", "bad", rc=1)
        self.assertEqual(d["tasks"][0]["status"], "tests_failed")
