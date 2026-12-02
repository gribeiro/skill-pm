"""Requests to the PM from the board ("Ask the PM"; tables ``requests``
and ``request_messages``, migration v7). Named ``requests_store`` so it
can't shadow the ``requests`` package.

A request: ``{id, project, body, status, reply, task_slugs, session_id,
pid, cost_usd, created, updated}``. ``body`` is the user's opening message
(1..16 KiB). ``status``: ``new`` -> ``working`` -> ``answered`` /
``planned`` (tasks were added: ``task_slugs``) / ``declined``; any status
can be set at any time. ``reply``: the PM's answer (<= 32 KiB).
``task_slugs``: a list of task slugs (at most 50; not checked against the
tasks, which may be dropped later). ``session_id`` / ``pid``: the PM
session handling it; ``cost_usd``: what it cost so far.

A message (the thread after the opening body): ``{id, request_id, author,
body, created}`` with ``author`` ``you``, ``assistant`` or ``pm``.
Deleting a request deletes its messages.

Events: ``request_add`` ``{request, preview}`` (and ``insight``: the
Insights finding it asks about, :mod:`pmtool.findings_followup`), ``request_update``
``{request, changes}`` (``reply`` changes shown as a preview),
``request_message`` ``{request, message, author, preview}``,
``request_delete``. Standard library only.
"""

from pmtool import db  # text_mask: where it is used
from pmtool.storage import (MAX_BODY, MAX_REPLY, check_choice, check_id,
                            clean_body, dump_json, load_json, preview,
                            require_project)

STATUSES = ("new", "working", "answered", "planned", "declined")
MESSAGE_AUTHORS = ("you", "assistant", "pm")
FIELDS = ("status", "reply", "task_slugs", "session_id", "pid", "cost_usd")
MAX_TASK_SLUGS = 50


def _dict(row):
    d = dict(row)
    d["task_slugs"] = load_json(d["task_slugs"], [])
    return d


def _clean(fields):
    from pmtool import text_mask
    out = {}
    for k, v in fields.items():
        if k == "status":
            out[k] = check_choice("request status", v, STATUSES)
        elif k == "reply":
            out[k] = clean_body("reply", v or "", MAX_REPLY, allow_empty=True)
        elif k == "task_slugs":
            if not isinstance(v, (list, tuple)) or not all(
                    isinstance(s, str) for s in v):
                raise ValueError("task_slugs must be a list of slugs")
            slugs = []
            for s in v:
                c = db._clean_slug(s)
                if c not in slugs:
                    slugs.append(c)
            if len(slugs) > MAX_TASK_SLUGS:
                raise ValueError("at most %d task_slugs" % MAX_TASK_SLUGS)
            out[k] = slugs
        elif k == "session_id":
            if v is not None and (not isinstance(v, str) or not v.strip()):
                raise ValueError("session_id must be a short string or "
                                 "None")
            out[k] = text_mask.check_session_id("session_id", v)
        elif k == "pid":
            if v is not None and (isinstance(v, bool)
                                  or not isinstance(v, int) or v < 1):
                raise ValueError("pid must be a positive integer or None")
            out[k] = v
        elif k == "cost_usd":
            if v is not None and (isinstance(v, bool)
                                  or not isinstance(v, (int, float))
                                  or v < 0 or v != v):
                raise ValueError("cost_usd must be a non-negative number "
                                 "or None")
            out[k] = float(v) if v is not None else None
    return out


def add_request(conn, project, body, writer=None, insight=None):
    """File a request (status ``new``); returns it. KeyError for an unknown
    project; ValueError for an empty or oversized body or a bad
    ``insight``. ``writer``: who wrote the body (:mod:`pmtool.text_mask`;
    None: an agent, masked). ``insight``: the id of the Insights finding
    it asks about, kept in the ``request_add`` event."""
    from pmtool import text_mask
    body = text_mask.prepare(conn, writer,
                             clean_body("request body", body, MAX_BODY))
    if insight is not None:
        from pmtool import findings_followup
        insight = findings_followup.check_id(insight)
    require_project(conn, project)
    ts = db.now()
    with conn:
        cur = conn.execute("INSERT INTO requests (project, body, created,"
                           " updated) VALUES (?, ?, ?, ?)",
                           (project, body, ts, ts))
        rid = cur.lastrowid
        data = {"request": rid, "preview": preview(body)}
        if insight is not None:
            data["insight"] = insight
        db._log(conn, project, "request_add", None, data)
    return get_request(conn, project, rid)


def get_request(conn, project, request_id, messages=False):
    """One request of ``project`` (with ``messages``, oldest first, if
    asked), or KeyError."""
    request_id = check_id("request id", request_id)
    row = conn.execute("SELECT * FROM requests WHERE id = ? AND project = ?",
                       (request_id, project)).fetchone()
    if row is None:
        raise KeyError("no request %r in project %r" % (request_id, project))
    d = _dict(row)
    if messages:
        d["messages"] = list_messages(conn, project, request_id)
    return d


def list_requests(conn, project, status=None):
    """Requests of ``project``, newest first; ``status`` filters."""
    require_project(conn, project)
    if status is not None:
        check_choice("request status", status, STATUSES)
        rows = conn.execute("SELECT * FROM requests WHERE project = ? AND"
                            " status = ? ORDER BY id DESC",
                            (project, status)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM requests WHERE project = ?"
                            " ORDER BY id DESC", (project,)).fetchall()
    return [_dict(r) for r in rows]


@db.atomic  # changes read and written under one lock
def update_request(conn, project, request_id, writer=None, via=None,
                   extra=None, **fields):
    """Set any of ``FIELDS`` (status, reply, task_slugs, session_id, pid,
    cost_usd); returns the request. No change: no event. ``writer``: who
    wrote the reply (:mod:`pmtool.text_mask`; None: an agent, masked).
    ``via``: what made the change, kept in the event's data with the
    resulting ``status`` (``"close"``: ``pm request close``, whose event is
    logged even when nothing changed, so the close always has its row;
    ``"result"``: ``pm request result``, worded as a filed result, not a
    close, when no assistant was working on it). ``extra``: more keys for
    the event's data (``goal``: the title of a goal handed to the PM;
    ``sprint`` and ``tasks``: the sprint a goal was planned into), masked
    with the rest by ``db._log``; given, the event is logged too."""
    from pmtool import text_mask
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError("unknown request field(s): %s"
                         % ", ".join(sorted(unknown)))
    current = get_request(conn, project, request_id)
    cols = text_mask.prepare_fields(conn, writer, _clean(fields), ("reply",))
    changes = {k: {"old": current[k], "new": v}
               for k, v in cols.items() if current[k] != v}
    if not changes and not via and not extra:
        return current
    if "reply" in changes:
        changes["reply"] = {"preview": preview(cols["reply"])}
    vals = [dump_json("task_slugs", cols[k]) if k == "task_slugs"
            else cols[k] for k in changes]
    data = {"request": current["id"], "changes": changes}
    if via:
        data["via"] = str(via)
        data["status"] = cols.get("status", current["status"])
    for k, v in (extra or {}).items():
        if k in data:
            raise ValueError("extra may not set %r" % k)
        data[k] = v
    with conn:
        conn.execute("UPDATE requests SET %s WHERE id = ?"
                     % ", ".join(["updated = ?"] + ["%s = ?" % k
                                                   for k in changes]),
                     [db.now()] + vals + [current["id"]])
        db._log(conn, project, "request_update", None, data)
    return get_request(conn, project, current["id"])


def add_message(conn, project, request_id, body, author="you",
                writer=None, via=None):
    """Append a message to a request's thread; returns the message. Also
    bumps the request's ``updated``. ``writer``: who wrote the body
    (:mod:`pmtool.text_mask`; None: an agent, masked; a JSON body is
    masked value by value). ``via``: what wrote it besides a reply, kept
    in the event's data (``"close"``: ``pm request close``'s note, which
    the Activity feed and the Inbox leave to the close's own event)."""
    from pmtool import text_mask
    check_choice("message author", author, MESSAGE_AUTHORS)
    body = text_mask.prepare_json(conn, writer,
                                  clean_body("message body", body, MAX_BODY))
    current = get_request(conn, project, request_id)
    ts = db.now()
    with conn:
        cur = conn.execute("INSERT INTO request_messages (request_id, author,"
                           " body, created) VALUES (?, ?, ?, ?)",
                           (current["id"], author, body, ts))
        mid = cur.lastrowid
        conn.execute("UPDATE requests SET updated = ? WHERE id = ?",
                     (ts, current["id"]))
        data = {"request": current["id"], "message": mid,
                "author": author, "preview": preview(body)}
        if via:
            data["via"] = str(via)
        db._log(conn, project, "request_message", None, data)
    return dict(conn.execute("SELECT * FROM request_messages WHERE id = ?",
                             (mid,)).fetchone())


def list_messages(conn, project, request_id):
    """A request's messages, oldest first. KeyError for an unknown
    request."""
    request_id = check_id("request id", request_id)
    if conn.execute("SELECT 1 FROM requests WHERE id = ? AND project = ?",
                    (request_id, project)).fetchone() is None:
        raise KeyError("no request %r in project %r" % (request_id, project))
    return [dict(r) for r in conn.execute(
        "SELECT * FROM request_messages WHERE request_id = ? ORDER BY id",
        (request_id,)).fetchall()]


def delete_request(conn, project, request_id):
    """Delete a request and its messages; returns the request."""
    current = get_request(conn, project, request_id)
    with conn:
        conn.execute("DELETE FROM request_messages WHERE request_id = ?",
                     (current["id"],))
        conn.execute("DELETE FROM requests WHERE id = ?", (current["id"],))
        db._log(conn, project, "request_delete", None,
                {"request": current["id"]})
    return current
