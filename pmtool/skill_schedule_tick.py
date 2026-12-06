"""The scheduled-run engine: the tick, its one durable claim per job, and
Run now (docs/spikes/skill-schedules.md, sections 3 to 6).

A tick is one short process (the operating system's timer, or the user's
``pm skill schedule tick``). Its steps, in order:

1. take a private non-blocking file lock under PM_HOME (another tick that
   holds it means this one does nothing);
2. write the heartbeat (``last_tick``; no revision, no event);
3. settle open saved job runs that ended and the reservations of runs that
   already ended (reads never start anything);
4. stop there while all schedules are paused or the timer is disarmed
   (stopped or error);
5. scan active schedules in job order after ``scan_after``, wrapping once,
   at most 100 rules, 20 due candidates or 45 seconds: for each, find the
   newest due occurrence (clock) or newest eligible event; run the
   preflight (sources, model, price, prerequisites, folders and runner)
   outside the write lock, only for a candidate that could start;
6. decide inside one ``db.write_tx`` after revalidating everything: a
   changed or paused schedule does nothing; otherwise record one attempt
   (skipped, busy, daily_limit, preflight_failed, or claimed with its run
   and reservation) and advance the rule's cursor in the same transaction.
   A full worker pool or a locked database leaves the work pending;
7. hand each committed claim to the Skill board's detached wrapper.

Several missed occurrences make one claim (the cursor moves to the newest
one); two ticks, or a tick and a manual run, are serialized by the write
lock and the run engine's one-open-run index, and the second finds the
cursor moved or the job busy. A crash before commit consumes nothing; a
crash after commit consumes the occurrence and the run settles as
``launch_lost``. The tick never raises: its result says what it did.
"""

import fcntl
import json
import os
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfoNotFoundError

from pmtool import db, skill_runtime, skills
from pmtool import skill_schedule_budget as budget
from pmtool import skill_schedules as schedules

TICK_SECONDS = 45
SCAN_LIMIT = 100
DUE_LIMIT = 20
EVENT_SCAN = 20         # newest matching events examined per rule and tick
LOCK_NAME = "schedule-tick.lock"
ARMED_TIMER = ("absent", "active")  # stopped, starting or error: disarmed
SPRINT_NAME_MAX = 200
monotonic = time.monotonic  # the tick's work deadline (tests replace it)


class _Pending(Exception):
    """Leave this candidate for the next tick, consuming nothing."""


# ---------------------------------------------------------------- entry

def tick(conn, when=None, hint=None):
    """Run one tick (module docstring). Returns ``{locked, paused,
    disarmed, scanned, due, claimed: [run ids], attempts: [attempt ids],
    pending, error, refusals: [{attempt, error}]}``. Refusals carry source
    preflight messages. The top-level ``error`` is a code, never raised."""
    started = monotonic()
    out = {"locked": False, "paused": False, "disarmed": False, "scanned": 0,
           "due": 0, "claimed": [], "attempts": [], "pending": 0, "error": None,
           "refusals": []}
    try:
        lock = _lock()
    except OSError:
        out["error"] = "lock_unavailable"
        return out
    if lock is None:
        out["locked"] = True
        return out
    try:
        _tick(conn, schedules.now() if when is None else when, started, hint, out)
    except sqlite3.OperationalError:
        out["error"] = "database_busy"
    except Exception as e:  # noqa: BLE001 - a tick never raises
        out["error"] = type(e).__name__
    finally:
        os.close(lock)
    return out


def _lock():
    """A held private advisory lock (fd), None when another tick holds it.
    Released when the fd closes or the process ends."""
    from pmtool import paths
    folder = os.path.join(paths.state_dir(), "skills")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(folder, LOCK_NAME),
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def _tick(conn, when, started, hint, out):
    deadline = started + TICK_SECONDS
    with db.write_tx(conn):
        conn.execute("UPDATE skill_scheduler SET last_tick = ? WHERE id = 1", (when,))
    _reconcile(conn, when)
    gate = conn.execute("SELECT paused, timer_state, scan_after FROM skill_scheduler"
                        " WHERE id = 1").fetchone()
    if gate["paused"]:
        out["paused"] = True
        return
    if gate["timer_state"] not in ARMED_TIMER:
        out["disarmed"] = True
        return
    rows = _active(conn, when)
    after = gate["scan_after"]
    ordered = [r for r in rows if r["job_id"] > after] + \
        [r for r in rows if r["job_id"] <= after]
    last = None
    for row in ordered:
        if out["scanned"] >= SCAN_LIMIT or out["due"] >= DUE_LIMIT or \
                monotonic() >= deadline:
            break
        out["scanned"] += 1
        try:
            examined = _examine(conn, row, when, deadline, hint, out)
        except sqlite3.OperationalError:
            out["pending"] += 1
            break  # contention: the rest waits for the next tick
        if not examined:
            break
        last = row["job_id"]
    if last is not None and last != after:
        with db.write_tx(conn):
            conn.execute("UPDATE skill_scheduler SET scan_after = ? WHERE id = 1", (last,))


def _reconcile(conn, when):
    """Settle ended runs (only projects with an open run are read) and
    reservations whose run already ended."""
    projects = [r[0] for r in conn.execute(
        "SELECT DISTINCT project FROM skill_runs WHERE state IN " + skills.OPEN_SQL)]
    for project in projects:
        try:
            skill_runtime.reconcile(conn, project)
        except Exception:  # noqa: BLE001 - the next tick tries again
            pass
    budget.reconcile(conn, when)


def _active(conn, when):
    """Active schedules of live jobs that may be due: interval rules use
    their cached next_due; calendar and event rules are checked each
    tick."""
    return conn.execute(
        "SELECT s.*, j.project, j.slug FROM skill_schedules s JOIN skill_jobs j"
        " ON j.id = s.job_id WHERE s.state = 'active' AND j.deleted IS NULL AND"
        " (json_extract(s.rule_json, '$.kind') <> 'interval' OR s.next_due IS NULL"
        " OR s.next_due <= ?) ORDER BY s.job_id", (when,)).fetchall()


# ---------------------------------------------------------------- candidates

def _clock_candidate(row, rule, when):
    if row["through_utc"] is None:
        return None
    try:
        latest, future = schedules.clock_window(rule, row["through_utc"], when,
                                                row["anchor"])
    except (ZoneInfoNotFoundError, OSError, ValueError, KeyError):
        # No known occurrence: a preflight failure with no due key.
        return {"source": "clock", "due_utc": None, "event_id": None,
                "event": None, "zone_missing": True, "cursor": None}
    if latest is None:
        return None
    cursor = {"through_utc": latest}
    if rule["kind"] == "interval":
        cursor["next_due"] = future
    return {"source": "clock", "due_utc": latest, "event_id": None, "event": None,
            "zone_missing": False, "cursor": cursor}


def _event_trigger(kind, raw):
    """The stored trigger of a matching event, or None when malformed."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if kind == "sprint_close":
        name = data.get("sprint")
        if not isinstance(name, str) or not name.strip() or \
                len(name) > SPRINT_NAME_MAX or \
                any(ord(c) < 32 or ord(c) == 127 for c in name):
            return None
        return {"kind": "sprint_close", "sprint": name}
    item = data.get("item")
    if type(item) is not int or item < 1:
        return None
    return {"kind": "triage_add", "item": item}


def event_high_water(conn, project):
    return conn.execute("SELECT coalesce(max(id), 0) FROM events WHERE project = ?",
                        (project,)).fetchone()[0]


def _event_candidate(conn, row, rule):
    """The newest eligible matching event above the cursor, up to this
    tick's high-water mark. Events carrying ``skill_run`` (every write of a
    saved job run, its nested writes included) never trigger a schedule:
    no job triggers itself or another job through pm. An empty or
    malformed window advances the cursor."""
    high = event_high_water(conn, row["project"])
    if high <= row["through_event"]:
        return None
    found = conn.execute(
        "SELECT id, data FROM events WHERE project = ? AND kind = ? AND id > ?"
        " AND id <= ? AND CASE WHEN json_valid(data) THEN"
        " json_type(data, '$.skill_run') IS NULL END ORDER BY id DESC LIMIT ?",
        (row["project"], rule["event"], row["through_event"], high,
         EVENT_SCAN)).fetchall()
    for event in found:
        trigger = _event_trigger(rule["event"], event["data"])
        if trigger is not None:
            return {"source": "event", "due_utc": None, "event_id": event["id"],
                    "event": trigger, "zone_missing": False,
                    "cursor": {"through_event": high}}
    with db.write_tx(conn):
        conn.execute("UPDATE skill_schedules SET through_event = ? WHERE job_id = ?"
                     " AND state = 'active' AND generation = ? AND through_event < ?",
                     (high, row["job_id"], row["generation"], high))
    return None


# ---------------------------------------------------------------- preflight

class _Ready:
    def __init__(self, job, choice, root, env):
        self.job, self.choice, self.root, self.env = job, choice, root, env


def preflight(conn, project, job, deadline=None, hint=None):
    """A :class:`_Ready` start, a fixed reason code, or a source refusal.
    Raises :class:`_Pending` when there is no time left for the login check."""
    from pmtool import agent_guard, codex_preflight
    try:
        skill_runtime._check_sources(job)
        choice = skill_runtime.resolve_model(conn, job["model"])
        if job.get("source_ids"):
            skill_runtime.check_source_profile(choice)
    except (skills.Invalid, skills.Conflict) as refusal:
        return refusal
    if choice is None:
        return "model_unavailable"
    if job["budget_cents"] is None or not choice["priced"]:
        return "price_unavailable"
    try:
        skill_runtime.prerequisites(conn, project, (job.get("builtin") or {}).get("key"))
    except skills.Invalid:
        return "prerequisite_missing"
    root = skill_runtime.project_root(conn, project, hint)
    try:
        skill_runtime.check_folders(root, job)
    except skills.Invalid:
        return "folders_unavailable"
    env = skill_runtime.child_env()
    if job.get("source_ids"):
        return _Ready(job, choice, root, env)
    try:
        exe = agent_guard.which(skill_runtime._runner_name(choice["runner"]),
                                skill_runtime._runner_var(choice["runner"]))
    except agent_guard.Refused:
        return "agent_guard"
    if exe is None:
        return "runner_unavailable"
    if choice["runner"] == "codex":
        timeout = codex_preflight.LOGIN_TIMEOUT
        if deadline is not None:
            left = deadline - monotonic()
            if left < 1:
                raise _Pending()
            timeout = min(timeout, left)
        if not codex_preflight.login_status(exe, env, timeout)["logged_in"]:
            return "login_required"
    return _Ready(job, choice, root, env)


# ---------------------------------------------------------------- decide

def _examine(conn, row, when, deadline, hint, out):
    """One active rule: False when the tick ran out of time before it was
    fully examined (scan_after stays before it)."""
    try:
        job = skills._lookup(conn, row["project"], row["slug"])[1]
    except (KeyError, ValueError):
        return True
    if job["deleted"] or job["revision"] != row["approved_job_revision"]:
        return True  # an edited job never runs on its old approval
    rule = json.loads(row["rule_json"])
    if rule["kind"] == "event":
        cand = _event_candidate(conn, row, rule)
    else:
        cand = _clock_candidate(row, rule, when)
    if cand is None:
        return True
    out["due"] += 1
    ready = None
    if not cand["zone_missing"] and not row["skip_next"] and \
            not skills.has_open_run(conn, row["project"], row["job_id"]):
        try:
            ready = preflight(conn, row["project"], job, deadline, hint)
        except _Pending:
            out["pending"] += 1
            return False
    claimed = _decide(conn, row, cand, ready, when, out)
    if claimed is not None:
        run_id, snap, rt, env = claimed
        skill_runtime._launch(conn, row["project"], run_id, 1, rt["nonce"], snap, rt, env)
    return True


def _unchanged(cur, row):
    return cur is not None and cur["state"] == "active" and all(
        cur[k] == row[k] for k in ("revision", "generation", "approved_job_revision",
                                   "through_utc", "through_event", "skip_next"))


def _decide(conn, row, cand, ready, when, out):
    """Inside the write lock: revalidate, then record exactly one outcome
    for the candidate with its cursor, or nothing. Returns the claimed
    ``(run_id, snapshot, runtime, env)`` to launch after commit."""
    project = row["project"]
    with db.write_tx(conn):
        gate = conn.execute("SELECT paused, timer_state FROM skill_scheduler"
                            " WHERE id = 1").fetchone()
        cur = schedules.schedule_row(conn, row["job_id"])
        if gate["paused"] or gate["timer_state"] not in ARMED_TIMER or \
                not _unchanged(cur, row):
            return None
        job = skills._lookup(conn, project, row["slug"])[1]
        if job["deleted"] or job["revision"] != cur["approved_job_revision"]:
            return None
        if cand["zone_missing"]:
            _record(conn, cur, job, cand, "preflight_failed", "zone_unavailable", when, out)
            return None
        if cur["skip_next"]:
            _record(conn, cur, job, cand, "skipped", "user_skip", when, out)
            conn.execute("UPDATE skill_schedules SET skip_next = 0 WHERE job_id = ?",
                         (cur["job_id"],))
            return None
        if skills.has_open_run(conn, project, cur["job_id"]):
            _record(conn, cur, job, cand, "busy", "open_run", when, out)
            return None
        if job["budget_cents"] is None:
            _record(conn, cur, job, cand, "preflight_failed", "price_unavailable", when, out)
            return None
        fits, day = budget.admit(conn, when, job["budget_cents"])
        if not fits:
            _record(conn, cur, job, cand, "daily_limit", "daily_limit", when, out)
            return None
        if isinstance(ready, str):
            _record(conn, cur, job, cand, "preflight_failed", ready, when, out)
            return None
        try:
            if isinstance(ready, (skills.Invalid, skills.Conflict)):
                raise ready
            skill_runtime._check_sources(job)
        except (skills.Invalid, skills.Conflict) as refusal:
            attempt = _record(conn, cur, job, cand, "preflight_failed",
                              "prerequisite_missing", when, out)
            out["refusals"].append({"attempt": attempt, "error": str(refusal)})
            return None
        if ready is None or any(ready.job[f] != job[f] for f in skills.EDITABLE_FIELDS):
            out["pending"] += 1  # it changed since the preflight: next tick
            return None
        if skill_runtime.model_slots_full(conn, project, ready.choice["name"]):
            out["pending"] += 1  # a full worker pool: no outcome, no cursor
            return None
        try:
            stored = skills.materialize(conn, project, row["slug"], job["revision"])
        except skills.Conflict:
            return None
        run_id, snap, rt = _claim(conn, cur, stored, ready, cand, day, when, out)
        return run_id, snap, rt, ready.env


def _record(conn, cur, job, cand, outcome, reason, when, out,
            run_id=None, day=None, reserved=0):
    """One attempt, its cursor, its event, and the failure streak."""
    attempt = conn.execute(
        "INSERT INTO skill_schedule_attempts (job_id, schedule_revision,"
        " schedule_generation, source, due_utc, event_id, trigger_json, observed,"
        " outcome, reason, run_id, budget_day, reserved_cents) VALUES"
        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (cur["job_id"], cur["revision"], cur["generation"], cand["source"],
         cand["due_utc"], cand["event_id"], skills.encode(cand["event"] or {}),
         when, outcome, None if outcome == "claimed" else reason, run_id, day,
         reserved)).lastrowid
    cursor = cand["cursor"] or {}
    if cursor:
        conn.execute("UPDATE skill_schedules SET %s WHERE job_id = ?" %
                     ", ".join(k + " = ?" for k in cursor),
                     (*cursor.values(), cur["job_id"]))
    _log_attempt(conn, job["project"], cur["job_id"], cur["revision"], attempt, outcome)
    if outcome == "preflight_failed" and cand["source"] != "now":
        budget.streak(conn, {"job_id": cur["job_id"],
                             "schedule_generation": cur["generation"]},
                      cur["approved_job_revision"], True, when)
    if out is not None:
        out["attempts"].append(attempt)
    return attempt


def _log_attempt(conn, project, job_id, revision, attempt, outcome):
    db.log_event(conn, project, "skill_schedule_attempt", None,
                 dict(job_id=job_id, revision=revision, attempt=attempt,
                      outcome=outcome))


def _claim(conn, cur, stored, ready, cand, day, when, out):
    """Insert the starting run first, then the attempt that reserves its
    spend, then attach the attempt to the run's snapshot: all in the
    caller's transaction."""
    trigger = {"attempt": None, "source": cand["source"], "due_utc": cand["due_utc"],
               "event_id": cand["event_id"], "event": cand["event"]}
    run_id, snap, rt = skill_runtime.insert_run(
        conn, stored["project"], stored, ready.choice, ready.root, trigger=trigger)
    attempt = _record(conn, cur, stored, cand, "claimed", None, when, out,
                      run_id=run_id, day=day, reserved=stored["budget_cents"])
    snap["schedule_trigger"]["attempt"] = attempt
    conn.execute("UPDATE skill_runs SET snapshot_json = ? WHERE id = ?",
                 (skills.encode(snap), run_id))
    if out is not None:
        out["claimed"].append(run_id)
    return run_id, snap, rt


# ---------------------------------------------------------------- Run now

def run_now(conn, project, slug, revision, job_revision, hint=None):
    """Start one scheduled run of the acknowledged job revision now,
    inside the scheduled allowance and the normal worker pool, bypassing
    the cadence and the skip flag (no cursor or streak change). Refusals
    (busy, slots, allowance, pause, preflight) change nothing; success
    increments the schedule revision in the claim transaction."""
    _, job, _, row = schedules._load_change(conn, project, slug, revision, job_revision)
    _check_now(conn)
    skill_runtime._check_sources(job)
    choice = skill_runtime.resolve_model(conn, job["model"])
    if job.get("source_ids"):
        skill_runtime.check_source_profile(choice)
    schedules.validate_spend(conn, job)
    skill_runtime.reconcile(conn, project)  # ended runs free their slots
    if skills.has_open_run(conn, project, job["id"]):
        raise skills.Conflict(skills.OPEN_JOB)
    skill_runtime._check_choice(job, choice)
    key = (job.get("builtin") or {}).get("key")
    skill_runtime.prerequisites(conn, project, key)
    root = skill_runtime.project_root(conn, project, hint)
    skill_runtime.check_folders(root, job)
    env = skill_runtime.child_env()
    if not job.get("source_ids"):
        skill_runtime.preflight_runner(choice, env)
    when = schedules.now()
    with db.write_tx(conn):
        _, current, _, row = schedules._load_change(conn, project, slug, revision,
                                                    job_revision)
        _check_now(conn)
        schedules.validate_spend(conn, current)
        if skills.has_open_run(conn, project, current["id"]):
            raise skills.Conflict(skills.OPEN_JOB)
        stored = skills.materialize(conn, project, slug, job_revision)
        if any(stored[f] != job[f] for f in skills.EDITABLE_FIELDS):
            raise skills.Conflict(skills.STALE)
        skill_runtime._check_sources(stored)
        fits, day = budget.admit(conn, when, stored["budget_cents"])
        if not fits:
            raise skills.Conflict(schedules.DAILY_LIMIT)
        if skill_runtime.model_slots_full(conn, project, choice["name"]):
            raise skills.Conflict(skill_runtime.SLOT_FULL)
        skill_runtime.prerequisites(conn, project, key)
        cand = {"source": "now", "due_utc": None, "event_id": None, "event": None,
                "zone_missing": False, "cursor": None}
        ready = _Ready(stored, choice, root, env)
        run_id, snap, rt = _claim(conn, row, stored, ready, cand, day, when, None)
        new = row["revision"] + 1
        conn.execute("UPDATE skill_schedules SET revision = ?, updated = ? WHERE job_id = ?",
                     (new, when, row["job_id"]))
        schedules.log_change(conn, project, row["job_id"], new)
    skill_runtime._launch(conn, project, run_id, 1, rt["nonce"], snap, rt, env)
    from pmtool import skill_results
    return {"run": skill_results.public(conn, skill_runtime._row(conn, run_id))}


def _check_now(conn):
    if conn.execute("SELECT paused FROM skill_scheduler WHERE id = 1").fetchone()[0]:
        raise skills.Conflict(schedules.ALL_PAUSED)


# ---------------------------------------------------------------- brief

def trigger_text(trigger):
    """The brief's sentence for what started a scheduled run."""
    event = trigger.get("event") or {}
    if event.get("kind") == "sprint_close":
        from pmtool import sprint_text
        return "This job was triggered when sprint %s closed." % sprint_text.named(
            str(event.get("sprint")), quoted=False)
    if event.get("kind") == "triage_add":
        return "This job was triggered when triage item #%s arrived." % event.get("item")
    if trigger.get("source") == "now":
        return "This job was started with Run now."
    due = trigger.get("due_utc")
    if isinstance(due, int):
        return "This job was started by its schedule, due at %s." % datetime.fromtimestamp(
            due, schedules.UTC).strftime("%Y-%m-%d %H:%M UTC")
    return "This job was started by its schedule."


def summary_text(out):
    """``pm skill schedule tick``'s summary and source refusals."""
    if out["error"]:
        return "Schedule check stopped (%s)" % out["error"]
    if out["locked"]:
        return "Another schedule check is running"
    if out["paused"]:
        return "All schedules paused"
    if out["disarmed"]:
        return "Scheduler stopped"
    summary = "Checked schedules: %d due, %d started" % (out["due"], len(out["claimed"]))
    return "\n".join([summary, *(refusal["error"] for refusal in out["refusals"])])
