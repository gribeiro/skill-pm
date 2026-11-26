import os
import shutil
import unittest
from unittest import mock

from pmtool import gc
from tests.test_cli import CLITestCase, commit, git


def worktree_paths(repo):
    out = git(repo, "worktree", "list", "--porcelain")
    return [l.split(" ", 1)[1] for l in out.splitlines()
            if l.startswith("worktree ")]


class GCTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("demo")
        self.root = os.path.join(self.tmp, "wts", "demo")
        os.makedirs(self.root)
        self.G = ["--repo", self.repo, "-p", "demo"]
        self.ok(*self.G, "project", "set", "--base", "main")

    def add_wt(self, slug, branch=None, root=None, work=False):
        path = os.path.join(root or self.root, slug)
        branch = branch or "pm/" + slug
        git(self.repo, "worktree", "add", "-q", "-b", branch, path)
        if work:
            commit(path, slug + ".txt", slug + "\n", "work on " + slug)
        return path

    def merge(self, branch):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge " + branch,
            branch)

    def snapshot(self):
        return {"refs": git(self.repo, "for-each-ref",
                            "--format=%(refname) %(objectname)"),
                "worktrees": worktree_paths(self.repo),
                "dirs": sorted(os.listdir(self.root))}

    def scenario(self):
        """One worktree of each kind, plus one outside the root."""
        p = {}
        p["merged"] = self.add_wt("merged", work=True)
        self.merge("pm/merged")
        p["unmerged"] = self.add_wt("unmerged", work=True)
        # dirty takes precedence over merged
        p["dirty"] = self.add_wt("dirty", work=True)
        self.merge("pm/dirty")
        with open(os.path.join(p["dirty"], "scratch.txt"), "w") as f:
            f.write("uncommitted\n")
        # gone (branch deleted): detach the worktree's HEAD ref away
        p["gone"] = self.add_wt("gone", work=True)
        git(self.repo, "update-ref", "-d", "refs/heads/pm/gone")
        # gone (prunable): directory deleted behind git's back
        p["pruned"] = self.add_wt("pruned")
        shutil.rmtree(p["pruned"])
        # active: merged, but its task is in_progress
        p["active"] = self.add_wt("active")
        self.ok(*self.G, "task", "add", "active", "Active")
        self.ok(*self.G, "task", "move", "active", "in_progress")
        # nested layout: root/group/nested -> parent dir should be removed
        p["nested"] = self.add_wt("nested", root=os.path.join(self.root,
                                                              "group"))
        # outside the root: ignored even though merged
        p["outside"] = self.add_wt("outside",
                                   root=os.path.join(self.tmp, "elsewhere"))
        return p

    def test_classification_and_dry_run(self):
        p = self.scenario()
        before = self.snapshot()
        events_before = self.j(*self.G, "log")["events"]
        d = self.j(*self.G, "gc", "--root", self.root)
        self.assertEqual(d["project"], "demo")
        self.assertEqual(d["root"], os.path.realpath(self.root))
        self.assertFalse(d["apply"])
        self.assertFalse(d["pruned"])
        by = {os.path.basename(w["path"]): w for w in d["worktrees"]}
        self.assertEqual({k: v["state"] for k, v in by.items()}, {
            "merged": "merged", "unmerged": "unmerged", "dirty": "dirty",
            "gone": "gone", "pruned": "gone", "active": "active",
            "nested": "merged"})
        self.assertNotIn("outside", by)
        self.assertNotIn(self.repo, [w["path"] for w in d["worktrees"]])
        self.assertTrue(all(w["action"] == "kept" for w in d["worktrees"]))
        self.assertEqual(by["merged"]["branch"], "pm/merged")
        # dry run changes nothing
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.j(*self.G, "log")["events"], events_before)
        self.assertIn("dry run", self.ok(*self.G, "gc", "--root", self.root))

    def test_apply_removes_only_merged_and_gone(self):
        p = self.scenario()
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertTrue(d["apply"])
        self.assertTrue(d["pruned"])
        by = {os.path.basename(w["path"]): w for w in d["worktrees"]}
        removed = {k for k, v in by.items() if v["action"] == "removed"}
        self.assertEqual(removed, {"merged", "gone", "pruned", "nested"})

        wts = worktree_paths(self.repo)
        for k in ("merged", "gone", "pruned", "nested"):
            self.assertNotIn(p[k], wts)
            self.assertFalse(os.path.exists(p[k]), k)
        for k in ("unmerged", "dirty", "active", "outside"):
            self.assertIn(p[k], wts)
            self.assertTrue(os.path.isdir(p[k]), k)
        self.assertTrue(os.path.exists(os.path.join(p["dirty"],
                                                    "scratch.txt")))
        # empty parent under root removed; root itself kept
        self.assertFalse(os.path.exists(os.path.join(self.root, "group")))
        self.assertTrue(os.path.isdir(self.root))

        branches = git(self.repo, "branch", "--format=%(refname:short)")
        branches = set(branches.split())
        self.assertNotIn("pm/merged", branches)
        self.assertNotIn("pm/nested", branches)
        self.assertTrue(by["merged"]["branch_deleted"])
        # pruned's branch is merged (no commits) and its worktree is gone
        self.assertNotIn("pm/pruned", branches)
        for b in ("pm/unmerged", "pm/dirty", "pm/active", "pm/outside"):
            self.assertIn(b, branches)

        ev = self.j(*self.G, "log")["events"][0]
        self.assertEqual(ev["kind"], "gc")
        self.assertEqual(len(ev["data"]["removed"]), 4)
        self.assertIn("pm/merged", ev["data"]["branches_deleted"])

        # second run is a no-op on what's left
        d2 = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(
            sorted(os.path.basename(w["path"]) for w in d2["worktrees"]),
            ["active", "dirty", "unmerged"])
        self.assertTrue(all(w["action"] == "kept" for w in d2["worktrees"]))

    def test_active_by_branch_field(self):
        path = self.add_wt("wt-x", branch="feature/x")
        self.ok(*self.G, "task", "add", "x", "X")
        self.ok(*self.G, "task", "move", "x", "in_progress",
                "--branch", "feature/x")
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["worktrees"][0]["state"], "active")
        self.assertTrue(os.path.isdir(path))
        # once the task is done it is merged (no commits) and removable
        self.ok(*self.G, "task", "move", "x", "done")
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["worktrees"][0]["action"], "removed")
        # non-pm/* branches are never deleted
        self.assertIn("feature/x", git(self.repo, "branch"))

    def test_gone_branch_with_changes_is_dirty(self):
        staged = self.add_wt("staged", work=True)
        untracked = self.add_wt("untracked", work=True)
        clean = self.add_wt("clean", work=True)
        for b in ("staged", "untracked", "clean"):
            git(self.repo, "update-ref", "-d", "refs/heads/pm/" + b)
        commit_file = os.path.join(staged, "staged.txt")
        with open(commit_file, "w") as f:
            f.write("changed\n")
        git(staged, "add", "staged.txt")
        with open(os.path.join(untracked, "new.txt"), "w") as f:
            f.write("new\n")
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        by = {os.path.basename(w["path"]): w for w in d["worktrees"]}
        self.assertEqual(by["staged"]["state"], "dirty")
        self.assertEqual(by["untracked"]["state"], "dirty")
        self.assertEqual(by["clean"]["state"], "gone")
        self.assertEqual(by["clean"]["action"], "removed")
        self.assertTrue(os.path.isdir(staged))
        self.assertTrue(os.path.isdir(untracked))
        self.assertFalse(os.path.exists(clean))

    def test_locked_worktree_kept_with_error(self):
        path = self.add_wt("locked")
        git(self.repo, "worktree", "lock", path)
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        w = d["worktrees"][0]
        self.assertEqual((w["state"], w["action"]), ("merged", "kept"))
        self.assertIn("error", w)
        self.assertTrue(os.path.isdir(path))
        self.assertIn("pm/locked", git(self.repo, "branch"))

    def test_unmerged_branch_never_deleted(self):
        path = self.add_wt("u", work=True)
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["worktrees"][0]["state"], "unmerged")
        self.assertTrue(os.path.isdir(path))
        self.assertIn("pm/u", git(self.repo, "branch"))

    def test_empty_project_dir_removed(self):
        path = self.add_wt("m")
        d = self.j(*self.G, "gc", "--root", self.root)
        self.assertFalse(d["removed_root"])  # dry run
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["worktrees"][0]["action"], "removed")
        self.assertTrue(d["removed_root"])
        self.assertFalse(os.path.exists(self.root))
        self.assertTrue(os.path.isdir(os.path.dirname(self.root)))
        self.assertFalse(os.path.exists(path))
        ev = self.j(*self.G, "log")["events"][0]
        self.assertTrue(ev["data"]["removed_root"])
        # Already-gone root: nothing to do, no error.
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertFalse(d["removed_root"])

    def test_non_empty_project_dir_kept(self):
        self.add_wt("m")
        keep = os.path.join(self.root, "notes.txt")
        with open(keep, "w") as f:
            f.write("mine\n")
        d = self.j(*self.G, "gc", "--root", self.root, "--apply")
        self.assertEqual(d["worktrees"][0]["action"], "removed")
        self.assertFalse(d["removed_root"])
        self.assertTrue(os.path.exists(keep))
        # An empty project directory with no worktrees at all is removed.
        os.remove(keep)
        out = self.ok(*self.G, "gc", "--root", self.root, "--apply")
        self.assertIn("removed empty directory", out)
        self.assertFalse(os.path.exists(self.root))

    def test_current_worktree_kept(self):
        path = self.add_wt("me")
        d = self.j("--repo", path, "-p", "demo", "gc", "--root", self.root,
                   "--apply")
        self.assertEqual(d["worktrees"][0]["state"], "merged")
        self.assertEqual(d["worktrees"][0]["action"], "kept")
        self.assertTrue(os.path.isdir(path))

    def test_default_root_and_text(self):
        home = os.path.join(self.tmp, "home")
        root = os.path.join(home, "projects", ".pm-worktrees", "demo")
        os.makedirs(root)
        self.add_wt("m", root=root)
        with mock.patch.dict(os.environ, {"HOME": home}):
            self.assertEqual(gc.default_root("demo"), root)
            d = self.j(*self.G, "gc")
            self.assertEqual(d["root"], os.path.realpath(root))
            self.assertEqual(len(d["worktrees"]), 1)
            out = self.ok(*self.G, "gc")
        self.assertIn("merged", out)
        self.assertIn("pm/m", out)

    def test_no_worktrees(self):
        self.assertIn("no worktrees", self.ok(*self.G, "gc", "--root",
                                              self.root))

    def test_not_a_repo(self):
        self.pm_fail("-p", "demo", "gc")


if __name__ == "__main__":
    unittest.main()
