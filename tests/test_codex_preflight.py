"""Before and after a ``pm worker launch`` (pmtool/codex_preflight.py,
build task 2 of docs/spikes/mixed-model-routing.md): a ``codex`` launch
checks the login before anything exists, every launch stops at a time
limit counted on the monotonic clock with everything it started, and a
failed run's verdict quotes the runner's own last error line.

Every ``codex`` here is a fake (``PM_CODEX_BIN``), a Python script in the
test's temp folder: no real codex, claude or provider, no network. Every
process a test starts is checked gone at its end.
"""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import codex_preflight, db, squad_runtime, worker_runtime
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Worker run 1's two failing lines (codex-cli 0.172.0, a ChatGPT login).
REFUSED = ("The 'gpt-5-codex' model is not supported when using Codex "
           "with a ChatGPT account.")
RUN1 = [{"type": "error", "message": REFUSED},
        {"type": "turn.failed", "error": {"message": REFUSED}}]

FAKE_CODEX = r'''#!%(python)s
"""Fake codex: `--version`, `login status` (exit $FAKE_LOGIN, or sleep
with FAKE_LOGIN=sleep), `exec` per $FAKE_EXEC."""
import json, os, signal, subprocess, sys, time

calls = os.environ.get("FAKE_CALLS")
if calls:
    with open(calls, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if args == ["--version"]:
    print("codex-cli 0.0.0-fake")
    print("second line")
    sys.exit(0)
if args[:2] == ["login", "status"]:
    how = os.environ.get("FAKE_LOGIN", "0")
    if how == "sleep":
        with open(os.environ["FAKE_PIDS"], "a") as f:
            f.write("%%d\n" %% os.getpid())
        end = time.monotonic() + 30
        while time.monotonic() < end:
            time.sleep(0.05)
    print("Not logged in" if how != "0" else "Logged in using ChatGPT")
    sys.exit(int(how) if how.isdigit() else 0)
sys.stdin.read()
mode = os.environ.get("FAKE_EXEC", "ok")
def out(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()
if mode == "run1":
    for line in json.loads(os.environ["FAKE_LINES"]):
        out(line)
    sys.exit(1)
if mode == "ok":
    out({"type": "thread.started", "thread_id": "th-1"})
    out({"type": "turn.started"})
    out({"type": "item.completed", "item": {
        "id": "item_0", "type": "agent_message", "text": "I'll add the CLI."}})
    out({"type": "item.started", "item": {
        "id": "item_1", "type": "command_execution", "command": "ls",
        "status": "in_progress"}})
    out({"type": "item.completed", "item": {
        "id": "item_1", "type": "command_execution", "command": "ls",
        "aggregated_output": "a\nb\n", "exit_code": 0,
        "status": "completed"}})
    out({"type": "turn.completed", "usage": {
        "input_tokens": 1200, "cached_input_tokens": 800,
        "output_tokens": 30}})
    sys.exit(0)
if mode == "hang":
    # A child in the same process group that ignores SIGTERM, then sleep.
    child = subprocess.Popen([sys.executable, "-c",
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "end = time.monotonic() + 30\n"
        "while time.monotonic() < end: time.sleep(0.05)\n"])
    with open(os.environ["FAKE_PIDS"], "a") as f:
        f.write("%%d\n%%d\n" %% (os.getpid(), child.pid))
    out({"type": "turn.started"})
    end = time.monotonic() + 30
    while time.monotonic() < end:
        time.sleep(0.05)
'''


def gone(pid):
    """Whether ``pid`` has ended (a zombie of ours counts as ended)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    st, cmd = squad_runtime.ps_command(pid)
    return st == "ok" and "<defunct>" in cmd or st == "gone"


class PreflightCase(WorkerCase):
    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.tmp, "bin", "codex")
        with open(self.codex, "w") as f:
            f.write(FAKE_CODEX % {"python": sys.executable})
        os.chmod(self.codex, 0o755)
        self.calls = os.path.join(self.tmp, "calls.jsonl")
        self.pidfile = os.path.join(self.tmp, "pids.txt")
        os.environ.update({"PM_CODEX_BIN": self.codex,
                           "FAKE_CALLS": self.calls,
                           "FAKE_PIDS": self.pidfile, "FAKE_LOGIN": "0",
                           "FAKE_EXEC": "ok"})
        self.pm("model", "add", "gpt-6.2-sol", "--preset", "codex",
                "--model-id", "gpt-6.2-sol")
        self.addCleanup(self.assert_nothing_left)

    def started_pids(self):
        try:
            with open(self.pidfile) as f:
                return [int(x) for x in f.read().split()]
        except OSError:
            return []

    def assert_nothing_left(self):
        for pid in self.started_pids():
            if not gone(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                self.fail("process %d outlived its test" % pid)

    def codex_calls(self):
        try:
            with open(self.calls) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def launch_sol(self, *extra):
        return self.launch("--model", "gpt-6.2-sol", *extra)

    def verdicts(self):
        return [e["data"].get("verdict") for e in self.events("run_finish")]

    def assert_nothing_made(self):
        self.assertFalse(os.path.exists(self.wt()))
        self.assertEqual(self.events("run_start"), [])
        self.assertEqual(self.pj("worker", "ps")["workers"], [])
        self.assertFalse(os.path.exists(worker_runtime.worker_dir("demo")))
        self.assertEqual(self.records(), [])
        t = self.pj("task", "show", "t1")
        self.assertEqual((t["status"], t["branch"]), ("backlog", ""))
        branches = subprocess.run(
            ["git", "-C", self.repo, "branch", "--list", "pm/*"],
            capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(branches, "")
        from pmtool import launch_claim
        conn = db.connect()
        try:
            claims = conn.execute("SELECT key FROM prefs WHERE key LIKE ?",
                                  (launch_claim.PREFIX + "%",)).fetchall()
        finally:
            conn.close()
        self.assertEqual(claims, [])


class LoginCheckTest(PreflightCase):
    def refused(self):
        from pmtool import gitops, launch_claim
        never = mock.Mock(side_effect=AssertionError("got past the check"))
        with mock.patch.object(launch_claim, "claim", never), \
                mock.patch.object(gitops, "ensure_worktree", never):
            _, err = self.pfail("worker", "launch", "t1", "--model",
                                "gpt-6.2-sol", "--brief", self.brief)
        never.assert_not_called()
        self.assert_nothing_made()
        return err

    def test_not_logged_in_is_refused_before_anything_exists(self):
        os.environ["FAKE_LOGIN"] = "1"
        err = self.refused()
        self.assertIn("codex is not logged in (`codex login status` exited "
                      "1): run `codex login` at your terminal, or store a "
                      "key with `pm model set-key gpt-6.2-sol`", err)
        # Only the login check ran: no session.
        self.assertEqual(self.codex_calls(), [["login", "status"]])

    def test_a_check_that_does_not_answer_is_refused_and_killed(self):
        os.environ["FAKE_LOGIN"] = "sleep"
        with mock.patch.object(codex_preflight, "LOGIN_TIMEOUT", 1):
            t0 = time.monotonic()
            err = self.refused()
        self.assertLess(time.monotonic() - t0, 15)
        self.assertIn("codex is not logged in (`codex login status` did "
                      "not end within 1 seconds)", err)
        self.assertTrue(self.started_pids())

    def test_logged_in_launches(self):
        d = self.launch_sol()
        self.assertEqual((d["runner"], d["format"]), ("codex", "codex-json"))
        self.wait_ended()
        calls = self.codex_calls()
        self.assertEqual(calls[0], ["login", "status"])
        self.assertEqual(calls[1][0], "exec")
        self.assertEqual(self.events("run_start")[0]["data"]["format"],
                         "codex-json")

    def test_skipped_with_a_stored_key(self):
        os.environ["FAKE_LOGIN"] = "1"
        with mock.patch("pmtool.model_registry.resolve_key",
                        return_value="test-not-a-key"):
            self.launch_sol()
            self.wait_ended()
        self.assertNotIn(["login", "status"], self.codex_calls())

    def test_skipped_when_options_command_replaces_the_template(self):
        os.environ["FAKE_LOGIN"] = "1"
        self.pm("model", "update", "gpt-6.2-sol", "--option",
                "command=" + json.dumps([self.codex, "exec", "-"]),
                "--option", "stdin=brief")
        self.launch_sol()
        self.wait_ended()
        self.assertEqual([c[0] for c in self.codex_calls()], ["exec"])

    def test_other_runners_are_not_checked(self):
        os.environ["FAKE_LOGIN"] = "1"
        self.launch()          # the fixture's command model
        self.wait_ended()
        self.assertEqual(self.codex_calls(), [])

    def test_dry_run_starts_nothing(self):
        os.environ["FAKE_LOGIN"] = "1"
        d = self.pj("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                    "--brief", self.brief, "--dry-run")
        self.assertEqual(d["format"], "codex-json")
        self.assertEqual(self.codex_calls(), [])


class ModelTestCodexTest(PreflightCase):
    def test_logged_in(self):
        rc, out, err = self.run_pm(*self.P, "model", "test", "gpt-6.2-sol")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip().splitlines(), [
            "gpt-6.2-sol: ok",
            "  codex: %s (codex-cli 0.0.0-fake)" % self.codex,
            "  login: logged in",
            # This fake has no catalog (tests/test_codex_models.py has).
            "  catalog: Codex did not give a model list (`codex debug "
            "models` gave no model list; `codex debug models --bundled` "
            "gave no model list)"])
        self.assertEqual(self.codex_calls(), [
            ["--version"], ["login", "status"], ["debug", "models"],
            ["debug", "models", "--bundled"]])
        r = self.pj("model", "test", "gpt-6.2-sol")
        self.assertEqual((r["ok"], r["codex"], r["version"], r["login"]),
                         (True, self.codex, "codex-cli 0.0.0-fake",
                          "logged in"))

    def test_not_logged_in_exits_1(self):
        os.environ["FAKE_LOGIN"] = "1"
        rc, out, err = self.run_pm(*self.P, "model", "test", "gpt-6.2-sol")
        self.assertEqual(rc, 1)
        self.assertIn("  login: not logged in\n", out)
        self.assertIn("gpt-6.2-sol: FAILED", out)
        self.assertNotIn(["exec"], [c[:1] for c in self.codex_calls()])

    def test_program_missing(self):
        os.environ["PM_CODEX_BIN"] = os.path.join(self.tmp, "no-codex")
        rc, out, _ = self.run_pm(*self.P, "model", "test", "gpt-6.2-sol")
        self.assertEqual(rc, 1)
        self.assertIn("the codex program is not on PATH", out)

    def test_stored_key_is_not_a_login(self):
        os.environ["FAKE_LOGIN"] = "1"
        with mock.patch("pmtool.model_registry.resolve_key",
                        return_value="test-not-a-key"):
            rc, out, _ = self.run_pm(*self.P, "model", "test", "gpt-6.2-sol")
        self.assertEqual(rc, 0)
        self.assertIn("  login: not checked\n", out)
        self.assertNotIn(["login", "status"], self.codex_calls())

    def test_other_models_unchanged(self):
        r = self.pj("model", "test", "opus")
        self.assertNotIn("login", r)
        self.assertEqual(self.codex_calls(), [])


class VerdictTest(PreflightCase):
    def fail_with(self, lines, model_id="gpt-5-codex"):
        os.environ.update(FAKE_EXEC="run1", FAKE_LINES=json.dumps(lines))
        self.pm("model", "update", "gpt-6.2-sol", "--model-id", model_id)
        self.launch_sol()
        return self.wait_ended()

    def test_worker_run_one_says_why(self):
        r = self.fail_with(RUN1)
        self.assertEqual((r["status"], r["stop_reason"], r["exit_code"]),
                         ("failed", "error", 1))
        self.assertEqual(r["error"], REFUSED)
        self.assertEqual(self.verdicts(), [
            'pm worker: exited with an error (exit 1): "%s"; %s'
            % (REFUSED, codex_preflight.DISCOVER_HINT)])
        self.assertEqual(codex_preflight.DISCOVER_HINT,
                         "run `pm model discover codex` to see the models "
                         "your Codex can use")
        self.assertIn('exited with an error: "%s"' % REFUSED,
                      self.pm("worker", "ps"))
        self.assertFalse(self.pj("run", "list", "t1")["run_summary"]["open"])

    def test_the_verdict_of_build_task_two(self):
        # Without the model id in the message: no discovery hint.
        r = self.fail_with(RUN1, model_id="gpt-6.2-sol")
        self.assertEqual(r["error"], REFUSED)
        self.assertEqual(self.verdicts(), [
            "pm worker: exited with an error (exit 1): \"The 'gpt-5-codex' "
            "model is not supported when using Codex with a ChatGPT "
            "account.\""])

    def test_the_last_error_wins_and_is_one_line(self):
        long = "first line\nsecond `line` " + "x" * 400
        self.fail_with([{"type": "error", "message": "an early one"},
                        {"type": "item.completed", "item": {
                            "type": "error", "message": "only a warning"}},
                        {"type": "turn.failed", "error": {"message": long}}])
        verdict = self.verdicts()[0]
        quoted = verdict.split(": ", 2)[2]
        self.assertTrue(quoted.startswith('"first line second \'line\' x'))
        self.assertNotIn("\n", verdict)
        self.assertLessEqual(len(quoted), codex_preflight.ERROR_CAP + 2)
        self.assertTrue(quoted.endswith('…"'))

    def test_a_key_in_the_message_is_masked(self):
        secret = "sk-proj-" + "Ab3" * 16
        self.fail_with([{"type": "error", "message": "bad key " + secret}])
        self.assertNotIn(secret, json.dumps(self.events("run_finish")))
        self.assertIn("[masked]", self.verdicts()[0])

    def test_quoted_for_an_agent_reader(self):
        self.fail_with(RUN1)
        with mock.patch.dict(os.environ, {"PM_AGENT": "1",
                                          "PM_WORKER_TASK": "t1"}):
            text = self.pm("worker", "ps")
        self.assertIn("“%s”" % REFUSED, text)

    def test_no_error_line_keeps_the_old_verdict(self):
        self.fail_with([{"type": "turn.started"}])
        self.assertEqual(self.verdicts(),
                         ["pm worker: exited with an error (exit 1)"])


class LogsTest(PreflightCase):
    def test_logs_summarize_a_codex_json_transcript(self):
        self.launch_sol()
        self.assertEqual(self.wait_ended()["status"], "exited")
        lines = self.pj("worker", "logs", "t1")["lines"]
        self.assertEqual(lines, [
            "thread th-1", "turn started", "SAY I'll add the CLI.",
            "RUN ls  exit 0",
            "turn done: Used 1,200 input tokens (800 cached), 30 output "
            "tokens"])
        raw = self.pj("worker", "logs", "t1", "--raw")["lines"]
        self.assertEqual(json.loads(raw[0])["type"], "thread.started")

    def test_summarize_reads_worker_run_one(self):
        # The shape of worker run 1's whole transcript (5 lines).
        lines = [json.dumps(x) for x in [
            {"type": "thread.started", "thread_id": "th-0"},
            {"type": "item.completed", "item": {
                "id": "item_0", "type": "error",
                "message": "Model metadata for `gpt-5-codex` not found."}},
            {"type": "turn.started"}] + RUN1]
        self.assertEqual(codex_preflight.summarize(lines), [
            "thread th-0",
            "NOTE Model metadata for `gpt-5-codex` not found.",
            "turn started", "ERROR " + REFUSED, "TURN FAILED " + REFUSED])


class TimeLimitTest(PreflightCase):
    def test_options_and_flag(self):
        d = self.pj("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                    "--brief", self.brief, "--dry-run")
        self.assertEqual(d["max_minutes"], 90)
        self.pm("model", "update", "gpt-6.2-sol", "--option",
                "max_minutes=30")
        text = self.pm("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                       "--brief", self.brief, "--dry-run")
        self.assertIn("\ntime limit: 30 minutes (--max-minutes)", text)
        d = self.pj("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                    "--brief", self.brief, "--dry-run", "--max-minutes",
                    "1440")
        self.assertEqual(d["max_minutes"], 1440)

    def test_out_of_range_is_refused_before_anything_exists(self):
        for extra, why in (
                (("--max-minutes", "0"), "--max-minutes must be a whole "
                 "number from 1 to 1440"),
                (("--max-minutes", "1441"), "--max-minutes must be"),
                ((), "model gpt-6.2-sol options.max_minutes must be a whole "
                 "number from 1 to 1440")):
            if not extra:
                self.pm("model", "update", "gpt-6.2-sol", "--option",
                        "max_minutes=\"soon\"")
            _, err = self.pfail("worker", "launch", "t1", "--model",
                                "gpt-6.2-sol", "--brief", self.brief, *extra)
            self.assertIn(why, err)
        self.assertEqual(self.codex_calls(), [])
        self.assert_nothing_made()

    def test_every_runner_gets_the_deadline(self):
        seen = []
        real = squad_runtime._spawn

        def spy(argv, *a, **k):
            seen.append(list(argv))
            return real(argv, *a, **k)
        with mock.patch.object(squad_runtime, "_spawn", spy):
            self.launch("--max-minutes", "7")          # command runner
        self.wait_ended()
        i = seen[0].index("--deadline")
        self.assertEqual(seen[0][i + 1], "420")
        self.assertEqual(self.pj("worker", "ps")["workers"][0]["max_minutes"],
                         7)

    def test_a_run_past_its_deadline_fails_with_time_limit(self):
        os.environ["FAKE_EXEC"] = "hang"
        with mock.patch.object(codex_preflight, "SECONDS_PER_MINUTE", 2):
            d = self.launch_sol("--max-minutes", "1")
        self.wait_for(lambda: len(self.started_pids()) == 2)
        runner, child = self.started_pids()
        task, finished = self.worker_finished()
        self.assertEqual(finished["outcome"], "failed")
        self.assertEqual((task["status"], task["owner"], task["notes"]),
                         ("in_progress", "pm", "pm worker: stopped at the "
                          "time limit (1 minute)"))
        r = self.wait_ended()
        handoff, = self.handoffs()
        self.assertEqual((handoff["kind"], handoff["data"]["run"]),
                         ("update", 1))
        self.assertEqual((r["status"], r["stop_reason"], r["run_closed"]),
                         ("failed", "time_limit", 1))
        ex = json.load(open(os.path.join(os.path.dirname(d["transcript"]),
                                         "exit.json")))
        self.assertIs(ex["deadline"], True)
        self.assertEqual(ex["signal"], "SIGTERM")
        self.assertEqual(self.verdicts(),
                         ["pm worker: stopped at the time limit (1 minute)"])
        self.assertIn("stopped at the time limit (1 minute)",
                      self.pm("worker", "ps"))
        self.assertFalse(self.pj("run", "list", "t1")["run_summary"]["open"])
        # The child that ignores SIGTERM went too, and the wrapper.
        self.wait_for(lambda: gone(runner) and gone(child) and
                      gone(d["pid"]), timeout=10)


def load_wrap():
    spec = importlib.util.spec_from_file_location(
        "_test_worker_wrap", os.path.join(ROOT, "pmtool", "worker_wrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HANG = r'''
import os, signal, subprocess, sys, time
ignore = sys.argv[2] == "runner"
child = subprocess.Popen([sys.executable, "-c",
    "import signal, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "end = time.monotonic() + 30\n"
    "while time.monotonic() < end: time.sleep(0.05)\n"])
if ignore:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1], "w") as f:
    f.write("%d %d\n" % (os.getpid(), child.pid))
end = time.monotonic() + 30
while time.monotonic() < end:
    time.sleep(0.05)
'''


class WrapDeadlineTest(unittest.TestCase):
    """``worker_wrap.py --deadline`` on its own, as pm worker launch starts
    it (a new session)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.script = os.path.join(self.tmp, "hang.py")
        with open(self.script, "w") as f:
            f.write(HANG)
        self.pids = []
        self.addCleanup(self.check_gone)

    def check_gone(self):
        left = [p for p in self.pids if not gone(p)]
        for p in left:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        self.assertEqual(left, [], "processes outlived the deadline")

    def run_wrap(self, who, deadline="2"):
        exit_file = os.path.join(self.tmp, "exit.json")
        pids = os.path.join(self.tmp, "pids")
        t0 = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(ROOT, "pmtool",
                                                "worker_wrap.py"),
             "--deadline", deadline, exit_file, "-", "--", sys.executable,
             self.script, pids, who], start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pids.append(proc.pid)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        proc.wait(timeout=40)
        took = time.monotonic() - t0
        with open(pids) as f:
            self.pids.extend(int(x) for x in f.read().split())
        with open(exit_file) as f:
            return json.load(f), took

    def wait_gone(self):
        end = time.monotonic() + 10
        while time.monotonic() < end and not all(gone(p) for p in self.pids):
            time.sleep(0.05)

    def test_sigterm_at_the_deadline_and_a_stubborn_child_killed(self):
        ex, took = self.run_wrap("child")
        self.assertIs(ex["deadline"], True)
        self.assertEqual(ex["signal"], "SIGTERM")
        self.assertEqual(ex["signals_received"], [])
        self.assertLess(took, 2 + 8)
        self.wait_gone()

    def test_sigkill_ten_seconds_later(self):
        ex, took = self.run_wrap("runner")
        self.assertIs(ex["deadline"], True)
        self.assertEqual(ex["signal"], "SIGKILL")
        self.assertGreaterEqual(took, 2 + 10 - 0.5)
        self.wait_gone()

    def test_bad_deadline(self):
        for value in ("0", "-1", "soon"):
            r = subprocess.run(
                [sys.executable, "-I", os.path.join(ROOT, "pmtool",
                                                    "worker_wrap.py"),
                 "--deadline", value, "x", "-", "--", "true"],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 2)
            self.assertIn("--deadline takes a number of seconds", r.stderr)


class MonotonicClockTest(unittest.TestCase):
    def test_the_wall_clock_does_not_count(self):
        """A machine sleep jumps the wall clock, not the monotonic one:
        the deadline reads only the monotonic clock."""
        wrap = load_wrap()
        clock = [100.0]

        def tick():
            return clock[0]

        def sleep(s):
            clock[0] += s

        proc = mock.Mock()
        proc.poll.return_value = None
        with mock.patch.object(wrap.time, "monotonic", tick), \
                mock.patch.object(wrap.time, "sleep", sleep), \
                mock.patch.object(wrap.time, "time",
                                  side_effect=AssertionError("wall clock")):
            self.assertIsNone(wrap._wait(proc, 5))
        self.assertGreaterEqual(clock[0], 105.0)
        self.assertLess(clock[0], 105.0 + wrap.TICK + 1e-9)
        proc.poll.side_effect = [None, None, 0]
        with mock.patch.object(wrap.time, "monotonic", tick), \
                mock.patch.object(wrap.time, "sleep", sleep):
            self.assertEqual(wrap._wait(proc, 5), 0)


if __name__ == "__main__":
    unittest.main()
