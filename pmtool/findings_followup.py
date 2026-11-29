"""What was done about an Insights finding (``followup`` on each finding of
:func:`pmtool.findings.findings`; docs/insights.md, "After acting").

A task filed from a finding or a request asking the PM about one records
the finding's id under ``insight`` in its ``task_add`` or ``request_add``
event's data (``pm task add --insight ID``, ``pm request add --insight
ID``, ``POST /api/tasks`` and ``POST /api/requests`` with ``insight``).
No column, no migration. The task's own ``source`` is left as it was
(``local-board`` from the board, which the Inbox uses to leave out what
you did yourself; ``request:<id>`` from a request's assistant).

The newest one per finding (by event) is the follow-up::

    {kind: "task", slug, status, created, done}
    {kind: "request", id, status: "waiting" | "answered" | "closed",
     created, replied, reply}

``done``: when the task was last moved to done (None while it is not
done). ``status`` of a request: ``waiting`` until the PM replies (also
while its assistant works on it), ``answered`` once a PM reply is the
newest word, ``closed`` when it was closed or withdrawn with no reply.
``replied``: the PM's latest reply (None without one); ``reply``: the
request's reply text, masked as request text is, first
:data:`REPLY_CHARS` characters. A deleted task or request no longer
counts. Two statements, whatever the project's size. Standard library
only.
"""

from pmtool import text_mask

KEY = "insight"
# Every finding kind pmtool/findings.py returns (tests/test_findings.py
# checks the two agree).
KINDS = ("bug_area", "came_back", "flaky_test", "sent_back", "rework_rate",
         "stuck_task", "stuck_request", "lead_stopped", "sprint_time",
         "sprint_money", "squad_time", "squad_money")
MAX_ID = 300
REPLY_CHARS = 240


def check_id(value):
    """A finding id (``<kind>:<subject>``, as findings return it) for the
    ``insight`` of a task or request; ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError("insight must be a finding id (text)")
    v = value.strip()
    kind, sep, subject = v.partition(":")
    if not sep or kind not in KINDS or not subject.strip():
        raise ValueError("insight must be a finding id such as "
                         "came_back:SLUG (KIND:SUBJECT, KIND one of %s), "
                         "got %r" % (", ".join(KINDS), value[:80]))
    if len(v) > MAX_ID or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("insight must be one line of at most %d "
                         "characters" % MAX_ID)
    return text_mask.check_identifier("insight", v)


def load(conn, project):
    """``{"tasks": [...], "requests": [...]}``: every task and request
    filed from a finding that is still there, oldest first. Two
    statements (call inside the findings' read snapshot)."""
    tasks = [dict(r) for r in conn.execute(
        "SELECT e.id AS event, e.ts, json_extract(e.data, '$.insight')"
        " AS insight, e.task_id FROM events e JOIN tasks t ON t.id ="
        " e.task_id WHERE e.project = ? AND e.kind = 'task_add' AND"
        " json_extract(e.data, '$.insight') IS NOT NULL ORDER BY e.id",
        (project,))]
    reqs = [dict(r) for r in conn.execute(
        "SELECT e.id AS event, e.ts, json_extract(e.data, '$.insight')"
        " AS insight, r.id AS request, r.reply FROM events e JOIN"
        " requests r ON r.id = json_extract(e.data, '$.request') AND"
        " r.project = e.project WHERE e.project = ? AND e.kind ="
        " 'request_add' AND json_extract(e.data, '$.insight') IS NOT NULL"
        " ORDER BY e.id", (project,))]
    return {"tasks": tasks, "requests": reqs}


def _reply_text(text):
    text = " ".join(text_mask.mask_text(str(text or "")).split())
    if len(text) > REPLY_CHARS:
        text = text[:REPLY_CHARS - 1].rstrip() + "…"
    return text or None


def build(ctx, rows):
    """``{finding id: follow-up}`` from :func:`load`'s rows and the
    findings' loaded data (``ctx``: :class:`pmtool.findings.Ctx`)."""
    from pmtool import request_waiting as rw
    newest = {}
    for r in rows["tasks"]:
        t = ctx.by_id.get(r["task_id"])
        if t is None:
            continue
        newest_at = newest.get(r["insight"])
        if newest_at is None or r["event"] > newest_at[0]:
            newest[r["insight"]] = (r["event"], {
                "kind": "task", "slug": t["slug"], "status": t["status"],
                "created": r["ts"],
                "done": ctx.done_at(t) if t["status"] == "done" else None})
    reqs = {q["id"]: q for q in ctx.data["requests"]}
    msgs = {}
    for m in ctx.data["messages"]:
        msgs.setdefault(m["request_id"], []).append(m)
    closes = ctx.close_notes()
    for r in rows["requests"]:
        q = reqs.get(r["request"])
        if q is None:
            continue
        ms = msgs.get(q["id"], [])
        replies = [m for m in ms if rw.is_reply(m, closes)]
        if rw.is_waiting(q, ms) or q["status"] == "working":
            status = "waiting"
        elif replies:
            status = "answered"
        else:
            status = "closed"
        newest_at = newest.get(r["insight"])
        if newest_at is None or r["event"] > newest_at[0]:
            newest[r["insight"]] = (r["event"], {
                "kind": "request", "id": q["id"], "status": status,
                "created": r["ts"],
                "replied": replies[-1]["created"] if replies else None,
                "reply": _reply_text(r["reply"]) if replies else None})
    return {k: v for k, (_, v) in newest.items()}


def fmt_line(f):
    """``pm insights``'s line under a finding, or None."""
    from pmtool.findings import _day
    if not f:
        return None
    if f["kind"] == "task":
        if f["done"]:
            return "filed: %s, done on %s" % (f["slug"], _day(f["done"]))
        return "filed: %s, %s" % (f["slug"], f["status"].replace("_", " "))
    words = {"waiting": "waiting for a reply",
             "answered": "answered on %s" % _day(f["replied"] or ""),
             "closed": "closed with no reply"}[f["status"]]
    return "asked: request #%d, %s" % (f["id"], words)
