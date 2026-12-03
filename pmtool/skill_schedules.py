"""Saved-job schedule rules, cursors, history and shared scheduler settings."""

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pmtool import db, skills

RULE_BYTES = 2048
STALE = "This schedule changed. Reload it and try again."
NO_SPEND = "Set a spend limit and choose a model with a known cost."
ALL_PAUSED = "All schedules are paused."
DAILY_LIMIT = "Daily schedule limit reached."
MISSED_CHECK = "Scheduler has missed a check"
NO_SCHEDULE = "No schedule"
NO_HISTORY = "No schedule attempts yet."
ACCESS = ("pm checks the command list when the job uses pm, but the agent runs "
          "with your full file and network access and can ignore its folder "
          "rules or open the database directly.")
ZONE_UNAVAILABLE = "The schedule’s time zone is unavailable."
REVIEW = "Saved job changed. Review it and resume its schedule."
EVENT_LABELS = {"sprint_close": "When a sprint closes",
                "triage_add": "When a new triage item arrives"}
RULE_FIELDS = {"daily": ("time", "zone"), "weekly": ("weekday", "time", "zone"),
               "interval": ("hours",), "event": ("event",)}
ATTEMPT_FIELDS = ("id", "source", "due_utc", "event_id", "observed", "outcome",
                  "reason", "run_id", "budget_day", "reserved_cents", "charged_cents")
SCHEDULER_FIELDS = ("revision", "paused", "timer_state", "backend", "last_tick",
                    "timer_error", "daily_cap_cents")
UTC = timezone.utc
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)


def now():
    return int(time.time())


def _keys(body, fields, field="body"):
    if not isinstance(body, dict):
        raise skills.Invalid(field, "Use a JSON object.")
    if body.keys() - set(fields):
        raise skills.Invalid(field, "Unknown schedule field.")


def validate_rule(rule):
    if not isinstance(rule, dict):
        raise skills.Invalid("rule", "Use a JSON object.")
    kind = rule.get("kind")
    if not isinstance(kind, str) or kind not in RULE_FIELDS:
        raise skills.Invalid("kind", "Use daily, weekly, interval or event.")
    _keys(rule, ("kind", *RULE_FIELDS[kind]), "rule")
    if kind in ("daily", "weekly"):
        clock = rule.get("time")
        if not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
            raise skills.Invalid("time", "Use 24-hour HH:MM.")
        zone = rule.get("zone")
        if not isinstance(zone, str) or not zone or len(zone) > RULE_BYTES or (
                zone not in available_timezones()):
            raise skills.Invalid("zone", "Choose a named IANA time zone.")
        try:
            ZoneInfo.no_cache(zone)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            raise skills.Invalid("zone", "Choose a named IANA time zone.") from None
        skills._identifier("zone", zone)
        if kind == "weekly":
            skills._int("weekday", rule.get("weekday"), 1, 7)
    if kind == "interval":
        skills._int("hours", rule.get("hours"), 1, 168)
    if kind == "event":
        event = rule.get("event")
        if not isinstance(event, str) or event not in EVENT_LABELS:
            raise skills.Invalid("event", "Use sprint_close or triage_add.")
    return rule


def _resolve_local(local, zone):
    """First instant in a fold, or first valid local minute after a gap."""
    while True:
        candidates = [local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
                      for fold in (0, 1)]
        valid = [utc for utc in candidates
                 if utc.astimezone(zone).replace(tzinfo=None) == local]
        if valid:
            return int(min(valid).timestamp())
        local += MINUTE


def _calendar_near(rule, cutoff):
    """Resolve a fixed window around the cutoff, including shifted dates.

    A two-day margin covers the IANA offsets and whole-date jumps. Extend
    by one recurrence on each side to ensure a prior and a later instant.
    """
    zone = ZoneInfo.no_cache(rule["zone"])
    hour, minute = map(int, rule["time"].split(":"))
    center = datetime.fromtimestamp(cutoff, UTC).date()
    step = 7 if rule["kind"] == "weekly" else 1
    first = center - timedelta(days=2 + step)
    if step == 7:
        first += timedelta(days=(rule["weekday"] - first.isoweekday()) % 7)
    stop = center + timedelta(days=2 + step)
    while first <= stop:
        local = datetime(first.year, first.month, first.day, hour, minute)
        yield _resolve_local(local, zone)
        first += timedelta(days=step)


def next_occurrence(rule, through, anchor=None):
    """The first unconsumed instant, including overdue occurrences."""
    if rule["kind"] == "event":
        return None
    if rule["kind"] == "interval":
        stride = rule["hours"] * 3600
        return anchor + stride * max(1, (through - anchor) // stride + 1)
    return min(due for due in _calendar_near(rule, through) if due > through)


def clock_window(rule, through, cutoff, anchor=None):
    """Latest due in (through, cutoff] and first due beyond both bounds."""
    if rule["kind"] == "event":
        return None, None
    if cutoff <= through:
        return None, next_occurrence(rule, through, anchor)
    if rule["kind"] == "interval":
        future = next_occurrence(rule, cutoff, anchor)
        latest = future - rule["hours"] * 3600
        return (latest if latest > max(anchor, through) else None), future
    candidates = list(_calendar_near(rule, cutoff))
    latest = max((due for due in candidates if through < due <= cutoff), default=None)
    return latest, min(due for due in candidates if due > cutoff)


def schedule_row(conn, job_id):
    return conn.execute("SELECT * FROM skill_schedules WHERE job_id = ?",
                        (job_id,)).fetchone()


def public_attempt(row):
    event = json.loads(row["trigger_json"])
    return dict({field: row[field] for field in ATTEMPT_FIELDS}, event=event or None)


def job_fields(conn, job):
    row = schedule_row(conn, job["id"]) if job["id"] is not None else None
    schedule = None
    if row is not None and row["state"] != "removed" and not job["deleted"]:
        rule = json.loads(row["rule_json"])
        state = row["state"]
        due = None
        if state == "active":
            if row["approved_job_revision"] != job["revision"]:
                state = "review"
            elif rule["kind"] == "interval":
                due = row["next_due"]
            elif rule["kind"] != "event":
                try:
                    due = next_occurrence(rule, row["through_utc"])
                except (ZoneInfoNotFoundError, OSError, ValueError):
                    pass
        last = conn.execute("SELECT * FROM skill_schedule_attempts"
                            " WHERE job_id = ? ORDER BY id DESC LIMIT 1",
                            (row["job_id"],)).fetchone()
        schedule = dict(job_id=row["job_id"], revision=row["revision"], rule=rule,
                        state=state, approved_job_revision=row["approved_job_revision"],
                        skip_next=bool(row["skip_next"]), failures=row["failures"],
                        next_due=due, last_attempt=public_attempt(last) if last else None)
    return {"schedule": schedule, "schedule_revision": row["revision"] if row else 0}


def show(conn, project, slug):
    job = skills._lookup(conn, project, slug)[1]
    return {"schedule": job_fields(conn, job)["schedule"]}


def history(conn, project, slug, before=None, limit=20):
    skills._int("limit", limit, 1, 100)
    if before is not None:
        skills._int("before", before, 1, 2**63 - 1)
    job = skills._lookup(conn, project, slug)[1]
    query = "SELECT * FROM skill_schedule_attempts WHERE job_id = ?"
    args = [job["id"]]
    if before is not None:
        query += " AND id < ?"
        args.append(before)
    rows = conn.execute(query + " ORDER BY id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    return {"attempts": [public_attempt(row) for row in rows[:limit]],
            "next_before": rows[limit - 1]["id"] if len(rows) > limit else None}


def log_change(conn, project, job_id, revision):
    db.log_event(conn, project, "skill_schedule_change", None,
                 dict(job_id=job_id, revision=revision, attempt=None, outcome=None))


def _update(conn, job, row, when, *, change_generation=True, **fields):
    revision = row["revision"] + 1
    fields.update(revision=revision, updated=when)
    if change_generation:
        fields["generation"] = row["generation"] + 1
    conn.execute("UPDATE skill_schedules SET %s WHERE job_id = ?" %
                 ", ".join(key + " = ?" for key in fields),
                 (*fields.values(), job["id"]))
    log_change(conn, job["project"], job["id"], revision)


def _check_revision(row, revision):
    if revision != (row["revision"] if row else 0):
        raise skills.Conflict(STALE)


def _load_change(conn, project, slug, revision, job_revision, *, creating=False):
    stored, job, preset = skills._lookup(conn, project, slug)
    row = schedule_row(conn, job["id"])
    if not creating and (row is None or row["state"] == "removed"):
        if row is not None:
            _check_revision(row, revision)
        raise KeyError("No schedule.")
    _check_revision(row, revision)
    if job_revision is not None and job_revision != job["revision"]:
        raise skills.Conflict(skills.STALE)
    if job["deleted"]:
        raise skills.Conflict(skills.DELETED_JOB)
    return stored, job, preset, row


def validate_spend(conn, job):
    choice = skills._choice_map(conn).get(job["model"])
    if job["budget_cents"] is None or not choice or not choice["priced"]:
        raise skills.Invalid("budget_cents", NO_SPEND)


def _event_high_water(conn, project):
    return conn.execute("SELECT coalesce(max(id), 0) FROM events WHERE project = ?",
                        (project,)).fetchone()[0]


def _resume_cursors(conn, project, row, when, rule):
    if rule["kind"] == "event":
        return {"through_event": max(row["through_event"], _event_high_water(conn, project))}
    through = max(when, row["through_utc"]) if row["through_utc"] is not None else when
    fields = {"through_utc": through}
    if rule["kind"] == "interval":
        anchor = row["anchor"] if row["anchor"] is not None else when
        fields.update(anchor=anchor, next_due=next_occurrence(rule, through, anchor))
    return fields


def set_rule(conn, project, slug, body):
    _keys(body, ("revision", "job_revision", "rule"))
    revision = skills._int("revision", body.get("revision"), 0)
    job_revision = skills._int("job_revision", body.get("job_revision"), 0)
    with db.write_tx(conn):
        stored, job, preset, row = _load_change(
            conn, project, slug, revision, job_revision, creating=True)
        raw = skills.encode(validate_rule(body.get("rule")))
        when = now()
        if row is None:
            if stored is None:
                job = skills._materialize(conn, project, stored, job, preset,
                                          job_revision, False)
            conn.execute("INSERT INTO skill_schedules(job_id, rule_json, updated) VALUES (?, ?, ?)",
                         (job["id"], raw, when))
            log_change(conn, project, job["id"], 1)
        elif row["state"] == "removed" or raw != row["rule_json"]:
            failed = row["state"] == "failed"
            _update(conn, job, row, when, rule_json=raw,
                    state="failed" if failed else "paused", approved_job_revision=None,
                    skip_next=0, anchor=None, through_utc=None, next_due=None,
                    through_event=0, failures=0, failed_at=row["failed_at"] if failed else None)
        return {"schedule": job_fields(conn, job)["schedule"]}


def pause(conn, project, slug, body):
    _keys(body, ("revision",))
    revision = skills._int("revision", body.get("revision"), 0)
    with db.write_tx(conn):
        _, job, _, row = _load_change(conn, project, slug, revision, None)
        if row["state"] == "active":
            _update(conn, job, row, now(), state="paused")
        return {"schedule": job_fields(conn, job)["schedule"]}


def resume(conn, project, slug, body):
    _keys(body, ("revision", "job_revision"))
    revision = skills._int("revision", body.get("revision"), 0)
    job_revision = skills._int("job_revision", body.get("job_revision"), 0)
    with db.write_tx(conn):
        _, job, _, row = _load_change(conn, project, slug, revision, job_revision)
        validate_spend(conn, job)
        if row["state"] != "active" or row["approved_job_revision"] != job_revision:
            when = now()
            rule = json.loads(row["rule_json"])
            cursors = _resume_cursors(conn, project, row, when, rule)
            _update(conn, job, row, when, state="active", approved_job_revision=job_revision,
                    failures=0, failed_at=None, **cursors)
        return {"schedule": job_fields(conn, job)["schedule"]}


def skip_next(conn, project, slug, body):
    _keys(body, ("revision",))
    revision = skills._int("revision", body.get("revision"), 0)
    with db.write_tx(conn):
        _, job, _, row = _load_change(conn, project, slug, revision, None)
        if not row["skip_next"]:
            _update(conn, job, row, now(), change_generation=False, skip_next=1)
        return {"schedule": job_fields(conn, job)["schedule"]}


def _remove(conn, job, row):
    _update(conn, job, row, now(), state="removed", skip_next=0, failed_at=None,
            approved_job_revision=None, next_due=None)


def remove(conn, project, slug, revision):
    skills._int("revision", revision, 0)
    with db.write_tx(conn):
        _, job, _, row = _load_change(conn, project, slug, revision, None)
        _remove(conn, job, row)
        return {"schedule": None}


def source_changed(conn, source_id):
    """Invalidate the reviewed job revision and pending schedule claims."""
    jobs = conn.execute(
        "SELECT j.id, j.project FROM skill_jobs j JOIN skill_job_sources g"
        " ON g.job_id = j.id AND g.project = j.project"
        " WHERE g.source_id = ? AND j.deleted IS NULL", (source_id,)).fetchall()
    when = now()
    for job in jobs:
        conn.execute("UPDATE skill_jobs SET revision=revision+1, updated=? WHERE id=?",
                     (db.now(), job["id"]))
        row = schedule_row(conn, job["id"])
        if row is not None and row["state"] == "active":
            _update(conn, job, row, when, next_due=None)


def disable_deleted_job(conn, job):
    """Soft-deletion shares the definition's write transaction."""
    row = schedule_row(conn, job["id"])
    if row is not None and row["state"] != "removed":
        _remove(conn, job, row)


def scheduler_status(conn, when=None):
    """Return a read-only snapshot of the allowance and timer health."""
    when = now() if when is None else when
    wall_day = datetime.fromtimestamp(when, UTC).date().isoformat()
    row = conn.execute("""
        SELECT s.*, max(?, coalesce(s.budget_day, '')) AS effective_day,
            (SELECT coalesce(sum(a.charged_cents), 0) FROM skill_schedule_attempts a
             WHERE a.budget_day = max(?, coalesce(s.budget_day, ''))) +
            coalesce((SELECT d.charged_cents FROM skill_schedule_deleted_spend d
             WHERE d.day = max(?, coalesce(s.budget_day, ''))), 0) AS charged_cents,
            (SELECT coalesce(sum(a.reserved_cents), 0) FROM skill_schedule_attempts a
             WHERE a.outcome = 'claimed' AND a.charged_cents IS NULL) AS reserved_cents
        FROM skill_scheduler s WHERE s.id = 1
        """, (wall_day, wall_day, wall_day)).fetchone()
    day = row["effective_day"]
    reset = datetime.combine(date.fromisoformat(day) + DAY, datetime.min.time(), UTC)
    scheduler = {field: row[field] for field in SCHEDULER_FIELDS}
    last, activated = row["last_tick"], row["activated_at"]
    if row["timer_state"] == "active" and (
            when - last > 180 if last is not None
            else activated is not None and when - activated >= 180):
        scheduler["timer_error"] = MISSED_CHECK
    scheduler.update(paused=bool(row["paused"]), budget_day=day,
                     charged_cents=row["charged_cents"], reserved_cents=row["reserved_cents"],
                     reset_at=int(reset.timestamp()))
    return {"scheduler": scheduler}


def _change_scheduler(conn, revision, field, value):
    skills._int("revision", revision, 1)
    with db.write_tx(conn):
        row = conn.execute("SELECT * FROM skill_scheduler WHERE id = 1").fetchone()
        _check_revision(row, revision)
        when = now()
        if row[field] != value:
            conn.execute("UPDATE skill_scheduler SET %s = ?, revision = ? WHERE id = 1" % field,
                         (value, revision + 1))
            schedules = conn.execute(
                "SELECT s.*, j.project FROM skill_schedules s JOIN skill_jobs j"
                " ON j.id = s.job_id WHERE s.state <> 'removed' ORDER BY j.project, s.job_id"
            ).fetchall()
            if field == "paused" and not value:
                for schedule in schedules:
                    if schedule["state"] != "active":
                        continue
                    cursors = _resume_cursors(conn, schedule["project"], schedule, when,
                                              json.loads(schedule["rule_json"]))
                    conn.execute("UPDATE skill_schedules SET %s WHERE job_id = ?" %
                                 ", ".join(key + " = ?" for key in cursors),
                                 (*cursors.values(), schedule["job_id"]))
            for project in dict.fromkeys(s["project"] for s in schedules):
                log_change(conn, project, None, revision + 1)
        return scheduler_status(conn, when)


def pause_all(conn, body):
    _keys(body, ("revision",))
    return _change_scheduler(conn, body.get("revision"), "paused", True)


def resume_all(conn, body):
    _keys(body, ("revision",))
    return _change_scheduler(conn, body.get("revision"), "paused", False)


def limit(conn, revision, cents):
    skills._int("cents", cents, 1, 10000)
    return _change_scheduler(conn, revision, "daily_cap_cents", cents)


def run_now(conn, project, slug, body, *, hint=None):
    """Validate the request. The schedule run engine owns admission and launch."""
    _keys(body, ("revision", "job_revision"))
    revision = skills._int("revision", body.get("revision"), 0)
    job_revision = skills._int("job_revision", body.get("job_revision"), 0)
    with db.write_tx(conn):
        _, job, _, _ = _load_change(conn, project, slug, revision, job_revision)
        scheduler = scheduler_status(conn)["scheduler"]
        if scheduler["paused"]:
            raise skills.Conflict(ALL_PAUSED)
        from pmtool import skill_runtime
        skill_runtime._check_sources(job)
        if job.get("source_ids"):
            choice = skill_runtime.resolve_model(conn, job["model"])
            skill_runtime.check_source_profile(choice)
        validate_spend(conn, job)
        if skills.has_open_run(conn, project, job["id"]):
            raise skills.Conflict(skills.OPEN_JOB)
        if (scheduler["charged_cents"] + scheduler["reserved_cents"] +
                job["budget_cents"] > scheduler["daily_cap_cents"]):
            raise skills.Conflict(DAILY_LIMIT)
        raise skills.Conflict("Scheduled run launching is unavailable.")
