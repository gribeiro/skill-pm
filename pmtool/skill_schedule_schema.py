"""Schema v25 for saved job schedules."""

SQL = """
CREATE TABLE IF NOT EXISTS skill_scheduler (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
    paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0, 1)),
    timer_state TEXT NOT NULL DEFAULT 'absent'
        CHECK(timer_state IN ('absent', 'starting', 'active', 'stopped', 'error')),
    backend TEXT CHECK(backend IN ('launchd', 'systemd')),
    tick_token_hash TEXT CHECK(length(tick_token_hash) = 64
        AND tick_token_hash NOT GLOB '*[^0-9a-f]*'),
    last_tick INTEGER,
    activated_at INTEGER,
    scan_after INTEGER NOT NULL DEFAULT 0,
    timer_error TEXT CHECK(timer_error IN
        ('manager_unavailable', 'config_conflict', 'activation_failed', 'removal_failed')),
    daily_cap_cents INTEGER NOT NULL DEFAULT 500 CHECK(daily_cap_cents BETWEEN 1 AND 10000),
    budget_day TEXT
);
INSERT OR IGNORE INTO skill_scheduler(id) VALUES (1);

CREATE TABLE IF NOT EXISTS skill_schedules (
    job_id INTEGER PRIMARY KEY REFERENCES skill_jobs(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
    approved_job_revision INTEGER CHECK(approved_job_revision > 0),
    generation INTEGER NOT NULL DEFAULT 1 CHECK(generation > 0),
    rule_json TEXT NOT NULL CHECK(json_valid(rule_json)),
    state TEXT NOT NULL DEFAULT 'paused' CHECK(state IN ('active', 'paused', 'failed', 'removed')),
    skip_next INTEGER NOT NULL DEFAULT 0 CHECK(skip_next IN (0, 1)),
    failures INTEGER NOT NULL DEFAULT 0 CHECK(failures BETWEEN 0 AND 3),
    failed_at INTEGER,
    anchor INTEGER,
    through_utc INTEGER,
    next_due INTEGER,
    through_event INTEGER NOT NULL DEFAULT 0,
    updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS skill_schedules_due ON skill_schedules(state, next_due, job_id);
CREATE INDEX IF NOT EXISTS skill_schedules_event ON skill_schedules(job_id)
    WHERE state = 'active' AND json_extract(rule_json, '$.kind') = 'event';
CREATE INDEX IF NOT EXISTS skill_schedules_calendar ON skill_schedules(job_id)
    WHERE state = 'active' AND json_extract(rule_json, '$.kind') IN ('daily', 'weekly');

CREATE TABLE IF NOT EXISTS skill_schedule_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES skill_jobs(id) ON DELETE CASCADE,
    schedule_revision INTEGER NOT NULL CHECK(schedule_revision > 0),
    schedule_generation INTEGER NOT NULL CHECK(schedule_generation > 0),
    source TEXT NOT NULL CHECK(source IN ('clock', 'event', 'now')),
    due_utc INTEGER,
    event_id INTEGER,
    trigger_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(trigger_json)),
    observed INTEGER NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('claimed', 'skipped', 'busy',
        'daily_limit', 'preflight_failed')),
    reason TEXT CHECK(reason IN ('user_skip', 'open_run', 'daily_limit', 'model_unavailable',
        'price_unavailable', 'runner_unavailable', 'login_required', 'folders_unavailable',
        'prerequisite_missing', 'zone_unavailable', 'agent_guard')),
    run_id INTEGER UNIQUE REFERENCES skill_runs(id) ON DELETE CASCADE,
    budget_day TEXT,
    reserved_cents INTEGER NOT NULL DEFAULT 0 CHECK(reserved_cents >= 0),
    charged_cents INTEGER CHECK(charged_cents >= 0),
    CHECK((outcome = 'claimed' AND run_id IS NOT NULL AND budget_day IS NOT NULL
           AND reserved_cents > 0 AND reason IS NULL)
       OR (outcome <> 'claimed' AND run_id IS NULL AND budget_day IS NULL
           AND reserved_cents = 0 AND reason IS NOT NULL AND charged_cents IS NULL))
);
CREATE INDEX IF NOT EXISTS skill_schedule_attempt_history
    ON skill_schedule_attempts(job_id, id DESC);
CREATE INDEX IF NOT EXISTS skill_schedule_attempt_budget
    ON skill_schedule_attempts(budget_day, charged_cents);
CREATE INDEX IF NOT EXISTS skill_schedule_attempt_reserved
    ON skill_schedule_attempts(id) WHERE outcome = 'claimed' AND charged_cents IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS skill_schedule_attempt_clock
    ON skill_schedule_attempts(job_id, schedule_revision, due_utc)
    WHERE source = 'clock' AND due_utc IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS skill_schedule_attempt_event
    ON skill_schedule_attempts(job_id, schedule_revision, event_id)
    WHERE source = 'event' AND event_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS skill_schedule_trigger_events ON events(project, kind, id DESC)
    WHERE kind IN ('sprint_close', 'triage_add')
      AND CASE WHEN json_valid(data) THEN json_type(data, '$.skill_run') IS NULL END;

CREATE TABLE IF NOT EXISTS skill_schedule_deleted_spend (
    day TEXT PRIMARY KEY NOT NULL,
    charged_cents INTEGER NOT NULL CHECK(charged_cents >= 0)
);

-- Cascading from either the job or the run reaches this trigger once.
CREATE TRIGGER IF NOT EXISTS skill_schedule_keep_spend
BEFORE DELETE ON skill_schedule_attempts
WHEN OLD.outcome = 'claimed'
BEGIN
    SELECT RAISE(ABORT, 'This saved job run still has a schedule reservation.')
        WHERE OLD.charged_cents IS NULL;
    INSERT INTO skill_schedule_deleted_spend(day, charged_cents)
        SELECT OLD.budget_day, OLD.charged_cents FROM skill_scheduler
        WHERE OLD.budget_day >= coalesce(budget_day, '')
        ON CONFLICT(day) DO UPDATE SET charged_cents = charged_cents + excluded.charged_cents;
END;

-- Prune only after the ledger advances, so a wall-clock jump cannot lose spend.
CREATE TRIGGER IF NOT EXISTS skill_schedule_prune_spend
AFTER UPDATE OF budget_day ON skill_scheduler
WHEN NEW.budget_day IS NOT NULL AND
    (OLD.budget_day IS NULL OR NEW.budget_day > OLD.budget_day)
BEGIN
    DELETE FROM skill_schedule_deleted_spend WHERE day < NEW.budget_day;
END;

-- A project deletion cascades through its jobs, including manual runs.
CREATE TRIGGER IF NOT EXISTS skill_schedule_keep_open_job
BEFORE DELETE ON skill_jobs
WHEN EXISTS (SELECT 1 FROM skill_runs WHERE job_id = OLD.id
             AND state IN ('starting', 'running', 'waiting', 'stopping'))
BEGIN
    SELECT RAISE(ABORT, 'This saved job already has an open run.');
END;

CREATE TRIGGER IF NOT EXISTS skill_schedule_keep_open_run
BEFORE DELETE ON skill_runs
WHEN OLD.state IN ('starting', 'running', 'waiting', 'stopping')
BEGIN
    SELECT RAISE(ABORT, 'This saved job already has an open run.');
END;
"""
