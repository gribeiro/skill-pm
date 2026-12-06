"""Schedule rules, revisions, protected entry points and storage upgrade."""

from concurrent.futures import ThreadPoolExecutor

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

from pmtool import db, models, project_rename, skill_results
from pmtool import skill_schedules as schedules, skills, text_mask
from pmtool.routes.skills import NETWORK_REFUSAL
from tests import migration_rows, test_cli, test_lan, test_server

ROOT = Path(__file__).resolve().parents[1]
JOB_URL = "/api/skills/alpha/jobs/weekly"
URL = JOB_URL + "/schedule"
STATUS = "/api/skill-scheduler"
BODY = {"slug": "weekly", "title": "Weekly review", "instructions": "Read tasks."}
INTERVAL = {"kind": "interval", "hours": 4}
EVENT = {"kind": "event", "event": "sprint_close"}
SCHEDULE_FIELDS = {"job_id", "revision", "rule", "state", "approved_job_revision",
                   "skip_next", "failures", "next_due", "last_attempt"}
STATUS_FIELDS = {"revision", "paused", "timer_state", "backend", "last_tick",
                 "timer_error", "daily_cap_cents", "budget_day", "charged_cents",
                 "reserved_cents", "reset_at"}
ATTEMPT_FIELDS = {"id", "source", "due_utc", "event_id", "event", "observed",
                  "outcome", "reason", "run_id", "budget_day", "reserved_cents",
                  "charged_cents"}


def unix(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def add_job(conn, project="alpha", **changes):
    return skills.add(conn, project, dict(BODY, **changes), writer=text_mask.USER)["job"]


def add_costed_job(conn, project="alpha"):
    if models.get_model(conn, "scheduled") is None:
        models.add_model(conn, "scheduled", "anthropic", "installed-model")
    return add_job(conn, project, model="scheduled", budget_cents=100)


class ScheduleClockTest(unittest.TestCase):
    def check(self, rule, through, cutoff, latest, future, anchor=None):
        self.assertEqual(
            schedules.clock_window(rule, unix(through), unix(cutoff),
                                   unix(anchor) if anchor else None),
            (unix(latest) if latest else None, unix(future)))

    def test_daily_and_weekly_coalesce_long_gaps(self):
        self.check({"kind": "daily", "time": "09:00", "zone": "America/Sao_Paulo"},
                   "2025-01-01T13:00", "2026-02-23T15:00",
                   "2026-02-23T12:00", "2026-02-24T12:00")
        self.check({"kind": "weekly", "weekday": 1, "time": "09:00", "zone": "UTC"},
                   "2025-01-01T10:00", "2026-02-22T15:00",
                   "2026-02-16T09:00", "2026-02-23T09:00")

    def test_intervals_are_elapsed_utc_and_backward_clock_keeps_cursor(self):
        self.check(INTERVAL, "2026-03-07T23:30", "2026-03-08T16:00",
                   "2026-03-08T15:30", "2026-03-08T19:30", "2026-03-07T23:30")
        self.check(INTERVAL, "2026-03-08T15:30", "2026-03-08T01:00",
                   None, "2026-03-08T19:30", "2026-03-07T23:30")
        self.check({"kind": "daily", "time": "09:00", "zone": "UTC"},
                   "2026-09-02T09:00", "2026-09-01T15:00", None, "2026-09-03T09:00")

    def test_fold_uses_earlier_instant_only(self):
        rule = {"kind": "weekly", "weekday": 7, "time": "01:30", "zone": "America/New_York"}
        self.check(rule, "2026-10-31T00:00", "2026-11-01T07:00",
                   "2026-11-01T05:30", "2026-11-08T06:30")
        self.check(rule, "2026-11-01T05:30", "2026-11-01T06:40",
                   None, "2026-11-08T06:30")

    def test_gap_moves_to_first_valid_minute(self):
        self.check({"kind": "daily", "time": "02:37", "zone": "America/New_York"},
                   "2026-03-08T00:00", "2026-03-08T08:00",
                   "2026-03-08T07:00", "2026-03-09T06:37")
        self.check({"kind": "daily", "time": "02:15", "zone": "Australia/Lord_Howe"},
                   "2026-10-03T00:00", "2026-10-03T17:00",
                   "2026-10-03T15:30", "2026-10-04T15:15")

    def test_skipped_local_date_and_duplicate_instant(self):
        rule = {"kind": "daily", "time": "00:00", "zone": "Pacific/Apia"}
        self.check(rule, "2011-12-29T10:00", "2011-12-30T10:00",
                   "2011-12-30T10:00", "2011-12-31T10:00")
        self.check(rule, "2011-12-30T10:00", "2011-12-30T12:30",
                   None, "2011-12-31T10:00")
        weekly = dict(rule, kind="weekly", weekday=5, time="09:00")
        self.check(weekly, "2011-12-29T00:00", "2011-12-30T12:00",
                   "2011-12-30T10:00", "2012-01-05T19:00")

    def test_event_rules_have_no_clock_occurrence(self):
        self.assertEqual(schedules.clock_window(EVENT, 100, 200), (None, None))
        self.assertIsNone(schedules.next_occurrence(EVENT, 200))


class ScheduleStoreTest(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.path = str(Path(tree.name) / "pm.db")
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        for project in ("alpha", "beta"):
            db.upsert_project(self.conn, project)
        self.job = add_costed_job(self.conn)
        self.when = unix("2026-10-03T10:20")
        patcher = mock.patch.object(schedules, "now", side_effect=lambda: self.when)
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_rule(self, rule=INTERVAL, revision=0, job_revision=1, project="alpha"):
        return schedules.set_rule(self.conn, project, "weekly",
                                  dict(revision=revision, job_revision=job_revision,
                                       rule=rule))["schedule"]

    def action(self, action, rev, job_revision=None, project="alpha"):
        body = {"revision": rev}
        if job_revision is not None:
            body["job_revision"] = job_revision
        return action(self.conn, project, "weekly", body)["schedule"]

    def raw(self):
        return schedules.schedule_row(self.conn, self.job["id"])

    def attempt(self, **fields):
        fields = dict({"job_id": self.job["id"], "schedule_revision": 1,
                       "schedule_generation": 1, "source": "clock",
                       "observed": self.when, "outcome": "skipped",
                       "reason": "user_skip"}, **fields)
        with db.write_tx(self.conn):
            return self.conn.execute(
                "INSERT INTO skill_schedule_attempts (%s) VALUES (%s)" %
                (", ".join(fields), ", ".join("?" for _ in fields)),
                tuple(fields.values())).lastrowid

    def add_run(self, state="succeeded"):
        with db.write_tx(self.conn):
            return self.conn.execute(
                "INSERT INTO skill_runs(project,job_id,job_revision,snapshot_json,"
                " state,started,updated) VALUES ('alpha',?,1,'{}',?,?,?)",
                (self.job["id"], state, db.now(), db.now())).lastrowid

    def test_rule_validation_and_canonical_noop(self):
        for rule, field in (
            ([], "rule"), ({"kind": []}, "kind"),
            (dict(INTERVAL, hours=True), "hours"), (dict(INTERVAL, hours=169), "hours"),
            (dict(INTERVAL, time="12:00"), "rule"), (dict(EVENT, event={}), "event"),
            (dict(EVENT, event="other"), "event"),
            ({"kind": "daily", "time": "9:00", "zone": "UTC"}, "time"),
            ({"kind": "daily", "time": "24:00", "zone": "UTC"}, "time"),
            ({"kind": "daily", "time": "09:00", "zone": "utc"}, "zone"),
            ({"kind": "daily", "time": "09:00", "zone": "+03:00"}, "zone"),
            ({"kind": "weekly", "time": "09:00", "zone": "UTC", "weekday": False}, "weekday"),
        ):
            with self.subTest(rule=rule), self.assertRaises(skills.Invalid) as error:
                self.set_rule(rule)
            self.assertEqual(error.exception.field, field)
        self.assertIsNone(self.raw())
        saved = self.set_rule()
        self.assertEqual(set(saved), SCHEDULE_FIELDS)
        self.assertEqual(saved, self.set_rule({"hours": 4, "kind": "interval"}, 1))
        raw = self.raw()
        self.assertEqual(raw["rule_json"], '{"hours":4,"kind":"interval"}')
        self.assertEqual((saved["state"], saved["approved_job_revision"]), ("paused", None))

    def test_revisions_and_job_approval_across_connections(self):
        self.set_rule()
        other = db.connect(self.path)
        self.addCleanup(other.close)
        active = self.action(schedules.resume, 1, 1)
        self.assertEqual((active["revision"], active["approved_job_revision"]), (2, 1))
        with self.assertRaisesRegex(skills.Conflict, "This schedule changed"):
            schedules.pause(other, "alpha", "weekly", {"revision": 1})
        self.assertEqual(self.action(schedules.resume, 2, 1), active)
        skills.edit(other, "alpha", "weekly", {"revision": 1, "changes": {"title": "Updated"}},
                    writer=text_mask.USER)
        job = skills.show(self.conn, "alpha", "weekly")["job"]
        self.assertEqual((job["schedule"]["state"], job["schedule"]["next_due"]), ("review", None))
        for change in (schedules.resume, schedules.run_now):
            with self.assertRaisesRegex(skills.Conflict, "This saved job changed"):
                change(self.conn, "alpha", "weekly", {"revision": 2, "job_revision": 1})
        with self.assertRaisesRegex(skills.Conflict, "This saved job changed"):
            self.set_rule(EVENT, 2, 1)
        self.assertEqual(self.action(schedules.resume, 2, 2)["approved_job_revision"], 2)

    def test_two_concurrent_changes_cannot_use_the_same_revision(self):
        self.set_rule()
        ready = threading.Barrier(2, timeout=10)

        def change(rule):
            conn = db.connect(self.path)
            try:
                ready.wait()
                return schedules.set_rule(conn, "alpha", "weekly", {
                    "rule": rule, "revision": 1, "job_revision": 1})["schedule"]["rule"]
            except skills.Conflict as error:
                return str(error)
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(change, (EVENT, dict(INTERVAL, hours=2))))
        self.assertIn(schedules.STALE, outcomes)
        saved = schedules.show(self.conn, "alpha", "weekly")["schedule"]
        self.assertIn(saved["rule"], outcomes)
        self.assertEqual(saved["revision"], 2)

    def test_pause_skip_resume_cursors_history_and_recreation(self):
        self.set_rule()
        self.action(schedules.resume, 1, 1)
        anchor = self.when
        self.assertEqual((self.raw()["anchor"], self.raw()["next_due"]),
                         (anchor, anchor + 4 * 3600))
        self.when += 5 * 3600
        self.assertEqual(schedules.show(self.conn, "alpha", "weekly")["schedule"]["next_due"],
                         anchor + 4 * 3600)
        skipped = self.action(schedules.skip_next, 2)
        self.assertEqual((skipped["revision"], self.raw()["generation"]), (3, 2))
        self.assertEqual(skipped, self.action(schedules.skip_next, 3))
        paused = self.action(schedules.pause, 3)
        self.assertTrue(paused["skip_next"])
        self.assertIsNone(paused["next_due"])
        self.assertEqual(paused, self.action(schedules.pause, 4))
        self.action(schedules.resume, 4, 1)
        self.assertEqual(self.raw()["next_due"], anchor + 8 * 3600)
        self.assertEqual(self.raw()["through_utc"], self.when)
        self.when = anchor - 100
        self.action(schedules.pause, 5)
        self.action(schedules.resume, 6, 1)
        self.assertEqual((self.raw()["anchor"], self.raw()["next_due"]),
                         (anchor, anchor + 8 * 3600))
        first = self.attempt(due_utc=anchor)
        last = self.attempt(due_utc=anchor + 1)
        shown = schedules.show(self.conn, "alpha", "weekly")["schedule"]
        self.assertEqual(shown["last_attempt"]["id"], last)
        self.assertEqual(set(shown["last_attempt"]), ATTEMPT_FIELDS)
        self.assertEqual(schedules.remove(self.conn, "alpha", "weekly", 7), {"schedule": None})
        with self.assertRaises(KeyError):
            self.action(schedules.skip_next, 8)
        with self.assertRaisesRegex(skills.Conflict, "This schedule changed"):
            self.set_rule(EVENT)
        self.assertEqual(skills.show(self.conn, "alpha", "weekly")["job"]["schedule_revision"], 8)
        page = schedules.history(self.conn, "alpha", "weekly", limit=1)
        self.assertEqual(page["next_before"], last)
        page = schedules.history(self.conn, "alpha", "weekly", before=last, limit=1)
        self.assertEqual((page["attempts"][0]["id"], page["next_before"]), (first, None))
        new = self.set_rule(EVENT, 8)
        self.assertEqual((new["revision"], new["state"], new["skip_next"]), (9, "paused", False))
        self.assertEqual(new["last_attempt"]["id"], last)

    def test_missing_zone_keeps_active_calendar_cursor(self):
        self.set_rule({"kind": "daily", "time": "10:00", "zone": "UTC"})
        first = self.action(schedules.resume, 1, 1)
        self.assertEqual(first["next_due"], unix("2026-10-04T10:00"))
        prev = dict(self.raw())
        with mock.patch.object(schedules, "ZoneInfo") as zone:
            zone.no_cache.side_effect = ZoneInfoNotFoundError
            out = schedules.show(self.conn, "alpha", "weekly")["schedule"]
        self.assertEqual((out["state"], out["next_due"]), ("active", None))
        self.assertEqual(dict(self.raw()), prev)

    def test_builtin_upgrade_review_copy_and_soft_delete(self):
        key = "sort-triage"
        slug = "builtin-" + key
        folder = Path(self.path).parent
        template = folder / (key + ".json")
        version_one = {"version": 1, "title": "Preset", "instructions": "Read tasks.",
                       "budget_cents": None}
        template.write_text(json.dumps(version_one), encoding="utf-8")
        with mock.patch.object(skills, "PRESET_DIR", folder):
            saved = schedules.set_rule(self.conn, "alpha", slug,
                                       {"revision": 0, "job_revision": 0, "rule": INTERVAL})
            job = skills.show(self.conn, "alpha", slug)["job"]
            self.assertEqual(saved["schedule"]["job_id"], job["id"])
            self.assertEqual(job["revision"], 1)
            with self.assertRaisesRegex(skills.Invalid, "Set a spend limit"):
                schedules.resume(self.conn, "alpha", slug, {"revision": 1, "job_revision": 1})
            # An untouched packaged recipe upgraded after approval, as seen by a tick.
            with db.write_tx(self.conn):
                self.conn.execute("UPDATE skill_schedules SET state = 'active',"
                                  " approved_job_revision = 1, through_utc = 0 WHERE job_id = ?",
                                  (job["id"],))
            template.write_text(json.dumps(dict(version_one, version=2, title="Updated")),
                                encoding="utf-8")
            upgraded = skills.show(self.conn, "alpha", slug)["job"]
            self.assertEqual((upgraded["revision"], upgraded["schedule"]["state"]), (2, "review"))
            copy = skills.copy(self.conn, "alpha", slug, {"slug": "clone"}, writer=text_mask.USER)
            self.assertIsNone(copy["job"]["schedule"])
            self.assertEqual(copy["job"]["schedule_revision"], 0)
            deleted = skills.delete(self.conn, "alpha", slug, 2)["job"]
            self.assertIsNone(deleted["schedule"])
            self.assertEqual(deleted["schedule_revision"], 2)
            self.assertEqual(skills.delete(self.conn, "alpha", slug, 3)["job"], deleted)

    def test_failed_edit_retains_failure_time_and_resume_clears_it(self):
        self.set_rule()
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_schedules SET state='failed', failures=3, failed_at=?",
                              (self.when,))
        self.assertEqual(self.action(schedules.pause, 1)["state"], "failed")
        out = self.set_rule(EVENT, 1)
        self.assertEqual((out["state"], out["failures"], self.raw()["failed_at"]),
                         ("failed", 0, self.when))
        self.action(schedules.skip_next, 2)
        out = self.action(schedules.resume, 3, 1)
        self.assertEqual((out["state"], out["skip_next"], self.raw()["failed_at"]),
                         ("active", True, None))

    def test_global_pause_moves_active_clock_and_event_cursors_on_resume(self):
        add_costed_job(self.conn, "beta")
        self.set_rule()
        self.set_rule(EVENT, project="beta")
        self.action(schedules.resume, 1, 1)
        self.action(schedules.resume, 1, 1, project="beta")
        self.action(schedules.skip_next, 2)
        self.assertTrue(schedules.pause_all(self.conn, {"revision": 1})["scheduler"]["paused"])
        self.assertEqual(schedules.pause_all(self.conn, {"revision": 2})["scheduler"]["revision"], 2)
        with self.assertRaisesRegex(skills.Conflict, "This schedule changed"):
            schedules.resume_all(self.conn, {"revision": 1})
        self.when += 9 * 3600
        eid = db.log_event(self.conn, "beta", "sprint_close", None, {"sprint": "S3"})
        out = schedules.resume_all(self.conn, {"revision": 2})["scheduler"]
        self.assertEqual((out["paused"], out["revision"]), (False, 3))
        self.assertEqual((self.raw()["through_utc"], self.raw()["revision"], self.raw()["skip_next"]),
                         (self.when, 3, 1))
        beta = skills.show(self.conn, "beta", "weekly")["job"]
        self.assertEqual(schedules.schedule_row(self.conn, beta["id"])["through_event"], eid)
        changes = self.conn.execute(
            "SELECT project, task_id, data FROM events WHERE kind = 'skill_schedule_change'"
            " AND json_extract(data, '$.job_id') IS NULL ORDER BY id").fetchall()
        self.assertEqual([r["project"] for r in changes], ["alpha", "beta", "alpha", "beta"])
        self.assertTrue(all(r["task_id"] is None for r in changes))
        self.assertEqual(json.loads(changes[-1]["data"]),
                         {"job_id": None, "revision": 3, "attempt": None, "outcome": None})

    def test_status_keeps_ledger_day_after_backward_clock_and_reports_missing_check(self):
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_scheduler SET budget_day='2026-10-05',"
                              " timer_state='active', backend='launchd', activated_at=?",
                              (self.when - 181,))
        out = schedules.scheduler_status(self.conn)["scheduler"]
        self.assertEqual(set(out), STATUS_FIELDS)
        self.assertEqual((out["budget_day"], out["reset_at"], out["timer_error"]),
                         ("2026-10-05", unix("2026-10-06T00:00"), schedules.MISSED_CHECK))
        before = self.conn.total_changes
        schedules.scheduler_status(self.conn, unix("2026-10-07T01:00"))
        self.assertEqual(self.conn.total_changes, before)

    def test_deletes_retain_current_day_spend_and_refuse_open_runs(self):
        self.set_rule()
        today = datetime.now(timezone.utc).date().isoformat()
        self.when = unix(today)
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_scheduler SET budget_day = ?", (today,))
        open_run = self.add_run("waiting")
        self.attempt(outcome="claimed", reason=None, run_id=open_run,
                     budget_day="2000-01-01", reserved_cents=100)
        finished = self.add_run()
        self.attempt(outcome="claimed", reason=None, run_id=finished,
                     budget_day=today, reserved_cents=100, charged_cents=70)
        cascaded = self.add_run()
        self.attempt(outcome="claimed", reason=None, run_id=cascaded,
                     budget_day=today, reserved_cents=100, charged_cents=33)
        old_run = self.add_run()
        self.attempt(outcome="claimed", reason=None, run_id=old_run,
                     budget_day="2000-01-01", reserved_cents=100, charged_cents=100)
        out = schedules.scheduler_status(self.conn)["scheduler"]
        self.assertEqual((out["charged_cents"], out["reserved_cents"]), (103, 100))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "open run"), db.write_tx(self.conn):
            self.conn.execute("DELETE FROM projects WHERE name = 'alpha'")
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET state = 'failed' WHERE id = ?", (open_run,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "reservation"), db.write_tx(self.conn):
            self.conn.execute("DELETE FROM skill_runs WHERE id = ?", (open_run,))
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_schedule_attempts SET charged_cents = 0 WHERE run_id = ?",
                              (open_run,))
            self.conn.execute("DELETE FROM skill_runs WHERE id = ?", (finished,))
            self.conn.execute("DELETE FROM projects WHERE name = 'alpha'")
        out = schedules.scheduler_status(self.conn)["scheduler"]
        self.assertEqual((out["charged_cents"], out["reserved_cents"]), (103, 0))
        self.assertEqual([tuple(r) for r in self.conn.execute(
            "SELECT * FROM skill_schedule_deleted_spend")], [(today, 103)])
        for table in ("skill_jobs", "skill_runs", "skill_schedules", "skill_schedule_attempts"):
            self.assertEqual(self.conn.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)

        tomorrow = (datetime.fromtimestamp(self.when, timezone.utc) + timedelta(days=1)).date()
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_scheduler SET budget_day = ?", (tomorrow.isoformat(),))
        self.assertEqual(self.conn.execute("SELECT * FROM skill_schedule_deleted_spend").fetchall(), [])

    def test_run_view_reads_only_the_public_trigger_snapshot(self):
        run_id = self.add_run()
        row = skill_results.get_row(self.conn, "alpha", run_id)
        self.assertIsNone(skill_results.public(self.conn, row)["schedule_trigger"])
        trigger = dict(attempt=1, source="event", due_utc=None, event_id=4,
                       event={"kind": "sprint_close", "sprint": "S3"})
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET snapshot_json = ? WHERE id = ?",
                              (skills.encode({"schedule_trigger": dict(trigger, private="x")}),
                               run_id))
        row = skill_results.get_row(self.conn, "alpha", run_id)
        self.assertEqual(skill_results.public(self.conn, row)["schedule_trigger"], trigger)

    def test_project_rename_keeps_schedule_and_attempt_ids(self):
        schedule = self.set_rule()
        attempt = self.attempt()
        project_rename.rename_rows(self.conn, "alpha", "renamed")
        self.assertEqual(schedules.show(self.conn, "renamed", "weekly")["schedule"]["job_id"],
                         schedule["job_id"])
        self.assertEqual(schedules.history(self.conn, "renamed", "weekly")["attempts"][0]["id"],
                         attempt)
        with self.assertRaises(KeyError):
            schedules.show(self.conn, "alpha", "weekly")


class ScheduleMigrationTest(unittest.TestCase):
    def test_v23_jobs_runs_and_events_upgrade_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "pm.db")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:23]):
                old = db.connect(path)
                db.upsert_project(old, "alpha")
                with db.write_tx(old):
                    skills._insert(old, "alpha", "weekly", dict(skills.DEFAULTS,
                                   title="Weekly review", instructions="Read tasks."))
                    old.execute("INSERT INTO skill_runs (project,job_id,job_revision,snapshot_json,"
                                " state,started,updated) VALUES ('alpha',1,1,'{}','waiting',?,?)",
                                (db.now(), db.now()))
                    old.execute("INSERT INTO events (ts,project,kind,data)"
                                " VALUES (?, 'alpha', 'triage_add', 'invalid JSON')", (db.now(),))
                before = [migration_rows.take(old, table, order="rowid")
                          for table in ("projects", "skill_jobs", "skill_runs", "events")]
                old.close()
            conn = db.connect(path)
            self.addCleanup(conn.close)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
            for snap in before:
                self.assertEqual(migration_rows.now(conn, snap), snap.rows)
            self.assertEqual(schedules.show(conn, "alpha", "weekly"), {"schedule": None})
            self.assertEqual(conn.execute("SELECT count(*) FROM skill_scheduler").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])


class ScheduleCliTest(test_cli.CLITestCase):
    def setUp(self):
        super().setUp()
        from tests.test_hosts import clean_env
        from pmtool import hosts
        environ = clean_env({hosts.ENABLE_ENV: "0"}, active=False)
        for key in hosts.SKILL_MARKERS:
            environ.pop(key, None)
        patcher = mock.patch.dict(os.environ, environ, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "alpha")
        self.job = add_costed_job(self.conn)
        self.args = ("-p", "alpha", "skill", "schedule")
        self.rulefile = Path(self.tmp) / "rule.json"
        self.rulefile.write_text(json.dumps(INTERVAL), encoding="utf-8")

    def test_cli_text_json_and_global_commands(self):
        self.assertEqual(self.ok(*self.args, "show", "weekly").strip(), "No schedule")
        self.assertEqual(self.ok(*self.args, "set", "weekly", "--revision", "0",
                                 "--job-revision", "1", "--file", str(self.rulefile)).strip(),
                         "Schedule saved")
        rc, out, err = self.run_pm(*self.args, "resume", "weekly", "--revision", "1",
                                   "--job-revision", "1")
        self.assertEqual((rc, out.strip(), err.strip()), (0, "Schedule resumed", schedules.ACCESS))
        self.assertEqual(self.ok(*self.args, "skip-next", "weekly", "--revision", "2").strip(),
                         "Next run will be skipped")
        self.assertEqual(self.ok(*self.args, "pause", "weekly", "--revision", "3").strip(),
                         "Schedule paused")
        shown = self.j(*self.args, "show", "weekly")["schedule"]
        self.assertEqual((shown["state"], shown["skip_next"]), ("paused", True))
        self.assertEqual(self.ok(*self.args, "remove", "weekly", "--revision", "4").strip(),
                         "Schedule removed")
        self.assertEqual(self.ok(*self.args, "history", "weekly").strip(),
                         "No schedule attempts yet.")
        prefix = ("skill", "schedule")
        self.assertEqual(self.j(*prefix, "status")["scheduler"]["daily_cap_cents"], 500)
        self.assertEqual(self.ok(*prefix, "pause-all", "--revision", "1").strip(),
                         "All schedules paused")
        self.assertEqual(self.ok(*prefix, "resume-all", "--revision", "2").strip(),
                         "All schedules resumed")
        self.assertEqual(self.ok(*prefix, "limit", "250", "--revision", "3").strip(),
                         "Daily schedule limit saved")

    def test_stdin_and_rule_file_boundaries(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "pm"), "--json", *self.args, "set",
             "weekly", "--revision", "0", "--job-revision", "1", "--file", "-"],
            input=json.dumps(EVENT), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["schedule"]["rule"], EVENT)
        for contents in (b" " * 2049, b"\xff", b"{broken"):
            self.rulefile.write_bytes(contents)
            out, _ = self.pm_fail("--json", *self.args, "set", "weekly",
                                  "--revision", "1", "--job-revision", "1",
                                  "--file", str(self.rulefile))
            self.assertEqual(json.loads(out)["field"], "file")
        self.assertEqual(self.j(*self.args, "show", "weekly")["schedule"]["revision"], 1)

    def test_pm_worker_lead_and_assistant_can_read_but_cannot_mutate(self):
        from tests.test_hosts import ACTORS
        for role in ("pm", "worker", "lead", "assistant"):
            with self.subTest(role=role), mock.patch.dict(os.environ, ACTORS[role]):
                for suffix in (
                    ("set", "weekly", "--revision", "0", "--job-revision", "1",
                     "--file", str(self.rulefile)),
                    ("resume", "weekly", "--revision", "1", "--job-revision", "1"),
                    ("pause", "weekly", "--revision", "1"),
                    ("skip-next", "weekly", "--revision", "1"),
                    ("run-now", "weekly", "--revision", "1", "--job-revision", "1"),
                    ("remove", "weekly", "--revision", "1"),
                    ("pause-all", "--revision", "1"), ("resume-all", "--revision", "1"),
                    ("limit", "1", "--revision", "1"), ("tick",),
                ):
                    _, err = self.pm_fail(*self.args, *suffix)
                    self.assertIn("Only you can change saved jobs.", err)
                self.assertEqual(self.j(*self.args, "show", "weekly"), {"schedule": None})
                self.assertEqual(self.j(*self.args, "history", "weekly")["attempts"], [])
                self.assertEqual(self.j(*self.args, "status")["scheduler"]["revision"], 1)

    def test_authenticated_saved_job_uses_its_command_gate(self):
        token = "a" * 64
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with db.write_tx(self.conn):
            run_id = self.conn.execute(
                "INSERT INTO skill_runs(project,job_id,job_revision,snapshot_json,"
                " state,started,updated,runtime_json) VALUES ('alpha',?,1,?, 'running',?,?,?)",
                (self.job["id"], skills.encode({"commands": ["skill done"]}),
                 db.now(), db.now(), skills.encode({"token_hash": token_hash}))).lastrowid
        with mock.patch.dict(os.environ, {"PM_AGENT": "1", "PM_SKILL_RUN": str(run_id),
                                          "PM_SKILL_SEGMENT": "1", "PM_SKILL_TOKEN": token}):
            for suffix in (("show", "weekly"), ("status",),
                           ("set", "weekly", "--revision", "0", "--job-revision", "1",
                            "--file", str(self.rulefile)),
                           ("resume", "weekly", "--revision", "1", "--job-revision", "1"),
                           ("run-now", "weekly", "--revision", "1", "--job-revision", "1"),
                           ("tick",)):
                rc, out, _ = self.run_pm("skill", "schedule", *suffix)
                self.assertEqual(rc, 2, out)
                self.assertEqual(json.loads(out), {"error": "This saved job does not allow skill schedule."})
        self.assertEqual(self.j(*self.args, "show", "weekly"), {"schedule": None})


class ScheduleRoutesTest(test_server.ServerTestCase):
    def setUp(self):
        super().setUp()
        with db.connect(self.dbfile) as conn:
            add_costed_job(conn)
        conn.close()

    def put(self, path, body, expected=200):
        response, data = self.request("PUT", path, body)
        self.assertEqual(response.status, expected, data)
        return json.loads(data)

    def test_definition_status_and_history_match_cli(self):
        def terminal(*suffix, project=True):
            flags = ["-p", "alpha"] if project else []
            result = subprocess.run(
                [sys.executable, str(ROOT / "bin" / "pm"), "--json", *flags,
                 "skill", "schedule", *suffix], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(self.get(URL), {"schedule": None})
        saved = self.put(URL, {"revision": 0, "job_revision": 1, "rule": INTERVAL})
        self.assertEqual(saved, terminal("show", "weekly"))
        active = self.post(URL + "/resume", {"revision": 1, "job_revision": 1})
        self.assertEqual(active, terminal("show", "weekly"))
        self.assertEqual(active["schedule"], self.get(JOB_URL)["job"]["schedule"])
        self.assertEqual(self.get(URL + "/history"), terminal("history", "weekly"))
        self.assertEqual(self.get(STATUS), terminal("status", project=False))
        paused = self.post(STATUS + "/pause", {"revision": 1})
        self.assertEqual(paused, terminal("status", project=False))
        self.assertEqual(self.error("POST", URL + "/run-now", 409,
                                    body={"revision": 2, "job_revision": 1}),
                         schedules.ALL_PAUSED)
        self.assertEqual(self.get(URL), active)
        self.assertEqual(self.post(STATUS + "/resume", {"revision": 2}),
                         terminal("status", project=False))

    def test_refusals_no_changes_and_page_checks(self):
        body = {"revision": 0, "job_revision": 1, "rule": INTERVAL}
        self.error("PUT", URL, 403, body=body, headers={test_server.server.TOKEN_HEADER: None})
        self.error("PUT", URL, 403, body=body, headers={"Origin": "http://evil.example"})
        for path in (URL.replace("alpha", "beta"), URL.replace("alpha", "other")):
            self.error("PUT", path, 404, body=body)
        self.error("POST", URL + "/skip-next", 404, body={"revision": 0})
        error = self.put(URL, dict(body, rule=dict(INTERVAL, hours=True)), 400)
        self.assertEqual(set(error), {"error", "field"})
        self.assertEqual(error["field"], "hours")
        self.put(URL, body)
        self.assertEqual(self.error("POST", URL + "/pause", 409, body={"revision": 0}),
                         schedules.STALE)
        skipped = self.post(URL + "/skip-next", {"revision": 1})
        paused = self.post(URL + "/pause", {"revision": 2})
        self.assertEqual(skipped, paused)
        self.post(STATUS + "/pause", {"revision": 1})
        self.post(STATUS + "/resume", {"revision": 2})
        response, data = self.request("DELETE", URL + "?revision=2")
        self.assertEqual((response.status, json.loads(data)), (200, {"schedule": None}))
        self.assertEqual(self.get(JOB_URL)["job"]["schedule_revision"], 3)
        self.assertEqual(self.get(URL + "/history"), {"attempts": [], "next_before": None})


class ScheduleLanTest(test_lan.LanCase):
    def test_logged_in_device_reads_but_cannot_write(self):
        cookie = self.cookie()
        token = self.page_token(cookie)
        url = URL.replace("alpha", test_lan.SECRET_PROJECT).replace("weekly", "builtin-sort-triage")
        for path in (url, url + "/history", STATUS):
            self.assertEqual(self.request("GET", path)[0].status, 401)
            self.assertEqual(self.request("GET", path, cookie=cookie)[0].status, 200)
        for method, path in (
            ("PUT", url), ("DELETE", url + "?revision=1"),
            ("POST", url + "/pause"), ("POST", url + "/resume"),
            ("POST", url + "/skip-next"), ("POST", url + "/run-now"),
            ("POST", STATUS + "/pause"), ("POST", STATUS + "/resume"),
        ):
            response, data = self.request(method, path, body={} if method != "DELETE" else None,
                                          cookie=cookie, headers={"X-PM-Token": token})
            self.assertEqual((response.status, json.loads(data)),
                             (403, {"error": NETWORK_REFUSAL}))


    def test_source_runs_are_hidden_from_schedule_reads_on_network(self):
        project = test_lan.SECRET_PROJECT
        with db.connect(self.dbfile) as conn:
            job = add_costed_job(conn, project)
            schedules.set_rule(conn, project, job["slug"],
                               dict(revision=0, job_revision=1, rule=INTERVAL))
            stamp = db.now()
            with db.write_tx(conn):
                def attempt(sources):
                    run_id = conn.execute(
                        "INSERT INTO skill_runs (project,job_id,job_revision,snapshot_json,"
                        " state,started,updated,ended) VALUES (?,?,1,?,'succeeded',?,?,?)",
                        (project, job["id"], skills.encode({"sources": sources}),
                         stamp, stamp, stamp)).lastrowid
                    attempt_id = conn.execute(
                        "INSERT INTO skill_schedule_attempts (job_id,schedule_revision,"
                        " schedule_generation,source,observed,outcome,run_id,budget_day,"
                        " reserved_cents,charged_cents)"
                        " VALUES (?,1,1,'now',0,'claimed',?,'2026-10-03',1,1)",
                        (job["id"], run_id)).lastrowid
                    return attempt_id, run_id

                ordinary, ordinary_run = attempt([])
                hidden, _ = attempt([{"id": 1}])
                skipped = conn.execute(
                    "INSERT INTO skill_schedule_attempts (job_id,schedule_revision,"
                    " schedule_generation,source,observed,outcome,reason)"
                    " VALUES (?,1,1,'clock',0,'skipped','user_skip')",
                    (job["id"],)).lastrowid
                newest, private_run = attempt([{"id": 1}])
        conn.close()

        cookie = self.cookie()
        base = f"/api/skills/{project}"
        job_url = base + "/jobs/weekly"
        schedule_url = job_url + "/schedule"

        def get(path, *, local=False, status=200):
            response, data = self.request("GET", path, cookie=None if local else cookie,
                                          port=self.srv.server_port if local else None)
            self.assertEqual(response.status, status, data)
            return json.loads(data)

        self.assertEqual(get(f"{base}/runs/{private_run}", status=404),
                         {"error": "Unknown saved job run."})
        self.assertEqual(get(f"{base}/runs/{private_run}", local=True)["run"]["id"],
                         private_run)
        history_url = schedule_url + "/history"
        local_history = get(history_url, local=True)
        self.assertEqual([a["id"] for a in local_history["attempts"]],
                         [newest, skipped, hidden, ordinary])
        self.assertEqual(local_history["attempts"][0]["run_id"], private_run)

        first = get(history_url + "?limit=1")
        with self.subTest(read="history first page"):
            self.assertEqual(first, {"attempts": [local_history["attempts"][1]],
                                     "next_before": skipped})
        second = get(f"{history_url}?limit=1&before={skipped}")
        with self.subTest(read="history second page"):
            self.assertEqual(second, {"attempts": [local_history["attempts"][-1]],
                                      "next_before": None})
            self.assertEqual(second["attempts"][0]["run_id"], ordinary_run)

        self.assertEqual(get(schedule_url, local=True)["schedule"]["last_attempt"]["id"],
                         newest)
        for path in (schedule_url, job_url, base):
            with self.subTest(read=path):
                data = get(path)
                if path == job_url:
                    data = data["job"]
                elif path == base:
                    data = next(j for j in data["jobs"] if j["slug"] == "weekly")
                self.assertEqual(data["schedule"]["last_attempt"],
                                 local_history["attempts"][1])
