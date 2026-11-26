"""``pm review`` counts only the worker's own commits and files.

The merge check and trial-merge tests stay against the review target
(``squad/<name>``), but commits, log, files, diff stat and the scope check
leave out base commits the target lacks and the merges a worker made to
catch up. Shapes: (a) cut from base, target == base; (b) cut from an old
base, squad branch newer; (c) cut from a newer base than the squad branch;
(d) cut from the squad branch; (e) the worker merged base or the squad
branch into its own branch.
"""

import os
from unittest import mock

from pmtool import gitops
from tests.test_cli import commit, git
from tests.test_squad_merge import SquadMergeTestCase


class ReviewOwnCommitsTest(SquadMergeTestCase):
    def worker(self, slug, start, squad="api"):
        """Task ``slug`` with a worktree on ``pm/<slug>`` cut from ``start``."""
        extra = ("--squad", squad) if squad else ()
        self.ok(*self.G, "task", "add", slug, "Task " + slug, *extra)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--branch", "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug, start)
        return wt

    def base_commit(self, path, text):
        """A commit on main (the base) in the main checkout."""
        os.makedirs(os.path.join(self.repo, os.path.dirname(path)),
                    exist_ok=True)
        commit(self.repo, path, text)

    def squad_with_a(self):
        """``squad/api`` holding task a's ``src/api/a.py``."""
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")

    # (a) -----------------------------------------------------------------
    def test_a_cut_from_base_target_is_base_unchanged(self):
        self.task("a", ["src/api/a.py", "src/ui/x.js"])
        commit(os.path.join(self.tmp, "wt-a"), "src/api/a.py", "more\n")
        self.base_commit("docs/n.md", "base moves on\n")
        d = self.j(*self.G, "review", "a")
        # The summary as the pre-change code built it, from the old ranges.
        rng, sym = "main..pm/a", "main...pm/a"
        files = git(self.repo, "diff", "--name-only", sym).splitlines()
        self.assertEqual(d["summary"], {
            "branch": "pm/a", "base": "main", "target": "main",
            "commits": int(git(self.repo, "rev-list", "--count", rng)),
            "files": len(files), "merge_clean": True, "conflicts": 0,
            "test_cmd": "true", "tests_returncode": 0,
            "test_target": "merge", "squad": "api",
            "out_of_scope": ["src/ui/x.js"]})
        self.assertEqual(d["summary"]["commits"], 3)
        r = d["review"]
        self.assertEqual(r["files"], files)
        self.assertEqual(r["log"],
                         git(self.repo, "log", "--oneline", rng).splitlines())
        self.assertEqual(r["diff_stat"], git(self.repo, "diff", "--stat", sym))
        self.assertEqual((r["base_commits"], r["sync_merges"]), (0, 0))
        out = self.ok(*self.G, "review", "a", "--no-tests")
        self.assertTrue(out.startswith(
            "review pm/a vs main: 3 commit(s), 2 file(s), merge clean, "
            "tests skipped\n"), out)
        self.assertNotIn("also brings", out)
        self.assertNotIn("not counted", out)

    # (b) -----------------------------------------------------------------
    def test_b_cut_from_old_base_squad_newer(self):
        wt = self.worker("b", "main")
        os.makedirs(os.path.join(wt, "src/api"))
        commit(wt, "src/api/b.py", "b\n")
        self.base_commit("src/ui/u.js", "ui\n")
        self.squad_with_a()  # squad/api is cut from the newer main
        d = self.j(*self.G, "review", "b", "--no-tests")
        s = d["summary"]
        self.assertEqual(s["target"], "squad/api")
        self.assertEqual(s["commits"], 1)
        self.assertEqual(d["review"]["files"], ["src/api/b.py"])
        self.assertEqual(s["out_of_scope"], [])
        self.assertEqual(s["base_commits"], 0)
        self.assertTrue(s["merge_clean"])

    # (c) -----------------------------------------------------------------
    def test_c_cut_from_newer_base_than_squad_branch(self):
        self.squad_with_a()
        # Another squad's work reaches main after squad/api was cut.
        self.base_commit("src/ui/u.js", "ui\n")
        self.base_commit("src/ui/v.js", "ui\n")
        wt = self.worker("c", "main")
        os.makedirs(os.path.join(wt, "src/api"))
        commit(wt, "src/api/c.py", "c\n", msg="add c")
        # Tests that only pass on the merge into squad/api (a.py is there,
        # not on main nor on pm/c).
        self.ok(*self.G, "project", "set", "--test-cmd",
                "test -f src/api/a.py")
        with mock.patch.object(gitops, "merge_check",
                               wraps=gitops.merge_check) as mc:
            d = self.j(*self.G, "review", "c")
        self.assertEqual(mc.call_args[0][1:], ("squad/api", "pm/c"))
        s, r = d["summary"], d["review"]
        self.assertEqual(s["target"], "squad/api")
        self.assertEqual(s["out_of_scope"], [])
        self.assertEqual(d["scope"]["out_of_scope"], [])
        self.assertEqual(s["commits"], 1)
        self.assertEqual(s["files"], 1)
        self.assertEqual(r["files"], ["src/api/c.py"])
        self.assertEqual(len(r["log"]), 1)
        self.assertTrue(r["log"][0].endswith("add c"))
        self.assertIn("src/api/c.py", r["diff_stat"])
        self.assertNotIn("src/ui", r["diff_stat"])
        self.assertTrue(s["merge_clean"])
        self.assertEqual((s["test_target"], s["tests_returncode"]),
                         ("merge", 0))
        self.assertEqual(s["base_commits"], 2)
        out = self.ok(*self.G, "review", "c", "--no-tests")
        self.assertIn("review pm/c vs squad/api: 1 commit(s), 1 file(s)", out)
        self.assertIn("note: the merge also brings 2 main commit(s) into "
                      "squad/api", out)
        self.assertNotIn("outside squad", out)
        # The event carries the same summary.
        ev = [e for e in self.j(*self.G, "log", "--limit", "50")["events"]
              if e["kind"] == "review"][0]
        self.assertEqual(ev["data"]["out_of_scope"], [])
        self.assertEqual(ev["data"]["commits"], 1)

    def test_c_merge_check_still_against_squad_branch(self):
        self.task("a", ["src/api/x.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.base_commit("src/ui/u.js", "ui\n")
        wt = self.worker("c", "main")
        os.makedirs(os.path.join(wt, "src/api"))
        commit(wt, "src/api/x.py", "c's x\n")
        d = self.j(*self.G, "review", "c", "--no-tests")
        self.assertFalse(d["summary"]["merge_clean"])
        self.assertEqual(d["review"]["merge"]["conflicts"], ["src/api/x.py"])
        self.assertEqual(d["summary"]["out_of_scope"], [])
        self.assertEqual(d["summary"]["commits"], 1)
        # --against main: clean there, nothing extra to bring in.
        d = self.j(*self.G, "review", "c", "--no-tests", "--against", "main")
        self.assertTrue(d["summary"]["merge_clean"])
        self.assertEqual(d["summary"]["commits"], 1)
        self.assertNotIn("base_commits", d["summary"])

    # (d) -----------------------------------------------------------------
    def test_d_cut_from_squad_branch(self):
        # The squad's earlier work (here even an out-of-scope file the lead
        # let through) is not the worker's.
        self.task("a", ["src/api/a.py", "docs/a.md"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.base_commit("src/ui/u.js", "ui\n")
        wt = self.worker("d", "squad/api")
        commit(wt, "src/api/d.py", "d\n")
        d = self.j(*self.G, "review", "d", "--no-tests")
        s = d["summary"]
        self.assertEqual((s["target"], s["commits"], s["out_of_scope"]),
                         ("squad/api", 1, []))
        self.assertEqual(d["review"]["files"], ["src/api/d.py"])
        self.assertEqual(s["base_commits"], 0)
        # --against main measures against main only: squad/api's commits
        # (and its merge of pm/a) come along and are counted.
        d = self.j(*self.G, "review", "d", "--no-tests", "--against", "main")
        self.assertEqual(d["summary"]["commits"], 4)
        self.assertEqual(sorted(d["review"]["files"]),
                         ["docs/a.md", "src/api/a.py", "src/api/d.py"])
        self.assertEqual(d["summary"]["out_of_scope"], ["docs/a.md"])

    # (e) -----------------------------------------------------------------
    def setup_e_merged_base(self):
        """pm/e from squad/api, then merges a newer main with a conflict."""
        self.base_commit("src/api/shared.py", "v0\n")
        self.squad_with_a()
        wt = self.worker("e", "squad/api")
        commit(wt, "src/api/shared.py", "e\n", msg="e edits shared")
        self.base_commit("src/ui/u.js", "ui\n")
        self.base_commit("src/api/shared.py", "main\n")
        proc = gitops._git(wt, ["merge", "--no-edit", "main"], check=False)
        self.assertNotEqual(proc.returncode, 0)  # conflict on shared.py
        with open(os.path.join(wt, "src/api/shared.py"), "w") as f:
            f.write("e+main\n")
        git(wt, "add", "src/api/shared.py")
        git(wt, "commit", "-q", "--no-edit")
        return wt

    def test_e_worker_merged_base_to_resolve_conflict(self):
        self.setup_e_merged_base()
        d = self.j(*self.G, "review", "e", "--no-tests")
        s, r = d["summary"], d["review"]
        self.assertEqual(s["target"], "squad/api")
        self.assertEqual(s["commits"], 1)
        self.assertEqual(s["sync_merges"], 1)
        self.assertEqual(s["base_commits"], 2)  # u.js, shared.py "main"
        self.assertEqual(len(r["log"]), 1)
        self.assertTrue(r["log"][0].endswith("e edits shared"))
        # Only the conflict resolution remains, not main's u.js.
        self.assertEqual(r["files"], ["src/api/shared.py"])
        self.assertNotIn("u.js", r["diff_stat"])
        self.assertEqual(s["out_of_scope"], [])
        self.assertTrue(s["merge_clean"])
        out = self.ok(*self.G, "review", "e", "--no-tests")
        self.assertIn("(plus 1 merge(s) of squad/api or main into the "
                      "branch, not counted)", out)

    def test_e_old_git_falls_back_to_own_commit_files(self):
        self.setup_e_merged_base()
        with mock.patch.object(gitops, "_git_version",
                               return_value=(2, 30, 0)):
            d = self.j(*self.G, "review", "e", "--no-tests")
        self.assertEqual(d["review"]["files"], ["src/api/shared.py"])
        self.assertEqual(d["summary"]["out_of_scope"], [])
        self.assertEqual(d["summary"]["commits"], 1)

    def test_e_worker_merged_squad_branch(self):
        wt = self.worker("e", "main")
        os.makedirs(os.path.join(wt, "src/api"))
        commit(wt, "src/api/e.py", "e\n")
        self.squad_with_a()
        git(wt, "merge", "-q", "--no-edit", "squad/api")
        commit(wt, "src/api/e.py", "e2\n")
        d = self.j(*self.G, "review", "e", "--no-tests")
        s = d["summary"]
        self.assertEqual((s["commits"], s["sync_merges"], s["base_commits"]),
                         (2, 1, 0))
        self.assertEqual(d["review"]["files"], ["src/api/e.py"])
        self.assertEqual(s["out_of_scope"], [])

    def test_no_squad_worker_merged_base(self):
        wt = self.worker("n", "main", squad=None)
        commit(wt, "notes.md", "n\n")
        self.base_commit("src/ui/u.js", "ui\n")
        git(wt, "merge", "-q", "--no-edit", "main")
        d = self.j(*self.G, "review", "n", "--no-tests")
        s = d["summary"]
        self.assertEqual((s["target"], s["commits"], s["sync_merges"]),
                         ("main", 1, 1))
        self.assertEqual(d["review"]["files"], ["notes.md"])
        self.assertNotIn("base_commits", s)
        self.assertNotIn("out_of_scope", s)

    def test_squad_integrate_counts_its_merges(self):
        # A squad branch's merges of task branches are its own work.
        self.squad_with_a()
        r = gitops.review(self.repo, "main", "squad/api")
        self.assertEqual((r["commits"], r["sync_merges"]), (2, 0))
