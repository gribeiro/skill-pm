"""Sprint 25 public CLI probes with throwaway repos and bounded fake runners."""

import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
MODEL = "qa-s25-sol"
THREAD = "0199a0b1-2c3d-7e4f-8a9b-0c1d2e3f4a5b"
ERROR = "QA Sprint 25 runner refused this model"
KNOWLEDGE_REPORT = """<<<PM-KB-REPORT:1>>>
ENTRY setup
Diagnosis: Review needs a commit to inspect.
Change: Committed the fixture change and let SkillPM record the handoff.
Result: held
<<<END-PM-KB-REPORT>>>
"""


class Sprint25CLI(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="s25-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        home, tools, self.repo = [self.root / p for p in ("home", "bin", "repo")]
        for path in (home, tools, self.repo):
            path.mkdir()
        self.fake = tools / "codex"
        (tools / "python3").symlink_to(sys.executable)
        (tools / "git").symlink_to(shutil.which("git"))
        self.calls = self.root / "argv.jsonl"
        self.db = self.root / "state" / "pm.db"
        self.env = {
            "HOME": str(home), "TMPDIR": str(self.root), "PM_HOSTS": "1",
            "PM_HOME": str(self.db.parent), "PM_DB": str(self.db),
            "PM_INSIGHTS_AUTO": "0", "PM_SECRETS": "file",
            "PM_CODEX_BIN": str(self.fake), "PM_CLAUDE_BIN": "/nonexistent/claude",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.invalid",
            "GIT_COMMITTER_NAME": "QA", "GIT_COMMITTER_EMAIL": "qa@example.invalid",
            "PYTHONPATH": str(ROOT),
            "PATH": f"{tools}:/usr/bin:/bin:/usr/sbin:/sbin",
        }
        self.fake.write_text(f"""#!{sys.executable}
import json, os, pathlib, subprocess, sys, time
args = sys.argv[1:]
with open({str(self.calls)!r}, "a") as out:
    out.write(json.dumps(args) + "\\n")
if args == ["--version"]:
    print("codex-cli 0.0.0-qa")
elif args[:2] == ["debug", "models"]:
    if os.getenv("S25_BUNDLED") and "--bundled" not in args:
        sys.exit(1)
    print(json.dumps({{"models": [{{"slug": {MODEL!r}, "display_name": "QA Sprint 25",
          "visibility": "list", "priority": 1, "supported_in_api": True}}]}}))
elif args[:2] == ["login", "status"]:
    if os.getenv("S25_LOGIN_FAIL"):
        print("Not logged in")
        sys.exit(1)
    print("Logged in using ChatGPT")
elif args[0] == "exec":
    sys.stdin.read()
    mode = os.getenv("S25_MODE", "commit")
    time.sleep(1)
    if mode == "error":
        print(json.dumps({{"type": "error", "message": {ERROR!r}}}), flush=True)
        sys.exit(1)
    if mode == "commit":
        pathlib.Path("qa.txt").write_text("QA worker\\n")
        subprocess.run(["git", "add", "qa.txt"], check=True, timeout=10)
        subprocess.run(["git", "commit", "-qm", "QA worker output"], check=True, timeout=10)
    if os.getenv("S25_KB"):
        print(json.dumps({{"type": "item.completed", "item": {{
            "type": "agent_message", "text": {KNOWLEDGE_REPORT!r}}}}}))
    print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 100,
        "cached_input_tokens": 25, "output_tokens": 10}}}}))
else:
    sys.exit(97)
""")
        self.fake.chmod(0o755)
        self.cmd("git", "init", "-qb", "main")
        self.cmd("git", "commit", "-qm", "initial", "--allow-empty")
        self.brief = self.root / "brief.md"
        self.brief.write_text("Create and commit qa.txt.\n")
        self.pm("project", "set", "--base", "main", "--goal", "QA",
                "--test-cmd", "test -f qa.txt", "--max-workers", "3")

    def cmd(self, *args, rc=0, cwd=None, env=None, **kwargs):
        result = subprocess.run(
            args, cwd=cwd or self.repo, env={**self.env, **(env or {})},
            text=True, capture_output=True, timeout=30, **kwargs)
        self.assertEqual(result.returncode, rc,
                         f"{args}: {result.stdout}\n{result.stderr}")
        return result

    def pm(self, *args, **kwargs):
        return self.cmd(str(ROOT / "bin/pm"), "-p", "qa", *args, **kwargs)

    def j(self, *args, **kwargs):
        return json.loads(self.pm("--json", *args, **kwargs).stdout)

    def add(self, slug, *args):
        self.pm("task", "add", slug, slug.capitalize(), *args)

    def model(self, name=MODEL, *args):
        self.pm("model", "add", name, "--preset", "codex", *args)

    def launch(self, slug, model=MODEL, *args, **kwargs):
        return self.pm("worker", "launch", slug, "--brief", str(self.brief),
                       "--model", model, "--max-minutes", "1", *args, **kwargs)

    def wait(self, *args, rc=0):
        return self.j("request", "wait", "--interval", "0.2", *args, rc=rc)

    def ended(self, slug):
        # SQLite reads cannot trigger a wrapper refresh.
        deadline = time.monotonic() + 10
        with sqlite3.connect(self.db) as conn:
            while time.monotonic() < deadline:
                row = conn.execute(
                    "SELECT status, owner FROM tasks WHERE slug = ?", (slug,)
                ).fetchone()
                if row and row[0] == "review":
                    return row
                time.sleep(0.05)
        self.fail(f"Worker never moved {slug} to review, last status {row}")

    def trial(self, name, *args, **kwargs):
        return self.cmd("bash", str(ROOT / "scripts/host_trial.sh"),
                        "--dir", str(self.root / name), "--host", "codex",
                        *args, **kwargs)

    def report_steps(self, trial):
        result = self.cmd(sys.executable, str(ROOT / "scripts/host_trial_report.py"),
                          "--trial", str(trial), "--host", "codex", "--json")
        return {step["n"]: step["result"] for step in json.loads(result.stdout)["steps"]}

    def test_trial_project_prompt_and_home_status(self):
        report = self.trial("trial")
        trial = self.root / "trial"
        metadata = json.loads((trial / "trial.json").read_text())
        self.assertEqual(metadata["cli_model_name"], MODEL)
        self.assertFalse(metadata["allow_real_agent"])
        self.assertTrue(metadata["install_check"]["codex"])
        prompt = (trial / "prompt-codex.txt").read_text()
        self.assertIn(prompt.strip(), report.stdout)
        self.assertIn(f"Data folder and its database must be inside {trial}", prompt)
        self.assertIn("`Install:` and `pm runs from:` lines name the SkillPM checkout", prompt)
        self.assertIn("`route --sprint --json`", prompt.replace(f"{trial}/bin/pm ", ""))
        status = self.cmd(str(trial / "bin/pm"), "home", "status",
                          cwd=trial / "project").stdout
        self.assertIn(str(trial / "pmhome/pm.db"), status)
        self.assertIn(str(ROOT), status)
        self.cmd(sys.executable, "-m", "unittest", "discover", "-s", "tests",
                 cwd=trial / "project")
        no_opt_in = self.trial("denied", "--allow-real-agent", rc=2,
                               env={"CODEX_THREAD_ID": "qa-host"})
        self.assertIn("agent", no_opt_in.stderr)
        self.assertFalse((self.root / "denied").exists())
        steps = self.report_steps(trial)
        self.assertTrue(steps[1].startswith("not tried"), steps[1])
        for n in (5, 7, 8, 9, 10, 14, 15):
            self.assertNotEqual(steps[n], "works", f"step {n} overclaimed an empty trial")

    @unittest.expectedFailure
    def test_printed_codex_start_matches_checklist(self):
        result = self.trial("dry-run", "--dry-run")
        self.assertFalse((self.root / "dry-run").exists())
        start, = re.findall(r"^  cd .* codex.*$", result.stdout, re.MULTILINE)
        self.assertRegex(start, r"codex (?:-s|--sandbox) danger-full-access")

    @unittest.expectedFailure
    def test_host_report_needs_the_board_database_path(self):
        self.trial("trial")
        trial = self.root / "trial"
        pmhome = trial / "pmhome"
        meta = json.loads((trial / "trial.json").read_text())
        (pmhome / "serve.json").write_text(json.dumps({
            "port": meta["board_port"], "started": meta["created"],
        }))
        (pmhome / "serve.log").write_text('127.0.0.1 "GET / HTTP/1.1" 200 -\n')
        result = self.report_steps(trial)[5]
        self.assertNotEqual(result.split(":", 1)[0], "works", result)

    def test_git_folder_orientation(self):
        if os.geteuid() == 0:
            self.skipTest("root can still write chmod 555 folders")
        self.assertIsNone(self.j("orient")["git_not_writable"])
        folder = self.repo / ".git"
        prior = folder.stat().st_mode & 0o777
        folder.chmod(0o555)
        try:
            args = {"env": {"CODEX_THREAD_ID": "qa-orient"}}
            text = self.pm("orient", **args).stdout
            warning = [line for line in text.splitlines() if "can't write" in line]
            self.assertEqual(len(warning), 1, text)
            self.assertIn("restart the session with .git writable", warning[0])
            self.assertEqual(self.j("orient", **args)["git_not_writable"]["path"],
                             str(folder))
        finally:
            folder.chmod(prior)

    def test_route_plan_follows_the_host(self):
        self.model(MODEL, "--model-id", MODEL)
        self.model("qa-fallback", "--model-id", "qa-fallback")
        self.pm("sprint", "add", "Textkit")
        self.pm("sprint", "start", "Textkit")
        self.pm("route", "rule", "add", "--label", "codex", "--model", MODEL)
        self.add("default", "--sprint", "Textkit")
        self.add("rule", "--sprint", "Textkit", "--label", "codex")
        self.add("explicit", "--sprint", "Textkit", "--model", MODEL)
        fake_claude = self.fake.with_name("claude")
        fake_claude.write_text("#!/bin/sh\nexit 97\n")
        fake_claude.chmod(0o755)
        env = {"PM_CLAUDE_BIN": str(fake_claude)}
        for host, expected in (("codex", ["worker_launch", "subagent", "subagent"]),
                               ("claude-code", ["subagent", "worker_launch", "worker_launch"])):
            with self.subTest(host=host):
                table = self.pm("route", "--sprint", "--host", host, env=env).stdout
                self.assertIn(f"Sprint Textkit, host {host}: 3 open tasks", table)
                self.assertIn("project default", table)
                self.assertIn("rule 1: label codex", table)
                rows = self.j("route", "--sprint", "--host", host, env=env)["tasks"]
                self.assertEqual([r["launch"]["how"] for r in rows], expected)
        self.fake.rename(self.fake.with_name("codex-off"))
        missing = self.pm("route", "--sprint", "--host", "claude-code", env=env).stdout
        self.assertIn(f"can't start: the codex program {self.fake} is not there", missing)
        self.pm("model", "update", MODEL, "--host-alias", "codex=",
                "--option", "fallback=qa-fallback")
        rows = self.j("route", "--sprint", "--host", "codex", env=env)["tasks"]
        self.assertEqual(rows[-1]["launch"]["host_model"], "qa-fallback")
        self.assertFalse(self.calls.exists(), "routing executed a runner")

    def test_codex_sandbox_preflight_and_wrapper_review(self):
        self.model()
        self.add("readable", "--model", MODEL)
        show = self.pm("model", "show", MODEL).stdout
        self.assertIn("sandbox: none: a Codex worker on this model runs with your full file and network access", show)
        dry = json.loads(self.launch("readable", MODEL, "--dry-run", "--json").stdout)
        argv = dry["argv"]
        self.assertEqual(argv[1:], ["exec", "--cd", dry["worktree"], "--sandbox",
                                    "danger-full-access", "--json",
                                    "--skip-git-repo-check", "-"])
        failure = self.launch("readable", MODEL, rc=2, env={"S25_LOGIN_FAIL": "1"})
        self.assertIn("codex is not logged in", failure.stderr)
        self.assertEqual(self.cmd("git", "branch", "--list", "pm/*").stdout, "")
        self.assertEqual(self.j("run", "list", "readable")["runs"], [])
        launched = json.loads(self.launch("readable", MODEL, "--json",
                                          env={"S25_KB": "1"}).stdout)
        self.assertEqual(self.ended("readable"), ("review", "pm"))
        run, = self.j("run", "list", "readable")["runs"]
        self.assertEqual((run["runner"], run["host"], run["outcome"]),
                         ("codex", None, "ok"))
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertIn(["exec", "--cd", launched["worktree"], "--sandbox",
                       "danger-full-access", "--json", "--skip-git-repo-check", "-"], calls)
        task = self.j("task", "show", "readable")
        self.assertIn("worker ended (exit 0, 1 commit): ready for review", str(task))
        events = self.j("log", "--task", "readable")["events"]
        finished, = [event for event in events if event["kind"] == "run_finish"]
        self.assertEqual(finished["data"]["kb"]["attempts"], 1)
        landed = self.j("merge", "readable", "--no-push")
        self.assertEqual(landed["kb_reminder"]["outcomes"], 1)
        self.assertEqual((self.repo / "qa.txt").read_text(), "QA worker\n")
        self.assertEqual(self.j("task", "show", "readable")["status"], "done")

    def test_wait_wakes_once_and_failure_quotes_runner(self):
        self.model(MODEL, "--model-id", MODEL)
        self.add("failed")
        launch = json.loads(self.launch("failed", MODEL, "--json",
                                        env={"S25_MODE": "error"}).stdout)
        result = self.wait("--timeout", "8")
        end, = result["needs_pm"]["workers_ended"]
        self.assertEqual((end["slug"], end["commits"], end["exit_code"]),
                         ("failed", 0, 1))
        self.assertGreater(result["waited_seconds"], 0)
        self.assertLess(time.time() - (Path(launch["transcript"]).parent /
                                      "exit.json").stat().st_mtime, 2)
        self.wait("--timeout", "0", rc=1)
        run, = self.j("run", "list", "failed")["runs"]
        self.assertEqual(run["outcome"], "failed")
        self.assertIn(ERROR, run["verdict"])
        self.assertEqual(self.j("task", "show", "failed")["status"], "in_progress")

    def test_model_discovery_registration_and_verification(self):
        listed = self.pm("model", "discover", "codex").stdout
        self.assertIn(MODEL, listed)
        self.assertIn("new", listed)
        fallback = self.pm("model", "discover", "codex", env={"S25_BUNDLED": "1"})
        self.assertIn("from the catalog shipped with codex", fallback.stdout)
        refused = self.pm("model", "discover", "codex", "--register", rc=2,
                          env={"PM_AGENT": "1", "PM_WORKER_TASK": "foo"})
        self.assertIn("PM", refused.stderr)
        self.pm("model", "discover", "codex", "--register")
        prior = self.j("model", "show", MODEL)
        self.assertFalse(prior["options"]["discovered"]["verified"])
        self.pm("model", "discover", "codex", "--register")
        self.assertEqual(self.j("model", "show", MODEL), prior)
        self.add("verify")
        self.launch("verify")
        self.ended("verify")
        self.assertTrue(self.j("model", "show", MODEL)["options"]["discovered"]["verified"])

    def test_slot_pools_keep_the_codex_cap_separate(self):
        self.model(MODEL, "--model-id", MODEL)
        self.pm("sprint", "add", "Slots")
        self.pm("sprint", "start", "Slots")
        self.pm("project", "slots", MODEL, "4")
        sol = [f"sol-{i}" for i in range(1, 6)]
        opus = [f"opus-{i}" for i in range(1, 5)]
        for slug in sol + opus:
            self.add(slug, "--sprint", "Slots", "--model",
                     MODEL if slug in sol else "opus")
        for slug in opus[:3] + sol[:2]:
            self.pm("task", "move", slug, "in_progress", "--owner", "worker")
            self.pm("run", "start", slug)
        self.assertIn(f"2 of 4 {MODEL}", self.pm("status").stdout)
        self.assertIn("3 tasks ready for it", self.pm("status").stdout)
        for slug in sol[2:4]:
            self.pm("run", "start", slug)
        refused = self.pm("run", "start", sol[4], rc=2)
        self.assertIn("4 of 4 worker slots in use", refused.stderr)
        self.assertIn(MODEL, refused.stderr)
        self.assertEqual(self.j("run", "list", sol[4])["runs"], [])
        self.pm("run", "start", opus[3])
        self.pm("project", "slots", MODEL, "-")
        self.assertIn("shared (every other model): 3 slots, 8 running",
                      self.pm("project", "slots").stdout)

    def test_exit_zero_without_a_commit_keeps_task_in_progress(self):
        self.model(MODEL, "--model-id", MODEL)
        self.add("no-commit")
        self.launch("no-commit", MODEL, env={"S25_MODE": "no-commit"})
        result = self.wait("--timeout", "8")
        end, = result["needs_pm"]["workers_ended"]
        self.assertEqual((end["commits"], end["exit_code"]), (0, 0))
        task = self.j("task", "show", "no-commit")
        self.assertEqual(task["status"], "in_progress")
        self.assertIn("worker ended without a commit: look at its worktree", str(task))

    def test_module_entry_point_denies_worker_pm_actions(self):
        self.add("work")
        self.pm("sprint", "add", "Next")
        for args in (("merge", "work", "--no-push"),
                     ("sprint", "start", "Next"), ("recover", "--apply")):
            with self.subTest(args=args):
                error = self.cmd(sys.executable, "-m", "pmtool.cli",
                                 "-p", "qa", *args, rc=2,
                                 env={"PM_AGENT": "1", "PM_WORKER_TASK": "work"}).stderr
                self.assertIn("PM", error)
        self.pm("sprint", "start", "Next")

    def test_codex_transcript_attachment_runner_and_cost(self):
        self.model("gpt-test-codex", "--model-id", "gpt-test-codex")
        self.add("transcript", "--model", "gpt-test-codex")
        host = {"CODEX_THREAD_ID": "qa-pm", "PM_HOSTS": "1"}
        self.pm("pm", "claim", env=host)
        start = self.j("run", "start", "transcript", env=host)
        self.assertEqual((start["runner"], start["host"]), ("subagent", "codex"))
        sessions = Path(self.env["HOME"]) / ".codex/sessions/2026/12/01"
        sessions.mkdir(parents=True)
        fixture = ROOT / "tests/fixtures/transcripts/codex-rollout-usage.jsonl"
        data = fixture.read_text()
        fixture_id = json.loads(data.splitlines()[0])["payload"]["id"]
        (sessions / f"rollout-2026-12-01T10-00-00-{THREAD}.jsonl").write_text(
            data.replace(fixture_id, THREAD))
        child = {**host, "CODEX_THREAD_ID": THREAD, "PM_PARENT_SESSION": "codex:qa-pm"}
        self.pm("run", "attach", "transcript", "--codex-thread", THREAD, env=child)
        self.pm("pm", "claim", rc=1, env={**host, "CODEX_THREAD_ID": "qa-other"})
        run, = self.j("run", "list", "transcript")["runs"]
        self.assertEqual(run["model_used"], "gpt-test-codex")
        usage = self.pm("run", "transcript", "transcript").stdout
        self.assertIn("20,000 input tokens (15,000 cached), 1,000 output tokens", usage)
        self.assertIn("cost not known", usage)
        self.pm("model", "update", "gpt-test-codex", "--option",
                'price={"input":2,"cached_input":0.5,"output":10}')
        self.assertIn("cost $0.0275", self.pm("run", "transcript", "transcript").stdout)
        events = self.j("log", "--limit", "50")["events"]
        self.assertTrue(any(e["kind"] == "run_start" and e["host_session"] == "codex:qa-pm"
                            for e in events), events)
        self.assertTrue(any(e["kind"] == "role_refused" for e in events), events)
