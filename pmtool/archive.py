"""Auto-archive: old done tasks drop out of the way, nothing is deleted.

A task is *archived* when its status is ``done`` and its done time is
older than its project's ``archive_after_days`` (default 14; 0 = never).
It is computed, never stored: reopening a task (any move out of done)
un-archives it, and changing the period re-sorts every task at once.

The done time is the time of the task's last ``status`` event into
``done`` (the end of ``pm stats``' cycle time, from
:func:`pmtool.db.status_history`), else the task's ``updated`` time (tasks
imported or backfilled as done have no such event).

One rule for the CLI (``pm status``, ``pm task list``, ``pm task show``)
and the board's API (``/api/tasks``), so they agree. History is not
affected: sprint retros, ``pm stats``, the burn-up and QA's delivered list
count every done task. Standard library only.
"""

from datetime import datetime, timedelta, timezone

from pmtool import db

DEFAULT_DAYS = 14
# /api/tasks?archived= and the CLI's modes.
MODES = ("0", "1", "only")


def period_days(project):
    """The project's period in days (0 = never). ``project``: its row (a
    dict with ``archive_after_days``), or None for the default."""
    if project is None:
        return DEFAULT_DAYS
    v = project.get("archive_after_days") if hasattr(project, "get") \
        else project["archive_after_days"]
    return DEFAULT_DAYS if v is None else int(v)


def done_time(task, status_events=()):
    """When ``task`` last moved to done (``YYYY-MM-DDTHH:MM:SSZ``), else its
    ``updated`` time; None when it is not done. ``status_events``: the
    task's ``[(ts, to), ...]`` oldest first (:func:`db.status_history`)."""
    if task["status"] != "done":
        return None
    ends = [ts for ts, to in status_events if to == "done"]
    return ends[-1] if ends else task.get("updated")


def _now(now):
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, str):
        return db._parse_now_ts(now)
    return now


def _archived_at(done_ts, days, now):
    if not done_ts or days <= 0:
        return False
    t = db._parse_now_ts(done_ts)
    return t is not None and now - t > timedelta(days=days)


def is_archived(task, project, now=None, status_events=None, conn=None):
    """Whether ``task`` is archived under ``project`` (its row) at ``now``
    (a datetime, a ``db.now()`` string or None for now). Pass the task's
    ``status_events``, or ``conn`` to read them."""
    if task["status"] != "done":
        return False
    if status_events is None:
        status_events = (db.status_history(conn, task_ids=[task["id"]])
                         .get(task["id"], []) if conn is not None else [])
    return _archived_at(done_time(task, status_events), period_days(project),
                        _now(now))


def archived_ids(conn, tasks, now=None):
    """The ids of the archived tasks among ``tasks`` (any projects): reads
    each project's row and its done tasks' status events once."""
    now = _now(now)
    by_project = {}
    for t in tasks:
        if t["status"] == "done":
            by_project.setdefault(t["project"], []).append(t)
    out = set()
    for name, done in by_project.items():
        days = period_days(db.get_project(conn, name))
        if days <= 0:
            continue
        events = db.status_history(conn, project=name,
                                   task_ids=[t["id"] for t in done])
        for t in done:
            if _archived_at(done_time(t, events.get(t["id"], [])), days, now):
                out.add(t["id"])
    return out


def mark(conn, tasks, now=None):
    """Set ``archived`` (bool) on each of ``tasks``; returns them."""
    ids = archived_ids(conn, tasks, now)
    for t in tasks:
        t["archived"] = t["id"] in ids
    return tasks


def select(conn, tasks, mode="0", now=None):
    """``(kept, archived_count)``: ``tasks`` filtered by ``mode``: ``"0"``
    leaves archived ones out (and sets no ``archived`` key), ``"1"`` keeps
    everything and ``"only"`` only archived ones (both marked, see
    :func:`mark`). ``archived_count`` is
    the number of archived tasks among ``tasks`` whatever the mode."""
    if mode not in MODES:
        raise ValueError("archived must be one of %s, got %r"
                         % (", ".join(MODES), mode))
    mark(conn, tasks, now)
    n = sum(1 for t in tasks if t["archived"])
    if mode == "1":
        return tasks, n
    if mode == "only":
        return [t for t in tasks if t["archived"]], n
    # Only non-archived ones are left: ``archived`` would always be false.
    kept = [t for t in tasks if not t["archived"]]
    for t in kept:
        del t["archived"]
    return kept, n


def describe(task, project, status_events, now=None):
    """``pm task show``'s ``{archived, done_at, archive_after_days}``."""
    return {"archived": is_archived(task, project, now, status_events),
            "done_at": done_time(task, status_events),
            "archive_after_days": period_days(project)}
