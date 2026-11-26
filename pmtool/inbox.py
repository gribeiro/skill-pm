"""Inbox state (tables ``inbox_state`` and ``inbox_seen``, migration v7).

The inbox's items themselves are computed by the inbox feature (from tasks
and events); this module only stores what the user did with them.

* ``inbox_state``: one row per ``(project, item_key)`` with ``read_at`` and
  ``snoozed_until`` (UTC timestamps or NULL). ``item_key`` is the feature's
  stable id for an item, 1..200 characters with no whitespace, e.g.
  ``task:<slug>:review`` or ``event:1234``. A key that starts with
  ``task:<slug>`` (then ``:`` or the end) is linked to that task (it must
  exist) and is deleted with it by ``pm task drop``. A row whose read and
  snooze are both cleared is deleted.
* ``inbox_seen``: per project, ``last_seen`` (timestamp) and
  ``last_event_id``: "everything up to here has been seen".

Events: ``inbox_read`` / ``inbox_unread`` / ``inbox_snooze`` ``{key,
until}`` (task items logged on the task) and ``inbox_seen``
``{last_event_id}``. Standard library only.
"""

import re

from pmtool import db
from pmtool.storage import check_timestamp, require_project, require_task

_KEY_RE = re.compile(r"^[^\s\x00-\x1f\x7f]{1,200}$")
_TASK_KEY_RE = re.compile(r"^task:([^:]+)(?::|$)")


def check_item_key(key):
    """``key`` if it is 1..200 non-whitespace, non-control characters,
    else ValueError."""
    if not isinstance(key, str) or not _KEY_RE.match(key):
        raise ValueError("invalid inbox item key %r: 1-200 characters, no "
                         "spaces" % (key,))
    return key


def _task_of(conn, project, key):
    m = _TASK_KEY_RE.match(key)
    if not m:
        return None
    return require_task(conn, project, m.group(1))["id"]


def get_item(conn, project, item_key):
    """``{item_key, task_id, read_at, snoozed_until, updated}`` or None."""
    row = conn.execute("SELECT item_key, task_id, read_at, snoozed_until,"
                       " updated FROM inbox_state WHERE project = ? AND"
                       " item_key = ?", (project, item_key)).fetchone()
    return dict(row) if row is not None else None


def inbox_state(conn, project):
    """All stored state of ``project``: ``{project, last_seen,
    last_event_id, items: {item_key: {task_id, read_at, snoozed_until,
    updated}}}`` (``last_seen`` None and ``last_event_id`` 0 if never
    set)."""
    require_project(conn, project)
    seen = conn.execute("SELECT last_seen, last_event_id FROM inbox_seen"
                        " WHERE project = ?", (project,)).fetchone()
    items = {}
    for r in conn.execute("SELECT item_key, task_id, read_at, snoozed_until,"
                          " updated FROM inbox_state WHERE project = ?"
                          " ORDER BY item_key", (project,)).fetchall():
        d = dict(r)
        items[d.pop("item_key")] = d
    return {"project": project,
            "last_seen": seen["last_seen"] if seen else None,
            "last_event_id": seen["last_event_id"] if seen else 0,
            "items": items}


def _write(conn, project, item_key, kind, data, **cols):
    """Upsert ``cols`` (read_at / snoozed_until) on an item and log."""
    check_item_key(item_key)
    require_project(conn, project)
    tid = _task_of(conn, project, item_key)
    current = get_item(conn, project, item_key) or {
        "read_at": None, "snoozed_until": None}
    new = {"read_at": current["read_at"],
           "snoozed_until": current["snoozed_until"]}
    new.update(cols)
    if all(new[k] == current[k] for k in new):
        return get_item(conn, project, item_key)
    with conn:
        if new["read_at"] is None and new["snoozed_until"] is None:
            conn.execute("DELETE FROM inbox_state WHERE project = ? AND"
                         " item_key = ?", (project, item_key))
        else:
            conn.execute(
                "INSERT INTO inbox_state (project, item_key, task_id,"
                " read_at, snoozed_until, updated) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (project, item_key) DO UPDATE SET"
                " task_id = excluded.task_id, read_at = excluded.read_at,"
                " snoozed_until = excluded.snoozed_until,"
                " updated = excluded.updated",
                (project, item_key, tid, new["read_at"],
                 new["snoozed_until"], db.now()))
        db._log(conn, project, kind, tid, dict(data, key=item_key))
    return get_item(conn, project, item_key)


def mark_read(conn, project, item_key, read=True):
    """Mark an item read (``read_at`` = now) or unread (``read=False``).
    Returns the item's state (None once nothing is stored). Already in
    that state: no-op."""
    current = get_item(conn, project, item_key)
    if read:
        if current and current["read_at"]:
            return current
        return _write(conn, project, item_key, "inbox_read", {},
                      read_at=db.now())
    return _write(conn, project, item_key, "inbox_unread", {},
                  read_at=None)


def snooze(conn, project, item_key, until):
    """Hide an item until ``until`` (a ``YYYY-MM-DDTHH:MM:SSZ`` timestamp);
    ``None`` un-snoozes. Returns the item's state."""
    if until is not None:
        check_timestamp("snoozed_until", until)
    return _write(conn, project, item_key, "inbox_snooze", {"until": until},
                  snoozed_until=until)


def clear_item(conn, project, item_key):
    """Forget an item's state (read and snooze); True if any was stored."""
    if get_item(conn, project, item_key) is None:
        return False
    _write(conn, project, item_key, "inbox_clear", {},
           read_at=None, snoozed_until=None)
    return True


def set_last_seen(conn, project, event_id=None):
    """Record that the inbox was seen up to ``event_id`` (default: the
    newest event of the project). Returns ``{last_seen, last_event_id}``."""
    require_project(conn, project)
    if event_id is None:
        event_id = db.latest_event_id(conn, project) or 0
    if isinstance(event_id, bool) or not isinstance(event_id, int) \
            or event_id < 0:
        raise ValueError("event_id must be a non-negative integer, got %r"
                         % (event_id,))
    ts = db.now()
    with conn:
        conn.execute(
            "INSERT INTO inbox_seen (project, last_seen, last_event_id)"
            " VALUES (?, ?, ?) ON CONFLICT (project) DO UPDATE SET"
            " last_seen = excluded.last_seen,"
            " last_event_id = excluded.last_event_id",
            (project, ts, event_id))
        db._log(conn, project, "inbox_seen", None,
                {"last_event_id": event_id})
    return {"last_seen": ts, "last_event_id": event_id}
