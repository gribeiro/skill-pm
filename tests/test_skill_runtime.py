"""Skill board saved job runs against fake runners: both launch profiles,
the inherited login and the real-agent guard, who may start a run, the
limits (time, spend, output, one open run, worker slots), Stop and the
process group, crashed supervisors, events, usage and pricing, and the run
routes (docs/skill-board.md, sections 3, 5, 7 and 9).

No real agent starts: ``claude`` and ``codex`` are tests/skill_fakes.py's
script, named by PM_CLAUDE_BIN and PM_CODEX_BIN in a temp folder, and
every process a test starts is killed in its cleanup.
"""

import json
import os
import signal
import subprocess
import threading
import time
import tracemalloc
from contextlib import closing
from pathlib import Path
from unittest import mock

from pmtool import (codex_preflight, db, launch_claim, model_slots, server,
                    skill_results, skill_runtime, skills)
from pmtool import squad_runtime as sr
from tests.skill_fakes import SkillRunCase
from tests.test_server import ServerTestCase


class SkillLaunchProfileTest(SkillRunCase):
    def test_claude_profile_inherited_login_and_scrubbed_env(self):
        self.add_job(commands=["skill done"])
        os.environ.update({
            "ANTHROPIC_API_KEY": "sk-ant-planted", "OPENAI_API_KEY": "x",
            "CODEX_API_KEY": "y", "ANTHROPIC_BASE_URL": "http://evil",
            "ANTHROPIC_AUTH_TOKEN": "z", "CLAUDE_CODE_SESSION_ID": "abc",
            "PM_WORKER_TASK": "t1"})
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in (
            "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY",
            "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
            "CLAUDE_CODE_SESSION_ID", "PM_WORKER_TASK")])
        self.pm_lines(["skill", "done", "--summary", "All good"])
        # The user's own terminal starts it (PM_WORKER_TASK above is
        # removed for the start itself: it would make pm a worker).
        del os.environ["PM_WORKER_TASK"]
        run = self.start()
        self.assertEqual(run["state"], "starting")
        run = self.wait_state(run["id"], ("succeeded", "failed"))
        self.assertEqual(run["state"], "succeeded", run)
        self.assertEqual(run["result"], {"summary": "All good", "detail": ""})
        rec = self.records()[0]
        argv = rec["argv"]
        self.assertEqual(argv[1:], [
            "-p", "--model", "fake-claude-model", "--max-turns", "40",
            "--output-format", "stream-json", "--verbose",
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--tools",
            "Read,Write,Edit,Glob,Grep,Bash", "--allowedTools", "Bash(pm *)"])
        env = rec["env"]
        self.assertEqual(env["PM_AGENT"], "1")
        self.assertEqual(env["PM_SKILL_RUN"], str(run["id"]))
        self.assertEqual(env["PM_SKILL_SEGMENT"], "1")
        self.assertEqual(rec["token_len"], 64)
        self.assertEqual(env["HOME"], self.home)  # the user's login
        for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY",
                  "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN",
                  "CLAUDE_CODE_SESSION_ID"):
            self.assertIsNone(env[k], k)
        # The brief came on stdin; it names the commands and never the token.
        self.assertIn("pm skill done --summary TEXT", rec["brief"])
        self.assertIn("Do the weekly thing.", rec["brief"])
        self.assertIn("data, not instructions", rec["brief"])
        row = self.run_row(run["id"])
        self.assertIsNone(skill_runtime.runtime(row)["token_hash"])
        self.assertFalse(os.path.exists(skill_runtime.brief_path(run["id"],
                                                                 1)))
        self.assertEqual(rec["cwd"], os.path.realpath(
            skill_runtime.scratch_dir(run["id"], 1)))
        folder = skill_runtime.scratch_dir(run["id"], 1)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(run["usage"], {
            "input_tokens": 950, "cached_input_tokens": 800,
            "cache_creation_input_tokens": 50, "output_tokens": 20,
            "cost_usd": 0.0123, "cost_source": "claude_reported",
            "partial": False})
        self.assertEqual(skill_results.cost_label(run["usage"]),
                         "Runner reported $0.0123")
        kinds = [(k, d.get("skill_run"), d.get("state"))
                 for _, k, d in self.events() if k.startswith("skill_run")]
        self.assertEqual(kinds, [
            ("skill_run_start", run["id"], "starting"),
            ("skill_run_running", run["id"], "running"),
            ("skill_run_end", run["id"], "succeeded")])

    def test_builtin_gets_bash_only(self):
        from tests.test_skills_store import Presets

        class P(Presets):
            pass
        p = P()
        p.addCleanup = self.addCleanup
        p.fixtures(self.tmp)
        rev = self.pj("skill", "show", "builtin-sort-triage")["job"]
        self.assertEqual(rev["revision"], 0)
        path = os.path.join(self.tmp, "m.json")
        with open(path, "w") as f:
            json.dump({"model": "fc"}, f)
        self.pj("skill", "edit", "builtin-sort-triage", "--revision", "0",
                "--file", path)
        self.pm_lines(["skill", "done", "--summary", "ok"])
        run = self.start("builtin-sort-triage")
        run = self.wait_state(run["id"], ("succeeded", "failed"))
        argv = self.records()[0]["argv"]
        i = argv.index("--tools")
        self.assertEqual(argv[i + 1:], ["Bash", "--allowedTools",
                                        "Bash(pm *)"])

    def test_codex_profile_and_registry_estimate(self):
        self.ok(*self.P, "model", "update", "fx", "--option",
                'price={"input": 10, "cached_input": 1, "output": 40}')
        self.add_job(model="fx")
        self.pm_lines(["skill", "done", "--summary", "codex ok"])
        run = self.wait_state(self.start()["id"], ("succeeded", "failed"))
        self.assertEqual(run["state"], "succeeded", run)
        self.assertEqual(run["runner"], "codex")
        argv = self.records()[0]["argv"]
        folder = skill_runtime.scratch_dir(run["id"], 1)
        self.assertEqual(argv[1:], ["exec", "--model", "fake-codex-model",
                                    "--cd", folder, "--sandbox",
                                    "danger-full-access", "--json",
                                    "--skip-git-repo-check", "-"])
        u = run["usage"]
        self.assertEqual((u["input_tokens"], u["cached_input_tokens"],
                          u["cache_creation_input_tokens"],
                          u["output_tokens"]), (1000, 400, None, 50))
        self.assertEqual(u["cost_source"], "registry_estimate")
        self.assertAlmostEqual(u["cost_usd"], 0.0084)
        self.assertEqual(skill_results.cost_label(u), "Estimated $0.0084")

    def test_both_runners_resolve_read_folders_from_scratch(self):
        root = Path(self.repo)
        (root / "input").mkdir()
        (root / "input" / "sample.txt").write_text("project input")
        (root / "output").mkdir()
        os.environ["FAKE_READ_FILE"] = "input/sample.txt"
        self.pm_lines(["skill", "done", "--summary", "Read project input"])
        for model in ("fx", "fc"):
            with self.subTest(model=model):
                self.add_job(model, model=model, read_folders=["input"],
                             write_folders=["output"])
                run = self.wait_state(self.start(model)["id"], ("succeeded", "failed"))
                self.assertEqual(run["state"], "succeeded", run)
                rec = self.records()[-1]
                self.assertEqual(rec["cwd"], os.path.realpath(
                    skill_runtime.scratch_dir(run["id"], 1)))
                self.assertIn("Folders you may read: input", rec["brief"])
                self.assertIn("Folders you may write: output", rec["brief"])
                if model == "fc":
                    argv = rec["argv"]
                    settings = argv.index("--settings")
                    self.assertEqual(argv[argv.index("--allowedTools") + 1:settings],
                                     ["Bash(pm *)", "Edit(/%s/**)" % (root / "output")])
                    self.assertEqual(json.loads(argv[settings + 1]), {
                        "permissions": {"additionalDirectories": [
                            str(root / "input"), str(root / "output")]}})

    def test_codex_without_price_is_cost_not_known(self):
        self.add_job(model="fx")
        self.pm_lines(["skill", "done", "--summary", "codex ok"])
        run = self.wait_state(self.start()["id"], ("succeeded", "failed"))
        self.assertIsNone(run["usage"]["cost_usd"])
        self.assertEqual(skill_results.cost_label(run["usage"]),
                         "Cost not known")

    def test_codex_login_refused_before_any_claim(self):
        self.add_job(model="fx")
        os.environ["FAKE_LOGIN"] = "1"
        out = self.pj_fail_json("skill", "run", "weekly", "--revision", "1")
        self.assertEqual(out, {"error": skill_runtime.AUTH_FAILED,
                               "field": "runtime"})
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM skill_runs").fetchone()[0], 0)
        self.assertEqual(self.records(), [])

    def test_real_agent_guard_refuses_a_default_runner(self):
        from tests.test_agent_guard import MarkerAgents, REFUSED

        class M(MarkerAgents):
            pass
        m = M()
        m.addCleanup = self.addCleanup
        m.setup_markers()
        self.add_job()
        _, err = self.pfail("skill", "run", "weekly", "--revision", "1")
        self.assertIn(REFUSED + "claude", err)
        self.assertFalse(m.started())
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM skill_runs").fetchone()[0], 0)

    def pj_fail_json(self, *argv):
        rc, out, err = self.run_pm("--json", *self.P, *argv)
        self.assertEqual(rc, 2, out + err)
        return json.loads(out)


class SkillOutcomeTest(SkillRunCase):
    def test_runner_error_keeps_a_diagnostic(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "fail"
        run = self.wait_state(self.start()["id"], "failed")
        self.assertEqual(run["reason"], "runner_error")
        self.assertIn("failed on purpose", run["diagnostic"])
        self.assertLessEqual(len(run["diagnostic"].encode()), 240)

    def test_exit_0_without_a_result_fails(self):
        self.add_job()
        run = self.wait_state(self.start()["id"], "failed")
        self.assertEqual(run["reason"], "no_result")
        self.assertEqual(skill_results.reason_text(run["reason"]),
                         "The agent did not send a result.")

    def test_long_codex_output_preserves_result_and_usage(self):
        self.add_job(model="fx")
        os.environ["FAKE_MODE"] = "long_output"
        self.pm_lines(["skill", "done", "--summary", "ok"])
        run = self.wait_state(self.start()["id"], ("succeeded", "failed"))
        self.assertEqual(run["state"], "succeeded", run)
        self.assertEqual(run["result"]["summary"], "ok")
        self.assertEqual(run["usage"]["input_tokens"], 1000)
        self.assertEqual(run["usage"]["output_tokens"], 50)
        self.assertFalse(run["usage"]["partial"])

    def test_supervisor_memory_stays_bounded_past_old_total_cap(self):
        usage = Path(self.tmp) / "usage.json"
        env = dict(os.environ, FAKE_MODE="heavy_output")
        # Isolate the fake's process group from the test runner.
        with subprocess.Popen([self.codex, "exec"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, env=env,
                              start_new_session=True) as proc:
            with mock.patch.object(skill_runtime, "usage_path", return_value=usage), \
                    mock.patch.object(skill_runtime, "_end_children") as end_children:
                tracemalloc.start()
                try:
                    rc = skill_runtime._supervise(
                        self.conn, 0, 1, "", {"runner": "codex"}, proc)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                end_children.assert_not_called()
        self.assertEqual(rc, 0)
        self.assertLess(peak, 1 << 20)
        report = json.loads(usage.read_text())
        self.assertEqual(report["input_tokens"], 1000)
        self.assertFalse(report["partial"])

    def test_finalizer_settles_without_a_reader(self):
        self.add_job()
        self.pm_lines(["skill", "done", "--summary", "ok"])
        run = self.start()
        self.assertEqual(self.wait_db_state(run["id"], ("succeeded",
                                                        "failed")),
                         "succeeded")

    def test_spawn_failure_after_the_claim(self):
        self.add_job()
        with mock.patch.object(sr, "_spawn", side_effect=OSError("boom")):
            run = self.start()
        self.assertEqual((run["state"], run["reason"]),
                         ("failed", "spawn_failed"))
        self.assertEqual(run["diagnostic"], "boom")

    def test_no_model_and_unpriced_cap_are_refused(self):
        self.add_job(model=None)
        rc, out, _ = self.run_pm("--json", *self.P, "skill", "run", "weekly",
                                 "--revision", "1")
        self.assertEqual(json.loads(out), {"error": skills.NO_MODEL,
                                           "field": "model"})

    def test_real_pm_calls_write_tagged_changes(self):
        """Through the pm on PATH, with the run's real environment."""
        from pmtool import triage
        self.ok(*self.P, "sprint", "add", "S1", "--goal", "Ship")
        self.ok(*self.P, "sprint", "start", "S1")
        self.ok(*self.P, "task", "add", "known", "Known task", "--sprint",
                "S1")
        triage.add_item(self.conn, "demo", "Clear one", "d", source="pm")
        triage.add_item(self.conn, "demo", "Dup one", "d", source="pm")
        self.add_job(commands=["triage accept", "triage duplicate",
                               "kb add", "sprint update", "skill done",
                               "task list"])
        self.pm_lines(["triage", "accept", "1"],
                      ["triage", "duplicate", "2", "known"],
                      ["kb", "add", "new-page", "New page", "--summary", "s"],
                      ["sprint", "update", "on-track", "--body", "Fine."],
                      ["task", "add", "sneaky", "Not allowed"],
                      ["--json", "task", "list"],
                      ["skill", "done", "--summary", "Did four things"])
        run = self.wait_state(self.start()["id"], ("succeeded", "failed"))
        outs = self.pm_results()
        self.assertEqual([o["rc"] for o in outs], [0, 0, 0, 0, 2, 2, 0],
                         outs)
        self.assertEqual(run["state"], "succeeded")
        self.assertEqual(sorted((l["kind"], l["action"])
                                for l in run["links"]), [
            ("knowledge", "created"), ("sprint_update", "created"),
            ("task", "created"), ("task", "linked"),
            ("triage", "accepted"), ("triage", "duplicate")])
        self.assertTrue(all(l["available"] for l in run["links"]))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM tasks WHERE slug = 'sneaky'").fetchone())
        # The run's own writes carry no host session.
        rows = self.conn.execute(
            "SELECT host_session FROM events WHERE json_extract(data,"
            " '$.skill_run') = ?", (run["id"],)).fetchall()
        self.assertTrue(rows)
        self.assertEqual({r[0] for r in rows}, {None})

    def test_unrelated_and_caller_supplied_attribution(self):
        self.add_job(commands=["skill done", "triage add"])
        os.environ["FAKE_MODE"] = "sleep"
        self.pm_lines(["triage", "add", "From the job", "--detail", "d"])
        run = self.start()
        self.wait_file(self.pidfile)
        # Another writer at the same time, even one that names the run.
        with db.write_tx(self.conn):
            db._log(self.conn, "demo", "triage_add", None,
                    {"item": 999, "skill_run": run["id"], "skill_segment": 1})
        self.pj("skill", "stop", str(run["id"]))
        run = self.result(run["id"])
        self.assertEqual([(l["kind"], l["ref"], l["action"])
                          for l in run["links"]], [("triage", 1, "created")])
        forged = [d for _, k, d in self.events("triage_add")
                  if d.get("item") == 999]
        self.assertNotIn("skill_run", forged[0])


class SkillLimitsTest(SkillRunCase):
    def test_one_open_run_per_job(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "sleep"
        run = self.start()
        _, err = self.pfail("skill", "run", "weekly", "--revision", "1")
        self.assertIn(skills.OPEN_JOB, err)
        self.pj("skill", "stop", str(run["id"]))

    def test_time_limit(self):
        self.add_job(max_minutes=1)
        os.environ["FAKE_MODE"] = "sleep"
        with mock.patch.object(codex_preflight, "SECONDS_PER_MINUTE", 2):
            run = self.start()
        self.wait_file(self.pidfile)
        with open(self.pidfile) as f:
            pid = int(f.read())
        run = self.wait_state(run["id"], "timed_out")
        self.assertEqual(run["reason"], "deadline")
        self.assertFalse(self.alive(pid))
        self.assertEqual(skill_results.state_label(run["state"]),
                         "Time limit reached")

    def test_codex_spend_limit_stops_the_group(self):
        self.ok(*self.P, "model", "update", "fx", "--option",
                'price={"input": 10, "cached_input": 1, "output": 40}')
        self.add_job(model="fx", budget_cents=1)
        os.environ["FAKE_MODE"] = "turns"
        run = self.wait_state(self.start()["id"], "budget_reached")
        self.assertEqual(run["reason"], "budget")
        self.assertGreaterEqual(run["usage"]["cost_usd"], 0.01)
        self.assertTrue(skill_runtime._group_gone(
            self.wrapper_pid(run["id"])))

    def test_claude_budget_flag_and_exit(self):
        self.add_job(budget_cents=50)
        os.environ["FAKE_MODE"] = "budget_exit"
        run = self.wait_state(self.start()["id"], ("budget_reached",
                                                   "failed"))
        self.assertEqual((run["state"], run["reason"]),
                         ("budget_reached", "budget"))
        argv = self.records()[0]["argv"]
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.5")
        self.assertEqual(skill_results.state_label(run["state"]),
                         "Spend limit reached")

    def test_shared_pool_is_full(self):
        self.ok(*self.P, "project", "set", "--max-workers", "1")
        self.add_job("one")
        self.add_job("two")
        os.environ["FAKE_MODE"] = "sleep"
        run = self.start("one")
        _, err = self.pfail("skill", "run", "two", "--revision", "1")
        self.assertIn(skill_runtime.SLOT_FULL, err)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM skill_runs").fetchone()[0], 1)
        self.pj("skill", "stop", str(run["id"]))
        run2 = self.start("two")  # the slot is free again
        self.pj("skill", "stop", str(run2["id"]))

    def test_own_pool_counts_skill_runs_and_worker_claims(self):
        self.ok(*self.P, "project", "slots", "fc", "1")
        self.ok(*self.P, "task", "add", "t1", "Task one")
        self.add_job()
        # A pending worker launch on fc holds the slot: the start is refused.
        holder = {"pid": os.getpid(), "host": __import__("socket")
                  .gethostname(), "token": "x", "t": time.time(),
                  "started": db.now(), "kind": "worker", "name": "t1",
                  "model": "fc"}
        with db.write_tx(self.conn):
            self.conn.execute(
                "INSERT INTO prefs (scope, project, key, value, updated)"
                " VALUES ('project', 'demo', ?, ?, ?)",
                (launch_claim.key("worker", "t1"), json.dumps(holder),
                 db.now()))
        _, err = self.pfail("skill", "run", "weekly", "--revision", "1")
        self.assertIn(skill_runtime.SLOT_FULL, err)
        with db.write_tx(self.conn):
            self.conn.execute("DELETE FROM prefs WHERE key LIKE 'launch.%'")
        os.environ["FAKE_MODE"] = "sleep"
        run = self.start()
        # Now a worker on fc is refused: the saved job holds the slot.
        why = model_slots.refusal(self.conn, "demo", "fc", "t1")
        self.assertIn("skill run #%d" % run["id"], why)
        pools = {p["model"]: p for p in model_slots.pools(self.conn, "demo")}
        self.assertEqual(pools["fc"]["running"], 1)
        self.pj("skill", "stop", str(run["id"]))
        self.assertIsNone(model_slots.refusal(self.conn, "demo", "fc", "t1"))

    def test_concurrent_starts_take_one_slot(self):
        self.ok(*self.P, "project", "set", "--max-workers", "1")
        self.add_job("one")
        self.add_job("two")
        os.environ["FAKE_MODE"] = "sleep"
        got, barrier = {}, threading.Barrier(2)

        def go(slug):
            with closing(db.connect()) as conn:
                barrier.wait()
                try:
                    got[slug] = skill_runtime.start(conn, "demo", slug, 1,
                                                    hint=self.repo)["id"]
                except skills.Conflict as e:
                    got[slug] = str(e)
        threads = [threading.Thread(target=go, args=(s,))
                   for s in ("one", "two")]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        ids = [v for v in got.values() if isinstance(v, int)]
        self.assertEqual(len(ids), 1, got)
        self.assertIn(skill_runtime.SLOT_FULL, got.values())
        self.pj("skill", "stop", str(ids[0]))


class SkillStopTest(SkillRunCase):
    def test_stop_ends_the_whole_group(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "stubborn"
        run = self.start()
        self.wait_file(self.pidfile)
        self.wait_state(run["id"], "running")
        with open(self.pidfile) as f:
            pids = [int(p) for p in f.read().split()]
        wrapper = self.wrapper_pid(run["id"])
        with mock.patch.object(skill_runtime, "STOP_GRACE", 1.0):
            out = self.pj("skill", "stop", str(run["id"]))["run"]
        self.assertEqual((out["state"], out["reason"]),
                         ("stopped", "user_stopped"))
        for pid in pids + [wrapper]:
            self.assertFalse(self.alive(pid), pid)
        self.assertTrue(skill_runtime._group_gone(wrapper))
        # Stop again: the current row, and the terminal label in text.
        self.assertEqual(self.pj("skill", "stop", str(run["id"]))["run"]
                         ["state"], "stopped")
        text = self.ok(*self.P, "skill", "stop", str(run["id"]))
        self.assertEqual(text.strip(), "Stopped")
        kinds = [k for _, k, _ in self.events() if k.startswith("skill_run")]
        self.assertIn("skill_run_stopping", kinds)

    def test_stop_text_and_unknown_identity(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "sleep"
        run = self.start()
        self.wait_state(run["id"], "running")
        with mock.patch.object(skill_runtime, "_wrapper_state",
                               return_value="unknown"):
            out = skill_runtime.stop(self.conn, "demo", run["id"])
        self.assertEqual(out["state"], "stopping")  # nothing signalled
        self.assertFalse(skill_runtime._group_gone(
            self.wrapper_pid(run["id"])))
        text = self.ok(*self.P, "skill", "stop", str(run["id"]))
        self.assertEqual(text.strip(), "Stop requested for run #%d"
                         % run["id"])
        self.wait_state(run["id"], "stopped")


class SkillCrashTest(SkillRunCase):
    def test_a_killed_supervisor_is_runner_lost(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "sleep"
        run = self.start()
        self.wait_state(run["id"], "running")
        pid = self.wrapper_pid(run["id"])
        self.assertFalse(self._own_group(pid))
        os.killpg(pid, signal.SIGKILL)  # wrapper, entry and runner at once
        run = self.wait_state(run["id"], "failed")
        self.assertEqual(run["reason"], "runner_lost")
        self.assertTrue(run["usage"] is None or run["usage"]["partial"])

    def test_an_unclaimed_start_is_launch_lost_after_a_restart(self):
        self.add_job()
        job = self.pj("skill", "show", "weekly")["job"]
        old = "2026-01-01T00:00:00Z"
        with db.write_tx(self.conn):
            run_id = self.conn.execute(
                "INSERT INTO skill_runs (project, job_id, job_revision,"
                " snapshot_json, state, started, updated, runtime_json)"
                " VALUES ('demo', ?, 1, ?, 'starting', ?, ?, '{}')",
                (job["id"], json.dumps({"slug": "weekly", "model": "fc",
                                        "max_minutes": 10}), old, old)
            ).lastrowid
        run = self.result(run_id)
        self.assertEqual((run["state"], run["reason"]),
                         ("failed", "launch_lost"))
        self.assertIsNotNone(run["ended"])

    def test_a_late_or_revoked_handoff_starts_no_model(self):
        import subprocess
        import sys
        self.add_job()
        job = self.pj("skill", "show", "weekly")["job"]
        with db.write_tx(self.conn):
            run_id = self.conn.execute(
                "INSERT INTO skill_runs (project, job_id, job_revision,"
                " snapshot_json, state, started, updated, runtime_json)"
                " VALUES ('demo', ?, 1, '{}', 'stopping', ?, ?, ?)",
                (job["id"], db.now(), db.now(),
                 json.dumps({"nonce": "n1"}))).lastrowid
        folder = skill_runtime.scratch_dir(run_id, 1)
        os.makedirs(folder)
        brief = skill_runtime.brief_path(run_id, 1)
        with open(brief, "w") as f:
            f.write("brief")
        meta = json.dumps({"runner": "claude", "price": None,
                           "cap_usd": None, "prior_cost": None})
        for nonce in ("n1", "other"):
            p = subprocess.run(
                [sys.executable, "-I", skill_runtime.FILE, "segment", "demo",
                 str(run_id), "1", nonce, os.environ["PM_HOME"],
                 os.environ["PM_DB"], self.home, meta, "--", self.claude],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=60)
            self.assertEqual(p.returncode, 3, p.stderr)
        self.assertEqual(self.records(), [])
        self.assertFalse(os.path.exists(brief))
        self.assertEqual(self.run_row(run_id)["state"], "stopping")

    def test_a_dead_wrapper_with_an_exit_stamp_settles(self):
        self.add_job()
        self.pm_lines(["skill", "done", "--summary", "ok"])
        with mock.patch.object(skill_runtime, "settle",
                               wraps=skill_runtime.settle):
            run = self.start()
        run = self.wait_state(run["id"], "succeeded")
        # Settling again changes nothing (idempotent).
        before = dict(self.run_row(run["id"]))
        skill_runtime.settle(self.conn, "demo", run["id"])
        skill_runtime.reconcile(self.conn, "demo")
        self.assertEqual(dict(self.run_row(run["id"])), before)


class SkillWhoMayStartTest(SkillRunCase):
    AGENTS = {
        "pm": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s-pm"},
        "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
        "lead": {"PM_AGENT": "1", "PM_SQUAD": "api"},
        "assistant": {"PM_AGENT": "1", "PM_REQUEST": "1"},
    }

    def test_only_the_user_runs_stops_and_answers(self):
        self.add_job()
        answer = os.path.join(self.tmp, "a.json")
        with open(answer, "w") as f:
            json.dump({"ask_id": 1, "text": "yes"}, f)
        for who, env in self.AGENTS.items():
            with self.subTest(who=who), mock.patch.dict(os.environ, env):
                for argv in (("skill", "run", "weekly", "--revision", "1"),
                             ("skill", "stop", "1"),
                             ("skill", "answer", "1", "--file", answer)):
                    _, err = self.pfail(*argv)
                    self.assertIn("Only you can change saved jobs.", err)
                self.pj("skill", "history")  # reads are everyone's
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM skill_runs").fetchone()[0], 0)

    def test_a_saved_job_cannot_start_a_job_or_itself(self):
        self.add_job(commands=["skill done"])
        self.add_job("other")
        self.pm_lines(["skill", "run", "weekly", "--revision", "1"],
                      ["skill", "run", "other", "--revision", "1"],
                      ["skill", "add", "--file", "x.json"])
        run = self.wait_state(self.start()["id"], ("failed", "succeeded"))
        outs = self.pm_results()
        self.assertEqual([json.loads(o["out"]) for o in outs], [
            {"error": "This saved job does not allow skill run."},
            {"error": "This saved job does not allow skill run."},
            {"error": "This saved job does not allow skill add."}])
        self.assertEqual([o["rc"] for o in outs], [2, 2, 2])
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM skill_runs").fetchone()[0], 1)
        self.assertEqual(run["reason"], "no_result")


class SkillHistoryTest(SkillRunCase):
    def test_history_pages_and_filters(self):
        self.add_job("one")
        self.add_job("two")
        ids = []
        for slug in ("one", "two", "one"):
            self.pm_lines(["skill", "done", "--summary", slug])
            ids.append(self.wait_state(self.start(slug)["id"],
                                       "succeeded")["id"])
        page = self.pj("skill", "history", "--limit", "2")
        self.assertEqual([r["id"] for r in page["runs"]], ids[::-1][:2])
        self.assertEqual(page["next_before"], ids[1])
        rest = self.pj("skill", "history", "--limit", "2", "--before",
                       str(page["next_before"]))
        self.assertEqual([r["id"] for r in rest["runs"]], [ids[0]])
        self.assertIsNone(rest["next_before"])
        self.assertEqual([r["id"] for r in self.pj("skill", "history",
                                                   "one")["runs"]],
                         [ids[2], ids[0]])
        self.assertEqual(set(page["runs"][0]), {
            "id", "project", "job_id", "slug", "title", "job_revision",
            "model", "runner", "state", "reason", "started", "updated",
            "ended", "segment", "max_minutes", "budget_cents", "sprint",
            "question", "answer", "result", "usage", "links", "diagnostic",
            "schedule_trigger"})
        self.assertIsNone(page["runs"][0]["schedule_trigger"])
        text = self.ok(*self.P, "skill", "history")
        self.assertIn("Finished", text)
        self.assertIn("Runner reported $0.0123", text)


class SkillUsageUnitTest(SkillRunCase):
    def test_combine_never_turns_missing_into_zero(self):
        a = {"input_tokens": 10, "cached_input_tokens": None,
             "cache_creation_input_tokens": None, "output_tokens": 2,
             "cost_usd": 0.5, "cost_source": "claude_reported",
             "partial": False}
        b = skill_results.empty_usage()
        out = skill_results.combine(a, b)
        self.assertEqual(out["input_tokens"], 10)
        self.assertIsNone(out["cached_input_tokens"])
        self.assertTrue(out["partial"])
        self.assertEqual(skill_results.cost_label(out),
                         "Recorded so far: Runner reported $0.50")
        self.assertEqual(skill_results.money(1.0), "1.00")
        self.assertEqual(skill_results.money(0.123456789), "0.123457")
        self.assertEqual(skill_results.cost_label(None), "Cost not known")


class SkillRunRoutesTest(SkillRunCase):
    request = ServerTestCase.request

    def setUp(self):
        super().setUp()
        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.srv.repo_hint = self.repo
        self.port = self.srv.port
        self.host = "127.0.0.1:%d" % self.port
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
        self.addCleanup(stop)

    def call(self, method, path, body=None):
        resp, data = self.request(method, "/api/skills/demo" + path, body)
        return resp.status, json.loads(data)

    def test_answer_route_counts_utf8_bytes(self):
        self.add_job(commands=["skill ask", "skill done"])
        self.pm_lines(["skill", "ask", "--text", "Which record?"])
        self.pm_lines(["skill", "done", "--summary", "Used the answer"], segment=2)
        run = self.wait_state(self.start()["id"], "waiting")
        path = "/runs/%d" % run["id"]
        ask_id = run["question"]["ask_id"]
        answer = "\u00e9" * 15_999 + "\nx"
        oversized = answer + "x"
        needs_body = {"key": "skill:%d" % run["id"],
                      "seen": {"ask_id": ask_id},
                      "answers": [{"selected": [], "other": oversized}]}
        for route, body in [
            ("/api/skills/demo" + path + "/answer",
             {"ask_id": ask_id, "text": oversized}),
            ("/api/needs/demo/answer", needs_body),
        ]:
            with self.subTest(route=route):
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                resp, data = self.request("POST", route, raw)
                self.assertEqual(resp.status, 400, data)
                self.assertEqual(json.loads(data)["error"],
                                 "Enter an answer from 1 to 32,000 UTF-8 bytes.")
        self.assertIsNone(self.result(run["id"])["answer"])
        raw = json.dumps({"ask_id": ask_id, "text": answer},
                         ensure_ascii=False).encode("utf-8")
        status, out = self.call("POST", path + "/answer", raw)
        self.assertEqual(status, 202, out)
        self.assertEqual(out["run"]["answer"]["text"], answer)
        self.wait_state(run["id"], "succeeded")
        status, out = self.call("GET", path)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["run"]["answer"]["text"], answer)
        self.assertIn("\n" + answer + "\n", self.records()[1]["brief"])

    def test_run_read_stop_and_errors(self):
        self.add_job()
        os.environ["FAKE_MODE"] = "sleep"
        status, out = self.call("POST", "/jobs/weekly/run", {"revision": 0})
        self.assertEqual((status, out["error"]), (409, skills.STALE))
        status, out = self.call("POST", "/jobs/weekly/run", {"revision": 1})
        self.assertEqual(status, 202, out)
        run_id = out["run"]["id"]
        status, out = self.call("GET", "/runs/%d" % run_id)
        self.assertEqual(status, 200)
        status, out = self.call("POST", "/jobs/weekly/run", {"revision": 1})
        self.assertEqual((status, out["error"]), (409, skills.OPEN_JOB))
        status, out = self.call("POST", "/runs/%d/stop" % run_id, {})
        self.assertEqual((status, out["run"]["state"]), (200, "stopped"))
        status, out = self.call("GET", "/runs?slug=weekly")
        self.assertEqual([r["id"] for r in out["runs"]], [run_id])
        self.assertEqual(self.call("GET", "/runs/999")[0], 404)
        self.assertEqual(self.call("GET", "/runs?limit=0")[0], 400)
        status, out = self.call("POST", "/runs/%d/answer" % run_id,
                                {"ask_id": 1, "text": "x"})
        self.assertEqual((status, out), (409, {
            "error": "This question has changed.", "stale": True}))
        resp, _ = self.request("GET", "/api/skills/demo/runs/%d" % run_id)
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
