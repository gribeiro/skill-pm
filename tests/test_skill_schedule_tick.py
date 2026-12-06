"""The scheduled-run engine (docs/spikes/skill-schedules.md, sections 3 to
6): one claim per job for any number of missed times, every refusal
recorded with its reason, event triggers without loops or storms, the
allowance and its settlement, the failure streak and Run now.

No real agent starts: runs use tests/skill_fakes.py's fake runners, and
the wall clock is a fake one (no test waits for real minutes). A few
tests race real processes on one database.
"""

import json
import os
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

from pmtool import (agent_guard, codex_preflight, db, gitlinks, launch_claim, models,
                    needs_ask, skill_runtime, skills, text_mask, triage)
from pmtool import skill_schedule_budget as budget
from pmtool import skill_schedule_cmd as schedule_cmd
from pmtool import skill_schedule_tick as ticks
from pmtool import skill_schedules as schedules
from pmtool import squad_runtime as sr
from tests.clock_jump import ClockJump
from tests.skill_fakes import SkillRunCase

ROOT = str(Path(__file__).resolve().parents[1])
HOUR = 3600
INTERVAL = {"kind": "interval", "hours": 1}
TRIAGE = {"kind": "event", "event": "triage_add"}
SPRINT = {"kind": "event", "event": "sprint_close"}
DONE = ["skill", "done", "--summary", "ok"]


def unix(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


class FakeClock:
    """The schedule wall clock and the tick's deadline clock."""

    def __init__(self, case, start):
        self.wall, self.mono = unix(start), 1000.0
        for patch in (mock.patch.object(schedules, "now", side_effect=lambda: self.wall),
                      mock.patch.object(ticks, "monotonic", side_effect=lambda: self.mono)):
            patch.start()
            case.addCleanup(patch.stop)

    def set(self, text):
        self.wall = unix(text)


class TickCase(SkillRunCase):
    START = "2026-10-03T10:20"

    def setUp(self):
        super().setUp()
        self.clock = FakeClock(self, self.START)

    # ------------------------------------------------------------ helpers

    def job(self, slug="weekly", commands=("skill done",), budget_cents=100, **extra):
        return self.add_job(slug, commands, budget_cents=budget_cents, **extra)

    def schedule(self, slug="weekly", rule=INTERVAL, resume=True):
        job = skills.show(self.conn, "demo", slug)["job"]
        saved = schedules.set_rule(self.conn, "demo", slug, {
            "revision": job["schedule_revision"], "job_revision": job["revision"],
            "rule": rule})["schedule"]
        if not resume:
            return saved
        return schedules.resume(self.conn, "demo", slug, {
            "revision": saved["revision"], "job_revision": job["revision"]})["schedule"]

    def tick(self, conn=None):
        out = ticks.tick(conn or self.conn)
        self.assertIsNone(out["error"], out)
        return out

    def attempts(self, slug="weekly"):
        return schedules.history(self.conn, "demo", slug, limit=100)["attempts"]

    def raw(self, slug="weekly"):
        job = skills.show(self.conn, "demo", slug)["job"]
        return schedules.schedule_row(self.conn, job["id"])

    def runs(self):
        return self.conn.execute("SELECT * FROM skill_runs ORDER BY id").fetchall()

    def no_launch(self):
        """Claims commit as usual; the wrapper is never started."""
        calls = []
        patch = mock.patch.object(skill_runtime, "_launch",
                                  side_effect=lambda *a, **k: calls.append(a[2]))
        patch.start()
        self.addCleanup(patch.stop)
        return calls

    def text(self, attempt):
        return schedule_cmd._attempt_text(attempt)

    def wait_settled(self, run_id, timeout=30):
        run = self.wait_state(run_id, ("succeeded", "failed", "timed_out",
                                       "budget_reached", "stopped"), timeout)
        return run

    def charged(self, run_id):
        return self.conn.execute("SELECT charged_cents FROM skill_schedule_attempts"
                                 " WHERE run_id = ?", (run_id,)).fetchone()[0]

    def open_run(self, slug="weekly", state="waiting"):
        job = skills.show(self.conn, "demo", slug)["job"]
        with db.write_tx(self.conn):
            return self.conn.execute(
                "INSERT INTO skill_runs(project, job_id, job_revision, snapshot_json,"
                " state, started, updated) VALUES ('demo', ?, ?, '{}', ?, ?, ?)",
                (job["id"], job["revision"], state, db.now(), db.now())).lastrowid

    def lose_handoff(self, run_id):
        """The suspend-excluding handoff grace has passed for a claim."""
        row = self.run_row(run_id)
        rt = json.loads(row["runtime_json"])
        rt["claim_mono"] = time.monotonic() - skill_runtime.LAUNCH_LOST_S - 1
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET runtime_json = ? WHERE id = ?",
                              (skills.encode(rt), run_id))

    def assertNoLeftovers(self):
        deadline = time.monotonic() + 15
        while self.leftovers() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.leftovers(), [])


class CatchUpTest(TickCase):
    def test_five_missed_times_make_one_run_and_restart_or_clock_back_none(self):
        self.job()
        self.schedule()
        anchor = self.raw()["anchor"]
        self.pm_lines(DONE)
        self.clock.wall += 5 * HOUR + 20 * 60          # a sleep over five due times
        out = self.tick()
        self.assertEqual(len(out["claimed"]), 1)
        attempts = self.attempts()
        self.assertEqual([(a["outcome"], a["due_utc"]) for a in attempts],
                         [("claimed", anchor + 5 * HOUR)])
        run = self.wait_settled(out["claimed"][0])
        self.assertEqual(run["state"], "succeeded", run)
        self.assertEqual(run["schedule_trigger"], {
            "attempt": attempts[0]["id"], "source": "clock",
            "due_utc": anchor + 5 * HOUR, "event_id": None, "event": None})
        brief = self.records()[0]["brief"]
        self.assertIn("This job was started by its schedule, due at 2026-10-03 15:20 UTC.",
                      brief)
        self.assertEqual(self.charged(run["id"]), 2)    # $0.0123 rounded up
        # A restart (a new process and connection) and a duplicate tick.
        with closing(db.connect()) as again:
            self.assertEqual(self.tick(again)["claimed"], [])
        self.assertEqual(self.tick()["due"], 0)
        # The clock set back: the consumed cursor holds; nothing runs.
        self.clock.set("2026-10-03T12:00")
        self.assertEqual(self.tick()["due"], 0)
        self.assertEqual(self.raw()["through_utc"], anchor + 5 * HOUR)
        self.clock.set("2026-10-03T16:30")
        second = self.tick()["claimed"]
        self.assertEqual(len(second), 1)
        self.wait_settled(second[0])
        self.assertEqual(len(self.attempts()), 2)
        self.assertEqual(len(self.runs()), 2)
        self.assertNoLeftovers()

    def test_scheduled_codex_resolves_input_and_drains_long_output(self):
        self.ok(*self.P, "model", "update", "fx", "--option",
                'price={"input": 10, "cached_input": 1, "output": 40}')
        folder = Path(self.repo) / "input"
        folder.mkdir()
        (folder / "sample.txt").write_text("project input")
        self.job(model="fx", read_folders=["input"])
        # The timer has no repository hint. Seed the checkout evidence it
        # can discover from past activity, without launching a squad.
        db.log_event(self.conn, "demo", "squad_launch", None, {"cwd": self.repo})
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)
        self.schedule()
        os.environ.update(FAKE_READ_FILE="input/sample.txt", FAKE_MODE="long_output")
        self.pm_lines(DONE)
        self.clock.wall += 2 * HOUR

        claimed = self.tick()["claimed"]
        self.assertEqual(len(claimed), 1, self.attempts())
        run = self.wait_settled(claimed[0])
        self.assertEqual(run["state"], "succeeded", run)
        self.assertEqual(run["usage"]["input_tokens"], 1000)
        self.assertFalse(run["usage"]["partial"])
        self.assertIn("This job was started by its schedule, due at",
                      self.records()[0]["brief"])
        self.assertNoLeftovers()

    def test_reads_never_launch(self):
        self.job()
        self.schedule()
        self.clock.wall += 3 * HOUR
        launches = self.no_launch()
        self.pj("skill", "schedule", "show", "weekly")
        self.pj("skill", "schedule", "history", "weekly")
        self.j("skill", "schedule", "status")
        self.pj("skill", "list")
        self.pj("skill", "history")
        skills.list_jobs(self.conn, "demo")
        needs_ask.items(self.conn, "demo")
        self.assertEqual((self.attempts(), self.runs(), launches), ([], [], []))

    def test_idle_tick_starts_no_model_login_or_process(self):
        self.job()
        self.schedule()
        self.job("events")
        self.schedule("events", TRIAGE)
        watched = [mock.patch.object(skill_runtime, name) for name in
                   ("resolve_model", "child_env", "_launch")]
        watched += [mock.patch.object(agent_guard, "which"),
                    mock.patch.object(codex_preflight, "login_status"),
                    mock.patch.object(sr, "_spawn")]
        mocks = [p.start() for p in watched]
        for p in watched:
            self.addCleanup(p.stop)
        out = self.tick()
        self.assertEqual((out["due"], out["claimed"]), (0, []))
        for m in mocks:
            m.assert_not_called()
        self.assertEqual(self.conn.execute("SELECT last_tick FROM skill_scheduler"
                                           ).fetchone()[0], self.clock.wall)

    def test_tick_never_raises_and_a_held_lock_does_nothing(self):
        self.job()
        self.schedule()
        self.clock.wall += 2 * HOUR
        with mock.patch.object(ticks, "_active", side_effect=RuntimeError("boom")):
            self.assertEqual(ticks.tick(self.conn)["error"], "RuntimeError")
        fd = ticks._lock()
        try:
            out = ticks.tick(self.conn)
        finally:
            os.close(fd)
        self.assertEqual((out["locked"], out["error"]), (True, None))
        self.assertEqual(self.attempts(), [])

    def test_database_contention_leaves_the_occurrence_pending(self):
        self.job()
        self.schedule()
        launches = self.no_launch()
        self.clock.wall += 2 * HOUR
        before = dict(self.raw())
        other = db.connect()
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")
        self.conn.execute("PRAGMA busy_timeout = 50")
        self.assertEqual(ticks.tick(self.conn)["error"], "database_busy")
        other.rollback()
        self.assertEqual((dict(self.raw()), self.attempts()), (before, []))
        self.assertEqual(len(self.tick()["claimed"]), 1)
        self.assertEqual(len(launches), 1)

    def test_scan_is_bounded_and_fair_across_ticks(self):
        for n in range(25):
            self.job("job%02d" % n)
            self.schedule("job%02d" % n)
            row = self.raw("job%02d" % n)
            schedules.skip_next(self.conn, "demo", "job%02d" % n, {"revision": row["revision"]})
        launches = self.no_launch()
        self.clock.wall += 2 * HOUR
        first = self.tick()
        self.assertEqual((first["due"], len(first["attempts"])), (20, 20))
        ids = sorted(r[0] for r in self.conn.execute("SELECT job_id FROM skill_schedules"))
        self.assertEqual(self.conn.execute("SELECT scan_after FROM skill_scheduler"
                                           ).fetchone()[0], ids[19])
        second = self.tick()
        self.assertEqual(len(second["attempts"]), 5)
        outcomes = self.conn.execute("SELECT outcome, count(*) FROM skill_schedule_attempts"
                                     " GROUP BY outcome").fetchall()
        self.assertEqual([tuple(r) for r in outcomes], [("skipped", 25)])
        self.assertEqual(launches, [])


class CrashTest(TickCase):
    SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from pmtool import db, skill_runtime, skill_schedule_tick as ticks
mode, go = sys.argv[2], sys.argv[3]
if mode == "crash":
    original = skill_runtime.insert_run
    def crash(*a, **k):
        original(*a, **k)
        os._exit(9)  # dies inside the claim's transaction
    skill_runtime.insert_run = crash
if mode.startswith("race"):
    # Every racer has its candidate and preflight before any decides, so
    # all of them contend for the same occurrence on the write lock.
    racers, decide = int(mode[4:]), ticks._decide
    def meet(*a, **k):
        open(go + "." + str(os.getpid()), "w").close()
        end = time.monotonic() + 30
        folder = os.path.dirname(go)
        while time.monotonic() < end and len([n for n in os.listdir(folder)
                if n.startswith(os.path.basename(go) + ".")]) < racers:
            time.sleep(0.002)
        return decide(*a, **k)
    ticks._decide = meet
end = time.monotonic() + 30
while go != "-" and not os.path.exists(go) and time.monotonic() < end:
    time.sleep(0.002)
conn = db.connect()
print(json.dumps(ticks.tick(conn)))
"""

    def due_in_real_time(self, slug="weekly"):
        """Five hourly times missed by the real clock (child processes)."""
        real = int(time.time())
        anchor = real - 5 * HOUR - 60
        job = skills.show(self.conn, "demo", slug)["job"]
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_schedules SET anchor = ?, through_utc = ?,"
                              " next_due = ? WHERE job_id = ?",
                              (anchor, anchor, anchor + HOUR, job["id"]))
        self.clock.wall = real
        return anchor

    def child(self, mode, go="-", home=None):
        env = dict(os.environ, PM_HOME=home or os.path.join(self.tmp, "state"))
        return subprocess.Popen([sys.executable, "-c", self.SCRIPT, ROOT, mode, go],
                                env=env, cwd=self.plain, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def test_crash_inside_the_claim_consumes_nothing(self):
        self.job()
        self.schedule()
        anchor = self.due_in_real_time()
        before = dict(self.raw())
        proc = self.child("crash")
        _, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 9, err)
        self.assertEqual((self.runs(), self.attempts(), dict(self.raw())), ([], [], before))
        launches = self.no_launch()
        out = self.tick()
        self.assertEqual(len(out["claimed"]), 1)
        self.assertEqual(self.attempts()[0]["due_utc"], anchor + 5 * HOUR)
        self.assertEqual(launches, out["claimed"])

    def test_crash_after_commit_is_lost_once_never_retried(self):
        self.job()
        self.schedule()
        self.clock.wall += 3 * HOUR
        with mock.patch.object(skill_runtime, "_launch", side_effect=SystemExit(1)):
            with self.assertRaises(SystemExit):
                ticks.tick(self.conn)
        (run,) = self.runs()
        self.assertEqual(run["state"], "starting")
        self.assertEqual(self.tick()["due"], 0)     # consumed: no second claim
        self.assertEqual(self.run_row(run["id"])["state"], "starting")
        self.lose_handoff(run["id"])
        self.tick()
        run = self.run_row(run["id"])
        self.assertEqual((run["state"], run["reason"]), ("failed", "launch_lost"))
        self.assertEqual(self.charged(run["id"]), 0)  # the model never ran
        self.assertEqual(schedules.scheduler_status(self.conn)["scheduler"]["reserved_cents"], 0)
        self.assertEqual(self.raw()["failures"], 1)
        self.assertEqual(len(self.runs()), 1)

    def test_a_sleep_does_not_lose_a_frozen_handoff_but_a_reboot_does(self):
        self.job()
        self.schedule()
        self.no_launch()
        self.clock.wall += 3 * HOUR
        (run_id,) = self.tick()["claimed"]
        clock = ClockJump(self.tmp)
        clock.patch(self)
        clock.jump(900)                               # 15 minutes asleep
        skill_runtime.settle(self.conn, "demo", run_id)
        self.assertEqual(self.run_row(run_id)["state"], "starting")
        rt = json.loads(self.run_row(run_id)["runtime_json"])
        rt["claim_boot"] = "an-earlier-boot"
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET runtime_json = ? WHERE id = ?",
                              (skills.encode(rt), run_id))
        with mock.patch.object(skill_runtime, "boot_id", return_value="this-boot"):
            skill_runtime.settle(self.conn, "demo", run_id)
        self.assertEqual(self.run_row(run_id)["reason"], "launch_lost")

    def collect(self, procs):
        outs = []
        for proc in procs:
            out, err = proc.communicate(timeout=90)
            self.assertEqual(proc.returncode, 0, err)
            outs.append(json.loads(out))
        return outs

    def test_three_racing_tick_processes_claim_once(self):
        self.job()
        self.schedule()
        self.pm_lines(DONE)
        self.due_in_real_time()
        go = os.path.join(self.tmp, "go")
        # Separate PM_HOMEs: the file lock does not serialize them, only
        # the database claim does. Each waits for the others after its
        # preflight, so all three contend for the same occurrence.
        procs = [self.child("race3", go, os.path.join(self.tmp, "state%d" % n))
                 for n in range(3)]
        Path(go).write_text("go")
        outs = self.collect(procs)
        self.assertEqual([(o["due"], o["error"]) for o in outs], [(1, None)] * 3)
        claimed = [r for o in outs for r in o["claimed"]]
        (run,) = self.runs()
        self.assertEqual(claimed, [run["id"]])
        (attempt,) = self.attempts()
        self.assertEqual((attempt["outcome"], attempt["run_id"]), ("claimed", run["id"]))
        self.wait_db_state(run["id"], ("succeeded", "failed"))
        self.assertNoLeftovers()

    def test_a_tick_racing_a_manual_run_starts_one_run(self):
        self.job()
        self.schedule()
        revision = skills.show(self.conn, "demo", "weekly")["job"]["revision"]
        self.pm_lines(DONE)
        self.due_in_real_time()
        go = os.path.join(self.tmp, "go")
        tick = self.child("tick", go, os.path.join(self.tmp, "state-tick"))
        manual = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "bin", "pm"), "--json", *self.P, "skill",
             "run", "weekly", "--revision", str(revision)],
            env=dict(os.environ, PM_HOME=os.path.join(self.tmp, "state-manual")),
            cwd=self.plain, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        Path(go).write_text("go")
        (out,) = self.collect([tick])
        _, manual_err = manual.communicate(timeout=90)
        self.assertIsNone(out["error"])
        (run,) = self.runs()
        (attempt,) = self.attempts()
        if out["claimed"]:
            self.assertEqual((out["claimed"], attempt["outcome"]), ([run["id"]], "claimed"))
            self.assertIn(skills.OPEN_JOB, manual_err)
        else:
            self.assertEqual(manual.returncode, 0, manual_err)
            self.assertEqual((attempt["outcome"], attempt["reason"]), ("busy", "open_run"))
        self.wait_db_state(run["id"], ("succeeded", "failed"))
        self.assertNoLeftovers()


class RefusalTest(TickCase):
    """Each refusal: its recorded reason and words, nothing launched."""

    def due(self, slug="weekly", rule=INTERVAL, **job):
        self.job(slug, **job)
        self.schedule(slug, rule)
        self.clock.wall += 2 * HOUR

    def only(self, outcome, reason, words=None, slug="weekly", runs=0):
        (attempt,) = self.attempts(slug)
        self.assertEqual((attempt["outcome"], attempt["reason"], attempt["run_id"]),
                         (outcome, reason, None))
        if words:
            self.assertIn(words, self.text(attempt))
        self.assertEqual(len(self.runs()), runs)
        return attempt

    def test_states_that_record_nothing(self):
        launches = self.no_launch()
        self.job()
        self.schedule(resume=False)                    # new schedules start paused
        self.clock.wall += 2 * HOUR
        self.tick()
        self.assertEqual(self.attempts(), [])
        job = skills.show(self.conn, "demo", "weekly")["job"]
        schedules.resume(self.conn, "demo", "weekly", {"revision": 1, "job_revision": 1})
        skills.edit(self.conn, "demo", "weekly", {"revision": job["revision"],
                    "changes": {"title": "Edited"}}, writer=text_mask.USER)
        self.clock.wall += 2 * HOUR
        self.tick()                                    # edited: not on the old approval
        self.assertEqual(self.attempts(), [])
        self.assertEqual(skills.show(self.conn, "demo", "weekly")["job"]["schedule"]["state"],
                         "review")
        schedules.resume(self.conn, "demo", "weekly", {"revision": 2, "job_revision": 2})
        schedules.pause_all(self.conn, {"revision": 1})
        self.clock.wall += 2 * HOUR
        self.assertTrue(self.tick()["paused"])
        schedules.resume_all(self.conn, {"revision": 2})
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_scheduler SET timer_state = 'stopped'")
        self.clock.wall += 2 * HOUR
        self.assertTrue(self.tick()["disarmed"])
        self.assertEqual((self.attempts(), self.runs(), launches), ([], [], []))

    def test_open_run_is_busy_and_skip_is_consumed(self):
        launches = self.no_launch()
        self.due()
        self.open_run()
        self.tick()
        self.only("busy", "open_run", "Skipped because the job was already open", runs=1)
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET state = 'stopped'")
        schedules.skip_next(self.conn, "demo", "weekly", {"revision": self.raw()["revision"]})
        self.clock.wall += HOUR
        self.tick()
        skipped = self.attempts()[0]
        self.assertEqual((skipped["outcome"], skipped["reason"]), ("skipped", "user_skip"))
        self.assertEqual(self.text(skipped).split("  ")[2], "Skipped")
        self.assertEqual(self.raw()["skip_next"], 0)
        self.assertEqual(launches, [])

    def test_daily_limit(self):
        launches = self.no_launch()
        self.due()
        schedules.limit(self.conn, 1, 50)
        self.tick()
        self.only("daily_limit", "daily_limit", "Daily schedule limit reached")
        self.assertEqual(launches, [])

    def test_full_worker_pool_leaves_it_pending(self):
        launches = self.no_launch()
        self.due()
        self.ok(*self.P, "project", "slots", "fc", "1")
        self.ok(*self.P, "task", "add", "t1", "Task one")
        holder = {"pid": os.getpid(), "host": __import__("socket").gethostname(),
                  "token": "x", "t": time.time(), "started": db.now(),
                  "kind": "worker", "name": "t1", "model": "fc"}
        with db.write_tx(self.conn):
            self.conn.execute("INSERT INTO prefs (scope, project, key, value, updated)"
                              " VALUES ('project', 'demo', ?, ?, ?)",
                              (launch_claim.key("worker", "t1"), json.dumps(holder), db.now()))
        before = dict(self.raw())
        out = self.tick()
        self.assertEqual((out["pending"], self.attempts(), dict(self.raw())), (1, [], before))
        with db.write_tx(self.conn):
            self.conn.execute("DELETE FROM prefs WHERE key LIKE 'launch.%'")
        self.assertEqual(len(self.tick()["claimed"]), 1)
        self.assertEqual(len(launches), 1)

    def test_preflight_refusals_record_fixed_reasons(self):
        launches = self.no_launch()
        cases = []

        def runner_missing():
            os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-such-runner")

        def model_gone():
            models.update_model(self.conn, "fc", enabled=False)

        def guard():
            patch = mock.patch.object(agent_guard, "problem", return_value="refused here")
            patch.start()
            self.addCleanup(patch.stop)

        def no_limit():
            with db.write_tx(self.conn):
                self.conn.execute("UPDATE skill_jobs SET budget_cents = NULL WHERE slug = 'p4'")

        cases = [
            ("p1", {}, runner_missing, "runner_unavailable", skill_runtime.NO_RUNNER),
            ("p2", {"read_folders": ["missing"]}, None, "folders_unavailable",
             "The saved job’s folders are unavailable."),
            ("p3", {}, guard, "agent_guard",
             "The selected runner was refused by the agent guard."),
            ("p4", {}, no_limit, "price_unavailable", schedules.NO_SPEND),
            ("p5", {}, model_gone, "model_unavailable", skills.NO_MODEL),
        ]
        for slug, extra, breaks, reason, words in cases:
            os.environ["PM_CLAUDE_BIN"] = self.claude
            with self.subTest(reason=reason):
                self.job(slug, **extra)
                self.schedule(slug)
                if breaks:
                    breaks()
                self.clock.wall += 2 * HOUR
                self.tick()
                (attempt,) = self.attempts(slug)
                self.assertEqual((attempt["outcome"], attempt["reason"], attempt["run_id"]),
                                 ("preflight_failed", reason, None))
                self.assertIn("Could not start. " + words, self.text(attempt))
                with db.write_tx(self.conn):  # one case at a time
                    self.conn.execute("UPDATE skill_schedules SET state = 'paused'")
        self.assertEqual((self.runs(), launches), ([], []))

    def test_codex_login_and_prerequisite_refusals(self):
        launches = self.no_launch()
        self.ok(*self.P, "model", "update", "fx", "--option",
                'price={"input": 10, "cached_input": 1, "output": 40}')
        os.environ["FAKE_LOGIN"] = "1"
        self.due("codex", model="fx")
        self.tick()
        self.only("preflight_failed", "login_required", skill_runtime.AUTH_FAILED, slug="codex")
        skills.edit(self.conn, "demo", "builtin-sprint-status",
                    {"revision": 0, "changes": {"model": "fc", "budget_cents": 100}},
                    writer=text_mask.USER)
        self.schedule("builtin-sprint-status")
        self.clock.wall += 2 * HOUR
        self.tick()
        (attempt,) = self.attempts("builtin-sprint-status")
        self.assertEqual(attempt["reason"], "prerequisite_missing")
        self.assertEqual(launches, [])

    def test_missing_zone_has_no_due_key_and_keeps_the_cursor(self):
        launches = self.no_launch()
        self.due(rule={"kind": "daily", "time": "10:00", "zone": "UTC"})
        self.clock.wall += 24 * HOUR
        before = dict(self.raw())
        with mock.patch.object(schedules, "ZoneInfo") as zone:
            zone.no_cache.side_effect = ZoneInfoNotFoundError
            self.tick()
        attempt = self.only("preflight_failed", "zone_unavailable", schedules.ZONE_UNAVAILABLE)
        self.assertIsNone(attempt["due_utc"])
        self.assertEqual(self.raw()["through_utc"], before["through_utc"])
        self.assertEqual(len(self.tick()["claimed"]), 1)  # the zone is back
        self.assertEqual(len(launches), 1)


class EventTest(TickCase):
    def test_burst_makes_one_run_then_one_busy_never_queued(self):
        launches = self.no_launch()
        self.job()
        self.schedule(rule=TRIAGE)
        items = [triage.add_item(self.conn, "demo", "Item %d" % n, "detail", source="you")
                 for n in range(30)]
        out = self.tick()
        (attempt,) = self.attempts()
        self.assertEqual(attempt["event"], {"kind": "triage_add", "item": items[-1]["id"]})
        self.assertEqual(launches, out["claimed"])
        (run,) = self.runs()
        snap = json.loads(run["snapshot_json"])
        self.assertEqual(snap["schedule_trigger"]["event"], attempt["event"])
        for n in range(10):
            triage.add_item(self.conn, "demo", "More %d" % n, "detail", source="you")
        self.tick()
        busy = self.attempts()[0]
        self.assertEqual((busy["outcome"], len(self.attempts())), ("busy", 2))
        self.lose_handoff(run["id"])
        self.tick()
        self.assertEqual(self.run_row(run["id"])["state"], "failed")
        self.assertEqual(self.tick()["due"], 0)        # consumed events never launch later
        self.assertEqual(len(self.attempts()), 2)

    def test_malformed_and_empty_windows_advance_the_cursor(self):
        self.no_launch()
        self.job()
        self.schedule(rule=TRIAGE)
        with db.write_tx(self.conn):
            self.conn.execute("INSERT INTO events (ts, project, kind, data) VALUES"
                              " (?, 'demo', 'triage_add', '{\"item\": \"x\"}')", (db.now(),))
            self.conn.execute("INSERT INTO events (ts, project, kind, data) VALUES"
                              " (?, 'demo', 'triage_add', 'not json')", (db.now(),))
            high = db._log(self.conn, "demo", "task_add", None, {})
        self.assertEqual(self.tick()["due"], 0)
        self.assertEqual((self.raw()["through_event"], self.attempts()), (high, []))

    def test_sprint_close_triggers_with_the_sprint_in_the_brief(self):
        self.job()
        self.schedule(rule=SPRINT)
        self.pm_lines(DONE)
        db.add_sprint(self.conn, "demo", "S1")
        db.start_sprint(self.conn, "demo", "S1")
        db.close_sprint(self.conn, "demo", "S1")
        (run_id,) = self.tick()["claimed"]
        run = self.wait_settled(run_id)
        self.assertEqual(run["schedule_trigger"]["event"], {"kind": "sprint_close", "sprint": "S1"})
        self.assertIn("This job was triggered when sprint S1 closed.", self.records()[0]["brief"])
        self.assertNoLeftovers()

    def test_a_job_never_triggers_itself(self):
        self.job("loop", commands=("triage add", "skill done"))
        self.schedule("loop", TRIAGE)
        self.pm_lines(["triage", "add", "Found by the job", "--detail", "x"], DONE)
        item = triage.add_item(self.conn, "demo", "From you", "detail", source="you")
        (run_id,) = self.tick()["claimed"]
        self.assertEqual(self.wait_settled(run_id)["state"], "succeeded")
        written = [d for _, _, d in self.events("triage_add") if d.get("skill_run") == run_id]
        self.assertEqual(len(written), 1)               # the job's own write, tagged
        self.assertIn("This job was triggered when triage item #%d arrived." % item["id"],
                      self.records()[0]["brief"])
        for _ in range(3):
            self.assertEqual(self.tick()["due"], 0)
        self.assertEqual((len(self.attempts("loop")), len(self.runs())), (1, 1))
        self.assertNoLeftovers()

    def test_two_jobs_never_trigger_each_other(self):
        for slug in ("first", "second"):
            self.job(slug, commands=("triage add", "skill done"))
            self.schedule(slug, TRIAGE)
        self.ok(*self.P, "project", "slots", "fc", "1")  # one at a time
        self.pm_lines(["triage", "add", "Found by a job", "--detail", "x"], DONE)
        item = triage.add_item(self.conn, "demo", "From you", "detail", source="you")
        out = self.tick()
        self.assertEqual((len(out["claimed"]), out["pending"]), (1, 1))
        self.wait_settled(out["claimed"][0])
        (second,) = self.tick()["claimed"]               # the slot is free again
        self.wait_settled(second)
        for slug in ("first", "second"):
            (attempt,) = self.attempts(slug)
            self.assertEqual(attempt["event"], {"kind": "triage_add", "item": item["id"]})
        tagged = [d for _, _, d in self.events("triage_add") if "skill_run" in d]
        self.assertEqual(len(tagged), 2)
        for _ in range(3):
            self.assertEqual(self.tick()["claimed"], [])
        self.assertEqual(len(self.runs()), 2)
        self.assertEqual(len(self.conn.execute("SELECT * FROM skill_schedule_attempts"
                                               ).fetchall()), 2)
        self.assertNoLeftovers()


class SpendTest(TickCase):
    def run_once(self, slug="weekly"):
        self.clock.wall += 2 * HOUR
        (run_id,) = self.tick()["claimed"]
        return self.wait_settled(run_id)

    def test_cap_stop_unknown_cost_and_success_settle_and_count(self):
        self.job()
        self.schedule()
        os.environ["FAKE_COST"] = "2.5"
        self.pm_lines(DONE)
        run = self.run_once()
        self.assertEqual(run["state"], "budget_reached", run)
        self.assertEqual(self.charged(run["id"]), 250)    # partial usage: at least reserved
        self.assertEqual(self.raw()["failures"], 1)
        os.environ["FAKE_MODE"] = "fail"
        os.environ.pop("FAKE_COST")
        run = self.run_once()
        self.assertEqual((run["state"], self.charged(run["id"])), ("failed", 100))
        self.assertEqual(self.raw()["failures"], 2)
        os.environ["FAKE_MODE"] = "done"
        run = self.run_once()
        self.assertEqual((run["state"], self.charged(run["id"])), ("succeeded", 2))
        self.assertEqual(self.raw()["failures"], 0)
        status = schedules.scheduler_status(self.conn)["scheduler"]
        self.assertEqual((status["charged_cents"], status["reserved_cents"]), (352, 0))
        self.assertNoLeftovers()

    def test_stopping_a_waiting_run_settles_its_reservation(self):
        self.job(commands=("skill ask", "skill done"))
        self.schedule()
        self.pm_lines(["skill", "ask", "--text", "Which list?"])
        self.clock.wall += HOUR
        (run_id,) = self.tick()["claimed"]
        self.wait_state(run_id, ("waiting",))
        self.assertIsNone(self.charged(run_id))
        self.assertEqual(schedules.scheduler_status(self.conn)["scheduler"]["reserved_cents"], 100)

        stopped = skill_runtime.stop(self.conn, "demo", run_id)
        self.assertEqual((stopped["state"], stopped["reason"]), ("stopped", "user_stopped"))
        status = schedules.scheduler_status(self.conn)["scheduler"]
        self.assertEqual(status["reserved_cents"], 0)
        self.assertIsNotNone(self.charged(run_id))
        self.assertNoLeftovers()

    def test_reservations_across_projects_share_one_allowance(self):
        launches = self.no_launch()
        db.upsert_project(self.conn, "beta")
        self.job()
        self.schedule()
        skills.add(self.conn, "beta", {"slug": "weekly", "title": "Beta", "instructions": "Go.",
                                       "model": "fc", "budget_cents": 100,
                                       "commands": ["skill done"]}, writer=text_mask.USER)
        saved = schedules.set_rule(self.conn, "beta", "weekly",
                                   {"revision": 0, "job_revision": 1, "rule": INTERVAL})
        schedules.resume(self.conn, "beta", "weekly",
                         {"revision": saved["schedule"]["revision"], "job_revision": 1})
        schedules.limit(self.conn, 1, 150)
        self.clock.wall += 2 * HOUR
        out = self.tick()
        outcomes = sorted(r[0] for r in self.conn.execute(
            "SELECT outcome FROM skill_schedule_attempts"))
        self.assertEqual(outcomes, ["claimed", "daily_limit"])
        self.assertEqual(len(out["claimed"]), 1)
        self.assertEqual(len(launches), 1)

    def test_utc_rollover_keeps_holds_and_never_moves_the_day_back(self):
        launches = self.no_launch()
        self.clock.set("2026-10-03T23:30")
        self.job()
        self.schedule()
        self.job("other")
        self.schedule("other")
        schedules.limit(self.conn, 1, 150)
        self.clock.set("2026-10-04T00:40")              # weekly due at 00:30
        out = self.tick()
        self.assertEqual(len(out["claimed"]), 1)
        claimed = [a for s in ("weekly", "other") for a in self.attempts(s)
                   if a["outcome"] == "claimed"][0]
        self.assertEqual(claimed["budget_day"], "2026-10-04")
        self.assertEqual(sorted(a["outcome"] for s in ("weekly", "other")
                                for a in self.attempts(s)), ["claimed", "daily_limit"])
        self.clock.set("2026-10-05T01:40")              # the next UTC day
        out = self.tick()                                # the old hold still counts
        self.assertEqual(out["claimed"], [])
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET state = 'failed', reason = 'runner_lost'"
                              " WHERE id = ?", (claimed["run_id"],))
            budget.settle_run(self.conn, claimed["run_id"], self.clock.wall)
        settled = self.conn.execute("SELECT budget_day, charged_cents FROM"
                                    " skill_schedule_attempts WHERE id = ?",
                                    (claimed["id"],)).fetchone()
        self.assertEqual(tuple(settled), ("2026-10-04", 100))  # charged on its admission day
        self.clock.set("2026-10-05T02:40")
        self.assertEqual(len(self.tick()["claimed"]), 1)
        self.clock.set("2026-10-04T12:00")               # the clock set back a day
        self.tick()
        self.assertEqual(self.conn.execute("SELECT budget_day FROM skill_scheduler"
                                           ).fetchone()[0], "2026-10-05")
        self.assertEqual(len(launches), 2)


class FailureTest(TickCase):
    def test_third_failure_pauses_and_waits_in_needs_you(self):
        self.no_launch()
        self.job()
        self.schedule()
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-such-runner")
        for n in range(3):
            self.clock.wall += HOUR
            self.tick()
            if n == 0:   # busy, skipped and daily_limit are neutral
                self.open_run()
                self.clock.wall += HOUR
                self.tick()
                with db.write_tx(self.conn):
                    self.conn.execute("UPDATE skill_runs SET state = 'stopped'")
                self.assertEqual(self.raw()["failures"], 1)
        row = self.raw()
        self.assertEqual((row["state"], row["failures"], row["failed_at"]),
                         ("failed", 3, self.clock.wall))
        (item,) = [i for i in needs_ask.items(self.conn, "demo")["items"]
                   if i["kind"] == "skill_schedule"]
        job = skills.show(self.conn, "demo", "weekly")["job"]
        self.assertEqual({k: item[k] for k in (
            "key", "kind", "project", "task", "job", "schedule_revision", "header",
            "context", "body", "href")}, {
            "key": "skill-schedule:%d" % job["id"], "kind": "skill_schedule",
            "project": "demo", "task": None, "job": "weekly",
            "schedule_revision": row["revision"], "header": "Saved job schedule paused",
            "context": job["title"],
            "body": "This schedule stopped after 3 failed attempts. Review the last "
                    "attempt before resuming.",
            "href": "/skills?project=demo#schedule=weekly"})
        self.assertTrue(item["read_only"])
        text = self.ok(*self.P, "skill", "schedule", "show", "weekly")
        self.assertIn("Paused after 3 failures", text)
        self.assertIn("Needs you", text)
        self.clock.wall += 2 * HOUR
        self.assertEqual(self.tick()["due"], 0)
        schedules.resume(self.conn, "demo", "weekly",
                         {"revision": row["revision"], "job_revision": job["revision"]})
        self.assertEqual([i for i in needs_ask.items(self.conn, "demo")["items"]
                          if i["kind"] == "skill_schedule"], [])

    def test_an_old_run_cannot_pause_a_changed_schedule(self):
        self.no_launch()
        self.job()
        self.schedule()
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_schedules SET failures = 2")
        self.clock.wall += 2 * HOUR
        (run_id,) = self.tick()["claimed"]
        rev = self.raw()["revision"]
        schedules.pause(self.conn, "demo", "weekly", {"revision": rev})
        schedules.resume(self.conn, "demo", "weekly", {"revision": rev + 1, "job_revision": 1})
        self.lose_handoff(run_id)
        self.tick()
        self.assertEqual(self.run_row(run_id)["reason"], "launch_lost")
        self.assertEqual((self.raw()["state"], self.raw()["failures"]), ("active", 0))


class RunNowTest(TickCase):
    def test_run_now_claims_inside_the_allowance_and_changes_no_cursor(self):
        self.job()
        self.schedule()
        schedules.skip_next(self.conn, "demo", "weekly", {"revision": 2})
        schedules.pause(self.conn, "demo", "weekly", {"revision": 3})
        before = dict(self.raw())
        self.pm_lines(DONE)
        rc, out, err = self.run_pm(*self.P, "skill", "schedule", "run-now", "weekly",
                                   "--revision", "4", "--job-revision", "1")
        self.assertEqual(rc, 0, err)
        self.assertIn(schedules.ACCESS, err)
        run_id = int(out.strip().rsplit("#", 1)[1])
        self.assertEqual(out.strip(), "Started run #%d" % run_id)
        after = dict(self.raw())
        self.assertEqual(after["revision"], 5)
        for key in ("generation", "through_utc", "next_due", "anchor", "skip_next",
                    "failures", "state", "approved_job_revision"):
            self.assertEqual(after[key], before[key], key)
        (attempt,) = self.attempts()
        self.assertEqual((attempt["source"], attempt["outcome"], attempt["due_utc"]),
                         ("now", "claimed", None))
        run = self.wait_settled(run_id)
        self.assertEqual(run["schedule_trigger"]["source"], "now")
        self.assertIn("This job was started with Run now.", self.records()[0]["brief"])
        # A duplicate submission is stale.
        rc, _, err = self.run_pm(*self.P, "skill", "schedule", "run-now", "weekly",
                                 "--revision", "4", "--job-revision", "1")
        self.assertEqual(rc, 2)
        self.assertIn("pm: error: " + schedules.STALE, err)
        self.assertNoLeftovers()

    def test_run_now_refusals_change_nothing(self):
        launches = self.no_launch()
        self.job()
        self.schedule()
        body = {"revision": 2, "job_revision": 1}
        snapshot = lambda: (dict(self.raw()), self.attempts(), len(self.runs()))  # noqa: E731
        run_id = self.open_run()
        before = snapshot()
        with self.assertRaisesRegex(skills.Conflict, skills.OPEN_JOB):
            schedules.run_now(self.conn, "demo", "weekly", body)
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET state = 'stopped' WHERE id = ?", (run_id,))
        schedules.limit(self.conn, 1, 50)
        with self.assertRaisesRegex(skills.Conflict, schedules.DAILY_LIMIT):
            schedules.run_now(self.conn, "demo", "weekly", body)
        schedules.limit(self.conn, 2, 500)
        schedules.pause_all(self.conn, {"revision": 3})
        with self.assertRaisesRegex(skills.Conflict, schedules.ALL_PAUSED):
            schedules.run_now(self.conn, "demo", "weekly", body)
        schedules.resume_all(self.conn, {"revision": 4})
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-such-runner")
        with self.assertRaisesRegex(skills.Invalid, skill_runtime.NO_RUNNER):
            schedules.run_now(self.conn, "demo", "weekly", body)
        os.environ["PM_CLAUDE_BIN"] = self.claude
        with mock.patch.object(skill_runtime, "model_slots_full", return_value=True):
            with self.assertRaisesRegex(skills.Conflict, skill_runtime.SLOT_FULL):
                schedules.run_now(self.conn, "demo", "weekly", body)
        after = snapshot()
        self.assertEqual(after[0]["revision"], before[0]["revision"])
        self.assertEqual(after[1:], before[1:])
        self.assertEqual(launches, [])
        out = schedules.run_now(self.conn, "demo", "weekly", body)
        self.assertEqual(out["run"]["schedule_trigger"]["source"], "now")
        self.assertEqual(launches, [out["run"]["id"]])
        # Run now never moves the streak.
        self.lose_handoff(out["run"]["id"])
        self.tick()
        self.assertEqual(self.raw()["failures"], 0)


class WhoMayTickTest(TickCase):
    def test_only_the_user_or_timer_runs_a_tick(self):
        from tests.test_hosts import ACTORS
        self.job()
        self.schedule()
        self.clock.wall += 2 * HOUR
        launches = self.no_launch()
        for role in ("pm", "worker", "lead", "assistant"):
            with self.subTest(role=role), mock.patch.dict(os.environ, ACTORS[role]):
                for args in (("skill", "schedule", "tick"),
                             ("-p", "demo", "skill", "schedule", "run-now", "weekly",
                              "--revision", "2", "--job-revision", "1")):
                    _, err = self.pm_fail(*args)
                    self.assertIn("Only you can change saved jobs.", err)
        self.assertEqual((self.attempts(), launches), ([], []))
        out = self.j("skill", "schedule", "tick")["tick"]
        self.assertEqual(len(out["claimed"]), 1)
        self.assertEqual(self.ok("skill", "schedule", "tick").strip(),
                         "Checked schedules: 0 due, 0 started")
