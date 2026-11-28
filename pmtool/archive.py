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
        last = last_done(conn, name, [t["id"] for t in done])
        for t in done:
            ts = last[t["id"]] if t["id"] in last else t.get("updated")
            if _archived_at(ts, days, now):
                out.add(t["id"])
    return out


def last_done(conn, project, task_ids):
    """``{task id: ts}`` of each task's last ``status`` event into done
    (what :func:`done_time` takes from :func:`db.status_history`), in one
    query that leaves the event data to SQLite instead of decoding every
    status event of the tasks in Python. Data that isn't valid JSON, or
    isn't an object, has no ``to``, as in ``status_history``."""
    if not task_ids:
        return {}
    return {r[0]: r[2] for r in conn.execute(
        "SELECT task_id, MAX(id), ts FROM events WHERE project = ? AND"
        " kind = 'status' AND task_id " + db.IN_IDS + " AND CASE WHEN"
        " json_valid(data) THEN json_extract(data, '$.to') END = 'done'"
        " GROUP BY task_id", (project, db.id_list(task_ids)))}


# What archived_rows reads of each done task: enough to tell whether it is
# archived, to filter it like the full list (sprint, squad, labels) and to
# fingerprint it (signature, with relations.decorate_many).
_LIGHT = ("id", "project", "parent", "slug", "status", "updated", "rank",
          "sprint", "squad", "labels")


def archived_rows(conn, project=None, status=None, now=None):
    """The archived tasks of ``project`` (every project when None), as
    light dicts (the columns in :data:`_LIGHT`, ``labels`` decoded), in
    two or three queries: their deps, sub-tasks and relations are not
    read. ``status``: a ``list_tasks`` status filter (only ``done`` tasks
    can be archived)."""
    if status is not None and status != "done":
        return []
    sql = "SELECT %s FROM tasks WHERE status = 'done'" % ", ".join(_LIGHT)
    args = ()
    if project is not None:
        sql += " AND project = ?"
        args = (project,)
    cur = conn.cursor()
    cur.row_factory = None  # plain tuples: much cheaper than sqlite3.Row
    rows = [dict(zip(_LIGHT, r)) for r in cur.execute(sql, args)]
    ids = archived_ids(conn, rows, now)
    out = [r for r in rows if r["id"] in ids]
    decoded = {}
    for r in out:
        raw = r["labels"]
        if raw not in decoded:
            decoded[raw] = db._load_labels(raw)
        r["labels"] = list(decoded[raw])
    return out


def unarchived(conn, project=None, status=None, labels=None, now=None):
    """``(tasks, archived)``: what ``select(list_tasks(...), "0")`` keeps,
    without building the archived tasks first (most done tasks of an old
    project are archived), and :func:`archived_rows`. ``tasks`` are full
    :func:`db.list_tasks` dicts with no ``archived`` key. One snapshot."""
    with db.read_tx(conn):
        arch = archived_rows(conn, project, status, now)
        tasks = db.list_tasks(conn, project, status, labels=labels,
                              exclude=[r["id"] for r in arch])
    if labels:
        arch = [r for r in arch if db.has_labels(r, labels)]
    return tasks, arch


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


# What can change in a task dict without changing its ``updated`` time:
# its rank, the comment count and what other tasks say about it (its own
# fields, deps included, move ``updated`` when they change).
_SIG_FIELDS = ("id", "updated", "rank", "sprint", "squad", "status",
               "comment_count", "duplicate_of", "duplicates", "related")


def signature(tasks):
    """A short fingerprint of ``tasks`` (the archived ones of a board's
    scope, marked and with ``comment_count``): ``"<count>:<crc32>"``. It
    changes when one is added, dropped or changed (every edit moves a
    task's ``updated``; the rest is in :data:`_SIG_FIELDS`, plus its
    sub-tasks). The board fetches the archived tasks again only when it
    changes (``/api/tasks?sig=1``, static/archive-cache.js)."""
    import zlib
    crc = 0
    for t in sorted(tasks, key=lambda t: t["id"]):
        key = [t.get(k) for k in _SIG_FIELDS]
        key.append([(c["slug"], c["title"], c["status"])
                    for c in t.get("children") or ()])
        crc = zlib.crc32(repr(key).encode("utf-8"), crc)
    return "%d:%08x" % (len(tasks), crc)


def describe(task, project, status_events, now=None):
    """``pm task show``'s ``{archived, done_at, archive_after_days}``."""
    return {"archived": is_archived(task, project, now, status_events),
            "done_at": done_time(task, status_events),
            "archive_after_days": period_days(project)}
