"""``pm worker launch|ps|logs|stop`` and ``pm recover`` against fake
runners.

No real claude, codex or provider is started and nothing touches the
network: every runner is a small Python script written into the test's
temp dir (``PM_CLAUDE_BIN`` / ``PM_CODEX_BIN`` / ``options.command``).
"""

import io
import json
import os
import signal
import sqlite3
import sys
import time
from contextlib import closing
from unittest import mock

from pmtool import db, model_registry, runs, squad_runtime, text_mask
from tests.test_cli import CLITestCase, git
from tests.test_model_registry import PLANTED, safe

FAKE = r'''#!%(python)s
"""Fake runner: records argv/cwd/env names, then acts per FAKE_MODE."""
import json, os, signal, subprocess, sys, time

if sys.argv[1:3] == ["login", "status"]:  # the codex login check
    sys.exit(int(os.environ.get("FAKE_LOGIN", "0")))
rec = os.environ.get("FAKE_RECORD")
key_var = os.environ.get("FAKE_KEY_VAR", "OPENAI_API_KEY")
planted = os.environ.get("FAKE_EXPECT_KEY")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({
            "argv": sys.argv, "cwd": os.getcwd(),
            "env_names": sorted(os.environ),
            "key_ok": bool(planted) and os.environ.get(key_var) == planted,
            "stdin": sys.stdin.read() if os.environ.get("FAKE_READ_STDIN")
                     else None,
            "pid": os.getpid()}) + "\n")
mode = os.environ.get("FAKE_MODE", "commit")
# Before any output: tests stop the runner once they see it started.
if mode == "ignore_int":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
else:
    signal.signal(signal.SIGINT, lambda s, f: sys.exit(130))
print("fake runner started", flush=True)
release = os.environ.get("FAKE_RELEASE")
if release:
    deadline = time.monotonic() + 15
    while not os.path.exists(release) and time.monotonic() < deadline:
        time.sleep(0.05)
    if not os.path.exists(release):
        sys.exit(4)
if mode == "no_commit":
    sys.exit(0)
if mode == "commit":
    with open("work.txt", "w") as f:
        f.write("done\n")
    subprocess.run(["git", "add", "work.txt"], check=True)
    subprocess.run(["git", "commit", "-q", "-m", "worker commit"], check=True)
    print("committed", flush=True)
    sys.exit(0)
if mode == "fail":
    print("something broke", file=sys.stderr, flush=True)
    sys.exit(3)
if mode == "leak":
    print("my key is " + os.environ.get(key_var, ""), flush=True)
    sys.exit(0)
if mode in ("stream", "max_turns"):
    def out(ev):
        sys.stdout.write(json.dumps(ev) + "\n")
        sys.stdout.flush()
    out({"type": "system", "subtype": "init", "session_id": "s1",
         "model": "fake", "permissionMode": "dontAsk"})
    out({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Working on the task."}]}})
    ok = mode == "stream"
    out({"type": "result", "subtype": "success" if ok else "error_max_turns",
         "is_error": not ok, "num_turns": 4, "total_cost_usd": 0.5,
         "terminal_reason": "completed" if ok else "max_turns",
         "result": "all done", "permission_denials": []})
    sys.exit(0 if ok else 1)
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    time.sleep(0.1)
'''


class WorkerCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        self.fake = os.path.join(bindir, "fake-runner")
        with open(self.fake, "w") as f:
            f.write(FAKE % {"python": sys.executable})
        os.chmod(self.fake, 0o755)
        self.record = os.path.join(self.tmp, "record.jsonl")
        env = mock.patch.dict(os.environ, {
            "HOME": self.home, "PM_HOME": os.path.join(self.tmp, "state"),
            "PM_CLAUDE_BIN": self.fake, "PM_CODEX_BIN": self.fake,
            "FAKE_RECORD": self.record, "FAKE_MODE": "commit"})
        env.start()
        self.addCleanup(env.stop)
        self.pids = []
        self.addCleanup(self._kill_all)
        self.repo = self.make_repo()
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--base", "main",
                "--test-cmd", "python3 -m unittest")
        self.ok(*self.P, "task", "add", "t1", "Task one")
        self.ok(*self.P, "model", "add", "local", "--provider", "command",
                "--model-id", "qwen-coder", "--runner", "command",
                "--option", "command=" + json.dumps(
                    [self.fake, "--wt", "{worktree}", "--brief",
                     "{brief_file}", "--model", "{model}", "x;$HOME"]))
        self.ok(*self.P, "project", "set", "--worker-model", "local")
        self.brief = os.path.join(self.tmp, "brief.txt")
        with open(self.brief, "w") as f:
            f.write("Do task one. Commit on pm/t1.\n")

    def _kill_all(self):
        for pid in self.pids:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc = squad_runtime._CHILDREN.pop(pid, None)
            if proc is not None:
                proc.wait(timeout=10)

    @staticmethod
    def own(text):
        """The brief as given, without the knowledge base section pm
        appends (an empty knowledge base still says how to record:
        kb-starts-from-empty; tests/test_kb_brief.py tests that part)."""
        return text.split("\n\n## Knowledge base (pm kb brief)\n")[0] + (
            "\n" if "\n\n## Knowledge base (pm kb brief)\n" in text else "")

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pfail(self, *argv):
        return self.pm_fail(*self.P, *argv)

    def launch(self, *extra):
        d = self.pj("worker", "launch", "t1", "--brief", self.brief, *extra)
        self.pids.append(d["pid"])
        return d

    def records(self):
        try:
            with open(self.record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def wait_for(self, cond, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        raise AssertionError("timed out waiting")

    def row(self):
        rows = self.pj("worker", "ps")["workers"]
        return rows[0] if rows else None

    def wait_ended(self):
        return self.wait_for(lambda: (lambda r: r if r and r["status"] !=
                                      "running" else None)(self.row()))

    def events(self, kind=None):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, limit=500)
                    if kind is None or e["kind"] == kind]
        finally:
            conn.close()

    def worker_finished(self, run=1):
        """Read the database directly, without a PM command observing the exit."""
        def finished():
            with closing(db.connect()) as conn:
                rs = runs.list_runs(conn, "demo", "t1")
                if len(rs) >= run and rs[run - 1]["finished"]:
                    return db.get_task(conn, "demo", "t1"), rs[run - 1]
        return self.wait_for(finished)

    def handoffs(self):
        return [e for e in self.events() if e["kind"] in ("status", "update")
                and "run" in e["data"]]

    def wt(self):
        return os.path.join(self.home, "projects", ".pm-worktrees", "demo",
                            "t1")


class WorkerLaunchTest(WorkerCase):
    def test_command_runner_moves_to_review_without_a_pm_command(self):
        d = self.launch()
        wt = self.wt()
        self.assertEqual((d["runner"], d["model"], d["run"], d["cwd"]),
                         ("command", "local", 1, wt))
        self.assertTrue(d["created_worktree"] and d["created_branch"])
        task, finished = self.worker_finished()
        note = "worker ended (exit 0, 1 commit): ready for review"
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("review", "pm", note))
        self.assertEqual(finished["outcome"], "ok")
        move, = self.handoffs()
        self.assertEqual((move["kind"], move["data"]["from"],
                          move["data"]["to"], move["data"]["run"]),
                         ("status", "in_progress", "review", 1))
        self.assertEqual(move["data"]["changes"]["notes"]["new"], note)
        r = self.wait_ended()
        self.assertEqual((r["status"], r["exit_code"], r["stop_reason"]),
                         ("exited", 0, None))
        rec = self.records()[0]
        self.assertEqual(os.path.realpath(rec["cwd"]), os.path.realpath(wt))
        # Placeholders filled, no shell: "x;$HOME" arrives literally.
        self.assertEqual(rec["argv"][1:], [
            "--wt", wt, "--brief", d["brief_file"], "--model", "qwen-coder",
            "x;$HOME"])
        for name in ("PM_DB", "PM_HOME", "PM_WORKER_TASK", "PM_WORKER_BRIEF",
                     "PM_WORKER_RUN", "PM_WORKER_MODEL"):
            self.assertIn(name, rec["env_names"])
        # The brief lives in the run dir next to the DB, not the worktree.
        self.assertFalse(d["brief_file"].startswith(wt))
        with open(d["brief_file"]) as f:
            self.assertEqual(self.own(f.read()),
                             "Do task one. Commit on pm/t1.\n")
        self.assertEqual(git(wt, "log", "-1", "--format=%s"), "worker commit")
        self.assertEqual(git(wt, "rev-parse", "--abbrev-ref", "HEAD"),
                         "pm/t1")
        self.assertEqual(task["branch"], "pm/t1")
        start = self.events("run_start")[0]["data"]
        self.assertEqual((start["model"], start["runner"], start["pid"],
                          start["transcript"]),
                         ("local", "command", d["pid"], d["transcript"]))
        self.assertEqual(len(self.events("run_finish")), 1)
        self.assertEqual(r["run_closed"], 1)
        logs = self.pj("worker", "logs", "t1")
        self.assertIn("committed", logs["lines"])
        self.assertIn("fake runner started", self.pm("worker", "logs", "t1"))
        # A later ps does not redo the handoff or undo a user move.
        self.pm("task", "move", "t1", "blocked", "--owner", "you")
        self.row()
        self.assertEqual(self.handoffs(), [move])
        self.assertEqual(self.pj("task", "show", "t1")["status"], "blocked")

    def test_no_new_commit_hands_back_the_card_in_progress(self):
        self.launch()
        self.worker_finished()
        os.environ["FAKE_MODE"] = "no_commit"
        d = self.launch()
        self.assertEqual((d["run"], d["created_worktree"], d["cwd"]),
                         (2, False, self.wt()))
        task, finished = self.worker_finished(run=2)
        self.assertEqual(finished["outcome"], "ok")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("in_progress", "pm", "worker ended without a "
                          "commit: look at its worktree"))
        self.row()
        self.assertEqual([(e["kind"], e["data"]["run"]) for e in
                          self.handoffs()], [("update", 2), ("status", 1)])
        self.assertEqual(len(self.events("run_finish")), 2)

    def test_automatic_handoff_does_not_override_a_board_move(self):
        release = os.path.join(self.tmp, "release")
        os.environ["FAKE_RELEASE"] = release
        self.launch()
        self.wait_for(self.records)
        with closing(db.connect()) as conn:
            db.update_task(conn, "demo", "t1", status="blocked", owner="pm",
                           notes="user moved this", writer=text_mask.USER)
            db.update_task(conn, "demo", "t1", status="in_progress",
                           writer=text_mask.USER)
        with open(release, "w"):
            pass
        task, finished = self.worker_finished()
        self.assertEqual(finished["outcome"], "ok")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("in_progress", "pm", "user moved this"))
        self.row()
        self.assertEqual(self.handoffs(), [])

    def test_automatic_handoff_leaves_a_user_owned_card_alone(self):
        release = os.path.join(self.tmp, "release")
        os.environ["FAKE_RELEASE"] = release
        self.launch()
        self.wait_for(self.records)
        with closing(db.connect()) as conn:
            db.update_task(conn, "demo", "t1", owner="you", notes="hold",
                           writer=text_mask.USER)
        with open(release, "w"):
            pass
        task, finished = self.worker_finished()
        self.assertEqual(finished["outcome"], "ok")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("in_progress", "you", "hold"))
        self.assertEqual(self.handoffs(), [])

    def test_brief_on_stdin(self):
        os.environ["FAKE_MODE"] = "fail"
        with mock.patch.object(sys, "stdin", io.StringIO("from stdin\n")):
            d = self.pj("worker", "launch", "t1")
        self.pids.append(d["pid"])
        with open(d["brief_file"]) as f:
            self.assertEqual(self.own(f.read()), "from stdin\n")
        self.wait_ended()

    def test_failure_is_recorded_and_reported(self):
        os.environ["FAKE_MODE"] = "fail"
        self.launch()
        task, finished = self.worker_finished()
        self.assertEqual(finished["outcome"], "failed")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("in_progress", "pm", 'pm worker: exited with an '
                          'error (exit 3): "something broke"'))
        r = self.wait_ended()
        handoff, = self.handoffs()
        self.assertEqual((handoff["kind"], handoff["data"]["run"]),
                         ("update", 1))
        self.assertEqual((r["status"], r["exit_code"], r["stop_reason"]),
                         ("failed", 3, "error"))
        self.assertIn("exited with an error",
                      self.pm("worker", "ps"))
        self.assertEqual(r["run_closed"], 1)
        self.pj("worker", "ps")
        ev = self.events("run_finish")
        self.assertEqual(len(ev), 1)  # recorded once
        # The runner's own last line, quoted (codex-runner-preflight).
        self.assertEqual((ev[0]["data"]["outcome"], ev[0]["data"]["verdict"]),
                         ("failed", "pm worker: exited with an error "
                                    "(exit 3): \"something broke\""))
        self.assertEqual(ev[0]["task_id"], "demo--t1")
        self.assertFalse(self.pj("run", "list", "t1")["run_summary"]["open"])
        rc = self.pj("recover")["tasks"][0]
        self.assertEqual((rc["action"], rc["worker"]["exit_code"]),
                         ("reset", 3))
        self.assertIn("exited with an error (exit 3)", self.pm("recover"))
        self.assertIn("something broke", self.pj("worker", "logs", "t1",
                                                 "--raw")["lines"])

    def test_running_worker_is_left_alone_then_stopped(self):
        os.environ["FAKE_MODE"] = "wait"
        d = self.launch()
        self.wait_for(self.records)
        r = self.row()
        self.assertEqual((r["status"], r["alive"], r["pid"]),
                         ("running", True, d["pid"]))
        rec = self.pj("recover", "--apply")["tasks"][0]
        self.assertEqual((rec["action"], rec["applied"]), ("running", False))
        self.assertEqual(self.pj("task", "show", "t1")["status"],
                         "in_progress")
        self.pfail("worker", "launch", "t1", "--brief", self.brief, "--force")
        s = self.pj("worker", "stop", "t1")
        self.assertEqual((s["was_running"], s["signals"], s["stop_reason"]),
                         (True, ["SIGINT"], "stopped"))
        child = self.records()[0]["pid"]
        self.assertFalse(squad_runtime.pid_exists(child))
        r = self.row()
        self.assertEqual((r["status"], r["stop_reason"], r["alive"]),
                         ("failed", "stopped", False))
        ev = self.events("run_finish")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["data"]["outcome"], "abandoned")
        self.assertIn("stopped with pm worker stop", ev[0]["data"]["verdict"])
        self.assertEqual(s["run_closed"], 1)
        self.assertIn("not running", self.pm("worker", "stop", "t1"))
        self.assertIn("stopped with pm worker stop", self.pm("recover"))

    def test_stop_escalates_when_sigint_is_ignored(self):
        os.environ["FAKE_MODE"] = "ignore_int"
        self.launch()
        self.wait_for(self.records)
        with mock.patch.object(squad_runtime, "STOP_GRACE", 0.5):
            s = self.pj("worker", "stop", "t1")
        self.assertEqual(s["signals"], ["SIGINT", "SIGTERM"])
        self.assertFalse(squad_runtime.pid_exists(self.records()[0]["pid"]))

    def test_killed_behind_our_back(self):
        os.environ["FAKE_MODE"] = "wait"
        d = self.launch()
        self.wait_for(self.records)
        os.killpg(d["pid"], signal.SIGKILL)
        r = self.wait_ended()
        self.assertEqual((r["status"], r["stop_reason"]), ("failed",
                                                           "killed"))

    def test_claude_runner_stream_json(self):
        os.environ["FAKE_MODE"] = "max_turns"
        d = self.launch("--model", "sonnet", "--runner", "claude",
                        "--max-turns", "7")
        self.assertEqual(d["format"], "stream-json")
        r = self.wait_ended()
        self.assertEqual((r["stop_reason"], r["turns"], r["cost_usd"]),
                         ("max_turns", 4, 0.5))
        argv = self.records()[0]["argv"]
        self.assertEqual([argv[1], self.own(argv[2])],
                         ["-p", "Do task one. Commit on pm/t1.\n"])
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertEqual(argv[argv.index("--max-turns") + 1], "7")
        logs = self.pm("worker", "logs", "t1")
        self.assertIn("SAY Working on the task.", logs)
        self.assertIn("RESULT error_max_turns", logs)
        # The recorded argv shows where the brief is, not its text.
        self.assertNotIn("Do task one", json.dumps(
            self.events("run_start")[0]["data"]))


class WorkerDryRunTest(WorkerCase):
    def test_codex_dry_run_shows_names_only(self):
        self.pm("model", "add", "gpt", "--preset", "openai", "--model-id",
                "gpt-5-codex")
        d = self.pj("worker", "launch", "t1", "--model", "gpt", "--brief",
                    self.brief, "--dry-run")
        self.assertEqual(d["runner"], "codex")
        self.assertEqual(d["argv"], [
            self.fake, "exec", "--model", "gpt-5-codex", "--cd", self.wt(),
            "--sandbox", "danger-full-access", "--json",
            "--skip-git-repo-check", "-"])
        self.assertEqual(d["stdin"], "brief")
        self.assertIn("OPENAI_BASE_URL", d["env_set"])
        self.assertFalse(d["has_key"])
        # Nothing was created or recorded.
        self.assertFalse(os.path.exists(self.wt()))
        self.assertFalse(os.path.exists(d["brief_file"]))
        self.assertEqual(self.events("run_start"), [])
        self.assertEqual(self.pj("worker", "ps")["workers"], [])
        text = self.pm("worker", "launch", "t1", "--model", "gpt",
                       "--brief", self.brief, "--dry-run")
        self.assertIn("would be created: pm/t1 from main", text)
        self.assertIn("no API key for model gpt", text)
        self.assertNotIn("https://api.openai.com", text.split("argv:")[0])

    def test_claude_dry_run_allow_list(self):
        d = self.pj("worker", "launch", "t1", "--model", "opus", "--runner",
                    "claude", "--brief", self.brief, "--dry-run")
        argv = d["argv"]
        self.assertEqual(argv[:3], [self.fake, "-p",
                                    "<brief: %s>" % d["brief_file"]])
        self.assertEqual(argv[argv.index("--permission-mode") + 1],
                         "dontAsk")
        self.assertEqual(argv[argv.index("--tools") + 1],
                         "Bash,Read,Write,Edit,Glob,Grep")
        self.assertEqual(argv[argv.index("--allowedTools") + 1:], [
            "Bash(git *)", "Bash(pm *)",
            "Read", "Write", "Edit", "Glob", "Grep"])
        self.assertNotIn("dangerously", " ".join(argv))
        self.assertNotIn("bypassPermissions", " ".join(argv))

    def test_errors(self):
        _, err = self.pfail("worker", "launch", "t1", "--model", "opus",
                           "--brief", self.brief)
        self.assertIn("Agent tool", err)
        _, err = self.pfail("worker", "launch", "t1", "--model", "nope",
                           "--brief", self.brief)
        self.assertIn("no model", err)
        empty = os.path.join(self.tmp, "empty.txt")
        open(empty, "w").close()
        _, err = self.pfail("worker", "launch", "t1", "--model", "local",
                           "--brief", empty)
        self.assertIn("brief is empty", err)
        self.pm("model", "add", "bare", "--provider", "command",
                "--model-id", "x")
        _, err = self.pfail("worker", "launch", "t1", "--model", "bare",
                           "--brief", self.brief)
        self.assertIn("no command", err)
        self.pm("model", "add", "gone", "--provider", "command",
                "--model-id", "x", "--option",
                'command=["no-such-runner-xyz"]')
        _, err = self.pfail("worker", "launch", "t1", "--model", "gone",
                           "--brief", self.brief)
        self.assertIn("not found", err)
        self.pm("model", "add", "odd", "--provider", "command",
                "--model-id", "x", "--runner", "aider")
        _, err = self.pfail("worker", "launch", "t1", "--model", "odd",
                           "--brief", self.brief)
        self.assertIn("pm worker knows", err)
        self.pm("model", "disable", "gone")
        _, err = self.pfail("worker", "launch", "t1", "--model", "gone",
                           "--brief", self.brief)
        self.assertIn("disabled", err)
        _, err = self.pfail("worker", "logs", "t1")
        self.assertIn("no pm worker", err)
        self.assertFalse(os.path.exists(self.wt()))


class WorkerPlantedKeyTest(WorkerCase):
    """Plant a key, launch / dry-run / ps / logs / stop, then grep every
    output, the events, the DB, the state dir and the runner's argv."""

    def test_planted_key_reaches_only_the_child_env(self):
        outputs = []

        def keep(text):
            outputs.append(text)
            return text

        conn = db.connect()
        try:
            model_registry.add(conn, "gpt", preset="openai",
                               model_id="gpt-test")
            model_registry.set_key(conn, "gpt", PLANTED)
            model_registry.add(conn, "envgpt", provider="openai-compatible",
                               model_id="local-test",
                               base_url="http://127.0.0.1:9/v1",
                               api_key_env="PM_TEST_KEY", options={
                                   "command": [self.fake, "{model}",
                                               "{base_url}"],
                                   "env": {"api_key": "MY_KEY"}})
        finally:
            conn.close()
        os.environ.update({"FAKE_EXPECT_KEY": PLANTED, "FAKE_MODE": "wait",
                           "FAKE_READ_STDIN": "1", "PM_TEST_KEY": PLANTED})
        self.addCleanup(os.environ.pop, "PM_TEST_KEY", None)
        G = ("worker", "launch", "t1", "--model", "gpt", "--brief",
             self.brief)
        keep(self.ok(*self.P, "--json", *G, "--dry-run"))
        keep(self.ok(*self.P, *G, "--dry-run"))
        d = json.loads(keep(self.ok(*self.P, "--json", *G)))
        self.pids.append(d["pid"])
        self.assertTrue(d["has_key"])
        for n in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
            self.assertIn(n, d["env_set"])
        rec = self.wait_for(self.records)[0]
        self.assertTrue(rec["key_ok"])  # the child got it in its env...
        self.assertEqual(self.own(rec["stdin"]),
                         "Do task one. Commit on pm/t1.\n")
        keep(json.dumps(rec["argv"]))   # ...and not on argv
        keep(self.ok(*self.P, "worker", "ps"))
        keep(self.ok(*self.P, "--json", "worker", "ps"))
        keep(self.ok(*self.P, "worker", "logs", "t1"))
        keep(self.ok(*self.P, "--json", "worker", "logs", "t1", "--raw"))
        keep(self.ok(*self.P, "--json", "recover"))
        keep(self.ok(*self.P, "--json", "worker", "stop", "t1"))
        keep(self.ok(*self.P, "--json", "worker", "ps"))
        # The env-var key, in a variable named by options.env.
        os.environ["FAKE_KEY_VAR"] = "MY_KEY"
        self.addCleanup(os.environ.pop, "FAKE_KEY_VAR", None)
        os.environ["FAKE_MODE"] = "fail"
        E = ("worker", "launch", "t1", "--model", "envgpt", "--brief",
             self.brief)
        keep(self.ok(*self.P, *E, "--dry-run"))
        d = json.loads(keep(self.ok(*self.P, "--json", *E)))
        self.pids.append(d["pid"])
        self.assertIn("MY_KEY", d["env_set"])
        self.assertNotIn("OPENAI_API_KEY", d["env_set"])
        self.wait_ended()
        rec = self.records()[-1]
        self.assertTrue(rec["key_ok"])
        self.assertEqual(rec["argv"][1:], ["local-test",
                                           "http://127.0.0.1:9/v1"])
        keep(json.dumps(rec["argv"]))
        keep(self.ok(*self.P, "--json", "worker", "ps"))
        keep(self.ok(*self.P, "worker", "logs", "t1"))
        keep(self.ok(*self.P, "recover"))

        for text in outputs:
            self.assertNotIn(PLANTED, text, safe(text))
            self.assertNotIn(PLANTED[:16], text, safe(text))
        for e in self.events():
            blob = json.dumps(e)
            self.assertNotIn(PLANTED, blob, safe(blob))
        con = sqlite3.connect(self.dbfile)
        try:
            con.execute("PRAGMA wal_checkpoint(FULL)")
        finally:
            con.close()
        for root, _, files in os.walk(os.path.dirname(self.dbfile)):
            for name in files:
                if name == "secrets.json":
                    continue   # the file backend: where the key belongs
                path = os.path.join(root, name)
                with open(path, "rb") as f:
                    data = f.read()
                self.assertNotIn(PLANTED.encode(), data, path)

    def test_logs_redact_a_key_the_runner_printed(self):
        os.environ.update({"FAKE_MODE": "leak", "PM_TEST_KEY": PLANTED,
                           "FAKE_KEY_VAR": "PM_WORKER_API_KEY"})
        self.addCleanup(os.environ.pop, "PM_TEST_KEY", None)
        self.addCleanup(os.environ.pop, "FAKE_KEY_VAR", None)
        self.pm("model", "update", "local", "--api-key-env", "PM_TEST_KEY")
        self.launch()
        self.wait_ended()
        out = self.pm("worker", "logs", "t1")
        self.assertIn("my key is [redacted]", out)
        self.assertNotIn(PLANTED, out)


if __name__ == "__main__":
    import unittest
    unittest.main()
