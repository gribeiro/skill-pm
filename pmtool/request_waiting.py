"""Which requests to the PM ("Ask the PM") are waiting on the PM.

No migration: it is worked out from the ``requests`` and
``request_messages`` rows. A request is **waiting on the PM** when

* its status is not ``working`` (the assistant owns it: running, or
  waiting on the user's answers) and not ``declined`` (withdrawn by the
  user's Undo, or declined by the PM), and
* no message from author ``pm`` is newer than its newest message from
  anyone else (the assistant's result or failure, the user's answers or
  Undo). A request with no messages at all (``--no-assistant``, or the
  assistant turned off) is waiting too.

So the status says what the assistant did (``planned``: tasks filed,
``answered``, ``new``: an instruction, a goal to plan as a sprint, a
failure or no assistant), and a
PM message after it says the PM has seen it: ``pm request reply`` (and
``ack``) writes one, and ``pm request close`` writes one when the request
was still waiting. New information after that (another assistant result,
an Undo) makes it wait again.

:func:`waiting_ids` is the rule in SQL (cheap: the Inbox and ``pm status``
use it); :func:`reason` says why, from :func:`pmtool.assistant.view`'s
parts. Standard library only.
"""

from pmtool import db
from pmtool.storage import require_project

ASSISTANT_OWNED = ("working", "declined")
STALE_MINUTES = 15
# Event kinds that only the PM's own work logs: one after a request started
# waiting means the PM was at work and still hadn't picked it up.
PM_KINDS = ("run_start", "merge", "merge_batch", "review", "sprint_start",
            "sprint_close", "triage_accept", "triage_decline")

_WAITING_SQL = """
SELECT r.id, COALESCE((SELECT MAX(m.created) FROM request_messages m
                        WHERE m.request_id = r.id AND m.author != 'pm'),
                       r.created) AS since
  FROM requests r
 WHERE r.project = ? AND r.status NOT IN ('working', 'declined')
   AND COALESCE((SELECT MAX(m.id) FROM request_messages m
                  WHERE m.request_id = r.id AND m.author = 'pm'), 0)
       <= COALESCE((SELECT MAX(m.id) FROM request_messages m
                     WHERE m.request_id = r.id AND m.author != 'pm'), 0)
 ORDER BY r.id
"""


def waiting_ids(conn, project):
    """``{id: since}`` for the project's requests waiting on the PM;
    ``since`` is when the newest thing the PM hasn't seen arrived."""
    require_project(conn, project)
    return {r[0]: r[1] for r in conn.execute(_WAITING_SQL, (project,))}


def is_waiting(req, msgs):
    """The same rule for one request and its messages (oldest first)."""
    if req["status"] in ASSISTANT_OWNED:
        return False
    pm = max([m["id"] for m in msgs if m["author"] == "pm"] or [0])
    other = max([m["id"] for m in msgs if m["author"] != "pm"] or [0])
    return pm <= other


def since(req, msgs):
    others = [m["created"] for m in msgs if m["author"] != "pm"]
    return max(others) if others else req["created"]


def _n(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def reason(msgs, res, n_tasks, failure, fail_short):
    """Why a waiting request is waiting, in plain words."""
    last = [m for m in msgs if m["author"] != "pm"]
    last = last[-1] if last else None
    if last is not None and last["author"] == "you" \
            and last.get("kind") == "undo":
        if (last.get("data") or {}).get("withdrawn"):
            return "the user withdrew the goal, not acknowledged"
        return "the user undid filed tasks, not acknowledged"
    if failure:
        return "assistant failed (%s)" % fail_short.get(failure["reason"],
                                                        "error")
    if last is None:
        return "sent straight to the PM (no assistant)"
    bits = []
    if res and res.get("goal"):
        bits.append("goal to plan as a sprint")
    if res and res.get("instructions"):
        bits.append("instruction for the PM")
    if n_tasks:
        bits.append(_n(n_tasks, "task") + " filed")
    if not bits and res and res.get("answer"):
        bits.append("answered by the assistant")
    return ", ".join(bits or ["new from the user"]) + ", not acknowledged"


def close_note_ids(conn, project, request_id=None):
    """Ids of the messages ``pm request close`` wrote (its "Closed as
    planned." note, logged with ``via: "close"``): they stop a request
    waiting, but they are not a reply from the PM."""
    q = ("SELECT json_extract(data, '$.message') FROM events WHERE "
         "project = ? AND kind = 'request_message' AND "
         "json_extract(data, '$.via') = 'close'")
    args = [project]
    if request_id is not None:
        q += " AND json_extract(data, '$.request') = ?"
        args.append(int(request_id))
    return {r[0] for r in conn.execute(q, args) if r[0] is not None}


def is_reply(m, close_notes=()):
    """Whether message ``m`` is a reply the PM wrote (not a close note:
    ``m["kind"]`` ``close`` or ``plan`` (``pm request close --sprint``'s
    record of the plan), or its id in ``close_notes``)."""
    return (m["author"] == "pm" and m.get("kind") not in ("close", "plan")
            and m["id"] not in close_notes)


def heard(req, msgs, waiting, close_notes=()):
    """What the board shows the user: ``waiting`` (the PM hasn't picked it
    up yet), ``replied`` (it has, with a reply of its own), or None (the
    assistant or the user has it, it was withdrawn, or the PM closed it
    without a reply: the label says it was closed)."""
    if waiting:
        return "waiting"
    if any(is_reply(m, close_notes) for m in msgs):
        return "replied"
    return None


def minutes_since(ts, now):
    a, b = db._parse_now_ts(ts), db._parse_now_ts(now)
    if a is None or b is None:
        return 0
    return max(0, int((b - a).total_seconds() // 60))


def pm_active_since(conn, project, ts):
    """Whether the PM's own work logged anything at or after ``ts``."""
    q = ("SELECT 1 FROM events WHERE project = ? AND ts >= ? AND kind IN "
         "(%s) LIMIT 1" % ", ".join("?" * len(PM_KINDS)))
    return conn.execute(q, (project, ts) + PM_KINDS).fetchone() is not None


def unstarted_from_user(conn, project):
    """Backlog tasks labelled ``from-user`` (filed for the user, by the
    assistant or the PM) that no worker has run yet, in any sprint or
    none: ``[{slug, title, sprint, priority}]``."""
    out = []
    with db.read_tx(conn):
        tasks = db.list_tasks(conn, project, status="backlog",
                              labels=["from-user"])
        # Which of them a worker ran: one query, not one per task.
        ran = {r[0] for r in conn.execute(
            "SELECT DISTINCT task_id FROM events WHERE kind = 'run_start'"
            " AND task_id " + db.IN_IDS,
            (db.id_list(t["id"] for t in tasks),))} if tasks else set()
    for t in tasks:
        if t["id"] in ran:
            continue
        out.append({"slug": t["slug"], "title": t["title"],
                    "sprint": t["sprint"], "priority": t["priority"]})
    return out


def roadmap_to_plan(conn, project):
    """The roadmap goals the user approved that the PM has not planned yet
    (``roadmap_to_plan`` in ``pm status --json``;
    :func:`pmtool.roadmap_handoff.to_plan`): they wait on the PM as goal
    requests do, so a count of what waits on the PM adds ``len()`` of
    this."""
    from pmtool import roadmap_handoff
    require_project(conn, project)
    return roadmap_handoff.to_plan(conn, project)
