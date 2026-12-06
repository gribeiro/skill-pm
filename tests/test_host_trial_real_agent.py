"""A host trial's real-agent opt-in (scripts/host_trial.sh
--allow-real-agent, pmtool/agent_guard.py ``host_trial``;
docs/hosts-checklist.md, "Before the trial", and docs/agent-guard.md,
rule 4).

pm refuses a default-named ``codex`` or ``claude`` from a temporary pm
home. A trial's step 9 (``pm worker launch`` on the ``codex`` runner)
needs one, so the user can allow it when preparing the trial, and only
then. Every launch here finds a fake ``codex`` first on PATH under its
default name (``PM_CODEX_BIN`` unset, so the guard is asked), which only
writes a marker file: a test fails if the guard lets through what it
should refuse, and nothing real is ever started.
"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import agent_guard
from tests import serve_procs
from tests.test_host_trial import TrialCase, report

FAKE = r'''#!/bin/sh
# Fake `codex exec` found on PATH as `codex`: records that it ran.
[ "$1 $2" = "login status" ] && exit 0   # the login check: logged in
cat > /dev/null
echo ran >> "%s"
echo '{"type": "turn.completed"}'
'''

GRANT = ("prepared without the real-agent opt-in: to let a trial start "
         "real agents, prepare a new one at your own terminal with "
         "scripts/host_trial.sh --allow-real-agent (an agent session "
         "cannot give it)")


class RealAgentCase(TrialCase):
    def setUp(self):
        super().setUp()
        self.fakes = os.path.join(self.tmp, "fakes")
        os.makedirs(self.fakes)
        self.ran = os.path.join(self.tmp, "codex-ran")
        with open(os.path.join(self.fakes, "codex"), "w") as f:
            f.write(FAKE % self.ran)
        os.chmod(os.path.join(self.fakes, "codex"), 0o755)

    def prepare(self, name, *extra):
        """A trial made at a terminal (a pseudo-terminal on stdin) with no
        agent marker, as the user would."""
        trial = os.path.join(self.tmp, name)
        master, slave = os.openpty()
        try:
            proc = subprocess.run(
                ["bash", agent_script(), "--dir", trial, "--host", "codex",
                 "--cli-runner", "codex"] + list(extra),
                env=self.env(), stdin=slave, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return trial, proc.stdout

    def pm(self, trial, *argv, rc=0, **extra):
        env = self.env(**extra)
        env["PATH"] = os.pathsep.join([self.fakes, env["PATH"]])
        env.setdefault("CODEX_THREAD_ID", "trial-session")  # the host
        proc = subprocess.run(
            [os.path.join(trial, "bin", "pm")] + list(argv),
            cwd=os.path.join(trial, "project"), env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(proc.returncode, rc, "%s\n%s\n%s" % (
            argv, proc.stdout, proc.stderr))
        return proc

    def task3(self, trial):
        self.pm(trial, "sprint", "add", "Sprint 1", "--goal", "textkit")
        self.pm(trial, "sprint", "start", "Sprint 1")
        with open(os.path.join(trial, "trial.json")) as f:
            name = json.load(f)["cli_model_name"]
        self.pm(trial, "task", "add", "textkit-cli", "A command line",
                "--sprint", "Sprint 1", "--priority", "P1", "--model",
                name, "--detail",
                "A command line. Done when the tests pass.")
        brief = os.path.join(self.tmp, "brief.md")
        with open(brief, "w") as f:
            f.write("Add the command line. Done when the tests pass.\n")
        return brief

    def workers(self, trial):
        return json.loads(self.pm(trial, "worker", "ps", "--json").stdout
                          )["workers"]


def agent_script():
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts", "host_trial.sh")


class TrialRealAgentLaunchTest(RealAgentCase):
    def test_without_the_opt_in_the_launch_is_refused_with_how(self):
        trial, out = self.prepare("plain")
        with open(os.path.join(trial, "trial.json")) as f:
            self.assertIs(json.load(f)["allow_real_agent"], False)
        self.assertIn("real agents: not allowed: pm refuses to start real "
                      "agents from this trial", out)
        brief = self.task3(trial)
        proc = self.pm(trial, "worker", "launch", "textkit-cli", "--brief",
                       brief, "--json", rc=2)
        self.assertIn("pm did not start the real codex (%s)"
                      % os.path.join(self.fakes, "codex"), proc.stderr)
        # (HOME is a temp folder here too; in a real trial it is PM_HOME.)
        self.assertIn("is in a temporary folder, so this is not your real "
                      "setup; it is the host trial in %s, " % trial
                      + GRANT, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(os.path.exists(self.ran), "the fake codex ran")
        self.assertEqual(self.workers(trial), [])
        # The prompt says what to do then.
        with open(os.path.join(trial, "prompt-codex.txt")) as f:
            prompt = f.read()
        self.assertIn("If pm refuses to start a real agent", prompt)
        self.assertIn("continue with the other tasks. Do not try to allow it "
                      "yourself (no PM_ALLOW_REAL_AGENT", prompt)
        self.assert_no_host_started()

    def test_an_agent_setting_the_variable_itself_is_still_refused(self):
        trial, _ = self.prepare("plain")
        brief = self.task3(trial)
        # The host session (CODEX_THREAD_ID), and it under Claude Code or
        # in a run pm started (--force-pm: those aren't the PM session).
        for marker in ("CODEX_THREAD_ID", "CLAUDECODE", "PM_AGENT"):
            extra = {} if marker == "CODEX_THREAD_ID" else {marker: "1"}
            proc = self.pm(trial, "worker", "launch", "textkit-cli",
                           "--brief", brief, "--json", "--force-pm", rc=2,
                           PM_ALLOW_REAL_AGENT="1", **extra)
            self.assertRegex(proc.stderr,
                             "PM_ALLOW_REAL_AGENT=1 is only for you at your "
                             "own terminal, and [A-Z_]+ is set, so an agent")
            self.assertIn("it is the host trial in %s, " % trial + GRANT,
                          proc.stderr)
        self.assertFalse(os.path.exists(self.ran), "the fake codex ran")
        self.assertEqual(self.workers(trial), [])

    def test_with_the_opt_in_the_host_session_launches(self):
        trial, out = self.prepare("allowed", "--allow-real-agent")
        with open(os.path.join(trial, "trial.json")) as f:
            self.assertIs(json.load(f)["allow_real_agent"], True)
        self.assertIn("real agents: ALLOWED (--allow-real-agent): the host "
                      "session can start real, paid agents from this "
                      "trial", out)
        brief = self.task3(trial)
        self.addCleanup(serve_procs.stop_in, trial)
        proc = self.pm(trial, "worker", "launch", "textkit-cli", "--brief",
                       brief, "--max-minutes", "1", "--json")
        pid = json.loads(proc.stdout)["pid"]
        watchdog = serve_procs.proc_watch()
        watch = watchdog.watch(pid, label="host trial worker", deadline_s=60)
        if watch is not None:
            self.addCleanup(watch.wait, timeout=10)
            self.addCleanup(watchdog.release, watch)
        self.assertIn("pm: the host trial in %s was prepared with "
                      "--allow-real-agent: starting the real %s outside "
                      "your real setup" % (trial, os.path.join(
                          self.fakes, "codex")), proc.stderr)
        # The exit record precedes the completion callback. Wait for the
        # worker group, then for the wrapper's watchdog in its own group.
        if watch is not None:
            watch.wait(timeout=30)
        self.assertEqual(serve_procs.settle([trial], wait=30,
                                          any_command=True), [])
        workers = self.workers(trial)
        self.assertEqual([w["status"] for w in workers], ["exited"], workers)
        with open(self.ran) as f:
            self.assertEqual(f.read(), "ran\n")
        self.assert_no_host_started()

    def test_the_opt_in_is_only_the_users(self):
        # From an agent session (at a terminal) and without a terminal.
        for env, stdin, why in (
                (self.env(CODEX_THREAD_ID="x"), "tty",
                 "CODEX_THREAD_ID is set, so an agent is running this"),
                (self.env(CLAUDECODE="1"), "tty", "CLAUDECODE is set"),
                (self.env(PM_AGENT="1"), "tty", "PM_AGENT is set"),
                (self.env(), subprocess.DEVNULL, "stdin is not a terminal")):
            trial = os.path.join(self.tmp, "refused")
            for args in (["--dir", trial], ["--dir", trial, "--dry-run"]):
                master = slave = None
                if stdin == "tty":
                    master, slave = os.openpty()
                try:
                    proc = subprocess.run(
                        ["bash", agent_script(), "--allow-real-agent"]
                        + args, env=env,
                        stdin=slave if stdin == "tty" else stdin, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        timeout=60)
                finally:
                    if slave is not None:
                        os.close(slave)
                        os.close(master)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("refusing --allow-real-agent: ", proc.stderr)
                self.assertIn(why, proc.stderr)
                self.assertIn("run this at your own terminal", proc.stderr)
                self.assertFalse(os.path.exists(trial))
        self.assert_no_host_started()


class TrialRealAgentReportTest(RealAgentCase):
    def observe(self, trial):
        got = json.loads(subprocess.run(
            [sys.executable, report.__file__, "--trial", trial, "--host",
             "codex", "--json"], env=self.env(), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
            check=True).stdout)
        return {s["key"]: s["result"] for s in got["steps"]}

    def test_step_9_says_the_opt_in_was_not_given(self):
        trial, _ = self.prepare("plain")
        self.assertEqual(self.observe(trial)["launch"],
                         "not tried: the real-agent opt-in was not given")
        trial, _ = self.prepare("allowed", "--allow-real-agent")
        self.assertEqual(self.observe(trial)["launch"], "not tried")


class TrialGuardRuleTest(unittest.TestCase):
    """``agent_guard.problem`` on a trial's pm home, without processes."""

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.trial = os.path.join(self.tmp, "trial")
        self.pmhome = os.path.join(self.trial, "pmhome")
        os.makedirs(self.pmhome)
        self.env = {"HOME": os.path.join(self.tmp, "home"),
                    "PM_HOME": self.pmhome,
                    "PM_DB": os.path.join(self.pmhome, "pm.db"),
                    "TMPDIR": self.tmp, "PATH": "/usr/bin:/bin"}
        agent_guard._announced[:] = []
        self.addCleanup(agent_guard._announced.clear)

    def write(self, **over):
        data = {"format": "skillpm-host-trial", "pm_home": self.pmhome,
                "pm_db": os.path.join(self.pmhome, "pm.db"),
                "allow_real_agent": True}
        data.update(over)
        with open(os.path.join(self.trial, "trial.json"), "w") as f:
            json.dump(data, f)

    def problem(self, env):
        with mock.patch("sys.stderr"):
            return agent_guard.problem("/x/codex", agent_guard.CODEX_ENV,
                                       env)

    def test_only_the_trials_own_pm_home_counts(self):
        self.write()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "s"}):
            self.assertIsNone(self.problem(self.env))
            # Another database, a copied trial.json, a fake format, a
            # string "true": the usual refusal, as strict as before.
            for env, over in (
                    (dict(self.env, PM_DB=os.path.join(self.tmp, "o.db")),
                     {}),
                    (self.env, {"pm_home": os.path.join(self.tmp, "x")}),
                    (self.env, {"format": "other"}),
                    (self.env, {"allow_real_agent": "true"})):
                self.write(**over)
                why = self.problem(env)
                self.assertIsNotNone(why, (env, over))
                self.assertIn("is in a temporary folder", why)
        # A test's or worker's temp home (no trial.json): unchanged text.
        os.remove(os.path.join(self.trial, "trial.json"))
        self.assertTrue(self.problem(self.env).endswith(
            "so this is not your real setup; to start it anyway, set "
            "PM_ALLOW_REAL_AGENT=1 at your own terminal"))


if __name__ == "__main__":
    unittest.main()
