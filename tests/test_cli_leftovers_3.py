"""Small CLI fixes from Sprint 9 triage (cli-leftovers-3)."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from pmtool import db, gitlinks, server, worker_runtime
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
    """The detached server gets the CLI's --repo, so /api/x/gitlinks finds a
    project whose repository isn't the cwd."""

    def code(self, url, project):
        port = int(url.rstrip("/").rsplit(":", 1)[1])
        status, data = server._probe("127.0.0.1", port, "/api/x/gitlinks/%s/feat" % project,
                                     timeout=30)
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


# The runner: records its pid, starts a grandchild in the same group, then
# sleeps (both die on SIGTERM).
RUNNER = """
import os, subprocess, sys, time
kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1] + ".tmp", "w") as f:
    f.write("%d %d" % (os.getpid(), kid.pid))
os.replace(sys.argv[1] + ".tmp", sys.argv[1])
time.sleep(float(sys.argv[2]))
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True).stdout
    return bool(out.strip()) and not out.strip().startswith("Z")


@unittest.skipUnless(hasattr(os, "fork"), "needs fork")
class WrapperDeathTest(unittest.TestCase):
    """worker_wrap's watchdog stops the runner when the wrapper is killed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pids = []
        self.addCleanup(self._kill_all)

    def _kill_all(self):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def start(self, seconds, new_session=True):
        script = os.path.join(self.tmp, "runner.py")
        with open(script, "w") as f:
            f.write(RUNNER)
        pids = os.path.join(self.tmp, "pids")
        self.exit_file = os.path.join(self.tmp, "exit.json")
        wrap = subprocess.Popen(
            [sys.executable, "-I", worker_runtime.WRAP, self.exit_file, "-",
             "--", sys.executable, script, pids, str(seconds)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=new_session)
        self.addCleanup(wrap.wait)
        self.pids.append(wrap.pid)
        deadline = time.monotonic() + 20
        while not os.path.exists(pids):
            self.assertLess(time.monotonic(), deadline, "runner never started")
            time.sleep(0.05)
        with open(pids) as f:
            runner, kid = map(int, f.read().split())
        self.pids += [runner, kid]
        return wrap, runner, kid

    def wait_gone(self, *pids, timeout=8.0):
        deadline = time.monotonic() + timeout
        while any(alive(p) for p in pids):
            if time.monotonic() > deadline:
                return False
            time.sleep(0.1)
        return True

    def test_sigkilled_wrapper_takes_the_runner_with_it(self):
        wrap, runner, kid = self.start(60)
        os.kill(wrap.pid, signal.SIGKILL)
        wrap.wait()
        self.assertTrue(self.wait_gone(runner, kid),
                        "runner or its child still running after the "
                        "wrapper was SIGKILLed")
        self.assertFalse(os.path.exists(self.exit_file))

    def test_normal_end_leaves_nothing_signalled(self):
        wrap, runner, kid = self.start(0.5)
        self.assertEqual(wrap.wait(timeout=20), 0)
        # The runner's own leftover child is not the watchdog's business
        # when the wrapper ended normally (as before).
        time.sleep(0.5)
        self.assertTrue(alive(kid))
        with open(self.exit_file) as f:
            self.assertEqual(json.load(f)["returncode"], 0)

    def test_no_watchdog_outside_its_own_process_group(self):
        # Run in the foreground (the caller's group): killing it must not
        # signal that group, so the runner is left alone, as before.
        wrap, runner, kid = self.start(60, new_session=False)
        os.kill(wrap.pid, signal.SIGKILL)
        wrap.wait()
        time.sleep(1.0)
        self.assertTrue(alive(runner))


if __name__ == "__main__":
    unittest.main()
