"""``pm squad launch|ps|stop|logs|resume`` against a fake ``claude``.

No real claude session is ever started: ``PM_CLAUDE_BIN`` points at a
script written into the test's temp dir.
"""

import json
import os
import signal
import subprocess
import sys
import time
from unittest import mock

from pmtool import db, squad_runtime
from tests.test_cli import CLITestCase

FAKE = r'''#!%(python)s
"""Fake claude: records argv/env/cwd, prints stream-json, waits for a signal."""
import json, os, signal, sys, time

rec = os.environ.get("FAKE_CLAUDE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd(),
                            "pm_db": os.environ.get("PM_DB"),
                            "env": dict(os.environ),
                            "pid": os.getpid(), "ppid": os.getppid()}) + "\n")

def out(ev):
    sys.stdout.write(json.dumps(ev) + "\n")
    sys.stdout.flush()

sid = None
for flag in ("--session-id", "--resume"):
    if flag in sys.argv:
        sid = sys.argv[sys.argv.index(flag) + 1]

def result(subtype, reason, **extra):
    ev = {"type": "result", "subtype": subtype,
          "is_error": subtype != "success",
          "num_turns": 3, "total_cost_usd": 0.0123, "session_id": sid,
          "terminal_reason": reason, "result": "done here",
          "permission_denials": [{"tool_name": "Bash"}]}
    ev.update(extra)
    out(ev)

def on_int(signum, frame):
    result("error_during_execution", "aborted_tools")
    sys.exit(0)

# The handler goes in before any output: tests stop the lead as soon as
# they see the tool_use line, and a SIGINT before it would kill the fake
# with no result segment (seen as a flaky CapTest under load).
mode = os.environ.get("FAKE_CLAUDE_MODE", "wait")
if mode == "ignore_int":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
else:
    signal.signal(signal.SIGINT, on_int)
out({"type": "system", "subtype": "init", "session_id": sid,
     "model": "fake", "permissionMode": "dontAsk"})
out({"type": "assistant", "session_id": sid, "parent_tool_use_id": None,
     "message": {"content": [
         {"type": "text", "text": "Starting the squad lead."},
         {"type": "tool_use", "id": "t1", "name": "Bash",
          "input": {"command": "pm orient --json"}}]}})
out({"type": "user", "session_id": sid, "message": {"content": [
    {"type": "tool_result", "tool_use_id": "t1", "content": "orient ok"}]}})

if mode == "exit":
    result("success", "completed")
    sys.exit(0)
# Capped runs, shaped like Claude Code 2.1.332's result schema (subtype
# error_max_turns / error_max_budget_usd, terminal_reason max_turns /
# budget_exhausted, an errors list, no "result" text).
if mode == "max_turns":
    result("error_max_turns", "max_turns", result=None, stop_reason=None,
           errors=["Reached maximum number of turns (3)"])
    sys.exit(1)
if mode == "budget":
    result("error_max_budget_usd", "budget_exhausted", result=None,
           stop_reason=None, errors=["Reached maximum budget ($0.01)"])
    sys.exit(1)

# Bounded so it can't outlive its test, by its own running time: on the
# wall clock a machine sleep ended it at once on wake (15 minutes on
# 2026-12-01: a live lead read as exited mid-test in test_squad_liveness).
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    time.sleep(0.1)
'''


class SquadRuntimeCase(CLITestCase):
    """Fake claude on PATH-less ``PM_CLAUDE_BIN``, project demo, squad api."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        self.fake = os.path.join(bindir, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE % {"python": sys.executable})
        os.chmod(self.fake, 0o755)
        self.record = os.path.join(self.tmp, "record.jsonl")
        env = mock.patch.dict(os.environ, {
            "PM_HOME": self.home, "PM_CLAUDE_BIN": self.fake,
            "FAKE_CLAUDE_RECORD": self.record, "FAKE_CLAUDE_MODE": "wait"})
        env.start()
        self.addCleanup(env.stop)
        self.pids = []
        self.addCleanup(self._kill_all)
        self.repo = self.make_repo()
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "project", "set", "--test-cmd",
                "python3 -m unittest")
        self.ok(*self.P, "squad", "add", "api", "--goal", "HTTP API",
                "--worker-model", "sonnet")

    def _kill_all(self):
        for pid in self.pids:
            try:
                os.killpg(pid, signal.SIGKILL)  # the wrapper and its claude
            except ProcessLookupError:
                pass
            except PermissionError:
                # macOS: EPERM when the group holds only zombies (the
                # wrapper exited and nobody reaped it yet). The wait below
                # reaps it and the check after the loop still holds.
                pass
            proc = squad_runtime._CHILDREN.pop(pid, None)
            if proc is not None:
                proc.wait(timeout=10)
        for pid in self.pids:
            self.assertFalse(squad_runtime.pid_exists(pid),
                             "stray fake claude pid %d" % pid)

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pfail(self, *argv):
        return self.pm_fail(*self.P, *argv)

    def launch(self, *extra):
        d = self.pj("squad", "launch", "api", *extra)
        self.pids.append(d["pid"])
        self.wait_for(lambda: self.records())
        return d

    def records(self):
        try:
            with open(self.record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def wait_for(self, cond, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            v = cond()
            if v:
                return v
            time.sleep(0.05)
        self.fail_test("timed out waiting")

    fail_test = CLITestCase.fail

    def wait_log(self, path, text):
        def has():
            try:
                with open(path) as f:
                    return text in f.read()
            except OSError:
                return False
        self.wait_for(has)

    def events(self, kind):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, "demo", limit=200)
                    if e["kind"] == kind]
        finally:
            conn.close()

    @staticmethod
    def opt(argv, flag):
        return argv[argv.index(flag) + 1]

    @staticmethod
    def allowed(argv):
        return argv[argv.index("--allowedTools") + 1:]


class SquadRuntimeTest(SquadRuntimeCase):
    # ------------------------------------------------------------ dry run

    def test_dry_run_broad_default(self):
        d = self.pj("squad", "launch", "api", "--dry-run")
        argv = d["argv"]
        self.assertEqual(argv[0], self.fake)
        self.assertEqual(argv[1:3], ["-p", "/pm squad-lead api: HTTP API"])
        self.assertEqual(self.opt(argv, "--session-id"), d["session"])
        self.assertEqual(self.opt(argv, "--name"), "squad-demo-api")
        self.assertEqual(self.opt(argv, "--model"), "sonnet")
        self.assertEqual(self.opt(argv, "--max-turns"), "400")
        self.assertNotIn("--max-budget-usd", argv)
        self.assertEqual(self.opt(argv, "--output-format"), "stream-json")
        self.assertIn("--verbose", argv)
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(self.opt(argv, "--permission-mode"), "dontAsk")
        self.assertEqual(self.opt(argv, "--tools"),
                         "Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,"
                         "ListAgents,SendMessage,TaskStop")
        self.assertEqual(self.allowed(argv), [
            "Bash(git *)", "Bash(python3 *)", "Bash(pm *)",
            "Read", "Write", "Edit", "Glob", "Grep", "Agent", "Skill",
            "ListAgents", "SendMessage", "TaskStop"])
        joined = " ".join(argv)
        self.assertNotIn("dangerously", joined)
        self.assertNotIn("bypassPermissions", joined)
        self.assertEqual(d["cwd"], os.path.realpath(self.repo))
        self.assertTrue(d["log"].startswith(
            os.path.join(self.home, "squads", "demo", "api-")))
        self.assertTrue(d["log"].endswith(d["session"] + ".jsonl"))
        # Nothing ran or changed.
        self.assertFalse(os.path.exists(self.record))
        self.assertEqual(self.pj("squad", "show", "api")["status"], "idle")
        text = self.pm("squad", "launch", "api", "--dry-run")
        self.assertIn("--permission-mode dontAsk", text)
        self.assertIn("'Bash(git *)'", text)

    def test_dry_run_tight_profile(self):
        argv = self.pj("squad", "launch", "api", "--dry-run",
                       "--trust", "tight")["argv"]
        self.assertEqual(self.allowed(argv), [
            "Bash(git *)", "Bash(pm *)",
            "Read", "Write", "Edit", "Glob", "Grep", "Agent", "Skill",
            "ListAgents", "SendMessage", "TaskStop"])
        self.assertNotIn("Bash(python3 *)", argv)
        self.assertEqual(self.opt(argv, "--permission-mode"), "dontAsk")

    def test_dry_run_broad_allow_and_options(self):
        d = self.pj("squad", "launch", "api", "--dry-run", "--trust", "broad",
                    "--allow", "Bash(npm *)", "--allow", "Bash(make *)",
                    "--model", "opus", "--max-turns", "50",
                    "--budget", "2.5", "--goal", "Ship it")
        argv = d["argv"]
        self.assertEqual(argv[2], "/pm squad-lead api: Ship it")
        self.assertEqual(self.opt(argv, "--model"), "opus")
        self.assertEqual(self.opt(argv, "--max-turns"), "50")
        self.assertEqual(self.opt(argv, "--max-budget-usd"), "2.5")
        allowed = self.allowed(argv)
        self.assertEqual(allowed[:3], ["Bash(git *)", "Bash(python3 *)",
                                       "Bash(pm *)"])
        self.assertEqual(allowed[-2:], ["Bash(npm *)", "Bash(make *)"])
        self.assertEqual(self.opt(argv, "--permission-mode"), "dontAsk")
        self.assertNotIn("bypassPermissions", " ".join(argv))
        self.pfail("squad", "launch", "api", "--dry-run", "--allow",
                  "bypassPermissions")
        self.pfail("squad", "launch", "api", "--dry-run", "--trust", "yolo")
        self.pfail("squad", "launch", "api", "--dry-run", "--max-turns", "0")
        self.pfail("squad", "launch", "nope", "--dry-run")
        self.pm("squad", "add", "nogoal")
        self.pfail("squad", "launch", "nogoal", "--dry-run")

    # ------------------------------------------------------------ launch

    def test_launch_detached_logs_row_event(self):
        d = self.launch()
        pid, sid = d["pid"], d["session"]
        rec = self.records()[0]
        self.assertEqual(rec["ppid"], pid)          # pid is the wrapper's
        self.assertEqual(rec["argv"][1:], d["argv"][1:])
        self.assertEqual(rec["cwd"], os.path.realpath(self.repo))
        self.assertEqual(rec["pm_db"], os.path.abspath(self.dbfile))
        # Detached: its own session / process group.
        self.assertEqual(os.getsid(pid), pid)
        self.assertNotEqual(os.getpgid(pid), os.getpgid(0))
        self.wait_log(d["log"], '"tool_use"')
        self.assertTrue(os.path.exists(d["err"]))
        sq = self.pj("squad", "show", "api")
        self.assertEqual((sq["status"], sq["lead_session"], sq["lead_pid"]),
                         ("running", sid, pid))
        ev = self.events("squad_launch")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["data"]["argv"], d["argv"])
        self.assertEqual(ev[0]["data"]["pid"], pid)
        st = squad_runtime.read_state("demo", "api")
        self.assertEqual((st["session"], st["pid"], st["model"]),
                         (sid, pid, "sonnet"))

        # Double launch is refused while the pid is alive.
        _, err = self.pfail("squad", "launch", "api")
        self.assertIn("already running", err)
        self.assertEqual(len(self.records()), 1)
        _, err = self.pfail("squad", "resume", "api")
        self.assertIn("already running", err)

    def test_missing_binary(self):
        with mock.patch.dict(os.environ,
                             {"PM_CLAUDE_BIN": "/nonexistent/claude"}):
            _, err = self.pfail("squad", "launch", "api")
        self.assertIn("not found", err)
        self.assertEqual(self.pj("squad", "show", "api")["status"], "idle")

    # ------------------------------------------------------------ ps

    def test_ps_live_and_dead(self):
        self.pm("squad", "add", "ui", "--goal", "UI")
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        ps = self.pj("squad", "ps")
        rows = {r["name"]: r for r in ps["squads"]}
        self.assertEqual(set(rows), {"api", "ui"})
        api = rows["api"]
        self.assertEqual((api["status"], api["alive"], api["pid"],
                          api["session"], api["log"]),
                         ("running", True, d["pid"], d["session"], d["log"]))
        self.assertIsNone(api["last"])
        self.assertEqual((api["turns"], api["denials"], api["cost_usd"]),
                         (0, 0, None))
        self.assertEqual((rows["ui"]["status"], rows["ui"]["alive"]),
                         ("idle", False))

        # Kill it behind pm's back: ps notices and marks it stopped.
        os.killpg(d["pid"], signal.SIGKILL)
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        api = {r["name"]: r for r in self.pj("squad", "ps")["squads"]}["api"]
        self.assertEqual((api["status"], api["alive"], api["exited_now"]),
                         ("stopped", False, True))
        self.assertEqual(self.pj("squad", "show", "api")["status"], "stopped")
        self.assertEqual(len(self.events("squad_exit")), 1)
        # Only once.
        self.pj("squad", "ps")
        self.assertEqual(len(self.events("squad_exit")), 1)

    def test_ps_reports_last_result(self):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.launch()
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        ps = self.pj("squad", "ps")
        api = ps["squads"][0]
        self.assertEqual(api["status"], "stopped")
        self.assertEqual(api["last"], {
            "subtype": "success", "is_error": False,
            "terminal_reason": "completed", "cost_usd": 0.0123,
            "num_turns": 3, "permission_denials": 1})
        self.assertEqual((api["turns"], api["denials"], api["cost_usd"],
                          api["segments"], api["runs"], api["denied"]),
                         (3, 1, 0.0123, 1, 1, ["Bash"]))
        ev = self.events("squad_exit")
        self.assertEqual(ev[0]["data"]["result"]["subtype"], "success")
        text = self.pm("squad", "ps")
        self.assertIn("last result: success, 3 turns, $0.0123, 1 denials",
                      text)
        # A relaunch is allowed once the lead is gone.
        d2 = self.launch()
        self.assertNotEqual(d2["session"], d["session"])

    # ------------------------------------------------------------ stop

    def test_stop_sigint(self):
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        out = self.pj("squad", "stop", "api")
        self.assertEqual(out["signals"], ["SIGINT"])
        self.assertFalse(squad_runtime.pid_exists(d["pid"]))
        self.assertEqual(out["result"]["subtype"], "error_during_execution")
        self.assertEqual(self.pj("squad", "show", "api")["status"], "stopped")
        self.assertEqual(len(self.events("squad_stop")), 1)
        self.assertIn("not running", self.pm("squad", "stop", "api"))

    def test_stop_sigterm_fallback(self):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "ignore_int"}):
            d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        with mock.patch.object(squad_runtime, "STOP_GRACE", 0.5):
            out = self.pj("squad", "stop", "api")
        self.assertEqual(out["signals"], ["SIGINT", "SIGTERM"])
        self.assertFalse(squad_runtime.pid_exists(d["pid"]))
        self.assertEqual(self.pj("squad", "show", "api")["status"], "stopped")
        self.assertEqual(len(self.events("squad_stop")), 1)

    def test_stop_refuses_non_claude_pid(self):
        proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.pm("squad", "update", "api", "--status", "running",
                "--lead-pid", str(proc.pid), "--lead-session", "s1")
        _, err = self.pfail("squad", "stop", "api")
        self.assertIn("refusing to signal", err)
        self.assertIsNone(proc.poll())
        self.assertEqual(self.pj("squad", "show", "api")["status"], "running")
        # ps does not count it as a live lead either.
        api = self.pj("squad", "ps")["squads"][0]
        self.assertFalse(api["alive"])

    # ------------------------------------------------------------ logs

    def test_logs_summary_and_raw(self):
        self.pfail("squad", "logs", "api")
        d = self.launch()
        self.wait_log(d["log"], '"tool_result"')
        out = self.pj("squad", "logs", "api")
        lines = out["lines"]
        self.assertTrue(lines[0].startswith("init  session " + d["session"]))
        self.assertIn("SAY Starting the squad lead.", lines)
        self.assertTrue(any(x.startswith("CALL Bash")
                            and "pm orient --json" in x for x in lines))
        self.assertIn("OUT orient ok", lines)
        self.pj("squad", "stop", "api")
        text = self.pm("squad", "logs", "api")
        self.assertIn("RESULT error_during_execution  turns 3", text)
        raw = self.pj("squad", "logs", "api", "--raw", "--lines", "2")
        self.assertEqual(len(raw["lines"]), 2)
        self.assertEqual(json.loads(raw["lines"][-1])["type"], "result")

    # ------------------------------------------------------------ resume

    def test_resume(self):
        self.pfail("squad", "resume", "api")       # never launched
        d = self.launch("--trust", "broad", "--allow", "Bash(npm *)",
                        "--budget", "3")
        self.pj("squad", "stop", "api")
        dry = self.pj("squad", "resume", "api", "--dry-run")
        argv = dry["argv"]
        self.assertEqual(argv[1:3],
                         ["-p", squad_runtime.DEFAULT_RESUME_MESSAGE
                          .format(name="api")])
        self.assertTrue(argv[2].startswith(
            "Continue: run pm recover --squad api and keep going. "))
        self.assertEqual(self.opt(argv, "--resume"), d["session"])
        self.assertNotIn("--session-id", argv)
        self.assertNotIn("note", dry)       # resume reuses the real session
        launch_argv = d["argv"]
        # Same flags as the launch apart from prompt and session flag.
        strip = lambda a: [x for i, x in enumerate(a)
                           if i > 2 and x not in ("--resume", "--session-id")
                           and a[i - 1] not in ("--resume", "--session-id")]
        self.assertEqual(strip(argv), strip(launch_argv))
        self.assertIn("Bash(python3 *)", self.allowed(argv))
        self.assertIn("Bash(npm *)", self.allowed(argv))
        self.assertEqual(self.opt(argv, "--max-budget-usd"), "3")

        r = self.pj("squad", "resume", "api", "--message", "Fix the tests",
                    "--model", "opus")
        self.pids.append(r["pid"])
        self.wait_for(lambda: len(self.records()) == 2)
        rec = self.records()[1]
        self.assertEqual(rec["argv"][1:3], ["-p", "Fix the tests"])
        self.assertEqual(self.opt(rec["argv"], "--resume"), d["session"])
        self.assertEqual(self.opt(rec["argv"], "--model"), "opus")
        self.assertEqual(r["log"], d["log"])        # same session, same log
        sq = self.pj("squad", "show", "api")
        self.assertEqual((sq["status"], sq["lead_pid"], sq["lead_session"]),
                         ("running", r["pid"], d["session"]))
        self.assertEqual(len(self.events("squad_resume")), 1)
        self.wait_log(r["log"], '"tool_result"')
        self.pj("squad", "stop", "api")

    # ------------------------------------------------------------ totals

    FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "fixtures", "lead-session.jsonl")
    FIXTURE_SID = "00000000-0000-4000-8000-000000000001"

    def _install_log(self, src=None, runs=2):
        """Point squad api at a stopped session whose log is ``src``."""
        log = squad_runtime.log_paths("demo", "api", self.FIXTURE_SID)[0]
        os.makedirs(os.path.dirname(log), exist_ok=True)
        if src is not None:
            with open(src) as f, open(log, "w") as g:
                g.write(f.read())
        squad_runtime.write_state("demo", "api", {
            "session": self.FIXTURE_SID, "log": log, "model": "sonnet",
            "runs": [{"kind": "launch" if i == 0 else "resume", "pid": 1}
                     for i in range(runs)]})
        self.pm("squad", "update", "api", "--status", "stopped",
                "--lead-session", self.FIXTURE_SID)
        return log

    def test_ps_session_totals_from_real_shaped_log(self):
        # Anonymised from a real lead log: three result events (turns
        # 9/6/11, denials 2/0/2) over a launch and a resume; total_cost_usd
        # is cumulative, so the session cost is the last value.
        self._install_log(self.FIXTURE)
        api = self.pj("squad", "ps")["squads"][0]
        self.assertEqual((api["turns"], api["denials"], api["segments"],
                          api["runs"]), (26, 4, 3, 2))
        self.assertEqual(api["cost_usd"], 0.9721412)
        self.assertEqual(api["last"], {
            "subtype": "success", "is_error": False,
            "terminal_reason": "completed", "cost_usd": 0.9721412,
            "num_turns": 11, "permission_denials": 2})
        self.assertEqual(api["denied_distinct"], 4)
        self.assertEqual(api["denied"][0], "Bash(python3 -m unittest "
                         "discover -v -s /work/wt/web-footer -t "
                         "/work/wt/web-footer)")
        self.assertNotIn("result", api)
        text = self.pm("squad", "ps")
        self.assertIn("session: 26 turns, $0.9721412, 4 denials "
                      "(3 results, 2 runs)", text)
        self.assertIn("denied: Bash(python3 -m unittest discover", text)
        self.assertIn("last result: success, 11 turns, $0.9721412, "
                      "2 denials", text)

    def test_ps_totals_absent_empty_and_no_result_yet(self):
        log = self._install_log(None)              # no log file at all
        api = self.pj("squad", "ps")["squads"][0]
        self.assertEqual((api["turns"], api["denials"], api["cost_usd"],
                          api["last"], api["segments"], api["denied"]),
                         (0, 0, None, None, 0, []))
        open(log, "w").close()                     # empty log
        api = self.pj("squad", "ps")["squads"][0]
        self.assertEqual((api["turns"], api["last"]), (0, None))
        with open(log, "w") as f:                  # started, no result yet
            f.write(json.dumps({"type": "system", "subtype": "init"}) + "\n")
            f.write('{"type": "assistant", "mess')  # half-written line
        api = self.pj("squad", "ps")["squads"][0]
        self.assertEqual((api["turns"], api["denials"], api["last"]),
                         (0, 0, None))
        self.assertNotIn("session:", self.pm("squad", "ps"))
        self.assertEqual(squad_runtime.session_totals(None)["turns"], 0)

    def test_totals_cost_reset_and_denied_cap(self):
        path = os.path.join(self.tmp, "x.jsonl")
        evs = [{"type": "result", "num_turns": 1, "total_cost_usd": c,
                "permission_denials": [
                    {"tool_name": "Bash", "tool_use_id": "u%d-%d" % (i, j),
                     "tool_input": {"command": "cmd %d" % (i * 4 + j)}}
                    for j in range(4)]}
               for i, c in enumerate((1.0, 1.5, 0.2))]
        # A repeated denial (same tool_use_id) is counted once.
        evs.append({"type": "result", "num_turns": 2, "total_cost_usd": 0.25,
                    "permission_denials": [evs[0]["permission_denials"][0],
                                           {"tool_name": "WebFetch"}]})
        with open(path, "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in evs))
        t = squad_runtime.session_totals(path)
        self.assertEqual(t["turns"], 5)
        self.assertEqual(t["denials"], 13)
        self.assertEqual(t["cost_usd"], 1.75)      # 1.5 carried past the drop
        self.assertEqual(len(t["denied"]), squad_runtime.DENIED_CAP)
        self.assertEqual(t["denied_distinct"], 13)
        self.assertEqual(t["last"]["num_turns"], 2)

    # ------------------------------------------------------------ env

    PARENT_ENV = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "zzz",
                  "CLAUDE_CODE_MESSAGING_SOCKET": "/tmp/sock",
                  "CLAUDE_CODE_MESSAGING_TOKEN": "secret-token",
                  "CLAUDE_CODE_CHILD_SESSION": "1",
                  "ANTHROPIC_API_KEY": "dummy-key",
                  "CLAUDE_CONFIG_DIR": "/tmp/claude-config"}

    def test_dry_run_env(self):
        with mock.patch.dict(os.environ, self.PARENT_ENV):
            d = self.pj("squad", "launch", "api", "--dry-run")
            text = self.pm("squad", "launch", "api", "--dry-run")
        self.assertEqual(d["env"], {"PM_DB": os.path.abspath(self.dbfile),
                                    "PM_HOME": self.home, "PM_AGENT": "1"})
        for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
                     "CLAUDE_CODE_MESSAGING_SOCKET",
                     "CLAUDE_CODE_MESSAGING_TOKEN",
                     "CLAUDE_CODE_CHILD_SESSION"):
            self.assertIn(name, d["env_dropped"])
        self.assertNotIn("ANTHROPIC_API_KEY", d["env_dropped"])
        self.assertNotIn("CLAUDE_CONFIG_DIR", d["env_dropped"])
        self.assertIn("new one", d["note"])
        # Overrides are listed sorted by name: PM_AGENT, PM_DB, PM_HOME.
        self.assertIn("\nenv: PM_AGENT=1 PM_DB=%s PM_HOME=%s\n"
                      % (os.path.abspath(self.dbfile), self.home), text)
        self.assertIn("CLAUDE_CODE_SESSION_ID", text)
        self.assertNotIn("secret-token", text)        # names only
        self.assertNotIn("zzz", json.dumps(d))
        # The argv line comes first, unchanged (for an agent, inside a
        # reference-data fence: its prompt carries others' words).
        first = [l for l in text.split("\n")
                 if not l.startswith(("The command line", "`"))][0]
        self.assertTrue(first.startswith(self.fake + " -p "), text)

    def test_spawn_env_drops_parent_session_keeps_auth(self):
        with mock.patch.dict(os.environ, self.PARENT_ENV):
            d = self.launch()
        env = self.records()[0]["env"]
        self.assertEqual(env["PM_DB"], os.path.abspath(self.dbfile))
        self.assertEqual(env["PM_HOME"], self.home)
        for name in squad_runtime.ENV_DROP:
            self.assertNotIn(name, env)
        self.assertFalse([k for k in env if k.startswith(
            squad_runtime.ENV_DROP_PREFIXES)])
        self.assertEqual(env["ANTHROPIC_API_KEY"], "dummy-key")
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/tmp/claude-config")
        self.assertNotIn("note", d)
        self.assertNotIn("env", d)
        self.pj("squad", "stop", "api")
