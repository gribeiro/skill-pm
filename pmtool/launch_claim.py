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

:data:`TTL_S` is wall-clock time, and a machine sleep moves the wall clock
while every process is frozen (kb machine-sleep-jumps-the-wall-clock: 15
minutes of every 17 with the lid closed). A launch frozen between its
claim and its record would find its claim "stale" on wake and a second
launch could start a second lead. So a claim past :data:`TTL_S` still
counts while its holder is alive on this host and is the same process:
the claim records the holder's start time (``pstart``, from ``ps``,
:func:`pmtool.squad_runtime.ps_started`), and a pid alone could have been
reused. When that can't be told (another host, a claim without
``pstart``, the holder gone, or ``ps`` gives no answer) the TTL decides,
as it always did.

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
# ... unless its holder is the same live process (:func:`_holder_here`):
# seconds of difference allowed between two reads of its start time (on
# Linux ``ps`` computes it from the boot time and can differ by one).
START_SLACK_S = 2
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


_OWN_START = {}  # {pid: start time}: this process's, read once


def _own_start():
    """This process's start time (epoch seconds), or None when ``ps``
    gives no answer: the claim then has no ``pstart`` and only the TTL
    can free it, as before."""
    pid = os.getpid()
    if pid not in _OWN_START:
        from pmtool import squad_runtime
        state, t = squad_runtime.ps_started(pid)
        if state != "ok":
            return None
        _OWN_START[pid] = t
    return _OWN_START[pid]


def _holder_here(holder):
    """True when ``holder``'s process (same host) is alive and is the one
    that claimed: its start time matches the claim's ``pstart``. False
    when it is gone, another process now has its pid, the claim has no
    ``pstart`` or ``ps`` gives no answer (the caller then goes by the
    TTL)."""
    try:
        pstart = float(holder["pstart"])
        pid = int(holder.get("pid"))
    except (KeyError, TypeError, ValueError):
        return False
    if not _pid_alive(pid):
        return False
    from pmtool import squad_runtime
    state, started = squad_runtime.ps_started(pid)
    return state == "ok" and abs(started - pstart) <= START_SLACK_S


def _past_ttl(holder, now=None):
    """True when ``holder`` is :data:`TTL_S` old by the wall clock (or
    that far in its future, a clock set back); None for no usable time."""
    now = time.time() if now is None else now
    try:
        age = now - float(holder.get("t", 0))
    except (TypeError, ValueError):
        return None
    return age > TTL_S or age < -TTL_S


def fresh(holder, now=None, same=None):
    """True while ``holder`` (a claim's value) still counts: younger than
    :data:`TTL_S` and, on this host, its process still exists; past
    :data:`TTL_S` (or a wall clock moved back as far), only while its
    holder is that same live process on this host (:func:`_holder_here`,
    or ``same`` when the caller already asked): a machine sleep is not
    time a launch took."""
    import socket
    past = _past_ttl(holder, now)
    if past is None:
        return False
    here = holder.get("host") == socket.gethostname()
    if past:
        return here and (_holder_here(holder) if same is None else same)
    if here:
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
    pstart = _own_start()
    if pstart is not None:
        holder["pstart"] = pstart
    # Whether an old claim's holder is still the same process asks ps:
    # ask before taking the write lock, never under it.
    same = {}
    pre = _read(conn, project, k)
    if pre is not None and pre.get("token") and _past_ttl(pre):
        same[pre["token"]] = pre.get("host") == socket.gethostname() and \
            _holder_here(pre)
    with db.write_tx(conn):
        cur = _read(conn, project, k)
        if cur is not None and fresh(cur, same=same.get(cur.get("token"))):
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
