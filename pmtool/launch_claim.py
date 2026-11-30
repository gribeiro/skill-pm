"""Launch claims: one ``pm squad launch``/``resume`` or ``pm worker
launch`` at a time per squad or task, and one roadmap product owner run
per project (``pmtool.roadmap_run``).

A launch checks that nothing is running, spawns a process, then records
it (the squad's ``lead_pid``, the task's ``run_start``). A write lock
can't be held across the spawn, so two launches at once could both pass
the check and start two processes. Instead a launch writes a "starting"
claim in one :func:`db.write_tx` before it spawns anything: the claim is
written only if there is no fresh claim already and the caller's
``still_free`` check (run inside the same transaction: "no lead or run
was recorded since I looked") passes. The loser writes nothing, logs
nothing and gets a :class:`db.Conflict` naming the holder. The winner
releases the claim when it is done, whether it succeeded or failed.

A claim whose holder died between claiming and recording (killed, a
crash) would otherwise block the next launch: it is stale, and replaced,
once its process is gone (same host) or :data:`TTL_S` has passed.

Storage: a row of ``prefs`` (scope ``project``, key ``launch.<kind>.<name>``,
no migration), written and deleted with plain SQL and no event: a claim
lives for the length of one launch. ``pm prefs unset launch.squad.NAME``
clears a stuck one by hand. See docs/storage.md, "Making a claim atomic".
"""

import contextlib
import json
import os
import re
import time

from pmtool import db

PREFIX = "launch."
TTL_S = 120  # a launch takes seconds; a claim older than this is stale
KINDS = {"squad": "squad", "worker": "worker for task",
         "roadmap": "product owner run for project",
         "insights": "Insights analyst run for project",
         "insights-ask": "Insights analyst's answer for insight"}
_KEY_RE = re.compile(r"^[a-z0-9._-]{1,64}$")


def key(kind, name):
    """The prefs key of ``kind``'s (``squad``/``worker``) claim on
    ``name``; a name that doesn't fit a pref key is hashed."""
    import hashlib
    k = "%s%s.%s" % (PREFIX, kind, name)
    if _KEY_RE.match(k):
        return k
    return "%s%s.%s" % (PREFIX, kind,
                        hashlib.sha1(name.encode("utf-8")).hexdigest())


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError, OverflowError):
        return True  # exists (another user's) or unreadable: assume alive
    return True


def fresh(holder, now=None):
    """True while ``holder`` (a claim's value) still counts: younger than
    :data:`TTL_S` and, on this host, its process still exists."""
    import socket
    now = time.time() if now is None else now
    try:
        age = now - float(holder.get("t", 0))
    except (TypeError, ValueError):
        return False
    if age > TTL_S or age < -TTL_S:
        return False
    if holder.get("host") == socket.gethostname():
        return _pid_alive(holder.get("pid"))
    return True


def busy_text(kind, name, holder):
    check = {"squad": "`pm squad ps`", "worker": "`pm worker ps`",
             "roadmap": "`pm roadmap show`",
             "insights": "`pm insights runs`",
             "insights-ask": "`pm insights show`"}[kind]
    return ("%s %r is being launched by another pm process (pid %s, since "
            "%s); nothing was started. Wait for it to finish, then check "
            "%s" % (KINDS[kind], name, holder.get("pid"),
                    holder.get("started"), check))


def _read(conn, project, k):
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND "
                       "project = ? AND key = ?", (project, k)).fetchone()
    if row is None:
        return None
    try:
        v = json.loads(row[0])
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def claim(conn, project, kind, name, still_free=None):
    """Claim the launch of ``kind`` ``name``; returns the claim (pass it to
    :func:`release`). Raises :class:`db.Conflict`, with nothing written,
    when a fresh claim is held or ``still_free(conn)`` (called inside the
    transaction) returns a refusal message."""
    import socket
    import uuid
    if kind not in KINDS:
        raise ValueError("unknown launch kind %r" % kind)
    k = key(kind, name)
    holder = {"pid": os.getpid(), "host": socket.gethostname(),
              "token": uuid.uuid4().hex, "t": time.time(),
              "started": db.now(), "kind": kind, "name": name}
    with db.write_tx(conn):
        cur = _read(conn, project, k)
        if cur is not None and fresh(cur):
            raise db.Conflict(busy_text(kind, name, cur))
        why = still_free(conn) if still_free else None
        if why:
            raise db.Conflict(why)
        conn.execute(
            "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
            "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
            "UPDATE SET value = excluded.value, updated = excluded.updated",
            (project, k, json.dumps(holder, sort_keys=True),
             holder["started"]))
    return dict(holder, project=project, key=k)


def release(conn, c):
    """Drop claim ``c`` if it is still ours (a stale claim taken over by
    another launch is left alone). Never raises for a database error: the
    claim then expires on its own."""
    try:
        with db.write_tx(conn):
            conn.execute("DELETE FROM prefs WHERE scope = 'project' AND "
                         "project = ? AND key = ? AND "
                         "json_extract(value, '$.token') = ?",
                         (c["project"], c["key"], c["token"]))
    except Exception:  # noqa: BLE001 - best effort; the TTL covers it
        pass


@contextlib.contextmanager
def held(conn, project, kind, name, still_free=None):
    """``with held(...):`` claim, run the block (spawn and record), then
    release, also when the block raises."""
    c = claim(conn, project, kind, name, still_free)
    try:
        yield c
    finally:
        release(conn, c)
