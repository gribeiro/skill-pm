"""Sprint 21 CLI acceptance checks against an isolated project and store."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


from scripts.qa import proc_guard


ROOT = Path(__file__).resolve().parents[2]
PROJECT = "qa-sprint21"


class Sprint21CliAcceptance(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="qa-sprint21-")))
        home = folder / "home"
        pm_home = home / "pmhome"
        pm_home.mkdir(parents=True)
        self.folder = folder
        self.env = dict(os.environ, HOME=str(home), PM_HOME=str(pm_home),
                        PM_DB=str(pm_home / "pm.db"), PM_INSIGHTS_AUTO="0",
                        PM_CLAUDE_BIN="/nonexistent/claude", PM_CODEX_BIN="/nonexistent/codex",
                        PM_SECRETS="file")
        from pmtool.plugin_trust import AGENT_ENVS
        for marker in (*AGENT_ENVS, "PM_PARENT_SESSION"):
            self.env.pop(marker, None)
        repo = self.command(["git", "init", "-q"])
        self.assertEqual(repo.returncode, 0, repo.stderr)

    def command(self, argv, extra_env=None):
        proc = proc_guard.popen(argv, env=self.env | (extra_env or {}), cwd=self.folder,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                deadline_s=35)
        try:
            stdout, stderr = proc.communicate(timeout=30)
        finally:
            proc_guard.stop(proc)
            proc.qa_watchdog.wait(timeout=10)
        return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)

    def pm(self, *args, status=0, agent=False, as_json=False, extra_env=None):
        cmd = [sys.executable, str(ROOT / "bin/pm"), "-p", PROJECT]
        if as_json:
            cmd.append("--json")
        env = {"PM_AGENT": "1"} if agent else {}
        run = self.command(cmd + list(args), env | (extra_env or {}))
        self.assertEqual(run.returncode, status, (cmd + list(args), run.stdout, run.stderr))
        if as_json:
            return json.loads(run.stdout or run.stderr)
        return (run.stdout if status == 0 else run.stderr).strip()

    def test_test_limit_round_trip_and_cli_refusal(self):
        self.pm("project", "set", "--test-timeout", "73", "--test-cmd", "true")
        before = {"seconds": 73, "set": True, "default": 900}
        self.assertEqual(self.pm("project", "show", as_json=True)["test_timeout"], before)
        error = self.pm("project", "set", "--test-timeout=2.5", status=2, as_json=True)
        self.assertIn("whole number of seconds", error["error"])
        self.assertEqual(self.pm("project", "show", as_json=True)["test_timeout"], before)
        self.pm("project", "set", "--test-timeout", "-")
        self.assertIn("900 seconds (15 minutes), the default", self.pm("project", "show"))

    def test_pm_test_reports_the_project_limit(self):
        # A harmless, deliberately slow project test exercises the real entry point.
        self.pm("project", "set", "--test-timeout", "1", "--test-cmd", "sleep 5")
        result = self.pm("test", str(self.folder), status=1, as_json=True)
        self.assertIn("timed out", result["output"])
        self.assertIn("pm project set --test-timeout", result["output"])
        self.assertLess(result["seconds"], 5)

    def test_qa_budget_rejects_agent_writes_and_above_cap_launch(self):
        from pmtool import db, qa

        with closing(db.connect(Path(self.env["PM_DB"]))) as conn:
            db.upsert_project(conn, PROJECT)
            qa.set_budget(conn, PROJECT, 37)
        self.pm("squad", "add", "audit", "--type", "qa", "--goal", "Review evidence")
        for command in (("project", "set", "--qa-budget", "52"),
                        ("prefs", "set", "qa.budget", "52")):
            with self.subTest(command=command):
                error = self.pm(*command, status=2, agent=True, as_json=True)["error"]
                self.assertIn("QA", error)
                self.assertIn("the user", error.lower())
        for options in (("--budget", "38"), ("--no-budget",)):
            with self.subTest(options=options):
                error = self.pm("squad", "launch", "audit", "--dry-run", *options,
                                status=2, agent=True, as_json=True)["error"]
                self.assertIn("$37", error)
        plan = self.pm("squad", "launch", "audit", "--dry-run", "--budget", "36",
                       agent=True, as_json=True)
        self.assertEqual(plan["budget"], 36)

    def test_connected_window_counts_delayed_codex_subagents(self):
        from pmtool import db

        self.env["PM_HOSTS"] = "1"
        self.pm("project", "set", "--test-cmd", "true")
        parent = {"CODEX_THREAD_ID": "qa-parent"}
        role = self.pm("pm", "claim", as_json=True, extra_env=parent)
        self.assertTrue(role["won"])
        self.pm("pm", "set", "--connected-minutes", "60")
        for child in ("qa-child-one", "qa-child-two"):
            self.pm("status", extra_env={"CODEX_THREAD_ID": child,
                                         "PM_PARENT_SESSION": "codex:qa-parent"})
        # Simulate the wall-clock age after a delay without putting the
        # machine to sleep or invoking any host.
        earlier = (datetime.now(timezone.utc) - timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with closing(db.connect(Path(self.env["PM_DB"]))) as conn, conn:
            conn.execute("UPDATE host_sessions SET last_seen=? WHERE project=?",
                         (earlier, PROJECT))
        status = self.pm("pm", "status", as_json=True)
        rows = status["connected"]
        self.assertEqual([(r["session"], r["is_pm"]) for r in rows], [("qa-parent", True)])
        self.assertEqual({r["session"] for r in rows[0]["subagents"]},
                         {"qa-child-one", "qa-child-two"})

    def test_sprint_rename_follows_task_and_refuses_a_conflict(self):
        self.pm("sprint", "add", "QA original")
        self.pm("sprint", "add", "QA occupied")
        self.pm("task", "add", "check-rename", "Check sprint rename", "--sprint", "QA original")
        self.pm("sprint", "rename", "QA original", "QA renamed", "--dry-run")
        self.assertEqual(self.pm("task", "show", "check-rename", as_json=True)["sprint"], "QA original")
        self.pm("sprint", "rename", "QA original", "QA occupied", status=2)
        self.assertIn("renamed sprint", self.pm("sprint", "rename", "QA original", "QA renamed"))
        self.assertEqual(self.pm("task", "show", "check-rename", as_json=True)["sprint"], "QA renamed")
