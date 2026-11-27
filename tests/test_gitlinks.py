"""GET /api/x/gitlinks (the built-in plugin ``gitlinks``): a task's branch,
commits and merge, read from a throwaway git repository
(pmtool/gitlinks.py)."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, gitlinks, gitops, server
from pmtool.gitops import GitError
from tests.test_gitops import commit, git, init_repo, snapshot


def remove_tree(path, tries=20, pause=0.1):
    """``shutil.rmtree`` that retries: on a loaded machine a request
    thread or a git process can still be writing in the repo when the
    test ends (``OSError: Directory not empty``). Retries for about
    ``tries * pause`` seconds, then removes what it can."""
    for _ in range(tries):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(pause)
    shutil.rmtree(path, ignore_errors=True)


class CodeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(remove_tree, self.tmp)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.tmp, "pm.db"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)

        # The project is named after the repository's directory.
        self.repo = r = init_repo(os.path.join(self.tmp, "demo"))
        commit(r, "README", "hello\n", "Initial commit")
        # pm/feat: two commits not on main; main moves on by one.
        git(r, "checkout", "-q", "-b", "pm/feat")
        commit(r, "feat.txt", "one\n", "Add feat")
        commit(r, "feat.txt", "one\ntwo\n", "Extend feat")
        git(r, "checkout", "-q", "main")
        commit(r, "main.txt", "m\n", "Main moves on")
        # Three merged branches, deleted afterwards like `pm merge` does.
        self.merges = {}
        for slug in ("shipped", "noted", "logged"):
            git(r, "checkout", "-q", "-b", "pm/" + slug)
            commit(r, slug + ".txt", "x\ny\n", "Work on " + slug)
            git(r, "checkout", "-q", "main")
            git(r, "merge", "-q", "--no-ff", "-m",
                "Merge pm/%s: %s" % (slug, slug.title()), "pm/" + slug)
            self.merges[slug] = git(r, "rev-parse", "HEAD")
            git(r, "branch", "-q", "-D", "pm/" + slug)

        conn = db.connect()
        self.addCleanup(conn.close)
        self.conn = conn
        db.upsert_project(conn, "demo", base="main")
        for slug in ("feat", "shipped", "noted", "logged", "nobranch"):
            db.add_task(conn, "demo", slug, slug.title())
        for slug in ("shipped", "noted", "logged"):
            db.update_task(conn, "demo", slug, status="done")
        t = db.get_task(conn, "demo", "shipped")
        db.log_event(conn, "demo", "merge", t["id"],
                     {"branch": "pm/shipped", "base": "main",
                      "merge_sha": self.merges["shipped"]})
        db.update_task(conn, "demo", "noted", notes="Merged into main (%s)"
                       % self.merges["noted"][:7])

    def serve(self, hint):
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        srv.repo_hint = hint
        th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            th.join(5)
        self.addCleanup(stop)
        return srv

    def get(self, srv, path, status=200, method="GET"):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, headers={"Host": "127.0.0.1:%d" % srv.port,
                                         "Content-Type": "application/json",
                                         "Content-Length": "2",
                                         "X-PM-Token": srv.write_token},
                  body=b"{}" if method == "POST" else None)
        resp = c.getresponse()
        body = resp.read()
        self.assertEqual(resp.status, status, body)
        return json.loads(body)


class TaskCodeTest(CodeTestCase):
    def setUp(self):
        super().setUp()
        self.srv = self.serve(self.repo)

    def test_open_branch(self):
        d = self.get(self.srv, "/api/x/gitlinks/demo/feat")
        self.assertTrue(d["available"])
        self.assertIsNone(d["reason"])
        self.assertEqual(d["repo"], self.repo)
        self.assertEqual((d["base"], d["branch"], d["state"]),
                         ("main", "pm/feat", "branch"))
        self.assertTrue(d["branch_exists"])
        behind = int(git(self.repo, "rev-list", "--count", "pm/feat..main"))
        self.assertEqual((d["ahead"], d["behind"]), (2, behind))
        self.assertGreater(behind, 0)
        self.assertEqual([c["subject"] for c in d["commits"]],
                         ["Extend feat", "Add feat"])
        self.assertEqual(d["commits_total"], 2)
        c = d["commits"][0]
        self.assertEqual(c["short"], c["sha"][:7])
        self.assertTrue(c["time"])
        self.assertEqual(d["diff"], {"files": 1, "insertions": 2,
                                     "deletions": 0})
        self.assertIsNone(d["merge"])
        self.assertEqual(d["diff_command"],
                         "git -C %s diff main...pm/feat" % self.repo)

    def check_merged(self, slug, source):
        d = self.get(self.srv, "/api/x/gitlinks/demo/" + slug)
        sha = self.merges[slug]
        self.assertEqual(d["state"], "merged")
        self.assertFalse(d["branch_exists"])
        m = d["merge"]
        self.assertEqual((m["sha"], m["short"], m["source"], m["found"]),
                         (sha, sha[:7], source, True))
        self.assertEqual(m["into"], "main")
        self.assertTrue(m["subject"].startswith("Merge pm/" + slug))
        self.assertEqual([c["subject"] for c in d["commits"]],
                         ["Work on " + slug])
        self.assertEqual(d["diff"]["files"], 1)
        self.assertEqual(d["diff_command"], "git -C %s diff %s^1 %s"
                         % (self.repo, sha[:7], sha[:7]))
        # The diff command works and shows the merged change.
        out = subprocess.run(d["diff_command"], shell=True, text=True,
                             capture_output=True, check=True).stdout
        self.assertIn(slug + ".txt", out)

    def test_merge_from_event(self):
        self.check_merged("shipped", "event")

    def test_merge_from_note(self):
        self.check_merged("noted", "note")

    def test_merge_from_git_log(self):
        self.check_merged("logged", "log")

    def test_task_without_branch(self):
        d = self.get(self.srv, "/api/x/gitlinks/demo/nobranch")
        self.assertTrue(d["available"])
        self.assertEqual((d["state"], d["branch"], d["branch_exists"]),
                         ("none", "pm/nobranch", False))
        self.assertEqual(d["commits"], [])
        self.assertIsNone(d["merge"])
        self.assertIsNone(d["diff_command"])

    def test_batch_for_cards(self):
        d = self.get(self.srv, "/api/x/gitlinks/demo")
        self.assertTrue(d["available"])
        self.assertEqual(d["base"], "main")
        tasks = d["tasks"]
        self.assertEqual(tasks["feat"], {"commits": 2, "branch": "pm/feat"})
        self.assertEqual(tasks["shipped"],
                         {"merged": self.merges["shipped"][:7], "into": "main"})
        self.assertEqual(tasks["noted"]["merged"], self.merges["noted"][:7])
        # The cards don't search git log: no event, no note, no chip.
        self.assertNotIn("logged", tasks)
        self.assertNotIn("nobranch", tasks)

    def test_never_writes(self):
        before = snapshot(self.repo)
        for path in ("/api/x/gitlinks/demo", "/api/x/gitlinks/demo/feat",
                     "/api/x/gitlinks/demo/shipped", "/api/x/gitlinks/demo/logged",
                     "/api/x/gitlinks/demo/nobranch"):
            self.get(self.srv, path)
        self.assertEqual(snapshot(self.repo), before)

    def test_errors(self):
        self.get(self.srv, "/api/x/gitlinks/nope", 404)
        self.get(self.srv, "/api/x/gitlinks/nope/feat", 404)
        self.get(self.srv, "/api/x/gitlinks/demo/nope", 404)
        self.get(self.srv, "/api/x/gitlinks/demo", 405, method="POST")
        self.get(self.srv, "/api/x/gitlinks", 404)

    def test_unsafe_branch_never_reaches_git(self):
        evil = os.path.join(self.tmp, "evil")
        for branch in ("--output=" + evil, "-x", "a..b", "a b", "x.lock"):
            gitlinks.clear_cache()
            with self.subTest(branch=branch):
                db.update_task(self.conn, "demo", "nobranch", branch=branch)
                calls = []
                real = gitops._git

                def spy(repo, args, **kw):
                    calls.append(list(args))
                    return real(repo, args, **kw)
                with mock.patch.object(gitops, "_git", spy):
                    d = gitlinks.task_code(self.conn, "demo", "nobranch",
                                           self.repo)
                self.assertFalse(d["available"])
                self.assertIn("not a plain branch name", d["reason"])
                self.assertFalse(any(branch in " ".join(a) for a in calls),
                                 calls)
                self.assertFalse(os.path.exists(evil))
                b = gitlinks.project_code(self.conn, "demo", self.repo)
                self.assertNotIn("nobranch", b["tasks"])


class NoRepoTest(CodeTestCase):
    def test_unknown_repo_hides_the_section(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        srv = self.serve(plain)
        d = self.get(srv, "/api/x/gitlinks/demo/shipped")
        self.assertFalse(d["available"])
        self.assertEqual(d["reason"], gitlinks.NO_REPO)
        # The merge is known from the DB alone.
        self.assertEqual(d["merge"]["short"], self.merges["shipped"][:7])
        b = self.get(srv, "/api/x/gitlinks/demo")
        self.assertFalse(b["available"])
        self.assertEqual(b["reason"], gitlinks.NO_REPO)
        self.assertEqual(b["tasks"]["shipped"]["merged"],
                         self.merges["shipped"][:7])

    def test_missing_path_and_other_project(self):
        other = init_repo(os.path.join(self.tmp, "other"))
        commit(other, "f", "x\n")
        for hint in (os.path.join(self.tmp, "gone"), other, None):
            gitlinks.clear_cache()
            with self.subTest(hint=hint):
                d = gitlinks.task_code(self.conn, "demo", "feat", hint)
                self.assertFalse(d["available"])
                self.assertEqual(d["reason"], gitlinks.NO_REPO)

    def test_repo_found_from_event_paths(self):
        # A worker's worktree named by an event resolves to the main checkout.
        wt = os.path.join(self.tmp, "wt")
        git(self.repo, "worktree", "add", "-q", wt, "pm/feat")
        t = db.get_task(self.conn, "demo", "feat")
        db.log_event(self.conn, "demo", "squad_launch", None, {"cwd": wt})
        d = gitlinks.task_code(self.conn, "demo", t["slug"], None)
        self.assertTrue(d["available"])
        self.assertEqual(d["repo"], self.repo)


class CacheAndTimeoutTest(CodeTestCase):
    def count_git(self):
        calls = []
        real = gitops._git

        def spy(repo, args, **kw):
            calls.append(list(args))
            return real(repo, args, **kw)
        p = mock.patch.object(gitops, "_git", spy)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def test_cached_until_an_event(self):
        calls = self.count_git()
        first = gitlinks.task_code(self.conn, "demo", "feat", self.repo)
        n = len(calls)
        self.assertGreater(n, 0)
        self.assertEqual(gitlinks.task_code(self.conn, "demo", "feat",
                                            self.repo), first)
        self.assertEqual(len(calls), n)  # served from the cache
        t = db.get_task(self.conn, "demo", "feat")
        db.log_event(self.conn, "demo", "review", t["id"], {})
        gitlinks.task_code(self.conn, "demo", "feat", self.repo)
        self.assertGreater(len(calls), n)

    def test_batch_counts_cost_one_call_when_nothing_moved(self):
        calls = self.count_git()
        gitlinks.project_code(self.conn, "demo", self.repo)
        db.log_event(self.conn, "demo", "note", None, {})  # new signature
        del calls[:]
        d = gitlinks.project_code(self.conn, "demo", self.repo)
        self.assertEqual(d["tasks"]["feat"]["commits"], 2)
        self.assertEqual([a[0] for a in calls], ["for-each-ref"])

    def test_git_runs_with_a_timeout(self):
        seen = []
        real = subprocess.run

        def run(*a, **kw):
            seen.append(kw.get("timeout"))
            return real(*a, **kw)
        with mock.patch.object(subprocess, "run", run):
            gitlinks.task_code(self.conn, "demo", "feat", self.repo)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {gitlinks.GIT_TIMEOUT})

    def test_timeout_becomes_a_reason(self):
        gitlinks.repo_for(self.conn, "demo", self.repo)  # cache the repo

        def slow(*a, **kw):
            raise subprocess.TimeoutExpired(a[0], kw.get("timeout"))
        with mock.patch.object(subprocess, "run", slow):
            d = gitlinks.task_code(self.conn, "demo", "feat", self.repo)
        self.assertFalse(d["available"])
        self.assertIn("timed out", d["reason"])
        with gitops.time_limit(1), mock.patch.object(subprocess, "run", slow):
            with self.assertRaises(GitError):
                gitops.run_git(self.repo, "status")


class ValidRefTest(unittest.TestCase):
    def test_valid_ref(self):
        for ok in ("main", "pm/task-git-links", "squad/ui", "release-1.2",
                   "feature/x_y"):
            self.assertTrue(gitlinks.valid_ref(ok), ok)
        for bad in ("", "-x", "--output=x", "a..b", "a b", "a//b", "a/",
                    "a.", "x.lock", "a@{1}", "/abs", ".hidden", "a/.b",
                    "a\nb", None, "x" * 300):
            self.assertFalse(gitlinks.valid_ref(bad), bad)


if __name__ == "__main__":
    unittest.main()
