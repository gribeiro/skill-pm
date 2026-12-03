"""A launched worker's end wakes the PM (pmtool/workers_ended.py,
``needs_pm.workers_ended``, pmtool/request_wait.py): a running ``pm request
wait`` returns within 2 seconds of a ``pm worker launch`` worker ending,
says which task, model and runner, how it ended and how many commits its
branch has; it only reads (no refresh, no run closed); it wakes once per
ended worker; ``pm worker ps`` closing a failed run, or ``pm run finish``,
clears it; state files are read defensively; the model and runner it
prints are quoted for an agent reader.

The runner is a fake ``codex`` (``PM_CODEX_BIN``): a small Python script
that sleeps, may commit, and exits with the code it is told. No real
codex, claude or provider, no network; every worker is killed at the end.
"""

import json
import os
import re
import sys
import time
from unittest import mock

from pmtool import (db, needs_pm, ref_fence, requests_store as rs, runs,
                    workers_ended, worker_runtime)
from tests import test_status_line_fence as fence
from tests.test_roadmap import ACTORS, clean_env
from tests.test_worker_runtime import WorkerCase

FAKE_CODEX = r'''#!%(python)s
"""Fake codex: reads the brief, sleeps FAKE_SLEEP seconds, commits when
FAKE_COMMIT is 1, exits FAKE_EXIT."""
import os, subprocess, sys, time
sys.stdin.read()
print("fake codex started", flush=True)
if sys.argv[1:3] == ["login", "status"]:  # the launch's login check: logged in
    sys.exit(0)
time.sleep(float(os.environ.get("FAKE_SLEEP", "1")))
if os.environ.get("FAKE_COMMIT") == "1":
    with open("work.txt", "w") as f:
        f.write("done\n")
    subprocess.run(["git", "add", "work.txt"], check=True)
    subprocess.run(["git", "commit", "-q", "-m", "worker commit"], check=True)
print("fake codex done", flush=True)
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
'''

LINE = ("worker %s (gpt-6.2-sol, codex) ended with %s (exit %s): run pm "
        "worker ps --json, then review it")


class EndedCase(WorkerCase):
    def setUp(self):
        super().setUp()
        # The user at a terminal (no agent marker): text as written.
        env = mock.patch.dict(os.environ, clean_env(ACTORS["user"]),
                              clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.codex = os.path.join(self.tmp, "bin", "codex")
        with open(self.codex, "w") as f:
            f.write(FAKE_CODEX % {"python": sys.executable})
        os.chmod(self.codex, 0o755)
        os.environ["PM_CODEX_BIN"] = self.codex
        self.pm("model", "add", "gpt-6.2-sol", "--preset", "codex",
                "--model-id", "gpt-6.2-sol")
        self.pm("task", "add", "t2", "Task two")

    def launch_codex(self, slug="t1", sleep=1.0, code=0, commit=True):
        os.environ.update(FAKE_SLEEP=str(sleep), FAKE_EXIT=str(code),
                          FAKE_COMMIT="1" if commit else "0")
        d = self.pj("worker", "launch", slug, "--model", "gpt-6.2-sol",
                    "--brief", self.brief)
        self.pids.append(d["pid"])
        return d

    def exit_file(self, slug="t1", run=1):
        return os.path.join(worker_runtime.run_dir("demo", slug, run),
                            "exit.json")

    def wrapper_gone(self, pid):
        """The wrapper has exited (and been reaped, so no zombie)."""
        from pmtool import squad_runtime
        proc = squad_runtime._CHILDREN.get(pid)
        if proc is not None:
            return proc.poll() is not None
        return not squad_runtime.pid_exists(pid)

    def ended(self, d):
        self.wait_for(lambda: os.path.exists(self.exit_file(d["slug"])))
        self.wait_for(lambda: self.wrapper_gone(d["pid"]))

    def wait_json(self, *argv):
        rc, out, err = self.run_pm(*self.P, "--json", "request", "wait",
                                   *argv)
        self.assertIn(rc, (0, 1), err)
        return rc, json.loads(out)

    def wait_text(self, *argv):
        rc, out, err = self.run_pm(*self.P, "request", "wait", *argv)
        self.assertIn(rc, (0, 1), err)
        return rc, out

    def listed(self):
        conn = db.connect()
        try:
            return needs_pm.check(conn, "demo")["workers_ended"]
        finally:
            conn.close()

    def open_run(self, slug="t1"):
        return [r["run"] for r in self.pj("run", "list", slug)["runs"]
                if r["finished"] is None]


class WakeTest(EndedCase):
    def test_end_wakes_a_running_wait_within_two_seconds(self):
        d = self.launch_codex(sleep=1.0)
        self.assertFalse(os.path.exists(self.exit_file()))
        rc, out = self.wait_json("--interval", "0.2", "--timeout", "30")
        back = time.time()
        self.assertEqual((rc, out["result"]), (0, "waiting"), out)
        lag = back - os.stat(self.exit_file()).st_mtime
        self.assertLess(lag, 2.0, "woke %.2fs after the worker ended" % lag)
        self.assertGreater(out["waited_seconds"], 0.1, out)  # it did wait
        item, = out["needs_pm"]["workers_ended"]
        self.assertEqual(item, {
            "slug": "t1", "run": 1, "model": "gpt-6.2-sol",
            "runner": "codex", "status": "ended", "exit_code": 0,
            "commits": 1, "transcript": d["transcript"]})
        self.assertEqual(out["needs_pm"]["count"], 1)
        # Read only: the state still says running and the run is open.
        self.assertEqual(worker_runtime.read_state("demo", "t1")["status"],
                         "running")
        self.assertEqual(self.open_run(), [1])

        # Not twice for the same worker; pm status still shows it.
        self.ended(d)
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)
        self.assertEqual(self.pj("status")["needs_pm"]["workers_ended"],
                         [item])
        # pm worker ps notices the clean exit: still open for review.
        self.assertEqual(self.row()["status"], "exited")
        self.assertEqual([i["status"] for i in self.listed()], ["exited"])
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)
        # pm run finish on the reviewed run clears it.
        self.pm("run", "finish", "t1", "--outcome", "ok", "--no-archive")
        self.assertEqual(self.listed(), [])
        self.assertNotIn("needs_pm", self.pj("status"))

    def test_failed_worker_says_how_and_ps_clears_it(self):
        d = self.launch_codex(sleep=0.2, code=3, commit=False)
        rc, text = self.wait_text("--interval", "0.2", "--timeout", "30")
        self.assertEqual(rc, 0, text)
        lines = text.rstrip("\n").split("\n")
        self.assertEqual(lines[0], LINE % ("t1", "0 commits", 3))
        self.assertEqual(lines[-1], "Run pm worker ps --json and review "
                         "each ended worker, then run pm request wait "
                         "again.")
        self.ended(d)
        self.assertEqual(self.open_run(), [1])  # the wait closed nothing
        # pm worker ps closes the failed run: nothing is listed after.
        r = self.row()
        self.assertEqual((r["status"], r["stop_reason"], r["run_closed"]),
                         ("failed", "error", 1))
        self.assertEqual(self.open_run(), [])
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)

    def test_running_worker_costs_a_stat_and_no_git(self):
        d = self.launch_codex(sleep=60)
        stats = mock.Mock(wraps=workers_ended._exists)
        no_git = mock.Mock(side_effect=AssertionError("git while running"))
        with mock.patch.object(workers_ended, "_exists", stats), \
                mock.patch.object(workers_ended, "commits", no_git):
            rc, out = self.wait_json("--interval", "0.2", "--timeout", "1")
        self.assertEqual((rc, out["result"]), (1, "timeout"), out)
        no_git.assert_not_called()
        # About one stat per interval of the one running worker's exit
        # file (and one per full check).
        self.assertGreaterEqual(stats.call_count, 3)
        self.assertTrue(all(c.args == (self.exit_file(),)
                            for c in stats.call_args_list))
        self.assertEqual(self.listed(), [])
        self.pm("worker", "stop", "t1")  # closes its run: abandoned
        self.wait_for(lambda: self.wrapper_gone(d["pid"]))
        self.assertEqual(self.listed(), [])

    def test_wakes_once_per_ended_worker(self):
        d1 = self.launch_codex("t1", sleep=0.1)
        self.ended(d1)
        rc, out = self.wait_json("--timeout", "0")
        self.assertEqual([i["slug"] for i in
                          out["needs_pm"]["workers_ended"]], ["t1"])
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)
        self.assertEqual(self.wait_json("--timeout", "0.5", "--interval",
                                        "0.1")[0], 1)
        d2 = self.launch_codex("t2", sleep=0.1)
        self.ended(d2)
        rc, out = self.wait_json("--timeout", "0")
        self.assertEqual(rc, 0)
        self.assertEqual([i["slug"] for i in
                          out["needs_pm"]["workers_ended"]], ["t1", "t2"])
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)


class StateFilesTest(EndedCase):
    """Hand-written state files: no process is started."""

    def state(self, slug, run, status="running", exit=None, **kw):
        rdir = worker_runtime.run_dir("demo", slug, run)
        os.makedirs(rdir, exist_ok=True)
        ex = os.path.join(rdir, "exit.json")
        if exit is not None:
            with open(ex, "w") as f:
                f.write(exit if isinstance(exit, str) else json.dumps(exit))
        st = {"slug": slug, "run": run, "model": "gpt-6.2-sol",
              "runner": "codex", "status": status, "exit_file": ex,
              "transcript": os.path.join(rdir, "transcript.log"),
              "worktree": os.path.join(self.tmp, "no-such-worktree"),
              "branch": "pm/" + slug}
        st.update(kw)
        worker_runtime.write_state("demo", slug, st)
        return st

    def start(self, slug, n=1):
        conn = db.connect()
        try:
            for _ in range(n):
                runs.start_run(conn, "demo", slug, model="gpt-6.2-sol",
                               force=True)
        finally:
            conn.close()

    def raw(self, name, text):
        os.makedirs(worker_runtime.worker_dir("demo"), exist_ok=True)
        with open(os.path.join(worker_runtime.worker_dir("demo"), name),
                  "w") as f:
            f.write(text)

    def test_reads_state_files_defensively(self):
        for slug in ("t3", "t4", "t5", "t6"):
            self.pm("task", "add", slug, "Task " + slug)
        self.start("t1")
        self.start("t2")
        self.start("t3", 2)
        self.start("t4")
        self.start("t5")
        # An unknown stop reason (a later pm's time_limit) on a failed
        # state whose run is still open: ended.
        self.state("t1", 1, status="failed", stop_reason="time_limit",
                   exit_code=None)
        # Running, exit file torn: ended, exit code not known.
        self.state("t2", 1, exit="{not json")
        # Its run 1 was superseded by run 2.
        self.state("t3", 1, exit={"returncode": 0})
        # Running with no exit file yet; and one with no exit_file at all.
        self.state("t4", 1)
        self.state("t5", 1, exit_file=None)
        # A state for a task with no run, one for no task, junk files.
        self.state("t6", 1, exit={"returncode": 0})
        self.state("gone", 1, exit={"returncode": 0})
        self.raw("junk.json", "{nope")
        self.raw("list.json", "[1, 2]")
        self.raw(".t1.json.abc.tmp", "{}")
        self.raw("notes.txt", "hi")
        self.raw("t7.json", json.dumps({"run": "one", "status": "exited"}))
        got = {i["slug"]: i for i in self.listed()}
        self.assertEqual(sorted(got), ["t1", "t2"])
        self.assertEqual((got["t1"]["status"], got["t1"]["exit_code"]),
                         ("ended", None))
        self.assertEqual((got["t2"]["status"], got["t2"]["exit_code"],
                          got["t2"]["commits"]), ("ended", None, None))
        rc, text = self.wait_text("--timeout", "0")
        self.assertEqual(rc, 0)
        self.assertIn("worker t1 (gpt-6.2-sol, codex) ended with an unknown "
                      "number of commits (no exit code)", text)

    def test_no_worker_folder_no_statement(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        seen = []
        conn.set_trace_callback(seen.append)
        self.assertEqual(workers_ended.for_needs_pm(conn, "demo"), [])
        self.assertEqual(workers_ended.watch_paths("demo"), [])
        self.assertEqual(seen, [])

    def test_told_ones_shown_again_when_woken_for_something_else(self):
        self.start("t1")
        self.state("t1", 1, status="exited", exit_code=0)
        self.assertEqual(self.wait_json("--timeout", "0")[0], 0)
        self.assertEqual(self.wait_json("--timeout", "0")[0], 1)
        conn = db.connect()
        try:
            rs.add_request(conn, "demo", "Please look at the login page")
        finally:
            conn.close()
        rc, out = self.wait_json("--timeout", "0")
        self.assertEqual(rc, 0)
        n = out["needs_pm"]
        self.assertEqual(n["count"], 1)
        self.assertEqual(len(n["requests"]), 1)
        self.assertEqual([(i["slug"], i["counts"])
                          for i in n["workers_ended"]], [("t1", False)])
        rc, text = self.wait_text("--timeout", "0")
        self.assertIn(LINE % ("t1", "an unknown number of commits", 0),
                      text)
        self.assertNotIn("review each ended worker", text)

    def test_told_record_keeps_only_open_runs(self):
        self.start("t1")
        self.state("t1", 1, status="exited", exit_code=0)
        self.assertEqual(self.wait_json("--timeout", "0")[0], 0)
        self.pm("run", "finish", "t1", "--outcome", "ok", "--no-archive")
        self.start("t2")
        self.state("t2", 1, status="exited", exit_code=0)
        self.assertEqual(self.wait_json("--timeout", "0")[0], 0)
        conn = db.connect()
        try:
            self.assertEqual(workers_ended._told_keys(conn, "demo"),
                             {"t2#1"})
        finally:
            conn.close()

    def test_model_and_runner_from_the_state_file_are_quoted(self):
        self.start("t1")
        self.state("t1", 1, status="exited", exit_code=0,
                   model=fence.hostile("MODEL"),
                   runner=fence.hostile("RUNNER"))
        with mock.patch.dict(os.environ, clean_env(ACTORS["pm"]),
                             clear=True):
            for argv in (("request", "wait", "--timeout", "0"),
                         ("status",)):
                with self.subTest(argv=argv):
                    rc, out, err = self.run_pm(*self.P, *argv)
                    self.assertEqual(rc, 0, err)
                    self.assert_quoted(out, ["MODEL", "RUNNER"])
            self.assertEqual(self.wait_json("--timeout", "0")[0], 1)
        # The user reads it as written; --json is data.
        n = self.pj("status")["needs_pm"]["workers_ended"][0]
        self.assertEqual(n["model"], fence.hostile("MODEL"))

    def assert_quoted(self, out, needles):
        rest, fenced = fence.split_fences(out)
        text = fence.outside("\n".join(rest))
        self.assertNotIn(fence.INJECT, text, out)
        self.assertNotIn("`", text, out)
        for ch in fence.BIDI + "\r\x1b":
            self.assertNotIn(ch, text, repr(ch))
        for i, line in enumerate(rest):
            self.assertFalse(line.lower().startswith("pm:"), line)
        quoted = re.findall(r"“([^”\n]*)”", out)
        for n in needles:
            self.assertTrue(any(n in q for q in quoted), (n, out))
        self.assertIn(ref_fence.QUOTED, out)

    def test_every_kind_still_decided(self):
        self.assertIn("workers_ended", needs_pm.TEXT_DECISIONS)
        self.assertIn("workers_ended", needs_pm.WORDED)
        self.assertIn("workers_ended", [k for k, _ in needs_pm.KINDS])
