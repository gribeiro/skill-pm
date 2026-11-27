"""Squad leads under load and at the edges: a ``ps`` that fails or times
out never makes a live lead look dead; leads run under the wrapper, so
their exit is recorded on disk; ``--no-budget``/``--budget 0`` clear a
cap for good; a lead that stopped with tasks in progress gets a resume
message about its cut-off workers. Leads are a fake ``claude``.
"""

import errno
import os
import shlex
import signal
import subprocess
from unittest import mock

from pmtool import squad_runtime, squads
from tests.test_cli import git
from tests.test_squad_runtime import SquadRuntimeCase

_REAL_RUN = subprocess.run


def failing_ps(how="timeout"):
    """Patch ``subprocess.run`` so every ``ps`` call fails as on a loaded
    machine (a timeout, or a fork that fails); other commands run."""
    def run(argv, *a, **kw):
        if argv and argv[0] == "ps":
            if how == "timeout":
                raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
            raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
        return _REAL_RUN(argv, *a, **kw)
    return mock.patch.object(subprocess, "run", run)


class LivenessUnderLoadTest(SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        squads.clear_liveness_cache()
        self.addCleanup(squads.clear_liveness_cache)

    def api(self):
        return {r["name"]: r for r in self.pj("squad", "ps")["squads"]}["api"]

    def test_ps_fails_for_live_lead(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress")
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        for how in ("timeout", "fork"):
            with failing_ps(how):
                self.assertEqual(squad_runtime.lead_check(
                    d["pid"], d["exit_file"]), None)
                self.assertTrue(squad_runtime.lead_alive(d["pid"]))
                self.assertIsNone(squad_runtime.cmdline(d["pid"]))
                api = self.api()
                text = self.pm("squad", "ps")
                st = {r["name"]: r for r in self.pj(
                    "status", "--squads")["squads"]}["api"]
                _, err = self.pfail("squad", "launch", "api")
                _, err_stop = self.pfail("squad", "stop", "api")
            self.assertEqual((api["status"], api["alive"], api["liveness"],
                              api["exited_now"]),
                             ("running", True, "unknown", False), how)
            self.assertFalse(api["needs_resume"])
            self.assertIn("pid %d unknown (ps failed; kept as alive, checked "
                          "again next time)" % d["pid"], text)
            self.assertTrue(st["alive"])
            self.assertFalse(st["needs_resume"])
            self.assertIn("couldn't check", err)
            self.assertIn("nothing was started", err)
            self.assertIn("nothing was signalled", err_stop)
            self.assertEqual(self.events("squad_exit"), [])
            self.assertEqual(self.events("squad_stop"), [])
            self.assertEqual(self.pj("squad", "show", "api")["status"],
                             "running")
            # Rechecked next time: ps works again, and it is alive.
            api = self.api()
            self.assertEqual((api["alive"], api["liveness"]),
                             (True, "alive"))
        self.pj("squad", "stop", "api")

    def test_unknown_keeps_last_board_answer_and_is_not_cached(self):
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        sq = self.pj("squad", "show", "api")
        sq["project"] = "demo"
        self.assertEqual(squads.lead_check(sq), (True, True))
        calls = []
        real = squad_runtime.lead_check

        def counted(pid, exit_file=None):
            calls.append(pid)
            return real(pid, exit_file)
        with failing_ps(), mock.patch.object(squad_runtime, "lead_check",
                                             counted):
            # Marked stopped but last seen alive: the last answer wins.
            self.assertEqual(squads.lead_check(dict(sq, status="stopped")),
                             (True, False))
            squads.lead_check(sq, ttl=0)
            self.assertEqual(len(calls), 2)        # checked each time
        squads.clear_liveness_cache()
        with failing_ps():
            # No earlier answer: the squad's status is the last known one.
            self.assertEqual(squads.lead_check(sq), (True, False))
            self.assertEqual(squads.lead_check(dict(sq, status="stopped")),
                             (False, False))
        self.pj("squad", "stop", "api")

    def test_ps_fails_for_dead_lead(self):
        # With an exit record: dead, whatever ps says.
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.launch()
        self.wait_for(lambda: os.path.exists(d["exit_file"]))
        with failing_ps():
            api = self.api()
        self.assertEqual((api["status"], api["alive"], api["liveness"],
                          api["exited_now"]), ("stopped", False, "dead", True))
        self.assertEqual((api["exit_code"], api["exit_signal"]), (0, None))
        self.assertTrue(api["exit"].startswith("exit status 0 at "))
        self.assertIn("\n  exit: exit status 0 at ", self.pm("squad", "ps"))
        ev = self.events("squad_exit")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["data"]["exit"]["returncode"], 0)

    def test_ps_fails_for_killed_lead(self):
        # SIGKILLed (no exit record): the pid is gone, so dead.
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        os.killpg(d["pid"], signal.SIGKILL)
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        with failing_ps():
            api = self.api()
        self.assertEqual((api["status"], api["alive"], api["liveness"]),
                         ("stopped", False, "dead"))
        self.assertIsNone(api["exit"])
        self.assertEqual(len(self.events("squad_exit")), 1)

    def test_check_other_command_and_zombie(self):
        proc = subprocess.Popen(["sleep", "60"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        # A positive "different command" is dead; a failed ps is unknown.
        self.assertIs(squad_runtime.lead_check(proc.pid), False)
        self.assertIs(squad_runtime.lead_check(proc.pid, "/nope.json"), False)
        with failing_ps():
            self.assertIsNone(squad_runtime.lead_check(proc.pid))
        self.assertEqual(squad_runtime.ps_command(proc.pid)[0], "ok")
        proc.kill()
        proc.wait()
        self.assertEqual(squad_runtime.ps_command(proc.pid), ("gone", None))
        self.assertIs(squad_runtime.lead_check(proc.pid), False)

    def test_wrapped_stop_records_exit(self):
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        rec = self.records()[0]
        self.assertEqual(rec["ppid"], d["pid"])
        self.assertNotEqual(rec["pid"], d["pid"])
        st = squad_runtime.read_state("demo", "api")
        self.assertEqual(st["exit_file"], d["exit_file"])
        self.assertEqual(st["runs"][-1]["exit_file"], d["exit_file"])
        self.assertEqual(st["argv"], d["argv"])     # claude's, not the wrapper's
        out = self.pj("squad", "stop", "api")
        self.assertEqual(out["signals"], ["SIGINT"])
        self.assertFalse(squad_runtime.pid_exists(rec["pid"]))
        ex = squad_runtime.read_json(d["exit_file"])
        self.assertEqual((ex["returncode"], ex["signals_received"]),
                         (0, ["SIGINT"]))
        self.assertEqual(self.events("squad_stop")[0]["data"]["exit"]
                         ["signals_received"], ["SIGINT"])
        api = self.api()
        self.assertIn("(after SIGINT)", api["exit"])

    def test_unwrapped_lead_still_recognised(self):
        # A lead started before leads were wrapped: no exit_file in its
        # state; the pid is claude's own.
        proc = subprocess.Popen([self.fake, "--session-id", "s1"],
                                stdout=subprocess.DEVNULL,
                                start_new_session=True)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        self.wait_for(lambda: self.records())
        squad_runtime.write_state("demo", "api", {"session": "s1",
                                                  "pid": proc.pid})
        self.pm("squad", "update", "api", "--status", "running",
                "--lead-pid", str(proc.pid), "--lead-session", "s1")
        api = self.api()
        self.assertEqual((api["alive"], api["liveness"], api["exit_file"]),
                         (True, "alive", None))
        with failing_ps():
            self.assertEqual(self.api()["liveness"], "unknown")
        out = self.pj("squad", "stop", "api")
        self.assertEqual(out["signals"], ["SIGINT"])
        self.assertEqual(self.api()["status"], "stopped")


class BudgetTest(SquadRuntimeCase):
    def budget(self, argv):
        return (argv[argv.index("--max-budget-usd") + 1]
                if "--max-budget-usd" in argv else None)

    def test_inherit_override_clear(self):
        d = self.launch("--budget", "3")
        self.assertEqual((d["budget"], self.budget(d["argv"])), (3.0, "3"))
        self.assertIn("budget: $3", self.pm("squad", "ps"))
        self.assertEqual(self.pj("squad", "ps")["squads"][0]["budget"], 3.0)
        self.pj("squad", "stop", "api")
        # Inherit.
        dry = self.pj("squad", "resume", "api", "--dry-run")
        self.assertEqual(self.budget(dry["argv"]), "3")
        # Override (a dry run stores nothing).
        dry = self.pj("squad", "resume", "api", "--dry-run", "--budget", "5")
        self.assertEqual(self.budget(dry["argv"]), "5")
        self.assertEqual(self.budget(self.pj("squad", "resume", "api",
                                             "--dry-run")["argv"]), "3")
        # Clear: stored, so the next resume stays uncapped.
        r = self.pj("squad", "resume", "api", "--no-budget")
        self.pids.append(r["pid"])
        self.assertIsNone(self.budget(r["argv"]))
        self.assertEqual((r["budget"], r["budget_note"]), (None, "no cost cap"))
        self.wait_for(lambda: len(self.records()) == 2)
        self.assertNotIn("--max-budget-usd", self.records()[1]["argv"])
        self.assertIsNone(squad_runtime.read_state("demo", "api")["budget"])
        api = self.pj("squad", "ps")["squads"][0]
        self.assertIsNone(api["budget"])
        self.assertIn("\n  budget: none\n", self.pm("squad", "ps"))
        self.pj("squad", "stop", "api")
        dry = self.pj("squad", "resume", "api", "--dry-run")
        self.assertIsNone(self.budget(dry["argv"]))
        self.assertIn("budget: none", self.pm("squad", "resume", "api",
                                              "--dry-run"))
        # And a cap can come back.
        dry = self.pj("squad", "resume", "api", "--dry-run", "--budget", "2")
        self.assertEqual(self.budget(dry["argv"]), "2")

    def test_budget_zero_and_errors(self):
        d = self.pj("squad", "launch", "api", "--dry-run", "--budget", "0")
        self.assertIsNone(self.budget(d["argv"]))
        self.assertIsNone(d["budget"])
        self.assertIn("same as --no-budget", d["budget_note"])
        text = self.pm("squad", "launch", "api", "--dry-run", "--budget", "0")
        self.assertIn("budget: none (--budget 0 means no cost cap, same as "
                      "--no-budget)", text)
        d = self.pj("squad", "launch", "api", "--dry-run", "--no-budget")
        self.assertIsNone(self.budget(d["argv"]))
        _, err = self.pfail("squad", "launch", "api", "--dry-run",
                            "--budget", "-1")
        self.assertIn("0 (same as --no-budget) for no cap", err)
        self.pfail("squad", "launch", "api", "--dry-run", "--budget", "1",
                   "--no-budget")
        # --budget 0 on a resume clears an inherited cap too.
        self.launch("--budget", "3")
        self.pj("squad", "stop", "api")
        r = self.pj("squad", "resume", "api", "--budget", "0")
        self.pids.append(r["pid"])
        self.assertIsNone(self.budget(r["argv"]))
        self.assertIsNone(squad_runtime.read_state("demo", "api")["budget"])
        self.pj("squad", "stop", "api")


class LeadEndsEarlyTest(SquadRuntimeCase):
    RULE = "Never end your turn while one of your workers"

    def rules(self, argv):
        return argv[argv.index("--append-system-prompt") + 1]

    def test_rule_in_every_lead_prompt(self):
        d = self.pj("squad", "launch", "api", "--dry-run")
        self.assertEqual(d["argv"][2], "/pm squad-lead api: HTTP API")
        self.assertIn(self.RULE, self.rules(d["argv"]))
        self.assertIn("pm squad show api --json", self.rules(d["argv"]))
        self.launch()
        self.pj("squad", "stop", "api")
        for extra in ((), ("--message", "Fix the tests")):
            argv = self.pj("squad", "resume", "api", "--dry-run",
                           *extra)["argv"]
            self.assertIn(self.RULE, self.rules(argv))
        self.assertIn("Don't end your turn while a worker is running",
                      squad_runtime.DEFAULT_RESUME_MESSAGE)

    def test_cut_off_worker_resume_message(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress", "--owner", "worker",
                "--branch", "pm/t1")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.launch()
        self.wait_for(lambda: os.path.exists(d["exit_file"]))
        api = self.pj("squad", "ps")["squads"][0]
        st = {r["name"]: r for r in self.pj(
            "status", "--squads")["squads"]}["api"]
        for row in (api, st):
            self.assertTrue(row["needs_resume"])
            self.assertIn("1 in progress with no live lead: t1 (its worker "
                          "was probably cut off", row["resume_reason"])
        self.assertEqual(api["resume_cmd"], st["resume_cmd"])
        cmd = shlex.split(api["resume_cmd"])
        self.assertEqual(cmd[:4], ["pm", "squad", "resume", "api"])
        msg = cmd[cmd.index("--message") + 1]
        self.assertIn("task t1 was in progress", msg)
        self.assertIn("check its worktree for uncommitted work", msg)
        self.assertIn("restart its worker in that worktree", msg)
        # The suggested command runs as is.
        argv = self.pj("squad", *cmd[2:], "--dry-run")["argv"]
        self.assertEqual(argv[2], msg)
        # Several tasks.
        self.assertIn("tasks t1, t2 were in progress",
                      squad_runtime.cut_off_message("api", ["t1", "t2"]))
        # Only ready work: the plain resume command.
        self.assertEqual(squads.resume_cmd({"name": "api",
                                            "lead_session": "s"}),
                         "pm squad resume api")

    def test_recover_keeps_cut_off_work(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        wt = os.path.join(self.tmp, "wt-t1")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/t1", "main")
        with open(os.path.join(wt, "half.py"), "w") as f:
            f.write("work = 'in progress'\n")
        self.pm("task", "move", "t1", "in_progress", "--owner", "worker",
                "--branch", "pm/t1")
        for apply in ((), ("--apply",)):
            d = self.pj("recover", "--squad", "api", *apply)
            [t] = d["tasks"]
            self.assertEqual((t["slug"], t["action"], t["applied"]),
                             ("t1", "needs_resume", False))
            self.assertEqual((t["worktree"], t["dirty_count"]),
                             (os.path.realpath(wt), 1))
        self.assertIn("needs resume: t1", self.pm("recover", "--squad",
                                                  "api"))
        self.assertEqual(self.pj("task", "show", "t1")["status"],
                         "in_progress")
        self.assertTrue(os.path.exists(os.path.join(wt, "half.py")))
