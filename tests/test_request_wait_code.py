"""``pm request wait`` follows pm's own code (``pmtool/request_wait_code.py``)
and every kind of ``needs_pm`` is shown (``pmtool/needs_pm.py``).

The end-to-end tests run a temp copy of ``pmtool`` and ``bin/pm`` (a git
checkout of its own) as the PM would: a ``pm request wait`` started in the
background, then a "merge" that changes the copy's code under it. No real
claude session is started; the database is the test's temp one."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from pmtool import checkout_lock, needs_pm, request_wait
from pmtool import request_wait_code as rwc
from tests.test_cli import commit, git
from tests.test_request_wait import Base, FakeClock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MADE_UP_KIND = '''

def _made_up_for_the_test(conn, project, hint, data):
    return [{"title": "a made-up thing to handle", "id": 7}]


KINDS = KINDS + (("made_up_kind", _made_up_for_the_test),)
'''


def copy_pm(dest):
    """A copy of pm (``pmtool/``, ``bin/``) in a git checkout of its own."""
    os.makedirs(dest)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(os.path.join(ROOT, "pmtool"), os.path.join(dest, "pmtool"),
                    ignore=ignore)
    shutil.copytree(os.path.join(ROOT, "bin"), os.path.join(dest, "bin"),
                    ignore=ignore)
    subprocess.run(["git", "init", "-q", dest], check=True)
    return dest


def append(path, text):
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)
    st = os.stat(path)  # a new mtime even on a coarse clock
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))


class CodeWatchTest(unittest.TestCase):
    """The watch alone, on a small package in a temp checkout."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="pm-rwc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.pkg = os.path.join(self.tmp, "pmtool")
        os.makedirs(os.path.join(self.pkg, "static"))
        for name in ("a.py", "b.py", "static/page.js"):
            with open(os.path.join(self.pkg, name), "w") as f:
                f.write("x = 1\n")
        self.gd = os.path.join(self.tmp, ".git")

    def watch(self):
        return rwc.CodeWatch(self.pkg, settle_s=3.0, every_s=60.0)

    def test_unchanged_code_never_counts(self):
        w = self.watch()
        for t in (0, 10, 100):
            self.assertIsNone(w.changed(t))
        self.assertFalse(w.pending())
        # Only the board's page changed: the wait loads none of it.
        append(os.path.join(self.pkg, "static", "page.js"), "//\n")
        self.assertIsNone(w.changed(200))
        self.assertFalse(w.differs())

    def test_a_change_counts_once_the_same_files_settled(self):
        w = self.watch()
        append(os.path.join(self.pkg, "a.py"), "y = 2\n")
        self.assertTrue(w.differs())
        self.assertIsNone(w.changed(10))       # seen
        self.assertTrue(w.pending())
        self.assertTrue(w.due(10.5))           # looks again soon
        self.assertIsNone(w.changed(12))       # not 3 s yet
        append(os.path.join(self.pkg, "b.py"), "z = 3\n")
        self.assertIsNone(w.changed(14))       # changed again: start over
        self.assertIsNone(w.changed(16))
        self.assertEqual(w.changed(17), "pm's code changed on disk since "
                         "this wait started (2 files)")

    def test_not_while_a_merge_is_in_progress(self):
        w = self.watch()
        append(os.path.join(self.pkg, "a.py"), "y = 2\n")
        with open(os.path.join(self.gd, "MERGE_HEAD"), "w") as f:
            f.write("0" * 40 + "\n")
        for t in (0, 10, 100):
            self.assertIsNone(w.changed(t))
        self.assertEqual(w.waiting, "a git merge is in progress")
        os.remove(os.path.join(self.gd, "MERGE_HEAD"))
        self.assertIsNone(w.changed(101))
        self.assertIsNotNone(w.changed(105))

    def test_not_while_pm_merge_holds_the_checkout(self):
        w = self.watch()
        append(os.path.join(self.pkg, "a.py"), "y = 2\n")
        with checkout_lock.busy(self.tmp):
            # The lock is per process: ask from another one, as the wait is.
            out = subprocess.run(
                [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
                 "from pmtool import checkout_lock as c; "
                 "print(c.unsettled(%r))" % (ROOT, self.gd)],
                capture_output=True, text=True)
            self.assertEqual(out.stdout.strip(),
                             "pm merge is working in the checkout")
            with mock.patch.object(rwc.checkout_lock, "unsettled",
                                   lambda gd: out.stdout.strip()):
                self.assertIsNone(w.changed(0))
                self.assertIsNone(w.changed(50))
        self.assertIsNone(w.changed(51))
        self.assertIsNotNone(w.changed(60))

    def test_can_exec_only_as_bin_pm(self):
        self.assertTrue(rwc.can_exec(rwc.BIN_PM))
        self.assertFalse(rwc.can_exec(os.path.join(ROOT, "pmtool",
                                                   "__main__.py")))
        self.assertFalse(rwc.can_exec(sys.argv[0]))


class WaitEndsOnACodeChange(Base):
    """``request_wait.wait`` with a code watch, on a fake clock."""

    def test_ends_with_code_changed_only_once_settled(self):
        import tempfile
        tmp = tempfile.mkdtemp(prefix="pm-rwc-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        pkg = os.path.join(tmp, "pmtool")
        os.makedirs(pkg)
        with open(os.path.join(pkg, "a.py"), "w") as f:
            f.write("x = 1\n")
        merge_head = os.path.join(tmp, ".git", "MERGE_HEAD")
        w = rwc.CodeWatch(pkg, settle_s=3.0, every_s=60.0)

        def merge(n):
            if n == 2:   # a merge starts and changes the code
                open(merge_head, "w").close()
                append(os.path.join(pkg, "a.py"), "y = 2\n")
            if n == 6:   # ... and finishes
                os.remove(merge_head)
        fc = FakeClock(merge)
        out = request_wait.wait(self.conn(), "demo", timeout=600,
                                interval=20, clock=fc.clock, sleep=fc.sleep,
                                code_watch=w)
        self.assertEqual((out["result"], out["code"]), ("code_changed", 4))
        self.assertIn("pm's code changed on disk", out["why"])
        self.assertNotIn("needs_pm", out)
        # The code looked at every 60 s (nothing committed): the merge seen
        # at 60, looked at every 3 s until it ended (69), then settled 3 s.
        self.assertEqual(fc.t, 72)

    def test_no_watch_no_change(self):
        out, fc = self.wait(timeout=60, interval=20)
        self.assertEqual(out["code"], 1)


class FollowsTheNewCode(Base):
    """A real ``pm request wait`` on a temp copy of pm, whose code changes
    under it."""

    def setUp(self):
        super().setUp()
        self.pm = copy_pm(os.path.join(self.tmp, "pmcopy"))
        self.trace = os.path.join(self.tmp, "trace.txt")
        self.env = dict(os.environ, PM_REQUEST_WAIT_SETTLE_S="0.3",
                        PM_REQUEST_WAIT_CODE_EVERY="0.2",
                        PM_REQUEST_WAIT_TRACE=self.trace)
        self.env.pop(rwc.RESTARTS_ENV, None)

    def start(self, *extra, json_out=True, timeout="60", env=None):
        argv = [sys.executable, os.path.join(self.pm, "bin", "pm")]
        argv += (["--json"] if json_out else []) + list(self.P) + [
            "request", "wait", "--timeout", timeout, "--interval", "0.2"]
        argv += list(extra)
        p = subprocess.Popen(argv, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True,
                             env=dict(self.env, **(env or {})),
                             cwd=self.tmp)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.err = []
        t = threading.Thread(target=lambda: self.err.extend(p.stderr),
                             daemon=True)
        t.start()
        self.err_thread = t
        self.until(lambda: self.watching() >= 1, "the wait to start")
        return p

    def watching(self):
        try:
            with open(self.trace, encoding="utf-8") as f:
                return sum(1 for line in f if line.startswith("watching"))
        except OSError:
            return 0

    def until(self, cond, what, limit=60):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail("timed out waiting for %s; stderr: %s"
                  % (what, "".join(self.err)))

    def finish(self, p, limit=60):
        out, _ = p.communicate(timeout=limit)
        self.err_thread.join(5)
        return p.returncode, out, "".join(self.err)

    def code(self, name):
        return os.path.join(self.pm, "pmtool", name)

    def test_follows_a_change_then_reports_what_arrives(self):
        p = self.start()
        pid = p.pid
        append(self.code("needs_pm.py"), "\n# merged while it waited\n")
        # It re-executed itself on the new code: the same process.
        self.until(lambda: self.watching() >= 2, "the wait to re-execute")
        self.assertIsNone(p.poll())
        self.assertEqual(p.pid, pid)
        self.assertIn("waiting on with the new code", "".join(self.err))
        rid = self.add("Arrived after the merge", "--no-assistant")
        rc, out, err = self.finish(p)
        d = json.loads(out)
        self.assertEqual((rc, d["result"], d["restarts"]), (0, "waiting", 1),
                         err)
        self.assertEqual([r["id"] for r in d["needs_pm"]["requests"]], [rid])
        self.assertLess(d["timeout"], 60)  # only the time that was left

    def test_a_wait_started_before_a_new_kind_reports_it(self):
        p = self.start()
        append(self.code("needs_pm.py"), MADE_UP_KIND)
        rc, out, err = self.finish(p)
        d = json.loads(out)
        self.assertEqual((rc, d["result"]), (0, "waiting"), err)
        self.assertIn("pm's code changed on disk", d["updated"])
        self.assertEqual(d["needs_pm"]["made_up_kind"],
                         [{"title": "a made-up thing to handle", "id": 7}])
        self.assertEqual(self.watching(), 1)  # reported, not re-executed

    def test_a_new_kind_in_text(self):
        p = self.start(json_out=False)
        append(self.code("needs_pm.py"), MADE_UP_KIND)
        rc, out, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertIn("made up kind: a made-up thing to handle", out)
        self.assertIn("Handle each made up kind, then run pm request wait "
                      "again.", out)

    def test_waits_for_the_checkout_to_settle(self):
        merge_head = os.path.join(self.pm, ".git", "MERGE_HEAD")
        p = self.start()
        open(merge_head, "w").close()
        append(self.code("needs_pm.py"), "\n# half merged\n")
        time.sleep(2.0)
        self.assertIsNone(p.poll())
        self.assertEqual(self.watching(), 1)   # still the old code
        os.remove(merge_head)
        self.until(lambda: self.watching() >= 2, "the wait to re-execute")
        p.kill()

    def test_a_new_build_that_cannot_start(self):
        p = self.start()
        append(self.code("needs_pm.py"),
               "\nraise ImportError('a broken build for the test')\n")
        rc, out, err = self.finish(p)
        d = json.loads(out)
        self.assertEqual((rc, d["result"], d["code"]), (4, "code_changed", 4),
                         err)
        self.assertIn("a broken build for the test", d["error"])
        self.assertEqual(self.watching(), 1)   # never re-executed

    def test_a_new_build_that_cannot_start_in_text(self):
        p = self.start(json_out=False)
        append(self.code("request_wait.py"),
               "\nraise ImportError('a broken build for the test')\n")
        rc, out, err = self.finish(p)
        self.assertEqual(rc, 4, err)
        self.assertTrue(out.startswith("pm was updated, but the new code "
                                       "does not start ("), out)
        self.assertIn("a broken build for the test", out)
        self.assertTrue(out.rstrip().endswith(
            "fix it, then start pm request wait again"), out)

    def test_never_more_than_the_most_restarts(self):
        p = self.start(env={rwc.RESTARTS_ENV: str(rwc.MAX_RESTARTS)})
        append(self.code("needs_pm.py"), "\n# one update too many\n")
        rc, out, err = self.finish(p)
        d = json.loads(out)
        self.assertEqual((rc, d["result"], d["restarts"]),
                         (4, "code_changed", rwc.MAX_RESTARTS), err)
        self.assertEqual(self.watching(), 1)

    def test_in_process_it_exits_instead(self):
        # Not started as bin/pm (a test calling cli.main): exit 4, no exec.
        with mock.patch.object(rwc.CodeWatch, "changed",
                               lambda self, now: "pm's code changed on disk "
                               "since this wait started (1 file)"):
            rc, out, err = self.rc("--json", "request", "wait", "--timeout",
                                   "30", "--interval", "0.05")
        d = json.loads(out)
        self.assertEqual((rc, d["result"]), (4, "code_changed"), err)
        rc, out, err = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 1)


class EveryKindIsShown(Base):
    """``needs_pm`` lists every kind present, from the data."""

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--base", "main", "--test-cmd",
                "true")
        self.ok(*self.P, "task", "add", "feat", "Add feature", "--detail",
                "Done when: feat.txt exists.")
        self.ok(*self.P, "task", "move", "feat", "in_progress", "--branch",
                "pm/feat", "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-feat")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/feat", "main")
        commit(wt, "feat.txt", "f\n")
        self.ok(*self.P, "run", "start", "feat")
        kinds = needs_pm.KINDS + (("made_up_kind", lambda *a: [
            {"title": "a made-up thing to handle"}]),)
        p = mock.patch.object(needs_pm, "KINDS", kinds)
        p.start()
        self.addCleanup(p.stop)

    COMMANDS = (("status",), ("next",), ("review", "feat", "--no-tests"),
                ("run", "finish", "feat", "--outcome", "ok"),
                ("merge", "feat", "--no-tests"))

    def test_every_decorated_command_shows_it(self):
        self.assertEqual(needs_pm.COMMANDS[0],
                         "pmtool.milestone_cli.cmd_status")
        rid = self.add("Ship the export first", "--no-assistant")
        for i, argv in enumerate(self.COMMANDS):
            with self.subTest(argv=argv):
                rc, out, err = self.rc(*argv)
                self.assertEqual(rc, 0, err)
                first = out.splitlines()[0]
                self.assertIn("request #%d" % rid, first)
                self.assertIn("made up kind: a made-up thing to handle",
                              first)
                self.assertIn("handle each made up kind", first)
                if i < 3:  # run finish and merge happen once
                    d = self.pj(*argv)
                    self.assertEqual(d["needs_pm"]["made_up_kind"],
                                     [{"title": "a made-up thing to handle"}])
                    self.assertEqual(d["needs_pm"]["count"], 2)

    def test_each_kind_present_is_in_the_text(self):
        n = {"count": 6, "answers": [], "requests": [
            {"id": 4, "reason": "x", "goal": None, "minutes": 1,
             "body": "b"}],
            "from_user": [{"slug": "a", "title": "A"}],
            "roadmap_to_plan": [{"id": 2, "title": "Phones"}],
            "squads": [{"squad": "api", "unread": 1, "first": 1,
                        "last": 1}],
            "made_up_kind": [{"slug": "thing-one"}, {"id": 9}],
            "another_new_kind": ["plain words"]}
        line = needs_pm.summary_line(n)
        for text in ("request #4", "task a filed", "roadmap goal #2",
                     "squad api", "made up kind: thing-one, 9",
                     "another new kind: plain words",
                     "handle each made up kind",
                     "handle each another new kind"):
            self.assertIn(text, line)
        text = request_wait.fmt({"code": 0, "needs_pm": n}, "demo")
        for t in ("made up kind: thing-one", "made up kind: 9",
                  "another new kind: plain words",
                  "handle each another new kind, then run pm request wait "
                  "again."):
            self.assertIn(t, text)
        self.assertEqual(needs_pm.other_kinds({"count": 0, "x": []}), [])


class SkillText(unittest.TestCase):
    def test_skill_says_what_each_exit_means_and_when_to_restart(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
                  encoding="utf-8") as f:
            s = f.read()
        part = s[s.index("### Requests while you work"):
                 s.index("### Plan a goal request")]
        for text in ("**What each exit means:**", "0: something waits",
                     "1: nothing came before the timeout",
                     "3: your session is gone",
                     "4: pm was updated and the wait could not follow",
                     "After `pm merge` a running wait takes care of itself",
                     "start it again after every exit"):
            self.assertIn(text, part)
        table = s[s.index("## The `pm` CLI"):s.index("## 0. Orient first")]
        self.assertIn("4 when pm was updated", table)


if __name__ == "__main__":
    unittest.main()
