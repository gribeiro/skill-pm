import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from pmtool import gitops
from pmtool.gitops import GitError


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True).stdout.strip()


def write(repo, name, text):
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def commit(repo, name, text, msg=None):
    write(repo, name, text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", msg or ("edit " + name))
    return git(repo, "rev-parse", "HEAD")


def init_repo(path, branch="main"):
    os.makedirs(path, exist_ok=True)
    git(path, "init", "-q", "-b", branch)
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.com")
    git(path, "config", "commit.gpgsign", "false")
    return path


def worktree_paths(repo):
    out = git(repo, "worktree", "list", "--porcelain")
    return [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("worktree ")]


def snapshot(repo):
    """HEAD, index tree, all refs and status — for 'nothing changed' checks."""
    return {
        "head": git(repo, "rev-parse", "HEAD"),
        "symref": git(repo, "symbolic-ref", "HEAD"),
        "index": git(repo, "write-tree"),
        "refs": git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
        "status": git(repo, "status", "--porcelain"),
        "worktrees": worktree_paths(repo),
    }


class GitTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # realpath: macOS /var -> /private/var, git reports the resolved path.
        self.tmp = os.path.realpath(self._tmp.name)
        # Isolate from the user's global/system git config.
        env = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        })
        env.start()
        self.addCleanup(env.stop)

    def make_repo(self, name="repo", branch="main"):
        return init_repo(os.path.join(self.tmp, name), branch)


class BasicsTest(GitTestCase):
    def test_non_repo_path(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.assertIsNone(gitops.repo_root(plain))
        self.assertIsNone(gitops.repo_root(os.path.join(self.tmp, "missing")))
        with self.assertRaises(GitError) as cm:
            gitops.run_git(plain, "status")
        self.assertIn("not a git repository", str(cm.exception).lower())
        with self.assertRaises(GitError):
            gitops.orient(plain)

    def test_run_git_check_false(self):
        repo = self.make_repo()
        self.assertEqual(gitops.run_git(repo, "rev-parse", "--verify", "nope",
                                        check=False), "")

    def test_repo_root_from_subdir(self):
        repo = self.make_repo()
        sub = os.path.join(repo, "a", "b")
        os.makedirs(sub)
        self.assertEqual(gitops.repo_root(sub), repo)

    def test_no_commits(self):
        repo = self.make_repo()
        self.assertFalse(gitops.has_commits(repo))
        self.assertFalse(gitops.branch_exists(repo, "main"))
        self.assertEqual(gitops.default_branch(repo), "main")
        o = gitops.orient(repo)
        self.assertEqual(o["root"], repo)
        self.assertFalse(o["has_commits"])
        self.assertEqual(o["current_branch"], "main")
        self.assertEqual(o["pm_branches"], [])
        self.assertEqual(o["dirty"], [])

    def test_has_commits(self):
        repo = self.make_repo()
        commit(repo, "a.txt", "a\n")
        self.assertTrue(gitops.has_commits(repo))
        self.assertTrue(gitops.branch_exists(repo, "main"))
        self.assertFalse(gitops.branch_exists(repo, "nope"))


class DefaultBranchTest(GitTestCase):
    def test_main(self):
        repo = self.make_repo(branch="main")
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "feature")
        self.assertEqual(gitops.default_branch(repo), "main")

    def test_master(self):
        repo = self.make_repo(branch="master")
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "feature")
        self.assertEqual(gitops.default_branch(repo), "master")

    def test_current_branch_fallback(self):
        repo = self.make_repo(branch="trunk")
        commit(repo, "a.txt", "a\n")
        self.assertEqual(gitops.default_branch(repo), "trunk")

    def test_origin_head(self):
        upstream = self.make_repo("upstream", branch="develop")
        commit(upstream, "a.txt", "a\n")
        clone = os.path.join(self.tmp, "clone")
        subprocess.run(["git", "clone", "-q", upstream, clone], check=True)
        git(clone, "branch", "main")  # a local main must not win over origin/HEAD
        self.assertEqual(gitops.default_branch(clone), "develop")


class OrientTest(GitTestCase):
    def test_dirty_listing(self):
        repo = self.make_repo()
        commit(repo, "tracked.txt", "a\n")
        write(repo, "tracked.txt", "changed\n")
        write(repo, "new.txt", "new\n")
        o = gitops.orient(repo)
        self.assertIn(" M tracked.txt", o["dirty"])
        self.assertIn("?? new.txt", o["dirty"])
        self.assertEqual(len(o["dirty"]), 2)

    def test_pm_branches_ahead_behind(self):
        repo = self.make_repo()
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "pm/one")
        commit(repo, "one1.txt", "1\n")
        one_sha = commit(repo, "one2.txt", "2\n")
        git(repo, "checkout", "-q", "main")
        git(repo, "branch", "pm/two")
        git(repo, "branch", "other")  # not a pm/* branch
        commit(repo, "main1.txt", "m\n")

        o = gitops.orient(repo)
        self.assertEqual(o["base"], "main")
        self.assertEqual(o["current_branch"], "main")
        self.assertTrue(o["has_commits"])
        self.assertEqual(o["dirty"], [])
        by_name = {b["name"]: b for b in o["pm_branches"]}
        self.assertEqual(sorted(by_name), ["pm/one", "pm/two"])
        self.assertEqual(by_name["pm/one"]["sha"], one_sha)
        self.assertEqual((by_name["pm/one"]["ahead"], by_name["pm/one"]["behind"]), (2, 1))
        self.assertEqual((by_name["pm/two"]["ahead"], by_name["pm/two"]["behind"]), (0, 1))

        self.assertEqual(gitops.branch_commits(repo, "main", "pm/one"), 2)
        self.assertEqual(gitops.branch_commits(repo, "main", "pm/two"), 0)
        self.assertEqual(gitops.changed_files(repo, "main", "pm/one"),
                         ["one1.txt", "one2.txt"])
        stat = gitops.diff_stat(repo, "main", "pm/one")
        self.assertIn("one1.txt", stat)
        self.assertIn("2 files changed", stat)


class MergeCheckTest(GitTestCase):
    def setUp(self):
        super().setUp()
        self.repo = repo = self.make_repo()
        commit(repo, "shared.txt", "line1\nline2\nline3\n")
        git(repo, "checkout", "-q", "-b", "pm/clean")
        commit(repo, "feature.txt", "feature\n")
        git(repo, "checkout", "-q", "main")
        git(repo, "checkout", "-q", "-b", "pm/conflict")
        commit(repo, "shared.txt", "line1\nBRANCH\nline3\n")
        git(repo, "checkout", "-q", "main")
        commit(repo, "shared.txt", "line1\nMAIN\nline3\n")
        commit(repo, "other.txt", "other\n")
        # Leave some staged and unstaged state around to prove it is untouched.
        write(repo, "other.txt", "staged change\n")
        git(repo, "add", "other.txt")
        write(repo, "untracked.txt", "u\n")

    def _check_both(self):
        before = snapshot(self.repo)
        clean = gitops.merge_check(self.repo, "main", "pm/clean")
        self.assertEqual(clean, {"clean": True, "conflicts": []})
        conflict = gitops.merge_check(self.repo, "main", "pm/conflict")
        self.assertFalse(conflict["clean"])
        self.assertEqual(conflict["conflicts"], ["shared.txt"])
        self.assertEqual(snapshot(self.repo), before)

    def test_merge_tree(self):
        self._check_both()

    def test_worktree_fallback(self):
        with mock.patch.object(gitops, "_git_version", return_value=(2, 30, 0)):
            self._check_both()

    def test_bad_ref(self):
        with self.assertRaises(GitError):
            gitops.merge_check(self.repo, "main", "pm/does-not-exist")


class RunTestsTest(GitTestCase):
    def setUp(self):
        super().setUp()
        self.repo = repo = self.make_repo()
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "pm/feat")
        commit(repo, "marker.txt", "on-branch\n")
        git(repo, "checkout", "-q", "main")
        self.wt_before = worktree_paths(repo)

    def assertNoLeftoverWorktrees(self):
        self.assertEqual(worktree_paths(self.repo), self.wt_before)
        self.assertEqual(len(self.wt_before), 1)

    def test_pass(self):
        res = gitops.run_tests_in_worktree(
            self.repo, "pm/feat", "cat marker.txt; echo err >&2; exit 0")
        self.assertEqual(res["returncode"], 0)
        self.assertIn("on-branch", res["output"])
        self.assertIn("err", res["output"])
        self.assertIsInstance(res["seconds"], float)
        self.assertNoLeftoverWorktrees()
        self.assertEqual(git(self.repo, "symbolic-ref", "--short", "HEAD"), "main")

    def test_fail(self):
        res = gitops.run_tests_in_worktree(self.repo, "pm/feat", "echo boom; exit 3")
        self.assertEqual(res["returncode"], 3)
        self.assertIn("boom", res["output"])
        self.assertNoLeftoverWorktrees()

    def test_timeout(self):
        res = gitops.run_tests_in_worktree(
            self.repo, "pm/feat", "echo started; sleep 30 & sleep 30", timeout=1)
        self.assertEqual(res["returncode"], -1)
        self.assertIn("timed out", res["output"])
        self.assertIn("started", res["output"])
        self.assertLess(res["seconds"], 15)
        self.assertNoLeftoverWorktrees()

    def test_output_truncated(self):
        res = gitops.run_tests_in_worktree(
            self.repo, "pm/feat",
            "python3 -c \"print('x' * 30000, end=''); print('END', end='')\"")
        self.assertEqual(len(res["output"]), 20000)
        self.assertTrue(res["output"].endswith("END"))
        self.assertNoLeftoverWorktrees()

    def test_cleanup_on_exception(self):
        # Replace only the Popen gitops uses for the test command; the git
        # calls (subprocess.run) keep working so cleanup can run.
        fake = types.SimpleNamespace(**vars(subprocess))
        fake.Popen = mock.Mock(side_effect=OSError("nope"))
        with mock.patch.object(gitops, "subprocess", fake):
            with self.assertRaises(OSError):
                gitops.run_tests_in_worktree(self.repo, "pm/feat", "true")
        self.assertNoLeftoverWorktrees()

    def test_bad_branch(self):
        with self.assertRaises(GitError):
            gitops.run_tests_in_worktree(self.repo, "pm/missing", "true")
        self.assertNoLeftoverWorktrees()


class RunTestsOnMergeTest(GitTestCase):
    def setUp(self):
        super().setUp()
        self.repo = repo = self.make_repo()
        commit(repo, "lib.txt", "v1\n")

    def branch(self, name, files):
        git(self.repo, "checkout", "-q", "-b", name)
        for f, text in files.items():
            commit(self.repo, f, text)
        git(self.repo, "checkout", "-q", "main")

    def assertUnchanged(self, before):
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(len(before["worktrees"]), 1)

    def test_branch_older_than_test_command_passes_on_merge(self):
        # Branch cut before main gained its test script.
        self.branch("pm/feat", {"feat.txt": "f\n"})
        commit(self.repo, "scripts/check.sh", "test -f feat.txt\n")
        before = snapshot(self.repo)
        cmd = "sh scripts/check.sh"
        alone = gitops.run_tests_in_worktree(self.repo, "pm/feat", cmd)
        self.assertNotEqual(alone["returncode"], 0)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat", cmd)
        self.assertEqual(res["returncode"], 0, res["output"])
        self.assertEqual(res["target"], "merge")
        self.assertNotIn("note", res)
        self.assertIsInstance(res["seconds"], float)
        self.assertUnchanged(before)

    def test_passes_alone_but_breaks_combined(self):
        # Branch relies on lib.txt saying v1; main has since changed it.
        self.branch("pm/feat", {"check.sh": "grep -q v1 lib.txt\n"})
        commit(self.repo, "lib.txt", "v2\n")
        before = snapshot(self.repo)
        alone = gitops.run_tests_in_worktree(self.repo, "pm/feat",
                                             "sh check.sh")
        self.assertEqual(alone["returncode"], 0)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat",
                                        "sh check.sh")
        self.assertNotEqual(res["returncode"], 0)
        self.assertEqual(res["target"], "merge")
        self.assertUnchanged(before)

    def test_conflict_falls_back_to_branch(self):
        self.branch("pm/feat", {"lib.txt": "branch\n"})
        commit(self.repo, "lib.txt", "main\n")
        before = snapshot(self.repo)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat",
                                        "cat lib.txt; git status --porcelain")
        self.assertEqual(res["returncode"], 0)
        self.assertEqual(res["target"], "branch")
        self.assertIn("conflicts in: lib.txt", res["note"])
        self.assertIn("branch alone", res["note"])
        self.assertEqual(res["output"].strip(), "branch")  # clean checkout
        self.assertUnchanged(before)

    def test_cleanup_on_failure_timeout_and_exception(self):
        self.branch("pm/feat", {"f.txt": "f\n"})
        before = snapshot(self.repo)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat", "exit 4")
        self.assertEqual(res["returncode"], 4)
        self.assertUnchanged(before)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat",
                                        "sleep 30", timeout=1)
        self.assertEqual(res["returncode"], -1)
        self.assertIn("timed out", res["output"])
        self.assertUnchanged(before)
        fake = types.SimpleNamespace(**vars(subprocess))
        fake.Popen = mock.Mock(side_effect=OSError("nope"))
        with mock.patch.object(gitops, "subprocess", fake):
            with self.assertRaises(OSError):
                gitops.run_tests_on_merge(self.repo, "main", "pm/feat", "true")
        self.assertUnchanged(before)
        with self.assertRaises(GitError):
            gitops.run_tests_on_merge(self.repo, "main", "pm/missing", "true")
        self.assertUnchanged(before)

    def test_dirty_main_checkout_untouched(self):
        self.branch("pm/feat", {"f.txt": "f\n"})
        write(self.repo, "lib.txt", "local edit\n")
        write(self.repo, "untracked.txt", "u\n")
        before = snapshot(self.repo)
        res = gitops.run_tests_on_merge(self.repo, "main", "pm/feat",
                                        "cat lib.txt; test -f f.txt")
        self.assertEqual(res["returncode"], 0)
        self.assertIn("v1", res["output"])
        self.assertUnchanged(before)
        with open(os.path.join(self.repo, "lib.txt")) as f:
            self.assertEqual(f.read(), "local edit\n")


class WorktreeListTest(GitTestCase):
    def test_list_and_dirty(self):
        repo = self.make_repo()
        commit(repo, "a.txt", "a\n", "init")
        wt = os.path.join(self.tmp, "wt-feature")
        det = os.path.join(self.tmp, "wt-detached")
        git(repo, "worktree", "add", "-q", "-b", "pm/feature", wt)
        git(repo, "worktree", "add", "-q", "--detach", det)
        git(repo, "worktree", "lock", det)
        gone = os.path.join(self.tmp, "wt-gone")
        git(repo, "worktree", "add", "-q", "-b", "pm/gone", gone)
        import shutil
        shutil.rmtree(gone)

        wts = gitops.list_worktrees(repo)
        by = {w["path"]: w for w in wts}
        self.assertEqual(wts[0]["path"], repo)
        self.assertEqual(wts[0]["branch"], "main")
        self.assertEqual(by[wt]["branch"], "pm/feature")
        self.assertFalse(by[wt]["detached"])
        self.assertEqual(by[wt]["head"], git(repo, "rev-parse", "HEAD"))
        self.assertIsNone(by[det]["branch"])
        self.assertTrue(by[det]["detached"])
        self.assertTrue(by[det]["locked"])
        self.assertFalse(by[wt]["locked"])
        self.assertTrue(by[gone]["prunable"])
        self.assertFalse(by[wt]["prunable"])

        self.assertFalse(gitops.worktree_dirty(wt))
        write(wt, "new.txt", "x")
        self.assertTrue(gitops.worktree_dirty(wt))
        os.remove(os.path.join(wt, "new.txt"))
        write(wt, "a.txt", "changed")
        self.assertTrue(gitops.worktree_dirty(wt))


class ReviewTest(GitTestCase):
    def test_review(self):
        repo = self.make_repo()
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "pm/feat")
        commit(repo, "b.txt", "b\n", msg="add b")
        git(repo, "checkout", "-q", "main")
        wt_before = worktree_paths(repo)

        r = gitops.review(repo, "main", "pm/feat")
        self.assertEqual(r["branch"], "pm/feat")
        self.assertEqual(r["base"], "main")
        self.assertEqual(r["commits"], 1)
        self.assertEqual(len(r["log"]), 1)
        self.assertTrue(r["log"][0].endswith("add b"))
        self.assertEqual(r["files"], ["b.txt"])
        self.assertIn("b.txt", r["diff_stat"])
        self.assertEqual(r["merge"], {"clean": True, "conflicts": []})
        self.assertIsNone(r["tests"])

        r = gitops.review(repo, "main", "pm/feat", test_cmd="test -f b.txt")
        self.assertEqual(r["tests"]["returncode"], 0)
        self.assertEqual(r["tests"]["target"], "merge")
        self.assertEqual(worktree_paths(repo), wt_before)

    def test_review_test_target(self):
        repo = self.make_repo()
        commit(repo, "a.txt", "a\n")
        git(repo, "checkout", "-q", "-b", "pm/feat")
        commit(repo, "b.txt", "b\n")
        git(repo, "checkout", "-q", "main")
        commit(repo, "check.sh", "test -f b.txt\n")
        before = snapshot(repo)
        r = gitops.review(repo, "main", "pm/feat", test_cmd="sh check.sh")
        self.assertEqual(r["tests"]["target"], "merge")
        self.assertEqual(r["tests"]["returncode"], 0)
        r = gitops.review(repo, "main", "pm/feat", test_cmd="sh check.sh",
                          test_target="branch")
        self.assertEqual(r["tests"]["target"], "branch")
        self.assertNotEqual(r["tests"]["returncode"], 0)
        self.assertEqual(snapshot(repo), before)
        with self.assertRaises(ValueError):
            gitops.review(repo, "main", "pm/feat", test_cmd="true",
                          test_target="bogus")


class MergeBranchTest(GitTestCase):
    def setUp(self):
        super().setUp()
        self.repo = repo = self.make_repo()
        commit(repo, "shared.txt", "line1\nline2\nline3\n")

    def branch(self, name, files, worktree=False):
        """Create ``name`` from main with ``files`` committed."""
        if worktree:
            wt = os.path.join(self.tmp, "wt-" + name.replace("/", "-"))
            git(self.repo, "worktree", "add", "-q", wt, "-b", name, "main")
            for f, text in files.items():
                commit(wt, f, text)
            return wt
        git(self.repo, "checkout", "-q", "-b", name)
        for f, text in files.items():
            commit(self.repo, f, text)
        git(self.repo, "checkout", "-q", "main")
        return None

    def test_success_removes_worktree_and_branch(self):
        wt = self.branch("pm/feat", {"feat.txt": "f\n"}, worktree=True)
        self.assertEqual(os.path.realpath(
            gitops.worktree_for_branch(self.repo, "pm/feat")),
            os.path.realpath(wt))
        self.assertIsNone(gitops.worktree_for_branch(self.repo, "pm/none"))
        before = git(self.repo, "rev-parse", "HEAD")
        r = gitops.merge_branch(self.repo, "main", "pm/feat",
                                test_cmd="test -f feat.txt",
                                message="Merge pm/feat: Feature")
        self.assertEqual(r["head_before"], before)
        self.assertEqual(r["merge_sha"], git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"),
                         "Merge pm/feat: Feature")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^1"), before)
        self.assertEqual(r["tests"]["returncode"], 0)
        self.assertTrue(r["worktree_removed"])
        self.assertTrue(r["branch_deleted"])
        self.assertFalse(os.path.exists(wt))
        self.assertFalse(gitops.branch_exists(self.repo, "pm/feat"))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "feat.txt")))

    def test_dirty_checkout_refused(self):
        self.branch("pm/feat", {"feat.txt": "f\n"})
        write(self.repo, "shared.txt", "local edit\n")
        before = snapshot(self.repo)
        with self.assertRaises(gitops.MergeError) as cm:
            gitops.merge_branch(self.repo, "main", "pm/feat")
        self.assertIn("uncommitted", str(cm.exception))
        self.assertEqual(snapshot(self.repo), before)

    def test_not_on_base_refused(self):
        self.branch("pm/feat", {"feat.txt": "f\n"})
        git(self.repo, "checkout", "-q", "-b", "other")
        with self.assertRaises(gitops.MergeError) as cm:
            gitops.merge_branch(self.repo, "main", "pm/feat")
        self.assertIn("not main", str(cm.exception))
        self.assertTrue(gitops.branch_exists(self.repo, "pm/feat"))

    def test_conflict_refused(self):
        self.branch("pm/feat", {"shared.txt": "line1\nBRANCH\nline3\n"})
        commit(self.repo, "shared.txt", "line1\nMAIN\nline3\n")
        before = snapshot(self.repo)
        with self.assertRaises(gitops.MergeError) as cm:
            gitops.merge_branch(self.repo, "main", "pm/feat")
        self.assertIn("shared.txt", str(cm.exception))
        self.assertEqual(cm.exception.info["conflicts"], ["shared.txt"])
        self.assertEqual(snapshot(self.repo), before)

    def test_failing_tests_roll_back(self):
        wt = self.branch("pm/feat", {"feat.txt": "f\n"}, worktree=True)
        before = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(gitops.MergeError) as cm:
            gitops.merge_branch(self.repo, "main", "pm/feat",
                                test_cmd="echo boom-output; exit 3")
        self.assertIn("boom-output", str(cm.exception))
        self.assertIn("rc 3", str(cm.exception))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertTrue(gitops.branch_exists(self.repo, "pm/feat"))
        self.assertTrue(os.path.isdir(wt))

    def test_from_linked_worktree_uses_main_checkout(self):
        wt = self.branch("pm/feat", {"feat.txt": "f\n"}, worktree=True)
        r = gitops.merge_branch(wt, "main", "pm/feat")
        self.assertEqual(r["repo"], self.repo)
        self.assertIsNone(r["tests"])
        self.assertTrue(os.path.exists(os.path.join(self.repo, "feat.txt")))

    def test_no_commits_or_missing_branch(self):
        git(self.repo, "branch", "pm/empty")
        with self.assertRaises(gitops.MergeError):
            gitops.merge_branch(self.repo, "main", "pm/empty")
        with self.assertRaises(gitops.MergeError):
            gitops.merge_branch(self.repo, "main", "pm/ghost")

if __name__ == "__main__":
    unittest.main()
