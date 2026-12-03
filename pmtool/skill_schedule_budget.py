"""The shared scheduled-run allowance, run settlement and the failure streak
(docs/spikes/skill-schedules.md, section 5).

Every function that writes runs inside the caller's ``db.write_tx``: the
admission check, the reservation and the run it pays for commit together,
and a run's charge, its released reservation and the streak commit with
the run's terminal state. All of it is idempotent: a second settlement of
the same run finds its charge already recorded and changes nothing.
"""

import json
import math
from datetime import datetime

from pmtool import db, skill_results as results, skills

FAILURE_LIMIT = 3
# Outcomes of a claimed automatic run that count toward the streak.
FAILED_STATES = ("failed", "timed_out", "budget_reached")
# Reasons that prove the model never started (it starts only after the
# wrapper claims the run): such a claim is charged nothing.
NEVER_RAN = ("launch_lost", "spawn_failed")
NEEDS_KEY = "skill-schedule:"
NEEDS_KIND = "skill_schedule"
NEEDS_HEADER = "Saved job schedule paused"
NEEDS_BODY = ("This schedule stopped after 3 failed attempts. Review the "
              "last attempt before resuming.")


def _utc():
    from pmtool import skill_schedules
    return skill_schedules.UTC


def wall_day(when):
    return datetime.fromtimestamp(when, _utc()).date().isoformat()


def effective_day(conn, when):
    """The later of the wall-clock UTC day and the stored high-water day:
    a clock set back never moves the ledger day backward."""
    stored = conn.execute("SELECT budget_day FROM skill_scheduler WHERE id = 1"
                          ).fetchone()[0]
    return max(wall_day(when), stored or "")


def committed(conn, day):
    """Cents counted against ``day``'s allowance: charges settled on that
    admission day, deleted projects' charges for it, and every outstanding
    reservation from any day."""
    return conn.execute("""
        SELECT (SELECT coalesce(sum(charged_cents), 0) FROM skill_schedule_attempts
                WHERE budget_day = ?)
             + coalesce((SELECT charged_cents FROM skill_schedule_deleted_spend
                         WHERE day = ?), 0)
             + (SELECT coalesce(sum(reserved_cents), 0) FROM skill_schedule_attempts
                WHERE outcome = 'claimed' AND charged_cents IS NULL)
        """, (day, day)).fetchone()[0]


def admit(conn, when, cents):
    """``(fits, day)``: whether a reservation of ``cents`` fits today's
    allowance. Persists the effective day (the ledger's high-water mark,
    no revision change). Call inside the claim's write transaction."""
    day = effective_day(conn, when)
    conn.execute("UPDATE skill_scheduler SET budget_day = ? WHERE id = 1 AND"
                 " (budget_day IS NULL OR budget_day < ?)", (day, day))
    cap = conn.execute("SELECT daily_cap_cents FROM skill_scheduler WHERE id = 1"
                       ).fetchone()[0]
    return committed(conn, day) + cents <= cap, day


def charge(run, reserved):
    """Cents to charge a claimed run that ended: zero with positive proof
    the model never ran; the rounded-up usage when it is complete; else at
    least the full reservation."""
    if run["segment"] == 1 and run["reason"] in NEVER_RAN:
        return 0
    usage = results.clean_usage(_load(run["usage_json"]))
    cost = usage["cost_usd"] if usage else None
    known = 0 if cost is None else int(math.ceil(round(cost * 100, 6)))
    if usage is None or usage["partial"] or cost is None:
        return max(reserved, known)
    return known


def _load(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None


def settle_run(conn, run_id, when=None):
    """Charge the attempt that reserved budget for run ``run_id`` once the
    run is terminal, release its reservation and update the schedule's
    failure streak. Idempotent; does nothing for a manual run or one still
    open. Call inside the transaction that ended the run."""
    from pmtool import skill_schedules
    run = conn.execute("SELECT * FROM skill_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None or run["state"] not in results.TERMINAL:
        return None
    attempt = conn.execute(
        "SELECT * FROM skill_schedule_attempts WHERE run_id = ? AND"
        " outcome = 'claimed' AND charged_cents IS NULL", (run_id,)).fetchone()
    if attempt is None:
        return None
    cents = charge(run, attempt["reserved_cents"])
    conn.execute("UPDATE skill_schedule_attempts SET charged_cents = ? WHERE id = ?"
                 " AND charged_cents IS NULL", (cents, attempt["id"]))
    if attempt["source"] != "now":
        when = skill_schedules.now() if when is None else when
        if run["state"] == "succeeded" or (run["state"] == "stopped" and
                                           run["reason"] == "user_stopped"):
            streak(conn, attempt, run["job_revision"], False, when)
        elif run["state"] in FAILED_STATES:
            streak(conn, attempt, run["job_revision"], True, when)
    return cents


def reconcile(conn, when=None):
    """Settle reservations whose run already ended (a settlement that
    happened before this code, or a crash between). Cheap: indexed on
    outstanding claims."""
    rows = conn.execute(
        "SELECT a.run_id FROM skill_schedule_attempts a JOIN skill_runs r"
        " ON r.id = a.run_id WHERE a.outcome = 'claimed' AND"
        " a.charged_cents IS NULL AND r.state IN (%s)" %
        ",".join("?" * len(results.TERMINAL)), results.TERMINAL).fetchall()
    for (run_id,) in rows:
        with db.write_tx(conn):
            settle_run(conn, run_id, when)
    return len(rows)


def streak(conn, attempt, approved, failed, when):
    """Count or reset an automatic failure for ``attempt``'s schedule, only
    when the schedule still has the generation and the job approval it had
    at claim time and the job is still at that revision: an old run cannot
    pause a newly edited schedule. The third failure pauses the schedule as
    failed (both revision and generation change) and shows it in Needs
    you."""
    from pmtool import skill_schedules
    row = skill_schedules.schedule_row(conn, attempt["job_id"])
    if row is None or row["state"] != "active" or \
            row["generation"] != attempt["schedule_generation"] or \
            row["approved_job_revision"] != approved:
        return None
    job = _job(conn, row["job_id"])
    if job is None or job["revision"] != approved or job["deleted"]:
        return None
    if not failed:
        if row["failures"]:
            conn.execute("UPDATE skill_schedules SET failures = 0 WHERE job_id = ?",
                         (row["job_id"],))
        return 0
    failures = min(row["failures"] + 1, FAILURE_LIMIT)
    if failures < FAILURE_LIMIT:
        conn.execute("UPDATE skill_schedules SET failures = ? WHERE job_id = ?",
                     (failures, row["job_id"]))
        return failures
    revision = row["revision"] + 1
    conn.execute(
        "UPDATE skill_schedules SET failures = ?, state = 'failed', failed_at = ?,"
        " revision = ?, generation = generation + 1, updated = ? WHERE job_id = ?",
        (failures, when, revision, when, row["job_id"]))
    skill_schedules.log_change(conn, job["project"], row["job_id"], revision)
    return failures


def _job(conn, job_id):
    """The job's effective public definition (a packaged recipe upgrade
    counts as a new revision), or None."""
    stored = conn.execute("SELECT project, slug FROM skill_jobs WHERE id = ?",
                          (job_id,)).fetchone()
    if stored is None:
        return None
    try:
        return skills._lookup(conn, stored["project"], stored["slug"])[1]
    except (KeyError, ValueError):
        return None


def needs_items(conn, project):
    """Needs you items for the project's schedules paused after repeated
    failures (key ``skill-schedule:JOB``), derived from their state: no
    answer, choice or dismissal. Resume or Remove clears one."""
    rows = conn.execute(
        "SELECT s.job_id, s.revision, s.failed_at, j.slug, j.title FROM"
        " skill_schedules s JOIN skill_jobs j ON j.id = s.job_id WHERE"
        " j.project = ? AND s.state = 'failed' AND j.deleted IS NULL"
        " ORDER BY s.failed_at, s.job_id", (project,)).fetchall()
    out = []
    for row in rows:
        since = None if row["failed_at"] is None else datetime.fromtimestamp(
            row["failed_at"], _utc()).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append({
            "key": NEEDS_KEY + str(row["job_id"]), "kind": NEEDS_KIND,
            "project": project, "task": None, "since": since,
            "job": row["slug"], "schedule_revision": row["revision"],
            "header": NEEDS_HEADER, "context": row["title"], "body": NEEDS_BODY,
            "href": "/skills?project=%s#schedule=%s" % (project, row["slug"]),
            # The shared Needs you shape: read-only, nothing to answer.
            "asker": {"who": "skill", "squad": None, "label": row["title"]},
            "question": NEEDS_BODY, "questions": [], "read_only": True,
            "command": "pm skill schedule history %s" % row["slug"],
            "images": []})
    return out
