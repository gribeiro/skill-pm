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


class Sprint25Fixture(unittest.TestCase):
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

    def trial_pm(self, trial, *args, **kwargs):
        env = {"PM_CODEX_BIN": str(self.fake)}
        env.update(kwargs.pop("env", {}))
        return self.cmd(str(trial / "bin/pm"), *args, cwd=trial / "project",
                        env=env, **kwargs)


class Sprint25CLI(Sprint25Fixture):
    def test_trial_project_prompt_and_home_status(self):
        report = self.trial("trial")
        trial = self.root / "trial"
        metadata = json.loads((trial / "trial.json").read_text())
        self.assertEqual(metadata["cli_model_name"], "trial-cli")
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

    def test_printed_codex_start_matches_checklist(self):
        result = self.trial("dry-run", "--dry-run")
        self.assertFalse((self.root / "dry-run").exists())
        start, = re.findall(r"^  cd .* codex.*$", result.stdout, re.MULTILINE)
        self.assertRegex(start, r"codex (?:-s|--sandbox) danger-full-access")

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

    def test_trial_default_omits_model_from_codex_exec(self):
        self.trial("default-trial", "--host", "claude-code")
        trial = self.root / "default-trial"
        model = json.loads((trial / "trial.json").read_text())["cli_model_name"]
        self.trial_pm(trial, "task", "add", "probe", "Trial worker", "--model", model)
        result = self.trial_pm(trial, "--json", "worker", "launch", "probe",
                               "--brief", str(self.brief), "--dry-run")
        self.assertNotIn("--model", json.loads(result.stdout)["argv"])

    def test_trial_explicit_model_and_host_specific_plan(self):
        claude = self.fake.with_name("claude")
        claude.write_text("#!/bin/sh\nexit 97\n")
        claude.chmod(0o755)
        self.trial("mixed-trial", "--host", "claude-code")
        mixed = self.root / "mixed-trial"
        meta_file = mixed / "trial.json"
        meta = json.loads(meta_file.read_text())
        self.assertFalse(meta["allow_real_agent"])
        self.assertEqual(meta["step9"]["codex"], {"runner": "claude", "model": "opus"})
        self.assertEqual(meta["step9"]["claude-code"], {"runner": "codex", "model": "trial-cli"})
        for host, phrases in {
            "codex": ("task 3 to start as a sub-agent", "--model opus", "--runner claude"),
            "claude-code": ("Expect task 3 to start through", "on the codex runner"),
        }.items():
            prompt = (mixed / f"prompt-{host}.txt").read_text()
            for phrase in ("route --sprint --json", "launch.how", "launch.why",
                           "Data folder and its database must be inside", *phrases):
                self.assertIn(phrase, prompt)
        self.assertIn("opt-in was not given", self.report_steps(mixed)[9])
        meta["step9"]["codex"] = None
        meta_file.write_text(json.dumps(meta))
        self.assertIn("no worker launch was expected", self.report_steps(mixed)[9])

        self.trial("explicit-trial", "--cli-model", "qa-explicit")
        explicit = self.root / "explicit-trial"
        self.trial_pm(explicit, "task", "add", "probe", "Trial worker",
                      "--model", "trial-cli")
        result = self.trial_pm(explicit, "--json", "worker", "launch", "probe",
                               "--brief", str(self.brief), "--dry-run")
        argv = json.loads(result.stdout)["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "qa-explicit")
        explicit_default = self.trial_pm(
            explicit, "model", "add", "qa-native-default", "--preset", "codex")
        self.assertIn("qa-native-default", explicit_default.stdout)
        result = self.trial_pm(explicit, "--json", "worker", "launch", "probe",
                               "--model", "qa-native-default",
                               "--brief", str(self.brief), "--dry-run")
        self.assertNotIn("--model", json.loads(result.stdout)["argv"])

    def test_run_start_respects_the_plan_before_creating_a_run(self):
        self.model()
        slugs = ("launch-plan", "no-plan", "override", "terminal")
        for slug in slugs:
            self.add(slug, "--model", MODEL)
        host = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "qa-s25"}
        self.pm("pm", "claim", env=host)
        plan = self.j("route", "launch-plan", env=host)["launch"]
        self.assertEqual(plan["how"], "worker_launch")
        refused = self.pm("run", "start", "launch-plan", rc=2, env=host)
        self.assertIn(f"launch-plan is routed to {MODEL}: start it with {plan['command']}",
                      refused.stderr)
        missing = {**host, "PM_CODEX_BIN": "/nonexistent/codex",
                   "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        plan = self.j("route", "no-plan", env=missing)["launch"]
        self.assertEqual(plan["how"], "none")
        refused = self.pm("run", "start", "no-plan", rc=2, env=missing)
        self.assertIn(f"no-plan is routed to {MODEL}, which can't start here: {plan['why']}",
                      refused.stderr)
        for slug in slugs[:2]:
            self.assertEqual(self.j("run", "list", slug)["runs"], [])
        selected = self.j("run", "start", "override", "--model", "opus",
                          "--note", "QA selected Opus", env=host)
        self.assertEqual(selected["model"], "opus")
        self.assertEqual(selected["note"], "QA selected Opus")
        selected = self.j("run", "start", "no-plan", "--as-subagent",
                          "--note", "QA selected session model", env=missing)
        self.assertEqual(selected["runner"], "subagent")
        self.assertEqual(selected["note"], "QA selected session model")
        self.assertEqual(self.j("run", "start", "terminal")["model"], MODEL)

    def test_run_start_and_launch_compete_for_the_same_slot(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self.model()
        self.pm("project", "slots", MODEL, "1")
        for slug in ("terminal-race", "wrapper-race"):
            self.add(slug, "--model", MODEL)
        barrier = Barrier(2)

        def start(*args):
            barrier.wait(timeout=5)
            return subprocess.run(
                [str(ROOT / "bin/pm"), "-p", "qa", *args], cwd=self.repo,
                env={**self.env, "S25_MODE": "no-commit"}, text=True,
                capture_output=True, timeout=20)

        with ThreadPoolExecutor(max_workers=2) as pool:
            terminal = pool.submit(start, "run", "start", "terminal-race")
            wrapper = pool.submit(start, "worker", "launch", "wrapper-race",
                                  "--brief", str(self.brief), "--max-minutes", "1")
            results = [terminal.result(), wrapper.result()]
        self.assertCountEqual([r.returncode for r in results], [0, 2], results)
        refused = next(r for r in results if r.returncode)
        self.assertIn("1 of 1 worker slots in use", refused.stderr)
        self.assertIn(MODEL, refused.stderr)
        if results[1].returncode == 0:
            self.wait("--timeout", "8")
        runs = [self.j("run", "list", slug)["runs"]
                for slug in ("terminal-race", "wrapper-race")]
        self.assertCountEqual(list(map(len, runs)), [1, 0])

        self.pm("project", "slots", MODEL, "-")
        for slug in ("shared-one", "shared-two"):
            self.add(slug, "--model", MODEL)
            self.pm("run", "start", slug)

    def test_hold_shows_shared_and_named_pools(self):
        self.model()
        self.pm("sprint", "add", "Pool QA")
        self.pm("sprint", "start", "Pool QA")
        self.pm("project", "slots", MODEL, "2")
        for slug, model in (("shared-ready", "opus"), ("named-ready", MODEL),
                            ("named-active", MODEL)):
            self.add(slug, "--sprint", "Pool QA", "--model", model)
        self.pm("task", "move", "named-active", "in_progress")
        self.pm("run", "start", "named-active")
        lines = self.pm("pm", "hold").stdout.splitlines()
        shared = next(i for i, line in enumerate(lines) if "shared-ready" in line)
        named = next(i for i, line in enumerate(lines) if "named-ready" in line)
        self.assertLess(shared, named)
        self.assertIn("3 of 3 shared slots free", lines[shared])
        self.assertIn(f"1 of 2 {MODEL} slots free", lines[named])
        self.assertEqual(self.pm("status").stdout.lower()
                         .count("start a worker on each free slot now"), 1)
        self.pm("project", "slots", MODEL, "-")
        hold = self.pm("pm", "hold").stdout
        self.assertIn("2 of 3 worker slots free", hold)
        self.assertIn("shared-ready", hold)
        self.assertIn("named-ready", hold)

    def test_rework_and_latest_verdict_through_cli(self):
        self.pm("sprint", "add", "Verdict QA")
        self.pm("sprint", "start", "Verdict QA")
        histories = {
            "rerecorded": ("ok", "ok"),
            "retried": ("failed", "ok", "ok"),
            "abandoned": ("abandoned", "ok"),
        }
        for slug, outcomes in histories.items():
            self.add(slug, "--sprint", "Verdict QA")
            self.pm("task", "move", slug, "in_progress")
            for outcome in outcomes:
                self.pm("run", "start", slug)
                self.pm("run", "finish", slug, "--outcome", outcome, "--no-move",
                        "--verdict", f"QA verdict for {outcome}")
        stats = self.j("stats", "--sprint", "Verdict QA")
        self.assertCountEqual(stats["reworked"], ["retried", "abandoned"])
        before = self.j("run", "list", "retried")["runs"]
        self.pm("run", "finish", "retried", "--replace-verdict",
                "--verdict", "QA approval corrected")
        after = self.j("run", "list", "retried")["runs"]
        self.assertEqual(after, [*before[:-1], {**before[-1], "verdict": "QA approval corrected"}])
        events = self.j("log", "--task", "retried")["events"]
        changed, = [e["data"] for e in events if e["kind"] == "run_verdict"]
        self.assertEqual(changed, {"run": before[-1]["run"], "verdict": "QA approval corrected"})
        found = self.j("insights", "--window", "all", "--all")["findings"]
        sent_back, = [f for f in found if f["kind"] == "sent_back"]
        self.assertIn("QA verdict for failed", str(sent_back))
        self.assertNotIn("QA approval corrected", str(sent_back))

    @unittest.expectedFailure
    def test_non_pm_host_passes_update_gate_outside_project(self):
        plain = self.root / "plain"
        plain.mkdir()
        host = {"CODEX_THREAD_ID": "qa-s25-observer"}
        allowed = self.cmd(str(ROOT / "bin/pm"), "update", cwd=plain, env=host, rc=1)
        self.assertIn("not installed", allowed.stderr)

    def test_update_gate_still_refuses_worker_lead_and_subagent(self):
        plain = self.root / "plain"
        plain.mkdir()
        for role in ({"PM_AGENT": "1", "PM_WORKER_TASK": "task"},
                     {"PM_AGENT": "1", "PM_SQUAD": "qa"},
                     {"PM_PARENT_SESSION": "codex:qa-parent"}):
            with self.subTest(role=role):
                self.cmd(str(ROOT / "bin/pm"), "update", cwd=plain,
                         env={"CODEX_THREAD_ID": "qa-s25-child", **role},
                         rc=2)

    def test_trial_report_checks_records_of_review_and_a_wait(self):
        trial = self.make_report_fixture()
        steps = self.report_steps(trial)
        self.assertTrue(steps[14].startswith("works with limits: reviewed outside pm"), steps)
        self.assertIn("no worker was running then", steps[12])
        for slug, kind in (("layout", "review"), ("timing", "merge")):
            self.report_event(trial, kind, slug, {"branch": f"pm/{slug}"})
            outcome = self.report_steps(trial)[14]
            self.assertEqual(outcome.startswith("works:"), slug == "timing", outcome)

    def test_first_codex_trial_shape_gives_credit_only_where_earned(self):
        trial = self.make_report_fixture()
        steps = self.report_steps(trial)
        self.assertIn("no served request", steps[5])
        self.assertIn("no commit since the run started", steps[7])
        self.assertTrue(steps[8].startswith("works:"), steps[8])
        self.assertIn("opt-in was not given", steps[9])
        self.assertTrue(steps[10].startswith("works:"), steps[10])
        self.assertTrue(steps[15].startswith("does not work:"), steps[15])
        with sqlite3.connect(trial / "pmhome/pm.db") as conn:
            conn.execute("UPDATE tasks SET status='done', notes='Merged into main'"
                         " WHERE slug='layout'")
        self.assertIn("only the notes say merged", self.report_steps(trial)[15])

        # Even a served request needs to belong to this trial database.
        metadata = json.loads((trial / "trial.json").read_text())
        (trial / "pmhome/serve.log").write_text('127.0.0.1 "GET / HTTP/1.1" 200 -\n')
        record = {"port": metadata["board_port"], "started": metadata["created"],
                  "db": str(self.db)}
        (trial / "pmhome/serve.json").write_text(json.dumps(record))
        self.assertIn("serves another database", self.report_steps(trial)[5])
        record["db"] = metadata["pm_db"]
        (trial / "pmhome/serve.json").write_text(json.dumps(record))
        self.assertTrue(self.report_steps(trial)[5].startswith("works:"))

    def test_trial_report_requires_archive_content_when_item_count_is_positive(self):
        trial = self.make_report_fixture()
        self.assertTrue(self.report_steps(trial)[10].startswith("works:"))
        (trial / "pmhome/timing.jsonl").write_text("")
        step = self.report_steps(trial)[10]
        self.assertTrue(step.startswith("works with limits:"),
                        f"An empty archive with items=1 was credited: {step}")
        self.assertIn("no archive with items for timing", step)

    def report_event(self, trial, kind, slug, data, when="10:04:00", session=None):
        metadata = json.loads((trial / "trial.json").read_text())
        project = metadata["project"]
        with sqlite3.connect(metadata["pm_db"]) as conn:
            conn.execute("INSERT INTO events (ts, project, task_id, kind, data, host_session) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (f"2026-01-03T{when}Z", project, f"{project}--{slug}",
                          kind, json.dumps(data), session))

    def make_report_fixture(self):
        # Shape observed in the saved first Codex trial: one PM, two children,
        # two recorded sub-agent runs, a third task with no worker launch,
        # archive events, a later answered request and no PM review or merge.
        self.trial("report-fixture")
        trial = self.root / "report-fixture"
        meta_file = trial / "trial.json"
        meta = json.loads(meta_file.read_text())
        created = "2026-01-03T10:00:00Z"
        meta["created"] = created
        meta.pop("step9")
        meta.pop("allow_real_agent")
        meta_file.write_text(json.dumps(meta))
        self.trial_pm(trial, "sprint", "add", "Evidence")
        self.trial_pm(trial, "sprint", "start", "Evidence")
        for slug in ("layout", "timing", "cli"):
            self.trial_pm(trial, "task", "add", slug, slug.capitalize(), "--sprint", "Evidence")
        project = meta["project"]
        with sqlite3.connect(meta["pm_db"]) as conn:
            for session in ("qa-pm", "qa-pm/qa-child-1", "qa-pm/qa-child-2"):
                conn.execute("INSERT INTO host_sessions (project, host, session_id,"
                             " first_seen, last_seen) VALUES (?, 'codex', ?, ?, ?)",
                             (project, session, created, created))
            conn.execute("INSERT INTO pm_roles (project, host, session_id, since, how)"
                         " VALUES (?, 'codex', 'qa-pm', ?, 'first')", (project, created))
            conn.execute("INSERT INTO requests (id, project, body, status, reply, created, updated)"
                         " VALUES (1, ?, 'Please check', 'answered', 'Checked', ?, ?)",
                         (project, "2026-01-03T10:03:00Z", "2026-01-03T10:03:20Z"))
            conn.execute("INSERT INTO request_messages (request_id, author, body, created)"
                         " VALUES (1, 'pm', 'Checked', '2026-01-03T10:03:20Z')")
            conn.execute("UPDATE tasks SET status='review', branch='pm/' || slug WHERE slug <> 'cli'")
        for index, slug in enumerate(("layout", "timing"), 1):
            archive = trial / "pmhome" / f"{slug}.jsonl"
            records = (
                {"type": "pm-transcript", "items": 1},
                {"type": "pm-item", "item": {"kind": "text", "text": "Synthetic report"}},
            )
            archive.write_text("".join(json.dumps(record) + "\n" for record in records))
            self.report_event(trial, "run_start", slug,
                              {"run": 1, "model": "inherit", "routed_model": "opus"},
                              "10:01:00", "codex:qa-pm")
            self.report_event(trial, "comment_add", slug, {"preview": "QA ran outside the trial repo"},
                              "10:01:20", f"codex:qa-pm/qa-child-{index}")
            self.report_event(trial, "run_finish", slug,
                              {"run": 1, "outcome": "ok", "verdict": "Reviewed by hand"},
                              "10:02:00", "codex:qa-pm")
            self.report_event(trial, "run_transcript", slug,
                              {"run": 1, "archive": str(archive), "items": 1},
                              "10:02:00", "codex:qa-pm")
        (trial / "pmhome/serve.json").write_text(json.dumps({
            "port": meta["board_port"], "started": created, "db": meta["pm_db"],
        }))
        return trial
