"""Refused PM claims leave a trace (task
codex-transcripts-and-host-on-events; docs/hosts.md, "Refused claims").

A host session that asks for the PM role and doesn't get it (``pm pm
claim``, or a PM-only command's implicit claim, :func:`pmtool.hosts.claim`;
or a session with no id running a PM-only command while someone holds the
role, :mod:`pmtool.pm_gate`) logs a ``pm_refused`` event:
``{host, session, pm_host, pm_session, reason, implicit}``. So "a second
session was refused" can be told from the data (a trial's report,
``scripts/host_trial_report.py``, step 17), not only from that session's
output.

One event per session per :data:`QUIET_S`: a session that keeps running
PM-only commands is one refusal, not one per command. It is logged in the
caller's write transaction when there is one, and never fails the claim
(a refusal is the answer either way). Standard library only.
"""

import sqlite3
import time
from datetime import datetime, timezone

KIND = "role_refused"  # not pm_*: those are the role's changes
QUIET_S = 600   # a session's refusals within this window are one event


def log(conn, project, host, session, pm, reason, implicit):
    """Log ``role_refused`` for host session ``(host, session)`` of
    ``project`` (``session`` None: one with no id), unless the same
    session was logged within :data:`QUIET_S`. ``pm``: the holder
    (``{host, session}``) or None. Returns whether it logged."""
    from pmtool import db
    try:
        # Event times are db.now()'s (the wall clock), so the window is too.
        cut = datetime.fromtimestamp(time.time() - QUIET_S, timezone.utc) \
            .strftime("%Y-%m-%dT%H:%M:%SZ")
        row = conn.execute(
            "SELECT 1 FROM events WHERE project = ? AND kind = ? AND ts >= ?"
            " AND json_extract(data, '$.host') IS ? AND"
            " json_extract(data, '$.session') IS ? LIMIT 1",
            (project, KIND, cut, host, session)).fetchone()
        if row is not None:
            return False
        with conn:
            db._log(conn, project, KIND, None, {
                "host": host, "session": session,
                "pm_host": pm["host"] if pm else None,
                "pm_session": pm["session"] if pm else None,
                "reason": reason, "implicit": bool(implicit)})
        return True
    except sqlite3.Error:
        return False
