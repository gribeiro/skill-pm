import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import repo_template
from pmtool import cli, db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True).stdout.strip()


def commit(repo, name, text, msg=None):
    with open(os.path.join(repo, name), "w") as f:
        f.write(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", msg or ("edit " + name))


def init_repo(path, branch="main"):
    # git init + test user, copied from a repo made once per process.
    return repo_template.init_repo(path, branch)


class CLITestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = mock.patch.dict(os.environ, {
            "PM_DB": self.dbfile,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        })
        env.start()
        self.addCleanup(env.stop)
        # A non-repo cwd so auto-detection never picks up this checkout.
        self.plain = os.path.join(self.tmp, "plain")
        os.makedirs(self.plain)
        self._cwd = os.getcwd()
        os.chdir(self.plain)
        self.addCleanup(os.chdir, self._cwd)

    def run_pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        rc, out, err = self.run_pm(*argv)
        self.assertEqual(rc, 0, "pm %s failed: %s" % (argv, err))
        return out

    def j(self, *argv):
        return json.loads(self.ok("--json", *argv))

    def pm_fail(self, *argv):
        rc, out, err = self.run_pm(*argv)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return out, err

    def make_repo(self, name="repo"):
        # = init_repo + commit(repo, "README", "hi\n", "init"), copied
        return repo_template.init_repo_committed(
            os.path.join(self.tmp, name), "README", "hi\n", "init")


class ProjectTest(CLITestCase):
    def test_set_show_list(self):
        p = self.j("-p", "demo", "project", "set", "--goal", "ship",
                   "--base", "main", "--test-cmd", "make test",
                   "--conventions", "pep8", "--prefers-pr")
        self.assertEqual(p["name"], "demo")
        self.assertEqual(p["goal"], "ship")
        self.assertEqual(p["test_cmd"], "make test")
        self.assertIs(p["prefers_pr"], True)
        p = self.j("-p", "demo", "project", "set", "--no-prefers-pr")
        self.assertIs(p["prefers_pr"], False)
        self.assertEqual(p["goal"], "ship")
        self.assertEqual(self.j("-p", "demo", "project", "show")["base"],
                         "main")
        self.j("-p", "other", "project", "set")
        names = [x["name"] for x in self.j("project", "list")["projects"]]
        self.assertEqual(names, ["demo", "other"])
        self.assertIn("project: demo", self.ok("-p", "demo", "project",
                                               "show"))

    def test_show_missing_project(self):
        out, err = self.pm_fail("--json", "-p", "nope", "project", "show")
        self.assertIn("unknown project", json.loads(out)["error"])

    def test_global_options_after_subcommand(self):
        p = self.j("project", "set", "-p", "late", "--goal", "g")
        self.assertEqual(p["name"], "late")
        out = self.ok("project", "show", "--project", "late", "--json")
        self.assertEqual(json.loads(out)["goal"], "g")


class DetectionTest(CLITestCase):
    def test_no_project_errors(self):
        # A plain folder gives its name; the home folder gives none.
        with mock.patch.dict(os.environ, {"HOME": self.plain}):
            out, err = self.pm_fail("task", "list")
            self.assertIn("no project", err)
            out, err = self.pm_fail("--json", "status")
            self.assertIn("no project", json.loads(out)["error"])

    def test_detect_from_repo_dir(self):
        repo = self.make_repo("My Repo!")
        sub = os.path.join(repo, "sub")
        os.makedirs(sub)
        os.chdir(sub)
        t = self.j("task", "add", "x", "Do X")
        self.assertEqual(t["project"], "myrepo")
        self.assertEqual(t["id"], "myrepo--x")

    def test_detect_from_linked_worktree(self):
        repo = self.make_repo("claude-pm")
        wt = os.path.join(self.tmp, "wts", "cli-tasks")
        git(repo, "worktree", "add", "-q", "-b", "pm/cli-tasks", wt)
        os.chdir(wt)
        self.assertEqual(self.j("status")["project"], "claude-pm")

    def test_repo_option_used_for_detection(self):
        repo = self.make_repo("Proj.X")
        self.assertEqual(self.j("--repo", repo, "status")["project"],
                         "proj.x")

    def test_clean_project_name(self):
        self.assertEqual(cli.clean_project_name("A b_C-1.2"), "ab_c-1.2")
        self.assertIsNone(cli.clean_project_name("!!!"))


class TaskTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")

    def test_add_autocreates_project_and_shape(self):
        t = self.j(*self.P, "task", "add", "core-db", "Core DB",
                   "--detail", "sqlite", "--priority", "P0",
                   "--owner", "worker")
        for k in ("id", "project", "slug", "title", "detail", "status",
                  "priority", "owner", "branch", "notes", "created",
                  "updated", "depends_on"):
            self.assertIn(k, t)
        self.assertEqual(t["status"], "backlog")
        self.assertEqual(t["priority"], "P0")
        self.assertEqual(t["depends_on"], [])
        self.assertIsNotNone(self.j(*self.P, "project", "show"))

    def test_add_deps(self):
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B")
        t = self.j(*self.P, "task", "add", "c", "C", "--dep", "a",
                   "--dep", "b")
        self.assertEqual(t["depends_on"], ["a", "b"])
        t = self.j(*self.P, "task", "add", "d", "D", "--dep", "a,b")
        self.assertEqual(t["depends_on"], ["a", "b"])
        out, err = self.pm_fail(*self.P, "task", "add", "e", "E", "--dep", "zz")
        self.assertIn("unknown dependency", err)

    def test_add_errors(self):
        self.ok(*self.P, "task", "add", "a", "A")
        out, err = self.pm_fail("--json", *self.P, "task", "add", "a", "A")
        self.assertIn("already exists", json.loads(out)["error"])
        self.pm_fail(*self.P, "task", "add", "b", "B", "--priority", "P9")
        self.pm_fail(*self.P, "task", "add", "!!!", "B")

    def test_list_and_filter(self):
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B", "--priority", "P0")
        self.ok(*self.P, "task", "move", "a", "in_progress")
        d = self.j(*self.P, "task", "list")
        self.assertEqual(d["project"], "demo")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["b", "a"])
        d = self.j(*self.P, "task", "list", "--status", "in_progress")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["a"])
        self.assertIn("[P0] b", self.ok(*self.P, "task", "list"))
        self.pm_fail(*self.P, "task", "list", "--status", "nope")

    def test_list_unknown_project(self):
        self.pm_fail("-p", "ghost", "task", "list")

    def test_show_includes_events(self):
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "move", "a", "in_progress", "--note", "go")
        t = self.j(*self.P, "task", "show", "a")
        self.assertEqual(t["slug"], "a")
        kinds = [e["kind"] for e in t["events"]]
        self.assertEqual(kinds, ["note", "status", "task_add"])
        self.assertEqual(t["events"][0]["data"]["text"], "go")
        self.assertIn("events:", self.ok(*self.P, "task", "show", "a"))
        out, err = self.pm_fail("--json", *self.P, "task", "show", "zz")
        self.assertEqual(json.loads(out), {"error": "no task 'zz' in project 'demo'"})

    def test_move(self):
        self.ok(*self.P, "task", "add", "a", "A")
        t = self.j(*self.P, "task", "move", "a", "in_progress",
                   "--owner", "worker", "--branch", "pm/a")
        self.assertEqual((t["status"], t["owner"], t["branch"]),
                         ("in_progress", "worker", "pm/a"))
        self.pm_fail(*self.P, "task", "move", "a", "nope")
        self.pm_fail(*self.P, "task", "move", "zz", "done")

    def test_update(self):
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B")
        t = self.j(*self.P, "task", "update", "b", "--title", "B2",
                   "--detail", "d", "--priority", "P2", "--owner", "you",
                   "--branch", "x", "--notes", "n", "--deps", "a")
        self.assertEqual(t["title"], "B2")
        self.assertEqual(t["priority"], "P2")
        self.assertEqual(t["owner"], "you")
        self.assertEqual(t["notes"], "n")
        self.assertEqual(t["depends_on"], ["a"])
        t = self.j(*self.P, "task", "update", "b", "--deps", "")
        self.assertEqual(t["depends_on"], [])
        self.pm_fail(*self.P, "task", "update", "b")
        self.pm_fail(*self.P, "task", "update", "b", "--title", "")
        self.pm_fail(*self.P, "task", "update", "b", "--deps", "b")

    def test_drop(self):
        self.ok(*self.P, "task", "add", "a", "A")
        out, err = self.pm_fail(*self.P, "task", "drop", "a")
        self.assertIn("--yes", err)
        self.assertIsNotNone(self.j(*self.P, "task", "show", "a"))
        d = self.j(*self.P, "task", "drop", "a", "--yes")
        self.assertTrue(d["dropped"])
        self.assertEqual(d["task"]["slug"], "a")
        self.pm_fail(*self.P, "task", "show", "a")
        self.pm_fail(*self.P, "task", "drop", "a", "--yes")


class ViewsTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")
        self.ok(*self.P, "task", "add", "a", "A", "--priority", "P0")
        self.ok(*self.P, "task", "add", "b", "B", "--dep", "a")
        self.ok(*self.P, "task", "add", "c", "C")
        self.ok(*self.P, "task", "add", "h", "Human", "--owner", "you")

    def test_next(self):
        d = self.j(*self.P, "next")
        self.assertEqual(d["project"], "demo")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["a", "c"])
        self.ok(*self.P, "task", "move", "a", "done")
        self.assertEqual([t["slug"] for t in self.j(*self.P, "next")["tasks"]],
                         ["b", "c"])

    def test_status(self):
        self.ok(*self.P, "task", "move", "a", "done")
        self.ok(*self.P, "task", "move", "c", "blocked")
        self.ok(*self.P, "task", "update", "c", "--notes", "waiting on API")
        d = self.j(*self.P, "status")
        self.assertEqual(d["order"], ["blocked", "review", "in_progress",
                                      "backlog", "done"])
        # JSON output sorts keys; "order" carries the column order.
        self.assertEqual(sorted(d["columns"]), sorted(d["order"]))
        self.assertEqual(d["counts"], {"blocked": 1, "review": 0,
                                       "in_progress": 0, "backlog": 2,
                                       "done": 1})
        self.assertEqual(d["total"], 4)
        self.assertTrue(d["exists"])
        self.assertEqual(d["ready"], ["b"])
        self.assertEqual(d["columns"]["blocked"][0]["slug"], "c")
        text = self.ok(*self.P, "status")
        self.assertLess(text.index("Blocked:"), text.index("Backlog:"))
        self.assertIn("waiting on API", text)
        self.assertIn("Done: a", text)

    def test_status_empty_db(self):
        d = self.j("-p", "fresh", "status")
        self.assertFalse(d["exists"])
        self.assertEqual(d["total"], 0)
        self.assertEqual(d["ready"], [])

    def test_log(self):
        self.ok(*self.P, "task", "move", "a", "in_progress")
        d = self.j(*self.P, "log", "--limit", "2")
        self.assertEqual(len(d["events"]), 2)
        self.assertEqual(d["events"][0]["kind"], "status")
        d = self.j(*self.P, "log", "--task", "a")
        self.assertEqual(d["task"], "a")
        self.assertEqual([e["kind"] for e in d["events"]],
                         ["status", "task_add"])
        self.assertIn("task_add", self.ok(*self.P, "log"))


class GitCommandsTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)

    def branch_with_commit(self, branch, name="f.txt", text="x\n"):
        git(self.repo, "checkout", "-q", "-b", branch)
        commit(self.repo, name, text)
        git(self.repo, "checkout", "-q", "main")

    def test_orient(self):
        d = self.j(*self.G, "orient")
        self.assertEqual(d["git"]["root"], self.repo)
        self.assertEqual(d["git"]["base"], "main")
        self.assertEqual(d["project"]["name"], "proj")
        self.assertFalse(d["project"]["exists"])
        self.ok(*self.G, "task", "add", "a", "A")
        self.ok(*self.G, "task", "add", "b", "B")
        self.ok(*self.G, "task", "move", "b", "in_progress")
        self.branch_with_commit("pm/b")
        d = self.j(*self.G, "orient")
        self.assertTrue(d["project"]["exists"])
        self.assertEqual(d["project"]["open_counts"],
                         {"blocked": 0, "review": 0, "in_progress": 1,
                          "backlog": 1})
        self.assertEqual(d["project"]["open_total"], 2)
        self.assertEqual(d["git"]["pm_branches"][0]["name"], "pm/b")
        self.assertIn("project proj: 2 open", self.ok(*self.G, "orient"))

    def test_orient_not_a_repo(self):
        # A plain folder: git is null and the folder says what is missing
        # (tests/test_folder_init_repo.py has the rest).
        d = self.j("-p", "x", "orient")
        self.assertIsNone(d["git"])
        self.assertIn("not a git repository",
                      d["no_repository"]["message"])

    def test_review(self):
        self.ok(*self.G, "project", "set", "--test-cmd", "test -f f.txt")
        self.ok(*self.G, "task", "add", "a", "A")
        self.ok(*self.G, "task", "move", "a", "in_progress")
        self.branch_with_commit("pm/a")
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["slug"], "a")
        self.assertEqual(d["review"]["branch"], "pm/a")
        self.assertEqual(d["review"]["files"], ["f.txt"])
        self.assertEqual(d["review"]["tests"]["returncode"], 0)
        self.assertEqual(d["summary"], {
            "branch": "pm/a", "base": "main", "target": "main",
            "commits": 1, "files": 1, "merge_clean": True, "conflicts": 0,
            "test_cmd": "test -f f.txt", "tests_returncode": 0,
            "test_target": "merge"})
        t = self.j(*self.G, "task", "show", "a")
        self.assertEqual(t["status"], "in_progress")  # unchanged
        self.assertEqual(t["events"][0]["kind"], "review")
        self.assertEqual(t["events"][0]["id"], d["event_id"])
        self.assertEqual(t["events"][0]["data"], d["summary"])

        d = self.j(*self.G, "review", "a", "--no-tests")
        self.assertIsNone(d["review"]["tests"])
        self.assertIsNone(d["summary"]["tests_returncode"])
        self.assertIsNone(d["summary"]["test_target"])
        self.assertIn("merge clean", self.ok(*self.G, "review", "a",
                                             "--no-tests"))

    def test_review_uses_task_branch_and_project_base(self):
        git(self.repo, "branch", "develop")
        self.ok(*self.G, "project", "set", "--base", "develop")
        self.ok(*self.G, "task", "add", "a", "A")
        self.ok(*self.G, "task", "update", "a", "--branch", "feature/a")
        self.branch_with_commit("feature/a")
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["summary"]["base"], "develop")
        self.assertEqual(d["summary"]["branch"], "feature/a")

    def test_review_tests_merge_by_default(self):
        # The exact case: the branch predates the project's test script.
        self.ok(*self.G, "task", "add", "a", "A")
        self.branch_with_commit("pm/a")
        commit(self.repo, "check.sh", "test -f f.txt\n", "add check")
        self.ok(*self.G, "project", "set", "--test-cmd", "sh check.sh")
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["summary"]["tests_returncode"], 0)
        self.assertEqual(d["summary"]["test_target"], "merge")
        self.assertIn("tests passed on merge", self.ok(*self.G, "review", "a"))
        t = self.j(*self.G, "task", "show", "a")
        self.assertEqual(t["events"][0]["data"]["test_target"], "merge")

        d = self.j(*self.G, "review", "a", "--test-branch-only")
        self.assertEqual(d["summary"]["test_target"], "branch")
        self.assertNotEqual(d["summary"]["tests_returncode"], 0)
        self.assertIn("FAILED on branch alone",
                      self.ok(*self.G, "review", "a", "--test-branch-only"))

    def test_review_conflict_falls_back_with_note(self):
        self.ok(*self.G, "project", "set", "--test-cmd", "true")
        self.ok(*self.G, "task", "add", "a", "A")
        self.branch_with_commit("pm/a", "README", "branch\n")
        commit(self.repo, "README", "main\n", "main edit")
        d = self.j(*self.G, "review", "a")
        self.assertFalse(d["summary"]["merge_clean"])
        self.assertEqual(d["summary"]["test_target"], "branch")
        self.assertIn("conflicts in: README", d["summary"]["test_note"])
        out = self.ok(*self.G, "review", "a")
        self.assertIn("note: merging pm/a into main conflicts", out)

    def test_review_failing_tests_and_missing_branch(self):
        self.ok(*self.G, "project", "set", "--test-cmd", "exit 3")
        self.ok(*self.G, "task", "add", "a", "A")
        out, err = self.pm_fail(*self.G, "review", "a")
        self.assertIn("does not exist", err)
        self.branch_with_commit("pm/a")
        d = self.j(*self.G, "review", "a")
        self.assertEqual(d["summary"]["tests_returncode"], 3)
        self.assertIn("FAILED", self.ok(*self.G, "review", "a"))

    def test_recover(self):
        for s in ("has-work", "no-branch", "empty-branch", "idle"):
            self.ok(*self.G, "task", "add", s, s)
        for s in ("has-work", "no-branch", "empty-branch"):
            self.ok(*self.G, "task", "move", s, "in_progress")
        self.branch_with_commit("pm/has-work")
        git(self.repo, "branch", "pm/empty-branch")

        d = self.j(*self.G, "recover")
        self.assertFalse(d["apply"])
        self.assertEqual(d["base"], "main")
        by = {t["slug"]: t for t in d["tasks"]}
        self.assertEqual(set(by), {"has-work", "no-branch", "empty-branch"})
        self.assertEqual(by["has-work"]["action"], "needs_review")
        self.assertEqual(by["has-work"]["ahead"], 1)
        self.assertEqual(by["no-branch"]["action"], "reset")
        self.assertFalse(by["no-branch"]["branch_exists"])
        self.assertEqual(by["empty-branch"]["action"], "reset")
        self.assertEqual(by["empty-branch"]["ahead"], 0)
        self.assertFalse(any(t["applied"] for t in d["tasks"]))
        # dry run changed nothing
        st = self.j(*self.G, "status")
        self.assertEqual(st["counts"]["in_progress"], 3)
        self.assertIn("dry run", self.ok(*self.G, "recover"))

        d = self.j(*self.G, "recover", "--apply")
        by = {t["slug"]: t for t in d["tasks"]}
        self.assertTrue(by["no-branch"]["applied"])
        self.assertTrue(by["empty-branch"]["applied"])
        self.assertFalse(by["has-work"]["applied"])
        st = self.j(*self.G, "status")
        self.assertEqual([t["slug"] for t in st["columns"]["in_progress"]],
                         ["has-work"])
        t = self.j(*self.G, "task", "show", "no-branch")
        self.assertEqual(t["status"], "backlog")
        self.assertEqual(t["events"][0]["kind"], "note")
        self.assertIn("recover", t["events"][0]["data"]["text"])

    def test_recover_nothing_in_progress(self):
        self.ok(*self.G, "task", "add", "a", "A")
        d = self.j(*self.G, "recover", "--apply")
        self.assertEqual(d["tasks"], [])


class MainTest(CLITestCase):
    def test_usage_errors(self):
        out, err = self.pm_fail("--json", "bogus")
        self.assertIn("error", json.loads(out))
        self.pm_fail()
        self.pm_fail("task")

    def test_help_exits_zero(self):
        rc, out, err = self.run_pm("--help")
        self.assertEqual(rc, 0)
        self.assertIn("status", out)

    def test_build_parser_and_plugins(self):
        def register(sub):
            cli.add_command(sub, "hello", lambda ctx, a: ({"hi": 1}, "hi"))
        mod = type(sys)("pm_test_plugin")
        mod.register = register
        with mock.patch.dict(sys.modules, {"pm_test_plugin": mod}), \
                mock.patch.object(cli, "PLUGINS", ["pm_test_plugin"]):
            self.assertIsNotNone(cli.build_parser())
            self.assertEqual(self.j("hello"), {"hi": 1})
            self.assertEqual(self.ok("hello"), "hi\n")

    def test_bin_pm_via_symlink(self):
        link = os.path.join(self.tmp, "pm")
        os.symlink(os.path.join(ROOT, "bin", "pm"), link)
        env = dict(os.environ, PM_DB=os.path.join(self.tmp, "x", "t.db"))
        proc = subprocess.run([link, "--json", "-p", "e", "status"],
                              cwd=self.plain, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["total"], 0)
        proc = subprocess.run([sys.executable, "-m", "pmtool", "-p", "e",
                               "task", "show", "nope"], cwd=ROOT, env=env,
                              text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "pm: error: no task 'nope' in project 'e'\n")


class MergeCommandTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main",
                "--test-cmd", "test -f feat.txt")
        self.ok(*self.G, "task", "add", "feat", "Add feature")
        self.ok(*self.G, "task", "move", "feat", "in_progress",
                "--branch", "pm/feat", "--owner", "worker")
        self.wt = os.path.join(self.tmp, "wt-feat")
        git(self.repo, "worktree", "add", "-q", self.wt, "-b", "pm/feat",
            "main")
        commit(self.wt, "feat.txt", "f\n")

    def test_merge_success(self):
        d = self.j(*self.G, "merge", "feat")
        sha = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(d["merge_sha"], sha)
        self.assertEqual((d["project"], d["slug"], d["branch"], d["base"]),
                         ("proj", "feat", "pm/feat", "main"))
        self.assertEqual(d["tests"]["returncode"], 0)
        self.assertEqual(set(d["tests"]), {"returncode", "seconds"})
        self.assertIs(d["worktree_removed"], True)
        self.assertFalse(os.path.exists(self.wt))
        self.assertEqual(git(self.repo, "branch", "--list", "pm/feat"), "")
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"),
                         "Merge pm/feat: Add feature")
        t = self.j(*self.G, "task", "show", "feat")
        self.assertEqual(t["status"], "done")
        self.assertEqual(t["notes"], "Merged into main (%s)" % sha[:7])
        kinds = [e["kind"] for e in t["events"]]
        self.assertIn("merge", kinds)

    def test_merge_no_tests(self):
        self.ok(*self.G, "project", "set", "--test-cmd", "exit 1")
        d = self.j(*self.G, "merge", "feat", "--no-tests")
        self.assertIsNone(d["tests"])
        self.assertEqual(self.j(*self.G, "task", "show", "feat")["status"],
                         "done")

    def test_merge_dirty_checkout(self):
        with open(os.path.join(self.repo, "README"), "w") as f:
            f.write("dirty\n")
        head = git(self.repo, "rev-parse", "HEAD")
        out, err = self.pm_fail(*self.G, "merge", "feat")
        self.assertIn("uncommitted", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(self.j(*self.G, "task", "show", "feat")["status"],
                         "in_progress")
        self.assertIn("pm/feat", git(self.repo, "branch", "--list", "pm/feat"))

    def test_merge_conflict(self):
        commit(self.wt, "README", "branch\n")
        commit(self.repo, "README", "main\n")
        head = git(self.repo, "rev-parse", "HEAD")
        out, err = self.pm_fail("--json", *self.G, "merge", "feat")
        self.assertIn("conflict", json.loads(out)["error"])
        self.assertIn("README", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.j(*self.G, "task", "show", "feat")["status"],
                         "in_progress")

    def test_merge_failing_tests_rollback(self):
        self.ok(*self.G, "project", "set", "--test-cmd",
                "echo kaboom; exit 1")
        head = git(self.repo, "rev-parse", "HEAD")
        out, err = self.pm_fail(*self.G, "merge", "feat")
        self.assertIn("kaboom", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertIn("pm/feat", git(self.repo, "branch", "--list", "pm/feat"))
        self.assertTrue(os.path.isdir(self.wt))
        t = self.j(*self.G, "task", "show", "feat")
        self.assertEqual(t["status"], "in_progress")
        self.assertNotIn("merge", [e["kind"] for e in t["events"]])

if __name__ == "__main__":
    unittest.main()
