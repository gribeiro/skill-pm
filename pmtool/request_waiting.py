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

import json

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


def reply_wait(req, msgs, close_notes=()):
    """How long the PM took to reply: ``{since, at}`` (``since``: when the
    newest thing before its latest reply arrived, as :func:`since` counts
    it; ``at``: the PM's first reply after that), or None with no reply."""
    replies = [m for m in msgs if is_reply(m, close_notes)]
    if not replies:
        return None
    others = [m for m in msgs
              if m["author"] != "pm" and m["id"] < replies[-1]["id"]]
    start_id = others[-1]["id"] if others else 0
    first = next(m for m in replies if m["id"] > start_id)
    return {"since": others[-1]["created"] if others else req["created"],
            "at": first["created"]}


# ------------------------------------------------- the PM's last check
#
# When the PM session last ran a command whose output shows the requests
# waiting on it (``pm status``, ``pm orient``, ``pm request list --open``):
# one project pref row (no migration), written without an event and at most
# once a minute, so the board can say "The PM last checked 2 min ago".

CHECK_KEY = "requests.pm_checked"
CHECK_EVERY_S = 60
CHECK_BUSY_MS = 200     # like a host heartbeat: never wait long for the lock


def note_pm_check(conn, project, environ=None):
    """Record that the PM session just read the requests waiting on it.
    Only the session holding the PM role counts (:mod:`pmtool.hosts`; the
    user at a terminal, sub-agents, workers and the assistant don't), so
    nothing is recorded while hosts are off (a test or temp database
    without ``PM_HOSTS=1``). One small upsert, skipped when the stored
    check is under :data:`CHECK_EVERY_S` old. Returns the stored time, or
    None when nothing counts. Never raises: a read must not fail."""
    from pmtool import hosts
    try:
        actor = hosts.detect(environ)
        if actor["role"] != "host" or not actor["session"] or \
                not hosts.active(environ):
            return None
        actor = hosts.resolve(conn, project, actor)
        if actor["role"] != "host" or not hosts.whoami(
                hosts.get_role(conn, project), actor)["is_pm"]:
            return None
        t = hosts._clock()
        last = last_pm_check(conn, project)
        if last is not None and hosts._secs(last) > t - CHECK_EVERY_S:
            return last
        ts = hosts._iso(t)
        busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        conn.execute("PRAGMA busy_timeout = %d" % CHECK_BUSY_MS)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO prefs (scope, project, key, value, updated)"
                    " VALUES ('project', ?, ?, ?, ?) ON CONFLICT (scope,"
                    " project, key) DO UPDATE SET value = excluded.value,"
                    " updated = excluded.updated",
                    (project, CHECK_KEY, json.dumps(ts), ts))
        finally:
            conn.execute("PRAGMA busy_timeout = %d" % busy)
        return ts
    except Exception:
        try:
            if conn.in_transaction:
                conn.rollback()
        except Exception:
            pass
        return None


def last_pm_check(conn, project):
    """When the PM session last read the waiting requests
    (:func:`note_pm_check`), or None."""
    from pmtool import hosts
    r = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND"
                     " project = ? AND key = ?", (project, CHECK_KEY)
                     ).fetchone()
    try:
        ts = json.loads(r[0]) if r else None
    except (TypeError, ValueError):
        return None
    return ts if isinstance(ts, str) and hosts._secs(ts) else None


def pm_session(conn, project, environ=None):
    """Is a PM session running, from the PM role holder's heartbeat
    (:mod:`pmtool.hosts`, its connected and stale minutes): ``{state,
    why, last_seen, host}`` with ``state`` ``running`` (seen within the
    connected minutes), ``quiet`` (seen before that, not stale: it may be
    waiting on long work) or ``gone`` (``why``: ``none``, nobody holds the
    role; ``ended``, its process ended; ``stale``, no ``pm`` command for
    the stale minutes). None while hosts are off: nobody is recorded, so
    nothing can be said."""
    from pmtool import hosts
    if not hosts.active(environ):
        return None
    role = hosts.get_role(conn, project)
    if role is None:
        return {"state": "gone", "why": "none", "last_seen": None,
                "host": None}
    cfg = hosts.settings(conn, project)
    age = hosts._clock() - (hosts._secs(role["last_seen"]) or 0)
    state, why = "running", None
    if not hosts._alive(role["pid"]):
        state, why = "gone", "ended"
    elif age > cfg["pm_stale_minutes"] * 60:
        state, why = "gone", "stale"
    elif age > cfg["connected_minutes"] * 60:
        state = "quiet"
    return {"state": state, "why": why, "last_seen": role["last_seen"],
            "host": hosts.LABELS.get(role["host"], role["host"])}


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
    requests do until it acknowledges them (``pm roadmap ack``; an entry's
    ``pm_ack``), so :mod:`pmtool.needs_pm` counts the ones without it."""
    from pmtool import roadmap_handoff
    require_project(conn, project)
    return roadmap_handoff.to_plan(conn, project)
