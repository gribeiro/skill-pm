"""Small CLI fixes from Sprint 9 triage (cli-leftovers-3)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, gitlinks, server
from tests import board_files
from tests.test_cli import commit, git
from tests.test_serve_ensure import EnsureTestCase, free_port
from tests.test_cli import CLITestCase
from tests.test_task_auto_archive import backdate, days_ago

P = ("-p", "demo")


class ParentReadyToCloseTest(CLITestCase):
    def seed(self):
        self.ok(*P, "task", "add", "feat", "Feature")
        self.ok(*P, "task", "add", "a", "Part A", "--parent", "feat")
        self.ok(*P, "task", "add", "other", "Other")
        self.ok(*P, "task", "move", "a", "done")

    def test_status_all_lists_ready_to_close(self):
        self.seed()
        d = self.j("status", "--all")
        demo = [p for p in d["projects"] if p["name"] == "demo"][0]
        self.assertEqual(demo["ready_to_close"], ["feat"])
        self.assertIn("demo: ", self.ok("status", "--all"))
        self.assertIn("; ready to close: feat", self.ok("status", "--all"))

    def test_status_squads_lists_ready_to_close(self):
        self.seed()
        self.ok(*P, "squad", "add", "api")
        self.ok(*P, "squad", "assign", "feat", "api")
        rows = {r["name"]: r for r in self.j(*P, "status", "--squads")["squads"]}
        self.assertEqual(rows["api"]["ready_to_close"], ["feat"])
        self.assertEqual(rows["(supervisor)"]["ready_to_close"], [])
        out = self.ok(*P, "status", "--squads")
        api = [l for l in out.splitlines() if l.strip().startswith("api")][0]
        self.assertIn("ready to close: feat", api)

    def test_next_does_not_offer_a_parent_whose_subtasks_are_done(self):
        self.seed()
        d = self.j(*P, "next")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["other"])
        self.assertEqual(d["ready_to_close"], ["feat"])
        self.assertIn("ready to close (all sub-tasks done): feat",
                      self.ok(*P, "next"))
        # Still closable by hand, and then nothing is left to close.
        self.ok(*P, "task", "move", "feat", "done")
        self.assertEqual(self.j(*P, "next")["ready_to_close"], [])


class StatusAllArchivedTest(CLITestCase):
    def test_all_leaves_archived_out_like_plain_status(self):
        self.ok(*P, "task", "add", "old", "Old")
        self.ok(*P, "task", "add", "new", "New")
        self.ok(*P, "task", "add", "open", "Open")
        self.ok(*P, "task", "move", "old", "done")
        self.ok(*P, "task", "move", "new", "done")
        conn = db.connect(self.dbfile)
        backdate(conn, "demo", "old", days_ago(30))
        conn.close()
        plain = self.j(*P, "status")
        d = self.j("status", "--all")
        demo = [p for p in d["projects"] if p["name"] == "demo"][0]
        self.assertEqual(demo["counts"]["done"], plain["counts"]["done"])
        self.assertEqual(demo["counts"]["done"], 1)
        self.assertEqual((demo["archived"], d["archived"]), (1, 1))
        self.assertEqual(d["totals"]["done"], 1)
        self.assertIn("Archived: 1 done task left out (pm status --all "
                      "--archived counts them)", self.ok("status", "--all"))
        d = self.j("status", "--all", "--archived")
        self.assertEqual(d["totals"]["done"], 2)
        self.assertNotIn("Archived:", self.ok("status", "--all", "--archived"))


NODE = shutil.which("node")
STUBS = {
    "core.js": 'export var $ = null, ALL = "*", NO_SPRINT = "none", '
               'SPRINT_PREFIX = "s:", state = {}, ui = {}, el = null;\n'
               'export var LANES = [["backlog", "Backlog"], ["in_progress", '
               '"In progress"], ["review", "Review"], ["blocked", "Blocked"], '
               '["done", "Done"]];\nexport function feature() {}\n',
    "runs.js": "export function duration() {}\n"
               "export function statsPayload() {}\n",
}
RUN = """
const { countTasks } = await import("./sprint.js");
console.log(JSON.stringify(countTasks([
  { status: "done" }, { status: "done", duplicate_of: "a" },
  { status: "review" }, { status: "backlog", duplicate_of: null }])));
"""


@unittest.skipUnless(NODE, "node is not installed")
class SprintStripDuplicatesTest(unittest.TestCase):
    def test_duplicates_are_not_counted_as_done(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        js = board_files.served("sprint.js").replace('"/core.js"', '"./core.js"')
        js = js.replace('"/runs.js"', '"./runs.js"')
        files = dict(STUBS, **{"sprint.js": js, "run.mjs": RUN,
                               "package.json": '{"type": "module"}'})
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        c = json.loads(res.stdout)
        # 3 of 4 in scope (the duplicate is left out), 1 done, as pm stats.
        self.assertEqual((c["total"], c["done"], c["review"], c["backlog"]),
                         (3, 1, 1, 1))


class EnsureRepoTest(EnsureTestCase):
    """The detached server gets the CLI's --repo, so /api/code finds a
    project whose repository isn't the cwd."""

    def code(self, url, project):
        port = int(url.rstrip("/").rsplit(":", 1)[1])
        status, data = server._probe("127.0.0.1", port, "/api/x/gitlinks/%s/feat" % project)
        self.assertEqual(status, 200, data)
        return data

    def test_repo_reaches_the_spawned_server_and_survives_a_restart(self):
        repo = self.make_repo("proj")
        self.ok("--repo", repo, "task", "add", "feat", "Feature")
        self.assertEqual(os.getcwd(), self.plain)  # not the repo
        out = self.j("--repo", repo, "serve", "--ensure", "--port",
                     str(free_port()))
        self.assertIs(self.code(out["url"], "proj")["available"], True)
        self.assertEqual(self.state()["repo"], repo)
        # A restart with no repo (as board_refresh does after a merge)
        # keeps the recorded one.
        st = self.state()
        info = server._info(st["host"], st["port"])
        new = server._restart(st, info, self.dbfile, "test")
        self.assertEqual(new["repo"], repo)
        self.assertIs(self.code(new["url"], "proj")["available"], True)

    def test_without_repo_the_cwd_is_used(self):
        self.make_repo("proj")
        self.ok("-p", "proj", "task", "add", "feat", "Feature")
        out = self.j("-p", "proj", "serve", "--ensure", "--port",
                     str(free_port()))
        self.assertEqual(self.state()["repo"], self.plain)
        self.assertIs(self.code(out["url"], "proj")["available"], False)


class MergeRecordsRepoTest(CLITestCase):
    """A merge event names the main checkout, so the board finds the repo
    after the worker's worktree is gone (All projects mode, other cwd)."""

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main")
        for slug in ("a", "b", "c"):
            self.ok(*self.G, "task", "add", slug, slug.upper())
            self.ok(*self.G, "task", "move", slug, "in_progress",
                    "--branch", "pm/" + slug, "--owner", "worker")
            wt = os.path.join(self.tmp, "wt-" + slug)
            git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
                "main")
            commit(wt, slug + ".txt", "x\n")
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)

    def merge_repos(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        rows = conn.execute("SELECT data FROM events WHERE kind = 'merge'"
                            " ORDER BY id").fetchall()
        return conn, [json.loads(r[0]).get("repo")
                      for r in rows]

    def test_single_and_batch_merge_name_the_repo(self):
        self.ok(*self.G, "merge", "a", "--no-serve")
        self.ok(*self.G, "merge", "b", "c", "--no-serve")
        conn, repos = self.merge_repos()
        self.assertEqual(repos, [self.repo] * 3)
        self.assertEqual(gitlinks.repo_for(conn, "proj", None), self.repo)


if __name__ == "__main__":
    unittest.main()
