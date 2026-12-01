"""Tests for ``pm status --all``: one standup across every project."""

import json
import os
import unittest

from unittest import mock

from tests.test_cli import CLITestCase
from tests.test_roadmap import clean_env


class StatusAllTest(CLITestCase):
    def setUp(self):
        super().setUp()
        # The user's standup, as the user reads it: an agent reads titles
        # and notes quoted (tests/test_status_line_fence.py).
        p = mock.patch.dict(os.environ, clean_env(), clear=True)
        p.start()
        self.addCleanup(p.stop)

    def seed(self):
        # alpha: one in progress, two backlog (one ready), nothing needs you.
        self.ok("-p", "alpha", "task", "add", "a1", "Alpha one")
        self.ok("-p", "alpha", "task", "add", "a2", "Alpha two",
                "--dep", "a1")
        self.ok("-p", "alpha", "task", "add", "a3", "Alpha three")
        self.ok("-p", "alpha", "task", "move", "a3", "in_progress")
        # beta: blocked P2 (owner worker) with notes, review P0, owned-by-you
        # backlog P1.
        self.ok("-p", "beta", "task", "add", "b1", "Beta blocked",
                "--priority", "P2")
        self.ok("-p", "beta", "task", "move", "b1", "blocked",
                "--owner", "worker")
        self.ok("-p", "beta", "task", "update", "b1", "--notes",
                "waiting on API key\nsecond line")
        self.ok("-p", "beta", "task", "add", "b2", "Beta review",
                "--priority", "P0")
        # Owned by you: in review it needs you only then.
        self.ok("-p", "beta", "task", "move", "b2", "review", "--owner",
                "you")
        self.ok("-p", "beta", "task", "add", "b3", "Beta yours",
                "--owner", "you")
        # gamma: blocked P0 with owner pm -> an escalation, not needs-you.
        self.ok("-p", "gamma", "task", "add", "g1", "Gamma blocked",
                "--priority", "P0")
        self.ok("-p", "gamma", "task", "move", "g1", "blocked")
        self.ok("-p", "gamma", "task", "add", "g2", "Gamma doing")
        self.ok("-p", "gamma", "task", "move", "g2", "in_progress")
        # zeta: everything done -> quiet. Also a done task owned by you.
        self.ok("-p", "zeta", "task", "add", "z1", "Zeta done",
                "--owner", "you")
        self.ok("-p", "zeta", "task", "move", "z1", "done")
        # empty: project with no tasks at all -> quiet.
        self.ok("-p", "empty", "project", "set", "--goal", "later")

    def test_json_shape(self):
        self.seed()
        d = self.j("status", "--all")
        self.assertIs(d["all"], True)
        for k in ("totals", "needs_you", "escalations", "projects", "quiet"):
            self.assertIn(k, d)
        self.assertEqual(d["totals"], {"blocked": 2, "review": 1,
                                       "in_progress": 2, "backlog": 3,
                                       "done": 1})
        for p in d["projects"]:
            for k in ("name", "counts", "ready", "open_total"):
                self.assertIn(k, p)
            self.assertEqual(set(p["counts"]), set(d["totals"]))
        alpha = [p for p in d["projects"] if p["name"] == "alpha"][0]
        self.assertEqual(alpha["counts"], {"blocked": 0, "review": 0,
                                           "in_progress": 1, "backlog": 2,
                                           "done": 0})
        self.assertEqual(alpha["ready"], ["a1"])
        self.assertEqual(alpha["open_total"], 3)
        t = d["needs_you"][0]
        for k in ("project", "slug", "title", "status", "priority", "owner",
                  "notes"):
            self.assertIn(k, t)

    def test_needs_you_and_project_ordering(self):
        self.seed()
        d = self.j("status", "--all")
        # blocked -> review -> other owner=you; done excluded; blocked with
        # owner pm (g1) is an escalation instead.
        self.assertEqual([(t["project"], t["slug"]) for t in d["needs_you"]],
                         [("beta", "b1"), ("beta", "b2"), ("beta", "b3")])
        self.assertEqual([(t["project"], t["slug"], t["title"])
                          for t in d["escalations"]],
                         [("gamma", "g1", "Gamma blocked")])
        # most needs-you first, then most in progress, then name.
        self.assertEqual([p["name"] for p in d["projects"]],
                         ["beta", "alpha", "gamma"])

    def test_project_order_tiebreaks(self):
        for name in ("cc", "bb", "aa"):
            self.ok("-p", name, "task", "add", "t", "Task")
        self.ok("-p", "cc", "task", "move", "t", "in_progress")
        d = self.j("status", "--all")
        self.assertEqual([p["name"] for p in d["projects"]],
                         ["cc", "aa", "bb"])

    def test_quiet_projects(self):
        self.seed()
        d = self.j("status", "--all")
        self.assertEqual(d["quiet"], ["empty", "zeta"])
        self.assertNotIn("zeta", [p["name"] for p in d["projects"]])
        text = self.ok("status", "--all")
        self.assertEqual(text.strip().splitlines()[-1], "Quiet: empty, zeta")

    def test_text_output(self):
        self.seed()
        lines = self.ok("status", "--all").strip().splitlines()
        self.assertEqual(lines[0], "all projects (5): 2 blocked, 1 review, "
                                   "2 in progress, 3 backlog, 1 done")
        self.assertEqual(lines[1], "Needs you:")
        self.assertEqual(lines[2], "  [P2] beta/b1  Beta blocked  "
                                   "— waiting on API key")
        self.assertEqual(lines[3], "  [P0] beta/b2  Beta review")
        self.assertEqual(lines[4], "  [P1] beta/b3  Beta yours")
        self.assertEqual(lines[5], "Escalations (waiting on the PM): gamma/g1")
        self.assertEqual(lines[6], "beta: 1 blocked, 1 review, 0 in progress,"
                                   " 1 backlog, 0 done; 0 ready")
        self.assertEqual(lines[7], "alpha: 0 blocked, 0 review, 1 in progress,"
                                   " 2 backlog, 0 done; 1 ready")
        self.assertTrue(lines[8].startswith("gamma: "))
        self.assertEqual(len(lines), 10)

    def test_empty_db(self):
        d = self.j("status", "--all")
        self.assertEqual(d, {"all": True, "order": ["blocked", "review",
                                                    "in_progress", "backlog",
                                                    "done"],
                             "totals": {"blocked": 0, "review": 0,
                                        "in_progress": 0, "backlog": 0,
                                        "done": 0},
                             "duplicates": 0,
                             "needs_you": [], "escalations": [],
                             "projects": [], "quiet": []})
        self.assertIn("no projects", self.ok("status", "--all"))

    def test_non_repo_cwd_without_project(self):
        # setUp chdirs to a plain, non-git directory.
        self.assertEqual(os.getcwd(), self.plain)
        # A plain folder gives its name as the project; the home folder
        # gives none, so plain status there still needs one.
        with mock.patch.dict(os.environ, {"HOME": self.plain}):
            self.pm_fail("status")
        self.ok("-p", "alpha", "task", "add", "a1", "Alpha one")
        d = self.j("status", "--all")
        self.assertEqual([p["name"] for p in d["projects"]], ["alpha"])
        self.j("--repo", self.plain, "status", "--all")

    def test_all_with_project_is_error(self):
        self.ok("-p", "alpha", "task", "add", "a1", "Alpha one")
        out, err = self.pm_fail("-p", "alpha", "status", "--all")
        self.assertIn("--all", err)
        out, err = self.pm_fail("--json", "status", "--all", "--project",
                             "alpha")
        self.assertIn("--all", json.loads(out)["error"])
        self.pm_fail("status", "--all", "-p", "")

    def test_without_all_unchanged(self):
        self.ok("-p", "alpha", "task", "add", "a1", "Alpha one")
        d = self.j("-p", "alpha", "status")
        self.assertEqual(d["project"], "alpha")
        self.assertNotIn("all", d)


if __name__ == "__main__":
    unittest.main()
