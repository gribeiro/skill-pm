"""A squad lead's unread messages, delivered once (docs/squad-messages.md,
12.1 "Delivered, and only once").

The only channel to a running lead is the output of the ``pm`` commands
it runs, and a lead's host runs several of them at once (parallel tool
calls). Marking the messages read when the text is built loses them
when that output never arrives (a killed tool call, a closed pipe);
marking them when the text was written lets every command that built it
meanwhile show them too. So delivery has two steps:

1. **Claim** (:func:`take`): in one write transaction, the lead's unread
   messages are claimed for exactly one command (or one wake or launch
   prompt). The claim is a lease: a prefs row (scope ``project``, key
   ``launch.read.<squad>``: pm's internal keys, no migration) ``{token,
   pid, host, t, by, first, upto, again_upto}``. While it is live (its
   process alive on this host and younger than :data:`LEASE_S`), another
   command shows none of those messages; it says one line instead
   (:func:`held_text`).
2. **Confirm** (:func:`confirm`): once the output was written and
   flushed (:func:`deliver`), or the lead started with the prompt, the
   lead's mark moves to ``upto`` and the claim goes. A write that failed
   **releases** it (:func:`release`): nothing was delivered, so the next
   command shows them as new. A claim whose holder died or hung before
   confirming expires; the next command shows its messages again, marked
   ``(shown again: ...)`` because the earlier output may have reached the
   lead.

Standard library only.
"""

import os
import sys
import time

from pmtool import db, launch_claim
from pmtool import squad_messages as sm

LEASE_S = 30.0   # writing a command's output takes milliseconds
COMMAND, WAKE, LAUNCH = "command", "wake", "launch"
AGAIN = "(shown again: the earlier output may not have reached you)"


def _key(name):
    return launch_claim.key("read", name)


def _row(conn, project, name):
    return launch_claim._read(conn, project, _key(name))


def _put(conn, project, name, rec):
    import json
    conn.execute(
        "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
        "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
        "UPDATE SET value = excluded.value, updated = excluded.updated",
        (project, _key(name), json.dumps(rec, sort_keys=True), db.now()))


def _delete(conn, project, name, token=None):
    sql = ("DELETE FROM prefs WHERE scope = 'project' AND project = ? AND "
           "key = ?")
    args = [project, _key(name)]
    if token is not None:
        sql += " AND json_extract(value, '$.token') = ?"
        args.append(token)
    return conn.execute(sql, args).rowcount


def live(rec, now=None):
    """True while claim ``rec`` holds its messages: it has a token, is
    younger than :data:`LEASE_S` and, on this host, its process is
    alive."""
    import socket
    if not rec or not rec.get("token"):
        return False
    now = time.time() if now is None else now
    try:
        age = now - float(rec.get("t") or 0)
    except (TypeError, ValueError):
        return False
    if age > LEASE_S or age < -LEASE_S:
        return False
    if rec.get("host") == socket.gethostname():
        return launch_claim._pid_alive(rec.get("pid"))
    return True


def _empty(name, held=None):
    return {"squad": name, "messages": [], "upto": 0, "text": "",
            "shown_again": False, "held": held, "token": None}


def take(conn, project, name, by=COMMAND):
    """Claim squad ``name``'s lead's unread messages for this process.

    Returns ``{squad, messages, upto, text, shown_again, held, token,
    project, db, by}``: ``messages`` empty when there is nothing new or
    a live claim of another process holds them (``held``: ``{by, pid,
    n}``, ``n`` of them still unread). ``text`` is
    :func:`squad_messages.render`'s, with :data:`AGAIN` on its first line
    when some of them were claimed before by a process that never
    confirmed. Takes the write lock only when there is something
    unread."""
    import socket
    import uuid
    sq = sm.get(conn, project, name)
    name = sq["name"]
    if not sm.unread(conn, project, name, sm.LEAD):
        return _empty(name)
    with db.write_tx(conn):
        msgs = sm.unread(conn, project, name, sm.LEAD)
        rec = _row(conn, project, name)
        if live(rec):
            n = sum(1 for m in msgs if m["id"] <= int(rec.get("upto") or 0))
            return _empty(name, {"by": rec.get("by"), "pid": rec.get("pid"),
                                 "n": n})
        again_upto = 0
        if rec:
            again_upto = max(int(rec.get("again_upto") or 0),
                             int(rec.get("upto") or 0)
                             if rec.get("token") else 0)
        if not msgs:
            if rec:
                _delete(conn, project, name)
            return _empty(name)
        claim = {"token": uuid.uuid4().hex, "pid": os.getpid(),
                 "host": socket.gethostname(), "t": time.time(),
                 "started": db.now(), "by": by, "first": msgs[0]["id"],
                 "upto": msgs[-1]["id"], "again_upto": again_upto}
        _put(conn, project, name, claim)
    again = any(m["id"] <= again_upto for m in msgs)
    sm.with_images(conn, project, msgs)
    text = sm.render(project, name, msgs)
    if again:
        head, sep, rest = text.partition("\n")
        text = head + " " + AGAIN + sep + rest
    return {"squad": name, "messages": msgs, "upto": claim["upto"],
            "text": text, "shown_again": again, "held": None,
            "token": claim["token"], "project": project,
            "db": _db_file(conn), "by": by}


def deferred(conn, project, name, upto):
    """A mark to move once an output was written, without a claim: what
    ``pm squad thread`` shows the lead (it asked for those messages)."""
    return {"squad": name, "upto": upto, "token": None, "project": project,
            "db": _db_file(conn), "by": "thread"}


def public(p):
    """The ``lead_messages`` field of a ``--json`` output."""
    return {k: p[k] for k in ("squad", "messages", "upto", "text",
                              "shown_again")}


def held_text(p):
    """The line a command shows instead of messages another command is
    showing right now; "" when there is nothing to say (a wake or launch
    holds them: they are in the lead's prompt)."""
    h = p.get("held") or {}
    if not h.get("n") or h.get("by") != COMMAND:
        return ""
    n = h["n"]
    return ("%d new message%s in the thread of squad %s %s being shown by "
            "another pm command running now (pid %s); not repeated here."
            % (n, "" if n == 1 else "s", p["squad"],
               "is" if n == 1 else "are", h.get("pid")))


def _db_file(conn):
    try:
        for row in conn.execute("PRAGMA database_list"):
            if row[1] == "main" and row[2]:
                return row[2]
    except Exception:  # noqa: BLE001 - fall back on the environment
        pass
    return None


def _with_conn(p, conn, fn):
    own = conn is None
    if own:
        conn = db.connect(p.get("db"))
    try:
        with db.write_tx(conn):
            return fn(conn)
    finally:
        if own:
            conn.close()


def confirm(p, conn=None):
    """``p`` was delivered: the lead's mark moves to its ``upto`` and its
    claim goes (if it is still the one held). Never raises: a claim left
    behind expires, and its messages are shown again, marked."""
    if not p or not p.get("upto"):
        return False

    def run(c):
        sm.mark_read(c, p["project"], p["squad"], sm.LEAD, p["upto"])
        if p.get("token"):
            _delete(c, p["project"], p["squad"], p["token"])
        return True
    try:
        return _with_conn(p, conn, run)
    except Exception:  # noqa: BLE001 - the lease covers it
        return False


def release(p, conn=None):
    """``p`` was not delivered (its output could not be written, the lead
    could not be started): its claim goes and nothing is marked, so the
    next command shows them as new. Never raises."""
    if not p or not p.get("token"):
        return False

    def run(c):
        rec = _row(c, p["project"], p["squad"])
        if not rec or rec.get("token") != p["token"]:
            return False
        if rec.get("again_upto"):
            _put(c, p["project"], p["squad"],
                 {"again_upto": rec["again_upto"]})
        else:
            _delete(c, p["project"], p["squad"], p["token"])
        return True
    try:
        return _with_conn(p, conn, run)
    except Exception:  # noqa: BLE001 - the lease covers it
        return False


def _silence_stdout():
    """The reader is gone: what is still buffered goes nowhere, so the
    interpreter's last flush can't fail again."""
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, sys.stdout.fileno())
        os.close(fd)
    except (OSError, ValueError, AttributeError):
        pass


def deliver(p, emit, rc):
    """Write a command's output (``emit()``) and flush it; confirm ``p``
    when that worked, release it when it didn't. Returns the exit code:
    ``rc``, or 1 when the output could not be written."""
    try:
        emit()
        sys.stdout.flush()
    except (OSError, ValueError) as e:
        release(p)
        _silence_stdout()
        try:
            sys.stderr.write(
                "pm: error: the output could not be written (%s); new "
                "messages for squad %s stay unread for the lead's next "
                "command\n" % (getattr(e, "strerror", None) or e, p["squad"]))
            sys.stderr.flush()
        except (OSError, ValueError):
            pass
        return 1
    confirm(p)
    return rc
