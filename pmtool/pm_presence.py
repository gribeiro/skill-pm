"""Is a PM there to read what waits on it? One answer for the board's
wait lines (requests, approved roadmap goals: :func:`state`, served as
``pm_session`` by :func:`pmtool.request_waiting.pm_session`).

Worked out at read time from three facts, none a flag someone has to
remember to clear:

* the PM role and its holder's heartbeat (:mod:`pmtool.hosts`: every
  ``pm`` command a host session runs refreshes ``last_seen``, at most once
  a minute, and records the host process, ``CLAUDE_PID``);
* whether that process still exists (``kill -0``);
* the PM session's live ``pm request wait`` processes: each records itself
  (:func:`wait_started`, a project pref row per process, no migration) and
  removes its row when it ends (:func:`wait_ended`). A row counts only
  while its process exists, its deadline (start + timeout, at most
  :data:`pmtool.request_wait.MAX_LIFETIME`, plus :data:`SLACK_S`) has not
  passed, the host process it ran under exists and it was started by the
  session that holds the role now; so a wait killed with ``kill -9`` or
  orphaned by a closed terminal stops counting at once, and a reused pid
  at the latest at its deadline. A wait that re-executes itself after a
  merge (``os.execv``: same pid) keeps its row throughout.

The states (:func:`state`):

``waiting``  a live wait of the PM session: it wakes within its interval
             (20 s) when something waits on it.
``running``  no wait runs, but the PM session ran a ``pm`` command within
             the project's connected minutes (10): it is between waits,
             handling what woke it, and reads the rest at its next step.
``quiet``    its last command is older than that but younger than the
             stale minutes (60, the age at which the role can be taken
             over): it may be on long work.
``gone``     nobody: no session holds the role (``why: none``), the host
             process that last ran a command for it ended (``ended``), or
             no command for the stale minutes and no live wait
             (``stale``).

Only the session holding the role counts: another host session, a squad
lead, a ``pm worker`` run or the request assistant running ``pm``
commands is not the PM being there (a lead's questions wait on the PM
too, so its activity says nothing about whether they are read). A Claude
Code Agent sub-agent runs in the PM's own process and carries its session
id, so it counts as the PM (``docs/hosts.md``); a Codex or Antigravity
sub-agent refreshes its parent's heartbeat (``PM_PARENT_SESSION``).
Nothing here depends on the browser that asks: the server decides from
the database and its own process table. Standard library only.
"""

import json
import os
import sqlite3

WAIT_PREFIX = "requests.pm_wait."   # + the wait's pid: one row per process
SLACK_S = 120          # a wait's row outlives its deadline by this much
BUSY_MS = 200          # like a heartbeat: never wait long for the lock


def _alive(pid):
    from pmtool import hosts
    return hosts._alive(pid)


def _the_pm(conn, project, environ):
    """The detected actor when this process is the session holding the PM
    role (hosts on), else None."""
    from pmtool import hosts
    actor = hosts.detect(environ)
    if actor["role"] != "host" or not actor["session"] or \
            not hosts.active(environ):
        return None
    actor = hosts.resolve(conn, project, actor)
    if actor["role"] != "host" or not hosts.whoami(
            hosts.get_role(conn, project), actor)["is_pm"]:
        return None
    return actor


def _rows(conn, project):
    out = []
    for key, value in conn.execute(
            "SELECT key, value FROM prefs WHERE scope = 'project' AND"
            " project = ? AND key LIKE ?", (project, WAIT_PREFIX + "%")):
        try:
            rec = json.loads(value)
        except (TypeError, ValueError):
            rec = None
        out.append((key, rec if isinstance(rec, dict) else {}))
    return out


def _live(rec, t, role=None):
    """Whether a wait's row still names a live wait (of ``role``'s
    session, when given)."""
    pid, until = rec.get("pid"), rec.get("until")
    if not isinstance(pid, int) or pid <= 1 or \
            not isinstance(until, (int, float)) or t > until + SLACK_S:
        return False
    if role is not None and (rec.get("host"), rec.get("session")) != \
            (role["host"], role["session"]):
        return False
    host_pid = rec.get("host_pid")
    return _alive(pid) and (not host_pid or _alive(host_pid))


def _write(conn, fn):
    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = %d" % BUSY_MS)
    try:
        with conn:
            fn()
    finally:
        conn.execute("PRAGMA busy_timeout = %d" % busy)


def _rollback(conn):
    try:
        if conn.in_transaction:
            conn.rollback()
    except Exception:
        pass


def wait_started(conn, project, timeout, environ=None, pid=None):
    """Record that this process, a ``pm request wait`` of the PM session,
    waits for at most ``timeout`` seconds. Rows of waits that are no
    longer live are removed in the same write. Returns the row's key, or
    None when this process isn't the PM session (or hosts are off). Never
    raises: a wait must not fail over its record."""
    from pmtool import hosts, request_wait
    try:
        actor = _the_pm(conn, project, environ)
        if actor is None:
            return None
        pid = os.getpid() if pid is None else pid
        t = hosts._clock()
        key = WAIT_PREFIX + str(pid)
        rec = {"pid": pid, "host_pid": actor.get("pid"),
               "host": actor["host"], "session": actor["session"],
               "started": hosts._iso(t),
               "until": t + min(float(timeout),
                                float(request_wait.MAX_LIFETIME))}
        dead = [k for k, r in _rows(conn, project)
                if k != key and not _live(r, t)]

        def write():
            for k in dead:
                conn.execute("DELETE FROM prefs WHERE scope = 'project' AND"
                             " project = ? AND key = ?", (project, k))
            conn.execute(
                "INSERT INTO prefs (scope, project, key, value, updated)"
                " VALUES ('project', ?, ?, ?, ?) ON CONFLICT (scope,"
                " project, key) DO UPDATE SET value = excluded.value,"
                " updated = excluded.updated",
                (project, key, json.dumps(rec), rec["started"]))
        _write(conn, write)
        return key
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        _rollback(conn)
        return None


def wait_ended(conn, project, key, environ=None, touch=True):
    """Remove the row :func:`wait_started` wrote (``key``) and refresh the
    PM session's heartbeat: a wait that ends wakes the PM, which is there
    from that moment (without this, a wait that ran 50 minutes would leave
    a 50-minute-old ``last_seen`` until the PM's next command); not with
    ``touch`` False (the wait stopped because its session is gone). Never
    raises."""
    from pmtool import hosts
    if not key:
        return
    try:
        _write(conn, lambda: conn.execute(
            "DELETE FROM prefs WHERE scope = 'project' AND project = ? AND"
            " key = ?", (project, key)))
    except sqlite3.Error:
        _rollback(conn)
    if not touch:
        return
    try:
        actor = _the_pm(conn, project, environ)
    except (sqlite3.Error, ValueError, KeyError):
        actor = None
    if actor is not None:
        hosts.touch(conn, project, actor)  # never raises


def live_waits(conn, project, role):
    """The live waits of ``role``'s session (:func:`_live`), oldest
    first: ``[{pid, started, until}]``."""
    from pmtool import hosts
    t = hosts._clock()
    out = [r for _, r in _rows(conn, project) if _live(r, t, role)]
    return sorted(({"pid": r["pid"], "started": r.get("started"),
                    "until": r["until"]} for r in out),
                  key=lambda r: r["started"] or "")


def state(conn, project, environ=None):
    """``{state, why, last_seen, host, wait_since}`` (module docstring),
    or None while hosts are off: nobody is recorded, so nothing can be
    said. ``last_seen``: the PM session's last ``pm`` command (its
    heartbeat, written at most once a minute); ``wait_since``: when its
    oldest live wait started, or None."""
    from pmtool import hosts
    if not hosts.active(environ):
        return None
    role = hosts.get_role(conn, project)
    if role is None:
        return {"state": "gone", "why": "none", "last_seen": None,
                "host": None, "wait_since": None}
    cfg = hosts.settings(conn, project)
    age = hosts._clock() - (hosts._secs(role["last_seen"]) or 0)
    waits = live_waits(conn, project, role)
    state, why = "running", None
    if not _alive(role["pid"]):
        state, why = "gone", "ended"
    elif waits:
        state = "waiting"
    elif age > cfg["pm_stale_minutes"] * 60:
        state, why = "gone", "stale"
    elif age > cfg["connected_minutes"] * 60:
        state = "quiet"
    return {"state": state, "why": why, "last_seen": role["last_seen"],
            "host": hosts.LABELS.get(role["host"], role["host"]),
            "wait_since": waits[0]["started"] if waits else None}
